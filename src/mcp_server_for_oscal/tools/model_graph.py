"""The model graph of one Metaschema scope: definitions by key, and child name resolution.

Shared by the NIST finding detectors in ``bin/nist_findings`` (path walker and rules) and by
``json_schema_index``, which maps definitions to JSON Schema objects at runtime. This module has
no import-time side effects.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcp_server_for_oscal.tools.metaschema_index import (
        Definition,
        DefinitionKey,
        ModelChild,
        ModelScope,
    )


class Graph:
    """The model graph of one scope, with name resolution shared by the walker and the rules."""

    def __init__(self, scope: ModelScope) -> None:
        self.scope = scope
        self.by_key: dict[DefinitionKey, Definition] = {}
        for name in scope.definition_names():
            for d in scope.definitions(name):
                self.by_key.setdefault(d.key, d)

    def definitions(self) -> list[Definition]:
        """Every definition once, in (module, line) order."""
        return sorted(
            self.by_key.values(),
            key=lambda d: (d.key.module, d.key.location.source_file, d.key.location.line),
        )

    def child_definitions(self, child: ModelChild) -> list[Definition]:
        """The definitions a model child stands for."""
        if child.inline is not None:
            found = self.by_key.get(child.inline)
            return [found] if found is not None else []
        return list(self.scope.global_definition(child.kind, child.ref or ""))

    def xml_name(self, child: ModelChild) -> str:
        """The element name of a child: the use-name of the referenced definition, else its name."""
        if child.ref and child.effective_name == child.ref:
            for d in self.scope.global_definition(child.kind, child.ref):
                if d.use_name:
                    return d.use_name
        return child.effective_name

    @staticmethod
    def flag_names(definition: Definition) -> set[str]:
        return {f.effective_name for f in definition.flags}

    def flag_type(self, definition: Definition, name: str) -> str | None:
        """The ``as-type`` of a flag, ``string`` when none is declared, ``None`` if unknown."""
        for f in definition.flags:
            if f.effective_name != name:
                continue
            if f.inline is not None and f.inline in self.by_key:
                return self.by_key[f.inline].as_type or "string"
            for g in self.scope.global_definition("flag", f.ref or ""):
                return g.as_type or "string"
        return None

    def children(self, nodes: list[Definition], name: str) -> list[Definition]:
        out: list[Definition] = []
        for d in nodes:
            for c in d.model_children:
                if name == "*" or self.xml_name(c) == name:
                    out.extend(self.child_definitions(c))
        return out

    def descendants(self, nodes: list[Definition]) -> list[Definition]:
        seen: set[DefinitionKey] = set()
        stack = list(nodes)
        out: list[Definition] = []
        while stack:
            d = stack.pop()
            for c in d.model_children:
                for cd in self.child_definitions(c):
                    if cd.key not in seen:
                        seen.add(cd.key)
                        out.append(cd)
                        stack.append(cd)
        return out
