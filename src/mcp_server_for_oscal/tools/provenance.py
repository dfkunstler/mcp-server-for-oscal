"""NIST origin of bundled content (#63).

A tool result that comes from NIST material carries an ``origin`` object: the upstream
repository, tag, commit, the path of the file in that repository (or in the release
asset), and the SHA-256 of the bundled file. Each ``origin`` also carries the server
version, so a single result can be traced without a call to ``about``.

Sources:

- ``oscal_schemas/`` and ``oscal_metaschema/`` each hold a ``provenance.json`` written by
  the update scripts (``bin/write_schema_provenance.py``, ``bin/update_oscal_metaschema.py``).
  It names the repository, tag, and commit, and maps each bundled file to its upstream path.
  SHA-256 values come from the bundle's ``hashes.json``, which is verified at startup, so a
  hash in a result is the hash of the file that was read.
- NIST documentation lives in the store. ``bin/build_oscal_db.py`` records the OSCAL-Pages
  commit in the store (``OscalStore.set_doc_source``); each document row keeps the SHA-256
  of its file bytes.

Origins contain repository paths and URLs only, never a local filesystem path (#45).
"""

from __future__ import annotations

import functools
import json
import logging
import sqlite3
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import TYPE_CHECKING, Final

from mcp_server_for_oscal.tools.utils import (
    MANIFEST_NAME,
    RESPONSE_BUDGET,
    paginate_within_budget,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from mcp_server_for_oscal.tools.oscal_store import DocumentationSource, OscalStore

logger = logging.getLogger(__name__)

PACKAGE_NAME: Final = "mcp-server-for-oscal"
PACKAGE_DIR: Final[Path] = Path(__file__).resolve().parent.parent
SCHEMAS_DIR: Final[Path] = PACKAGE_DIR / "oscal_schemas"
METASCHEMA_DIR: Final[Path] = PACKAGE_DIR / "oscal_metaschema"

PROVENANCE_NAME: Final = "provenance.json"
OSCAL_REPOSITORY_URL: Final = "https://github.com/usnistgov/OSCAL"
OSCAL_PAGES_REPOSITORY_URL: Final = "https://github.com/usnistgov/OSCAL-Pages"
# Relative_Name prefix of the bundled OSCAL-Pages docs (the archive's top-level folder) and
# the file, inside that folder, where bin/refresh-nist-docs.sh records the commit.
OSCAL_PAGES_NAME_PREFIX: Final = "OSCAL-Pages-main/"
SOURCE_COMMIT_NAME: Final = "SOURCE_COMMIT"

# Keys of provenance.json. The release keys are present for a bundle taken from a release
# asset (the schemas), absent for one taken from the repository tree (the metaschema).
_REQUIRED_KEYS: Final = ("repository", "tag", "commit", "files")
_OPTIONAL_KEYS: Final = ("release-asset", "release-asset-sha256")


def provenance_bytes(state: Mapping[str, object]) -> bytes:
    """Return the serialization of a ``provenance.json``: two-space indent, LF, final newline."""
    return (json.dumps(state, indent=2) + "\n").encode("utf-8")


def write_provenance(directory: Path, state: Mapping[str, object]) -> Path:
    """Write ``state`` as ``directory/provenance.json`` and return its path."""
    path = directory / PROVENANCE_NAME
    path.write_bytes(provenance_bytes(state))
    return path


@dataclass(frozen=True)
class BundleProvenance:
    """The upstream source of one bundle directory.

    ``source`` holds ``repository``, ``tag``, ``commit``, and for a release asset
    ``release-asset`` and ``release-asset-sha256``. ``files`` maps each bundle-relative
    file name to ``(upstream path, sha256)``.
    """

    source: Mapping[str, str]
    files: Mapping[str, tuple[str, str]]


@functools.cache
def server_version() -> str:
    """Return the installed package version, or ``""`` if it is not installed."""
    try:
        return version(PACKAGE_NAME)
    except PackageNotFoundError:
        return ""


def _file_hashes(directory: Path, names: Iterable[str]) -> dict[str, str]:
    """Return the ``hashes.json`` SHA-256 of each bundle-relative name that has one.

    A name ``sub/file`` is looked up in ``sub/hashes.json`` (``update_hashes.py`` writes one
    manifest per directory).
    """
    manifests: dict[str, Mapping[str, str]] = {}
    hashes: dict[str, str] = {}
    for name in names:
        sub, _, base = name.rpartition("/")
        if sub not in manifests:
            manifest = directory / sub / MANIFEST_NAME if sub else directory / MANIFEST_NAME
            manifests[sub] = json.loads(manifest.read_text(encoding="utf-8"))["file_hashes"]
        digest = manifests[sub].get(base)
        if isinstance(digest, str):
            hashes[name] = digest
    return hashes


@functools.cache
def bundle_provenance(directory: Path) -> BundleProvenance | None:
    """Return the provenance of a bundle directory, or None if it cannot be read.

    Reads ``provenance.json`` and the bundle's ``hashes.json`` files. A file listed in
    ``provenance.json`` without a hash is left out. Failures are logged, not raised: a
    result without an origin is better than no result.
    """
    try:
        state = json.loads((directory / PROVENANCE_NAME).read_text(encoding="utf-8"))
        if not isinstance(state, dict) or any(k not in state for k in _REQUIRED_KEYS):
            raise ValueError("missing keys")
        files = state["files"]
        if not isinstance(files, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in files.items()
        ):
            raise ValueError("files is not an object of strings")
        source = {
            key: str(state[key]) for key in (*_REQUIRED_KEYS[:3], *_OPTIONAL_KEYS) if key in state
        }
        hashes = _file_hashes(directory, files)
    except (OSError, ValueError, KeyError, TypeError):
        logger.warning("Provenance of bundle %s is unavailable", directory.name, exc_info=True)
        return None
    return BundleProvenance(
        source=source,
        files={name: (path, hashes[name]) for name, path in files.items() if name in hashes},
    )


def base_origin() -> dict:
    """The ``origin`` of a result that has no NIST source: the server version only."""
    return {"server-version": server_version()}


def schema_origin(file_name: str) -> dict:
    """Return the ``origin`` of a bundled schema file, such as ``oscal_catalog_schema.json``.

    ``path`` is the file's path inside the release asset.
    """
    origin = base_origin()
    bundle = bundle_provenance(SCHEMAS_DIR)
    if bundle is None or file_name not in bundle.files:
        return origin
    path, digest = bundle.files[file_name]
    origin.update(bundle.source)
    origin.update({"path": path, "sha256": digest})
    return origin


def metaschema_origin(source_files: Iterable[str]) -> dict:
    """Return the ``origin`` of a result that cites the given Metaschema source files.

    ``files`` maps each cited ``source-file`` value to its repository ``path`` and
    ``sha256``, in sorted order.
    """
    origin = base_origin()
    bundle = bundle_provenance(METASCHEMA_DIR)
    if bundle is None:
        return origin
    origin.update(bundle.source)
    origin["files"] = {
        name: {"path": bundle.files[name][0], "sha256": bundle.files[name][1]}
        for name in sorted(set(source_files))
        if name in bundle.files
    }
    return origin


def documentation_origin(source: DocumentationSource | None) -> dict:
    """Return the ``origin`` of a documentation page; the server version only if not NIST."""
    origin = base_origin()
    if source is not None:
        origin.update(
            {
                "repository": source.repository,
                "commit": source.commit,
                "path": source.path,
                "sha256": source.sha256,
            }
        )
    return origin


def _cited_files(items: Iterable[Mapping[str, object]], keys: tuple[str, ...]) -> set[str]:
    return {v for item in items for k in keys if isinstance(v := item.get(k), str)}


def paginate_with_origin(
    items: list[dict],
    offset: int,
    limit: int,
    *,
    truncatable: tuple[str, ...],
    file_keys: tuple[str, ...] = ("source-file",),
    origin_for: Callable[[Iterable[str]], dict] = metaschema_origin,
) -> dict:
    """``paginate_within_budget`` plus a top-level ``origin`` for the files the page cites.

    The budget is reduced by the size of the origin for every file that any item cites, so
    the final page, whose origin cites only the files on the page, stays within
    ``RESPONSE_BUDGET``.
    """
    reserve = len(json.dumps({"origin": origin_for(_cited_files(items, file_keys))}))
    page = paginate_within_budget(
        items, offset, limit, budget=RESPONSE_BUDGET - reserve, truncatable=truncatable
    )
    page["origin"] = origin_for(_cited_files(page["items"], file_keys))
    return page


def nist_sources(store: OscalStore | None) -> list[dict]:
    """Return every bundled NIST source for ``about``: one entry per upstream source.

    Each entry has the source keys (``repository``, ``tag`` where there is one, ``commit``,
    and the release asset where there is one) and ``files``, which maps each upstream path
    to the SHA-256 of the bundled file.
    """
    sources: list[dict] = []
    for directory in (SCHEMAS_DIR, METASCHEMA_DIR):
        bundle = bundle_provenance(directory)
        if bundle is not None:
            files = dict(sorted(bundle.files.values()))
            sources.append({**bundle.source, "files": files})
    if store is not None:
        grouped: dict[tuple[str, str], dict[str, str]] = {}
        try:
            docs = store.documentation_sources()
        except sqlite3.Error:
            logger.warning("Sources of the bundled documentation are unavailable", exc_info=True)
            docs = []
        for doc in docs:
            grouped.setdefault((doc.repository, doc.commit), {})[doc.path] = doc.sha256
        for (repository, commit), files in sorted(grouped.items()):
            sources.append(
                {"repository": repository, "commit": commit, "files": dict(sorted(files.items()))}
            )
    return sources
