"""Mapping of Metaschema definitions to the objects of the complete JSON Schema (#79).

The code here was written for the NIST source finding detectors (#65, ``bin/nist_findings``),
which import it, so one implementation serves the detectors and the runtime tools. It handles
``$ref``, ``anyOf``, ``oneOf``, ``allOf``, arrays of ``items`` and ``group-as`` names.

``JsonSchemaIndex`` is the runtime index of tier A.2: the JSON Schema object of a definition
with the names of its members, and the datatypes with their ``format`` keywords. The schema is
the bundled, hash-verified ``oscal_complete_schema.json``. A result names it by file name and
JSON pointer, never by path.

This module has no import-time side effects.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from mcp_server_for_oscal.tools.metaschema_index import MetaschemaIndex, get_index
from mcp_server_for_oscal.tools.model_graph import Graph

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from mcp_server_for_oscal.tools.metaschema_index import Definition, ModelChild

JSON_SCHEMA_FILE: Final = "oscal_complete_schema.json"
SCHEMA_PATH: Final = Path(__file__).resolve().parent.parent / "oscal_schemas" / JSON_SCHEMA_FILE

JsonNode = tuple[dict[str, Any], str]  # (node, pointer)

_SHORT_NAME: Final = re.compile(r"<short-name>\s*([^<\s]+)\s*</short-name>")


def module_short_name(module: str, lines: Iterable[str]) -> str:
    """The ``short-name`` of a Metaschema module, else its file name without the suffix.

    ``lines`` are the lines of the module. The complete JSON Schema names a definition
    ``oscal-complete-<short-name>:<definition>``.
    """
    match = _SHORT_NAME.search("".join(lines))
    return match.group(1) if match else module.removesuffix("_metaschema.xml")


def pointer_token(name: str) -> str:
    """Escape one object key for use in a JSON pointer."""
    return name.replace("~", "~0").replace("/", "~1")


def resolve_pointer(document: Any, pointer: str) -> Any:
    """Resolve a ``#/a/b/0`` pointer in a parsed JSON document. Raises ``KeyError`` if absent."""
    if not pointer.startswith("#/"):
        raise KeyError(pointer)
    node = document
    for raw in pointer[2:].split("/"):
        token = raw.replace("~1", "/").replace("~0", "~")
        node = node[int(token)] if isinstance(node, list) else node[token]
    return node


def project(value: Any, keep: Iterable[str] = ()) -> Any:
    """Shallow projection of a JSON value (#65, design decision 8).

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


def json_child_name(graph: Graph, child: ModelChild) -> str:
    """The JSON member a model child becomes: its group-as name, else its element name."""
    if child.group_as:
        return child.group_as
    return graph.xml_name(child)


class JsonShapes:
    """The object shapes of the complete JSON Schema, found from Metaschema definitions.

    ``json_defs`` is the ``definitions`` object of the schema. ``short_name`` maps a module file
    name to its ``short-name`` (see ``module_short_name``).
    """

    def __init__(
        self,
        graph: Graph,
        json_defs: Mapping[str, Any],
        short_name: Callable[[str], str],
    ) -> None:
        self.graph = graph
        self.json_defs = json_defs
        self.short_name = short_name
        self._cache: dict[Any, list[JsonNode]] = {}

    def deref(self, node: Any, pointer: str) -> tuple[Any, str]:
        seen = 0
        while isinstance(node, dict) and "$ref" in node and seen < 20:
            ref = node["$ref"]
            name = ref.removeprefix("#/definitions/")
            if not ref.startswith("#/definitions/") or name not in self.json_defs:
                break
            node, pointer = self.json_defs[name], f"#/definitions/{pointer_token(name)}"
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
            name = f"oscal-complete-{self.short_name(key.module)}:{key.name}"
            node = self.json_defs.get(name)
            if node is not None:
                found = self.objects(node, f"#/definitions/{pointer_token(name)}")
        elif definition.parent is not None:
            parent = self.graph.by_key.get(definition.parent)
            if parent is not None:
                found = self._from_parent(parent, definition)
        self._cache[key] = found
        return found

    def _from_parent(self, parent: Definition, definition: Definition) -> list[JsonNode]:
        slot = next((c for c in parent.model_children if c.inline == definition.key), None)
        if slot is None:
            return []
        member = json_child_name(self.graph, slot)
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


# ------------------------------------------------------------------------------------------
# Runtime index (tier A.2)
# ------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class JsonObject:
    """One object shape of a definition in the JSON Schema.

    ``pointers`` are the places that hold this same shape (a profile ``merge`` repeats the
    ``combine`` object in each ``anyOf`` branch). ``members`` are the names under
    ``properties``. ``quote`` is the shallow projection of the object at the first pointer.
    """

    pointers: tuple[str, ...]
    members: tuple[str, ...]
    quote: dict[str, Any]


@dataclass(frozen=True, slots=True)
class JsonDatatype:
    """One datatype of the JSON Schema (``#/definitions/<name>``), with its ``format`` values.

    ``formats`` holds a ``(pointer, value)`` pair for each ``format`` keyword in the definition,
    including those nested in ``allOf``.
    """

    name: str
    pointer: str
    quote: dict[str, Any]
    formats: tuple[tuple[str, str], ...]


class JsonSchemaIndex:
    """The complete JSON Schema, read once, with the mapping from Metaschema definitions."""

    def __init__(self, schema: dict[str, Any], metaschema: MetaschemaIndex) -> None:
        self.schema = schema
        self.json_defs: dict[str, Any] = schema["definitions"]
        self._metaschema = metaschema
        self._graph = Graph(metaschema.all_modules())
        self._short: dict[str, str] = {}
        self._shapes = JsonShapes(self._graph, self.json_defs, self._short_name)

    def _short_name(self, module: str) -> str:
        found = self._short.get(module)
        if found is None:
            found = module_short_name(module, self._metaschema.source_lines(module))
            self._short[module] = found
        return found

    @classmethod
    def load(cls, path: Path = SCHEMA_PATH, metaschema: MetaschemaIndex | None = None) -> JsonSchemaIndex:
        schema = json.loads(path.read_text(encoding="utf-8"))
        return cls(schema, metaschema or get_index())

    def objects_for(self, definition: Definition) -> list[JsonObject]:
        """The object shapes of a definition, or ``[]`` when it has none (a flag, for example).

        Shapes with the same projection are one item with several pointers.
        """
        found = self._shapes.for_definition(definition)
        leaves = self._shapes.variants(found) or found
        grouped: dict[str, list[tuple[dict[str, Any], str]]] = {}
        for node, pointer in leaves:
            grouped.setdefault(json.dumps(project(node), sort_keys=False), []).append(
                (node, pointer)
            )
        return [
            JsonObject(
                pointers=tuple(p for _, p in group),
                members=tuple(group[0][0].get("properties", {})),
                quote=project(group[0][0]),
            )
            for group in grouped.values()
        ]

    def datatype(self, name: str) -> JsonDatatype | None:
        """The JSON Schema definition of a datatype by its XSD name, such as ``URIDatatype``."""
        node = self.json_defs.get(name)
        if not isinstance(node, dict) or name.startswith("oscal-complete-"):
            return None
        pointer = f"#/definitions/{pointer_token(name)}"
        return JsonDatatype(name, pointer, project(node), tuple(_formats(node, pointer)))

    def quote_at(self, pointer: str) -> Any:
        """The shallow projection of the value at ``pointer``. Raises ``KeyError`` if absent."""
        return project(resolve_pointer(self.schema, pointer))

    def formats(self) -> dict[str, tuple[str, ...]]:
        """Every ``format`` value of the schema with the pointers that declare it."""
        found: dict[str, list[str]] = {}
        for pointer, value in _formats(self.schema, "#"):
            found.setdefault(value, []).append(pointer)
        return {value: tuple(pointers) for value, pointers in sorted(found.items())}


def _formats(node: Any, pointer: str) -> Iterable[tuple[str, str]]:
    """``(pointer, value)`` for each string ``format`` keyword under ``node``."""
    if isinstance(node, dict):
        fmt = node.get("format")
        if isinstance(fmt, str):
            yield pointer, fmt
        for key, value in node.items():
            yield from _formats(value, f"{pointer}/{pointer_token(key)}")
    elif isinstance(node, list):
        for i, value in enumerate(node):
            yield from _formats(value, f"{pointer}/{i}")


_index: JsonSchemaIndex | None = None
_lock = threading.Lock()


def get_json_schema_index() -> JsonSchemaIndex:
    """The process-wide index, loaded on first use (thread-safe)."""
    global _index  # noqa: PLW0603
    index = _index
    if index is None:
        with _lock:
            index = _index
            if index is None:
                index = JsonSchemaIndex.load()
                _index = index
    return index
