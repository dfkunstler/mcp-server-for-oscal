"""F1: Metaschema definition JSON shape vs the complete JSON Schema, both directions."""
import sys

sys.path.insert(0, "/tmp/claude-1000/s/058977572149/scratchpad/blind")
from common import model, complete_schema, write_json, first, nodes  # noqa: E402

DT = {
    "string": "StringDatatype", "token": "TokenDatatype", "markup-line": "MarkupLineDatatype",
    "markup-multiline": "MarkupMultilineDatatype", "uuid": "UUIDDatatype", "uri": "URIDatatype",
    "uri-reference": "URIReferenceDatatype", "date": "DateDatatype",
    "date-time-with-timezone": "DateTimeWithTimezoneDatatype", "dateTime-with-timezone": "DateTimeWithTimezoneDatatype",
    "decimal": "DecimalDatatype", "integer": "IntegerDatatype",
    "non-negative-integer": "NonNegativeIntegerDatatype", "positive-integer": "PositiveIntegerDatatype",
    "boolean": "BooleanDatatype", "email-address": "EmailAddressDatatype", "base64": "Base64Datatype",
    "date-time": "DateTimeDatatype", "nonNegativeInteger": "NonNegativeIntegerDatatype",
    "positiveInteger": "PositiveIntegerDatatype", "date-with-timezone": "DateWithTimezoneDatatype",
}

m = model()
S = complete_schema()
DEFS = S["definitions"]
findings = []
checked = {"definitions": 0, "properties": 0, "json_definitions": len(DEFS)}


def jname(d):
    return f"oscal-complete-{d.short}:{d.name}"


def deref(node):
    seen = 0
    while isinstance(node, dict) and "$ref" in node and len(node) <= 4 and seen < 20:
        key = node["$ref"].split("/")[-1]
        if key not in DEFS:
            return node
        nxt = DEFS[key]
        # Stop at datatype defs; callers compare refs to datatypes by name
        if ":" not in key:
            return node
        node = nxt
        seen += 1
    return node


def add(rule, expl, schema=None, ms=None, **kw):
    f = {"family": "F1", "rule": rule, "explanation": expl}
    if ms is not None:
        f["metaschema"] = ms
    if schema is not None:
        f["schema"] = schema
    f.update(kw)
    findings.append(f)


def variants(node):
    """Object variants of a (possibly anyOf-of-objects) schema node."""
    if "anyOf" in node and all(isinstance(v, dict) and ("properties" in v or v.get("type") == "object") for v in node["anyOf"]):
        return node["anyOf"]
    return [node]


def json_child_name(c):
    if c.group_as and (c.max is None or c.max > 1):
        return c.group_as
    return c.name


def own_enum(d):
    """Expected JSON enum: allowed-values declared on the definition itself with target '.'."""
    vals, closed = [], False
    found = False
    for t, n in d.constraints:
        if t == "allowed-values" and n.attrs.get("target", ".") == ".":
            found = True
            vals += [e.attrs.get("value") for e in nodes(n, "enum")]
            if n.attrs.get("allow-other", "no") == "no":
                closed = True
    return (vals, closed) if found else None


def datatype_ok(as_type, node, where, d, label):
    """Check a scalar property node against an as-type, including enum embedding."""
    exp = DT.get(as_type)
    refs = []
    enum = None
    mode = None
    if "$ref" in node:
        refs.append(node["$ref"].split("/")[-1])
    for k in ("anyOf", "allOf"):
        if k in node:
            mode = k
            for v in node[k]:
                if "$ref" in v:
                    refs.append(v["$ref"].split("/")[-1])
                if "enum" in v:
                    enum = v["enum"]
    if "enum" in node:
        enum = node["enum"]
    # resolve a ref to a global field definition down to its datatype
    while refs and ":" in refs[0] and refs[0] in DEFS:
        n2 = DEFS[refs[0]]
        refs = [n2["$ref"].split("/")[-1]] if "$ref" in n2 else refs[1:]
    checked["datatypes"] = checked.get("datatypes", 0) + 1
    if exp is None:
        add("unknown-as-type", f"as-type '{as_type}' of {label} has no JSON Schema datatype mapping.", where, d.loc())
    elif refs and refs[0] != exp:
        add("datatype-mismatch", f"{label} has as-type '{as_type}' but the JSON Schema uses {refs[0]}.", where, d.loc())
    return enum, mode


def check_flag(owner, f, pnode, where):
    checked["properties"] += 1
    fd = f.defn
    if fd is None:
        return
    enum, mode = datatype_ok(fd.as_type, pnode, where, owner, f"flag {f.name} of {owner.label}")
    exp = own_enum(fd)
    compare_enum(exp, enum, mode, where, owner, f"flag {f.name}")


def compare_enum(exp, enum, mode, where, owner, label):
    if exp is None and enum is None:
        return
    checked["enums"] = checked.get("enums", 0) + 1
    if exp is None:
        add("enum-only-in-json", f"The JSON Schema restricts {label} of {owner.label} to an enum that no own allowed-values constraint declares.", where, owner.loc())
        return
    vals, closed = exp
    if enum is None:
        add("enum-missing-in-json", f"{label} of {owner.label} has an own allowed-values constraint but the JSON Schema has no enum.", where, owner.loc())
        return
    if set(vals) != set(enum):
        add("enum-values-differ", f"Enum values of {label} of {owner.label} differ: Metaschema-only {sorted(set(vals)-set(enum))}, JSON-only {sorted(set(enum)-set(vals))}.", where, owner.loc())
    if closed != (mode == "allOf" or mode is None):
        add("enum-openness-differs", f"allow-other of {label} of {owner.label} (closed={closed}) does not match the JSON Schema combinator ({mode}).", where, owner.loc())


def check_field_value(d, node, where):
    """A field with no (non-key) flags is a scalar; with flags it is an object with a value key."""
    flags = [f for f in d.flags]
    if not flags:
        enum, mode = datatype_ok(d.as_type, node, where, d, f"field {d.name}")
        compare_enum(own_enum(d), enum, mode, where, d, f"value of field {d.name}")
        return
    check_object(d, node, where, value_key=True)


def check_child(owner, c, node, where):
    checked["properties"] += 1
    cd = c.defn
    if cd is None:
        return
    many = c.max is None or c.max > 1
    item = node
    if many:
        mode = c.in_json or "SINGLETON_OR_ARRAY"
        if c.group_as is None:
            add("missing-group-as", f"{c.kind} {c.name} in {owner.label} allows more than one but has no group-as.", where, owner.loc())
        if mode == "ARRAY":
            if node.get("type") != "array":
                add("array-shape-differs", f"{c.name} in {owner.label} is in-json ARRAY but the JSON Schema property is not an array.", where, owner.loc())
                return
            item = node.get("items", {})
            mi_ = node.get("minItems")
            if mi_ != max(1, c.min):
                add("min-items-differs", f"{c.name} in {owner.label} has min-occurs {c.min} but the JSON array minItems is {mi_}.", where, owner.loc())
            mx = node.get("maxItems")
            if (c.max is not None and mx != c.max) or (c.max is None and mx is not None):
                add("max-items-differs", f"{c.name} in {owner.label} has max-occurs {c.max} but the JSON array maxItems is {mx}.", where, owner.loc())
        elif mode == "SINGLETON_OR_ARRAY":
            alts = node.get("anyOf") or node.get("oneOf")
            if not alts:
                add("array-shape-differs", f"{c.name} in {owner.label} is SINGLETON_OR_ARRAY but the JSON Schema property is not a singleton-or-array choice.", where, owner.loc())
                return
            arr = [a for a in alts if a.get("type") == "array"]
            item = [a for a in alts if a.get("type") != "array"][0]
        elif mode == "BY_KEY":
            item = node.get("additionalProperties", {})
    else:
        if node.get("type") == "array":
            add("array-shape-differs", f"{c.name} in {owner.label} has max-occurs 1 but the JSON Schema property is an array.", where, owner.loc())
            return
    item_where = where + ("/items" if many and c.in_json == "ARRAY" else "")
    if cd.toplevel:
        ref = item.get("$ref", "").split("/")[-1]
        if ref != jname(cd):
            if cd.kind == "field" and not cd.flags and ref == DT.get(cd.as_type):
                pass
            else:
                add("child-ref-differs", f"{c.name} in {owner.label} references {cd.short}:{cd.name} but the JSON Schema item references '{ref}'.", item_where, owner.loc())
        return
    # local: inline
    if cd.kind == "field":
        check_field_value(cd, item, item_where)
    else:
        check_object(cd, item, item_where)


def check_object(d, node, where, value_key=False):
    checked["definitions"] += 1
    node = deref(node)
    vs = variants(node)
    props = {}
    req_sets = []
    addl = []
    for v in vs:
        props.update(v.get("properties", {}))
        req_sets.append(set(v.get("required", [])))
        addl.append(v.get("additionalProperties", True))
    if not props and node.get("type") != "object" and "anyOf" not in node:
        add("not-an-object", f"{d.label} has flags or a model but its JSON Schema is not an object.", where, d.loc())
        return
    exp = {}
    req = set()
    choice_names = {}
    for f in d.flags:
        exp[f.name] = ("flag", f)
        if f.required:
            req.add(f.name)
    for c in d.children:
        n = json_child_name(c)
        exp[n] = ("child", c)
        if c.in_choice is None and c.min >= 1:
            req.add(n)
        if c.in_choice is not None:
            choice_names.setdefault(c.in_choice, []).append(n)
    if value_key:
        vk = d.json_value_key
        if d.json_value_key_flag:
            vk = None
        if vk is None:
            vk = {"markup-multiline": "PROSE", "markup-line": "RICHTEXT"}.get(d.as_type, "STRVALUE")
        exp[vk] = ("value", d)
        req.add(vk)
    for name, (k, x) in exp.items():
        pw = f"{where}/properties/{name}"
        if name not in props:
            add("property-missing-in-json", f"{d.label} defines JSON member '{name}' that the JSON Schema object lacks.", pw, d.loc())
            continue
        if k == "flag":
            check_flag(d, x, props[name], pw)
        elif k == "child":
            check_child(d, x, props[name], pw)
        else:
            checked["properties"] += 1
            enum, mode = datatype_ok(d.as_type, props[name], pw, d, f"value of field {d.name}")
            compare_enum(own_enum(d), enum, mode, pw, d, f"value of field {d.name}")
    for name in props:
        if name not in exp:
            add("property-extra-in-json", f"The JSON Schema object for {d.label} has member '{name}' that the Metaschema definition does not produce.", f"{where}/properties/{name}", d.loc())
    common_req = set.intersection(*req_sets) if req_sets else set()
    for n in sorted(req - common_req):
        add("required-missing-in-json", f"'{n}' is required in {d.label} (min-occurs>=1 or required=yes) but not required in the JSON Schema.", f"{where}/properties/{n}", d.loc())
    for n in sorted(common_req - req):
        add("required-extra-in-json", f"The JSON Schema requires '{n}' in {d.label} but the Metaschema makes it optional.", f"{where}/properties/{n}", d.loc())
    exp_variants = 1
    for names in choice_names.values():
        exp_variants *= len(names)
    if exp_variants != len(vs):
        add("choice-variants-differ", f"{d.label} has {exp_variants} choice combinations but the JSON Schema has {len(vs)} object variants.", where, d.loc())
    closed = all(a is False for a in addl)
    if closed == d.any:
        add("additional-properties-differs", f"{d.label} any={d.any} but JSON additionalProperties closed={closed}.", where, d.loc())


# Global (top-level, not scope=local) assembly and field definitions -> JSON definitions
used_json = set()
for d in m.defs:
    if not d.toplevel or d.kind == "flag":
        continue
    jn = jname(d)
    if jn not in DEFS:
        # only a defect if referenced from somewhere
        continue
    used_json.add(jn)
    where = f"#/definitions/{jn}"
    if d.kind == "assembly":
        check_object(d, DEFS[jn], where)
    else:
        check_field_value(d, DEFS[jn], where)

# Expected JSON definitions: every global def referenced from a parent that is reachable
refd = set()
for d in m.defs:
    for c in d.children:
        if c.defn is not None and c.defn.toplevel:
            refd.add(c.defn)
for r in m.roots():
    refd.add(r)
for d in sorted(refd, key=lambda x: (x.short, x.name)):
    if jname(d) not in DEFS and not (d.kind == "field" and not d.flags):
        add("definition-missing-in-json", f"Global {d.label} is referenced in the model but has no JSON Schema definition.", f"#/definitions/{jname(d)}", d.loc())
by_jname = {jname(d): d for d in m.defs if d.toplevel}
for jn in DEFS:
    if ":" in jn and jn not in by_jname:
        add("json-definition-without-metaschema", f"JSON Schema definition {jn} matches no Metaschema global definition.", f"#/definitions/{jn}")

# Unused global definitions (never referenced, not a root)
used_defs = {f.defn for d in m.defs for f in d.flags if f.defn} | {c.defn for d in m.defs for c in d.children if c.defn}
for d in m.defs:
    if d.toplevel and not d.root_name and d not in used_defs:
        injson = jname(d) in DEFS
        add("metaschema-definition-unused", f"Global {d.label} is never referenced by any definition and is not a root{', yet the JSON Schema still carries it as ' + jname(d) if injson else ', and the JSON Schema has no definition for it'}.", f"#/definitions/{jname(d)}" if injson else None, d.loc())

# Roots
root_props = {}
for v in S["oneOf"]:
    root_props.update(v["properties"])
for r in m.roots():
    if r.root_name not in root_props:
        add("root-missing-in-json", f"Root {r.root_name} has no top-level JSON Schema alternative.", "#", r.loc())

# unresolved refs in Metaschema model
for d, k, ref, tgt in m.unresolved:
    if tgt is None:
        add("unresolved-ref", f"{d.label} references {k} '{ref}', which no module defines.", None, d.loc())
    else:
        add("ref-not-in-import-closure", f"{d.label} in {d.short} references {k} '{ref}' defined in {tgt.short}, which its module does not import (directly or transitively) or which is scope=local.", None, d.loc())

for f in findings:
    if "metaschema" in f and f["metaschema"] is None:
        del f["metaschema"]
write_json("f1.json", findings)
from collections import Counter
print(checked)
print(Counter(f["rule"] for f in findings))
for f in findings:
    print(f["rule"], f.get("schema"), "|", f["explanation"][:220])
