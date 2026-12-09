"""나라장터 입찰공고(물품) 목록을 공공데이터포털 API로 받아 IT 장비 후보를 고른다.

쓰는 법:
    uv run python -I scripts/list_bids.py --from 20260901 --to 20261208 [--div 1] [--out data/raw/_api]

- 키 읽기와 호출 수 세기는 scripts/g2b_api.py가 한다. 키는 어디에도 찍지 않는다.
- 한 번에 7일까지만 조회되므로(2026-11-10부터, research/tech.md 1.1) 6일 단위로 나눠 부른다.
- 받은 쪽마다 원본 JSON을 gzip으로 남기고, 있으면 다시 부르지 않는다. 같은 입력으로 다시 돌리면 같은 후보가 나온다.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

# -I로 돌리면 스크립트 폴더가 sys.path에 들어가지 않아 공통 모듈을 직접 잇는다.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import g2b_api  # noqa: E402

OP = "getBidPblancListInfoThngPPSSrch02"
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


def windows(start: date, end: date):
    cur = start
    while cur <= end:
        last = min(cur + timedelta(days=WINDOW_DAYS - 1), end)
        yield cur, last
        cur = last + timedelta(days=1)


def fetch_window(client: g2b_api.Client, div: str, bgn: date, end: date, raw_dir: Path) -> list[dict]:
    rows, page = [], 1
    while True:
        raw = raw_dir / f"div{div}_{bgn:%Y%m%d}_{end:%Y%m%d}_p{page}.json.gz"
        if raw.exists():
            # 이미 받은 쪽은 다시 부르지 않는다. 하루 한도를 아끼고, 같은 입력에서 같은 후보가 나오게 한다.
            data = json.loads(gzip.decompress(raw.read_bytes()))
        else:
            params = {
                "pageNo": page, "numOfRows": ROWS, "inqryDiv": div,
                "inqryBgnDt": bgn.strftime("%Y%m%d") + "0000", "inqryEndDt": end.strftime("%Y%m%d") + "2359",
            }
            try:
                data = client.get(g2b_api.BID, OP, params)
            except g2b_api.ApiError as e:
                sys.exit(f"{bgn}~{end} {page}쪽: {e}")
            # 한 쪽이 4MB 안팎이라 석 달이면 수백 MB가 되어 압축해 둔다.
            raw.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False).encode("utf-8")))
        body = data["response"].get("body", {})
        got = g2b_api.items_of(body)
        rows.extend(got)
        total = int(body.get("totalCount") or 0)
        print(f"{bgn}~{end} {page}쪽: {len(got)}건 / 전체 {total}", file=sys.stderr)
        if page * ROWS >= total or not got:
            return rows
        page += 1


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
    out = Path(a.out)
    raw_dir = out / "list"
    raw_dir.mkdir(parents=True, exist_ok=True)
    start = datetime.strptime(a.start, "%Y%m%d").date()
    end = datetime.strptime(a.end, "%Y%m%d").date()

    latest: dict[str, dict] = {}
    client = g2b_api.Client(sleep=a.sleep)
    try:
        for b, e in windows(start, end):
            for row in fetch_window(client, a.div, b, e, raw_dir):
                no, ord_ = row.get("bidNtceNo"), str(row.get("bidNtceOrd") or "000")
                # 같은 공고의 정정·재공고는 차수가 올라간다. 마지막 차수만 남긴다.
                if no and (no not in latest or ord_ > str(latest[no].get("bidNtceOrd") or "")):
                    latest[no] = row
    finally:
        client.close()
        print(f"이번에 부른 수: {client.used()}", file=sys.stderr)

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
