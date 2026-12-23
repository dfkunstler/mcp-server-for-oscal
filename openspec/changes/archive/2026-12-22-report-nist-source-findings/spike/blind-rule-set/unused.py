import sys; sys.path.insert(0,'/tmp/claude-1000/s/058977572149/scratchpad/blind')
from common import *
m=model()
used=set()
for d in m.defs:
    for f in d.flags:
        if f.defn: used.add(f.defn)
    for c in d.children:
        if c.defn: used.add(c.defn)
for d in m.defs:
    if d.toplevel and d not in used and not d.root_name:
        print("UNUSED", d.short, d.label, d.scope)
