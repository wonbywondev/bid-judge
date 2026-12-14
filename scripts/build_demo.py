"""공개용 시연 페이지 docs/demo.html을 만든다. 서버와 키가 없는 정적 페이지이고, 데이터는 페이지 안에 넣는다.

- 따라 보기: 시연 영상 v3의 장면(research/demo/demo-v3.html, research/demo/make_v3.py가 만든다)을 그대로 넣는다.
- 직접 보기: data/results/20261214의 공고 30건 결과와, data/sets.json이 가리키는 정답 폴더와의 비교.
- 기관 이름: 성일 결정(dr-2026-12-14-36)을 기다리는 동안 기본으로 가린다(MASK). 가린 뒤 이름이 남으면 멈춘다.
  저장소의 결과 사본에는 공고 원문 전문이 없어서, 원문 강조는 데모 공고(DEMO_NO)에만 한다.
실행: .venv/bin/python -I scripts/build_demo.py
"""
import html as H
import json
import re
import sys
from pathlib import Path

MASK = True   # 성일 결정(dr-2026-12-14-36) 전까지 발주기관 이름을 가린다. False면 이름을 그대로 보인다
ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "data/results/20261214"
WALK = ROOT / "research/demo/demo-v3.html"
DEMO_NO = "R26BK01723365"
# 데모 공고의 읽기 글(원문 전체)은 저장소 밖에 있다. 있으면 입찰참가자격 절만 가려서 넣는다
DEMO_READ = Path("/private/tmp/claude-501/-Users-won-dev-projects-bid-judge/3e197c52-8d07-4eb6-91f8-325e6d36742c/scratchpad/demo/run/R26BK01723365/read.md")
OUT = ROOT / "docs/demo.html"

sys.path.insert(0, str(ROOT / "src"))
from bid_judge.evaluate import FIELDS, filled, same, squash  # noqa: E402

FIELD_NAMES = {"규모제한": "규모 제한", "직접생산확인": "직접생산확인", "제조공급": "제조·공급", "지역": "지역", "실적": "실적",
               "인증": "인증", "기타자격": "기타 자격", "공동수급": "공동수급", "확약서": "제조사 확약서"}
SIGNALS = [("인용 검사 실패", "인용이 원문에 없음"), ("LLM 판정과 코드 판정이 다름", "AI 판정과 규칙 판정이 다름"),
           ("규칙이 사람 확인을 냄", "규칙이 '사람 확인'을 냄"), ("LLM 확신도 낮음", "AI 확신이 0.8 미만"),
           ("판정 모델 확신 낮음", "판정 모델의 가장 높은 확률이 0.5 미만")]
ANSWER_KIND = {"reference-ai": "AI 참고 답", "gold-before": "직접 만든 정답", "gold-reviewed": "직접 만든 정답"}
ANSWER_LABEL = {"dev": "AI 참고 답(개발용)", "confirm": "AI 참고 답(확인용)", "extra": "AI 참고 답(추가)",
                "gold-before": "직접 만든 정답(검토 전)", "gold-reviewed": "직접 만든 정답(검토 반영)"}
e = H.escape

# ---------- 가리기 ----------
results = {f.parent.name: json.loads(f.read_text()) for f in sorted(RESULTS.glob("*/result.json"))}
companies = {no: json.loads((RESULTS / no / "company.json").read_text()) for no in results}
ORGS = sorted({r["notice"]["org"] for r in results.values()}, key=len, reverse=True)


def org_kind(org):
    for key, kind in [("산학협력단", "한 대학 산학협력단"), ("대학", "한 대학"), ("연구", "한 연구기관"), ("과학기술원", "한 연구기관"),
                      ("병원", "한 병원"), ("공사", "한 공기업"), ("공단", "한 공공기관"), ("교육청", "한 교육청"), ("재단", "한 재단")]:
        if key in org:
            return kind
    if re.search(r"(시|군|구|도)(청)?$", org):
        return "한 지방자치단체"
    return "한 공공기관"


# 공고 문서가 영문 약칭이나 다른 이름으로 기관을 부르는 경우(결과를 훑어 찾은 것)
ALIASES = {"(기관)": ["KAIST"], "(기관)": ["GIST"], "(기관)": ["POSTECH", "포스텍", "포항공대"],
           "(기관)": ["SH"], "(기관)": ["KIOST", "kiost"], "(기관)": ["KASI"], "(기관)": ["KDN"]}
# 여러 기관이 함께 쓰는 상위 이름은 가리지 않는다(법령·규정 이름에 들어 있어 내용이 사라진다)
KEEP = {"조달청", "국방부", "기후에너지환경부", "산학협력단"}
SUFFIX = ["산학협력단", "대학교", "대학", "고등학교", "교육청", "교육원", "의료원", "과학기술원", "연구원", "연구소", "조달청",
          "공사", "협회", "본부", "관리단", "통제소", "대"]


def variants(org):
    base = org.replace("(주)", "").strip()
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


NAME_LIST = sorted({v for o in ORGS for v in variants(o)}, key=len, reverse=True)
ALIAS_LIST = sorted({a for o in ORGS for a in ALIASES.get(o, [])}, key=len, reverse=True)


def mask(s):
    if not MASK or not isinstance(s, str):
        return s
    for v in NAME_LIST:
        if v in s:
            s = s.replace(v, rep_for(v))
    for al in ALIAS_LIST:
        s = re.sub(r"(?<![A-Za-z])" + re.escape(al) + r"(?![A-Za-z])", "○○", s)
    s = re.sub(r"[가-힣]{2,}대학교", "○○대학교", s)
    s = re.sub(r"[가-힣]{2,}(고등학교|도서관|교육원)", r"○○\1", s)
    s = re.sub(r"(?:www\.)?[a-z0-9-]+\.(?:ac|re)\.kr", "○○.ac.kr", s)
    s = re.sub(r"\(?0\d{1,2}\)?[-. ]?\d{3,4}[-. ]\d{4}", "○○○-○○○○-○○○○", s)
    s = re.sub(r"[\w.+-]+@[\w-]+\.[\w.]+", "○○@○○", s)
    s = re.sub(r"(담당자?|문의)\s*[:：]?\s*[가-힣]{2,4}(?=\s|$|\(|,)", r"\1 ○○○", s)
    return s


def mask_all(x):
    if isinstance(x, str):
        return mask(x)
    if isinstance(x, list):
        return [mask_all(v) for v in x]
    if isinstance(x, dict):
        return {k: mask_all(v) for k, v in x.items() if k != "org"}
    return x


# ---------- 정답 ----------
sets = json.loads((ROOT / "data/sets.json").read_text())
answer_dirs = {k: ROOT / v for k, v in sets["answers"].items()}


def answers_for(no, r):
    out = []
    for gname, grp in sets["groups"].items():
        if gname not in ANSWER_LABEL or no not in grp["notices"]:
            continue
        p = answer_dirs[grp["answers"]] / f"{no}.json"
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


def final(r):
    return r["verdict"].get("final") or r["verdict"]["llm"]["label"]


# ---------- 공고마다 데이터 ----------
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


def notice_data(no):
    r, c = results[no], companies[no]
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
        d = r.get("decided", {}).get(f)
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
         "answers": answers_for(no, r), "company": c}
    prim = next((a for a in sorted(d["answers"], key=lambda a: sets["primary"].index(a["set"]) if a["set"] in sets["primary"] else 99)
                 if a["same"] is not None), None)
    d["primary"] = {"label": prim["label"], "same": prim["same"]} if prim else None
    return mask_all(d)


NOTICES = [notice_data(no) for no in results]


# ---------- 데모 공고의 원문 한 절 ----------
def demo_excerpt():
    if not DEMO_READ.exists():
        return None
    lines = DEMO_READ.read_text().splitlines()
    start = next(i for i, l in enumerate(lines) if l.startswith("### 2. 입찰참가자격"))
    end = next(i for i in range(start + 1, len(lines)) if lines[i].startswith("### 3."))
    r = results[DEMO_NO]
    qs = [squash(q) for f in r["qualifications"].values() for q in f.get("quotes", [])]
    qs += [squash(q) for c in r["verdict"]["llm"].get("conditions", []) for q in c.get("quotes", [])]
    out = []
    for i in range(start, end + 1):
        t = lines[i].lstrip("# ").strip()
        st = squash(t)
        hl = bool(st) and any(st in q or (len(q) >= 10 and q in st) for q in qs if q)
        out.append({"n": i + 1, "text": mask(t), "hl": hl})
    return {"doc": "입찰공고문(.hwp) · 2. 입찰참가자격", "lines": out}


EXCERPT = demo_excerpt()


# ---------- 따라 보기 장면 ----------
def walk_parts():
    if not WALK.exists():
        return "", [], []
    src = WALK.read_text()
    css = re.search(r"<style>(.*?)</style>", src, re.S).group(1)
    scoped = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        sel, body = m.group(1).strip(), m.group(2)
        if sel.startswith("@page") or sel in ("html, body", "body"):
            continue
        sel = ", ".join(("#walk " + s.strip()) for s in sel.split(","))
        scoped.append(f"{sel} {{{body}}}")
    scenes = re.findall(r'<section class="scene">(.*?)</section>', src, re.S)
    caps = [H.unescape(re.search(r'<div class="cap">(.*?)</div>', s, re.S).group(1)) for s in scenes]
    return "\n".join(scoped), [mask(s) for s in scenes], caps


WALK_CSS, SCENES, CAPS = walk_parts()


def scene_dur(i):
    c = CAPS[i]
    if c.startswith("단계마다 걸린 시간은"):
        return 0.5
    return round(max(2.8, len(c.replace(" ", "")) / 7.2) + 0.9, 2)


DURS = [scene_dur(i) for i in range(len(SCENES))]

# ---------- 페이지 ----------
CSS = """
:root { --ink:#16181d; --ink2:#3a3e46; --muted:#62666e; --line:#d9d5cc; --paper:#f7f5f0; --blue:#1d5fbf; --red:#b42318; --amber:#a86a00; --green:#1f7a3a; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--paper); color: var(--ink); font-family: Pretendard, -apple-system, 'Apple SD Gothic Neo', 'Malgun Gothic', sans-serif;
       font-size: 15px; line-height: 1.6; word-break: keep-all; overflow-wrap: anywhere; }
header.x-top { background: #fff; border-bottom: 1px solid var(--line); padding: 18px 24px 0; }
.x-wrap { max-width: 1280px; margin: 0 auto; }
.x-top h1 { font-size: 22px; margin: 0; }
.x-top p { margin: 4px 0 12px; color: var(--ink2); font-size: 14.5px; }
.x-tabs { display: flex; gap: 4px; }
.x-tab { border: 0; background: none; font: inherit; font-weight: 700; font-size: 15.5px; padding: 8px 14px; border-bottom: 3px solid transparent; color: var(--muted); cursor: pointer; }
.x-tab[aria-selected="true"] { color: var(--ink); border-bottom-color: var(--blue); }
main { padding: 18px 24px 40px; }
.x-pane[hidden] { display: none; }
#walkwrap { position: relative; width: 100%; overflow: hidden; border-radius: 10px; background: #26282d; }
#walk { position: absolute; left: 0; top: 0; width: 1280px; height: 720px; transform-origin: 0 0; }
#walk .scene { display: none; }
#walk .scene.on { display: block; }
.x-ctl { display: flex; align-items: center; gap: 8px; margin-top: 12px; flex-wrap: wrap; }
.x-btn { font: inherit; font-weight: 700; border: 1.5px solid var(--ink2); background: #fff; color: var(--ink); border-radius: 8px; padding: 6px 14px; cursor: pointer; }
.x-btn.primary { background: var(--ink); color: #fff; border-color: var(--ink); }
.x-btn:disabled { opacity: .4; cursor: default; }
.x-count { font-variant-numeric: tabular-nums; color: var(--ink2); margin-left: 4px; }
.x-note { color: var(--muted); font-size: 13.5px; }
.x-explore { display: grid; grid-template-columns: 330px minmax(0, 1fr); gap: 18px; align-items: start; }
.x-filters { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-bottom: 10px; }
.x-chip { font: inherit; font-size: 13.5px; font-weight: 700; border: 1.5px solid var(--line); background: #fff; border-radius: 999px; padding: 3px 11px; cursor: pointer; color: var(--ink2); }
.x-chip[aria-pressed="true"] { border-color: var(--ink); color: var(--ink); box-shadow: inset 0 0 0 1px var(--ink); }
.x-list { list-style: none; margin: 0; padding: 0; max-height: 78vh; overflow: auto; border: 1px solid var(--line); border-radius: 10px; background: #fff; }
.x-list li button { all: unset; box-sizing: border-box; display: block; width: 100%; padding: 9px 12px; border-bottom: 1px solid #eee; cursor: pointer; }
.x-list li button:hover { background: #f3f1ec; }
.x-list li button[aria-current="true"] { background: #eaf1fc; box-shadow: inset 3px 0 0 var(--blue); }
.x-list .no { font-size: 12.5px; color: var(--muted); font-variant-numeric: tabular-nums; }
.x-list .tt { font-weight: 700; font-size: 14px; line-height: 1.4; }
.x-list .meta { margin-top: 3px; display: flex; gap: 4px; flex-wrap: wrap; }
.x-pill { display: inline-block; font-size: 12px; font-weight: 700; border-radius: 6px; padding: 0 7px; border: 1.5px solid #8b9099; color: var(--ink2); white-space: nowrap; }
.x-pill.no { background: var(--red); border-color: var(--red); color: #fff; }
.x-pill.cond { color: var(--amber); border-color: #c98a1a; }
.x-pill.ask { color: var(--blue); border-color: var(--blue); }
.x-pill.ok { background: var(--green); border-color: var(--green); color: #fff; }
.x-pill.prov { background: #c98a1a; border-color: #c98a1a; color: #fff; }
.x-pill.blocked { background: var(--ink); border-color: var(--ink); color: #fff; }
.x-pill.diff { border-style: dashed; color: var(--red); border-color: var(--red); }
.x-card { background: #fff; border: 1px solid var(--line); border-radius: 10px; padding: 14px 16px; margin-bottom: 14px; }
.x-card h2 { font-size: 16.5px; margin: 0 0 10px; }
.x-card h3 { font-size: 14.5px; margin: 12px 0 6px; color: var(--ink2); }
.x-head .tt { font-size: 19px; font-weight: 800; line-height: 1.4; }
.x-head .sub { color: var(--ink2); font-size: 14px; margin-top: 4px; }
.x-big { font-size: 30px; font-weight: 800; line-height: 1.2; }
.x-row { display: flex; gap: 10px; flex-wrap: wrap; align-items: baseline; }
.x-tbl { width: 100%; border-collapse: collapse; font-size: 14px; }
.x-tbl th, .x-tbl td { text-align: left; vertical-align: top; padding: 6px 8px; border-bottom: 1px solid #eee; }
.x-tbl th { font-size: 12.5px; color: var(--muted); font-weight: 700; background: #fbfaf7; }
.x-scroll { overflow-x: auto; }
.x-quote { background: #fbfaf7; border-left: 3px solid #c9c4b8; padding: 5px 9px; margin: 5px 0; font-size: 13.5px; }
.x-loc { font-size: 12px; color: var(--muted); font-family: Menlo, Consolas, monospace; overflow-wrap: anywhere; }
.x-sig { display: flex; justify-content: space-between; gap: 10px; padding: 6px 0; border-bottom: 1px solid #eee; }
.x-sig .d { color: var(--muted); font-size: 13px; text-align: right; }
.x-src { font-size: 13.5px; line-height: 1.65; }
.x-src .ln { color: #9aa0a8; font-family: Menlo, monospace; font-size: 11px; margin-right: 6px; }
.x-src .hl { background: #fff1a8; box-shadow: 0 0 0 1.5px #e0b400; border-radius: 3px; }
details summary { cursor: pointer; font-weight: 700; }
pre.x-json { background: #1e2127; color: #e6e6e6; border-radius: 8px; padding: 12px; font-size: 12px; line-height: 1.5; overflow: auto; max-height: 480px; white-space: pre-wrap; overflow-wrap: anywhere; }
.x-empty { color: var(--muted); }
.x-small { display: none; }
@media (max-width: 860px) {
  .x-explore { grid-template-columns: minmax(0, 1fr); }
  .x-list { max-height: 300px; }
  .x-small { display: block; }
  header.x-top, main { padding-left: 14px; padding-right: 14px; }
  .x-tbl.fields thead { display: none; }
  .x-tbl.fields tr { display: block; border-bottom: 1px solid #e4e1da; padding: 6px 0; }
  .x-tbl.fields td { display: block; border: 0; padding: 2px 4px; }
  .x-tbl.fields td[data-l]::before { content: attr(data-l) ' '; color: var(--muted); font-size: 12.5px; margin-right: 4px; }
}
"""

JS = r"""
const D = JSON.parse(document.getElementById('data').textContent);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const KIND = {'불가':'no','조건부':'cond','사람 확인':'ask','가능':'ok'};
const GATE = {'OK':'ok','PROVISIONAL':'prov','BLOCKED':'blocked'};
const won = n => n == null ? '-' : (n >= 1e8 ? (n/1e8).toFixed(2).replace(/\.?0+$/,'') + '억 원' : Math.round(n/1e4).toLocaleString() + '만 원');

// 탭
const tabs = [...document.querySelectorAll('.x-tab')];
function showTab(id) {
  tabs.forEach(t => t.setAttribute('aria-selected', t.dataset.pane === id));
  document.querySelectorAll('.x-pane').forEach(p => p.hidden = p.id !== id);
  if (id === 'pane-walk') fit();
  history.replaceState(null, '', '#' + (id === 'pane-walk' ? 'walk' : 'explore'));
}
tabs.forEach(t => t.addEventListener('click', () => showTab(t.dataset.pane)));

// 따라 보기
const scenes = [...document.querySelectorAll('#walk .scene')];
let cur = 0, timer = null;
const wrap = document.getElementById('walkwrap'), stage = document.getElementById('walk');
function fit() { if (!wrap.clientWidth) return; const s = wrap.clientWidth / 1280; stage.style.transform = `scale(${s})`; wrap.style.height = (720 * s) + 'px'; }
function go(n) {
  cur = Math.max(0, Math.min(scenes.length - 1, n));
  scenes.forEach((s, i) => s.classList.toggle('on', i === cur));
  document.getElementById('wcount').textContent = `${cur + 1} / ${scenes.length}`;
  document.getElementById('wprev').disabled = cur === 0;
  document.getElementById('wnext').disabled = cur === scenes.length - 1;
}
function stop() { clearTimeout(timer); timer = null; document.getElementById('wplay').textContent = '자동 재생'; }
function play() {
  if (timer) return stop();
  document.getElementById('wplay').textContent = '멈춤';
  if (cur === scenes.length - 1) go(0);
  const tick = () => { if (cur >= scenes.length - 1) return stop(); timer = setTimeout(() => { go(cur + 1); tick(); }, D.durs[cur] * 1000); };
  tick();
}
document.getElementById('wprev').onclick = () => { stop(); go(cur - 1); };
document.getElementById('wnext').onclick = () => { stop(); go(cur + 1); };
document.getElementById('wplay').onclick = play;
document.addEventListener('keydown', ev => {
  if (document.getElementById('pane-walk').hidden) return;
  if (ev.key === 'ArrowRight') { stop(); go(cur + 1); }
  if (ev.key === 'ArrowLeft') { stop(); go(cur - 1); }
});
window.addEventListener('resize', fit);
if (window.ResizeObserver) new ResizeObserver(fit).observe(wrap);

// 직접 보기
let gateF = 'all', diffOnly = false, sel = null;
const list = document.getElementById('xlist');
function visible() {
  return D.notices.filter(n => (gateF === 'all' || n.gate === gateF) && (!diffOnly || (n.primary && !n.primary.same)));
}
function renderList() {
  const v = visible();
  document.getElementById('xcount').textContent = `${v.length}건`;
  list.innerHTML = v.map(n => `<li><button type="button" data-no="${n.no}" aria-current="${n.no === sel}">
    <div class="no">${esc(n.no)} · ${esc(n.kind)}</div><div class="tt">${esc(n.title)}</div>
    <div class="meta"><span class="x-pill ${KIND[n.final] || ''}">${esc(n.final)}</span><span class="x-pill ${GATE[n.gate]}">${esc(n.gate)}</span>
    ${n.primary && !n.primary.same ? '<span class="x-pill diff">정답과 다름</span>' : ''}${n.excluded ? '<span class="x-pill">자동 제외</span>' : ''}</div></button></li>`).join('')
    || '<li class="x-empty" style="padding:12px">조건에 맞는 공고가 없습니다.</li>';
  list.querySelectorAll('button').forEach(b => b.onclick = () => select(b.dataset.no, true));
}
function loc(l) {
  if (!l || l.offset == null) return '<div class="x-loc">위치: 이 인용은 판정 조건의 근거 목록에 위치가 따로 적혀 있지 않습니다</div>';
  return `<div class="x-loc">${esc(l.doc)} · offset ${l.offset} · 길이 ${l.length}${l.exact ? ' · 원문과 글자 그대로 같음' : ''}</div>`;
}
const quotes = qs => qs.map(q => `<div class="x-quote">${esc(q.text)}${loc(q.loc)}</div>`).join('');
function select(no, scroll) {
  sel = no; renderList();
  const n = D.notices.find(x => x.no === no);
  const ans = n.answers.length ? n.answers.map(a => `<tr><td>${esc(a.label)}</td><td>${a.gold ? esc(a.gold) : '비어 있음'}</td>
     <td>${a.same == null ? '셈에서 뺌' : (a.same ? '같음' : '<b style="color:var(--red)">다름</b>')}</td><td>${a.ok}/${a.n}</td>
     <td>${a.diffs.map(d => `${esc(d.field)}: 정답 ${esc(d.gold)} / 도구 ${esc(d.tool)}`).join('<br>') || '-'}</td></tr>`).join('') : '';
  const st = n.stages, sec = k => st[k] ? st[k].sec.toFixed(1) + '초' : '-';
  const openai = Object.values(st).filter(s => !s.model.startsWith('claude')).reduce((a, s) => a + s.usd, 0);
  const claude = Object.values(st).filter(s => s.model.startsWith('claude')).reduce((a, s) => a + s.usd, 0);
  const ex = (n.no === D.demoNo && D.excerpt) ? `<div class="x-card"><h2>원문에서 인용 찾기(데모 공고만)</h2>
     <p class="x-note">저장소의 결과 사본에는 공고 원문 전문을 넣지 않았습니다. 데모 공고 한 건만 입찰참가자격 절을 넣고, 인용이 걸린 줄을 칠했습니다.</p>
     <div class="x-note">${esc(D.excerpt.doc)}</div><div class="x-src">${D.excerpt.lines.map(l => `<div><span class="ln">${l.n}</span><span class="${l.hl ? 'hl' : ''}">${esc(l.text)}</span></div>`).join('')}</div></div>` : '';
  document.getElementById('xdetail').innerHTML = `
  <div class="x-card x-head"><div class="x-loc">${esc(n.no)}</div><div class="tt">${esc(n.title)}</div>
    <div class="sub">${esc(n.kind)} · ${esc(n.method || '')} · 추정가격 ${won(n.price)} · 공고 ${esc(n.posted)} · 참가 등록 마감 ${esc(n.deadline || '-')}</div></div>
  <div class="x-card"><h2>③ 소기업 참여 판정</h2>
    <div class="x-row"><span class="x-big" style="color:${n.final === '불가' ? 'var(--red)' : 'var(--ink)'}">${esc(n.final)}</span>
    <span>AI 판정(Claude) <b>${esc(n.llm.label)}</b>, 확신 ${n.llm.conf ?? '-'} · 규칙 판정(코드) <b>${esc(n.code.label)}</b>${n.code.why.length ? ' (' + esc(n.code.why.join(', ')) + ')' : ''}</span></div>
    <h3>AI가 쓴 이유</h3><div>${esc(n.llm.reason)}</div>
    <h3>조건과 근거</h3>${n.conds.map(c => `<div style="margin:8px 0"><span class="x-pill ${KIND[c.kind] || ''}">${esc(c.kind)}</span> ${esc(c.what)}${quotes(c.quotes)}</div>`).join('') || '<div class="x-empty">조건 없음</div>'}</div>
  <div class="x-card"><h2>① 참가자격 9개 항목</h2><div class="x-scroll"><table class="x-tbl fields"><thead><tr><th>항목</th><th>값</th><th>신뢰도(잰 정확도)</th><th>판정 모델</th><th>설명과 인용</th></tr></thead><tbody>
    ${n.fields.map(f => `<tr><td><b>${esc(f.name)}</b></td><td data-l="값">${esc(f.value)}</td>
      <td data-l="신뢰도"><span class="x-pill ${f.label === '높음' ? 'ok' : 'prov'}">${esc(f.label)}</span> ${f.acc != null ? f.acc.toFixed(2) : '-'}</td>
      <td data-l="판정 모델">${f.decide ? esc(f.decide.choice) + ' ' + f.decide.p.toFixed(2) : '-'}</td>
      <td>${esc(f.detail)}${f.quotes.length ? `<details><summary>인용 ${f.quotes.length}개</summary>${quotes(f.quotes)}</details>` : ''}</td></tr>`).join('')}
    </tbody></table></div><p class="x-note">신뢰도는 항목마다 정답 33건으로 잰 정확도이고, 0.9 미만은 '낮음'입니다. 판정 모델 열은 gpt-decision이 고른 값과 그 확률입니다.</p></div>
  ${ex}
  <div class="x-card"><h2>② 독소 후보 ${n.toxic.length}개</h2>
    ${n.toxic.map(t => `<div style="margin:10px 0"><span class="x-pill">${esc(t.type)}</span> <b>${esc(t.title)}</b> <span class="x-note">확신 ${esc(t.conf)}${t.rule ? ' · 코드 규칙' : ''}</span>
      <div class="x-quote">${esc(t.quote)}${loc(t.loc)}</div><div style="font-size:14px">${esc(t.why)}</div></div>`).join('') || '<div class="x-empty">후보가 없습니다.</div>'}
    <p class="x-note">후보는 위법이라는 판단이 아니라 사람이 확인할 문장입니다.</p></div>
  <div class="x-card"><h2>④ 다시 검사</h2>
    ${n.signals.map(s => `<div class="x-sig"><span><span class="x-pill ${s.on ? 'prov' : 'ok'}">${s.on ? '켜짐' : '꺼짐'}</span> ${esc(s.name)}</span><span class="d">${s.on && s.detail ? esc(JSON.stringify(s.detail)) : ''}</span></div>`).join('')}
    <div class="x-row" style="margin-top:12px"><span>gate</span><span class="x-pill ${GATE[n.gate]}" style="font-size:15px">${esc(n.gate)}</span>
      <span>입찰 불가 자동 제외</span><b>${n.excluded ? '켜짐' : '꺼짐'}</b><span class="x-note">인용 ${n.quotes.found}/${n.quotes.n}개가 원문에 있음</span></div>
    ${n.excluded ? `<h3>제외 이유</h3>${n.excludedWhy.map(w => `<div>· ${esc(w)}</div>`).join('')}` : ''}
    <p class="x-note">인용이 하나라도 원문에 없으면 BLOCKED, 신호가 하나라도 켜지면 PROVISIONAL, 둘 다 없으면 OK입니다. 자동 제외는 AI와 규칙이 모두 '불가'이고 신호가 없고 인용이 모두 원문에 있을 때만 켭니다.</p></div>
  <div class="x-card"><h2>시간과 비용</h2>
    <div>걸린 시간 <b>${n.sec}초</b> (①③ ${sec('judge_qual')}, ② ${sec('judge_toxic')}, ④ 판정 모델 ${sec('decide')}) · 토큰 입력 ${n.tokens.in.toLocaleString()} · 출력 ${n.tokens.out.toLocaleString()}</div>
    <div>비용(추정) 약 ${(n.usd ?? 0).toFixed(3)}달러: OpenAI 몫 ${openai.toFixed(3)}달러, Claude 몫 ${claude.toFixed(3)}달러(구독으로 돌려 실제로 낸 돈 0)</div>
    <p class="x-note">시간과 토큰은 잰 값이고, 달러는 응답의 토큰 수에 공개 가격을 곱한 추정입니다.</p></div>
  <div class="x-card"><h2>정답과 비교</h2>${ans ? `<div class="x-scroll"><table class="x-tbl"><thead><tr><th>정답</th><th>정답 판정</th><th>도구 판정과</th><th>항목 맞음</th><th>다른 항목</th></tr></thead><tbody>${ans}</tbody></table></div>` : '<div class="x-empty">이 공고에는 정답이 없습니다.</div>'}
    <p class="x-note">AI 참고 답은 다른 AI가 같은 판정 기준서로 만든 답이라 도구와 독립이 아닙니다. 직접 만든 정답은 제가 도구 결과를 보기 전에 만든 답입니다.</p></div>
  <div class="x-card"><details><summary>company.json 원문 보기</summary><pre class="x-json">${esc(JSON.stringify(n.company, null, 2))}</pre></details></div>`;
  if (scroll && window.innerWidth <= 860) document.getElementById('xdetail').scrollIntoView({behavior: 'smooth'});
}
document.querySelectorAll('.x-chip[data-gate]').forEach(b => b.onclick = () => {
  gateF = b.dataset.gate; document.querySelectorAll('.x-chip[data-gate]').forEach(x => x.setAttribute('aria-pressed', x === b)); renderList();
});
document.getElementById('xdiff').onclick = ev => { diffOnly = !diffOnly; ev.currentTarget.setAttribute('aria-pressed', diffOnly); renderList(); };

go(0); renderList(); select(D.demoNo in Object.fromEntries(D.notices.map(n => [n.no, 1])) ? D.demoNo : D.notices[0].no, false);
showTab(location.hash === '#explore' ? 'pane-explore' : 'pane-walk');
"""


def page():
    counts = {g: sum(n["gate"] == g for n in NOTICES) for g in ("OK", "PROVISIONAL", "BLOCKED")}
    data = {"notices": NOTICES, "durs": DURS, "demoNo": DEMO_NO, "excerpt": EXCERPT}
    payload = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    walk = "".join(f'<section class="scene">{s}</section>' for s in SCENES)
    chips = '<button type="button" class="x-chip" data-gate="all" aria-pressed="true">전체 30</button>' + "".join(
        f'<button type="button" class="x-chip" data-gate="{g}" aria-pressed="false">{g} {c}</button>' for g, c in counts.items())
    return f"""<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>bid-judge 시연: 공고 판정 결과 직접 보기</title>
<style>{CSS}
{WALK_CSS}</style></head>
<body>
<header class="x-top"><div class="x-wrap">
<h1>bid-judge 시연</h1>
<p>나라장터 IT 장비 공고를 읽고 참가자격, 독소조항 후보, 소기업 판정, 신뢰도를 낸 결과입니다. 2026-12-14에 실제로 돌린 결과를 이 페이지 안에 넣어 두어서, 서버나 키 없이 열립니다. 발주기관 이름과 연락처는 가렸습니다. 자동 제외가 켜진 3건은 이 30건을 보고 고친 규칙(이미 '불가'이면 '처리 기간 모름' 신호를 뺌)으로 켜졌으므로, 새 공고에서 다시 재기 전까지는 낙관적인 결과입니다.</p>
<div class="x-tabs" role="tablist">
<button type="button" class="x-tab" role="tab" data-pane="pane-walk" aria-selected="true">따라 보기</button>
<button type="button" class="x-tab" role="tab" data-pane="pane-explore" aria-selected="false">직접 보기(공고 30건)</button>
</div></div></header>
<main class="x-wrap">
<section id="pane-walk" class="x-pane" role="tabpanel">
<div id="walkwrap"><div id="walk">{walk}</div></div>
<div class="x-ctl"><button type="button" class="x-btn" id="wprev">이전</button><button type="button" class="x-btn primary" id="wnext">다음</button>
<button type="button" class="x-btn" id="wplay">자동 재생</button><span class="x-count" id="wcount"></span>
<span class="x-note">← → 키로도 넘깁니다. 공고 한 건을 실제로 돌린 기록입니다(실행 50초).</span></div>
<p class="x-note x-small">휴대폰에서는 장면 글자가 작게 보입니다. 가로로 돌려 보시거나 '직접 보기'를 쓰시면 읽기 쉽습니다.</p>
</section>
<section id="pane-explore" class="x-pane" role="tabpanel" hidden>
<div class="x-explore">
<div><div class="x-filters">{chips}<button type="button" class="x-chip" id="xdiff" aria-pressed="false">정답과 다름만</button><span class="x-note" id="xcount"></span></div>
<ul class="x-list" id="xlist"></ul>
<p class="x-note">'정답과 다름'은 공고마다 먼저 쓰는 정답(직접 만든 정답 검토 반영, 없으면 AI 참고 답)과 판정을 비교한 것입니다.</p></div>
<div id="xdetail"></div>
</div>
</section>
</main>
<script type="application/json" id="data">{payload}</script>
<script>{JS}</script>
</body></html>"""


def check_names(html):
    """demo-v3를 만들 때 쓴 이름 검사를 넓힌 것. 하나라도 남으면 파일을 쓰지 않고 멈춘다."""
    if not MASK:
        return
    left = [v for v in NAME_LIST if v in html]
    left += [a for a in ALIAS_LIST if re.search(r"(?<![A-Za-z])" + re.escape(a) + r"(?![A-Za-z])", html)]
    left += [m for m in set(re.findall(r"[가-힣]{2,}(?:대학교|고등학교|도서관|교육원)", html))]
    if left:
        sys.exit(f"기관 이름이 남았습니다(가리기 목록을 늘리세요): {sorted(set(left))[:20]}")
    phones = re.findall(r"0\d{1,2}-\d{3,4}-\d{4}", html)
    if phones:
        sys.exit(f"전화번호가 남았습니다: {phones[:5]}")


if __name__ == "__main__":
    html = page()
    check_names(html)
    OUT.write_text(html)
    print(OUT, f"{OUT.stat().st_size / 1024:.0f}KB", f"공고 {len(NOTICES)}건, 장면 {len(SCENES)}개, 원문 발췌 {'있음' if EXCERPT else '없음'}")
