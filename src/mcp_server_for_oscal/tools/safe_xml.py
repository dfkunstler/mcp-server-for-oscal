"""Safe, minimal XML reader for the bundled NIST specification and datatype files (#66).

``parse`` builds a small element tree with ``pyexpat``. It refuses any document type
declaration, so no entity (internal or external) is ever declared or expanded, and it
caps nesting depth. Comments and processing instructions are dropped. Each element keeps
its namespace-free local name, its attributes, its children (elements and text, in order),
and the line where it starts.

This module imports only the standard library, so ``bin/`` scripts can use it too.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final
from xml.parsers import expat

if TYPE_CHECKING:
    from collections.abc import Iterator

MAX_DEPTH: Final = 64
_NS_SEP: Final = " "


class XmlRefused(ValueError):  # noqa: N818 - a refusal, named for what the caller sees
    """The document is not well-formed, declares a DTD, or nests too deeply."""


@dataclass
class Element:
    """One XML element: local name, namespace, attributes, children, and start line."""

    name: str
    namespace: str
    attrs: dict[str, str]
    line: int
    children: list[Element | str] = field(default_factory=list)

    def elements(self, name: str | None = None) -> Iterator[Element]:
        """Yield the child elements, limited to ``name`` when given."""
        for child in self.children:
            if isinstance(child, Element) and (name is None or child.name == name):
                yield child

    def first(self, name: str) -> Element | None:
        """Return the first child element named ``name``, or None."""
        return next(self.elements(name), None)

    def descendants(self, name: str) -> Iterator[Element]:
        """Yield every descendant element named ``name``, in document order."""
        for child in self.elements():
            if child.name == name:
                yield child
            yield from child.descendants(name)

    def text(self) -> str:
        """Return all text of the element and its descendants, whitespace collapsed."""
        return " ".join(_raw_text(self).split())


def _raw_text(element: Element) -> str:
    return "".join(c if isinstance(c, str) else _raw_text(c) for c in element.children)


def _split(qname: str) -> tuple[str, str]:
    namespace, sep, local = qname.rpartition(_NS_SEP)
    return (local, namespace) if sep else (qname, "")


def parse(data: bytes) -> Element:
    """Parse ``data`` and return the root element.

    Raises:
        XmlRefused: The document is not well-formed, has a document type declaration, or
            nests deeper than ``MAX_DEPTH``.
    """
    parser = expat.ParserCreate(namespace_separator=_NS_SEP)
    parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    stack: list[Element] = []
    root: list[Element] = []

    def doctype(*_args: object) -> None:
        raise XmlRefused("a document type declaration is not allowed")

    def start(qname: str, attrs: dict[str, str]) -> None:
        if len(stack) >= MAX_DEPTH:
            raise XmlRefused(f"elements nest deeper than {MAX_DEPTH} levels")
        local, namespace = _split(qname)
        element = Element(
            local, namespace, {_split(k)[0]: v for k, v in attrs.items()}, parser.CurrentLineNumber
        )
        if stack:
            stack[-1].children.append(element)
        else:
            root.append(element)
        stack.append(element)

    def end(_qname: str) -> None:
        stack.pop()

    def chars(text: str) -> None:
        if stack:
            children = stack[-1].children
            if children and isinstance(children[-1], str):
                children[-1] += text
            else:
                children.append(text)

    parser.StartDoctypeDeclHandler = doctype
    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.CharacterDataHandler = chars
    try:
        parser.Parse(data, True)
    except expat.ExpatError as err:
        raise XmlRefused(f"not well-formed XML ({expat.errors.messages[err.code]})") from err
    if not root:
        raise XmlRefused("no root element")
    return root[0]
