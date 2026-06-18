"""
Portfolio coverage — the "what does this credit union HAVE, and what is MISSING?"
view across a whole set of policy documents (one credit union per run).

The per-document engine answers "how good is this policy?". This module rolls those
per-document results up across the entire folder and, for every compliance area, decides
whether the credit union has it as a:

  * "covered"   — a standalone document is primarily about it,
  * "combined"  — it is graded only as a secondary topic folded into a multi-topic doc,
  * "missing"   — no document substantively covers it (it may still be *mentioned*),
  * "universal" — applies to every document (governance); not a separate policy to have.

It also writes the plain-text "Docs to request / missing" checklist an auditor can hand
to the credit union. 100% offline — pure aggregation of the engine's existing results.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import config
from .engine import DocumentResult, fmt_score
from .rules import Ruleset


@dataclass
class AreaCoverage:
    area_id: str
    abbrev: str
    area_name: str
    applicability: str  # "core" | "conditional"
    applies_if: str
    status: str  # "covered" | "combined" | "missing" | "universal"
    covered_by: list[str] = field(default_factory=list)   # docs that GRADE this area
    mentioned_in: list[str] = field(default_factory=list)  # docs that mention but don't cover it
    best_score: float | None = None  # best area score among grading docs
    basis: str = ""  # short regulatory basis (for the request list)

    @property
    def is_missing(self) -> bool:
        return self.status == "missing"

    @property
    def is_missing_core(self) -> bool:
        return self.status == "missing" and self.applicability == "core"

    @property
    def is_missing_conditional(self) -> bool:
        return self.status == "missing" and self.applicability == "conditional"


def _short_basis(rs: Ruleset) -> str:
    """First (primary) regulatory citation, for the request list."""
    return rs.regulatory_basis[0] if rs.regulatory_basis else ""


def build_coverage(
    results: list[DocumentResult], rulesets: list[Ruleset]
) -> list[AreaCoverage]:
    """Aggregate per-document results into one coverage row per compliance area."""
    docs = [d for d in results if not d.error]
    universal = set(config.UNIVERSAL_AREA_IDS)
    out: list[AreaCoverage] = []

    for rs in sorted(rulesets, key=lambda r: r.abbrev):
        grading: list[tuple[str, float]] = []  # (doc, score)
        mentions: list[str] = []
        dedicated = False  # a standalone document exists whose sole subject is this area
        for d in docs:
            ar = next((a for a in d.areas if a.ruleset.area_id == rs.area_id), None)
            if ar is None:
                continue
            if ar.graded:
                grading.append((d.name, ar.score_5))
                primary_ids = [a.ruleset.area_id for a in d.primary_areas]
                if ar.is_primary_topic and primary_ids == [rs.area_id]:
                    dedicated = True  # this doc is essentially a standalone policy for it
            elif ar.in_scope:
                mentions.append(d.name)

        covered_by = sorted(g[0] for g in grading)
        best = max((g[1] for g in grading), default=None)

        if rs.area_id in universal:
            status = "universal"
        elif dedicated:
            status = "covered"
        elif grading:
            status = "combined"  # only ever folded into a multi-topic document
        else:
            status = "missing"

        out.append(
            AreaCoverage(
                area_id=rs.area_id,
                abbrev=rs.abbrev,
                area_name=rs.area_name,
                applicability=rs.applicability,
                applies_if=rs.applies_if,
                status=status,
                covered_by=covered_by,
                mentioned_in=sorted(set(mentions)),
                best_score=best,
                basis=_short_basis(rs),
            )
        )
    return out


# --------------------------------------------------------------------------------------
# Coverage tallies (used by the console summary and the request list)
# --------------------------------------------------------------------------------------
def _bucket(coverage: list[AreaCoverage]) -> dict[str, list[AreaCoverage]]:
    areas = [c for c in coverage if c.status != "universal"]
    core = [c for c in areas if c.applicability == "core"]
    return {
        "areas": areas,
        "core": core,
        "core_present": [c for c in core if c.status in ("covered", "combined")],
        "covered": sorted((c for c in areas if c.status == "covered"), key=lambda c: c.area_name),
        "combined": sorted((c for c in areas if c.status == "combined"), key=lambda c: c.area_name),
        "missing_core": sorted((c for c in core if c.status == "missing"), key=lambda c: c.area_name),
        "missing_conditional": sorted(
            (c for c in areas if c.is_missing_conditional), key=lambda c: c.area_name
        ),
    }


# --------------------------------------------------------------------------------------
# The "Docs to request / missing" notepad checklist
# --------------------------------------------------------------------------------------
def write_request_list(
    coverage: list[AreaCoverage],
    results: list[DocumentResult],
    output_dir: str,
    *,
    source_label: str = "this credit union",
) -> str:
    """Write the plain-text request/missing checklist; return its path."""
    b = _bucket(coverage)
    n_docs = sum(1 for d in results if not d.error)
    n_err = sum(1 for d in results if d.error)
    bar = "=" * 78
    sub = "-" * 78
    out_of = config.SCORE_OUT_OF

    L: list[str] = [bar, "CU COMPLIANCE SCAN  —  DOCUMENTS TO REQUEST / MISSING", bar]
    L.append(f"Policy set reviewed for: {source_label}")
    L.append(
        f"Documents read: {n_docs}"
        + (f"   ({n_err} could not be read)" if n_err else "")
    )
    L.append(f"Core policy areas present: {len(b['core_present'])} of {len(b['core'])}")
    L += [
        "",
        "Completeness aid, NOT legal advice. This lists which policy areas appear in the",
        "documents provided and which appear to be missing; confirm every item with your",
        "compliance officer.   [ ] = action needed     [x] = on file",
        "",
    ]

    # 1) Missing core --------------------------------------------------------------
    L += [sub, f"1)  MISSING — REQUEST THESE  ({len(b['missing_core'])})",
          "    Every credit union is expected to maintain these; none were found.", sub]
    if b["missing_core"]:
        for c in b["missing_core"]:
            L.append(f"[ ] {c.area_name}  ({c.abbrev})")
            if c.basis:
                L.append(f"        Basis: {c.basis}")
            if c.mentioned_in:
                L.append(
                    "        Note: referenced in "
                    + ", ".join(c.mentioned_in)
                    + " but no substantive policy was found — likely needs a standalone policy."
                )
            L.append("")
    else:
        L += ["    None — every core policy area is accounted for.", ""]

    # 2) Combined / no standalone --------------------------------------------------
    L += [sub,
          f"2)  COVERED BUT COMBINED / NO STANDALONE POLICY — REVIEW DEPTH  ({len(b['combined'])})",
          "    Folded into a multi-topic document; confirm the coverage is detailed",
          "    enough or request a dedicated standalone policy.", sub]
    if b["combined"]:
        for c in b["combined"]:
            score = f"   (best score {fmt_score(c.best_score)}/{out_of})" if c.best_score is not None else ""
            L.append(f"[ ] {c.area_name}  ({c.abbrev}){score}")
            L.append("        Found inside: " + ", ".join(c.covered_by))
            L.append("")
    else:
        L += ["    None.", ""]

    # 3) Conditional, not found ----------------------------------------------------
    L += [sub,
          f"3)  NOT FOUND — CONFIRM WHETHER THIS APPLIES TO YOU  ({len(b['missing_conditional'])})",
          "    Only required if the credit union does the activity noted.", sub]
    if b["missing_conditional"]:
        for c in b["missing_conditional"]:
            L.append(f"[ ] {c.area_name}  ({c.abbrev})")
            if c.applies_if:
                L.append(f"        Applies if: {c.applies_if}")
            if c.basis:
                L.append(f"        Basis: {c.basis}")
            L.append("")
    else:
        L += ["    None.", ""]

    # 4) On file -------------------------------------------------------------------
    L += [sub, f"4)  ON FILE — POLICY FOUND  ({len(b['covered'])})", sub]
    if b["covered"]:
        for c in b["covered"]:
            score = f"  ({fmt_score(c.best_score)}/{out_of})" if c.best_score is not None else ""
            L.append(f"[x] {c.area_name}  ({c.abbrev}){score}  —  " + ", ".join(c.covered_by))
    else:
        L.append("    None.")

    L += ["", bar, config.DISCLAIMER, bar]

    body = "\n".join(L) + "\n"
    path = Path(output_dir) / config.REQUEST_LIST_NAME
    try:
        path.write_text(body, encoding="utf-8")
        return str(path)
    except OSError:
        # Locked (e.g. open in an editor) — write a timestamped copy rather than crash.
        from datetime import datetime
        stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        alt = path.with_name(f"{path.stem}_{stamp}{path.suffix}")
        alt.write_text(body, encoding="utf-8")  # if this fails too, let it propagate
        return str(alt)
