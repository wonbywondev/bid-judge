"""수집: 공고번호 하나로 나라장터 API 공고 값(목록 칸, 면허 제한, 참가 가능 지역)과 첨부를 data/raw/<공고번호>-<차수>/에 받는다.
scripts/g2b_api.py, scripts/fetch_g2b_attachments.py, scripts/sample_bids.py에서 쓰는 부분을 옮겼다(scripts/는 그대로 둔다).
- API 키는 .env의 DATA_GO_KR_KEY(또는 같은 이름의 환경 변수)에서 읽고 어디에도 찍지 않는다.
- 첨부는 키와 로그인 없이 GET으로 받는다. 받은 파일은 열거나 실행하지 않고 크기, sha256, 앞 바이트 형식만 적는다."""
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

import httpx

from . import RAW, ROOT

PROJECT = ROOT  # 옮긴 scripts 코드가 이 이름으로 저장소 뿌리를 쓴다


# 출처: scripts/g2b_api.py
BID = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02"
AWARD = "https://apis.data.go.kr/1230000/as/ScsbidInfoService"
CALL_LOG = PROJECT / "data/raw/_api/calls.jsonl"
DAILY_LIMIT = 1000


# 출처: scripts/g2b_api.py
class ApiError(RuntimeError):
    pass


# 출처: scripts/g2b_api.py
def load_key() -> str:
    key = os.environ.get("DATA_GO_KR_KEY")
    env = PROJECT / ".env"
    if not key and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("DATA_GO_KR_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        sys.exit("DATA_GO_KR_KEY가 .env에 없습니다.")
    # 포털은 인코딩된 키와 풀린 키를 함께 준다. httpx가 다시 인코딩하므로 풀린 꼴로 맞춘다.
    return unquote(key) if "%" in key else key


# 출처: scripts/g2b_api.py
def used_today(op: str) -> int:
    if not CALL_LOG.exists():
        return 0
    today = datetime.now().strftime("%Y-%m-%d")
    n = 0
    for line in CALL_LOG.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("date") == today and row.get("op") == op:
            n += 1
    return n


# 출처: scripts/g2b_api.py
def items_of(body: dict) -> list[dict]:
    items = body.get("items") or []
    if isinstance(items, dict):
        items = items.get("item") or []
    return [items] if isinstance(items, dict) else list(items)


# 출처: scripts/g2b_api.py
class Client:
    def __init__(self, sleep: float = 1.0, reserve: int = 50):
        self.key = load_key()
        self.sleep = sleep
        # 한도를 끝까지 쓰면 같은 날 다시 돌릴 여유가 없어 조금 남긴다.
        self.reserve = reserve
        self.http = httpx.Client(timeout=httpx.Timeout(90.0, connect=15.0))
        self._last = 0.0
        self._count: dict[str, int] = {}
        CALL_LOG.parent.mkdir(parents=True, exist_ok=True)

    def close(self):
        self.http.close()

    def get(self, base: str, op: str, params: dict) -> dict:
        if op not in self._count:
            self._count[op] = used_today(op)
        if self._count[op] >= DAILY_LIMIT - self.reserve:
            raise ApiError(f"{op}: 오늘 {self._count[op]}건을 써서 멈춤(한도 {DAILY_LIMIT})")
        wait = self.sleep - (time.monotonic() - self._last)
        if wait > 0:
            time.sleep(wait)
        q = {"serviceKey": self.key, "type": "json", **params}
        status, code, data, gateway_msg = None, None, None, None
        for attempt in range(3):
            try:
                r = self.http.get(f"{base}/{op}", params=q)
                status = r.status_code
            except httpx.HTTPError as e:
                # 키가 섞일 수 있는 예외 글은 옮기지 않고 종류만 남긴다.
                code = type(e).__name__
                time.sleep(3 * (attempt + 1))
                continue
            try:
                data = r.json()
                break
            except ValueError:
                # 키 등록 문제는 type=json이어도 XML로 온다. 되풀이해도 같으므로 바로 멈춘다.
                m = re.search(r"<returnReasonCode>(\w+)</returnReasonCode>", r.text)
                a = re.search(r"<returnAuthMsg>([^<]*)</returnAuthMsg>", r.text)
                code = m.group(1) if m else "non-json"
                gateway_msg = (a.group(1) if a else r.text[:120]).replace(self.key, "<key>")
                break
        self._last = time.monotonic()
        self._count[op] += 1
        if data is not None:
            if "response" in data:
                code = data["response"]["header"].get("resultCode")
            else:
                hdr = data.get("OpenAPI_ServiceResponse", {}).get("cmmMsgHeader", {})
                code = hdr.get("returnReasonCode") or "gateway"
        log = {"date": datetime.now().strftime("%Y-%m-%d"), "at": datetime.now().strftime("%H:%M:%S"),
               "op": op, "http": status, "code": code,
               "params": {k: v for k, v in params.items() if k.lower() != "servicekey"}}
        with CALL_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps(log, ensure_ascii=False) + "\n")
        if data is None:
            raise ApiError(f"{op}: 응답을 읽지 못함 ({code}, HTTP {status}) {gateway_msg or ''}")
        if "response" not in data:
            hdr = data.get("OpenAPI_ServiceResponse", {}).get("cmmMsgHeader", {})
            raise ApiError(f"{op}: API 거부 {hdr.get('errMsg')} / {hdr.get('returnAuthMsg')} / {hdr.get('returnReasonCode')}")
        head = data["response"]["header"]
        # 03(데이터 없음)은 오류가 아니라 빈 결과다. 개찰 전이거나 제한이 없는 공고에서 온다.
        if head.get("resultCode") not in ("00", "0", "03"):
            raise ApiError(f"{op}: {head.get('resultCode')} {head.get('resultMsg')}")
        return data

    def used(self) -> dict[str, int]:
        return dict(self._count)


# 출처: scripts/fetch_g2b_attachments.py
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


# 출처: scripts/fetch_g2b_attachments.py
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


# 출처: scripts/fetch_g2b_attachments.py
def safe_name(name: str) -> str:
    # 원본 이름이 경로를 품거나 숨김 파일처럼 보이면 저장 폴더 밖으로 나갈 수 있어 막는다.
    name = name.replace("\\", "/").split("/")[-1]
    name = "".join(ch for ch in name if ch.isprintable())
    name = name.lstrip(". ").strip() or "unnamed"
    return name[:180]


# 출처: scripts/fetch_g2b_attachments.py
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


# 출처: scripts/fetch_g2b_attachments.py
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


# 출처: scripts/sample_bids.py
# 목록 응답에 담당 공무원의 이름·전화·메일이 들어 있다. 과제에 필요 없어 meta.json에 옮기지 않는다.
PERSONAL_FIELDS = {"ntceInsttOfclNm", "ntceInsttOfclTelNo", "ntceInsttOfclEmailAdrs", "exctvNm", "dminsttOfclEmailAdrs",
                   "dminsttOfclNm", "dminsttOfclTelNo"}


# 출처: scripts/sample_bids.py
def list_seqs(row: dict) -> set[int]:
    urls = [row.get(f"ntceSpecDocUrl{i}") or "" for i in range(1, 11)] + [row.get("stdNtceDocUrl") or ""]
    return {int(m.group(1)) for u in urls for m in [re.search(r"fileSeq=(\d+)", u)] if m}


# research/tech.md 1.1: 목록 오퍼레이션의 inqryDiv=2는 공고번호로 찾는다(면허 제한·참가 가능 지역 오퍼레이션과 같은 방식)
NOTICE_OP = "getBidPblancListInfoThng02"
NO_RE = re.compile(r"^(R\d{2}[A-Z]{2}\d{8})(?:-(\d{2,3}))?$")


def collect(bid, out_root=RAW, sleep=1.0):
    """bid = '공고번호' 또는 '공고번호-차수'. 차수가 없으면 API가 주는 마지막 차수를 받는다. 돌려주는 것: meta.json 내용."""
    m = NO_RE.match(bid)
    if not m:
        raise ValueError(f"공고번호 형식이 아니다: {bid}")
    no, want = m.group(1), m.group(2)
    client = Client(sleep=sleep)
    try:
        body = client.get(BID, NOTICE_OP, {"inqryDiv": 2, "bidNtceNo": no, "pageNo": 1, "numOfRows": 100})["response"].get("body", {})
        rows = [r for r in items_of(body) if not want or str(r.get("bidNtceOrd") or "000") == want]
        if not rows:
            raise ApiError(f"{NOTICE_OP}: {bid} 공고가 없다")
        row = max(rows, key=lambda r: str(r.get("bidNtceOrd") or ""))
        ord_ = str(row.get("bidNtceOrd") or "000")
        q2 = {"inqryDiv": 2, "bidNtceNo": no, "bidNtceOrd": ord_, "pageNo": 1, "numOfRows": 100}
        lic = items_of(client.get(BID, "getBidPblancListInfoLicenseLimit02", q2)["response"].get("body", {}))
        rgn = items_of(client.get(BID, "getBidPblancListInfoPrtcptPsblRgn02", q2)["response"].get("body", {}))
    finally:
        client.close()
    with httpx.Client(headers={"User-Agent": UA}, timeout=httpx.Timeout(60.0, connect=15.0), follow_redirects=True) as h:
        meta = fetch_one(h, no, ord_, Path(out_root), sleep, 40, 200 * 2**20, list_seqs(row))
    # 판정 단계(judge.meta_header)가 날짜·추정가격의 정본으로 이 칸을 읽는다. 모양은 sample_bids.py select가 쓴 것과 같다
    meta["notice_api"] = {
        "source": f"{BID}/{NOTICE_OP} (공고번호로 찾음, 차수 {ord_})",
        "row": {k: v for k, v in row.items() if k not in PERSONAL_FIELDS},
        "license_limit": [x.get("lcnsLmtNm") for x in lic if x.get("lcnsLmtNm")],
        "participation_regions": [x.get("prtcptPsblRgnNm") for x in rgn if x.get("prtcptPsblRgnNm")],
    }
    (Path(out_root) / f"{no}-{ord_}" / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return meta
