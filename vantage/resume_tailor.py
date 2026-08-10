"""
resume_tailor.py — LLM-assisted rewrite, fact-preservation enforced in
code rather than trusted to the prompt.

The architecture, not just the wording, makes fabrication structurally
hard:

- Company names, job titles, dates, degree names, and GPA are extracted
  by resume_parser.py and never shown to the model at all — they're
  threaded through to the final output entirely in Python. The model
  only ever sees bullet text and skill names to rewrite.
- Every rewritten bullet the model returns must carry a source_index
  pointing at a real original bullet it was shown. No index -> dropped.
  Out-of-range index -> dropped.
- Every returned skill must case-insensitively match a skill that was
  actually in the original Skills section. Anything else -> dropped.
- Even a legitimately-sourced bullet is checked for smuggled-in numbers:
  if a rewrite introduces a digit/metric that wasn't in the original
  bullet text (e.g. adding "serving 1M users" to a bullet that never
  mentioned a number), the rewrite is rejected and the original text is
  used instead.
- NO-REGRESSION GUARDRAIL (added after a reported bug: a tailored resume
  scored LOWER than the original against the same JD). The model was
  free to swap an already-JD-matching word for an unrelated synonym while
  "polishing" a bullet ("measure" -> "assess", "hands-on" -> "practical")
  with nothing checking whether that swap helped or hurt literal JD
  alignment — it could go either way, and sometimes it went backwards.
  Every candidate rewrite is now scored against the JD with
  keyword_match.keyword_overlap_score() and compared to the original
  bullet's own score for the same JD. A rewrite is only accepted if it
  scores >= the original — strictly worse rewrites are rejected and the
  original bullet is kept verbatim. This makes "the tailored resume
  can't literally score worse than the original" a structural guarantee
  at the bullet level, not a hope.
- If the model call fails outright (rate limit, outage, bad key), this
  falls back to the original, untouched content rather than crashing or
  guessing — a tailor that silently does nothing is safe; a tailor that
  guesses is not.
"""

import json
import os
import re

from openai import OpenAI

from .resume_parser import parse_resume
from .fabrication_check import check_summary
from .keyword_match import keyword_overlap_score

MODEL = os.environ.get("VANTAGE_MODEL", "gpt-4o-mini")

_client = None


def _get_client():
    global _client
    if _client is None:
        _client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))
    return _client


DIGIT_RE = re.compile(r"\d[\d,.]*%?")


SYSTEM_PROMPT = """You make MINIMAL, surgical edits to resume bullets and \
pick relevant skills to match a job description, for a fresher/early-career \
candidate in the Indian tech market. This is keyword alignment, not a \
rewrite. Rules:

- You will be given a numbered list of ORIGINAL BULLETS (with index numbers) \
and an ORIGINAL SKILLS list. You may ONLY rewrite bullets that exist in the \
numbered list, and you may ONLY select skills that exist in the given list.
- PREFER LEAVING A BULLET UNCHANGED. Only touch a bullet if doing so lets \
you work in a specific term or phrase from the job description that is \
genuinely, truthfully already implied by that bullet's content. If a \
bullet has nothing relevant to add, return it exactly as given (or don't \
include it in your response at all — untouched bullets are kept \
automatically).
- Do NOT swap a word that already matches the job description's language \
for a synonym, even if the synonym sounds more polished. E.g. if the \
original bullet already says "measure" and the JD also says "measure", \
do not change it to "assess" — that trades a real keyword match for \
nothing. Only change wording when the new wording adds JD alignment that \
wasn't there before.
- Never invent a metric, number, or percentage that isn't already present in \
that specific original bullet. Inventing facts is not allowed.
- Do not mention companies, degrees, or job titles — those are handled \
separately and are not shown to you.
- Write a short professional summary (2-3 sentences) using ONLY facts \
present in the bullets and skills you were given.

Return ONLY strict JSON, no prose, no fences, matching:
{
  "bullets": [{"source_index": <int>, "rewritten": "<text>"}, ...],
  "skills": ["<skill from the given list>", ...],
  "summary": "<2-3 sentence summary>"
}"""


def _extract_json(raw: str) -> dict:
    raw = raw.strip()
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.M).strip()
    return json.loads(raw)


def _collect_all_bullets(sections: dict):
    """Flattens every bullet across Experience/Projects into one indexed
    list, remembering which (section, entry) each came from."""
    flat = []
    for section_name in ("Experience", "Projects"):
        entries = sections.get(section_name, [])
        for entry_idx, entry in enumerate(entries):
            for bullet_idx, bullet in enumerate(entry.get("bullets", [])):
                flat.append({
                    "index": len(flat),
                    "section": section_name,
                    "entry_idx": entry_idx,
                    "bullet_idx": bullet_idx,
                    "text": bullet,
                })
    return flat


def _has_smuggled_numbers(original: str, rewritten: str) -> bool:
    orig_nums = set(DIGIT_RE.findall(original or ""))
    new_nums = set(DIGIT_RE.findall(rewritten or ""))
    return bool(new_nums - orig_nums)


def _call_model(flat_bullets, skills, resume, job_description):
    client = _get_client()
    bullet_list_str = "\n".join(f"[{b['index']}] {b['text']}" for b in flat_bullets)
    skills_str = ", ".join(skills)
    response = client.chat.completions.create(
        model=MODEL,
        temperature=0.3,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": (
                f"JOB DESCRIPTION:\n{job_description}\n\n"
                f"ORIGINAL BULLETS:\n{bullet_list_str}\n\n"
                f"ORIGINAL SKILLS:\n{skills_str}"
            )},
        ],
    )
    raw = response.choices[0].message.content or "{}"
    return _extract_json(raw)


def _sections_to_plain_text(header_lines, sections) -> str:
    """Serializes merged tailored sections back to plain text, purely so
    the final safety net can score the resume-as-a-whole the same way
    /analyze would score anything else. Mirrors tailoredToPlainText() in
    static/script.js — kept in sync deliberately so the "re-check
    compatibility" button in the UI and this internal safety check are
    measuring the same thing.

    Includes any "extra" sections (Certifications, Achievements, etc.)
    beyond the five known types — see the KNOWN_SECTIONS carry-through
    in tailor_resume() for why dropping these was the real cause of a
    reported scoring-regression bug. If this serializer silently
    excluded them, the safety net's own before/after comparison would
    still be blind to their loss even after the carry-through fix."""
    KNOWN_SECTIONS = ("Experience", "Projects", "Education", "Skills", "Summary")
    lines = list(header_lines) + [""]
    if sections.get("Summary"):
        lines += ["Summary", sections["Summary"], ""]
    for section_name in ("Experience", "Projects"):
        entries = sections.get(section_name, [])
        if not entries:
            continue
        lines.append(section_name)
        for e in entries:
            title = " -- ".join(filter(None, [e.get("title", ""), e.get("org", "")]))
            lines.append(f"{title} {e.get('dates', '')}".strip())
            for b in e.get("bullets", []):
                lines.append(f"- {b.get('text', '')}")
        lines.append("")
    if sections.get("Education"):
        lines.append("Education")
        for e in sections["Education"]:
            title = " -- ".join(filter(None, [e.get("title", ""), e.get("org", "")]))
            gpa = f" GPA: {e['gpa']}" if e.get("gpa") else ""
            lines.append(f"{title} {e.get('dates', '')}{gpa}".strip())
        lines.append("")
    if sections.get("Skills"):
        lines += ["Skills", ", ".join(sections["Skills"]), ""]
    for key, value in sections.items():
        if key in KNOWN_SECTIONS or not isinstance(value, list):
            continue
        lines.append(key)
        for line in value:
            lines.append(str(line))
        lines.append("")
    return "\n".join(lines).rstrip()


def tailor_resume(resume: str, job_description: str) -> dict:
    """Returns a merged, format-preserved resume structure:
        {
          "header_lines": [...],
          "sections": {
            "Experience": [{"title","org","dates","bullets":[{"text","status","source_index"}]}],
            "Projects": [...],
            "Education": [...],           # untouched, facts only
            "Skills": [...],
            "Summary": "<text>",
          },
          "summary_flagged": bool,
        }
    Falls back to fully original, unmodified content if the model call
    fails for any reason.
    """
    parsed = parse_resume(resume)
    sections = parsed["sections"]
    flat_bullets = _collect_all_bullets(sections)
    original_skills = sections.get("Skills", [])

    model_ok = True
    model_data = {}
    try:
        model_data = _call_model(flat_bullets, original_skills, resume, job_description)
    except Exception:
        model_ok = False

    # ---- validate bullets: source_index required and in range ----
    rewrite_map = {}
    if model_ok:
        for item in model_data.get("bullets", []):
            idx = item.get("source_index")
            text = item.get("rewritten")
            if not isinstance(idx, int) or idx < 0 or idx >= len(flat_bullets):
                continue
            if not text or not isinstance(text, str):
                continue
            original_text = flat_bullets[idx]["text"]
            if _has_smuggled_numbers(original_text, text):
                # Reject the rewrite outright; keep the original text.
                continue
            # No-regression guardrail: a rewrite is only accepted if it
            # scores at least as well as the original against this JD.
            # This is what turns "tailoring usually helps" into "tailoring
            # cannot make this bullet's alignment worse" — see module
            # docstring for the bug this closes.
            original_kw = keyword_overlap_score(original_text, job_description)["score"]
            rewritten_kw = keyword_overlap_score(text, job_description)["score"]
            if rewritten_kw < original_kw:
                continue
            rewrite_map[idx] = text

    # ---- validate skills: must case-insensitively match originals ----
    # No-regression guardrail applies here too — the model is free to
    # reprioritize which skills to surface, but a smaller subset can
    # score WORSE against the JD than the full original list even when
    # every kept skill is individually valid. Only accept the model's
    # subset if it doesn't lose ground versus keeping everything.
    original_skills_lower = {s.lower(): s for s in original_skills}
    validated_skills = []
    if model_ok:
        for s in model_data.get("skills", []):
            if isinstance(s, str) and s.lower() in original_skills_lower:
                validated_skills.append(original_skills_lower[s.lower()])
    if not validated_skills:
        validated_skills = list(original_skills)
    elif original_skills:
        full_kw = keyword_overlap_score(", ".join(original_skills), job_description)["score"]
        selected_kw = keyword_overlap_score(", ".join(validated_skills), job_description)["score"]
        if selected_kw < full_kw:
            validated_skills = list(original_skills)

    # ---- rebuild sections with rewrites merged in, status-tracked ----
    merged_sections = {}
    for section_name in ("Experience", "Projects"):
        entries = sections.get(section_name, [])
        merged_entries = []
        for entry_idx, entry in enumerate(entries):
            merged_bullets = []
            for bullet_idx, bullet_text in enumerate(entry.get("bullets", [])):
                flat_idx = next(
                    (b["index"] for b in flat_bullets
                     if b["entry_idx"] == entry_idx and b["bullet_idx"] == bullet_idx
                     and b["section"] == section_name),
                    None,
                )
                if flat_idx is not None and flat_idx in rewrite_map:
                    merged_bullets.append({
                        "text": rewrite_map[flat_idx],
                        "original": bullet_text,
                        "status": "reworded",
                        "source_index": flat_idx,
                    })
                else:
                    merged_bullets.append({
                        "text": bullet_text,
                        "original": bullet_text,
                        "status": "kept",
                        "source_index": flat_idx,
                    })
            merged_entries.append({
                "title": entry.get("title", ""),
                "org": entry.get("org", ""),
                "dates": entry.get("dates", ""),
                "bullets": merged_bullets,
            })
        if entries:
            merged_sections[section_name] = merged_entries

    if "Education" in sections:
        merged_sections["Education"] = sections["Education"]  # facts only, untouched

    merged_sections["Skills"] = validated_skills

    # ---- carry through any other sections verbatim ----
    # Real root cause of a reported bug ("tailored resume scores lower
    # than the original, repeatedly"): any section beyond these five
    # known types — Certifications, Achievements, Publications,
    # Leadership, Objective, or any other custom heading — was being
    # silently dropped from the tailored output entirely. Not reworded,
    # not kept, just gone. For a resume with a real Certifications
    # section (AWS Certified Cloud Practitioner, etc.), that's often
    # the single biggest content loss in the whole pipeline — far
    # bigger than any bullet wording change — and it explains why the
    # no-regression guardrails on bullets and skills weren't enough:
    # they can't protect content they never see, because it was never
    # copied into merged_sections to begin with. Carried through
    # untouched here, the same "facts only, never touched by the model"
    # treatment Education already gets.
    KNOWN_SECTIONS = {"Experience", "Projects", "Education", "Skills", "Summary"}
    for key, value in sections.items():
        if key not in KNOWN_SECTIONS:
            merged_sections[key] = value

    # ---- summary: fabrication-checked, reverted on any doubt ----
    summary_flagged = False
    generated_summary = model_data.get("summary", "") if model_ok else ""
    if generated_summary:
        is_clean, _flagged = check_summary(generated_summary, resume)
        if is_clean:
            final_summary = generated_summary
        else:
            summary_flagged = True
            final_summary = (sections.get("Summary") or [""])[0] if isinstance(sections.get("Summary"), list) else ""
    else:
        final_summary = (sections.get("Summary") or [""])[0] if isinstance(sections.get("Summary"), list) else ""

    merged_sections["Summary"] = final_summary

    # ---- final whole-resume safety net ----
    # Belt-and-suspenders on top of the per-bullet and per-skills-list
    # guardrails above: build the tailored resume's actual plain text
    # and compare its keyword_overlap_score against the original
    # resume's, end to end. If some field I haven't individually
    # guarded against still regresses the aggregate, revert every
    # bullet rewrite (the skills/summary guardrails above already can't
    # score below original on their own) rather than ship a resume that
    # scores worse than doing nothing.
    tailored_plain_text = _sections_to_plain_text(parsed["header_lines"], merged_sections)
    tailored_kw = keyword_overlap_score(tailored_plain_text, job_description)["score"]
    original_kw = keyword_overlap_score(resume, job_description)["score"]
    if tailored_kw < original_kw:
        for section_name in ("Experience", "Projects"):
            for entry in merged_sections.get(section_name, []):
                for b in entry.get("bullets", []):
                    b["text"] = b["original"]
                    b["status"] = "kept"

    return {
        "header_lines": parsed["header_lines"],
        "sections": merged_sections,
        "summary_flagged": summary_flagged,
        "model_fallback": not model_ok,
    }
