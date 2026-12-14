"""두 번째 호출. 세 번째는 비교 대상을 decide_twice.json의 second로 바꿔 같은 코드로 돌렸다(decide_thrice.json).
최종 실행 30건이 gpt-decision에 넣은 것과 같은 글로 한 번 더 불러, 두 번의 답이 같은지 잰다(일관성)."""
import glob, json, sys, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT = Path.cwd()  # 저장소 뿌리에서 돌린다. 실험 폴더(research/)는 저장소에 넣지 않았다
sys.path.insert(0, str(ROOT / "src")); sys.path.insert(0, str(ROOT / "research/2026-12-12-selector"))
from bid_judge import judge as J
import api
runs = []
for f in sorted(glob.glob(str(ROOT / "data/runs/20261214-final-*/*/result.json"))):
    d = json.load(open(f))
    if d.get("decided") and d["no"] not in {r[0] for r in runs}:
        folder = Path(f).parent
        units = json.load(open(folder / "units.json")); by = {u["id"]: u for u in units}
        st = J.meta_header(folder) + J.text_of(by, d["selection"]["qual"]["units"], with_path=True, numbered=False)
        runs.append((d["no"], st, d["decided"]))
print(len(runs), "건, 시작 누적", round(api.spent(), 3))
def one(r):
    t = time.time(); a = api.decide(r[1], J.decide_questions(), tag="consistency"); return r[0], a, time.time() - t
with ThreadPoolExecutor(6) as ex:
    out = list(ex.map(one, runs))
first = {r[0]: r[2] for r in runs}
n = same = ident = near = 0; maxd = []
for no, a, sec in out:
    for f, v in a.items():
        b = first[no][f]; n += 1; same += v["choice"] == b["choice"]
        md = max(abs(v["probabilities"][o] - b["probabilities"].get(o, 0)) for o in v["probabilities"])
        ident += md == 0; near += md <= 0.02; maxd.append(md)
res = {"notices": len(out), "fields": n, "choice_same": same, "prob_identical": ident, "prob_within_0.02": near,
       "max_prob_diff": max(maxd), "seconds_median": sorted(s for _, _, s in out)[len(out) // 2], "spent_total": api.spent(),
       "note": "같은 입력(최종 실행 data/runs/20261214-final-*의 ① 선별 글)으로 gpt-decision을 두 번째로 부름. 첫 번째는 최종 실행의 decided"}
json.dump({"summary": res, "second": {no: a for no, a, _ in out}}, open(ROOT / "research/2026-12-12-selector/out4/decide_twice.json", "w"), ensure_ascii=False, indent=1)
print(json.dumps(res, ensure_ascii=False))
