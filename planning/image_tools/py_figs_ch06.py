import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/part-03-python/img/'
s=Svg(1500,560,'Reading and writing a file with "with"')
s.box(40,110,520,200,['with open("hosts.txt") as f:','    for line in f:','        print(line.strip())'],'grey',size=26,mono=True,anchor='start')
s.arrow(560,210,680,210);s.box(680,150,320,120,['Python opens the file','gives you f'],'blue',size=24)
s.arrow(1000,210,1100,210);s.box(1100,150,340,120,['at the end of the block','the file is closed for you'],'green',size=24)
modes=[('"r"','read (default)'),('"w"','write, erases old content'),('"a"','append to the end')]
for i,(m,d) in enumerate(modes):
    s.box(40+i*480,360,200,70,m,'yellow',size=28,mono=True);s.text(260+i*480,404,d,size=22)
s.text(40,490,'Always use with. It closes the file even when an error happens.',size=26,bold=True)
s.save(O+'py06-with.svg')
s=Svg(1500,600,'JSON and Python: the same shapes')
rows=[('{ "a": 1 }','{"a": 1}','object  <->  dict'),('[1, 2, 3]','[1, 2, 3]','array  <->  list'),('"text"','"text"','string  <->  str'),('3  /  3.5','3  /  3.5','number  <->  int / float'),('true / false','True / False','boolean  <->  bool'),('null','None','null  <->  None')]
s.text(120,100,'JSON text',size=26,bold=True);s.text(560,100,'Python value',size=26,bold=True)
for i,(a,b,c) in enumerate(rows):
    y=125+i*70
    s.box(40,y,380,56,a,'orange',size=24,mono=True);s.arrow(420,y+28,480,y+28);s.box(480,y,380,56,b,'blue',size=24,mono=True);s.text(900,y+36,c,size=24)
s.text(40,580,'json.loads(text) -> Python     json.dumps(value) -> text     json.load / json.dump use files',size=22,mono=True)
s.save(O+'py06-json.svg')
s=Svg(1500,520,'pathlib: build paths with / instead of gluing text')
s.box(40,110,700,230,['from pathlib import Path','','base = Path("/var/log")','p = base / "gpu" / "node1.log"'],'grey',size=26,mono=True,anchor='start')
items=[('p.name','node1.log'),('p.stem','node1'),('p.suffix','.log'),('p.parent','/var/log/gpu'),('p.exists()','True or False'),('p.read_text()','whole file as text')]
for i,(a,b) in enumerate(items):
    y=100+i*60
    s.box(800,y,260,48,a,'blue',size=22,mono=True);s.text(1080,y+32,b,size=22)
s.text(40,420,'Path objects work on Mac, Linux and Windows the same way.',size=26,bold=True)
s.save(O+'py06-pathlib.svg')
