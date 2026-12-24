"""The ``find_oscal_fact`` tool (#79): subjects, tiers A to D, the comparison and the pages."""

from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import patch

import pytest

from mcp_server_for_oscal.tools.datatype_index import DATATYPES_FILE
from mcp_server_for_oscal.tools.find_oscal_fact import (
    PROCESS_URL,
    QUOTE_CAPS,
    TIER_ORDER,
    FactSubject,
    SubjectData,
    find_oscal_fact,
)
from mcp_server_for_oscal.tools import find_oscal_fact as tool_module
from mcp_server_for_oscal.tools.datatype_index import get_datatype_index
from mcp_server_for_oscal.tools.metaschema_index import BUNDLE_DIR, get_index
from mcp_server_for_oscal.tools.nist_findings import Finding, FindingsIndex, get_findings_index
from mcp_server_for_oscal.tools.provenance import DATATYPES_DIR, SPECIFICATIONS_DIR
from mcp_server_for_oscal.tools.sources import DEPARTURES_LEDGER_NAME, DEPARTURES_LEDGER_URL
from mcp_server_for_oscal.tools.specification_index import get_specification_index
from mcp_server_for_oscal.tools.utils import RESPONSE_BUDGET, get_bundled_oscal_version

COMBINE_KEY = "F1.member-missing-in-json:oscal-profile/assembly:merge/assembly:combine/method"
SCHEMA_FILE = "oscal_complete_schema.json"


def call(subject: str, model: str | None = None, offset: int = 0, limit: int = 10) -> dict:
    return find_oscal_fact(subject=subject, model=model, offset=offset, limit=limit)


def every_page(subject: str, model: str | None = None, limit: int = 100) -> list[dict]:
    """Every page of a result, following ``hasMore``."""
    pages: list[dict] = []
    offset = 0
    while True:
        page = call(subject, model, offset, limit)
        pages.append(page)
        if not page["hasMore"]:
            return pages
        offset += len(page["items"])


def every_item(subject: str, model: str | None = None) -> list[dict]:
    return [item for page in every_page(subject, model) for item in page["items"]]


def tiers(items: list[dict]) -> list[str]:
    return [item["tier"] for item in items]


def source_line(source_file: str, line: int) -> str:
    """The line of a bundled NIST text file, read from the bundle, without its line end and
    surrounding white space."""
    if source_file == DATATYPES_FILE:
        path = DATATYPES_DIR / source_file
    elif source_file.startswith("profile-resolution/"):
        path = SPECIFICATIONS_DIR / source_file
    else:
        path = BUNDLE_DIR / source_file
    return path.read_text(encoding="utf-8").splitlines()[line - 1].strip()


def subject_of(page: dict, subject_id: int) -> dict:
    return next(s for s in page["subjects"] if s["id"] == subject_id)


def decision_of(subject: str, model: str | None = None, subject_id: int = 0) -> dict:
    return subject_of(call(subject, model, limit=100), subject_id)["decision"]


def case_names(decision: dict) -> list[str]:
    return [c["case"] for c in decision["cases"]]


def remaining_of(decision: dict, **match: object) -> list[dict]:
    """The ``remaining`` items whose keys equal ``match``."""
    return [i for i in decision["remaining"] if all(i.get(k) == v for k, v in match.items())]


# --------------------------------------------------------------------------------------
# 7.1 Subjects
# --------------------------------------------------------------------------------------


class TestSubjects:
    def test_definition_name_with_a_model_gives_one_subject(self) -> None:
        page = call("combine", "profile")
        assert [(s["kind"], s["name"], s["parent-definition"]) for s in page["subjects"]] == [
            ("assembly", "combine", "merge")
        ]

    def test_requirement_id_gives_that_requirement(self) -> None:
        page = call("req-merge-flat")
        assert [(s["kind"], s["name"]) for s in page["subjects"]] == [
            ("requirement", "req-merge-flat")
        ]

    def test_a_name_shared_by_definitions_gives_one_subject_each(self) -> None:
        page = call("start", limit=100)
        subjects = [s for p in every_page("start") for s in p["subjects"]]
        kinds = {s["id"]: s["kind"] for s in subjects}
        assert len(kinds) >= 2
        assert {"flag", "field"} <= set(kinds.values())
        # An entry names its subject, and ids are positions in the same list on every page.
        entry_ids = {i["subject"] for p in every_page("start") for i in p["items"]}
        assert entry_ids <= set(kinds)
        assert page["subjects"][0]["id"] == 0

    def test_a_constraint_id_on_two_definitions_gives_two_subjects(self) -> None:
        cid = "oscal-component-inherited-uuid-value-datatype"
        page = call(cid)
        assert [(s["kind"], s["name"]) for s in page["subjects"]] == [
            ("constraint", cid),
            ("constraint", cid),
        ]
        assert len({s["definition"] for s in page["subjects"]} | {s["line"] for s in page["subjects"]}) > 2

    def test_a_model_limits_the_metaschema_matches_but_not_datatypes_or_requirements(self) -> None:
        in_model = {s["kind"] for p in every_page("uuid", "catalog") for s in p["subjects"]}
        assert "datatype" in in_model
        everywhere = [s for p in every_page("uuid") for s in p["subjects"]]
        in_catalog = [s for p in every_page("uuid", "catalog") for s in p["subjects"]]
        assert len(in_catalog) < len(everywhere)
        assert call("req-merge-flat", "catalog")["subjects"][0]["kind"] == "requirement"

    def test_uri_and_uridatatype_match_the_same_datatype(self) -> None:
        by_xsd = call("URIDatatype")["subjects"]
        by_as_type = call("uri")["subjects"]
        assert [(s["kind"], s["name"], s["line"]) for s in by_xsd] == [
            (s["kind"], s["name"], s["line"]) for s in by_as_type if s["kind"] == "datatype"
        ]

    def test_uuid_matches_the_datatype_and_each_definition_named_uuid(self) -> None:
        # A page lists the subjects of its entries, so a subject can repeat across pages.
        by_id = {s["id"]: s for p in every_page("uuid") for s in p["subjects"]}
        subjects = list(by_id.values())
        kinds = [s["kind"] for s in subjects]
        assert kinds.count("datatype") == 1
        assert [s["name"] for s in subjects if s["kind"] == "datatype"] == ["UUIDDatatype"]
        assert sum(k in ("flag", "field", "assembly") for k in kinds) >= 10

    def test_definition_names_match_case_sensitively(self) -> None:
        with pytest.raises(ValueError, match="^Unknown subject"):
            call("Combine", "profile")

    def test_free_text_is_rejected_and_the_error_lists_the_nearest_subjects(self) -> None:
        text = "how does a profile merge controls"
        with pytest.raises(ValueError, match="^Unknown subject") as error:
            call(text)
        message = str(error.value)
        assert "Nearest subjects: " in message
        assert text not in message
        assert "oscal-profile-req-merge-combine" in message or "merge" in message

    @pytest.mark.parametrize("bad", ["/srv/secret/oscal.json", "C:\\Users\\x\\f.xml", "x" * 201, ""])
    def test_the_error_does_not_repeat_the_input_or_contain_a_path(self, bad: str) -> None:
        with pytest.raises(ValueError, match="Nearest subjects: ") as error:
            call(bad)
        message = str(error.value)
        if bad:
            assert bad not in message
        assert "/srv" not in message
        assert not re.search(r"[A-Za-z]:\\", message)

    def test_a_non_string_subject_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="expected a string"):
            find_oscal_fact(subject=3)  # type: ignore[arg-type]

    def test_a_bad_model_or_page_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="Invalid model"):
            call("combine", "no-such-model")
        with pytest.raises(ValueError, match="limit"):
            call("combine", limit=101)
        with pytest.raises(ValueError, match="offset"):
            call("combine", offset=-1)


# --------------------------------------------------------------------------------------
# 7.2 Tier A
# --------------------------------------------------------------------------------------


def entries(subject: str, tier: str, model: str | None = None) -> list[dict]:
    return [i for i in every_item(subject, model) if i["tier"] == tier]


class TestTierA:
    def test_combine_gives_the_method_flag_and_a_json_object_without_method(self) -> None:
        a1 = entries("combine", "A.1", "profile")
        assert any(e["role"] == "flag method description" for e in a1)
        (a2,) = entries("combine", "A.2", "profile")
        assert a2["source-file"] == SCHEMA_FILE
        assert a2["members"] == []
        assert "method" not in a2["members"]
        assert all(p.endswith("/properties/combine") for p in a2["pointers"])
        assert a2["quote"]["type"] == "object"

    def test_a_definition_with_a_uri_flag_gives_the_uri_datatype_at_its_lines(self) -> None:
        a3 = entries("document-id", "A.3")
        uri = [e for e in a3 if e["datatype"] == "URIDatatype"]
        assert [e["role"] for e in uri] == [
            "datatype description",
            "datatype base type",
            "datatype pattern",
        ]
        description, base, pattern = uri
        assert base["quote"] == '<xs:restriction base="xs:anyURI">'
        assert description["line"] < base["line"] < pattern["line"]
        assert "A universal resource identifier (URI)" in description["quote"]
        assert 'xs:pattern value="[a-zA-Z]' in pattern["quote"]
        assert description["source-file"] == pattern["source-file"] == DATATYPES_FILE
        assert description["line"] < pattern["line"]

    def test_a_datatype_quotes_the_xsd_base_type_between_description_and_pattern(self) -> None:
        # xs:base64Binary rejects "+1" although the pattern accepts it, so the base type is evidence.
        a3 = entries("Base64Datatype", "A.3")
        assert [e["role"] for e in a3] == [
            "datatype description",
            "datatype base type",
            "datatype pattern",
        ]
        base = a3[1]
        assert base["quote"] == '<xs:restriction base="xs:base64Binary">'
        assert base["quote"] == source_line(DATATYPES_FILE, base["line"])

    def test_a_constraint_id_gives_the_constraint_and_its_definition(self) -> None:
        cid = "oscal-component-inherited-uuid-value-datatype"
        page = call(cid)
        first = [e for e in page["items"] if e["subject"] == 0]
        assert [e["role"] for e in first][0].endswith(f"constraint {cid}")
        assert first[1]["role"] == "definition description"
        assert tiers(first) == ["A.1", "A.1"]

    def test_a_datatype_gives_its_json_schema_definition(self) -> None:
        (a2,) = entries("URIDatatype", "A.2")
        assert a2["pointers"] == ["#/definitions/URIDatatype"]
        assert a2["quote"]["format"] == "uri"

    def test_a_requirement_has_no_tier_a_evidence(self) -> None:
        page = call("req-merge-flat")
        assert {"A.1", "A.2", "A.3"} <= set(subject_of(page, 0)["no-evidence"])

    @pytest.mark.parametrize(
        "subject",
        ["combine", "document-id", "URIDatatype", "req-merge-flat", "req-uri-resolve", "action"],
    )
    def test_each_text_quote_equals_its_source_line(self, subject: str) -> None:
        checked = 0
        for item in every_item(subject):
            if "line" not in item or item.get("truncated"):
                continue
            assert item["quote"] == source_line(item["source-file"], item["line"]) or (
                # A description with a test text quotes the description of the test
                item["tier"] == "D2"
            ), item
            checked += 1
        assert checked

    def test_a_json_quote_keeps_scalars_and_elides_nested_values(self) -> None:
        (a2,) = entries("URIDatatype", "A.2")
        assert all(not isinstance(v, dict | list) for v in a2["quote"].values())
        party = [e for e in entries("party", "A.2", "catalog")]
        assert party
        assert any(v == "{...}" for e in party for v in e["quote"].values())

    def test_a_line_within_the_cap_is_quoted_whole(self) -> None:
        longest = max(
            (
                i
                for s in ("DateDatatype", "DateTimeWithTimezoneDatatype")
                for i in every_item(s)
                if i["tier"] == "A.3"
            ),
            key=lambda i: len(i["quote"]),
        )
        assert len(longest["quote"]) <= QUOTE_CAPS[0]
        assert not longest.get("truncated")
        assert longest["quote"] == source_line(longest["source-file"], longest["line"])

    def test_a_text_quote_longer_than_the_cap_is_shortened_and_marked_truncated(self) -> None:
        with patch.object(tool_module, "QUOTE_CAPS", (40,)):
            items = every_item("DateDatatype")
        a3 = [i for i in items if i["tier"] == "A.3"]
        long_lines = [
            i for i in a3 if len(source_line(i["source-file"], i["line"])) > 40
        ]
        assert long_lines
        for item in long_lines:
            assert item["truncated"] is True
            assert len(item["quote"]) == 40
            assert item["quote"].endswith("…")
            assert source_line(item["source-file"], item["line"]).startswith(item["quote"][:-1])
        for item in a3:
            if item not in long_lines:
            	assert "truncated" not in item


# --------------------------------------------------------------------------------------
# 7.3 Tier B
# --------------------------------------------------------------------------------------


class TestTierB:
    def test_uri_datatype_gives_rfc_3986_with_its_url_and_the_naming_quote(self) -> None:
        b = [e for e in entries("URIDatatype", "B") if e["standard"]["name"] == "RFC 3986"]
        assert b
        assert b[0]["standard"]["url"] == "https://www.rfc-editor.org/rfc/rfc3986.html"
        assert any("RFC3986" in str(e["quote"]) for e in b)
        assert {e["source-file"] for e in b} <= {DATATYPES_FILE, SCHEMA_FILE}

    def test_a_format_value_reaches_rfc_3339(self) -> None:
        b = [
            e
            for e in entries("DateTimeWithTimezoneDatatype", "B")
            if e.get("standard", {}).get("name") == "RFC 3339"
        ]
        assert len(b) == 1
        assert b[0]["role"] == "standard reached by the JSON Schema format date-time"
        assert b[0]["pointers"] == ["#/definitions/DateTimeWithTimezoneDatatype"]
        assert b[0]["quote"]["format"] == "date-time"

    def test_the_tool_never_quotes_a_standard(self) -> None:
        for e in entries("URIDatatype", "B"):
            assert set(e["standard"]) == {"name", "url"}

    def test_date_before_1900_is_a_tier_b_note(self) -> None:
        notes = [e for e in entries("DateDatatype", "B") if e["role"] == "restriction note"]
        assert notes
        assert all("1899-12-31" in n["note"] for n in notes)
        assert {n["finding"].split(":")[0] for n in notes} == {"F3.date-rejects-valid"}
        assert all(n["author"] == "mcp-server-for-oscal" for n in notes)
        assert all("quote" in s for n in notes for s in n["sources"])

    def test_time_24_is_a_tier_b_note(self) -> None:
        notes = [
            e for e in entries("DateTimeWithTimezoneDatatype", "B") if e["role"] == "restriction note"
        ]
        assert any("24:00:00" in n["note"] for n in notes)

    def test_the_offset_finding_is_listed_but_is_not_a_note(self) -> None:
        page = call("DateDatatype")
        offsets = [
            k for k in subject_of(page, 0)["finding-keys"] if k.startswith("F3.utc-offset-rejected")
        ]
        assert offsets
        assert page["findings"][offsets[0]]["class"] == "defect"
        notes = [e for e in entries("DateDatatype", "B") if e["role"] == "restriction note"]
        assert not [n for n in notes if n["finding"].startswith("F3.utc-offset-rejected")]

    def test_findings_of_other_classes_are_not_notes(self) -> None:
        for subject in ("DateDatatype", "combine"):
            for e in entries(subject, "B", "profile" if subject == "combine" else None):
                if e["role"] == "restriction note":
                    assert e["finding"].startswith("F3.")

    def test_restriction_findings_are_not_in_the_findings_of_a_subject(self) -> None:
        page = call("DateDatatype")
        assert all(f["class"] != "restriction" for f in page["findings"].values())


# --------------------------------------------------------------------------------------
# 7.4 Tiers C and D
# --------------------------------------------------------------------------------------


class TestTiersCAndD:
    def test_merge_flat_gives_d2_tests_and_lists_d1_without_evidence(self) -> None:
        page = call("req-merge-flat")
        items = page["items"]
        assert tiers(items) == ["C", "D2", "D2"]
        assert "D1" in subject_of(page, 0)["no-evidence"]
        assert [i["kind"] for i in items[1:]] == ["implementation-test", "expected-output"]
        assert all(i["requirement"] == "req-merge-flat" for i in items[1:])

    def test_the_requirement_entry_gives_id_level_statement_section_and_line(self) -> None:
        (c,) = entries("req-merge-flat", "C")
        assert c["id"] == "req-merge-flat"
        assert c["level"] == "must"
        assert c["statement"].startswith('Profiles with the "flat" merge directive MUST')
        assert c["section"].startswith("Merge Phase")
        assert c["source-file"] == "profile-resolution/profile-resolution-specml.xml"
        assert 'id="req-merge-flat"' in "".join(
            (SPECIFICATIONS_DIR / c["source-file"]).read_text(encoding="utf-8").splitlines()[
                c["line"] - 1 : c["line"] + 1
            ]
        )

    def test_uri_resolve_gives_its_d1_test_with_the_description_as_the_quote(self) -> None:
        d1 = entries("req-uri-resolve", "D1")
        assert len(d1) == 1
        assert d1[0]["kind"] == "spec-test"
        assert d1[0]["quote"]
        assert d1[0]["source-file"] == "profile-resolution/spec-tests.json"
        assert "line" not in d1[0]

    def test_a_test_without_a_description_quotes_its_binding_line(self) -> None:
        d2 = entries("req-merge-flat", "D2")
        binding = next(e for e in d2 if e["kind"] == "implementation-test")
        assert binding["quote"] == source_line(binding["source-file"], binding["line"])
        assert "<test" in binding["quote"]

    def test_an_expected_output_quotes_the_binding_line_of_the_test_that_names_it(self) -> None:
        d2 = entries("req-merge-flat", "D2")
        binding = next(e for e in d2 if e["kind"] == "implementation-test")
        expected = next(e for e in d2 if e["kind"] == "expected-output")
        assert expected["line"] == binding["line"]
        assert expected["quote"] == binding["quote"]
        assert expected["test-file"].endswith("_RESOLVED.xml")

    def test_a_test_with_a_description_quotes_it(self) -> None:
        described = [
            e
            for r in ("req-uri-resolve", "req-merge-combine", "req-merge-order")
            for e in entries(r, "D2")
            if e["kind"] == "implementation-test"
        ]
        assert described
        assert any(e["quote"] != source_line(e["source-file"], e["line"]) for e in described)

    def test_uri_gives_no_requirement_that_has_uri_only_inside_another_word(self) -> None:
        ids = {c["id"] for c in entries("uri", "C")}
        assert ids
        for c in entries("uri", "C"):
            assert re.search(r"(?<![A-Za-z0-9-])uri(?![A-Za-z0-9-])", c["statement"], re.I), c["id"]
        assert "req-meta-source-profile-privacy" not in ids

    def test_tier_d_follows_the_requirements_of_tier_c(self) -> None:
        c_ids = {c["id"] for c in entries("combine", "C", "profile")}
        d_ids = {d["requirement"] for t in ("D1", "D2") for d in entries("combine", t, "profile")}
        assert d_ids <= c_ids

    def test_a_subject_with_no_requirement_lists_c_d1_and_d2_without_evidence(self) -> None:
        page = call("URIDatatype")
        assert {"A.1", "C", "D1", "D2"} <= set(subject_of(page, 0)["no-evidence"])


# --------------------------------------------------------------------------------------
# 7.5 Verdict, findings and unread sources
# --------------------------------------------------------------------------------------


class TestComparison:
    def test_combine_disagrees_and_lists_the_finding_with_its_ledger_ids(self) -> None:
        page = call("combine", "profile")
        subject = subject_of(page, 0)
        assert case_names(subject["decision"]) == ["sources-disagree"]
        assert subject["finding-keys"] == [COMBINE_KEY]
        finding = page["findings"][COMBINE_KEY]
        assert finding["class"] == "disagreement"
        assert finding["ledger"] == ["D-003", "D-009"]
        assert finding["author"] == "mcp-server-for-oscal"
        flag, json_object = finding["sources"]
        assert flag["quote"] == '<define-flag name="method" as-type="string">'
        assert json_object["quote"]["type"] == "object"

    def test_the_method_flag_covers_the_same_finding(self) -> None:
        page = call("method", "profile")
        assert [s["kind"] for s in page["subjects"]] == ["flag"]
        assert case_names(page["subjects"][0]["decision"]) == ["sources-disagree"]
        assert page["findings"][COMBINE_KEY]["ledger"] == ["D-003", "D-009"]

    def test_a_requirement_with_no_finding_has_no_listed_finding(self) -> None:
        page = call("req-merge-flat")
        subject = subject_of(page, 0)
        assert case_names(subject["decision"]) == ["no-listed-finding"]
        assert subject["finding-keys"] == []
        assert page["findings"] == {}

    def test_a_defect_only_subject_is_not_a_disagreement_and_lists_the_finding(self) -> None:
        page = call("oscal-component-inherited-uuid-value-datatype")
        first = subject_of(page, 0)
        assert case_names(first["decision"]) == ["source-defect"]
        (key,) = first["finding-keys"]
        assert page["findings"][key]["class"] == "defect"
        assert subject_of(page, 1)["finding-keys"] == []

    def test_the_cases_do_not_depend_on_how_many_tiers_have_evidence(self) -> None:
        sparse = call("combine", "profile")
        dense = call("req-merge-flat")
        assert len(subject_of(sparse, 0)["no-evidence"]) >= 1
        assert case_names(subject_of(sparse, 0)["decision"]) == ["sources-disagree"]
        assert case_names(subject_of(dense, 0)["decision"]) == ["no-listed-finding"]

    def test_a_flag_of_a_datatype_with_a_finding_is_not_covered_by_it(self) -> None:
        datatype = call("DateTimeWithTimezoneDatatype")
        assert subject_of(datatype, 0)["finding-keys"]
        page = call("on-date")
        subject = subject_of(page, 0)
        assert subject["finding-keys"] == []
        assert case_names(subject["decision"]) == ["no-listed-finding"]
        a3 = [e for e in every_item("on-date") if e["tier"] == "A.3"]
        assert any(e["datatype"] == "DateTimeWithTimezoneDatatype" for e in a3)

    def test_a_regex_anchoring_finding_lists_the_metaschema_specification(self) -> None:
        finding = next(
            f for f in get_findings_index().all_findings() if f.key.startswith("F2.regex-anchoring")
        )
        place = finding.subjects[0]
        scope = get_index().all_modules()
        owner = next(
            d.key.name
            for name in scope.definition_names()
            for d in scope.definitions(name)
            for c in d.constraints
            if (c.location.source_file, c.location.line) == place
        )
        page = call(owner)
        flagged = [s for s in page["subjects"] if finding.key in s["finding-keys"]]
        assert flagged
        decision = flagged[0]["decision"]
        assert case_names(decision) == ["needs-unbundled-source"]
        (item,) = remaining_of(decision, step="3.1", source="Metaschema specification")
        assert item["urls"] == ["https://framework.metaschema.dev/specification/"]
        assert item["finding"] == finding.key
        assert remaining_of(decision, step="4", finding=finding.key)

    def test_a_subject_without_such_a_finding_lists_no_unbundled_source(self) -> None:
        for subject in call("combine", "profile")["subjects"]:
            assert not [i for i in subject["decision"]["remaining"] if "source" in i]

    def test_every_finding_and_note_names_the_server_analysis_as_its_author(self) -> None:
        for subject, model in (("combine", "profile"), ("DateDatatype", None)):
            for page in every_page(subject, model):
                assert all(f["author"] == "mcp-server-for-oscal" for f in page["findings"].values())
                for item in page["items"]:
                    if item["role"] == "restriction note":
                        assert item["author"] == "mcp-server-for-oscal"
                    else:
                        assert item["author"] == "nist"

    def test_a_finding_lists_its_upstream_url_when_it_has_one(self) -> None:
        page = call("combine", "profile")
        finding = page["findings"][COMBINE_KEY]
        assert "upstream" not in finding or finding["upstream"].startswith("https://")


# --------------------------------------------------------------------------------------
# The decision block (#87)
# --------------------------------------------------------------------------------------


def a_restriction_finding() -> Finding:
    return Finding(
        key="F3.restriction:constructed",
        cls="restriction",
        summary="a note",
        subjects=(("a.xsd", 1),),
        sources=({"source-file": "a.xsd", "role": "r", "line": 1, "quote": "q"},),
    )


def a_finding(key: str, cls: str, sources: int = 1, ledger: tuple[str, ...] = ()) -> Finding:
    source = {"source-file": "a.xsd", "role": "r", "line": 1, "quote": "q"}
    return Finding(key, cls, "s", (("a.xsd", 1),), (source,) * sources, ledger=ledger)


def a_subject_data(*findings: Finding, tiers: tuple[str, ...] = ()) -> SubjectData:
    entries = [{"tier": t} for t in tiers]
    return SubjectData(FactSubject(0, "datatype", "x"), entries=entries, covering=list(findings))


class TestDecisionCases:
    def test_combine_has_one_case_of_step_4_3_with_the_finding_key(self) -> None:
        (case,) = decision_of("combine", "profile")["cases"]
        assert (case["case"], case["step"], case["finding"]) == (
            "sources-disagree",
            "4.3",
            COMBINE_KEY,
        )
        assert case["text"]

    def test_a_requirement_with_no_finding_has_the_case_no_listed_finding_of_step_4_1(self) -> None:
        (case,) = decision_of("req-merge-flat")["cases"]
        assert (case["case"], case["step"]) == ("no-listed-finding", "4.1")
        assert "finding" not in case

    def test_a_subject_that_a_defect_and_an_ambiguity_cover_has_a_case_for_each(self) -> None:
        decision = decision_of("action")
        by_case: dict[str, list[dict]] = {}
        for case in decision["cases"]:
            by_case.setdefault(case["case"], []).append(case)
        assert set(by_case) == {"source-defect", "source-ambiguity"}
        assert {c["step"] for c in by_case["source-defect"]} == {"4.3"}
        assert {c["step"] for c in by_case["source-ambiguity"]} == {"4.2"}
        page = call("action", limit=100)
        assert [c["finding"] for c in decision["cases"]] == page["subjects"][0]["finding-keys"]

    def test_a_finding_that_needs_an_unbundled_source_has_the_case_of_step_3_1(self) -> None:
        (case,) = decision_of("country")["cases"]
        assert (case["case"], case["step"]) == ("needs-unbundled-source", "3.1")
        assert case["finding"].startswith("F2.regex-anchoring-differs")

    def test_an_ambiguity_with_no_unbundled_source_is_a_source_ambiguity(self) -> None:
        (case,) = decision_of("StringDatatype")["cases"]
        assert (case["case"], case["step"]) == ("source-ambiguity", "4.2")

    def test_a_subject_with_only_a_restriction_finding_has_the_case_no_listed_finding(self) -> None:
        data = a_subject_data(a_restriction_finding())
        (case,) = data.cases()
        assert (case["case"], case["step"]) == ("no-listed-finding", "4.1")

    def test_each_listed_class_gives_its_case(self) -> None:
        data = a_subject_data(
            a_finding("F1.a", "disagreement", 2),
            a_finding("F3.b", "defect"),
            a_finding("F4.c", "ambiguity"),
            a_restriction_finding(),
        )
        assert [(c["case"], c["step"]) for c in data.cases()] == [
            ("sources-disagree", "4.3"),
            ("source-defect", "4.3"),
            ("source-ambiguity", "4.2"),
        ]

    def test_the_cases_do_not_hold_the_verdict_keys(self) -> None:
        for subject in call("combine", "profile")["subjects"]:
            assert "verdict" not in subject
            assert "also-not-read" not in subject


class TestDecisionTexts:
    def test_the_case_no_listed_finding_cites_the_specification_for_a_requirement(self) -> None:
        (case,) = decision_of("req-merge-flat")["cases"]
        assert case["cite"] == "C"

    def test_the_case_no_listed_finding_cites_the_metaschema_for_a_field(self) -> None:
        (case,) = decision_of("collected")["cases"]
        assert (case["case"], case["cite"]) == ("no-listed-finding", "A.1")

    def test_the_cite_is_the_first_of_a1_a2_a3_and_c_with_an_entry(self) -> None:
        assert a_subject_data(tiers=("A.3", "B", "C")).cases()[0]["cite"] == "A.3"
        assert a_subject_data(tiers=("B", "D2")).cases()[0].get("cite") is None

    def test_the_text_of_a_case_is_fixed_for_its_kind(self) -> None:
        texts: dict[str, set[str]] = {}
        for subject, model in (("combine", "profile"), ("action", None), ("req-merge-flat", None)):
            for case in decision_of(subject, model)["cases"]:
                texts.setdefault(case["case"], set()).add(case["text"])
        assert all(len(t) == 1 for t in texts.values())

    def test_every_decision_block_names_the_server_analysis_as_its_author(self) -> None:
        for subject, model in (("combine", "profile"), ("req-merge-flat", None)):
            for page in every_page(subject, model):
                assert page["subjects"]
                assert all(
                    s["decision"]["author"] == "mcp-server-for-oscal" for s in page["subjects"]
                )


class TestDecisionSupplied:
    def test_combine_supplies_the_rule_sources_and_the_two_sources_of_its_finding(self) -> None:
        supplied = decision_of("combine", "profile")["supplied"]
        (rule,) = [i for i in supplied if i["step"] == "3.1"]
        assert rule["tiers"] == ["A.1", "A.2", "A.3", "C"]
        (both,) = [i for i in supplied if i["step"] == "4.3.1"]
        assert both["finding"] == COMBINE_KEY

    def test_a_requirement_supplies_tier_c_and_the_nist_tests_of_tier_d2(self) -> None:
        supplied = decision_of("req-merge-flat")["supplied"]
        assert [(i["step"], i["tiers"]) for i in supplied] == [("3.1", ["C"]), ("3.2", ["D2"])]

    def test_a_standard_that_is_only_named_is_not_a_supplied_tier(self) -> None:
        supplied = decision_of("DateTimeWithTimezoneDatatype")["supplied"]
        (rule,) = [i for i in supplied if i["step"] == "3.1"]
        assert "B" not in rule["tiers"]
        assert rule["tiers"] == ["A.2", "A.3"]

    def test_a_one_source_defect_is_supplied_at_step_3_4_and_not_at_step_4_3_1(self) -> None:
        decision = decision_of("DateDatatype")
        keys = [c["finding"] for c in decision["cases"]]
        assert keys
        assert [i["finding"] for i in decision["supplied"] if i["step"] == "3.4"] == keys
        assert not [i for i in decision["supplied"] if i["step"] == "4.3.1"]

    def test_an_item_with_no_tier_is_left_out(self) -> None:
        assert tool_module.Evidence.supplied(a_subject_data(), a_subject_data().classified()) == []


class TestDecisionRemaining:
    def test_a_named_standard_is_read_if_the_rule_depends_on_it(self) -> None:
        decision = decision_of("DateTimeWithTimezoneDatatype")
        (item,) = remaining_of(decision, step="3.1", standard="RFC 3339")
        assert item["urls"] == ["https://www.rfc-editor.org/rfc/rfc3339.html"]
        assert "if the rule depends on it" in item["text"]
        assert not [i for i in decision["remaining"] if "restriction" in i["text"].lower()]
        assert not [i for i in decision["remaining"] if i.get("standard") not in (None, "RFC 3339")]

    def test_combine_lists_d3_e_and_f_once_each_and_ends_with_the_ledger_decision(self) -> None:
        decision = decision_of("combine", "profile")
        intent = [i for i in decision["remaining"] if "tier" in i]
        assert [(i["tier"], i["step"]) for i in intent] == [
            ("D3", "3.2"),
            ("E", "3.2"),
            ("F", "3.3"),
        ]
        assert intent[2]["urls"] == [
            "https://github.com/usnistgov/OSCAL/issues?q=combine",
            "https://github.com/usnistgov/OSCAL/discussions?discussions_q=combine",
            "https://github.com/usnistgov/metaschema/issues?q=combine",
        ]
        last = decision["remaining"][-1]
        assert last["step"] == "4.3.2"
        assert last["finding"] == COMBINE_KEY
        assert last["ledger"] == ["D-003", "D-009"]
        assert last["urls"] == [DEPARTURES_LEDGER_URL]
        assert "D-003, D-009" in last["text"]
        assert DEPARTURES_LEDGER_NAME in last["text"]
        assert decision["remaining"].index(last) > max(
            decision["remaining"].index(i) for i in intent
        )

    def test_a_requirement_with_no_finding_has_no_item_for_d3_e_or_f(self) -> None:
        assert decision_of("req-merge-flat")["remaining"] == []

    def test_a_datatype_with_defects_has_a_4_3_1_item_for_each_and_no_d3_item(self) -> None:
        decision = decision_of("DateDatatype")
        keys = [c["finding"] for c in decision["cases"]]
        assert [i["finding"] for i in remaining_of(decision, step="4.3.1")] == keys
        assert [i["tier"] for i in decision["remaining"] if "tier" in i] == ["E", "F"]
        assert [i["finding"] for i in remaining_of(decision, step="4.3.2")] == keys

    def test_an_ambiguity_has_a_step_4_2_item_that_names_steps_4_3_and_4_2(self) -> None:
        decision = decision_of("StringDatatype")
        (item,) = remaining_of(decision, step="4.2")
        assert "step 4.3" in item["text"]
        assert "step 4.2" in item["text"]
        assert [i["tier"] for i in decision["remaining"] if "tier" in i] == ["E", "F"]

    def test_an_unbundled_source_finding_gives_the_source_and_a_step_4_item(self) -> None:
        decision = decision_of("country")
        (item,) = remaining_of(decision, step="3.1", source="Metaschema specification")
        assert item["urls"] == ["https://framework.metaschema.dev/specification/"]
        (compare,) = remaining_of(decision, step="4")
        assert compare["finding"] == decision["cases"][0]["finding"]

    def test_a_field_without_a_finding_points_to_the_datatype_that_has_findings(self) -> None:
        decision = decision_of("collected")
        assert case_names(decision) == ["no-listed-finding"]
        (item,) = remaining_of(decision, step="3.1", datatype="DateTimeWithTimezoneDatatype")
        assert "find_oscal_fact" in item["text"]
        assert not [i for i in decision["remaining"] if "tier" in i]

    def test_a_datatype_whose_findings_cover_the_subject_gets_no_datatype_item(self) -> None:
        decision = decision_of("DateDatatype")
        assert not [i for i in decision["remaining"] if "datatype" in i]

    def test_the_remaining_items_follow_the_process_order(self) -> None:
        def rank(item: dict) -> int:
            if item["step"] in ("3.1", "4.3.1") and "tier" not in item:
                return 0
            return 1 if "tier" in item else 2

        for subject, model in (
            ("action", None),
            ("DateTimeWithTimezoneDatatype", None),
            ("combine", "profile"),
        ):
            ranks = [rank(i) for i in decision_of(subject, model)["remaining"]]
            assert ranks == sorted(ranks), subject

    def test_a_ledger_text_is_added_only_where_the_finding_has_ledger_ids(self) -> None:
        decision = decision_of("DateTimeWithTimezoneDatatype")
        for item in remaining_of(decision, step="4.3.2"):
            has_ledger_text = DEPARTURES_LEDGER_NAME in item["text"]
            assert ("ledger" in item) == ("urls" in item) == has_ledger_text

    def test_a_text_that_names_a_step_also_says_what_the_step_decides(self) -> None:
        by_case: dict[str, str] = {}
        for subject, model in (("combine", "profile"), ("action", None), ("StringDatatype", None)):
            for case in decision_of(subject, model)["cases"]:
                by_case[case["case"]] = case["text"]
        assert "intent of the standard" in by_case["sources-disagree"]
        assert "intent of the standard" in by_case["source-defect"]
        assert "sources disagree (step 4.3)" in by_case["source-ambiguity"]
        assert "NIST is silent (step 4.2)" in by_case["source-ambiguity"]
        (item,) = remaining_of(decision_of("StringDatatype"), step="4.2")
        assert "the sources disagree: follow step 4.3" in item["text"]
        assert "NIST is silent: follow step 4.2" in item["text"]

    def test_the_server_does_not_rule_on_a_case(self) -> None:
        for subject, model in (("combine", "profile"), ("req-merge-flat", None), ("country", None)):
            text = json.dumps(decision_of(subject, model)).lower()
            assert "no-known-disagreement" not in text
            assert "inconclusive" not in text


# --------------------------------------------------------------------------------------
# 7.6 Pages
# --------------------------------------------------------------------------------------


def cited(page: dict) -> set[str]:
    files: set[str] = set()
    for item in page["items"]:
        for key in ("source-file", "test-file"):
            if isinstance(item.get(key), str):
                files.add(item[key])
        files.update(s["source-file"] for s in item.get("sources", ()))
    for finding in page["findings"].values():
        files.update(s["source-file"] for s in finding["sources"])
    return files


class TestPages:
    @pytest.mark.parametrize("subject", ["start", "uuid"])
    @pytest.mark.parametrize("limit", [1, 10, 100])
    def test_every_page_stays_within_the_response_budget(self, subject: str, limit: int) -> None:
        offset, seen = 0, 0
        while True:
            page = call(subject, offset=offset, limit=limit)
            assert len(json.dumps(page)) <= RESPONSE_BUDGET
            assert 1 <= len(page["items"]) <= limit
            seen += len(page["items"])
            if not page["hasMore"]:
                break
            offset += len(page["items"])
            if limit == 1 and offset > 40:
                return  # a sample of the pages is enough for the smallest page size
        assert seen == page["total"]

    def test_every_subject_the_bundles_hold_fits_one_page(self) -> None:
        names = list(get_index().all_modules().definition_names())
        names += get_datatype_index().names()
        names += get_specification_index().requirement_ids()
        for name in names:
            page = call(name, limit=100)
            assert len(json.dumps(page)) <= RESPONSE_BUDGET, name

    def test_a_finding_appears_once_on_a_page(self) -> None:
        for page in every_page("DateDatatype", limit=100):
            keys = [k for s in page["subjects"] for k in s["finding-keys"]]
            assert set(page["findings"]) == set(keys)
            assert len(page["findings"]) == len(set(keys))

    def test_a_finding_shared_by_two_subjects_is_listed_once_and_referred_to_by_key(self) -> None:
        cid = "oscal-component-inherited-uuid-value-datatype"
        subjects = call(cid)["subjects"]
        assert len(subjects) == 2
        places = [{"source-file": x["source-file"], "line": x["line"]} for x in subjects]
        shared = FindingsIndex.from_document(
            {
                "findings": [
                    {
                        "key": "F2.shared:both",
                        "class": "defect",
                        "summary": "one finding about two constraints",
                        "subjects": places,
                        "sources": [
                            {"source-file": places[0]["source-file"], "role": "r", "line": places[0]["line"], "quote": "q"}
                        ],
                        "ledger": [],
                    }
                ]
            }
        )
        with patch.object(tool_module, "get_findings_index", return_value=shared):
            page = call(cid)
        assert list(page["findings"]) == ["F2.shared:both"]
        assert [s["finding-keys"] for s in page["subjects"]] == [["F2.shared:both"]] * 2
        assert all(case_names(s["decision"]) == ["source-defect"] for s in page["subjects"])

    def test_a_later_page_carries_the_data_of_its_subjects(self) -> None:
        pages = every_page("uuid", limit=5)
        assert len(pages) > 2
        for page in pages:
            on_page = {i["subject"] for i in page["items"]}
            ids = {s["id"] for s in page["subjects"]}
            assert on_page <= ids
            for s in page["subjects"]:
                assert {"decision", "finding-keys", "no-evidence"} <= set(s)

    def test_a_subject_with_no_entry_is_on_the_first_page_only(self) -> None:
        # Every bundled subject has an entry, so empty one subject of a shared name.
        real = tool_module.Evidence.build

        def build(self, matched):  # type: ignore[no-untyped-def]
            built = real(self, matched)
            built[1].entries = []
            return built

        with patch.object(tool_module.Evidence, "build", build):
            pages = every_page("start", limit=4)
        assert len(pages) > 2
        holders = [i for i, p in enumerate(pages) if 1 in {s["id"] for s in p["subjects"]}]
        assert holders == [0]
        first = subject_of(pages[0], 1)
        assert first["no-evidence"] == list(TIER_ORDER)
        assert case_names(first["decision"]) == ["no-listed-finding"]
        assert "cite" not in first["decision"]["cases"][0]
        assert all(1 not in {i["subject"] for i in p["items"]} for p in pages)

    def test_a_single_entry_that_overflows_is_built_again_with_shorter_quotes(self) -> None:
        # The restriction notes quote long pattern lines, so shorter quotes make a smaller page.
        subject = "DateTimeWithTimezoneDatatype"
        position = next(
            n
            for n, i in enumerate(every_item(subject))
            if i["role"] == "restriction note"
            and any(isinstance(q["quote"], str) for q in i["sources"])
        )
        sizes = {}
        for cap in QUOTE_CAPS:
            with patch.object(tool_module, "QUOTE_CAPS", (cap,)):
                sizes[cap] = len(json.dumps(call(subject, offset=position, limit=1)))
        assert sizes[QUOTE_CAPS[1]] < sizes[QUOTE_CAPS[0]]
        budget = sizes[QUOTE_CAPS[0]] - 1
        assert sizes[QUOTE_CAPS[1]] <= budget
        with patch.object(tool_module, "RESPONSE_BUDGET", budget):
            page = call(subject, offset=position, limit=1)
        assert len(json.dumps(page)) <= budget
        assert len(page["items"]) == 1
        quotes = [q for q in page["items"][0]["sources"] if q.get("truncated")]
        assert quotes
        assert all(len(q["quote"]) <= QUOTE_CAPS[1] for q in quotes)

    def test_a_page_that_cannot_fit_with_every_quote_shortened_is_an_error(self) -> None:
        with patch.object(tool_module, "RESPONSE_BUDGET", 500), pytest.raises(RuntimeError):
            call("combine", "profile")

    def test_every_page_names_the_release_the_process_and_the_evidence_of_intent(self) -> None:
        for page in every_page("req-merge-flat") + every_page("combine", "profile"):
            assert page["release"] == get_bundled_oscal_version()
            assert page["process"] == {"name": "Find OSCAL facts", "url": PROCESS_URL}
            not_read = page["evidence-of-intent-not-read"]
            assert [n["tier"] for n in not_read] == ["D3", "E", "F"]
            for n in not_read:
                assert n["urls"]
                assert all(u.startswith("https://github.com/usnistgov/") for u in n["urls"])
            assert "not-read" not in page
        tag = f"v{get_bundled_oscal_version()}"
        d3 = call("req-merge-flat")["evidence-of-intent-not-read"][0]
        assert tag in d3["urls"][0]

    def test_the_process_url_pins_a_commit(self) -> None:
        assert re.fullmatch(
            r"https://github\.com/cairn-proofs/oscal-bindings-specs/blob/[0-9a-f]{40}/"
            r"CONTRIBUTING\.md#find-oscal-facts",
            PROCESS_URL,
        )

    def test_tier_f_searches_the_issues_the_discussions_and_the_metaschema_issues(self) -> None:
        f = call("combine", "profile")["evidence-of-intent-not-read"][2]
        assert f["tier"] == "F"
        assert f["urls"] == [
            "https://github.com/usnistgov/OSCAL/issues?q=combine",
            "https://github.com/usnistgov/OSCAL/discussions?discussions_q=combine",
            "https://github.com/usnistgov/metaschema/issues?q=combine",
        ]

    def test_the_search_urls_encode_the_subject(self) -> None:
        f = call("req-merge-flat")["evidence-of-intent-not-read"][2]
        assert [u.rsplit("=", 1)[1] for u in f["urls"]] == ["req-merge-flat"] * 3
        with patch.object(tool_module, "quote", return_value="ENCODED") as encode:
            f = call("req-merge-flat")["evidence-of-intent-not-read"][2]
        encode.assert_called_with("req-merge-flat", safe="")
        assert all(u.endswith("=ENCODED") for u in f["urls"])

    def test_the_pages_of_the_subjects_with_the_most_findings_fit_the_budget(self) -> None:
        for subject in ("DateTimeWithTimezoneDatatype", "DateDatatype"):
            for limit in (1, 10):
                offset = 0
                while True:
                    page = call(subject, offset=offset, limit=limit)
                    assert len(json.dumps(page)) <= RESPONSE_BUDGET, (subject, limit, offset)
                    assert page["items"]
                    offset += len(page["items"])
                    if not page["hasMore"]:
                        break

    def test_the_origin_lists_each_cited_file_with_its_sha256(self) -> None:
        page = call("combine", "profile")
        files = page["origin"]["files"]
        assert set(files) == cited(page)
        assert SCHEMA_FILE in files
        assert "oscal_profile_metaschema.xml" in files
        assert all(re.fullmatch(r"[0-9a-f]{64}", f["sha256"]) for f in files.values())
        assert page["origin"]["author"] == "nist"

    def test_the_origin_of_every_page_lists_what_the_page_cites(self) -> None:
        for subject in ("uuid", "DateDatatype", "req-uri-resolve"):
            for page in every_page(subject, limit=7):
                assert cited(page) <= set(page["origin"]["files"])

    def test_the_page_envelope_matches_the_other_paged_tools(self) -> None:
        page = call("uuid", offset=2, limit=3)
        assert page["offset"] == 2
        assert page["limit"] == len(page["items"]) <= 3
        assert page["hasMore"] is True
        assert page["total"] > 5

    def test_an_offset_past_the_end_gives_no_items(self) -> None:
        page = call("req-merge-flat", offset=50)
        assert page["items"] == []
        assert page["hasMore"] is False

    def test_the_tier_order_inside_a_subject_is_the_tier_list(self) -> None:
        for subject, model in (("combine", "profile"), ("req-uri-resolve", None), ("uri", None)):
            for sid in {i["subject"] for i in every_item(subject, model)}:
                order = [TIER_ORDER.index(i["tier"]) for i in every_item(subject, model) if i["subject"] == sid]
                assert order == sorted(order)

    def test_entries_follow_the_order_of_the_subjects(self) -> None:
        items = every_item("uuid")
        ids = [i["subject"] for i in items]
        assert ids == sorted(ids)


# --------------------------------------------------------------------------------------
# No paths
# --------------------------------------------------------------------------------------


class TestNoPaths:
    @pytest.mark.parametrize(
        ("subject", "model"),
        [
            ("combine", "profile"),
            ("URIDatatype", None),
            ("oscal-component-inherited-uuid-value-datatype", None),
            ("req-uri-resolve", None),
        ],
    )
    def test_no_result_contains_a_filesystem_path(self, subject: str, model: str | None) -> None:
        text = json.dumps(every_page(subject, model))
        assert str(Path(BUNDLE_DIR).parent) not in text
        assert not re.search(r"(?:/home/|/Users/|/tmp/|[A-Za-z]:\\\\)", text)

