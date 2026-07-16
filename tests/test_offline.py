#!/usr/bin/env python3
"""
Offline self-check for CU Compliance Scan.

Runs as a plain script (``python tests/test_offline.py``) or under pytest. It proves
the two things that matter most for a financial-institution tool:

  1. NO NETWORK: none of this package's own source files import a networking module.
  2. The rulesets all load + compile, and the scoring engine produces sane numbers
     on synthetic text (a "good" doc scores high, an "empty" doc scores low).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from reviewer import config                            # noqa: E402
from reviewer.engine import evaluate_document          # noqa: E402
from reviewer.rules import iter_all_regex, load_rulesets  # noqa: E402

# Networking modules that must NEVER appear in our own source.
FORBIDDEN = [
    "requests", "httpx", "aiohttp", "urllib", "urllib2", "urllib3",
    "http.client", "httplib", "socket", "ftplib", "smtplib", "telnetlib",
    "websocket", "openai", "anthropic", "boto3", "google.cloud",
]
_OUR_SOURCE = list((ROOT / "reviewer").glob("*.py")) + [ROOT / "main.py"] + list(
    (ROOT / "samples").glob("*.py")
)


def test_no_network_imports() -> None:
    pattern = re.compile(
        r"^\s*(?:import|from)\s+(" + "|".join(re.escape(m) for m in FORBIDDEN) + r")\b",
        re.MULTILINE,
    )
    offenders = []
    for path in _OUR_SOURCE:
        text = path.read_text(encoding="utf-8")
        for m in pattern.finditer(text):
            offenders.append(f"{path.name}: {m.group(0).strip()}")
    assert not offenders, "Networking import found in offline tool:\n" + "\n".join(offenders)


def test_rulesets_load_and_compile() -> None:
    rulesets = load_rulesets()
    # Every *.json in the rulesets dir must load — a silently dropped file (deleted /
    # renamed) means a compliance area is no longer scored, which this must catch.
    json_files = list(config.RULESET_DIR.glob("*.json"))
    assert len(rulesets) == len(json_files) >= 20, (len(rulesets), len(json_files))
    # Every regex must be valid (load_rulesets already compiles them; re-check loudly).
    for rx in iter_all_regex(rulesets):
        re.compile(rx)
    # Every required element must carry a weight and a suggestion.
    for rs in rulesets:
        assert rs.required_elements, f"{rs.area_id} has no required elements"
        for el in rs.required_elements:
            assert el.weight in (1, 2, 3), f"{rs.area_id}:{el.id} bad weight {el.weight}"
            assert el.suggestion_if_missing, f"{rs.area_id}:{el.id} missing suggestion"


def test_scoring_high_vs_low() -> None:
    rulesets = load_rulesets()
    bsa = next(rs for rs in rulesets if rs.area_id == "bsa")

    # Build "good" text by concatenating one keyword for every BSA element.
    good_terms = []
    for el in bsa.required_elements:
        if el.detect.keywords_any:
            good_terms.append(el.detect.keywords_any[0])
    good_text = "bank secrecy act suspicious activity currency transaction report " + " ".join(good_terms)

    good = evaluate_document(
        path="good.txt", name="bsa_policy.txt", text=good_text,
        doc_format="txt", ocr_used=False, rulesets=rulesets,
    )
    empty = evaluate_document(
        path="empty.txt", name="bsa_policy.txt", text="bank secrecy act program member",
        doc_format="txt", ocr_used=False, rulesets=rulesets,
    )
    bsa_good = next(a for a in good.areas if a.ruleset.area_id == "bsa")
    bsa_empty = next(a for a in empty.areas if a.ruleset.area_id == "bsa")
    assert bsa_good.in_scope and bsa_empty.in_scope
    assert bsa_good.score_5 > bsa_empty.score_5, (bsa_good.score_5, bsa_empty.score_5)
    assert bsa_good.score_5 >= 4.0, f"keyword-complete BSA doc scored only {bsa_good.score_5}"
    assert 0.0 <= empty.overall_score_5 <= 5.0


def _text_covering(area, frac: float = 1.0) -> str:
    """Synthetic text that satisfies ~frac of an area's required elements."""
    terms = list(area.doc_match.content_keywords)
    for el in area.required_elements[: int(len(area.required_elements) * frac)]:
        if el.detect.keywords_any:
            terms.append(el.detect.keywords_any[0])
        terms.extend(el.detect.keywords_all)
    return " ".join(terms)


def test_applicability_classification() -> None:
    rulesets = load_rulesets()
    conditional = {rs.area_id for rs in rulesets if rs.is_conditional}
    assert conditional == {"mbl", "irr", "overdraft", "safe_act"}, conditional
    for rs in rulesets:
        assert rs.applicability in ("core", "conditional"), rs.area_id
        if rs.is_conditional:
            assert rs.applies_if, f"{rs.area_id} is conditional but has no applies_if text"


def test_combined_policy_graded_on_every_real_area() -> None:
    from reviewer.coverage import build_coverage

    rulesets = load_rulesets()
    by_id = {rs.area_id: rs for rs in rulesets}
    text = " \n ".join(_text_covering(by_id[a]) for a in ("bsa", "ofac", "cip"))
    doc = evaluate_document(
        path="m.txt", name="Compliance_Manual.txt", text=text,
        doc_format="txt", ocr_used=False, rulesets=rulesets,
    )
    graded = {a.ruleset.area_id for a in doc.scored_areas}
    assert {"bsa", "ofac", "cip"} <= graded, graded
    cov = {c.area_id: c for c in build_coverage([doc], rulesets)}
    # All folded into one multi-topic document -> "combined", not "covered" or "missing".
    for a in ("bsa", "ofac", "cip"):
        assert cov[a].status == "combined", (a, cov[a].status)


def test_incidental_mention_not_graded_and_reported_missing() -> None:
    # A standalone OFAC policy that only *names* BSA must not be graded as a BSA program,
    # and BSA must still be reported missing for that credit union.
    from reviewer.coverage import build_coverage

    rulesets = load_rulesets()
    by_id = {rs.area_id: rs for rs in rulesets}
    text = _text_covering(by_id["ofac"], 1.0) + " bank secrecy act bsa suspicious activity"
    doc = evaluate_document(
        path="o.txt", name="OFAC_Policy.txt", text=text,
        doc_format="txt", ocr_used=False, rulesets=rulesets,
    )
    graded = {a.ruleset.area_id for a in doc.scored_areas}
    assert "ofac" in graded
    assert "bsa" not in graded, "an incidental BSA mention should not be graded as a BSA policy"
    cov = {c.area_id: c for c in build_coverage([doc], rulesets)}
    assert cov["bsa"].status == "missing"


def test_min_content_hits_zero_means_filename_only() -> None:
    # rules.py documents min_content_hits=0 as "in scope on filename match alone".
    # The old `hits >= 0` comparison was vacuously true, silently putting EVERY
    # document in scope for such an area — no ruleset uses 0 today, but the
    # first one that does must get the documented behavior, not the trap.
    from dataclasses import replace

    from reviewer.engine import evaluate_area

    rulesets = load_rulesets()
    bsa = next(rs for rs in rulesets if rs.area_id == "bsa")
    fn_only = replace(bsa, doc_match=replace(bsa.doc_match, min_content_hits=0))
    off = evaluate_area(fn_only, "totally unrelated lending text", "loan_policy.txt")
    assert not off.in_scope, "min_content_hits=0 put an unrelated document in scope"
    kw = fn_only.doc_match.filename_keywords[0]
    on = evaluate_area(fn_only, "totally unrelated lending text", f"{kw}_policy.txt")
    assert on.in_scope, "filename match alone should bring the document in scope"


def test_coverage_buckets_and_request_list() -> None:
    import tempfile

    from reviewer.coverage import build_coverage, write_request_list

    rulesets = load_rulesets()
    by_id = {rs.area_id: rs for rs in rulesets}
    doc = evaluate_document(
        path="o.txt", name="OFAC_Policy.txt", text=_text_covering(by_id["ofac"], 1.0),
        doc_format="txt", ocr_used=False, rulesets=rulesets,
    )
    coverage = build_coverage([doc], rulesets)
    by_area = {c.area_id: c for c in coverage}

    assert by_area["ofac"].status == "covered"          # standalone OFAC policy
    assert by_area["bsa"].is_missing_core               # core, absent
    assert by_area["mbl"].is_missing_conditional        # conditional, absent
    assert by_area["governance"].status == "universal"  # not a separate policy to have

    out_dir = tempfile.mkdtemp()
    path = write_request_list(coverage, [doc], out_dir)
    body = Path(path).read_text(encoding="utf-8")
    for needle in (
        "DOCUMENTS TO REQUEST / MISSING",
        "MISSING — REQUEST THESE",
        "CONFIRM WHETHER THIS APPLIES TO YOU",
        "ON FILE",
        "OFAC",
    ):
        assert needle in body, needle


def _run_all() -> int:
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS  {fn.__name__}")
        except AssertionError as exc:
            failed += 1
            print(f"FAIL  {fn.__name__}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"ERROR {fn.__name__}: {type(exc).__name__}: {exc}")
    print(f"\n{len(fns) - failed}/{len(fns)} checks passed.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(_run_all())
