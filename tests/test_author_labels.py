"""Every content result names its author (#64, decision 2).

- Each registered tool is classified as content-bearing or metadata-only.
- Each content-bearing tool, called on the leak Fixture_Store, returns an ``author`` on the
  result (inside ``origin`` for a single-source result) or on each item of a page that can
  mix sources. The validation result has the per-level and per-entry labels of decision 6.
- Every bundled document matches a registry entry (``tools/sources.py``) and gets a source
  record from the build step.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from bin.build_oscal_db import record_sources
from mcp_server_for_oscal import main
from mcp_server_for_oscal.tools import (
    get_tool_list,
    list_oscal_resources,
    query_component_definition,
    query_documentation,
    query_oscal_models,
    validate_oscal_content,
)
from mcp_server_for_oscal.tools.oscal_store import ORIGIN_BUNDLED, OscalStore
from mcp_server_for_oscal.tools.sources import (
    AUTHOR_KNOWLEDGE_BASE,
    AUTHOR_NIST,
    AUTHOR_OSCAL_BINDINGS,
    AUTHOR_SERVER_ANALYSIS,
    AUTHOR_UNKNOWN,
    AUTHOR_USER,
    BUNDLED_SOURCES,
    bundled_source,
    content_author,
)
from mcp_server_for_oscal.tools.utils import OSCALModelType

from .fixture_store import LeakFixture, build_leak_store

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"

# Tools whose results carry content or rules that someone wrote.
CONTENT_BEARING = frozenset(
    {
        "get_oscal_schema",
        "get_allowed_values",
        "get_constraints",
        "find_references_to",
        "get_definition",
        "get_metaschema_source",
        "list_oscal_resources",
        "query_component_definition",
        "get_capability",
        "validate_oscal_content",
        "validate_oscal_file",
        "list_documents",
        "query_documents",
        "list_child_elements",
        "text_search_oscal",
        "get_child_element",
        "query_oscal_documentation",
        "get_oscal_documentation",
        "get_requirement",
        "find_oscal_fact",
    }
)
# Tools whose results describe the server or the model names, not authored content.
METADATA_ONLY = frozenset({"about", "list_oscal_models"})

_STORE_SINGLETONS = (
    (list_oscal_resources, "_store"),
    (query_component_definition, "_oscal_store"),
    (query_documentation, "_store"),
    (query_oscal_models, "_store"),
)

Args = Callable[[LeakFixture], dict[str, Any]]


def _fixed(**kwargs: Any) -> Args:
    return lambda _f: dict(kwargs)


# Calls that return content on the leak fixture: one or more per content-bearing tool.
CALLS: dict[str, tuple[Args, ...]] = {
    "get_oscal_schema": (
        _fixed(model_name="catalog"),
        _fixed(model_name="system-security-plan", schema_type="xsd"),
    ),
    "get_allowed_values": (
        _fixed(model="component-definition", target="defined-component/@type"),
        _fixed(model="component-definition", target="defined-component/prop/@name"),
    ),
    "get_constraints": (
        _fixed(model="catalog", target="control"),
        _fixed(model="catalog", target="action"),
    ),
    "find_references_to": (_fixed(assembly="component"),),
    "get_definition": (
        _fixed(name="control"),
        _fixed(name="token", kind="datatype"),
        _fixed(name="combine", model="profile"),
    ),
    "get_metaschema_source": (
        _fixed(),
        _fixed(file="oscal_catalog_metaschema.xml"),
        _fixed(file="metaschema-datatypes.xsd"),
        _fixed(file="profile-resolution/profile-resolution-specml.xml"),
    ),
    "get_requirement": (_fixed(requirement_id="req-merge-flat"),),
    "find_oscal_fact": (
        _fixed(subject="combine", model="profile"),
        _fixed(subject="URIDatatype"),
        _fixed(subject="req-merge-flat"),
    ),
    "list_oscal_resources": (_fixed(),),
    "query_component_definition": (
        _fixed(),
        lambda f: {"query_type": "by_uuid", "query_value": f.component_uuid},
        lambda f: {"query_type": "by_uuid", "query_value": f.capability_uuid},
    ),
    "get_capability": (lambda f: {"uuid": f.capability_uuid},),
    "validate_oscal_content": (
        lambda f: {"content": f.valid_json_file.read_text(encoding="utf-8")},
        _fixed(content="{not json"),
    ),
    "validate_oscal_file": (lambda f: {"file_uri": str(f.valid_json_file)},),
    "list_documents": tuple(_fixed(model_type=mt.value) for mt in OSCALModelType),
    "query_documents": tuple(_fixed(model_type=mt.value) for mt in OSCALModelType),
    "list_child_elements": (
        _fixed(element_type="control"),
        _fixed(element_type="component", limit=100),
    ),
    "text_search_oscal": (lambda f: {"query_text": f.text_query},),
    "get_child_element": (
        lambda f: {
            "element_id": f.control.element_id,
            "parent_doc_uuid": f.control.parent_doc_uuid,
        },
    ),
    "query_oscal_documentation": (
        lambda f: {"query": f.doc_query},
        _fixed(query="req-merge-flat"),
    ),
    "get_oscal_documentation": (
        lambda f: {"doc_id": f.user_doc_id},
        lambda f: {"doc_id": f.bundled_doc_id},
        lambda f: {"doc_id": f.awesome_doc_id},
    ),
}

CASES = [
    pytest.param(tool, args, id=f"{tool}-{i}")
    for tool, calls in CALLS.items()
    for i, args in enumerate(calls)
]


@pytest.fixture(scope="module")
def leak(tmp_path_factory: pytest.TempPathFactory) -> Iterator[LeakFixture]:
    fixture = build_leak_store(tmp_path_factory.mktemp("authors"))
    try:
        yield fixture
    finally:
        fixture.store.close()


@pytest.fixture
def installed(leak: LeakFixture, monkeypatch: pytest.MonkeyPatch) -> LeakFixture:
    for module, attr in _STORE_SINGLETONS:
        monkeypatch.setattr(module, attr, getattr(module, attr))
    main._install_store(leak.store)
    monkeypatch.setattr(validate_oscal_content.config, "allow_remote_uris", False)
    monkeypatch.setattr(query_documentation.config, "knowledge_base_id", "")
    return leak


def _tools() -> dict[str, Callable[..., Any]]:
    return {fn.__name__: fn for fn in get_tool_list()}


def _call(name: str, args: dict[str, Any]) -> Any:
    result = _tools()[name](**args)
    return json.loads(result) if isinstance(result, str) else result


def _unlabelled_validation(result: dict) -> list[str]:
    """Decision 6: author on json_schema and bindings_model, on each constraints entry."""
    missing = []
    origin = result.get("origin", {})
    for key in ("oscal-bindings-version", "contract-version"):
        if not origin.get(key):
            missing.append(f"origin.{key}")
    for level in result["levels"]:
        name = level["level"]
        if name == "json_schema" and level.get("author") != AUTHOR_NIST:
            missing.append("json_schema")
        if name == "bindings_model" and level.get("author") != AUTHOR_OSCAL_BINDINGS:
            missing.append("bindings_model")
        if name == "constraints":
            missing += [
                f"constraints entry {i}"
                for i, entry in enumerate(level["errors"])
                if not isinstance(entry, dict) or not entry.get("author")
            ]
    return missing


def unlabelled(tool: str, result: Any) -> list[str]:
    """Return the parts of ``result`` that lack an ``author``; empty when it is labelled."""
    if result is None:
        return ["null result"]
    if tool.startswith("validate_oscal_"):
        return _unlabelled_validation(result)
    origin = result.get("origin")
    if isinstance(origin, dict) and origin.get("author"):
        return []  # single-source result
    if "items" in result:
        return [f"item {i}" for i, item in enumerate(result["items"]) if not item.get("author")]
    if "components" in result:
        if len(result.get("authors", [])) != len(result["components"]):
            return ["authors does not match components"]
        return [f"component {i}" for i, a in enumerate(result["authors"]) if not a]
    return [] if result.get("author") else ["result"]


def test_every_tool_is_classified():
    live = {fn.__name__ for fn in get_tool_list()} | {"about"}
    assert not CONTENT_BEARING & METADATA_ONLY
    assert live == CONTENT_BEARING | METADATA_ONLY, (
        "classify each new tool as content-bearing (and add a call to CALLS) or metadata-only"
    )


def test_every_content_bearing_tool_is_called():
    assert set(CALLS) == CONTENT_BEARING


@pytest.mark.parametrize(("tool", "args"), CASES)
def test_content_result_names_its_author(installed: LeakFixture, tool: str, args: Args):
    result = _call(tool, args(installed))
    assert unlabelled(tool, result) == []


def _finding_entries(result: dict) -> list[dict]:
    entries = list(result.get("nist-findings", []))
    for item in result.get("items", []):
        entries += item.get("nist-findings", [])
    return entries


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("get_definition", {"name": "combine", "model": "profile"}),
        ("get_constraints", {"model": "catalog", "target": "action"}),
        (
            "get_allowed_values",
            {"model": "component-definition", "target": "defined-component/prop/@name"},
        ),
    ],
)
def test_findings_are_the_servers_analysis_and_the_origin_stays_nist(
    installed: LeakFixture, tool: str, args: dict[str, Any]
):
    result = _call(tool, args)
    entries = _finding_entries(result)
    assert entries
    assert {e["author"] for e in entries} == {AUTHOR_SERVER_ANALYSIS}
    assert AUTHOR_SERVER_ANALYSIS != AUTHOR_NIST
    assert result["origin"]["author"] == AUTHOR_NIST


def test_user_and_bundled_documents_are_told_apart(installed: LeakFixture):
    page = _call("list_documents", {"model_type": "component-definition", "limit": 100})
    authors = {item["author"] for item in page["items"]}
    assert AUTHOR_USER in authors
    assert authors - {AUTHOR_USER}, "the fixture also has bundled component definitions"


def test_knowledge_base_hits_are_labelled(installed: LeakFixture, monkeypatch):
    monkeypatch.setattr(query_documentation.config, "knowledge_base_id", "kb")
    monkeypatch.setattr(
        query_documentation,
        "_retrieve",
        lambda _q: {"retrievalResults": [{"content": {"text": "# Overview\n\ntext"}}]},
    )
    page = _call("query_oscal_documentation", {"query": installed.doc_query})
    authors = [item["author"] for item in page["items"]]
    assert AUTHOR_KNOWLEDGE_BASE in authors
    assert AUTHOR_USER in authors


# --------------------------------------------------------------------------------------
# The registry covers every bundled document
# --------------------------------------------------------------------------------------


def test_content_author():
    assert content_author("user", "awesome-oscal.md") == AUTHOR_USER
    assert content_author("bundled", "awesome-oscal.md") == "oscal-club"
    assert content_author("bundled", "OSCAL-Pages-main/src/a.md") == AUTHOR_NIST
    assert content_author("bundled", "aws-oscal-content-v1.0.0.zip/x.json") == "awslabs"
    assert content_author("bundled", "other.json") == AUTHOR_UNKNOWN


def test_registry_names_are_unique():
    assert len({s.author for s in BUNDLED_SOURCES}) == len(BUNDLED_SOURCES)
    assert len({s.match for s in BUNDLED_SOURCES}) == len(BUNDLED_SOURCES)


@pytest.fixture(scope="module")
def bundled_store(tmp_path_factory: pytest.TempPathFactory) -> Iterator[OscalStore]:
    """The bundled data/ content scanned as the build does, with its sources recorded."""
    db = tmp_path_factory.mktemp("bundled") / "s.db"
    store = OscalStore(db_path=str(db), cache_size=4, seed_from_bundled=False)
    try:
        dirs = {name: DATA_DIR / name for name in ("component_definitions", "oscal_docs")}
        for directory in dirs.values():
            store.scan_directory(directory, origin=ORIGIN_BUNDLED)
        record_sources(store, dirs)
        yield store
    finally:
        store.close()


def _bundled_rows(store: OscalStore) -> list[tuple[str, str]]:
    return [
        (r["uuid"], r["relative_name"])
        for r in store._conn.execute(
            "SELECT uuid, relative_name FROM documents WHERE origin = ?", (ORIGIN_BUNDLED,)
        )
    ]


def test_bundled_content_is_scanned(bundled_store: OscalStore):
    assert _bundled_rows(bundled_store)


def test_every_bundled_document_matches_a_source(bundled_store: OscalStore):
    unmatched = [rel for _, rel in _bundled_rows(bundled_store) if bundled_source(rel) is None]
    assert unmatched == []


def test_every_bundled_document_has_a_source_record(bundled_store: OscalStore):
    missing = [
        rel
        for uuid, rel in _bundled_rows(bundled_store)
        if bundled_store.content_source(uuid) is None
    ]
    assert missing == []


def test_only_json_members_of_the_aws_zip_are_indexed(bundled_store: OscalStore):
    aws = [rel for _, rel in _bundled_rows(bundled_store) if rel.startswith("aws-oscal-content-v")]
    assert aws
    assert all(rel.endswith(".json") for rel in aws)


def test_bundled_aws_members_are_not_minified(bundled_store: OscalStore):
    """Decision 4: the bundled files are the upstream files, which are indented."""
    raw = bundled_store._conn.execute(
        "SELECT raw_json FROM documents WHERE relative_name LIKE 'aws-oscal-content-v%' LIMIT 1"
    ).fetchone()["raw_json"]
    assert "\n" in raw
