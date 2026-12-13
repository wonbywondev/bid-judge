import json

from bid_judge import evaluate as EV

FIELDS = list(EV.FIELDS)


def quals(**over):
    q = {f: {"value": "없음", "quotes": []} for f in FIELDS}
    q["직접생산확인"]["value"] = "요구 안 함"
    q["제조공급"]["value"] = "언급 없음"
    q["공동수급"]["value"] = "언급 없음"
    for f, v in over.items():
        q[f]["value"] = v
    return q


UNITS = [{"id": "u1", "text": "규격: Dell PowerEdge R760 또는 동등 이상", "raw": ["규격", "Dell PowerEdge R760 또는 동등 이상"]},
         {"id": "u2", "text": "납품 기한은 계약 후 30일 이내", "raw": None}]


def write_run(root, no, label="가능", gate="OK", toxic=None, q=None, seconds=10.0):
    d = root / no
    d.mkdir(parents=True)
    r = {"qualifications": q or quals(), "verdict": {"final": label, "llm": {"label": label}},
         "toxic": toxic if toxic is not None else [{"type": "T1", "quote": "Dell PowerEdge R760 또는 동등 이상"}],
         "review": {"needed": gate != "OK", "signals": [] if gate == "OK" else [{"signal": "LLM 확신도 낮음"}]},
         "seconds": {"judge": seconds}, "usage": [{"model": "gpt-6.1-sol", "input_tokens": 100, "usd_est": 0.01}]}
    (d / "result.json").write_text(json.dumps(r, ensure_ascii=False))
    (d / "company.json").write_text(json.dumps({"review": {"gate": gate}}))
    (d / "units.json").write_text(json.dumps(UNITS, ensure_ascii=False))


def write_gold(root, no, label="가능", q=None, toxic=("Dell PowerEdge R760",)):
    root.mkdir(parents=True, exist_ok=True)
    g = {"qualifications": q or quals(), "verdict": {"label": label}, "toxic": [{"type": "T1", "quote": t} for t in toxic]}
    (root / f"{no}.json").write_text(json.dumps(g, ensure_ascii=False))


def run(tmp_path, runs=("a",)):
    sets = {"groups": {"g": {"label": "시험", "answers": "gold", "notices": ["N1", "N2"]}}, "primary": ["g"]}
    return EV.evaluate(EV.load_runs([tmp_path / r for r in runs]), sets, {"gold": str(tmp_path / "gold")})


def test_matching_answers_score_full(tmp_path):
    write_run(tmp_path / "a", "N1")
    write_gold(tmp_path / "gold", "N1")
    g = run(tmp_path)["groups"]["g"]
    assert g["field_acc"] == 1.0 and g["fields"] == 9 and g["verdict_ok"] == 1
    assert g["toxic"]["recall"] == 1.0 and g["toxic"]["precision"] == 1.0


def test_planted_wrong_answer_is_caught(tmp_path):
    # 일부러 틀린 정답(지역 '있음', 판정 '불가')을 넣으면 칸 정확도, 판정, gate별 틀린 판정 수가 모두 내려가야 한다
    write_run(tmp_path / "a", "N1", gate="OK")
    write_gold(tmp_path / "gold", "N1", label="불가", q=quals(지역="있음"))
    res = run(tmp_path)
    g = res["groups"]["g"]
    assert g["rows"][0]["wrong_fields"] == ["지역"] and g["field_acc"] == 8 / 9
    assert g["verdict_ok"] == 0 and g["verdict_wrong_caught"] == 0
    assert res["gates"]["OK"] == {"n": 1, "wrong": 1, "unscored": 0}


def test_blank_gold_field_is_left_out(tmp_path):
    write_run(tmp_path / "a", "N1", q=quals(확약서="입찰 때"))
    write_gold(tmp_path / "gold", "N1", q=quals(확약서=""))
    g = run(tmp_path)["groups"]["g"]
    assert g["fields"] == 8 and g["field_acc"] == 1.0


def test_same_value_rules():
    assert EV.same("공급 포함", "언급 없음") and EV.same("언급 없음", "공급 포함")
    assert EV.same(["중소기업자", "소기업·소상공인"], "소기업·소상공인")
    assert not EV.same(["중소기업자"], "소기업·소상공인")
    assert not EV.same("요구", "요구 안 함")


def test_toxic_miss_and_wrong_candidate(tmp_path):
    # 후보가 정답과 다른 단위에 걸치면 짚지 못한 것이고, 그 후보는 틀린 후보다
    write_run(tmp_path / "a", "N1", toxic=[{"type": "T7", "quote": "납품 기한은 계약 후 30일 이내"}])
    write_gold(tmp_path / "gold", "N1")
    t = run(tmp_path)["groups"]["g"]["toxic"]
    assert t["recall"] == 0.0 and t["precision"] == 0.0 and t["gold"] == 1 and t["cand"] == 1


def test_rule_candidates_counted_separately(tmp_path):
    write_run(tmp_path / "a", "N1", toxic=[{"type": "T1", "quote": "Dell PowerEdge R760 또는 동등 이상", "source": "rule"}])
    write_gold(tmp_path / "gold", "N1")
    t = run(tmp_path)["groups"]["g"]["toxic"]
    assert t["recall"] == 1.0 and t["recall_llm_only"] == 0.0


def test_later_run_folder_overrides_earlier(tmp_path):
    write_run(tmp_path / "a", "N1", label="불가", gate="PROVISIONAL")
    write_run(tmp_path / "b", "N1", label="가능", gate="OK", seconds=20.0)
    write_gold(tmp_path / "gold", "N1")
    res = run(tmp_path, runs=("a", "b"))
    assert res["groups"]["g"]["verdict_ok"] == 1 and res["gates"] == {"OK": {"n": 1, "wrong": 0, "unscored": 0}}
    assert res["ops"]["seconds_median"] == 20.0
