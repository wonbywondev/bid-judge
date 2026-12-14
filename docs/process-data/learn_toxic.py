"""독소 줄 판정에 가벼운 학습을 더하면 나아질 여지가 있는가(2026-12-14 16시, 제출 전 빠른 확인).
바깥 정답: 사전규격 수정 사례(발주기관이 제조사·모델 의견을 받아들여 고친 문장). 채점은 exp3_score.x1dec와 같은 방법이다.
특징: (a) 줄 임베딩(vector.py: 단위 글 앞 6,000자를 OpenAI text-embedding-3-large로, 3072차원), (b) kanana 줄 확률, (c) gpt-decision 줄 확률.
학습: 로지스틱 회귀(class_weight balanced)로 '발주기관이 고친 줄인가'. 수정 사례 단위 묶음 교차검증(한 사례의 고치기 전·뒤 문서는 같은 묶음).
고친 뒤 문서의 줄은 모두 0으로 둔다(고친 문장이 들어 있는 쪽). API 호출은 하지 않는다.
  uv run --no-project --with httpx --with python-dotenv --with numpy --with scikit-learn python -I learn_toxic.py"""
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import exp3 as E  # noqa: E402
import exp3_score as S  # noqa: E402
import seldata as D  # noqa: E402

MODE = "E1"
OUT = HERE / "out4"
REPS = 20
SEED = 20261214


def spec_of(key):
    return key.split("-")[1]


def build():
    P = {m: S.dec_probs(m) for m in ("gpt", "kanana")}
    rows = []  # (key, uid, spec, side, label)
    embs = []
    for side in ("before", "after"):
        for key in E.pair_keys(side):
            spec = spec_of(key)
            us = D.units(key, MODE)
            z = np.load(HERE / "emb" / f"{key}.{MODE}.npz", allow_pickle=True)
            assert list(z["ids"]) == [u["id"] for u in us], key
            m = z["m"]  # NpzFile은 꺼낼 때마다 배열을 다시 읽으므로 한 번만 꺼낸다
            pos = {u["id"]: n for n, u in enumerate(us)}
            hit = set()
            if side == "before":
                for q in S.BY_SPEC[spec]["before_quotes"]:
                    hit |= set(D.hits(q["quote"], us))
            for uid in E.zone_ids(key):
                rows.append((key, uid, spec, side, int(uid in hit)))
                embs.append(m[pos[uid]])
    X = np.array(embs, dtype=np.float32)
    X /= np.linalg.norm(X, axis=1, keepdims=True) + 1e-9
    kp = np.array([P["kanana"].get((k, u), 0.0) for k, u, *_ in rows], dtype=np.float32)
    gp = np.array([P["gpt"].get((k, u), 0.0) for k, u, *_ in rows], dtype=np.float32)
    return rows, X, kp, gp, P


def metrics(probs, thr=0.5):
    """exp3_score.x1dec와 같은 셈. probs: key → {uid: 점수}."""
    win, n = 0.0, 0
    for p in E.ACC:
        if not p["after_quotes"]:
            continue
        kb, ka = f"pair-{p['spec_no']}-before", f"pair-{p['spec_no']}-after"
        if kb not in probs and ka not in probs:
            continue
        ub, ua = D.units(kb, MODE), D.units(ka, MODE)
        hb = {u for q in p["before_quotes"] for u in D.hits(q["quote"], ub)}
        ha = {u for q in p["after_quotes"] for u in D.hits(q["quote"], ua)}
        if not hb or not ha:
            continue
        pb = max(probs[kb].get(u, 0.0) for u in hb)
        pa = max(probs[ka].get(u, 0.0) for u in ha)
        win += 1.0 if pb > pa else 0.5 if pb == pa else 0.0
        n += 1
    r5, r10, over, nq, flagged, nz = 0, 0, 0, 0, 0, 0
    for key in E.pair_keys("before"):
        spec = spec_of(key)
        us = D.units(key, MODE)
        for q in S.BY_SPEC[spec]["before_quotes"]:
            h = D.hits(q["quote"], us)
            if not h:
                continue
            rk, best = S.rank_of(probs[key], us, h)
            r5 += rk <= 5
            r10 += rk <= 10
            over += best >= thr
            nq += 1
        zz = E.zone_ids(key)
        flagged += sum(probs[key].get(u, 0.0) >= thr for u in zz)
        nz += len(zz)
    return {"before_gt_after": win / n if n else None, "n_pairs": n, "top5": r5 / nq, "top10": r10 / nq,
            "recall_at_thr": over / nq, "flag_rate": flagged / max(1, nz), "n_quotes": nq, "thr": thr}


def at_rate(probs, rows, rate):
    """고치기 전 문서 구역 줄 가운데 rate만큼 표시하는 문턱에서 다시 센다(gpt-decision 0.5 문턱의 표시 비율에 맞춤)."""
    s = np.array([probs[k].get(u, 0.0) for k, u, _, side, _ in rows if side == "before"])
    thr = float(np.quantile(s, 1 - rate))
    return metrics(probs, thr)


def to_probs(rows, score):
    probs = defaultdict(dict)
    for (k, u, *_), p in zip(rows, score):
        probs[k][u] = float(p)
    return probs


def feats(name, X, kp, gp):
    if name == "a":
        return X
    if name == "bc":
        return np.c_[kp, gp]
    if name == "abc":
        return np.c_[X, kp, gp]
    raise KeyError(name)


def oof(F, y, groups, folds, C, train_specs=None):
    """묶음 교차검증 밖 점수. train_specs: 묶음마다 학습에 쓸 사례를 줄일 때(학습 곡선)."""
    from sklearn.linear_model import LogisticRegression
    score = np.zeros(len(y))
    for k, test in enumerate(folds):
        te = np.isin(groups, list(test))
        tr = ~te if train_specs is None else np.isin(groups, list(train_specs[k]))
        if y[tr].sum() < 2:
            score[te] = 0.0
            continue
        clf = LogisticRegression(C=C, class_weight="balanced", max_iter=3000).fit(F[tr], y[tr])
        score[te] = clf.predict_proba(F[te])[:, 1]
    return score


def split(specs, k, rng):
    s = list(specs)
    rng.shuffle(s)
    return [set(s[i::k]) for i in range(k)]


def main():
    t0 = time.time()
    OUT.mkdir(exist_ok=True)
    rows, X, kp, gp, P = build()
    y = np.array([r[4] for r in rows])
    groups = np.array([r[2] for r in rows])
    specs = sorted(set(groups))
    print(f"줄 {len(rows)}개, 고친 줄 {y.sum()}개, 사례 {len(specs)}개 ({time.time() - t0:.0f}초)")
    res = {"setup": {"rows": len(rows), "positives": int(y.sum()), "specs": len(specs),
                     "embedding": "vector.py unit_emb: 단위 글 앞 6,000자, OpenAI text-embedding-3-large 3072차원",
                     "labels": "고치기 전 문서에서 before_quotes가 걸치는 구역 줄=1, 나머지 구역 줄과 고친 뒤 문서 구역 줄=0",
                     "cv": "수정 사례 단위 8묶음 교차검증(한 사례의 고치기 전·뒤 문서는 같은 묶음)"}}
    base = {}
    for m in ("gpt", "kanana"):
        probs = defaultdict(dict)
        for (k, u), p in P[m].items():
            probs[k][u] = p
        base[m] = {"thr0.5": metrics(probs, 0.5)}
    rate = base["gpt"]["thr0.5"]["flag_rate"]
    for m in ("gpt", "kanana"):
        probs = defaultdict(dict)
        for (k, u), p in P[m].items():
            probs[k][u] = p
        base[m]["same_rate"] = at_rate(probs, rows, rate)
    res["baseline"] = base
    res["match_rate"] = rate
    print("기준선", json.dumps(base, ensure_ascii=False))

    rng = np.random.default_rng(SEED)
    folds = split(specs, 8, rng)
    learned = {}
    for name in ("bc", "a", "abc"):
        F = feats(name, X, kp, gp)
        for C in (1.0, 10.0):
            t = time.time()
            sc = oof(F, y, groups, folds, C)
            pr = to_probs(rows, sc)
            learned[f"{name}|C={C}"] = {"same_rate": at_rate(pr, rows, rate), "seconds": round(time.time() - t, 1)}
            print(name, C, json.dumps(learned[f"{name}|C={C}"], ensure_ascii=False))
            res["learned"] = learned
            (OUT / "toxic.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))

    # 학습 곡선: 5묶음으로 나눠, 묶음마다 학습 사례를 n개만 뽑아 배운다
    best = max(learned, key=lambda k: (learned[k]["same_rate"]["recall_at_thr"], learned[k]["same_rate"]["top5"]))
    name, C = best.split("|")[0], float(best.split("=")[1])
    F = feats(name, X, kp, gp)
    curve = {}
    for n in (5, 10, 15, 20, 25, "all"):
        vals = defaultdict(list)
        for rep in range(REPS):
            if time.time() - t0 > 1500:
                break
            fr = np.random.default_rng(SEED + rep)
            fs = split(specs, 5, fr)
            trs = []
            for test in fs:
                pool = [s for s in specs if s not in test]
                trs.append(set(pool) if n == "all" else set(fr.choice(pool, min(n, len(pool)), replace=False)))
            sc = oof(F, y, groups, fs, C, trs)
            m = at_rate(to_probs(rows, sc), rows, rate)
            for k in ("recall_at_thr", "top5", "top10", "before_gt_after"):
                vals[k].append(m[k])
        curve[str(n)] = {k: {"mean": float(np.mean(v)), "min": float(np.min(v)), "max": float(np.max(v)), "runs": len(v)}
                         for k, v in vals.items() if v}
        print("곡선", n, json.dumps(curve[str(n)], ensure_ascii=False))
        res["curve"] = {"variant": best, "folds": 5, "train_specs_all": "약 25~26", "points": curve}
        (OUT / "toxic.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(f"끝 {time.time() - t0:.0f}초")


if __name__ == "__main__":
    main()
