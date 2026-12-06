import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/part-03-python/img/'
# slicing
s=Svg(1500,560,'Indexing and slicing: text="gpu-node-07"')
word='gpu-node-07'
x0=100;w=110
for i,c in enumerate(word):
    s.box(x0+i*w,130,w-8,80,c,'blue' if c!='-' else 'yellow',size=34,mono=True)
    s.text(x0+i*w+(w-8)/2,250,str(i),size=24,anchor='middle',fill='#2b6cb0')
    s.text(x0+i*w+(w-8)/2,105,str(i-len(word)),size=20,anchor='middle',fill='#c53030')
s.text(40,255,'index',size=20,fill='#2b6cb0');s.text(40,105,'back',size=20,fill='#c53030')
s.text(750,330,'text[0]  ->  "g"       text[-1]  ->  "7"       text[4:8]  ->  "node"',size=28,anchor='middle',mono=True,bold=True)
s.text(750,380,'text[a:b] starts at a and stops BEFORE b.  text[:3] -> "gpu"   text[-2:] -> "07"',size=26,anchor='middle',mono=True)
s.text(750,450,'Counting starts at 0. Negative numbers count from the end.',size=28,anchor='middle')
s.save(O+'py02-slicing.svg')
# methods
s=Svg(1500,640,'Text methods: each one returns a NEW string')
rows=[('.strip()','remove spaces at both ends','"  ok  " -> "ok"'),('.lower() / .upper()','change case','"GPU" -> "gpu"'),('.split(",")','cut into a list','"a,b" -> ["a","b"]'),('",".join(list)','glue a list into text','["a","b"] -> "a,b"'),('.replace(a,b)','swap pieces','"gpu-01".replace("-","_")'),('.startswith(x)','yes/no test','"gpu-01".startswith("gpu") -> True')]
for i,(a,b,c) in enumerate(rows):
    y=100+i*80
    s.box(40,y,400,64,a,'green',size=24,mono=True)
    s.box(460,y,420,64,b,'grey',size=22)
    s.box(900,y,560,64,c,'white',size=21,mono=True)
s.text(750,610,'The original text never changes. Save the result: name = name.strip()',size=24,anchor='middle',bold=True)
s.save(O+'py02-methods.svg')
# numbers
s=Svg(1500,520,'Operators you will use every day')
ops=[('+  -  *','add, subtract, multiply','7 * 3 = 21'),('/','divide (always a float)','7 / 2 = 3.5'),('//','floor divide','7 // 2 = 3'),('%','remainder','7 % 2 = 1'),('**','power','2 ** 10 = 1024')]
for i,(a,b,c) in enumerate(ops):
    y=90+i*78
    s.box(40,y,260,62,a,'orange',size=28,mono=True);s.box(320,y,560,62,b,'grey',size=24);s.box(900,y,560,62,c,'white',size=26,mono=True)
s.text(750,500,'Use round(x, 2) for display. Never test floats with ==  (0.1 + 0.2 is not exactly 0.3).',size=24,anchor='middle',bold=True)
s.save(O+'py02-numbers.svg')
