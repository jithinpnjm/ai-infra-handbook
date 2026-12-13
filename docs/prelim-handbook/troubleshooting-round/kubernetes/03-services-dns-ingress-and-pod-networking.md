---
id: "tr-k8s-03"
title: "Services, DNS, Ingress, pod networking and NetworkPolicy"
sidebar_label: "3. Services and networking"
sidebar_position: 3
description: "Services and kube-proxy, CoreDNS and the ndots problem, Ingress and Gateway API, CNI and pod networking, NetworkPolicy, with console troubleshooting cases."
---

# Services, DNS, Ingress, pod networking and NetworkPolicy

A chat app times out for some users. Every pod shows `Running`, the Service exists, and `kubectl` shows no errors. Where does the request fail? In Kubernetes, a request travels a chain of small steps. A name turns into an address. The address turns into a pod. A packet then crosses a node or a network to reach that pod. This chapter follows the chain from Services down to the kernel rules, then covers DNS, Ingress, pod networking and the policies that block traffic.

## 5.10 Services, endpoints and kube-proxy: the life of a Service

### Basics before you start

In simple words, a Service gives a group of pods one stable address and one stable name. Pods come and go, but the Service stays where it is. Some words come up again and again in this part.

- **Pod IP.** The address of one pod. It changes when the pod is replaced.
- **Service.** A stable name and a virtual IP that send requests to a group of pods.
- **ClusterIP.** The virtual IP of a Service. No process owns it. The node rewrites packets that are sent to it.
- **Label selector.** A rule such as `app: vllm` that picks which pods belong to a Service. Matching uses labels, not pod names.
- **Endpoint.** One ready pod IP and port behind a Service. The endpoints are stored in EndpointSlice objects.
- **Port and targetPort.** `port` is the number clients use on the Service. `targetPort` is the port the container listens on.
- **kube-proxy.** An agent on each node. It writes the rules that send ClusterIP traffic to a pod.
- **NAT (network address translation).** Rewriting the source or destination address of a packet as it passes through a host.

A tiny example: three vLLM pods carry the label `app: vllm`. A Service named `vllm` selects that label. A client inside the cluster calls `http://vllm`. The client never needs to know which pod answers.

### 1. Service objects

A vLLM deployment serves from several pods that come and go all day. A client that hard-codes a pod IP fails the first time that pod is replaced. A Service is a stable virtual IP (ClusterIP) and DNS name that load-balances to the pods selected by labels. It is purely a *control-plane and kernel* construct. No process listens on the ClusterIP, so `ss -tulpn` shows no socket for it. The packet rewrite happens in each node's kernel or in the CNI datapath. Think of a sorting office that rewrites the address on every letter.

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

Kubernetes places, moves and scales pods all the time (HPA), so addresses keep changing. A client that holds yesterday's addresses sends requests to machines that no longer exist. The general problem is service discovery. It asks which processes listen at which addresses for which service. The answer must be quick, must update soon after a change, and must be able to describe several ports.

DNS is the traditional answer, but DNS is built for names that stay put, so its answers are cached widely. Many systems (Java by default) resolve a name once and keep the answer. A stale client then keeps calling a dead IP. Short TTLs (time to live, how long a cached answer may be reused) and careful clients help, but a lag remains. A single name with more than 20 to 30 A records becomes hard to manage. An A record maps one name to one IPv4 address. SRV records fix some of that but are hard to use. Clients usually take the first IP and rely on the server to shuffle the list. That is no replacement for load balancing, so Kubernetes starts with a Service, which is a named label selector and more.

#### Types

| Type | What it creates | Notes |
|---|---|---|
| **ClusterIP** | Virtual IP from the service CIDR (set on `kube-apiserver` via `--service-cluster-ip-range`, e.g. `10.96.0.0/12`, must not overlap Pod or node subnets), reachable inside the cluster | Default |
| **NodePort** | ClusterIP + a port (30000-32767) opened on every node forwarding to the Service | Basis for external LBs; `externalTrafficPolicy` matters |
| **LoadBalancer** | NodePort + external load balancer (cloud controller or MetalLB/kube-vip) with an external IP/hostname | `loadBalancerClass` selects implementation; `allocateLoadBalancerNodePorts: false` for LBs that route directly to pods |
| **ExternalName** | DNS CNAME to an external name; no proxying | No ports/selectors; avoid for TLS/host-header surprises |
| **Headless** (`clusterIP: None`) | No VIP; DNS returns pod IPs (A/AAAA per ready endpoint) | StatefulSets, client-side balancing, direct pod addressing, gRPC clients |
| **Services without selectors** | You manage EndpointSlices manually | Map to external databases/IPs or other-cluster pods |

Start with ClusterIP for anything that only other pods call. Move to NodePort or LoadBalancer only when something outside the cluster must reach the Service. Use headless when the caller needs every pod address, such as a clustered database or training workers that find each other by name.

An ExternalName Service is only a DNS alias. The cluster does not proxy its traffic, so it has no ports and no selector. A headless Service has no virtual IP at all. Its DNS name returns the pod IPs, and the client picks one.

#### Ports

`port` is the Service's port, which is what clients use. `targetPort` is the pod port. It can be a number or the container's named port, so you can change a port number without touching the Services. Multiple ports each need a `name`. `nodePort` can be fixed. `protocol` is TCP, UDP or SCTP. `appProtocol` values (`http`, `h2c`, `grpc`) help gateways and meshes.

#### DNS

Each Service gets a name such as `my-svc.my-ns.svc.cluster.local`. That name resolves to an A or AAAA record for the ClusterIP. Named ports also get SRV records. Pods resolve short names through search domains, which the DNS part below explains. A headless Service resolves to the endpoint IPs. That is why `curl http://vllm` works inside the same namespace. DNS returns the ClusterIP, and the node rules do the rest.

*Production Kubernetes* (service routing) and *Kubernetes: Up and Running* (service discovery) cover this in more depth. Kubernetes also injects **Docker-Links-style environment variables** (`NGINX_SERVICE_HOST=10.110.34.183`, `NGINX_SERVICE_PORT=80`) for Services in the same namespace. There are two pitfalls.

1. **Creation order:** a pod only gets `<SVC>_SERVICE_HOST` variables for Services that existed before the pod was created. CoreDNS resolves a Service as soon as it exists. Think of a printed mailing list compared with a phone book.
2. **Large namespaces:** 2,000 Services inject 10,000 or more environment variables into every container. That can exceed the kernel `execve` `MAX_ARG_STRLEN` limit and make the container fail to start. Set `enableServiceLinks: false` and use CoreDNS instead. Remember too that **Kubernetes annotation values must be quoted strings (`"true"`, not a bare YAML `true`)**. Internal load-balancer annotations are an example.

#### Readiness checks

An app is often not ready the moment it starts. A readiness check lets the Service track which pods are ready. Add one to the `alpaca-prod` deployment with `kubectl edit deployment/alpaca-prod`. That command fetches the object, opens an editor, and writes the object back on save.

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

This sends an HTTP `GET` to `/ready` on port 8080 every two seconds from pod start. Three failures in a row mark the pod not ready. One success brings it back. Only ready pods get traffic. A slow app needs a longer `initialDelaySeconds`. A flaky app needs a higher `failureThreshold`.

Updating the deployment re-creates the pods, so restart the port-forward:

```
$ ALPACA_POD=$(kubectl get pods -l app=alpaca-prod \
-o jsonpath='{.items[0].metadata.name}')
$ kubectl port-forward $ALPACA_POD 48858:8080
```

Open http://localhost:48858 and expand the Readiness Probe section. In another terminal, watch the endpoints. The `--watch` flag prints each change:

```
$ kubectl get endpoints alpaca-prod --watch
```

Click `Fail` in the browser. The server returns 5xx, and after three failures it is removed from the Service's endpoints. Click `Succeed`, and after one good check it returns. A sick server can tell the system it no longer wants traffic. That same idea gives graceful shutdown: stop asking for traffic, wait for open connections to close, then exit. Press `Ctrl-C` to stop the port-forward and watch. Make sure the path the check calls really reports whether the server can take traffic.

### 2. EndpointSlices

Endpoints track the pods behind a Service. The legacy Endpoints object holds one big list per Service. Each change rewrites and re-sends the whole list to every node, like a phone directory that is reprinted for one desk change. The EndpointSlice (the default since Kubernetes 1.21) splits endpoints into slices of up to 100 by default, and the size is configurable. One change then reprints one slice. That matters for Services with 5,000 or more pods.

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

The EndpointSlice controller in kube-controller-manager builds slices from Services and pods. A pod is `ready` only when its Ready condition is true. That means the probe passes and any readiness gates are satisfied. The `serving` and `terminating` flags let proxies keep sending traffic to a terminating pod that is still serving, which happens when no ready endpoints remain. This is the graceful drain. The EndpointSliceMirroring controller copies manually created Endpoints into slices. View the slices with `kubectl get endpointslices -l kubernetes.io/service-name=vllm -o wide`.

Readiness works as a switch for traffic. If it is too strict, every pod can drop out of a Service in one busy minute. If it is too eager, requests reach pods that are still loading weights. Slow readiness at scale causes endpoint churn.

Propagation takes time. The gap from "pod ready" to "all nodes route to it" is usually 1 to 5 seconds. The steps are the controller, the API, the kube-proxy sync and its batch interval. A terminating pod goes through the same steps in reverse, which is a common source of rollout errors. The fix is a `preStop` sleep and a graceful shutdown in the app.

A Service with no ready endpoints fails connections. In iptables mode, a `REJECT` rule answers with an ICMP port unreachable message. The client sees "connection refused", which is better than a silent hang. In IPVS mode there is no real server to pick. If `kubectl get endpointslices` returns nothing, look for a selector mismatch or unready pods.

### 3. kube-proxy

Nothing listens on a ClusterIP, so the answer comes from rules on the node. `kube-proxy` writes those rules. It runs on every node as a DaemonSet or a static pod. It watches Services, EndpointSlices and node topology labels, and it programs the datapath so that ClusterIP:port reaches a backend. Modern modes only program rules. The kernel moves each packet. The old userspace mode carried the traffic itself.

The configuration is `KubeProxyConfiguration` in the ConfigMap `kube-system/kube-proxy`. It holds `mode`, `clusterCIDR`, the sections `iptables`, `ipvs` and `nftables` (`syncPeriod`, `minSyncPeriod`, `masqueradeAll`, `scheduler`, `strictARP`), `conntrack` (`maxPerCore`, `min`, `tcpEstablishedTimeout`, `tcpCloseWaitTimeout`), `nodePortAddresses` and `metricsBindAddress`. When a setting seems to change behaviour, look here first.

#### iptables mode (the default for many years)

For each Service and each endpoint, kube-proxy writes chains in the `nat` table, and it uses the `filter` table for rejects:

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

A packet from pod A to a ClusterIP leaves through the pod's default route, to the node or the bridge. Netfilter's `PREROUTING` step matches `KUBE-SERVICES`. A random `KUBE-SEP` chain is chosen, and `DNAT` rewrites the destination to the pod IP. **conntrack** records the translation, so return packets are un-NAT'd and look as if they came from the ClusterIP. The packet is then routed to the pod, either through the local veth or through the CNI overlay or route to another node. The random pick works like a slip drawn from a hat with adjusted odds. You can check those odds on a live node, as the next part shows.

Costs grow with the cluster. The rule count grows with Services times endpoints. Matching `KUBE-SERVICES` is a linear walk down a chain, which is O(n), although hash-based jumps help in some cases since Kubernetes 1.2x. Every sync rewrites the whole ruleset with `iptables-restore`. That takes the xtables lock, and it can take seconds and a lot of CPU for tens of thousands of rules. Balancing is random and happens per new connection. Established flows stay on their backend through conntrack. There is no endpoint health checking beyond readiness. Per-packet cost stays small, but rule update latency grows large at scale. That is the cost operators notice first.

#### Reading the KUBE-SVC chains on a node

The chains are easier to understand when you read them on a real node. Pick the ClusterIP from `kubectl get svc vllm -n serving`, then follow the jumps. The commands below are a walk-through. Your hash names and IPs will differ.

```bash
sudo iptables -t nat -L KUBE-SERVICES -n | grep 10.96.45.12
# KUBE-SVC-ABCDEF38XLLW2UVL  tcp  --  0.0.0.0/0  10.96.45.12  /* serving/vllm:http cluster IP */ tcp dpt:80
sudo iptables -t nat -L KUBE-SVC-ABCDEF38XLLW2UVL -n
# KUBE-SEP-AAAA... all  --  0.0.0.0/0  0.0.0.0/0  statistic mode random probability 0.33333
# KUBE-SEP-BBBB... all  --  0.0.0.0/0  0.0.0.0/0  statistic mode random probability 0.50000
# KUBE-SEP-CCCC... all  --  0.0.0.0/0  0.0.0.0/0
sudo iptables -t nat -L KUBE-SEP-AAAA... -n
# DNAT  tcp  --  0.0.0.0/0  0.0.0.0/0  tcp to:10.244.2.9:8000
```

Read the chain from top to bottom. The first step is `KUBE-SERVICES`, which matches the ClusterIP and port. The second step is `KUBE-SVC-*`, which holds one rule per backend. Each rule has a random probability that spreads new connections across the pods. The third step is `KUBE-SEP-*`, which holds one endpoint. It contains a `DNAT` rule to the pod IP and the target port. The comment that kube-proxy adds, such as `serving/vllm:http`, tells you which Service owns the chain. If a Service is missing from `KUBE-SERVICES`, the rules were never written, so check kube-proxy's logs. If the `KUBE-SVC-*` chain has no `KUBE-SEP-*` jumps, the endpoints are empty.

#### Why iptables struggles at scale

Rules are a list. A new connection's first packet walks the list until one rule matches. In the worst case it walks the whole list, so the cost grows linearly with the number of Services (O(n)). Updates are the bigger problem. iptables is not incremental, so kube-proxy writes the entire table for every update. On a large cluster that can take minutes, which risks stale endpoints. It holds `/run/xtables.lock` the whole time and competes with CNI plug-ins that also change rules. Community tests suggest no noticeable slowdown until tens of thousands of Services. Beyond that, consider IPVS.

#### IPVS mode

IPVS (IP Virtual Server) is an L4 load balancer inside netfilter. It uses hash tables. kube-proxy creates a virtual server for each ClusterIP:port on a dummy interface named `kube-ipvs0`. Each endpoint is a real server. A scheduler picks among the real servers. The schedulers are `rr`, `lc`, `sh`, `dh`, `sed` and `nq`, selected with `ipvs.scheduler`. Matching uses `ipset` sets (`KUBE-CLUSTER-IP` and `KUBE-NODE-PORT-TCP`) plus a few iptables rules for masquerade. iptables reads rules one line at a time. IPVS jumps straight to the entry for an address.

Lookups are O(1), and updates are incremental. You add or remove one real server without a full rewrite. IPVS also offers more schedulers, connection tracking and graceful termination (weight 0). It needs the `ip_vs*` kernel modules and `ipset`. You inspect it with `ipvsadm`. With MetalLB in L2 mode, `strictARP: true` is required. There are caveats. IPVS still uses conntrack and iptables for SNAT and policy. It has had historical bugs. Upstream is moving away from IPVS toward nftables. Some CNIs and NetworkPolicy implementations assume iptables.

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

An external client connects to `<nodeIP>:30080` on any node. The traffic passes `KUBE-NODEPORTS` and the Service chains. DNAT picks a pod, which may be on another node. Under the `Cluster` policy, **SNAT** masquerades the source as the node's IP, so replies return through the node that received the request. The costs are an extra hop, a lost source IP (pods see the node IP) and uneven load.

#### `externalTrafficPolicy`

Think of a taxi stand. With `Cluster`, any taxi in the city can take the fare. With `Local`, only the taxis at that stand can.

- **`Cluster`** (default): any node may forward to any pod. Load spreads across all pods, but the client IP is lost and a hop is added.
- **`Local`:** only endpoints on the receiving node are used. There is no SNAT, so the client IP is kept, and there is no extra hop. A node with no local endpoint fails the load balancer's health check. A `healthCheckNodePort` is allocated, and the load balancer must use it, so the node drops out. The risks are uneven load with uneven endpoints. For example, with 3 pods across 10 nodes, the 7 empty nodes take nothing and the 3 nodes carry everything. Another risk is dropped connections during rolling updates if the load balancer's health check lags. Use `Local` with topology spread and `maxSurge`, or with cloud load balancers that route directly to pods (NEG or IP target mode). Spread the pods first.

**`internalTrafficPolicy: Local`** does the same for in-cluster clients, such as node-local DNS caches or per-node daemon Services.

#### LoadBalancer implementations

In the cloud (AWS NLB or ALB, GCP LB, Azure LB), the cloud-controller-manager creates the load balancer, plus node ports or direct pod targets. By default a cloud `LoadBalancer` Service is public and internet-facing. To keep it inside a private VPC or VNet, add the provider's internal annotation (see *Kubernetes: Up and Running* for the wider context):

- **GCP (GKE)**: `cloud.google.com/load-balancer-type: "Internal"`
- **AWS (EKS)**: `service.beta.kubernetes.io/aws-load-balancer-internal: "true"`
- **Azure (AKS)**: `service.beta.kubernetes.io/azure-load-balancer-internal: "true"`
- **Alibaba Cloud**: `service.beta.kubernetes.io/alibaba-cloud-loadbalancer-address-type: "intranet"`

Bare-metal and GPU clouds use **MetalLB** (L2 ARP/NDP or BGP), **kube-vip**, **Cilium LB IPAM with its BGP control plane**, **Calico BGP** or hardware load balancers. For inference gateways, put an L7 ingress or the Gateway API in front of the Services. Keep L4 for raw TCP, such as SSH bastions, databases, or gRPC with specific needs. An L4 balancer sees only connections. An L7 gateway can read each request.

#### Session affinity and long-lived connections

`sessionAffinity: ClientIP` pins a client IP to one backend for `timeoutSeconds`, which defaults to 10800. It uses the iptables `recent` module or IPVS persistence. It breaks behind NAT, where many clients share one IP.

L4 balancing works per connection. HTTP/2 and gRPC multiplex many requests over one connection, so all of a client's requests hit one pod. That is the well-known uneven gRPC load problem, and it is severe for inference gateways. The fixes are a headless Service with client-side balancing (gRPC `round_robin` or xDS), L7 proxies (Envoy, Istio, Linkerd or an ingress), a server-side `MAX_CONNECTION_AGE`, or a service mesh.

#### Source IP and hairpin

Pod-to-own-Service traffic is called hairpin. It needs `KUBE-MARK-MASQ` so that the endpoint selection works. Bridge CNIs also need the bridge `hairpin_mode` setting or a promiscuous setup. Pod-to-Service traffic normally keeps the client pod IP as the source, with no SNAT inside the cluster, in iptables and IPVS modes. Traffic that leaves the cluster is SNAT'd by the CNI or by a NAT gateway. The hairpin question in the checkpoints below covers the rule.

### 5. conntrack: the hidden state

On a busy ingress node, connections fail at random while the Service, the pods and the logs look normal. The cause is a node table that has filled up. That table is conntrack. Every NAT'd Service connection uses an entry. In overlay setups, there is often one more entry on the reverse path at the destination node. `net.netfilter.nf_conntrack_max` sets the maximum size. The default scales with memory. The table also has hash buckets and per-state timeouts. A full table turns new connections away even when there is free capacity. TCP established connections default to 5 days. kube-proxy sets `tcpEstablishedTimeout` to 24 hours and `tcpCloseWaitTimeout` to 1 hour.

When the table fills, `dmesg` shows `nf_conntrack: table full, dropping packet`. The symptoms are random failures on ingress gateways, on NAT'd egress and during DNS storms. The fixes are to raise `nf_conntrack_max` and the bucket count, to reduce the lifetimes, to avoid per-request connections, to use NodeLocal DNSCache, to use an eBPF datapath, or to set `NOTRACK` for UDP DNS with NodeLocal. Monitor the utilisation and alert when it nears full.

An entry maps the pre-NAT protocol, source IP, source port, destination IP and destination port onto the post-NAT values. Later packets get the same translation, and responses are un-NAT'd before they return to the source pod.

UDP entries can go stale. When a UDP backend pod (DNS or syslog) is deleted, conntrack may keep sending to the old IP until the timeout. kube-proxy deletes stale UDP entries when endpoints change, but bugs and races have happened. Check with `conntrack -L -p udp | grep <svc>`.

Races can add 1 or 5 second DNS delays. Parallel A and AAAA lookups that share a UDP source port race the DNAT insertion. This is a kernel conntrack race. One reply is lost, so the client waits. Mitigate it with `single-request-reopen`, TCP or NodeLocal DNS. Newer kernels include fixes. Asymmetric routing and unexpected SNAT can also break stateful firewalls.

```bash
sysctl net.netfilter.nf_conntrack_max net.netfilter.nf_conntrack_count
conntrack -S | head                       # per-CPU stats: drops, insert_failed, search_restart
conntrack -L | wc -l
conntrack -L -d 10.96.12.34 | head        # entries for a ClusterIP
cat /proc/net/stat/nf_conntrack | head -3
dmesg -T | grep -i conntrack
```

### 6. Debugging Services

Work through the layers in order: **resolve, then endpoints, then rules, then datapath, then backend**. Each layer depends on the one before. If the Service has no ready endpoints, the packets are a dead end.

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

Start from the symptom, not from the component. A connection refused points at endpoints. A timeout from only some nodes points at those nodes, or at the network between them.

| Symptom | Likely cause | Check |
|---|---|---|
| `connection refused` immediately | No ready endpoints (iptables REJECT) or app not listening on targetPort | EndpointSlices, `ss -ltn` in pod |
| Timeout from some nodes only | CNI/overlay issue, NetworkPolicy, kube-proxy not running there, `br_netfilter` off | kube-proxy pod on that node, `sysctl net.bridge.bridge-nf-call-iptables`, route tables |
| Works via PodIP, not ClusterIP | kube-proxy rules missing/stale, conntrack, wrong targetPort | `iptables-save \| grep`, kube-proxy logs, `kubectl get endpointslices` |
| Works inside cluster, not via NodePort/LB | Firewall/security group, `externalTrafficPolicy: Local` with no local pod, LB health check | `healthCheckNodePort`, cloud LB status |
| Client IP is node IP | `externalTrafficPolicy: Cluster` SNAT | Use `Local` or LB with proxy protocol/XFF |
| Sporadic 1-5 s delays on DNS | conntrack UDP race | NodeLocal DNS, single-request-reopen, kernel update |
| Resets during rollouts | Endpoint removal race, no preStop, readiness too eager | Termination practices (`preStop` sleep, graceful shutdown) |
| Uneven load on gRPC | L4 balancing of long-lived connections | headless + client LB, L7 proxy |
| kube-proxy high CPU / slow updates | iptables mode with huge rule count | IPVS/nftables/eBPF, reduce Services, tune `minSyncPeriod` |
| `Service has no endpoints` for a StatefulSet headless | pods not ready, `publishNotReadyAddresses` needed | Readiness |
| NodePort unreachable on some interfaces | `nodePortAddresses` restrictions | kube-proxy config |

kube-proxy exposes metrics. `kubeproxy_sync_proxy_rules_duration_seconds` and `kubeproxy_sync_proxy_rules_last_timestamp_seconds` show the sync time and the last run. `kubeproxy_network_programming_duration_seconds` shows the time from an endpoint change to kernel programming. `kubeproxy_sync_proxy_rules_iptables_total` shows the rule count. Alert if programming latency goes above a few seconds or if syncs stall.

### Common mistakes

Most Service outages come right after a change. A rollout finishes, the pods look healthy, and the Service returns nothing.

- **Selectors and ports:** a selector that does not match the pod labels, or that matches another Deployment's pods. Also a wrong `targetPort`, or named ports that do not match. Check these first. The clues are `Endpoints: <none>` (selector), refused connections with healthy-looking endpoints (`targetPort`), and an unexpected client IP (traffic policy).
- Expecting round-robin. iptables mode picks randomly per new connection, and long-lived connections stay where they are. Expecting a ClusterIP to answer ping, when ICMP is usually not handled.
- Setting `externalTrafficPolicy: Local` without topology spread or load balancer health checks.
- Running iptables-mode kube-proxy with tens of thousands of Services while ignoring sync latency. Ignoring conntrack limits on ingress or gateway nodes. Running UDP DNS storms without NodeLocal DNS.
- Treating `ExternalName` as a proxy. Using `externalIPs`, or exposing NodePort ranges to the public internet.
- Using L4 balancing for HTTP/2 or gRPC inference traffic and then expecting even load.
- Forgetting that NetworkPolicy and host firewalls affect node-to-pod probes and Service traffic.

### Interview angles

Trace what happens in the kernel. Do not just name the components.

- "How does a ClusterIP work? There's no process. Explain what happens to a packet."
- "iptables vs IPVS vs nftables vs eBPF kube-proxy: trade-offs and scale limits."
- "What is an EndpointSlice, and why did it replace Endpoints?"
- "Explain `externalTrafficPolicy: Local` vs `Cluster`."
- "A Service works from some pods but not others. How do you debug it?"
- "Why does gRPC load balance badly through a Service? What are the fixes?"
- "What breaks when conntrack fills up? How do you size and monitor it?"
- "How would you expose an inference gateway on bare metal?" (MetalLB or BGP, ingress or Gateway, traffic policy)

### How it fails

In simple words, these are the Service failures that show up most often. Each item gives the symptom, the likely cause and the first check.

1. **Connection refused straight away.** There are no ready endpoints, so the iptables rule rejects the connection. Or the app does not listen on the `targetPort`. Check the EndpointSlices, then `ss -ltn` inside the pod.
2. **`Endpoints: <none>` in `kubectl describe svc`.** The selector does not match any pod labels, or the pods are not Ready. Compare the selector with `kubectl get pods --show-labels`. A full case is in the console section.
3. **Works by pod IP but not by ClusterIP.** The kube-proxy rules are missing or stale. Check `iptables-save | grep KUBE-SVC`, or `ipvsadm -Ln`, and read the kube-proxy logs.
4. **Timeouts from some nodes only.** kube-proxy is not running on those nodes, or the CNI path between nodes is broken. Check the kube-proxy pod on that node and the routes to the other nodes.
5. **NodePort works on one node but not another.** With `externalTrafficPolicy: Local`, the node has no local pod. Check the `healthCheckNodePort` and the cloud load balancer status.
6. **The client IP shows as the node IP.** The `Cluster` policy is doing SNAT. Use `Local`, or a load balancer that sends the client IP through proxy protocol or `X-Forwarded-For`.
7. **Connections reset during a rollout.** Pods are removed from the endpoints too late, or there is no `preStop` sleep, or readiness is too eager.
8. **kube-proxy uses a lot of CPU, and rule updates are slow.** iptables mode is running with a huge rule count. Check the sync duration metric, then consider IPVS, nftables or eBPF.
9. **Random 1 to 5 second DNS delays.** This is usually the conntrack UDP race. Check the DNS part of this chapter for the fixes.

### Checkpoint questions (20)

<details>
<summary>1. Why is NO process listening on a Service's `ClusterIP` when you run `ss -tulpn` on a node?</summary>

A `ClusterIP` is a **purely virtual IP** from `--service-cluster-ip-range` (`10.96.0.0/12`). No socket or daemon binds to it. The exception is IPVS mode, where the VIP is bound to the dummy `kube-ipvs0` interface so the kernel treats it as local. When a pod sends to `<ClusterIP>:<port>`, the node's datapath (`netfilter` `iptables`/`nftables` or IPVS rules from `kube-proxy`, or an `eBPF` `cgroup/connect4` program in Cilium) rewrites the destination (`DNAT`) to a healthy `<PodIP>:<targetPort>`.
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
- **Rule 1:** 1/4 = **0.25** matches 25% of traffic. 75% continues.
- **Rule 2:** 1/3 = **0.33333** of the remaining 75% = 25% of total. 50% continues.
- **Rule 3:** 1/2 = **0.50** of the remaining 50% = 25% of total. 25% continues.
- **Rule 4:** unconditional (**1.0**), taking the last 25%.

In general rule i (from 0) uses **`--probability 1 / (N - i)`**.
</details>

<details>
<summary>5. Why does `iptables`-mode `kube-proxy` degrade beyond about 5,000 Services or 25,000 endpoints?</summary>

Two bottlenecks. First, every new connection's packet walks the `KUBE-SERVICES` chain (linear O(S) evaluation). Second, on every endpoint change `kube-proxy` serializes the **entire** NAT table (tens of thousands of lines) and runs `iptables-restore`. That takes the global `xtables` lock and can take seconds and 100% of a core per sync.
</details>

<details>
<summary>6. How does `IPVS`-mode `kube-proxy` work, and what are its six schedulers?</summary>

It creates a dummy interface **`kube-ipvs0`** and binds every `ClusterIP` to it. It keeps ClusterIP and NodePort sets in kernel **`ipset` hash tables** (O(1) lookup). It creates one IPVS **Virtual Server** per Service port with one **Real Server** per healthy pod IP, so pods are added or removed without rewriting the ruleset.

Schedulers (`--ipvs-scheduler`): **`rr`** (Round-Robin, default), **`lc`** (Least Connection), **`dh`** (Destination Hashing), **`sh`** (Source Hashing), **`sed`** (Shortest Expected Delay), **`nq`** (Never Queue).
</details>

<details>
<summary>7. How does `nftables`-mode `kube-proxy` improve on `iptables` and `IPVS`?</summary>

It creates one dedicated kernel table (`table ip kube-proxy`) using `nftables` verdict maps (`vmap`) keyed by `(protocol . daddr . dport)`. Lookup is an O(1) hash or map. Updates are incremental transactions that touch only the changed Service's entries. It needs no `ip_vs` modules and no `kube-ipvs0` interface, and it never contends for the legacy `xtables` lock with CNI or firewall tools.
</details>

<details>
<summary>8. How does Cilium's eBPF `kube-proxy` replacement (`Socket-LB`) eliminate packet-level `DNAT` and `conntrack` for in-cluster traffic?</summary>

It attaches an eBPF program to the **`cgroup/connect4`** socket hook (and `sendmsg4`). When the app calls `connect(fd, ClusterIP:80)`, the hook rewrites the destination `sockaddr_in` in memory to `<PodIP>:8000` before the first SYN is created. Every packet on the wire already carries the real address, so there is no packet DNAT, no reverse NAT and no Service `conntrack` overhead.
</details>

<details>
<summary>9. What is `conntrack`'s role in an `iptables` Service connection, and what breaks without it?</summary>

Pod A (`10.244.1.5:54321`) connects to ClusterIP `10.96.0.100:80`. `PREROUTING` DNATs to pod B `10.244.2.9:8000`. Pod B replies from `10.244.2.9:8000`. If that reached pod A unchanged, A's stack would `RST` it, since A opened a socket to `10.96.0.100:80`.

`nf_conntrack` records the 5-tuple mapping (pre-NAT `10.244.1.5:54321 -> 10.96.0.100:80` matches post-NAT `10.244.1.5:54321 -> 10.244.2.9:8000`) and un-NATs the return packet back to source `10.96.0.100:80`. Later packets in the flow skip `KUBE-SERVICES` and follow the cached entry.
</details>

<details>
<summary>10. What is "hairpin traffic" (`KUBE-MARK-MASQ`), and why does a Pod talking to its own Service hang without it?</summary>

Pod A (`10.244.1.5`) connects to its own Service and `kube-proxy` picks A itself (`10.244.1.5:8000`). After `DNAT`, the source and destination are both `10.244.1.5`. A's kernel sees a local source and delivers the `SYN-ACK` internally over `lo`. It never sends it out `eth0`, so host `conntrack` never un-NATs it to `10.96.0.100`, and the connection hangs.

Fix: the `KUBE-SEP-*` rule `-s 10.244.1.5 -j KUBE-MARK-MASQ` marks hairpin packets (`0x4000`) for `MASQUERADE` (SNAT to the node or bridge IP) in `POSTROUTING`. With bridge `hairpin_mode = 1`, the reply goes back out `eth0` through host `conntrack`.
</details>

<details>
<summary>11. Compare `externalTrafficPolicy: Cluster` vs `Local` on a `NodePort` or `LoadBalancer` Service.</summary>

- **`Cluster` (default):** the receiving node balances across **all Ready endpoints in the cluster**, including other nodes. It performs **SNAT (`MASQUERADE`)** so the return comes back through the node holding the conntrack entry. The client's source IP is replaced by the node IP, and a cross-node hop is added.
- **`Local`:** only endpoints on the same node are used. There is no SNAT, so the true client IP is preserved, and there is no extra hop. A node with no local endpoints returns HTTP `503` on the auto-allocated **`healthCheckNodePort`**, so the cloud LB stops sending to it.
</details>

<details>
<summary>12. Why does a gRPC/HTTP/2 client sending 10,000 requests through a `ClusterIP` Service hit a single `vllm` Pod, and what are the fixes?</summary>

`ClusterIP` balancing (`iptables`, `IPVS`, `nftables`, eBPF `connect4`) is **Layer 4, per TCP connection**. The backend is chosen once at `SYN`/`connect()`, and all later packets follow the established socket or conntrack mapping. gRPC and HTTP/2 multiplex thousands of RPCs over one long-lived connection, so all 10,000 land on one pod while the other N-1 GPU pods sit idle.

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

Create a `Service` without `spec.selector`. The controller does not fill in endpoints. Create a matching **`EndpointSlice`** (or an `Endpoints` object with exactly the Service's `metadata.name`) listing the external IPs and ports. Pods then reach `external-db.default.svc.cluster.local` through normal `ClusterIP` DNAT. You can later move the backend between external IPs and in-cluster pods without changing application configs.
</details>

<details>
<summary>15. How does MetalLB provide `type: LoadBalancer` on bare-metal GPU clusters in Layer 2 vs BGP mode?</summary>

A cluster-wide `controller` assigns VIPs from an `IPAddressPool`. A per-node `speaker` DaemonSet announces them.
- **Layer 2 (`L2Advertisement`):** one elected `speaker` claims the external IP and answers **ARP (IPv4) / NDP (IPv6)** on the LAN. No router config is needed. But all ingress for the VIP enters through one node (a bandwidth bottleneck), and failover takes a few seconds of gratuitous ARP.
- **BGP (`BGPAdvertisement`):** each `speaker` (or each node with local endpoints under `externalTrafficPolicy: Local`) peers over **BGP (TCP 179)** with the top-of-rack switches and advertises a `/32` host route. That gives true **ECMP multi-node load balancing**.
</details>

<details>
<summary>16. Why enable `ipvs.strictARP: true` with IPVS mode and MetalLB Layer 2?</summary>

In IPVS mode `kube-proxy` binds every Service IP, including `LoadBalancer` VIPs, to `kube-ipvs0` on every node. With the Linux default `arp_ignore = 0`, every node answers ARP for the MetalLB VIP. That pulls traffic away from the elected L2 speaker. `strictARP: true` sets `net.ipv4.conf.all.arp_ignore = 1` and `arp_announce = 2`, so nodes answer ARP only for IPs on the physical ingress interface.
</details>

<details>
<summary>17. What are the two drawbacks of relying on `<SVC>_SERVICE_HOST` environment variables instead of CoreDNS?</summary>

1. **Creation order:** the kubelet injects variables only for Services that exist when the pod starts.
2. **Variable explosion:** thousands of Services mean many variables per pod. That slows startup and can exceed the kernel `execve` argument and environment limit (`Argument list too long`), which crashes pod startup. Set **`enableServiceLinks: false`**.
</details>

<details>
<summary>18. What is `publishNotReadyAddresses: true` on a Headless Service, and why do StatefulSets and distributed training need it?</summary>

Normally an IP enters an `EndpointSlice`, and CoreDNS returns A/AAAA for `pod-0.svc.ns.svc.cluster.local`, only after the pod passes readiness. Clustered databases (`etcd`, Raft, ZooKeeper) and multi-node PyTorch or MPI jobs need peers to find each other by DNS hostname during initialization, before any pod can become Ready. `publishNotReadyAddresses: true` makes the controller and CoreDNS publish records immediately, even with `ready: false`.
</details>

<details>
<summary>19. How does Topology-Aware Routing (`trafficDistribution: PreferClose`) reduce cross-zone latency and egress cost?</summary>

With `PreferClose` (or `service.kubernetes.io/topology-mode: Auto`), the `EndpointSlice` controller fills `hints.forZones` per endpoint from the node's `topology.kubernetes.io/zone`. `kube-proxy` or Cilium on a node in `us-central1-a` filters to endpoints hinted for that zone. That keeps inference and storage traffic in the local zone. If a zone has no healthy endpoints, routing falls back to the whole cluster.
</details>

<details>
<summary>20. Which Prometheus metric measures latency from an endpoint becoming Ready to `kube-proxy` finishing kernel programming?</summary>

**`kubeproxy_network_programming_duration_seconds`**, a histogram from when the Pod or EndpointSlice change was recorded in the API to when `kube-proxy` finished its `iptables-restore`, `ipvs` or `nft` sync. It pairs with **`kubeproxy_sync_proxy_rules_duration_seconds`**, the local kernel rule sync duration.
</details>
## 5.11 DNS and service discovery with CoreDNS

### Basics before you start

In simple words, DNS turns a name into an address. Your laptop does it when you open a website, and pods do it when they call a Service by name. Some words come up again and again in this part.

- **DNS record.** One answer stored for a name. An A record holds an IPv4 address. An AAAA record holds an IPv6 address. An SRV record holds a host and a port. A CNAME record points one name at another name. A PTR record maps an address back to a name.
- **Resolver.** The client-side part that asks DNS questions. Inside a pod, it is the C library, such as glibc, that reads `/etc/resolv.conf`.
- **CoreDNS.** The DNS server that runs inside the cluster. It answers names for Services and pods, and it forwards every other name to an upstream resolver.
- **Search domain.** A suffix the resolver adds to a short name. With the search domain `serving.svc.cluster.local`, the short name `vllm` becomes `vllm.serving.svc.cluster.local`.
- **ndots.** A number that tells the resolver when to try the search domains first. A name with fewer dots than `ndots` gets the search domains first.
- **FQDN (fully qualified domain name).** A complete name that ends with a dot, such as `api.example.com.`. It skips the search domains.
- **NXDOMAIN and SERVFAIL.** NXDOMAIN means the name does not exist. SERVFAIL means the server failed to answer.
- **TTL.** How many seconds a client may reuse an answer before it asks again.

A tiny example: a pod calls `http://vllm`. Its resolver tries `vllm.serving.svc.cluster.local` first, because the search list adds the namespace. CoreDNS answers with the ClusterIP of the `vllm` Service. The pod then connects to that IP.

### 1. Records Kubernetes creates

Applications ask for names such as `alpaca-prod`. DNS names follow the pattern `<name>.<namespace>.svc.<cluster-domain>`, and the cluster domain defaults to `cluster.local`. The DNS server is **CoreDNS**, which has been the default since Kubernetes 1.13. It runs as a Deployment named `coredns` in `kube-system`, behind a Service named `kube-dns`. That Service usually has the ClusterIP `10.96.0.10`. The old name was kept on purpose, so older clients keep working. CoreDNS watches the API for Services, EndpointSlices, Namespaces and, optionally, Pods. It answers as the authority for the cluster domain.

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

Short names work through the pod's search path. From namespace `ns`, the name `svc` resolves through `svc.ns.svc.cluster.local`. The name `svc.other-ns` resolves through `svc.cluster.local`. For cross-namespace access, use at least `svc.ns`, or the full name. Writing the namespace into every cross-namespace reference makes the configs easier to read.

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

Read the parts of `alpaca-prod.default.svc.cluster.local.` from left to right. `alpaca-prod` is the Service. `default` is the namespace. `svc` says the object is a Service, which leaves room for other object types. `cluster.local.` is the cluster base domain. Administrators can change it to keep names unique across clusters. Inside your own namespace the short name is enough. Across namespaces, use `alpaca-prod.default` or the full name.

### 2. Resolver behaviour inside pods

A pod that looks up `api.example.com` can send eight or more queries before it gets an answer. The kubelet writes `/etc/resolv.conf` according to the pod's `dnsPolicy`:

| `dnsPolicy` | Result |
|---|---|
| `ClusterFirst` (default) | `nameserver <kube-dns ClusterIP>`, search domains `<ns>.svc.<domain> svc.<domain> <domain>` plus the node's, and `options ndots:5`. Non-cluster names are forwarded upstream by CoreDNS |
| `Default` | Inherit the node's resolver config. **Not** the default policy, despite the name |
| `ClusterFirstWithHostNet` | For `hostNetwork: true` pods that still want cluster DNS |
| `None` | Use only `dnsConfig` (custom nameservers, searches, options) |

A typical `resolv.conf` inside a pod in namespace `ml` looks like this:

```
nameserver 10.96.0.10
search ml.svc.cluster.local svc.cluster.local cluster.local
options ndots:5
```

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

`dnsConfig` adds tuning on top of the policy. The pod stays on the cluster resolver.

#### The ndots:5 problem

`ndots:5` means that a name with fewer than 5 dots is tried with the search domains first. Look up `api.example.com`, which has 2 dots, from namespace `ml`. Each name gets an A query and an AAAA query:

1. `api.example.com.ml.svc.cluster.local` returns NXDOMAIN.
2. `api.example.com.svc.cluster.local` returns NXDOMAIN.
3. `api.example.com.cluster.local` returns NXDOMAIN.
4. `api.example.com.<node-search>` returns NXDOMAIN, once for each node search domain.
5. `api.example.com.` returns the answer.

That is 8 or more queries for one hostname. For workloads that call external services often, such as dataset or API calls, this multiplies CoreDNS load and latency. Every failed lookup shows up as NXDOMAIN in the logs.

Ways to cut it down:

- Use **fully qualified names with a trailing dot** (`api.example.com.`) for external endpoints. The dot skips the search list. This is the first change to make.
- Lower `ndots` to 2 with `dnsConfig` for pods that mostly call external names. `api.example.com` is then tried as an absolute name first. One-dot in-cluster names such as `svc.ns` still use the search path, and zero-dot names such as `svc` always do.
- CoreDNS `autopath` completes the search path on the server side. It needs pod mode `verified` and adds load on the API server.
- Run NodeLocal DNSCache, so repeated NXDOMAINs are cached on each node.
- Avoid Alpine (musl) for name-heavy work. Older musl resolvers query all nameservers in parallel, and they have `ndots` and TCP fallback quirks.

glibc sends the A and AAAA queries in parallel from the same socket. That causes the conntrack race described below. The options `single-request` and `single-request-reopen` serialize the two queries. The reopen variant also reopens the socket, at some latency cost. The option `use-vc` forces TCP.

### 3. CoreDNS architecture

A pod's query goes from its resolver, which appends the search domains, to the node-local cache if one exists. On a cache miss, the query goes to CoreDNS. The `kubernetes` plugin answers cluster names from its copy of the API data. Anything else goes to the `forward` plugin and then to the upstream resolver.

CoreDNS is a chain of plugins configured in the Corefile, which lives in the ConfigMap `kube-system/coredns`. The plugin order is fixed when the binary is compiled. It does not follow the order of the lines in the file.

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

`.:53` answers every zone on port 53. `fallthrough` lets the `kubernetes` plugin hand a query to the next plugin when it has no record. This is used here for reverse lookups.

| Plugin | Function |
|---|---|
| `errors` | Log errors |
| `health` / `ready` | Liveness (`:8080/health`, `lameduck` drains) and readiness (`:8181/ready`) |
| `kubernetes` | Answers for the cluster domain from API objects. Options: `pods disabled`, `insecure` or `verified`, `ttl`, `fallthrough` |
| `forward` | Send non-cluster queries upstream (node resolv.conf or an explicit list). Policies `random`, `round_robin` and `sequential`. TLS and DoT |
| `cache` | Cache positive and negative responses (`cache 30`) and prefetch |
| `loop` | Detect forwarding loops. CoreDNS crashes with "Loop detected" when the node resolv.conf points to 127.0.0.53 (systemd-resolved). Set the kubelet `resolvConf` to `/run/systemd/resolve/resolv.conf` |
| `reload` | Reload automatically when the Corefile changes |
| `loadbalance` | Randomise the order of A records |
| `prometheus` | Metrics |
| `rewrite` / `hosts` / `template` | Rewrite names, serve a hosts file, synthesize records by regex |
| `autopath` | Server-side search path completion |
| `log` | Query logging (verbose, for debugging only) |

### 4. Scaling and hardening

The first DNS outage many teams see happens when a big job starts. Thousands of pods look up names at once. CoreDNS, sized for normal traffic, falls behind. Plan that load before the job starts.

#### NodeLocal DNSCache

`node-local-dns` runs a caching CoreDNS as a `DaemonSet` on every node. It listens on the link-local address `169.254.20.10`, and optionally on the kube-dns ClusterIP, through a dummy interface and NOTRACK iptables rules. Pods query the local cache with no DNAT, no conntrack entry and no cross-node hop. Misses go over **TCP** to the upstream `kube-dns`. That avoids the UDP conntrack race, and negative caching damps NXDOMAIN storms.

To install it, take the manifest from the Kubernetes repository that matches your version. Set `__PILLAR__LOCAL__DNS__`, `__PILLAR__DNS__SERVER__` and `__PILLAR__DNS__DOMAIN__`. Then point the kubelet `clusterDNS` at the link-local IP, or leave it and use the dummy-interface binding in iptables mode.

If a node's cache fails, that node's pods lose DNS until the cache restarts. Run it as a critical DaemonSet with `maxUnavailable: 10%` and readiness checks. Decide the fallback to cluster DNS before the rollout. With Cilium, use its DNS proxy or `localRedirectPolicy`.

#### The conntrack/UDP race and 5-second delays

The symptom is a lookup that takes exactly 5 seconds, which is the default resolver timeout, or an intermittent `EAI_AGAIN`. glibc sends the A and AAAA queries from the same UDP socket at the same time. Both packets reach netfilter conntrack together. The DNAT that kube-proxy applies to reach the kube-dns ClusterIP races on entry insertion. One packet is dropped, so the resolver waits, times out and retries.

Each fix removes one ingredient. NodeLocal DNSCache removes the DNAT. `single-request-reopen` separates the two queries. DNS over TCP avoids the race. Kernels with the later patches mostly fix it. An eBPF kube-proxy replacement avoids conntrack for socket load balancing. App-side pooling and caching reduce the number of simultaneous lookups. For exact 5-second delays, check the conntrack counters before you change the application.

#### Other hardening and operations

- Keep CoreDNS and the Corefile in GitOps, and test changes in staging. Check version skew against the Kubernetes release.
- Each default-deny namespace needs a NetworkPolicy that allows DNS egress (UDP and TCP 53) to `kube-dns` and to the node-local IP. See the NetworkPolicy part below. Without it, no pod in that namespace can resolve names.
- Limit abusive clients with pod quotas and per-pod QPS alerts. Per-client metrics need query logging.
- Watch for DNS exfiltration and tunnelling with anomaly logging. Do not expose CoreDNS outside the cluster.
- TTL: the `kubernetes` plugin uses `ttl 30`. Some distributions use 5 seconds. A short TTL plus a cache keeps endpoints fresh. A long TTL delays failover for headless discovery.
- Dual-stack: AAAA lookups for Services without IPv6 return NODATA but still cost a query. Serialise them with `single-request`, or use address-family hints.

### 5. Debugging method

Work through these steps in order, and stop at the first fault. Each step rules out one layer, moving from the client toward the server, then to the network and the kernel.

1. **Is it DNS at all?** From the failing pod, run `getent hosts svc.ns` and `dig`. If `curl` works by IP but the name fails, the problem is DNS.
2. **Which resolver?** Run `cat /etc/resolv.conf`. The nameserver should match `kube-dns` or the node-local cache. Note `ndots`, the search list and `dnsPolicy`.
3. **Is CoreDNS healthy?** The pods should be Running and Ready, the endpoints should be present, and the logs should show no `loop`, `SERVFAIL` or forward errors. Query a CoreDNS pod IP directly: `dig @<coredns-pod-ip> kubernetes.default.svc.cluster.local`.
4. **Compare the paths.** Going through the ClusterIP tests kube-proxy and the CNI. Going through the pod IP tests CoreDNS alone. Going through the node-local cache tests that layer.
5. **Check the upstream.** CoreDNS can be healthy and still fail on external names. Run `dig @<upstream> example.com` from the CoreDNS pod or the node. Check the `forward` health, the firewall or security group for UDP and TCP 53, and the node's `resolv.conf`.
6. **Do the records exist?** An empty headless Service returns no A records. Check the selectors and endpoints, the namespace spelling, `fallthrough` and the `pods` mode.
7. **Capture packets.** Run `tcpdump -ni any port 53` on the node or in the pod's network namespace. Look for unanswered queries, 5-second retransmits, and truncated UDP responses (the TC bit) that fall back to TCP. Blocked TCP port 53 breaks large responses.
8. **Measure timing.** Use `dig +stats`, `time getent hosts`, and `strace -T` on the client. On the server side, use the CoreDNS request duration histogram.
9. **Compare search paths.** Run `dig name.` (absolute) and `dig name` (search list). Count the NXDOMAINs.
10. **Check conntrack.** Run `conntrack -S` and `conntrack -L -p udp --dport 53 | wc -l`. Look at `insert_failed`, and note the kernel version.

#### DNS checks with a netshoot or busybox pod

A debug pod is the quickest way to run these checks from inside the failing namespace. The netshoot image has most network tools, including `dig`, `nslookup`, `tcpdump` and `curl`. Start it, run the checks, and let it delete itself:

```bash
kubectl -n ml run dnsdebug --rm -it --image=nicolaka/netshoot --restart=Never -- bash
  cat /etc/resolv.conf
  dig +short minio.storage.svc.cluster.local
  dig +short minio.storage.svc.cluster.local @10.96.0.10      # the kube-dns ClusterIP
  dig +short minio.storage.svc.cluster.local @<coredns-pod-ip> # one CoreDNS pod, bypassing the ClusterIP
  dig +short api.example.com.                                   # trailing dot: absolute name
  dig +stats api.example.com                                    # query time and server used
```

A busybox pod is smaller and starts faster. Its `nslookup` is simple, but its resolver behaviour is older, so treat its answers with care:

```bash
kubectl -n ml run -it --rm dnstest --image=busybox:1.36 --restart=Never -- nslookup minio.storage.svc.cluster.local
kubectl -n ml run -it --rm dnstest --image=busybox:1.36 --restart=Never -- cat /etc/resolv.conf
```

Run the same query from two pods in two namespaces. If only one works, the search path or the namespace of the name is the cause. If both fail with the same error, look at CoreDNS and the upstream.

| Symptom | Likely cause | Fix |
|---|---|---|
| CoreDNS CrashLoop "Loop detected" | Upstream is itself, or 127.0.0.53 | Kubelet `resolvConf` to the real upstream file, or `forward . 10.x.x.x` |
| `SERVFAIL` for external names | Upstream unreachable, firewall, forward misconfigured | Test from the CoreDNS pod, fix routes or security groups, add a secondary upstream |
| `NXDOMAIN` for an existing Service | Wrong namespace or search, headless with no ready pods, label mismatch | Use the FQDN, check endpoints |
| Random 5 s delays | UDP conntrack race | NodeLocal DNS, `single-request-reopen`, TCP |
| High NXDOMAIN rate and load | ndots:5 plus external names | FQDNs with a trailing dot, lower ndots, autopath, node-local cache |
| hostNetwork pods can't resolve | `ClusterFirst` ignored for hostNetwork | `ClusterFirstWithHostNet` |
| Failures during CoreDNS rollout | No lameduck or PDB, single replica | `lameduck`, PDB, three or more replicas |
| External works, cluster names fail | `kubernetes` plugin API access (RBAC), wrong cluster domain | CoreDNS logs, ClusterRole, `clusterDomain` consistent between kubelet and Corefile |
| Large responses fail | Blocked TCP/53, EDNS issues | Allow TCP, check MTU |

### Common mistakes

- Assuming `Default` is the default `dnsPolicy`.
- Forgetting `ClusterFirstWithHostNet` for host-network pods.
- Leaving `ndots:5` on workloads that make many external calls, then wondering why CoreDNS is saturated.
- Running two CoreDNS replicas for a 2,000-node cluster, with no PDB, no lameduck and CPU-throttled pods.
- Pointing the CoreDNS upstream at the systemd-resolved stub, which creates a loop.
- Blocking TCP port 53 or large EDNS packets at firewalls.
- Assuming a low TTL helps JVM or gRPC clients that cache indefinitely.
- Gating worker readiness on peer discovery without `publishNotReadyAddresses`.
- Forgetting DNS egress in default-deny NetworkPolicies.
- Editing the Corefile by hand in production, where the change is lost on upgrade. Using pod DNS A records (`10-0-0-1.ns.pod...`) as workload identity.

### Interview angles

A strong answer walks the path in order: the pod resolver, then the search list, then ndots, then the CoreDNS plugin that answers.

- What happens when a pod resolves `my-service`? Walk through `resolv.conf`, the search domains and CoreDNS.
- What is `ndots:5`? What problems does it cause, and how do you fix them?
- How is a headless Service different in DNS? Why do StatefulSets need it?
- What causes 5-second DNS delays in Kubernetes? How does NodeLocal DNSCache help?
- How would you scale CoreDNS for a 5,000-node cluster?
- Explain the Corefile plugins you would use for a split-horizon setup.
- A distributed training job hangs at startup while resolving peers. Why might that be?
- How do you debug a cluster-wide DNS failure?

### How it fails

In simple words, these are the DNS failures that show up most often. Each item gives the symptom, the cause and the first check.

1. **A name works by IP but not by name.** The resolver or CoreDNS is failing. Check `/etc/resolv.conf` in the pod, then query a CoreDNS pod directly with `dig @<coredns-pod-ip>`.
2. **Every lookup takes exactly 5 seconds.** The first query was lost in the conntrack UDP race. Check the conntrack insert failures, then try `single-request-reopen` or NodeLocal DNS.
3. **CoreDNS crash-loops with "Loop detected".** The upstream resolver points back at CoreDNS, often through 127.0.0.53 on Ubuntu hosts. Point the kubelet at the real resolver file.
4. **External names fail, but cluster names work.** The `forward` upstream cannot be reached. Test `dig @<upstream>` from the CoreDNS pod, and check firewalls for UDP and TCP 53.
5. **A headless Service returns no A records.** No pods are Ready, or the selector does not match. Check the endpoints and `publishNotReadyAddresses`.
6. **The NXDOMAIN rate is very high.** `ndots:5` is making every external lookup walk the search list. Use a trailing dot, or lower `ndots` for those pods.
7. **Names fail only in hostNetwork pods.** The pod uses the host's resolver. Set `dnsPolicy: ClusterFirstWithHostNet`.
8. **DNS fails during a CoreDNS rollout.** There is no lameduck period, no PDB, or only one replica. Add a lameduck, a PDB and more replicas.
9. **A default-deny namespace cannot resolve anything.** The NetworkPolicy has no DNS egress rule. Add UDP and TCP 53 to `kube-dns` and to the node-local IP.

### Checkpoint questions (20)

<details>
<summary>1. What DNS records does CoreDNS create for a standard `ClusterIP` Service versus a `Headless` Service (`clusterIP: None`)?</summary>

- **ClusterIP** (e.g. `vllm` in `serving`): A/AAAA `vllm.serving.svc.cluster.local.` → the single virtual IP (e.g. `10.96.45.12`). Each named port also gets an SRV, e.g. `_http._tcp.vllm.serving.svc.cluster.local.` → `0 100 80 vllm.serving.svc.cluster.local.`.
- **Headless** (e.g. `trainer` in `ml`): `trainer.ml.svc.cluster.local.` returns the IPs of all ready backing pods (all pods if `publishNotReadyAddresses: true`). For StatefulSet pods (`serviceName: trainer`) or pods with `hostname` and `subdomain: trainer`, each pod also gets its own record: `trainer-0.trainer.ml.svc.cluster.local.` → that pod's IP.
</details>

<details>
<summary>2. Compare the four `dnsPolicy` values on a Pod spec (`ClusterFirst`, `Default`, `ClusterFirstWithHostNet`, `None`).</summary>

1. **`ClusterFirst`** (default when `hostNetwork` is false): queries go to `kube-dns` or NodeLocal DNSCache with the cluster search domains. External names are forwarded upstream by CoreDNS.
2. **`Default`**: not the default. The pod inherits the worker node's `/etc/resolv.conf`, so it cannot resolve `.cluster.local` names unless the node itself uses CoreDNS.
3. **`ClusterFirstWithHostNet`**: needed for `hostNetwork: true` pods that still must resolve Service names. Plain `ClusterFirst` falls back to `Default` behaviour under `hostNetwork`.
4. **`None`**: ignore the generated settings and build `resolv.conf` only from `spec.dnsConfig` (`nameservers`, `searches`, `options`).
</details>

<details>
<summary>3. Why does a single lookup of `api.huggingface.co` inside a Pod in namespace `ml` generate 8 DNS queries by default?</summary>

`resolv.conf` has `ndots:5` and `search ml.svc.cluster.local svc.cluster.local cluster.local`. The name has 2 dots, which is fewer than 5, so the resolver appends each search domain first. It sends A and AAAA at each step:
1. `api.huggingface.co.ml.svc.cluster.local.` → NXDOMAIN (2 queries)
2. `api.huggingface.co.svc.cluster.local.` → NXDOMAIN (2)
3. `api.huggingface.co.cluster.local.` → NXDOMAIN (2)
4. `api.huggingface.co.` → NOERROR (2)

Total 8 queries, 6 of them wasted NXDOMAINs.
</details>

<details>
<summary>4. What are the four best ways to eliminate `ndots:5` query amplification on GPU workloads that make heavy external S3/GCS/HuggingFace calls?</summary>

1. **Trailing dot** on external FQDNs (`api.huggingface.co.`), which marks an absolute name and skips the search list.
2. **`ndots: "2"`** in `spec.dnsConfig.options`. Names with 2 or more dots are tried as absolute names first, while `vllm` and `vllm.serving` still use the search domains.
3. **NodeLocal DNSCache** at `169.254.20.10`, caching NXDOMAINs on each node.
4. Use cross-namespace Service names with at least `.svc.cluster.local.` in hot paths.
</details>

<details>
<summary>5. In CoreDNS's `Corefile`, does changing the text order of plugins inside a server block change the order in which plugins execute?</summary>

No. Execution order is compiled into the binary through `plugin.cfg`. For example, `errors` and `log` wrap the chain, `rewrite` runs before `hosts`, `hosts` runs before `kubernetes`, `cache` wraps `kubernetes` and `forward`, and `forward` sits near the end. Reordering the stanzas changes nothing.
</details>

<details>
<summary>6. What do `health { lameduck 5s }` and `ready` do in the CoreDNS `Corefile`?</summary>

- `ready` serves `:8181/ready` for the `readinessProbe`. It returns `200` only after all plugins finish starting, including the `kubernetes` plugin's initial Service and `EndpointSlice` sync.
- `health { lameduck 5s }` serves `:8080/health` (liveness). On `SIGTERM` during a rollout or drain, CoreDNS keeps answering for 5 seconds while readiness already fails. That gives kube-proxy and NodeLocal DNSCache time to remove the pod from the `EndpointSlices`.
</details>

<details>
<summary>7. What causes CoreDNS Pods to crash-loop with `plugin/loop: Loop ... detected for zone "."`, and how do you fix it?</summary>

At startup the `loop` plugin sends a random probe query to itself. If the query returns to the same process through `forward . /etc/resolv.conf`, CoreDNS exits fatally, which prevents a packet storm. This happens on nodes (for example Ubuntu with systemd-resolved) whose `/etc/resolv.conf` lists `127.0.0.53` or `127.0.0.1`. Inside the CoreDNS pod, that address points back at CoreDNS.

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

A `DaemonSet` binds a caching CoreDNS to a dummy interface at `169.254.20.10` (and to the kube-dns ClusterIP on that node).
1. **Bypasses DNAT and conntrack:** `iptables -t raw` NOTRACK rules cover port 53 to those addresses. Pod-to-cache packets never enter conntrack or kube-proxy DNAT. The race disappears, and conntrack entries are saved.
2. **Upgrades misses to TCP:** cache misses go to the central kube-dns Service over multiplexed TCP (`prefer_tcp`) instead of lossy UDP. Both positive and NXDOMAIN answers are cached in RAM.
</details>

<details>
<summary>10. What does `options single-request-reopen` in `dnsConfig` do when `NodeLocal DNSCache` is not installed?</summary>

`single-request` makes glibc send the A query, wait for its response, and then send AAAA, so the two never race. `single-request-reopen` instead uses different sockets (different source ports) for A and AAAA, and it reopens a socket on timeout. Each packet gets its own conntrack 5-tuple, so neither one is dropped.
</details>

<details>
<summary>11. How does the `Cluster Proportional Autoscaler` (`CPA`) scale CoreDNS, and why pair it with HPA or a minimum floor?</summary>

Unlike an HPA, which reacts after CPU spikes, CPA watches the count of schedulable nodes and cores. It sets `coredns` `spec.replicas` ahead of time with a linear or ladder formula, for example `coresPerReplica: 256`, `nodesPerReplica: 16` and `min: 3`. A cluster that grows from 50 to 1,000 GPU nodes gets CoreDNS scaled to 63 or more replicas before the training pods launch. The `min` floor keeps availability at small sizes.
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
- **Static IP mapping:** `hosts { 10.20.0.15 nfs-filer.lab.local; fallthrough }`. Always include `fallthrough`, so unmatched queries continue to `kubernetes` or `forward`.
</details>

<details>
<summary>13. Why does a multi-node PyTorch `torchrun` job using a `StatefulSet` + Headless Service deadlock at startup if a `readinessProbe` is configured and `publishNotReadyAddresses` is `false`?</summary>

Workers resolve `trainer-0.trainer` (`--rdzv_endpoint=trainer-0.trainer.ml.svc.cluster.local:29500`) while they start. Rendezvous finishes only when all ranks connect. But `trainer-0` does not pass readiness until those connections arrive. With `publishNotReadyAddresses: false`, CoreDNS does not publish its A record until it is Ready. Workers get NXDOMAIN, and `trainer-0` never gets connections, so the job deadlocks. Setting `publishNotReadyAddresses: true` publishes each pod's record as soon as it has an IP.
</details>

<details>
<summary>14. How can CoreDNS negative caching (`NXDOMAIN`) delay distributed training startup by 30 seconds, and how should worker startup scripts handle it?</summary>

If `trainer-7` starts 500 ms before `trainer-0` has a Pod IP, it gets NXDOMAIN for `trainer-0.trainer.ml...`. CoreDNS `cache` and NodeLocal DNSCache cache negatives up to the SOA minimum TTL, which defaults to 30 seconds. You can tune it with `cache { denial <size> <ttl> }`. So even if `trainer-0` is up a second later, NXDOMAIN may be served for 5 to 30 seconds. Handle it in two ways:
1. Lower the negative TTL for batch clusters (e.g. `denial 9984 5`).
2. Retry DNS with backoff for 60 to 120 seconds (`rdzv_timeout`) instead of crashing on the first `gaierror` (`EAI_NONAME`).
</details>

<details>
<summary>15. Why do Java (JVM) and long-lived Python/gRPC clients sometimes keep sending traffic to dead Pod IPs after a Headless Service endpoint changes?</summary>

DNS cannot push staleness to clients. The JVM caches successful lookups forever when a SecurityManager is installed, and for 30 seconds otherwise. Set `networkaddress.cache.ttl=5` and `networkaddress.cache.negative.ttl=0`. Python HTTP pools (`urllib3`, `requests`, `aiohttp`) keep established keep-alive sockets and never re-query DNS while those sockets stay open. gRPC's `dns:///` resolver has a minimum 30-second re-resolution interval, unless a connection failure triggers a reconnect.
</details>

<details>
<summary>16. Why must every namespace with a `default-deny-egress` `NetworkPolicy` include a DNS egress allow rule, for BOTH UDP and TCP port 53?</summary>

Once an egress policy selects a pod, all outbound traffic that is not allowed is blocked. That includes DNS to kube-dns (`10.96.0.10`) and NodeLocal DNSCache (`169.254.20.10`). Allow UDP and TCP 53 to `kube-system` (`k8s-app: kube-dns`) and to `169.254.20.10/32`. With UDP only, small lookups work. But a large response, such as a headless Service with 30 or more pod IPs, an SRV record over 512 bytes, or an EDNS0 response, sets the TC bit and falls back to TCP/53. That TCP connection then hangs and times out.
</details>

<details>
<summary>17. In the CoreDNS `kubernetes` plugin, what is the difference between `pods disabled`, `pods insecure`, and `pods verified`?</summary>

The setting controls the answers for Pod-IP A queries, such as `10-244-3-17.<ns>.pod.cluster.local.`.
- **`disabled`:** no `.pod.cluster.local` answers. This is the most common choice when you only need Service and headless discovery.
- **`insecure`:** the kubeadm default. It builds the answer by parsing the dashed IP, without checking the API that the pod exists in `<ns>`.
- **`verified`:** checks the pod informer cache before answering, so CoreDNS must watch every Pod. That raises memory and API watch traffic on very large clusters.
</details>

<details>
<summary>18. What does the `fallthrough` directive do inside the `kubernetes` or `hosts` plugin?</summary>

An authoritative plugin normally returns `NXDOMAIN` immediately on a miss. With `fallthrough [zones...]`, for example `fallthrough in-addr.arpa ip6.arpa` in `kubernetes` or a bare `fallthrough` in `hosts`, a miss passes to the next plugin (`kubernetes` or `forward`) instead.
</details>

<details>
<summary>19. Which Prometheus metrics on `:9153/metrics` indicate CoreDNS trouble, and what should you alert on?</summary>

1. `coredns_dns_responses_total{rcode="SERVFAIL"}`: unreachable upstream, timeouts or plugin errors. Alert above about 1% of responses.
2. `coredns_dns_responses_total{rcode="NXDOMAIN"}` spikes: `ndots:5` amplification, or clients polling nonexistent names.
3. `coredns_dns_request_duration_seconds_bucket`: alert when p99 exceeds 50 to 100 ms.
4. `coredns_forward_healthcheck_failures_total`: failing upstreams.
5. `coredns_panics_total` must stay at 0. Also watch `container_cpu_cfs_throttled_periods_total` on the `coredns` pods. Never set a tight `limits.cpu`.
</details>

<details>
<summary>20. How do you isolate whether a Pod's DNS failure is caused by (a) Pod `/etc/resolv.conf`, (b) `kube-proxy` `ClusterIP` routing, (c) a specific CoreDNS Pod, or (d) the upstream resolver?</summary>

Start from a `netshoot` or `dnsutils` debug container in the affected namespace.
1. `cat /etc/resolv.conf`: check `nameserver`, `search` and `options`.
2. Query a CoreDNS pod IP directly, skipping the ClusterIP: `dig @<coredns-pod-ip> kubernetes.default.svc.cluster.local`. If the pod IP answers but `@10.96.0.10` fails, the fault is in kube-proxy, the CNI or a NetworkPolicy, not in CoreDNS. Repeat across the individual CoreDNS pods to find a bad one.
3. Query an in-cluster name and an external name against the same pod IP. If the cluster name works but `example.com` returns `SERVFAIL` or times out, the fault is reachability of the `forward` upstream. Confirm it with `dig @<upstream-ip> example.com` from the node.
</details>
## 5.12 Ingress, load balancers and the Gateway API

### Basics before you start

In simple words, a load balancer takes one incoming address and spreads requests over many backends. Ingress and the Gateway API are the Kubernetes ways to say how web requests should reach your apps. Some words come up again and again in this part.

- **Load balancer (LB).** A machine or service that spreads incoming traffic over several backends.
- **Layer 4 (L4).** Transport level: TCP and UDP connections. The balancer sees addresses and ports, not the content of the requests.
- **Layer 7 (L7).** Application level: HTTP and gRPC. The balancer reads the host name, the path and the headers of each request.
- **Ingress.** A Kubernetes object that says which host names and paths go to which Service. It does nothing on its own.
- **Ingress controller.** The program that reads Ingress objects and runs a real proxy, such as NGINX or Envoy. You install it yourself.
- **Gateway API.** A newer, more typed set of objects for the same job, built with clear roles for platform and app teams.
- **TLS (Transport Layer Security).** The encryption used by HTTPS. A certificate proves the server's identity.
- **Certificate and Secret.** The certificate and its private key are stored in a Kubernetes Secret, which the proxy reads.

A tiny example: one external IP receives a request for `https://chat.example.com/v1/chat`. The proxy reads the host name and the path. It sends the request to the `vllm` Service. The Service sends it to one vLLM pod.

### 1. Layers of load balancing

A request passes through several layers. Each layer makes a different kind of decision. Knowing which layer acted tells you where to look.

**L4 (TCP/UDP)** balancing spreads connections without looking at the protocol. Services, `type: LoadBalancer`, cloud NLBs, MetalLB and IPVS all work at this layer. It is fast and does not care which protocol runs on top. But it cannot route by URL, and it cannot retry a single request. Long-lived connections stick to one backend. A client that sends three chat requests over one connection gets one backend for all three.

**L7 (HTTP and gRPC)** balancing ends the protocol and decides for each request. It can route by host, path or header. It can retry, set timeouts, break circuits, limit rates, check authentication, rewrite paths, and balance each request over HTTP/2. That is why uneven load shows up so often with HTTP/2 and gRPC behind an L4 balancer.

A typical stack has an external L4 load balancer that gives one stable IP. Behind it, an L7 gateway Deployment or DaemonSet forwards requests to Services and pods. Cloud L7 balancers, such as ALB and the GCP HTTP(S) load balancer, can skip the node hops by sending traffic straight to pods, using NEG or IP targets. When traffic goes wrong, first decide whether L4 or L7 made the decision. In the canary example later in this part, the 5 percent branch leaves the gateway for a separate Service called `model-v2`.

#### East-west and north-south traffic

Network people use two words for the direction of traffic.

- **North-south** traffic enters the cluster from outside, or leaves it. A user's browser calls the chat API. The response goes back out. The Ingress, the Gateway and the cloud load balancer handle this traffic.
- **East-west** traffic moves between workloads inside the cluster. The gateway calls the model server. The model server calls a cache. Training workers exchange gradients with each other. Services, the CNI, NetworkPolicy and, when used, a service mesh handle this traffic.

Most GPU platforms have far more east-west traffic than north-south. A single user request can trigger several internal calls, such as a retrieval service, a tokenizer and a model. Each internal hop adds latency and can fail. Check north-south problems at the edge first. Check east-west problems at the Service and the pod network.

### 2. Ingress

An **Ingress** (`networking.k8s.io/v1`) declares L7 routing rules. An **Ingress controller** is a separate deployment that you install. It watches Ingress objects and configures a proxy from them. Kubernetes ships none by default. An `IngressClass` selects which controller handles an Ingress, through `spec.ingressClassName`.

The annotations below tune timeouts, body size and rate limits. They are specific to ingress-nginx, and another controller may not understand them. The `tls` block points at a Secret that cert-manager creates and renews.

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

A request to `llm.example.com/v1/chat/completions` matches the first prefix and goes to `vllm`. A request to `/v1/embeddings` goes to `embeddings`.

Ingress itself covers virtual hosting by the `Host` header, path routing (`Exact` and `Prefix`), TLS termination with Secrets that hold `tls.crt` and `tls.key`, and a default backend. Everything else is a controller-specific, untyped annotation. That covers rewrites, redirects, auth, rate limits, timeouts, canary, CORS and WAF rules. Those annotations are not portable, and a typo fails silently. That is the main reason the Gateway API exists. The Ingress API is frozen.

Four operational details matter in practice.

1. **Paths reach the backend unmodified.** A request for `/a/` that matches `path: /a` is forwarded as `GET /a/`. If the backend expects `/`, it returns `404`. Fix this with a rewrite, either `nginx.ingress.kubernetes.io/rewrite-target` or a Gateway API `URLRewrite` filter.
2. **Precedence.** `Exact` beats `Prefix`. Among `Prefix` rules, the longest match wins.
3. **Defaults.** An `IngressClass` annotated `ingressclass.kubernetes.io/is-default-class: "true"` handles Ingresses that have no `ingressClassName`. `spec.defaultBackend` handles requests that match no rule.
4. **Container-native load balancing.** GKE NEGs, or the AWS Load Balancer Controller with `alb.ingress.kubernetes.io/target-type: ip`, let the cloud load balancer send traffic straight to Pod IPs. That skips `NodePort` and `kube-proxy`, and it works with Cloud Armor, Cloud CDN, IAP or AWS WAF.

#### The case for Ingress

A Service routes only by destination IP and port. In a cloud, each `LoadBalancer` Service creates its own external load balancer, such as an ELB, and that gets expensive. Ingress works at layer 7. It reads the HTTP `Host` header and the path, so one entry point can serve many applications, which cuts the cost. Ingress does not replace Services. The controller runs inside the cluster, so clients still reach it through a NodePort or LoadBalancer Service. Ingress is strongest with HTTP traffic.

#### Host-based routing

Each Ingress below names a host. The proxy checks the Host header to choose the right one. The field names `serviceName` and `servicePort` are the older style from *Kubernetes: Up and Running*. The current `networking.k8s.io/v1` uses `service.name` and `service.port.number`, plus `pathType`.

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

Subdomain-based routing is a common follow-on. One platform domain gets a subdomain for each application or SaaS tenant, such as `tenantA.example.com`.

#### Annotations and gotchas

Annotations apply to the whole Ingress object. They are easy to get wrong, hard to validate, and they behave differently across controllers. To narrow their scope, split one Ingress into several objects. The controller merges them. Duplicate or conflicting settings across Ingress objects have undefined behaviour.

#### Serving TLS

Create a Secret that holds the certificate and the key, then reference it from the Ingress:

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

If several Ingress objects name certificates for the same hostname, the behaviour is undefined. Managing TLS Secrets by hand is hard. Let's Encrypt is a free, API-driven certificate authority. **cert-manager**, an open-source CNCF project, automates issuance and renewal into the same Secret.

#### Controllers

| Controller | Proxy | Notes |
|---|---|---|
| **ingress-nginx** (community) | NGINX | Most common. Huge annotation set. Snippet annotations are risky, so disable `allow-snippet-annotations`. Check its maintenance status against your timeline |
| NGINX Inc. Ingress Controller / NGINX Gateway Fabric | NGINX / NGINX Plus | Commercial option. Gateway API-based fabric |
| **Traefik** | Traefik | Dynamic config, CRDs (IngressRoute), middlewares |
| **HAProxy Ingress** | HAProxy | High performance, rich TCP features |
| **Envoy-based**: Contour, Emissary, Envoy Gateway, Istio ingress gateway, Cilium Gateway/Ingress | Envoy | xDS dynamic config. gRPC and HTTP/2 are first-class. Foundation for Gateway API implementations and meshes |
| **Cloud**: AWS Load Balancer Controller, GKE Ingress/Gateway, AGIC (Azure) | Cloud LB | Managed. WAF and IAM integration. May route to pod IPs |
| **Kong, Apache APISIX, Ambassador** | Envoy/NGINX | API gateway features: plugins, auth, rate limiting |

Run the controller as an autoscaled Deployment. Or run it as a DaemonSet with `hostNetwork` or a NodePort behind an external load balancer, which suits dedicated edge nodes. Set resource requests, a PodDisruptionBudget (PDB), anti-affinity, `terminationGracePeriodSeconds` and a lifecycle hook for a graceful drain. Expose Prometheus metrics and structured JSON access logs.

### 3. Gateway API

The Gateway API is the successor to Ingress. It is role-oriented, expressive, portable and extensible. It covers L4 and L7, and it covers service-mesh gateways through GAMMA. Its HTTP features are generally available in `v1`.

#### Gateway API basics in plain words

Think of three layers. The **GatewayClass** names which software runs the gateway, like choosing a brand of router. The **Gateway** is the door itself. It opens a port, a host name and a certificate. The **HTTPRoute** is the set of directions. It says which requests go to which Service. Each layer has its own owner. The platform team usually owns the GatewayClass and the Gateway. App teams own their routes. That split is the point of the design.

| Resource | Owner persona | Purpose |
|---|---|---|
| **GatewayClass** | Infrastructure provider | Names a controller implementation (like StorageClass or IngressClass) |
| **Gateway** | Cluster operator | A deployed listener set: addresses, ports, protocols, TLS, allowed routes |
| **HTTPRoute / GRPCRoute** | App developer | Hostnames, matches (path, headers, query, method), filters (redirect, rewrite, header modification, mirror), backendRefs with weights |
| **TLSRoute / TCPRoute / UDPRoute** | App developer | L4 routing |
| **ReferenceGrant** | Namespace owner | Permit cross-namespace references (route to Service, Gateway to Secret) |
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

Read the HTTPRoute from the top. `parentRefs` attaches it to the Gateway. `hostnames` limits the host name. `matches` picks the path and the header. `backendRefs` splits traffic 95/5 between two model versions. `timeouts` and `filters` apply to the matched requests. The second rule redirects `/healthz` to HTTPS with a 301. The Gateway lives in `edge` and accepts HTTPS for `*.ai.example.com`. The route in `serving` attaches to it.

Compared with Ingress, typed fields replace annotations. Header matches, weights, redirects, mirroring and timeouts are all typed. Roles are separated: operators own Gateways, and teams own Routes under RBAC. Cross-namespace references need a `ReferenceGrant`. Gateways and Routes report status conditions (`Accepted`, `ResolvedRefs`, `Programmed`) that tell you why a route is not working. The API runs on many implementations, including Envoy Gateway, Istio, Cilium, Contour, NGINX Gateway Fabric, Traefik and Kong, plus the GKE, AWS and Azure offerings.

Migrate with `ingress2gateway`. Run both in parallel on different IPs or host names. Map annotations to filters and policies. Note which features stay implementation-specific.

The **Gateway API Inference Extension** adds LLM-serving concepts. An `InferencePool` groups model-server pods. `InferenceModel` and `Objective` describe models. An endpoint picker routes by model-server metrics, such as queue depth, KV-cache utilisation, active LoRA adapters and the prefix cache, instead of round-robin. The extension is still evolving, so check its maturity before you rely on it.

### 4. TLS and cert-manager

cert-manager automates certificate issuance and renewal through custom resources. An `Issuer` or `ClusterIssuer` says where certificates come from. Examples are ACME (Let's Encrypt), Vault PKI, an internal CA, Venafi or a self-signed issuer. A `Certificate` describes what you want, and cert-manager stores the result in a Secret. An annotation on an Ingress or Gateway, such as `cert-manager.io/cluster-issuer`, creates the Certificate for you.

ACME proves domain ownership in one of two ways. **HTTP-01** needs public reachability on port 80. It works per host name, and it cannot issue wildcards. **DNS-01** needs DNS-provider API credentials. It supports wildcards and private clusters. Renewal starts at about two thirds of the certificate's lifetime, which is 30 days before expiry for a 90-day certificate.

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

A key file in a Secret must be rotated and guarded. Workload identity avoids that file.

Operate it by monitoring `certmanager_certificate_expiration_timestamp_seconds` and alerting on issuance failures. Debug with `kubectl describe certificate`, `order` or `challenge`. Watch the public CA rate limits, and protect the issuer credentials. For internal domains and mTLS between services, use an internal CA, such as Vault, step-ca or the cert-manager CA issuer.

At the edge, use TLS 1.2 or newer, and prefer 1.3. Use modern ciphers, HSTS, OCSP stapling and an HTTP-to-HTTPS redirect. Keep separate certificates per environment, rotate on a schedule, and limit who can read TLS Secrets with RBAC. **Termination** at the gateway lets the proxy read the request. **Passthrough** at L4 forwards the encrypted bytes using SNI routing, so backends keep their own certificates. End-to-end mTLS inside a service mesh is a topic of its own.

### 5. Operating and debugging

Start with the status code. Each code points at a layer of the path: DNS, the load balancer IP, the node or load balancer, the gateway pod, the Service and endpoints, or the app pod. A 502 says the backend answered badly. It does not say why.

| Status | Meaning | Check |
|---|---|---|
| **404 from the gateway** | No matching host, path or route, or the default backend answered | Ingress or HTTPRoute `Accepted` and `ResolvedRefs`, Host header, path type, IngressClass, namespace allowed by the Gateway |
| **502 Bad Gateway** | Backend reset the connection, protocol mismatch, or bad upstream TLS | Backend pod logs, `backend-protocol`, port, HTTP/1.1 vs HTTP/2, upstream TLS, pod crash during rollout |
| **503 Service Unavailable** | No healthy endpoints, overloaded, or circuit breaker open | EndpointSlices, readiness, outlier detection, `maxPendingRequests` |
| **504 Gateway Timeout** | Upstream took longer than the timeout | Raise timeouts, check model latency and queue, LB idle timeouts, retries |
| **413 Request Entity Too Large** | Body limit | Raise the size limit, or use presigned uploads |
| **TLS handshake errors** | SNI mismatch, expired or missing certificate, Secret in the wrong namespace | `openssl s_client -connect ip:443 -servername host`, cert-manager status, Secret in the right namespace or a ReferenceGrant |
| **429** | Rate limit | Policy, client behaviour, `Retry-After` |
| **Connection resets mid-stream** | Idle or max-duration timeouts, buffer limits, pod termination | LB idle timeout, `proxy_read_timeout`, SSE heartbeats, rolling update drain |
| **Wrong client IP** | SNAT, `externalTrafficPolicy: Cluster`, or missing proxy protocol | `Local` policy, PROXY protocol, `X-Forwarded-For` and trusted proxies |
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

For a 504, check the timeouts and the model latency first. The gateway waited and gave up.

### Common mistakes

- Using the default proxy timeouts, which are 60 seconds, so long generations and token streams are cut off. Buffering does the same damage.
- Relying on controller-specific annotations that silently do nothing under another controller or version. Enabling snippet annotations for untrusted tenants.
- Exposing model server ports through NodePort or a load balancer without auth and rate limiting. The gateway should be the only way in.
- Using `externalTrafficPolicy: Cluster`, which hides client IPs. Using `Local` with too few pods, which creates gaps.
- Running one gateway replica with no PDB, so there is no graceful drain. Setting DNS TTLs too long for failover.
- Not allowing the gateway namespace in NetworkPolicies, or restricting backends to gateway-only ingress without checking the labels.
- No certificate expiry monitoring. Ignoring ACME rate limits. Using HTTP-01 behind a firewall.
- Assuming L7 gateways balance HTTP/2 evenly with no configuration. Using round-robin for LLM traffic when load-aware and cache-aware routing matters.
- Retrying non-idempotent generation requests. Running Ingress and Gateway controllers that claim the same class or hosts.

### Interview angles

- Explain the difference between a Service of type LoadBalancer, an Ingress and the Gateway API.
- Why was the Gateway API created, and what do GatewayClass, Gateway, HTTPRoute and ReferenceGrant each do?
- How would you expose an LLM inference endpoint securely and reliably? Which timeouts and buffering settings matter most?
- How do you run canary releases for a model version at the gateway?
- How does cert-manager work, and when do you pick HTTP-01 over DNS-01?
- How do you provide LoadBalancer Services on bare metal? Mention MetalLB's L2 and BGP modes.
- A client gets a 504 after 60 seconds on a long generation. Where do you look?
- Why might round-robin load balancing be a poor choice for LLM serving?

### How it fails

In simple words, these are the edge failures that show up most often. Each item gives the symptom, the cause and the first check.

1. **The Ingress has no address and never routes.** No Ingress controller matches the `ingressClassName`. Install the controller, or fix the class name.
2. **A 404 comes back from the gateway for a path that exists.** The host, the path type or the IngressClass does not match. Check the rule, then the Host header the client sends.
3. **A 404 comes back after a rewrite change.** The backend received a path with the prefix still on it. Add a rewrite rule.
4. **A 502 appears during a rollout.** The gateway sent traffic to a pod that closed the connection. Check the pod logs, the readiness probe and the `preStop` hook.
5. **A 503 appears with pods running.** The EndpointSlice is empty, or the pods are not Ready. A full case is in the console section.
6. **A 504 appears after exactly 60 seconds.** The default proxy timeout fired. Raise the read and send timeouts, and check the cloud load balancer idle timeout too.
7. **Streaming tokens arrive in one burst.** Response buffering is on. Turn buffering off for `text/event-stream`.
8. **An HTTPRoute is not attached.** `Accepted` is False. The Gateway's `allowedRoutes` does not allow the route's namespace, or the hostname does not match.
9. **TLS fails for one host only.** The certificate in the Secret does not cover that name, or the Secret is in the wrong namespace.
10. **Client IPs in the logs are all the node IP.** SNAT is in the path. Use `externalTrafficPolicy: Local`, or proxy protocol.

### Checkpoint questions (20)

<details>
<summary>1. Compare `Service type: LoadBalancer`, `Ingress`, and the `Gateway API`: what layer does each operate at, and how many external IPs do 20 HTTP microservices need under each?</summary>

- **`type: LoadBalancer`**: Layer 4 (TCP/UDP), one dedicated cloud LB per Service. 20 microservices means 20 load balancers and 20 billable public IPs, with no path or header routing.
- **`Ingress`**: Layer 7 (HTTP/HTTPS). One shared reverse proxy (`ingress-nginx`, Envoy, ALB) behind a single external IP routes to all 20 internal `ClusterIP` Services by `Host` and path. Advanced features rely on non-portable annotations.
- **Gateway API**: Layer 4 and 7 (HTTP, gRPC, TLS, TCP, UDP). A role-oriented, typed successor built from `GatewayClass`, `Gateway`, `HTTPRoute`, `GRPCRoute` and `ReferenceGrant`. Shared Gateway listeners serve many teams without untyped annotations.
</details>

<details>
<summary>2. What happens if you create an `Ingress` object in a cluster that has no Ingress controller installed?</summary>

Nothing. Kubernetes has no built-in Ingress controller. The API server stores the object, `kubectl get ingress` shows an empty `ADDRESS` forever, and no traffic is routed until you install a controller that matches `spec.ingressClassName` (`ingress-nginx`, Contour, Cilium, Traefik or a cloud controller).
</details>

<details>
<summary>3. If an Ingress rule matches `host: bandicoot.example.com` and `path: /a` (`Prefix`) and forwards to Service `bandicoot:8080`, what path does the container receive?</summary>

Ingress does not strip the matched prefix. `http://bandicoot.example.com/a/status` arrives as `GET /a/status`. If the app serves `/status`, it returns `404`. Fix this with a rewrite: `nginx.ingress.kubernetes.io/rewrite-target`, or a Gateway API `URLRewrite` `ReplacePrefixMatch` filter.
</details>

<details>
<summary>4. If an `Ingress` or `HTTPRoute` has both a `Prefix` rule for `/v1` and an `Exact` rule for `/v1/models`, which wins for `/v1/models`?</summary>

The `Exact` rule wins, regardless of YAML order. Among multiple matching `Prefix` rules, such as `/v1` and `/v1/chat`, the longest prefix wins.
</details>

<details>
<summary>5. What is the "Multi-Team Hostname Collision" problem with standard `Ingress`, and how do Contour's `HTTPProxy` and the Gateway API solve it?</summary>

With plain `Ingress`, anyone who can create an Ingress in their namespace (`team-b`) can declare `host: chat.ai.example.com`. That can hijack `team-a`'s production routes, by accident or on purpose.
- **Contour `HTTPProxy`:** root `HTTPProxy` inclusion (`includes`). Only a locked-down admin namespace defines top-level virtual hosts (`fqdn: chat.ai.example.com`). It delegates path prefixes (`/v1/embeddings`) to child `HTTPProxy` objects in team namespaces.
- **Gateway API:** the `Gateway` (operators, `edge` namespace) defines the allowed `hostname: "*.ai.example.com"` and the `allowedRoutes` namespace selector. Teams own only their `HTTPRoute`s.
</details>

<details>
<summary>6. Why recommend high-throughput Ingress/Gateway proxies on dedicated edge nodes with `hostNetwork: true` and `dnsPolicy: ClusterFirstWithHostNet`?</summary>

1. **Dedicated edge nodes** (labelled, tainted, proxy as a `DaemonSet`) isolate proxy CPU, NIC bandwidth, file descriptors and conntrack from noisy app and training pods. They also give external LBs or BGP routers a small, fixed set of IPs.
2. **`hostNetwork: true`** binds ports 80 and 443 in the root namespace. That bypasses the `NodePort` DNAT overhead and preserves client source IPs.
3. **`ClusterFirstWithHostNet`** is needed because `hostNetwork: true` otherwise uses the host's `resolv.conf`, which breaks resolution of `*.svc.cluster.local` backends.
</details>

<details>
<summary>7. What are the four core resource kinds in the Gateway API and which persona manages each?</summary>

1. **`GatewayClass`** (infrastructure provider): the controller implementation, e.g. `gateway.envoyproxy.io/gatewayclass-controller` or `io.cilium/gateway-controller`.
2. **`Gateway`** (cluster or platform operator): the entry point with listeners, ports, protocols, TLS certificates and `allowedRoutes`.
3. **`HTTPRoute`/`GRPCRoute`/`TLSRoute`** (app developers): attach through `parentRefs`. They define hostnames, matches, filters, timeouts and weighted `backendRefs`.
4. **`ReferenceGrant`** (target namespace owner): authorizes cross-namespace references, e.g. a route in `edge` to a Service in `serving`, or a Gateway reading a TLS Secret in `security`.
</details>

<details>
<summary>8. If an `HTTPRoute` in `serving` cannot attach to a `Gateway` in `edge` (or reference a Service in `ops`), which `status` conditions tell you why?</summary>

Run `kubectl describe httproute <name> -n serving` and inspect `status.parents[].conditions`:
- **`Accepted: False`** (`NotAllowedByListeners`, `NoMatchingListenerHostname`): the Gateway's `allowedRoutes.namespaces` does not allow `serving`, or the route's `hostnames` do not match the listener hostname.
- **`ResolvedRefs: False`** (`RefNotPermitted`, `BackendNotFound`): the route references a Service in `ops`, and no `ReferenceGrant` in `ops` permits it.
</details>

<details>
<summary>9. Why should `allow-snippet-annotations` be disabled on `ingress-nginx` in multi-tenant clusters?</summary>

`configuration-snippet` and `server-snippet` let anyone who can create an Ingress inject raw `nginx.conf` directives, including Lua or file reads, into the shared controller pod. From there they can read every TLS Secret and ServiceAccount token in the cluster. Snippet injection has caused critical CVEs (`CVE-2021-25742` and `CVE-2023-5044`). Set `allow-snippet-annotations: "false"`, or move to the typed Gateway API.
</details>

<details>
<summary>10. Compare cert-manager ACME `HTTP-01` vs `DNS-01`: when must you use `DNS-01`?</summary>

- **HTTP-01:** Let's Encrypt requests `http://<domain>/.well-known/acme-challenge/<token>` on port 80. cert-manager starts a temporary solver pod and Ingress rule. It is simple and needs no DNS credentials. But it fails if port 80 is not publicly reachable (private endpoints), and it cannot issue wildcards.
- **DNS-01:** cert-manager uses a DNS API (Cloud DNS, Route53, Cloudflare) to create a temporary `_acme-challenge.<domain>` TXT record. It works for private clusters and supports wildcards (`*.ai.example.com`). **Use DNS-01 for wildcards and private clusters.**
</details>

<details>
<summary>11. What four gateway settings break `SSE` token streaming on LLM endpoints if left at defaults?</summary>

1. **Response buffering** (`proxy-buffering: "on"`): tokens are held until the buffer fills or generation ends, so the user sees one burst after, for example, 40 seconds. Set `proxy-buffering: "off"`, and disable gzip on `text/event-stream`.
2. **Short proxy read and send timeouts** (60 seconds by default): reasoning models or 8,192-token generations take 2 to 10 minutes, which gives `504` or a premature EOF. Raise them to 600 to 900 seconds.
3. **Cloud LB idle timeouts** (60 seconds for ALB, 30 seconds for a GCP backend service) drop the connection even if the Ingress timeout is 900 seconds. For example, a model that thinks for 65 seconds before its first token hits this. Raise the idle timeouts, and send SSE heartbeat comments (`: ping\n\n`) about every 15 seconds.
4. **Small body limits** (`1m` in NGINX): multimodal prompts with base64 images, or 128k contexts, exceed 1 MB and get `413`. Raise `proxy-body-size` to 64 to 100 MB.
</details>

<details>
<summary>12. Why must automatic HTTP retries on `POST /v1/chat/completions` be disabled (`numRetries: 0`) at the L7 gateway?</summary>

One 4,000-token generation costs tens of seconds of GPU compute across several H100s. A gateway with `retries: 3`, retrying on timeout or reset, turns one slow prompt into four concurrent generations. That quadruples the queue depth and risks a retry storm and latency collapse. Retry only fast connect failures, before any bytes are sent (`retryOn: connect-failure`). Never retry full POST generation timeouts.
</details>

<details>
<summary>13. Why is round-robin suboptimal for LLM inference servers, and what does the Gateway API Inference Extension (`InferencePool`) do instead?</summary>

Request costs vary by up to 1,000 times, for example a 10-token prompt compared with a 64,000-token prompt. Pods also hold stateful GPU KV-caches (prefix caches of shared system prompts or RAG documents) and loaded LoRA adapters. Round-robin can send a 64k prompt to a pod whose KV-cache is 95 percent full, which causes preemption and recompute. It can also send a multi-turn chat to a pod that lacks its prefix.

The Inference Extension (`InferencePool` plus an Endpoint Picker, `EPP`) scrapes the KV-cache utilization, queue depth, active LoRA adapters and prefix-cache hashes from the vLLM pods. It then routes each request to the replica with the best prefix-cache hit and the lowest queue and KV pressure.
</details>

<details>
<summary>14. Why does rate limiting for LLM APIs need both `RPM` and `TPM` controls?</summary>

A conventional gateway (`limit-rps: 20`) counts every request as cost 1. A tenant that sends 10 requests per second with 100,000 input tokens each consumes 1,000,000 prefill tokens per second. That saturates a GPU cluster while staying under the request limit. An AI-aware layer (Envoy `ext_proc`, LiteLLM, Kong AI Gateway or APISIX) counts prompt tokens before forwarding, and completion tokens from the response stream. It enforces per-tenant Tokens Per Minute and concurrency budgets.
</details>

<details>
<summary>15. What is GKE "Container-Native Load Balancing" (`NEG`s) / AWS ALB `target-type: ip`, and why is it faster than `NodePort`-based load balancing?</summary>

With `target-type: instance`, the cloud LB sends traffic to a node's `NodePort` (30000 to 32767). Then `kube-proxy` DNATs it over a second hop to the node that runs the pod.

With NEGs (`cloud.google.com/neg: '{"ingress": true}'`) or the AWS Load Balancer Controller with `target-type: ip`, the controller programs the cloud L7 LB with the actual Pod IPs from the `EndpointSlice`s. Traffic goes straight to the pod in one hop. That preserves client IPs and removes the `NodePort` SNAT and `kube-proxy` hops.
</details>

<details>
<summary>16. Distinguish HTTP `502`, `503` and `504` from an Ingress or Gateway proxy.</summary>

- **502 Bad Gateway:** the gateway connected to a backend pod but got an invalid response or a TCP `RST`. The backend crashed mid-request, speaks plain HTTP where HTTPS or HTTP/2 is expected, or closed a keep-alive socket just as a request was sent.
- **503 Service Unavailable:** there are no healthy endpoints in the `EndpointSlice`. Either all pods fail readiness, or the selector does not match. Or the circuit breaker or pending-request limit (`maxPendingRequests`) tripped.
- **504 Gateway Timeout:** the request reached the pod, but no response arrived within `proxy-read-timeout` or `requestTimeout`.
</details>

<details>
<summary>17. How do you perform a zero-downtime canary rollout (95% to 5%) of a new model version using the Gateway API?</summary>

Deploy `vllm-llama70b-v1` and `vllm-llama70b-v2` as separate Deployments and Services. List both in the `HTTPRoute` with weights:

```yaml
backendRefs:
  - { name: vllm-llama70b-v1, port: 80, weight: 95 }
  - { name: vllm-llama70b-v2, port: 80, weight: 5 }
```

Argo Rollouts or Flagger can step the weights (5, 25, 50, 100) automatically. While they step, they check Prometheus TTFT, ITL and 5xx rates.
</details>

<details>
<summary>18. Why can rolling updates of the Ingress/Gateway controller pods drop active streaming connections, and how do you prevent it?</summary>

External LBs need 5 to 15 seconds to notice a failed health check. Token streams through the pod can last 2 to 5 minutes. Prevent the drops in two ways:
1. A `lifecycle.preStop` hook (`sleep 15` or `/wait-shutdown`), so the pod fails its LB health check and stops receiving new connections before NGINX or Envoy starts draining.
2. `terminationGracePeriodSeconds: 600`, matching your longest streaming timeout, so existing streams drain cleanly.
</details>

<details>
<summary>19. How do you test an Ingress or Gateway route for `https://llm.example.com/v1/models` before updating public DNS?</summary>

Use `curl --resolve <host>:<port>:<LB-IP>`. It overrides DNS inside curl, so the TCP connection, the TLS SNI and the `Host` header all use the real hostname:

```bash
curl -vk --resolve llm.example.com:443:203.0.113.50 https://llm.example.com/v1/models
```

`curl -k -H "Host: llm.example.com" https://203.0.113.50/...` sets only the `Host` header. The TLS `ClientHello` then lacks `servername=llm.example.com`, so SNI routing fails.
</details>

<details>
<summary>20. How do you debug a `Certificate` stuck in `Ready: False` in `cert-manager`?</summary>

Follow the chain: `Certificate`, `CertificateRequest`, `Order` (ACME), then `Challenge`. Run `kubectl get certificate,certificaterequest,order,challenge -A`, then `kubectl describe challenge <name>` for the exact ACME failure. Common causes are a firewall that blocks the HTTP-01 probe on port 80, an Ingress class mismatch on the solver pod, or missing Cloud DNS IAM permissions for the DNS-01 TXT record.
</details>
## 5.13 Pod networking under the hood: veth, bridges, routes and CNI plugins

### Basics before you start

In simple words, this part shows how a pod gets its network connection and how its packets reach other pods. Kubernetes does not build this network itself. It asks a plug-in to do the work. Some words come up again and again in this part.

- **Network namespace.** A separate copy of the Linux network stack, with its own interfaces, routes and firewall rules. Each pod gets one.
- **veth pair.** A virtual Ethernet cable with two ends. One end sits inside the pod as `eth0`. The other end sits on the host.
- **Bridge.** A virtual switch on the node. The host-side ends of the veth pairs plug into it.
- **Overlay.** A tunnel that wraps pod packets inside node-to-node packets, so pods can talk across nodes without the physical network knowing about pod IPs.
- **Routed network.** A design where nodes learn the pod routes and send packets without wrapping them.
- **MTU (maximum transmission unit).** The largest packet a link can carry. Tunnels take some bytes for their own headers, so the pod MTU must be smaller.
- **IPAM.** The part of the CNI that hands out pod IP addresses.

A tiny example: pod A has the IP `10.244.1.11` on node A. Pod B has `10.244.2.7` on node B. For A to reach B, the packet leaves A through its `eth0`, reaches the host through a veth, crosses the node's network, and arrives at B's veth. Each of those steps has its own place to fail.

### 1. The Kubernetes network model

The "IP-per-pod" model has four requirements:

1. Every pod gets a unique IP in a cluster-wide address space. The containers in a pod share that IP.
2. Pods can reach all other pods on any node **without NAT**. The destination sees the sender's pod IP as the source.
3. Agents on a node, such as the kubelet and system daemons, can reach all pods on that node. Pods that use the host network can talk to all pods without NAT.
4. Services are virtual IPs layered on top, through kube-proxy or the CNI datapath, as described earlier in this chapter. NetworkPolicy is optional, and the CNI implements it, as described later in this chapter.

If pod `10.244.1.12` on node A calls `10.244.2.7` on node B, the logs on B show the real caller. Replies go straight back. A NAT step would hide the caller behind the node IP.

Kubernetes implements none of this itself. When the kubelet starts a pod, it asks the **container runtime** to create the pod sandbox, which is the shared network namespace. The runtime then calls a **CNI plugin** that builds the connectivity. Something must also route the pod CIDRs between nodes. That job belongs to the CNI, the cloud or your network fabric. Settle this early. If you do not, pods on different nodes cannot reach each other.

### 2. Building pod networking by hand

A pod's network namespace is a separate copy of the network stack. It has its own interfaces, routes, iptables rules and sockets. The CNI connects it to the node with a **veth pair**. One end is inside the namespace as `eth0`, and the other end is on the host. The script below builds two simulated pods on one node. They are joined by a bridge, and they use NAT for egress:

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

When `pod1` (`10.244.1.11`) pings `10.244.1.12`, the destination is in the same /24. So `pod1` sends an ARP request for the MAC address, and the bridge passes the frame out the other veth. No routing and no NAT are needed. Pinging `8.8.8.8` goes to the gateway `cni0`. `MASQUERADE` rewrites the source to the node address, and conntrack sends the replies back to `pod1`. This is what the simple `bridge` CNI plugin does on one node.

| Primitive | Role in pod networking |
|---|---|
| **Network namespace** | Pod's isolated stack, created by the runtime, shared by all containers (the pause container holds it) |
| **veth pair** | Point-to-point link between pod namespace and host (or bridge/OVS port) |
| **Bridge (L2 switch)** | Connects local pods' host-side veths. Learns MACs (`bridge fdb`). Proxy ARP and hairpin options |
| **Routing** | Per-pod /32 routes on the host to the veth (routed designs), or a node route for the pod CIDR |
| **Overlay device** (vxlan0, geneve, tunl0) | Encapsulates pod traffic between nodes over the underlay |
| **iptables/nftables/eBPF** | NAT (masquerade), policy, kube-proxy Service rules |
| **IPAM** | Allocates pod IPs (host-local per node, cluster-pool, cloud ENI IPs) |

#### Multi-node: how pods on different nodes talk

Each node owns a slice of the pod CIDR, which is stored in `node.spec.podCIDR`. For example, node A has `10.244.1.0/24` and node B has `10.244.2.0/24`. There are three ways to cross between nodes.

1. **Overlay.** Flannel VXLAN, Calico VXLAN or IPIP, Cilium VXLAN or Geneve, and Weave all use this. It works on any L3 network. But encapsulation costs MTU, since VXLAN adds 50 bytes, and CPU, although NIC offload helps. It also makes the traffic harder to see. The pod packet is wrapped in an outer packet that goes between the node IPs.
2. **Routed (L3, no encapsulation).** Nodes learn the pod CIDR routes through BGP (Calico, Cilium BGP or kube-router), through static routes, or through cloud route tables. Flannel's `host-gw` mode works only when the nodes share an L2 segment. Routed designs give the best performance and the easiest traceability. They need control of the underlay, or BGP peering with top-of-rack switches in a leaf-spine fabric.
3. **VPC-native or underlay IPs.** Pods get routable IPs from the fabric. Examples are AWS VPC CNI ENI secondary IPs, GKE alias IPs, Azure CNI, and SR-IOV or macvlan. There is no overlay and no NAT. The limits are NIC and IP quotas, and IPAM scale.

#### Overlay or routed: a side-by-side view

| Question | Overlay (VXLAN, Geneve, IPIP) | Routed (BGP, static, cloud routes) | VPC-native |
|---|---|---|---|
| How a pod packet travels | Wrapped in an outer node-to-node packet | Sent as-is, with routes to the next node | Sent as-is, inside the VPC |
| Extra bytes per packet | 50 (VXLAN), 20 (IPIP) | None | None |
| What the network must support | Any IP network that carries UDP or IP tunnels | Routes for each pod block, or BGP peering | Enough IP addresses per node |
| Visibility with tcpdump | Outer packets show node IPs. Inner packets need decoding | Pod IPs are visible on the wire | Pod IPs are visible on the wire |
| Typical use | Easy start, any network, cloud and labs | Bare-metal GPU clusters with a leaf-spine fabric | Managed clouds that give pods VPC IPs |

The choice of family comes first. An overlay can hide a large pod range inside a small underlay. A routed design makes every pod block a route the fabric must learn. VPC-native makes the subnet size the pod limit.

Sizing rules (*Networking and Kubernetes*, *Production Kubernetes*):

- **Subnet sizing:** reserve 4 addresses per subnet. The maximum number of nodes for an IPv4 prefix of length S is `N = 2^(32 - S) - 4`, so `S = 32 - ceil(log2(N + 4))`. For 250 nodes, `S = 32 - ceil(log2(254)) = 24`, which is a `/24` with 252 usable IPs. In VPC-native mode, pods also draw IPs or `/24` alias blocks from the VPC. Size the secondary pod CIDR, such as `10.244.0.0/14` or `/16`, for the peak of `nodes * maxPods`.
- **Routability and encryption:** making pod IPs routable on the corporate WAN uses up RFC 1918 space and exposes ephemeral IPs. Keep pod CIDRs internal, and expose services through LoadBalancers or Gateways. Before you enable CNI-level WireGuard or IPsec for all pod traffic, check whether the underlay or the mesh already encrypts. Also account for the 50 to 60 byte MTU cut and the CPU cost on high-bandwidth GPU flows.

### 3. The CNI specification

A node stuck in `NotReady` with the message "CNI plugin not initialized" lacks the piece that wires pods into the network. CNI (Container Network Interface, a CNCF project) is a minimal contract between a container runtime and a plugin executable. The runtime hands over a network config and some environment variables. The plugin does the wiring and reports back what it built.

The runtime reads its config from `/etc/cni/net.d/*.conflist`. For the primary network, the first file in lexicographic order wins. This example chains `calico`, `portmap` and `bandwidth`:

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

The config is a pipeline. `calico` creates the interface and asks `calico-ipam` for an address. The `mtu: 1450` value is the 1500-byte underlay minus 50 bytes of VXLAN overhead, as the MTU part below explains. Then `portmap` and `bandwidth` run and read the result of the step before them, so the order matters.

Plugin executables live in `/opt/cni/bin`. They include bridge, host-local, loopback, portmap, bandwidth, tuning, macvlan, ipvlan, vlan, ptp, sbr, vrf, static, dhcp and firewall. Vendor binaries include calico, cilium-cni, flannel, aws-cni, multus, sriov and rdma. The runtime runs the plugin with environment variables, and it passes the config on stdin:

| Env var | Meaning |
|---|---|
| `CNI_COMMAND` | `ADD`, `DEL`, `CHECK`, `VERSION` (and `GC` or `STATUS` in newer specs) |
| `CNI_CONTAINERID` | Sandbox ID |
| `CNI_NETNS` | Path to the network namespace (`/var/run/netns/cni-...`) |
| `CNI_IFNAME` | Interface name to create (`eth0`) |
| `CNI_ARGS` | Extra args, such as `K8S_POD_NAMESPACE=...;K8S_POD_NAME=...;K8S_POD_INFRA_CONTAINER_ID=...` |
| `CNI_PATH` | Where to find other plugins, for IPAM delegation and chaining |

`ADD` returns JSON with `interfaces`, `ips`, `routes` and `dns`. Plugins must be idempotent. They must handle partial failure, and they must not fail on a `DEL` for state that does not exist. A chained plugin receives the previous result as `prevResult`. The main plugin sets up connectivity. Then `portmap` adds the hostPort DNAT rules, `bandwidth` applies tc shaping, `tuning` sets sysctls, and `firewall` adds rules.

IPAM plugins allocate addresses. The `ipam.type` field selects one: `host-local` (per-node ranges kept in `/var/lib/cni/networks/<net>/`), `dhcp`, `static`, Calico block IPAM, Whereabouts (cluster-wide ranges for secondary networks), or Cilium's CRD-based IPAM.

```bash
ls /etc/cni/net.d /opt/cni/bin
sudo CNI_COMMAND=ADD CNI_CONTAINERID=test CNI_NETNS=/var/run/netns/pod1 CNI_IFNAME=eth0 CNI_PATH=/opt/cni/bin \
  /opt/cni/bin/bridge < /tmp/bridge.conf
cat /var/lib/cni/networks/*/*          # host-local allocated IPs (file per IP containing container ID)
journalctl -u containerd -u kubelet | grep -i cni
```

Failures that come back again and again:

- A missing or invalid config. This shows as "cni plugin not initialized", and the node stays NotReady.
- Stale IPAM allocations after crashes. A leftover file in `/var/lib/cni` keeps an address "taken", so a node with few pods can run out. Clean `/var/lib/cni/networks`.
- Non-executable binaries, or binaries with the wrong spec version.
- Plugin timeouts under load.
- Two `*.conflist` files. The first in sort order wins.
- Leftover interfaces and network namespaces after a runtime crash.

When a pod fails to start, check the config files and the IPAM state first.

### 4. Implementation families (overview)

| CNI | Data plane | Cross-node | Policy | Notes |
|---|---|---|---|---|
| **Flannel** | Linux bridge/veth; VXLAN (default) or host-gw | Overlay or L2 routes | None | Simple and minimal. Pair with Calico policy ("canal") if policy is needed |
| **Calico** | veth plus routed /32 on host; iptables or eBPF dataplane | BGP routes (no overlay), or IPIP/VXLAN/WireGuard | Rich NetworkPolicy plus GlobalNetworkPolicy | Common on bare metal. BGP peers with ToRs |
| **Cilium** | eBPF (replaces kube-proxy/iptables), veth with tc/XDP programs | Native routing, VXLAN/Geneve, BGP control plane | NetworkPolicy plus L7 policy, Hubble, ClusterMesh | Needs a modern kernel. Powerful, but complex |
| **Weave** | Overlay (sleeve or fastdp) | VXLAN-like | NetworkPolicy | Largely unmaintained |
| **AWS VPC CNI** | ENI secondary IPs, veth, host routes | VPC native | Via Calico or Cilium, or security groups for pods | IP-per-pod limits by instance type |
| **GKE and Azure CNI** | Native VPC alias IPs or vnet IPs | Native | Provider policy | |
| **Multus** | Meta-plugin. Attaches extra interfaces from NetworkAttachmentDefinition CRDs | n/a | n/a | Basis for secondary networks (RDMA, SR-IOV) |
| **kube-router, OVN-Kubernetes, Antrea, Kube-OVN** | BGP and IPVS, or OVS-based | Geneve or BGP | Policy | Alternatives for specific needs. OVN-Kubernetes is the OpenShift default |

#### Flannel, Calico and Cilium in brief

**Flannel** is the simplest choice. By default it creates a `flannel.1` VXLAN device on each node, and it learns the per-node subnet from a small file on the host. Flannel alone does not enforce NetworkPolicy. If you need policy, run it with Calico policy (Canal). Flannel is a good fit for labs and small clusters.

**Calico** routes each pod as a /32 route on the host. It can run with BGP, so the physical routers learn the pod routes and no tunnel is needed. It can also use IPIP or VXLAN when BGP is not possible. Felix, the agent on each node, programs the iptables or eBPF rules for NetworkPolicy. `calicoctl` is the command-line tool for checking the BGP peers and the policies.

**Cilium** uses eBPF programs for the datapath. It can replace kube-proxy, and it can route pod traffic natively or with VXLAN or Geneve. Hubble, its flow viewer, shows every allowed and dropped flow. Cilium also supports L7 policy, such as HTTP paths, which plain Kubernetes policy does not. It needs a recent Linux kernel.

### 5. MTU, performance and offloads

Pods can ping, and short API calls work, but a large image pull or a `git clone` hangs halfway. That is almost always an MTU problem.

The inner pod MTU equals the underlay MTU minus the encapsulation overhead. The overhead is 50 bytes for VXLAN, about 50 or more for Geneve, 20 for IPIP, 60 for WireGuard, and about 50 to 70 for IPsec ESP. A 1500-byte underlay with VXLAN gives the pods 1450. A 9000-byte jumbo underlay gives 8950. Subtract the overhead. Never add it. A pod set to 1500 on VXLAN produces 1550-byte outer packets, which the underlay will not carry.

A mismatch blackholes large packets through a PMTUD failure. PMTUD (Path MTU Discovery) relies on routers sending ICMP "fragmentation needed" messages. When a firewall blocks those messages, the sender keeps sending packets that are silently dropped. Small requests still work. The symptoms are TLS handshakes that hang, large HTTP responses that stall, and a `ping -s` that shows a size threshold. Set the MTU consistently in the CNI config or the Helm values. Verify it end to end with `ping -M do -s <size>` across nodes, as the inspection part below shows. GPU nodes that use 9000-byte frames on the data network need their secondary-interface MTUs set separately.

Each veth traversal costs CPU for every packet, because it adds two extra softirq contexts. A bridge with iptables conntrack adds latency. eBPF host routing (`bpf.hostRouting`, or "netkit" devices) skips iptables and the upper stack. Offloads help as well: GRO, GSO and TSO on veth and NICs, UDP segmentation offload for VXLAN (`tx-udp_tnl-segmentation`), and checksum offload. For multi-queue scale, tune RPS, RFS and XPS, and the IRQ affinity.

For throughput, pod-to-pod traffic over VXLAN on 25 to 100 Gb/s NICs often reaches only a fraction of line rate when untuned. Routed or eBPF native routing gets close to line rate for large flows. None of them matches RDMA. That is why GPU collectives use secondary RDMA networks. Normal TCP passes every packet through the kernel stack on both ends. RDMA lets the NIC move data directly, with the CPU mostly out of the loop. The CNI path, with its veths, bridges and encapsulation, keeps the kernel in the middle of every packet. That is fine for web traffic but too slow for training-step bursts.

Keep storage and collective traffic off the CNI where possible. Separate the control-plane traffic from the bulk traffic. Set the MTU consistently before you tune anything else.

### 6. Inspecting pod networking on a node

Work outward from the pod. Find its network namespace, check the interfaces, routes and rules on each side of the veth pair, and then trace the packets that leave the node.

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

Each command answers one question. Which namespace is it? Which address does it have? Which host interface is its peer (match `ifindex` and `iflink`)? Which route does it use? Where does the packet go next?

Cilium offers `cilium status`, `cilium endpoint list`, `cilium bpf endpoint list`, `hubble observe --pod ns/pod` and `cilium monitor --type drop`. Calico offers `calicoctl node status` (for BGP peers), `calicoctl get workloadendpoint -o wide`, `ip route` for the `proto bird` routes, and the Felix logs.

#### Pod to pod across nodes: a walk-through

When pods on the same node talk but pods on different nodes do not, follow the packet in this order:

1. Find the pods' nodes with `kubectl get pods -n serving -o wide`.
2. From the source node, check that a route exists for the remote pod CIDR: `ip route | grep 10.244.2`. For VXLAN, check the device: `ip -d link show vxlan.calico` or `flannel.1`.
3. From the source pod, ping the remote pod IP. Then capture on both sides: `tcpdump -ni eth0 udp port 4789` on the source node, and the same command on the destination node.
4. If the encapsulated packets leave node A but never arrive at node B, the underlay firewall or security group is blocking them. Check UDP 4789 (VXLAN), 8472 (Flannel VXLAN), 6081 (Geneve), IP protocol 4 (IPIP), TCP 179 (BGP) and UDP 51820 (WireGuard).
5. If the packets arrive at B and the replies never come back, check the return route on B, and check any policy on B.

### 7. GPU cluster networking: host networking, RDMA, SR-IOV, Multus and NCCL

A distributed training step ends with a collective operation, such as an all-reduce, in which every GPU exchanges data with the others. The speed of the network decides how long each step waits. So a GPU cluster uses more than one network.

**Host networking** is the simplest path. With `hostNetwork: true`, the pod shares the node's network namespace and uses the node's NICs directly. There is no veth, no bridge and no overlay, so the speed is the NIC's speed. The cost is isolation. The pod sees every host interface, port conflicts can happen, NetworkPolicy does not apply, and DNS needs `dnsPolicy: ClusterFirstWithHostNet`. Single-tenant training nodes often use host networking for this reason.

**RDMA** (Remote Direct Memory Access) lets one machine write into another machine's memory through the NIC, with little CPU work. It runs over an InfiniBand fabric, or over Ethernet as RoCEv2 (RDMA over Converged Ethernet). **GPUDirect RDMA** goes one step further. The NIC reads and writes GPU memory directly, so the data never passes through host memory.

**SR-IOV** (Single Root I/O Virtualization) splits one physical NIC into several virtual functions (VFs). Each VF is a small PCIe device that can be handed to one pod. That gives hardware isolation, with the pod owning its own queue pairs and its own netdev.

**Multus** is a meta-plugin. It lets a pod have more than one network interface. The primary CNI still creates `eth0`. Multus then attaches extra interfaces, such as `net1` and `net2`, as described by NetworkAttachmentDefinition objects. The pod asks for them with an annotation:

```yaml
apiVersion: k8s.cni.cncf.io/v1
kind: NetworkAttachmentDefinition
metadata:
  name: rdma-net-a
  namespace: ml
spec:
  config: '{ "cniVersion": "0.3.1", "type": "macvlan", "master": "ens1f0", "mode": "bridge",
            "ipam": { "type": "whereabouts", "range": "192.168.10.0/24" } }'
---
apiVersion: v1
kind: Pod
metadata:
  name: trainer-0
  namespace: ml
  annotations:
    k8s.v1.cni.cncf.io/networks: rdma-net-a
spec:
  containers:
    - name: trainer
      image: example.com/trainer:latest
```

**NCCL** is the NVIDIA library that moves data between GPUs. At start-up it picks a transport for each link. Inside one node, it uses NVLink or PCIe. Between nodes, it uses InfiniBand or RoCE when it can see the devices. If it cannot, it falls back to plain TCP sockets, which are much slower. The pod needs several things for NCCL to pick the fast path:

1. **Shared memory.** NCCL uses `/dev/shm`. Containers get only 64 MiB there by default. Mount an `emptyDir` with `medium: Memory` at `/dev/shm`, with a size limit that fits the job.
2. **Memory locking.** Add the capability `IPC_LOCK` and set the memlock limit to unlimited, so RDMA can pin memory.
3. **The RDMA devices.** `/dev/infiniband/uverbs*` and `/dev/infiniband/rdma_cm` must be visible in the pod.
4. **The right adapter.** `NCCL_IB_HCA` selects the InfiniBand or RoCE devices. `NCCL_SOCKET_IFNAME` selects the interface that NCCL uses for its bootstrap sockets.
5. **Visible transport.** `NCCL_DEBUG=INFO` prints the chosen transport in the log. Look for `NET/IB` for RDMA, and `NET/Socket` for the slow fallback.

Checks you can run in the pod or on the node:

```bash
ibstat                                  # port state should be Active, with the expected rate
ibv_devinfo | head -20                  # HCA names, firmware, and port state
rdma link show                          # RDMA links and their state
ls /dev/infiniband                      # uverbs* and rdma_cm must be present
lsmod | grep nvidia_peermem             # GPUDirect RDMA kernel module on the host
ib_write_bw <peer-ip>                   # bandwidth test between two pods (start the server side first)
NCCL_DEBUG=INFO torchrun ... 2>&1 | grep -E "NET/(IB|Socket)"
```

The order of the secondary networks matters on a rail-optimized server. Each GPU pairs with a dedicated NIC on the same PCIe switch. The next checkpoint explains why the names must follow a fixed order.

### 8. Troubleshooting matrix

Find the row that matches the symptom, and run the check. It is the first check, not the only one.

| Symptom | Likely cause | Check |
|---|---|---|
| Node `NotReady` "cni plugin not initialized" | CNI not installed or misconfigured | `/etc/cni/net.d`, CNI DaemonSet logs |
| Pod stuck `ContainerCreating` "failed to set up sandbox" | CNI ADD failure, IPAM exhausted, MTU or sysctl error | kubelet and containerd logs, `/var/lib/cni`, IP pool usage |
| Pod can reach node but not other pods | Overlay port blocked (UDP 4789 or 8472), wrong MTU, no routes between nodes, policy | `ip route`, firewall, `tcpdump` on the underlay, BGP status |
| Same node OK, cross-node fails | Cross-node path (routes or encapsulation) | Node routes for the remote CIDR, VXLAN FDB entries, BGP |
| Pod to Internet fails | Missing masquerade or NAT, route, DNS | `iptables -t nat -L POSTROUTING`, node egress, CNI `natOutgoing` |
| Large transfers stall; small OK | MTU mismatch, or PMTUD blocked | `ping -M do -s`, set the CNI MTU, check ICMP frag-needed |
| Intermittent drops under load | conntrack full, softirq or CPU saturation, ring buffers | `conntrack -S`, `nstat`, `ethtool -S`, `mpstat`, IRQ balance |
| Duplicate or stale IPs | IPAM leaks after crashes | Clean allocations, `calicoctl ipam check`, GC |
| Hairpin or same-pod Service fails | Bridge hairpin mode off | `bridge link` hairpin flag, CNI `hairpinMode` |
| Secondary interface missing | Multus annotation typo, NAD namespace or name, device plugin resource not allocated | `kubectl describe pod`, the `k8s.v1.cni.cncf.io/network-status` annotation, Multus logs |
| NCCL falls back to TCP | RDMA device not in container, GID, MTU or topology, `NCCL_IB_DISABLE`, peermem | `NCCL_DEBUG=INFO`, `ibv_devinfo`, `ib_write_bw` in the pod (see the GPU cluster networking part) |
| Slow pod network on VXLAN | Offloads disabled, small MTU, CPU-bound encapsulation | `ethtool -k`, `mpstat`, switch to native routing or eBPF |

Example: `pip install` hangs on a training pod while a health check responds instantly. Small packets work and large ones do not, so use the MTU row. Run `ping -M do` at increasing sizes. If the largest size that succeeds matches your computed MTU, set the CNI MTU consistently.

### Common mistakes

- Assuming Kubernetes handles pod networking by itself. The node still needs a working CNI and routes for the pod CIDRs.
- Overlapping pod or Service CIDRs with node or corporate networks.
- An inconsistent MTU across nodes or CNIs, or ignoring the encapsulation overhead.
- Leaving the `br_netfilter` and `ip_forward` sysctls unset.
- Running two CNI configs. Stale state after a CNI change survives unless you clean `/etc/cni/net.d`, `/var/lib/cni`, the interfaces and the iptables rules.
- Expecting primary-CNI performance for RDMA or NCCL traffic, or running collectives over the overlay.
- Giving GPU pods secondary interfaces in an order that does not match the GPU rails.
- Using hostNetwork widely for convenience, which loses policy and isolation.
- Not monitoring IPAM utilisation and per-node IP limits, especially with cloud VPC CNIs.

People often fix the layer they can see, which is the pod spec. The fault often sits in the bridge, the route or the MTU underneath. Check each layer in order.

### Interview angles

- "What is the Kubernetes network model? What does a CNI plugin actually do?"
- "Walk through pod-to-pod traffic across nodes with VXLAN vs BGP routing."
- "What are veth pairs, bridges, and network namespaces? How would you build pod networking by hand?"
- "What is Multus, and why do GPU clusters use it?"
- "How do SR-IOV and RDMA devices get into a pod?"
- "Pods can ping, but large downloads stall. Why?" (MTU and PMTUD.)
- "How do you debug a pod stuck in ContainerCreating with a CNI error?"
- "Why is the default CNI path not used for NCCL?"

### How it fails

In simple words, these are the pod networking failures that show up most often. Each item gives the symptom, the cause and the first check.

1. **A node is NotReady with a CNI message.** The CNI config or the CNI agent is missing or broken. Check `/etc/cni/net.d` and the CNI pods on that node.
2. **A pod stays in ContainerCreating with a sandbox error.** The CNI ADD failed, or IPAM has run out. Check the kubelet log, then `/var/lib/cni`.
3. **Pods on the same node talk, but pods on different nodes do not.** The route or the tunnel between nodes is broken. A full case is in the console section.
4. **Small requests work, but large downloads stall.** The MTU is too big for the tunnel, and the ICMP messages are blocked. A full case is in the console section.
5. **A pod has no `net1` interface.** The Multus annotation is misspelled, or the NetworkAttachmentDefinition is in another namespace. Check `kubectl describe pod` and the network-status annotation.
6. **NCCL runs slowly.** It fell back to sockets. Check `NCCL_DEBUG=INFO` for `NET/Socket`, then check the RDMA devices in the pod.
7. **IPs run out on one node with few pods.** Stale IPAM files from earlier crashes still hold addresses. Compare them with the live sandboxes, then clean the orphans.
8. **A pod cannot reach its own Service.** The hairpin rule or the bridge hairpin mode is missing. Check `bridge link` for the hairpin flag.

### Checkpoint questions (20)

<details>
<summary>1. What are the three fundamental rules of the Kubernetes "IP-per-Pod" networking model?</summary>

1. **Every Pod gets its own unique IP** in the cluster. Its containers share it.
2. **All Pods reach all other Pods on any node without NAT.** The destination sees the sender's real Pod IP, never a SNAT-rewritten host IP.
3. **Node agents (`kubelet`, `kube-proxy`, host-networked daemons) reach all Pods on their node without NAT.**
</details>

<details>
<summary>2. How does a Linux `veth` pair work, and how do you match a Pod's `eth0` to its peer `cali*`/`veth*`/`lxc*` interface on the host?</summary>

A `veth` pair is a virtual patch cable. A frame sent into one end comes out the other, even across network namespaces. To find the host-side peer:
1. Inside the Pod's namespace, run `cat /sys/class/net/eth0/iflink` (or `ip link show eth0` and read `eth0@if<N>`). `<N>` is the peer's `ifindex` in the host namespace.
2. On the host, run `ip -o link | grep "^<N>:"` (or compare `/sys/class/net/*/ifindex`) to get the interface, e.g. `cali1234abcd`, `lxc5678` or `veth90ab`.
</details>

<details>
<summary>3. In a bridge-based CNI (`cni0`), what happens to MAC and IP addresses when `pod1` (`10.244.1.11`) pings `pod2` (`10.244.2.7`) on a different node via native L3 routing?</summary>

1. `pod1` sees that `10.244.2.7` is outside its /24. It ARPs for its gateway (the `cni0` IP `10.244.1.1` on Node A) and sends a packet with **src IP `10.244.1.11`, dst IP `10.244.2.7`, dst MAC = `cni0` MAC**.
2. Node A's kernel leaves the IPs unchanged (**no NAT**), looks up `10.244.2.0/24 via <Node_B_IP>`, and rewrites the L2 header. The source MAC becomes the Node A NIC, and the destination MAC becomes the Node B NIC or the ToR router.
3. Node B routes `10.244.2.7` to `cni0` and `veth-pod2`, and delivers it to `pod2` with source IP `10.244.1.11` intact.
</details>

<details>
<summary>4. How does `/etc/cni/net.d/*.conflist` selection work when multiple files exist?</summary>

`containerd` or `CRI-O` loads the **first valid `.conf` or `.conflist` in lexicographic order**, for example `00-multus.conf` before `05-cilium.conf` before `10-calico.conflist`. If you switch from Calico to Flannel (`10-flannel.conflist`) and leave `10-calico.conflist` in place, Calico sorts first (`c` comes before `f`) and keeps being used.
</details>

<details>
<summary>5. What is CNI plugin chaining in a `.conflist`, and how do `portmap` and `bandwidth` work?</summary>

The `"plugins": [...]` array is an ordered pipeline. It runs in order on `ADD` and in reverse order on `DEL`.
1. **Primary plugin** (`calico`, `bridge` or `cilium-cni`): creates the `veth` pair, calls `ipam`, assigns the IP and routes, and outputs JSON.
2. **`portmap`**: receives the primary result as `prevResult` on stdin. If the Pod declares a `hostPort`, it installs host `iptables` or `nftables` `DNAT` rules.
3. **`bandwidth`**: reads the `kubernetes.io/ingress-bandwidth` and `egress-bandwidth` annotations and configures Linux `tc` (TBF or `ifb`) rate limits on the Pod's veth.
</details>

<details>
<summary>6. Compare the three main CNI IPAM models: `host-local`, `calico-ipam`/`cilium` cluster-pool, and `whereabouts`.</summary>

- **`host-local`:** allocates from the node's fixed `node.spec.podCIDR` (a `/24`). It keeps one file per IP under `/var/lib/cni/networks/<net-name>/<ip>` that holds the sandbox ID. It is fast and makes no API calls. A hard crash can leak IPs until they are cleaned.
- **`calico-ipam`/`cilium` cluster-pool:** allocates CIDR blocks to nodes on demand. For example, Calico uses `/26` blocks of 64 IPs stored in `IPAMBlock` CRDs. Nodes that are low on IPs can borrow blocks, and blocks can be reclaimed.
- **`whereabouts`:** cluster-wide IPAM, with its state in CRDs (`IPPool`, `OverlappingRangeIPReservation`). It is used with **Multus secondary networks** (`macvlan`, `ipvlan`, `sriov`) where nodes share one flat L2 or RDMA subnet, such as `192.168.10.0/24`.
</details>

<details>
<summary>7. Calculate the inner Pod MTU on a 1,500-byte underlay for (a) native routing/BGP, (b) `IPIP`, (c) `VXLAN`/`Geneve`, (d) `WireGuard`.</summary>

- **Native/BGP:** no encapsulation, so **1500**.
- **IPIP (`tunl0`):** the outer IPv4 header is 20 bytes, so 1500 - 20 = **1480**.
- **VXLAN / base Geneve:** outer Ethernet 14 + IPv4 20 + UDP 8 + VXLAN 8 = 50, so 1500 - 50 = **1450**. Geneve with TLV options or an IPv6 outer header needs 60 to 80 bytes.
- **WireGuard (IPv4):** 60 bytes (80 for IPv6), so 1500 - 60 = **1440**.
</details>

<details>
<summary>8. Why do Pods with a misconfigured MTU succeed on `ping` and short `curl` health checks, but hang on `git clone`, `pip install` or TLS handshakes?</summary>

Short packets (a ping is about 84 bytes, and `GET /healthz` is about 200) are far below any MTU. Failures start with big packets, such as a TLS certificate chain or full 1,500-byte TCP segments. With Pod `eth0` at `mtu 1500` over a 1450 VXLAN path, the encapsulated packet reaches 1,550 bytes, and the underlay drops it. If a firewall blocks the PMTUD `ICMP Fragmentation Needed` message, the connection falls into a **PMTUD black hole**, and TCP stalls.
</details>

<details>
<summary>9. Why does `ping -M do -s 1422 <peer-pod-ip>` test a 1450-byte Pod MTU?</summary>

`-s 1422` sets the ICMP payload size, and `-M do` sets the `DF` (Don't Fragment) bit. Add the 8-byte ICMP header and the 20-byte IPv4 header: 1422 + 8 + 20 = **1450**. If `-s 1422` succeeds and `-s 1423` fails with `Frag needed and DF set (mtu = 1450)`, the end-to-end path MTU is confirmed as 1450.
</details>

<details>
<summary>10. Why do AI clusters use a dual-network architecture (primary CNI on `eth0` + secondary RDMA networks `net1..net8`) instead of running NCCL over the primary CNI?</summary>

1. **Overhead:** overlays, `veth` traversals, `iptables`, `conntrack` and kernel TCP/IP cannot deliver 400 Gb/s RDMA line rate. GPUDirect RDMA bypasses the host CPU and kernel stack through hardware queue pairs on the ConnectX NIC.
2. **Isolation and QoS:** `eth0` carries the control plane, kubelet heartbeats, DNS and API traffic. The rail fabric (`net1..net8`) carries 3.2 Tb/s of NCCL bursts over InfiniBand or RoCEv2. Separation means training bursts never starve heartbeats or trigger false `NotReady` evictions.
</details>

<details>
<summary>11. How does `Multus` work with `NetworkAttachmentDefinition` (`NAD`) CRDs and the `k8s.v1.cni.cncf.io/networks` annotation?</summary>

1. Multus installs itself as the first file (`00-multus.conf`) in `/etc/cni/net.d/`.
2. On `RunPodSandbox`, it first calls the primary CNI (Calico or Cilium), which attaches **`eth0`**.
3. It reads the Pod's `k8s.v1.cni.cncf.io/networks: rdma-net-a, rdma-net-b` annotation and fetches the matching `NAD` CRDs. It then invokes the secondary plugins (`macvlan`, `sriov`, `host-device`, `ipoib`) in the listed order to attach `net1`, `net2` and so on. It writes the IPs, MACs and device info to the `k8s.v1.cni.cncf.io/network-status` annotation.
</details>

<details>
<summary>12. Compare three ways to expose RDMA NICs to GPU Pods: (a) `hostNetwork: true`, (b) `macvlan`/`ipvlan` + `rdma-shared-device-plugin`, (c) `SR-IOV`.</summary>

| Approach | Isolation | RDMA / RoCE support | Best when |
|---|---|---|---|
| **`hostNetwork: true`** | **None** (shares host netns, sees all interfaces and ports) | Full native access to all host RDMA devices | Single-tenant bare metal where one training Pod owns the 8-GPU node |
| **`macvlan` + `rdma-shared-device-plugin`** | Isolated netns with its own MAC and IP (`net1..N`). Shares the physical RDMA device (`/dev/infiniband/uverbs*`) | Full RoCEv2 GPUDirect RDMA without SR-IOV VFs | Multi-Pod, multi-NIC RoCEv2 nodes without VF complexity |
| **`SR-IOV`** (`sriov-cni` + VF device plugin) | **Hardware VF isolation**: own PCIe VF, netdev and RDMA Verbs context | Full InfiniBand (`ib-sriov-cni`) and RoCEv2 line rate with hardware QoS, PKey and VLAN | Multi-tenant GPU clouds, and fractional-node (1 to 4 GPU) pods that need strict isolation |
</details>

<details>
<summary>13. Why must the ordering of secondary networks (`rail-0, rail-1, ..., rail-7`) be deterministic on an 8-GPU rail-optimized server?</summary>

Each GPU (0 to 7) pairs with a dedicated 400G ConnectX-7 NIC (0 to 7) under the same PCIe switch (`PIX`). In random order, `net1` might sit on Socket 1 while `GPU 0` is on Socket 0. Traffic then crosses the slow inter-socket link instead of direct PCIe P2P (GPUDirect RDMA), which can cut collective bandwidth by 50 to 70 percent. A deterministic `rail-0..7` order keeps `net1..net8` mapped one to one onto `GPU 0..7`.
</details>

<details>
<summary>14. What are the five requirements inside a Pod for `GPUDirect RDMA` (NCCL over RoCEv2 or InfiniBand) to work without falling back to TCP?</summary>

1. **Host kernel module:** `nvidia_peermem` (or DMA-BUF) is loaded. Check with `lsmod | grep nvidia_peermem`.
2. **RDMA devices injected:** `/dev/infiniband/uverbs*` and `/dev/infiniband/rdma_cm` are mounted (through the RDMA shared device plugin, the SR-IOV device plugin, or the GPU or Network Operator).
3. **Pinned memory:** `securityContext.capabilities.add: ["IPC_LOCK"]` and `ulimit memlock: unlimited`.
4. **Matching user-space Verbs libraries:** `libibverbs` and `mlx5` providers that are compatible with the host OFED or DOCA driver.
5. **PCIe and NUMA alignment, and NCCL environment variables:** the GPU and NIC sit under the same PCIe root complex, and `NCCL_IB_HCA`, `NCCL_CROSS_NIC` and `NCCL_IB_GID_INDEX` are set.
</details>

<details>
<summary>15. How does AWS VPC CNI (`aws-node`) differ from overlay CNIs like Flannel, and what scaling limit can it hit on smaller EC2 instance types?</summary>

It builds no overlay. It attaches Elastic Network Interfaces (`ENI`s) to the node and gives Pods **real VPC secondary IPv4 addresses**, using a `veth` and host `/32` policy routes.
- **Advantage:** no encapsulation overhead, native VPC routing, security groups for Pods, and ALB `target-type: ip`.
- **Limitation:** each instance type has a hard cap of `max_ENIs * (IPv4_addresses_per_ENI - 1)` Pod IPs. Subnets can also run out of IPs on large clusters, unless prefix delegation (`/28`) or IPv6 is enabled.
</details>

<details>
<summary>16. For N = 500 nodes in a subnet where the cloud reserves 4 IPs, what is the largest prefix length S?</summary>

`S = 32 - ceil(log2(N + 4)) = 32 - ceil(log2(504)) = 32 - 9 = /23`. A `/23` provides 2^9 - 4 = 508 usable node IPs.
</details>

<details>
<summary>17. What causes a Pod to stick in `ContainerCreating` with `failed to allocate for range 0: no IP addresses available in range set` even with only 20 Pods on the node?</summary>

An IPAM leak in `host-local`, Calico or Whereabouts. The `containerd` or the node crashed before `CNI_COMMAND=DEL` finished for terminated sandboxes. That left stale reservation files in `/var/lib/cni/networks/<net-name>/`, or stale `IPAMBlock` or `ippools.whereabouts.cni.cncf.io` records in the API. Fix it by comparing the container IDs in those files with the live sandboxes from `crictl pods -q`, and removing the orphans. Or run `calicoctl ipam check --show-problem-ips`. Then move to a CNI version that supports `CNI_COMMAND=GC`.
</details>

<details>
<summary>18. What is `netkit` (BPF-programmable network devices, Linux 6.7+) and how does it improve on `veth`?</summary>

A `veth` pair crosses the networking stack and raises a softirq (the `NET_RX_SOFTIRQ` backlog) at the Pod and host namespace boundary. `netkit` is a virtual device pair built for containers. Cilium's eBPF programs run directly in the Pod's transmit path, which avoids the second softirq context switch on the host. That cuts pod-to-host latency and softirq CPU.
</details>

<details>
<summary>19. How do NVIDIA BlueField DPUs offload Pod networking (`OVN-Kubernetes` / `SR-IOV switchdev`) from host CPUs?</summary>

The physical ports, an embedded ARM complex and a ConnectX eSwitch live on the DPU. Each Pod gets an **SR-IOV VF** in its namespace. The matching **VF Representor** connects to OVS or OVN on the DPU's ARM cores. Active flows (routing, Geneve or VXLAN encapsulation and decapsulation, security policy, encryption) are **hardware-offloaded** (`tc flower` or `hw-tc-offload`) into the ConnectX eSwitch ASIC. Host CPUs therefore spend no cycles on CNI switching or firewalling.
</details>

<details>
<summary>20. Walk through diagnosing Pods on the SAME node that talk fine while Pods on DIFFERENT nodes cannot.</summary>

Intra-node traffic stays on the local bridge and veths, so a failure that only crosses nodes points at the route between nodes or at the overlay path:
1. **Underlay firewalls and security groups:** is VXLAN (`UDP 4789`, or Flannel `UDP 8472`), Geneve (`UDP 6081`), IPIP (IP protocol 4), BGP (`TCP 179`) or WireGuard (`UDP 51820`) blocked between the nodes?
2. **Host routes on Node A:** run `ip route show` for `10.244.2.0/24`. It should point at Node B, or at `vxlan.calico`, `cilium_vxlan` or `tunl0`.
3. **BGP peering** (routed mode): run `calicoctl node status` or `cilium bgp peers`.
4. **Packet capture** on both the overlay and the underlay while pinging across nodes: `tcpdump -ni vxlan.calico` and `tcpdump -ni eth0 udp port 4789`. This shows whether encapsulated packets leave Node A and arrive at Node B.
</details>
## 5.15 NetworkPolicy and the kernel: netfilter, conntrack and eBPF

### Basics before you start

In simple words, a NetworkPolicy is a rule that says which pods may talk to which other pods, and on which ports. By default Kubernetes lets every pod talk to every pod. A NetworkPolicy closes that gap. Some words come up again and again in this part.

- **Pod selector.** A label match that picks the pods a policy applies to, such as `app: vllm`.
- **Namespace selector.** A label match on namespaces, such as `kubernetes.io/metadata.name: edge`.
- **Ingress and egress.** Ingress is traffic coming into a pod. Egress is traffic leaving a pod.
- **Default deny.** A policy that selects every pod and allows nothing, so only the allow rules you add get through.
- **Enforcement.** The CNI does the blocking. The NetworkPolicy object only describes the rules. A CNI that does not enforce policy accepts the objects and ignores them.
- **Conntrack.** The kernel's table of open connections. Replies to an allowed connection pass without being checked again.

A tiny example: the model server `vllm` in namespace `serving` should accept traffic only from the gateway pods in namespace `edge`, on port 8000. One NetworkPolicy with one pod selector and one ingress rule describes that.

### 1. The NetworkPolicy API

Without a policy, every pod can reach your model server. A `NetworkPolicy` closes that gap, but its rules are easy to misread. Think of a policy as a guest list. Pods that no list names can come in freely. But once a list names the model server, anyone not on a list is turned away. Lists from different teams add up. Nothing on one list ever removes a name from another.

A `NetworkPolicy` belongs to one namespace. It is additive, and it works from an allow-list. It selects pods with `podSelector` in its own namespace. A pod that no policy selects for a direction is **non-isolated** in that direction, which means all traffic is allowed. Once at least one policy selects the pod and lists that direction in `policyTypes`, the pod is **isolated** in that direction. Only the union of all the applicable policies gets through.

There are no deny rules and no ordering. Policies are stateful. Reply traffic for an allowed connection is allowed through connection tracking. A policy describes the direction in which the connection is started.

`policyTypes` always defaults to `Ingress`. It defaults to `Egress` only when the policy has egress rules. Set it explicitly. Enforcement belongs to the CNI, not to the API. With a CNI that does not support NetworkPolicy, such as plain Flannel or a basic bridge, the API accepts policies and silently ignores them.

The manifest has two halves. The ingress half decides who may reach the model. The egress half decides where the model may call. Ports 9000 to 9010 are eleven ports in one rule. A gateway pod in `edge` that calls vLLM on port 8000 matches both the namespace and the `app: gateway` label in the first `from` element, so it is allowed. An `app: debug` pod in `edge` fails the label check, and it is not inside `10.20.0.0/16`, so it is refused.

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

Inside one `from` or `to` list, each element is **ORed** with the others. Inside one element, `namespaceSelector` and `podSelector` are **ANDed**. The rule then matches pods with that label in namespaces with that label. The YAML dash decides which one you wrote. A missing dash quietly widens or narrows the door.

For a single element that has both selectors, there are four cases. A pod with the label in the right namespace is allowed. A pod with the label in the wrong namespace is refused. A pod in the right namespace without the label is refused. A pod with neither is refused. Checking these four cases before you ship catches most AND-versus-OR mistakes. For example, `app: gateway` in `edge` is allowed. The same label in `serving` fails the namespace check.

- An element with only a `podSelector` means pods in the policy's own namespace.
- An element with only a `namespaceSelector` means all pods in the matching namespaces.
- An empty `namespaceSelector: {}` matches all namespaces. An empty `podSelector: {}` matches all pods in scope.
- Use `ipBlock` for addresses outside the cluster. Pod IPs are ephemeral, and how `ipBlock` treats them depends on the CNI. Every namespace carries the label `kubernetes.io/metadata.name: <name>`, so selecting a namespace by name is reliable.
- An empty `ingress: []`, or a policy with `policyTypes: [Ingress]` and no rules, denies all ingress. `ingress: [{}]` allows all ingress. The protocol defaults to TCP. Named ports resolve for each target pod. `endPort` covers a range. SCTP depends on the CNI. Leaving out `ports` allows any port.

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
        - ipBlock: { cidr: 169.254.20.10/32 }          # NodeLocal DNSCache (see the DNS part)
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

The layers work like this. The first policy closes the doors. The second restores DNS, which is the most common surprise after a default deny. The third opens the team's own rooms to each other.

Design guidance: start with default-deny ingress everywhere, because that is the lowest-risk step. Then add default-deny egress, with explicit allowances for DNS, the API server, storage, registries and monitoring. Roll out gradually. Calico staged policies, Cilium audit mode and Hubble show what would be blocked before enforcement starts. Manage the policies as code through GitOps, with `app`, `tier` and `team` labels and shared building-block policies. That gives a history of every widened allowance. Review policy changes like code. Ask which pods the policy selects, which new flow it allows, and whether it leaves the default deny in place. Start with ingress, and add egress only after audit mode shows what it would block.

### 2. Things NetworkPolicy does not do (and traps)

A default deny applied on Monday, followed by failing readiness probes on Tuesday, is a gap in what the policy covers. It is not a policy bug. These are the common traps:

| Gap or trap | Detail | Mitigation |
|---|---|---|
| No cluster-wide policy | Policies are namespaced, so platform-wide rules repeat in every namespace | Admin or baseline policies, CNI global policies, Kyverno generating default policies |
| No explicit deny or ordering | Cannot say "allow all except X" across policies | CNI extended policies with ordering and deny (Calico, Cilium, AdminNetworkPolicy) |
| No L7 (HTTP path, gRPC method, DNS names) | Only L3 and L4 | CiliumNetworkPolicy L7, Istio AuthorizationPolicy, proxies |
| No FQDN egress | `ipBlock` needs static IPs, and SaaS endpoints change | Cilium `toFQDNs`, Calico DNS policy (Enterprise), egress proxies |
| Node-local traffic | Traffic from the pod's own node (kubelet probes, hostPort) is generally allowed by CNIs. Cross-node host traffic varies | Know your CNI (Calico `defaultEndpointToHostAction`, Cilium host policies). Make sure probes work with deny |
| `hostNetwork` pods | Not subject to pod NetworkPolicy | Pod Security to restrict hostNetwork, and host firewall policies |
| Service IPs | Policies see pods (after DNAT) in most CNIs. `ipBlock` on a ClusterIP is unreliable | Match the backend pods by labels |
| Egress to cluster services | Targets pod endpoints (after NAT), not the ClusterIP, except in pre-NAT implementations | Test it. Prefer selectors |
| API server access | Egress to `kubernetes.default` is a node or control-plane IP | Allow an `ipBlock` for control-plane IPs, or Cilium `toEntities: kube-apiserver` |
| Admission webhooks | The API server must reach the webhook pods | Allow ingress from control-plane CIDRs or nodes to the webhook ports |
| Probes | Kubelet probes come from the node | Allowed by default in most CNIs. With host firewalls, allow node to pod |
| Multi-network pods | Policy covers only the primary CNI interface. Multus and RDMA interfaces bypass it | Treat RDMA fabrics as separate trust domains (VLAN or PKey). `MultiNetworkPolicy` where supported |
| Cross-cluster or external traffic | Load balancers may SNAT the source IP, which breaks `ipBlock` | `Local` policy, PROXY protocol, or L7 auth |
| Policy creation races | A pod can start before its policy is programmed | Some CNIs block endpoint creation until the policy is loaded (Cilium). Readiness gating |
| Logging | The standard API has no logging | Calico flow logs or the log action, Cilium Hubble |

Treat this table as a list of questions to ask before go-live. For probes, test on the node itself, because policy text alone will not tell you what happens. The traps that hit AI platforms hardest are probes, webhooks and RDMA.

### 3. How enforcement works in the kernel

An established flow is allowed straight away. A new connection goes through admin policy first, then namespace policy, then baseline policy when the pod is not isolated. Think of an airport. Conntrack is the record of the passengers already on the plane. The checkpoints run only for new arrivals.

#### Netfilter basics and conntrack

Pod egress is caught on the host-side veth, or by tc ingress on the veth. Pod ingress is caught when the packet is delivered to the veth. Node-to-pod traffic is caught too. Netfilter provides the hooks `PREROUTING`, `FORWARD`, `INPUT`, `OUTPUT` and `POSTROUTING`, which iptables and nftables use.

Conntrack tracks flows, so a rule can match `ESTABLISHED,RELATED` and let replies pass automatically. This is the stateful property. Entries persist across rule changes. That means an established connection can keep running after you apply a policy that blocks new ones. This is a common surprise during testing. To cut existing flows, delete the entries with `conntrack -D`, or use CNI features that flush on a policy change.

### 4. Testing and debugging

Define the exact flow first. Name the source pod, the destination pod or IP, the port and the direction. Then identify the policies at both ends and predict the result. Only then test. If the prediction and the test disagree, your mental model is wrong.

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

Read the output as evidence. A `DROPPED` verdict from `hubble observe`, with a reason that names the rule family, confirms a policy drop. So does a counter that rises on a Calico `DROP` rule. If neither changes while the connection still times out, the packet never reached the policy engine. The cause is further down the path.

#### Testing a policy step by step

1. Write the flow in one line: source namespace and pod, destination pod and port, and the expected verdict.
2. List the policies in both namespaces, and check the labels on the namespaces and the pods.
3. Predict the result for both the allowed flow and a flow that should be denied.
4. Run a test from a netshoot pod in the source namespace, with `nc -vz -w 3` for TCP. Test the deny case too. Many people test only the allow path.
5. If the result does not match, read the drop counters or the Hubble verdicts. A timeout alone does not tell you which side dropped the packet.
6. Fix one thing, then repeat the same two tests. Keep the test pod and the commands so the same checks can run again after the next change.

| Symptom | Likely cause | Fix |
|---|---|---|
| Everything breaks after default-deny | DNS egress missing, or probes, webhooks or the API server blocked | Add a DNS allow, check kubelet probe paths, allow control-plane to webhook |
| Policy has no effect | CNI does not enforce policy, wrong namespace or labels, `policyTypes` missing | Verify CNI support, `kubectl get netpol -o yaml`, label match |
| Allowed flow still blocked | Missing reverse policy at the other end (ingress on the destination and egress on the source if both are isolated) | Check both sides, named port mismatch, SNAT hides the source IP |
| Established connection survives a new deny | conntrack | Delete the conntrack entries, or restart the connection |
| `ipBlock` for pod IPs doesn't work | Pod IPs are not meant for ipBlock, or SNAT is in the path | Use podSelector or namespaceSelector |
| Works from node, not from pod | Node-origin traffic is exempt | Test from a pod in the right namespace |
| Intermittent failures after pod restarts | Endpoint policy not yet programmed, or ipset sync delay | Readiness gates, CNI settings for policy-before-start |
| Egress to Internet blocked unexpectedly | Default-deny egress with no `world` allow, or NAT interplay | Add an explicit egress rule, check proxies |
| Cross-namespace allow not working | Namespace label mismatch (`kubernetes.io/metadata.name`), AND or OR error | Review the `from` list structure |
| NCCL or MPI works across tenants | Secondary network not under policy | Enforce at the fabric, VLAN or PKey level |
| High CNI agent CPU during policy churn | Too many policies or selectors, frequent label changes | Consolidate, avoid per-job unique policies, use stable labels |

Before you widen any policy, run a trace to confirm which side drops the packet. A timeout looks the same from the source's egress and from the destination's ingress.

### Common mistakes

- Creating NetworkPolicies on a CNI that does not enforce them, then believing the cluster is segmented.
- Default-deny egress without DNS, the API server or the probes. That breaks operators and webhooks.
- Misreading AND versus OR in selectors, usually because of a missing dash.
- Using `ipBlock` for pod or Service IPs, and ignoring SNAT.
- Assuming the policy covers `hostNetwork` pods, node processes and secondary (Multus or RDMA) interfaces.
- Testing only from the node, which is exempt. Testing only the allow path and never the deny.
- Forgetting both directions. The destination's ingress and the source's egress must both permit the flow.
- Creating a unique policy per job at scale, which causes agent churn.
- Skipping audit mode and flow visibility, or applying a cluster-wide deny at peak hours.
- Treating NetworkPolicy as the only isolation. It does not replace authentication, authorization, mTLS, runtime isolation or fabric-level tenant separation.

### Interview angles

Explain the rule in one sentence: a pod is open until a policy selects it. Then only the listed sources get through. For AND versus OR, point at the dash in the YAML.

- "How does NetworkPolicy work? What's the default? What is additive semantics?"
- "Write a policy that only allows the gateway namespace to reach model servers on port 8000, with DNS egress."
- "AND versus OR in `from` selectors."
- "How does Calico implement policy? How does Cilium? What changes with eBPF?"
- "Why do established connections survive a new deny rule?" (conntrack.)
- "How would you isolate tenants on a shared GPU cluster, including RDMA traffic?"
- "What are AdminNetworkPolicy and the Cilium or Calico global policies for?"
- "After applying default-deny everything broke. What did you forget?"

### How it fails

In simple words, these are the policy failures that show up most often. Each item gives the symptom, the cause and the first check.

1. **Everything breaks right after a default deny.** DNS egress, the API server or the webhooks were not allowed. Add the DNS rule first, then check the probes and the webhook paths.
2. **A policy seems to do nothing.** The CNI does not enforce policy, or the labels do not match. Check the CNI and `kubectl get netpol -o yaml`.
3. **A flow is allowed on one side and blocked on the other.** Both ends are isolated, and one side is missing its rule. Check the destination's ingress and the source's egress.
4. **An old connection keeps working after the deny.** Conntrack still holds the entry. Delete it, or restart the client.
5. **A pod from another namespace is still allowed.** The `from` list has a missing dash, so the element is an OR and not an AND. Read the YAML again.
6. **A node cannot reach a pod for probes after a host firewall change.** The host firewall blocks the node to pod path. Allow it in the host firewall.
7. **Workers start, but their first connections fail, then work.** A policy race at start-up. Add readiness gating, or use a CNI that waits for policy.
8. **CNI agent CPU spikes during a deployment.** Too many policies or per-job policies. Consolidate them into a few static policies.

### Console troubleshooting practice

The six cases below use the commands and ideas from the whole chapter. Read each output, and decide what the next command should be. Work through the checks before you change anything. Start with the symptom. Look at the wide picture first, then get evidence, then fix the smallest thing you can, and finally check that the symptom is gone.

#### Case 1: Service has no endpoints (label or selector mismatch)

Situation: after a rollout, the gateway returns connection refused for `vllm.serving.svc`. `kubectl get pods -n serving` shows three pods in `Running`. The gateway log shows `upstream connect error`.

What you check first:

1. `kubectl get svc vllm -n serving -o wide`, to see the ClusterIP and the Service ports.
2. `kubectl describe svc vllm -n serving | grep -E 'Selector|Endpoints'`, to see the selector and the endpoint list.
3. `kubectl get endpointslices -n serving -l kubernetes.io/service-name=vllm`, to see whether any slice has addresses.
4. `kubectl get pods -n serving --show-labels`, to compare the pod labels with the selector.

What the output tells you: if the selector says `app=vllm-server` and the pods are labelled `app=vllm`, `Endpoints: <none>` is the result. The rollout changed the label, but the Service was not updated. If the labels match but the pods show `0/1` under READY, the problem is readiness, not the selector. A fast connection refused, plus an empty endpoint list, means the Service has nothing to send to.

The fix: correct the label in the Deployment template, or correct the selector in the Service, so that both match. Commit the change through GitOps where you can. Run `kubectl get endpointslices` again, and check that three IPs are listed. Then run `curl -v http://<clusterIP>:80/health` from a netshoot pod, to prove the path works.

#### Case 2: DNS fails inside pods

Situation: a job in namespace `ml` logs `Name or service not known` for `minio.storage.svc.cluster.local`. Other pods in the namespace work. The same name also fails in a pod in a second namespace.

What you check first:

1. `kubectl -n ml run dnsdebug --rm -it --image=nicolaka/netshoot --restart=Never -- cat /etc/resolv.conf`, to see the nameserver, the search list and the ndots value.
2. `dig +short minio.storage.svc.cluster.local @10.96.0.10` and then `dig +short minio.storage.svc.cluster.local @<coredns-pod-ip>`, from the same debug pod. This compares the ClusterIP path with one CoreDNS pod.
3. `kubectl -n kube-system get pods -l k8s-app=kube-dns -o wide`, to check that the CoreDNS pods are Running and Ready.
4. `kubectl -n kube-system logs deploy/coredns --tail=50`, to look for `loop`, `SERVFAIL` or forward errors.

What the output tells you: if the CoreDNS pod IP answers but `10.96.0.10` does not, the fault is in kube-proxy, the CNI or a NetworkPolicy, not in CoreDNS. If the CoreDNS logs say `Loop detected`, the upstream points back at CoreDNS. If the cluster name fails with `NXDOMAIN`, check the namespace spelling, because `minio.storage` and `minio.ml` resolve differently. If only external names fail with `SERVFAIL`, the `forward` upstream is unreachable.

The fix: correct the namespace in the name, or set the kubelet `resolvConf` to the real resolver file if there is a loop. Open UDP and TCP 53 from the cluster to the upstream resolver if that is blocked. If a default-deny policy blocks DNS, add the DNS egress rule. Repeat the same `dig` commands to confirm.

#### Case 3: Ingress returns 502 or 404

Situation: `https://llm.example.com/v1/chat` returns `404` from the ingress controller. After a rollout, `https://llm.example.com/v1/models` returns `502`.

What you check first:

1. `kubectl get ingress llm-api -n serving -o wide` and `kubectl describe ingress llm-api -n serving`, to see the rules, the backends and the events.
2. `kubectl -n ingress-nginx logs deploy/ingress-nginx-controller --tail=100 | grep -E ' (404|502) '`, to see which upstream the controller called.
3. `curl -vk --resolve llm.example.com:443:<LB-IP> https://llm.example.com/v1/chat`, to test the host and path directly, without waiting for DNS.
4. `kubectl get endpointslices -n serving -l kubernetes.io/service-name=vllm`, to see whether the backend has ready pods.

What the output tells you: a `404` whose describe output shows no matching backend means no rule matched. Check the host, the path type and the `ingressClassName`. A `502` with a backend that exists means the controller reached a pod and got a bad response. Check the pod logs for resets, and check whether the backend expects HTTPS or HTTP/2 while the Ingress sends HTTP/1.1. If the endpoint list is empty, the answer is a `503`, not a `502`, so fix the Service first.

The fix: correct the `host`, the `path` or the `ingressClassName`, so the rule matches. For a protocol mismatch, set the backend protocol annotation to match the app. For a rollout problem, add a readiness probe and a `preStop` sleep, so the pod is out of the load balancer before it stops. Then run the same `curl --resolve` command again.

#### Case 4: NetworkPolicy blocking traffic

Situation: after a default-deny policy went into the `serving` namespace, the gateway in `edge` times out when it calls vLLM on port 8000. The kubelet health checks still pass.

What you check first:

1. `kubectl get netpol -n serving -o wide` and `kubectl describe netpol -n serving`, to list every policy that selects the vLLM pods.
2. `kubectl get ns edge --show-labels` and `kubectl get pods -n edge --show-labels`, to confirm the namespace label and the pod label.
3. `kubectl -n edge run tester --rm -it --image=nicolaka/netshoot --restart=Never -- nc -vz -w 3 <vllm-pod-ip> 8000`, to test the flow directly.
4. On Cilium, `hubble observe --to-pod serving/vllm-xxx --verdict DROPPED --last 20`. On Calico, check the counters on the `cali-tw-*` drop rules.

What the output tells you: a `DROPPED` verdict that names the ingress rule family confirms a policy drop. If the ingress rules have a `namespaceSelector` and a `podSelector` in separate list elements, the rule is an OR, and it is too wide. If the namespace label `kubernetes.io/metadata.name: edge` is missing, the namespace check fails. If no drop is counted and the connection still times out, the packet never reached the policy, so check the route and the SNAT path.

The fix: add an ingress rule to the vLLM pods that names the `edge` namespace and the `app: gateway` label in one element, so both must match. Check the dash in the YAML. Keep the DNS egress rule in place. Then run the same `nc -vz` test from `edge`, and run one test from another namespace that should still be denied.

#### Case 5: pod-to-pod across nodes broken

Situation: a pod on node A can reach a pod on node A, and it can reach node B itself. But a pod on node A cannot reach a pod on node B. The ping to the pod IP times out.

What you check first:

1. `kubectl get pods -n serving -o wide`, to see which node each pod runs on, and the pod IPs.
2. On node A, `ip route | grep 10.244.2`, to check that a route exists for node B's pod CIDR. For VXLAN, check `ip -d link show vxlan.calico` or `flannel.1`.
3. From the source pod, `ping -c 3 <pod-ip-on-node-b>`, to confirm the failure.
4. On node A, `sudo tcpdump -ni eth0 udp port 4789 -c 10` while the ping runs. Then run the same capture on node B.
5. `nc -zvu <node-b-ip> 4789` from node A, to check whether the overlay port is open between the nodes.

What the output tells you: if the route for the remote CIDR is missing, the CNI did not program the node. Restart the CNI agent on node A, and check its logs. If the route exists and the tcpdump on node A shows nothing, the packets leave the pod but never reach the wire, so check the local route and the device. If the capture on node A shows packets and node B shows nothing, the underlay blocks UDP 4789 in a security group or firewall. If node B receives the packets and replies never come back, check the return route on node B.

The fix: open UDP 4789 (or 8472 for Flannel, 6081 for Geneve) between the nodes in the security group or the firewall. Restart the CNI agent if the route is missing. For a routed design, fix the BGP peer that is down. Then run the ping again from the same source pod.

#### Case 6: MTU in overlay

Situation: a training pod runs `pip install` for a large wheel. The install hangs at the download. A `curl` to the health endpoint returns at once, and `ping` works.

What you check first:

1. `kubectl exec -it <pod> -n ml -- ip link show eth0`, to read the pod MTU.
2. On the node, `ip link show vxlan.calico` or `ip link show flannel.1`, to read the overlay MTU.
3. From the pod, `ping -M do -s 1422 <peer-pod-ip>`, to test a 1450-byte path.
4. Then try `ping -M do -s 1472 <peer-pod-ip>` and `ping -M do -s 1400 <peer-pod-ip>`, to find where the packets stop passing.

What the output tells you: if the pod shows MTU 1500 and the overlay shows 1450, that mismatch explains the stall. The largest ping that passes is the path MTU. If the output says `Frag needed and DF set (mtu = 1450)`, the path MTU is confirmed. If the ping just times out at the large sizes with no ICMP message, a firewall is dropping the ICMP fragmentation-needed messages, which makes a black hole.

The fix: set the CNI MTU to the underlay MTU minus the overlay overhead. For VXLAN on a 1500-byte underlay, that is 1450. Set it in the CNI config or the Helm values, restart the pods so they pick it up, and allow ICMP "fragmentation needed" in the firewall. Then run `pip install` again, and run the `ping -M do` test once more to confirm.

### Checkpoint questions (20)

<details>
<summary>1. What does it mean that `NetworkPolicy` is "non-isolated by default", "isolated on selection", and "strictly additive"?</summary>

- **Non-isolated by default:** a pod is open until a policy selects it with `spec.podSelector` and lists `Ingress` (or `Egress`) in `policyTypes`. Until then, 100% of that direction is allowed.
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
- **B:** every pod in `edge`, regardless of labels, plus `app: gateway` pods in the policy's own namespace (`serving`). This accidentally opens the model server to all of `edge`.
</details>

<details>
<summary>3. If `spec.policyTypes` is omitted, how does Kubernetes infer Ingress, Egress, or both?</summary>

It always includes `["Ingress"]`, and it adds `"Egress"` only if the policy has `spec.egress`. A policy meant to restrict only egress, written without `policyTypes: [Egress]`, becomes `[Ingress, Egress]` with an empty `ingress`. That silently blocks all inbound traffic. Always write `policyTypes` explicitly.
</details>

<details>
<summary>4. How do you write a policy that denies all Ingress and Egress in a namespace, vs. one that allows all Ingress?</summary>

- **Deny all:** select every pod, declare both types, and omit the rules (or leave them empty):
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

The API server accepts and stores the policy with no warning. The CNI silently ignores it, so all traffic stays open. Confirm that your CNI enforces NetworkPolicy, and run positive and negative connectivity tests in CI (`cyclonus` or `netshoot`) to prove that unauthorized connections are really dropped.
</details>

<details>
<summary>6. Why is `NetworkPolicy` "stateful", and why does an open TCP stream keep working after you apply `default-deny`?</summary>

`iptables` and `nftables` use `-m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT`. Cilium uses its `cilium_ct4_global` eBPF conntrack map. Policy is checked when a new connection starts, at the `SYN` or the first packet. The `conntrack` entry then lets later and return packets through. Because `ESTABLISHED` is checked before the policy chains, a long-lived TCP or gRPC connection opened before the deny keeps passing traffic until it closes, or until the entry is flushed with `conntrack -D`.
</details>

<details>
<summary>7. How does Calico's `iptables` dataplane avoid an O(Pods) rule explosion when enforcing label selectors?</summary>

`Felix` creates one kernel `ipset` hash per unique selector (`cali40s:<selector-hash>`). It writes one fixed `iptables` rule that matches the set (`-m set --match-set cali40s:<hash> src -p tcp --dport 8000 -j MARK --set-xmark 0x10000/0x10000`). As pods scale, Felix adds or removes IPs in the `ipset` in O(1) time. The `iptables` chain is never rewritten.
</details>

<details>
<summary>8. Why should you NEVER use `ipBlock` to select in-cluster Pods or `ClusterIP` Services?</summary>

1. Pod IPs are ephemeral. A restart or a reschedule gives a new IP.
2. Most CNIs DNAT the `ClusterIP` to the backend `PodIP` (through `kube-proxy` or Cilium Socket-LB) before the policy filter runs. So an `ipBlock` on the ClusterIP will not match.
3. Masquerading on external or hairpin paths can rewrite source IPs.

Use `podSelector` or `namespaceSelector` for in-cluster traffic. Reserve `ipBlock` for external subnets and VIPs, such as `169.254.169.254/32` or a storage array CIDR.
</details>

<details>
<summary>9. For Pod A (`ns-a`) to reach Pod B (`ns-b`) when BOTH are isolated, what must be true?</summary>

Each end is checked on its own. A's egress policies in `ns-a` must allow traffic to B on the port, and B's ingress policies in `ns-b` must allow traffic from A on that port. If either side denies it, the packet is dropped.
</details>

<details>
<summary>10. What breaks immediately when you apply `default-deny-all` with no allow rules, and what keeps working?</summary>

- **Breaks:** DNS (egress `UDP/TCP 53` to `kube-dns` or NodeLocal DNSCache), calls to `kube-apiserver`, object storage and other pods, and inbound traffic from ingress gateways or Prometheus scrapers.
- **Still works:** `kubelet` liveness, readiness and startup probes. They come from the pod's own node, and CNIs exempt local host-to-pod traffic.
</details>

<details>
<summary>11. Why can `default-deny` break an admission webhook pod (or `metrics-server`), and how do you fix it?</summary>

`kube-apiserver` calls webhooks and aggregated API servers from control-plane node IPs or `konnectivity-agent` pods. It does not call from a labelled pod in the webhook's namespace. A `default-deny-ingress` that allows only same-namespace pods makes webhook calls time out. With `failurePolicy: Fail`, that blocks API writes cluster-wide. Allow ingress to the webhook ports (`443`, `8443`, `9443`) from the control-plane node CIDR. In Cilium, use `fromEntities: [kube-apiserver, host, remote-node]`.
</details>

<details>
<summary>12. Does a standard `NetworkPolicy` restrict (a) `hostNetwork: true` Pods or (b) secondary `Multus` RDMA interfaces?</summary>

Neither.
1. `hostNetwork` pods share the node's namespace and IP, so pod policy does not apply. Forbid `hostNetwork` for tenants with Pod Security Admission, and protect node interfaces with Calico `HostEndpoint` or the Cilium Host Firewall.
2. Secondary `Multus` interfaces (`net1..net8`, `macvlan`, SR-IOV VFs, InfiniBand) bypass the primary CNI. Isolate them in the fabric and the NIC hardware. Use per-tenant VLANs or VRFs for RoCEv2 Ethernet, or InfiniBand `P_Key`s managed by `UFM` or the Network Operator.
</details>

<details>
<summary>13. Why must tenant Pods on cloud GPU clusters be blocked from `169.254.169.254/32`?</summary>

That address is the cloud Instance Metadata Service (`IMDS`) on AWS, GCP and Azure. Without a policy, or without protections such as GKE metadata concealment or the AWS IMDSv2 hop limit of 1, an untrusted notebook or training container can query it. It can then steal the node VM's IAM role credentials, which belong to the kubelet's node service account. Block it in a cluster-wide egress policy (`except: [169.254.169.254/32]`).
</details>

<details>
<summary>14. How does Cilium's `toFQDNs` egress policy (`matchPattern: "*.huggingface.co"`) work at the kernel level?</summary>

Kernel filters (`tc` eBPF, `iptables`) see only IPs, never names. So a `toFQDNs` rule also needs a port-53 `rules.dns` rule:
1. Cilium redirects the pod's DNS queries on port 53 through the per-node DNS Proxy.
2. When the pod queries a matching name (`cdn-lfs.huggingface.co`), the proxy reads the response, extracts the A and AAAA addresses, and inserts them into the pod's eBPF policy map (`cilium_policy_<id>`) for the DNS TTL. It does this before returning the answer.
3. When the pod connects to one of those IPs on TCP 443 milliseconds later, the map already allows it.
</details>

<details>
<summary>15. Compare `AdminNetworkPolicy`, `NetworkPolicy`, and `BaselineAdminNetworkPolicy`.</summary>

This is a three-tier hierarchy:
1. **`AdminNetworkPolicy`:** cluster-scoped and evaluated first. Owned by platform or security admins. It uses `Allow`, `Deny` or `Pass` with a numeric priority. A `Deny` (for example tenant A to tenant B, or `169.254.169.254/32`) cannot be overridden by namespace policy. `Pass` hands the decision to tier two.
2. **`NetworkPolicy`:** namespace-scoped and evaluated second. Owned by app and ML teams. It uses the standard additive `Allow` rules.
3. **`BaselineAdminNetworkPolicy`:** cluster-scoped and evaluated last, for traffic that no policy isolates. It sets the default posture, for example default-deny cross-namespace ingress, that applies when a namespace owner has written no policy. Owners can still open ports with `NetworkPolicy`.
</details>

<details>
<summary>16. How do you safely roll out new `NetworkPolicy` rules in production (`StagedNetworkPolicy` / `policyAuditMode`)?</summary>

1. Start in audit or staged mode. Use Calico `StagedNetworkPolicy` or `StagedGlobalNetworkPolicy`, or Cilium `policyAuditMode: true`.
2. Watch the would-be drops (`hubble observe --verdict AUDIT`, or Calico flow logs) over a full business cycle. Include cron jobs, backups and scrapes, so you find the legitimate flows that are missing from the allow-list.
3. Promote the policy to enforce through GitOps, once no legitimate flow would be dropped.
</details>

<details>
<summary>17. Why does creating 5,000 per-Job `NetworkPolicy` objects hurt CNI agent performance, and what is the better pattern?</summary>

A workflow engine that creates `allow-job-1` through `allow-job-5000` forces `Felix` or `cilium-agent` to recompile thousands of chains or maps on every node. It does this whenever a job starts or ends. A better pattern is a small, fixed set of static tier or zone policies (3 to 5 per namespace) and standard labels, such as `tier: training-worker` and `storage-access: allowed`. Pods then join the existing policies automatically. Calico label-expression selectors or Cilium security identities do the same job.
</details>

<details>
<summary>18. What is the "Policy Creation Race" at Pod startup, and how do CNIs prevent it?</summary>

If `CNI ADD` wires `eth0` before the agent (`Felix` or `cilium-agent`) installs the pod's policy rules, the pod may send or receive unauthorized packets for a few hundred milliseconds. Conversely, a default deny applied before the allow rules load can fail the first connections at start-up. Modern CNIs, such as Cilium and Calico, synchronize `CNI ADD` with the local agent. `RunPodSandbox` then returns only when the endpoint's initial policy program or chains are attached.
</details>

<details>
<summary>19. How do you use `cilium policy trace` and `iptables -L cali-tw-<iface> -v` to debug a blocked connection?</summary>

- **Cilium:** `cilium policy trace --src-k8s-pod edge:tester --dst-k8s-pod serving:vllm-0 --dport 8000/tcp` prints the numeric Security Identities. It lists every matching policy and ends with `Final verdict: ALLOWED` or `DENIED`. Pair it with `hubble observe --from-pod edge/tester --verdict DROPPED`.
- **Calico (`iptables` mode):** find the target's host `cali*` interface with `calicoctl get workloadendpoint -n serving`. Then run `sudo iptables -L cali-tw-<cali-iface> -n -v --line-numbers`, and watch the packet and byte counters on each rule and on the final `DROP` while you run `nc -vz <pod-ip> 8000`.
</details>

<details>
<summary>20. Why is `NetworkPolicy` necessary but NOT sufficient for multi-tenant security on a shared GPU cluster?</summary>

It filters only L3 and L4 traffic (plus L7 in Cilium) on the primary CNI network. That leaves four gaps:
1. No cryptographic identity or wire encryption. Use mTLS through a mesh, or WireGuard.
2. No isolation of the shared host kernel or the `/dev/nvidia*` driver state. For untrusted code, use Pod Security Admission, `seccomp`, or Kata or Confidential Containers.
3. No policing of secondary RDMA or InfiniBand networks. Use fabric VLANs, VRFs or IB `P_Key`s.
4. It does not replace RBAC or admission policy, such as Kyverno, OPA Gatekeeper or `ValidatingAdmissionPolicy`.
</details>
