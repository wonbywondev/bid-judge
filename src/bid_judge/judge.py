"""판정. ① 참가자격 칸 값 + 근거 인용 + ③ 소기업 참여 판정(F1: LLM 한 번), 같은 칸 값으로 코드가 다시 묶는 판정(code_verdict v2),
② 독소조항 후보, 그리고 근거 인용이 원문에 글자 그대로 있는지 검사(g2)."""
import datetime as dt
import json
import re
from pathlib import Path

from . import llm
from .select import squash, text_of

RULES = Path(__file__).resolve().parent / "rules"
CODE_VER = "v2"  # 2026-12-13 결정(기타자격이 있으면 사람 확인)을 더한 판


# 출처: research/2026-12-12-selector/check_ref.py (FIELDS, judge2가 VALUES로 불러 쓰던 이름으로 둠)
VALUES = {
    "규모제한": ["없음", "중소기업자", "소기업·소상공인", "소상공인만", "기타 신분"],
    "직접생산확인": ["요구", "요구 안 함"],
    "제조공급": ["제조만", "공급 포함", "언급 없음"],
    "지역": ["없음", "있음"],
    "실적": ["없음", "있음"],
    "인증": ["없음", "업체 인증", "물품 인증", "둘 다"],
    "기타자격": ["있음", "없음"],
    "공동수급": ["불허", "공동이행", "분담이행", "공동이행·분담이행", "언급 없음"],
    "확약서": ["없음", "입찰 때", "계약 때", "입찰 때·계약 때"],  # 둘 다 요구하는 공고(2026-12-14 성일 결정 bj-261214-03)
}
VERDICTS = ["가능", "조건부", "불가", "사람 확인"]


# 출처: research/2026-12-12-selector/check_ref.py
def values_of(v):
    """칸 값은 글 하나다. 다만 성일 정답의 규모제한은 문서가 여러 범위로 읽히면 목록으로 둔다(2026-12-14 성일 결정 bj-261214-09)."""
    return list(v) if isinstance(v, list) else [v]


# 출처: research/2026-12-12-selector/check_ref.py
SAME_VALUE = {"언급 없음": "공급 포함"}  # 제조공급에서 둘은 판정에 같은 뜻이라 같게 센다(2026-12-14 성일 결정 bj-261214-48)


# 출처: research/2026-12-12-selector/check_ref.py
def same(gold, pred):
    # 정답이 목록이면 도구 값이 그 가운데 하나일 때 맞음으로 센다
    norm = lambda v: SAME_VALUE.get(v, v)  # noqa: E731  '공급 포함'은 제조공급에만 있어 다른 칸의 '언급 없음'끼리는 그대로 같다
    return norm(pred) in [norm(v) for v in values_of(gold)]


# 출처: research/2026-12-12-selector/judge2.py
KINDS = ["조건부", "불가", "기본요건", "사람 확인"]


# 출처: research/2026-12-12-selector/judge2.py (읽는 파일만 바꿈)
def rules_text():
    """rules.md 5.③ 기본(회사 상황 없이)을 그대로 넣는다. 정답을 만든 서브에이전트가 읽은 규칙과 같은 글이다.
    research에서는 rules.md를 바로 잘라 읽었다. 저장소만으로 돌게 그 절을 rules/qualification.md에 옮겼다."""
    return _rule_file("qualification.md")


# 출처: research/2026-12-12-selector/judge2.py
# 칸 풀이는 정답 지침(ref_brief.md의 값 표)과 같은 글로 둔다. 둘이 다르면 선별과 무관하게 칸 값이 어긋난다
FIELD_HELP = {
    "규모제한": "기업 규모·신분 제한(소기업·소상공인 제한, 중소기업자간 경쟁, 소상공인만, 여성·장애인 등 기타 신분)",
    "직접생산확인": "직접생산확인증명서를 참가 조건으로 요구하는가",
    "제조공급": "물품 '제조'로 등록한 업체만 받는가, '공급' 등록도 받는가",
    "지역": "본점 소재지 등 지역 제한(있으면 detail에 범위와 기준: 본점·주된 영업소, 기준일)",
    "실적": "납품 실적을 참가 조건으로 요구하는가",
    "인증": "참가자격으로 요구하는 인증만. 규격서의 물품 사양 조건은 '물품 인증'으로 치되, 참가자격이 아니라 납품 조건이면 detail에 그렇게 적는다",
    "기타자격": "이 공고에만 붙은 특별한 자격: 업종 등록·신고, 면허, 설명회 참석 등. 부정당 제재·조세포탈·청렴 서약 같은 흔한 결격은 넣지 않는다(기본요건)",
    "공동수급": "공동수급 허용 여부와 방식",
    "확약서": "제조사 공급·기술지원 확약서를 언제 내는가",
}


# 출처: research/2026-12-12-selector/judge2.py
def schema(cite):
    q = {"type": "array", "items": {"type": "string"}}
    field = lambda f: {"type": "object", "additionalProperties": False, "required": ["value", "detail", cite],
                       "properties": {"value": {"type": "string", "enum": VALUES[f]}, "detail": {"type": "string"}, cite: q}}
    return {"type": "object", "additionalProperties": False, "required": ["qualifications", "deadlines", "verdict"],
            "properties": {
                "qualifications": {"type": "object", "additionalProperties": False, "required": list(VALUES),
                                   "properties": {f: field(f) for f in VALUES}},
                "deadlines": {"type": "object", "additionalProperties": False, "required": ["공고일", "증명서기준일", "입찰참가등록마감"],
                              "properties": {k: {"type": "string"} for k in ["공고일", "증명서기준일", "입찰참가등록마감"]}},
                "verdict": {"type": "object", "additionalProperties": False, "required": ["label", "confidence", "reason", "conditions"],
                            "properties": {"label": {"type": "string", "enum": VERDICTS}, "confidence": {"type": "number"},
                                           "reason": {"type": "string"},
                                           "conditions": {"type": "array", "items": {
                                               "type": "object", "additionalProperties": False, "required": ["what", "kind", cite],
                                               "properties": {"what": {"type": "string"}, "kind": {"type": "string", "enum": KINDS},
                                                              cite: q}}}}}}}


# 출처: research/2026-12-12-selector/judge2.py (공고번호 대신 폴더를 받게 바꿈)
def meta_header(folder):
    """나라장터 API 목록에서 받은 공고 정보 가운데 날짜와 계약 방법만 준다. 도구도 수집 단계에서 같은 값을 받는다.
    (정답 서브에이전트도 공고문에 날짜가 없을 때 meta.json의 같은 값을 썼다.) research는 공고번호로 폴더를 찾았고, 여기서는 폴더를 받는다."""
    f = Path(folder) / "meta.json"
    if not f.exists():
        return ""
    r = (json.loads(f.read_text()).get("notice_api") or {}).get("row") or {}
    keys = [("bidNtceNm", "공고명"), ("ntceInsttNm", "공고기관"), ("bidNtceDt", "공고일시"), ("bidQlfctRgstDt", "입찰참가자격등록 마감"),
            ("bidClseDt", "입찰서 제출 마감"), ("cntrctCnclsMthdNm", "계약 방법"), ("presmptPrce", "추정가격(원)")]
    return ("나라장터 공고 정보(날짜와 추정가격은 이 값이 정본이다. 공고 문서 값과 다르면 사람 확인): "
            + ", ".join(f"{k}={r[a]}" for a, k in keys if r.get(a)) + "\n\n")


# 출처: research/2026-12-12-selector/judge2.py
def prompt(body, cite, toc=None, head0=""):
    fields = "\n".join(f"- {f}: {FIELD_HELP[f]}. 값: {', '.join(VALUES[f])}" for f in VALUES)
    how = ("근거는 ids에 단위 번호(예: u0123)만 넣는다." if cite == "ids" else
           "근거는 quotes에 공고 글을 글자 그대로 한 줄(표는 한 칸이나 한 줄) 옮긴다. 바꿔 쓰거나 줄여 쓰지 않는다.")
    head = f"공고 문서 전체의 목차(아래 글은 그 가운데 일부일 수 있다):\n{toc}\n\n" if toc else ""
    return (f"다음은 나라장터 물품 입찰 공고의 첨부 문서 글이다. 특정 회사가 아니라 '유효한 중소기업 확인서로 소기업임이 확인되는 "
            f"일반 업체'를 기준으로 판정한다.\n\n1) 참가자격을 칸마다 정한다. 칸과 값:\n{fields}\n"
            f"글에 아무 말이 없으면 '없음'(또는 '요구 안 함', '언급 없음')을 고르고 근거는 비운다. {how}\n\n"
            f"2) 날짜: 공고일, 증명서 기준일(없으면 빈칸), 입찰참가등록 마감을 YYYY-MM-DD로 적는다. 모르면 빈칸.\n\n"
            f"3) 아래 규칙으로 소기업 참여를 판정한다. confidence는 0~1. conditions에는 판정을 만든 조건을 모두 적는다.\n"
            f"{rules_text()}\n\n{head0}{head}공고 글:\n{body}")


# 출처: research/2026-12-12-selector/judge2.py
# ---- ③ 코드 판정(rules.md 5.③ 기본의 순서를 칸 값으로 옮긴 것) ----
def parse_date(s):
    m = re.search(r"(20\d\d)\D{1,3}(\d{1,2})\D{1,3}(\d{1,2})", s or "")
    return dt.date(int(m[1]), int(m[2]), int(m[3])) if m else None


# 출처: research/2026-12-12-selector/judge2.py
def code_verdict(q, dl, ver="v1"):
    """q = {칸: 값}, dl = {공고일, 증명서기준일, 입찰참가등록마감}. 돌려주는 것: (판정, 조건 목록).
    v2는 2026-12-13 결정을 더한다: 기타자격(이제 업종 등록·면허 같은 특별한 자격만)이 있으면 처리 기간을 모르므로,
    다른 불가가 없는 한 사람 확인(bj-261212-47, -51)."""
    no, cond, human, unknown = [], [], [], []
    if ver == "v2" and q.get("기타자격") == "있음":
        unknown.append("기타자격(처리 기간 모름)")
    size = values_of(q.get("규모제한"))
    if all(x in ("소상공인만", "기타 신분") for x in size):
        no.append("신분")
    elif any(x in ("소상공인만", "기타 신분") for x in size):
        unknown.append("규모제한 해석 갈림")
    if q.get("지역") == "있음":
        no.append("지역")
    if q.get("실적") == "있음":
        js = q.get("공동수급")
        if js in ("분담이행", "공동이행·분담이행", "공동이행"):
            cond.append("실적(공동수급)")
        else:
            no.append("실적")
    if q.get("인증") in ("업체 인증", "둘 다"):
        no.append("업체 인증")
    elif q.get("인증") == "물품 인증":
        cond.append("인증 제품 조달")
    if q.get("직접생산확인") == "요구" or q.get("제조공급") == "제조만":
        start = parse_date(dl.get("공고일"))
        end = parse_date(dl.get("증명서기준일")) or parse_date(dl.get("입찰참가등록마감"))
        if not (start and end):
            human.append("직생 남은 날 모름")
        elif (end - start).days >= 21:
            cond.append(f"직생 취득({(end - start).days}일)")
        else:
            no.append(f"직생({(end - start).days}일)")
    if q.get("확약서") in ("입찰 때", "입찰 때·계약 때"):
        cond.append("확약서")
    label = "사람 확인" if human else "불가" if no else "사람 확인" if unknown else "조건부" if cond else "가능"
    return label, no + cond + human + unknown


# 출처: research/2026-12-12-selector/judge2.py
def mixed_verdict(ans, ver="v1"):
    """섞기: 칸 값은 LLM, 묶기는 코드. 다만 LLM이 '사람 확인'으로 둔 조건(기타자격 해석 등)이 있으면 그것을 따른다."""
    q = {f: v["value"] for f, v in ans["qualifications"].items()}
    label, why = code_verdict(q, ans["deadlines"], ver)
    kinds = {c["kind"] for c in ans["verdict"]["conditions"]}
    if "사람 확인" in kinds or ans["verdict"]["label"] == "사람 확인":
        return "사람 확인", why + ["LLM 사람 확인"]
    if label == "가능" and "불가" in kinds:  # 기타자격처럼 칸 값으로 못 잡는 불가 조건
        return "불가", why + ["LLM 불가 조건"]
    if label == "가능" and "조건부" in kinds:
        return "조건부", why + ["LLM 조건부 조건"]
    return label, why


# 출처: research/2026-12-12-selector/tox2.py (읽는 파일만 바꿈)
def toxic_types():
    """rules.md 5.② 절. rules_text와 같은 까닭으로 rules/toxic_types.md에 옮겼다."""
    return _rule_file("toxic_types.md")


# 출처: research/2026-12-12-selector/tox2.py (SCHEMA, ①의 schema와 이름이 겹쳐 바꿈)
TOXIC_SCHEMA = {"type": "object", "additionalProperties": False, "required": ["toxic"],
          "properties": {"toxic": {"type": "array", "items": {
              "type": "object", "additionalProperties": False, "required": ["type", "quote", "why", "confidence"],
              "properties": {"type": {"type": "string", "enum": [f"T{i}" for i in range(1, 13)]}, "quote": {"type": "string"},
                             "why": {"type": "string"}, "confidence": {"type": "string", "enum": ["높음", "중간", "낮음"]}}}}}}


# 출처: research/2026-12-12-selector/tox2.py (prompt, ①의 prompt와 이름이 겹쳐 바꿈)
def toxic_prompt(body, partial):
    note = ("아래 글은 문서 가운데 독소조항 후보일 가능성이 높은 줄만 골라 문서 순서대로 놓은 것이다. " if partial else "")
    return (f"다음은 나라장터 물품 구매의 규격 문서(규격서·제안요청서)다. {note}아래 기준의 T1~T12에 해당하는 문장을 모두 찾는다. "
            f"quote는 문서 글을 글자 그대로 한 줄(표는 한 칸이나 한 줄) 옮긴다. 확신이 낮아도 후보로 내되 confidence를 낮음으로 둔다. "
            f"없으면 빈 목록.\n\n{toxic_types()}\n\n문서:\n{body}")


def _rule_file(name):
    t = (RULES / name).read_text()
    return t.split("-->", 1)[1].strip()  # 파일 머리의 출처 주석은 프롬프트에 넣지 않는다


# ---- 인용 검사(g2): 공백·줄바꿈·표 세로줄을 빼고 원문(읽기 글)에 그대로 있는지 본다(research judge2.score_row와 같은 비교) ----
def quote_found(quote, ref_sq):
    q = squash(re.sub(r"(?m)^#{1,6} ", "", quote or ""))  # 판정기 입력의 제목 줄(## 경로)까지 옮긴 인용
    return bool(q) and q in ref_sq


def quotes_of(answer, toxic):
    """판정 답과 독소 후보에서 인용을 모두 꺼낸다. 돌려주는 것: [(어디, 인용)]."""
    for f, v in answer["qualifications"].items():
        for q in v.get("quotes", []):
            yield f"①{f}", q
    for c in answer["verdict"]["conditions"]:
        for q in c.get("quotes", []):
            yield f"③조건:{c['what'][:40]}", q
    for t in (toxic or {}).get("toxic", []):
        yield f"②{t['type']}", t["quote"]


def unit_of_quote(quote, units):
    """원문에 없는 인용이 판정기에 준 단위 글(표 행은 머리글 이름이 붙어 있다) 안에 있으면 그 단위. 없으면 None."""
    q = squash(quote)
    if not q:
        return None
    for u in units or []:
        if u.get("raw") and q in squash(u["text"]):
            return u
    return None


def plain_read(md):
    """읽기 글에서 원문에 없는 표시를 뺀다: 표 칸 줄바꿈 <br>, 칸 글의 \\|, 표 구분 줄, 칸N 머리 줄, 제목 앞 #.
    정답 입력 화면(research gold_ui.py plain)에서 같은 이유로 인용 21개가 '원문에 없음'으로 잘못 나왔다(2026-12-14)."""
    md = md.replace("<br>", "\n").replace("\\|", "|")
    md = re.sub(r"(?m)^\|?(?:\s*:?-{3,}:?\s*\|)+\s*$", "", md)
    md = re.sub(r"(?m)^\|(?:\s*칸\d+\s*\|)+\s*$", "", md)
    return re.sub(r"(?m)^#{1,6} ", "", md)


def check_quotes(answer, toxic, original, units=None):
    """인용마다 원문에 있는지 본다. 머리글이 붙은 표 행을 인용했으면 원문 행(머리글 없는 칸들)을 original로 내고 찾음으로 본다:
    원문에 글자 그대로 있는 것은 original이고, LLM 인용(quote)은 어느 행을 가리켰는지 보이려고 남긴다(g2)."""
    ref_sq = squash(plain_read(original))
    out = []
    for w, q in quotes_of(answer, toxic):
        row = {"where": w, "quote": q, "found": quote_found(q, ref_sq)}
        if not row["found"]:
            u = unit_of_quote(q, units)
            if u and quote_found(" | ".join(u["raw"]), ref_sq):
                row.update(found=True, original=" | ".join(u["raw"]), unit=u["id"])
        out.append(row)
    return out


# ---- 판정기 부르기 ----
def judge_qual(units, ids, folder, backend):
    """① 칸 값과 ③ 판정(F1, 근거는 원문 인용, 단위 앞에 제목 경로: research 변형 sel-D1-C1). 돌려주는 것: (답, 걸린 초, usage)."""
    by_id = {u["id"]: u for u in units}
    body = text_of(by_id, ids, with_path=True, numbered=False)
    return llm.call(backend, prompt(body, "quotes", None, meta_header(folder)), schema("quotes"), name="judge")


def judge_toxic(units, ids, backend):
    """② 독소 구역 Z2의 글을 문서 순서대로 통째로 넣고 후보(T 유형, 원문 인용, 이유, 확신)를 받는다. 구역이 비면 부르지 않는다."""
    if not ids:
        return {"toxic": []}, 0.0, None
    by_id = {u["id"]: u for u in units}
    body = text_of(by_id, ids, with_path=True, numbered=False)
    return llm.call(backend, toxic_prompt(body, False), TOXIC_SCHEMA, name="toxic")


# 출처: research/2026-12-12-selector/judge2.py decide_questions, exp3.py run_x2(같은 입력 = ① 선별 글)
def decide_questions():
    return {f: {"type": "choice", "instructions": f"이 공고가 정한 참가자격: {FIELD_HELP[f]}. 글에 아무 말이 없으면 '없음' 쪽을 고른다.",
                "criteria": {v: None for v in VALUES[f]}} for f in VALUES}


def decide_check(units, ids, folder):
    """gpt-decision이 같은 선별 글에서 칸마다 고른 값과 확률. ④ 신호에만 쓴다(칸 값은 LLM 것을 쓴다: 실험에서 0.07 낮았다).
    돌려주는 것: (답, 걸린 초, usage)."""
    by_id = {u["id"]: u for u in units}
    state = meta_header(folder) + text_of(by_id, ids, with_path=True, numbered=False)
    ans, usage = llm.decide(state, decide_questions())
    return ans, usage["seconds"], usage


def rule_toxic(answer, toxic):
    """② 후보에 규칙으로 T5를 더한다. 확약서를 입찰 때 내게 하는 문장은 대개 공고문 제출 서류 절에 있어 독소 구역 밖이라
    LLM ② 단계가 보지 못한다(2026-12-14 성일 정답 4번에서 놓침). ①이 이미 그 문장을 인용했으므로 그것을 후보로 쓴다."""
    q = answer["qualifications"].get("확약서") or {}
    if q.get("value") not in ("입찰 때", "입찰 때·계약 때") or any(t["type"] == "T5" for t in toxic["toxic"]):
        return toxic
    quotes = q.get("quotes") or []
    if not quotes:
        return toxic
    return {**toxic, "toxic": toxic["toxic"] + [{"type": "T5", "quote": quotes[0], "confidence": "중간", "source": "rule",
                                                 "why": "참가자격 판정에서 제조사 확약서를 입찰 때 내게 한 문장을 찾았다(T5 규칙)"}]}


def code_check(answer):
    """LLM의 칸 값과 날짜로 코드가 다시 낸 판정. 돌려주는 것: {label, why}."""
    q = {f: v["value"] for f, v in answer["qualifications"].items()}
    label, why = code_verdict(q, answer["deadlines"], CODE_VER)
    return {"label": label, "why": why}
