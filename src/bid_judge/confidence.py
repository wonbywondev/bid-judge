"""④ 신뢰도와 사람이 다시 볼 공고를 거르는 신호. 신호가 하나라도 있으면 재검토로 보낸다.
신호를 고른 근거는 research/2026-12-12-selector/exp3_score.py X4(2026-12-14): 정답 33건(성일 10, 서브에이전트 23)에서
도구가 확정 판정을 냈는데 틀린 3건을 잡은 신호는 'LLM 확신도 낮음'과 '판정 모델 확신 낮음' 둘뿐이었다.
인용 실패, LLM과 코드 판정이 다름은 틀린 판정을 잡지 못했지만, 인용은 근거를 원문과 대조할 수 없게 되고(g2)
코드 판정이 다르면 규칙을 어디서 다르게 적용했는지 사람이 봐야 하므로 둔다.
Signal = {signal, detail}"""

LLM_CONF_MIN = 0.8
DECIDE_P_MIN = 0.5
# 판정을 바꾸는 칸. 제조공급과 공동수급은 다른 칸(직생, 실적)과 함께일 때만 판정에 쓰여 뺐다
VERDICT_FIELDS = ["규모제한", "직접생산확인", "지역", "실적", "인증", "기타자격", "확약서"]

# 칸마다 잰 정확도(Claude Sonnet, 정답 33건 × 두 번 = 66). 0.9 미만은 '낮음'으로 보여 사람이 근거를 먼저 보게 한다.
# 출처: research/2026-12-12-selector/exp3_score.py, 2026-12-14. 정답 가운데 23건은 서브에이전트, 10건은 성일 정답 검토 반영판
FIELD_ACCURACY = {"규모제한": 0.95, "직접생산확인": 0.98, "제조공급": 1.0, "지역": 1.0, "실적": 1.0, "인증": 0.92,
                  "기타자격": 1.0, "공동수급": 1.0, "확약서": 0.73}


def field_confidence(qualifications, decided=None):
    # 항목마다 판정 모델이 고른 값과, LLM이 낸 값에 판정 모델이 준 확률을 함께 낸다. 칸 정확도는 항목 종류의 평균이라
    # 이 공고의 이 값이 얼마나 미더운지는 판정 모델 확률로만 알 수 있다(2026-12-14 성일 "각 출력 항목마다 확신도")
    out = {}
    for f, v in qualifications.items():
        c = {"value": v["value"], "measured_accuracy": FIELD_ACCURACY.get(f),
             "label": "높음" if FIELD_ACCURACY.get(f, 0) >= 0.9 else "낮음"}
        d = (decided or {}).get(f)
        if d and "probabilities" in d:
            c["judge_model"] = {"choice": d["choice"], "probability": d["probabilities"].get(d["choice"]),
                                "probability_of_value": d["probabilities"].get(v["value"]), "agrees": d["choice"] == v["value"]}
        out[f] = c
    return out


def signals(answer, code, quote_checks, decided=None):
    out = []
    missing = [q for q in quote_checks if not q["found"]]
    if missing:
        out.append({"signal": "인용 검사 실패",
                    "detail": [{"where": q["where"], "quote": q["quote"][:120]} for q in missing]})
    llm_label = answer["verdict"]["label"]
    if llm_label != code["label"]:
        out.append({"signal": "LLM 판정과 코드 판정이 다름", "detail": {"llm": llm_label, "code": code["label"], "code_why": code["why"]}})
    human = []
    if code["label"] == "사람 확인":
        human.append({"by": "코드 판정", "why": code["why"]})
    if llm_label == "사람 확인" or any(c["kind"] == "사람 확인" for c in answer["verdict"]["conditions"]):
        human.append({"by": "LLM 판정(규칙 적용)",
                      "why": [c["what"] for c in answer["verdict"]["conditions"] if c["kind"] == "사람 확인"] or [answer["verdict"]["reason"]]})
    # 사람 확인 조건은 '다른 불가가 없으면' 사람 확인이라(bj-261212-47), LLM과 코드가 모두 불가면 판정을 바꾸지 않는다
    if human and not (llm_label == "불가" and code["label"] == "불가"):
        out.append({"signal": "규칙이 사람 확인을 냄", "detail": human})
    conf = answer["verdict"].get("confidence")
    if conf is not None and conf < LLM_CONF_MIN:
        out.append({"signal": "LLM 확신도 낮음", "detail": {"confidence": conf, "min": LLM_CONF_MIN}})
    if decided:
        low = {f: round(max(a["probabilities"].values()), 3) for f, a in decided.items()
               if f in VERDICT_FIELDS and "probabilities" in a and max(a["probabilities"].values()) < DECIDE_P_MIN}
        if low:
            out.append({"signal": "판정 모델 확신 낮음", "detail": {"fields": low, "min": DECIDE_P_MIN}})
    return out
