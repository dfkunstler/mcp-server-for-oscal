"""Candidates, reviews and the published findings bundle (#65, design decision 2).

* ``candidates.json`` is pure detector output, so a test can regenerate it and compare bytes.
* ``reviews.yaml`` holds what a person decided, tied to a candidate key and content digest.
* ``findings.json`` is the shipped join of the accepted candidates with their reviews, with the
  OSCAL release and the SHA-256 of each NIST file the detectors read. It holds no server version
  and no date, so it is the same on every run.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import yaml

from bin.nist_findings.keys import (
    CLASSES,
    DATATYPES_FILE,
    Candidate,
)
from bin.nist_findings.rules import (
    SCHEMA_DIR,
    Context,
    run_f1,
    run_f2,
    run_f3,
    run_f4,
)
from mcp_server_for_oscal.tools.json_schema_index import project, resolve_pointer
from mcp_server_for_oscal.tools.utils import oscal_version_from_schema

if TYPE_CHECKING:
    from collections.abc import Iterable

REPO_ROOT: Final = Path(__file__).resolve().parents[2]
DATA_DIR: Final = REPO_ROOT / "data" / "nist_findings"
CANDIDATES_FILE: Final = DATA_DIR / "candidates.json"
REVIEWS_FILE: Final = DATA_DIR / "reviews.yaml"
FINDINGS_DIR: Final = SCHEMA_DIR / "oscal_findings"
FINDINGS_FILE: Final = FINDINGS_DIR / "findings.json"
DECISIONS: Final = ("accepted", "rejected")


class DuplicateKeyError(ValueError):
    """Two candidates have the same key."""


def generate_candidates(ctx: Context) -> list[Candidate]:
    """Run every rule and return the candidates sorted by key. Keys must be unique."""
    found: list[Candidate] = []
    for run in (run_f1, run_f2, run_f3, run_f4):
        found.extend(run(ctx))
    keys = [c.key for c in found]
    duplicates = sorted({k for k in keys if keys.count(k) > 1})
    if duplicates:
        raise DuplicateKeyError(f"duplicate candidate keys: {duplicates}")
    return sorted(found, key=lambda c: c.key)


def oscal_release(ctx: Context) -> str:
    return oscal_version_from_schema(ctx.schema)


def nist_file_digests(ctx: Context) -> dict[str, str]:
    """SHA-256 of every NIST file the detectors read, by path relative to the package."""
    paths: dict[str, Path] = {}
    for rel in ctx.index.source_files():
        paths[f"oscal_metaschema/{rel}"] = SCHEMA_DIR / "oscal_metaschema" / rel
    paths[f"oscal_schemas/{ctx.schema_path.name}"] = ctx.schema_path
    paths[f"oscal_datatypes/{ctx.xsd_path.name}"] = ctx.xsd_path
    return {
        rel: hashlib.sha256(path.read_bytes()).hexdigest() for rel, path in sorted(paths.items())
    }


def candidates_document(ctx: Context, candidates: list[Candidate]) -> dict[str, Any]:
    return {
        "oscal-release": oscal_release(ctx),
        "checked": dict(sorted(ctx.stats.counts.items())),
        "notes": sorted(ctx.stats.notes),
        "candidates": [c.as_dict() for c in candidates],
    }


def serialize(document: Any) -> str:
    """The one serialization of the generated files: stable order, ASCII, final newline."""
    return json.dumps(document, indent=1, ensure_ascii=True) + "\n"


# ------------------------------------------------------------------------------------------
# Reviews
# ------------------------------------------------------------------------------------------


@dataclass(slots=True)
class Review:
    key: str
    digest: str
    decision: str
    reason: str
    cls: str | None = None
    upstream: str | None = None
    ledger: list[str] = field(default_factory=list)  # departures ledger entry ids it covers


@dataclass(slots=True)
class ReviewProblems:
    """What stops a clean publish. Every list is sorted."""

    unreviewed: list[str] = field(default_factory=list)  # candidate without a review
    changed: list[str] = field(default_factory=list)  # review digest differs from the candidate
    stale: list[str] = field(default_factory=list)  # review names no current candidate
    invalid: list[str] = field(default_factory=list)  # malformed review record

    def any(self) -> bool:
        return bool(self.unreviewed or self.changed or self.stale or self.invalid)


def load_reviews(path: Path = REVIEWS_FILE) -> list[Review]:
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out: list[Review] = []
    for record in data.get("reviews", []):
        out.append(
            Review(
                key=str(record.get("key", "")),
                digest=str(record.get("digest", "")),
                decision=str(record.get("decision", "")),
                reason=str(record.get("reason", "")).strip(),
                cls=record.get("class"),
                upstream=record.get("upstream"),
                ledger=[str(entry) for entry in record.get("ledger") or []],
            )
        )
    return out


def check_reviews(candidates: Iterable[Candidate], reviews: list[Review]) -> ReviewProblems:
    problems = ReviewProblems()
    by_key: dict[str, Review] = {}
    for review in reviews:
        if review.key in by_key:
            problems.invalid.append(f"{review.key}: reviewed twice")
        by_key[review.key] = review
        if review.decision not in DECISIONS:
            problems.invalid.append(f"{review.key}: decision must be one of {DECISIONS}")
        if not review.reason:
            problems.invalid.append(f"{review.key}: a reason is required")
        if review.decision == "accepted" and review.cls not in CLASSES:
            problems.invalid.append(f"{review.key}: an accepted review needs a class of {CLASSES}")
    current = {c.key: c for c in candidates}
    for key, candidate in current.items():
        found = by_key.get(key)
        if found is None:
            problems.unreviewed.append(key)
        elif found.digest != candidate.digest():
            problems.changed.append(key)
    problems.stale = sorted(k for k in by_key if k not in current)
    problems.unreviewed.sort()
    problems.changed.sort()
    problems.invalid.sort()
    return problems


def findings_document(
    ctx: Context, candidates: list[Candidate], reviews: list[Review]
) -> dict[str, Any]:
    """The published findings: accepted candidates whose review digest still matches."""
    by_key = {r.key: r for r in reviews}
    findings: list[dict[str, Any]] = []
    for candidate in candidates:
        review = by_key.get(candidate.key)
        if review is None or review.decision != "accepted" or review.digest != candidate.digest():
            continue
        entry: dict[str, Any] = {
            "key": candidate.key,
            "class": review.cls,
            "summary": candidate.summary,
            "subjects": [s.as_dict() for s in candidate.subjects],
            "sources": [s.as_dict() for s in candidate.sources],
            "ledger": list(review.ledger),
        }
        if candidate.witnesses:
            entry["witnesses"] = candidate.witnesses
        if review.upstream:
            entry["upstream"] = review.upstream
        findings.append(entry)
    return {
        "oscal-release": oscal_release(ctx),
        "nist-files": nist_file_digests(ctx),
        "findings": findings,
    }


def verify_json_quotes(ctx: Context, findings: list[dict[str, Any]]) -> list[str]:
    """Problems with JSON pointers in a findings list (a pointer that does not resolve)."""
    problems: list[str] = []
    for finding in findings:
        for source in finding["sources"]:
            for pointer in source.get("pointers", []):
                try:
                    resolve_pointer(ctx.schema, pointer)
                except (KeyError, IndexError, ValueError):
                    problems.append(f"{finding['key']}: {pointer} does not resolve")
    return problems


def quote_problems(ctx: Context, findings: list[dict[str, Any]]) -> list[str]:
    """Quotes that are not exact (design decision 8).

    A Metaschema or XSD quote must occur verbatim at its file and line. A JSON quote must equal
    the shallow projection of the value at its first pointer, with the members the finding
    names (``kept-in-full``) left whole.
    """
    problems: list[str] = []
    for finding in findings:
        for source in finding["sources"]:
            name, quote = source["source-file"], source["quote"]
            if "line" in source:
                lines = (
                    ctx.xsd_lines if name == DATATYPES_FILE else ctx.index.source_lines(name)
                )
                line = source["line"]
                text = list(lines)[line - 1] if 1 <= line <= len(list(lines)) else ""
                if not isinstance(quote, str) or quote not in text:
                    problems.append(f"{finding['key']}: quote not at {name}:{line}")
            elif source.get("pointers"):
                try:
                    value = resolve_pointer(ctx.schema, source["pointers"][0])
                except (KeyError, IndexError, ValueError):
                    problems.append(f"{finding['key']}: {source['pointers'][0]} does not resolve")
                    continue
                if quote != project(value, source.get("kept-in-full", [])):
                    problems.append(f"{finding['key']}: JSON quote differs from {source['pointers'][0]}")
            else:
                problems.append(f"{finding['key']}: source without a line or a pointer")
    return problems


def diff_candidates(committed: dict[str, Any], regenerated: dict[str, Any]) -> dict[str, list[str]]:
    """The candidate keys added, removed or changed between two candidates documents."""
    old = {c["key"]: c["digest"] for c in committed["candidates"]}
    new = {c["key"]: c["digest"] for c in regenerated["candidates"]}
    return {
        "added": sorted(set(new) - set(old)),
        "removed": sorted(set(old) - set(new)),
        "changed": sorted(k for k in set(old) & set(new) if old[k] != new[k]),
    }
