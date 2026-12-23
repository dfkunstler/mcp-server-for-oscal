"""F3: date and date-time datatype patterns (JSON Schema and XSD) vs an independent oracle."""
import calendar
import datetime
import json
import re
import sys
import zoneinfo
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, "/tmp/claude-1000/s/058977572149/scratchpad/blind")
from mcp_server_for_oscal.tools import safe_xml  # noqa: E402

PKG = Path("/home/dfk/workplace/mcp-server-for-oscal/src/mcp_server_for_oscal")
OUT = Path("/tmp/claude-1000/s/058977572149/scratchpad/blind")

KINDS = {  # datatype name -> (has time, tz required)
    "DateDatatype": (False, False),
    "DateWithTimezoneDatatype": (False, True),
    "DateTimeDatatype": (True, False),
    "DateTimeWithTimezoneDatatype": (True, True),
}

# ------------------------------------------------------------------ collect patterns
sources = []  # (source label, datatype name, [patterns], base chain kind, anchored?)
for p in sorted((PKG / "oscal_schemas").glob("*_schema.json")):
    defs = json.loads(p.read_text())["definitions"]
    for name, d in defs.items():
        if name in KINDS:
            pats = []
            node = d
            pats.append(node.get("pattern"))
            sources.append(("json:" + p.name, name, [x for x in pats if x], None))
xsd_files = sorted((PKG / "oscal_schemas").glob("*_schema.xsd")) + [PKG / "oscal_datatypes" / "metaschema-datatypes.xsd"]
for p in xsd_files:
    root = safe_xml.parse(p.read_bytes())
    types = {}
    for st in root.descendants("simpleType"):
        nm = st.attrs.get("name")
        r = st.first("restriction")
        if nm and r is not None:
            types[nm] = (r.attrs.get("base", ""), [x.attrs.get("value") for x in r.elements("pattern")])
    for nm in KINDS:
        if nm not in types:
            continue
        pats = []
        cur = nm
        base = None
        seen = 0
        while cur in types and seen < 10:
            b, ps = types[cur]
            pats.append(ps)
            cur = b.split(":")[-1]
            seen += 1
        base = cur  # date or dateTime
        # each level's patterns are ORed; levels are ANDed
        sources.append(("xsd:" + p.name, nm, pats, base))


# ------------------------------------------------------------------ oracle
def leap(y):
    return y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)


TZ_RX = r"(Z|[+-]\d{2}:\d{2})"


def tz_ok(tz):
    if tz == "Z":
        return True
    sign, hh, mm = tz[0], int(tz[1:3]), int(tz[4:6])
    return mm <= 59 and (hh < 14 or (hh == 14 and mm == 0))


def date_ok(y, mo, d):
    if not (1 <= mo <= 12):
        return False
    try:
        ndays = calendar.monthrange(2000 if leap(y) else 2001, mo)[1]
    except ValueError:
        return False
    return 1 <= d <= ndays


def oracle(s, has_time, tz_required):
    """XSD 1.0 lexical and value rules for xs:date/xs:dateTime, plus the timezone requirement."""
    if has_time:
        m = re.fullmatch(r"(-?)(\d{4,})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(\.\d+)?" + TZ_RX + "?", s)
    else:
        m = re.fullmatch(r"(-?)(\d{4,})-(\d{2})-(\d{2})" + TZ_RX + "?", s)
    if not m:
        return False
    ys = m.group(2)
    if len(ys) > 4 and ys[0] == "0":
        return False
    y = int(ys)
    if y == 0:
        return False  # XSD 1.0: year 0000 not allowed
    if m.group(1):
        y = -y + 1  # proleptic: -0001 is 2 BCE... leap rule on astronomical year
    if not date_ok(y, int(m.group(3)), int(m.group(4))):
        return False
    tz = m.group(m.lastindex) if m.lastindex and m.group(m.lastindex) and m.group(m.lastindex)[0] in "Z+-" else None
    if has_time:
        hh, mi, ss = int(m.group(5)), int(m.group(6)), int(m.group(7))
        frac = m.group(8) or ""
        if hh == 24:
            if mi or ss or frac.strip(".0"):
                return False
        elif hh > 23 or mi > 59 or ss > 59:
            return False
        tz = m.group(9)
    else:
        tz = m.group(5)
    if tz is not None and not tz_ok(tz):
        return False
    if tz_required and tz is None:
        return False
    return True


iana = set()
for z in zoneinfo.available_timezones():
    tzi = zoneinfo.ZoneInfo(z)
    for y in range(2000, 2027):
        for mth in (1, 4, 7, 10):
            o = datetime.datetime(y, mth, 15, 12, tzinfo=tzi).utcoffset()
            iana.add(int(o.total_seconds() // 60))


def fmt_off(mins):
    sign = "-" if mins < 0 else "+"
    a = abs(mins)
    return f"{sign}{a // 60:02d}:{a % 60:02d}"


# ------------------------------------------------------------------ test corpus
def corpus(has_time, tz_required):
    cases = []  # (string, category)
    tdef = "T12:30:45" if has_time else ""
    tzdef = "Z"
    years = ["0001", "0999", "1000", "1582", "1899", "1900", "1904", "1996", "1999", "2000", "2004", "2023", "2024", "2100", "2400", "2800", "2999", "3000", "9999", "10000", "0000", "-0001", "19", "20", "199"]
    for y in years:
        for mo in range(0, 14):
            for d in (0, 1, 15, 28, 29, 30, 31, 32):
                s = f"{y}-{mo:02d}-{d:02d}{tdef}{tzdef}"
                yi = int(y) if re.fullmatch(r"\d{4,}", y) else None
                if not re.fullmatch(r"\d{4}", y):
                    cat = "year-format"
                elif yi < 1900 or yi > 2999:
                    cat = "year-range"
                elif mo == 2 and d == 29:
                    cat = "leap-day"
                else:
                    cat = "month-day-bounds"
                cases.append((s, cat))
    for yy in range(1600, 3201):
        cases.append((f"{yy:04d}-02-29{tdef}{tzdef}", "leap-day" if 1900 <= yy <= 2999 else "year-range"))
    # timezones
    base = f"2024-01-15{tdef}"
    cases.append((base, "timezone-absent"))
    for sign in "+-":
        for hh in range(0, 16):
            for mm in (0, 15, 30, 45, 59, 60):
                tz = f"{sign}{hh:02d}:{mm:02d}"
                cases.append((base + tz, "timezone-offset"))
    for off in sorted(iana):
        cases.append((base + fmt_off(off), "timezone-offset-in-use"))
    cases.append((base + "z", "timezone-format"))
    cases.append((base + "+0500", "timezone-format"))
    cases.append((base + "+05", "timezone-format"))
    if has_time:
        d0 = "2024-01-15T"
        for hh in (0, 23, 24):
            for mi in (0, 59, 60):
                for ss in (0, 59, 60):
                    cases.append((f"{d0}{hh:02d}:{mi:02d}:{ss:02d}Z", "time-of-day"))
        for frac in (".0", ".5", ".123456789", ".", ",5"):
            cases.append((f"{d0}12:00:00{frac}Z", "fractional-seconds"))
        cases.append((f"{d0}24:00:00.000Z", "time-of-day"))
        cases.append((f"{d0}12:00Z", "time-format"))
        cases.append(("2024-01-15 12:00:00Z", "time-format"))
    return cases


def accepts(src, pats, base, s, has_time):
    if src.startswith("json:"):
        return all(re.search(p, s) for p in pats)
    # XSD: patterns are implicitly anchored; levels ANDed, patterns in one level ORed
    for level in pats:
        if level and not any(re.fullmatch(p, s) for p in level):
            return False
    # base built-in type (xs:date / xs:dateTime) also applies, without the tz requirement
    return oracle(s, base == "dateTime", False)


findings = []
checked = defaultdict(int)
seen_patterns = {}
for src, name, pats, base in sources:
    has_time, tzreq = KINDS[name]
    key = json.dumps([src.split(":")[0], name, pats, base])
    if key in seen_patterns:
        seen_patterns[key].append(src)
        continue
    seen_patterns[key] = [src]
groups = defaultdict(lambda: defaultdict(list))
for key, srcs in seen_patterns.items():
    kind, name, pats, base = json.loads(key)
    has_time, tzreq = KINDS[name]
    src0 = srcs[0]
    for s, cat in corpus(has_time, tzreq):
        checked[f"{kind}:{name}"] += 1
        exp = oracle(s, has_time, tzreq)
        got = accepts(src0, pats, base, s, has_time)
        if exp != got:
            direction = "accepts-invalid" if got else "rejects-valid"
            if cat == "timezone-offset" and not got:
                # split XSD-valid offsets into in-use and not-in-use
                off = s[-6:]
                mins = (int(off[1:3]) * 60 + int(off[4:6])) * (-1 if off[0] == "-" else 1)
                cat = "timezone-offset-in-use" if mins in iana else "timezone-offset-unused"
            groups[(kind, name, tuple(srcs))][(direction, cat)].append(s)

EXPL = {
    ("rejects-valid", "year-range"): "rejects real dates whose year is outside 1900-2999",
    ("rejects-valid", "leap-day"): "rejects 29 February in leap years",
    ("accepts-invalid", "leap-day"): "accepts 29 February in non-leap years",
    ("accepts-invalid", "year-format"): "accepts values whose year is not four digits",
    ("rejects-valid", "year-format"): "rejects valid years with more than four digits or a sign",
    ("accepts-invalid", "month-day-bounds"): "accepts impossible month/day combinations",
    ("rejects-valid", "month-day-bounds"): "rejects valid month/day combinations",
    ("rejects-valid", "timezone-offset-in-use"): "rejects UTC offsets that IANA time zones have used since 2000",
    ("rejects-valid", "timezone-offset-unused"): "rejects XSD-valid UTC offsets that no current time zone uses",
    ("accepts-invalid", "timezone-offset"): "accepts out-of-range UTC offsets",
    ("rejects-valid", "time-of-day"): "rejects the XSD end-of-day time 24:00:00",
    ("accepts-invalid", "time-of-day"): "accepts impossible times of day",
    ("accepts-invalid", "timezone-absent"): "accepts a value without the required timezone",
    ("rejects-valid", "timezone-absent"): "rejects a value without a timezone although it is optional",
    ("accepts-invalid", "timezone-format"): "accepts a malformed timezone",
    ("accepts-invalid", "fractional-seconds"): "accepts malformed fractional seconds",
    ("rejects-valid", "fractional-seconds"): "rejects valid fractional seconds",
    ("accepts-invalid", "time-format"): "accepts a malformed time",
}
for (kind, name, srcs), cats in groups.items():
    for (direction, cat), ex in sorted(cats.items()):
        ex = list(dict.fromkeys(ex))
        if cat == "leap-day":
            ex = [f"{y}-02-29" for y in sorted({e[:4] for e in ex})]
        if cat.startswith("timezone-offset"):
            ex = sorted({e[len("2024-01-15T12:30:45"):] if "T" in e else e[len("2024-01-15"):] for e in ex})
        what = EXPL.get((direction, cat), f"{direction} in category {cat}")
        files = sorted({s.split(":", 1)[1] for s in srcs})
        f = {
            "family": "F3",
            "rule": f"date-pattern-{direction}-{cat}",
            "explanation": f"The {'JSON Schema' if kind == 'json' else 'XSD (pattern and built-in base type together)'} {name} {what}, e.g. {', '.join(ex[:4] if not cat.startswith(("timezone-offset-in", "leap")) else ex[:40])} ({len(ex)} of the test values).",
            "datatype": name,
            "files": files,
        }
        if kind == "json":
            f["schema"] = f"#/definitions/{name}"
        findings.append(f)

# Pattern text consistency between JSON and XSD for the same datatype
pat_text = defaultdict(dict)
for key, srcs in seen_patterns.items():
    kind, name, pats, base = json.loads(key)
    flat = pats if kind == "json" else pats[0]
    pat_text[name][kind] = [p.strip("^$") for p in flat]
for name, d in pat_text.items():
    if "json" in d and "xsd" in d and d["json"] != d["xsd"]:
        findings.append({"family": "F3", "rule": "date-pattern-json-xsd-differ", "explanation": f"The JSON Schema and XSD patterns for {name} differ beyond anchoring.", "datatype": name})
for name in KINDS:
    if name not in pat_text or "json" not in pat_text[name]:
        pass

(OUT / "f3.json").write_text(json.dumps(findings, indent=1))
print(dict(checked))
for key, srcs in seen_patterns.items():
    print("SOURCE", json.loads(key)[:2], srcs)
for f in findings:
    print(f["rule"], "|", f["datatype"], "|", f["explanation"][:260])
