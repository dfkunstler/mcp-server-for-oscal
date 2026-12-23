"""Path walker of the NIST finding detectors (#65): every target form of the bundled modules."""

from __future__ import annotations

import pytest

from bin.nist_findings.walker import predicate_flags, unparsed_targets, walk
from mcp_server_for_oscal.tools.metaschema_index import get_index
from mcp_server_for_oscal.tools.model_graph import Graph

# Not an OSCAL value: the number of target alternatives the walker cannot parse on the bundled
# release. Any change must be explained, never absorbed.
EXPECTED_UNPARSED = 0


@pytest.fixture(scope="module")
def graph() -> Graph:
    return Graph(get_index().all_modules())


def _find(graph: Graph, path: str):
    """The first constraint with an alternative whose normalized path is ``path``."""
    for d in graph.definitions():
        for c in d.constraints:
            if any(a.path == path for a in c.alternatives):
                return d, c, next(a for a in c.alternatives if a.path == path)
    raise AssertionError(f"no constraint with path {path!r}")


def _names(nodes) -> set[str]:
    return {d.key.name for d in nodes}


class TestTargetForms:
    def test_union_of_alternatives_after_descent(self, graph: Graph) -> None:
        d, c, alt = _find(graph, "//(control|group|part)")
        walked = walk(graph, d, alt)
        assert not walked.unsupported
        assert _names(walked.final) >= {"control", "group", "part"}

    def test_union_with_self_and_descendant_steps(self, graph: Graph) -> None:
        d, c, alt = _find(graph, "(.|statement|.//by-component)/prop/@name")
        walked = walk(graph, d, alt)
        assert not walked.unsupported
        assert walked.steps[-1].after is None  # the flag step
        assert _names(walked.steps[-2].after or ()) == {"property"}  # element prop
        # three alternatives reach prop: own props, statement props, by-component props
        assert len(walked.steps[-2].after or ()) >= 3

    def test_predicate_condition_on_self_step(self, graph: Graph) -> None:
        found = [
            (d, c, a)
            for d in graph.definitions()
            for c in d.constraints
            for a in c.alternatives
            if any(cond.step in {".", "(.)"} for cond in a.conditions)
        ]
        assert found, "the bundled modules have targets with a predicate on the context step"
        d, _c, alt = found[0]
        walked = walk(graph, d, alt)
        assert not walked.unsupported

    def test_flag_step_has_no_nodes_after(self, graph: Graph) -> None:
        d, c, alt = _find(graph, "//part/@name")
        walked = walk(graph, d, alt)
        assert walked.steps[-1].text == "@name"
        assert walked.steps[-1].after is None

    def test_descendant_step_between_names(self, graph: Graph) -> None:
        d, c, alt = _find(graph, "part//part/@name")
        walked = walk(graph, d, alt)
        assert not walked.unsupported
        assert _names(walked.steps[-1].before) == {"part"}


class TestPredicateFlags:
    def test_flags_outside_string_literals(self) -> None:
        assert predicate_flags("@name='x' and @ns='@bogus'") == ["name", "ns"]

    def test_none(self) -> None:
        assert predicate_flags("1") == []


class TestUnparsedTargets:
    def test_count_on_bundled_release_is_the_stated_number(self, graph: Graph) -> None:
        unparsed = unparsed_targets(graph)
        detail = [(c.id, raw, why) for c, raw, why in unparsed]
        assert len(unparsed) == EXPECTED_UNPARSED, detail
