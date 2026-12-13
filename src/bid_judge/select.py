"""판정기에 넘길 단위 고르기.
① 참가자격: 중제목 절 덩어리(A2) 가운데 어휘 사전의 제목 말이 제목 경로에 있는 덩어리(B1L)와 본문에 참가자격 낱말이 걸리는
   덩어리(B6N)의 합집합. 공고문의 첫 덩어리(품명·세부품명이 있는 머리)는 늘 넣는다.
② 독소조항: 구역 Z2. 규격서 문서의 단위 전체와, 제안요청서·과업지시서 가운데 제목 경로가 규격·사양 쪽인 단위. 덩어리로 자르지 않는다.
돌려주는 것은 고른 단위 번호(문서 순서)다. 판정기에 넣는 글은 text_of로 만든다."""
import json
import re
from functools import lru_cache
from pathlib import Path

LEXICON = Path(__file__).resolve().parent / "rules" / "lexicon.json"
QUAL_SEL = "B1L|B6N@A2"  # research/2026-12-12-selector/out1/chosen.json: 개발 공고 재현율 0.95 이상 가운데 남긴 글이 가장 적은 선별
# 독소 구역 Z2의 제안요청서·과업지시서 제목 경로 낱말(메인 세션 실험에서 정함, 2026-12-14 브리프)
Z2_PATH = re.compile(r"장비|규격|사양|요구|구성|성능|기타|조건|특기|부대")


# 출처: research/2026-12-12-selector/seldata.py
A3_CHARS = 800  # 약 300~400토큰(한국어 2~2.65글자/토큰). 개발 공고에서만 바꾼다


# 출처: research/2026-12-12-selector/seldata.py
def squash(s):
    # 제어 문자도 뺀다: 일부 PDF는 띄어쓰기 자리에 U+0001을 둔다(lexicon 서브에이전트 보고, 창원 공고서)
    return re.sub(r"[\s|\x00-\x1f]+", "", s or "")


# 출처: research/2026-12-12-selector/seldata.py
def chunks(us, how):
    """A1 대제목 절, A2 중제목 절, A3 같은 대제목 절 안에서 A3_CHARS 글자씩. 제목이 없는 단위는 파일마다 '(머리)' 덩어리.
    돌려주는 것: [{id, file, path, units:[id…], chars}] (문서 순서)."""
    out, cur, key0 = [], None, None
    for u in us:
        p = u.get("path") or []
        if how == "A2":
            key = (u.get("file"), tuple(p[:2]))
        else:
            key = (u.get("file"), tuple(p[:1]))
        n = len(u.get("text") or "")
        new = key != key0 or (how == "A3" and cur and cur["chars"] + n > A3_CHARS and cur["units"])
        if cur is None or new:
            cur = {"id": f"c{len(out):03d}", "file": key[0], "path": list(key[1]) or ["(머리)"], "units": [], "chars": 0}
            out.append(cur)
        cur["units"].append(u["id"])
        cur["chars"] += n
        key0 = key
    return out


# 출처: research/2026-12-12-selector/seldata.py
def text_of(us_by_id, ids, with_path=False, numbered=True):
    lines, last = [], None
    for i in ids:
        u = us_by_id[i]
        if with_path:
            p = " > ".join(u.get("path") or []) or "(머리)"
            if p != last:
                lines.append(f"## {p}")
                last = p
        lines.append(f"[{u['id']}] {u['text']}" if numbered else u["text"])
    return "\n".join(lines)


# 출처: research/2026-12-12-selector/select1.py
# KAIST PoC 정답 근거가 놓인 대제목에서 센 말(bj-261212-13). KAIST는 개발 공고라 확인·정답 공고 점수에 새지 않는다
HEAD_KW = ["자격", "제출", "서류", "낙찰", "개요", "조건", "기타", "납품", "유의", "등록", "공통"]
# 문장 단위 낱말 거르기(bj-261212-12)
BODY_KW = ["자격", "직접생산", "소재", "본점", "실적", "인증", "확인서", "등록", "공동", "제한", "확약", "중소기업", "소기업", "소상공인",
           "지역", "납품"]


# 출처: research/2026-12-12-selector/select1.py (사전 파일 자리만 바꿈)
def lexicon():
    """lexicon.json → (칸별 [(낱말, [모양…])], 칸별 negative [(이름, [모양…], 지우는 낱말들)], 제목 낱말). 모양은 squash한 글."""
    p = LEXICON
    lx = json.loads(p.read_text())
    terms, negs = {}, {}
    for f, v in lx["fields"].items():
        terms[f] = [(t["term"], [w for w in (squash(x) for x in [t["term"], *t.get("variants", [])]) if len(w) >= 2]) for t in v["terms"]]
        negs[f] = [(n["term"], [squash(x) for x in [n["term"], *n.get("variants", [])]], set(n.get("masks", [])))
                   for n in v.get("negative", [])]
    heads = sorted({squash(t) for t in lx.get("headings", {}).get("terms", [])})
    return terms, negs, heads


# 출처: research/2026-12-12-selector/select1.py
def spans(s, w):
    i = s.find(w)
    while i >= 0:
        yield i, i + len(w)
        i = s.find(w, i + 1)


# 출처: research/2026-12-12-selector/select1.py
def lex_hit(s, lx, use_neg):
    """글 s(squash한 것)가 어느 칸 낱말에든 걸리는가. use_neg면 negative 말 안에 통째로 든 걸림은 지운다(lexicon_trial.py와 같은 규칙)."""
    terms, negs, _ = lx
    for f, ts in terms.items():
        for name, forms in ts:
            for a, b in (sp for w in forms for sp in spans(s, w)):
                if not use_neg:
                    return True
                if not any(name in masks and any(c <= a and b <= e for w in nf for c, e in spans(s, w)) for _, nf, masks in negs[f]):
                    return True
    return False


# 출처: research/2026-12-12-selector/select1.py
def code_select(name, chs, by_id, lx):
    def path_has(c, kws):
        return any(k in squash(h) for h in c["path"] for k in kws)

    def body_has(c, kws):
        return any(k in by_id[i]["sq"] for i in c["units"] for k in kws)

    if name == "B0":
        return [c["id"] for c in chs]
    if name == "B1":
        return [c["id"] for c in chs if path_has(c, HEAD_KW)]
    if name == "B2":
        return [c["id"] for c in chs if body_has(c, BODY_KW)]
    if lx is None:
        return None
    if name == "B1L":
        return [c["id"] for c in chs if path_has(c, lx[2])]
    if name in ("B6", "B6N"):
        return [c["id"] for c in chs if any(lex_hit(by_id[i]["sq"], lx, name == "B6N") for i in c["units"])]
    raise KeyError(name)


def with_sq(units):
    """research seldata.units가 단위마다 붙이던 sq(원문 대조용 글)를 붙인다."""
    for u in units:
        u["sq"] = squash("".join(u.get("raw") or [u["text"]]))
        u.setdefault("path", [])
    return units


def qual_chunks(units, docs):
    """돌려주는 것: (덩어리 목록, 고른 덩어리 번호, 늘 넣는 머리 덩어리 번호 | None)."""
    with_sq(units)
    by_id = {u["id"]: u for u in units}
    chs = chunks(units, "A2")
    lx = _lexicon()
    picked = sorted({c for name in ("B1L", "B6N") for c in code_select(name, chs, by_id, lx)})
    notice = {d["name"] for d in docs if d["use"] and d["kind"] == "공고문"}
    head = next((c["id"] for c in chs if c["file"] in notice), chs[0]["id"] if chs else None)
    return chs, picked, head


def select_qual(units, docs):
    chs, picked, head = qual_chunks(units, docs)
    keep = set(picked) | ({head} if head else set())
    ids = {u for c in chs if c["id"] in keep for u in c["units"]}
    return [u["id"] for u in units if u["id"] in ids]


def select_toxic(units, docs):
    kind = {d["name"]: d["kind"] for d in docs}
    return [u["id"] for u in units
            if kind.get(u["file"]) == "규격서"
            or (kind.get(u["file"]) == "제안요청서·과업지시서" and any(Z2_PATH.search(h) for h in u.get("path") or []))]


@lru_cache(maxsize=1)
def _lexicon():
    return lexicon()
