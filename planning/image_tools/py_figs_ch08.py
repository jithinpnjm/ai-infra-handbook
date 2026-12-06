import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/part-03-python/img/'
s=Svg(1500,560,'import: Python looks in a list of folders, in order')
s.box(40,100,380,90,['import tempcheck'],'yellow',size=28,mono=True)
s.arrow(420,145,520,145)
places=[('1. folder of your script','tempcheck.py found here -> use it','green'),('2. standard library','json, pathlib, csv ...','blue'),('3. installed packages','site-packages (pip installs here)','purple')]
for i,(a,b,c) in enumerate(places):
    y=80+i*110
    s.box(520,y,920,90,[a,b],c,size=24,bold_first=True)
s.text(40,440,'The first match wins. Never name your own file json.py or csv.py:',size=26,bold=True)
s.text(40,480,'it hides the real module. Check where it came from with  print(module.__file__)',size=24)
s.save(O+'py08-import.svg')
s=Svg(1500,560,'A small project layout')
s.box(40,90,520,420,['ops-tools/','  README.md','  requirements.txt','  .venv/            (not in git)','  tempcheck/','    __init__.py','    parse.py','    report.py','  tests/','    test_parse.py','  main.py'],'grey',size=24,mono=True,anchor='start')
notes=[('tempcheck/','a package: a folder with __init__.py that holds modules','blue'),('main.py','the entry point you run','green'),('requirements.txt','list of third-party packages and versions','orange'),('.venv/','this project\'s own private Python + packages','purple')]
for i,(a,b,c) in enumerate(notes):
    y=100+i*100
    s.box(620,y,820,80,[a,b],c,size=22,bold_first=True)
s.save(O+'py08-layout.svg')
s=Svg(1500,540,'Virtual environment: one project, one set of packages')
s.box(40,100,360,160,['Project A','needs requests 2.31'],'blue',size=26,bold_first=True)
s.box(40,300,360,160,['Project B','needs requests 2.20'],'orange',size=26,bold_first=True)
s.arrow(400,180,520,180);s.arrow(400,380,520,380)
s.box(520,100,420,160,['.venv in A','requests 2.31'],'blue',size=26,bold_first=True)
s.box(520,300,420,160,['.venv in B','requests 2.20'],'orange',size=26,bold_first=True)
s.box(1040,170,400,200,['System Python','left alone','no conflicts'],'green',size=26,bold_first=True)
s.text(40,510,'python3 -m venv .venv   then   source .venv/bin/activate   then   pip install requests',size=22,mono=True,bold=True)
s.save(O+'py08-venv.svg')
