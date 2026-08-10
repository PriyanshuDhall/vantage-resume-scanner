"""
Tests for the iterative tailor-agent loop. analyze_fit and tailor_resume
are mocked directly at the tailor_agent module's import site — NOT at
the OpenAI-client level — because analyze_fit blends the raw LLM score
with a deterministic keyword-overlap component (see fit_engine.py), so
faking the client alone doesn't give predictable match_scores. Mocking
at this layer isolates exactly what's under test here: the agent's
control-flow logic (when to continue, when to stop), not fit_engine's
internal blending or resume_tailor's LLM call.
"""

import copy
from unittest.mock import patch

from vantage.tailor_agent import run_tailor_agent, MAX_ITERATIONS, MIN_WORTHWHILE_DELTA

RESUME = """
Aman Dangi
aman@example.com

Experience
Software Developer -- Butterfly Infotech
2026 -- Present
- Built internal tools for the team using Python.

Skills
Python, FastAPI, Docker
"""
JD = "Looking for a Python developer with FastAPI and Docker experience."

FAKE_MERGED = {
    "header_lines": ["Aman Dangi", "aman@example.com"],
    "sections": {
        "Experience": [{
            "title": "Software Developer", "org": "Butterfly Infotech", "dates": "2026 -- Present",
            "bullets": [{"text": "Built internal tools for the team using Python.",
                         "original": "Built internal tools for the team using Python.",
                         "status": "kept", "source_index": 0}],
        }],
        "Skills": ["Python", "FastAPI", "Docker"],
        "Summary": "",
    },
    "summary_flagged": False,
    "model_fallback": False,
}


def _fit_result(score):
    return {
        "match_score": score, "role_title": "Python Developer", "summary": "ok",
        "matched_skills": ["Python"], "missing_skills": [], "category_scores": {},
        "project_gap": False, "project_idea": "", "project_idea_keywords": [],
        "score_breakdown": {"llm_judgment": score, "keyword_overlap": score, "blended": score,
                             "weights": {"llm_judgment": 0.7, "keyword_overlap": 0.3}},
        "keyword_matched": [], "keyword_missing": [],
    }


def _run(scores):
    """scores: list of match_score values, consumed in order — first
    call is the initial gate-check scan, each subsequent call is one
    iteration's re-score. The list is padded by repeating the last
    value if the loop calls analyze_fit more times than provided."""
    results = [_fit_result(s) for s in scores]

    def side_effect(*a, **k):
        if side_effect.calls < len(results):
            r = results[side_effect.calls]
        else:
            r = results[-1]
        side_effect.calls += 1
        return r
    side_effect.calls = 0

    with patch("vantage.tailor_agent.analyze_fit", side_effect=side_effect), \
         patch("vantage.tailor_agent.tailor_resume", side_effect=lambda *a, **k: copy.deepcopy(FAKE_MERGED)):
        return run_tailor_agent(RESUME, JD, request_id="test")


def test_stops_immediately_if_gate_insufficient():
    """No tailoring or iteration happens at all if the original score
    doesn't clear the threshold — same gate as the single-pass endpoint."""
    result = _run([20])
    assert result["sufficient"] is False
    assert result["agent_trace"] == []


def test_stops_on_diminishing_returns():
    """Score sequence: 60 (initial) -> 65 (iter1, delta 5, continue) ->
    67 (iter2, delta 2 < MIN_WORTHWHILE_DELTA, stop)."""
    result = _run([60, 65, 67])
    trace = result["agent_trace"]
    assert result["sufficient"] is True
    assert len(trace) == 2
    assert trace[0]["decision"] == "continuing"
    assert trace[1]["decision"] == "stopped_diminishing_returns"
    assert result["final_score"] == 67


def test_stops_at_max_iterations_even_if_still_improving():
    """Score sequence keeps improving by a lot each time, but the loop
    must still stop at MAX_ITERATIONS rather than run forever."""
    scores = [55] + [55 + 10 * i for i in range(1, MAX_ITERATIONS + 1)]
    result = _run(scores)
    trace = result["agent_trace"]
    assert len(trace) == MAX_ITERATIONS
    assert trace[-1]["decision"] == "stopped_max_iterations"
    assert all(t["decision"] == "continuing" for t in trace[:-1])


def test_trace_scores_are_monotonic_and_consistent():
    result = _run([55, 62, 65])
    trace = result["agent_trace"]
    assert trace[0]["score_before"] == 55
    assert trace[0]["score_after"] == 62
    assert trace[0]["delta"] == 7
    assert trace[1]["score_before"] == 62
    assert trace[1]["score_after"] == 65


def test_min_worthwhile_delta_boundary_is_exclusive():
    """A delta exactly equal to MIN_WORTHWHILE_DELTA must NOT count as
    diminishing returns — only a delta strictly below it should stop."""
    result = _run([55, 55 + MIN_WORTHWHILE_DELTA])
    assert result["agent_trace"][0]["decision"] == "continuing"


def test_iteration_one_always_gets_a_second_attempt():
    """Regression test for the reported bug: the agent stopped after a
    single pass with a weak (0-point) gain, even though a manual
    single-pass-then-recheck against the same resume/JD found +5 —
    proof that one stochastic sample isn't a reliable "this has
    plateaued" signal. Iteration 1 must always continue to iteration 2
    regardless of its own delta."""
    result = _run([55, 55])  # zero gain on pass 1
    assert result["agent_trace"][0]["decision"] == "continuing"


def test_diminishing_returns_stop_only_applies_from_iteration_two_onward():
    """A low delta on iteration 2 (after iteration 1 was already given
    its guaranteed second attempt) should still correctly stop the loop."""
    result = _run([55, 60, 61])  # +5 then +1 -> stops after iter2
    trace = result["agent_trace"]
    assert trace[0]["decision"] == "continuing"
    assert trace[1]["decision"] == "stopped_diminishing_returns"


def test_falls_back_gracefully_if_tailor_fails_mid_loop():
    """If tailor_resume raises on iteration 1 AND on the fallback
    attempt (e.g. a real outage affecting every call), there's nothing
    safe to return — this should raise rather than claim success with
    no tailored content, so the app.py route layer can turn it into a
    clean 502 instead of a silently broken 200."""
    with patch("vantage.tailor_agent.analyze_fit", side_effect=lambda *a, **k: _fit_result(60)), \
         patch("vantage.tailor_agent.tailor_resume", side_effect=RuntimeError("boom")):
        try:
            run_tailor_agent(RESUME, JD, request_id="test")
            assert False, "expected an exception when every tailor_resume call fails"
        except RuntimeError:
            pass


def test_recovers_if_only_the_first_attempt_fails():
    """If iteration 1 fails but a LATER call (the fallback pass) would
    succeed, the agent should still return a usable result — this
    proves the error handling isn't just a blanket give-up."""
    call_count = {"n": 0}

    def flaky_tailor(*a, **k):
        call_count["n"] += 1
        if call_count["n"] == 1:
            raise RuntimeError("boom")
        return copy.deepcopy(FAKE_MERGED)

    with patch("vantage.tailor_agent.analyze_fit", side_effect=lambda *a, **k: _fit_result(60)), \
         patch("vantage.tailor_agent.tailor_resume", side_effect=flaky_tailor):
        result = run_tailor_agent(RESUME, JD, request_id="test")

    assert result["sufficient"] is True
    assert result["agent_trace"][0]["decision"] == "stopped_on_error"
    assert "tailored" in result


def test_result_shape_matches_single_pass_endpoint():
    """The agent's success response must carry the same core fields the
    single-pass /tailor-resume endpoint returns, so the frontend can
    reuse its existing rendering code for the tailored resume itself."""
    result = _run([60, 61])
    for key in ("sufficient", "integrity", "tailored", "fits_one_page", "agent_trace", "final_score"):
        assert key in result
    assert "header_lines" in result["tailored"]
    assert "sections" in result["tailored"]
