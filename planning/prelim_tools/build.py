#!/usr/bin/env python3
"""build.py SPEC.json : carve verbatim sections out of original chapters.
Spec: list of outputs: {out,id,title,label,pos,desc,chapters:[{file,title,drop:[heading idx...]}]}
Heading idx as printed by heads.py (## and ### outside code fences). Dropping an H2 drops its H3 children.
Original text is copied unchanged; only image lines, figure captions and dropped sections are removed.
Source H1 becomes H2; H2->H3; H3->H4."""
import sys,re,json,os
ROOT='/Users/jithinpjoseph/Documents/GitHub/ai-infra-handbook/docs/'
def heads(lines):
    hs=[];fence=False
    for i,l in enumerate(lines):
        if l.startswith('```'): fence=not fence
        if not fence and re.match(r'^#{2,3} ',l): hs.append(i)
    return hs
GLOBAL=['Why this matters','Prerequisites and outcomes','AI-infrastructure patterns','AI patterns','Hands-on lab','Exercises','Sources and review notes','Kernel background reference','What the container run showed','Connections to the rest of the handbook']
def carve(path,drop):
    s=open(path).read()
    if s.startswith('---'): s=s.split('---',2)[2]
    lines=s.split('\n')
    hs=heads(lines)
    skip=set()
    idx=[]
    for n,i in enumerate(hs):
        t=lines[i].lstrip('# ').strip()
        if any(g in t for g in GLOBAL): idx.append(n)
        for d in drop:
            if isinstance(d,str) and d in t: idx.append(n)
            elif isinstance(d,int) and d==n: idx.append(n)
    for n in sorted(set(idx)):
        i=hs[n]; lvl=2 if lines[i].startswith('## ') else 3
        j=len(lines)
        for m in hs[n+1:]:
            lv=2 if lines[m].startswith('## ') else 3
            if lv<=lvl: j=m;break
        skip.update(range(i,j))
    out=[];fence=False
    for i,l in enumerate(lines):
        if i in skip: continue
        if l.startswith('```'): fence=not fence
        if not fence:
            if l.startswith('!['): continue
            if re.match(r'^\*Figure[^*]*\*\s*$',l) or re.match(r'^\*Figure ',l): continue
            if l.startswith('# '): l='## '+l[2:]
            elif l.startswith('## '): l='### '+l[3:]
            elif l.startswith('### '): l='#### '+l[4:]
        out.append(l)
    # drop metadata table right after H1
    k=0
    while k<len(out) and not out[k].startswith('## '): k+=1
    k+=1
    while k<len(out) and (out[k].strip()=='' ): k+=1
    j=k
    while j<len(out) and out[j].startswith('|'): j+=1
    if j>k: del out[k:j]
    t='\n'.join(out)
    t=re.sub(r'\n{3,}','\n\n',t)
    return t.strip()+'\n'
for spec in json.load(open(sys.argv[1])):
    body=[]
    for ch in spec['chapters']:
        body.append(carve(ROOT+ch['file'],ch.get('drop',[])))
    fm=f'---\nid: "{spec["id"]}"\ntitle: "{spec["title"]}"\nsidebar_label: "{spec["label"]}"\nsidebar_position: {spec["pos"]}\ndescription: "{spec["desc"]}"\n---\n\n# {spec["title"]}\n\n'
    p=ROOT+'prelim-handbook/'+spec['out']
    os.makedirs(os.path.dirname(p),exist_ok=True)
    open(p,'w').write(fm+'\n'.join(body))
    print(spec['out'],len((fm+'\n'.join(body)).split()),'words')
