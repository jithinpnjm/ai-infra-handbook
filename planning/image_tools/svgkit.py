"""Tiny SVG helper for the Python rewrite. Consistent palette, large readable text."""
from xml.sax.saxutils import escape as E
PAL={'blue':('#e3eefc','#2b6cb0'),'green':('#e3f4e8','#207448'),'orange':('#fdeedc','#c2701a'),'purple':('#efe8fa','#6b46c1'),
     'red':('#fde8e8','#c53030'),'grey':('#f1f3f2','#4a5560'),'yellow':('#fff7d6','#b7791f'),'white':('#ffffff','#4a5560')}
class Svg:
    def __init__(s,w,h,title,desc=''):
        s.w,s.h=w,h;s.o=[]
        s.head='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" font-family="Helvetica, Arial, sans-serif">\n<title>%s</title>\n<desc>%s</desc>\n<defs><marker id="ar" markerUnits="userSpaceOnUse" markerWidth="18" markerHeight="18" refX="16" refY="9" orient="auto"><path d="M0,0 L18,9 L0,18 z" fill="#4a5560"/></marker></defs>\n<rect width="%d" height="%d" fill="#fbfcfb"/>\n'%(w,h,w,h,E(title),E(desc or title),w,h)
        s.text(w/2,46,title,size=34,bold=True,anchor='middle',fill='#26302b')
    def text(s,x,y,t,size=24,bold=False,anchor='start',fill='#26302b',mono=False):
        t=t.replace('  ','\u00a0\u00a0')
        fam=' font-family="Menlo, Consolas, monospace"' if mono else ''
        s.o.append('<text x="%s" y="%s" font-size="%d" fill="%s" text-anchor="%s"%s%s>%s</text>'%(x,y,size,fill,anchor,' font-weight="bold"' if bold else '',fam,E(t)))
    def box(s,x,y,w,h,lines,color='blue',size=24,mono=False,bold_first=False,anchor='middle'):
        f,st=PAL[color]
        s.o.append('<rect x="%s" y="%s" width="%s" height="%s" rx="12" fill="%s" stroke="%s" stroke-width="3"/>'%(x,y,w,h,f,st))
        if isinstance(lines,str): lines=[lines]
        lh=size*1.35; y0=y+h/2-(len(lines)-1)*lh/2+size*0.35
        for i,l in enumerate(lines):
            tx=x+w/2 if anchor=='middle' else x+18
            s.text(tx,y0+i*lh,l,size=size,bold=(bold_first and i==0),anchor=anchor,mono=mono)
    def arrow(s,x1,y1,x2,y2,label='',dy=-10):
        s.o.append('<line x1="%s" y1="%s" x2="%s" y2="%s" stroke="#4a5560" stroke-width="4" marker-end="url(#ar)"/>'%(x1,y1,x2,y2))
        if label:
            if x1==x2: s.text(x1+14,(y1+y2)/2+6,label,size=20,anchor='start',fill='#4a5560')
            else: s.text((x1+x2)/2,(y1+y2)/2+dy,label,size=20,anchor='middle',fill='#4a5560')
    def save(s,path):
        open(path,'w').write(s.head+'\n'.join(s.o)+'\n</svg>\n')
