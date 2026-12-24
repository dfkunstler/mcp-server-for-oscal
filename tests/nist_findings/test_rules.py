"""Detector rules F1 to F4 on the bundled OSCAL release (#65)."""

from __future__ import annotations

import pytest

from bin.nist_findings import oracles
from bin.nist_findings.keys import Candidate
from bin.nist_findings.rules import Context
from tests.nist_findings.conftest import by_rule


def _one(candidates: dict[str, Candidate], prefix: str, suffix: str = "") -> Candidate:
    found = [c for k, c in candidates.items() if k.startswith(prefix) and k.endswith(suffix)]
    assert len(found) == 1, [c.key for c in found]
    return found[0]


class TestF1Structure:
    def test_checked_counts(self, ctx: Context, candidates: dict[str, Candidate]) -> None:
        assert ctx.stats.counts["F1 definitions"] == 314
        assert ctx.stats.counts["F1 memberships"] == 893

    def test_combine_method_has_a_pointer_per_any_of_branch(
        self, candidates: dict[str, Candidate]
    ) -> None:
        c = _one(candidates, "F1.member-missing-in-json:", "assembly:combine/method")
        assert c.default_class == "disagreement"
        assert [p.rsplit("/properties/", 1)[0].rsplit("/", 2)[-2:] for p in c.sources[1].pointers] == [
            ["anyOf", "0"],
            ["anyOf", "1"],
            ["anyOf", "2"],
        ]

    @pytest.mark.parametrize("member", ["uuid", "type"])
    def test_party_required_members_are_lost(
        self, candidates: dict[str, Candidate], member: str
    ) -> None:
        c = _one(candidates, "F1.required-not-required-in-json:", f"assembly:party/{member}")
        # the shallow projection of the first variant keeps its `required` list, if it has one
        assert member not in c.sources[1].quote.get("required", [])
        assert len(c.sources[1].pointers) == 2

    def test_six_required_members_in_all(self, candidates: dict[str, Candidate]) -> None:
        assert len(by_rule(candidates, "F1.required-not-required-in-json")) == 6


class TestF2Constraints:
    def test_every_constraint_is_checked(self, ctx: Context, candidates: dict[str, Candidate]) -> None:
        assert ctx.stats.counts["F2 constraints"] == 340

    @pytest.mark.parametrize(
        ("prefix", "suffix"),
        [
            # D-001: the target names a flag as a child
            ("F2.target-selects-nothing:", "oscal-metadata-action-type-values#0/type"),
            ("F2.target-selects-nothing:", "oscal-metadata-action-system-values#0/system"),
            # D-002: a predicate tests a flag the node lacks
            (
                "F2.predicate-flag-absent:",
                "oscal-inventory-item-hardware-service-software-prop-name-values#0/@type",
            ),
            # D-004: a cardinality target filters its own context
            ("F2.cardinality-context-filter:", "oscal-assesment-part-objective-cardinality#0"),
            # D-005 and the closed prop-name lists
            (
                "F2.name-excluded-by-closed-list:",
                "oscal-assessment-method-id-cardinality#0/prop:method-id",
            ),
            # D-006: namespace test on a node without ns
            ("F2.namespace-on-node-without-ns:", "field:relationship/allowed-values:-#0"),
            ("F2.namespace-on-node-without-ns:", "field:category/allowed-values:-#0"),
        ],
    )
    def test_ledger_entries_are_found_by_key(
        self, candidates: dict[str, Candidate], prefix: str, suffix: str
    ) -> None:
        _one(candidates, prefix, suffix)

    def test_d007_reference_keys(self, candidates: dict[str, Candidate]) -> None:
        keys = {c.key.split("index-has-key:")[1].split("#")[0]
                for c in by_rule(candidates, "F2.reference-key-cannot-equal-index-key")}
        assert keys == {
            "oscal-system-implementation-component-depends-on-link-index",
            "oscal-system-implementation-validation-index",
            "oscal-index-system-implementation-component-uuid-service",
        }

    def test_closed_list_exclusions_of_both_component_definitions(
        self, candidates: dict[str, Candidate]
    ) -> None:
        excluded = {
            (c.key.split("/")[1], c.key.rsplit("/prop:", 1)[1])
            for c in by_rule(candidates, "F2.name-excluded-by-closed-list")
            if "defined-component" in c.key or "system-component" in c.key
        }
        assert excluded == {
            ("assembly:defined-component", "implementation-point"),
            ("assembly:defined-component", "physical-location"),
            ("assembly:defined-component", "inherited-uuid"),
            ("assembly:system-component", "physical-location"),
        }

    def test_closed_lists_are_subjects_of_the_exclusion(
        self, candidates: dict[str, Candidate]
    ) -> None:
        # A reader of the closed list (get_allowed_values) sees the finding too.
        (candidate,) = [
            c
            for c in by_rule(candidates, "F2.name-excluded-by-closed-list")
            if c.key.endswith("prop:implementation-point") and "defined-component" in c.key
        ]
        sources = {(s.file, s.line) for s in candidate.sources if s.role.startswith("Closed list")}
        subjects = {(s.file, s.line) for s in candidate.subjects}
        assert sources and sources <= subjects
        assert len(subjects) == len(sources) + 1

    def test_same_id_on_the_other_definition_is_not_flagged(
        self, candidates: dict[str, Candidate]
    ) -> None:
        keys = [k for k in candidates if "oscal-component-inherited-uuid-value-datatype" in k]
        assert len(keys) == 1 and "defined-component" in keys[0]

    def test_regex_anchoring_is_ambiguity_with_all_seven_constraints(
        self, candidates: dict[str, Candidate]
    ) -> None:
        c = candidates["F2.regex-anchoring-differs:model:complete"]
        assert c.default_class == "ambiguity"
        assert len(c.subjects) == 7 == len(c.witnesses)

    def test_other_ambiguity_rules(self, candidates: dict[str, Candidate]) -> None:
        for rule, count in (
            ("F2.key-field-repeats", 3),
            ("F2.missing-peer-uniqueness", 4),
            ("F2.constraint-on-unreachable-definition", 1),
        ):
            found = by_rule(candidates, rule)
            assert len(found) == count, rule
            assert {c.default_class for c in found} == {"ambiguity"}


class TestF3Dates:
    LEAP_SUFFIXES = ("/xsd/in-range", "/json-schema/in-range")

    def test_leap_days_default_to_defect(self, candidates: dict[str, Candidate]) -> None:
        for name in ("DateDatatype", "DateTimeWithTimezoneDatatype"):
            for suffix in self.LEAP_SUFFIXES:
                c = candidates[f"F3.date-rejects-valid:datatype:{name}{suffix}"]
                assert c.default_class == "defect"
                assert len(c.witnesses) == 24
                assert all(w[4:10] == "-02-29" for w in c.witnesses)
                assert c.witnesses[0].startswith("1904-02-29")

    @pytest.mark.parametrize(
        ("name", "witness"),
        [
            ("DateDatatype", "19-02-29"),
            ("DateTimeWithTimezoneDatatype", "19-02-29T00:00:00Z"),
        ],
    )
    def test_two_digit_year_is_accepted_by_the_json_patterns(
        self, candidates: dict[str, Candidate], name: str, witness: str
    ) -> None:
        c = candidates[f"F3.date-accepts-invalid:datatype:{name}/json-schema"]
        assert c.default_class == "defect"
        assert witness in c.witnesses

    def test_xsd_base_type_blocks_the_two_digit_year(
        self, candidates: dict[str, Candidate]
    ) -> None:
        assert not [k for k in candidates if k.startswith("F3.date-accepts-invalid") and "/xsd" in k]

    def test_offsets_in_use_are_found(self, candidates: dict[str, Candidate]) -> None:
        c = candidates["F3.utc-offset-rejected:datatype:DateTimeWithTimezoneDatatype/json-schema"]
        assert {"-02:30", "+13:45"} <= set(c.witnesses)
        assert c.witnesses == sorted(c.witnesses)

    def test_the_offset_summary_separates_offsets_in_use_from_offsets_that_ended(
        self, candidates: dict[str, Candidate]
    ) -> None:
        summary = candidates[
            "F3.utc-offset-rejected:datatype:DateTimeWithTimezoneDatatype/json-schema"
        ].summary
        assert "In use today: +13:45, -02:30." in summary
        assert "No longer in use:" in summary
        for ended in ("-04:30 (last used in 2016)", "+08:30 (last used in 2018)",
                      "+09:45 (last used in 2009)", "+11:30 (last used in 2015)"):
            assert ended in summary
        assert "UTC offsets in use" not in summary

    def test_the_oracle_gives_a_last_year_to_the_offsets_that_ended_only(self) -> None:
        ended = {o.offset: o.last_year for o in oracles.utc_offsets() if o.last_year is not None}
        assert ended == {"-04:30": 2016, "+08:30": 2018, "+09:45": 2009, "+11:30": 2015}

    def test_the_xsd_source_of_a_value_disagreement_quotes_the_base_type(
        self, candidates: dict[str, Candidate]
    ) -> None:
        c = candidates["F4.value-disagreement:datatype:Base64Datatype/xsd-rejects"]
        base = next(s for s in c.sources if s.role == "XSD base type")
        assert base.quote == '<xs:restriction base="xs:base64Binary">'
        assert base.line is not None
        roles = [s.role for s in c.sources]
        assert roles.index("XSD datatype") < roles.index("XSD base type")

    def test_years_before_1900_and_24_hours_default_to_restriction(
        self, candidates: dict[str, Candidate]
    ) -> None:
        out = candidates["F3.date-rejects-valid:datatype:DateDatatype/json-schema/out-of-range"]
        assert out.default_class == "restriction"
        assert "1899-12-31" in out.witnesses
        hours = candidates["F3.time-24-rejected:datatype:DateTimeWithTimezoneDatatype/json-schema"]
        assert hours.default_class == "restriction"
        assert hours.witnesses == ["2024-01-15T24:00:00Z"]

    def test_xsd_acceptance_agrees_with_xmlschema_on_samples(self, ctx: Context) -> None:
        import xmlschema

        from bin.nist_findings import oracles
        from bin.nist_findings.rules import _date_sources

        schema = xmlschema.XMLSchema(oracles.rewrite_xsd_white_space(ctx.xsd_text)[0])
        for name in ("DateDatatype", "DateTimeWithTimezoneDatatype", "DateWithTimezoneDatatype"):
            from bin.nist_findings.rules import xsd_chain

            patterns, base = xsd_chain(ctx, name)
            source = next(
                s
                for s in _date_sources(ctx, name, patterns, "dateTime" if "Time" in name else "date")
                if s.schema == "xsd"
            )
            zone = "" if name == "DateDatatype" else "Z"
            time = "T00:00:00" if "Time" in name else ""
            for value in (
                f"1996-02-29{time}{zone}", f"1904-02-29{time}{zone}", f"2024-02-30{time}{zone}",
                f"2024-01-15{time}{zone}", f"1899-12-31{time}{zone}", f"2024-01-15{time}+13:45",
                f"2024-01-15{time}-02:30", f"2024-01-15{time}+05:45",
            ):
                assert source.accepts(value) == schema.types[name].is_valid(value), (name, value)


class TestF4Values:
    def test_all_fourteen_shared_datatypes_are_checked(
        self, ctx: Context, candidates: dict[str, Candidate]
    ) -> None:
        assert ctx.stats.counts["F4 datatypes"] == 14
        assert any("only in the XSD" in n for n in ctx.stats.notes)

    def test_empty_uri_reference(self, candidates: dict[str, Candidate]) -> None:
        c = candidates["F4.value-disagreement:datatype:URIReferenceDatatype/xsd-rejects"]
        assert c.default_class == "disagreement"
        assert "" in c.witnesses

    def test_base64_length(self, candidates: dict[str, Candidate]) -> None:
        c = candidates["F4.value-disagreement:datatype:Base64Datatype/xsd-rejects"]
        assert "QQ=" in c.witnesses

    def test_typed_json_datatypes_compare_in_value_space(
        self, candidates: dict[str, Candidate]
    ) -> None:
        for name in ("IntegerDatatype", "BooleanDatatype", "DecimalDatatype",
                     "NonNegativeIntegerDatatype", "PositiveIntegerDatatype"):
            assert not [k for k in candidates if k.startswith(f"F4.value-disagreement:datatype:{name}/")], name

    def test_trailing_line_feed_is_no_disagreement_for_string(
        self, candidates: dict[str, Candidate]
    ) -> None:
        for k, c in candidates.items():
            if k.startswith("F4.") and "StringDatatype" in k:
                assert "a\n" not in c.witnesses

    def test_white_space_dialects_differ_for_string(self, candidates: dict[str, Candidate]) -> None:
        c = candidates["F4.value-disagreement:datatype:StringDatatype/json-rejects"]
        assert set(c.witnesses) == {"\u00a0a", "\ufeffa", "a\u2028"}

    def test_witnesses_are_sorted(self, candidates: dict[str, Candidate]) -> None:
        for c in by_rule(candidates, "F4.value-disagreement"):
            assert c.witnesses == sorted(c.witnesses)
