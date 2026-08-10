from unittest.mock import patch

from vantage.resume_tailor import tailor_resume

RESUME = """
Aman Dangi
aman@example.com

Experience
Software Developer -- Butterfly Infotech
2026 -- Present
- Built WordPress sites using Elementor for multiple clients.
- Wrote SEO content following an established house style.

Education
MCA -- NorthCap University
2024 -- 2026
GPA: 7.4

Skills
WordPress, SEO, Python, FastAPI
"""

JD = "Looking for a developer with WordPress and SEO experience."


def _mock_response(content):
    class _Msg:
        def __init__(self, c): self.content = c
    class _Choice:
        def __init__(self, c): self.message = _Msg(c)
    class _Resp:
        def __init__(self, c): self.choices = [_Choice(c)]
    return _Resp(content)


def test_falls_back_to_original_on_model_failure():
    with patch("vantage.resume_tailor._call_model", side_effect=RuntimeError("boom")):
        result = tailor_resume(RESUME, JD)
    assert result["model_fallback"] is True
    bullets = result["sections"]["Experience"][0]["bullets"]
    assert all(b["status"] == "kept" for b in bullets)


def test_out_of_range_source_index_dropped():
    bad_payload = {
        "bullets": [{"source_index": 999, "rewritten": "Fabricated bullet."}],
        "skills": ["WordPress"],
        "summary": "",
    }
    with patch("vantage.resume_tailor._call_model", return_value=bad_payload):
        result = tailor_resume(RESUME, JD)
    bullets = result["sections"]["Experience"][0]["bullets"]
    assert all(b["status"] == "kept" for b in bullets)


def test_smuggled_number_rejected():
    payload = {
        "bullets": [{"source_index": 0, "rewritten": "Built WordPress sites serving 1M+ users using Elementor."}],
        "skills": ["WordPress"],
        "summary": "",
    }
    with patch("vantage.resume_tailor._call_model", return_value=payload):
        result = tailor_resume(RESUME, JD)
    bullets = result["sections"]["Experience"][0]["bullets"]
    assert bullets[0]["status"] == "kept"  # rewrite rejected, original kept


def test_valid_rewrite_is_applied():
    payload = {
        "bullets": [{"source_index": 0, "rewritten": "Delivered WordPress sites via Elementor for multiple clients."}],
        "skills": ["WordPress", "SEO"],
        "summary": "Developer with WordPress and SEO experience.",
    }
    with patch("vantage.resume_tailor._call_model", return_value=payload):
        result = tailor_resume(RESUME, JD)
    bullets = result["sections"]["Experience"][0]["bullets"]
    assert bullets[0]["status"] == "reworded"
    assert "Delivered WordPress sites" in bullets[0]["text"]


def test_unknown_skill_dropped():
    payload = {
        "bullets": [],
        "skills": ["WordPress", "Kubernetes"],  # Kubernetes was never in original skills
        "summary": "",
    }
    with patch("vantage.resume_tailor._call_model", return_value=payload):
        result = tailor_resume(RESUME, JD)
    assert "Kubernetes" not in result["sections"]["Skills"]
    assert "WordPress" in result["sections"]["Skills"]


def test_fabricated_summary_reverted():
    payload = {
        "bullets": [],
        "skills": ["WordPress"],
        "summary": "Aman previously worked as a Generative AI Intern at Unique Training Solutions.",
    }
    with patch("vantage.resume_tailor._call_model", return_value=payload):
        result = tailor_resume(RESUME, JD)
    assert result["summary_flagged"] is True
    assert "Unique Training Solutions" not in result["sections"]["Summary"]


def test_regressive_rewrite_rejected_even_when_valid():
    """The no-regression guardrail: even a rewrite that passes every
    other check (valid source_index, no smuggled numbers) gets rejected
    if it scores WORSE against the JD than the original bullet did —
    this is the direct fix for the reported "tailored resume scores
    lower than original" bug, caused by the model swapping an
    already-matching word for an unrelated synonym."""
    resume = """
Aman Dangi
aman@example.com

Experience
Software Developer -- Butterfly Infotech
2026 -- Present
- Applied cross-validation and metric analysis to measure model accuracy on unseen data.

Education
MCA -- NorthCap University
2024 -- 2026
GPA: 7.4

Skills
Python, Machine Learning
"""
    jd = "Looking for someone who can measure model accuracy through cross-validation on unseen data."
    payload = {
        "bullets": [{
            "source_index": 0,
            # "measure" (a real JD term) swapped for "assess" (not in the
            # JD) — a strictly worse match, despite reading fine in English.
            "rewritten": "Applied cross-validation and metric analysis to assess model accuracy on unseen data.",
        }],
        "skills": ["Python"],
        "summary": "",
    }
    with patch("vantage.resume_tailor._call_model", return_value=payload):
        result = tailor_resume(resume, jd)
    bullet = result["sections"]["Experience"][0]["bullets"][0]
    assert bullet["status"] == "kept"
    assert "measure" in bullet["text"]


def test_improving_rewrite_is_still_accepted():
    """A rewrite that adds real JD alignment (without removing any
    existing match) should still go through — the guardrail rejects
    regressions, not all edits."""
    resume = """
Aman Dangi
aman@example.com

Experience
Software Developer -- Butterfly Infotech
2026 -- Present
- Built internal tools for the team.

Education
MCA -- NorthCap University
2024 -- 2026
GPA: 7.4

Skills
Python, FastAPI
"""
    jd = "Looking for someone with FastAPI experience building internal tools."
    payload = {
        "bullets": [{
            "source_index": 0,
            "rewritten": "Built internal tools using FastAPI for the team.",
        }],
        "skills": ["Python", "FastAPI"],
        "summary": "",
    }
    with patch("vantage.resume_tailor._call_model", return_value=payload):
        result = tailor_resume(resume, jd)
    bullet = result["sections"]["Experience"][0]["bullets"][0]
    assert bullet["status"] == "reworded"
    assert "FastAPI" in bullet["text"]


def test_skills_subset_rejected_if_it_regresses_keyword_overlap():
    """Regression test: the model returned a SMALLER but individually-
    valid subset of skills, prioritizing what it judged most relevant —
    and that subset scored WORSE against the JD than just keeping every
    original skill would have. Previously any non-empty subset was
    accepted outright; now it's only accepted if it doesn't lose ground."""
    resume = """
Aman Dangi
aman@example.com

Experience
Software Developer -- Butterfly Infotech
2026 -- Present
- Built internal tools for the team.

Education
MCA -- NorthCap University
2024 -- 2026
GPA: 7.4

Skills
Python, LangChain, ChromaDB, OpenAI API, FastAPI, Docker
"""
    jd = "Looking for someone with LangChain, ChromaDB, and FastAPI experience."
    payload = {
        "bullets": [],
        # Model kept only the 2 skills it judged "most relevant" —
        # individually valid, but drops ChromaDB and FastAPI, both of
        # which are literal JD terms the original skills list matched.
        "skills": ["Python", "LangChain"],
        "summary": "",
    }
    with patch("vantage.resume_tailor._call_model", return_value=payload):
        result = tailor_resume(resume, jd)
    skills = result["sections"]["Skills"]
    assert "ChromaDB" in skills
    assert "FastAPI" in skills


def test_full_resume_safety_net_never_scores_below_original():
    """End-to-end guarantee: even simulating a worst-case model response
    that passes every individual guardrail but still nets out worse
    overall, the final safety net reverts bullets so the tailored
    resume's keyword score can't fall below the original's."""
    resume = """
Aman Dangi
aman@example.com

Experience
Software Developer -- Butterfly Infotech
2026 -- Present
- Built a FastAPI backend for internal tooling using Docker.
- Wrote SQL queries for reporting.

Education
MCA -- NorthCap University
2024 -- 2026
GPA: 7.4

Skills
Python, FastAPI, Docker, SQL
"""
    jd = "Looking for a Python engineer with FastAPI, Docker, and SQL experience."
    payload = {
        "bullets": [
            {"source_index": 0, "rewritten": "Built a backend for internal tooling using containers."},
        ],
        "skills": ["Python"],
        "summary": "",
    }
    with patch("vantage.resume_tailor._call_model", return_value=payload):
        result = tailor_resume(resume, jd)

    from vantage.keyword_match import keyword_overlap_score
    tailored_text = _sections_to_plain_text_for_test(result)
    original_score = keyword_overlap_score(resume, jd)["score"]
    tailored_score = keyword_overlap_score(tailored_text, jd)["score"]
    assert tailored_score >= original_score


def _sections_to_plain_text_for_test(result):
    from vantage.resume_tailor import _sections_to_plain_text
    return _sections_to_plain_text(result["header_lines"], result["sections"])


def test_extra_sections_carried_through_not_dropped():
    """Regression test for the actual root cause behind a repeatedly
    reported bug ("tailored score always lower than original"): any
    section beyond Experience/Projects/Education/Skills/Summary
    (Certifications, Achievements, Publications, Leadership, etc.) was
    being silently dropped from the tailored output entirely — not
    reworded, not kept, just gone. That's a far bigger content loss
    than any bullet wording change, and the per-bullet/per-skills
    no-regression guardrails couldn't catch it because they never saw
    content that was never copied into merged_sections to begin with."""
    resume = """
Aman Dangi
aman@example.com

Experience
Software Developer -- Butterfly Infotech
2026 -- Present
- Built internal tools using Python.

Certifications
AWS Certified Cloud Practitioner - Amazon Web Services

Education
MCA -- NorthCap University
2024 -- 2026
GPA: 7.4

Skills
Python
"""
    jd = "Looking for a developer with AWS certification experience."
    payload = {"bullets": [], "skills": ["Python"], "summary": ""}
    with patch("vantage.resume_tailor._call_model", return_value=payload):
        result = tailor_resume(resume, jd)

    assert "Certifications" in result["sections"]
    assert any("AWS Certified" in line for line in result["sections"]["Certifications"])


def test_plain_text_serializer_includes_extra_sections():
    """The safety-net comparison and the PDF/preview all depend on this
    serializer — if it silently excluded extra sections, the whole
    fix above would be invisible to every downstream consumer."""
    from vantage.resume_tailor import _sections_to_plain_text
    sections = {
        "Experience": [], "Projects": [], "Education": [], "Skills": ["Python"],
        "Summary": "", "Certifications": ["AWS Certified Cloud Practitioner"],
    }
    text = _sections_to_plain_text(["Aman Dangi"], sections)
    assert "Certifications" in text
    assert "AWS Certified Cloud Practitioner" in text
