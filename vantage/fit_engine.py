"""
fit_engine.py — the one opinionated LLM call that scores fit, blended
with a deterministic keyword-overlap layer.

Point of view baked into the prompt: this is scoring for freshers and
early-career engineers in the Indian tech market specifically — ATS
parsers there skew more keyword-literal, CGPA/college tier get used as
filters more aggressively than they should be, and projects are weighted
like work history because most candidates genuinely don't have work
history yet. A generic "rate this resume 1-10" prompt doesn't carry any
of that context, so it isn't used here.

Why match_score is a BLEND, not a raw LLM number (added after a real bug
report — see root-cause note in keyword_match.py): a single holistic LLM
judgment call is coarse. Two resumes that differ only in wording — not in
which skills are actually present — can easily get the same rounded
integer back, because the model is reasoning about overall fit, not
diffing text. That's a real problem specifically for the tailor flow:
tailoring is deliberately forbidden from inventing new skills or
experience (see resume_tailor.py), so a before/after comparison can only
ever move the score by however much closer the *wording* now sits to the
JD's own language — and a holistic LLM score alone often doesn't reward
that.

`vantage/keyword_match.py` is a small, deterministic, TF-weighted
literal-keyword-overlap scorer with the opposite failure mode: blind to
synonyms/paraphrase, but exquisitely sensitive to whether JD terms
literally appear in the resume — exactly the signal that moves after a
real tailoring pass. Blending the two (70% LLM judgment, 30% keyword
overlap) means real content changes are guaranteed to move the number,
and the full breakdown (`score_breakdown`) is returned so the two
components stay independently inspectable instead of hidden inside one
opaque figure.

The model is asked for strict JSON and nothing else. Response is
defensively parsed: fenced code blocks are stripped, and any field the
model omits gets a safe default rather than crashing the caller.
"""

import json
import logging
import os
import re

from openai import OpenAI

from .keyword_match import keyword_overlap_score

MODEL = os.environ.get("VANTAGE_MODEL", "gpt-4o-mini")
LLM_WEIGHT = 0.70
KEYWORD_WEIGHT = 0.30

log = logging.getLogger("vantage.fit_engine")

_client = None


def _get_client():
    global _client
    if _client is None:
        _client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
    return _client


SYSTEM_PROMPT = """You are a hiring-fit analyst specialized in early-career \
tech hiring in the Indian market. You evaluate a candidate resume against a \
job description with these principles:

- Freshers and early-career candidates are judged primarily on projects and \
demonstrated skills, not years of employment they don't have yet.
- ATS keyword literalism matters: if the JD says "React Native" and the \
resume only says "mobile development", treat that as a real gap, not a \
close-enough match.
- CGPA and college tier should NOT be weighted heavily unless the JD \
explicitly filters on them.
- Be honest about weak fits. A false "good fit" wastes the candidate's time \
in an interview that will expose the gap.

Return ONLY strict JSON, no prose, no markdown fences, matching exactly \
this shape:
{
  "match_score": <integer 0-100>,
  "role_title": "<short role title from the JD>",
  "summary": "<2-3 sentence honest assessment>",
  "matched_skills": ["<skill>", ...],
  "missing_skills": ["<skill>", ...],
  "category_scores": {
    "Languages & Frameworks": {"required": <int>, "matched": <int>},
    "Cloud & DevOps": {"required": <int>, "matched": <int>},
    "Data & AI/ML": {"required": <int>, "matched": <int>},
    "Tools & Practices": {"required": <int>, "matched": <int>},
    "Domain / Soft Skills": {"required": <int>, "matched": <int>}
  },
  "project_gap": <true|false, true if a project could meaningfully close the gap>,
  "project_idea": "<one concrete project idea if project_gap is true, else "">",
  "project_idea_keywords": ["<keyword>", ...]
}"""


def _extract_json(raw: str) -> dict:
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.M).strip()
    return json.loads(raw)


def _safe_defaults(data: dict) -> dict:
    data.setdefault("match_score", 0)
    data.setdefault("role_title", "")
    data.setdefault("summary", "")
    data.setdefault("matched_skills", [])
    data.setdefault("missing_skills", [])
    data.setdefault("category_scores", {})
    data.setdefault("project_gap", False)
    data.setdefault("project_idea", "")
    data.setdefault("project_idea_keywords", [])
    try:
        data["match_score"] = max(0, min(100, int(round(float(data["match_score"])))))
    except (TypeError, ValueError):
        data["match_score"] = 0
    return data


def analyze_fit(resume: str, job_description: str, request_id: str = "-") -> dict:
    """Calls the model once, blends its holistic judgment with a
    deterministic keyword-overlap score, and returns a normalized fit
    result dict with both components broken out.

    Raises on hard failure — the caller (app.py) is responsible for
    turning that into a 502, since there is no honest offline fallback
    for a genuinely opinionated relevance judgment. `request_id` is
    logged alongside the resume/JD fingerprints purely so two separate
    scoring calls are independently traceable (see the fabrication /
    "identical score" bug write-up in keyword_match.py)."""
    client = _get_client()
    response = client.chat.completions.create(
        model=MODEL,
        temperature=0.2,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": (
                f"RESUME:\n{resume}\n\n---\n\nJOB DESCRIPTION:\n{job_description}"
            )},
        ],
    )
    raw = response.choices[0].message.content or "{}"
    data = _extract_json(raw)
    data = _safe_defaults(data)

    llm_score = data["match_score"]
    kw_result = keyword_overlap_score(resume, job_description)
    blended = round(LLM_WEIGHT * llm_score + KEYWORD_WEIGHT * kw_result["score"])
    blended = max(0, min(100, blended))

    log.info(
        "req=%s llm_score=%s keyword_score=%s blended_score=%s "
        "resume_chars=%s jd_chars=%s matched_kw=%s missing_kw=%s",
        request_id, llm_score, kw_result["score"], blended,
        len(resume), len(job_description),
        len(kw_result["matched"]), len(kw_result["missing"]),
    )

    data["match_score"] = blended
    data["score_breakdown"] = {
        "llm_judgment": llm_score,
        "keyword_overlap": kw_result["score"],
        "blended": blended,
        "weights": {"llm_judgment": LLM_WEIGHT, "keyword_overlap": KEYWORD_WEIGHT},
    }
    data["keyword_matched"] = kw_result["matched"]
    data["keyword_missing"] = kw_result["missing"]
    return data
