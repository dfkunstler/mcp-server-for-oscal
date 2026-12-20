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
SERVER_VERSION = version("mcp-server-for-oscal")


def read_provenance(directory: Path) -> dict:
    return json.loads((directory / "provenance.json").read_text(encoding="utf-8"))


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metaschema_origin_oracle(source_files: Iterable[str]) -> dict:
    """The expected ``origin`` of a Metaschema result that cites ``source_files``."""
    prov = read_provenance(METASCHEMA_DIR)
    return {
        "server-version": SERVER_VERSION,
        "author": "nist",
        "repository": prov["repository"],
        "tag": prov["tag"],
        "commit": prov["commit"],
        "files": {
            name: {"path": prov["files"][name], "sha256": sha256_of(METASCHEMA_DIR / name)}
            for name in sorted(set(source_files))
            if name in prov["files"]
        },
    }


def cited_files(
    items: Iterable[Mapping[str, object]], keys: tuple[str, ...] = ("source-file",)
) -> set[str]:
    """The source files that ``items`` cite under ``keys``."""
    return {v for item in items for k in keys if isinstance(v := item.get(k), str)}


def assert_metaschema_origin(
    page: Mapping[str, object], keys: tuple[str, ...] = ("source-file",)
) -> None:
    """Assert that a page's ``origin`` lists exactly the files its items cite."""
    items = page["items"]
    assert isinstance(items, list)
    assert page["origin"] == metaschema_origin_oracle(cited_files(items, keys))


def without_origin(page: Mapping[str, object]) -> dict:
    """A copy of ``page`` without its ``origin`` key, for comparing the rest exactly."""
    return {k: v for k, v in page.items() if k != "origin"}
