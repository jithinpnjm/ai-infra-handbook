---
id: "ph-k8s-03"
title: "Services, DNS, Ingress, pod networking and NetworkPolicy"
sidebar_label: "3. Services and networking"
sidebar_position: 3
description: "Services and kube-proxy, CoreDNS and the ndots problem, Ingress and Gateway API, CNI and pod networking, NetworkPolicy."
---
# Services, DNS, Ingress, pod networking and NetworkPolicy

> **Purpose:** Build an end-to-end mental model of Kubernetes: API and desired state, scheduling, node execution, networking, storage, security and operations. This is the interview-level overview; use the full chapters for implementation detail.

## Interview quick pass

**Interview quick pass.** A Service gives a stable virtual IP and DNS name for a changing set of Pod endpoints. EndpointSlices hold the backend addresses; kube-proxy or an eBPF datapath programs forwarding. CoreDNS provides service discovery. Ingress or Gateway API exposes HTTP(S) routes through a controller and load balancer. CNI connects Pod network namespaces using veth/overlay/routing and may enforce NetworkPolicy. For failures, check selector → EndpointSlices → DNS → route/datapath → policy → application.

## 5.10 Services, endpoints and kube-proxy: the life of a Service

### 1. Service objects

Suppose a vLLM deployment serves requests from several pods, and those pods come and go all day. Clients cannot keep track of which pod IP is alive at any moment. A client that hard-codes one pod IP fails the first time that pod is replaced. A Service solves this. It is a stable virtual IP (ClusterIP) and DNS name that load-balances to a set of pods selected by labels. A Service is purely a *control-plane and kernel* construct. No process listens on the ClusterIP. The packet rewrite happens in each node's kernel, or in the CNI datapath.
That last point is the part people find hardest to believe, so it is worth a closer look. If you run `ss -tulpn` on a node, you will find no line for the ClusterIP, because no socket is bound to it. The address exists only as a set of rules that the kernel applies to packets. Think of a mail sorting office that changes the address on every letter before it leaves. The carrier never needs to know that the recipient moved. The office does the work, and the address on the envelope is only a label that the office recognizes.
$ kubectl edit deployment/alpaca-prod

### 2. EndpointSlices

Picture a Service with a few thousand pods behind it and a rolling update that replaces pods one at a time. Every replacement changes the list of addresses, and every node needs the new list before it can route traffic correctly. How the cluster stores that list decides how much work each change causes.
Every Service has endpoints, which track the pods behind it. The legacy Endpoints object holds one big list per Service, and that list does not scale. Each change rewrites and re-sends the whole list to every node. Think of it as a printed phone directory that has to be reprinted and mailed to every office whenever one person changes desks. The EndpointSlice object, the default since 1.21, shards endpoints into slices of up to 100 (configurable). Shards work like separate volumes of that directory, so one change reprints only one volume. Each endpoint in a slice carries its own fields:

### 3. kube-proxy

A pod calls a ClusterIP and waits, and the connection times out even though the Service looks correct on paper. Nothing listens on that address, so the answer has to come from the node itself. A ClusterIP has no process behind it, so the real work happens in the rules on each node. `kube-proxy` is the component that writes those rules. It runs on every node, as a DaemonSet or as a static pod. It watches Services, EndpointSlices and Node topology labels, and it programs the node's datapath so that ClusterIP:port traffic reaches a backend. In modern modes, it does not carry the traffic itself. The older userspace mode did, but modern modes only program rules. Think of `kube-proxy` as a clerk who keeps the routing table current, while the kernel is the one that moves each packet.
Its configuration lives in `KubeProxyConfiguration`, which is stored in the ConfigMap `kube-system/kube-proxy`. The top-level keys are `mode`, `clusterCIDR`, and the `iptables`, `ipvs` and `nftables` sections. Those sections hold `syncPeriod`, `minSyncPeriod`, `masqueradeAll`, `scheduler` and `strictARP`. Conntrack settings sit under `conntrack` (`maxPerCore`, `min`, `tcpEstablishedTimeout`, `tcpCloseWaitTimeout`). `nodePortAddresses` and `metricsBindAddress` complete the list. You do not need to memorize every key. When a setting seems to change behavior, this ConfigMap is the first place to look.

### 4. NodePort, LoadBalancer and traffic policies

A team has a Service that works inside the cluster, but a laptop on the office network cannot reach it. Something has to accept traffic at the edge of the cluster and hand it to the Service. NodePort and LoadBalancer are the two common answers, and they differ mainly in who opens the door.
#### NodePort path

### 7. Debugging Services

A user reports that the vLLM Service is slow, and nobody can say whether the fault is in DNS, the Service, kube-proxy or the pod. Guessing wastes time. Working from the top down narrows the fault quickly.
Work through the layers in order: **resolve → endpoints → rules → datapath → backend**. Each step narrows where the fault can be. Start with the Service and its endpoints, then check the client's DNS, then the node's rules, and only then the packets. The order matters because each layer depends on the one before it. If the Service has no ready endpoints, checking the packets first only shows you a dead end.

## 5.11 DNS and service discovery with CoreDNS

### 1. Records Kubernetes creates

Your application rarely works with raw IP addresses. It asks for a name such as `alpaca-prod`, and something has to turn that name into an address. DNS names follow `<name>.<namespace>.svc.<cluster-domain>`, and the cluster domain defaults to `cluster.local`. The DNS server is **CoreDNS**, the default since 1.13. It runs as a Deployment named `coredns` in `kube-system`, behind a Service named `kube-dns` whose ClusterIP is usually `10.96.0.10`. The name `kube-dns` is a legacy name that was kept on purpose.
CoreDNS watches the Kubernetes API for Services, `EndpointSlices`, Namespaces and, optionally, Pods. It answers authoritatively for the cluster domain, so it is the single source of truth for those names. Think of CoreDNS as a receptionist who keeps a copy of the company directory and updates it whenever someone joins or moves desks. Callers ask the receptionist, not the people themselves, and the receptionist's copy is what they get back.
```bash
kubectl run -it --rm dns --image=registry.k8s.io/e2e-test-images/jessie-dnsutils:1.3 --restart=Never -- sh
nslookup kubernetes.default
dig +short kubernetes.default.svc.cluster.local
dig +short SRV _https._tcp.kubernetes.default.svc.cluster.local
dig +short my-headless.ns.svc.cluster.local          # multiple A records
dig +short pod-0.my-headless.ns.svc.cluster.local
cat /etc/resolv.conf
```

### 2. Resolver behaviour inside pods

A pod that looks up `api.example.com` can send 8 or more queries before it gets an answer. The reason sits in the pod's `/etc/resolv.conf`. The kubelet writes that file according to `dnsPolicy`, and the table shows what each value produces.
`Default` is the one that surprises you, because it does not mean the default. It hands the pod the node's own resolver settings. Think of the policy name as a job title. `Default` sounds like the standard choice, but its job is narrower. The usual choice for a pod on the cluster network is `ClusterFirst`, which is the one the default setting gives you.

### 3. CoreDNS architecture

A single DNS query from a pod passes through several components before it gets an answer. The diagram shows that path, from the pod's resolver through NodeLocal DNSCache to CoreDNS and then to the upstream resolver. Follow one lookup of `alpaca-prod` from a pod to see how the parts work together. The resolver appends search domains. The query goes to the node-local cache if one exists, and a miss goes on to CoreDNS. The `kubernetes` plugin answers cluster names from its copy of the API data. Any other name goes to the `forward` plugin, which asks the upstream resolver.
CoreDNS is a chain of plugins. Each server block in the Corefile, which lives in the ConfigMap `kube-system/coredns`, defines zones and plugins. The plugins run in a fixed order that is set when CoreDNS is compiled. The order you write them in the file does not change that order. Think of the Corefile as a row of stations on a conveyor belt. A query moves through the stations in a fixed order, and each station either answers, passes the query on or leaves it alone.

### 4. Scaling and hardening

The first DNS outage many teams see happens when a big job starts. Thousands of pods begin together, each one looking up names, and CoreDNS, which was sized for normal traffic, falls behind. The fix is to plan that load before the job starts.
#### NodeLocal DNSCache

### 7. Debugging method

A pod reports that a name will not resolve. Before you change any config, work through the steps below in order, and stop at the first step that shows a fault. The order matters because each step rules out one layer. You start with the client's view, move toward the server, and only then look at the network and the kernel.
Step 1: begin by asking whether you are looking at a DNS failure at all. From the failing pod, run `getent hosts svc.ns` and `dig`. If `curl` works by IP while the name fails, the problem is DNS.

## 5.12 Ingress, load balancers and the Gateway API

### 1. Layers of load balancing

A request passes through several layers before it reaches your model. Each layer makes a different kind of decision, so knowing which layer acted tells you where to look. The diagram shows that path.
Notice that the 5% canary branch leaves the gateway for a separate Service, model-v2. Think of the edge as a building's security desk. The outer door only checks that someone is entering. The reception desk reads the name on the visitor's badge and sends them to the right office.

### 2. Ingress

Suppose one hostname has to reach a chat model while a second hostname reaches a different service. Something must read each request's host and path, then pick the right backend. In Kubernetes, that job belongs to an Ingress.
An **Ingress** declares L7 routing rules, and its API group and version is `networking.k8s.io/v1`. An **Ingress controller** does the actual work. It is a separate deployment that you install. The controller watches Ingress objects and configures a proxy from them. Kubernetes ships no controller by default. `IngressClass` selects which controller handles an Ingress, through `spec.ingressClassName`. Think of an Ingress as a list of instructions pinned to a board. The board does nothing by itself. The controller is the staff member who reads the board and acts on it.
```

Once the Secret exists, an Ingress object references it. Put simply, the Ingress points at the Secret by name, and the controller loads the certificate from that Secret. The Ingress lists each certificate together with the hostnames it should serve, as the `tls-ingress.yaml` manifest shows. If several Ingress objects name certificates for the same hostname, the behavior is undefined.

The `tls-ingress.yaml` manifest:

```

### 3. Gateway API

The Gateway API is the successor to Ingress. Think of it as the Ingress idea split into roles, so that each team edits only its own part. It is role-oriented, expressive, portable and extensible. It covers L4 and L7 traffic, and it also covers gateways for service meshes, which the project calls GAMMA. Its HTTP features reached GA in v1. The table lists each resource and the person who usually owns it. Put simply, the GatewayClass is the template, the Gateway is the building, and the routes are the signs that point visitors to rooms inside it.
Notice that each resource has a different owner. Put simply, the operator decides where traffic enters, and the developer decides where a request goes. Neither has to edit the other's object. The infrastructure provider names the controller, the cluster operator defines the Gateway, and the app developer writes the routes. The example below shows how these pieces fit together in a canary split and a redirect.

### 4. TLS and cert-manager

Suppose a certificate expires on a Friday night and the site goes down. Think of cert-manager as the reminder system that prevents that night from happening. cert-manager prevents that. It automates certificate issuance and renewal through custom resources. An `Issuer` or `ClusterIssuer` says where certificates come from, such as ACME and Let's Encrypt, Vault PKI, an internal CA, Venafi, or self-signed. A `Certificate` describes the certificate you want, and cert-manager stores the result in a Secret. Think of the Certificate as an order form and the Issuer as the shop. cert-manager fills in the form, collects the goods and puts them in the Secret. An annotation on an Ingress or Gateway, like `cert-manager.io/cluster-issuer`, creates the Certificate for you.
ACME gives you two ways to prove that you control a domain. HTTP-01 needs public reachability on port 80, works per host, and cannot issue wildcards. DNS-01 needs API credentials for your DNS provider. It supports wildcards and private clusters. Put simply, HTTP-01 proves control by serving a file on port 80, while DNS-01 proves control by writing a record in the domain's DNS.

### 7. Operating and debugging

When an on-call page says users see errors, start with the status code. Think of a request as a parcel on a route with several stops. The status code tells you which stop reported the problem. Each code points at a different layer of the request path. A request travels from DNS to an LB IP, through a node or load balancer, into a gateway pod, then to a Service and its endpoints, and finally to an app pod.
The table maps each status to its likely meaning and to the first thing you should check. Read the status code as a pointer to a layer, not as a diagnosis. A 502 says the backend answered badly, and it says nothing yet about why.

## 5.13 Pod networking under the hood: veth, bridges, routes and CNI plugins

### 1. The Kubernetes network model

Imagine a cluster where pods run on many nodes. Any pod still needs to reach any other pod directly, with no translation step in between. The model sets four requirements to make that work. It calls this the "IP-per-pod" model.
1. Every pod gets a unique IP in a cluster-wide address space. Containers in a pod share that IP.

### 2. Building pod networking by hand

Suppose a node runs two pods and you want to see what the CNI actually builds for them. You can reproduce the setup yourself, one primitive at a time. A pod's network namespace is a separate copy of the network stack, with its own interfaces, routing table, iptables and sockets. To connect that copy to the node, the CNI creates a **veth pair**. A veth pair is a virtual Ethernet cable: packets that enter one end come out the other. One end goes inside the namespace as `eth0`, and the other stays on the host.
The script below simulates two pods on one node. A bridge joins them, and their egress uses NAT. Read it top to bottom: it creates the namespaces and the bridge, adds one veth pair per pod, then tests pod-to-pod and egress traffic.

### 4. Implementation families (overview)

Suppose you are building a bare-metal GPU cluster on a leaf-spine fabric that your team controls. Nobody on the team has run a CNI before, and the network team wants to know which option to choose. The table below is the starting point for that conversation.
Every CNI makes different trade-offs, and the table compares them. Read across a row to see what a plugin gives you and what it leaves to you. Flannel is the simplest option and has no policy of its own. Calico and Cilium add rich policy, and Cilium needs a modern kernel to run.

### 7. Inspecting pod networking on a node

When a pod cannot reach something, work outward from the pod. Find its network namespace first. Then check the interfaces, routes and rules on each side of the veth pair, and trace the packets as they leave the node. The block below follows that order.

Here is how the first block reads in practice. Suppose `my-pod` cannot reach a pod on another node. The first command gives you the path of the pod's network namespace. You then run `ip -br addr` inside that namespace to check that `eth0` has the address you expect. Next you find the host side of the veth by matching the `ifindex` and `iflink` numbers. Each command answers one question: which namespace, which address, which host interface, which route, and where the packet goes next.

If you run Cilium, check its state with `cilium status`, `cilium endpoint list`, `cilium bpf endpoint list`, `hubble observe --pod ns/pod` and `cilium monitor --type drop`. If you run Calico, use `calicoctl node status` to see the BGP peers, then `calicoctl get workloadendpoint -o wide`, `ip route` to find `proto bird` routes, and the Felix logs. Find the pod's namespace before anything else, because every other command depends on it.

Here is how the first block reads in practice. Suppose `my-pod` cannot reach a pod on another node. The first command gives you the path of the pod's network namespace. You then run `ip -br addr` inside that namespace to check that `eth0` has the address you expect. Next you find the host side of the veth by matching the `ifindex` and `iflink` numbers. Each command answers one question: which namespace, which address, which host interface, which route, and where the packet goes next.

### 8. Troubleshooting matrix

Pod networking problems look alike from the outside, so start from the symptom you can see. Find the row that matches it, then run the check in the last column. A single symptom can have more than one cause, so the last column gives you the first check to run, not the only one. Work through the row, and if the check comes back clean, move to the next likely cause. Find the row that matches it, then run the check in the last column. The rows below cover the failures you are most likely to meet.
Match the symptom first, and only then run the check in the last column. If a large transfer stalls while small requests work, the MTU row is the one you should test first.

## 5.15 NetworkPolicy and the kernel: netfilter, conntrack and eBPF

### 1. The NetworkPolicy API

Suppose you want only the gateway to reach your model server. Without a policy, every pod in the cluster can reach it. A `NetworkPolicy` closes that gap, but its rules are easy to misread. So start with the key ideas.
Think of a policy as a guest list at a door. Pods that are not on any list may come in freely, but once a list names the model server, anyone not on it is turned away. A second list, written by a different team, may add more names. The door admits anyone who appears on at least one list. Nothing on a list ever removes a name from another list, and that single rule explains most of what follows.

### 2. Things NetworkPolicy does not do (and traps)

Imagine a platform team that applies a default deny on Monday. On Tuesday, the readiness probes on one node start failing, and nobody remembers changing the probe settings. The cause is a gap in what the policy covers, not a bug in the policy itself. This section lists the gaps that catch teams like that one.
NetworkPolicy has gaps, and several of them catch teams off guard. A policy set that looks complete can still leave a path open, or it can block a probe your platform depends on. The table lists the common traps, with a mitigation for each one.

### 3. How enforcement works in the kernel

When a packet leaves a source pod or arrives at a destination pod, the policy engine checks it in a fixed order. The diagram shows that order. The sections after it explain each stage in turn.
Read the diagram from the top, as you would trace a flow through it. An established flow is allowed straight away. A new connection goes through the admin policy first, then the namespace policy, and then the baseline policy when the pod is not isolated.

### 6. Testing and debugging

The method is simple to state. Define the exact flow: source pod, destination pod or IP, port and direction. Identify the applicable policies at both ends, predict the result, and then test it. The commands below follow that order, with Kubernetes checks first and then the tool for your CNI.
Take the flow from section 1 as an example. The source is a tester pod in `edge`, and the destination is the vLLM pod in `serving`, on TCP port 8000. Before you run anything, predict the answer. A flow from the `edge` gateway would be allowed, and a flow from the tester is not on the list, so it should be dropped. The test then tells you whether your prediction was right. If the two disagree, your mental model of the policy is wrong, and that is the thing to fix.

### 8. Common mistakes

Watch for these mistakes as you write your own policies. Most of them come from the same habit, which is trusting a policy file without checking what the cluster actually enforces. Each one below is cheap to check, and expensive to discover during an incident.
- Creating NetworkPolicies on a CNI that does not enforce them, then believing the cluster is segmented.

## What to be able to explain
- Trace a workload from `kubectl apply` through API validation, persistence, scheduling and kubelet/runtime execution.
- Explain how Pods, Deployments, Services, DNS, Ingress and CNI fit together.
- Diagnose Pending, CrashLoopBackOff, ImagePullBackOff, NotReady and unreachable Service symptoms methodically.
- Explain resource requests/limits, probes, storage claims and RBAC at a practical level.
