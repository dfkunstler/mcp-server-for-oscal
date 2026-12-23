import json
from collections import Counter
B='/tmp/claude-1000/s/058977572149/scratchpad/blind/'
allf=[]
for n in ('f1','f2','f3'):
    for f in json.load(open(B+n+'.json')):
        f.pop('files',None)
        allf.append(f)
json.dump(allf, open(B+'findings.json','w'), indent=1)
c=Counter((f['family'],f['rule']) for f in allf)
for k,v in sorted(c.items()): print(k[0],k[1],v)
print(len(allf))
