"""선별(① 참가자격 근거가 든 덩어리 고르기)에서 가벼운 학습으로 나아질 여지가 있는지 본다(2026-12-14 성일 "지금 빠르게 학습해볼 수는 없나").
덩어리(A3)마다 점수를 내는 방식들을 같은 잣대로 견준다: 확인·정답 공고에서 핵심 근거 덩어리의 95%를 담으려면 원문 글자의 몇 %를 남겨야 하나.
  code   코드 선별 B1L|B6N을 A3 덩어리에 적용(고정, 점수 없음)
  B3     gpt-decision 1-P(없음), B8 kanana 1-P(없음)            학습 없음
  B9     kanana 임베딩 + 로지스틱 회귀(개발 공고로 학습)
  stack  [B3, B8, code 두 표시] + 로지스틱 회귀(개발 공고로 학습)
모델 호출 없음. 정답은 REF_VER(기본 v2).
  REF_VER=v2 uv run --no-project --with numpy --with scikit-learn python -I learn_select.py"""
import json
import os
import sys
from pathlib import Path

import numpy as np

os.environ.setdefault("REF_VER", "v2")
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import auc as A  # noqa: E402
import learn as L  # noqa: E402
import seldata as D  # noqa: E402
import select1 as S  # noqa: E402

OUT = HERE / "out4"


def code_flags(y):
    lx = S.lexicon()
    flags = {}
    for no in sorted({i.split("|")[0] for i in y}):
        us = D.units(no, "E1")
        by_id = {u["id"]: u for u in us}
        chs = D.chunks(us, "A3")
        b1l = set(S.code_select("B1L", chs, by_id, lx))
        b6n = set(S.code_select("B6N", chs, by_id, lx))
        for c in chs:
            flags[f"{no}|{c['id']}"] = (int(c["id"] in b1l), int(c["id"] in b6n), c["chars"])
    return flags


def kept_at_recall(score, yy, chars, target=0.95):
    """점수 높은 덩어리부터 남길 때, 양성 덩어리의 target을 담는 데 남기는 글자 비율(문턱을 정답에 맞춘 값 = 가르는 힘의 상한)."""
    order = np.argsort(-np.asarray(score), kind="stable")
    yy, chars = np.asarray(yy)[order], np.asarray(chars, float)[order]
    need = int(np.ceil(target * yy.sum()))
    k = int(np.searchsorted(np.cumsum(yy), need)) + 1
    return float(chars[:k].sum() / chars.sum())


def main():
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score

    y = L.labels("E1", "A3")
    fl = code_flags(y)
    b3 = A.probs(HERE / "out1" / "B3_E1_A3.json")
    b8 = A.probs(HERE / "out1" / "k_sel_E1_A3.json")
    z = np.load(HERE / "emb" / "k_sel_E1_A3.npz", allow_pickle=True)
    eids = list(z["ids"])
    E = z["m"].astype(np.float32)
    E = E / np.linalg.norm(E, axis=1, keepdims=True)
    erow = {i: k for k, i in enumerate(eids)}
    keys = [i for i in y if i in fl and i in erow]

    def feats(ks):
        return np.array([[b3.get(i, 0.5), b8.get(i, 0.5), fl[i][0], fl[i][1]] for i in ks])

    dev = [i for i in keys if y[i][0] == "dev"]
    ydev = [y[i][1] for i in dev]
    stack = LogisticRegression(class_weight="balanced", max_iter=2000).fit(feats(dev), ydev)
    b9 = LogisticRegression(C=0.1, class_weight="balanced", max_iter=2000).fit(E[[erow[i] for i in dev]], ydev)

    res = {"ref": os.environ["REF_VER"], "target_recall": 0.95}
    for s in ["confirm", "gold"]:
        ks = [i for i in keys if y[i][0] == s]
        yy = [y[i][1] for i in ks]
        ch = [fl[i][2] for i in ks]
        sc = {"B3 gpt-decision": [b3.get(i, 0.5) for i in ks], "B8 kanana": [b8.get(i, 0.5) for i in ks],
              "B9 kanana 임베딩+학습": list(b9.predict_proba(E[[erow[i] for i in ks]])[:, 1]),
              "stack B3+B8+코드 표시+학습": list(stack.predict_proba(feats(ks))[:, 1])}
        row = {"n": len(ks), "pos": int(sum(yy))}
        pick = np.array([fl[i][0] or fl[i][1] for i in ks])
        yarr, charr = np.array(yy), np.array(ch, float)
        row["code B1L|B6N"] = {"recall": float(yarr[pick == 1].sum() / yarr.sum()), "kept": float(charr[pick == 1].sum() / charr.sum())}
        for n, v in sc.items():
            row[n] = {"auc": float(roc_auc_score(yy, v)), "kept_at_0.95": kept_at_recall(v, yy, ch)}
        res[s] = row
    # 학습 곡선: stack을 개발 공고 n건으로만 배웠을 때 확인+정답 공고의 kept_at_0.95
    devnos = sorted({i.split("|")[0] for i in dev})
    test = [i for i in keys if y[i][0] in ("confirm", "gold")]
    yt, ct = [y[i][1] for i in test], [fl[i][2] for i in test]
    rng = np.random.default_rng(20261214)
    curve = {}
    for n in [2, 4, 6, 8, len(devnos)]:
        vals = []
        for _ in range(20 if n < len(devnos) else 1):
            pick = set(rng.choice(devnos, n, replace=False))
            tr = [i for i in dev if i.split("|")[0] in pick]
            ytr = [y[i][1] for i in tr]
            if sum(ytr) < 2:
                continue
            m = LogisticRegression(class_weight="balanced", max_iter=2000).fit(feats(tr), ytr)
            vals.append(kept_at_recall(m.predict_proba(feats(test))[:, 1], yt, ct))
        curve[n] = {"mean": float(np.mean(vals)), "min": float(np.min(vals)), "max": float(np.max(vals)), "runs": len(vals)}
    res["stack_curve_kept_at_0.95"] = curve
    res["stack_coef"] = dict(zip(["B3", "B8", "B1L", "B6N"], map(float, stack.coef_[0])))
    OUT.mkdir(exist_ok=True)
    (OUT / "select.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
