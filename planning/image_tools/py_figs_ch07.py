import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/part-03-python/img/'
s=Svg(1500,620,'try / except / else / finally: which part runs when')
s.box(40,100,300,90,['try:','risky code'],'blue',size=26,bold_first=True)
s.arrow(340,145,460,100,'no error',dy=-12);s.arrow(340,145,460,245,'error!',dy=16)
s.box(460,60,320,80,['else:','only if no error'],'green',size=24,bold_first=True)
s.box(460,205,320,80,['except SomeError:','handle it'],'red',size=24,bold_first=True)
s.arrow(780,100,920,190);s.arrow(780,245,920,215)
s.box(920,160,520,90,['finally:','always runs (cleanup)'],'purple',size=26,bold_first=True)
s.text(40,360,'Only catch errors you expect and can handle.',size=28,bold=True)
s.text(40,410,'Catch the specific type:   except ValueError:     not just   except:',size=26,mono=True)
s.text(40,460,'If nothing catches the error, Python prints a traceback and stops.',size=26)
s.text(40,510,'raise ValueError("bad temp")   lets YOUR code signal a problem.',size=26,mono=True)
s.save(O+'py07-try.svg')
s=Svg(1500,640,'The errors you will meet most often')
rows=[('ValueError','right type, bad value','int("abc")','orange'),('TypeError','wrong type for the operation','"8" + 1','orange'),('KeyError','dict key missing','d["rack"]','blue'),('IndexError','list position missing','items[9]','blue'),('FileNotFoundError','no such file','open("x.txt")','red'),('NameError','name not defined','print(oops)','purple'),('ZeroDivisionError','divided by zero','5 / 0','grey')]
for i,(a,b,c,col) in enumerate(rows):
    y=90+i*76
    s.box(40,y,420,60,a,col,size=24,mono=True);s.box(480,y,500,60,b,'white',size=24);s.box(1000,y,440,60,c,'grey',size=24,mono=True)
s.save(O+'py07-types.svg')
s=Svg(1500,560,'How to read a traceback: start at the bottom')
s.box(40,100,1000,360,['Traceback (most recent call last):','  File "check.py", line 9, in <module>','    report(load("hosts.json"))','  File "check.py", line 4, in load','    return json.load(open(path))','FileNotFoundError: hosts.json'],'grey',size=24,mono=True,anchor='start')
s.box(1080,100,360,80,['3. Upper lines','the path of calls'],'blue',size=22,bold_first=True)
s.box(1080,210,360,80,['2. The last file line','where it actually failed'],'orange',size=22,bold_first=True)
s.box(1080,320,360,80,['1. Last line: READ FIRST','error type + reason'],'red',size=22,bold_first=True)
s.text(40,510,'Read the last line first, then the last "File" line above it.',size=26,bold=True)
s.save(O+'py07-traceback.svg')
