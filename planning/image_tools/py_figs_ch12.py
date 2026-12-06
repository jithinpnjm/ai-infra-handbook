import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/part-03-python/img/'
s=Svg(1500,600,'An HTTP request and its response')
s.box(40,100,640,260,['GET /hosts/gpu-01 HTTP/1.1','Host: api.example.com','Accept: application/json','Authorization: Bearer ...','','(no body for GET)'],'blue',size=22,mono=True,anchor='start')
s.text(40,90,'REQUEST  (you send)',size=24,bold=True)
s.box(820,100,620,260,['HTTP/1.1 200 OK','Content-Type: application/json','','{"host": "gpu-01",','"temp": 71.5}'],'green',size=22,mono=True,anchor='start')
s.text(820,90,'RESPONSE  (you get back)',size=24,bold=True)
s.arrow(680,200,820,200)
items=[('method','GET read, POST create, PUT/PATCH change, DELETE remove'),('URL','where: scheme, host, path, ?query'),('status','200 ok, 404 missing, 500 server broke'),('body','usually JSON, read with json.load')]
for i,(a,b) in enumerate(items):
    y=410+i*42
    s.text(40,y,a,size=22,bold=True,mono=True);s.text(220,y,b,size=22)
s.save(O+'py12-http.svg')
s=Svg(1500,520,'Status codes: read the first digit')
g=[('2xx','success','200 OK, 201 Created','green'),('3xx','redirect','follow the new address','blue'),('4xx','YOUR mistake','400 bad input, 401/403 auth, 404 missing, 429 slow down','orange'),('5xx','THEIR mistake','500, 502, 503: retry later','red')]
for i,(a,b,c,col) in enumerate(g):
    y=90+i*100
    s.box(40,y,200,80,a,col,size=34,mono=True);s.box(260,y,260,80,b,'white',size=26);s.text(540,y+50,c,size=24)
s.text(40,500,'Retry 5xx and 429. Do not retry 400, 401, 403, 404: asking again gives the same answer.',size=24,bold=True)
s.save(O+'py12-status.svg')
s=Svg(1500,520,'Retry with backoff and jitter')
waits=[('try 1','fails','red',0),('wait ~1s','','grey',0),('try 2','fails','red',0),('wait ~2s','','grey',0),('try 3','fails','red',0),('wait ~4s','','grey',0),('try 4','works','green',0)]
for i,(a,b,c,_) in enumerate(waits):
    x=30+i*205
    s.box(x,120,185,100,[a,b] if b else [a],c,size=24)
    if i<len(waits)-1: s.arrow(x+185,170,x+205,170)
s.text(40,300,'delay = base * 2 ** attempt        (1s, 2s, 4s, 8s ...)',size=26,mono=True,bold=True)
s.text(40,350,'+ random jitter, so a thousand clients do not all retry at the same instant.',size=24)
s.text(40,400,'Give up after a maximum number of tries and raise a clear error.',size=24)
s.text(40,450,'Always set a timeout on every request.',size=24,bold=True)
s.save(O+'py12-retry.svg')
