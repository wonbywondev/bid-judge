"""g2: 도구가 낸 근거 인용은 원문에 글자 그대로 있어야 한다. 띄어쓰기·줄바꿈·표 세로줄 차이는 같은 글로 본다."""
from bid_judge.judge import check_quotes

ORIGINAL = """## 파일: 입찰공고문.hwp
| 구분 | 내용 |
|---|---|
| 입찰참가자격 | 「중소기업제품 구매촉진 및 판로지원에 관한 법률」에 따른 직접생산확인증명서(서버컴퓨터)를 소지한 자 |
제조사 기술지원확약서는 낙찰자가 계약 체결 시 제출하여야 한다.
"""


def answer_with(quote):
    return {"qualifications": {"직접생산확인": {"value": "요구", "detail": "", "quotes": [quote]}},
            "verdict": {"label": "조건부", "confidence": 0.8, "reason": "", "conditions": []}}


def found(quote):
    return [q["found"] for q in check_quotes(answer_with(quote), None, ORIGINAL)]


def test_quote_in_original_passes():
    assert found("직접생산확인증명서(서버컴퓨터)를 소지한 자") == [True]


def test_quote_spanning_table_cells_with_other_spacing_passes():
    assert found("입찰참가자격 「중소기업제품 구매촉진 및  판로지원에 관한 법률」") == [True]


def test_one_changed_character_fails():
    assert found("직접생산확인증명서(서버컴퓨터)를 보유한 자") == [False]
    assert found("직접생산확인증명서(서버컴퓨타)를 소지한 자") == [False]


def test_toxic_and_condition_quotes_are_checked():
    ans = answer_with("직접생산확인증명서(서버컴퓨터)를 소지한 자")
    ans["verdict"]["conditions"] = [{"what": "확약서", "kind": "조건부", "quotes": ["낙찰자가 계약 체결 시 제출하여야 한다."]}]
    toxic = {"toxic": [{"type": "T5", "quote": "제조사 기술지원확약서는 입찰 시 제출", "why": "", "confidence": "중간"}]}
    got = {q["where"][:2]: q["found"] for q in check_quotes(ans, toxic, ORIGINAL)}
    assert got == {"①직": True, "③조": True, "②T": False}


def test_labeled_table_quote_maps_to_original_row():
    # 도구는 표 행에 머리글 이름을 붙여 LLM에 준다. LLM이 그 꼴로 인용하면 원문 행(머리글 없는 칸들)으로 바꿔 낸다
    from bid_judge import judge as J
    units = [{"id": "u0012", "text": "품명: 모니터1 | 규격 및 사양: 모델명 : LG 울트라기어 27GS60QC | 수량(EA): 21",
              "raw": ["모니터1", "모델명 : LG 울트라기어 27GS60QC", "21"]}]
    original = "| 모니터1 | 모델명 : LG 울트라기어 27GS60QC | 21 |"
    answer = {"qualifications": {}, "verdict": {"conditions": []}}
    toxic = {"toxic": [{"type": "T1", "quote": "규격 및 사양: 모델명 : LG 울트라기어 27GS60QC", "why": "", "confidence": "높음"},
                       {"type": "T1", "quote": "지어낸 문장 ABC 모델 필수", "why": "", "confidence": "높음"}]}
    got = J.check_quotes(answer, toxic, original, units)
    assert got[0]["found"] and got[0]["original"] == "모니터1 | 모델명 : LG 울트라기어 27GS60QC | 21"
    assert got[0]["unit"] == "u0012"
    assert not got[1]["found"]


def test_quote_check_ignores_read_text_markup():
    # 읽기 글의 표 칸 줄바꿈(<br>), 표 구분 줄, 칸N 머리 줄, 제목 앞 #은 원문에 없는 글이라 비교에서 뺀다
    from bid_judge import judge as J
    original = ("#### 3. 입찰참가자격\n가. 본점 소재지\n| 칸1 | 칸2 |\n|---|---|\n| 납품 | 계약 후<br>30일 이내 |\n")
    answer = {"qualifications": {"지역": {"value": "있음", "quotes": ["3. 입찰참가자격\n가. 본점 소재지", "계약 후\n30일 이내"]}},
              "verdict": {"conditions": []}}
    got = J.check_quotes(answer, {"toxic": []}, original)
    assert [g["found"] for g in got] == [True, True]


def test_quote_with_input_heading_marker_is_found():
    from bid_judge import judge as J
    answer = {"qualifications": {"공동수급": {"value": "분담이행", "quotes": ["## 3. 공동계약 : 허용(분담이행방식)"]}}, "verdict": {"conditions": []}}
    assert J.check_quotes(answer, {"toxic": []}, "#### 3. 공동계약 : 허용(분담이행방식)\n")[0]["found"]


def test_rule_adds_t5_when_pledge_is_due_at_bid():
    # 확약서 문장은 공고문 제출 서류 절에 있어 독소 구역(Z2) 밖이다. ①이 '입찰 때'로 찾았으면 T5 후보를 규칙으로 더한다
    from bid_judge import judge as J
    answer = {"qualifications": {"확약서": {"value": "입찰 때", "quotes": ["⑧ 제조사 정품공급 및 기술지원 확약서"]}}}
    got = J.rule_toxic(answer, {"toxic": []})
    assert [t["type"] for t in got["toxic"]] == ["T5"] and got["toxic"][0]["source"] == "rule"
    assert J.rule_toxic(answer, {"toxic": [{"type": "T5", "quote": "x", "why": "", "confidence": "중간"}]})["toxic"][0]["quote"] == "x"
    answer["qualifications"]["확약서"]["value"] = "계약 때"
    assert J.rule_toxic(answer, {"toxic": []})["toxic"] == []
