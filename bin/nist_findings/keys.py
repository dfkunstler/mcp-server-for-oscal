"""Candidate model, keys, quotes and digests of the NIST source finding detectors (#65).

A candidate has a readable key that is stable across releases (design decision 4), subjects (the
items it attaches to in tool results, by bundle-relative file and line), and sources (the
evidence it cites, by file and line or by file and JSON pointers, each with an exact quote).
Keys contain no line numbers, and the content digest leaves out file names and lines, so a line
shift changes neither.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable

    from bin.nist_findings.walker import Graph
    from mcp_server_for_oscal.tools.metaschema_index import Constraint, Definition

CLASSES: Final = ("disagreement", "defect", "restriction", "ambiguity")

JSON_SCHEMA_FILE: Final = "oscal_complete_schema.json"
DATATYPES_FILE: Final = "metaschema-datatypes.xsd"

_SHORT_NAME: Final = re.compile(r"<short-name>\s*([^<\s]+)\s*</short-name>")


@dataclass(frozen=True, slots=True)
class Subject:
    """An item a candidate attaches to: a definition, a constraint, or an XSD datatype."""

    file: str
    line: int

    def as_dict(self) -> dict[str, Any]:
        return {"source-file": self.file, "line": self.line}


@dataclass(frozen=True, slots=True)
class Source:
    """Evidence a candidate cites: a line of a Metaschema or XSD file, or JSON Schema pointers."""

    file: str
    role: str
    quote: Any  # str for a line, dict for a shallow JSON projection
    line: int | None = None
    pointers: tuple[str, ...] = ()
    kept_in_full: tuple[str, ...] = ()  # members of a JSON quote that are not elided

    def as_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"source-file": self.file, "role": self.role}
        if self.line is not None:
            out["line"] = self.line
        if self.pointers:
            out["pointers"] = list(self.pointers)
        if self.kept_in_full:
            out["kept-in-full"] = list(self.kept_in_full)
        out["quote"] = self.quote
        return out


@dataclass(slots=True)
class Candidate:
    key: str
    rule: str
    default_class: str
    summary: str
    subjects: list[Subject]
    sources: list[Source]
    witnesses: list[str] = field(default_factory=list)

    @property
    def family(self) -> str:
        return self.key.split(".", 1)[0]

    def content(self) -> dict[str, Any]:
        """What the digest covers: key, rule output and quotes. No file names, no lines."""
        return {
            "key": self.key,
            "default-class": self.default_class,
            "summary": self.summary,
            "witnesses": self.witnesses,
            "quotes": [s.quote for s in self.sources],
            "pointers": [list(s.pointers) for s in self.sources],
        }

    def digest(self) -> str:
        return hashlib.sha256(canonical_json(self.content()).encode("utf-8")).hexdigest()

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "rule": self.rule,
            "default-class": self.default_class,
            "summary": self.summary,
            "witnesses": self.witnesses,
            "subjects": [s.as_dict() for s in self.subjects],
            "sources": [s.as_dict() for s in self.sources],
            "digest": self.digest(),
        }


def canonical_json(value: Any) -> str:
    """Deterministic JSON: sorted keys, no extra white space, non-ASCII escaped."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


# ------------------------------------------------------------------------------------------
# Keys
# ------------------------------------------------------------------------------------------


class Names:
    """Module short names, definition paths and constraint ordinals, for keys."""

    def __init__(self, graph: Graph, source_lines: Any) -> None:
        self.graph = graph
        self._lines = source_lines
        self._short: dict[str, str] = {}

    def short(self, module: str) -> str:
        found = self._short.get(module)
        if found is None:
            text = "".join(self._lines(module))
            match = _SHORT_NAME.search(text)
            found = match.group(1) if match else module.removesuffix("_metaschema.xml")
            self._short[module] = found
        return found

    def definition_path(self, definition: Definition) -> str:
        chain: list[str] = []
        current: Definition | None = definition
        while current is not None:
            chain.append(f"{current.key.kind}:{current.key.name}")
            current = self.graph.by_key.get(current.parent) if current.parent else None
        return "/".join(reversed(chain))

    def definition_key(self, definition: Definition) -> str:
        return f"{self.short(definition.key.module)}/{self.definition_path(definition)}"

    def constraint_key(self, definition: Definition, constraint: Constraint) -> str:
        """``<definition key>/<type>:<id or ->#<ordinal>``; the ordinal counts constraints of
        the same type and id on the definition, in document order."""
        same = [
            c
            for c in definition.constraints
            if c.type == constraint.type and c.id == constraint.id
        ]
        ordinal = next(i for i, c in enumerate(same) if c.location == constraint.location)
        return (
            f"{self.definition_key(definition)}/{constraint.type}:{constraint.id or '-'}#{ordinal}"
        )


def datatype_candidate_key(family_rule: str, datatype: str, *parts: str) -> str:
    return f"{family_rule}:datatype:{datatype}" + "".join(f"/{p}" for p in parts)


def model_candidate_key(family_rule: str, model: str) -> str:
    return f"{family_rule}:model:{model}"


# ------------------------------------------------------------------------------------------
# Quotes
# ------------------------------------------------------------------------------------------


def line_quote(lines: Collection[str], line: int) -> str:
    """The text of one 1-based line, without its line end and surrounding white space."""
    return list(lines)[line - 1].strip()


def project(value: Any, keep: Iterable[str] = ()) -> Any:
    """Shallow projection of a JSON value (design decision 8).

    The members of an object are kept in file order. A scalar member is kept. A nested object
    or array becomes ``{...}`` or ``[...]``, unless its key is in ``keep``, which keeps it in
    full. An array at the top is projected item by item in the same way.
    """
    keep_set = frozenset(keep)
    if isinstance(value, dict):
        return {
            k: v if (not isinstance(v, dict | list) or k in keep_set) else _elide(v)
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [v if not isinstance(v, dict | list) else _elide(v) for v in value]
    return value


def _elide(value: Any) -> str:
    return "{...}" if isinstance(value, dict) else "[...]"


def resolve_pointer(document: Any, pointer: str) -> Any:
    """Resolve a ``#/a/b/0`` pointer in a parsed JSON document. Raises ``KeyError`` if absent."""
    if not pointer.startswith("#/"):
        raise KeyError(pointer)
    node = document
    for raw in pointer[2:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        node = node[int(token)] if isinstance(node, list) else node[token]
    return node


def pointer_token(name: str) -> str:
    """Escape one object key for use in a JSON pointer."""
    return name.replace("~", "~0").replace("/", "~1")
