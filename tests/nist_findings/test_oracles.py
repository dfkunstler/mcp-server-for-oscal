"""Pattern layers and fixed oracles of the NIST finding detectors (#65, design decision 13)."""

from __future__ import annotations

import unicodedata

import pytest
import xmlschema

from bin.nist_findings import oracles
from bin.nist_findings.rules import Context

STRING_JSON_PATTERN = r"^\S(.*\S)?$"


class TestEcmaLayer:
    def test_dollar_is_the_end_of_input_not_before_a_final_line_feed(self) -> None:
        assert oracles.ecma_search(STRING_JSON_PATTERN, "a")
        assert not oracles.ecma_search(STRING_JSON_PATTERN, "a\n")

    def test_zero_width_no_break_space_is_white_space(self) -> None:
        assert not oracles.ecma_search(STRING_JSON_PATTERN, "\ufeffa")

    def test_next_line_is_not_white_space(self) -> None:
        assert oracles.ecma_search(STRING_JSON_PATTERN, "\u0085a")

    def test_dot_excludes_every_line_terminator(self) -> None:
        for terminator in ("\n", "\r", "\u2028", "\u2029"):
            assert not oracles.ecma_search(r"^a.b$", f"a{terminator}b")
        assert oracles.ecma_search(r"^a.b$", "a\u0085b")

    def test_digit_and_word_classes_are_ascii(self) -> None:
        assert not oracles.ecma_search(r"^\d$", "\u0663")
        assert not oracles.ecma_search(r"^\w$", "\u00e9")
        assert oracles.ecma_search(r"^[\d\w]+$", "a1_")

    def test_constructs_the_layer_does_not_handle_are_reported(self) -> None:
        assert oracles.ecma_to_regex(r"\bword\b").unsupported == ("\\b", "\\b")
        assert oracles.ecma_to_regex(r"[\S]").unsupported
        assert oracles.ecma_to_regex(r"(a)\1").unsupported
        assert not oracles.ecma_to_regex(r"^[a-z]+\s\d{2}$").unsupported


@pytest.fixture(scope="module")
def schema(ctx: Context) -> xmlschema.XMLSchema:
    rewritten, unsupported = oracles.rewrite_xsd_white_space(ctx.xsd_text)
    assert unsupported == []
    return xmlschema.XMLSchema(rewritten)


class TestXsdLayer:
    def test_xsd_accepts_no_break_space_followed_by_a(
        self, schema: xmlschema.XMLSchema
    ) -> None:
        assert schema.types["StringDatatype"].is_valid("\u00a0a")

    def test_unrewritten_xmlschema_would_reject_it(self, ctx: Context) -> None:
        """The reason for the rewrite: xmlschema maps XSD \\s to the Unicode-wide class."""
        plain = xmlschema.XMLSchema(ctx.xsd_text)
        assert not plain.types["StringDatatype"].is_valid("\u00a0a")

    def test_xsd_rejects_leading_and_trailing_xsd_white_space(
        self, schema: xmlschema.XMLSchema
    ) -> None:
        for value in (" a", "a ", "\ta", "a\n", ""):
            assert not schema.types["StringDatatype"].is_valid(value)

    def test_bundled_file_is_never_changed(self, ctx: Context) -> None:
        rewritten, _ = oracles.rewrite_xsd_white_space(ctx.xsd_text)
        assert rewritten != ctx.xsd_text
        assert "\\S(.*\\S)?" in ctx.xsd_path.read_text(encoding="utf-8")

    def test_white_space_class_inside_a_class_is_reported(self) -> None:
        text = '<xs:pattern value="[\\s]+"/>'
        _out, unsupported = oracles.rewrite_xsd_white_space(text)
        assert unsupported


class TestCalendar:
    def test_leap_days(self) -> None:
        assert oracles.is_valid_date("1996", "02", "29")
        assert not oracles.is_valid_date("1900", "02", "29")
        assert oracles.is_valid_date("2000", "02", "29")

    def test_only_four_digit_years_are_valid(self) -> None:
        assert not oracles.is_valid_date("19", "02", "28")
        assert not oracles.is_valid_date("019", "02", "28")

    def test_valid_dates_of_year(self) -> None:
        assert len(oracles.valid_dates_of_year(2024)) == 366
        assert len(oracles.valid_dates_of_year(2023)) == 365


class TestCommittedOracleFiles:
    def test_every_sample_code_point_is_assigned(self) -> None:
        """Newer code points make \\p{L} answer differently on Python 3.13 and 3.14."""
        for value in oracles.sample_values():
            for ch in value:
                assert unicodedata.category(ch) != "Cn", f"U+{ord(ch):04X} is unassigned"

    def test_sample_values_are_unique(self) -> None:
        values = oracles.sample_values()
        assert len(values) == len(set(values))

    def test_utc_offsets_are_well_formed_and_documented(self) -> None:
        offsets = oracles.utc_offsets()
        assert len({o.offset for o in offsets}) == len(offsets)
        for entry in offsets:
            assert len(entry.offset) == 6 and entry.offset[0] in "+-" and entry.offset[3] == ":"
            assert entry.zone and entry.period
        assert {"-02:30", "+13:45", "+05:45", "-09:30"} <= {o.offset for o in offsets}
