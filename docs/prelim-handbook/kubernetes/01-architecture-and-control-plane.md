---
id: "ph-k8s-01"
title: "Architecture, API server, etcd and controllers"
sidebar_label: "1. Architecture and control plane"
sidebar_position: 1
description: "Control-plane and node components, how a request becomes cluster state, etcd basics, controllers and the reconcile loop."
---

# Architecture, API server, etcd and controllers

## 5.3 Kubernetes architecture overview: components and what talks to what

### 1. The big picture

![Kubernetes architecture and control plane components](/img/linux-prelims/70a-k8s-architecture-control-plane.jpg)

*Figure: The big picture and the control plane components.*

Suppose a colleague says, "kubectl is timing out, so the cluster is down." That sentence hides several possible failures. The API server might be overloaded, etcd might be slow, or the network path might be broken. Only a map of the whole cluster lets you split that sentence into separate questions. Start with the diagram below. It shows every major part of a cluster and every link between them. Use it as your map while you read the rest of this chapter.

Two rules explain most of the architecture. Keep them in mind as you read the component sections, because almost every failure you meet will break one of them.

1. **The API server is the only component that reads and writes etcd.** Every other part talks to the API server instead: the scheduler, the controllers, the kubelets, kube-proxy, operators and `kubectl`. That gives you one place for authentication, authorization, admission, validation, defaulting, versioning and auditing. Think of the API server as the single front door of a bank. Every customer comes through it, and the vault behind it is never opened directly.
2. **Components do not call each other to say "do X".** They write desired state to the API as objects, then **watch** for the changes that matter to them and act to make reality match. Take the scheduler. It does not tell the kubelet to run a pod. It writes `spec.nodeName` into the Pod object. The kubelet watches for pods bound to its node, sees the change, and starts the containers. This decoupling is why Kubernetes tolerates component restarts and why it is extensible. A new component can join the system by watching the objects it cares about, without anyone editing the old components.

### 2. Control plane components

The control plane holds the cluster's state and makes its decisions. Each part has a narrow job, and this section covers them one at a time. Suppose `kubectl apply` hangs. Read this section as a list of suspects, and ask which one would make the hang look exactly like that.

#### kube-apiserver

Every request to the cluster goes through kube-apiserver. It is a horizontally scalable, stateless HTTPS server that listens on port 6443 by default. Stateless here means the server keeps no private data of its own, so you can run several copies behind a load balancer. It exposes the Kubernetes API as REST resources, grouped by API group and version, such as `/api/v1/pods` and `/apis/apps/v1/deployments`. Clients can also use `watch`, which streams change events over long-lived HTTP connections, or over WebSocket/HTTP2.

The server also runs streaming proxies for `exec`, `attach` and `portforward` to the kubelets. It serves aggregated APIs, such as metrics-server and custom API servers, plus discovery endpoints and OpenAPI. OpenAPI is the schema format that describes every field of every object, and tools use it to check your YAML.

Each request then passes through a pipeline. Think of it as a series of checkpoints at a border. Authentication (certs, tokens, OIDC, webhook) checks who you are. Authorization (RBAC, Node, webhook) checks what you may do. Admission runs next, with mutating, schema validation and validating steps, built-in plugins and webhooks included. Mutating admission can change the object, for example by adding a default. Validating admission can only accept or reject it. The object is then persisted to etcd and the response returns. **API Priority and Fairness (APF)** queues requests by flow, which protects the server from overload. A flow is a group of similar requests, such as all the writes from one controller. APF keeps one noisy client from crowding out everyone else.

kube-apiserver keeps objects in an in-memory watch cache. It serves most reads and watches from that cache rather than from etcd, which keeps the database from taking every read. Section 5.5 covers the details.

#### etcd

etcd is a distributed, consistent key-value store that uses Raft. Raft is a consensus algorithm, which is a method for several machines to agree on one sequence of writes even when some of them fail. Clients connect on port 2379, and peers connect on port 2380. It holds **all cluster state**. Objects are serialized as protobuf under keys shaped like `/registry/<group>/<resource>/<namespace>/<name>`, and leases and events live there too.

Quorum decides how many members can fail. A quorum is the smallest majority of members that must agree before a write counts. Take a 3-member cluster. Its quorum is 2 members, so one member can fail and the cluster still has a majority. A 5-member cluster tolerates 2 failures. Adding a fourth member raises quorum to 3, so a 4-member cluster still tolerates only 1 failure. That is why odd member counts are the standard. The extra member in a 4-member cluster costs you a machine and gives you no extra failure tolerance.

Performance depends most on three things: disk fsync latency, network latency between members, and database size. An fsync is the moment the disk confirms that data has reached durable storage, and etcd waits for that confirmation before it answers a write. A slow disk therefore slows every write in the cluster. Use SSD or NVMe disks. The default quota is 2 GiB, and the suggested maximum is 8 GiB. etcd is the single most critical stateful component in the cluster, so backups and restore drills are mandatory. Section 5.20 covers them.

Pick an odd number of members on fast disks, and treat backups and restore drills as required, not optional.

#### kube-scheduler

The scheduler watches for Pods that have no `spec.nodeName`. For each one, it runs two cycles. The **scheduling cycle** filters out nodes that cannot run the Pod, scores the survivors, and selects one. The **binding cycle** then writes a `Binding` to the API. Filtering is a yes-or-no test, such as "does this node have enough free GPUs?" Scoring is a ranking, such as "which of the remaining nodes is least full?"

The scheduler is plugin-based, built on the Scheduling Framework. Its extension points are `PreFilter`, `Filter`, `PostFilter`, which handles preemption, `Score`, `Reserve`, `Permit`, and `Bind`. Preemption means removing lower-priority pods to make room for a higher-priority one. An extension point is a place in the cycle where a plugin can run its own logic. It does not start containers. It also does not look at node runtime state beyond what the API provides: allocatable resources, labels, taints, volumes topology, and existing pods.

Here is a small worked example of the two cycles. Suppose a training pod asks for GPUs, and three candidate nodes exist. Node A has no free GPUs, so the Filter step removes it. Node B and node C both pass the filter. The Score step then ranks them. If node B has a fuller memory footprint and node C has more room, the scheduler prefers C. It then writes the binding for C, and nothing else happens until the kubelet on node C notices. Notice that the scheduler never checks whether the container image is already on node C. Image locality can be a scoring input, but the scheduler does not guarantee that the image is there.

Multiple schedulers can run side by side through `spec.schedulerName`. Volcano and a custom GPU-topology scheduler are two examples. A pod that names a scheduler is ignored by the others. Section 5.18 has the details.

Remember that the scheduler only decides and writes the binding. The kubelet does the starting. That split is the reason a scheduler outage leaves running pods alone, and it is also the reason a Pending pod with no events usually points at the scheduler.

#### kube-controller-manager

kube-controller-manager is one binary that runs many **controllers**. Each controller is a control loop for one kind of object. A control loop reads the current state, compares it with the desired state, and makes a small change. Examples include node lifecycle, which marks nodes NotReady and evicts pods, ReplicaSet, Deployment, StatefulSet, DaemonSet, Job, CronJob, EndpointSlice, Namespace, and ServiceAccount. It also covers PV/PVC binding and attach/detach, HPA, the garbage collector, which follows ownerReferences, TTL, and certificate signing, among others.

Controllers use **informers**, which list and watch resources and keep a local cache and work queues. A work queue holds the objects that need attention, so a controller handles each one in turn. Leader election makes sure only one instance is active at a time among the replicas. Section 5.6 covers the details.

Each controller runs its own loop, so find the one that owns the object you are debugging. A Deployment that never creates pods points at the Deployment or ReplicaSet controller. A Service without endpoints points at the EndpointSlice controller. Matching the symptom to the owning loop saves a lot of guessing.

#### cloud-controller-manager

The cloud-controller-manager separates out the cloud-provider logic. Its node controller reads cloud metadata and deletes nodes whose VM is gone. Its route controller handles routes, and its service controller creates cloud load balancers for `Service type=LoadBalancer`. It also handles volume integrations. Keeping this logic out of the core means the core does not need to know every cloud's API.

On bare metal or GPU clouds, this component may be absent. Tools such as MetalLB, kube-vip or a provider-specific controller may replace it. If you run on bare metal, check whether this component exists before you plan load balancing, because a `Service type=LoadBalancer` will otherwise stay pending forever.

### 3. Node components

![Kubernetes node components, ports and trust](/img/linux-prelims/70b-k8s-node-ports.jpg)

*Figure: kubelet, kube-proxy, the container runtime, and ports and trust between components.*

Suppose a node flips to `NotReady` in the middle of the night. The node is the place where pods actually run, so the components on it are the first suspects. Every worker node runs a small set of components next to the containers. Each one has a clear job, and together they keep the node working as part of the cluster.

- **kubelet**: The node agent. It registers the node and sends heartbeats as Lease objects in `kube-node-lease`, roughly every ~10 s, along with node status updates. A heartbeat is a small "I am still here" message, and the Lease object is a cheap way to deliver it without rewriting the whole Node. It watches pods bound to its node and its static pod manifests directory. It drives the runtime through CRI and mounts volumes with CSI node plugins. It also runs probes, manages cgroups and QoS, enforces eviction under pressure, and reports pod and node status. The kubelet serves an authenticated API on port 10250 for `exec`, `logs`, and metrics at `/metrics/cadvisor`. The kubelet is the component that is usually not a pod itself. It runs as a systemd service, because it must start pods.
- **Container runtime** (section 5.2): containerd or CRI-O, plus an OCI runtime.
- **kube-proxy** (or a replacement): programs Service virtual IPs on each node with iptables, IPVS or nftables rules (section 5.10). An eBPF CNI such as Cilium can replace it. eBPF is a way to run small verified programs inside the kernel, and Cilium uses it to do the Service routing that kube-proxy would otherwise do.
- **CNI plugin**: attaches pod network namespaces to the cluster network. It provides pod-to-pod connectivity and, optionally, NetworkPolicy (sections 5.13 to 5.15). It usually runs as a DaemonSet agent, with binaries under `/opt/cni/bin` and config in `/etc/cni/net.d`.
- **Node-level agents** are common in AI clusters. They include the NVIDIA device plugin or DRA driver, which advertises GPUs, and GPU Feature Discovery and NFD, which add labels. The DCGM exporter provides metrics. Others are node-problem-detector, log shippers, CSI node drivers, RDMA and SR-IOV device plugins, Multus for multiple network interfaces, and kata or sandbox runtime installers.

#### Inspecting Nodes (`Capacity` vs. `Allocatable` and `Conditions`) and `kube-system` (*Kubernetes: Up and Running* Chapter 3)

The *Kubernetes: Up and Running* book walks through the first commands every cluster operator runs after connecting `kubectl`. They are simple, and they answer the questions you will ask on the first day of any new cluster.

1. **`kubectl version` and the Version Skew Policy:** This command shows the client version (`kubectl`) and the control-plane version (kube-apiserver). Kubernetes publishes a version skew policy, and its numbers matter. Skew means the difference between component versions. `kubectl` may be within one minor version of kube-apiserver, in either direction. In an HA cluster, kube-apiserver instances may differ by at most one minor version during upgrades. kube-controller-manager, kube-scheduler, and cloud-controller-manager must not be newer than kube-apiserver, and they may be up to one minor version older. The kubelet may be up to 2 to 3 minor versions older than kube-apiserver, but never newer.
2. **`kubectl get nodes` and `kubectl describe nodes <node>` (`Capacity` vs. `Allocatable`):**
   - **`Capacity`**: The raw hardware the node OS reports, whether physical or virtual. That includes `cpu`, `memory`, `ephemeral-storage`, `pods`, and `nvidia.com/gpu`.
   - **`Allocatable`**: The part of those resources that is actually available for scheduling Pods. The formula is `Allocatable = Capacity - kube-reserved - system-reserved - eviction-threshold`, which the function `compute_node_allocatable()` in `code/part05/k8s_architecture_flow.py` models. Reserving CPU and memory keeps noisy user Pods from starving the node agent. `kube-reserved` covers the kubelet and containerd, and `system-reserved` covers `sshd`, `systemd`, and kernel daemons. Without these reservations, the node agent can starve and trigger a `NotReady` outage. Think of Capacity as the size of the dining room and Allocatable as the seats you are willing to sell, with a few kept back for the staff.
   - **Node `Conditions`**: `Ready` shows `True` when the node is healthy. It moves to `Unknown` after ~40s of missed heartbeats. The other conditions are `MemoryPressure`, `DiskPressure`, `PIDPressure`, and `NetworkUnavailable`.
3. **Core `kube-system` components** (`kubectl get pods --namespace=kube-system`): These include the control-plane static pods, such as `kube-apiserver-<node>`, `etcd-<node>`, `kube-controller-manager-<node>`, and `kube-scheduler-<node>`. Cluster DNS runs as a `coredns` or `kube-dns` Deployment behind a `kube-dns` Service. That Service resolves names in the form `<svc>.<ns>.svc.cluster.local`. Last, the `kube-proxy` DaemonSet runs one pod per node.

#### Reading one node with `kubectl describe nodes`

A node can look fine in a simple list and still behave oddly. The `describe` command shows what one node is doing. Reading it is a skill, so it is worth walking through each block. The example here is a node named `kube1`:

```
$ kubectl describe nodes kube1
```

Read the output from top to bottom. The labels come first and give you the basics. In this example, `kube1` runs Linux on an ARM processor. Labels are what `nodeSelector` and affinity rules match against when a pod asks for a particular kind of hardware.

The `Conditions` block answers one question: is this node healthy? Every pressure check reads `False`, and `Ready` reads `True`. That means a node with enough disk and memory that reports healthy to the Kubernetes master. The network reason, `FlannelIsUp`, names the network plugin the node uses. A pressure condition set to `True` is a warning that the kubelet is short of that resource and may start evicting pods, so it is worth checking first when pods vanish.

The `Capacity` block shows what the machine offers. The example node reports `cpu: 4`, `memory: 882636Ki`, and `pods: 110`. Its `Allocatable` block matches the same values, and the `alpha.kubernetes.io/nvidia-gpu` count is `0`. When the two blocks match exactly, nothing has been reserved for the host, which is the situation the reservation settings in the earlier section are meant to prevent.

The system section lists the software on the node. It covers the container runtime, the kubelet, kube-proxy, the Linux kernel, and the Pod address range. The example node runs `containerd://1.4.12`, with `Kubelet Version` and `Kube-Proxy Version` both at `v1.22.4`. A quick glance at these lines tells you whether the node is running the versions you intended, which matters after any upgrade.

The last section lists the Pods running on the node. The example shows three, including `kube-dns`, which asks for `260m` of CPU and `140Mi` of memory. Each Pod gets two numbers for each resource: a request and a limit. A request is guaranteed to be present on the node. A limit is the most the Pod can consume. When the limit is higher than the request, the extra is supplied on a best-effort basis and is not guaranteed.

Read the `Allocated resources` totals the same way. They can go over 100 percent, which means the node is overcommitted. The scheduler checks requests when it places pods, while limits can add up to more than the node has. That gap is overcommitment. It works only while the pods do not all burst at the same moment, which is why a node can look fine until a busy hour arrives. Compare those totals with the `Allocatable` values so you know how much room the node really has.

#### kube-proxy and DNS in practice

Two cluster components make Services usable. The first is the Kubernetes proxy, which routes traffic to load-balanced Services. It has to run on every node. Many clusters run it as a DaemonSet, which a later chapter covers. A DaemonSet is a controller that makes sure one copy of a pod runs on every node. Check it with:

```
$ kubectl get daemonSets --namespace=kube-system kube-proxy
```

A DaemonSet is a little different from a Deployment. You do not pick a replica count. The controller decides how many pods to run from the number of nodes that match, so a new node gets a kube-proxy pod automatically. That is why DESIRED moves up when you add a worker.

In the example output, the DESIRED, CURRENT, READY, UP-TO-DATE, and AVAILABLE columns all read `5`. Read those columns as a quick count. DESIRED is how many copies should run, and AVAILABLE is how many are actually serving. When they match, the proxy is healthy everywhere. Your cluster may name the DaemonSet differently, or skip it entirely. Either way, the kube-proxy container should run on every node.

The DNS server gives names and discovery to the Services in the cluster. It runs as a replicated service, so a large cluster can run more than one copy. A Deployment manages those copies, and its name may be `coredns` or another variant:

```
$ kubectl get deployments --namespace=kube-system core-dns
```

The example output shows one copy desired and one available. A Service load-balances across the DNS copies, so any pod that asks for a name is spread across them:

```
$ kubectl get services --namespace=kube-system core-dns
```

The example DNS Service has the cluster address `10.96.0.10`. Any container in the cluster has that address written into its `/etc/resolv.conf` file. If you open a shell in a running container, you can check that file yourself. It is the quickest way to confirm which DNS address a container uses. When an app says "host not found" but the Service exists, this file is the first thing to read.

### 4. Ports and trust

Suppose a firewall team asks which ports to open between the control plane and the workers. Opening everything is the wrong answer, and so is opening nothing. This table lists the ports each component listens on and how it checks identity. Read it before you open anything in a firewall, because each row tells you who should be allowed to connect.

| Component | Port(s) | Authn/z | Notes |
|---|---|---|---|
| kube-apiserver | 6443 (HTTPS) | Client certs, tokens, OIDC | Front with a load balancer for HA; API access control is the cluster's security boundary |
| etcd | 2379 client, 2380 peer | mTLS | Only API servers should be clients; restrict network access; encrypt secrets at rest in etcd via API server `EncryptionConfiguration` |
| kubelet | 10250 (HTTPS), 10248 healthz (local), read-only 10255 (disabled by default) | Webhook authn/z against the API server | Disable anonymous auth; the API server → kubelet connection must be mutually authenticated |
| kube-scheduler | 10259 (HTTPS metrics/health) | Delegated authn | |
| kube-controller-manager | 10257 (HTTPS) | Delegated authn | |
| kube-proxy | 10256 (healthz), 10249 (metrics) | | |
| NodePort Services | 30000-32767 on all nodes | | Firewall appropriately |
| CoreDNS | 53 TCP/UDP, 9153 metrics | | |

Everything inside the control plane talks over TLS. TLS is the encryption that also proves each side's identity with a certificate. Certificates come from kubeadm or your installer, which section 5.21 covers. The API server is also a client of two other components: it connects to kubelets for logs and exec, and it connects to etcd. Start with the etcd and kubelet rows, since their notes ask for the tightest access. etcd holds every secret in the cluster, and the kubelet can run commands inside every container on its node, so a reachable port on either one is a serious exposure.

### 5. The declarative object model

![Declarative model, kubectl apply flow, HA and add-ons](/img/linux-prelims/70c-k8s-declarative-apply-ha.jpg)

*Figure: The declarative object model, from kubectl apply to a running container, HA and add-ons.*

Every API object follows the same outline. It carries `apiVersion` and `kind`, plus `metadata` with a name, namespace, uid, labels, annotations, ownerReferences, finalizers, resourceVersion and generation. The `spec` holds the desired state, which users and controllers write. The `status` holds the observed state, which controllers and the kubelet write. Several properties make this model work.

Suppose a Deployment shows 3 desired and 2 ready. Nothing is broken in the YAML, but something is not catching up. The model below explains where to look.

- **Level-triggered reconciliation**: Controllers compare the *current* state with the *desired* state and act on the difference. They do not react to individual events. If a controller misses an event, the next resync still finds the difference. That is why Kubernetes self-heals after a controller restarts. Resync is a periodic full comparison, and it is the safety net under every watch.
- **Watches**: A client lists resources once, then streams changes from a `resourceVersion`. A resourceVersion is a number that marks a point in the history of the object. Informers keep local caches, so controllers rarely call the API server directly.
- **Optimistic concurrency**: Each update carries a `resourceVersion`. If the object has changed since you read it, the server rejects your write with a 409 Conflict, and the controller retries. Think of it as two people editing a shared document. The second save is refused, so neither person overwrites the other without knowing. **Server-side apply** tracks field ownership in managedFields, so actors avoid conflicts with each other.
- **Ownership and garbage collection**: `ownerReferences` link each dependent to its owner, such as a Pod to its ReplicaSet and a ReplicaSet to its Deployment. Deleting an owner deletes its dependents, using the foreground, background or orphan policy. **Finalizers** hold up deletion until a controller cleans up external resources.
- **Labels and selectors** loosely couple objects. Services select Pods, ReplicaSets select Pods, and NetworkPolicies select Pods. Scheduling uses node labels too. Because the link is a label rather than a stored reference, you can move a Service to new Pods just by changing labels.
- **Namespaces** split names, RBAC and quotas into separate parts. Some resources have no namespace and are cluster-scoped: Nodes, PersistentVolumes, StorageClasses, CRDs and ClusterRoles.
- **Events** are best-effort, short-lived records. They expire after a default TTL of 1 h, and they help with troubleshooting. Read them with `kubectl describe` or `kubectl get events --sort-by=.lastTimestamp`. Because they expire, read them soon after an incident, not the next morning.

Here is how the Deployment example plays out, one controller at a time. The Deployment controller sees that the ReplicaSet exists and matches the Deployment's template, so it has nothing to change. The ReplicaSet controller sees that the desired count is 3 and that only 2 Pods exist, so it creates the missing Pod and waits. The scheduler sees one new Pod with no node name and places it. The kubelet on the chosen node starts the container, then reports Ready. Only after that does the EndpointSlice controller add the new Pod's address to the Service. Each step is correct on its own. The one that is still "behind" is the one whose status has not caught up with its spec, and that is the step to inspect.

When an object misbehaves, compare its `spec` with its `status`. The gap between them shows what the controllers have not done yet. In the Deployment example, the spec says 3 and the status says 2, so the question becomes which controller owns the missing pod, and what it reported.

### 6. From `kubectl apply` to a running container

A teammate runs `kubectl apply` and asks, "Where does my pod actually come from?" The honest answer is a relay of several components, and none of them calls the others directly. The diagram follows one Deployment from your terminal to a running container. Read it as a relay. Each component picks up work from the API server and writes its result back.

Follow the arrows in order, and notice that the arrows always point at the API server, never between two workers. The kubelet does not hear from the scheduler. It hears from the API server that a pod now has its node name. That one detail is what lets you debug a stuck pod by looking at the object's state, not by guessing which component to call.

You can watch this flow live. Run `kubectl get events -w` and `kubectl get pods -w -o wide` to see the events and the Pod states change. To see the individual REST calls, add verbosity with `kubectl apply -f x.yaml -v=8`. You can also count API requests with `kubectl get --raw /metrics | grep apiserver_request_total`. Use the `-v=8` output to match each REST call to a step in the diagram. Once you can match them, a stuck pod tells you its own story: the last step that happened is the step before the one that is stuck.

### 7. High availability and failure behaviour

Suppose the on-call phone rings at night and says that one API server is down. Is that an outage? The answer depends on the layout and on which part failed. This section covers the layouts first, then what happens when each part fails.

#### Topologies

- **Stacked etcd**: etcd runs as static pods on the same control-plane nodes. kubeadm uses this layout by default, with 3 nodes. It is simpler, but losing a node loses one API server and one etcd member together.
- **External etcd**: etcd runs on dedicated nodes. That gives you more isolation and independent scaling, but you have more machines to operate.
- **API endpoint**: A load balancer sits in front of N API servers. It can be a cloud LB, HAProxy with keepalived, kube-vip, or DNS round-robin with health checks. This is the address that `controlPlaneEndpoint` refers to. Nodes and users connect to the LB address, so they never need to know which API server is alive.
- **Scheduler and controller-manager**: Both run on each control-plane node. Leader election, which uses Lease objects in `kube-system`, keeps one instance active and the others on standby. Failover takes about 15 s.
- **Managed control planes** come from providers such as GKE, EKS, AKS, and CoreWeave or Nebius managed Kubernetes. The provider operates the API server and etcd. You run the nodes and add-ons.

#### What fails and what happens

Use this table to see what each failure costs and what you would notice first. Read each row as a question: if this part stopped, what would still work, and what would the first alarm look like?

| Failure | Effect | Detection |
|---|---|---|
| One API server down | LB removes it; clients retry; no outage if ≥2 | LB health checks; `apiserver_up` |
| All API servers down | Existing pods keep running (kubelet and runtime continue); no scheduling, scaling, deployments, no `kubectl`; kube-proxy keeps existing rules; node leases expire after ~40 s and, after the eviction timeout (5 min default via taints), pods may be evicted when the API returns and nodes look NotReady | Alerts on API availability |
| etcd loses quorum | API becomes read-only/unavailable (writes fail); cluster state frozen; recovery from backup or member replacement | `etcd_server_has_leader`, `etcd_server_leader_changes_seen_total` |
| etcd slow disk | API latency spikes, leader elections, controller timeouts, `apply` slow | `etcd_disk_wal_fsync_duration_seconds` |
| Scheduler down | Pending pods stay Pending; existing pods unaffected | Pending count, scheduler leader metric |
| Controller-manager down | No new ReplicaSet pods, no node failure handling, no endpoint updates | `workqueue` metrics; leader lease |
| Kubelet down on a node | Node goes NotReady after `node-monitor-grace-period` (40 s); pods stay running on the node but are marked for eviction after tolerations expire (300 s) | Node conditions |
| CoreDNS down | In-cluster name resolution fails (many apps appear down) | CoreDNS metrics, probe |
| CNI agent down | New pods cannot get networking; existing pod networking may continue | Pod events |

Work the kubelet row with numbers. The node goes NotReady after 40 s. Its pods are then marked for eviction once the 300 s toleration runs out, which is 40 s + 300 s = 340 s after the heartbeats stop. A toleration is the permission a pod carries to stay on a node despite a taint, and the 300 s is the default permission window. The arithmetic matters during an incident, because it tells you when the evictions will start, not just that they will.

Here is what an on-call engineer typically sees when a single worker's kubelet stops. First, the node's heartbeats stop arriving, and nothing alarms yet, because the controller waits out the grace period. Then the Ready condition flips to Unknown and the node takes the unreachable taint, which is when the first alert usually fires. Pods that tolerate that taint keep running for the toleration window. By default, most pods get that toleration added for them, so they wait. A pod that explicitly opts out of the toleration is evicted at once. Finally, when the window closes, the remaining pods are marked for eviction and their replacements are created on healthy nodes. A training job that uses gang scheduling will see one worker disappear, and the whole job is affected even though only one machine failed. Knowing this order lets you decide quickly whether to wait for the node or to act.

The main lesson is this. Running workloads do not depend on the control plane being up. Only changes do. That is why a control plane outage during a multi-day training run is often survivable, while a node-level or network-level failure is not. When you plan maintenance, treat control plane outages and node failures as different risks, with different runbooks and different alarms.

### 9. Add-ons required for a functioning cluster

You build a fresh cluster, the control plane looks healthy, and the nodes stay NotReady. The cause is usually a missing add-on, not a broken core component. A bare control plane with kubelets is not enough. Your cluster needs these add-ons:

1. **CNI**: Without it, nodes remain NotReady.
2. **CoreDNS**, which provides cluster DNS (section 5.11).
3. **kube-proxy**, or an eBPF replacement, which handles Services.
4. **CSI drivers and StorageClasses**, which handle persistent volumes.
5. **Metrics-server**, which powers `kubectl top` and the HPA.
6. **An Ingress or Gateway controller and a load balancer implementation** (section 5.12). You can use MetalLB or a cloud load balancer.
7. **Monitoring and logging stacks**, covered in section 5.24.
8. **cert-manager, a policy engine and backup tooling**, as your cluster needs them.
9. **For AI clusters**, the list grows. It includes the NVIDIA GPU Operator, which provides drivers, the container toolkit, the device plugin, the DCGM exporter and the MIG manager, or the equivalent from your provider. The Network Operator covers RDMA, Multus, SR-IOV and secondary networks. Kueue, Volcano and JobSet handle batch scheduling. KubeRay, the Kubeflow Training Operator and the MPI Operator run distributed jobs. You also need storage clients for parallel file systems, topology-aware scheduling, and observability for GPUs. Parts 11 to 17 cover these topics.

Start with the CNI, since nodes stay NotReady without it. The other items can wait a little, but a node with no network plugin cannot run any pod at all, so it is the first thing to fix.

### 14. Common mistakes

These mistakes come up often, so check your design against them. Most of them come from one wrong picture of the cluster, so when you catch one, ask which of the two rules from section 1 it breaks.

- Thinking components call each other directly. You then debug by hunting for a command, when you should look at object state, events and watches.
- Assuming a control plane failure kills workloads, or assuming workloads keep running forever when nodes lose connectivity. Taint evictions will catch them in the second case.
- Running a single control-plane node, or two etcd members. Neither gives you a quorum benefit.
- Putting etcd on slow disks, or sharing control-plane nodes with heavy workloads.
- Exposing kubelet or etcd ports broadly, or leaving anonymous auth on.
- Treating the Kubernetes API as a database for high-churn data, such as huge Events, thousands of tiny objects, or giant ConfigMaps.
- Forgetting the cluster add-on requirements (CNI, DNS, metrics) in a "minimal" design.
- Not planning for burst load from large batch jobs, which hits APF and scheduler throughput.

### 15. Interview angles

Interviewers often ask questions like these. Each one asks you to trace the system, not just name its parts. A good answer walks the path in order and names the component at each step, because the order is what shows you understand the design.

- "Walk through what happens when you create a Deployment." Cover the API, etcd, the controllers, the scheduler, the kubelet, the runtime and CNI.
- "Which components talk to etcd? Why only the API server?"
- "What happens to running pods if the control plane goes down?"
- "How does leader election work for the scheduler and controller manager?"
- "Explain level-triggered reconciliation and why informers/watches are used."
- "How do you make the control plane highly available? Stacked vs external etcd?"
- "What are the extension points of Kubernetes? Give GPU-specific examples."
- "How would you scale the control plane for 5,000 GPU nodes and bursts of thousands of pods?"

### Checkpoint questions (20)

<details>
<summary>1. In *Kubernetes: Up and Running* Chapter 1, what three properties of Kubernetes drive high engineering velocity (and low MTTR)?</summary>

1. **Immutability:** You do not change live servers in place with ad-hoc scripts, because that causes undocumented configuration drift. You build changes into immutable container images instead. Rolling back then means redeploying the previous image tag or digest.
2. **Declarative configuration:** You declare the desired end state, such as `replicas: 3` and `image: vllm:v2`, rather than a sequence of steps. If an upgrade fails, reverting the declarative YAML in Git restores the previous state automatically.
3. **Online self-healing systems:** Controllers watch live state all the time. They replace crashed pods, reschedule workloads off failed nodes, and keep replica counts at the desired level without a person stepping in.
</details>

<details>
<summary>2. What are the two foundational communication rules of the Kubernetes architecture?</summary>

1. **Only `kube-apiserver` reads and writes `etcd`:** Every other part, including kube-scheduler, kube-controller-manager, kubelet, kube-proxy, operators and `kubectl`, talks only to kube-apiserver. Nothing talks to etcd directly. That gives you one checkpoint for authentication, RBAC authorization, admission control, schema validation, optimistic concurrency and audit logging.
2. **Coordination through API state and watches, with no direct imperative calls:** The scheduler does not connect to the kubelet to say "start this pod." It writes `spec.nodeName` to the Pod object in kube-apiserver. The target kubelet finds that binding through its watch stream.
</details>

<details>
<summary>3. Walk through the request pipeline inside `kube-apiserver` when a client sends `POST /api/v1/namespaces/default/pods`.</summary>

1. **API Priority and Fairness (APF):** Sorts the request into a flow, using `FlowSchema` and `PriorityLevelConfiguration`. That stops noisy clients from starving critical system traffic and node heartbeats.
2. **Authentication (AuthN):** Checks who the caller is. The caller might present an X.509 client certificate, a ServiceAccount JWT token, an OIDC token, or a webhook.
3. **Authorization (AuthZ):** Checks whether that identity may perform `create` on `pods` in `default`. RBAC, the Node authorizer, or a webhook can make that decision.
4. **Mutating admission:** Runs built-in mutating plugins, such as `DefaultStorageClass` and ServiceAccount token injection. Then it runs external `MutatingAdmissionWebhook`s, which can inject sidecars, add defaults, or set `runtimeClassName: nvidia`.
5. **Object schema validation:** Checks the mutated object against the OpenAPI v3 schema.
6. **Validating admission:** Runs `ValidatingAdmissionPolicy` (CEL expressions) and external `ValidatingAdmissionWebhook`s.
7. **Persistence and watch fan-out:** Serializes the object to etcd, using Protobuf for built-in types and JSON for CRDs. The server then updates the in-memory watch cache and returns `201 Created` to the client.
</details>

<details>
<summary>4. How does `etcd` store Kubernetes objects, and why is a 4-member `etcd` cluster worse than a 3-member cluster?</summary>

- **Storage format:** etcd stores each object under a key in the form `/registry/<resource_type>/<namespace>/<name>`, such as `/registry/pods/default/train-0`. It uses the Raft consensus algorithm. Every write must be committed to the Write-Ahead Log (`WAL`) on a strict majority of members. That majority is the quorum, which equals $\lfloor N/2 \rfloor + 1$.
- **3 vs. 4 vs. 5 members:**
  - **3 members:** Quorum is 2, so the cluster tolerates **1** member failure.
  - **4 members:** Quorum is 3. The cluster still tolerates only **1** member failure, while it adds write replication overhead and a higher probability that 2 members fail (4 nodes instead of 3).
  - **5 members:** Quorum is 3, so the cluster tolerates **2** member failures.
Always run an **odd number** of etcd members, 3 or 5, on dedicated low-latency NVMe disks.
</details>

<details>
<summary>5. Trace the exact chain of controllers and components from `kubectl apply -f deployment.yaml` to a running container on a worker node.</summary>

1. **`kubectl` to kube-apiserver to etcd:** The request persists the Deployment object with `spec.replicas = 3`.
2. **Deployment controller** (inside kube-controller-manager, watching Deployments): It notices the new Deployment and creates a **ReplicaSet** object on kube-apiserver.
3. **ReplicaSet controller** (watching ReplicaSets and Pods): It sees 0 existing Pods against 3 desired, so it creates **3 Pod objects** (`phase: Pending`, `spec.nodeName: ""`) on kube-apiserver.
4. **kube-scheduler** (watching unbound Pods where `spec.nodeName == ""`): It runs the Filter and Score plugins across candidate nodes, then writes a **Binding** (`spec.nodeName = "gpu-node-01"`) to kube-apiserver.
5. **kubelet on gpu-node-01** (watching Pods with `spec.nodeName == "gpu-node-01"`): It calls containerd through CRI. The calls run in this order: `RunPodSandbox`, CNI network setup, `PullImage`, `CreateContainer`, and `StartContainer`. The kubelet then runs probes and patches the Pod status (`phase: Running`, `Ready: True`, `podIP`) back to kube-apiserver.
6. **EndpointSlice controller:** It sees that the Pod is Ready and adds its `podIP` to the matching Service EndpointSlices.
</details>

<details>
<summary>6. Why is `kubelet` run as a host `systemd` service rather than a Pod, and how do Control-Plane Static Pods work in `kubeadm`?</summary>

- **Why the kubelet is a systemd service:** The kubelet is the agent that starts Pods on the node. If it ran as a normal scheduled Pod, you would hit a chicken-and-egg bootstrap deadlock.
- **How static pods work:** Even before kube-apiserver or etcd exists, the kubelet watches a local directory on the host, **`/etc/kubernetes/manifests/`**. Any Pod YAML placed there, such as `etcd.yaml`, `kube-apiserver.yaml`, `kube-controller-manager.yaml` or `kube-scheduler.yaml`, is started directly by the local kubelet through CRI. That is how kubeadm bootstraps the control plane itself. Once kube-apiserver is up, the kubelet creates read-only **mirror Pods**, such as `kube-apiserver-<node>`, in `kube-system`, so they appear in `kubectl get pods`.
</details>

<details>
<summary>7. In *Kubernetes: Up and Running* Chapter 3, what is the difference between a Node's `Capacity` and `Allocatable` in `kubectl describe node`, and why does it matter?</summary>

- **`Capacity`:** The total hardware resources detected on the machine, such as `64` CPU cores, `512Gi` RAM, and `8` `nvidia.com/gpu`.
- **`Allocatable`:** The resources the scheduler may hand out to Pods. `Allocatable = Capacity - kube-reserved - system-reserved - eviction-threshold`
If you leave `kube-reserved` (for the kubelet and containerd) and `system-reserved` (for `sshd`, `systemd` and the kernel) unset, Pods can take all of the host CPU and RAM. The kubelet then misses heartbeats, and the node flips to NotReady. GPUs (`nvidia.com/gpu`) are not consumed by host daemons, so GPU Allocatable equals GPU Capacity (8) whenever the NVIDIA device plugin is healthy.
</details>

<details>
<summary>8. What are the default ports for `kube-apiserver`, `etcd`, `kubelet`, `kube-scheduler`, `kube-controller-manager`, and `NodePort` Services?</summary>

- **kube-apiserver:** TCP **6443** (HTTPS)
- **etcd:** TCP **2379** (client API) and **2380** (peer-to-peer Raft replication)
- **kubelet:** TCP **10250** (authenticated HTTPS API for logs, exec, and metrics) and **10248** (localhost `/healthz`)
- **kube-scheduler:** TCP **10259** (HTTPS metrics and health)
- **kube-controller-manager:** TCP **10257** (HTTPS metrics and health)
- **NodePort Services:** TCP and UDP **30000–32767** on all nodes.
</details>

<details>
<summary>9. In which cases does `kube-apiserver` initiate an outbound connection TO a worker node's `kubelet` (`:10250`)?</summary>

Normally, the kubelet connects outbound to `kube-apiserver:6443`. The direction reverses when a user runs `kubectl logs <pod>`, `kubectl exec -it <pod> -- ...`, `kubectl attach`, or `kubectl port-forward`. It also reverses when a user runs `kubectl proxy` to reach a node or pod endpoint. In each case, kube-apiserver acts as a client and connects to the target node's kubelet on port `10250`. In some setups, the path runs through `konnectivity-agent` tunnels, which apply when the control plane and workers are separated by NAT or firewalls.
</details>

<details>
<summary>10. What is the difference between `spec` and `status` on a Kubernetes object, and why is `/status` a separate API subresource?</summary>

- **`spec`:** The desired state, set by the user or a higher-level controller. Updating `spec` increments **`metadata.generation`**.
- **`status`:** The observed state, reported by the controller or kubelet that reconciles the object. `status.observedGeneration` records which `metadata.generation` the controller has processed.

`/status` is a separate REST subresource, at `PUT /api/v1/namespaces/.../pods/<name>/status`. That split lets RBAC grant the kubelet or an operator permission to update `status` without letting it change `spec`. It also stops a `kubectl apply` on `spec` from overwriting `status`.
</details>

<details>
<summary>11. Explain Level-Triggered vs. Edge-Triggered reconciliation and how SharedInformers work inside controllers.</summary>

- **Edge-triggered:** Reacts only to a discrete transition event, such as "Pod X just crashed." If the controller was restarting when that event fired, the change is missed for good.
- **Level-triggered (the Kubernetes model):** Compares the entire current state with the desired state, such as "the ReplicaSet wants 4 Pods; 3 exist; create 1." If an event is dropped during a network blip or a restart, the next periodic relist or reconcile still converges to the right state.
- **SharedInformer architecture:** A `Reflector` runs LIST at `resourceVersion` and streams WATCH. Events pass through a `DeltaFIFO` into a thread-safe local in-memory **`Indexer`/`Store` cache**. Resource event handlers enqueue only the `namespace/name` key onto a rate-limiting **`WorkQueue`**, which worker goroutines process.
</details>

<details>
<summary>12. How does Optimistic Concurrency Control (`metadata.resourceVersion` and HTTP `409 Conflict`) work in Kubernetes?</summary>

Every object stored in etcd carries a monotonically increasing **`metadata.resourceVersion`**, which maps to the etcd key's `mod_revision`. Say a client reads an object at `resourceVersion: "5012"`, changes it, and sends a `PUT`. kube-apiserver checks whether the object in etcd still has `resourceVersion == "5012"`. If another actor changed it in the meantime, so that it now reads `"5013"`, kube-apiserver rejects the stale write with **HTTP `409 Conflict`**. The controller then re-reads the latest version from its informer cache, re-applies its change, and retries.
</details>

<details>
<summary>13. Compare `ownerReferences` and `finalizers` during object deletion.</summary>

- **`metadata.ownerReferences` (garbage collection):** Points from a child object, such as a Pod, to its parent owner, such as a ReplicaSet. When the parent is deleted, the garbage collector controller deletes all children, following the deletion propagation policy: `Background`, `Foreground`, or `Orphan`.
- **`metadata.finalizers` (pre-deletion hooks):** Suppose you run `kubectl delete pvc data` on an object whose finalizers list is not empty, such as `["kubernetes.io/pvc-protection"]`. kube-apiserver does not delete the object from etcd. It sets **`metadata.deletionTimestamp`** and puts the object into a terminating state. The responsible controller sees the timestamp, cleans up external resources or waits for Pods that mount the PVC to exit, and removes its string from `metadata.finalizers`. When the list is empty, kube-apiserver removes the object from etcd.
</details>

<details>
<summary>14. What happens to already-running GPU training Pods if all `kube-apiserver` instances (or `etcd`) go down?</summary>

**Already-running Pods keep executing.** The container processes are managed locally by `containerd-shim-runc-v2` and the kubelet. The existing iptables, IPVS or eBPF networking rules stay programmed in the node kernels. So an in-progress multi-node NCCL training job keeps running. While the API server is down, though, no new Pods can be scheduled. Crashed Pods that need a controller to replace them are not recreated. kubectl commands fail, and autoscalers and operators cannot act.
</details>

<details>
<summary>15. Trace the exact timeline when a worker node's `kubelet` stops heartbeating (or the node loses network connectivity to the control plane).</summary>

1. **`T + 0s` to `10s`:** Normally, the kubelet renews its Lease object in the `kube-node-lease` namespace every **`10s`** (`node-status-update-frequency`).
2. **`T + 40s` (`node-monitor-grace-period`, default `40s`):** The Node Lifecycle Controller inside kube-controller-manager sees no Lease renewal for 40 seconds. It sets the Node's `Ready` condition to **`Unknown`**. The taint `node.kubernetes.io/unreachable:NoExecute` is added, along with `NoSchedule`.
3. **`T + 340s` (`40s + 300s` default `tolerationSeconds`):** By default, Kubernetes adds a 300-second (5-minute) toleration for `node.kubernetes.io/unreachable:NoExecute` and `not-ready:NoExecute` to every Pod. Five minutes after the node went `Unknown`, that toleration expires, and the controller marks the Pods for eviction or deletion. If the node is unreachable, though, Pods stay in `Terminating` until the node returns or `cloud-controller-manager` deletes it.
</details>

<details>
<summary>16. How does Leader Election work for `kube-scheduler` and `kube-controller-manager` in a 3-node HA control plane?</summary>

While all 3 kube-apiserver instances run active-active behind a load balancer, running 3 active kube-scheduler or kube-controller-manager instances at once would cause conflicting scheduling bindings and duplicate ReplicaSet creations. So these two run in active-standby mode. They use leader election over `coordination.k8s.io/v1` `Lease` objects in `kube-system` (`kubectl get lease -n kube-system`). The active leader updates `spec.renewTime` every `2s` (`retryPeriod`). If the leader crashes and does not renew within **`15s` (`leaseDuration`)**, a standby instance acquires the Lease and takes over.
</details>

<details>
<summary>17. Compare `Stacked etcd` vs. `External etcd` high-availability control-plane topologies.</summary>

- **Stacked etcd (default in kubeadm, 3 control-plane nodes):** Each control-plane node runs kube-apiserver, kube-controller-manager, kube-scheduler, *and* a local etcd member, all as static pods. It needs fewer hosts, 3 machines instead of 6. But it couples failure domains. Losing 1 control-plane host means losing both an API server and an etcd member. Noisy API server CPU or memory use can also affect etcd.
- **External etcd (3 control-plane nodes + 3 dedicated etcd nodes):** This isolates etcd on dedicated hosts with dedicated NVMe I/O and a separate blast radius. It is recommended for large production clusters (>1,000 nodes).
</details>

<details>
<summary>18. What is the Kubernetes Version Skew Policy (*Kubernetes: Up and Running* Chapter 3), and in what order must you upgrade a cluster?</summary>

- **Version Skew Policy:**
  - kube-apiserver instances in HA must be within **1 minor version** of each other, such as `1.30` and `1.31`.
  - kube-controller-manager, kube-scheduler, and cloud-controller-manager must not be newer than kube-apiserver. They may be up to **1 minor version** older.
  - kubelet and kube-proxy must not be newer than kube-apiserver. They may be up to **2–3 minor versions** older.
  - kubectl may be **1 minor version** newer or older than kube-apiserver.
- **Mandatory upgrade order:** Always upgrade **1 minor version at a time**, and never skip one. The order is etcd or the first kube-apiserver, then the remaining kube-apiservers, then kube-controller-manager and kube-scheduler, then CoreDNS, kube-proxy and add-ons, and finally the worker kubelets, drained in rolling batches.
</details>

<details>
<summary>19. How do the Kubernetes Device Plugin API (`nvidia.com/gpu`) and Dynamic Resource Allocation (`DRA`, `resource.k8s.io`) differ for GPU workloads?</summary>

- **Device Plugin API (`/var/lib/kubelet/device-plugins/`):** Exposes hardware as a **simple integer count**, such as `nvidia.com/gpu: 8`. It cannot express complex device parameters directly. It also cannot handle cross-node NVLink or IMEX domain sharing, or dynamic MIG slicing at pod scheduling time, without fixed MIG resource profiles pre-created.
- **Dynamic Resource Allocation (DRA, `ResourceClaim`, `DeviceClass`, `ResourceSlice`):** A flexible, CRD-like allocation API. Drivers publish rich hardware topology and attributes in `ResourceSlice` objects. Pods request structured `ResourceClaim`s, for example to share one GPU across containers, request a dynamic MIG profile, or co-allocate an H100 GPU and its PCIe-peer ConnectX-7 RDMA NIC.
</details>

<details>
<summary>20. What are the official SIG-Scalability limits of a single Kubernetes cluster, and what are the top 5 bottlenecks when launching 2,000-Pod distributed training jobs?</summary>

- **Official SIG-Scalability reference envelopes:** Up to **5,000 nodes**, **150,000 total Pods**, **300,000 total containers**, and **110 Pods per node**.
- **Top 5 AI burst bottlenecks and fixes:**
  1. **etcd WAL fsync and DB size:** Put etcd on dedicated local NVMe, where `wal_fsync_duration_seconds` p99 stays under 10ms. Split high-volume `/registry/events` data into a separate etcd instance.
  2. **API server overload and APF queueing:** Tune `--max-requests-inflight` and `--max-mutating-requests-inflight`, and tune the APF `FlowSchema`s, so that bursts of job submissions do not starve kubelet Lease heartbeats.
  3. **Scheduler and gang-scheduling throughput:** Use **Kueue** with **JobSet**, or **Volcano**, so that 2,000 pods are admitted only when quota exists. That avoids 2,000 unschedulable pods churning the scheduler queue.
  4. **Controller client-go QPS throttling:** Raise `--kube-api-qps` and `--kube-api-burst` on kube-controller-manager and operators. The low defaults are `20` and `30`.
  5. **Image pull storms on worker nodes:** Use pull-through registry caches and P2P distribution, such as Spegel or Dragonfly, covered in Chapter 5.1.
</details>

## 5.5 The API server and etcd: how a request becomes cluster state

### 1. The API surface

![API server surface and request pipeline](/img/linux-prelims/70d-k8s-apiserver-pipeline.jpg)

*Figure: API groups and versions, and the request pipeline from authentication to etcd.*

Before you can follow a request, you need a map of where requests can go. Every object in the cluster has an address in the API, and the address follows a pattern. Once you can read the pattern, a URL in a log stops being noise and becomes a sentence you can translate.

#### Groups, versions, kinds, resources

Every object in the API belongs to a group and a version. The core group sits under `/api/v1`, and it holds pods, nodes, services, configmaps, secrets and PVCs. Named groups sit under `/apis`. The `apps/v1` group holds deployments, statefulsets and daemonsets. The `batch/v1` group holds jobs and cronjobs. Other named groups include `networking.k8s.io/v1`, `rbac.authorization.k8s.io/v1`, `storage.k8s.io/v1`, `scheduling.k8s.io/v1`, `apiextensions.k8s.io/v1`, `node.k8s.io/v1`, `coordination.k8s.io/v1` for leases, and `flowcontrol.apiserver.k8s.io/v1`. Custom resource definitions add groups of their own, such as `kueue.x-k8s.io` and `nvidia.com`.

Three words cause confusion here. A kind is the type, such as Deployment. A resource is the REST collection that holds those objects, such as deployments. A subresource hangs off a single object, such as `/status`, `/scale`, `/binding`, `/eviction`, `/log`, `/exec`, `/portforward`, `/token` and `/ephemeralcontainers`. A helpful way to keep them apart is a filing cabinet. The kind is the label on a type of folder, the resource is the drawer that holds all of those folders, and a subresource is a sticky note attached to one particular folder.

Run the commands below against a live cluster. Each one asks the API a different question, so you can see the same structure from several sides.

```bash
kubectl proxy --port=8001 &
curl -s localhost:8001/ | jq '.paths | length'
curl -s localhost:8001/api/v1 | jq '.resources[] | {name, namespaced, kind, verbs}' | head -40
curl -s localhost:8001/apis/apps/v1/namespaces/default/deployments | jq '.items[].metadata.name'
kubectl get --raw /apis | jq '.groups[].name' | head -40
kubectl get --raw /openapi/v3 | jq '.paths | keys | length'
kubectl api-resources --verbs=list --namespaced=false -o name | head
kubectl explain deployment.spec.strategy --api-version=apps/v1
```

Each line shows a different slice of the same API. Some show the root paths and the groups. Others show the resources in one group, or the OpenAPI document and the field documentation behind them. The `kubectl proxy` line starts a small local server that forwards requests with your credentials, so the `curl` lines can run without extra login steps.

#### Verbs and HTTP mapping

Every API call uses a verb, and each verb maps to an HTTP method. You will meet these verbs in API logs and audit records, so the table below is worth keeping nearby. When a log line says `list pods` and the method is `GET`, the table tells you what the server was asked to do.

| Verb | HTTP | Notes |
|---|---|---|
| get | GET `/…/name` | |
| list | GET `/…/resources` | `limit`, `continue` for pagination; `labelSelector`, `fieldSelector`; `resourceVersion` semantics matter (below) |
| watch | GET `?watch=1&resourceVersion=N` | Streams events (ADDED, MODIFIED, DELETED, BOOKMARK, ERROR) |
| create | POST | 201 or 409 AlreadyExists |
| update | PUT | Full replace; needs current `resourceVersion` (else 409) |
| patch | PATCH | JSON Patch, JSON Merge Patch, Strategic Merge Patch (built-in types), or **Apply** patch (`application/apply-patch+yaml`) for server-side apply |
| delete / deletecollection | DELETE | Grace period, propagation policy, preconditions |
| proxy, exec, attach, portforward, log | GET/POST/WebSocket/SPDY | Streaming subresources proxied to kubelet |

Notice that `update` fails with 409 unless it carries the current `resourceVersion`. That single rule protects you from overwriting someone else's change without noticing. List and watch depend on `resourceVersion` too, as the next sections explain.

### 2. The request pipeline

A request can be rejected at several points on its way in. Think of the API server as a building with a series of security desks. You show your badge at the front door, then the guard checks what you are allowed to do, then a clerk may stamp or change your form, and only then does the record go into the filing room. Knowing the order of those desks tells you where to look when a call fails. The diagram shows the path.

Stage 1 is authentication, which decides who is making the request. It produces a user, groups and extra fields. Clients can present a client certificate, which the kubeadm admin, the kubelet and the controller-manager all use. ServiceAccount tokens are projected, audience-bound JWTs with a short life, and the API server verifies them with its ServiceAccount signing key. A JWT is a signed token that carries its own claims, so the server can check it without asking anyone. OIDC id tokens from an identity provider work too, as do webhook token review and authenticating proxy headers. An anonymous request becomes `system:anonymous`, unless you turn anonymous access off.

Stage 2, authorisation, then decides whether the request is allowed. RBAC is the default, and chapter 5.16 covers it. The Node authorizer lets a kubelet read only the objects related to pods bound to its own node. Webhook authorizers can add their own rules. To check a decision, run `kubectl auth can-i` or `kubectl auth whoami`. Note that authentication answers "who are you?" and authorisation answers "may you do this?". A request can pass the first and still fail the second, and the 403 response tells you that.

Stage 3 is API Priority and Fairness. It sorts each request into a priority level and a flow, applies concurrency limits, and queues requests that must wait. Section 6 covers it in detail. It sits before admission on purpose. When the server is busy, it is cheaper to turn a request away at this desk than to run webhooks for it first, and the rejected client gets a clear signal to back off.

Stage 4, mutating admission, can change the object before it is stored. The built-in plugins include `ServiceAccount`, `DefaultStorageClass`, `LimitRanger`, `DefaultTolerationSeconds` and `MutatingAdmissionWebhook`. Webhooks add more. Sidecar injectors such as Istio are one kind, policy mutators such as Kyverno are another, and GPU-related mutators are a third. The plugins run in order, and a plugin can be called again under the reinvocation policy. The reinvocation policy matters when an earlier mutation can be changed by a later one, so the first plugin may need to run again to see the final state.

Stage 5 is schema validation. The server validates the object against the OpenAPI schema. It checks types and required fields. For CRDs, unknown fields are either rejected or pruned, depending on `preserveUnknownFields` and the structural schema. Pruning means the server silently removes a field it does not recognize, which can surprise you if you misspelled it. Field validation levels `Strict`, `Warn` and `Ignore` decide how strict this step is. `Strict` rejects the request, `Warn` accepts it and sends a warning back, and `Ignore` accepts it quietly.

Stage 6, validating admission, checks the object without changing it. The built-ins include `ResourceQuota`, `PodSecurity` and `NodeRestriction`. Webhooks such as OPA Gatekeeper and Kyverno run here too. `ValidatingAdmissionPolicy` runs CEL in process, so it has no webhook latency. CEL is a small expression language, and the policy is a rule written in it that the API server evaluates itself.

Stage 7, persistence, encodes the object and writes it to etcd in one transaction. For an update, the transaction is conditional on `resourceVersion`. Either the stored version still matches what the client read, or the write fails. Secrets can be encrypted at rest at this point, through `EncryptionConfiguration` with AES-CBC or AES-GCM, or through KMS v2 envelope encryption.

Stage 8 is the response. The revision written to etcd becomes the object's `resourceVersion`. The watch cache then pushes the change to every watcher, so the rest of the cluster learns about the change within moments.

A worked example makes the stages concrete. Suppose a training engineer runs `kubectl scale deployment inference-api --replicas=<n>` to add capacity. The kubectl client turns that into an HTTP PATCH against the Deployment's `scale` subresource. The request arrives with the engineer's client certificate, so authentication identifies the user. RBAC then checks whether that user may patch `deployments/scale` in that namespace. APF places the request in a flow for that user, and the request either runs at once or waits in a queue. Mutating admission runs next, and it may add defaults. Schema validation checks the new replica count is a number. Validating admission checks the ResourceQuota, so a scale-up cannot exceed the namespace budget. Only then does etcd receive a conditional write. The Deployment controller hears about the new spec through its watch, and it creates the missing ReplicaSet pods. Every step in that chain is a place where the request can stop, and the audit log records which one.

Admission webhooks are a common source of outages. Suppose a webhook is slow or down, and its `failurePolicy` is `Fail`. Then every matching write is blocked, including writes for node and system pods. Those are the very pods that would bring the webhook back, so the cluster can deadlock itself. To prevent this, set a tight `timeoutSeconds`, and scope the webhook with `namespaceSelector/objectSelector`. Exclude `kube-system` and the webhook's own namespace. Use `failurePolicy: Ignore` for mutations that are not critical. Run several replicas behind PodDisruptionBudgets, and watch `apiserver_admission_webhook_rejection_count` and the webhook duration.

The book Kubernetes: Up and Running, Chapter 17 (Extending Kubernetes), walks through building and registering external admission webhooks for a custom resource. The authors are Brendan Burns, Joe Beda, Kelsey Hightower and Lachlan Evenson. Their example resource is `apiVersion: beta.kuar.com/v1, kind: LoadTest`. A custom resource like this lets you teach the cluster a new kind of object, and the webhook is the guard that checks each one.

The first step is TLS. Because kube-apiserver calls admission webhooks only over HTTPS, the webhook server must present a certificate. That certificate must be signed by a CA trusted by `caBundle` in the webhook configuration. You can also get the certificate from the Kubernetes `certificates.k8s.io` API. Submit a `CertificateSigningRequest` (`CSR`), run `kubectl certificate approve validating-controller.default`, and extract the certificate with `.status.certificate | base64 -d > server.crt`. The result is a certificate the API server will trust, because the cluster itself signed it.

The second step is the AdmissionReview protocol. Take a ValidatingWebhookConfiguration that intercepts `CREATE` on `loadtests` through `validator.kuar.com`. The kube-apiserver sends an AdmissionReview JSON payload that contains `request.object`. The webhook replies with `response.uid` and `response.allowed: true|false`, and it adds `status.message` when it rejects the request. The `uid` ties the reply to the request, so the server knows which question the answer belongs to. A MutatingWebhookConfiguration works differently. It defaults `spec.paths` to `["/index.html"]` when the field is missing. The webhook returns `response.allowed: true`, `response.patchType: "JSONPatch"` and a base64-encoded JSONPatch array, such as `[{"op": "add", "path": "/spec/paths", "value": ["/index.html"]}]`. A JSON Patch is a short list of edit instructions, so the server applies only the change, not a whole new object.

The third step is to recognise three patterns of API extension from Chapter 17. The first is Just Data, which stores structured configuration in a CRD and validates it with an OpenAPI schema and webhooks. The second is Controllers, which watch a CRD such as `LoadTest` and reconcile Pods and Services to match it. The third is Compilers or Abstractions, which translate a high-level declarative object into lower-level Kubernetes primitives. Each pattern asks for a different amount of code, and you should pick the simplest one that solves your problem.

Before you write a webhook, decide which of these three patterns your extension needs.

### 3. resourceVersion, generation and concurrency

![resourceVersion, writes, etcd internals and control-plane saturation](/img/linux-prelims/70e-k8s-resourceversion-etcd.jpg)

*Figure: Optimistic concurrency, create/update/patch/apply, etcd internals and diagnosing saturation.*

Two clients can read the same object, change it, and write it back. Without a check, the second write can silently erase the first. Picture two engineers editing one shared document. The second one saves last, and the first engineer's edits vanish with no warning. The `resourceVersion` field is the check that prevents this, and it works like a version stamp on that document.

The `metadata.resourceVersion` field is an opaque string. Do not parse it or compare it, except for equality. It changes on every write, and it is derived from etcd's global revision. It does three jobs. Job 1 is optimistic concurrency. An update that includes `resourceVersion=X` succeeds only if the stored object is still at X. Otherwise the server returns `409 Conflict` with the message "the object has been modified; please apply your changes to the latest version". Controllers handle that by retrying with `retry.RetryOnConflict`. The word optimistic means the server assumes nobody else is editing, and it checks only at write time. That is cheap, because nothing is locked while you think. Job 2 marks the point where a watch resumes. Job 3 keeps list results consistent with the cache.

Here is the first job in practice. Engineer A reads a ConfigMap and notes its `resourceVersion`. Engineer B reads the same ConfigMap, with the same `resourceVersion`, and changes a different key. Engineer A saves first, and the stored version moves on. When Engineer B saves, the server compares the version in the request with the version now stored. The two no longer match, so the server refuses the write with 409 Conflict. Engineer B then reads the new version, reapplies the change, and saves again. Nobody's edit was lost, because the server refused to guess. A controller does the same thing in code, which is why `RetryOnConflict` is a loop around a read and a write, not a single write.

The `metadata.generation` field increments when `spec` changes, but not when `status` or metadata changes. The spec is what you asked for, and the status is what the system reports back. Controllers write `status.observedGeneration`, so you can tell whether the status reflects the latest spec. If the generation is 7 and the observed generation is still 6, the controller has not caught up yet. The `kubectl rollout status` command uses this field.

The `metadata.uid` field identifies one object instance. A recreated object gets a new UID, even when the name is the same. ownerReferences use the UID, so a controller does not adopt the wrong object. A name can be reused after a delete, but a UID never is, which makes it the reliable identity of the instance.

List semantics depend on the `resourceVersion` you pass. With it unset, the server returns the most recent state. It does a quorum read from etcd, which is expensive. With `resourceVersion="0"`, the server returns any version held in the watch cache. That is cheap, but the data may be stale. With `resourceVersion=N`, you can add `resourceVersionMatch=NotOlderThan` or `Exact`. Informers start with an initial list, using RV=0 or the latest version, and then watch from that version. You will see this choice again in the exercises, so it is worth remembering the trade-off: fresh data costs an etcd round trip, and cached data costs freshness.

Pagination uses `limit=500`, which returns a `continue` token. That token stays valid for a compaction window of about 5 minutes. A large list without pagination can exhaust API server memory, and that is a classic cause of outages. Streaming lists, called watch-list, reduce memory use in newer releases.

A watch is a long HTTP stream of JSON or protobuf events. A client resumes from the last `resourceVersion` it saw. The server keeps only a bounded history, in the watch cache and inside the etcd compaction window. If a client falls too far behind, the server returns `410 Gone` with the message "too old resource version", and the client must relist. Bookmarks prevent this. With `allowWatchBookmarks=true`, the server sends periodic BOOKMARK events that carry a recent `resourceVersion`, so a reconnecting client stays inside the window. Informers in client-go handle list, watch, resync, indexers and shared caches, and they relist on 410. A custom client that runs `kubectl get` in a loop overloads the API server, because each loop is a full list that the informer would have avoided.

Selectors on list and watch cut the traffic. `labelSelector` and `fieldSelector=spec.nodeName=...` filter the results on the server. Kubelets watch only the pods with their own node name. Heavy clients should filter as much as they can, and use metadata-only watches with `PartialObjectMetadata` where possible. Filtering on the server means the bytes never cross the network, so both sides save work.

If your client polls the API with `kubectl get` in a loop, replace the loop with an informer. A loop asks the same question again and again, while an informer asks once and then listens for changes.

### 4. Writing objects: create, update, patch, apply

Writing an object is not one operation. Each verb changes the object in a different way, and your choice decides who wins when two actors touch the same field. The table compares the options. Read it as a list of trade-offs, not a ranking, because each option fits a different job.

| Operation | Semantics | When |
|---|---|---|
| `create` | Insert; fails if exists | Imperative creation |
| `update` (PUT) | Replace entire object; needs RV | Controllers that own the whole object; beware lost updates |
| `patch` (merge/strategic/JSON patch) | Partial change; strategic merge understands list merge keys for built-ins | `kubectl patch`, small edits |
| **`apply` (server-side)** | Declarative: send the *fields you own*; server merges and tracks ownership in `managedFields` per field manager; conflicts reported when another manager owns a field (use `--force-conflicts` deliberately) | GitOps tools, operators, `kubectl apply --server-side` |
| Client-side `kubectl apply` | Three-way merge using the `last-applied-configuration` annotation | Legacy default; prefer server-side apply for large objects and CRDs |

A replace, or PUT, is the bluntest tool. It sends the whole object and says "make it look exactly like this". That is dangerous when someone else also edits the object, because your full copy wins over their changes. A patch is more surgical. It sends only the fields you want to change. Apply goes one step further. You send the fields you own, and the server keeps a record of who owns each field.

Field managers matter when several actors touch one object, such as Argo CD, Terraform, the HPA and operators. The manager that last applied a field owns it. A controller can change a field that a manifest still sets, and then the two conflict. For example, the HPA scales `spec.replicas`. An applied manifest conflicts with that change, unless the manifest leaves the field out. Leaving the field out is the clean answer, because the field then has one owner, the HPA. To inspect ownership, run `kubectl get deploy x -o yaml --show-managed-fields`. See 4.25 and 4.26 for more guidance on ownership.

Deleting is also a choice. `DELETE` takes a `propagationPolicy` of `Foreground`, `Background` or `Orphan`, plus a `gracePeriodSeconds`. Foreground deletes the dependents first and then the owner. Background deletes the owner first and lets the garbage collector clean up the rest. Orphan leaves the dependents running with no owner. An object with finalizers gets a `deletionTimestamp`, and it stays until the controllers remove those finalizers. A finalizer is a note that says "do not finish deleting me until this cleanup is done". This is a common cause of namespaces, PVCs and custom resources stuck in Terminating. The command `kubectl delete --force --grace-period=0` skips graceful termination for pods. That is dangerous for StatefulSets and for shared storage, because the cluster stops waiting for the old pod to confirm it has stopped.

Before you force-delete a pod, check whether it belongs to a StatefulSet or uses shared storage. If it does, the force delete can let a second copy start while the first is still writing to the same disk.

### 7. etcd internals

#### Data model and Raft

etcd is a replicated, linearizable key-value store. Its members use Raft, a consensus algorithm. The idea is simple. One member is the leader, and it accepts every write. Before the leader confirms a write, a majority of members must have saved it. Here is the sequence. One leader accepts writes and appends them to its log, the WAL, which is the write-ahead log. A write-ahead log records each change on disk before the change takes effect, so a crash can be replayed. The leader replicates the entries to followers. Once a majority has persisted an entry, with an `fsync` per commit, the leader commits it. An fsync is the call that forces data out of memory onto the physical disk. It then applies the entry to the state machine, which is a bbolt B+tree. bbolt is the embedded storage engine that holds etcd's data on disk.

Reads can be linearizable, through the leader or the read index. That is the default for Kubernetes quorum reads. A linearizable read sees the newest committed write, even if a moment ago another client wrote it. Reads can also be serializable, which means they are served locally and may be stale. Heartbeats and election timeouts default to 100 ms and 1000 ms, so the network must be fast. A heartbeat is the leader's regular "I am still here" message. If followers stop hearing it for the election timeout, they start a new election. A leader that cannot keep up triggers elections, and those show up as API latency spikes.

Quorum arithmetic governs every operation, as chapter 5.3 explains. Three members tolerate one failure, and five tolerate two. An even number of members adds cost without adding tolerance. A four-member cluster still needs three votes to make a majority, so it survives only one failure, the same as three members. Never add a member before you remove a dead one, because the cluster size and quorum rise while a member is down. Learner members are non-voting, so they can catch up safely before they are promoted. A learner copies the data without counting toward the majority, so it cannot break quorum while it is still behind.

#### What lives in etcd

Keys live under `/registry/<resource>/...`. For namespaced objects, the key is `/registry/pods/<ns>/<name>`. Leases hold node heartbeats and leader election state. Events churn quickly and expire after one hour. Many clusters move events into a separate etcd cluster with `--etcd-servers-overrides=/events#https://...`. CRD custom resources live under `/registry/<group>/<resource>/...`.

An object can be up to about 1.5 MiB, the etcd request size limit. Large ConfigMaps and Secrets, and huge custom resources such as Argo Workflows with a large status, hurt performance. Huge Pod lists do the same. Avoid three patterns. Do not store blobs, logs or metrics in objects. Do not update status every second across tens of thousands of objects. And do not create thousands of Events per second. Each of those patterns turns etcd into a log file, and etcd is built for small, careful writes.

### 9. Diagnosing control-plane saturation

When the platform slows down, match the symptom to a cause in the table below. Each row names the metric or log to check and the fix that usually follows. Start from what users see, because that is the symptom you can confirm first. Then work toward the metric that explains it.

| Symptom | Metrics/logs | Likely cause | Fix |
|---|---|---|---|
| `kubectl` slow/timeouts | `apiserver_request_duration_seconds{verb="LIST"}` high, API server CPU/memory | Unfiltered large LISTs, expensive webhooks, APF queues | Find client via audit/`apiserver_request_total` by user-agent; paginate/filter; APF |
| 429 responses | `apiserver_flowcontrol_rejected_requests_total` | Priority level concurrency exhausted | Add levels/shares, throttle noisy client |
| Pods Pending but nodes free | Scheduler logs/metrics; `scheduler_pending_pods`; API write latency | Scheduler throttled by client QPS; API/etcd slow; scheduling plugin latency | Raise scheduler QPS/burst; fix etcd; profile plugins |
| Leader election flaps | `leader_election_master_status`, controller logs "leaderelection lost" | etcd/API latency > lease renew deadline | Fix disk/network; raise lease durations cautiously |
| etcd "mvcc: database space exceeded" | `etcd_mvcc_db_total_size_in_bytes`, `alarm list` | Quota exceeded: churn without compaction/defrag; huge objects | Compact, defrag, disarm, raise quota, reduce churn |
| etcd "took too long to execute" | WAL fsync p99 high | Slow disk, CPU steal, noisy neighbour | Move to NVMe, isolate, check `iostat` |
| API server OOM | Memory graphs | Large watch caches, huge list responses, too many watchers | More RAM, watch cache sizing, limit list sizes, streaming lists |
| Watch gaps, 410 Gone loops | Client logs | Clients lagging behind compaction/watch cache window | Bookmarks, informers, reduce lag |
| `context deadline exceeded` to webhooks | `apiserver_admission_webhook_admission_duration_seconds` | Webhook slow/down | Timeouts, failurePolicy, scale webhook |
| Event storms | `etcd` key counts for events; `kubectl get events` rate | Crash loops, flapping probes, scheduler failures | Fix root cause; separate events etcd; event rate limiting |

Start with the metric named in the matching row. If the metric points at a client, the audit log shows which one is sending the traffic. Many saturation problems have one root cause that shows up in several rows. A slow disk, for example, can look like slow `kubectl`, leader flapping and webhook timeouts all at once. Fix the disk first, then recheck the other rows.

The debugging toolkit gives you the endpoints and tools to confirm a cause. Use `kubectl get --raw /metrics`, and `/debug/pprof` for CPU and heap profiles through `go tool pprof`. The `/livez?verbose` and `/readyz?verbose` endpoints report health in detail. Audit logs, `kubectl top` and `etcdctl` checks help too. You can raise the API server to `-v=4` for a short time. Prometheus rules from kube-prometheus, such as `KubeAPIErrorBudgetBurn`, `etcdHighCommitDurations` and `etcdInsufficientMembers`, alert you to these problems automatically. Turn the verbosity back down afterward, because verbose logs are expensive to keep.

### 11. Common mistakes

Most of these mistakes look harmless when you make them. Each one works fine on a small cluster and fails only when the load grows, which is why they survive so long in production.

- Treating `resourceVersion` as a number to compare. Polling with `kubectl get` loops instead of watching. Running unfiltered cluster-wide lists.
- Setting webhooks to `failurePolicy: Fail` with no namespace exclusions, a single replica, or slow endpoints.
- Running etcd on shared or network disks. Skipping monitoring of fsync latency and DB size, and never defragmenting. Having no backups, or backups that were never tested.
- Using an even number of etcd members. Adding a member before you remove a dead one. Spreading etcd across high-latency links.
- Storing large blobs or state in ConfigMaps, CRs or annotations. Writing status too often. Creating Events without a bound.
- Running `kubectl delete --force` on pods of StatefulSets or on pods with RWO volumes. Before you remove finalizers, check why they are there.
- Ignoring API deprecations until an upgrade breaks controllers.
- Exposing the API server publicly. Leaving anonymous auth on. Keeping unencrypted Secrets in etcd.
- Leaving the client-go default QPS (5/10) on custom controllers that handle thousands of objects.

### 12. Interview angles

You can use these questions to check what you have learned. Each one points back to a section above. Answer each one out loud, in two or three sentences, before you check the section.

- "Describe the lifecycle of an API request in kube-apiserver."
- "What are mutating and validating admission? What happens when a webhook is down?"
- "Explain resourceVersion and optimistic concurrency. What causes a 409? What is a 410 Gone?"
- "How do watches and informers reduce API server load?"
- "How does etcd achieve consistency? What is quorum? Why odd member counts?"
- "How do you back up and restore etcd? What are the consequences of a restore?"
- "The API server is slow. How do you find out why?" (metrics, audit, APF, etcd fsync, noisy list clients.)
- "What is server-side apply and why do GitOps tools use it?"
- "How would you prepare the control plane for a 5,000-node GPU cluster?"

### Checkpoint questions (20)

<details>
<summary>1. What is the difference between a Kubernetes API `Kind`, a `Resource`, and a `Subresource`, and how do Core and Named API URL paths differ (Programming Kubernetes, Chapter 2)?</summary>

- The core (legacy) API group, with the empty name `""`, is served under `/api/v1/...`. For example, `/api/v1/namespaces/default/pods`.
- Named API groups, such as `apps`, `batch`, `networking.k8s.io` and CRDs, are served under `/apis/<group>/<version>/...`. For example, `/apis/apps/v1/namespaces/default/deployments`.
- A Kind, such as `Deployment` or `Pod`, is the PascalCase type name inside `kind:`. A resource, such as `deployments` or `pods`, is the lowercase plural noun in the URL path.
- A subresource, such as `/status`, `/scale`, `/logs`, `/exec`, `/binding` or `/eviction`, hangs off one object instance. It has its own RBAC rules and behaviour. For example, `PUT /.../deployments/web/status` updates only `.status`, and it does not increment `.metadata.generation`.
</details>

<details>
<summary>2. When a CRD or built-in resource serves three API versions (`v1alpha1`, `v1beta1`, `v1`), how many versions are stored in `etcd`?</summary>

Exactly one version is persisted in etcd, the one marked `storage: true`. A CRD can set `served: true` on several versions, such as `v1alpha1`, `v1beta1` and `v1`. That lets old and new clients read and write with the schema they prefer, over the default HTTPS port `6443`. The kube-apiserver converts each object on the fly into the single storage version before it writes to etcd. The conversion uses a `Webhook` conversion service, or `None` for schema-only conversion.
</details>

<details>
<summary>3. Why do Mutating Admission plugins always run BEFORE Validating Admission plugins in `kube-apiserver`?</summary>

Mutating plugins run first because they can change the object. Examples include injecting a sidecar container, adding default resource limits with `LimitRanger`, or setting `runtimeClassName: nvidia`. Validating admission, which covers `ValidatingAdmissionWebhook`, `ValidatingAdmissionPolicy` and `ResourceQuota`, must see the final mutated object. That way, a mutation cannot break security or quota policy. kube-apiserver also validates the object against the OpenAPI schema after mutating admission, so a broken webhook patch is caught right away.
</details>

<details>
<summary>4. In *Kubernetes: Up and Running* Chapter 17, how does a `MutatingAdmissionWebhook` return modifications to `kube-apiserver`?</summary>

When kube-apiserver sends an `AdmissionReview` HTTPS POST to a `MutatingAdmissionWebhook`, the webhook reads `request.object`. It replies with an `AdmissionResponse` that has three fields. The `allowed` field is `true`. The `patchType` field is `"JSONPatch"`. The `patch` field is a base64-encoded RFC 6902 JSON Patch array, such as `[{"op": "add", "path": "/spec/paths", "value": ["/index.html"]}]`.
</details>

<details>
<summary>5. How can a misconfigured `ValidatingAdmissionWebhook` or `MutatingAdmissionWebhook` take down an entire Kubernetes cluster, and what five safeguards prevent it?</summary>

A webhook configured with `failurePolicy: Fail` that matches all namespaces (`*`) and Pods can take down the whole cluster. If its own Pods crash or become unreachable during a node roll, kube-apiserver rejects every Pod creation. That includes the webhook's replacement Pods, the `kube-system` DaemonSets and `coredns`, which makes a total cluster deadlock. Five safeguards prevent this.

1. Exclude `kube-system` and the webhook's own namespace with a `namespaceSelector`, for example `matchExpressions: [{key: kubernetes.io/metadata.name, operator: NotIn, values: [kube-system, webhook-ns]}]`.
2. Set a short `timeoutSeconds`, such as `2` to `5` seconds, rather than the 10-second default.
3. Run $\ge 2$ webhook replicas across zones, with a `PodDisruptionBudget` and the `system-cluster-critical` `PriorityClass`.
4. Prefer the in-process `ValidatingAdmissionPolicy` (`CEL`), and `MutatingAdmissionPolicy`, when you do not need external HTTP calls. They add zero network latency and have zero webhook Pod dependency.
5. Use `failurePolicy: Ignore` for mutations that are not critical.
</details>

<details>
<summary>6. Compare `metadata.resourceVersion`, `metadata.generation`, and `status.observedGeneration`.</summary>

- `metadata.resourceVersion` is an opaque string backed by etcd's MVCC `mod_revision`. It changes on every single write to the object, whether to metadata, spec or status. It drives optimistic concurrency (`409 Conflict`) and watch resumption.
- `metadata.generation` is an integer counter, 1, 2, 3 and so on. It increments only when `.spec` changes. It never changes when `.status` or the labels and annotations in `.metadata` change.
- `status.observedGeneration` is written by the controller into `.status`. It records the `metadata.generation` that the controller reconciled most recently. When `status.observedGeneration == metadata.generation`, the controller's status report reflects the latest desired spec.
</details>

<details>
<summary>7. What is the difference between a `LIST` request with `resourceVersion` unset vs. `resourceVersion="0"`?</summary>

- With `resourceVersion` unset (`""`, the default), the server does a linearizable quorum read from etcd, or a consistent read from cache through the etcd read index. That guarantees the most up-to-date state, at the cost of an etcd round trip.
- With `resourceVersion="0"`, the server serves the response straight from the kube-apiserver's in-memory watch cache, without touching etcd. That is orders of magnitude faster and cheaper on etcd. The cached snapshot may be slightly behind, though, if the watch briefly lagged.
</details>

<details>
<summary>8. Why does a watch client receive HTTP `410 Gone` (`too old resource version`), and how do Watch Bookmarks (`allowWatchBookmarks=true`) prevent it?</summary>

etcd and the kube-apiserver watch cache keep only a sliding window of historical revisions. The default etcd compaction runs every 5 minutes. If a client opens or reconnects a watch with `?watch=1&resourceVersion=1000`, and revision `1000` has already been compacted away, kube-apiserver returns `410 Gone`. The client informer must then perform a full `LIST` to resynchronise.

On quiet resources, or on heavily filtered watches where no matching object changes for hours, the client's last-seen `resourceVersion` can fall behind the 5-minute compaction window when the connection drops. Setting `allowWatchBookmarks=true` fixes that. kube-apiserver periodically sends lightweight synthetic `BOOKMARK` events. Each one carries only the current head `resourceVersion`, with no object payload. The client's resume point stays fresh, so reconnects never hit `410 Gone`.
</details>

<details>
<summary>9. Compare Client-Side `kubectl apply` (`last-applied-configuration`) with Server-Side Apply (`SSA`, `managedFields`).</summary>

- Client-side `kubectl apply` stores a full copy of the previous manifest in the `kubectl.kubernetes.io/last-applied-configuration` annotation. That fails on objects over 256 KiB, such as large CRDs. The client computes a three-way merge.
- Server-Side Apply (`kubectl apply --server-side`, `PatchType: application/apply-patch+yaml`) sends your declared intent straight to kube-apiserver. The server merges the fields and records per-field ownership in `metadata.managedFields`, under managers such as `manager: argocd` and `manager: kube-controller-manager`. If a second actor tries to change a field that another manager owns, kube-apiserver returns a 409 field conflict, unless you pass `--force-conflicts`. That stops controllers and GitOps tools from silently overwriting each other's fields.
</details>

<details>
<summary>10. How does API Priority and Fairness (`APF`) protect `kube-apiserver` from noisy tenants, and what is Shuffle Sharding?</summary>

1. Every incoming request matches a `FlowSchema`, by user, ServiceAccount, namespace, verb and resource. The FlowSchema assigns the request to a `PriorityLevelConfiguration`, such as `system`, `node-high`, `leader-election`, `workload-high`, `batch-controllers` or `global-default`. It also computes a flow distinguisher, either `ByUser` or `ByNamespace`.
2. Each `PriorityLevelConfiguration` gets a guaranteed slice of the server's total concurrency limit, based on `nominalConcurrencyShares`. It can borrow more with `lendablePercent`.
3. Inside a queued level with `64` queues, **Shuffle Sharding** hashes each flow's distinguisher to a pseudo-random subset of `handSize` queues, such as `6` of `64`. The request goes into the shortest of those `6` queues. Even if one buggy script in `team-a` floods the API server, it fills only its `6` queues. The other `58` queues stay clear for other tenants.
</details>

<details>
<summary>11. How do you tell whether a slow Kubernetes controller is being throttled by Server-Side APF vs. Client-Side `client-go` rate limiting?</summary>

- Client-side `client-go` throttling is the most common case on custom operators. The controller's own logs print `Waited for 1.04s due to client-side throttling, not priority and fairness`. By default, client-go sets `QPS = 5` and `Burst = 10`, which is very low. Raise `cfg.QPS` or `--kube-api-qps`, for example to `50`–`100`. Raise `cfg.Burst` or `--kube-api-burst`, for example to `100`–`200`.
- Server-side APF queueing and rejection show up in kube-apiserver metrics. Watch `apiserver_flowcontrol_rejected_requests_total`, which counts HTTP `429 Too Many Requests`, and `apiserver_flowcontrol_request_wait_duration_seconds`.
</details>

<details>
<summary>12. How does `etcd` execute a write using Raft, and why is disk `fsync` latency the #1 determinant of `etcd` performance?</summary>

1. A client, kube-apiserver, sends a gRPC write (`Put` or `Txn`) to etcd. The write is forwarded to the Raft leader.
2. The leader appends the entry to its local Write-Ahead Log (`WAL`) on disk, with an `fsync`. It then broadcasts `AppendEntries` RPCs to all follower members on `:2380`.
3. Each follower appends the entry to its own WAL and calls `fsync` before it replies with an acknowledgment.
4. Once a quorum, $\lfloor N/2 \rfloor + 1$, of members has fsynced the WAL entry, the leader commits it. It applies the entry to its `bbolt` B+tree key-value store and returns success to kube-apiserver.

Every single write needs a synchronous disk `fsync` on a majority of members. Slow or contended disks, where `etcd_disk_wal_fsync_duration_seconds` p99 is above 10 ms, stall the entire Kubernetes control plane at once. They also trigger Raft leader elections.
</details>

<details>
<summary>13. What is the difference between `etcd` Compaction and Defragmentation (`defrag`), and why do you need both?</summary>

- Compaction (`etcdctl compact <rev>`, run automatically every 5 minutes by kube-apiserver) marks historical MVCC revisions older than `<rev>` as logically dead. Their pages inside the `bbolt` B+tree can then be reused by new etcd writes. However, compaction does NOT shrink the on-disk `/var/lib/etcd/member/snap/db` file, and it does not return bytes to the filesystem.
- Defragmentation (`etcdctl defrag`, run sequentially, one member at a time) rewrites the `bbolt` database file without the free holes. That shrinks the actual file size on disk. Defrag briefly blocks reads and writes on the member it runs on. So always run it one member at a time: followers first, then transfer leadership and defragment the old leader.
</details>

<details>
<summary>14. What happens when `etcd` hits `--quota-backend-bytes` (default `2 GiB`, max recommended `8 GiB`), and how do you recover?</summary>

When any member's `bbolt` database reaches `--quota-backend-bytes`, etcd raises a cluster-wide `NOSPACE` alarm. The whole cluster then goes into maintenance read-only mode. Every `PUT`, `POST` and `DELETE` request fails with `mvcc: database space exceeded`. To recover:

1. Find the current revision: `rev=$(etcdctl endpoint status -w json | jq '.[0].Status.header.revision')`.
2. Compact the old history: `etcdctl compact $rev`.
3. Defragment every member so the DB shrinks below the quota: `etcdctl defrag --cluster`, or member by member.
4. Disarm the alarm so writes resume: `etcdctl alarm disarm`.
</details>

<details>
<summary>15. Why must you ALWAYS remove a dead `etcd` member BEFORE adding its replacement in a 3-node cluster?</summary>

Suppose you have a three-member etcd cluster, `cp1`, `cp2` and `cp3`, and `cp3` dies. Two of the three are alive, so the quorum is 2 and the cluster stays up. If you run `etcdctl member add cp4` before you remove `cp3`, and without `--learner`, the membership jumps to four members at once. With `cp3` dead and `cp4` not yet started, only 2 of 4 are alive. A four-member cluster needs $\lfloor 4/2 \rfloor + 1 = 3$ for quorum. That is an immediate quorum loss, since 2 < 3, and it takes the cluster down.

Instead, run `etcdctl member remove <cp3-id>` first. That leaves 2 of 2 alive. Then add `cp4`, or add `cp4` as a non-voting `--learner` and promote it once it has caught up.
</details>

<details>
<summary>16. How do you encrypt Kubernetes `Secret`s at rest in `etcd` (`EncryptionConfiguration`), and how do you verify it is working?</summary>

By default, Kubernetes Secret objects are stored in etcd as unencrypted Protobuf or base64 values. Pass `--encryption-provider-config=/etc/kubernetes/enc/enc.yaml` to kube-apiserver. Its `EncryptionConfiguration` should specify a `kms` (v2) provider, or `aesgcm` or `aescbc`, and list it before the `identity: {}` fallback provider. Then every newly written Secret is encrypted before it leaves kube-apiserver.

- Verify it in etcd. Run `etcdctl get /registry/secrets/default/my-secret`. The raw value should start with the `k8s:enc:kms:v2:` prefix, or `k8s:enc:aesgcm:v1:`, rather than plaintext.
- Encrypt existing Secrets. Run `kubectl get secrets --all-namespaces -o json | kubectl replace -f -`.
</details>

<details>
<summary>17. Why do large GPU clusters (>1,000 nodes) run a separate `etcd` instance for `/registry/events` (`--etcd-servers-overrides`)?</summary>

During a 2,000-pod distributed training launch, image pulls, probe checks and network hiccups can generate tens of thousands of Kubernetes Event writes per minute. Events have a one-hour TTL, and they are non-critical troubleshooting telemetry. Sharing the main etcd cluster still costs you, though. Event writes consume WAL `fsync` IOPS. They bloat the MVCC revision counter, which speeds up compaction and can cause `410 Gone` watch resets on Pods and Nodes. They also risk triggering a `NOSPACE` quota alarm. Passing `--etcd-servers-overrides=/events#https://etcd-events:2379` to kube-apiserver isolates all Event churn on a dedicated etcd instance.
</details>

<details>
<summary>18. What are the three Audit Policy levels in `kube-apiserver`, and why shouldn't you log `Secret`s or `TokenReview`s at `RequestResponse`?</summary>

The four audit levels are `None` (do not log), `Metadata` (log user, timestamp, resource, verb and status code, but not the request or response body), `Request` (metadata plus the request body), and `RequestResponse` (metadata plus both the request and response bodies).

If you log `secrets` or `tokenreviews` at `Request` or `RequestResponse` level, every Secret plaintext and bearer token in the cluster is written in cleartext to `/var/log/kubernetes/audit.log` and to your SIEM. Logging `RequestResponse` on high-volume `watch` and `list` endpoints also saturates disk I/O and CPU. Always log `secrets` and `tokenreviews` at `Metadata` level only.
</details>

<details>
<summary>19. What happens to cluster state and running workloads when you restore `etcd` from a snapshot taken 2 hours ago?</summary>

Restoring an etcd snapshot with `etcdutl snapshot restore` rewinds the cluster's desired state to the snapshot time. In this case, that is 2 hours ago.

- Any Pod, Job, Deployment, PVC or Secret created in the last 2 hours disappears from etcd. When kubelets reconnect to kube-apiserver, they find pods running locally that the server no longer knows about, so they terminate those containers.
- Any Pod or Deployment deleted in the last 2 hours reappears in etcd. Controllers and kubelets then recreate it.
- Cloud resources, such as LoadBalancers and disks, provisioned in the last 2 hours become orphaned in the cloud account.
</details>

<details>
<summary>20. A cluster operator reports that `kubectl get pods -A` takes 15 seconds and `kube-apiserver` memory usage is spiking to 32 GB. How do you diagnose and fix it?</summary>

1. Check `apiserver_request_duration_seconds` and `apiserver_response_sizes` by verb and resource. The usual cause is a rogue client, such as a monitoring script, a dashboard or a poorly written controller. It sends unpaginated, unfiltered `LIST` requests on `pods`, `events` or large CRDs in a tight loop, without using an Informer watch cache.
2. Identify the culprit client by its `User-Agent` and IP. Query `sum by (client, verb, resource) (rate(apiserver_request_total[5m]))`, or inspect the audit log.
3. Mitigate right away. Restrict the noisy ServiceAccount with APF, using a FlowSchema that routes it to a low-concurrency PriorityLevelConfiguration, or restrict it with RBAC. Refactor the client to use SharedInformers, `PartialObjectMetadata`, field selectors and pagination with `limit=500`. On recent Kubernetes versions, enable **WatchList (streaming lists)**.
</details>

## 5.6 Controllers and the reconcile loop: how Kubernetes thinks

### 1. The controller pattern

![Controller pattern, informers, work queues and built-in controllers](/img/linux-prelims/70f-k8s-controllers-reconcile.jpg)

*Figure: The reconcile loop, informers and work queues, and a tour of built-in controllers.*

You delete a pod that belongs to a Deployment, and a replacement appears within moments. Nobody typed a command to create it. That behavior comes from the controller pattern, and it is the idea behind everything else in this chapter. Once you see it, a lot of surprising cluster behavior stops being surprising.

> A controller watches the state of the cluster and makes or requests changes where needed. Each controller tries to move the current cluster state closer to the desired state.

Think of a thermostat. You set the desired temperature, which plays the role of the `spec`. The sensor reading plays the role of the `status`. The loop switches the heater on or off based on the difference, not on a button press. Nobody tells the heater "turn on because the window opened." The thermostat just looks at the gap and closes it. Five properties make this pattern robust.

The first property is declarative input. You state *what* you want, and controllers decide *how*. They keep deciding for as long as the object exists. You never tell the cluster "start three pods, then if one dies start another." You say "three replicas," and the controller handles every case, including the ones you did not think of.

The second property is **level-triggered** logic. The reconcile function takes the current world and the desired spec, computes the difference, and acts on it. It never depends on having seen every event. Missed events, restarts and duplicated events are all harmless, because the next pass recomputes the same difference. Edge-triggered systems react to events such as "pod died," so they fail when such an event is lost. A level is a state, such as "the pod count is wrong," while an edge is a moment of change, such as "a pod just died." A controller that looks at levels can catch up after any outage. A controller that only reacts to edges has to remember everything it missed.

The third property is idempotence and convergence. Acting twice leaves the same result. Repeated reconciliation either converges to the desired state or reports why it cannot. Idempotence is what makes retries safe. If a call fails halfway, the controller can run the whole reconcile again without making a mess.

The fourth property is single responsibility with loose coupling. Each controller owns one concern and talks to the others only through the API, by writing child objects and updating status. Simple controllers chain together to produce complex behavior. A Deployment creates a ReplicaSet, which creates Pods. The scheduler binds those Pods, and the kubelet runs them. No single component knows the whole story, and that is the point. Each one stays small enough to reason about.

The fifth property is self-healing and drift correction. Manual changes to controller-owned objects get reverted. If you delete a ReplicaSet's pod, a new one is created. If you edit a pod template that a Deployment manages, the Deployment overwrites your edit. This feels annoying the first time it happens to you, but it is the feature that keeps a fleet honest.

Here is the loop in slow motion. Suppose a worker pod on a GPU node is killed at 2 a.m. The Deployment's ReplicaSet has its pod count in the informer cache, and the kubelet has already reported the pod gone. The informer sees the Pod delete event, and the handler looks up the Pod's owner, which is the ReplicaSet. It puts that ReplicaSet's key on the work queue. A worker picks up the key and calls `Reconcile`. The function reads the ReplicaSet from the cache, counts the matching pods, sees one fewer than the spec asks for, and creates one new Pod. It then returns nil, and the key is forgotten until the next event. Nobody remembered "the pod died at 2 a.m." The loop only ever compared the spec with what it could see.

The reconcile function is deliberately small. Given an object key, it returns nil, returns an error (which triggers a retry with backoff), or asks to requeue after a delay. Inside, it re-reads the object, computes the desired children, compares them with the observed children, and makes minimal changes. When a controller undoes a change you made by hand, edit the object that owns it instead. The controller is not fighting you. It is doing exactly what its spec tells it to do, and the spec is where you need to make the change.

### 2. The machinery: informers and work queues

Hundreds of controllers in a large cluster all need to know about the same objects. If each one asked the API server for a full list on every decision, the API server would carry an enormous load. The machinery below exists to prevent that. It turns many small questions into one long conversation, and it keeps a local copy of the answers so that every decision is a fast lookup.

Controllers use `client-go`, and `controller-runtime` builds on top of it (see 5.31). The reflector performs a LIST of a resource, then a WATCH that starts from the returned resourceVersion. It handles reconnects, and it relists when it receives `410 Gone` (covered in 5.5). Its changes flow into a DeltaFIFO. A DeltaFIFO is a queue of changes, where each item says what happened, such as added, updated or deleted, and what the object looked like.

The informer consumes those deltas and updates an in-memory indexer. An indexer is a thread-safe store with optional indexes, such as pods by node name. An index is a second lookup table, so asking "which pods run on node w1" does not require scanning every pod. The informer then invokes event handlers: `OnAdd`, `OnUpdate` and `OnDelete`. Shared informers are created once per resource type per process. Many controllers share them, so one watch connection serves all of them.

A lister gives read-only access to that local cache. Reconcile logic reads from listers, which are cheap and may be slightly stale, and it writes to the API server directly. Stale reads are tolerated because writes are conditional on `resourceVersion`, and reconciliation repeats. If the controller reads an old copy, its write is rejected with a conflict, and the next pass reads the fresh copy and tries again.

Resync is a safety net. It periodically re-delivers every cached object as an update event, even when nothing changed. In kube-controller-manager's informers, the default period is 10 hours, and you can configure it. Resync exists for the rare case where a watch missed something, so the controller gets a second chance to notice drift.

Event handlers enqueue the key of the affected object, written `namespace/name`, or the key of its owner. They do not enqueue the object itself. The work queue deduplicates keys, so many events for one object collapse into one pending key. It also keeps one worker per key at a time. It supports rate-limited requeues, with exponential backoff on error, bucket limiters and delayed adds. Exponential backoff means each failed retry waits longer than the one before it, so a broken object does not hammer the API.

Workers run as N goroutines. A goroutine is a lightweight thread of execution in Go. Each worker pops a key, calls `Reconcile`, and then calls `Forget` or `AddRateLimited`, depending on the result. Event handlers also map secondary resources to their owners. When a Pod changes, the handler enqueues its owning ReplicaSet. When a Node changes, it enqueues the pods or DaemonSets that node affects. This watch-children, reconcile-parent pattern sits at the center of every operator. You watch the small objects that change often, and you reconcile the big object that cares about them.

Local caches matter for scale. With 5,000 nodes and 150,000 pods, hundreds of controllers cannot each issue LIST calls for every decision. The informer pattern keeps one watch per type per process, and each read from the local cache costs O(1). In plain words, the time to read one object does not grow as the cluster grows. Your own controllers should follow the same split: read from listers, and write to the API server. As you read the rest of this section, keep that split in mind, because almost every controller bug traces back to breaking it.

### 3. Built-in controllers (a tour)

Every cluster ships with a set of controllers that already run your workloads. You do not install them. They are part of kube-controller-manager and the cloud controller manager. Knowing what each one owns tells you where to look when an object changes without your input. The tour below goes through the ones you will meet most often.

#### Deployment → ReplicaSet → Pod

When you roll out a new image, old pods disappear while new ones come up. The chain from Deployment to ReplicaSet to Pod does that work, and it is worth knowing well. Each link has one job. The Deployment decides which version should exist and how fast to change. The ReplicaSet keeps a fixed number of identical pods alive. The Pod is the unit that actually runs. Splitting the work this way is why a rollback is fast. The old ReplicaSet still exists, and the Deployment can simply scale it back up.

The Deployment controller owns ReplicaSets. For each unique pod template hash, it keeps one ReplicaSet named `<deployment>-<hash>`. The hash is a fingerprint of the pod template, so a changed template gets a new fingerprint and a new ReplicaSet. When the template changes, it creates a new ReplicaSet and shifts replicas between the old and new ones. The shift follows the strategy. `RollingUpdate` uses `maxSurge` and `maxUnavailable`, given as percentages or counts. `maxSurge` is how many extra pods may exist during the change, and `maxUnavailable` is how many may be missing. `Recreate` replaces the pods instead. The controller tracks `progressDeadlineSeconds` and sets conditions named `Progressing`, `Available` and `ReplicaFailure`. The `revisionHistoryLimit` setting keeps old ReplicaSets, so you can roll back with `kubectl rollout undo`. The `minReadySeconds` setting delays counting a pod as available, so a pod that crashes after one second is not treated as healthy.

The ReplicaSet controller makes the number of pods that match its selector equal to `spec.replicas`. It creates pods from its template and deletes the extras. When it has to choose, it prefers pods that are unscheduled, not ready, recently created, or on nodes with more replicas. It uses ownerReferences to adopt or orphan pods. Adoption and orphaning are covered in section 4.

Creating a pod is just writing a Pod object. The scheduler and kubelet take it from there. That is a key point. The ReplicaSet controller never talks to a node. It writes an object to the API, and the rest of the system responds to that object.

Try these commands to watch the chain at work. Each one shows a different link. Run them in order, and keep a second terminal open for the watch commands.

```bash
kubectl create deployment web --image=nginx:1.27 --replicas=3
kubectl get deploy,rs,pods -l app=web -o wide
kubectl get rs -l app=web -o jsonpath='{range .items[*]}{.metadata.name}{" owner="}{.metadata.ownerReferences[0].name}{"\n"}{end}'
kubectl set image deploy/web nginx=nginx:1.27.1      # new ReplicaSet, rolling shift
kubectl rollout status deploy/web; kubectl rollout history deploy/web; kubectl rollout undo deploy/web
kubectl delete pod -l app=web --wait=false           # ReplicaSet recreates them
```

Notice that the image change creates a new ReplicaSet, while the Deployment keeps its name. The old ReplicaSet does not disappear. It is scaled to zero and kept, which is what makes `rollout undo` work.

#### StatefulSet

A StatefulSet suits workloads where each replica needs its own identity, network address and storage. Think of a database cluster, where the primary is always node zero and each replica must find its own data again after a restart. Pods are named `<name>-0` through `<name>-N-1`. Each one keeps a stable network ID through a headless Service. A headless Service has no virtual IP, so DNS returns the address of each pod directly. Each pod gets its own PVCs from `volumeClaimTemplates`, and those claims survive pod deletion. The data stays with the identity, even when the pod moves to another node.

The `podManagementPolicy` sets the order. `OrderedReady` creates and scales pods in order, and it waits for each pod to become Ready. `Parallel` starts pods without that wait. Updates use `RollingUpdate`, which goes in reverse ordinal order and can use `partition` for canaries, or they use `OnDelete`. A `partition` value means only pods with an ordinal at or above that number receive the new version, which lets you test a change on a few replicas first.

The controller never runs two pods with the same ordinal. It never deletes PVCs automatically, unless `persistentVolumeClaimRetentionPolicy` says so. Teams use StatefulSets for databases, Zookeeper and etcd, and for some distributed training coordinators.

#### DaemonSet

A DaemonSet ensures one pod per eligible node. Eligibility comes from `nodeSelector` or affinity, together with tolerations. The controller creates pods with node affinity for each node, and the default scheduler places them, as it has since 1.12. The controller also handles nodes being added and removed, and it does rolling updates with `maxUnavailable` and `maxSurge`. In GPU clusters, the DaemonSets you will meet include the NVIDIA device plugin, the DCGM exporter, GPU feature discovery, CNI agents, log shippers and node-problem-detector. Each one is a per-node agent, so each one belongs on every GPU node, and none of them should run once for the whole cluster.

#### Job and CronJob

The Job controller runs pods to completion. A Job is for work that ends, such as a training run or a data migration, unlike a Deployment that runs forever. Its settings include `completions`, `parallelism`, `backoffLimit`, `activeDeadlineSeconds` and `ttlSecondsAfterFinished`. With `completionMode: Indexed`, each pod gets a `JOB_COMPLETION_INDEX`, which suits sharded work and distributed training workers. The index works like a seat number, so each worker knows which slice of the data is its own. The `podFailurePolicy` setting treats specific exit codes or disruptions differently. For example, you can keep node-drain evictions from counting toward the backoff, so a planned maintenance window does not fail a training run. The `suspend` setting lets queue managers such as Kueue create Jobs in a suspended state and unsuspend them on admission. `managedBy` and elastic scaling appear in newer releases.

The CronJob controller creates Jobs on a schedule. Its `concurrencyPolicy` takes `Allow`, `Forbid` or `Replace`. `Forbid` skips a run when the previous one is still going, and `Replace` cancels the old run in favor of the new one. You also set `startingDeadlineSeconds`, history limits and time zones. Training operators such as PyTorchJob, MPIJob, RayJob and JobSet build on the same ideas, with gang semantics. Gang semantics means all the workers of one job start together or not at all, because a distributed run with half its workers is useless.

#### Node lifecycle and eviction

The node lifecycle controller watches Node leases and status. A lease is a small object that each kubelet renews regularly, like a heartbeat. If heartbeats stop for `node-monitor-grace-period`, which defaults to 40 s, the controller sets the Node `Ready` condition to `Unknown`. It also adds the taint `node.kubernetes.io/unreachable:NoExecute`, or `not-ready`. A taint marks a node as unwelcome, and `NoExecute` goes further than `NoSchedule` by also evicting pods that do not tolerate it.

Pods tolerate those taints for `tolerationSeconds`, which defaults to 300 s. The `DefaultTolerationSeconds` admission plugin adds that toleration automatically. Toleration here means "I can wait this long before I must leave." When the period ends, taint-based eviction deletes the pods, so controllers can recreate them elsewhere. The NoExecute manager carries out this eviction.

For GPU training, you often change these values. Elastic jobs may use shorter tolerations for quick recovery. Longer tolerations ride out brief network flaps, so a switch reboot does not kill a three-day run. Pods with local state need explicit handling, because an eviction deletes whatever is local to the pod.

A deleted pod on an unreachable node stays stuck in `Terminating` until the kubelet returns, the node object is deleted, or someone force deletes the pod. StatefulSets do not replace pods that are stuck terminating, because that would risk split-brain, unless the node is confirmed gone. Newer releases handle non-graceful shutdowns with the `node.kubernetes.io/out-of-service` taint. Section 7 explains why this is the right safety choice.

### 4. Owners, selectors, finalizers, conditions

![Owners, selectors, finalizers and conditions](/img/linux-prelims/70g-k8s-controllers-owners-finalizers.jpg)

*Figure: How controllers use owner references, finalizers and conditions, and how they fail.*

#### Reconciliation loops and the loose link to Pods

A reconciliation loop compares two things. The desired state is what you asked for, such as three replicas of a `kuard` Pod. The current state is what the cluster shows right now, such as two running `kuard` Pods. The loop keeps observing and acts to close the gap, here by creating one more `kuard` Pod.

The same single loop also handles a manual scale up or down, a node failure, and a node that rejoins the cluster after being absent. A node that comes back after an hour does not need a special rule. The loop simply sees the current state and the desired state, and it closes whatever gap is left. That is why this pattern is so useful. It is goal driven and self-healing, yet it fits in a few lines of logic. Reconciliation loops appear all over Kubernetes, including the built-in controllers in this chapter.

Decoupling is a key theme in Kubernetes. The core concepts are modular, so each one can be swapped or replaced with another component. The link between a ReplicaSet and its Pods is loosely coupled. The ReplicaSet creates and manages the Pods, but the two remain decoupled objects. It identifies its Pods with label queries, and it creates them through the same Pod API you use directly. Because the link is loose, you can move a pod out of the ReplicaSet's care without deleting it. Decoupling enables several important behaviors, covered in the subsections that follow.

#### Finalizers

Strings in `metadata.finalizers` block deletion. The API server sets `deletionTimestamp` and keeps the object until its owning controller removes each finalizer after cleanup. A finalizer is a sticky note that says "do not finish deleting me yet, because cleanup is still pending." Examples include `kubernetes.io/pv-protection`, `foregroundDeletion`, `batch.kubernetes.io/job-tracking`, and your operator's `example.com/cleanup`.

A resource stuck in `Terminating` almost always has an unfulfilled finalizer. Fix the controller that should remove it, not only the finalizer list. Removing a finalizer by hand skips the cleanup, which can leak cloud disks, IPs and load balancers. The cleanup was there for a reason, so removing the note only hides the work that never happened.

#### Status and conditions

By convention, `status.conditions[]` entries carry `type`, `status` (`True`, `False` or `Unknown`), `reason` (a CamelCase, machine-readable value), `message`, `lastTransitionTime` and `observedGeneration`. Consumers such as `kubectl wait --for=condition=Available`, GitOps health checks and Kueue rely on them. A condition is a small, structured answer to a yes-or-no question, such as "is this Deployment available?" Tools can read it without understanding the rest of the object.

A good controller sets Ready, Progressing or Degraded style conditions, each with an actionable reason. It writes `status` through the `/status` subresource, so spec edits and status writes do not conflict. When you build your own controller, use `/status` for status writes from the start. Writing to the whole object would let a status update and a spec edit collide, and it would make the controller respond to its own writes.

### 6. Failure modes and diagnostics

A controller problem usually shows up as a symptom on an object: a rollout that stalls, a pod that keeps coming back, or a namespace that never finishes deleting. The symptom is what you see first, and the cause hides behind it. The table below maps each symptom to its likely cause and to the check that confirms it. Start with the symptom you see, and work through the checks in order.

| Symptom | Likely cause | How to check |
|---|---|---|
| Object stuck, no events | Controller not running (leader missing), RBAC denies it, webhook blocks writes | Controller logs, `kubectl get lease`, API audit, admission webhooks |
| Deployment rollout stuck | New pods Pending/CrashLoop, readiness never passes, `maxUnavailable: 0` with no capacity, quota exceeded | `kubectl rollout status`, `describe rs`, events, `ProgressDeadlineExceeded` condition |
| Pod keeps being recreated | Controller reconciling a crash/eviction; or two controllers fighting over the same object | `ownerReferences`, controller logs, `managedFields` |
| Reconcile hot loop | Controller updates the object every pass (non-idempotent write, status change triggers itself) | Rate of writes in audit, metrics, `resourceVersion` churn; add change detection, ignore status-only updates (predicates) |
| Controller lag | Work queue depth high, workers too few, slow external calls | `workqueue_depth`, `workqueue_queue_duration_seconds`, `workqueue_work_duration_seconds` |
| 409 Conflict errors in logs | Concurrent writers | Expected occasionally; excessive means fighting actors or stale cache; use patch/SSA |
| Namespace stuck Terminating | Finalizers, unavailable aggregated API (metrics.k8s.io), CRD instances blocked | `kubectl get ns x -o json \| jq .status.conditions`, `kubectl api-resources` errors |
| Pods Terminating forever on a dead node | kubelet unreachable | Wait for node deletion, force delete only if sure the node is down; `out-of-service` taint |
| Replicas flap after HPA | HPA and manifest both set replicas (GitOps) | Omit `replicas` in GitOps manifests, or `ignoreDifferences` |
| Orphans after delete | `--cascade=orphan`, missing ownerRefs in custom controllers | GC rules |

You can use the table as a starting point, because some symptoms have more than one possible cause. Start with the row that matches your symptom. If several rows seem to fit, check the cheapest one first, usually the controller logs or the lease holder, because those take seconds to read. If the controller uses controller-runtime, it exposes metrics you can chart. These include `controller_runtime_reconcile_total{result}`, `controller_runtime_reconcile_time_seconds`, `controller_runtime_active_workers`, `workqueue_*` and `rest_client_requests_total`, along with the leader election gauges.

### 9. Common mistakes

Watch for these mistakes in your own controllers and in your manifests. Most of them come from one of two habits. Either a controller remembers things instead of recomputing them, or a human edits the wrong object.

- Writing controllers that react to events (edge-triggered) and keep internal state, instead of recomputing from the API.
- Updating status in a way that triggers another reconcile of the same object endlessly, with no predicates or change detection.
- Having many controllers LIST from the API server instead of using shared informers.
- Not setting ownerReferences on children, which causes orphans and leaks, or setting two controller owners.
- Relying on finalizers without making sure the controller will run at deletion time, such as uninstalling the operator before deleting its CRs.
- Ignoring `409 Conflict` responses, or retrying without backoff.
- Letting remediation controllers act on every alert without budgets.
- Running controllers without leader election, or with long lease durations that slow failover.
- Mixing GitOps-declared replica counts with HPA.
- Treating `kubectl delete pod` as a fix for something a controller will recreate identically.

### 10. Interview angles

Use these questions to test yourself. Answer each one in your own words, out loud, before you read the matching section.

- What is a Kubernetes controller? Explain the reconcile loop, and why it is level-triggered.
- How do informers, caches and work queues reduce load on the API server?
- Walk through what happens when you delete a pod owned by a ReplicaSet. What happens when a node dies?
- How does a Deployment roll out a new version? What are `maxSurge` and `maxUnavailable`?
- What are ownerReferences and finalizers? Why is your namespace stuck Terminating?
- How does leader election work, and what happens during failover?
- How would you design a controller that cordons unhealthy GPU nodes safely?
- Why do we have both Deployment and ReplicaSet?

### Checkpoint questions (20)

<details>
<summary>1. Why does `Reconcile(ctx, req)` accept only a `namespace/name` key instead of the event payload (`ADDED` / `MODIFIED` / `DELETED` + old/new object)?</summary>

Passing only the key is how the design enforces **level-triggered reconciliation**. Two things make it work for you:
1. The object may change 5 more times between the moment an event is enqueued and the moment a worker pops the key. The `WorkQueue` collapses all of those changes into one deduplicated key.
2. When `Reconcile(key)` runs, it reads the latest snapshot of the object and its children from the local Informer `Lister` cache. It compares that snapshot with the desired state and acts on the current difference. If the object is gone (`apierrors.IsNotFound(err)`), `Reconcile` knows it was deleted and returns `nil`.
</details>

<details>
<summary>2. Trace the path of a watch event through `client-go`: `Reflector` -> `DeltaFIFO` -> `SharedInformer` -> `Indexer` -> `ResourceEventHandler` -> `WorkQueue` -> `Worker` (*Kubernetes Programming with Go*, Chapter 6).</summary>

1. `Reflector` lists the resource from `kube-apiserver` at a `resourceVersion` and opens a `WATCH` stream. It pushes `(DeltaType, Object)` items into a `DeltaFIFO` queue.
2. `SharedInformer` pops items from the `DeltaFIFO`, updates the thread-safe local `Indexer` cache, and fires the registered `ResourceEventHandler` callbacks (`OnAdd`, `OnUpdate`, `OnDelete`).
3. `ResourceEventHandler` extracts the `namespace/name` key of the object, or of its parent owner through `ownerReferences`. It then calls `queue.Add(key)` on the rate-limiting `WorkQueue`.
4. `Worker` goroutines call `queue.Get()`, run `Reconcile(key)`, and call `queue.Done(key)`. They then call `queue.Forget(key)` on success, or `queue.AddRateLimited(key)` on error, which applies exponential backoff. You can follow these four hops when you need to find where an event gets stuck.
</details>

<details>
<summary>3. How does a `client-go` `WorkQueue` prevent two worker goroutines from reconciling the exact same object (`default/web`) at the same time?</summary>

The `WorkQueue` keeps two internal sets next to its FIFO slice (`queue`): `dirty` and `processing`.
- When `Add("default/web")` is called, the key goes into `dirty`. If the key is not already in `processing`, it is appended to `queue`. Adding the same key again while it sits in `dirty` does nothing. That is the deduplication.
- When Worker 1 calls `Get()`, the key leaves `dirty` and moves into `processing`.
- If another watch event for `"default/web"` arrives while Worker 1 is still running `Reconcile`, the key goes back into `dirty`. It is not appended to `queue`, because it is in `processing`.
- Only when Worker 1 finishes and calls `Done("default/web")` does the queue see the key in `dirty` and re-append it to `queue`, for one more sequential pass.
</details>

<details>
<summary>4. What is the \"Watch Children, Enqueue Parent\" pattern in Kubernetes controllers?</summary>

A `ReplicaSet` controller reconciles `ReplicaSet` objects, but it must react right away when a child `Pod` crashes or is deleted. Rather than write a separate reconcile loop for Pods, it registers an Informer event handler on Pods. That handler inspects `pod.metadata.ownerReferences` where `controller: true`, finds the owning ReplicaSet's `namespace/name`, and enqueues that key into the ReplicaSet work queue (`EnqueueRequestForOwner` in `controller-runtime`).
</details>

<details>
<summary>5. Why does Kubernetes separate `Deployment` and `ReplicaSet` into two distinct controllers instead of having `Deployment` manage Pods directly (*Kubernetes: Up and Running*, Chapters 9 and 10)?</summary>

Each controller does one job. A `ReplicaSet` keeps $N$ identical Pods running for a single, immutable pod template hash, such as `kuard-2738859366`. A `Deployment` handles the change from one version to the next by orchestrating several ReplicaSets. It scales the new ReplicaSet (`v2`) up while it scales the old one (`v1`) down, following `maxSurge` and `maxUnavailable`. It also tracks `revisionHistoryLimit`, which makes an instant rollback possible with `kubectl rollout undo`.
</details>

<details>
<summary>6. In *Kubernetes: Up and Running*, Chapter 9, how do you quarantine a misbehaving Pod for live debugging without its `ReplicaSet` terminating it or leaving your service under-replicated?</summary>

Remove the label that matches the `ReplicaSet`'s selector, or change it:
```bash
kubectl label pod web-xxxx app-
```
On its next reconcile pass, the `ReplicaSet` controller sees that `web-xxxx` no longer matches `app=web`. It removes the ownerReference, which orphans `web-xxxx` so it keeps running untouched. You can then use `kubectl exec`, `nsenter` or `nvidia-smi` to inspect it. At the same time, the controller creates a new healthy Pod, so the service stays at full capacity.
</details>

<details>
<summary>7. When a `ReplicaSet` scales down (for example, from 5 replicas to 3), how does the `ReplicaSet` controller choose which 2 Pods to delete first?</summary>

The controller does not delete pods at random. The order matters for a service that is already serving traffic. Deleting a pod that has not finished starting costs you nothing, while deleting a healthy, busy pod costs you a request. It sorts the candidates and deletes the least valuable or most problematic pods first, in this order:
1. Unscheduled (`Pending`) pods, where `spec.nodeName == ""`, go before scheduled pods.
2. Pods with the annotation `controller.kubernetes.io/pod-deletion-cost` go next, lowest integer cost first.
3. Pods on nodes with more replicas of this ReplicaSet go next, which keeps the surviving replicas spread across nodes.
4. Not-Ready pods go before Ready pods.
5. Pods that have been Ready for the shortest time go last. That means the newest pods, or those with higher restart counts.
</details>

<details>
<summary>8. How does a `StatefulSet` differ from a `Deployment` in pod naming, network identity, storage, and scaling order?</summary>

- Pods get stable ordinal names, `<name>-0`, `<name>-1`, up to `<name>-(N-1)`. They also get deterministic hostnames instead of random hashes.
- A headless Service (`clusterIP: None`) gives each pod a stable DNS name: `<pod-name>.<service-name>.<ns>.svc.cluster.local`.
- `volumeClaimTemplates` create a dedicated PVC (`data-<name>-0`) for each ordinal. That PVC stays bound to `<name>-0` across restarts and rescheduling onto other nodes.
- With `podManagementPolicy: OrderedReady`, the StatefulSet scales up from `0 -> 1 -> 2`, waiting for each pod to become Ready. It scales down in reverse, `2 -> 1 -> 0`, and rolls updates in reverse too. An optional `partition: K` canary gate means only ordinals $\ge K$ update.
</details>

<details>
<summary>9. Why does a `StatefulSet` refuse to replace a Pod on a dead/unreachable node while the Pod is stuck in `Terminating`, and how does the `node.kubernetes.io/out-of-service` taint solve this?</summary>

A StatefulSet guarantees at most one Pod per ordinal index, such as `web-0`. That rule prevents two writers from corrupting the same database volume, a failure known as split-brain. So the StatefulSet controller does not create a replacement `web-0` on another node until the kubelet on the old node confirms that the old `web-0` container has stopped. If the old node crashed or lost its network, `web-0` stays stuck in `Terminating` indefinitely.
Once an admin or fencing automation confirms that the dead host is powered off, through IPMI/Redfish or a cloud API, the taint `node.kubernetes.io/out-of-service=nodeshutdown:NoExecute` tells the control plane that the node is fenced. The control plane then force-completes pod termination and detaches volumes. That lets the StatefulSet and multi-node GPU jobs reschedule cleanly.
</details>

<details>
<summary>10. In *Kubernetes: Up and Running*, Chapter 12, what are the three `Job` concurrency patterns, and how does `completionMode: Indexed` work for distributed training?</summary>

The three patterns in *Kubernetes: Up and Running*, Chapter 12 (Table 12-1), are these:
- One-shot (`completions: 1, parallelism: 1`) runs a single Pod to exit `0`.
- Parallel fixed completions (`completions: N, parallelism: M`) runs up to $M$ Pods at once, until $N$ total successful completions occur.
- Work queue with parallel consumers (`completions` unset, `parallelism: M`) has $M$ workers pull tasks from an external queue until it is empty.

With `completionMode: Indexed`, which is used for multi-node PyTorch or MPI training, each Pod gets a unique, stable index from `0` to `completions - 1`. The index appears in `JOB_COMPLETION_INDEX` and in the pod hostname `<job>-<index>`. It maps directly to `RANK` or `NODE_RANK` in distributed training, without needing a StatefulSet.
</details>

<details>
<summary>11. In a Kubernetes `Job`, what is the difference between `restartPolicy: OnFailure` and `restartPolicy: Never` (*Kubernetes: Up and Running*, Chapter 12), and what does `podFailurePolicy` add?</summary>

- `restartPolicy: OnFailure`: If the container exits non-zero, the local `kubelet` restarts it in place on the same node, with exponential crash-loop backoff. This continues until the container succeeds or the Job's `backoffLimit` is reached.
- `restartPolicy: Never`: If the container exits non-zero, the `kubelet` leaves the failed Pod untouched, which keeps its logs and node placement for post-mortem debugging. The Job controller creates a new replacement Pod, which `kube-scheduler` can place on a different, healthy GPU node. You can inspect the failed Pod afterward, because it is still there.
- `podFailurePolicy` lets you write rules based on container exit codes. For example, exit code `42` means a non-retryable config error, so the rule is `FailJob` immediately, without wasting GPU hours on retries. It also matches Pod conditions such as `DisruptionTarget`. A node drain or spot preemption maps to `Ignore`, so infrastructure evictions do not use up the Job's `backoffLimit`.
</details>

<details>
<summary>12. How does `suspend: true` on a `Job` (or `JobSet` / `PyTorchJob`) enable batch queue managers like `Kueue`?</summary>

When a user submits a Job managed by Kueue, a mutating admission webhook sets `spec.suspend: true` at creation. While `suspend` is true, the built-in Job controller creates zero Pods. That way, unqueued jobs do not flood `kube-scheduler` or partially claim GPUs, which could deadlock. Once Kueue verifies that there is enough `ClusterQueue` GPU quota for the entire job, which is gang admission, it patches `spec.suspend: false` and injects nodeSelector/flavor labels. That triggers the Job controller to create all the Pods at once.
</details>

<details>
<summary>13. What fields belong in an `OwnerReference` (*Kubernetes Programming with Go*, Chapter 3), and what is the difference between `controller: true` and `blockOwnerDeletion: true`?</summary>

An `OwnerReference` (`metav1.OwnerReference`) contains `apiVersion`, `kind`, `name`, `uid`, `controller` (a `*bool`) and `blockOwnerDeletion` (also a `*bool`). The two flags do different jobs:
- `controller: true` marks this owner as the managing controller of the child. An object can have several ownerReferences for garbage collection, but at most one entry may have `controller: true`.
- `blockOwnerDeletion: true` matters under Foreground cascading deletion. The garbage collector keeps the owner in `Terminating`, under the `foregroundDeletion` finalizer, until every child with `blockOwnerDeletion: true` has been deleted.
</details>

<details>
<summary>14. What causes a \"Reconcile Hot Loop\" in a custom controller, and what two practices prevent it?</summary>

A reconcile hot loop happens when `Reconcile(key)` writes to the object, or to its `.status`, on every pass, even when nothing meaningful changed. Examples include writing `status.lastChecked = time.Now()`, or re-applying a child spec with unsorted slice elements. Each write increments `metadata.resourceVersion`, fires an `OnUpdate` watch event back into the Informer, and re-enqueues `key` in an endless, tight loop.

Two practices prevent it:
1. Write only when the state actually differs. Never put wall-clock timestamps that change on every pass into `status`. Update `lastTransitionTime` only when a condition's `status` flips between `True`, `False` and `Unknown`.
2. Use `GenerationChangedPredicate`, or ignore status-only updates, on the primary resource watch. Updating `/status` does not increment `metadata.generation`, so it no longer re-triggers `Reconcile`.
</details>

<details>
<summary>15. Why does a `Namespace` get stuck in `Terminating` state, and how do you diagnose and resolve it safely?</summary>

When you delete a Namespace, the namespace controller must delete every resource inside it before it removes the `kubernetes` finalizer from `namespace.spec.finalizers`. A namespace can get stuck in `Terminating` for two reasons.
1. A resource inside the namespace has an unfulfilled finalizer. For example, a CRD instance whose operator was already uninstalled, or a PVC that is still mounted. Find it with:
   `kubectl api-resources --verbs=list --namespaced -o name | xargs -n 1 kubectl get --show-kind --ignore-not-found -n <ns>`
2. An unavailable `APIService` blocks the namespace controller. If you are stuck on a namespace, check this cause second. An aggregated API server, such as a broken `metrics-server` or a custom adapter, can be the cause. The controller cannot list resources in that API group to verify the namespace is empty. If `kubectl get apiservices` shows an `APIService` with `AVAILABLE = False`, fix it or delete it. The namespace then finishes deleting immediately. `kubectl get ns <ns> -o json | jq .status.conditions` shows the exact blocker.
</details>

<details>
<summary>16. What are the default `Lease` leader-election timings (`leaseDuration`, `renewDeadline`, `retryPeriod`), and why does a leader controller deliberately `os.Exit(1)` if it loses its lease?</summary>

- The defaults are `leaseDuration` = 15s, `renewDeadline` = 10s and `retryPeriod` = 2s.
- The old leader exits as soon as it fails to renew within `renewDeadline` (10s). Suppose it hit a network partition or a GC pause, and it kept running its worker goroutines after `leaseDuration` (15s) expired. A standby replica would then acquire the Lease, and two active leaders would reconcile the cluster at once. That is split-brain. Crashing as soon as `renewDeadline` expires stops all worker goroutines before the new leader takes over at 15s.
</details>

<details>
<summary>17. Which Prometheus metrics tell you that a controller inside `kube-controller-manager` or an Operator is falling behind?</summary>

1. `workqueue_depth{name="<controller>"}` counts the keys waiting in the queue for a worker. It should return to `0` after bursts. A depth that keeps climbing means the workers cannot keep up.
2. `workqueue_queue_duration_seconds_bucket` shows how long keys wait in the queue before a worker pops them.
3. `workqueue_work_duration_seconds_bucket`, which is `controller_runtime_reconcile_time_seconds`, shows how long each `Reconcile` run takes. You can chart all four metrics side by side.
4. `workqueue_retries_total`, which is `controller_runtime_reconcile_errors_total`, gives the rate of failed reconciles that trigger exponential backoff requeues.
</details>

<details>
<summary>18. What is the role of the `Informer` Resync Period (`resyncPeriod`, default 10 hours in `kube-controller-manager`), and why shouldn't you set it to 5 seconds?</summary>

At each `resyncPeriod`, the Informer walks every object in its local cache and fires synthetic `OnUpdate(oldObj, newObj)` events, where `oldObj == newObj`. This re-enqueues each object as a safety net against bugs or missed external state changes. Set the period to 5 seconds in a large cluster, and the controller re-reconciles every single object every 5 seconds. That burns CPU and API server write QPS for no reason. Use watches for Kubernetes resources. Use a targeted `RequeueAfter` only for specific objects that wait on external operations that cannot be watched. If you are tempted to shorten the resync period to chase a bug, look for the bug in the watch logic instead.
</details>

<details>
<summary>19. Why must an automated GPU node health remediation controller enforce a global concurrency budget (`max_concurrent_cordons` / disruption budget)?</summary>

Suppose a bad NCCL environment variable, a faulty DCGM exporter upgrade, or a power or cooling spike makes 80% of the nodes in a 500-node GPU cluster report a health alert at once. That is 400 nodes. Without a blast-radius concurrency budget, such as never cordoning or draining more than 2 nodes or 5% of the pool without human approval, a naive remediation controller cordons and drains all 400 GPU nodes. A false alarm or a minor issue then becomes a total cluster outage.
</details>

<details>
<summary>20. Why does running `kubectl edit pod` or `kubectl delete pod` rarely fix a configuration bug on a workload managed by a `Deployment` or `DaemonSet`?</summary>

The Pod is owned by a ReplicaSet or DaemonSet controller, through its `ownerReferences`. Deleting the Pod only makes the controller create an identical new Pod from the unchanged `spec.template`, usually within milliseconds. You must always modify the top-level owning controller's `spec.template`, in the Deployment, StatefulSet, DaemonSet or Job YAML in Git. Then the controller rolls out the fix.
</details>
