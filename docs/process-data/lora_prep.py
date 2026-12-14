"""lora_run.py의 일감을 만들고(prep), 돌아온 답을 기존 지표로 채점한다(score). 2026-12-14 16시 반, 제출 전 빠른 확인.
라벨과 지표는 앞선 갈래와 같다: A 선별은 learn.labels("E1","A3")와 learn_select.kept_at_recall, B 항목은 learn_fields.load_items와
metrics, C 독소 줄은 learn_toxic.build와 at_rate·metrics. 평가 묶음은 학습 안 한 kanana의 기존 결과와 같은 일감이다.
  uv run --no-project --with numpy --with scikit-learn python -I lora_prep.py prep
  uv run --no-project --with numpy --with scikit-learn python -I lora_prep.py score A"""
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
OUT = HERE / "out4"
SEED = 20261214
BASE_CFG = {"r": 8, "alpha": 16, "lr": 1e-4, "epochs": 2, "accum": 4, "seed": SEED, "max_train_seconds": 25 * 60}


def prep_A():
    import learn as L
    y = L.labels("E1", "A3")
    jobs = json.loads((HERE / "out1" / "jobs" / "sel_E1_A3.json").read_text())
    train, ev = [], []
    npos = sum(1 for s, v in y.values() if s == "dev" and v)
    nneg = sum(1 for s, v in y.values() if s == "dev" and not v)
    wpos = min(10.0, nneg / npos)
    for j in jobs:
        s, v = y[j["id"]]
        q = j["questions"]["sel"]
        if s == "dev":
            pos = [k for k in q["criteria"] if k != "없음"]
            train.append({"id": j["id"], "state": j["state"], "qid": "sel", "question": q, "pos": pos, "y": v,
                          "w": wpos if v else 1.0})
        else:
            ev.append(j)
    cfg = dict(BASE_CFG, max_train_tokens=20480, base_runs=0)
    return {"stage": "A", "cfg": cfg, "train": train, "eval": ev,
            "note": f"학습=개발 덩어리 {len(train)}(양성 {npos}, 양성 무게 {wpos:.1f}), 평가=확인+정답 덩어리 {len(ev)}"}


def prep_B():
    import learn_fields as LF
    items = LF.load_items()
    jobs = {j["id"]: j for j in json.loads((HERE / "out3" / "jobs" / "X2.json").read_text())}
    train, skipped = [], 0
    for it in items:
        if it["set"] == "gold":
            continue
        pos = [c for c, h in zip(it["choices"], it["hit"]) if h]
        if not pos:
            skipped += 1
            continue
        j = jobs[it["key"]]
        train.append({"id": f"{it['key']}|{it['field']}", "state": j["state"], "qid": it["field"],
                      "question": j["questions"][it["field"]], "pos": pos, "y": 1, "w": 1.0})
    gold_keys = sorted({it["key"] for it in items if it["set"] == "gold"})
    ev = [jobs[k] for k in gold_keys]
    cfg = dict(BASE_CFG, max_train_tokens=8192, base_runs=2)
    return {"stage": "B", "cfg": cfg, "train": train, "eval": ev,
            "note": f"학습=AI 참고 답 항목 {len(train)}(공고 {len({t['id'].split('|')[0] for t in train})}, 선택지 밖 정답 {skipped} 뺌), "
                    f"학습 입력은 8,192토큰에서 자름, 평가=성일 정답 공고 {len(ev)}(20,480토큰)"}


def prep_C():
    import learn_toxic as LT
    rows, *_ = LT.build()
    jobs = json.loads((HERE / "out3" / "jobs" / "X1dec_pairs.json").read_text())
    where = {}
    for j in jobs:
        key = j["id"].rsplit("#", 1)[0]
        for uid in j["questions"]:
            where[(key, uid)] = j
    specs = sorted({r[2] for r in rows})
    rng = random.Random(SEED)
    rng.shuffle(specs)
    halves = [set(specs[: len(specs) // 2]), set(specs[len(specs) // 2:])]
    out = {}
    for f in (0, 1):
        held = halves[f]
        tr_rows = [r for r in rows if r[2] not in held and (r[0], r[1]) in where]
        pos = [r for r in tr_rows if r[4]]
        neg = [r for r in tr_rows if not r[4]]
        neg = random.Random(SEED + f).sample(neg, min(len(neg), 10 * len(pos)))
        train = []
        for k, u, spec, side, lab in pos + neg:
            j = where[(k, u)]
            train.append({"id": f"{k}|{u}", "state": j["state"], "qid": u, "question": j["questions"][u],
                          "pos": ["true"], "y": lab, "w": 3.0 if lab else 1.0})
        ev = [j for j in jobs if j["id"].split("-")[1] in held]
        cfg = dict(BASE_CFG, max_train_tokens=20480, base_runs=0)
        out[f"C{f}"] = {"stage": f"C{f}", "cfg": cfg, "train": train, "eval": ev, "held_specs": sorted(held),
                        "note": f"묶음 {f}: 학습 사례 {len(specs) - len(held)}(고친 줄 {len(pos)}, 고치지 않은 줄 표본 {len(neg)}, 양성 무게 3), "
                                f"평가 사례 {len(held)}(일감 {len(ev)})"}
    return out


def prep(which):
    OUT.mkdir(exist_ok=True)
    made = {}
    if "A" in which:
        made["A"] = prep_A()
    if "B" in which:
        made["B"] = prep_B()
    if "C" in which:
        made.update(prep_C())
    for s, job in made.items():
        (OUT / f"lora_jobs_{s}.json").write_text(json.dumps(job, ensure_ascii=False))
        print(s, len(job["train"]), len(job["eval"]), job["note"])


def gpu_usd(raws):
    """추정: Modal A100-80GB 단가(시간당 2.50달러로 잡음) × 컨테이너 안에서 잰 시간. 이미지 빌드·대기 시간은 빠진다."""
    secs = sum(r.get("total_seconds", 0) for r in raws)
    return {"container_seconds": secs, "usd_est": round(secs / 3600 * 2.50, 3), "price_assumed": "A100-80GB 2.50달러/시간(추정)"}


def run_info(r):
    return {"gpu": r.get("gpu"), "n_train": r.get("n_train"), "n_eval": r.get("n_eval"), "cfg": r.get("cfg"),
            "train_log": r.get("train_log"), "load_s": r.get("load_seconds"), "train_s": r.get("train_seconds"),
            "eval_s": r.get("eval_seconds"), "base_eval_s": r.get("base_eval_seconds"), "total_s": r.get("total_seconds"),
            "errors": sum("error" in x for x in r.get("lora_rows", [])), "n_lora_params": r.get("n_lora_params")}


def score_A():
    from sklearn.metrics import roc_auc_score

    import auc as AU
    import learn as L
    from learn_select import code_flags, kept_at_recall
    r = json.loads((OUT / "lora_raw_A.json").read_text())
    job = json.loads((OUT / "lora_jobs_A.json").read_text())
    y = L.labels("E1", "A3")
    fl = code_flags(y)
    lora = {}
    for row in r["lora_rows"]:
        p = ((row.get("answers") or {}).get("sel") or {}).get("probabilities")
        if p:
            lora[row["id"]] = 1 - p.get("없음", 0)
    base = AU.probs(HERE / "out1" / "k_sel_E1_A3.json")
    res = {"what": "A 선별: 덩어리에 참가자격 핵심 근거가 들었나. 점수=1-P(없음)", "note": job["note"], "run": run_info(r)}
    for s in ("confirm", "gold"):
        ids = [i for i, (ss, _) in y.items() if ss == s and i in lora and i in base]
        yy = [y[i][1] for i in ids]
        ch = [fl[i][2] for i in ids]
        res[s] = {"n": len(ids), "pos": int(sum(yy))}
        for name, sc in (("kanana", base), ("kanana_lora", lora)):
            v = [sc[i] for i in ids]
            res[s][name] = {"auc": float(roc_auc_score(yy, v)), "kept_at_recall95": kept_at_recall(v, yy, ch)}
    res["cost"] = gpu_usd([r])
    return res


def b_metrics(items, probs_of):
    import learn_fields as LF
    preds = []
    for it in items:
        p = probs_of(it)
        if p is None:
            continue
        p = np.array([p.get(c, 0.0) for c in it["choices"]])
        p = p / p.sum() if p.sum() > 0 else p
        j = int(p.argmax())
        preds.append((int(it["hit"][j]), float(p[j])))
    return LF.metrics(preds)


def score_B():
    import learn_fields as LF
    r = json.loads((OUT / "lora_raw_B.json").read_text())
    job = json.loads((OUT / "lora_jobs_B.json").read_text())
    items = [it for it in LF.load_items() if it["set"] == "gold"]

    def table(rows):
        return {x["id"]: x["answers"] for x in rows if "answers" in x}

    lora = table(r["lora_rows"])
    bases = [table(b) for b in r.get("base_rows", [])]
    res = {"what": "B 항목 판정: 9개 참가자격 항목의 선택지. 평가=성일 정답 10건", "note": job["note"], "run": run_info(r)}
    res["kanana_file"] = LF.metrics([(int(it["hit"][LF.raw(it, "kanana")[0]]), LF.raw(it, "kanana")[1]) for it in items])
    for n, b in enumerate(bases):
        res[f"kanana_rerun{n + 1}"] = b_metrics(items, lambda it, b=b: (b.get(it["key"], {}).get(it["field"]) or {}).get("probabilities"))
    res["kanana_lora"] = b_metrics(items, lambda it: (lora.get(it["key"], {}).get(it["field"]) or {}).get("probabilities"))
    if len(bases) == 2:
        same, diff, n = 0, 0.0, 0
        for k in bases[0]:
            for f, a in bases[0][k].items():
                b2 = bases[1].get(k, {}).get(f)
                if not b2:
                    continue
                n += 1
                same += a["choice"] == b2["choice"]
                diff = max(diff, max(abs(a["probabilities"][c] - b2["probabilities"].get(c, 0)) for c in a["probabilities"]))
        res["consistency_untrained_twice"] = {"questions": n, "same_choice_rate": same / n if n else None,
                                              "max_prob_diff": diff}
    res["cost"] = gpu_usd([r])
    return res


def score_C():
    import learn_toxic as LT
    raws = [json.loads((OUT / f"lora_raw_C{f}.json").read_text()) for f in (0, 1)]
    notes = [json.loads((OUT / f"lora_jobs_C{f}.json").read_text())["note"] for f in (0, 1)]
    rows, X, kp, gp, P = LT.build()
    probs = defaultdict(dict)
    for r in raws:
        for row in r["lora_rows"]:
            if "answers" not in row:
                continue
            key = row["id"].rsplit("#", 1)[0]
            for uid, a in row["answers"].items():
                probs[key][uid] = float(a["noul"])
    covered = sum((k, u) in {(kk, uu) for kk in probs for uu in probs[kk]} for k, u, *_ in rows)
    base = {}
    for m in ("gpt", "kanana"):
        pm = defaultdict(dict)
        for (k, u), p in P[m].items():
            pm[k][u] = p
        base[m] = pm
    rate = LT.metrics(base["gpt"], 0.5)["flag_rate"]
    res = {"what": "C 독소 줄: 발주기관이 고친 줄인가. 수정 사례를 반씩 나눈 2묶음, 각 묶음은 다른 반으로 학습", "note": notes,
           "runs": [run_info(r) for r in raws], "rows": len(rows), "rows_scored": covered, "match_rate": rate,
           "gpt_decision": LT.at_rate(base["gpt"], rows, rate), "kanana": LT.at_rate(base["kanana"], rows, rate),
           "kanana_lora": LT.at_rate(probs, rows, rate), "kanana_lora_thr0.5": LT.metrics(probs, 0.5)}
    res["cost"] = gpu_usd(raws)
    return res


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "prep":
        prep(sys.argv[2] if len(sys.argv) > 2 else "ABC")
    else:
        st = sys.argv[2]
        res = {"A": score_A, "B": score_B, "C": score_C}[st]()
        (OUT / f"lora_{st}.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
        print(json.dumps(res, ensure_ascii=False, indent=1)[:4000])
