"""F3 spike (dates): each date-like pattern, JSON Schema and XSD, against datetime.date as the oracle.

Domain: every year string of 2, 3 and 4 digits, months 00-13, days 00-32.
A difference counts as a defect only inside the 4-digit year range the pattern itself accepts.
XSD acceptance = pattern AND the xs:date/xs:dateTime base (approximated: year of 4+ digits, valid date).
"""

import datetime
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from mcp_server_for_oscal.tools.datatype_index import get_datatype_index

PKG = Path(sys.argv[1])
OUT = Path(sys.argv[2])
DEFS = json.loads((PKG / "oscal_schemas/oscal_complete_schema.json").read_text())["definitions"]
XSD_LINE = {}


def valid(y: str, m: str, d: str) -> bool:
    if len(y) != 4:
        return False
    try:
        datetime.date(int(y), int(m), int(d))
        return True
    except ValueError:
        return False


SUFFIX = {"DateDatatype": "", "DateWithTimezoneDatatype": "Z", "DateTimeDatatype": "T00:00:00",
          "DateTimeWithTimezoneDatatype": "T00:00:00Z"}

sources = []  # (source, locator, name, regex, xsd_base)
ix = get_datatype_index()
for name in SUFFIX:
    if name in DEFS and "pattern" in DEFS[name]:
        sources.append(("json-schema", f"#/definitions/{name}", name, re.compile(DEFS[name]["pattern"]), False))
    for dt in ix.find(name):
        for p in dt.patterns:
            sources.append(("datatypes-xsd", f"metaschema-datatypes.xsd#{name} (line {dt.line})", name,
                            re.compile(p.value), True))

years = [f"{y:02d}" for y in range(100)] + [f"{y:03d}" for y in range(1000)] + [f"{y:04d}" for y in range(10000)]
months = [f"{m:02d}" for m in range(14)]
days = [f"{d:02d}" for d in range(33)]

findings = []
for src, locator, name, rx, xsd in sources:
    sfx = SUFFIX[name]
    accepted_years = set()
    acc = []
    for y in years:
        for m in months:
            for d in days:
                v = f"{y}-{m}-{d}{sfx}"
                ok = bool(rx.fullmatch(v) if xsd else rx.search(v))
                if ok and xsd:
                    ok = valid(y, m, d)  # base type xs:date also applies
                if ok:
                    acc.append((y, m, d))
                    if len(y) == 4:
                        accepted_years.add(int(y))
    lo, hi = min(accepted_years), max(accepted_years)
    acc_set = set(acc)
    wrong_accept = [a for a in acc if not valid(*a)]
    wrong_reject = [(y, m, d) for y in years if len(y) == 4 and lo <= int(y) <= hi
                    for m in months for d in days if valid(y, m, d) and (y, m, d) not in acc_set]
    if wrong_accept or wrong_reject:
        findings.append({"family": "F3", "rule": "date-pattern-vs-calendar", "source": src, "schema": locator,
                         "datatype": name, "year-range": [lo, hi],
                         "accepts-invalid": [f"{y}-{m}-{d}{sfx}" for y, m, d in wrong_accept][:6],
                         "accepts-invalid-count": len(wrong_accept),
                         "rejects-valid": [f"{y}-{m}-{d}{sfx}" for y, m, d in wrong_reject][:6],
                         "rejects-valid-count": len(wrong_reject)})

OUT.write_text(json.dumps(findings, indent=1))
for f in findings:
    print(f["source"], f["datatype"], f["year-range"], "accepts-invalid", f["accepts-invalid-count"],
          f["accepts-invalid"][:3], "rejects-valid", f["rejects-valid-count"], f["rejects-valid"][:3])
