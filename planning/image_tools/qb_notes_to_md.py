import re,glob,json,os
D='docs/prelim-handbook/question-bank/'
for f in sorted(glob.glob(D+'*.md')):
    t=open(f).read()
    t=re.sub(r'<!-- notes:[^>]*-->\n.*?<!-- /notes -->\n','',t,flags=re.S)
    def rep(m):
        name=m.group(1); np=D+'img/'+name+'.svg.notes.json'
        if not os.path.exists(np): return m.group(0)
        out=['<!-- notes:%s -->'%name,'**Notes for this figure**','']
        for box in json.load(open(np)):
            lines=[l for l in box if l.strip()]
            if len(lines)>1 and len(lines[0])<60 and not lines[0].endswith('.'):
                out.append('**%s**'%lines[0].rstrip(':')); out.append(''); lines=lines[1:]
            for l in lines: out.append('- '+l)
            out.append('')
        out.append('<!-- /notes -->')
        return m.group(0)+'\n'+'\n'.join(out)+'\n'
    t2=re.sub(r'!\[[^\]]*\]\(\./img/([a-z0-9\-]+)\.svg\)\n\n\*Figure[^\n]*\*\n',rep,t)
    if t2!=t: open(f,'w').write(t2); print('updated',os.path.basename(f))
