"""F2: static soundness of every Metaschema constraint against the model graph."""
from __future__ import annotations

import re
import sys
from collections import Counter, defaultdict

sys.path.insert(0, "/tmp/claude-1000/s/058977572149/scratchpad/blind")
from common import model, nodes, text, write_json  # noqa: E402
from metapath import ParseError, parse  # noqa: E402

m = model()
findings = []
checked = Counter()
SCHEMA_VERSION = "1.2.3"
OSCAL_NS = "http://csrc.nist.gov/ns/oscal"

# ------------------------------------------------------------------ model helpers
parents = defaultdict(set)  # def -> parent defs
for d in m.defs:
    for c in d.children:
        if c.defn is not None:
            parents[c.defn].add(d)

ROOTS = m.roots()
reach = {}
for r in ROOTS:
    seen = {r}
    stack = [r]
    while stack:
        x = stack.pop()
        for c in x.children:
            if c.defn is not None and c.defn not in seen:
                seen.add(c.defn)
                stack.append(c.defn)
        for f in x.flags:
            if f.defn is not None:
                seen.add(f.defn)
    reach[r] = seen
reachable = set().union(*reach.values())


def roots_of(d):
    return [r for r in ROOTS if d in reach[r]]


def E(p, d):
    return ("E", p, d)


def A(e, name, fd):
    return ("A", e, name, fd)


def contexts(d):
    """Instances of a definition as evaluation contexts."""
    if d.kind == "flag":
        out = set()
        for o in m.defs:
            for f in o.flags:
                if f.defn is d:
                    for p in parents.get(o, {None}) or {None}:
                        out.add(A(E(p, o), f.name, d))
                    if o.root_name:
                        out.add(A(E(None, o), f.name, d))
        return out
    ps = set(parents.get(d, set()))
    out = {E(p, d) for p in ps}
    if d.root_name or not out:
        out.add(E(None, d))
    return out


def child_nodes(n, name):
    if n[0] == "DOC":
        return {E(None, r) for r in n[1] if name in ("*", r.root_name)}
    if n[0] != "E":
        return set()
    d = n[2]
    return {E(d, c.defn) for c in d.children if c.defn is not None and name in ("*", c.name)}


def attr_nodes(n, name):
    if n[0] != "E":
        return set()
    d = n[2]
    return {A(n, f.name, f.defn) for f in d.flags if name in ("*", f.name)}


def parent_nodes(n):
    if n[0] == "A":
        return {n[1]}
    if n[0] == "E":
        p = n[1]
        if p is None:
            return {("DOC", tuple(ROOTS))}
        pps = parents.get(p, set())
        out = {E(pp, p) for pp in pps}
        if p.root_name:
            out.add(E(None, p))
        return out
    return set()


def desc_or_self(ns):
    out = set()
    stack = list(ns)
    while stack:
        n = stack.pop()
        if n in out:
            continue
        out.add(n)
        if n[0] in ("E", "DOC"):
            stack.extend(child_nodes(n, "*"))
    return out


def node_type(n):
    if n[0] == "A":
        return n[3].as_type if n[3] else None
    if n[0] == "E" and n[2].kind == "field":
        return n[2].as_type
    return None


def node_label(n):
    if n[0] == "A":
        return f"{n[1][2].name}/@{n[2]}"
    if n[0] == "E":
        return n[2].name
    return "document"


ATOMIC = "ATOMIC"


class Ev:
    """Structural evaluator. Records issues found while evaluating one expression."""

    def __init__(self, doc_roots):
        self.issues = []  # (kind, detail)
        self.cmps = []  # (nodes, op, values, ns)
        self.doc = ("DOC", tuple(doc_roots))
        self.ns_on = []  # (nodes, ns set) has-oscal-namespace uses

    def ev(self, ast, ctx, ns=None):
        k = ast[0]
        if k in ("lit", "num"):
            return ATOMIC
        if k == "seq":
            for a in ast[1]:
                self.ev(a, ctx)
            return ATOMIC
        if k in ("and", "or"):
            for a in ast[1]:
                self.ev(a, ctx, ns)
            return ATOMIC
        if k == "union":
            out = set()
            for a in ast[1]:
                r = self.ev(a, ctx, ns)
                if r is not ATOMIC:
                    out |= r
            return out
        if k == "cmp":
            left = self.ev(ast[2], ctx, ns)
            right = self.ev(ast[3], ctx, ns)
            for side, other in ((left, ast[3]), (right, ast[2])):
                vals = literals(other)
                if side is not ATOMIC and vals is not None and side:
                    self.cmps.append((side, ast[1], vals, ns))
            return ATOMIC
        if k == "arith":
            self.ev(ast[2], ctx)
            self.ev(ast[3], ctx)
            return ATOMIC
        if k == "call":
            return self.call(ast, ctx)
        if k == "var":
            return ATOMIC
        if k == "path":
            return self.path(ast, ctx)
        raise ValueError(ast)

    def call(self, ast, ctx):
        name, args = ast[1], ast[2]
        if name == "has-oscal-namespace":
            uris = literals(args[0]) if args else None
            self.ns_on.append((ctx, uris))
            if not any(n[0] == "E" and n[2].flag("ns") for n in ctx):
                self.issues.append(("ns-check-without-ns-flag", f"has-oscal-namespace() on {sorted({node_label(n) for n in ctx})}, which has no ns flag"))
            return ATOMIC
        for a in args:
            self.ev(a, ctx)
        if name == "doc":
            return {self.doc}
        return ATOMIC

    def path(self, ast, ctx):
        absolute, steps = ast[1], ast[2]
        cur = set(ctx)
        if absolute:
            cur = {self.doc}
            if absolute == "//":
                cur = desc_or_self(cur)
        text_so_far = absolute or ""
        for i, (sep, st) in enumerate(steps):
            if sep == "//":
                cur = desc_or_self(cur)
            before = cur
            cur = self.step(st, cur)
            if cur is ATOMIC:
                return ATOMIC
            text_so_far += (sep or "") + render_step(st)
            if before and not cur:
                self.issues.append(("empty-step", f"step '{render_step(st)}' in '{text_so_far}' selects nothing from {sorted({node_label(n) for n in before})[:6]}"))
                return set()
        return cur

    def step(self, st, cur):
        k = st[0]
        preds = st[-1]
        if k == "self":
            out = set(cur)
        elif k == "parent":
            out = set()
            for n in cur:
                out |= parent_nodes(n)
        elif k == "child":
            out = set()
            for n in cur:
                out |= child_nodes(n, st[1])
        elif k == "attr":
            out = set()
            for n in cur:
                out |= attr_nodes(n, st[1])
        elif k == "paren":
            r = self.ev(st[1], cur)
            out = r if r is not ATOMIC else ATOMIC
        elif k == "call":
            r = self.call(st[:-1], cur)
            out = r
        elif k in ("lit", "num", "var"):
            return ATOMIC
        elif k == "axis":
            self.issues.append(("unsupported-axis", st[1]))
            return set(cur)
        else:
            raise ValueError(st)
        if out is ATOMIC:
            return ATOMIC
        for p in preds:
            if out:
                self.pred(p, out)
        return out

    def pred(self, p, nodes_):
        ns = None
        conj = p[1] if p[0] == "and" else [p]
        for c in conj:
            if c[0] == "call" and c[1] == "has-oscal-namespace":
                ns = literals(c[2][0]) if c[2] else None
        self.ev(p, nodes_, ns=ns)


def literals(ast):
    if ast[0] == "lit":
        return [ast[1]]
    if ast[0] == "seq" and all(a[0] == "lit" for a in ast[1]):
        return [a[1] for a in ast[1]]
    return None


def render_step(st):
    k = st[0]
    base = {"self": ".", "parent": ".."}.get(k)
    if base is None:
        if k == "child":
            base = st[1]
        elif k == "attr":
            base = "@" + st[1]
        elif k == "paren":
            base = "(...)"
        elif k == "call":
            base = st[1] + "(...)"
        else:
            base = str(st[1])
    return base + "[...]" * len(st[-1])


# ------------------------------------------------------------------ constraint records
class C:
    def __init__(self, d, typ, n):
        self.d = d
        self.type = typ
        self.n = n
        self.a = dict(n.attrs)
        self.id = self.a.get("id")
        self.target = self.a.get("target", ".")
        self.level = self.a.get("level", "ERROR")
        self.kf = [(k.attrs.get("target"), k.attrs.get("pattern")) for k in nodes(n, "key-field")]
        self.enums = [(e.attrs.get("value"), e.attrs.get("deprecated"), " ".join(text(e).split())) for e in nodes(n, "enum")]
        self.src = (n.source_file, n.line)

    def loc(self):
        if self.id:
            return self.id
        return {"module": self.d.short, "definition": self.d.label, "kind": self.type}


CS = [C(d, t, n) for d in m.defs for t, n in d.constraints]
checked["constraints"] = len(CS)


def add(rule, c, expl, **kw):
    f = {"family": "F2", "rule": rule, "explanation": expl}
    if c is not None:
        f["constraint"] = c.loc()
        f["metaschema"] = {"module": c.d.short, "definition": c.d.label}
    f.update(kw)
    findings.append(f)


def evaluate(c, expr, ctx, kind):
    roots = roots_of(c.d) or ROOTS
    ev = Ev(roots)
    try:
        ast = parse(expr)
    except ParseError as e:
        add("unparseable-expression", c, f"The {kind} '{expr}' cannot be parsed as Metapath ({e}).")
        return None, ev, None
    r = ev.ev(ast, ctx)
    return r, ev, ast


# ------------------------------------------------------------------ evaluate targets
target_nodes = {}
alt_info = {}  # c -> list of (alt_ast, nodes)
for c in CS:
    ctx = contexts(c.d)
    r, ev, ast = evaluate(c, c.target, ctx, "target")
    if r is None:
        continue
    checked["targets"] += 1
    if r is ATOMIC:
        add("target-not-a-path", c, f"Target '{c.target}' of {c.type} on {c.d.label} is not a node path.")
        continue
    alts = ast[1] if ast[0] == "union" else [ast]
    per_alt = []
    for alt in alts:
        ev2 = Ev(roots_of(c.d) or ROOTS)
        ra = ev2.ev(alt, ctx)
        per_alt.append((alt, ra if ra is not ATOMIC else set(), ev2))
    alt_info[c] = per_alt
    target_nodes[c] = r
    if not r and ctx:
        add("target-selects-nothing", c, f"Target '{c.target}' of {c.type} on {c.d.label} can never select a node: " + "; ".join(d for k, d in ev.issues if k == "empty-step"))
    else:
        for alt, ra, ev2 in per_alt:
            if not ra and len(per_alt) > 1:
                add("target-alternative-selects-nothing", c, f"An alternative of target '{c.target}' on {c.d.label} can never select a node: " + "; ".join(d for k, d in ev2.issues if k == "empty-step"))
        for k, dtl in ev.issues:
            if k == "empty-step" and r:
                # predicate paths that select nothing (only from predicates since target is nonempty)
                add("predicate-path-selects-nothing", c, f"In target '{c.target}' on {c.d.label}, a predicate path never exists: {dtl}.")
    for k, dtl in ev.issues:
        if k == "ns-check-without-ns-flag":
            add("namespace-check-without-ns-flag", c, f"Target '{c.target}' on {c.d.label} applies {dtl}.")
    c.ev = ev

# dedupe predicate-path findings with same constraint/explanation
seen = set()
tmp = []
for f in findings:
    key = (str(f.get("constraint")), f["rule"], f["explanation"])
    if key in seen:
        continue
    seen.add(key)
    tmp.append(f)
findings[:] = tmp

# ------------------------------------------------------------------ allowed-values catalog
def ns_of_alt(alt):
    """(ns set or None, other conditions?) for the step owning the final node of an alternative."""
    if alt[0] != "path":
        return None, True
    steps = alt[2]
    owner_idx = len(steps) - 1
    if steps[-1][1][0] == "attr":
        owner_idx = len(steps) - 2
    ns = None
    other = False
    for i, (sep, st) in enumerate(steps):
        for p in st[-1]:
            conj = p[1] if p[0] == "and" else [p]
            for cj in conj:
                if cj[0] == "call" and cj[1] == "has-oscal-namespace" and i == owner_idx:
                    ns = frozenset(literals(cj[2][0]) or [])
                else:
                    other = True
    if alt[1] or any(sep == "//" for sep, _ in steps) or any(st[0] in ("paren", "call") for _, st in steps):
        pass
    return ns, other


def key_of(n):
    if n[0] == "A":
        return (n[1][1], n[1][2], n[2])
    if n[0] == "E":
        return (n[1], n[2], None)
    return None


AV = defaultdict(list)  # key -> entries
for c in CS:
    if c.type != "allowed-values" or c not in alt_info:
        continue
    closed = c.a.get("allow-other", "no") == "no"
    vals = [v for v, _, _ in c.enums]
    for alt, ra, _ in alt_info[c]:
        ns, other = ns_of_alt(alt)
        for n in ra:
            k = key_of(n)
            if k is None:
                continue
            owner = n[1][2] if n[0] == "A" else n[2]
            parent = k[0]
            always = (not other) and (c.d is owner or c.d is parent or (n[0] == "A" and c.d is n[3]))
            AV[k].append(dict(c=c, ns=ns, other=other, closed=closed, vals=vals, always=always, dep={v for v, dp, _ in c.enums if dp}))


def allowed_status(n, ns, v):
    """Return ('never'|'unlisted'|None, detail) for literal v compared to node n."""
    k = key_of(n)
    entries = AV.get(k, [])
    if not entries:
        return None, None
    nss = list(ns) if ns else [None]
    verdicts = []
    for one in nss:
        app = [e for e in entries if e["ns"] is None or one is None or one in e["ns"]]
        if not app:
            return None, None
        always_closed = [e for e in app if e["always"] and e["closed"] and (e["ns"] is None or (one is not None and one in e["ns"]))]
        union = set()
        for e in app:
            union |= set(e["vals"])
        all_closed = all(e["closed"] for e in app)
        if v in union or not all_closed:
            return None, None
        verdicts.append("never" if always_closed else "unlisted")
    ids = sorted({e["c"].id or "?" for e in entries})
    return ("never" if all(x == "never" for x in verdicts) else "unlisted"), ids


def check_cmps(c, ev, where, in_test=False):
    for nodes_, op, vals, ns in ev.cmps:
        if op not in ("=", "eq"):
            continue
        for v in vals:
            res = Counter()
            ids = set()
            for n in nodes_:
                st, i = allowed_status(n, ns, v)
                res[st] += 1
                if i:
                    ids |= set(i)
            checked["literal-comparisons"] += 1
            if res and None not in res:
                rule = "literal-never-allowed" if set(res) == {"never"} else "literal-not-in-closed-lists"
                lbl = sorted({node_label(n) for n in nodes_})
                add(rule, c, f"{where} of {c.type} on {c.d.label} compares {lbl} to '{v}', which the closed allowed-values ({', '.join(ids)}) never permit there{' for namespace ' + ','.join(sorted(ns)) if ns else ''}.")
            # every applicable list that has the value marks it deprecated
            listing = []
            for n in nodes_:
                for e in AV.get(key_of(n), []):
                    if v in e["vals"] and (e["ns"] is None or not ns or (set(ns) & e["ns"])):
                        listing.append(e)
            if listing and all(v in e["dep"] for e in listing) and len(vals) == 1 and not in_test:
                add("literal-is-deprecated-value", c, f"{where} of {c.type} on {c.d.label} selects only the value '{v}', which {', '.join(sorted({e['c'].id or '?' for e in listing}))} mark as deprecated, so it misses the replacement value.")


for c in CS:
    if hasattr(c, "ev"):
        check_cmps(c, c.ev, f"Target '{c.target}'")

# ------------------------------------------------------------------ expect tests
for c in CS:
    if c.type != "expect" or c not in target_nodes or not target_nodes[c]:
        continue
    t = c.a.get("test")
    if t is None:
        add("expect-without-test", c, f"expect on {c.d.label} has no test.")
        continue
    r, ev, ast = evaluate(c, t, target_nodes[c], "test")
    checked["expect-tests"] += 1
    for k, dtl in ev.issues:
        if k == "empty-step":
            add("test-path-selects-nothing", c, f"Test '{t}' of expect on {c.d.label} refers to a path that never exists: {dtl}.")
        elif k == "ns-check-without-ns-flag":
            add("namespace-check-without-ns-flag", c, f"Test '{t}' on {c.d.label} applies {dtl}.")
    check_cmps(c, ev, f"Test '{t}'", in_test=True)
    # tautology: test is a bare existence path of a required flag/child
    if ast is not None:
        core = ast
        if core[0] == "call" and core[1] == "exists" and core[2]:
            core = core[2][0]
        if core[0] == "path" and core[1] is None and len(core[2]) == 1 and not core[2][0][1][-1]:
            st = core[2][0][1]
            always = []
            for n in target_nodes[c]:
                if n[0] != "E":
                    continue
                d = n[2]
                if st[0] == "attr":
                    f = d.flag(st[1])
                    always.append(bool(f and f.required))
                elif st[0] == "child":
                    ks = d.kids(st[1])
                    always.append(bool(ks) and all(k.min >= 1 and k.in_choice is None for k in ks))
            if always and all(always):
                add("expect-always-true", c, f"Test '{t}' of expect on {c.d.label} checks for something the model already requires, so it can never fail.")

# ------------------------------------------------------------------ key fields
def key_nodes(c, kt, base):
    r, ev, ast = evaluate(c, kt, base, "key-field target")
    return r, ev


key_types = {}
for c in CS:
    if not c.kf or c not in target_nodes or not target_nodes[c]:
        continue
    types = []
    for kt, pat in c.kf:
        checked["key-fields"] += 1
        r, ev = key_nodes(c, kt, target_nodes[c])
        if r is None:
            types.append(None)
            continue
        if r is ATOMIC or not r:
            add("key-field-selects-nothing", c, f"Key field '{kt}' of {c.type} on {c.d.label} never selects a value from target '{c.target}': " + "; ".join(d for k, d in ev.issues if k == "empty-step"))
            types.append(None)
        else:
            ts = {node_type(n) for n in r}
            if None in ts:
                add("key-field-selects-assembly", c, f"Key field '{kt}' of {c.type} on {c.d.label} selects an assembly, which has no value.")
            types.append((ts, pat))
            try:
                kast = parse(kt)
            except ParseError:
                kast = None
            if kast and kast[0] == "path" and kast[1] is None and len(kast[2]) == 1 and kast[2][0][1][0] == "child":
                nm_ = kast[2][0][1][1]
                multi = [n[2].name for n in target_nodes[c] if n[0] == "E" and any(k.max is None or k.max > 1 for k in n[2].kids(nm_))]
                if multi:
                    add("key-field-multivalued", c, f"Key field '{kt}' of {c.type} on {c.d.label} selects a child that may occur more than once in {sorted(set(multi))}, so the key of one target node is not a single value.")
        if pat is not None:
            try:
                rx = re.compile(pat)
                if rx.groups < 1:
                    add("key-pattern-without-group", c, f"Key field pattern '{pat}' of {c.type} on {c.d.label} has no capturing group to extract the key.")
            except re.error as e:
                add("key-pattern-invalid", c, f"Key field pattern '{pat}' of {c.type} on {c.d.label} is not a valid regex ({e}).")
    key_types[c] = types

# ------------------------------------------------------------------ indexes
indexes = defaultdict(list)
for c in CS:
    if c.type == "index":
        indexes[c.a.get("name")].append(c)
checked["indexes"] = sum(len(v) for v in indexes.values())
used = Counter()
for c in CS:
    if c.type != "index-has-key":
        continue
    checked["index-has-key"] += 1
    nm = c.a.get("name")
    used[nm] += 1
    idx = indexes.get(nm)
    if not idx:
        add("index-not-defined", c, f"index-has-key on {c.d.label} refers to index '{nm}', which no index constraint defines.")
        continue
    # scope: for each root reaching the referencing def, some defining def must be reachable too
    for r in roots_of(c.d):
        if not any(i.d in reach[r] for i in idx):
            add("index-not-available-in-model", c, f"index-has-key on {c.d.label} refers to index '{nm}', but in the {r.root_name} model no definition that builds that index is reachable, so the key can never be found.")
    for i in idx:
        if len(i.kf) != len(c.kf):
            add("key-arity-mismatch", c, f"index-has-key on {c.d.label} has {len(c.kf)} key fields but index '{nm}' ({i.id}) has {len(i.kf)}.")
            continue
        for pos, (kt, pat) in enumerate(c.kf):
            a = key_types.get(c, [None] * 9)[pos] if c in key_types else None
            b = key_types.get(i, [None] * 9)[pos] if i in key_types else None
            if not a or not b:
                continue
            ta, tb = a[0], b[0]
            # a string-typed key can hold any uuid/token text, so only reference-typed keys
            # (uri, uri-reference) are suspicious, and only when other index-has-key
            # constraints on a flag of the same name strip the '#' with a pattern
            if pat is None and b[1] is None and ta & {"uri", "uri-reference"} and tb & {"uuid", "token"}:
                peers = [x for x in CS if x.type == "index-has-key" and x is not c and any(k == kt and p for k, p in x.kf)]
                if peers:
                    add("reference-key-without-fragment-pattern", c, f"Key field '{kt}' ({sorted(ta)}) of index-has-key on {c.d.label} has no pattern, but index '{nm}' keys on {sorted(tb)} values and {len(peers)} other index-has-key constraints on '{kt}' strip the '#' with a pattern; a '#'-prefixed reference can never match.")
    # key forced to start with '#' by a predicate but no pattern strips it
    for kt, pat in c.kf:
        if pat is None and kt.startswith("@"):
            if re.search(r"starts-with\(\s*" + re.escape(kt) + r"\s*,\s*'#'\s*\)", c.target) and not re.search(r"not\(\s*starts-with\(\s*" + re.escape(kt), c.target):
                add("key-includes-fragment-marker", c, f"Target '{c.target}' of index-has-key on {c.d.label} only selects {kt} values that start with '#', but the key field has no pattern to remove it, so the key can never equal an index key.")
for nm, lst in indexes.items():
    if False:
        for i in lst:
            add("index-never-used", i, f"Index '{nm}' on {i.d.label} is never referenced by an index-has-key constraint.")
    srcs = {i.src for i in lst}
    if len(srcs) > 1:
        for i in lst:
            add("index-name-defined-twice", i, f"Index name '{nm}' is defined by {len(srcs)} index constraints ({', '.join(sorted({x.id or '?' for x in lst}))}).")
# identical indexes under different names
sig = defaultdict(list)
for nm, lst in indexes.items():
    for i in lst:
        sig[(i.d, i.target, tuple(i.kf))].append(i)
for k, lst in sig.items():
    if len({i.a.get("name") for i in lst}) > 1:
        for i in lst:
            add("index-duplicated-under-other-name", i, f"Index '{i.a.get('name')}' on {i.d.label} has the same target and keys as {[x.a.get('name') for x in lst if x is not i]}.")

# ------------------------------------------------------------------ ids
by_id = defaultdict(list)
for c in CS:
    if c.id:
        by_id[c.id].append(c)
    else:
        checked["constraints-without-id"] += 1
for i, lst in by_id.items():
    srcs = {c.src for c in lst}
    if len(srcs) > 1:
        for c in lst:
            add("duplicate-constraint-id", c, f"Constraint id '{i}' is used by {len(srcs)} different constraints ({', '.join(sorted({x.type + ' on ' + x.d.label for x in lst}))}).")
    elif len(lst) > 1:
        add("constraint-id-repeated-by-entity-reuse", lst[0], f"Constraint id '{i}' is declared once in {lst[0].src[0]} but included in {len(lst)} definitions ({', '.join(x.d.label for x in lst)}), so the id is not unique at run time.")
for c in CS:
    if not c.id:
        add("constraint-without-id", c, f"{c.type} on {c.d.label} with target '{c.target}' has no id, unlike the other constraints.")

# id token typos: tokens that are not words of the model vocabulary but are one edit away from one
vocab = Counter()
for d in m.defs:
    for t in re.split(r"[-_]", d.name.lower()):
        vocab[t] += 1
    for f in d.flags:
        for t in re.split(r"[-_]", f.name.lower()):
            vocab[t] += 1
    for c in d.children:
        for t in re.split(r"[-_]", (c.group_as or c.name).lower()):
            vocab[t] += 1
idtok = Counter(t for c in CS if c.id for t in c.id.lower().split("-"))


def ed1(a, b):
    if abs(len(a) - len(b)) > 1 or a == b:
        return False
    if len(a) == len(b):
        diffs = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diffs) == 1 or (len(diffs) == 2 and diffs[1] == diffs[0] + 1 and a[diffs[0]] == b[diffs[1]] and a[diffs[1]] == b[diffs[0]])
    s, l = (a, b) if len(a) < len(b) else (b, a)
    return any(s == l[:i] + l[i + 1:] for i in range(len(l)))


corpus = Counter()


def _walk(n):
    for k, v in n.attrs.items():
        if k != "id":
            corpus.update(re.findall(r"[a-z0-9]+", v.lower()))
    for ch in n.children:
        if isinstance(ch, str):
            corpus.update(re.findall(r"[a-z0-9]+", ch.lower()))
        else:
            _walk(ch)


for t_ in m.trees.values():
    _walk(t_)
for c in CS:
    if not c.id:
        continue
    for t in c.id.lower().split("-"):
        # a token that occurs in no text, name, or value of the sources (ids excluded)
        if len(t) < 5 or t in vocab or corpus[t] > 0:
            continue
        near = [w for w in corpus if len(w) >= 5 and ed1(t, w) and corpus[w] > 0 and t != w + "s" and w != t + "s"]
        if near:
            add("id-token-misspelled", c, f"Constraint id '{c.id}' contains '{t}', one edit away from '{near[0]}' used elsewhere.")

# ------------------------------------------------------------------ attribute values
LEVELS = {"CRITICAL", "ERROR", "WARNING", "INFORMATIONAL", "DEBUG"}
DATATYPES = {"base64", "boolean", "date", "date-time", "date-time-with-timezone", "date-with-timezone", "day-time-duration", "decimal", "email-address", "hostname", "integer", "ip-v4-address", "ip-v6-address", "non-negative-integer", "positive-integer", "string", "token", "uri", "uri-reference", "uuid", "year-month-duration", "markup-line", "markup-multiline"}
for c in CS:
    checked["attribute-checks"] += 1
    if c.level not in LEVELS:
        add("invalid-level", c, f"Level '{c.level}' is not a Metaschema level.")
    if c.type == "allowed-values":
        if c.a.get("allow-other", "no") not in ("yes", "no"):
            add("invalid-allow-other", c, f"allow-other '{c.a.get('allow-other')}' is not yes/no.")
        if c.a.get("extensible", "external") not in ("none", "model", "external"):
            add("invalid-extensible", c, f"extensible '{c.a.get('extensible')}' is not none/model/external.")
    if c.type == "matches":
        dt = c.a.get("datatype")
        if dt and dt not in DATATYPES:
            add("matches-unknown-datatype", c, f"matches datatype '{dt}' is not a Metaschema datatype.")
        if not dt and not c.a.get("regex"):
            add("matches-without-test", c, "matches has neither regex nor datatype, so it can never fail.")
    if c.type == "has-cardinality":
        mn = c.a.get("min-occurs")
        mx = c.a.get("max-occurs")
        if mn is None and mx is None:
            add("cardinality-without-bounds", c, "has-cardinality has neither min-occurs nor max-occurs, so it can never fail.")
        if mn and mx and mx != "unbounded" and int(mn) > int(mx):
            add("cardinality-min-above-max", c, f"has-cardinality min-occurs {mn} > max-occurs {mx}, so it can never pass.")
    if c.type == "allowed-values":
        if not c.enums:
            add("allowed-values-empty", c, "allowed-values has no enum.")
        vc = Counter(v for v, _, _ in c.enums)
        for v, k in vc.items():
            if k > 1:
                add("enum-duplicate", c, f"Enum value '{v}' is listed {k} times in allowed-values {c.id}.")
        for v, dep, _ in c.enums:
            if v != v.strip() or v == "":
                add("enum-whitespace", c, f"Enum value '{v}' has leading/trailing whitespace or is empty.")
            if dep is not None:
                if not re.fullmatch(r"\d+\.\d+\.\d+", dep):
                    add("enum-deprecated-bad-version", c, f"Enum '{v}' deprecated='{dep}' is not a version.")
                elif tuple(map(int, dep.split("."))) > tuple(map(int, SCHEMA_VERSION.split("."))):
                    add("enum-deprecated-future-version", c, f"Enum '{v}' deprecated in '{dep}', later than {SCHEMA_VERSION}.")

# ------------------------------------------------------------------ datatype of targets vs constraint
TOKEN_RX = re.compile(r"^[^\W\d](?:[\w.\-])*$")
VALIDATORS = {
    "token": lambda v: bool(TOKEN_RX.match(v)) and "-" != v[0],
    "uuid": lambda v: bool(re.fullmatch(r"[0-9A-Fa-f]{8}-[0-9A-Fa-f]{4}-[45][0-9A-Fa-f]{3}-[89ABab][0-9A-Fa-f]{3}-[0-9A-Fa-f]{12}", v)),
    "uri": lambda v: bool(re.fullmatch(r"[a-zA-Z][a-zA-Z0-9+\-.]+:.*\S", v)),
    "integer": lambda v: bool(re.fullmatch(r"[+-]?\d+", v)),
    "non-negative-integer": lambda v: bool(re.fullmatch(r"\+?\d+", v)),
    "positive-integer": lambda v: bool(re.fullmatch(r"\+?0*[1-9]\d*", v)),
    "string": lambda v: bool(re.fullmatch(r"\S(.*\S)?", v, re.S)),
    "boolean": lambda v: v in ("true", "false", "1", "0"),
}
for c in CS:
    if c not in target_nodes or not target_nodes[c]:
        continue
    tn = target_nodes[c]
    types = {node_type(n) for n in tn}
    if c.type in ("allowed-values", "matches") and None in types:
        add("value-constraint-on-assembly", c, f"{c.type} on {c.d.label} targets '{c.target}', which selects an assembly that has no value.")
    if c.type == "allowed-values":
        for t in types - {None}:
            val = VALIDATORS.get(t)
            if not val:
                continue
            for v, _, _ in c.enums:
                checked["enum-datatype-checks"] += 1
                if not val(v):
                    add("enum-invalid-for-datatype", c, f"Enum value '{v}' of {c.id} is not a valid {t}, the datatype of target '{c.target}', so it can never be used.")
    if c.type == "matches" and c.a.get("datatype"):
        dt = c.a["datatype"]
        if types == {dt}:
            add("matches-datatype-redundant", c, f"matches datatype '{dt}' on {c.d.label} repeats the declared datatype of its target, so it can never fail.")
    if c.type == "matches" and c.a.get("regex"):
        rx = c.a["regex"]
        try:
            re.compile(rx)
        except re.error as e:
            add("matches-regex-invalid", c, f"Regex '{rx}' is invalid ({e}).")
        # XSD/XPath character-class hyphen rule: '-' must be first, last, or part of a range
        for cls in re.findall(r"\[((?:\\.|[^\]])*)\]", rx):
            body = cls[1:] if cls.startswith("^") else cls
            toks = re.findall(r"\\.|.", body)
            i = 0
            while i < len(toks):
                if i + 2 < len(toks) and toks[i + 1] == "-":
                    i += 3
                    if i < len(toks) and toks[i] == "-" and i != len(toks) - 1:
                        add("regex-ambiguous-hyphen", c, f"Regex '{rx}' has a '-' right after a range inside [{cls}], which XSD/XPath regex treats as an error and other dialects as a literal.")
                        break
                    continue
                i += 1
    # has-cardinality vs model occurrence for simple single-step targets
    if c.type == "has-cardinality":
        alts = alt_info.get(c, [])
        mn = int(c.a.get("min-occurs", "0"))
        mx = c.a.get("max-occurs")
        mx = None if mx in (None, "unbounded") else int(mx)
        simple = all(a[0] == "path" and a[1] is None and len(a[2]) == 1 and a[2][0][1][0] == "child" and not a[2][0][1][-1] for a, _, _ in alts) and alts
        if simple:
            for ctx in contexts(c.d):
                d = ctx[2]
                kids = [k for a, _, _ in alts for k in d.kids(a[2][0][1][1])]
                model_min = sum(k.min for k in kids if k.in_choice is None)
                model_max = None if any(k.max is None for k in kids) else sum(k.max for k in kids)
                if model_max is not None and mn > model_max:
                    add("cardinality-impossible", c, f"has-cardinality on {d.label} requires at least {mn} of '{c.target}' but the model allows at most {model_max}.")
                elif model_min >= mn and (mx is None or (model_max is not None and model_max <= mx)):
                    add("cardinality-redundant", c, f"has-cardinality on {d.label} ('{c.target}', min {mn}, max {mx}) is already enforced by the model (min {model_min}, max {model_max}), so it can never fail.")
                break
    # is-unique / index whose target can select at most one node per context
    if c.type in ("is-unique", "index"):
        alts = alt_info.get(c, [])
        single = True
        for a, _, _ in alts:
            if a[0] != "path" or a[1] is not None:
                single = False
                break
            for sep, st in a[2]:
                if sep == "//" or st[0] not in ("child", "self"):
                    single = False
                    break
                if st[0] == "child":
                    ks = [k for ctxn in contexts(c.d) for k in ctxn[2].kids(st[1])] if st is a[2][0][1] else []
                    if not ks or any(k.max is None or k.max > 1 for k in ks):
                        single = False
                        break
        if single and len(alts) == 1:
            add("uniqueness-trivial", c, f"{c.type} on {c.d.label} targets '{c.target}', which selects at most one node per context, so uniqueness can never fail.")

# ------------------------------------------------------------------ reachability
for c in CS:
    d = c.d
    top = d
    if d.kind == "flag":
        owners = [o for o in m.defs if any(f.defn is d for f in o.flags)]
        ok = any(o in reachable for o in owners)
    else:
        ok = d in reachable
    if not ok:
        add("constraint-on-unreachable-definition", c, f"{c.type} is declared on {d.label}, which no document root reaches, so it is never evaluated.")

# ------------------------------------------------------------------ duplicates / similar constraints
sigs = defaultdict(list)
for c in CS:
    s = (c.d, c.type, " ".join(c.target.split()), tuple(c.kf), tuple(v for v, _, _ in c.enums), c.a.get("datatype"), c.a.get("regex"), c.a.get("test"), c.a.get("min-occurs"), c.a.get("max-occurs"), c.a.get("name"))
    sigs[s].append(c)
for s, lst in sigs.items():
    srcs = {c.src for c in lst}
    if len(srcs) > 1:
        for c in lst:
            add("duplicate-constraint", c, f"{c.type} on {c.d.label} with target '{c.target}' is declared {len(srcs)} times ({', '.join(x.id or '?' for x in lst)}).")

# same constraint body in different definitions: compare level
body = defaultdict(list)
for c in CS:
    if c.type == "allowed-values":
        continue
    s = (c.type, " ".join(c.target.split()), tuple(c.kf), c.a.get("datatype"), c.a.get("regex"), c.a.get("test"), c.a.get("name"))
    body[s].append(c)
for s, lst in body.items():
    levels = {c.level for c in lst}
    if len(levels) > 1:
        for c in lst:
            add("similar-constraints-differ-in-level", c, f"{c.type} '{c.target}' appears on {len(lst)} definitions with different levels {sorted(levels)}.")

# regex anchoring style
rx_cs = [c for c in CS if c.type == "matches" and c.a.get("regex")]
anch = {c: c.a["regex"].startswith("^") and c.a["regex"].endswith("$") for c in rx_cs}
if len(set(anch.values())) > 1:
    minority = Counter(anch.values()).most_common()[-1][0]
    for c, a in anch.items():
        add("regex-anchoring-inconsistent", c, f"Regex '{c.a['regex']}' is {'anchored with ^...$' if a else 'not anchored'}, unlike other matches regexes; under XSD/XPath whole-value matching '^'/'$' are literal or redundant, and an unanchored regex may match only a substring.")

# predicate namespace consistency: the same @name test on the same element with and without a namespace check
prop_tests = defaultdict(lambda: defaultdict(list))
for c in CS:
    if not hasattr(c, "ev"):
        continue
    for nodes_, op, vals, ns in c.ev.cmps:
        for n in nodes_:
            if n[0] == "A" and n[1][2].flag("ns") and n[2] == "name":
                for v in vals:
                    prop_tests[(n[1][2], v)][ns is not None].append(c)
for (d, v), g in prop_tests.items():
    if g.get(True) and g.get(False):
        for c in sorted(set(g[False]), key=lambda x: x.id or ""):
            add("namespace-check-inconsistent", c, f"Target '{c.target}' on {c.d.label} selects {d.name}[@name='{v}'] without a namespace check, while {len(set(g[True]))} other constraint(s) select the same name only in a given namespace.")

# enum values defined twice for the same node (always-applying lists)
for k, entries in AV.items():
    cnt = defaultdict(set)
    for e in entries:
        for v in e["vals"]:
            cnt[(v, e["ns"])].add(e["c"])
    for (v, ns), cs_ in cnt.items():
        if len({c.src for c in cs_}) > 1 and all(e["always"] for e in entries if e["c"] in cs_):
            for c in cs_:
                add("enum-defined-in-several-constraints", c, f"Value '{v}' for {k[1].name}{'/@' + k[2] if k[2] else ''} is listed by {len(cs_)} allowed-values constraints ({', '.join(sorted(x.id or '?' for x in cs_))}) that apply to the same node.")

# literal sequences differing only by case
for c in CS:
    if not hasattr(c, "ev"):
        continue
    exprs = [c.target, c.a.get("test", "")]
    for e in exprs:
        for seq in re.findall(r"\(([^()]*'[^()]*)\)", e):
            lits = re.findall(r"'([^']*)'", seq)
            low = Counter(x.lower() for x in lits)
            if any(n > 1 for n in low.values()) and len(set(lits)) == len(lits):
                add("literal-case-variants", c, f"Expression '{e}' compares against values that differ only by case ({seq.strip()}).")

# dedupe
out = []
seen = set()
for f in findings:
    key = (f["rule"], str(f.get("constraint")), f["explanation"])
    if key not in seen:
        seen.add(key)
        out.append(f)
write_json("f2.json", out)
print(dict(checked))
print(Counter(f["rule"] for f in out))
for f in out:
    print(f["rule"], "|", f.get("constraint"), "|", f["explanation"][:300])

# ------------------------------------------------------------------ values added outside a closed own list
own_extra = []
for k, entries in AV.items():
    p, d, fl = k
    own = [e for e in entries if e["closed"] and e["c"].target.strip() == "." and (e["c"].d is d if fl is None else e["c"].d.kind == "flag" and e["c"].d.name in {f.defn.name for f in d.flags if f.name == fl and f.defn})]
    if not own:
        continue
    allowed_own = set().union(*(set(e["vals"]) for e in own))
    for e in entries:
        if e in own:
            continue
        extra = sorted(set(e["vals"]) - allowed_own)
        if extra:
            own_extra.append((e["c"], d, fl, extra, own))
seen_oe = set()
for c, d, fl, extra, own in own_extra:
    key = (c.src, d.name, fl)
    if key in seen_oe:
        continue
    seen_oe.add(key)
    f = {"family": "F2", "rule": "values-outside-own-closed-list", "explanation": f"{c.id or c.type} adds {extra} for {d.name}{'/@' + fl if fl else ''}, but the definition's own closed list ({', '.join(e['c'].id or '?' for e in own)}) excludes them, which the JSON Schema enum enforces.", "constraint": c.loc(), "metaschema": {"module": c.d.short, "definition": c.d.label}}
    out.append(f)
    print(f["rule"], "|", f["constraint"], "|", f["explanation"][:300])
write_json("f2.json", out)

# ------------------------------------------------------------------ similar-constraint coverage
extra = []
# (a) is-unique(child T, keys K) used on several definitions; definitions with the same repeatable child lack it
uq = defaultdict(set)
for c in CS:
    if c.type == "is-unique" and re.fullmatch(r"[A-Za-z][\w-]*", c.target.strip()):
        uq[(c.target.strip(), tuple(c.kf))].add(c.d)
for (t, kf), ds in uq.items():
    have = [d for d in m.defs if d.kind == "assembly" and any(k.max is None or k.max > 1 for k in d.kids(t)) and d in reachable]
    covered = ds | {c.d for c in CS if c.type == "index" and c.target.strip() == t and tuple(c.kf) == kf}
    missing = [d for d in have if d not in covered]
    checked["is-unique-peer-groups"] += 1
    if len(ds) >= 3 and missing and len(ds) >= len(missing):
        for d in missing:
            extra.append({"family": "F2", "rule": "missing-peer-uniqueness-constraint", "explanation": f"{d.label} has a repeatable '{t}' child but no is-unique on '{t}' by {[k for k, _ in kf]}, which {len(ds)} other definitions with that child declare.", "metaschema": {"module": d.short, "definition": d.label}})
# (b) the same prop name checked with different datatypes
pdt = defaultdict(list)
for c in CS:
    if c.type == "matches" and c.a.get("datatype"):
        mm = re.search(r"@name\s*=\s*'([^']+)'", c.target)
        if mm and c.target.rstrip().endswith("/@value"):
            pdt[mm.group(1)].append(c)
for nm, lst in pdt.items():
    dts = {c.a["datatype"] for c in lst}
    checked["prop-datatype-groups"] += 1
    if len(dts) > 1:
        for c in lst:
            extra.append({"family": "F2", "rule": "prop-datatype-disagrees", "explanation": f"matches on {c.d.label} checks prop '{nm}' as {c.a['datatype']}, but other constraints check the same prop name as {sorted(dts - {c.a['datatype']})}.", "constraint": c.loc(), "metaschema": {"module": c.d.short, "definition": c.d.label}})
# (c) namespace URIs that are near-variants of another used URI
uris = Counter()
for c in CS:
    for e in (c.target, c.a.get("test", "")):
        for u in re.findall(r"has-oscal-namespace\(\s*\(?([^)]*)\)", e):
            uris.update(re.findall(r"'([^']*)'", u))
for c in CS:
    if c.type == "allowed-values":
        for v, _, _ in c.enums:
            if v.startswith("http"):
                uris[v] += 0
for u in list(uris):
    for w in uris:
        if u != w and uris[u] and (u.rstrip("/") == w.rstrip("/") or u.lower() == w.lower() or (len(u) > 20 and ed1(u, w))) and uris[u] < uris[w]:
            extra.append({"family": "F2", "rule": "namespace-uri-variant", "explanation": f"Namespace literal '{u}' (used {uris[u]} times) is a near-variant of '{w}' (used {uris[w]} times)."})
for f in extra:
    print(f["rule"], "|", f.get("constraint") or f.get("metaschema"), "|", f["explanation"][:300])
out.extend(extra)
write_json("f2.json", out)
print(Counter(f["rule"] for f in out))
