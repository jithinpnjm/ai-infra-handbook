---
id: "tr-k8s-05"
title: "Scheduling and autoscaling"
sidebar_label: "5. Scheduling and autoscaling"
sidebar_position: 5
description: "How the scheduler places pods, affinity, taints, priority and disruption budgets, HPA, KEDA and cluster autoscaling, with console troubleshooting cases."
---

# Scheduling and autoscaling

Pods wait in the cluster until a node can run them, and the number of pods changes with load. This chapter covers both sides. The scheduler decides where a pod runs. The autoscalers decide how many pods and nodes exist. A pod that stays Pending usually breaks one of the placement rules in the first part. A service that does not grow under load usually has a problem with one of the signals in the autoscaling part. Each part starts with plain definitions, then the theory.

## 5.18 Scheduling in depth: kube-scheduler, affinity, taints, priority and preemption

### Basics before you start

In simple words, the scheduler is the part of Kubernetes that picks a node for each new pod. A node is a machine, real or virtual, that runs pods. A pod with no node yet is Pending. Pending is not a crash. It means the cluster has not found a home for the pod yet.

A few terms come up in this part.

- **Node.** A machine in the cluster. It reports how much it can give to pods, called allocatable.
- **Request.** The amount of CPU, memory or GPU that a container reserves. The scheduler uses requests to decide where a pod fits.
- **Limit.** The most a container may use while it runs.
- **Label.** A key-value tag on an object, such as `zone=a`. Selectors and affinity rules read labels.
- **Taint.** A mark on a node that keeps pods away unless they carry a matching toleration.
- **Priority.** A number that says which pod matters more when room is short.
- **Event.** A short message that the cluster records about an object, such as why a pod is Pending.

A tiny example: a pod asks for one GPU, and every GPU in the cluster is already in use. The scheduler leaves the pod Pending and writes an event that says `Insufficient nvidia.com/gpu`. The pod waits until a GPU frees up.

### 1. The scheduler's job and model

![How the scheduler places a pod](/img/tr/k8s-05/01-scheduler.jpg)

*Figure 5.18.1. Queue, filter, score, reserve, bind, and how to read FailedScheduling events.*

#### Basics before you start

In simple words, the scheduler looks at each new pod and picks one node for it. It works in steps. Filter removes the nodes that cannot run the pod. Score ranks the nodes that are left. Bind writes the choice into the cluster.

A tiny example: a pod needs 2 CPUs. Node A has only 1 free CPU, so Filter removes it. Nodes B and C have room, so Score ranks them. Bind writes the winner into the pod's record.

#### How the scheduler decides

The scheduler finds a node for every pod with no `spec.nodeName`, then writes that choice back as a binding. It reasons over the API server's view: each Node's `allocatable` resources, the requests of pods already placed, labels, taints, volumes and policies. It does **not** see actual utilisation unless a plugin adds that view. It works from paperwork (requests and labels), not from the floor (real GPU usage). Its view of network proximity stops at what labels say, and its view of GPU health stops at what device plugins, labels and taints expose.

It works on **one pod at a time**, against a snapshot of the cluster. It has no notion of a job made of many pods unless a plugin supplies one. Follow one pod that asks for one GPU. The queue hands it over. Filter rejects every node with no free GPU. Score ranks the rest. Reserve records the choice. Bind writes it to the API server. The stages are:

- **Queue.** Sorted by `QueueSort` (priority first, arrival time second). A pod that fails goes to the unschedulable pool, together with the plugins that rejected it. It is retried when an event those plugins care about happens (a node is added or changed, a pod is deleted, a PVC is bound), or after `podMaxInUnschedulablePodsDuration` (5 min). Backoff grows to a maximum of 10 s by default.
- **Filter** removes nodes that cannot run the pod. The filter plugins include `NodeResourcesFit` (requests vs allocatable minus assigned), `NodePorts`, `NodeAffinity`/`NodeSelector`, `TaintToleration`, `InterPodAffinity` (hard rules), `PodTopologySpread` (hard constraints), the volume plugins (`VolumeBinding`, `VolumeZone`, `VolumeRestrictions`, `NodeVolumeLimits`), `NodeUnschedulable` (cordoned nodes), `NodeName`, `DynamicResources` (DRA), and custom plugins. In big clusters only a fraction of nodes may be examined (`percentageOfNodesToScore`).
- **PostFilter** runs when no node passes. Its default plugin, `DefaultPreemption`, tries to free room by evicting lower-priority pods (a higher-priority pending pod can push out a lower-priority one).
- **Score** ranks feasible nodes 0 to 100 with weights. The scoring plugins are `NodeResourcesFit` (`LeastAllocated` by default, `MostAllocated` for bin-packing, `RequestedToCapacityRatio` for custom curves), `NodeResourcesBalancedAllocation`, `ImageLocality`, `InterPodAffinity` and `NodeAffinity` (preferred rules), `TaintToleration` (fewer intolerable `PreferNoSchedule` taints), `PodTopologySpread` (soft rules), and `VolumeBinding`. The highest total wins, and ties are broken randomly.
- **Reserve** records the placement in the scheduler cache, so the next pod sees it. **Permit** can hold the pod waiting. Coscheduling and gang plugins wait here until the whole group can be placed. **Bind** writes the Binding asynchronously. On failure, `Unreserve` rolls back.

### 2. Resource fit, requests, limits and quotas

![Resource fit: requests, allocatable and quotas](/img/tr/k8s-05/04-resource-fit.jpg)

*Figure 5.18.2. Capacity, allocatable and requests: the scheduler compares requests, not usage; ResourceQuota and LimitRange.*

#### Basics before you start

In simple words, a request is the amount a container reserves, and a limit is the most it may use. The scheduler looks only at requests when it places a pod. The kubelet enforces limits while the pod runs. Allocatable is what a node can give to pods after the system keeps its share.

A tiny example: a node has 64 CPUs allocatable. Its pods request 60 CPUs in total. A new pod that asks for 8 CPUs stays Pending with `Insufficient cpu`, even when the CPUs are idle, because the requests are already spent.

#### Resource fit and accounting

The scheduler does not look at what a pod uses now. It adds up the `requests` of pods already assigned to a node, including ones still starting. It compares that sum with the node's `allocatable` capacity, which is what the node reports as available to pods. Requests are seat reservations: a reserved seat counts against capacity whether or not the passenger has boarded.

Limits are ignored for fit, except when requests default to limits. A BestEffort pod with no requests counts as 0, so it can overload a node. Use `LimitRange` defaults to prevent that.

Extended resources (`nvidia.com/gpu`, `rdma/*`, hugepages) are integers advertised by device plugins in `status.capacity` and `status.allocatable`. They are requested in `limits`, and requests equal limits. GPU counting is by number, not identity: the scheduler knows a node has 8 free GPUs but not which 8. The kubelet device manager picks the specific devices, using `GetPreferredAllocation` hints for NVLink-aware choices. Fractional GPUs exist only through MIG, time-slicing or MPS, which advertise separate names such as `nvidia.com/mig-1g.10gb`, or through DRA.

The effective pod request is the maximum of the largest init container and the sum of the app containers, plus any sidecar contributions and RuntimeClass overhead. Pod overhead, ephemeral storage and per-node PVC attach limits are also filters.

#### Requests vs limits in practice

| Setting | Read by | Effect |
|---|---|---|
| `requests` | Scheduler, and HPA (as a percentage) | Reserves room on a node |
| `limits` | Kubelet and container runtime | Caps use. CPU above the cap is throttled. Memory above the cap ends in `OOMKilled`. |
| QoS class | Kubelet | `Guaranteed` (requests equal limits), `Burstable` (some values set) or `BestEffort` (none set). It sets the eviction order under node pressure. |

Set requests on every container. Set limits with care. A CPU limit that is too low slows a service without any error message, so check throttling before you blame the code.

### 3. Placement constraints

![Taints, tolerations and affinity](/img/tr/k8s-05/03-taints-affinity.jpg)

*Figure 5.18.3. nodeSelector, node affinity, taints and tolerations: a toleration permits, a selector or affinity attracts.*

#### Basics before you start

In simple words, placement constraints are rules that say where a pod may or should go. A node selector is the simplest rule: the node must have these labels. Affinity is a richer rule that can be required or only preferred. A taint keeps pods away from a node, and a toleration lets one pod past that mark. Topology spread asks for pods to be shared out evenly across zones or nodes.

A tiny example: a pod has a node selector for `zone=a`. Only nodes labelled `zone=a` pass Filter. A taint `gpu=present:NoSchedule` on a GPU node keeps out every pod that lacks a toleration for it.

#### nodeSelector and node affinity

`nodeSelector` is a set of equality checks that must all match. Node affinity is more expressive, in a hard and a soft form.

```yaml
spec:
  nodeSelector:
    nvidia.com/gpu.product: NVIDIA-H100-80GB-HBM3        # simple equality (AND of all pairs)
  affinity:
    nodeAffinity:
      requiredDuringSchedulingIgnoredDuringExecution:      # hard rule (filter)
        nodeSelectorTerms:                                  # terms are OR'd
          - matchExpressions:                               # expressions within a term are AND'd
              - { key: topology.kubernetes.io/zone, operator: In, values: [us-central1-a, us-central1-b] }
              - { key: node.kubernetes.io/instance-type, operator: NotIn, values: [a3-edgegpu-8g] }
      preferredDuringSchedulingIgnoredDuringExecution:     # soft rule (score)
        - weight: 80
          preference:
            matchExpressions: [ { key: example.com/nvlink-domain, operator: In, values: [domain-3] } ]
```

Here the node must be in one of two zones and must not be the excluded machine type. Two expressions in one term are AND'd, and a second term would be OR'd. The preferred block excludes nothing. It only adds weight to `domain-3` nodes when ranking.

Operators: `In`, `NotIn`, `Exists`, `DoesNotExist`, `Gt`, `Lt`. `IgnoredDuringExecution` means a running pod is not evicted when node labels change. The rule applies at the door only. Labels come from the kubelet (zone, region, hostname, os, arch, instance-type), cloud providers, NFD (CPU flags, PCI devices), GPU Feature Discovery (`nvidia.com/gpu.product`, `.count`, `.memory`, `nvidia.com/mig.capable`), and your own platform labels (rack, rail, NVLink domain or clique, pool, tenant, lifecycle).

#### Taints and tolerations

A taint is a "staff only" sign on a door, and a toleration is the badge. The badge lets a pod through, but it does not make the pod walk through that door. A node selector or affinity does that. A taint has the form `key=value:effect`, and there are three effects:

- **`NoSchedule`** stops new pods from landing.
- **`PreferNoSchedule`** is a soft preference.
- **`NoExecute`** also evicts running pods that do not tolerate it. `tolerationSeconds` limits how long they may stay.

```bash
kubectl taint nodes gpu-node-1 nvidia.com/gpu=present:NoSchedule
kubectl taint nodes gpu-node-1 nvidia.com/gpu=present:NoSchedule-            # remove
kubectl taint nodes gpu-node-2 maintenance=true:NoExecute
```

```yaml
tolerations:
  - { key: nvidia.com/gpu, operator: Exists, effect: NoSchedule }
  - { key: node.kubernetes.io/unreachable, operator: Exists, effect: NoExecute, tolerationSeconds: 60 }   # faster failover than default 300
```

The second toleration shortens the default 300 s wait to 60 s. That gives faster failover, but a brief network blip can then move a pod that would have recovered. The system adds taints itself: `not-ready`, `unreachable`, `memory-pressure`, `disk-pressure`, `pid-pressure`, `network-unavailable`, `unschedulable` (for a cordoned node), and clouds add `uninitialized`.

Common patterns for taints are:

- **A dedicated GPU pool.** It uses a taint plus a node label. Its workloads need the toleration and also a `nodeSelector` or affinity, because a toleration only permits.
- **A per-tenant pool** (`tenant=a`).
- **A spot pool.** Only checkpointing workloads should tolerate it.
- **Reserved system nodes.**

The `ExtendedResourceToleration` admission plugin adds tolerations automatically for pods that request `nvidia.com/gpu` on nodes tainted by that key.

### 4. Priority, preemption and disruption

![Priority, preemption and PDBs](/img/tr/k8s-05/05-priority-preemption.jpg)

*Figure 5.18.4. PriorityClass, queue order, preemption of lower-priority pods and PodDisruptionBudgets during a drain.*

#### Basics before you start

In simple words, priority says which pods matter most. Preemption means a more important pod removes a less important pod to get room. Disruption means a pod is stopped on purpose, for example during a node drain. A PodDisruptionBudget, or PDB, is a rule that limits how many pods of one app may be stopped on purpose at the same time.

A tiny example: a serving pod has priority 1000000, and a batch pod has priority 1000. When the GPUs are full, the serving pod may evict the batch pod. A PDB on the serving app stops a drain from taking down too many serving pods at once.

#### PodDisruptionBudgets in depth

A **PodDisruptionBudget** protects availability from voluntary disruption, such as drains, the autoscaler and best-effort preemption. You set it with `minAvailable` or `maxUnavailable`, plus `unhealthyPodEvictionPolicy`. The budget counts pods that are Ready. A pod that is not Ready does not help the budget, so a budget can block a drain while a replacement pod is still starting.

```yaml
apiVersion: policy/v1
kind: PodDisruptionBudget
metadata: { name: vllm-pdb, namespace: serving }
spec:
  minAvailable: 3                          # with 4 replicas, one pod may be stopped at a time
  selector: { matchLabels: { app: vllm } }
  unhealthyPodEvictionPolicy: AlwaysAllow  # let a broken pod be evicted even when the budget is spent
```

Run `kubectl get pdb -A` and read the `ALLOWED DISRUPTIONS` column. A value of 0 means that no pod in that group can be stopped on purpose right now. A drain waits and retries until the budget allows another eviction, or until its timeout ends. A single-replica workload with `maxUnavailable: 0` blocks every drain of its node, so prefer Job-level resilience for that case. Do not bypass a budget with a flag such as `--disable-eviction` unless the owner of the workload agrees.

#### Pod disruption and the drain order

A drain evicts pods one at a time through the eviction API, and that API checks the PDB. Daemon set pods are skipped with `--ignore-daemonsets`. Pods that use `emptyDir` need `--delete-emptydir-data`, which is a signal that the data will be lost. The node stays cordoned after a failed drain. Leaving it cordoned is safe, but it leaves capacity out of the pool until someone finishes the job.

A common AI-platform tier set looks like this:

- `system-*` for infrastructure.
- `inference-prod` (high).
- `training-high` and `training-normal`. They do not preempt each other, and quota controls them.
- `interactive-notebook` (medium, time-limited).
- `training-best-effort` or `spot` (low, preemptible, checkpoint often).

Pair these with Kueue preemption policies, covered in the GPU scheduling part below. The queue system, not raw Kubernetes preemption, then settles contention among batch jobs.

### 5. Debugging scheduling

![Pod stuck Pending: debug tree](/img/tr/k8s-05/06-pending-debug.jpg)

*Figure 5.18.5. Decision tree for a Pending pod: read FailedScheduling, then confirm and fix each cause.*

#### Basics before you start

In simple words, a Pending pod is one the scheduler could not place yet. The scheduler writes an event that explains why. Read that event first, before you change anything. Each reason in the event is a count of nodes that failed one check.

A tiny example: an event says `0/20 nodes are available: 8 Insufficient nvidia.com/gpu, 6 node(s) had untolerated taint`. Eight nodes lack free GPUs, and six nodes carry a taint the pod does not tolerate. Together they explain all 14 nodes that failed, and the other six nodes are the ones still in play.

#### Reading a FailedScheduling event

A pod Pending for ten minutes is not always "out of GPUs". The `FailedScheduling` event gives the count of nodes rejected for each reason.

```bash
kubectl get pod p -o wide; kubectl describe pod p | sed -n '/Events/,$p'
# FailedScheduling: 0/20 nodes are available: 8 Insufficient nvidia.com/gpu, 6 node(s) had untolerated taint {nvidia.com/gpu: present}, 6 node(s) didn't match Pod's node affinity/selector. preemption: 0/20 nodes are available: ...
kubectl get nodes -L nvidia.com/gpu.product,topology.kubernetes.io/zone
kubectl describe node n | sed -n '/Allocated resources/,/Events/p'               # requests vs allocatable
kubectl get pods -A -o wide --field-selector spec.nodeName=n                       # what is on the node
kubectl get events -A --field-selector reason=FailedScheduling --sort-by=.lastTimestamp
kubectl logs -n kube-system -l component=kube-scheduler --tail=200                 # -v=4 for filter/score traces
kubectl get --raw /metrics | grep -E '^scheduler_(pending_pods|schedule_attempts_total|preemption)'
kubectl get workloads -A; kubectl describe workload <w> -n ns                       # Kueue admission state & reasons
kubectl get clusterqueue research -o yaml | yq '.status'                            # usage, pending, admitted
kubectl get resourceclaims,resourceslices -A                                         # DRA
kubectl get priorityclass; kubectl get pdb -A
kubectl get --raw "/api/v1/nodes/n/proxy/configz" | jq '.kubeletconfig.topologyManagerPolicy'
```

Read the event in this order. The first number is the total of nodes the scheduler checked. Each reason after it counts the nodes rejected by one check. One node can be counted under more than one reason, so the counts can add up to more than the total. The `preemption:` part says whether evicting pods could have made room. Find the reason that matches the pool the pod targeted, then work through that pool.

#### Symptom table

| Symptom | Likely cause | Fix |
|---|---|---|
| `Insufficient nvidia.com/gpu` but GPUs free | GPUs held by non-listed pods (terminating, other namespaces), device plugin not updated, fragmentation, node cordoned | `describe node` allocated; check plugin; defrag; uncordon |
| `didn't match Pod's node affinity/selector` | Labels missing (GFD not running), typos | Check labels, NFD/GFD DaemonSets |
| `untolerated taint` | Missing toleration | Add toleration / enable ExtendedResourceToleration |
| `didn't satisfy existing pods anti-affinity rules` / `topology spread constraints` | Required rules too strict | Relax to preferred, add capacity/domains, adjust `maxSkew` |
| `volume node affinity conflict` | PV zone differs from schedulable nodes | `WaitForFirstConsumer`, same-zone capacity (see the storage topic) |
| `pod has unbound immediate PersistentVolumeClaims` | PVC pending | Fix storage class/provisioner |
| Pending forever with Kueue | Not admitted: quota, flavor mismatch, wrong queue label, `suspend` | `describe workload`, ClusterQueue status |
| Pods scheduled then `TopologyAffinityError` | Kubelet topology policy rejects | Align policy / NUMA-aware scheduling / DRA |
| Training job partially running | No gang control | Kueue / Volcano / PodGroup |
| Preempted unexpectedly | Higher-priority pod needed room | Review PriorityClasses, `preemptionPolicy`, PDB; use Kueue |
| Hot node, empty neighbours | `LeastAllocated` vs requests not reflecting usage; node affinity pull | Scoring strategy, spread constraints, descheduler, load-aware scoring |
| Scheduling slow at scale | Heavy plugins (inter-pod affinity), API latency, single scheduler throughput | Reduce affinity, tune percentage, check API latency (the API server topic), batch admission |
| DRA claim pending | No matching ResourceSlice/device attributes, driver not running | `get resourceslices`, driver pods, CEL expression |

For a Kueue pod stuck Pending, start with `kubectl describe workload`. Until it says admitted, the pods do not exist yet.

### 6. Common mistakes

#### Basics before you start

In simple words, these are the habits that make scheduling and autoscaling harder to run. Each one looks reasonable on day one. Each one costs a Pending pod, idle GPUs or a surprise bill later. Use the list as a checklist when you review a manifest.

A tiny example: a team sets a `required` anti-affinity rule so that no two replicas share a node. The cluster grows to ten nodes, but the rule only allows eight replicas. Replicas nine and ten stay Pending for good.

- A toleration only permits landing on a tainted node. It does not attract the pod. Dedicated pools fail without node selectors or affinity.
- Required pod anti-affinity at scale is slow and brittle, and `topologyKey` misuse causes wrong spreading.
- Distributed jobs without gang or queue control hold GPUs while they wait, priority inflation makes everything "critical", preempting single pods of multi-pod jobs is harmful, and preemptible work without checkpoints loses progress.
- PDBs that block all evictions, PDBs on single-replica workloads, and `nodeName` or manual hacks that bypass checks.
- Ignoring fragmentation with a spreading policy on GPU pools, and mixing GPU types in one pool without labels or resource names.
- Assuming the scheduler sees GPU utilisation or health, leaving unhealthy GPUs schedulable, and running multiple schedulers or profiles over the same nodes uncoordinated.
- A kubelet topology policy stricter than the scheduler's awareness, which causes pods to be rejected after binding, and misreading `FailedScheduling` counts, which can overlap.
- Setting a ResourceQuota without requests or a LimitRange, so every new pod is rejected at create time.

### How it fails

In simple words, these are the scheduling failures seen most often. Each item gives the symptom, the cause and the first check.

1. **A pod is Pending with `Insufficient nvidia.com/gpu` while Grafana shows idle GPUs.** The scheduler counts requests, not use. Idle notebooks or Terminating pods hold the GPUs. Run `kubectl describe node`, read the allocated section, and then list the pods on that node.
2. **A GPU pod is Pending with `didn't match Pod's node affinity/selector`.** The GPU node is missing the label, usually because GPU Feature Discovery is not running there, or because the value has a typo. Check the labels with `-L`.
3. **A pod lands on a GPU node, and then `kubelet` rejects it with `OutOfnvidia.com/gpu` or `TopologyAffinityError`.** Two schedulers raced, or the kubelet's topology policy is stricter than what the scheduler knows. Check for a second scheduler and the kubelet topology policy.
4. **A training job runs partly and holds GPUs for hours.** The job has no gang control, so some pods started and wait for the rest. Add Kueue or Volcano.
5. **A high-priority pod evicted batch pods, and a training job lost a rank.** Preemption ran against one pod of a multi-pod job. Use `preemptionPolicy: Never` for batch work, or queue-level preemption.
6. **A drain or the autoscaler stops with a PDB error.** The budget allows zero disruptions. Check `kubectl get pdb -A` for `ALLOWED DISRUPTIONS`.
7. **Pods pile onto one node while others sit empty.** Requests do not match real use, or the spread rules are missing. Check the requests and the topology spread constraints.
8. **A pod stays Pending with `volume node affinity conflict`.** The disk sits in a zone with no free GPU. Use `WaitForFirstConsumer`, so the disk is created where the pod runs.

### Checkpoint questions (5)

<details>
<summary>1. Why can `kubectl describe pod` report `0/20 nodes are available: 20 Insufficient nvidia.com/gpu` even when Grafana (`DCGM_FI_DEV_GPU_UTIL`) shows that 12 of those nodes have 0% GPU utilization?</summary>

`kube-scheduler` schedules strictly from `resources.requests` (and `limits` for extended resources) against `Node.status.allocatable`. It never looks at real-time utilization from `DCGM` or `metrics-server`.

Interactive Jupyter notebooks, hung Jobs or un-terminated Pods requesting `nvidia.com/gpu: 8` on those nodes count as 100% allocated even if idle. Other causes: the `nvidia-device-plugin` DaemonSet crashed or marked GPUs unhealthy so `allocatable["nvidia.com/gpu"]` dropped to 0, or fragmentation left 4 free GPUs per node when the new Pod requests 8.
</details>

<details>
<summary>2. Why do you need BOTH a Taint + Toleration AND a `nodeSelector` / `nodeAffinity` to dedicate a GPU node pool to GPU workloads?</summary>

The taint `nvidia.com/gpu=present:NoSchedule` repels Pods without a toleration, keeping CPU-only Pods off expensive GPU nodes. But a toleration only permits landing on a tainted node. It does not stop a GPU Pod from landing on an untainted CPU-only node (for example before the device plugin registers). The `nodeSelector` or `nodeAffinity` on `nvidia.com/gpu.product: NVIDIA-H100-80GB-HBM3` attracts the Pod to nodes with that label. Both together guarantee CPU Pods never land on GPU nodes and GPU Pods land only on the intended SKU pool.
</details>

<details>
<summary>3. In `nodeAffinity.requiredDuringSchedulingIgnoredDuringExecution`, how are multiple `nodeSelectorTerms` combined versus multiple `matchExpressions` inside a single term?</summary>

Multiple `nodeSelectorTerms` are OR'd: the node must satisfy at least one term. Multiple `matchExpressions` inside one term are AND'd: the node must satisfy every expression in that term.
</details>

<details>
<summary>4. When `DefaultPreemption` runs during `PostFilter`, what is `status.nominatedNodeName`, and is the preempting Pod guaranteed to get that node?</summary>

If `DefaultPreemption` selects `gpu-node-03`, it sends graceful `DELETE` requests to the lower-priority victims there, which take `terminationGracePeriodSeconds` (say 30–120s) to exit. Meanwhile the scheduler sets `pod.status.nominatedNodeName = "gpu-node-03"` on the preemptor so other cycles know the node is reserved for it.

It is not an absolute lock: an even higher-priority Pod can arrive while victims terminate and claim the node, or another node may free up first and the preemptor binds there.
</details>

<details>
<summary>5. How do you read a multi-reason `FailedScheduling` event message (`0/20 nodes are available: 8 Insufficient nvidia.com/gpu, 6 node(s) had untolerated taint, 10 node(s) didn't match Pod's node affinity`)?</summary>

Each plugin rejecting a node in `Filter` increments its own counter, and one node can be rejected by several, which is why 8 + 6 + 10 = 24 > 20.

1. Check `nodeAffinity`/`nodeSelector` (`10 node(s) didn't match`) and `untolerated taint` (`6 node(s)`) to see which pool the Pod actually targeted: here an 8-node GPU pool, while 12 other nodes belong to CPU or other pools.
2. Within the 8 target-pool nodes, all failed with `Insufficient nvidia.com/gpu`, so the pool is full or fragmented.
</details>


## 5.23 Autoscaling: HPA, KEDA, the cluster autoscaler and Karpenter

### Basics before you start

In simple words, autoscaling means the cluster changes the amount of capacity by itself. It can change the number of pods (replicas), the size of each pod (requests), or the number of nodes that the pods run on. A signal, such as CPU use or queue length, drives the change. A target is the value the autoscaler tries to hold.

A few terms come up in this part.

- **Replica.** One copy of a pod in a Deployment or StatefulSet.
- **Metric.** A number the cluster can read, such as CPU use, memory use, or the length of a queue.
- **Metrics API.** The Kubernetes interface that serves metrics to autoscalers. Each kind of metric has its own API.
- **Scale to zero.** Running no pods at all while idle. Only some tools can do this.
- **Node group or NodePool.** A template for the machines the cluster may create.
- **Pending.** A pod that has no node yet. Pending pods are the signal that nodes may be needed.

A tiny example: a queue holds 300 jobs, and each replica handles 10 jobs at a time. A queue-based scaler asks for 30 replicas. If the cluster has room for only 20 GPU pods, 10 pods stay Pending, and a node autoscaler must add machines before those 10 can start.

### 1. Layers of autoscaling

![Autoscaling: HPA and cluster autoscaler](/img/tr/k8s-05/02-autoscaling.jpg)

*Figure 5.23.1. HPA scales pods from metrics, pending pods trigger the cluster autoscaler, and why scaling gets stuck.*

#### Basics before you start

In simple words, there are several layers that act one after another. A pod-level layer changes how many pods exist. A node-level layer changes how many machines exist. Each layer has its own speed. Fast layers wait for slow layers, so a change at one layer often takes minutes to finish.

A tiny example: a traffic spike makes the HPA add pods in 30 seconds. The new pods wait for a node, which takes 5 minutes to boot. Then they wait for the model to load, which takes 3 more minutes. Users feel the spike for most of those 8 minutes.

#### Layers and their speed

A scaling decision passes through several layers before it helps anyone, and each layer works at its own speed. HPA reacts in seconds to minutes. Image pull and model load take minutes. Node provisioning takes minutes in the cloud and hours on hardware, and scale-down stays conservative on purpose. Replicas that the nodes cannot hold simply become Pending pods, so the layers have to be designed together.

One spike, from start to finish: traffic doubles, the metric reaches the HPA after a short delay, and the HPA asks for more replicas. The new pods cannot be scheduled because the GPU nodes are full, so they sit Pending. The Cluster Autoscaler sees them and asks the cloud for a node. The node boots, installs drivers and joins. The scheduler places the pods. Only then does each replica pull its image, load weights and pass readiness. Each step is reasonable. Together they explain why a spike can take many minutes to clear while every component works.

Before tuning one layer, check whether the layers around it keep pace. A fast HPA with a slow node layer produces Pending pods. A fast node layer with a slow model load produces idle GPUs waiting for weights.

### 2. Horizontal Pod Autoscaler (HPA)

![How the HPA decides](/img/tr/k8s-05/07-hpa.jpg)

*Figure 5.23.2. HPA utilization, the desired replicas formula, tolerance, min and max bounds, and the stabilization window.*

#### Basics before you start

In simple words, the HPA watches one or more numbers, such as CPU use, and changes the replica count of a Deployment so the number stays near a target. If the number is above the target, it adds replicas. If it is below, it removes some.

A tiny example: the target CPU use is 60%, and 4 replicas run at 120%. The HPA computes that 8 replicas bring the average back to 60%, and it asks for 8.

#### Controller and algorithm

The HPA controller runs inside `kube-controller-manager` and checks metrics every 15 s by default (`--horizontal-pod-autoscaler-sync-period`). Each cycle it reads metrics, computes the desired replica count and writes it to the `scale` subresource of the target. The target can be a Deployment, a StatefulSet, a ReplicaSet, or any CRD that supports scale.

`desiredReplicas = ceil(currentReplicas × currentMetricValue / targetMetricValue)`

Two replicas at twice the target need four. Four replicas at the target stay at four. The ceiling means a fraction of a replica becomes a whole pod.

Details that matter:

- With several metrics, HPA computes each one and uses the **largest** result.
- A ±10% tolerance band (`--horizontal-pod-autoscaler-tolerance` 0.1) stops jitter, which is the replica count bouncing by one pod.
- Unready pods are excluded. Missing metrics count as 0% for scale-up and 100% for scale-down, so the HPA never adds or removes capacity on a guess.
- `--horizontal-pod-autoscaler-cpu-initialization-period` (5 min) and the initial readiness delay keep warm-up CPU from being read as load.
- The result is clamped to `minReplicas` and `maxReplicas`, and it obeys the `behavior` policies.

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata: { name: embeddings, namespace: serving }
spec:
  scaleTargetRef: { apiVersion: apps/v1, kind: Deployment, name: embeddings }
  minReplicas: 2
  maxReplicas: 40
  metrics:
    - type: Resource
      resource: { name: cpu, target: { type: Utilization, averageUtilization: 60 } }      # % of CPU *request*
    - type: Pods
      pods:
        metric: { name: inflight_requests }                                               # custom metric per pod
        target: { type: AverageValue, averageValue: "8" }
    - type: External
      external:
        metric: { name: queue_depth, selector: { matchLabels: { queue: embed-jobs } } }
        target: { type: AverageValue, averageValue: "30" }                                # total/replicas
  behavior:
    scaleUp:
      stabilizationWindowSeconds: 0
      policies:
        - { type: Percent, value: 100, periodSeconds: 60 }                                # at most double per minute
        - { type: Pods, value: 4, periodSeconds: 60 }
      selectPolicy: Max
    scaleDown:
      stabilizationWindowSeconds: 600                                                     # use the highest recommendation over 10 min
      policies: [ { type: Percent, value: 10, periodSeconds: 120 } ]
```

The three metrics each give an answer, and the HPA keeps the largest. `scaleUp` may double per minute or add four pods, whichever is larger. `scaleDown` looks back ten minutes and removes at most ten percent per two minutes.

### 3. Cluster Autoscaler and Karpenter

![Cluster autoscaler: scale up and why it is stuck](/img/tr/k8s-05/08-cluster-autoscaler.jpg)

*Figure 5.23.3. Scale-up from a Pending pod, why it gets stuck, and what blocks scale-down.*

#### Basics before you start

In simple words, the cluster autoscaler and Karpenter add and remove machines. They do not change pods. Scale-up starts when pods are Pending because no node has room for them. Scale-down starts when a node is almost empty and its pods can move elsewhere. The cluster autoscaler (CA) works with fixed node groups, one shape per group. Karpenter works without node groups. It picks the instance type for each pending pod from a set of rules.

A tiny example: a GPU pod is Pending. The CA sees that the GPU node group can run the pod and asks the cloud for one more node in that group. Karpenter sees the same pod and launches the cheapest GPU instance type that meets the pod's rules.

#### Cluster Autoscaler

The CA triggers scale-up only from unschedulable pods. A node group is a candidate when a simulated new node from it would pass the scheduler's filters. When several groups fit, an **expander** picks one:

- `random` (the default)
- `least-waste` (least idle CPU and memory)
- `most-pods`
- `price` (cheapest)
- `priority`, which reads the ConfigMap `kube-system/cluster-autoscaler-priority-expander`. It suits GPU pools well: reserved capacity first, then spot, then on-demand for bursts.

Scale-down removes nodes that stay under the utilisation threshold for the unneeded time, when all of their movable pods fit elsewhere. The common blockers are:

- A pod annotated `cluster-autoscaler.kubernetes.io/safe-to-evict: "false"`.
- Local storage (`emptyDir` or `hostPath`).
- A PDB that allows no disruptions.
- A standalone pod with no controller.
- Hard affinity that fits no other node.

Scale-down removes nodes that stay under the utilisation threshold for the unneeded time, when all of their movable pods fit elsewhere. Pods and nodes can block it. The common blockers are these. A pod annotated `cluster-autoscaler.kubernetes.io/safe-to-evict: "false"`. Local storage (`emptyDir` or `hostPath`). A PDB with no disruptions allowed. A standalone pod with no controller. Hard affinity that fits no other node.

```bash
kubectl -n kube-system logs deploy/cluster-autoscaler --tail=200         # "cannot be removed" and "scale-up" reasons
kubectl -n kube-system get configmap cluster-autoscaler-status -o yaml   # group health and last activity
```

### 4. Troubleshooting

#### Basics before you start

In simple words, this table lists the symptoms that come up most often, the likely cause behind each one, and the first check. Read the symptom first, then match it to a cause. Most entries name a command that confirms the cause before you change anything.

A tiny example: an HPA shows `<unknown>` for CPU and never scales. Before you touch the threshold, check whether metrics-server answers `kubectl top pods`. If it does not, the threshold was never the problem.

| Symptom | Likely cause | Check/fix |
|---|---|---|
| HPA `<unknown>` metric / `FailedGetResourceMetric` | metrics-server missing/unhealthy, no CPU requests, kubelet cert issues | `kubectl top pods`, metrics-server logs, set requests |
| HPA not scaling despite load | Metric below target, tolerance band, readiness delay, `maxReplicas` hit, pods unready | `kubectl describe hpa` conditions/events, raw metrics, behaviour policies |
| Flapping | Short scale-down window, noisy metric, readiness lag | Increase stabilisation, smooth metric (`avg_over_time`), widen target |
| Scale-up creates Pending pods | No node capacity; CA disabled; quota | `kubectl get pods -o wide`, CA logs/status ConfigMap, quotas/Kueue |
| CA won't scale up | Pod fits no node group template (GPU label/taint mismatch), group at max, CA lacks permissions, `unregistered` nodes | `kubectl -n kube-system logs deploy/cluster-autoscaler`, `kubectl -n kube-system get cm cluster-autoscaler-status -o yaml` |
| CA won't scale down | Blocking pods (local storage, PDB, annotations), utilisation above threshold, recently added | CA logs "cannot be removed"; add `safe-to-evict`, adjust thresholds |
| Karpenter launches wrong instance | Requirements too loose; spot interruptions | Tighten requirements, set limits, capacity-type |
| Over-scaling inference | HPA reacts to queue spikes faster than model start; double counting across replicas | Cap scale-up rate, per-replica metric, pre-warm |
| Costs unexpectedly high | High `minReplicas`, no scale-down, idle node pools, spot fallback to on-demand | Dashboards for replicas/nodes vs load, budgets, schedules |
| VPA evicting pods repeatedly | Auto mode with fluctuating recommendations | Use Off/Initial; set bounds; PDBs |
| KEDA not scaling from zero | Trigger auth, scaler errors, wrong namespace, existing HPA on same target | `kubectl describe scaledobject`, operator logs; remove duplicate HPAs |

Find the cause before changing a threshold, because a threshold change can hide the real fault. Flapping example: first plot the metric alone to see whether it is noisy. Then check the new-pod readiness time, since a slow pod keeps the metric high while it starts. Then check the scale-down window. Only after that should you smooth the metric or widen the target.

### 5. Common mistakes

#### Basics before you start

In simple words, these are the autoscaling habits that cause the most surprises. Most of them come from one missing piece, such as a missing request, a missing ceiling, or a missing check on the node layer. Read the list before you tune a threshold.

A tiny example: a team raises the HPA maximum to 100 replicas and says that autoscaling is handled. The cluster has room for 20 GPU pods. The other 80 replicas sit Pending, and the bill still grows for the pods that do run.

- Autoscaling GPU model servers on CPU or GPU utilisation alone, and ignoring queue depth and KV-cache.
- No resource requests, so the HPA and the CA have nothing to compute with. The HPA and VPA fight over CPU or memory.
- Scale-down windows too short for slow-start workloads, or `minReplicas: 0` for latency-critical GPU services.
- Assuming node autoscaling is fast and guaranteed for GPUs, with a `maxReplicas` above real capacity. The extra pods sit Pending.
- PDBs, local storage or unannotated pods block the CA, and then the CA gets blamed. Fix the blocker.
- Karpenter consolidation disrupting training because the `do-not-disrupt` annotation was forgotten.
- HPA for training jobs, or elastic training without checkpointing and rendezvous support.
- No quotas or budgets. An autoscaler with no ceiling is a blank cheque.
- Ignoring metrics pipeline lag, or adapters that are not highly available. When the adapter dies, the HPA freezes.
- Testing only with uniform synthetic prompts, when real traffic mixes short and long prompts.

### How it fails

In simple words, these are the autoscaling failures seen most often. Each item gives the symptom, the cause and the first check.

1. **The HPA shows `<unknown>` and never scales.** metrics-server or the adapter is missing, or the containers have no CPU request. Run `kubectl top pods`, then read the HPA conditions.
2. **Replicas jump to the maximum in minutes, then sit idle.** The metric stayed high while new pods loaded their weights, so the HPA kept adding. Rate-limit the scale-up, and fix the readiness probe.
3. **Replicas drop and rise again every few minutes.** The scale-down window is too short, or the metric is noisy. Smooth the metric or lengthen the window.
4. **Scale-up leaves Pending pods forever.** No node group can fit the pod, a group is at its maximum, or a quota blocks it. Read the CA logs or the Karpenter NodeClaims.
5. **Nodes never scale down.** A blocker pod, local storage, a PDB that allows nothing, or a `do-not-disrupt` annotation is in the way. Read the CA "cannot be removed" messages.
6. **The HPA and the VPA fight.** Both act on CPU. Keep the VPA in `Off` mode, or use it for memory only.
7. **A KEDA workload never scales up from zero.** The trigger's credentials failed, or an HPA already owns the same target. Remove the duplicate HPA, and read the ScaledObject events.
8. **A GitOps sync undoes HPA scaling.** Git still contains `spec.replicas`. Remove the field from Git, or tell the GitOps tool to ignore it.
9. **Costs rise while the load stays low.** `minReplicas` is high, node pools sit idle, or spot capacity falls back to on-demand. Compare replicas and nodes with the load on one dashboard.
10. **A VPA keeps evicting pods.** It runs in `Auto` mode, and its recommendations keep changing. Switch to `Off` or `Initial`, and set bounds.

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means, and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, collect evidence, fix the smallest thing you can, and then check that the symptom is gone.

These six cases use the commands and ideas from this chapter. Read each output, and decide what the next command should be.

#### Case 1: Pending with insufficient CPU or memory

Situation: an `inference-worker` pod in namespace `serving` has been Pending for six minutes. Each replica asks for 4 CPUs and 16 GiB of memory. Other pods in the namespace run fine, and the cluster has a cluster autoscaler.

What you check first:

1. `kubectl get pods -n serving -l app=inference-worker -o wide` to see the state of each pod.
2. `kubectl describe pod <pod> -n serving | sed -n '/Events/,$p'` to read the scheduler's reasons.
3. `kubectl describe node <node> | sed -n '/Allocated resources/,/Events/p'` on one candidate node, to compare requests with allocatable.
4. `kubectl get nodes -o custom-columns='NAME:.metadata.name,CPU:.status.allocatable.cpu,MEM:.status.allocatable.memory'` to see the size of every node.
5. `kubectl -n kube-system logs deploy/cluster-autoscaler --tail=100` to see whether the autoscaler tried a scale-up.

What the output tells you: an event such as `0/12 nodes are available: 9 Insufficient cpu, 3 Insufficient memory` means each node has less free room than the request. If the allocated section shows requests close to allocatable while `kubectl top node` shows low real use, the requests are the problem, not the hardware. If every node is smaller than 4 CPUs plus the memory asked for, no node can ever run the pod, and the autoscaler will say that no node group fits. If the autoscaler log says a group is at its maximum, the cluster is full.

The fix: lower the request to a value backed by real usage. Use `kubectl top pods` or a VPA in `Off` mode to find it. If the request is correct, choose a node type big enough for it, or raise the maximum of the node group. You can also free room by scaling down lower-priority work. Confirm the fix when the pod reaches Running and the `FailedScheduling` events stop.

#### Case 2: Pending because of taints

Situation: a CPU batch pod `report-job-7` in namespace `analytics` has been Pending for ten minutes. Many nodes look idle in the dashboard, and the team wonders why the pod will not start.

What you check first:

1. `kubectl describe pod report-job-7 -n analytics | sed -n '/Events/,$p'` to read the reasons.
2. `kubectl get nodes -o json | jq -r '.items[] | [.metadata.name, ([.spec.taints[]?.key + "=" + (.value // "") + ":" + .effect] | join(","))] | @tsv'` to list each node's taints.
3. `kubectl get pod report-job-7 -n analytics -o jsonpath='{.spec.tolerations}{"\n"}'` to see what the pod tolerates.

What the output tells you: `0/9 nodes are available: 6 node(s) had untolerated taint {nvidia.com/gpu: present}, 3 Insufficient cpu` means the idle-looking nodes are the GPU pool. The pod is not allowed there, and the CPU nodes are full. A taint such as `node.kubernetes.io/not-ready` or `unreachable` means the node is unhealthy, so check the node conditions instead. A taint such as `maintenance=true:NoExecute` means someone is draining or maintaining that node.

The fix: if the pod should run on CPU nodes, check that the CPU pool has room, and make sure the pod does not select the GPU pool. If the pod truly belongs on the tainted pool, add the exact toleration, with the same key, operator and effect, plus a `nodeSelector` for that pool. Do not remove the taint to make the pod fit, because the taint protects the pool for the workloads it was built for. Confirm the fix when the pod is scheduled and the event about untolerated taints is gone.

#### Case 3: Pending due to node affinity or selector mismatch

Situation: a serving pod `vllm-h100-0` asks for an H100 with the node selector `nvidia.com/gpu.product: NVIDIA-H100-80GB-HBM3`. It stays Pending. The engineer says the H100 nodes are up and healthy.

What you check first:

1. `kubectl describe pod vllm-h100-0 -n serving | sed -n '/Events/,$p'` for the reason.
2. `kubectl get pod vllm-h100-0 -n serving -o jsonpath='{.spec.nodeSelector}{"\n"}{.spec.affinity.nodeAffinity}{"\n"}'` to see exactly what the pod asks for.
3. `kubectl get nodes -L nvidia.com/gpu.product,topology.kubernetes.io/zone` to see the labels on every node.
4. `kubectl get pods -n gpu-operator -l app=gpu-feature-discovery -o wide` to check that GPU Feature Discovery runs on the H100 nodes.

What the output tells you: `0/14 nodes are available: 14 node(s) didn't match Pod's node affinity/selector` means no node has the exact label value. If the label column is empty on the H100 nodes, GPU Feature Discovery is not running there, or its pod is crash-looping. If the label shows a different value, such as an H100 PCIe name, the selector has the wrong text. The label value must match exactly, including case and the memory size in the name.

The fix: correct the value in the selector to match the label on the nodes. If the label is missing, repair GPU Feature Discovery on that node. Check whether a taint is stopping its DaemonSet pod from starting. Do not remove the selector just to get the pod running on another GPU model. The model is part of the workload's design, and a silent change can slow the service or break it. Confirm the fix when the pod is scheduled on an H100 node.

#### Case 4: Pending GPU pod with insufficient nvidia.com/gpu

Situation: a training pod `trainer-0` in namespace `training` requests 8 GPUs and stays Pending. The event says `Insufficient nvidia.com/gpu`. The monitoring dashboard shows some GPUs with 0% use.

What you check first:

1. `kubectl describe pod trainer-0 -n training | sed -n '/Events/,$p'` for the reason.
2. `kubectl get nodes -o custom-columns='NAME:.metadata.name,GPU-CAP:.status.capacity.nvidia\.com/gpu,GPU-ALLOC:.status.allocatable.nvidia\.com/gpu'` to compare capacity with allocatable.
3. `kubectl describe node <node> | sed -n '/Allocated resources/,/Events/p'` on a node that looks idle.
4. `kubectl get pods -A -o wide --field-selector spec.nodeName=<node>` to find the pods that hold GPUs, including Terminating ones.
5. `kubectl get pods -n gpu-operator -l app=nvidia-device-plugin-daemonset -o wide` to check that the device plugin runs on every GPU node.

What the output tells you: if the allocated section shows 8 GPUs requested on a node with 0% use, an idle notebook or a Terminating pod is holding the GPUs. The scheduler counts requests, so it sees the node as full. If allocatable is lower than capacity, for example 6 of 8, the device plugin marked GPUs unhealthy. If four nodes each show 4 free GPUs, the free GPUs are fragmented, and no single node can hold an 8-GPU pod.

The fix: for an idle holder, confirm with its owner, then stop or move it. Wait for Terminating pods to finish. For unhealthy GPUs, check the device plugin logs and run `nvidia-smi` in a debug pod on that node, then restart the plugin if the hardware is fine. For fragmentation, use a bin-packing profile or a queue system such as Kueue, and never set `nodeName` to force the placement. Confirm the fix when the trainer reaches Running on one node with 8 GPUs.

#### Case 5: HPA not scaling because metrics are missing

Situation: the `embeddings` Deployment in namespace `serving` is under load. The HPA shows `<unknown>/60%` for CPU, and the replica count stays at 2.

What you check first:

1. `kubectl get hpa embeddings -n serving` to see the target and the current value.
2. `kubectl describe hpa embeddings -n serving` and read the conditions and events, especially `ScalingActive`.
3. `kubectl top pods -n serving -l app=embeddings` to see whether metrics-server returns data.
4. `kubectl get apiservices | grep metrics` to check that the metrics API is Available.
5. `kubectl get deploy embeddings -n serving -o jsonpath='{.spec.template.spec.containers[*].resources.requests}{"\n"}'` to check that CPU requests are set.

What the output tells you: if `kubectl top` fails with a message that the metrics API is not available, metrics-server is down. If `top` works but the HPA still shows `<unknown>`, a container has no CPU request, so there is no denominator. A `ScalingActive` condition of `False` with `FailedGetPodsMetric` points to the custom metrics adapter. If the HPA shows 85% while the replicas stay the same, look at `maxReplicas`, the behaviour policies, the tolerance band, or whether the new pods are Ready.

The fix: repair or reinstall metrics-server, and read its logs if it crash-loops. Set a CPU request on every container in the pod. For a custom metric, check its value with a raw API call such as `kubectl get --raw "/apis/custom.metrics.k8s.io/v1beta1"`. Confirm the fix when the HPA conditions show `AbleToScale` and `ScalingActive` as `True`, and the replica count starts to move.

#### Case 6: Node drain blocked by a PDB

Situation: an upgrade runs `kubectl drain gpu-node-7 --ignore-daemonsets --delete-emptydir-data`. The drain stops with `Cannot evict pod as it would violate the pod's disruption budget` for a `vllm` pod. The node stays cordoned, and the upgrade is stuck.

What you check first:

1. `kubectl get pdb -n serving` and read the `ALLOWED DISRUPTIONS` column.
2. `kubectl describe pdb vllm-pdb -n serving` to read the current, desired and allowed counts, and the selector.
3. `kubectl get pods -n serving -l app=vllm -o wide` to see how many replicas are Ready, and which node each runs on.
4. `kubectl get pods -A -o wide --field-selector spec.nodeName=gpu-node-7` to see what else the drain must move.
5. `kubectl get nodes` to confirm that `gpu-node-7` shows `SchedulingDisabled`.

What the output tells you: `ALLOWED DISRUPTIONS` of 0 means no more pods of this app may be stopped right now. Suppose the budget is `minAvailable: 3`, and one of the four replicas is not Ready. Then only 3 are Ready, and the budget allows no eviction until the replacement is Ready. If the budget equals the replica count, nothing on the app can ever be drained.

The fix: wait for the replacement pod to become Ready, because the drain retries on its own. If the budget is too strict for the app's size, change it with the owner, for example to `maxUnavailable: 1`. Before a planned drain, you can scale the Deployment up by one, so a spare replica exists. For a single-replica workload, the drain cannot keep the service up, so schedule the maintenance window or move the replica first. Never use `--disable-eviction`, and never delete the PDB to force the drain, because that drops serving capacity without warning. Confirm the fix when the drain finishes and the pods run on other nodes. Uncordon the node after the maintenance.

### Checkpoint questions (5)

<details>
<summary>1. Why does `kubectl get hpa` show `<unknown>/60%` for CPU, and what two things must be present for `type: Resource` CPU scaling to work?</summary>

1. **metrics-server (`metrics.k8s.io/v1beta1`) installed and healthy.** Check with `kubectl top pods`.
2. **Every container in the target pod declares `resources.requests.cpu`.** Utilisation is usage divided by request. With no request there is no denominator, so HPA reports `<unknown>`. The exception is `ContainerResource`, scoped to one container.
</details>

<details>
<summary>2. In HPAv2 `spec.behavior`, how do `scaleUp.policies` (`selectPolicy: Max`) and `scaleDown.stabilizationWindowSeconds: 600` work?</summary>

- **scaleUp:** with 4 replicas, `Percent: 100` allows 8 and `Pods: 4` allows 8 per 60 s. `Max` takes the larger step, still capped at +100% per minute, so a queue spike cannot spawn 40 replicas while new pods are still loading weights.
- **scaleDown window 600 s:** HPA keeps every recommendation from the past 10 minutes and picks the **highest**, so replicas go away only after traffic stays low for a full 10 minutes.
</details>

<details>
<summary>3. Why must you NEVER run HPA and VPA (`Auto`/`Recreate`) on the same CPU or memory metric?</summary>

When load rises, HPA adds replicas while VPA evicts pods to give each a larger request. A larger request lowers the usage-to-request percentage HPA sees, so HPA scales back down, and the two oscillate. Use VPA in `Off` mode (or for memory only) and pair HPA with custom/external metrics such as queue depth or RPS.
</details>

<details>
<summary>4. When does the Cluster Autoscaler scale DOWN a node, and what five things block it?</summary>

A node is a candidate when its CPU, memory and GPU requests stay below `--scale-down-utilization-threshold` (default 0.5) for `--scale-down-unneeded-time` (default 10m) and all movable pods can be simulated onto other nodes. Blockers:
1. Pod annotation `cluster-autoscaler.kubernetes.io/safe-to-evict: "false"`.
2. Local storage (`emptyDir`/`hostPath`) unless `safe-to-evict: "true"` or `--skip-nodes-with-local-storage=false`.
3. A PDB with `disruptionsAllowed == 0`.
4. A standalone pod with no controller, or a non-DaemonSet kube-system pod without a PDB (with `--skip-nodes-with-system-pods=true`).
5. Hard affinity/anti-affinity that fits no other node.
</details>

<details>
<summary>5. What happens to an HPA-managed Deployment if `metrics-server` or `prometheus-adapter` goes down?</summary>

HPA fails safe and freezes the replica count (`ScalingActive=False`, `FailedGetResourceMetric`/`FailedGetPodsMetric`). It will not scale down, so an outage never removes serving capacity, but it also cannot scale up for new bursts. Run metrics-server and the adapter with 2 or more HA replicas, and alert on `kube_horizontalpodautoscaler_status_condition{condition="ScalingActive", status="false"} == 1`.
</details>
