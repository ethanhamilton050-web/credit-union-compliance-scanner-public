"""
Roll-up summary workbook for the audit file.

Produces a single .xlsx with two sheets:
  * "Summary"     — one row per document: overall score, each category score,
                    finding counts, format, OCR flag, warnings.
  * "Suggestions" — one row per individual finding (the red-mark items), so the
                    whole institution's gaps can be sorted/filtered in Excel.

openpyxl only — no network, no charts requiring a calc engine.
"""

from __future__ import annotations

import re
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import config
from .engine import DocumentResult, fmt_score

# Control characters openpyxl rejects (raises IllegalCharacterError, aborting the whole
# workbook). Document text / OCR output can contain stray ones, so scrub before writing.
_ILLEGAL_XLSX_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def _clean(value):
    """Strip XML-illegal control chars from any string cell value (pass-through others)."""
    return _ILLEGAL_XLSX_CHARS.sub("", value) if isinstance(value, str) else value


def _append(ws, row) -> None:
    ws.append([_clean(v) for v in row])

_HEADER_FILL = PatternFill("solid", fgColor="1F3864")
_HEADER_FONT = Font(bold=True, color="FFFFFF", size=11)
_GOOD_FILL = PatternFill("solid", fgColor="C6EFCE")
_FAIR_FILL = PatternFill("solid", fgColor="FFEB9C")
_POOR_FILL = PatternFill("solid", fgColor="FFC7CE")
_RED_FONT = Font(color="C00000")
_CRIT_FONT = Font(bold=True, color="C00000")
_THIN = Side(style="thin", color="D9D9D9")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)


def _band_fill(score: float) -> PatternFill | None:
    if score >= config.SCORE_BAND_GOOD:
        return _GOOD_FILL
    if score >= config.SCORE_BAND_FAIR:
        return _FAIR_FILL
    return _POOR_FILL


def _style_header(ws, ncols: int) -> None:
    for c in range(1, ncols + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill = _HEADER_FILL
        cell.font = _HEADER_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = _BORDER
    ws.row_dimensions[1].height = 30
    ws.freeze_panes = "A2"


def _add_coverage_sheet(wb, coverage) -> None:
    """Sheet showing, for the whole credit union, which areas are on file / combined /
    missing — the portfolio counterpart to the per-document Summary sheet."""
    ws = wb.create_sheet("Coverage", index=1)
    out_of = config.SCORE_OUT_OF
    headers = [
        "Compliance area", "Abbrev", "Applies to", "Status", f"Best /{out_of}",
        "Found in", "Applies if / note", "Regulatory basis",
    ]
    ws.append(headers)

    def prio(c) -> int:
        if c.status == "missing" and c.applicability == "core":
            return 0
        if c.status == "combined":
            return 1
        if c.status == "missing":  # conditional
            return 2
        if c.status == "covered":
            return 3
        return 4  # universal

    for c in sorted(coverage, key=lambda c: (prio(c), c.area_name)):
        if c.status == "missing":
            status_txt = "MISSING — request" if c.applicability == "core" else "Not found — confirm if applies"
        elif c.status == "combined":
            status_txt = "Combined (no standalone)"
        elif c.status == "covered":
            status_txt = "On file"
        else:
            status_txt = "Applies to every document"

        note = ""
        if c.is_missing_conditional and c.applies_if:
            note = "Applies if: " + c.applies_if
        elif c.status == "missing" and c.mentioned_in:
            note = "Referenced in " + ", ".join(c.mentioned_in) + " (no substantive policy)"

        best = fmt_score(c.best_score) if c.best_score is not None else ""
        _append(ws, [
            c.area_name, c.abbrev, c.applicability.title(), status_txt, best,
            ", ".join(c.covered_by), note, c.basis,
        ])
        r = ws.max_row
        if c.status == "covered":
            fill = _GOOD_FILL
        elif c.status == "combined":
            fill = _FAIR_FILL
        elif c.status == "missing":
            fill = _POOR_FILL if c.applicability == "core" else _FAIR_FILL
        else:
            fill = None
        if fill:
            ws.cell(row=r, column=4).fill = fill

    _style_header(ws, len(headers))
    for i, w in enumerate([34, 10, 11, 26, 8, 30, 50, 46], start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2):
        for col in (6, 7, 8):
            row[col - 1].alignment = Alignment(wrap_text=True, vertical="top")


def build_summary_workbook(results: list[DocumentResult], output_dir: str, coverage=None) -> str:
    # Stable, sorted union of every area abbreviation seen across all documents.
    area_abbrevs: list[str] = []
    for doc in results:
        for area in doc.scored_areas:
            if area.ruleset.abbrev not in area_abbrevs:
                area_abbrevs.append(area.ruleset.abbrev)
    area_abbrevs.sort()

    wb = Workbook()

    # ---- Sheet 1: Summary ------------------------------------------------------
    ws = wb.active
    ws.title = "Summary"
    headers = (
        ["Document", "Format", "OCR", f"Overall /{config.SCORE_OUT_OF}"]
        + [f"{a} /{config.SCORE_OUT_OF}" for a in area_abbrevs]
        + ["Critical", "Important", "Recommended", "Total findings", "Warnings"]
    )
    ws.append(headers)
    for doc in results:
        by_abbrev = {a.ruleset.abbrev: a for a in doc.scored_areas}
        if doc.error:
            overall_val = "ERR"
        elif not doc.is_scored:
            overall_val = "n/a"          # no compliance content -> nothing to grade
        else:
            overall_val = fmt_score(doc.overall_score_5)
        row = [
            doc.name,
            doc.doc_format,
            "yes" if doc.ocr_used else "",
            overall_val,
        ]
        for a in area_abbrevs:
            row.append(fmt_score(by_abbrev[a].score_5) if a in by_abbrev else "")
        row += [
            doc.count_by_severity(3),
            doc.count_by_severity(2),
            doc.count_by_severity(1),
            len(doc.findings),
            doc.error or "; ".join(doc.warnings),
        ]
        _append(ws, row)

        r = ws.max_row
        # Color the overall + category score cells by band (skip ERR / not-graded rows so
        # an ungraded document doesn't read as a failing red 0).
        overall_cell = ws.cell(row=r, column=4)
        if not doc.error and doc.is_scored:
            fill = _band_fill(doc.overall_score_5)
            if fill:
                overall_cell.fill = fill
            overall_cell.font = Font(bold=True)
        for i, a in enumerate(area_abbrevs):
            if a in by_abbrev:
                cell = ws.cell(row=r, column=5 + i)
                fill = _band_fill(by_abbrev[a].score_5)
                if fill:
                    cell.fill = fill

    _style_header(ws, len(headers))
    widths = [34, 11, 6, 10] + [8] * len(area_abbrevs) + [9, 10, 13, 14, 50]
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w

    # ---- Sheet 2: Coverage (portfolio view) ------------------------------------
    if coverage:
        _add_coverage_sheet(wb, coverage)

    # ---- Sheet 3: Suggestions --------------------------------------------------
    ws2 = wb.create_sheet("Suggestions")
    headers2 = ["Document", "Area", "Severity", "Type", "Finding", "Suggested action", "Citation"]
    ws2.append(headers2)
    for doc in results:
        for f in doc.findings:
            _append(ws2, [
                doc.name, f.area_abbrev, f.severity_label,
                "Missing element" if f.kind == "missing" else "Possible error",
                f.label, f.message, f.citation,
            ])
            r = ws2.max_row
            sev_cell = ws2.cell(row=r, column=3)
            sev_cell.font = _CRIT_FONT if f.severity_weight == 3 else _RED_FONT
    _style_header(ws2, len(headers2))
    for i, w in enumerate([30, 12, 12, 16, 40, 70, 26], start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w
    for row in ws2.iter_rows(min_row=2):
        row[5].alignment = Alignment(wrap_text=True, vertical="top")

    return _save_resiliently(wb, Path(output_dir) / config.SUMMARY_WORKBOOK_NAME)


def _save_resiliently(wb, out_path: Path) -> str:
    """Save the workbook; if the file is locked (typically open in Excel on Windows),
    fall back to a timestamped sibling instead of crashing and losing the whole run.
    Raises OSError only if even the fallback name cannot be written."""
    try:
        wb.save(str(out_path))
        return str(out_path)
    except OSError:
        from datetime import datetime
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        alt = out_path.with_name(f"{out_path.stem}_{stamp}{out_path.suffix}")
        wb.save(str(alt))  # if THIS fails the dir is unwritable; let it propagate
        return str(alt)
