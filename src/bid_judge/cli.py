"""bid-judge collect <공고번호>...            나라장터 API 값과 첨부를 data/raw/<공고번호>-<차수>/에 받는다
bid-judge export <결과 폴더>                인용 검사·재검토 신호를 지금 코드로 다시 내고 회사 칸 이름(company.json)으로 쓴다
bid-judge eval <결과 폴더>... [--sets data/sets.json] [--answers 이름=폴더] [--out data/eval/<이름>.json]
                                          결과를 정답과 대 보고 정확도·gate별 틀린 판정·건당 시간과 비용을 낸다
bid-judge run <공고번호>... [--backend claude|openai|local] [--toxic-backend 같은 선택지] [--decide] [--model M] [--base-url URL]
                                          [--max-usd 1.0] [--out data/runs/<시각>]
                                          받아 둔 첨부로 판정해 결과를 쓴다
bid-judge serve [--host 127.0.0.1] [--port 8765]
                                          docs/를 보여 주고, 시연 페이지(/demo.html)의 '실행하기'로 공고 한 건을 판정한다"""
import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

from . import RUNS, company, confidence, docs as D, judge as J, llm, report, select as S, units as U


class Clock:
    """단계마다 걸린 초를 모은다."""

    def __init__(self, on_start=None):
        self.seconds = {}
        self.on_start = on_start

    def __call__(self, stage, fn, *a, **kw):
        if self.on_start:
            self.on_start(stage)
        t = time.perf_counter()
        try:
            return fn(*a, **kw)
        finally:
            self.seconds[stage] = round(self.seconds.get(stage, 0.0) + time.perf_counter() - t, 3)


def run_notice(no, backend, out_dir, toxic_backend=None, use_decide=False, on_stage=None):
    clock = Clock(on_stage)
    folder = D.notice_folder(no)
    docs = clock("docs", D.notice_docs, no, folder)
    units, unit_errors = clock("units", U.notice_units, docs, "E1")
    read = clock("read", U.read_text, folder.name, docs)
    qual_ids = clock("select", S.select_qual, units, docs)
    tox_ids = clock("select", S.select_toxic, units, docs)
    report.dump(out_dir / "units.json", units)
    (out_dir / "read.md").write_text(read)

    usage = []
    answer, sec, u = clock("judge_qual", J.judge_qual, units, qual_ids, folder, backend)
    usage.append({**u, "seconds": round(sec, 3), "stage": "judge_qual"})
    toxic, sec, u = clock("judge_toxic", J.judge_toxic, units, tox_ids, toxic_backend or backend)
    if u:
        usage.append({**u, "seconds": round(sec, 3), "stage": "judge_toxic"})

    toxic = J.rule_toxic(answer, toxic)
    decided = None
    if use_decide:
        decided, sec, u = clock("decide", J.decide_check, units, qual_ids, folder)
        usage.append({**u, "seconds": round(sec, 3), "stage": "decide"})

    if on_stage:
        on_stage("confidence")
    t = time.perf_counter()
    code = J.code_check(answer)
    quotes = J.check_quotes(answer, toxic, read, units)
    sigs = confidence.signals(answer, code, quotes, decided)
    clock.seconds["confidence"] = round(time.perf_counter() - t, 3)

    meta = json.loads((folder / "meta.json").read_text()) if (folder / "meta.json").exists() else {}
    row = (meta.get("notice_api") or {}).get("row") or {}
    chars = {x["id"]: len(x["text"]) for x in units}
    return {
        "no": no, "folder": str(folder),
        "notice": {"title": row.get("bidNtceNm"), "org": row.get("ntceInsttNm"), "presumed_price": row.get("presmptPrce"),
                   "method": row.get("cntrctCnclsMthdNm"), "posted": row.get("bidNtceDt"), "qual_deadline": row.get("bidQlfctRgstDt")},
        "docs": [{k: d.get(k) for k in ("name", "fmt", "kind", "use", "why", "dup_of")} for d in docs],
        "unit_errors": unit_errors,
        "selection": {
            "qual": {"how": S.QUAL_SEL + " + 공고문 첫 덩어리", "units": qual_ids, "chars": sum(chars[i] for i in qual_ids)},
            "toxic": {"how": "Z2", "units": tox_ids, "chars": sum(chars[i] for i in tox_ids)},
            "chars_all": sum(chars.values()), "n_units": len(units)},
        "qualifications": answer["qualifications"],
        "deadlines": answer["deadlines"],
        "verdict": {"final": answer["verdict"]["label"], "llm": answer["verdict"], "code": code},
        "field_confidence": confidence.field_confidence(answer["qualifications"], decided),
        "decided": decided,
        "toxic": toxic["toxic"],
        "quote_check": quotes,
        "review": {"needed": bool(sigs), "signals": sigs},
        "usage": usage,
        "seconds": clock.seconds,
    }


def cmd_run(a):
    backend = llm.Backend.make(a.backend, a.model, a.base_url, a.max_usd if a.backend == "openai" else None)
    toxic_backend = (llm.Backend.make(a.toxic_backend, None, a.base_url, a.max_usd if a.toxic_backend == "openai" else None)
                     if a.toxic_backend and a.toxic_backend != a.backend else None)
    started = dt.datetime.now()
    run_dir = Path(a.out) if a.out else RUNS / started.strftime("%Y%m%d-%H%M%S")
    record = {"started": started.isoformat(timespec="seconds"), "argv": sys.argv[1:],
              "backend": {"kind": backend.kind, "model": backend.model, "base_url": backend.base_url, "max_usd": backend.max_usd},
              "toxic_backend": ({"kind": toxic_backend.kind, "model": toxic_backend.model} if toxic_backend else None),
              "decide": a.decide,
              "notices": {}}
    results = []
    # serve가 이 줄로 시연 화면의 단계 막대를 움직인다
    on_stage = (lambda st: print(f"@stage {st}", flush=True)) if a.progress else None
    for no in a.notices:
        try:
            r = run_notice(no, backend, run_dir / no, toxic_backend, a.decide, on_stage)
        except llm.BudgetExceeded as e:
            results.append({"no": no, "error": f"멈춤: {e}"})
            print(f"{no}: 멈춤 {e}", flush=True)
            break
        except Exception as e:  # noqa: BLE001  한 공고의 실패가 다른 공고를 막지 않게 남긴다
            r = {"no": no, "error": f"{type(e).__name__}: {e}"}
        if not r.get("error"):
            report.dump(run_dir / no / "result.json", r)
            report.dump(run_dir / no / "company.json", company.to_company(r, (run_dir / no / "read.md").read_text()))
            print(f"{no}: LLM {r['verdict']['llm']['label']} / 코드 {r['verdict']['code']['label']}, "
                  f"재검토 {'예' if r['review']['needed'] else '아니오'}, 독소 후보 {len(r['toxic'])}, "
                  f"{sum(r['seconds'].values()):.0f}초", flush=True)
        else:
            print(f"{no}: 오류 {r['error']}", flush=True)
        record["notices"][no] = {"seconds": r.get("seconds"), "error": r.get("error")}
        results.append(r)
    record["finished"] = dt.datetime.now().isoformat(timespec="seconds")
    paid = [b for b in (backend, toxic_backend) if b and b.kind == "openai"]
    record["spent_usd_est"] = sum(b.spent_usd for b in paid) if paid else None  # gpt-decision 몫은 run.json usage_by_model에 따로 있다
    report.write_run(run_dir, record, results)
    print(f"결과: {run_dir}")
    return 1 if any(r.get("error") for r in results) else 0


def cmd_export(a):
    """이미 낸 결과의 인용 검사와 재검토 신호를 지금 코드로 다시 내고(모델은 다시 부르지 않는다), company.json을 쓴다."""
    run_dir = Path(a.run_dir)
    results = []
    for f in sorted(run_dir.glob("*/result.json")):
        r = json.loads(f.read_text())
        read = f.with_name("read.md").read_text()
        units = json.loads(f.with_name("units.json").read_text())
        answer = {"qualifications": r["qualifications"], "deadlines": r["deadlines"], "verdict": r["verdict"]["llm"]}
        r["toxic"] = J.rule_toxic(answer, {"toxic": [t for t in r["toxic"] if t.get("source") != "rule"]})["toxic"]
        r["quote_check"] = J.check_quotes(answer, {"toxic": r["toxic"]}, read, units)
        sigs = confidence.signals(answer, r["verdict"]["code"], r["quote_check"], r.get("decided"))
        r["review"] = {"needed": bool(sigs), "signals": sigs}
        r["verdict"].setdefault("final", answer["verdict"]["label"])
        r["field_confidence"] = confidence.field_confidence(r["qualifications"], r.get("decided"))
        r["rechecked_at"] = dt.datetime.now().isoformat(timespec="seconds")
        report.dump(f, r)
        report.dump(f.with_name("company.json"), company.to_company(r, read))
        results.append(r)
    if (run_dir / "run.json").exists():
        report.write_run(run_dir, json.loads((run_dir / "run.json").read_text()), results)
    print(f"다시 검사한 결과 {len(results)}개, 재검토 {sum(r['review']['needed'] for r in results)}개")
    return 0


def cmd_eval(a):
    from . import evaluate as EV
    sets = json.loads(Path(a.sets).read_text())
    answers = dict(sets.get("answers", {}))
    for kv in a.answers or []:
        name, _, folder = kv.partition("=")
        answers[name] = folder
    missing = [f"{k}={v}" for k, v in answers.items() if not Path(v).is_dir()]
    if missing:
        print(f"정답 폴더가 없어 그 묶음은 건너뜀: {', '.join(missing)}")
    res = EV.evaluate(EV.load_runs(a.run_dirs), sets, {k: v for k, v in answers.items() if Path(v).is_dir()})
    print(EV.text(res))
    out = Path(a.out or f"data/eval/{Path(a.run_dirs[-1]).name}.json")
    report.dump(out, {"run_dirs": a.run_dirs, "answers": answers, **res})
    print(f"결과: {out}")
    return 0


def cmd_collect(a):
    from .collect import collect
    for i, bid in enumerate(a.notices):
        if i:
            time.sleep(a.sleep)
        meta = collect(bid, sleep=a.sleep)
        total = sum(f["size"] for f in meta["files"])
        print(f"{meta['bid_no']}-{meta['bid_ord']}: 파일 {len(meta['files'])}개 {total / 2**20:.1f}MB, "
              f"실패 {len(meta['failed_seq'])}, 빈 순번 {meta['missing_seq_422']}, 멈춘 이유 {meta['stop_reason']}")
    return 0


def cmd_serve(a):
    from .serve import serve
    return serve(a.host, a.port, a.backend, a.password_env, a.daily_limit)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="bid-judge", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="API 값과 첨부 받기")
    c.add_argument("notices", nargs="+", help="공고번호 또는 공고번호-차수")
    c.add_argument("--sleep", type=float, default=1.0)
    r = sub.add_parser("run", help="판정")
    r.add_argument("notices", nargs="+")
    r.add_argument("--backend", choices=["claude", "openai", "local"], default="claude")
    r.add_argument("--toxic-backend", choices=["claude", "openai", "local"],
                   help="② 독소 후보만 다른 백엔드로(실험에서 gpt-6.1-sol이 고치기 전 문장을 0.88, Claude가 0.78 짚었다)")
    r.add_argument("--decide", action="store_true", help="gpt-decision으로 칸 확률을 받아 ④ 신호에 쓴다(OpenAI 키 필요, 공고당 약 0.004달러)")
    r.add_argument("--model", help="백엔드 기본 모델 대신 쓸 모델 이름(local은 꼭 준다)")
    r.add_argument("--base-url", help="local 서버 주소(기본 http://localhost:8000/v1)")
    r.add_argument("--max-usd", type=float, default=1.0, help="openai 백엔드의 이번 실행 추정 달러 상한")
    r.add_argument("--out", help="결과 폴더(기본 data/runs/<시각>)")
    r.add_argument("--progress", action="store_true", help="단계가 시작할 때마다 '@stage <단계>' 줄을 찍는다(serve가 쓴다)")
    e = sub.add_parser("export", help="인용 검사·재검토 신호 다시 내기와 회사 칸 이름(company.json) 쓰기")
    e.add_argument("run_dir")
    v = sub.add_parser("eval", help="결과를 정답과 대 보기(정확도, gate별 틀린 판정, 건당 시간·비용)")
    v.add_argument("run_dirs", nargs="+", help="결과 폴더. 뒤 폴더가 앞 폴더의 같은 공고를 덮는다")
    v.add_argument("--sets", default="data/sets.json", help="채점 묶음과 정답 폴더")
    v.add_argument("--answers", action="append", help="정답 폴더 바꾸기: 이름=폴더(예: reference-ai=<폴더>)")
    v.add_argument("--out", help="JSON 결과 파일(기본 data/eval/<마지막 결과 폴더 이름>.json)")
    s = sub.add_parser("serve", help="docs/를 보여 주고 시연 페이지의 '실행하기'에 공고 한 건 판정을 연다")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--backend", choices=["claude", "openai"], default="claude", help="①③ 모델. 공개 서버는 openai")
    s.add_argument("--password-env", help="실행 암호를 담은 환경 변수 이름(.env도 봄). 주면 암호 없는 실행을 거절한다")
    s.add_argument("--daily-limit", type=int, help="하루(한국 시각)에 받을 실행 수")
    a = ap.parse_args(argv)
    return {"run": cmd_run, "collect": cmd_collect, "export": cmd_export, "eval": cmd_eval, "serve": cmd_serve}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
