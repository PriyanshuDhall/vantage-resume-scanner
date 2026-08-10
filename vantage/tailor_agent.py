"""
tailor_agent.py — an iterative tailor-and-rescore agent, built on top of
the existing single-shot fit_engine.analyze_fit and resume_tailor.tailor_resume
tools rather than replacing them.

What makes this genuinely agentic, not just "call tailor twice": the
loop *observes the result of its own previous action* (the re-scored
tailored resume) and *decides* whether acting again is worth it, rather
than running a fixed number of passes blindly. That decide step is what
turns a pipeline into an agent.

Deliberately NOT another LLM call. Whether to continue is answered by
plain, deterministic Python — compare the score delta to a threshold,
check the iteration count. Asking the model "should I keep going?" would
make the loop's behavior non-deterministic and untestable; keeping the
control logic as ordinary comparisons means the stopping behavior can be
asserted exactly in a test, the same way every other decision in this
codebase is (see integrity_gate.py's docstring for the same philosophy
applied to the tailor/don't-tailor decision).

Every iteration still goes through resume_tailor.py's full guardrail
chain (source-index validation, no smuggled numbers, no-regression
skills check, whole-resume safety net) — this module orchestrates calls
to already-safe primitives, it doesn't bypass or duplicate any of them.

Cost is real and worth stating plainly: iteration 1 always continues to
a second attempt regardless of its own delta (a single stochastic sample
isn't a reliable "this has plateaued" signal — see the decision logic
below), so a typical run makes at least 5 API calls (1 initial score +
2 * (1 tailor + 1 re-score)), and up to 7 if it keeps improving through
a third pass. This is offered as an opt-in "agent mode" alongside the
existing /tailor-resume endpoint, not a replacement for it.
"""

import logging

from .fit_engine import analyze_fit
from .integrity_gate import evaluate_sufficiency
from .resume_tailor import tailor_resume, _sections_to_plain_text
from .page_fit import trim_to_fit

log = logging.getLogger("vantage.tailor_agent")

MAX_ITERATIONS = 3
MIN_WORTHWHILE_DELTA = 3  # a re-score gain smaller than this isn't worth another paid pass


def run_tailor_agent(resume: str, job_description: str, request_id: str = "-") -> dict:
    """Runs the iterative tailor -> re-score -> decide loop.

    Returns a dict with the same shape /tailor-resume already returns
    (sufficient, integrity, tailored, fits_one_page, page_fit_warning,
    fabrication_warning) PLUS an "agent_trace": a list of one entry per
    iteration, so the decision process is inspectable rather than
    hidden inside one opaque final number — the same "show your work"
    principle as score_breakdown in fit_engine.py.
    """
    try:
        initial_fit = analyze_fit(resume, job_description, request_id=f"{request_id}-scan")
    except Exception:
        log.exception("tailor_agent req=%s initial scan failed", request_id)
        raise

    integrity = evaluate_sufficiency(initial_fit.get("match_score", 0), initial_fit.get("missing_skills"))

    if not integrity["sufficient"]:
        return {
            "sufficient": False,
            "integrity": integrity,
            "summary": initial_fit.get("summary"),
            "missing_skills": initial_fit.get("missing_skills"),
            "project_idea": initial_fit.get("project_idea"),
            "agent_trace": [],
        }

    current_resume_text = resume
    current_score = initial_fit.get("match_score", 0)
    best_result = None
    best_score = current_score
    trace = []

    for iteration in range(1, MAX_ITERATIONS + 1):
        iter_id = f"{request_id}-iter{iteration}"
        try:
            merged = tailor_resume(current_resume_text, job_description)
        except Exception:
            log.exception("tailor_agent req=%s tailor_resume failed at iteration %s", request_id, iteration)
            trace.append({
                "iteration": iteration, "action": "tailor",
                "decision": "stopped_on_error",
                "detail": "Tailoring failed on this pass; keeping the best version found so far.",
            })
            break

        trimmed, fits, warning = trim_to_fit(merged)
        candidate_text = _sections_to_plain_text(trimmed["header_lines"], trimmed["sections"])

        try:
            rescored = analyze_fit(candidate_text, job_description, request_id=f"{iter_id}-rescore")
        except Exception:
            log.exception("tailor_agent req=%s re-score failed at iteration %s", request_id, iteration)
            trace.append({
                "iteration": iteration, "action": "rescore",
                "decision": "stopped_on_error",
                "detail": "Re-scoring failed on this pass; keeping the best version found so far.",
            })
            break

        new_score = rescored.get("match_score", 0)
        delta = new_score - current_score

        step = {
            "iteration": iteration,
            "score_before": current_score,
            "score_after": new_score,
            "delta": delta,
        }

        if new_score > best_score:
            best_score = new_score
            best_result = {
                "role_title": initial_fit.get("role_title"),
                "tailored": trimmed,
                "fits_one_page": fits,
                "page_fit_warning": warning,
                "fabrication_warning": (
                    "Generated content included information not in your original resume "
                    "— please review before downloading."
                ) if trimmed.get("summary_flagged") else None,
                "score_breakdown": rescored.get("score_breakdown"),
            }

        if iteration >= MAX_ITERATIONS:
            step["decision"] = "stopped_max_iterations"
        elif iteration == 1:
            # A single pass can be a weak stochastic sample — the
            # tailoring model runs at temperature 0.3, so one attempt
            # legitimately can undersell what a second attempt finds.
            # This directly fixes a reported case: the agent stopped
            # after exactly one pass with a 0-point gain, while a
            # separate single-pass-and-manually-recheck run against the
            # same resume and JD found +5. Always give iteration 1 a
            # second attempt regardless of its own delta, rather than
            # concluding "diminishing returns" from a single data point.
            step["decision"] = "continuing"
        elif delta < MIN_WORTHWHILE_DELTA:
            step["decision"] = "stopped_diminishing_returns"
        else:
            step["decision"] = "continuing"

        log.info(
            "tailor_agent req=%s iter=%s score %s->%s (delta=%s) decision=%s",
            request_id, iteration, current_score, new_score, delta, step["decision"],
        )
        trace.append(step)

        if step["decision"] != "continuing":
            break

        # Feed this iteration's tailored text back in as next iteration's
        # starting point — this is the "act on the result of the
        # previous action" part that makes it a loop, not two static calls.
        current_resume_text = candidate_text
        current_score = new_score

    if best_result is None:
        # No iteration ever beat the original — fall back to a single
        # untouched tailor_resume/trim pass so the endpoint still
        # returns something usable, matching /tailor-resume's shape.
        # This can itself fail (e.g. the same outage that broke every
        # earlier iteration) — in that case there is genuinely nothing
        # safe to return, so this re-raises rather than returning a
        # result claiming success with no tailored content in it.
        try:
            merged = tailor_resume(resume, job_description)
        except Exception:
            log.exception("tailor_agent req=%s fallback tailor_resume also failed", request_id)
            raise
        trimmed, fits, warning = trim_to_fit(merged)
        best_result = {
            "role_title": initial_fit.get("role_title"),
            "tailored": trimmed,
            "fits_one_page": fits,
            "page_fit_warning": warning,
            "fabrication_warning": (
                "Generated content included information not in your original resume "
                "— please review before downloading."
            ) if trimmed.get("summary_flagged") else None,
            "score_breakdown": initial_fit.get("score_breakdown"),
        }

    return {
        "sufficient": True,
        "integrity": integrity,
        "agent_trace": trace,
        "final_score": best_score,
        **best_result,
    }
