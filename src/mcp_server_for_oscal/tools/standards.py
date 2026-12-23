"""Standards that the bundled NIST sources name or declare (#79, tier B).

A constant table maps the name of a standard, as the Metaschema modules, the datatypes XSD and
the JSON Schema write it, and the JSON Schema ``format`` values, to the standard's name and URL.
The server never quotes a standard. It gives the name and the URL, and the quote of the NIST
text that reaches the standard.

``tests/tools/test_standards.py`` scans the bundled sources and fails when a source names a
standard or uses a ``format`` value that this table lacks, so a NIST update cannot leave it
stale.

This module has no import-time side effects and imports only the standard library.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True, slots=True)
class Standard:
    """A standard: its name, its URL, and how source text writes its name."""

    id: str
    name: str
    url: str
    written: re.Pattern[str]


def _rfc(number: int) -> Standard:
    # "RFC3986", "RFC 3986" and the "rfc3986" of a URL, but not "RFC39861"
    return Standard(
        id=f"rfc{number}",
        name=f"RFC {number}",
        url=f"https://www.rfc-editor.org/rfc/rfc{number}.html",
        written=re.compile(rf"(?<![A-Za-z0-9])rfc[ ]?{number}(?![0-9])", re.IGNORECASE),
    )


STANDARDS: Final[tuple[Standard, ...]] = (
    _rfc(2045),
    _rfc(2673),
    _rfc(3339),
    _rfc(3513),
    _rfc(3986),
    _rfc(4122),
    _rfc(4648),
    _rfc(5322),
    _rfc(5829),
    _rfc(6531),
    _rfc(6596),
    _rfc(6838),
    _rfc(6931),
    Standard(
        id="iso3166",
        name="ISO 3166",
        url="https://www.iso.org/iso-3166-country-codes.html",
        written=re.compile(r"ISO 3166"),
    ),
    Standard(
        id="xml-schema-2",
        name="W3C XML Schema Part 2: Datatypes",
        url="https://www.w3.org/TR/xmlschema11-2/",
        written=re.compile(r"xmlschema11-2|XML Schema Part 2", re.IGNORECASE),
    ),
)

# The standard that a JSON Schema ``format`` value (draft-07, section 7.3) reaches.
FORMAT_STANDARDS: Final[dict[str, str]] = {
    "date-time": "rfc3339",
    "email": "rfc5322",
    "uri": "rfc3986",
    "uri-reference": "rfc3986",
}


def standard_named(standard_id: str) -> Standard | None:
    """The table entry with this id."""
    return next((s for s in STANDARDS if s.id == standard_id), None)


def standards_in(text: str) -> list[Standard]:
    """The standards whose name ``text`` writes, in the order of the table."""
    return [s for s in STANDARDS if s.written.search(text)]


def standard_for_format(value: str) -> Standard | None:
    """The standard that a JSON Schema ``format`` value reaches, or ``None`` if unknown."""
    standard_id = FORMAT_STANDARDS.get(value)
    return standard_named(standard_id) if standard_id else None


@dataclass(frozen=True, slots=True)
class UnbundledSource:
    """A source that a finding needs and the server does not bundle."""

    name: str
    url: str


# Finding rule family (the key up to the first colon) -> the source it needs. A person adds an
# entry when a reviewed finding says that a source the server lacks decides it.
UNBUNDLED_SOURCES: Final[dict[str, UnbundledSource]] = {
    "F2.regex-anchoring-differs": UnbundledSource(
        name="Metaschema specification",
        url="https://framework.metaschema.dev/specification/",
    ),
}


def unbundled_source_for(finding_key: str) -> UnbundledSource | None:
    """The unbundled source that the finding with this key needs, if any."""
    return UNBUNDLED_SOURCES.get(finding_key.split(":", 1)[0])
