"""옮기다 동작이 바뀌지 않았는지: 실험 폴더(research/, git 밖)가 R26BK01708358로 만든 결과와 도구의 결과를 견준다.
research/나 data/raw/가 없는 곳(제출 저장소를 받은 사람)에서는 건너뛴다."""
import json

import pytest

from bid_judge import ROOT, docs as D, select as S, units as U

NO = "R26BK01708358"  # 개발 공고(정답 10건 밖)
SEL = ROOT / "research/2026-12-12-selector"


def need(path):
    if not path.exists():
        pytest.skip(f"{path.relative_to(ROOT)} 없음")
    return path


@pytest.fixture(scope="module")
def built():
    need(ROOT / f"data/raw/{NO}-000")
    docs = D.notice_docs(NO)
    units, errors = U.notice_units(docs, "E1")
    return docs, units, errors


def test_units_same_as_research(built):
    _, units, errors = built
    want = json.loads(need(SEL / f"units/{NO}.E1.json").read_text())
    assert errors == []
    assert units == want


def test_read_text_same_as_research(built):
    docs, _, _ = built
    want = need(SEL / f"read/{NO}.md").read_text()
    assert U.read_text(f"{NO}-000", docs) == want


def test_qual_selection_same_as_research(built):
    docs, units, _ = built
    picks = json.loads(need(SEL / "out1/picks.json").read_text())["B1L|B6N@E1@A2"][NO]
    _, picked, _ = S.qual_chunks(units, docs)
    assert picked == picks
