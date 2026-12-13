"""도구 실행 결과(data/runs, git 밖)에서 공개 저장소에 넣을 사본(data/results/<이름>/)을 만든다.
공고 문서 전문은 내보내지 않는다(2026-12-14 성일 결정 bj-261214-79: "실행 결과는 넣되 문서 상세 내용은 웬만하면 빼는 거로").
  - result.json, company.json: 전화번호와 메일 주소를 가린다. 인용은 원문 일부라 남긴다(근거를 확인하는 데 필요하다).
  - units.json: 정답 인용이나 도구 인용이 걸친 단위만 남긴다. eval은 인용을 단위에 잇는 데만 단위를 쓰므로 숫자가 같다.
  - read.md(읽기 글 전문)는 넣지 않는다. 그래서 공개 사본으로는 export(인용 다시 검사)를 돌릴 수 없다.
  python3 scripts/publish_runs.py --name 20261214 data/runs/20261214-final-a ... data/runs/20261214-final-d"""
import argparse
import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
from bid_judge.evaluate import gold_toxic, hits, load_runs  # noqa: E402

CONTACT = [
    (re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+\.)+[A-Za-z]{2,}"), "***@***"),
    (re.compile(r"(?<!\d)0\d{1,2}[-) .]\d{3,4}[- .]\d{4}(?!\d)"), "***-****-****"),
    (re.compile(r"(?<!\d)1\d{3}-\d{4}(?!\d)"), "****-****"),
]
UNIT_KEYS = ["id", "file", "kind", "path", "text", "raw"]


def mask(obj):
    if isinstance(obj, str):
        for pat, rep in CONTACT:
            obj = pat.sub(rep, obj)
        return obj
    if isinstance(obj, list):
        return [mask(x) for x in obj]
    if isinstance(obj, dict):
        return {k: mask(v) for k, v in obj.items()}
    return obj


def answer_quotes(no, answer_dirs):
    out = []
    for d in answer_dirs:
        p = d / f"{no}.json"
        if p.exists():
            out += gold_toxic(json.loads(p.read_text()))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("runs", nargs="+")
    ap.add_argument("--name", required=True)
    ap.add_argument("--sets", default=str(ROOT / "data/sets.json"))
    a = ap.parse_args(argv)
    sets = json.loads(Path(a.sets).read_text())
    answer_dirs = [ROOT / p for p in sets["answers"].values()]
    out = ROOT / "data/results" / a.name
    if out.exists():
        shutil.rmtree(out)
    runs = load_runs(a.runs)
    kept_total = all_total = 0
    for no, x in sorted(runs.items()):
        r = x["result"]
        units = x["units"]
        keep = set()
        for q in [t["quote"] for t in r["toxic"]] + answer_quotes(no, answer_dirs):
            keep.update(hits(q, units))
        small = [{k: u[k] for k in UNIT_KEYS if k in u} for u in units if u["id"] in keep]
        kept_total += len(small)
        all_total += len(units)
        d = out / no
        d.mkdir(parents=True)
        (d / "result.json").write_text(json.dumps(mask(r), ensure_ascii=False, indent=1))
        (d / "company.json").write_text(json.dumps(mask(x["company"]), ensure_ascii=False, indent=1))
        (d / "units.json").write_text(json.dumps(mask(small), ensure_ascii=False, indent=1))
    records = [json.loads((Path(r) / "run.json").read_text()) for r in a.runs if (Path(r) / "run.json").exists()]
    (out / "runs.json").write_text(json.dumps(mask(records), ensure_ascii=False, indent=1))
    print(f"{out.relative_to(ROOT)}: 공고 {len(runs)}건, 단위 {kept_total}/{all_total}개만 남김")


if __name__ == "__main__":
    main()
