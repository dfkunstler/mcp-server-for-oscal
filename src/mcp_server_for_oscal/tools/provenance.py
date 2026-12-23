"""Origin of bundled content (#63) and the ``author`` of each result (#64).

A tool result that comes from NIST material carries an ``origin`` object: the upstream
repository, tag, commit, the path of the file in that repository (or in the release
asset), and the SHA-256 of the bundled file. Each ``origin`` also carries the server
version, so a single result can be traced without a call to ``about``.

Sources:

- ``oscal_schemas/``, ``oscal_metaschema/``, ``oscal_specifications/`` and
  ``oscal_datatypes/`` each hold a ``provenance.json`` written by the update scripts
  (``bin/write_schema_provenance.py``, ``bin/update_oscal_metaschema.py``,
  ``bin/update_oscal_specifications.py``).
  It names the repository, tag, and commit, and maps each bundled file to its upstream path.
  SHA-256 values come from the bundle's ``hashes.json``, which is verified at startup, so a
  hash in a result is the hash of the file that was read.
- NIST documentation lives in the store. ``bin/build_oscal_db.py`` records the OSCAL-Pages
  commit in the store (``OscalStore.set_doc_source``); each document row keeps the SHA-256
  of its file bytes.

- Other bundled content (the AWS component definitions, awesome-oscal) is recorded the same
  way; ``tools/sources.py`` names its author.

Every ``origin`` carries an ``author`` (``tools/sources.py``). The ``origin`` of a validation
result instead names the oscal-bindings version and the oscal-bindings-specs (contract)
release that version pins.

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
from types import MappingProxyType
from typing import TYPE_CHECKING, Final

from mcp_server_for_oscal.tools.sources import AUTHOR_NIST, NIST_REPOSITORIES
from mcp_server_for_oscal.tools.utils import (
    MANIFEST_NAME,
    RESPONSE_BUDGET,
    paginate_within_budget,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from mcp_server_for_oscal.tools.oscal_store import ContentSource, OscalStore

logger = logging.getLogger(__name__)

PACKAGE_NAME: Final = "mcp-server-for-oscal"
PACKAGE_DIR: Final[Path] = Path(__file__).resolve().parent.parent
SCHEMAS_DIR: Final[Path] = PACKAGE_DIR / "oscal_schemas"
METASCHEMA_DIR: Final[Path] = PACKAGE_DIR / "oscal_metaschema"
# The specification and NIST tests at the release tag, and the datatypes XSD (#66).
SPECIFICATIONS_DIR: Final[Path] = PACKAGE_DIR / "oscal_specifications"
DATATYPES_DIR: Final[Path] = PACKAGE_DIR / "oscal_datatypes"
# Bundles whose files a Metaschema or specification result can cite, by bundle-relative
# name. The names of their files are disjoint.
SOURCE_FILE_BUNDLES: Final = (METASCHEMA_DIR, DATATYPES_DIR, SPECIFICATIONS_DIR, SCHEMAS_DIR)

PROVENANCE_NAME: Final = "provenance.json"
BINDINGS_PACKAGE: Final = "oscal-bindings"
# The oscal-bindings-specs release (the contract) that each oscal-bindings release pins, from
# that release's openspec/traceability.json. Temporary: when a binding exposes its contract
# version at runtime (cairn-proofs/oscal-bindings-specs#282), the value is read from the
# package and this table goes away. tests/tools/test_provenance.py fails when the installed
# oscal-bindings version has no entry.
CONTRACT_VERSIONS: Final[Mapping[str, str]] = MappingProxyType(
    {
        "0.7.0": "0.12.0+oscal.1.2.3",
    }
)

# Keys of provenance.json. The release keys are present for a bundle taken from a release
# asset (the schemas), absent for one taken from the repository tree (the metaschema).
# ``pinned-by`` names the release and submodule chain that pins a bundle taken from another
# repository (the datatypes XSD).
_REQUIRED_KEYS: Final = ("repository", "tag", "commit", "files")
_OPTIONAL_KEYS: Final = ("release-asset", "release-asset-sha256", "pinned-by")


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


def load_bundle_provenance(directory: Path) -> BundleProvenance:
    """Read the provenance of a bundle directory.

    Reads ``provenance.json`` and the bundle's ``hashes.json`` files. A file listed in
    ``provenance.json`` without a hash is left out.

    Raises:
        OSError: ``provenance.json`` or a ``hashes.json`` is missing or unreadable.
        ValueError: ``provenance.json`` is not JSON, lacks a required key, or its ``files``
            is not an object of strings.
    """
    state = json.loads((directory / PROVENANCE_NAME).read_text(encoding="utf-8"))
    if not isinstance(state, dict) or any(k not in state for k in _REQUIRED_KEYS):
        raise ValueError(f"{PROVENANCE_NAME} of {directory.name} lacks a required key")
    files = state["files"]
    if not isinstance(files, dict) or not all(
        isinstance(k, str) and isinstance(v, str) for k, v in files.items()
    ):
        raise ValueError(f"files of {PROVENANCE_NAME} in {directory.name} is malformed")
    if not all(isinstance(state[k], str) for k in _REQUIRED_KEYS[:3]):
        raise ValueError(f"{PROVENANCE_NAME} of {directory.name} has a non-string source key")
    source = {
        key: str(state[key]) for key in (*_REQUIRED_KEYS[:3], *_OPTIONAL_KEYS) if key in state
    }
    try:
        hashes = _file_hashes(directory, files)
    except (KeyError, TypeError) as err:
        raise ValueError(f"hashes.json of {directory.name} is malformed") from err
    return BundleProvenance(
        source=source,
        files={name: (path, hashes[name]) for name, path in files.items() if name in hashes},
    )


# Bundle directories whose provenance.json the startup check requires (#64, decision 3).
PROVENANCE_BUNDLES: Final = (
    "oscal_schemas",
    "oscal_metaschema",
    "oscal_specifications",
    "oscal_datatypes",
)


def verify_bundle_provenance(package_dir: Path) -> None:
    """Check that each bundle in ``PROVENANCE_BUNDLES`` has a readable, well-formed
    ``provenance.json``. Called at startup after the hash check; a failure exits with 2.

    Raises:
        OSError: A ``provenance.json`` is missing or unreadable.
        ValueError: A ``provenance.json`` is malformed.
    """
    for name in PROVENANCE_BUNDLES:
        load_bundle_provenance(package_dir / name)


@functools.cache
def bundle_provenance(directory: Path) -> BundleProvenance | None:
    """Return the provenance of a bundle directory, or None if it cannot be read.

    The lenient form of ``load_bundle_provenance`` for tool results. The startup check
    (``verify_bundle_provenance``) has already required the file, so a failure here is
    logged, not raised.
    """
    try:
        return load_bundle_provenance(directory)
    except (OSError, ValueError):
        logger.warning("Provenance of bundle %s is unavailable", directory.name, exc_info=True)
        return None


def base_origin() -> dict:
    """The ``origin`` of a result that has no recorded source: the server version only."""
    return {"server-version": server_version()}


def bindings_version() -> str:
    """Return the installed oscal-bindings version, or ``""`` if it is not installed."""
    try:
        return version(BINDINGS_PACKAGE)
    except PackageNotFoundError:
        return ""


def validation_origin() -> dict:
    """Return the ``origin`` of a validation result.

    Names the server version, the oscal-bindings version that runs the ``bindings_model``
    and ``constraints`` levels, and the contract release that version pins (``null`` when
    ``CONTRACT_VERSIONS`` has no entry for it).
    """
    installed = bindings_version()
    return {
        **base_origin(),
        "oscal-bindings-version": installed,
        "contract-version": CONTRACT_VERSIONS.get(installed),
    }


def schema_origin(file_name: str) -> dict:
    """Return the ``origin`` of a bundled schema file, such as ``oscal_catalog_schema.json``.

    ``path`` is the file's path inside the release asset.
    """
    origin = {**base_origin(), "author": AUTHOR_NIST}
    bundle = bundle_provenance(SCHEMAS_DIR)
    if bundle is None or file_name not in bundle.files:
        return origin
    path, digest = bundle.files[file_name]
    origin.update(bundle.source)
    origin.update({"path": path, "sha256": digest})
    return origin


def _source_files_origin(primary: Path, source_files: Iterable[str]) -> dict:
    """Return the ``origin`` of a result that cites bundled NIST source files.

    The top-level source keys are those of the ``primary`` bundle. ``files`` maps each cited
    file (a bundle-relative name of any bundle in ``SOURCE_FILE_BUNDLES``) to its repository
    ``path`` and ``sha256``, in sorted order; a file of another bundle also carries that
    bundle's source keys (``repository``, ``tag``, ``commit``, ...).
    """
    origin = {**base_origin(), "author": AUTHOR_NIST}
    bundle = bundle_provenance(primary)
    if bundle is None:
        return origin
    origin.update(bundle.source)
    files: dict[str, dict] = {}
    for name in sorted(set(source_files)):
        for directory in SOURCE_FILE_BUNDLES:
            owner = bundle_provenance(directory)
            if owner is not None and name in owner.files:
                entry = {"path": owner.files[name][0], "sha256": owner.files[name][1]}
                if directory != primary:
                    entry.update(owner.source)
                files[name] = entry
                break
    origin["files"] = files
    return origin


def metaschema_origin(source_files: Iterable[str]) -> dict:
    """Return the ``origin`` of a result that cites the given Metaschema source files.

    ``files`` maps each cited ``source-file`` value to its repository ``path`` and
    ``sha256``, in sorted order. A cited file of another bundle, such as the datatypes XSD,
    also carries its own repository, tag, and commit.
    """
    return _source_files_origin(METASCHEMA_DIR, source_files)


def specification_origin(source_files: Iterable[str]) -> dict:
    """Return the ``origin`` of a result that cites specification or NIST test files (#66),
    in the form of ``metaschema_origin``, with the specification bundle's source keys."""
    return _source_files_origin(SPECIFICATIONS_DIR, source_files)


# The ``version`` of a documentation result that no release or commit fixes: a user
# document or a Knowledge Base passage (#66).
VERSION_NONE: Final = "none: no release or commit fixes this content"


def content_version(source: ContentSource | None) -> str:
    """Return the ``version`` of a documentation result (#66).

    A bundled page names its repository and the commit it was built from. None of the
    bundled documentation repositories has release tags, so no OSCAL release fixes a page;
    the value says so. Without a recorded source, ``VERSION_NONE``.
    """
    if source is None:
        return VERSION_NONE
    name = source.repository.rstrip("/").rsplit("/", 1)[-1]
    return f"{name} commit {source.commit[:12]}; no release tag fixes this page"


def specification_version() -> str:
    """Return the ``version`` of a specification requirement: the OSCAL release tag."""
    bundle = bundle_provenance(SPECIFICATIONS_DIR)
    tag = bundle.source.get("tag", "") if bundle is not None else ""
    return f"OSCAL {tag}" if tag else VERSION_NONE


def content_origin(source: ContentSource | None, author: str | None) -> dict:
    """Return the ``origin`` of a stored document: its ``author`` and, for a bundled document
    with a recorded source, the repository, commit, path, and file SHA-256.

    ``author`` is the document's author when ``source`` is None (a user document, or a
    bundled one without a recorded source); it is left out when it is None too.
    """
    origin = base_origin()
    if source is None:
        if author is not None:
            origin["author"] = author
        return origin
    origin.update(
        {
            "author": source.author,
            "repository": source.repository,
            "commit": source.commit,
            "path": source.path,
            "sha256": source.sha256,
        }
    )
    return origin


def documentation_origin(source: ContentSource | None, author: str | None) -> dict:
    """``content_origin`` of a documentation page plus its ``version`` (#66)."""
    return {**content_origin(source, author), "version": content_version(source)}


def _cited_files(items: Iterable[Mapping[str, object]], keys: tuple[str, ...]) -> set[str]:
    """The files that items cite by ``keys``, plus the sources of their ``nist-findings`` (#65)
    when ``source-file`` is one of the keys."""
    files = {v for item in items for k in keys if isinstance(v := item.get(k), str)}
    if "source-file" in keys:
        for item in items:
            entries = item.get("nist-findings")
            if isinstance(entries, list):
                files.update(
                    s["source-file"] for e in entries for s in e["sources"] if "source-file" in s
                )
    return files


def paginate_with_origin(
    items: list[dict],
    offset: int,
    limit: int,
    *,
    truncatable: tuple[str, ...],
    file_keys: tuple[str, ...] = ("source-file",),
    origin_for: Callable[[Iterable[str]], dict] = metaschema_origin,
    reserved_files: Iterable[str] = (),
    reserved_size: int = 0,
) -> dict:
    """``paginate_within_budget`` plus a top-level ``origin`` for the files the page cites.

    The budget is reduced by the size of the origin for every file that any item cites, so
    the final page, whose origin cites only the files on the page, stays within
    ``RESPONSE_BUDGET``. A caller that adds page-level content after pagination (such as the
    ``nist-findings`` of ``get_allowed_values``) passes the files that content may cite as
    ``reserved_files`` and its worst-case serialized size as ``reserved_size``, and then
    rebuilds ``origin`` itself.
    """
    cited = _cited_files(items, file_keys) | set(reserved_files)
    reserve = reserved_size + len(json.dumps({"origin": origin_for(cited)}))
    page = paginate_within_budget(
        items, offset, limit, budget=RESPONSE_BUDGET - reserve, truncatable=truncatable
    )
    page["origin"] = origin_for(_cited_files(page["items"], file_keys))
    return page


def _store_sources(store: OscalStore | None, *, nist: bool) -> list[dict]:
    """Group the store's bundled document sources by repository and commit.

    ``nist`` selects the NIST repositories (True) or every other repository (False).
    """
    if store is None:
        return []
    grouped: dict[tuple[str, str, str], dict[str, str]] = {}
    try:
        docs = store.content_sources()
    except sqlite3.Error:
        logger.warning("Sources of the bundled documents are unavailable", exc_info=True)
        docs = []
    for doc in docs:
        if (doc.repository in NIST_REPOSITORIES) == nist:
            key = (doc.repository, doc.commit, doc.author)
            grouped.setdefault(key, {})[doc.path] = doc.sha256
    return [
        {"author": author, "repository": repository, "commit": commit}
        | {"files": dict(sorted(files.items()))}
        for (repository, commit, author), files in sorted(grouped.items())
    ]


def nist_sources(store: OscalStore | None) -> list[dict]:
    """Return every bundled NIST source for ``about``: one entry per upstream source.

    Each entry has ``author`` (``nist``), the source keys (``repository``, ``tag`` where there
    is one, ``commit``, and the release asset where there is one) and ``files``, which maps
    each upstream path to the SHA-256 of the bundled file.
    """
    sources: list[dict] = []
    for directory in (SCHEMAS_DIR, METASCHEMA_DIR, SPECIFICATIONS_DIR, DATATYPES_DIR):
        bundle = bundle_provenance(directory)
        if bundle is not None:
            files = dict(sorted(bundle.files.values()))
            sources.append({"author": AUTHOR_NIST, **bundle.source, "files": files})
    return sources + _store_sources(store, nist=True)


def other_sources(store: OscalStore | None) -> list[dict]:
    """Return every bundled source that is not NIST for ``about``, in the form of
    ``nist_sources``: the AWS component definitions and awesome-oscal."""
    return _store_sources(store, nist=False)
