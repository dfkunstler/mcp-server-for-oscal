"""Independent oracles for the ``origin`` of tool results (#63).

Built from the bundle's ``provenance.json`` and a fresh SHA-256 of each file, not from
``mcp_server_for_oscal.tools.provenance``, so a test that compares against them checks the
module rather than repeating it.
"""

from __future__ import annotations

import hashlib
import json
from importlib.metadata import version
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

PACKAGE_DIR = Path(__file__).resolve().parent.parent / "src" / "mcp_server_for_oscal"
SCHEMAS_DIR = PACKAGE_DIR / "oscal_schemas"
METASCHEMA_DIR = PACKAGE_DIR / "oscal_metaschema"
DATATYPES_DIR = PACKAGE_DIR / "oscal_datatypes"
# Keys that name a source repository state; a file of another bundle carries them (#63).
_SOURCE_KEYS = ("repository", "tag", "commit", "release-asset", "release-asset-sha256", "pinned-by")
SERVER_VERSION = version("mcp-server-for-oscal")


def read_provenance(directory: Path) -> dict:
    return json.loads((directory / "provenance.json").read_text(encoding="utf-8"))


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metaschema_origin_oracle(source_files: Iterable[str]) -> dict:
    """The expected ``origin`` of a Metaschema result that cites ``source_files``.

    A file of the metaschema bundle has ``path`` and ``sha256``. Since #65 a result can also cite
    the JSON Schema (a finding's source) and the datatypes XSD; such a file also carries its own
    bundle's source keys.
    """
    prov = read_provenance(METASCHEMA_DIR)
    files: dict[str, dict] = {}
    for name in sorted(set(source_files)):
        if name in prov["files"]:
            files[name] = {"path": prov["files"][name], "sha256": sha256_of(METASCHEMA_DIR / name)}
            continue
        for directory in (DATATYPES_DIR, SCHEMAS_DIR):
            other = read_provenance(directory)
            if name in other["files"]:
                files[name] = {
                    "path": other["files"][name],
                    "sha256": sha256_of(directory / name),
                    **{k: other[k] for k in _SOURCE_KEYS if k in other},
                }
                break
    return {
        "server-version": SERVER_VERSION,
        "author": "nist",
        "repository": prov["repository"],
        "tag": prov["tag"],
        "commit": prov["commit"],
        "files": files,
    }


def cited_files(
    items: Iterable[Mapping[str, object]], keys: tuple[str, ...] = ("source-file",)
) -> set[str]:
    """The source files that ``items`` cite under ``keys``, and (#65) the files that the
    ``nist-findings`` of ``items`` cite."""
    files = {v for item in items for k in keys if isinstance(v := item.get(k), str)}
    for item in items:
        for entry in item.get("nist-findings", ()):  # type: ignore[attr-defined]
            files.update(source["source-file"] for source in entry["sources"])
    return files


def assert_metaschema_origin(
    page: Mapping[str, object], keys: tuple[str, ...] = ("source-file",)
) -> None:
    """Assert that a page's ``origin`` lists exactly the files its items cite."""
    items = page["items"]
    assert isinstance(items, list)
    cited = cited_files(items, keys)
    # A page-level list (get_allowed_values) cites files too.
    for entry in page.get("nist-findings", ()):  # type: ignore[attr-defined]
        cited.update(source["source-file"] for source in entry["sources"])
    assert page["origin"] == metaschema_origin_oracle(cited)


def without_origin(page: Mapping[str, object]) -> dict:
    """A copy of ``page`` without its ``origin`` key, for comparing the rest exactly."""
    return {k: v for k, v in page.items() if k != "origin"}
