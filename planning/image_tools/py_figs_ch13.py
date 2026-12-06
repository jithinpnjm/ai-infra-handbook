import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/part-03-python/img/'
s=Svg(1500,560,'One at a time vs together (4 checks, 0.2 s each)')
s.text(40,110,'One after another: 0.8 s',size=26,bold=True)
cols=['blue','green','orange','purple']
for i in range(4): s.box(40+i*180,130,170,60,'check %d'%(i+1),cols[i],size=22)
s.text(40,290,'Threads working together: about 0.2 s',size=26,bold=True)
for i in range(4): s.box(40,310+i*52,170,44,'check %d'%(i+1),cols[i],size=20)
s.text(260,350,'Waiting for the network (I/O) wastes no CPU,',size=24);s.text(260,390,'so many waits can overlap.',size=24)
s.text(260,460,'ThreadPoolExecutor(max_workers=4).map(check, hosts)',size=24,mono=True,bold=True)
s.save(O+'py13-timeline.svg')
s=Svg(1500,560,'Which tool for which job?')
cols=[('Threads','waiting on network, files, subprocess','ThreadPoolExecutor','blue'),('asyncio','thousands of connections, one thread','async def / await','green'),('Processes','heavy number crunching on all CPU cores','ProcessPoolExecutor','orange')]
for i,(a,b,c,col) in enumerate(cols):
    x=40+i*480
    s.box(x,100,440,90,a,col,size=32,bold_first=True)
    s.box(x,200,440,110,b.split(', ') if False else [b],'white',size=22)
    s.box(x,320,440,70,c,'grey',size=22,mono=True)
s.text(40,440,'Start without concurrency. Add it only when something is measurably too slow.',size=26,bold=True)
s.text(40,485,'Python threads do not speed up pure calculation (the GIL). Processes do.',size=24)
s.save(O+'py13-choose.svg')
s=Svg(1500,560,'A race condition and the lock that fixes it')
s.box(40,100,640,200,['count = count + 1   done by 2 threads','','T1 reads 5        T2 reads 5','T1 writes 6       T2 writes 6','result 6, but should be 7'],'red',size=22,anchor='start')
s.box(760,100,680,200,['with lock:','    count = count + 1','','only one thread inside at a time','result is always right'],'green',size=22,mono=True,anchor='start')
s.text(40,370,'Shared data + several threads = protect it with a Lock, or avoid sharing.',size=26,bold=True)
s.text(40,420,'Best: let each worker return its own result, and combine them in one place.',size=24)
s.text(40,470,'pool.map and futures do exactly that, so you rarely need a lock.',size=24)
s.save(O+'py13-race.svg')
