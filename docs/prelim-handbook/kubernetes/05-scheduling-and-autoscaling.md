---
id: "ph-k8s-05"
title: "Scheduling and autoscaling"
sidebar_label: "5. Scheduling and autoscaling"
sidebar_position: 5
description: "How the scheduler places pods, affinity, taints, priority and preemption, HPA, VPA and the cluster autoscaler."
---

# Scheduling and autoscaling

## 5.18 Scheduling in depth: kube-scheduler, affinity, taints, priority and preemption

### 1. The scheduler's job and model

![The scheduler job and model](/img/linux-prelims/80a-k8s-scheduler-model.jpg)

*Figure: Queue, filter, score, bind and the scheduling framework.*

The scheduler finds a node for every pod with no `spec.nodeName`, then writes that choice back as a binding. It reasons over the API server's view: each Node's `allocatable` resources, the requests of pods already placed, labels, taints, volumes and policies. It does **not** see actual utilisation unless a plugin adds that view. It works from paperwork (requests and labels), not from the floor (real GPU usage). Its view of network proximity stops at what labels say, and of GPU health at what device plugins, labels and taints expose.

It works on **one pod at a time** against a snapshot of the cluster and has no notion of a job made of many pods unless a plugin supplies one. Follow one pod asking for one GPU: the queue hands it over, Filter rejects every node with no free GPU, Score ranks the rest, Reserve records the choice, Bind writes it to the API server.

- **Queue.** Sorted by `QueueSort` (priority first, arrival time second). A pod that fails goes to the unschedulable pool with the plugins that rejected it, and is retried when an event those plugins care about happens (node added or changed, pod deleted, PVC bound) or after `podMaxInUnschedulablePodsDuration` (5 min). Backoff grows to a maximum of 10 s by default.
- **Filter** removes nodes that cannot run the pod: `NodeResourcesFit` (requests vs allocatable minus assigned), `NodePorts`, `NodeAffinity`/`NodeSelector`, `TaintToleration`, `InterPodAffinity` (hard rules), `PodTopologySpread` (hard constraints), the volume plugins (`VolumeBinding`, `VolumeZone`, `VolumeRestrictions`, `NodeVolumeLimits`), `NodeUnschedulable` (cordoned nodes), `NodeName`, `DynamicResources` (DRA), and custom plugins. In big clusters only a fraction of nodes may be examined (`percentageOfNodesToScore`).
- **PostFilter** runs when no node passes. Its default plugin, `DefaultPreemption`, tries to free room by evicting lower-priority pods (section 4).
- **Score** ranks feasible nodes 0 to 100 with weights: `NodeResourcesFit` (`LeastAllocated` by default, `MostAllocated` for bin-packing, `RequestedToCapacityRatio` for custom curves), `NodeResourcesBalancedAllocation`, `ImageLocality`, `InterPodAffinity` and `NodeAffinity` (preferred rules), `TaintToleration` (fewer intolerable `PreferNoSchedule` taints), `PodTopologySpread` (soft rules), `VolumeBinding`. Highest total wins, ties broken randomly.
- **Reserve** records the placement in the scheduler cache so the next pod sees it. **Permit** can hold the pod waiting (coscheduling and gang plugins wait here until the whole group can be placed). **Bind** writes the Binding asynchronously. On failure `Unreserve` rolls back.

Behaviour is set in `KubeSchedulerConfiguration`, which defines profiles (named schedulers with their own plugin sets, weights and arguments). A pod selects one with `pod.spec.schedulerName`. The same configuration sets `percentageOfNodesToScore`, `parallelism`, leader election and extenders (webhooks, deprecated in favour of plugins). The example has a `gpu-binpack` profile using `MostAllocated` to fill nodes before opening new ones, and a spreading `default-scheduler`.

```yaml
apiVersion: kubescheduler.config.k8s.io/v1
kind: KubeSchedulerConfiguration
percentageOfNodesToScore: 50
parallelism: 16
profiles:
  - schedulerName: default-scheduler
  - schedulerName: gpu-binpack
    pluginConfig:
      - name: NodeResourcesFit
        args:
          scoringStrategy:
            type: MostAllocated
            resources:
              - { name: nvidia.com/gpu, weight: 5 }
              - { name: cpu, weight: 1 }
              - { name: memory, weight: 1 }
    plugins:
      score:
        disabled: [ { name: NodeResourcesBalancedAllocation } ]
```

Running several independent schedulers over overlapping nodes causes races, while profiles inside one scheduler share its cache. Before deploying a second scheduler, check whether a profile in the existing one can do the job.

### 2. Resource fit and accounting

The scheduler does not look at what a pod uses now. It adds up the `requests` of pods already assigned to a node (including ones still starting) and compares the sum with the node's `allocatable` capacity (chapter 5.9). Requests are seat reservations: a reserved seat counts against capacity whether or not the passenger has boarded.

Limits are ignored for fit, except when requests default to limits. A BestEffort pod with no requests counts as 0, so it can overload a node, so use `LimitRange` defaults.

Extended resources (`nvidia.com/gpu`, `rdma/*`, hugepages) are integers advertised by device plugins in `status.capacity/allocatable` and requested in `limits` (requests equal limits). GPU counting is by number, not identity: the scheduler knows a node has 8 free GPUs but not which 8. The kubelet device manager picks the specific devices, using `GetPreferredAllocation` hints for NVLink-aware choices. Fractional GPUs exist only through MIG, time-slicing or MPS (which advertise separate names such as `nvidia.com/mig-1g.10gb`) or through DRA.

The effective pod request is max(largest init container, sum of app containers) (+ sidecar contributions), plus RuntimeClass overhead. Pod overhead, ephemeral storage and per-node PVC attach limits are also filters.

**Fragmentation** is the subtle one: 64 GPUs free as 4 per node cannot run an 8-GPU pod. Fixes: a bin-packing profile (`MostAllocated`) for GPU nodes with homogeneous pools, scheduling large jobs first by priority, reserving whole nodes for multi-GPU jobs with taints or labels, descheduling by preemption or consolidation, and gang or queue systems that admit big jobs once capacity exists. Size GPU pools so your largest job fits on one node.

### 3. Placement constraints

![Placement constraints](/img/linux-prelims/80b-k8s-placement-constraints.jpg)

*Figure: Node selectors, affinity, taints and tolerations, topology spread.*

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

Here the node must be in one of two zones and must not be the excluded machine type (two expressions in one term are AND'd; a second term would be OR'd). The preferred block excludes nothing, it only adds weight to `domain-3` nodes when ranking.

Operators: `In`, `NotIn`, `Exists`, `DoesNotExist`, `Gt`, `Lt`. `IgnoredDuringExecution` means a running pod is not evicted when node labels change: the rule applies at the door only. Labels come from the kubelet (zone, region, hostname, os, arch, instance-type), cloud providers, NFD (CPU flags, PCI devices), GPU Feature Discovery (`nvidia.com/gpu.product`, `.count`, `.memory`, `nvidia.com/mig.capable`), and your own platform labels (rack, rail, NVLink domain or clique, pool, tenant, lifecycle).

#### Pod affinity and anti-affinity

Two vLLM replicas on one node die together when it fails. Pod affinity attracts or repels pods relative to the topology domains of other pods. The `topologyKey` is a node label defining the domain (`kubernetes.io/hostname` = a node, `topology.kubernetes.io/zone` = a zone, a rack label = a rack).

```yaml
affinity:
  podAntiAffinity:
    requiredDuringSchedulingIgnoredDuringExecution:
      - labelSelector: { matchLabels: { app: vllm } }
        topologyKey: kubernetes.io/hostname              # at most one vllm pod per node
  podAffinity:
    preferredDuringSchedulingIgnoredDuringExecution:
      - weight: 50
        podAffinityTerm:
          labelSelector: { matchLabels: { app: embedding-cache } }
          topologyKey: topology.example.com/rack         # prefer same rack as the cache
```

Pod affinity is expensive, O(pods × nodes) per cycle. Avoid cluster-wide `required` anti-affinity at thousands of nodes, and prefer `topologySpreadConstraints` when you want spreading. `namespaceSelector`, `matchLabelKeys` and `mismatchLabelKeys` refine the target set.

#### Topology spread constraints

```yaml
topologySpreadConstraints:
  - maxSkew: 1
    topologyKey: topology.kubernetes.io/zone
    whenUnsatisfiable: DoNotSchedule                     # or ScheduleAnyway (soft)
    labelSelector: { matchLabels: { app: vllm } }
    matchLabelKeys: [pod-template-hash]                  # skew computed per ReplicaSet revision
    minDomains: 3
```

`maxSkew` bounds the difference in matching-pod counts between the most and least populated domains: with `maxSkew: 1` no two domains differ by more than 1, like dealing cards to the emptiest seat. Use it for HA spreading across zones, nodes or racks, and combine hostname and zone constraints. `nodeAffinityPolicy` and `nodeTaintsPolicy` control whether non-matching nodes count as domains. Both spread mechanisms apply only to pods being scheduled now, not to running pods.

#### Taints and tolerations

A taint is a "staff only" sign on a door and a toleration is the badge. The badge lets a pod through but does not make it walk through that door: a node selector or affinity does that. A taint has the form `key=value:effect`. `NoSchedule` stops new pods, `PreferNoSchedule` is a soft preference, `NoExecute` also evicts running pods that do not tolerate it (`tolerationSeconds` limits how long they stay).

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

The second toleration shortens the default 300 s wait to 60 s: faster failover, but a brief network blip can then move a pod that would have recovered. The system adds taints itself: `not-ready`, `unreachable`, `memory-pressure`, `disk-pressure`, `pid-pressure`, `network-unavailable`, `unschedulable` (cordoned node), and clouds add `uninitialized`.

Common patterns: a dedicated GPU pool (taint plus node label, and workloads need the toleration *and* a `nodeSelector` or affinity, since a toleration only permits), a per-tenant pool (`tenant=a`), a spot pool (only checkpointing workloads should tolerate it), and reserved system nodes. The `ExtendedResourceToleration` admission plugin adds tolerations automatically for pods requesting `nvidia.com/gpu` on nodes tainted by that key.

#### Spreading replicas across failure domains

Three replicas in one zone all go down in a zone outage. Pod anti-affinity can prefer spreading, for example across zones by a `zone` node label:

```yaml
affinity:
  podAntiAffinity:
    preferredDuringSchedulingIgnoredDuringExecution:
    - labelSelector:
        matchExpressions:
        - key: "app"
          operator: In
          values:
          - my-web-server
      topologyKey: "zone"
```

That is only a preference, overridden when the cluster is crowded. Anti-affinity can prefer a spread or require one replica per domain, but cannot promise an even split. Topology spread constraints fill that gap (`maxSkew: 1` across zones by `zone` label), and with `whenUnsatisfiable: DoNotSchedule` a pod that would break the rule stays pending:

```yaml
spec:
  topologySpreadConstraints:
  - maxSkew: 1
    topologyKey: zone
    whenUnsatisfiable: DoNotSchedule
    labelSelector:
      matchLabels:
        foo: bar
```

If your app runs several instances, use one of these, or the scheduler may place it with no real failure tolerance.

### 4. Priority, preemption and disruption

![Priority, preemption and disruption](/img/linux-prelims/80c-k8s-priority-preemption-pdb.jpg)

*Figure: PriorityClass, preemption, PodDisruptionBudget and drain.*

#### PriorityClass

Priority decides which pods matter most when the cluster is full. A `PriorityClass` gives a name to an integer. The first class below can preempt running pods, so it suits serving traffic that cannot wait. The second waits in the queue and never evicts anyone, a polite class for batch work.

```yaml
apiVersion: scheduling.k8s.io/v1
kind: PriorityClass
metadata: { name: inference-critical }
value: 1000000
globalDefault: false
preemptionPolicy: PreemptLowerPriority            # or Never
description: "Production serving; may preempt training"
---
apiVersion: scheduling.k8s.io/v1
kind: PriorityClass
metadata: { name: training-low }
value: 1000
preemptionPolicy: Never                            # waits in queue; never evicts others
```

Larger value means more important. The system classes `system-cluster-critical` (2000000000) and `system-node-critical` (2000001000) are reserved for core components, so keep user values well below them. At most one class may set `globalDefault: true` (the default for pods naming no class); with none, the default is 0.

Priority does three separate jobs: it orders the scheduling queue, decides which pods become preemption victims, and influences node-pressure eviction order (after QoS and over-request, chapter 5.9). When a priority change seems to have no effect, check which of the three you expected it to change.

**Preemption** happens in PostFilter when a high-priority pod fits on no node. The scheduler simulates removing lower-priority pods on candidate nodes (respecting PodDisruptionBudgets on a best-effort basis and graceful termination). It picks the candidate needing the fewest victims (ranking: fewest PDB violations, lowest highest-victim priority, fewest victims, latest start time), sets `status.nominatedNodeName`, and deletes the victims, which finish their grace periods. The preemptor schedules once resources free up, though other pods may take the room meanwhile. A pod with `preemptionPolicy: Never` moves ahead in the queue but never evicts anyone.

Pitfalls:

- **Cascades**: a victim is rescheduled and may preempt others in turn.
- **Training jobs**: killing one pod of a synchronous 64-pod job idles every other rank until a replacement arrives. Give training pods non-preemptible, higher or equal priority within their tier, or use queue-level preemption (Kueue preempts whole workloads and is checkpoint-aware), and make workloads checkpoint on SIGTERM.
- **Priority inversion**: low-priority pods hold resources high-priority pods need and cannot be preempted because of PDBs or affinity.
- **Abuse** of `system-*` classes (restrict with a ResourceQuota scoped to `PriorityClass`), and high-priority pods starving others forever.

A **PodDisruptionBudget** protects availability from voluntary disruption (drains, the autoscaler, and best-effort preemption), set with `minAvailable` or `maxUnavailable` plus `unhealthyPodEvictionPolicy`. For a single-replica job `maxUnavailable: 0` blocks node drains (5.19), so prefer Job-level resilience.

A common AI-platform tier set: `system-*` (infrastructure), `inference-prod` (high), `training-high/normal` (do not preempt each other, controlled by quota), `interactive-notebook` (medium, time-limited), `training-best-effort/spot` (low, preemptible, checkpoint often). Pair these with Kueue preemption policies (section 6) so the queue system, not raw Kubernetes preemption, settles contention among batch jobs.

### 8. Debugging scheduling

A pod Pending for ten minutes is not always "out of GPUs". The `FailedScheduling` event gives the count of nodes rejected per reason.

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

| Symptom | Likely cause | Fix |
|---|---|---|
| `Insufficient nvidia.com/gpu` but GPUs free | GPUs held by non-listed pods (terminating, other namespaces), device plugin not updated, fragmentation, node cordoned | `describe node` allocated; check plugin; defrag; uncordon |
| `didn't match Pod's node affinity/selector` | Labels missing (GFD not running), typos | Check labels, NFD/GFD DaemonSets |
| `untolerated taint` | Missing toleration | Add toleration / enable ExtendedResourceToleration |
| `didn't satisfy existing pods anti-affinity rules` / `topology spread constraints` | Required rules too strict | Relax to preferred, add capacity/domains, adjust `maxSkew` |
| `volume node affinity conflict` | PV zone differs from schedulable nodes | `WaitForFirstConsumer`, same-zone capacity (5.17) |
| `pod has unbound immediate PersistentVolumeClaims` | PVC pending | Fix storage class/provisioner |
| Pending forever with Kueue | Not admitted: quota, flavor mismatch, wrong queue label, `suspend` | `describe workload`, ClusterQueue status |
| Pods scheduled then `TopologyAffinityError` | Kubelet topology policy rejects | Align policy / NUMA-aware scheduling / DRA |
| Training job partially running | No gang control | Kueue / Volcano / PodGroup |
| Preempted unexpectedly | Higher-priority pod needed room | Review PriorityClasses, `preemptionPolicy`, PDB; use Kueue |
| Hot node, empty neighbours | `LeastAllocated` vs requests not reflecting usage; node affinity pull | Scoring strategy, spread constraints, descheduler, load-aware scoring |
| Scheduling slow at scale | Heavy plugins (inter-pod affinity), API latency, single scheduler throughput | Reduce affinity, tune percentage, check API (5.5), batch admission |
| DRA claim pending | No matching ResourceSlice/device attributes, driver not running | `get resourceslices`, driver pods, CEL expression |

For a Kueue pod stuck Pending, start with `kubectl describe workload`: until it says admitted, the pods do not exist yet.

### 11. Common mistakes

- A toleration only permits landing on a tainted node, it does not attract. Dedicated pools fail without node selectors or affinity.
- Required pod anti-affinity at scale (slow, brittle), and `topologyKey` misuse.
- Distributed jobs without gang or queue control (partial starts hold GPUs), priority inflation (everything "critical"), preempting single pods of multi-pod jobs, preemptible work without checkpoints.
- PDBs that block all evictions, PDBs on single-replica workloads, `nodeName` or manual hacks that bypass checks.
- Ignoring fragmentation with a spreading policy on GPU pools, and mixing GPU types in one pool without labels or resource names.
- Assuming the scheduler sees GPU utilisation or health, leaving unhealthy GPUs schedulable, running multiple schedulers or profiles over the same nodes uncoordinated.
- A kubelet topology policy stricter than the scheduler's awareness (pods rejected after binding), and misreading `FailedScheduling` counts (per reason, may overlap).

### 12. Interview angles

- "How does kube-scheduler pick a node? Explain filters, scores, and the binding cycle."
- "Taints vs node affinity; why do GPU pools need both?"
- "Pod anti-affinity vs topology spread constraints."
- "Explain priority and preemption; what can go wrong with training jobs?"
- "Why is the default scheduler unsuitable for distributed training? How do Kueue and Volcano solve it?"
- "How do you avoid GPU fragmentation?"
- "How do you make scheduling topology-aware (NUMA, NVLink, rack)? What is DRA?"
- "A pod is Pending with 'Insufficient nvidia.com/gpu' but monitoring shows idle GPUs. Why?" (Walk the section 8 steps.)

### Checkpoint questions (20)

<details>
<summary>1. What are the three internal queues inside `kube-scheduler` (`activeQ`, `backoffQ`, `unschedulablePods`), and how do Pods move between them?</summary>

`activeQ` is a priority heap sorted by `QueueSort` (highest `PriorityClass` first, then earliest timestamp), and the main loop pops the next Pod from it.

A Pod that fails `Filter` and then `PostFilter` preemption moves into `unschedulablePods`, tagged with the plugin events that could make it schedulable (`NodeAdd`, `PodDelete`, `PvAdd`, `NodeLabelChange`). It waits there using no CPU until a matching cluster event occurs or the 5-minute `podMaxInUnschedulablePodsDuration` timer fires.

A Pod in `backoffQ` was woken by a cluster event or failed with a transient error. It waits an exponential backoff (`1s` up to `10s`) before moving to `activeQ`, so one unschedulable Pod cannot monopolize the loop.
</details>

<details>
<summary>2. Walk through the extension points of the Kubernetes Scheduling Framework in execution order, and distinguish the Scheduling Cycle from the Binding Cycle.</summary>

The Scheduling Cycle runs serially, one Pod at a time, against an in-memory snapshot:

1. `PreFilter`: precompute pod-level state, check basic invariants.
2. `Filter`: in parallel across candidate nodes, eliminate nodes that cannot run the Pod (`NodeResourcesFit`, `NodeAffinity`, `TaintToleration`, `VolumeBinding`, `PodTopologySpread`).
3. `PostFilter`: only if no node passed. `DefaultPreemption` simulates evicting lower-priority pods and records `nominatedNodeName`.
4. `PreScore`, `Score`, `NormalizeScore`: rank surviving nodes `0` to `100` times plugin weights. Highest total wins.
5. `Reserve`: optimistically updates the in-memory cache so the next Pod sees those resources as taken.
6. `Permit`: approve, deny or hold in `Wait`. `Coscheduling` gang plugins hold Pods until all `minMember` pods of a `PodGroup` reach `Permit`.

The Binding Cycle runs asynchronously in goroutines so slow API writes do not block the next Pod: 7. `PreBind`, `Bind`, `PostBind` write the `Binding` (`spec.nodeName`) to `kube-apiserver`. On failure, `Unreserve` is called.
</details>

<details>
<summary>3. Why can `kubectl describe pod` report `0/20 nodes are available: 20 Insufficient nvidia.com/gpu` even when Grafana (`DCGM_FI_DEV_GPU_UTIL`) shows that 12 of those nodes have 0% GPU utilization?</summary>

`kube-scheduler` schedules strictly from `resources.requests` (and `limits` for extended resources) against `Node.status.allocatable`. It never looks at real-time utilization from `DCGM` or `metrics-server`.

Interactive Jupyter notebooks, hung Jobs or un-terminated Pods requesting `nvidia.com/gpu: 8` on those nodes count as 100% allocated even if idle. Other causes: the `nvidia-device-plugin` DaemonSet crashed or marked GPUs unhealthy so `allocatable["nvidia.com/gpu"]` dropped to 0, or fragmentation left 4 free GPUs per node when the new Pod requests 8.
</details>

<details>
<summary>4. How does `LeastAllocated` (the default `NodeResourcesFit` scoring strategy) cause GPU Fragmentation, and how does a `MostAllocated` (`gpu-binpack`) scheduler profile prevent it?</summary>

Take four 8-GPU nodes (32 GPUs). Users submit eight 1-GPU inference Pods, then three 8-GPU training Pods.

With `LeastAllocated` (default spread), the scheduler prefers nodes with the most free resources and places two 1-GPU pods on each node. Every node has 6 free (24 free in total), so all three 8-GPU training Pods sit `Pending` with `Insufficient nvidia.com/gpu`.

With `MostAllocated` (the `gpu-binpack` profile, `nvidia.com/gpu` weight 5), all eight 1-GPU pods pack onto Node 0. Nodes 1, 2 and 3 stay empty with 8 free GPUs each, so all three training Pods schedule immediately.
</details>

<details>
<summary>5. Why do you need BOTH a Taint + Toleration AND a `nodeSelector` / `nodeAffinity` to dedicate a GPU node pool to GPU workloads?</summary>

The taint `nvidia.com/gpu=present:NoSchedule` repels Pods without a toleration, keeping CPU-only Pods off expensive GPU nodes. But a toleration only permits landing on a tainted node. It does not stop a GPU Pod from landing on an untainted CPU-only node (for example before the device plugin registers). The `nodeSelector` or `nodeAffinity` on `nvidia.com/gpu.product: NVIDIA-H100-80GB-HBM3` attracts the Pod to nodes with that label. Both together guarantee CPU Pods never land on GPU nodes and GPU Pods land only on the intended SKU pool.
</details>

<details>
<summary>6. In `nodeAffinity.requiredDuringSchedulingIgnoredDuringExecution`, how are multiple `nodeSelectorTerms` combined versus multiple `matchExpressions` inside a single term?</summary>

Multiple `nodeSelectorTerms` are OR'd: the node must satisfy at least one term. Multiple `matchExpressions` inside one term are AND'd: the node must satisfy every expression in that term.
</details>

<details>
<summary>7. Why should you prefer `topologySpreadConstraints` over `requiredDuringScheduling` `podAntiAffinity` for spreading inference replicas across zones or nodes?</summary>

1. A `required` `podAntiAffinity` with `topologyKey: kubernetes.io/hostname` caps replicas at the node count. With 8 GPU nodes, scaling from 8 to 10 replicas (or a `maxSurge: 1` rolling update) leaves replicas 9 and 10 `Pending` for good.
2. `topologySpreadConstraints` with `maxSkew: 1` balances evenly (1 per node over 8 nodes, 2 per node at 16 replicas) and does not deadlock when `replicas > domains`. `matchLabelKeys: [pod-template-hash]` lets a rolling update spread the new ReplicaSet independently.
3. Cluster-wide `required` `podAntiAffinity` is one of the slowest scheduler plugins, `O(Pods * Nodes)`.
</details>

<details>
<summary>8. What does `preemptionPolicy: Never` on a `PriorityClass` do, and why is it ideal for batch GPU training queues?</summary>

By default (`PreemptLowerPriority`) a higher-priority Pod that cannot fit evicts running lower-priority Pods, which can kill one rank of a 32-node job that is 90% done. With `preemptionPolicy: Never` the Pod keeps high priority in `activeQ`, jumping ahead of lower-priority pending Pods so it claims the next GPUs that free up naturally, but it never evicts running Pods.
</details>

<details>
<summary>9. When `DefaultPreemption` runs during `PostFilter`, what is `status.nominatedNodeName`, and is the preempting Pod guaranteed to get that node?</summary>

If `DefaultPreemption` selects `gpu-node-03`, it sends graceful `DELETE` requests to the lower-priority victims there, which take `terminationGracePeriodSeconds` (say 30–120s) to exit. Meanwhile the scheduler sets `pod.status.nominatedNodeName = "gpu-node-03"` on the preemptor so other cycles know the node is reserved for it.

It is not an absolute lock: an even higher-priority Pod can arrive while victims terminate and claim the node, or another node may free up first and the preemptor binds there.
</details>

<details>
<summary>10. Explain the "Gang-Scheduling Resource Hold-and-Wait Deadlock" when two 4-Pod distributed training jobs are submitted to a cluster with 6 free GPU nodes.</summary>

Job A needs all 4 ranks before the `torchrun` rendezvous can proceed, and so does Job B. With 6 free nodes and the pod-by-pod default scheduler, 3 Pods of Job A and 3 of Job B land on the 6 nodes. Each job's 3 Pods idle at 0% GPU waiting for a 4th `Pending` rank. Neither can finish to free nodes and neither can start its 4th Pod, so the cluster's GPUs are deadlocked forever.
</details>

<details>
<summary>11. How does `Kueue` prevent gang-scheduling deadlocks without replacing `kube-scheduler`?</summary>

Kueue works at the Workload Admission layer above `kube-scheduler`:

1. Every submitted `Job`, `JobSet`, `PyTorchJob`, `MPIJob` or `RayJob` starts with `suspend: true` (or `schedulingGates` on its Pods), so zero Pods are created.
2. Kueue creates an internal `Workload` summing the whole job's resources (4 x 8 = 32 GPUs).
3. It admits the `Workload` only when the `ClusterQueue` (and its `Cohort`) have quota for all pods at once. Admission sets `suspend: false` and injects `ResourceFlavor` nodeSelectors and tolerations.
4. All 4 Pods are then created and scheduled by the standard `kube-scheduler` without competing against non-admitted jobs. If any pod fails to become Ready in time, `waitForPodsReady` evicts and re-queues the whole workload.
</details>

<details>
<summary>12. In `Kueue`, explain how `ResourceFlavor`, `LocalQueue`, `ClusterQueue`, and `Cohort` (`nominalQuota`, `borrowingLimit`, `lendingLimit`) work together.</summary>

A `ResourceFlavor` (`h100-ondemand`, `h100-spot`, `l4-infer`) defines a hardware tier by node labels and taints.

A `LocalQueue` is namespaced (`research-ns/research-gpu`), the name developers put in job labels (`kueue.x-k8s.io/queue-name: research-gpu`), and points to a `ClusterQueue`.

A `ClusterQueue` is cluster-scoped (`research`) and holds the quotas per `ResourceFlavor`:
- `nominalQuota: 128`: the team's guaranteed baseline.
- `borrowingLimit: 64`: the most extra GPUs it can borrow from idle peers in the `Cohort` (up to 128 + 64 = 192).
- `lendingLimit: 32`: the most idle GPUs of its `nominalQuota` that others may borrow.

The `Cohort` (`gpu-fleet`) links several `ClusterQueue`s so team A can burst onto team B's idle GPUs. When team B submits, `reclaimWithinCohort: Any` preempts team A's borrowed workload at whole-job granularity and B reclaims its `nominalQuota`.
</details>

<details>
<summary>13. Compare `Kueue` and `Volcano` for batch GPU scheduling.</summary>

Kueue (SIG Scheduling) is a Kubernetes-native queueing and quota controller that works with the standard `kube-scheduler`, the Cluster Autoscaler (`ProvisioningRequest`), `Job`, `JobSet`, the Kubeflow Training Operator and KubeRay. It is lightweight and non-intrusive, with Topology-Aware Scheduling (`TAS`) and multi-cluster dispatch (`MultiKueue`).

Volcano (CNCF) is a full replacement batch scheduler selected with `schedulerName: volcano`, with its own `PodGroup`, `Queue` and `vcjob` CRDs. Its action pipeline runs `enqueue -> allocate -> preempt -> reclaim -> backfill`, with DRF (Dominant Resource Fairness), gang scheduling and network-topology awareness via `HyperNode`.
</details>

<details>
<summary>14. Why does `kubelet`'s `Topology Manager` (`single-numa-node`) sometimes reject Pods *after* `kube-scheduler` binds them, and what two mechanisms make `kube-scheduler` NUMA-aware?</summary>

`Node.status.allocatable` reports only node-wide totals (64 CPUs, 512Gi, 8 GPUs across 2 NUMA sockets). If NUMA 0 has 4 free CPUs and 0 free GPUs while NUMA 1 has 0 free CPUs and 4 free GPUs, the scheduler sees 4 CPUs and 4 GPUs free and binds the Pod, then `kubelet` rejects it with `TopologyAffinityError`.

Two fixes give per-NUMA visibility: (1) the `NodeResourceTopology` (`NRT`) CRD and the `NodeResourceTopologyMatch` plugin, where the NFD Topology Updater publishes per-zone free CPU, memory and devices and the plugin filters on them; (2) Dynamic Resource Allocation (`DRA`, `resource.k8s.io`).
</details>

<details>
<summary>15. How does Dynamic Resource Allocation (`DRA`: `ResourceSlice`, `DeviceClass`, `ResourceClaim`, `ResourceClaimTemplate`) work in `kube-scheduler`?</summary>

The node's DRA driver (`nvidia-dra-driver-gpu`) publishes `ResourceSlice` objects describing every physical GPU, MIG slice and NIC with attributes such as `productName`, `memory`, `pcieRoot`, `numaNode`, `nvlinkDomain`.

A workload references a `ResourceClaimTemplate` using CEL expressions (`device.attributes['gpu.nvidia.com'].productName == 'NVIDIA H100 80GB HBM3'`) and `constraints` (`matchAttribute: "resource.kubernetes.io/pcieRoot"`). The built-in `DynamicResources` plugin evaluates the selectors and constraints against the `ResourceSlice`s and selects both the node and the exact devices before binding.
</details>

<details>
<summary>16. How does `Kueue` Topology-Aware Scheduling (`TAS`) or rack/block node labeling keep multi-node training jobs within a single InfiniBand leaf switch or NVLink domain?</summary>

Nodes are labeled with their fabric hierarchy (`cloud.google.com/gce-topology-block`, `topology.example.com/ib-leaf: leaf-03`, `topology.example.com/rack: rack-07`, `nvidia.com/nvlink-CliqueId`). When Kueue admits a 16-node `JobSet` or `PyTorchJob` requesting `TAS` (`kueue.x-k8s.io/podset-required-topology: "topology.example.com/ib-leaf"`), it checks free capacity grouped by topology domain and pins all 16 Pods to one leaf switch or the smallest set of racks, so NCCL all-reduce stays 1 hop inside a leaf rather than crossing spine links.
</details>

<details>
<summary>17. What does `percentageOfNodesToScore` in `KubeSchedulerConfiguration` do on a 5,000-node cluster?</summary>

Running `Filter` and `Score` over all 5,000 nodes for every Pod would limit throughput. With `percentageOfNodesToScore` set (for example `50`, or an adaptive value dropping to `5`–`10%` on huge clusters), the scheduler iterates nodes round-robin across zones, stops filtering once it finds that many feasible nodes (minimum 100), and scores only that subset. The next Pod resumes where the scan left off, so every node is covered fairly.
</details>

<details>
<summary>18. Why is running two separate scheduler binaries (e.g., `kube-scheduler` and a second custom scheduler) over the SAME set of nodes dangerous, and how do Scheduler Profiles avoid it?</summary>

`kube-scheduler` keeps an in-memory optimistic cache (updated by `Reserve`) during its serial cycle and writes `Binding`s asynchronously. Two scheduler processes do not share that cache, so both can assign two 8-GPU Pods to the same 8-GPU node, a race that makes `kubelet` reject one with `OutOfnvidia.com/gpu`.

Scheduler Profiles (`default-scheduler`, `gpu-binpack`) live inside one `KubeSchedulerConfiguration` process, so workloads can use different scoring strategies (`LeastAllocated` or `MostAllocated`) while sharing one node cache with no races.
</details>

<details>
<summary>19. How do you read a multi-reason `FailedScheduling` event message (`0/20 nodes are available: 8 Insufficient nvidia.com/gpu, 6 node(s) had untolerated taint, 10 node(s) didn't match Pod's node affinity`)?</summary>

Each plugin rejecting a node in `Filter` increments its own counter, and one node can be rejected by several, which is why 8 + 6 + 10 = 24 > 20.

1. Check `nodeAffinity`/`nodeSelector` (`10 node(s) didn't match`) and `untolerated taint` (`6 node(s)`) to see which pool the Pod actually targeted: here an 8-node GPU pool, while 12 other nodes belong to CPU or other pools.
2. Within the 8 target-pool nodes, all failed with `Insufficient nvidia.com/gpu`, so the pool is full or fragmented.
</details>

<details>
<summary>20. When should you run the Kubernetes `Descheduler` on an AI cluster, and which workloads must be excluded from it?</summary>

The Descheduler runs as a periodic Job or Deployment and evicts Pods whose placement has drifted from optimal, for example consolidating fragmented nodes (`LowNodeUtilization`, `RemovePodsHavingTooManyRestarts`, `RemovePodsViolatingNodeTaints`, `RemovePodsViolatingTopologySpreadConstraint`). Enable it for stateless microservices, web gateways and multi-replica inference `Deployment`s protected by a `PodDisruptionBudget`.

Strictly exclude batch and distributed GPU training Pods (`descheduler.alpha.kubernetes.io/evict: "false"` or a priority or namespace exclusion): evicting one running Pod restarts an entire multi-node training step.
</details>


## 5.23 Autoscaling: HPA, VPA, KEDA and the cluster autoscaler

### 1. Layers of autoscaling

![Layers of autoscaling](/img/linux-prelims/81a-k8s-autoscaling-layers.jpg)

*Figure: HPA, VPA, node autoscaling and KEDA, and how they interact.*

A scaling decision passes through several layers before it helps anyone, and each layer works at its own speed. HPA reacts in seconds to minutes. Image pull and model load take minutes. Node provisioning takes minutes in the cloud and hours on hardware, and scale-down stays conservative on purpose. Replicas that the nodes cannot hold simply become Pending pods, so the layers have to be designed together.

One spike, start to finish: traffic doubles, the metric reaches the HPA after a short delay, and the HPA asks for more replicas. The new pods cannot be scheduled because the GPU nodes are full, so they sit Pending. The Cluster Autoscaler sees them and asks the cloud for a node. The node boots, installs drivers and joins. The scheduler places the pods. Only then does the replica pull its image, load weights and pass readiness. Each step is reasonable; together they explain why a spike can take many minutes to clear while every component works.

Before tuning one layer, check whether the layers around it keep pace. A fast HPA with a slow node layer produces Pending pods. A fast node layer with a slow model load produces idle GPUs waiting for weights.

#### When not to autoscale

Autoscaling adds a system you must set up, watch and tune. If traffic is steady, size for the busy hours and leave it. If load is predictable (same hours every day), scheduled manual changes may cost little. A good test: who will look at the scaling graphs when something goes wrong? If nobody, the autoscaler will eventually surprise you.

### 2. Horizontal Pod Autoscaler (HPA)

#### Controller and algorithm

The HPA controller runs inside `kube-controller-manager` and checks metrics every 15 s by default (`--horizontal-pod-autoscaler-sync-period`). Each cycle it reads metrics, computes the desired replica count and writes it to the `scale` subresource of the target (Deployment, StatefulSet, ReplicaSet, or any CRD with scale).

`desiredReplicas = ceil(currentReplicas × currentMetricValue / targetMetricValue)`

Two replicas at twice the target need four. Four replicas at the target stay at four. The ceiling means a fraction of a replica becomes a whole pod.

Details that matter:

- With several metrics, HPA computes each and uses the **largest** result.
- A ±10% tolerance band (`--horizontal-pod-autoscaler-tolerance` 0.1) stops jitter, the replica count bouncing by one pod.
- Unready pods are excluded. Missing metrics count as 0% for scale-up and 100% for scale-down, so it never adds or removes capacity on a guess.
- `--horizontal-pod-autoscaler-cpu-initialization-period` (5 min) and the initial readiness delay keep warm-up CPU from being read as load.
- The result is clamped to `minReplicas` / `maxReplicas` and obeys `behavior` policies.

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

The three metrics each give an answer and HPA keeps the largest. `scaleUp` may double per minute or add four pods, whichever is larger. `scaleDown` looks back ten minutes and removes at most ten percent per two minutes.

#### Metric types

| Type | Source API | Example |
|---|---|---|
| **Resource** | `metrics.k8s.io` (metrics-server) | CPU/memory utilisation (relative to **requests**) or average value |
| **ContainerResource** | `metrics.k8s.io` per container | Scale on the app container only, ignoring sidecars |
| **Pods** | `custom.metrics.k8s.io` (Prometheus Adapter, KEDA) | Per-pod `requests_in_flight` |
| **Object** | `custom.metrics.k8s.io` for one object | Ingress `requests_per_second` |
| **External** | `external.metrics.k8s.io` (KEDA, cloud adapters) | SQS queue length, Pub/Sub backlog |

Utilisation metrics need **requests set** on all containers, because HPA computes percentages of requests. Memory is a poor scaling signal: a heap grown in a busy hour is often kept after the traffic is gone, so HPA keeps the replicas alive.

Freshness adds delay. Metrics-server scrapes about every 15 s; custom metrics add the Prometheus scrape interval (15-30 s) plus adapter delay. Load-to-new-replica lag is often 30-90 s plus pod startup. Measure it once; it is the floor on how fast you can react.

#### Behaviour tuning

- Scale up fast, scale down slowly. A zero scale-up window with generous policies brings capacity quickly. A scale-down window of 5-15 minutes avoids flapping and churn of expensive-to-start GPU servers. `selectPolicy: Disabled` freezes one direction.
- A stabilisation window is a rolling memory. For scale-down, HPA uses the highest recommendation over the window, so a brief dip does not remove replicas.
- `minReplicas` is the latency safety net (pays cold start up front). `maxReplicas` is the cost and capacity cap, tied to quotas and GPU availability.
- Readiness matters most. If a model takes 8 minutes to load, the metric stays high while pods start and HPA may overshoot. Mitigate with `behavior.scaleUp` rate limits, accurate startup/readiness probes, pre-warmed capacity, and scheduled scaling with KEDA cron.

For a GPU model server, measure readiness time first. It is how long a new replica is useless, and every other setting should be chosen with it in view.

### 3. Vertical Pod Autoscaler (VPA)

![Vertical Pod Autoscaler cheat sheet: components, update modes, boundaries, Off-mode recommendations, troubleshooting](/img/linux-prelims/82a-k8s-vpa.jpg)

*Figure: Vertical Pod Autoscaler at a glance: three components, update modes, boundaries, reading recommendations, caveats.*

Requests often drift from real usage. VPA adjusts requests and limits instead of the replica count. It lives in the kubernetes/autoscaler subproject and uses the `VerticalPodAutoscaler` CRD. It has three components:

- **Recommender** analyses historical and live usage and produces target, lower and upper bounds.
- **Updater** evicts pods whose requests deviate, to apply new values.
- **Admission controller** sets requests on new pods.

Because applying a change means evicting the pod, disruption matters for pods that cannot be interrupted.

Update modes: `Off` only recommends. `Initial` sets requests at pod creation. `Recreate`/`Auto` evict and recreate. `InPlaceOrRecreate` uses in-place resize (no restart where supported). `minAllowed`, `maxAllowed`, `controlledResources` and `controlledValues` (`RequestsOnly` or `RequestsAndLimits`) set boundaries, for example a floor for a model server that cannot start with less memory than its weights need.

Use recommendation mode to right-size services and data-prep jobs. Avoid `Auto` for GPU model servers: a restart costs minutes and weights dominate memory.

If HPA and VPA act on the same CPU or memory metric they fight. HPA on custom/external metrics with VPA on resources is fine: HPA answers how many copies, VPA how big each is.

VPA is also a cost lens: compare requests with usage (see 5.22) and bound results with `LimitRange`. Caveats: recommender history period, OOM events raising memory (a rare spike can inflate the recommendation), JVM and PyTorch memory behaviour, bursty workloads. Goldilocks from Fairwinds shows VPA recommendations per namespace. Start with `Off`.

#### Off mode as a tuning aid

Apps often reach production before anyone knows their real CPU and memory, so teams over-request and the cluster is poorly utilised. VPA in `Off` mode studies real traffic and recommends values without changing or evicting anything; engineers set requests by hand. Run `kubectl describe vpa <name>` and read `Status`:

```
Recommendation:
  Container Recommendations:
    Container Name: coredns
      Lower Bound:     { Cpu: 25m,  Memory: 262144k }
      Target:          { Cpu: 25m,  Memory: 262144k }
      Uncapped Target: { Cpu: 25m,  Memory: 262144k }
      Upper Bound:     { Cpu: 427m, Memory: 916943343 }
```

Use `Target` as the baseline request. A wide gap between lower and upper bound means an uneven workload; understand why before choosing. `Uncapped Target` shows what the recommender would pick without your `minAllowed`/`maxAllowed`.

### 7. Troubleshooting

| Symptom | Likely cause | Check/fix |
|---|---|---|
| HPA `<unknown>` metric / `FailedGetResourceMetric` | metrics-server missing/unhealthy, no CPU requests, kubelet cert issues | `kubectl top pods`, metrics-server logs, set requests |
| HPA not scaling despite load | Metric below target, tolerance band, readiness delay, `maxReplicas` hit, pods unready | `kubectl describe hpa` conditions/events, raw metrics, behaviour policies |
| Flapping | Short scale-down window, noisy metric, readiness lag | Increase stabilisation, smooth metric (`avg_over_time`), widen target |
| Scale-up creates Pending pods | No node capacity; CA disabled; quota | `kubectl get pods -o wide`, CA logs/status ConfigMap, quotas/Kueue |
| CA won't scale up | Pod fits no node group template (GPU label/taint mismatch), group at max, CA lacks permissions, `unregistered` nodes | `kubectl -n kube-system logs deploy/cluster-autoscaler`, `kubectl get cm cluster-autoscaler-status -o yaml` |
| CA won't scale down | Blocking pods (local storage, PDB, annotations), utilisation above threshold, recently added | CA logs "cannot be removed"; add `safe-to-evict`, adjust thresholds |
| Karpenter launches wrong instance | Requirements too loose; spot interruptions | Tighten requirements, set limits, capacity-type |
| Over-scaling inference | HPA reacts to queue spikes faster than model start; double counting across replicas | Cap scale-up rate, per-replica metric, pre-warm |
| Costs unexpectedly high | High `minReplicas`, no scale-down, idle node pools, spot fallback to on-demand | Dashboards for replicas/nodes vs load, budgets, schedules |
| VPA evicting pods repeatedly | Auto mode with fluctuating recommendations | Use Off/Initial; set bounds; PDBs |
| KEDA not scaling from zero | Trigger auth, scaler errors, wrong namespace, existing HPA on same target | `kubectl describe scaledobject`, operator logs; remove duplicate HPAs |

Find the cause before changing a threshold, because a threshold change can hide the real fault. Flapping example: first plot the metric alone to see if it is noisy, then check new-pod readiness time (a slow pod keeps the metric high while it starts), then check the scale-down window. Only then smooth the metric or widen the target.

### 9. Common mistakes

- Autoscaling GPU model servers on CPU or GPU utilisation alone, ignoring queue depth and KV-cache.
- No resource requests, so HPA and CA have nothing to compute with; HPA and VPA fighting over CPU or memory.
- Scale-down windows too short for slow-start workloads, or `minReplicas: 0` for latency-critical GPU services.
- Assuming node autoscaling is fast and guaranteed for GPUs, with `maxReplicas` above real capacity: pods sit Pending.
- PDBs, local storage or unannotated pods block the CA, then the CA gets blamed. Fix the blocker.
- Karpenter consolidation disrupting training because `do-not-disrupt` was forgotten.
- HPA for training jobs, or elastic training without checkpointing and rendezvous support.
- No quotas or budgets: an autoscaler with no ceiling is a blank cheque.
- Ignoring metrics pipeline lag, or adapters that are not highly available (when the adapter dies, HPA freezes).
- Testing only with uniform synthetic prompts; real traffic mixes short and long prompts.

### 10. Interview angles

- How does the HPA compute desired replicas? What are stabilisation windows and tolerance?
- What metrics would you autoscale an LLM inference deployment on, and why not GPU utilisation?
- HPA vs VPA vs KEDA vs cluster autoscaler vs Karpenter: roles and interaction?
- How do you handle slow model start times in autoscaling?
- Why does the cluster autoscaler fail to scale down? How do you fix it?
- How do you scale node pools for multi-node training jobs that need all-or-nothing capacity?
- Scale to zero for GPU services: pros, cons, mitigations?
- How would you design autoscaling and cost controls for a shared GPU inference platform?

For the last one, go through the layers in order: signal, pod layer, node layer, cost guardrails, naming one failure mode per layer.

### Checkpoint questions (20)

<details>
<summary>1. State the core HPA replica formula, and explain how HPA handles (a) the ±10% tolerance band and (b) multiple metrics.</summary>

- **Formula:** `desiredReplicas = ceil(currentReplicas * (currentMetricValue / targetMetricValue))`
- **Tolerance (`--horizontal-pod-autoscaler-tolerance=0.1`):** if the ratio is between **0.90 and 1.10**, no change is made, which stops one-pod jitter.
- **Multiple metrics:** HPA computes the formula for each metric in `spec.metrics[]` and takes the **maximum**.
</details>

<details>
<summary>2. Why does `kubectl get hpa` show `<unknown>/60%` for CPU, and what two things must be present for `type: Resource` CPU scaling to work?</summary>

1. **metrics-server (`metrics.k8s.io/v1beta1`) installed and healthy.** Check with `kubectl top pods`.
2. **Every container in the target pod declares `resources.requests.cpu`.** Utilisation is usage divided by request; with no request there is no denominator, so HPA reports `<unknown>`. The exception is `ContainerResource`, scoped to one container.
</details>

<details>
<summary>3. In HPAv2 `spec.behavior`, how do `scaleUp.policies` (`selectPolicy: Max`) and `scaleDown.stabilizationWindowSeconds: 600` work?</summary>

- **scaleUp:** with 4 replicas, `Percent: 100` allows 8 and `Pods: 4` allows 8 per 60 s. `Max` takes the larger step, still capped at +100% per minute, so a queue spike cannot spawn 40 replicas while new pods are still loading weights.
- **scaleDown window 600 s:** HPA keeps every recommendation from the past 10 minutes and picks the **highest**, so replicas go away only after traffic stays low for a full 10 minutes.
</details>

<details>
<summary>4. Why is `DCGM_FI_DEV_GPU_UTIL` often misleading for autoscaling an LLM inference server, and what should you use instead?</summary>

It measures the share of time at least one CUDA kernel was running, not how full the batch is. Continuous batching runs decode iterations back to back even for one user, so it can read 90-100% with one or two users while most KV-cache and throughput is free.

Use instead:
1. **Waiting queue depth per replica** (`vllm:num_requests_waiting`, Triton `nv_inference_pending_request_count`), for example 1-5 per pod.
2. **KV-cache utilisation** (`vllm:gpu_cache_usage_perc`), scale up above about 75-80%.
3. **In-flight concurrency per replica** (`vllm:num_requests_running`).
</details>

<details>
<summary>5. What are the three Kubernetes Metrics APIs, and which component serves each?</summary>

1. **`metrics.k8s.io`**: metrics-server. Current pod/node CPU and memory; feeds `kubectl top` and HPA `Resource`/`ContainerResource`.
2. **`custom.metrics.k8s.io`**: prometheus-adapter (or Datadog/custom adapter). Metrics tied to a Kubernetes object, such as `Pods` or `Object` metrics.
3. **`external.metrics.k8s.io`**: KEDA's metrics apiserver, prometheus-adapter or a cloud adapter. Metrics from outside Kubernetes (Kafka lag, SQS length, Pub/Sub backlog).
</details>

<details>
<summary>6. What are the three VPA components and its four `updateMode` values?</summary>

- **Components:** `vpa-recommender` (computes `target`, `lowerBound`, `upperBound`, `uncappedTarget` from usage history), `vpa-updater` (evicts pods needing resize in `Recreate`/`Auto`), `vpa-admission-controller` (mutating webhook that sets requests on new pods).
- **Modes:** **`Off`** (recommendations only, safest, most used in production), **`Initial`** (set at creation only), **`Recreate`/`Auto`** (evict and recreate), **`InPlaceOrRecreate`** (resize cgroups in place when possible).
</details>

<details>
<summary>7. Why must you NEVER run HPA and VPA (`Auto`/`Recreate`) on the same CPU or memory metric?</summary>

When load rises, HPA adds replicas while VPA evicts pods to give each a larger request. A larger request lowers the usage-to-request percentage HPA sees, so HPA scales back down, and the two oscillate. Use VPA in `Off` mode (or for memory only) and pair HPA with custom/external metrics such as queue depth or RPS.
</details>

<details>
<summary>8. How does KEDA achieve scale-to-zero when HPA has a minimum of 1 replica?</summary>

HPA cannot go to 0 by default (`0 * ratio = 0`; only the `HPAScaleToZero` gate allows it for object/external metrics). KEDA splits the work:
1. **0 to 1 (activation) is owned by `keda-operator`.** It polls the trigger (Kafka, SQS, Prometheus, Cron). When all triggers stay below `activationThreshold` for `cooldownPeriod` (default 300 s) it scales to 0; when one becomes active it scales 0 to 1.
2. **1 to N is owned by the KEDA-managed HPA**, scaling up to `maxReplicaCount` through KEDA's external metrics server.
</details>

<details>
<summary>9. When should you use KEDA's `ScaledJob` instead of `ScaledObject` for GPU workloads?</summary>

- **`ScaledObject`** scales a long-running Deployment/StatefulSet. It suits online inference servers and fast queue consumers.
- **`ScaledJob`** creates one `Job` pod per queued item, up to `maxReplicaCount`. It suits long batch GPU tasks (20-minute transcode, batch OCR, Whisper per SQS message). Scaling a Deployment down mid-task would kill a worker 18 minutes into a 20-minute job; each Job pod runs to completion and exits cleanly.
</details>

<details>
<summary>10. How does Knative Serving / KServe serverless mode handle requests while a scaled-to-zero GPU model server cold-starts?</summary>

With a plain Deployment at 0 replicas the `EndpointSlice` is empty, so requests fail with connection refused or 503. Knative routes traffic through its **Activator** when a revision is at 0. The activator holds the first request in memory and triggers the autoscaler (KPA) to start a vLLM pod. Once the pod is ready, the activator forwards the held request, so it is not dropped.
</details>

<details>
<summary>11. What triggers the Cluster Autoscaler to scale UP, and what do its five `expander` strategies do?</summary>

- **Trigger:** never node utilisation. Only unschedulable pods (Pending with `FailedScheduling` for insufficient resources) where a simulated node from a node group would pass the scheduler filters.
- **Expanders** (when several groups fit): `random` (default); `least-waste` (least idle CPU/memory); `most-pods`; `price` (cheapest); `priority` (ConfigMap `kube-system/cluster-autoscaler-priority-expander`, good for GPU: reserved first, then spot, then on-demand burst).
</details>

<details>
<summary>12. When does the Cluster Autoscaler scale DOWN a node, and what five things block it?</summary>

A node is a candidate when its CPU, memory and GPU requests stay below `--scale-down-utilization-threshold` (default 0.5) for `--scale-down-unneeded-time` (default 10m) and all movable pods can be simulated onto other nodes. Blockers:
1. Pod annotation `cluster-autoscaler.kubernetes.io/safe-to-evict: "false"`.
2. Local storage (`emptyDir`/`hostPath`) unless `safe-to-evict: "true"` or `--skip-nodes-with-local-storage=false`.
3. A PDB with `disruptionsAllowed == 0`.
4. A standalone pod with no controller, or a non-DaemonSet kube-system pod without a PDB (with `--skip-nodes-with-system-pods=true`).
5. Hard affinity/anti-affinity that fits no other node.
</details>

<details>
<summary>13. Walk through the `cluster-overprovisioner` ("pause pod") pattern.</summary>

New GPU VMs take 5-15 minutes, which breaks latency SLOs if you wait for Pending pods.
1. Create a `PriorityClass` `overprovisioning` with a negative value (`-10`).
2. Deploy `registry.k8s.io/pause` pods with that class and requests equal to one or two warm GPU nodes (`nvidia.com/gpu: 8`).
3. In steady state they occupy a warm, initialised GPU node.
4. When HPA scales a real inference Deployment, the scheduler preempts the pause pod and places the real pod on the warm node at once.
5. The preempted pause pod goes Pending, which triggers the CA to provision a new buffer node in the background for the next spike.
</details>

<details>
<summary>14. How does Karpenter differ from the Cluster Autoscaler, and why set `karpenter.sh/do-not-disrupt: "true"` on GPU training pods?</summary>

- **CA** works on pre-created fixed-shape node groups (ASGs/MIGs).
- **Karpenter** has no node groups. It watches Pending pods and calls cloud fleet APIs (`CreateFleet`) to launch the best mix of instance types, sizes, zones and capacity types, per a declarative `NodePool` and `EC2NodeClass`.
- **Why `do-not-disrupt`:** Karpenter constantly consolidates (`WhenEmptyOrUnderutilized`), replacing nodes or packing pods onto fewer ones. Consolidating a node running a multi-node training job evicts a rank and restarts the step. Set the annotation on training pods, or `consolidationPolicy: WhenEmpty` on the training NodePool.
</details>

<details>
<summary>15. Why does reactive CA scale-up fail for multi-node GPU training in scarce regions, and how do `ProvisioningRequest` + Kueue solve it?</summary>

A 16-node (128-GPU) job in a region with only 10 H100 VMs free: reactive CA provisions 10 (billing about $80/hour each), the other 6 fail with `InsufficientInstanceCapacity`, and the job cannot start, so 10 expensive nodes idle.

With **`ProvisioningRequest`** (`autoscaling.x-k8s.io`) behind a Kueue `AdmissionCheck` (for example GKE Dynamic Workload Scheduler), Kueue keeps the job suspended (0 pods, 0 VMs billed), requests all 16 nodes atomically, and admits the job only when the provider guarantees all 16.
</details>

<details>
<summary>16. What causes slow-start HPA overshoot on a 70B model that takes 6 minutes to load, and what three settings prevent it?</summary>

HPA scales 4 to 8 at T=0, but the new pods spend minutes loading 140 GB of weights (`Ready=False`). Traffic still hits the original four, so the metric stays high. If `scaleUp` is unthrottled, later cycles scale 8 to 16 to 32, far beyond demand.

Prevent it with:
1. **Rate-limit `behavior.scaleUp.policies`** to the startup time (for example +50% or +4 pods per 300 s).
2. **Accurate `startupProbe`/`readinessProbe`**, and scale on average queue depth per ready pod, not an un-normalised sum.
3. **Faster cold start:** pre-pulled images, local NVMe or parallel-FS weight caches, KEDA `cron` pre-warming before known peaks.
</details>

<details>
<summary>17. How do you combine KEDA `cron` and `prometheus` triggers on one `ScaledObject` for predictable weekday surges?</summary>

KEDA evaluates all triggers and scales to the **maximum** desired count. Example: a `prometheus` trigger on `vllm:num_requests_waiting > 5` plus a `cron` trigger from `0 8 * * 1-5` to `0 20 * * 1-5` with `desiredReplicas: "8"`.
- At 08:00 weekdays the cron trigger sets a floor of 8 warm replicas before users arrive.
- If traffic needs 16, HPA scales to 16; the pool stays at 8 or more until 20:00.
- After 20:00 cron deactivates, so the pool can drop to `minReplicaCount` overnight.
</details>

<details>
<summary>18. What happens to an HPA-managed Deployment if `metrics-server` or `prometheus-adapter` goes down?</summary>

HPA fails safe and freezes the replica count (`ScalingActive=False`, `FailedGetResourceMetric`/`FailedGetPodsMetric`). It will not scale down, so an outage never removes serving capacity, but it also cannot scale up for new bursts. Run metrics-server and the adapter with 2 or more HA replicas, and alert on `kube_horizontalpodautoscaler_status_condition{condition="ScalingActive", status="false"} == 1`.
</details>

<details>
<summary>19. Why does GitOps (Argo CD / Flux) revert HPA-scaled replicas to the number in Git, and how do you fix it?</summary>

If Git says `spec.replicas: 2` and HPA scaled the live Deployment to 12, the next sync sees a diff and scales back to 2, causing an outage. Fix both:
1. **Omit `spec.replicas` from the Deployment YAML in Git**; let `HPA.spec.minReplicas` set the floor.
2. **Tell Argo CD to ignore the field:** `ignoreDifferences: [{group: "apps", kind: "Deployment", jsonPointers: ["/spec/replicas"]}]`.
</details>

<details>
<summary>20. How does KubeRay autoscale a RayCluster or RayService?</summary>

It does not use a standard HPA. A Ray Autoscaler sidecar in the head pod:
1. Watches logical resource demand in the Ray scheduler (`ray.remote` tasks/actors requesting `num_gpus=1`, placement groups).
2. When pending demand exceeds worker capacity, patches `workerGroupSpecs[].replicas` on the `RayCluster` CRD within `minReplicas`..`maxReplicas`.
3. `kuberay-operator` creates the worker pods, which may trigger the Cluster Autoscaler or Karpenter for new GPU nodes. A worker idle for `idleTimeoutSeconds` is drained and removed.
</details>
