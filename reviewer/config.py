"""
Central configuration for CU Compliance Scan.

Everything that an operator might reasonably want to tune lives here so the rest of
the package has no magic numbers. All defaults are chosen for a Windows credit-union
workstation (the intended deployment), but degrade gracefully on other platforms.
"""

from __future__ import annotations

import os
from pathlib import Path

# --------------------------------------------------------------------------------------
# Paths
# --------------------------------------------------------------------------------------
PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PACKAGE_DIR.parent
RULESET_DIR = PACKAGE_DIR / "rulesets"

# Default in/out folders sit next to the project, but can be redirected with
# CUCS_INPUT_DIR / CUCS_OUTPUT_DIR — useful for pointing at a NON-cloud-synced path
# (the project itself often lives under OneDrive/Desktop, which member PII should avoid).
DEFAULT_INPUT_DIR = Path(os.environ.get("CUCS_INPUT_DIR", str(PROJECT_DIR / "input")))
DEFAULT_OUTPUT_DIR = Path(os.environ.get("CUCS_OUTPUT_DIR", str(PROJECT_DIR / "output")))

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt"}

# Suffix added to annotated copies. Originals are NEVER modified in place.
REVIEWED_SUFFIX = "_REVIEWED"
SUMMARY_WORKBOOK_NAME = "Compliance_Review_Summary.xlsx"
# Plain-text "what's missing / go request these" checklist for the whole document set.
REQUEST_LIST_NAME = "Docs_to_Request_MISSING.txt"

# --------------------------------------------------------------------------------------
# OCR (optional — only used for scanned/image PDFs)
# --------------------------------------------------------------------------------------
# These mirror the working configuration from the sibling "CUs" project. On the
# Windows host these point at the real installs; on other platforms (e.g. this
# container) the binaries are looked up on PATH and OCR simply stays disabled if
# they are absent. OCR is never required: digital PDFs and .docx always work.
TESSERACT_PATH = os.environ.get(
    "CUCS_TESSERACT_PATH", r"C:\Program Files\Tesseract-OCR\tesseract.exe"
)
# poppler ships for Windows as versioned, manually-extracted zips with no canonical
# install path, so a fixed default rarely matches. Set CUCS_POPPLER_PATH to your bin
# folder; otherwise readers._poppler_path() globs "C:\Program Files\poppler-*\..." and
# finally falls back to poppler on PATH. Empty default = "auto-detect".
POPPLER_PATH = os.environ.get("CUCS_POPPLER_PATH", "")

# 300 DPI is plenty for keyword/regex matching on policy prose (we are not parsing
# dense numeric tables here, unlike the CUs statement parser).
OCR_DPI = int(os.environ.get("CUCS_OCR_DPI", "300"))

# A PDF page with fewer than this many extractable characters is treated as
# image-only and routed to OCR (when OCR is available).
MIN_CHARS_PER_PAGE_BEFORE_OCR = 25

# --------------------------------------------------------------------------------------
# Scoring
# --------------------------------------------------------------------------------------
# Each required element carries a weight: 3 = legally required, 2 = standard
# examiner expectation, 1 = best practice. Element weights are summed; the area
# score is (earned / possible) * 5. A matched "red flag" (e.g. a wrong regulatory
# threshold written into the policy) costs its own weight in earned points.
SCORE_OUT_OF = 5
WEIGHT_LABELS = {3: "Critical", 2: "Important", 1: "Recommended"}

# Topic gating — deciding which compliance areas a document is GRADED on.
#
# A document is graded on an area when ANY of these hold:
#   * the area is universal (see UNIVERSAL_AREA_IDS) — always checked;
#   * the area is the document's DOMINANT topic (its strongest keyword match) — so a
#     policy is always graded on what it is mainly about, even if poorly written;
#   * the document SUBSTANTIVELY addresses the area, i.e. it already satisfies at least
#     SECONDARY_COVERAGE_FLOOR of that area's required-element weight. This is what lets
#     a single COMBINED policy (e.g. a small CU's "BSA/AML/OFAC manual") be graded on
#     every area it really covers — not just its dominant one.
#
# Using a substantive-coverage test (rather than raw keyword strength) for the third
# branch is deliberate: it stops a stand-alone OFAC policy that merely *names* BSA from
# being graded — and flooded with findings — as a failed BSA program, while still
# catching real combined policies. An area that is only *mentioned* (in scope but below
# the floor and not dominant) is not graded, but is still surfaced as a likely gap in
# the coverage map. Raise SECONDARY_COVERAGE_FLOOR to grade fewer secondary areas; lower
# it to be more inclusive of thin combined sections.
SECONDARY_COVERAGE_FLOOR = 0.30

# match strength = content-keyword hits + (FILENAME_MATCH_BONUS if the filename matches).
FILENAME_MATCH_BONUS = 5

# An area graded on a document is labelled a PRIMARY topic of that document (vs a
# secondary topic folded into a combined policy) when its strength is at least
# PRIMARY_MATCH_RATIO of the document's strongest area. This drives the "primarily X;
# also covers Y, Z" header and the dedicated-vs-combined split in the coverage map.
PRIMARY_MATCH_RATIO = 0.5

# Areas that apply to EVERY policy document (graded regardless of topic), and are NOT
# treated as a separate "policy to have" in the coverage map / request list.
UNIVERSAL_AREA_IDS = ("governance",)

# Console / workbook color bands for the overall score (out of 5).
SCORE_BAND_GOOD = 4.0   # >= this -> green
SCORE_BAND_FAIR = 3.0   # >= this -> amber, below -> red

# --------------------------------------------------------------------------------------
# Disclaimer stamped onto every annotated document and printed to the console.
# --------------------------------------------------------------------------------------
DISCLAIMER = (
    "AUTOMATED COMPLIANCE REVIEW — FOR INTERNAL USE ONLY — NOT LEGAL ADVICE. "
    "This is a heuristic completeness check produced offline by CU Compliance Scan. "
    "It flags policy elements that appear to be missing or outdated; it does NOT "
    "certify regulatory compliance and is not a substitute for review by a qualified "
    "compliance officer or legal counsel."
)

# Folder names that indicate cloud sync — member PII should not land here.
CLOUD_SYNC_MARKERS = ("OneDrive", "Dropbox", "iCloud", "Google Drive", "Box Sync")
