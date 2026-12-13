from bid_judge import company as C


def result(final="불가", code="불가", signals=(), found=True, toxic=()):
    return {
        "no": "R26BK00000000", "folder": "/x/R26BK00000000-000",
        "notice": {"title": "서버 구매"},
        "docs": [{"name": "공고문.hwp", "kind": "공고문"}, {"name": "규격서.hwp", "kind": "규격서"}],
        "qualifications": {"지역": {"value": "있음", "quotes": ["본점 소재지가 부산광역시인 업체"]}},
        "deadlines": {"공고일": "2026-12-01"},
        "verdict": {"final": final, "llm": {"label": final, "confidence": 0.9, "reason": "지역 제한",
                                            "conditions": [{"what": "부산 본점", "kind": "불가", "quotes": ["본점 소재지가 부산광역시인 업체"]}]},
                    "code": {"label": code, "why": ["지역"]}},
        "toxic": list(toxic),
        "quote_check": [{"where": "①지역", "quote": "본점 소재지가 부산광역시인 업체", "found": found}],
        "review": {"needed": bool(signals), "signals": [{"signal": s, "detail": None} for s in signals]},
        "usage": [{"model": "m", "input_tokens": 10, "output_tokens": 5, "seconds": 1.5, "usd_est": 0.01}],
        "seconds": {"judge_qual": 1.5},
    }


READ = "1. 참가자격\n본점 소재지가 부산광역시인 업체\n2. 규격\nCPU 128GB 메모리"


def test_company_quote_check_matches_whole_words_only():
    # 회사 백엔드 hasQuoteEvidence와 같은 정규화: 공백을 지우고 비교하면 128GB 안에서 8GB가 걸린다
    assert C.has_quote_evidence("128GB 메모리", READ)
    assert not C.has_quote_evidence("8GB 메모리", READ)
    assert not C.has_quote_evidence("업체", READ)  # 정규화 뒤 6자 미만은 기각


def test_excluded_only_when_impossible_and_clean():
    assert C.to_company(result(), READ)["documentSignals"]["bidBlockingClauses"]["excluded"] is True
    assert C.to_company(result(signals=["LLM 확신도 낮음"]), READ)["documentSignals"]["bidBlockingClauses"]["excluded"] is False
    assert C.to_company(result(final="조건부", code="조건부"), READ)["documentSignals"]["bidBlockingClauses"]["excluded"] is False
    assert C.to_company(result(found=False), READ)["documentSignals"]["bidBlockingClauses"]["excluded"] is False


def test_gate_follows_signals():
    assert C.to_company(result(), READ)["review"]["gate"] == "OK"
    assert C.to_company(result(signals=["LLM 확신도 낮음"]), READ)["review"]["gate"] == "PROVISIONAL"
    assert C.to_company(result(signals=["인용 검사 실패"], found=False), READ)["review"]["gate"] == "BLOCKED"


def test_toxic_finding_carries_offset_into_read_text():
    t = {"type": "T8", "quote": "CPU 128GB 메모리", "why": "한 제품에만 맞는 수치", "confidence": "낮음"}
    f = C.to_company(result(toxic=[t]), READ)["documentSignals"]["legalAssessment"]["findings"][0]
    ev = f["evidence"][0]
    assert READ[ev["offset"]:ev["offset"] + ev["length"]] == "CPU 128GB 메모리"
    assert f["typeCode"] == "T8" and f["confidence"] == "low" and f["verdict"] == "review_needed"


def test_offset_found_through_read_text_markup():
    text = "## 파일: 규격서.hwp\n#### 2. 규격\n| 납품 | 계약 후<br>30일 이내 |\n"
    off, n = C.locate("2. 규격\n납품 계약 후 30일 이내", text)
    assert text[off:off + n].startswith("2. 규격") and text[off:off + n].endswith("30일 이내")
    assert C.doc_at(text, off) == "규격서.hwp"
