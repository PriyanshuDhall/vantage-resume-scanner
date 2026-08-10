"""
resume_parser.py — turns messily-copy-pasted resume text into structured
data, and isolates the facts that must never be rewritten (names, org
names, titles, dates, degree names, GPA).

Three fixes earned from testing against a real resume, not a synthetic
one:

1. Wrapped bullets. A PDF-copy-paste wraps a long bullet across multiple
   lines with no bullet character on the continuation. Read naively,
   each continuation line looks like a brand-new entry with a nonsense
   title (a sentence fragment). `_join_wrapped_bullets` reunites these
   using "does the bullet already end in terminal punctuation" as the
   boundary signal — a bullet that doesn't yet end in . ! ? or a closing
   bracket is still open, and the next non-bulleted line is presumed to
   continue it.
2. Entries with no bullets (Education-style) have no bullet-driven
   boundary at all, so a second degree could silently vanish into the
   first entry's detail lines. Fixed by recognizing the
   "Title — Organization" dash-separator convention as its own new-entry
   signal, independent of bullets.
3. Category-labeled skills lines ("AI / GenAI: LangChain, FastAPI, ...")
   pollute the first skill with the label if split naively. Fixed by
   stripping a leading "Label: " prefix per line, then splitting on
   commas that are not inside parentheses, so "AWS (EC2, S3, IAM)" stays
   one skill instead of exploding into three.

The header (name + contact line) is always captured safely: it's simply
every line before the first recognized section heading, so this stays
correct even if a later heading fails to match.
"""

import re

SECTION_HEADING_RE = re.compile(
    r"^\s*(experience|work experience|professional experience|employment|"
    r"education|projects|personal projects|skills|technical skills|"
    r"certifications|summary|professional summary|objective|achievements|"
    r"awards|publications|leadership)\s*:?\s*$",
    re.I,
)

# PDF text-extraction frequently drops the line break between a section
# heading and its first entry (e.g. a two-column layout collapsed to one
# column loses the vertical gap): "EXPERIENCE Frontend Web Development
# Trainee -- MACS Training Centre" arrives as one line, not two. The
# heading-alone regex above never matches that, so the whole section gets
# silently swallowed into whatever section came before it. This fallback
# recognizes a heading word glued to the start of a line followed by
# Title-Case content, and splits the two apart. Deliberately conservative:
# only fires when the heading word is the very first token on the line
# (so a bulleted line like "- Experience with Git..." is excluded, since
# it starts with a bullet character, not the heading word) AND the
# following content starts with a capital letter or digit (so body prose
# like "Experience gained through freelance work..." — lowercase after
# the heading word — doesn't false-positive).
HEADING_GLUED_RE = re.compile(
    r"^\s*(experience|work experience|professional experience|employment|"
    r"education|projects|personal projects|skills|technical skills|"
    r"certifications|summary|professional summary|objective|achievements|"
    r"awards|publications|leadership)\s*:?\s+([A-Z0-9].*\S)\s*$",
    re.I,
)

BULLET_START_RE = re.compile(r"^\s*[\u2022\u25CF\u2023\u2043\-\*\u2013]\s+(.*)$")
TERMINAL_PUNCT_RE = re.compile(r"[.!?)\]\"”’]\s*$")
DASH_SEPARATOR_RE = re.compile(r"^\s*([^—\-\n]{2,80}?)\s+(?:--|—|-)\s+([^—\-\n]{2,80})\s*$")
PURE_DATE_LINE_RE = re.compile(
    r"^\s*((?:19|20)\d{2}|present|current)\s*(?:--|—|-)\s*"
    r"((?:19|20)\d{2}|present|current)\s*$",
    re.I,
)
YEAR_RANGE_RE = re.compile(
    r"((?:19|20)\d{2}|present|current)\s*(?:\([^)]*\))?\s*[-–—]{1,2}\s*"
    r"(?:[A-Za-z]{3,9}\.?\s*)?((?:19|20)\d{2}|present|current)",
    re.I,
)
SINGLE_YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")
GPA_RE = re.compile(r"\bGPA\b[:\s]*([0-9]\.\d{1,2})\s*(?:/\s*(?:4|10)(?:\.0)?)?", re.I)
LABEL_PREFIX_RE = re.compile(r"^\s*[\w /&+-]{2,30}:\s*")


def _split_skills_line(line: str):
    line = LABEL_PREFIX_RE.sub("", line, count=1)
    parts, depth, current = [], 0, []
    for ch in line:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        if ch == "," and depth == 0:
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
    if current:
        parts.append("".join(current).strip())
    return [p for p in parts if p]


def _find_sections(lines):
    """Returns (header_lines, {heading: [body_lines]}) preserving order."""
    header_lines = []
    sections = {}
    current = None
    for line in lines:
        m = SECTION_HEADING_RE.match(line)
        if m:
            current = m.group(1).strip().title()
            sections.setdefault(current, [])
            continue
        m_glued = HEADING_GLUED_RE.match(line)
        if m_glued:
            current = m_glued.group(1).strip().title()
            sections.setdefault(current, [])
            sections[current].append(m_glued.group(2))
            continue
        if current is None:
            if line.strip():
                header_lines.append(line.strip())
        else:
            sections[current].append(line)
    return header_lines, sections


SHORT_TITLE_WORD_LIMIT = 8

# A second PDF-extraction artifact: a job title glued by a literal tab
# character to its date range with no space around it
# ("...Centre\tSep 2024 - Feb 2025", "Intern \tJune2025-July 2025 (6
# Weeks)"). Tabs are rare in prose, so this is a low-risk, targeted
# signal — treat the part before the tab as the entry line and the part
# after as its dates.
GLUED_TITLE_DATE_RE = re.compile(
    r"^\s*([^\t\n]+?)\s*\t\s*(\(?[A-Za-z]{0,9}\.?\s*(?:19|20)\d{2}.*?(?:present|current|(?:19|20)\d{2})\)?[^\t\n]*)\s*$",
    re.I,
)


def _looks_like_project_subentry_title(bullet_content: str, next_line: str) -> bool:
    """Detects a second convention seen in real resumes: a short,
    title-like bullet line ("- House Price Prediction Model") directly
    followed by a tech-stack line ("- Python | Scikit-learn | Pandas |
    NumPy"). Read naively, both become bullets of whatever entry came
    before them — silently merging a second project into the first one.
    This heuristic recognizes the pair as a new entry instead: the first
    line is short, has no terminal punctuation, and contains no pipe
    itself; the very next line contains a pipe-delimited list (the
    unmistakable signature of a tech-stack line)."""
    if not bullet_content or TERMINAL_PUNCT_RE.search(bullet_content):
        return False
    if "|" in bullet_content:
        return False
    if len(bullet_content.split()) > SHORT_TITLE_WORD_LIMIT:
        return False
    if not next_line:
        return False
    next_content = next_line.strip()
    bm = BULLET_START_RE.match(next_content)
    if bm:
        next_content = bm.group(1)
    return "|" in next_content


def _join_wrapped_bullets(body_lines):
    """Collapses a bullet's wrapped continuation lines back into one
    logical bullet, using terminal punctuation as the "this bullet is
    done" signal. Also recognizes a title+tech-stack pair as a new entry
    (see _looks_like_project_subentry_title)."""
    lines = [l.rstrip() for l in body_lines if l.strip()]
    bullets = []
    open_bullet = None
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        m = BULLET_START_RE.match(line)
        content_for_glue_check = m.group(1).strip() if m else line.strip()
        glued = GLUED_TITLE_DATE_RE.match(content_for_glue_check)
        if glued:
            if open_bullet is not None:
                bullets.append(open_bullet.strip())
                open_bullet = None
            bullets.append(("__ENTRY__", glued.group(1).strip()))
            bullets.append(("__LINE__", glued.group(2).strip()))
            i += 1
            continue
        if m:
            content = m.group(1).strip()
            next_line = lines[i + 1] if i + 1 < n else None
            if _looks_like_project_subentry_title(content, next_line):
                if open_bullet is not None:
                    bullets.append(open_bullet.strip())
                    open_bullet = None
                next_content = next_line.strip()
                nm = BULLET_START_RE.match(next_content)
                stack = nm.group(1).strip() if nm else next_content
                bullets.append(("__ENTRY__", f"{content} - {stack}"))
                i += 2
                continue
            if open_bullet is not None:
                bullets.append(open_bullet.strip())
            open_bullet = content
            i += 1
            continue

        if PURE_DATE_LINE_RE.match(line.strip()):
            # "2024 -- Present" uses the same "--" separator as a Title --
            # Org line, but it's a date range, not a new entry — route it
            # as a plain line so the date-detection branch handles it.
            if open_bullet is not None:
                open_bullet = f"{open_bullet} {line.strip()}"
                if TERMINAL_PUNCT_RE.search(open_bullet):
                    bullets.append(open_bullet.strip())
                    open_bullet = None
            else:
                bullets.append(("__LINE__", line.strip()))
            i += 1
            continue

        if DASH_SEPARATOR_RE.match(line.strip()):
            # A new "Title — Org" style header line always closes any open bullet.
            if open_bullet is not None:
                bullets.append(open_bullet.strip())
                open_bullet = None
            bullets.append(("__ENTRY__", line.strip()))
            i += 1
            continue

        if open_bullet is not None:
            # Continuation of a wrapped bullet: it hasn't ended yet.
            open_bullet = f"{open_bullet} {line.strip()}"
            if TERMINAL_PUNCT_RE.search(open_bullet):
                bullets.append(open_bullet.strip())
                open_bullet = None
        else:
            bullets.append(("__LINE__", line.strip()))
        i += 1

    if open_bullet is not None:
        bullets.append(open_bullet.strip())

    return bullets


def _parse_experience_like(body_lines):
    """Parses Experience/Projects-style sections into entries with
    title, org, dates, and bullets, using the dash-separator convention
    to detect a new entry even when bullets are absent."""
    tokens = _join_wrapped_bullets(body_lines)
    entries = []
    current = None

    def push():
        if current is not None:
            entries.append(current)

    for tok in tokens:
        if isinstance(tok, tuple) and tok[0] == "__ENTRY__":
            push()
            title, org = "", ""
            m = DASH_SEPARATOR_RE.match(tok[1])
            if m:
                title, org = m.group(1).strip(), m.group(2).strip()
            else:
                # Couldn't cleanly split "Title -- Org" (e.g. the text
                # itself contains an internal hyphen like "Scikit-learn"
                # that trips the separator's no-dash guard) — better to
                # keep the raw text as the title than silently drop it.
                title = tok[1].strip()
            dates_m = YEAR_RANGE_RE.search(tok[1])
            current = {
                "title": title,
                "org": org,
                "dates": dates_m.group(0) if dates_m else "",
                "bullets": [],
            }
        elif isinstance(tok, tuple) and tok[0] == "__LINE__":
            line = tok[1]
            if current is None:
                dates_m = YEAR_RANGE_RE.search(line)
                current = {
                    "title": line if not dates_m else line.replace(dates_m.group(0), "").strip(" -–—"),
                    "org": "",
                    "dates": dates_m.group(0) if dates_m else "",
                    "bullets": [],
                }
            else:
                dates_m = YEAR_RANGE_RE.search(line)
                if dates_m and not current["dates"]:
                    current["dates"] = dates_m.group(0)
                elif not current["org"]:
                    current["org"] = line
                else:
                    current["bullets"].append(line)
        else:
            if current is None:
                current = {"title": "", "org": "", "dates": "", "bullets": []}
            current["bullets"].append(tok)

    push()
    return entries


def _parse_education(body_lines):
    entries = _parse_experience_like(body_lines)
    for e in entries:
        full_text = " ".join([e["title"], e["org"]] + e["bullets"])
        gpa_m = GPA_RE.search(full_text)
        e["gpa"] = gpa_m.group(1) if gpa_m else ""
    return entries


def _parse_skills(body_lines):
    skills = []
    seen = set()
    for line in body_lines:
        if not line.strip():
            continue
        for skill in _split_skills_line(line):
            key = skill.lower()
            if skill and key not in seen:
                seen.add(key)
                skills.append(skill)
    return skills


def parse_resume(resume_text: str) -> dict:
    """Parses raw resume text into structured, source-of-truth data.

    Returns:
        {
          "header_lines": [...],
          "sections": {
             "Experience": [{"title","org","dates","bullets":[...]}, ...],
             "Projects": [...],
             "Education": [{"title","org","dates","gpa","bullets":[...]}, ...],
             "Skills": ["Python", "FastAPI", ...],
             "<other heading>": ["raw line", ...],
          },
          "immutable_facts": [<every org/title/date/degree/gpa token>],
        }
    """
    text = (resume_text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")
    header_lines, raw_sections = _find_sections(lines)

    sections = {}
    immutable_facts = []

    for heading, body in raw_sections.items():
        h = heading.lower()
        if h in ("experience", "work experience", "professional experience", "employment"):
            entries = _parse_experience_like(body)
            sections["Experience"] = entries
            for e in entries:
                immutable_facts += [e["title"], e["org"], e["dates"]]
        elif h in ("projects", "personal projects"):
            entries = _parse_experience_like(body)
            sections["Projects"] = entries
            for e in entries:
                immutable_facts += [e["title"], e["org"], e["dates"]]
        elif h == "education":
            entries = _parse_education(body)
            sections["Education"] = entries
            for e in entries:
                immutable_facts += [e["title"], e["org"], e["dates"], e.get("gpa", "")]
        elif h in ("skills", "technical skills"):
            skills = _parse_skills(body)
            sections["Skills"] = skills
        else:
            clean_lines = [l.strip() for l in body if l.strip()]
            sections[heading] = clean_lines

    immutable_facts = [f for f in immutable_facts if f]

    return {
        "header_lines": header_lines,
        "sections": sections,
        "immutable_facts": immutable_facts,
    }
