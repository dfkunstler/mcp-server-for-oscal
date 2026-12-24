"""Fixed oracles of the NIST source finding detectors (#65).

Everything here is deterministic and offline: a calendar (``datetime.date``), the committed UTC
offset table, the committed sample values, and the two pattern layers of design decision 13:

* ECMA-262 with the ``u`` flag for JSON Schema patterns (``^``, ``$``, ``.``, ``\\s``, ``\\S``,
  ``\\d``, ``\\w``), evaluated with the ``regex`` module after translation;
* XSD ``\\s`` and ``\\S`` rewritten to mean only space, tab, line feed and carriage return, in an
  in-memory copy of the datatypes XSD for ``xmlschema``. The bundled file is never changed.
"""

from __future__ import annotations

import datetime
import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Final

import regex

DATA_DIR: Final = Path(__file__).resolve().parents[2] / "data" / "nist_findings"
SAMPLE_VALUES_FILE: Final = DATA_DIR / "sample_values.json"
UTC_OFFSETS_FILE: Final = DATA_DIR / "utc_offsets.json"

# ------------------------------------------------------------------------------------------
# Calendar oracle
# ------------------------------------------------------------------------------------------

YEARS_2_TO_4 = [f"{y:02d}" for y in range(100)] + [f"{y:03d}" for y in range(1000)]


def is_valid_date(year: str, month: str, day: str) -> bool:
    """True when ``year-month-day`` is a date of the proleptic Gregorian calendar.

    Only a 4-digit year is a valid lexical year (xs:date, RFC 3339), so a 2 or 3-digit year is
    never valid, whatever the month and day.
    """
    if len(year) != 4 or int(year) < 1:
        return False
    try:
        datetime.date(int(year), int(month), int(day))
    except ValueError:
        return False
    return True


def valid_dates_of_year(year: int) -> list[tuple[str, str, str]]:
    """Every valid (year, month, day) of a year as zero-padded strings, in calendar order."""
    out: list[tuple[str, str, str]] = []
    day = datetime.date(year, 1, 1)
    while day.year == year:
        out.append((f"{year:04d}", f"{day.month:02d}", f"{day.day:02d}"))
        day += datetime.timedelta(days=1)
    return out


# ------------------------------------------------------------------------------------------
# UTC offsets in use: committed table, zone and period per offset
# ------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class UtcOffset:
    offset: str  # "+13:45"
    zone: str  # IANA zone
    period: str  # when the offset was or is in use
    last_year: int | None = None  # last year a zone used it; None while it is in use


@lru_cache(maxsize=1)
def utc_offsets() -> tuple[UtcOffset, ...]:
    data = json.loads(UTC_OFFSETS_FILE.read_text(encoding="utf-8"))
    return tuple(
        UtcOffset(row["offset"], row["zone"], row["period"], row.get("last-year"))
        for row in data["offsets"]
    )


# ------------------------------------------------------------------------------------------
# Committed sample values
# ------------------------------------------------------------------------------------------


@lru_cache(maxsize=1)
def sample_values() -> tuple[str, ...]:
    data = json.loads(SAMPLE_VALUES_FILE.read_text(encoding="utf-8"))
    out: list[str] = []
    for group in ("generic", "family"):
        out.extend(data[group])
    return tuple(out)


# ------------------------------------------------------------------------------------------
# JSON Schema patterns as ECMA-262 (u flag)
# ------------------------------------------------------------------------------------------

# WhiteSpace and LineTerminator of ECMA-262: TAB, VT, FF, SP, NBSP, ZWNBSP and the Zs category
# (U+1680, U+2000 to U+200A, U+202F, U+205F, U+3000), plus LF, CR, LS, PS. It includes U+FEFF
# and excludes U+0085, unlike the Unicode-wide \s of Python's regex engines.
ECMA_SPACE_CLASS: Final = (
    "\\t\\n\\x0b\\x0c\\r \\u00a0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000\\ufeff"
)
ECMA_LINE_TERMINATORS: Final = "\\n\\r\\u2028\\u2029"

_OUTSIDE: Final = {
    "^": "\\A",
    "$": "\\Z",
    ".": f"[^{ECMA_LINE_TERMINATORS}]",
    "\\s": f"[{ECMA_SPACE_CLASS}]",
    "\\S": f"[^{ECMA_SPACE_CLASS}]",
    "\\d": "[0-9]",
    "\\D": "[^0-9]",
    "\\w": "[A-Za-z0-9_]",
    "\\W": "[^A-Za-z0-9_]",
}
_INSIDE: Final = {"\\s": ECMA_SPACE_CLASS, "\\d": "0-9", "\\w": "A-Za-z0-9_"}
_UNSUPPORTED_ESCAPES: Final = frozenset("bBkK")


@dataclass(frozen=True, slots=True)
class Translated:
    """A translated pattern, or the constructs the layer does not handle."""

    pattern: str
    unsupported: tuple[str, ...]


def ecma_to_regex(pattern: str) -> Translated:
    """Translate an ECMA-262 pattern (``u`` flag) to the ``regex`` module's syntax.

    Handles ``^``, ``$``, ``.``, ``\\s``, ``\\S``, ``\\d``, ``\\D``, ``\\w`` and ``\\W``. A
    construct with a different meaning that this layer does not translate (a negated class
    shorthand inside a class, word boundaries, back references, lookbehind) is returned in
    ``unsupported``, so the caller reports it instead of trusting the result.
    """
    out: list[str] = []
    unsupported: list[str] = []
    in_class = False
    i = 0
    while i < len(pattern):
        ch = pattern[i]
        if ch == "\\" and i + 1 < len(pattern):
            esc = pattern[i : i + 2]
            i += 2
            if esc[1] in _UNSUPPORTED_ESCAPES or (esc[1].isdigit() and esc[1] != "0"):
                unsupported.append(esc)
                out.append(esc)
            elif in_class:
                if esc in _INSIDE:
                    out.append(_INSIDE[esc])
                elif esc in {"\\S", "\\D", "\\W"}:
                    unsupported.append(f"{esc} in a character class")
                    out.append(esc)
                else:
                    out.append(esc)
            else:
                out.append(_OUTSIDE.get(esc, esc))
            continue
        if in_class:
            if ch == "]":
                in_class = False
            out.append(ch)
        elif ch == "[":
            in_class = True
            out.append(ch)
            if pattern[i + 1 : i + 2] == "^":
                out.append("^")
                i += 1
        elif pattern.startswith("(?<", i) and pattern[i + 3 : i + 4] in {"=", "!"}:
            unsupported.append("lookbehind")
            out.append(ch)
        else:
            out.append(_OUTSIDE.get(ch, ch))
        i += 1
    return Translated("".join(out), tuple(unsupported))


def ecma_search(pattern: str, value: str) -> bool:
    """True when the ECMA-262 pattern (no ``m`` flag) matches somewhere in ``value``."""
    return _compiled(pattern).search(value) is not None


@lru_cache(maxsize=256)
def _compiled(pattern: str) -> Any:
    return regex.compile(ecma_to_regex(pattern).pattern)


# ------------------------------------------------------------------------------------------
# XSD patterns
# ------------------------------------------------------------------------------------------

XSD_SPACE_CLASS: Final = "[ &#x9;&#xA;&#xD;]"
XSD_NON_SPACE_CLASS: Final = "[^ &#x9;&#xA;&#xD;]"
_XSD_PATTERN_ATTR: Final = re.compile(r'(<(?:\w+:)?pattern\s+value=")([^"]*)(")')


def rewrite_xsd_white_space(xsd_text: str) -> tuple[str, list[str]]:
    """Return a copy of the XSD with ``\\s`` and ``\\S`` written as explicit classes.

    XSD defines ``\\s`` as space, tab, line feed and carriage return only; ``xmlschema`` maps it
    to the Unicode-wide class of Python. The class is written with character references, because a
    literal tab or line feed in an attribute value is normalized to a space. A ``\\s`` or ``\\S``
    inside a character class cannot be rewritten this way and is returned as unsupported.
    """
    unsupported: list[str] = []

    def fix(match: re.Match[str]) -> str:
        value = match.group(2)
        out: list[str] = []
        in_class = False
        i = 0
        while i < len(value):
            ch = value[i]
            if ch == "\\" and i + 1 < len(value):
                esc = value[i : i + 2]
                i += 2
                if esc in {"\\s", "\\S"} and in_class:
                    unsupported.append(f"{esc} in a character class: {value}")
                    out.append(esc)
                elif esc == "\\s":
                    out.append(XSD_SPACE_CLASS)
                elif esc == "\\S":
                    out.append(XSD_NON_SPACE_CLASS)
                else:
                    out.append(esc)
                continue
            if ch == "[":
                in_class = True
            elif ch == "]":
                in_class = False
            out.append(ch)
            i += 1
        return f"{match.group(1)}{''.join(out)}{match.group(3)}"

    return _XSD_PATTERN_ATTR.sub(fix, xsd_text), unsupported
