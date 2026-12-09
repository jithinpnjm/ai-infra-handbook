import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/prelim-handbook/question-bank/img/'
# K1 pod creation
s=Svg(1500,1180,'Kubernetes: how a pod is created, end to end')
def step(x,y,w,n,t,d,c):
    s.box(x,y,w,120,[n+'  '+t]+d.split('\n'),c,size=19,bold_first=True)
s.text(40,95,'CONTROL PLANE',size=24,bold=True,fill='#2b6cb0')
step(30,115,350,'1','kubectl apply','sends YAML (REST) to the\nAPI server over TLS','grey')
s.arrow(380,175,420,175)
step(420,115,350,'2','API server','authenticate, authorize (RBAC),\nadmission, validate','blue')
s.arrow(770,175,810,175)
step(810,115,300,'3','etcd','stores Deployment\n(source of truth)','purple')
s.arrow(960,235,960,275)
step(810,275,300,'4','Controllers','Deployment -> ReplicaSet\n-> creates Pod object','green')
s.arrow(810,335,770,335)
step(420,275,350,'5','Scheduler','filter nodes, score nodes,\nbind: sets spec.nodeName','orange')
s.text(40,430,'WORKER NODE',size=24,bold=True,fill='#207448')
step(30,450,350,'6','kubelet','sees a pod bound to its node\n(watch), starts the pod','green')
s.arrow(380,510,420,510)
step(420,450,350,'7','CRI (gRPC)','RunPodSandbox, PullImage,\nCreateContainer, StartContainer','blue')
s.arrow(770,510,810,510)
step(810,450,300,'8','containerd','pulls image layers,\nmakes the sandbox','purple')
s.arrow(1110,510,1150,510)
step(1150,450,320,'9','runc','clone() with namespaces,\ncgroups, then exec()','red')
s.text(40,625,'WHAT HAPPENS INSIDE STEPS 7-9 (order matters)',size=24,bold=True,fill='#c2701a')
sub=[('a','pause (sandbox) container\ncreates the pod network ns','grey'),('b','CNI plugin ADD\nveth pair, IP from IPAM, routes','orange'),('c','CSI: volume attach + mount\n(NodeStage / NodePublish)','purple'),('d','init containers run\none by one, must succeed','yellow'),('e','app containers start\n(own pid, mnt, cgroup)','green'),('f','probes pass -> Ready\nEndpointSlice updated','blue')]
x=30
for i,(n,d,c) in enumerate(sub):
    s.box(x,650,225,140,[n+')']+d.split('\n'),c,size=17,bold_first=True)
    if i<5: s.arrow(x+225,720,x+240,720)
    x+=240
s.text(40,845,'KERNEL (what really exists on the node after step 9)',size=24,bold=True,fill='#c53030')
for i,(a,b) in enumerate([('namespaces','pid, net, mnt, uts, ipc\n(net ns shared by the pod)'),('cgroups','cpu.max, memory.max\nfrom resource limits'),('veth + routes','one end in the pod,\none end on the host'),('mounts','overlayfs rootfs,\nvolume bind mounts')]):
    s.box(30+i*365,870,350,110,[a]+b.split('\n'),'red',size=19,bold_first=True)
s.box(30,1010,1440,140,['Who calls whom: kubelet -> CRI -> containerd -> runc (OCI).  containerd/CRI-O -> CNI plugin binary for networking.  kubelet -> CSI node plugin for volumes.','kubelet reports status to the API server; kube-proxy / CNI program Service rules when the endpoint becomes ready.','Debug: kubectl describe pod (Events), kubectl get events --sort-by=.lastTimestamp, crictl ps/pods/logs, journalctl -u kubelet, /var/log/pods.'],'grey',size=18,anchor='start')
s.save(O+'qb-k8s-pod-creation.svg')
# K2 internals
s=Svg(1500,860,'Kubernetes internals: components and how they talk')
s.box(40,90,900,430,'','white')
s.text(60,125,'Control plane',size=24,bold=True,fill='#2b6cb0')
s.box(330,160,320,110,['kube-apiserver','only component that talks to etcd\nREST + watch, stateless'],'blue',size=19,bold_first=True) if False else s.box(330,160,320,110,['kube-apiserver','only door to etcd','REST + watch, stateless'],'blue',size=19,bold_first=True)
s.box(60,160,230,110,['etcd','Raft key-value store','odd members: 3 or 5'],'purple',size=19,bold_first=True)
s.arrow(330,215,290,215)
s.box(60,340,260,150,['scheduler','picks a node','filter then score'],'orange',size=19,bold_first=True)
s.box(350,340,300,150,['controller-manager','loops: desired state','vs actual state'],'green',size=19,bold_first=True)
s.box(680,340,240,150,['cloud-controller','LB, routes, nodes','(cloud only)'],'grey',size=19,bold_first=True)
s.arrow(190,340,420,270,'watch');s.arrow(500,340,490,270)
s.box(700,160,220,110,['admission','mutating, then validating','webhooks'],'yellow',size=18,bold_first=True)
s.arrow(700,215,650,215)
s.box(980,90,480,430,'','white')
s.text(1000,125,'Worker node',size=24,bold=True,fill='#207448')
s.box(1000,160,210,100,['kubelet','runs pods, probes'],'green',size=19,bold_first=True)
s.box(1230,160,210,100,['kube-proxy','Service rules'],'orange',size=19,bold_first=True)
s.box(1000,300,210,100,['containerd','CRI runtime'],'purple',size=19,bold_first=True)
s.box(1230,300,210,100,['CNI plugin','pod networking'],'blue',size=19,bold_first=True)
s.arrow(1105,260,1105,300);s.box(1000,430,440,70,'pods (containers)','red',size=20,bold_first=True);s.arrow(1105,400,1105,430)
s.text(1170,125,'kubelet and kube-proxy watch the API server',size=17,fill='#4a5560')
s.box(40,560,1420,280,['The pattern to remember: everything is a RESOURCE stored in etcd; every component is a CONTROL LOOP that WATCHES the API server.','No component calls another directly: they change objects, and others react.  (reconciliation: observe, diff, act, repeat)','Control plane HA: 3 API servers behind a load balancer, 3 or 5 etcd members, one active scheduler and controller-manager (leader election via Lease).','API request path: authentication (certs, tokens, OIDC) -> authorization (RBAC) -> admission (mutate, validate, quota, PSA) -> persist to etcd -> notify watchers.','etcd: quorum = N/2+1.  Lose quorum: API becomes read-only/unavailable (running pods keep running). Back up with etcdctl snapshot save.','Node: kubelet registers the node and sends heartbeats (Lease).  Node not ready for ~40s -> NodeLost; pods evicted after ~5 min (tolerations).','Extensions: CRDs + operators (custom resources and controllers), device plugins (GPUs), CSI/CNI/CRI (pluggable interfaces).'],'grey',size=18,anchor='start')
s.save(O+'qb-k8s-internals.svg')
# K3 pod to pod
s=Svg(1500,900,'Pod networking: pod to pod on one node and across nodes')
for nx,nm,pc in [(30,'Node A  (pod CIDR 10.244.1.0/24)','10.244.1'),(780,'Node B  (pod CIDR 10.244.2.0/24)','10.244.2')]:
    s.box(nx,80,690,520,'','white');s.text(nx+20,115,nm,size=22,bold=True,fill='#2b6cb0')
s.box(60,150,300,110,['Pod 1  10.244.1.5','eth0 (in pod netns)'],'green',size=19,bold_first=True)
s.box(400,150,300,110,['Pod 2  10.244.1.6','eth0 (in pod netns)'],'green',size=19,bold_first=True)
s.arrow(210,260,210,320);s.arrow(550,260,550,320)
s.text(225,300,'veth pair',size=17,fill='#4a5560')
s.box(60,320,640,90,['cni0 bridge (or per-veth routes, eBPF)','same node: L2 switch, never leaves the host'],'blue',size=19,bold_first=True)
s.arrow(380,410,380,470)
s.box(60,470,640,100,['Host root netns: routing table + iptables/eBPF','10.244.2.0/24 via Node B (route or tunnel)  |  default via NIC'],'orange',size=18,bold_first=True)
s.box(810,150,300,110,['Pod 3  10.244.2.7','eth0 (in pod netns)'],'green',size=19,bold_first=True)
s.arrow(960,260,960,320)
s.box(810,320,640,90,['cni0 bridge / veth routes','delivers to the right pod by IP'],'blue',size=19,bold_first=True)
s.arrow(1130,470,1130,410)
s.box(810,470,640,100,['Host root netns on Node B','decapsulate (if overlay), route to the pod veth'],'orange',size=18,bold_first=True)
s.arrow(700,520,810,520,'')
s.text(705,505,'wire',size=17,fill='#4a5560')
s.box(30,630,1440,250,['Same node: Pod1 -> veth -> bridge -> veth -> Pod2. No NAT. Source IP preserved.','Different node: pod IP is routable cluster-wide (the Kubernetes rule: every pod can reach every pod without NAT).','How the CNI makes it routable: overlay (VXLAN/Geneve encapsulates pod packets in node UDP) | routed (BGP or cloud routes, e.g. Calico, cloud VPC CNI) | eBPF (Cilium).','MTU: overlay adds ~50 bytes, so pod MTU = node MTU - 50. Wrong MTU = small pings work, big transfers hang.','Debug: kubectl exec pod -- ip a / ip route;  on node: ip route, bridge fdb, ip -d link show vxlan.1;  tcpdump -i any host <pod-ip>;  cilium status / calicoctl node status.','Each pod has ONE IP shared by all its containers (they share the netns and talk via localhost).'],'grey',size=18,anchor='start')
s.save(O+'qb-k8s-pod-network.svg')
# K4 ingress
s=Svg(1500,960,'Packet flow: client to pod through ingress (north-south, inbound)')
fl=[('1  Client','DNS: app.example.com\n-> LB public IP','grey'),('2  Cloud LB','L4 (or L7); health checks;\npicks a node:NodePort','orange'),('3  Node','iptables/IPVS: NodePort\n-> Ingress controller pod\n(DNAT, maybe SNAT)','yellow')]
x=30
for i,(a,b,c) in enumerate(fl):
    s.box(x,100,350,150,[a]+b.split('\n'),c,size=19,bold_first=True)
    s.arrow(x+350,175,x+390,175)
    x+=390
s.box(1200,100,270,150,['4  Ingress controller','nginx / Envoy pod'],'blue',size=19,bold_first=True)
s.arrow(1335,250,1335,300)
s.box(1030,300,440,130,['Ingress controller logic','TLS terminate, match Host + path','rules -> pick Service, read its endpoints'],'blue',size=19,bold_first=True)
s.arrow(1030,365,880,365)
s.box(520,300,360,130,['5  Pod IP chosen','nginx proxies straight to a pod IP','(from EndpointSlice) or via ClusterIP'],'green',size=19,bold_first=True)
s.arrow(520,365,360,365)
s.box(30,300,330,130,['6  Pod','receives the request;','reply returns the same path','(conntrack reverses the NAT)'],'green',size=19,bold_first=True)
s.text(40,480,'Where the source IP goes (client IP preservation)',size=24,bold=True,fill='#c2701a')
s.box(30,500,700,150,['externalTrafficPolicy: Cluster (default)','any node accepts, may forward to a pod on another node','extra hop + SNAT: pod sees the node IP, client IP lost'],'orange',size=19,bold_first=True)
s.box(770,500,700,150,['externalTrafficPolicy: Local','only nodes that host a pod pass health checks','no extra hop, client IP preserved, uneven spread possible'],'green',size=19,bold_first=True)
s.box(30,690,1440,240,['Objects: Ingress (or Gateway API HTTPRoute) = rules; Ingress controller = the pod that implements them; Service type LoadBalancer = its entry.','kube-proxy (iptables): KUBE-SERVICES -> KUBE-SVC-xxx (random pick) -> KUBE-SEP-xxx (DNAT to pod IP:port). IPVS mode: hash table, faster.','No endpoints = Service has no Ready pods (selector mismatch or readiness failing): kubectl get endpointslices; kubectl describe svc.','502/503 from ingress: no ready backends, wrong targetPort, pod crashed.  504: backend too slow.  404: no matching host/path rule.','Debug path: curl -v from outside -> LB health -> kubectl get svc,ing -> ingress controller logs ->','endpointslices -> debug pod, curl ClusterIP -> iptables-save | grep <svc>.'],'grey',size=18,anchor='start')
s.save(O+'qb-k8s-ingress.svg')
# K5 egress + service
s=Svg(1500,960,'Packet flow: service call and egress to the internet (outbound)')
s.text(40,95,'A) Pod calls a Service (ClusterIP is virtual, never on any interface)',size=23,bold=True,fill='#2b6cb0')
a=[('Pod A','curl my-svc:80\nDNS -> 10.96.0.20','green'),('Node iptables','KUBE-SERVICES:\nDNAT 10.96.0.20:80\n-> 10.244.2.7:8080','yellow'),('CNI routing','route/tunnel to\nthe node of the pod','orange'),('Pod B','replies; conntrack\nun-NATs the reply','green')]
x=30
for i,(n,d,c) in enumerate(a):
    s.box(x,120,330,130,[n]+d.split('\n'),c,size=19,bold_first=True)
    if i<3: s.arrow(x+330,185,x+360,185)
    x+=360
s.text(40,320,'B) Pod calls the internet (egress)',size=23,bold=True,fill='#c2701a')
b=[('Pod','src 10.244.1.5\ndst 142.250.x.x','green'),('Node','default route;\niptables POSTROUTING\nMASQUERADE (SNAT)','yellow'),('NAT gateway / IGW','src becomes the\nnode or NAT public IP','orange'),('Internet','reply to public IP;\nconntrack maps it back','grey')]
x=30
for i,(n,d,c) in enumerate(b):
    s.box(x,345,330,140,[n]+d.split('\n'),c,size=19,bold_first=True)
    if i<3: s.arrow(x+330,415,x+360,415)
    x+=360
s.box(30,530,1440,300,['Remember','Pod IPs are private. Without SNAT the internet cannot reply, so the node (or a NAT gateway) rewrites the source.  Check: iptables -t nat -S POSTROUTING | grep -i masq.','Egress is blocked by: NetworkPolicy (egress rules), cloud security groups / firewall, missing NAT gateway, private cluster with no route.','Fixed egress IP: route through a NAT gateway (cloud) or an egress gateway (Cilium/Istio) so allow-lists on the other side work.','DNS first: every external call starts with a CoreDNS lookup. ndots:5 makes short names try the search domains first (extra queries). Use FQDNs with a trailing dot to avoid it.','NetworkPolicy: default allow; once any policy selects a pod, only listed traffic is allowed. Needs a CNI that enforces it (Calico, Cilium); flannel alone does not.','conntrack: SNAT and Service DNAT are stateful. Table full (nf_conntrack: table full, dropping packet) = random timeouts; raise nf_conntrack_max.','Debug: kubectl run dbg --rm -it --image=nicolaka/netshoot -- bash;  nslookup, curl -v, traceroute;  on node: conntrack -L | grep <pod-ip>, iptables-save -t nat | grep <svc>.'],'grey',size=18,bold_first=True,anchor='start')
s.save(O+'qb-k8s-egress-service.svg')
# K6 CRI CNI CSI
s=Svg(1500,800,'CRI, CNI, CSI: three plug-in interfaces between Kubernetes and the node')
s.box(560,80,380,90,['kubelet','talks to all three'],'green',size=22,bold_first=True)
cols=[('CRI  Container Runtime Interface','blue',['gRPC: RuntimeService + ImageService','RunPodSandbox, CreateContainer,','StartContainer, PullImage, Exec','Implementations: containerd, CRI-O','Low level: runc (OCI), crun, Kata, gVisor','Tool: crictl ps / pods / logs / images']),
('CNI  Container Network Interface','orange',['Executable plugin + JSON config','in /etc/cni/net.d, binaries /opt/cni/bin','Runtime calls ADD / DEL / CHECK','Creates veth, assigns IP (IPAM), routes','Implementations: Calico, Cilium, Flannel,','cloud VPC CNIs, Multus (many NICs)']),
('CSI  Container Storage Interface','purple',['gRPC: Controller + Node + Identity','CreateVolume, ControllerPublish (attach),','NodeStage / NodePublish (mount)','Sidecars: external-provisioner, -attacher,','-resizer, -snapshotter, node-driver-registrar','Objects: StorageClass, PVC, PV, VolumeAttachment'])]
x=30
for t,c,items in cols:
    s.box(x,230,470,70,t,c,size=21,bold_first=True)
    s.arrow(750,170,x+235,230) if False else None
    for i,it in enumerate(items): s.text(x+15,340+i*40,it,size=18)
    x+=490
s.arrow(750,170,265,230);s.arrow(750,170,750,230);s.arrow(750,170,1235,230)
s.box(30,600,1440,170,['Also: Device plugins (GPUs, NICs): kubelet gets nvidia.com/gpu from a plugin via gRPC, then the runtime injects the devices (NVIDIA container toolkit).','Mental model: CRI = run containers.  CNI = give the pod network.  CSI = give the pod storage.  OCI = the container image and runtime file formats.','Pluggable on purpose: Kubernetes never hardcodes a runtime, network, or storage vendor. Replace any of them without touching the others.','Node not ready? Often the CNI is missing or broken (no file in /etc/cni/net.d) or the runtime socket is down (systemctl status containerd).'],'grey',size=18,anchor='start')
s.save(O+'qb-k8s-cri-cni-csi.svg')
# K7 troubleshoot
s=Svg(1500,960,'Kubernetes troubleshooting: read the pod status, then the events')
s.box(480,80,540,80,['kubectl get pods -o wide','then kubectl describe pod X (read Events last)'],'grey',size=19,bold_first=True)
cases=[('Pending','orange',['no node fits:','insufficient cpu/mem/gpu,','taints, nodeSelector, affinity,','PVC not bound, quota','-> describe: FailedScheduling']),
('ImagePullBackOff','red',['wrong name/tag,','private registry needs','imagePullSecret,','network/DNS to registry','-> describe: Failed to pull']),
('CrashLoopBackOff','red',['app exits: kubectl logs','--previous, bad config/env,','missing secret, OOMKilled','(exit 137), failing probe','-> describe: Last State']),
('Running, not Ready','yellow',['readiness probe failing,','wrong port/path,','app slow to start','-> not in endpoints,','kubectl get endpointslices']),
('Service unreachable','purple',['selector mismatch (no','endpoints), wrong targetPort,','NetworkPolicy, DNS, kube-proxy','-> exec debug pod, curl','ClusterIP then pod IP'])]
x=30
for t,c,items in cases:
    s.box(x,230,275,70,t,c,size=19,bold_first=True)
    for i,it in enumerate(items): s.text(x+8,335+i*34,it,size=17)
    s.arrow(750,160,x+137,230) if False else None
    x+=288
for x in [167,455,743,1031,1319]: s.arrow(750,160,x,230)
s.box(30,540,1440,310,['Command set to memorise','kubectl logs POD -c CONTAINER --previous      kubectl exec -it POD -- sh      kubectl debug -it POD --image=busybox --target=CONTAINER','kubectl get events -A --sort-by=.lastTimestamp      kubectl top pod / node      kubectl get pod X -o yaml (status, ownerReferences)','kubectl describe node N  (Conditions, Allocatable, Taints)      kubectl cordon / drain N --ignore-daemonsets --delete-emptydir-data','kubectl rollout status|history|undo deployment/X      kubectl auth can-i VERB RESOURCE --as USER','Node NotReady: systemctl status kubelet containerd; journalctl -u kubelet; df -h; free -h; CNI config present?','Exit codes: 137 = SIGKILL (OOM or kill), 143 = SIGTERM, 139 = segfault, 1 = app error.  OOMKilled shows under Last State -> Reason.','Terminating forever: finalizers, a volume still mounted, or kubelet down. Last resort: kubectl delete pod --grace-period=0 --force.','Order of thought: scheduling -> image -> container start -> probes -> service/endpoints -> network policy -> DNS -> app.'],'grey',size=18,bold_first=True,anchor='start')
s.save(O+'qb-k8s-troubleshoot.svg')
