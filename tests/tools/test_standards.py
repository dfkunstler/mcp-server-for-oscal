"""The table of standards that the bundled NIST sources name or declare (#79, tier B)."""

from __future__ import annotations

import re
from collections.abc import Iterable

import pytest

from mcp_server_for_oscal.tools.json_schema_index import SCHEMA_PATH, get_json_schema_index
from mcp_server_for_oscal.tools.metaschema_index import BUNDLE_DIR
from mcp_server_for_oscal.tools.standards import (
    FORMAT_STANDARDS,
    STANDARDS,
    UNBUNDLED_SOURCES,
    Standard,
    standard_for_format,
    standard_named,
    standards_in,
    unbundled_source_for,
)

XSD_PATH = BUNDLE_DIR.parent / "oscal_datatypes" / "metaschema-datatypes.xsd"
RFC_NAME = re.compile(r"(?<![A-Za-z0-9])rfc[ ]?(\d{3,4})(?![0-9])", re.IGNORECASE)


def source_texts() -> dict[str, str]:
    """The text of every bundled Metaschema module, the datatypes XSD and the JSON Schema."""
    paths = [*sorted(BUNDLE_DIR.glob("*.xml")), XSD_PATH, SCHEMA_PATH]
    return {path.name: path.read_text(encoding="utf-8") for path in paths}


def rfc_ids_without_entry(texts: Iterable[str], table: Iterable[Standard]) -> set[str]:
    known = {s.id for s in table}
    found = {f"rfc{m.group(1)}" for text in texts for m in RFC_NAME.finditer(text)}
    return found - known


def formats_without_entry(formats: Iterable[str], mapping: dict[str, str]) -> set[str]:
    return {value for value in formats if value not in mapping}


class TestTable:
    def test_every_url_is_https(self) -> None:
        assert all(s.url.startswith("https://") for s in STANDARDS)
        assert all(u.url.startswith("https://") for u in UNBUNDLED_SOURCES.values())

    def test_ids_and_names_are_unique(self) -> None:
        assert len({s.id for s in STANDARDS}) == len(STANDARDS)
        assert len({s.name for s in STANDARDS}) == len(STANDARDS)
        assert len({s.url for s in STANDARDS}) == len(STANDARDS)

    def test_every_format_maps_to_an_entry(self) -> None:
        assert all(standard_named(sid) is not None for sid in FORMAT_STANDARDS.values())

    def test_an_unknown_id_or_format_gives_none(self) -> None:
        assert standard_named("rfc0") is None
        assert standard_for_format("no-such-format") is None


class TestNamesInText:
    def test_rfc3986_from_the_uri_datatype_of_the_xsd(self) -> None:
        text = "A universal resource identifier (URI) formatted according to RFC3986."
        assert [s.name for s in standards_in(text)] == ["RFC 3986"]

    def test_a_space_and_a_url_spelling_are_the_same_standard(self) -> None:
        assert standards_in("see RFC 5829")[0].id == "rfc5829"
        assert standards_in("https://tools.ietf.org/html/rfc5829")[0].id == "rfc5829"

    def test_a_longer_number_is_not_a_match(self) -> None:
        assert standards_in("RFC39861 and RFC 30000") == []

    def test_the_names_of_the_other_standards(self) -> None:
        text = "ISO 3166-1 alpha-2 and XML Schema Part 2: Datatypes"
        assert [s.id for s in standards_in(text)] == ["iso3166", "xml-schema-2"]

    def test_the_uri_datatype_of_the_bundled_json_schema_names_rfc3986(self) -> None:
        datatype = get_json_schema_index().datatype("URIDatatype")
        assert datatype is not None
        assert [s.name for s in standards_in(str(datatype.quote["description"]))] == ["RFC 3986"]


class TestFormats:
    def test_date_time_reaches_rfc3339(self) -> None:
        datatype = get_json_schema_index().datatype("DateTimeWithTimezoneDatatype")
        assert datatype is not None
        ((_, value),) = datatype.formats
        standard = standard_for_format(value)
        assert standard is not None
        assert (standard.name, standard.url) == (
            "RFC 3339",
            "https://www.rfc-editor.org/rfc/rfc3339.html",
        )

    def test_uri_and_uri_reference_reach_rfc3986(self) -> None:
        assert standard_for_format("uri") == standard_for_format("uri-reference")


class TestUnbundledSources:
    def test_the_regex_anchoring_finding_needs_the_metaschema_specification(self) -> None:
        key = "F2.regex-anchoring-differs:model:complete"
        source = unbundled_source_for(key)
        assert source is not None
        assert source.name == "Metaschema specification"

    def test_a_family_without_an_entry_has_none(self) -> None:
        assert unbundled_source_for("F1.member-missing-in-json:x/y") is None


class TestBundledSourcesAreCovered:
    def test_every_rfc_the_sources_name_has_an_entry(self) -> None:
        assert rfc_ids_without_entry(source_texts().values(), STANDARDS) == set()

    def test_every_format_value_of_the_json_schema_has_an_entry(self) -> None:
        formats = get_json_schema_index().formats()
        assert formats
        assert formats_without_entry(formats, FORMAT_STANDARDS) == set()

    def test_every_table_entry_is_named_by_a_source_or_a_format(self) -> None:
        texts = list(source_texts().values())
        by_format = set(FORMAT_STANDARDS.values())
        unused = {
            s.id
            for s in STANDARDS
            if s.id not in by_format and not any(s.written.search(t) for t in texts)
        }
        assert unused == set()

    @pytest.mark.parametrize("removed", [s.id for s in STANDARDS if s.id.startswith("rfc")])
    def test_removing_one_rfc_entry_fails_the_scan(self, removed: str) -> None:
        # rfc3339 is reached by a format value, not named in any text, so only the format
        # check can fail for it.
        table = [s for s in STANDARDS if s.id != removed]
        missing = rfc_ids_without_entry(source_texts().values(), table)
        if removed == "rfc3339":
            assert missing == set()
            mapping = {k: v for k, v in FORMAT_STANDARDS.items() if v != removed}
            assert formats_without_entry(get_json_schema_index().formats(), mapping) == {
                "date-time"
            }
        else:
            assert missing == {removed}

    def test_removing_one_format_entry_fails_the_scan(self) -> None:
        mapping = {k: v for k, v in FORMAT_STANDARDS.items() if k != "email"}
        assert formats_without_entry(get_json_schema_index().formats(), mapping) == {"email"}
