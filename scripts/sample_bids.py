"""과제 1에 쓸 IT 장비 물품 공고를 고르고 첨부를 받는다.

차례(앞 단계의 결과를 파일로 남겨, 다시 돌려도 같은 결과가 나온다):
    uv run python -I scripts/sample_bids.py openings  # 개찰일 기준 개찰결과 목록을 받아 둔다(어느 공고가 개찰완료인지)
    uv run python -I scripts/sample_bids.py pool      # 목록 원본에서 후보 무리(pool)를 고른다. API를 부르지 않는다
    uv run python -I scripts/sample_bids.py enrich    # 무리마다 개찰 결과(g5 확인), 면허 제한, 참가 가능 지역을 받는다
    uv run python -I scripts/sample_bids.py fetch     # 무리의 첨부를 data/raw/_pool/ 아래로 받는다(g5 대상은 받지 않음)
    uv run python -I scripts/sample_bids.py hints     # 첨부에서 글자를 뽑아 고르기용 낱말을 센다(_selection_hints.json)
    uv run python -I scripts/sample_bids.py select    # 60건을 골라 data/raw/<공고번호>-<차수>/로 옮기고 notices.csv를 쓴다

- 목록 원본은 scripts/list_bids.py가 data/raw/_api/list/에 남긴 것을 읽는다.
- 고르는 기준은 이 파일의 상수와 함수가 전부다. 순서를 가르는 값은 공고번호의 sha1이라 날짜에 쏠리지 않고 매번 같다.
- g1: notices.csv에는 API 칸과 파일에서 본 사실만 쓴다. 규격서 낱말 수는 _selection_hints.json, 개찰 결과는 _results.json에만 둔다.
- g5: 일렉테리어와 브레인웨어가 함께 들어간 공고는 무리에서 뺀다. 두 회사의 투찰 내역은 따로 적지 않는다.
"""

from __future__ import annotations

import argparse
import csv
import glob
import gzip
import hashlib
import json
import re
import shutil
import sys
import time
import zipfile
from collections import Counter
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import g2b_api  # noqa: E402

PROJECT = Path(__file__).resolve().parent.parent
RAW = PROJECT / "data/raw"
API_DIR = RAW / "_api"
POOL_DIR = RAW / "_pool"
POOL_JSON = API_DIR / "pool.json"
OPENG_DIR = API_DIR / "openg"
OPENG_FROM, OPENG_TO = "20260901", "20261209"
ENRICH_DIR = API_DIR / "enrich"
HINTS_JSON = RAW / "_selection_hints.json"
RESULTS_JSON = RAW / "_results.json"
NOTICES_CSV = PROJECT / "data/notices.csv"

# --- 기간: 개찰 결과가 있는 공고를 쓰려고 개찰이 끝났을 2026-09~11 공고게시분만 본다.
NOTICE_FROM, NOTICE_TO = "2026-09-01", "2026-11-30 23:59:59"

# --- g5
G5_BIZNO = {"7465100506", "5280901140"}
G5_KNOWN = {"R26BK01360882", "R26BK01706401", "R25BK01248883", "R26BK01586250", "R26BK01582977", "R26BK01605186"}

# --- IT 장비: 세부품명번호 앞 8자리(UNSPSC). 소프트웨어, 네트워크, 보안 장비는 과제의 '서버·PC·GPU 등'에서 멀어 뺀다.
IT_CLASSES = {
    "43201401": "GPU", "43201497": "GPU",          # 그래픽용어댑터, AI연산용카드
    "43211501": "서버", "43211592": "서버", "43211512": "서버",  # 컴퓨터서버, AI서버, 메인프레임
    "43211515": "워크스테이션",
    "43211507": "데스크톱", "43211508": "데스크톱", "43211593": "데스크톱",  # 일체형컴퓨터 포함
    "43211503": "노트북",
    "43211509": "태블릿",
    "43211902": "모니터",
    "43201802": "스토리지", "43201803": "스토리지", "43201830": "스토리지", "43201827": "스토리지",
    "43201402": "부품", "43201503": "부품",            # 기억유닛, 중앙처리장치
}
CORE_ITEMS = {"GPU", "서버", "워크스테이션"}
IT_NAME = re.compile(r"서버|GPU|그래픽|워크스테이션|컴퓨터|PC|노트북|모니터|디스플레이|스토리지|디스크어레이|연산용|"
                     r"AI\s*연산|NAS|태블릿|메모리|SSD|HDD|클러스터|노드")
# 물품 목록에도 임차·유지보수가 섞여 온다. 장비를 사는 공고만 본다.
EXCLUDE_NAME = re.compile(r"렌탈|임차|임대|대여|유지보수|유지관리|구독|라이선스|라이센스|폐기|수리|이전설치")
# 수의계약은 경쟁입찰이 아니라 참가자격 판정의 결이 달라 뺀다.
EXCLUDE_METHOD = re.compile(r"수의")

# --- 금액 기준(research/rules.md 1.2). 경계 근처는 ±10%.
THRESHOLDS = [(100_000_000, "1억"), (230_000_000, "2.3억"), (350_000_000, "3.5억"), (500_000_000, "5억")]
BOUNDARY_PCT = 0.10
# 목록 응답에 담당 공무원의 이름·전화·메일이 들어 있다. 과제에 필요 없어 meta.json에 옮기지 않는다.
PERSONAL_FIELDS = {"ntceInsttOfclNm", "ntceInsttOfclTelNo", "ntceInsttOfclEmailAdrs", "exctvNm", "dminsttOfclEmailAdrs",
                   "dminsttOfclNm", "dminsttOfclTelNo"}
# 지방·교육청 공고라는 것만으로는 약한 까다로움 표시로 둔다.
WEAK_API = ("지방자치단체", "교육청·학교")

POOL_CORE, POOL_SPREAD = 60, 80
# 위 무리는 까다로운 쪽으로 기울어 있어, API 표시가 없는 개찰완료 공고를 따로 더한다(무난한 후보).
POOL_PLAIN_CORE, POOL_PLAIN_SPREAD = 30, 30
# 정답과 실제 결과를 나중에 대조하려고 무리의 대부분을 개찰완료 공고로 채운다. 나머지는 유찰·개찰 전도 섞는다.
POOL_OPENED_SHARE = 0.85
FINAL_CORE, FINAL_SPREAD = 30, 30


def h(s: str) -> str:
    return hashlib.sha1(s.encode()).hexdigest()


def won(v) -> int | None:
    try:
        n = int(float(str(v).replace(",", "")))
        return n if n > 0 else None
    except ValueError:
        return None


def fmt_won(n: int | None) -> str:
    if not n:
        return ""
    if n >= 100_000_000:
        return f"{n / 100_000_000:.2f}억".replace(".00억", "억")
    return f"{n / 10_000:,.0f}만"


# ---------------------------------------------------------------- 목록 읽기

def load_latest() -> dict[str, dict]:
    latest: dict[str, dict] = {}
    for f in sorted(glob.glob(str(API_DIR / "list" / "div1_*.json.gz"))):
        data = json.loads(gzip.decompress(Path(f).read_bytes()))
        for row in g2b_api.items_of(data["response"].get("body", {})):
            no, ord_ = row.get("bidNtceNo"), str(row.get("bidNtceOrd") or "000")
            if no and (no not in latest or ord_ > str(latest[no].get("bidNtceOrd") or "")):
                latest[no] = row
    return latest


def load_openings() -> dict[str, str]:
    """공고번호 → 개찰 진행 상태. 한 번이라도 개찰완료가 있으면 개찰완료로 본다."""
    st: dict[str, str] = {}
    for f in sorted(glob.glob(str(OPENG_DIR / "*.json.gz"))):
        data = json.loads(gzip.decompress(Path(f).read_bytes()))
        for r in g2b_api.items_of(data["response"].get("body", {})):
            no, prog = r.get("bidNtceNo"), r.get("progrsDivCdNm") or ""
            if no and (st.get(no) != "개찰완료"):
                st[no] = prog
    return st


def cmd_openings(a) -> None:
    from datetime import timedelta
    start = datetime.strptime(OPENG_FROM, "%Y%m%d").date()
    end = datetime.strptime(OPENG_TO, "%Y%m%d").date()
    OPENG_DIR.mkdir(parents=True, exist_ok=True)
    client = g2b_api.Client(sleep=a.sleep)
    try:
        cur = start
        while cur <= end:
            last = min(cur + timedelta(days=5), end)
            page = 1
            while True:
                path = OPENG_DIR / f"openg_{cur:%Y%m%d}_{last:%Y%m%d}_p{page}.json.gz"
                params = {"inqryDiv": 3, "inqryBgnDt": f"{cur:%Y%m%d}0000", "inqryEndDt": f"{last:%Y%m%d}2359",
                          "pageNo": page, "numOfRows": 999}
                data = cached_call(client, g2b_api.AWARD, "getOpengResultListInfoThng", params, path)
                body = data["response"].get("body", {})
                total = int(body.get("totalCount") or 0)
                if page * 999 >= total:
                    break
                page += 1
            cur = last + timedelta(days=1)
    finally:
        client.close()
        print(f"이번에 부른 수: {client.used()}")
    st = load_openings()
    print(f"개찰 결과가 있는 공고 {len(st)}건: {Counter(st.values()).most_common()}")


def item_kind(row: dict) -> str | None:
    kinds = []
    cls = str(row.get("dtilPrdctClsfcNo") or "")[:8]
    if cls in IT_CLASSES:
        kinds.append(IT_CLASSES[cls])
    for m in re.finditer(r"\^(\d{8})\d*\^", row.get("purchsObjPrdctList") or ""):
        if m.group(1) in IT_CLASSES:
            kinds.append(IT_CLASSES[m.group(1)])
    if not kinds:
        return None
    # 여러 품목이면 과제와 가까운 쪽을 대표로 둔다.
    for k in ["GPU", "서버", "워크스테이션", "스토리지", "데스크톱", "노트북", "태블릿", "모니터", "부품"]:
        if k in kinds:
            return k
    return kinds[0]


def org_kind(row: dict) -> str:
    """수요기관 이름과 코드에서 기관 종류를 가른다. 이름 규칙이라 틀릴 수 있다(README에 적음)."""
    dnm = row.get("dminsttNm") or ""
    code = (row.get("dminsttCd") or "")[:1]
    if re.search(r"교육청|교육지원청", dnm) or (re.search(r"(초등|중|고등|특수)?학교(\s|$)", dnm) and "대학" not in dnm):
        return "교육청·학교"
    if re.search(r"병원|의료원", dnm):
        return "공기업·공공기관"  # 대학병원도 여기에 둔다. 대학 본부와 계약 규정이 다르다
    if re.search(r"대학교|대학(\s|$)|산학협력단|과학기술원|KAIST|GIST|DGIST|UNIST", dnm):
        return "대학"
    if re.search(r"연구원|연구소|연구회|연구센터|과학관", dnm):
        return "연구기관"
    if code == "1" or re.search(r"^(국방부|공군|육군|해군|해병대)|위원회|법원|검찰청|경찰청|^국립(?!.*(대학|병원))", dnm):
        return "국가기관"
    if re.search(r"주식회사|\(주\)|㈜|유한회사|사단법인|\(사\)|협회", dnm):
        return "기타(민간·법인)"
    if code in "3456" and code:
        return "지방자치단체"
    if re.search(r"공사|공단|진흥원|재단|원$|센터", dnm) or code in ("B", "D"):
        return "공기업·공공기관"
    return "기타"


def method_kind(row: dict) -> str:
    s = (row.get("sucsfbidMthdNm") or "") + " " + (row.get("bidNtceNm") or "")
    if "다수공급" in s:
        return "다수공급자계약"
    if "2단계" in s:
        return "2단계경쟁"
    if "협상" in s:
        return "협상에 의한 계약"
    if "규격가격" in s or "규격ㆍ가격" in s:
        return "규격가격동시입찰" if "동시" in s else "규격가격분리입찰"
    if "제한적최저가" in s:
        return "제한적최저가"
    if "적격심사" in s:
        return "적격심사"
    if "최저가" in s:
        return "최저가"
    return (row.get("sucsfbidMthdNm") or "기타").split("-")[0]


def amount(row: dict) -> tuple[int | None, str]:
    p = won(row.get("presmptPrce"))
    if p:
        return p, "추정가격"
    b = won(row.get("asignBdgtAmt"))
    return (b, "배정예산") if b else (None, "")


def band(a: int | None) -> str:
    if not a:
        return "금액 없음"
    if a < 100_000_000:
        return "1억 미만"
    if a < 230_000_000:
        return "1억~2.3억"
    return "2.3억 이상"


def boundary(a: int | None) -> str | None:
    if not a:
        return None
    for t, name in THRESHOLDS:
        if abs(a - t) <= t * BOUNDARY_PCT:
            if a == t:
                return f"{name}과 같음(경계)"
            return f"{name} 경계 {'아래' if a < t else '이상'}"
    return None


def attach_names(row: dict) -> list[str]:
    return [row[f"ntceSpecFileNm{i}"] for i in range(1, 11) if row.get(f"ntceSpecFileNm{i}")]


def ext_of(name: str) -> str:
    m = re.search(r"\.([A-Za-z0-9]{2,5})$", name.strip())
    return m.group(1).lower() if m else "?"


def restrictions(row: dict) -> list[str]:
    """API 칸에 보이는 제한만 센다(문서에서 읽은 것은 넣지 않는다)."""
    r = []
    if row.get("rgnLmtBidLocplcJdgmBssNm"):
        r.append("지역")
    if row.get("mnfctYn") == "Y":
        r.append("제조")
    if "중소기업자간" in (row.get("sucsfbidMthdNm") or "") + (row.get("sucsfbidMthdAppStd") or ""):
        r.append("중기간")
    if "공동수급불허" not in (row.get("cmmnSpldmdMethdNm") or "공동수급불허"):
        r.append("공동수급")
    if row.get("dsgntCmptYn") == "Y":
        r.append("지명")
    return r


def features(row: dict) -> dict:
    a, src = amount(row)
    names = attach_names(row)
    return {
        "no": row["bidNtceNo"], "ord": str(row.get("bidNtceOrd") or "000"),
        "item": item_kind(row), "org": org_kind(row), "method": method_kind(row),
        "amount": a, "amount_src": src, "band": band(a), "boundary": boundary(a),
        "amended": row.get("ntceKindNm") in ("변경공고", "재공고") or str(row.get("bidNtceOrd") or "000") != "000",
        "kind": row.get("ntceKindNm"), "restr": restrictions(row),
        "list_exts": sorted(Counter(ext_of(n) for n in names).items()), "n_list_files": len(names),
        "core": False,
    }


def candidates(latest: dict[str, dict]) -> list[dict]:
    out = []
    for row in latest.values():
        if not (NOTICE_FROM <= (row.get("bidNtceDt") or "") <= NOTICE_TO):
            continue
        if "취소" in (row.get("ntceKindNm") or ""):
            continue
        if row["bidNtceNo"] in G5_KNOWN:
            continue
        if EXCLUDE_NAME.search(row.get("bidNtceNm") or ""):
            continue
        if EXCLUDE_METHOD.search((row.get("cntrctCnclsMthdNm") or "") + (row.get("sucsfbidMthdNm") or "")):
            continue
        if row.get("intrbidYn") == "Y":
            continue  # 국제입찰은 영문 문서와 다른 법이 섞여 과제 범위 밖
        f = features(row)
        if not f["item"]:
            continue
        f["core"] = (f["org"] in ("대학", "연구기관") and f["item"] in CORE_ITEMS
                     and f["amount"] is not None and 20_000_000 <= f["amount"] <= 100_000_000)
        out.append(f)
    return out


def greedy(cands: list[dict], n: int, keys: list[str], chosen: list[dict] | None = None,
           prefer=None) -> list[dict]:
    """아직 안 나온 값(기관 종류, 금액대, 계약 방식 등)을 많이 채우는 공고부터 고른다. 같으면 sha1 순."""
    chosen = list(chosen or [])
    seen = Counter()
    for c in chosen:
        for k in keys:
            seen[(k, str(c[k]))] += 1
    pool = sorted(cands, key=lambda c: h(c["no"]))
    picked = []
    while pool and len(picked) < n:
        def score(c):
            s = sum(1.0 / (1 + seen[(k, str(c[k]))]) for k in keys)
            if prefer:
                s += prefer(c)
            return s
        best = max(pool, key=score)  # max는 같은 점수에서 먼저 나온(sha1이 작은) 것을 고른다
        pool.remove(best)
        picked.append(best)
        for k in keys:
            seen[(k, str(best[k]))] += 1
    return picked


def api_tricky(f: dict) -> list[str]:
    t = []
    if f["boundary"]:
        t.append(f["boundary"])
    if f["amended"]:
        t.append(f"{f['kind']}(차수 {f['ord']})")
    if "공동수급" in f["restr"]:
        t.append("공동수급 허용")
    if len([x for x in f["restr"] if x != "공동수급"]) >= 2:
        t.append("API 제한 칸 둘 이상")
    if f["method"] in ("협상에 의한 계약", "규격가격분리입찰", "2단계경쟁", "다수공급자계약"):
        t.append(f["method"])
    exts = dict(f["list_exts"])
    if "zip" in exts:
        t.append("첨부에 zip")
    if f["org"] in ("지방자치단체", "교육청·학교"):
        t.append(f["org"])
    return t


# ---------------------------------------------------------------- pool

def cmd_pool(a) -> None:
    latest = load_latest()
    cands = candidates(latest)
    openings = load_openings()
    for c in cands:
        c["open_status"] = openings.get(c["no"], "결과 없음")
    keys_core = ["item", "method", "band", "amended", "boundary"]
    keys = ["org", "band", "method", "item", "boundary", "amended"]
    pref = (lambda c: 0.3 * len(api_tricky(c)) / 3)
    # 무리는 최종보다 넉넉히 잡는다. 받아 보고 g5·실패·글자 뽑기 결과로 다시 거른다.
    pool = []
    for is_core, n, ks in ((True, POOL_CORE, keys_core), (False, POOL_SPREAD, keys)):
        grp = [c for c in cands if c["core"] == is_core]
        n_open = round(n * POOL_OPENED_SHARE)
        opened = greedy([c for c in grp if c["open_status"] == "개찰완료"], n_open, ks, prefer=pref)
        others = greedy([c for c in grp if c["open_status"] != "개찰완료"], n - len(opened), ks,
                        chosen=opened, prefer=pref)
        pool += opened + others
    seen = {c["no"] for c in pool}
    for is_core, n, ks in ((True, POOL_PLAIN_CORE, keys_core), (False, POOL_PLAIN_SPREAD, keys)):
        grp = [c for c in cands if c["core"] == is_core and c["no"] not in seen and c["open_status"] == "개찰완료"
               and not [x for x in api_tricky(c) if x not in WEAK_API and x != "재공고(차수 000)"]]
        pool += greedy(grp, n, ks)
    core = [c for c in cands if c["core"]]
    for f in pool:
        f["api_tricky"] = api_tricky(f)
    POOL_JSON.write_text(json.dumps({"made_at": datetime.now().isoformat(timespec="seconds"),
                                     "n_list": len(latest), "n_candidates": len(cands),
                                     "n_core_candidates": len(core), "pool": pool},
                                    ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"목록 {len(latest)}건, IT 후보 {len(cands)}건(핵심 {len(core)}), 무리 {len(pool)}건 → {POOL_JSON}")
    for k in ["org", "band", "method", "item", "open_status"]:
        print(k, Counter(f[k] for f in pool).most_common())


# ---------------------------------------------------------------- enrich

def cached_call(client, base, op, params, path: Path):
    if path.exists():
        return json.loads(gzip.decompress(path.read_bytes()))
    data = client.get(base, op, params)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(json.dumps(data, ensure_ascii=False).encode("utf-8")))
    return data


def cmd_enrich(a) -> None:
    pool = json.loads(POOL_JSON.read_text(encoding="utf-8"))["pool"]
    client = g2b_api.Client(sleep=a.sleep)
    try:
        for f in pool:
            d = ENRICH_DIR / f"{f['no']}-{f['ord']}"
            q = {"bidNtceNo": f["no"], "bidNtceOrd": f["ord"], "pageNo": 1, "numOfRows": 999}
            cached_call(client, g2b_api.AWARD, "getOpengResultListInfoOpengCompt", q, d / "opengcompt.json.gz")
            cached_call(client, g2b_api.AWARD, "getOpengResultListInfoThng",
                        {"inqryDiv": 4, "bidNtceNo": f["no"], "pageNo": 1, "numOfRows": 100}, d / "opengresult.json.gz")
            q2 = {"inqryDiv": 2, "bidNtceNo": f["no"], "bidNtceOrd": f["ord"], "pageNo": 1, "numOfRows": 100}
            cached_call(client, g2b_api.BID, "getBidPblancListInfoLicenseLimit02", q2, d / "license.json.gz")
            cached_call(client, g2b_api.BID, "getBidPblancListInfoPrtcptPsblRgn02", q2, d / "region.json.gz")
    finally:
        client.close()
        print(f"이번에 부른 수: {client.used()}")


def load_enrich(f: dict) -> dict:
    d = ENRICH_DIR / f"{f['no']}-{f['ord']}"

    def items(name):
        p = d / name
        if not p.exists():
            return None
        return g2b_api.items_of(json.loads(gzip.decompress(p.read_bytes()))["response"].get("body", {}))

    bids = items("opengcompt.json.gz")
    res = items("opengresult.json.gz")
    lic = items("license.json.gz")
    rgn = items("region.json.gz")
    biznos = {str(b.get("prcbdrBizno") or "") for b in (bids or [])}
    return {
        "opened": bool(bids), "n_bidders": len({(b.get("prcbdrBizno"), b.get("bidClsfcNo")) for b in bids or []}),
        "g5": G5_BIZNO <= biznos,
        "g5_any": bool(G5_BIZNO & biznos),
        "bids": bids or [], "result": res or [],
        "license": [x.get("lcnsLmtNm") for x in lic or [] if x.get("lcnsLmtNm")],
        "region": [x.get("prtcptPsblRgnNm") for x in rgn or [] if x.get("prtcptPsblRgnNm")],
        "enriched": bids is not None,
    }


# ---------------------------------------------------------------- fetch

def list_seqs(row: dict) -> set[int]:
    urls = [row.get(f"ntceSpecDocUrl{i}") or "" for i in range(1, 11)] + [row.get("stdNtceDocUrl") or ""]
    return {int(m.group(1)) for u in urls for m in [re.search(r"fileSeq=(\d+)", u)] if m}


def cmd_fetch(a) -> None:
    import fetch_g2b_attachments as fg
    import httpx
    pool = json.loads(POOL_JSON.read_text(encoding="utf-8"))["pool"]
    latest = load_latest()
    POOL_DIR.mkdir(parents=True, exist_ok=True)
    total = 0
    with httpx.Client(headers={"User-Agent": fg.UA}, timeout=httpx.Timeout(90.0, connect=15.0),
                      follow_redirects=True) as client:
        for f in pool:
            e = load_enrich(f)
            if not e["enriched"]:
                print(f"{f['no']}: enrich 전이라 건너뜀")
                continue
            if e["g5"]:
                continue
            bid = f"{f['no']}-{f['ord']}"
            known = list_seqs(latest[f["no"]])
            out_root = RAW if (RAW / bid / "meta.json").exists() else POOL_DIR
            mp = out_root / bid / "meta.json"
            if mp.exists():
                m = json.loads(mp.read_text(encoding="utf-8"))
                got = {x["seq"] for x in m.get("files", [])} | {x["seq"] for x in m.get("skipped_files", [])}
                if m.get("probe") == f"gap{fg.GAP}" and known <= got | set(m.get("missing_seq_422", [])):
                    total += sum(x["size"] for x in m.get("files", []))
                    continue
            if total > a.max_total_gb * 2**30:
                print(f"전체 {a.max_total_gb}GB를 넘어 멈춤")
                break
            time.sleep(a.sleep)
            m = fg.fetch_one(client, f["no"], f["ord"], out_root, a.sleep, 40, 200 * 2**20, known)
            size = sum(x["size"] for x in m["files"])
            total += size
            print(f"{bid}: {len(m['files'])}개 {size / 2**20:.1f}MB, 실패 {len(m['failed_seq'])}, "
                  f"건너뜀 {len(m['skipped_files'])}, 빈 순번 {m['missing_seq_422']}, 목록 순번 {sorted(known)} "
                  f"/ 누적 {total / 2**20:.0f}MB")


# ---------------------------------------------------------------- hints

# 고르기용으로만 센다. 상표가 있다고 독소조항이라는 뜻이 아니다(판정은 도구와 성일이 한다).
BRAND = re.compile(
    r"인텔|(?<![A-Za-z])Intel(?![A-Za-z])|(?<![A-Za-z])AMD(?![A-Za-z])|엔비디아|NVIDIA|nVidia|지포스|GeForce|(?<![A-Za-z])RTX|Quadro|"
    r"(?<![A-Za-z])(?:H100|H200|A100|A6000|L40S?|B200|B100|GB200)(?![A-Za-z0-9])|블랙웰|Blackwell|"
    r"(?<![A-Za-z])Dell(?![A-Za-z])|델테크|PowerEdge|(?<![A-Za-z])HPE(?![A-Za-z])|ProLiant|레노버|Lenovo|ThinkPad|ThinkStation|ThinkSystem|"
    r"슈퍼마이크로|Supermicro|에이수스|(?<![A-Za-z])ASUS(?![A-Za-z])|기가바이트|GIGABYTE|(?<![A-Za-z])MSI(?![A-Za-z])|"
    r"삼성전자|Samsung|SAMSUNG|(?<![A-Za-z])LG(?![A-Za-z])|엘지전자|(?<![가-힣])애플(?![가-힣])|(?<![A-Za-z])Apple(?![A-Za-z])|맥북|MacBook|iPad|아이패드|"
    r"(?<![A-Za-z])HP(?![A-Za-z])|휴렛팩커드|시스코|Cisco|넷앱|NetApp|Pure\s?Storage|시놀로지|Synology|큐냅|QNAP|"
    r"씨게이트|Seagate|(?<![가-힣])도시바|Toshiba|후지쯔|Fujitsu|에이서|(?<![A-Za-z])Acer(?![A-Za-z])|주연테크|TG삼보|"
    r"Xeon|제온|EPYC|(?<![가-힣])에픽(?![가-힣])|Core\s?i[3579]|코어\s?i[3579]|Core\s?Ultra|Ryzen|라이젠|Threadripper|스레드리퍼|"
    r"Mellanox|InfiniBand|NVLink|iDRAC|(?<![A-Za-z])iLO(?![A-Za-z])|XClarity|갤럭시북|Galaxy\s?Book|(?<![가-힣])그램(?![가-힣])"
)
TERMS = {
    "동등": re.compile(r"동등"), "동급": re.compile(r"동급"), "확약서": re.compile(r"(?:제조사|제조자|제조업체|공급|기술지원)[^\n]{0,20}확약"), "확약(전체)": re.compile(r"확약"),
    # 계약 단계 제출은 흔하다. 입찰·제안·참가 단계에 요구하는 문장만 따로 센다.
    "확약(입찰단계)": re.compile(r"(?:입찰|제안서|참가|등록)[^\n]{0,30}(?:제조사|제조자|공급|기술지원)[^\n]{0,20}확약"
                                r"|(?:제조사|제조자|공급|기술지원)[^\n]{0,20}확약[^\n]{0,30}(?:입찰서|제안서|참가|등록)"),
    "모델명": re.compile(r"모델명|모델\s*:"), "직접생산": re.compile(r"직접생산"),
    "소기업": re.compile(r"소기업"), "소상공인": re.compile(r"소상공인"), "중소기업자간": re.compile(r"중소기업자\s*간"),
    "실적": re.compile(r"납품실적|제조실적|이행실적|실적"), "공동수급": re.compile(r"공동수급"),
    "지역제한": re.compile(r"소재지|지역제한"), "사전규격": re.compile(r"사전규격"),
}
SPEC_NAME = re.compile(r"규격|사양|시방|과업|명세|제안요청|용도|물품내역|세부내역|내역서")
NOTICE_NAME = re.compile(r"공고")


def extract(path: Path, ext: str) -> tuple[str | None, str | None, dict]:
    """(글, 실패 이유, 덧정보). 파일을 실행하지 않고 읽기만 한다."""
    info: dict = {}
    try:
        if ext in ("hwp", "hwpx"):
            import unhwp
            return unhwp.extract_text(str(path)), None, info
        if ext == "pdf":
            import pymupdf
            doc = pymupdf.open(str(path))
            parts, scan_pages = [], 0
            for page in doc:
                t = page.get_text()
                parts.append(t)
                if len(t.strip()) < 30 and page.get_images():
                    scan_pages += 1
            info = {"pages": doc.page_count, "scan_like_pages": scan_pages}
            text = "\n".join(parts)
            info["fffd"] = text.count("�")
            return text, None, info
        if ext == "zip":
            names = []
            with zipfile.ZipFile(path) as z:
                for zi in z.infolist():
                    n = zi.filename
                    if not (zi.flag_bits & 0x800):
                        try:
                            n = n.encode("cp437").decode("cp949")
                        except (UnicodeEncodeError, UnicodeDecodeError):
                            pass
                    names.append(n)
            info = {"members": names, "member_exts": dict(Counter(ext_of(n) for n in names if not n.endswith("/")))}
            return None, None, info
    except Exception as e:  # noqa: BLE001 - 형식이 깨진 파일은 많고, 이유만 적고 넘어간다
        return None, f"{type(e).__name__}: {str(e)[:120]}", info
    return None, "글자 뽑기 안 함(형식)", info


def file_ext(fr: dict) -> str:
    e = ext_of(fr.get("original_filename") or "")
    if e == "?":
        e = {"pdf": "pdf", "ole": "hwp", "zip-container": "zip"}.get(fr.get("magic"), "?")
    return e


def cmd_hints(a) -> None:
    pool = json.loads(POOL_JSON.read_text(encoding="utf-8"))["pool"]
    hints = json.loads(HINTS_JSON.read_text(encoding="utf-8")) if HINTS_JSON.exists() else {}
    for f in pool:
        bid = f"{f['no']}-{f['ord']}"
        d = RAW / bid if (RAW / bid / "meta.json").exists() else POOL_DIR / bid
        if not (d / "meta.json").exists() or bid in hints:
            continue
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        files = []
        for fr in meta.get("files", []):
            ext = file_ext(fr)
            text, err, info = extract(d / fr["saved_as"], ext)
            name = fr.get("original_filename") or ""
            role = "spec" if SPEC_NAME.search(name) else ("notice" if NOTICE_NAME.search(name) else "other")
            row = {"seq": fr["seq"], "name": name, "ext": ext, "role": role, "error": err, **info}
            if text is not None:
                row["chars"] = len(text)
                row["brands"] = dict(Counter(m.group(0) for m in BRAND.finditer(text)).most_common(15))
                row["terms"] = {k: len(r.findall(text)) for k, r in TERMS.items() if r.search(text)}
            files.append(row)
        hints[bid] = {"files": files}
        print(bid, [(x["ext"], x["role"], x.get("chars"), sum((x.get("brands") or {}).values())) for x in files])
    HINTS_JSON.write_text(json.dumps(hints, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- select

def file_facts(meta: dict, hint: dict) -> dict:
    """notices.csv에 쓸 파일 사실과 고르기용 표시를 함께 만든다."""
    exts = Counter()
    zip_inner = Counter()
    facts, flags = [], []
    notice_exts = []
    for fr, hf in zip(meta.get("files", []), hint.get("files", [])):
        e = hf["ext"]
        exts[e] += 1
        if hf["role"] == "notice":
            notice_exts.append(e)
        if e == "zip":
            zip_inner.update(hf.get("member_exts") or {})
        if e == "pdf" and hf.get("pages") and hf.get("scan_like_pages", 0) >= max(1, hf["pages"] // 2):
            facts.append(f"PDF '{hf['name'][:30]}' 쪽 대부분에 글자가 거의 없음(스캔으로 보임)")
            flags.append("scan")
        if e in ("hwp", "hwpx") and (hf.get("error") or (hf.get("chars") or 0) < 50):
            facts.append(f"{e.upper()} '{hf['name'][:30]}' 글자 뽑기 실패(unhwp)")
            flags.append("unreadable")
        if e == "pdf" and (hf.get("fffd") or 0) > 20:
            facts.append(f"PDF '{hf['name'][:30]}'에 깨진 글자 {hf['fffd']}개")
            flags.append("broken_pdf")
    if exts.get("zip"):
        inner = ", ".join(f"{k} {v}" for k, v in zip_inner.most_common())
        facts.append(f"첨부에 zip {exts['zip']}개(안: {inner or '비어 있음'})")
        flags.append("zip")
    if notice_exts and not any(e in ("hwp", "hwpx") for e in notice_exts):
        facts.append(f"공고문이 {'/'.join(sorted(set(notice_exts)))}로만 있음")
        flags.append("notice_not_hwp")
    fmt = ", ".join(f"{k} {v}" for k, v in sorted(exts.items()))
    if zip_inner:
        fmt += " (zip 안: " + ", ".join(f"{k} {v}" for k, v in zip_inner.most_common()) + ")"
    return {"n": sum(exts.values()), "fmt": fmt, "exts": exts, "facts": facts, "flags": flags,
            "notice_exts": notice_exts}


# 서버·PC·GPU 규격서는 칩 회사와 칩 이름(인텔 Xeon, NVIDIA RTX·H200 등)을 거의 늘 쓴다(무리 200건 중 GPU 칩 이름만
# 60건 넘게 나옴). 이것은 약한 표시로 두고, 완제품 회사·제품군 이름(Dell, HPE, Apple, 삼성전자 등)만 강한 표시로 둔다.
PART_BRAND = re.compile(r"^(인텔|Intel|AMD|엔비디아|NVIDIA|nVidia|Xeon|제온|EPYC|에픽|Core\s?i[3579]|코어\s?i[3579]|"
                        r"Core\s?Ultra|Ryzen|라이젠|Threadripper|스레드리퍼|Mellanox|InfiniBand|NVLink|"
                        r"RTX|Quadro|GeForce|지포스|Blackwell|블랙웰|H100|H200|A100|A6000|L40S?|B200|B100|GB200)$")
# 약한 표시(동등, 계약 단계 확약, 재공고 등)는 흔해서 둘까지는 무난한 쪽에 둔다.
WEAK_MAX_PLAIN = 2


def doc_flags(hint: dict) -> tuple[list[str], list[str]]:
    """(강한 표시, 약한 표시). 까다로움을 가르는 데만 쓴다."""
    strong, weak = [], []
    files = hint.get("files", [])
    spec = [x for x in files if x["role"] in ("spec", "other")]
    names = [k for x in spec for k in (x.get("brands") or {})]
    if any(not PART_BRAND.match(k) for k in names):
        strong.append("brand")
    elif names:
        weak.append("brand_part")
    if any((x.get("terms") or {}).get("동등") or (x.get("terms") or {}).get("동급") for x in spec):
        weak.append("equiv")
    if any((x.get("terms") or {}).get("확약(입찰단계)") for x in files):
        strong.append("pledge_bid_stage")
    elif any((x.get("terms") or {}).get("확약서") for x in files):
        weak.append("pledge")
    return strong, weak


def cmd_select(a) -> None:
    pj = json.loads(POOL_JSON.read_text(encoding="utf-8"))
    hints = json.loads(HINTS_JSON.read_text(encoding="utf-8"))
    latest = load_latest()
    elig, g5_out, failed = [], [], []
    for f in pj["pool"]:
        bid = f"{f['no']}-{f['ord']}"
        e = load_enrich(f)
        if e["g5"]:
            g5_out.append(bid)
            continue
        row0 = latest[f["no"]]
        if str(row0.get("dtilPrdctClsfcNo") or "")[:8] not in IT_CLASSES and not IT_NAME.search(row0.get("bidNtceNm") or ""):
            # 구매 품목 목록에만 IT가 섞인 공고(3차원프린터 등)는 과제의 IT 장비 공고로 보기 어렵다.
            failed.append((bid, f"대표 품목이 IT 아님({row0.get('dtilPrdctClsfcNoNm')})"))
            continue
        d = RAW / bid if (RAW / bid / "meta.json").exists() else POOL_DIR / bid
        if not (d / "meta.json").exists() or bid not in hints:
            failed.append((bid, "첨부를 받지 않음"))
            continue
        meta = json.loads((d / "meta.json").read_text(encoding="utf-8"))
        if not meta.get("files"):
            failed.append((bid, f"첨부 없음({meta.get('stop_reason')})"))
            continue
        if e["region"] and "지역" not in f["restr"]:
            # 목록의 지역 칸은 IT 물품에서 거의 비어 있어, 참가가능지역 오퍼레이션 결과로 지역 제한을 센다.
            f = dict(f, restr=f["restr"] + ["지역"])
            f["api_tricky"] = api_tricky(f)
        ff = file_facts(meta, hints[bid])
        d_strong, d_weak = doc_flags(hints[bid])
        dfl = d_strong + d_weak
        # 유찰 뒤 같은 문서로 다시 낸 재공고(차수 000)는 약한 표시, 내용을 고친 변경공고·차수 증가는 강한 표시.
        is_weak_api = (lambda x: x in WEAK_API or x == "재공고(차수 000)")
        strong = [x for x in f["api_tricky"] if not is_weak_api(x)]
        weak = [x for x in f["api_tricky"] if is_weak_api(x)]
        strong += [x for x in ff["flags"] if x != "notice_not_hwp"] + d_strong
        weak += [x for x in ff["flags"] if x == "notice_not_hwp"] + d_weak
        tricky = bool(strong) or len(weak) > WEAK_MAX_PLAIN
        plain_ok = (not strong and len(weak) <= WEAK_MAX_PLAIN and len(f["restr"]) <= 1
                    and any(x in ("hwp", "hwpx") for x in ff["notice_exts"]))
        f2 = dict(f, dir=str(d), enrich=e, ff=ff, dflags=dfl, dstrong=d_strong, dweak=d_weak, strong=strong, weak=weak,
                  tricky=tricky, plain_ok=plain_ok,
                  fmt_main=("zip" if ff["exts"].get("zip") else ("hwpx" if ff["exts"].get("hwpx") else
                            ("hwp" if ff["exts"].get("hwp") else "pdf"))),
                  opened=e["opened"])
        elig.append(f2)

    # 유찰 뒤 재공고는 새 공고번호로 다시 나와 같은 구매가 두 번 뽑힐 수 있다. 기관과 공고명이 같으면 하나만 남긴다
    # (개찰 결과가 있는 쪽, 없으면 나중 공고).
    groups: dict[tuple, list] = {}
    for c in elig:
        nm = re.sub(r"\s|\(?재공고\)?|\[?긴급\]?|\(?\d차\)?", "", latest[c["no"]].get("bidNtceNm") or "")
        groups.setdefault((latest[c["no"]].get("dminsttNm"), nm), []).append(c)
    dup_out = []
    keep = []
    for g in groups.values():
        g.sort(key=lambda c: (c["opened"], latest[c["no"]].get("bidNtceDt") or ""), reverse=True)
        keep.append(g[0])
        dup_out += [f"{c['no']}-{c['ord']}" for c in g[1:]]
    elig = sorted(keep, key=lambda c: c["no"])

    keys_core = ["item", "method", "band", "fmt_main", "boundary", "opened"]
    keys_rest = ["org", "band", "method", "item", "fmt_main", "boundary"]

    def pick(group, n, keys):
        tr = [c for c in group if c["tricky"]]
        pl = [c for c in group if not c["tricky"] and c["plain_ok"]]
        half = n // 2
        # 개찰 결과가 있는 공고를 조금 앞세운다(정답 비교 뒤 실제 결과와 대조할 수 있게).
        pref = (lambda c: 0.5 if c["opened"] else 0.0)
        t = greedy(tr, half, keys, prefer=pref)
        p = greedy(pl, n - half, keys, chosen=t, prefer=pref)
        if len(p) < n - half:  # 무난한 것이 모자라면 까다로운 것으로 채운다
            t += greedy([c for c in tr if c not in t], n - half - len(p), keys, chosen=t + p, prefer=pref)
        if len(t) < half:
            p += greedy([c for c in pl if c not in p], half - len(t), keys, chosen=t + p, prefer=pref)
        return t + p

    core = pick([c for c in elig if c["core"]], FINAL_CORE, keys_core)
    rest = pick([c for c in elig if not c["core"]], FINAL_SPREAD, keys_rest)
    if len(core) < FINAL_CORE:  # 핵심이 모자라면 넓게 퍼뜨린 쪽에서 채운다
        rest += pick([c for c in elig if not c["core"] and c not in rest], FINAL_CORE - len(core), keys_rest)
    chosen = sorted(core + rest, key=lambda c: (not c["core"], c["no"]))

    if not a.dry_run:
        keep_ids = {f"{c['no']}-{c['ord']}" for c in chosen}
        for d in sorted(RAW.glob("R*-*")):
            if d.is_dir() and d.name not in keep_ids and (d / "meta.json").exists() and not (POOL_DIR / d.name).exists():
                # 기준을 고쳐 다시 고르면 빠지는 공고가 생긴다. 이 스크립트가 옮긴 폴더만 무리로 되돌린다.
                shutil.move(str(d), str(POOL_DIR / d.name))
                for c in elig:
                    if f"{c['no']}-{c['ord']}" == d.name:
                        c["dir"] = str(POOL_DIR / d.name)
    rows, results = [], {}
    for c in chosen:
        bid = f"{c['no']}-{c['ord']}"
        row = latest[c["no"]]
        src = Path(c["dir"])
        dst = RAW / bid
        if src != dst and not dst.exists() and not a.dry_run:
            shutil.move(str(src), str(dst))
        if not a.dry_run:
            mp = dst / "meta.json"
            meta = json.loads(mp.read_text(encoding="utf-8"))
            meta["notice_api"] = {
                "source": f"{g2b_api.BID}/getBidPblancListInfoThngPPSSrch02 (공고게시일 기준 목록, 마지막 차수)",
                "row": {k: v for k, v in row.items() if k not in PERSONAL_FIELDS},
                "license_limit": c["enrich"]["license"], "participation_regions": c["enrich"]["region"],
            }
            meta["selection"] = {"group": "core" if c["core"] else "spread", "tricky": c["tricky"]}
            mp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        reasons = []
        if c["core"]:
            reasons.append(f"대학·연구소 {c['item']}" + ("" if c["boundary"] else f", {c['amount_src']} {fmt_won(c['amount'])}"))
        for x in c["api_tricky"]:
            if x == "첨부에 zip":
                continue  # 파일 사실 쪽에서 안 내용까지 적는다
            if "경계" in x:
                reasons.append(f"{c['amount_src']} {fmt_won(c['amount'])}, {x}")
            elif x == "API 제한 칸 둘 이상":
                reasons.append("API 제한 칸: " + ", ".join(r for r in c["restr"] if r != "공동수급"))
            elif x == "공동수급 허용":
                reasons.append(f"공동수급 {row.get('cmmnSpldmdMethdNm')}")
            else:
                reasons.append(x)
        reasons += c["ff"]["facts"]
        # 낱말 검사가 까다로운 쪽으로 가른 경우만 적는다. 무엇이 나왔는지는 g1 때문에 여기에 쓰지 않는다.
        if c["tricky"] and (c["dstrong"] or (len(c["weak"]) > WEAK_MAX_PLAIN and c["dweak"])):
            reasons.append("첨부 글 낱말 검사로 고름(낱말은 _selection_hints.json)")
        if not c["tricky"]:
            reasons.append(f"API 제한 칸 {len(c['restr'])}개, 금액 {c['band']}, 공고문 {'/'.join(sorted(set(c['ff']['notice_exts'])))}")
        lmt = [f"계약방법={row.get('cntrctCnclsMthdNm')}", f"물품분류제한={row.get('prdctClsfcLmtYn')}",
               f"제조={row.get('mnfctYn')}", f"공동수급={row.get('cmmnSpldmdMethdNm')}"]
        if row.get("rgnLmtBidLocplcJdgmBssNm"):
            lmt.append(f"지역기준={row.get('rgnLmtBidLocplcJdgmBssNm')}")
        if c["enrich"]["region"]:
            lmt.append("참가가능지역=" + "/".join(c["enrich"]["region"]))
        if c["enrich"]["license"]:
            lmt.append("면허제한=" + " | ".join(c["enrich"]["license"]))
        if row.get("dsgntCmptYn") == "Y":
            lmt.append("지명경쟁=Y")
        if row.get("sucsfbidMthdAppStd"):
            lmt.append(f"낙찰기준={row.get('sucsfbidMthdAppStd')}")
        rows.append({
            "공고번호": c["no"], "차수": c["ord"], "공고명": row.get("bidNtceNm"),
            "공고기관": row.get("ntceInsttNm"), "수요기관": row.get("dminsttNm"), "기관 종류": c["org"],
            "품목(세부품명)": f"{row.get('dtilPrdctClsfcNoNm')}({row.get('dtilPrdctClsfcNo')})",
            "금액": c["amount"] or "", "금액 칸": c["amount_src"], "배정예산": row.get("asignBdgtAmt"),
            "계약 방식": row.get("sucsfbidMthdNm"), "API 제한 표시": "; ".join(lmt),
            "공고 종류": row.get("ntceKindNm"), "공고일": row.get("bidNtceDt"), "마감일": row.get("bidClseDt"),
            "개찰일": row.get("opengDt"), "첨부 수": c["ff"]["n"], "첨부 형식": c["ff"]["fmt"],
            "까다로움": "까다로운" if c["tricky"] else "무난한", "묶음": "회사 주력(대학·연구소)" if c["core"] else "넓게",
            "고른 이유": " / ".join(reasons), "나라장터 주소": row.get("bidNtceDtlUrl"),
        })
        e = c["enrich"]
        first = next((b for b in e["bids"] if str(b.get("opengRank")) == "1"), None)
        rec = {"opened": e["opened"], "n_bidders": e["n_bidders"],
               "progress": [r.get("progrsDivCdNm") for r in e["result"]]}
        if first and str(first.get("prcbdrBizno")) in G5_BIZNO:
            rec["first"] = None
            rec["first_note"] = "g5 관련 회사라 적지 않음"
        elif first:
            rec["first"] = {"name": first.get("prcbdrNm"), "amount": first.get("bidprcAmt"), "rate": first.get("bidprcrt")}
        results[bid] = rec
    if a.dry_run:
        print("dry-run: 옮기거나 쓰지 않음")
    else:
        with NOTICES_CSV.open("w", newline="", encoding="utf-8-sig") as fp:
            w = csv.DictWriter(fp, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)
        RESULTS_JSON.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        (API_DIR / "select_log.json").write_text(json.dumps(
            {"made_at": datetime.now().isoformat(timespec="seconds"), "eligible": len(elig),
             "g5_excluded": g5_out, "failed": failed, "same_purchase_dropped": dup_out},
            ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"고름 {len(chosen)}건(핵심 {len(core)}, 넓게 {len(rest)}), 자격 {len(elig)}, g5 제외 {len(g5_out)}, 실패 {len(failed)}")
    for k in ["org", "band", "method", "item", "fmt_main", "tricky", "core", "opened"]:
        print(" ", k, Counter(str(c[k]) for c in chosen).most_common())
    print("  boundary", Counter(str(c["boundary"]) for c in chosen).most_common())
    print("  amended", sum(c["amended"] for c in chosen), "restr", Counter(r for c in chosen for r in c["restr"]).most_common())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("openings")
    p.add_argument("--sleep", type=float, default=1.0)
    sub.add_parser("pool")
    p = sub.add_parser("enrich")
    p.add_argument("--sleep", type=float, default=1.0)
    p = sub.add_parser("fetch")
    p.add_argument("--sleep", type=float, default=1.0)
    p.add_argument("--max-total-gb", type=float, default=3.0)
    sub.add_parser("hints")
    p = sub.add_parser("select")
    p.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    {"openings": cmd_openings, "pool": cmd_pool, "enrich": cmd_enrich, "fetch": cmd_fetch, "hints": cmd_hints, "select": cmd_select}[a.cmd](a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
