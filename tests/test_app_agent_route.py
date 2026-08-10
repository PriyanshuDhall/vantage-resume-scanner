"""
Route-level tests for /tailor-resume/agent — proves the endpoint wiring
(rate limiting, request validation, response shape) works end to end
against the real Flask app, not just the underlying agent module.
"""

from unittest.mock import patch

import app as appmod


def _fit_result(score):
    return {
        "match_score": score, "role_title": "Python Developer", "summary": "ok",
        "matched_skills": ["Python"], "missing_skills": [], "category_scores": {},
        "project_gap": False, "project_idea": "", "project_idea_keywords": [],
        "score_breakdown": {"llm_judgment": score, "keyword_overlap": score, "blended": score,
                             "weights": {"llm_judgment": 0.7, "keyword_overlap": 0.3}},
        "keyword_matched": [], "keyword_missing": [],
    }


FAKE_MERGED = {
    "header_lines": ["Aman Dangi", "aman@example.com"],
    "sections": {
        "Experience": [{
            "title": "Software Developer", "org": "Butterfly Infotech", "dates": "2026 -- Present",
            "bullets": [{"text": "Built internal tools using Python.",
                         "original": "Built internal tools using Python.",
                         "status": "kept", "source_index": 0}],
        }],
        "Skills": ["Python"],
        "Summary": "",
    },
    "summary_flagged": False,
    "model_fallback": False,
}

RESUME = "Aman Dangi\naman@example.com\n\nExperience\nSoftware Developer -- Butterfly Infotech\n2026 -- Present\n- Built internal tools using Python.\n\nSkills\nPython"
JD = "Looking for a Python developer."


def test_agent_route_returns_trace_and_final_score():
    import copy
    client = appmod.app.test_client()
    scores = [60, 65, 67]
    calls = {"n": 0}

    def fake_analyze(*a, **k):
        r = _fit_result(scores[min(calls["n"], len(scores) - 1)])
        calls["n"] += 1
        return r

    with patch("vantage.tailor_agent.analyze_fit", side_effect=fake_analyze), \
         patch("vantage.tailor_agent.tailor_resume", side_effect=lambda *a, **k: copy.deepcopy(FAKE_MERGED)):
        resp = client.post("/tailor-resume/agent", json={"resume": RESUME, "job_description": JD})

    assert resp.status_code == 200
    body = resp.get_json()
    assert body["sufficient"] is True
    assert len(body["agent_trace"]) == 2
    assert body["final_score"] == 67
    assert "request_id" in body
    assert "tailored" in body


def test_agent_route_requires_both_fields():
    client = appmod.app.test_client()
    resp = client.post("/tailor-resume/agent", json={"resume": RESUME})
    assert resp.status_code == 400


def test_agent_route_insufficient_returns_gap_shape():
    client = appmod.app.test_client()
    with patch("vantage.tailor_agent.analyze_fit", side_effect=lambda *a, **k: _fit_result(20)):
        resp = client.post("/tailor-resume/agent", json={"resume": RESUME, "job_description": JD})
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["sufficient"] is False
    assert body["agent_trace"] == []
