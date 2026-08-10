"""
Regression test for the reported bug: "tailored resume re-scores
identically to the original." Root cause was architectural (see
keyword_match.py's module docstring) — this test proves the fix by
mocking the LLM to return the SAME raw judgment for two different
resumes (the worst case: the LLM itself is coarse and doesn't move),
and confirming the blended match_score still differs because the
deterministic keyword layer is sensitive to the actual text.
"""

from unittest.mock import patch

from vantage.fit_engine import analyze_fit

JD = "Looking for a WordPress developer with strong Elementor and SEO experience."

VAGUE_RESUME = "Built content platforms for clients and improved their search visibility."
TAILORED_RESUME = "Built WordPress sites using Elementor and improved SEO for clients."


class _FakeMessage:
    def __init__(self, content):
        self.content = content


class _FakeChoice:
    def __init__(self, content):
        self.message = _FakeMessage(content)


class _FakeResponse:
    def __init__(self, content):
        self.choices = [_FakeChoice(content)]


SAME_LLM_JSON = """{
  "match_score": 60,
  "role_title": "WordPress Developer",
  "summary": "Reasonable overlap.",
  "matched_skills": ["WordPress"],
  "missing_skills": ["Elementor"],
  "category_scores": {},
  "project_gap": false,
  "project_idea": "",
  "project_idea_keywords": []
}"""


def _mock_create(*args, **kwargs):
    return _FakeResponse(SAME_LLM_JSON)


def test_identical_llm_score_still_yields_different_blended_score():
    """Worst-case scenario from the bug report: the LLM itself returns
    the exact same match_score for both resumes. Even then, the blended
    score must differ, because the keyword layer sees genuinely
    different text."""
    with patch("vantage.fit_engine._get_client") as mock_get_client:
        mock_get_client.return_value.chat.completions.create.side_effect = _mock_create

        vague_result = analyze_fit(VAGUE_RESUME, JD, request_id="test-vague")
        tailored_result = analyze_fit(TAILORED_RESUME, JD, request_id="test-tailored")

    assert vague_result["score_breakdown"]["llm_judgment"] == 60
    assert tailored_result["score_breakdown"]["llm_judgment"] == 60
    # The raw LLM judgment was identical by construction — this is the
    # exact "coarse scoring" failure mode from the bug report. The
    # blended score must still differ.
    assert vague_result["match_score"] != tailored_result["match_score"]
    assert tailored_result["match_score"] > vague_result["match_score"]
    assert tailored_result["score_breakdown"]["keyword_overlap"] > vague_result["score_breakdown"]["keyword_overlap"]


def test_score_breakdown_always_present():
    with patch("vantage.fit_engine._get_client") as mock_get_client:
        mock_get_client.return_value.chat.completions.create.side_effect = _mock_create
        result = analyze_fit(VAGUE_RESUME, JD)
    assert "score_breakdown" in result
    assert set(result["score_breakdown"].keys()) == {"llm_judgment", "keyword_overlap", "blended", "weights"}


def test_keyword_matched_and_missing_exposed():
    with patch("vantage.fit_engine._get_client") as mock_get_client:
        mock_get_client.return_value.chat.completions.create.side_effect = _mock_create
        result = analyze_fit(TAILORED_RESUME, JD)
    assert "wordpress" in result["keyword_matched"]
    assert isinstance(result["keyword_missing"], list)
