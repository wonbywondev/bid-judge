"""나라장터 입찰공고의 첨부파일을 공고번호와 차수로 모두 받는다.

쓰는 법:
    uv run python -I scripts/fetch_g2b_attachments.py R26BK01810930-000 [R..-000 ...]
        [--out data/raw] [--sleep 1.0] [--max-seq 40] [--max-mb 200]

- 키와 로그인 없이 GET으로 받는다(research/tech.md 1.3).
- 순번이 1부터 이어지지 않는 공고가 있다. 목록 칸에서 순번을 알면 --seqs로 넘긴다(없어도 빈 순번 3개까지는 넘겨 본다).
- 받은 파일은 열거나 실행하지 않고 크기와 sha256, 앞 바이트 형식만 적는다.
- 결과는 <out>/<공고번호>-<차수>/ 아래 파일과 meta.json. meta.json에 이미 있는 칸은 지우지 않는다.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

import httpx

URL = (
    "https://www.g2b.go.kr/pn/pnp/pnpe/UntyAtchFile/downloadFile.do"
    "?bidPbancNo={no}&bidPbancOrd={ord}&fileType=&fileSeq={seq}&prcmBsneSeCd=01"
)
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
BID_RE = re.compile(r"^(R\d{2}[A-Z]{2}\d{8})-(\d{2,3})$")
# 첨부가 몇 개인지 미리 알 수 없어 422(없는 순번)가 나올 때까지 부른다. 순번이 1부터 시작하지 않거나
# 중간이 비는 공고가 있어(예: 2, 3, 6), 422가 GAP번 이어질 때 멈춘다.
GAP = 3
# 422가 아닌 실패가 이어지면 서버 문제일 수 있어 그만 부른다.
MAX_CONSECUTIVE_ERRORS = 3


def parse_filename(cd: str | None) -> str | None:
    if not cd:
        return None
    m = re.search(r"filename\*\s*=\s*(?:UTF-8|utf-8)''([^;]+)", cd)
    if not m:
        m = re.search(r'filename\s*=\s*"([^"]*)"', cd) or re.search(r"filename\s*=\s*([^;]+)", cd)
    if not m:
        return None
    raw = m.group(1).strip().strip('"')
    # 나라장터는 UTF-8을 URL 인코딩해 보낸다. 맥에서 받은 이름이 NFD로 섞이지 않게 NFC로 맞춘다.
    return unicodedata.normalize("NFC", unquote(raw, encoding="utf-8", errors="replace"))


def safe_name(name: str) -> str:
    # 원본 이름이 경로를 품거나 숨김 파일처럼 보이면 저장 폴더 밖으로 나갈 수 있어 막는다.
    name = name.replace("\\", "/").split("/")[-1]
    name = "".join(ch for ch in name if ch.isprintable())
    name = name.lstrip(". ").strip() or "unnamed"
    return name[:180]


def sniff(head: bytes) -> str:
    if head.startswith(b"PK\x03\x04"):
        return "zip-container"  # zip, hwpx, xlsx, docx는 안을 봐야 갈린다
    if head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
        return "ole"  # hwp(5.0), xls, doc
    if head.startswith(b"%PDF"):
        return "pdf"
    if head[:5].lower() in (b"<!doc", b"<html"):
        return "html"
    return "other"


def fetch_one(client: httpx.Client, no: str, ord_: str, out_root: Path, sleep: float,
              max_seq: int, max_bytes: int, known_seqs: set[int] | None = None, gap: int = GAP) -> dict:
    """known_seqs: 공고 목록 칸(ntceSpecDocUrl, stdNtceDocUrl)에 보이는 순번. 그 순번까지는 빈 순번이 있어도 계속 본다."""
    d = out_root / f"{no}-{ord_}"
    d.mkdir(parents=True, exist_ok=True)
    meta_path = d / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    meta.update({"bid_no": no, "bid_ord": ord_, "attachment_url_template": URL})
    # 이미 받은 순번은 다시 받지 않는다(크기가 같을 때).
    have = {f["seq"]: f for f in meta.get("files", [])
            if (d / f["saved_as"]).exists() and (d / f["saved_as"]).stat().st_size == f["size"]}
    last_known = max(known_seqs or {0})
    files, failed, skipped, missing = [], [], [], []
    errors = miss_run = 0
    stop_reason = f"max_seq {max_seq}"
    called = False
    for seq in range(1, max_seq + 1):
        if seq in have:
            files.append(have[seq])
            miss_run = 0
            continue
        if called:
            time.sleep(sleep)
        called = True
        url = URL.format(no=no, ord=ord_, seq=seq)
        try:
            with client.stream("GET", url) as r:
                if r.status_code == 422:
                    missing.append(seq)
                    miss_run += 1
                    if seq >= last_known and miss_run >= gap:
                        stop_reason = f"422 {gap} in a row after fileSeq {seq - gap}"
                        break
                    continue
                miss_run = 0
                if r.status_code != 200:
                    body = r.read()[:300].decode("utf-8", "replace")
                    failed.append({"seq": seq, "status": r.status_code, "body": body})
                    errors += 1
                    if errors >= MAX_CONSECUTIVE_ERRORS:
                        stop_reason = f"{errors} errors in a row"
                        break
                    continue
                cd = r.headers.get("content-disposition")
                orig = parse_filename(cd)
                length = int(r.headers.get("content-length") or 0)
                if length > max_bytes:
                    skipped.append({"seq": seq, "filename": orig, "content_length": length,
                                    "reason": f"over {max_bytes // 2**20}MB"})
                    errors = 0
                    continue
                name = f"{seq:02d}_{safe_name(orig or f'file{seq}')}"
                part = d / (name + ".part")
                h = hashlib.sha256()
                size, head, too_big = 0, b"", False
                with part.open("wb") as f:
                    for chunk in r.iter_bytes(1 << 16):
                        if not head:
                            head = chunk[:16]
                        size += len(chunk)
                        if size > max_bytes:
                            too_big = True
                            break
                        h.update(chunk)
                        f.write(chunk)
                if too_big:
                    part.unlink(missing_ok=True)
                    skipped.append({"seq": seq, "filename": orig, "reason": f"over {max_bytes // 2**20}MB"})
                    errors = 0
                    continue
                part.rename(d / name)
                files.append({
                    "seq": seq, "saved_as": name, "original_filename": orig,
                    "content_disposition": cd, "content_type": r.headers.get("content-type"),
                    "size": size, "sha256": h.hexdigest(), "magic": sniff(head), "url": url,
                })
                errors = 0
        except httpx.HTTPError as e:
            failed.append({"seq": seq, "status": None, "error": f"{type(e).__name__}: {e}"})
            errors += 1
            if errors >= MAX_CONSECUTIVE_ERRORS:
                stop_reason = f"{errors} errors in a row"
                break
    meta.update({
        "attachments_fetched_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "files": files, "failed_seq": failed, "skipped_files": skipped, "missing_seq_422": missing,
        "known_seqs_from_list": sorted(known_seqs or []), "stop_reason": stop_reason, "probe": f"gap{gap}",
    })
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bids", nargs="+", help="공고번호-차수, 예: R26BK01810930-000")
    ap.add_argument("--out", default="data/raw")
    ap.add_argument("--sleep", type=float, default=1.0)
    ap.add_argument("--max-seq", type=int, default=40)
    ap.add_argument("--max-mb", type=int, default=200)
    ap.add_argument("--seqs", default="", help="목록 칸에 보이는 순번, 예: 2,3,6 (공고가 하나일 때만)")
    a = ap.parse_args()
    if a.sleep < 1.0:
        ap.error("--sleep은 1초 이상")
    out_root = Path(a.out)
    with httpx.Client(headers={"User-Agent": UA}, timeout=httpx.Timeout(60.0, connect=15.0),
                      follow_redirects=True) as client:
        for i, b in enumerate(a.bids):
            m = BID_RE.match(b)
            if not m:
                print(f"건너뜀(형식): {b}", file=sys.stderr)
                continue
            if i:
                time.sleep(a.sleep)
            known = {int(x) for x in a.seqs.split(",") if x.strip()} if len(a.bids) == 1 else None
            meta = fetch_one(client, m.group(1), m.group(2), out_root, a.sleep, a.max_seq, a.max_mb * 2**20, known)
            total = sum(f["size"] for f in meta["files"])
            print(f"{b}: 파일 {len(meta['files'])}개 {total / 2**20:.1f}MB, 실패 {len(meta['failed_seq'])}, "
                  f"건너뜀 {len(meta['skipped_files'])}, 빈 순번 {meta['missing_seq_422']}, 멈춘 이유 {meta['stop_reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
