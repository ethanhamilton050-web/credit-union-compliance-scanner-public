"""
Scoring engine.

Given a document's extracted text and the loaded rulesets, this:
  1. classifies which compliance areas the document is in scope for,
  2. checks each required element (present / missing),
  3. computes a score out of 5 per area and an overall score,
  4. collects prioritized, actionable suggestions (and red-flag findings).

All matching is plain, deterministic substring / regex work on lowercased text —
no network, no model.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import config
from .rules import RedFlag, RequiredElement, Ruleset


def round_half(x: float) -> float:
    """Round to the nearest 0.5 (so scores read 3, 3.5, 4 ...)."""
    return round(x * 2) / 2.0


def fmt_score(x: float) -> str:
    """Render a score with no trailing .0 (3.0 -> '3', 3.5 -> '3.5')."""
    x = round_half(x)
    return f"{x:.1f}".rstrip("0").rstrip(".")


@dataclass
class Finding:
    """One suggestion for the reviewer (a missing element or a red flag)."""

    area_abbrev: str
    area_name: str
    severity_weight: int
    label: str
    message: str
    citation: str
    kind: str  # "missing" | "red_flag"

    @property
    def severity_label(self) -> str:
        return config.WEIGHT_LABELS.get(self.severity_weight, "Recommended")


@dataclass
class AreaResult:
    ruleset: Ruleset
    in_scope: bool
    present_ids: list[str] = field(default_factory=list)
    missing_ids: list[str] = field(default_factory=list)
    earned: int = 0
    possible: int = 0
    red_flag_penalty: int = 0
    findings: list[Finding] = field(default_factory=list)
    filename_hit: bool = False
    content_hits: int = 0
    graded: bool = False  # counts toward scores + findings (set by topic gating)
    is_primary_topic: bool = False  # a main subject of THIS doc vs a combined-in secondary

    @property
    def strength(self) -> int:
        """How strongly the document matches this area (for primary-topic gating)."""
        return self.content_hits + (config.FILENAME_MATCH_BONUS if self.filename_hit else 0)

    @property
    def coverage_fraction(self) -> float:
        """Share of this area's required-element weight the document satisfies (0..1),
        AFTER red-flag penalties — the un-rounded basis for the area score."""
        if self.possible <= 0:
            return 0.0
        return max(0, self.earned - self.red_flag_penalty) / self.possible

    @property
    def raw_coverage_fraction(self) -> float:
        """Coverage BEFORE red-flag penalties. The topic gate uses this so that detecting
        a policy ERROR (a red flag) can never push an otherwise-covered secondary area
        below the grading floor — which would discard the red flag and hide the very
        problem it found. Penalties still reduce the numeric score, just not gradedness.
        """
        if self.possible <= 0:
            return 0.0
        return self.earned / self.possible

    @property
    def score_5(self) -> float:
        if self.possible <= 0:
            return 0.0
        earned_eff = max(0, self.earned - self.red_flag_penalty)
        return round_half(earned_eff / self.possible * config.SCORE_OUT_OF)


@dataclass
class DocumentResult:
    path: str
    name: str
    doc_format: str
    ocr_used: bool
    text_chars: int
    warnings: list[str] = field(default_factory=list)
    error: str = ""
    areas: list[AreaResult] = field(default_factory=list)

    # ---- aggregate views -------------------------------------------------------
    @property
    def scored_areas(self) -> list[AreaResult]:
        """Areas the document is graded on (after topic gating)."""
        return [a for a in self.areas if a.graded]

    @property
    def is_scored(self) -> bool:
        """True if at least one area was graded with weight to score against. When False,
        no compliance content was detected and the 0.0 overall is 'nothing to grade' — NOT
        a failing policy — so display layers should say 'not graded' rather than show red.
        """
        return any(a.possible > 0 for a in self.scored_areas)

    @property
    def mentioned_areas(self) -> list[AreaResult]:
        """In scope (keywords present) but not graded — a passing mention / likely gap."""
        return [a for a in self.areas if a.in_scope and not a.graded]

    @property
    def primary_areas(self) -> list[AreaResult]:
        uni = set(config.UNIVERSAL_AREA_IDS)
        return [a for a in self.scored_areas
                if a.is_primary_topic and a.ruleset.area_id not in uni]

    @property
    def secondary_areas(self) -> list[AreaResult]:
        """Graded areas folded into this (combined) document but not its main subject."""
        uni = set(config.UNIVERSAL_AREA_IDS)
        return [a for a in self.scored_areas
                if not a.is_primary_topic and a.ruleset.area_id not in uni]

    def covered_summary(self) -> str:
        """One-line 'what this document covers' for the review header."""
        prim = sorted(a.ruleset.abbrev for a in self.primary_areas)
        sec = sorted(a.ruleset.abbrev for a in self.secondary_areas)
        parts = []
        if prim:
            parts.append(("primarily " if sec else "") + ", ".join(prim))
        if sec:
            parts.append("also covers " + ", ".join(sec))
        return "; ".join(parts) if parts else "general policy governance only"

    def findings_grouped(self) -> "list[tuple[AreaResult, list[Finding]]]":
        """Findings organised by area (primary topics first, governance last) so the
        review block shows which issues belong to which policy area."""
        uni = set(config.UNIVERSAL_AREA_IDS)

        def rank(a: AreaResult) -> int:
            if a.ruleset.area_id in uni:
                return 2
            return 0 if a.is_primary_topic else 1

        groups: list[tuple[AreaResult, list[Finding]]] = []
        for a in sorted(self.scored_areas, key=lambda a: (rank(a), a.ruleset.abbrev)):
            fs = sorted(a.findings, key=lambda f: (-f.severity_weight, f.kind, f.label))
            if fs:
                groups.append((a, fs))
        return groups

    @property
    def overall_score_5(self) -> float:
        total_possible = sum(a.possible for a in self.scored_areas)
        if total_possible <= 0:
            return 0.0
        total_earned = sum(max(0, a.earned - a.red_flag_penalty) for a in self.scored_areas)
        return round_half(total_earned / total_possible * config.SCORE_OUT_OF)

    @property
    def findings(self) -> list[Finding]:
        out: list[Finding] = []
        for a in self.scored_areas:
            out.extend(a.findings)
        # Critical first, then by area; missing before red-flags within a tier.
        out.sort(key=lambda f: (-f.severity_weight, f.area_abbrev, f.kind, f.label))
        return out

    def count_by_severity(self, weight: int) -> int:
        return sum(1 for f in self.findings if f.severity_weight == weight)


def _evaluate_element(el: RequiredElement, text_lower: str) -> bool:
    return el.detect.matches(text_lower)


def _evaluate_red_flag(rf: RedFlag, text_lower: str) -> bool:
    return rf.matches(text_lower)


def evaluate_area(rs: Ruleset, text_lower: str, filename_lower: str) -> AreaResult:
    """Score a single compliance area against the document text."""
    content_hits = rs.doc_match.content_hits(text_lower)
    filename_hit = rs.doc_match.filename_hit(filename_lower)
    # min_content_hits == 0 means "in scope on filename match ALONE" (rules.py):
    # the content path is off, not always-on (`hits >= 0` was vacuously true
    # and would have put every document in scope for that area).
    min_hits = rs.doc_match.min_content_hits
    in_scope = filename_hit or (min_hits > 0 and content_hits >= min_hits)

    result = AreaResult(
        ruleset=rs, in_scope=in_scope, filename_hit=filename_hit, content_hits=content_hits
    )
    if not in_scope:
        return result

    for el in rs.required_elements:
        result.possible += el.weight
        if _evaluate_element(el, text_lower):
            result.present_ids.append(el.id)
            result.earned += el.weight
        else:
            result.missing_ids.append(el.id)
            result.findings.append(
                Finding(
                    area_abbrev=rs.abbrev,
                    area_name=rs.area_name,
                    severity_weight=el.weight,
                    label=el.label,
                    message=el.suggestion_if_missing or f"Add coverage for: {el.label}.",
                    citation=el.regulatory_cite,
                    kind="missing",
                )
            )

    for rf in rs.red_flags:
        if _evaluate_red_flag(rf, text_lower):
            result.red_flag_penalty += rf.weight
            result.findings.append(
                Finding(
                    area_abbrev=rs.abbrev,
                    area_name=rs.area_name,
                    severity_weight=rf.weight,
                    label=f"Possible error — {rf.label}",
                    message=rf.suggestion,
                    citation="; ".join(rs.regulatory_basis),
                    kind="red_flag",
                )
            )

    return result


def evaluate_document(
    *,
    path: str,
    name: str,
    text: str,
    doc_format: str,
    ocr_used: bool,
    rulesets: list[Ruleset],
    warnings: list[str] | None = None,
    error: str = "",
) -> DocumentResult:
    """Run every ruleset against one document and assemble the result."""
    text_lower = (text or "").lower()
    filename_lower = name.lower()

    doc = DocumentResult(
        path=path,
        name=name,
        doc_format=doc_format,
        ocr_used=ocr_used,
        text_chars=len(text or ""),
        warnings=list(warnings or []),
        error=error,
    )
    if error:
        return doc

    for rs in rulesets:
        doc.areas.append(evaluate_area(rs, text_lower, filename_lower))

    # Topic gating: decide which in-scope areas the document is actually GRADED on.
    # An area is graded when it is universal, the document's DOMINANT topic (so a policy
    # is always graded on what it is mainly about), or the document SUBSTANTIVELY covers
    # it (>= SECONDARY_COVERAGE_FLOOR of its element weight). That last branch is what
    # lets a single COMBINED policy be graded on every area it really covers, while a
    # passing mention of another area's topic is left out of grading — and reported as a
    # coverage gap instead of flooding the document with irrelevant suggestions.
    universal = set(config.UNIVERSAL_AREA_IDS)
    in_scope_areas = [a for a in doc.areas if a.in_scope]
    top_strength = max(
        (a.strength for a in in_scope_areas if a.ruleset.area_id not in universal),
        default=0,
    )
    primary_cut = top_strength * config.PRIMARY_MATCH_RATIO
    for a in in_scope_areas:
        if a.ruleset.area_id in universal:
            a.graded = True
            a.is_primary_topic = False
            continue
        dominant = top_strength > 0 and a.strength >= top_strength
        substantive = a.raw_coverage_fraction >= config.SECONDARY_COVERAGE_FLOOR
        a.graded = dominant or substantive
        a.is_primary_topic = a.graded and top_strength > 0 and a.strength >= primary_cut

    substantive_areas = [
        a for a in doc.scored_areas if a.ruleset.area_id not in universal
    ]
    if not substantive_areas:
        doc.warnings.append(
            "Matched only general policy-governance checks — no specific compliance "
            "topic was detected. If this is a topic policy (BSA, OFAC, lending, etc.), "
            "its wording may be unusual; consider adding terms or a ruleset for it."
        )
    mentioned = sorted({
        a.ruleset.abbrev for a in doc.mentioned_areas
        if a.ruleset.area_id not in universal
    })
    if mentioned:
        doc.warnings.append(
            "Referenced but not graded here (mentioned without substantive coverage): "
            + ", ".join(mentioned)
            + ". If this document is meant to cover one of these, expand it; otherwise "
            "the coverage report lists it among policies to confirm or request."
        )
    if doc.text_chars < 200 and not error:
        doc.warnings.append(
            "Very little text was extracted; if this is a scanned PDF, run on a host "
            "with OCR (Tesseract + poppler) installed for an accurate review."
        )
    return doc
