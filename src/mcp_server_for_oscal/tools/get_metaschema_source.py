"""
Tool for reading a bounded line range of a bundled NIST source file.

The raw fallback for the Metaschema tools and ``get_requirement`` (Requirement 11, design
OQ6; #66): callers use it to check a ``source-file``/``line`` citation or read context the
query tools do not summarize. The files are the Metaschema modules, the datatypes XSD, and
the profile resolution specification with its NIST tests. ``file`` is looked up by exact
match in the indexes' allowlists before anything is read, and lines come only from the
indexes; this module never opens a file (Requirement 7.1).
"""

import logging
from typing import Annotated

from mcp.server.mcpserver import Context
from strands import tool

from mcp_server_for_oscal.tools.datatype_index import DATATYPES_FILE, get_datatype_index
from mcp_server_for_oscal.tools.descriptions import LineCount, ParamDoc, StartLine
from mcp_server_for_oscal.tools.metaschema_index import get_index
from mcp_server_for_oscal.tools.provenance import metaschema_origin
from mcp_server_for_oscal.tools.specification_index import (
    EVIDENCE,
    KIND_EXPECTED_OUTPUT,
    KIND_IMPLEMENTATION_TEST,
    UNBOUND_EVIDENCE,
    SpecificationIndex,
    file_kind,
    get_specification_index,
)
from mcp_server_for_oscal.tools.utils import (
    MAX_LINE_COUNT,  # noqa: F401 - re-exported for tests
    check_line_count,
    check_line_range,
    lines_within_budget,
    try_notify_client_error,
)

logger = logging.getLogger(__name__)


@tool()
def get_metaschema_source(
    file: Annotated[
        str | None,
        ParamDoc(
            'Bundle-relative path exactly as listed, e.g. "oscal_component_metaschema.xml". '
            "Omit to list the files."
        ),
    ] = None,
    start_line: StartLine = 1,
    line_count: LineCount = 200,
    ctx: Context | None = None,
) -> dict:
    """Read a line range of a bundled NIST source file (Metaschema, datatypes XSD,
    specification, tests) verbatim, or list the files with line counts and kinds when `file`
    is omitted. Use when checking a `source-file` and `line` from get_definition,
    get_constraints, get_requirement, or a sibling tool. A response may hold fewer lines to
    fit the response budget; continue from `end-line` + 1 while `has-more` is true."""
    logger.debug(
        "get_metaschema_source(file: %s, start_line: %s, line_count: %s)",
        file,
        start_line,
        line_count,
    )
    try:
        index = get_index()
        spec = get_specification_index()
        metaschema_files = index.source_files()
        spec_files = spec.source_files()
        files = (*metaschema_files, DATATYPES_FILE, *spec_files)
        if file is None:
            known = frozenset(spec.requirement_ids())
            return {
                "files": [
                    *(
                        {"file": f, "line-count": len(index.source_lines(f))}
                        for f in metaschema_files
                    ),
                    {
                        "file": DATATYPES_FILE,
                        "line-count": len(get_datatype_index().source_lines()),
                        "kind": "datatypes",
                    },
                    *(_spec_file_entry(spec, f, known) for f in spec_files),
                ],
                "evidence": dict(EVIDENCE),
                "origin": metaschema_origin(()),
            }

        # Exact-match allowlist lookup and line_count check before any read (11.3, 11.7).
        _check_file(file, files)
        check_line_count(line_count)
        if file == DATATYPES_FILE:
            lines = get_datatype_index().source_lines()
        elif file in spec_files:
            lines = spec.source_lines(file)
        else:
            lines = index.source_lines(file)
        check_line_range(start_line, line_count, len(lines), noun="file")
    except ValueError as err:  # includes the load errors, whose messages are client-safe
        try_notify_client_error(str(err), ctx)
        raise

    return _within_budget(file, lines, start_line, line_count)


# --------------------------------------------------------------------------------------
# Argument checks (Requirements 11.3, 11.6)
# --------------------------------------------------------------------------------------


def _spec_file_entry(spec: SpecificationIndex, name: str, known: frozenset[str]) -> dict:
    """A listing entry of a specification file: its kind and, for a test file, the
    specification requirements that bind it (#66)."""
    kind = file_kind(name)
    entry: dict = {"file": name, "line-count": len(spec.source_lines(name)), "kind": kind}
    if kind in (KIND_EXPECTED_OUTPUT, KIND_IMPLEMENTATION_TEST):
        bound = [r for r in spec.bound_requirements(name) if r in known]
        entry["bound-to"] = bound
        if kind == KIND_EXPECTED_OUTPUT and not bound:
            entry["note"] = UNBOUND_EVIDENCE
    return entry


def _check_file(file: object, files: tuple[str, ...]) -> None:
    """Raise ``ValueError`` listing the available files unless ``file`` is one exactly."""
    if isinstance(file, str) and file in files:
        return
    # The rejected value is not echoed: it may be an absolute path, which no client-facing
    # message may contain (Requirement 4.11, RC-13).
    available = ", ".join(files)
    msg = (
        "Unknown bundled source file. Use a bundle-relative path exactly as listed. "
        f"Available files: {available}"
    )
    raise ValueError(msg)


def _within_budget(file: str, lines: tuple[str, ...], start: int, line_count: int) -> dict:
    """The largest whole-line range from ``start`` that fits the response budget (11.4)."""
    base = {"file": file, "origin": metaschema_origin((file,))}
    return lines_within_budget(base, lines, start, line_count)
