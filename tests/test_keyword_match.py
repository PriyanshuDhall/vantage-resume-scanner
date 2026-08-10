from vantage.keyword_match import keyword_overlap_score

JD = """
We are looking for a WordPress developer with strong Elementor experience,
SEO knowledge, and familiarity with FastAPI for internal tooling.
"""


def test_full_overlap_scores_high():
    resume = "Built WordPress sites using Elementor. Strong SEO background. Built internal tools with FastAPI."
    result = keyword_overlap_score(resume, JD)
    assert result["score"] >= 60
    assert "wordpress" in result["matched"]
    assert "elementor" in result["matched"]


def test_no_overlap_scores_zero():
    resume = "Experienced painter and muralist with a background in oil and acrylic techniques."
    result = keyword_overlap_score(resume, JD)
    assert result["score"] == 0
    assert result["matched"] == []


def test_partial_overlap_between_bounds():
    resume = "Built WordPress sites for several small business clients."
    result = keyword_overlap_score(resume, JD)
    assert 0 < result["score"] < 100


def test_empty_jd_returns_zero_without_crashing():
    result = keyword_overlap_score("Some resume text.", "")
    assert result["score"] == 0
    assert result["matched"] == []
    assert result["missing"] == []


def test_rewording_toward_jd_vocabulary_increases_score():
    """The scenario at the heart of the bug report: a resume reworded to
    use the JD's own terms (without adding any new underlying skill)
    should score higher on this deterministic layer, even though the
    *set* of real skills hasn't changed."""
    vague_resume = "Built content management sites for clients and improved their search visibility."
    reworded_resume = "Built WordPress sites using Elementor and improved SEO for clients."
    vague_score = keyword_overlap_score(vague_resume, JD)["score"]
    reworded_score = keyword_overlap_score(reworded_resume, JD)["score"]
    assert reworded_score > vague_score


def test_british_american_spelling_does_not_lose_matches():
    """Regression test for a reported bug: tailoring reworded a bullet's
    British spelling ("generalisability") to American ("generalizability")
    — same word, zero fabrication — but the JD used the British spelling,
    so the literal match was silently lost, dropping the score after a
    legitimate tailoring pass. Common specifically for Indian JDs (British
    spelling) tailored by GPT-family models (American spelling default)."""
    jd = "Must ensure strong generalisability on unseen data through cross-validation."
    original = "Ensured generalisability on unseen data through cross-validation."
    tailored = "Ensured generalizability on unseen data through cross-validation."
    r_orig = keyword_overlap_score(original, jd)
    r_new = keyword_overlap_score(tailored, jd)
    assert r_orig["score"] == r_new["score"]
    assert "generalizability" in r_orig["matched"]
    assert "generalizability" in r_new["matched"]


def test_spelling_normalization_symmetric_both_directions():
    """Works whether the JD or the resume is the one using British
    spelling — the normalization is applied identically to both sides."""
    jd_british = "Strong background in colour theory and organisational design."
    resume_american = "Extensive experience in color theory and organizational design."
    result = keyword_overlap_score(resume_american, jd_british)
    assert "color" in result["matched"] or "colour" in result["matched"]
    assert result["score"] > 0
