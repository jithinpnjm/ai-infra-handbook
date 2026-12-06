import sys,json,re
D='../../docs/prelim-handbook/'
def trim(path,cuts):
    L=open(D+path).read().split('\n'); out=[]; fence=False; skip=None; hit=set()
    for l in L:
        if l.startswith('```'): fence=not fence
        m=None if fence else re.match(r'(#{2,4}) ',l)
        if m:
            lvl=len(m.group(1))
            if skip is not None and lvl<=skip: skip=None
            if skip is None:
                for c in cuts:
                    if (c.startswith('re:') and re.match(c[3:],l)) or (not c.startswith('re:') and l.startswith(c)): skip=lvl; hit.add(c); break
        if skip is None: out.append(l)
    open(D+path,'w').write('\n'.join(out))
    miss=[c for c in cuts if c not in hit]
    print(path,'removed',len(L)-len(out),'lines','MISSED:' if miss else '',miss or '')
spec=json.load(open(sys.argv[1]))
for p,c in spec.items(): trim(p,c)
