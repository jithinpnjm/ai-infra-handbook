---
id: "tr-k8s-05"
title: "Scheduling and autoscaling"
sidebar_label: "5. Scheduling and autoscaling"
sidebar_position: 5
description: "How the scheduler places pods, affinity, taints, priority and preemption, GPU scheduling, HPA, VPA, KEDA, cluster autoscaling and Karpenter, with console troubleshooting cases."
---

# Scheduling and autoscaling

Pods wait in the cluster until a node can run them, and the number of pods changes with load. This chapter covers both sides. The scheduler decides where a pod runs. The autoscalers decide how many pods and nodes exist. A pod that stays Pending usually breaks one of the placement rules in the first part. A service that does not grow under load usually has a problem with one of the signals in the autoscaling part. Each part starts with plain definitions, then the theory, then the depth that an interview round asks for.

## 5.18 Scheduling in depth: kube-scheduler, affinity, taints, priority and preemption

### Basics before you start

In simple words, the scheduler is the part of Kubernetes that picks a node for each new pod. A node is a machine, real or virtual, that runs pods. A pod with no node yet is Pending. Pending is not a crash. It means the cluster has not found a home for the pod yet.

A few terms come up in this part.

- Node. A machine in the cluster. It reports how much it can give to pods, called allocatable.
- Request. The amount of CPU, memory or GPU that a container reserves. The scheduler uses requests to decide where a pod fits.
- Limit. The most a container may use while it runs.
- Label. A key-value tag on an object, such as `zone=a`. Selectors and affinity rules read labels.
- Taint. A mark on a node that keeps pods away unless they carry a matching toleration.
- Priority. A number that says which pod matters more when room is short.
- Event. A short message that the cluster records about an object, such as why a pod is Pending.

A tiny example: a pod asks for one GPU, and every GPU in the cluster is already in use. The scheduler leaves the pod Pending and writes an event that says `Insufficient nvidia.com/gpu`. The pod waits until a GPU frees up.

### 1. The scheduler's job and model

#### Basics before you start

In simple words, the scheduler looks at each new pod and picks one node for it. It works in steps. Filter removes the nodes that cannot run the pod. Score ranks the nodes that are left. Bind writes the choice into the cluster.

A tiny example: a pod needs 2 CPUs. Node A has only 1 free CPU, so Filter removes it. Nodes B and C have room, so Score ranks them. Bind writes the winner into the pod's record.

#### How the scheduler decides

The scheduler finds a node for every pod with no `spec.nodeName`, then writes that choice back as a binding. It reasons over the API server's view: each Node's `allocatable` resources, the requests of pods already placed, labels, taints, volumes and policies. It does **not** see actual utilisation unless a plugin adds that view. It works from paperwork (requests and labels), not from the floor (real GPU usage). Its view of network proximity stops at what labels say, and of GPU health at what device plugins, labels and taints expose.

It works on **one pod at a time** against a snapshot of the cluster and has no notion of a job made of many pods unless a plugin supplies one. Follow one pod asking for one GPU. The queue hands it over. Filter rejects every node with no free GPU. Score ranks the rest. Reserve records the choice. Bind writes it to the API server.

- **Queue.** Sorted by `QueueSort` (priority first, arrival time second). A pod that fails goes to the unschedulable pool with the plugins that rejected it, and is retried when an event those plugins care about happens (node added or changed, pod deleted, PVC bound) or after `podMaxInUnschedulablePodsDuration` (5 min). Backoff grows to a maximum of 10 s by default.
- **Filter** removes nodes that cannot run the pod. The filter plugins include `NodeResourcesFit` (requests vs allocatable minus assigned), `NodePorts`, `NodeAffinity`/`NodeSelector`, `TaintToleration`, `InterPodAffinity` (hard rules), `PodTopologySpread` (hard constraints), the volume plugins (`VolumeBinding`, `VolumeZone`, `VolumeRestrictions`, `NodeVolumeLimits`), `NodeUnschedulable` (cordoned nodes), `NodeName`, `DynamicResources` (DRA), and custom plugins. In big clusters only a fraction of nodes may be examined (`percentageOfNodesToScore`).
- **PostFilter** runs when no node passes. Its default plugin, `DefaultPreemption`, tries to free room by evicting lower-priority pods (see the priority and preemption part below).
- **Score** ranks feasible nodes 0 to 100 with weights. The scoring plugins are `NodeResourcesFit` (`LeastAllocated` by default, `MostAllocated` for bin-packing, `RequestedToCapacityRatio` for custom curves), `NodeResourcesBalancedAllocation`, `ImageLocality`, `InterPodAffinity` and `NodeAffinity` (preferred rules), `TaintToleration` (fewer intolerable `PreferNoSchedule` taints), `PodTopologySpread` (soft rules), and `VolumeBinding`. The highest total wins, and ties are broken randomly.
- **Reserve** records the placement in the scheduler cache, so the next pod sees it. **Permit** can hold the pod waiting. Coscheduling and gang plugins wait here until the whole group can be placed. **Bind** writes the Binding asynchronously. On failure, `Unreserve` rolls back.

Behaviour is set in `KubeSchedulerConfiguration`, which defines profiles. A profile is a named scheduler with its own plugin set, weights and arguments. A pod selects one with `pod.spec.schedulerName`. The same configuration sets `percentageOfNodesToScore`, `parallelism`, leader election and extenders (webhooks, deprecated in favour of plugins). The example has a `gpu-binpack` profile that uses `MostAllocated` to fill nodes before it opens new ones, and a spreading `default-scheduler`.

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

Running several independent schedulers over overlapping nodes causes races. Profiles inside one scheduler share its cache. Before you deploy a second scheduler, check whether a profile in the existing one can do the job.

### 2. Resource fit, requests, limits and quotas

#### Basics before you start

In simple words, a request is the amount a container reserves, and a limit is the most it may use. The scheduler looks only at requests when it places a pod. The kubelet enforces limits while the pod runs. Allocatable is what a node can give to pods after the system keeps its share.

A tiny example: a node has 64 CPUs allocatable. Its pods request 60 CPUs in total. A new pod that asks for 8 CPUs stays Pending with `Insufficient cpu`, even when the CPUs are idle, because the requests are already spent.

#### Resource fit and accounting

The scheduler does not look at what a pod uses now. It adds up the `requests` of pods already assigned to a node, including ones still starting. It compares that sum with the node's `allocatable` capacity, which is what the node reports as free for pods. Requests are seat reservations. A reserved seat counts against capacity whether or not the passenger has boarded.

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

#### ResourceQuota and LimitRange

A ResourceQuota caps what a namespace may ask for in total. A LimitRange sets defaults and bounds for each pod or container, so a pod that omits its requests still gets sane values. The two work together. Once a quota covers CPU or memory, every pod in that namespace must set requests, or a LimitRange must supply them. Otherwise the API server rejects the pod at create time.

```yaml
apiVersion: v1
kind: ResourceQuota
metadata: { name: team-a-gpu, namespace: team-a }
spec:
  hard:
    requests.nvidia.com/gpu: "16"        # 16 GPUs for the whole namespace
    pods: "50"
---
apiVersion: v1
kind: LimitRange
metadata: { name: defaults, namespace: team-a }
spec:
  limits:
    - type: Container
      defaultRequest: { cpu: 500m, memory: 1Gi }
      default: { cpu: "2", memory: 4Gi }
      max: { cpu: "32", memory: 256Gi }
```

A quota problem does not show up as Pending. The API server refuses the object, and the error reads `exceeded quota`. A pod that exists but never starts is a scheduling problem, which is the Pending case below.

#### Fragmentation

**Fragmentation** is the subtle one. 64 GPUs free as 4 per node cannot run an 8-GPU pod. Fixes include a bin-packing profile (`MostAllocated`) for GPU nodes with homogeneous pools, scheduling large jobs first by priority, reserving whole nodes for multi-GPU jobs with taints or labels, descheduling by preemption or consolidation, and gang or queue systems that admit big jobs once capacity exists. Size GPU pools so that your largest job fits on one node.

### 3. Placement constraints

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

#### Pod affinity and anti-affinity

Two vLLM replicas on one node die together when it fails. Pod affinity attracts or repels pods relative to the topology domains of other pods. The `topologyKey` is a node label that defines the domain. `kubernetes.io/hostname` means one node, `topology.kubernetes.io/zone` means one zone, and a rack label means one rack.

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

Pod affinity is expensive, at O(pods × nodes) per cycle. Avoid cluster-wide `required` anti-affinity at thousands of nodes, and prefer `topologySpreadConstraints` when you want spreading. `namespaceSelector`, `matchLabelKeys` and `mismatchLabelKeys` refine the target set.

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

`maxSkew` bounds the difference in matching-pod counts between the most and least populated domains. With `maxSkew: 1`, no two domains differ by more than 1, like dealing cards to the emptiest seat. Use it for HA spreading across zones, nodes or racks, and combine hostname and zone constraints. `nodeAffinityPolicy` and `nodeTaintsPolicy` control whether non-matching nodes count as domains. Both spread mechanisms apply only to pods being scheduled now, not to running pods.

#### Taints and tolerations

A taint is a "staff only" sign on a door, and a toleration is the badge. The badge lets a pod through, but it does not make the pod walk through that door. A node selector or affinity does that. A taint has the form `key=value:effect`. `NoSchedule` stops new pods. `PreferNoSchedule` is a soft preference. `NoExecute` also evicts running pods that do not tolerate it, and `tolerationSeconds` limits how long they stay.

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

Common patterns include a dedicated GPU pool. That pool uses a taint plus a node label, and its workloads need the toleration and also a `nodeSelector` or affinity, because a toleration only permits. Other patterns are a per-tenant pool (`tenant=a`), a spot pool (only checkpointing workloads should tolerate it), and reserved system nodes. The `ExtendedResourceToleration` admission plugin adds tolerations automatically for pods that request `nvidia.com/gpu` on nodes tainted by that key.

#### Spreading replicas across failure domains

Three replicas in one zone all go down in a zone outage. Pod anti-affinity can prefer spreading, for example across zones by a `zone` node label.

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

That is only a preference, and it is overridden when the cluster is crowded. Anti-affinity can prefer a spread or require one replica per domain, but it cannot promise an even split. Topology spread constraints fill that gap. `maxSkew: 1` across zones by the `zone` label keeps the split even. With `whenUnsatisfiable: DoNotSchedule`, a pod that would break the rule stays pending.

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

If your app runs several instances, use one of these. Otherwise the scheduler may place every instance with no real failure tolerance.

### 4. Priority, preemption and disruption

#### Basics before you start

In simple words, priority says which pods matter most. Preemption means a more important pod removes a less important pod to get room. Disruption means a pod is stopped on purpose, for example during a node drain. A PodDisruptionBudget, or PDB, is a rule that limits how many pods of one app may be stopped on purpose at the same time.

A tiny example: a serving pod has priority 1000000, and a batch pod has priority 1000. When the GPUs are full, the serving pod may evict the batch pod. A PDB on the serving app stops a drain from taking down too many serving pods at once.

#### PriorityClass

Priority decides which pods matter most when the cluster is full. A `PriorityClass` gives a name to an integer. The first class below can preempt running pods, so it suits serving traffic that cannot wait. The second waits in the queue and never evicts anyone. It is a polite class for batch work.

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

A larger value means more important. The system classes `system-cluster-critical` (2000000000) and `system-node-critical` (2000001000) are reserved for core components, so keep user values well below them. At most one class may set `globalDefault: true`, which is the default for pods that name no class. With none, the default is 0.

Priority does three separate jobs. It orders the scheduling queue, it decides which pods become preemption victims, and it influences the node-pressure eviction order (after QoS and over-request, as described in the requests section above). When a priority change seems to have no effect, check which of the three you expected it to change.

#### Preemption

**Preemption** happens in PostFilter when a high-priority pod fits on no node. The scheduler simulates removing lower-priority pods on candidate nodes. It respects PodDisruptionBudgets on a best-effort basis and allows for graceful termination. It picks the candidate that needs the fewest victims. The ranking is fewest PDB violations, then lowest highest-victim priority, then fewest victims, then latest start time. It sets `status.nominatedNodeName` and deletes the victims, which finish their grace periods. The preemptor schedules once resources free up, although other pods may take the room in the meantime. A pod with `preemptionPolicy: Never` moves ahead in the queue but never evicts anyone.

Pitfalls:

- **Cascades**: a victim is rescheduled, and it may preempt others in turn.
- **Training jobs**: killing one pod of a synchronous 64-pod job idles every other rank until a replacement arrives. Give training pods non-preemptible, higher or equal priority within their tier. Or use queue-level preemption, where Kueue preempts whole workloads and is checkpoint-aware. Make workloads checkpoint on SIGTERM.
- **Priority inversion**: low-priority pods hold resources that high-priority pods need, and they cannot be preempted because of PDBs or affinity.
- **Abuse** of `system-*` classes, and high-priority pods starving others forever. Restrict the system classes with a ResourceQuota scoped to `PriorityClass`.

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

A common AI-platform tier set looks like this: `system-*` for infrastructure, `inference-prod` (high), `training-high` and `training-normal` (they do not preempt each other, and quota controls them), `interactive-notebook` (medium, time-limited), and `training-best-effort` or `spot` (low, preemptible, checkpoint often). Pair these with Kueue preemption policies, covered in the GPU scheduling part below. The queue system, not raw Kubernetes preemption, then settles contention among batch jobs.

### 5. GPU scheduling in full

#### Basics before you start

In simple words, a GPU is a processor that runs the math for training and serving models. Kubernetes does not know about GPUs by itself. A device plugin is a small program on each node. It tells the kubelet how many GPUs the node has, and it advertises them under a name such as `nvidia.com/gpu`. A pod then asks for that name, the same way it asks for CPU.

A tiny example: a serving pod asks for `nvidia.com/gpu: 1`. The scheduler only needs a node with one free GPU in its count. It does not choose which physical GPU the pod gets. The kubelet makes that choice.

Gang scheduling means a group of pods starts together, or none of them start. Bin packing fills one node before it opens the next. Spreading places pods on as many nodes as it can.

#### Requesting whole GPUs

A GPU is requested in `limits`, and the request is set to the same value. Only whole numbers work with the plain device plugin.

```yaml
resources:
  limits:
    nvidia.com/gpu: 2        # two whole GPUs; requests default to the same value
```

Two pods cannot share one GPU through the plain resource. Sharing needs one of the methods in the next part.

#### GPU labels from GPU Feature Discovery

GPU Feature Discovery (GFD) is a component of the NVIDIA GPU operator. It reads each GPU and writes labels onto the node, such as `nvidia.com/gpu.product`, `nvidia.com/gpu.count`, `nvidia.com/gpu.memory` and `nvidia.com/mig.capable`. Node Feature Discovery (NFD) adds CPU and PCI labels. Selectors and affinity rules use these labels to pick a GPU model.

```bash
kubectl get nodes -L nvidia.com/gpu.product,nvidia.com/gpu.count,nvidia.com/gpu.memory
```

If the labels are missing, the pod cannot select the model. Check the GFD and NFD pods on that node before you change the pod.

#### MIG, time-slicing and MPS

Multi-Instance GPU (MIG) splits one data-center GPU into isolated slices. Each slice has its own memory and its own share of compute, so the load on one slice does not slow another. The slices are advertised under their own names, such as `nvidia.com/mig-1g.10gb`, and a pod asks for that name. MIG needs a GPU model that supports it. The node must be set to a MIG profile first, and changing a profile takes the GPU away from the pods that use it.

Time-slicing lets the device plugin advertise one GPU as several copies. The copies share the GPU in turns, with no memory isolation, so a noisy neighbour can slow the others. This suits notebooks and tests. It does not suit latency-sensitive serving.

```yaml
version: v1
sharing:
  timeSlicing:
    resources:
      - name: nvidia.com/gpu
        replicas: 4          # one physical GPU is advertised as four
```

MPS (Multi-Process Service) lets several processes share one GPU at the same time, through a control daemon. It can raise utilisation for small models. Its isolation is weaker than MIG, and a fault in one client can reach the others.

#### Bin packing vs spreading

Packing (`MostAllocated`) fills a node before it opens the next one. It leaves whole nodes empty for big jobs. Spreading (`LeastAllocated`) places pods where the most room remains. It limits how many replicas one node failure can take down.

The usual split is this. Training and batch work use packing, so large jobs can fit. Replicated inference uses spreading or topology spread, so one node failure costs only a few replicas. A separate scheduler profile lets both live in one cluster, as shown in the scheduler configuration above.

#### Topology-aware placement

GPUs on one node can be linked by NVLink, which is faster than PCIe. Nodes sit in racks and behind InfiniBand leaf switches. Together these form the fabric. A multi-node training job runs best when its pods sit close together, so that gradient exchange stays inside one switch.

Expose the fabric with node labels. Then use required or preferred affinity on those labels, or use a queue system that understands topology. Kueue Topology-Aware Scheduling (TAS) does this at admission time. Dynamic Resource Allocation (DRA) can select devices by attributes such as the NVLink domain. On a multi-socket node, the kubelet Topology Manager can align CPUs, memory and devices to one NUMA node. Its policy is set in the kubelet configuration, and a stricter kubelet policy than the scheduler's view causes rejections after binding.

#### Gang scheduling with Kueue and Volcano

Gang scheduling makes a group of pods start together. A distributed training job with four pods needs all four. Without gang control, the default scheduler places pods one at a time. A job can then hold some GPUs and wait forever for the rest.

Kueue solves this at the admission step. The job waits until quota exists for all of it, and only then are its pods created. Volcano is a batch scheduler that replaces the default for the pods that name it. It uses PodGroups that carry the minimum member count. The checkpoint questions below walk through both.

#### Checking GPU capacity

```bash
kubectl get nodes -o custom-columns='NAME:.metadata.name,GPU-CAP:.status.capacity.nvidia\.com/gpu,GPU-ALLOC:.status.allocatable.nvidia\.com/gpu'
```

Capacity is what the device plugin found on the node. Allocatable is what the scheduler can use. A gap between the two usually means the plugin marked some GPUs unhealthy. Check the device plugin pod on that node before you assume the scheduler is wrong.

### 6. Debugging scheduling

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

Read the event in this order. The first number is the total of nodes the scheduler checked. Each reason after it counts the nodes rejected by one check. One node can be counted under more than one reason, so the counts can add up to more than the total. The `preemption:` part says whether evicting pods could have made room. Find the reason that matches the pool the pod targeted, and then work through that pool.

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

### 7. Common mistakes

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

### 8. Interview angles

#### Basics before you start

In simple words, these questions test whether you can explain the ideas and reason about them under pressure. Answer each one in two or three sentences. Start in plain words, then add the object names, such as `Pod`, `Node` or `HorizontalPodAutoscaler`, and say which step can fail.

- "How does kube-scheduler pick a node? Explain filters, scores, and the binding cycle."
- "Taints vs node affinity; why do GPU pools need both?"
- "Pod anti-affinity vs topology spread constraints."
- "Explain priority and preemption; what can go wrong with training jobs?"
- "Why is the default scheduler unsuitable for distributed training? How do Kueue and Volcano solve it?"
- "How do you avoid GPU fragmentation?"
- "How do you make scheduling topology-aware (NUMA, NVLink, rack)? What is DRA?"
- "A pod is Pending with 'Insufficient nvidia.com/gpu' but monitoring shows idle GPUs. Why?" (Walk through the debugging steps above.)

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


## 5.23 Autoscaling: HPA, VPA, KEDA, the cluster autoscaler and Karpenter

### Basics before you start

In simple words, autoscaling means the cluster changes the amount of capacity by itself. It can change the number of pods (replicas), the size of each pod (requests), or the number of nodes that the pods run on. A signal, such as CPU use or queue length, drives the change. A target is the value the autoscaler tries to hold.

A few terms come up in this part.

- Replica. One copy of a pod in a Deployment or StatefulSet.
- Metric. A number the cluster can read, such as CPU use, memory use, or the length of a queue.
- Metrics API. The Kubernetes interface that serves metrics to autoscalers. Each kind of metric has its own API.
- Scale to zero. Running no pods at all while idle. Only some tools can do this.
- Node group or NodePool. A template for the machines the cluster may create.
- Pending. A pod that has no node yet. Pending pods are the signal that nodes may be needed.

A tiny example: a queue holds 300 jobs, and each replica handles 10 jobs at a time. A queue-based scaler asks for 30 replicas. If the cluster has room for only 20 GPU pods, 10 pods stay Pending, and a node autoscaler must add machines before those 10 can start.

### 1. Layers of autoscaling

#### Basics before you start

In simple words, there are several layers that act one after another. A pod-level layer changes how many pods exist. A node-level layer changes how many machines exist. Each layer has its own speed. Fast layers wait for slow layers, so a change at one layer often takes minutes to finish.

A tiny example: a traffic spike makes the HPA add pods in 30 seconds. The new pods wait for a node, which takes 5 minutes to boot. Then they wait for the model to load, which takes 3 more minutes. Users feel the spike for most of those 8 minutes.

#### Layers and their speed

A scaling decision passes through several layers before it helps anyone, and each layer works at its own speed. HPA reacts in seconds to minutes. Image pull and model load take minutes. Node provisioning takes minutes in the cloud and hours on hardware, and scale-down stays conservative on purpose. Replicas that the nodes cannot hold simply become Pending pods, so the layers have to be designed together.

One spike, from start to finish: traffic doubles, the metric reaches the HPA after a short delay, and the HPA asks for more replicas. The new pods cannot be scheduled because the GPU nodes are full, so they sit Pending. The Cluster Autoscaler sees them and asks the cloud for a node. The node boots, installs drivers and joins. The scheduler places the pods. Only then does each replica pull its image, load weights and pass readiness. Each step is reasonable. Together they explain why a spike can take many minutes to clear while every component works.

Before tuning one layer, check whether the layers around it keep pace. A fast HPA with a slow node layer produces Pending pods. A fast node layer with a slow model load produces idle GPUs waiting for weights.

#### When not to autoscale

Autoscaling adds a system you must set up, watch and tune. If traffic is steady, size for the busy hours and leave it. If load is predictable, with the same hours every day, scheduled manual changes may cost little. A good test is to ask who will look at the scaling graphs when something goes wrong. If nobody will, the autoscaler will eventually surprise you.

### 2. Horizontal Pod Autoscaler (HPA)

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

#### Setting up the metrics pipeline

Each metric type needs its own piece of the pipeline, and each piece can fail on its own.

- **metrics-server** serves the `metrics.k8s.io` API. It provides pod and node CPU and memory. `kubectl top` and HPA `Resource` metrics depend on it.
- **Prometheus Adapter** (or another custom metrics adapter) serves `custom.metrics.k8s.io`. It turns Prometheus series into per-pod or per-object values, and its rules say which series map to which names.
- **KEDA's metrics server** or a cloud adapter serves `external.metrics.k8s.io`. It provides values from outside the cluster, such as queue length.

Check that each API is registered and available. Then read one real value, so you know the pipeline returns data before you trust a target.

```bash
kubectl get apiservices | grep -E 'metrics|custom|external'          # each should show Available True
kubectl top pods -n serving -l app=embeddings                        # metrics-server data
kubectl get --raw "/apis/custom.metrics.k8s.io/v1beta1/namespaces/serving/pods/*/inflight_requests"
```

#### Metric types

| Type | Source API | Example |
|---|---|---|
| **Resource** | `metrics.k8s.io` (metrics-server) | CPU/memory utilisation (relative to **requests**) or average value |
| **ContainerResource** | `metrics.k8s.io` per container | Scale on the app container only, ignoring sidecars |
| **Pods** | `custom.metrics.k8s.io` (Prometheus Adapter, KEDA) | Per-pod `requests_in_flight` |
| **Object** | `custom.metrics.k8s.io` for one object | Ingress `requests_per_second` |
| **External** | `external.metrics.k8s.io` (KEDA, cloud adapters) | SQS queue length, Pub/Sub backlog |

Utilisation metrics need **requests set** on all containers, because the HPA computes percentages of requests. Memory is a poor scaling signal. A heap grown in a busy hour is often kept after the traffic is gone, so the HPA keeps the replicas alive.

Freshness adds delay. Metrics-server scrapes about every 15 s. Custom metrics add the Prometheus scrape interval (15-30 s) plus the adapter delay. Load-to-new-replica lag is often 30-90 s plus pod startup. Measure it once. It is the floor on how fast you can react.

#### Behaviour tuning

- Scale up fast, and scale down slowly. A zero scale-up window with generous policies brings capacity quickly. A scale-down window of 5-15 minutes avoids flapping and churn on expensive-to-start GPU servers. `selectPolicy: Disabled` freezes one direction.
- A stabilisation window is a rolling memory. For scale-down, the HPA uses the highest recommendation over the window, so a brief dip does not remove replicas.
- `minReplicas` is the latency safety net, and it pays the cold start up front. `maxReplicas` is the cost and capacity cap, and it must match quotas and GPU availability.
- Readiness matters most. If a model takes 8 minutes to load, the metric stays high while pods start, and the HPA may overshoot. Mitigate this with `behavior.scaleUp` rate limits, accurate startup and readiness probes, pre-warmed capacity, and scheduled scaling with KEDA cron.

For a GPU model server, measure readiness time first. It is how long a new replica is useless, and every other setting should be chosen with it in view.

### 3. Vertical Pod Autoscaler (VPA)

#### Basics before you start

In simple words, the VPA changes how big each pod asks to be. The HPA changes how many pods exist. The VPA reads real usage over time, and it suggests or sets new requests and limits. Changing a running pod's size usually means restarting it.

A tiny example: a worker asks for 4 GiB of memory but uses 1 GiB. The VPA recommends 1.5 GiB. The team can then set the request to that number, and the node has room for more pods.

#### What the VPA is

Requests often drift from real usage. The VPA adjusts requests and limits instead of the replica count. It lives in the kubernetes/autoscaler subproject and uses the `VerticalPodAutoscaler` CRD. It has three components:

- **Recommender** analyses historical and live usage and produces target, lower and upper bounds.
- **Updater** evicts pods whose requests deviate, so that the new values can be applied.
- **Admission controller** sets requests on new pods.

Because applying a change means evicting the pod, disruption matters for pods that cannot be interrupted.

Update modes: `Off` only recommends. `Initial` sets requests at pod creation. `Recreate` and `Auto` evict and recreate. `InPlaceOrRecreate` uses an in-place resize where the cluster supports it, so no restart is needed. `minAllowed`, `maxAllowed`, `controlledResources` and `controlledValues` (`RequestsOnly` or `RequestsAndLimits`) set the boundaries. For example, a floor stops a model server from starting with less memory than its weights need.

Use recommendation mode to right-size services and data-prep jobs. Avoid `Auto` for GPU model servers, because a restart costs minutes and the weights dominate memory.

If the HPA and VPA act on the same CPU or memory metric, they fight. An HPA on custom or external metrics with a VPA on resources is fine. The HPA answers how many copies, and the VPA answers how big each copy is.

The VPA is also a cost lens. Compare requests with real usage, which the requests and limits topic in the first part explains, and bound the results with a `LimitRange`. Caveats include the recommender's history period, OOM events that raise memory (a rare spike can inflate the recommendation), JVM and PyTorch memory behaviour, and bursty workloads. Goldilocks from Fairwinds shows VPA recommendations per namespace. Start with `Off`.

#### Off mode as a tuning aid

Apps often reach production before anyone knows their real CPU and memory. Teams then over-request, and the cluster is poorly utilised. VPA in `Off` mode studies real traffic and recommends values without changing or evicting anything. Engineers then set requests by hand. Run `kubectl describe vpa <name>` and read `Status`:

```
Recommendation:
  Container Recommendations:
    Container Name: coredns
      Lower Bound:     { Cpu: 25m,  Memory: 262144k }
      Target:          { Cpu: 25m,  Memory: 262144k }
      Uncapped Target: { Cpu: 25m,  Memory: 262144k }
      Upper Bound:     { Cpu: 427m, Memory: 916943343 }
```

Use `Target` as the baseline request. A wide gap between the lower and upper bound means an uneven workload, so understand why before you choose. `Uncapped Target` shows what the recommender would pick without your `minAllowed` and `maxAllowed` values.

### 4. KEDA: event-driven scaling

#### Basics before you start

In simple words, KEDA is an add-on that scales a workload from an event, such as a queue length, a database value or a clock. It creates and manages an HPA for you. Its main extra power is scale to zero. The HPA alone keeps at least one replica, and KEDA can take the count to zero while the system is idle.

A few terms come up in this part.

- Trigger. One event source that KEDA reads, such as a Prometheus query or a cron schedule.
- ScaledObject. The KEDA resource that scales a long-running Deployment or StatefulSet.
- ScaledJob. The KEDA resource that creates one Job per queued item.
- Activation. The step from zero to one replica. KEDA owns this step.
- Cooldown. The quiet time that must pass before KEDA scales back to zero.

A tiny example: a worker queue is empty all night. KEDA keeps the worker at zero. When a message arrives, the trigger becomes active, KEDA starts one worker, and the HPA it manages takes over from there.

#### A ScaledObject with a metric and a schedule

```yaml
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata: { name: embed-worker, namespace: serving }
spec:
  scaleTargetRef: { name: embed-worker }
  minReplicaCount: 0                       # KEDA owns the 0 to 1 step
  maxReplicaCount: 20
  cooldownPeriod: 300                      # seconds of quiet before scaling to zero
  triggers:
    - type: prometheus
      metadata:
        serverAddress: http://prometheus.monitoring.svc:9090
        query: sum(vllm:num_requests_waiting)
        threshold: "5"
    - type: cron
      metadata:
        timezone: Asia/Kolkata
        start: 0 8 * * 1-5
        end: 0 20 * * 1-5
        desiredReplicas: "8"              # a floor of 8 during office hours
```

KEDA evaluates every trigger and scales to the largest desired count. The HPA that KEDA creates is named `keda-hpa-<scaledobject>`. Look for it with `kubectl get hpa -n serving`. If you also keep your own HPA on the same target, the two fight, so remove the duplicate.

#### ScaledJob for long batch tasks

`ScaledObject` scales a long-running Deployment. `ScaledJob` creates one Kubernetes Job per queued item, up to `maxReplicaCount`. Use `ScaledJob` for long, independent GPU tasks, such as a 20-minute transcode or a batch OCR run. Scaling a Deployment down in the middle of such a task can kill a worker 18 minutes into a 20-minute job. Each Job pod runs to completion and exits cleanly.

#### Checking KEDA

```bash
kubectl get scaledobject,scaledjob -n serving
kubectl describe scaledobject embed-worker -n serving      # trigger status and last errors
kubectl get hpa -n serving                                  # the HPA KEDA manages
kubectl -n keda logs deploy/keda-operator --tail=100
```

The `describe` output shows whether each trigger is active, and it shows the scaler error when a trigger cannot read its source. The trigger's source may need credentials through a `TriggerAuthentication`. A missing or wrong credential is the most common reason a scaler never wakes up.

### 5. Cluster Autoscaler and Karpenter

#### Basics before you start

In simple words, the cluster autoscaler and Karpenter add and remove machines. They do not change pods. Scale-up starts when pods are Pending because no node has room for them. Scale-down starts when a node is almost empty and its pods can move elsewhere. The cluster autoscaler (CA) works with fixed node groups, one shape per group. Karpenter works without node groups. It picks the instance type for each pending pod from a set of rules.

A tiny example: a GPU pod is Pending. The CA sees that the GPU node group can run the pod and asks the cloud for one more node in that group. Karpenter sees the same pod and launches the cheapest GPU instance type that meets the pod's rules.

#### Cluster Autoscaler

The CA triggers scale-up only from unschedulable pods. A node group is a candidate when a simulated new node from it would pass the scheduler's filters. When several groups fit, an expander picks one. The options are `random` (the default), `least-waste` (least idle CPU and memory), `most-pods`, `price` (cheapest), and `priority`. The `priority` expander reads a ConfigMap, `kube-system/cluster-autoscaler-priority-expander`. It suits GPU pools well: reserved capacity first, then spot, then on-demand for bursts.

Scale-down removes nodes that stay under the utilisation threshold for the unneeded time, when all of their movable pods fit elsewhere. Pods and nodes can block it. The common blockers are these. A pod annotated `cluster-autoscaler.kubernetes.io/safe-to-evict: "false"`. Local storage (`emptyDir` or `hostPath`). A PDB with no disruptions allowed. A standalone pod with no controller. Hard affinity that fits no other node.

```bash
kubectl -n kube-system logs deploy/cluster-autoscaler --tail=200         # "cannot be removed" and "scale-up" reasons
kubectl -n kube-system get configmap cluster-autoscaler-status -o yaml   # group health and last activity
```

#### Karpenter

Karpenter watches Pending pods and calls the cloud's fleet API to launch the best matching instance. It is driven by a `NodePool`, which sets allowed instance types, zones, capacity types and limits, and by a cloud-specific node class. It consolidates nodes on its own schedule, so it must be told which pods must not move.

```yaml
apiVersion: karpenter.sh/v1
kind: NodePool
metadata: { name: gpu-h100 }
spec:
  template:
    spec:
      nodeClassRef: { group: karpenter.k8s.aws, kind: EC2NodeClass, name: gpu }
      requirements:
        - { key: karpenter.sh/capacity-type, operator: In, values: [on-demand] }
        - { key: node.kubernetes.io/instance-type, operator: In, values: [p5.48xlarge] }
      taints:
        - { key: nvidia.com/gpu, value: present, effect: NoSchedule }
  limits:
    nvidia.com/gpu: 64                    # the pool never grows past 64 GPUs
  disruption:
    consolidationPolicy: WhenEmpty        # training nodes are removed only when empty
    consolidateAfter: 10m
```

A training pod that must not be disrupted gets the annotation `karpenter.sh/do-not-disrupt: "true"`. Check the pool and the machines with `kubectl get nodepools,nodeclaims`, and read `kubectl describe nodeclaim <name>` when a machine is not launched. A NodeClaim that stays in a launching state usually means the cloud has no capacity for that instance type or zone.

#### Scale-up for all-or-nothing GPU jobs

A reactive CA can fail for multi-node GPU training in a scarce region. If the region has only part of the capacity the job needs, the CA may start some nodes and fail on the rest. The job then cannot start, and the nodes that did start sit idle and cost money. A `ProvisioningRequest`, used with Kueue, asks for all the nodes together. Kueue keeps the job suspended until the provider can guarantee the whole set, so no node is started for a job that cannot run.

### 6. Troubleshooting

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

### 7. Common mistakes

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

### 8. Interview angles

#### Basics before you start

In simple words, these questions test whether you can explain how the layers fit together. Answer each one in two or three sentences. Name the layer that acts, the signal it reads, and the step that can fail.

- How does the HPA compute desired replicas? What are stabilisation windows and tolerance?
- What metrics would you autoscale an LLM inference deployment on, and why not GPU utilisation?
- HPA vs VPA vs KEDA vs cluster autoscaler vs Karpenter: roles and interaction?
- How do you handle slow model start times in autoscaling?
- Why does the cluster autoscaler fail to scale down? How do you fix it?
- How do you scale node pools for multi-node training jobs that need all-or-nothing capacity?
- Scale to zero for GPU services: pros, cons, mitigations?
- How would you design autoscaling and cost controls for a shared GPU inference platform?

For the last one, go through the layers in order: signal, pod layer, node layer, cost guardrails, naming one failure mode per layer.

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

The fix: repair or reinstall metrics-server, and read its logs if it crash-loops. Set a CPU request on every container in the pod. For a custom metric, check its value with the raw `custom.metrics.k8s.io` call from the basics above. Confirm the fix when the HPA conditions show `AbleToScale` and `ScalingActive` as `True`, and the replica count starts to move.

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
2. **Every container in the target pod declares `resources.requests.cpu`.** Utilisation is usage divided by request. With no request there is no denominator, so HPA reports `<unknown>`. The exception is `ContainerResource`, scoped to one container.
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

1. **`metrics.k8s.io`**: metrics-server. Current pod/node CPU and memory. It feeds `kubectl top` and HPA `Resource`/`ContainerResource`.
2. **`custom.metrics.k8s.io`**: prometheus-adapter (or Datadog/custom adapter). Metrics tied to a Kubernetes object, such as `Pods` or `Object` metrics.
3. **`external.metrics.k8s.io`**: KEDA's metrics apiserver, prometheus-adapter or a cloud adapter. Metrics from outside Kubernetes, such as Kafka lag, SQS length or Pub/Sub backlog.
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
1. **0 to 1 (activation) is owned by `keda-operator`.** It polls the trigger (Kafka, SQS, Prometheus, Cron). When all triggers stay below `activationThreshold` for `cooldownPeriod` (default 300 s) it scales to 0, and when one becomes active it scales 0 to 1.
2. **1 to N is owned by the KEDA-managed HPA**, scaling up to `maxReplicaCount` through KEDA's external metrics server.
</details>

<details>
<summary>9. When should you use KEDA's `ScaledJob` instead of `ScaledObject` for GPU workloads?</summary>

- **`ScaledObject`** scales a long-running Deployment/StatefulSet. It suits online inference servers and fast queue consumers.
- **`ScaledJob`** creates one `Job` pod per queued item, up to `maxReplicaCount`. It suits long batch GPU tasks (20-minute transcode, batch OCR, Whisper per SQS message). Scaling a Deployment down mid-task would kill a worker 18 minutes into a 20-minute job. Each Job pod runs to completion and exits cleanly.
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
- **Why `do-not-disrupt`:** Karpenter constantly consolidates (`WhenEmptyOrUnderutilized`), replacing nodes or packing pods onto fewer ones. Consolidating a node running a multi-node training job evicts a rank and restarts the step. Set the annotation on training pods, or use `consolidationPolicy: WhenEmpty` on the training NodePool.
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
- If traffic needs 16, HPA scales to 16, and the pool stays at 8 or more until 20:00.
- After 20:00 cron deactivates, so the pool can drop to `minReplicaCount` overnight.
</details>

<details>
<summary>18. What happens to an HPA-managed Deployment if `metrics-server` or `prometheus-adapter` goes down?</summary>

HPA fails safe and freezes the replica count (`ScalingActive=False`, `FailedGetResourceMetric`/`FailedGetPodsMetric`). It will not scale down, so an outage never removes serving capacity, but it also cannot scale up for new bursts. Run metrics-server and the adapter with 2 or more HA replicas, and alert on `kube_horizontalpodautoscaler_status_condition{condition="ScalingActive", status="false"} == 1`.
</details>

<details>
<summary>19. Why does GitOps (Argo CD / Flux) revert HPA-scaled replicas to the number in Git, and how do you fix it?</summary>

If Git says `spec.replicas: 2` and HPA scaled the live Deployment to 12, the next sync sees a diff and scales back to 2, causing an outage. Fix both:
1. **Omit `spec.replicas` from the Deployment YAML in Git**, and let `HPA.spec.minReplicas` set the floor.
2. **Tell Argo CD to ignore the field:** `ignoreDifferences: [{group: "apps", kind: "Deployment", jsonPointers: ["/spec/replicas"]}]`.
</details>

<details>
<summary>20. How does KubeRay autoscale a RayCluster or RayService?</summary>

It does not use a standard HPA. A Ray Autoscaler sidecar in the head pod:
1. Watches logical resource demand in the Ray scheduler (`ray.remote` tasks/actors requesting `num_gpus=1`, placement groups).
2. When pending demand exceeds worker capacity, patches `workerGroupSpecs[].replicas` on the `RayCluster` CRD within `minReplicas`..`maxReplicas`.
3. `kuberay-operator` creates the worker pods, which may trigger the Cluster Autoscaler or Karpenter for new GPU nodes. A worker idle for `idleTimeoutSeconds` is drained and removed.
</details>
