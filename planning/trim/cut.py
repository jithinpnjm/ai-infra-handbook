#!/usr/bin/env python3
"""Delete whole sections by their starting line number (as shown by outline.py).
A section runs from its heading to the next heading of the same or higher level.
Usage: cut.py FILE LINE [LINE ...]   (line numbers refer to the ORIGINAL file; all cuts are applied together)
Also: cut.py FILE --details-keep N  -> keep only every checkpoint <details> block whose index is in the list given by --pick 1,3,5 (per whole file, 1-based)"""
import sys,re
f=sys.argv[1]
L=open(f).read().split('\n')
if len(sys.argv)>2 and sys.argv[2]=='--pick':
    keep=set(int(x) for x in sys.argv[3].split(','))
    out=[];n=0;i=0;skip=False
    while i<len(L):
        if L[i].startswith('<details'):
            n+=1; j=i
            while not L[j].startswith('</details>'): j+=1
            if n in keep: out+=L[i:j+1]
            # drop blank line following removed block
            i=j+1
            if n not in keep and i<len(L) and L[i]=='' : i+=1
            continue
        out.append(L[i]); i+=1
    open(f,'w').write('\n'.join(out)); print('details kept',len(keep),'of',n); sys.exit()
starts=sorted(int(x)-1 for x in sys.argv[2:])
inc=False;H=[]
for i,l in enumerate(L):
    if l.startswith('```'): inc=not inc
    if inc: continue
    m=re.match(r'^(#{1,6}) ',l)
    if m: H.append((i,len(m.group(1))))
dele=set()
for s in starts:
    lv=[h[1] for h in H if h[0]==s]
    if not lv: print('NOT A HEADING at line',s+1); continue
    end=len(L)
    for i,l2 in H:
        if i>s and l2<=lv[0]: end=i;break
    dele.update(range(s,end))
out=[l for i,l in enumerate(L) if i not in dele]
open(f,'w').write('\n'.join(out)); print('removed lines',len(dele),'words',sum(len(L[i].split()) for i in dele))
