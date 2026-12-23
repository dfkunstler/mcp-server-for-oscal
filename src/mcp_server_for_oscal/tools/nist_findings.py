"""Accepted findings about the bundled NIST sources (#65).

``oscal_findings/findings.json`` is written by ``bin/find_nist_defects.py`` from detector
candidates and a person's reviews. It is the server's own analysis, so a finding carries
``AUTHOR_SERVER_ANALYSIS`` where it appears, never ``nist``. Each finding names its subjects
(the items of a tool result it attaches to, by bundle-relative file and line) and the NIST
sources it cites.

This module holds the startup check of the bundle (design decision 11): the SHA-256 of each NIST
file the findings were computed from must equal the digest in that file's verified manifest, so
findings computed from other files can never ship.
"""

from __future__ import annotations

import json
import logging
import threading
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Final

from mcp_server_for_oscal.tools.sources import AUTHOR_SERVER_ANALYSIS
from mcp_server_for_oscal.tools.utils import MANIFEST_NAME

logger = logging.getLogger(__name__)

PACKAGE_DIR: Final[Path] = Path(__file__).resolve().parent.parent
FINDINGS_DIR: Final[Path] = PACKAGE_DIR / "oscal_findings"
FINDINGS_FILE: Final = "findings.json"


def verify_findings_digests(package_dir: Path) -> None:
    """Check that the NIST files the findings were computed from are the bundled ones.

    Called at startup after ``verify_bundled_content``, so the manifests it reads are verified.

    Raises:
        OSError: ``findings.json`` or a manifest is missing or unreadable.
        ValueError: ``findings.json`` or a manifest is malformed.
        RuntimeError: A recorded digest differs from the manifest, or a file is not listed.
    """
    path = package_dir / FINDINGS_DIR.name / FINDINGS_FILE
    document = json.loads(path.read_text(encoding="utf-8"))
    recorded = document.get("nist-files")
    if not isinstance(recorded, dict) or not recorded:
        msg = f"{FINDINGS_FILE} records no NIST file digests"
        raise ValueError(msg)
    manifests: dict[Path, dict[str, Any]] = {}
    for rel, digest in sorted(recorded.items()):
        location = PurePosixPath(rel)
        directory = package_dir.joinpath(*location.parent.parts)
        if directory not in manifests:
            manifests[directory] = json.loads((directory / MANIFEST_NAME).read_bytes())
        listed = manifests[directory].get("file_hashes", {}).get(location.name)
        if listed is None:
            msg = f"{FINDINGS_FILE} cites {rel}, which {MANIFEST_NAME} of its directory does not list"
            logger.error(msg)
            raise RuntimeError(msg)
        if listed != digest:
            msg = (
                f"{FINDINGS_FILE} was computed from a different {rel} than the bundled one "
                "(run `hatch run find-nist-defects` and `hatch run rehash`)"
            )
            logger.error(msg)
            raise RuntimeError(msg)


# ------------------------------------------------------------------------------------------
# Loader and subject index
# ------------------------------------------------------------------------------------------

# Classes the tools report. `restriction` stays in the bundle for `find_oscal_fact` (#79).
REPORTED_CLASSES: Final = frozenset({"disagreement", "defect", "ambiguity"})
FINDINGS_KEY: Final = "nist-findings"


@dataclass(frozen=True, slots=True)
class Finding:
    """One accepted finding, as published in ``findings.json``."""

    key: str
    cls: str
    summary: str
    subjects: tuple[tuple[str, int], ...]  # (bundle-relative source file, line)
    sources: tuple[dict[str, Any], ...]
    upstream: str | None = None
    ledger: tuple[str, ...] = ()  # ids of the departures ledger entries the finding covers

    @property
    def cited_files(self) -> tuple[str, ...]:
        """Every file the finding cites, in order, once each."""
        return tuple(dict.fromkeys(s["source-file"] for s in self.sources))

    def entry(self, *, detail: bool = False) -> dict[str, Any]:
        """The ``nist-findings`` entry of a tool result.

        Metaschema and XSD sources are named by file and line (``get_metaschema_source`` reads
        them) without a quote. A JSON Schema source is named by file and pointers, with its
        bounded quote, because no tool reads a JSON pointer. The author is the server's own
        analysis, never ``nist``. Only bundle-relative names appear (no filesystem path).

        With ``detail`` (``find_oscal_fact``, #79) a Metaschema or XSD source also carries its
        quote, the verbatim source line, and the entry lists the ledger entry ids the finding
        covers when it has any.
        """
        sources: list[dict[str, Any]] = []
        for source in self.sources:
            item: dict[str, Any] = {"source-file": source["source-file"], "role": source["role"]}
            if "pointers" in source:
                item["pointers"] = source["pointers"]
                item["quote"] = source["quote"]
            else:
                item["line"] = source["line"]
                if detail:
                    item["quote"] = source["quote"]
            sources.append(item)
        out: dict[str, Any] = {
            "key": self.key,
            "class": self.cls,
            "summary": self.summary,
            "author": AUTHOR_SERVER_ANALYSIS,
        }
        if self.upstream:
            out["upstream"] = self.upstream
        if detail and self.ledger:
            out["ledger"] = list(self.ledger)
        out["sources"] = sources
        return out


class FindingsIndex:
    """The published findings, looked up by the subject they attach to."""

    def __init__(self, findings: tuple[Finding, ...]) -> None:
        self._findings = findings
        by_subject: dict[tuple[str, int], list[Finding]] = {}
        for finding in findings:
            for subject in finding.subjects:
                by_subject.setdefault(subject, []).append(finding)
        self._by_subject = {k: tuple(v) for k, v in by_subject.items()}
        # Findings by each Metaschema or XSD source line they cite (a JSON source has no line).
        by_line: dict[tuple[str, int], list[Finding]] = {}
        for finding in findings:
            for source in finding.sources:
                if "line" in source:
                    by_line.setdefault((source["source-file"], source["line"]), []).append(finding)
        self._by_line = {k: tuple(v) for k, v in by_line.items()}

    @classmethod
    def from_document(cls, document: dict[str, Any]) -> FindingsIndex:
        findings = tuple(
            Finding(
                key=f["key"],
                cls=f["class"],
                summary=f["summary"],
                subjects=tuple((s["source-file"], s["line"]) for s in f["subjects"]),
                sources=tuple(f["sources"]),
                upstream=f.get("upstream"),
                ledger=tuple(f.get("ledger", ())),
            )
            for f in document.get("findings", [])
        )
        return cls(findings)

    @classmethod
    def load(cls, path: Path) -> FindingsIndex:
        return cls.from_document(json.loads(path.read_text(encoding="utf-8")))

    def all_findings(self) -> tuple[Finding, ...]:
        """Every accepted finding, including the classes the tools leave out."""
        return self._findings

    def for_subject(self, source_file: str, line: int) -> tuple[Finding, ...]:
        """The findings of a reported class whose subject is this file and line."""
        return tuple(
            f for f in self._by_subject.get((source_file, line), ()) if f.cls in REPORTED_CLASSES
        )

    def covering(self, source_file: str, line: int) -> tuple[Finding, ...]:
        """The findings of every class that cover this file and line (#79).

        A finding covers a place when the place is one of its subjects, or one of its Metaschema
        or XSD sources: a finding about an assembly names a flag it describes as a source, so a
        lookup of that flag finds it. Each finding appears once, in the order of the bundle.
        """
        place = (source_file, line)
        found = (*self._by_subject.get(place, ()), *self._by_line.get(place, ()))
        return tuple(f for f in self._findings if f in found)

    def entries_for(self, source_file: str, line: int) -> list[dict[str, Any]]:
        """The ``nist-findings`` entries of a subject; empty when it has no finding."""
        return [f.entry() for f in self.for_subject(source_file, line)]


_index: FindingsIndex | None = None
_lock = threading.Lock()


def get_findings_index() -> FindingsIndex:
    """The process-wide index, loaded on first use (thread-safe).

    The startup check has verified the bundle. If the file is nevertheless unreadable the
    index is empty and a warning is logged: results then carry no ``nist-findings``.
    """
    global _index  # noqa: PLW0603
    index = _index
    if index is None:
        with _lock:
            index = _index
            if index is None:
                try:
                    index = FindingsIndex.load(FINDINGS_DIR / FINDINGS_FILE)
                except (OSError, ValueError, KeyError):
                    logger.warning("The findings bundle is unreadable", exc_info=True)
                    index = FindingsIndex(())
                _index = index
    return index


def attach(item: dict[str, Any], source_file: str, line: int) -> dict[str, Any]:
    """Add ``nist-findings`` to a result item when its subject has findings; return ``item``."""
    entries = get_findings_index().entries_for(source_file, line)
    if entries:
        item[FINDINGS_KEY] = entries
    return item


def cited_files(entries: list[dict[str, Any]]) -> list[str]:
    """The files cited by ``nist-findings`` entries, once each, in order."""
    return list(dict.fromkeys(s["source-file"] for e in entries for s in e["sources"]))
