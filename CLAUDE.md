# CU Compliance Scan

Offline (no-network-BY-DESIGN) CLI that reviews one credit union's policy
documents against 22 expert-authored NCUA/BSA rulesets (JSON). Per document:
score /5 per area + annotated copy with a red review block. Across the set:
summary workbook, Docs_to_Request_MISSING checklist, Remediation_Plan.docx.
A scrubbed public mirror is generated into
`_public\credit-union-compliance-scanner-public` by `_public\publish.py`.

## Run / test

- `python samples/make_samples.py` → writes 4 synthetic PII-free demo policies
  into .\input
- `python main.py` → reviews .\input → .\output. Flags: --file, --input,
  --output, --no-ocr, --no-annotate, --list-areas.
- Env overrides: CUCS_INPUT_DIR, CUCS_OUTPUT_DIR, CUCS_TESSERACT_PATH,
  CUCS_POPPLER_PATH, CUCS_OCR_DPI.
- Tests: `python -m pytest tests/ -q` → exactly 8 pass.
- OCR is optional and needs BOTH native Tesseract AND Poppler, or it silently
  stays off — deliberate: the tool never falsely claims OCR ran.

## The hard invariant: OFFLINE

Zero network calls, zero LLM at runtime — inputs may contain member PII.
`tests/test_offline.py::test_no_network_imports` regex-greps ALL source for
forbidden imports (requests, httpx, urllib, socket, smtplib, even
'openai'/'anthropic'/'boto3'). Do not add telemetry, update checks, or any
network/LLM dependency — it breaks the test and the product's core promise.
All "intelligence" is keyword/regex rules in `reviewer/rulesets/*.json`.

## Rules a mid-tier model breaks here

1. Compliance areas are DATA, not code: edit `reviewer/rulesets/*.json`. But
   tests pin invariants — ruleset count == *.json count and ≥20; conditional
   areas exactly {mbl, irr, overdraft, safe_act}; every element weight in
   {1,2,3} with a suggestion_if_missing. New conditional area ⇒ update
   test_applicability_classification.
2. CREDIT-UNION language, never bank language: rulesets actively FLAG
   "checking account", Reg DD, FDIC/OCC as errors. Use member/share/dividend/
   NCUA terms in code, rules, and docs.
3. input/ and output/ are gitignored ON PURPOSE (member PII); .gitignore
   blocks *.pdf/*.docx/*.xlsx/*.csv globally with an un-ignore ONLY for
   samples/. Never force-add documents.
4. The runtime OneDrive cloud-sync warning is INTENTIONAL — don't suppress it.
   Real engagements redirect via CUCS_INPUT_DIR/CUCS_OUTPUT_DIR to a
   non-synced path.
5. Scoring gates are deliberate: area score = earned/possible × 5, red flags
   deduct weight, 0.5 rounding; a doc is graded on an area only if dominant
   topic, universal, or ≥0.30 coverage (SECONDARY_COVERAGE_FLOOR). Lowering
   that floor floods single-topic docs with findings.
6. Don't confuse with sibling `CUs` (BSA/AML transaction parser — different
   tool). Only the OCR path configuration is mirrored.
7. Anything committed here can become PUBLIC after scrubbing (the _public
   pipeline). Keep client identifiers out of source. Renaming this folder
   breaks `_public\scrub-config.json`'s source mapping.

## Known doc drift (fix on the next docs pass, don't be confused by it)

README's project layout omits `reviewer/remediation.py` and the
Remediation_Plan.docx output (both added after README's last edit).

## Done = verified

`python -m pytest tests/ -q` → 7 pass, and if you touched review logic:
regenerate samples, run `python main.py`, confirm output\ has the workbook +
checklist + remediation plan for the 4 sample docs.
