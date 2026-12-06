import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/part-03-python/img/'
s=Svg(1500,480,'What happens when you run: python3 hello.py')
s.box(40,110,300,150,['hello.py','your text file','print("hi")'],'yellow',bold_first=True)
s.box(430,110,300,150,['python3','reads one line,','runs it, then the next'],'blue',bold_first=True)
s.box(820,110,300,150,['Your computer','does the work','(screen, files, network)'],'green',bold_first=True)
s.box(1210,110,250,150,['Output','hi'],'purple',bold_first=True)
s.arrow(340,185,430,185);s.arrow(730,185,820,185);s.arrow(1120,185,1210,185)
s.text(750,340,'Python reads top to bottom, one line at a time.',size=28,anchor='middle',bold=True)
s.text(750,385,'If a line fails, Python stops there. Earlier lines already ran. Later lines never run.',size=24,anchor='middle')
s.save(O+'py01-how-it-runs.svg')

s=Svg(1500,600,'A variable is a name tag stuck on a value')
s.text(60,110,'Your code',size=26,bold=True)
s.box(60,130,520,70,'count = 8','grey',mono=True)
s.box(60,215,520,70,'count = count + 1','grey',mono=True)
s.text(60,345,'Line 1: stick the tag "count" on the value 8.',size=23)
s.text(60,385,'Line 2: work out 8 + 1 = 9, then move the tag to 9.',size=23)
s.text(60,425,'The value 8 is not changed. The tag just moved.',size=23,bold=True)
s.text(700,110,'Memory',size=26,bold=True)
s.text(700,170,'After line 1',size=22,fill='#4a5560');
s.box(700,190,150,70,'8','orange',mono=True);s.box(960,190,200,60,'count','blue',mono=True);s.arrow(960,220,852,225)
s.text(700,340,'After line 2',size=22,fill='#4a5560')
s.box(700,360,150,70,'8','grey',mono=True);s.box(960,360,150,70,'9','orange',mono=True);s.box(1220,360,200,60,'count','blue',mono=True);s.arrow(1220,390,1112,395)
s.text(700,480,'8 is now unused. Python cleans it up on its own.',size=22,fill='#4a5560')
s.save(O+'py01-name-tags.svg')

s=Svg(1500,520,'The four basic kinds of value')
for i,(t,ex,c,d) in enumerate([('str','"gpu-01"','green','text'),('int','8','orange','whole number'),('float','71.5','purple','number with a point'),('bool','True','blue','yes / no')]):
    x=40+i*360
    s.box(x,110,320,90,t,c,size=34,mono=True)
    s.box(x,215,320,80,ex,'white',size=30,mono=True)
    s.text(x+160,335,d,size=26,anchor='middle')
s.text(750,430,'type(x) tells you which kind a value is.',size=28,anchor='middle',bold=True)
s.text(750,470,'The kind decides what you can do with it: you can add numbers, but not add a number to text.',size=22,anchor='middle')
s.save(O+'py01-types.svg')
