"""갈래 A(2026-12-14 16시): 참가자격 항목 판정에서 판정 모델 출력 위에 가벼운 학습을 더하면 나아질 여지가 있는가.
모델 자체를 학습하지 않는다. kanana(k_X2.json)와 gpt-decision(X2_gpt.json)이 항목마다 낸 선택지 확률을 특징으로,
'이 선택지가 정답인가'를 로지스틱 회귀로 배우고 항목마다 점수가 가장 높은 선택지를 고른다(조건부 로짓 근사).
정답 불러오기와 값 같게 보기는 exp3_score.py와 같다(exp3.gold_of, check_ref.same). 공고 단위로만 나눈다.
  uv run --no-project --with numpy --with scikit-learn python -I learn_fields.py"""
import json
import sys
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp3 as E  # noqa: E402
from check_ref import FIELDS as VALUES, same  # noqa: E402

OUT = HERE / "out4"
EPS = 1e-3
SET_WHICH = {"dev": "sub", "confirm": "sub", "extra": "sub", "gold": "reviewed"}
SET_NAME = {"dev": "dev", "confirm": "confirm", "extra": "extra", "gold": "gold·반영판"}
VARIANTS = {
    "prior": ["prior"],
    "k": ["lk", "tk", "prior"],
    "g": ["lg", "tg", "prior"],
    "kg": ["lk", "tk", "lg", "tg", "prior"],
    "kg_noprior": ["lk", "tk", "lg", "tg"],
}


def filled(v):
    return v not in (None, "", [])


def load_items():
    kd = json.loads((E.OUT / "k_X2.json").read_text())
    kan = {r["id"]: r["answers"] for r in kd["rows"] if "answers" in r}
    gpt = {r["key"]: r["answers"] for r in json.loads((E.OUT / "X2_gpt.json").read_text()) if "answers" in r}
    items = []
    for s, keys in E.SETS.items():
        for key in keys:
            if key not in kan or key not in gpt:
                continue
            g = E.gold_of(key, SET_WHICH[s])
            for f, choices in VALUES.items():
                gv = g["qualifications"][f]["value"]
                if not filled(gv):
                    continue
                ka, ga = kan[key].get(f) or {}, gpt[key].get(f) or {}
                if "probabilities" not in ka or "probabilities" not in ga:
                    continue
                pk = np.array([ka["probabilities"].get(c, 0.0) for c in choices])
                pg = np.array([ga["probabilities"].get(c, 0.0) for c in choices])
                hit = np.array([same(gv, c) for c in choices], dtype=int)
                items.append({"key": key, "set": s, "field": f, "choices": choices, "pk": pk, "pg": pg, "hit": hit})
    return items


def prior_table(train):
    cnt = {}
    for it in train:
        for c, h in zip(it["choices"], it["hit"]):
            a, b = cnt.get((it["field"], c), (0, 0))
            cnt[(it["field"], c)] = (a + h, b + 1)
    return cnt


def feats(it, names, prior):
    rows = []
    tk, tg = it["pk"].argmax(), it["pg"].argmax()
    for j, c in enumerate(it["choices"]):
        a, b = prior.get((it["field"], c), (0, 0))
        v = {"lk": np.log(it["pk"][j] + EPS), "tk": float(j == tk), "lg": np.log(it["pg"][j] + EPS), "tg": float(j == tg),
             "prior": np.log((a + 0.5) / (b + 1.0))}
        rows.append([v[n] for n in names])
    return np.array(rows)


def fit(train, names):
    prior = prior_table(train)
    X = np.vstack([feats(it, names, prior) for it in train])
    y = np.concatenate([it["hit"] for it in train])
    clf = LogisticRegression(C=1.0, max_iter=2000).fit(X, y)
    return clf, prior


def predict(model, it, names):
    clf, prior = model
    z = clf.decision_function(feats(it, names, prior))
    p = np.exp(z - z.max())
    p /= p.sum()
    j = int(p.argmax())
    return j, float(p[j])


def raw(it, how):
    p = {"kanana": it["pk"], "gpt": it["pg"], "avg": (it["pk"] + it["pg"]) / 2}[how]
    p = p / p.sum() if p.sum() > 0 else p
    j = int(p.argmax())
    return j, float(p[j])


def metrics(preds):
    """preds: [(맞음, 확신)]. cover95는 확신 높은 순으로 쌓아 정확도 0.95를 지키는 가장 큰 비율(평가 묶음에서 문턱을 고르므로 낙관적)."""
    if not preds:
        return None
    ok = np.array([h for h, _ in preds], dtype=float)
    cf = np.array([c for _, c in preds])
    hi = cf >= 0.9
    order = np.argsort(-cf, kind="stable")
    run = np.cumsum(ok[order]) / np.arange(1, len(ok) + 1)
    good = np.where(run >= 0.95)[0]
    return {"n": len(ok), "acc": float(ok.mean()), "hi_cover": float(hi.mean()),
            "hi_acc": float(ok[hi].mean()) if hi.any() else None,
            "cover95": float((good.max() + 1) / len(ok)) if len(good) else 0.0}


def evaluate(train, test):
    """train으로 배운 변형들과 학습 없는 기준선을 test에서 잰다. 돌려주는 것: {방식: [(맞음, 확신, 묶음)]}."""
    out = {m: [] for m in ("kanana", "gpt", "avg", *VARIANTS)}
    models = {v: fit(train, n) for v, n in VARIANTS.items()}
    for it in test:
        for m in ("kanana", "gpt", "avg"):
            j, c = raw(it, m)
            out[m].append((bool(it["hit"][j]), c, it["set"]))
        for v, n in VARIANTS.items():
            j, c = predict(models[v], it, n)
            out[v].append((bool(it["hit"][j]), c, it["set"]))
    return out


def by_key(items):
    d = {}
    for it in items:
        d.setdefault(it["key"], []).append(it)
    return d


def table(res, sets):
    return {m: metrics([(h, c) for h, c, s in rows if s in sets]) for m, rows in res.items()}


def lono(items):
    """한 공고 빼기: 공고마다 나머지 32건으로 배우고 그 공고를 판정한다."""
    bk = by_key(items)
    allres = None
    for key in bk:
        train = [it for k, v in bk.items() if k != key for it in v]
        r = evaluate(train, bk[key])
        if allres is None:
            allres = r
        else:
            for m in r:
                allres[m] += r[m]
    out = {SET_NAME[s]: table(allres, {s}) for s in SET_WHICH}
    out["AI 참고 답 23건 합계"] = table(allres, {"dev", "confirm", "extra"})
    out["전체 33건"] = table(allres, set(SET_WHICH))
    return out


def ai_to_human(items):
    train = [it for it in items if it["set"] != "gold"]
    test = [it for it in items if it["set"] == "gold"]
    return table(evaluate(train, test), {"gold"})


def summ(xs):
    xs = [x for x in xs if x is not None]
    return {"mean": float(np.mean(xs)), "min": float(np.min(xs)), "max": float(np.max(xs)), "runs": len(xs)} if xs else None


def curve(items, pool_sets, test_sets, sizes, reps, seed):
    """학습 공고 수를 늘려 가며 무작위로 reps번. test_sets가 None이면 뽑히지 않은 나머지 공고에서 잰다."""
    rng = np.random.default_rng(seed)
    bk = by_key(items)
    pool = sorted(k for k, v in bk.items() if v[0]["set"] in pool_sets)
    out = {}
    for n in sizes:
        if n > len(pool):
            continue
        rec = {m: {"acc": [], "cover95": [], "hi_cover": [], "d_acc_vs_kanana": [], "d_acc_vs_gpt": []} for m in ("k", "g", "kg", "prior")}
        base = {"kanana": [], "gpt": []}
        for _ in range(reps if n < len(pool) else 1):
            pick = set(rng.choice(pool, n, replace=False))
            train = [it for k in pick for it in bk[k]]
            if test_sets is None:
                test = [it for k, v in bk.items() if k not in pick for it in v]
            else:
                test = [it for it in items if it["set"] in test_sets and it["key"] not in pick]
            r = evaluate(train, test)
            t = {m: metrics([(h, c) for h, c, _ in r[m]]) for m in r}
            for b in base:
                base[b].append(t[b]["acc"])
            for m in rec:
                rec[m]["acc"].append(t[m]["acc"])
                rec[m]["cover95"].append(t[m]["cover95"])
                rec[m]["hi_cover"].append(t[m]["hi_cover"])
                rec[m]["d_acc_vs_kanana"].append(t[m]["acc"] - t["kanana"]["acc"])
                rec[m]["d_acc_vs_gpt"].append(t[m]["acc"] - t["gpt"]["acc"])
        out[str(n)] = {"base_acc": {b: summ(v) for b, v in base.items()},
                       **{m: {k: summ(v) for k, v in d.items()} for m, d in rec.items()}}
    return out


def main():
    items = load_items()
    OUT.mkdir(exist_ok=True)
    res = {"note": "판정 모델 출력(선택지 확률) 위의 가벼운 학습. 모델 자체 학습이 아님. cover95는 평가 묶음에서 문턱을 고른 낙관 값",
           "n_items": len(items), "n_notices": len(by_key(items)),
           "lono": lono(items), "ai_to_human": ai_to_human(items),
           "curve_mixed": curve(items, set(SET_WHICH), None, [5, 10, 15, 20, 25], 20, 20261214),
           "curve_ai_to_human": curve(items, {"dev", "confirm", "extra"}, {"gold"}, [5, 10, 15, 20, 23], 20, 20261214)}
    (OUT / "fields.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    f = lambda x: "-" if x is None else f"{x:.3f}"  # noqa: E731
    print(f"항목 {res['n_items']}개, 공고 {res['n_notices']}건")
    for name, tb in [*res["lono"].items(), ("AI→사람(23건으로 배워 성일 정답 10건)", res["ai_to_human"])]:
        print(f"── {name}")
        for m, x in tb.items():
            if x:
                print(f"  {m:<11} n={x['n']:<4} 정확도 {f(x['acc'])}  0.9이상 {f(x['hi_cover'])}의 정확도 {f(x['hi_acc'])}  0.95 지키며 맡김 {f(x['cover95'])}")
    for cname in ("curve_mixed", "curve_ai_to_human"):
        print(f"── {cname}")
        for n, d in res[cname].items():
            print(f"  n={n:<3} 기준 kanana {f(d['base_acc']['kanana']['mean'])} gpt {f(d['base_acc']['gpt']['mean'])} | "
                  + " | ".join(f"{m} {f(d[m]['acc']['mean'])}({f(d[m]['acc']['min'])}~{f(d[m]['acc']['max'])}) "
                               f"Δk {f(d[m]['d_acc_vs_kanana']['mean'])} Δg {f(d[m]['d_acc_vs_gpt']['mean'])} c95 {f(d[m]['cover95']['mean'])}"
                               for m in ("prior", "k", "kg")))


if __name__ == "__main__":
    main()
