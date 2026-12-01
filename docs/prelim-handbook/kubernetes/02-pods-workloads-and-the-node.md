---
id: "ph-k8s-02"
title: "Pods, workloads, pod lifecycle and the kubelet"
sidebar_label: "2. Pods, workloads, kubelet"
sidebar_position: 2
description: "Pod spec, resources and QoS, Deployments, StatefulSets, DaemonSets, Jobs, the life of a pod, probes and eviction."
---
# Pods, workloads, pod lifecycle and the kubelet

> **Purpose:** Build an end-to-end mental model of Kubernetes: API and desired state, scheduling, node execution, networking, storage, security and operations. This is the interview-level overview; use the full chapters for implementation detail.

## Interview quick pass

**Interview quick pass.** A Pod is the smallest scheduling unit; its containers share a network namespace and can share volumes. Deployments manage stateless replicas through ReplicaSets; StatefulSets provide stable identity and storage; DaemonSets run node agents; Jobs run finite work. After scheduling, the kubelet coordinates sandbox creation, CNI networking, image pulls, mounts and container startup through CRI. Diagnose by lifecycle stage using `kubectl describe`, events, current/previous logs, kubelet logs and `crictl`.

## 5.7 Pods and workloads: Deployments, StatefulSets, DaemonSets and Jobs

### 1. The pod

![Pod anatomy: shared namespaces and pod spec](/img/linux-prelims/71a-k8s-pod-anatomy.jpg)
*Figure: What a pod is and how a pod spec is built.*
Imagine you are on call and a node disappears at two in the morning. The pods that ran on it disappear with it. Nothing carries them to a healthy machine on their own. A controller can create replacements, but the original pod does not come back. Keep that picture in mind as you read this section, because almost every decision about pods is really a decision about what happens after something like this.
```bash
kubectl get pods --show-labels
kubectl get deployments -L canary
kubectl get pods -l 'ver=2,!canary'
kubectl get pods -l 'ver in (1, 2)'
kubectl label deployments alpaca-test "canary=true"    # add or update (--overwrite) a label
kubectl label deployments alpaca-test "canary-"        # remove the 'canary' label with a trailing dash
```

### 2. Pod spec anatomy

#### Containers and init containers
A pod can fail at startup while its events point to an init container that never finished. To read those events, you need to know what each container type does. Every entry in `containers[]` has an image, `command` and `args`, a `workingDir`, environment settings, ports, resources, volume mounts, probes, a lifecycle, a security context and an image pull policy. Pin the image by digest in production. Use exec-form lists for `command` and `args`, because they override the image's ENTRYPOINT and CMD. The `imagePullPolicy` defaults to `IfNotPresent` for tagged images and to `Always` for `:latest`. The `terminationMessagePath/Policy` fields control the failure message, and `stdin/tty` controls interactive input.

### 3. Workload controllers: choosing

#### Why a bare Pod is not enough
A Pod that is scheduled to a node stays on that node. If the node fails, nothing reschedules the Pod. To run several copies, you would have to create and name each one by hand. Controllers automate that work. *Kubernetes: Up and Running* introduces ReplicaSets in its chapter on replicated pods, which create multiple identical Pods and re-create them after a node failure. The table below compares the controllers this chapter covers.

### 4. Operating pods

A pod is in a state you do not understand, and a job is waiting on it. You need to find out why. When a pod misbehaves, the commands below show its state, its events and its logs. Work through them in order, because each one narrows the question for the next.
Think of this section as a set of questions to ask a pod in order. What state is it in? What did the cluster do to it, and when? What did the application say before it stopped? Each command below answers one of those questions, and the early commands are the cheapest, so they come first.

### 7. Common mistakes

Some of the most expensive mistakes take only one line to make. The first group is about resources. Important pods with no resource requests end up as BestEffort, which is the first class the node sacrifices under pressure. Memory limits set far above requests invite trouble, because the scheduler packs the node by requests and then the limits come due all at once. Teams also forget `/dev/shm` when they size memory.
The second group is about probes and images. A liveness probe on a slow-starting model server, with no startup probe, creates a restart loop. Using `latest` tags, `hostPath` for convenience, or `privileged` to "make GPUs work" are all common shortcuts. Each one hides a problem that shows up later, usually at the worst possible time.

## 5.8 The life of a pod end to end, including what the kernel does

### 1. Timeline overview

![Pod creation timeline end to end](/img/linux-prelims/72a-k8s-pod-creation-timeline.jpg)
*Figure: From kubectl apply to a running container.*
When a pod stalls, the first question is which hand-off failed. The diagram below shows each hand-off in order, from the moment the Pod is created to the moment it is removed.

### 2. Admission and scheduling (control plane)

A pod that stays `Pending` with no node has not reached a kubelet yet. If you see that, start with the control plane.
Think of the API server as the front desk of a building. Everything that wants to enter has to pass the desk. The desk checks identity, applies a few standard additions to each request and writes the request into the record book, which is etcd. Nothing happens to the pod on a node until that record exists, and nothing reaches a node that the desk has not recorded. So when a pod is missing from a node, check the record first, then the front desk, and only then look at the node.

### 3. The kubelet takes over

#### The sync loop
Once the scheduler binds a pod, the kubelet on that node takes over. The kubelet reacts to events and also runs on a timer. Its config sources, which are the API server watch filtered by `spec.nodeName`, static pod files and optionally HTTP, feed the **pod manager**. Each pod gets a **pod worker** goroutine that runs `syncPod` whenever the pod changes. It also runs on a periodic resync of about one minute, and whenever the **PLEG** (Pod Lifecycle Event Generator) notices a container state change.

### 4. Sandbox creation and networking

The sandbox gives the pod its network, so `RunPodSandbox` builds it before any app container starts. The containerd CRI plugin does this in three steps.
Think of the sandbox as the front door and the hallway of an apartment. Before anyone moves furniture into the rooms, the building needs a door with an address and a path to the street. The pause container holds that space open. The app containers are the rooms, and they join the hallway that already exists. That is why a container can restart without losing its IP address, a point the checkpoint questions return to.

### 9. Debugging by lifecycle stage

When you see a symptom, use this table to match it to the stage that produces it. Then run the first commands in that row.
The table is easiest to use as a question. Ask which stage the symptom belongs to, then run the first commands in that row. A symptom that appears after the container has started points to the run stage or readiness, and one that appears before a node was chosen points to admission or scheduling. Placing the symptom correctly saves you from reading logs in the wrong component.

## 5.9 The kubelet and the node: CRI, cgroups, QoS classes, probes and eviction

### 1. What the kubelet does

The diagram shows the kubelet as a hub. Pods reach the node from three sources, shown at the top. Most come from the API server, which the kubelet watches for pods whose `spec.nodeName` is this node. The pod manager merges the sources and hands each pod to a worker. That worker drives everything else on the node: volumes, resource managers, the container runtime through CRI, and probes.
A useful way to hold the diagram in mind is a hotel front desk. Guests arrive from several entrances, which are the three pod sources. The desk checks each arrival, assigns a room and passes the job to a housekeeper for that room. Each housekeeper then calls on the laundry, the maintenance team and the phone system as needed. Every box in the diagram is a specialist that the pod workers call on. Nothing on the node reaches a pod except through this hub, which is why the kubelet is the first place to look when a pod on the node behaves strangely.

### 3. cgroups, QoS and node allocatable

#### The hierarchy (cgroup v2, systemd driver)
Every pod on the node sits somewhere in this tree. The kubelet builds the `kubepods` cgroup and the QoS sub-slices when `cgroupsPerQOS` is on. It gives each pod a CPU weight in proportion to its requests (`cpu.weight`). It also enforces the **node allocatable** limit on the `kubepods` cgroup. Non-Guaranteed pods get pod-level cgroup limits, which are the sum of their container limits. With cgroup v2 and the MemoryQoS feature, `memory.min/memory.high` give soft protection and throttling before a pod reaches its hard limits. Check your release's status for that feature.
```text
Capacity (reported by kubelet: cpu, memory, ephemeral-storage, pods, hugepages-*, extended resources)
  − kube-reserved (kubelet, container runtime, node problem detector)
  − system-reserved (sshd, udev, systemd, other OS daemons)
  − eviction-threshold (hard)
  = Allocatable   ← what the scheduler uses for pod requests
```

### 6. Node-pressure eviction

Picture a node whose memory use creeps upward. Nothing has crashed yet, but the eviction manager is already watching. It reads node signals from cAdvisor and cgroup stats on the kubelet's housekeeping cycle, about every 10 seconds, and compares them with thresholds. The setting `evictionPressureTransitionPeriod`, 5 minutes by default, does not control sampling. It is how long the node waits after a signal recovers before it clears the pressure condition. The table lists those signals and what each one measures.
The creeping case is the most dangerous because nothing looks wrong until it is too late. A node that jumps from calm to full in one step gives the kubelet no time to act. A node that climbs slowly gives the eviction manager many samples to notice the trend, and soft thresholds let it act before the situation becomes urgent. That is why the soft and hard thresholds exist as two separate lines.

### 8. Node status, leases and failure behaviour

Picture a node that stops answering. The control plane has to decide whether the node is gone, and how long to wait before it moves the node's pods. Leases and status updates answer that question.
A useful analogy is a receptionist who stops calling in. The office keeps running for a while, because the staff know their jobs. But the manager eventually notices the silence and reassigns the visitors. The grace periods in this section are the time the manager waits before reassigning, and choosing them is a trade between patience and speed of recovery.

### 11. Troubleshooting guide

Read the table from left to right. The first column is the symptom you see. The second is the most likely cause, and the third is the command or log that confirms it.
The table works best as a conversation. Start with the symptom you see on the node, find the cause in the middle column that fits it, and then run the check on the right to confirm. Several rows share a root cause, such as the probes row and the throttling row, so once you have confirmed one, the others are often explained too.

## What to be able to explain
- Trace a workload from `kubectl apply` through API validation, persistence, scheduling and kubelet/runtime execution.
- Explain how Pods, Deployments, Services, DNS, Ingress and CNI fit together.
- Diagnose Pending, CrashLoopBackOff, ImagePullBackOff, NotReady and unreachable Service symptoms methodically.
- Explain resource requests/limits, probes, storage claims and RBAC at a practical level.
