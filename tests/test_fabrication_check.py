from vantage.fabrication_check import check_summary

ORIGINAL = """
Aman Dangi
Software Developer at Butterfly Infotech, 2026.
MCA from NorthCap University.
"""


def test_clean_summary_passes():
    summary = "Aman Dangi is a Software Developer at Butterfly Infotech with an MCA from NorthCap University."
    is_clean, flagged = check_summary(summary, ORIGINAL)
    assert is_clean is True
    assert flagged == []


def test_fabricated_org_is_flagged():
    summary = "Aman Dangi previously worked as a Generative AI Intern at Unique Training Solutions."
    is_clean, flagged = check_summary(summary, ORIGINAL)
    assert is_clean is False
    assert any("Unique Training Solutions" in f or "Unique" in f for f in flagged)


def test_fabricated_year_is_flagged():
    summary = "Aman Dangi graduated in 2019 with an MCA."
    is_clean, flagged = check_summary(summary, ORIGINAL)
    assert is_clean is False
    assert "2019" in flagged


def test_empty_summary_is_clean():
    is_clean, flagged = check_summary("", ORIGINAL)
    assert is_clean is True
    assert flagged == []
