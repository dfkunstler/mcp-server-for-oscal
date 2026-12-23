"""Score detector findings against the oscal-bindings-specs departures ledger (the oracle)."""

import json
import sys

import yaml

ledger = yaml.safe_load(open(sys.argv[1]))["entries"]
findings = [f for p in sys.argv[2:] for f in json.load(open(p))]


def norm(loc):
    """A ledger nist-source/follows item or a finding -> set of comparable keys."""
    keys = set()
    c = loc.get("constraint")
    if isinstance(c, str):
        keys.add(("constraint", c))
    elif isinstance(c, dict):
        if c.get("id"):
            keys.add(("constraint", c["id"]))
        if c.get("module"):
            keys.add(("constraint", c["module"], c.get("definition"), c.get("kind")))
    s = loc.get("schema")
    if isinstance(s, str) and s.startswith("#/definitions/"):
        name = s.split("/")[2]
        keys.add(("schema-def", name.split(":")[-1] if ":" in name else name))
        if "/properties/" in s:
            keys.add(("schema-member", name.split(":")[-1], s.rsplit("/properties/", 1)[1].split("/")[0]))
    m = loc.get("metaschema")
    if isinstance(m, dict):
        keys.add(("metaschema", m.get("module"), m.get("definition")))
    return keys


def finding_keys(f):
    keys = norm(f)
    if f.get("family") == "F1":
        mod, defn = f["metaschema"]["module"], f["metaschema"]["definition"]
        keys |= {("constraint", cid) for cid in f.get("constraints", []) if cid}
        keys.add(("metaschema", mod, defn))
    if f.get("datatype"):
        keys.add(("schema-def", f["datatype"]))
    return keys


ledger_keys = {}
for e in ledger:
    ks = set()
    for item in (e.get("nist-source") or []) + (e.get("follows") or []):
        ks |= norm(item)
    ledger_keys[e["id"]] = ks

matched, extra = {}, []
for f in findings:
    fk = finding_keys(f)
    hits = [eid for eid, ks in ledger_keys.items() if fk & ks]
    for h in hits:
        matched.setdefault(h, []).append(f)
    if not hits:
        extra.append(f)

print(f"{'entry':6} {'kind':24} {'found by':30}")
for e in ledger:
    fams = sorted({f.get('rule') or f.get('kind') for f in matched.get(e['id'], [])})
    print(f"{e['id']:6} {e['kind']:24} {', '.join(fams) or '-'}")
print("\nextra findings (not in ledger):", len(extra))
for f in extra:
    print("  ", json.dumps(f)[:200])
