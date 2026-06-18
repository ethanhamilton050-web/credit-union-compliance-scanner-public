"""
Ruleset model + loader.

A *ruleset* is a JSON file under ``reviewer/rulesets/`` describing one compliance
area (e.g. BSA, OFAC). It is plain data — authored once by subject-matter experts —
so adding a new area is just dropping in another JSON file; no code changes needed.

This module turns those JSON files into typed objects and compiles their regexes
once at load time.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Pattern

from . import config


@dataclass
class Detector:
    """How to decide whether a required element is PRESENT in a document."""

    keywords_any: list[str] = field(default_factory=list)
    keywords_all: list[str] = field(default_factory=list)
    regex_any: list[str] = field(default_factory=list)
    min_any_hits: int = 1
    _compiled: list[Pattern] = field(default_factory=list, repr=False)

    def compile(self) -> "Detector":
        self._compiled = [re.compile(rx, re.IGNORECASE) for rx in self.regex_any]
        return self

    def matches(self, text_lower: str) -> bool:
        """text_lower must already be lowercased."""
        hits = sum(1 for kw in self.keywords_any if kw and kw.lower() in text_lower)
        hits += sum(1 for rx in self._compiled if rx.search(text_lower))
        # min_any_hits == 0 is valid: it means "match on keywords_all alone" (no OR
        # requirement). Anything negative is treated as 0.
        if hits < max(0, self.min_any_hits):
            return False
        # keywords_all are additional required substrings (AND semantics).
        for kw in self.keywords_all:
            if kw and kw.lower() not in text_lower:
                return False
        return True


@dataclass
class RequiredElement:
    id: str
    label: str
    description: str
    regulatory_cite: str
    weight: int
    detect: Detector
    suggestion_if_missing: str


@dataclass
class RedFlag:
    """A pattern whose PRESENCE is a negative finding (e.g. a wrong threshold)."""

    id: str
    label: str
    suggestion: str
    weight: int
    keywords_any: list[str] = field(default_factory=list)
    regex_any: list[str] = field(default_factory=list)
    _compiled: list[Pattern] = field(default_factory=list, repr=False)

    def compile(self) -> "RedFlag":
        self._compiled = [re.compile(rx, re.IGNORECASE) for rx in self.regex_any]
        return self

    def matches(self, text_lower: str) -> bool:
        if any(kw and kw.lower() in text_lower for kw in self.keywords_any):
            return True
        return any(rx.search(text_lower) for rx in self._compiled)


@dataclass
class DocMatch:
    filename_keywords: list[str] = field(default_factory=list)
    content_keywords: list[str] = field(default_factory=list)
    min_content_hits: int = 1

    def content_hits(self, text_lower: str) -> int:
        return sum(1 for kw in self.content_keywords if kw and kw.lower() in text_lower)

    def filename_hit(self, filename_lower: str) -> bool:
        return any(kw and kw.lower() in filename_lower for kw in self.filename_keywords)


@dataclass
class Ruleset:
    area_id: str
    area_name: str
    abbrev: str
    regulatory_basis: list[str]
    doc_match: DocMatch
    required_elements: list[RequiredElement]
    red_flags: list[RedFlag]
    scoring_notes: str = ""
    # Whether EVERY credit union is expected to have this policy ("core") or it only
    # applies if the CU does a particular activity ("conditional"). Drives how a missing
    # area is reported: "request this" vs "confirm whether it applies to you".
    applicability: str = "core"
    applies_if: str = ""  # human-readable condition, shown for conditional areas

    @property
    def is_conditional(self) -> bool:
        return self.applicability == "conditional"

    @property
    def possible_points(self) -> int:
        return sum(e.weight for e in self.required_elements) or 1


def _detector_from(d: dict) -> Detector:
    keywords_any = list(d.get("keywords_any", []))
    keywords_all = list(d.get("keywords_all", []))
    regex_any = list(d.get("regex_any", []))
    # min_any_hits defaults to 1 when there are "any" patterns to count. But if a detector
    # relies SOLELY on keywords_all (AND-only) the default must be 0, or it could never
    # match (0 hits < 1) — a silent always-missing footgun for ruleset authors. With no
    # patterns at all we keep 1, so an empty detector stays "missing" rather than matching
    # everything. An explicit min_any_hits in the JSON always wins.
    if keywords_any or regex_any:
        default_min = 1
    elif keywords_all:
        default_min = 0
    else:
        default_min = 1
    return Detector(
        keywords_any=keywords_any,
        keywords_all=keywords_all,
        regex_any=regex_any,
        min_any_hits=int(d.get("min_any_hits", default_min)),
    ).compile()


def ruleset_from_dict(data: dict) -> Ruleset:
    dm = data.get("doc_match", {}) or {}
    elements = []
    for e in data.get("required_elements", []):
        elements.append(
            RequiredElement(
                id=e["id"],
                label=e["label"],
                description=e.get("description", ""),
                regulatory_cite=e.get("regulatory_cite", ""),
                # Clamp into the valid 1..3 band so a hand-edited out-of-range weight can't
                # mislabel severity (e.g. a 5 falling through to the lowest label) or fall
                # outside the Critical/Important/Recommended finding counts.
                weight=max(1, min(3, int(e.get("weight", 2)))),
                detect=_detector_from(e.get("detect", {})),
                suggestion_if_missing=e.get("suggestion_if_missing", ""),
            )
        )
    red_flags = []
    for r in data.get("red_flags", []) or []:
        red_flags.append(
            RedFlag(
                id=r["id"],
                label=r["label"],
                suggestion=r.get("suggestion", ""),
                weight=max(1, min(3, int(r.get("weight", 2)))),
                keywords_any=list(r.get("keywords_any", [])),
                regex_any=list(r.get("regex_any", [])),
            ).compile()
        )
    return Ruleset(
        area_id=data["area_id"],
        area_name=data["area_name"],
        abbrev=data.get("abbrev", data["area_id"]),
        regulatory_basis=list(data.get("regulatory_basis", [])),
        doc_match=DocMatch(
            filename_keywords=list(dm.get("filename_keywords", [])),
            content_keywords=list(dm.get("content_keywords", [])),
            # Default to 1, but honor an explicit 0 (= "in scope on filename match alone").
            # The old `or 1` silently coerced a deliberate 0 back to 1. Negatives -> 0.
            min_content_hits=max(0, int(dm.get("min_content_hits", 1))),
        ),
        required_elements=elements,
        red_flags=red_flags,
        scoring_notes=data.get("scoring_notes", ""),
        applicability=(str(data.get("applicability", "core")).strip().lower() or "core"),
        applies_if=data.get("applies_if", ""),
    )


def load_rulesets(ruleset_dir: Path | None = None) -> list[Ruleset]:
    """Load and compile every ``*.json`` ruleset, sorted by area_id for stable order."""
    directory = Path(ruleset_dir) if ruleset_dir else config.RULESET_DIR
    rulesets: list[Ruleset] = []
    errors: list[str] = []
    for path in sorted(directory.glob("*.json")):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            rulesets.append(ruleset_from_dict(data))
        except Exception as exc:  # noqa: BLE001 - report and continue
            errors.append(f"{path.name}: {exc}")
    if errors:
        raise RuntimeError(
            "Failed to load ruleset(s):\n  " + "\n  ".join(errors)
        )
    if not rulesets:
        raise RuntimeError(
            f"No rulesets found in {directory}. Expected expert-authored *.json files."
        )
    return rulesets


def iter_all_regex(rulesets: Iterable[Ruleset]) -> Iterable[str]:
    """Yield every raw regex string (used by the offline self-check)."""
    for rs in rulesets:
        for el in rs.required_elements:
            yield from el.detect.regex_any
        for rf in rs.red_flags:
            yield from rf.regex_any
