"""F1 spike: Metaschema members vs JSON Schema members, per definition.

Reads only the bundled files. Emits findings with ledger-style locators.
"""

import json
import sys
from pathlib import Path

from mcp_server_for_oscal.tools.metaschema_index import get_index

PKG = Path(sys.argv[1])
OUT = Path(sys.argv[2])
schema = json.loads((PKG / "oscal_schemas/oscal_complete_schema.json").read_text())
DEFS = schema["definitions"]
scope = get_index().all_modules()


import re
_SHORT = {}
for _f in (PKG / "oscal_metaschema").glob("*.xml"):
    _m = re.search(r"<short-name>([^<]*)", _f.read_text())
    if _m:
        _SHORT[_f.name] = _m.group(1)


def module_short(file_name: str) -> str:
    return _SHORT.get(file_name, file_name)


def deref(node):
    seen = 0
    while isinstance(node, dict) and "$ref" in node and seen < 20:
        ref = node["$ref"]
        if not ref.startswith("#/definitions/"):
            return node
        node = DEFS.get(ref.removeprefix("#/definitions/"), {})
        seen += 1
    return node


def branches(node):
    node = deref(node)
    out = [node]
    for k in ("anyOf", "oneOf", "allOf"):
        for b in node.get(k, []) if isinstance(node, dict) else []:
            out.extend(branches(b))
    return out


def json_members(node):
    names = set()
    for b in branches(node):
        if isinstance(b, dict):
            names |= set(b.get("properties", {}))
    return names


def is_object(node):
    return any(isinstance(b, dict) and ("properties" in b or b.get("type") == "object") for b in branches(node))


def child_json_name(child) -> str:
    if child.group_as:
        return child.group_as
    name = child.effective_name
    if child.ref and name == child.ref:
        for d in scope.global_definition(child.kind, child.ref):
            if d.use_name:
                return d.use_name
    return name


def flag_name(slot) -> str:
    return slot.effective_name


def expected(defn):
    flags = {flag_name(f) for f in defn.flags}
    kids = {child_json_name(c) for c in defn.model_children}
    return flags, kids


def json_node_for(defn, cache):
    key = (defn.key.module, defn.key.kind, defn.key.name, defn.key.location.line)
    if key in cache:
        return cache[key]
    node = None
    if defn.scope == "global":
        node = DEFS.get(f"oscal-complete-{module_short(defn.key.module)}:{defn.key.name}")
        ptr = f"#/definitions/oscal-complete-{module_short(defn.key.module)}:{defn.key.name}"
    else:
        ptr = None
        parents = [d for d in scope.definitions(defn.parent.name) if d.key == defn.parent] if defn.parent else []
        if parents:
            pnode, pptr = json_node_for(parents[0], cache)
            if pnode is not None:
                # find the instance in the parent
                for c in parents[0].model_children:
                    if c.inline == defn.key:
                        jn = child_json_name(c)
                        for b in branches(pnode):
                            if isinstance(b, dict) and jn in b.get("properties", {}):
                                p = b["properties"][jn]
                                cands = [p]
                                for pb in branches(p):
                                    if isinstance(pb, dict) and "items" in pb:
                                        cands.append(pb["items"])
                                obj = next((x for x in cands if is_object(x)), cands[0])
                                node = obj
                                ptr = f"{pptr}/properties/{jn}"
                                break
    cache[key] = (node, ptr)
    return node, ptr


BY_KEY_F = {}
for _n in scope.definition_names():
    for _d in scope.definitions(_n):
        BY_KEY_F[_d.key] = _d.constraints

findings = []
cache: dict = {}
seen = set()
for name in scope.definition_names():
    for defn in scope.definitions(name):
        if defn.key.kind == "flag":
            continue
        k = (defn.key.module, defn.key.kind, defn.key.name, defn.key.location.line)
        if k in seen:
            continue
        seen.add(k)
        node, ptr = json_node_for(defn, cache)
        if node is None:
            findings.append({"family": "F1", "kind": "no-json-definition",
                             "metaschema": {"module": module_short(defn.key.module),
                                            "definition": f"{defn.key.kind}:{defn.key.name}"},
                             "line": defn.key.location.line})
            continue
        flags, kids = expected(defn)
        have = json_members(node)
        if defn.key.kind == "field" and not flags:
            continue  # simple field: no object expected
        for f in sorted(flags - have):
            findings.append({"family": "F1", "kind": "flag-missing-in-json",
                             "metaschema": {"module": module_short(defn.key.module),
                                            "definition": f"{defn.key.kind}:{defn.key.name}"},
                             "member": f, "schema": ptr, "line": defn.key.location.line,
                             "constraints": [c.id for c in defn.constraints]
                             + [c.id for s in defn.flags if s.effective_name == f and s.inline
                                for c in BY_KEY_F.get(s.inline, ()) ]})
        for c in sorted(kids - have):
            findings.append({"family": "F1", "kind": "child-missing-in-json",
                             "metaschema": {"module": module_short(defn.key.module),
                                            "definition": f"{defn.key.kind}:{defn.key.name}"},
                             "member": c, "schema": ptr, "line": defn.key.location.line})
        extra = have - flags - kids
        if extra and defn.key.kind == "assembly":
            findings.append({"family": "F1", "kind": "json-member-not-in-metaschema",
                             "metaschema": {"module": module_short(defn.key.module),
                                            "definition": f"{defn.key.kind}:{defn.key.name}"},
                             "member": sorted(extra), "schema": ptr, "line": defn.key.location.line})

OUT.write_text(json.dumps(findings, indent=1))
from collections import Counter
print(Counter(f["kind"] for f in findings))
