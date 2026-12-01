---
id: "ph-k8s-05"
title: "Scheduling and autoscaling"
sidebar_label: "5. Scheduling and autoscaling"
sidebar_position: 5
description: "How the scheduler places pods, affinity, taints, priority and preemption, HPA, VPA and the cluster autoscaler."
---
# Scheduling and autoscaling

> **Purpose:** Build an end-to-end mental model of Kubernetes: API and desired state, scheduling, node execution, networking, storage, security and operations. This is the interview-level overview; use the full chapters for implementation detail.

## Interview quick pass

**Interview quick pass.** The scheduler filters nodes by resource fit, taints/tolerations, affinity, topology and volume constraints, then scores the remaining nodes. Requests drive scheduling; limits constrain runtime consumption. HPA changes replica count from metrics, VPA recommends or adjusts Pod resources, and Cluster Autoscaler changes node capacity when Pods cannot fit. For Pending Pods, read Events before changing YAML. For autoscaling, verify metrics, requests, limits, cooldowns and whether the cluster can actually add capacity.

## 5.18 Scheduling in depth: kube-scheduler, affinity, taints, priority and preemption

### 1. The scheduler's job and model

The scheduler has one job. It finds a node for every pod that has no `spec.nodeName` yet, then writes that choice back as a binding. It reasons over the API server's view of the cluster. That view includes each Node's `allocatable` resources, the requests of pods already placed, labels, taints, volumes and policies. Think of the scheduler as a matchmaker with a clipboard. It looks at each pod that needs a home, checks which nodes have room and fit, picks one, and writes the match down.
It does not see actual utilisation, unless a plugin adds that view. If you assume it does, the placements will surprise you. A useful way to remember this is that the scheduler works from paperwork, not from the floor. Requests and labels are the paperwork. Real GPU usage is on the floor, and the scheduler does not walk the floor unless a plugin sends it there. Its sight of network proximity stops at what labels say. Its sight of GPU health stops at what device plugins, labels and taints expose.
```

Pods pick a profile with `schedulerName: gpu-binpack`. Running several schedulers that manage overlapping nodes without coordination causes races. Profiles inside one scheduler share its cache, so they avoid that race. Before you deploy a second scheduler, check whether a profile inside the existing one can do the job. A quick test is to ask whether the two rules can share one cache. If they can, a profile is almost always the better choice.

### 2. Resource fit and accounting

Most surprising placements start with resource fit. The scheduler does not look at what a pod is using right now. It adds up the `requests` of pods already assigned to a node, including pods that are still starting. Think of requests as seat reservations on a plane. The allocatable amount is the plane's capacity, and a reserved seat counts against capacity whether or not the passenger has boarded yet. It then compares that sum with the node's `allocatable` capacity, which Chapter 5.9 covers.
Limits are ignored for fit, except when requests default to limits. A pod with no requests, a BestEffort pod, counts as 0 for fit, so it can overload a node. Think of it as a passenger with no ticket. The scheduler does not count that seat, so the flight can fill up around it. Use `LimitRange` defaults to avoid that.

### 3. Placement constraints

A team wants its inference pods on H100 nodes in two zones only, and it does not want them on a special edge-GPU machine type. A single label check cannot express that, so the team needs the richer rules below. Placement rules tell the scheduler which nodes your pods may use. Start with the simplest tool. The comments in the YAML below tell you what each rule does. `nodeSelector` is a set of equality checks, and the pod must match all of them. Node affinity is more expressive, and it comes in a hard form and a soft form.
#### nodeSelector and node affinity

### 4. Priority, preemption and disruption

#### PriorityClass
During a busy week, an inference endpoint slows down because a batch training job grabbed the GPUs it needed. Priority is the tool that says which workload should win in that moment. Priority decides which pods matter most when the cluster is full. You set it with a `PriorityClass`, which gives a name to an integer. The two classes below show both extremes. One may preempt running pods, while the other waits in the queue and never evicts anyone. Read the two classes as opposites. The first can push out running pods, so it suits serving traffic that cannot wait. The second is low priority, so it waits behind others in the queue, and its policy says it never evicts a running pod. That makes it a polite class for batch work.

### 8. Debugging scheduling

A pod has been Pending for ten minutes, and the first guess is that the cluster is out of GPUs. The events often say something more specific. When a pod sits in Pending, start with its events. The `FailedScheduling` message gives the count of nodes rejected for each reason. The commands below show the state behind those counts.
Match the event text against this table. In each row, you find the symptom, its likely cause and a fix. Read the table as a translator. It turns the scheduler's terse reason into a plain question, and each question points to one check.

## 5.23 Autoscaling: HPA, VPA, KEDA and the cluster autoscaler

### 1. Layers of autoscaling

A scaling decision passes through several layers before it helps anyone. Think of it as a relay race. The first runner notices that the crowd is growing. The second runner finds a place for the extra people. The third runner brings more seats into the room. If any runner is slow, the whole race slows down. Read the diagram from top to bottom to follow that path.
Each layer reacts to a different signal, and each one works at its own speed. HPA reacts in seconds to minutes. Image pull and model load take minutes. Node provisioning takes minutes in the cloud and hours on hardware, and scale-down stays conservative on purpose. The design problem is to line these speeds up. Replicas that the nodes cannot hold simply become Pending pods, so the layers have to be designed together.

### 2. Horizontal Pod Autoscaler (HPA)

#### Controller and algorithm
Suppose a model server slows down as traffic grows. The Horizontal Pod Autoscaler, or HPA, is the piece that adds replicas in response. A replica is one running copy of the server. The HPA controller runs inside `kube-controller-manager`, and it checks metrics every 15 s by default. You can change that interval with `--horizontal-pod-autoscaler-sync-period`. On each cycle it reads the metrics, works out the desired replica count, and writes that count to the `scale` subresource of its target. The target can be a Deployment, a StatefulSet, a ReplicaSet, or any CRD with scale.

### 3. Vertical Pod Autoscaler (VPA)

Requests often drift away from real usage. The Vertical Pod Autoscaler, or VPA, fixes that by adjusting requests and limits rather than the replica count. Think of it as tailoring a uniform. The number of people in the team stays the same, but each uniform is cut to fit its wearer. It lives in the kubernetes/autoscaler subproject and uses the `VerticalPodAutoscaler` CRD.
VPA has three components. The recommender analyses historical and live usage and produces target, lower and upper bounds. The updater evicts pods whose requests deviate, to apply the new values. The admission controller sets requests on new pods.
```

Each container gets its own recommendation. Use the `Target` value as the baseline for CPU and memory requests. The `Lower Bound` and `Upper Bound` tell you the range that the recommender thinks is safe. A wide gap between the two means the workload is uneven, and you should understand why before you pick a value. The `Uncapped Target` shows what the recommender would choose without your `minAllowed` and `maxAllowed` limits, which is useful when a limit seems to be holding a value down.

### 7. Troubleshooting

When autoscaling misbehaves, the symptom usually points to one layer. Find your symptom in the first column, then check the likely cause and the first thing to look at.
Read the cause in your row before you change a threshold, because a threshold change can hide the real fault. Flapping is the clearest example. Its first-line fix looks like "make the window longer," but the real cause is often a noisy metric or a readiness lag. A longer window only hides the noise, and the noise is still there.

### 9. Common mistakes

- You autoscale GPU model servers on CPU utilisation, or on GPU utilisation alone, and ignore queue depth and KV-cache. The HPA then sees a quiet CPU while users wait in a long line.
- You leave out resource requests, so HPA and CA have nothing to compute with. You also let HPA and VPA fight over CPU or memory.

## What to be able to explain
- Trace a workload from `kubectl apply` through API validation, persistence, scheduling and kubelet/runtime execution.
- Explain how Pods, Deployments, Services, DNS, Ingress and CNI fit together.
- Diagnose Pending, CrashLoopBackOff, ImagePullBackOff, NotReady and unreachable Service symptoms methodically.
- Explain resource requests/limits, probes, storage claims and RBAC at a practical level.
