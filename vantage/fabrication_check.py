"""
fabrication_check.py — the guardrail for the one field that isn't
index-validated by construction.

Bullets and skills are already grounded structurally (see resume_tailor.py:
every bullet must carry a source_index into a real original bullet, every
skill must match one that was actually present). The professional summary
has no such structure to lean on — it's free text — so it was only
grounded by prompt instruction, and prompt instructions alone weren't
enough: testing surfaced a generated summary that invented a fabricated
"Generative AI Intern — Unique Training Solutions" line that traced back
to nothing in the source resume.

The fix: build a whitelist of every proper-noun run and 4-digit year in
the *entire* original resume, then require every proper-noun run and year
in the generated summary to appear in that whitelist. Anything outside it
reverts the whole summary to the real original text rather than trying to
"fix" the sentence — a rejected summary is safe; a partially-trusted one
is not.

Known limitation, stated plainly: the whitelist is heuristic
(capitalized-word runs + 4-digit years), not true named-entity
recognition. It can occasionally under- or over-collect on unusual
formatting. It is deliberately conservative — it reverts on any doubt
rather than trying to be permissive.
"""

import re

PROPER_NOUN_RUN_RE = re.compile(r"\b([A-Z][a-zA-Z0-9&.+#-]*(?:\s+[A-Z][a-zA-Z0-9&.+#-]*)*)\b")
YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")

# Common sentence-starters and generic capitalized words that are not
# proper nouns and shouldn't force a whitelist match.
COMMON_WORDS = {
    "I", "The", "A", "An", "In", "On", "At", "With", "For", "And", "Or",
    "But", "As", "By", "To", "Of", "From", "This", "That", "It", "Is",
    "Was", "Are", "Were", "Built", "Led", "Developed", "Designed",
    "Implemented", "Created", "Experienced", "Skilled", "Strong",
    "Proven", "Results-driven", "Detail-oriented", "January", "February",
    "March", "April", "May", "June", "July", "August", "September",
    "October", "November", "December",
}


def build_whitelist(resume_text: str) -> set:
    text = resume_text or ""
    whitelist = set()
    for m in PROPER_NOUN_RUN_RE.finditer(text):
        phrase = m.group(1).strip()
        if phrase and phrase not in COMMON_WORDS:
            whitelist.add(phrase)
            for word in phrase.split():
                whitelist.add(word)
    whitelist |= set(m.group(0) for m in YEAR_RE.finditer(text))
    return whitelist


def check_summary(summary_text: str, original_resume_text: str):
    """Returns (is_clean: bool, flagged: list[str])."""
    if not summary_text or not summary_text.strip():
        return True, []

    whitelist = build_whitelist(original_resume_text)
    flagged = []

    for m in PROPER_NOUN_RUN_RE.finditer(summary_text):
        phrase = m.group(1).strip()
        if not phrase or phrase in COMMON_WORDS:
            continue
        if phrase in whitelist:
            continue
        # Allow if every individual word of the phrase is separately whitelisted
        # (handles reordering like "Vantage-based" or partial phrase reuse).
        words = phrase.split()
        if words and all(w in whitelist for w in words):
            continue
        flagged.append(phrase)

    for y in YEAR_RE.finditer(summary_text):
        year = y.group(0)
        if year not in whitelist:
            flagged.append(year)

    return (len(flagged) == 0), flagged
