"""첫 화면 그림에 쓸 공고별 값(gate, 정답과 같은지, 처리 시간)을 docs/figure_data.json으로 낸다.
먼저 `.venv/bin/bid-judge eval data/results/20261214`로 data/eval/20261214.json을 만든 뒤 돌린다.
정답은 data/sets.json의 primary 순서(성일 검토 반영판 → AI 참고 답)로 고른다. eval의 gate 표와 같은 기준이다."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN = ROOT / "data/results/20261214"

sets = json.loads((ROOT / "data/sets.json").read_text())
ev = json.loads((ROOT / "data/eval/20261214.json").read_text())
labels = {}
for g, v in ev["groups"].items():
    for r in v["rows"]:
        labels.setdefault(r["notice"], {})[g] = (r["gold_label"], r["label"])

rows = []
for d in sorted(p for p in RUN.iterdir() if p.is_dir()):
    res = json.loads((d / "result.json").read_text())
    comp = json.loads((d / "company.json").read_text())
    gold, label = next(labels[d.name][g] for g in sets["primary"] if g in labels[d.name])
    rows.append({"no": d.name, "gate": comp["review"]["gate"], "label": label, "gold": gold,
                 "ok": gold == label, "excluded": comp["documentSignals"]["bidBlockingClauses"]["excluded"],
                 "seconds": round(sum(res["seconds"].values()), 1),
                 "signals": [s["signal"] for s in res["review"]["signals"]]})
(ROOT / "docs/figure_data.json").write_text(json.dumps({"notices": rows}, ensure_ascii=False, indent=1))
print(len(rows), "건,", sum(not r["ok"] for r in rows), "건 정답과 다름")
