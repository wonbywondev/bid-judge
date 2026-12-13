"""판정 결과를 G2B Masters의 칸 이름으로 옮긴다(company.json).
회사 칸(documentSignals.bidBlockingClauses, documentSignals.legalAssessment)은 이름과 뜻을 그대로 쓰고, 새 칸만 더한다
(회사 원칙: 필드 추가는 자유, 제거와 의미 변경은 합의). 칸 이름의 출처는 회사 공개 저장소의 화면 타입 LegalAssessment,
분석 응답 bidBlockingClauses, 백엔드 api-contract.md(2026-08 커밋, 읽기만 함).
인용 좌표(offset, length)는 이 도구의 읽기 글(read.md) 기준이다. 회사 body_text 좌표로 옮기는 방법은 붙일 때 정한다."""
import hashlib
import re
from pathlib import Path

from .judge import RULES

SEVERITY = {"높음": "high", "중간": "medium", "낮음": "low"}
_SQ = re.compile(r"[\s|\x00-\x1f]+")


def toxic_titles():
    t = (RULES / "toxic_types.md").read_text()
    return dict(re.findall(r"\*\*(T\d+)\. ([^*]+)\*\*", t))


def prompt_version(model):
    """규칙 글과 프롬프트 코드가 바뀌면 바뀌는 값(회사 promptVersion 규칙과 같은 뜻)."""
    h = hashlib.sha256()
    for p in sorted(RULES.glob("*.md")) + [Path(__file__).with_name("judge.py")]:
        h.update(p.read_bytes())
    return f"bid-judge-{h.hexdigest()[:12]}-{model}"


def _norm_company(s):
    # 회사 백엔드 UnitCostValidator.hasQuoteEvidence와 같은 정규화: 소문자, 한글·영문·숫자 밖은 공백
    return " ".join(re.sub(r"[^a-z0-9가-힣]+", " ", s.lower()).split())


def has_quote_evidence(quote, text):
    """회사 호환 검사: 정규화 뒤 6자 이상이고, 낱말 경계까지 맞게 원문에 있다."""
    q = _norm_company(quote)
    return len(q) >= 6 and f" {q} " in f" {_norm_company(text)} "


def _skip_mask(text):
    """읽기 글에서 원문에 없는 글자 자리: 공백·표 세로줄·제어 문자, <br>, 칸 글의 \\| 앞 역빗금, 줄 앞 제목 #."""
    skip = [bool(_SQ.fullmatch(ch)) for ch in text]
    for m in re.finditer(r"<br>|\\(?=\|)|^#{1,6} ", text, re.M):
        for j in range(m.start(), m.end()):
            skip[j] = True
    return skip


def locate(quote, text):
    """인용이 읽기 글의 어디에 있는가. 글자 그대로 있으면 그 자리, 아니면 원문에 없는 표시를 빼고 맞춘 자리. 없으면 None."""
    i = text.find(quote)
    if i >= 0:
        return i, len(quote)
    skip = _skip_mask(text)
    keep = [j for j, sk in enumerate(skip) if not sk]
    sq = "".join(text[j] for j in keep)
    q = _SQ.sub("", quote)
    k = sq.find(q) if q else -1
    if k < 0:
        return None
    start, end = keep[k], keep[k + len(q) - 1] + 1
    return start, end - start


def doc_at(text, offset):
    names = [(m.start(), m.group(1)) for m in re.finditer(r"^## 파일: (.+)$", text, re.M)]
    found = [n for s, n in names if s <= offset]
    return found[-1] if found else None


def evidence(quote, text, mapped=None):
    """mapped: 머리글이 붙은 표 행을 인용했을 때 인용 검사가 찾은 원문 행. 그때는 원문 행을 quote로 내고 LLM 인용은 llmQuote로 남긴다."""
    llm_quote = quote if mapped else None
    quote = mapped or quote
    loc = locate(quote, text)
    ev = {"documentName": None, "quote": quote, "offset": None, "length": None,
          "quoteExact": loc is not None, "quoteCompat": has_quote_evidence(quote, text)}
    if llm_quote:
        ev["llmQuote"] = llm_quote
    if loc:
        ev.update(documentName=doc_at(text, loc[0]), offset=loc[0], length=loc[1])
    return ev


def gate(r):
    sigs = [s["signal"] for s in r["review"]["signals"]]
    if "인용 검사 실패" in sigs:
        return "BLOCKED", sigs
    return ("PROVISIONAL", sigs) if sigs else ("OK", [])


def to_company(r, read_text):
    final = r["verdict"].get("final") or r["verdict"]["llm"]["label"]  # final 칸이 생기기 전 결과도 읽는다
    code = r["verdict"]["code"]
    llm = r["verdict"]["llm"]
    quotes_ok = all(q["found"] for q in r["quote_check"])
    g, reasons = gate(r)
    blocking = [c for c in llm["conditions"] if c["kind"] == "불가"]
    titles = toxic_titles()
    mapped = {q["quote"]: q["original"] for q in r["quote_check"] if q.get("original")}
    model = (r.get("usage") or [{}])[0].get("model")
    findings = []
    for n, t in enumerate(r["toxic"], 1):
        findings.append({
            "id": f"{t['type']}-{n}", "title": titles.get(t["type"], t["type"]),
            "category": "competition_or_unfair_term", "severity": SEVERITY.get(t["confidence"], "low"),
            "verdict": "review_needed", "reason": t["why"], "excerpt": t["quote"],
            "typeCode": t["type"], "axis": "competition",
            "evidence": [evidence(t["quote"], read_text, mapped.get(t["quote"]))],
            "confidence": SEVERITY.get(t["confidence"], "low"),
        })
    return {
        "bidNtceNo": r["no"], "bidNtceOrd": Path(r["folder"]).name.rsplit("-", 1)[-1],
        "source": "auto-file", "llmModel": model, "promptVersion": prompt_version(model),
        "degraded": bool(r.get("unit_errors")), "degradedReasons": [str(e)[:200] for e in r.get("unit_errors") or []],
        "documentSignals": {
            "documentTags": sorted({d["kind"] for d in r["docs"] if d.get("kind")}),
            "bidBlockingClauses": {
                # 잘못 제외해 기회를 지우지 않도록, 불가이면서 재검토 신호가 없고 인용이 모두 원문에 있을 때만 켠다
                "excluded": final == "불가" and code["label"] == "불가" and not r["review"]["needed"] and quotes_ok,
                "reasons": [c["what"] for c in blocking] or code["why"],
                "matches": [{"reason": c["what"], "excerpt": q} for c in blocking for q in c.get("quotes", [])],
            },
            "legalAssessment": {
                "verdict": "review_needed" if findings else "no_finding",
                "engine": "bid-judge", "model": model,
                "summary": f"경쟁 제한 후보 {len(findings)}건",
                "findings": findings,
                "disclaimer": "독소조항 후보이며 위법 여부를 단정하지 않습니다",
            },
        },
        "eligibility": {  # 새 칸: 소기업 참여 판정(과제 1 ③)
            "verdict": final, "llmConfidence": llm.get("confidence"), "ruleVerdict": code["label"], "ruleWhy": code["why"],
            "conditions": [{"label": c["what"], "kind": c["kind"], "evidence": [evidence(q, read_text, mapped.get(q)) for q in c.get("quotes", [])]}
                           for c in llm["conditions"]],
            "fields": r.get("field_confidence"),
        },
        "review": {"gate": g, "reportable": g != "BLOCKED", "gate_reasons": reasons},  # 새 칸: 과제 1 ④
        "usage": {"inputTokens": sum(u.get("input_tokens", 0) for u in r["usage"]),
                  "outputTokens": sum(u.get("output_tokens", 0) for u in r["usage"]),
                  "costUsdEstimate": sum(u.get("usd_est") or 0 for u in r["usage"]),
                  "elapsedMs": int(1000 * sum(r["seconds"].values()))},
    }
