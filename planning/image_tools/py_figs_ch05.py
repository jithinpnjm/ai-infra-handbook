import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/part-03-python/img/'
s=Svg(1500,580,'Anatomy of a function')
s.box(40,110,900,230,['def classify(temp, limit=80):','    if temp > limit:','        return "HOT"','    return "OK"'],'grey',size=30,mono=True,anchor='start')
s.text(60,95,'definition (nothing runs yet)',size=22,fill='#4a5560')
notes=[('def','starts a function',125,'yellow'),('classify','the name you call it by',195,'blue'),('(temp, limit=80)','inputs; limit has a default',265,'green'),('return','hand back a value and stop',335,'orange')]
for a_,b_,y,c in notes:
    s.box(980,y-10,460,62,[a_+'  -  '+b_],c,size=22,mono=False)
s.text(60,450,'classify(86)  ->  "HOT"',size=28,mono=True,bold=True)
s.text(700,450,'classify(86, limit=90)  ->  "OK"',size=28,mono=True,bold=True)
s.text(60,500,'A function that never reaches a return gives back None.',size=24)
s.text(60,540,'Define once, call as often as you like. Name it with a verb.',size=24)
s.save(O+'py05-anatomy.svg')
s=Svg(1500,560,'Scope: names live where they are made')
s.box(40,100,640,380,['Whole file (global)','','LIMIT = 80','','def check(t):','    result = t > LIMIT     <- local','    return result','','print(result)   -> NameError'],'blue',size=24,mono=True,anchor='start')
s.box(760,100,680,160,['Inside the function','"result" exists only while check() runs.','It disappears when the function returns.'],'green',size=24,bold_first=True)
s.box(760,290,680,190,['Rules','Read a global freely.','Do not assign to a global inside a function.','Pass values in, return values out.'],'orange',size=24,bold_first=True)
s.save(O+'py05-scope.svg')
s=Svg(1500,600,'Calling a function: four ways to pass values')
rows=[('check("gpu-01", 86)','positional: matched by order','blue'),('check(host="gpu-01", temp=86)','keyword: matched by name, any order','green'),('check("gpu-01")','default used when temp is left out (def check(host, temp=70))','orange'),('check(*args, **opts)','unpack a list / a dict into arguments','purple')]
for i,(a,b,c) in enumerate(rows):
    y=100+i*115
    s.box(40,y,700,80,a,c,size=26,mono=True);s.box(780,y,680,80,b,'white',size=22)
s.text(750,580,'Never use a list or dict as a default value. Use None and create it inside.',size=24,anchor='middle',bold=True)
s.save(O+'py05-calls.svg')
