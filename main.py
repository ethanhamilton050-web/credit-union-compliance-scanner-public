#!/usr/bin/env python3
"""
CU Compliance Scan — command-line entry point.

Scans every supported document in an input folder, scores each against the offline
NCUA / BSA rulesets, writes an annotated copy (red review block + scores at the top)
to the output folder, and builds a roll-up summary workbook.

    python main.py                         # scans ./input  -> ./output
    python main.py --input some/dir        # custom input folder
    python main.py --file path/to/policy.docx
    python main.py --no-ocr                # skip OCR on scanned PDFs
    python main.py --list-areas            # show loaded compliance areas and exit

100% offline. No network calls, ever. Documents may contain member PII — keep input
and output OUT of cloud-synced folders (the tool warns if it detects one).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from reviewer import config
from reviewer.annotate import annotate_document
from reviewer.coverage import build_coverage, write_request_list
from reviewer.engine import DocumentResult, evaluate_document, fmt_score
from reviewer.remediation import REMEDIATION_PLAN_NAME, build_remediation_plan
from reviewer.readers import ocr_available, poppler_status, read_document
from reviewer.report import build_summary_workbook
from reviewer.rules import load_rulesets

# ANSI colors for the console (red suggestions, banded scores).
_R, _Y, _G, _RED, _BOLD, _DIM, _0 = (
    "\033[91m", "\033[93m", "\033[92m", "\033[91m", "\033[1m", "\033[2m", "\033[0m",
)


def _enable_windows_vt() -> None:
    """On Windows, turn on ANSI/VT processing so colors render instead of showing as raw
    escape codes on older consoles. No-op elsewhere and harmless on modern Win10/11."""
    if os.name != "nt":
        return
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint()
        if kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            kernel32.SetConsoleMode(handle, mode.value | 0x0004)  # ENABLE_VT_PROCESSING
    except Exception:  # noqa: BLE001 - color is cosmetic; never fail because of it
        pass


def _supports_color() -> bool:
    return sys.stdout.isatty()


def _c(text: str, color: str, enabled: bool) -> str:
    return f"{color}{text}{_0}" if enabled else text


def _score_color(score: float) -> str:
    if score >= config.SCORE_BAND_GOOD:
        return _G
    if score >= config.SCORE_BAND_FAIR:
        return _Y
    return _R


# pip-install name -> import name, grouped by what breaks if the package is absent.
_CORE_DEPS = {  # without these, reading / scoring / the summary workbook all fail
    "pdfplumber": "pdfplumber",
    "python-docx": "docx",
    "openpyxl": "openpyxl",
}
_ANNOTATE_DEPS = {  # without these, PDF marked-up copies are skipped (scores + summary still write)
    "pypdf": "pypdf",
    "reportlab": "reportlab",
}


def _missing_packages(deps: dict[str, str]) -> list[str]:
    import importlib.util
    return [pip for pip, mod in deps.items() if importlib.util.find_spec(mod) is None]


def _preflight_dependencies(color: bool) -> None:
    """Surface missing Python packages ONCE, up front, with the exact pip command to fix
    them — instead of letting a non-developer discover it only as a per-document warning
    buried after the whole scan (which is how a missing 'pypdf' silently dropped every
    annotated copy in a real run)."""
    missing_core = _missing_packages(_CORE_DEPS)
    missing_annot = _missing_packages(_ANNOTATE_DEPS)
    if not (missing_core or missing_annot):
        return
    if missing_core:
        print(_c(f"  !! MISSING REQUIRED PACKAGES: {', '.join(missing_core)} — "
                 "reading, scoring and the summary workbook will fail.", _R, color))
    if missing_annot:
        print(_c("  !! Annotated marked-up copies will be SKIPPED this run — missing: "
                 f"{', '.join(missing_annot)} (scores and the summary still write).", _Y, color))
    fix = sorted(set(missing_core + missing_annot))
    print(_c(f"     To fix:  pip install {' '.join(fix)}"
             "   (or: pip install -r requirements.txt)", _BOLD, color))


def _warn_cloud_sync(path: Path) -> None:
    abs_str = str(path.resolve())
    for marker in config.CLOUD_SYNC_MARKERS:
        if marker in abs_str:
            print(
                f"  !! WARNING: '{abs_str}' looks cloud-synced ({marker}). "
                "Member data could leave the institution. Use a local folder."
            )
            break


def _gather_inputs(args) -> list[Path]:
    if args.file:
        fp = Path(args.file)
        if not fp.is_file():
            print(f"ERROR: --file not found (or is not a file): {args.file}", file=sys.stderr)
            return []
        return [fp]
    input_dir = Path(args.input)
    if not input_dir.exists():
        return []
    if not input_dir.is_dir():
        print(f"ERROR: --input must be a folder, but a file was given: {args.input}\n"
              "       Use --file to review a single document.", file=sys.stderr)
        return []
    return sorted(
        p for p in input_dir.iterdir()
        if p.is_file() and p.suffix.lower() in config.SUPPORTED_EXTENSIONS
    )


def _print_doc_result(doc: DocumentResult, out_path: str | None, color: bool) -> None:
    if doc.error:
        print(f"\n  {_c('ERROR', _R, color)}  {doc.name}: {doc.error}")
        return
    name = _c(doc.name, _BOLD, color)
    if not doc.is_scored:
        # No compliance content detected — distinguish this from a genuine failing 0/5.
        print(f"\n  {name}  —  {_c('not graded (no compliance content detected)', _Y, color)}")
        print(f"      {_c('Covers:', _BOLD, color)} {doc.covered_summary()}")
        for w in doc.warnings:
            print(_c(f"      note: {w}", _DIM, color))
        if out_path:
            print(_c(f"      -> {out_path}", _DIM, color))
        return
    overall = doc.overall_score_5
    score = _c(f"{fmt_score(overall)}/{config.SCORE_OUT_OF}", _score_color(overall), color)
    print(f"\n  {name}  —  Overall: {score}")
    print(f"      {_c('Covers:', _BOLD, color)} {doc.covered_summary()}")
    cats = sorted(doc.scored_areas, key=lambda a: a.ruleset.abbrev)
    if cats:
        cat_str = "   ".join(
            f"{a.ruleset.abbrev} {_c(fmt_score(a.score_5), _score_color(a.score_5), color)}"
            for a in cats
        )
        print(f"      {cat_str}")
    findings = doc.findings
    if findings:
        shown = findings[:8]
        print(f"      {_c('Top suggestions:', _BOLD, color)}")
        for f in shown:
            print("        " + _c(f"• [{f.severity_label}] ({f.area_abbrev}) {f.message}", _RED, color))
        if len(findings) > len(shown):
            print(_c(f"        … +{len(findings) - len(shown)} more (see annotated copy / summary)", _DIM, color))
    for w in doc.warnings:
        print(_c(f"      note: {w}", _DIM, color))
    if out_path:
        print(_c(f"      -> {out_path}", _DIM, color))


def _print_coverage(coverage, color: bool) -> None:
    """Portfolio coverage roll-up across the whole credit union's document set."""
    areas = [c for c in coverage if c.status != "universal"]
    core = [c for c in areas if c.applicability == "core"]
    # Presence is not adequacy: carry each area's best score next to its name
    # so a 0/5 policy can't hide inside a green "on file" count.
    def _tag(c):
        return f"{c.abbrev} {c.best_score:g}/5" if c.best_score is not None else c.abbrev
    covered = sorted(_tag(c) for c in areas if c.status == "covered")
    combined = sorted(_tag(c) for c in areas if c.status == "combined")
    missing_core = sorted(c.abbrev for c in core if c.status == "missing")
    missing_cond = sorted(c.abbrev for c in areas if c.is_missing_conditional)
    present = sum(1 for c in core if c.status in ("covered", "combined"))

    print("\n" + _c("Coverage across this credit union's documents", _BOLD, color)
          + f"  —  core areas present: {present}/{len(core)}")
    print("  " + _c(f"On file ({len(covered)}):", _G, color) + "  " + (", ".join(covered) or "—"))
    print("  " + _c(f"Combined / no standalone ({len(combined)}):", _Y, color)
          + "  " + (", ".join(combined) or "—"))
    print("  " + _c(f"MISSING — request ({len(missing_core)}):", _R, color)
          + "  " + (", ".join(missing_core) or "—"))
    print("  " + _c(f"Confirm if applies ({len(missing_cond)}):", _Y, color)
          + "  " + (", ".join(missing_cond) or "—"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="cu-compliance-scan",
        description="Offline NCUA/BSA credit-union compliance document reviewer.",
    )
    parser.add_argument("--input", default=str(config.DEFAULT_INPUT_DIR), help="input folder")
    parser.add_argument("--output", default=str(config.DEFAULT_OUTPUT_DIR), help="output folder")
    parser.add_argument("--file", help="review a single file instead of a folder")
    parser.add_argument("--no-ocr", action="store_true", help="disable OCR on scanned PDFs")
    parser.add_argument("--no-annotate", action="store_true", help="scores only; do not write annotated copies")
    parser.add_argument("--list-areas", action="store_true", help="list loaded compliance areas and exit")
    args = parser.parse_args(argv)
    _enable_windows_vt()
    color = _supports_color()

    try:
        rulesets = load_rulesets()
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.list_areas:
        print(f"Loaded {len(rulesets)} compliance areas:")
        for rs in rulesets:
            print(f"  {rs.abbrev:<10} {rs.area_name}  ({len(rs.required_elements)} required elements)")
        return 0

    print(_c("CU Compliance Scan", _BOLD, color)
          + f" — {len(rulesets)} compliance areas loaded — OFFLINE, no network.")
    if ocr_available():
        print(_c(f"  (OCR enabled — poppler: {poppler_status()})", _DIM, color))
    else:
        print(_c("  (OCR not available here — scanned PDFs need BOTH Tesseract and poppler "
                 f"on the host; poppler: {poppler_status()}.)", _DIM, color))
    _preflight_dependencies(color)

    inputs = _gather_inputs(args)
    if not inputs:
        target = args.file or args.input
        print(f"No supported documents found at: {target}\n"
              f"Supported types: {sorted(config.SUPPORTED_EXTENSIONS)}. "
              f"Drop files into '{args.input}' and re-run.")
        return 1

    # Warn for the INPUT source too, not just output — the originals hold the member PII.
    if args.file:
        _warn_cloud_sync(Path(args.file).resolve().parent)
    else:
        _warn_cloud_sync(Path(args.input))

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    _warn_cloud_sync(output_dir)

    results: list[DocumentResult] = []
    for path in inputs:
        read = read_document(str(path), allow_ocr=not args.no_ocr)
        doc = evaluate_document(
            path=str(path), name=read.name, text=read.text,
            doc_format=read.doc_format, ocr_used=read.ocr_used,
            rulesets=rulesets, warnings=read.warnings, error=read.error,
        )
        out_path = None
        if not args.no_annotate and not doc.error:
            out_path = annotate_document(str(path), doc, str(output_dir))
        results.append(doc)
        _print_doc_result(doc, out_path, color)

    # If NOT ONE document could be read, don't present an authoritative "everything is
    # missing" coverage report as though it were a real review — that misleads on a typo'd
    # path or a folder of corrupt files. Report the failure and exit non-zero instead.
    readable = [d for d in results if not d.error]
    if not readable:
        print(_c(f"\nNone of the {len(results)} document(s) could be read — no review was "
                 "produced.", _R, color))
        print("Check the errors above (wrong path, corrupt or password-protected files) "
              "and re-run.\nNo summary workbook or request list was written.")
        return 1

    coverage = build_coverage(results, rulesets)

    # Writing the workbook / request list is where an open-in-Excel file lock bites. Both
    # writers fall back to a timestamped name on OSError; only a truly unwritable output
    # folder reaches these handlers, in which case we report it instead of crashing.
    write_failed = False
    try:
        summary_path = build_summary_workbook(results, str(output_dir), coverage=coverage)
    except OSError:
        summary_path = None
        write_failed = True
    try:
        request_path = write_request_list(coverage, results, str(output_dir))
    except OSError:
        request_path = None
        write_failed = True
    # The action-oriented "what to add or change" plan. Needs python-docx + at least one
    # graded document; degrade to None (don't fail the run) if neither holds.
    try:
        remediation_path = build_remediation_plan(results, str(output_dir), coverage=coverage)
    except OSError:
        remediation_path = None
        write_failed = True
    except Exception as exc:  # noqa: BLE001 - a missing optional dep must not sink the run
        remediation_path = None
        print(_c(f"  note: remediation plan not written ({exc}).", _DIM, color))

    # Average over docs that were both readable AND had gradable content (an ungraded
    # doc's 0.0 is "nothing to grade", not a failing score, and would skew the average).
    scored = [d for d in readable if d.is_scored]
    avg = (sum(d.overall_score_5 for d in scored) / len(scored)) if scored else 0.0
    _print_coverage(coverage, color)
    print("\n" + "-" * 70)
    if scored:
        print(f"Reviewed {len(results)} document(s); "
              f"average overall score {_c(fmt_score(avg) + '/' + str(config.SCORE_OUT_OF), _score_color(avg), color)} "
              f"(across {len(scored)} graded).")
    else:
        print(f"Reviewed {len(results)} document(s); none had gradable compliance content.")

    def _report_output(label: str, path: str | None, default_name: str) -> None:
        if path is None:
            print(_c(f"{label} NOT WRITTEN — could not write to {output_dir}. "
                     f"Close '{default_name}' if it is open and re-run.", _R, color))
        elif Path(path).name != default_name:
            print(f"{label} {path}")
            print(_c(f"{' ' * len(label)} (the default file was open/locked — wrote a "
                     "timestamped copy instead)", _Y, color))
        else:
            print(f"{label} {path}")

    _report_output("Summary workbook:          ", summary_path, config.SUMMARY_WORKBOOK_NAME)
    _report_output("Docs to request / missing: ", request_path, config.REQUEST_LIST_NAME)
    if remediation_path is not None:
        _report_output("Remediation plan (add/change):", remediation_path, REMEDIATION_PLAN_NAME)
    print(_c(config.DISCLAIMER, _DIM, color))
    return 3 if write_failed else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:
        # Output was piped to a reader that closed early (e.g. `| head`); exit quietly.
        os._exit(0)
