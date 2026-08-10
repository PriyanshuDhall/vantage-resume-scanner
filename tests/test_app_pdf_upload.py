import io

from fpdf import FPDF

import app as appmod


def _make_pdf_bytes(text: str) -> bytes:
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    for line in text.split("\n"):
        pdf.cell(0, 8, line, new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def test_extract_pdf_route_returns_text():
    client = appmod.app.test_client()
    pdf_bytes = _make_pdf_bytes("Aman Dangi\nSoftware Developer\nPython, Flask, Docker")
    data = {"file": (io.BytesIO(pdf_bytes), "resume.pdf")}
    resp = client.post("/extract-pdf-text", data=data, content_type="multipart/form-data")
    assert resp.status_code == 200
    body = resp.get_json()
    assert "Aman Dangi" in body["text"]
    assert body["pages"] == 1
    assert "request_id" in body


def test_extract_pdf_route_rejects_non_pdf():
    client = appmod.app.test_client()
    data = {"file": (io.BytesIO(b"not a pdf"), "resume.txt")}
    resp = client.post("/extract-pdf-text", data=data, content_type="multipart/form-data")
    assert resp.status_code == 400


def test_extract_pdf_route_rejects_missing_file():
    client = appmod.app.test_client()
    resp = client.post("/extract-pdf-text", data={}, content_type="multipart/form-data")
    assert resp.status_code == 400


def test_extract_pdf_route_rejects_scanned_style_empty_pdf():
    client = appmod.app.test_client()
    pdf_bytes = _make_pdf_bytes("")
    data = {"file": (io.BytesIO(pdf_bytes), "scanned.pdf")}
    resp = client.post("/extract-pdf-text", data=data, content_type="multipart/form-data")
    assert resp.status_code == 422
    assert "scanned" in resp.get_json()["error"].lower()


def test_extract_pdf_output_feeds_analyze_pipeline_unchanged():
    """The whole point: the extracted text goes into the SAME /analyze
    pipeline pasted text would, with no special-casing downstream."""
    from unittest.mock import patch

    client = appmod.app.test_client()
    pdf_bytes = _make_pdf_bytes(
        "Aman Dangi\naman@example.com\n\nExperience\nDeveloper -- Acme\n2024 -- 2025\n"
        "- Built things with Python and Flask.\n\nSkills\nPython, Flask"
    )
    data = {"file": (io.BytesIO(pdf_bytes), "resume.pdf")}
    extract_resp = client.post("/extract-pdf-text", data=data, content_type="multipart/form-data")
    extracted_text = extract_resp.get_json()["text"]

    fake_fit = {
        "match_score": 70, "role_title": "Developer", "summary": "ok",
        "matched_skills": ["Python"], "missing_skills": [], "category_scores": {},
        "project_gap": False, "project_idea": "", "project_idea_keywords": [],
    }
    with patch("app.analyze_fit", return_value=fake_fit):
        analyze_resp = client.post(
            "/analyze",
            json={"resume": extracted_text, "job_description": "Looking for a Python Flask developer."},
        )
    assert analyze_resp.status_code == 200
    assert analyze_resp.get_json()["match_score"] > 0
