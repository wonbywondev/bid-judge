from bid_judge import confidence as C

FIELDS = ["규모제한", "직접생산확인", "제조공급", "지역", "실적", "인증", "기타자격", "공동수급", "확약서"]


def answer(label="불가", conf=0.9):
    return {"qualifications": {f: {"value": "없음", "quotes": []} for f in FIELDS},
            "verdict": {"label": label, "confidence": conf, "reason": "", "conditions": []}}


def code(label="불가"):
    return {"label": label, "why": []}


def names(sigs):
    return [s["signal"] for s in sigs]


def decided(p_top, field="확약서"):
    # 선택지가 둘인 칸은 가장 높은 확률이 늘 0.5 이상이라, 이 신호는 선택지가 셋 이상인 칸에서만 켜진다
    out = {f: {"choice": "없음", "probabilities": {"없음": 0.99, "있음": 0.01}} for f in FIELDS}
    rest = 1 - p_top
    out[field] = {"choice": "없음", "probabilities": {"없음": p_top, "입찰 때": rest * 0.6, "계약 때": rest * 0.4}}
    return out


def test_no_signal_when_all_agree():
    assert C.signals(answer(), code(), []) == []


def test_low_llm_confidence_sends_to_review():
    assert "LLM 확신도 낮음" in names(C.signals(answer(conf=0.7), code(), []))


def test_low_decision_probability_on_verdict_field_sends_to_review():
    assert "판정 모델 확신 낮음" in names(C.signals(answer(), code(), [], decided(0.45)))
    assert "판정 모델 확신 낮음" not in names(C.signals(answer(), code(), [], decided(0.6)))


def test_decision_probability_on_non_verdict_field_is_ignored():
    # 공동수급은 실적이 있을 때만 판정에 쓰여 이 신호에서 뺐다
    assert C.signals(answer(), code(), [], decided(0.3, "공동수급")) == []


def test_field_confidence_reports_measured_accuracy():
    fc = C.field_confidence(answer()["qualifications"])
    assert set(fc) == set(FIELDS)
    assert fc["확약서"]["measured_accuracy"] < fc["지역"]["measured_accuracy"]
    assert fc["확약서"]["label"] == "낮음"


def test_human_check_condition_is_moot_when_both_say_impossible():
    # 업종 등록 같은 사람 확인 조건은 '다른 불가가 없으면' 사람 확인이다(bj-261212-47). LLM과 코드가 모두 불가면 결과를 바꾸지 않는다
    a = answer()
    a["verdict"]["conditions"] = [{"what": "소프트웨어사업자 등록", "kind": "사람 확인", "quotes": []}]
    assert "규칙이 사람 확인을 냄" not in names(C.signals(a, code(), []))
    a["verdict"]["label"] = "조건부"
    assert "규칙이 사람 확인을 냄" in names(C.signals(a, code("조건부"), []))


def test_field_confidence_carries_judge_model_probability_for_each_item():
    quals = {"규모제한": {"value": "중소기업자", "quotes": []}, "지역": {"value": "없음", "quotes": []}}
    decided = {"규모제한": {"choice": "소기업·소상공인", "probabilities": {"중소기업자": 0.0, "소기업·소상공인": 1.0}},
               "지역": {"choice": "없음", "probabilities": {"없음": 0.97, "있음": 0.03}}}
    fc = C.field_confidence(quals, decided)
    assert fc["규모제한"]["judge_model"] == {"choice": "소기업·소상공인", "probability": 1.0,
                                         "probability_of_value": 0.0, "agrees": False}
    assert fc["지역"]["judge_model"] == {"choice": "없음", "probability": 0.97, "probability_of_value": 0.97, "agrees": True}
    assert "judge_model" not in C.field_confidence(quals)["지역"]
