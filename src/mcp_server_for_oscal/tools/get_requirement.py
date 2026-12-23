"""
Tool for reading one requirement of the NIST profile resolution specification (#66).

Returns the requirement at the OSCAL release tag, with its section, source line, and the NIST
tests that bear on it, each labeled by kind. All data comes from ``specification_index``.
"""

import logging
from typing import Annotated, Final

from mcp.server.mcpserver import Context
from strands import tool

from mcp_server_for_oscal.tools.descriptions import ParamDoc
from mcp_server_for_oscal.tools.metaschema_common import suggest_definition_names
from mcp_server_for_oscal.tools.provenance import specification_origin
from mcp_server_for_oscal.tools.specification_index import (
    BINDINGS_FILE,
    EVIDENCE,
    KIND_EXPECTED_OUTPUT,
    KIND_IMPLEMENTATION_TEST,
    KIND_SPEC_TEST,
    SPEC_FILE,
    SPEC_TESTS_FILE,
    Requirement,
    SpecificationIndex,
    SpecificationLoadError,
    get_specification_index,
)
from mcp_server_for_oscal.tools.utils import try_notify_client_error

logger = logging.getLogger(__name__)

MAX_ID_CHARS: Final = 200
SECTION_SEPARATOR: Final = " > "


@tool()
def get_requirement(
    requirement_id: Annotated[
        str,
        ParamDoc(
            "Requirement id of the NIST profile resolution specification, matched exactly, "
            'e.g. "req-merge-flat".'
        ),
    ],
    ctx: Context | None = None,
) -> dict:
    """Get a requirement of the NIST OSCAL profile resolution specification by id, with its
    level, statement, section, source line, and the NIST tests that bear on it, each labeled
    by kind and evidence weight. Use when a query_oscal_documentation hit has a
    `requirementId`, or to check how NIST reads a requirement."""
    logger.debug("get_requirement(requirement_id: %s)", requirement_id)
    try:
        index = get_specification_index()
        if not isinstance(requirement_id, str):
            msg = f"Invalid requirement id: expected a string, got {type(requirement_id).__name__}"
            raise ValueError(msg)  # noqa: TRY004 - tools raise ValueError for every bad argument
        requirement = (
            index.requirement(requirement_id) if 1 <= len(requirement_id) <= MAX_ID_CHARS else None
        )
        if requirement is None:
            raise ValueError(_unknown_message(requirement_id, index))
    except ValueError as err:  # includes SpecificationLoadError, whose message is client-safe
        try_notify_client_error(str(err), ctx)
        raise
    return requirement_result(index, requirement_id)


def _unknown_message(requirement_id: str, index: SpecificationIndex) -> str:
    # The rejected value is not echoed: it may be a path, which no client-facing message may
    # contain (#45). The nearest ids are specification ids.
    nearest = ", ".join(suggest_definition_names(requirement_id, index.requirement_ids()))
    return (
        "Unknown requirement id. Use an id from a query_oscal_documentation hit. "
        f"Nearest requirement ids: {nearest}"
    )


def requirement_tests(index: SpecificationIndex, req: Requirement) -> tuple[list[dict], set[str]]:
    """The NIST tests of a requirement, each labeled by kind, and the files they cite.

    Shared by ``get_requirement`` and ``find_oscal_fact``. The cited files always include the
    specification file, for the requirement itself.
    """
    tests: list[dict] = []
    cited = {SPEC_FILE}
    expected_outputs: list[str] = []
    for test in index.implementation_tests(req.id):
        item: dict = {"kind": KIND_IMPLEMENTATION_TEST}
        if test.file is not None:
            item["file"] = test.file
            cited.add(test.file)
        if test.description:
            item["description"] = test.description
        item["status"] = "pending" if test.pending else "active"
        item["binding"] = {"source-file": BINDINGS_FILE, "line": test.line}
        cited.add(BINDINGS_FILE)
        if test.expected_output is not None:
            item["expected-output"] = test.expected_output
            if test.expected_output not in expected_outputs:
                expected_outputs.append(test.expected_output)
        tests.append(item)
    known = set(index.requirement_ids())
    for name in expected_outputs:
        tests.append(
            {
                "kind": KIND_EXPECTED_OUTPUT,
                "file": name,
                "bound-to": [r for r in index.bound_requirements(name) if r in known],
            }
        )
        cited.add(name)
    for spec_test in index.spec_tests(req.id):
        tests.append(
            {
                "kind": KIND_SPEC_TEST,
                "description": spec_test.description,
                "source-profile": spec_test.source_profile,
                "expected-catalog": spec_test.expected_catalog,
                "selections": list(spec_test.selections),
                "source-file": SPEC_TESTS_FILE,
            }
        )
        cited.add(SPEC_TESTS_FILE)
    return tests, cited


def requirement_result(index: SpecificationIndex, requirement_id: str) -> dict:
    """The result of ``get_requirement`` for a known id."""
    req = index.requirement(requirement_id)
    if req is None:  # pragma: no cover - callers check the id first
        raise SpecificationLoadError(f"Unknown requirement id {requirement_id}")
    tests, cited = requirement_tests(index, req)
    kinds = {t["kind"] for t in tests}
    result: dict = {
        "id": req.id,
        "level": req.level,
        "statement": req.statement,
        "section": SECTION_SEPARATOR.join(req.section),
        "section-id": req.section_id,
        "source-file": SPEC_FILE,
        "line": req.line,
        "tests": tests,
    }
    if kinds:
        result["evidence"] = {k: EVIDENCE[k] for k in sorted(kinds)}
    result["origin"] = specification_origin(cited)
    return result
