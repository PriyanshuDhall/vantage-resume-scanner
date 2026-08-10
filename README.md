# Vantage — Score, Diagnose, Apply

Vantage is not a generic "paste resume, paste JD, get a score" tool. It has
one clear story: **score your fit → diagnose the real gaps → then either
generate a genuinely tailored, single-page resume, or tell you honestly
what to build/learn before you apply.** It never does both halves halfway,
and it never tailors a resume around a role you're not genuinely close to.

Built around a specific point of view: how hiring actually works for
freshers and early-career engineers in the Indian tech market — where ATS
parsers are more keyword-literal, CGPA/college tier get overused as
filters they shouldn't be, and projects matter more than the work history
most candidates don't have yet.

This is a **v2.0 ground-up rebuild** of the original app: same product
thesis, entirely new implementation — the full `vantage/` package, the
UI, and the test suite were rewritten from the design spec below with a
stronger fact-preservation architecture, a redesigned scanner-themed
interface, a production Docker image, and a broader test suite (36
passing tests).

## The flow

1. **Paste resume + job description → Run Compatibility Scan.** Or
   upload a resume PDF directly — `vantage/pdf_extract.py` pulls the
   plain text out server-side (`pypdf`, pure Python, no OCR) and drops
   it into the same textarea a paste would, so the analysis pipeline
   below is completely unaware of where the text came from. A scanned
   image PDF with no real text layer is detected and rejected with a
   clear message rather than silently handed through as an empty resume.
2. You get a **match score**, an **ATS Compatibility Score** (native,
   deterministic checks — not an LLM guess), and a **skill-category radar
   chart** (required vs. matched, by category, not just a flat tag list).
3. **The integrity gate decides what happens next** — not the user, not a
   toggle:
   - **Score ≥ 55, gap ≤ 6 missing skills → "Generate Tailored Resume."**
     Produces a real, single-page, format-preserved resume: same section
     order as your original, every company/title/date/degree/GPA
     untouched, only bullets and skills reprioritized and lightly
     reworded toward the JD. Preview it inline (styled as paper on the
     scan bed), then download as a PDF.
   - **Below threshold, or too many gaps at once → no resume is
     generated.** Instead: the specific gaps, an honest reason why
     generating a resume here would mean stretching thin content rather
     than genuinely repositioning real experience, and one concrete
     project idea with verified learning resources to close the gap
     first.

## Design & UI

The interface treats the resume/JD pair as two documents placed on a
**scan bed**: an ink-navy backdrop, a warm brass scan-light accent, and a
literal "paper" card for the resume preview. A scanline sweep plays while
the fit engine runs; the match score reveals as an animated dial; the
category breakdown renders as a genuine radar/oscilloscope-style SVG
rather than a bar chart, because a flat list treats "missing one Docker
mention" the same as "missing an entire cloud/DevOps category" — the
radar makes the *breadth* of a gap visible at a glance. Typography pairs
Fraunces (display) with Inter (UI text) and IBM Plex Mono (data readouts,
JSON extraction panel, ATS checklist) — the mono face does double duty as
the "scanner terminal" register for anything measured or extracted.

## Architecture: fact-preservation enforced in code, not just prompted

Prompt instructions like "never fabricate" are necessary but not
sufficient — models still drift. So the architecture makes fabrication
structurally hard, not just discouraged:

- **Company names, job titles, dates, degree names, and GPA never pass
  through the model at all.** `vantage/resume_parser.py` extracts them
  and threads them to the final PDF entirely in Python.
- **Every rewritten bullet must carry a `source_index`** pointing at a
  real original bullet it was shown. No index → dropped. Out-of-range
  index → dropped. (`vantage/resume_tailor.py`)
- **Every returned skill must case-insensitively match** a skill that was
  actually in the original Skills section. Anything else → dropped.
- **Smuggled numbers are rejected.** If a rewrite introduces a
  digit/metric that wasn't in the original bullet (e.g. adding "serving
  1M users"), the rewrite is thrown out and the original text is used
  instead.
- **The professional summary — the one free-text field — gets its own
  guardrail.** `vantage/fabrication_check.py` builds a whitelist of every
  proper-noun run and 4-digit year in the *entire* original resume; any
  generated summary containing something outside that whitelist is
  rejected and reverted to the real original text. The UI shows the
  banner: *"Generated content included information not in your original
  resume — please review before downloading."*
- **If the OpenAI call fails outright** (rate limit, outage, bad key),
  tailoring falls back to the original, untouched content rather than
  crashing or guessing.

## The parser: built for messily-copy-pasted resumes, not synthetic ones

`vantage/resume_parser.py` handles three real-world failure modes
directly:

1. **Wrapped bullet lines.** PDF-copy-pasted resumes wrap a bullet across
   multiple lines with no bullet character on the continuation.
   `_join_wrapped_bullets` reunites these using "does the bullet already
   end in terminal punctuation" as the boundary signal.
2. **A second entry with no bullets at all** (Education-style) has no
   bullet-driven boundary. Fixed by recognizing the "Title — Organization"
   dash-separator convention as its own new-entry signal — including the
   common `--` (double-hyphen) convention from plain-text paste, which is
   carefully distinguished from a `2022 -- 2024` date-range line so dates
   don't get misread as new entries.
3. **Category-labeled skills lines** (`"AI / GenAI: LangChain, ..."`)
   get a leading `"Label: "` prefix stripped per line, then split on
   commas that aren't inside parentheses, so `"AWS (EC2, S3, IAM)"`
   stays one skill.

The header (name/contact) is always captured safely — it's just
everything before the first recognized heading.

## Project Structure

```
vantage-app/
├── app.py                       # Routes: analyze, integrity gate, tailor, PDF export
├── vantage/
│   ├── ats_audit.py             # Native ATS compatibility checks (11 weighted checks)
│   ├── fit_engine.py            # Opinionated OpenAI prompt (fresher/Indian-market POV)
│   ├── keyword_match.py         # Deterministic JD keyword-overlap scoring
│   ├── radar.py                 # Skill-category radar chart data shaping
│   ├── integrity_gate.py        # Pure decision function: tailor or suggest?
│   ├── resume_parser.py         # Parses resume into sections; isolates immutable facts
│   ├── pdf_extract.py           # PDF-upload text extraction (pypdf, no OCR)
│   ├── fabrication_check.py     # Whitelist-based summary fact-checking
│   ├── resume_tailor.py         # LLM rewrite + fabrication-guardrail validation
│   ├── page_fit.py              # Single-page estimation + relevance-based trimming
│   ├── resume_export.py         # Clean, single-page PDF renderer (fpdf2)
│   └── rate_limit.py            # Hand-rolled fixed-window rate limiter
├── templates/index.html
├── static/
│   ├── style.css                # Scanner-themed UI design system
│   └── script.js                # Vanilla JS orchestration, no framework
├── tests/                       # 36 pytest tests, all pure-logic / mocked
├── Dockerfile                   # gunicorn, non-root user, healthcheck
└── requirements.txt
```

## Setup & Run

```bash
cd vantage-app
python3 -m venv venv
source venv/bin/activate       # Windows: venv\Scripts\activate
pip install -r requirements.txt
export OPENAI_API_KEY="sk-..."  # Windows PowerShell: $env:OPENAI_API_KEY="sk-..."
python app.py
```
Open **http://127.0.0.1:5000**

## Docker (single command)

```bash
docker build -t vantage .
docker run -p 5000:5000 -e OPENAI_API_KEY="sk-..." vantage
```
Runs under `gunicorn` (2 workers) as a non-root user, with a built-in
container healthcheck against `/api/health`.

## Running tests

```bash
pip install -r requirements-dev.txt
OPENAI_API_KEY="sk-test-dummy" python -m pytest tests/ -v
```
36 tests, all pure-logic and mocked-model — ATS audit, integrity gate,
radar dataset shaping, resume parsing (including the wrapped-bullet and
dash-separator edge cases), the fabrication guardrails, page-fit
trimming, and the rate limiter. No live API calls are made during the
test suite.

## Environment variables

| Variable | Required | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | Yes | Used by `/analyze` and `/tailor-resume` |
| `VANTAGE_MODEL` | No | Overrides the default `gpt-4o-mini` model |

## Known limitations (worth volunteering in an interview)

- **The fabrication-check whitelist is heuristic** (capitalized-word runs
  + 4-digit years), not true named-entity recognition — deliberately
  conservative (reverts on any doubt) rather than permissive.
- **fpdf2's Unicode handling**: common punctuation is normalized to ASCII
  before rendering; a resume with heavy non-Latin script content isn't
  supported without switching to a Unicode-embedded font.
- **Page-fit estimation is a line-count heuristic**, not an actual PDF
  layout pass — calibrated conservatively, but not pixel-exact.
- **Rate limiter state is per-process** — fine for one instance, not for
  a multi-worker production deployment without moving it to Redis. (The
  Dockerfile runs 2 gunicorn workers by default; tighten to 1 worker if
  strict per-key limits matter more than throughput, or swap in a
  Redis-backed limiter.)
- **Section/entry parsing is heuristic-based** on plain pasted text (no
  real document structure) — verified against realistic messily
  copy-pasted resumes (wrapped bullets, multi-entry Education,
  category-labeled skills, `--` date separators), but an unusually
  formatted resume could still parse imperfectly.

## How to talk about each feature in an interview

- **Integrity gate**: "The gate is a pure function, re-checked
  server-side on the tailor endpoint itself, not just in the UI — so a
  request that bypasses the frontend still can't skip it."
- **Fact preservation**: "Company names, titles, dates, and GPA never
  pass through the model at all. Bullets are validated against a
  source_index into the real original content, with a second guardrail
  that rejects any rewrite smuggling in a number that wasn't in the
  original bullet."
- **ATS score**: "Deliberately plain Python regex/heuristic checks
  instead of another LLM call, because ATS rejection is structural, not
  a judgment call."
- **Single-page enforcement**: "A calibrated line-count estimator drives
  iterative trimming by relevance score, with an honest warning — not a
  false guarantee — if it still doesn't fit."
- **PDF choice**: "fpdf2 over WeasyPrint/ReportLab specifically to avoid
  system dependencies, which matters for keeping the Docker image small
  and the deployment simple."
