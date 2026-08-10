import io

import pytest
from fpdf import FPDF

from vantage.pdf_extract import extract_text_from_pdf, PdfExtractionError


def _make_pdf_bytes(text: str) -> bytes:
    """Builds a real PDF using fpdf2 (already a project dependency for
    the tailored-resume export) so extraction is tested against a
    genuine PDF file, not a mock."""
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    for line in text.split("\n"):
        pdf.cell(0, 8, line, ln=1)
    return bytes(pdf.output())


def test_extracts_real_text_roundtrip():
    original = "Aman Dangi\naman@example.com\nSoftware Developer at Butterfly Infotech"
    pdf_bytes = _make_pdf_bytes(original)
    result = extract_text_from_pdf(pdf_bytes)
    assert "Aman Dangi" in result["text"]
    assert "Software Developer" in result["text"]
    assert result["pages"] == 1
    assert result["chars"] > 0


def test_empty_or_near_empty_pdf_raises_clear_error():
    pdf_bytes = _make_pdf_bytes("")
    with pytest.raises(PdfExtractionError, match="scanned image"):
        extract_text_from_pdf(pdf_bytes)


def test_not_a_pdf_raises_clear_error():
    with pytest.raises(PdfExtractionError):
        extract_text_from_pdf(b"this is not a pdf file at all")


def test_too_many_pages_rejected():
    pdf = FPDF()
    for i in range(12):
        pdf.add_page()
        pdf.set_font("Helvetica", size=12)
        pdf.cell(0, 8, f"Page {i} has some real readable text on it for testing.", ln=1)
    pdf_bytes = bytes(pdf.output())
    with pytest.raises(PdfExtractionError, match="pages"):
        extract_text_from_pdf(pdf_bytes)


def test_multi_page_resume_extracts_all_pages():
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    pdf.cell(0, 8, "Page one content about Python and Flask experience.", ln=1)
    pdf.add_page()
    pdf.cell(0, 8, "Page two content about Docker and Kubernetes experience.", ln=1)
    pdf_bytes = bytes(pdf.output())
    result = extract_text_from_pdf(pdf_bytes)
    assert result["pages"] == 2
    assert "Python" in result["text"]
    assert "Docker" in result["text"]
