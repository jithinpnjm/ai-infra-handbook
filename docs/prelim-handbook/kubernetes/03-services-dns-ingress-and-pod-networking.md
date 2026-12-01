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

Suppose a vLLM deployment serves requests from several pods, and those pods come and go all day. Clients cannot keep track of which pod IP is alive at any moment. A client that hard-codes one pod IP fails the first time that pod is replaced. A Service solves this. It is a stable virtual IP (ClusterIP) and DNS name that load-balances to a set of pods selected by labels. A Service is purely a *control-plane and kernel* construct. No process listens on the ClusterIP. The packet rewrite happens in each node's kernel, or in the CNI datapath.

That last point is the part people find hardest to believe, so it is worth a closer look. If you run `ss -tulpn` on a node, you will find no line for the ClusterIP, because no socket is bound to it. The address exists only as a set of rules that the kernel applies to packets. Think of a mail sorting office that changes the address on every letter before it leaves. The carrier never needs to know that the recipient moved. The office does the work, and the address on the envelope is only a label that the office recognizes.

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

Kubernetes moves things around constantly. It places pods on nodes, keeps them running and moves them when needed. It also changes the number of pods with load, through Horizontal Pod Autoscaling. That makes it easy to run many things and hard to find them. Most traditional network infrastructure was never built for this much change.

Consider what that means for a client. Yesterday the pods had two addresses. Today a rollout has replaced them with two others. A client that remembered the old addresses now sends its requests to machines that no longer exist, and nothing in the client tells it so.

The general name for this problem is service discovery. A service discovery tool answers one question: which processes listen at which addresses, for which service? A good one answers quickly and reliably. It also updates clients soon after a change, and it can hold a richer description of a service, such as several ports.

The Domain Name System (DNS) is the traditional service discovery system on the internet. It is built for names that stay put, so its answers are cached widely. That suits the internet well. A Kubernetes cluster, however, changes too fast for it.

Old DNS habits cause real trouble here. Many systems, Java by default, resolve a name once and then keep the answer. A client holding a stale answer keeps calling an IP that no longer serves the app. A short TTL (time-to-live) and a careful client help. A lag before the client sees a change still remains.

Picture a driver who writes down a route once and never checks a map again. The road may close tomorrow, and the driver keeps turning at the same corner. A cached DNS answer behaves like that written route. It is correct until the day it is not, and the client has no way to know the difference.

DNS also limits how much one answer can hold. Trouble begins once a single name carries more than 20 to 30 address (A) records. Service (SRV) records fix some of that, but they are hard to use. Clients usually take the first IP and count on the server to shuffle the list. That is no replacement for real load balancing.

An A record is the simplest DNS answer. It maps one name to one IPv4 address. A name with many pods behind it carries many A records in one answer, so a long list makes every answer bigger.

That is why Kubernetes starts with a Service object. A Service is a named label selector, and it does more than that, as the next sections show.

#### Types

Services come in several types, and the type decides what gets created. Pick the one that matches where the traffic comes from. The default is ClusterIP, and NodePort and LoadBalancer each build on the type before them.

| Type | What it creates | Notes |
|---|---|---|
| **ClusterIP** | Virtual IP from the service CIDR (configured on `kube-apiserver` via `--service-cluster-ip-range`, e.g., `10.96.0.0/12`, which must not overlap with Pod or node subnets), reachable inside the cluster | Default |
| **NodePort** | ClusterIP + a port (30000-32767) opened on every node forwarding to the Service | Basis for external LBs; `externalTrafficPolicy` matters |
| **LoadBalancer** | NodePort + external load balancer (cloud controller or MetalLB/kube-vip) with an external IP/hostname | `loadBalancerClass` selects implementation; `allocateLoadBalancerNodePorts: false` for LBs that route directly to pods |
| **ExternalName** | DNS CNAME to an external name; no proxying | No ports/selectors; avoid for TLS/host-header surprises |
| **Headless** (`clusterIP: None`) | No VIP; DNS returns pod IPs (A/AAAA per ready endpoint) | StatefulSets, client-side balancing, direct pod addressing, gRPC clients |
| **Services without selectors** | You manage EndpointSlices manually | Map to external databases/IPs or other-cluster pods |

Read the table as a list of trade-offs. The NodePort row shows what a LoadBalancer builds on, and the headless row shows how a Service can skip the virtual IP altogether.

A simple way to choose: start with ClusterIP for anything that only other pods call. Move to NodePort or LoadBalancer only when something outside the cluster has to reach the Service. Use headless when the caller needs every pod address, such as a clustered database or a group of training workers that must find each other by name.

#### Ports

Each port entry has a few fields to keep straight. The `port` is the Service's port, the one clients use. The `targetPort` is the pod port. It can be a number or the container's named port, which lets you change port numbers without touching the Services. When a Service has multiple ports, each one needs a name. `nodePort` can be fixed if you need a specific value, and `protocol` is TCP, UDP or SCTP. Named `appProtocol` values, such as `http`, `h2c` and `grpc`, help gateways and meshes.

Think of a Service as the front desk of a large office, and the pod ports as the rooms behind it. Visitors ask the desk for a name, and the desk sends them to the right room. The desk's number stays the same even when the rooms are renumbered. Naming a port and pointing `targetPort` at that name is what lets the desk keep up with the renumbering.

#### DNS

Each Service gets a name in the form `my-svc.my-ns.svc.cluster.local`. That name resolves to A and AAAA records for the ClusterIP, and named ports also get SRV records. Pods can resolve short names through search domains, which section 5.11 explains. A headless Service resolves to endpoint IPs instead. This is why `curl http://vllm` works from inside the same namespace without any IP address on hand. The name lookup returns the ClusterIP, and the rules described in section 3 take it from there.

Josh Rosso et al. explain this in *Production Kubernetes*, Chapter 6 (*Service Routing*), and Brendan Burns et al. show it in *Kubernetes: Up and Running*, Chapter 7 (*Service Discovery*). Kubernetes also injects **Docker-Links-style environment variables** into every pod when its container starts. Examples are `NGINX_SERVICE_HOST=10.110.34.183` and `NGINX_SERVICE_PORT=80`. They cover the Services that already exist in the same namespace. Relying on these variables brings two operational pitfalls.

The first pitfall is creation order (Production Kubernetes, Chapter 6). A pod only receives `<SVC>_SERVICE_HOST` environment variables for Services that existed before the pod was created. If the pod starts before its `Service` exists, those variables are missing until the pod restarts. CoreDNS, by contrast, resolves the Service as soon as it is created.

Think of the environment variables as a printed mailing list that was made when the pod was born. A Service created later never reaches that list. DNS works more like a phone book that anyone can look up at any time, so the Service is findable the moment it exists.

The second pitfall appears in large namespaces. In a namespace with 2,000 Services, `kubelet` injects 10,000+ environment variables into every container. That can exceed the Linux kernel `execve` `MAX_ARG_STRLEN` environment size limit and cause containers to fail at startup. Set `enableServiceLinks: false` in Pod specs, and always use CoreDNS for service discovery. Also remember the YAML pitfall from Networking and Kubernetes, Chapter 5, when you set Service annotations such as internal load-balancer annotations. **Kubernetes annotation values must always be quoted strings (`"true"`, not bare YAML boolean `true`).**

#### Readiness checks

An app is often not ready to take requests the moment it starts. Initialization can take under a second or several minutes. A readiness check lets the Service track which pods are ready. Let's add one to the `alpaca-prod` deployment.

A readiness check works like a cashier who opens a till only once the register is working. Until the answer is yes, the cluster keeps customers away from that till. The probe asks the question, and the Service sends traffic only to pods that answer yes.

The `kubectl edit` command fetches the current deployment and opens it in an editor. When you save and quit, it writes the object back to Kubernetes. It is a quick way to edit an object without saving a YAML file first.

```
$ kubectl edit deployment/alpaca-prod
```

Add the following section:

```
spec:
...
template:
...
spec:
containers:
...
name: alpaca-prod
readinessProbe:
httpGet:
path: /ready
port: 8080
periodSeconds: 2
initialDelaySeconds: 0
failureThreshold: 3
successThreshold: 1
```

This check sends an HTTP `GET` to `/ready` on port 8080. It starts as soon as the pod comes up and runs every two seconds. Three failed checks in a row mark the pod as not ready. A single successful check brings it back to ready. Only ready pods are sent traffic. The numbers in that block set the probe's timing, and you can tune them. A slow app needs a longer `initialDelaySeconds`. A flaky app may need a higher `failureThreshold`, so that a single bad check does not pull it out of service.

Updating the deployment deletes and re-creates the `alpaca` pods, so you need to restart the port-forward:

```
$ ALPACA_POD=$(kubectl get pods -l app=alpaca-prod \
-o jsonpath='{.items[0].metadata.name}')
$ kubectl port-forward $ALPACA_POD 48858:8080
```

Point your browser to http://localhost:48858 and expand the Readiness Probe section. The page updates each time the system runs a readiness check.

In another terminal, watch the endpoints for `alpaca-prod`. Endpoints are a lower-level view of where a Service sends traffic, and section 2 covers them. The `--watch` option keeps `kubectl` running and prints each change, which makes it an easy way to see how an object changes over time:

```
$ kubectl get endpoints alpaca-prod --watch
```

Now return to your browser and click `Fail` on the readiness check. The server starts returning errors in the 500 range. After three of these, the server is removed from the endpoints for the Service. Click `Succeed`, and after a single good check, the endpoint is added back.

This is a useful signal. An overloaded or sick server can tell the system that it no longer wants traffic. It also gives you graceful shutdown. The server stops asking for traffic, waits until open connections close, and then exits cleanly.

Press `Ctrl-C` to stop both the `port-forward` and the `watch` commands. Before you rely on a readiness check, make sure the path it calls reports whether the server can take traffic.

### 2. EndpointSlices

Picture a Service with a few thousand pods behind it and a rolling update that replaces pods one at a time. Every replacement changes the list of addresses, and every node needs the new list before it can route traffic correctly. How the cluster stores that list decides how much work each change causes.

Every Service has endpoints, which track the pods behind it. The legacy Endpoints object holds one big list per Service, and that list does not scale. Each change rewrites and re-sends the whole list to every node. Think of it as a printed phone directory that has to be reprinted and mailed to every office whenever one person changes desks. The EndpointSlice object, the default since 1.21, shards endpoints into slices of up to 100 (configurable). Shards work like separate volumes of that directory, so one change reprints only one volume. Each endpoint in a slice carries its own fields:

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

The EndpointSlice controller, which runs in kube-controller-manager, creates and updates slices from Services and pods. A pod counts as `ready` only when its Ready condition is true. That means its readiness probe passes and any readiness gates are satisfied. The `serving` and `terminating` fields let proxies keep sending traffic to pods that are terminating but still serving, once no ready endpoints remain. That is a graceful drain. The EndpointSliceMirroring controller mirrors manually created Endpoints into slices.

Large Services, with 5,000+ pods, produce many slices. Each pod change updates only one of them, which is a small update. Legacy Endpoints does not work that way. To see the slices for the `vllm` Service, run `kubectl get endpointslices -l kubernetes.io/service-name=vllm -o wide`.

Those fields have consequences. Readiness controls traffic. Unready pods are removed from endpoints, so a pod stuck NotReady gets no traffic. Slow readiness at scale, with thousands of pods starting, causes endpoint churn.

In practice, a readiness probe is more than a health check. It is also a switch that decides whether traffic flows at all. A probe that is too strict can pull every pod out of a Service during a busy minute. A probe that is too eager sends requests to pods that are still loading model weights.

Propagation takes time too. The gap between "pod ready" and "all nodes route to it" is typically 1 to 5 seconds. That covers the controller, the API, the kube-proxy sync and its batch interval. The reverse, removing a terminating pod, is a source of errors during rollouts. The fix is a preStop sleep and graceful shutdown, covered in 5.7.

Here is the order of events when a pod becomes ready. The pod passes its readiness check. The EndpointSlice controller adds it to a slice, and the API server publishes the change. Each node's kube-proxy then programs its rules on the next sync. Until the last of those steps finishes, some nodes still send no traffic to the new pod. The one to five second window above is that delay. A terminating pod goes through the same steps in reverse, which is why a short preStop sleep covers the gap.

A Service with no ready endpoints fails its connections. In iptables mode, the `REJECT` rule answers with ICMP port unreachable, which the client sees as connection refused. In IPVS mode, there is no real server to pick. If `kubectl get endpointslices` comes back empty, look for a selector mismatch or pods that are not ready.

Think of an empty Service as a shop with its shutters down. A client that walks up gets a clear answer straight away, which is far better than a request that hangs until it times out. That is why the failure appears as a refused connection instead of a silent wait.

### 3. kube-proxy

![kube-proxy modes and service routing](/img/linux-prelims/73a-k8s-kube-proxy-modes.jpg)

*Figure: How kube-proxy programs iptables, IPVS or nftables to reach a ClusterIP.*

A pod calls a ClusterIP and waits, and the connection times out even though the Service looks correct on paper. Nothing listens on that address, so the answer has to come from the node itself. A ClusterIP has no process behind it, so the real work happens in the rules on each node. `kube-proxy` is the component that writes those rules. It runs on every node, as a DaemonSet or as a static pod. It watches Services, EndpointSlices and Node topology labels, and it programs the node's datapath so that ClusterIP:port traffic reaches a backend. In modern modes, it does not carry the traffic itself. The older userspace mode did, but modern modes only program rules. Think of `kube-proxy` as a clerk who keeps the routing table current, while the kernel is the one that moves each packet.

Its configuration lives in `KubeProxyConfiguration`, which is stored in the ConfigMap `kube-system/kube-proxy`. The top-level keys are `mode`, `clusterCIDR`, and the `iptables`, `ipvs` and `nftables` sections. Those sections hold `syncPeriod`, `minSyncPeriod`, `masqueradeAll`, `scheduler` and `strictARP`. Conntrack settings sit under `conntrack` (`maxPerCore`, `min`, `tcpEstablishedTimeout`, `tcpCloseWaitTimeout`). `nodePortAddresses` and `metricsBindAddress` complete the list. You do not need to memorize every key. When a setting seems to change behavior, this ConfigMap is the first place to look.

#### iptables mode (default for many years)

For each Service and endpoint, `kube-proxy` writes chains in the `nat` table, and in the `filter` table for rejects:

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

Follow a packet from pod A to a ClusterIP. The pod's network namespace sends the packet toward the ClusterIP, through the default route to the node or bridge. The node's netfilter `PREROUTING` hook handles traffic from pods and matches `KUBE-SERVICES`. A random `KUBE-SEP` chain is then chosen, and `DNAT` rewrites the destination to the pod IP. **conntrack** records that translation. Return packets from the backend are un-NAT'd, so they look as if they came from the ClusterIP. Finally, the packet is routed to the destination pod, either through the local veth or over the CNI overlay or route to another node. Return traffic hits conntrack and is reverse-translated.

Think of the `KUBE-SERVICES` chain as a receptionist with a long list of names. Each packet is checked against the list until one entry matches. The random pick of a backend works like drawing a slip from a hat, where the odds change a little at each step. The lab in section 9 checks that sequence of odds.

This mode has costs that grow with the cluster. The rule count grows with Services multiplied by endpoints, so matching `KUBE-SERVICES` is a linear, O(n) chain traversal. Since 1.2x, hash-based jumps mitigate this for some cases. Every sync rewrites the whole ruleset with `iptables-restore`. That call takes the xtables lock and can take seconds, and significant CPU, for tens of thousands of rules. Load balancing is random, and it applies to new connections only. Established flows stay on their backend through conntrack. Endpoints get no health checking beyond readiness. The per-packet cost stays small, but the rule update latency becomes large at scale.

The practical effect is that the cost is paid in two places. Each new connection pays a small price to walk the list, and each change pays a larger price to rewrite the whole rule set. The second cost is the one operators notice first, in slow syncs and CPU spikes.

#### Why iptables struggles at scale

The iptables rules are stored as a list. When a pod opens a new connection to a Service, the first packet walks through that list until it finds a match. In the worst case, the packet must walk the entire list. The cost therefore grows linearly with the number of Services. `O(n)` is shorthand for work that grows in step with n, the number of items being checked. Put simply, a long guest list takes longer to check than a short one, and every new connection has to check it. In complexity terms, the iptables mode is O(n) when it processes packets. Connections to Services get slower as the cluster grows.

Updates are the bigger problem. iptables rules are not incremental, so kube-proxy must write out the entire table for every update. On a large cluster, that write can take minutes, which risks sending traffic to stale endpoints. kube-proxy also holds the iptables lock (`/run/xtables.lock`) during the update. Other processes that change iptables rules, such as CNI plug-ins, can then contend with it.

Community tests suggest you should not notice a slowdown unless the cluster runs tens of thousands of Services. Past that point, the IPVS mode is worth considering. The next subsection shows how it handles the same Services.

#### IPVS mode

IPVS mode uses the kernel's IP Virtual Server, an L4 load balancer inside netfilter, with hash tables. `kube-proxy` creates a virtual server for each ClusterIP:port on a dummy interface named `kube-ipvs0`. Each endpoint becomes a real server. A scheduler picks among the real servers. The schedulers are `rr`, `lc`, `sh`, `dh`, `sed` and `nq`, and you set one with `ipvs.scheduler`. Matching uses `ipset` sets such as `KUBE-CLUSTER-IP` and `KUBE-NODE-PORT-TCP`, plus a few iptables rules for masquerade. A quick way to picture IPVS is a phone book with an index. iptables reads the rules one line at a time, while IPVS jumps straight to the entry for an address. The real servers sit under that entry, and the scheduler picks which one answers.

Lookups are O(1). Updates are incremental: a real server is added or removed, rather than the whole ruleset being rewritten. IPVS offers more schedulers, and it supports connection tracking and graceful termination (weight 0). It needs the `ip_vs*` modules and `ipset`, and you use `ipvsadm` to inspect it. With MetalLB in L2 mode, `strictARP: true` is required.

IPVS has caveats. It still uses conntrack and iptables for SNAT and policy. It has had historical bugs. Upstream is deprioritising IPVS in favour of nftables, and some CNIs and NetworkPolicy implementations assume iptables.

```bash
ipvsadm -Ln | head -30                  # virtual servers and real servers
ipvsadm -Lnc | head                     # IPVS connection table
ipset list KUBE-CLUSTER-IP | head
ip addr show kube-ipvs0 | head
```

#### Mode comparison

The diagram shows how a packet reaches a backend in each mode. Read the iptables and nftables path first, then compare the IPVS and eBPF paths against it.

The table puts the same comparison into rows. The Scale row shows why iptables is the first mode to strain as Services grow.

| | iptables | IPVS | nftables | eBPF (Cilium) |
|---|---|---|---|---|
| Lookup | Linear rule traversal | Hash O(1) | Map O(1) | Map O(1), socket-level |
| Update | Full `iptables-restore` | Incremental | Incremental | Incremental |
| LB algorithms | Random | rr, lc, sh, ... | Random (map-based) | Random, Maglev, DSR |
| Scale (10k+ Services) | Poor (seconds-long syncs) | Good | Good | Very good |
| Debuggability | Familiar (iptables-save) | ipvsadm, ipset | nft | Hubble, cilium CLI |
| Dependencies | iptables | ip_vs, ipset | nft kernel support | Kernel BPF features |

### 4. NodePort, LoadBalancer and traffic policies

A team has a Service that works inside the cluster, but a laptop on the office network cannot reach it. Something has to accept traffic at the edge of the cluster and hand it to the Service. NodePort and LoadBalancer are the two common answers, and they differ mainly in who opens the door.

#### NodePort path

An external client connects to `<nodeIP>:30080` on any node. The traffic then passes `KUBE-NODEPORTS` and the Service chains, and DNAT sends it to a pod, which may sit on another node. Under the `Cluster` policy, **SNAT** then masquerades the source as the node's IP, so replies return through the node that received the connection. That path has costs. It adds an extra hop, the source IP is lost so pods see the node IP, and the load can become uneven.

Here is that path in order. The packet arrives at a node on the NodePort. The node's rules recognize the port and jump into the Service's chains. DNAT picks a pod, and that pod may sit on another node. SNAT then rewrites the source so that the reply returns through the node that took the request. The pod sees the node as the client, which is the price of the extra hop.

#### `externalTrafficPolicy`

The `externalTrafficPolicy` setting decides which pods can answer external traffic. It has two values. Think of it as the rule at a taxi stand. With `Cluster`, any taxi in the city may pick up the fare. With `Local`, only the taxis parked at that stand may pick it up.

With `Cluster`, which is the default, any node may forward to any pod. Load spreads across all the pods, but the client source IP is lost and an extra hop is added.

With `Local`, only endpoints on the receiving node are used. There is no SNAT, so the client IP is preserved, and there is no extra hop. A node with no local endpoint fails the load balancer's health checks, because a `healthCheckNodePort` is allocated and the load balancer must use it. That node then drops out. The risk is uneven load when endpoints are unevenly distributed, for example 3 pods across 10 nodes. Connections may also drop during rolling updates if the load balancer's health check lags. Use `Local` with topology spread and `maxSurge`, or with cloud load balancers that route directly to pods, in NEG/IP target mode.

Here is a worked case. Suppose three pods run on ten nodes. Every node without a pod fails the health check and takes no traffic. The few nodes that do hold a pod carry the load for their share, and that is why spreading the pods first matters more than the policy itself.

**`internalTrafficPolicy: Local`** does the same for in-cluster clients, such as node-local DNS caches and per-node daemon Services.

#### LoadBalancer implementations

In the cloud (AWS NLB or ALB, GCP LB, Azure LB), cloud-controller-manager creates the load balancer, along with node ports or direct pod targets. By default, a cloud `LoadBalancer` Service provisions a public, internet-facing load balancer. To expose a Service only inside your private VPC or VNet, add the cloud provider's internal load-balancer annotation to `metadata.annotations`. *Kubernetes: Up and Running*, third edition, Chapter 7, lists them:

- **Google Cloud Platform (GKE)**: `cloud.google.com/load-balancer-type: "Internal"`
- **Amazon Web Services (EKS)**: `service.beta.kubernetes.io/aws-load-balancer-internal: "true"`
- **Microsoft Azure (AKS)**: `service.beta.kubernetes.io/azure-load-balancer-internal: "true"`
- **Alibaba Cloud**: `service.beta.kubernetes.io/alibaba-cloud-loadbalancer-address-type: "intranet"`

Bare metal and GPU clouds use **MetalLB** (L2 ARP/NDP announcements or BGP), **kube-vip**, **Cilium LB IPAM + BGP control plane**, **Calico BGP**, or hardware load balancers. For inference gateways, prefer L7 ingress or Gateway API (5.12) in front of Services. Keep L4 load balancers for raw TCP, such as SSH bastions, databases, or gRPC with specific needs. The choice between an L4 and an L7 front door comes down to what the load balancer needs to read. An L4 balancer sees only connections, while an L7 gateway can read each request.

#### Session affinity and long-lived connections

`sessionAffinity: ClientIP` pins a client IP to one backend for `timeoutSeconds`, which defaults to 10800. It works through the `recent` module in iptables, or through IPVS persistence. It breaks behind NAT, where many clients share one IP.

Layer 4 balancing works per connection. HTTP/2 and gRPC multiplex many requests over one connection, so a client opens one connection and all its requests hit one pod. This is the well-known uneven gRPC load problem, and it is severe for inference gateways. Put simply, a client that opens one connection is like a shopper who sends every order through one cashier, no matter how many cashiers are open. You have several fixes. You can use a headless Service with client-side load balancing (gRPC `round_robin`, or xDS). You can use L7 proxies such as Envoy, Istio, Linkerd or an ingress. You can set connection age limits with `MAX_CONNECTION_AGE` on servers, or use a service mesh (5.28).

#### Source IP and hairpin

Pod-to-own-Service traffic, called hairpin, requires `KUBE-MARK-MASQ` for same-endpoint selection. Bridge CNIs also need bridge `hairpin_mode` or promiscuous setups. Pod-to-Service traffic normally keeps the client pod IP as its source, with no SNAT, inside the cluster for iptables and IPVS modes. Traffic that leaves the cluster is SNAT'd by the CNI or the NAT gateway. Hairpin traffic is rare, but when it happens the reply needs special handling. Checkpoint 10 explains the rule that handles it.

### 5. conntrack: the hidden state

Picture a busy ingress node on a Friday afternoon. Some connections fail at random, and the Service, the pods and the logs all look normal. Nothing about the Service has changed. The cause is a table on the node itself that has filled up, and that table is conntrack.

Every NAT'd Service connection uses a `conntrack` entry on the node. Often it also uses one on the destination node's reverse path in overlay setups. Those entries are limited. `net.netfilter.nf_conntrack_max` sets the maximum number of entries, and its default scales with memory. Hash buckets and per-state timeouts also apply. Think of conntrack as the guest list at a hotel front desk. Each active connection gets a line, and the desk checks that list to know which guest a reply belongs to. A full list turns new guests away, even when the rooms are empty. TCP established connections default to 5 days. kube-proxy sets `tcpEstablishedTimeout` to 24 h and `tcpCloseWaitTimeout` to 1 h.

When the table fills, `dmesg` shows `nf_conntrack: table full, dropping packet`. Busy nodes then see random connection failures, for example on ingress gateways, on NAT'd egress, or during DNS storms. The fixes are to raise `nf_conntrack_max` and the buckets, reduce lifetimes, and avoid per-request connections. You can also use NodeLocal DNSCache, use an eBPF datapath, or avoid conntrack for UDP DNS with `NOTRACK` for NodeLocal.

UDP entries can go stale. When a UDP backend pod is deleted, such as one serving DNS or syslog, conntrack may keep sending to the old IP until the timeout. kube-proxy deletes stale UDP conntrack entries when endpoints change, but bugs and races have occurred. Check for them with `conntrack -L -p udp | grep <svc>`. Think of a stale UDP entry as a note left on the front desk for a guest who has already checked out. Until the note expires, the desk keeps forwarding mail to the old room.

Races can also add delays of 1 s or 5 s to DNS. Parallel A and AAAA lookups that share a UDP source port race the DNAT insertion. This is a kernel conntrack race. Picture two people signing the same guest book at the same instant, with the second signature landing before the first one is written down. The DNS client sends a lookup, and the reply it needs is lost in that gap. The client then waits, and the wait is measured in seconds. It is mitigated with `single-request-reopen`, with TCP, or with NodeLocal DNS, and newer kernels fix it (see 5.11). Asymmetric routing and unexpected SNAT can also break stateful firewalls.

```bash
sysctl net.netfilter.nf_conntrack_max net.netfilter.nf_conntrack_count
conntrack -S | head                       # per-CPU stats: drops, insert_failed, search_restart
conntrack -L | wc -l
conntrack -L -d 10.96.12.34 | head        # entries for a ClusterIP
cat /proc/net/stat/nf_conntrack | head -3
dmesg -T | grep -i conntrack
```

On busy nodes, check the conntrack limits early. A full table fails connections that look unrelated to the Service itself.

#### How a table fills up, and what to watch

When the kernel performs DNAT on a Service packet, it adds a conntrack entry. Each entry maps the pre-NAT protocol, source IP, source port, destination IP and destination port onto the post-NAT values. Later packets to the same Service then get the same translation. The same table removes the NAT from response packets before they go back to the source pod. Entries hold more fields than this, but these are the ones that matter for Services.

When the table is full, the kernel starts dropping or rejecting connections. Some applications handle that badly. If your workloads open many connections and you see connection failures, you may need to raise the maximum size of the table on your nodes. Monitor conntrack utilization as well. Set an alert for when the table gets close to full, so you can act before connections fail.

### 7. Debugging Services

A user reports that the vLLM Service is slow, and nobody can say whether the fault is in DNS, the Service, kube-proxy or the pod. Guessing wastes time. Working from the top down narrows the fault quickly.

Work through the layers in order: **resolve → endpoints → rules → datapath → backend**. Each step narrows where the fault can be. Start with the Service and its endpoints, then check the client's DNS, then the node's rules, and only then the packets. The order matters because each layer depends on the one before it. If the Service has no ready endpoints, checking the packets first only shows you a dead end.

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

The table maps common symptoms to their likely causes and the check that confirms each one. Find the row that matches what you see, then run its check.

A quick way to use the table is to start from the symptom, not the component. A client that gets connection refused points you at endpoints. A client that times out from only some nodes points you at those nodes or the network between them. Reading the symptom first keeps you from opening every log in the cluster.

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

Watch the kube-proxy metrics as well. `kubeproxy_sync_proxy_rules_duration_seconds` and `kubeproxy_sync_proxy_rules_last_timestamp_seconds` show how long syncs take and when they last ran. `kubeproxy_network_programming_duration_seconds` measures the time from an endpoint change to its programming, and `kubeproxy_sync_proxy_rules_iptables_total` counts the iptables rules. Alert if programming latency exceeds a few seconds or syncs stall.

### 10. Common mistakes

Most Service outages come from a small set of mistakes, and many of them show up right after a change. A rollout finishes, the new pods look healthy, and the Service still returns nothing.

Selectors cause the first group of mistakes. A selector that does not match the pod labels breaks the Service, and so does one that matches pods from another Deployment. A wrong `targetPort` causes trouble too, and so does forgetting that named ports must match.

Round-robin is a common expectation, and it is wrong for iptables mode. There, the choice is random for each new connection, and long-lived connections stay where they are. Expecting a Service IP to answer a ping is another mistake, because ICMP to a ClusterIP usually isn't handled.

Using `externalTrafficPolicy: Local` without topology spread or load balancer health checks causes trouble as well. Running iptables-mode kube-proxy with tens of thousands of Services, while ignoring sync latency, is a mistake too. So is ignoring conntrack limits on ingress or gateway nodes, or letting DNS over UDP storm without NodeLocal DNS.

Treating `ExternalName` as a proxy is a mistake. Using `externalIPs`, or exposing NodePort ranges publicly, is one too. Running L4 balancing for HTTP/2 or gRPC inference traffic, and then expecting even load, is a mistake. Forgetting that NetworkPolicy and host firewalls affect node-to-pod probes and Service traffic causes surprises as well.

Check the selector and `targetPort` first, because they are the first items on this list.

Each mistake above leaves a clue. A selector mistake shows `Endpoints: <none>`. A `targetPort` mistake shows refused connections even when the endpoints look fine. A traffic policy mistake shows a client IP you did not expect. Matching the clue to the mistake is usually faster than re-reading the manifest.

### 11. Interview angles

In an interview, the panel usually starts with a single packet, not a diagram. They want to hear you follow that packet through the Service path, not only name the components.

Interviewers use these questions to see whether you can follow a packet through the Service path, not just name the components. Answer each one by tracing what happens in the kernel.

- "How does a ClusterIP work? There's no process; explain what happens to a packet."
- "iptables vs IPVS vs nftables vs eBPF kube-proxy: trade-offs and scale limits."
- "What is an EndpointSlice and why did it replace Endpoints?"
- "Explain `externalTrafficPolicy: Local` vs `Cluster`."
- "A Service works from some pods but not others. How do you debug?"
- "Why does gRPC load balance badly through a Service? Fixes?"
- "What breaks when conntrack fills up? How do you size/monitor it?"
- "How would you expose an inference gateway on bare metal?" (MetalLB/BGP, ingress/Gateway, traffic policy.)

### Checkpoint questions (20)

<details>
<summary>1. If you run `ss -tulpn` or `netstat` on a Kubernetes node, why is there NO process listening on a Service's `ClusterIP`?</summary>

A `ClusterIP` is a **purely virtual IP (`VIP`)** taken from `--service-cluster-ip-range` (`10.96.0.0/12`). No socket or daemon binds to it. The exception is IPVS mode, where the VIP is bound to the dummy `kube-ipvs0` interface, so the kernel treats it as local. Instead, when a pod sends a packet to `<ClusterIP>:<port>`, the node's kernel datapath handles it. That datapath is `netfilter` (`iptables` or `nftables`) or IPVS rules programmed by `kube-proxy`, or an `eBPF` `cgroup/connect4` program in Cilium. It rewrites the destination (`DNAT`) to a healthy backend, `<PodIP>:<targetPort>`.
</details>

<details>
<summary>2. Why can't you `ping <ClusterIP>` by default, even when `curl http://<ClusterIP>:<port>` works perfectly?</summary>

In `iptables` and `nftables` modes, `kube-proxy` writes `DNAT` rules that match only the layer-4 `protocol` (`TCP`, `UDP` or `SCTP`) and the `--dport <port>` declared in `Service.spec.ports`. A `ping` sends ICMP Echo Request packets, which have no TCP or UDP port. Those packets match no `KUBE-SVC-*` rule, so they are dropped or sent into a black hole. Test a Service with `curl`, `nc -zv` or `grpcurl` on its declared port, never with `ping`.
</details>

<details>
<summary>3. Why did Kubernetes introduce `EndpointSlice`s (`discovery.k8s.io/v1`) to replace the original `Endpoints` (`v1`) resource?</summary>

The legacy `Endpoints` object stored **all** backend pod IPs for a Service in one monolithic API object. Take a Service with 5,000 pods on a 1,000-node cluster:
1. The single `Endpoints` object exceeded `etcd`'s 1.5 MiB object size limit.
2. Each time **one** pod started, died or flipped readiness, `kube-apiserver` had to serialize the whole 5,000-endpoint object and broadcast it to all 1,000 `kube-proxy` watchers. That is $5,000 \times 1,000 = O(N^2)$ network traffic.

`EndpointSlice` splits endpoints into shards of at most **100 endpoints per slice** (`maxEndpointsPerSlice`). A single pod readiness change then updates only one small slice of 100 endpoints.
</details>

<details>
<summary>4. In `iptables` mode, why do the 4 rules inside `KUBE-SVC-XXXX` have probabilities `0.25`, `0.33333`, `0.50`, and `1.0` instead of `0.25` on every rule (Networking and Kubernetes, Chapter 4)?</summary>

`iptables` evaluates rules from top to bottom, so rule $i$ is reached only if rules $0 \dots i-1$ did **not** match. Each of the $N = 4$ backends (`KUBE-SEP-*`) should get an equal, unconditional share of $1/4 = 25\%$:
- **Rule 1 (`i=0`):** Matches with probability $1/4 = \mathbf{0.25}$, which is 25% of total traffic. The other 75% continues.
- **Rule 2 (`i=1`):** Matches $1/3 = \mathbf{0.33333}$ of the remaining 75%. That is $0.33333 \times 0.75 = 25\%$ of total traffic, and 50% continues.
- **Rule 3 (`i=2`):** Matches $1/2 = \mathbf{0.50}$ of the remaining 50%. That is $0.50 \times 0.50 = 25\%$ of total traffic, and 25% continues.
- **Rule 4 (`i=3`):** An unconditional jump ($\mathbf{1.0}$) that takes the remaining 25%.

In general, rule $i$ (counting from 0) uses **`--probability 1 / (N - i)`**.
</details>

<details>
<summary>5. Why does `kube-proxy` in `iptables` mode degrade severely beyond ~5,000 Services or ~25,000 endpoints?</summary>

There are two kernel bottlenecks. First, every new connection's packet walks the `KUBE-SERVICES` chain, which means linear $O(S)$ rule evaluation that compares the destination IP and port against thousands of rules. Second, whenever an endpoint changes, `kube-proxy` must serialize the **entire** NAT table, tens of thousands of lines, and run `iptables-restore`. That call takes the global kernel `xtables` lock and can take several seconds and 100% of a CPU core for each sync.
</details>

<details>
<summary>6. How does `kube-proxy` in `IPVS` mode work (Production Kubernetes, Chapter 6, and Networking and Kubernetes, Chapter 4), and what are its six load-balancing schedulers?</summary>

In `IPVS` mode, `kube-proxy` creates a dummy network interface named **`kube-ipvs0`** and binds every `ClusterIP` to it. It stores ClusterIP and NodePort sets in kernel **`ipset` hash tables**, which give $O(1)$ lookup. It creates one IPVS **Virtual Server** per Service port, with one **Real Server** per healthy pod IP. Pods can then be added or removed quickly, without rewriting the whole ruleset.

The six `--ipvs-scheduler` modes, from Networking and Kubernetes, Chapter 4, are:
1. **`rr` (Round-Robin, default)**
2. **`lc` (Least Connection):** Sends to the backend with the fewest active connections.
3. **`dh` (Destination Hashing)**
4. **`sh` (Source Hashing)**
5. **`sed` (Shortest Expected Delay)**
6. **`nq` (Never Queue)**
</details>

<details>
<summary>7. How does `kube-proxy` in `nftables` mode improve on both `iptables` and `IPVS`?</summary>

`nftables` mode creates one dedicated kernel table, `table ip kube-proxy`. It uses native `nftables` verdict maps (`vmap`) keyed by `(protocol . daddr . dport)`. Three things follow. A packet lookup is an $O(1)$ hash or map lookup, not a linear scan of chains. Updates are incremental transactions that change only the changed Service's map entries, not a full `iptables-restore` dump. And it needs no `ip_vs` kernel modules or dummy `kube-ipvs0` interface, and it never contends for the legacy `xtables` lock with CNI or firewall tools.
</details>

<details>
<summary>8. How does Cilium's `eBPF` `kube-proxy` replacement (`Socket-LB`) eliminate packet-level `DNAT` and `conntrack` for in-cluster traffic?</summary>

Cilium does not let a pod build a TCP packet addressed to `ClusterIP:80` and then rewrite its headers in `netfilter` on the `veth` interface. Instead, it attaches an eBPF program to the **`cgroup/connect4`** socket hook, and `sendmsg4` as well. When an application in the pod calls `connect(fd, ClusterIP:80)`, the eBPF hook rewrites the destination `sockaddr_in` in memory to `<PodIP>:8000`. That happens before the first TCP SYN is created. So every packet on the wire already carries the real `<PodIP>:8000` address. No packet DNAT is needed, no reverse NAT is needed on return packets, and there is no Service `conntrack` overhead.
</details>

<details>
<summary>9. What is the role of `conntrack` during a standard `iptables` Service connection (Production Kubernetes, Chapter 6), and what breaks without it?</summary>

Take pod A at `10.244.1.5:54321` connecting to a ClusterIP at `10.96.0.100:80`. `iptables` `PREROUTING` rewrites (`DNAT`s) the destination to pod B at `10.244.2.9:8000`, so pod B sees a packet from `10.244.1.5:54321`. Pod B then sends its `SYN-ACK` reply with source `10.244.2.9:8000`. If that reply reached pod A with that source, pod A's TCP stack would send a `RST` and drop it. Pod A opened a socket to `10.96.0.100:80`, not to `10.244.2.9:8000`.

The kernel's **`nf_conntrack`** table prevents this. It records the 5-tuple mapping: pre-NAT `10.244.1.5:54321 -> 10.96.0.100:80` matches post-NAT `10.244.1.5:54321 -> 10.244.2.9:8000`. The return packet is un-NAT'd back to source `10.96.0.100:80` before it reaches pod A. Later packets in the same TCP flow skip the `KUBE-SERVICES` rules and follow the cached conntrack entry.
</details>

<details>
<summary>10. What is \"Hairpin Traffic\" (`KUBE-MARK-MASQ`), and why does a Pod talking to its own Service deadlock without it?</summary>

Suppose pod A (`10.244.1.5`) connects to its own Service (`10.96.0.100:80`), and `kube-proxy` randomly picks pod A itself, `10.244.1.5:8000`, as the backend. This is hairpin traffic. After `DNAT`, the packet has source IP `10.244.1.5` and destination IP `10.244.1.5`. Pod A's kernel sees that the source is local to pod A. It therefore delivers the `SYN-ACK` reply internally over `lo`, without sending it out `eth0` to the host kernel. The host's `conntrack` never un-NATs the reply back to `10.96.0.100`, so the connection hangs.

The fix is the `KUBE-SEP-*` rule `-s 10.244.1.5 -j KUBE-MARK-MASQ`. It marks hairpin packets (`0x4000`) for `MASQUERADE`, which is SNAT to the node or bridge IP, in `POSTROUTING`. Paired with bridge `hairpin_mode = 1`, the reply then goes back out `eth0` through host `conntrack`.
</details>

<details>
<summary>11. Compare `externalTrafficPolicy: Cluster` vs. `externalTrafficPolicy: Local` on a `NodePort` or `LoadBalancer` Service.</summary>

- **`externalTrafficPolicy: Cluster` (default):** A node that receives external traffic on the `NodePort` balances across **all Ready endpoints in the cluster**, including those on other nodes. The ingress node then performs **SNAT (`MASQUERADE`)** so the return packet comes back through the node that holds the conntrack entry. SNAT overwrites the client's real source IP with the node's IP, and it adds an extra cross-node hop.
- **`externalTrafficPolicy: Local`:** The receiving node forwards only to endpoints running on that same node. There is no SNAT, so the client's true source IP is preserved, and there is no extra hop. A node with no local endpoints returns HTTP `503` on the Service's auto-allocated **`healthCheckNodePort`**, so the external cloud load balancer stops sending traffic to that node.
</details>

<details>
<summary>12. Why does a gRPC or HTTP/2 client sending 10,000 inference requests through a standard Kubernetes `ClusterIP` Service send 100% of its traffic to a single `vllm` Pod?</summary>

Standard `ClusterIP` balancing (`iptables`, `IPVS`, `nftables`, and the `cgroup/connect4` eBPF path) works at **Layer 4, per TCP connection**. The backend is chosen once, when the TCP `SYN` or `connect()` happens. Every later packet on that connection follows the established socket or conntrack mapping to the same pod. gRPC and HTTP/2 multiplex thousands of RPCs or streams over one long-lived TCP connection, so all 10,000 requests land on one pod. The other $N-1$ GPU pods sit idle.

There are three fixes:
1. Use a **Headless Service (`clusterIP: None`)** with gRPC client-side load balancing, for example `dns:///vllm.serving.svc.cluster.local` with `{"loadBalancingConfig": [{"round_robin": {}}]}`.
2. Route through an **L7 HTTP/2-aware proxy, Gateway API or service mesh** such as Envoy, Istio, Linkerd or NGINX.
3. Configure `MAX_CONNECTION_AGE` on the gRPC server, so it forces periodic reconnects.
</details>

<details>
<summary>13. What annotations request an internal (VPC-private) `LoadBalancer` Service on GCP, AWS, Azure, and Alibaba Cloud (Kubernetes: Up and Running, Chapter 7), and what YAML quoting rule applies (Networking and Kubernetes, Chapter 5)?</summary>

- **GCP (GKE):** `cloud.google.com/load-balancer-type: "Internal"`, or `networking.gke.io/load-balancer-type: "Internal"`
- **AWS (EKS):** `service.beta.kubernetes.io/aws-load-balancer-internal: "true"`, or with the AWS Load Balancer Controller, `aws-load-balancer-scheme: "internal"`
- **Azure (AKS):** `service.beta.kubernetes.io/azure-load-balancer-internal: "true"`
- **Alibaba Cloud:** `service.beta.kubernetes.io/alibaba-cloud-loadbalancer-address-type: "intranet"`

In `metadata.annotations`, every value is typed as a string map, `map[string]string`. So a boolean-looking value such as `"true"` must always be enclosed in quotes (Networking and Kubernetes, Chapter 5).
</details>

<details>
<summary>14. How do you use a Kubernetes `Service` to route to an external database or GPU cluster outside Kubernetes (a Service without a `selector`, Kubernetes: Up and Running, Chapter 7)?</summary>

Create a `Service` and leave out `spec.selector`. Because there is no selector, the `EndpointSlice` controller does not fill in endpoints on its own. You create a matching **`EndpointSlice`**, or an `Endpoints` object with exactly the same `metadata.name` as the `Service`, that lists the external IP addresses and ports. In-cluster pods can then connect to `external-db.default.svc.cluster.local` through the usual `ClusterIP` DNAT. Later, you can move the backend between external IPs and in-cluster pods without changing application configs.
</details>

<details>
<summary>15. How does MetalLB provide `Service type: LoadBalancer` on bare-metal GPU clusters in Layer 2 mode vs. BGP mode (Networking and Kubernetes, Chapter 5)?</summary>

MetalLB runs a cluster-wide `controller` Deployment, which assigns external VIPs from an `IPAddressPool`. It also runs a per-node `speaker` DaemonSet.
- **Layer 2 (`L2Advertisement`) mode:** One elected `speaker` node claims the Service's external IP and answers **ARP (IPv4) or NDP (IPv6)** requests on the local LAN subnet. It is simple, because no router configuration is needed. But all ingress traffic for that VIP enters through a single node, which is a `single-node bandwidth bottleneck`. Failover takes a few seconds of gratuitous ARP.
- **BGP (`BGPAdvertisement`) mode:** Each `speaker` node, or each node with local endpoints under `externalTrafficPolicy: Local`, peers over **BGP (TCP port 179)** with the top-of-rack (`ToR`) switches. It advertises a `/32` host route for the VIP, which enables true **ECMP multi-node load balancing** at line rate across the rack switches.
</details>

<details>
<summary>16. Why must `ipvs.strictARP: true` be enabled in `KubeProxyConfiguration` when using `kube-proxy` in IPVS mode with MetalLB Layer 2 mode?</summary>

In IPVS mode, `kube-proxy` binds every Service IP, including `LoadBalancer` external VIPs, to the dummy **`kube-ipvs0`** interface on every node. By default on Linux (`arp_ignore = 0`), the kernel answers an ARP request for any IP address on any interface of the host, and that includes `kube-ipvs0`. So every node in the cluster replies to ARP requests for the MetalLB VIP, which pulls traffic away from the elected MetalLB L2 speaker. Setting **`strictARP: true`** makes `kube-proxy` set `net.ipv4.conf.all.arp_ignore = 1` and `arp_announce = 2`. Nodes then answer ARP only for IPs configured on the actual physical ingress interface.
</details>

<details>
<summary>17. What are the two drawbacks of relying on Kubernetes-injected `<SVC>_SERVICE_HOST` environment variables instead of CoreDNS (Production Kubernetes, Chapter 6)?</summary>

1. **Creation-order bug:** `kubelet` injects environment variables only for Services that exist when the pod starts. A Service created after the pod starts does not appear in its `env`.
2. **Environment variable explosion:** In clusters with thousands of Services, injecting several variables per Service into every pod slows container startup. It can also exceed the Linux kernel `execve` argument and environment buffer limit (`Argument list too long`), which crashes pod startup. Set **`enableServiceLinks: false`** in Pod specs.
</details>

<details>
<summary>18. What is `publishNotReadyAddresses: true` on a Headless Service, and why do `StatefulSet`s and distributed training jobs need it?</summary>

Normally, the `EndpointSlice` controller includes a pod's IP in an `EndpointSlice` only after the pod passes its `readinessProbe`. CoreDNS returns A and AAAA records for `pod-0.svc.ns.svc.cluster.local` only after that point too. Clustered databases, such as `etcd`, Raft and ZooKeeper, and multi-node PyTorch or MPI jobs launched through a Headless Service, face a problem here. Their peers must find each other by DNS hostname while they initialize, before any pod can become Ready. Setting **`publishNotReadyAddresses: true`** on the Service tells the `EndpointSlice` controller and CoreDNS to publish DNS records for the pods immediately, even while `ready: false`.
</details>

<details>
<summary>19. How does Topology-Aware Routing (`trafficDistribution: PreferClose`) reduce cross-zone latency and cloud egress costs?</summary>

When `trafficDistribution: PreferClose` is enabled on a Service, or `service.kubernetes.io/topology-mode: Auto` is set, the `EndpointSlice` controller fills in **`hints.forZones`** on each endpoint. The hint is based on the zone of the endpoint's node, from `topology.kubernetes.io/zone`. `kube-proxy`, or Cilium, on a node in `us-central1-a` then filters the `EndpointSlice` to prefer endpoints whose `forZones` hint matches `us-central1-a`. That keeps inference and storage traffic inside the local availability zone. If a zone has no healthy endpoints, routing falls back automatically to the whole cluster.
</details>

<details>
<summary>20. What Prometheus metric measures the end-to-end latency between an endpoint becoming Ready and `kube-proxy` finishing programming the kernel datapath?</summary>

**`kubeproxy_network_programming_duration_seconds`** is a histogram. It measures the time from when the Pod or EndpointSlice change timestamp was recorded in the API to when `kube-proxy` finished its `iptables-restore`, `ipvs` or `nft` sync on the node. It is paired with **`kubeproxy_sync_proxy_rules_duration_seconds`**, which measures the duration of the local kernel rule sync itself.
</details>

## 5.11 DNS and service discovery with CoreDNS

### 1. Records Kubernetes creates

![Kubernetes DNS records, CoreDNS and resolver behaviour](/img/linux-prelims/74a-k8s-dns-records.jpg)

*Figure: Detailed view: records, CoreDNS plugins, ndots and troubleshooting.*

![Kubernetes DNS names and records](/img/linux-prelims/74a-k8s-dns-names-records.jpg)

*Figure: Service FQDN anatomy, record types, ClusterIP vs headless vs StatefulSet DNS.*


Your application rarely works with raw IP addresses. It asks for a name such as `alpaca-prod`, and something has to turn that name into an address. DNS names follow `<name>.<namespace>.svc.<cluster-domain>`, and the cluster domain defaults to `cluster.local`. The DNS server is **CoreDNS**, the default since 1.13. It runs as a Deployment named `coredns` in `kube-system`, behind a Service named `kube-dns` whose ClusterIP is usually `10.96.0.10`. The name `kube-dns` is a legacy name that was kept on purpose.

CoreDNS watches the Kubernetes API for Services, `EndpointSlices`, Namespaces and, optionally, Pods. It answers authoritatively for the cluster domain, so it is the single source of truth for those names. Think of CoreDNS as a receptionist who keeps a copy of the company directory and updates it whenever someone joins or moves desks. Callers ask the receptionist, not the people themselves, and the receptionist's copy is what they get back.

The table shows which record each kind of object produces. Read it as a lookup: find the object you have, then check the record you will get back.

| Object | Record |
|---|---|
| ClusterIP Service `svc` in `ns` | `svc.ns.svc.cluster.local.` A (and AAAA for IPv6) → ClusterIP |
| Headless Service (no ClusterIP) | `svc.ns.svc.cluster.local.` A/AAAA → set of ready pod IPs |
| Named port | SRV `_http._tcp.svc.ns.svc.cluster.local.` → target + port; for headless: one SRV per pod `pod.svc.ns.svc...` |
| StatefulSet pod behind headless Service with `serviceName` | `pod-0.svc.ns.svc.cluster.local.` A → that pod IP (stable per-pod identity) |
| ExternalName Service | CNAME → external name |
| Pod IP (optional `pods insecure`/`verified` mode) | `10-244-3-17.ns.pod.cluster.local.` A → 10.244.3.17 (rarely useful) |
| Pod with `hostname`/`subdomain` set and matching headless Service | `hostname.subdomain.ns.svc.cluster.local.` |
| Reverse lookups | PTR for Service IPs and pod IPs (via `kubernetes` plugin `PTR`) |

Record types are short labels for the kind of answer. An A record returns an IPv4 address, and an AAAA record returns an IPv6 address. An SRV record returns a host and a port, a CNAME returns another name, and a PTR record runs the other way, from an address back to a name.

Short names work through the pod's search path. From namespace `ns`, `svc` resolves through `svc.ns.svc.cluster.local`, while `svc.other-ns` resolves through `svc.cluster.local`. For cross-namespace access, use at least `svc.ns` or the full name.

A temporary pod is the easiest place to check these names. The commands below start one and then query the names from inside it. Think of the temporary pod as a visitor's badge. It lets you into the cluster's network for a short visit, and `--rm` removes it when you exit, so nothing is left behind.

```bash
kubectl run -it --rm dns --image=registry.k8s.io/e2e-test-images/jessie-dnsutils:1.3 --restart=Never -- sh
nslookup kubernetes.default
dig +short kubernetes.default.svc.cluster.local
dig +short SRV _https._tcp.kubernetes.default.svc.cluster.local
dig +short my-headless.ns.svc.cluster.local          # multiple A records
dig +short pod-0.my-headless.ns.svc.cluster.local
cat /etc/resolv.conf
```

Each command asks a different question, but `nslookup` and `dig` both ask the same DNS server, so their answers should agree.

Compare the single answer for `kubernetes.default` with the several answers for the headless name. The `resolv.conf` file at the end shows the search path that made the short names work.

#### Reading a Service name

Say you are looking at the kuard demo app and want to know where `alpaca-prod` really points. A name like that looks short, but Kubernetes builds a longer name behind it. The kuard app has a DNS Query section on its status page. Query the A record for `alpaca-prod` there. The answer looks something like this:

```
;; opcode: QUERY, status: NOERROR, id: 12071
;; flags: qr aa rd ra; QUERY: 1, ANSWER: 1, AUTHORITY: 0, ADDITIONAL: 0
;; QUESTION SECTION:
;alpaca-prod.default.svc.cluster.local. IN A
;; ANSWER SECTION:
alpaca-prod.default.svc.cluster.local. 30 IN A 10.115.245.13
```

The answer gives the Service's cluster IP, 10.115.245.13. The full DNS name is `alpaca-prod.default.svc.cluster.local.`, and each part has a job:

- `alpaca-prod` is the name of the Service.
- `default` is the namespace the Service lives in.
- `svc` says this is a Service. It leaves room for Kubernetes to expose other types of objects as DNS names later.
- `cluster.local.` is the base domain for the cluster. It is the default, and most clusters show it. Administrators can change it so that names stay unique across several clusters.

Inside your own namespace, the service name `alpaca-prod` is enough. To reach a Service in another namespace, add the namespace, as in `alpaca-prod.default`. You can also use the fully qualified name, `alpaca-prod.default.svc.cluster.local.` Try all three in the DNS Query section of kuard. Use the short name inside your own namespace, and the namespace-qualified name when you cross into another one. A useful habit is to write the namespace into every cross-namespace reference. A name like `alpaca-prod.default` reads clearly in a config file, and a reviewer can see where it points without working out the search path.

### 2. Resolver behaviour inside pods

![Pod resolver, search domains and ndots](/img/linux-prelims/74b-k8s-pod-resolver-ndots.jpg)

*Figure: How resolv.conf and ndots:5 expand lookups.*

A pod that looks up `api.example.com` can send 8 or more queries before it gets an answer. The reason sits in the pod's `/etc/resolv.conf`. The kubelet writes that file according to `dnsPolicy`, and the table shows what each value produces.

| `dnsPolicy` | Result |
|---|---|
| `ClusterFirst` (default) | `nameserver <kube-dns ClusterIP>`; search domains `<ns>.svc.<domain> svc.<domain> <domain>` plus the node's search domains; `options ndots:5`. Names not under the cluster domain are forwarded upstream by CoreDNS |
| `Default` | Inherit the node's resolver config (`/etc/resolv.conf` or the kubelet `resolvConf`) — **not** the default policy despite the name |
| `ClusterFirstWithHostNet` | For `hostNetwork: true` pods that still want cluster DNS |
| `None` | Use only `dnsConfig` (custom nameservers, searches, options) |

`Default` is the one that surprises you, because it does not mean the default. It hands the pod the node's own resolver settings. Think of the policy name as a job title. `Default` sounds like the standard choice, but its job is narrower. The usual choice for a pod on the cluster network is `ClusterFirst`, which is the one the default setting gives you.

The snippet below sets the resolver options and an extra search domain in the pod spec.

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

Each `options` entry tunes the resolver, and `searches` adds one more domain to the search path. Think of the options as dials on a radio. Each one changes how the resolver tunes in to the answer, and none of them changes which names exist. The `ndots` value here is 2, not 5, which changes how many lookups go through the search list. Read the snippet line by line. `dnsPolicy: ClusterFirst` keeps the pod on the cluster resolver. `dnsConfig` then adds tuning on top of that policy, so the pod stays inside the cluster and only its settings change. The `single-request-reopen` option comes back in the race section below.

#### The ndots:5 problem

Here is the problem in plain words. `ndots:5` means that if a name has fewer than 5 dots, the resolver tries the search domains first. Take a lookup of `api.example.com` from namespace `ml`. That name has 2 dots, so the resolver tries the search domains before it tries the name as written. Each name below gets an A query and an AAAA query, so you can count them:

1. `api.example.com.ml.svc.cluster.local` returns NXDOMAIN.
2. `api.example.com.svc.cluster.local` returns NXDOMAIN.
3. `api.example.com.cluster.local` returns NXDOMAIN.
4. `api.example.com.<node-search>` returns NXDOMAIN, once for each node search domain.
5. Finally, `api.example.com.` gets an answer.

Walk the list once more with the reason in mind. The resolver does not know that `api.example.com` lives outside the cluster, so it assumes the name might be a Service and tries each search domain first. Each try costs a round trip, and each try fails for a name that is not in the cluster.

That is 8 or more queries for one hostname. For workloads that call external services often, such as downloading datasets or calling APIs, this multiplies CoreDNS load and latency. Each failed lookup also shows up as an NXDOMAIN in the CoreDNS logs. Put simply, every name that is not inside the cluster pays a toll of wasted lookups before it gets the answer it needed.

You have several ways to cut this down:

- Use fully qualified names with a trailing dot, such as `api.example.com.`, in configs for external endpoints. The dot tells the resolver to skip the search list. Think of the trailing dot as writing the full street address on an envelope. The post office does not have to guess the city.
- Lower `ndots` to 2 with `dnsConfig` for pods that mostly call external names. 2 is a common compromise. With `ndots:2`, a name such as `api.example.com`, which has 2 dots, is tried as an absolute name first. One-dot in-cluster names like `svc.ns` still go through the search path, and names with no dot (`svc`) always use it.
- Use the CoreDNS `autopath` plugin to complete the search path on the server side. It needs pod mode `verified` and adds load on the API server.
- Turn on NodeLocal DNSCache, so that repeated NXDOMAINs are cached on each node.
- Avoid musl-libc quirks. Alpine's resolver, in older versions, queries all nameservers in parallel. Put simply, its lookups can behave differently from glibc, so test the image before you rely on it for name-heavy work. It also does not support the full search semantics reliably, with known issues around `ndots` and TCP fallback. That is one more reason to avoid Alpine in ML containers.

glibc also sends A and AAAA queries in parallel from the same socket, which is the source of the conntrack race described below. The options `single-request` and `single-request-reopen` serialize those queries. The second one also reopens the socket, at some latency cost. `use-vc` forces TCP. Put simply, when two questions leave the same socket at the same moment, they can collide inside the kernel. The serialize options make the pod ask one question, wait for the answer, and only then ask the second.

For most external calls, the trailing dot is the first change you should make.

### 3. CoreDNS architecture

A single DNS query from a pod passes through several components before it gets an answer. The diagram shows that path, from the pod's resolver through NodeLocal DNSCache to CoreDNS and then to the upstream resolver. Follow one lookup of `alpaca-prod` from a pod to see how the parts work together. The resolver appends search domains. The query goes to the node-local cache if one exists, and a miss goes on to CoreDNS. The `kubernetes` plugin answers cluster names from its copy of the API data. Any other name goes to the `forward` plugin, which asks the upstream resolver.

CoreDNS is a chain of plugins. Each server block in the Corefile, which lives in the ConfigMap `kube-system/coredns`, defines zones and plugins. The plugins run in a fixed order that is set when CoreDNS is compiled. The order you write them in the file does not change that order. Think of the Corefile as a row of stations on a conveyor belt. A query moves through the stations in a fixed order, and each station either answers, passes the query on or leaves it alone.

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

The first line, `.:53`, says this block answers every zone on port 53. The braces hold the plugins for that zone. Read the block as a list of features rather than a sequence of steps. The `fallthrough` setting is the one to notice. It lets the `kubernetes` plugin hand a query to the next plugin when it has no record, which the block above uses for reverse lookups. The table below is a lookup for the plugins you are most likely to meet when you read a Corefile.

| Plugin | Function |
|---|---|
| `errors` | Log errors |
| `health` / `ready` | Liveness (`:8080/health`, `lameduck` drains) and readiness (`:8181/ready`) endpoints |
| `kubernetes` | Answers for the cluster domain from API objects; options `pods disabled\|insecure\|verified`, `ttl`, `endpoint_pod_names`, `fallthrough`, `namespaces`, `labels` |
| `forward` | Send non-cluster queries to upstream resolvers (node's resolv.conf or explicit list); health checks, policy (`random`, `round_robin`, `sequential`), TLS/DoT |
| `cache` | Cache positive and negative responses (`cache 30` seconds; `success`/`denial` capacity and TTL); prefetch |
| `loop` | Detect forwarding loops (CoreDNS crash with "Loop detected" when node resolv.conf points to 127.0.0.53 on systemd-resolved: set kubelet `resolvConf: /run/systemd/resolve/resolv.conf`) |
| `reload` | Auto-reload on Corefile change |
| `loadbalance` | Randomise order of A records |
| `prometheus` | Metrics |
| `rewrite` | Rewrite names/types (migrate domains, alias) |
| `hosts` | Serve entries from a hosts file |
| `template` | Synthesize records by regex |
| `autopath` | Server-side search path completion |
| `log` | Query logging (verbose; use for debugging only) |
| `acl`, `dnssec`, `nsid`, `trace`, `forward` variants | Access control, DNSSEC, tracing |

### 4. Scaling and hardening

![CoreDNS scaling and hardening](/img/linux-prelims/74c-k8s-coredns-scaling.jpg)

*Figure: NodeLocal DNSCache, CoreDNS autoscaling, ndots tuning and diagnosis.*


The first DNS outage many teams see happens when a big job starts. Thousands of pods begin together, each one looking up names, and CoreDNS, which was sized for normal traffic, falls behind. The fix is to plan that load before the job starts.

#### NodeLocal DNSCache

NodeLocal DNSCache runs a caching CoreDNS, `node-local-dns`, as a `DaemonSet` on every node. It listens on a link-local address, `169.254.20.10`, and on the `kube-dns` ClusterIP, through a dummy interface and NOTRACK iptables rules. Pods query the local cache with no DNAT, no conntrack and no cross-node hop. Think of the node-local cache as a small shop on every street corner. Most requests are answered at the corner, and only new questions travel to the main warehouse.

Cache misses go over TCP to the upstream `kube-dns` Service. That avoids the UDP conntrack race and spreads the load. Negative caching also reduces NXDOMAIN storms. Put simply, the node remembers that a name does not exist, so the next pod that asks gets the same answer from the node instead of from CoreDNS. To install it, take the manifest from the Kubernetes repository and set `__PILLAR__LOCAL__DNS__`, `__PILLAR__DNS__SERVER__` and `__PILLAR__DNS__DOMAIN__`. Then point the kubelet `clusterDNS` at the link-local IP. You can also leave `clusterDNS` alone and use the dummy-interface binding in iptables mode. Install steps change between releases, so read the manifest that matches your Kubernetes version before you apply it.

Run it as a critical `DaemonSet`. If one node's cache fails, that node's pods lose DNS until the cache restarts. The cache uses `hostNetwork` and a dedicated interface, so set rollout limits such as `maxUnavailable: 10%`, add readiness checks, and consider a fallback to the cluster DNS Service with the search order. For Cilium, local DNS can be handled by its DNS proxy or by `localRedirectPolicy`.

Decide how each node falls back if its cache is down before you roll NodeLocal DNSCache out.

#### The conntrack/UDP race and 5-second delays

The symptom is a lookup that takes exactly 5 s, which is the default resolver timeout, or an intermittent `EAI_AGAIN`. A short picture helps. Two people try to write their names on the same guest book page at the same instant, and one pen stroke lands on top of the other. The second entry is lost, and the person who wrote it waits for a confirmation that never comes. The cause sits in the kernel. glibc sends the A and AAAA queries from the same UDP socket at the same time. Both packets hit netfilter `conntrack` together. The DNAT that kube-proxy applies, to reach the kube-dns ClusterIP, creates entries, and one of those insertions races with the other. The packet loses the race and is dropped. The resolver then waits, times out and retries.

Each fix removes one ingredient of the race: the shared socket, the DNAT, or the UDP path. Several fixes address this. NodeLocal DNSCache removes the DNAT. The `single-request-reopen` option separates the two queries. Sending DNS over TCP avoids the race as well. Newer kernels help, because the races are mostly fixed in 5.0+ with later patches. An eBPF kube-proxy replacement avoids conntrack for socket load balancing. Reducing simultaneous lookups helps too, through connection pooling and caching in the application. Keep the Alpine-specific caveats in mind as well.

If you see exact 5-second delays, check the conntrack counters before you change the application.

#### Other hardening and operations

A few smaller habits keep DNS healthy over time. Think of these as the small habits of a tidy kitchen. None of them looks urgent, and each one prevents a late-night problem. Keep CoreDNS and the Corefile in GitOps, and test changes in staging first. Check version skew against Kubernetes releases, and watch for the `loop` plugin crash.

Each default-deny namespace needs a NetworkPolicy that allows DNS egress, UDP and TCP port 53, to `kube-dns` and to the node-local IP, as covered in 5.15. Think of a default-deny policy as a building that locks every door. DNS needs its own open door, or no pod in the namespace can look up a name.

Limit the damage from abusive clients. `ratelimit` through external proxies is limited, so rely on pod quotas and on alerts for per-pod QPS. Metrics by client IP need query logging.

For security, watch for DNS exfiltration and tunnelling by logging anomalies. DNSSEC is not typical inside a cluster. Avoid exposing CoreDNS outside the cluster, and restrict zone transfer, which is not enabled.

For TTLs, the `kubernetes` plugin uses `ttl 30` for Services, while some distributions use 5s. A short TTL with a cache keeps endpoints fresh. A long TTL delays failover for headless discovery.

For IPv6 and dual-stack, AAAA lookups for Services without IPv6 return NODATA but still cost a query. Serialise them with `single-request`, or set address-family hints in applications where it matters.

Put the Corefile under GitOps and test each change in staging before it reaches production.

### 7. Debugging method

A pod reports that a name will not resolve. Before you change any config, work through the steps below in order, and stop at the first step that shows a fault. The order matters because each step rules out one layer. You start with the client's view, move toward the server, and only then look at the network and the kernel.

Step 1: begin by asking whether you are looking at a DNS failure at all. From the failing pod, run `getent hosts svc.ns` and `dig`. If `curl` works by IP while the name fails, the problem is DNS.

Step 2: next, find out which resolver the pod uses. Think of this step as checking the address book the pod carries with it. Run `cat /etc/resolv.conf`. The nameserver IP should match `kube-dns` or the node-local cache. Note the `ndots` value, the search list and the `dnsPolicy`.

Step 3: then check whether you can see that CoreDNS itself is healthy. Its pods should be Running and Ready, the endpoints should be present, and the logs should show no `loop`, `SERVFAIL` or forward errors. To test the CoreDNS pod directly, query its IP with `dig @<coredns-pod-ip> kubernetes.default.svc.cluster.local`.

Step 4: compare the paths. Put the three paths side by side, and the slow or failing one shows you the layer to inspect. Querying through the ClusterIP tests kube-proxy and the CNI. Querying the pod IP tests CoreDNS alone. Querying the node-local cache tests that layer.

Step 5: check the upstream. Put simply, CoreDNS can be healthy and still fail every external name when its own upstream is cut off. Run `dig @<upstream> example.com` from the CoreDNS pod or the node. Then check `forward` health, the firewall or security group for UDP and TCP 53, and the node's `resolv.conf`.

Step 6: confirm that the records exist. An empty headless Service returns no A records, so check the Service selectors and endpoints first. Also check the namespace spelling, the `fallthrough` setting and the `pods` mode.

Step 7: if the answers are still unclear, capture packets. Packet captures are slower to read than logs, so save them for the cases where the first six steps leave you guessing. Run `tcpdump -ni any port 53` on the node or in the pod's network namespace. Look for unanswered queries, retransmits at 5 s, and truncated UDP responses with the TC bit set. Those fall back to TCP, and blocked TCP/53 breaks large responses.

Step 8: measure the timing. A slow answer and a wrong answer look different, so measure before you guess. Use `dig +stats`, `time getent hosts` and `strace -T` on the client to find the slow query. The CoreDNS request duration histogram shows the same thing from the server side.

Step 9: compare the search path. Put simply, the search list is tried in order, so a name can resolve under the wrong suffix first. Run `dig name.`, with the trailing dot, which is absolute. Then run `dig name`, which uses the search list. Count the NXDOMAINs in each case.

Step 10: last, check conntrack. Run `conntrack -S` and `conntrack -L -p udp --dport 53 | wc -l`, and look at the `insert_failed` counters. Also note the kernel version.

The table matches common symptoms to their likely causes and fixes. Match the symptom first, then read the cause column before you change anything. If two rows seem to fit, follow the step order in section 7 and let the first failing check decide.

| Symptom | Likely cause | Fix |
|---|---|---|
| CoreDNS CrashLoop "Loop detected" | Upstream is itself/127.0.0.53 | Kubelet `resolvConf` to real upstream file; `forward . 10.x.x.x` |
| `SERVFAIL` for external names | Upstream unreachable, firewall, forward misconfigured | Test from CoreDNS pod; fix routes/SG; add secondary upstream |
| `NXDOMAIN` for existing Service | Wrong namespace/search, headless with no ready pods, label mismatch | FQDN, endpoints |
| Random 5 s delays | UDP conntrack race | NodeLocal DNS, `single-request-reopen`, TCP |
| High NXDOMAIN rate and load | ndots:5 + external names | FQDNs with trailing dot, lower ndots, autopath, node-local |
| Names don't resolve for hostNetwork pods | `dnsPolicy: ClusterFirst` ignored for hostNetwork | Use `ClusterFirstWithHostNet` |
| Intermittent failures during CoreDNS rollout | No lameduck/PDB, single replica | `lameduck`, PDB, ≥3 replicas |
| External resolution works, cluster names fail | `kubernetes` plugin API access (RBAC), CoreDNS cache of API, wrong cluster domain | CoreDNS logs, ClusterRole, `clusterDomain` consistency (kubelet vs Corefile) |
| Large responses fail | Blocked TCP/53, EDNS issues | Allow TCP, check MTU |

### 9. Common mistakes

These mistakes come up again and again, so check your own cluster against them.

- Assuming `Default` is the default `dnsPolicy`, which it is not.
- Forgetting `ClusterFirstWithHostNet` for pods that use host networking.
- Leaving `ndots:5` on workloads that make many external calls, then wondering why CoreDNS is saturated.
- Running two CoreDNS replicas for a 2,000-node cluster, with no PDB or lameduck and CPU-throttled pods.
- Pointing the CoreDNS upstream at the systemd-resolved stub, which causes a loop. Put simply, the question is handed to a resolver that hands it back, so it circles forever.

Each item in the first group looks harmless in a manifest, and each one shows up later as a slow or failing lookup.

The second group is just as easy to fall into.

- Blocking TCP/53, or large EDNS packets, at firewalls.
- Assuming a low TTL will help JVM or gRPC clients that cache indefinitely.
- Gating worker readiness on peer discovery without `publishNotReadyAddresses`.
- Forgetting to allow DNS egress in default-deny NetworkPolicies.
- Making Corefile changes by hand in production, where they are lost on upgrade. Using Pod DNS A records, such as `10-0-0-1.ns.pod...`, as a workload's identity is a mistake too.

Compare your manifests with this list before the next rollout. Each item is cheap to check in a pull request and expensive to discover during an outage.

### 10. Interview angles

These questions test whether you can explain the mechanism, not just name a setting. A strong answer walks the path in order, from the pod's resolver to the answer that comes back. Name the search list, the ndots setting and the CoreDNS plugin that answers, and say which one you would check first. Interviewers mostly listen for that order of reasoning.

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

- For a standard `ClusterIP` Service, such as `vllm` in namespace `serving`, the A and AAAA record `vllm.serving.svc.cluster.local.` resolves to the single virtual `ClusterIP`, for example `10.96.45.12`. Each named port also gets an SRV record. `_http._tcp.vllm.serving.svc.cluster.local.` points to `0 100 80 vllm.serving.svc.cluster.local.`.
- For a headless Service, with `clusterIP: None`, such as `trainer` in namespace `ml`, the name `trainer.ml.svc.cluster.local.` returns the IP addresses of all ready backing pods. If `publishNotReadyAddresses: true` is set, it returns all pods instead. When pods belong to a StatefulSet with `serviceName: trainer`, or set `hostname` and `subdomain: trainer`, each pod also gets its own record. `trainer-0.trainer.ml.svc.cluster.local.` resolves to the exact IP of `trainer-0`.
</details>

<details>
<summary>2. Compare the four `dnsPolicy` values on a Pod spec (`ClusterFirst`, `Default`, `ClusterFirstWithHostNet`, `None`).</summary>

1. `ClusterFirst` is the default when `hostNetwork` is false. Queries go to `kube-dns` or NodeLocal DNSCache with the cluster search domains, `<ns>.svc.cluster.local`, `svc.cluster.local` and `cluster.local`. External queries are forwarded upstream by CoreDNS.
2. `Default` is not the default Kubernetes policy. The pod inherits `/etc/resolv.conf` straight from the worker node, so it cannot resolve `.cluster.local` Service names unless the node itself uses CoreDNS.
3. `ClusterFirstWithHostNet` is required for pods with `hostNetwork: true` that still need to resolve `.cluster.local` Service names. Without it, `ClusterFirst` falls back to `Default` node DNS when `hostNetwork` is set.
4. `None` ignores the generated DNS settings. It builds `/etc/resolv.conf` only from `spec.dnsConfig`, using `nameservers`, `searches` and `options`.
</details>

<details>
<summary>3. Why does a single lookup of `api.huggingface.co` inside a Pod in namespace `ml` generate 8 DNS queries by default (Networking and Kubernetes, chapter 5, and Production Kubernetes, chapter 6)?</summary>

By default, `/etc/resolv.conf` has `options ndots:5` and `search ml.svc.cluster.local svc.cluster.local cluster.local`. The name `api.huggingface.co` has only 2 dots, which is fewer than 5. So the C library resolver does not try it as an absolute name first. Instead, it appends each search domain in turn, and it sends an `A` query and an `AAAA` query at every step:
1. `A` and `AAAA` for `api.huggingface.co.ml.svc.cluster.local.` return `NXDOMAIN` (2 queries).
2. `A` and `AAAA` for `api.huggingface.co.svc.cluster.local.` return `NXDOMAIN` (2 queries).
3. `A` and `AAAA` for `api.huggingface.co.cluster.local.` return `NXDOMAIN` (2 queries).
4. Finally, `A` and `AAAA` for `api.huggingface.co.` return `NOERROR` (2 queries).

That makes 8 DNS queries in total, 6 of them wasted `NXDOMAIN` responses, for one external hostname lookup.
</details>

<details>
<summary>4. What are the four best ways to eliminate `ndots:5` query amplification on GPU workloads that make heavy external S3/GCS/HuggingFace API calls?</summary>

1. Put a trailing dot on external FQDNs in your configuration, such as `api.huggingface.co.` or `s3.us-east-1.amazonaws.com.`. The trailing dot marks an absolute root name, so the search list is skipped whatever `ndots` says.
2. Set `ndots: "2"` in `spec.dnsConfig.options`. A name with 2 or more dots, such as `api.huggingface.co`, is queried as an absolute name first. Zero-dot and one-dot in-cluster names, such as `vllm` and `vllm.serving`, still go through the search domains.
3. Deploy NodeLocal DNSCache at `169.254.20.10`. It caches NXDOMAIN responses in RAM on each node, so repeated search lookups never leave the node.
4. Use cross-namespace Service names with at least `.svc.cluster.local.` in hot paths.
</details>

<details>
<summary>5. In CoreDNS's `Corefile`, does changing the text order of plugins inside a server block change the order in which plugins execute?</summary>

No. You can rely on this: the execution order of plugins in a server block is compiled into the CoreDNS binary through `plugin.cfg`. For example, `errors` and `log` wrap the chain, `rewrite` runs before `hosts`, `hosts` runs before `kubernetes`, `cache` wraps `kubernetes` and `forward`, and `forward` runs near the end when `kubernetes` does not match or falls through. Writing the stanzas in a different order inside `.:53 { ... }` changes nothing.
</details>

<details>
<summary>6. What do `health { lameduck 5s }` and `ready` do in the CoreDNS `Corefile`?</summary>

- `ready` serves HTTP on `:8181/ready`, and the `readinessProbe` uses it. It returns `200 OK` only after every plugin has finished starting up. That includes the initial list and watch sync of Services and `EndpointSlices` in the `kubernetes` plugin.
- `health { lameduck 5s }` serves HTTP on `:8080/health`, and the `livenessProbe` and graceful shutdown use it. When CoreDNS gets `SIGTERM` during a rollout or a node drain, `lameduck 5s` keeps the DNS listener open for 5 seconds while readiness already reports unhealthy. That gives kube-proxy and NodeLocal DNSCache time to remove the pod's IP from the `EndpointSlices` before it stops answering.
</details>

<details>
<summary>7. What causes CoreDNS Pods to crash-loop with `plugin/loop: Loop ... detected for zone "."`, and how do you fix it?</summary>

The `loop` plugin sends a random probe query, `<rand1>.<rand2>.zone`, to itself at startup. If that probe comes back to the same process through `forward . /etc/resolv.conf`, CoreDNS logs `Loop detected` and exits with a fatal error. That stops an endless packet storm. You see this on Linux nodes such as Ubuntu with systemd-resolved, where the host's `/etc/resolv.conf` lists `nameserver 127.0.0.53` or `127.0.0.1`. The CoreDNS pod inherits that file, so `127.0.0.53` inside its network namespace points back at CoreDNS itself.

The fix is either to set `resolvConf: /run/systemd/resolve/resolv.conf` in `KubeletConfiguration`, so pods inherit the real upstream servers instead of the local stub, or to put explicit upstream IPs on the `forward` line, such as `forward . 10.0.0.2`.
</details>

<details>
<summary>8. Explain the root cause of the classic Kubernetes \"5-Second DNS Timeout\" (`conntrack` UDP race) and why it happens with `glibc`.</summary>

When a Linux container calls `getaddrinfo("api.example.com")`, glibc sends the `A` (IPv4) and `AAAA` (IPv6) UDP queries in parallel, over the same UDP socket with the same source IP and port, to `10.96.0.10:53`, the kube-dns ClusterIP. In iptables mode without NodeLocal DNSCache, the race goes like this:
1. Both packets reach netfilter on the node before any `conntrack` entry exists.
2. Both packets go through the `KUBE-SVC-*` chains. Each may be DNATed to a different CoreDNS pod, so packet 1 might go to `CoreDNS-A` and packet 2 to `CoreDNS-B`.
3. When both try to insert their 5-tuple into the `nf_conntrack` hash table, the second packet loses the race (`insert_failed`), and the kernel silently drops it.
4. The client waits the full 5-second default `resolv.conf` timeout before it retries.
</details>

<details>
<summary>9. How does `NodeLocal DNSCache` (`169.254.20.10`) solve both CoreDNS scale bottlenecks and the 5-second UDP `conntrack` race?</summary>

NodeLocal DNSCache runs as a `DaemonSet` on every node. It binds a small caching CoreDNS instance to a link-local dummy interface at `169.254.20.10`, and to the kube-dns ClusterIP `10.96.0.10` on that node. You can see it solve the race in two ways:
1. It bypasses DNAT and conntrack. `iptables -t raw` NOTRACK rules cover UDP and TCP port 53 traffic to `169.254.20.10` and `10.96.0.10`. Pod-to-cache packets never enter conntrack or go through kube-proxy DNAT. That removes the UDP race and saves tens of thousands of conntrack table entries.
2. It upgrades cache misses to TCP. When a query misses the local RAM cache, which covers both positive and NXDOMAIN answers, the query goes to the central kube-dns Service over multiplexed TCP, `prefer_tcp`, instead of lossy UDP.
</details>

<details>
<summary>10. What does `options single-request-reopen` in `dnsConfig` do when `NodeLocal DNSCache` is not installed?</summary>

`single-request` tells glibc to send the `A` query and wait for its response before it sends the `AAAA` query, so the two queries never race. `single-request-reopen` uses different sockets, with different source ports, for the `A` and `AAAA` queries. It also reopens a new socket when a timeout occurs. Each packet then gets its own 5-tuple in conntrack, so neither one is dropped.
</details>

<details>
<summary>11. How does the `Cluster Proportional Autoscaler` (`CPA`) scale CoreDNS (Production Kubernetes, chapter 6), and why is it paired with HPA or a minimum floor?</summary>

Unlike a standard HPA, which reacts after CPU spikes, the `cluster-proportional-autoscaler` watches the number of schedulable nodes and CPU cores. It adjusts `coredns` `spec.replicas` ahead of time, using a linear or step-ladder formula. For example, `coresPerReplica: 256`, `nodesPerReplica: 16` and `min: 3`. Suppose a cluster grows from 50 to 1,000 GPU nodes for a training run. The autoscaler then brings CoreDNS up to 63 or more replicas before the training pods launch.
</details>

<details>
<summary>12. How do you configure Split-Horizon DNS (a Stub Domain for `corp.internal`) and an in-cluster hostname alias (`rewrite` vs. `hosts`) in CoreDNS?</summary>

- For a stub domain, you add a separate server block above `.:53` that forwards `corp.internal` to the internal corporate DNS at `10.1.0.53`:
  ```text
  corp.internal:53 {
      errors
      cache 30
      forward . 10.1.0.53 10.1.0.54
  }
  ```
- For a CNAME-style alias to an in-cluster Service, use `rewrite`. The line `rewrite name exact weights.internal.local minio.storage.svc.cluster.local` changes the query name before the `kubernetes` plugin sees it, so the target Service's A record is returned directly.
- For a static IP mapping, use `hosts`: `hosts { 10.20.0.15 nfs-filer.lab.local; fallthrough }`. Always include `fallthrough`, so that queries that do not match continue to `kubernetes` or `forward`.
</details>

<details>
<summary>13. Why does a multi-node PyTorch `torchrun` job using a `StatefulSet` + Headless Service deadlock during startup if `readinessProbe` is configured and `publishNotReadyAddresses` is `false`?</summary>

Worker ranks resolve `trainer-0.trainer` while they start. With `torchrun --rdzv_backend=c10d --rdzv_endpoint=trainer-0.trainer.ml.svc.cluster.local:29500`, the rendezvous only finishes when all worker ranks connect to its port. But `trainer-0` does not finish initializing, and so does not pass its `readinessProbe`, until those connections arrive. By default, `publishNotReadyAddresses` is `false`. CoreDNS then does not publish the A record for `trainer-0.trainer.ml.svc.cluster.local` until `trainer-0` is Ready. Workers get NXDOMAIN, `trainer-0` never receives connections, and the job deadlocks. If you set `publishNotReadyAddresses: true` on the Headless Service publishes each pod's DNS record as soon as the pod has an IP, whatever its readiness.
</details>

<details>
<summary>14. How can CoreDNS Negative Caching (`NXDOMAIN` caching) delay distributed training startup by 30 seconds, and how should worker startup scripts handle it?</summary>

When worker `trainer-7` starts 500 milliseconds before `trainer-0` has its Pod IP, `trainer-7` queries `trainer-0.trainer.ml.svc.cluster.local.` and gets `NXDOMAIN`. The CoreDNS `cache` plugin and NodeLocal DNSCache cache negative responses for up to the SOA minimum TTL, which defaults to 30 seconds. You can change that with `cache { denial <size> <ttl> }`, for example `denial 9984 5`. Even if `trainer-0` starts 1 second later, cached resolvers can keep returning `NXDOMAIN` for 5 to 30 seconds. So you should do two things:
1. Lower the negative cache TTL in NodeLocal DNSCache or CoreDNS, for example `denial 9984 5`, for batch clusters.
2. Make the rendezvous loops retry DNS with backoff for at least 60 to 120 seconds, the `rdzv_timeout`, instead of crashing on the first `gaierror` (`EAI_NONAME`).
</details>

<details>
<summary>15. Why do Java (JVM) and long-lived Python/gRPC clients sometimes continue sending traffic to dead Pod IPs after a Headless Service endpoint changes?</summary>

DNS has no push mechanism that tells a client its cached address is stale. The JVM historically caches successful lookups forever when a SecurityManager is set, or for 30 seconds without one. Set `networkaddress.cache.ttl=5` and `networkaddress.cache.negative.ttl=0` to change that. Python clients such as `urllib3`, `requests` and `aiohttp` behave differently. Their HTTP connection pools keep an established TCP socket open through keep-alive, and they never query DNS again while the socket stays open. gRPC's `dns:///` resolver enforces a minimum 30-second re-resolution interval, unless a connection failure triggers a reconnect.
</details>

<details>
<summary>16. Why must every namespace with a `default-deny-egress` `NetworkPolicy` include an explicit DNS egress allow rule, and why must it allow BOTH UDP and TCP port 53?</summary>

Once an egress `NetworkPolicy` selects a pod, all outbound traffic that is not explicitly allowed is blocked. That includes DNS queries to kube-dns at `10.96.0.10` and to NodeLocal DNSCache at `169.254.20.10`. So each egress policy has to allow both UDP port 53 and TCP port 53 to `kube-system` (`k8s-app: kube-dns`) and to `169.254.20.10/32`. If you allow UDP/53 but block TCP/53, small lookups still work. A large response, such as a headless Service with 30 or more pod IPs, or a large `SRV` response over 512 bytes or the EDNS0 MTU, sets the UDP truncated (`TC`) bit and falls back to TCP/53. That lookup then hangs silently and times out.
</details>

<details>
<summary>17. In the CoreDNS `kubernetes` plugin, what is the difference between `pods disabled`, `pods insecure`, and `pods verified`?</summary>

This setting controls whether CoreDNS answers Pod-IP A queries, such as `10-244-3-17.<namespace>.pod.cluster.local.`.
- `pods disabled` means CoreDNS does not answer `.pod.cluster.local` queries at all. It is the most common choice when you only need Service and headless discovery.
- `pods insecure` is the kubeadm default. It builds `10-244-3-17.<ns>.pod.cluster.local.` as `10.244.3.17` by parsing the dashed IP. It never checks the API server to see whether that pod exists in `<ns>`.
- `pods verified` checks the pod informer cache before it returns `A 10.244.3.17`. CoreDNS must then watch every Pod object in the cluster, which significantly raises its memory use and API watch traffic on 5,000-node clusters.
</details>

<details>
<summary>18. What does the `fallthrough` directive do inside the `kubernetes` or `hosts` plugin in a `Corefile`?</summary>

A plugin that is authoritative for a zone, such as `kubernetes cluster.local in-addr.arpa ip6.arpa` or `hosts`, normally returns `NXDOMAIN` right away when it does not find a record. The `fallthrough` directive changes that. With `fallthrough [zones...]`, such as `fallthrough in-addr.arpa ip6.arpa` in `kubernetes`, or a bare `fallthrough` in `hosts`, a miss passes to the next plugin, `kubernetes` or `forward`, instead of returning `NXDOMAIN`. In other words, it tells CoreDNS: if this plugin does not find a match in these zones, let the next plugin try.
</details>

<details>
<summary>19. Which Prometheus metrics on `:9153/metrics` indicate CoreDNS trouble, and what should you alert on?</summary>

1. `coredns_dns_responses_total{rcode="SERVFAIL"}` is the rate of server failures, from an unreachable upstream, a timeout or a plugin error. Alert when the SERVFAIL ratio goes above 1%.
2. `coredns_dns_responses_total{rcode="NXDOMAIN"}` spikes point to `ndots:5` amplification, or to clients that keep polling names that do not exist.
3. `coredns_dns_request_duration_seconds_bucket` shows latency. Alert when p99 latency goes above 50 to 100 ms.
4. `coredns_forward_healthcheck_failures_total` counts upstream DNS servers that fail their health checks.
5. `coredns_panics_total` must stay at 0. Also watch `container_cpu_cfs_throttled_periods_total` on the `coredns` pods, and never set a tight `limits.cpu` on CoreDNS.
</details>

<details>
<summary>20. Walk through how to isolate whether a Pod's DNS failure is caused by (a) Pod `/etc/resolv.conf`, (b) `kube-proxy` `ClusterIP` routing, (c) a specific CoreDNS Pod, or (d) the upstream DNS resolver.</summary>

You start from a `netshoot` or `dnsutils` debug container in the affected namespace.
1. Check `/etc/resolv.conf` for `nameserver`, `search` and `options`, with `cat /etc/resolv.conf`.
2. Query a specific CoreDNS pod IP directly, which skips the kube-proxy ClusterIP `10.96.0.10` and `trafficDistribution`: `dig @<coredns-pod-ip> kubernetes.default.svc.cluster.local`. If the pod IP answers but `@10.96.0.10` fails or times out, the fault is in kube-proxy, the CNI or a NetworkPolicy, not in CoreDNS.
3. Query an in-cluster name and an external name against the same pod IP. If `kubernetes.default.svc.cluster.local` succeeds but `example.com` returns `SERVFAIL` or times out, the fault is in `forward` upstream reachability. Test it with `dig @<upstream-ip> example.com` from the node.
</details>

## 5.12 Ingress, load balancers and the Gateway API

### 1. Layers of load balancing

![Layers of load balancing in Kubernetes](/img/linux-prelims/75a-k8s-lb-layers.jpg)

*Figure: How a request travels from cloud LB through ingress, Service and kube-proxy to a pod.*

A request passes through several layers before it reaches your model. Each layer makes a different kind of decision, so knowing which layer acted tells you where to look. The diagram shows that path.

Notice that the 5% canary branch leaves the gateway for a separate Service, model-v2. Think of the edge as a building's security desk. The outer door only checks that someone is entering. The reception desk reads the name on the visitor's badge and sends them to the right office.

L4 (TCP/UDP) balancing spreads connections without looking at the protocol. Services covered in 5.10, `type: LoadBalancer`, cloud NLBs, MetalLB and IPVS all work this way. It is fast and protocol-agnostic. However, it cannot route by URL or retry a single request, and long-lived connections stick.

Here is a worked example. A client opens one connection to the stable IP and sends three chat requests over it. An L4 balancer picks a backend once, for the whole connection, so all three requests land on the same pod. An L7 gateway reads each request separately, so it can send each one to whichever backend is best. That difference is why uneven load shows up so often with HTTP/2 and gRPC.

L7 (HTTP and gRPC) balancing terminates the protocol and makes a decision for each request. It can route by host, path or header, retry, set timeouts, apply circuit breaking, rate limit, authenticate and rewrite. It can even balance individual requests over HTTP/2. Put simply, an L7 gateway is the part that reads the request, and most of the useful routing features live there.

A typical stack has three parts. An external L4 load balancer gives you one stable IP. Behind it sits an L7 gateway Deployment or DaemonSet, which forwards to Services and then to pods. Cloud L7 load balancers, such as ALB or the GCP HTTP(S) LB, can skip the node hops by routing straight to pods with NEG/IP targets. Put simply, a request in that layout makes fewer stops, and each stop removed is one less place for delay or failure to hide.

When traffic goes wrong, decide first whether the L4 layer or the L7 layer made the decision. Think of it as checking a building from the lobby upward. If the lobby door is locked, nothing upstairs matters.

### 2. Ingress

Suppose one hostname has to reach a chat model while a second hostname reaches a different service. Something must read each request's host and path, then pick the right backend. In Kubernetes, that job belongs to an Ingress.

An **Ingress** declares L7 routing rules, and its API group and version is `networking.k8s.io/v1`. An **Ingress controller** does the actual work. It is a separate deployment that you install. The controller watches Ingress objects and configures a proxy from them. Kubernetes ships no controller by default. `IngressClass` selects which controller handles an Ingress, through `spec.ingressClassName`. Think of an Ingress as a list of instructions pinned to a board. The board does nothing by itself. The controller is the staff member who reads the board and acts on it.

Read the example below as a whole. The annotations tune timeouts, body size and rate limits, and the `tls` block points at a Secret that cert-manager creates and renews. The first half of the manifest is routing. The annotations are tuning, and each one is specific to ingress-nginx, so another controller may not understand it.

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

Walk through the two `paths` entries. A request for `llm.example.com/v1/chat/completions` matches the first prefix, so it goes to `vllm`. A request for `llm.example.com/v1/embeddings` matches the second, so it goes to `embeddings`.

Ingress itself covers virtual hosting by `Host`, path routing with `Exact` and `Prefix` matches, and TLS termination through Secrets that hold `tls.crt` and `tls.key`. It also has a default backend. Everything else, such as rewrites, redirects, auth, rate limits, timeouts, canary, CORS and WAF, is a controller-specific annotation. Annotations are not portable and carry no types. Put simply, an annotation is a string that the controller may or may not read. A typo in one fails quietly, and nothing tells you that the timeout you wrote never took effect. That is the main reason the Gateway API exists. The Ingress API is frozen, so it gets no new features.

Four operational details of Ingress routing matter in practice. *Kubernetes: Up and Running*, Chapter 8, and *Networking and Kubernetes*, Chapters 5 & 6, both describe them.

The first detail is that paths reach the backend unmodified by default. Suppose a client requests `bandicoot.example.com/a/` and that matches the Ingress path rule `path: /a`. The proxy forwards the request with the `/a/` path intact, as `GET /a/ HTTP/1.1`. If the backend expects requests at `/` instead of `/a/`, it returns `404 Not Found`. The fix is path rewriting, set with an Ingress controller annotation such as `nginx.ingress.kubernetes.io/rewrite-target` or a Gateway API `URLRewrite` filter. Put simply, the proxy passes the address on as written, so the backend has to recognize that address or the proxy has to change it first.

The second detail is precedence between path rules. Suppose an Ingress or `HTTPRoute` has a `Prefix` rule for `/v1` and an `Exact` rule for `/v1/health`, and both match a request. The `Exact` match always wins. Among `Prefix` rules, the longest matching prefix wins, as the model in `evaluate_httproute_and_reference_grant()` in `code/part05/gateway_llm_router.py` shows. Put simply, the most specific rule wins. An exact path is the most specific match, and the longest prefix comes next.

The third detail concerns defaults. Marking an `IngressClass` with `ingressclass.kubernetes.io/is-default-class: "true"` makes it handle any Ingress that omits `spec.ingressClassName`. Setting `spec.defaultBackend` handles requests that match no `rules` host or path. Put simply, the default class is the fallback when an Ingress does not name its controller, and the default backend is the fallback when no rule matches.

The fourth detail is cloud container-native load balancing. On GKE, Network Endpoint Groups, or NEGs, let the cloud load balancer watch Pod IPs directly. On AWS EKS, the AWS Load Balancer Controller does the same when you set `alb.ingress.kubernetes.io/target-type: ip`. Traffic then runs from the cloud edge straight to Pod IPs, skipping `NodePort` and `kube-proxy` hops. Put simply, the cloud load balancer keeps a list of pod addresses and sends traffic to them directly, with no node in between. The cloud load balancer also integrates with Google Cloud Armor, Cloud CDN and IAP, or with AWS WAF.

#### The case for Ingress

Services already route traffic to pods, so why add another mechanism? Services have two important limits. The first is routing. A Service routes by destination IP and port. That is enough for a small application, but it breaks down for a large set of microservices that need smarter rules. The second is cost. In a cloud, each `LoadBalancer` Service creates its own external load balancer, such as an ELB on AWS. Running one per Service gets expensive fast.

Ingress solves both limits. Think of the two limits as two separate complaints. One is that the Service cannot read the request. The other is that every Service costs a new external balancer. It works at layer 7, the application layer, instead of layer 3 and 4. It can read the HTTP `Host` header and route on it. One entry point can then serve many applications, and the Ingress controller sorts the traffic to the right place. That also cuts the cost of bringing traffic into the platform. In a non-cloud setup, you can run one external load balancer in front of the Ingress controllers, instead of managing many NodePort Services. Think of it as one reception desk for a building with many offices, instead of one front door for each office.

Ingress does not replace Services. Put simply, Ingress is the reception desk, and a Service is still the room behind it. The Ingress controller runs inside the cluster, so clients outside it still need a NodePort or LoadBalancer Service to reach it. Ingress controllers are also strongest with HTTP. Other protocols may need a Service alongside Ingress, depending on what your controller supports. Many off-the-shelf applications and cluster add-ons expect an Ingress controller to be running. Your developers will need one as well.

#### Host-based routing with Ingress

Host-based routing is the simplest useful Ingress pattern. The next configuration sends requests with the `Host` header set to `bookhotels.com` to one service. Requests for `bookflights.com` go to another. Read the two manifests side by side. Each one names a host, and the proxy checks the Host header to choose between them. Each Ingress is a separate object, so each one can change on its own.

```
---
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
        backend:
          serviceName: hotels
          servicePort: 80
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
        backend:
          serviceName: flights
          servicePort: 80
```

This listing keeps the older field names from *Kubernetes: Up and Running*, `serviceName` and `servicePort`. Check the current Ingress reference before you copy it into a cluster.

A common follow-on is subdomain-based routing. You assign one domain name to the platform, and each application gets a subdomain. A travel platform could use `hotels.cluster1.useast.example.com` and `flights.cluster1.useast.example.com`. The same idea supports SaaS tenants, with names such as `tenantA.example.com` and `tenantB.example.com`. Subdomain-based routing is one of the best strategies available here. Think of subdomains as street addresses within one city. The city name stays the same, and each business gets its own street number.

#### Annotations and gotchas

Ingress supports other advanced features too. Think of annotations as sticky notes attached to the Ingress object. Each note is read by one controller, and two controllers may write the same idea in different words. How well each one works depends on the controller, and two controllers may implement the same feature in slightly different ways. Many of these features are set through annotations on the Ingress object. Annotations are easy to get wrong and hard to validate, and they apply to the whole object, so they can reach further than you intended. To narrow their scope, split one Ingress object into several. The controller reads them all and merges them together.

When you create more than one Ingress object, the controllers should read them all and merge them into one config. Duplicate or conflicting settings, however, have undefined behavior. Different controllers may handle the same conflict differently. Even one controller may behave differently depending on factors that are not obvious.

#### Serving TLS

Secure HTTPS is now the norm for websites. Ingress supports TLS, as do most Ingress controllers. First, you give Ingress a Secret that holds your certificate and private key, and the `tls-secret.yaml` manifest shows its shape. You can also create the Secret from the command line with `kubectl create secret tls <secret-name> --cert <certificate-pem-file> --key <private-key-pem-file>`.

The `tls-secret.yaml` manifest:

```
apiVersion: v1
kind: Secret
metadata:
creationTimestamp: null
name: tls-secret-name
type: kubernetes.io/tls
data:
tls.crt: <base64 encoded certificate>
tls.key: <base64 encoded private key>
```

Once the Secret exists, an Ingress object references it. Put simply, the Ingress points at the Secret by name, and the controller loads the certificate from that Secret. The Ingress lists each certificate together with the hostnames it should serve, as the `tls-ingress.yaml` manifest shows. If several Ingress objects name certificates for the same hostname, the behavior is undefined.

The `tls-ingress.yaml` manifest:

```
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
- backend:
serviceName: alpaca
servicePort: 8080
```

Uploading and managing TLS secrets by hand is hard, and certificates can cost a lot. Let's Encrypt helps here. It is a nonprofit that runs a free, API-driven Certificate Authority, so a cluster can fetch and install certificates automatically. Setup is tricky, but it is very simple to use once it works. The missing piece is cert-manager, an open source project created by Jetstack, a UK startup, and since onboarded to the CNCF. The cert-manager.io website and GitHub repository explain how to install it. Think of cert-manager as a renewal clerk. It watches the expiry dates, asks the certificate authority for a fresh certificate before the old one runs out, and stores the result in the same Secret.

#### Controllers

The table lists the common controllers and the proxy each one uses.

| Controller | Proxy | Notes |
|---|---|---|
| **ingress-nginx** (Kubernetes community) | NGINX | Most common; huge annotation set; snippet annotations are risky (disable `allow-snippet-annotations`); retired/limited maintenance should be checked for your timeline |
| NGINX Inc. Ingress Controller / NGINX Gateway Fabric | NGINX / NGINX Plus | Commercial option, Gateway API-based fabric |
| **Traefik** | Traefik | Dynamic config, CRDs (IngressRoute), middlewares |
| **HAProxy Ingress** | HAProxy | High performance, rich TCP features |
| **Envoy-based**: Contour, Emissary, Envoy Gateway, Istio ingress gateway, Cilium Gateway/Ingress | Envoy | xDS dynamic config, gRPC/HTTP2 first-class, good observability; foundation for Gateway API implementations and meshes |
| **Cloud**: AWS Load Balancer Controller (ALB/NLB), GKE Ingress/Gateway, AGIC (Azure) | Cloud LB | Managed, integrates with WAF/IAM; may route to pod IPs |
| **Kong, Apache APISIX, Ambassador** | Envoy/NGINX | API gateway features: plugins, auth, rate limiting, developer portals |

Read the Notes column before you pick one. It flags risky snippet annotations and maintenance status. Think of the table as a menu of kitchens. Several can serve the same dish, but each has its own recipe and its own rules about what it will cook.

You can run the controller as an autoscaled Deployment, or as a DaemonSet that uses `hostNetwork` or a NodePort with an external load balancer. Give it dedicated nodes when traffic is heavy. Put simply, a Deployment scales by adding replicas, while a DaemonSet places one copy on each chosen node. The DaemonSet fits edge nodes, because each node then has its own proxy ready to take traffic. Set resource requests, a PDB, anti-affinity, `terminationGracePeriodSeconds` and a lifecycle so the controller drains gracefully. Finally, expose metrics for Prometheus and write access logs as structured JSON to stdout.

### 3. Gateway API

![Gateway API versus Ingress](/img/linux-prelims/75b-k8s-gateway-api.jpg)

*Figure: GatewayClass, Gateway and HTTPRoute with role separation.*

The Gateway API is the successor to Ingress. Think of it as the Ingress idea split into roles, so that each team edits only its own part. It is role-oriented, expressive, portable and extensible. It covers L4 and L7 traffic, and it also covers gateways for service meshes, which the project calls GAMMA. Its HTTP features reached GA in v1. The table lists each resource and the person who usually owns it. Put simply, the GatewayClass is the template, the Gateway is the building, and the routes are the signs that point visitors to rooms inside it.

| Resource | Owner persona | Purpose |
|---|---|---|
| **GatewayClass** | Infrastructure provider | Names a controller implementation (like StorageClass/IngressClass) |
| **Gateway** | Cluster operator | A deployed listener set: addresses, ports, protocols, TLS, allowed routes (namespaces/selectors) |
| **HTTPRoute / GRPCRoute** | App developer | Hostnames, matches (path, headers, query, method), filters (redirect, rewrite, header modification, mirror, CORS/timeouts in newer releases), backendRefs with weights |
| **TLSRoute / TCPRoute / UDPRoute** | App developer | L4 routing (experimental/standard by release) |
| **ReferenceGrant** | Namespace owner | Permit cross-namespace references (route → Service in another namespace; Gateway → Secret) |
| **BackendTLSPolicy, BackendLBPolicy, policy attachment** | Operator/developer | Backend TLS, load balancing policy, timeouts (via policy attachment pattern; evolving) |

Notice that each resource has a different owner. Put simply, the operator decides where traffic enters, and the developer decides where a request goes. Neither has to edit the other's object. The infrastructure provider names the controller, the cluster operator defines the Gateway, and the app developer writes the routes. The example below shows how these pieces fit together in a canary split and a redirect.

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

Read the HTTPRoute from the top. `parentRefs` attaches the route to the Gateway. `hostnames` limits it to one name. `matches` picks the path and the header. `backendRefs` splits the traffic, and `timeouts` and `filters` apply to the matched requests.

The Gateway sits in the `edge` namespace and accepts HTTPS for `*.ai.example.com`. The `chat` route in the `serving` namespace attaches to it. It sends `/v1` traffic 95/5 between two model versions, and it adds a header to each request. It also redirects `/healthz` to HTTPS with status 301.

Compared with Ingress, the Gateway API replaces annotations with typed fields. Put simply, a reviewer can read a field and know what it does, instead of decoding a string inside an annotation. Header matches, weights, redirects, mirroring and timeouts are all fields you can read and check. Roles are separated as well. Cluster operators own Gateways, and teams own Routes under RBAC. Cross-namespace references need a ReferenceGrant, which keeps them safe. Gateways and Routes also report status conditions, `Accepted`, `ResolvedRefs` and `Programmed`, that tell you why a route is not working. The same API runs on many implementations, including Envoy Gateway, Istio, Cilium, Contour, NGINX Gateway Fabric, Traefik, Kong, and the GKE, AWS and Azure offerings.

Migration can start with a tool such as `ingress2gateway`, which converts Ingresses. Think of migration as running two doors at once. You move traffic to the new door in steps, and you close the old door only after the new one has proven itself. Run both in parallel during migration, using different IPs or hostnames. Map annotations to filters and policies, and note the features that remain implementation-specific.

The Gateway API Inference Extension adds concepts for LLM serving. An InferencePool groups a set of model-server pods, and InferenceModel and Objective objects describe the models. An endpoint picker routes requests by reading model-server metrics, such as queue depth, KV-cache utilisation, active LoRA adapters and prefix cache, instead of round-robin. This is directly relevant to LLM serving, which Part 15 covers. The project is still evolving, so verify its maturity before you rely on it. Put simply, the endpoint picker chooses the pod with the most room for the next request, rather than the next pod in a fixed order.

Before you migrate, list the annotations your Ingresses use and map each one to a filter or policy.

### 4. TLS and cert-manager

Suppose a certificate expires on a Friday night and the site goes down. Think of cert-manager as the reminder system that prevents that night from happening. cert-manager prevents that. It automates certificate issuance and renewal through custom resources. An `Issuer` or `ClusterIssuer` says where certificates come from, such as ACME and Let's Encrypt, Vault PKI, an internal CA, Venafi, or self-signed. A `Certificate` describes the certificate you want, and cert-manager stores the result in a Secret. Think of the Certificate as an order form and the Issuer as the shop. cert-manager fills in the form, collects the goods and puts them in the Secret. An annotation on an Ingress or Gateway, like `cert-manager.io/cluster-issuer`, creates the Certificate for you.

ACME gives you two ways to prove that you control a domain. HTTP-01 needs public reachability on port 80, works per host, and cannot issue wildcards. DNS-01 needs API credentials for your DNS provider. It supports wildcards and private clusters. Put simply, HTTP-01 proves control by serving a file on port 80, while DNS-01 proves control by writing a record in the domain's DNS.

Renewal starts at about 2/3 of the lifetime by default. Think of the renewal window as an early reminder before a passport expires, so you never travel with an expired document. For 90-day certificates, that means renewal 30 days before expiry.

The example uses a DNS-01 solver with `cloudDNS`. Put simply, the solver proves control of the domain through the Google Cloud DNS API.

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

The solver reads a service account key from a Secret, and the comment prefers workload identity. Put simply, a key file in a Secret must be rotated and guarded. Workload identity avoids the file altogether, which is why the comment prefers it.

To operate this, monitor `certmanager_certificate_expiration_timestamp_seconds` and alert on issuance failures. Think of the expiry metric as the fuel gauge for each certificate. A gauge that nobody reads is no gauge at all. When something fails, run `kubectl describe certificate/order/challenge` to see why. Watch public CA rate limits, and secure the issuer credentials. For private and internal domains, including mTLS between services, use an internal CA such as Vault, step-ca or the cert-manager CA issuer.

Put simply, these settings protect the connection between a visitor and the edge. The certificate proves who the server is, and the TLS version and cipher choices decide how well the traffic is protected.

At the edge, accept TLS 1.2 or newer, and prefer 1.3. Use modern cipher suites, HSTS, OCSP stapling and an HTTP-to-HTTPS redirect. Keep separate certificates for each environment, rotate secrets on a schedule, and restrict who can read TLS Secrets with RBAC. Put simply, a leaked staging key should never open production, and anyone who can read a TLS Secret can copy its private key.

You can terminate at the L4 load balancer for passthrough, or at the gateway. Put simply, termination means the proxy opens the encrypted connection and reads the request. Passthrough means the proxy forwards encrypted bytes it cannot read, so the backend must hold the certificate. End-to-end encryption to pods with mTLS in a mesh is covered in 5.28. SNI routing with TLS passthrough suits backends that must keep their own certificates.

Choose HTTP-01 or DNS-01 for each domain before creating the issuer.

### 7. Operating and debugging

When an on-call page says users see errors, start with the status code. Think of a request as a parcel on a route with several stops. The status code tells you which stop reported the problem. Each code points at a different layer of the request path. A request travels from DNS to an LB IP, through a node or load balancer, into a gateway pod, then to a Service and its endpoints, and finally to an app pod.

The table maps each status to its likely meaning and to the first thing you should check. Read the status code as a pointer to a layer, not as a diagnosis. A 502 says the backend answered badly, and it says nothing yet about why.

| Status | Meaning | Check |
|---|---|---|
| **404 from the gateway** | No matching host/path/route; default backend | Ingress/HTTPRoute `Accepted`/`ResolvedRefs`, hostname/Host header, path type, IngressClass, namespace allowed by Gateway |
| **502 Bad Gateway** | Backend reset connection / protocol mismatch / bad upstream TLS | Backend pod logs, `backend-protocol`, port, HTTP/1.1 vs HTTP/2, upstream TLS settings, pod crash during rollout |
| **503 Service Unavailable** | No healthy endpoints / overloaded / circuit breaker | EndpointSlices, readiness, outlier detection, `maxPendingRequests` |
| **504 Gateway Timeout** | Upstream took longer than timeout | Raise timeouts, check model latency/queue, LB idle timeouts, retries |
| **413 Request Entity Too Large** | Body limit | Raise size, use presigned uploads |
| **TLS handshake errors** | SNI mismatch, expired/missing cert, wrong secret namespace | `openssl s_client -connect ip:443 -servername host`, cert-manager status, Secret exists in right namespace (Ingress) / ReferenceGrant (Gateway) |
| **429** | Rate limit | Policy, client behaviour, `Retry-After` |
| **Connection resets mid-stream** | Idle/maximum duration timeouts, buffer limits, pod termination | LB idle timeout, `proxy_read_timeout`, SSE heartbeats, rolling update drain |
| **Wrong client IP** | SNAT / `externalTrafficPolicy: Cluster` / proxy protocol missing | `Local` policy, PROXY protocol, `X-Forwarded-For` handling and trusted proxies |
| **Uneven load** | HTTP/2 connection pinning, L4 balancing, sticky hash | Per-request L7 balancing, max connection age |

The commands below let you check each layer in turn, from the Ingress and Gateway objects down to the logs and the TLS certificate. Run them in the order they appear. The first ones show the objects you declared, and the later ones show what the controller built from them.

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

Run the commands from the top when you are unsure. Each one narrows the search, and the last ones confirm the certificate.

For a 504, check the timeouts and the model's latency before you change anything else. Put simply, a 504 means the gateway waited and gave up, so the question is how long the slow part takes, not whether the route exists.

### 9. Common mistakes

Most edge incidents come back to a few habits, and most of them are cheap to avoid. The first one is a default that was never chosen on purpose.

Default proxy timeouts of 60 s and default buffering kill long generations and token streams. Put simply, a default timeout was set for web pages, and a model's answer can run far longer than a web page ever does. Relying on controller-specific annotations is another trap. An annotation can silently do nothing under another controller or version, and nothing validates it. Enabling snippet annotations for untrusted tenants is a related risk.

Exposing model server ports through a NodePort or an LB, without auth and rate limiting, leaves the model open. Put simply, the model server should sit behind the gateway, and the gateway should be the only way in. Using `externalTrafficPolicy: Cluster` means you may later wonder where client IPs went. Setting `Local` with too few pods creates its own gaps.

Running one gateway replica, or running without a PDB, leaves you no graceful drain. Put simply, a single replica means any restart is a full outage for the edge. DNS TTLs that are too long also slow failover. Not allowing the gateway namespace in NetworkPolicies, or not restricting backends to gateway-only ingress, is another gap.

Ignoring certificate expiry monitoring is risky. Put simply, an expired certificate fails the whole site at once, and the alert is the only early warning you get. So are ACME rate limits, and HTTP-01 challenges behind a firewall. Assuming L7 gateways balance HTTP/2 evenly without configuration is a mistake. Round-robin is also a poor fit for LLM traffic when load- and cache-aware routing matters. Put simply, round-robin sends the next request to the next pod in line, even when that pod is busy with a long prompt. Round-robin is also a poor fit for LLM traffic when load- and cache-aware routing matters.

Retrying non-idempotent generation requests is dangerous. Running Ingress and Gateway controllers that both claim the same class or hosts causes conflicts.

Check your edge against this list before the next rollout.

### 10. Interview angles

Interviewers want the reasoning behind each answer, not a list of names. Answer by following the request through the layers.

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
<summary>1. Compare `Service type: LoadBalancer`, `Ingress`, and the `Gateway API`: what layer does each operate at, and how many external IP addresses do 20 HTTP microservices need under each?</summary>

- `Service type: LoadBalancer` works at Layer 4, for TCP and UDP. It provisions a dedicated external load balancer for each Service. Exposing 20 microservices that way creates 20 separate cloud load balancers and 20 billable public IPs, and it offers no URL path or header routing.
- `Ingress` works at Layer 7, for HTTP and HTTPS. One shared reverse proxy, such as `ingress-nginx`, Envoy or ALB, sits behind a single external IP. It routes to all 20 internal `ClusterIP` Services by `Host` header and URL path. Advanced features depend on controller annotations, which are not portable.
- The `Gateway API` works at Layer 4 and Layer 7, covering HTTP, gRPC, TLS, TCP and UDP. It is a role-oriented, strongly typed successor to `Ingress`, built from `GatewayClass`, `Gateway`, `HTTPRoute`, `GRPCRoute` and `ReferenceGrant`. It can share one or more managed Gateway listeners across teams without untyped annotations.
</details>

<details>
<summary>2. In *Kubernetes: Up and Running* Chapter 8, what happens if you create an `Ingress` object in a cluster that has no Ingress controller installed?</summary>

Nothing happens. A `Deployment` or `ReplicaSet` has its controller built into `kube-controller-manager`, but Kubernetes does not include a built-in Ingress controller. `kube-apiserver` stores the `Ingress` YAML in `etcd`, and `kubectl get ingress` shows an empty `ADDRESS` column forever. No traffic is routed until you install an Ingress controller that matches `spec.ingressClassName`, such as `ingress-nginx`, Contour, Cilium, Traefik or a cloud controller.
</details>

<details>
<summary>3. In Kubernetes: Up and Running, Chapter 8, if an Ingress rule matches `host: bandicoot.example.com` and `path: /a` (`pathType: Prefix`) and forwards to Service `bandicoot:8080`, what URL path does the `bandicoot` container receive?</summary>

By default, Ingress does not strip or rewrite the matched path prefix. A client request for `http://bandicoot.example.com/a/status` reaches the `bandicoot` container as `GET /a/status HTTP/1.1`. If the application listens at `/status` instead of `/a/status`, it returns `404 Not Found`. Path rewriting fixes that, through an annotation such as `nginx.ingress.kubernetes.io/rewrite-target` or a Gateway API `URLRewrite` `ReplacePrefixMatch` filter.
</details>

<details>
<summary>4. In Networking and Kubernetes, Chapter 5, if an `Ingress` or `HTTPRoute` contains both a `Prefix` rule for `/v1` and an `Exact` rule for `/v1/models`, which rule wins for a request to `/v1/models`?</summary>

The `Exact` rule always takes precedence over `Prefix` rules, whatever order the rules appear in the YAML file. When several `Prefix` rules match, such as `/v1` and `/v1/chat`, the longest matching prefix wins. In that case, `/v1/chat` wins.
</details>

<details>
<summary>5. In *Production Kubernetes* Chapter 6, what is the \"Multi-Team Hostname Collision\" problem with standard `Ingress`, and how do Contour's `HTTPProxy` and the Gateway API solve it?</summary>

With standard `Ingress`, any developer who can create an `Ingress` in their own namespace, such as `team-b`, can declare `host: chat.ai.example.com`. They can do that accidentally or maliciously, and it hijacks or corrupts production routes that `team-a` owns.
- Contour's `HTTPProxy` handles this with root `HTTPProxy` inclusion, set through `includes`. Only a locked-down admin namespace can define top-level virtual hosts, such as `fqdn: chat.ai.example.com`. That namespace delegates path prefixes, such as `/v1/embeddings`, to child `HTTPProxy` objects in `team-b`'s namespace. Production Kubernetes, Chapter 6, describes this pattern.
- The Gateway API separates the `Gateway`, owned by cluster operators in the `edge` namespace, from the `HTTPRoute`s owned by application teams. The `Gateway` defines the allowed `hostname: "*.ai.example.com"` and the `allowedRoutes` namespace selector.
</details>

<details>
<summary>6. Why does Production Kubernetes, Chapter 6, recommend running high-throughput Ingress/Gateway proxies on dedicated edge nodes with `hostNetwork: true` and `dnsPolicy: ClusterFirstWithHostNet`?</summary>

It recommends three settings that you use together.
1. Dedicated edge nodes, labeled and tainted, run the proxy as a `DaemonSet`. This isolates proxy CPU, NIC bandwidth, file descriptors and `conntrack` tables from noisy application and training pods. It also gives external hardware load balancers or BGP routers a small, fixed set of edge node IPs.
2. `hostNetwork: true` binds the proxy directly to host ports `80` and `443` in the root network namespace. That bypasses the `NodePort` `iptables`/`IPVS` DNAT overhead and preserves client source IPs.
3. `dnsPolicy: ClusterFirstWithHostNet` is needed because `hostNetwork: true` otherwise makes Kubernetes default to the host's external `/etc/resolv.conf`. That breaks resolution of in-cluster `*.svc.cluster.local` backend names. This policy restores CoreDNS resolution for the host-networked proxy.
</details>

<details>
<summary>7. What are the four core resource kinds in the Gateway API (`gateway.networking.k8s.io/v1`) and which persona manages each?</summary>

1. `GatewayClass`, owned by the infrastructure provider, defines the controller implementation class. Examples include `gateway.envoyproxy.io/gatewayclass-controller`, `io.cilium/gateway-controller` and `gke-l7-global-external-managed`.
2. `Gateway`, owned by the cluster or platform operator, declares the load-balancing entry point. It holds listeners, ports such as `443`, protocols such as `HTTPS`, TLS certificates, and the namespaces allowed to attach routes through `allowedRoutes`.
3. `HTTPRoute`, `GRPCRoute` and `TLSRoute`, owned by application or ML developers, attach to a parent `Gateway` through `parentRefs`. They define hostnames, path and header matches, filters, timeouts and weighted `backendRefs`.
4. `ReferenceGrant`, owned by the target namespace owner, explicitly authorizes cross-namespace references. For example, it can allow an `HTTPRoute` in `edge` to route to a `Service` in `serving`, or a `Gateway` in `edge` to read a TLS `Secret` in `security`.
</details>

<details>
<summary>8. If an `HTTPRoute` in namespace `serving` tries to attach to a `Gateway` in namespace `edge` (or reference a `Service` in namespace `ops`) and traffic is not flowing, what `status` conditions on the `HTTPRoute` tell you why?</summary>

Run `kubectl describe httproute <name> -n serving` and inspect `status.parents[].conditions`. Two conditions can explain the problem you see.
- `Accepted: False`, with `Reason: NotAllowedByListeners` or `NoMatchingListenerHostname`, means the `Gateway` in `edge` does not allow routes from `serving` through `allowedRoutes.namespaces`. It can also mean the route's `hostnames` do not match the listener's hostname wildcard.
- `ResolvedRefs: False`, with `Reason: RefNotPermitted` or `BackendNotFound`, means the `HTTPRoute` references a `Service` in another namespace, `ops`, and there is no `ReferenceGrant` in `ops` that permits `HTTPRoute`s from `serving` to target it.
</details>

<details>
<summary>9. Why should `allow-snippet-annotations` be disabled on `ingress-nginx` in multi-tenant clusters?</summary>

`nginx.ingress.kubernetes.io/configuration-snippet` and `server-snippet` let any user who can create an `Ingress` inject arbitrary raw `nginx.conf` directives into the shared `ingress-nginx-controller` Pod. Those directives can include Lua code or file reads. That Pod has cluster-wide permission to read every TLS `Secret` and ServiceAccount token. Snippet injection has been the source of critical CVEs, such as `CVE-2021-25742` and `CVE-2023-5044`, which let tenants steal all cluster Secrets. Always set `allow-snippet-annotations: "false"`, or migrate to the typed Gateway API.
</details>

<details>
<summary>10. Compare `cert-manager` ACME `HTTP-01` vs. `DNS-01` challenges: when must you use `DNS-01`?</summary>

- The `HTTP-01` challenge: Let's Encrypt makes an inbound HTTP request from the public internet to `http://<your-domain>/.well-known/acme-challenge/<token>` on port 80. `cert-manager` temporarily spawns a solver Pod and an Ingress rule to answer it. The method is simple and needs no DNS API credentials. However, it fails if port 80 is blocked from the public internet, as with private or VPC-internal endpoints. It also cannot issue wildcard certificates such as `*.ai.example.com`.
- The `DNS-01` challenge: `cert-manager` uses a cloud DNS API, such as Cloud DNS, Route53 or Cloudflare, to create a temporary `_acme-challenge.<domain>` `TXT` record. It works for private or internal clusters without public inbound port 80, and it supports wildcard certificates such as `*.ai.example.com`.
</details>

<details>
<summary>11. What four gateway settings break Server-Sent Events (`SSE`) token streaming on LLM inference endpoints (`/v1/chat/completions` with `"stream": true`) if left at their defaults?</summary>

1. Response buffering, set with `proxy-buffering: "on"` in NGINX, holds generated tokens in proxy memory until the buffer fills or generation completes. The user then sees nothing for 40 seconds and receives the whole answer in one burst, instead of smooth real-time token streaming. Set `nginx.ingress.kubernetes.io/proxy-buffering: "off"`, and disable gzip compression on `text/event-stream`.
2. Short proxy read and send timeouts, with a `60s` default, cause trouble. A reasoning model such as `DeepSeek-R1` or an `o1`-style model, or a long 8,192-token generation, can take 2–10 minutes. A 60s timeout kills the connection mid-stream, which shows up as `504 Gateway Timeout` or a premature EOF. Raise `proxy-read-timeout` or `requestTimeout` to `600s`–`900s`.
3. Cloud load balancer idle timeouts, `60s` on AWS ALB and `30s` on GCP BackendService, can drop the connection even when the L7 Ingress timeout is 900s. A reasoning model that thinks for 65 seconds before its first token triggers that. Raise the outer LB idle timeout, and send periodic SSE comment heartbeats, such as `: ping\n\n`, every 15s during prefill or thinking.
4. Small request body limits, `1m` by default in NGINX, are easily exceeded by multimodal prompts with base64 images or 128k-token context windows. Those prompts can exceed 1 MB and return `413 Request Entity Too Large`. Raise `proxy-body-size` to `64m`–`100m`.
</details>

<details>
<summary>12. Why must automatic HTTP retries on `POST /v1/chat/completions` be disabled (`numRetries: 0`) at the L7 gateway?</summary>

Generating 4,000 tokens for one prompt uses tens of seconds of expensive GPU compute across 4–8 H100 GPUs. Suppose a gateway automatically retries a `POST` on a timeout or transient reset, with `retries: 3`. One slow prompt then triggers 4 concurrent 4,000-token generations. That quadruples GPU queue depth and can cause a cascading latency collapse, or retry storm, across the inference pool. Retry only fast connect failures, before any bytes are sent, using `retryOn: connect-failure`. Never retry full `POST` generation timeouts.
</details>

<details>
<summary>13. Why is naive Round-Robin load balancing suboptimal for LLM inference servers (`vLLM`, `TRT-LLM`, `SGLang`), and what does the Gateway API Inference Extension (`InferencePool`) do instead?</summary>

In LLM serving, requests differ in cost by $1,000\times$, from a 10-token prompt to a 64,000-token prompt. Pods also keep stateful GPU KV-caches, which include prefix caches of shared system prompts or RAG documents, and loaded LoRA adapters. Round-robin sends a 64k-token prompt to a pod whose GPU KV-cache is already 95% full, which triggers KV-cache preemption and recomputation. It can also send a multi-turn chat turn to a pod that does not hold the conversation's prefix in its KV-cache.

The Gateway API Inference Extension, through `InferencePool` and the Endpoint Picker, `EPP`, works differently. It scrapes real-time KV-cache utilization, waiting queue depth, active LoRA adapters and prefix-cache hashes from the `vLLM` pods. It then routes each request to the replica with the highest prefix-cache hit and the lowest queue and KV pressure.
</details>

<details>
<summary>14. Why does rate limiting for LLM APIs require both `Requests Per Minute (RPM)` and `Tokens Per Minute (TPM)` controls?</summary>

A conventional L7 API gateway, such as `limit-rps: 20`, counts every HTTP request as cost `1`. But a tenant that sends 10 requests per second with 100,000 input tokens each consumes 1,000,000 prefill tokens per second. That saturates a whole H100 cluster while staying well under a `20 RPS` request limit. An AI-aware gateway layer, such as Envoy `ext_proc`, LiteLLM, Kong AI Gateway or APISIX, inspects the prompt token count before it forwards the request. It also records completion token usage from the response stream. That enforces per-tenant Tokens Per Minute (`TPM`) and concurrent-request budgets.
</details>

<details>
<summary>15. In *Networking and Kubernetes* Chapter 6, what is GKE \"Container-Native Load Balancing\" (`NEG`s) / AWS ALB `target-type: ip`, and why is it faster than `NodePort`-based load balancing?</summary>

With traditional cloud load balancing, `target-type: instance`, the external cloud LB sends traffic to a node's `NodePort`, in the range `30000-32767`. `kube-proxy` then uses `iptables` or `IPVS` to DNAT the packet and forward it over a second network hop to the node that runs the Pod.

With GKE Network Endpoint Groups, `NEG`s, set through `cloud.google.com/neg: '{"ingress": true}'`, or with the AWS Load Balancer Controller and `alb.ingress.kubernetes.io/target-type: ip`, the cloud controller programs the cloud L7 load balancer with the actual Pod IPs from `EndpointSlice`s. Traffic then flows directly from the cloud load balancer to the target Pod IP in one hop. Client source IPs are preserved, and the `NodePort` SNAT and `kube-proxy` hops disappear.
</details>

<details>
<summary>16. Distinguish the exact meanings of HTTP `502 Bad Gateway`, `503 Service Unavailable`, and `504 Gateway Timeout` when returned by an Ingress or Gateway proxy.</summary>

- `502 Bad Gateway`: The gateway selected a backend Pod IP and connected, but it received an invalid response or a TCP `RST`. Causes include a backend process that crashed mid-request, a backend that speaks plain HTTP where the gateway expects HTTPS or HTTP/2, or a backend that closed the keep-alive socket just as the gateway sent a request.
- `503 Service Unavailable`: The gateway has zero healthy backend endpoints in the `EndpointSlice`, because every Pod failed its `readinessProbe` or the selector labels do not match. It can also mean the gateway's circuit breaker or pending-request queue limit, `maxPendingRequests`, tripped.
- `504 Gateway Timeout`: The gateway connected and sent the request to the backend Pod, but the backend did not respond within `proxy-read-timeout` or `requestTimeout`.
</details>

<details>
<summary>17. How do you perform a zero-downtime canary rollout (`95% -> 5%`) of a new model version (`vllm-llama70b-v2`) using the Gateway API?</summary>

Deploy `vllm-llama70b-v1` and `vllm-llama70b-v2` as separate `Deployment`s and `Service`s. List both in the `HTTPRoute`'s `backendRefs` with explicit `weight` values:

```yaml
backendRefs:
  - { name: vllm-llama70b-v1, port: 80, weight: 95 }
  - { name: vllm-llama70b-v2, port: 80, weight: 5 }
```

An automated progressive delivery controller, Argo Rollouts or Flagger, covered in Chapter 4.26, can adjust these weights automatically, for example `5 -> 25 -> 50 -> 100`. At each step it checks Prometheus TTFT, ITL and HTTP 5xx error rates.
</details>

<details>
<summary>18. Why can rolling updates of the Ingress/Gateway controller Pods themselves drop active streaming connections, and how do you prevent it?</summary>

External load balancers can take 5–15 seconds to notice that a proxy Pod's health check has failed. Existing LLM token streams through that Pod can take 2–5 minutes to finish. A controller upgrade can therefore drop active streams. Prevent that with two settings you place on the controller Pod.
1. A `lifecycle.preStop` hook, such as `sleep 15` or `/wait-shutdown`. The proxy then fails its LB health check and stops receiving new connections from the external LB for 15 seconds, before NGINX or Envoy begins draining.
2. `terminationGracePeriodSeconds: 600`, matching your maximum LLM streaming timeout, so NGINX worker processes or Envoy can drain existing streams cleanly before exit.
</details>

<details>
<summary>19. How do you test an `Ingress` or `Gateway` route for `https://llm.example.com/v1/models` before updating public DNS records (Kubernetes: Up and Running, Chapter 8)?</summary>

Use `curl --resolve <host>:<port>:<LB-IP>`. It overrides DNS resolution for `llm.example.com` inside `curl`, so the TCP connection, the TLS SNI `ClientHello` extension, and the HTTP `Host: llm.example.com` header all use the real hostname.

```bash
curl -vk --resolve llm.example.com:443:203.0.113.50 https://llm.example.com/v1/models
```

Running `curl -k -H "Host: llm.example.com" https://203.0.113.50/...` sets the HTTP `Host` header, but it fails TLS SNI routing. The TLS `ClientHello` lacks `servername=llm.example.com`. `--resolve` sets both SNI and `Host` correctly.
</details>

<details>
<summary>20. How do you debug a `Certificate` stuck in `Ready: False` in `cert-manager`?</summary>

Follow the `cert-manager` resource chain from top to bottom with `kubectl describe`. The chain runs from `Certificate` to `CertificateRequest`, then to `Order` for ACME, and then to `Challenge`. To list all of them, run `kubectl get certificate,certificaterequest,order,challenge -A`. Then run `kubectl describe challenge <name>` to see the exact ACME failure reason. That can be a firewall blocking Let's Encrypt's HTTP-01 probe to port 80, an Ingress class mismatch on the solver Pod, or missing Cloud DNS IAM permissions for creating the DNS-01 TXT record.
</details>

## 5.13 Pod networking under the hood: veth, bridges, routes and CNI plugins

### 1. The Kubernetes network model

![The Kubernetes network model](/img/linux-prelims/76a-k8s-network-model.jpg)

*Figure: Pod IPs, flat pod network, node-to-pod and CNI responsibilities.*

Imagine a cluster where pods run on many nodes. Any pod still needs to reach any other pod directly, with no translation step in between. The model sets four requirements to make that work. It calls this the "IP-per-pod" model.

1. Every pod gets a unique IP in a cluster-wide address space. Containers in a pod share that IP.
2. Pods can reach all other pods on any node **without NAT**. The destination sees the sender's pod IP as the source.
3. Agents on a node, such as the kubelet and system daemons, can reach all pods on that node. Pods in the host network namespace can talk to all pods without NAT.
4. Services are virtual IPs layered on top, through kube-proxy or the CNI datapath (5.10). NetworkPolicy is optional, and the CNI implements it (5.15).

The no-NAT rule is easier to see with an example. Suppose pod `10.244.1.12` on Node A calls pod `10.244.2.7` on Node B. The request carries `10.244.1.12` as its source address. Because nothing rewrites that address on the way, Pod B's logs show the real caller, and Pod B's replies go straight back to `10.244.1.12`. If a NAT step rewrote the source to the node's own IP, both of those things would change, and the caller would be hidden behind the node.

Kubernetes itself implements none of this. Kubernetes describes what should be true, and the node does the work. When the kubelet starts a pod, it asks the **container runtime** to create the pod sandbox, which is the network namespace that the pod's containers will share. The runtime then invokes a **CNI plugin** (5.8), and the plugin builds the connectivity. Something must also route pod CIDRs between nodes: the CNI, the cloud or your network fabric. Settle early which of these does that job, because if nobody does it, pods on different nodes cannot reach each other.

### 2. Building pod networking by hand

Suppose a node runs two pods and you want to see what the CNI actually builds for them. You can reproduce the setup yourself, one primitive at a time. A pod's network namespace is a separate copy of the network stack, with its own interfaces, routing table, iptables and sockets. To connect that copy to the node, the CNI creates a **veth pair**. A veth pair is a virtual Ethernet cable: packets that enter one end come out the other. One end goes inside the namespace as `eth0`, and the other stays on the host.

The script below simulates two pods on one node. A bridge joins them, and their egress uses NAT. Read it top to bottom: it creates the namespaces and the bridge, adds one veth pair per pod, then tests pod-to-pod and egress traffic.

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

Before you read the table, walk through the script once in your head. The first line builds the rooms. `ip netns add` makes two network namespaces, which are separate copies of the network stack, and `cni0` is the switch that they will share. The loop then does the same work for each pod. It creates a veth pair, plugs the host end into the bridge, names the pod end `eth0` inside the pod's namespace, and sets the pod's address and default gateway. The gateway is the bridge's own address, `10.244.1.1`, so every packet a pod sends outside its own subnet goes to the bridge first.

Follow one ping to see what happens. When `pod1` (`10.244.1.11`) pings `10.244.1.12`, the destination sits in the same /24, so `pod1` sends the frame directly. It first needs the other pod's MAC address, which it gets through ARP on the local link. The bridge then passes the frame out the other pod's veth, and no routing or NAT is involved. When `pod1` pings `8.8.8.8`, the destination is outside the subnet. The packet therefore goes to the gateway, `cni0`. The MASQUERADE rule rewrites the source address from `10.244.1.11` to the node's own address on the way out. Replies come back to the node, and the connection tracking entry sends them on to `pod1`.

This is what the simple `bridge` CNI plugin does for a single node. The table below lists each primitive and its role. Notice that the bridge handles traffic between local pods, while routing and overlay devices take over once pods on different nodes must talk.

| Primitive | Role in pod networking |
|---|---|
| **Network namespace** | Pod's isolated stack, created by the runtime, shared by all containers in the pod (the pause container holds it) |
| **veth pair** | Point-to-point link between pod namespace and host (or bridge/OVS port) |
| **Bridge (L2 switch)** | Connects all local pods' host-side veths; learns MACs (`bridge fdb`); proxy ARP/hairpin options |
| **Routing** | Per-pod /32 routes on the host to the veth (routed designs), or a node route for the pod CIDR |
| **Overlay device** (vxlan0, geneve, tunl0) | Encapsulates pod traffic between nodes over the underlay |
| **iptables/nftables/eBPF** | NAT (masquerade for egress), policy, kube-proxy Service rules |
| **IPAM** | Allocates pod IPs (host-local ranges per node, cluster-pool, cloud ENI IPs) |

#### Multi-node: how pods on different nodes talk

Each node owns a slice of the pod CIDR. The `node.spec.podCIDR` field records that slice. For example, node A might own `10.244.1.0/24` and node B `10.244.2.0/24`. Packets can cross between the two nodes in three ways, and the diagram shows all three.

1. **Overlay**, using Flannel VXLAN, Calico VXLAN or IPIP, Cilium VXLAN or Geneve, or Weave. It works on any L3 network. The cost is encapsulation overhead. VXLAN adds 50 bytes, which reduces the MTU. Encapsulation and decapsulation also take CPU, though modern NICs can offload that work. Overlays make traffic harder to see.
2. **Routed (L3, no encapsulation)**. Nodes learn pod CIDR routes in one of three ways: BGP, from Calico, Cilium BGP or kube-router; static routes; or cloud route tables. The `host-gw` option in Flannel works only when nodes share L2. This design gives the best performance and clean traceability. It does require control of the underlay, or BGP peering with ToR switches. It fits leaf-spine fabrics that run BGP to hosts, as covered in 2.15 and 2.16.
3. **VPC-native or underlay IPs**. Pods get routable IPs straight from the fabric. Examples are the AWS VPC CNI with ENI secondary IPs, GKE alias IPs, Azure CNI, and SR-IOV or macvlan on a physical NIC. There is no overlay and no NAT. The limits are NIC and IP quotas, and how far IPAM scales.

Notice what each family does to the same packet. In the overlay case, the pod packet is wrapped inside an outer packet between node addresses, and the wrapper is removed on arrival. In the routed case, the packet travels unchanged, and the route table on each node picks the next hop. In the underlay-native case, the fabric already knows the pod's address, so the node does nothing special. Each family moves the complexity to a different place: the tunnel, the routing protocol, or the cloud's IP plan.

Chapter 5.14 covers each family in detail.

James Strong and Vallery Lancey show in *Networking and Kubernetes*, chapter 6, *Kubernetes and Cloud Networking*, that subnet sizing must be planned before cluster creation. Josh Rosso and co-authors make the same point about workload routability in *Production Kubernetes*, chapter 5, *Pod Networking*. Two rules follow from this.

- **Subnet Netmask Sizing Formula, from *Networking and Kubernetes*, chapter 6, Table 6-2:** When you size a node subnet, you reserve 4 addresses for network, gateway, broadcast and cloud reserved use. The maximum number of nodes $N$ for an IPv4 prefix length $S$ is then given by this formula:
  `N = 2^(32 - S) - 4  <==>  S = 32 - ceil(log2(N + 4))`
  Take a worked example. Supporting $N = 250$ nodes requires $S = 32 - \lceil \log_2(254) \rceil = 24$. That is a `/24`, which gives 252 usable IPs. In VPC-native mode, Pods also draw IPs or `/24` alias blocks from the VPC. So size the secondary Pod CIDR, such as `10.244.0.0/14` or `/16`, for peak `nodes * maxPods`.
- **Workload Routability and Pod-to-Pod Encryption Trade-offs, from *Production Kubernetes*, chapter 5:** Making Pod IPs routable on the corporate WAN sounds convenient. It exhausts enterprise RFC 1918 address space, though, and it exposes ephemeral Pod IPs beyond the cluster boundary. Keep Pod CIDRs internal to the cluster, and expose services through LoadBalancers or Gateways (5.12). The same care applies to encryption. Before you enable CNI-level WireGuard or IPsec across all Pod traffic, check whether your underlay or service mesh already encrypts traffic. Then account for the 50–60 byte MTU reduction and the CPU overhead on high-bandwidth GPU flows.

Decide which family fits your fabric before you size the pod CIDRs.

The order matters because the family changes what the CIDR has to hold. An overlay can hide a large pod range inside a small underlay, since only node addresses cross the network. A routed design makes every pod block a route that the fabric must learn, so the block sizes show up in the routing tables. A VPC-native design takes each pod address from the cloud's subnet, so the subnet size becomes the pod limit. Sizing the CIDR before you choose the family means guessing at one of those three limits.

### 3. The CNI specification

Suppose a new node joins the cluster and stays `NotReady`, with a message that the CNI plugin is not initialized. The kubelet is running, and so is the runtime. What is missing is the piece that wires pods into the network. To know where to look, you need to understand the contract the runtime uses to call that piece.

CNI, the Container Network Interface, is a CNCF project. It is a minimal contract between a container runtime and a plugin executable. Think of the runtime as a building manager who calls in an electrician. The manager hands over a work order, which is the network config, along with a few labelled notes, which are the environment variables. The electrician does the wiring and then writes back a receipt that says what was installed. The plugin sets up the network and reports back what it built, in the same way.

The runtime reads its network config from `/etc/cni/net.d/*.conflist`. The first file in lexicographic order wins for the primary network. The example below chains three plugins in one config: calico, portmap and bandwidth.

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

Read the JSON as a pipeline. The first plugin, `calico`, creates the pod's interface and asks `calico-ipam` for an address. Its `mtu` of 1450 is the value the chapter's MTU arithmetic gives for a 1500-byte underlay with VXLAN overhead (section 5). The next two plugins, `portmap` and `bandwidth`, run after it and read what it produced. That is why the order in the list matters. Each plugin builds on the result of the one before it.

The plugin executables live in `/opt/cni/bin`. That directory holds bridge, host-local, loopback, portmap, bandwidth, tuning, macvlan, ipvlan, vlan, ptp, sbr, vrf, static, dhcp and firewall. It also holds vendor binaries: calico, cilium-cni, flannel, aws-cni, multus, sriov and rdma.

The runtime runs the plugin with environment variables and passes the network config on stdin. You can think of the environment variables as the header on the work order. They say which command to run, which sandbox to wire, and which namespace to wire it into. The table below lists those variables. You can read them as the plugin's inputs.

| Env var | Meaning |
|---|---|
| `CNI_COMMAND` | `ADD`, `DEL`, `CHECK`, `VERSION` (and `GC`/`STATUS` in newer specs) |
| `CNI_CONTAINERID` | Sandbox ID |
| `CNI_NETNS` | Path to the network namespace (`/var/run/netns/cni-...`) |
| `CNI_IFNAME` | Interface name to create (`eth0`) |
| `CNI_ARGS` | Extra args: `K8S_POD_NAMESPACE=...;K8S_POD_NAME=...;K8S_POD_INFRA_CONTAINER_ID=...` |
| `CNI_PATH` | Where to find other plugins (for IPAM delegation and chaining) |

`ADD` returns a JSON result with `interfaces`, `ips`, `routes` and `dns`. Your plugin must be idempotent. It also has to handle partial failure, and it must treat a `DEL` for state that does not exist without failing. Plugins in a `conflist` run in sequence, and each one receives the previous result as `prevResult`. The main plugin sets up connectivity first. After that, `portmap` adds hostPort DNAT, `bandwidth` applies tc shaping, `tuning` sets sysctls and `firewall` adds rules.

IPAM plugins allocate the addresses, and the main plugin calls one through `ipam.type`. The options are `host-local`, which keeps per-node ranges in `/var/lib/cni/networks/<net>/`; `dhcp`; `static`; Calico block IPAM; Whereabouts, for cluster-wide ranges on secondary networks; and Cilium CRD-based IPAM.

Start by listing the config and plugin directories with `ls /etc/cni/net.d /opt/cni/bin`. To debug a plugin, run it by hand, as shown below.

```bash
sudo CNI_COMMAND=ADD CNI_CONTAINERID=test CNI_NETNS=/var/run/netns/pod1 CNI_IFNAME=eth0 CNI_PATH=/opt/cni/bin \
  /opt/cni/bin/bridge < /tmp/bridge.conf
cat /var/lib/cni/networks/*/*          # host-local allocated IPs (file per IP containing container ID)
journalctl -u containerd -u kubelet | grep -i cni
```

The `cat` line shows the IPs that host-local has allocated, with one file per IP that holds the container ID. The `journalctl` line pulls the CNI messages from the containerd and kubelet logs.

You will meet several failures again and again. A missing or invalid config produces "cni plugin not initialized" and leaves the node NotReady. Stale IPAM allocations after crashes cause IP exhaustion, and the fix is to clean `/var/lib/cni/networks`. A CNI binary that is not executable, or that uses the wrong spec version, also fails. So do plugin timeouts under load, and conflicting configs: when two `*.conflist` files exist, the first one in sort order wins. Leftover interfaces and netns after a runtime crash round out the list. Take the IP exhaustion case as an example. A crash leaves a file behind in `/var/lib/cni`, and `host-local` still counts that address as taken. After enough crashes, the node runs out of addresses even when only a few pods are running. The pods look healthy in the list, but the allocator has no free address to give. That is why the first check is the IPAM state, and not the pod itself.

When a pod fails to start, check the config files and the IPAM state first.

### 4. Implementation families (overview)

![CNI implementation families](/img/linux-prelims/76b-k8s-cni-families.jpg)

*Figure: Overlay, routed, eBPF and cloud-native CNIs, and how to choose.*

Suppose you are building a bare-metal GPU cluster on a leaf-spine fabric that your team controls. Nobody on the team has run a CNI before, and the network team wants to know which option to choose. The table below is the starting point for that conversation.

Every CNI makes different trade-offs, and the table compares them. Read across a row to see what a plugin gives you and what it leaves to you. Flannel is the simplest option and has no policy of its own. Calico and Cilium add rich policy, and Cilium needs a modern kernel to run.

| CNI | Data plane | Cross-node | Policy | Notes |
|---|---|---|---|---|
| **Flannel** | Linux bridge/veth; VXLAN (default) / host-gw | Overlay or L2 routes | None | Simple, minimal; pair with Calico policy ("canal") if policy needed |
| **Calico** | veth + routed /32 on host; iptables or eBPF dataplane | BGP routes (no overlay), or IPIP/VXLAN/WireGuard | Rich NetworkPolicy + GlobalNetworkPolicy | Common in bare metal; BGP peers with ToRs |
| **Cilium** | eBPF (replaces kube-proxy/iptables), veth with tc/XDP programs | Native routing, VXLAN/Geneve, BGP control plane | NetworkPolicy + L7 policy, Hubble observability, ClusterMesh | Needs modern kernel; powerful, complex |
| **Weave** | Overlay (sleeve/fastdp) | VXLAN-like | NetworkPolicy | Largely unmaintained |
| **AWS VPC CNI** | ENI secondary IPs, veth, host routes | VPC native | Via Calico/Cilium or SG for pods | IP-per-pod limits by instance type |
| **GKE/Azure CNI** | Native VPC alias IPs / vnet IPs | Native | Provider policy | |
| **Multus** | Meta-plugin: attaches additional interfaces defined by NetworkAttachmentDefinition CRDs | n/a | n/a | Basis for secondary networks (RDMA, SR-IOV) |
| **kube-router, OVN-Kubernetes, Antrea, Kube-OVN** | BGP+IPVS / OVS-based | Geneve/BGP | Policy | Alternatives for specific needs (OVN-K is OpenShift default) |

The next chapter, 5.14, goes deeper on overlay and routed designs and on eBPF. Chapter 5.15 covers policy enforcement.

### 5. MTU, performance and offloads

A common surprise goes like this. Pods can ping each other, and short API calls succeed, but a large image pull or a `git clone` hangs halfway through. The cause is almost always MTU.

MTU, the maximum transmission unit, is the largest packet a link can carry. Think of it as the width of a doorway. A tunnel wraps each parcel in an extra layer of packaging, so a parcel that fits through an empty doorway may no longer fit once it is boxed. An encapsulated pod packet needs room for its outer headers. So the inner pod MTU equals the underlay MTU minus the encapsulation overhead. The overhead depends on the tunnel: VXLAN 50 bytes, Geneve about 50 or more, IPIP 20, WireGuard 60, and IPsec ESP about 50 to 70.

If you run a 1500-byte underlay, subtract the 50 bytes of VXLAN overhead and the pods get 1450 bytes. With a jumbo underlay of 9000 bytes, the same subtraction gives 8950 bytes for pods.

The arithmetic is simple, but it is easy to run backwards. You subtract the overhead from the underlay to get the pod MTU. You never add the overhead to the pod's size. A pod set to 1500 on a VXLAN network has an outer packet of 1550 bytes, and the underlay does not carry packets that large.

A mismatch does not fail loudly. It blackholes large packets, which shows up as PMTUD failures. PMTUD, Path MTU Discovery, is the normal way a sender learns the smallest MTU along a path. A router that cannot forward a packet sends back an ICMP "fragmentation needed" message, and the sender shrinks its packets. When a firewall blocks that message, the sender never learns, and it keeps sending packets that are silently dropped. Small requests still work, so the symptoms look strange: TLS handshakes hang, large HTTP responses stall, and `ping -s` shows a size threshold. Set the MTU consistently in the CNI config or Helm values. Then verify it end-to-end with `ping -M do -s <size>` across nodes (2.7). If your GPU nodes use 9000-byte frames on the data network, you configure the MTU of the secondary interfaces separately.

Overhead is the next concern. Each veth traversal adds CPU per packet, costing two extra softirq contexts. A bridge with iptables conntrack adds latency, and kernel TCP tuning matters too. eBPF host routing (`bpf.hostRouting`, or "netkit" devices) skips iptables and the upper stack, which lowers latency. Offloads matter as well: GRO, GSO and TSO on veth and NICs, UDP segmentation offload for VXLAN (`tx-udp_tnl-segmentation`), and checksum offload. For multi-queue scale, tune RPS, RFS and XPS, and set IRQ affinity.

Throughput sets expectations. Pod-to-pod traffic over VXLAN on 25 to 100 Gb/s NICs often reaches only a fraction of line rate without tuning. Routed or eBPF native routing approaches line rate for large flows. None of these match RDMA's latency and CPU efficiency, which is why GPU collectives use secondary RDMA networks.

The reason lies in the path a packet takes. On a normal TCP connection, every packet passes through the kernel's network stack on both ends, and each pass costs CPU time. RDMA hands the network card a request and lets the card move the data directly, so the CPU stays out of the loop for most of the work. The CNI path, with its veth, bridge and encapsulation steps, keeps the kernel in the middle of every packet. That is fine for web traffic and too slow for the synchronised bursts that a training step produces.

Separate control-plane traffic from bulk traffic. Keep storage and collective traffic off the CNI where possible. Set the MTU consistently before you tune anything else.

Think of the traffic on a node as a road system. Control traffic is like the ambulance lane, which must never be blocked, and bulk traffic is the freight lane, which can be busy. Mixing them on one lane means a large freight burst can delay the ambulance. Separating them keeps the critical path predictable, and it makes each network easier to measure.

### 7. Inspecting pod networking on a node

When a pod cannot reach something, work outward from the pod. Find its network namespace first. Then check the interfaces, routes and rules on each side of the veth pair, and trace the packets as they leave the node. The block below follows that order.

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

Here is how the first block reads in practice. Suppose `my-pod` cannot reach a pod on another node. The first command gives you the path of the pod's network namespace. You then run `ip -br addr` inside that namespace to check that `eth0` has the address you expect. Next you find the host side of the veth by matching the `ifindex` and `iflink` numbers. Each command answers one question: which namespace, which address, which host interface, which route, and where the packet goes next.

If you run Cilium, check its state with `cilium status`, `cilium endpoint list`, `cilium bpf endpoint list`, `hubble observe --pod ns/pod` and `cilium monitor --type drop`. If you run Calico, use `calicoctl node status` to see the BGP peers, then `calicoctl get workloadendpoint -o wide`, `ip route` to find `proto bird` routes, and the Felix logs. Find the pod's namespace before anything else, because every other command depends on it.

### 8. Troubleshooting matrix

Pod networking problems look alike from the outside, so start from the symptom you can see. Find the row that matches it, then run the check in the last column. A single symptom can have more than one cause, so the last column gives you the first check to run, not the only one. Work through the row, and if the check comes back clean, move to the next likely cause. Find the row that matches it, then run the check in the last column. The rows below cover the failures you are most likely to meet.

| Symptom | Likely cause | Check |
|---|---|---|
| Node `NotReady` "cni plugin not initialized" | CNI not installed/misconfigured | `/etc/cni/net.d`, CNI DaemonSet logs |
| Pod stuck `ContainerCreating` "failed to set up sandbox" | CNI ADD failure, IPAM exhausted, MTU/sysctl error | kubelet/containerd logs, `/var/lib/cni`, IP pool usage |
| Pod can reach node but not other pods | Overlay port blocked (UDP 4789/8472), wrong MTU, no routes between nodes, policy | `ip route`, firewall, `tcpdump` on underlay, BGP status |
| Pods on same node OK, cross-node fail | Cross-node path (routes/encap) | node routes for remote CIDR; VXLAN FDB entries; BGP |
| Pod to Internet fails | Missing masquerade/NAT, route, DNS | `iptables -t nat -L POSTROUTING`, node egress, CNI `natOutgoing` |
| Large transfers stall; small OK | MTU mismatch / PMTUD blocked | `ping -M do -s`, set CNI MTU, check ICMP frag-needed |
| Intermittent drops under load | conntrack full, softirq/CPU saturation, ring buffers | `conntrack -S`, `nstat`, `ethtool -S`, `mpstat`, IRQ balance |
| Duplicate/stale IPs | IPAM leaks after crashes | clean allocations, `calicoctl ipam check`, GC |
| Hairpin/same-pod Service fails | Bridge hairpin mode off | `bridge link` hairpin flag; CNI `hairpinMode` |
| Secondary interface missing | Multus annotation typo, NAD namespace/name, device plugin resource not allocated | `kubectl describe pod`, `k8s.v1.cni.cncf.io/network-status` annotation, Multus logs |
| NCCL falls back to TCP | RDMA device not in container, GID/MTU/topology, `NCCL_IB_DISABLE`, peermem | `NCCL_DEBUG=INFO`, `ibv_devinfo`, `ib_write_bw` in pod (Part 12) |
| Slow pod network on VXLAN | Offloads disabled, small MTU, CPU-bound encap | `ethtool -k`, `mpstat`, switch to native routing/eBPF |

Match the symptom first, and only then run the check in the last column. If a large transfer stalls while small requests work, the MTU row is the one you should test first.

Here is how the matrix works during an incident. A team reports that `pip install` hangs on a training pod, but a health check on the same pod responds at once. The symptom says small packets work and large ones do not. That points at the MTU row, so the first check is `ping -M do` at increasing sizes. When the largest size that succeeds matches the MTU you computed, the problem is confirmed, and the fix is to set the CNI MTU consistently. The matrix saves time because it narrows the search before you touch anything.

### 10. Common mistakes

- Assuming Kubernetes handles pod networking. The node still needs a working CNI and routes for pod CIDRs.
- Overlapping pod or service CIDRs with node or corporate networks.
- Running an inconsistent MTU across nodes or CNIs, and ignoring the encapsulation overhead.
- Leaving the `br_netfilter` and `ip_forward` sysctls unset on nodes.
- Running two CNI configs at once. Stale CNI state after a CNI change survives unless you clean `/etc/cni/net.d`, `/var/lib/cni`, interfaces and iptables.
- Expecting primary-CNI performance for RDMA or NCCL traffic, or running collectives over the overlay.
- Giving GPU pods secondary interfaces in an order that does not match the GPU rails.
- Using hostNetwork widely for convenience, and losing policy and isolation as a result.
- Not monitoring IPAM utilisation and per-node IP limits, especially with cloud VPC CNIs.

Most of these mistakes share one root. A pod network has several layers, and people tend to fix the layer they can see, such as the pod spec, while the fault sits in the bridge, the route or the MTU underneath it. When you feel stuck, go back to the layer list in section 2 and check each one in order.

### 11. Interview angles

Expect questions like these in an interview. A good answer starts from the layer the question names, then moves one level down at a time. Interviewers listen for a clear path from the pod to the node and from the node to the fabric, and they are less impressed by a list of tool names.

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
<summary>1. What are the three fundamental rules of the Kubernetes \"IP-per-Pod\" networking model?</summary>

1. **Every Pod gets its own unique IP address** in the cluster. Containers inside that Pod share the address.
2. **All Pods can reach all other Pods on any node without NAT.** The destination Pod sees the sender's real Pod IP as the source, never a host IP that was rewritten by SNAT.
3. **Node agents on a node can reach all Pods on that node without NAT.** Those agents are `kubelet`, `kube-proxy` and host-networked daemons.
</details>

<details>
<summary>2. How does a Linux `veth` pair work, and how do you match a Pod's `eth0` inside its network namespace to its peer `cali*`/`veth*`/`lxc*` interface on the host?</summary>

A **`veth` (virtual Ethernet) pair** works like a virtual patch cable with two ends. A frame sent into one end comes out the other, even when the two ends sit in different Linux network namespaces.
To find the host-side peer of a Pod's `eth0`, follow these two steps.
1. Inside the Pod's namespace, read `cat /sys/class/net/eth0/iflink`, or run `ip link show eth0` and look for `eth0@if<N>`. The number `<N>` is the **`ifindex` of the peer interface in the host network namespace**.
2. On the host, run `ip -o link | grep "^<N>:"`, or compare the values in `/sys/class/net/*/ifindex`. That gives you the exact host interface, such as `cali1234abcd`, `lxc5678` or `veth90ab`.
</details>

<details>
<summary>3. In a bridge-based CNI (`cni0`), what happens to source and destination MAC and IP addresses when `pod1` (`10.244.1.11`) pings `pod2` (`10.244.2.7`) on a different node via native L3 routing?</summary>

1. `pod1` checks its routing table. `10.244.2.7` is outside `10.244.1.0/24`, so `pod1` ARPs for its default gateway, the `cni0` bridge IP `10.244.1.1` on Node A. It then sends the packet with **src IP `10.244.1.11`, dst IP `10.244.2.7`**, and **dst MAC = `cni0` MAC**.
2. The kernel on Node A receives the packet on `cni0`. It leaves **src IP `10.244.1.11` and dst IP `10.244.2.7` unchanged, with no NAT**. It then looks up `10.244.2.0/24 via <Node_B_IP>` in the host routing table and rewrites the L2 Ethernet header. The source MAC becomes the Node A NIC, and the destination MAC becomes the Node B NIC or the ToR router. The packet then goes to Node B.
3. Node B receives the packet and routes `10.244.2.7` to `cni0` and `veth-pod2`. It delivers the packet to `pod2`, and the source IP `10.244.1.11` is still intact.
</details>

<details>
<summary>4. How does `/etc/cni/net.d/*.conflist` selection work when multiple files exist in `/etc/cni/net.d/`?</summary>

`containerd` or `CRI-O` scans `/etc/cni/net.d/` and loads the **first valid `.conf` or `.conflist` file in lexicographical (ASCII alphabetical) order**. For example, `00-multus.conf` sorts before `05-cilium.conf`, and that sorts before `10-calico.conflist`. Suppose you switch from Calico (`10-calico.conflist`) to Flannel (`10-flannel.conflist`) and leave the Calico file in place. The Calico file sorts first, because `c` comes before `f`. As a result, `containerd` keeps invoking Calico.
</details>

<details>
<summary>5. What is CNI Plugin Chaining in a `.conflist` file, and how do `portmap` and `bandwidth` work?</summary>

In a `.conflist` file, the `"plugins": [...]` array defines an ordered pipeline of CNI binaries. They run one after another on `ADD`, and in reverse order on `DEL`.
1. **Primary plugin (`calico` / `bridge` / `cilium-cni`):** This plugin creates the `veth` pair, calls the `ipam` plugin, assigns the Pod IP and routes, and outputs a JSON result.
2. **`portmap` plugin:** This plugin receives the primary plugin's JSON output as `prevResult` on `stdin`. If the Pod spec declares any `containers[].ports[].hostPort`, it installs host `iptables` or `nftables` `DNAT` rules.
3. **`bandwidth` plugin:** This plugin reads the `kubernetes.io/ingress-bandwidth` and `kubernetes.io/egress-bandwidth` Pod annotations. It then configures Linux `tc` (`Token Bucket Filter` / `ifb`) rate-limiting queues on the Pod's `veth` interface.
</details>

<details>
<summary>6. Compare the three main CNI IPAM models: `host-local`, `calico-ipam` / `cilium` cluster-pool, and `whereabouts`.</summary>

- **`host-local`:** This model allocates IPs from the node's fixed `node.spec.podCIDR`, which is a `/24`. It stores one file per allocated IP on local disk, under **`/var/lib/cni/networks/<net-name>/<ip>`**, and each file holds the sandbox container ID. It is fast and makes no API server calls. The drawback is that after a hard node crash, stale files can leak IPs until someone cleans them up.
- **`calico-ipam` / `cilium` cluster-pool:** This model allocates CIDR blocks to nodes on demand, for example `/26` blocks of 64 IPs in Calico `IPAMBlock` CRDs. A node that runs low on IPs can borrow blocks, and blocks can be reclaimed across nodes.
- **`whereabouts`:** This is a cluster-wide IPAM plugin that stores its state in Kubernetes CRDs, `IPPool` and `OverlappingRangeIPReservation`. You use it with **Multus secondary networks** such as `macvlan`, `ipvlan` and `sriov`. In that setup, nodes share one flat L2 or RDMA subnet, such as `192.168.10.0/24`, instead of each getting a per-node `/24` slice.
</details>

<details>
<summary>7. Calculate the inner Pod MTU on a 1,500-byte underlay for (a) Native Routing / BGP, (b) IP-in-IP (`IPIP`), (c) `VXLAN` / `Geneve`, and (d) `WireGuard`.</summary>

- **Native Routing / BGP:** There is no encapsulation, so the Pod MTU is **`1500` bytes**.
- **IP-in-IP (`tunl0`):** The outer IPv4 header takes `20` bytes. So $1500 - 20 = \mathbf{1480}$ bytes.
- **VXLAN / base Geneve:** The outer Ethernet header takes `14` bytes, the outer IPv4 header `20`, UDP `8` and VXLAN `8`, which adds up to `50` bytes. So $1500 - 50 = \mathbf{1450}$ bytes. Geneve with extra TLV options or IPv6 outer headers needs `60` to `80` bytes instead.
- **WireGuard (IPv4):** The overhead is `60` bytes, or `80` bytes for IPv6. So $1500 - 60 = \mathbf{1440}$ bytes.
</details>

<details>
<summary>8. Why do Pods with a misconfigured MTU succeed on `ping` and short `curl` health checks, but hang indefinitely on `git clone`, `pip install`, or TLS handshakes?</summary>

Short packets are far below any MTU. A `ping` is about 84 bytes, and an HTTP `GET /healthz` is about 200 bytes, so both cross the overlay without trouble. The failure starts when a TLS handshake sends a large certificate chain, or when an HTTP or gRPC stream sends full **1,500-byte TCP MSS segments**. Suppose you left the Pod's `eth0` at `mtu 1500` over a `1450`-byte VXLAN tunnel. The encapsulated packet then reaches **1,550 bytes**, and the underlay NIC or switch drops it. If a firewall blocks the Path MTU Discovery `ICMP Fragmentation Needed` packets, the connection falls into a **PMTUD black hole**, where TCP stalls at 0 B/s.
</details>

<details>
<summary>9. Why does `ping -M do -s 1422 <peer-pod-ip>` test a `1450`-byte Pod MTU?</summary>

The `-s 1422` flag sets the **ICMP payload size** to `1422` bytes. The `-M do` flag sets the IPv4 **`DF` (Don't Fragment)** bit. Add the **`8`-byte ICMP header** and the **`20`-byte IPv4 header**, and the total IP packet comes to:
`1422 + 8 + 20 = 1450 bytes`
If `-s 1422` succeeds and `-s 1423` fails with `Frag needed and DF set (mtu = 1450)`, you have confirmed an unfragmented end-to-end path MTU of 1,450 bytes.
</details>

<details>
<summary>10. Why do AI clusters use a dual-network architecture (Primary CNI on `eth0` + Secondary RDMA networks on `net1..net8`) instead of running NCCL collectives over the primary CNI?</summary>

1. **Encapsulation and kernel stack overhead:** VXLAN and Geneve overlays, `veth` traversals, `iptables` and `conntrack`, and kernel TCP/IP cannot deliver 400 Gb/s line-rate RDMA. GPUDirect RDMA bypasses the host CPU and the OS kernel network stack, using hardware queue pairs on the ConnectX NIC.
2. **Traffic isolation and QoS:** The management network carries `eth0` traffic for the Kubernetes control plane, kubelet heartbeats, DNS and API calls. The rail fabric carries `net1..net8`, which handles 3.2 Tb/s of east-west NCCL collective bursts over InfiniBand or RoCEv2. Keeping them apart means a training burst never starves kubelet heartbeats or triggers false `NotReady` node evictions.
</details>

<details>
<summary>11. How does `Multus` work with `NetworkAttachmentDefinition` (`NAD`) CRDs and the `k8s.v1.cni.cncf.io/networks` Pod annotation?</summary>

1. **Multus (`00-multus.conf`)** installs itself as the first `.conf` file in `/etc/cni/net.d/`.
2. When `RunPodSandbox` invokes Multus, Multus always calls the cluster's primary CNI plugin first, which is Calico or Cilium. That plugin attaches **`eth0`**.
3. Multus then reads the Pod's **`k8s.v1.cni.cncf.io/networks: rdma-net-a, rdma-net-b`** annotation. It fetches the matching **`NetworkAttachmentDefinition` CRDs** from `kube-apiserver`. Next it invokes the secondary CNI plugins, such as `macvlan`, `sriov`, `host-device` and `ipoib`, in the order listed, to attach **`net1`, `net2`, ...**. Finally it writes the resulting IPs, MACs and device info into the Pod's **`k8s.v1.cni.cncf.io/network-status`** annotation.
</details>

<details>
<summary>12. Compare the three ways to expose high-speed RDMA NICs to GPU Pods in Kubernetes: (a) `hostNetwork: true`, (b) `macvlan`/`ipvlan` + `rdma-shared-device-plugin`, and (c) `SR-IOV` (`sriov-cni` + `sriov-network-device-plugin`).</summary>

| Approach | Isolation | RDMA / RoCE Support | Best When |
|---|---|---|---|
| **`hostNetwork: true`** | **None** (Pod shares host network namespace and sees all host interfaces/ports) | Full native access to all host RDMA devices | Single-tenant bare-metal clusters where 1 training Pod owns the whole 8-GPU node |
| **`macvlan` + `rdma-shared-device-plugin`** | Pod has isolated netns with its own MAC/IP (`net1..N`); shares underlying physical RDMA device (`/dev/infiniband/uverbs*`) | Full RoCEv2 GPUDirect RDMA without needing SR-IOV VFs | Multi-Pod / multi-NIC RoCEv2 GPU nodes without SR-IOV VF complexity |
| **`SR-IOV` (`sriov-cni` + VF device plugin)** | **Hardware VF isolation**: each Pod gets its own dedicated PCIe Virtual Function (`VF`), netdev, and RDMA Verbs context | Full InfiniBand (`ib-sriov-cni`) & RoCEv2 line-rate RDMA with hardware QoS/PKey/VLAN | Multi-tenant GPU clouds and fractional-node (1–4 GPU) pods requiring strict hardware isolation |

Each approach trades isolation against RDMA access. The table shows where each one fits, which is the choice you need to make.
</details>

<details>
<summary>13. Why must the ordering of secondary networks in `k8s.v1.cni.cncf.io/networks: rail-0, rail-1, ..., rail-7` be deterministic on an 8-GPU rail-optimized server?</summary>

On an 8-GPU HGX server, each GPU (`GPU 0..7`) connects to a dedicated 400G ConnectX-7 NIC (`NIC 0..7`) under the same PCIe switch (`PIX`). Suppose you launch a Pod that attaches its 8 secondary interfaces in random order. Then `net1` might sit on Socket 1 while `GPU 0` sits on Socket 0. Traffic between `GPU 0` and `net1` must cross the slow inter-socket CPU link instead of using direct PCIe P2P (`GPUDirect RDMA`). That cuts collective bandwidth by 50 to 70 percent. A deterministic `rail-0..7` order keeps `net1..net8` mapped 1:1 to `GPU 0..7`.
</details>

<details>
<summary>14. What are the five requirements inside a Kubernetes Pod for `GPUDirect RDMA` (`NCCL` over RoCEv2 or InfiniBand) to work without falling back to TCP sockets?</summary>

1. **Host kernel module loaded:** `nvidia_peermem` (or DMA-BUF support) must be loaded on the host OS. Check with `lsmod | grep nvidia_peermem`.
2. **RDMA character devices injected:** `/dev/infiniband/uverbs*` and `/dev/infiniband/rdma_cm` must be mounted into the container. The RDMA shared device plugin, the SR-IOV device plugin, or the GPU and Network Operator can do this.
3. **Pinned memory capability and ulimit:** Set `securityContext.capabilities.add: ["IPC_LOCK"]` and `ulimit memlock: unlimited` on the container runtime.
4. **Matching user-space Verbs libraries:** The `libibverbs` and `mlx5` providers inside the container must be compatible with the host OFED or DOCA kernel driver.
5. **PCIe and NUMA alignment, plus NCCL env vars:** The GPU and NIC must sit on the same PCIe root complex. Set `NCCL_IB_HCA`, `NCCL_CROSS_NIC` and `NCCL_IB_GID_INDEX` appropriately.
</details>

<details>
<summary>15. How does AWS VPC CNI (`aws-node`) differ from overlay CNIs like Flannel, and what scaling limit can it hit on smaller EC2 instance types (*Networking and Kubernetes* Chapter 6)?</summary>

AWS VPC CNI does not build an overlay network. It attaches Elastic Network Interfaces (**`ENI`s**) to the EC2 worker node. It then gives Pods **real VPC secondary IPv4 addresses** from the AWS subnet, using a `veth` and host `/32` policy routes.
- **Advantage:** There is no encapsulation overhead. Routing stays native to the VPC, and it integrates with AWS Security Groups for Pods and ALB `target-type: ip`.
- **Limitation:** Each EC2 instance type has a hard limit on `max_ENIs * (IPv4_addresses_per_ENI - 1)`. On large clusters the VPC subnet can run out of IPs quickly, unless prefix delegation (`/28`) or IPv6 is enabled.
</details>

<details>
<summary>16. In *Networking and Kubernetes* Chapter 6, given a requirement to run $N = 500$ Kubernetes nodes in a subnet (where the cloud reserves 4 IPs), what is the largest subnet prefix length $S$ you can use?</summary>

Use the formula `S = 32 - ceil(log2(N + 4))`.
`S = 32 - ceil(log2(504)) = 32 - 9 = /23`
A `/23` subnet provides $2^9 - 4 = 512 - 4 = 508$ usable node IP addresses.
</details>

<details>
<summary>17. What causes a Pod to get stuck in `ContainerCreating` with `failed to allocate for range 0: no IP addresses available in range set`, even when only 20 Pods are currently running on the node?</summary>

The cause is an IPAM leak in `host-local`, or in Calico or Whereabouts. Suppose `containerd` or the node crashed before it finished `CNI_COMMAND=DEL` for terminated sandboxes. Stale IP reservation files then stay on disk in **`/var/lib/cni/networks/<net-name>/`**. Stale `IPAMBlock` or `ippools.whereabouts.cni.cncf.io` records can also remain in the API. To fix it, you compare the container IDs in `/var/lib/cni/networks/<net-name>/*` with the live sandboxes from `crictl pods -q`. Remove the orphaned IP files, or run `calicoctl ipam check --show-problem-ips`. Then upgrade to a CNI version that supports `CNI_COMMAND=GC`.
</details>

<details>
<summary>18. What are `netkit` (BPF-programmable network devices) in modern Cilium / Linux kernels (6.7+), and how do they improve on traditional `veth` pairs?</summary>

A traditional `veth` pair has to cross the networking stack and raise a software interrupt (`NET_RX_SOFTIRQ` backlog) at the namespace boundary between the Pod and the host. **`netkit`** is a kernel virtual device pair built for containers. Cilium's eBPF programs run directly in the Pod's transmit path, so no second softirq context switch happens on the host. That cuts pod-to-host latency and softirq CPU overhead.
</details>

<details>
<summary>19. How do NVIDIA BlueField DPUs offload Pod networking (`OVN-Kubernetes` / `SR-IOV switchdev`) from the host CPUs?</summary>

On a DPU-accelerated node, the physical NIC ports, an embedded ARM complex and a ConnectX eSwitch all live on the **BlueField DPU**. Each Pod gets an **SR-IOV Virtual Function (`VF`)** directly in its network namespace. The matching **VF Representor** port connects to Open vSwitch (`OVS`) or OVN, which runs on the DPU's ARM cores. Active OVS flows, including routing, Geneve or VXLAN encap and decap, security policy and encryption, are **hardware-offloaded (`tc flower` / `hw-tc-offload`) into the ConnectX ASIC eSwitch**. The host x86 or Grace CPUs spend no cycles on CNI packet switching or firewalling.
</details>

<details>
<summary>20. Walk through the diagnostic steps when Pods on the SAME node can talk to each other, but Pods on DIFFERENT nodes cannot.</summary>

Intra-node traffic stays inside the local bridge and veth table, and it never touches the cross-node underlay. So a failure that affects **only cross-node pod traffic** points to the **inter-node routing or overlay path**. Work through these four checks.
1. **Check the node-to-node underlay firewall and security groups.** Is VXLAN (`UDP 4789`, or Flannel `UDP 8472`), Geneve (`UDP 6081`), IPIP (`IP protocol 4`), BGP (`TCP 179`) or WireGuard (`UDP 51820`) blocked between worker nodes?
2. **Check the host routing table on Node A for Node B's Pod CIDR with `ip route show`.** Look for a route for `10.244.2.0/24` that points to Node B, or to `vxlan.calico`, `cilium_vxlan` or `tunl0`.
3. **Check the BGP peering status, if you run routed mode.** Use `calicoctl node status` or `cilium bgp peers`.
4. **Capture packets on both the overlay interface and the physical underlay NIC while you ping across nodes.** Use `tcpdump -ni vxlan.calico` for the overlay and `tcpdump -ni eth0 udp port 4789` for the underlay. This shows whether encapsulated packets leave Node A and arrive at Node B.
</details>

## 5.15 NetworkPolicy and the kernel: netfilter, conntrack and eBPF

### 1. The NetworkPolicy API

![NetworkPolicy API](/img/linux-prelims/77a-k8s-networkpolicy.jpg)

*Figure: Selectors, ingress and egress rules, default deny and DNS egress.*

Suppose you want only the gateway to reach your model server. Without a policy, every pod in the cluster can reach it. A `NetworkPolicy` closes that gap, but its rules are easy to misread. So start with the key ideas.

Think of a policy as a guest list at a door. Pods that are not on any list may come in freely, but once a list names the model server, anyone not on it is turned away. A second list, written by a different team, may add more names. The door admits anyone who appears on at least one list. Nothing on a list ever removes a name from another list, and that single rule explains most of what follows.

A `NetworkPolicy` belongs to one namespace. It is additive, and it works from an allow-list. A policy selects pods with `podSelector` in its own namespace. A pod that no policy selects for a given direction is non-isolated in that direction, so all of its traffic is allowed. Once at least one policy selects the pod and lists that direction in `policyTypes`, the pod becomes isolated in that direction. From then on, only the union of all applicable policies gets through. In plain terms, a flow passes if any one policy allows it.

Policies are additive. There are no deny rules and no ordering, so the allowed set is the union of all matching rules. Policies are also stateful. Reply traffic for an allowed connection is automatically allowed, through connection tracking. A policy describes the direction in which the connection is initiated.

The `policyTypes` field defaults to `Ingress` always. It defaults to `Egress` only when the policy has egress rules. Set it explicitly to avoid surprises. Enforcement belongs to the CNI, not to the API. With a CNI that does not support NetworkPolicy, such as plain Flannel or a basic bridge, the API accepts your policies and silently ignores them.

The manifest below shows the pattern. Read it as two halves. Ingress decides who may reach the model, and egress decides where the model may call. Port 9000 through 9010 is eleven ports in one rule.

Walk one request through the ingress half. A gateway pod in the `edge` namespace calls the vLLM pod on port 8000. The first `from` element names the `edge` namespace and the `app: gateway` label, and the request matches both of those, so it is allowed. Now take a pod labelled `app: debug` in the same `edge` namespace. It fails the `app: gateway` check, and it is not inside the `10.20.0.0/16` block either, so it is refused. The egress half works the same way. The model may reach DNS and the object storage range on port 443, and nothing else is on its list.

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

Most mistakes with NetworkPolicy come from selectors, so read them slowly. Inside one `from` or `to` list, each list element is OR'd with the others. Inside one element, `namespaceSelector` and `podSelector` are AND'd. The rule then matches pods with that label inside namespaces with that label.

Here is the same idea in plain words. If one list element holds both a namespace label and a pod label, a pod has to match both, like a visitor who must be on the guest list and also wear a badge. If the two labels sit in separate elements, a pod needs to match only one of them. The YAML dash decides which of those two rules you wrote, so a missing dash can quietly widen the door.

Take the single-element form first, and build its truth table. A pod that matches both labels is allowed. A pod that matches only the pod label, in the wrong namespace, is refused. A pod that matches only the namespace is refused as well. A pod that matches neither is refused. Checking these four cases before you ship a policy is the quickest way to catch an AND-versus-OR mistake.

An element that holds only a `podSelector` means pods in the policy's own namespace. An element that holds only a `namespaceSelector` means all pods in the matching namespaces. An empty `namespaceSelector: {}` matches all namespaces. An empty `podSelector: {}` matches all pods in the relevant namespace scope.

Think of the selectors as a sorting machine. A `podSelector` sorts by the label on the pod card, and a `namespaceSelector` sorts by the label on the namespace folder. An element with both sorts twice, and only the cards that pass both sorts come out the far end. Walk a worked case. A pod labelled `app: gateway` in the `edge` namespace passes both sorts, and it is allowed. The same label in the `serving` namespace fails the namespace sort, so it is refused.

Use `ipBlock` for cluster-external IPs. Pod IPs are ephemeral, and how or whether `ipBlock` applies to them depends on the CNI. Avoid using it to select pods. Every namespace also carries the automatic label `kubernetes.io/metadata.name: <name>`, so selecting a namespace by name is reliable.

An empty `ingress: []`, or no rules with `policyTypes: [Ingress]`, denies all ingress to the selected pods. By contrast, `ingress: [{}]` allows all of it. Protocol defaults to TCP. Named ports are allowed and resolve per target pod, and `endPort` covers a range. SCTP support depends on the CNI. If you omit `ports`, the peer may use any port.

Before you write any `from` list, check whether each element is an OR and whether the fields inside it are an AND.

#### Default-deny and baseline patterns

The three policies below form a baseline you can apply to a namespace. The first denies everything, the second restores DNS, and the third allows traffic inside the namespace.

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

Read the three policies as layers. The first closes the doors, so nothing is allowed by accident. The second gives every pod a way to ask for a name, and without it nothing resolves, which is the most common surprise after a default deny. The third opens the team's own rooms to each other. Each layer is small, and each one has a single job.

Design guidance follows from these patterns. Start with default-deny ingress everywhere, because it carries the lowest risk. Then add default-deny egress, with explicit allowances for DNS, the API server, storage, registries and monitoring. Roll this out gradually. Calico staged policies, Cilium audit mode and Hubble show what would be blocked before you enforce anything. Manage policies as code through GitOps (4.26), using the labels `app`, `tier` and `team` and shared building-block policies. Keeping policy in Git gives you a history of every widened allowance, with the person who asked for it and the reason. That history is what an auditor will ask for, and it is also what you will want during an incident, when the question is "what changed last Tuesday?"

A practical habit is to review policy changes the same way you review application code. A reviewer should be able to read a pull request and answer three questions. Which pods does this select? Which new flow does it allow? Does it leave the default deny in place? If the answer to any of those is unclear, the change is not ready to merge.

Start with ingress, and add egress only after audit mode shows what it would block.

### 2. Things NetworkPolicy does not do (and traps)

Imagine a platform team that applies a default deny on Monday. On Tuesday, the readiness probes on one node start failing, and nobody remembers changing the probe settings. The cause is a gap in what the policy covers, not a bug in the policy itself. This section lists the gaps that catch teams like that one.

NetworkPolicy has gaps, and several of them catch teams off guard. A policy set that looks complete can still leave a path open, or it can block a probe your platform depends on. The table lists the common traps, with a mitigation for each one.

| Gap/trap | Detail | Mitigation |
|---|---|---|
| No cluster-wide policy | Policies are namespaced; a platform-wide rule must be repeated per namespace | Admin/Baseline policies, CNI global policies, Kyverno generating default policies per namespace |
| No explicit deny / ordering | Cannot say "allow all except X" across policies | Use CNI extended policies with ordering and deny actions (Calico, Cilium, AdminNetworkPolicy) |
| No L7 (HTTP path, gRPC method, DNS names) | Only L3/L4 | CiliumNetworkPolicy L7, Calico Enterprise/Istio AuthorizationPolicy, proxies |
| No FQDN egress | `ipBlock` requires static IPs; SaaS endpoints change | Cilium `toFQDNs`, Calico DNS policy (Enterprise), egress proxies |
| Node-local traffic | Traffic from the pod's own node (kubelet probes, hostPort) is generally allowed by CNIs regardless; cross-node host traffic treatment varies | Understand your CNI: Calico `defaultEndpointToHostAction`, Cilium host policies; ensure probes work with deny |
| `hostNetwork` pods | Not subject to pod NetworkPolicy (they share the node's identity) | Pod Security to restrict hostNetwork; host firewall policies (Calico HostEndpoints, Cilium host policy) |
| Service IPs | Policies see pods (post-DNAT) in most CNIs; selecting by ClusterIP via `ipBlock` is unreliable | Match backend pods by labels |
| Egress to cluster services | Egress rules should target pod endpoints (post-NAT), not ClusterIP, except in implementations that evaluate pre-NAT | Test; prefer selectors |
| API server access | Egress to the Kubernetes API (`kubernetes.default`) is a node/control-plane IP | Allow `ipBlock` for control plane IPs or use Cilium `toEntities: kube-apiserver` |
| Admission webhooks | API server (host network or control plane) must reach webhook pods | Allow ingress from control plane CIDRs/nodes to webhook ports |
| Probes | Kubelet probes originate from the node | Allowed by default in most CNIs; with host firewalls allow node → pod |
| Multi-network pods | Policy applies to the primary CNI interface only; Multus secondary interfaces (RDMA) bypass it | Treat RDMA fabrics as separate trust domains (VLAN/PKey isolation); `MultiNetworkPolicy` for supported plugins |
| Cross-cluster / external traffic | Source IP may be SNATed by LBs (`externalTrafficPolicy`), breaking `ipBlock` | Use `Local` policy, PROXY protocol, or L7 auth |
| Policy creation races | A pod can start before policy is programmed (brief allow window or deny window) | Some CNIs block endpoint creation until policy loaded (Cilium), readiness gating |
| Logging | Standard API has no logging | CNI features: Calico flow logs/log action, Cilium Hubble |

Read the table as a list of questions to ask your platform before go-live. Take the probe row as an example. The question is whether your node's health checks can still reach the pods after the default deny. If the answer depends on the CNI and the host firewall, you need to test it on the node itself, because the policy text alone will not tell you.

Most of these mitigations depend on which CNI you run, so check its features before you rely on one. The traps that hit AI platforms hardest are the probe, webhook and RDMA rows.

### 3. How enforcement works in the kernel

When a packet leaves a source pod or arrives at a destination pod, the policy engine checks it in a fixed order. The diagram shows that order. The sections after it explain each stage in turn.

Read the diagram from the top, as you would trace a flow through it. An established flow is allowed straight away. A new connection goes through the admin policy first, then the namespace policy, and then the baseline policy when the pod is not isolated.

Picture an airport. Passengers who already passed security and are on the flight are not checked again at the gate. A new passenger goes through the checkpoints in order: the airport-wide rules first, then the airline's rules, and then the general rules that apply to anyone without a booking. The diagram works the same way. Conntrack is the record of people already on the plane, and the checkpoints only run for new arrivals.

#### Netfilter basics and conntrack

Policy engines hook into packets as they cross the node. Pod egress is caught on the host-side veth, or at tc ingress on the veth. Pod ingress is caught when the packet is delivered to the veth, and node-to-pod traffic is caught as well. Linux netfilter provides the hooks `PREROUTING`, `FORWARD`, `INPUT`, `OUTPUT` and `POSTROUTING`, which iptables and nftables use.

Conntrack tracks flows, so a rule can match `ESTABLISHED,RELATED`, and replies pass automatically. That is the stateful property. Think of the conntrack table as a list of connections that are already open, with the addresses and ports on each side. When a reply arrives, the kernel checks that list first, and a match goes through without the policy being read again. Conntrack entries persist across rule changes, so an established connection can keep running after you apply a policy that would block new connections. This is a common surprise during testing. The connection continues until it ends or its entry times out. To cut existing flows, delete the entries with `conntrack -D`, or use CNI features that flush on policy change.

### 6. Testing and debugging

The method is simple to state. Define the exact flow: source pod, destination pod or IP, port and direction. Identify the applicable policies at both ends, predict the result, and then test it. The commands below follow that order, with Kubernetes checks first and then the tool for your CNI.

Take the flow from section 1 as an example. The source is a tester pod in `edge`, and the destination is the vLLM pod in `serving`, on TCP port 8000. Before you run anything, predict the answer. A flow from the `edge` gateway would be allowed, and a flow from the tester is not on the list, so it should be dropped. The test then tells you whether your prediction was right. If the two disagree, your mental model of the policy is wrong, and that is the thing to fix.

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

Read the output of the commands above as evidence, not as a verdict. A `hubble observe` line with a DROPPED verdict tells you the packet was dropped, and the reason field tells you which rule family made the call. A counter on a `DROP` rule that goes up while you run the test tells you the same thing from the Calico side. If neither counter moves while the connection still times out, the packet never reached the policy engine, and the cause lies further down the path.

When a flow fails, match the symptom to its likely cause in the table below before you change anything. Each row pairs a symptom with a cause and a fix.

| Symptom | Likely cause | Fix |
|---|---|---|
| Everything breaks after default-deny | DNS egress missing; probes/webhooks/API server blocked | Add DNS allow; check kubelet probe paths (node-origin traffic); allow control-plane → webhook |
| Policy has no effect | CNI doesn't enforce policy; policy selects wrong namespace/labels; `policyTypes` missing | Verify CNI support, `kubectl get netpol -o yaml`, label match |
| Allowed flow still blocked | Missing reverse policy on the other end (ingress on dest AND egress on source if both isolated) | Check both sides; named port mismatch; SNAT hides source IP |
| Established connection survives new deny | conntrack | Delete conntrack entries / restart connection |
| `ipBlock` for pod IPs doesn't work | Pod IPs aren't intended for ipBlock (or SNAT in path) | Use podSelector/namespaceSelector |
| Works from node, not from pod | Node-origin traffic exempt | Test from a pod in the right namespace |
| Intermittent failures after pod restarts | Endpoint policy not yet programmed; ipset sync delay | Readiness gates; CNI settings for policy-before-start |
| Egress to Internet blocked unexpectedly | Default deny egress with no `world` allow or NAT/masquerade interplay | Add explicit egress; check proxies |
| Cross-namespace allow not working | Namespace label mismatch (`kubernetes.io/metadata.name`), AND/OR semantic error in selector list | Review the `from` list structure |
| NCCL/MPI works across tenants | Secondary network not under policy | Enforce at fabric/VLAN/PKey level |
| High CPU on CNI agent during policy churn | Too many policies/selectors; frequent label changes | Consolidate policies; avoid per-job unique policies; use stable labels |

Before you widen any policy, use a trace to confirm which side is dropping the packet. A timeout looks the same from both ends, so the trace is the only way to tell the source's egress rule from the destination's ingress rule.

### 8. Common mistakes

Watch for these mistakes as you write your own policies. Most of them come from the same habit, which is trusting a policy file without checking what the cluster actually enforces. Each one below is cheap to check, and expensive to discover during an incident.

- Creating NetworkPolicies on a CNI that does not enforce them, then believing the cluster is segmented.
- Applying default-deny egress without allowing DNS, the API server or probes, which breaks operators and webhooks.
- Misreading the AND and OR semantics of selectors. A missing dash turns an OR into an AND, which can widen or narrow the rule.
- Using `ipBlock` for pod or Service IPs, and ignoring how SNAT changes the source IP.
- Assuming the policy covers `hostNetwork` pods, node processes, and secondary (Multus or RDMA) interfaces.
- Testing only from the node, which is exempt, or testing only the allow path and never the deny.
- Forgetting that both directions matter. Ingress on the destination and egress on the source must both permit the flow.
- Writing a unique policy per job at scale, which causes agent churn.
- Skipping audit or rollout mode and flow visibility, or applying a cluster-wide deny during peak hours.
- Treating NetworkPolicy as the only isolation. It does not replace authentication, authorization, mTLS, runtime isolation or fabric-level tenant separation.

### 9. Interview angles

Interviewers often start with the basics. Be ready to explain how NetworkPolicy works, what the default is, and what additive semantics mean. A strong answer uses the guest-list picture: a pod is open until a policy selects it, and then only the names on the lists get through. When you explain AND and OR, point at the dash in the YAML, because that is where the difference lives.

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
<summary>1. What does it mean that Kubernetes `NetworkPolicy` is \"non-isolated by default\", \"isolated on selection\", and \"strictly additive\"?</summary>

- **Non-isolated by default:** A pod stays open until a `NetworkPolicy` selects it with `spec.podSelector` and lists `Ingress` (or `Egress`) in `spec.policyTypes`. Until then, 100% of its ingress (or egress) traffic is allowed.
- **Isolated on selection:** Once even one policy selects the pod for `Ingress`, the pod is isolated for ingress. Everything is denied except what a matching policy explicitly allows.
- **Strictly additive:** If three `NetworkPolicy` objects select the same pod, the allowed traffic is the union (OR) of what all three allow. A standard `networking.k8s.io/v1` `NetworkPolicy` has no deny rule, so you cannot use one to override another policy's allow rule.
</details>

<details>
<summary>2. What is the difference between these two `ingress.from` blocks (the single-dash YAML indentation bug)?</summary>

**Block A (one `-`, AND semantics):**
```yaml
from:
  - namespaceSelector:
      matchLabels: { kubernetes.io/metadata.name: edge }
    podSelector:
      matchLabels: { app: gateway }
```
**Block B (two `-` dashes, OR semantics):**
```yaml
from:
  - namespaceSelector:
      matchLabels: { kubernetes.io/metadata.name: edge }
  - podSelector:
      matchLabels: { app: gateway }
```
- **Block A (AND):** Only pods labeled `app: gateway` that run inside the `edge` namespace are allowed.
- **Block B (OR):** Every pod in the `edge` namespace is allowed, whatever its labels. Pods labeled `app: gateway` in the policy's own namespace (`serving`) are allowed too. That accidentally opens the model server to every pod in `edge`.
</details>

<details>
<summary>3. If `spec.policyTypes` is omitted from a `NetworkPolicy`, how does Kubernetes infer whether the policy applies to `Ingress`, `Egress`, or both?</summary>

When `spec.policyTypes` is omitted, Kubernetes always includes `["Ingress"]`. It includes `"Egress"` only if the policy has a `spec.egress` field. Suppose you write a policy meant to restrict only egress, with `spec.egress: [...]`, and forget `policyTypes: [Egress]`. Kubernetes then sets `policyTypes` to `[Ingress, Egress]` with an empty `ingress` section. The result silently blocks all inbound traffic to your pods. Always write `policyTypes` explicitly.
</details>

<details>
<summary>4. How do you write a `NetworkPolicy` that denies all Ingress and all Egress in a namespace (`default-deny-all`), vs. one that allows all Ingress?</summary>

- **Deny all Ingress and Egress (`default-deny-all`):** Select every pod with `podSelector: {}`, declare `policyTypes: [Ingress, Egress]`, and leave out both `ingress` and `egress`, or set them to an empty `[]`:
  ```yaml
  spec:
    podSelector: {}
    policyTypes: [Ingress, Egress]
  ```
- **Allow all Ingress:** Put an empty rule object, `[{}]`, inside `ingress`:
  ```yaml
  spec:
    podSelector: {}
    policyTypes: [Ingress]
    ingress:
      - {}
  ```
</details>

<details>
<summary>5. What happens when you apply a `NetworkPolicy` on a cluster whose CNI plugin (such as basic Flannel) does not implement a NetworkPolicy controller?</summary>

The `kube-apiserver` accepts and stores the object with no warnings or errors. The CNI ignores it silently, so all traffic stays wide open. Always confirm that your CNI supports and has enabled NetworkPolicy enforcement. Then run a positive and negative connectivity test in CI, with `cyclonus` or `netshoot`, to prove that unauthorized connections are really dropped.
</details>

<details>
<summary>6. Why is `NetworkPolicy` described as \"stateful\", and why does an already-open TCP stream continue working after you apply a `default-deny` policy?</summary>

In `iptables` or `nftables`, the rule `-m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT` does this work. Cilium does it with its `cilium_ct4_global` eBPF connection tracking map. Policy rules are checked when a new connection starts, at the `SYN` or first packet. The `conntrack` entry then lets return packets and later packets on that flow through automatically.

Standard `iptables` layouts check `ESTABLISHED` before they walk the policy chains. So a long-lived TCP or gRPC connection, opened before the `default-deny` policy existed, keeps passing traffic. It does so until the connection closes or its `conntrack` entry is flushed with `conntrack -D`.
</details>

<details>
<summary>7. How does Calico's `iptables` dataplane avoid an `O(Pods)` rule explosion inside `iptables` chains when enforcing label selectors?</summary>

Calico does not write one `iptables` rule per pod IP that matches `app=gateway`. Its `Felix` agent creates one Linux kernel `ipset` hash table for each unique selector, named `cali40s:<selector-hash>`. It then writes one fixed `iptables` rule, such as `-m set --match-set cali40s:<hash> src -p tcp --dport 8000 -j MARK --set-xmark 0x10000/0x10000`. When pods scale up or down, `Felix` adds or removes the pod IP in the kernel `ipset` in $O(1)$ time. The `iptables` chain itself is never rewritten.
</details>

<details>
<summary>8. Why should you NEVER use `ipBlock` in a `NetworkPolicy` to select in-cluster Pods or `ClusterIP` Services?</summary>

There are three reasons. First, pod IPs are ephemeral: a pod that restarts or moves to another node gets a new IP. Second, most CNIs rewrite a `ClusterIP` to the backend `PodIP` (DNAT) before the policy filter runs. `kube-proxy`, or Cilium Socket-LB, does this, so an `ipBlock` that matches the `ClusterIP` will not match the packet. Third, masquerading on external or hairpin paths can rewrite source IPs. Use `podSelector` and `namespaceSelector` for in-cluster traffic. Reserve `ipBlock` for external subnets and VIPs, such as `169.254.169.254/32` or an external storage array CIDR.
</details>

<details>
<summary>9. For a packet from Pod A (in `ns-a`) to reach Pod B (in `ns-b`), what must be true if BOTH Pod A and Pod B are isolated by `NetworkPolicy`?</summary>

Each end is checked on its own. Pod A's egress policies in `ns-a` must allow traffic to Pod B on the destination port. At the same time, Pod B's ingress policies in `ns-b` must allow traffic from Pod A on that port. If either side denies the flow, the packet is dropped.
</details>

<details>
<summary>10. What breaks immediately when you apply `default-deny-all` (`policyTypes: [Ingress, Egress]`) to a namespace without adding any allow rules, and what remains working?</summary>

- **What breaks at once:** All DNS resolution fails, because egress on `UDP/TCP 53` to `kube-dns` or NodeLocal DNSCache is blocked. Outbound calls to `kube-apiserver` (`kubernetes.default`) stop, and so do calls to object storage and other pods. Inbound requests from ingress gateways or Prometheus scrapers stop too.
- **What still works:** `kubelet` liveness, readiness and startup probes keep working. They come from the pod's own host node, and CNIs exempt local host-to-pod traffic, so health checks continue.
</details>

<details>
<summary>11. Why can a `default-deny` `NetworkPolicy` break a `ValidatingAdmissionWebhook` or `MutatingAdmissionWebhook` Pod (or `metrics-server`), and how do you fix it?</summary>

When `kube-apiserver` calls an admission webhook, or an aggregated API server such as `metrics-server`, the HTTPS connection starts at the control-plane node IPs, or at the `konnectivity-agent` pods. It does not come from a labeled pod in the webhook's namespace. If a `default-deny-ingress` policy selects the webhook pod and allows only same-namespace pods, the webhook calls from `kube-apiserver` time out. With `failurePolicy: Fail` set, that blocks API writes across the whole cluster. Allow ingress to the webhook ports (`443`, `8443` or `9443`) from the control-plane node CIDR. In Cilium, use `fromEntities: [kube-apiserver, host, remote-node]` instead.
</details>

<details>
<summary>12. Does a standard Kubernetes `NetworkPolicy` restrict traffic on (a) `hostNetwork: true` Pods or (b) secondary `Multus` RDMA interfaces (`net1..net8`)?</summary>

Standard NetworkPolicy restricts neither.
1. `hostNetwork: true` pods share the node's root network namespace and node IP, so pod-level NetworkPolicy does not apply to them. Use Pod Security Admission to forbid `hostNetwork: true` for tenant workloads. To protect node interfaces, use Calico `HostEndpoint` or Cilium Host Firewall policies.
2. Secondary `Multus` interfaces (`net1..net8`, `macvlan`, `SR-IOV` VFs, InfiniBand) bypass the primary CNI (`eth0`) entirely. To isolate multi-tenant GPU workloads on RDMA networks, enforce isolation in the fabric and NIC hardware. Use per-tenant VLANs or VRFs for RoCEv2 Ethernet, or InfiniBand Partition Keys (`P_Key`s) managed by `UFM` or the Network Operator.
</details>

<details>
<summary>13. Why must tenant Pods on cloud GPU clusters be blocked from reaching `169.254.169.254/32` (`GlobalNetworkPolicy` / `CiliumClusterwideNetworkPolicy`)?</summary>

`169.254.169.254` is the cloud Instance Metadata Service (`IMDS`) on AWS, GCP (`metadata.google.internal`) and Azure. Without a network policy, or without protection such as GKE Workload Identity metadata concealment or the AWS IMDSv2 hop limit of `1`, an untrusted notebook or training container on a worker node can reach it. From there it can query `http://169.254.169.254/...` and steal the worker node VM's IAM role credentials, which belong to `kubelet` and the node service account. Block `169.254.169.254/32` in a cluster-wide egress policy, using `except: [169.254.169.254/32]`.
</details>

<details>
<summary>14. How does Cilium's `toFQDNs` egress policy (`matchPattern: "*.huggingface.co"`) work at the kernel level?</summary>

Kernel packet filters, whether `tc` eBPF or `iptables`, see only IP addresses in the headers. They never see DNS names. When a `CiliumNetworkPolicy` has a `toFQDNs` rule, Cilium also needs a port `53` `rules.dns` rule. Then the flow works in three steps.
1. Cilium redirects the pod's outbound DNS queries on port `53` through the per-node DNS Proxy.
2. When the pod queries `cdn-lfs.huggingface.co`, which matches `*.huggingface.co`, the proxy reads the DNS response and extracts the returned `A` and `AAAA` addresses. It inserts them into the pod's eBPF policy map, `cilium_policy_<id>`, for the length of the DNS TTL. Only then does it return the answer to the pod.
3. When the pod connects to one of those IPs on TCP port `443` a few milliseconds later, the eBPF map already allows the connection.
</details>

<details>
<summary>15. Compare `AdminNetworkPolicy`, `NetworkPolicy`, and `BaselineAdminNetworkPolicy` (`policy.networking.k8s.io`).</summary>

They form a three-tier evaluation hierarchy.
1. `AdminNetworkPolicy` is cluster-scoped and evaluated first. Platform or security admins own it. It supports `Allow`, `Deny` and `Pass` actions, with numeric priority. A `Deny` here, such as blocking tenant A from tenant B or blocking `169.254.169.254/32`, cannot be overridden by any namespace `NetworkPolicy`. A `Pass` hands the decision to the second tier.
2. `NetworkPolicy` is namespace-scoped and evaluated second. Application and ML teams own it. It holds standard additive `Allow` rules within the namespace.
3. `BaselineAdminNetworkPolicy` is cluster-scoped and evaluated last, for non-isolated traffic. Platform admins own it. It sets the default posture, for example default-deny cross-namespace ingress across the cluster. That posture applies when a namespace owner has written no `NetworkPolicy`. Namespace owners can still open ports with a standard `NetworkPolicy`.
</details>

<details>
<summary>16. How do you safely roll out new `NetworkPolicy` rules in production without causing surprise outages (`StagedNetworkPolicy` / `policyAuditMode`)?</summary>

Never apply an untested `default-deny` policy straight into enforce mode in production. Follow three steps.
1. Start in audit or staged mode. In Calico, deploy a `StagedNetworkPolicy` or `StagedGlobalNetworkPolicy`. In Cilium, set `policyAuditMode: true` on the policy or the endpoint.
2. Watch the would-be drops with `hubble observe --verdict AUDIT`, or with Calico flow logs. Watch over a full business cycle, including cron jobs, backups and metrics scrapes. That shows any legitimate flow missing from the allow-list.
3. Promote the policy to enforce mode through GitOps, once the audit logs show that no legitimate flow would be dropped.
</details>

<details>
<summary>17. Why does creating 5,000 separate per-Job `NetworkPolicy` objects on a large batch cluster hurt CNI agent performance, and what is the better pattern?</summary>

Suppose a workflow engine creates a new `NetworkPolicy` for every training job, from `allow-job-1`, through `allow-job-2`, up to `allow-job-5000`. Then `Felix` in Calico and `cilium-agent` must recompile thousands of policy chains or maps on every node, each time a job starts or finishes. A better pattern uses a small, fixed set of static tier and zone policies, perhaps three to five per namespace. Label the pods with standard role and tier labels, such as `tier: training-worker` and `storage-access: allowed`. Pods then join the existing policies automatically, with no new `NetworkPolicy` per job. Calico's label expression `selector`, or Cilium's security identities, do the same job.
</details>

<details>
<summary>18. What is the \"Policy Creation Race\" at Pod startup, and how do CNIs prevent a newly started Pod from having a brief window of unrestricted network access?</summary>

A race can happen at pod startup. If `CNI ADD` finishes wiring `eth0` before the CNI agent, `Felix` or `cilium-agent`, has computed and installed the pod's `NetworkPolicy` rules on that interface, the pod can send or receive unauthorized packets for a few hundred milliseconds. The reverse is also possible. If default-deny is applied before the allow rules load, the pod's first startup connection can fail. Modern CNIs such as Cilium and Calico synchronize `CNI ADD` with the local agent. So `RunPodSandbox` does not return until the endpoint's initial policy program or chains are attached in the kernel, all at once.
</details>

<details>
<summary>19. How do you use `cilium policy trace` and `iptables -L cali-tw-<iface> -v` to debug a blocked connection?</summary>

- **In Cilium:**
  `cilium policy trace --src-k8s-pod edge:tester --dst-k8s-pod serving:vllm-0 --dport 8000/tcp`
  The output prints the source and destination numeric Security Identities and lists every matching `CiliumNetworkPolicy` or `NetworkPolicy`. It ends with `Final verdict: ALLOWED` or `DENIED`. Pair it with `hubble observe --from-pod edge/tester --verdict DROPPED`.
- **In Calico (`iptables` mode):**
  Find the target pod's host `cali*` interface with `calicoctl get workloadendpoint -n serving`. Then run `sudo iptables -L cali-tw-<cali-iface> -n -v --line-numbers`. While you run `nc -vz <pod-ip> 8000`, watch the packet and byte counters on each rule and on the final `DROP` rule.
</details>

<details>
<summary>20. Why is `NetworkPolicy` necessary but NOT sufficient for complete multi-tenant security on a shared GPU Kubernetes cluster?</summary>

NetworkPolicy filters only L3 and L4 headers on the primary CNI network, and in Cilium it also filters L7. It leaves four gaps.
1. It does not authenticate identity cryptographically, and it does not encrypt traffic on the wire. For that, use mTLS through a service mesh, or WireGuard.
2. It does not isolate the shared host kernel or the `/dev/nvidia*` driver state. For untrusted code, use Pod Security Admission, `seccomp`, or Kata and Confidential Containers.
3. It does not police secondary RDMA or InfiniBand networks. Use fabric VLANs or VRFs, or IB `P_Key`s.
4. It does not replace Kubernetes RBAC or admission policy, which means Kyverno, OPA Gatekeeper or `ValidatingAdmissionPolicy`.
</details>
