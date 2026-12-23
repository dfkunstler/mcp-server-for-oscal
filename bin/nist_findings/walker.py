"""Path walker: constraint targets over the Metaschema model graph (#65).

A subset of Metapath, enough for every constraint target in the bundled modules. Steps are
resolved by XML element name (the ``use-name`` of a referenced definition, else its name), flags
(``@name``), union steps (``(a|b)``), ``//`` and ``.//`` descent, and predicate conditions, which
``metaschema_paths`` removes from the path and which are mapped back to the step they filter.

The walk is structural. Predicates do not filter the nodes; a rule reads them from the
conditions. A target that cannot be parsed is reported, never skipped silently.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcp_server_for_oscal.tools.metaschema_index import (
        Constraint,
        Definition,
        DefinitionKey,
        ModelChild,
        ModelScope,
    )
    from mcp_server_for_oscal.tools.metaschema_paths import Condition, PathAlternative
    from mcp_server_for_oscal.tools.model_graph import Graph

_NAME = re.compile(r"^[A-Za-z_][\w.-]*$")
_FLAG_IN_PREDICATE = re.compile(r"""('[^']*'|"[^"]*")|@([A-Za-z_][\w.-]*)""")
SELF_STEPS = frozenset({".", "(.)"})


@dataclass(frozen=True, slots=True)
class Step:
    """One step of a walked path."""

    text: str
    before: tuple[Definition, ...]
    after: tuple[Definition, ...] | None  # None for a flag step
    conditions: tuple[Condition, ...] = ()


@dataclass(slots=True)
class Walk:
    """The result of walking one path alternative from one definition."""

    steps: list[Step] = field(default_factory=list)
    final: tuple[Definition, ...] = ()
    unsupported: list[str] = field(default_factory=list)


def split_top(path: str) -> list[str]:
    """Split a path on ``/`` outside parentheses. An empty step marks ``//``."""
    out: list[str] = []
    depth = 0
    cur = ""
    for ch in path:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "/" and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def predicate_flags(predicate: str) -> list[str]:
    """The flag names a predicate mentions, ignoring string literals."""
    return [m.group(2) for m in _FLAG_IN_PREDICATE.finditer(predicate) if m.group(2)]


def _supported(step: str) -> bool:
    if step in SELF_STEPS or step in {"..", "*"}:
        return True
    if step.startswith("@"):
        return step == "@*" or bool(_NAME.match(step[1:]))
    alts = _alternatives(step)
    return all(a in {".", "*"} or _NAME.match(a.removeprefix(".//")) for a in alts)


def _alternatives(step: str) -> list[str]:
    if step.startswith("(") and step.endswith(")"):
        return [a.strip() for a in step[1:-1].split("|")]
    return [step.strip()]


def walk(graph: Graph, definition: Definition, alt: PathAlternative) -> Walk:
    """Walk one path alternative from ``definition``. ``alt.path`` must not be ``None``."""
    result = Walk()
    nodes: list[Definition] = [definition]
    path = alt.path or ""
    steps = [] if path == "" else split_top(path)
    cond_by_step: dict[str, list[Condition]] = {}
    for cond in alt.conditions:
        cond_by_step.setdefault(cond.step, []).append(cond)
    texts = Counter(s for s in steps if s)
    occurrence: Counter[str] = Counter()
    for st in steps:
        if st == "":  # the empty step of '//'
            nodes = nodes + graph.descendants(nodes)
            continue
        listed = cond_by_step.get(st, [])
        conds: tuple[Condition, ...]
        if len(listed) == texts[st]:
            # one condition per step of this text: they come in path order
            conds = (listed[occurrence[st]],)
        else:
            conds = tuple(listed)
        occurrence[st] += 1
        if not _supported(st):
            result.unsupported.append(st)
            result.steps.append(Step(st, tuple(nodes), tuple(nodes), conds))
            continue
        if st.startswith("@"):
            result.steps.append(Step(st, tuple(nodes), None, conds))
            continue
        if st == "..":  # the parent is not tracked: keep the nodes
            result.steps.append(Step(st, tuple(nodes), tuple(nodes), conds))
            continue
        after: list[Definition] = []
        for a in _alternatives(st):
            if a in {".", ""}:
                after.extend(nodes)
            elif a.startswith(".//"):
                after.extend(graph.children(nodes + graph.descendants(nodes), a[3:]))
            else:
                after.extend(graph.children(nodes, a))
        result.steps.append(Step(st, tuple(nodes), tuple(after), conds))
        nodes = after
    result.final = tuple(nodes)
    return result


def nodes_for_condition(walked: Walk, definition: Definition, cond: Condition) -> list[Definition]:
    """The nodes a predicate condition filters."""
    if cond.step in SELF_STEPS:
        return [definition]
    for step in walked.steps:
        if any(cond is c for c in step.conditions) and step.after:
            return list(step.after)
    return []


def unparsed_targets(graph: Graph) -> list[tuple[Constraint, str, str]]:
    """Every target alternative that cannot be parsed or walked: (constraint, alternative, why).

    Cross-document alternatives (``doc(...)``) are not walked and are not counted as unparsed.
    """
    out: list[tuple[Constraint, str, str]] = []
    seen: set[tuple[str, int]] = set()
    for d in graph.definitions():
        for c in d.constraints:
            marker = (c.location.source_file, c.location.line)
            if marker in seen:
                continue
            seen.add(marker)
            for alt in c.alternatives:
                if alt.cross_document:
                    continue
                if alt.path is None:
                    out.append((c, alt.raw, "unparseable"))
                    continue
                for step in walk(graph, d, alt).unsupported:
                    out.append((c, alt.raw, f"unsupported step {step!r}"))
    return out
