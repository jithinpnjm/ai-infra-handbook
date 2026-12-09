import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/prelim-handbook/question-bank/img/'
# X1 rosetta
s=Svg(1500,1050,'Rosetta stone: every Kubernetes idea is a Linux feature plus a network mechanism')
hd=[('Kubernetes says','blue',30,430),('Linux really does','green',480,480),('Network / command to prove it','orange',980,490)]
for t,c,x,w in hd: s.box(x,80,w,60,t,c,size=22,bold_first=True)
rows=[('Pod','shared network namespace + pause process','ip netns / lsns -t net;  one IP, localhost between containers'),
('Container','process with namespaces + cgroups + overlayfs','ps -ef on node;  cat /proc/PID/cgroup;  nsenter -t PID -a'),
('resources.limits cpu','cgroup cpu.max (CFS quota) = throttling','cat cpu.stat: nr_throttled;  rising latency, not a kill'),
('resources.limits memory','cgroup memory.max = OOM killer','exit 137, dmesg oom-kill, memory.events'),
('requests','scheduler bookkeeping + cpu.weight','kubectl describe node: Allocated resources'),
('Pod IP / CNI','veth pair + bridge or routes (+ VXLAN)','ip route, bridge fdb, tcpdump -i any host PODIP'),
('Service ClusterIP','iptables DNAT chains (or IPVS / eBPF)','iptables-save -t nat | grep KUBE-SVC;  conntrack -L'),
('NodePort / LoadBalancer','same DNAT on every node, port 30000-32767','ss -ltnp | grep 3xxxx;  cloud LB health check'),
('Egress to internet','MASQUERADE (SNAT) + conntrack','iptables -t nat -S POSTROUTING;  NAT gateway'),
('CoreDNS / service name','/etc/resolv.conf in pod, UDP 53, ndots:5','dig svc.ns.svc.cluster.local;  cat /etc/resolv.conf'),
('NetworkPolicy','iptables / nftables / eBPF filter rules','iptables-save | grep KUBE-NWPLCY;  cilium monitor'),
('Volume / PVC','block device, mkfs, mount; bind mount into pod','lsblk, mount | grep pods;  df -h; CSI NodePublish'),
('Probe','kubelet runs an HTTP / TCP / exec check','curl PODIP:port/healthz;  failing = removed from endpoints'),
('Node NotReady','kubelet or runtime or CNI down, disk/mem pressure','systemctl status kubelet;  journalctl -u kubelet;  df, free')]
y=155
for a,b,c in rows:
    s.box(30,y,430,56,a,'blue',size=19,bold_first=True)
    s.box(480,y,480,56,b,'green',size=17)
    s.box(980,y,490,56,c,'white',size=16,mono=False)
    y+=60
s.text(40,1030,'If you can explain the middle column, you can debug the first and third.',size=21,bold=True)
s.save(O+'qb-link-rosetta.svg')
# X2 one request end to end
s=Svg(1500,1160,'One HTTP request, all layers: what the network, Linux and Kubernetes each do')
for t,c,x in [('Network view','orange',230),('Linux kernel view','green',645),('Kubernetes view','blue',1070)]: s.box(x,70,400 if x==230 else 410,56,t,c,size=21,bold_first=True)
steps=[('1 Name lookup','DNS query UDP 53 to resolver','getaddrinfo, nsswitch, resolv.conf','CoreDNS answers Service name (kube-dns ClusterIP)'),
('2 Connect','TCP SYN, SYN-ACK, ACK','socket(), connect(), route lookup, ARP for gateway','Service ClusterIP is virtual; no one owns it'),
('3 Leave the pod','frame to gateway MAC, IP unchanged','veth pair to host, bridge/routes, netfilter PREROUTING','CNI built this path when the pod started'),
('4 Service rewrite','dst IP changes ClusterIP -> pod IP','iptables DNAT (kube-proxy rules) + conntrack entry','kube-proxy watched EndpointSlices and wrote the rules'),
('5 Cross the nodes','routed or VXLAN-encapsulated','ip_forward, FORWARD chain, routing table, tunnel device','Pod CIDR per node; node-to-node reachability needed'),
('6 TLS + HTTP','handshake, SNI, certs, then request','data copied through socket buffers (user <-> kernel)','Ingress controller terminates TLS, routes by Host/path'),
('7 Pod receives','segments reassembled, ACKs sent','socket receive buffer, epoll wakes the process','container process in pod netns; readiness gated traffic'),
('8 Limits bite','retransmits if the app is slow','cgroup cpu throttle or memory.max OOM kill','requests/limits; probe fails -> removed from endpoints'),
('9 Reply returns','src/dst reversed, same path','conntrack reverses the NAT automatically','client never sees the pod IP')]
y=145
for n,a,b,c in steps:
    s.text(20,y+34,n,size=20,bold=True)
    s.box(230,y,400,92,a,'orange',size=16)
    s.box(645,y,410,92,b,'green',size=15)
    s.box(1070,y,410,92,c,'blue',size=15)
    y+=108
s.text(250,1130,'Each failure is one of the three views breaking: find which column, then run that column\'s tools.',size=19,fill='#4a5560')
s.save(O+'qb-link-request.svg')
# D1 docker
s=Svg(1500,1000,'Docker: Dockerfile -> image layers -> container')
s.box(30,80,470,430,'','white')
for i,l in enumerate(['FROM python:3.12-slim','WORKDIR /app','COPY requirements.txt .','RUN pip install -r requirements.txt','COPY . .','ENV PORT=8080','EXPOSE 8080','USER 1000','ENTRYPOINT ["python"]','CMD ["app.py"]']):
    s.text(40,125+i*42,l,size=18,mono=True)
s.text(50,555,'Dockerfile (instructions run top to bottom)',size=19,fill='#4a5560')
s.arrow(500,300,560,300,'build')
lay=[('CMD / ENTRYPOINT','metadata only (no layer)','grey'),('COPY . .','your code (changes often)','orange'),('RUN pip install','dependencies layer','orange'),('COPY requirements.txt','changes rarely','orange'),('FROM base image','OS + Python layers','blue')]
y=90
for a,b,c in lay:
    s.box(560,y,390,75,[a,b],c,size=17,bold_first=True);y+=82
s.text(560,525,'Image = stacked read-only layers',size=19,fill='#4a5560')
s.arrow(950,300,1010,300,'run')
s.box(1010,90,460,160,['Container','read-only image layers (overlayfs)','+ thin writable layer on top'],'green',size=19,bold_first=True)
s.box(1010,270,460,110,['namespaces: pid, net, mnt, uts, ipc','cgroups: memory, cpu, pids'],'purple',size=18,bold_first=False)
s.box(1010,400,460,110,['Volumes / bind mounts','persist data outside the layer'],'yellow',size=18,bold_first=True)
s.box(30,590,1440,380,['Commands: docker build -t app:1.0 .   docker run -d --name app -p 8080:8080 -e KEY=v -v data:/data --memory 512m --cpus 1 app:1.0','docker ps -a   docker logs -f app   docker exec -it app sh   docker inspect app   docker stats   docker stop / rm   docker images   docker history app:1.0','docker push registry/app:1.0   docker pull   docker network ls   docker volume ls   docker system prune   docker compose up -d','Layer cache: put rarely changing steps first (deps before code) so rebuilds reuse cache.   .dockerignore keeps junk and secrets out of the context.','ENTRYPOINT = fixed program;  CMD = default arguments (replaceable at docker run).  Use the exec form ["a","b"] so signals reach your app (PID 1 gets SIGTERM).','COPY vs ADD: prefer COPY (ADD also unpacks tar and fetches URLs).  RUN executes at build time; CMD at run time.  ENV lives in the image; ARG only at build.','Small and safe: multi-stage build (build stage, then COPY --from=build into slim/distroless), non-root USER, pin versions, scan images, no secrets in layers.','Docker vs Kubernetes: Docker is one engine on one host (containerd + runc underneath). Kubernetes schedules containers across many hosts through CRI.','Port mapping -p HOST:CONTAINER = iptables DNAT + docker0 bridge (same mechanism as a Kubernetes NodePort).   PID 1 in the container must reap zombies (tini / --init).'],'grey',size=16,anchor='start')
s.save(O+'qb-docker.svg')
