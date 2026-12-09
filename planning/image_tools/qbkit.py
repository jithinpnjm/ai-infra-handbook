"""svgkit variant for the question bank: bigger text, long note boxes moved out to markdown, auto height."""
import svgkit, re
BOOST=1.18
class Svg(svgkit.Svg):
    def __init__(s,w,h,title,desc=''):
        s.notes=[]; s.maxy=100
        super().__init__(w,h,title,desc)
    def _t(s,y): s.maxy=max(s.maxy,y)
    def text(s,x,y,t,size=24,bold=False,anchor='start',fill='#26302b',mono=False):
        s._t(y+10); super().text(x,y,t,size,bold,anchor,fill,mono)
    def box(s,x,y,w,h,lines,color='blue',size=24,mono=False,bold_first=False,anchor='middle'):
        L=[lines] if isinstance(lines,str) else list(lines)
        if anchor=='start' and size<=19 and len(L)>=3 and h>=100 and ((color=='grey' and y>=300) or (color=='blue' and y>=550)):
            s.notes.append(L); return
        if size<=21:
            cw=0.62 if mono else 0.56
            longest=max((len(l) for l in L),default=1)
            fit=int((w-34)/(cw*longest)) if anchor=='middle' else int((w-40)/(cw*longest))
            size=max(size,min(round(size*BOOST),fit))
        s._t(y+h); super().box(x,y,w,h,lines,color,size,mono,bold_first,anchor)
    def arrow(s,x1,y1,x2,y2,label='',dy=-10):
        s._t(max(y1,y2)+6); super().arrow(x1,y1,x2,y2,label,dy)
    def save(s,path):
        H=int(s.maxy+34)
        s.head=re.sub(r'viewBox="0 0 (\d+) \d+" width="(\d+)" height="\d+"',lambda m:'viewBox="0 0 %s %d" width="%s" height="%d"'%(m.group(1),H,m.group(2),H),s.head,1)
        s.head=re.sub(r'<rect width="(\d+)" height="\d+" fill="#fbfcfb"/>',lambda m:'<rect width="%s" height="%d" fill="#fbfcfb"/>'%(m.group(1),H),s.head,1)
        super().save(path)
        import json
        if s.notes: open(path+'.notes.json','w').write(json.dumps(s.notes))
