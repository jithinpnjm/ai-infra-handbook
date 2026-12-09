---
id: "qb-04"
title: "Kubernetes question bank"
sidebar_label: "4. Kubernetes"
sidebar_position: 4
description: "Pod creation end to end, control-plane internals, CRI, CNI, CSI, ingress and egress packet flows, services, scheduling, storage, and troubleshooting."
---

# Kubernetes question bank

Each answer says what Kubernetes does, which **Linux** feature does the real work, and how to **debug** it.

## Figures to memorise

![Pod creation end to end](./img/qb-k8s-pod-creation.svg)

*Figure K1: from `kubectl apply` to a running container, including CRI, CNI, CSI and the kernel.*

{/* notes:qb-k8s-pod-creation */}
**Notes for this figure**

- Who calls whom: kubelet -&gt; CRI -&gt; containerd -&gt; runc (OCI).  containerd/CRI-O -&gt; CNI plugin binary for networking.  kubelet -&gt; CSI node plugin for volumes.
- kubelet reports status to the API server; kube-proxy / CNI program Service rules when the endpoint becomes ready.
- Debug: kubectl describe pod (Events), kubectl get events --sort-by=.lastTimestamp, crictl ps/pods/logs, journalctl -u kubelet, /var/log/pods.

{/* /notes */}

![Control plane internals](./img/qb-k8s-internals.svg)

*Figure K2: components and how they talk. Everything watches the API server.*

{/* notes:qb-k8s-internals */}
**Notes for this figure**

- The pattern to remember: everything is a RESOURCE stored in etcd; every component is a CONTROL LOOP that WATCHES the API server.
- No component calls another directly: they change objects, and others react.  (reconciliation: observe, diff, act, repeat)
- Control plane HA: 3 API servers behind a load balancer, 3 or 5 etcd members, one active scheduler and controller-manager (leader election via Lease).
- API request path: authentication (certs, tokens, OIDC) -&gt; authorization (RBAC) -&gt; admission (mutate, validate, quota, PSA) -&gt; persist to etcd -&gt; notify watchers.
- etcd: quorum = N/2+1.  Lose quorum: API becomes read-only/unavailable (running pods keep running). Back up with etcdctl snapshot save.
- Node: kubelet registers the node and sends heartbeats (Lease).  Node not ready for ~40s -&gt; NodeLost; pods evicted after ~5 min (tolerations).
- Extensions: CRDs + operators (custom resources and controllers), device plugins (GPUs), CSI/CNI/CRI (pluggable interfaces).

{/* /notes */}

![CRI CNI CSI](./img/qb-k8s-cri-cni-csi.svg)

*Figure K3: the three plug-in interfaces.*

{/* notes:qb-k8s-cri-cni-csi */}
**Notes for this figure**

- Also: Device plugins (GPUs, NICs): kubelet gets nvidia.com/gpu from a plugin via gRPC, then the runtime injects the devices (NVIDIA container toolkit).
- Mental model: CRI = run containers.  CNI = give the pod network.  CSI = give the pod storage.  OCI = the container image and runtime file formats.
- Pluggable on purpose: Kubernetes never hardcodes a runtime, network, or storage vendor. Replace any of them without touching the others.
- Node not ready? Often the CNI is missing or broken (no file in /etc/cni/net.d) or the runtime socket is down (systemctl status containerd).

{/* /notes */}

![Pod networking](./img/qb-k8s-pod-network.svg)

*Figure K4: pod to pod, same node and across nodes.*

{/* notes:qb-k8s-pod-network */}
**Notes for this figure**

- Same node: Pod1 -&gt; veth -&gt; bridge -&gt; veth -&gt; Pod2. No NAT. Source IP preserved.
- Different node: pod IP is routable cluster-wide (the Kubernetes rule: every pod can reach every pod without NAT).
- How the CNI makes it routable: overlay (VXLAN/Geneve encapsulates pod packets in node UDP) | routed (BGP or cloud routes, e.g. Calico, cloud VPC CNI) | eBPF (Cilium).
- MTU: overlay adds ~50 bytes, so pod MTU = node MTU - 50. Wrong MTU = small pings work, big transfers hang.
- Debug: kubectl exec pod -- ip a / ip route;  on node: ip route, bridge fdb, ip -d link show vxlan.1;  tcpdump -i any host &lt;pod-ip&gt;;  cilium status / calicoctl node status.
- Each pod has ONE IP shared by all its containers (they share the netns and talk via localhost).

{/* /notes */}

![Ingress flow](./img/qb-k8s-ingress.svg)

*Figure K5: client to pod through a load balancer and an ingress controller.*

{/* notes:qb-k8s-ingress */}
**Notes for this figure**

- Objects: Ingress (or Gateway API HTTPRoute) = rules; Ingress controller = the pod that implements them; Service type LoadBalancer = its entry.
- kube-proxy (iptables): KUBE-SERVICES -&gt; KUBE-SVC-xxx (random pick) -&gt; KUBE-SEP-xxx (DNAT to pod IP:port). IPVS mode: hash table, faster.
- No endpoints = Service has no Ready pods (selector mismatch or readiness failing): kubectl get endpointslices; kubectl describe svc.
- 502/503 from ingress: no ready backends, wrong targetPort, pod crashed.  504: backend too slow.  404: no matching host/path rule.
- Debug path: curl -v from outside -&gt; LB health -&gt; kubectl get svc,ing -&gt; ingress controller logs -&gt;
- endpointslices -&gt; debug pod, curl ClusterIP -&gt; iptables-save | grep &lt;svc&gt;.

{/* /notes */}

![Service and egress flow](./img/qb-k8s-egress-service.svg)

*Figure K6: a Service call (DNAT) and an internet call (SNAT).*

{/* notes:qb-k8s-egress-service */}
**Notes for this figure**

**Remember**

- Pod IPs are private. Without SNAT the internet cannot reply, so the node (or a NAT gateway) rewrites the source.  Check: iptables -t nat -S POSTROUTING | grep -i masq.
- Egress is blocked by: NetworkPolicy (egress rules), cloud security groups / firewall, missing NAT gateway, private cluster with no route.
- Fixed egress IP: route through a NAT gateway (cloud) or an egress gateway (Cilium/Istio) so allow-lists on the other side work.
- DNS first: every external call starts with a CoreDNS lookup. ndots:5 makes short names try the search domains first (extra queries). Use FQDNs with a trailing dot to avoid it.
- NetworkPolicy: default allow; once any policy selects a pod, only listed traffic is allowed. Needs a CNI that enforces it (Calico, Cilium); flannel alone does not.
- conntrack: SNAT and Service DNAT are stateful. Table full (nf_conntrack: table full, dropping packet) = random timeouts; raise nf_conntrack_max.
- Debug: kubectl run dbg --rm -it --image=nicolaka/netshoot -- bash;  nslookup, curl -v, traceroute;  on node: conntrack -L | grep &lt;pod-ip&gt;, iptables-save -t nat | grep &lt;svc&gt;.

{/* /notes */}

![Troubleshooting](./img/qb-k8s-troubleshoot.svg)

*Figure K7: status to cause to command.*

{/* notes:qb-k8s-troubleshoot */}
**Notes for this figure**

**Command set to memorise**

- kubectl logs POD -c CONTAINER --previous      kubectl exec -it POD -- sh      kubectl debug -it POD --image=busybox --target=CONTAINER
- kubectl get events -A --sort-by=.lastTimestamp      kubectl top pod / node      kubectl get pod X -o yaml (status, ownerReferences)
- kubectl describe node N  (Conditions, Allocatable, Taints)      kubectl cordon / drain N --ignore-daemonsets --delete-emptydir-data
- kubectl rollout status|history|undo deployment/X      kubectl auth can-i VERB RESOURCE --as USER
- Node NotReady: systemctl status kubelet containerd; journalctl -u kubelet; df -h; free -h; CNI config present?
- Exit codes: 137 = SIGKILL (OOM or kill), 143 = SIGTERM, 139 = segfault, 1 = app error.  OOMKilled shows under Last State -&gt; Reason.
- Terminating forever: finalizers, a volume still mounted, or kubelet down. Last resort: kubectl delete pod --grace-period=0 --force.
- Order of thought: scheduling -&gt; image -&gt; container start -&gt; probes -&gt; service/endpoints -&gt; network policy -&gt; DNS -&gt; app.

{/* /notes */}

## A. Architecture and internals

### 1. Describe the Kubernetes architecture.
Control plane: **kube-apiserver** (the only front door; REST + watch), **etcd** (state), **scheduler** (picks nodes), **controller-manager** (loops that make reality match the spec), optionally cloud-controller-manager. Each node: **kubelet** (runs pods), **kube-proxy** (Service rules), a **container runtime** (containerd/CRI-O) and a **CNI** plugin. See Figure K2.
**Connects to:** the kubelet, containerd and kube-proxy are Linux services; the control plane usually runs as static pods the kubelet starts from `/etc/kubernetes/manifests`.

### 2. What is the reconcile (control) loop?
Observe actual state, compare with desired state in the API, act to close the gap, repeat. Components never call each other directly: they change objects in the API server and others react by watching. This is why Kubernetes self-heals and why deletions and retries are eventually consistent.

### 3. What happens when I run `kubectl apply -f deploy.yaml`?
(1) kubectl sends it to the API server. (2) Authentication, authorization (RBAC), admission (mutate then validate), schema validation. (3) Stored in etcd. (4) Deployment controller creates a ReplicaSet; ReplicaSet controller creates Pod objects. (5) Scheduler binds each pod to a node (`spec.nodeName`). (6) The node's kubelet sees it and uses CRI to start it. (7) Status flows back to the API server. See Figure K1.

### 4. What is etcd and what if it fails?
A Raft-based key-value store holding all cluster state. Needs a quorum (N/2+1): 3 members tolerate 1 failure, 5 tolerate 2. Lose quorum and the API cannot write; running pods keep running. Back up with `etcdctl snapshot save`; keep it on fast disks (fsync latency matters).

### 5. How do the scheduler and kubelet divide work?
The scheduler only chooses a node: **filter** (resources, taints, affinity, volumes) then **score**, then writes the binding. The kubelet runs what is bound to its node. A pod stuck **Pending** with no node is a scheduler problem; one assigned but not starting is a kubelet/runtime/CNI/CSI problem.

### 6. What does a node going NotReady trigger?
The kubelet stops renewing its Lease. After the grace period (about 40 s) the node is marked Unknown/NotReady and gets `unreachable` taints; pods are evicted after their toleration time (default 300 s). Causes: kubelet or runtime down, CNI broken, disk/memory/PID pressure, network partition. Debug on the node: `systemctl status kubelet containerd`, `journalctl -u kubelet`, `df -h`, `free -h`.

## B. Pod creation, CRI, CNI, CSI

### 7. How is a pod created on the node, step by step?
kubelet calls **CRI** `RunPodSandbox`: containerd creates the sandbox (the pause container that owns the pod's network namespace) → the runtime calls the **CNI** plugin (`ADD`): it creates a veth pair, puts one end in the pod netns, assigns an IP from IPAM, sets routes → kubelet makes **CSI** volumes available (attach, stage, publish → mounted and bind-mounted in) → pulls images → runs **init containers** one by one → starts the app containers (`runc` calls `clone()` with namespaces, writes cgroup limits, mounts overlayfs, `exec`s the process) → runs probes → pod becomes Ready and joins the Service endpoints. See Figure K1.

### 8. What are CRI, CNI and CSI?
**CRI**: how kubelet talks to the runtime (gRPC: sandbox, container, image calls). **CNI**: how the runtime asks a plugin to attach a pod to the network (`ADD/DEL`, config in `/etc/cni/net.d`, binaries in `/opt/cni/bin`). **CSI**: how storage vendors plug in volume create/attach/mount. Device plugins do the same for GPUs. See Figure K3.

### 9. What is the pause container?
A tiny container that holds the pod's network (and IPC) namespace so the pod keeps its IP while application containers restart. All containers in the pod join that namespace, which is why they share `localhost`.

### 10. Pod stays `ContainerCreating`. Where do you look?
`kubectl describe pod` events. Typical: **CNI** failure ("failed to set up sandbox", no IP: CNI pods not running, IP pool exhausted, missing `/etc/cni/net.d`), **CSI** mount timeout (volume attached elsewhere, multi-attach error), image still pulling, missing ConfigMap/Secret. On the node: `crictl pods`, `journalctl -u kubelet`, `journalctl -u containerd`.

### 11. How does a container get its CPU and memory limits?
`resources.limits` become cgroup files: `memory.max` and `cpu.max`; `requests` become `cpu.weight` and scheduler bookkeeping. QoS classes follow: **Guaranteed** (requests = limits), **Burstable**, **BestEffort**. Under node pressure BestEffort is evicted first.
**Connects to:** limit memory → OOM kill (exit 137, `OOMKilled`); limit CPU → throttling (latency, `cpu.stat nr_throttled`), never a kill.

### 12. Init containers, sidecars, probes?
Init containers run to completion in order before the app starts (setup, waiting for dependencies). Sidecars run alongside (logging, proxy). Probes: **startup** (slow starts), **liveness** (restart if failing), **readiness** (receive traffic or not). A failing liveness probe restarts the container; a failing readiness probe only removes the pod from endpoints.

## C. Networking: pod, service, ingress, egress

### 13. What are the Kubernetes networking rules?
Every pod gets its own IP; pods can reach all other pods without NAT; nodes can reach pods; a pod sees its own IP as others see it. The CNI implements this: overlay (VXLAN/Geneve), routed (BGP / cloud routes) or eBPF.

### 14. How does pod-to-pod traffic work on one node and across nodes?
Same node: veth → bridge (or routes/eBPF) → other veth: pure L2/L3 inside the host. Different nodes: the node routes to the destination node's pod CIDR (direct route or encapsulated in VXLAN UDP), the other node decapsulates and delivers to the pod's veth. See Figure K4. MTU must allow the overlay overhead.

### 15. How does a Service work?
A Service gives a stable virtual IP (ClusterIP) and DNS name for a changing set of pods chosen by a label **selector**. The control plane maintains **EndpointSlices** (ready pod IPs). **kube-proxy** on every node watches them and writes iptables (or IPVS) rules: traffic to ClusterIP:port is **DNAT**ed to one pod IP:targetPort; conntrack reverses the reply. The ClusterIP is not on any interface; you cannot ping it. See Figure K6.
**Debug:** `kubectl get endpointslices`, `iptables-save -t nat | grep <svc>`, `conntrack -L`. No endpoints = selector mismatch or no Ready pods.

### 16. ClusterIP vs NodePort vs LoadBalancer vs Headless?
ClusterIP: internal only. NodePort: same plus a port (30000-32767) on every node. LoadBalancer: NodePort plus a cloud load balancer. Headless (`clusterIP: None`): no virtual IP; DNS returns pod IPs (StatefulSets). ExternalName: DNS CNAME.

### 17. Trace a request from the internet to a pod through ingress.
Client resolves DNS to the cloud load balancer → LB (L4 or L7) health-checks and forwards to a node (NodePort) → node iptables DNAT to the **ingress controller** pod → controller terminates TLS, matches host/path rules, picks a Service backend (usually straight to a pod IP from EndpointSlices) → pod → reply returns the same way (conntrack). `externalTrafficPolicy: Local` skips the extra node hop and keeps the client IP; `Cluster` may SNAT and lose it. See Figure K5.
**Linux view:** DNAT in PREROUTING, FORWARD to the pod veth. **Network view:** L4/L7 LB, health checks, TLS, SNI.

### 18. Trace a pod calling an external internet address.
Pod → veth → node routing → POSTROUTING **MASQUERADE** (SNAT to the node IP; or a NAT gateway in cloud) → internet → reply to the node IP → conntrack maps it back to the pod. Blocked by: egress NetworkPolicy, security groups, no NAT gateway, DNS failure. See Figure K6.

### 19. How does DNS work in a cluster?
CoreDNS runs as a Deployment behind the `kube-dns` Service. Each pod's `/etc/resolv.conf` points to it with search domains (`ns.svc.cluster.local svc.cluster.local cluster.local`) and `ndots:5`. `my-svc` resolves within the namespace; `my-svc.other-ns` across namespaces. Debug: `kubectl exec pod -- nslookup my-svc`, check CoreDNS pods and logs, NetworkPolicy blocking UDP/TCP 53.

### 20. What is a NetworkPolicy?
A label-based firewall. By default pods accept all traffic; once any policy selects a pod, only allowed ingress/egress is permitted. It needs a CNI that enforces it (Calico, Cilium); the API accepts the object even if nothing enforces it. Remember to allow DNS egress.

### 21. Ingress vs Gateway API vs service mesh?
Ingress: HTTP routing rules implemented by a controller (nginx, Traefik, cloud). Gateway API: the more expressive successor (roles, TCP/UDP, traffic splitting). Service mesh (Istio, Linkerd): sidecar or ambient proxies per pod giving mTLS, retries, metrics between services.

## D. Workloads, config, storage, scheduling

### 22. Deployment vs StatefulSet vs DaemonSet vs Job?
Deployment: stateless replicas, rolling updates (`maxSurge`, `maxUnavailable`). StatefulSet: stable names, ordered start, per-pod volumes (databases). DaemonSet: one pod per node (log shippers, CNI, node exporter). Job/CronJob: run to completion / on a schedule.

### 23. How does a rolling update work and how do you roll back?
The Deployment creates a new ReplicaSet and shifts replicas while keeping availability under the surge/unavailable limits and respecting readiness. `kubectl rollout status|history|undo deployment/x`. A bad version with failing readiness stalls the rollout instead of taking everything down.

### 24. How do PV, PVC and StorageClass relate?
A PVC is a request for storage; a StorageClass says how to provision it (CSI driver and parameters); a PV is the actual volume. Dynamic provisioning creates the PV when the PVC is created. Access modes: RWO (one node), RWX (many). `volumeBindingMode: WaitForFirstConsumer` provisions in the zone where the pod is scheduled.
**Linux view:** a block device formatted with a filesystem, mounted on the node, bind-mounted into the container.

### 25. ConfigMap and Secret?
ConfigMap: config as env vars or files. Secret: same for sensitive data, base64-encoded (not encrypted) unless encryption at rest is enabled; restrict with RBAC; prefer an external secret manager. Mounted files update automatically; environment variables do not.

### 26. How does scheduling get controlled?
`requests` (what the scheduler reserves), `nodeSelector`, node/pod **affinity** and anti-affinity, **taints and tolerations** (nodes repel pods unless tolerated: GPU nodes, control plane), `topologySpreadConstraints`, priority and preemption, PodDisruptionBudgets for voluntary disruptions (drain/upgrade).

### 27. HPA, VPA, Cluster Autoscaler?
HPA scales replicas on metrics (CPU, memory, custom). VPA adjusts requests. Cluster Autoscaler (or Karpenter) adds nodes when pods are unschedulable and removes idle nodes. HPA needs `requests` set; it computes utilisation against them.

### 28. RBAC in short?
Subjects (users, groups, ServiceAccounts) bound to Roles/ClusterRoles (verbs on resources) via RoleBindings/ClusterRoleBindings. Least privilege; check with `kubectl auth can-i list pods --as system:serviceaccount:ns:sa`.

## E. Troubleshooting

### 29. A pod is `Pending`. What now?
`kubectl describe pod`: read `FailedScheduling`. Common: insufficient CPU/memory/GPU, untolerated taint, nodeSelector/affinity mismatch, unbound PVC, quota. Fix the request, add capacity or tolerations.

### 30. `CrashLoopBackOff`?
The container keeps exiting. `kubectl logs --previous`, `describe` (Last State, Exit Code, Reason). 137 + OOMKilled = memory limit; 1 = app error; failing liveness probe; missing config/secret. Back-off doubles from 10 s to 5 minutes.

### 31. `ImagePullBackOff`?
Wrong image/tag, missing credentials (`imagePullSecrets`), registry unreachable (DNS, egress, rate limit). `describe` shows the exact error; test on the node with `crictl pull`.

### 32. Service is unreachable. Your order?
(1) Pods Ready? (2) `kubectl get endpointslices`: empty means selector/readiness. (3) `targetPort` correct and the app listens on 0.0.0.0? (4) From a debug pod, curl the pod IP, then the ClusterIP, then the DNS name. (5) NetworkPolicy. (6) kube-proxy healthy and iptables rules present. (7) CNI/node-to-node connectivity. This walks pod → service → network.

### 33. Pods cannot resolve names.
`nslookup kubernetes.default` from a pod; check CoreDNS pods/logs, the `kube-dns` Service and endpoints, NetworkPolicy allowing port 53, node-level DNS (`/etc/resolv.conf` upstream), conntrack/UDP issues.

### 34. How do you debug a node problem?
`kubectl describe node` (Conditions: MemoryPressure, DiskPressure, PIDPressure, Ready; Allocatable; Taints), then on the node: `systemctl status kubelet containerd`, `journalctl -u kubelet -f`, `df -h`, `free -h`, `crictl ps`, `dmesg -T | tail`. Cordon and drain before repairs: `kubectl cordon N; kubectl drain N --ignore-daemonsets --delete-emptydir-data`.

### 35. What commands do you reach for first?
```bash
kubectl get pods -A -o wide
kubectl describe pod X ; kubectl logs X -c C --previous
kubectl get events -A --sort-by=.lastTimestamp
kubectl get svc,endpointslices,ing -n NS
kubectl exec -it X -- sh ; kubectl debug -it X --image=nicolaka/netshoot
kubectl top pod|node ; kubectl get pod X -o yaml
kubectl rollout status|undo deployment/X
kubectl auth can-i VERB RESOURCE --as USER
```

### 36. GPU pods: what is different?
GPUs are requested through a device plugin as `nvidia.com/gpu` in `limits` (whole units; request equal to limit). Nodes are tainted so only GPU workloads land there. The NVIDIA container toolkit injects driver libraries and device files at container start. Failures: driver/toolkit mismatch (`nvidia-smi` fails in the pod), device plugin pod down (node shows 0 GPUs), Xid errors in `dmesg`, ECC errors, fabric/NCCL timeouts across nodes.
