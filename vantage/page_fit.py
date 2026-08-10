"""
page_fit.py — single-page enforcement via a calibrated line-count
estimate, not an actual PDF layout pass.

Fresher resumes in Indian tech hiring are expected to fit one page; a
second page reads as padding rather than depth. This estimates line
count against a calibrated character/line budget and, if over, trims the
lowest-relevance entry's last bullet iteratively until it fits — never
below one bullet per entry. If it still doesn't fit, this returns an
honest warning rather than silently shipping something that spills onto
page two: no layout tool actually knows it fits without a real render,
so this doesn't pretend to.
"""

CHARS_PER_LINE = 95
MAX_LINES = 46          # calibrated to a single US-Letter page at 10.5pt
MIN_BULLETS_PER_ENTRY = 1


def _estimate_lines(tailored: dict) -> int:
    lines = 0
    lines += max(1, len(tailored.get("header_lines", [])))
    lines += 1  # spacer

    summary = tailored.get("sections", {}).get("Summary", "")
    if summary:
        lines += max(1, -(-len(summary) // CHARS_PER_LINE)) + 1

    for section_name in ("Experience", "Projects"):
        entries = tailored.get("sections", {}).get(section_name, [])
        if not entries:
            continue
        lines += 1  # heading
        for entry in entries:
            lines += 1  # title/org/dates line
            for b in entry.get("bullets", []):
                text = b.get("text", "")
                lines += max(1, -(-len(text) // CHARS_PER_LINE))

    education = tailored.get("sections", {}).get("Education", [])
    if education:
        lines += 1 + len(education)

    skills = tailored.get("sections", {}).get("Skills", [])
    if skills:
        skills_text = ", ".join(skills)
        lines += 1 + max(1, -(-len(skills_text) // CHARS_PER_LINE))

    # Any other section (Certifications, Achievements, etc.) — must be
    # counted here too now that resume_tailor.py carries these through
    # instead of dropping them, or the one-page estimate would silently
    # under-count real content and wrongly claim a page fits when it
    # doesn't.
    known_sections = {"Experience", "Projects", "Education", "Skills", "Summary"}
    for key, value in tailored.get("sections", {}).items():
        if key in known_sections or not isinstance(value, list) or not value:
            continue
        lines += 1  # heading
        for line in value:
            lines += max(1, -(-len(str(line)) // CHARS_PER_LINE))

    return lines


def _relevance_score(bullet: dict) -> float:
    """Lower score = lower relevance = trimmed first.
    Reworded bullets (the model chose to touch them for this JD) rank
    above kept ones; within a tier, shorter/less-specific bullets rank
    lower via a simple keyword-density proxy."""
    base = 1.0 if bullet.get("status") == "reworded" else 0.5
    length_bonus = min(len(bullet.get("text", "")) / 200.0, 0.4)
    return base + length_bonus


def trim_to_fit(tailored: dict):
    """Returns (trimmed_dict, fits: bool, warning: str|None).
    Mutates a deep-enough copy; never trims below MIN_BULLETS_PER_ENTRY
    bullets in any entry."""
    import copy
    trimmed = copy.deepcopy(tailored)

    guard = 0
    while _estimate_lines(trimmed) > MAX_LINES and guard < 40:
        guard += 1
        candidates = []
        for section_name in ("Experience", "Projects"):
            for entry in trimmed.get("sections", {}).get(section_name, []):
                if len(entry.get("bullets", [])) > MIN_BULLETS_PER_ENTRY:
                    last = entry["bullets"][-1]
                    candidates.append((_relevance_score(last), section_name, entry))
        if not candidates:
            break
        candidates.sort(key=lambda c: c[0])
        _, _, entry_to_trim = candidates[0]
        entry_to_trim["bullets"].pop()

    fits = _estimate_lines(trimmed) <= MAX_LINES
    warning = None if fits else (
        "This resume still runs long even after trimming the lowest-relevance "
        "bullets — consider shortening a role description manually before "
        "downloading, since a second page isn't enforced here."
    )
    return trimmed, fits, warning
