"""도구 결과(data/runs/<실행>/<공고번호>/)를 정답과 대 본다. 보고서 3절(정확도)과 5절(gate별 틀린 판정)의 숫자를 낸다.
  bid-judge eval data/runs/20261214-final-a data/runs/20261214-final-b ... [--sets data/sets.json]
                 [--answers reference-ai=<폴더>] [--out data/eval/<이름>.json]
실행 폴더를 여럿 주면 뒤 폴더가 앞 폴더의 같은 공고를 덮는다(실패한 공고를 다시 돌린 폴더를 뒤에 둔다).
정답 칸이 비어 있으면(성일이 정하지 못한 칸) 채점에서 뺀다. 판정은 정답이 비어 있어도 센다(틀림으로 셈).
채점 규칙의 원본은 research/2026-12-12-selector/exp3_score.py runs()(2026-12-14)다."""
import json
import re
import statistics
from pathlib import Path

# 칸과 선택지, 같은 값 규칙: research/2026-12-12-selector/check_ref.py(2026-12-14)에서 그대로 옮김
FIELDS = {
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
SAME_VALUE = {"언급 없음": "공급 포함"}  # 제조공급에서 둘은 판정에 같은 뜻이라 같게 센다(2026-12-14 성일 결정 bj-261214-48)


def values_of(v):
    """성일 정답의 규모제한은 문서가 여러 범위로 읽히면 목록으로 둔다(2026-12-14 성일 결정 bj-261214-09)."""
    return list(v) if isinstance(v, list) else [v]


def same(gold, pred):
    # '공급 포함'은 제조공급에만 있어 다른 칸의 '언급 없음'끼리는 그대로 같다
    norm = lambda v: SAME_VALUE.get(v, v)  # noqa: E731
    return norm(pred) in [norm(v) for v in values_of(gold)]


def filled(v):
    return v not in (None, "", [])


# 인용을 판정 단위에 잇는 규칙: research/2026-12-12-selector/seldata.py squash·hits(2026-12-14)에서 그대로 옮김
def squash(s):
    # 제어 문자도 뺀다: 일부 PDF는 띄어쓰기 자리에 U+0001을 둔다
    return re.sub(r"[\s|\x00-\x1f]+", "", s or "")


def with_sq(units):
    return [{**u, "sq": squash("".join(u.get("raw") or [u["text"]]))} for u in units]


def hits(quote, units, min_len=6):
    """인용 하나가 걸치는 단위들. 인용이 단위 안에 있거나, 단위가 인용 안에 있거나(여러 단위에 걸침),
    인용 앞 12글자나 뒤 12글자가 단위에 있으면(앞뒤를 자른 인용) 잇는다."""
    q = squash(quote)
    if len(q) < 4:
        return []
    out = [u["id"] for u in units if u["sq"] and (q in u["sq"] or (len(u["sq"]) >= min_len and u["sq"] in q))]
    if out:
        return out
    head, tail = q[:12], q[-12:]
    return [u["id"] for u in units if len(q) >= 12 and (head in u["sq"] or tail in u["sq"])]


def load_runs(run_dirs):
    """공고번호 → {result, company, units}. 뒤 폴더가 앞 폴더를 덮는다."""
    out = {}
    for d in run_dirs:
        for f in sorted(Path(d).glob("*/result.json")):
            c = f.with_name("company.json")
            u = f.with_name("units.json")
            out[f.parent.name] = {"result": json.loads(f.read_text()),
                                  "company": json.loads(c.read_text()) if c.exists() else {},
                                  "units": with_sq(json.loads(u.read_text())) if u.exists() else []}
    return out


def final_label(r):
    return r["verdict"].get("final") or r["verdict"]["llm"]["label"]


def gold_toxic(g):
    seen, out = set(), []
    for t in g.get("toxic", []):
        q = squash(t["quote"])
        if q and q not in seen:
            seen.add(q)
            out.append(t["quote"])
    return out


def score_fields(g, r):
    return {f: same(g["qualifications"][f]["value"], r["qualifications"][f]["value"])
            for f in FIELDS if filled(g["qualifications"][f]["value"])}


def score_toxic(g, r, units, rule=True):
    """정답 문장 짚음(정답 인용이 걸친 단위에 후보가 하나라도 걸치면 짚음)과 후보 정밀도(후보가 정답 단위에 걸침).
    단위에 잇지 못한 정답 문장은 세지 않고, 단위에 잇지 못한 후보는 틀린 후보로 센다."""
    cands = [t for t in r["toxic"] if rule or t.get("source") != "rule"]
    cs = [set(hits(t["quote"], units)) for t in cands]
    gq = [s for s in (set(hits(q, units)) for q in gold_toxic(g)) if s]
    gu = set().union(*gq) if gq else set()
    got = set().union(*cs) if cs else set()
    return {"hit": sum(bool(s & got) for s in gq), "gold": len(gq), "good": sum(bool(c & gu) for c in cs), "cand": len(cs)}


def ratio(a, b):
    return a / b if b else None


def evaluate(runs, sets, answer_dirs):
    """runs: load_runs 결과. sets: data/sets.json. answer_dirs: 정답 이름 → 폴더."""
    def answer(name, no):
        p = Path(answer_dirs.get(name, "")) / f"{no}.json"
        return json.loads(p.read_text()) if answer_dirs.get(name) and p.exists() else None

    groups = {}
    for gname, grp in sets["groups"].items():
        rows = []
        for no in grp["notices"]:
            g = answer(grp["answers"], no)
            if no not in runs or g is None:
                continue
            x = runs[no]
            r = x["result"]
            fs = score_fields(g, r)
            rows.append({"notice": no, "fields_ok": sum(fs.values()), "fields": len(fs),
                         "wrong_fields": sorted(f for f, ok in fs.items() if not ok),
                         "gold_label": g["verdict"]["label"], "label": final_label(r), "review": r["review"]["needed"],
                         "toxic": score_toxic(g, r, x["units"]), "toxic_llm": score_toxic(g, r, x["units"], rule=False)})
        if not rows:
            continue
        tot = lambda key, k: sum(row[key][k] for row in rows)  # noqa: E731
        wrong = [row for row in rows if row["label"] != row["gold_label"]]
        groups[gname] = {
            "label": grp["label"], "n": len(rows),
            "field_acc": ratio(sum(row["fields_ok"] for row in rows), sum(row["fields"] for row in rows)),
            "fields": sum(row["fields"] for row in rows),
            "verdict_ok": len(rows) - len(wrong), "verdict_wrong_caught": sum(row["review"] for row in wrong),
            "verdict_gold_blank": sum(not filled(row["gold_label"]) for row in rows),
            "toxic": {"recall": ratio(tot("toxic", "hit"), tot("toxic", "gold")), "gold": tot("toxic", "gold"),
                      "precision": ratio(tot("toxic", "good"), tot("toxic", "cand")), "cand": tot("toxic", "cand"),
                      "recall_llm_only": ratio(tot("toxic_llm", "hit"), tot("toxic_llm", "gold"))},
            "rows": rows,
        }

    primary = {}
    for gname in sets.get("primary", []):
        grp = sets["groups"][gname]
        for no in grp["notices"]:
            if no in runs and no not in primary:
                g = answer(grp["answers"], no)
                if g is not None:
                    primary[no] = g["verdict"]["label"]
    gates = {}
    for no, x in runs.items():
        gate = (x["company"].get("review") or {}).get("gate", "?")
        e = gates.setdefault(gate, {"n": 0, "wrong": 0, "unscored": 0})
        e["n"] += 1
        if no in primary:
            e["wrong"] += final_label(x["result"]) != primary[no]
        else:
            e["unscored"] += 1

    rs = [x["result"] for x in runs.values()]
    secs = [sum(r["seconds"].values()) for r in rs]
    toks = [sum(u.get("input_tokens", 0) for u in r["usage"]) for r in rs]
    usd_api = sum(u.get("usd_est") or 0 for r in rs for u in r["usage"] if not u["model"].endswith("@claude-p"))
    usd_claude = sum(u.get("usd_est") or 0 for r in rs for u in r["usage"] if u["model"].endswith("@claude-p"))
    finals, signals = {}, {}
    for r in rs:
        finals[final_label(r)] = finals.get(final_label(r), 0) + 1
        for s in {s["signal"] for s in r["review"]["signals"]}:
            signals[s] = signals.get(s, 0) + 1
    n = len(rs)
    ops = {"n": n, "review": sum(r["review"]["needed"] for r in rs), "finals": finals, "signals": signals,
           "seconds_median": statistics.median(secs) if secs else None, "seconds_max": max(secs, default=None),
           "input_tokens_median": statistics.median(toks) if toks else None, "input_tokens_max": max(toks, default=None),
           "usd_api_per_notice": ratio(usd_api, n), "usd_claude_list_per_notice": ratio(usd_claude, n),
           "usd_note": "usd_est 합(공개 가격으로 셈한 추정). Claude는 구독(claude -p)으로 돌아 실제로 낸 돈은 0이다"}
    return {"groups": groups, "gates": gates, "ops": ops}


def fmt(x, d=3):
    return "-" if x is None else f"{x:.{d}f}"


def text(res):
    lines = ["| 묶음 | 건수 | 칸 정확도 | 판정 | 틀린 판정 중 재검토로 잡힘 | 독소 문장 짚음 | (LLM 후보만) | 후보 정밀도 |",
             "|---|---|---|---|---|---|---|---|"]
    for g in res["groups"].values():
        t = g["toxic"]
        lines.append(f"| {g['label']} | {g['n']} | {fmt(g['field_acc'])} ({g['fields']}칸) | {g['verdict_ok']}/{g['n']} | "
                     f"{g['verdict_wrong_caught']}/{g['n'] - g['verdict_ok']} | {fmt(t['recall'], 2)} ({t['gold']}문장) | "
                     f"{fmt(t['recall_llm_only'], 2)} | {fmt(t['precision'], 2)} ({t['cand']}개) |")
    lines += ["", "| gate | 공고 | 정답과 다른 판정 | 정답 없음 |", "|---|---|---|---|"]
    for gate in sorted(res["gates"]):
        e = res["gates"][gate]
        lines.append(f"| {gate} | {e['n']} | {e['wrong']} | {e['unscored']} |")
    o = res["ops"]
    lines += ["", f"공고 {o['n']}건, 재검토 {o['review']}건. 최종 판정 {o['finals']}",
              f"신호별 공고 수 {o['signals']}",
              f"건당 시간 중앙 {fmt(o['seconds_median'], 1)}초, 최대 {fmt(o['seconds_max'], 1)}초. "
              f"입력 토큰 중앙 {o['input_tokens_median']:,.0f}, 최대 {o['input_tokens_max']:,}",
              f"비용 추정: OpenAI {fmt(o['usd_api_per_notice'], 4)}달러/건, Claude 공개 가격 {fmt(o['usd_claude_list_per_notice'], 4)}달러/건"
              f"(구독이라 실제로 낸 돈 0)"]
    return "\n".join(lines)
