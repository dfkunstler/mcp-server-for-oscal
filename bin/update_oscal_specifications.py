#!/usr/bin/env python3
"""Update the bundled NIST specification, tests, and datatypes XSD from pinned commits (#66).

Writes two bundles, each a set of byte-identical upstream files with a ``README.md`` and a
``provenance.json``:

- ``oscal_specifications/``: from the ``usnistgov/OSCAL`` commit archive of the release tag,
  the profile resolution specification (``profile-resolution-specml.xml``), its test
  bindings (``resolution-testing.xml``), the spec tests (``spec-tests.json``) and
  ``requirement-tests/`` (test profiles, catalogs, ``output-expected/``). Bundle paths keep
  the upstream layout under ``src/specifications/``.
- ``oscal_datatypes/``: ``schema/xml/metaschema-datatypes.xsd`` from ``usnistgov/metaschema``
  at the commit the release pins through its submodules
  (``build/metaschema-xslt`` -> ``support/metaschema``).

Checks, in order (any failure prints ``ERROR: <step>: <detail>``, exits 1, and leaves both
bundles untouched):

1. Every commit is exactly 40 lowercase hex characters.
2. The submodule chain of the OSCAL commit pins the given metaschema-xslt and metaschema
   commits, and the metaschema tag points to the metaschema commit (GitHub REST API).
3. The OSCAL archive's zip comment equals the commit, and every required file is present.
4. The specification, the test bindings, and the datatypes XSD are well-formed XML with
   the expected root element; ``spec-tests.json`` is a JSON array.

The existing ``hashes.json`` files are carried over and are stale until
``hatch run rehash``.

Usage (normally via ``hatch run update-oscal-schemas``):
    hatch run python bin/update_oscal_specifications.py --version 1.2.3 \\
        --commit e061961c7702afeabffdf5e59894d35e748dade1 \\
        --metaschema-xslt-commit 22387295d646425ff4f281c5cac6ff9a799f5a73 \\
        --metaschema-commit 37fd650b01610b274de60da261e4cbb77a404086 \\
        --metaschema-tag v0.9.1 \\
        --spec-dest src/mcp_server_for_oscal/oscal_specifications \\
        --datatypes-dest src/mcp_server_for_oscal/oscal_datatypes
"""

from __future__ import annotations

import argparse
import io
import json
import re
import shutil
import sys
import tempfile
import zipfile
from datetime import UTC, datetime
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Final

from mcp_server_for_oscal.tools import safe_xml
from mcp_server_for_oscal.tools.provenance import PROVENANCE_NAME, provenance_bytes
from mcp_server_for_oscal.tools.sources import METASCHEMA_REPOSITORY_URL, OSCAL_REPOSITORY_URL

try:  # run as a script (bin/ on sys.path) or imported as bin.update_oscal_specifications
    import update_oscal_metaschema as ums  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - depends on how the module is loaded
    from bin import update_oscal_metaschema as ums

UpdateError = ums.UpdateError

API_PREFIX: Final = "https://api.github.com/repos/"
RAW_PREFIX: Final = "https://raw.githubusercontent.com/"
OSCAL_REPO: Final = "usnistgov/OSCAL"
XSLT_REPO: Final = "usnistgov/metaschema-xslt"
METASCHEMA_REPO: Final = "usnistgov/metaschema"
XSLT_SUBMODULE: Final = "build/metaschema-xslt"
METASCHEMA_SUBMODULE: Final = "support/metaschema"
MAX_API_BYTES: Final = 64 * 1024
MAX_XSD_BYTES: Final = 1024 * 1024
_TAG_RE: Final = re.compile(r"v[0-9]+(\.[0-9]+){1,3}")

# Upstream folder of the specification and the files taken from it, as glob patterns over
# the path relative to SPEC_BASE.
SPEC_ROOT: Final = "src/specifications/"
SPEC_BASE: Final = SPEC_ROOT + "profile-resolution/"
SPEC_FILE: Final = "profile-resolution-specml.xml"
BINDINGS_FILE: Final = "resolution-testing.xml"
SPEC_TESTS_FILE: Final = "spec-tests.json"
REQUIRED_SPEC_FILES: Final = (SPEC_FILE, BINDINGS_FILE, SPEC_TESTS_FILE)
SPEC_GLOBS: Final = (
    *REQUIRED_SPEC_FILES,
    "requirement-tests/*.xml",
    "requirement-tests/catalogs/*.xml",
    "requirement-tests/output-expected/*.xml",
)
SPECML_NS: Final = "http://csrc.nist.gov/ns/oscal/specml"
XSD_NS: Final = "http://www.w3.org/2001/XMLSchema"
DATATYPES_FILE: Final = "metaschema-datatypes.xsd"
DATATYPES_UPSTREAM: Final = "schema/xml/" + DATATYPES_FILE
HASHES: Final = "hashes.json"
README: Final = "README.md"


def _api_json(path: str, step: str) -> dict:
    """GET ``API_PREFIX + path`` and return the JSON object."""
    body = ums.fetch(API_PREFIX + path, max_bytes=MAX_API_BYTES, step=step)
    try:
        data = json.loads(body)
    except ValueError as e:
        raise UpdateError(step, f"response is not JSON ({e})") from e
    if not isinstance(data, dict):
        raise UpdateError(step, "response is not a JSON object")
    return data


def submodule_commit(repo: str, commit: str, path: str) -> str:
    """Return the commit that ``repo`` at ``commit`` pins for the submodule at ``path``."""
    step = "check submodule pin"
    data = _api_json(f"{repo}/contents/{path}?ref={commit}", step)
    if data.get("type") != "submodule" or not isinstance(data.get("sha"), str):
        raise UpdateError(step, f"{path} in {repo} at {commit} is not a submodule")
    return str(data["sha"])


def tag_commit(repo: str, tag: str) -> str:
    """Return the commit that ``tag`` of ``repo`` points to, dereferencing an annotated tag."""
    step = "check tag"
    if not _TAG_RE.fullmatch(tag):
        raise UpdateError(step, f"expected a tag such as v1.2.3, got {tag!r}")
    obj = _api_json(f"{repo}/git/ref/tags/{tag}", step).get("object")
    for _ in range(4):
        if not isinstance(obj, dict) or not isinstance(obj.get("sha"), str):
            break
        sha = str(obj["sha"])
        ums.check_commit(sha)
        if obj.get("type") == "commit":
            return sha
        if obj.get("type") != "tag":
            break
        obj = _api_json(f"{repo}/git/tags/{sha}", step).get("object")
    raise UpdateError(step, f"tag {tag} of {repo} does not point to a commit")


def check_pins(commit: str, xslt_commit: str, metaschema_commit: str, metaschema_tag: str) -> None:
    """Require the submodule chain of ``commit`` to pin the given commits, and the tag to
    point to ``metaschema_commit``."""
    for value in (commit, xslt_commit, metaschema_commit):
        ums.check_commit(value)
    pinned = submodule_commit(OSCAL_REPO, commit, XSLT_SUBMODULE)
    if pinned != xslt_commit:
        raise UpdateError("check submodule pin", f"{XSLT_SUBMODULE} is {pinned}, not {xslt_commit}")
    pinned = submodule_commit(XSLT_REPO, xslt_commit, METASCHEMA_SUBMODULE)
    if pinned != metaschema_commit:
        raise UpdateError(
            "check submodule pin", f"{METASCHEMA_SUBMODULE} is {pinned}, not {metaschema_commit}"
        )
    tagged = tag_commit(METASCHEMA_REPO, metaschema_tag)
    if tagged != metaschema_commit:
        raise UpdateError("check tag", f"{metaschema_tag} is {tagged}, not {metaschema_commit}")


def _wanted(rel: str) -> bool:
    return any(
        fnmatchcase(rel, pattern) and rel.count("/") == pattern.count("/") for pattern in SPEC_GLOBS
    )


def select_spec_members(archive: bytes, commit: str) -> dict[str, bytes]:
    """Check the OSCAL archive and return the specification files it holds.

    Returns a mapping from bundle-relative path (``profile-resolution/...``) to the member's
    exact bytes. Members are selected by exact name only; nothing is extracted to disk.
    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(archive))
    except (zipfile.BadZipFile, OSError, ValueError) as e:
        raise UpdateError("open archive", str(e)) from e
    with zf:
        if zf.comment != commit.encode("ascii"):
            raise UpdateError(
                "check zip comment",
                f"expected {commit!r}, got {zf.comment.decode('latin-1')!r}",
            )
        base = f"OSCAL-{commit}/{SPEC_BASE}"
        selected: dict[str, bytes] = {}
        try:
            for info in zf.infolist():
                name = info.filename
                if info.is_dir() or not name.startswith(base) or not _wanted(name[len(base) :]):
                    continue
                rel = name[len(f"OSCAL-{commit}/{SPEC_ROOT}") :]
                if rel in selected:
                    raise UpdateError("select members", f"duplicate archive member {name!r}")
                selected[rel] = zf.read(info)
        except UpdateError:
            raise
        except (zipfile.BadZipFile, OSError, ValueError, EOFError) as e:
            raise UpdateError("extract", str(e)) from e
    prefix = SPEC_BASE[len(SPEC_ROOT) :]
    missing = [f for f in REQUIRED_SPEC_FILES if prefix + f not in selected]
    if missing:
        raise UpdateError("select members", f"missing {', '.join(missing)} under {SPEC_BASE}")
    return selected


def _check_root(data: bytes, rel: str, name: str, namespace: str) -> None:
    try:
        root = safe_xml.parse(data)
    except safe_xml.XmlRefused as e:
        raise UpdateError("check files", f"{rel}: {e}") from e
    if (root.name, root.namespace) != (name, namespace):
        raise UpdateError("check files", f"{rel}: root element is not {name} in {namespace}")


def check_files(spec: dict[str, bytes], datatypes: bytes) -> None:
    """Check the form of the files the server parses."""
    prefix = SPEC_BASE[len(SPEC_ROOT) :]
    _check_root(spec[prefix + SPEC_FILE], SPEC_FILE, "SPECIFICATION", SPECML_NS)
    _check_root(spec[prefix + BINDINGS_FILE], BINDINGS_FILE, "TESTSETS", SPECML_NS)
    _check_root(datatypes, DATATYPES_FILE, "schema", XSD_NS)
    try:
        tests = json.loads(spec[prefix + SPEC_TESTS_FILE])
    except ValueError as e:
        raise UpdateError("check files", f"{SPEC_TESTS_FILE}: not JSON ({e})") from e
    if not isinstance(tests, list):
        raise UpdateError("check files", f"{SPEC_TESTS_FILE}: not a JSON array")


def fetch_datatypes(metaschema_commit: str) -> bytes:
    """Fetch ``metaschema-datatypes.xsd`` at ``metaschema_commit``."""
    ums.check_commit(metaschema_commit)
    url = f"{RAW_PREFIX}{METASCHEMA_REPO}/{metaschema_commit}/{DATATYPES_UPSTREAM}"
    return ums.fetch(url, max_bytes=MAX_XSD_BYTES, step="download datatypes")


def render_spec_readme(version: str, commit: str, retrieved: str) -> str:
    return (
        "# OSCAL specification and NIST tests\n"
        "\n"
        f"Source repository: {OSCAL_REPO}\n"
        f"Tag: v{version}\n"
        f"Commit: {commit}\n"
        f"Retrieved: {retrieved}\n"
        "\n"
        f"Byte-identical copies of files under `{SPEC_BASE}` at the tag:\n"
        f"the specification (`{SPEC_FILE}`), its test bindings (`{BINDINGS_FILE}`), the\n"
        f"spec tests (`{SPEC_TESTS_FILE}`) and `requirement-tests/`. Do not edit; run\n"
        "`hatch run update-oscal-schemas`, then `hatch run rehash`.\n"
    )


def render_datatypes_readme(
    version: str, commit: str, xslt_commit: str, metaschema_commit: str, tag: str, retrieved: str
) -> str:
    return (
        "# Metaschema datatypes XSD\n"
        "\n"
        f"Source repository: {METASCHEMA_REPO}\n"
        f"Tag: {tag}\n"
        f"Commit: {metaschema_commit}\n"
        f"Pinned by: {OSCAL_REPO} v{version} ({commit}) -> {XSLT_SUBMODULE}\n"
        f"({xslt_commit}) -> {METASCHEMA_SUBMODULE}\n"
        f"Retrieved: {retrieved}\n"
        "\n"
        f"Byte-identical copy of `{DATATYPES_UPSTREAM}`. Do not edit; run\n"
        "`hatch run update-oscal-schemas`, then `hatch run rehash`.\n"
    )


def spec_provenance(version: str, commit: str, rels: list[str]) -> bytes:
    return provenance_bytes(
        {
            "repository": OSCAL_REPOSITORY_URL,
            "tag": f"v{version}",
            "commit": commit,
            "files": {rel: SPEC_ROOT + rel for rel in sorted(rels)},
        }
    )


def datatypes_provenance(
    version: str, commit: str, xslt_commit: str, metaschema_commit: str, tag: str
) -> bytes:
    return provenance_bytes(
        {
            "repository": METASCHEMA_REPOSITORY_URL,
            "tag": tag,
            "commit": metaschema_commit,
            "pinned-by": (
                f"{OSCAL_REPOSITORY_URL} v{version} ({commit}), submodule {XSLT_SUBMODULE} "
                f"({xslt_commit}), submodule {METASCHEMA_SUBMODULE}"
            ),
            "files": {DATATYPES_FILE: DATATYPES_UPSTREAM},
        }
    )


def _stage(dest: Path, files: dict[str, bytes], readme: str, provenance: bytes) -> Path:
    """Write ``files`` and the bundle metadata to a new staging dir next to ``dest``.

    Carries over every existing ``hashes.json`` (stale until ``hatch run rehash``).
    """
    staging = Path(tempfile.mkdtemp(prefix=f".{dest.name}.staging-", dir=dest.parent))
    for rel, data in files.items():
        (staging / rel).parent.mkdir(parents=True, exist_ok=True)
        (staging / rel).write_bytes(data)
    (staging / README).write_text(readme, encoding="utf-8", newline="\n")
    (staging / PROVENANCE_NAME).write_bytes(provenance)
    if dest.is_dir():
        for old in dest.rglob(HASHES):
            target = staging / old.relative_to(dest)
            if target.parent.is_dir():
                target.write_bytes(old.read_bytes())
    return staging


def replace_bundles(
    version: str,
    commit: str,
    xslt_commit: str,
    metaschema_commit: str,
    metaschema_tag: str,
    spec_dest: Path,
    datatypes_dest: Path,
) -> None:
    """Run every check, then replace both bundles. Raises ``UpdateError`` naming the failed
    step; on failure before the swap both bundles are left as they were."""
    check_pins(commit, xslt_commit, metaschema_commit, metaschema_tag)
    spec = select_spec_members(ums.download(commit), commit)
    datatypes = fetch_datatypes(metaschema_commit)
    check_files(spec, datatypes)

    retrieved = datetime.now(UTC).date().isoformat()
    stagings: list[Path] = []
    try:
        try:
            stagings.append(
                _stage(
                    Path(spec_dest),
                    spec,
                    render_spec_readme(version, commit, retrieved),
                    spec_provenance(version, commit, list(spec)),
                )
            )
            stagings.append(
                _stage(
                    Path(datatypes_dest),
                    {DATATYPES_FILE: datatypes},
                    render_datatypes_readme(
                        version, commit, xslt_commit, metaschema_commit, metaschema_tag, retrieved
                    ),
                    datatypes_provenance(
                        version, commit, xslt_commit, metaschema_commit, metaschema_tag
                    ),
                )
            )
        except OSError as e:
            raise UpdateError("write staging", str(e)) from e
        try:
            ums._swap(stagings[0], Path(spec_dest))
            ums._swap(stagings[1], Path(datatypes_dest))
        except OSError as e:
            raise UpdateError("replace bundle", str(e)) from e
    finally:
        for staging in stagings:
            shutil.rmtree(staging, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    """CLI entry point. Returns the process exit status."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--version", required=True, help="OSCAL release, e.g. 1.2.3")
    parser.add_argument("--commit", required=True, help="40-hex commit of tag v<version>")
    parser.add_argument("--metaschema-xslt-commit", required=True)
    parser.add_argument("--metaschema-commit", required=True)
    parser.add_argument("--metaschema-tag", required=True)
    parser.add_argument("--spec-dest", required=True, type=Path)
    parser.add_argument("--datatypes-dest", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        replace_bundles(
            args.version,
            args.commit,
            args.metaschema_xslt_commit,
            args.metaschema_commit,
            args.metaschema_tag,
            args.spec_dest,
            args.datatypes_dest,
        )
    except UpdateError as e:
        print(f"ERROR: {e.step}: {e.detail}", file=sys.stderr)  # noqa: T201 - CLI output
        return 1
    print(f"Updated {args.spec_dest} and {args.datatypes_dest}.")  # noqa: T201 - CLI output
    print("Run `hatch run rehash` to regenerate the bundle hashes.json files.")  # noqa: T201 - CLI output
    return 0


if __name__ == "__main__":
    sys.exit(main())
