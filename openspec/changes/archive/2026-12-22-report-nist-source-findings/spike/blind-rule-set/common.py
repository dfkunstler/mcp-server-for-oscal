"""Shared model loader for the blind analysis scripts.

Loads every Metaschema module tree (entities expanded) through the repo's safe loader and
builds a resolved model graph: definitions, flag slots, model children, constraints.
"""
from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from mcp_server_for_oscal.tools import metaschema_index as mi
from mcp_server_for_oscal.tools.metaschema_paths import normalize_target

ROOT = mi.BUNDLE_DIR
SCHEMA_DIR = ROOT.parent / "oscal_schemas"
OUT = Path("/tmp/claude-1000/s/058977572149/scratchpad/blind")


def nodes(n, tag=None):
    for c in n.children:
        if not isinstance(c, str) and (tag is None or c.tag == tag):
            yield c


def first(n, tag):
    return next(nodes(n, tag), None)


def text(n):
    return "".join(c if isinstance(c, str) else text(c) for c in n.children)


def ctext(n, tag):
    c = first(n, tag)
    return None if c is None else " ".join(text(c).split())


@dataclass(eq=False)
class FlagUse:
    name: str  # effective name
    defn: "Def | None"
    required: bool
    ref: str | None
    node: object


@dataclass(eq=False)
class ChildUse:
    kind: str
    name: str  # effective element name
    defn: "Def | None"
    ref: str | None
    min: int
    max: int | None  # None = unbounded
    group_as: str | None
    in_json: str | None
    in_xml: str | None  # field in-xml (UNWRAPPED / WITH_WRAPPER)
    in_choice: int | None  # choice group number
    node: object


@dataclass(eq=False)
class Def:
    module: str  # file
    short: str
    kind: str
    name: str
    scope: str  # global | local
    toplevel: bool
    node: object
    parent: "Def | None"
    as_type: str | None = None
    use_name: str | None = None
    flags: list = field(default_factory=list)
    children: list = field(default_factory=list)
    constraints: list = field(default_factory=list)  # (type, node)
    json_key: str | None = None
    json_value_key: str | None = None
    json_value_key_flag: str | None = None
    any: bool = False
    root_name: str | None = None
    default_value: str | None = None

    @property
    def label(self):
        return f"{self.kind}:{self.name}"

    def loc(self):
        return {"module": self.short, "definition": self.label}

    def path(self):
        p = []
        d = self
        while d:
            p.append(d.name)
            d = d.parent
        return "/".join(reversed(p))

    def flag(self, name):
        for f in self.flags:
            if f.name == name:
                return f
        return None

    def kids(self, name):
        return [c for c in self.children if c.name == name]


class Model:
    def __init__(self):
        allow = mi._read_allowlist(ROOT)
        self.files = mi._module_files(allow)
        self.trees = {}
        self.short = {}
        self.imports = {}
        for f in self.files:
            t = mi._load_module(ROOT, f, allow)
            if isinstance(t, mi.LoadError):
                raise SystemExit(f"load error {t}")
            self.trees[f] = t
            self.short[f] = ctext(t, "short-name")
            self.imports[f] = [i.attrs["href"] for i in nodes(t, "import")]
        self.defs: list[Def] = []
        self.globals: dict[tuple[str, str], list[Def]] = {}
        for f, t in self.trees.items():
            for c in nodes(t):
                if c.tag in ("define-assembly", "define-field", "define-flag"):
                    self._define(f, c, None)
        self.unresolved = []  # (def, kind, ref)
        for d in self.defs:
            self._resolve(d)

    def closure(self, f):
        seen = [f]
        i = 0
        while i < len(seen):
            for n in self.imports.get(seen[i], []):
                if n not in seen:
                    seen.append(n)
            i += 1
        return seen

    def _define(self, f, n, parent):
        kind = n.tag.split("-")[1]
        d = Def(
            module=f,
            short=self.short[f],
            kind=kind,
            name=n.attrs.get("name", ""),
            scope="local" if parent else n.attrs.get("scope", "global"),
            toplevel=parent is None,
            node=n,
            parent=parent,
            as_type=n.attrs.get("as-type") or (None if kind == "assembly" else "string"),
            use_name=ctext(n, "use-name"),
            root_name=ctext(n, "root-name"),
            default_value=n.attrs.get("default"),
        )
        self.defs.append(d)
        if parent is None:
            self.globals.setdefault((kind, d.name), []).append(d)
        jk = first(n, "json-key")
        if jk is not None:
            d.json_key = jk.attrs.get("flag-ref") or jk.attrs.get("flag-name")
        jv = first(n, "json-value-key")
        if jv is not None:
            d.json_value_key = " ".join(text(jv).split())
        jvf = first(n, "json-value-key-flag")
        if jvf is not None:
            d.json_value_key_flag = jvf.attrs.get("flag-ref")
        d._raw_flags = []
        d._raw_children = []
        for c in nodes(n):
            if c.tag == "define-flag":
                fd = self._define(f, c, d)
                d._raw_flags.append(("inline", fd, c))
            elif c.tag == "flag":
                d._raw_flags.append(("ref", c.attrs.get("ref"), c))
            elif c.tag == "model":
                self._model(f, c, d, None, [0])
            elif c.tag == "constraint":
                for k in nodes(c):
                    d.constraints.append((k.tag, k))
        return d

    def _model(self, f, n, d, choice, counter):
        for c in nodes(n):
            if c.tag in ("define-assembly", "define-field"):
                cd = self._define(f, c, d)
                d._raw_children.append(("inline", cd, c, choice))
            elif c.tag in ("assembly", "field"):
                d._raw_children.append(("ref", c.attrs.get("ref"), c, choice))
            elif c.tag == "choice":
                counter[0] += 1
                self._model(f, c, d, counter[0], counter)
            elif c.tag == "any":
                d.any = True

    def lookup(self, d: Def, kind, ref):
        """Resolve a ref from definition d: own module locals first, then import closure."""
        cands = self.globals.get((kind, ref), [])
        mods = self.closure(d.module)
        own = [c for c in cands if c.module == d.module]
        if own:
            return own[0], True
        vis = [c for c in cands if c.module in mods and c.scope != "local"]
        if vis:
            return vis[0], True
        if cands:
            return cands[0], False  # exists but not visible
        return None, False

    def _resolve(self, d: Def):
        for kind, x, c in d._raw_flags:
            req = c.attrs.get("required") == "yes"
            un = ctext(c, "use-name")
            if kind == "inline":
                d.flags.append(FlagUse(un or x.name, x, req, None, c))
            else:
                tgt, vis = self.lookup(d, "flag", x)
                if tgt is None or not vis:
                    self.unresolved.append((d, "flag", x, tgt))
                tgt_un = tgt.use_name if tgt else None
                d.flags.append(FlagUse(un or tgt_un or x, tgt, req, x, c))
        for kind, x, c, choice in d._raw_children:
            mo = c.attrs.get("max-occurs", "1")
            mx = None if mo == "unbounded" else int(mo)
            ga = first(c, "group-as")
            if kind == "inline":
                tgt, ref = x, None
                ga = first(c, "group-as")
                name = ctext(c, "use-name") or x.name
                ck = x.kind
            else:
                ck = c.tag
                tgt, vis = self.lookup(d, ck, x)
                if tgt is None or not vis:
                    self.unresolved.append((d, ck, x, tgt))
                ref = x
                name = ctext(c, "use-name") or (tgt.use_name if tgt and tgt.use_name else x)
            d.children.append(
                ChildUse(
                    kind=ck,
                    name=name,
                    defn=tgt,
                    ref=ref,
                    min=int(c.attrs.get("min-occurs", "0")),
                    max=mx,
                    group_as=None if ga is None else ga.attrs.get("name"),
                    in_json=None if ga is None else ga.attrs.get("in-json", "SINGLETON_OR_ARRAY"),
                    in_xml=c.attrs.get("in-xml"),
                    in_choice=choice,
                    node=c,
                )
            )

    def roots(self):
        return [d for d in self.defs if d.root_name]


_model = None


def model() -> Model:
    global _model
    if _model is None:
        _model = Model()
    return _model


def complete_schema():
    return json.loads((SCHEMA_DIR / "oscal_complete_schema.json").read_text())


def write_json(name, data):
    (OUT / name).write_text(json.dumps(data, indent=1, sort_keys=False))
