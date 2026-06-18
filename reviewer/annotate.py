"""
Annotators — write a COPY of each reviewed document with a red review block and
the scores stamped at the very top. Originals are never touched.

  * .docx  -> red paragraphs inserted before the first body element (python-docx)
  * .pdf   -> a red reportlab "review cover" is generated and prepended to the
              original pages with pypdf (works for digital AND scanned PDFs)
  * .txt   -> a plain-text header is prepended (no color available)
"""

from __future__ import annotations

import io
import os
from pathlib import Path

from . import config
from .engine import DocumentResult, Finding, fmt_score


# --------------------------------------------------------------------------------------
# Shared text builders
# --------------------------------------------------------------------------------------
def _score_lines(doc: DocumentResult) -> list[tuple[str, str]]:
    """[(label, 'x/5'), ...] — overall first, then each in-scope area."""
    overall = (
        f"{fmt_score(doc.overall_score_5)}/{config.SCORE_OUT_OF}"
        if doc.is_scored else "not graded (no compliance content detected)"
    )
    lines = [("OVERALL", overall)]
    for area in sorted(doc.scored_areas, key=lambda a: a.ruleset.abbrev):
        lines.append((area.ruleset.abbrev, f"{fmt_score(area.score_5)}/{config.SCORE_OUT_OF}"))
    return lines


def _finding_text(f: Finding, with_area: bool = True) -> str:
    cite = f"  [{f.citation}]" if f.citation else ""
    area = f"({f.area_abbrev}) " if with_area else ""
    return f"[{f.severity_label}] {area}{f.message}{cite}"


# --------------------------------------------------------------------------------------
# .docx
# --------------------------------------------------------------------------------------
def _annotate_docx(src: str, doc: DocumentResult, out_path: str) -> str:
    import docx
    from docx.shared import Pt, RGBColor

    RED = RGBColor(0xC0, 0x00, 0x00)
    GREY = RGBColor(0x55, 0x55, 0x55)

    document = docx.Document(src)

    # Build the block as freshly-appended paragraphs, then relocate to the top.
    new_paras = []

    def add(text, *, bold=False, size=11, color=RED):
        p = document.add_paragraph()
        run = p.add_run(text)
        run.bold = bold
        run.font.size = Pt(size)
        run.font.color.rgb = color
        new_paras.append(p)
        return p

    add("AUTOMATED COMPLIANCE REVIEW", bold=True, size=15)
    add(config.DISCLAIMER, size=8, color=GREY)
    scores = _score_lines(doc)
    add(f"Overall Score: {scores[0][1]}", bold=True, size=13)
    add(f"Document covers: {doc.covered_summary()}", size=10, color=GREY)
    if len(scores) > 1:
        add("Category scores:", bold=True, size=11)
        for label, val in scores[1:]:
            add(f"    {label} …… {val}", size=10)

    groups = doc.findings_grouped()
    total = sum(len(fs) for _, fs in groups)
    if total:
        add(f"Suggested improvements ({total}), grouped by policy area:", bold=True, size=12)
        for area, fs in groups:
            add(f"{area.ruleset.abbrev} — {area.ruleset.area_name}  "
                f"(score {fmt_score(area.score_5)}/{config.SCORE_OUT_OF})",
                bold=True, size=11, color=GREY)
            for f in fs:
                add("    •  " + _finding_text(f, with_area=False), size=10)
    else:
        add("No missing required elements were detected for the matched area(s).", size=10)

    for w in doc.warnings:
        add("NOTE: " + w, size=9, color=GREY)
    add("———————————————————————————  ORIGINAL DOCUMENT FOLLOWS  ———————————————————————————",
        bold=True, size=9, color=GREY)

    # Relocate the appended paragraphs to the front of the body, preserving order.
    body = document.element.body
    for p in reversed(new_paras):
        body.insert(0, p._p)

    document.save(out_path)
    return out_path


# --------------------------------------------------------------------------------------
# .pdf
# --------------------------------------------------------------------------------------
def _build_pdf_cover(doc: DocumentResult) -> io.BytesIO:
    from reportlab.lib.colors import HexColor
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    RED = HexColor("#C00000")
    GREY = HexColor("#555555")
    base = getSampleStyleSheet()

    title = ParagraphStyle("t", parent=base["Title"], textColor=RED, fontSize=20, spaceAfter=6)
    disc = ParagraphStyle("d", parent=base["Normal"], textColor=GREY, fontSize=7.5, leading=9, spaceAfter=10)
    score = ParagraphStyle("s", parent=base["Heading1"], textColor=RED, fontSize=16, spaceAfter=4)
    cat = ParagraphStyle("c", parent=base["Normal"], textColor=RED, fontSize=10, leading=13, leftIndent=12)
    head = ParagraphStyle("h", parent=base["Heading2"], textColor=RED, fontSize=12, spaceBefore=8, spaceAfter=4)
    bullet = ParagraphStyle("b", parent=base["Normal"], textColor=RED, fontSize=9.5, leading=12,
                            leftIndent=14, firstLineIndent=-10, spaceAfter=3)
    note = ParagraphStyle("n", parent=base["Normal"], textColor=GREY, fontSize=8, leading=10, spaceBefore=2)
    areahead = ParagraphStyle("ah", parent=base["Heading3"], textColor=GREY, fontSize=10.5,
                              leading=13, spaceBefore=7, spaceAfter=2)

    def esc(s: str) -> str:
        return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    flow = [Paragraph("AUTOMATED COMPLIANCE REVIEW", title), Paragraph(esc(config.DISCLAIMER), disc)]
    scores = _score_lines(doc)
    flow.append(Paragraph(f"Overall Score: {scores[0][1]}", score))
    flow.append(Paragraph("Document covers: " + esc(doc.covered_summary()), note))
    if len(scores) > 1:
        flow.append(Paragraph("Category scores", head))
        for label, val in scores[1:]:
            flow.append(Paragraph(f"{esc(label)} …… <b>{val}</b>", cat))

    groups = doc.findings_grouped()
    total = sum(len(fs) for _, fs in groups)
    flow.append(Paragraph(f"Suggested improvements ({total}), grouped by policy area", head))
    if total:
        for area, fs in groups:
            flow.append(Paragraph(
                f"{esc(area.ruleset.abbrev)} — {esc(area.ruleset.area_name)} "
                f"(score {fmt_score(area.score_5)}/{config.SCORE_OUT_OF})", areahead))
            for f in fs:
                flow.append(Paragraph("&bull;&nbsp; " + esc(_finding_text(f, with_area=False)), bullet))
    else:
        flow.append(Paragraph("No missing required elements were detected for the matched area(s).", cat))

    for w in doc.warnings:
        flow.append(Paragraph("NOTE: " + esc(w), note))
    flow.append(Spacer(1, 0.15 * inch))
    flow.append(Paragraph("———  ORIGINAL DOCUMENT FOLLOWS  ———", note))

    buf = io.BytesIO()
    SimpleDocTemplate(
        buf, pagesize=LETTER,
        leftMargin=0.7 * inch, rightMargin=0.7 * inch,
        topMargin=0.7 * inch, bottomMargin=0.7 * inch,
        title="Compliance Review",
    ).build(flow)
    buf.seek(0)
    return buf


def _annotate_pdf(src: str, doc: DocumentResult, out_path: str) -> str:
    from pypdf import PdfReader, PdfWriter

    # Resolve the original's pages FIRST so that any "couldn't append" / "password-
    # protected" note lands in doc.warnings *before* the cover is built — the cover lists
    # doc.warnings, so a note added afterward would never appear on the page the reviewer
    # opens (it would only reach the summary workbook).
    original_pages = []
    try:
        original = PdfReader(src)
        if original.is_encrypted and not original.decrypt(""):
            doc.warnings.append(
                "Original PDF is password-protected; only the review cover was written. "
                "Remove the password and re-run for a full annotated copy."
            )
        else:
            original_pages = list(original.pages)
    except Exception as exc:  # noqa: BLE001
        doc.warnings.append(f"Original PDF pages could not be appended ({exc}); cover only.")

    writer = PdfWriter()
    for page in PdfReader(_build_pdf_cover(doc)).pages:
        writer.add_page(page)
    for page in original_pages:
        writer.add_page(page)
    with open(out_path, "wb") as fh:
        writer.write(fh)
    return out_path


# --------------------------------------------------------------------------------------
# .txt
# --------------------------------------------------------------------------------------
def _annotate_txt(src: str, doc: DocumentResult, out_path: str) -> str:
    lines = ["=" * 78, "AUTOMATED COMPLIANCE REVIEW", config.DISCLAIMER, "=" * 78]
    for label, val in _score_lines(doc):
        lines.append(f"{label:>10} : {val}")
    lines.append("")
    lines.append("Document covers: " + doc.covered_summary())
    groups = doc.findings_grouped()
    total = sum(len(fs) for _, fs in groups)
    lines.append("")
    lines.append(f"Suggested improvements ({total}), grouped by policy area:")
    for area, fs in groups:
        lines.append("")
        lines.append(f"  {area.ruleset.abbrev} — {area.ruleset.area_name} "
                     f"(score {fmt_score(area.score_5)}/{config.SCORE_OUT_OF})")
        for f in fs:
            lines.append("    - " + _finding_text(f, with_area=False))
    if total == 0:
        lines.append("  No missing required elements were detected for the matched area(s).")
    for w in doc.warnings:
        lines.append("  NOTE: " + w)
    lines += ["=" * 78, "ORIGINAL DOCUMENT FOLLOWS", "=" * 78, ""]
    try:
        with open(src, "r", encoding="utf-8", errors="replace") as fh:
            original = fh.read()
    except Exception:  # noqa: BLE001
        original = ""
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n" + original)
    return out_path


# --------------------------------------------------------------------------------------
# Dispatch
# --------------------------------------------------------------------------------------
def annotated_output_path(src: str, output_dir: str) -> str:
    p = Path(src)
    return str(Path(output_dir) / f"{p.stem}{config.REVIEWED_SUFFIX}{p.suffix.lower()}")


def annotate_document(src: str, doc: DocumentResult, output_dir: str) -> str | None:
    """Write the annotated copy. Returns the output path, or None if not annotatable."""
    os.makedirs(output_dir, exist_ok=True)
    out_path = annotated_output_path(src, output_dir)
    ext = Path(src).suffix.lower()
    try:
        if ext == ".pdf":
            return _annotate_pdf(src, doc, out_path)
        if ext == ".docx":
            return _annotate_docx(src, doc, out_path)
        if ext == ".txt":
            return _annotate_txt(src, doc, out_path)
    except Exception as exc:  # noqa: BLE001
        doc.warnings.append(f"Could not write annotated copy: {exc}")
        return None
    return None
