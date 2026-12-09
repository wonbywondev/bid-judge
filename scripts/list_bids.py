"""나라장터 입찰공고(물품) 목록을 공공데이터포털 API로 받아 IT 장비 후보를 고른다.

쓰는 법:
    uv run python -I scripts/list_bids.py --from 20260901 --to 20261208 [--div 1] [--out data/raw/_api]

- 키는 프로젝트 .env의 DATA_GO_KR_KEY(또는 같은 이름의 환경 변수)에서 읽고, 어디에도 찍지 않는다.
- 한 번에 7일까지만 조회되므로(2026-11-10부터, research/tech.md 1.1) 6일 단위로 나눠 부른다.
- 받은 쪽마다 원본 JSON을 남겨, 같은 입력으로 다시 돌리면 같은 후보가 나오게 한다.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote

import httpx

BASE = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService02/getBidPblancListInfoThngPPSSrch02"
ROWS = 999  # 1000은 10건으로 잘린다는 기록이 있다(research/tech.md 1.1)
WINDOW_DAYS = 6
# 세부품명번호 43은 정보통신 장비(UNSPSC). 번호가 비어 있는 공고가 있어 공고명 낱말로도 잡는다.
IT_CLASS_PREFIX = "43"
IT_WORDS = re.compile(
    r"서버|GPU|그래픽|워크스테이션|컴퓨터|PC|노트북|모니터|디스플레이|스토리지|디스크어레이|연산용|AI\s*연산|NAS|태블릿"
)
FIELDS = [
    "bidNtceNo", "bidNtceOrd", "ntceKindNm", "reNtceYn", "bidNtceNm", "ntceInsttNm", "dminsttNm",
    "presmptPrce", "asignBdgtAmt", "cntrctCnclsMthdNm", "sucsfbidMthdNm", "bidMethdNm",
    "bidNtceDt", "bidClseDt", "opengDt", "dtilPrdctClsfcNo", "dtilPrdctClsfcNoNm",
    "prdctClsfcLmtYn", "indstrytyLmtYn", "rgnLmtBidLocplcJdgmBssNm", "cmmnSpldmdMethdNm",
    "mnfctYn", "intrbidYn", "bfSpecRgstNo", "bidNtceDtlUrl",
]


def load_key(project: Path) -> str:
    key = os.environ.get("DATA_GO_KR_KEY")
    env = project / ".env"
    if not key and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.startswith("DATA_GO_KR_KEY="):
                key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        sys.exit("DATA_GO_KR_KEY가 .env에 없습니다.")
    # 포털은 인코딩된 키와 풀린 키를 함께 준다. httpx가 다시 인코딩하므로 풀린 꼴로 맞춘다.
    return unquote(key) if "%" in key else key


def windows(start: date, end: date):
    cur = start
    while cur <= end:
        last = min(cur + timedelta(days=WINDOW_DAYS - 1), end)
        yield cur, last
        cur = last + timedelta(days=1)


def items_of(body: dict) -> list[dict]:
    items = body.get("items") or []
    if isinstance(items, dict):
        items = items.get("item") or []
    return [items] if isinstance(items, dict) else list(items)


def fetch_window(client: httpx.Client, key: str, div: str, bgn: date, end: date, raw_dir: Path,
                 sleep: float) -> list[dict]:
    rows, page = [], 1
    while True:
        params = {
            "serviceKey": key, "pageNo": page, "numOfRows": ROWS, "type": "json", "inqryDiv": div,
            "inqryBgnDt": bgn.strftime("%Y%m%d") + "0000", "inqryEndDt": end.strftime("%Y%m%d") + "2359",
        }
        r = client.get(BASE, params=params)
        try:
            data = r.json()
        except ValueError:
            sys.exit(f"{bgn}~{end} {page}쪽: JSON이 아닌 응답(HTTP {r.status_code}) {r.text[:200]}")
        if "response" not in data:
            # 키 문제는 게이트웨이가 다른 꼴로 돌려준다. 키 값이 섞이지 않게 메시지만 옮긴다.
            hdr = data.get("OpenAPI_ServiceResponse", {}).get("cmmMsgHeader", {})
            sys.exit(f"API 거부: {hdr.get('errMsg')} / {hdr.get('returnAuthMsg')}")
        head, body = data["response"]["header"], data["response"].get("body", {})
        if head.get("resultCode") not in ("00", "0"):
            sys.exit(f"{bgn}~{end} {page}쪽: {head.get('resultCode')} {head.get('resultMsg')}")
        (raw_dir / f"div{div}_{bgn:%Y%m%d}_{end:%Y%m%d}_p{page}.json").write_text(
            json.dumps(data, ensure_ascii=False), encoding="utf-8")
        got = items_of(body)
        rows.extend(got)
        total = int(body.get("totalCount") or 0)
        print(f"{bgn}~{end} {page}쪽: {len(got)}건 / 전체 {total}", file=sys.stderr)
        if page * ROWS >= total or not got:
            return rows
        page += 1
        time.sleep(sleep)


def is_it(row: dict) -> bool:
    return str(row.get("dtilPrdctClsfcNo") or "").startswith(IT_CLASS_PREFIX) or bool(
        IT_WORDS.search(row.get("bidNtceNm") or ""))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="start", required=True, help="YYYYMMDD")
    ap.add_argument("--to", dest="end", required=True, help="YYYYMMDD")
    ap.add_argument("--div", default="1", choices=["1", "2"], help="1 공고게시일시, 2 개찰일시")
    ap.add_argument("--out", default="data/raw/_api")
    ap.add_argument("--sleep", type=float, default=1.0)
    a = ap.parse_args()
    project = Path(__file__).resolve().parent.parent
    key = load_key(project)
    out = Path(a.out)
    raw_dir = out / "list"
    raw_dir.mkdir(parents=True, exist_ok=True)
    start = datetime.strptime(a.start, "%Y%m%d").date()
    end = datetime.strptime(a.end, "%Y%m%d").date()

    latest: dict[str, dict] = {}
    with httpx.Client(timeout=httpx.Timeout(60.0, connect=15.0)) as client:
        for i, (b, e) in enumerate(windows(start, end)):
            if i:
                time.sleep(a.sleep)
            for row in fetch_window(client, key, a.div, b, e, raw_dir, a.sleep):
                no, ord_ = row.get("bidNtceNo"), str(row.get("bidNtceOrd") or "000")
                # 같은 공고의 정정·재공고는 차수가 올라간다. 마지막 차수만 남긴다.
                if no and (no not in latest or ord_ > str(latest[no].get("bidNtceOrd") or "")):
                    latest[no] = row

    cands = [r for r in latest.values() if is_it(r) and "취소" not in (r.get("ntceKindNm") or "")]
    cands.sort(key=lambda r: r.get("bidNtceDt") or "")
    path = out / f"candidates_div{a.div}_{a.start}_{a.end}.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(cands)
    print(f"공고 {len(latest)}건 가운데 IT 후보 {len(cands)}건 → {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
