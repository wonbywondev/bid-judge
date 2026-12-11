"""나라장터 사전규격(물품)의 업체 의견과 기관 답변을 받아 IT 장비 것만 고른다.

독소조항을 우리가 공고에서 뽑지 않고, 업체가 사전규격 단계에서 실제로 문제 삼은 의견과
기관이 그것을 받아들였는지를 사례로 모으려는 것이다(작업 로그 bj-261211-01, bj-261211-09).

    .venv/bin/python scripts/prespec_opinions.py fetch --from 202401 --to 202611
    .venv/bin/python scripts/prespec_opinions.py pick

- fetch: 달마다 사전규격 목록과 의견 목록을 data/raw/_prespec/에 받는다. 이미 받은 달은 건너뛴다.
- pick: IT 장비 사전규격에 달린 의견을 research/toxic-cases/prespec/에 모은다.
- 개인정보(담당 공무원·의견 작성자의 이름, 전화, 이메일, 사업자등록번호)는 받는 즉시 버리고,
  의견 본문 속 전화번호·이메일 꼴도 가린다.
- 받아 둔 공고(data/raw의 60건과 _pool)와 이어진 사전규격은 pick에서 뺀다. 정답 10건(g1)과
  도구 평가에 쓸 공고의 정보가 미리 새지 않게 하려는 것이다.
"""

from __future__ import annotations

import argparse
import calendar
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from g2b_api import ApiError, Client, items_of  # noqa: E402
from fetch_g2b_attachments import UA, parse_filename, safe_name, sniff  # noqa: E402
from sample_bids import EXCLUDE_NAME, IT_CLASSES, extract, ext_of  # noqa: E402

PROJECT = Path(__file__).resolve().parent.parent
BASE = "https://apis.data.go.kr/1230000/ao/HrcspSsstndrdInfoService"
OP_SPEC = "getPublicPrcureThngInfoThng"
OP_OPINION = "getPublicPrcureThngOpinionInfoThng"
RAW = PROJECT / "data/raw/_prespec"
OUT = PROJECT / "research/toxic-cases/prespec"
ROWS = 999

SPEC_KEEP = ("bfSpecRgstNo", "prdctClsfcNoNm", "orderInsttNm", "rlDminsttNm", "rgstDt", "rcptDt",
             "opninRgstClseDt", "prdctDtlList", "bidNtceNoList", "asignBdgtAmt", "dlvrDaynum",
             "dlvrTmlmtDt", "swBizObjYn", "specDocFileUrl1", "specDocFileUrl2", "specDocFileUrl3",
             "specDocFileUrl4", "specDocFileUrl5")
OPINION_KEEP = ("bfSpecRgstNo", "refNo", "opninTitl", "mkngCorpNm", "inptDt", "opninNo", "rplyNo",
                "opninCntnts", "specDocOpninFileUrl1", "specDocOpninFileUrl2", "specDocOpninFileUrl3",
                "specDocOpninFileUrl4", "specDocOpninFileUrl5")
BIZ_NO = re.compile(r"^\d{3}-\d{2}-\d{5}$")
PHONE = re.compile(r"(?<!\d)(0\d{1,2})[-. )]?\d{3,4}[-. ]?\d{4}(?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
# 기관 답변에 담당자가 "홍길동 과장"처럼 이름을 적는다. 이름 뒤에 직급이 붙은 꼴만 가린다.
# 이름은 앞이 띄어 쓴 낱말 하나여야 한다. 앞뒤를 보지 않으면 '정보통신부장관'의 '정보통신',
# '하자 책임'의 '하자', '안녕하세요 담당자님'의 '녕하세요'까지 가려졌다(2026-12-11 전체 27,345줄에서 확인).
NAME_TITLE = re.compile(r"(?<![가-힣])([가-힣]{2,4})(\s?(?:과장|주무관|대리|팀장|차장|부장(?!관)|실장|사원|주임|담당자|연구원|"
                        r"행정원|선생님|교수)(?:님|입니다|께|에게|드림|[\s(),.]|$))")
NOT_NAME = {"관련", "해당", "추가", "구매", "계약", "업무", "사업", "기관", "발주", "담당", "기술", "영업", "입찰", "규격",
            "물품", "조달", "행정", "총무", "재무", "회계", "경영", "전산", "정보", "시설", "현장", "본사", "기타", "각", "경우"}
# 서명란: '구매지원본부 권○○입니다', '상담센터 이○○ 드림'(2024-01~2026-03 시험에서 가림을 빠져나간 꼴).
NAME_SIGN = re.compile(r"((?:팀|부|과|실|센터|본부|처|단|원|회|소|담당자|담당|주무관)\s)([가-힣]{2,4})(\s?(?:입니다|드림|올림|배상))")
ORG_END = re.compile(r"(팀|부|과|실|센터|본부|처|단|원|회|소|청|교|사)$")


def hide_title(m: re.Match) -> str:
    word = m.group(1)
    if word in NOT_NAME or ORG_END.search(word):
        return m.group(0)
    return "<이름 가림>" + m.group(2)


def hide_sign(m: re.Match) -> str:
    return m.group(0) if ORG_END.search(m.group(2)) else m.group(1) + "<이름 가림>" + m.group(3)



def months(a: str, b: str) -> list[str]:
    y, m = int(a[:4]), int(a[4:])
    out = []
    while f"{y:04d}{m:02d}" <= b:
        out.append(f"{y:04d}{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def fetch_all(c: Client, op: str, ym: str) -> list[dict]:
    y, m = int(ym[:4]), int(ym[4:])
    last = calendar.monthrange(y, m)[1]
    params = {"inqryDiv": "1", "inqryBgnDt": f"{ym}010000", "inqryEndDt": f"{ym}{last:02d}2359",
              "numOfRows": str(ROWS)}
    rows, page = [], 1
    while True:
        body = c.get(BASE, op, {**params, "pageNo": str(page)})["response"]["body"]
        got = items_of(body)
        rows.extend(got)
        total = int(body.get("totalCount") or 0)
        if not got or page * ROWS >= total:
            return rows
        page += 1


def clean_spec(r: dict) -> dict:
    return {k: r.get(k) for k in SPEC_KEEP}


def clean_opinion(r: dict) -> dict:
    x = {k: r.get(k) for k in OPINION_KEEP}
    if BIZ_NO.match(str(x.get("refNo") or "")):
        x["refNo"] = None
    for k in ("opninCntnts", "opninTitl"):
        text = x.get(k)
        if text:
            text = NAME_TITLE.sub(hide_title, EMAIL.sub("<이메일 가림>", PHONE.sub("<전화 가림>", text)))
            x[k] = NAME_SIGN.sub(hide_sign, text)
    return x


def cmd_fetch(a):
    RAW.mkdir(parents=True, exist_ok=True)
    c = Client(sleep=0.5)
    try:
        for ym in months(a.frm, a.to):
            for op, kind, clean in ((OP_SPEC, "specs", clean_spec), (OP_OPINION, "opinions", clean_opinion)):
                path = RAW / f"{kind}-{ym}.jsonl"
                if path.exists():
                    continue
                rows = [clean(r) for r in fetch_all(c, op, ym)]
                tmp = path.with_suffix(".tmp")
                tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
                tmp.rename(path)
                print(f"{ym} {kind} {len(rows)}건", flush=True)
    except ApiError as e:
        print(f"멈춤: {e}", flush=True)
    finally:
        print("오늘 쓴 호출:", c.used())
        c.close()


def held_notices() -> tuple[set[str], set[str]]:
    """받아 둔 공고(60건과 _pool)의 공고번호와 사전규격번호."""
    bids, specs = set(), set()
    for meta in list((PROJECT / "data/raw").glob("R*/meta.json")) + list((PROJECT / "data/raw/_pool").glob("R*/meta.json")):
        m = json.loads(meta.read_text(encoding="utf-8"))
        bids.add(m.get("bid_no") or meta.parent.name.split("-")[0])
        s = (m.get("notice_api") or {}).get("bfSpecRgstNo")
        if s:
            specs.add(s)
    return bids, specs


def it_kind(spec: dict) -> str | None:
    name = spec.get("prdctClsfcNoNm") or ""
    if EXCLUDE_NAME.search(name):
        return None
    for cls in re.findall(r"\^(\d{8})\d*\^", spec.get("prdctDtlList") or ""):
        if cls in IT_CLASSES:
            return IT_CLASSES[cls]
    return "이름" if PRESPEC_NAME.search(name) and not PRESPEC_NOT.search(name) else None


# 사전규격 품명은 공고명보다 넓어서 sample_bids의 IT_NAME을 그대로 쓰면 PCR 장비, PC암거,
# 모니터링 시스템, LED 디스플레이가 섞인다(2024-01~2025-02 시험에서 '이름'으로 든 101건을 읽고 정함).
PRESPEC_NAME = re.compile(r"서버|GPU|워크스테이션|Workstation|노트북|스토리지|디스크어레이|(?:전산|연산|계산|컴퓨팅|해석)\S*\s?클러스터|HPC|"
                          r"데스크톱|데스크탑|태블릿|컴퓨터|PC(?![A-Za-z])", re.I)
PRESPEC_NOT = re.compile(r"소프트웨어|솔루션|모니터링|어플리케이션|애플리케이션|PCR|중합효소|맨홀|암거|PC실|"
                         r"스위치|방화벽|VPN|교환기|키오스크|비디오서버|단층|연구 용역|개발 연구|UPS|무정전|축전지")


def cmd_pick(_a):
    specs = {}
    for p in sorted(RAW.glob("specs-*.jsonl")):
        for line in p.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            specs[r["bfSpecRgstNo"]] = r
    # 앞서 받은 달에도 지금의 가림 규칙을 다시 건다.
    opinions = [clean_opinion(json.loads(l)) for p in sorted(RAW.glob("opinions-*.jsonl"))
                for l in p.read_text(encoding="utf-8").splitlines()]
    bids, held_specs = held_notices()
    n = Counter()
    picked: dict[str, dict] = {}
    for o in opinions:
        n["의견 줄"] += 1
        s = specs.get(o["bfSpecRgstNo"])
        if not s:
            n["사전규격 목록에 없음"] += 1
            continue
        kind = it_kind(s)
        if not kind:
            continue
        linked = set(filter(None, (s.get("bidNtceNoList") or "").split(",")))
        if s["bfSpecRgstNo"] in held_specs or linked & bids:
            n["받아 둔 공고와 이어져 뺌"] += 1
            continue
        if re.search(r"일렉테리어|브레인웨어", o.get("mkngCorpNm") or ""):
            n["회사 관련이라 뺌(g5)"] += 1
            continue
        e = picked.setdefault(s["bfSpecRgstNo"], {"spec": s, "it": kind, "opinions": [], "replies": []})
        (e["replies"] if is_reply(o, s) else e["opinions"]).append(o)
        n["IT 의견 줄"] += 1
    OUT.mkdir(parents=True, exist_ok=True)
    rows = sorted(picked.values(), key=lambda e: e["spec"].get("rgstDt") or "")
    for e in rows:
        text = " ".join((o.get("opninTitl") or "") + " " + (o.get("opninCntnts") or "") for o in e["opinions"])
        e["flags"] = sorted({name for name, rx in FLAGS.items() if rx.search(text)})
        e["reviewers"] = sorted({(o.get("mkngCorpNm") or "").strip() for o in e["opinions"]
                                 if REVIEWER.search(o.get("mkngCorpNm") or "")})
        words = [reply_word(r.get("opninCntnts") or "") for r in e["replies"]]
        e["reply_word"] = ", ".join(dict.fromkeys(words)) if words else "답변 없음"
    (OUT / "it-opinions.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    n["IT 사전규격(의견 있음)"] = len(rows)
    n["그중 기관 답변 있음"] = sum(1 for r in rows if r["replies"])
    n["그중 제조사·모델 낱말 있음"] = sum(1 for r in rows if "제조사·모델" in r["flags"])
    n["그중 진흥원·협회가 낸 의견 있음"] = sum(1 for r in rows if r["reviewers"])
    write_report(rows, n)
    print(json.dumps(n, ensure_ascii=False, indent=1))


# 업체가 아니라 진흥원·협회가 '검토의견 및 이행권고서'로 낸 의견을 따로 본다
# (예: 한국컴퓨팅산업협회 "구매규격서 검토의견 및 이행권고서", 정보통신산업진흥원 SW수발주제도상담센터).
REVIEWER = re.compile(r"진흥원|협회|협동조합|중앙회")

# 의견에 어떤 낱말이 나오는지만 표시한다. 독소조항인지는 판정하지 않는다.
FLAGS = {
    "제조사·모델": re.compile(r"특정|독소|독점|단일|유리|제조사|모델|브랜드|상표|동등|동급|호환|완제품|확약|"
                         r"인텔|Intel|AMD|엔비디아|NVIDIA|Nvidia|\bDell\b|델 |HPE|레노버|Lenovo|삼성|애플|Apple|시스코|Cisco",
                         re.I),
    "참가자격": re.compile(r"직접생산|직생|실적|인증|면허|지역|자격|등록"),
    "납기·수량": re.compile(r"납기|납품기한|딜리버리|공급 지연|재고"),
}


def is_reply(o: dict, spec: dict) -> bool:
    if str(o.get("rplyNo") or "0") not in ("0", ""):
        return True
    # 기관이 답변 칸 대신 새 의견으로 답을 단 경우가 있다(예: 1406741 제주대학교).
    corp = re.sub(r"\s", "", o.get("mkngCorpNm") or "")
    agencies = [re.sub(r"\s", "", spec.get(k) or "") for k in ("rlDminsttNm", "orderInsttNm")]
    return bool(corp) and any(a and (corp in a or a in corp) for a in agencies)


REPLY_PART = re.compile(r"일부\s?수용|부분\s?수용|일부\s?반영")
REPLY_NO = re.compile(r"미수용|불수용|수용\s?불가|수용하기\s?어렵|반영\s?불가|반영하기\s?어렵|미반영|원안\s?유지|기존\s?규격\s?유지|"
                      r"유지하겠|유지합니다|불가합니다|불가함|어렵습니다|어려운 점|어려움|곤란|"
                      r"(?:인정|허용|변경|반영|수용)하지\s?않|(?:수용|반영|변경)\S{0,2}\s?어려")
REPLY_YES = re.compile(r"수용|반영하|반영함|반영되|삭제하|삭제함|변경하|변경함|변경되|수정하|수정함|완화|허용|제안 가능")


def reply_word(text: str) -> str:
    """기관 답변 글에 나온 낱말로만 가른다. 내용이 첨부에만 있으면 '글에 낱말 없음'."""
    if REPLY_PART.search(text):
        return "일부 수용"
    no = REPLY_NO.search(text)
    # '수용 불가'의 '수용'을 수용으로 세지 않게 미수용 낱말을 지운 뒤에 본다.
    yes = REPLY_YES.search(REPLY_NO.sub(" ", text))
    if no and yes:
        return "섞임"
    if no:
        return "미수용"
    if yes:
        return "수용"
    return "글에 낱말 없음"


def cut(s: str | None, n: int) -> str:
    s = re.sub(r"\s+", " ", s or "").strip().replace("|", "\\|")
    return s if len(s) <= n else s[:n] + "…"


def write_report(rows: list[dict], n: Counter):
    lines = ["# 사전규격 의견: IT 장비 (자동 생성, `scripts/prespec_opinions.py pick`)", "",
             "> 업체가 나라장터 사전규격에 낸 의견과 기관 답변이다. 우리가 독소조항이라고 판정한 것이 아니다.",
             "> '낱말' 칸은 의견에 그 낱말이 나왔다는 표시이고, '답변' 칸은 기관 답변에 나온 낱말(수용, 미수용 등)로만 가른 것이다.",
             "> 의견·답변 글은 API 원문을 줄여 옮겼고(…), 이름·전화·이메일은 가렸다. 내용이 첨부에만 있는 것이 많다.", "",
             "## 수", ""] + [f"- {k}: {v}" for k, v in n.items()] + [""]
    words = Counter(w for r in rows if "제조사·모델" in r["flags"] for w in r["reply_word"].split(", "))
    lines += ["제조사·모델 낱말이 있는 의견의 답변(사전규격마다 답변 낱말 하나씩, 둘 이상이면 각각 셈): "
              + ", ".join(f"{k} {v}" for k, v in words.most_common()), "",
              "## 제조사·모델 낱말이 있는 의견", "",
              "| 사전규격번호 | 등록일 | 수요기관 | 품명 | IT | 의견(제목: 본문) | 답변 낱말 | 기관 답변 |",
              "|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if "제조사·모델" not in r["flags"]:
            continue
        s = r["spec"]
        op = " / ".join(cut(o.get("opninTitl"), 40) + ": " + cut(o.get("opninCntnts"), 220) for o in r["opinions"][:3])
        rp = " / ".join(cut(x.get("opninCntnts"), 220) for x in r["replies"][:2])
        lines.append(f"| {s['bfSpecRgstNo']} | {(s.get('rgstDt') or '')[:10]} | {cut(s.get('rlDminsttNm'), 20)} | "
                     f"{cut(s.get('prdctClsfcNoNm'), 40)} | {r['it']} | {op} | {r['reply_word']} | {rp} |")
    by = Counter(name for r in rows for name in r["reviewers"])
    lines += ["", "## 진흥원·협회가 낸 의견", "",
              "의견을 낸 곳: " + ", ".join(f"{k} {v}" for k, v in by.most_common()), "",
              "| 사전규격번호 | 등록일 | 수요기관 | 품명 | IT | 낸 곳 | 의견 제목 | 답변 낱말 | 기관 답변 |",
              "|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        if not r["reviewers"]:
            continue
        s = r["spec"]
        titles = " / ".join(dict.fromkeys(cut(o.get("opninTitl"), 40) for o in r["opinions"]
                                          if REVIEWER.search(o.get("mkngCorpNm") or "")))
        rp = " / ".join(cut(x.get("opninCntnts"), 160) for x in r["replies"][:2])
        lines.append(f"| {s['bfSpecRgstNo']} | {(s.get('rgstDt') or '')[:10]} | {cut(s.get('rlDminsttNm'), 20)} | "
                     f"{cut(s.get('prdctClsfcNoNm'), 40)} | {r['it']} | {', '.join(r['reviewers'])} | {titles} | "
                     f"{r['reply_word']} | {rp} |")
    (OUT / "it-opinions.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def ooxml_text(path: Path, ext: str) -> tuple[str | None, str | None, dict]:
    """업체 이의제기는 엑셀·워드로도 온다. XML을 파서에 넘기지 않고 글자 칸만 정규식으로 읽는다."""
    import html
    import zipfile

    def runs(xml: str, tag: str) -> str:
        return "".join(html.unescape(t) for t in re.findall(rf"<{tag}(?:\s[^>]*)?>([^<]*)</{tag}>", xml))

    try:
        with zipfile.ZipFile(path) as z:
            if sum(i.file_size for i in z.infolist()) > 50_000_000:
                return None, "압축을 풀면 50MB를 넘음", {}
            if ext == "docx":
                xml = z.read("word/document.xml").decode("utf-8", "replace")
                return "\n".join(runs(p, "w:t") for p in xml.split("</w:p>")), None, {}
            names = z.namelist()
            shared = []
            if "xl/sharedStrings.xml" in names:
                shared = [runs(si, "t") for si in re.findall(r"<si>(.*?)</si>",
                                                              z.read("xl/sharedStrings.xml").decode("utf-8", "replace"), re.S)]
            lines = []
            for sheet in sorted(n for n in names if re.match(r"xl/worksheets/sheet\d+\.xml$", n)):
                xml = z.read(sheet).decode("utf-8", "replace")
                for row in re.findall(r"<row[^>]*>(.*?)</row>", xml, re.S):
                    cells = []
                    for attrs, inner in re.findall(r"<c([^>]*)>(.*?)</c>", row, re.S):
                        v = re.search(r"<v>([^<]*)</v>", inner)
                        if 't="s"' in attrs and v and v.group(1).isdigit() and int(v.group(1)) < len(shared):
                            cells.append(shared[int(v.group(1))])
                        elif 't="inlineStr"' in attrs:
                            cells.append(runs(inner, "t"))
                        elif v:
                            cells.append(v.group(1))
                    if any(c.strip() for c in cells):
                        lines.append(" | ".join(c.strip() for c in cells if c.strip()))
            return "\n".join(lines), None, {}
    except (zipfile.BadZipFile, KeyError) as e:
        return None, f"{type(e).__name__}: {e}", {}


FILES = RAW / "files"
# 규격(제조사·모델 조항)을 보는 곳만. 한국정보통신공사협회는 공사업 면허와 산업안전 의견이라 첨부를 받지 않는다.
SPEC_REVIEWER = re.compile(r"컴퓨팅산업협회|정보통신산업진흥원|정보보호산업협회|네트워크산업협회")
TEXT = OUT / "text"


def cmd_files(_a):
    """규격을 보는 진흥원·협회의 의견과 제조사·모델 낱말이 있는 의견에 붙은 첨부(의견서, 답변서)를 받아 글자를 뽑는다.

    원본은 data/raw(git 밖)에, 이름·전화·이메일을 가린 글은 research/toxic-cases/prespec/text/에 둔다.
    """
    import time
    import httpx

    rows = [json.loads(l) for l in (OUT / "it-opinions.jsonl").read_text(encoding="utf-8").splitlines()]
    n = Counter()
    with httpx.Client(headers={"User-Agent": UA}, timeout=httpx.Timeout(60.0, connect=15.0),
                      follow_redirects=True) as http:
        for r in rows:
            if not ("제조사·모델" in r["flags"] or any(SPEC_REVIEWER.search(x) for x in r["reviewers"])):
                continue
            spec_no = r["spec"]["bfSpecRgstNo"]
            for o in r["opinions"] + r["replies"]:
                for i in range(1, 6):
                    url = o.get(f"specDocOpninFileUrl{i}")
                    if not url:
                        continue
                    tag = f"{o.get('opninNo')}-{o.get('rplyNo') or 0}-{i}"
                    folder = FILES / spec_no
                    had = list(folder.glob(f"{tag}_*"))
                    if had:
                        path, name = had[0], had[0].name.split("_", 1)[1]
                        if (TEXT / spec_no / (path.name + ".txt")).exists():
                            n["이미 받음"] += 1
                            continue
                    else:
                        try:
                            res = http.get(url)
                        except httpx.HTTPError as e:
                            n[f"실패 {type(e).__name__}"] += 1
                            continue
                        time.sleep(0.4)
                        if res.status_code != 200 or sniff(res.content[:8]) == "html":
                            n[f"실패 {res.status_code}"] += 1
                            continue
                        name = safe_name(parse_filename(res.headers.get("content-disposition")) or f"file{i}")
                        folder.mkdir(parents=True, exist_ok=True)
                        path = folder / f"{tag}_{name}"
                        path.write_bytes(res.content)
                        n["받음"] += 1
                    ext = ext_of(name)
                    text, err, _ = ooxml_text(path, ext) if ext in ("xlsx", "docx") else extract(path, ext)
                    if not text:
                        n["글자 못 뽑음(" + ext + ")"] += 1
                        continue
                    masked = clean_opinion({"opninCntnts": text})["opninCntnts"]
                    out = TEXT / spec_no / (path.name + ".txt")
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_text(masked, encoding="utf-8")
                    n["글자 뽑음"] += 1
    print(json.dumps(n, ensure_ascii=False, indent=1))


# 첨부 글에서 옮길 줄. 문제 조항인지는 판정하지 않고, 이 낱말이 있는 줄과 앞뒤만 원문 그대로 옮긴다.
CASE_WORD = re.compile(r"특정\s?(?:규격|제조|업체|제품|모델|벤더|사|브랜드|회사)|독점|단일\s?(?:제품|모델|업체)|불공정|"
                       r"(?:제조사|모델)[^\n]{0,20}(?:한정|제한|유리|명시)|동등\s?이상[^\n]{0,20}(?:불가|인정)|공정\s?규격")
# 협회 검토의견서의 표: '검토사항 / 요청사항(사유)'부터 '의견이 등록된 경우' 앞까지.
REVIEW_TABLE = re.compile(r"검토사항\s*\n\s*요청사항\(사유\)(.*?)(?:\n\s*2\.\s*의견이 등록된 경우|\Z)", re.S)
# 답변에 붙은 수정 제안요청서·규격서는 사례가 아니라 공고 본문이라 뺀다.
NOT_CASE_FILE = re.compile(r"제안요청서|규격서|과업지시서|과업내용서|RFP|시방서")
CASE_FILE_OK = re.compile(r"의견|검토|회신|답변|권고|처리")
BOILERPLATE_SPECS = 5


def cmd_cases(_a):
    """받은 첨부 글에서 사례 구간을 뽑아 research/toxic-cases/prespec/cases.md로 쓴다."""
    rows = {json.loads(l)["spec"]["bfSpecRgstNo"]: json.loads(l)
            for l in (OUT / "it-opinions.jsonl").read_text(encoding="utf-8").splitlines()}
    texts: dict[str, list[tuple[str, str]]] = {}
    for d in sorted(TEXT.iterdir()) if TEXT.exists() else []:
        for f in sorted(d.glob("*.txt")):
            name = f.name.split("_", 1)[-1]
            if NOT_CASE_FILE.search(name) and not CASE_FILE_OK.search(name):
                continue
            texts.setdefault(d.name, []).append((f.name, f.read_text(encoding="utf-8")))
    # 여러 사전규격의 첨부에 똑같이 나오는 줄은 안내문·법령 발췌라 뺀다.
    seen = Counter()
    for spec_no, files in texts.items():
        seen.update({ln.strip() for _, t in files for ln in t.splitlines() if ln.strip()})
    common = {ln for ln, k in seen.items() if k >= BOILERPLATE_SPECS}

    out = ["# 사전규격 의견 첨부에서 옮긴 구간 (자동 생성, `scripts/prespec_opinions.py cases`)", "",
           "> 의견서·검토의견서·답변서 첨부의 글에서, 특정 규격·제조사·독점·불공정 같은 낱말이 있는 줄과 앞뒤를 원문 그대로 옮겼다.",
           "> 협회 검토의견서는 '검토사항 / 요청사항(사유)' 표를 통째로 옮겼다. 우리가 독소조항이라고 판정한 것이 아니다.",
           f"> 여러 사전규격({BOILERPLATE_SPECS}건 이상)의 첨부에 똑같이 나오는 줄(안내문, 법령 발췌)은 뺐다. 이름·전화·이메일은 가렸다.", ""]
    n = Counter()
    for spec_no in sorted(texts, key=lambda k: (rows.get(k, {}).get("spec", {}).get("rgstDt") or "")):
        r = rows.get(spec_no)
        if not r:
            continue
        blocks, emitted = [], set()
        for fname, t in texts[spec_no]:
            parts = [m.group(1).strip() for m in REVIEW_TABLE.finditer(t)]
            lines = t.splitlines()
            hits = [i for i, ln in enumerate(lines) if ln.strip() not in common and CASE_WORD.search(ln)]
            spans, last = [], -10
            for i in hits:
                if i <= last:
                    continue
                lo, hi = max(0, i - 1), min(len(lines), i + 3)
                spans.append("\n".join(ln for ln in lines[lo:hi] if ln.strip() and ln.strip() not in common))
                last = hi
            body = [x for x in parts + [x for x in spans if not any(x in p for p in parts)] if x not in emitted]
            emitted.update(body)
            if body:
                blocks.append((fname, body[:8]))
        if not blocks:
            continue
        s = r["spec"]
        n["사전규격"] += 1
        n["협회 표 있음"] += any(REVIEW_TABLE.search(t) for _, t in texts[spec_no])
        out += [f"## {spec_no} {cut(s.get('rlDminsttNm'), 30)}: {cut(s.get('prdctClsfcNoNm'), 60)}", "",
                f"- 등록 {(s.get('rgstDt') or '')[:10]}, IT {r['it']}, 의견 낸 곳 {', '.join(r['reviewers']) or '업체'}, "
                f"기관 답변 낱말 {r['reply_word']}", ""]
        for fname, body in blocks:
            out += [f"**{fname[:-4]}**", ""]
            for b in body:
                b = b[:1800] + ("…" if len(b) > 1800 else "")
                out += ["```text", b, "```", ""]
    out[5:5] = ["## 수", ""] + [f"- {k}: {v}" for k, v in n.items()] + [""]
    (OUT / "cases.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print(json.dumps(n, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("--from", dest="frm", required=True)
    f.add_argument("--to", required=True)
    sub.add_parser("pick")
    sub.add_parser("files")
    sub.add_parser("cases")
    a = ap.parse_args()
    {"fetch": cmd_fetch, "pick": cmd_pick, "files": cmd_files, "cases": cmd_cases}[a.cmd](a)


if __name__ == "__main__":
    main()
