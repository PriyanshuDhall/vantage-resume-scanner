"""
ats_audit.py — deterministic ATS-compatibility checks.

No LLM call here on purpose: "is there an email address in this text" is
a regex question, not a judgment call. Keeping it native makes the score
reproducible, fast, free, and fully explainable check-by-check — every
finding traces to one function the candidate can read themselves.
"""

import re

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
PHONE_RE = re.compile(r"(\+?\d{1,3}[\s-]?)?\(?\d{3,5}\)?[\s-]?\d{3,4}[\s-]?\d{3,4}")
LINKEDIN_RE = re.compile(r"linkedin\.com/in/[\w-]+", re.I)
GITHUB_RE = re.compile(r"github\.com/[\w-]+", re.I)
URL_RE = re.compile(r"https?://\S+|www\.\S+")

STANDARD_HEADINGS = [
    "experience", "work experience", "professional experience",
    "education", "projects", "skills", "technical skills",
    "certifications", "summary", "objective", "achievements",
]

NONSTANDARD_HEADING_HINTS = [
    "my journey", "what i bring", "a bit about me", "career snapshot",
]

BULLET_CHARS = re.compile(r"^[\u2022\u25CF\u2023\u2043\-\*\u2013]\s+", re.M)

GRAPHIC_HINTS = re.compile(
    r"\b(chart|graph|icon rating|skill bar|progress bar|photo attached|headshot)\b",
    re.I,
)

ACTION_VERBS = {
    "built", "led", "designed", "developed", "implemented", "shipped",
    "launched", "optimized", "automated", "reduced", "increased",
    "improved", "created", "architected", "deployed", "migrated",
    "debugged", "refactored", "mentored", "coordinated", "delivered",
    "engineered", "integrated", "scaled", "tested", "analyzed",
}

QUANTIFIED_RE = re.compile(r"\b\d+(\.\d+)?%|\b\d{2,}(x|\+)?\b|\$\d")


def _check(label, passed, detail, weight):
    return {"label": label, "passed": bool(passed), "detail": detail, "weight": weight}


def run_ats_audit(resume_text: str) -> dict:
    """Runs a fixed battery of structural checks and returns a 0-100
    score plus the individual pass/fail findings behind it."""
    text = resume_text or ""
    lower = text.lower()
    checks = []

    has_email = bool(EMAIL_RE.search(text))
    checks.append(_check(
        "Email address present",
        has_email,
        "Found a parseable email address." if has_email
        else "No email address detected — ATS systems and recruiters both need this in plain text.",
        10,
    ))

    has_phone = bool(PHONE_RE.search(text))
    checks.append(_check(
        "Phone number present",
        has_phone,
        "Found a parseable phone number." if has_phone
        else "No phone number detected in a standard format.",
        6,
    ))

    has_link = bool(LINKEDIN_RE.search(text) or GITHUB_RE.search(text) or URL_RE.search(text))
    checks.append(_check(
        "Professional link present",
        has_link,
        "Found a LinkedIn, GitHub, or portfolio link." if has_link
        else "No LinkedIn/GitHub/portfolio link detected — add one as plain text, not an icon.",
        6,
    ))

    heading_hits = [h for h in STANDARD_HEADINGS if h in lower]
    has_standard_headings = len(heading_hits) >= 3
    checks.append(_check(
        "Standard section headings",
        has_standard_headings,
        f"Recognized {len(heading_hits)} standard headings ({', '.join(heading_hits[:5])})."
        if heading_hits else "Couldn't recognize standard section headings — ATS parsers map content by heading text.",
        14,
    ))

    nonstandard_hits = [h for h in NONSTANDARD_HEADING_HINTS if h in lower]
    checks.append(_check(
        "No creative section headings",
        len(nonstandard_hits) == 0,
        "No creative/ambiguous headings found."
        if not nonstandard_hits else f"Found creative heading(s) like \"{nonstandard_hits[0]}\" — ATS parsers key off literal words like \"Experience\".",
        6,
    ))

    bullet_matches = BULLET_CHARS.findall(text)
    has_consistent_bullets = len(bullet_matches) >= 3
    checks.append(_check(
        "Consistent bullet formatting",
        has_consistent_bullets,
        f"Found {len(bullet_matches)} bulleted lines with consistent markers."
        if has_consistent_bullets else "Few or inconsistent bullet markers — mixed symbols can break ATS line-parsing.",
        8,
    ))

    graphic_hits = GRAPHIC_HINTS.findall(lower)
    checks.append(_check(
        "No graphics-only elements",
        len(graphic_hits) == 0,
        "No mentions of skill bars, charts, or embedded graphics."
        if not graphic_hits else "Mentions of visual skill ratings / charts — most ATS parsers can't read these at all.",
        8,
    ))

    words = re.findall(r"\b\w+\b", text)
    word_count = len(words)
    length_ok = 250 <= word_count <= 900
    checks.append(_check(
        "Appropriate length",
        length_ok,
        f"{word_count} words — within the one-page sweet spot."
        if length_ok else f"{word_count} words — {'too sparse to parse meaningfully' if word_count < 250 else 'likely spills past one page'}.",
        8,
    ))

    verb_hits = sum(1 for w in words if w.lower() in ACTION_VERBS)
    verbs_ok = verb_hits >= 4
    checks.append(_check(
        "Bullets lead with action verbs",
        verbs_ok,
        f"Found {verb_hits} strong action verbs opening bullet points."
        if verbs_ok else f"Only {verb_hits} action verbs found — bullets should start with what you did, not \"Responsible for\".",
        10,
    ))

    quant_hits = len(QUANTIFIED_RE.findall(text))
    quant_ok = quant_hits >= 2
    checks.append(_check(
        "Quantified impact",
        quant_ok,
        f"Found {quant_hits} quantified results (%, counts, metrics)."
        if quant_ok else "Few or no numbers — quantify impact where you honestly can (%, counts, time saved).",
        12,
    ))

    section_lines = [l for l in text.split("\n") if l.strip()]
    multi_col_hint = any(re.search(r"\S {4,}\S", l) for l in section_lines[:40])
    checks.append(_check(
        "Single-column layout",
        not multi_col_hint,
        "No wide mid-line gaps suggesting multi-column layout."
        if not multi_col_hint else "Detected wide gaps mid-line — often a sign of a multi-column layout, which most ATS parsers read out of order.",
        12,
    ))

    total_weight = sum(c["weight"] for c in checks)
    earned = sum(c["weight"] for c in checks if c["passed"])
    score = round((earned / total_weight) * 100) if total_weight else 0

    return {
        "score": score,
        "checks": checks,
        "word_count": word_count,
        "passed": sum(1 for c in checks if c["passed"]),
        "total": len(checks),
    }
