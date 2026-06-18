# CU Compliance Scan

Offline reviewer for credit-union NCUA / BSA compliance documents.

Point it at a folder holding **one credit union's** policy documents. For **each
document** it will:

1. **Read** the document — digital PDF, scanned PDF (OCR), Word `.docx`, or plain `.txt`.
2. **Figure out what it is** — which compliance area(s) it covers. A single **combined
   policy** that folds several areas together (common at small credit unions) is graded
   on **every** area it substantively covers, not just its main topic.
3. **Score** it against expert-authored rule checklists — an **overall score out of 5
   plus a score per compliance category** (BSA, OFAC, AML/CDD, …).
4. **Write an annotated copy** with a **red review block at the top**, suggestions
   **grouped by policy area** so you can see which issue belongs where — originals
   untouched.

Then, **across the whole set**, it works out what this credit union **has** and what is
**missing**, and produces:

5. A **summary workbook** (`.xlsx`) — per-document scores, a **Coverage** tab (every
   area marked on-file / combined / missing), and a per-finding list.
6. A plain-text **`Docs_to_Request_MISSING.txt`** checklist — the policies to ask the
   credit union for, split into *must-have (missing)*, *combined (no standalone)*, and
   *only-if-applicable*.

> Run **one credit union at a time**: drop its documents in `input/`, scan, then clear
> `input/` and `output/` before loading the next credit union.

> ⚠️ **NOT LEGAL ADVICE.** This is a *heuristic completeness aid*. It flags policy
> elements that appear to be missing or out of date; it does **not** certify
> compliance and is not a substitute for a qualified compliance officer or counsel.

---

## Why it's built this way

- **100% offline. No network calls, ever. No LLM at runtime.** All the "intelligence"
  is baked into JSON rule files and applied with plain keyword / regex matching. The
  documents contain member PII, so nothing leaves the machine. A self-check
  (`tests/test_offline.py`) *enforces* that no source file imports a networking module.
- **Keep member data local.** The tool warns if your input/output folders look
  cloud-synced (OneDrive/Dropbox/etc.). `input/` and `output/` are git-ignored.

## Compliance areas covered (22)

Every area is framed for **credit unions specifically** — member/share/dividend
terminology and NCUA citations — and the rulesets actively **flag bank language**
(e.g. "checking account", Reg DD, FDIC/OCC) as an error if it appears in a CU policy.

| Abbrev | Area | Anchored in (NCUA / CU) |
|---|---|---|
| GOV | Policy governance & document hygiene (applies to every doc) | 12 CFR 701.4, Part 749 |
| BSA | Bank Secrecy Act / AML program | 12 CFR 748.2, 31 CFR Chapter X |
| AML/CDD | Member due diligence & beneficial ownership | FinCEN CDD Rule, 31 CFR 1010.230 |
| OFAC | Sanctions screening | 31 CFR Chapter V |
| CIP | Member identification program | 31 CFR 1020.220 |
| RedFlags | Identity-theft prevention | 12 CFR 717 Subpart J |
| Lending | Lending & fair lending | Reg Z/B, HMDA, MLA/SCRA, 701.21 |
| Funds | Funds availability & e-payments | Reg E/CC/D, Travel Rule |
| IT/InfoSec | Information security & cybersecurity | GLBA, 12 CFR 748 App A & B |
| Privacy | Privacy of member financial info | NCUA Part 716 / GLBA |
| TIS | Truth in Savings | NCUA 12 CFR Part 707 |
| MBL | Member business / commercial lending | 12 CFR Part 723 |
| Invest | Investment policy | 12 CFR Part 703, 741.3 |
| Liquidity | Liquidity & contingency funding plan | 12 CFR 741.12 |
| IRR | Interest rate risk policy | 12 CFR 741.3(b)(5), Part 741 App B |
| ACL | Allowance for credit losses (CECL) | 12 CFR Part 702, ASC 326 |
| Security | Physical security program (robbery) | 12 CFR 748.0 |
| Records | Records preservation & vital records | 12 CFR Part 749 |
| Overdraft | Overdraft / courtesy pay | 12 CFR 701.21(c)(3), Reg E 1005.17 |
| SAFE | SAFE Act MLO registration | 12 CFR Part 1007 |
| BCP | Business continuity / disaster recovery | 12 CFR 748.1(b), Part 749 App B |
| SupComm | Supervisory committee audit | 12 CFR Part 715 |

Each area is a JSON file in `reviewer/rulesets/` with 13–18 required elements,
detection patterns, weights, regulatory citations, and remediation text. **Add or
edit an area by editing JSON — no code changes needed.**

## Install

Requires **Python 3.9 or newer** (3.11 recommended). On Windows, install Python from
[python.org](https://www.python.org/downloads/) and tick **"Add Python to PATH"** during
setup; confirm with `python --version` in a new terminal.

```bash
pip install -r requirements.txt
```

Core libraries (`pdfplumber`, `pypdf`, `reportlab`, `python-docx`, `openpyxl`,
`Pillow`) cover **digital PDFs, `.docx`, and `.txt` everywhere** — no network and no
build tools needed.

**OCR for scanned PDFs is optional.** It needs the Python wrappers (`pytesseract`,
`pdf2image`) *and* **both** native binaries — install them together (Tesseract alone is
not enough):

- **Windows** — install **Tesseract-OCR** and **poppler**. The tool auto-detects
  Tesseract on `PATH` (or at `C:\Program Files\Tesseract-OCR\`) and globs
  `C:\Program Files\poppler-*\...` for poppler, so a standard install usually just works.
  If yours lives elsewhere, set `CUCS_TESSERACT_PATH` / `CUCS_POPPLER_PATH` to the
  executable / `bin` folder. The startup banner prints which poppler it resolved.

If OCR isn't available (or only one of the two binaries is installed), the tool still
runs: it reads digital text, clearly warns that any scanned pages were **not** read, and
never falsely labels a document as OCR'd. Run on a host with both installed for an
accurate review of scanned PDFs.

## Usage

```bash
# 1. Put this credit union's documents in ./input  (.pdf / .docx / .txt),
#    or generate the included synthetic samples straight into ./input:
python samples/make_samples.py          # writes 4 fake, PII-free policies into ./input
                                        # (incl. a combined "Compliance_Manual.docx")

# 2. Review everything in ./input -> ./output
python main.py

# Other options
python main.py --file path/to/policy.docx   # single file
python main.py --input some/folder --output reviews/
python main.py --no-ocr                      # skip OCR on scanned PDFs
python main.py --no-annotate                 # scores + summary only
python main.py --list-areas                  # list loaded compliance areas
```

Outputs land in `output/`:

- `<name>_REVIEWED.pdf` / `_REVIEWED.docx` — a copy of your document with the red review
  block and scores prepended and the findings **grouped by area** (the original content
  is preserved below it; originals are never modified).
- `Compliance_Review_Summary.xlsx` — **Summary** (one row per document, colour-banded
  scores), **Coverage** (one row per area: on-file / combined / missing, core vs
  conditional), and **Suggestions** (one row per finding).
- `Docs_to_Request_MISSING.txt` — the plain-text "what to request / what's missing"
  checklist for this credit union.

## How the score works

Every required element has a weight: **3 = legally required, 2 = standard examiner
expectation, 1 = best practice**. For each area the document is in scope for:

```
area score (/5) = (sum of weights of elements PRESENT) / (sum of all weights) × 5
```

A matched **red flag** (e.g. a policy stating the wrong CTR threshold or OFAC
reporting deadline) deducts its weight. The **overall** score is the weighted roll-up
across every area the document matched. Scores round to the nearest 0.5.

**Which areas a document is graded on.** A document is graded on an area when it is that
document's **dominant topic**, or it **substantively covers** the area (satisfies at least
`SECONDARY_COVERAGE_FLOOR` — 30% by default — of that area's required elements), plus the
universal governance checks. That does two things at once:

- A **combined policy** (e.g. a small CU's single "BSA/AML/OFAC/CIP manual") is graded on
  **every** area it really covers — each shown in the red block under its own heading.
- A single-topic policy that merely *mentions* a neighbouring area (e.g. a stand-alone
  OFAC policy that names "BSA") is **not** graded — and flooded with findings — as that
  kind of policy. Instead the area is reported as a likely **gap** in the coverage report.

Tune with `SECONDARY_COVERAGE_FLOOR` (lower = grade more secondary areas) and
`PRIMARY_MATCH_RATIO` (the primary-vs-combined label) in `reviewer/config.py`.

## Coverage report — what you have vs. what's missing

Small credit unions often hand you an incomplete, mix-and-match pile of policies, so the
tool also answers the portfolio question: *across everything you gave me, which policies
does this credit union have, and which are missing?* Each compliance area lands in one of:

- **On file** — a standalone document is primarily about it.
- **Combined / no standalone** — it is only folded into a multi-topic document; confirm
  the coverage is deep enough or request a dedicated policy.
- **Missing** — nothing substantively covers it (if it is merely *mentioned* somewhere,
  that is noted as a hint).

**Not every area applies to every credit union.** Each area is tagged `core` (every CU is
expected to have it) or `conditional` (only if the CU does a given activity — **MBL** only
if it makes business loans, **SAFE** only with mortgage loan originators, **Overdraft**
only if it offers courtesy pay, **IRR** unless it qualifies for the small-CU exemption).
Missing **core** areas are listed as *request these*; missing **conditional** areas are
listed separately as *confirm whether this applies to you*. The tag lives in each ruleset
JSON (`"applicability"` / `"applies_if"`), so it is easy to adjust.

This appears in two places: the **Coverage** tab of the summary workbook, and the
plain-text **`Docs_to_Request_MISSING.txt`** checklist you can hand to the credit union.

## Project layout

```
CU Compliance Scan/
├─ main.py                 # CLI entry point
├─ reviewer/
│  ├─ config.py            # paths, OCR settings, thresholds, disclaimer
│  ├─ readers.py           # PDF (digital + OCR) and .docx text extraction
│  ├─ rules.py             # ruleset model + loader
│  ├─ engine.py            # classification + scoring + findings
│  ├─ coverage.py          # portfolio coverage map + "docs to request" checklist
│  ├─ annotate.py          # red review block (grouped by area) -> annotated copy
│  ├─ report.py            # summary .xlsx (Summary + Coverage + Suggestions)
│  └─ rulesets/*.json      # one expert-authored ruleset per area  ← edit these
├─ samples/make_samples.py # generates synthetic, PII-free demo docs
├─ tests/test_offline.py   # offline + scoring self-check
├─ input/   (git-ignored)  # drop documents here
└─ output/  (git-ignored)  # annotated copies + summary land here
```

## Verify it's offline & working

```bash
python tests/test_offline.py
```

Checks that no source file imports a networking module, that all 22 rulesets load and
their regexes compile, and that a keyword-complete document scores higher than an
empty one.

## Tuning the rules

The rulesets are deliberately tuned to **avoid false "missing" findings** (they
include synonyms for each element), but every credit union words its policies
differently. If the tool reports something as missing that your policy actually
covers, add your wording to that element's `detect.keywords_any` list in the relevant
`reviewer/rulesets/*.json`. To raise/lower how much an element affects the score,
change its `weight`.
