"""판정 결과(result.json, company.json)를 시연 페이지(docs/demo.html)가 그리는 모양으로 바꾼다.
scripts/build_demo.py(정적 페이지)와 bid-judge serve(실행하기)가 같은 모양을 쓰게 하려고 한곳에 둔다.
기관 이름 가리기(Masker)도 여기 있다: 성일 결정(dr-2026-12-14-36)을 기다리는 동안 시연 화면은 발주기관 이름을 가린다."""
import json
import re

from .evaluate import FIELDS, filled, same, squash

FIELD_NAMES = {"규모제한": "규모 제한", "직접생산확인": "직접생산확인", "제조공급": "제조·공급", "지역": "지역", "실적": "실적",
               "인증": "인증", "기타자격": "기타 자격", "공동수급": "공동수급", "확약서": "제조사 확약서"}
SIGNALS = [("인용 검사 실패", "인용이 원문에 없음"), ("LLM 판정과 코드 판정이 다름", "AI 판정과 규칙 판정이 다름"),
           ("규칙이 사람 확인을 냄", "규칙이 '사람 확인'을 냄"), ("LLM 확신도 낮음", "AI 확신이 0.8 미만"),
           ("판정 모델 확신 낮음", "판정 모델의 가장 높은 확률이 0.5 미만")]
ANSWER_KIND = {"reference-ai": "AI 참고 답", "gold-before": "직접 만든 정답", "gold-reviewed": "직접 만든 정답"}
ANSWER_LABEL = {"dev": "AI 참고 답(개발용)", "confirm": "AI 참고 답(확인용)", "extra": "AI 참고 답(추가)",
                "gold-before": "직접 만든 정답(검토 전)", "gold-reviewed": "직접 만든 정답(검토 반영)"}


def org_kind(org):
    org = org or ""
    for key, kind in [("산학협력단", "한 대학 산학협력단"), ("대학", "한 대학"), ("연구", "한 연구기관"), ("과학기술원", "한 연구기관"),
                      ("병원", "한 병원"), ("공사", "한 공기업"), ("공단", "한 공공기관"), ("교육청", "한 교육청"), ("재단", "한 재단")]:
        if key in org:
            return kind
    if re.search(r"(시|군|구|도)(청)?$", org):
        return "한 지방자치단체"
    return "한 공공기관"


# 공고 문서가 영문 약칭이나 다른 이름으로 기관을 부르는 경우(2026-12-14 결과 30건을 훑어 찾은 것)
ALIASES = {"(기관)": ["KAIST"], "(기관)": ["GIST"], "(기관)": ["POSTECH", "포스텍", "포항공대"],
           "(기관)": ["SH"], "(기관)": ["KIOST", "kiost"], "(기관)": ["KASI"], "(기관)": ["KDN"]}
# 여러 기관이 함께 쓰는 상위 이름은 가리지 않는다(법령·규정 이름에 들어 있어 내용이 사라진다)
KEEP = {"조달청", "국방부", "기후에너지환경부", "산학협력단"}
SUFFIX = ["산학협력단", "대학교", "대학", "고등학교", "교육청", "교육원", "의료원", "과학기술원", "연구원", "연구소", "조달청",
          "공사", "협회", "본부", "관리단", "통제소", "대"]


def variants(org):
    base = (org or "").replace("(주)", "").strip()
    parts = {base, base.replace(" ", "")} | set(base.split())
    out = set()
    for v in parts:
        v = v.strip()
        if v in KEEP:
            continue
        out.add(v)
        out.add(v.replace("산학협력단", "").strip())
        m = re.match(r"(.+?)대학교", v)
        if m:
            out |= {m.group(1) + "대학교", m.group(1) + "대"}
        m = re.match(r"(.+?)대학$", v)
        if m:
            out |= {v, m.group(1) + "대"}
        m = re.match(r"(.+?)(병원|연구원|과학기술원|공사|공단|의료원)", v)
        if m:
            out.add(m.group(0))
    return sorted({v for v in out if len(v) >= 3 and v not in KEEP}, key=len, reverse=True)


def rep_for(v):
    for suf in SUFFIX:
        if v.endswith(suf):
            return "○○" + suf if suf != "산학협력단" else "○○대학교 산학협력단"
    return "○○기관"


class Masker:
    """주어진 기관들의 이름·약칭과, 이름 모양(○○대학교 등)·연락처를 가린다. on=False면 그대로 둔다."""

    def __init__(self, orgs, on=True):
        self.on = on
        self.names = sorted({v for o in orgs if o for v in variants(o)}, key=len, reverse=True)
        self.aliases = sorted({a for o in orgs for a in ALIASES.get(o, [])}, key=len, reverse=True)

    def __call__(self, s):
        if not self.on or not isinstance(s, str):
            return s
        for v in self.names:
            if v in s:
                s = s.replace(v, rep_for(v))
        for al in self.aliases:
            s = re.sub(r"(?<![A-Za-z])" + re.escape(al) + r"(?![A-Za-z])", "○○", s)
        s = re.sub(r"[가-힣]{2,}대학교", "○○대학교", s)
        s = re.sub(r"[가-힣]{2,}(고등학교|도서관|교육원)", r"○○\1", s)
        s = re.sub(r"(?:www\.)?[a-z0-9-]+\.(?:ac|re)\.kr", "○○.ac.kr", s)
        s = re.sub(r"\(?0\d{1,2}\)?[-. ]?\d{3,4}[-. ]\d{4}", "○○○-○○○○-○○○○", s)
        s = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "○○@○○", s)
        s = re.sub(r"(담당자?|문의)\s*[:：]?\s*[가-힣]{2,4}(?=\s|$|\(|,)", r"\1 ○○○", s)
        return s

    def all(self, x):
        if isinstance(x, str):
            return self(x)
        if isinstance(x, list):
            return [self.all(v) for v in x]
        if isinstance(x, dict):
            return {k: self.all(v) for k, v in x.items() if not (self.on and k == "org")}
        return x

    def leftovers(self, text):
        """가린 뒤에도 남은 이름과 전화번호. 비어 있어야 공개해도 된다."""
        if not self.on:
            return []
        left = [v for v in self.names if v in text]
        left += [a for a in self.aliases if re.search(r"(?<![A-Za-z])" + re.escape(a) + r"(?![A-Za-z])", text)]
        left += list(set(re.findall(r"[가-힣]{2,}(?:대학교|고등학교|도서관|교육원)", text)))
        left += re.findall(r"0\d{1,2}-\d{3,4}-\d{4}", text)
        return sorted(set(left))


def final(r):
    return r["verdict"].get("final") or r["verdict"]["llm"]["label"]


def answers_for(no, r, sets, root):
    """data/sets.json이 이 공고에 묶어 둔 정답마다 판정과 항목을 대 본다."""
    out = []
    for gname, grp in sets.get("groups", {}).items():
        if gname not in ANSWER_LABEL or no not in grp["notices"]:
            continue
        p = root / sets["answers"][grp["answers"]] / f"{no}.json"
        if not p.exists():
            continue
        g = json.loads(p.read_text())
        diffs, ok, n = [], 0, 0
        for f in FIELDS:
            gv = g["qualifications"][f]["value"]
            if not filled(gv):
                continue
            n += 1
            if same(gv, r["qualifications"][f]["value"]):
                ok += 1
            else:
                diffs.append({"field": FIELD_NAMES[f], "gold": " 또는 ".join(gv) if isinstance(gv, list) else gv,
                              "tool": r["qualifications"][f]["value"]})
        gl = g["verdict"]["label"]
        out.append({"set": gname, "label": ANSWER_LABEL[gname], "kind": ANSWER_KIND[grp["answers"]],
                    "gold": gl or "", "same": (gl == final(r)) if filled(gl) else None, "ok": ok, "n": n, "diffs": diffs})
    return out


def evidence_index(c):
    idx = []
    for cond in c.get("eligibility", {}).get("conditions", []):
        idx += cond.get("evidence", [])
    for f in c.get("documentSignals", {}).get("legalAssessment", {}).get("findings", []):
        idx += f.get("evidence", [])
    return idx


def locate(q, idx):
    sq = squash(q)
    for ev in idx:
        for k in ("llmQuote", "quote"):
            t = squash(ev.get(k) or "")
            if t and sq and (t == sq or (len(t) >= 12 and (t in sq or sq in t))):
                return {"doc": ev.get("documentName"), "offset": ev.get("offset"), "length": ev.get("length"),
                        "exact": ev.get("quoteExact")}
    return None


def notice_view(r, c, mask, answers=(), primary=()):
    """공고 한 건의 결과를 페이지가 그리는 모양으로 바꾸고 이름을 가린다. primary는 정답을 먼저 쓰는 순서(data/sets.json)."""
    no = r["no"]
    idx = evidence_index(c)
    stage = {}
    for u in r["usage"]:
        st = u.get("stage", "?")
        s = stage.setdefault(st, {"model": u["model"].replace("@claude-p", ""), "in": 0, "out": 0, "sec": 0.0, "usd": 0.0, "paid": u.get("usd_paid")})
        s["in"] += u.get("input_tokens", 0)
        s["out"] += u.get("output_tokens", 0)
        s["sec"] += u.get("seconds", 0)
        s["usd"] += u.get("usd_est") or 0
    sig_on = {s["signal"]: s.get("detail") for s in r["review"]["signals"]}
    find_by_quote = {}
    for f in c.get("documentSignals", {}).get("legalAssessment", {}).get("findings", []):
        find_by_quote[squash(f.get("excerpt", ""))] = f
    toxic = []
    for t in r["toxic"]:
        f = find_by_quote.get(squash(t["quote"]), {})
        ev = (f.get("evidence") or [{}])[0]
        toxic.append({"type": t["type"], "title": f.get("title", ""), "quote": t["quote"], "why": t.get("why", ""),
                      "conf": t.get("confidence", ""), "rule": t.get("source") == "rule",
                      "loc": {"doc": ev.get("documentName"), "offset": ev.get("offset"), "length": ev.get("length"),
                              "exact": ev.get("quoteExact")} if ev else None})
    fields = []
    for f in FIELDS:
        q = r["qualifications"][f]
        fc = r["field_confidence"][f]
        d = (r.get("decided") or {}).get(f)
        fields.append({"name": FIELD_NAMES[f], "value": q["value"], "detail": q.get("detail", ""),
                       "acc": fc.get("measured_accuracy"), "label": fc.get("label"),
                       "decide": {"choice": d["choice"], "p": max(d["probabilities"].values())} if d else None,
                       "quotes": [{"text": qq, "loc": locate(qq, idx)} for qq in q.get("quotes", [])]})
    conds = [{"kind": x["kind"], "what": x["what"], "quotes": [{"text": qq, "loc": locate(qq, idx)} for qq in x.get("quotes", [])]}
             for x in r["verdict"]["llm"].get("conditions", [])]
    bb = c["documentSignals"]["bidBlockingClauses"]
    n = r["notice"]
    d = {"no": no, "title": n["title"], "kind": org_kind(n["org"]), "method": n.get("method"),
         "price": int(n["presumed_price"]) if str(n.get("presumed_price") or "").isdigit() else None,
         "posted": (n.get("posted") or "")[:10], "deadline": n.get("qual_deadline"),
         "final": final(r), "llm": {"label": r["verdict"]["llm"]["label"], "conf": r["verdict"]["llm"].get("confidence"),
                                   "reason": r["verdict"]["llm"].get("reason", "")},
         "code": {"label": r["verdict"]["code"]["label"], "why": r["verdict"]["code"].get("why", [])},
         "conds": conds, "fields": fields, "toxic": toxic,
         "signals": [{"name": lab, "on": key in sig_on, "detail": sig_on.get(key)} for key, lab in SIGNALS],
         "gate": c["review"]["gate"], "excluded": bb["excluded"], "excludedWhy": bb.get("reasons", []),
         "quotes": {"n": len(r["quote_check"]), "found": sum(q["found"] for q in r["quote_check"])},
         "sec": round(sum(r["seconds"].values()), 1), "stages": stage,
         "tokens": {"in": c["usage"]["inputTokens"], "out": c["usage"]["outputTokens"]},
         "usd": c["usage"].get("costUsdEstimate"),
         "answers": list(answers), "company": c}
    order = list(primary)
    prim = next((a for a in sorted(d["answers"], key=lambda a: order.index(a["set"]) if a["set"] in order else 99)
                 if a["same"] is not None), None)
    d["primary"] = {"label": prim["label"], "same": prim["same"]} if prim else None
    return mask.all(d)
