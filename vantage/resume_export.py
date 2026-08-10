"""
resume_export.py — clean, single-page PDF rendering via fpdf2.

fpdf2 over WeasyPrint/ReportLab: pure Python, zero system dependencies
(no Cairo/Pango/headless Chromium), which keeps the whole app deployable
as a single Flask process and keeps the Docker image small.

Two bugs this file specifically fixes, kept as inline comments rather
than folklore:
- cell() truncates instead of wrapping long lines; a long header line
  (e.g. a full contact line with a long portfolio URL) got silently cut
  mid-word. Fixed with an auto-shrink-to-fit approach on the header,
  falling back to multi_cell if it still doesn't fit at the minimum size.
- multi_cell() wraps correctly but defaults to JUSTIFIED alignment,
  which was a second, worse bug: every wrapped line in the whole PDF
  ended up with huge inter-word gaps. Every multi_cell() call here passes
  align='L' explicitly.

Known limitation, stated plainly: fpdf2's core fonts only support
latin-1, so _normalize_unicode() converts common Unicode punctuation
(em dashes, smart quotes, bullets) to ASCII equivalents before
rendering. A resume with heavy non-Latin-script content isn't supported
without switching to a Unicode-embedded font.
"""

from fpdf import FPDF

PAGE_MARGIN = 15
NAME_SIZE = 17
CONTACT_SIZE = 9.5
HEADING_SIZE = 11.5
BODY_SIZE = 9.5
MIN_HEADER_SIZE = 11

_UNICODE_MAP = {
    "\u2014": "-", "\u2013": "-", "\u2018": "'", "\u2019": "'",
    "\u201c": '"', "\u201d": '"', "\u2022": "-", "\u2026": "...",
    "\u2039": "<", "\u203a": ">", "\u00a0": " ",
}


def _normalize_unicode(text: str) -> str:
    if not text:
        return ""
    for src, dst in _UNICODE_MAP.items():
        text = text.replace(src, dst)
    return text.encode("latin-1", "replace").decode("latin-1")


class _ResumePDF(FPDF):
    def footer(self):
        pass


def _fit_header_line(pdf, text, max_width):
    """Shrinks font size until the header line fits on one line, down to
    a floor, rather than letting cell() silently truncate mid-word."""
    size = NAME_SIZE - 3
    pdf.set_font("Helvetica", "", size)
    while pdf.get_string_width(text) > max_width and size > MIN_HEADER_SIZE:
        size -= 0.5
        pdf.set_font("Helvetica", "", size)
    return size


def build_single_page_resume_pdf(tailored: dict) -> bytes:
    pdf = _ResumePDF(format="Letter", unit="mm")
    pdf.set_auto_page_break(auto=False)
    pdf.set_margins(PAGE_MARGIN, PAGE_MARGIN, PAGE_MARGIN)
    pdf.add_page()
    usable_width = pdf.w - 2 * PAGE_MARGIN

    header_lines = tailored.get("header_lines", []) or ["Candidate"]
    name = _normalize_unicode(header_lines[0]) if header_lines else "Candidate"
    contact = _normalize_unicode(" | ".join(header_lines[1:])) if len(header_lines) > 1 else ""

    pdf.set_font("Helvetica", "B", NAME_SIZE)
    pdf.cell(0, 8, name, ln=1, align="C")

    if contact:
        fit_size = _fit_header_line(pdf, contact, usable_width)
        pdf.set_font("Helvetica", "", min(fit_size, CONTACT_SIZE + 2))
        if pdf.get_string_width(contact) <= usable_width:
            pdf.cell(0, 5, contact, ln=1, align="C")
        else:
            pdf.set_font("Helvetica", "", MIN_HEADER_SIZE)
            pdf.multi_cell(0, 5, contact, align="L")

    pdf.ln(2)
    pdf.set_draw_color(60, 60, 60)
    pdf.line(PAGE_MARGIN, pdf.get_y(), pdf.w - PAGE_MARGIN, pdf.get_y())
    pdf.ln(3)

    def heading(text):
        pdf.set_font("Helvetica", "B", HEADING_SIZE)
        pdf.set_text_color(20, 20, 20)
        pdf.cell(0, 6, _normalize_unicode(text).upper(), ln=1, align="L")
        pdf.set_draw_color(180, 180, 180)
        pdf.line(PAGE_MARGIN, pdf.get_y(), pdf.w - PAGE_MARGIN, pdf.get_y())
        pdf.ln(2)

    sections = tailored.get("sections", {})

    summary = sections.get("Summary")
    if summary:
        heading("Summary")
        pdf.set_font("Helvetica", "", BODY_SIZE)
        pdf.multi_cell(0, 5, _normalize_unicode(summary), align="L")
        pdf.ln(2)

    for section_name in ("Experience", "Projects"):
        entries = sections.get(section_name, [])
        if not entries:
            continue
        heading(section_name)
        for entry in entries:
            title = _normalize_unicode(entry.get("title", ""))
            org = _normalize_unicode(entry.get("org", ""))
            dates = _normalize_unicode(entry.get("dates", ""))

            pdf.set_font("Helvetica", "B", BODY_SIZE + 0.5)
            title_line = _normalize_unicode(title + (f" — {org}" if org else ""))
            pdf.cell(usable_width - 30, 5, title_line, align="L")
            pdf.set_font("Helvetica", "I", BODY_SIZE - 0.5)
            pdf.cell(30, 5, dates, align="R", ln=1)

            pdf.set_font("Helvetica", "", BODY_SIZE)
            for b in entry.get("bullets", []):
                text = _normalize_unicode(b.get("text", ""))
                pdf.set_x(PAGE_MARGIN + 4)
                pdf.multi_cell(usable_width - 4, 4.8, f"- {text}", align="L")
            pdf.ln(1)
        pdf.ln(1)

    education = sections.get("Education", [])
    if education:
        heading("Education")
        for entry in education:
            title = _normalize_unicode(entry.get("title", ""))
            org = _normalize_unicode(entry.get("org", ""))
            dates = _normalize_unicode(entry.get("dates", ""))
            gpa = _normalize_unicode(entry.get("gpa", ""))
            line = _normalize_unicode(title + (f" — {org}" if org else ""))
            if gpa:
                line += f" (GPA: {gpa})"
            pdf.set_font("Helvetica", "B", BODY_SIZE)
            pdf.cell(usable_width - 30, 5, line, align="L")
            pdf.set_font("Helvetica", "I", BODY_SIZE - 0.5)
            pdf.cell(30, 5, dates, align="R", ln=1)
        pdf.ln(1)

    skills = sections.get("Skills", [])
    if skills:
        heading("Skills")
        pdf.set_font("Helvetica", "", BODY_SIZE)
        pdf.multi_cell(0, 5, _normalize_unicode(", ".join(skills)), align="L")
        pdf.ln(2)

    # Any other section (Certifications, Achievements, Publications,
    # Leadership, etc.) — previously silently omitted from the PDF
    # entirely, which was the real cause of a reported scoring-
    # regression bug: real, JD-relevant content (an AWS certification,
    # for instance) just never made it into the downloadable resume.
    known_sections = {"Header", "Summary", "Experience", "Projects", "Education", "Skills"}
    for key, value in sections.items():
        if key in known_sections or not isinstance(value, list) or not value:
            continue
        heading(key)
        pdf.set_font("Helvetica", "", BODY_SIZE)
        for line in value:
            pdf.multi_cell(0, 4.8, f"- {_normalize_unicode(str(line))}", align="L")
        pdf.ln(1)

    return bytes(pdf.output())
