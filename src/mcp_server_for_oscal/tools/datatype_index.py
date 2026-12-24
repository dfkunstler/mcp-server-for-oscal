"""Index of the bundled Metaschema datatypes XSD (#66).

Reads ``oscal_datatypes/metaschema-datatypes.xsd``, the file of the ``usnistgov/metaschema``
commit that the OSCAL release pins (``bin/update_oscal_specifications.py``). Each
``xs:simpleType`` becomes a ``Datatype`` with its description, base type, and patterns.

A datatype is found by its XSD name (``TokenDatatype``) or by the Metaschema ``as-type``
name a definition uses (``token``): both reduce to the same key, case-insensitive, without
``-`` and without the ``Datatype`` suffix.
"""

from __future__ import annotations

import re
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from mcp_server_for_oscal.tools import safe_xml
from mcp_server_for_oscal.tools.provenance import DATATYPES_DIR, bundle_provenance
from mcp_server_for_oscal.tools.specification_index import (
    SpecificationLoadError,
    read_bounded,
)

if TYPE_CHECKING:
    from pathlib import Path

DATATYPES_FILE: Final = "metaschema-datatypes.xsd"
_SUFFIX: Final = "datatype"


def datatype_key(name: str) -> str:
    """The lookup key of a datatype name: ``TokenDatatype`` and ``token`` give ``token``."""
    key = re.sub(r"[-_\s]", "", name).casefold()
    return key[: -len(_SUFFIX)] if key.endswith(_SUFFIX) and key != _SUFFIX else key


@dataclass(frozen=True)
class Pattern:
    """One ``xs:pattern``: its value, its documentation, and the line of the element."""

    value: str
    description: str
    line: int = 0


@dataclass(frozen=True)
class Datatype:
    """One ``xs:simpleType`` of the datatypes XSD."""

    name: str
    description: str
    base: str
    patterns: tuple[Pattern, ...]
    member_types: tuple[str, ...]
    line: int
    description_line: int | None = None  # line of the first documentation element, if any
    base_line: int | None = None  # line of the xs:restriction element that names the base


def _documentation(element: safe_xml.Element) -> str:
    annotation = element.first("annotation")
    if annotation is None:
        return ""
    return " ".join(d.text() for d in annotation.elements("documentation"))


def _documentation_line(element: safe_xml.Element) -> int | None:
    annotation = element.first("annotation")
    if annotation is None:
        return None
    documentation = annotation.first("documentation")
    return documentation.line if documentation is not None else None


def parse_datatypes(data: bytes) -> tuple[Datatype, ...]:
    """Return every named ``xs:simpleType`` of an XSD, in document order."""
    root = safe_xml.parse(data)
    found: list[Datatype] = []
    for simple in root.elements("simpleType"):
        name = simple.attrs.get("name")
        if not name:
            continue
        base = ""
        base_line: int | None = None
        patterns: list[Pattern] = []
        members: tuple[str, ...] = ()
        restriction = simple.first("restriction")
        if restriction is not None:
            base = restriction.attrs.get("base", "")
            base_line = restriction.line if base else None
            patterns = [
                Pattern(p.attrs.get("value", ""), _documentation(p), p.line)
                for p in restriction.elements("pattern")
            ]
        union = simple.first("union")
        if union is not None:
            members = tuple(union.attrs.get("memberTypes", "").split())
        found.append(
            Datatype(
                name,
                _documentation(simple),
                base,
                tuple(patterns),
                members,
                simple.line,
                _documentation_line(simple),
                base_line,
            )
        )
    return tuple(found)


class DatatypeIndex:
    """The datatypes of the bundled XSD, by lookup key."""

    def __init__(self, datatypes: tuple[Datatype, ...], lines: tuple[str, ...]) -> None:
        self._datatypes = datatypes
        self._lines = lines

    @classmethod
    def load(cls, root: Path, allowlist: frozenset[str]) -> DatatypeIndex:
        data = read_bounded(root, DATATYPES_FILE, allowlist, "datatypes")
        try:
            datatypes = parse_datatypes(data)
            lines = tuple(data.decode("utf-8").splitlines(keepends=True))
        except (safe_xml.XmlRefused, UnicodeDecodeError) as err:
            raise SpecificationLoadError(f"The bundled {DATATYPES_FILE} is unreadable") from err
        return cls(datatypes, lines)

    def find(self, name: str) -> tuple[Datatype, ...]:
        """Datatypes whose XSD name or ``as-type`` name has the key of ``name``."""
        key = datatype_key(name)
        return tuple(d for d in self._datatypes if datatype_key(d.name) == key)

    def names(self) -> tuple[str, ...]:
        return tuple(d.name for d in self._datatypes)

    def source_lines(self) -> tuple[str, ...]:
        return self._lines


_index: DatatypeIndex | None = None
_lock = threading.Lock()


def get_datatype_index() -> DatatypeIndex:
    """Return the process-wide ``DatatypeIndex``, loading it on first use (thread-safe)."""
    global _index  # noqa: PLW0603
    idx = _index
    if idx is None:
        with _lock:
            idx = _index
            if idx is None:
                bundle = bundle_provenance(DATATYPES_DIR)
                if bundle is None:
                    raise SpecificationLoadError("The bundled datatypes XSD has no provenance")
                idx = DatatypeIndex.load(DATATYPES_DIR, frozenset(bundle.files))
                _index = idx
    return idx
