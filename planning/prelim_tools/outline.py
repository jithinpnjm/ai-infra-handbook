import sys,re
f=sys.argv[1]; minw=int(sys.argv[2]) if len(sys.argv)>2 else 0
L=open(f).read().split('\n'); fence=False; hs=[]
for i,l in enumerate(L):
    if l.startswith('```'): fence=not fence
    if not fence and re.match(r'#{2,4} ',l): hs.append(i)
hs.append(len(L))
for a,b in zip(hs,hs[1:]):
    # words until next heading of any level
    w=len(' '.join(L[a+1:b]).split())
    if w>=minw or L[a].startswith('## '): print(f"{a+1:5d} {w:5d} {L[a][:90]}")
