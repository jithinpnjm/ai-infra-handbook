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

"kubectl is timing out, so the cluster is down" hides several possible failures: an overloaded API server, slow etcd, a broken network path. Only a map of the whole cluster splits that sentence into separate questions. Two rules explain most of the architecture, and almost every failure breaks one of them.

1. **The API server is the only component that reads and writes etcd.** The scheduler, controllers, kubelets, kube-proxy, operators and `kubectl` all talk to the API server instead. That gives one place for authentication, authorization, admission, validation, defaulting, versioning and auditing.
2. **Components do not call each other to say "do X".** They write desired state to the API as objects, then **watch** for changes that matter to them and act. The scheduler does not tell the kubelet to run a pod; it writes `spec.nodeName` into the Pod object. The kubelet watches for pods bound to its node and starts the containers. This decoupling is why Kubernetes tolerates component restarts and is extensible: a new component just watches the objects it cares about.

### 2. Control plane components

The control plane holds the cluster's state and makes its decisions. Each part has a narrow job. When `kubectl apply` hangs, read this section as a list of suspects.

#### kube-apiserver

Every request goes through kube-apiserver, a stateless, horizontally scalable HTTPS server on port 6443 by default (stateless, so run several behind a load balancer). It exposes the API as REST resources grouped by API group and version (`/api/v1/pods`, `/apis/apps/v1/deployments`). `watch` streams change events over long-lived HTTP connections. It also proxies `exec`, `attach` and `portforward` to kubelets, serves aggregated APIs (metrics-server, custom API servers), discovery endpoints and OpenAPI (the schema that describes every field of every object).

Each request passes a pipeline: authentication (certs, tokens, OIDC, webhook) checks who you are; authorization (RBAC, Node, webhook) checks what you may do; admission runs next (mutating can change the object, validating can only accept or reject); then the object is persisted to etcd and the response returns. **API Priority and Fairness (APF)** queues requests by flow (a group of similar requests, such as all writes from one controller) so one noisy client cannot crowd out the rest.

kube-apiserver keeps objects in an in-memory watch cache and serves most reads and watches from it rather than etcd (details in 5.5).

#### etcd

etcd is a distributed, consistent key-value store using Raft (consensus: several machines agree on one sequence of writes even when some fail). Clients connect on 2379, peers on 2380. It holds **all cluster state**: objects serialized as protobuf under keys like `/registry/<group>/<resource>/<namespace>/<name>`, plus leases and events.

Quorum is the smallest majority that must agree before a write counts. A 3-member cluster has quorum 2 and tolerates 1 failure. A 5-member cluster tolerates 2. A 4-member cluster has quorum 3, so it still tolerates only 1, which is why odd member counts are standard.

Performance depends on disk fsync latency, network latency between members, and database size. etcd waits for fsync before answering a write, so a slow disk slows every write in the cluster. Use SSD or NVMe. Default quota is 2 GiB, suggested maximum 8 GiB. etcd is the most critical stateful component, so backups and restore drills are mandatory (see 5.20).

#### kube-scheduler

The scheduler watches for Pods with no `spec.nodeName`. The **scheduling cycle** filters out nodes that cannot run the Pod, scores the survivors and selects one. The **binding cycle** writes a `Binding` to the API. Filtering is yes-or-no ("enough free GPUs?"); scoring is ranking ("least full node?").

It is plugin-based (Scheduling Framework) with extension points `PreFilter`, `Filter`, `PostFilter` (preemption: removing lower-priority pods to make room), `Score`, `Reserve`, `Permit` and `Bind`. It does not start containers and does not look at node runtime state beyond what the API provides: allocatable resources, labels, taints, volume topology and existing pods. It never checks whether the image is already on the node (image locality can be a scoring input, but nothing is guaranteed).

Example: a training pod asks for GPUs. Node A has none free, so Filter removes it. B and C pass; Score prefers C (more room). The scheduler writes the binding for C and nothing else happens until C's kubelet notices.

Multiple schedulers can run side by side through `spec.schedulerName` (Volcano, a custom GPU-topology scheduler); a pod that names one is ignored by the others (5.18).

The scheduler only decides and writes the binding; the kubelet starts. So a scheduler outage leaves running pods alone, and a Pending pod with no events usually points at the scheduler.

#### kube-controller-manager

One binary that runs many **controllers**, each a control loop for one kind of object: read current state, compare with desired, make a small change. Examples: node lifecycle (marks nodes NotReady, evicts pods), ReplicaSet, Deployment, StatefulSet, DaemonSet, Job, CronJob, EndpointSlice, Namespace, ServiceAccount, PV/PVC binding and attach/detach, HPA, garbage collector (follows ownerReferences), TTL, certificate signing.

Controllers use **informers** (list and watch, local cache) and work queues (objects needing attention, handled in turn). Leader election keeps one instance active among replicas (5.6).

Find the controller that owns the object you are debugging: a Deployment that never creates pods points at the Deployment/ReplicaSet controller; a Service without endpoints points at the EndpointSlice controller.

#### cloud-controller-manager

Separates out cloud-provider logic: the node controller deletes nodes whose VM is gone, the route controller handles routes, the service controller creates cloud load balancers for `Service type=LoadBalancer`, plus volume integrations. On bare metal or GPU clouds it may be absent; MetalLB, kube-vip or a provider controller may replace it. Check before planning load balancing, or a `Service type=LoadBalancer` stays pending forever.

### 3. Node components

![Kubernetes node components, ports and trust](/img/linux-prelims/70b-k8s-node-ports.jpg)

*Figure: kubelet, kube-proxy, the container runtime, and ports and trust between components.*

When a node flips to `NotReady`, the components on it are the first suspects.

- **kubelet**: the node agent. It registers the node and sends heartbeats as Lease objects in `kube-node-lease` (roughly every 10 s) plus node status updates. It watches pods bound to its node and its static pod manifests directory, drives the runtime through CRI, mounts volumes with CSI node plugins, runs probes, manages cgroups and QoS, enforces eviction under pressure, and reports pod and node status. It serves an authenticated API on port 10250 for `exec`, `logs` and `/metrics/cadvisor`. It usually runs as a systemd service, not a pod, because it must start pods.
- **Container runtime** (5.2): containerd or CRI-O, plus an OCI runtime.
- **kube-proxy** (or a replacement): programs Service virtual IPs with iptables, IPVS or nftables rules (5.10). An eBPF CNI such as Cilium can replace it.
- **CNI plugin**: attaches pod network namespaces to the cluster network, gives pod-to-pod connectivity and optionally NetworkPolicy (5.13-5.15). Usually a DaemonSet agent, binaries under `/opt/cni/bin`, config in `/etc/cni/net.d`.
- **Node-level agents** are common in AI clusters: NVIDIA device plugin or DRA driver (advertise GPUs), GPU Feature Discovery and NFD (labels), DCGM exporter (metrics), node-problem-detector, log shippers, CSI node drivers, RDMA and SR-IOV device plugins, Multus, kata or sandbox runtime installers.

#### Inspecting nodes (`Capacity` vs `Allocatable` and `Conditions`) and `kube-system`

First commands every operator runs after connecting `kubectl`:

1. **`kubectl version` and the version skew policy.** `kubectl` may be within one minor version of kube-apiserver in either direction. In an HA cluster, API servers may differ by at most one minor version during upgrades. Controller-manager, scheduler and cloud-controller-manager must not be newer than the API server and may be one minor older. The kubelet may be 2-3 minor versions older than the API server, never newer.
2. **`kubectl get nodes` / `kubectl describe nodes <node>`:**
   - **`Capacity`**: raw hardware the OS reports (`cpu`, `memory`, `ephemeral-storage`, `pods`, `nvidia.com/gpu`).
   - **`Allocatable`**: what is available for scheduling Pods. `Allocatable = Capacity - kube-reserved - system-reserved - eviction-threshold` (modelled by `compute_node_allocatable()` in `code/part05/k8s_architecture_flow.py`). `kube-reserved` covers kubelet and containerd; `system-reserved` covers `sshd`, `systemd`, kernel daemons. Without reservations the node agent can starve and cause a `NotReady` outage.
   - **Node `Conditions`**: `Ready` is `True` when healthy and moves to `Unknown` after about 40 s of missed heartbeats. Others: `MemoryPressure`, `DiskPressure`, `PIDPressure`, `NetworkUnavailable`.
3. **Core `kube-system` components** (`kubectl get pods --namespace=kube-system`): control-plane static pods (`kube-apiserver-<node>`, `etcd-<node>`, `kube-controller-manager-<node>`, `kube-scheduler-<node>`), cluster DNS (`coredns`/`kube-dns` Deployment behind the `kube-dns` Service, resolving `<svc>.<ns>.svc.cluster.local`), and the `kube-proxy` DaemonSet (one pod per node).

#### Reading one node with `kubectl describe nodes`

```
$ kubectl describe nodes kube1
```

- **Labels** come first (OS, architecture); `nodeSelector` and affinity match against them.
- **`Conditions`** answer "is this node healthy?". Pressure checks `False` and `Ready` `True` means healthy. The network reason (`FlannelIsUp`) names the network plugin. A pressure condition `True` means the kubelet is short of that resource and may evict pods; check it first when pods vanish.
- **`Capacity`/`Allocatable`**: the example reports `cpu: 4`, `memory: 882636Ki`, `pods: 110`. When the two blocks match exactly, nothing is reserved for the host, which is what the reservation settings are meant to prevent.
- **System info**: runtime (`containerd://1.4.12`), kubelet and kube-proxy versions (`v1.22.4`), kernel, Pod CIDR. Verify the versions after any upgrade.
- **Pods on the node** with a request and a limit per resource. A request is guaranteed; a limit is the most a Pod can use, and anything above the request is best effort.

`Allocated resources` totals can exceed 100%, meaning the node is overcommitted: the scheduler checks requests, while limits can sum to more than the node has. It works only while pods do not all burst together, which is why a node looks fine until a busy hour. Compare totals with `Allocatable`.

#### kube-proxy and DNS in practice

kube-proxy must run on every node, often as a DaemonSet (a controller that runs one pod per matching node, so a new node gets one automatically):

```
$ kubectl get daemonSets --namespace=kube-system kube-proxy
```

DESIRED is how many copies should run and AVAILABLE how many serve; when they match (all `5` in the example), the proxy is healthy everywhere.

DNS runs as a replicated Deployment (`coredns` or a variant), load-balanced by a Service:

```
$ kubectl get deployments --namespace=kube-system core-dns
$ kubectl get services --namespace=kube-system core-dns
```

The example DNS Service address is `10.96.0.10`, written into every container's `/etc/resolv.conf`. When an app says "host not found" but the Service exists, read that file first.

### 4. Ports and trust

Read this table before opening anything in a firewall; each row says who should be allowed to connect.

| Component | Port(s) | Authn/z | Notes |
|---|---|---|---|
| kube-apiserver | 6443 (HTTPS) | Client certs, tokens, OIDC | Front with a load balancer for HA; API access control is the cluster's security boundary |
| etcd | 2379 client, 2380 peer | mTLS | Only API servers should be clients; restrict network access; encrypt secrets at rest via API server `EncryptionConfiguration` |
| kubelet | 10250 (HTTPS), 10248 healthz (local), read-only 10255 (disabled by default) | Webhook authn/z against the API server | Disable anonymous auth; API server to kubelet must be mutually authenticated |
| kube-scheduler | 10259 (HTTPS metrics/health) | Delegated authn | |
| kube-controller-manager | 10257 (HTTPS) | Delegated authn | |
| kube-proxy | 10256 (healthz), 10249 (metrics) | | |
| NodePort Services | 30000-32767 on all nodes | | Firewall appropriately |
| CoreDNS | 53 TCP/UDP, 9153 metrics | | |

Control-plane traffic is TLS (encryption plus certificate identity); certificates come from kubeadm or your installer (5.21). The API server is a client of etcd and of kubelets (logs, exec). etcd holds every secret and the kubelet can run commands in every container on its node, so a reachable port on either is a serious exposure.

### 5. The declarative object model

![Declarative model, kubectl apply flow, HA and add-ons](/img/linux-prelims/70c-k8s-declarative-apply-ha.jpg)

*Figure: The declarative object model, from kubectl apply to a running container, HA and add-ons.*

Every API object has `apiVersion`, `kind`, and `metadata` (name, namespace, uid, labels, annotations, ownerReferences, finalizers, resourceVersion, generation). `spec` is desired state (written by users and controllers); `status` is observed state (written by controllers and the kubelet). Properties that make it work:

- **Level-triggered reconciliation**: controllers compare *current* with *desired* state and act on the difference, not on individual events. A missed event is caught by the next resync (a periodic full comparison), which is why Kubernetes self-heals after a controller restart.
- **Watches**: a client lists once, then streams changes from a `resourceVersion` (a number marking a point in the object's history). Informers keep local caches, so controllers rarely call the API server directly.
- **Optimistic concurrency**: each update carries a `resourceVersion`; if the object changed since you read it, the server returns 409 Conflict and the controller retries. **Server-side apply** tracks field ownership in managedFields so actors avoid conflicts.
- **Ownership and garbage collection**: `ownerReferences` link dependents to owners (Pod to ReplicaSet to Deployment). Deleting an owner deletes dependents (foreground, background or orphan policy). **Finalizers** hold up deletion until a controller cleans up external resources.
- **Labels and selectors** loosely couple objects (Services, ReplicaSets and NetworkPolicies select Pods; scheduling uses node labels). You can move a Service to new Pods just by changing labels.
- **Namespaces** split names, RBAC and quotas. Cluster-scoped resources have no namespace: Nodes, PersistentVolumes, StorageClasses, CRDs, ClusterRoles.
- **Events** are best-effort, short-lived records (default TTL 1 h). Read them with `kubectl describe` or `kubectl get events --sort-by=.lastTimestamp`, soon after an incident.

A Deployment shows 3 desired and 2 ready. The Deployment controller finds the ReplicaSet matches the template and does nothing. The ReplicaSet controller sees 3 desired and 2 pods, creates one. The scheduler places it. The kubelet starts the container and reports Ready. Only then does the EndpointSlice controller add the pod's address to the Service. The step still "behind" is the one whose status has not caught up with its spec; inspect that one.

When an object misbehaves, compare its `spec` with its `status`; the gap shows what controllers have not done yet.

### 6. From `kubectl apply` to a running container

Where does a pod actually come from? A relay of components, none of which calls another directly. Each picks up work from the API server and writes its result back. The arrows always point at the API server, never between two workers: the kubelet does not hear from the scheduler, it hears from the API server that a pod now has its node name. So you debug a stuck pod by looking at object state.

Watch it live with `kubectl get events -w` and `kubectl get pods -w -o wide`. See the REST calls with `kubectl apply -f x.yaml -v=8`. Count API requests with `kubectl get --raw /metrics | grep apiserver_request_total`. A stuck pod tells its story: the last step that happened is the step before the one that is stuck.

### 7. High availability and failure behaviour

#### Topologies

- **Stacked etcd**: etcd as static pods on the control-plane nodes (kubeadm default, 3 nodes). Simpler, but losing a node loses one API server and one etcd member together.
- **External etcd**: dedicated nodes; more isolation and independent scaling, more machines to operate.
- **API endpoint**: a load balancer (cloud LB, HAProxy with keepalived, kube-vip, or DNS round-robin with health checks) in front of N API servers; this is `controlPlaneEndpoint`.
- **Scheduler and controller-manager**: run on each control-plane node; leader election via Lease objects in `kube-system` keeps one active, failover about 15 s.
- **Managed control planes** (GKE, EKS, AKS, CoreWeave, Nebius managed Kubernetes): the provider runs API server and etcd; you run nodes and add-ons.

#### What fails and what happens

| Failure | Effect | Detection |
|---|---|---|
| One API server down | LB removes it; clients retry; no outage if 2 or more | LB health checks; `apiserver_up` |
| All API servers down | Existing pods keep running; no scheduling, scaling, deployments or `kubectl`; kube-proxy keeps existing rules; node leases expire after about 40 s and, after the eviction timeout (5 min default via taints), pods may be evicted when the API returns and nodes look NotReady | Alerts on API availability |
| etcd loses quorum | API read-only/unavailable (writes fail); state frozen; recover from backup or member replacement | `etcd_server_has_leader`, `etcd_server_leader_changes_seen_total` |
| etcd slow disk | API latency spikes, leader elections, controller timeouts, slow `apply` | `etcd_disk_wal_fsync_duration_seconds` |
| Scheduler down | Pending pods stay Pending; existing pods unaffected | Pending count, scheduler leader metric |
| Controller-manager down | No new ReplicaSet pods, no node failure handling, no endpoint updates | `workqueue` metrics; leader lease |
| Kubelet down on a node | NotReady after `node-monitor-grace-period` (40 s); pods keep running but are marked for eviction after tolerations expire (300 s) | Node conditions |
| CoreDNS down | In-cluster name resolution fails (many apps appear down) | CoreDNS metrics, probe |
| CNI agent down | New pods cannot get networking; existing pod networking may continue | Pod events |

Kubelet row in numbers: NotReady at 40 s, eviction once the 300 s toleration runs out, so 40 + 300 = 340 s after heartbeats stop. On-call sees: heartbeats stop (no alarm during the grace period); Ready flips to Unknown and the node takes the unreachable taint (first alert); pods keep running for the toleration window (pods that explicitly opt out are evicted at once); then remaining pods are marked for eviction and replacements start on healthy nodes. A gang-scheduled training job loses one worker and the whole job is affected.

The key lesson: running workloads do not depend on the control plane being up; only changes do. A control plane outage during a multi-day training run is often survivable; a node or network failure is not. Keep separate runbooks and alarms for each.

### 9. Add-ons required for a functioning cluster

Fresh cluster, healthy control plane, nodes stay NotReady: usually a missing add-on.

1. **CNI**: without it nodes stay NotReady. Fix this first; a node with no network plugin cannot run any pod.
2. **CoreDNS** (5.11).
3. **kube-proxy** or an eBPF replacement.
4. **CSI drivers and StorageClasses**.
5. **Metrics-server** (`kubectl top`, HPA).
6. **Ingress or Gateway controller and load balancer implementation** (5.12): MetalLB or a cloud LB.
7. **Monitoring and logging** (5.24).
8. **cert-manager, a policy engine, backup tooling** as needed.
9. **For AI clusters**: NVIDIA GPU Operator (drivers, container toolkit, device plugin, DCGM exporter, MIG manager) or the provider equivalent; Network Operator (RDMA, Multus, SR-IOV, secondary networks); Kueue, Volcano and JobSet for batch scheduling; KubeRay, Kubeflow Training Operator and MPI Operator for distributed jobs; storage clients for parallel file systems; topology-aware scheduling; GPU observability (Parts 11-17).

### 14. Common mistakes

Most come from one wrong picture of the cluster; ask which of the two rules from section 1 each one breaks.

- Thinking components call each other directly, so you hunt for a command instead of looking at object state, events and watches.
- Assuming a control plane failure kills workloads, or that workloads run forever when nodes lose connectivity (taint evictions catch them).
- A single control-plane node, or two etcd members: no quorum benefit.
- etcd on slow disks, or control-plane nodes shared with heavy workloads.
- Exposing kubelet or etcd ports broadly, or leaving anonymous auth on.
- Using the API as a database for high-churn data: huge Events, thousands of tiny objects, giant ConfigMaps.
- Forgetting add-ons (CNI, DNS, metrics) in a "minimal" design.
- Not planning for burst load from large batch jobs, which hits APF and scheduler throughput.

### 15. Interview angles

Each asks you to trace the system in order, naming the component at each step.

- "Walk through what happens when you create a Deployment." (API, etcd, controllers, scheduler, kubelet, runtime, CNI)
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

1. **Immutability:** you build changes into immutable container images instead of changing live servers with ad-hoc scripts (which causes drift). Rollback means redeploying the previous image tag or digest.
2. **Declarative configuration:** you declare the end state (`replicas: 3`, `image: vllm:v2`), not steps. Reverting the YAML in Git restores the previous state.
3. **Online self-healing:** controllers watch live state, replace crashed pods, reschedule workloads off failed nodes and keep replica counts at the desired level.
</details>

<details>
<summary>2. What are the two foundational communication rules of the Kubernetes architecture?</summary>

1. **Only `kube-apiserver` reads and writes `etcd`.** Scheduler, controller-manager, kubelet, kube-proxy, operators and `kubectl` all go through it, giving one checkpoint for authentication, RBAC, admission, schema validation, optimistic concurrency and audit.
2. **Coordination through API state and watches, not imperative calls.** The scheduler does not tell the kubelet to start a pod; it writes `spec.nodeName` on the Pod, and the target kubelet sees it through its watch.
</details>

<details>
<summary>3. Walk through the request pipeline inside `kube-apiserver` for `POST /api/v1/namespaces/default/pods`.</summary>

1. **API Priority and Fairness:** sorts the request into a flow (`FlowSchema`, `PriorityLevelConfiguration`) so noisy clients cannot starve system traffic and heartbeats.
2. **Authentication:** X.509 client cert, ServiceAccount JWT, OIDC token or webhook.
3. **Authorization:** may this identity `create` `pods` in `default`? (RBAC, Node authorizer, webhook)
4. **Mutating admission:** built-in plugins (`DefaultStorageClass`, ServiceAccount token injection), then `MutatingAdmissionWebhook`s (inject sidecars, defaults, `runtimeClassName: nvidia`).
5. **Schema validation** against OpenAPI v3.
6. **Validating admission:** `ValidatingAdmissionPolicy` (CEL) and `ValidatingAdmissionWebhook`s.
7. **Persistence and watch fan-out:** write to etcd (Protobuf for built-ins, JSON for CRDs), update the watch cache, return `201 Created`.
</details>

<details>
<summary>4. How does `etcd` store Kubernetes objects, and why is a 4-member cluster worse than a 3-member one?</summary>

- **Storage:** keys like `/registry/pods/default/train-0`. Raft requires every write to be committed to the WAL on a majority (quorum = floor(N/2) + 1).
- **3 members:** quorum 2, tolerates **1** failure. **4 members:** quorum 3, still tolerates only **1**, with extra write overhead and a higher chance that 2 of 4 fail. **5 members:** quorum 3, tolerates **2**.

Run an **odd number** (3 or 5) on dedicated low-latency NVMe.
</details>

<details>
<summary>5. Trace the chain of controllers and components from `kubectl apply -f deployment.yaml` to a running container.</summary>

1. **`kubectl` to kube-apiserver to etcd:** the Deployment (`replicas = 3`) is persisted.
2. **Deployment controller** creates a **ReplicaSet**.
3. **ReplicaSet controller** sees 0 pods against 3 desired and creates **3 Pod objects** (`Pending`, `spec.nodeName: ""`).
4. **kube-scheduler** runs Filter and Score and writes a **Binding** (`spec.nodeName = "gpu-node-01"`).
5. **kubelet on gpu-node-01** calls containerd over CRI: `RunPodSandbox`, CNI setup, `PullImage`, `CreateContainer`, `StartContainer`. It runs probes and patches Pod status (`Running`, `Ready: True`, `podIP`).
6. **EndpointSlice controller** adds the Ready pod's IP to the Service's EndpointSlices.
</details>

<details>
<summary>6. Why is `kubelet` a host `systemd` service rather than a Pod, and how do static pods work in `kubeadm`?</summary>

- **Why:** the kubelet starts Pods; if it were a scheduled Pod there would be a chicken-and-egg bootstrap deadlock.
- **Static pods:** the kubelet watches `/etc/kubernetes/manifests/`. Any Pod YAML there (`etcd.yaml`, `kube-apiserver.yaml`, `kube-controller-manager.yaml`, `kube-scheduler.yaml`) is started directly via CRI, even before an API server exists. That is how kubeadm bootstraps the control plane. Once the API server is up the kubelet creates read-only **mirror Pods** (`kube-apiserver-<node>`) in `kube-system`.
</details>

<details>
<summary>7. What is the difference between a Node's `Capacity` and `Allocatable`, and why does it matter?</summary>

- **`Capacity`:** total hardware detected (`64` CPU, `512Gi` RAM, `8` `nvidia.com/gpu`).
- **`Allocatable`:** what the scheduler may hand to Pods: `Capacity - kube-reserved - system-reserved - eviction-threshold`.

Without `kube-reserved` (kubelet, containerd) and `system-reserved` (`sshd`, `systemd`, kernel), Pods can take all CPU and RAM, the kubelet misses heartbeats and the node goes NotReady. GPUs are not used by host daemons, so GPU Allocatable equals Capacity when the device plugin is healthy.
</details>

<details>
<summary>8. What are the default ports for `kube-apiserver`, `etcd`, `kubelet`, `kube-scheduler`, `kube-controller-manager` and `NodePort` Services?</summary>

- **kube-apiserver:** TCP **6443**
- **etcd:** **2379** (client), **2380** (peer Raft)
- **kubelet:** **10250** (authenticated API for logs, exec, metrics), **10248** (local `/healthz`)
- **kube-scheduler:** **10259**
- **kube-controller-manager:** **10257**
- **NodePort Services:** **30000-32767** on all nodes
</details>

<details>
<summary>9. When does `kube-apiserver` initiate an outbound connection TO a node's `kubelet` (`:10250`)?</summary>

Normally the kubelet connects out to `kube-apiserver:6443`. The direction reverses for `kubectl logs`, `exec`, `attach`, `port-forward` and `kubectl proxy` to a node or pod: the API server acts as client to the kubelet on 10250. Where control plane and workers are separated by NAT or firewalls, this path may run through `konnectivity-agent` tunnels.
</details>

<details>
<summary>10. What is the difference between `spec` and `status`, and why is `/status` a separate subresource?</summary>

- **`spec`:** desired state; updating it increments **`metadata.generation`**.
- **`status`:** observed state, reported by the reconciling controller or kubelet; `status.observedGeneration` records which generation was processed.

`/status` (`PUT .../pods/<name>/status`) is separate so RBAC can let a kubelet or operator update `status` without changing `spec`, and so a `kubectl apply` on `spec` cannot overwrite `status`.
</details>

<details>
<summary>11. Explain level-triggered vs edge-triggered reconciliation and how SharedInformers work.</summary>

- **Edge-triggered:** reacts to a transition event ("Pod X crashed"). If the controller was restarting then, the change is lost for good.
- **Level-triggered (Kubernetes):** compares full current state with desired ("wants 4, 3 exist, create 1"). A dropped event is fixed by the next relist or reconcile.
- **SharedInformer:** a `Reflector` runs LIST at a `resourceVersion` and streams WATCH. Events go through a `DeltaFIFO` into a local in-memory **`Indexer`/`Store` cache**. Handlers enqueue only the `namespace/name` key onto a rate-limiting **`WorkQueue`** processed by worker goroutines.
</details>

<details>
<summary>12. How does optimistic concurrency (`resourceVersion` and HTTP `409 Conflict`) work?</summary>

Each object carries a monotonically increasing **`resourceVersion`** (the etcd key's `mod_revision`). A client reads at `"5012"`, changes the object and sends a `PUT`. If another actor already moved it to `"5013"`, the API server rejects the stale write with **`409 Conflict`**. The controller re-reads from its informer cache, re-applies its change and retries.
</details>

<details>
<summary>13. Compare `ownerReferences` and `finalizers` during deletion.</summary>

- **`ownerReferences` (garbage collection):** child points to parent (Pod to ReplicaSet). When the parent is deleted, the garbage collector deletes children by policy: `Background`, `Foreground` or `Orphan`.
- **`finalizers` (pre-deletion hooks):** with a non-empty list (for example `kubernetes.io/pvc-protection`), `kubectl delete` does not remove the object from etcd. The API server sets **`deletionTimestamp`** and the object goes Terminating. The responsible controller cleans up external resources (or waits for mounting pods to exit) and removes its string. When the list is empty the object is removed.
</details>

<details>
<summary>14. What happens to running GPU training Pods if all `kube-apiserver` instances (or `etcd`) go down?</summary>

**Running Pods keep executing.** Containers are managed locally by the shim and kubelet, and iptables/IPVS/eBPF rules stay programmed, so an in-progress multi-node NCCL job continues. But no new Pods are scheduled, crashed Pods needing a controller are not replaced, `kubectl` fails, and autoscalers and operators cannot act.
</details>

<details>
<summary>15. Trace the timeline when a worker's `kubelet` stops heartbeating.</summary>

1. **T+0 to 10 s:** the kubelet normally renews its Lease in `kube-node-lease` every **10 s**.
2. **T+40 s (`node-monitor-grace-period`):** the Node Lifecycle Controller sees no renewal, sets `Ready` to **`Unknown`** and adds the `node.kubernetes.io/unreachable:NoExecute` taint (plus `NoSchedule`).
3. **T+340 s (40 s + 300 s default `tolerationSeconds`):** every Pod gets a default 300 s toleration for `unreachable`/`not-ready:NoExecute`. When it expires the controller marks Pods for eviction. If the node is unreachable, Pods stay `Terminating` until the node returns or `cloud-controller-manager` deletes it.
</details>

<details>
<summary>16. How does leader election work for `kube-scheduler` and `kube-controller-manager` in a 3-node HA control plane?</summary>

API servers run active-active, but three active schedulers or controller-managers would cause conflicting bindings and duplicate ReplicaSets, so these run active-standby. They use leader election over `coordination.k8s.io/v1` `Lease` objects in `kube-system` (`kubectl get lease -n kube-system`). The leader renews every `2s` (`retryPeriod`); if it fails to renew within **`15s` (`leaseDuration`)**, a standby acquires the Lease.
</details>

<details>
<summary>17. Compare stacked etcd vs external etcd HA topologies.</summary>

- **Stacked (kubeadm default, 3 nodes):** each control-plane node runs the API server, controller-manager, scheduler and a local etcd member as static pods. Fewer hosts (3 instead of 6) but coupled failure domains: losing one host loses an API server and an etcd member, and a noisy API server can hurt etcd.
- **External (3 control-plane + 3 etcd nodes):** etcd isolated on dedicated hosts with dedicated NVMe and its own blast radius. Recommended for large production clusters (over 1,000 nodes).
</details>

<details>
<summary>18. What is the version skew policy, and in what order do you upgrade a cluster?</summary>

- **Skew:** HA API servers within **1 minor** of each other; controller-manager, scheduler and cloud-controller-manager not newer than the API server and up to **1 minor** older; kubelet and kube-proxy not newer and up to **2-3 minor** older; kubectl **1 minor** either way.
- **Order:** one minor version at a time, never skip. etcd or the first API server, the remaining API servers, controller-manager and scheduler, CoreDNS, kube-proxy and add-ons, finally worker kubelets drained in rolling batches.
</details>

<details>
<summary>19. How do the Device Plugin API (`nvidia.com/gpu`) and Dynamic Resource Allocation (DRA) differ for GPUs?</summary>

- **Device Plugin API:** hardware as a **simple integer count** (`nvidia.com/gpu: 8`). It cannot express rich device parameters, cross-node NVLink/IMEX sharing, or dynamic MIG slicing at schedule time without pre-created MIG profiles.
- **DRA (`ResourceClaim`, `DeviceClass`, `ResourceSlice`):** drivers publish topology and attributes in `ResourceSlice`s, and pods request structured `ResourceClaim`s: share a GPU across containers, request a dynamic MIG profile, or co-allocate an H100 with its PCIe-peer ConnectX-7 NIC.
</details>

<details>
<summary>20. What are the SIG-Scalability limits of one cluster, and the top 5 bottlenecks when launching 2,000-Pod training jobs?</summary>

- **Limits:** **5,000 nodes**, **150,000 Pods**, **300,000 containers**, **110 Pods per node**.
- **Bottlenecks and fixes:**
  1. **etcd WAL fsync and DB size:** dedicated local NVMe (p99 `wal_fsync_duration_seconds` under 10 ms); split `/registry/events` into a separate etcd.
  2. **API server overload and APF queueing:** tune `--max-requests-inflight`, `--max-mutating-requests-inflight` and `FlowSchema`s so submissions do not starve kubelet Lease heartbeats.
  3. **Scheduler and gang throughput:** **Kueue** with **JobSet**, or **Volcano**, admit 2,000 pods only when quota exists.
  4. **Controller client-go throttling:** raise `--kube-api-qps` and `--kube-api-burst` (defaults `20` and `30`).
  5. **Image pull storms:** pull-through caches and P2P distribution (Spegel, Dragonfly; see 5.1).
</details>

## 5.5 The API server and etcd: how a request becomes cluster state

### 1. The API surface

![API server surface and request pipeline](/img/linux-prelims/70d-k8s-apiserver-pipeline.jpg)

*Figure: API groups and versions, and the request pipeline from authentication to etcd.*

Every object has an address in the API that follows a pattern. Once you can read it, a URL in a log becomes a sentence.

#### Groups, versions, kinds, resources

The core group sits under `/api/v1` (pods, nodes, services, configmaps, secrets, PVCs). Named groups sit under `/apis`: `apps/v1` (deployments, statefulsets, daemonsets), `batch/v1` (jobs, cronjobs), `networking.k8s.io/v1`, `rbac.authorization.k8s.io/v1`, `storage.k8s.io/v1`, `scheduling.k8s.io/v1`, `apiextensions.k8s.io/v1`, `node.k8s.io/v1`, `coordination.k8s.io/v1` (leases), `flowcontrol.apiserver.k8s.io/v1`. CRDs add their own groups (`kueue.x-k8s.io`, `nvidia.com`).

A **kind** is the type (Deployment). A **resource** is the REST collection holding those objects (deployments). A **subresource** hangs off one object: `/status`, `/scale`, `/binding`, `/eviction`, `/log`, `/exec`, `/portforward`, `/token`, `/ephemeralcontainers`.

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

Each line shows a different slice of the same API. `kubectl proxy` starts a local server that forwards requests with your credentials.

#### Verbs and HTTP mapping

| Verb | HTTP | Notes |
|---|---|---|
| get | GET `/…/name` | |
| list | GET `/…/resources` | `limit`, `continue` for pagination; `labelSelector`, `fieldSelector`; `resourceVersion` semantics matter (below) |
| watch | GET `?watch=1&resourceVersion=N` | Streams events (ADDED, MODIFIED, DELETED, BOOKMARK, ERROR) |
| create | POST | 201 or 409 AlreadyExists |
| update | PUT | Full replace; needs current `resourceVersion` (else 409) |
| patch | PATCH | JSON Patch, JSON Merge Patch, Strategic Merge Patch (built-ins), or **Apply** patch (`application/apply-patch+yaml`) for server-side apply |
| delete / deletecollection | DELETE | Grace period, propagation policy, preconditions |
| proxy, exec, attach, portforward, log | GET/POST/WebSocket/SPDY | Streaming subresources proxied to kubelet |

`update` fails with 409 unless it carries the current `resourceVersion`, which protects you from overwriting someone else's change.

### 2. The request pipeline

A request can be rejected at several points; knowing the order tells you where to look when a call fails.

1. **Authentication** decides who is calling and produces a user, groups and extras. Options: client certificates (kubeadm admin, kubelet, controller-manager), ServiceAccount tokens (projected, audience-bound, short-lived JWTs verified with the SA signing key), OIDC id tokens, webhook token review, authenticating proxy headers. An anonymous request becomes `system:anonymous` unless disabled.
2. **Authorisation** decides if it is allowed. RBAC is the default (5.16); the Node authorizer lets a kubelet read only objects related to pods bound to its node; webhooks add rules. Check with `kubectl auth can-i` / `kubectl auth whoami`. A request can pass authentication and still fail authorisation (403).
3. **API Priority and Fairness** sorts each request into a priority level and flow, applies concurrency limits and queues waiters. It sits before admission on purpose: when busy, it is cheaper to turn a request away than to run webhooks first.
4. **Mutating admission** may change the object. Built-ins: `ServiceAccount`, `DefaultStorageClass`, `LimitRanger`, `DefaultTolerationSeconds`, `MutatingAdmissionWebhook`. Webhooks add sidecar injectors (Istio), policy mutators (Kyverno), GPU mutators. Plugins run in order and may be re-invoked (reinvocation policy) when a later mutation changes what an earlier one saw.
5. **Schema validation** against OpenAPI: types and required fields. For CRDs, unknown fields are rejected or silently pruned depending on `preserveUnknownFields` and the structural schema (a misspelled field can vanish). Field validation `Strict` rejects, `Warn` accepts with a warning, `Ignore` accepts quietly.
6. **Validating admission** checks without changing: `ResourceQuota`, `PodSecurity`, `NodeRestriction`, webhooks (OPA Gatekeeper, Kyverno). `ValidatingAdmissionPolicy` runs CEL in-process with no webhook latency.
7. **Persistence** writes to etcd in one transaction, conditional on `resourceVersion` for updates. Secrets can be encrypted at rest here (`EncryptionConfiguration` with AES-CBC/AES-GCM, or KMS v2 envelope encryption).
8. **Response:** the etcd revision becomes the object's `resourceVersion`, and the watch cache pushes the change to every watcher.

Example: `kubectl scale deployment inference-api --replicas=<n>` becomes a PATCH on the `scale` subresource. The client certificate identifies the user; RBAC checks `deployments/scale`; APF queues the request in the user's flow; mutating admission may add defaults; schema validation checks the number; validating admission checks ResourceQuota; etcd gets a conditional write; the Deployment controller hears about it through its watch. Each step can stop the request, and the audit log records which.

Admission webhooks are a common source of outages. If a webhook is slow or down with `failurePolicy: Fail`, every matching write is blocked, including node and system pods, which are the pods that would bring the webhook back, so the cluster can deadlock itself. Prevent it with a tight `timeoutSeconds`, `namespaceSelector`/`objectSelector` scoping (exclude `kube-system` and the webhook's own namespace), `failurePolicy: Ignore` for non-critical mutations, several replicas behind PodDisruptionBudgets, and monitoring of `apiserver_admission_webhook_rejection_count` and webhook duration.

*Kubernetes: Up and Running* Chapter 17 (Extending Kubernetes; authors Brendan Burns, Joe Beda, Kelsey Hightower and Lachlan Evenson) builds external admission webhooks for a custom resource (`apiVersion: beta.kuar.com/v1, kind: LoadTest`):

1. **TLS first.** The API server calls webhooks only over HTTPS, so the webhook server needs a certificate signed by a CA trusted via `caBundle` in the webhook configuration. You can get one from the `certificates.k8s.io` API: submit a `CertificateSigningRequest`, run `kubectl certificate approve validating-controller.default`, and extract it with `.status.certificate | base64 -d > server.crt`.
2. **AdmissionReview protocol.** A ValidatingWebhookConfiguration intercepting `CREATE` on `loadtests` through `validator.kuar.com` receives an AdmissionReview JSON with `request.object` and replies with `response.uid` (ties the answer to the question) and `response.allowed: true|false`, plus `status.message` on rejection. A mutating webhook (defaulting `spec.paths` to `["/index.html"]`) returns `response.allowed: true`, `response.patchType: "JSONPatch"` and a base64 JSONPatch array such as `[{"op": "add", "path": "/spec/paths", "value": ["/index.html"]}]`.
3. **Three extension patterns.** *Just Data* (structured config in a CRD, validated by OpenAPI schema and webhooks); *Controllers* (watch a CRD like `LoadTest` and reconcile Pods and Services); *Compilers/Abstractions* (translate a high-level object into lower-level primitives). Pick the simplest that solves your problem.

### 3. resourceVersion, generation and concurrency

![resourceVersion, writes, etcd internals and control-plane saturation](/img/linux-prelims/70e-k8s-resourceversion-etcd.jpg)

*Figure: Optimistic concurrency, create/update/patch/apply, etcd internals and diagnosing saturation.*

Two clients can read an object, change it and write it back; without a check the second write silently erases the first. `resourceVersion` is that check.

`metadata.resourceVersion` is an opaque string (compare only for equality), changes on every write and derives from etcd's global revision. Jobs:

1. **Optimistic concurrency:** an update with `resourceVersion=X` succeeds only if the stored object is still at X; otherwise `409 Conflict` ("the object has been modified; please apply your changes to the latest version"). Controllers retry with `retry.RetryOnConflict`. Optimistic means nothing is locked while you think; it is checked only at write time.
2. Marks where a watch resumes.
3. Keeps list results consistent with the cache.

In practice: engineer A and B read the same ConfigMap. A saves first and the stored version moves on. B's save carries the old version, gets 409, re-reads, reapplies and saves again. Nobody's edit was lost.

`metadata.generation` increments when `spec` changes (not `status` or metadata). Controllers write `status.observedGeneration`; generation 7 with observed 6 means the controller has not caught up. `kubectl rollout status` uses this.

`metadata.uid` identifies one object instance; a recreated object gets a new UID even with the same name. ownerReferences use the UID so a controller does not adopt the wrong object.

List semantics depend on the `resourceVersion` passed. Unset: most recent state via a quorum read from etcd (expensive). `"0"`: any version in the watch cache (cheap, maybe stale). `N` with `resourceVersionMatch=NotOlderThan` or `Exact`. Informers start with an initial list (RV=0 or latest) and watch from there. Fresh data costs an etcd round trip; cached data costs freshness.

Pagination: `limit=500` returns a `continue` token valid for the compaction window (about 5 minutes). A large unpaginated list can exhaust API server memory, a classic outage cause; streaming lists (watch-list) reduce this in newer releases.

A watch is a long stream of JSON or protobuf events, resumed from the last `resourceVersion` seen. History is bounded (watch cache and etcd compaction window). If a client falls too far behind, the server returns `410 Gone` ("too old resource version") and it must relist. With `allowWatchBookmarks=true` the server sends periodic BOOKMARK events carrying a recent `resourceVersion` so a reconnecting client stays in the window. client-go informers handle list, watch, resync, indexers and shared caches, and relist on 410. A loop running `kubectl get` is a full list each time, which an informer would avoid.

`labelSelector` and `fieldSelector=spec.nodeName=...` filter on the server (kubelets watch only pods with their node name). Heavy clients should filter and use metadata-only watches (`PartialObjectMetadata`) where possible. Replace polling loops with informers.

### 4. Writing objects: create, update, patch, apply

| Operation | Semantics | When |
|---|---|---|
| `create` | Insert; fails if exists | Imperative creation |
| `update` (PUT) | Replace entire object; needs RV | Controllers that own the whole object; beware lost updates |
| `patch` (merge/strategic/JSON patch) | Partial change; strategic merge understands list merge keys for built-ins | `kubectl patch`, small edits |
| **`apply` (server-side)** | Send the *fields you own*; server merges and tracks ownership in `managedFields` per field manager; conflicts reported when another manager owns a field (`--force-conflicts` deliberately) | GitOps tools, operators, `kubectl apply --server-side` |
| Client-side `kubectl apply` | Three-way merge using the `last-applied-configuration` annotation | Legacy default; prefer server-side for large objects and CRDs |

PUT is the bluntest tool: your full copy wins over someone else's changes. Patch changes only the fields you send. Apply sends the fields you own and the server records who owns each.

Field managers matter when Argo CD, Terraform, the HPA and operators touch one object. The manager that last applied a field owns it. The HPA scales `spec.replicas`; an applied manifest that still sets it conflicts, so leave the field out of the manifest and the HPA is the only owner. Inspect with `kubectl get deploy x -o yaml --show-managed-fields` (see also 4.25 and 4.26).

`DELETE` takes a `propagationPolicy` (`Foreground`: dependents first then owner; `Background`: owner first, garbage collector cleans up; `Orphan`: dependents left ownerless) and `gracePeriodSeconds`. An object with finalizers gets a `deletionTimestamp` and stays until controllers remove them, a common cause of namespaces, PVCs and custom resources stuck in Terminating. `kubectl delete --force --grace-period=0` skips graceful termination and is dangerous for StatefulSets and shared storage: a second copy can start while the first still writes to the same disk.

### 7. etcd internals

#### Data model and Raft

etcd is a replicated, linearizable key-value store using Raft. One leader accepts every write and appends it to its log (the WAL, write-ahead log: each change is recorded on disk before it takes effect so a crash can be replayed). It replicates entries to followers. Once a majority has persisted an entry (with an `fsync` per commit, forcing data to the physical disk), the leader commits it and applies it to the state machine, a bbolt B+tree (the embedded storage engine).

Reads can be linearizable (through the leader or read index; the default for Kubernetes quorum reads, always seeing the newest committed write) or serializable (served locally, maybe stale). Heartbeat and election timeouts default to 100 ms and 1000 ms, so the network must be fast. If followers stop hearing the leader for the election timeout they start an election; a leader that cannot keep up triggers elections, which show up as API latency spikes.

Quorum: three members tolerate one failure, five tolerate two, and an even count adds cost without tolerance. Never add a member before removing a dead one, because size and quorum rise while a member is down. Learner members are non-voting, so they catch up without counting toward the majority until promoted.

#### What lives in etcd

Keys live under `/registry/<resource>/...` (`/registry/pods/<ns>/<name>` for namespaced objects). Leases hold node heartbeats and leader election state. Events churn quickly and expire after one hour; many clusters move them to a separate etcd with `--etcd-servers-overrides=/events#https://...`. CRD objects live under `/registry/<group>/<resource>/...`.

Objects can be up to about 1.5 MiB (the etcd request limit). Large ConfigMaps, Secrets and huge custom resources (Argo Workflows with a big status) hurt performance, as do huge Pod lists. Avoid storing blobs, logs or metrics in objects, updating status every second across tens of thousands of objects, and creating thousands of Events per second. etcd is built for small, careful writes.

### 9. Diagnosing control-plane saturation

| Symptom | Metrics/logs | Likely cause | Fix |
|---|---|---|---|
| `kubectl` slow/timeouts | `apiserver_request_duration_seconds{verb="LIST"}` high, API server CPU/memory | Unfiltered large LISTs, expensive webhooks, APF queues | Find client via audit/`apiserver_request_total` by user-agent; paginate/filter; APF |
| 429 responses | `apiserver_flowcontrol_rejected_requests_total` | Priority level concurrency exhausted | Add levels/shares, throttle noisy client |
| Pods Pending but nodes free | Scheduler logs; `scheduler_pending_pods`; API write latency | Scheduler throttled by client QPS; API/etcd slow; plugin latency | Raise scheduler QPS/burst; fix etcd; profile plugins |
| Leader election flaps | `leader_election_master_status`, "leaderelection lost" | etcd/API latency above lease renew deadline | Fix disk/network; raise lease durations cautiously |
| etcd "mvcc: database space exceeded" | `etcd_mvcc_db_total_size_in_bytes`, `alarm list` | Quota exceeded: churn without compaction/defrag; huge objects | Compact, defrag, disarm, raise quota, reduce churn |
| etcd "took too long to execute" | WAL fsync p99 high | Slow disk, CPU steal, noisy neighbour | Move to NVMe, isolate, check `iostat` |
| API server OOM | Memory graphs | Large watch caches, huge list responses, too many watchers | More RAM, watch cache sizing, limit list sizes, streaming lists |
| Watch gaps, 410 Gone loops | Client logs | Clients lagging behind compaction/watch cache window | Bookmarks, informers, reduce lag |
| `context deadline exceeded` to webhooks | `apiserver_admission_webhook_admission_duration_seconds` | Webhook slow/down | Timeouts, failurePolicy, scale webhook |
| Event storms | etcd key counts for events; `kubectl get events` rate | Crash loops, flapping probes, scheduler failures | Fix root cause; separate events etcd; event rate limiting |

Start from what users see and work to the metric in the matching row; if it points at a client, the audit log shows which. Several rows often share one root cause: a slow disk can look like slow `kubectl`, leader flapping and webhook timeouts at once, so fix it first and recheck the rest.

Toolkit: `kubectl get --raw /metrics`, `/debug/pprof` (CPU and heap via `go tool pprof`), `/livez?verbose` and `/readyz?verbose`, audit logs, `kubectl top`, `etcdctl` checks, a short `-v=4` on the API server (turn it back down; verbose logs are expensive). kube-prometheus rules (`KubeAPIErrorBudgetBurn`, `etcdHighCommitDurations`, `etcdInsufficientMembers`) alert automatically.

### 11. Common mistakes

Most work on a small cluster and fail only when load grows.

- Treating `resourceVersion` as a number to compare; polling with `kubectl get` loops instead of watching; unfiltered cluster-wide lists.
- Webhooks with `failurePolicy: Fail` and no namespace exclusions, a single replica, or slow endpoints.
- etcd on shared or network disks; no monitoring of fsync latency and DB size; never defragmenting; no backups, or untested ones.
- An even number of etcd members; adding a member before removing a dead one; etcd across high-latency links.
- Large blobs or state in ConfigMaps, CRs or annotations; writing status too often; unbounded Events.
- `kubectl delete --force` on StatefulSet pods or pods with RWO volumes; removing finalizers without checking why they exist.
- Ignoring API deprecations until an upgrade breaks controllers.
- A publicly exposed API server; anonymous auth on; unencrypted Secrets in etcd.
- The client-go default QPS (5/10) on custom controllers handling thousands of objects.

### 12. Interview angles

Answer each out loud in two or three sentences.

- "Describe the lifecycle of an API request in kube-apiserver."
- "What are mutating and validating admission? What happens when a webhook is down?"
- "Explain resourceVersion and optimistic concurrency. What causes a 409? What is a 410 Gone?"
- "How do watches and informers reduce API server load?"
- "How does etcd achieve consistency? What is quorum? Why odd member counts?"
- "How do you back up and restore etcd? What are the consequences of a restore?"
- "The API server is slow. How do you find out why?" (metrics, audit, APF, etcd fsync, noisy list clients)
- "What is server-side apply and why do GitOps tools use it?"
- "How would you prepare the control plane for a 5,000-node GPU cluster?"

### Checkpoint questions (20)

<details>
<summary>1. What is the difference between an API `Kind`, a `Resource` and a `Subresource`, and how do core and named API URL paths differ?</summary>

- The core (legacy) group, with empty name `""`, is served under `/api/v1/...` (`/api/v1/namespaces/default/pods`).
- Named groups (`apps`, `batch`, `networking.k8s.io`, CRDs) are served under `/apis/<group>/<version>/...` (`/apis/apps/v1/namespaces/default/deployments`).
- A **Kind** is the PascalCase type name in `kind:` (`Deployment`). A **resource** is the lowercase plural in the URL (`deployments`).
- A **subresource** (`/status`, `/scale`, `/logs`, `/exec`, `/binding`, `/eviction`) hangs off one object with its own RBAC and behaviour. `PUT /.../deployments/web/status` updates only `.status` and does not increment `.metadata.generation`.
</details>

<details>
<summary>2. When a CRD or built-in resource serves three API versions (`v1alpha1`, `v1beta1`, `v1`), how many are stored in `etcd`?</summary>

Exactly one, the version marked `storage: true`. Several versions can have `served: true`, so old and new clients each use the schema they prefer. The API server converts each object on the fly to the storage version before writing, using a `Webhook` conversion service or `None` (schema-only).
</details>

<details>
<summary>3. Why do Mutating Admission plugins always run BEFORE Validating Admission?</summary>

Mutating plugins can change the object (inject a sidecar, add `LimitRanger` defaults, set `runtimeClassName: nvidia`). Validating admission (`ValidatingAdmissionWebhook`, `ValidatingAdmissionPolicy`, `ResourceQuota`) must see the final mutated object, so a mutation cannot break security or quota policy. Schema validation also runs after mutation, so a broken webhook patch is caught immediately.
</details>

<details>
<summary>4. How does a `MutatingAdmissionWebhook` return modifications to `kube-apiserver`?</summary>

The API server POSTs an `AdmissionReview` over HTTPS; the webhook reads `request.object` and replies with an `AdmissionResponse` containing `allowed: true`, `patchType: "JSONPatch"` and `patch`, a base64-encoded RFC 6902 JSON Patch array such as `[{"op": "add", "path": "/spec/paths", "value": ["/index.html"]}]`.
</details>

<details>
<summary>5. How can a misconfigured admission webhook take down a cluster, and what five safeguards prevent it?</summary>

A webhook with `failurePolicy: Fail` matching all namespaces and Pods: if its own Pods crash or become unreachable during a node roll, the API server rejects every Pod creation, including the webhook's replacements, `kube-system` DaemonSets and `coredns`. Total deadlock. Safeguards:

1. Exclude `kube-system` and the webhook's namespace via `namespaceSelector` (`matchExpressions: [{key: kubernetes.io/metadata.name, operator: NotIn, values: [kube-system, webhook-ns]}]`).
2. Short `timeoutSeconds` (2-5 s, not the 10 s default).
3. 2 or more replicas across zones, with a `PodDisruptionBudget` and `system-cluster-critical` priority.
4. Prefer in-process `ValidatingAdmissionPolicy` (CEL) and `MutatingAdmissionPolicy` when no external call is needed: no network latency, no webhook Pod dependency.
5. `failurePolicy: Ignore` for non-critical mutations.
</details>

<details>
<summary>6. Compare `metadata.resourceVersion`, `metadata.generation` and `status.observedGeneration`.</summary>

- `resourceVersion`: opaque string backed by etcd's MVCC `mod_revision`; changes on every write (metadata, spec or status); drives optimistic concurrency (409) and watch resumption.
- `generation`: integer that increments only when `.spec` changes, never for `.status` or labels/annotations.
- `status.observedGeneration`: written by the controller, the `generation` it last reconciled. Equal to `generation` means the status reflects the latest spec.
</details>

<details>
<summary>7. What is the difference between a `LIST` with `resourceVersion` unset vs `"0"`?</summary>

- **Unset:** linearizable quorum read from etcd (or a consistent read via the read index). Most up to date, costs an etcd round trip.
- **`"0"`:** served from the API server's in-memory watch cache without touching etcd. Orders of magnitude cheaper, but the snapshot may be slightly behind.
</details>

<details>
<summary>8. Why does a watch client receive `410 Gone`, and how do Watch Bookmarks prevent it?</summary>

etcd and the watch cache keep only a sliding window of revisions (compaction about every 5 minutes). Reconnecting with `resourceVersion=1000` after that revision was compacted returns `410 Gone`, and the informer must do a full `LIST`.

On quiet or heavily filtered watches the client's last-seen version can fall out of the window while the connection is down. With `allowWatchBookmarks=true` the server periodically sends lightweight `BOOKMARK` events carrying only the current head `resourceVersion`, keeping the resume point fresh so reconnects avoid 410.
</details>

<details>
<summary>9. Compare client-side `kubectl apply` with Server-Side Apply.</summary>

- **Client-side:** stores the previous manifest in the `kubectl.kubernetes.io/last-applied-configuration` annotation and computes a three-way merge in the client. It fails on objects over 256 KiB (large CRDs).
- **SSA** (`--server-side`, `application/apply-patch+yaml`): sends declared intent; the server merges and records per-field ownership in `managedFields` (`manager: argocd`, `manager: kube-controller-manager`). Changing a field owned by another manager returns a 409 field conflict unless `--force-conflicts`, so controllers and GitOps tools cannot silently overwrite each other.
</details>

<details>
<summary>10. How does API Priority and Fairness protect `kube-apiserver` from noisy tenants, and what is Shuffle Sharding?</summary>

1. Each request matches a `FlowSchema` (user, ServiceAccount, namespace, verb, resource), which assigns a `PriorityLevelConfiguration` (`system`, `node-high`, `leader-election`, `workload-high`, `batch-controllers`, `global-default`) and a flow distinguisher (`ByUser` or `ByNamespace`).
2. Each level gets a guaranteed slice of total concurrency (`nominalConcurrencyShares`) and can borrow via `lendablePercent`.
3. In a queued level with `64` queues, **Shuffle Sharding** hashes the flow distinguisher to a pseudo-random subset of `handSize` queues (say `6` of `64`) and enqueues to the shortest. A buggy script in `team-a` fills only its 6 queues; the other 58 stay clear.
</details>

<details>
<summary>11. How do you tell if a slow controller is throttled by server-side APF or client-side `client-go` rate limiting?</summary>

- **Client-side** (most common on custom operators): logs show `Waited for 1.04s due to client-side throttling, not priority and fairness`. client-go defaults to `QPS = 5`, `Burst = 10`. Raise `cfg.QPS`/`--kube-api-qps` (50-100) and `cfg.Burst`/`--kube-api-burst` (100-200).
- **Server-side:** `apiserver_flowcontrol_rejected_requests_total` (HTTP 429) and `apiserver_flowcontrol_request_wait_duration_seconds`.
</details>

<details>
<summary>12. How does `etcd` execute a write with Raft, and why is `fsync` latency the top performance factor?</summary>

1. The API server sends a gRPC write (`Put`/`Txn`), forwarded to the Raft leader.
2. The leader appends to its WAL with `fsync`, then broadcasts `AppendEntries` to followers on `:2380`.
3. Each follower appends and `fsync`s before acknowledging.
4. Once a quorum (floor(N/2) + 1) has fsynced, the leader commits, applies to its `bbolt` B+tree and returns success.

Every write needs a synchronous fsync on a majority. Slow disks (`etcd_disk_wal_fsync_duration_seconds` p99 above 10 ms) stall the whole control plane and trigger leader elections.
</details>

<details>
<summary>13. What is the difference between etcd compaction and defragmentation, and why do you need both?</summary>

- **Compaction** (`etcdctl compact <rev>`, run automatically about every 5 minutes by the API server) marks old MVCC revisions dead so `bbolt` pages can be reused. It does NOT shrink `/var/lib/etcd/member/snap/db` on disk.
- **Defragmentation** (`etcdctl defrag`) rewrites the DB file without free holes, shrinking it. It briefly blocks reads and writes on that member, so run one member at a time: followers first, then transfer leadership and defrag the old leader.
</details>

<details>
<summary>14. What happens when `etcd` hits `--quota-backend-bytes` (default 2 GiB, max recommended 8 GiB), and how do you recover?</summary>

A cluster-wide `NOSPACE` alarm is raised and etcd goes read-only: every `PUT`, `POST`, `DELETE` fails with `mvcc: database space exceeded`. Recover:

1. Get the revision: `rev=$(etcdctl endpoint status -w json | jq '.[0].Status.header.revision')`.
2. Compact: `etcdctl compact $rev`.
3. Defragment every member: `etcdctl defrag --cluster` (or one by one).
4. Disarm: `etcdctl alarm disarm`.
</details>

<details>
<summary>15. Why must you ALWAYS remove a dead etcd member BEFORE adding its replacement in a 3-node cluster?</summary>

`cp3` dies; 2 of 3 are alive, quorum 2, cluster up. Running `etcdctl member add cp4` first (without `--learner`) makes it a 4-member cluster needing quorum 3, with only 2 alive (`cp4` not started): immediate quorum loss.

Instead run `etcdctl member remove <cp3-id>` first (2 of 2 alive), then add `cp4`, or add it as a non-voting `--learner` and promote it once caught up.
</details>

<details>
<summary>16. How do you encrypt `Secret`s at rest in `etcd`, and verify it works?</summary>

By default Secrets are stored unencrypted (protobuf/base64). Pass `--encryption-provider-config=/etc/kubernetes/enc/enc.yaml` to the API server. The `EncryptionConfiguration` lists a `kms` (v2), `aesgcm` or `aescbc` provider before the `identity: {}` fallback, and new Secrets are encrypted before leaving the API server.

- **Verify:** `etcdctl get /registry/secrets/default/my-secret`; the raw value should start with `k8s:enc:kms:v2:` or `k8s:enc:aesgcm:v1:`, not plaintext.
- **Encrypt existing Secrets:** `kubectl get secrets --all-namespaces -o json | kubectl replace -f -`.
</details>

<details>
<summary>17. Why do large GPU clusters (over 1,000 nodes) run a separate `etcd` for `/registry/events`?</summary>

A 2,000-pod training launch (image pulls, probes, network hiccups) can generate tens of thousands of Event writes per minute. Events are one-hour, non-critical telemetry, but on the main etcd they eat WAL fsync IOPS, inflate the MVCC revision counter (faster compaction, `410 Gone` watch resets on Pods and Nodes) and risk the `NOSPACE` alarm. `--etcd-servers-overrides=/events#https://etcd-events:2379` isolates Event churn on a dedicated etcd.
</details>

<details>
<summary>18. What are the Audit Policy levels, and why not log `Secret`s or `TokenReview`s at `RequestResponse`?</summary>

Levels: `None`, `Metadata` (user, timestamp, resource, verb, status; no bodies), `Request` (plus request body), `RequestResponse` (plus response body).

Logging `secrets` or `tokenreviews` at `Request`/`RequestResponse` writes every Secret plaintext and bearer token in cleartext to `/var/log/kubernetes/audit.log` and your SIEM. `RequestResponse` on high-volume `watch`/`list` also saturates disk and CPU. Log `secrets` and `tokenreviews` at `Metadata` only.
</details>

<details>
<summary>19. What happens to cluster state and running workloads when you restore `etcd` from a snapshot taken 2 hours ago?</summary>

`etcdutl snapshot restore` rewinds desired state to 2 hours ago.

- Anything created since (Pods, Jobs, Deployments, PVCs, Secrets) disappears from etcd; reconnecting kubelets find local pods the server does not know and terminate them.
- Anything deleted since reappears, and controllers and kubelets recreate it.
- Cloud resources provisioned since (LoadBalancers, disks) become orphaned in the cloud account.
</details>

<details>
<summary>20. `kubectl get pods -A` takes 15 s and `kube-apiserver` memory spikes to 32 GB. How do you diagnose and fix it?</summary>

1. Check `apiserver_request_duration_seconds` and `apiserver_response_sizes` by verb and resource. The usual cause is a rogue client (monitoring script, dashboard, badly written controller) sending unpaginated, unfiltered `LIST`s on `pods`, `events` or large CRDs in a tight loop without an Informer cache.
2. Identify it by `User-Agent` and IP: `sum by (client, verb, resource) (rate(apiserver_request_total[5m]))`, or the audit log.
3. Mitigate: restrict the ServiceAccount with APF (FlowSchema to a low-concurrency level) or RBAC. Refactor the client to SharedInformers, `PartialObjectMetadata`, field selectors and `limit=500` pagination. On recent versions enable **WatchList (streaming lists)**.
</details>

## 5.6 Controllers and the reconcile loop: how Kubernetes thinks

### 1. The controller pattern

![Controller pattern, informers, work queues and built-in controllers](/img/linux-prelims/70f-k8s-controllers-reconcile.jpg)

*Figure: The reconcile loop, informers and work queues, and a tour of built-in controllers.*

You delete a pod that belongs to a Deployment and a replacement appears. Nobody typed a command. That is the controller pattern.

> A controller watches the state of the cluster and makes or requests changes where needed. Each controller tries to move the current cluster state closer to the desired state.

Like a thermostat: the desired temperature is the `spec`, the sensor reading is the `status`, and the loop acts on the gap, not on a button press. Five properties make it robust:

1. **Declarative input.** You say "three replicas"; controllers decide how, for as long as the object exists, including cases you did not think of.
2. **Level-triggered logic.** Reconcile takes the current world and the spec, computes the difference and acts. It never depends on having seen every event, so missed, restarted or duplicated events are harmless. A level is a state ("pod count is wrong"); an edge is a moment of change ("a pod just died"). A level-based controller catches up after any outage.
3. **Idempotence and convergence.** Acting twice gives the same result, and repeated reconciliation converges or reports why it cannot. Retries are safe.
4. **Single responsibility, loose coupling.** Each controller owns one concern and talks to others only through the API (child objects and status). Deployment creates a ReplicaSet, which creates Pods; the scheduler binds them and the kubelet runs them.
5. **Self-healing and drift correction.** Manual changes to controller-owned objects are reverted: delete a ReplicaSet's pod and a new one appears; edit a Deployment-managed pod template and the Deployment overwrites it.

In slow motion: a worker pod is killed at 2 a.m. The informer sees the Pod delete event, the handler looks up the owner (the ReplicaSet) and puts its key on the work queue. A worker calls `Reconcile`, which reads the ReplicaSet from the cache, counts matching pods, sees one fewer than the spec asks, creates one Pod and returns nil. Nobody remembered "the pod died"; the loop only compared the spec with what it could see.

Reconcile is deliberately small: given an object key, it returns nil, returns an error (retry with backoff) or requests a requeue after a delay. It re-reads the object, computes desired children, compares with observed children and makes minimal changes. When a controller undoes your manual change, edit the object that owns it; the controller is doing what its spec says.

### 2. The machinery: informers and work queues

Hundreds of controllers need the same objects; if each did a full LIST per decision the API server would drown. Informers turn many small questions into one long conversation and keep a local copy so every decision is a fast lookup.

- `client-go` underlies controllers; `controller-runtime` builds on it (5.31). The **reflector** LISTs a resource, then WATCHes from the returned resourceVersion, handles reconnects and relists on `410 Gone` (5.5). Changes flow into a **DeltaFIFO** (a queue of "added/updated/deleted plus object" items).
- The **informer** consumes deltas, updates an in-memory **indexer** (thread-safe store with optional indexes such as pods by node name, so no scanning) and calls handlers `OnAdd`, `OnUpdate`, `OnDelete`. **Shared informers** are created once per resource type per process, so one watch serves many controllers.
- A **lister** gives read-only access to the local cache. Reconcile reads from listers (cheap, possibly slightly stale) and writes to the API server. Stale reads are tolerated because writes are conditional on `resourceVersion`: a write from an old copy gets a conflict, and the next pass reads fresh.
- **Resync** is a safety net that periodically re-delivers every cached object as an update (default 10 hours in kube-controller-manager's informers) in case a watch missed something.
- Handlers enqueue the `namespace/name` key of the object (or its owner), not the object. The **work queue** deduplicates keys (many events collapse into one), keeps one worker per key at a time and supports rate-limited requeues with exponential backoff on error, bucket limiters and delayed adds.
- N worker goroutines pop a key, call `Reconcile`, then `Forget` or `AddRateLimited`. Handlers map secondary resources to owners: a Pod change enqueues its ReplicaSet; a Node change enqueues affected pods or DaemonSets. This watch-children, reconcile-parent pattern is at the center of every operator.

At 5,000 nodes and 150,000 pods, one watch per type per process and O(1) local reads are what make this scale. Follow the same split in your own controllers: read from listers, write to the API server. Most controller bugs trace back to breaking it.

### 3. Built-in controllers (a tour)

These ship in kube-controller-manager and the cloud controller manager. Knowing what each owns tells you where to look when an object changes without your input.

#### Deployment → ReplicaSet → Pod

The Deployment decides which version should exist and how fast to change; the ReplicaSet keeps a fixed number of identical pods alive; the Pod runs. That split is why rollback is fast: the old ReplicaSet still exists and is scaled back up.

The Deployment controller keeps one ReplicaSet per unique pod template hash, named `<deployment>-<hash>`. When the template changes it creates a new ReplicaSet and shifts replicas according to the strategy: `RollingUpdate` (`maxSurge` = extra pods allowed, `maxUnavailable` = pods allowed missing, as counts or percentages) or `Recreate`. It tracks `progressDeadlineSeconds` and sets conditions `Progressing`, `Available`, `ReplicaFailure`. `revisionHistoryLimit` keeps old ReplicaSets for `kubectl rollout undo`. `minReadySeconds` delays counting a pod as available so one that crashes after a second is not treated as healthy.

The ReplicaSet controller makes the number of pods matching its selector equal `spec.replicas`, creating from its template and deleting extras (preferring pods that are unscheduled, not ready, recently created, or on nodes with more replicas). It adopts or orphans pods via ownerReferences. It never talks to a node: it writes Pod objects and the rest of the system responds.

```bash
kubectl create deployment web --image=nginx:1.27 --replicas=3
kubectl get deploy,rs,pods -l app=web -o wide
kubectl get rs -l app=web -o jsonpath='{range .items[*]}{.metadata.name}{" owner="}{.metadata.ownerReferences[0].name}{"\n"}{end}'
kubectl set image deploy/web nginx=nginx:1.27.1      # new ReplicaSet, rolling shift
kubectl rollout status deploy/web; kubectl rollout history deploy/web; kubectl rollout undo deploy/web
kubectl delete pod -l app=web --wait=false           # ReplicaSet recreates them
```

The image change creates a new ReplicaSet; the old one is scaled to zero and kept, which is what makes `rollout undo` work.

#### StatefulSet

For workloads where each replica needs its own identity, network address and storage (database clusters). Pods are named `<name>-0` to `<name>-N-1`, each with a stable network ID through a headless Service (no virtual IP; DNS returns each pod's address) and its own PVCs from `volumeClaimTemplates`, which survive pod deletion so data stays with the identity.

`podManagementPolicy`: `OrderedReady` creates and scales in order, waiting for each Ready; `Parallel` does not wait. Updates use `RollingUpdate` (reverse ordinal order, with `partition` for canaries: only ordinals at or above the number get the new version) or `OnDelete`. The controller never runs two pods with the same ordinal and never deletes PVCs automatically unless `persistentVolumeClaimRetentionPolicy` says so. Used for databases, Zookeeper, etcd, some distributed training coordinators.

#### DaemonSet

One pod per eligible node (eligibility from `nodeSelector` or affinity plus tolerations). The controller creates pods with node affinity per node and the default scheduler places them (since 1.12), handles node add/remove and rolling updates with `maxUnavailable` and `maxSurge`. In GPU clusters: NVIDIA device plugin, DCGM exporter, GPU feature discovery, CNI agents, log shippers, node-problem-detector. Per-node agents belong on every GPU node, not once per cluster.

#### Job and CronJob

The Job controller runs pods to completion. Settings: `completions`, `parallelism`, `backoffLimit`, `activeDeadlineSeconds`, `ttlSecondsAfterFinished`. With `completionMode: Indexed` each pod gets a `JOB_COMPLETION_INDEX` (a seat number for sharded work and training workers). `podFailurePolicy` treats specific exit codes or disruptions differently (for example node-drain evictions need not count toward backoff, so maintenance does not fail a training run). `suspend` lets queue managers such as Kueue create Jobs suspended and unsuspend on admission. `managedBy` and elastic scaling appear in newer releases.

The CronJob controller creates Jobs on a schedule: `concurrencyPolicy` `Allow`, `Forbid` (skip when the previous is running) or `Replace`; also `startingDeadlineSeconds`, history limits, time zones. PyTorchJob, MPIJob, RayJob and JobSet build on these ideas with gang semantics (all workers of a job start together or not at all).

#### Node lifecycle and eviction

The node lifecycle controller watches Node leases and status. If heartbeats stop for `node-monitor-grace-period` (default 40 s) it sets `Ready` to `Unknown` and adds the taint `node.kubernetes.io/unreachable:NoExecute` (or `not-ready`). `NoExecute` also evicts pods that do not tolerate it.

Pods tolerate those taints for `tolerationSeconds` (default 300 s, added by the `DefaultTolerationSeconds` admission plugin). After that, taint-based eviction deletes the pods so controllers recreate them elsewhere.

For GPU training you often change this: elastic jobs may use shorter tolerations for quick recovery; longer ones ride out network flaps so a switch reboot does not kill a three-day run. Pods with local state need explicit handling because eviction deletes whatever is local.

A deleted pod on an unreachable node stays `Terminating` until the kubelet returns, the node object is deleted, or someone force deletes it. StatefulSets do not replace such pods unless the node is confirmed gone (split-brain risk); newer releases handle non-graceful shutdown with the `node.kubernetes.io/out-of-service` taint.

### 4. Owners, selectors, finalizers, conditions

![Owners, selectors, finalizers and conditions](/img/linux-prelims/70g-k8s-controllers-owners-finalizers.jpg)

*Figure: How controllers use owner references, finalizers and conditions, and how they fail.*

#### Reconciliation loops and the loose link to Pods

A reconciliation loop compares desired state (three `kuard` Pods) with current state (two running) and acts to close the gap. The same loop handles a manual scale, a node failure and a node rejoining after an hour, with no special rule for each. It is goal driven and self-healing in a few lines of logic.

The link between a ReplicaSet and its Pods is loose: it identifies Pods by label queries and creates them through the same Pod API you use, so you can move a pod out of its care without deleting it.

#### Finalizers

Strings in `metadata.finalizers` block deletion. The API server sets `deletionTimestamp` and keeps the object until its controller removes each finalizer after cleanup. Examples: `kubernetes.io/pv-protection`, `foregroundDeletion`, `batch.kubernetes.io/job-tracking`, an operator's `example.com/cleanup`.

A resource stuck `Terminating` almost always has an unfulfilled finalizer. Fix the controller that should remove it, not only the list. Removing it by hand skips cleanup and can leak cloud disks, IPs and load balancers.

#### Status and conditions

By convention `status.conditions[]` entries carry `type`, `status` (`True`/`False`/`Unknown`), `reason` (CamelCase, machine-readable), `message`, `lastTransitionTime` and `observedGeneration`. `kubectl wait --for=condition=Available`, GitOps health checks and Kueue rely on them. A good controller sets Ready, Progressing or Degraded style conditions with actionable reasons and writes status through the `/status` subresource, so spec edits and status writes do not collide and the controller does not react to its own writes.

### 6. Failure modes and diagnostics

| Symptom | Likely cause | How to check |
|---|---|---|
| Object stuck, no events | Controller not running (leader missing), RBAC denies it, webhook blocks writes | Controller logs, `kubectl get lease`, API audit, admission webhooks |
| Deployment rollout stuck | New pods Pending/CrashLoop, readiness never passes, `maxUnavailable: 0` with no capacity, quota exceeded | `kubectl rollout status`, `describe rs`, events, `ProgressDeadlineExceeded` condition |
| Pod keeps being recreated | Controller reconciling a crash/eviction; or two controllers fighting over the same object | `ownerReferences`, controller logs, `managedFields` |
| Reconcile hot loop | Controller updates the object every pass (non-idempotent write, status change triggers itself) | Write rate in audit, metrics, `resourceVersion` churn; add change detection, ignore status-only updates (predicates) |
| Controller lag | Work queue depth high, too few workers, slow external calls | `workqueue_depth`, `workqueue_queue_duration_seconds`, `workqueue_work_duration_seconds` |
| 409 Conflict errors in logs | Concurrent writers | Occasional is expected; excessive means fighting actors or stale cache; use patch/SSA |
| Namespace stuck Terminating | Finalizers, unavailable aggregated API (metrics.k8s.io), blocked CRD instances | `kubectl get ns x -o json \| jq .status.conditions`, `kubectl api-resources` errors |
| Pods Terminating forever on a dead node | kubelet unreachable | Wait for node deletion; force delete only if sure the node is down; `out-of-service` taint |
| Replicas flap after HPA | HPA and manifest both set replicas (GitOps) | Omit `replicas` in GitOps manifests, or `ignoreDifferences` |
| Orphans after delete | `--cascade=orphan`, missing ownerRefs in custom controllers | GC rules |

If several rows fit, check the cheapest first (controller logs or the lease holder). controller-runtime exposes `controller_runtime_reconcile_total{result}`, `controller_runtime_reconcile_time_seconds`, `controller_runtime_active_workers`, `workqueue_*`, `rest_client_requests_total` and leader election gauges.

### 9. Common mistakes

Most come from a controller remembering things instead of recomputing them, or a human editing the wrong object.

- Edge-triggered controllers with internal state, instead of recomputing from the API.
- Status updates that retrigger reconcile of the same object endlessly (no predicates or change detection).
- Many controllers LISTing from the API server instead of using shared informers.
- No ownerReferences on children (orphans, leaks), or two controller owners.
- Finalizers without a controller that will run at deletion (uninstalling the operator before deleting its CRs).
- Ignoring `409 Conflict`, or retrying without backoff.
- Remediation controllers acting on every alert without budgets.
- No leader election, or long lease durations that slow failover.
- GitOps-declared replica counts mixed with HPA.
- Using `kubectl delete pod` as a fix for something a controller will recreate identically.

### 10. Interview angles

- What is a controller? Explain the reconcile loop and why it is level-triggered.
- How do informers, caches and work queues reduce API server load?
- What happens when you delete a pod owned by a ReplicaSet? When a node dies?
- How does a Deployment roll out a new version? What are `maxSurge` and `maxUnavailable`?
- What are ownerReferences and finalizers? Why is your namespace stuck Terminating?
- How does leader election work, and what happens during failover?
- How would you design a controller that cordons unhealthy GPU nodes safely?
- Why do we have both Deployment and ReplicaSet?

### Checkpoint questions (20)

<details>
<summary>1. Why does `Reconcile(ctx, req)` accept only a `namespace/name` key instead of the event payload?</summary>

Passing only the key enforces **level-triggered reconciliation**:
1. The object may change 5 more times between enqueue and a worker popping the key; the `WorkQueue` collapses them into one deduplicated key.
2. `Reconcile(key)` reads the latest snapshot of the object and its children from the Informer `Lister` cache, compares with desired state and acts on the current difference. If the object is gone (`apierrors.IsNotFound(err)`) it was deleted and `Reconcile` returns `nil`.
</details>

<details>
<summary>2. Trace a watch event through `client-go`: `Reflector` to `DeltaFIFO` to `SharedInformer` to `Indexer` to `ResourceEventHandler` to `WorkQueue` to `Worker`.</summary>

1. `Reflector` lists at a `resourceVersion`, opens a `WATCH` and pushes `(DeltaType, Object)` into a `DeltaFIFO`.
2. `SharedInformer` pops items, updates the thread-safe `Indexer` cache and fires handlers (`OnAdd`, `OnUpdate`, `OnDelete`).
3. `ResourceEventHandler` extracts the `namespace/name` key of the object (or its owner via `ownerReferences`) and calls `queue.Add(key)` on the rate-limiting `WorkQueue`.
4. `Worker` goroutines call `queue.Get()`, run `Reconcile(key)`, `queue.Done(key)`, then `queue.Forget(key)` on success or `queue.AddRateLimited(key)` on error (exponential backoff). Follow these hops to find where an event gets stuck.
</details>

<details>
<summary>3. How does a `WorkQueue` prevent two workers reconciling the same object (`default/web`) at once?</summary>

It keeps `dirty` and `processing` sets next to its FIFO `queue`.
- `Add("default/web")` puts the key in `dirty`; if it is not in `processing` it is appended to `queue`. Adding it again while in `dirty` does nothing (deduplication).
- `Get()` by Worker 1 moves the key from `dirty` to `processing`.
- A new event for the key while Worker 1 runs puts it back in `dirty` but not in `queue`, since it is `processing`.
- Only when Worker 1 calls `Done("default/web")` is the key re-appended to `queue`, for one more sequential pass.
</details>

<details>
<summary>4. What is the "Watch Children, Enqueue Parent" pattern?</summary>

A `ReplicaSet` controller reconciles ReplicaSets but must react at once when a child Pod crashes. It registers a handler on Pods that reads `pod.metadata.ownerReferences` where `controller: true`, finds the owning ReplicaSet's `namespace/name` and enqueues that key in the ReplicaSet work queue (`EnqueueRequestForOwner` in `controller-runtime`).
</details>

<details>
<summary>5. Why does Kubernetes separate `Deployment` and `ReplicaSet` instead of having `Deployment` manage Pods directly?</summary>

Each does one job. A `ReplicaSet` keeps N identical Pods running for one immutable pod-template hash (`kuard-2738859366`). A `Deployment` orchestrates the change between versions across several ReplicaSets: scale the new one (`v2`) up while the old (`v1`) scales down, per `maxSurge` and `maxUnavailable`, and track `revisionHistoryLimit` so `kubectl rollout undo` is an instant rollback.
</details>

<details>
<summary>6. How do you quarantine a misbehaving Pod for live debugging without its ReplicaSet killing it or leaving the service under-replicated?</summary>

Remove or change the label the ReplicaSet selects on:

```bash
kubectl label pod web-xxxx app-
```

On its next pass the ReplicaSet sees `web-xxxx` no longer matches `app=web`, removes the ownerReference (orphaning it, so it keeps running untouched) and creates a new healthy Pod, keeping full capacity. Then `kubectl exec`, `nsenter` or `nvidia-smi` into the orphan.
</details>

<details>
<summary>7. When a ReplicaSet scales down (5 to 3), how does it choose which 2 Pods to delete first?</summary>

It sorts and deletes the least valuable or most problematic pods first:
1. Unscheduled (`Pending`, `spec.nodeName == ""`) before scheduled.
2. Annotation `controller.kubernetes.io/pod-deletion-cost`: lowest integer first.
3. Pods on nodes with more replicas of this ReplicaSet (keeps survivors spread).
4. Not-Ready before Ready.
5. Pods Ready for the shortest time (newest, or higher restart counts) go last.
</details>

<details>
<summary>8. How does a `StatefulSet` differ from a `Deployment` in naming, network identity, storage and scaling order?</summary>

- Stable ordinal names `<name>-0` to `<name>-(N-1)` and deterministic hostnames.
- A headless Service (`clusterIP: None`) gives each pod a stable DNS name `<pod-name>.<service-name>.<ns>.svc.cluster.local`.
- `volumeClaimTemplates` create a dedicated PVC (`data-<name>-0`) per ordinal that stays bound across restarts and rescheduling.
- `OrderedReady` scales up `0, 1, 2` waiting for Ready, scales down in reverse and rolls updates in reverse. `partition: K` makes only ordinals K and above update.
</details>

<details>
<summary>9. Why does a StatefulSet refuse to replace a Pod on a dead node while it is `Terminating`, and how does the `out-of-service` taint solve it?</summary>

A StatefulSet guarantees at most one Pod per ordinal, preventing two writers corrupting one volume (split-brain). So it will not create a replacement `web-0` until the old node's kubelet confirms the old container stopped; if the node crashed, `web-0` stays `Terminating` indefinitely.

Once an admin or fencing automation confirms the host is powered off (IPMI/Redfish or cloud API), the taint `node.kubernetes.io/out-of-service=nodeshutdown:NoExecute` tells the control plane the node is fenced. It force-completes pod termination and detaches volumes, so the StatefulSet and multi-node GPU jobs reschedule cleanly.
</details>

<details>
<summary>10. What are the three `Job` concurrency patterns, and how does `completionMode: Indexed` work for distributed training?</summary>

- **One-shot** (`completions: 1, parallelism: 1`): one Pod to exit `0`.
- **Parallel fixed completions** (`completions: N, parallelism: M`): up to M Pods at once until N successes.
- **Work queue** (`completions` unset, `parallelism: M`): M workers pull from an external queue until empty.

With `completionMode: Indexed` (multi-node PyTorch or MPI) each Pod gets a stable index `0` to `completions - 1` in `JOB_COMPLETION_INDEX` and hostname `<job>-<index>`, mapping to `RANK`/`NODE_RANK` without a StatefulSet.
</details>

<details>
<summary>11. What is the difference between `restartPolicy: OnFailure` and `Never` in a Job, and what does `podFailurePolicy` add?</summary>

- **`OnFailure`:** on non-zero exit the kubelet restarts the container in place on the same node with crash-loop backoff, until success or `backoffLimit`.
- **`Never`:** the kubelet leaves the failed Pod (logs and placement kept for post-mortem) and the Job controller creates a replacement that the scheduler can place on a healthier GPU node.
- **`podFailurePolicy`:** rules on exit codes (exit `42` = non-retryable config error, so `FailJob` at once without wasting GPU hours) and Pod conditions such as `DisruptionTarget` (node drain or spot preemption maps to `Ignore`, so infrastructure evictions do not use up `backoffLimit`).
</details>

<details>
<summary>12. How does `suspend: true` on a Job (or JobSet/PyTorchJob) enable queue managers like Kueue?</summary>

Kueue's mutating webhook sets `spec.suspend: true` at creation, and the Job controller creates zero Pods while it is true, so unqueued jobs do not flood the scheduler or partially claim GPUs (deadlock risk). Once Kueue verifies enough `ClusterQueue` GPU quota for the whole job (gang admission), it patches `suspend: false` and injects nodeSelector/flavor labels, and the Job controller creates all Pods at once.
</details>

<details>
<summary>13. What fields belong in an `OwnerReference`, and what is the difference between `controller: true` and `blockOwnerDeletion: true`?</summary>

Fields: `apiVersion`, `kind`, `name`, `uid`, `controller` and `blockOwnerDeletion` (both `*bool`).
- `controller: true` marks the managing controller. Several ownerReferences are allowed for garbage collection, but at most one may have `controller: true`.
- `blockOwnerDeletion: true` matters under Foreground deletion: the owner stays `Terminating` (under the `foregroundDeletion` finalizer) until every child with this flag is deleted.
</details>

<details>
<summary>14. What causes a "reconcile hot loop" in a custom controller, and what two practices prevent it?</summary>

`Reconcile(key)` writes to the object or its `.status` on every pass even when nothing meaningful changed (for example `status.lastChecked = time.Now()`, or re-applying a child spec with unsorted slices). Each write bumps `resourceVersion`, fires `OnUpdate` and re-enqueues the key in a tight loop.

Prevent it by:
1. Writing only when state differs; no wall-clock timestamps in `status`; update `lastTransitionTime` only when a condition's `status` flips.
2. Using `GenerationChangedPredicate` (or ignoring status-only updates) on the primary watch; `/status` writes do not increment `generation`, so they no longer retrigger `Reconcile`.
</details>

<details>
<summary>15. Why does a Namespace get stuck `Terminating`, and how do you diagnose and resolve it safely?</summary>

The namespace controller must delete every resource inside before removing the `kubernetes` finalizer from `spec.finalizers`. Two causes:
1. A resource with an unfulfilled finalizer (a CRD instance whose operator was uninstalled, a still-mounted PVC). Find it:
   `kubectl api-resources --verbs=list --namespaced -o name | xargs -n 1 kubectl get --show-kind --ignore-not-found -n <ns>`
2. An unavailable `APIService` (a broken `metrics-server` or custom adapter) blocks the controller from listing that API group. If `kubectl get apiservices` shows `AVAILABLE = False`, fix or delete it and the namespace finishes deleting. `kubectl get ns <ns> -o json | jq .status.conditions` shows the exact blocker.
</details>

<details>
<summary>16. What are the default `Lease` leader-election timings, and why does a leader deliberately `os.Exit(1)` if it loses its lease?</summary>

- Defaults: `leaseDuration` 15 s, `renewDeadline` 10 s, `retryPeriod` 2 s.
- If the leader hit a partition or GC pause and kept its workers running past `leaseDuration`, a standby would acquire the Lease and two leaders would reconcile at once (split-brain). Exiting as soon as `renewDeadline` expires stops all workers before the new leader takes over at 15 s.
</details>

<details>
<summary>17. Which Prometheus metrics show a controller is falling behind?</summary>

1. `workqueue_depth{name="<controller>"}`: keys waiting; should return to `0` after bursts, and a climbing depth means workers cannot keep up.
2. `workqueue_queue_duration_seconds_bucket`: how long keys wait before a worker pops them.
3. `workqueue_work_duration_seconds_bucket` (`controller_runtime_reconcile_time_seconds`): how long each `Reconcile` takes.
4. `workqueue_retries_total` (`controller_runtime_reconcile_errors_total`): rate of failed reconciles triggering backoff requeues.
</details>

<details>
<summary>18. What is the Informer `resyncPeriod` (default 10 hours in `kube-controller-manager`), and why not set it to 5 seconds?</summary>

At each `resyncPeriod` the Informer fires synthetic `OnUpdate(oldObj, newObj)` events (with `oldObj == newObj`) for every cached object, as a safety net against bugs or missed external changes. At 5 seconds a large cluster re-reconciles every object every 5 seconds, burning CPU and API write QPS for nothing. Use watches for Kubernetes resources and a targeted `RequeueAfter` only for objects waiting on unwatchable external operations. If tempted to shorten resync to chase a bug, look for the bug in the watch logic.
</details>

<details>
<summary>19. Why must an automated GPU node remediation controller enforce a global concurrency budget?</summary>

A bad NCCL environment variable, a faulty DCGM exporter upgrade or a power/cooling spike can make 80% of a 500-node cluster (400 nodes) report a health alert at once. Without a blast-radius budget (never cordon or drain more than 2 nodes or 5% of the pool without human approval), a naive controller cordons and drains all 400, turning a false alarm into a total outage.
</details>

<details>
<summary>20. Why does `kubectl edit pod` or `kubectl delete pod` rarely fix a config bug on a Deployment- or DaemonSet-managed workload?</summary>

The Pod is owned by a ReplicaSet or DaemonSet controller via `ownerReferences`. Deleting it just makes the controller create an identical Pod from the unchanged `spec.template`, usually within milliseconds. Modify the top-level owner's `spec.template` (Deployment, StatefulSet, DaemonSet or Job YAML in Git) and let the controller roll out the fix.
</details>
