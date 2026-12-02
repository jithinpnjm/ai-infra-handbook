---
id: "ph-k8s-03"
title: "Services, DNS, Ingress, pod networking and NetworkPolicy"
sidebar_label: "3. Services and networking"
sidebar_position: 3
description: "Services and kube-proxy, CoreDNS and the ndots problem, Ingress and Gateway API, CNI and pod networking, NetworkPolicy."
---

# Services, DNS, Ingress, pod networking and NetworkPolicy

## 5.10 Services, endpoints and kube-proxy: the life of a Service

### 1. Service objects

![Service objects: ClusterIP, NodePort, LoadBalancer, headless](/img/linux-prelims/73b-k8s-service-objects.jpg)

*Figure: Service types, selectors and EndpointSlices.*

A vLLM deployment serves from several pods that come and go all day, and a client that hard-codes a pod IP fails the first time that pod is replaced. A Service is a stable virtual IP (ClusterIP) and DNS name that load-balances to pods selected by labels. It is purely a *control-plane and kernel* construct: no process listens on the ClusterIP (`ss -tulpn` shows no socket for it). The packet rewrite happens in each node's kernel or the CNI datapath, like a sorting office that rewrites the address on every letter.

```yaml
apiVersion: v1
kind: Service
metadata:
  name: vllm
  namespace: serving
spec:
  type: ClusterIP                  # ClusterIP | NodePort | LoadBalancer | ExternalName | (headless: clusterIP: None)
  selector: { app: vllm }
  ports:
    - name: http
      port: 80                     # service port (what clients use)
      targetPort: http             # container port number or named port
      protocol: TCP
      appProtocol: http            # hints for L7 proxies/meshes
  sessionAffinity: None            # or ClientIP (+ sessionAffinityConfig.clientIP.timeoutSeconds)
  internalTrafficPolicy: Cluster   # or Local (only node-local endpoints)
  ipFamilyPolicy: SingleStack      # SingleStack | PreferDualStack | RequireDualStack
  trafficDistribution: PreferClose # topology-aware preference (newer releases)
```

#### Why a Service is needed

Kubernetes places, moves and scales pods constantly (HPA), so addresses keep changing; a client holding yesterday's addresses sends requests to machines that no longer exist. The general problem is service discovery: which processes listen at which addresses for which service, answered quickly, updated soon after a change, and able to describe several ports.

DNS is the traditional answer but is built for names that stay put, so answers are cached widely. Many systems (Java by default) resolve once and keep the answer, so a stale client keeps calling a dead IP. Short TTLs and careful clients help but a lag remains. A single name with more than 20-30 A records gets unwieldy (an A record maps one name to one IPv4 address); SRV records fix some of that but are hard to use; clients usually take the first IP and rely on the server to shuffle. That is no replacement for load balancing, so Kubernetes starts with a Service, a named label selector (and more).

#### Types

| Type | What it creates | Notes |
|---|---|---|
| **ClusterIP** | Virtual IP from the service CIDR (set on `kube-apiserver` via `--service-cluster-ip-range`, e.g. `10.96.0.0/12`, must not overlap Pod or node subnets), reachable inside the cluster | Default |
| **NodePort** | ClusterIP + a port (30000-32767) opened on every node forwarding to the Service | Basis for external LBs; `externalTrafficPolicy` matters |
| **LoadBalancer** | NodePort + external load balancer (cloud controller or MetalLB/kube-vip) with an external IP/hostname | `loadBalancerClass` selects implementation; `allocateLoadBalancerNodePorts: false` for LBs that route directly to pods |
| **ExternalName** | DNS CNAME to an external name; no proxying | No ports/selectors; avoid for TLS/host-header surprises |
| **Headless** (`clusterIP: None`) | No VIP; DNS returns pod IPs (A/AAAA per ready endpoint) | StatefulSets, client-side balancing, direct pod addressing, gRPC clients |
| **Services without selectors** | You manage EndpointSlices manually | Map to external databases/IPs or other-cluster pods |

Start with ClusterIP for anything only other pods call; move to NodePort or LoadBalancer only when something outside must reach it; use headless when the caller needs every pod address (a clustered database, training workers finding each other by name).

#### Ports

`port` is the Service's port (what clients use). `targetPort` is the pod port, a number or the container's named port (so you can change port numbers without touching Services). Multiple ports each need a `name`. `nodePort` can be fixed; `protocol` is TCP, UDP or SCTP. `appProtocol` values (`http`, `h2c`, `grpc`) help gateways and meshes.

#### DNS

Each Service gets `my-svc.my-ns.svc.cluster.local`, resolving to A/AAAA for the ClusterIP (named ports also get SRV records). Pods resolve short names through search domains (5.11). A headless Service resolves to endpoint IPs. That is why `curl http://vllm` works in the same namespace: DNS returns the ClusterIP and node rules do the rest.

*Production Kubernetes* Chapter 6 (*Service Routing*) and *Kubernetes: Up and Running* Chapter 7 (*Service Discovery*) cover this. Kubernetes also injects **Docker-Links-style environment variables** (`NGINX_SERVICE_HOST=10.110.34.183`, `NGINX_SERVICE_PORT=80`) for Services in the same namespace. Two pitfalls:

1. **Creation order:** a pod only gets `<SVC>_SERVICE_HOST` variables for Services that existed before it was created; CoreDNS resolves a Service as soon as it exists (a printed mailing list vs a phone book).
2. **Large namespaces:** 2,000 Services inject 10,000+ environment variables into every container, which can exceed the kernel `execve` `MAX_ARG_STRLEN` limit and fail container start. Set `enableServiceLinks: false` and use CoreDNS. Remember too: **Kubernetes annotation values must be quoted strings (`"true"`, not bare YAML `true`)**, e.g. internal load-balancer annotations (Networking and Kubernetes, Chapter 5).

#### Readiness checks

An app is often not ready the moment it starts. A readiness check lets the Service track which pods are ready. Add one to the `alpaca-prod` deployment with `kubectl edit deployment/alpaca-prod` (fetches the object, opens an editor, writes it back on save):

```yaml
spec:
  template:
    spec:
      containers:
        - name: alpaca-prod
          readinessProbe:
            httpGet:
              path: /ready
              port: 8080
            periodSeconds: 2
            initialDelaySeconds: 0
            failureThreshold: 3
            successThreshold: 1
```

This sends an HTTP `GET` to `/ready` on port 8080 every two seconds from pod start. Three failures in a row mark the pod not ready; one success brings it back. Only ready pods get traffic. Slow apps need a longer `initialDelaySeconds`; flaky ones a higher `failureThreshold`.

Updating the deployment re-creates the pods, so restart the port-forward:

```
$ ALPACA_POD=$(kubectl get pods -l app=alpaca-prod \
-o jsonpath='{.items[0].metadata.name}')
$ kubectl port-forward $ALPACA_POD 48858:8080
```

Open http://localhost:48858 and expand the Readiness Probe section. In another terminal watch the endpoints (`--watch` prints each change):

```
$ kubectl get endpoints alpaca-prod --watch
```

Click `Fail` in the browser: the server returns 5xx, and after three failures it is removed from the Service's endpoints. Click `Succeed` and after one good check it returns. A sick server can tell the system it no longer wants traffic, which also gives graceful shutdown (stop asking for traffic, wait for connections to close, exit). Press `Ctrl-C` to stop the port-forward and watch. Make sure the path the check calls really reports whether the server can take traffic.

### 2. EndpointSlices

Endpoints track the pods behind a Service. The legacy Endpoints object holds one big list per Service and each change rewrites and re-sends the whole list to every node (a phone directory reprinted for one desk change). The EndpointSlice (default since 1.21) shards endpoints into slices of up to 100 (configurable), so one change reprints one slice, which matters for Services with 5,000+ pods.

```yaml
apiVersion: discovery.k8s.io/v1
kind: EndpointSlice
metadata:
  name: vllm-abcde
  labels: { kubernetes.io/service-name: vllm }
addressType: IPv4
ports: [ { name: http, port: 8000, protocol: TCP } ]
endpoints:
  - addresses: ["10.244.3.17"]
    conditions: { ready: true, serving: true, terminating: false }
    nodeName: gpu-node-3
    zone: us-central1-a
    targetRef: { kind: Pod, name: vllm-6d9f-xk2lm, namespace: serving }
    hints: { forZones: [ { name: us-central1-a } ] }
```

The EndpointSlice controller (in kube-controller-manager) builds slices from Services and pods. A pod is `ready` only when its Ready condition is true (probe passes and readiness gates satisfied). `serving` and `terminating` let proxies keep sending to terminating-but-serving pods when no ready endpoints remain (graceful drain). The EndpointSliceMirroring controller mirrors manually created Endpoints into slices. View slices with `kubectl get endpointslices -l kubernetes.io/service-name=vllm -o wide`.

Readiness is a switch for traffic: too strict can pull every pod out of a Service in a busy minute; too eager sends requests to pods still loading weights. Slow readiness at scale causes endpoint churn.

Propagation takes time: from "pod ready" to "all nodes route to it" is typically 1-5 s (controller, API, kube-proxy sync and batch interval). A terminating pod goes through the same steps in reverse, a source of rollout errors; the fix is a preStop sleep and graceful shutdown (5.7).

A Service with no ready endpoints fails connections: in iptables mode a `REJECT` rule answers with ICMP port unreachable (client sees connection refused, which beats a silent hang); in IPVS there is no real server to pick. If `kubectl get endpointslices` is empty, look for a selector mismatch or unready pods.

### 3. kube-proxy

![kube-proxy modes and service routing](/img/linux-prelims/73a-k8s-kube-proxy-modes.jpg)

*Figure: How kube-proxy programs iptables, IPVS or nftables to reach a ClusterIP.*

Nothing listens on a ClusterIP, so the answer comes from rules on the node. `kube-proxy` writes them. It runs on every node (DaemonSet or static pod), watches Services, EndpointSlices and Node topology labels, and programs the datapath so ClusterIP:port reaches a backend. Modern modes only program rules; the kernel moves each packet (the old userspace mode carried traffic).

Configuration is `KubeProxyConfiguration` in ConfigMap `kube-system/kube-proxy`: `mode`, `clusterCIDR`, sections `iptables`, `ipvs`, `nftables` (`syncPeriod`, `minSyncPeriod`, `masqueradeAll`, `scheduler`, `strictARP`), `conntrack` (`maxPerCore`, `min`, `tcpEstablishedTimeout`, `tcpCloseWaitTimeout`), `nodePortAddresses`, `metricsBindAddress`. When a setting seems to change behavior, look here first.

#### iptables mode (default for many years)

For each Service and endpoint kube-proxy writes chains in the `nat` table (and `filter` for rejects):

```text
PREROUTING / OUTPUT  → KUBE-SERVICES
KUBE-SERVICES:   -d <ClusterIP> -p tcp --dport 80 → KUBE-SVC-XXXX     (one jump per Service port)
                 (also -m addrtype --dst-type LOCAL → KUBE-NODEPORTS for NodePorts)
KUBE-SVC-XXXX:   -m statistic --mode random --probability 0.33333 → KUBE-SEP-AAAA
                 -m statistic --mode random --probability 0.50000 → KUBE-SEP-BBBB
                 → KUBE-SEP-CCCC                                        (random load balancing, no real round robin)
KUBE-SEP-AAAA:   -s <podIP> → KUBE-MARK-MASQ  (hairpin: pod talking to its own Service)
                 -p tcp → DNAT --to-destination <podIP>:<targetPort>
POSTROUTING:     KUBE-POSTROUTING: -m mark --mark 0x4000 → MASQUERADE   (for NodePort/external traffic needing SNAT)
```

A packet from pod A to a ClusterIP goes via the pod's default route to the node or bridge. Netfilter `PREROUTING` matches `KUBE-SERVICES`, a random `KUBE-SEP` chain is chosen, and `DNAT` rewrites the destination to the pod IP. **conntrack** records the translation, so return packets are un-NAT'd and look like they came from the ClusterIP. The packet is then routed to the pod, via local veth or the CNI overlay/route to another node. The random pick is a slip drawn from a hat with adjusted odds (lab in section 9 checks them).

Costs grow with the cluster. Rule count grows with Services × endpoints, and matching `KUBE-SERVICES` is a linear O(n) chain traversal (hash-based jumps help some cases since 1.2x). Every sync rewrites the whole ruleset with `iptables-restore`, which takes the xtables lock and can take seconds and significant CPU for tens of thousands of rules. Balancing is random and per new connection; established flows stay via conntrack. No endpoint health checking beyond readiness. Per-packet cost stays small; rule update latency becomes large at scale (the cost operators notice first).

#### Why iptables struggles at scale

Rules are a list, so a new connection's first packet walks it until a match, worst case the whole list, growing linearly with Services (O(n)). Updates are the bigger problem: iptables is not incremental, so kube-proxy writes the entire table for every update, which on large clusters can take minutes (risking stale endpoints) while holding `/run/xtables.lock`, contending with CNI plug-ins that also change rules. Community tests suggest no noticeable slowdown until tens of thousands of Services; beyond that consider IPVS.

#### IPVS mode

IPVS (IP Virtual Server) is an L4 load balancer inside netfilter using hash tables. kube-proxy creates a virtual server per ClusterIP:port on a dummy interface `kube-ipvs0`; each endpoint is a real server; a scheduler (`rr`, `lc`, `sh`, `dh`, `sed`, `nq`, via `ipvs.scheduler`) picks among them. Matching uses `ipset` sets (`KUBE-CLUSTER-IP`, `KUBE-NODE-PORT-TCP`) plus a few iptables rules for masquerade. iptables reads rules a line at a time; IPVS jumps straight to the entry for an address.

Lookups are O(1) and updates incremental (add or remove a real server, no full rewrite). More schedulers, connection tracking and graceful termination (weight 0). Needs the `ip_vs*` modules and `ipset`; inspect with `ipvsadm`. With MetalLB in L2 mode `strictARP: true` is required. Caveats: it still uses conntrack and iptables for SNAT and policy; historical bugs; upstream is deprioritising IPVS in favour of nftables, and some CNIs and NetworkPolicy implementations assume iptables.

```bash
ipvsadm -Ln | head -30                  # virtual servers and real servers
ipvsadm -Lnc | head                     # IPVS connection table
ipset list KUBE-CLUSTER-IP | head
ip addr show kube-ipvs0 | head
```

#### Mode comparison

| | iptables | IPVS | nftables | eBPF (Cilium) |
|---|---|---|---|---|
| Lookup | Linear rule traversal | Hash O(1) | Map O(1) | Map O(1), socket-level |
| Update | Full `iptables-restore` | Incremental | Incremental | Incremental |
| LB algorithms | Random | rr, lc, sh, ... | Random (map-based) | Random, Maglev, DSR |
| Scale (10k+ Services) | Poor (seconds-long syncs) | Good | Good | Very good |
| Debuggability | Familiar (iptables-save) | ipvsadm, ipset | nft | Hubble, cilium CLI |
| Dependencies | iptables | ip_vs, ipset | nft kernel support | Kernel BPF features |

### 4. NodePort, LoadBalancer and traffic policies

Something must accept traffic at the cluster edge and hand it to the Service. NodePort and LoadBalancer differ mainly in who opens the door.

#### NodePort path

An external client connects to `<nodeIP>:30080` on any node. Traffic passes `KUBE-NODEPORTS` and the Service chains, and DNAT picks a pod, possibly on another node. Under the `Cluster` policy, **SNAT** masquerades the source as the node's IP so replies return through the receiving node. Costs: an extra hop, lost source IP (pods see the node IP), uneven load.

#### `externalTrafficPolicy`

Like a taxi stand: `Cluster` lets any taxi in the city take the fare; `Local` only taxis at that stand.

- **`Cluster`** (default): any node may forward to any pod. Load spreads across all pods, but the client IP is lost and a hop is added.
- **`Local`:** only endpoints on the receiving node are used; no SNAT, so the client IP is preserved, and no extra hop. A node with no local endpoint fails the load balancer's health check (a `healthCheckNodePort` is allocated and the LB must use it) and drops out. Risks: uneven load with uneven endpoints (3 pods across 10 nodes: the 7 empty nodes take nothing, the 3 carry everything), and dropped connections during rolling updates if the LB health check lags. Use with topology spread and `maxSurge`, or cloud LBs routing directly to pods (NEG/IP target mode). Spread the pods first.

**`internalTrafficPolicy: Local`** does the same for in-cluster clients (node-local DNS caches, per-node daemon Services).

#### LoadBalancer implementations

In the cloud (AWS NLB/ALB, GCP LB, Azure LB), cloud-controller-manager creates the load balancer plus node ports or direct pod targets. By default a cloud `LoadBalancer` Service is public and internet-facing; to keep it inside your private VPC/VNet add the provider's internal annotation (*Kubernetes: Up and Running*, third edition, Chapter 7):

- **GCP (GKE)**: `cloud.google.com/load-balancer-type: "Internal"`
- **AWS (EKS)**: `service.beta.kubernetes.io/aws-load-balancer-internal: "true"`
- **Azure (AKS)**: `service.beta.kubernetes.io/azure-load-balancer-internal: "true"`
- **Alibaba Cloud**: `service.beta.kubernetes.io/alibaba-cloud-loadbalancer-address-type: "intranet"`

Bare metal and GPU clouds use **MetalLB** (L2 ARP/NDP or BGP), **kube-vip**, **Cilium LB IPAM + BGP control plane**, **Calico BGP** or hardware LBs. For inference gateways prefer L7 ingress or Gateway API (5.12) in front of Services; keep L4 for raw TCP (SSH bastions, databases, gRPC with specific needs). An L4 balancer sees only connections; an L7 gateway can read each request.

#### Session affinity and long-lived connections

`sessionAffinity: ClientIP` pins a client IP to one backend for `timeoutSeconds` (default 10800) via the iptables `recent` module or IPVS persistence; it breaks behind NAT where many clients share an IP.

L4 balancing is per connection, but HTTP/2 and gRPC multiplex many requests over one connection, so all of a client's requests hit one pod: the well-known uneven gRPC load problem, severe for inference gateways. Fixes: a headless Service with client-side balancing (gRPC `round_robin`, xDS); L7 proxies (Envoy, Istio, Linkerd, ingress); server `MAX_CONNECTION_AGE`; a service mesh (5.28).

#### Source IP and hairpin

Pod-to-own-Service traffic (hairpin) needs `KUBE-MARK-MASQ` for same-endpoint selection; bridge CNIs also need bridge `hairpin_mode` or promiscuous setups. Pod-to-Service traffic normally keeps the client pod IP as source with no SNAT inside the cluster for iptables and IPVS modes; traffic leaving the cluster is SNAT'd by the CNI or NAT gateway (checkpoint 10 covers the hairpin rule).

### 5. conntrack: the hidden state

On a busy ingress node connections fail at random while the Service, pods and logs look normal: a node table has filled up, conntrack. Every NAT'd Service connection uses an entry (in overlay setups often one on the destination node's reverse path too). `net.netfilter.nf_conntrack_max` sets the maximum (default scales with memory), with hash buckets and per-state timeouts. A full table turns new connections away even with free capacity. TCP established defaults to 5 days; kube-proxy sets `tcpEstablishedTimeout` to 24 h and `tcpCloseWaitTimeout` to 1 h.

When it fills, `dmesg` shows `nf_conntrack: table full, dropping packet`, with random failures on ingress gateways, NAT'd egress and during DNS storms. Fixes: raise `nf_conntrack_max` and buckets, reduce lifetimes, avoid per-request connections, use NodeLocal DNSCache, an eBPF datapath, or `NOTRACK` for UDP DNS with NodeLocal. Monitor utilization and alert near full.

An entry maps pre-NAT protocol/source IP/port/destination IP/port onto the post-NAT values, so later packets get the same translation and responses are un-NAT'd before returning to the source pod.

UDP entries can go stale: when a UDP backend pod (DNS, syslog) is deleted conntrack may keep sending to the old IP until timeout. kube-proxy deletes stale UDP entries when endpoints change, but bugs and races have occurred. Check with `conntrack -L -p udp | grep <svc>`.

Races can add 1 s or 5 s DNS delays: parallel A and AAAA lookups sharing a UDP source port race the DNAT insertion (a kernel conntrack race), so a reply is lost and the client waits. Mitigate with `single-request-reopen`, TCP or NodeLocal DNS; newer kernels fix it (5.11). Asymmetric routing and unexpected SNAT can also break stateful firewalls.

```bash
sysctl net.netfilter.nf_conntrack_max net.netfilter.nf_conntrack_count
conntrack -S | head                       # per-CPU stats: drops, insert_failed, search_restart
conntrack -L | wc -l
conntrack -L -d 10.96.12.34 | head        # entries for a ClusterIP
cat /proc/net/stat/nf_conntrack | head -3
dmesg -T | grep -i conntrack
```

### 7. Debugging Services

Work through the layers in order: **resolve → endpoints → rules → datapath → backend**. Each depends on the one before; if the Service has no ready endpoints, packets are a dead end.

```bash
# 1. Does the Service select pods and do they have ready endpoints?
kubectl get svc vllm -n serving -o wide
kubectl get endpointslices -n serving -l kubernetes.io/service-name=vllm -o yaml | yq '.items[].endpoints'
kubectl get pods -n serving -l app=vllm -o wide           # labels match? Ready?
kubectl describe svc vllm -n serving                      # Endpoints: <none> means selector or readiness problem

# 2. From a client pod: DNS and connectivity
kubectl run -it --rm dbg --image=nicolaka/netshoot --restart=Never -n serving -- bash
  nslookup vllm; dig +short vllm.serving.svc.cluster.local
  curl -v http://vllm.serving.svc.cluster.local/health
  curl -v http://<clusterIP>:80/                           # bypass DNS
  curl -v http://<podIP>:8000/health                       # bypass Service (tests pod/CNI)

# 3. On the node: kube-proxy rules
kubectl -n kube-system logs ds/kube-proxy | tail            # mode, sync errors
iptables-save -t nat | grep -E "vllm|KUBE-SVC" | head -20   # service chain for the ClusterIP
iptables -t nat -L KUBE-SERVICES -n | grep <clusterIP>
nft list ruleset | grep -A3 <clusterIP>                     # nftables mode
ipvsadm -Ln | grep -A4 <clusterIP>                          # ipvs mode
conntrack -L -d <clusterIP>                                  # live translations

# 4. Packets
tcpdump -ni any host <clusterIP> or host <podIP> -c 50       # before/after DNAT: ClusterIP on the pod veth, pod IP after the node
tcpdump -ni <veth> port 8000
```

Start from the symptom, not the component: connection refused points at endpoints; a timeout from only some nodes points at those nodes or the network between them.

| Symptom | Likely cause | Check |
|---|---|---|
| `connection refused` immediately | No ready endpoints (iptables REJECT) or app not listening on targetPort | EndpointSlices, `ss -ltn` in pod |
| Timeout from some nodes only | CNI/overlay issue, NetworkPolicy, kube-proxy not running there, `br_netfilter` off | kube-proxy pod on that node, `sysctl net.bridge.bridge-nf-call-iptables`, route tables |
| Works via PodIP, not ClusterIP | kube-proxy rules missing/stale, conntrack, wrong targetPort | `iptables-save \| grep`, kube-proxy logs, `kubectl get endpointslices` |
| Works inside cluster, not via NodePort/LB | Firewall/security group, `externalTrafficPolicy: Local` with no local pod, LB health check | `healthCheckNodePort`, cloud LB status |
| Client IP is node IP | `externalTrafficPolicy: Cluster` SNAT | Use `Local` or LB with proxy protocol/XFF |
| Sporadic 1-5 s delays on DNS | conntrack UDP race | NodeLocal DNS, single-request-reopen, kernel update |
| Resets during rollouts | Endpoint removal race, no preStop, readiness too eager | 5.7 termination practices |
| Uneven load on gRPC | L4 balancing of long-lived connections | headless + client LB, L7 proxy |
| kube-proxy high CPU / slow updates | iptables mode with huge rule count | IPVS/nftables/eBPF, reduce Services, tune `minSyncPeriod` |
| `Service has no endpoints` for a StatefulSet headless | pods not ready, `publishNotReadyAddresses` needed | Readiness |
| NodePort unreachable on some interfaces | `nodePortAddresses` restrictions | kube-proxy config |

kube-proxy metrics: `kubeproxy_sync_proxy_rules_duration_seconds` and `kubeproxy_sync_proxy_rules_last_timestamp_seconds` (sync time and last run), `kubeproxy_network_programming_duration_seconds` (endpoint change to programming), `kubeproxy_sync_proxy_rules_iptables_total` (rule count). Alert if programming latency exceeds a few seconds or syncs stall.

### 10. Common mistakes

Most Service outages come right after a change: a rollout finishes, pods look healthy, the Service returns nothing.

- **Selectors and ports:** selector not matching pod labels or matching another Deployment's pods; wrong `targetPort`; named ports not matching. Check these first. Clues: `Endpoints: <none>` (selector), refused connections with healthy-looking endpoints (`targetPort`), unexpected client IP (traffic policy).
- Expecting round-robin: iptables mode picks randomly per new connection and long-lived connections stay put. Expecting a ClusterIP to answer ping (ICMP usually not handled).
- `externalTrafficPolicy: Local` without topology spread or LB health checks.
- iptables-mode kube-proxy with tens of thousands of Services while ignoring sync latency; ignoring conntrack limits on ingress/gateway nodes; UDP DNS storms without NodeLocal DNS.
- Treating `ExternalName` as a proxy; using `externalIPs` or exposing NodePort ranges publicly.
- L4 balancing for HTTP/2 or gRPC inference traffic and expecting even load.
- Forgetting NetworkPolicy and host firewalls affect node-to-pod probes and Service traffic.

### 11. Interview angles

Trace what happens in the kernel; do not just name components.

- "How does a ClusterIP work? There's no process; explain what happens to a packet."
- "iptables vs IPVS vs nftables vs eBPF kube-proxy: trade-offs and scale limits."
- "What is an EndpointSlice and why did it replace Endpoints?"
- "Explain `externalTrafficPolicy: Local` vs `Cluster`."
- "A Service works from some pods but not others. How do you debug?"
- "Why does gRPC load balance badly through a Service? Fixes?"
- "What breaks when conntrack fills up? How do you size/monitor it?"
- "How would you expose an inference gateway on bare metal?" (MetalLB/BGP, ingress/Gateway, traffic policy)

### Checkpoint questions (20)

<details>
<summary>1. Why is NO process listening on a Service's `ClusterIP` when you run `ss -tulpn` on a node?</summary>

A `ClusterIP` is a **purely virtual IP** from `--service-cluster-ip-range` (`10.96.0.0/12`); no socket or daemon binds to it. The exception is IPVS mode, where the VIP is bound to the dummy `kube-ipvs0` interface so the kernel treats it as local. When a pod sends to `<ClusterIP>:<port>`, the node's datapath (`netfilter` `iptables`/`nftables` or IPVS rules from `kube-proxy`, or an `eBPF` `cgroup/connect4` program in Cilium) rewrites the destination (`DNAT`) to a healthy `<PodIP>:<targetPort>`.
</details>

<details>
<summary>2. Why can't you `ping <ClusterIP>` even when `curl http://<ClusterIP>:<port>` works?</summary>

In `iptables`/`nftables` modes the `DNAT` rules match only the layer-4 protocol (`TCP`, `UDP`, `SCTP`) and the `--dport` from `Service.spec.ports`. ICMP Echo has no port, matches no `KUBE-SVC-*` rule and is dropped. Test with `curl`, `nc -zv` or `grpcurl` on the declared port.
</details>

<details>
<summary>3. Why did Kubernetes introduce `EndpointSlice`s to replace `Endpoints`?</summary>

The legacy object stored **all** backend IPs in one API object. With 5,000 pods on a 1,000-node cluster: (1) it exceeded etcd's 1.5 MiB object limit; (2) each time **one** pod started, died or flipped readiness, the API server serialized the whole 5,000-endpoint object and sent it to all 1,000 `kube-proxy` watchers, roughly 5,000 × 1,000 = O(N²) traffic. `EndpointSlice` shards into at most **100 endpoints per slice** (`maxEndpointsPerSlice`), so one readiness change updates one small slice.
</details>

<details>
<summary>4. In `iptables` mode, why do the 4 rules in `KUBE-SVC-XXXX` have probabilities `0.25`, `0.33333`, `0.50`, `1.0` and not `0.25` on each?</summary>

Rules are evaluated top to bottom, so rule i is reached only if earlier rules did not match. For N = 4 backends each should get an unconditional 25%:
- **Rule 1:** 1/4 = **0.25** matches 25% of traffic; 75% continues.
- **Rule 2:** 1/3 = **0.33333** of the remaining 75% = 25% of total; 50% continues.
- **Rule 3:** 1/2 = **0.50** of the remaining 50% = 25% of total; 25% continues.
- **Rule 4:** unconditional (**1.0**), taking the last 25%.

In general rule i (from 0) uses **`--probability 1 / (N - i)`**.
</details>

<details>
<summary>5. Why does `iptables`-mode `kube-proxy` degrade beyond about 5,000 Services or 25,000 endpoints?</summary>

Two bottlenecks: every new connection's packet walks the `KUBE-SERVICES` chain (linear O(S) evaluation), and on every endpoint change `kube-proxy` serializes the **entire** NAT table (tens of thousands of lines) and runs `iptables-restore`, which takes the global `xtables` lock and can take seconds and 100% of a core per sync.
</details>

<details>
<summary>6. How does `IPVS`-mode `kube-proxy` work, and what are its six schedulers?</summary>

It creates a dummy interface **`kube-ipvs0`** and binds every `ClusterIP` to it, keeps ClusterIP and NodePort sets in kernel **`ipset` hash tables** (O(1) lookup), and creates one IPVS **Virtual Server** per Service port with one **Real Server** per healthy pod IP, so pods are added or removed without rewriting the ruleset.

Schedulers (`--ipvs-scheduler`): **`rr`** (Round-Robin, default), **`lc`** (Least Connection), **`dh`** (Destination Hashing), **`sh`** (Source Hashing), **`sed`** (Shortest Expected Delay), **`nq`** (Never Queue).
</details>

<details>
<summary>7. How does `nftables`-mode `kube-proxy` improve on `iptables` and `IPVS`?</summary>

It creates one dedicated kernel table (`table ip kube-proxy`) using `nftables` verdict maps (`vmap`) keyed by `(protocol . daddr . dport)`. Lookup is an O(1) hash/map, updates are incremental transactions touching only the changed Service's entries, and it needs no `ip_vs` modules or `kube-ipvs0` interface and never contends for the legacy `xtables` lock with CNI or firewall tools.
</details>

<details>
<summary>8. How does Cilium's eBPF `kube-proxy` replacement (`Socket-LB`) eliminate packet-level `DNAT` and `conntrack` for in-cluster traffic?</summary>

It attaches an eBPF program to the **`cgroup/connect4`** socket hook (and `sendmsg4`). When the app calls `connect(fd, ClusterIP:80)`, the hook rewrites the destination `sockaddr_in` in memory to `<PodIP>:8000` before the first SYN is created, so every packet on the wire already carries the real address: no packet DNAT, no reverse NAT, no Service `conntrack` overhead.
</details>

<details>
<summary>9. What is `conntrack`'s role in an `iptables` Service connection, and what breaks without it?</summary>

Pod A (`10.244.1.5:54321`) connects to ClusterIP `10.96.0.100:80`; `PREROUTING` DNATs to pod B `10.244.2.9:8000`. Pod B replies from `10.244.2.9:8000`; if that reached pod A unchanged, A's stack would `RST` it, since A opened a socket to `10.96.0.100:80`.

`nf_conntrack` records the 5-tuple mapping (pre-NAT `10.244.1.5:54321 -> 10.96.0.100:80` matches post-NAT `10.244.1.5:54321 -> 10.244.2.9:8000`) and un-NATs the return packet back to source `10.96.0.100:80`. Later packets in the flow skip `KUBE-SERVICES` and follow the cached entry.
</details>

<details>
<summary>10. What is "hairpin traffic" (`KUBE-MARK-MASQ`), and why does a Pod talking to its own Service hang without it?</summary>

Pod A (`10.244.1.5`) connects to its own Service and `kube-proxy` picks A itself (`10.244.1.5:8000`). After `DNAT` source and destination are both `10.244.1.5`; A's kernel sees a local source and delivers the `SYN-ACK` internally over `lo`, never sending it out `eth0`, so host `conntrack` never un-NATs it to `10.96.0.100` and the connection hangs.

Fix: the `KUBE-SEP-*` rule `-s 10.244.1.5 -j KUBE-MARK-MASQ` marks hairpin packets (`0x4000`) for `MASQUERADE` (SNAT to the node or bridge IP) in `POSTROUTING`; with bridge `hairpin_mode = 1` the reply goes back out `eth0` through host `conntrack`.
</details>

<details>
<summary>11. Compare `externalTrafficPolicy: Cluster` vs `Local` on a `NodePort` or `LoadBalancer` Service.</summary>

- **`Cluster` (default):** the receiving node balances across **all Ready endpoints in the cluster**, including other nodes, and performs **SNAT (`MASQUERADE`)** so the return comes back through the node holding the conntrack entry. The client's source IP is replaced by the node IP and a cross-node hop is added.
- **`Local`:** only endpoints on the same node are used. No SNAT, so the true client IP is preserved, and no extra hop. A node with no local endpoints returns HTTP `503` on the auto-allocated **`healthCheckNodePort`**, so the cloud LB stops sending to it.
</details>

<details>
<summary>12. Why does a gRPC/HTTP/2 client sending 10,000 requests through a `ClusterIP` Service hit a single `vllm` Pod, and what are the fixes?</summary>

`ClusterIP` balancing (`iptables`, `IPVS`, `nftables`, eBPF `connect4`) is **Layer 4, per TCP connection**: the backend is chosen once at `SYN`/`connect()` and all later packets follow the established socket or conntrack mapping. gRPC and HTTP/2 multiplex thousands of RPCs over one long-lived connection, so all 10,000 land on one pod while the other N-1 GPU pods idle.

Fixes:
1. A **Headless Service (`clusterIP: None`)** with gRPC client-side balancing (`dns:///vllm.serving.svc.cluster.local` with `{"loadBalancingConfig": [{"round_robin": {}}]}`).
2. An **L7 HTTP/2-aware proxy, Gateway API or mesh** (Envoy, Istio, Linkerd, NGINX).
3. `MAX_CONNECTION_AGE` on the gRPC server to force periodic reconnects.
</details>

<details>
<summary>13. What annotations request an internal (VPC-private) `LoadBalancer` on GCP, AWS, Azure and Alibaba Cloud, and what YAML quoting rule applies?</summary>

- **GCP (GKE):** `cloud.google.com/load-balancer-type: "Internal"` (or `networking.gke.io/load-balancer-type: "Internal"`)
- **AWS (EKS):** `service.beta.kubernetes.io/aws-load-balancer-internal: "true"` (or `aws-load-balancer-scheme: "internal"` with the AWS Load Balancer Controller)
- **Azure (AKS):** `service.beta.kubernetes.io/azure-load-balancer-internal: "true"`
- **Alibaba Cloud:** `service.beta.kubernetes.io/alibaba-cloud-loadbalancer-address-type: "intranet"`

`metadata.annotations` is `map[string]string`, so a boolean-looking value like `"true"` must always be quoted.
</details>

<details>
<summary>14. How do you route a Service to an external database or GPU cluster outside Kubernetes (a Service without a `selector`)?</summary>

Create a `Service` without `spec.selector`; the controller does not fill in endpoints. Create a matching **`EndpointSlice`** (or an `Endpoints` object with exactly the Service's `metadata.name`) listing the external IPs and ports. Pods then reach `external-db.default.svc.cluster.local` through normal `ClusterIP` DNAT, and you can later move the backend between external IPs and in-cluster pods without changing application configs.
</details>

<details>
<summary>15. How does MetalLB provide `type: LoadBalancer` on bare-metal GPU clusters in Layer 2 vs BGP mode?</summary>

A cluster-wide `controller` assigns VIPs from an `IPAddressPool`; a per-node `speaker` DaemonSet announces them.
- **Layer 2 (`L2Advertisement`):** one elected `speaker` claims the external IP and answers **ARP (IPv4) / NDP (IPv6)** on the LAN. No router config needed, but all ingress for the VIP enters through one node (a bandwidth bottleneck) and failover takes a few seconds of gratuitous ARP.
- **BGP (`BGPAdvertisement`):** each `speaker` (or each node with local endpoints under `externalTrafficPolicy: Local`) peers over **BGP (TCP 179)** with the top-of-rack switches and advertises a `/32` host route, giving true **ECMP multi-node load balancing**.
</details>

<details>
<summary>16. Why enable `ipvs.strictARP: true` with IPVS mode and MetalLB Layer 2?</summary>

In IPVS mode `kube-proxy` binds every Service IP, including `LoadBalancer` VIPs, to `kube-ipvs0` on every node. With the Linux default `arp_ignore = 0` every node answers ARP for the MetalLB VIP, pulling traffic away from the elected L2 speaker. `strictARP: true` sets `net.ipv4.conf.all.arp_ignore = 1` and `arp_announce = 2`, so nodes answer ARP only for IPs on the physical ingress interface.
</details>

<details>
<summary>17. What are the two drawbacks of relying on `<SVC>_SERVICE_HOST` environment variables instead of CoreDNS?</summary>

1. **Creation order:** the kubelet injects variables only for Services that exist when the pod starts.
2. **Variable explosion:** thousands of Services mean many variables per pod, slowing startup and possibly exceeding the kernel `execve` argument/environment limit (`Argument list too long`), crashing pod startup. Set **`enableServiceLinks: false`**.
</details>

<details>
<summary>18. What is `publishNotReadyAddresses: true` on a Headless Service, and why do StatefulSets and distributed training need it?</summary>

Normally an IP enters an `EndpointSlice`, and CoreDNS returns A/AAAA for `pod-0.svc.ns.svc.cluster.local`, only after the pod passes readiness. Clustered databases (`etcd`, Raft, ZooKeeper) and multi-node PyTorch or MPI jobs need peers to find each other by DNS hostname during initialization, before any pod can become Ready. `publishNotReadyAddresses: true` makes the controller and CoreDNS publish records immediately, even with `ready: false`.
</details>

<details>
<summary>19. How does Topology-Aware Routing (`trafficDistribution: PreferClose`) reduce cross-zone latency and egress cost?</summary>

With `PreferClose` (or `service.kubernetes.io/topology-mode: Auto`) the `EndpointSlice` controller fills `hints.forZones` per endpoint from the node's `topology.kubernetes.io/zone`. `kube-proxy` or Cilium on a node in `us-central1-a` filters to endpoints hinted for that zone, keeping inference and storage traffic in the local zone. If a zone has no healthy endpoints, routing falls back to the whole cluster.
</details>

<details>
<summary>20. Which Prometheus metric measures latency from an endpoint becoming Ready to `kube-proxy` finishing kernel programming?</summary>

**`kubeproxy_network_programming_duration_seconds`**, a histogram from when the Pod or EndpointSlice change was recorded in the API to when `kube-proxy` finished its `iptables-restore`, `ipvs` or `nft` sync. It pairs with **`kubeproxy_sync_proxy_rules_duration_seconds`**, the local kernel rule sync duration.
</details>

## 5.11 DNS and service discovery with CoreDNS

### 1. Records Kubernetes creates

![Kubernetes DNS records, CoreDNS and resolver behaviour](/img/linux-prelims/74a-k8s-dns-records.jpg)

*Figure: Detailed view: records, CoreDNS plugins, ndots and troubleshooting.*

![Kubernetes DNS names and records](/img/linux-prelims/74a-k8s-dns-names-records.jpg)

*Figure: Service FQDN anatomy, record types, ClusterIP vs headless vs StatefulSet DNS.*

Applications ask for names such as `alpaca-prod`; DNS names follow `<name>.<namespace>.svc.<cluster-domain>`, and the cluster domain defaults to `cluster.local`. The DNS server is **CoreDNS** (default since 1.13), a Deployment named `coredns` in `kube-system` behind a Service named `kube-dns` (ClusterIP usually `10.96.0.10`; the legacy name was kept on purpose). CoreDNS watches the API for Services, `EndpointSlices`, Namespaces and optionally Pods, and answers authoritatively for the cluster domain.

| Object | Record |
|---|---|
| ClusterIP Service `svc` in `ns` | `svc.ns.svc.cluster.local.` A (and AAAA for IPv6) → ClusterIP |
| Headless Service (no ClusterIP) | `svc.ns.svc.cluster.local.` A/AAAA → set of ready pod IPs |
| Named port | SRV `_http._tcp.svc.ns.svc.cluster.local.` → target + port; for headless: one SRV per pod |
| StatefulSet pod behind headless Service with `serviceName` | `pod-0.svc.ns.svc.cluster.local.` A → that pod IP (stable per-pod identity) |
| ExternalName Service | CNAME → external name |
| Pod IP (optional `pods insecure`/`verified` mode) | `10-244-3-17.ns.pod.cluster.local.` A → 10.244.3.17 (rarely useful) |
| Pod with `hostname`/`subdomain` and matching headless Service | `hostname.subdomain.ns.svc.cluster.local.` |
| Reverse lookups | PTR for Service IPs and pod IPs |

A = IPv4, AAAA = IPv6, SRV = host and port, CNAME = another name, PTR = address back to name.

Short names work through the pod's search path. From namespace `ns`, `svc` resolves via `svc.ns.svc.cluster.local`, while `svc.other-ns` resolves via `svc.cluster.local`. For cross-namespace access use at least `svc.ns` or the full name; writing the namespace into every cross-namespace reference makes configs readable.

A temporary pod is the easiest place to test:

```bash
kubectl run -it --rm dns --image=registry.k8s.io/e2e-test-images/jessie-dnsutils:1.3 --restart=Never -- sh
nslookup kubernetes.default
dig +short kubernetes.default.svc.cluster.local
dig +short SRV _https._tcp.kubernetes.default.svc.cluster.local
dig +short my-headless.ns.svc.cluster.local          # multiple A records
dig +short pod-0.my-headless.ns.svc.cluster.local
cat /etc/resolv.conf
```

#### Reading a Service name

A query for `alpaca-prod` returns:

```
;; QUESTION SECTION:
;alpaca-prod.default.svc.cluster.local. IN A
;; ANSWER SECTION:
alpaca-prod.default.svc.cluster.local. 30 IN A 10.115.245.13
```

The parts of `alpaca-prod.default.svc.cluster.local.`: `alpaca-prod` is the Service, `default` the namespace, `svc` says it is a Service (leaving room for other object types), and `cluster.local.` the cluster base domain (administrators can change it to keep names unique across clusters). Inside your own namespace the short name is enough; across namespaces use `alpaca-prod.default` or the FQDN.

### 2. Resolver behaviour inside pods

![Pod resolver, search domains and ndots](/img/linux-prelims/74b-k8s-pod-resolver-ndots.jpg)

*Figure: How resolv.conf and ndots:5 expand lookups.*

A pod looking up `api.example.com` can send 8 or more queries before it gets an answer. The kubelet writes `/etc/resolv.conf` according to `dnsPolicy`:

| `dnsPolicy` | Result |
|---|---|
| `ClusterFirst` (default) | `nameserver <kube-dns ClusterIP>`; search domains `<ns>.svc.<domain> svc.<domain> <domain>` plus the node's; `options ndots:5`. Non-cluster names are forwarded upstream by CoreDNS |
| `Default` | Inherit the node's resolver config. **Not** the default policy despite the name |
| `ClusterFirstWithHostNet` | For `hostNetwork: true` pods that still want cluster DNS |
| `None` | Use only `dnsConfig` (custom nameservers, searches, options) |

```yaml
spec:
  dnsPolicy: ClusterFirst
  dnsConfig:
    options:
      - { name: ndots, value: "2" }
      - { name: single-request-reopen }
      - { name: timeout, value: "2" }
      - { name: attempts, value: "3" }
    searches: ["extra.example.com"]
```

`dnsConfig` adds tuning on top of the policy; the pod stays on the cluster resolver.

#### The ndots:5 problem

`ndots:5` means a name with fewer than 5 dots is tried with the search domains first. Looking up `api.example.com` (2 dots) from namespace `ml`, each name gets an A and an AAAA query:

1. `api.example.com.ml.svc.cluster.local` → NXDOMAIN
2. `api.example.com.svc.cluster.local` → NXDOMAIN
3. `api.example.com.cluster.local` → NXDOMAIN
4. `api.example.com.<node-search>` → NXDOMAIN (once per node search domain)
5. `api.example.com.` → answer

That is 8 or more queries for one hostname. For workloads calling external services often (datasets, APIs) this multiplies CoreDNS load and latency, and every failed lookup shows up as NXDOMAIN in the logs.

Ways to cut it down:

- Use **fully qualified names with a trailing dot** (`api.example.com.`) for external endpoints; the dot skips the search list. This is the first change to make.
- Lower `ndots` to 2 via `dnsConfig` for pods that mostly call external names. `api.example.com` is then tried as absolute first; one-dot in-cluster names like `svc.ns` still use the search path, and zero-dot names (`svc`) always do.
- CoreDNS `autopath` completes the search path server-side (needs pod mode `verified`, adds API server load).
- Run NodeLocal DNSCache so repeated NXDOMAINs are cached per node.
- Avoid Alpine/musl for name-heavy work: older musl resolvers query all nameservers in parallel and have `ndots` and TCP fallback quirks.

glibc sends A and AAAA queries in parallel from the same socket, which causes the conntrack race below. `single-request` and `single-request-reopen` serialize them (the latter also reopens the socket, at some latency cost); `use-vc` forces TCP.

### 3. CoreDNS architecture

A pod's query goes from its resolver (appending search domains) to the node-local cache if one exists, then to CoreDNS on a miss. The `kubernetes` plugin answers cluster names from its copy of the API data; anything else goes to the `forward` plugin and the upstream resolver.

CoreDNS is a chain of plugins configured in the Corefile (ConfigMap `kube-system/coredns`). Plugin order is fixed at compile time, not by the order in the file.

```text
.:53 {
    errors
    health { lameduck 5s }
    ready
    kubernetes cluster.local in-addr.arpa ip6.arpa {
        pods insecure
        fallthrough in-addr.arpa ip6.arpa
        ttl 30
    }
    prometheus :9153
    forward . /etc/resolv.conf {
        max_concurrent 1000
        prefer_udp
    }
    cache 30
    loop
    reload
    loadbalance
}
```

`.:53` answers every zone on port 53. `fallthrough` lets the `kubernetes` plugin hand a query to the next plugin when it has no record (used here for reverse lookups).

| Plugin | Function |
|---|---|
| `errors` | Log errors |
| `health` / `ready` | Liveness (`:8080/health`, `lameduck` drains) and readiness (`:8181/ready`) |
| `kubernetes` | Answers for the cluster domain from API objects; options `pods disabled\|insecure\|verified`, `ttl`, `fallthrough` |
| `forward` | Send non-cluster queries upstream (node resolv.conf or explicit list); policies `random`, `round_robin`, `sequential`; TLS/DoT |
| `cache` | Cache positive and negative responses (`cache 30`); prefetch |
| `loop` | Detect forwarding loops: CoreDNS crashes with "Loop detected" when node resolv.conf points to 127.0.0.53 (systemd-resolved); set kubelet `resolvConf: /run/systemd/resolve/resolv.conf` |
| `reload` | Auto-reload on Corefile change |
| `loadbalance` | Randomise order of A records |
| `prometheus` | Metrics |
| `rewrite` / `hosts` / `template` | Rewrite names, serve a hosts file, synthesize records by regex |
| `autopath` | Server-side search path completion |
| `log` | Query logging (verbose; debugging only) |

### 4. Scaling and hardening

![CoreDNS scaling and hardening](/img/linux-prelims/74c-k8s-coredns-scaling.jpg)

*Figure: NodeLocal DNSCache, CoreDNS autoscaling, ndots tuning and diagnosis.*

The first DNS outage many teams see happens when a big job starts: thousands of pods look up names at once and CoreDNS, sized for normal traffic, falls behind. Plan that load before the job starts.

#### NodeLocal DNSCache

`node-local-dns` runs a caching CoreDNS as a `DaemonSet` on every node, listening on the link-local `169.254.20.10` (and optionally the `kube-dns` ClusterIP) via a dummy interface and NOTRACK iptables rules. Pods query the local cache with no DNAT, no conntrack and no cross-node hop. Misses go over **TCP** to upstream `kube-dns`, which avoids the UDP conntrack race, and negative caching damps NXDOMAIN storms.

To install, take the manifest from the Kubernetes repository matching your version, set `__PILLAR__LOCAL__DNS__`, `__PILLAR__DNS__SERVER__` and `__PILLAR__DNS__DOMAIN__`, then point the kubelet `clusterDNS` at the link-local IP (or leave it and use the dummy-interface binding in iptables mode).

If a node's cache fails, that node's pods lose DNS until it restarts. Run it as a critical DaemonSet with `maxUnavailable: 10%` and readiness checks, and decide the fallback to cluster DNS before rollout. With Cilium, use its DNS proxy or `localRedirectPolicy`.

#### The conntrack/UDP race and 5-second delays

The symptom is a lookup taking exactly 5 s (the default resolver timeout) or intermittent `EAI_AGAIN`. glibc sends the A and AAAA queries from the same UDP socket at the same time. Both packets hit netfilter `conntrack` together, and the DNAT kube-proxy applies to reach the kube-dns ClusterIP races on entry insertion; one packet is dropped and the resolver waits, times out and retries.

Each fix removes one ingredient: NodeLocal DNSCache removes the DNAT; `single-request-reopen` separates the two queries; DNS over TCP avoids the race; kernels 5.0+ with later patches mostly fix it; an eBPF kube-proxy replacement avoids conntrack for socket load balancing; app-side pooling and caching reduce simultaneous lookups. For exact 5-second delays, check conntrack counters before changing the application.

#### Other hardening and operations

- Keep CoreDNS and the Corefile in GitOps and test changes in staging; check version skew against Kubernetes releases.
- Each default-deny namespace needs a NetworkPolicy allowing DNS egress (UDP and TCP 53) to `kube-dns` and the node-local IP (see 5.15), or no pod can resolve names.
- Limit abusive clients with pod quotas and per-pod QPS alerts; per-client metrics need query logging.
- Watch for DNS exfiltration and tunnelling via anomaly logging. Do not expose CoreDNS outside the cluster.
- TTL: the `kubernetes` plugin uses `ttl 30` (some distributions 5s). Short TTL plus cache keeps endpoints fresh; a long TTL delays failover for headless discovery.
- Dual-stack: AAAA lookups for Services without IPv6 return NODATA but still cost a query; serialise with `single-request` or use address-family hints.

### 7. Debugging method

Work through these in order and stop at the first fault; each step rules out one layer, from the client toward the server, then network and kernel.

1. **Is it DNS at all?** From the failing pod run `getent hosts svc.ns` and `dig`. If `curl` works by IP but the name fails, it is DNS.
2. **Which resolver?** `cat /etc/resolv.conf`: the nameserver should match `kube-dns` or the node-local cache. Note `ndots`, search list and `dnsPolicy`.
3. **Is CoreDNS healthy?** Pods Running and Ready, endpoints present, no `loop`, `SERVFAIL` or forward errors in logs. Query its pod IP directly: `dig @<coredns-pod-ip> kubernetes.default.svc.cluster.local`.
4. **Compare paths.** Via the ClusterIP tests kube-proxy and the CNI; via the pod IP tests CoreDNS alone; via the node-local cache tests that layer.
5. **Check the upstream.** CoreDNS can be healthy and still fail external names. Run `dig @<upstream> example.com` from the CoreDNS pod or node; check `forward` health, firewall or security group for UDP and TCP 53, and the node's `resolv.conf`.
6. **Do the records exist?** An empty headless Service returns no A records; check selectors and endpoints, namespace spelling, `fallthrough` and `pods` mode.
7. **Capture packets.** `tcpdump -ni any port 53` on the node or in the pod's network namespace. Look for unanswered queries, 5 s retransmits, and truncated UDP responses (TC bit) that fall back to TCP; blocked TCP/53 breaks large responses.
8. **Measure timing.** `dig +stats`, `time getent hosts`, `strace -T` on the client; the CoreDNS request duration histogram from the server side.
9. **Compare search paths.** `dig name.` (absolute) vs `dig name` (search list); count the NXDOMAINs.
10. **Check conntrack.** `conntrack -S` and `conntrack -L -p udp --dport 53 | wc -l`; look at `insert_failed` and note the kernel version.

| Symptom | Likely cause | Fix |
|---|---|---|
| CoreDNS CrashLoop "Loop detected" | Upstream is itself/127.0.0.53 | Kubelet `resolvConf` to real upstream file; `forward . 10.x.x.x` |
| `SERVFAIL` for external names | Upstream unreachable, firewall, forward misconfigured | Test from CoreDNS pod; fix routes/SG; add secondary upstream |
| `NXDOMAIN` for existing Service | Wrong namespace/search, headless with no ready pods, label mismatch | FQDN, endpoints |
| Random 5 s delays | UDP conntrack race | NodeLocal DNS, `single-request-reopen`, TCP |
| High NXDOMAIN rate and load | ndots:5 + external names | FQDNs with trailing dot, lower ndots, autopath, node-local |
| hostNetwork pods can't resolve | `ClusterFirst` ignored for hostNetwork | `ClusterFirstWithHostNet` |
| Failures during CoreDNS rollout | No lameduck/PDB, single replica | `lameduck`, PDB, 3+ replicas |
| External works, cluster names fail | `kubernetes` plugin API access (RBAC), wrong cluster domain | CoreDNS logs, ClusterRole, `clusterDomain` consistent between kubelet and Corefile |
| Large responses fail | Blocked TCP/53, EDNS issues | Allow TCP, check MTU |

### 9. Common mistakes

- Assuming `Default` is the default `dnsPolicy`.
- Forgetting `ClusterFirstWithHostNet` for host-network pods.
- Leaving `ndots:5` on workloads with many external calls, then wondering why CoreDNS is saturated.
- Running two CoreDNS replicas for a 2,000-node cluster, with no PDB or lameduck and CPU-throttled pods.
- Pointing the CoreDNS upstream at the systemd-resolved stub (a loop).
- Blocking TCP/53 or large EDNS packets at firewalls.
- Assuming a low TTL helps JVM or gRPC clients that cache indefinitely.
- Gating worker readiness on peer discovery without `publishNotReadyAddresses`.
- Forgetting DNS egress in default-deny NetworkPolicies.
- Editing the Corefile by hand in production (lost on upgrade), or using Pod DNS A records (`10-0-0-1.ns.pod...`) as workload identity.

### 10. Interview angles

A strong answer walks the path in order: pod resolver, search list, ndots, then the CoreDNS plugin that answers.

- What happens when a pod resolves `my-service`? Walk through `resolv.conf`, the search domains and CoreDNS.
- What is `ndots:5`? What problems does it cause, and how do you fix them?
- How is a headless Service different in DNS? Why do StatefulSets need it?
- What causes 5-second DNS delays in Kubernetes? How does NodeLocal DNSCache help?
- How would you scale CoreDNS for a 5,000-node cluster?
- Explain the Corefile plugins you would use for a split-horizon setup.
- A distributed training job hangs at startup while resolving peers. Why might that be?
- How do you debug a cluster-wide DNS failure?

### Checkpoint questions (20)

<details>
<summary>1. What DNS records does CoreDNS create for a standard `ClusterIP` Service versus a `Headless` Service (`clusterIP: None`)?</summary>

- **ClusterIP** (e.g. `vllm` in `serving`): A/AAAA `vllm.serving.svc.cluster.local.` → the single virtual IP (e.g. `10.96.45.12`). Each named port also gets an SRV, e.g. `_http._tcp.vllm.serving.svc.cluster.local.` → `0 100 80 vllm.serving.svc.cluster.local.`.
- **Headless** (e.g. `trainer` in `ml`): `trainer.ml.svc.cluster.local.` returns the IPs of all ready backing pods (all pods if `publishNotReadyAddresses: true`). For StatefulSet pods (`serviceName: trainer`) or pods with `hostname` and `subdomain: trainer`, each pod also gets its own record: `trainer-0.trainer.ml.svc.cluster.local.` → that pod's IP.
</details>

<details>
<summary>2. Compare the four `dnsPolicy` values on a Pod spec (`ClusterFirst`, `Default`, `ClusterFirstWithHostNet`, `None`).</summary>

1. **`ClusterFirst`** (default when `hostNetwork` is false): queries go to `kube-dns` or NodeLocal DNSCache with the cluster search domains; external names are forwarded upstream by CoreDNS.
2. **`Default`**: not the default. The pod inherits the worker node's `/etc/resolv.conf`, so it cannot resolve `.cluster.local` names unless the node itself uses CoreDNS.
3. **`ClusterFirstWithHostNet`**: needed for `hostNetwork: true` pods that still must resolve Service names; plain `ClusterFirst` falls back to `Default` behaviour under `hostNetwork`.
4. **`None`**: ignore generated settings and build `resolv.conf` only from `spec.dnsConfig` (`nameservers`, `searches`, `options`).
</details>

<details>
<summary>3. Why does a single lookup of `api.huggingface.co` inside a Pod in namespace `ml` generate 8 DNS queries by default?</summary>

`resolv.conf` has `ndots:5` and `search ml.svc.cluster.local svc.cluster.local cluster.local`. The name has 2 dots (< 5), so the resolver appends each search domain first, sending A and AAAA at each step:
1. `api.huggingface.co.ml.svc.cluster.local.` → NXDOMAIN (2 queries)
2. `api.huggingface.co.svc.cluster.local.` → NXDOMAIN (2)
3. `api.huggingface.co.cluster.local.` → NXDOMAIN (2)
4. `api.huggingface.co.` → NOERROR (2)

Total 8 queries, 6 of them wasted NXDOMAINs.
</details>

<details>
<summary>4. What are the four best ways to eliminate `ndots:5` query amplification on GPU workloads that make heavy external S3/GCS/HuggingFace calls?</summary>

1. **Trailing dot** on external FQDNs (`api.huggingface.co.`), which marks an absolute name and skips the search list.
2. **`ndots: "2"`** in `spec.dnsConfig.options`: names with 2+ dots are tried absolute first, while `vllm` and `vllm.serving` still use the search domains.
3. **NodeLocal DNSCache** at `169.254.20.10`, caching NXDOMAINs on each node.
4. Use cross-namespace Service names with at least `.svc.cluster.local.` in hot paths.
</details>

<details>
<summary>5. In CoreDNS's `Corefile`, does changing the text order of plugins inside a server block change the order in which plugins execute?</summary>

No. Execution order is compiled into the binary via `plugin.cfg` (`errors` and `log` wrap the chain, `rewrite` before `hosts`, `hosts` before `kubernetes`, `cache` wraps `kubernetes` and `forward`, `forward` near the end). Reordering stanzas changes nothing.
</details>

<details>
<summary>6. What do `health { lameduck 5s }` and `ready` do in the CoreDNS `Corefile`?</summary>

- `ready` serves `:8181/ready` for the `readinessProbe`; it returns `200` only after all plugins finish starting, including the `kubernetes` plugin's initial Service and `EndpointSlice` sync.
- `health { lameduck 5s }` serves `:8080/health` (liveness). On `SIGTERM` during a rollout or drain, CoreDNS keeps answering for 5 seconds while readiness already fails, giving kube-proxy and NodeLocal DNSCache time to remove the pod from `EndpointSlices`.
</details>

<details>
<summary>7. What causes CoreDNS Pods to crash-loop with `plugin/loop: Loop ... detected for zone "."`, and how do you fix it?</summary>

At startup the `loop` plugin sends a random probe query to itself. If it returns to the same process through `forward . /etc/resolv.conf`, CoreDNS exits fatally, preventing a packet storm. This happens on nodes (e.g. Ubuntu with systemd-resolved) whose `/etc/resolv.conf` lists `127.0.0.53` or `127.0.0.1`; inside the CoreDNS pod that address points back at CoreDNS.

Fix: set `resolvConf: /run/systemd/resolve/resolv.conf` in `KubeletConfiguration`, or give `forward` explicit upstream IPs (`forward . 10.0.0.2`).
</details>

<details>
<summary>8. Explain the root cause of the classic Kubernetes "5-Second DNS Timeout" (`conntrack` UDP race) and why it happens with `glibc`.</summary>

`getaddrinfo` in glibc sends the A and AAAA UDP queries in parallel from the same socket (same source IP and port) to `10.96.0.10:53`. In iptables mode without NodeLocal DNSCache:
1. Both packets reach netfilter before any `conntrack` entry exists.
2. Both go through `KUBE-SVC-*` and may be DNATed to different CoreDNS pods.
3. When both insert their 5-tuple into `nf_conntrack`, the second loses the race (`insert_failed`) and is silently dropped.
4. The client waits the full 5-second `resolv.conf` timeout before retrying.
</details>

<details>
<summary>9. How does `NodeLocal DNSCache` (`169.254.20.10`) solve both CoreDNS scale bottlenecks and the 5-second UDP race?</summary>

A `DaemonSet` binds a caching CoreDNS to a dummy interface at `169.254.20.10` (and the kube-dns ClusterIP on that node).
1. **Bypasses DNAT and conntrack:** `iptables -t raw` NOTRACK rules cover port 53 to those addresses, so pod-to-cache packets never enter conntrack or kube-proxy DNAT. The race disappears and conntrack entries are saved.
2. **Upgrades misses to TCP:** cache misses (positive and NXDOMAIN are cached in RAM) go to the central kube-dns Service over multiplexed TCP (`prefer_tcp`) instead of lossy UDP.
</details>

<details>
<summary>10. What does `options single-request-reopen` in `dnsConfig` do when `NodeLocal DNSCache` is not installed?</summary>

`single-request` makes glibc send the A query, wait for its response, then send AAAA, so they never race. `single-request-reopen` instead uses different sockets (different source ports) for A and AAAA and reopens a socket on timeout. Each packet gets its own conntrack 5-tuple, so neither is dropped.
</details>

<details>
<summary>11. How does the `Cluster Proportional Autoscaler` (`CPA`) scale CoreDNS, and why pair it with HPA or a minimum floor?</summary>

Unlike an HPA, which reacts after CPU spikes, CPA watches the count of schedulable nodes and cores and sets `coredns` `spec.replicas` ahead of time with a linear or ladder formula (e.g. `coresPerReplica: 256`, `nodesPerReplica: 16`, `min: 3`). A cluster growing from 50 to 1,000 GPU nodes gets CoreDNS scaled to 63+ replicas before the training pods launch. The `min` floor keeps availability at small sizes.
</details>

<details>
<summary>12. How do you configure Split-Horizon DNS (a Stub Domain for `corp.internal`) and an in-cluster hostname alias (`rewrite` vs. `hosts`) in CoreDNS?</summary>

- **Stub domain:** add a server block that forwards `corp.internal` to internal DNS:
  ```text
  corp.internal:53 {
      errors
      cache 30
      forward . 10.1.0.53 10.1.0.54
  }
  ```
- **Alias to an in-cluster Service:** `rewrite name exact weights.internal.local minio.storage.svc.cluster.local` changes the query name before the `kubernetes` plugin sees it.
- **Static IP mapping:** `hosts { 10.20.0.15 nfs-filer.lab.local; fallthrough }`. Always include `fallthrough` so unmatched queries continue to `kubernetes` or `forward`.
</details>

<details>
<summary>13. Why does a multi-node PyTorch `torchrun` job using a `StatefulSet` + Headless Service deadlock at startup if a `readinessProbe` is configured and `publishNotReadyAddresses` is `false`?</summary>

Workers resolve `trainer-0.trainer` (`--rdzv_endpoint=trainer-0.trainer.ml.svc.cluster.local:29500`) while starting, and rendezvous finishes only when all ranks connect. But `trainer-0` does not pass readiness until those connections arrive, and with `publishNotReadyAddresses: false` CoreDNS does not publish its A record until it is Ready. Workers get NXDOMAIN, `trainer-0` never gets connections: deadlock. Setting `publishNotReadyAddresses: true` publishes each pod's record as soon as it has an IP.
</details>

<details>
<summary>14. How can CoreDNS negative caching (`NXDOMAIN`) delay distributed training startup by 30 seconds, and how should worker startup scripts handle it?</summary>

If `trainer-7` starts 500 ms before `trainer-0` has a Pod IP, it gets NXDOMAIN for `trainer-0.trainer.ml...`. CoreDNS `cache` and NodeLocal DNSCache cache negatives up to the SOA minimum TTL (default 30 s; tune with `cache { denial <size> <ttl> }`). So even if `trainer-0` is up a second later, NXDOMAIN may be served for 5–30 s. Handle it by:
1. Lowering the negative TTL for batch clusters (e.g. `denial 9984 5`).
2. Retrying DNS with backoff for 60–120 s (`rdzv_timeout`) instead of crashing on the first `gaierror` (`EAI_NONAME`).
</details>

<details>
<summary>15. Why do Java (JVM) and long-lived Python/gRPC clients sometimes keep sending traffic to dead Pod IPs after a Headless Service endpoint changes?</summary>

DNS cannot push staleness to clients. The JVM caches successful lookups forever with a SecurityManager, or 30 s without; set `networkaddress.cache.ttl=5` and `networkaddress.cache.negative.ttl=0`. Python HTTP pools (`urllib3`, `requests`, `aiohttp`) keep established keep-alive sockets and never re-query DNS while they stay open. gRPC's `dns:///` resolver has a minimum 30 s re-resolution interval unless a connection failure triggers reconnect.
</details>

<details>
<summary>16. Why must every namespace with a `default-deny-egress` `NetworkPolicy` include a DNS egress allow rule, for BOTH UDP and TCP port 53?</summary>

Once an egress policy selects a pod, all non-allowed outbound traffic is blocked, including DNS to kube-dns (`10.96.0.10`) and NodeLocal DNSCache (`169.254.20.10`). Allow UDP and TCP 53 to `kube-system` (`k8s-app: kube-dns`) and `169.254.20.10/32`. With UDP only, small lookups work, but a large response (headless Service with 30+ pod IPs, SRV over 512 bytes or the EDNS0 MTU) sets the TC bit and falls back to TCP/53, which then hangs and times out.
</details>

<details>
<summary>17. In the CoreDNS `kubernetes` plugin, what is the difference between `pods disabled`, `pods insecure`, and `pods verified`?</summary>

The setting controls answers for Pod-IP A queries like `10-244-3-17.<ns>.pod.cluster.local.`.
- **`disabled`:** no `.pod.cluster.local` answers; most common when you only need Service and headless discovery.
- **`insecure`:** kubeadm default; builds the answer by parsing the dashed IP without checking the API that the pod exists in `<ns>`.
- **`verified`:** checks the pod informer cache before answering, so CoreDNS must watch every Pod, raising memory and API watch traffic on very large clusters.
</details>

<details>
<summary>18. What does the `fallthrough` directive do inside the `kubernetes` or `hosts` plugin?</summary>

An authoritative plugin normally returns `NXDOMAIN` immediately on a miss. With `fallthrough [zones...]` (e.g. `fallthrough in-addr.arpa ip6.arpa` in `kubernetes`, or bare `fallthrough` in `hosts`), a miss passes to the next plugin (`kubernetes` or `forward`) instead.
</details>

<details>
<summary>19. Which Prometheus metrics on `:9153/metrics` indicate CoreDNS trouble, and what should you alert on?</summary>

1. `coredns_dns_responses_total{rcode="SERVFAIL"}`: unreachable upstream, timeouts, plugin errors; alert above about 1% of responses.
2. `coredns_dns_responses_total{rcode="NXDOMAIN"}` spikes: `ndots:5` amplification or clients polling nonexistent names.
3. `coredns_dns_request_duration_seconds_bucket`: alert when p99 exceeds 50–100 ms.
4. `coredns_forward_healthcheck_failures_total`: failing upstreams.
5. `coredns_panics_total` must stay 0. Also watch `container_cpu_cfs_throttled_periods_total` on `coredns` pods; never set a tight `limits.cpu`.
</details>

<details>
<summary>20. How do you isolate whether a Pod's DNS failure is caused by (a) Pod `/etc/resolv.conf`, (b) `kube-proxy` `ClusterIP` routing, (c) a specific CoreDNS Pod, or (d) the upstream resolver?</summary>

Start from a `netshoot` or `dnsutils` debug container in the affected namespace.
1. `cat /etc/resolv.conf`: check `nameserver`, `search`, `options`.
2. Query a CoreDNS pod IP directly, skipping the ClusterIP: `dig @<coredns-pod-ip> kubernetes.default.svc.cluster.local`. If the pod IP answers but `@10.96.0.10` fails, the fault is kube-proxy, the CNI or a NetworkPolicy, not CoreDNS. Repeat across individual CoreDNS pods to find a bad one.
3. Query an in-cluster and an external name against the same pod IP. If the cluster name works but `example.com` returns `SERVFAIL` or times out, the fault is `forward` upstream reachability; confirm with `dig @<upstream-ip> example.com` from the node.
</details>

## 5.12 Ingress, load balancers and the Gateway API

### 1. Layers of load balancing

![Layers of load balancing in Kubernetes](/img/linux-prelims/75a-k8s-lb-layers.jpg)

*Figure: How a request travels from cloud LB through ingress, Service and kube-proxy to a pod.*

A request passes through several layers, each making a different kind of decision; knowing which layer acted tells you where to look. In the figure, the 5% canary branch leaves the gateway for a separate Service, model-v2.

**L4 (TCP/UDP)** balancing spreads connections without looking at the protocol: Services (5.10), `type: LoadBalancer`, cloud NLBs, MetalLB, IPVS. It is fast and protocol-agnostic, but cannot route by URL or retry a single request, and long-lived connections stick. A client sending three chat requests over one connection gets one backend for all three.

**L7 (HTTP and gRPC)** balancing terminates the protocol and decides per request: routing by host, path or header, retries, timeouts, circuit breaking, rate limiting, auth, rewrites, and even per-request balancing over HTTP/2. That is why uneven load shows up so often with HTTP/2 and gRPC behind L4.

A typical stack: an external L4 load balancer gives one stable IP, behind it an L7 gateway Deployment or DaemonSet forwards to Services and pods. Cloud L7 balancers (ALB, GCP HTTP(S) LB) can skip node hops by routing straight to pods with NEG/IP targets. When traffic goes wrong, first decide whether L4 or L7 made the decision.

### 2. Ingress

An **Ingress** (`networking.k8s.io/v1`) declares L7 routing rules. An **Ingress controller**, a separate deployment you install, watches Ingress objects and configures a proxy from them; Kubernetes ships none by default. `IngressClass` selects which controller handles an Ingress, via `spec.ingressClassName`.

The annotations below tune timeouts, body size and rate limits (specific to ingress-nginx; another controller may not understand them), and the `tls` block points at a Secret that cert-manager creates and renews.

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: llm-api
  namespace: serving
  annotations:                                   # controller-specific behaviour (ingress-nginx examples)
    nginx.ingress.kubernetes.io/proxy-read-timeout: "600"
    nginx.ingress.kubernetes.io/proxy-send-timeout: "600"
    nginx.ingress.kubernetes.io/proxy-body-size: "64m"
    nginx.ingress.kubernetes.io/proxy-buffering: "off"          # token streaming (SSE)
    nginx.ingress.kubernetes.io/limit-rps: "20"
    cert-manager.io/cluster-issuer: letsencrypt-prod
spec:
  ingressClassName: nginx
  tls:
    - hosts: [llm.example.com]
      secretName: llm-example-tls                # cert-manager creates and renews this Secret
  rules:
    - host: llm.example.com
      http:
        paths:
          - path: /v1/chat
            pathType: Prefix                      # Exact | Prefix | ImplementationSpecific
            backend:
              service: { name: vllm, port: { number: 80 } }
          - path: /v1/embeddings
            pathType: Prefix
            backend:
              service: { name: embeddings, port: { name: http } }
```

`llm.example.com/v1/chat/completions` matches the first prefix and goes to `vllm`; `/v1/embeddings` goes to `embeddings`.

Ingress itself covers virtual hosting by `Host`, path routing (`Exact`, `Prefix`), TLS termination via Secrets holding `tls.crt` and `tls.key`, and a default backend. Everything else (rewrites, redirects, auth, rate limits, timeouts, canary, CORS, WAF) is a controller-specific, untyped annotation, not portable, and a typo fails silently. That is the main reason the Gateway API exists; the Ingress API is frozen.

Four operational details:

1. **Paths reach the backend unmodified.** A request for `/a/` matching `path: /a` is forwarded as `GET /a/`. If the backend expects `/`, it returns `404`. Fix with a rewrite (`nginx.ingress.kubernetes.io/rewrite-target` or a Gateway API `URLRewrite` filter).
2. **Precedence:** `Exact` beats `Prefix`; among `Prefix` rules the longest match wins.
3. **Defaults:** an `IngressClass` annotated `ingressclass.kubernetes.io/is-default-class: "true"` handles Ingresses with no `ingressClassName`; `spec.defaultBackend` handles requests matching no rule.
4. **Container-native load balancing:** GKE NEGs, or the AWS Load Balancer Controller with `alb.ingress.kubernetes.io/target-type: ip`, let the cloud LB send traffic straight to Pod IPs, skipping `NodePort` and `kube-proxy`, and integrate with Cloud Armor, Cloud CDN, IAP or AWS WAF.

#### The case for Ingress

A Service routes only by destination IP and port, and in a cloud each `LoadBalancer` Service creates its own external load balancer (e.g. an ELB), which gets expensive. Ingress works at layer 7: it reads the HTTP `Host` header and path, so one entry point serves many applications, cutting cost. Ingress does not replace Services: the controller runs in the cluster, so clients still reach it through a NodePort or LoadBalancer Service, and it is strongest with HTTP.

#### Host-based routing

Each Ingress below names a host; the proxy checks the Host header to choose. (Field names `serviceName`/`servicePort` are the older style from *Kubernetes: Up and Running*; current `networking.k8s.io/v1` uses `service.name` and `service.port.number` plus `pathType`.)

```yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: hotels-ingress
spec:
  rules:
  - host: bookhotels.com
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service: { name: hotels, port: { number: 80 } }
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: flights-ingress
spec:
  rules:
  - host: bookflights.com
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service: { name: flights, port: { number: 80 } }
```

Subdomain-based routing is a common follow-on: one platform domain with a subdomain per application or SaaS tenant (`tenantA.example.com`).

#### Annotations and gotchas

Annotations apply to the whole Ingress object, are easy to get wrong and hard to validate, and behave differently across controllers. To narrow their scope, split one Ingress into several; the controller merges them. Duplicate or conflicting settings across Ingress objects have undefined behaviour.

#### Serving TLS

Create a Secret with the certificate and key and reference it from the Ingress:

```bash
kubectl create secret tls tls-secret-name --cert <certificate-pem-file> --key <private-key-pem-file>
```

```yaml
apiVersion: v1
kind: Secret
metadata:
  name: tls-secret-name
type: kubernetes.io/tls
data:
  tls.crt: <base64 encoded certificate>
  tls.key: <base64 encoded private key>
---
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: tls-ingress
spec:
  tls:
  - hosts:
    - alpaca.example.com
    secretName: tls-secret-name
  rules:
  - host: alpaca.example.com
    http:
      paths:
      - path: /
        pathType: Prefix
        backend:
          service: { name: alpaca, port: { number: 8080 } }
```

If several Ingress objects name certificates for the same hostname, behaviour is undefined. Managing TLS secrets by hand is hard; Let's Encrypt (free, API-driven CA) with **cert-manager** (open source, CNCF) automates issuance and renewal into the same Secret.

#### Controllers

| Controller | Proxy | Notes |
|---|---|---|
| **ingress-nginx** (community) | NGINX | Most common; huge annotation set; snippet annotations are risky (disable `allow-snippet-annotations`); check maintenance status for your timeline |
| NGINX Inc. Ingress Controller / NGINX Gateway Fabric | NGINX / NGINX Plus | Commercial option; Gateway API-based fabric |
| **Traefik** | Traefik | Dynamic config, CRDs (IngressRoute), middlewares |
| **HAProxy Ingress** | HAProxy | High performance, rich TCP features |
| **Envoy-based**: Contour, Emissary, Envoy Gateway, Istio ingress gateway, Cilium Gateway/Ingress | Envoy | xDS dynamic config, gRPC/HTTP2 first-class; foundation for Gateway API implementations and meshes |
| **Cloud**: AWS Load Balancer Controller, GKE Ingress/Gateway, AGIC (Azure) | Cloud LB | Managed, WAF/IAM integration; may route to pod IPs |
| **Kong, Apache APISIX, Ambassador** | Envoy/NGINX | API gateway features: plugins, auth, rate limiting |

Run the controller as an autoscaled Deployment, or a DaemonSet with `hostNetwork` or a NodePort behind an external LB (suits dedicated edge nodes). Set resource requests, a PDB, anti-affinity, `terminationGracePeriodSeconds` and a lifecycle hook for graceful drain; expose Prometheus metrics and structured JSON access logs.

### 3. Gateway API

![Gateway API versus Ingress](/img/linux-prelims/75b-k8s-gateway-api.jpg)

*Figure: GatewayClass, Gateway and HTTPRoute with role separation.*

The Gateway API is Ingress's successor: role-oriented, expressive, portable and extensible, covering L4 and L7 and service-mesh gateways (GAMMA). Its HTTP features are GA in v1.

| Resource | Owner persona | Purpose |
|---|---|---|
| **GatewayClass** | Infrastructure provider | Names a controller implementation (like StorageClass/IngressClass) |
| **Gateway** | Cluster operator | A deployed listener set: addresses, ports, protocols, TLS, allowed routes |
| **HTTPRoute / GRPCRoute** | App developer | Hostnames, matches (path, headers, query, method), filters (redirect, rewrite, header modification, mirror), backendRefs with weights |
| **TLSRoute / TCPRoute / UDPRoute** | App developer | L4 routing |
| **ReferenceGrant** | Namespace owner | Permit cross-namespace references (route → Service, Gateway → Secret) |
| **BackendTLSPolicy, BackendLBPolicy** | Operator/developer | Backend TLS, load balancing policy, timeouts (policy attachment; evolving) |

```yaml
apiVersion: gateway.networking.k8s.io/v1
kind: GatewayClass
metadata: { name: envoy }
spec: { controllerName: gateway.envoyproxy.io/gatewayclass-controller }
---
apiVersion: gateway.networking.k8s.io/v1
kind: Gateway
metadata: { name: public, namespace: edge }
spec:
  gatewayClassName: envoy
  listeners:
    - name: https
      protocol: HTTPS
      port: 443
      hostname: "*.ai.example.com"
      tls:
        mode: Terminate
        certificateRefs: [ { name: wildcard-ai-example-com } ]
      allowedRoutes:
        namespaces: { from: Selector, selector: { matchLabels: { gateway-access: public } } }
---
apiVersion: gateway.networking.k8s.io/v1
kind: HTTPRoute
metadata: { name: chat, namespace: serving }
spec:
  parentRefs: [ { name: public, namespace: edge, sectionName: https } ]
  hostnames: ["chat.ai.example.com"]
  rules:
    - matches:
        - path: { type: PathPrefix, value: /v1 }
          headers: [ { name: x-model, value: llama-70b } ]
      backendRefs:
        - { name: vllm-llama70b-v1, port: 80, weight: 95 }       # canary: 95/5 split
        - { name: vllm-llama70b-v2, port: 80, weight: 5 }
      timeouts: { request: 600s, backendRequest: 600s }
      filters:
        - type: RequestHeaderModifier
          requestHeaderModifier: { add: [ { name: x-served-by, value: gateway } ] }
    - matches: [ { path: { type: PathPrefix, value: /healthz } } ]
      filters:
        - type: RequestRedirect
          requestRedirect: { scheme: https, statusCode: 301 }
```

Read the HTTPRoute from the top: `parentRefs` attaches it to the Gateway, `hostnames` limits the name, `matches` picks path and header, `backendRefs` splits traffic 95/5 between two model versions, and `timeouts` and `filters` apply to matched requests. The second rule redirects `/healthz` to HTTPS with 301. The Gateway lives in `edge` and accepts HTTPS for `*.ai.example.com`; the route in `serving` attaches to it.

Compared with Ingress: typed fields replace annotations (header matches, weights, redirects, mirroring, timeouts); roles are separated (operators own Gateways, teams own Routes under RBAC); cross-namespace references need a `ReferenceGrant`; and Gateways and Routes report status conditions (`Accepted`, `ResolvedRefs`, `Programmed`) that tell you why a route is not working. It runs on many implementations: Envoy Gateway, Istio, Cilium, Contour, NGINX Gateway Fabric, Traefik, Kong, and GKE, AWS and Azure offerings.

Migrate with `ingress2gateway`: run both in parallel on different IPs or hostnames, map annotations to filters and policies, and note which features stay implementation-specific.

The **Gateway API Inference Extension** adds LLM-serving concepts: an `InferencePool` groups model-server pods, `InferenceModel`/`Objective` describe models, and an endpoint picker routes by model-server metrics (queue depth, KV-cache utilisation, active LoRA adapters, prefix cache) instead of round-robin. It is still evolving; verify maturity before relying on it.

### 4. TLS and cert-manager

cert-manager automates certificate issuance and renewal through custom resources. An `Issuer` or `ClusterIssuer` says where certificates come from (ACME/Let's Encrypt, Vault PKI, internal CA, Venafi, self-signed); a `Certificate` describes what you want and cert-manager stores the result in a Secret. An annotation on an Ingress or Gateway such as `cert-manager.io/cluster-issuer` creates the Certificate for you.

ACME domain proof: **HTTP-01** needs public reachability on port 80, works per host, and cannot issue wildcards. **DNS-01** needs DNS-provider API credentials, supports wildcards and private clusters. Renewal starts at about 2/3 of lifetime (30 days before expiry for 90-day certificates).

```yaml
apiVersion: cert-manager.io/v1
kind: ClusterIssuer
metadata: { name: letsencrypt-prod }
spec:
  acme:
    server: https://acme-v02.api.letsencrypt.org/directory
    email: platform@example.com
    privateKeySecretRef: { name: letsencrypt-prod-account }
    solvers:
      - dns01:
          cloudDNS: { project: my-dns-project, serviceAccountSecretRef: { name: clouddns-sa, key: key.json } }   # prefer workload identity
```

A key file in a Secret must be rotated and guarded; workload identity avoids it.

Operate it by monitoring `certmanager_certificate_expiration_timestamp_seconds` and alerting on issuance failures; debug with `kubectl describe certificate/order/challenge`. Watch public CA rate limits and protect issuer credentials. For internal domains and mTLS between services use an internal CA (Vault, step-ca, cert-manager CA issuer).

At the edge: TLS 1.2 or newer (prefer 1.3), modern ciphers, HSTS, OCSP stapling, HTTP-to-HTTPS redirect, separate certificates per environment, scheduled rotation, and RBAC limiting who can read TLS Secrets. **Termination** at the gateway lets the proxy read the request; **passthrough** at L4 forwards encrypted bytes (SNI routing) so backends keep their own certificates. End-to-end mTLS in a mesh is covered in 5.28.

### 7. Operating and debugging

Start with the status code; each points at a layer of the path (DNS, LB IP, node or LB, gateway pod, Service and endpoints, app pod). A 502 says the backend answered badly, not why.

| Status | Meaning | Check |
|---|---|---|
| **404 from the gateway** | No matching host/path/route; default backend | Ingress/HTTPRoute `Accepted`/`ResolvedRefs`, Host header, path type, IngressClass, namespace allowed by Gateway |
| **502 Bad Gateway** | Backend reset connection / protocol mismatch / bad upstream TLS | Backend pod logs, `backend-protocol`, port, HTTP/1.1 vs HTTP/2, upstream TLS, pod crash during rollout |
| **503 Service Unavailable** | No healthy endpoints / overloaded / circuit breaker | EndpointSlices, readiness, outlier detection, `maxPendingRequests` |
| **504 Gateway Timeout** | Upstream took longer than timeout | Raise timeouts, check model latency/queue, LB idle timeouts, retries |
| **413 Request Entity Too Large** | Body limit | Raise size, use presigned uploads |
| **TLS handshake errors** | SNI mismatch, expired/missing cert, wrong secret namespace | `openssl s_client -connect ip:443 -servername host`, cert-manager status, Secret in right namespace / ReferenceGrant |
| **429** | Rate limit | Policy, client behaviour, `Retry-After` |
| **Connection resets mid-stream** | Idle/max duration timeouts, buffer limits, pod termination | LB idle timeout, `proxy_read_timeout`, SSE heartbeats, rolling update drain |
| **Wrong client IP** | SNAT / `externalTrafficPolicy: Cluster` / missing proxy protocol | `Local` policy, PROXY protocol, `X-Forwarded-For` and trusted proxies |
| **Uneven load** | HTTP/2 connection pinning, L4 balancing, sticky hash | Per-request L7 balancing, max connection age |

```bash
kubectl get ingressclass,ingress -A
kubectl describe ingress llm-api -n serving                     # events, backends, TLS
kubectl get gatewayclass,gateway,httproute -A
kubectl describe gateway public -n edge | sed -n '/Conditions/,$p'
kubectl describe httproute chat -n serving | sed -n '/Status/,$p'
kubectl -n ingress-nginx logs deploy/ingress-nginx-controller --tail=100
kubectl -n ingress-nginx exec deploy/ingress-nginx-controller -- cat /etc/nginx/nginx.conf | grep -A5 "server_name llm.example.com"
curl -vk --resolve llm.example.com:443:<LB-IP> https://llm.example.com/v1/models
curl -N -H 'Accept: text/event-stream' https://llm.example.com/v1/chat   # check streaming with -N (no buffering)
openssl s_client -connect <LB-IP>:443 -servername llm.example.com </dev/null | openssl x509 -noout -dates -subject -issuer
kubectl get certificate,certificaterequest,order,challenge -A
```

For a 504, check timeouts and model latency first: the gateway waited and gave up.

### 9. Common mistakes

- Default proxy timeouts (60 s) and buffering kill long generations and token streams.
- Relying on controller-specific annotations that silently do nothing under another controller or version; enabling snippet annotations for untrusted tenants.
- Exposing model server ports via NodePort or LB without auth and rate limiting; the gateway should be the only way in.
- `externalTrafficPolicy: Cluster` hiding client IPs; `Local` with too few pods creating gaps.
- One gateway replica or no PDB (no graceful drain); DNS TTLs too long for failover.
- Not allowing the gateway namespace in NetworkPolicies or restricting backends to gateway-only ingress.
- No certificate expiry monitoring; ignoring ACME rate limits; HTTP-01 behind a firewall.
- Assuming L7 gateways balance HTTP/2 evenly with no config; using round-robin for LLM traffic when load- and cache-aware routing matters.
- Retrying non-idempotent generation requests; running Ingress and Gateway controllers that claim the same class or hosts.

### 10. Interview angles

- Explain the difference between a Service of type LoadBalancer, an Ingress and the Gateway API.
- Why was the Gateway API created, and what do GatewayClass, Gateway, HTTPRoute and ReferenceGrant each do?
- How would you expose an LLM inference endpoint securely and reliably? Which timeouts and buffering settings matter most?
- How do you run canary releases for a model version at the gateway?
- How does cert-manager work, and when do you pick HTTP-01 over DNS-01?
- How do you provide LoadBalancer Services on bare metal? Mention MetalLB's L2 and BGP modes.
- A client gets a 504 after 60 seconds on a long generation. Where do you look?
- Why might round-robin load balancing be a poor choice for LLM serving?

### Checkpoint questions (20)

<details>
<summary>1. Compare `Service type: LoadBalancer`, `Ingress`, and the `Gateway API`: what layer does each operate at, and how many external IPs do 20 HTTP microservices need under each?</summary>

- **`type: LoadBalancer`**: Layer 4 (TCP/UDP), one dedicated cloud LB per Service. 20 microservices means 20 load balancers and 20 billable public IPs, with no path or header routing.
- **`Ingress`**: Layer 7 (HTTP/HTTPS). One shared reverse proxy (`ingress-nginx`, Envoy, ALB) behind a single external IP routes to all 20 internal `ClusterIP` Services by `Host` and path. Advanced features rely on non-portable annotations.
- **Gateway API**: Layer 4 and 7 (HTTP, gRPC, TLS, TCP, UDP). A role-oriented, typed successor built from `GatewayClass`, `Gateway`, `HTTPRoute`, `GRPCRoute` and `ReferenceGrant`; shared Gateway listeners serve many teams without untyped annotations.
</details>

<details>
<summary>2. What happens if you create an `Ingress` object in a cluster that has no Ingress controller installed?</summary>

Nothing. Kubernetes has no built-in Ingress controller. The API server stores the object, `kubectl get ingress` shows an empty `ADDRESS` forever, and no traffic is routed until you install a controller matching `spec.ingressClassName` (`ingress-nginx`, Contour, Cilium, Traefik, a cloud controller).
</details>

<details>
<summary>3. If an Ingress rule matches `host: bandicoot.example.com` and `path: /a` (`Prefix`) and forwards to Service `bandicoot:8080`, what path does the container receive?</summary>

Ingress does not strip the matched prefix. `http://bandicoot.example.com/a/status` arrives as `GET /a/status`. If the app serves `/status`, it returns `404`. Fix with a rewrite: `nginx.ingress.kubernetes.io/rewrite-target` or a Gateway API `URLRewrite` `ReplacePrefixMatch` filter.
</details>

<details>
<summary>4. If an `Ingress` or `HTTPRoute` has both a `Prefix` rule for `/v1` and an `Exact` rule for `/v1/models`, which wins for `/v1/models`?</summary>

The `Exact` rule, regardless of YAML order. Among multiple matching `Prefix` rules (`/v1` and `/v1/chat`), the longest prefix wins.
</details>

<details>
<summary>5. What is the "Multi-Team Hostname Collision" problem with standard `Ingress`, and how do Contour's `HTTPProxy` and the Gateway API solve it?</summary>

With plain `Ingress`, anyone who can create an Ingress in their namespace (`team-b`) can declare `host: chat.ai.example.com`, accidentally or maliciously hijacking `team-a`'s production routes.
- **Contour `HTTPProxy`:** root `HTTPProxy` inclusion (`includes`). Only a locked-down admin namespace defines top-level virtual hosts (`fqdn: chat.ai.example.com`) and delegates path prefixes (`/v1/embeddings`) to child `HTTPProxy` objects in team namespaces.
- **Gateway API:** the `Gateway` (operators, `edge` namespace) defines allowed `hostname: "*.ai.example.com"` and the `allowedRoutes` namespace selector; teams own only their `HTTPRoute`s.
</details>

<details>
<summary>6. Why recommend high-throughput Ingress/Gateway proxies on dedicated edge nodes with `hostNetwork: true` and `dnsPolicy: ClusterFirstWithHostNet`?</summary>

1. **Dedicated edge nodes** (labelled, tainted, proxy as `DaemonSet`) isolate proxy CPU, NIC bandwidth, file descriptors and conntrack from noisy app and training pods, and give external LBs or BGP routers a small fixed set of IPs.
2. **`hostNetwork: true`** binds ports 80/443 in the root namespace, bypassing `NodePort` DNAT overhead and preserving client source IPs.
3. **`ClusterFirstWithHostNet`** is needed because `hostNetwork: true` otherwise uses the host's `resolv.conf`, breaking resolution of `*.svc.cluster.local` backends.
</details>

<details>
<summary>7. What are the four core resource kinds in the Gateway API and which persona manages each?</summary>

1. **`GatewayClass`** (infrastructure provider): the controller implementation, e.g. `gateway.envoyproxy.io/gatewayclass-controller`, `io.cilium/gateway-controller`.
2. **`Gateway`** (cluster/platform operator): the entry point with listeners, ports, protocols, TLS certificates and `allowedRoutes`.
3. **`HTTPRoute`/`GRPCRoute`/`TLSRoute`** (app developers): attach via `parentRefs`; define hostnames, matches, filters, timeouts, weighted `backendRefs`.
4. **`ReferenceGrant`** (target namespace owner): authorizes cross-namespace references, e.g. a route in `edge` to a Service in `serving`, or a Gateway reading a TLS Secret in `security`.
</details>

<details>
<summary>8. If an `HTTPRoute` in `serving` cannot attach to a `Gateway` in `edge` (or reference a Service in `ops`), which `status` conditions tell you why?</summary>

`kubectl describe httproute <name> -n serving` and inspect `status.parents[].conditions`:
- **`Accepted: False`** (`NotAllowedByListeners`, `NoMatchingListenerHostname`): the Gateway's `allowedRoutes.namespaces` does not allow `serving`, or the route's `hostnames` don't match the listener hostname.
- **`ResolvedRefs: False`** (`RefNotPermitted`, `BackendNotFound`): the route references a Service in `ops` and no `ReferenceGrant` in `ops` permits it.
</details>

<details>
<summary>9. Why should `allow-snippet-annotations` be disabled on `ingress-nginx` in multi-tenant clusters?</summary>

`configuration-snippet` and `server-snippet` let anyone who can create an Ingress inject raw `nginx.conf` directives (including Lua or file reads) into the shared controller pod, which can read every TLS Secret and ServiceAccount token cluster-wide. Snippet injection caused critical CVEs (`CVE-2021-25742`, `CVE-2023-5044`). Set `allow-snippet-annotations: "false"` or move to the typed Gateway API.
</details>

<details>
<summary>10. Compare `cert-manager` ACME `HTTP-01` vs `DNS-01`: when must you use `DNS-01`?</summary>

- **HTTP-01:** Let's Encrypt requests `http://<domain>/.well-known/acme-challenge/<token>` on port 80; cert-manager spawns a temporary solver pod and Ingress rule. Simple, no DNS credentials, but fails if port 80 is not publicly reachable (private endpoints) and cannot issue wildcards.
- **DNS-01:** cert-manager uses a DNS API (Cloud DNS, Route53, Cloudflare) to create a temporary `_acme-challenge.<domain>` TXT record. Works for private clusters and supports wildcards (`*.ai.example.com`). **Use DNS-01 for wildcards and private clusters.**
</details>

<details>
<summary>11. What four gateway settings break `SSE` token streaming on LLM endpoints if left at defaults?</summary>

1. **Response buffering** (`proxy-buffering: "on"`): tokens are held until the buffer fills or generation ends, so the user sees one burst after e.g. 40 s. Set `proxy-buffering: "off"` and disable gzip on `text/event-stream`.
2. **Short proxy read/send timeouts** (60 s default): reasoning models or 8,192-token generations take 2–10 minutes, giving `504` or premature EOF. Raise to 600–900 s.
3. **Cloud LB idle timeouts** (60 s ALB, 30 s GCP backend service) drop the connection even if the Ingress timeout is 900 s, e.g. a model thinking 65 s before the first token. Raise them and send SSE heartbeat comments (`: ping\n\n`) every ~15 s.
4. **Small body limits** (`1m` in NGINX): multimodal prompts with base64 images or 128k contexts exceed 1 MB and get `413`. Raise `proxy-body-size` to 64–100 MB.
</details>

<details>
<summary>12. Why must automatic HTTP retries on `POST /v1/chat/completions` be disabled (`numRetries: 0`) at the L7 gateway?</summary>

One 4,000-token generation costs tens of seconds of GPU compute across several H100s. A gateway with `retries: 3` retrying on timeout or reset turns one slow prompt into 4 concurrent generations, quadrupling queue depth and risking a retry storm and latency collapse. Retry only fast connect failures before any bytes are sent (`retryOn: connect-failure`), never full POST generation timeouts.
</details>

<details>
<summary>13. Why is round-robin suboptimal for LLM inference servers, and what does the Gateway API Inference Extension (`InferencePool`) do instead?</summary>

Request costs vary by up to 1,000x (10-token vs 64,000-token prompts), and pods hold stateful GPU KV-caches (prefix caches of shared system prompts or RAG docs) and loaded LoRA adapters. Round-robin can send a 64k prompt to a pod with a 95% full KV-cache (preemption and recompute), or a multi-turn chat to a pod lacking its prefix.

The Inference Extension (`InferencePool` + Endpoint Picker, `EPP`) scrapes KV-cache utilization, queue depth, active LoRA adapters and prefix-cache hashes from the vLLM pods and routes each request to the replica with the best prefix-cache hit and lowest queue and KV pressure.
</details>

<details>
<summary>14. Why does rate limiting for LLM APIs need both `RPM` and `TPM` controls?</summary>

A conventional gateway (`limit-rps: 20`) counts every request as cost 1. A tenant sending 10 requests per second with 100,000 input tokens each consumes 1,000,000 prefill tokens per second, saturating a GPU cluster while staying under the request limit. An AI-aware layer (Envoy `ext_proc`, LiteLLM, Kong AI Gateway, APISIX) counts prompt tokens before forwarding and completion tokens from the response stream, enforcing per-tenant Tokens Per Minute and concurrency budgets.
</details>

<details>
<summary>15. What is GKE "Container-Native Load Balancing" (`NEG`s) / AWS ALB `target-type: ip`, and why is it faster than `NodePort`-based load balancing?</summary>

With `target-type: instance`, the cloud LB sends traffic to a node's `NodePort` (30000–32767), then `kube-proxy` DNATs it over a second hop to the node running the pod.

With NEGs (`cloud.google.com/neg: '{"ingress": true}'`) or the AWS Load Balancer Controller with `target-type: ip`, the controller programs the cloud L7 LB with actual Pod IPs from `EndpointSlice`s. Traffic goes straight to the pod in one hop, preserving client IPs and removing the `NodePort` SNAT and `kube-proxy` hops.
</details>

<details>
<summary>16. Distinguish HTTP `502`, `503` and `504` from an Ingress or Gateway proxy.</summary>

- **502 Bad Gateway:** the gateway connected to a backend pod but got an invalid response or TCP `RST`: backend crashed mid-request, speaks plain HTTP where HTTPS/HTTP2 is expected, or closed a keep-alive socket just as a request was sent.
- **503 Service Unavailable:** no healthy endpoints in the `EndpointSlice` (all pods failing readiness, or selector mismatch), or the circuit breaker / pending-request limit (`maxPendingRequests`) tripped.
- **504 Gateway Timeout:** the request reached the pod but no response arrived within `proxy-read-timeout` or `requestTimeout`.
</details>

<details>
<summary>17. How do you perform a zero-downtime canary rollout (95% to 5%) of a new model version using the Gateway API?</summary>

Deploy `vllm-llama70b-v1` and `-v2` as separate Deployments and Services and list both in the `HTTPRoute` with weights:

```yaml
backendRefs:
  - { name: vllm-llama70b-v1, port: 80, weight: 95 }
  - { name: vllm-llama70b-v2, port: 80, weight: 5 }
```

Argo Rollouts or Flagger (Chapter 4.26) can step the weights (5, 25, 50, 100) automatically while checking Prometheus TTFT, ITL and 5xx rates.
</details>

<details>
<summary>18. Why can rolling updates of the Ingress/Gateway controller pods drop active streaming connections, and how do you prevent it?</summary>

External LBs need 5–15 s to notice a failed health check, while token streams through the pod can last 2–5 minutes. Prevent drops with:
1. A `lifecycle.preStop` hook (`sleep 15` or `/wait-shutdown`) so the pod fails its LB health check and stops getting new connections before NGINX/Envoy starts draining.
2. `terminationGracePeriodSeconds: 600`, matching your longest streaming timeout, so existing streams drain cleanly.
</details>

<details>
<summary>19. How do you test an Ingress or Gateway route for `https://llm.example.com/v1/models` before updating public DNS?</summary>

Use `curl --resolve <host>:<port>:<LB-IP>`; it overrides DNS inside curl so the TCP connection, TLS SNI and `Host` header all use the real hostname:

```bash
curl -vk --resolve llm.example.com:443:203.0.113.50 https://llm.example.com/v1/models
```

`curl -k -H "Host: llm.example.com" https://203.0.113.50/...` sets only the `Host` header; the TLS `ClientHello` lacks `servername=llm.example.com`, so SNI routing fails.
</details>

<details>
<summary>20. How do you debug a `Certificate` stuck in `Ready: False` in `cert-manager`?</summary>

Follow the chain `Certificate`, `CertificateRequest`, `Order` (ACME), `Challenge`: `kubectl get certificate,certificaterequest,order,challenge -A`, then `kubectl describe challenge <name>` for the exact ACME failure, such as a firewall blocking the HTTP-01 probe on port 80, an Ingress class mismatch on the solver pod, or missing Cloud DNS IAM permissions for the DNS-01 TXT record.
</details>

## 5.13 Pod networking under the hood: veth, bridges, routes and CNI plugins

### 1. The Kubernetes network model

![The Kubernetes network model](/img/linux-prelims/76a-k8s-network-model.jpg)

*Figure: Pod IPs, flat pod network, node-to-pod and CNI responsibilities.*

The "IP-per-pod" model has four requirements:

1. Every pod gets a unique IP in a cluster-wide address space; containers in a pod share it.
2. Pods can reach all other pods on any node **without NAT**; the destination sees the sender's pod IP as the source.
3. Agents on a node (kubelet, system daemons) can reach all pods on that node; host-network pods can talk to all pods without NAT.
4. Services are virtual IPs layered on top (kube-proxy or CNI datapath, 5.10). NetworkPolicy is optional and implemented by the CNI (5.15).

If pod `10.244.1.12` on Node A calls `10.244.2.7` on Node B, B's logs show the real caller and replies go straight back; a NAT step would hide the caller behind the node IP.

Kubernetes implements none of this itself. When the kubelet starts a pod, it asks the **container runtime** to create the pod sandbox (the shared network namespace), and the runtime invokes a **CNI plugin** (5.8) that builds connectivity. Something must also route pod CIDRs between nodes: the CNI, the cloud or your network fabric. Settle early which one, or pods on different nodes cannot reach each other.

### 2. Building pod networking by hand

A pod's network namespace is a separate copy of the network stack (interfaces, routes, iptables, sockets). The CNI connects it to the node with a **veth pair**, a virtual Ethernet cable: one end inside the namespace as `eth0`, the other on the host. This script simulates two pods on one node joined by a bridge, with NAT for egress:

```bash
# Simulate two "pods" on one node, connected by a bridge, with NAT for egress
sudo ip netns add pod1; sudo ip netns add pod2
sudo ip link add cni0 type bridge && sudo ip addr add 10.244.1.1/24 dev cni0 && sudo ip link set cni0 up

for n in 1 2; do
  sudo ip link add veth-pod$n type veth peer name eth0 netns pod$n              # veth pair: one end in the namespace
  sudo ip link set veth-pod$n master cni0 && sudo ip link set veth-pod$n up     # host end plugged into the bridge
  sudo ip -n pod$n addr add 10.244.1.1$n/24 dev eth0
  sudo ip -n pod$n link set eth0 up && sudo ip -n pod$n link set lo up
  sudo ip -n pod$n route add default via 10.244.1.1                              # gateway = bridge IP
done
sudo ip netns exec pod1 ping -c2 10.244.1.12                                     # pod to pod: L2 via bridge
sudo sysctl -w net.ipv4.ip_forward=1
sudo iptables -t nat -A POSTROUTING -s 10.244.1.0/24 ! -o cni0 -j MASQUERADE     # egress SNAT to the node IP
sudo ip netns exec pod1 ping -c2 8.8.8.8
```

When `pod1` (`10.244.1.11`) pings `10.244.1.12`, the destination is in the same /24, so it ARPs for the MAC and the bridge passes the frame out the other veth: no routing or NAT. Pinging `8.8.8.8` goes to the gateway `cni0`, and `MASQUERADE` rewrites the source to the node address; conntrack sends replies back to `pod1`. This is what the simple `bridge` CNI plugin does on one node.

| Primitive | Role in pod networking |
|---|---|
| **Network namespace** | Pod's isolated stack, created by the runtime, shared by all containers (the pause container holds it) |
| **veth pair** | Point-to-point link between pod namespace and host (or bridge/OVS port) |
| **Bridge (L2 switch)** | Connects local pods' host-side veths; learns MACs (`bridge fdb`); proxy ARP/hairpin options |
| **Routing** | Per-pod /32 routes on the host to the veth (routed designs), or a node route for the pod CIDR |
| **Overlay device** (vxlan0, geneve, tunl0) | Encapsulates pod traffic between nodes over the underlay |
| **iptables/nftables/eBPF** | NAT (masquerade), policy, kube-proxy Service rules |
| **IPAM** | Allocates pod IPs (host-local per node, cluster-pool, cloud ENI IPs) |

#### Multi-node: how pods on different nodes talk

Each node owns a slice of the pod CIDR (`node.spec.podCIDR`), e.g. node A `10.244.1.0/24`, node B `10.244.2.0/24`. Three ways to cross nodes:

1. **Overlay** (Flannel VXLAN, Calico VXLAN/IPIP, Cilium VXLAN/Geneve, Weave): works on any L3 network, but encapsulation costs MTU (VXLAN adds 50 bytes) and CPU (NIC offload helps), and makes traffic harder to see. The pod packet is wrapped in an outer packet between node IPs.
2. **Routed (L3, no encapsulation):** nodes learn pod CIDR routes via BGP (Calico, Cilium BGP, kube-router), static routes or cloud route tables. Flannel `host-gw` works only when nodes share L2. Best performance and traceability, but needs control of the underlay or BGP peering with ToR switches (leaf-spine, 2.15 and 2.16).
3. **VPC-native / underlay IPs:** pods get routable IPs from the fabric (AWS VPC CNI ENI secondary IPs, GKE alias IPs, Azure CNI, SR-IOV or macvlan). No overlay, no NAT; limited by NIC and IP quotas and IPAM scale.

Each family moves complexity to a different place: the tunnel, the routing protocol, or the cloud's IP plan. Chapter 5.14 covers them in detail.

Sizing rules (*Networking and Kubernetes* ch. 6; *Production Kubernetes* ch. 5):

- **Subnet sizing:** reserve 4 addresses per subnet, so the maximum nodes for IPv4 prefix length S is `N = 2^(32 - S) - 4`, i.e. `S = 32 - ceil(log2(N + 4))`. For 250 nodes, `S = 32 - ceil(log2(254)) = 24`, a `/24` with 252 usable IPs. In VPC-native mode pods also draw IPs or `/24` alias blocks from the VPC, so size the secondary pod CIDR (e.g. `10.244.0.0/14` or `/16`) for peak `nodes * maxPods`.
- **Routability and encryption:** making Pod IPs routable on the corporate WAN exhausts RFC 1918 space and exposes ephemeral IPs; keep pod CIDRs internal and expose services via LoadBalancers or Gateways (5.12). Before enabling CNI-level WireGuard or IPsec for all pod traffic, check whether the underlay or mesh already encrypts, and account for the 50–60 byte MTU cut and CPU cost on high-bandwidth GPU flows.

Choose the family before sizing pod CIDRs: an overlay can hide a large pod range inside a small underlay, a routed design makes every pod block a route the fabric must learn, and VPC-native makes subnet size the pod limit.

### 3. The CNI specification

A node stuck `NotReady` with "CNI plugin not initialized" lacks the piece that wires pods into the network. CNI (Container Network Interface, a CNCF project) is a minimal contract between a container runtime and a plugin executable: the runtime hands over a network config and environment variables, the plugin does the wiring and reports back what it built.

The runtime reads config from `/etc/cni/net.d/*.conflist` (first file in lexicographic order wins for the primary network). This example chains calico, portmap and bandwidth:

```json
{
  "cniVersion": "1.0.0",
  "name": "k8s-pod-network",
  "plugins": [
    { "type": "calico",
      "ipam": { "type": "calico-ipam" },
      "policy": { "type": "k8s" },
      "kubernetes": { "kubeconfig": "/etc/cni/net.d/calico-kubeconfig" },
      "mtu": 1450 },
    { "type": "portmap", "capabilities": { "portMappings": true }, "snat": true },
    { "type": "bandwidth", "capabilities": { "bandwidth": true } }
  ]
}
```

It is a pipeline: `calico` creates the interface and asks `calico-ipam` for an address (`mtu: 1450` = 1500 underlay minus 50 VXLAN overhead, section 5); `portmap` and `bandwidth` then run and read its result, so order matters.

Plugin executables live in `/opt/cni/bin`: bridge, host-local, loopback, portmap, bandwidth, tuning, macvlan, ipvlan, vlan, ptp, sbr, vrf, static, dhcp, firewall, plus vendor binaries (calico, cilium-cni, flannel, aws-cni, multus, sriov, rdma). The runtime runs the plugin with environment variables and the config on stdin:

| Env var | Meaning |
|---|---|
| `CNI_COMMAND` | `ADD`, `DEL`, `CHECK`, `VERSION` (and `GC`/`STATUS` in newer specs) |
| `CNI_CONTAINERID` | Sandbox ID |
| `CNI_NETNS` | Path to the network namespace (`/var/run/netns/cni-...`) |
| `CNI_IFNAME` | Interface name to create (`eth0`) |
| `CNI_ARGS` | Extra args: `K8S_POD_NAMESPACE=...;K8S_POD_NAME=...;K8S_POD_INFRA_CONTAINER_ID=...` |
| `CNI_PATH` | Where to find other plugins (IPAM delegation and chaining) |

`ADD` returns JSON with `interfaces`, `ips`, `routes` and `dns`. Plugins must be idempotent, handle partial failure, and not fail on a `DEL` for state that does not exist. Chained plugins receive the previous result as `prevResult`: the main plugin sets connectivity, then `portmap` adds hostPort DNAT, `bandwidth` applies tc shaping, `tuning` sets sysctls, `firewall` adds rules.

IPAM plugins allocate addresses, called via `ipam.type`: `host-local` (per-node ranges in `/var/lib/cni/networks/<net>/`), `dhcp`, `static`, Calico block IPAM, Whereabouts (cluster-wide ranges for secondary networks), Cilium CRD-based IPAM.

```bash
ls /etc/cni/net.d /opt/cni/bin
sudo CNI_COMMAND=ADD CNI_CONTAINERID=test CNI_NETNS=/var/run/netns/pod1 CNI_IFNAME=eth0 CNI_PATH=/opt/cni/bin \
  /opt/cni/bin/bridge < /tmp/bridge.conf
cat /var/lib/cni/networks/*/*          # host-local allocated IPs (file per IP containing container ID)
journalctl -u containerd -u kubelet | grep -i cni
```

Recurring failures: missing or invalid config ("cni plugin not initialized", node NotReady); stale IPAM allocations after crashes causing IP exhaustion (a leftover file in `/var/lib/cni` keeps an address "taken", so a node with few pods runs out; clean `/var/lib/cni/networks`); non-executable or wrong-spec-version binaries; plugin timeouts under load; two `*.conflist` files (first in sort order wins); leftover interfaces and netns after a runtime crash. When a pod fails to start, check the config files and IPAM state first.

### 4. Implementation families (overview)

![CNI implementation families](/img/linux-prelims/76b-k8s-cni-families.jpg)

*Figure: Overlay, routed, eBPF and cloud-native CNIs, and how to choose.*

| CNI | Data plane | Cross-node | Policy | Notes |
|---|---|---|---|---|
| **Flannel** | Linux bridge/veth; VXLAN (default) / host-gw | Overlay or L2 routes | None | Simple, minimal; pair with Calico policy ("canal") if policy needed |
| **Calico** | veth + routed /32 on host; iptables or eBPF dataplane | BGP routes (no overlay), or IPIP/VXLAN/WireGuard | Rich NetworkPolicy + GlobalNetworkPolicy | Common on bare metal; BGP peers with ToRs |
| **Cilium** | eBPF (replaces kube-proxy/iptables), veth with tc/XDP programs | Native routing, VXLAN/Geneve, BGP control plane | NetworkPolicy + L7 policy, Hubble, ClusterMesh | Needs modern kernel; powerful, complex |
| **Weave** | Overlay (sleeve/fastdp) | VXLAN-like | NetworkPolicy | Largely unmaintained |
| **AWS VPC CNI** | ENI secondary IPs, veth, host routes | VPC native | Via Calico/Cilium or SG for pods | IP-per-pod limits by instance type |
| **GKE/Azure CNI** | Native VPC alias IPs / vnet IPs | Native | Provider policy | |
| **Multus** | Meta-plugin: attaches extra interfaces from NetworkAttachmentDefinition CRDs | n/a | n/a | Basis for secondary networks (RDMA, SR-IOV) |
| **kube-router, OVN-Kubernetes, Antrea, Kube-OVN** | BGP+IPVS / OVS-based | Geneve/BGP | Policy | Alternatives for specific needs (OVN-K is OpenShift default) |

Chapter 5.14 goes deeper on overlay, routed and eBPF; 5.15 covers policy.

### 5. MTU, performance and offloads

Pods can ping and short API calls work, but a large image pull or `git clone` hangs halfway: almost always MTU.

The inner pod MTU equals the underlay MTU minus encapsulation overhead: VXLAN 50 bytes, Geneve about 50+, IPIP 20, WireGuard 60, IPsec ESP about 50–70. A 1500-byte underlay with VXLAN gives pods 1450; a 9000-byte jumbo underlay gives 8950. Subtract, never add: a pod set to 1500 on VXLAN produces 1550-byte outer packets the underlay will not carry.

A mismatch blackholes large packets via PMTUD failure. PMTUD (Path MTU Discovery) relies on routers sending ICMP "fragmentation needed"; when a firewall blocks it, the sender keeps sending packets that are silently dropped while small requests work. Symptoms: TLS handshakes hang, large HTTP responses stall, `ping -s` shows a size threshold. Set the MTU consistently in the CNI config or Helm values and verify end-to-end with `ping -M do -s <size>` across nodes (2.7). GPU nodes with 9000-byte frames on the data network need secondary-interface MTUs set separately.

Overhead: each veth traversal costs CPU per packet (two extra softirq contexts); a bridge with iptables conntrack adds latency. eBPF host routing (`bpf.hostRouting`, "netkit" devices) skips iptables and the upper stack. Offloads: GRO/GSO/TSO on veth and NICs, UDP segmentation offload for VXLAN (`tx-udp_tnl-segmentation`), checksum offload; for multi-queue scale tune RPS/RFS/XPS and IRQ affinity.

Throughput: pod-to-pod over VXLAN on 25–100 Gb/s NICs often reaches a fraction of line rate untuned; routed or eBPF native routing approaches line rate for large flows. None match RDMA, which is why GPU collectives use secondary RDMA networks: normal TCP passes every packet through the kernel stack on both ends, while RDMA lets the NIC move data directly with the CPU mostly out of the loop. The CNI path (veth, bridge, encapsulation) keeps the kernel in the middle of every packet, fine for web traffic but too slow for training-step bursts.

Keep storage and collective traffic off the CNI where possible, separate control-plane from bulk traffic, and set MTU consistently before tuning anything else.

### 7. Inspecting pod networking on a node

Work outward from the pod: find its network namespace, check interfaces, routes and rules on each side of the veth pair, then trace packets leaving the node.

```bash
# Which netns/pod?
crictl pods --name my-pod -q; crictl inspectp <id> | jq -r '.info.runtimeSpec.linux.namespaces[]|select(.type=="network").path'
sudo lsns -t net; ip netns list                      # CNI netns are named cni-<uuid> (may need `ln -s /var/run/netns`)
# Inside the pod's namespace
sudo nsenter --net=/var/run/netns/cni-xxxx ip -br addr; sudo nsenter --net=... ip route; sudo nsenter --net=... ss -ltnp
sudo nsenter --net=... ethtool -S eth0 | head       # veth peer_ifindex statistic
# Find the host side veth
ip -br link | grep -E '^veth|^cali|^lxc|^cni'
ip -d link show cali1234abcd                         # shows link-netnsid and peer
cat /sys/class/net/cali1234abcd/ifindex; sudo nsenter --net=... cat /sys/class/net/eth0/iflink   # match to find the pair
# Host routes / bridge / overlay
ip route | grep -E '10.244|blackhole|tunl0|vxlan'
ip neigh; bridge fdb show | head; bridge link
ip -d link show vxlan.calico | head; ip -s link show flannel.1
# Policy / NAT / conntrack
iptables-save | grep -E 'cali|KUBE' | head -30
nft list ruleset | head -60
conntrack -L | head
# Trace and capture
sudo tcpdump -ni cali1234abcd -w /tmp/pod.pcap
sudo tcpdump -ni any host 10.244.2.7 and icmp
sudo ip netns exec cni-xxxx tcpdump -ni eth0
ping -M do -s 1422 10.244.2.7                        # MTU test for 1450 path
```

Each command answers one question: which namespace, which address, which host interface (match `ifindex` and `iflink`), which route, where the packet goes next.

Cilium: `cilium status`, `cilium endpoint list`, `cilium bpf endpoint list`, `hubble observe --pod ns/pod`, `cilium monitor --type drop`. Calico: `calicoctl node status` (BGP peers), `calicoctl get workloadendpoint -o wide`, `ip route` for `proto bird` routes, Felix logs.

### 8. Troubleshooting matrix

Find the row matching the symptom and run the check; it is the first check, not the only one.

| Symptom | Likely cause | Check |
|---|---|---|
| Node `NotReady` "cni plugin not initialized" | CNI not installed/misconfigured | `/etc/cni/net.d`, CNI DaemonSet logs |
| Pod stuck `ContainerCreating` "failed to set up sandbox" | CNI ADD failure, IPAM exhausted, MTU/sysctl error | kubelet/containerd logs, `/var/lib/cni`, IP pool usage |
| Pod can reach node but not other pods | Overlay port blocked (UDP 4789/8472), wrong MTU, no routes between nodes, policy | `ip route`, firewall, `tcpdump` on underlay, BGP status |
| Same node OK, cross-node fails | Cross-node path (routes/encap) | node routes for remote CIDR; VXLAN FDB entries; BGP |
| Pod to Internet fails | Missing masquerade/NAT, route, DNS | `iptables -t nat -L POSTROUTING`, node egress, CNI `natOutgoing` |
| Large transfers stall; small OK | MTU mismatch / PMTUD blocked | `ping -M do -s`, set CNI MTU, check ICMP frag-needed |
| Intermittent drops under load | conntrack full, softirq/CPU saturation, ring buffers | `conntrack -S`, `nstat`, `ethtool -S`, `mpstat`, IRQ balance |
| Duplicate/stale IPs | IPAM leaks after crashes | clean allocations, `calicoctl ipam check`, GC |
| Hairpin/same-pod Service fails | Bridge hairpin mode off | `bridge link` hairpin flag; CNI `hairpinMode` |
| Secondary interface missing | Multus annotation typo, NAD namespace/name, device plugin resource not allocated | `kubectl describe pod`, `k8s.v1.cni.cncf.io/network-status` annotation, Multus logs |
| NCCL falls back to TCP | RDMA device not in container, GID/MTU/topology, `NCCL_IB_DISABLE`, peermem | `NCCL_DEBUG=INFO`, `ibv_devinfo`, `ib_write_bw` in pod (Part 12) |
| Slow pod network on VXLAN | Offloads disabled, small MTU, CPU-bound encap | `ethtool -k`, `mpstat`, switch to native routing/eBPF |

Example: `pip install` hangs on a training pod while a health check responds instantly. Small packets work and large ones do not, so use the MTU row: `ping -M do` at increasing sizes; if the largest success matches your computed MTU, set the CNI MTU consistently.

### 10. Common mistakes

- Assuming Kubernetes handles pod networking; the node still needs a working CNI and routes for pod CIDRs.
- Overlapping pod or service CIDRs with node or corporate networks.
- Inconsistent MTU across nodes or CNIs, ignoring encapsulation overhead.
- Leaving `br_netfilter` and `ip_forward` sysctls unset.
- Running two CNI configs; stale state after a CNI change survives unless you clean `/etc/cni/net.d`, `/var/lib/cni`, interfaces and iptables.
- Expecting primary-CNI performance for RDMA or NCCL traffic, or running collectives over the overlay.
- Giving GPU pods secondary interfaces in an order that does not match the GPU rails.
- Using hostNetwork widely for convenience, losing policy and isolation.
- Not monitoring IPAM utilisation and per-node IP limits, especially with cloud VPC CNIs.

People fix the layer they can see (the pod spec) while the fault sits in the bridge, route or MTU underneath; check each layer in order.

### 11. Interview angles

- "What is the Kubernetes network model? What does a CNI plugin actually do?"
- "Walk through pod-to-pod traffic across nodes with VXLAN vs BGP routing."
- "What are veth pairs, bridges, and network namespaces? How would you build pod networking by hand?"
- "What is Multus and why do GPU clusters use it?"
- "How do SR-IOV and RDMA devices get into a pod?"
- "Pods can ping but large downloads stall. Why?" (MTU/PMTUD.)
- "How do you debug a pod stuck in ContainerCreating with a CNI error?"
- "Why is the default CNI path not used for NCCL?"

### Checkpoint questions (20)

<details>
<summary>1. What are the three fundamental rules of the Kubernetes "IP-per-Pod" networking model?</summary>

1. **Every Pod gets its own unique IP** in the cluster; its containers share it.
2. **All Pods reach all other Pods on any node without NAT**; the destination sees the sender's real Pod IP, never a SNAT-rewritten host IP.
3. **Node agents (`kubelet`, `kube-proxy`, host-networked daemons) reach all Pods on their node without NAT.**
</details>

<details>
<summary>2. How does a Linux `veth` pair work, and how do you match a Pod's `eth0` to its peer `cali*`/`veth*`/`lxc*` interface on the host?</summary>

A `veth` pair is a virtual patch cable: a frame sent into one end comes out the other, even across network namespaces. To find the host-side peer:
1. Inside the Pod's namespace, `cat /sys/class/net/eth0/iflink` (or `ip link show eth0` and read `eth0@if<N>`); `<N>` is the peer's `ifindex` in the host namespace.
2. On the host, `ip -o link | grep "^<N>:"` (or compare `/sys/class/net/*/ifindex`) to get the interface, e.g. `cali1234abcd`, `lxc5678`, `veth90ab`.
</details>

<details>
<summary>3. In a bridge-based CNI (`cni0`), what happens to MAC and IP addresses when `pod1` (`10.244.1.11`) pings `pod2` (`10.244.2.7`) on a different node via native L3 routing?</summary>

1. `pod1` sees `10.244.2.7` is outside its `/24`, ARPs for its gateway (`cni0` IP `10.244.1.1` on Node A), and sends **src IP `10.244.1.11`, dst IP `10.244.2.7`, dst MAC = `cni0` MAC**.
2. Node A's kernel leaves the IPs unchanged (**no NAT**), looks up `10.244.2.0/24 via <Node_B_IP>`, and rewrites the L2 header: source MAC = Node A NIC, destination MAC = Node B NIC or the ToR router.
3. Node B routes `10.244.2.7` to `cni0` and `veth-pod2` and delivers it to `pod2` with source IP `10.244.1.11` intact.
</details>

<details>
<summary>4. How does `/etc/cni/net.d/*.conflist` selection work when multiple files exist?</summary>

`containerd` or `CRI-O` loads the **first valid `.conf` or `.conflist` in lexicographic order** (`00-multus.conf` before `05-cilium.conf` before `10-calico.conflist`). If you switch from Calico to Flannel (`10-flannel.conflist`) and leave `10-calico.conflist`, Calico sorts first (`c` before `f`) and keeps being used.
</details>

<details>
<summary>5. What is CNI plugin chaining in a `.conflist`, and how do `portmap` and `bandwidth` work?</summary>

The `"plugins": [...]` array is an ordered pipeline: run in order on `ADD`, reverse order on `DEL`.
1. **Primary plugin** (`calico`/`bridge`/`cilium-cni`): creates the `veth` pair, calls `ipam`, assigns IP and routes, outputs JSON.
2. **`portmap`**: receives the primary result as `prevResult` on stdin; if the Pod declares `hostPort`, installs host `iptables`/`nftables` `DNAT` rules.
3. **`bandwidth`**: reads the `kubernetes.io/ingress-bandwidth` and `egress-bandwidth` annotations and configures Linux `tc` (TBF/`ifb`) rate limits on the Pod's veth.
</details>

<details>
<summary>6. Compare the three main CNI IPAM models: `host-local`, `calico-ipam`/`cilium` cluster-pool, and `whereabouts`.</summary>

- **`host-local`:** allocates from the node's fixed `node.spec.podCIDR` (a `/24`), one file per IP under `/var/lib/cni/networks/<net-name>/<ip>` holding the sandbox ID. Fast, no API calls; a hard crash can leak IPs until cleaned.
- **`calico-ipam`/`cilium` cluster-pool:** allocates CIDR blocks to nodes on demand (e.g. `/26` blocks of 64 IPs in Calico `IPAMBlock` CRDs); nodes low on IPs can borrow blocks, and blocks can be reclaimed.
- **`whereabouts`:** cluster-wide IPAM with state in CRDs (`IPPool`, `OverlappingRangeIPReservation`), used with **Multus secondary networks** (`macvlan`, `ipvlan`, `sriov`) where nodes share one flat L2 or RDMA subnet (e.g. `192.168.10.0/24`).
</details>

<details>
<summary>7. Calculate the inner Pod MTU on a 1,500-byte underlay for (a) native routing/BGP, (b) `IPIP`, (c) `VXLAN`/`Geneve`, (d) `WireGuard`.</summary>

- **Native/BGP:** no encapsulation, **1500**.
- **IPIP (`tunl0`):** outer IPv4 header 20, so 1500 - 20 = **1480**.
- **VXLAN / base Geneve:** outer Ethernet 14 + IPv4 20 + UDP 8 + VXLAN 8 = 50, so 1500 - 50 = **1450** (Geneve with TLV options or IPv6 outer needs 60–80).
- **WireGuard (IPv4):** 60 bytes (80 for IPv6), so 1500 - 60 = **1440**.
</details>

<details>
<summary>8. Why do Pods with a misconfigured MTU succeed on `ping` and short `curl` health checks, but hang on `git clone`, `pip install` or TLS handshakes?</summary>

Short packets (ping about 84 bytes, `GET /healthz` about 200) are far below any MTU. Failures start with big packets: a TLS certificate chain, or full 1,500-byte TCP segments. With Pod `eth0` at `mtu 1500` over a 1450 VXLAN path, the encapsulated packet reaches 1,550 bytes and the underlay drops it; if a firewall blocks PMTUD `ICMP Fragmentation Needed`, the connection falls into a **PMTUD black hole** and TCP stalls.
</details>

<details>
<summary>9. Why does `ping -M do -s 1422 <peer-pod-ip>` test a 1450-byte Pod MTU?</summary>

`-s 1422` sets the ICMP payload, `-M do` sets the `DF` (Don't Fragment) bit. Add the 8-byte ICMP header and 20-byte IPv4 header: 1422 + 8 + 20 = **1450**. If `-s 1422` succeeds and `-s 1423` fails with `Frag needed and DF set (mtu = 1450)`, the end-to-end path MTU is confirmed as 1450.
</details>

<details>
<summary>10. Why do AI clusters use a dual-network architecture (primary CNI on `eth0` + secondary RDMA networks `net1..net8`) instead of running NCCL over the primary CNI?</summary>

1. **Overhead:** overlays, `veth` traversals, `iptables`, `conntrack` and kernel TCP/IP cannot deliver 400 Gb/s RDMA line rate; GPUDirect RDMA bypasses the host CPU and kernel stack via hardware queue pairs on the ConnectX NIC.
2. **Isolation and QoS:** `eth0` carries control plane, kubelet heartbeats, DNS and API traffic; the rail fabric (`net1..net8`) carries 3.2 Tb/s of NCCL bursts over InfiniBand or RoCEv2. Separation means training bursts never starve heartbeats or trigger false `NotReady` evictions.
</details>

<details>
<summary>11. How does `Multus` work with `NetworkAttachmentDefinition` (`NAD`) CRDs and the `k8s.v1.cni.cncf.io/networks` annotation?</summary>

1. Multus installs itself as the first file (`00-multus.conf`) in `/etc/cni/net.d/`.
2. On `RunPodSandbox` it first calls the primary CNI (Calico or Cilium), which attaches **`eth0`**.
3. It reads the Pod's `k8s.v1.cni.cncf.io/networks: rdma-net-a, rdma-net-b` annotation, fetches the matching `NAD` CRDs, invokes the secondary plugins (`macvlan`, `sriov`, `host-device`, `ipoib`) in listed order to attach `net1`, `net2`, ..., and writes IPs, MACs and device info to the `k8s.v1.cni.cncf.io/network-status` annotation.
</details>

<details>
<summary>12. Compare three ways to expose RDMA NICs to GPU Pods: (a) `hostNetwork: true`, (b) `macvlan`/`ipvlan` + `rdma-shared-device-plugin`, (c) `SR-IOV`.</summary>

| Approach | Isolation | RDMA / RoCE support | Best when |
|---|---|---|---|
| **`hostNetwork: true`** | **None** (shares host netns, sees all interfaces/ports) | Full native access to all host RDMA devices | Single-tenant bare metal where one training Pod owns the 8-GPU node |
| **`macvlan` + `rdma-shared-device-plugin`** | Isolated netns with own MAC/IP (`net1..N`); shares the physical RDMA device (`/dev/infiniband/uverbs*`) | Full RoCEv2 GPUDirect RDMA without SR-IOV VFs | Multi-Pod, multi-NIC RoCEv2 nodes without VF complexity |
| **`SR-IOV`** (`sriov-cni` + VF device plugin) | **Hardware VF isolation**: own PCIe VF, netdev and RDMA Verbs context | Full InfiniBand (`ib-sriov-cni`) and RoCEv2 line rate with hardware QoS/PKey/VLAN | Multi-tenant GPU clouds and fractional-node (1–4 GPU) pods needing strict isolation |
</details>

<details>
<summary>13. Why must the ordering of secondary networks (`rail-0, rail-1, ..., rail-7`) be deterministic on an 8-GPU rail-optimized server?</summary>

Each GPU (0..7) pairs with a dedicated 400G ConnectX-7 NIC (0..7) under the same PCIe switch (`PIX`). In random order, `net1` might sit on Socket 1 while `GPU 0` is on Socket 0, so traffic crosses the slow inter-socket link instead of direct PCIe P2P (GPUDirect RDMA), cutting collective bandwidth 50–70%. A deterministic `rail-0..7` order keeps `net1..net8` mapped 1:1 to `GPU 0..7`.
</details>

<details>
<summary>14. What are the five requirements inside a Pod for `GPUDirect RDMA` (NCCL over RoCEv2 or InfiniBand) to work without falling back to TCP?</summary>

1. **Host kernel module:** `nvidia_peermem` (or DMA-BUF) loaded; check `lsmod | grep nvidia_peermem`.
2. **RDMA devices injected:** `/dev/infiniband/uverbs*` and `/dev/infiniband/rdma_cm` mounted (RDMA shared device plugin, SR-IOV device plugin, or GPU/Network Operator).
3. **Pinned memory:** `securityContext.capabilities.add: ["IPC_LOCK"]` and `ulimit memlock: unlimited`.
4. **Matching user-space Verbs libraries:** `libibverbs` and `mlx5` providers compatible with the host OFED or DOCA driver.
5. **PCIe/NUMA alignment and NCCL env vars:** GPU and NIC on the same PCIe root complex; set `NCCL_IB_HCA`, `NCCL_CROSS_NIC`, `NCCL_IB_GID_INDEX`.
</details>

<details>
<summary>15. How does AWS VPC CNI (`aws-node`) differ from overlay CNIs like Flannel, and what scaling limit can it hit on smaller EC2 instance types?</summary>

It builds no overlay: it attaches Elastic Network Interfaces (`ENI`s) to the node and gives Pods **real VPC secondary IPv4 addresses**, using a `veth` and host `/32` policy routes.
- **Advantage:** no encapsulation overhead, native VPC routing, Security Groups for Pods and ALB `target-type: ip`.
- **Limitation:** each instance type has a hard cap of `max_ENIs * (IPv4_addresses_per_ENI - 1)` pod IPs, and subnets can run out of IPs on large clusters unless prefix delegation (`/28`) or IPv6 is enabled.
</details>

<details>
<summary>16. For N = 500 nodes in a subnet where the cloud reserves 4 IPs, what is the largest prefix length S?</summary>

`S = 32 - ceil(log2(N + 4)) = 32 - ceil(log2(504)) = 32 - 9 = /23`. A `/23` provides 2^9 - 4 = 508 usable node IPs.
</details>

<details>
<summary>17. What causes a Pod to stick in `ContainerCreating` with `failed to allocate for range 0: no IP addresses available in range set` even with only 20 Pods on the node?</summary>

An IPAM leak in `host-local`, Calico or Whereabouts: `containerd` or the node crashed before `CNI_COMMAND=DEL` finished for terminated sandboxes, leaving stale reservation files in `/var/lib/cni/networks/<net-name>/` (or stale `IPAMBlock` / `ippools.whereabouts.cni.cncf.io` records in the API). Fix: compare container IDs in those files with live sandboxes from `crictl pods -q` and remove orphans, or run `calicoctl ipam check --show-problem-ips`; then move to a CNI version supporting `CNI_COMMAND=GC`.
</details>

<details>
<summary>18. What is `netkit` (BPF-programmable network devices, Linux 6.7+) and how does it improve on `veth`?</summary>

A `veth` pair crosses the networking stack and raises a softirq (`NET_RX_SOFTIRQ` backlog) at the Pod/host namespace boundary. `netkit` is a virtual device pair built for containers: Cilium's eBPF programs run directly in the Pod's transmit path, avoiding the second softirq context switch on the host, which cuts pod-to-host latency and softirq CPU.
</details>

<details>
<summary>19. How do NVIDIA BlueField DPUs offload Pod networking (`OVN-Kubernetes` / `SR-IOV switchdev`) from host CPUs?</summary>

The physical ports, an embedded ARM complex and a ConnectX eSwitch live on the DPU. Each Pod gets an **SR-IOV VF** in its namespace; the matching **VF Representor** connects to OVS or OVN on the DPU's ARM cores. Active flows (routing, Geneve/VXLAN encap and decap, security policy, encryption) are **hardware-offloaded** (`tc flower` / `hw-tc-offload`) into the ConnectX eSwitch ASIC, so host CPUs spend no cycles on CNI switching or firewalling.
</details>

<details>
<summary>20. Walk through diagnosing Pods on the SAME node that talk fine while Pods on DIFFERENT nodes cannot.</summary>

Intra-node traffic stays on the local bridge and veths, so a cross-node-only failure points at the inter-node route or overlay path:
1. **Underlay firewalls and security groups:** is VXLAN (`UDP 4789`, Flannel `UDP 8472`), Geneve (`UDP 6081`), IPIP (IP protocol 4), BGP (`TCP 179`) or WireGuard (`UDP 51820`) blocked between nodes?
2. **Host routes on Node A:** `ip route show` for `10.244.2.0/24` pointing to Node B or to `vxlan.calico`, `cilium_vxlan` or `tunl0`.
3. **BGP peering** (routed mode): `calicoctl node status` or `cilium bgp peers`.
4. **Packet capture** on both overlay and underlay while pinging across nodes: `tcpdump -ni vxlan.calico` and `tcpdump -ni eth0 udp port 4789`, to see whether encapsulated packets leave Node A and arrive at Node B.
</details>

## 5.15 NetworkPolicy and the kernel: netfilter, conntrack and eBPF

### 1. The NetworkPolicy API

![NetworkPolicy API](/img/linux-prelims/77a-k8s-networkpolicy.jpg)

*Figure: Selectors, ingress and egress rules, default deny and DNS egress.*

Without a policy, every pod can reach your model server. A `NetworkPolicy` closes that gap, but its rules are easy to misread. Think of a policy as a guest list: pods on no list come in freely, but once a list names the model server, anyone not on a list is turned away; lists from different teams add up, and nothing on one list ever removes a name from another.

A `NetworkPolicy` belongs to one namespace, is additive, and works from an allow-list. It selects pods with `podSelector` in its own namespace. A pod that no policy selects for a direction is **non-isolated** in that direction (all traffic allowed). Once at least one policy selects the pod and lists that direction in `policyTypes`, the pod is **isolated** in that direction and only the union of all applicable policies gets through.

There are no deny rules and no ordering. Policies are stateful: reply traffic for an allowed connection is allowed via connection tracking, and a policy describes the direction in which the connection is initiated.

`policyTypes` always defaults to `Ingress`, and defaults to `Egress` only when the policy has egress rules; set it explicitly. Enforcement belongs to the CNI, not the API: with a CNI that does not support NetworkPolicy (plain Flannel, a basic bridge) the API accepts policies and silently ignores them.

The manifest has two halves: ingress decides who may reach the model, egress where the model may call. Ports 9000–9010 are eleven ports in one rule. A gateway pod in `edge` calling vLLM on 8000 matches both the namespace and `app: gateway` label in the first `from` element and is allowed; an `app: debug` pod in `edge` fails the label check and is not in `10.20.0.0/16`, so it is refused.

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: allow-gateway-to-model
  namespace: serving
spec:
  podSelector:                                  # pods this policy applies to
    matchLabels: { app: vllm }
  policyTypes: [Ingress, Egress]
  ingress:
    - from:
        - namespaceSelector:                     # AND within one element: pods labelled in namespaces labelled
            matchLabels: { kubernetes.io/metadata.name: edge }
          podSelector:
            matchLabels: { app: gateway }
        - ipBlock:                               # separate list element = OR
            cidr: 10.20.0.0/16
            except: [10.20.5.0/24]
      ports:
        - { protocol: TCP, port: 8000 }
        - { protocol: TCP, port: 9000, endPort: 9010 }
  egress:
    - to:
        - namespaceSelector: { matchLabels: { kubernetes.io/metadata.name: kube-system } }
          podSelector: { matchLabels: { k8s-app: kube-dns } }
      ports: [ { protocol: UDP, port: 53 }, { protocol: TCP, port: 53 } ]
    - to: [ { ipBlock: { cidr: 10.30.0.0/16 } } ]   # object storage VIPs
      ports: [ { protocol: TCP, port: 443 } ]
```

#### Selector semantics (a common source of mistakes)

Inside one `from` or `to` list, each element is **OR'd** with the others. Inside one element, `namespaceSelector` and `podSelector` are **AND'd**: the rule matches pods with that label in namespaces with that label. The YAML dash decides which you wrote, so a missing dash quietly widens or narrows the door.

For a single element with both selectors: matches both, allowed; pod label only in the wrong namespace, refused; namespace only, refused; neither, refused. Checking these four cases before you ship catches AND-vs-OR mistakes. Example: `app: gateway` in `edge` is allowed; the same label in `serving` fails the namespace check.

- An element with only `podSelector` means pods in the policy's own namespace.
- Only `namespaceSelector` means all pods in matching namespaces.
- Empty `namespaceSelector: {}` matches all namespaces; empty `podSelector: {}` matches all pods in scope.
- Use `ipBlock` for cluster-external IPs; pod IPs are ephemeral and `ipBlock` behaviour for them depends on the CNI. Every namespace carries `kubernetes.io/metadata.name: <name>`, so selecting a namespace by name is reliable.
- Empty `ingress: []` (or no rules with `policyTypes: [Ingress]`) denies all ingress; `ingress: [{}]` allows all. Protocol defaults to TCP; named ports resolve per target pod; `endPort` covers a range; SCTP depends on the CNI; omitting `ports` allows any port.

#### Default-deny and baseline patterns

```yaml
# 1. Default deny all ingress and egress in a namespace
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: { name: default-deny-all, namespace: team-a }
spec:
  podSelector: {}
  policyTypes: [Ingress, Egress]
---
# 2. Allow DNS egress for all pods (otherwise nothing resolves)
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: { name: allow-dns, namespace: team-a }
spec:
  podSelector: {}
  policyTypes: [Egress]
  egress:
    - to:
        - namespaceSelector: { matchLabels: { kubernetes.io/metadata.name: kube-system } }
          podSelector: { matchLabels: { k8s-app: kube-dns } }
        - ipBlock: { cidr: 169.254.20.10/32 }          # NodeLocal DNSCache (5.11)
      ports: [ { protocol: UDP, port: 53 }, { protocol: TCP, port: 53 } ]
---
# 3. Allow same-namespace traffic (optional baseline for a team namespace)
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: { name: allow-same-namespace, namespace: team-a }
spec:
  podSelector: {}
  policyTypes: [Ingress]
  ingress: [ { from: [ { podSelector: {} } ] } ]
```

The layers: the first closes the doors, the second restores DNS (the most common surprise after a default deny), the third opens the team's own rooms to each other.

Design guidance: start with default-deny ingress everywhere (lowest risk), then default-deny egress with explicit allowances for DNS, the API server, storage, registries and monitoring. Roll out gradually; Calico staged policies, Cilium audit mode and Hubble show what would be blocked before enforcement. Manage policies as code via GitOps (4.26) with `app`, `tier`, `team` labels and shared building-block policies, which gives a history of every widened allowance. Review policy PRs like code: which pods does it select, which new flow does it allow, does it leave the default deny in place? Start with ingress, and add egress only after audit mode shows what it would block.

### 2. Things NetworkPolicy does not do (and traps)

A default deny on Monday and failing readiness probes on Tuesday is a gap in what the policy covers, not a policy bug. Common traps:

| Gap/trap | Detail | Mitigation |
|---|---|---|
| No cluster-wide policy | Policies are namespaced; platform-wide rules repeat per namespace | Admin/Baseline policies, CNI global policies, Kyverno generating default policies |
| No explicit deny / ordering | Cannot say "allow all except X" across policies | CNI extended policies with ordering and deny (Calico, Cilium, AdminNetworkPolicy) |
| No L7 (HTTP path, gRPC method, DNS names) | Only L3/L4 | CiliumNetworkPolicy L7, Istio AuthorizationPolicy, proxies |
| No FQDN egress | `ipBlock` needs static IPs; SaaS endpoints change | Cilium `toFQDNs`, Calico DNS policy (Enterprise), egress proxies |
| Node-local traffic | Traffic from the pod's own node (kubelet probes, hostPort) is generally allowed by CNIs; cross-node host traffic varies | Know your CNI (Calico `defaultEndpointToHostAction`, Cilium host policies); ensure probes work with deny |
| `hostNetwork` pods | Not subject to pod NetworkPolicy | Pod Security to restrict hostNetwork; host firewall policies |
| Service IPs | Policies see pods (post-DNAT) in most CNIs; `ipBlock` on ClusterIP is unreliable | Match backend pods by labels |
| Egress to cluster services | Target pod endpoints (post-NAT), not ClusterIP, except pre-NAT implementations | Test; prefer selectors |
| API server access | Egress to `kubernetes.default` is a node/control-plane IP | Allow `ipBlock` for control-plane IPs or Cilium `toEntities: kube-apiserver` |
| Admission webhooks | API server must reach webhook pods | Allow ingress from control-plane CIDRs/nodes to webhook ports |
| Probes | Kubelet probes originate from the node | Allowed by default in most CNIs; with host firewalls allow node to pod |
| Multi-network pods | Policy covers the primary CNI interface only; Multus/RDMA interfaces bypass it | Treat RDMA fabrics as separate trust domains (VLAN/PKey); `MultiNetworkPolicy` where supported |
| Cross-cluster / external traffic | Source IP may be SNATed by LBs, breaking `ipBlock` | `Local` policy, PROXY protocol, or L7 auth |
| Policy creation races | A pod can start before policy is programmed | Some CNIs block endpoint creation until policy loaded (Cilium); readiness gating |
| Logging | Standard API has no logging | Calico flow logs/log action, Cilium Hubble |

Treat the table as questions to ask before go-live; for probes, test on the node itself, because policy text alone won't tell you. The traps hitting AI platforms hardest are probes, webhooks and RDMA.

### 3. How enforcement works in the kernel

An established flow is allowed straight away; a new connection goes through admin policy first, then namespace policy, then baseline policy when the pod is not isolated. As at an airport, conntrack is the record of passengers already on the plane; checkpoints run only for new arrivals.

#### Netfilter basics and conntrack

Pod egress is caught on the host-side veth (or tc ingress on the veth); pod ingress when the packet is delivered to the veth; node-to-pod traffic as well. Netfilter provides the hooks `PREROUTING`, `FORWARD`, `INPUT`, `OUTPUT`, `POSTROUTING` used by iptables and nftables.

Conntrack tracks flows so a rule can match `ESTABLISHED,RELATED` and replies pass automatically (the stateful property). Entries persist across rule changes, so an established connection can keep running after you apply a policy that blocks new ones, a common surprise in testing. To cut existing flows, delete entries with `conntrack -D` or use CNI features that flush on policy change.

### 6. Testing and debugging

Define the exact flow (source pod, destination pod or IP, port, direction), identify the policies at both ends, predict the result, then test. If prediction and test disagree, your mental model is wrong.

```bash
# What policies select this pod?
kubectl get netpol -n serving -o wide
kubectl describe netpol allow-gateway-to-model -n serving
# Quick tests
kubectl run -n edge tester --rm -it --image=nicolaka/netshoot --restart=Never -- bash
  curl -m 3 -v http://vllm.serving.svc:8000/health
  nc -vz -w 3 <pod-ip> 8000
# Is traffic dropped by policy? (Cilium)
hubble observe --from-pod edge/tester --to-pod serving/vllm-xxx --verdict DROPPED --last 20
cilium policy trace --src-k8s-pod edge:tester --dst-k8s-pod serving:vllm-xxx --dport 8000/tcp
cilium monitor --type drop
# Calico
calicoctl get networkpolicy -n serving -o yaml
sudo iptables -L cali-tw-<iface> -n -v --line-numbers | head -40          # counters on drop rules
sudo iptables -L | grep -E 'DROP.*cali'                                   # packet counters
calico-node -bird-ready; kubectl logs -n calico-system ds/calico-node | grep -i policy
# kernel view
conntrack -L -p tcp --dport 8000 | head
sudo tcpdump -ni <host-veth> 'tcp port 8000' -c 20                       # see SYN without SYN-ACK: dropped upstream
dmesg | grep -i 'cali\|DROP'                                              # if Log action configured
```

Read output as evidence: a `DROPPED` verdict from `hubble observe` (with the reason field naming the rule family) or a rising counter on a Calico `DROP` rule confirms a policy drop. If neither moves while the connection still times out, the packet never reached the policy engine and the cause is further down the path.

| Symptom | Likely cause | Fix |
|---|---|---|
| Everything breaks after default-deny | DNS egress missing; probes/webhooks/API server blocked | Add DNS allow; check kubelet probe paths; allow control-plane to webhook |
| Policy has no effect | CNI doesn't enforce policy; wrong namespace/labels; `policyTypes` missing | Verify CNI support, `kubectl get netpol -o yaml`, label match |
| Allowed flow still blocked | Missing reverse policy at the other end (ingress on dest AND egress on source if both isolated) | Check both sides; named port mismatch; SNAT hides source IP |
| Established connection survives new deny | conntrack | Delete conntrack entries / restart connection |
| `ipBlock` for pod IPs doesn't work | Pod IPs aren't meant for ipBlock (or SNAT in path) | Use podSelector/namespaceSelector |
| Works from node, not from pod | Node-origin traffic exempt | Test from a pod in the right namespace |
| Intermittent failures after pod restarts | Endpoint policy not yet programmed; ipset sync delay | Readiness gates; CNI settings for policy-before-start |
| Egress to Internet blocked unexpectedly | Default deny egress with no `world` allow or NAT interplay | Add explicit egress; check proxies |
| Cross-namespace allow not working | Namespace label mismatch (`kubernetes.io/metadata.name`), AND/OR error | Review the `from` list structure |
| NCCL/MPI works across tenants | Secondary network not under policy | Enforce at fabric/VLAN/PKey level |
| High CNI agent CPU during policy churn | Too many policies/selectors; frequent label changes | Consolidate; avoid per-job unique policies; stable labels |

Before widening any policy, use a trace to confirm which side drops: a timeout looks identical from source egress and destination ingress.

### 8. Common mistakes

- Creating NetworkPolicies on a CNI that does not enforce them and believing the cluster is segmented.
- Default-deny egress without DNS, the API server or probes, breaking operators and webhooks.
- Misreading AND vs OR in selectors (a missing dash).
- Using `ipBlock` for pod or Service IPs, ignoring SNAT.
- Assuming policy covers `hostNetwork` pods, node processes and secondary (Multus/RDMA) interfaces.
- Testing only from the node (exempt), or only the allow path and never the deny.
- Forgetting both directions: destination ingress and source egress must both permit the flow.
- A unique policy per job at scale, causing agent churn.
- Skipping audit mode and flow visibility, or applying a cluster-wide deny at peak hours.
- Treating NetworkPolicy as the only isolation; it does not replace authentication, authorization, mTLS, runtime isolation or fabric-level tenant separation.

### 9. Interview angles

Explain: a pod is open until a policy selects it, then only the listed names get through; for AND vs OR, point at the dash in the YAML.

- "How does NetworkPolicy work? What's the default? What is additive semantics?"
- "Write a policy that only allows the gateway namespace to reach model servers on 8000, with DNS egress."
- "AND vs OR in `from` selectors."
- "How does Calico implement policy? How does Cilium? What changes with eBPF?"
- "Why do established connections survive a new deny rule?" (conntrack.)
- "How would you isolate tenants on a shared GPU cluster, including RDMA traffic?"
- "What are AdminNetworkPolicy and Cilium/Calico global policies for?"
- "After applying default-deny everything broke. What did you forget?"

### Checkpoint questions (20)

<details>
<summary>1. What does it mean that `NetworkPolicy` is "non-isolated by default", "isolated on selection", and "strictly additive"?</summary>

- **Non-isolated by default:** a pod is open until a policy selects it with `spec.podSelector` and lists `Ingress` (or `Egress`) in `policyTypes`; until then 100% of that direction is allowed.
- **Isolated on selection:** once even one policy selects the pod for `Ingress`, everything is denied except what a matching policy allows.
- **Strictly additive:** with three policies selecting one pod, the allowed traffic is the union (OR) of all three. Standard `networking.k8s.io/v1` has no deny rule, so one policy cannot override another's allow.
</details>

<details>
<summary>2. What is the difference between these two `ingress.from` blocks (the single-dash YAML bug)?</summary>

**Block A (one `-`, AND):**
```yaml
from:
  - namespaceSelector:
      matchLabels: { kubernetes.io/metadata.name: edge }
    podSelector:
      matchLabels: { app: gateway }
```
**Block B (two `-`, OR):**
```yaml
from:
  - namespaceSelector:
      matchLabels: { kubernetes.io/metadata.name: edge }
  - podSelector:
      matchLabels: { app: gateway }
```
- **A:** only `app: gateway` pods inside the `edge` namespace.
- **B:** every pod in `edge` regardless of labels, plus `app: gateway` pods in the policy's own namespace (`serving`). This accidentally opens the model server to all of `edge`.
</details>

<details>
<summary>3. If `spec.policyTypes` is omitted, how does Kubernetes infer Ingress, Egress, or both?</summary>

It always includes `["Ingress"]`, and adds `"Egress"` only if the policy has `spec.egress`. A policy meant to restrict only egress, written without `policyTypes: [Egress]`, becomes `[Ingress, Egress]` with an empty `ingress`, silently blocking all inbound traffic. Always write `policyTypes` explicitly.
</details>

<details>
<summary>4. How do you write a policy that denies all Ingress and Egress in a namespace, vs. one that allows all Ingress?</summary>

- **Deny all:** select every pod, declare both types, omit (or empty) the rules:
  ```yaml
  spec:
    podSelector: {}
    policyTypes: [Ingress, Egress]
  ```
- **Allow all Ingress:** an empty rule object inside `ingress`:
  ```yaml
  spec:
    podSelector: {}
    policyTypes: [Ingress]
    ingress:
      - {}
  ```
</details>

<details>
<summary>5. What happens when you apply a `NetworkPolicy` on a cluster whose CNI (e.g. basic Flannel) does not implement a policy controller?</summary>

The API server accepts and stores it with no warning, and the CNI silently ignores it, so all traffic stays open. Confirm your CNI enforces NetworkPolicy, and run positive and negative connectivity tests in CI (`cyclonus`, `netshoot`) to prove unauthorized connections are really dropped.
</details>

<details>
<summary>6. Why is `NetworkPolicy` "stateful", and why does an open TCP stream keep working after you apply `default-deny`?</summary>

`iptables`/`nftables` use `-m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT`; Cilium uses its `cilium_ct4_global` eBPF conntrack map. Policy is checked when a new connection starts (the `SYN` or first packet); the `conntrack` entry then lets later and return packets through. Because `ESTABLISHED` is checked before the policy chains, a long-lived TCP or gRPC connection opened before the deny keeps passing traffic until it closes or the entry is flushed with `conntrack -D`.
</details>

<details>
<summary>7. How does Calico's `iptables` dataplane avoid an O(Pods) rule explosion when enforcing label selectors?</summary>

`Felix` creates one kernel `ipset` hash per unique selector (`cali40s:<selector-hash>`) and writes one fixed `iptables` rule matching it (`-m set --match-set cali40s:<hash> src -p tcp --dport 8000 -j MARK --set-xmark 0x10000/0x10000`). As pods scale, Felix adds or removes IPs in the `ipset` in O(1); the `iptables` chain is never rewritten.
</details>

<details>
<summary>8. Why should you NEVER use `ipBlock` to select in-cluster Pods or `ClusterIP` Services?</summary>

1. Pod IPs are ephemeral (restart or reschedule gives a new IP).
2. Most CNIs DNAT the `ClusterIP` to the backend `PodIP` (`kube-proxy` or Cilium Socket-LB) before the policy filter runs, so an `ipBlock` on the ClusterIP won't match.
3. Masquerading on external or hairpin paths can rewrite source IPs.

Use `podSelector`/`namespaceSelector` in-cluster; reserve `ipBlock` for external subnets and VIPs (e.g. `169.254.169.254/32`, a storage array CIDR).
</details>

<details>
<summary>9. For Pod A (`ns-a`) to reach Pod B (`ns-b`) when BOTH are isolated, what must be true?</summary>

Each end is checked independently: A's egress policies in `ns-a` must allow traffic to B on the port, and B's ingress policies in `ns-b` must allow traffic from A on that port. If either denies, the packet is dropped.
</details>

<details>
<summary>10. What breaks immediately when you apply `default-deny-all` with no allow rules, and what keeps working?</summary>

- **Breaks:** DNS (egress `UDP/TCP 53` to `kube-dns` or NodeLocal DNSCache), calls to `kube-apiserver`, object storage and other pods, and inbound traffic from ingress gateways or Prometheus scrapers.
- **Still works:** `kubelet` liveness, readiness and startup probes, since they originate from the pod's own node and CNIs exempt local host-to-pod traffic.
</details>

<details>
<summary>11. Why can `default-deny` break an admission webhook pod (or `metrics-server`), and how do you fix it?</summary>

`kube-apiserver` calls webhooks and aggregated API servers from control-plane node IPs or `konnectivity-agent` pods, not from a labelled pod in the webhook's namespace. A `default-deny-ingress` allowing only same-namespace pods makes webhook calls time out; with `failurePolicy: Fail` that blocks API writes cluster-wide. Allow ingress to the webhook ports (`443`, `8443`, `9443`) from the control-plane node CIDR; in Cilium use `fromEntities: [kube-apiserver, host, remote-node]`.
</details>

<details>
<summary>12. Does a standard `NetworkPolicy` restrict (a) `hostNetwork: true` Pods or (b) secondary `Multus` RDMA interfaces?</summary>

Neither.
1. `hostNetwork` pods share the node's namespace and IP, so pod policy does not apply. Forbid `hostNetwork` for tenants with Pod Security Admission; protect node interfaces with Calico `HostEndpoint` or Cilium Host Firewall.
2. Secondary `Multus` interfaces (`net1..net8`, `macvlan`, SR-IOV VFs, InfiniBand) bypass the primary CNI. Isolate in the fabric and NIC hardware: per-tenant VLANs or VRFs for RoCEv2 Ethernet, or InfiniBand `P_Key`s managed by `UFM` or the Network Operator.
</details>

<details>
<summary>13. Why must tenant Pods on cloud GPU clusters be blocked from `169.254.169.254/32`?</summary>

It is the cloud Instance Metadata Service (`IMDS`) on AWS, GCP and Azure. Without a policy (or protections like GKE metadata concealment or the AWS IMDSv2 hop limit of 1), an untrusted notebook or training container can query it and steal the node VM's IAM role credentials (kubelet's node service account). Block it in a cluster-wide egress policy (`except: [169.254.169.254/32]`).
</details>

<details>
<summary>14. How does Cilium's `toFQDNs` egress policy (`matchPattern: "*.huggingface.co"`) work at the kernel level?</summary>

Kernel filters (`tc` eBPF, `iptables`) see only IPs, never names, so a `toFQDNs` rule needs a port-53 `rules.dns` rule too:
1. Cilium redirects the pod's DNS queries on port 53 through the per-node DNS Proxy.
2. When the pod queries a matching name (`cdn-lfs.huggingface.co`), the proxy reads the response, extracts the A/AAAA addresses and inserts them into the pod's eBPF policy map (`cilium_policy_<id>`) for the DNS TTL, before returning the answer.
3. When the pod connects to one of those IPs on TCP 443 milliseconds later, the map already allows it.
</details>

<details>
<summary>15. Compare `AdminNetworkPolicy`, `NetworkPolicy`, and `BaselineAdminNetworkPolicy`.</summary>

A three-tier hierarchy:
1. **`AdminNetworkPolicy`:** cluster-scoped, evaluated first, owned by platform/security admins; `Allow`, `Deny`, `Pass` with numeric priority. A `Deny` (e.g. tenant A to tenant B, or `169.254.169.254/32`) cannot be overridden by namespace policy; `Pass` hands the decision to tier two.
2. **`NetworkPolicy`:** namespace-scoped, evaluated second, owned by app/ML teams; standard additive `Allow` rules.
3. **`BaselineAdminNetworkPolicy`:** cluster-scoped, evaluated last for non-isolated traffic; sets the default posture (e.g. default-deny cross-namespace ingress) that applies when a namespace owner has written no policy; owners can still open ports with `NetworkPolicy`.
</details>

<details>
<summary>16. How do you safely roll out new `NetworkPolicy` rules in production (`StagedNetworkPolicy` / `policyAuditMode`)?</summary>

1. Start in audit/staged mode: Calico `StagedNetworkPolicy` or `StagedGlobalNetworkPolicy`; Cilium `policyAuditMode: true`.
2. Watch would-be drops (`hubble observe --verdict AUDIT` or Calico flow logs) over a full business cycle, including cron jobs, backups and scrapes, to find legitimate flows missing from the allow-list.
3. Promote to enforce through GitOps once no legitimate flow would be dropped.
</details>

<details>
<summary>17. Why does creating 5,000 per-Job `NetworkPolicy` objects hurt CNI agent performance, and what is the better pattern?</summary>

A workflow engine creating `allow-job-1` through `allow-job-5000` forces `Felix` or `cilium-agent` to recompile thousands of chains or maps on every node whenever a job starts or ends. Better: a small fixed set of static tier/zone policies (3–5 per namespace) and standard labels (`tier: training-worker`, `storage-access: allowed`) so pods join existing policies automatically; Calico label-expression selectors or Cilium security identities do the same.
</details>

<details>
<summary>18. What is the "Policy Creation Race" at Pod startup, and how do CNIs prevent it?</summary>

If `CNI ADD` wires `eth0` before the agent (`Felix`, `cilium-agent`) installs the pod's policy rules, the pod may send or receive unauthorized packets for a few hundred ms; conversely, default-deny applied before allow rules load can fail the first startup connection. Modern CNIs (Cilium, Calico) synchronize `CNI ADD` with the local agent so `RunPodSandbox` returns only when the endpoint's initial policy program or chains are attached.
</details>

<details>
<summary>19. How do you use `cilium policy trace` and `iptables -L cali-tw-<iface> -v` to debug a blocked connection?</summary>

- **Cilium:** `cilium policy trace --src-k8s-pod edge:tester --dst-k8s-pod serving:vllm-0 --dport 8000/tcp` prints the numeric Security Identities, lists every matching policy and ends with `Final verdict: ALLOWED` or `DENIED`; pair with `hubble observe --from-pod edge/tester --verdict DROPPED`.
- **Calico (`iptables` mode):** find the target's host `cali*` interface with `calicoctl get workloadendpoint -n serving`, then `sudo iptables -L cali-tw-<cali-iface> -n -v --line-numbers` and watch packet and byte counters on each rule and the final `DROP` while running `nc -vz <pod-ip> 8000`.
</details>

<details>
<summary>20. Why is `NetworkPolicy` necessary but NOT sufficient for multi-tenant security on a shared GPU cluster?</summary>

It filters only L3/L4 (plus L7 in Cilium) on the primary CNI network, leaving four gaps:
1. No cryptographic identity or wire encryption; use mTLS via a mesh, or WireGuard.
2. No isolation of the shared host kernel or `/dev/nvidia*` driver state; for untrusted code use Pod Security Admission, `seccomp`, or Kata/Confidential Containers.
3. No policing of secondary RDMA/InfiniBand networks; use fabric VLANs, VRFs or IB `P_Key`s.
4. It does not replace RBAC or admission policy (Kyverno, OPA Gatekeeper, `ValidatingAdmissionPolicy`).
</details>
