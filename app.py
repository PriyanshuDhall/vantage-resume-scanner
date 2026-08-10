"""
app.py — Vantage: score fit, diagnose gaps, then either generate a
tailored single-page resume (if there's genuinely enough real content to
tailor) or suggest concrete ways to close the gap (if not).

One clear story, enforced by vantage/integrity_gate.py — see the README's
"Design Decisions" section for why generation is refused below the
sufficiency threshold rather than attempted anyway.
"""

import hashlib
import logging
import re
import uuid

from flask import Flask, render_template, request, jsonify, send_file
from io import BytesIO

from vantage import __version__
from vantage.ats_audit import run_ats_audit
from vantage.fit_engine import analyze_fit
from vantage.radar import build_radar_dataset
from vantage.rate_limit import RateLimiter
from vantage.integrity_gate import evaluate_sufficiency
from vantage.resume_parser import parse_resume
from vantage.resume_tailor import tailor_resume
from vantage.page_fit import trim_to_fit
from vantage.resume_export import build_single_page_resume_pdf
from vantage.pdf_extract import extract_text_from_pdf, PdfExtractionError
from vantage.resource_rag import generate_grounded_recommendations
from vantage.tailor_agent import run_tailor_agent

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("vantage")

app = Flask(__name__)
# 5 MB covers a real resume PDF (including a modest headshot/logo) while
# still being nowhere near large enough for someone to upload something
# that isn't a one-page resume.
app.config["MAX_CONTENT_LENGTH"] = 5 * 1024 * 1024

analyze_limiter = RateLimiter(max_requests=10, window_seconds=60)
tailor_limiter = RateLimiter(max_requests=6, window_seconds=60)
extract_limiter = RateLimiter(max_requests=10, window_seconds=60)
# Stricter than tailor_limiter — an agent run makes up to 5 API calls
# per request instead of 2, so it gets its own tighter budget.
agent_limiter = RateLimiter(max_requests=3, window_seconds=60)
# PDF export makes ZERO OpenAI calls — it's pure local fpdf2 rendering
# of data the client already has. It previously shared tailor_limiter's
# budget with the (expensive, LLM-calling) tailoring endpoint itself,
# which meant testing a few tailoring attempts could exhaust the shared
# budget and make the download button appear to silently fail for a
# reason that had nothing to do with downloading. Its own generous,
# separate limit — the only real cost here is CPU time for rendering.
pdf_export_limiter = RateLimiter(max_requests=20, window_seconds=60)


def get_resources(missing_skills, project_idea=""):
    """Thin wrapper around the RAG pipeline in vantage/resource_rag.py —
    kept as a one-line function here so app.py's call sites don't need
    to change shape, and so a test can patch this single seam instead of
    reaching into the RAG module directly."""
    return generate_grounded_recommendations(missing_skills, project_idea)


def _client_ip():
    return request.headers.get("X-Forwarded-For", request.remote_addr) or "unknown"


def _slugify(text):
    text = re.sub(r"[^a-zA-Z0-9\s-]", "", (text or "").strip())
    return "_".join(text.split()) or "candidate"


def _require_json_fields(data, *fields):
    missing = [f for f in fields if not (data.get(f) or "").strip()]
    return missing


def _fingerprint(text: str) -> str:
    """Short content hash purely for log-line traceability — lets two
    scoring calls be visually confirmed as operating on different text
    without dumping full resume/JD contents into the log on every
    request. Not used for caching or lookup of any kind."""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:10]


# ---------------------------------------------------------------- pages ---

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/health")
def health():
    return jsonify({"status": "ok", "service": "vantage", "version": __version__})


@app.errorhandler(413)
def too_large(_e):
    return jsonify({"error": "That file is too large. A one-page resume PDF should be well under 5 MB."}), 413


# ------------------------------------------------------- pdf upload -----

@app.route("/extract-pdf-text", methods=["POST"])
def extract_pdf_text():
    """Extracts plain text from an uploaded resume PDF and hands it back
    to the client to drop into the same textarea a pasted resume would
    fill — the analysis pipeline downstream of that textarea is entirely
    unchanged. This route's only job is text extraction; it does not
    call /analyze itself, so the existing pipeline stays untouched."""
    if not extract_limiter.allow(_client_ip()):
        return jsonify({"error": "Too many uploads in a short time. Please wait a moment and try again."}), 429

    if "file" not in request.files:
        return jsonify({"error": "No file was uploaded."}), 400

    file = request.files["file"]
    if not file or not file.filename:
        return jsonify({"error": "No file was uploaded."}), 400

    if not file.filename.lower().endswith(".pdf"):
        return jsonify({"error": "Please upload a .pdf file."}), 400

    file_bytes = file.read()
    if not file_bytes:
        return jsonify({"error": "That file is empty."}), 400

    req_id = uuid.uuid4().hex[:8]
    try:
        result = extract_text_from_pdf(file_bytes)
    except PdfExtractionError as e:
        log.info("pdf_extract req=%s failed filename=%s reason=%s", req_id, file.filename, str(e))
        return jsonify({"error": str(e)}), 422
    except Exception:
        log.exception("pdf_extract req=%s unexpected failure filename=%s", req_id, file.filename)
        return jsonify({"error": "Could not read that PDF. Try re-exporting it and uploading again."}), 500

    log.info(
        "pdf_extract req=%s filename=%s pages=%s chars=%s",
        req_id, file.filename, result["pages"], result["chars"],
    )
    result["request_id"] = req_id
    return jsonify(result)


# ------------------------------------------------------------ analyze -----

@app.route("/analyze", methods=["POST"])
def analyze():
    if not analyze_limiter.allow(_client_ip()):
        return jsonify({"error": "Too many scans in a short time. Please wait a moment and try again."}), 429

    data = request.get_json(force=True, silent=True) or {}
    resume = (data.get("resume") or "").strip()
    job_description = (data.get("job_description") or "").strip()

    if not resume or not job_description:
        return jsonify({"error": "Both resume and job description are required."}), 400

    req_id = uuid.uuid4().hex[:8]
    log.info(
        "analyze req=%s resume_fingerprint=%s resume_chars=%s jd_fingerprint=%s jd_chars=%s",
        req_id, _fingerprint(resume), len(resume), _fingerprint(job_description), len(job_description),
    )

    ats = run_ats_audit(resume)

    try:
        result = analyze_fit(resume, job_description, request_id=req_id)
    except Exception:
        log.exception("analyze_fit failed req=%s", req_id)
        return jsonify({"error": "The analysis service is temporarily unavailable. Please try again."}), 502

    result["ats"] = ats
    result["radar"] = build_radar_dataset(result.get("category_scores"))
    result["integrity"] = evaluate_sufficiency(result.get("match_score", 0), result.get("missing_skills"))
    result["request_id"] = req_id

    if not result["integrity"]["sufficient"] and result.get("project_gap") and result.get("project_idea"):
        result["gap_resources"] = get_resources(result.get("missing_skills"), result.get("project_idea", ""))
    else:
        result["gap_resources"] = []

    return jsonify(result)


# ------------------------------------------------------- tailor resume ----

@app.route("/tailor-resume", methods=["POST"])
def tailor_resume_route():
    """
    Re-runs the integrity gate server-side before doing any tailoring —
    the gate is not just a UI convenience the client could skip. If the
    fit isn't genuinely sufficient, this returns the same gap-suggestion
    shape as /analyze's insufficient branch instead of a tailored resume,
    no matter what the client believes.
    """
    if not tailor_limiter.allow(_client_ip()):
        return jsonify({"error": "Too many requests. Please wait a moment and try again."}), 429

    data = request.get_json(force=True, silent=True) or {}
    resume = (data.get("resume") or "").strip()
    job_description = (data.get("job_description") or "").strip()

    if not resume or not job_description:
        return jsonify({"error": "Resume and job description are required."}), 400

    req_id = uuid.uuid4().hex[:8]
    log.info(
        "tailor req=%s resume_fingerprint=%s resume_chars=%s jd_fingerprint=%s jd_chars=%s",
        req_id, _fingerprint(resume), len(resume), _fingerprint(job_description), len(job_description),
    )

    try:
        fit_result = analyze_fit(resume, job_description, request_id=req_id)
    except Exception:
        log.exception("analyze_fit failed during tailor gate check req=%s", req_id)
        return jsonify({"error": "The analysis service is temporarily unavailable. Please try again."}), 502

    integrity = evaluate_sufficiency(fit_result.get("match_score", 0), fit_result.get("missing_skills"))

    if not integrity["sufficient"]:
        gap_resources = []
        if fit_result.get("project_gap") and fit_result.get("project_idea"):
            gap_resources = get_resources(fit_result.get("missing_skills"), fit_result.get("project_idea", ""))
        return jsonify({
            "sufficient": False,
            "integrity": integrity,
            "summary": fit_result.get("summary"),
            "missing_skills": fit_result.get("missing_skills"),
            "project_idea": fit_result.get("project_idea"),
            "gap_resources": gap_resources,
        }), 200

    try:
        merged = tailor_resume(resume, job_description)
    except Exception:
        log.exception("tailor_resume failed")
        return jsonify({"error": "Could not generate a tailored resume right now. Please try again."}), 502

    trimmed, fits, warning = trim_to_fit(merged)

    fabrication_warning = None
    if trimmed.get("summary_flagged"):
        fabrication_warning = (
            "Generated content included information not in your original resume "
            "— please review before downloading."
        )

    return jsonify({
        "sufficient": True,
        "integrity": integrity,
        "role_title": fit_result.get("role_title"),
        "original_score_breakdown": fit_result.get("score_breakdown"),
        "extraction": parse_resume(resume),  # the JSON extraction step, shown separately per spec
        "tailored": trimmed,
        "fits_one_page": fits,
        "page_fit_warning": warning,
        "fabrication_warning": fabrication_warning,
        "request_id": req_id,
    })


@app.route("/tailor-resume/agent", methods=["POST"])
def tailor_resume_agent_route():
    """
    The iterative, opt-in counterpart to /tailor-resume: tailors, then
    re-scores its own output, and decides whether another pass is worth
    the extra API cost — up to 3 passes. Uses the same integrity gate
    and the exact same tailor_resume()/analyze_fit() primitives as the
    single-pass endpoint; see vantage/tailor_agent.py for why this
    counts as a genuine agent loop rather than "call tailor twice."

    Meaningfully more expensive per request than /tailor-resume (up to
    5 API calls vs. 2), hence its own tighter rate limit.
    """
    if not agent_limiter.allow(_client_ip()):
        return jsonify({"error": "Too many agent runs in a short time. Please wait a moment and try again."}), 429

    data = request.get_json(force=True, silent=True) or {}
    resume = (data.get("resume") or "").strip()
    job_description = (data.get("job_description") or "").strip()

    if not resume or not job_description:
        return jsonify({"error": "Resume and job description are required."}), 400

    req_id = uuid.uuid4().hex[:8]
    log.info(
        "tailor_agent req=%s resume_fingerprint=%s resume_chars=%s jd_fingerprint=%s jd_chars=%s",
        req_id, _fingerprint(resume), len(resume), _fingerprint(job_description), len(job_description),
    )

    try:
        result = run_tailor_agent(resume, job_description, request_id=req_id)
    except Exception:
        log.exception("tailor_agent failed req=%s", req_id)
        return jsonify({"error": "The tailoring agent is temporarily unavailable. Please try again."}), 502

    if not result["sufficient"]:
        gap_resources = []
        if result.get("project_idea"):
            gap_resources = get_resources(result.get("missing_skills"), result.get("project_idea", ""))
        result["gap_resources"] = gap_resources
        result["request_id"] = req_id
        return jsonify(result), 200

    result["extraction"] = parse_resume(resume)
    result["request_id"] = req_id
    return jsonify(result)


@app.route("/tailor-resume/pdf", methods=["POST"])
def tailor_resume_pdf():
    if not pdf_export_limiter.allow(_client_ip()):
        return jsonify({"error": "Too many downloads in a short time. Please wait a moment and try again."}), 429

    data = request.get_json(force=True, silent=True) or {}
    tailored = data.get("tailored")
    candidate_name = (data.get("candidate_name") or "").strip()
    role_title = (data.get("role_title") or "role").strip()

    if not tailored:
        return jsonify({"error": "No tailored resume data provided."}), 400

    if not candidate_name:
        header_lines = tailored.get("header_lines") or []
        candidate_name = header_lines[0] if header_lines else "Candidate"

    try:
        pdf_bytes = build_single_page_resume_pdf(tailored)
    except Exception:
        log.exception("PDF rendering failed")
        return jsonify({"error": "Could not generate the PDF. Please try again."}), 500

    filename = f"{_slugify(candidate_name)}_{_slugify(role_title)}_resume.pdf"

    return send_file(
        BytesIO(pdf_bytes),
        mimetype="application/pdf",
        as_attachment=True,
        download_name=filename,
    )


if __name__ == "__main__":
    app.run(debug=True, port=5000)
