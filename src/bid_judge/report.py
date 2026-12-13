"""결과 쓰기. data/runs/<시각>/ 아래
  <공고번호>/result.json  칸 값·근거·판정(LLM, 코드)·조건·독소 후보·재검토 신호·인용 검사 결과·선별·걸린 초·토큰
  <공고번호>/read.md      인용 검사에 쓴 읽기 글(원문 순서 그대로)
  <공고번호>/units.json   판정 단위(E1)
  run.json                실행 기록: 단계별 걸린 초, 모델별 입력·출력 토큰과 달러
  summary.md              실행 전체 요약
달러는 두 가지로 나눠 적는다(g3): usd_paid는 실제로 낸 돈(구독·로컬은 0, OpenAI는 응답에 청구액이 없어 비움),
usd_est는 공개 가격으로 셈한 추정이다."""
import json


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1))


def usage_by_model(results):
    out = {}
    for r in results:
        for u in r.get("usage", []):
            m = out.setdefault(u["model"], {"calls": 0, "input_tokens": 0, "output_tokens": 0, "seconds": 0.0,
                                            "usd_est": 0.0, "usd_paid": 0.0, "usd_note": u.get("usd_note")})
            m["calls"] += 1
            m["input_tokens"] += u.get("input_tokens", 0)
            m["output_tokens"] += u.get("output_tokens", 0)
            m["seconds"] += u.get("seconds", 0.0)
            m["usd_est"] = None if m["usd_est"] is None or u.get("usd_est") is None else m["usd_est"] + u["usd_est"]
            m["usd_paid"] = None if m["usd_paid"] is None or u.get("usd_paid") is None else m["usd_paid"] + u["usd_paid"]
    return out


def write_run(run_dir, record, results):
    record["usage_by_model"] = usage_by_model(results)
    dump(run_dir / "run.json", record)
    (run_dir / "summary.md").write_text(summary_md(record, results))


def _n(x, fmt="{:,}"):
    return "-" if x is None else fmt.format(x)


def summary_md(record, results):
    b = record["backend"]
    lines = [f"# 판정 실행 {record['started']}", "",
             f"- 백엔드: {b['kind']} / 모델 {b['model']}" + (f" / {b['base_url']}" if b.get("base_url") else ""),
             f"- 공고 {len(results)}건, 오류 {sum(1 for r in results if r.get('error'))}건, 재검토로 보낸 공고 "
             f"{sum(1 for r in results if (r.get('review') or {}).get('needed'))}건", "",
             "## 공고별", "",
             "| 공고번호 | 공고명 | LLM 판정 | 코드 판정 | 재검토 신호 | 독소 후보 | 인용 그대로 | 걸린 초 | 입력 토큰 | 출력 토큰 |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for r in results:
        if r.get("error"):
            lines.append(f"| {r['no']} | 오류 | {r['error'][:80]} | | | | | | | |")
            continue
        qc = r["quote_check"]
        sig = ", ".join(s["signal"] for s in r["review"]["signals"]) or "없음"
        lines.append(f"| {r['no']} | {r['notice'].get('title') or ''} | {r['verdict']['llm']['label']} | {r['verdict']['code']['label']} | "
                     f"{sig} | {len(r['toxic'])} | {sum(q['found'] for q in qc)}/{len(qc)} | {sum(r['seconds'].values()):.0f} | "
                     f"{sum(u.get('input_tokens', 0) for u in r['usage']):,} | {sum(u.get('output_tokens', 0) for u in r['usage']):,} |")
    lines += ["", "## 단계별 걸린 초 (공고 합)", "", "| 단계 | 초 |", "|---|---|"]
    stages = {}
    for r in results:
        for k, v in (r.get("seconds") or {}).items():
            stages[k] = stages.get(k, 0.0) + v
    lines += [f"| {k} | {v:.1f} |" for k, v in stages.items()]
    lines += ["", "## 모델별 토큰과 달러", "",
              "| 모델 | 호출 | 입력 토큰 | 출력 토큰 | 걸린 초 | 실제로 낸 달러 | 추정 달러 | 달러 메모 |", "|---|---|---|---|---|---|---|---|"]
    for m, u in record["usage_by_model"].items():
        lines.append(f"| {m} | {u['calls']} | {u['input_tokens']:,} | {u['output_tokens']:,} | {u['seconds']:.1f} | "
                     f"{_n(u['usd_paid'], '{:.4f}')} | {_n(u['usd_est'], '{:.4f}')} | {u['usd_note'] or ''} |")
    lines += ["", "- 추정 달러는 공개 가격으로 셈한 값이다. 실제 청구액이 아니다.",
              "- 판정과 근거는 도구의 출력이다. 재검토 신호가 있는 공고는 사람이 원문을 보고 확인한다."]
    return "\n".join(lines) + "\n"
