"""사전규격에서 제조사·모델 지적을 기관이 수용한 IT 공고를, 고치기 전과 고친 뒤의 짝으로 받는다.

판결 난 공고문은 공고번호가 가려져 있어 거의 구할 수 없다. 그 대신 발주기관이 스스로 문제를 인정하고
규격을 고친 기록을 외부 정답으로 쓴다(작업 로그 bj-261211-27, 2026-12-11 성일 "수용 짝 묶음 만들기").

    .venv/bin/python -I scripts/prespec_pairs.py select
    .venv/bin/python -I scripts/prespec_pairs.py fetch

- select: research/toxic-cases/prespec/it-opinions.jsonl에서 후보를 골라 data/raw/_prespec/pairs/candidates.jsonl에 쓴다.
  표시는 낱말로 붙인 것이라, 진짜 수용인지는 사람(또는 판단하는 에이전트)이 글을 읽고 가린다.
- fetch: 후보마다 사전규격서(before)와 본공고 첨부(after)를 받고 글자를 뽑는다. 이미 받은 파일은 건너뛴다.
- 받은 파일은 실행하지 않는다. zip은 크기를 확인한 뒤 자기 폴더에만 풀고, 안의 경로는 버린다.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
import zipfile
from collections import Counter
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fetch_g2b_attachments import UA, parse_filename, safe_name, sniff  # noqa: E402
from prespec_opinions import OUT, PROJECT, RAW, held_notices, ooxml_text  # noqa: E402
from sample_bids import ext_of, extract  # noqa: E402

PAIRS = RAW / "pairs"
BID_URL = ("https://www.g2b.go.kr/pn/pnp/pnpe/UntyAtchFile/downloadFile.do"
           "?bidPbancNo={no}&bidPbancOrd={ord}&fileType=&fileSeq={seq}&prcmBsneSeCd=01")
# 2025-01-06 차세대 나라장터 전의 공고(번호 11자리)는 첨부 순번이 11, 22, 33처럼 11씩 건너뛴다(2026-12-11 실측).
OLD_STEP = 11
GAP = 3
MAX_SEQ = 40
MAX_ORD = 5
ZIP_LIMIT = 200_000_000
SLEEP = 0.5


def accepted(word: str) -> bool:
    return any(w in ("수용", "일부 수용") for w in word.split(", "))


def cmd_select(_a):
    rows = [json.loads(l) for l in (OUT / "it-opinions.jsonl").read_text(encoding="utf-8").splitlines()]
    held_bids, held_specs = held_notices()
    out, n = [], Counter()
    for r in rows:
        s = r["spec"]
        if "제조사·모델" not in r["flags"]:
            continue
        n["제조사·모델 지적"] += 1
        if not accepted(r["reply_word"]):
            continue
        n["+ 수용 낱말"] += 1
        bids = [b.strip() for b in (s.get("bidNtceNoList") or "").split(",") if b.strip()]
        if not bids or not s.get("specDocFileUrl1"):
            continue
        n["+ 본공고 번호와 사전규격서"] += 1
        if s["bfSpecRgstNo"] in held_specs or set(bids) & held_bids:
            n["표본 공고와 이어져 뺌"] += 1
            continue
        out.append({"spec_no": s["bfSpecRgstNo"], "bids": bids, "it": r["it"], "org": s.get("orderInsttNm"),
                    "dmin": s.get("rlDminsttNm"), "name": s.get("prdctClsfcNoNm"), "rgst": s.get("rgstDt"),
                    "reply_word": r["reply_word"],
                    "spec_urls": [s[f"specDocFileUrl{i}"] for i in range(1, 6) if s.get(f"specDocFileUrl{i}")]})
    PAIRS.mkdir(parents=True, exist_ok=True)
    (PAIRS / "candidates.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in out),
                                            encoding="utf-8")
    n["후보"] = len(out)
    print(json.dumps(n, ensure_ascii=False, indent=1))


def get_file(http: httpx.Client, url: str) -> tuple[int, str | None, bytes]:
    try:
        r = http.get(url)
    except httpx.HTTPError as e:
        return -1, type(e).__name__, b""
    finally:
        time.sleep(SLEEP)
    if r.status_code != 200 or sniff(r.content[:8]) == "html":
        return r.status_code, None, b""
    return 200, safe_name(parse_filename(r.headers.get("content-disposition")) or "unnamed"), r.content


def text_of(path: Path) -> tuple[str | None, str | None, dict]:
    ext = ext_of(path.name)
    if ext in ("xlsx", "docx"):
        return ooxml_text(path, ext)
    return extract(path, ext)


def unzip(path: Path) -> list[Path]:
    """zip 안의 파일을 같은 이름의 .d 폴더에 납작하게 푼다. 안의 폴더 경로는 버린다(밖으로 쓰지 않게)."""
    dest = path.with_name(path.name + ".d")
    if dest.exists():
        return sorted(p for p in dest.iterdir() if p.is_file())
    with zipfile.ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist()) > ZIP_LIMIT:
            return []
        dest.mkdir()
        got = []
        for zi in z.infolist():
            if zi.is_dir():
                continue
            name = zi.filename
            if not (zi.flag_bits & 0x800):
                try:
                    name = name.encode("cp437").decode("cp949")
                except (UnicodeEncodeError, UnicodeDecodeError):
                    pass
            target = dest / f"{len(got) + 1:02d}_{safe_name(name)}"
            target.write_bytes(z.read(zi))
            got.append(target)
        return got


def write_texts(files: list[Path], text_dir: Path, n: Counter) -> list[dict]:
    rows = []
    queue = list(files)
    while queue:
        p = queue.pop(0)
        if ext_of(p.name) == "zip":
            try:
                queue.extend(unzip(p))
            except zipfile.BadZipFile:
                n["zip 깨짐"] += 1
            continue
        out = text_dir / (p.name + ".txt")
        row: dict = {"file": str(p.relative_to(PAIRS)), "text": str(out.relative_to(PAIRS))}
        if not out.exists():
            text, err, info = text_of(p)
            if not text:
                n[f"글자 못 뽑음({ext_of(p.name)})"] += 1
                row.update(text=None, error=err)
                rows.append(row)
                continue
            text_dir.mkdir(parents=True, exist_ok=True)
            out.write_text(text, encoding="utf-8")
            if info.get("fffd"):
                row["fffd"] = info["fffd"]
            n["글자 뽑음"] += 1
        rows.append(row)
    return rows


def fetch_before(http, c: dict, n: Counter) -> list[Path]:
    folder = PAIRS / c["spec_no"] / "before"
    got = []
    for i, url in enumerate(c["spec_urls"], 1):
        had = list(folder.glob(f"{i}_*"))
        if had:
            got.append(had[0])
            continue
        code, name, body = get_file(http, url)
        if code != 200:
            n[f"사전규격서 실패 {code}"] += 1
            continue
        folder.mkdir(parents=True, exist_ok=True)
        p = folder / f"{i}_{name}"
        p.write_bytes(body)
        got.append(p)
        n["사전규격서 받음"] += 1
    return got


def fetch_after(http, c: dict, n: Counter) -> dict[str, list[Path]]:
    """본공고마다 차수 000부터 받는다. 정정공고가 있으면 마지막 차수가 최종 규격이다."""
    result = {}
    for bid in c["bids"]:
        old = not bid.startswith("R")
        seqs = [OLD_STEP * k for k in range(1, MAX_SEQ + 1)] if old else list(range(1, MAX_SEQ + 1))
        for o in range(MAX_ORD):
            ord_ = f"{o:03d}"
            folder = PAIRS / c["spec_no"] / "after" / f"{bid}-{ord_}"
            done = folder / ".done"
            if done.exists():
                files = sorted(p for p in folder.iterdir() if p.is_file() and not p.name.startswith("."))
            else:
                files, miss = [], 0
                for seq in seqs:
                    code, name, body = get_file(http, BID_URL.format(no=bid, ord=ord_, seq=seq))
                    if code != 200:
                        miss += 1
                        if miss >= GAP:
                            break
                        continue
                    miss = 0
                    folder.mkdir(parents=True, exist_ok=True)
                    p = folder / f"{seq}_{name}"
                    p.write_bytes(body)
                    files.append(p)
                    n["본공고 첨부 받음"] += 1
                if files:
                    done.write_text("", encoding="utf-8")
            if not files:
                break
            result[f"{bid}-{ord_}"] = files
    return result


def cmd_fetch(_a):
    cands = [json.loads(l) for l in (PAIRS / "candidates.jsonl").read_text(encoding="utf-8").splitlines()]
    n = Counter()
    with httpx.Client(headers={"User-Agent": UA}, timeout=httpx.Timeout(90.0, connect=15.0),
                      follow_redirects=True) as http:
        for k, c in enumerate(cands, 1):
            base = PAIRS / c["spec_no"]
            before = write_texts(fetch_before(http, c, n), base / "text" / "before", n)
            after = {key: write_texts(files, base / "text" / "after" / key, n)
                     for key, files in fetch_after(http, c, n).items()}
            if not after:
                n["본공고 첨부 없음"] += 1
            (base / "manifest.json").write_text(json.dumps({**c, "before": before, "after": after},
                                                           ensure_ascii=False, indent=1), encoding="utf-8")
            print(f"[{k}/{len(cands)}] {c['spec_no']} before {len(before)} after {sum(len(v) for v in after.values())}",
                  flush=True)
    print(json.dumps(n, ensure_ascii=False, indent=1))


JUDGED = OUT / "pairs"
# 도구 평가가 읽는 외부 정답. 인용 검사를 통과한 줄만, 공개 문서에서 옮긴 칸만 둔다.
EXTERNAL = PROJECT / "data/external/prespec_pairs.jsonl"
EXTERNAL_KEYS = ("spec_no", "bids", "org", "name", "verdict", "complaint_type", "complaint_quote", "reply_quote",
                 "before_quotes", "after_quotes", "after_status", "note")
VERDICTS = ("수용(제조사·모델)", "수용(다른 지적)", "미수용", "판단 불가")
AFTER_STATUS = ("삭제", "완화·수정", "그대로", "본공고 못 받음", "판단 불가")


def squash(s: str) -> str:
    return re.sub(r"\s+", "", s)


def cmd_check(_a):
    """판단 결과의 인용이 원문에 글자 그대로 있는지(공백 차이만 허용) 코드로 본다(지키는 것 g2).

    research/toxic-cases/prespec/pairs/*.jsonl을 읽어, 검사 결과를 붙인 합본을 pairs.jsonl과 pairs.md로 쓴다.
    """
    opinions = {json.loads(l)["spec"]["bfSpecRgstNo"]: json.loads(l)
                for l in (OUT / "it-opinions.jsonl").read_text(encoding="utf-8").splitlines()}
    rows = [json.loads(l) for f in sorted(JUDGED.glob("*.jsonl"))
            for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
    cache: dict[Path, str] = {}

    def text(p: Path) -> str:
        if p not in cache:
            cache[p] = squash(p.read_text(encoding="utf-8")) if p.exists() else ""
        return cache[p]

    n = Counter()
    for r in rows:
        bad = []
        spec = r.get("spec_no", "")
        if r.get("verdict") not in VERDICTS:
            bad.append(f"verdict 값: {r.get('verdict')}")
        if r.get("after_status") not in AFTER_STATUS:
            bad.append(f"after_status 값: {r.get('after_status')}")
        after_all = "".join(text(p) for p in (PAIRS / spec / "text" / "after").rglob("*.txt"))
        for side in ("before_quotes", "after_quotes"):
            for q in r.get(side) or []:
                p = PAIRS / q.get("text", "")
                if not p.is_file() or not p.is_relative_to(PAIRS / spec):
                    bad.append(f"{side} 파일 없음: {q.get('text')}")
                elif squash(q.get("quote", "")) not in text(p):
                    bad.append(f"{side} 원문에 없음: {q.get('quote', '')[:40]}")
        if r.get("after_status") == "삭제":
            for q in r.get("before_quotes") or []:
                if squash(q.get("quote", "")) in after_all:
                    bad.append(f"삭제라 했는데 본공고에 그대로 있음: {q.get('quote', '')[:40]}")
        o = opinions.get(spec, {})
        said = {"complaint_quote": [x.get("opninCntnts") or "" for x in o.get("opinions", [])],
                "reply_quote": [x.get("opninCntnts") or "" for x in o.get("replies", [])]}
        files = "".join(text(p) for p in (OUT / "text" / spec).glob("*.txt"))
        for key, texts in said.items():
            q = squash(r.get(key) or "")
            if q and q not in squash("".join(texts)) and q not in files:
                bad.append(f"{key} 원문에 없음: {(r.get(key) or '')[:40]}")
        r["check"] = {"ok": not bad, "problems": bad}
        n["통과" if not bad else "문제"] += 1
        n[r.get("verdict", "?")] += 1
    (OUT / "pairs.jsonl").write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    bids = {json.loads(l)["spec_no"]: json.loads(l)["bids"]
            for l in (PAIRS / "candidates.jsonl").read_text(encoding="utf-8").splitlines()}
    EXTERNAL.parent.mkdir(parents=True, exist_ok=True)
    EXTERNAL.write_text("".join(json.dumps({k: ({**r, "bids": bids.get(r["spec_no"], [])}).get(k) for k in EXTERNAL_KEYS},
                                           ensure_ascii=False) + "\n"
                                for r in sorted(rows, key=lambda x: x["spec_no"]) if r["check"]["ok"]), encoding="utf-8")
    lines = ["# 사전규격 수용 짝 판단 결과", "",
             "`scripts/prespec_pairs.py check`가 만든다. 인용 검사를 통과하지 못한 줄은 '검사' 칸에 이유가 있다.", "",
             "| 사전규격 | 기관 | 품목 | 판단 | 지적 유형 | 본공고에서 | 고치기 전 인용 | 검사 |", "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        bq = (r.get("before_quotes") or [{}])[0].get("quote", "")
        lines.append(f"| {r.get('spec_no')} | {(r.get('org') or '')[:20]} | {(r.get('name') or '')[:30]} | {r.get('verdict')} | "
                     f"{r.get('complaint_type', '')} | {r.get('after_status')} | {bq[:60].replace('|', '/')} | "
                     f"{'통과' if r['check']['ok'] else '; '.join(r['check']['problems'])[:120]} |")
    (OUT / "pairs.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(n, ensure_ascii=False, indent=1))
    for r in rows:
        if not r["check"]["ok"]:
            print(r.get("spec_no"), r["check"]["problems"])


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("select")
    sub.add_parser("fetch")
    sub.add_parser("check")
    a = ap.parse_args()
    {"select": cmd_select, "fetch": cmd_fetch, "check": cmd_check}[a.cmd](a)


if __name__ == "__main__":
    main()
