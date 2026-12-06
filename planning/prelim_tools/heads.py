import sys,re
# usage: heads.py chapter.md  -> numbered headings (## and ###) with word counts, ignoring code fences
f=sys.argv[1]
lines=open(f).read().split('\n')
heads=[];infence=False
for i,l in enumerate(lines):
    if l.startswith('```'): infence=not infence
    if not infence and re.match(r'^#{2,3} ',l): heads.append((i,l))
heads.append((len(lines),'END'))
for n,(i,l) in enumerate(heads[:-1]):
    w=sum(len(x.split()) for x in lines[i:heads[n+1][0]])
    print(f"{n:3d} L{i+1:<5d} {w:6d}  {l}")
