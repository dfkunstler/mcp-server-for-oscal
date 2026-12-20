#!/usr/bin/env python3
"""
Build script for the bundled OSCAL SQLite database.

Scans the bundled content directories (component_definitions/ and oscal_docs/),
eagerly indexes all documents (full parse + child element extraction + FTS
population), computes a SHA-256 hash of the resulting DB, and updates the
appropriate hashes.json manifest.

Usage:
    hatch run python bin/build_oscal_db.py

The resulting ``oscal_store.db`` is placed at
``src/mcp_server_for_oscal/oscal_store.db`` and is intended to be shipped
with the package for instant startup.

Requirements: 10.1, 10.2, 10.3, 10.4
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

    from mcp_server_for_oscal.tools.oscal_store import OscalStore

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# Resolve paths relative to the repository root
REPO_ROOT = Path(__file__).resolve().parent.parent
PACKAGE_DIR = REPO_ROOT / "src" / "mcp_server_for_oscal"
DB_PATH = PACKAGE_DIR / "oscal_store.db"
COMPONENT_DEFS_DIR = REPO_ROOT / "data" / "component_definitions"
OSCAL_DOCS_DIR = REPO_ROOT / "data" / "oscal_docs"
HASHES_FILE = PACKAGE_DIR / "hashes.json"


def compute_sha256(file_path: Path) -> str:
    """Compute the SHA-256 hex digest of a file."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def update_hashes_json(db_hash: str) -> None:
    """Update (or create) the hashes.json manifest with the DB hash.

    Follows the same pattern as ``bin/update_hashes.py`` — the manifest
    contains a ``commit`` key and a ``file_hashes`` dict.
    """
    manifest: dict = {}
    if HASHES_FILE.exists():
        try:
            manifest = json.loads(HASHES_FILE.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            logger.warning("Could not read existing %s; creating new", HASHES_FILE)

    if "file_hashes" not in manifest:
        manifest["file_hashes"] = {}
    if "commit" not in manifest:
        manifest["commit"] = ""

    manifest["file_hashes"]["oscal_store.db"] = db_hash

    HASHES_FILE.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    logger.info("Updated %s with oscal_store.db hash", HASHES_FILE)


_COMMIT_RE = re.compile(r"[0-9a-f]{40}")


def read_commit_file(commit_file: Path) -> str | None:
    """Return the commit SHA in ``commit_file``, or None if the file does not exist.

    Raises:
        ValueError: The file is not exactly one 40-character lowercase hex SHA.
    """
    if not commit_file.is_file():
        return None
    commit = commit_file.read_text(encoding="ascii").strip()
    if not _COMMIT_RE.fullmatch(commit):
        msg = f"{commit_file.name} is not a 40-character lowercase hex commit SHA"
        raise ValueError(msg)
    return commit


def record_sources(store: OscalStore, data_dirs: Mapping[str, Path]) -> dict[str, str]:
    """Record the repository and commit of each bundled source in the store (#63, #64).

    For each entry of ``BUNDLED_SOURCES``, reads its commit file under
    ``data_dirs[entry.data_dir]`` (``bin/refresh-nist-docs.sh``, ``bin/update-aws-cdefs.sh``,
    and the ``update-awesome-oscal`` script write them) and records one ``doc_sources`` row
    per name prefix of the source's bundled documents. A source without a commit file gets no
    origin and a warning is logged. Returns the commit of each recorded source by author.

    Raises:
        ValueError: A commit file is not exactly one 40-character lowercase hex SHA.
    """
    from mcp_server_for_oscal.tools.oscal_store import ORIGIN_BUNDLED
    from mcp_server_for_oscal.tools.sources import BUNDLED_SOURCES

    names = [
        r["relative_name"]
        for r in store._conn.execute(
            "SELECT relative_name FROM documents WHERE origin = ?", (ORIGIN_BUNDLED,)
        )
    ]
    recorded: dict[str, str] = {}
    for source in BUNDLED_SOURCES:
        data_dir = data_dirs.get(source.data_dir)
        if data_dir is None:
            continue
        commit = read_commit_file(data_dir / source.commit_file)
        if commit is None:
            logger.warning(
                "No %s for %s content; it gets no origin", source.commit_file, source.author
            )
            continue
        prefixes = {source.name_prefix(n) for n in names if n.startswith(source.match)}
        for prefix in sorted(prefixes):
            store.set_doc_source(prefix, source.repository, commit)
        recorded[source.author] = commit
        logger.info("%s content comes from %s at %s", source.author, source.repository, commit)
    return recorded


def build_db(
    db_path: Path | None = None,
    component_defs_dir: Path | None = None,
    oscal_docs_dir: Path | None = None,
) -> dict:
    """Build the bundled OSCAL database.

    Args:
        db_path: Where to write the SQLite DB. Defaults to the package
            location ``src/mcp_server_for_oscal/oscal_store.db``.
        component_defs_dir: Directory containing bundled component
            definitions. Defaults to the package ``component_definitions/``.
        oscal_docs_dir: Directory containing other bundled OSCAL docs.
            Defaults to the package ``oscal_docs/``.

    Returns:
        A stats dict with keys: ``docs_indexed``, ``children``, ``origins``
        (document count per Origin), ``prose_controls`` (catalog controls with a
        non-empty description), ``db_size_bytes``, ``db_hash``.
    """
    # Lazy import so the module can be imported without triggering
    # OscalStore side-effects (important for testing).
    from mcp_server_for_oscal.tools.oscal_store import ORIGIN_BUNDLED, OscalStore

    db_path = db_path or DB_PATH
    component_defs_dir = component_defs_dir or COMPONENT_DEFS_DIR
    oscal_docs_dir = oscal_docs_dir or OSCAL_DOCS_DIR

    # Remove existing DB so we get a clean build (idempotency)
    if db_path.exists():
        os.remove(db_path)
        logger.info("Removed existing DB at %s", db_path)

    # Initialize store with explicit db_path. Close it in `finally` so a failed
    # scan or index doesn't leave the SQLite file open (Windows can't delete or
    # replace an open file, which would mask the real error with WinError 32).
    store = OscalStore(db_path=str(db_path), cache_size=200, seed_from_bundled=False)
    try:
        # --- Scan directories ---
        total_scanned = 0
        if component_defs_dir.exists():
            n = store.scan_directory(component_defs_dir, origin=ORIGIN_BUNDLED)
            logger.info("Scanned component_definitions/: %d document(s)", n)
            total_scanned += n
        else:
            logger.info("component_definitions/ not found, skipping")

        if oscal_docs_dir.exists():
            n = store.scan_directory(oscal_docs_dir, origin=ORIGIN_BUNDLED)
            logger.info("Scanned oscal_docs/: %d document(s)", n)
            total_scanned += n
        else:
            logger.info("oscal_docs/ not found, skipping")

        record_sources(
            store, {"component_definitions": component_defs_dir, "oscal_docs": oscal_docs_dir}
        )

        # --- Eagerly index every document ---
        rows = store._conn.execute("SELECT id FROM documents").fetchall()
        for row in rows:
            store._ensure_indexed(row["id"])

        # --- Gather stats ---
        doc_count = store._conn.execute("SELECT COUNT(*) AS cnt FROM documents").fetchone()["cnt"]
        child_count = store._conn.execute("SELECT COUNT(*) AS cnt FROM child_elements").fetchone()[
            "cnt"
        ]
        origins = {
            r["origin"]: r["cnt"]
            for r in store._conn.execute(
                "SELECT origin, COUNT(*) AS cnt FROM documents GROUP BY origin ORDER BY origin"
            )
        }
        # Catalog controls carry Control_Prose as their description (Requirement 9.5).
        prose_controls = store._conn.execute(
            "SELECT COUNT(*) AS cnt FROM child_elements "
            "WHERE element_type = 'control' AND description IS NOT NULL AND description != ''"
        ).fetchone()["cnt"]
    finally:
        store.close()

    db_size = db_path.stat().st_size

    stats = {
        "docs_indexed": doc_count,
        "children": child_count,
        "origins": origins,
        "prose_controls": prose_controls,
        "db_size_bytes": db_size,
        "db_hash": "",
    }

    logger.info(
        "Build complete — %d document(s) %s, %d child element(s), %d control(s) with prose, "
        "DB size %s",
        doc_count,
        origins,
        child_count,
        prose_controls,
        _human_size(db_size),
    )

    return stats


_KIB = 1024


def _human_size(nbytes: int) -> str:
    """Return a human-readable file size string."""
    for unit in ("B", "KB", "MB", "GB"):
        if nbytes < _KIB:
            return f"{nbytes:.1f} {unit}"
        nbytes /= _KIB  # type: ignore[assignment]
    return f"{nbytes:.1f} TB"


def main() -> None:
    """Entry point for the build script."""
    logger.info("Building bundled OSCAL database at %s", DB_PATH)

    stats = build_db()

    # Compute hash and update manifest
    db_hash = compute_sha256(DB_PATH)
    stats["db_hash"] = db_hash
    logger.info("SHA-256: %s", db_hash)

    update_hashes_json(db_hash)

    logger.info(
        "Done — %d docs, %d children, %s",
        stats["docs_indexed"],
        stats["children"],
        _human_size(stats["db_size_bytes"]),
    )


if __name__ == "__main__":
    main()
