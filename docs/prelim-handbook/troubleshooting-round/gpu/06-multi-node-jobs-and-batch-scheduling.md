---
id: "tr-gpu-06"
title: "Multi-node jobs and batch scheduling"
sidebar_label: "6. Multi-node jobs and batch scheduling"
sidebar_position: 6
description: "Why one pod cannot span nodes, gang scheduling with PodGroup, Kueue, Volcano and KAI, Kubeflow PyTorchJob, Trainer and JobSet, LeaderWorkerSet and the MPI operator, with console troubleshooting cases."
---

# Multi-node jobs and batch scheduling

A large training run or a sharded model does not fit on one GPU server. It has to run as a group of pods on several nodes. This chapter covers three things. The first is why a single pod can never span nodes, and why a group must start together. The second is the tools that schedule the group, such as Kueue and Volcano. The third is the operators that build the group and keep it running, such as PyTorchJob, JobSet, LeaderWorkerSet and the MPI operator. Each part starts with plain definitions, then the theory, then the depth that an interview round asks for.

## 6.19 Multi-node jobs: why a pod cannot span nodes, and gang scheduling

### Basics before you start

In simple words, a training job is a program that runs on many GPUs at once. A large model does not fit on one server, so the job is split across several servers. Kubernetes is the system that places the work on those servers. This part explains why the split causes trouble, and how the scheduler can handle it.

Some terms come up again and again in this part.

- Node. One machine in the cluster. A GPU server is one node.
- Pod. The smallest unit that Kubernetes places. A pod holds one or more containers, and all of them run on one node. Think of a pod as a sealed box that never gets split across machines.
- Scheduler. The part of Kubernetes that picks a node for each pod. kube-scheduler is the default one.
- Pending. The state of a pod that has not been placed yet. A pending pod waits and does not run.
- Event. A short message that Kubernetes writes when something happens, such as a scheduling failure.
- Worker and rank. A worker is one process that trains on its own GPUs. Its rank is its number in the group, starting at 0. The world size is the total number of workers.
- Rendezvous. The meeting point where all workers check in before training starts. It works like a roll call.
- Collective. A step where every worker sends data to the others and receives data back. AllReduce is one common collective. It adds up or averages values across all workers, such as gradients.
- Gradient. The numbers that tell a model how to change after each batch of data.
- Gang. A group of pods that must start together or not at all.
- etcd. The database that stores the state of the Kubernetes cluster.
- kube-apiserver. The front door of the Kubernetes control plane. Every create, read or update goes through it.

A tiny example shows the main risk. A job needs 8 pods, and the cluster has room for only 7 of them. The scheduler places 7 pods and leaves the eighth one pending. The 7 running pods reach the rendezvous and wait for the eighth one forever. The dashboard shows 7 running pods, and the GPUs sit at 0% use. Nothing crashes, and nothing trains.

### 1. Why a pod cannot span nodes, and why normal scheduling breaks batch AI

A new engineer writes a pod manifest that asks for 64 GPUs on a cluster of 8-GPU nodes. A manifest is the YAML file that describes the object you want. The pod stays pending, and the event log says there are not enough GPUs. The cluster has many GPUs in total, but no single node has 64. The request can never succeed, because Kubernetes never splits one pod across machines.

#### PyTorch rendezvous and the 7-of-8 partial-allocation deadlock

Imagine the scheduler places seven of the eight pods in a training job. Each running pod shows Running on the dashboard, and the GPU graphs read zero. The eighth pod waits for a node that is still busy. Why can't 7 of 8 pods make some progress? They cannot train without the eighth. Seven nodes at $20 per hour cost $140 per hour. All 56 allocated GPUs sit at 0% compute and burn that money for zero training steps.

Distributed training frameworks such as PyTorch DDP, FSDP, DeepSpeed and Megatron-LM all start with a rendezvous. DDP means DistributedDataParallel, and FSDP means Fully Sharded Data Parallel. DeepSpeed and Megatron-LM are libraries for large models. The rendezvous works like a roll call before a trip. The bus does not leave until every student answers.

Each worker connects to one shared endpoint, set by the environment variables `MASTER_ADDR` and `MASTER_PORT`. The endpoint is a c10d TCP store or etcd. c10d is PyTorch's communication layer, and a TCP store is a small key-value server that the workers use to find each other. The store waits until every expected worker has registered, from rank 0 up to `world_size - 1`. Then an atomic barrier holds each worker inside `torch.distributed.init_process_group()` until all `world_size` workers arrive. An atomic barrier releases everyone together, when the last worker arrives. It never releases a partial group.

The rendezvous is only the start. Every training step runs collectives across the whole group. Data parallelism runs AllReduce to average gradients, which can be tens of gigabytes. Tensor parallelism and FSDP run AllGather and ReduceScatter for each layer. If one worker is missing or slow, every other worker waits at the collective.

The flowchart below shows the two paths side by side. The top path has no gang scheduling, and the bottom path holds all eight pods until the whole set fits.

```mermaid
flowchart TD
    subgraph Standard["Standard Per-Pod Scheduling (Deadlock)"]
        J1["Submit 8-Pod Job (64 GPUs)"] --> S1["Default kube-scheduler (56 GPUs Free)"]
        S1 -->|"Places Pods 0..6"| R1["7 Pods Running (56 GPUs Allocated)"]
        S1 -->|"Pod 7 Pending"| P1["Waiting for 8th Node"]
        R1 -->|"Blocked at PyTorch Rendezvous Barrier"| W1["56 GPUs Idle at 0% Compute ($140/hr wasted)"]
    end
    subgraph Gang["Gang Scheduling / Coscheduling (All-or-Nothing)"]
        J2["Submit 8-Pod Job (minMember / minAvailable: 8)"] --> Q2{"Are all 64 GPUs (8 Nodes) Available?"}
        Q2 -->|"No (only 56 GPUs free)"| Hold["Hold all 8 Pods in Queue (0 GPUs reserved; 56 GPUs free for other jobs)"]
        Q2 -->|"Yes (64 GPUs free)"| Start["Bind all 8 Pods Atomically -> Rendezvous Succeeds Immediately"]
    end
```

The problem gets worse on a shared cluster. Suppose a cluster has 12 nodes, which is 96 GPUs. Two researchers each submit an 8-node job that needs 64 GPUs. Without gang scheduling, job A takes 6 nodes and waits for 2 more. Job B then takes the other 6 nodes and waits for 2 more. Six plus six uses all 12 nodes, so neither job can reach 8 nodes. All 96 GPUs stay locked until an operator deletes one job. Neither job did anything wrong. Each decision looked fine on its own, and together they locked the cluster.

### 2. Gang scheduling

#### Gang scheduling and the PodGroup contract

Picture a job that lands on only some of its nodes. Those GPUs are paid for, but they sit idle and cannot run the job. Other teams cannot use them either, because the held nodes look busy. A tenant is a team or customer that shares the cluster. Partial placement wastes money and blocks other tenants. The scheduler therefore has to treat a group of training pods as one unit.

Gang scheduling, also called coscheduling, enforces an all-or-nothing rule for a group of pods. A gang is like a team that boards a bus together or waits at the stop. The scheduler holds every pod in the group in a pending or reserved state. It binds the pods only when the whole minimum group fits at the same time, within a set timeout.

Four gang-scheduling options are in use for Kubernetes today. A custom resource definition, or CRD, is a way to add a new object type to Kubernetes. The upstream KEP-4671 proposal sits beside them. KEP means Kubernetes Enhancement Proposal, which is the formal design document for a change to Kubernetes. KEP-4671 proposes a native Workload API.

The table compares the four options. Read the layer column first. It tells you whether a tool replaces the scheduler or works beside it.

| Solution | Architectural layer | Gang and topology mechanism | Best fit |
|---|---|---|---|
| Coscheduling plugin (`PodGroup` CRD, `scheduling.x-k8s.io/v1alpha1`) | Scheduler extension plugin inside `kube-scheduler` (`scheduler-plugins`) | Groups pods with the label `scheduling.x-k8s.io/pod-group: <name>`. Holds binding until `minMember` pods fit, within `scheduleTimeoutSeconds: 300`. No native topology or quota management. | Existing clusters that want simple all-or-nothing scheduling without replacing `kube-scheduler`. |
| Kueue (`kueue.x-k8s.io/v1beta2`) | Job-level admission controller and queue manager, sitting above the scheduler | Suspends jobs until a `ClusterQueue` or `LocalQueue` has quota. Checks ordered `ResourceFlavor` entries, such as `gpu-nvlink-infiniband` before `gpu-standard-ethernet`. Supports cohort borrowing, with `nominalQuota: 10` and `borrowingLimit: 22`. | Multi-tenant GPU-as-a-service that needs nested quotas, borrowing and priority preemption. Works with `kube-scheduler`, KAI or Volcano. |
| NVIDIA KAI Scheduler (`kai.run.ai/v1`) | Full alternative GPU scheduler, open-sourced from Run:ai by NVIDIA | Native gang scheduling (`schedulerName: kai-scheduler`), `Project` quotas (`gpuQuota: 8`), fractional and time-sliced GPUs, and placement that follows NVLink, NVSwitch and InfiniBand topology. | Large NVIDIA GPU clusters, with hundreds to thousands of GPUs, that need one gang scheduler, fractional sharing and topology placement. |
| Volcano (`batch.volcano.sh/v1alpha1`) | Batch scheduler (`schedulerName: volcano`) | Replaces or adds to `kube-scheduler`, with `Job`, `PodGroup` (`minAvailable: 8`), `Queue`, `RestartJob` policies on `PodEvicted`, backfill and topology plugins. | HPC-style Kubernetes clusters that run mixed PyTorch, MPI, Ray and Spark batch work. |

In a real cluster, these tools are often stacked. A team may run Kueue as the admission layer, and a gang-aware scheduler or a workload operator handles placement. An operator is a controller that knows how one kind of job should run. Common examples are Kubeflow PyTorchJob, Kubeflow TrainJob, and LeaderWorkerSet for sharded LLM inference. The split of work is simple. Kueue decides which job gets in and which hardware tier it may use. Once Kueue unsuspends the job, the scheduler places its pods together. Unsuspending means clearing the flag that tells the job controller to hold off on creating pods. Placement within one rack keeps the pods of a job close on the network.


### How it fails

When a multi-node job misbehaves, start with what you can see. Each row pairs a symptom with the evidence, the boundary where the cause lives, and the fix. Find the row that matches your screen, and start there.

| # | Failure mode | Symptom and evidence | Root cause | Fix |
|---|---|---|---|---|
| 1 | 7-of-8 partial allocation, rendezvous deadlock (56 GPUs at 0%) | An 8-pod job shows 7 pods Running (56 GPUs) and 1 pod Pending with `Insufficient nvidia.com/gpu`. GPU utilization is 0% on all 56 GPUs. Rank 0 logs say it waits for 1 more peer in the c10d TCP store. | The default scheduler placed 7 pods alone. The rendezvous barrier waits for all 8 ranks. | Turn on gang scheduling, with a PodGroup `minMember: 8`, Kueue, Volcano `minAvailable: 8`, or kai-scheduler. Then no pod binds until all 64 GPUs are free. |
| 6 | Pods in a gang restart in a loop after one worker is evicted | Every eviction of one worker restarts the whole job from the last checkpoint. The loss of work grows with each restart. | No PDB protects the gang, or the Volcano policy is RestartJob on every eviction. | Add a PDB with `minAvailable` equal to the gang size. Check which events trigger a restart, and keep the restart only for real failures. |
| 7 | Gang never starts, but all pods show Running on the scheduler | Some pods sit at the rendezvous with no GPU use. The scheduler log shows the gang timed out and released its hold. | `scheduleTimeoutSeconds` is too short for the cluster's queue wait. The gang gave up before the full set could fit. | Raise `scheduleTimeoutSeconds` if the wait is expected. Otherwise add capacity, or let Kueue hold the job before any pod exists. |
| 8 | Free GPUs stay scattered, and large jobs stay pending | Small jobs use one GPU each, and every node holds a few of them. A 4-GPU or 8-GPU job waits, even though the total free GPU count is high. The cluster autoscaler never removes a node. | The default LeastAllocated spread leaves each node partly used. | Use a binpack-scheduler profile with MostAllocated, GPU weight 5, and CPU and memory weight 1. Add the Descheduler only with a matching strategy. |
| 10 | Pods wait at the barrier, even though every node has free GPUs | Rank 0 waits for peers, and the peers never connect. Their logs show a connection refused or timeout on the rendezvous port. | The rendezvous endpoint is wrong, the port is blocked by a network policy, or the pods are on the wrong network. | Check `MASTER_ADDR` and `MASTER_PORT` in each pod. Check the network policy. Confirm that the pods reach each other on the intended network, not only the default cluster network. |

### Checkpoint questions (part 6.19)

The questions below help you test yourself. Try each one before you open the answer.

<details>
<summary>1. Why can a single Kubernetes pod never span multiple physical worker nodes?</summary>

A pod is the smallest unit that runs on one host. For example, a pod that asks for 64 GPUs on 8-GPU nodes stays pending, because no single node has enough. When kube-scheduler places it, the scheduler sets `spec.nodeName` to one node. On that node, all containers share one Linux network namespace, one IPC namespace for `/dev/shm`, and one kubelet lifecycle. Because of this, the NodeResourcesFit filter rejects any pod whose GPU request is larger than the allocatable GPU count of a single node.
</details>

<details>
<summary>2. What are the four steps of PyTorch's distributed rendezvous mechanism, and why does a 7-of-8 pod placement deadlock?</summary>

When you start a PyTorch distributed job, its workers connect to a rendezvous store, such as a TCP store or etcd. They go through four steps. They discover all peer workers. They agree on the participant set, so each gets a rank from 0 through `world_size - 1`. They synchronize at an atomic barrier. Once all workers arrive, they exchange peer connection details. If 7 of 8 pods are scheduled and the 8th stays pending, the 7 running pods wait at the barrier indefinitely and hold 56 GPUs at 0% compute.
</details>

<details>
<summary>3. How can two 8-node training jobs submitted at the same time to a 12-node cluster deadlock the whole cluster if gang scheduling is disabled?</summary>

Without gang scheduling, kube-scheduler binds pods from both jobs as capacity appears. Job A can end up with 6 nodes and 48 GPUs, while Job B gets the remaining 6 nodes and 48 GPUs. Both jobs then wait at their 8-node rendezvous barriers for 2 more nodes that never free up. All 96 GPUs across the 12 nodes stay locked in a permanent mutual deadlock.
</details>

<details>
<summary>9. In the Coscheduling PodGroup spec, what do minMember: 4 and scheduleTimeoutSeconds: 300 control?</summary>

`minMember: 4` sets the minimum number of pods with the group label, leader and workers included, that must be schedulable together before any pod is bound. `scheduleTimeoutSeconds: 300` sets the 5-minute limit on how long kube-scheduler holds partial reservations while it waits for all 4 members. If the timer runs out first, the scheduler stops the cycle and releases the held resources.
</details>

## 6.20 Kueue, Volcano and scheduler plugins

### Basics before you start

In simple words, a shared GPU cluster has many teams and many jobs. Something must decide which job runs now, which waits, and how much of the cluster each team may use. Scheduling is that decision. This part explains the tools that make it work, and where each one sits in the flow.

Some terms come up again and again in this part.

- Scheduling framework. The set of named steps inside kube-scheduler, such as Filter and Score. A plugin is a small add-on that hooks into one or more of those steps.
- Filter and Score. Filter removes nodes that cannot run a pod. Score ranks the nodes that remain.
- Permit. A step where the scheduler can hold a pod, approve it, or reject it. Holding is called waiting.
- Unreserve. The cleanup step that releases a tentative hold when a pod or group is rejected.
- Queue. A line where waiting jobs sit until they can run.
- Quota. The number of GPUs a team is allowed to use.
- Nominal quota. The share a team is guaranteed. It is the number that team can always count on.
- Borrowing. Using another team's unused quota for a while.
- Cohort. A group of queues that may lend unused quota to each other.
- Preemption. Stopping a running job so that another job can take its resources.
- Workload. The object that Kueue creates to track one job's place in the queue.
- Suspend. A flag that tells a job controller to hold off on creating pods.
- Admission controller. A component that decides whether a job may enter the cluster now.
- etcd. The database that stores all cluster state. A quorum is the majority of etcd members that must agree before a change is saved.
- API Priority and Fairness, or APF. The part of kube-apiserver that sorts incoming requests into queues, so one busy client cannot starve the others.

A tiny example shows why this matters. A team submits 1,000 pods, and the cluster has room for only 16. If the scheduler creates all 1,000 pending pods in etcd, the database slows down, and every team feels it. If Kueue keeps the job suspended as one small object until room exists, etcd stays calm.

### 2. Kueue architecture in depth

Kueue (`kueue.x-k8s.io/v1beta2`) was developed by Kubernetes SIG Scheduling. SIG means special interest group. Kueue closes all three gaps. It is a job-level admission controller and queue manager that sits above the scheduler. When a user submits a job, Kueue's mutating webhook sets `spec.suspend: true` straight away. A mutating webhook is a check that can change an object before it is saved. Because of that flag, zero pods are created in etcd while the job waits. The job exists, but it sleeps until Kueue says it may run.

```mermaid
flowchart TD
    Submit["1. Data Scientist submits PyTorchJob / TrainJob (label: kueue.x-k8s.io/queue-name: team-queue)"] --> Suspend["2. Kueue Webhook sets spec.suspend: true (0 Pods created in etcd)"]
    Suspend --> WL["3. Kueue creates Workload CR in Namespace"]
    WL --> LQ["4. LocalQueue (team-queue) routes to ClusterQueue"]
    LQ --> CQ{"5. ClusterQueue evaluates ResourceFlavors & Cohort Quota"}
    CQ -->|"InsufficientQuota"| Queue["Hold Workload in Queue (BestEffortFIFO / Priority 10000)"]
    CQ -->|"QuotaReserved (Nominal or Borrowed)"| Inject["6. Inject selected ResourceFlavor nodeLabels & Unsuspend Job"]
    Inject --> Sched["7. Underlying Scheduler (kube-scheduler / KAI / Volcano) binds Pods"]
```

Read the diagram as one path. The job is suspended first, then queued, and its pods appear only after quota is reserved. Kueue owns the first five steps, and the underlying scheduler owns the last one. That split is why Kueue can sit on top of any of the schedulers in this part.

Walk the path with one job in mind. A data scientist applies a PyTorchJob to the team's namespace. The job object appears, but its suspend flag is already set, so the job controller does nothing yet. Kueue writes a Workload object that records what the job asks for, such as 8 GPUs of the `nvidia.com/gpu` kind. The LocalQueue passes that Workload to its ClusterQueue. The ClusterQueue checks the nominal quota and the cohort. If there is room, it reserves the quota, and Kueue records the flavor it chose. Only then does Kueue clear the suspend flag. The job controller creates the pods, and the scheduler places them on nodes that carry the flavor's labels. If there is no room, the Workload waits with the `InsufficientQuota` reason. The data scientist then sees a frozen job with no pods at all. That frozen look is expected, which is why troubleshooting starts with the Workload rather than the pods.

#### The four core Kueue resources and the split of roles

Consider two people on the same cluster. A platform administrator decides which GPUs exist, how many each team may use, and which hardware tier is preferred. A data scientist wants to submit a training run and does not want to know those details. Kueue is built around that split. Platform administrators work at the cluster level, and they define hardware tiers and quotas once. Data scientists work in their own namespaces. They add one queue label (`kueue.x-k8s.io/queue-name`) to their manifests, and they never hardcode node selectors.

| Kueue resource | Scope and owner | Operational purpose | Example from the source material |
|---|---|---|---|
| ResourceFlavor | Cluster-scoped, platform admin | Defines one hardware or topology tier with node labels and tolerations | `gpu-nvlink-infiniband` (nvlink, infiniband, nvidia-h100) versus `gpu-standard-ethernet` (pcie, ethernet) |
| ClusterQueue | Cluster-scoped, platform admin | Governs a pool of resources across ResourceFlavors. Sets `nominalQuota`, `borrowingLimit`, cohort, `flavorFungibility` and preemption. | `topology-aware-cluster-queue` (16 NVLink and InfiniBand GPUs, 32 PCIe and Ethernet GPUs). `team-a-queue` in `shared-gpu-cohort` (10 nominal, 22 borrowing). `cluster-queue-h100` (1000 CPU, 4000Gi RAM, 128 H100 GPUs). `gpu-training` (32 H100s) and `gpu-development` (8 GPUs). |
| LocalQueue | Namespace-scoped. Admin creates it, data scientist targets it. | A namespace pointer to a ClusterQueue. Workloads bind through the label `kueue.x-k8s.io/queue-name: team-queue`. | `team-queue` points to `topology-aware-cluster-queue`. `team-a-training-queue` points to `team-a-queue`. |
| Workload and WorkloadPriorityClass | Namespace-scoped (Workload). Cluster-scoped (WorkloadPriorityClass). | Tracks admission state (`QuotaReserved` or `InsufficientQuota`), `podSetAssignments` (head 1, worker 1) and job priority. | `production-priority` (value 10000), used through the label `kueue.x-k8s.io/priority-class: production-priority`. |

Look at the scope column first. The cluster-scoped rows belong to the platform team, and the namespace-scoped rows are what each team touches. That split lets one platform team serve many teams without reviewing every job by hand. A ResourceFlavor describes the hardware. A ClusterQueue describes how much of it a group may use. A LocalQueue is the door a team walks through.

Two units matter when you read the quota numbers. In Kueue, `nominalQuota` for `nvidia.com/gpu` counts whole GPU devices. So `nominalQuota: 16` means 16 GPUs. A borrowing limit counts the same way. A team with `nominalQuota: 10` and `borrowingLimit: 22` can hold up to 32 GPUs in total. The number is never a fraction of a GPU or a size in memory.

When you use the Kubeflow Trainer TrainJob API (`trainer.kubeflow.org/v1alpha1`) with Kueue or KAI Scheduler, the data scientist puts `kueue.x-k8s.io/queue-name` on the TrainJob metadata. The platform administrator sets the low-level pod fields in the ClusterTrainingRuntime or TrainingRuntime template. Those fields include `schedulerName`, Multus network annotations and NCCL environment variables. Multus is a tool that adds extra network interfaces to a pod. The split keeps the data scientist's file short, and it keeps network and scheduler details in one place that the platform team can review.

### How it fails

Picture an on-call page late at night. A PyTorchJob shows no pods, a Volcano job hangs with seven pods waiting, and etcd reports trouble on a control-plane node. Each symptom points at a different layer. So the first step is to match the symptom to a row. Each row starts with a symptom you can see on screen and traces it to the layer where the cause lives. The first two rows both look like a job that is not running, but their causes sit in different places.

| # | Failure mode | Symptom and command evidence | Root cause boundary | Fix |
|---|---|---|---|---|
| 1 | PyTorchJob or TrainJob creates 0 pods and looks frozen | The user submits a PyTorchJob. `kubectl get pods -n team-a` shows no pods at all, and `kubectl get pytorchjob` shows Suspended. | Kueue holds the job. The reason is `InsufficientQuota`, or the LocalQueue is missing. Kueue set `spec.suspend: true` on submission. `kubectl get workloads -n team-a -o yaml` shows the reason. | Check `kubectl get workloads -n <ns>` first. Confirm the LocalQueue exists. Check which ClusterQueue the job uses, and how many borrowed GPUs it holds. |
| 3 | A PodGroup cycles from Reserve to Rejected every 300 seconds | Three of four pods in `llm-training-group` pass Filter and Score, wait 300 seconds in `WaitOnPermit`, and are rejected with Unreserve. The fourth pod fails node affinity or topology filters. | Permit gate timeout (`scheduleTimeoutSeconds: 300`). The cluster has no fourth node that matches the pod's selector, taint or resource needs, so the group holds three nodes for 5 minutes on each retry. | Check the FailedScheduling event on the fourth pod (`llm-training-3`). Or put Kueue ResourceFlavor checks in front of the PodGroup, so the group is not released until four matching nodes exist. |
| 4 | An evicted Volcano worker leaves 7 sibling pods hanging until NCCL times out | One node reboots under an 8-pod Volcano training job. The evicted pod is not recreated as a full gang reset, so the other 7 pods hang in AllReduce. | The Volcano Job spec has no `PodEvicted` to `RestartJob` policy, and no `PodFailed` policy. | Add `event: PodEvicted` and `event: PodFailed`, each with `action: RestartJob`, to `VolcanoJob.spec.policies`. A single-rank failure then restarts the whole gang. |
| 6 | Kueue admits a job, but its pods never become Ready | The workload shows admitted, yet the pods stay pending or unready. The queue behind it grows. | Quota counts admitted requests, not node health. Cordoned or NotReady nodes still count in the quota. | Enable `waitForPodsReady`, so Kueue requeues the job after a timeout. Compare the quota with the number of healthy nodes. |

Two habits help when you work through these rows. First, write down the symptom exactly as you see it, including the reason string or the event message. A vague note such as "the job is stuck" hides which layer owns the problem. Second, check the layer that owns the symptom before you touch anything else. Restarting pods does not fix a suspended Workload. Editing a flavor does not fix a Volcano policy. Matching the symptom to the layer saves you from fixing the wrong thing.

### Checkpoint questions (part 6.20)

The questions below help you test yourself. Try each one before you open the answer.

<details>
<summary>3. What is the difference between a Kubernetes PriorityClass and a Kueue WorkloadPriorityClass?</summary>

A Kubernetes PriorityClass, such as `critical-inference` with value 1000000, works at the pod scheduling and kubelet layer. It controls queue order in QueueSort, pod-level preemption on nodes in PostFilter, and the order of node-pressure eviction. A Kueue WorkloadPriorityClass, such as `production-priority` with value 10000, works at the job admission layer. It orders queued Workloads and triggers quota preemption, and it does not change pod eviction priority on nodes.
</details>

<details>
<summary>4. Walk through the seven steps of the Kueue job admission lifecycle, from job submission to pod creation.</summary>

First, a data scientist submits a job with the `kueue.x-k8s.io/queue-name: team-queue` label. Second, Kueue's mutating webhook sets `spec.suspend: true`, so zero pods are created. Third, Kueue creates a Workload object in the namespace. Fourth, the LocalQueue routes that Workload to the ClusterQueue. Fifth, the ClusterQueue checks quota and ResourceFlavor availability. Sixth, once quota is reserved, Kueue injects the selected flavor's `nodeLabels` into the pod templates and sets `spec.suspend` to false. Seventh, the job controller creates the pods, and the underlying scheduler binds them to nodes.
</details>

<details>
<summary>5. Why does standard Kubernetes ResourceQuota lead to poor GPU use in multi-tenant clusters, and how do Kueue cohorts solve the problem?</summary>

Standard ResourceQuota enforces a hard, fixed ceiling for each namespace. Consider Team A, capped at 10 GPUs, which needs 28 GPUs. Team B and Team C sit idle with 16 GPUs each. ResourceQuota blocks Team A and leaves 32 GPUs unused. Kueue cohorts fix this. With `nominalQuota: 10` and `borrowingLimit: 22`, Team A can borrow up to 22 idle GPUs. Under `reclaimWithinCohort: Any`, Team A gives back the borrowed GPUs as soon as Team B or Team C submits work.
</details>

<details>
<summary>9. What does Kueue's BestEffortFIFO queueing strategy do when the head job in a ClusterQueue cannot fit in the current free quota?</summary>

Unlike StrictFIFO, which blocks every job behind the head job even when smaller jobs would fit in the remaining quota, BestEffortFIFO admits jobs in order without hard head-of-line blocking. If an older large job cannot fit right now, Kueue keeps it queued and admits the smaller jobs behind it that do fit in the free quota.
</details>

<details>
<summary>10. In Kueue, what is the difference between checking kubectl get pytorchjob and kubectl get workloads?</summary>

`kubectl get pytorchjob` shows only the framework job object, which stays Suspended until admission. `kubectl get workloads` inspects Kueue's own admission object. It shows the Admitted condition, the `QuotaReserved` or `InsufficientQuota` reason, the selected ClusterQueue, and the ResourceFlavor assigned to each pod set, for the head and worker roles.
</details>

<details>
<summary>14. Why is ClusterQueue quota admission alone not always proof that 64 physical GPUs are ready on nodes, and which Kueue feature closes that gap?</summary>

Quota accounting in `cluster-queue-h100` counts admitted requests against `nominalQuota: 128`. For example, if 2 nodes with 16 GPUs each are cordoned or NotReady, the quota can still show 64 GPUs free, yet the physical nodes cannot schedule all 8 pods. Enabling `waitForPodsReady` closes that gap. If an admitted job's pods do not become Ready within a timeout, Kueue suspends and requeues the workload, so it does not block the queue indefinitely.
</details>

## 6.21 JobSet, LeaderWorkerSet, PyTorchJob and the MPI operator

### Basics before you start

In simple words, an operator is a program that runs inside Kubernetes and manages one kind of application for you. It watches a custom object, creates the pods that object needs, and fixes things when pods fail. A custom resource is a new object type that an operator adds to Kubernetes, such as a PyTorchJob. This part shows four operators that handle multi-node GPU work, and it shows how to find the reason when one of them breaks.

Some terms come up again and again in this part.

- Deployment. A Kubernetes object that keeps a set of identical pods running. It is built for web servers, where every replica can be replaced at any time.
- Job. A Kubernetes object that runs pods until they finish. Its exit code tells the Job whether the work succeeded.
- StatefulSet. An object that gives each pod a stable name and stable storage.
- Headless Service. A Service with no virtual IP address of its own. DNS returns the address of each pod directly.
- DNS. The name system. A pod name such as `job-master-0` is looked up through DNS to find an IP address.
- CoreDNS. The DNS server that runs inside the cluster.
- Rank. A pod's number in a distributed job, starting at 0.
- World size. The total number of workers in the job.
- MASTER_ADDR and MASTER_PORT. Two environment variables. They give every worker the address and port of the rank-0 coordinator.
- Environment variable. A named value that a program reads when it starts.
- SSH. A secure remote login protocol. A server called sshd accepts the logins.
- mpirun. The MPI command that starts many processes, often on many machines.
- Hostfile. A text file that lists the machines and the number of process slots on each one.
- Slot. A place to run one process.
- LoRA. Low-Rank Adaptation, a way to fine-tune a model by training a few small added matrices, while the base weights stay frozen.
- Checkpoint. A saved snapshot of the training state, so a job can resume later.

A tiny example shows why these operators exist. Four pods must find one coordinator. If each pod gets a random name, nobody knows which pod is rank 0. The operator fixes that. It creates a stable name for the coordinator, injects the same address into every pod, and gives each pod its own rank.

### 1. Why native Job and Deployment primitives fall short, and how PyTorchJob works

The five workload APIs covered in this part each pair a role layout with a discovery method. Discovery is how a pod learns the address of its peers. Each API handles it in its own way.

| Workload API and group | Primary target workload | Role topology | Discovery and coordination mechanism |
|---|---|---|---|
| Kubeflow PyTorchJob (`kubeflow.org/v1`) | Distributed PyTorch DDP, FSDP2 and DeepSpeed training | Master (1) and Worker (N-1) | Headless Service DNS for `master-0`, plus the environment variables `MASTER_ADDR`, `MASTER_PORT`, `WORLD_SIZE` and `RANK` |
| Kubeflow Trainer TrainJob (`trainer.kubeflow.org/v1alpha1`) | Multi-framework LLM fine-tuning (`torch`, `deepspeed`, `mlx`, `mpi`) | ClusterTrainingRuntime and JobSet `replicatedJobs` | Shared JobSet headless DNS, plus Python SDK function serialization in `v2.1.0` |
| JobSet (`jobset.x-k8s.io/v1alpha2`) | Multi-template batch training and HPC pipelines | A coordinated group of Indexed Jobs (`replicatedJobs`) | A shared headless Service across child Jobs, plus one startup and failure policy |
| LeaderWorkerSet (`leaderworkerset.x-k8s.io/v1`) | Multi-node sharded LLM inference serving | `replicas` groups of 1 leader and `size` minus 1 workers | Per-group headless DNS. The ingress Service targets leaders only, and a failure restarts only the affected group. |
| Kubeflow MPIJob (`kubeflow.org/v2beta1`) | MPI workloads, `nccl-tests` (`all_reduce_perf`) and Horovod | Launcher (1) and Worker (N, with `slotsPerWorker: 8`) | Ephemeral SSH keys, a generated `/etc/mpi/hostfile`, and `mpirun -np 16` execution |

Notice that each API handles discovery in its own way. Read the table as a set of answers to one question. Who are my peers, and how do I find them? The rest of this part shows how these controllers work. It covers the YAML contracts they expose, and how Kubeflow Trainer separates platform runtime templates from the Python code a data scientist writes. It also covers how to diagnose DNS, SSH and rank-synchronization failures across the controllers. Rank synchronization is the agreement among workers about who is who. It fails when one of them cannot find the others.

Suppose you run a four-node distributed PyTorch job on a standard Kubernetes Deployment. The job fails right away, either at startup or at the end. Distributed data parallel (DDP) and fully sharded data parallel (FSDP) scripts need two things. They need peer discovery that is fixed in advance, and they need a run-to-completion lifecycle. Stateless web controllers provide neither. A stateless controller assumes that every replica can be replaced at any time without anyone noticing. A training job is the opposite.

The first gap is peer discovery. PyTorch distributed setup, through `torch.distributed.init_process_group`, needs each pod to know four things. It needs the exact DNS name or IP address of rank 0, a shared port, the world size, and its own unique rank. A Deployment gives its pods random hashes. It has no fixed rank index and no DNS record for rank 0. Without those, each pod has no reliable way to know which pod is the coordinator, or which slot it fills.

The second gap is the end of the job. Training is a batch workload, and it must finish cleanly after the last epoch. An epoch is one full pass over the training data. When the script exits with code zero after that last epoch, a Deployment treats the clean exit as a crash. It restarts the training loop again and again. The job never ends, and it keeps using GPUs for work that is already done.

### 2. Kubeflow Trainer v2, JobSet and PEFT/LoRA

Picture a data scientist with a working training script on a laptop. They want the same run on the cluster by tomorrow morning. The cluster asks for a Kubernetes manifest, a container image with the right CUDA version, and a scheduler name. CUDA is NVIDIA's programming platform for GPUs. A container image bundles the libraries a program needs. PyTorchJob has been the standard Kubernetes training controller for years. Even so, data scientists still struggle to write complex Kubernetes YAML, and they still have to rebuild Docker images for every code change. Kubeflow Trainer v2 solves this. It separates the cluster infrastructure template from the Python training code. Then it compiles both into a Kubernetes JobSet.

#### Why JobSet is the unified batch building block

A native batch Job in Indexed mode gives each identical pod a completion index, so the pods can tell themselves apart. It cannot coordinate several different pod templates under one network and failure boundary. Complex AI pipelines often need a dataset initializer, a parameter server or leader, and a set of workers. A parameter server holds the shared model state that workers read and update. These jobs must start in order and fail together. A dataset initializer that is still downloading data should not let the trainer start early. A trainer that dies should not leave the initializer running alone.

JobSet is a standalone Kubernetes custom resource from SIG Apps. SIG Apps is the Kubernetes special interest group for application workloads. A JobSet manages a coordinated group of Indexed Jobs, defined under `spec.replicatedJobs`. Each entry in that list is one kind of child Job. Each child can run a different container and a different number of replicas.

JobSet creates one shared headless Service across all the child `replicatedJobs`. Every pod gets a fixed DNS hostname that follows the pattern `<jobset>-<replicatedJob>-<jobIndex>-<podIndex>.<subdomain>`. The pattern is built from the names you chose, so you can work out a pod's address from its role and index. JobSet also sets the startup order, so an initializer finishes before the trainer nodes launch.

JobSet also treats the whole set as one failure domain. A failure domain is the boundary that a failure can spread across. If any child Job fails beyond its backoff limit, JobSet tears down and recreates all child `replicatedJobs` together. That keeps the ranks in step. Without it, one part of the job would restart while another part kept an old view of the group.

### 3. LeaderWorkerSet for multi-node inference and the MPIJob operator

PyTorchJob and JobSet are built for batch training jobs that run to completion and exit. LLM inference is different. It is a long-running service behind a Kubernetes Service or a Gateway API Inference Extension. A Gateway API Inference Extension is an add-on that routes requests to model servers based on their load. Serving must stay up. A restart in the middle of a request is a visible outage.

#### The Kubeflow MPIJob operator

Many HPC benchmarks, such as `nccl-tests`, and MPI-based frameworks, such as Horovod or DeepSpeed, start their ranks with `mpirun` over SSH. The Message Passing Interface (MPI) is the standard way those programs start and coordinate processes. They do not use a TCP rendezvous store. If you set this up by hand, you must create passwordless SSH keys, set file permissions, discover the dynamic pod IPs, and write an OpenMPI hostfile yourself.

The Kubeflow MPIJob Operator automates the whole MPI lifecycle. It runs one Launcher pod next to several GPU Worker pods. The Launcher starts the job, and the Workers do the GPU work. Picture a conductor and an orchestra. The conductor does not play an instrument, and the orchestra cannot start without the conductor's signal.

First, the controller creates a Kubernetes Secret that holds an ephemeral SSH keypair. A Secret is an object that stores sensitive values. An ephemeral keypair lives only as long as the job. The controller mounts the Secret into the Launcher and all the Workers, with `0600` file permissions. Those permissions mean only the owner can read the key.

Second, the controller generates a ConfigMap, which is mounted at `/etc/mpi/hostfile` inside the Launcher. A ConfigMap holds plain configuration data. The file lists every Worker pod DNS name with its `slotsPerWorker` count. A slot is one place to run one process, and `slotsPerWorker` sets how many slots each Worker offers.

Third, the controller waits until all Worker pods run `sshd`. The `sshd` process is the SSH server that lets the Launcher reach each Worker. Then it runs the `mpirun` command inside the Launcher container. When `cleanPodPolicy: Running` is set, the controller terminates all Worker pods once the Launcher exits with code zero. Without that setting, the Workers keep their SSH loop running and keep holding GPUs after the work is done.

The generated hostfile and the launch command look like this, for two Workers with eight slots each. Read the hostfile first, because it tells mpirun where to place processes. Then read the launch line, which sets the total number of ranks.

```text
# Generated OpenMPI hostfile (/etc/mpi/hostfile) for slotsPerWorker: 8 and 2 Workers:
mpi-nccl-test-worker-0 slots=8
mpi-nccl-test-worker-1 slots=8

# Executed Launcher command across 2 Workers x 8 GPUs = 16 total MPI ranks:
mpirun -np 16 /opt/nccl-tests/build/all_reduce_perf -b 8 -e 128M -f 2
```

Each Worker contributes eight slots, so the launch asks for sixteen ranks. A rank is one process in the MPI job. With one GPU per rank, sixteen ranks use sixteen GPUs across the two Workers.

If you write an MPIJob, give the Launcher CPU and memory only. Request GPUs on the Workers. The Launcher runs `mpirun` over SSH and uses no GPUs. It is coordination work, and it has no reason to hold a GPU that a training rank could use.

### How it fails

Picture an on-call page at night. The workers of a PyTorchJob show Running, and then they crash after logging a timeout. A misconfigured multi-node controller can fail in several visible ways. Jobs can hang at startup barriers, crash while Python functions are deserialized, or waste idle GPU nodes. The table maps each symptom to its root cause boundary and its fix. Read each symptom as a question you can ask the cluster. The row tells you which layer to check next.

| # | Failure mode | Exact symptom and command evidence | Root cause boundary | Fix |
|---|---|---|---|---|
| 1 | PyTorchJob workers fail with `c10d::socketTimeout` or `Name or service not known` for `MASTER_ADDR` | Worker pods show Running, then crash after logging `connect() timed out` or `gaierror: Name or service not known` for `<job>-master-0`. | Headless Service, CoreDNS or a pending `master-0`. Either `master-0` is stuck in Pending because gang scheduling is off, or a NetworkPolicy blocks DNS on port 53 or the `MASTER_PORT` (`23456`). | Turn on gang scheduling with PodGroup, Kueue or KAI, so workers never start before `master-0`. Allow DNS on port 53, and allow TCP traffic inside the job. |
| 3 | The MPIJob Launcher hangs, or shows `Permission denied (publickey)` | `mpi-nccl-test-launcher` starts `mpirun -np 16`, then hangs. Or it exits with `ssh: connect to host mpi-nccl-test-worker-0 port 22: Connection refused` or `Permission denied`. | The Worker's sshd or SecurityContext. The worker image has no OpenSSH server, the process runs as a non-root user that cannot bind port 22, or a NetworkPolicy blocks port 22. | Make sure the worker image runs sshd on the configured port. Check that the mounted SSH Secret has `0600` permissions. Allow SSH inside the job, and allow the ephemeral MPI ports. |
| 5 | Every worker in a PyTorchJob reports rank 0, or two pods share a rank | The rendezvous never completes. Logs show duplicate ranks, or the job waits for a peer that never checks in. | The injected `RANK` values are wrong. This can follow a manual edit of the pod spec. | Compare `RANK` and `WORLD_SIZE` in each pod. Do not hand-edit injected values. Recreate the job through the operator. |
| 9 | A JobSet child Job fails, and the whole set restarts | One child Job reaches its backoff limit. The other child Jobs restart too, even though they did not fail on their own. | This is JobSet's single failure domain at work. Any child failure beyond its backoff limit recreates all child `replicatedJobs` together. | Read the failing child's logs first. Set the backoff limit to suit your job. Expect the whole set to restart, because the ranks must stay in step. |

The first two rows are about getting the job started. The later rows are about keeping it correct once it runs. A job that never starts rarely needs a change to its training code.

### Checkpoint questions (part 6.21)

The questions below test whether the main ideas hold together. Try each question before you open the answer.

<details>
<summary>1. What four automated actions does the Kubeflow PyTorchJob controller perform when a user submits a PyTorchJob custom resource?</summary>

1. It tells the single Master pod at rank zero apart from the Worker pods at ranks one through N minus one.
2. It creates a Kubernetes Headless Service, so every worker can resolve the Master pod through CoreDNS.
3. It injects `MASTER_ADDR`, `MASTER_PORT`, `WORLD_SIZE` and `RANK` into every container.
4. It tracks completion once the Master pod exits with code zero, and it coordinates failure restarts across the gang.
</details>

<details>
<summary>11. What is a JobSet, and which limitations of a standard Kubernetes batch/v1 Job does it solve?</summary>

A standard batch Job manages only one homogeneous pod template. A JobSet groups several distinct Indexed Job templates under one parent object. It gives them shared headless DNS service discovery and ordered startup dependencies. It also applies one failure policy, so every child job restarts together if any child job fails.
</details>

<details>
<summary>14. How does the Kubeflow MPIJob Operator coordinate distributed execution across Launcher and Worker pods?</summary>

The MPIJob Operator creates one Launcher pod and several Worker pods. It generates an ephemeral SSH keypair that goes into every pod, and it builds an OpenMPI hostfile that is mounted into the Launcher. When all Worker pods are ready and running `sshd`, the controller runs `mpirun` inside the Launcher pod over SSH.
</details>

<details>
<summary>15. When an MPIJob sets slotsPerWorker to 8 across 2 Workers, why does the Launcher run mpirun -np 16, and how many GPUs should the Launcher pod request?</summary>

Two Worker pods with eight slots each give sixteen MPI ranks, so each rank gets one GPU. The Launcher should request zero GPUs. It only starts `mpirun` over SSH to spawn processes on the Worker pods. Requesting GPUs on the Launcher would waste a whole GPU node.
</details>

## Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means, and a fix. Work through the checks before you change anything. Start with the symptom. Look at the wide picture first, collect evidence, fix the smallest thing you can, and then check that the symptom is gone.

Commands marked `(not verified here)` are standard Kubernetes or Linux tools whose exact flags were not run in the source material. Check the flags against your own versions before you run them.

#### Case 1: a gang job started half and deadlocked

Situation: an 8-pod PyTorch training job was submitted to the cluster this morning. The dashboard shows 7 pods Running, and the GPU graphs read 0%. The eighth pod is Pending. The on-call engineer wants to restart all the pods, and a colleague suggests adding a node.

What you check first:

1. `kubectl get pods -n ml-team-a -o wide` (not verified here) to see which pods run and which one is Pending, and on which nodes the running pods sit.
2. `kubectl describe pod <pending-pod> -n ml-team-a` (not verified here) and read the Events section, clause by clause.
3. `kubectl get podgroup -n ml-team-a` (not verified here) to see whether the gang object exists, and what its `minMember` is. If the job has no PodGroup or Workload, gang scheduling is off.
4. `kubectl logs <rank-0-pod> -n ml-team-a` (not verified here) and look for a line that says the job is waiting for more peers at the rendezvous.
5. `nvidia-smi` (not verified here) on one of the running nodes, to confirm that GPU use is 0% and not a slow start.

What the output tells you: if the event says `Insufficient nvidia.com/gpu`, the cluster had room for only 7 of the 8 pods, and the default scheduler placed the 7 alone. The rendezvous log confirms the deadlock. If there is no PodGroup or Workload object, gang scheduling was never turned on for this job. The 7 running pods are not broken. They are waiting for a peer that cannot be placed.

The fix: do not restart the running pods, because that only repeats the deadlock. Delete the job, after you confirm that nobody needs its current state, so the held GPUs are released. Resubmit it with gang scheduling, through a PodGroup with `minMember: 8`, Kueue, or Volcano with `minAvailable: 8`. Adding a node can help only if the cluster is truly short by one node. It is not the first step, because the gang rule would have held the job until the full set fit. Check that the events now show the job waiting as a whole, and that no pod binds until all eight can be placed.

#### Case 2: a Kueue workload stays pending

Situation: a team reports that its PyTorchJob has been sitting for 40 minutes, with no pods at all. The job shows Suspended. The team asks why the cluster has free GPUs but the job does not start.

What you check first:

1. `kubectl get pytorchjob -n team-a` (not verified here) to confirm the job is Suspended and has no pods.
2. `kubectl get workloads -n team-a` (not verified here) and then `kubectl get workload <name> -n team-a -o yaml` (not verified here). Read the Admitted condition and its reason.
3. `kubectl get localqueue -n team-a` (not verified here) to confirm that the LocalQueue named in the job's `kueue.x-k8s.io/queue-name` label exists.
4. `kubectl describe clusterqueue <cluster-queue-name>` (not verified here) to read the nominal quota, the borrowing limit and the usage for each flavor.
5. `kubectl get resourceflavor` (not verified here) and `kubectl describe resourceflavor <name>` (not verified here) to confirm that the flavor labels match the nodes you expect.

What the output tells you: a reason of `InsufficientQuota` means the ClusterQueue has no free quota in any acceptable flavor. If the usage column shows the first flavor full and borrowing blocked, check the `flavorFungibility` setting. A missing LocalQueue means the label points to a queue that does not exist, so the workload is never admitted. If the quota looks free but the reason is still `InsufficientQuota`, check the flavor the workload asks for, and whether its nominal quota is zero in that flavor. Free GPUs on the dashboard do not count when they sit outside the flavor the ClusterQueue uses.

The fix: if the LocalQueue is missing, create it, or fix the label so it names the right queue. If the quota is full, wait, lower the request, or ask the platform owner to adjust the quota. If the first flavor is full and the job could use the second flavor, check whether `whenCanBorrow` and the flavor order send the job to the right tier. Do not delete the Pods, because there are none. Do not edit the node labels to force admission. Check that the Admitted condition flips to True, and that the job then creates pods.

#### Case 3: PyTorchJob workers cannot rendezvous

Situation: a PyTorchJob with one Master and three Workers starts. The three Workers show Running, then crash after a timeout. Their logs say they cannot connect to the Master. The engineer suspects the Master pod is slow to start.

What you check first:

1. `kubectl get pods -n llm-training -o wide` (not verified here) to see whether `llm-training-master-0` is Running, and whether it has an IP address.
2. `kubectl get svc -n llm-training` (not verified here) to confirm that the headless Service exists, and that `CLUSTER-IP` shows `None`.
3. `kubectl exec <worker-pod> -n llm-training -- nslookup llm-training-master-0` (not verified here) to test whether a Worker can resolve the Master name.
4. `kubectl exec <worker-pod> -n llm-training -- env | grep -E 'MASTER_ADDR|MASTER_PORT|WORLD_SIZE|RANK'` (not verified here) to read the injected values in each Worker.
5. `kubectl get networkpolicy -n llm-training` (not verified here) to check whether any policy blocks DNS on port 53, or the rendezvous port 23456.

What the output tells you: if the Master is Pending, the Workers started first, and they are looking for a coordinator that does not exist yet. If `nslookup` fails, the headless Service or the DNS path is wrong, or a policy blocks port 53. If the lookup works, but the connection times out, check the port and the network policy. A duplicate `RANK` value, or a `WORLD_SIZE` that does not match the number of pods, tells you the injected environment is wrong.

The fix: if the Master is Pending, turn on gang scheduling, so no Worker starts before the Master is placed. If DNS is blocked, allow DNS on port 53, and allow TCP traffic inside the job on the rendezvous port. If the environment values are wrong, do not edit them by hand. Recreate the job through the operator. Check that all four Workers reach the rendezvous, and that the Master logs show the group is complete.

#### Case 4: a JobSet child job failed, and the restart policy restarted everything

Situation: a JobSet with a dataset initializer and a trainer runs overnight. In the morning, the trainer's pods have restarted, and the initializer's pods have also restarted, even though the initializer finished its work hours ago. The team asks why the initializer was restarted.

What you check first:

1. `kubectl get jobset -n ml-team-a` (not verified here) and `kubectl describe jobset <name> -n ml-team-a` (not verified here). Read the conditions and the failure reason.
2. `kubectl get jobs -n ml-team-a` (not verified here) to see each child Job, its replicas and its status. Find the one that failed.
3. `kubectl logs job/<failed-child-job> -n ml-team-a` (not verified here), or the logs of its failed pod, to find the first error.
4. `kubectl describe job <failed-child-job> -n ml-team-a` (not verified here) and read the backoff limit and the failed count.
5. Check the JobSet `spec.failurePolicy`, if one is set, to see which rules the set uses for restarts (not verified here).

What the output tells you: if the trainer's child Job passed its backoff limit, the JobSet treats the whole set as one failure domain. It tears down and recreates every child `replicatedJob`. That is why the initializer restarted, even though it did nothing wrong. If the trainer failed for a short reason, such as a bad path, a single restart is not the answer. The first error in the trainer log is the real cause.

The fix: read the trainer's first error, and fix the cause before you change any policy. Then set the backoff limit so that transient failures can recover without a full restart. If the initializer must not run again, make sure it is not part of the set that restarts together, or split the work into a separate job that runs once. Keep the rule that the ranks stay in step, so a partial restart is not allowed. Check that the trainer reaches Running, and that the initializer is not started again.

#### Case 5: the MPI launcher cannot ssh to the workers

Situation: an MPIJob for an `all_reduce_perf` test has been running for 20 minutes. The Launcher log shows `Permission denied (publickey)` or a connection refused message. The two Worker pods show Running, and their GPUs are allocated.

What you check first:

1. `kubectl get mpijob mpi-nccl-test -n mpi-test -o yaml` (not verified here) to confirm `slotsPerWorker`, the Launcher replicas, and the `cleanPodPolicy` value.
2. `kubectl get pods -n mpi-test -o wide` (not verified here) to see the Launcher and the two Workers, and their node names.
3. `kubectl logs mpi-nccl-test-launcher -n mpi-test` (not verified here) and read the first ssh error.
4. `kubectl exec mpi-nccl-test-worker-0 -n mpi-test -- ps aux | grep sshd` (not verified here) to confirm that the SSH server runs in the Worker.
5. `kubectl exec mpi-nccl-test-launcher -n mpi-test -- cat /etc/mpi/hostfile` (not verified here) to confirm the hostfile names the Workers, with `slots=8` each.
6. `kubectl describe secret <mpi-ssh-secret> -n mpi-test` (not verified here) to see that the key is present. Do not print the key itself.

What the output tells you: `Connection refused` on port 22 means sshd is not running, or it listens on another port. `Permission denied (publickey)` means the key in the Launcher does not match what the Worker trusts, or the key file mode is wrong. A hostfile that names the wrong host means the DNS name or the Service is wrong. If the Worker image has no OpenSSH server, or runs as a user that cannot bind port 22, the fix belongs in the image or the SecurityContext.

The fix: make sure the Worker image runs sshd on the configured port, and that the Worker runs as a user that can bind it. Check that the SSH Secret is mounted with `0600` permissions. Allow SSH between the job's pods, and allow the MPI ports. Then recreate the job, so the operator makes a new keypair and a new hostfile. Do not copy keys into pods by hand. Check that the Launcher log now shows the ranks starting, and that the `all_reduce_perf` output begins.

#### Case 6: the job is admitted, but its GPUs are fragmented across nodes

Situation: a 4-node job, with 8 GPUs per node, is admitted by Kueue. Its pods are Pending for 30 minutes, and the event says the job cannot be placed. The dashboard shows 40 free GPUs spread across the cluster. The team asks why a job that was admitted cannot run.

What you check first:

1. `kubectl get pods -n ml-team-a -o wide` (not verified here) to see which pods are Pending and what the events say.
2. `kubectl describe pod <pending-pod> -n ml-team-a` (not verified here) and read the event. A line such as `Insufficient nvidia.com/gpu` on each node tells you the placement failed on capacity.
3. `kubectl describe node <node-name>` (not verified here) on several nodes, and read the Allocated resources table. Count the free `nvidia.com/gpu` units on each node.
4. `kubectl get nodes -L <label-key>` (not verified here) to confirm which nodes carry the flavor labels the job asks for.
5. Check the scheduler profile in use, with the `schedulerName` field of the pods, to see whether it uses MostAllocated or LeastAllocated bin packing (not verified here).

What the output tells you: if each node has 2 or 3 free GPUs, but no node has the 8 that one pod needs, the free GPUs are fragmented. Admission was correct, because quota counts total GPUs, but placement needs whole nodes. If the scheduler uses LeastAllocated, small jobs have spread across the nodes, and each one holds a few GPUs. That is the common cause of fragmentation.

The fix: use a binpack-scheduler profile with MostAllocated and GPU weight 5, so small pods pack onto the fuller nodes and empty nodes stay empty. If small jobs are already spread out, a Descheduler can rebalance them, but only with a matching strategy and a PodDisruptionBudget for running gangs. If the job cannot wait, move it to a flavor or pool with whole free nodes. Check that the pods bind, and that the free GPU count per node shows whole nodes again.

### Checkpoint questions (console cases)

Use these questions to check your reasoning before you move on.

<details>
<summary>1. In Case 1, why is restarting the 7 running pods the wrong first step?</summary>

The 7 running pods are waiting at the rendezvous for the eighth pod, which cannot be placed. A restart puts them back in the same state. The deadlock stays, and the GPUs are paid for again. The first step is to free the held GPUs and resubmit the job with gang scheduling, so that no pod binds until the whole set fits.
</details>

<details>
<summary>2. In Case 2, the cluster has free GPUs, but the job reason is InsufficientQuota. What two things do you check first?</summary>

Check the LocalQueue named in the job's queue label, to confirm it exists. Then check the ClusterQueue usage for the flavor the job asks for. Free GPUs on the dashboard do not count when they sit outside the flavor the ClusterQueue uses, or when the nominal quota in that flavor is used up.
</details>

<details>
<summary>3. In Case 3, what does a failed nslookup of the Master name tell you, and what does a duplicate RANK tell you?</summary>

A failed `nslookup` means the Worker cannot find the rank-0 pod through the headless Service or DNS. The causes are a wrong Service, a missing Master pod, or a policy that blocks port 53. A duplicate `RANK` means the injected environment is wrong. Two pods claim one slot, and the rendezvous cannot complete. Do not fix that by editing values by hand. Recreate the job through the operator.
</details>

<details>
<summary>4. In Case 4, why did the initializer restart when it had already finished?</summary>

A JobSet treats the whole set as one failure domain. When one child Job passes its backoff limit, JobSet tears down and recreates every child `replicatedJob` together. The initializer did nothing wrong. It restarted because the trainer failed, and the set restarts as one unit so the ranks stay in step.
</details>

<details>
<summary>5. In Case 5, what does Connection refused on port 22 mean, compared with Permission denied (publickey)?</summary>

Connection refused on port 22 means nothing is listening on that port in the Worker. The sshd process is not running, or it listens on a different port. Permission denied (publickey) means the Worker is reachable, but it does not accept the key the Launcher offers. The likely causes are a key mismatch or a wrong file mode on the mounted Secret.
</details>

<details>
<summary>6. In Case 6, why is the admission correct even though the job cannot place its pods?</summary>

Kueue counts total GPUs against the quota. The job's 32 GPUs fit the quota in total, so the job is admitted. But placement needs 4 whole nodes with 8 free GPUs each. The free GPUs are spread as small pieces across many nodes, so no set of four whole nodes is free. Admission and placement answer different questions.
</details>
