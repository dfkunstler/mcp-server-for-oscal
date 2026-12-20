#!/usr/bin/env python3
"""Write oscal_schemas/provenance.json from a verified OSCAL release asset (#63).

Records the repository, tag, commit, release asset name and SHA-256, and the path inside
the release asset of each JSON and XSD schema. ``bin/update-oscal-schemas.sh`` runs it
after it verifies the asset and copies the schemas (flattened with ``unzip -j``) into the
bundle. Run ``hatch run rehash`` afterwards.

Usage:
    python bin/write_schema_provenance.py --version 1.2.3 \\
        --commit e061961c7702afeabffdf5e59894d35e748dade1 \\
        --asset /path/to/oscal-1.2.3.zip --asset-sha256 <hex> \\
        --dest src/mcp_server_for_oscal/oscal_schemas
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Final

from mcp_server_for_oscal.tools.provenance import write_provenance
from mcp_server_for_oscal.tools.sources import OSCAL_REPOSITORY_URL

_HEX40: Final = re.compile(r"[0-9a-f]{40}")
_HEX64: Final = re.compile(r"[0-9a-f]{64}")
SCHEMA_SUFFIXES: Final = (".json", ".xsd")


def schema_members(asset: Path) -> dict[str, str]:
    """Map each schema file name to its path in the release asset.

    Raises:
        ValueError: Two members share a file name (the bundle is flattened), or there
            are no schema members.
    """
    files: dict[str, str] = {}
    with zipfile.ZipFile(asset) as zf:
        for name in zf.namelist():
            if name.endswith("/") or not name.endswith(SCHEMA_SUFFIXES):
                continue
            base = PurePosixPath(name).name
            if base in files:
                msg = f"two release members are named {base}: {files[base]}, {name}"
                raise ValueError(msg)
            files[base] = name
    if not files:
        raise ValueError("no JSON or XSD schema in the release asset")
    return dict(sorted(files.items()))


def build_state(version: str, commit: str, asset: Path, asset_sha256: str) -> dict:
    """Return the provenance.json content after checking the arguments and the asset hash."""
    if not _HEX40.fullmatch(commit):
        raise ValueError("commit must be 40 lowercase hex characters")
    if not _HEX64.fullmatch(asset_sha256):
        raise ValueError("asset SHA-256 must be 64 lowercase hex characters")
    actual = hashlib.sha256(asset.read_bytes()).hexdigest()
    if actual != asset_sha256:
        raise ValueError(f"asset SHA-256 is {actual}, expected {asset_sha256}")
    return {
        "repository": OSCAL_REPOSITORY_URL,
        "tag": f"v{version}",
        "commit": commit,
        "release-asset": f"oscal-{version}.zip",
        "release-asset-sha256": asset_sha256,
        "files": schema_members(asset),
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns the process exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--version", required=True, help="OSCAL release, e.g. 1.2.3")
    parser.add_argument("--commit", required=True, help="40-hex commit that tag v<version> is")
    parser.add_argument("--asset", required=True, type=Path, help="release asset zip")
    parser.add_argument("--asset-sha256", required=True, help="expected SHA-256 of the asset")
    parser.add_argument("--dest", required=True, type=Path, help="schema bundle directory")
    args = parser.parse_args(argv)
    try:
        state = build_state(args.version, args.commit, args.asset, args.asset_sha256)
        path = write_provenance(args.dest, state)
    except (OSError, ValueError, zipfile.BadZipFile) as e:
        print(f"ERROR: {e}", file=sys.stderr)  # noqa: T201 - CLI output
        return 1
    print(f"Wrote {path.name} for {len(state['files'])} schema files.")  # noqa: T201 - CLI output
    return 0


if __name__ == "__main__":
    sys.exit(main())
