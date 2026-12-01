---
id: "ph-k8s-05"
title: "Scheduling and autoscaling"
sidebar_label: "5. Scheduling and autoscaling"
sidebar_position: 5
description: "How the scheduler places pods, affinity, taints, priority and preemption, HPA, VPA and the cluster autoscaler."
---

# Scheduling and autoscaling

## 5.18 Scheduling: kube-scheduler, affinity, taints, priority and preemption

### 1. The scheduler's job and model

![The scheduler job and model](/img/linux-prelims/80a-k8s-scheduler-model.jpg)

*Figure: Queue, filter, score, bind and the scheduling framework.*

The scheduler finds a node for every pod that has no `spec.nodeName` yet, then writes the choice back as a binding. It decides from **API-visible data**: each node's `allocatable`, the requests of pods already placed, labels, taints, volumes and policies. It does **not** see real utilisation, network proximity or GPU health unless labels, taints or a plugin expose them. It also schedules **one pod at a time**, so it has no idea that a job needs many pods together unless a gang or queue plugin adds that.

One pod's path through the scheduling cycle:

1. **Queue.** Pods are ordered by priority, then arrival time. A pod that fails goes to the unschedulable pool and is retried when a relevant event happens (node added or changed, pod deleted, PVC bound) or after a 5-minute timer. Retry backoff grows up to 10 s.
2. **Filter.** Removes nodes that cannot run the pod: `NodeResourcesFit` (requests against allocatable minus already-assigned), `NodePorts`, `NodeAffinity` and `NodeSelector`, `TaintToleration`, hard `InterPodAffinity` and `PodTopologySpread`, volume checks (`VolumeBinding`, `VolumeZone`, node volume limits), and `NodeUnschedulable` for cordoned nodes.
3. **PostFilter.** Runs only if no node passed. The default plugin, `DefaultPreemption`, tries to free room by evicting lower-priority pods (section 4).
4. **Score.** Ranks the surviving nodes 0 to 100 with weighted plugins. `NodeResourcesFit` uses `LeastAllocated` (spread) by default, or `MostAllocated` (bin-pack). Others cover balanced allocation, image locality and preferred affinity. Highest total wins, ties are random.
5. **Reserve, Permit, Bind.** Reserve records the choice in the scheduler cache so the next pod sees it. Permit can hold the pod (gang plugins wait here). Bind writes the Binding to the API server. On failure, `Unreserve` rolls back.

Behaviour is set in `KubeSchedulerConfiguration` as **profiles**: named schedulers with their own plugin sets and weights. A pod picks one with `spec.schedulerName`. Profiles inside one scheduler share one cache. Running two separate scheduler binaries over the same nodes causes races, so prefer a profile (for example a `gpu-binpack` profile using `MostAllocated`).

### 2. Resource fit and accounting

Most surprising placements come from resource fit.

- Fit uses the **requests** of pods already assigned to the node (including pods still starting), compared with node `allocatable`. Actual usage is ignored.
- **Limits** are ignored for fit, except when requests default to limits. A BestEffort pod (no requests) counts as 0, so it can overload a node. `LimitRange` defaults prevent that.
- **Extended resources** such as `nvidia.com/gpu` are integers advertised by device plugins. You request them in `limits` (requests must equal limits). The scheduler counts GPUs, it does not choose which ones; the kubelet device manager picks the devices. Fractional GPUs exist only through MIG, time-slicing, MPS or DRA, under separate resource names.
- **Effective pod request** = max(largest init container, sum of app containers) + sidecars + RuntimeClass overhead.
- **Fragmentation:** 64 GPUs free but only 4 per node means an 8-GPU pod cannot fit. Fixes: bin-packing (`MostAllocated`) for GPU pools, homogeneous node sizes, priority for large jobs, dedicated nodes for multi-GPU jobs, defragmenting by consolidation, gang or queue admission.

### 3. Placement constraints

![Placement constraints](/img/linux-prelims/80b-k8s-placement-constraints.jpg)

*Figure: Node selectors, affinity, taints and tolerations, topology spread.*

| Tool | What it does | Use for |
|---|---|---|
| `nodeSelector` | Equality match on node labels (all must match) | Simple pinning, for example GPU product |
| Node affinity | `required...` (hard filter) or `preferred...` (soft score) with operators `In`, `NotIn`, `Exists`, `DoesNotExist`, `Gt`, `Lt` | Zones, instance types, hardware features |
| Pod affinity / anti-affinity | Attract to or repel from other pods within a `topologyKey` domain | Co-locate with a cache, keep replicas apart |
| Topology spread | Keep matching-pod counts even across domains (`maxSkew`) | HA across zones, nodes, racks |
| Taints and tolerations | Node repels pods that do not tolerate the taint | Reserve nodes (GPU, spot, tenant) |

```yaml
spec:
  nodeSelector:
    nvidia.com/gpu.product: NVIDIA-H100-80GB-HBM3
  affinity:
    nodeAffinity:
      requiredDuringSchedulingIgnoredDuringExecution:   # hard rule
        nodeSelectorTerms:                               # terms are OR'd
          - matchExpressions:                            # expressions inside a term are AND'd
              - { key: topology.kubernetes.io/zone, operator: In, values: [us-central1-a, us-central1-b] }
```

`IgnoredDuringExecution` means a running pod is not evicted when node labels change. The rule applies only at placement time.

**Pod anti-affinity** with `topologyKey: kubernetes.io/hostname` keeps one replica per node. It costs O(pods × nodes) per cycle, so avoid cluster-wide `required` anti-affinity at thousands of nodes. For spreading, prefer topology spread constraints.

```yaml
topologySpreadConstraints:
  - maxSkew: 1
    topologyKey: topology.kubernetes.io/zone
    whenUnsatisfiable: DoNotSchedule      # or ScheduleAnyway (soft)
    labelSelector: { matchLabels: { app: vllm } }
```

`maxSkew: 1` means the pod counts in any two zones differ by at most 1. Anti-affinity can only prefer or require "one per domain". Spread constraints can guarantee an even split. Both apply only to pods being scheduled now and never move running pods.

**Taints** have the form `key=value:effect`:

- `NoSchedule`: new pods are not scheduled there.
- `PreferNoSchedule`: soft version.
- `NoExecute`: also evicts running pods that do not tolerate it (`tolerationSeconds` limits how long they stay).

```bash
kubectl taint nodes gpu-node-1 nvidia.com/gpu=present:NoSchedule
kubectl taint nodes gpu-node-1 nvidia.com/gpu=present:NoSchedule-    # remove
```

A toleration only **permits** a pod on a tainted node. It does not attract it. A dedicated GPU pool therefore needs both a taint (keep others out) and a `nodeSelector` or affinity (pull GPU pods in). The system adds taints automatically: `not-ready`, `unreachable`, `memory-pressure`, `disk-pressure`, `pid-pressure`, `network-unavailable`, `unschedulable` for cordoned nodes. A toleration for `node.kubernetes.io/unreachable` with `tolerationSeconds: 60` shortens the default 300 s failover, at the cost of moving pods on brief blips.

### 4. Priority, preemption and disruption

![Priority, preemption and disruption](/img/linux-prelims/80c-k8s-priority-preemption-pdb.jpg)

*Figure: PriorityClass, preemption, PodDisruptionBudget and drain.*

A **PriorityClass** names an integer. Higher wins. System classes (`system-cluster-critical` 2000000000, `system-node-critical` 2000001000) are reserved. Priority does three separate jobs: it orders the scheduling queue, it picks preemption victims, and it influences node-pressure eviction order.

```yaml
apiVersion: scheduling.k8s.io/v1
kind: PriorityClass
metadata: { name: inference-critical }
value: 1000000
preemptionPolicy: PreemptLowerPriority     # or Never: waits in queue, never evicts anyone
```

**Preemption** happens in PostFilter when a high-priority pod fits nowhere. The scheduler simulates removing lower-priority pods, respects PDBs on a best-effort basis, picks the node needing the fewest victims, sets `status.nominatedNodeName`, and deletes the victims, which finish their grace periods. The preemptor is **not guaranteed** the nominated node, because another pod may take the room first. `preemptionPolicy: Never` moves the pod up the queue but never evicts running pods.

Preemption pitfalls:

- Preemption can cascade: a victim is rescheduled and preempts someone else.
- Killing one pod of a multi-pod training job wastes the whole job's progress. Use higher or equal priority within a tier, `preemptionPolicy: Never`, queue-level preemption (Kueue), and SIGTERM checkpointing.
- Priority inflation ("everything is critical") makes preemption meaningless. `ResourceQuota` scoped to `PriorityClass` limits abuse.

A **PodDisruptionBudget (PDB)** limits **voluntary** disruption (drain, autoscaler, best-effort preemption) with `minAvailable` or `maxUnavailable`. It does not protect against node failure. A single-replica workload with `maxUnavailable: 0` blocks drains.

### 5. Debugging scheduling

When a pod is Pending, start with its events. `FailedScheduling` gives a count of nodes rejected per reason, for example `0/20 nodes are available: 8 Insufficient nvidia.com/gpu, 6 node(s) had untolerated taint, 6 node(s) didn't match Pod's node affinity/selector`. The counts are per reason and can overlap.

```bash
kubectl describe pod p | sed -n '/Events/,$p'
kubectl describe node n | sed -n '/Allocated resources/,/Events/p'     # requests vs allocatable
kubectl get nodes -L nvidia.com/gpu.product,topology.kubernetes.io/zone
kubectl get events -A --field-selector reason=FailedScheduling --sort-by=.lastTimestamp
kubectl logs -n kube-system -l component=kube-scheduler --tail=200
```

| Symptom | Likely cause | Fix |
|---|---|---|
| `Insufficient nvidia.com/gpu` but GPUs look idle | Requests, not usage, are counted. Terminating pods, device plugin not updated, fragmentation, cordoned node | `describe node` allocated, check plugin, defragment |
| `didn't match node affinity/selector` | Labels missing or mistyped (feature discovery not running) | Check labels |
| `untolerated taint` | Missing toleration | Add toleration |
| `anti-affinity rules` / `topology spread constraints` | Required rules too strict | Relax to preferred, add capacity or domains, adjust `maxSkew` |
| `volume node affinity conflict` | PV zone differs from schedulable nodes | `WaitForFirstConsumer`, same-zone capacity |
| Preempted unexpectedly | Higher-priority pod needed room | Review PriorityClasses, `preemptionPolicy`, PDB |
| Training job partly running | No gang scheduling | Queue or gang scheduler (Kueue, Volcano) |

### 6. Common mistakes

- Using a toleration without a `nodeSelector` or affinity, so pods never land on the dedicated pool.
- Required pod anti-affinity at large scale, instead of topology spread.
- Distributed jobs without gang or queue control: partial starts hold GPUs while waiting.
- Priority inflation, preempting single pods of multi-pod jobs, preemptible work with no checkpoints.
- PDBs that block every eviction, or on single-replica workloads.
- Assuming the scheduler sees GPU utilisation or health, and mixing GPU types in one pool without labels.

### 7. Interview angles

- How does kube-scheduler pick a node? Explain filter, score and bind.
- Taints versus node affinity: why do GPU pools need both?
- Pod anti-affinity versus topology spread constraints.
- Explain priority and preemption. What can go wrong with training jobs?
- How do you avoid GPU fragmentation?
- A pod is Pending with `Insufficient nvidia.com/gpu` but monitoring shows idle GPUs. Why?

### Checkpoint questions

<details>
<summary>1. Where does a pod wait if no node fits, and what wakes it up?</summary>

It sits in the unschedulable pool, tagged with the plugin events that could help (node added, pod deleted, PVC bound). A matching event, or the 5-minute timer, moves it to a backoff queue (1 s up to 10 s) and then back to the active queue.
</details>

<details>
<summary>2. Why can <code>describe pod</code> say Insufficient nvidia.com/gpu while Grafana shows idle GPUs?</summary>

The scheduler counts requests against allocatable, not utilisation. A GPU that is reserved by a request is "full" even if idle, so the cause may be reserved-but-idle GPUs, terminating pods or fragmentation.
</details>

<details>
<summary>3. Why does a dedicated GPU pool need both a taint and a selector or affinity?</summary>

The taint keeps other pods out. The toleration only permits GPU pods to land there. A `nodeSelector` or affinity is what pulls them onto that pool.
</details>

<details>
<summary>4. How do multiple <code>nodeSelectorTerms</code> and <code>matchExpressions</code> combine?</summary>

Terms are OR'd. Expressions inside one term are AND'd.
</details>

<details>
<summary>5. Why prefer topology spread over required pod anti-affinity?</summary>

It is cheaper at scale, it can guarantee an even split (`maxSkew`), and it can be soft (`ScheduleAnyway`). Required anti-affinity is slow and brittle across thousands of nodes.
</details>

<details>
<summary>6. What does <code>preemptionPolicy: Never</code> do, and when is it useful?</summary>

The pod gets queue priority but never evicts running pods. It suits batch training that should take freed GPUs without killing other jobs.
</details>

<details>
<summary>7. Is a preempting pod guaranteed the nominated node?</summary>

No. <code>nominatedNodeName</code> is a hint. Victims must finish their grace periods and another pod may take the room first.
</details>

<details>
<summary>8. How does <code>LeastAllocated</code> cause GPU fragmentation, and what is the fix?</summary>

It spreads pods across nodes, leaving free GPUs scattered so large pods fit nowhere. A bin-packing profile (`MostAllocated`) fills nodes first and keeps whole nodes free.
</details>

## 5.23 Autoscaling: HPA, VPA, KEDA and the cluster autoscaler

### 1. Layers of autoscaling

![Layers of autoscaling](/img/linux-prelims/81a-k8s-autoscaling-layers.jpg)

*Figure: HPA, VPA, node autoscaling and KEDA, and how they interact.*

| Layer | Component | Scales | Signal |
|---|---|---|---|
| Pods (horizontal) | HPA | Replica count | CPU, memory, custom or external metrics |
| Pod size (vertical) | VPA | CPU and memory requests | Observed usage |
| Nodes | Cluster Autoscaler or Karpenter | Node count | Pending (unschedulable) pods |
| Events | KEDA | Feeds HPA, can scale to zero | Queues, cron, external events |

The layers run at different speeds. HPA reacts in seconds to minutes, image pull and model load take minutes, node provisioning takes minutes to hours, and scale-down is conservative on purpose. A spike therefore goes: metric rises, HPA adds replicas, new pods go Pending because nodes are full, the node autoscaler adds a node, the scheduler places the pods, then the image pulls, the model loads and readiness passes. Tune the layers together: a fast HPA over a slow node layer only produces Pending pods.

Do not autoscale when load is steady or predictable. A fixed fleet is easier to reason about, and an autoscaler nobody watches eventually surprises you.

### 2. Horizontal Pod Autoscaler (HPA)

The HPA controller runs in `kube-controller-manager`, checks metrics every 15 s by default, and writes the desired count to the target's `scale` subresource (Deployment, StatefulSet, ReplicaSet or a CRD with scale).

`desiredReplicas = ceil(currentReplicas × currentMetricValue / targetMetricValue)`

Details:

- With several metrics, HPA computes each and takes the **largest** result.
- A ±10% tolerance band (`--horizontal-pod-autoscaler-tolerance`) prevents jitter.
- Unready pods are excluded. Missing metrics count as 0% when scaling up and 100% when scaling down, which is cautious both ways.
- A CPU initialisation period (5 min) stops start-up CPU from being read as load.
- The result is clamped to `minReplicas` and `maxReplicas`.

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
      resource: { name: cpu, target: { type: Utilization, averageUtilization: 60 } }   # % of CPU request
  behavior:
    scaleUp:   { stabilizationWindowSeconds: 0,   policies: [ { type: Percent, value: 100, periodSeconds: 60 } ] }
    scaleDown: { stabilizationWindowSeconds: 600, policies: [ { type: Percent, value: 10,  periodSeconds: 120 } ] }
```

| Metric type | Source API | Example |
|---|---|---|
| Resource | `metrics.k8s.io` (metrics-server) | CPU or memory utilisation (percent of **requests**) |
| Pods | `custom.metrics.k8s.io` (Prometheus Adapter, KEDA) | Per-pod in-flight requests |
| Object | `custom.metrics.k8s.io` | Requests per second on an Ingress |
| External | `external.metrics.k8s.io` (KEDA, adapters) | Queue length, backlog |

Utilisation metrics need **requests set** on all containers, or the metric is unavailable. Memory is a poor scaling signal because it often does not fall after load drops. Metric lag (scrape interval plus adapter) means 30 to 90 s from load to new replica, plus pod startup.

Behaviour tuning: scale up fast, scale down slowly. A scale-down stabilisation window (5 to 15 min) makes HPA use the highest recommendation seen over that window, so a brief dip does not remove replicas. Use `minReplicas` as the latency safety net and `maxReplicas` as the cost and capacity cap.

Slow readiness is the main trap. If a model takes 8 minutes to load, the metric stays high while pods start, and HPA may overshoot. Mitigate with scale-up rate limits, accurate startup and readiness probes, pre-warmed capacity, and scheduled scaling.

### 3. Vertical Pod Autoscaler (VPA)

VPA adjusts **requests and limits** instead of replica count. It has three parts: the **recommender** (produces target, lower and upper bounds from usage), the **updater** (evicts pods whose requests deviate) and the **admission controller** (sets requests on new pods).

| Mode | Effect |
|---|---|
| `Off` | Recommendations only |
| `Initial` | Sets requests at pod creation only |
| `Recreate` / `Auto` | Evicts and recreates pods with new requests |
| `InPlaceOrRecreate` | Resizes in place where supported |

- Start with `Off` and read `kubectl describe vpa`. Use `Target` as the baseline request. A wide gap between lower and upper bound means uneven load.
- Avoid `Auto` for GPU model servers. A restart reloads the weights, which takes minutes.
- Do not let HPA and VPA act on the same CPU or memory metric. They fight. HPA on custom metrics plus VPA on resources is acceptable.

### 4. Troubleshooting

| Symptom | Likely cause | Check or fix |
|---|---|---|
| HPA shows `<unknown>` | metrics-server missing or unhealthy, no CPU requests | `kubectl top pods`, set requests |
| HPA not scaling | Metric within tolerance, readiness delay, `maxReplicas` hit | `kubectl describe hpa` conditions and events |
| Flapping replicas | Short scale-down window, noisy metric, readiness lag | Longer stabilisation, smooth the metric |
| Scale-up creates Pending pods | No node capacity or node autoscaler disabled | Node autoscaler logs, quotas |
| Cluster Autoscaler will not scale up | Pod fits no node-group template (GPU label or taint mismatch), group at max | Autoscaler logs and status |
| Cluster Autoscaler will not scale down | Blocking pods (local storage, PDB, annotations), utilisation above threshold | Logs show "cannot be removed" reasons |
| VPA evicting repeatedly | `Auto` mode with fluctuating recommendations | Use `Off` or `Initial`, set bounds |

Check the cause before changing a threshold. A longer window only hides a noisy metric or slow readiness. For flapping, plot the raw metric, measure new-pod readiness time, then check the scale-down window.

### 5. Common mistakes

- Autoscaling GPU model servers on CPU or raw GPU utilisation instead of queue depth or request metrics.
- No resource requests, so HPA and the node autoscaler have nothing to compute with.
- HPA and VPA on the same metric.
- Scale-down windows too short for slow-start workloads, or `minReplicas: 0` on latency-critical services.
- Assuming node scale-up is fast and guaranteed for GPUs.
- PDBs, local storage or unannotated pods blocking scale-down, then blaming the autoscaler.
- No quotas or budgets bounding autoscaling cost.

### 6. Interview angles

- How does HPA compute desired replicas? What are stabilisation windows and tolerance?
- HPA versus VPA versus KEDA versus cluster autoscaler: roles and interaction?
- What would you autoscale an LLM inference deployment on, and why not GPU utilisation?
- How do you handle slow model start times in autoscaling?
- Why does the cluster autoscaler fail to scale down?

### Checkpoint questions

<details>
<summary>1. State the HPA formula and how tolerance and multiple metrics work.</summary>

`desired = ceil(current × currentMetric / targetMetric)`. If the ratio is within 0.9 to 1.1, nothing changes. With several metrics HPA computes each and takes the maximum.
</details>

<details>
<summary>2. Why does <code>kubectl get hpa</code> show <code>&lt;unknown&gt;/60%</code>?</summary>

metrics-server is missing or unhealthy, or a container has no `requests.cpu`. Utilisation is a percentage of requests, so without requests there is no denominator.
</details>

<details>
<summary>3. How do <code>behavior.scaleUp</code> policies and the scale-down stabilisation window work?</summary>

Scale-up policies cap how fast replicas grow (for example double per minute). The scale-down window makes HPA use the highest recommendation over that period (for example 600 s), so short dips do not remove pods.
</details>

<details>
<summary>4. Why is raw GPU utilisation a poor autoscaling signal for LLM inference?</summary>

It can be high or low regardless of user-visible load. Queue depth, in-flight requests or latency reflect demand better.
</details>

<details>
<summary>5. What are the three VPA components and the update modes?</summary>

Recommender, updater, admission controller. Modes: `Off`, `Initial`, `Recreate`/`Auto`, `InPlaceOrRecreate`.
</details>

<details>
<summary>6. Why must HPA and VPA not use the same CPU or memory metric?</summary>

HPA changes replica count from utilisation while VPA changes the request that defines utilisation, so they chase each other.
</details>

<details>
<summary>7. What triggers the Cluster Autoscaler to scale up, and what blocks scale-down?</summary>

Scale-up is triggered by pods that are unschedulable because no node fits. Scale-down is blocked by pods with local storage, restrictive PDBs, do-not-evict annotations, or nodes above the utilisation threshold.
</details>

<details>
<summary>8. What causes slow-start HPA overshoot and how do you prevent it?</summary>

Pods take minutes to become ready, so the metric stays high and HPA keeps adding replicas. Use scale-up rate limits, correct readiness probes, and pre-warmed or scheduled capacity.
</details>
