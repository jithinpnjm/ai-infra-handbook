import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/part-03-python/img/'
s=Svg(1500,600,'gpucheck: how the pieces fit')
s.box(40,110,300,110,['readings.txt','host temp util'],'yellow',size=24,bold_first=True)
s.arrow(340,165,440,165)
s.box(440,90,360,150,['cli.py','options, logging,','exit code'],'blue',size=24,bold_first=True)
s.arrow(800,140,900,110);s.arrow(800,190,900,260)
s.box(900,60,540,110,['report.py: load()','bad lines become problems'],'green',size=22,bold_first=True)
s.box(900,210,540,110,['report.py: summarise()','counts + hottest'],'green',size=22,bold_first=True)
s.arrow(1170,170,1170,210)
s.box(900,350,540,110,['models.py: Reading','parse() and level()'],'purple',size=22,bold_first=True)
s.arrow(1170,320,1170,350)
s.box(40,350,760,110,['tests/test_gpucheck.py','checks parse, edges, bad lines, summary, exit codes'],'orange',size=22,bold_first=True)
s.text(40,520,'Each file has one job. The CLI is thin. The logic is plain functions and a small dataclass.',size=24,bold=True)
s.save(O+'py16-design.svg')
s=Svg(1500,420,'What a CI pipeline does on every push')
steps=[('git push','you','grey'),('install','venv + pip','blue'),('lint','ruff / style','purple'),('test','pytest','green'),('build','package or image','orange'),('report','pass or fail','red')]
for i,(a,b,c) in enumerate(steps):
    x=30+i*240
    s.box(x,110,210,120,[a,b],c,size=24,bold_first=True)
    if i<len(steps)-1: s.arrow(x+210,170,x+240,170)
s.text(40,320,'If any step fails, the change is blocked before it reaches production.',size=26,bold=True)
s.text(40,365,'Your tests from chapter 14 are what makes the green tick mean something.',size=24)
s.save(O+'py16-ci.svg')
s=Svg(1500,560,'Where to go next')
r=[('Practice','solve the problems in the practice chapters, then build your own tool','blue'),('Read','the Reference chapters in this Part, when you hit a "why does it do that?"','purple'),('Use','Python in the Linux, Kubernetes and GPU parts: kubectl wrappers, exporters, log tools','green'),('Share','code review your scripts with a teammate; ask them to break your tests','orange')]
for i,(a,b,c) in enumerate(r):
    y=90+i*105
    s.box(40,y,260,80,a,c,size=30,bold_first=True);s.box(320,y,1120,80,b,'white',size=24)
s.save(O+'py16-next.svg')
