from vantage.integrity_gate import evaluate_sufficiency, SUFFICIENCY_THRESHOLD


def test_sufficient_above_threshold():
    result = evaluate_sufficiency(70, ["Docker"])
    assert result["sufficient"] is True
    assert result["threshold"] == SUFFICIENCY_THRESHOLD


def test_insufficient_below_threshold():
    result = evaluate_sufficiency(30, [])
    assert result["sufficient"] is False


def test_insufficient_when_gap_too_broad_even_with_ok_score():
    result = evaluate_sufficiency(60, ["a", "b", "c", "d", "e", "f", "g"])
    assert result["sufficient"] is False
    assert result["gap_count"] == 7


def test_handles_none_inputs_safely():
    result = evaluate_sufficiency(None, None)
    assert result["sufficient"] is False
    assert result["score"] == 0
    assert result["gap_count"] == 0


def test_boundary_score_is_sufficient():
    result = evaluate_sufficiency(SUFFICIENCY_THRESHOLD, [])
    assert result["sufficient"] is True
