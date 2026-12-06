import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/part-03-python/img/'
s=Svg(1500,560,'subprocess.run: Python starts another program')
s.box(40,110,440,150,['your script','subprocess.run(','  ["df", "-h"],','  capture_output=True, text=True)'],'blue',size=20,mono=True,anchor='start')
s.arrow(480,185,580,185);s.box(580,110,280,150,['df -h','runs as a','separate process'],'orange',size=24)
s.arrow(860,185,1000,185);s.box(1000,60,440,100,['result.stdout','text it printed'],'green',size=22,mono=True)
s.box(1000,170,440,90,['result.returncode','0 = success'],'purple',size=22,mono=True)
s.text(40,330,'Pass the command as a LIST: ["df", "-h"]. Do not build a shell string from user input.',size=26,bold=True)
s.text(40,375,'check=True raises an error if the command fails.   timeout=10 stops it hanging.',size=24)
s.text(40,420,'Never use shell=True with text you did not write yourself (injection risk).',size=24,fill='#c53030')
s.save(O+'py11-subprocess.svg')
s=Svg(1500,560,'argparse: turn command-line words into named values')
s.box(40,100,560,60,'python3 check.py gpu-01 --limit 85 --verbose','grey',size=22,mono=True)
rows=[('host','positional: required','"gpu-01"'),('--limit','option with a value (default 80)','85.0'),('--verbose','flag: on if present','True')]
for i,(a,b,c) in enumerate(rows):
    y=200+i*80
    s.box(40,y,240,60,a,'blue',size=24,mono=True);s.box(300,y,560,60,b,'white',size=22);s.box(880,y,260,60,c,'green',size=24,mono=True)
s.text(40,490,'You also get  --help  for free, and clear errors when someone types it wrong.',size=26,bold=True)
s.save(O+'py11-argparse.svg')
s=Svg(1500,560,'logging instead of print')
lv=[('DEBUG','details for developers','grey'),('INFO','normal progress','blue'),('WARNING','something odd, still works','orange'),('ERROR','an operation failed','red'),('CRITICAL','the program may stop','purple')]
for i,(a,b,c) in enumerate(lv):
    y=90+i*70
    s.box(40,y,240,56,a,c,size=24,mono=True);s.text(300,y+36,b,size=24)
s.box(820,90,620,170,['logging.basicConfig(','  level=logging.INFO,','  format="%(asctime)s %(levelname)s %(message)s")'],'grey',size=19,mono=True,anchor='start')
s.text(820,300,'Messages below the level are hidden.',size=24)
s.text(820,340,'Timestamps and levels come free.',size=24)
s.text(820,380,'You can send logs to a file later',size=24);s.text(820,415,'without changing the messages.',size=24)
s.text(40,500,'print is for results the user asked for. logging is for what the program is doing.',size=26,bold=True)
s.save(O+'py11-logging.svg')
