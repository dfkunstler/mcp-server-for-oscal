"""Minimal Metapath (XPath subset) parser and structural evaluator over the model graph."""
from __future__ import annotations

import re

TOK = re.compile(
    r"""\s*(?:
    (?P<str>'(?:[^']|'')*'|"(?:[^"]|"")*")|
    (?P<num>\d+(?:\.\d+)?)|
    (?P<op>//|::|!=|<=|>=|\.\.|[/\[\]\(\),|=<>@*$.+-])|
    (?P<name>[A-Za-z_][A-Za-z0-9_.\-]*(?::[A-Za-z_][A-Za-z0-9_.\-]*)?)
    )""",
    re.X,
)
KEYWORD_OPS = {"and", "or", "eq", "ne", "lt", "le", "gt", "ge", "div", "mod"}


class ParseError(Exception):
    pass


def tokenize(s):
    pos = 0
    out = []
    s = s.rstrip()
    while pos < len(s):
        m = TOK.match(s, pos)
        if not m or m.end() == pos:
            raise ParseError(f"bad char at {pos}: {s[pos:pos+10]!r}")
        pos = m.end()
        for k in ("str", "num", "op", "name"):
            if m.group(k) is not None:
                v = m.group(k)
                if k == "str":
                    v = v[1:-1].replace(v[0] * 2, v[0])
                # a name immediately followed by '-' was absorbed; fine
                out.append((k, v))
                break
    out.append(("eof", None))
    return out


class Parser:
    def __init__(self, s):
        self.s = s
        self.t = tokenize(s)
        self.i = 0

    def peek(self, o=0):
        return self.t[self.i + o]

    def next(self):
        tok = self.t[self.i]
        self.i += 1
        return tok

    def accept(self, kind, val=None):
        tok = self.peek()
        if tok[0] == kind and (val is None or tok[1] == val):
            self.i += 1
            return tok
        return None

    def expect(self, kind, val=None):
        tok = self.accept(kind, val)
        if tok is None:
            raise ParseError(f"expected {val or kind} got {self.peek()} in {self.s!r}")
        return tok

    def parse(self):
        e = self.expr()
        if self.peek()[0] != "eof":
            raise ParseError(f"trailing {self.peek()} in {self.s!r}")
        return e

    def expr(self):
        items = [self.or_()]
        while self.accept("op", ","):
            items.append(self.or_())
        return items[0] if len(items) == 1 else ("seq", items)

    def or_(self):
        items = [self.and_()]
        while self.peek() == ("name", "or"):
            self.next()
            items.append(self.and_())
        return items[0] if len(items) == 1 else ("or", items)

    def and_(self):
        items = [self.cmp()]
        while self.peek() == ("name", "and"):
            self.next()
            items.append(self.cmp())
        return items[0] if len(items) == 1 else ("and", items)

    def cmp(self):
        left = self.add()
        tok = self.peek()
        if (tok[0] == "op" and tok[1] in ("=", "!=", "<", ">", "<=", ">=")) or (
            tok[0] == "name" and tok[1] in ("eq", "ne", "lt", "le", "gt", "ge")
        ):
            self.next()
            right = self.add()
            return ("cmp", tok[1], left, right)
        return left

    def add(self):
        left = self.union()
        while self.peek() in (("op", "+"), ("op", "-")) :
            op = self.next()[1]
            left = ("arith", op, left, self.union())
        return left

    def union(self):
        items = [self.path()]
        while self.accept("op", "|"):
            items.append(self.path())
        return items[0] if len(items) == 1 else ("union", items)

    def path(self):
        steps = []
        absolute = None
        if self.peek() == ("op", "/"):
            self.next()
            absolute = "/"
        elif self.peek() == ("op", "//"):
            self.next()
            absolute = "//"
        steps.append(("", self.step()))
        while self.peek() in (("op", "/"), ("op", "//")):
            sep = self.next()[1]
            steps.append((sep, self.step()))
        if absolute is None and len(steps) == 1 and steps[0][1][0] in ("lit", "num", "call", "var", "paren") and not steps[0][1][-1]:
            return steps[0][1][:-1] if steps[0][1][0] != "paren" else steps[0][1][1]
        return ("path", absolute, steps)

    def step(self):
        tok = self.peek()
        if tok == ("op", "."):
            self.next()
            node = ("self",)
        elif tok == ("op", ".."):
            self.next()
            node = ("parent",)
        elif tok == ("op", "@"):
            self.next()
            if self.accept("op", "*"):
                node = ("attr", "*")
            else:
                node = ("attr", self.expect("name")[1])
        elif tok == ("op", "*"):
            self.next()
            node = ("child", "*")
        elif tok[0] == "str":
            self.next()
            node = ("lit", tok[1])
        elif tok[0] == "num":
            self.next()
            node = ("num", tok[1])
        elif tok == ("op", "$"):
            self.next()
            node = ("var", self.expect("name")[1])
        elif tok == ("op", "("):
            self.next()
            if self.accept("op", ")"):
                node = ("paren", ("seq", []))
            else:
                e = self.expr()
                self.expect("op", ")")
                node = ("paren", e)
        elif tok[0] == "name":
            self.next()
            if self.peek() == ("op", "("):
                self.next()
                args = []
                if not self.accept("op", ")"):
                    args.append(self.or_())
                    while self.accept("op", ","):
                        args.append(self.or_())
                    self.expect("op", ")")
                node = ("call", tok[1], args)
            elif self.peek() == ("op", "::"):
                self.next()
                nm = self.expect("name")[1] if not self.accept("op", "*") else "*"
                node = ("axis", tok[1], nm)
            else:
                node = ("child", tok[1])
        else:
            raise ParseError(f"unexpected {tok} in {self.s!r}")
        preds = []
        while self.accept("op", "["):
            preds.append(self.expr())
            self.expect("op", "]")
        return node + (preds,)


def parse(s):
    return Parser(s).parse()
