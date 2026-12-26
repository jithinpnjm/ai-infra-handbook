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

![Life of a Service](/img/tr/k8s-03/01-life-of-a-service.jpg)

*Figure 5.10.1. Selector, EndpointSlice, ClusterIP and kube-proxy rules, and the empty-endpoints failure.*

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

### 2. kube-proxy

Nothing listens on a ClusterIP, so the answer comes from rules on the node. `kube-proxy` writes those rules. It runs on every node as a DaemonSet or a static pod. It watches Services, EndpointSlices and node topology labels, and it programs the datapath so that ClusterIP:port reaches a backend. Modern modes only program rules. The kernel moves each packet. The old userspace mode carried the traffic itself.

kube-proxy has three rule-based modes, and you will meet all of them. **iptables** mode writes chains of rules that pick a backend at random for each new connection. **IPVS** mode uses the kernel's own load balancer and binds the Service IPs to the dummy `kube-ipvs0` interface. **nftables** mode is the newer replacement for iptables. The commands to inspect each one are in the debugging section below (`iptables-save`, `ipvsadm -Ln` and `nft list ruleset`).

The configuration is `KubeProxyConfiguration` in the ConfigMap `kube-system/kube-proxy`. It holds `mode`, `clusterCIDR`, the sections `iptables`, `ipvs` and `nftables` (`syncPeriod`, `minSyncPeriod`, `masqueradeAll`, `scheduler`, `strictARP`), `conntrack` (`maxPerCore`, `min`, `tcpEstablishedTimeout`, `tcpCloseWaitTimeout`), `nodePortAddresses` and `metricsBindAddress`. When a setting seems to change behaviour, look here first.

### 3. NodePort, LoadBalancer and traffic policies

![Service types and traffic policy](/img/tr/k8s-03/08-service-types.jpg)

*Figure 5.10.2. ClusterIP, NodePort, LoadBalancer, ExternalName and headless Services, and externalTrafficPolicy Cluster versus Local.*

Something must accept traffic at the cluster edge and hand it to the Service. NodePort and LoadBalancer differ mainly in who opens the door.

#### NodePort path

An external client connects to `<nodeIP>:30080` on any node. The traffic passes `KUBE-NODEPORTS` and the Service chains. DNAT picks a pod, which may be on another node. Under the `Cluster` policy, **SNAT** masquerades the source as the node's IP, so replies return through the node that received the request. The costs are an extra hop, a lost source IP (pods see the node IP) and uneven load.

#### `externalTrafficPolicy`

Think of a taxi stand. With `Cluster`, any taxi in the city can take the fare. With `Local`, only the taxis at that stand can.

- **`Cluster`** (default): any node may forward to any pod. Load spreads across all pods, but the client IP is lost and a hop is added.
- **`Local`:** only endpoints on the receiving node are used. There is no SNAT, so the client IP is kept, and there is no extra hop.
  - A node with no local endpoint must drop out of the load balancer. Kubernetes allocates a `healthCheckNodePort` for this. The load balancer must use it, so that node fails the health check and gets no traffic.
  - The risks are uneven load and dropped connections. With 3 pods across 10 nodes, the 7 empty nodes take nothing and the 3 nodes carry everything. Connections can also drop during rolling updates if the load balancer's health check lags.
  - Use `Local` with topology spread and `maxSurge`, or with cloud load balancers that route directly to pods (NEG or IP target mode). Spread the pods first.

**`internalTrafficPolicy: Local`** does the same for in-cluster clients, such as node-local DNS caches or per-node daemon Services.

### 4. Debugging Services

![Service not reachable: debug tree](/img/tr/k8s-03/07-service-debug-tree.jpg)

*Figure 5.10.3. Decision tree for an unreachable Service, with one command and one fix per branch.*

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

### Checkpoint questions (8)

<details>
<summary>1. Why is NO process listening on a Service's `ClusterIP` when you run `ss -tulpn` on a node?</summary>

A `ClusterIP` is a **purely virtual IP** from `--service-cluster-ip-range` (`10.96.0.0/12`). No socket or daemon binds to it. The exception is IPVS mode, where the VIP is bound to the dummy `kube-ipvs0` interface so the kernel treats it as local. When a pod sends to `<ClusterIP>:<port>`, the node's datapath (`netfilter` `iptables`/`nftables` or IPVS rules from `kube-proxy`, or an `eBPF` `cgroup/connect4` program in Cilium) rewrites the destination (`DNAT`) to a healthy `<PodIP>:<targetPort>`.
</details>

<details>
<summary>2. Why can't you `ping <ClusterIP>` even when `curl http://<ClusterIP>:<port>` works?</summary>

In `iptables`/`nftables` modes the `DNAT` rules match only the layer-4 protocol (`TCP`, `UDP`, `SCTP`) and the `--dport` from `Service.spec.ports`. ICMP Echo has no port, matches no `KUBE-SVC-*` rule and is dropped. Test with `curl`, `nc -zv` or `grpcurl` on the declared port.
</details>

<details>
<summary>3. What is `conntrack`'s role in an `iptables` Service connection, and what breaks without it?</summary>

Pod A (`10.244.1.5:54321`) connects to ClusterIP `10.96.0.100:80`. `PREROUTING` DNATs to pod B `10.244.2.9:8000`. Pod B replies from `10.244.2.9:8000`. If that reached pod A unchanged, A's stack would `RST` it, since A opened a socket to `10.96.0.100:80`.

`nf_conntrack` records the 5-tuple mapping (pre-NAT `10.244.1.5:54321 -> 10.96.0.100:80` matches post-NAT `10.244.1.5:54321 -> 10.244.2.9:8000`) and un-NATs the return packet back to source `10.96.0.100:80`. Later packets in the flow skip `KUBE-SERVICES` and follow the cached entry.
</details>

<details>
<summary>4. What is "hairpin traffic" (`KUBE-MARK-MASQ`), and why does a Pod talking to its own Service hang without it?</summary>

Pod A (`10.244.1.5`) connects to its own Service and `kube-proxy` picks A itself (`10.244.1.5:8000`). After `DNAT`, the source and destination are both `10.244.1.5`. A's kernel sees a local source and delivers the `SYN-ACK` internally over `lo`. It never sends it out `eth0`, so host `conntrack` never un-NATs it to `10.96.0.100`, and the connection hangs.

Fix: the `KUBE-SEP-*` rule `-s 10.244.1.5 -j KUBE-MARK-MASQ` marks hairpin packets (`0x4000`) for `MASQUERADE` (SNAT to the node or bridge IP) in `POSTROUTING`. With bridge `hairpin_mode = 1`, the reply goes back out `eth0` through host `conntrack`.
</details>

<details>
<summary>5. Compare `externalTrafficPolicy: Cluster` vs `Local` on a `NodePort` or `LoadBalancer` Service.</summary>

- **`Cluster` (default):** the receiving node balances across **all Ready endpoints in the cluster**, including other nodes. It performs **SNAT (`MASQUERADE`)** so the return comes back through the node holding the conntrack entry. The client's source IP is replaced by the node IP, and a cross-node hop is added.
- **`Local`:** only endpoints on the same node are used. There is no SNAT, so the true client IP is preserved, and there is no extra hop. A node with no local endpoints returns HTTP `503` on the auto-allocated **`healthCheckNodePort`**, so the cloud LB stops sending to it.
</details>

<details>
<summary>6. Why does a gRPC/HTTP/2 client sending 10,000 requests through a `ClusterIP` Service hit a single `vllm` Pod, and what are the fixes?</summary>

`ClusterIP` balancing (`iptables`, `IPVS`, `nftables`, eBPF `connect4`) is **Layer 4, per TCP connection**. The backend is chosen once at `SYN`/`connect()`, and all later packets follow the established socket or conntrack mapping. gRPC and HTTP/2 multiplex thousands of RPCs over one long-lived connection, so all 10,000 land on one pod while the other N-1 GPU pods sit idle.

Fixes:
1. A **Headless Service (`clusterIP: None`)** with gRPC client-side balancing (`dns:///vllm.serving.svc.cluster.local` with `{"loadBalancingConfig": [{"round_robin": {}}]}`).
2. An **L7 HTTP/2-aware proxy, Gateway API or mesh** (Envoy, Istio, Linkerd, NGINX).
3. `MAX_CONNECTION_AGE` on the gRPC server to force periodic reconnects.
</details>

<details>
<summary>7. How do you route a Service to an external database or GPU cluster outside Kubernetes (a Service without a `selector`)?</summary>

Create a `Service` without `spec.selector`. The controller does not fill in endpoints. Create a matching **`EndpointSlice`** (or an `Endpoints` object with exactly the Service's `metadata.name`) listing the external IPs and ports. Pods then reach `external-db.default.svc.cluster.local` through normal `ClusterIP` DNAT. You can later move the backend between external IPs and in-cluster pods without changing application configs.
</details>

<details>
<summary>8. What are the two drawbacks of relying on `<SVC>_SERVICE_HOST` environment variables instead of CoreDNS?</summary>

1. **Creation order:** the kubelet injects variables only for Services that exist when the pod starts.
2. **Variable explosion:** thousands of Services mean many variables per pod. That slows startup and can exceed the kernel `execve` argument and environment limit (`Argument list too long`), which crashes pod startup. Set **`enableServiceLinks: false`**.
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

![DNS resolution inside a pod](/img/tr/k8s-03/02-dns-in-a-pod.jpg)

*Figure 5.11.1. How a pod resolves a name: resolv.conf, ndots search expansion, CoreDNS and upstream.*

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

### 3. Debugging method

![DNS not working: debug tree](/img/tr/k8s-03/09-dns-debug-tree.jpg)

*Figure 5.11.2. Decision tree for DNS failures in a pod: resolv.conf, CoreDNS, NXDOMAIN, SERVFAIL and timeouts.*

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

### Checkpoint questions (8)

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
<summary>5. What causes CoreDNS Pods to crash-loop with `plugin/loop: Loop ... detected for zone "."`, and how do you fix it?</summary>

At startup the `loop` plugin sends a random probe query to itself. If the query returns to the same process through `forward . /etc/resolv.conf`, CoreDNS exits fatally, which prevents a packet storm. This happens on nodes (for example Ubuntu with systemd-resolved) whose `/etc/resolv.conf` lists `127.0.0.53` or `127.0.0.1`. Inside the CoreDNS pod, that address points back at CoreDNS.

Fix: set `resolvConf: /run/systemd/resolve/resolv.conf` in `KubeletConfiguration`, or give `forward` explicit upstream IPs (`forward . 10.0.0.2`).
</details>

<details>
<summary>6. Explain the root cause of the classic Kubernetes "5-Second DNS Timeout" (`conntrack` UDP race) and why it happens with `glibc`.</summary>

`getaddrinfo` in glibc sends the A and AAAA UDP queries in parallel from the same socket (same source IP and port) to `10.96.0.10:53`. In iptables mode without NodeLocal DNSCache:
1. Both packets reach netfilter before any `conntrack` entry exists.
2. Both go through `KUBE-SVC-*` and may be DNATed to different CoreDNS pods.
3. When both insert their 5-tuple into `nf_conntrack`, the second loses the race (`insert_failed`) and is silently dropped.
4. The client waits the full 5-second `resolv.conf` timeout before retrying.
</details>

<details>
<summary>7. Why must every namespace with a `default-deny-egress` `NetworkPolicy` include a DNS egress allow rule, for BOTH UDP and TCP port 53?</summary>

Once an egress policy selects a pod, all outbound traffic that is not allowed is blocked. That includes DNS to kube-dns (`10.96.0.10`) and NodeLocal DNSCache (`169.254.20.10`). Allow UDP and TCP 53 to `kube-system` (`k8s-app: kube-dns`) and to `169.254.20.10/32`. With UDP only, small lookups work. But a large response, such as a headless Service with 30 or more pod IPs, an SRV record over 512 bytes, or an EDNS0 response, sets the TC bit and falls back to TCP/53. That TCP connection then hangs and times out.
</details>

<details>
<summary>8. How do you isolate whether a Pod's DNS failure is caused by (a) Pod `/etc/resolv.conf`, (b) `kube-proxy` `ClusterIP` routing, (c) a specific CoreDNS Pod, or (d) the upstream resolver?</summary>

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

### 1. Ingress

![Request path through Ingress](/img/tr/k8s-03/03-ingress-path.jpg)

*Figure 5.12.1. Client, load balancer, ingress controller, Service, EndpointSlices, pod; where 404, 502 and 503 come from.*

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

What Ingress itself covers is small: virtual hosting by `Host` header, path routing (`Exact` and `Prefix`), TLS termination with Secrets that hold `tls.crt` and `tls.key`, and a default backend. Everything else is a controller-specific, untyped annotation: rewrites, redirects, auth, rate limits, timeouts, canary, CORS and WAF rules. Those annotations are not portable, and a typo fails silently. That is the main reason the Gateway API exists. The Ingress API itself is frozen.

Four operational details matter in practice.

1. **Paths reach the backend unmodified.** A request for `/a/` that matches `path: /a` is forwarded as `GET /a/`. If the backend expects `/`, it returns `404`. Fix this with a rewrite, either `nginx.ingress.kubernetes.io/rewrite-target` or a Gateway API `URLRewrite` filter.
2. **Precedence.** `Exact` beats `Prefix`. Among `Prefix` rules, the longest match wins.
3. **Defaults.** An `IngressClass` annotated `ingressclass.kubernetes.io/is-default-class: "true"` handles Ingresses that have no `ingressClassName`. `spec.defaultBackend` handles requests that match no rule.
4. **Container-native load balancing.** GKE NEGs, or the AWS Load Balancer Controller with `alb.ingress.kubernetes.io/target-type: ip`, let the cloud load balancer send traffic straight to Pod IPs. That skips `NodePort` and `kube-proxy`, and it works with Cloud Armor, Cloud CDN, IAP or AWS WAF.

### 2. Operating and debugging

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

### Checkpoint questions (8)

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
<summary>4. What is the "Multi-Team Hostname Collision" problem with standard `Ingress`, and how do Contour's `HTTPProxy` and the Gateway API solve it?</summary>

With plain `Ingress`, anyone who can create an Ingress in their namespace (`team-b`) can declare `host: chat.ai.example.com`. That can hijack `team-a`'s production routes, by accident or on purpose.
- **Contour `HTTPProxy`:** root `HTTPProxy` inclusion (`includes`). Only a locked-down admin namespace defines top-level virtual hosts (`fqdn: chat.ai.example.com`). It delegates path prefixes (`/v1/embeddings`) to child `HTTPProxy` objects in team namespaces.
- **Gateway API:** the `Gateway` (operators, `edge` namespace) defines the allowed `hostname: "*.ai.example.com"` and the `allowedRoutes` namespace selector. Teams own only their `HTTPRoute`s.
</details>

<details>
<summary>5. If an `HTTPRoute` in `serving` cannot attach to a `Gateway` in `edge` (or reference a Service in `ops`), which `status` conditions tell you why?</summary>

Run `kubectl describe httproute <name> -n serving` and inspect `status.parents[].conditions`:
- **`Accepted: False`** (`NotAllowedByListeners`, `NoMatchingListenerHostname`): the Gateway's `allowedRoutes.namespaces` does not allow `serving`, or the route's `hostnames` do not match the listener hostname.
- **`ResolvedRefs: False`** (`RefNotPermitted`, `BackendNotFound`): the route references a Service in `ops`, and no `ReferenceGrant` in `ops` permits it.
</details>

<details>
<summary>6. Distinguish HTTP `502`, `503` and `504` from an Ingress or Gateway proxy.</summary>

- **502 Bad Gateway:** the gateway connected to a backend pod but got an invalid response or a TCP `RST`. The backend crashed mid-request, speaks plain HTTP where HTTPS or HTTP/2 is expected, or closed a keep-alive socket just as a request was sent.
- **503 Service Unavailable:** there are no healthy endpoints in the `EndpointSlice`. Either all pods fail readiness, or the selector does not match. Or the circuit breaker or pending-request limit (`maxPendingRequests`) tripped.
- **504 Gateway Timeout:** the request reached the pod, but no response arrived within `proxy-read-timeout` or `requestTimeout`.
</details>

<details>
<summary>7. How do you test an Ingress or Gateway route for `https://llm.example.com/v1/models` before updating public DNS?</summary>

Use `curl --resolve <host>:<port>:<LB-IP>`. It overrides DNS inside curl, so the TCP connection, the TLS SNI and the `Host` header all use the real hostname:

```bash
curl -vk --resolve llm.example.com:443:203.0.113.50 https://llm.example.com/v1/models
```

`curl -k -H "Host: llm.example.com" https://203.0.113.50/...` sets only the `Host` header. The TLS `ClientHello` then lacks `servername=llm.example.com`, so SNI routing fails.
</details>

<details>
<summary>8. How do you debug a `Certificate` stuck in `Ready: False` in `cert-manager`?</summary>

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

![How a pod gets its network](/img/tr/k8s-03/04-pod-network.jpg)

*Figure 5.13.1. Kubelet, runtime, CNI ADD, IPAM, veth pair, and pod-to-pod across nodes.*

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

### 3. Inspecting pod networking on a node

![Pod networking: what to check](/img/tr/k8s-03/10-pod-network-debug.jpg)

*Figure 5.13.2. Pod networking troubleshooting: CNI, IP, routes, overlay and MTU, with node-level inspection commands.*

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

### 4. Troubleshooting matrix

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

### Checkpoint questions (8)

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
<summary>4. Why do Pods with a misconfigured MTU succeed on `ping` and short `curl` health checks, but hang on `git clone`, `pip install` or TLS handshakes?</summary>

Short packets (a ping is about 84 bytes, and `GET /healthz` is about 200) are far below any MTU. Failures start with big packets, such as a TLS certificate chain or full 1,500-byte TCP segments. With Pod `eth0` at `mtu 1500` over a 1450 VXLAN path, the encapsulated packet reaches 1,550 bytes, and the underlay drops it. If a firewall blocks the PMTUD `ICMP Fragmentation Needed` message, the connection falls into a **PMTUD black hole**, and TCP stalls.
</details>

<details>
<summary>5. Why does `ping -M do -s 1422 <peer-pod-ip>` test a 1450-byte Pod MTU?</summary>

`-s 1422` sets the ICMP payload size, and `-M do` sets the `DF` (Don't Fragment) bit. Add the 8-byte ICMP header and the 20-byte IPv4 header: 1422 + 8 + 20 = **1450**. If `-s 1422` succeeds and `-s 1423` fails with `Frag needed and DF set (mtu = 1450)`, the end-to-end path MTU is confirmed as 1450.
</details>

<details>
<summary>6. Why do AI clusters use a dual-network architecture (primary CNI on `eth0` + secondary RDMA networks `net1..net8`) instead of running NCCL over the primary CNI?</summary>

1. **Overhead:** overlays, `veth` traversals, `iptables`, `conntrack` and kernel TCP/IP cannot deliver 400 Gb/s RDMA line rate. GPUDirect RDMA bypasses the host CPU and kernel stack through hardware queue pairs on the ConnectX NIC.
2. **Isolation and QoS:** `eth0` carries the control plane, kubelet heartbeats, DNS and API traffic. The rail fabric (`net1..net8`) carries 3.2 Tb/s of NCCL bursts over InfiniBand or RoCEv2. Separation means training bursts never starve heartbeats or trigger false `NotReady` evictions.
</details>

<details>
<summary>7. What causes a Pod to stick in `ContainerCreating` with `failed to allocate for range 0: no IP addresses available in range set` even with only 20 Pods on the node?</summary>

An IPAM leak in `host-local`, Calico or Whereabouts. The `containerd` or the node crashed before `CNI_COMMAND=DEL` finished for terminated sandboxes. That left stale reservation files in `/var/lib/cni/networks/<net-name>/`, or stale `IPAMBlock` or `ippools.whereabouts.cni.cncf.io` records in the API. Fix it by comparing the container IDs in those files with the live sandboxes from `crictl pods -q`, and removing the orphans. Or run `calicoctl ipam check --show-problem-ips`. Then move to a CNI version that supports `CNI_COMMAND=GC`.
</details>

<details>
<summary>8. Walk through diagnosing Pods on the SAME node that talk fine while Pods on DIFFERENT nodes cannot.</summary>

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

![NetworkPolicy: allow and deny](/img/tr/k8s-03/05-networkpolicy-model.jpg)

*Figure 5.15.1. How a NetworkPolicy selects pods, default allow versus default deny, from and to matchers, and the DNS egress trap.*

Without a policy, every pod can reach your model server. A `NetworkPolicy` closes that gap, but its rules are easy to misread. Think of a policy as a guest list. Pods that no list names can come in freely. But once a list names the model server, anyone not on a list is turned away. Lists from different teams add up. Nothing on one list ever removes a name from another.

A `NetworkPolicy` belongs to one namespace. It is additive, and it works from an allow-list. It selects pods with `podSelector` in its own namespace. A pod that no policy selects for a direction is **non-isolated** in that direction, which means all traffic is allowed. Once at least one policy selects the pod and lists that direction in `policyTypes`, the pod is **isolated** in that direction. Only the union of all the applicable policies gets through.

There are no deny rules and no ordering. Policies are stateful. Reply traffic for an allowed connection is allowed through connection tracking. A policy describes the direction in which the connection is started.

`policyTypes` always defaults to `Ingress`. It defaults to `Egress` only when the policy has egress rules. Set it explicitly. Enforcement belongs to the CNI, not to the API. With a CNI that does not support NetworkPolicy, such as plain Flannel or a basic bridge, the API accepts policies and silently ignores them.

Read the manifest in two halves. The ingress half decides who may reach the model. The egress half decides where the model may call. Two examples show how the `from` list is evaluated.

- A gateway pod in `edge` that calls vLLM on port 8000 matches both the namespace and the `app: gateway` label in the first `from` element, so it is allowed.
- An `app: debug` pod in `edge` fails the label check, and it is not inside `10.20.0.0/16`, so it is refused.

The `endPort` field makes ports 9000 to 9010 eleven ports in one rule.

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

Design guidance:

- Start with default-deny ingress everywhere, because that is the lowest-risk step. Then add default-deny egress, with explicit allowances for DNS, the API server, storage, registries and monitoring. Add egress only after audit mode shows what it would block.
- Roll out gradually. Calico staged policies, Cilium audit mode and Hubble show what would be blocked before enforcement starts.
- Manage the policies as code through GitOps, with `app`, `tier` and `team` labels and shared building-block policies. That gives a history of every widened allowance.
- Review policy changes like code. Ask which pods the policy selects, which new flow it allows, and whether it leaves the default deny in place.

### 2. Testing and debugging

![NetworkPolicy: debug a blocked connection](/img/tr/k8s-03/06-networkpolicy-debug.jpg)

*Figure 5.15.2. Debugging a blocked connection: both egress and ingress must allow it, and the CNI must enforce policy.*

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

### Checkpoint questions (8)

<details>
<summary>1. What does it mean that `NetworkPolicy` is "non-isolated by default", "isolated on selection", and "strictly additive"?</summary>

- **Non-isolated by default:** a pod is open until a policy selects it with `spec.podSelector` and lists `Ingress` (or `Egress`) in `policyTypes`. Until then, 100% of that direction is allowed.
- **Isolated on selection:** once even one policy selects the pod for `Ingress`, everything is denied except what a matching policy allows.
- **Strictly additive:** with three policies selecting one pod, the allowed traffic is the union (OR) of all three. Standard `networking.k8s.io/v1` has no deny rule, so one policy cannot override another's allow.
</details>

<details>
<summary>2. How do you write a policy that denies all Ingress and Egress in a namespace, vs. one that allows all Ingress?</summary>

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
<summary>3. What happens when you apply a `NetworkPolicy` on a cluster whose CNI (e.g. basic Flannel) does not implement a policy controller?</summary>

The API server accepts and stores the policy with no warning. The CNI silently ignores it, so all traffic stays open. Confirm that your CNI enforces NetworkPolicy, and run positive and negative connectivity tests in CI (`cyclonus` or `netshoot`) to prove that unauthorized connections are really dropped.
</details>

<details>
<summary>4. Why is `NetworkPolicy` "stateful", and why does an open TCP stream keep working after you apply `default-deny`?</summary>

`iptables` and `nftables` use `-m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT`. Cilium uses its `cilium_ct4_global` eBPF conntrack map. Policy is checked when a new connection starts, at the `SYN` or the first packet. The `conntrack` entry then lets later and return packets through. Because `ESTABLISHED` is checked before the policy chains, a long-lived TCP or gRPC connection opened before the deny keeps passing traffic until it closes, or until the entry is flushed with `conntrack -D`.
</details>

<details>
<summary>5. For Pod A (`ns-a`) to reach Pod B (`ns-b`) when BOTH are isolated, what must be true?</summary>

Each end is checked on its own. A's egress policies in `ns-a` must allow traffic to B on the port, and B's ingress policies in `ns-b` must allow traffic from A on that port. If either side denies it, the packet is dropped.
</details>

<details>
<summary>6. What breaks immediately when you apply `default-deny-all` with no allow rules, and what keeps working?</summary>

- **Breaks:** DNS (egress `UDP/TCP 53` to `kube-dns` or NodeLocal DNSCache), calls to `kube-apiserver`, object storage and other pods, and inbound traffic from ingress gateways or Prometheus scrapers.
- **Still works:** `kubelet` liveness, readiness and startup probes. They come from the pod's own node, and CNIs exempt local host-to-pod traffic.
</details>

<details>
<summary>7. Why can `default-deny` break an admission webhook pod (or `metrics-server`), and how do you fix it?</summary>

`kube-apiserver` calls webhooks and aggregated API servers from control-plane node IPs or `konnectivity-agent` pods. It does not call from a labelled pod in the webhook's namespace. A `default-deny-ingress` that allows only same-namespace pods makes webhook calls time out. With `failurePolicy: Fail`, that blocks API writes cluster-wide. Allow ingress to the webhook ports (`443`, `8443`, `9443`) from the control-plane node CIDR. In Cilium, use `fromEntities: [kube-apiserver, host, remote-node]`.
</details>

<details>
<summary>8. How do you use `cilium policy trace` and `iptables -L cali-tw-<iface> -v` to debug a blocked connection?</summary>

- **Cilium:** `cilium policy trace --src-k8s-pod edge:tester --dst-k8s-pod serving:vllm-0 --dport 8000/tcp` prints the numeric Security Identities. It lists every matching policy and ends with `Final verdict: ALLOWED` or `DENIED`. Pair it with `hubble observe --from-pod edge/tester --verdict DROPPED`.
- **Calico (`iptables` mode):** find the target's host `cali*` interface with `calicoctl get workloadendpoint -n serving`. Then run `sudo iptables -L cali-tw-<cali-iface> -n -v --line-numbers`, and watch the packet and byte counters on each rule and on the final `DROP` while you run `nc -vz <pod-ip> 8000`.
</details>
