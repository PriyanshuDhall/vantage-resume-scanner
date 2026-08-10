from vantage.ats_audit import run_ats_audit

STRONG_RESUME = """
Aman Sharma
aman.sharma@example.com | +91-9876543210 | linkedin.com/in/amansharma | github.com/amansharma

Experience
Software Developer -- Acme Corp
2023 -- Present
- Built a REST API serving 10k+ daily requests with 99.9% uptime.
- Reduced deployment time by 40% by automating the CI pipeline.
- Led a team of 3 engineers to ship a new billing module.

Education
BCA -- IITM New Delhi
2019 -- 2022
GPA: 8.4/10

Skills
Python, Flask, Docker, AWS, PostgreSQL, Git
"""

WEAK_RESUME = "Some guy who does computer stuff and knows programming things."


def test_strong_resume_scores_high():
    result = run_ats_audit(STRONG_RESUME)
    assert result["score"] >= 60


def test_weak_resume_scores_low():
    result = run_ats_audit(WEAK_RESUME)
    assert result["score"] < 60


def test_missing_email_flagged():
    result = run_ats_audit(WEAK_RESUME)
    email_check = next(c for c in result["checks"] if c["label"] == "Email address present")
    assert email_check["passed"] is False


def test_email_detected_in_strong_resume():
    result = run_ats_audit(STRONG_RESUME)
    email_check = next(c for c in result["checks"] if c["label"] == "Email address present")
    assert email_check["passed"] is True


def test_empty_resume_does_not_crash():
    result = run_ats_audit("")
    # Some checks (e.g. "no graphics mentions") trivially pass on empty
    # text, so the score isn't necessarily 0 — the contract here is just
    # that empty input never raises and never scores as a strong resume.
    assert 0 <= result["score"] < 50
    assert result["word_count"] == 0
