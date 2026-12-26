---
id: "tr-k8s-01"
title: "Architecture, API server, etcd and controllers"
sidebar_label: "1. Architecture and control plane"
sidebar_position: 1
description: "Control-plane and node components, how a request becomes cluster state, etcd basics, controllers and the reconcile loop, with console troubleshooting cases."
---

# Architecture, API server, etcd and controllers

A GPU node drops out of the cluster at two in the morning. Your pods show `Pending`, and `kubectl` times out when you type it. Where do you look first? The answer depends on how the cluster is built. Kubernetes is not one program. It is a set of small components that talk through one shared store, and each component has a narrow job.

This chapter maps those components, follows a pod from `kubectl apply` to a running container, explains the API server and etcd, and shows how controllers keep the cluster close to what you asked for. The last part gives you four console cases you can work through step by step.

## 5.3 Kubernetes architecture overview: components and what talks to what

### Basics before you start

In simple words, Kubernetes runs your applications on a group of machines and keeps them running. A few words come up again and again in this part.

- **Cluster.** The whole group: the machines plus the software that manages them. You talk to the cluster as one thing, through its API.
- **Node.** One machine in the cluster, physical or virtual. Pods run on nodes. A GPU node has GPUs, and pods ask for them.
- **Pod.** The smallest unit that Kubernetes runs. It is one or more containers that share an IP address and storage. A training worker is usually one pod.
- **Control plane.** The brain of the cluster. It saves the desired state, decides where pods should run and notices when reality drifts from the plan. It usually runs on its own machines, apart from the workers.
- **kubelet.** The agent on each node. It starts and watches the containers that belong to its node.

A small example makes this concrete. You ask for three copies of a web app. The control plane saves that wish and picks three nodes that have room. The kubelet on each node starts one copy. If one copy dies, the control plane notices and starts a new one. You never told any machine to do that work step by step.

### 1. The big picture

![Kubernetes architecture](/img/tr/k8s-01/01-architecture.jpg)

*Figure 5.3.1. Control plane and worker node components, and what talks to what.*

"kubectl is timing out, so the cluster is down" hides several possible failures: an overloaded API server, a slow etcd, a broken network path. Only a map of the whole cluster splits that one sentence into separate questions. Two rules explain most of the architecture, and almost every failure breaks one of them.

1. **The API server is the only component that reads and writes etcd.** The scheduler, controllers, kubelets, kube-proxy, operators and `kubectl` all talk to the API server instead. That gives you one place for authentication, authorization, admission, validation, defaulting, versioning and auditing.
2. **Components do not call each other to say "do X".** They write desired state to the API as objects, then **watch** for the changes that matter to them and act. The scheduler does not tell the kubelet to run a pod. It writes `spec.nodeName` into the Pod object. The kubelet watches for pods bound to its node and starts the containers. This decoupling is why Kubernetes tolerates component restarts and why it is easy to extend: a new component simply watches the objects it cares about.

A watch is a long-running request. The client asks, "tell me every change to pods on my node from now on," and the server keeps the connection open and sends each change as it happens. You will meet this word many times in this chapter.

### 2. Control plane components

The control plane holds the cluster's state and makes its decisions. Each part has a narrow job. When `kubectl apply` hangs, read this section as a list of suspects.

#### kube-apiserver

Every request goes through kube-apiserver. It is a stateless, horizontally scalable HTTPS server on port 6443 by default, so you can run several copies behind a load balancer. It exposes the API as REST resources grouped by API group and version (`/api/v1/pods`, `/apis/apps/v1/deployments`). `watch` streams change events over long-lived HTTP connections. It also proxies `exec`, `attach` and `portforward` to kubelets, and it serves aggregated APIs (metrics-server, custom API servers), discovery endpoints and OpenAPI, the schema that describes every field of every object.

Each request passes through a pipeline. Authentication (certificates, tokens, OIDC, webhook) checks who you are. Authorization (RBAC, Node, webhook) checks what you may do. Admission runs next: mutating admission can change the object, while validating admission can only accept or reject it. Then the object is persisted to etcd and the response returns. **API Priority and Fairness (APF)** queues requests by flow (a group of similar requests, such as all writes from one controller), so one noisy client cannot crowd out the rest.

kube-apiserver keeps objects in an in-memory watch cache and serves most reads and watches from it rather than from etcd. The details are in the API server section below.

#### etcd

etcd is a distributed, consistent key-value store that uses Raft. Raft is a consensus method: several machines agree on one sequence of writes even when some of them fail. Clients connect on port 2379 and peers connect on 2380. etcd holds **all cluster state**: objects serialized as protobuf under keys like `/registry/<group>/<resource>/<namespace>/<name>`, plus leases and events.

Quorum is the smallest majority that must agree before a write counts. A 3-member cluster has quorum 2 and tolerates 1 failure. A 5-member cluster tolerates 2. A 4-member cluster has quorum 3, so it still tolerates only 1, which is why odd member counts are standard.

Performance depends on disk fsync latency, network latency between members, and database size. etcd waits for fsync before it answers a write, so a slow disk slows every write in the cluster. Use SSD or NVMe. The default quota is 2 GiB and the suggested maximum is 8 GiB. etcd is the most critical stateful component, so backups and restore drills are mandatory. The steps for backing up and restoring etcd are in the API server and etcd section.

#### kube-scheduler

The scheduler watches for Pods with no `spec.nodeName`. The **scheduling cycle** filters out the nodes that cannot run the Pod, scores the survivors and selects one. The **binding cycle** then writes a `Binding` to the API. Filtering is a yes-or-no question ("enough free GPUs?"). Scoring is a ranking ("least full node?").

The scheduler is plugin-based (the Scheduling Framework), with extension points `PreFilter`, `Filter`, `PostFilter` (preemption: removing lower-priority pods to make room), `Score`, `Reserve`, `Permit` and `Bind`. It does not start containers, and it does not look at node runtime state beyond what the API provides: allocatable resources, labels, taints, volume topology and existing pods. It never checks whether the image is already on the node. Image locality can be a scoring input, but nothing is guaranteed.

Example: a training pod asks for GPUs. Node A has none free, so Filter removes it. Nodes B and C pass, and Score prefers C because it has more room. The scheduler writes the binding for C, and nothing else happens until C's kubelet notices.

Several schedulers can run side by side through `spec.schedulerName` (Volcano, or a custom GPU-topology scheduler). A pod that names one is ignored by the others.

The scheduler only decides and writes the binding. The kubelet does the starting. So a scheduler outage leaves running pods alone, and a Pending pod with no events usually points at the scheduler.

#### kube-controller-manager

This is one binary that runs many **controllers**. Each controller is a control loop for one kind of object: read the current state, compare it with the desired state, make a small change. Examples are node lifecycle (marks nodes NotReady, evicts pods), ReplicaSet, Deployment, StatefulSet, DaemonSet, Job, CronJob, EndpointSlice, Namespace, ServiceAccount, PV/PVC binding and attach/detach, HPA, the garbage collector (which follows ownerReferences), TTL and certificate signing.

Controllers use **informers** (list and watch with a local cache) and work queues (objects that need attention, handled in turn). Leader election keeps one instance active among the replicas; the controllers section explains it.

Always find the controller that owns the object you are debugging. A Deployment that never creates pods points at the Deployment or ReplicaSet controller. A Service without endpoints points at the EndpointSlice controller.

#### Static pods and manifests on a kubeadm node

![kubeadm node](/img/tr/k8s-01/06-kubeadm-node.jpg)

*Figure 5.3.2. Files on a kubeadm control-plane node and how to read logs without the API.*

A static pod is a pod that the kubelet starts from a YAML file on its own disk, not from the API. The control plane pods on a kubeadm cluster are static pods. This is how the cluster can start before its own API server exists, because the kubelet does not need the API to start them.

The files and folders you will meet on a kubeadm control-plane node:

- `/etc/kubernetes/manifests/`: the static pod manifests (`etcd.yaml`, `kube-apiserver.yaml`, `kube-controller-manager.yaml`, `kube-scheduler.yaml`). The kubelet watches this folder. Move a file out and its pod stops. Move it back and the pod starts again.
- `/var/lib/kubelet/config.yaml`: the kubelet's own configuration. Its `staticPodPath` field names the manifest folder.
- `/usr/lib/systemd/system/kubelet.service.d/10-kubeadm.conf`: the systemd drop-in that starts the kubelet with its flags.
- `/etc/kubernetes/admin.conf`, `controller-manager.conf`, `scheduler.conf` and `kubelet.conf`: kubeconfig files for the admin user and for each component.
- `/etc/kubernetes/pki/`: the cluster certificates and private keys. etcd keeps its own set in `/etc/kubernetes/pki/etcd/`.
- `/var/lib/etcd/`: the etcd data directory on a stacked control-plane node.

Once the API server is up, the kubelet creates read-only mirror pods, so `kubectl -n kube-system get pods` shows `kube-apiserver-<node>` and the others. Deleting a mirror pod with `kubectl` does not stop it. The file in the manifest folder is the real owner.

#### Reading control-plane logs with crictl and journalctl

When the API server is down, `kubectl logs` cannot help you. Go to the node and read the logs there.

- `sudo journalctl -u kubelet --since "15 min ago"`: the kubelet log. It shows why a static pod will not start, such as a bad flag, a missing file, a certificate error or an image pull failure.
- `sudo journalctl -u containerd -n 200`: the container runtime log. On CRI-O nodes, use `-u crio`.
- `sudo crictl ps -a | grep kube-apiserver`: lists control-plane containers, including exited ones. The `-a` flag matters, because a container that crashes again and again shows up as `Exited`.
- `sudo crictl logs <container-id>`: the output of that container. Add `--tail=100` for the last lines only.
- If `crictl` cannot find the runtime, pass the socket: `sudo crictl --runtime-endpoint unix:///run/containerd/containerd.sock ps -a`.

`crictl` talks to the container runtime directly, not to the API. So it still works when the API server is down, which is why it is the first tool you reach for on a broken control-plane node.

#### What talks to what

The table below is the map to keep in your head. Every arrow ends at the API server, except the two arrows that go from the API server out to a node.

| From | To | What it does |
|---|---|---|
| kubectl and every controller | kube-apiserver | Reads, writes and watches objects |
| kube-apiserver | etcd | The only path to stored state |
| kube-scheduler | kube-apiserver | Watches unscheduled pods, writes bindings |
| kube-controller-manager | kube-apiserver | Watches objects, writes child objects and status |
| kubelet | kube-apiserver | Watches its own pods, reports node and pod status, renews its Lease |
| kube-proxy | kube-apiserver | Watches Services and EndpointSlices, then programs node rules |
| kube-apiserver | kubelet (port 10250) | Carries logs, exec, attach and port-forward to the node |
| kubelet | container runtime | Starts and stops containers through CRI |
| kubelet | CNI plugin | Gives each pod its network namespace and address |
| kubelet | CSI node plugin | Mounts and unmounts volumes for the pod |

### 3. From `kubectl apply` to a running container

![From apply to container](/img/tr/k8s-01/02-apply-to-container.jpg)

*Figure 5.3.3. Eight steps from kubectl apply to a running container, with a first check at each.*

Where does a pod actually come from? From a relay of components, none of which calls another directly. Each one picks up work from the API server and writes its result back. The arrows always point at the API server, never between two workers: the kubelet does not hear from the scheduler, it hears from the API server that a pod now has its node name. So you debug a stuck pod by looking at object state.

### 4. High availability and failure behaviour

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

The kubelet row in numbers: the node turns NotReady at 40 s, and eviction starts once the 300 s toleration runs out, so 40 + 300 = 340 s after the heartbeats stop. What on-call sees, in order: the heartbeats stop (no alarm yet during the grace period); Ready flips to Unknown and the node takes the unreachable taint (your first alert); pods keep running for the toleration window (pods that explicitly opt out are evicted at once); then the remaining pods are marked for eviction and replacements start on healthy nodes. A gang-scheduled training job that loses one worker is affected as a whole.

The key lesson: running workloads do not depend on the control plane being up. Only changes do. A control plane outage during a multi-day training run is often survivable, while a node or network failure is not. Keep separate runbooks and alarms for each.

### Common mistakes

Most of these come from one wrong picture of the cluster. For each, ask which of the two architecture rules from the big picture it breaks.

- Thinking components call each other directly, so you hunt for a command instead of looking at object state, events and watches.
- Assuming a control plane failure kills workloads, or that workloads run forever when nodes lose connectivity (taint evictions catch them).
- Running a single control-plane node, or two etcd members: neither gives any quorum benefit.
- Putting etcd on slow disks, or sharing control-plane nodes with heavy workloads.
- Exposing kubelet or etcd ports broadly, or leaving anonymous auth on.
- Using the API as a database for high-churn data: huge Events, thousands of tiny objects, giant ConfigMaps.
- Forgetting add-ons (CNI, DNS, metrics) in a "minimal" design.
- Not planning for burst load from large batch jobs, which hits APF and scheduler throughput.

### How it fails

In simple words, these are the control-plane and node failures that show up most often. Each item gives the symptom, the cause and the first thing to check.

1. **`kubectl` cannot connect at all.** The output says the connection was refused, or it times out. The cause is a wrong server address in the kubeconfig, a stopped kube-apiserver, a broken load balancer or a network path problem. Check `kubectl config view --minify`, then the API server container on a control-plane node with `crictl`. A full case is in the console section.
2. **A node flips to `NotReady`.** The kubelet has stopped, the runtime is unhealthy, the CNI plugin is missing, or the node is under memory or disk pressure. Check `kubectl describe node`, then `journalctl -u kubelet` on the node.
3. **A fresh node stays `NotReady` and never gets a pod.** No CNI plugin is installed, or its agent cannot start. Check `/etc/cni/net.d` and the CNI DaemonSet pods in `kube-system`.
4. **Pods stay `Pending` with no events.** The scheduler is down or not the leader, or no node is free. Check the `kube-scheduler` lease and the scheduler pod. A full case is in the console section.
5. **A Deployment never creates its pods.** The controller-manager is down, or its RBAC was changed. Check the `kube-controller-manager` lease and its logs.
6. **Apps cannot resolve service names, but the Service exists.** CoreDNS is down or overloaded, or the pod's `/etc/resolv.conf` points at the wrong DNS address. Check the CoreDNS Deployment and the file inside the pod.
7. **A Service has no endpoints.** The selector does not match any pod labels, or the pods are not Ready. Check the Service selector against `kubectl get pods --show-labels`.
8. **Pods vanish from a node under pressure.** The kubelet evicts pods when memory, disk or PIDs run short. Check the pressure conditions and the eviction events.
9. **Pods on a dead node stay `Terminating` for a long time.** The kubelet is unreachable, so nothing confirms that the containers stopped. Wait for the node to return or be deleted. Force deletion only when you are sure the node is down.
10. **`kubectl logs` or `kubectl exec` fails for one node only.** The API server cannot reach that kubelet on port 10250. Check the firewall rule and the kubelet's log.
11. **Pods are created but nothing starts, and the kubelet log shows a certificate error.** The kubelet or control-plane certificate has expired or does not match. A full case is in the console section.

### Checkpoint questions (8)

<details>
<summary>1. Walk through the request pipeline inside `kube-apiserver` for `POST /api/v1/namespaces/default/pods`.</summary>

1. **API Priority and Fairness:** sorts the request into a flow (`FlowSchema`, `PriorityLevelConfiguration`) so noisy clients cannot starve system traffic and heartbeats.
2. **Authentication:** X.509 client cert, ServiceAccount JWT, OIDC token or webhook.
3. **Authorization:** may this identity `create` `pods` in `default`? (RBAC, Node authorizer, webhook)
4. **Mutating admission:** built-in plugins (`DefaultStorageClass`, ServiceAccount token injection), then `MutatingAdmissionWebhook`s (inject sidecars, defaults, `runtimeClassName: nvidia`).
5. **Schema validation** against OpenAPI v3.
6. **Validating admission:** `ValidatingAdmissionPolicy` (CEL) and `ValidatingAdmissionWebhook`s.
7. **Persistence and watch fan-out:** write to etcd (Protobuf for built-ins, JSON for CRDs), update the watch cache, return `201 Created`.
</details>

<details>
<summary>2. Trace the chain of controllers and components from `kubectl apply -f deployment.yaml` to a running container.</summary>

1. **`kubectl` to kube-apiserver to etcd:** the Deployment (`replicas = 3`) is persisted.
2. **Deployment controller** creates a **ReplicaSet**.
3. **ReplicaSet controller** sees 0 pods against 3 desired and creates **3 Pod objects** (`Pending`, `spec.nodeName: ""`).
4. **kube-scheduler** runs Filter and Score and writes a **Binding** (`spec.nodeName = "gpu-node-01"`).
5. **kubelet on gpu-node-01** calls containerd over CRI: `RunPodSandbox`, CNI setup, `PullImage`, `CreateContainer`, `StartContainer`. It runs probes and patches Pod status (`Running`, `Ready: True`, `podIP`).
6. **EndpointSlice controller** adds the Ready pod's IP to the Service's EndpointSlices.
</details>

<details>
<summary>3. Why is `kubelet` a host `systemd` service rather than a Pod, and how do static pods work in `kubeadm`?</summary>

- **Why:** the kubelet starts Pods. If it were itself a scheduled Pod, there would be a chicken-and-egg bootstrap deadlock.
- **Static pods:** the kubelet watches `/etc/kubernetes/manifests/`. Any Pod YAML there (`etcd.yaml`, `kube-apiserver.yaml`, `kube-controller-manager.yaml`, `kube-scheduler.yaml`) is started directly via CRI, even before an API server exists. That is how kubeadm bootstraps the control plane. Once the API server is up the kubelet creates read-only **mirror Pods** (`kube-apiserver-<node>`) in `kube-system`.
</details>

<details>
<summary>4. What is the difference between a Node's `Capacity` and `Allocatable`, and why does it matter?</summary>

- **`Capacity`:** total hardware detected (`64` CPU, `512Gi` RAM, `8` `nvidia.com/gpu`).
- **`Allocatable`:** what the scheduler may hand to Pods: `Capacity - kube-reserved - system-reserved - eviction-threshold`.

Without `kube-reserved` (kubelet, containerd) and `system-reserved` (`sshd`, `systemd`, kernel), Pods can take all CPU and RAM, the kubelet misses heartbeats and the node goes NotReady. GPUs are not used by host daemons, so GPU Allocatable equals Capacity when the device plugin is healthy.
</details>

<details>
<summary>5. When does `kube-apiserver` initiate an outbound connection TO a node's `kubelet` (`:10250`)?</summary>

Normally the kubelet connects out to `kube-apiserver:6443`. The direction reverses for `kubectl logs`, `exec`, `attach`, `port-forward` and `kubectl proxy` to a node or pod: the API server acts as client to the kubelet on 10250. Where control plane and workers are separated by NAT or firewalls, this path may run through `konnectivity-agent` tunnels.
</details>

<details>
<summary>6. What happens to running GPU training Pods if all `kube-apiserver` instances (or `etcd`) go down?</summary>

Running Pods keep executing. Containers are managed locally by the shim and kubelet, and iptables/IPVS/eBPF rules stay programmed, so an in-progress multi-node NCCL job continues. But no new Pods are scheduled, crashed Pods needing a controller are not replaced, `kubectl` fails, and autoscalers and operators cannot act.
</details>

<details>
<summary>7. Trace the timeline when a worker's `kubelet` stops heartbeating.</summary>

1. **T+0 to 10 s:** the kubelet normally renews its Lease in `kube-node-lease` every **10 s**.
2. **T+40 s (`node-monitor-grace-period`):** the Node Lifecycle Controller sees no renewal, sets `Ready` to **`Unknown`** and adds the `node.kubernetes.io/unreachable:NoExecute` taint (plus `NoSchedule`).
3. **T+340 s (40 s + 300 s default `tolerationSeconds`):** every Pod gets a default 300 s toleration for `unreachable`/`not-ready:NoExecute`. When it expires the controller marks Pods for eviction. If the node is unreachable, Pods stay `Terminating` until the node returns or `cloud-controller-manager` deletes it.
</details>

<details>
<summary>8. Compare stacked etcd vs external etcd HA topologies.</summary>

- **Stacked (kubeadm default, 3 nodes):** each control-plane node runs the API server, controller-manager, scheduler and a local etcd member as static pods. Fewer hosts (3 instead of 6) but coupled failure domains: losing one host loses an API server and an etcd member, and a noisy API server can hurt etcd.
- **External (3 control-plane + 3 etcd nodes):** etcd isolated on dedicated hosts with dedicated NVMe and its own blast radius. Recommended for large production clusters (over 1,000 nodes).
</details>

## 5.5 The API server and etcd: how a request becomes cluster state

### Basics before you start

In simple words, the API server is the front door of the cluster. Every command, every controller and every node talks to it. etcd is the cluster's memory: the database where the API server keeps everything. A few words come up again and again in this part.

- **API.** The set of web addresses the cluster answers on. Each object type has its own address. You read and change objects by sending HTTP requests, and `kubectl` sends them for you.
- **Object.** One thing the cluster stores, such as a Pod, a Service or a Node. Each object has a kind (its type), a name and a namespace (a group of names inside the cluster).
- **Kind and resource.** The kind is the type name, such as `Deployment`. The resource is the plural word used in the web address, such as `deployments`.
- **etcd.** A small, consistent database that several machines share. It keeps one agreed copy of every object, even when one machine fails.
- **Key-value store.** A database that maps a key (a label, such as a path) to a value (the data). etcd keys look like file paths.

A small example: `kubectl get pods -n shop` sends a request to the web address for pods in the `shop` namespace. The API server checks who you are, checks that you may read pods, reads the answer and sends it back. The data came from etcd or from the API server's own cache.

### 1. The API surface

Every object has an address in the API that follows a pattern. Once you can read that pattern, a URL in a log becomes a sentence.

#### Kubeconfig, contexts and authentication

`kubectl` does not know where the cluster is by itself. It reads a **kubeconfig** file, by default `~/.kube/config`, or the files listed in the `KUBECONFIG` environment variable. A kubeconfig has three lists:

- **clusters**: the API server address (`server: https://10.0.0.10:6443`) and the certificate authority that signed its certificate.
- **users**: your credentials, such as a client certificate, a token or an exec plugin that fetches a short-lived token.
- **contexts**: a named pair of one cluster and one user, with an optional default namespace. `kubectl` uses the current context.

The commands that matter in a console task:

```bash
kubectl config current-context                  # which cluster you are talking to right now
kubectl config get-contexts                     # all contexts; the star marks the current one
kubectl config use-context prod-gpu-1           # switch context
kubectl config view --minify                    # only the current context, with the server address
kubectl config set-context --current --namespace=shop   # change the default namespace
KUBECONFIG=~/.kube/config:~/kube-admin.conf kubectl config view --flatten   # merge files
```

Two errors tell you which part broke. An `x509: certificate has expired` or `certificate signed by unknown authority` error is a certificate problem in the kubeconfig or the cluster. A `connection refused` or `i/o timeout` error is a network or server problem. Check `kubectl config view --minify` first, because a wrong context sends every command to the wrong cluster.

#### kubectl commands for a console task

These commands cover most console tasks. Each one has a single purpose, so you can build the picture in order.

- `kubectl get <kind> [name] -o wide` lists objects. Add `-n <ns>` for a namespace, `-A` for all namespaces, `-l app=web` for a label filter, `--show-labels` to see labels, and `-w` to watch changes.
- `kubectl describe <kind> <name>` shows the spec, the status, the conditions and the recent events of one object. This is the first command to run on a broken object.
- `kubectl logs <pod> [-c container] [--previous] [-f]` shows container output. `--previous` shows the last crash, which is often the cause of a restart loop.
- `kubectl exec -it <pod> -- sh` runs a command inside a running container. Use it to read files or test DNS from inside the pod.
- `kubectl get events -n <ns> --sort-by=.lastTimestamp` lists recent events in time order. Events expire after about an hour, so read them soon.
- `kubectl top nodes` and `kubectl top pods -A` show CPU and memory use. They need metrics-server.
- `kubectl explain pod.spec.containers --recursive` shows the fields of an object type, from the API schema.
- `kubectl api-resources` lists every resource type, its short name and whether it is namespaced.
- `kubectl auth can-i create pods -n shop` checks one permission. `kubectl auth can-i --list -n shop` lists all of them. `kubectl auth whoami` shows the user the API server sees.
- `kubectl debug node/<node> -it --image=busybox` starts a debug pod on a node, with the host file system under `/host`. `kubectl debug -it pod/<pod> --image=busybox --target=<container>` attaches a debug container to a running pod, so you can inspect it without restarting it.

Each command gives you a different layer of the same story. `get` shows state, `describe` shows the reasons, `logs` shows what the program said, `events` shows what the cluster did, and `debug` gives you a shell where the problem is.

### 2. The request pipeline

![API server request pipeline](/img/tr/k8s-01/03-request-pipeline.jpg)

*Figure 5.5.1. The API server request pipeline and the error each stage returns.*

A request can be rejected at several points. Knowing the order tells you where to look when a call fails.

1. **Authentication** decides who is calling and produces a user, groups and extras. The options are client certificates (kubeadm admin, kubelet, controller-manager), ServiceAccount tokens (projected, audience-bound, short-lived JWTs verified with the SA signing key), OIDC id tokens, webhook token review and authenticating proxy headers. An anonymous request becomes `system:anonymous` unless that is disabled.
2. **Authorisation** decides whether the call is allowed. RBAC is the default (role-based access control, where roles grant verbs on resources). The Node authorizer lets a kubelet read only the objects related to pods bound to its node, and webhooks add further rules. Check with `kubectl auth can-i` and `kubectl auth whoami`. A request can pass authentication and still fail authorisation (403).
3. **API Priority and Fairness** sorts each request into a priority level and flow, applies concurrency limits and queues waiters. It sits before admission on purpose: when the server is busy, it is cheaper to turn a request away than to run webhooks first.
4. **Mutating admission** may change the object. The built-ins are `ServiceAccount`, `DefaultStorageClass`, `LimitRanger`, `DefaultTolerationSeconds` and `MutatingAdmissionWebhook`. Webhooks add sidecar injectors (Istio), policy mutators (Kyverno) and GPU mutators. Plugins run in order and may be re-invoked (reinvocation policy) when a later mutation changes what an earlier one saw.
5. **Schema validation** checks the object against OpenAPI: types and required fields. For CRDs, unknown fields are rejected or silently pruned depending on `preserveUnknownFields` and the structural schema, so a misspelled field can vanish. Field validation `Strict` rejects, `Warn` accepts with a warning, and `Ignore` accepts quietly.
6. **Validating admission** checks without changing anything: `ResourceQuota`, `PodSecurity`, `NodeRestriction`, and webhooks (OPA Gatekeeper, Kyverno). `ValidatingAdmissionPolicy` runs CEL in-process with no webhook latency.
7. **Persistence** writes to etcd in one transaction, conditional on `resourceVersion` for updates. Secrets can be encrypted at rest here (`EncryptionConfiguration` with AES-CBC or AES-GCM, or KMS v2 envelope encryption).
8. **Response:** the etcd revision becomes the object's `resourceVersion`, and the watch cache pushes the change to every watcher.

### 3. etcd internals

![etcd](/img/tr/k8s-01/04-etcd.jpg)

*Figure 5.5.2. etcd quorum, size limits and health commands.*

#### etcd health, members and the database size

Before you touch etcd, check its health. The commands below run on a control-plane node, and the certificate flags point at the etcd certificates that kubeadm creates.

```bash
export ETCDCTL_API=3
ETCD_FLAGS="--endpoints=https://127.0.0.1:2379 --cacert=/etc/kubernetes/pki/etcd/ca.crt --cert=/etc/kubernetes/pki/etcd/server.crt --key=/etc/kubernetes/pki/etcd/server.key"
etcdctl $ETCD_FLAGS endpoint health                     # is this member up and answering?
etcdctl $ETCD_FLAGS endpoint status -w table            # leader, Raft term, DB size, errors
etcdctl $ETCD_FLAGS member list -w table                # who is in the cluster
etcdctl $ETCD_FLAGS alarm list                          # NOSPACE or CORRUPT alarms
```

Read the `endpoint status` table with care. One member shows `IS LEADER: true`. All members should share the same `RAFT TERM`, and the `RAFT INDEX` of followers should be close to the leader's. A rising term means elections are happening. A large gap in `RAFT INDEX` means a follower is behind.

The database size is the number to watch. The `DB SIZE` column shows the file on disk, and the quota (`--quota-backend-bytes`) is the limit. When the file reaches the quota, etcd raises a `NOSPACE` alarm and rejects writes. Compaction and defragmentation, both covered in the checkpoint questions and in the etcd troubleshooting case, are the two tools that bring the size down.

#### Backup and restore with etcdctl snapshot

A snapshot is a copy of the whole etcd database at one point in time. It is the only full backup of the cluster state. A backup you have never restored is a guess, so test the restore on a spare machine.

```bash
# Take a snapshot from a healthy member, with the same certificate flags
etcdctl $ETCD_FLAGS snapshot save /var/backups/etcd/etcd-$(date +%F-%H%M).db

# Check the file: hash, revision, total keys and size
etcdutl snapshot status /var/backups/etcd/etcd-2026-12-13-0200.db -w table

# Restore into a NEW data directory, on a stopped member, with its own cluster settings
etcdutl snapshot restore /var/backups/etcd/etcd-2026-12-13-0200.db \
  --data-dir /var/lib/etcd-restored \
  --name cp1 \
  --initial-cluster cp1=https://10.0.0.11:2380 \
  --initial-advertise-peer-urls https://10.0.0.11:2380
```

Three points matter in an interview and in a real incident. First, `snapshot save` is a read: it does not change the cluster. Second, restoring rewinds the whole cluster to the snapshot time, so everything created after it is lost (see the restore consequences in the checkpoint questions). Third, the restore writes a new data directory. You then point the static pod's `--data-dir` at it, or move the old directory aside, and restart the member. Use `etcdutl` for the restore, because `etcdctl snapshot restore` is deprecated in newer etcd releases.

Take snapshots on a schedule, copy them off the control-plane node, and keep several generations. A snapshot on the same disk as the failed member is not a backup.

### 4. Common mistakes

Most of these work on a small cluster and fail only when load grows.

- Treating `resourceVersion` as a number to compare; polling with `kubectl get` loops instead of watching; unfiltered cluster-wide lists.
- Webhooks with `failurePolicy: Fail` and no namespace exclusions, a single replica, or slow endpoints.
- etcd on shared or network disks; no monitoring of fsync latency and DB size; never defragmenting; no backups, or untested ones.
- An even number of etcd members; adding a member before removing a dead one; etcd across high-latency links.
- Large blobs or state in ConfigMaps, CRs or annotations; writing status too often; unbounded Events.
- `kubectl delete --force` on StatefulSet pods or pods with RWO volumes; removing finalizers without checking why they exist.
- Ignoring API deprecations until an upgrade breaks controllers.
- A publicly exposed API server; anonymous auth on; unencrypted Secrets in etcd.
- The client-go default QPS (5/10) on custom controllers that handle thousands of objects.

### How it fails

In simple words, these are the API server and etcd failures that come up most often. Each item gives the symptom, the cause and the first check.

1. **Writes fail with `mvcc: database space exceeded`.** The etcd quota is full and etcd has raised the `NOSPACE` alarm. Check `etcdctl alarm list` and the DB size. Compact, defragment and disarm (see the etcd case).
2. **Leader elections happen every few minutes.** The etcd disk is slow, or the network between members is slow. Check `etcd_disk_wal_fsync_duration_seconds` and the leader change counter.
3. **`kubectl` is slow only for list commands.** A client is doing large unfiltered LISTs. Check `apiserver_request_total` by user agent, then paginate or filter that client.
4. **HTTP 429 from the API server.** A priority level has run out of concurrency. Check the rejected-requests counter and the flow that sends most of the traffic.
5. **Every pod creation fails with a webhook timeout.** A validating or mutating webhook is down or slow, and its `failurePolicy` is `Fail`. Check the webhook's pods and its configuration, and cover its namespace in the selector.
6. **A controller logs `410 Gone` again and again.** Its watch fell behind the compaction window and it does not relist cleanly. Check the informer setup and the watch bookmarks.
7. **A write returns 409 Conflict over and over.** Two actors keep writing the same object, or a controller works from a stale cache. Check `managedFields` to see who owns each field.
8. **An Event storm fills etcd.** A crash loop or a flapping probe writes events without end. Fix the root cause first, then look at the events etcd and the rate limits.
9. **A restore brings back deleted objects, and new ones vanish.** The restored snapshot is older than the current state. Expect a rewind of everything since the snapshot.

### Checkpoint questions (8)

<details>
<summary>1. How can a misconfigured admission webhook take down a cluster, and what five safeguards prevent it?</summary>

A webhook with `failurePolicy: Fail` that matches all namespaces and Pods: if its own Pods crash or become unreachable during a node roll, the API server rejects every Pod creation, including the webhook's replacements, `kube-system` DaemonSets and `coredns`. Total deadlock. Safeguards:

1. Exclude `kube-system` and the webhook's namespace via `namespaceSelector` (`matchExpressions: [{key: kubernetes.io/metadata.name, operator: NotIn, values: [kube-system, webhook-ns]}]`).
2. Short `timeoutSeconds` (2-5 s, not the 10 s default).
3. 2 or more replicas across zones, with a `PodDisruptionBudget` and `system-cluster-critical` priority.
4. Prefer in-process `ValidatingAdmissionPolicy` (CEL) and `MutatingAdmissionPolicy` when no external call is needed: no network latency, no webhook Pod dependency.
5. `failurePolicy: Ignore` for non-critical mutations.
</details>

<details>
<summary>2. Compare `metadata.resourceVersion`, `metadata.generation` and `status.observedGeneration`.</summary>

- `resourceVersion`: opaque string backed by etcd's MVCC `mod_revision`; changes on every write (metadata, spec or status); drives optimistic concurrency (409) and watch resumption.
- `generation`: integer that increments only when `.spec` changes, never for `.status` or labels/annotations.
- `status.observedGeneration`: written by the controller, the `generation` it last reconciled. Equal to `generation` means the status reflects the latest spec.
</details>

<details>
<summary>3. What is the difference between etcd compaction and defragmentation, and why do you need both?</summary>

- **Compaction** (`etcdctl compact <rev>`, run automatically about every 5 minutes by the API server) marks old MVCC revisions dead so `bbolt` pages can be reused. It does NOT shrink `/var/lib/etcd/member/snap/db` on disk.
- **Defragmentation** (`etcdctl defrag`) rewrites the DB file without free holes, shrinking it. It briefly blocks reads and writes on that member, so run one member at a time: followers first, then transfer leadership and defrag the old leader.
</details>

<details>
<summary>4. What happens when `etcd` hits `--quota-backend-bytes` (default 2 GiB, max recommended 8 GiB), and how do you recover?</summary>

A cluster-wide `NOSPACE` alarm is raised and etcd goes read-only: every `PUT`, `POST`, `DELETE` fails with `mvcc: database space exceeded`. Recover:

1. Get the revision: `rev=$(etcdctl endpoint status -w json | jq '.[0].Status.header.revision')`.
2. Compact: `etcdctl compact $rev`.
3. Defragment every member: `etcdctl defrag --cluster` (or one by one).
4. Disarm: `etcdctl alarm disarm`.
</details>

<details>
<summary>5. Why must you ALWAYS remove a dead etcd member BEFORE adding its replacement in a 3-node cluster?</summary>

`cp3` dies; 2 of 3 are alive, quorum 2, cluster up. Running `etcdctl member add cp4` first (without `--learner`) makes it a 4-member cluster needing quorum 3, with only 2 alive (`cp4` not started): immediate quorum loss.

Instead run `etcdctl member remove <cp3-id>` first (2 of 2 alive), then add `cp4`, or add it as a non-voting `--learner` and promote it once caught up.
</details>

<details>
<summary>6. How do you encrypt `Secret`s at rest in `etcd`, and verify it works?</summary>

By default Secrets are stored unencrypted (protobuf/base64). Pass `--encryption-provider-config=/etc/kubernetes/enc/enc.yaml` to the API server. The `EncryptionConfiguration` lists a `kms` (v2), `aesgcm` or `aescbc` provider before the `identity: {}` fallback, and new Secrets are encrypted before leaving the API server.

- **Verify:** `etcdctl get /registry/secrets/default/my-secret`; the raw value should start with `k8s:enc:kms:v2:` or `k8s:enc:aesgcm:v1:`, not plaintext.
- **Encrypt existing Secrets:** `kubectl get secrets --all-namespaces -o json | kubectl replace -f -`.
</details>

<details>
<summary>7. What happens to cluster state and running workloads when you restore `etcd` from a snapshot taken 2 hours ago?</summary>

`etcdutl snapshot restore` rewinds desired state to 2 hours ago.

- Anything created since (Pods, Jobs, Deployments, PVCs, Secrets) disappears from etcd; reconnecting kubelets find local pods the server does not know and terminate them.
- Anything deleted since reappears, and controllers and kubelets recreate it.
- Cloud resources provisioned since (LoadBalancers, disks) become orphaned in the cloud account.
</details>

<details>
<summary>8. `kubectl get pods -A` takes 15 s and `kube-apiserver` memory spikes to 32 GB. How do you diagnose and fix it?</summary>

1. Check `apiserver_request_duration_seconds` and `apiserver_response_sizes` by verb and resource. The usual cause is a rogue client (monitoring script, dashboard, badly written controller) sending unpaginated, unfiltered `LIST`s on `pods`, `events` or large CRDs in a tight loop without an Informer cache.
2. Identify it by `User-Agent` and IP: `sum by (client, verb, resource) (rate(apiserver_request_total[5m]))`, or the audit log.
3. Mitigate: restrict the ServiceAccount with APF (FlowSchema to a low-concurrency level) or RBAC. Refactor the client to SharedInformers, `PartialObjectMetadata`, field selectors and `limit=500` pagination. On recent versions enable **WatchList (streaming lists)**.
</details>

## 5.6 Controllers and the reconcile loop: how Kubernetes thinks

### Basics before you start

In simple words, a controller is a small program that watches one kind of object and keeps the real world close to what the object says. The loop it runs is called reconciliation. A few words come up again and again in this part.

- **Desired state.** What you asked for, written in the object's `spec`, such as "three replicas."
- **Observed state.** What is really there, reported in the object's `status` or found by looking at the cluster, such as "two pods are running."
- **Reconcile.** One pass of the loop. The controller compares the two states, makes a small change to close the gap, and stops. It runs again when something changes or after a delay.
- **Informer and cache.** A helper that keeps a local copy of the objects a controller cares about. The controller reads the copy, which is fast, and only writes to the API server.
- **Lease.** A small object that one instance uses to say "I am the leader right now." If the leader stops renewing it, another instance takes over.
- **Owner and finalizer.** An owner is the object that created a child, such as a ReplicaSet for a pod. A finalizer is a note on an object that blocks its deletion until a cleanup step is done.

A small example: you delete one pod that belongs to a Deployment, and within seconds a new pod appears. The ReplicaSet controller saw that the count was one short, so it made one more.

### 1. The controller pattern

![Reconcile loop](/img/tr/k8s-01/05-reconcile-loop.jpg)

*Figure 5.6.1. The controller reconcile loop.*

You delete a pod that belongs to a Deployment and a replacement appears. Nobody typed a command. That is the controller pattern.

> A controller watches the state of the cluster and makes or requests changes where needed. Each controller tries to move the current cluster state closer to the desired state.

Think of a thermostat. The desired temperature is the `spec`, the sensor reading is the `status`, and the loop acts on the gap, not on a button press. Five properties make the pattern robust:

1. **Declarative input.** You say "three replicas", and the controllers decide how, for as long as the object exists, including cases you did not think of.
2. **Level-triggered logic.** Reconcile takes the current world and the spec, computes the difference and acts. It never depends on having seen every event, so missed, restarted or duplicated events are harmless. A level is a state ("pod count is wrong"); an edge is a moment of change ("a pod just died"). A level-based controller catches up after any outage.
3. **Idempotence and convergence.** Acting twice gives the same result, and repeated reconciliation converges or reports why it cannot. Retries are safe.
4. **Single responsibility, loose coupling.** Each controller owns one concern and talks to the others only through the API (child objects and status). Deployment creates a ReplicaSet, which creates Pods; the scheduler binds them and the kubelet runs them.
5. **Self-healing and drift correction.** Manual changes to controller-owned objects are reverted. Delete a ReplicaSet's pod and a new one appears; edit a Deployment-managed pod template and the Deployment overwrites it.

In slow motion: a worker pod is killed at 2 a.m. The informer sees the Pod delete event, the handler looks up the owner (the ReplicaSet) and puts its key on the work queue. A worker calls `Reconcile`, which reads the ReplicaSet from the cache, counts matching pods, sees one fewer than the spec asks for, creates one Pod and returns nil. Nobody remembered "the pod died"; the loop only compared the spec with what it could see.

Reconcile is deliberately small. Given an object key, it returns nil, returns an error (retry with backoff) or requests a requeue after a delay. It re-reads the object, computes the desired children, compares them with the observed children and makes minimal changes. When a controller undoes your manual change, edit the object that owns it. The controller is doing what its spec says.

### 2. Common mistakes

Most of these come from a controller remembering things instead of recomputing them, or from a human editing the wrong object.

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

### How it fails

In simple words, these are the controller failures that show up most often. Each item gives the symptom, the cause and the first check.

1. **A Deployment changes replicas but no pods appear.** The controller-manager is not the leader, or it is down. Check the `kube-controller-manager` lease and its logs.
2. **A new object never gets its children.** The controller cannot list or write because RBAC denies it, or a webhook rejects the children. Check the controller log for `forbidden` and the webhook configuration.
3. **A pod is recreated as soon as you delete it.** This is correct behaviour. The owning ReplicaSet or DaemonSet makes a new one. Change the owner's template, not the pod.
4. **Two controllers keep changing the same field.** Each one wins for a moment, and the object flaps. Check `managedFields` and remove the field from one manifest.
5. **Controller CPU stays high while nothing changes.** A reconcile loop writes the object on every pass, which fires a new event each time. Check the write rate in the audit log and the `resourceVersion` churn.
6. **The work queue grows without end.** Workers are too few, or each reconcile calls an external API that is slow. Check `workqueue_depth` and the reconcile duration.
7. **A namespace is stuck in Terminating.** A finalizer has no working controller, or an aggregated API is unavailable. Check `status.conditions` on the namespace and `kubectl get apiservices`.
8. **Pods stay Terminating on a dead node.** The controller waits for the kubelet to confirm the stop. Wait for the node to return, or fence it and use the out-of-service taint.
9. **Replica count keeps changing after an HPA was added.** The GitOps manifest still sets `replicas`. Remove the field from the manifest.
10. **Leader failover takes too long.** The lease durations are very long, or the old leader keeps working after it lost the lease. Check the lease settings and the leader's log.

### Console troubleshooting practice

The four cases below use the commands and ideas from the whole chapter. Read each output, and decide what the next command should be. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, then get evidence, then fix the smallest thing you can, and finally check that the symptom is gone.

#### Case 1: kubectl cannot connect to the cluster

Situation: an on-call engineer runs `kubectl get nodes` and gets `The connection to the server 10.0.0.10:6443 was refused - did you specify the right host or port?`. Other people on the team say the same. The workloads still run, but no one can change anything.

What you check first:

1. `kubectl config current-context` and `kubectl config view --minify`, to confirm which cluster and server address the kubeconfig uses.
2. `nc -zv -w 3 10.0.0.10 6443` from your laptop, to see whether anything listens on the port.
3. `curl -k --connect-timeout 5 https://10.0.0.10:6443/livez?verbose`, from a host that can reach the API.
4. On a control-plane node, `sudo crictl ps -a | grep kube-apiserver`, to see whether the API server container is running, exited or crash-looping.
5. `sudo crictl logs <container-id> | tail -30`, and `sudo journalctl -u kubelet --since "15 min ago" | tail -30`, to read why it stopped.

What the output tells you: a `connection refused` from the address in the kubeconfig, with no listener on 6443, means the API server process is not running on that address. A `crictl` line with `Exited` and a log line about an unknown flag or a missing file means the manifest is broken. A `context deadline` or `i/o timeout` instead means the path is blocked, so check the load balancer and the firewall. A correct context with an old server address means the kubeconfig was copied from a cluster that was rebuilt.

The fix: if the manifest was moved out of `/etc/kubernetes/manifests/`, move it back. If a flag is wrong, correct the line in `kube-apiserver.yaml` and let the kubelet restart the pod. If the load balancer is down, restore it or point the kubeconfig at a healthy control-plane node. If the context is wrong, switch with `kubectl config use-context`. Then run `kubectl get nodes` again and check `/readyz?verbose`.

#### Case 2: etcd is unhealthy, or its disk is full

Situation: writes fail with `mvcc: database space exceeded`, or with `etcdserver: request timed out`. Reads are slow. Pods do not change state, and new deployments hang.

What you check first:

1. `etcdctl $ETCD_FLAGS endpoint health` and `etcdctl $ETCD_FLAGS endpoint status -w table`, using the certificate flags from the etcd section.
2. `etcdctl $ETCD_FLAGS alarm list`, to see whether the `NOSPACE` alarm is set.
3. `df -h /var/lib/etcd` and `du -sh /var/lib/etcd/member/snap/db`, to see the disk and the database file.
4. `etcdctl $ETCD_FLAGS endpoint status -w json | jq '.[0].Status.header.revision'`, to get the current revision.
5. `sudo crictl logs <etcd-container-id> | grep -i -E 'slow|took too long|fsync' | tail -20`, to look for slow disk warnings.

What the output tells you: `NOSPACE` in the alarm list, with a DB size at the quota, means the keyspace is full of old revisions. A disk at 100 percent, with the DB file small, means something else filled the disk, such as logs or old snapshots, and etcd cannot write its WAL. Slow fsync warnings with a healthy disk size point to a slow or shared disk, not to the data.

The fix: first free disk space if the disk is full, because etcd needs room to write. Take a snapshot before any destructive step. Then compact to the current revision, defragment one member at a time (followers first, the leader last), and disarm the alarm. Find the source of the churn, often a crash loop writing events. Raise the quota only as far as the 8 GiB suggestion. For slow fsync, move etcd to a local SSD or NVMe. Afterwards, confirm with `alarm list` that it is empty and with `endpoint health` that every member answers.

#### Case 3: scheduler or controller-manager is down, so pods stay Pending

Situation: a team deploys a new service. The pods show `Pending`, and `kubectl describe pod` shows no events at all. A second team says their Deployment never created its pods after an upgrade.

What you check first:

1. `kubectl get pods -n kube-system -l component=kube-scheduler` and `-l component=kube-controller-manager`, to see whether the static pods are running.
2. `kubectl get lease -n kube-system kube-scheduler -o yaml` and the same for `kube-controller-manager`, to read `holderIdentity` and `renewTime`.
3. `kubectl describe pod <pending-pod> -n <ns>`, to check for events, such as `0/3 nodes are available` with a reason.
4. On the control-plane node, `sudo crictl ps -a | grep -E 'kube-scheduler|kube-controller-manager'` and `sudo crictl logs <id> | tail -20`.
5. `sudo ls -l /etc/kubernetes/manifests/ /etc/kubernetes/scheduler.conf`, to see whether the manifest and the kubeconfig are present.

What the output tells you: a lease whose `renewTime` is minutes old means no leader is running, so nothing is scheduled. A container in `Exited` or `CrashLoopBackOff` with a log line about a missing file or a bad certificate points at its configuration. A pod that is Pending with an event such as `Insufficient nvidia.com/gpu` is not an outage. The scheduler is working and the cluster has no room, so the fix is capacity or quota, not a restart. Running pods are not affected by a scheduler outage.

The fix: if the manifest is missing or was moved, put it back. If the kubeconfig is wrong or expired, restore it from a healthy control-plane node and rerun the test. If the logs show a bad flag, fix it in the manifest. If the scheduler is healthy, check the node capacity with `kubectl describe nodes` and the quota. Then watch the lease with `kubectl get lease -n kube-system kube-scheduler -w` and confirm that `renewTime` moves forward and the Pending pod is bound.

#### Case 4: certificates have expired on a kubeadm cluster

Situation: a cluster that was built a year ago stops working on a Monday. `kubectl` reports `x509: certificate has expired or is not yet valid`. Node kubelets log TLS errors, and some nodes turn NotReady.

What you check first:

1. `sudo kubeadm certs check-expiration`, on a control-plane node, to list each certificate and its expiry date.
2. `sudo openssl x509 -in /etc/kubernetes/pki/apiserver.crt -noout -enddate -subject`, to read one certificate directly.
3. `date` and `timedatectl`, to rule out a wrong clock. A certificate that is "not yet valid" points at the clock, not at expiry.
4. `sudo journalctl -u kubelet --since "1 hour ago" | grep -i certificate | tail -20`, to see which client certificate the kubelet rejects.
5. `ls -l /etc/kubernetes/pki/ /etc/kubernetes/*.conf`, to see whether the kubeconfig files were written at the same time as the certificates.

What the output tells you: `check-expiration` lists `EXPIRED` for the API server or etcd certificates, so the cluster cannot authenticate its own components. An `enddate` in the past confirms it. A kubelet log line about an expired client certificate means the node has lost its identity. If only the kubeconfig for your user fails, but the control plane still runs, your own admin kubeconfig is the one that expired.

The fix: take a backup of `/etc/kubernetes` first. On each control-plane node, one at a time, run `sudo kubeadm certs renew all`. Regenerate the kubeconfig for the admin user (`sudo kubeadm kubeconfig user --client-name=admin` on newer kubeadm, or copy the new `/etc/kubernetes/admin.conf` to `~/.kube/config`). Restart the control-plane static pods by moving their manifests out of `/etc/kubernetes/manifests/`, waiting for the pods to stop, and moving them back. For nodes that show TLS errors, check that the kubelet client certificate rotated. Then run `kubectl get nodes` and `kubeadm certs check-expiration` again. Put the expiry date in your calendar and alert 30 days before it next time.

### Checkpoint questions (8)

<details>
<summary>1. Why does Kubernetes separate `Deployment` and `ReplicaSet` instead of having `Deployment` manage Pods directly?</summary>

Each does one job. A `ReplicaSet` keeps N identical Pods running for one immutable pod-template hash (`kuard-2738859366`). A `Deployment` orchestrates the change between versions across several ReplicaSets: scale the new one (`v2`) up while the old (`v1`) scales down, per `maxSurge` and `maxUnavailable`, and track `revisionHistoryLimit` so `kubectl rollout undo` is an instant rollback.
</details>

<details>
<summary>2. How do you quarantine a misbehaving Pod for live debugging without its ReplicaSet killing it or leaving the service under-replicated?</summary>

Remove or change the label the ReplicaSet selects on:

```bash
kubectl label pod web-xxxx app-
```

On its next pass the ReplicaSet sees `web-xxxx` no longer matches `app=web`, removes the ownerReference (orphaning it, so it keeps running untouched) and creates a new healthy Pod, keeping full capacity. Then `kubectl exec`, `nsenter` or `nvidia-smi` into the orphan.
</details>

<details>
<summary>3. When a ReplicaSet scales down (5 to 3), how does it choose which 2 Pods to delete first?</summary>

It sorts and deletes the least valuable or most problematic pods first:
1. Unscheduled (`Pending`, `spec.nodeName == ""`) before scheduled.
2. Annotation `controller.kubernetes.io/pod-deletion-cost`: lowest integer first.
3. Pods on nodes with more replicas of this ReplicaSet (keeps survivors spread).
4. Not-Ready before Ready.
5. Pods Ready for the shortest time (newest, or higher restart counts) go last.
</details>

<details>
<summary>4. How does a `StatefulSet` differ from a `Deployment` in naming, network identity, storage and scaling order?</summary>

- Stable ordinal names `<name>-0` to `<name>-(N-1)` and deterministic hostnames.
- A headless Service (`clusterIP: None`) gives each pod a stable DNS name `<pod-name>.<service-name>.<ns>.svc.cluster.local`.
- `volumeClaimTemplates` create a dedicated PVC (`data-<name>-0`) per ordinal that stays bound across restarts and rescheduling.
- `OrderedReady` scales up `0, 1, 2` waiting for Ready, scales down in reverse and rolls updates in reverse. `partition: K` makes only ordinals K and above update.
</details>

<details>
<summary>5. Why does a StatefulSet refuse to replace a Pod on a dead node while it is `Terminating`, and how does the `out-of-service` taint solve it?</summary>

A StatefulSet guarantees at most one Pod per ordinal, preventing two writers corrupting one volume (split-brain). So it will not create a replacement `web-0` until the old node's kubelet confirms the old container stopped; if the node crashed, `web-0` stays `Terminating` indefinitely.

Once an admin or fencing automation confirms the host is powered off (IPMI/Redfish or cloud API), the taint `node.kubernetes.io/out-of-service=nodeshutdown:NoExecute` tells the control plane the node is fenced. It force-completes pod termination and detaches volumes, so the StatefulSet and multi-node GPU jobs reschedule cleanly.
</details>

<details>
<summary>6. Why does a Namespace get stuck `Terminating`, and how do you diagnose and resolve it safely?</summary>

The namespace controller must delete every resource inside before removing the `kubernetes` finalizer from `spec.finalizers`. Two causes:
1. A resource with an unfulfilled finalizer (a CRD instance whose operator was uninstalled, a still-mounted PVC). Find it:
   `kubectl api-resources --verbs=list --namespaced -o name | xargs -n 1 kubectl get --show-kind --ignore-not-found -n <ns>`
2. An unavailable `APIService` (a broken `metrics-server` or custom adapter) blocks the controller from listing that API group. If `kubectl get apiservices` shows `AVAILABLE = False`, fix or delete it and the namespace finishes deleting. `kubectl get ns <ns> -o json | jq .status.conditions` shows the exact blocker.
</details>

<details>
<summary>7. Which Prometheus metrics show a controller is falling behind?</summary>

1. `workqueue_depth{name="<controller>"}`: keys waiting; should return to `0` after bursts, and a climbing depth means workers cannot keep up.
2. `workqueue_queue_duration_seconds_bucket`: how long keys wait before a worker pops them.
3. `workqueue_work_duration_seconds_bucket` (`controller_runtime_reconcile_time_seconds`): how long each `Reconcile` takes.
4. `workqueue_retries_total` (`controller_runtime_reconcile_errors_total`): rate of failed reconciles triggering backoff requeues.
</details>

<details>
<summary>8. Why does `kubectl edit pod` or `kubectl delete pod` rarely fix a config bug on a Deployment- or DaemonSet-managed workload?</summary>

The Pod is owned by a ReplicaSet or DaemonSet controller via `ownerReferences`. Deleting it just makes the controller create an identical Pod from the unchanged `spec.template`, usually within milliseconds. Modify the top-level owner's `spec.template` (Deployment, StatefulSet, DaemonSet or Job YAML in Git) and let the controller roll out the fix.
</details>
