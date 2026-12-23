"""Detector rules F1 to F4 over the bundled NIST files (#65).

Each rule is generic: it applies to every definition, constraint or datatype in its scope and
names none. A rule that checks a set reports how many it checked, in ``Stats``.

* F1: Metaschema structure against the complete JSON Schema.
* F2: constraints against the model graph.
* F3: date and date-time patterns against a calendar and the UTC offsets in use.
* F4: sample values that the XSD and the JSON Schema of one datatype answer differently.
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from bin.nist_findings import oracles
from bin.nist_findings.keys import (
    DATATYPES_FILE,
    JSON_SCHEMA_FILE,
    Candidate,
    Names,
    Source,
    Subject,
    datatype_candidate_key,
    line_quote,
    model_candidate_key,
    pointer_token,
    project,
    resolve_pointer,
)
from bin.nist_findings.walker import (
    SELF_STEPS,
    Graph,
    nodes_for_condition,
    predicate_flags,
    walk,
)
from mcp_server_for_oscal.tools import safe_xml
from mcp_server_for_oscal.tools.metaschema_index import MetaschemaIndex, get_index

if TYPE_CHECKING:
    from collections.abc import Iterator

    from mcp_server_for_oscal.tools.metaschema_index import (
        Constraint,
        Definition,
        ModelChild,
    )
    from mcp_server_for_oscal.tools.metaschema_paths import PathAlternative

SCHEMA_DIR: Final = Path(__file__).resolve().parents[2] / "src" / "mcp_server_for_oscal"
OSCAL_NS: Final = "http://csrc.nist.gov/ns/oscal"


@dataclass(slots=True)
class Stats:
    """What each rule checked, for the generator log and the tests."""

    counts: Counter[str] = field(default_factory=Counter)
    notes: list[str] = field(default_factory=list)

    def checked(self, name: str, n: int = 1) -> None:
        self.counts[name] += n


@dataclass(frozen=True, slots=True)
class XsdType:
    """One named ``xs:simpleType`` of the datatypes XSD, with the line of each pattern."""

    name: str
    line: int
    base: str  # a built-in "xs:..." type, or the name of another datatype of the file
    patterns: tuple[tuple[int, str], ...]  # (line of xs:pattern, value)


def parse_xsd_types(data: bytes) -> dict[str, XsdType]:
    root = safe_xml.parse(data)
    out: dict[str, XsdType] = {}
    for simple in root.elements("simpleType"):
        name = simple.attrs.get("name")
        restriction = simple.first("restriction")
        if not name or restriction is None:
            continue
        patterns = tuple(
            (p.line, p.attrs.get("value", "")) for p in restriction.elements("pattern")
        )
        out[name] = XsdType(name, simple.line, restriction.attrs.get("base", ""), patterns)
    return out


class Context:
    """The bundled files, loaded once, with the helpers every rule shares."""

    def __init__(self, metaschema_root: Path | None = None) -> None:
        """Load the bundled files. ``metaschema_root`` loads a copy of the Metaschema bundle
        instead (tests use it to shift lines); everything else is always the bundled files."""
        self.index = (
            MetaschemaIndex.load(metaschema_root) if metaschema_root else get_index()
        )
        self.scope = self.index.all_modules()
        self.graph = Graph(self.scope)
        self.names = Names(self.graph, self.index.source_lines)
        self.schema_path = SCHEMA_DIR / "oscal_schemas" / JSON_SCHEMA_FILE
        self.schema = json.loads(self.schema_path.read_text(encoding="utf-8"))
        self.json_defs: dict[str, Any] = self.schema["definitions"]
        self.xsd_path = SCHEMA_DIR / "oscal_datatypes" / DATATYPES_FILE
        self.xsd_text = self.xsd_path.read_text(encoding="utf-8")
        self.xsd_lines = self.xsd_text.splitlines()
        self.xsd_types = parse_xsd_types(self.xsd_path.read_bytes())
        self.stats = Stats()

    # -- sources and subjects ------------------------------------------------------------

    def metaschema_source(self, file: str, line: int, role: str) -> Source:
        lines = self.xsd_lines if file == DATATYPES_FILE else self.index.source_lines(file)
        return Source(file, role, line_quote(lines, line), line=line)

    def definition_source(self, definition: Definition, role: str) -> Source:
        loc = definition.key.location
        return self.metaschema_source(loc.source_file, loc.line, role)

    def constraint_source(self, constraint: Constraint, role: str) -> Source:
        loc = constraint.location
        return self.metaschema_source(loc.source_file, loc.line, role)

    @staticmethod
    def definition_subject(definition: Definition) -> Subject:
        loc = definition.key.location
        return Subject(loc.source_file, loc.line)

    @staticmethod
    def constraint_subject(constraint: Constraint) -> Subject:
        return Subject(constraint.location.source_file, constraint.location.line)

    def json_source(
        self, pointers: list[str], role: str, keep: tuple[str, ...] = ()
    ) -> Source:
        value = resolve_pointer(self.schema, pointers[0])
        return Source(
            JSON_SCHEMA_FILE, role, project(value, keep), pointers=tuple(pointers), kept_in_full=keep
        )


# ------------------------------------------------------------------------------------------
# F1: Metaschema structure against the JSON Schema
# ------------------------------------------------------------------------------------------

JsonNode = tuple[dict[str, Any], str]  # (node, pointer)


class JsonShapes:
    """The object shapes of the complete JSON Schema, found from Metaschema definitions."""

    def __init__(self, ctx: Context) -> None:
        self.ctx = ctx
        self._cache: dict[Any, list[JsonNode]] = {}

    def deref(self, node: Any, pointer: str) -> tuple[Any, str]:
        seen = 0
        while isinstance(node, dict) and "$ref" in node and seen < 20:
            ref = node["$ref"]
            name = ref.removeprefix("#/definitions/")
            if not ref.startswith("#/definitions/") or name not in self.ctx.json_defs:
                break
            node, pointer = self.ctx.json_defs[name], f"#/definitions/{pointer_token(name)}"
            seen += 1
        return node, pointer

    def branches(self, node: Any, pointer: str) -> list[JsonNode]:
        """``node`` and every node below it through ``$ref``, ``anyOf``, ``oneOf``, ``allOf``."""
        node, pointer = self.deref(node, pointer)
        if not isinstance(node, dict):
            return []
        out: list[JsonNode] = [(node, pointer)]
        for keyword in ("anyOf", "oneOf", "allOf"):
            for i, branch in enumerate(node.get(keyword, [])):
                out.extend(self.branches(branch, f"{pointer}/{keyword}/{i}"))
        return out

    def objects(self, node: Any, pointer: str) -> list[JsonNode]:
        """The branches that describe an object."""
        return [
            (b, p)
            for b, p in self.branches(node, pointer)
            if "properties" in b or b.get("type") == "object"
        ]

    def variants(self, objs: list[JsonNode]) -> list[JsonNode]:
        """The leaf object shapes: the objects that no other listed object contains."""
        return [(b, p) for b, p in objs if not any(k in b for k in ("anyOf", "oneOf", "allOf"))]

    def for_definition(self, definition: Definition) -> list[JsonNode]:
        key = definition.key
        if key in self._cache:
            return self._cache[key]
        self._cache[key] = []  # guards recursion
        found: list[JsonNode] = []
        if definition.scope == "global" and definition.parent is None:
            name = f"oscal-complete-{self.ctx.names.short(key.module)}:{key.name}"
            node = self.ctx.json_defs.get(name)
            if node is not None:
                found = self.objects(node, f"#/definitions/{pointer_token(name)}")
        elif definition.parent is not None:
            parent = self.ctx.graph.by_key.get(definition.parent)
            if parent is not None:
                found = self._from_parent(parent, definition)
        self._cache[key] = found
        return found

    def _from_parent(self, parent: Definition, definition: Definition) -> list[JsonNode]:
        slot = next((c for c in parent.model_children if c.inline == definition.key), None)
        if slot is None:
            return []
        member = json_child_name(self.ctx.graph, slot)
        found: list[JsonNode] = []
        for pnode, pptr in self.variants(self.for_definition(parent)) or self.for_definition(
            parent
        ):
            prop = pnode.get("properties", {}).get(member)
            if prop is None:
                continue
            base = f"{pptr}/properties/{pointer_token(member)}"
            options = [(prop, base)]
            for b, bp in self.branches(prop, base):
                if isinstance(b.get("items"), dict):
                    options.append((b["items"], f"{bp}/items"))
            for node, ptr in options:
                objs = self.objects(node, ptr)
                if objs:
                    found.extend(objs)
                    break
        return found


def json_child_name(graph: Graph, child: ModelChild) -> str:
    """The JSON member a model child becomes: its group-as name, else its element name."""
    if child.group_as:
        return child.group_as
    return graph.xml_name(child)


def expected_members(graph: Graph, definition: Definition) -> tuple[set[str], set[str]]:
    flags = {f.effective_name for f in definition.flags}
    kids = {json_child_name(graph, c) for c in definition.model_children}
    return flags, kids


def required_members(graph: Graph, definition: Definition) -> set[str]:
    """Members the Metaschema requires: required flags and children of min-occurs 1 or more
    that are not in a choice."""
    names = {f.effective_name for f in definition.flags if f.required}
    names |= {
        json_child_name(graph, c)
        for c in definition.model_children
        if c.min_occurs >= 1 and not c.in_choice
    }
    return names


def run_f1(ctx: Context) -> Iterator[Candidate]:
    shapes = JsonShapes(ctx)
    graph = ctx.graph
    for definition in graph.definitions():
        if definition.key.kind == "flag":
            continue
        ctx.stats.checked("F1 definitions")
        flags, kids = expected_members(graph, definition)
        if definition.key.kind == "field" and not flags:
            continue  # a simple field is a scalar, not an object: no members to compare
        objs = shapes.for_definition(definition)
        if not objs:
            ctx.stats.notes.append(
                f"F1: no JSON object for {ctx.names.definition_key(definition)}"
            )
            continue
        ctx.stats.checked("F1 object shapes")
        ctx.stats.checked("F1 memberships", len(flags) + len(kids))
        have: set[str] = set()
        for node, _ptr in objs:
            have |= set(node.get("properties", {}))
        base = ctx.names.definition_key(definition)
        object_pointers = [p for _n, p in shapes.variants(objs) or objs]
        yield from _members_missing(ctx, definition, base, flags, kids, have, object_pointers)
        if definition.key.kind == "assembly":
            yield from _members_extra(ctx, definition, base, flags | kids, have, objs)
        yield from _required_lost(ctx, definition, base, shapes, objs)


def _members_missing(
    ctx: Context,
    definition: Definition,
    base: str,
    flags: set[str],
    kids: set[str],
    have: set[str],
    pointers: list[str],
) -> Iterator[Candidate]:
    slots = {f.effective_name: f for f in definition.flags}
    for member in sorted((flags | kids) - have):
        what = "flag" if member in flags else "child"
        sources = [
            ctx.definition_source(definition, f"Metaschema {what} {member}")
            if what == "child"
            else _flag_source(ctx, definition, slots[member]),
            ctx.json_source(pointers, "JSON Schema object"),
        ]
        yield Candidate(
            key=f"F1.member-missing-in-json:{base}/{member}",
            rule="member-missing-in-json",
            default_class="disagreement",
            summary=(
                f"The Metaschema defines {what} '{member}' of '{definition.key.name}', "
                f"but the JSON Schema object has no '{member}' member."
            ),
            subjects=[ctx.definition_subject(definition)],
            sources=sources,
        )


def _flag_source(ctx: Context, definition: Definition, slot: Any) -> Source:
    """The line of a flag declaration inside its definition: a ``flag ref`` or an inline
    ``define-flag``. The index keeps no line for a ``flag ref``, so the definition's own lines
    are searched; if nothing is found, the definition's line is cited."""
    loc = definition.key.location
    if slot.inline is not None:
        inline = slot.inline.location
        return ctx.metaschema_source(
            inline.source_file, inline.line, f"Metaschema flag {slot.effective_name}"
        )
    lines = ctx.index.source_lines(loc.source_file)
    close = f"</define-{definition.key.kind}>"
    pattern = re.compile(rf"""<flag\b[^>]*\bref=["']{re.escape(slot.ref or "")}["']""")
    for number in range(loc.line, len(lines) + 1):
        text = lines[number - 1]
        if pattern.search(text):
            return ctx.metaschema_source(
                loc.source_file, number, f"Metaschema flag {slot.effective_name}"
            )
        if close in text:
            break
    return ctx.definition_source(definition, f"Metaschema flag {slot.effective_name}")


def _members_extra(
    ctx: Context,
    definition: Definition,
    base: str,
    expected: set[str],
    have: set[str],
    objs: list[Any],
) -> Iterator[Candidate]:
    for member in sorted(have - expected):
        pointers = [p for n, p in objs if member in n.get("properties", {})]
        yield Candidate(
            key=f"F1.member-not-in-metaschema:{base}/{member}",
            rule="member-not-in-metaschema",
            default_class="disagreement",
            summary=(
                f"The JSON Schema object for '{definition.key.name}' has a '{member}' member "
                "that the Metaschema definition does not produce."
            ),
            subjects=[ctx.definition_subject(definition)],
            sources=[
                ctx.definition_source(definition, "Metaschema definition"),
                ctx.json_source([f"{p}/properties/{pointer_token(member)}" for p in pointers],
                                "JSON Schema member"),
            ],
        )


def _required_lost(
    ctx: Context, definition: Definition, base: str, shapes: JsonShapes, objs: list[Any]
) -> Iterator[Candidate]:
    variants = shapes.variants(objs) or objs
    for member in sorted(required_members(ctx.graph, definition)):
        lacking = [
            p
            for node, p in variants
            if member in node.get("properties", {}) and member not in node.get("required", [])
        ]
        if not lacking:
            continue
        ctx.stats.checked("F1 required members lost")
        yield Candidate(
            key=f"F1.required-not-required-in-json:{base}/{member}",
            rule="required-not-required-in-json",
            default_class="disagreement",
            summary=(
                f"The Metaschema requires '{member}' of '{definition.key.name}', but the JSON "
                f"Schema does not list it as required in {len(lacking)} of its "
                f"{len(variants)} object variants."
            ),
            subjects=[ctx.definition_subject(definition)],
            sources=[
                ctx.definition_source(definition, "Metaschema definition"),
                ctx.json_source(lacking, "JSON Schema object variants", keep=("required",)),
            ],
        )


# ------------------------------------------------------------------------------------------
# F2: constraints against the model graph
# ------------------------------------------------------------------------------------------

_NAME_LITERALS: Final = re.compile(
    r"""@name\s*(?:=|eq)\s*(?:'([^']*)'|"([^"]*)"|\(([^)]*)\))"""
)
_LITERAL: Final = re.compile(r"""'([^']*)'|"([^"]*)\"""")
_NAMESPACE: Final = re.compile(r"""has-(?:oscal-)?namespace\s*\(\s*['"]([^'"]*)['"]""")
_SIMPLE_NAME: Final = re.compile(r"^[A-Za-z][\w-]*$")
_LINK_TYPES: Final = frozenset({"uri", "uri-reference"})
_INDEX_KEY_TYPES: Final = frozenset({"uuid", "token"})
_ELEMENT_NAME_STEPS: Final = frozenset({"prop", "part"})


def unique_constraints(ctx: Context) -> list[tuple[Definition, Constraint]]:
    """Every constraint once, with its declaring definition, in source order."""
    out: list[tuple[Definition, Constraint]] = []
    seen: set[tuple[str, int]] = set()
    for d in ctx.graph.definitions():
        for c in d.constraints:
            marker = (c.location.source_file, c.location.line)
            if marker not in seen:
                seen.add(marker)
                out.append((d, c))
    return out


def _walkable(constraint: Constraint) -> Iterator[PathAlternative]:
    for alt in constraint.alternatives:
        if alt.path is not None and not alt.cross_document:
            yield alt


def run_f2(ctx: Context) -> Iterator[Candidate]:
    pairs = unique_constraints(ctx)
    ctx.stats.checked("F2 constraints", len(pairs))
    closed_lists = ClosedLists(ctx, pairs)
    indexes: dict[str, list[tuple[Definition, Constraint]]] = defaultdict(list)
    for d, c in pairs:
        if c.type == "index" and c.attrs.get("name"):
            indexes[c.attrs["name"]].append((d, c))
    for d, c in pairs:
        yield from _target_rules(ctx, d, c)
        yield from closed_lists.excluded_names(d, c)
        yield from _cardinality_filter(ctx, d, c)
        yield from _reference_key(ctx, d, c, indexes)
        yield from _repeating_key_field(ctx, d, c)
    yield from _regex_anchoring(ctx, pairs)
    yield from _unreachable(ctx, pairs)
    yield from _missing_peer_uniqueness(ctx, pairs)


def _constraint_candidate(
    ctx: Context,
    rule: str,
    d: Definition,
    c: Constraint,
    summary: str,
    default_class: str,
    detail: str = "",
    witnesses: list[str] | None = None,
    extra_sources: list[Source] | None = None,
    extra_subjects: list[Constraint] | None = None,
) -> Candidate:
    suffix = f"/{detail}" if detail else ""
    return Candidate(
        key=f"F2.{rule}:{ctx.names.constraint_key(d, c)}{suffix}",
        rule=rule,
        default_class=default_class,
        summary=summary,
        subjects=[
            ctx.constraint_subject(c),
            *(ctx.constraint_subject(e) for e in extra_subjects or []),
        ],
        sources=[ctx.constraint_source(c, "Metaschema constraint"), *(extra_sources or [])],
        witnesses=witnesses or [],
    )


def _target_rules(ctx: Context, d: Definition, c: Constraint) -> Iterator[Candidate]:
    graph = ctx.graph
    for alt in _walkable(c):
        walked = walk(graph, d, alt)
        # The target selects nothing, or names a flag the node lacks.
        for step in walked.steps:
            if not step.before:
                break
            if step.text.startswith("@"):
                flag = step.text[1:]
                if flag != "*" and not any(flag in graph.flag_names(n) for n in step.before):
                    yield _constraint_candidate(
                        ctx,
                        "target-selects-nothing",
                        d,
                        c,
                        f"The target '{alt.raw}' ends in the flag step '{step.text}', "
                        f"which the selected nodes do not have.",
                        "defect",
                        detail=step.text,
                        witnesses=[step.text],
                    )
                break
            if step.after == () and step.text != "..":
                note = (
                    f" '{step.text}' is a flag of the context node, so the step may need '@'."
                    if any(step.text in graph.flag_names(n) for n in step.before)
                    else ""
                )
                yield _constraint_candidate(
                    ctx,
                    "target-selects-nothing",
                    d,
                    c,
                    f"The target '{alt.raw}' selects nothing: no node has a child "
                    f"'{step.text}'.{note}",
                    "defect",
                    detail=step.text,
                    witnesses=[step.text],
                )
                break
        # A predicate tests a flag the filtered nodes do not have.
        for cond in alt.conditions:
            nodes = nodes_for_condition(walked, d, cond)
            if not nodes:
                continue
            for flag in predicate_flags(cond.predicate):
                if not any(flag in graph.flag_names(n) for n in nodes):
                    names = sorted({n.key.name for n in nodes})
                    yield _constraint_candidate(
                        ctx,
                        "predicate-flag-absent",
                        d,
                        c,
                        f"The predicate on '{cond.step}' of '{alt.raw}' tests @{flag}, "
                        f"which {', '.join(names)} does not have.",
                        "defect",
                        detail=f"@{flag}",
                        witnesses=[f"@{flag}"],
                    )
        # A namespace test on nodes that have no ns flag.
        if alt.namespace:
            named = [after for step in walked.steps if (after := step.after) and step.text != ".."]
            nodes = list(named[-1]) if named else [d]
            if nodes and not any("ns" in graph.flag_names(n) for n in nodes):
                names = sorted({n.key.name for n in nodes})
                yield _constraint_candidate(
                    ctx,
                    "namespace-on-node-without-ns",
                    d,
                    c,
                    f"The target '{alt.raw}' tests the namespace of {', '.join(names)}, "
                    "which has no ns flag.",
                    "defect",
                )


def _cardinality_filter(ctx: Context, d: Definition, c: Constraint) -> Iterator[Candidate]:
    if c.type != "has-cardinality" or int(c.attrs.get("min-occurs", "0") or 0) < 1:
        return
    if any(cond.step in SELF_STEPS for alt in c.alternatives for cond in alt.conditions):
        yield _constraint_candidate(
            ctx,
            "cardinality-context-filter",
            d,
            c,
            f"The has-cardinality target '{c.target}' filters its own context node, so for a "
            f"'{d.key.name}' that fails the filter the minimum of "
            f"{c.attrs.get('min-occurs')} is still reported.",
            "defect",
        )


class ClosedLists:
    """Closed ``allowed-values`` lists on ``prop/@name`` and ``part/@name``, by parent."""

    def __init__(self, ctx: Context, pairs: list[tuple[Definition, Constraint]]) -> None:
        self.ctx = ctx
        # (parent definition key, element step) -> entries
        self.lists: dict[tuple[Any, str], list[dict[str, Any]]] = defaultdict(list)
        for d, c in pairs:
            if c.type != "allowed-values":
                continue
            for alt in _walkable(c):
                walked = walk(ctx.graph, d, alt)
                if len(walked.steps) < 2 or walked.steps[-1].text != "@name":
                    continue
                element = walked.steps[-2]
                if element.text not in _ELEMENT_NAME_STEPS:
                    continue
                entry = {
                    "constraint": c,
                    "values": {e.value for e in c.enums},
                    "closed": c.attrs.get("allow-other", "no") != "yes",
                    "ns": alt.namespace,
                    "always": not alt.conditions,
                }
                for parent in element.before:
                    self.lists[(parent.key, element.text)].append(entry)

    def excluded_names(self, d: Definition, c: Constraint) -> Iterator[Candidate]:
        for alt in _walkable(c):
            walked = walk(self.ctx.graph, d, alt)
            for cond in alt.conditions:
                step = next(
                    (s for s in walked.steps if any(cond is x for x in s.conditions)), None
                )
                if step is None or step.text not in _ELEMENT_NAME_STEPS:
                    continue
                namespace = alt.namespace if step is walked.steps[-1] or (
                    alt.namespace and step.text == "prop"
                ) else None
                ns_match = _NAMESPACE.search(cond.predicate)
                if ns_match:
                    namespace = ns_match.group(1)
                for literal in _literals(cond.predicate):
                    self.ctx.stats.checked("F2 literal comparisons")
                    verdict = self._verdict(step.before, step.text, namespace, literal)
                    if verdict is None:
                        continue
                    ids = verdict["ids"]
                    yield _constraint_candidate(
                        self.ctx,
                        "name-excluded-by-closed-list",
                        d,
                        c,
                        f"The target '{alt.raw}' selects {step.text} '{literal}', but the "
                        f"closed list(s) {', '.join(ids)} do not allow that name there, so a "
                        f"{step.text} named '{literal}' would be rejected.",
                        "defect",
                        detail=f"{step.text}:{literal}",
                        witnesses=[literal],
                        extra_sources=[
                            self.ctx.constraint_source(e, "Closed list that excludes the name")
                            for e in verdict["constraints"]
                        ],
                        # The closed lists are subjects too: a reader of a list sees that it
                        # blocks a name another constraint uses.
                        extra_subjects=list(verdict["constraints"]),
                    )

    def _verdict(
        self, parents: tuple[Definition, ...], element: str, namespace: str | None, literal: str
    ) -> dict[str, Any] | None:
        if not parents:
            return None
        ids: set[str] = set()
        constraints: dict[tuple[str, int], Constraint] = {}
        for parent in parents:
            entries = [
                e
                for e in self.lists.get((parent.key, element), [])
                if e["ns"] is None or namespace is None or e["ns"] == namespace
            ]
            if not entries:
                return None
            union: set[str] = set()
            for e in entries:
                union |= e["values"]
            if literal in union or not all(e["closed"] for e in entries):
                return None
            for e in entries:
                ids.add(e["constraint"].id or "?")
                loc = e["constraint"].location
                constraints[(loc.source_file, loc.line)] = e["constraint"]
        ordered = [constraints[k] for k in sorted(constraints)]
        return {"ids": sorted(ids), "constraints": ordered[:3]}


def _literals(predicate: str) -> list[str]:
    out: list[str] = []
    for match in _NAME_LITERALS.finditer(predicate):
        if match.group(1) is not None or match.group(2) is not None:
            out.append(match.group(1) if match.group(1) is not None else match.group(2))
        else:
            for lit in _LITERAL.finditer(match.group(3)):
                out.append(lit.group(1) if lit.group(1) is not None else lit.group(2))
    return list(dict.fromkeys(out))


def _key_field_patterns(ctx: Context, c: Constraint) -> list[str]:
    """The ``pattern`` attribute of each ``key-field`` of a constraint (empty if absent)."""
    lines = ctx.index.source_lines(c.location.source_file)
    block: list[str] = []
    for text in lines[c.location.line - 1 : c.location.line + 15]:
        block.append(text)
        if "</index-has-key>" in text or "</index>" in text:
            break
    out: list[str] = []
    for tag in re.findall(r"<key-field[^>]*>", "\n".join(block)):
        m = re.search(r'pattern="([^"]*)"', tag)
        out.append(m.group(1) if m else "")
    return out


def _reference_key(
    ctx: Context,
    d: Definition,
    c: Constraint,
    indexes: dict[str, list[tuple[Definition, Constraint]]],
) -> Iterator[Candidate]:
    if c.type != "index-has-key":
        return
    graph = ctx.graph
    alts = list(_walkable(c))
    if not alts:
        return
    refs = list(walk(graph, d, alts[0]).final)
    patterns = _key_field_patterns(ctx, c)
    for idx_def, idx in indexes.get(c.attrs.get("name", ""), [])[:1]:
        idx_alts = list(_walkable(idx))
        if not idx_alts:
            continue
        targets = list(walk(graph, idx_def, idx_alts[0]).final)
        for i, (key, idx_key) in enumerate(zip(c.key_fields, idx.key_fields, strict=False)):
            if not (key.startswith("@") and idx_key.startswith("@")):
                continue
            ctx.stats.checked("F2 reference keys")
            pattern = patterns[i] if i < len(patterns) else ""
            ref_types = {t for n in refs if (t := graph.flag_type(n, key[1:]))}
            idx_types = {t for n in targets if (t := graph.flag_type(n, idx_key[1:]))}
            if (
                ref_types
                and idx_types
                and ref_types <= _LINK_TYPES
                and idx_types <= _INDEX_KEY_TYPES
                and not pattern
            ):
                yield _constraint_candidate(
                    ctx,
                    "reference-key-cannot-equal-index-key",
                    d,
                    c,
                    f"The index-has-key '{c.id}' looks up {key} ({', '.join(sorted(ref_types))}) "
                    f"in the index '{idx.attrs.get('name')}', whose key {idx_key} is "
                    f"{', '.join(sorted(idx_types))}, and the key field has no pattern, so a "
                    "reference never equals a key.",
                    "defect",
                    detail=key,
                    extra_sources=[ctx.constraint_source(idx, "Index of the key")],
                )


def _repeating_key_field(ctx: Context, d: Definition, c: Constraint) -> Iterator[Candidate]:
    if c.type not in {"index", "index-has-key", "is-unique"}:
        return
    alts = list(_walkable(c))
    if not alts:
        return
    nodes = list(walk(ctx.graph, d, alts[0]).final)
    for key in c.key_fields:
        if not _SIMPLE_NAME.match(key):
            continue
        ctx.stats.checked("F2 key fields")
        repeats = [
            child
            for n in nodes
            for child in n.model_children
            if ctx.graph.xml_name(child) == key and _repeats(child)
        ]
        if repeats:
            yield _constraint_candidate(
                ctx,
                "key-field-repeats",
                d,
                c,
                f"The key field '{key}' of '{c.id or c.type}' selects a child that may occur "
                "more than once in each target node, and the constraint does not say which "
                "occurrence is the key.",
                "ambiguity",
                detail=key,
            )


def _repeats(child: ModelChild) -> bool:
    return child.max_occurs == "unbounded" or (
        child.max_occurs.isdigit() and int(child.max_occurs) > 1
    )


def _regex_anchoring(
    ctx: Context, pairs: list[tuple[Definition, Constraint]]
) -> Iterator[Candidate]:
    regexes = [(d, c) for d, c in pairs if c.type == "matches" and c.attrs.get("regex")]
    ctx.stats.checked("F2 matches regexes", len(regexes))
    flags = {c.location: c.attrs["regex"].startswith("^") and c.attrs["regex"].endswith("$")
             for _d, c in regexes}
    if len(set(flags.values())) < 2:
        return
    anchored = sum(flags.values())
    yield Candidate(
        key=model_candidate_key("F2.regex-anchoring-differs", "complete"),
        rule="regex-anchoring-differs",
        default_class="ambiguity",
        summary=(
            f"Of {len(regexes)} matches regexes, {anchored} are written with ^ and $ and "
            f"{len(regexes) - anchored} are not. Read as a whole-value match (XSD, XPath) the "
            "anchors are redundant, and read as a search the unanchored ones match a part of "
            "the value. The Metaschema specification decides; it is not bundled."
        ),
        subjects=[ctx.constraint_subject(c) for _d, c in regexes],
        sources=[ctx.constraint_source(c, "matches regex") for _d, c in regexes],
        witnesses=[
            f"{'anchored' if flags[c.location] else 'unanchored'}: {c.attrs['regex']}"
            for _d, c in regexes
        ],
    )


def _unreachable(
    ctx: Context, pairs: list[tuple[Definition, Constraint]]
) -> Iterator[Candidate]:
    """Constraints on a global flag or field that no definition uses.

    An assembly that nothing uses may be a document root, so only flags and fields are checked.
    """
    used_flags = {
        f.ref for d in ctx.graph.definitions() for f in d.flags if f.ref is not None
    }
    used_fields = {
        child.ref
        for d in ctx.graph.definitions()
        for child in d.model_children
        if child.ref is not None and child.kind == "field"
    }
    for d, c in pairs:
        if d.parent is not None or d.key.kind == "assembly":
            continue
        used = used_flags if d.key.kind == "flag" else used_fields
        ctx.stats.checked("F2 constraints on global flags and fields")
        if d.key.name not in used:
            yield _constraint_candidate(
                ctx,
                "constraint-on-unreachable-definition",
                d,
                c,
                f"The {c.type} constraint is declared on the global {d.key.kind} "
                f"'{d.key.name}', which no definition uses, so it is never evaluated.",
                "ambiguity",
            )


def _missing_peer_uniqueness(
    ctx: Context, pairs: list[tuple[Definition, Constraint]]
) -> Iterator[Candidate]:
    groups: dict[tuple[str, tuple[str, ...]], set[Any]] = defaultdict(set)
    for d, c in pairs:
        if c.type == "is-unique" and _SIMPLE_NAME.match(c.target.strip()):
            groups[(c.target.strip(), c.key_fields)].add(d.key)
    for (target, keys), holders in sorted(groups.items()):
        ctx.stats.checked("F2 uniqueness groups")
        covered = set(holders) | {
            d.key
            for d, c in pairs
            if c.type == "index" and c.target.strip() == target and c.key_fields == keys
        }
        missing = [
            d
            for d in ctx.graph.definitions()
            if d.key.kind == "assembly"
            and d.key not in covered
            and any(
                ctx.graph.xml_name(child) == target and _repeats(child)
                for child in d.model_children
            )
        ]
        if len(holders) >= 3 and missing and len(holders) >= len(missing):
            for d in missing:
                loc = d.key.location
                yield Candidate(
                    key=(
                        f"F2.missing-peer-uniqueness:{ctx.names.definition_key(d)}"
                        f"/is-unique:{target}"
                    ),
                    rule="missing-peer-uniqueness",
                    default_class="ambiguity",
                    summary=(
                        f"'{d.key.name}' has a repeatable '{target}' child but no is-unique "
                        f"on '{target}' by {', '.join(keys)}, which {len(holders)} other "
                        "definitions with that child declare."
                    ),
                    subjects=[Subject(loc.source_file, loc.line)],
                    sources=[ctx.definition_source(d, "Metaschema definition")],
                )


# ------------------------------------------------------------------------------------------
# F3: date and date-time patterns against the calendar and the UTC offsets in use
# ------------------------------------------------------------------------------------------

_DATE_BASES: Final = {"xs:date": "date", "xs:dateTime": "dateTime"}
_PROBE_YEARS: Final = (1996, 1999, 1900, 2000, 2024, 2100)
_MAX_ACCEPTED_INVALID: Final = 12


def xsd_chain(ctx: Context, name: str) -> tuple[list[tuple[int, str]], str]:
    """The patterns of a datatype and of every datatype it derives from, and the built-in base."""
    patterns: list[tuple[int, str]] = []
    current = ctx.xsd_types.get(name)
    base = ""
    while current is not None:
        patterns.extend(current.patterns)
        base = current.base
        current = ctx.xsd_types.get(base)
    return patterns, base


def _offset_valid(offset: str) -> bool:
    """XSD 1.0 allows a time zone from -14:00 to +14:00."""
    if offset in {"", "Z"}:
        return True
    hours, minutes = int(offset[1:3]), int(offset[4:6])
    return minutes < 60 and (hours < 14 or (hours == 14 and minutes == 0))


@dataclass(slots=True)
class DateSource:
    """A pattern source for one date-like datatype: JSON Schema or XSD."""

    schema: str  # "json-schema" or "xsd"
    accepts: Any  # callable(str) -> bool
    pattern_source: Source
    kind: str  # "date" or "dateTime"
    suffix: str  # "" or "Z": what makes a value of the datatype that needs no zone, or one that does


def _date_value(year: str, month: str, day: str, kind: str, zone: str) -> str:
    time = "T00:00:00" if kind == "dateTime" else ""
    return f"{year}-{month}-{day}{time}{zone}"


def run_f3(ctx: Context) -> Iterator[Candidate]:
    cache: dict[tuple[str, str, str], dict[str, Any]] = {}
    for name in sorted(ctx.xsd_types):
        patterns, base = xsd_chain(ctx, name)
        kind = _DATE_BASES.get(base)
        if kind is None:
            continue
        subject = Subject(DATATYPES_FILE, ctx.xsd_types[name].line)
        for source in _date_sources(ctx, name, patterns, kind):
            ctx.stats.checked("F3 pattern sources")
            probe = _date_value("2024", "01", "15", kind, "")
            zone = "" if source.accepts(probe) else "Z"
            cache_key = (source.schema, kind, "|".join(p for _l, p in patterns) + zone
                         + source.pattern_source.quote.__repr__())
            result = cache.get(cache_key)
            if result is None:
                result = _date_results(source, kind, zone)
                cache[cache_key] = result
            yield from _date_candidates(ctx, name, subject, source, kind, zone, result)


def _date_sources(
    ctx: Context, name: str, patterns: list[tuple[int, str]], kind: str
) -> Iterator[DateSource]:
    xsd = ctx.xsd_types[name]
    compiled = [regex_compile_xsd(p) for _l, p in patterns]
    own_line = xsd.patterns[0][0] if xsd.patterns else xsd.line

    def xsd_accepts(value: str) -> bool:
        if not all(rx.fullmatch(value) for rx in compiled):
            return False
        return _xsd_base_valid(value, kind)

    yield DateSource(
        "xsd",
        xsd_accepts,
        ctx.metaschema_source(DATATYPES_FILE, own_line, "XSD pattern"),
        kind,
        "",
    )
    node = ctx.json_defs.get(name)
    if isinstance(node, dict) and isinstance(node.get("pattern"), str):
        pattern = node["pattern"]
        translated = oracles.ecma_to_regex(pattern)
        if translated.unsupported:
            ctx.stats.notes.append(f"F3: {name} JSON pattern uses {translated.unsupported}")
        yield DateSource(
            "json-schema",
            lambda value, p=pattern: oracles.ecma_search(p, value),
            ctx.json_source([f"#/definitions/{pointer_token(name)}"], "JSON Schema pattern"),
            kind,
            "",
        )


def regex_compile_xsd(pattern: str) -> Any:
    import regex  # noqa: PLC0415

    return regex.compile(pattern)


def _xsd_base_valid(value: str, kind: str) -> bool:
    """Value space of xs:date and xs:dateTime for the lexical forms these patterns allow."""
    match = re.fullmatch(
        r"(-?\d{4,})-(\d\d)-(\d\d)(?:T(\d\d):(\d\d):(\d\d)(?:\.\d+)?)?(Z|[+-]\d\d:\d\d)?", value
    )
    if match is None:
        return False
    year, month, day = match.group(1), match.group(2), match.group(3)
    if kind == "dateTime" and match.group(4) is None:
        return False
    if not (len(year) == 4 and oracles.is_valid_date(year, month, day)):
        return False
    if match.group(4) is not None:
        hour, minute, second = int(match.group(4)), int(match.group(5)), int(match.group(6))
        if hour == 24:
            if minute or second:
                return False
        elif hour > 23 or minute > 59 or second > 59:
            return False
    return _offset_valid(match.group(7) or "")


def _date_results(source: DateSource, kind: str, zone: str) -> dict[str, Any]:
    accepts = source.accepts

    def value(year: str, month: str, day: str) -> str:
        return _date_value(year, month, day, kind, zone)

    accepted_years: list[int] = []
    for number in range(1, 10000):
        y = f"{number:04d}"
        if accepts(value(y, "01", "01")) or accepts(value(y, "12", "31")):
            accepted_years.append(number)
    low = min(accepted_years) if accepted_years else None
    high = max(accepted_years) if accepted_years else None

    # accepts-invalid: a value that is not a valid date in any year format, whatever the year.
    invalid_by_year: dict[str, str] = {}
    grid = [(f"{m:02d}", f"{d:02d}") for m in range(14) for d in range(33)]
    for year in oracles.YEARS_2_TO_4[:100]:
        for m, d in grid:
            if accepts(value(year, m, d)) and not oracles.is_valid_date(year, m, d):
                invalid_by_year.setdefault(year, value(year, m, d))
                if (m, d) == ("02", "29"):
                    invalid_by_year[year] = value(year, m, d)
    for year in oracles.YEARS_2_TO_4[100:]:
        for m, d in (("01", "01"), ("02", "29")):
            if accepts(value(year, m, d)):
                invalid_by_year.setdefault(year, value(year, m, d))
    for probe in _PROBE_YEARS:
        y = f"{probe:04d}"
        for m, d in grid:
            if accepts(value(y, m, d)) and not oracles.is_valid_date(y, m, d):
                invalid_by_year.setdefault(y, value(y, m, d))

    # rejects-valid: inside the 4-digit year range the pattern itself accepts, and outside it.
    inside: list[str] = []
    outside: list[str] = []
    if low is not None and high is not None:
        for number in range(low, high + 1):
            for y, m, d in oracles.valid_dates_of_year(number):
                if not accepts(value(y, m, d)):
                    inside.append(value(y, m, d))
        if low > 1 and not accepts(value(f"{low - 1:04d}", "12", "31")):
            outside.append(value(f"{low - 1:04d}", "12", "31"))
        if high < 9999 and not accepts(value(f"{high + 1:04d}", "01", "01")):
            outside.append(value(f"{high + 1:04d}", "01", "01"))

    rejected_offsets: list[str] = []
    for entry in oracles.utc_offsets():
        probe_value = _date_value("2024", "01", "15", kind, entry.offset)
        if _offset_valid(entry.offset) and not accepts(probe_value):
            rejected_offsets.append(entry.offset)

    midnight_24 = None
    if kind == "dateTime":
        candidate = f"2024-01-15T24:00:00{zone}"
        if not accepts(candidate):
            midnight_24 = candidate
    return {
        "range": (low, high),
        "accepts-invalid": sorted(invalid_by_year.values()),
        "rejects-valid-inside": sorted(inside),
        "rejects-valid-outside": outside,
        "offsets": sorted(rejected_offsets),
        "24:00:00": midnight_24,
    }


def _date_candidates(
    ctx: Context,
    name: str,
    subject: Subject,
    source: DateSource,
    kind: str,
    zone: str,
    result: dict[str, Any],
) -> Iterator[Candidate]:
    schema = source.schema
    where = "the JSON Schema pattern" if schema == "json-schema" else "the XSD patterns"
    low, high = result["range"]
    sources = [source.pattern_source]

    def make(rule: str, tail: str, default_class: str, summary: str, witnesses: list[str]):
        return Candidate(
            key=datatype_candidate_key(f"F3.{rule}", name, schema, *([tail] if tail else [])),
            rule=rule,
            default_class=default_class,
            summary=summary,
            subjects=[subject],
            sources=sources,
            witnesses=witnesses,
        )

    if result["accepts-invalid"]:
        yield make(
            "date-accepts-invalid",
            "",
            "defect",
            f"{name}: {where} accepts values that are not a valid date in any year format, "
            f"for example {result['accepts-invalid'][0]}.",
            result["accepts-invalid"][:_MAX_ACCEPTED_INVALID],
        )
    if result["rejects-valid-inside"]:
        yield make(
            "date-rejects-valid",
            "in-range",
            "defect",
            f"{name}: {where} rejects {len(result['rejects-valid-inside'])} valid dates inside "
            f"the years {low} to {high} that it accepts otherwise, for example "
            f"{result['rejects-valid-inside'][0]}.",
            result["rejects-valid-inside"],
        )
    if result["rejects-valid-outside"]:
        yield make(
            "date-rejects-valid",
            "out-of-range",
            "restriction",
            f"{name}: {where} accepts only the years {low} to {high}, so valid dates outside "
            f"them, such as {result['rejects-valid-outside'][0]}, are rejected.",
            result["rejects-valid-outside"],
        )
    if result["offsets"]:
        yield make(
            "utc-offset-rejected",
            "",
            "defect",
            f"{name}: {where} rejects {len(result['offsets'])} UTC offsets in use, "
            f"for example {result['offsets'][0]}.",
            result["offsets"],
        )
    if result["24:00:00"]:
        yield make(
            "time-24-rejected",
            "",
            "restriction",
            f"{name}: {where} rejects the time 24:00:00, which XSD and ISO 8601 allow.",
            [result["24:00:00"]],
        )


# ------------------------------------------------------------------------------------------
# F4: sample values that the XSD and the JSON Schema of one datatype answer differently
# ------------------------------------------------------------------------------------------


def _json_types(ctx: Context, name: str, seen: set[str] | None = None) -> set[str]:
    """The JSON ``type`` values a datatype definition has, through ``$ref`` and ``allOf``."""
    seen = seen or set()
    if name in seen:
        return set()
    seen.add(name)
    node = ctx.json_defs.get(name, {})
    types: set[str] = set()

    def collect(n: Any) -> None:
        if not isinstance(n, dict):
            return
        if isinstance(n.get("type"), str):
            types.add(n["type"])
        ref = n.get("$ref", "")
        if ref.startswith("#/definitions/"):
            types.update(_json_types(ctx, ref.removeprefix("#/definitions/"), seen))
        for keyword in ("allOf", "anyOf", "oneOf"):
            for branch in n.get(keyword, []):
                collect(branch)

    collect(node)
    return types


def _json_validator_class() -> Any:
    """The server's JSON Schema validator class, with ECMA-262 pattern semantics (#80)."""
    import jsonschema  # noqa: PLC0415
    from jsonschema.exceptions import ValidationError  # noqa: PLC0415

    from mcp_server_for_oscal.tools.validate_oscal_content import (  # noqa: PLC0415
        _build_safe_validator,
    )

    def ecma_pattern(validator: Any, patrn: str, instance: Any, _schema: Any) -> Iterator[Any]:
        if validator.is_type(instance, "string") and not oracles.ecma_search(patrn, instance):
            yield ValidationError(f"{instance!r} does not match {patrn!r}")

    return jsonschema.validators.extend(_build_safe_validator(), {"pattern": ecma_pattern})


def _lexical_to_json(value: str, kind: str) -> Any:
    """The JSON value a converter would produce from an XSD-valid lexical value."""
    from decimal import Decimal  # noqa: PLC0415

    if kind == "boolean":
        return value.strip() in {"true", "1"}
    number = Decimal(value.strip())
    if number == number.to_integral_value():
        return int(number)
    return float(number)


def _json_literal(value: str) -> Any:
    """A JSON number or boolean written as ``value``, else ``None`` (it is not one)."""
    from decimal import Decimal, InvalidOperation  # noqa: PLC0415

    if value in {"true", "false"}:
        return value == "true"
    if re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?([eE][+-]?\d+)?", value):
        try:
            number = Decimal(value)
        except InvalidOperation:
            return None
        return int(number) if number == number.to_integral_value() else float(number)
    return None


def _value_key(value: Any) -> tuple[str, Any]:
    """Equality in the JSON value space: a boolean never equals a number."""
    return ("boolean", value) if isinstance(value, bool) else ("number", float(value))


def run_f4(ctx: Context) -> Iterator[Candidate]:
    import xmlschema  # noqa: PLC0415

    rewritten, unsupported = oracles.rewrite_xsd_white_space(ctx.xsd_text)
    ctx.stats.notes.extend(f"F4: {u}" for u in unsupported)
    schema = xmlschema.XMLSchema(rewritten)
    validator_class = _json_validator_class()
    values = oracles.sample_values()
    shared = sorted(n for n in ctx.xsd_types if n in ctx.json_defs)
    only_xsd = sorted(n for n in ctx.xsd_types if n not in ctx.json_defs)
    ctx.stats.notes.append(
        f"F4: {len(shared)} datatypes in both schemas; only in the XSD: {', '.join(only_xsd)}"
    )
    for name in shared:
        ctx.stats.checked("F4 datatypes")
        ctx.stats.checked("F4 sample values", len(values))
        xsd_type = schema.types.get(name)
        if xsd_type is None:
            ctx.stats.notes.append(f"F4: xmlschema has no type {name}")
            continue
        for node in _json_pattern_nodes(ctx.json_defs[name], ctx):
            translated = oracles.ecma_to_regex(node)
            if translated.unsupported:
                ctx.stats.notes.append(f"F4: {name} JSON pattern uses {translated.unsupported}")
        ref = {"$ref": f"#/definitions/{name}", "definitions": ctx.json_defs}
        json_valid = validator_class(ref)
        types = _json_types(ctx, name)
        _patterns, base = xsd_chain(ctx, name)
        typed = "string" not in types and bool(types)
        kind = "boolean" if base == "xs:boolean" else "number"
        xsd_rejects: list[str] = []
        json_rejects: list[str] = []
        xsd_ok = {v: xsd_type.is_valid(v) for v in values}
        if not typed:
            for v in values:
                accepted_json = json_valid.is_valid(v)
                if xsd_ok[v] and not accepted_json:
                    json_rejects.append(v)
                elif accepted_json and not xsd_ok[v]:
                    xsd_rejects.append(v)
        else:
            accepted_values = set()
            for v in values:
                if xsd_ok[v]:
                    converted = _lexical_to_json(v, kind)
                    accepted_values.add(_value_key(converted))
                    if not json_valid.is_valid(converted):
                        json_rejects.append(v)
            for v in values:
                if xsd_ok[v]:
                    continue
                literal = _json_literal(v)
                if literal is None or _value_key(literal) in accepted_values:
                    continue
                if json_valid.is_valid(literal):
                    xsd_rejects.append(v)
        yield from _value_candidates(ctx, name, "xsd-rejects", xsd_rejects)
        yield from _value_candidates(ctx, name, "json-rejects", json_rejects)


def _json_pattern_nodes(node: Any, ctx: Context) -> list[str]:
    """Every ``pattern`` of a definition, through ``$ref`` and ``allOf``."""
    out: list[str] = []
    if isinstance(node, dict):
        if isinstance(node.get("pattern"), str):
            out.append(node["pattern"])
        ref = node.get("$ref", "")
        if ref.startswith("#/definitions/"):
            out.extend(_json_pattern_nodes(ctx.json_defs.get(ref.removeprefix("#/definitions/")), ctx))
        for keyword in ("allOf", "anyOf", "oneOf"):
            for branch in node.get(keyword, []):
                out.extend(_json_pattern_nodes(branch, ctx))
    return out


def _value_candidates(
    ctx: Context, name: str, direction: str, witnesses: list[str]
) -> Iterator[Candidate]:
    if not witnesses:
        return
    xsd = ctx.xsd_types[name]
    line = xsd.patterns[0][0] if xsd.patterns else xsd.line
    who = (
        "The XSD rejects and the JSON Schema accepts"
        if direction == "xsd-rejects"
        else "The XSD accepts and the JSON Schema rejects"
    )
    yield Candidate(
        key=datatype_candidate_key("F4.value-disagreement", name, direction),
        rule="value-disagreement",
        default_class="disagreement",
        summary=(
            f"{who} {len(witnesses)} of the sample values of {name}, for example "
            f"{json.dumps(sorted(witnesses)[0])}."
        ),
        subjects=[Subject(DATATYPES_FILE, xsd.line)],
        sources=[
            ctx.metaschema_source(DATATYPES_FILE, line, "XSD datatype"),
            ctx.json_source([f"#/definitions/{pointer_token(name)}"], "JSON Schema datatype"),
        ],
        witnesses=sorted(witnesses),
    )
