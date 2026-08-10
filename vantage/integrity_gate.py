"""
integrity_gate.py — the one decision Vantage makes without asking an LLM.

A pure function, no network calls, no state: given a match score and the
list of missing skills, decide whether generating a tailored resume would
be a genuine repositioning of real experience, or just dressing up the
wrong candidate for the role. That distinction can't be talked into
passing by clever prompting because there's no prompt involved at all —
and because it's pure, it's trivially re-run server-side on the tailor
endpoint itself, so the UI can't be bypassed by calling the API directly.
"""

SUFFICIENCY_THRESHOLD = 55
HARD_GAP_COUNT = 6  # too many missing skills overrides a borderline score


def evaluate_sufficiency(match_score, missing_skills) -> dict:
    """Returns {sufficient, score, threshold, reason, gap_count}."""
    try:
        score = float(match_score or 0)
    except (TypeError, ValueError):
        score = 0.0

    gaps = missing_skills or []
    gap_count = len(gaps)

    if score < SUFFICIENCY_THRESHOLD:
        reason = (
            f"Match score is {score:.0f}, below the {SUFFICIENCY_THRESHOLD} "
            "threshold for a genuine tailor. Stretching this content to fit "
            "the role would misrepresent it rather than reposition it."
        )
        sufficient = False
    elif gap_count > HARD_GAP_COUNT:
        reason = (
            f"Score is {score:.0f}, but {gap_count} required skills are "
            "missing entirely — too broad a gap for wording changes to close "
            "honestly."
        )
        sufficient = False
    else:
        reason = (
            f"Match score is {score:.0f}, at or above the {SUFFICIENCY_THRESHOLD} "
            "threshold, with a closeable gap. Tailoring here means "
            "reprioritizing real experience, not inventing it."
        )
        sufficient = True

    return {
        "sufficient": sufficient,
        "score": score,
        "threshold": SUFFICIENCY_THRESHOLD,
        "gap_count": gap_count,
        "reason": reason,
    }
