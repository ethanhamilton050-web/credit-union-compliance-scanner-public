"""
Offline document readers.

Extracts plain text from the three formats a credit union actually hands over:
  * digital PDFs           -> pdfplumber (text layer)
  * scanned / image PDFs   -> Tesseract OCR (optional; auto-skipped if unavailable)
  * Word .docx             -> python-docx (paragraphs + table cells)
  * .txt                   -> read as-is (convenience)

Nothing here touches the network. OCR is the ONLY optional dependency: if pytesseract
/ pdf2image or the Tesseract / poppler binaries are missing (as in a plain Linux
container), scanned PDFs degrade to "no text extracted" with a clear warning rather
than crashing. On the Windows credit-union host where those tools are installed, OCR
runs automatically.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path

from . import config

# --- pdfplumber is a hard requirement (digital PDFs) ----------------------------------
try:
    import pdfplumber  # type: ignore
    _HAVE_PDFPLUMBER = True
except Exception:  # noqa: BLE001
    _HAVE_PDFPLUMBER = False

# --- python-docx is a hard requirement (.docx) ----------------------------------------
try:
    import docx  # type: ignore
    _HAVE_DOCX = True
except Exception:  # noqa: BLE001
    _HAVE_DOCX = False

# --- OCR stack is OPTIONAL ------------------------------------------------------------
_HAVE_OCR_LIBS = False
try:
    import pytesseract  # type: ignore
    from pdf2image import convert_from_path  # type: ignore
    from PIL import ImageOps  # type: ignore

    _HAVE_OCR_LIBS = True
except Exception:  # noqa: BLE001
    _HAVE_OCR_LIBS = False


@dataclass
class ReadResult:
    path: str
    name: str
    doc_format: str          # "pdf-digital" | "pdf-ocr" | "docx" | "txt"
    text: str = ""
    ocr_used: bool = False
    warnings: list[str] = field(default_factory=list)
    error: str = ""


# --------------------------------------------------------------------------------------
# OCR availability + helpers
# --------------------------------------------------------------------------------------
def _tesseract_binary() -> str | None:
    """Resolve the Tesseract binary: configured path first, then PATH."""
    if os.path.exists(config.TESSERACT_PATH):
        return config.TESSERACT_PATH
    return shutil.which("tesseract")


def _poppler_path() -> str | None:
    """Resolve poppler's bin dir for pdf2image (None = rely on PATH).

    Order: the configured/env path, then a glob of the standard Windows install layout
    (poppler ships as versioned, manually-extracted zips with no canonical location),
    newest match first, then None so pdf2image falls back to poppler on PATH.
    """
    if config.POPPLER_PATH and os.path.isdir(config.POPPLER_PATH):
        return config.POPPLER_PATH
    for base in (r"C:\Program Files", r"C:\Program Files (x86)"):
        matches = (
            glob.glob(os.path.join(base, "poppler-*", "Library", "bin"))
            + glob.glob(os.path.join(base, "poppler-*", "bin"))
        )
        def _ver_key(p: str) -> tuple[int, ...]:
            mver = re.search(r"poppler-([0-9][0-9.]*)", p)
            if not mver:
                return ()
            return tuple(int(part) for part in mver.group(1).split(".") if part.isdigit())

        existing = [m for m in matches if os.path.isdir(m)]
        if existing:
            return max(existing, key=_ver_key)  # highest parsed version -> newest install
    return None  # pdf2image will use poppler on PATH if present


def _poppler_available() -> bool:
    """True if poppler's PDF rasterizer can be found (configured dir, glob match, or PATH).

    pdf2image shells out to poppler (pdftoppm/pdfinfo) to turn PDF pages into images, so
    OCR cannot run without it — checking only Tesseract would falsely report OCR as ready.
    """
    if _poppler_path() is not None:
        return True
    return shutil.which("pdftoppm") is not None or shutil.which("pdfinfo") is not None


def poppler_status() -> str:
    """Human-readable poppler resolution, for the startup diagnostic line."""
    path = _poppler_path()
    if path:
        return path
    if shutil.which("pdftoppm") or shutil.which("pdfinfo"):
        return "found on PATH"
    return "NOT FOUND"


def ocr_available() -> bool:
    """True only if the OCR libraries AND both native binaries (Tesseract + poppler)
    are present. poppler is required to rasterize PDF pages; without it OCR can't run."""
    return _HAVE_OCR_LIBS and _tesseract_binary() is not None and _poppler_available()


def _ocr_pdf(path: str) -> tuple[str, list[str]]:
    """OCR every page of a PDF. Returns (text, warnings)."""
    warnings: list[str] = []
    binary = _tesseract_binary()
    if binary:
        pytesseract.pytesseract.tesseract_cmd = binary
    chunks: list[str] = []
    try:
        kwargs = {"dpi": config.OCR_DPI}
        poppler = _poppler_path()
        if poppler:
            kwargs["poppler_path"] = poppler
        images = convert_from_path(path, **kwargs)
    except Exception as exc:  # noqa: BLE001
        return "", [f"OCR could not rasterize the PDF (poppler issue?): {exc}"]

    for i, image in enumerate(images):
        try:
            gray = image.convert("L")
            gray = ImageOps.autocontrast(gray, cutoff=2)
            chunks.append(pytesseract.image_to_string(gray) or "")
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"OCR failed on page {i + 1}: {exc}")
    return "\n".join(chunks), warnings


# --------------------------------------------------------------------------------------
# Per-format readers
# --------------------------------------------------------------------------------------
def _read_pdf(path: str, allow_ocr: bool) -> ReadResult:
    name = os.path.basename(path)
    res = ReadResult(path=path, name=name, doc_format="pdf-digital")
    if not _HAVE_PDFPLUMBER:
        res.error = "pdfplumber is not installed; cannot read PDFs."
        return res

    pages_text: list[str] = []
    low_text_pages = 0
    try:
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                t = page.extract_text() or ""
                pages_text.append(t)
                if len(t.strip()) < config.MIN_CHARS_PER_PAGE_BEFORE_OCR:
                    low_text_pages += 1
            page_count = len(pdf.pages)
    except Exception as exc:  # noqa: BLE001
        res.error = f"Could not open PDF: {exc}"
        return res

    digital_text = "\n".join(pages_text)
    # A majority of pages with little/no extractable text means scanned/image pages are
    # present. We key OCR on THIS (not on total character count): a typed cover page in
    # front of a scanned body can push the digital character count high while the actual
    # policy body is still an un-read image. The old "< 200 chars total" gate silently
    # dropped those body pages and scored the document as cover-sheet-only.
    looks_scanned = page_count > 0 and low_text_pages >= max(1, page_count // 2)

    if looks_scanned:
        scan_note = (
            f"{low_text_pages} of {page_count} page(s) have little or no extractable "
            "text and appear to be scanned images."
        )
        if not allow_ocr:
            res.text = digital_text
            res.warnings.append(scan_note + " OCR was disabled (--no-ocr), so those "
                                "pages were not read.")
            return res
        if not ocr_available():
            res.text = digital_text
            res.warnings.append(
                scan_note + " OCR is unavailable here (Tesseract/poppler not found), so "
                "those pages were NOT read. Run on a host with OCR installed for an "
                "accurate review of this document."
            )
            return res
        ocr_text, ocr_warnings = _ocr_pdf(path)
        res.warnings.extend(ocr_warnings)
        # Only label the document as OCR'd when OCR actually recovered more text than the
        # digital layer. If poppler/Tesseract produced nothing, keep it 'pdf-digital' and
        # warn — never claim a scanned doc was read when it wasn't.
        if len(ocr_text) > len(digital_text):
            res.doc_format = "pdf-ocr"
            res.ocr_used = True
            res.text = ocr_text
        else:
            res.text = digital_text
            res.warnings.append(
                scan_note + " OCR ran but recovered no additional text (it may have "
                "failed); those pages were not read."
            )
        return res

    res.text = digital_text
    return res


def _read_docx(path: str) -> ReadResult:
    name = os.path.basename(path)
    res = ReadResult(path=path, name=name, doc_format="docx")
    if not _HAVE_DOCX:
        res.error = "python-docx is not installed; cannot read .docx files."
        return res
    try:
        document = docx.Document(path)
    except Exception as exc:  # noqa: BLE001
        res.error = f"Could not open .docx: {exc}"
        return res

    parts = [p.text for p in document.paragraphs]
    for table in document.tables:
        for row in table.rows:
            parts.append(" ".join(cell.text for cell in row.cells))
    res.text = "\n".join(parts)
    return res


def _read_txt(path: str) -> ReadResult:
    name = os.path.basename(path)
    res = ReadResult(path=path, name=name, doc_format="txt")
    try:
        raw = Path(path).read_bytes()
    except Exception as exc:  # noqa: BLE001
        res.error = f"Could not read text file: {exc}"
        return res
    # Windows-authored .txt (Notepad, paste-from-Word) is frequently cp1252, where smart
    # quotes and em/en-dashes are single bytes that are invalid UTF-8. Try UTF-8 (strip a
    # BOM) first, then cp1252, before lossy replacement — so punctuation that load-bearing
    # regexes rely on (e.g. an em-dash in a "DRAFT — NOT FOR distribution" flag) survives.
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            res.text = raw.decode(encoding)
            return res
        except (UnicodeDecodeError, LookupError):
            continue
    res.text = raw.decode("utf-8", errors="replace")
    return res


def read_document(path: str, allow_ocr: bool = True) -> ReadResult:
    """Dispatch on extension and return extracted text + metadata."""
    ext = Path(path).suffix.lower()
    if ext == ".pdf":
        return _read_pdf(path, allow_ocr=allow_ocr)
    if ext == ".docx":
        return _read_docx(path)
    if ext == ".txt":
        return _read_txt(path)
    return ReadResult(
        path=path,
        name=os.path.basename(path),
        doc_format=ext.lstrip(".") or "unknown",
        error=f"Unsupported file type '{ext}'. Supported: {sorted(config.SUPPORTED_EXTENSIONS)}.",
    )
