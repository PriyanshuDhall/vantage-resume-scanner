"""
pdf_extract.py — extracts plain text from an uploaded resume PDF, so it
can be fed into the exact same analysis pipeline that already exists for
pasted text. This module's entire job is producing that plain text; it
has no opinion about scoring, tailoring, or anything downstream of that.

pypdf over pdfplumber/PyMuPDF: pure Python, zero system dependencies (no
poppler, no MuPDF C extension), same rationale as fpdf2 being chosen over
WeasyPrint/ReportLab elsewhere in this codebase — it keeps the Docker
image small and the deployment a single Flask process.

Deliberately does NOT attempt OCR. A resume PDF that's a scanned image
(a photo or scan with no real text layer) will extract to empty or
near-empty text — this is detected and reported as a clear error rather
than silently handing the analysis pipeline an empty resume, which would
otherwise produce a confusing, garbage low score with no explanation.
"""

import io

from pypdf import PdfReader
from pypdf.errors import PdfReadError

MIN_EXTRACTED_CHARS = 40  # below this, treat as "no real text layer"
MAX_PAGES = 10  # a resume PDF has no business being longer than this


class PdfExtractionError(Exception):
    """Raised for any PDF that can't be turned into usable resume text —
    encrypted, corrupted, or (most commonly) a scanned image with no
    real text layer. The message is written to be shown directly to the
    person, not just logged."""


def extract_text_from_pdf(file_bytes: bytes) -> dict:
    """Returns {"text": str, "pages": int, "chars": int}.
    Raises PdfExtractionError with a user-facing message on failure."""
    try:
        reader = PdfReader(io.BytesIO(file_bytes))
    except PdfReadError:
        raise PdfExtractionError(
            "That file doesn't look like a valid PDF — it may be corrupted. "
            "Try re-exporting it and uploading again."
        )
    except Exception:
        raise PdfExtractionError(
            "Couldn't open that file as a PDF. Try re-exporting it and uploading again."
        )

    if reader.is_encrypted:
        # Some PDFs are "encrypted" with an empty owner password purely to
        # restrict editing, not to require a password to read — pypdf can
        # often still open these with an empty password attempt.
        try:
            reader.decrypt("")
        except Exception:
            raise PdfExtractionError(
                "This PDF is password-protected. Remove the password and upload again, "
                "or paste the resume text directly instead."
            )

    num_pages = len(reader.pages)
    if num_pages == 0:
        raise PdfExtractionError("That PDF has no pages.")
    if num_pages > MAX_PAGES:
        raise PdfExtractionError(
            f"That PDF has {num_pages} pages — a resume shouldn't be this long. "
            "Upload just the resume, not a combined document."
        )

    page_texts = []
    for page in reader.pages:
        try:
            page_texts.append(page.extract_text() or "")
        except Exception:
            # One malformed page shouldn't sink the whole extraction —
            # skip it and keep going with whatever else is readable.
            page_texts.append("")

    text = "\n".join(page_texts).strip()

    if len(text) < MIN_EXTRACTED_CHARS:
        raise PdfExtractionError(
            "Couldn't find readable text in that PDF — it looks like a scanned "
            "image rather than a real text layer, which this app can't OCR. "
            "Paste the resume text directly instead, or re-export the PDF from "
            "the original Word/Docs file rather than from a scan."
        )

    return {"text": text, "pages": num_pages, "chars": len(text)}
