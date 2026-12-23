"""Keys, subjects and sources of the NIST finding candidates (#65, design decision 4)."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from bin.nist_findings.keys import (
    Candidate,
    Names,
    line_quote,
)
from bin.nist_findings.rules import Context, run_f1, run_f2
from mcp_server_for_oscal.tools.json_schema_index import pointer_token, project, resolve_pointer
from mcp_server_for_oscal.tools.metaschema_index import BUNDLE_DIR
from tests.nist_findings.conftest import preserved_stats


def _constraints(ctx: Context, module_short: str, kind: str, name: str, ctype: str, cid: str | None):
    names = Names(ctx.graph, ctx.index.source_lines)
    return [
        (d, c, names)
        for d in ctx.graph.definitions()
        if names.short(d.key.module) == module_short and (d.key.kind, d.key.name) == (kind, name)
        for c in d.constraints
        if c.type == ctype and c.id == cid
    ]


class TestKeysAreUnique:
    def test_candidate_keys_are_unique(self, candidates: dict[str, Candidate]) -> None:
        assert len(candidates) > 40  # generate_candidates raises on a duplicate key

    def test_same_id_and_type_twice_on_one_definition(self, ctx: Context) -> None:
        found = _constraints(
            ctx,
            "oscal-ssp",
            "assembly",
            "system-characteristics",
            "allowed-values",
            "oscal-system-characteristics-prop-name-values",
        )
        assert len(found) == 2
        keys = {names.constraint_key(d, c) for d, c, names in found}
        assert len(keys) == 2
        assert {k.rsplit("#", 1)[1] for k in keys} == {"0", "1"}

    def test_two_constraints_without_id_on_one_definition(self, ctx: Context) -> None:
        found = _constraints(ctx, "oscal-mapping-common", "flag", "type", "allowed-values", None)
        assert len(found) == 2
        keys = {names.constraint_key(d, c) for d, c, names in found}
        assert len(keys) == 2
        assert all("allowed-values:-#" in k for k in keys)

    def test_every_constraint_has_a_distinct_key(self, ctx: Context) -> None:
        names = Names(ctx.graph, ctx.index.source_lines)
        keys = [
            names.constraint_key(d, c)
            for d in ctx.graph.definitions()
            for c in d.constraints
        ]
        assert len(keys) == len(set(keys)) == 340


class TestSubjectsAndSources:
    def test_flag_ref_finding_has_the_referring_definition_as_subject(
        self, candidates: dict[str, Candidate], ctx: Context
    ) -> None:
        c = next(v for k, v in candidates.items() if k.endswith("assembly:combine/method"))
        definition_line = c.subjects[0].line
        flag_source = c.sources[0]
        assert flag_source.line is not None and flag_source.line > definition_line
        assert 'name="method"' in flag_source.quote  # the inline define-flag, line 116
        assert c.subjects[0].file == flag_source.file

    def test_flag_ref_has_no_line_of_its_own_so_the_definition_is_searched(
        self, ctx: Context
    ) -> None:
        from bin.nist_findings.rules import _flag_source

        definition = next(
            d for d in ctx.graph.definitions() if any(f.ref and not f.inline for f in d.flags)
        )
        slot = next(f for f in definition.flags if f.ref and not f.inline)
        source = _flag_source(ctx, definition, slot)
        assert source.line is not None and source.line > definition.key.location.line
        assert f'ref="{slot.ref}"' in source.quote

    def test_datatype_pattern_source_has_the_pattern_line(
        self, candidates: dict[str, Candidate], ctx: Context
    ) -> None:
        c = candidates["F3.utc-offset-rejected:datatype:DateDatatype/xsd"]
        xsd = ctx.xsd_types["DateDatatype"]
        assert c.subjects[0].line == xsd.line
        assert c.sources[0].line == xsd.patterns[0][0] != xsd.line
        assert c.sources[0].quote.startswith("<xs:pattern")

    def test_json_only_finding_has_the_xsd_datatype_as_subject(
        self, candidates: dict[str, Candidate], ctx: Context
    ) -> None:
        c = candidates["F3.date-accepts-invalid:datatype:DateTimeWithTimezoneDatatype/json-schema"]
        assert c.subjects[0].file == "metaschema-datatypes.xsd"
        assert c.subjects[0].line == ctx.xsd_types["DateTimeWithTimezoneDatatype"].line
        assert c.sources[0].file == "oscal_complete_schema.json"

    def test_every_pointer_resolves_in_the_complete_schema(
        self, candidates: dict[str, Candidate], ctx: Context
    ) -> None:
        pointers = [p for c in candidates.values() for s in c.sources for p in s.pointers]
        assert pointers
        for pointer in pointers:
            resolve_pointer(ctx.schema, pointer)

    def test_pointers_keep_the_any_of_index(self, candidates: dict[str, Candidate]) -> None:
        c = next(v for k, v in candidates.items() if k.endswith("assembly:combine/method"))
        pointers = c.sources[1].pointers
        assert len(pointers) == 3
        assert all("/anyOf/" in p and p.endswith("/properties/combine") for p in pointers)

    def test_quotes_occur_at_their_line(
        self, candidates: dict[str, Candidate], ctx: Context
    ) -> None:
        for c in candidates.values():
            for s in c.sources:
                if s.line is None:
                    continue
                lines = (
                    ctx.xsd_lines
                    if s.file == "metaschema-datatypes.xsd"
                    else ctx.index.source_lines(s.file)
                )
                assert s.quote == line_quote(lines, s.line)


@pytest.fixture(scope="module")
def shifted(tmp_path_factory: pytest.TempPathFactory) -> Context:
    root = tmp_path_factory.mktemp("metaschema") / "oscal_metaschema"
    shutil.copytree(BUNDLE_DIR, root)
    for module in (root / "oscal_profile_metaschema.xml", root / "oscal_metadata_metaschema.xml"):
        lines = module.read_text(encoding="utf-8").split("\n")
        lines[1:1] = ["", "<!-- inserted -->", ""]  # three lines after the XML declaration
        module.write_text("\n".join(lines), encoding="utf-8")
    return Context(metaschema_root=Path(root))


class TestLineShift:
    def test_keys_and_digests_do_not_change_but_lines_do(
        self, shifted: Context, ctx: Context
    ) -> None:
        with preserved_stats(ctx):
            before = {c.key: c for c in (*run_f1(ctx), *run_f2(ctx))}
        after = {c.key: c for c in (*run_f1(shifted), *run_f2(shifted))}
        assert before.keys() == after.keys()
        moved = 0
        for key, c in before.items():
            assert after[key].digest() == c.digest(), key
            if [s.line for s in after[key].subjects] != [s.line for s in c.subjects]:
                moved += 1
        assert moved > 0, "the test must shift at least one subject line"


class TestHelpers:
    def test_project_keeps_scalars_and_elides_nested_values(self) -> None:
        value = {"title": "T", "properties": {"a": 1}, "required": ["a"], "n": 3}
        assert project(value) == {"title": "T", "properties": "{...}", "required": "[...]", "n": 3}

    def test_project_keeps_named_members_in_full(self) -> None:
        value = {"properties": {"a": 1}, "required": ["a"]}
        assert project(value, keep=("required",)) == {"properties": "{...}", "required": ["a"]}

    def test_pointer_round_trip(self) -> None:
        doc = {"a/b": {"c": [10, 20]}}
        assert resolve_pointer(doc, f"#/{pointer_token('a/b')}/c/1") == 20
        with pytest.raises(KeyError):
            resolve_pointer(doc, "#/missing")
