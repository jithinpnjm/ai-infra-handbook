import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/part-03-python/img/'
s=Svg(1500,560,'A list: ordered boxes you can change')
items=['"gpu-01"','"gpu-02"','"gpu-03"']
for i,t in enumerate(items):
    s.box(120+i*300,120,280,80,t,'blue',size=26,mono=True);s.text(260+i*300,235,'[%d]'%i,size=26,anchor='middle',mono=True,fill='#2b6cb0')
s.text(60,170,'hosts',size=26,bold=True,mono=True)
ops=[('hosts.append("gpu-04")','add to the end'),('hosts.remove("gpu-02")','remove by value'),('hosts.pop()','remove and return the last'),('hosts.sort()','sort in place'),('len(hosts)','how many items')]
for i,(a,b) in enumerate(ops):
    y=290+i*50
    s.text(60,y,a,size=24,mono=True,bold=True);s.text(560,y,b,size=24)
s.save(O+'py03-list.svg')
s=Svg(1500,560,'A dictionary: look things up by key')
s.text(60,110,'gpu = {"host": "gpu-07", "temp": 91.5, "ok": False}',size=26,mono=True,bold=True)
keys=[('"host"','"gpu-07"','blue'),('"temp"','91.5','orange'),('"ok"','False','green')]
for i,(k,v,c) in enumerate(keys):
    y=170+i*95
    s.box(160,y,260,70,k,'yellow',size=26,mono=True);s.arrow(420,y+35,560,y+35);s.box(560,y,260,70,v,c,size=26,mono=True)
s.text(900,225,'gpu["temp"]  ->  91.5',size=28,mono=True,bold=True)
s.text(900,275,'gpu.get("rack", "?")  ->  "?"',size=26,mono=True)
s.text(900,325,'gpu["rack"]  ->  KeyError',size=26,mono=True,fill='#c53030')
s.text(750,500,'Key on the left finds the value on the right. Keys are unique.',size=26,anchor='middle',bold=True)
s.save(O+'py03-dict.svg')
s=Svg(1500,600,'Which collection should I use?')
s.box(560,90,380,80,'What do I have?','grey',size=28,bold_first=True)
cols=[('list','ordered items\nthat can change','blue','[1, 2, 3]'),('tuple','a fixed group\nthat never changes','purple','("gpu-01", 8)'),('dict','name -> value\nlookup','green','{"a": 1}'),('set','unique items,\nfast "is it in?"','orange','{1, 2, 3}')]
for i,(n,d,c,e) in enumerate(cols):
    x=40+i*360
    s.arrow(750,170,x+160,230)
    s.box(x,230,320,90,n,c,size=34,mono=True)
    s.box(x,330,320,90,d.split('\n'),'white',size=23)
    s.box(x,430,320,70,e,'grey',size=26,mono=True)
s.save(O+'py03-choose.svg')
