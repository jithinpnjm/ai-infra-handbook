import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/prelim-handbook/question-bank/img/'
# kubectl connection flow
s=Svg(1500,1215,'What happens when you run kubectl apply: the connection flow')
steps=[
('1','kubeconfig','kubectl reads ~/.kube/config (or $KUBECONFIG)','clusters = server URL + CA data;  users = cert, token or exec plugin||contexts = cluster + user + namespace;  current-context picks one','grey',''),
('2','DNS','resolve the API server name (skipped if the URL is an IP)','getent hosts api.example.com','blue','no such host'),
('3','TCP','connect to port 6443 (or 443 on a load balancer)','SYN, SYN-ACK, ACK; route, firewall, security group','orange','i/o timeout = dropped; refused = nothing listening'),
('4','TLS + CA check','handshake with SNI; server sends its certificate','client verifies: chain signed by the CA in kubeconfig, name matches a SAN, not expired','purple','x509: unknown authority / not valid for name / expired'),
('5','Authentication','who are you? client certificate (CN=user, O=group), bearer token or OIDC/exec token','sent inside the encrypted HTTP/2 request','green','401 Unauthorized'),
('6','Discovery + request','GET /api, /apis (cached in ~/.kube/cache), then PATCH or POST','/apis/apps/v1/namespaces/NS/deployments','blue','404 = wrong kind or version'),
('7','API server pipeline','RBAC -> mutating admission -> validation -> validating admission','can this user do this verb on this resource?','yellow','403 Forbidden / admission denied'),
('8','etcd + response','object written to etcd, API returns 200/201','controllers, scheduler and kubelets react by watching','red','etcd slow or full: timeouts')]
y=80
for n,t,a,b,c,err in steps:
    s.box(30,y,70,110,n,c,size=30,bold_first=True)
    s.box(110,y,260,110,t,c,size=22,bold_first=True)
    s.box(380,y,640,110,[a]+b.split('||'),'white',size=15)
    s.box(1030,y,440,110,['If it fails:',err] if err else ['No network call yet','local file read'],'red' if err else 'grey',size=16,bold_first=True)
    if n!='8': s.arrow(65,y+110,65,y+135)
    y+=137
s.text(40,1175,'Debug: kubectl config view --minify;  kubectl -v=8 get pods;  openssl s_client -connect HOST:6443 -showcerts',size=16,mono=True)
s.text(40,1200,'kubectl auth can-i create deployments;  curl -k https://HOST:6443/readyz',size=16,mono=True)
s.save(O+'qb-basics-kubectl.svg')
# uptime and performance
s=Svg(1500,1000,'uptime and how to measure system performance')
s.box(30,80,700,180,['$ uptime','10:42:07 up 41 days, 3:12,  2 users,  load average: 6.20, 3.10, 1.40','','time | how long since boot | users | load: 1, 5, 15 minute averages'],'grey',size=17,mono=False,bold_first=True,anchor='start')
s.box(760,80,710,180,['Reading load average','Compare with the CPU count (nproc). Load 6 on 8 cores = fine; on 2 cores = queueing.','1 > 5 > 15 (rising): getting worse. 1 < 15: recovering.','It counts runnable tasks AND tasks in uninterruptible I/O wait (state D),','so high load with idle CPU usually means a disk or NFS problem.'],'blue',size=16,bold_first=True,anchor='start')
s.text(40,305,'Measure every resource with USE: Utilisation, Saturation, Errors',size=24,bold=True,fill='#2b6cb0')
cols=[('CPU','blue',['U: top, mpstat (us sy idle)','S: load > cores, vmstat r, PSI','E: rare; check throttling','cpu.stat nr_throttled']),
('Memory','green',['U: free -h (available)','S: vmstat si/so (swapping)','E: dmesg OOM kills','PSI memory']),
('Disk','orange',['U: iostat -x %util','S: await, aqu-sz, PSI io','E: dmesg I/O errors, smartctl','df -h and df -i']),
('Network','purple',['U: sar -n DEV, ip -s link','S: drops, retransmits, ss -s','E: ethtool -S errors','nstat, conntrack -S'])]
x=30
for t,c,items in cols:
    s.box(x,330,350,56,t,c,size=21,bold_first=True)
    for i,it in enumerate(items): s.text(x+8,420+i*34,it,size=17)
    x+=365
s.text(40,580,'Measure a service with the four golden signals (or RED)',size=24,bold=True,fill='#c2701a')
g=[('Latency','p50, p95, p99 (not the average);\nsplit success and error latency','orange'),('Traffic','requests per second,\nbytes per second','blue'),('Errors','5xx rate, failed jobs,\ntimeouts','red'),('Saturation','queue depth, CPU/memory\nheadroom, GPU utilisation','purple')]
x=30
for a,b,c in g:
    s.box(x,605,350,120,[a]+b.split('\n'),c,size=18,bold_first=True);x+=365
s.box(30,760,1440,220,['Quick order: uptime -> dmesg -T | tail -> vmstat 1 -> mpstat -P ALL 1 -> pidstat 1 -> iostat -xz 1 -> free -h -> sar -n DEV 1 -> top. Find the saturated resource, then the process.','Uptime facts: uptime -p (pretty), cat /proc/uptime (seconds), who -b or last reboot (when it booted). Uptime resetting means a reboot or crash.','Always compare with a baseline ("what is normal for this box?") and with the time something changed.','Availability maths: 99.9% = about 43 minutes downtime per month; 99.99% = about 4.4 minutes. SLI = what you measure, SLO = the target, SLA = the contract.','Latency numbers to remember: memory ~100 ns, SSD ~100 microseconds, same-datacentre round trip ~0.5 ms, cross-continent ~100 ms.'],'grey',size=17,anchor='start')
s.save(O+'qb-basics-uptime.svg')
