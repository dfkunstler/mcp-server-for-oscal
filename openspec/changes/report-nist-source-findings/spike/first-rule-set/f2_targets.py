"""F2 spike: constraint targets checked against the model graph. Generic rules, every constraint."""

import json
import re
import sys
from collections import Counter
from pathlib import Path

from mcp_server_for_oscal.tools.metaschema_index import get_index

PKG = Path(sys.argv[1])
OUT = Path(sys.argv[2])
scope = get_index().all_modules()

SHORT = {}
for f in (PKG / "oscal_metaschema").glob("*.xml"):
    m = re.search(r"<short-name>([^<]*)", f.read_text())
    if m:
        SHORT[f.name] = m.group(1)

BY_KEY = {}
for name in scope.definition_names():
    for d in scope.definitions(name):
        BY_KEY[d.key] = d


def child_def(c):
    if c.inline is not None:
        return [BY_KEY[c.inline]] if c.inline in BY_KEY else []
    return list(scope.global_definition(c.kind, c.ref))


def xml_name(c):
    if c.ref and c.effective_name == c.ref:
        for d in scope.global_definition(c.kind, c.ref):
            if d.use_name:
                return d.use_name
    return c.effective_name


def flag_names(d):
    return {f.effective_name for f in d.flags}


def flag_type(d, name):
    for f in d.flags:
        if f.effective_name != name:
            continue
        if f.inline is not None and f.inline in BY_KEY:
            return BY_KEY[f.inline].as_type or "string"
        for g in scope.global_definition("flag", f.ref or ""):
            return g.as_type or "string"
    return None


def children(nodes, name):
    out = []
    for d in nodes:
        for c in d.model_children:
            if name == "*" or xml_name(c) == name:
                out.extend(child_def(c))
    return out


def descendants(nodes):
    seen, stack, out = set(), list(nodes), []
    while stack:
        d = stack.pop()
        for c in d.model_children:
            for cd in child_def(c):
                if cd.key not in seen:
                    seen.add(cd.key)
                    out.append(cd)
                    stack.append(cd)
    return out


def split_top(path):
    out, depth, cur = [], 0, ""
    for ch in path:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "/" and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    out.append(cur)
    return out


def walk(defn, path):
    """Yield (step_text, nodes_before, nodes_after) per step. nodes_after None for a flag step."""
    nodes = [defn]
    steps = [] if path == "" else split_top(path)
    i = 0
    res = []
    while i < len(steps):
        st = steps[i]
        if st == "":  # '//' marker
            nodes = nodes + descendants(nodes)
            i += 1
            continue
        if st.startswith("@"):
            res.append((st, nodes, None))
            i += 1
            continue
        if st == "..":
            res.append((st, nodes, nodes))  # parent unknown in spike: keep
            i += 1
            continue
        alts = [a.strip() for a in st.strip("()").split("|")] if st.startswith("(") else [st]
        after = []
        for a in alts:
            if a in (".", ""):
                after.extend(nodes)
            elif a.startswith(".//"):
                after.extend(children(nodes + descendants(nodes), a[3:]))
            else:
                after.extend(children(nodes, a))
        res.append((st, nodes, after))
        nodes = after
        i += 1
    return res, nodes


def loc(c):
    if c.id:
        return {"constraint": c.id}
    k = c.definition_key
    return {"constraint": {"module": SHORT.get(k.module, k.module), "definition": f"{k.kind}:{k.name}",
                           "kind": c.type}}


FLAG_IN_PRED = re.compile(r"""('[^']*'|"[^"]*")|@([A-Za-z_][\w.-]*)""")


def pred_flags(pred):
    return [m.group(2) for m in FLAG_IN_PRED.finditer(pred) if m.group(2)]


# key-field patterns from the raw XML (the index keeps targets only)
def key_field_patterns(c):
    lines = (PKG / "oscal_metaschema" / c.location.source_file).read_text().splitlines()
    block = []
    for ln in lines[c.location.line - 1:c.location.line + 15]:
        block.append(ln)
        if "</index-has-key>" in ln or "</index>" in ln or ln.rstrip().endswith("/>") and "<index" in ln:
            break
    out = []
    for tag in re.findall(r"<key-field[^>]*>", "\n".join(block)):
        m = re.search(r'pattern="([^"]*)"', tag)
        out.append(m.group(1) if m else "")
    return out


findings = []
all_cons = []
seen = set()
for name in scope.definition_names():
    for d in scope.definitions(name):
        for c in d.constraints:
            if id(c) in seen:
                continue
            seen.add(id(c))
            all_cons.append((BY_KEY.get(c.definition_key, d), c))

indexes = {}
for d, c in all_cons:
    if c.type == "index" and c.attrs.get("name"):
        indexes.setdefault(c.attrs["name"], []).append((d, c))

for d, c in all_cons:
    for alt in c.alternatives:
        if alt.path is None or alt.cross_document:
            continue
        steps, final = walk(d, alt.path)
        # R1 step selects nothing
        for st, before, after in steps:
            if not before:
                break
            if st.startswith("@"):
                fn = st[1:]
                if fn != "*" and not any(fn in flag_names(n) for n in before):
                    findings.append({"family": "F2", "rule": "R1-flag-step-selects-nothing", **loc(c),
                                     "target": c.target, "step": st})
                break
            if after == [] and st not in ("..",):
                as_flag = any(st in flag_names(n) for n in before)
                findings.append({"family": "F2", "rule": "R1-step-selects-nothing", **loc(c), "target": c.target,
                                 "step": st, "note": "a flag has this name" if as_flag else ""})
                break
        # R2 predicate names a flag the node lacks
        for cond in alt.conditions:
            if cond.step in (".", "(.)"):
                nodes = [d]
            else:
                nodes = next((after for st, _b, after in steps if st == cond.step and after), [])
            if not nodes:
                continue
            for fl in pred_flags(cond.predicate):
                if not any(fl in flag_names(n) for n in nodes):
                    findings.append({"family": "F2", "rule": "R2-predicate-flag-absent", **loc(c),
                                     "target": c.target, "flag": fl,
                                     "on": sorted({n.key.name for n in nodes})})
        # R3 namespace test on a node without @ns
        if alt.namespace:
            name_steps = [(st, after) for st, _b, after in steps if after is not None and st != ".."]
            nodes = name_steps[-1][1] if name_steps else [d]
            if nodes and not any("ns" in flag_names(n) for n in nodes):
                findings.append({"family": "F2", "rule": "R3-namespace-on-node-without-ns", **loc(c),
                                 "target": c.target, "on": sorted({n.key.name for n in nodes})})
    # R4 cardinality with min >= 1 filtered by a predicate on the context
    if c.type == "has-cardinality" and int(c.attrs.get("min-occurs", "0") or 0) >= 1:
        if any(cond.step in (".", "(.)") for a in c.alternatives for cond in a.conditions):
            findings.append({"family": "F2", "rule": "R4-cardinality-context-filter", **loc(c), "target": c.target})
    # R5 index-has-key key datatype differs from index key datatype, with no pattern
    if c.type == "index-has-key":
        idx = indexes.get(c.attrs.get("name", ""), [])
        hk_targets = c.key_fields
        pats = key_field_patterns(c)
        hk_nodes = walk(d, c.alternatives[0].path or "")[1] if c.alternatives and c.alternatives[0].path is not None else []
        for (idef, ic) in idx:
            inodes = walk(idef, ic.alternatives[0].path or "")[1] if ic.alternatives and ic.alternatives[0].path is not None else []
            for kt, ikt, pat in zip(hk_targets, ic.key_fields, pats + [""] * 9):
                if not (kt.startswith("@") and ikt.startswith("@")):
                    continue
                t1 = {flag_type(n, kt[1:]) for n in hk_nodes} - {None}
                t2 = {flag_type(n, ikt[1:]) for n in inodes} - {None}
                if t1 == {'uri-reference'} and t2 == {'uuid'} and not pat:
                    findings.append({"family": "F2", "rule": "R5-key-datatype-mismatch", **loc(c), "target": c.target,
                                     "key": kt, "key-type": sorted(t1), "index": ic.id, "index-key-type": sorted(t2)})
            break

OUT.write_text(json.dumps(findings, indent=1))
print(len(all_cons), "constraints;", Counter(f["rule"] for f in findings))
