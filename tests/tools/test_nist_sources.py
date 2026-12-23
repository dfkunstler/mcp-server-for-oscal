"""The missing NIST sources (#66): specification prose, datatypes XSD, and NIST tests.

Acceptance:
- A search for a NIST requirement id or its text returns the requirement, with its origin.
- ``get_definition`` on a datatype returns its XSD pattern and description.

Also: each NIST test is labeled by kind, each documentation result names its version, and
the bundles match the commits that ``bin/update-oscal-schemas.sh`` pins.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest
from hypothesis import given
from hypothesis import strategies as st

from mcp_server_for_oscal.tools import query_documentation, safe_xml
from mcp_server_for_oscal.tools import specification_index as si
from mcp_server_for_oscal.tools.datatype_index import (
    DATATYPES_FILE,
    datatype_key,
    get_datatype_index,
    parse_datatypes,
)
from mcp_server_for_oscal.tools.get_definition import get_definition
from mcp_server_for_oscal.tools.get_metaschema_source import get_metaschema_source
from mcp_server_for_oscal.tools.get_requirement import get_requirement, requirement_tests
from mcp_server_for_oscal.tools.oscal_store import ContentSource
from mcp_server_for_oscal.tools.provenance import (
    VERSION_NONE,
    content_version,
    specification_origin,
)
from mcp_server_for_oscal.tools.query_documentation import query_oscal_documentation
from tests.provenance_oracle import PACKAGE_DIR, read_provenance, sha256_of

SPEC_DIR = PACKAGE_DIR / "oscal_specifications"
DATATYPES_DIR = PACKAGE_DIR / "oscal_datatypes"
UPDATE_SCRIPT = Path(__file__).resolve().parents[2] / "bin" / "update-oscal-schemas.sh"


def _script_var(name: str) -> str:
    match = re.search(
        rf'^{name}="([^"]*)"', UPDATE_SCRIPT.read_text(encoding="utf-8"), re.MULTILINE
    )
    assert match, name
    return match.group(1)


def _spec_index() -> si.SpecificationIndex:
    return si.get_specification_index()


# --------------------------------------------------------------------------------------
# Bundles
# --------------------------------------------------------------------------------------


class TestBundles:
    def test_specification_bundle_names_the_pinned_release(self):
        prov = read_provenance(SPEC_DIR)
        assert prov["repository"] == "https://github.com/usnistgov/OSCAL"
        assert prov["tag"] == "v" + _script_var("CURRENT_RELEASE_VERSION")
        assert prov["commit"] == _script_var("CURRENT_RELEASE_COMMIT")
        for name, path in prov["files"].items():
            assert path == "src/specifications/" + name
            assert (SPEC_DIR / name).is_file()

    def test_datatypes_bundle_names_the_pinned_metaschema_commit(self):
        prov = read_provenance(DATATYPES_DIR)
        assert prov["repository"] == "https://github.com/usnistgov/metaschema"
        assert prov["commit"] == _script_var("METASCHEMA_COMMIT")
        assert prov["tag"] == _script_var("METASCHEMA_TAG")
        assert prov["files"] == {DATATYPES_FILE: "schema/xml/" + DATATYPES_FILE}
        pinned_by = prov["pinned-by"]
        assert _script_var("CURRENT_RELEASE_COMMIT") in pinned_by
        assert _script_var("METASCHEMA_XSLT_COMMIT") in pinned_by

    def test_bundles_hold_the_issue_files(self):
        files = set(read_provenance(SPEC_DIR)["files"])
        assert {si.SPEC_FILE, si.BINDINGS_FILE, si.SPEC_TESTS_FILE} <= files
        assert any(f.startswith(si.EXPECTED_DIR) for f in files)
        assert any(si.file_kind(f) == si.KIND_IMPLEMENTATION_TEST for f in files)


# --------------------------------------------------------------------------------------
# safe_xml
# --------------------------------------------------------------------------------------


class TestSafeXml:
    def test_parses_names_attributes_lines_and_text(self):
        root = safe_xml.parse(b'<a xmlns="urn:x">\n<b id="1">one <i>two</i>\n three</b></a>')
        assert (root.name, root.namespace) == ("a", "urn:x")
        (b,) = root.elements("b")
        assert b.attrs == {"id": "1"}
        assert b.line == 2
        assert b.text() == "one two three"
        assert [e.name for e in root.descendants("i")] == ["i"]

    @pytest.mark.parametrize(
        "data",
        [
            b'<!DOCTYPE a [<!ENTITY x "y">]><a>&x;</a>',
            b'<!DOCTYPE a SYSTEM "file:///etc/passwd"><a/>',
            b"<a><b></a>",
            b"",
        ],
    )
    def test_refuses_doctype_and_malformed_input(self, data: bytes):
        with pytest.raises(safe_xml.XmlRefused):
            safe_xml.parse(data)

    def test_caps_nesting_depth(self):
        depth = safe_xml.MAX_DEPTH + 1
        with pytest.raises(safe_xml.XmlRefused, match="nest"):
            safe_xml.parse(b"<a>" * depth + b"</a>" * depth)


# --------------------------------------------------------------------------------------
# Specification index
# --------------------------------------------------------------------------------------


class TestSpecificationIndex:
    def test_every_requirement_line_holds_its_id(self):
        index = _spec_index()
        lines = index.source_lines(si.SPEC_FILE)
        ids = index.requirement_ids()
        assert len(ids) == len(set(ids)) > 0
        for req_id in ids:
            req = index.requirement(req_id)
            assert req is not None
            # The line is where the start tag begins; its attributes may wrap to the next line.
            assert f'id="{req_id}"' in "".join(lines[req.line - 1 : req.line + 1])
            assert req.statement
            assert req.level in {"must", "should", "may", "recommended"}

    def test_req_merge_flat(self):
        req = _spec_index().requirement("req-merge-flat")
        assert req is not None
        assert req.statement.startswith('Profiles with the "flat" merge directive MUST')
        assert req.section[0] == "Merge Phase"
        assert req.section_id == "merge-flat"

    def test_search_puts_an_exact_id_first(self):
        found = [r.id for r in _spec_index().search("req-merge-flat")]
        assert found[0] == "req-merge-flat"
        assert all("req-merge-flat" in r for r in found)

    def test_search_by_text_needs_every_term(self):
        found = [r.id for r in _spec_index().search("unstructured catalogs grouping nesting")]
        assert found == ["req-merge-flat"]
        assert _spec_index().search("zzzz-not-in-the-spec") == []
        assert _spec_index().search("") == []

    def test_mentions_matches_whole_words_only(self):
        index = _spec_index()
        mentioned = {r.id for r in index.mentions("uri")}
        assert {"req-uri-resolve", "req-uri-base"} <= mentioned
        # `search` finds `uri` inside another word, such as `security`, so it finds more.
        substring_only = {r.id for r in index.search("uri")} - mentioned
        assert substring_only
        for req_id in substring_only:
            req = index.requirement(req_id)
            assert req is not None
            assert not re.search(r"(?<![A-Za-z0-9-])uri(?![A-Za-z0-9-])", req.statement, re.I)

    def test_mentions_matches_a_hyphenated_id_as_one_word(self):
        index = _spec_index()
        assert [r.id for r in index.mentions("req-merge-flat")] == ["req-merge-flat"]
        # `merge-flat` is the tail of a hyphenated word, not a word of its own.
        assert index.mentions("merge-flat") == []

    def test_mentions_ignores_case_and_keeps_document_order(self):
        index = _spec_index()
        assert index.mentions("URI") == index.mentions("uri")
        ids = [r.id for r in index.mentions("merge")]
        assert ids == [i for i in index.requirement_ids() if i in set(ids)]

    def test_mentions_of_nothing_is_empty(self):
        index = _spec_index()
        assert index.mentions("") == []
        assert index.mentions("   ") == []
        assert index.mentions("zzzz-not-in-the-spec") == []

    def test_test_bindings_point_into_the_bundle(self):
        index = _spec_index()
        files = set(index.source_files())
        for req_id in index.requirement_ids():
            for test in index.implementation_tests(req_id):
                assert test.file is None or test.file in files
                assert test.expected_output is None or test.expected_output in files
                assert test.file is not None or test.expected_output is None
            for spec_test in index.spec_tests(req_id):
                assert spec_test.source_profile in files
                assert spec_test.expected_catalog in files

    def test_every_served_file_has_a_kind(self):
        assert all(si.file_kind(f) for f in _spec_index().source_files())
        assert si.file_kind("profile-resolution/readme.md") is None

    def test_unlisted_file_is_not_read(self, tmp_path: Path):
        with pytest.raises(si.SpecificationLoadError, match="not listed"):
            si.read_bounded(tmp_path, "x.xml", frozenset(), "specification")

    def test_oversized_file_is_refused(self, tmp_path: Path):
        (tmp_path / "x.xml").write_bytes(b"x" * (si.MAX_FILE_BYTES + 1))
        with pytest.raises(si.SpecificationLoadError, match="too large"):
            si.read_bounded(tmp_path, "x.xml", frozenset({"x.xml"}), "specification")

    @given(path=st.sampled_from(["../x.xml", "/etc/passwd", "a\\b.xml", "", None, 3]))
    def test_unsafe_test_paths_are_dropped(self, path: object):
        assert si._spec_name(path) is None


# --------------------------------------------------------------------------------------
# get_requirement
# --------------------------------------------------------------------------------------


class TestGetRequirement:
    def test_returns_requirement_with_tests_and_origin(self):
        result = get_requirement(requirement_id="req-uri-resolve")
        assert result["id"] == "req-uri-resolve"
        assert result["level"] == "must"
        assert result["source-file"] == si.SPEC_FILE
        kinds = [t["kind"] for t in result["tests"]]
        assert kinds == ["implementation-test", "expected-output", "spec-test"]
        assert set(result["evidence"]) == set(kinds)
        assert all(text.startswith("Evidence of intent") for text in result["evidence"].values())
        spec_test = result["tests"][2]
        assert spec_test["selections"] == [
            "./oscal:group/oscal:title",
            "./oscal:group/oscal:control/oscal:title",
        ]
        # Every cited file is in the origin, with its upstream path and hash.
        cited = {result["source-file"]}
        for test in result["tests"]:
            cited |= {test.get("file"), test.get("source-file")} - {None}
            cited |= {test.get("binding", {}).get("source-file")} - {None}
        prov = read_provenance(SPEC_DIR)
        origin = result["origin"]
        assert origin["author"] == "nist"
        assert origin["tag"] == prov["tag"]
        assert set(origin["files"]) == cited
        for name, entry in origin["files"].items():
            assert entry == {"path": prov["files"][name], "sha256": sha256_of(SPEC_DIR / name)}

    def test_the_shared_builder_gives_the_tests_and_cited_files_of_the_result(self):
        index = _spec_index()
        req = index.requirement("req-uri-resolve")
        assert req is not None
        tests, cited = requirement_tests(index, req)
        result = get_requirement(requirement_id="req-uri-resolve")
        assert tests == result["tests"]
        assert cited == set(result["origin"]["files"])
        assert si.SPEC_FILE in cited

    def test_pending_tests_are_labeled(self):
        tests = get_requirement(requirement_id="req-internal-resolve3")["tests"]
        assert tests == [
            {
                "kind": "implementation-test",
                "description": "PENDING test design (retrieval)",
                "status": "pending",
                "binding": {"source-file": si.BINDINGS_FILE, "line": tests[0]["binding"]["line"]},
            }
        ]

    @pytest.mark.parametrize("bad", ["req-merge-flatt", "", "x" * 201, "/srv/oscal/secret.xml"])
    def test_unknown_id_lists_nearest_without_echo(self, bad: str):
        with pytest.raises(ValueError, match=r"^Unknown requirement id") as exc:
            get_requirement(requirement_id=bad)
        message = str(exc.value)
        assert "Nearest requirement ids: " in message
        if bad:
            assert bad not in message

    def test_non_string_id_is_rejected(self):
        with pytest.raises(ValueError, match="expected a string"):
            get_requirement(requirement_id=3)  # type: ignore[arg-type]


# --------------------------------------------------------------------------------------
# Datatypes and get_definition
# --------------------------------------------------------------------------------------


class TestDatatypes:
    @pytest.mark.parametrize(
        ("name", "key"),
        [
            ("TokenDatatype", "token"),
            ("token", "token"),
            ("uri-reference", "urireference"),
            ("URIReferenceDatatype", "urireference"),
            ("ip-v4-address", "ipv4address"),
            ("IPV4AddressDatatype", "ipv4address"),
            ("Datatype", "datatype"),
        ],
    )
    def test_key(self, name: str, key: str):
        assert datatype_key(name) == key

    def test_each_uri_pattern_line_holds_its_pattern_value(self):
        index = get_datatype_index()
        (uri,) = index.find("URIDatatype")
        lines = index.source_lines()
        assert uri.patterns
        for pattern in uri.patterns:
            assert pattern.line > uri.line
            assert pattern.value in lines[pattern.line - 1]
            assert "<xs:pattern" in lines[pattern.line - 1]

    def test_the_uri_description_line_holds_its_text(self):
        index = get_datatype_index()
        (uri,) = index.find("URIDatatype")
        assert uri.description_line is not None
        line = index.source_lines()[uri.description_line - 1]
        assert uri.description in line
        assert "<xs:documentation" in line
        assert uri.line < uri.description_line < uri.patterns[0].line

    def test_every_pattern_and_description_line_is_an_xsd_element(self):
        index = get_datatype_index()
        lines = index.source_lines()
        for name in index.names():
            for datatype in index.find(name):
                if datatype.description_line is not None:
                    assert "<xs:documentation" in lines[datatype.description_line - 1], name
                else:
                    assert datatype.description == "", name
                for pattern in datatype.patterns:
                    assert "<xs:pattern" in lines[pattern.line - 1], name

    def test_every_datatype_line_holds_its_name(self):
        index = get_datatype_index()
        lines = index.source_lines()
        assert len(index.names()) == 21
        undocumented = []
        for name in index.names():
            (datatype,) = index.find(name)
            assert f'name="{name}"' in lines[datatype.line - 1]
            if not datatype.description:
                undocumented.append(name)
        # The only simpleType without xs:documentation at the pinned commit.
        assert undocumented == ["YearMonthDurationDatatype"]

    def test_union_member_types(self):
        data = (
            b'<xs:schema xmlns:xs="http://www.w3.org/2001/XMLSchema">'
            b'<xs:simpleType name="AType"><xs:union memberTypes="B C"/></xs:simpleType>'
            b"</xs:schema>"
        )
        (datatype,) = parse_datatypes(data)
        assert datatype.member_types == ("B", "C")
        assert datatype.patterns == ()

    @pytest.mark.parametrize("name", ["token", "TokenDatatype"])
    def test_get_definition_returns_pattern_and_description(self, name: str):
        page = get_definition(name=name)
        (item,) = page["items"]
        assert item == {
            "kind": "datatype",
            "name": "TokenDatatype",
            "description": item["description"],
            "base": "StringDatatype",
            "patterns": [
                {
                    "pattern": r"(\p{L}|_)(\p{L}|\p{N}|[.\-_])*",
                    "description": "A single token may not contain whitespace.",
                }
            ],
            "source-file": DATATYPES_FILE,
            "line": item["line"],
        }
        assert item["description"].startswith("A non-empty, non-colonized name")
        prov = read_provenance(DATATYPES_DIR)
        assert page["origin"]["files"][DATATYPES_FILE] == {
            "path": prov["files"][DATATYPES_FILE],
            "sha256": sha256_of(DATATYPES_DIR / DATATYPES_FILE),
            "repository": prov["repository"],
            "tag": prov["tag"],
            "commit": prov["commit"],
            "pinned-by": prov["pinned-by"],
        }

    def test_definition_name_keeps_its_results_without_kind(self):
        kinds = {item["kind"] for item in get_definition(name="uuid", limit=100)["items"]}
        assert "datatype" not in kinds
        (item,) = get_definition(name="uuid", kind="datatype")["items"]
        assert item["name"] == "UUIDDatatype"

    def test_unknown_datatype_lists_datatype_names(self):
        with pytest.raises(ValueError, match=r"^Unknown datatype") as exc:
            get_definition(name="tokn", kind="datatype")
        assert "TokenDatatype" in str(exc.value)

    def test_datatypes_ignore_model_scope(self):
        (item,) = get_definition(name="token", model="catalog")["items"]
        assert item["kind"] == "datatype"


# --------------------------------------------------------------------------------------
# get_metaschema_source
# --------------------------------------------------------------------------------------


class TestSourceFiles:
    def test_reads_specification_and_xsd_lines_verbatim(self):
        req = _spec_index().requirement("req-merge-flat")
        assert req is not None
        result = get_metaschema_source(file=si.SPEC_FILE, start_line=req.line, line_count=1)
        expected = (SPEC_DIR / si.SPEC_FILE).read_text(encoding="utf-8").splitlines(True)
        assert result["text"] == expected[req.line - 1]
        assert set(result["origin"]["files"]) == {si.SPEC_FILE}

        result = get_metaschema_source(file=DATATYPES_FILE, line_count=3)
        expected = (DATATYPES_DIR / DATATYPES_FILE).read_text(encoding="utf-8").splitlines(True)
        assert result["text"] == "".join(expected[:3])

    def test_listing_labels_each_test_file(self):
        listing = get_metaschema_source()
        entries = {e["file"]: e for e in listing["files"]}
        assert entries[DATATYPES_FILE]["kind"] == "datatypes"
        assert entries[si.SPEC_FILE]["kind"] == "specification"
        assert set(listing["evidence"]) == {"spec-test", "implementation-test", "expected-output"}
        known = set(_spec_index().requirement_ids())
        unbound = []
        for name, entry in entries.items():
            if entry.get("kind") == si.KIND_EXPECTED_OUTPUT:
                assert set(entry["bound-to"]) <= known
                if not entry["bound-to"]:
                    assert entry["note"] == si.UNBOUND_EVIDENCE
                    unbound.append(name)
        assert unbound, "the v1.2.3 tests hold expected outputs that no requirement binds"


# --------------------------------------------------------------------------------------
# query_oscal_documentation and documentation versions
# --------------------------------------------------------------------------------------


@pytest.fixture
def no_docs():
    """A local search with no documentation pages, so only requirement hits are returned."""
    with (
        patch.object(query_documentation.config, "knowledge_base_id", ""),
        patch.object(query_documentation, "_store", None),
        patch.object(query_documentation, "_local_page", return_value={"items": [], "total": 0}),
    ):
        yield


class TestRequirementHits:
    @pytest.mark.usefixtures("no_docs")
    def test_search_by_id_returns_the_requirement_with_origin(self):
        page = query_oscal_documentation(query="req-merge-flat", limit=1)
        (item,) = page["items"]
        assert item["requirementId"] == "req-merge-flat"
        assert item["author"] == "nist"
        assert item["version"] == "OSCAL " + read_provenance(SPEC_DIR)["tag"]
        assert "docId" not in item
        assert page["origin"] == specification_origin((si.SPEC_FILE,))
        assert page["hasMore"] is True

    @pytest.mark.usefixtures("no_docs")
    def test_search_by_text_returns_the_requirement(self):
        page = query_oscal_documentation(query="unstructured catalogs with no grouping")
        assert [i["requirementId"] for i in page["items"]] == ["req-merge-flat"]

    def test_requirements_interleave_with_pages_and_walk_once(self):
        docs = [
            {
                "docId": f"d{i}",
                "title": f"doc {i}",
                "snippet": "",
                "author": "user",
                "version": VERSION_NONE,
            }
            for i in range(5)
        ]

        def local_page(_query: str, offset: int, limit: int) -> dict:
            return {"items": docs[offset : offset + limit], "total": len(docs)}

        with (
            patch.object(query_documentation.config, "knowledge_base_id", ""),
            patch.object(query_documentation, "_local_page", side_effect=local_page),
        ):
            reqs = query_documentation.requirement_items("req-merge-flat")
            walked: list[dict] = []
            offset = 0
            while True:
                page = query_oscal_documentation(query="req-merge-flat", offset=offset, limit=2)
                walked += page["items"]
                assert ("origin" in page) == any("requirementId" in i for i in page["items"])
                if not page["hasMore"]:
                    break
                offset += len(page["items"])
        assert walked == query_documentation.interleave(reqs, docs)
        assert page["total"] == len(reqs) + len(docs)

    def test_no_requirement_hit_keeps_the_documentation_path(self):
        with (
            patch.object(query_documentation.config, "knowledge_base_id", ""),
            patch.object(query_documentation, "query_local") as local,
        ):
            local.return_value = {"items": [], "total": 0}
            assert query_oscal_documentation(query="zzzz-nothing") == local.return_value
        local.assert_called_once_with("zzzz-nothing", 0, 10)


class TestDocumentationVersion:
    def test_page_names_its_commit_and_no_release(self):
        source = ContentSource(
            repository="https://github.com/usnistgov/OSCAL-Pages",
            commit="eeb69d73b286ff75423017ad28fad8654d1f5c38",
            path="src/content/learn/a.md",
            sha256="0" * 64,
            author="nist",
        )
        assert content_version(source) == (
            "OSCAL-Pages commit eeb69d73b286; no release tag fixes this page"
        )

    def test_content_without_source_has_no_version(self):
        assert content_version(None) == VERSION_NONE

    def test_requirement_hit_items_are_json(self):
        items = query_documentation.requirement_items("flat")
        assert items
        assert json.loads(json.dumps(items)) == items
