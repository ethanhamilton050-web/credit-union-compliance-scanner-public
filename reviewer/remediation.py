"""
Remediation plan (.docx) — the ACTION-oriented counterpart to the scores.

Where the summary workbook answers "how complete is each policy (x/5)", this answers
the question a compliance officer actually acts on: *"what do I add or change to make
this policy examiner-ready?"* Every gap becomes a concrete instruction, ordered by how
badly it is needed, with the regulatory citation attached. The numeric rating is kept
small and secondary on purpose.

Built straight from the same Finding objects that feed the annotated copies and the
workbook, so the wording is identical across every output. python-docx only — offline.
"""

from __future__ import annotations

from pathlib import Path

from . import config
from .engine import DocumentResult, fmt_score

REMEDIATION_PLAN_NAME = "Remediation_Plan.docx"

# Colors
_NAVY = (0x1F, 0x38, 0x64)
_RED = (0xC0, 0x00, 0x00)
_AMBER = (0xB7, 0x6E, 0x00)
_GREY = (0x55, 0x55, 0x55)
_BLACK = (0x00, 0x00, 0x00)

# Bucket = how the reader should act on an item. Order here is the order they print.
#   key -> (heading, intro line, color)
_BUCKETS = {
    "must": ("Must add — legally required",
             "Missing elements an examiner can cite. Add these first.", _RED),
    "should": ("Should add — examiner expectation",
               "Standard examiner expectations; add to avoid findings.", _AMBER),
    "fix": ("Fix — likely error to correct",
            "Wording that looks wrong or outdated — change it.", _RED),
    "consider": ("Consider — best practice",
                 "Strengthens the policy; not strictly required.", _GREY),
}
_BUCKET_ORDER = ["must", "should", "fix", "consider"]


def _bucket_of(severity_label: str, is_error: bool) -> str:
    if is_error:
        return "fix"
    return {"Critical": "must", "Important": "should"}.get(severity_label, "consider")


# --------------------------------------------------------------------------------------
# Normalized item/section shape (so this renders from live results OR a saved workbook)
# --------------------------------------------------------------------------------------
def _items_from_doc(doc: DocumentResult) -> list[dict]:
    items: list[dict] = []
    for f in doc.findings:
        items.append({
            "area": f.area_abbrev,
            "title": f.label,
            "action": f.message,
            "citation": f.citation,
            "bucket": _bucket_of(f.severity_label, f.kind == "red_flag"),
        })
    return items


def _section_from_doc(doc: DocumentResult) -> dict:
    return {
        "name": doc.name,
        "score": fmt_score(doc.overall_score_5) if doc.is_scored else None,
        "covers": doc.covered_summary(),
        "items": _items_from_doc(doc),
    }


# --------------------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------------------
def _render(sections: list[dict], missing_policies: list[str], out_path: str,
            *, prepared_for: str = "this credit union") -> str:
    import docx
    from docx.shared import Pt, RGBColor
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    document = docx.Document()

    def rgb(c):
        return RGBColor(*c)

    def para(space_after=4, space_before=0):
        p = document.add_paragraph()
        p.paragraph_format.space_after = Pt(space_after)
        p.paragraph_format.space_before = Pt(space_before)
        return p

    def run(p, text, *, bold=False, italic=False, size=11, color=_BLACK):
        r = p.add_run(text)
        r.bold = bold
        r.italic = italic
        r.font.size = Pt(size)
        r.font.color.rgb = rgb(color)
        return r

    # ---- Title block --------------------------------------------------------------
    run(para(2), "Policy Remediation Plan", bold=True, size=22, color=_NAVY)
    sub = para(2)
    run(sub, f"What to add or change to make {prepared_for}'s policies compliant",
        size=11, color=_GREY)
    run(para(10), config.DISCLAIMER, italic=True, size=7.5, color=_GREY)

    # ---- How to read this ---------------------------------------------------------
    total_items = sum(len(s["items"]) for s in sections)
    must = sum(1 for s in sections for it in s["items"] if it["bucket"] == "must")
    should = sum(1 for s in sections for it in s["items"] if it["bucket"] == "should")
    fix = sum(1 for s in sections for it in s["items"] if it["bucket"] == "fix")
    consider = sum(1 for s in sections for it in s["items"] if it["bucket"] == "consider")
    head = para(2, 6)
    run(head, "At a glance", bold=True, size=13, color=_NAVY)
    glance = para(8)
    run(glance, f"{len(sections)} policies reviewed · {total_items} total action items — ",
        size=11)
    run(glance, f"{must} must-add", bold=True, color=_RED)
    run(glance, f", {should} should-add, ", size=11)
    if fix:
        run(glance, f"{fix} to fix", bold=True, color=_RED)
        run(glance, ", ", size=11)
    run(glance, f"{consider} optional. Items are grouped per policy and ordered by "
                "priority; each carries the regulation behind it.", size=11)

    # ---- Per-policy sections ------------------------------------------------------
    for s in sections:
        document.add_page_break()
        run(para(2), s["name"], bold=True, size=16, color=_NAVY)
        meta = para(2)
        if s.get("covers"):
            run(meta, f"Covers: {s['covers']}.  ", size=9.5, color=_GREY)
        if s.get("score") is not None:
            run(meta, f"Current completeness {s['score']}/{config.SCORE_OUT_OF} "
                      "(shown for reference only — work the list below).",
                size=9.5, italic=True, color=_GREY)

        items = s["items"]
        if not items:
            run(para(6), "No missing required elements were detected for the matched "
                         "area(s). Confirm scope with your compliance officer.",
                size=10, color=_GREY)
            continue

        n_for = {b: sum(1 for it in items if it["bucket"] == b) for b in _BUCKET_ORDER}
        line = para(8)
        run(line, "To make this policy examiner-ready: ", size=10, color=_GREY)
        bits = []
        if n_for["must"]:
            bits.append(f"{n_for['must']} must-add")
        if n_for["should"]:
            bits.append(f"{n_for['should']} should-add")
        if n_for["fix"]:
            bits.append(f"{n_for['fix']} to fix")
        if n_for["consider"]:
            bits.append(f"{n_for['consider']} optional")
        run(line, ", ".join(bits) + ".", size=10, color=_GREY)

        for bucket in _BUCKET_ORDER:
            group = [it for it in items if it["bucket"] == bucket]
            if not group:
                continue
            heading, intro, color = _BUCKETS[bucket]
            bh = para(1, 8)
            run(bh, heading, bold=True, size=12, color=color)
            run(para(4), intro, italic=True, size=8.5, color=_GREY)
            verb = "Change" if bucket == "fix" else "Add"
            for it in group:
                b = document.add_paragraph(style="List Bullet")
                b.paragraph_format.space_after = Pt(5)
                run(b, f"{verb}: ", bold=True, size=10.5, color=color)
                run(b, f"[{it['area']}] ", bold=True, size=10.5, color=_NAVY)
                run(b, it["title"] + " — ", bold=True, size=10.5)
                run(b, it["action"], size=10.5)
                if it.get("citation"):
                    cite = b.add_run(f"  ({it['citation']})")
                    cite.italic = True
                    cite.font.size = Pt(8.5)
                    cite.font.color.rgb = rgb(_GREY)

    # ---- Policies to obtain -------------------------------------------------------
    if missing_policies:
        document.add_page_break()
        run(para(2), "Policies to obtain (not on file)", bold=True, size=16, color=_NAVY)
        run(para(8), "No standalone document was found for these required areas. Request "
                     "or draft them — see Docs_to_Request_MISSING.txt for the full list "
                     "and regulatory basis.", size=10, color=_GREY)
        for m in missing_policies:
            mp = document.add_paragraph(style="List Bullet")
            run(mp, m, size=10.5)

    return _save_resiliently(document, Path(out_path))


def _save_resiliently(document, out_path: Path) -> str:
    """Mirror report._save_resiliently: if the .docx is locked (open in Word), write a
    timestamped sibling rather than crashing the run."""
    try:
        document.save(str(out_path))
        return str(out_path)
    except OSError:
        from datetime import datetime
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        alt = out_path.with_name(f"{out_path.stem}_{stamp}{out_path.suffix}")
        document.save(str(alt))
        return str(alt)


# --------------------------------------------------------------------------------------
# Public entry points
# --------------------------------------------------------------------------------------
def build_remediation_plan(results: list[DocumentResult], output_dir: str,
                           coverage=None) -> str:
    """Write Remediation_Plan.docx from live scan results. Returns the path written."""
    sections = [_section_from_doc(d) for d in results if not d.error and d.is_scored]
    missing = _missing_core_policies(coverage)
    out_path = str(Path(output_dir) / REMEDIATION_PLAN_NAME)
    return _render(sections, missing, out_path)


def _missing_core_policies(coverage) -> list[str]:
    if not coverage:
        return []
    out = []
    for c in coverage:
        if getattr(c, "status", "") == "missing" and getattr(c, "applicability", "") == "core":
            out.append(f"{c.area_name}  ({c.abbrev})")
    return sorted(out)
