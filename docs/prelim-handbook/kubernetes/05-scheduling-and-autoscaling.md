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

The scheduler has one job. It finds a node for every pod that has no `spec.nodeName` yet, then writes that choice back as a binding. It reasons over the API server's view of the cluster. That view includes each Node's `allocatable` resources, the requests of pods already placed, labels, taints, volumes and policies. Think of the scheduler as a matchmaker with a clipboard. It looks at each pod that needs a home, checks which nodes have room and fit, picks one, and writes the match down.

It does not see actual utilisation, unless a plugin adds that view. If you assume it does, the placements will surprise you. A useful way to remember this is that the scheduler works from paperwork, not from the floor. Requests and labels are the paperwork. Real GPU usage is on the floor, and the scheduler does not walk the floor unless a plugin sends it there. Its sight of network proximity stops at what labels say. Its sight of GPU health stops at what device plugins, labels and taints expose.

The scheduler works on **one pod at a time**, using a snapshot of the cluster. It has no notion of a job made of many pods unless a plugin supplies one. Every placement decision is therefore made for a single pod, so the scheduler never sees the whole job at once. This is the same host problem as before. Each party is seated alone, so the host cannot notice that the group needs room for all of it together.

Read the diagram from left to right, and follow one pod through it. The queue feeds the scheduling cycle, and each stage narrows the list of candidate nodes until one is chosen. As you read the details below, notice where each stage hands the pod on.

Follow one pod through a concrete run. A pod asks for one GPU. The queue hands it over. Filter rejects every node with no free GPU. Score ranks the rest and prefers one of them. Reserve records the choice, and Bind writes it to the API server. Each stage narrows the list, and no stage ever sees the whole job.

The queue sorts pods by `QueueSort`, which by default means priority first and arrival time second. A pod that fails goes to the unschedulable pool, together with the plugins that rejected it. That pod is retried when an event those plugins care about happens, such as a node being added or changed, a pod being deleted, or a PVC being bound. It is also retried after `podMaxInUnschedulablePodsDuration` of 5 min passes. Backoff grows up to a maximum, which is 10 s by default. Think of the unschedulable pool as a waiting room. A pod sits there until something changes that might help, such as a new node or a deleted pod, or until the safety timer fires.

Filter removes the nodes that cannot run the pod. Its checks include `NodeResourcesFit`, which compares requests with allocatable minus assigned; `NodePorts`; `NodeAffinity` and `NodeSelector`; `TaintToleration`; `InterPodAffinity` for hard rules; and `PodTopologySpread` for hard constraints. They also include the volume plugins `VolumeBinding`, `VolumeZone`, `VolumeRestrictions` and `NodeVolumeLimits`, then `NodeUnschedulable` for cordoned nodes, `NodeName`, `DynamicResources` for DRA, and any custom plugins. In a big cluster, only a fraction of nodes may be examined. That fraction is set by `percentageOfNodesToScore`. Think of Filter as a bouncer with a list of yes-or-no rules. Is there enough memory? Does the pod tolerate this taint? A node that fails any rule is turned away at the door, and Score only ranks the nodes that got in.

PostFilter runs when no node passes Filter. Its default plugin, `DefaultPreemption`, tries to free room by evicting lower-priority pods. See section 5 for how that works.

Score ranks the feasible nodes from 0 to 100, using weights. The plugins involved are `NodeResourcesFit`, whose strategy is `LeastAllocated` by default, `MostAllocated` for bin-packing, or `RequestedToCapacityRatio` for custom curves. The others are `NodeResourcesBalancedAllocation`, `ImageLocality`, which favours nodes that already have the image, and `InterPodAffinity` and `NodeAffinity` for preferred rules. `TaintToleration` prefers fewer intolerable `PreferNoSchedule` taints, `PodTopologySpread` handles soft rules, and `VolumeBinding` completes the list. The highest total wins, and ties are broken randomly. Think of Score as a panel of judges, each giving marks out of 100. The weights are the judges' voting power, so a judge with weight 5 counts five times as much as a judge with weight 1.

Reserve records the placement in the scheduler cache, so the next pod sees it. Permit can hold the pod in a waiting state. Coscheduling and gang plugins wait here until the whole group can be placed, then release it. Bind writes the Binding, or lets a plugin write it, asynchronously. If something fails, `Unreserve` rolls the placement back. Reserve is like writing a name on a table card before the guests arrive, so the next guest sees the table is taken. Permit is the host holding a group at the door until the whole party is ready to be seated.

Scheduler behaviour is set in `KubeSchedulerConfiguration`. It defines profiles, which are named schedulers, each with its own plugin sets, weights and arguments. A pod selects its profile through `pod.spec.schedulerName`. You choose the plugin sets, weights and arguments for each profile. The same configuration also sets `percentageOfNodesToScore`, `parallelism`, leader election and extenders. Extenders are webhooks, and they are deprecated in favour of plugins. The example below has a `gpu-binpack` profile that uses `MostAllocated` to fill nodes before opening new ones, and a `default-scheduler` profile that spreads pods. Think of profiles as menus in one kitchen. The kitchen is shared, and each menu picks its own dishes and portions. A pod orders from a menu by name.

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

Pods pick a profile with `schedulerName: gpu-binpack`. Running several schedulers that manage overlapping nodes without coordination causes races. Profiles inside one scheduler share its cache, so they avoid that race. Before you deploy a second scheduler, check whether a profile inside the existing one can do the job. A quick test is to ask whether the two rules can share one cache. If they can, a profile is almost always the better choice.

### 2. Resource fit and accounting

Most surprising placements start with resource fit. The scheduler does not look at what a pod is using right now. It adds up the `requests` of pods already assigned to a node, including pods that are still starting. Think of requests as seat reservations on a plane. The allocatable amount is the plane's capacity, and a reserved seat counts against capacity whether or not the passenger has boarded yet. It then compares that sum with the node's `allocatable` capacity, which Chapter 5.9 covers.

Limits are ignored for fit, except when requests default to limits. A pod with no requests, a BestEffort pod, counts as 0 for fit, so it can overload a node. Think of it as a passenger with no ticket. The scheduler does not count that seat, so the flight can fill up around it. Use `LimitRange` defaults to avoid that.

Extended resources such as `nvidia.com/gpu`, `rdma/*` and hugepages are integers. Device plugins advertise them in `status.capacity/allocatable`, and you request them in `limits`, where requests equal limits. GPU counting is by number, not identity. Think of it as counting chairs rather than naming them. The scheduler knows that a room has free chairs, but it does not know which chairs are which. The scheduler knows that a node has 8 free GPUs, but not which 8. The kubelet device manager picks the specific devices, using `GetPreferredAllocation` hints for NVLink-aware choices. Fractional GPUs exist only through MIG, time-slicing or MPS, which advertise separate resource names such as `nvidia.com/mig-1g.10gb`, or through DRA.

Init containers and sidecars change the request math. The effective pod request is max(largest init container, sum of app containers) (+ sidecar contributions), plus RuntimeClass overhead. Think of the init container as a setup crew that finishes before the main crew starts. The scheduler reserves room for whichever is larger, the setup crew or the main crew, and then adds any sidecars that stay on the job for the whole run. Pod overhead, ephemeral storage and PVC attach limits per node are also filters.

Fragmentation is the subtle one. Take a cluster with 64 GPUs free, spread as 4 per node. No single node can run an 8-GPU pod, even though 64 GPUs are free in total. Several fixes help. You can use a bin-packing profile (`MostAllocated`) for GPU nodes and keep node pools homogeneous in size. You can schedule large jobs first with priority, and reserve whole nodes for multi-GPU jobs using taints or labels. Descheduling by preemption or consolidation can defragment the cluster, and gang or queue systems can admit big jobs once capacity exists. Think of the 64 free GPUs as single chairs scattered across many rooms. You can seat a party of four in one room, but not a party of eight, even though the total number of empty chairs is enough. Fragmentation is that problem, and each fix gathers the empty chairs into fewer rooms. Size GPU pools so that your largest job fits on one node.

### 3. Placement constraints

![Placement constraints](/img/linux-prelims/80b-k8s-placement-constraints.jpg)

*Figure: Node selectors, affinity, taints and tolerations, topology spread.*

A team wants its inference pods on H100 nodes in two zones only, and it does not want them on a special edge-GPU machine type. A single label check cannot express that, so the team needs the richer rules below. Placement rules tell the scheduler which nodes your pods may use. Start with the simplest tool. The comments in the YAML below tell you what each rule does. `nodeSelector` is a set of equality checks, and the pod must match all of them. Node affinity is more expressive, and it comes in a hard form and a soft form.

#### nodeSelector and node affinity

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

Read the affinity block from the outside in. The `nodeSelector` is a plain equality check, and the pod must match it. Inside the required block there is one term, so its two expressions are AND'd. The node must be in one of the two zones, and it must not be the excluded machine type. If you added a second term, the two terms would be OR'd instead. The preferred block excludes nothing. It only adds weight to nodes in `domain-3`, and the scorer uses that weight when it ranks the nodes that passed.

The operators are `In`, `NotIn`, `Exists`, `DoesNotExist`, `Gt` and `Lt`. `IgnoredDuringExecution` means that a running pod is not evicted when node labels change. Think of it as a rule that applies at the door only. A pod already inside stays put when someone relabels the room, and the rule is checked again only for pods that are being placed. Labels come from several sources. The kubelet supplies zone, region, hostname, os, arch and instance-type. Cloud providers add their own, and NFD adds CPU flags and PCI devices. GPU Feature Discovery supplies `nvidia.com/gpu.product`, `.count`, `.memory` and `nvidia.com/mig.capable`. Your own platform labels cover rack, rail, NVLink domain or clique, pool, tenant and lifecycle.

#### Pod affinity and anti-affinity

Consider a vLLM replica that shares a node with another replica of the same service. If that node fails, both replicas disappear at once, and the service loses more capacity than it planned for. A pod anti-affinity rule expresses the opposite intent. Pod affinity attracts or repels pods relative to the topology domains of other pods. The `topologyKey` is a node label that defines the domain. `kubernetes.io/hostname` makes the domain a single node, `topology.kubernetes.io/zone` makes it a zone, and a rack label makes it a rack.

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

Pod affinity is expensive. It costs O(pods × nodes) per cycle. Avoid cluster-wide `required` anti-affinity at thousands of nodes, because it is slow and brittle. Prefer `topologySpreadConstraints` when you want spreading. A practical habit is to ask, whenever you write a cluster-wide required anti-affinity, whether a spread constraint says the same thing more cheaply. The `namespaceSelector` field and the newer `matchLabelKeys` and `mismatchLabelKeys` fields refine the target set.

#### Topology spread constraints

A zone goes down, and three replicas of an inference service all sat in that zone. The service is now completely offline, even though the other zones were healthy. Spread constraints are the tool that prevents this arrangement.

```yaml
topologySpreadConstraints:
  - maxSkew: 1
    topologyKey: topology.kubernetes.io/zone
    whenUnsatisfiable: DoNotSchedule                     # or ScheduleAnyway (soft)
    labelSelector: { matchLabels: { app: vllm } }
    matchLabelKeys: [pod-template-hash]                  # skew computed per ReplicaSet revision
    minDomains: 3
```

`maxSkew` bounds the difference in matching-pod counts between the most and least populated domains. Use it for HA spreading across zones, nodes or racks, and combine hostname and zone constraints. With `maxSkew: 1`, the counts in any two domains may differ by at most 1. Think of it as dealing cards around a table. No seat may hold more than one card more than any other seat, so each new card goes to the emptiest seat. The counts stay even as replicas are added. The fields `nodeAffinityPolicy` and `nodeTaintsPolicy` control whether non-matching nodes count as domains.

#### Taints and tolerations

Think of a taint as a "staff only" sign on a door. A toleration is a staff badge. The sign keeps guests out, and the badge lets a staff member through. The badge does not make the staff member walk through that door, though. A node selector or affinity does that job.

A taint on a node has the form `key=value:effect`. It repels any pod that does not tolerate it. `NoSchedule` stops new pods from being scheduled onto the node. `PreferNoSchedule` is only a soft preference. `NoExecute` also evicts running pods that do not tolerate it, and `tolerationSeconds` can limit how long they stay.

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

Read the second toleration closely. The comment gives the default as 300 seconds. This toleration shortens that wait to 60 seconds, which speeds up failover at the cost of moving pods sooner. Shorter is not always better, because a brief network blip can then move a pod that would have recovered on its own.

The system adds some taints on its own. They are `node.kubernetes.io/not-ready`, `unreachable`, `memory-pressure`, `disk-pressure`, `pid-pressure`, `network-unavailable`, and `unschedulable` for a cordoned node. Clouds add an `uninitialized` taint.

Taints support a few common patterns. A dedicated GPU pool combines a taint with a node label. Its workloads need the toleration and also a `nodeSelector` or affinity, because a toleration only permits placement. A per-tenant pool uses a taint such as `tenant=a`. A spot or preemptible pool is tainted, and only workloads that checkpoint should tolerate it. Think of that taint as a warning sign that says the nodes may disappear. Only workloads built to resume from a checkpoint should walk in. Reserved system nodes complete the list.

Admission plugins such as `ExtendedResourceToleration` can add tolerations automatically for pods that request `nvidia.com/gpu`, when nodes are tainted by that key. Users then need not add tolerations themselves.

#### Spreading replicas across failure domains

Running several replicas helps only when they do not share a failure. Say a web server has three replicas, and all three land in one zone. A zone outage takes every replica down together. Placement rules are how you keep replicas apart, so one bad zone cannot remove the whole service. Think of the replicas as eggs in a carton. Putting all of them in one compartment means dropping one box loses everything, so the rules spread the eggs across compartments.

Pod anti-affinity is the first tool. It tells the scheduler to avoid nodes that already run a replica of the same workload. The rule below prefers to spread the `my-web-server` Pods across zones, using the `zone` label on each node:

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

Read the anti-affinity rule above as a preference. It asks the scheduler to lean away from nodes that already run a replica. A preference can be overridden when the cluster is crowded, which is one reason the next tool exists. Anti-affinity has a limit. It can prefer a spread, or it can require one replica per domain. It cannot promise an even split. Topology spread constraints fill that gap. They tell the scheduler to spread the workload across the topology. The example below uses `maxSkew: 1` across zones, based on the `zone` label of nodes:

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

With `whenUnsatisfiable: DoNotSchedule`, a Pod that would break the rule stays pending. Both mechanisms apply only to Pods that are being scheduled now. They do not move Pods that are already running. If your app runs several instances, use one of these placement features. Otherwise the scheduler may place your workload in a way that gives you no real failure tolerance.

### 4. Priority, preemption and disruption

![Priority, preemption and disruption](/img/linux-prelims/80c-k8s-priority-preemption-pdb.jpg)

*Figure: PriorityClass, preemption, PodDisruptionBudget and drain.*

#### PriorityClass

During a busy week, an inference endpoint slows down because a batch training job grabbed the GPUs it needed. Priority is the tool that says which workload should win in that moment. Priority decides which pods matter most when the cluster is full. You set it with a `PriorityClass`, which gives a name to an integer. The two classes below show both extremes. One may preempt running pods, while the other waits in the queue and never evicts anyone. Read the two classes as opposites. The first can push out running pods, so it suits serving traffic that cannot wait. The second is low priority, so it waits behind others in the queue, and its policy says it never evicts a running pod. That makes it a polite class for batch work.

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

Think of priority values as floors in a tower. Higher floors win the elevator. The system classes sit on the top floors, so core components are not pushed out by user workloads. Priority is an integer, and a larger value means more important. The system classes `system-cluster-critical` (2000000000) and `system-node-critical` (2000001000) are reserved for core components. User values should stay well below them. A class with `globalDefault: true` sets the default priority for pods that name no class. At most one class may do this. If none exists, the default is 0.

Priority does three jobs. It orders the scheduling queue, it decides which pods become preemption victims, and it influences the order of node-pressure eviction. Keep those three jobs apart in your head. Queue order decides which pod is tried first. Victim selection decides which running pods get evicted. Eviction order decides which pods a node drops first under pressure. When a priority change seems to have no effect, check which of the three you were expecting it to change. Node-pressure eviction comes after QoS and over-request, which 5.9 covers.

Think of preemption as the scheduler asking a question: if it cleared these lower-priority pods off that node, would the new pod fit? It runs that question as a simulation first. Only when the answer is yes does it evict anyone. Preemption happens in PostFilter, when a high-priority pod fits on no node. The scheduler simulates removing lower-priority pods on candidate nodes. It respects PodDisruptionBudgets on a best-effort basis, and it allows for graceful termination.

The scheduler then picks the candidate node that needs the fewest victims. The ranking considers the fewest PDB violations, the lowest highest-victim priority, the fewest victims and the latest start time. It sets `status.nominatedNodeName` and deletes the victims, which finish their grace periods. The preemptor schedules once resources free up, though other pods may take the room in the meantime. You will see the victims terminate before the preemptor runs. A pod with `preemptionPolicy: Never` moves ahead in the queue, but it never evicts anyone.

Watch out for a few pitfalls. Preemption can cascade, because a victim gets rescheduled and may preempt other pods in turn. Think of it as a row of dominoes. One eviction pushes a victim back into the queue, and that victim can knock over a third pod on another node.

Killing one pod of a multi-pod training job wastes the progress of the whole job. The other pods sit idle until the operator restarts them all. Give training pods non-preemptible, higher or equal priority within their tier, or use queue-level preemption. Kueue preempts whole workloads and stays checkpoint-aware. Make sure workloads handle SIGTERM by checkpointing. Consider a synchronous job of 64 pods, where every rank waits on the others at each step. Evicting one rank stops the collective, so every other rank sits idle until a replacement arrives. That is why the advice above favours decisions made at the queue level.

Priority inversion happens when low-priority pods hold resources that high-priority pods need, and the high-priority pods cannot preempt them because of PDBs or affinity. Abuse of the `system-*` classes is another risk, and ResourceQuota scopes `PriorityClass` restricts it. Finally, high-priority pods can starve others forever.

Think of a PodDisruptionBudget as a staffing minimum on a shift. The shift manager can take people off the floor for a planned break only while the minimum is still met. A PodDisruptionBudget protects availability from voluntary disruption, such as drains, the autoscaler and, on a best-effort basis, preemption. You set it with `minAvailable` or `maxUnavailable`, plus `unhealthyPodEvictionPolicy`. For a single-replica job, `maxUnavailable: 0` blocks node drains (5.19), so prefer Job-level resilience.

Think of the tier set as lanes on a highway. Infrastructure gets its own lane. Inference gets a fast lane that others cannot merge into. Batch training shares the middle lanes, and spot work takes whichever lane is empty. For AI platforms, you can use a common tier set like this. `system-*` covers infrastructure. `inference-prod` is high. `training-high/normal` tiers do not preempt each other, and quota controls them. `interactive-notebook` is medium, with time limits. `training-best-effort/spot` is low, preemptible, and should checkpoint often. Pair these tiers with Kueue preemption policies (section 6), so the queue system, rather than raw Kubernetes preemption, settles contention among batch jobs.

### 8. Debugging scheduling

A pod has been Pending for ten minutes, and the first guess is that the cluster is out of GPUs. The events often say something more specific. When a pod sits in Pending, start with its events. The `FailedScheduling` message gives the count of nodes rejected for each reason. The commands below show the state behind those counts.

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

Match the event text against this table. In each row, you find the symptom, its likely cause and a fix. Read the table as a translator. It turns the scheduler's terse reason into a plain question, and each question points to one check.

| Symptom | Likely cause | Fix |
|---|---|---|
| `Insufficient nvidia.com/gpu` but GPUs free | GPUs used by non-listed pods (e.g., terminating, in other namespaces), device plugin not updated, fragmentation, node cordoned | `describe node` allocated; check plugin; defrag; uncordon |
| `didn't match Pod's node affinity/selector` | Labels missing (GFD not running), typos | Check labels, NFD/GFD DaemonSets |
| `untolerated taint` | Missing toleration | Add toleration/enable ExtendedResourceToleration |
| `didn't satisfy existing pods anti-affinity rules` / `topology spread constraints` | Too strict required rules | Relax to preferred, add capacity/domains, adjust `maxSkew` |
| `volume node affinity conflict` | PV zone differs from schedulable nodes | `WaitForFirstConsumer`, same-zone capacity (5.17) |
| `pod has unbound immediate PersistentVolumeClaims` | PVC pending | Fix storage class/provisioner |
| Pending forever with Kueue | Not admitted: quota, flavor mismatch, wrong queue label, `suspend` | `describe workload`, ClusterQueue status |
| Pods scheduled then `TopologyAffinityError` | Kubelet topology policy rejects | Align policy/NUMA-aware scheduling/DRA |
| Training job partially running | No gang control | Use Kueue/Volcano/PodGroup |
| Preempted unexpectedly | Higher-priority pod needed room | Review PriorityClasses, `preemptionPolicy`, PDB; use Kueue to decide |
| Hot node, empty neighbours | `LeastAllocated` vs requests not reflecting usage; node affinity pull | Scoring strategy, spread constraints, descheduler, load-aware scoring |
| Scheduling slow at scale | Heavy plugins (inter-pod affinity), API latency, single scheduler throughput | Reduce affinity, tune percentage, check API (5.5), batch admission |
| DRA claim pending | No matching ResourceSlice/device attributes, driver not running | `get resourceslices`, driver pods, CEL expression |

For a Kueue pod stuck in Pending, start with `kubectl describe workload`, because the admission state usually explains it. Think of the workload object as an admission letter. Until it says admitted, the pods do not exist yet, so checking the pods first wastes time.

### 11. Common mistakes

Most scheduling incidents come from a small set of mistakes. Each one looked reasonable on the day it was made.

A toleration only permits a pod to land on a tainted node. It does not attract the pod there. Dedicated pools fail when the node selectors or affinity are missing. Required pod anti-affinity at large scale is slow and brittle, and `topologyKey` is easy to misuse.

Running distributed jobs without gang or queue control leads to partial starts that hold GPUs. Priority inflation, where everything is "critical", makes preemption worse. Preempting single pods of multi-pod jobs wastes their work, and preemptible work without checkpoints loses everything on eviction.

PDBs that block all evictions cause trouble, and so do PDBs on single-replica workloads. Relying on `nodeName` or manual scheduling hacks bypasses the checks that protect you.

Ignoring fragmentation is common when you use a spreading policy on GPU pools. Mixing heterogeneous GPU types in one pool, without labels or resource names, gives the scheduler no way to tell them apart.

Assuming the scheduler sees GPU utilisation or health is another trap. Leaving unhealthy GPUs schedulable lets the scheduler place work on hardware that cannot run it. Running multiple schedulers or profiles over the same nodes without coordination causes races.

A kubelet topology policy stricter than the scheduler's awareness leads to pods that are rejected after binding. Misreading `FailedScheduling` messages is the last trap, because the counts are per reason and may overlap.

### 12. Interview angles

These are the questions an interviewer is likely to ask about this chapter. Each one tests whether you can explain the mechanism, not just name the feature. Give the mechanism first, then the example that shows it working or failing.

- "How does kube-scheduler pick a node? Explain filters, scores, and the binding cycle."
- "Taints vs node affinity; why do GPU pools need both?"
- "Pod anti-affinity vs topology spread constraints."
- "Explain priority and preemption; what can go wrong with training jobs?"
- "Why is the default scheduler unsuitable for distributed training? How do Kueue and Volcano solve it?"
- "How do you avoid GPU fragmentation?"
- "How do you make scheduling topology-aware (NUMA, NVLink, rack)? What is DRA?"
- "A pod is Pending with 'Insufficient nvidia.com/gpu' but monitoring shows idle GPUs. Why?"

Work through the last question end to end, using the debugging steps in section 8.

### Checkpoint questions (20)

<details>
<summary>1. What are the three internal queues inside `kube-scheduler` (`activeQ`, `backoffQ`, `unschedulablePods`), and how do Pods move between them?</summary>

Three queues hold pending pods, and knowing them helps you see where a stuck Pod waits. The first is `activeQ`, a priority heap sorted by `QueueSort`. The highest `PriorityClass` comes first, then the earliest timestamp. The scheduler's main loop pops the next Pod to schedule from here.

When a Pod fails `Filter`, and then `PostFilter` preemption, because no node currently fits, it moves into `unschedulablePods`. It is tagged with the exact plugin events that could make it schedulable, such as `NodeAdd`, `PodDelete`, `PvAdd` or `NodeLabelChange`. It waits there without using CPU cycles, until a matching cluster event occurs or the 5-minute `podMaxInUnschedulablePodsDuration` safety timer fires.

A Pod in `backoffQ` has been woken by a cluster event, or it failed with a transient error. It waits there for an exponential backoff interval, from `1s` up to `10s`, before it moves into `activeQ`. This stops one unschedulable Pod from monopolizing the scheduling loop.
</details>

<details>
<summary>2. Walk through the extension points of the Kubernetes Scheduling Framework in execution order, and distinguish the Scheduling Cycle from the Binding Cycle.</summary>

The Scheduling Cycle runs serially, one Pod at a time, against an in-memory snapshot of the cluster cache. Its steps run in this order.

1. `PreFilter` precomputes pod-level state and checks basic invariants.
2. `Filter` runs in parallel across candidate nodes. It eliminates nodes that cannot run the Pod, using `NodeResourcesFit`, `NodeAffinity`, `TaintToleration`, `VolumeBinding` and `PodTopologySpread`.
3. `PostFilter` runs only if zero nodes passed `Filter`. `DefaultPreemption` simulates evicting lower-priority pods to find a feasible node, which it records as `nominatedNodeName`.
4. `PreScore`, `Score` and `NormalizeScore` run in parallel across the feasible nodes. They rank the surviving nodes from `0` to `100`, multiplied by plugin weights. The highest total score wins.
5. `Reserve` optimistically updates the scheduler's in-memory cache. The very next Pod's serial cycle then sees those resources as taken.
6. `Permit` approves, denies or holds the Pod in a `Wait` state. The `Coscheduling` gang plugins use that state until all `minMember` pods in a `PodGroup` reach `Permit`.

The Binding Cycle runs asynchronously, in goroutines, so slow API writes do not block the next Pod. Its step is 7. `PreBind`, `Bind` and `PostBind` write the `Binding` (`spec.nodeName`) to `kube-apiserver`. If binding fails, `Unreserve` is called instead.
</details>

<details>
<summary>3. Why can `kubectl describe pod` report `0/20 nodes are available: 20 Insufficient nvidia.com/gpu` even when Grafana (`DCGM_FI_DEV_GPU_UTIL`) shows that 12 of those nodes have 0% GPU utilization?</summary>

`kube-scheduler` schedules strictly from `resources.requests`, and from `limits` for extended resources, compared with `Node.status.allocatable`. It never looks at real-time GPU or CPU utilization from `DCGM` or `metrics-server`.

Suppose you find interactive Jupyter notebooks, hung zombie Jobs or un-terminated Pods that have requested `nvidia.com/gpu: 8` on those 12 nodes. The scheduler then counts all 8 GPUs as 100% allocated, even if the processes inside those Pods are completely idle. Two other causes are possible. The `nvidia-device-plugin` DaemonSet may have crashed or marked GPUs unhealthy, so `allocatable["nvidia.com/gpu"]` dropped to 0. Or GPU fragmentation may have left 4 free GPUs per node when the new Pod requests 8.
</details>

<details>
<summary>4. How does `LeastAllocated` (the default `NodeResourcesFit` scoring strategy) cause GPU Fragmentation, and how does a `MostAllocated` (`gpu-binpack`) scheduler profile prevent it?</summary>

Take four 8-GPU nodes, which give 32 GPUs in total. Users submit eight 1-GPU inference Pods, followed by three 8-GPU training Pods.

With `LeastAllocated`, the default spread, `kube-scheduler` prefers the nodes with the most free resources. It places two 1-GPU pods on each of the four nodes. Every node now has only 6 free GPUs, which is 4 x 6 = 24 free GPUs in total. As a result, all three 8-GPU training Pods sit stuck in `Pending` with `Insufficient nvidia.com/gpu`.

With `MostAllocated`, through the `gpu-binpack` profile that weights `nvidia.com/gpu: 5`, `kube-scheduler` packs all eight 1-GPU pods onto Node 0. Node 0 then has 0 free GPUs. Nodes 1, 2 and 3 stay completely empty, with 8 free GPUs each, so all three 8-GPU training Pods schedule immediately.
</details>

<details>
<summary>5. Why do you need BOTH a Taint + Toleration AND a `nodeSelector` / `nodeAffinity` to dedicate a GPU node pool to GPU workloads?</summary>

The taint `nvidia.com/gpu=present:NoSchedule` repels Pods that lack a matching toleration. That keeps CPU-only Pods off the expensive GPU nodes. However, a toleration only permits a Pod to land on a tainted node. It does not stop a GPU Pod from being scheduled onto an untainted, CPU-only node. That can happen if you match on a non-GPU resource, or before the device plugin registers.

The `nodeSelector` or `nodeAffinity` on `nvidia.com/gpu.product: NVIDIA-H100-80GB-HBM3` attracts the Pod and restricts it to nodes that carry that label. Using both guarantees that CPU Pods never land on GPU nodes, and that GPU Pods land only on the intended GPU SKU pool.
</details>

<details>
<summary>6. In `nodeAffinity.requiredDuringSchedulingIgnoredDuringExecution`, how are multiple `nodeSelectorTerms` combined versus multiple `matchExpressions` inside a single term?</summary>

Multiple items under `nodeSelectorTerms` are OR'd. The Pod can schedule onto a node that satisfies at least one `nodeSelectorTerm`.

Multiple items under `matchExpressions` inside a single `nodeSelectorTerm` are AND'd. The node must satisfy every `matchExpression` in that term.
</details>

<details>
<summary>7. Why should you prefer `topologySpreadConstraints` over `requiredDuringScheduling` `podAntiAffinity` for spreading inference replicas across zones or nodes?</summary>

There are three reasons. First, a `required` `podAntiAffinity` with `topologyKey: kubernetes.io/hostname` caps the replica count at the number of nodes. If you have 8 GPU nodes and scale a `Deployment` from 8 to 10 replicas during a traffic spike, or during a `maxSurge: 1` rolling update, replicas 9 and 10 stay `Pending` for good.

Second, `topologySpreadConstraints` with `maxSkew: 1` balances replicas evenly across domains. That means 1 per node across 8 nodes, then 2 per node when you scale to 16 replicas. It does not deadlock when `replicas > domains`. Its `matchLabelKeys: [pod-template-hash]` option lets a rolling update spread the new ReplicaSet revision independently of the old one.

Third, cluster-wide `required` `podAntiAffinity` is one of the slowest plugins in `kube-scheduler`, at `O(Pods * Nodes)`.
</details>

<details>
<summary>8. What does `preemptionPolicy: Never` on a `PriorityClass` do, and why is it ideal for batch GPU training queues?</summary>

By default, `preemptionPolicy: PreemptLowerPriority` applies. A higher-priority Pod that cannot fit evicts running lower-priority Pods. On a multi-node training cluster, that can kill one rank of a 32-node job that is 90% done.

Setting `preemptionPolicy: Never` on a `PriorityClass` gives the Pod high priority in the scheduling queue, `activeQ`. It jumps ahead of lower-priority pending Pods, so it can claim the next GPUs that become free naturally. It never evicts Pods that are already running.
</details>

<details>
<summary>9. When `DefaultPreemption` runs during `PostFilter`, what is `status.nominatedNodeName`, and is the preempting Pod guaranteed to get that node?</summary>

Suppose `DefaultPreemption` selects `gpu-node-03`. It sends graceful `DELETE` requests to the lower-priority victim Pods on that node. The victims take `terminationGracePeriodSeconds`, for example 30–120s, to exit. During that wait, `kube-scheduler` sets `pod.status.nominatedNodeName = "gpu-node-03"` on the high-priority preemptor Pod. Other scheduler cycles then know that `gpu-node-03` is reserved for it.

The reservation is not an absolute lock, though. An even higher-priority Pod can arrive while the victims are still terminating, and it can claim `gpu-node-03`. Or another node may free up first, and the preemptor can bind there instead.
</details>

<details>
<summary>10. Explain the \"Gang-Scheduling Resource Hold-and-Wait Deadlock\" when two 4-Pod distributed training jobs are submitted to a cluster with 6 free GPU nodes.</summary>

Suppose Job A needs 4 nodes, because all 4 ranks must start before the `torchrun` collective rendezvous can proceed. Job B also needs 4 nodes. The cluster has 6 free nodes.

With the default pod-by-pod `kube-scheduler`, 3 Pods of Job A and 3 Pods of Job B land on those 6 nodes. Job A's 3 Pods sit at 0% GPU utilization, waiting for rank 3, which is `Pending`. Job B's 3 Pods do the same thing.

Neither job can ever finish to free its nodes, and neither can start its 4th Pod. That leaves 100% of the cluster's GPUs deadlocked forever.
</details>

<details>
<summary>11. How does `Kueue` prevent gang-scheduling deadlocks without replacing `kube-scheduler`?</summary>

Kueue operates at the Workload Admission layer, above `kube-scheduler`. It works in four steps.

1. Every submitted `Job`, `JobSet`, `PyTorchJob`, `MPIJob` or `RayJob` starts with `suspend: true`, or with `schedulingGates` on its Pods. As a result, zero Pods are created when the job is submitted.
2. Kueue creates an internal `Workload` object. It sums the total resources the whole job needs, which is 4 x 8 = 32 GPUs in this example.
3. Kueue admits the `Workload` only when the `ClusterQueue`, and its `Cohort`, have enough quota for all of the job's pods at once. Admission sets `suspend: false` and injects the `ResourceFlavor` nodeSelectors and tolerations.
4. Once unsuspended, all 4 Pods are created and scheduled by the standard `kube-scheduler`, without competing against jobs that have not been admitted. If any pod fails to become Ready in time, `waitForPodsReady` evicts and re-queues the whole workload.
</details>

<details>
<summary>12. In `Kueue`, explain how `ResourceFlavor`, `LocalQueue`, `ClusterQueue`, and `Cohort` (`nominalQuota`, `borrowingLimit`, `lendingLimit`) work together.</summary>

A `ResourceFlavor`, such as `h100-ondemand`, `h100-spot` or `l4-infer`, defines a hardware tier by its node labels and taints.

A `LocalQueue` is namespaced, for example `research-ns/research-gpu`. It is the queue name that developers put in their job labels, as in `kueue.x-k8s.io/queue-name: research-gpu`, and it points to a `ClusterQueue`.

A `ClusterQueue` is cluster-scoped, for example `research`. It holds the actual quotas for each `ResourceFlavor`.
- `nominalQuota: 128` is the team's guaranteed baseline GPU quota.
- `borrowingLimit: 64` is the most extra GPUs this team can borrow from idle peers in the same `Cohort`. That allows up to $128 + 64 = 192$ GPUs in total.
- `lendingLimit: 32` is the most idle GPUs from this team's `nominalQuota` that other teams in the `Cohort` may borrow.

The `Cohort`, here `gpu-fleet`, links several `ClusterQueue`s, so team A can burst onto team B's idle GPUs. When team B submits a job, Kueue, with `reclaimWithinCohort: Any`, preempts team A's borrowed workload at whole-job granularity. Team B then immediately reclaims its guaranteed `nominalQuota`.
</details>

<details>
<summary>13. Compare `Kueue` and `Volcano` for batch GPU scheduling.</summary>

Kueue, from SIG Scheduling, is a Kubernetes-native queueing and quota controller. It works with the standard `kube-scheduler`, the Cluster Autoscaler (`ProvisioningRequest`), `Job`, `JobSet`, the Kubeflow Training Operator and KubeRay. It is lightweight and non-intrusive, and it supports Topology-Aware Scheduling (`TAS`) and multi-cluster dispatch (`MultiKueue`).

Volcano, from CNCF, is a full replacement batch scheduler binary. It is selected with `schedulerName: volcano`, and it has its own `PodGroup`, `Queue` and `vcjob` CRDs. Its action pipeline runs `enqueue -> allocate -> preempt -> reclaim -> backfill`. It supports DRF (Dominant Resource Fairness), gang scheduling, and network-topology awareness through `HyperNode`.
</details>

<details>
<summary>14. Why does `kubelet`'s `Topology Manager` (`single-numa-node`) sometimes reject Pods *after* `kube-scheduler` binds them, and what two mechanisms make `kube-scheduler` NUMA-aware?</summary>

Standard `Node.status.allocatable` reports only node-wide totals, such as 64 CPUs, 512Gi RAM and 8 GPUs across 2 NUMA sockets. Suppose NUMA 0 has 4 free CPUs and 0 free GPUs, while NUMA 1 has 0 free CPUs and 4 free GPUs. `kube-scheduler` then sees 4 CPUs and 4 GPUs free on the node, so it binds the Pod. `kubelet` rejects it with `TopologyAffinityError`.

Two solutions give `kube-scheduler` per-NUMA visibility.
1. The `NodeResourceTopology` (`NRT`) CRD and the `NodeResourceTopologyMatch` scheduler plugin. The Node Feature Discovery (`NFD`) Topology Updater publishes per-NUMA-zone free CPU, memory and device counts in `NodeResourceTopology` CRs. The scheduler plugin filters on those during the `Filter` phase.
2. Dynamic Resource Allocation (`DRA`, `resource.k8s.io`).
</details>

<details>
<summary>15. How does Dynamic Resource Allocation (`DRA`: `ResourceSlice`, `DeviceClass`, `ResourceClaim`, `ResourceClaimTemplate`) work in `kube-scheduler`?</summary>

The node's DRA driver, `nvidia-dra-driver-gpu`, publishes `ResourceSlice` objects to the API server. They describe every physical GPU, MIG slice and NIC on the node, along with rich attributes such as `productName`, `memory`, `pcieRoot`, `numaNode` and `nvlinkDomain`.

A workload references a `ResourceClaimTemplate`. That template uses CEL expressions, such as `device.attributes['gpu.nvidia.com'].productName == 'NVIDIA H100 80GB HBM3'`, and `constraints`, such as `matchAttribute: "resource.kubernetes.io/pcieRoot"`.

During the scheduling cycle, the built-in `DynamicResources` plugin in `kube-scheduler` evaluates the CEL selectors and topology constraints against the cluster's `ResourceSlice`s. It selects both the node and the exact hardware devices before binding the Pod.
</details>

<details>
<summary>16. How does `Kueue` Topology-Aware Scheduling (`TAS`) or rack/block node labeling keep multi-node training jobs within a single InfiniBand leaf switch or NVLink domain?</summary>

Nodes are labeled with their physical fabric hierarchy, such as `cloud.google.com/gce-topology-block`, `topology.example.com/ib-leaf: leaf-03`, `topology.example.com/rack: rack-07` and `nvidia.com/nvlink-CliqueId`. When Kueue admits a 16-node `JobSet` or `PyTorchJob` that requests `TAS`, using `kueue.x-k8s.io/podset-required-topology: "topology.example.com/ib-leaf"`, it checks free capacity grouped by topology domain. It then pins all 16 Pods to one InfiniBand leaf switch, or to the smallest set of racks. NCCL all-reduce traffic therefore stays 1 hop inside a single leaf switch, rather than traversing spine links.
</details>

<details>
<summary>17. What does `percentageOfNodesToScore` in `KubeSchedulerConfiguration` do on a 5,000-node cluster?</summary>

On a 5,000-node cluster, running `Filter` and `Score` plugins across all 5,000 nodes for every single Pod would limit scheduling throughput. When `percentageOfNodesToScore` is set, for example to `50`, or to an adaptive value that drops to `5`–`10%` on huge clusters, `kube-scheduler` iterates through nodes in round-robin zones. It stops filtering as soon as it finds `percentageOfNodesToScore` feasible nodes, with a minimum of 100 nodes, and then scores only that subset. On the next Pod, it resumes the scan where it left off, so every node is covered fairly.
</details>

<details>
<summary>18. Why is running two separate scheduler binaries (e.g., `kube-scheduler` and a second custom scheduler) over the SAME set of nodes dangerous, and how do Scheduler Profiles avoid it?</summary>

`kube-scheduler` uses an in-memory optimistic cache, updated by `Reserve`, during its serial scheduling cycle, and it writes `Binding`s asynchronously. Two separate scheduler processes working on the same nodes do not share that cache. Both can therefore assign two 8-GPU Pods to the same 8-GPU node at the same time. This is a scheduling race conflict, and `kubelet` rejects one Pod with `OutOfnvidia.com/gpu`.

Multiple Scheduler Profiles, such as `default-scheduler` and `gpu-binpack`, avoid this. They are defined inside a single `KubeSchedulerConfiguration` process. Different workloads can use different scoring strategies, `LeastAllocated` or `MostAllocated`, while they share one unified in-memory node cache with zero races.
</details>

<details>
<summary>19. How do you read a multi-reason `FailedScheduling` event message (`0/20 nodes are available: 8 Insufficient nvidia.com/gpu, 6 node(s) had untolerated taint, 10 node(s) didn't match Pod's node affinity`)?</summary>

When you read the message, each plugin that rejects a node during `Filter` increments its own counter. A single node can be rejected by several plugins at once, which is why $8 + 6 + 10 = 24 > 20$ nodes.

1. First, check `nodeAffinity` or `nodeSelector` (`10 node(s) didn't match`) and `untolerated taint` (`6 node(s)`). They show which node pool your Pod was actually targeting. Here, that is an 8-node GPU pool, while 12 other nodes belong to CPU or other pools.
2. Within the 8 nodes of the target GPU pool, all 8 failed with `Insufficient nvidia.com/gpu`. That means the target pool is full or fragmented.
</details>

<details>
<summary>20. When should you run the Kubernetes `Descheduler` on an AI cluster, and which workloads must be excluded from it?</summary>

The Descheduler runs as a periodic Job or Deployment. It evicts running Pods whose placement has drifted from optimal. For example, it can consolidate fragmented nodes using `LowNodeUtilization`, `RemovePodsHavingTooManyRestarts`, `RemovePodsViolatingNodeTaints` or `RemovePodsViolatingTopologySpreadConstraint`.

You can enable it for stateless microservices, web gateways, and multi-replica inference `Deployment`s that are protected by a `PodDisruptionBudget` (`PDB`).

Strictly exclude all batch and distributed GPU training Pods. Use `descheduler.alpha.kubernetes.io/evict: "false"` or a priority or namespace exclusion. Evicting a single running Pod restarts an entire multi-node training step.
</details>

## 5.23 Autoscaling: HPA, VPA, KEDA and the cluster autoscaler

### 1. Layers of autoscaling

![Layers of autoscaling](/img/linux-prelims/81a-k8s-autoscaling-layers.jpg)

*Figure: HPA, VPA, node autoscaling and KEDA, and how they interact.*

A scaling decision passes through several layers before it helps anyone. Think of it as a relay race. The first runner notices that the crowd is growing. The second runner finds a place for the extra people. The third runner brings more seats into the room. If any runner is slow, the whole race slows down. Read the diagram from top to bottom to follow that path.

Each layer reacts to a different signal, and each one works at its own speed. HPA reacts in seconds to minutes. Image pull and model load take minutes. Node provisioning takes minutes in the cloud and hours on hardware, and scale-down stays conservative on purpose. The design problem is to line these speeds up. Replicas that the nodes cannot hold simply become Pending pods, so the layers have to be designed together.

Here is a walkthrough of one spike, from start to finish. Traffic doubles at a moment we will call time zero. The metric reaches the HPA within a short delay. The HPA asks for more replicas, and the new pods are created but cannot be scheduled, because the existing GPU nodes are full. Those pods become Pending. The Cluster Autoscaler sees the Pending pods and asks the cloud for a new node. The node boots, installs its drivers and joins the cluster. The scheduler places the waiting pods on it. Only then does the new replica pull its image, load its weights and pass readiness. Each step is reasonable on its own. Together they explain why a spike can take many minutes to clear, even when every component is working.

Before you tune any single layer, check whether the layers around it can keep pace. A fast HPA with a slow node layer just produces a long list of Pending pods. A fast node layer with a slow model load just produces idle GPUs that wait for the model to finish loading.

#### When not to autoscale

Autoscaling sounds like a free win, but it adds a system you must set up, watch, and tune again. Ask first whether the payoff is worth that work. If your traffic stays fairly steady, the simplest plan may be to size the app for its busiest hours and leave it there. A fixed fleet that is always ready is easier to reason about than a moving one.

The same logic applies to predictable load. If traffic rises at the same hours each day, adjusting capacity by hand at those times may take little effort. Adopt autoscaling when its long-term benefit outweighs the cost of building and maintaining it. A good test is to ask who will look at the scaling graphs when something goes wrong. If the answer is nobody, the autoscaler will eventually surprise you.

### 2. Horizontal Pod Autoscaler (HPA)

#### Controller and algorithm

Suppose a model server slows down as traffic grows. The Horizontal Pod Autoscaler, or HPA, is the piece that adds replicas in response. A replica is one running copy of the server. The HPA controller runs inside `kube-controller-manager`, and it checks metrics every 15 s by default. You can change that interval with `--horizontal-pod-autoscaler-sync-period`. On each cycle it reads the metrics, works out the desired replica count, and writes that count to the `scale` subresource of its target. The target can be a Deployment, a StatefulSet, a ReplicaSet, or any CRD with scale.

The core formula is a ratio. The desired count is the current count multiplied by the current metric value divided by the target value, rounded up.

`desiredReplicas = ceil(currentReplicas × currentMetricValue / targetMetricValue )`

Read the formula as a question. If the metric is twice its target, the controller asks how many replicas it would need to bring the metric back down. With two replicas running at twice the target, the answer is four. With four replicas running at the target, the answer is still four, so nothing changes. The ratio is what drives every decision, and the ceiling function always rounds up, so a fraction of a replica becomes a whole extra pod.

When the metric sits above its target, the count goes up. When it sits below, the count comes down. The details matter as much as the formula. If you define several metrics, HPA computes each one and uses the largest result. A ±10% tolerance band (`--horizontal-pod-autoscaler-tolerance` 0.1) stops small fluctuations from causing jitter. Jitter means the replica count bouncing up and down by one pod over and over, which wastes time and makes graphs hard to read. HPA also handles pods it cannot measure conservatively. It excludes unready pods, and it treats missing metrics as 0% for scale-up and as 100% for scale-down. Both choices push the controller toward caution. It will not add capacity on a guess, and it will not remove capacity on a guess.

HPA also avoids reacting to warm-up CPU. The `--horizontal-pod-autoscaler-cpu-initialization-period` of 5 min and the initial readiness delay give new pods time to settle. A new process uses extra CPU while it starts, and that spike should not be read as real load. Finally, HPA clamps the result to `minReplicas` and `maxReplicas`, and it respects `behavior` policies.

The manifest below combines three metrics with a `behavior` block. Notice that the CPU target is a percentage of requests, while the custom and external targets are averages across pods or totals divided by replicas.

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

Walk through the manifest from top to bottom. The `scaleTargetRef` names the Deployment that the HPA controls. The `minReplicas` and `maxReplicas` lines set the floor and the ceiling. Then the `metrics` list holds three separate questions. Each one produces its own answer, and HPA keeps the largest of the three. The `behavior` block controls the speed of changes. The `scaleUp` block says that the count may at most double each minute, or grow by four pods, whichever is larger. The `scaleDown` block says that the controller looks back over ten minutes before it removes pods, and it removes at most ten percent per two minutes.

#### Metric types

Each metric type reads from a different API, and that choice decides what you can scale on.

| Type | Source API | Example |
|---|---|---|
| **Resource** | `metrics.k8s.io` (metrics-server, from kubelet/cAdvisor) | CPU/memory average utilisation (relative to **requests**) or average value |
| **ContainerResource** | `metrics.k8s.io` per container | Scale on the app container only, ignoring sidecars |
| **Pods** | `custom.metrics.k8s.io` (Prometheus Adapter, KEDA, vendor adapters) | Per-pod `requests_in_flight`, `queue_length_per_pod` |
| **Object** | `custom.metrics.k8s.io` for a single object | Ingress `requests_per_second`, a Service's metric |
| **External** | `external.metrics.k8s.io` (KEDA, Prometheus Adapter, cloud adapters) | SQS queue length, Pub/Sub backlog, global QPS |

Utilisation metrics need **requests set** on all containers, because HPA computes percentages of requests. Without requests, the metric is unavailable. Memory is a poor scaling signal, since memory does not fall after load drops, so use it with care. A process that grew its heap during a busy hour often keeps that heap for a long time, even when the traffic is gone. The HPA would then see high memory and keep the replicas alive.

Freshness adds delay as well. Metrics-server scrapes kubelets every 15 s or so, and you can configure the resolution through a `--horizontal-pod-autoscaler-...` pipeline. Custom metrics add the Prometheus scrape interval of 15 to 30 s, plus the adapter delay. The lag from load to a new replica is therefore often 30 to 90 s, plus pod startup. Measure that lag once, because it sets the floor for how fast your system can ever react.

#### Behaviour tuning

Tuning `behavior` comes down to a few choices. Scale up fast and scale down slowly. A short or zero scale-up stabilisation window with generous policies lets capacity arrive quickly. A long scale-down window of 5 to 15 minutes avoids flapping and the wasteful churn of expensive-to-start GPU model servers. Setting `selectPolicy: Disabled` freezes scaling in one direction.

A stabilisation window is easiest to picture as a rolling memory. At each cycle, the HPA records what it wants to do. For scale-down, it looks back over the whole window and uses the highest recent recommendation. So a brief dip in traffic does not remove replicas, because the memory still remembers the busy minutes before the dip. Only a sustained quiet period lets the count fall.

Use `minReplicas` as the safety net for latency, because it pays the cold start cost up front. Use `maxReplicas` as a cost and capacity cap, tied to quotas and GPU availability.

Readiness matters most. A new pod does not count until it is ready. If readiness takes 8 minutes because the model has to load, the metric stays high while the pods start, and HPA may keep adding replicas and overshoot. The mitigations are rate limits in `behavior.scaleUp`, accurate startup and readiness probes, pre-warmed capacity, and predictive or scheduled scaling with KEDA cron. HPA already treats unready pods conservatively, so the readiness timing is the part you have to get right.

For a GPU model server, set the scale-down window and measure your readiness time before you change anything else. The readiness time is the number that tells you how long a new replica is useless. Every other setting should be chosen with that number in front of you.

### 3. Vertical Pod Autoscaler (VPA)

Requests often drift away from real usage. The Vertical Pod Autoscaler, or VPA, fixes that by adjusting requests and limits rather than the replica count. Think of it as tailoring a uniform. The number of people in the team stays the same, but each uniform is cut to fit its wearer. It lives in the kubernetes/autoscaler subproject and uses the `VerticalPodAutoscaler` CRD.

VPA has three components. The recommender analyses historical and live usage and produces target, lower and upper bounds. The updater evicts pods whose requests deviate, to apply the new values. The admission controller sets requests on new pods.

The three parts split the work the way a tailoring shop does. The recommender is the tailor who measures the customer over several weeks and writes down the right size. The updater is the person who calls the customer in and takes the current garment away for alteration. The admission controller is the counter clerk who hands out the correct size for every new order. Because the updater must evict a pod to apply a change, the shop has to take the customer's current garment away first, which is why the disruption matters for pods that cannot be interrupted.

`Off` only makes recommendations. `Initial` sets requests when a pod is created. `Recreate`/`Auto` evict and recreate pods with new requests. `InPlaceOrRecreate` uses the newer in-place resize, which changes CPU and memory without restarts where supported. Policies such as `minAllowed`, `maxAllowed`, `controlledResources` and `controlledValues` (`RequestsOnly` or `RequestsAndLimits`) set the boundaries. The boundaries matter because a recommendation can be too low or too high for a workload that needs a floor, such as a model server that cannot start with less memory than its weights require.

Use recommendation mode to right-size the CPU and memory requests of services and data-prep jobs. Avoid `Auto` for GPU model servers. A restart costs minutes there, and model weights dominate their fixed memory. A model server that restarts to take a new memory value must load its weights again, and that is the slow part of its start.

If you let HPA and VPA act on the same CPU or memory metric, they fight each other. HPA on custom or external metrics with VPA on resources is acceptable. The reason is that each controller then owns a different question. HPA answers how many copies. VPA answers how big each copy should be.

VPA also works as a cost lens. Compare requests with actual usage, as described in 5.22, and bound the results with `LimitRange`. Watch the caveats: the recommender's history period, OOM events that raise memory, JVM and PyTorch memory behaviour, and bursty workloads. An OOM event is an out-of-memory kill, where the kernel stops a process that used more memory than its limit allowed. After one OOM, VPA raises the memory value, which is the right response. The caveat is that a rare spike can push the recommendation far above what a normal day needs. Goldilocks from Fairwinds shows VPA recommendations for each namespace.

Start with `Off` and read the recommendations before you let VPA change any pod.

#### Off mode as a tuning aid

Many apps reach production before anyone knows how much CPU and memory they really use. Deadlines leave little time for load testing and profiling. Teams then request generous amounts as a safety margin, and the cluster ends up poorly utilized. The margin feels safe, but it is paid for by every node in the cluster.

VPA in `Off` mode can close that gap. It studies real traffic and recommends values, but it never changes or evicts a pod. Engineers review the numbers and set the requests by hand. This keeps workloads from being evicted at peak times, which matters most when an app does not yet shut down gracefully. It also saves the work of reading usage metrics and calculating values yourself. In this role VPA is a tuning aid, not an autoscaler.

To read the recommendations, run `kubectl describe vpa <vpa name>` and look at the `Status` section. The output looks like this.

```
Recommendation:
  Container Recommendations:
    Container Name: coredns
      Lower Bound:
        Cpu: 25m
        Memory: 262144k
      Target:
        Cpu: 25m
        Memory: 262144k
      Uncapped Target:
        Cpu: 25m
        Memory: 262144k
      Upper Bound:
        Cpu: 427m
        Memory: 916943343
```

Each container gets its own recommendation. Use the `Target` value as the baseline for CPU and memory requests. The `Lower Bound` and `Upper Bound` tell you the range that the recommender thinks is safe. A wide gap between the two means the workload is uneven, and you should understand why before you pick a value. The `Uncapped Target` shows what the recommender would choose without your `minAllowed` and `maxAllowed` limits, which is useful when a limit seems to be holding a value down.

### 7. Troubleshooting

When autoscaling misbehaves, the symptom usually points to one layer. Find your symptom in the first column, then check the likely cause and the first thing to look at.

| Symptom | Likely cause | Check/fix |
|---|---|---|
| HPA `<unknown>` metric / `FailedGetResourceMetric` | metrics-server missing/unhealthy, no CPU requests, kubelet cert issues | `kubectl top pods`, metrics-server logs, set requests |
| HPA not scaling despite load | Metric below target, tolerance band, readiness/initialisation delay, `maxReplicas` hit, pods unready | `kubectl describe hpa` conditions/events, raw metrics, behaviour policies |
| Flapping (scale up/down repeatedly) | Short scale-down window, noisy metric, readiness lag | Increase stabilisation, smooth metric (Prometheus `avg_over_time`), widen target |
| Scale-up creates Pending pods | No node capacity; CA not configured/disabled; quota | `kubectl get pods -o wide`, CA logs/status ConfigMap, quotas/Kueue |
| CA won't scale up | Pod can't fit any node group template (GPU label/taint mismatch), node group at max, CA lacks permissions, `unregistered` nodes | `kubectl -n kube-system logs deploy/cluster-autoscaler`, `kubectl get cm cluster-autoscaler-status -o yaml` |
| CA won't scale down | Blocking pods (local storage, PDB, annotations), utilisation above threshold, recently added | CA logs "cannot be removed" reasons; add `safe-to-evict`, adjust thresholds |
| Karpenter launches wrong instance | Requirements too loose; spot interruptions | Tighten requirements, set limits, capacity-type |
| Over-scaling inference | HPA reacts to queue spikes faster than model start; metrics double counting across replicas | Cap scale-up rate, scale on per-replica metric, pre-warm |
| Costs unexpectedly high | `minReplicas` high, no scale-down, idle node pools, spot fallback to on-demand | Dashboards for replicas/nodes vs load, budgets, schedules |
| VPA evicting pods repeatedly | Auto mode with fluctuating recommendations | Use Off/Initial; set bounds; PDBs |
| KEDA not scaling from zero | Trigger authentication, scaler errors, wrong namespace, HPA conflicts (existing HPA on same target) | `kubectl describe scaledobject`, operator logs; remove duplicate HPAs |

Read the cause in your row before you change a threshold, because a threshold change can hide the real fault. Flapping is the clearest example. Its first-line fix looks like "make the window longer," but the real cause is often a noisy metric or a readiness lag. A longer window only hides the noise, and the noise is still there.

Here is a worked example of the flapping row. The graph shows the replica count rising and falling every few minutes, even though the traffic is steady. First, check whether the metric itself is noisy, by plotting it alone. Second, check the readiness time of a new pod, because a slow pod makes the metric look high while it starts. Third, check the scale-down window. Only after those three checks should you smooth the metric or widen the target. Doing it in that order usually shows the real fault in a few minutes.

### 9. Common mistakes

- You autoscale GPU model servers on CPU utilisation, or on GPU utilisation alone, and ignore queue depth and KV-cache. The HPA then sees a quiet CPU while users wait in a long line.
- You leave out resource requests, so HPA and CA have nothing to compute with. You also let HPA and VPA fight over CPU or memory.
- You set scale-down windows that are too short for slow-start workloads, or you set `minReplicas` to 0 for latency-critical GPU services. A short window removes capacity that the next spike needs, and a zero floor makes the next user wait for a full cold start.
- You assume node autoscaling is fast and guaranteed for GPUs, with no reservations and a `maxReplicas` above the capacity you have. The pods then sit Pending for a long time, and the dashboards show a scaling event that never finished.
- PDBs, local storage or unannotated pods block the CA, and then you blame it for "not scaling down." The autoscaler is doing its job, and the blocker is the thing to fix.
- Karpenter consolidation disrupts your training jobs because you forgot `do-not-disrupt`. A consolidation that removes a node mid-run restarts the whole training step for every rank on it.
- You use HPA for training jobs, or you expect elastic training to work without checkpointing or rendezvous support. A rendezvous is the step where distributed workers find each other again after a change, and it needs a recent checkpoint to resume from.
- You forget to bound autoscaling with quotas or budgets, and the costs exceed your plans. An autoscaler with no ceiling is a blank cheque.
- You ignore metrics pipeline lag, or you run adapters that are not highly available. When the adapter dies, the HPA freezes, and the freeze hides the problem until the next spike.
- You test autoscaling only with uniform synthetic prompts. Real traffic mixes short and long prompts, and the mix changes how long each replica stays busy.

### 10. Interview angles

- How does the HPA compute desired replicas? What are stabilisation windows and tolerance?
- What metrics would you autoscale an LLM inference deployment on, and why not GPU utilisation?
- HPA vs VPA vs KEDA vs cluster autoscaler vs Karpenter: what are the roles, and how do they interact?
- How do you handle slow model start times in autoscaling?
- Why does the cluster autoscaler fail to scale down? How do you fix it?
- How do you scale node pools for multi-node training jobs that need all-or-nothing capacity?
- Scale to zero for GPU services: what are the pros, the cons and the mitigations?
- How would you design autoscaling and cost controls for a shared GPU inference platform?

A good answer to the last question moves through the layers in order. Start with the signal, then the pod layer, then the node layer, and then the cost guardrails. Name one failure mode for each layer. Interviewers often care more about the failure modes than about the happy path.

### Checkpoint questions (20)

<details>
<summary>1. State the core HPA replica formula (Production Kubernetes Chapter 13), and explain how HPA handles (a) the $\pm 10\%$ tolerance band and (b) multiple metrics defined on the same HPA.</summary>

- **Core formula:**
  `desiredReplicas = ceil(currentReplicas * (currentMetricValue / targetMetricValue))`
- **$\pm 10\%$ tolerance band (`--horizontal-pod-autoscaler-tolerance=0.1`):** If the ratio `currentMetricValue / targetMetricValue` falls between **`0.90` and `1.10`**, HPA makes **no change** to the replica count. That stops constant one-pod jitter from minor load changes.
- **Multiple metrics:** HPA works out the formula for each metric in `spec.metrics[]`, and it picks the **maximum** proposed replica count.
</details>

<details>
<summary>2. Why does `kubectl get hpa` show `<unknown>/60%` for CPU utilization (`FailedGetResourceMetric`), and what two things must be present for `type: Resource` CPU scaling to work?</summary>

For `type: Resource` with `averageUtilization: 60` to compute a percentage, two things must be in place.
1. **`metrics-server` (`metrics.k8s.io/v1beta1`) must be installed and healthy** in the cluster. Check it with `kubectl top pods`.
2. **Every container in the target Pod must declare `resources.requests.cpu`.** HPA defines utilization as current CPU usage divided by requested CPU, not by node capacity or limits. If any container in the Pod omits `requests.cpu`, HPA has no denominator, so it reports `<unknown>`. The exception is `ContainerResource`, which you can scope to a specific container.
</details>

<details>
<summary>3. In HPAv2 `spec.behavior`, how do `scaleUp.policies` (`selectPolicy: Max`) and `scaleDown.stabilizationWindowSeconds: 600` work?</summary>

- **`scaleUp.policies` with `selectPolicy: Max`:** Suppose `currentReplicas = 4`. `Percent: 100` allows scaling to $4 \times 2 = 8$, and `Pods: 4` allows scaling to $4 + 4 = 8$, per 60 seconds. `selectPolicy: Max` takes the larger of the two step sizes, but scale-up is still capped at +100% per minute. A sudden queue spike, while new 70B Pods are still loading weights, therefore cannot spawn 40 replicas at once. That is the protection against slow-start overshoot.
- **`scaleDown.stabilizationWindowSeconds: 600` (10 minutes):** HPA keeps every desired-replica recommendation from the past 10 minutes, and it picks the **highest** one in that rolling window. Replicas go away only after traffic has stayed low for a full 10 minutes.
</details>

<details>
<summary>4. Why is `DCGM_FI_DEV_GPU_UTIL` (raw GPU utilization %) often a misleading metric for autoscaling an LLM inference server (`vLLM` / `Triton` / `TensorRT-LLM`), and what metrics should you use instead?</summary>

`DCGM_FI_DEV_GPU_UTIL` measures the share of time, over the sample interval, during which at least one CUDA kernel was running on the GPU. It does not distinguish between one token and a full batch of 128 requests. Continuous batching in `vLLM` runs decode iterations back to back, even for a single active user stream. So the metric often jumps to 90–100% with just one or two users, while the GPU still has 95% of its KV-cache and compute throughput available.

Use these signals instead.
1. **Waiting request queue depth per replica:** `vllm:num_requests_waiting` (or `nv_inference_pending_request_count` in Triton). A target of, for example, 1–5 waiting requests per pod works well.
2. **KV-cache memory utilization:** `vllm:gpu_cache_usage_perc`. Scale up when it stays above $> 75–80\%$.
3. **Active in-flight concurrency per replica** (`vllm:num_requests_running`).
</details>

<details>
<summary>5. What are the three Kubernetes Metrics APIs (`metrics.k8s.io`, `custom.metrics.k8s.io`, `external.metrics.k8s.io`), and which component serves each?</summary>

1. **`metrics.k8s.io` (Resource Metrics API):** `metrics-server` serves this API. It gives only current Pod and Node CPU and memory usage, which feeds `kubectl top` and the HPA `Resource` and `ContainerResource` metrics.
2. **`custom.metrics.k8s.io` (Custom Metrics API):** `prometheus-adapter` serves this API, or a Datadog or custom adapter. It gives you any metric tied to a Kubernetes object, such as a `Pods` metric like `vllm_requests_waiting` per Pod, or an `Object` metric on an Ingress or Service.
3. **`external.metrics.k8s.io` (External Metrics API):** `keda-operator-metrics-apiserver` serves this API, or `prometheus-adapter` or a cloud adapter does. It gives metrics from outside Kubernetes, such as `kafka_consumergroup_lag`, AWS SQS queue length, or GCP Pub/Sub backlog.
</details>

<details>
<summary>6. What are the three components of the Vertical Pod Autoscaler (`VPA`), and what are its four `updateMode` values (Production Kubernetes Chapter 13)?</summary>

- **Three VPA components:**
  1. **`vpa-recommender`** watches historical and live resource usage from `metrics-server` or Prometheus. It computes the `target`, `lowerBound`, `upperBound` and `uncappedTarget` CPU and memory requests.
  2. **`vpa-updater`** compares the running Pods' requests with the recommendation. In `Recreate` or `Auto` mode, it evicts the Pods that need resizing.
  3. **`vpa-admission-controller`** is a mutating webhook. It overwrites `resources.requests` (and, in proportion, `limits`) on new or recreated Pods with the recommendation.
- **Four `updateMode` values:**
  - **`Off`** is the safest option and the most widely used in production. It only computes recommendations in `vpa.status.recommendation`, which Goldilocks can visualize. It never changes or evicts Pods.
  - **`Initial`** sets requests only when a Pod is first created, and it never evicts running Pods.
  - **`Recreate` / `Auto`** evict and recreate running Pods when recommendations diverge significantly.
  - **`InPlaceOrRecreate`** uses Kubernetes In-Place Pod Vertical Scaling to resize the CPU and memory cgroups without restarting the container, when that is possible.
</details>

<details>
<summary>7. Why must you NEVER run `HPA` and `VPA` (`Auto`/`Recreate`) on the same CPU or memory metric simultaneously (Production Kubernetes Chapter 13)?</summary>

If both watch CPU utilization on the same Deployment, they work against each other. When load rises, HPA adds replicas to spread it out. At the same moment, VPA evicts Pods to give each one a larger CPU request. A larger request lowers the usage-to-request percentage that HPA sees, so HPA scales back down. The two controllers end up in an unstable oscillation loop. Use VPA in `Off` mode, or let it size memory, and pair HPA with custom or external request metrics such as queue depth or RPS.
</details>

<details>
<summary>8. How does `KEDA` achieve Scale-to-Zero (`0 <-> 1` replicas) when standard Kubernetes HPA has a minimum of `minReplicas: 1`?</summary>

Standard HPA (`autoscaling/v2`) cannot scale a Deployment to `0` by default. The exception is the `HPAScaleToZero` alpha or beta feature gate for object and external metrics. The reason is that `0 * ratio = 0`. KEDA (`keda-operator`) splits the work into two phases.
1. **`0 <-> 1`, the activation phase, is owned by `keda-operator`.** KEDA polls the external trigger, such as Kafka, SQS, Prometheus or Cron. When every trigger stays below `activationThreshold` for `cooldownPeriod` (default `300s`), KEDA scales the Deployment straight to `0` replicas. When a trigger becomes active, such as one message arriving in SQS, KEDA scales the Deployment from `0` to `1` replica.
2. **`1 <-> N`, the proportional phase, is owned by the KEDA-managed `HPA`.** Once there is at least $\ge 1$ replica, the underlying HorizontalPodAutoscaler scales between `1` and `maxReplicaCount`, using KEDA's external metrics server.
</details>

<details>
<summary>9. When should you use KEDA's `ScaledJob` instead of `ScaledObject` for GPU workloads?</summary>

- **`ScaledObject`** scales a long-running **`Deployment` or `StatefulSet`** up and down. It suits online HTTP or gRPC inference servers and fast consumers that work through queue items in under a second.
- **`ScaledJob`** creates one-off Kubernetes `Job` Pods, one for each queued work item, up to `maxReplicaCount` parallel Jobs. It suits **long-running batch GPU tasks**, such as a 20-minute video transcode, batch document OCR or embedding, or a Whisper transcription job for each SQS message. Scaling a Deployment down mid-task would kill a worker that is 18 minutes into a 20-minute job. Each `ScaledJob` Pod runs to completion and exits with `0` cleanly.
</details>

<details>
<summary>10. How does `Knative Serving` / `KServe` serverless mode handle incoming HTTP requests while a scaled-to-zero GPU model server is cold-starting (`0 -> 1`)?</summary>

If KEDA scales a standard Kubernetes `Deployment` to `0`, any HTTP request that reaches its `Service` while `replicas == 0` fails at once, with `Connection refused` or `503 Service Unavailable`. The reason is that the `EndpointSlice` is empty.

**Knative Serving**, which `KServe` uses in serverless mode, solves this with its `Activator` component. When a revision scales to `0` replicas, Knative points the Service's network path at the `activator` proxy. When the first HTTP request arrives, the `activator` holds it in memory and triggers the autoscaler (`KPA`) to start a `vLLM` Pod, from `0` to `1`. Once that Pod passes readiness, the `activator` forwards the held request to it, so the request is not dropped.
</details>

<details>
<summary>11. What triggers the `Cluster Autoscaler` (`CA`) to scale UP a node group, and what do its five `expander` strategies do?</summary>

- **Scale-up trigger:** The Cluster Autoscaler never looks at node CPU or GPU utilization to decide to scale up. It acts only when one or more Pods are unschedulable (Pending with `FailedScheduling` because of insufficient resources), and a simulated node from a managed node group would pass all the scheduler `Filter` predicates for that Pending Pod.
- **Five `--expander` strategies,** used when several node groups could fit the Pending Pod:
  1. **`random` (default)**
  2. **`least-waste`** picks the group that leaves the least idle CPU and memory after the Pending Pods are placed.
  3. **`most-pods`** picks the group that can schedule the most Pending Pods.
  4. **`price`** picks the cheapest group.
  5. **`priority`** uses a user-defined priority ConfigMap (`kube-system/cluster-autoscaler-priority-expander`). That suits GPU clusters well, because it prefers reserved or committed GPU groups first, then spot GPU pools, and finally on-demand burst pools.
</details>

<details>
<summary>12. Under what conditions does `Cluster Autoscaler` scale DOWN a node, and what five things prevent a node from being scaled down?</summary>

A node becomes a scale-down candidate when its CPU, memory and GPU requests stay below `--scale-down-utilization-threshold` (default `0.5`, or 50%) for `--scale-down-unneeded-time` (default `10m`). All the movable Pods on it must also be simulated onto other nodes in the cluster. Five things block that.
1. A Pod has the annotation `cluster-autoscaler.kubernetes.io/safe-to-evict: "false"`.
2. A Pod uses local node storage (`emptyDir` or `hostPath`), unless it is annotated `safe-to-evict: "true"` or `--skip-nodes-with-local-storage=false` is set.
3. A Pod's `PodDisruptionBudget` (`PDB`) has `disruptionsAllowed == 0`.
4. A standalone Pod not owned by a controller (`ReplicaSet`, `StatefulSet` or `Job`) blocks the node. So does a non-DaemonSet kube-system Pod without a PDB, when `--skip-nodes-with-system-pods=true` is set.
5. A Pod has hard node affinity or anti-affinity that stops it from fitting on any other node.
</details>

<details>
<summary>13. Walk through the `cluster-overprovisioner` ("Pause Pod") pattern from *Production Kubernetes* Chapter 13.</summary>

Starting a new cloud GPU VM and loading its drivers takes 5 to 15 minutes. If you wait for a production spike to create Pending Pods before scale-up begins, you break your latency SLOs. The `cluster-overprovisioner` pattern avoids that wait in five steps.
1. Create a `PriorityClass` named `overprovisioning` with a negative value (`value: -10`). Real workloads use priority $\ge 0$.
2. Deploy a `Deployment` that runs the small `registry.k8s.io/pause` image, with `priorityClassName: overprovisioning`. Its resource requests equal one or two warm GPU nodes (`nvidia.com/gpu: 8`).
3. In steady state, the `pause` Pod occupies a warm, fully initialized GPU node.
4. When HPA scales out a real inference Deployment, `kube-scheduler` immediately preempts the `-10` priority `pause` Pod. It then schedules the real inference Pod onto the warm GPU node in **0 seconds**.
5. The preempted `pause` Pod becomes Pending. That immediately triggers the Cluster Autoscaler to provision a new warm buffer node in the background, for the *next* spike.
</details>

<details>
<summary>14. How does `Karpenter` differ from the `Cluster Autoscaler`, and why must you set `karpenter.sh/do-not-disrupt: "true"` on GPU training Pods?</summary>

- **Cluster Autoscaler** works on pre-created, fixed-shape cloud **Auto Scaling Groups (`ASG`s / `MIG`s)**, where every node in a group has the same instance type.
- **Karpenter** works without node groups. It watches Pending Pods directly and calls cloud fleet APIs (`CreateFleet`) to launch the best mix of instance types, sizes, zones and capacity types. That mix matches a declarative **`NodePool`** and **`EC2NodeClass`**.
- **Why `karpenter.sh/do-not-disrupt: "true"` is required on training Pods:** Karpenter runs node consolidation all the time (`consolidationPolicy: WhenEmptyOrUnderutilized`). It replaces nodes with cheaper or smaller instances, or packs Pods onto fewer nodes. If it consolidates a node that runs a stateful or multi-node GPU training job, it evicts the training rank and restarts the training step. Set `karpenter.sh/do-not-disrupt: "true"` on the training Pods, or set `consolidationPolicy: WhenEmpty` on the training `NodePool`, so Karpenter leaves them alone until the Job finishes.
</details>

<details>
<summary>15. Why does reactive `Cluster Autoscaler` scale-up fail for multi-node distributed GPU training jobs in scarce cloud regions, and how does `ProvisioningRequest` + `Kueue` solve it?</summary>

Suppose you submit a 16-node (128-GPU) `PyTorchJob`, and the cloud region has only 10 H100 VMs available right now.
- With reactive `Cluster Autoscaler`, the cloud provisions 10 H100 VMs, which start billing at about $80 an hour each. The remaining 6 VMs fail with `InsufficientInstanceCapacity`. Your 16-node job cannot start on 10 nodes, so those 10 expensive H100 nodes sit 100% idle and keep burning money.
- With **`ProvisioningRequest` (`autoscaling.x-k8s.io`)** connected through a Kueue `AdmissionCheck`, such as GKE Dynamic Workload Scheduler or queued provisioning, Kueue keeps the job suspended, with `0` Pods and `0` VMs billed. It then sends an atomic capacity request for all 16 nodes to the cloud provider. Kueue admits the job only when the provider guarantees and provisions all 16 nodes together.
</details>

<details>
<summary>16. What causes "Slow-Start HPA Overshoot" on a 70B LLM Deployment that takes 6 minutes to load weights, and what three settings prevent it?</summary>

Suppose 4 replicas are serving at 100% queue saturation, and HPA scales the Deployment from `4` to `8` replicas at `T=0`.
- During minutes `0..6`, the four new Pods are still downloading and loading 140 GB of weights (`Ready=False`). All incoming traffic therefore still hits the original four Pods, and the average waiting queue on the Ready Pods stays high.
- If `behavior.scaleUp` is unthrottled, the next sync cycles (`T=1m, 2m, 3m`) still see a high metric. HPA then scales `8 -> 16 -> 32`, which overshoots actual demand by far.

Three settings prevent this.
1. **Rate-limit `behavior.scaleUp.policies`** to match your model's startup time. For example, allow at most `+50%` or `+4` Pods per `periodSeconds: 300`, which is 5 minutes.
2. **Use accurate `startupProbe` and `readinessProbe` settings.** HPAv2 leaves unready Pods out of `Pods` and `Resource` averages automatically. You should scale on the average queue depth per ready Pod, not on an un-normalized sum.
3. **Accelerate the cold start** with pre-pulled images, local NVMe and parallel-FS weight caching, and KEDA `cron` pre-warming before known traffic peaks.
</details>

<details>
<summary>17. How do you combine `KEDA` `cron` triggers and `prometheus` triggers on the same `ScaledObject` to handle predictable weekday morning traffic surges?</summary>

When a `ScaledObject` has several triggers, such as a `prometheus` trigger on `vllm:num_requests_waiting > 5` and a `cron` trigger for `0 8 * * 1-5` to `0 20 * * 1-5` with `desiredReplicas: "8"`, KEDA checks all of them. It scales to the **maximum** desired replica count across the active triggers.
- At 08:00 UTC, Monday to Friday, the `cron` trigger scales the pool to a floor of 8 warm replicas before user traffic arrives.
- If traffic spikes so the `prometheus` trigger needs 16 replicas, HPA scales up to 16. The pool never drops below 8 until 20:00 UTC.
- After 20:00 UTC the `cron` trigger deactivates (`0`), so the pool can scale down to `minReplicaCount` overnight.
</details>

<details>
<summary>18. What happens to an `HPA`-managed Deployment if `metrics-server` or `prometheus-adapter` goes down?</summary>

When HPA cannot fetch metrics (`ScalingActive=False`, `Reason: FailedGetResourceMetric` or `FailedGetPodsMetric`), it fails safe and freezes the current replica count.
- It refuses to scale down, so a monitoring outage never removes production serving capacity.
- It also cannot scale up for new bursts until the metrics pipeline recovers. Run `metrics-server` and `prometheus-adapter` (or `keda-metrics-apiserver`) with $\ge 2$ HA replicas. Alert on `kube_horizontalpodautoscaler_status_condition{condition="ScalingActive", status="false"} == 1`.
</details>

<details>
<summary>19. Why does `GitOps` (`Argo CD` / `Flux`) revert `HPA`-scaled replicas back to the static number in Git if you aren't careful, and how do you fix it?</summary>

If your `Deployment` YAML in Git sets `spec.replicas: 2`, and an `HPA` scales the live Deployment up to `12` replicas at peak, the next Argo CD sync sees a difference between Git (`2`) and the live cluster (`12`). It then scales the Deployment back down to `2`, which causes an immediate production outage.

Make two changes to any HPA- or KEDA-managed Deployment in GitOps.
1. **Omit `spec.replicas` from the `Deployment` YAML in Git**, and let `HPA.spec.minReplicas` set the starting floor.
2. **Tell Argo CD to ignore `/spec/replicas` differences**, with `ignoreDifferences: [{group: "apps", kind: "Deployment", jsonPointers: ["/spec/replicas"]}]`.
</details>

<details>
<summary>20. How does `KubeRay` autoscale a `RayCluster` or `RayService` on Kubernetes?</summary>

`KubeRay` does not use a standard Kubernetes HPA. Instead, it runs an in-cluster Ray Autoscaler sidecar container inside the Ray head Pod.
1. The Ray Autoscaler watches the logical resource demands in the Ray distributed scheduler. Those are `ray.remote` tasks and actors that request `num_gpus=1`, and placement groups.
2. When pending Ray tasks or actors need more capacity than the Ray workers provide, the Ray Autoscaler patches the `workerGroupSpecs[].replicas` field of the `RayCluster` CRD, within `minReplicas`..`maxReplicas`.
3. The `kuberay-operator` creates the new Ray worker Pods. Those can in turn trigger `Cluster Autoscaler` or `Karpenter` if new GPU nodes are needed. When a Ray worker sits idle for `idleTimeoutSeconds`, the Ray Autoscaler drains it and removes that worker Pod.
</details>
