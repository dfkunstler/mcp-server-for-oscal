"""The findings bundle of the NIST sources (#65): the startup digest check and the loader."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from mcp_server_for_oscal.tools.nist_findings import (
    FINDINGS_DIR,
    FINDINGS_FILE,
    FindingsIndex,
    verify_findings_digests,
)
from mcp_server_for_oscal.tools.utils import write_manifest


def _manifest(directory: Path) -> None:
    write_manifest(
        directory,
        {
            "commit": "",
            "file_hashes": {
                p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                for p in sorted(directory.iterdir())
                if p.is_file() and p.name != "hashes.json"
            },
        },
    )


@pytest.fixture
def package(tmp_path: Path) -> Path:
    schemas = tmp_path / "oscal_schemas"
    schemas.mkdir()
    (schemas / "oscal_complete_schema.json").write_text("{}", encoding="utf-8")
    _manifest(schemas)
    shared = tmp_path / "oscal_metaschema" / "shared-constraints"
    shared.mkdir(parents=True)
    (shared / "a.ent").write_text("<!-- a -->", encoding="utf-8")
    _manifest(shared)
    findings = tmp_path / "oscal_findings"
    findings.mkdir()
    digests = {
        "oscal_metaschema/shared-constraints/a.ent": hashlib.sha256(b"<!-- a -->").hexdigest(),
        "oscal_schemas/oscal_complete_schema.json": hashlib.sha256(b"{}").hexdigest(),
    }
    (findings / "findings.json").write_text(
        json.dumps({"nist-files": digests, "findings": []}), encoding="utf-8"
    )
    return tmp_path


def _rewrite(package: Path, change) -> None:
    path = package / "oscal_findings" / "findings.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    change(document)
    path.write_text(json.dumps(document), encoding="utf-8")


class TestVerifyFindingsDigests:
    def test_matching_digests_pass(self, package: Path) -> None:
        verify_findings_digests(package)

    def test_a_different_digest_fails_and_names_the_file(self, package: Path) -> None:
        _rewrite(package, lambda d: d["nist-files"].update({"oscal_schemas/oscal_complete_schema.json": "0" * 64}))
        with pytest.raises(RuntimeError, match="oscal_complete_schema.json"):
            verify_findings_digests(package)

    def test_a_file_the_manifest_does_not_list_fails(self, package: Path) -> None:
        _rewrite(package, lambda d: d["nist-files"].update({"oscal_schemas/other.json": "0" * 64}))
        with pytest.raises(RuntimeError, match="does not list"):
            verify_findings_digests(package)

    def test_no_recorded_digests_fails(self, package: Path) -> None:
        _rewrite(package, lambda d: d.update({"nist-files": {}}))
        with pytest.raises(ValueError, match="no NIST file digests"):
            verify_findings_digests(package)

    def test_missing_findings_fail(self, package: Path) -> None:
        (package / "oscal_findings" / "findings.json").unlink()
        with pytest.raises(OSError):
            verify_findings_digests(package)

    def test_bundled_findings_match_the_bundled_nist_files(self) -> None:
        from mcp_server_for_oscal.tools.nist_findings import PACKAGE_DIR

        verify_findings_digests(PACKAGE_DIR)


# ------------------------------------------------------------------------------------------
# Loader, index and the three tools (tasks 5.1 to 5.6)
# ------------------------------------------------------------------------------------------

from mcp_server_for_oscal.tools import nist_findings  # noqa: E402
from mcp_server_for_oscal.tools.get_allowed_values import get_allowed_values  # noqa: E402
from mcp_server_for_oscal.tools.get_constraints import get_constraints  # noqa: E402
from mcp_server_for_oscal.tools.get_definition import get_definition  # noqa: E402
from mcp_server_for_oscal.tools.sources import AUTHOR_NIST, AUTHOR_SERVER_ANALYSIS  # noqa: E402
from mcp_server_for_oscal.tools.utils import RESPONSE_BUDGET  # noqa: E402

PROP_NAME = "defined-component/prop/@name"


def _finding(key: str, cls: str, subject: tuple[str, int]) -> dict:
    return {
        "key": key,
        "class": cls,
        "summary": "s",
        "subjects": [{"source-file": subject[0], "line": subject[1]}],
        "sources": [{"source-file": "a.xml", "role": "r", "line": 1, "quote": "q"}],
    }


def test_the_server_analysis_is_not_attributed_to_nist():
    assert AUTHOR_SERVER_ANALYSIS != AUTHOR_NIST
    assert AUTHOR_SERVER_ANALYSIS != "nist"


def test_index_looks_up_by_subject_and_leaves_out_restrictions():
    index = nist_findings.FindingsIndex.from_document(
        {
            "findings": [
                _finding("k1", "defect", ("a.xml", 5)),
                _finding("k2", "restriction", ("a.xml", 5)),
                _finding("k3", "ambiguity", ("a.xml", 6)),
            ]
        }
    )
    assert [f.key for f in index.for_subject("a.xml", 5)] == ["k1"]
    assert [e["key"] for e in index.entries_for("a.xml", 6)] == ["k3"]
    assert index.entries_for("a.xml", 7) == []
    assert {f.key for f in index.all_findings()} == {"k1", "k2", "k3"}
    assert index.entries_for("a.xml", 5)[0]["author"] == AUTHOR_SERVER_ANALYSIS


def test_entry_names_metaschema_sources_by_line_and_json_sources_by_pointer():
    finding = nist_findings.Finding(
        key="k",
        cls="defect",
        summary="s",
        subjects=(("a.xml", 1),),
        sources=(
            {"source-file": "a.xml", "role": "m", "line": 3, "quote": "<x/>"},
            {
                "source-file": "oscal_complete_schema.json",
                "role": "j",
                "pointers": ["#/definitions/x"],
                "quote": {"type": "object"},
            },
        ),
    )
    first, second = finding.entry()["sources"]
    assert first == {"source-file": "a.xml", "role": "m", "line": 3}
    assert second["pointers"] == ["#/definitions/x"]
    assert second["quote"] == {"type": "object"}


def test_the_bundled_findings_load():
    index = nist_findings.get_findings_index()
    assert len(index.all_findings()) >= 1
    assert all(f.subjects for f in index.all_findings())


def test_combine_in_profile_carries_pointers_and_quote():
    page = get_definition(name="combine", model="profile")
    (entry,) = page["items"][0]["nist-findings"]
    assert entry["class"] == "disagreement"
    assert entry["author"] == AUTHOR_SERVER_ANALYSIS
    metaschema, json_source = entry["sources"]
    assert metaschema["source-file"] == "oscal_profile_metaschema.xml"
    assert "line" in metaschema
    assert "quote" not in metaschema
    assert json_source["source-file"] == "oscal_complete_schema.json"
    assert len(json_source["pointers"]) == 3
    assert json_source["quote"]["type"] == "object"


def test_control_in_catalog_has_no_findings_key():
    page = get_definition(name="control", model="catalog")
    assert all("nist-findings" not in item for item in page["items"])


def test_a_restriction_is_not_reported():
    index = nist_findings.get_findings_index()
    restricted = [f for f in index.all_findings() if f.cls == "restriction"]
    assert restricted
    page = get_definition(name="DateTimeWithTimezoneDatatype", kind="datatype", model="catalog")
    keys = {e["key"] for item in page["items"] for e in item.get("nist-findings", [])}
    assert keys
    assert keys.isdisjoint(f.key for f in restricted)
    assert {e["class"] for item in page["items"] for e in item["nist-findings"]} <= {
        "disagreement",
        "defect",
        "ambiguity",
    }


def test_action_constraints_with_findings_are_defects():
    page = get_constraints(model="catalog", target="action")
    by_id = {item["constraint-id"]: item for item in page["items"]}
    for constraint_id in (
        "oscal-metadata-action-type-values",
        "oscal-metadata-action-system-values",
    ):
        assert [e["class"] for e in by_id[constraint_id]["nist-findings"]] == ["defect"]


def test_two_constraints_with_one_id_only_the_flagged_one_has_the_finding():
    page = get_constraints(model="component-definition", target="defined-component")
    flagged = [
        item
        for item in page["items"]
        if item.get("constraint-id") == "oscal-component-inherited-uuid-value-datatype"
    ]
    assert flagged
    other = get_constraints(model="component-definition", target="system-component")
    others = [
        item
        for item in other["items"]
        if item.get("constraint-id") == "oscal-component-inherited-uuid-value-datatype"
    ]
    assert others
    flagged_keys = {e["key"] for item in flagged for e in item.get("nist-findings", [])}
    other_keys = {e["key"] for item in others for e in item.get("nist-findings", [])}
    assert flagged_keys
    assert flagged_keys.isdisjoint(other_keys)


def test_closed_list_page_lists_each_finding_once_and_items_carry_none():
    page = get_allowed_values(model="component-definition", target=PROP_NAME, limit=25)
    entries = page["nist-findings"]
    keys = [e["key"] for e in entries]
    assert keys
    assert len(keys) == len(set(keys))
    assert all(e["class"] == "defect" for e in entries)
    assert all("nist-findings" not in item for item in page["items"])
    assert len(json.dumps(page)) <= RESPONSE_BUDGET


def test_page_without_a_finding_has_no_key():
    page = get_allowed_values(model="catalog", target="party/@type", limit=25)
    assert "nist-findings" not in page


def test_a_page_lists_only_findings_of_the_constraints_it_shows():
    full = get_allowed_values(model="component-definition", target=PROP_NAME, limit=100)
    assert full["total"] > 1
    every = {e["key"] for e in full["nist-findings"]}
    walked: set[str] = set()
    for offset in range(0, full["total"], 5):
        part = get_allowed_values(
            model="component-definition", target=PROP_NAME, offset=offset, limit=5
        )
        keys = {e["key"] for e in part.get("nist-findings", [])}
        assert keys <= every
        walked |= keys
    assert walked == every


def _files(page: dict) -> set[str]:
    return set(page["origin"]["files"])


def test_origin_lists_the_json_schema_a_finding_cites():
    page = get_definition(name="combine", model="profile")
    assert "oscal_complete_schema.json" in _files(page)
    assert "oscal_profile_metaschema.xml" in _files(page)
    assert page["origin"]["author"] == AUTHOR_NIST
    assert page["origin"]["files"]["oscal_complete_schema.json"]["path"].endswith(
        "oscal_complete_schema.json"
    )


def test_origin_of_every_tool_covers_each_cited_file():
    pages = [
        get_definition(name="combine", model="profile"),
        get_definition(name="DateTimeWithTimezoneDatatype", kind="datatype", model="catalog"),
        get_constraints(model="catalog", target="action"),
        get_constraints(model="component-definition", target="defined-component"),
        get_allowed_values(model="component-definition", target=PROP_NAME, limit=25),
    ]
    for page in pages:
        entries = [e for item in page["items"] for e in item.get("nist-findings", [])]
        entries += page.get("nist-findings", [])
        assert entries
        cited = {s["source-file"] for e in entries for s in e["sources"]}
        assert cited <= _files(page)


def test_pages_with_findings_stay_within_the_budget_and_keep_quotes_whole():
    pages = [
        get_allowed_values(model="component-definition", target=PROP_NAME, limit=100),
        get_allowed_values(model="component-definition", target="defined-component", limit=100),
        get_constraints(model="component-definition", target="defined-component", limit=100),
        get_constraints(model="catalog", target="action", limit=100),
        get_definition(name="combine", model="profile", limit=100),
        get_definition(name="DateTimeWithTimezoneDatatype", kind="datatype", limit=100),
    ]
    for page in pages:
        assert len(json.dumps(page)) <= RESPONSE_BUDGET
        assert not any(item.get("truncated") for item in page["items"] if "nist-findings" in item)
    entries = [e for item in pages[-1]["items"] for e in item["nist-findings"]]
    expected = {
        f.key: f for f in nist_findings.get_findings_index().all_findings() if f.cls != "restriction"
    }
    for entry in entries:
        quoted = [s["quote"] for s in entry["sources"] if "pointers" in s]
        original = [s["quote"] for s in expected[entry["key"]].sources if "pointers" in s]
        assert quoted == original


COMBINE_KEY = "F1.member-missing-in-json:oscal-profile/assembly:merge/assembly:combine/method"


class TestLedgerIds:
    def test_the_loaded_combine_finding_has_its_ledger_ids(self) -> None:
        index = FindingsIndex.load(FINDINGS_DIR / FINDINGS_FILE)
        combine = next(f for f in index.all_findings() if f.key == COMBINE_KEY)
        assert combine.ledger == ("D-003", "D-009")

    def test_a_finding_without_ledger_ids_has_none(self) -> None:
        index = FindingsIndex.from_document(
            {
                "findings": [
                    {
                        "key": "F1.x",
                        "class": "defect",
                        "summary": "s",
                        "subjects": [],
                        "sources": [],
                    }
                ]
            }
        )
        assert index.all_findings()[0].ledger == ()


def _bundled_index() -> FindingsIndex:
    return FindingsIndex.load(FINDINGS_DIR / FINDINGS_FILE)


def _bundled_finding(index: FindingsIndex, key: str):
    return next(f for f in index.all_findings() if f.key == key)


class TestEntryDetail:
    def test_the_default_entry_has_no_line_quote_and_no_ledger(self) -> None:
        entry = _bundled_finding(_bundled_index(), COMBINE_KEY).entry()
        assert "ledger" not in entry
        line_sources = [s for s in entry["sources"] if "line" in s]
        assert line_sources
        assert all("quote" not in s for s in line_sources)

    def test_detail_adds_the_verbatim_line_quote_and_the_ledger_ids(self) -> None:
        finding = _bundled_finding(_bundled_index(), COMBINE_KEY)
        entry = finding.entry(detail=True)
        assert entry["ledger"] == ["D-003", "D-009"]
        flag = next(s for s in entry["sources"] if "line" in s)
        assert flag["quote"] == '<define-flag name="method" as-type="string">'

    def test_detail_leaves_the_other_keys_of_the_entry_as_they_are(self) -> None:
        finding = _bundled_finding(_bundled_index(), COMBINE_KEY)
        plain, detailed = finding.entry(), finding.entry(detail=True)
        for key in ("key", "class", "summary", "author"):
            assert plain[key] == detailed[key]
        json_plain = next(s for s in plain["sources"] if "pointers" in s)
        json_detailed = next(s for s in detailed["sources"] if "pointers" in s)
        assert json_plain == json_detailed

    def test_a_finding_without_ledger_ids_has_no_ledger_key_even_with_detail(self) -> None:
        finding = next(f for f in _bundled_index().all_findings() if not f.ledger)
        assert "ledger" not in finding.entry(detail=True)


class TestCovering:
    def test_the_default_lookup_is_unchanged(self) -> None:
        index = _bundled_index()
        subject = ("oscal_profile_metaschema.xml", 113)
        assert [f.key for f in index.for_subject(*subject)] == [COMBINE_KEY]
        assert index.entries_for(*subject) == [_bundled_finding(index, COMBINE_KEY).entry()]

    def test_the_line_of_the_method_flag_finds_the_combine_bundled_finding(self) -> None:
        index = _bundled_index()
        flag = ("oscal_profile_metaschema.xml", 116)
        assert index.for_subject(*flag) == ()
        assert [f.key for f in index.covering(*flag)] == [COMBINE_KEY]

    def test_the_assembly_line_still_finds_it_once(self) -> None:
        index = _bundled_index()
        assert [f.key for f in index.covering("oscal_profile_metaschema.xml", 113)] == [COMBINE_KEY]

    def test_every_class_is_returned_including_restriction(self) -> None:
        index = _bundled_index()
        restriction = next(f for f in index.all_findings() if f.cls == "restriction")
        subject = restriction.subjects[0]
        assert restriction not in index.for_subject(*subject)
        assert restriction in index.covering(*subject)

    def test_a_xsd_pattern_line_finds_the_finding_that_cites_it(self) -> None:
        index = _bundled_index()
        found = index.covering("metaschema-datatypes.xsd", 56)
        assert {f.key for f in found} >= {"F3.time-24-rejected:datatype:DateTimeWithTimezoneDatatype/xsd"}

    def test_a_place_without_a_finding_has_none(self) -> None:
        assert _bundled_index().covering("oscal_profile_metaschema.xml", 1) == ()
        assert _bundled_index().covering("nowhere.xml", 5) == ()

    def test_a_finding_that_is_both_subject_and_source_appears_once(self) -> None:
        document = {
            "findings": [
                {
                    "key": "F1.x",
                    "class": "defect",
                    "summary": "s",
                    "subjects": [{"source-file": "a.xml", "line": 3}],
                    "sources": [{"source-file": "a.xml", "role": "r", "line": 3, "quote": "q"}],
                }
            ]
        }
        index = FindingsIndex.from_document(document)
        assert [f.key for f in index.covering("a.xml", 3)] == ["F1.x"]
