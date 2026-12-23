"""F4 probe: run sample values through the XSD and the JSON Schema of each datatype and report
where they disagree. XSD side: xmlschema (exact XSD regex and base types). JSON side: jsonschema
Draft 7, with format as annotation (the draft-07 default) and with format asserted."""

import json
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])  # isolated xmlschema install
import jsonschema  # noqa: E402
import xmlschema  # noqa: E402
from mcp_server_for_oscal.tools.validate_oscal_content import _build_safe_validator  # noqa: E402

V = _build_safe_validator()

PKG = Path(sys.argv[2])
xsd = xmlschema.XMLSchema(str(PKG / "oscal_datatypes/metaschema-datatypes.xsd"))
schema = json.loads((PKG / "oscal_schemas/oscal_complete_schema.json").read_text())
defs = schema["definitions"]

generic = ["", " ", "a\n", "a", " a", "a ", "a b", "\t", "x\ny", "\u00e9", "a\u0001b", "0", "-1", "+1", "1.5",
           "1e3", "00", "01", "true", "TRUE", "1"]
family = ["2024-01-15", "2024-02-30", "19-02-29", "1996-02-29", "2024-01-15Z", "2024-01-15+05:00",
          "2024-01-15T10:00:00", "2024-01-15T10:00:00Z", "2024-01-15T24:00:00Z", "2024-01-15T10:00:00-02:30",
          "2024-01-15t10:00:00z", "0001-01-01", "f81d4fae-7dec-11d0-a765-00a0c91e6bf6",
          "F81D4FAE-7DEC-11D0-A765-00A0C91E6BF6", "f81d4fae7dec11d0a76500a0c91e6bf6", "#frag", "http://a b",
          "http://example.com/x", "a:b", "http:", "mailto:x@y", "a@b", "a b@c", "1.2.3.4", "256.1.1.1",
          "::1", "fe80::1%eth0", "P1Y", "PT1H", "P", "P1M", "-P1D", "QQ==", "QQ=", "a-b", "a.b", "_a", "1a",
          "example.com", "-a.com"]
values = generic + family

out = []
for st in xsd.types.values():
    name = st.local_name
    if not name or name not in defs:
        continue
    ref = {"$ref": f"#/definitions/{name}", "definitions": defs}
    plain = V(ref)
    fmt = V(ref, format_checker=jsonschema.Draft7Validator.FORMAT_CHECKER)
    for v in values:
        x = st.is_valid(v)
        jp = plain.is_valid(v)
        jf = fmt.is_valid(v)
        if x != jp or x != jf:
            out.append((name, repr(v), "xsd" if x else "-", "json" if jp else "-", "json+format" if jf else "-"))

checked = sum(1 for st in xsd.types.values() if st.local_name in defs)
print(f"datatypes in both: {checked}; values: {len(values)}; disagreements: {len(out)}")
cur = None
for name, v, x, jp, jf in out:
    if name != cur:
        print(f"\n{name}")
        cur = name
    print(f"   {v:42} xsd={x:4} json={jp:5} json+format={jf}")
