---
id: "c11-07"
title: "11.7 Multi-node jobs: why a pod cannot span nodes, and gang scheduling concepts"
sidebar_label: "11.7 Multi-node jobs: why a pod cannot span nodes, and gang scheduling concepts"
sidebar_position: 7
description: "Why a Kubernetes Pod is bounded to a single node, how partial Pod placement deadlocks PyTorch rendezvous barriers, and how gang scheduling, bin packing, descheduling, and backfill queues solve multi-node GPU orchestration."
status: "drafted"
tier: "1"
level: "A"
lab_venue: "GCP / GKE"
---

# 11.7 Multi-node jobs: why a pod cannot span nodes, and gang scheduling concepts

| | |
|---|---|
| Level | Advanced |
| Priority tier | 1 |
| Lab venue | GCP / GKE and local Python 3 simulation lab |
| Part | Part 11: GPUs on Kubernetes, scheduling and virtualization |
| Coverage file | `planning/coverage/chapters/11-07.md` |

## Why this matters for AI infrastructure

Picture a researcher who submits one Pod that asks for 64 GPUs on a cluster built from 8-GPU servers. The Pod stays Pending forever, and the scheduler's event log says it cannot find enough GPUs. The total may look large enough on a dashboard, since the cluster holds many servers. What it lacks is one server with 64 GPUs inside it. Everything you learned about single-node Kubernetes hits a hard wall once a model or training run needs more capacity than one server can offer.

![Stacked boxes showing why a 64-GPU Pod cannot schedule.](./img/g-1203.jpg)
*Figure 11.7.V. A large job must become several Pods.*


A Kubernetes Pod cannot span multiple nodes. A node is one machine in the cluster. A Pod is the smallest unit the scheduler places, and you can think of it as a sealed box that holds one or more containers. The box is never split across machines, so it lands on one node or it does not land at all. In the Kubernetes object model, a Pod is the smallest atomic unit of placement. Its `spec.nodeName` field holds one string that names one Node. Every container inside that Pod shares a single Linux network namespace, which is a private set of network interfaces and routes. The containers also share an IPC namespace, which holds the shared memory and message queues that processes use to talk on one machine. They share one local kubelet lifecycle too. The kubelet is the agent on each node that starts and watches the containers. Physical GPU servers typically hold at most 8 or 16 GPUs per baseboard, which is the main circuit board that carries the GPU sockets. That is why any large training job or sharded inference pipeline must be split into a group of coordinated Pods across multiple nodes.

The block below lists the failure modes and the scales at which they appear. Read each line as a symptom, the size of job that triggers it, and the cost it causes. That way you can match what you see on screen to its cause.

```text
Multi-Node Scheduling Failure Modes and Scales:
- Single-Pod node limit: 8 or 16 GPUs per baseboard (a 64-GPU or 1,024-GPU job or 175B+ LLM on two 8-GPU 80 GB A100 nodes cannot fit in 1 Pod).
- 7-of-8 partial placement deadlock: 8-Pod (64-GPU) job on 56 free GPUs (7 nodes) places Pods 0..6 and leaves Pod 7 Pending.
- Deadlock cost: 56 GPUs sit at 0% compute utilization, burning $140/hour at $20/hour per 8-GPU node ($10-$30/hour typical range).
- Two-job mutual deadlock: Two 8-Pod (64-GPU) jobs on a 12-node (96-GPU) cluster split 6 + 6 nodes (48 + 48 GPUs), deadlocking 100% of the cluster.
- Head-of-line blocking: 1,024-GPU (128-node) head job waiting 45 minutes for 24 GPUs holds 1,000 free GPUs idle (750 GPU-hours wasted).
- Thundering herd & impossible gang: 50,000 jobs in 2 seconds (25,000 jobs/s) or minAvailable: 1000 on a 500-node cluster OOM-kills etcd/kube-apiserver.
```

Once one training run becomes several Pods, three failure modes appear. The first is partial-allocation rendezvous deadlock. A rendezvous is the meeting point where every worker must check in before training starts. Standard per-Pod scheduling can place only some of the Pods a job needs, and the job can then deadlock at that meeting point. The second is head-of-line blocking. The head of a queue is the first job waiting in line. Strict all-or-nothing gang scheduling can let that head job block everything behind it, unless the queue supports wall-time backfill scheduling. Backfill, covered later in this chapter, lets short jobs run in the gap. The third is control-plane overload. Unthrottled bursts of job submissions and oversized gang requests can exhaust etcd memory and stall the cluster control plane. etcd is the database that stores the cluster state, and the control plane is the set of components that manage it.

The rest of this chapter follows one thread. It starts with why a Pod is bounded to one node, and how PyTorch rendezvous barriers tie multi-Pod jobs together. Then it looks at how gang scheduling removes partial-allocation deadlocks, through PodGroup, Kueue, Volcano, NVIDIA KAI Scheduler and KEP-4671. KEP is a Kubernetes Enhancement Proposal, the formal design document for a change to Kubernetes. The chapter finishes with bin packing, descheduling, backfill queues, Slurm integration, shared checkpoint storage and network policies.

If a job needs more GPUs than one server holds, plan it as a group of Pods from the start. Waiting until the scheduler rejects it only wastes the time you spent on the single-Pod version.

## Prerequisites and outcomes

### Prerequisites

Start with Chapters 11.1 through 11.6, especially the four placement questions of capacity, eligibility, locality and coordination. Those questions decide where any Pod can go. This chapter adds a rule about how many Pods must go together. You should also know the basic vocabulary of distributed training. A worker is one process that trains on its own GPUs. Its rank is its integer index in the group, and the world size is the total number of workers. Data parallelism copies the whole model to every worker and splits the data among them. Model parallelism splits the model itself across workers.

### Outcomes

The chapter covers why a Pod cannot span nodes, how a PyTorch rendezvous barrier ties a group of Pods together, and how gang schedulers keep that group from starting in pieces. It then covers bin packing and descheduling, which keep the rest of the cluster busy. It continues with backfill queues, the control-plane limits a careless submission can hit, storage for checkpoints, and the network rules that protect a training cluster. Each part maps to one of the concept sections below, so you can follow along as you read.

If the prerequisites feel unfamiliar, read those chapters before you move on to the intermediate material.

## Concepts: basics to intermediate to advanced

Why can't one Pod simply hold the whole job? That question shapes everything else in this chapter. A single Pod cannot cross the boundary of one machine, so the answer starts there. The sections below begin with that boundary and then work toward the harder failures that appear once a job becomes several Pods.

![Two panels comparing one Pod with a multi-Pod job.](./img/g-1204.jpg)
*Figure 11.7.V. The node boundary shapes everything about multi-node jobs.*


### 1. Basics: Why a Pod cannot span nodes and why microservices scheduling breaks batch AI

#### Why a Kubernetes Pod is strictly bound to one Node

Imagine a new engineer who writes a Pod manifest asking for 64 GPUs on a cluster of 8-GPU nodes. They apply the file, run `kubectl get pods`, and see the Pod stuck in Pending. The event log shows an insufficient GPU event. A manifest is the YAML file that describes the object you want, and an event is the message Kubernetes writes when something notable happens. Kubernetes never splits a single Pod across machines, so no amount of waiting will satisfy that request.

A Pod is a co-located execution sandbox, which means its containers are placed together and run in one isolated environment. A single kubelet on a single Node manages that sandbox. That has two consequences. First, when kube-scheduler binds a Pod, it writes one host string into `spec.nodeName`. Only the kubelet watching that specific node creates the Pod sandbox. Second, all containers inside a Pod share one Linux network namespace and one IPC namespace for `/dev/shm` shared memory. Each physical server has its own kernel, with its own network stack and its own shared memory. Those cannot merge across machines. Sharing one kernel IPC or network namespace across separate physical servers is impossible without a distributed operating system hypervisor.

The scheduler applies the same boundary when it picks a node. During the Filter phase, the scheduler checks each candidate node and removes the ones that cannot run the Pod. The NodeResourcesFit plugin asks whether one single node has enough allocatable GPUs for the Pod request. Allocatable is the amount a node advertises as free for Pods, after the system keeps its own share. As shown in Chapter 11.6, even a request for two MIG slices needs one node that holds both free slices at the same time. MIG, or Multi-Instance GPU, is the NVIDIA feature that splits one physical GPU into isolated slices. Picture two nodes that each hold one free slice. A Pod requesting 2 slices stays Pending, because neither node holds both.

The block below shows three requests that run into the single-node boundary, and what each one looks like from the scheduler's side.

```text
Single-Node Pod Resource Boundary Examples:
- Full-GPU request: Pod requesting nvidia.com/gpu: 64 on 8-GPU nodes -> Pending (Insufficient nvidia.com/gpu).
- Multi-slice MIG request: Pod requesting nvidia.com/mig-2g.45gb: "2" (~76 SMs) when two nodes each have 1 free slice -> Pending.
- Multi-node decomposition: 64-GPU training job or 175B-parameter inference server -> 8 coordinated Pods (1 Pod x 8 GPUs per node).
```

The result is a simple rule you can apply to any job. Any workload that needs more GPUs than one physical server holds must run as multiple Pods across the network. Before you write a manifest, ask two questions. How many GPUs does one server hold? How many does the job need? If the second number is larger, you have a multi-Pod job. Each worker Pod typically claims all 8 GPUs on its host node, and it coordinates with its peers over InfiniBand, RoCE or Ethernet. InfiniBand is a high-speed network fabric common in GPU clusters. RoCE, RDMA over Converged Ethernet, carries the same kind of direct memory transfers over standard Ethernet hardware. RDMA, or Remote Direct Memory Access, lets one machine read or write another machine's memory without going through the operating system on either side.

#### The paradigm shift: Microservices vs Distributed AI Batch Jobs

When platform teams run multi-Pod training jobs on a default Kubernetes cluster, operational friction shows up quickly. The nodes look healthy, and the jobs still do not run. The cause is a mismatch between what Kubernetes was built for and what an AI job needs. Kubernetes was originally engineered for stateless web microservices, where replicas are independent and interchangeable. A stateless service keeps no memory of past requests, so losing one replica costs only that replica's traffic. Distributed AI training behaves more like a tightly coupled supercomputer job. Every replica must run at the same time, or the entire job stalls.

The table compares the two workload styles one dimension at a time, so you can see where default Kubernetes assumptions stop fitting. Read it row by row. The Pod Coupling and Scheduling row carries most of the weight in this chapter.

| Architectural Dimension | Traditional Microservices (Default Kubernetes) | Distributed AI Training & Multi-Node Inference |
|---|---|---|
| **Pod Lifecycle** | Long-running servers; restart individual failed Pod in place | Run-to-completion batch jobs or sharded model groups; exit code `0` and coordinated checkpoint recovery govern lifecycle |
| **Pod Coupling & Scheduling** | **Independent per-Pod scheduling:** `3` of `4` web replicas can serve `75%` of traffic | **Gang Scheduling (All-or-Nothing):** `7` of `8` training Pods serve **`0%`** of traffic and deadlock at the rendezvous barrier |
| **When Capacity is Full** | Immediate placement or `Pending` Pod churn in `etcd` | Hold the entire job suspended in a **Queue** (`Kueue` / `Slurm`) until full quota and topology are available |
| **Preemption Model** | Node-pressure eviction (`DiskPressure`, `MemoryPressure`) | Priority, cohort borrowing reclamation (`reclaimWithinCohort`), and fair-share preemption with checkpoint grace periods |
| **Network Traffic Pattern** | Primarily **North-South** client-to-API ingress and light East-West RPCs over TCP/IP CNI overlays | Massive synchronous **East-West** collective bursts (`AllReduce`, `AllGather`, `ReduceScatter`) requiring `200–400 Gbps` InfiniBand / RoCE with GPUDirect RDMA (`40%–60%` latency reduction) |

#### PyTorch Rendezvous and the 7-of-8 Partial-Allocation Deadlock

Imagine the scheduler places seven of the eight Pods in a training job. Each running Pod shows Running in the dashboard, and the GPU graphs read zero. The eighth Pod waits in Pending for a node that is still busy. Nothing crashes, and nothing trains. Why can't 7 out of 8 training Pods make partial progress while the 8th waits to schedule? They cannot train without the eighth. Suppose 7 Pods start on 7 nodes while the 8th Pod waits in Pending. Each node costs $20 per hour, so 7 nodes cost $140 per hour. All 56 allocated GPUs sit at 0% compute utilization and burn that $140 per hour for zero training steps.

Distributed training frameworks such as PyTorch DDP, FSDP, DeepSpeed and Megatron-LM run a synchronous rendezvous and collective communication loop. DDP is PyTorch's DistributedDataParallel, FSDP is Fully Sharded Data Parallel, and DeepSpeed and Megatron-LM are two large-model training libraries. The rendezvous comes first, at startup. Think of it as a roll call before a field trip, where the bus does not leave until every student answers. Every worker connects to a shared rendezvous endpoint on `MASTER_ADDR` and `MASTER_PORT`, using a c10d TCP store or etcd. c10d is PyTorch's distributed communication layer, and a TCP store is a small key-value server that the workers use to find each other. The rendezvous store then waits until every expected participant, from rank 0 through `world_size - 1`, has registered. Finally, an atomic barrier blocks each worker inside `torch.distributed.init_process_group()` until all `world_size` workers arrive. An atomic barrier releases everyone together, once the last worker arrives, and never releases a partial group.

The loop does not end at startup. Even after initialization completes, every training step runs synchronous collective operations across the whole gang. A collective operation is one step in which every worker exchanges data with the others. Data parallelism runs AllReduce to average tens of gigabytes of gradients. Gradients are the numbers that tell the model how to change after each batch. Tensor parallelism and FSDP run per-layer AllGather and ReduceScatter collectives instead. If one worker is missing or stalled, every other worker blocks at the collective barrier and waits for it.

The flowchart below shows the two paths side by side, so you can see where the gang rule changes the outcome. Read the top path first, the one without gang scheduling. Then read the bottom path, which holds all eight Pods until the whole set fits.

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

The problem gets worse on a shared cluster, and you can see it in the numbers. Suppose a cluster has 12 nodes with 96 GPUs free, and two researchers each submit an 8-node training job that requests 64 GPUs. Under default per-Pod scheduling, Job A claims 6 nodes and waits for 2 more. Job B then claims the other 6 nodes and also waits for 2 more. Six plus six uses all 12 nodes, so neither job can reach 8 nodes. All 96 GPUs stay deadlocked forever until an operator deletes one job. No single job did anything wrong. Each scheduling decision looked reasonable on its own, and the two together locked the cluster.

---

### 2. Intermediate: Gang scheduling architectures, bin packing, and the Descheduler

#### Gang scheduling and the PodGroup contract

Picture a job that lands on only some of its nodes. Those GPUs are paid for, but they sit idle and cannot run the job. Other teams cannot use them either, because the held nodes look busy to the scheduler. Partial placement is expensive for exactly this reason. Without group awareness, a job that lands only partly strands costly GPUs, and other tenants cannot run their smaller workloads. A tenant is a team or customer that shares the cluster. The cluster scheduler therefore has to stop treating multi-node training Pods as independent microservices. Gang scheduling is the mechanism that does this.

Gang scheduling, also called coscheduling, enforces an all-or-nothing placement contract across a group of Pods. You can think of a gang as a team that either boards the bus together or waits at the stop. The scheduler holds every Pod in the group as pending or reserved. It binds them to nodes only when the entire minimum group can be placed at the same time, within a configured timeout. Four main gang-scheduling solutions are in production use for Kubernetes today. The upstream KEP-4671 proposal, which covers a native Workload API, sits alongside them. An API here means the set of object types and fields that a program uses to talk to the cluster.

The table compares the four options by architectural layer, gang mechanism and best fit. Read the layer column first, because it tells you whether a solution replaces the scheduler or works beside it.

| Solution | Architectural Layer | Gang & Topology Mechanism | Best Production Fit |
|---|---|---|---|
| **1. Coscheduling Plugin (`PodGroup` CRD, `scheduling.x-k8s.io/v1alpha1`)** | Scheduler extension plugin inside `kube-scheduler` (`scheduler-plugins`) | Groups Pods labeled `scheduling.x-k8s.io/pod-group: <name>`; holds binding until `minMember` Pods fit within `scheduleTimeoutSeconds: 300`. No native topology or quota management. | Existing clusters wanting lightweight all-or-nothing gang scheduling without replacing `kube-scheduler`. |
| **2. Kueue (`kueue.x-k8s.io/v1beta2`)** | Job-level **Admission Controller** & Queue Manager sitting above the scheduler | Suspends jobs until `ClusterQueue` / `LocalQueue` has quota; evaluates ordered `ResourceFlavor`s (`gpu-nvlink-infiniband` before `gpu-standard-ethernet`) and `cohort` borrowing (`nominalQuota: 10`, `borrowingLimit: 22`). | Multi-tenant GPU-as-a-Service (`GPUaaS`) needing hierarchical quotas, cohort borrowing, priority preemption (`WorkloadPriorityClass`), and compatibility with `kube-scheduler`, KAI, or Volcano. |
| **3. NVIDIA KAI Scheduler (`kai.run.ai/v1`)** | Full alternative GPU scheduler open-sourced from Run:ai by NVIDIA | Native gang scheduling (`schedulerName: kai-scheduler`) + `Project` quotas (`gpuQuota: 8`) + fractional/time-sliced GPUs + deep NVLink/NVSwitch/InfiniBand topology placement. | Large-scale NVIDIA GPU clusters (`100s–1,000s` of GPUs) requiring unified gang scheduling, fractional sharing, and hardware topology optimization. |
| **4. Volcano (`batch.volcano.sh/v1alpha1`)** | Monolithic batch scheduler (`schedulerName: volcano`) | Replaces or complements `kube-scheduler` with `Job`, `PodGroup` (`minAvailable: 8`), `Queue`, `RestartJob` policies on `PodEvicted`, backfill, and topology plugins. | HPC-style Kubernetes clusters running mixed PyTorch, MPI, Ray, and Apache Spark batch workloads. |

In a real enterprise cluster, these solutions are often stacked rather than chosen one at a time. A team might run Kueue as the admission layer, and then let a gang-aware scheduler or a workload operator handle placement. An operator is a controller that knows how one kind of job should run. Common workload operators include Kubeflow PyTorchJob, TrainJob and LeaderWorkerSet for multi-node sharded LLM inference. The division of labor is simple. Kueue decides which job is admitted and which hardware tier it may consume. Once Kueue unsuspends the job, the underlying scheduler handles atomic gang binding and intra-rack placement. Unsuspending means clearing the flag that tells the job's controller to hold off on creating Pods. Intra-rack placement keeps the Pods of one job on machines in the same rack, so they stay close on the network.

#### Resource Bin Packing vs Default Spreading

Imagine a cluster where many small jobs each take one GPU. If the scheduler gives each job its own server, the cluster looks full while most of its GPUs sit idle. Gang scheduling alone does not stop this kind of waste, because default node scoring can still fragment GPU capacity across the cluster. Scoring is how the scheduler ranks the nodes that can run a Pod. Fragmentation means the free GPUs are scattered in small pieces that large jobs cannot use. By default, the `NodeResourcesFit` plugin in kube-scheduler uses the `LeastAllocated` strategy. That strategy spreads Pods across as many nodes as possible, so a hardware failure touches fewer replicas.

Spreading is costly when each node costs $10 to $30 per hour. Imagine 1-GPU or 2-GPU jobs spread across 8-GPU servers. Every node stays partly occupied. Fragmentation then blocks 4-GPU or 8-GPU jobs from finding contiguous free nodes. The Cluster Autoscaler, which adds and removes cloud machines, cannot terminate empty machines, because none of them are empty. The fix is a `binpack-scheduler` profile. A profile is a named scheduler setup, so a Pod that asks for this scheduler name gets this scoring. The profile uses `MostAllocated`, with a weight of 5 on `nvidia.com/gpu` and a weight of 1 on CPU and memory, to pack GPU Pods onto fuller nodes.

```text
MostAllocated Bin-Packing Node Score Formula (Weights: GPU = 5, CPU = 1, Memory = 1):
- Node 1 (6/8 GPUs = 75%, 32/64 CPUs = 50%, 256/512 GiB = 50%): (75*5 + 50*1 + 50*1) / 7 = 67.86 (Selected)
- Node 2 (2/8 GPUs = 25%, 48/64 CPUs = 75%, 384/512 GiB = 75%): (25*5 + 75*1 + 75*1) / 7 = 39.29
```

The scores above show how the scheduler chooses between two candidate nodes. Each term is a utilization percentage multiplied by its weight, and the sum is divided by the total weight, which is 7. Node 1 wins at 67.86, and Node 2 scores 39.29. Node 2 has higher CPU and memory shares, but the GPU term carries a weight of 5, so Node 1's 75% GPU share counts for more than Node 2's higher CPU and memory shares. The packing preference follows from the weights you choose.

#### Dynamic re-optimization with the Kubernetes Descheduler

Picture a cluster on a Friday afternoon. Some jobs finished early, and others are still running. The placement was tidy when the jobs first landed, but the gaps they left are scattered. Bin packing does not stay perfect. Short jobs finish at different rates and leave fragmented "Swiss cheese" nodes across the cluster. When nodes become fragmented, multi-GPU training jobs sit in the queue, even though total free GPUs across the cluster exceed the job request. The cluster has plenty of free GPUs in total, but the holes are in the wrong places.

The Kubernetes Descheduler runs periodically, as a CronJob or a Deployment. A CronJob runs on a schedule, and a Deployment keeps a process running. The Descheduler evicts sub-optimally placed Pods so kube-scheduler can pack them cleanly. Eviction deletes the Pod, and its controller creates a replacement that the scheduler places again. Without strict guardrails, though, the Descheduler on a GPU cluster can tear down active training gangs or trigger infinite eviction loops. Whenever it is active on GPU nodes, you must enforce two rules.

The first rule is to protect every running gang job with a PodDisruptionBudget. A PodDisruptionBudget, or PDB, is a Kubernetes object that tells the cluster how many Pods of a set must stay running during voluntary evictions. Evicting one worker Pod from a running 4-node LLM training job breaks the rendezvous group. It also forces an expensive checkpoint-and-resume cycle. A checkpoint is a saved snapshot of the model and optimizer state, and resume means restarting training from that snapshot. A PodDisruptionBudget with `minAvailable: 4`, matching `scheduling.x-k8s.io/pod-group: llm-training-group`, stops the Descheduler from evicting any active gang worker.

The second rule is to match the Descheduler plugin to the scheduler's scoring strategy. The `HighNodeUtilization` plugin evicts Pods from underutilized nodes, so a `MostAllocated` bin-packing scheduler can pack them onto fuller nodes. Pair `HighNodeUtilization` with the default `LeastAllocated` scheduler, though, and you get an infinite eviction loop. `LeastAllocated` schedules the evicted Pods right back onto lightly loaded nodes. The two tools undo each other, so the loop never settles. It is like one person emptying a room of chairs while another puts them back in the same spots.

Each plugin has one matching strategy, and enabling both plugins at once is invalid in every case. The table lays out those pairings. Read each row as a pair. The plugin on the left needs the strategy in the middle, and the right column says what happens when they disagree.

| Descheduler Plugin | Required `kube-scheduler` Strategy | Behavior When Misaligned |
|---|---|---|
| **`HighNodeUtilization`** | **`MostAllocated`** (Bin Packing) | Infinite eviction loop if paired with `LeastAllocated` |
| **`LowNodeUtilization`** | **`LeastAllocated`** (Spreading) | Infinite eviction loop if paired with `MostAllocated` |
| **Both Enabled Together** | **Invalid in all cases** | Immediate self-contradictory eviction churn |

---

### 3. Advanced: Head-of-line blocking, backfill, thundering herds, Slurm/Slinky, storage, and security

#### 1. Head-of-Line Blocking and Backfill Scheduling

Picture the front of a queue on a busy cluster. A 1,024-GPU job is first in line, and the cluster has 1,000 free GPUs. The job is 24 GPUs short, and running jobs will release those 24 in 45 minutes. A naive First-In-First-Out queue serves jobs strictly in arrival order, so it holds every job behind the head job until the head job starts. Strict gang scheduling creates that traffic jam. The 1,000 free GPUs sit idle for 45 minutes, which is 750 GPU-hours of waste, while short 8-GPU and 16-GPU jobs wait behind the head job. A GPU-hour is one GPU running for one hour.

Backfill scheduling fixes this without delaying the head job. Backfill means letting smaller jobs slip into a gap, as long as they finish before the gap closes. Slurm (`SchedulerType=sched/backfill`), Volcano and KAI all use it. The scheduler works out the shadow start time of the 1,024-GPU head job, which is `T + 45` minutes. The shadow start time is the moment the head job could start if nothing else changed, and `T` is the current time. The scheduler then scans the queue behind the head job. A smaller job may run immediately if its declared `TimeLimit` finishes within 45 minutes. Declared means the user states the maximum runtime when submitting the job.

As you read the scenario below, ask one question for each candidate. Will it finish before the shadow start time? The scenario lists four candidates with different time limits.

```text
Backfill Scheduling Scenario (Head Job: 1,024 GPUs; Free: 1,000 GPUs; Missing 24 GPUs free in 45 min):
- Candidate short-8gpu-a (8 GPUs, TimeLimit = 30 min <= 45 min): ADMITTED via backfill.
- Candidate short-16gpu-d (16 GPUs, TimeLimit = 45 min <= 45 min): ADMITTED via backfill (976 free GPUs remain).
- Candidate long-8gpu-b (8 GPUs, TimeLimit = 90 min > 45 min): BLOCKED (would delay the 1,024-GPU head job).
- Candidate no-timelimit-c (8 GPUs, TimeLimit = None / NO_VAL): BLOCKED (cannot prove completion before T + 45 min).
```

Two candidates are admitted and two are blocked. The reasoning is simple once you apply it to each candidate. A job that ends before the head job can start leaves the head job's GPUs alone. A job that runs past that moment would hold GPUs the head job needs. The 30-minute and 45-minute jobs finish inside the window, so they pass. The 90-minute job runs past it, so it fails.

Backfill math does not work when users leave out job runtimes. If a job has no maximum wall time, meaning `time_limit == NO_VAL`, the scheduler cannot prove it will finish before the head job starts. Wall time is the elapsed clock time a job takes, as opposed to the CPU or GPU time it uses. For that reason, production AI factories enforce mandatory wall-clock time limits. They do this with Kubernetes admission webhooks, or with Slurm `job_submit` plugins that return `ESLURM_INVALID_TIME_LIMIT`. Making the limit mandatory at submission time is what gives the scheduler the proof it needs.

#### 2. Control-Plane Thundering Herds and Impossible Gangs

Imagine a researcher who writes a loop to submit hyperparameter sweeps, and the loop runs without a pause. A hyperparameter sweep tries many settings for the same model, and each setting becomes its own job. At AI factory scale, a careless submission script like this can take down a cluster control plane. An AI factory here means a large GPU cluster run as a production service. There are two failure patterns. The first starts with a user loop that submits 50,000 individual hyperparameter sweep jobs in 2 seconds. In Kubernetes, creating 50,000 Pod objects overwhelms etcd Raft consensus and kube-apiserver memory. Raft is the agreement protocol that etcd uses to keep its copies of the data in step. kube-apiserver is the front door of the Kubernetes control plane. In Slurm, 50,000 `sbatch` RPCs saturate `slurmctld` state locks on one CPU core. Slurm is the workload manager used on many supercomputers. `sbatch` is its job submission command, and an RPC is one request sent to the controller. The flood causes `slurmd` pings to time out and flips healthy nodes to `UNKNOWN`. The slurmd daemon runs on each compute node and sends regular pings, so the controller knows the node is alive.

Platform teams guard against thundering-herd lockups on each platform. A thundering herd is a sudden burst of requests that arrives all at once. In Kubernetes, they enforce API Priority and Fairness alongside JobSet or Indexed Job completions. API Priority and Fairness sorts incoming API requests into queues by priority, so one noisy client cannot starve the rest. In Slurm, administrators require Job Arrays, such as `sbatch --array=1-50000`. A job array submits many similar tasks under one submission, which is far cheaper for the controller than 50,000 separate jobs. They also raise `MaxArraySize` above its default of 1001 in `slurm.conf`, alongside `MaxJobCount=500000` and `MinJobAge=300`. `slurm.conf` is the main Slurm configuration file. A `job_submit.lua` or C `job_submit` plugin rejects rapid single-job loops automatically. A plugin here is a small hook that runs on each submission and can refuse it.

The second pattern is an impossible gang. Suppose a user submits a Volcano Job with `minAvailable: 1000` to a cluster that has only 500 physical nodes. A gang that needs more nodes than exist can never start. If all 1,000 Pods are created directly in kube-apiserver, the gang condition can never be met. The 1,000 Pending Pods then churn through scheduler retry loops and event emission, until etcd and kube-apiserver crash with `MemoryPressure` OOM. OOM means out of memory, and MemoryPressure is the node condition that reports low memory. Each retry and each event adds more objects for etcd to hold and watch, which is how the damage builds up.

The fix is to keep impossible gangs out of etcd in the first place. Gate all batch job creation with Kueue, via `kueue.x-k8s.io/queue-name`. Think of Kueue as a waiting room in front of the cluster. The job waits there as one lightweight object, and nothing reaches the scheduler until a place is free. Kueue keeps the job suspended as a single, lightweight Workload object, marked `reason: InsufficientQuota`. No Pod is created in etcd until quota is available. Admission webhooks can also reject any job whose `minAvailable` or `min_nodes > 16` request exceeds the target partition or cluster capacity. An admission webhook is a check that runs before an object is saved, and it can refuse the object. A partition is a named group of nodes in Slurm.

#### 3. Slurm vs Kubernetes and Hybrid Orchestration

Imagine a supercomputing center that has run Slurm for years and now wants its AI teams on Kubernetes too. Many centers face this choice, and the answer is often to run both. They run Slurm alongside Kubernetes, or inside it, to orchestrate large training runs. Slurm uses four lightweight components. The `slurmctld` central controller decides which job runs where. The `slurmd` compute node daemon starts the work on each machine. The `slurmdbd` accounting daemon keeps the usage records, and the `MUNGE` authentication service proves who sent each request. Separating `slurmdbd` from `slurmctld` means MariaDB or MySQL database latency never blocks the main scheduling loop. MariaDB and MySQL are database engines. Slow database writes stay in their own process, so the scheduler keeps moving.

The block below is a reference configuration for a 128-node DGX H100 cluster, so you can see how the node, scheduler and launch settings fit together. DGX H100 is NVIDIA's eight-GPU server built on H100 GPUs. Read the block in three parts. The node line describes the hardware, the scheduler line describes how Slurm places and tracks work, and the launch line describes how a job starts.

```text
Reference 128-Node DGX H100 Slurm & MPI Configuration (volume-06):
- Node spec: NodeName=dgx-h100-[001-128] CPUs=224 Sockets=2 CoresPerSocket=56 ThreadsPerCore=2 RealMemory=2000000 Gres=gpu:h100:8 (1,024 H100 GPUs).
- Scheduler & tracking: SelectType=select/cons_tres, TopologyPlugin=topology/tree, ProctrackType=proctrack/cgroup, MessageTimeout=30, SlurmdTimeout=120.
- NUMA GRES mapping (gres.conf): AutoDetect=nvml or explicit physical core ranges COREs=0-27, 28-55, 56-83, 84-111 across 112 physical cores.
- Job launch: srun --mpi=pmix -n 1024 ./train_script or Kubeflow MPIJob (2 Worker pods x 8 slotsPerWorker) running mpirun -np 16 all_reduce_perf -b 8 -e 128M -f 2.
```

The node line shows the GPU count. 128 nodes with 8 H100 GPUs each make 1,024 GPUs. The launch line shows the same cluster from the job side. A single `srun` can start 1,024 ranks, while the Kubeflow MPIJob form starts 16 ranks on two Workers.

SchedMD provides Slinky to bridge Slurm and Kubernetes cleanly. SchedMD is the company that develops Slurm. Slinky includes a Kubernetes Slurm Operator, a REST client and a Prometheus exporter. The REST client lets other tools call the Slurm REST API, and the exporter publishes metrics for Prometheus to collect. Another pattern is Sunk or Virtual Kubelet. A virtual kubelet makes an outside system look like one more node to the Kubernetes scheduler. Sunk exposes a Slurm cluster as a virtual Kubernetes node that turns Kubernetes Jobs into `sbatch` submissions. Never run unpartitioned co-resident `kubelet` and `slurmd` daemons that both claim the same 8 GPUs on one host. Partitioning means dividing the node so that each scheduler owns a fixed set of devices. Without static node partitioning, MIG slices, and disjoint `slurmstepd` versus `kubepods` cgroups, both schedulers will double-book GPUs and trigger immediate CUDA OOM crashes. A cgroup is the Linux mechanism that groups processes and limits their resources. CUDA OOM is an out-of-memory error raised by CUDA.

#### 4. High-Speed Collectives, Checkpoint Storms, RWX Storage Sizing, and Zero-Trust Security

Picture a job that trains well on a few nodes and slows badly as the team adds more. The GPUs look busy on the dashboard, but a large share of each step goes to waiting on the network. Multi-node jobs also put pressure on East-West networks, shared storage and security boundaries. East-West traffic is the traffic between servers inside the cluster, as opposed to North-South traffic that enters from outside. Start with the network. During distributed training, standard 10 to 100 Gbps TCP/IP Ethernet is enough for 2 to 8 data-parallel nodes, as long as communication stays below 15% of step time. Gbps means gigabits per second, and TCP/IP is the standard network protocol suite. A step is one pass of forward and backward computation plus the weight update. Once communication passes 20% to 25% of step time, the cluster needs 200 to 400 Gbps InfiniBand with `MTU 4,096`, or RoCEv2 with GPUDirect RDMA. MTU is the largest packet size a link carries. GPUDirect RDMA lets the network card read and write GPU memory directly.

The block below comes from Generative AI on Kubernetes, Chapter 7, and it lists the secondary network, NCCL and storage settings. A secondary network is an extra network interface added to a Pod, alongside the normal cluster network. NCCL is the NVIDIA Collective Communications Library that carries collective operations between GPUs. Read the settings as a set. The network line sets up the fast path, the NCCL lines tell the library which adapters to use, and the storage lines size the shared disk.

```text
Multus Secondary RDMA Pod Environment & Storage Sizing Parameters (GAK Ch. 7):
- Secondary network: Multus IPoIB / RoCEv2 subnet 10.0.0.0/24 via whereabouts IPAM; Pod requests rdma/hca: 2 and Linux capability IPC_LOCK.
- GPUDirect RDMA: Reduces collective latency by 40% to 60% over RoCEv2 (100-400 Gbps) and InfiniBand (200-400 Gbps).
- NCCL environment: NCCL_DEBUG=INFO, NCCL_IB_HCA="mlx5_0,mlx5_1", NCCL_IB_GID_INDEX="3" (RoCEv2), NCCL_NET_GDR_LEVEL="5", NCCL_SOCKET_IFNAME="net1".
- RWX storage formula: Storage Required = 2 * base_model_size + checkpoint_overhead.
- Llama 3.1 8B LoRA: 2 * 16 GB base weights + 68 GB checkpoint history = 100 GB on RWX storage.
- 70B full fine-tuning: 2 * 140 GB base weights + 220 GB+ optimizer/checkpoint overhead = 500 GB+ on RWX storage.
- Ray head node NetworkPolicy TCP ports: 6379 (Ray GCS), 8265 (Ray dashboard via oauth2-proxy), 10001 (Ray client server).
```

Storage is the next bottleneck. Think of the moment when every worker in a large job saves a checkpoint at once. The writes arrive together, and the shared disk has to absorb them. If it cannot keep up, every GPU in the job waits. When a 10,000-GPU gang job writes a checkpoint at the same moment, storage I/O stalls can block every GPU in the cluster. Production platforms therefore combine S3, GCS or MinIO object storage for datasets with local NVMe burst buffers, such as `burst_buffer/datawarp` or CSI scratch volumes, for write spikes. S3 and GCS are cloud object stores, and MinIO is an open-source object store you can run yourself. Object storage holds datasets well, but it is not built for sudden write bursts. NVMe is a fast flash interface for local drives, and a burst buffer is a fast layer that absorbs a sudden write before it trickles to slower storage. CSI, the Container Storage Interface, is how Kubernetes attaches storage volumes to Pods. Shared filesystems with ReadWriteMany access, abbreviated `RWX`, such as CephFS, Lustre, WEKA, VAST, EFS or Filestore, let resumed Pods on any node read the latest checkpoint. ReadWriteMany means many Pods on different nodes can mount the same volume at once.

Security is the last piece. PyTorch Distributed and Ray use `cloudpickle` serialization without built-in authentication. Serialization turns objects into bytes so they can travel over a network, and cloudpickle can ship functions as well as data. Anyone who can reach the port can therefore send code for the cluster to run, so the network must be the first line of defense. So wrap every job in a default-deny ingress NetworkPolicy. A NetworkPolicy is a Kubernetes rule that controls which Pods may talk to which. Default-deny means nothing gets in unless a rule allows it. Allow only intra-job pod traffic, meaning traffic between Pods of the same job. Then restrict Ray head node ports 6379, 8265 and 10001 to authorized internal pods. Ray is the distributed Python framework that these ports belong to.

If a job needs more GPUs than one node holds, plan it as a gang of Pods with a queue in front of it. The queue decides when the gang may start, and the gang decides where its Pods run together.

## Commands and configurations that matter

The manifests in this section were not run on a live cluster, so treat them as templates to adapt. Each one is marked untested in its comment line, and each one is a starting point for your own cluster.

### 1. Configuring kube-scheduler for GPU Bin Packing

This profile tells kube-scheduler to pack GPU Pods onto fuller nodes, using the weights from the scoring example above. Read the file from top to bottom. The profile name is what a Pod asks for in its `schedulerName` field. The scoring strategy is `MostAllocated`, and the weights sit under each resource.

```yaml
# binpack-scheduler-config.yaml (untested here)
apiVersion: kubescheduler.config.k8s.io/v1
kind: KubeSchedulerConfiguration
profiles:
  - schedulerName: binpack-scheduler
    pluginConfig:
      - name: NodeResourcesFit
        args:
          scoringStrategy:
            type: MostAllocated
            resources:
              - name: nvidia.com/gpu
                weight: 5
              - name: cpu
                weight: 1
              - name: memory
                weight: 1
```

### 2. Defining a Coscheduling PodGroup and protecting it with a PodDisruptionBudget

The PodGroup holds the gang's size and its wait timeout. The PodDisruptionBudget keeps the Descheduler from pulling workers out of a running group. The Pod at the bottom carries the group label, so the scheduler knows it belongs to the gang.

```yaml
# podgroup-and-pdb.yaml (untested here)
apiVersion: scheduling.x-k8s.io/v1alpha1
kind: PodGroup
metadata:
  name: llm-training-group
spec:
  minMember: 4
  scheduleTimeoutSeconds: 300
---
apiVersion: policy/v1
kind: PodDisruptionBudget
metadata:
  name: llm-training-pdb
spec:
  minAvailable: 4
  selector:
    matchLabels:
      scheduling.x-k8s.io/pod-group: llm-training-group
---
apiVersion: v1
kind: Pod
metadata:
  name: llm-training-0
  labels:
    scheduling.x-k8s.io/pod-group: llm-training-group
    job-role: leader
spec:
  schedulerName: default-scheduler
  containers:
    - name: trainer
      image: nvcr.io/nvidia/pytorch:24.08-py3
      resources:
        limits:
          nvidia.com/gpu: 8
```

### 3. Volcano Gang Job and Kubeflow MPIJob

The Volcano job below asks for eight workers, each with 8 GPUs. Read the `minAvailable` line first. It is the gang's floor, the smallest number of Pods that must be placeable together. With `minAvailable: 8`, the job will not start unless all eight can be placed.

```yaml
# volcano-gang-job.yaml (untested here)
apiVersion: batch.volcano.sh/v1alpha1
kind: Job
metadata:
  name: pytorch-training-job
spec:
  minAvailable: 8
  schedulerName: volcano
  policies:
    - event: PodEvicted
      action: RestartJob
  tasks:
    - replicas: 8
      name: worker
      template:
        spec:
          containers:
            - name: pytorch
              image: nvcr.io/nvidia/pytorch:23.10-py3
              resources:
                limits:
                  nvidia.com/gpu: 8
```

API versions change between releases, so check the `apiVersion` values and resource names against your own cluster before you apply any of these files. A resource name such as `nvidia.com/gpu` has to match the device plugin you actually run.

## How it fails

When a multi-node job misbehaves, start with what you can see. Each row below pairs a symptom with the evidence that shows it, the boundary where the cause lives, and the fix. Scan the first column for the symptom on your screen, then read across to the remediation. When you triage, start with the row whose symptom matches yours.

![Stacked boxes showing a partial-allocation deadlock.](./img/g-1205.jpg)
*Figure 11.7.V. Partial allocation wastes GPUs and blocks the job.*


| Failure mode | Exact symptom & command evidence | Root cause boundary | Remediation |
|---|---|---|---|
| **1. `7`-of-`8` Partial-Allocation Rendezvous Deadlock (`56` GPUs at `0%` compute)** | An `8`-Pod (`64`-GPU) `PyTorchJob` shows `7` Pods `Running` (`56` GPUs allocated) and `1` Pod `Pending` (`Insufficient nvidia.com/gpu`). `DCGM_FI_DEV_GPU_UTIL` on all `56` GPUs is `0%`, and `kubectl logs` on rank `0` hangs at `Waiting for 1 more peers in c10d TCPStore`. | **Missing Gang Scheduling Boundary:** Default `kube-scheduler` placed `7` Pods independently when only `56` GPUs were free; PyTorch's atomic rendezvous barrier blocks until all `8` ranks connect. | Enable gang scheduling (`PodGroup` with `minMember: 8`, `Kueue`, `Volcano` `minAvailable: 8`, or `kai-scheduler`) so `0` Pods are bound until all `64` GPUs are available simultaneously. |
| **2. Descheduler infinite eviction loop on GPU training nodes** | Prometheus shows `descheduler_pods_evicted` climbing continuously every CronJob run, training jobs repeatedly restart from checkpoints, yet node consolidation never improves. | **Scheduler / Descheduler Strategy Mismatch:** `HighNodeUtilization` was enabled in the Descheduler while `kube-scheduler` remained on default `LeastAllocated`, or both `HighNodeUtilization` and `LowNodeUtilization` were enabled. | Pair `HighNodeUtilization` strictly with `MostAllocated` (`binpack-scheduler`), never enable `HighNodeUtilization` and `LowNodeUtilization` together, and protect running gangs with a `PodDisruptionBudget` (`minAvailable: 4`). |
| **3. `kube-apiserver` / `etcd` OOM crash during `1,000`-Pod gang submission** | `kube-apiserver` restarts repeatedly and `kubectl` times out. Master nodes report `MemoryPressure` and `etcd` DB size spikes after a user submits a Volcano Job with `minAvailable: 1000` on a `500`-node cluster. | **Un-gated Oversize Gang Churn:** Creating `1,000` unschedulable Pending Pods directly in the API server causes continuous scheduler and controller retry events that exhaust `etcd` watch caches. | Delete the offending `Job`, place **Kueue** in front of batch workloads so jobs remain suspended as a single `Workload` CR (`InsufficientQuota`) until capacity exists, and reject `minAvailable > cluster_capacity` via an admission webhook. |
| **4. `slurmctld` hang and healthy nodes flipping to `UNKNOWN` during `10k`–`50k` job burst** | `sbatch` and `sinfo` time out; `top` shows `slurmctld` at `100%` of one CPU core; compute nodes drop into `UNKNOWN` state. `slurmctld.log` warns of RPC queue saturation. | **Thundering Herd RPC Lock Contention:** A user loop submitted thousands of single jobs instead of a Job Array, starving `slurmd` ping RPCs (`SlurmdTimeout=120`). | Kill the submission loop, restart `slurmctld` from state save files, enforce `sbatch --array` (`MaxArraySize` raised above `1001`) via `job_submit.lua` / C plugin, and configure API Priority and Fairness (`APF`) on Kubernetes. |
| **5. `1,000` GPUs sitting idle behind a `1,024`-GPU queued job (Head-of-Line Blocking)** | Queue has dozens of pending `8`-GPU jobs and the cluster has `1,000` free GPUs, yet `0` new jobs start because the first job in the FIFO queue requires `1,024` GPUs (`24` GPUs short). | **Missing Backfill or Missing Wall-Clock `TimeLimits`:** Either backfill scheduling is disabled or queued jobs omitted a wall-time limit (`time_limit == NO_VAL`), preventing the scheduler from proving they will finish before the `1,024`-GPU job starts. | Enable backfill scheduling (`sched/backfill` or Volcano/KAI backfill) and reject GPU jobs that omit an explicit wall-clock `TimeLimit`. |

> **dcgm-exporter 4.9.0 version note.** dcgm-exporter 4.9.0 (2026-11-06) renamed many default metrics and changed some units. For example `DCGM_FI_DEV_GPU_UTIL` (percent) became `DCGM_FI_DEV_GPU_UTIL_RATIO` (0 to 1), and `DCGM_FI_DEV_FB_USED` (MiB) became `DCGM_FI_DEV_FB_USED_BYTES`. The metric names in this chapter are the 4.8.x names. On a 4.9.0 exporter use the [full mapping in 17.4](../part-17-operations/04-dcgm-exporter-and-interpreting-gpu-metrics.md#14-what-dcgm-exporter-490-renamed), and change thresholds together with the unit.

Find the row that matches the symptom you see. Its root cause column names the boundary involved, and its remediation column names the change that fixes it. If the cause sits in the scheduler, the fix is almost always a change to the scheduler profile or the gang rule, not a restart of the Pods.

## Hands-on lab

### Venue and scope

You can run this lab on your own machine with only the Python 3 standard library, so no cluster or cloud account is needed. Two scripts do the work: `code/part11/multi_node_and_gang_scheduling.py` and `code/part11/multi_node_and_gang_scheduling_lab.py`. Together they simulate the single-Pod node boundary and the partial-allocation rendezvous deadlock. They compare that deadlock with all-or-nothing gang scheduling. They also cover `MostAllocated` bin-packing node scoring, Scheduler and Descheduler alignment checks, head-of-line backfill scheduling and ReadWriteMany checkpoint storage sizing. The Kubernetes manifests in this chapter were not run on a live cluster. They are marked `(untested here)`.

### Step 1: Run the self-checking multi-node and gang scheduling lab (tested here)

From the repository root, run the lab script. Its checks print as they run, so you can read them from top to bottom.

```bash
python3 code/part11/multi_node_and_gang_scheduling_lab.py
```

The output below is the capture from this repository. Each line is one check. A PASS line means the check held. The summary line should read 25 passed and 0 failed.

Captured output from this repository:
```text
=== Chapter 11.7 Lab: Multi-Node Jobs, Pod Node Boundary & Gang Scheduling ===
  [PASS] Single Pod requesting 64 GPUs on 8-GPU nodes is unschedulable (a Pod cannot span nodes)
  [PASS] 64-GPU training job decomposes into 8 coordinated Pods x 8 GPUs/Pod
  [PASS] Without gang scheduling, 56 free GPUs place 7 of 8 Pods and deadlock at PyTorch rendezvous barrier
  [PASS] 7-of-8 partial allocation strands 56 GPUs idle ($140.0/hr at $20/hr per 8-GPU node)
  [PASS] With gang scheduling (minMember/minAvailable=8), 0 Pods are placed when only 56 GPUs are free (0 GPUs wasted)
  [PASS] With gang scheduling and 64 free GPUs, all 8 Pods start atomically and complete rendezvous
  [PASS] MostAllocated (GPU weight 5, CPU 1, Mem 1) scores 6/8-GPU node (67.86) above 2/8-GPU node (39.29)
  [PASS] HighNodeUtilization+MostAllocated and LowNodeUtilization+LeastAllocated are valid pairings
  [PASS] Enabling HighNodeUtilization and LowNodeUtilization simultaneously is rejected
  [PASS] Mismatched HighNodeUtilization+LeastAllocated or LowNodeUtilization+MostAllocated is rejected (eviction loop)
  [PASS] 1024-GPU head-of-line job on 1000 free GPUs waits for 24 more GPUs
  [PASS] Backfill admits 30-min (8-GPU) and 45-min (16-GPU) jobs that finish within the 45-min shadow window
  [PASS] Backfill blocks 90-min job (> 45-min window) and job missing TimeLimit (NO_VAL)
  [PASS] Storage sizing rule (2 * base + overhead) yields 100.0 GB for 8B LoRA and 500.0 GB for 70B fine-tuning
  [PASS] Kueue nominalQuota (10) + borrowingLimit (22) caps team at 32 GPUs; premium (16) + standard (32) = 48 GPUs
  [PASS] Ray NetworkPolicy isolates GCS port 6379, dashboard port 8265, and client server port 10001
  [PASS] Slurm dgx-h100-[001-128] node has 2 sockets x 56 cores x 2 threads = 224 CPUs and 128 x 8 = 1024 H100 GPUs
  [PASS] Slurm gres.conf maps 8 H100 GPUs across 4 core blocks of 28 physical cores (0-27, 28-55, 56-83, 84-111 = 112 cores)
  [PASS] Secondary RDMA network sets NCCL_IB_GID_INDEX=3 (RoCEv2), NCCL_NET_GDR_LEVEL=5, and NCCL_SOCKET_IFNAME=net1
  [PASS] PodGroup sets minMember=4 and scheduleTimeoutSeconds=300 (5 min), protected by PDB minAvailable=4
  [PASS] 50,000 jobs in 2s (25,000 jobs/s) requires Job Arrays (> default MaxArraySize 1001); 1000-pod gang on 500 nodes must be gated by Kueue
  [PASS] Without gang scheduling, two 8-node jobs on a 12-node (96-GPU) cluster split 6+6 nodes and deadlock all 96 GPUs
  [PASS] GPUDirect RDMA reduces latency by 40-60%; communication overhead >20-25% (>15% baseline) requires RDMA over TCP Ethernet
  [PASS] MPIJob with 2 Worker pods x 8 slotsPerWorker launches mpirun -np 16 all_reduce_perf
  [PASS] Kueue WorkloadPriorityClass production-priority sets value=10000 for preemption ordering

Summary: 25 passed, 0 failed out of 25 checks.
```

### Exercises

Work through the six exercises in order. Each one names the function to call, so you can test your reasoning against the code.

Start with the single-Pod boundary. Call `validate_pod_vs_multi_node_job()` from `code/part11/multi_node_and_gang_scheduling.py`. Explain why a single Pod asking for 64 GPUs on 8-GPU nodes returns `schedulable=False`. Then work out how many Pods you need when `requested_as_single_pod=False`. Also work out how many GPUs each Pod gets.

Next, measure the cost of the 7-of-8 deadlock. Run `simulate_partial_vs_gang_scheduling()` with 56 free GPUs. Use 8 Pods, each with 8 GPUs. Set the price to 20.0 USD per hour. Compare the placed Pods, the pending Pods, the wasted idle GPUs and the hourly dollar waste. Do that first with `gang_enabled=False`. Then repeat it with `gang_enabled=True`.

Score the two nodes from the input parameters below. Call `score_node_most_allocated()` with GPU weight 5, CPU weight 1 and memory weight 1. Record the exact score for each node. Then explain why Node 1 wins even though Node 2 has higher CPU and memory utilization.

Test the scheduler and Descheduler pairings next. Use `validate_scheduler_descheduler_alignment()` to check the combinations of `MostAllocated` and `LeastAllocated` against `HighNodeUtilization`, `LowNodeUtilization`, and both plugins together. Note which combinations are valid. Then note which ones cause eviction loops.

Next, check the backfill decision. The head job needs 1,024 GPUs. Only 1,000 are free. The missing 24 free up in 45 minutes. Call `evaluate_backfill_candidates()` with the parameters below. Work out which of the four queued jobs get backfilled. Then count how many idle GPUs remain.

Finally, check the storage math. Call `estimate_checkpoint_storage_gb()`. Confirm the total ReadWriteMany storage for the 8B LoRA job. Then confirm it for the 70B full fine-tuning job listed below.

The parameters below cover all six exercises.

```text
Exercise Input Parameters:
- Exercise 1: total_gpus=64, gpus_per_node=8.
- Exercise 2: cluster_free_gpus=56, job_pods=8, gpus_per_pod=8, node_cost_per_hour_usd=20.0.
- Exercise 3: Node 1 (6/8 GPUs, 32/64 CPUs, 256/512 GiB RAM) -> 67.86; Node 2 (2/8 GPUs, 48/64 CPUs, 384/512 GiB RAM) -> 39.29.
- Exercise 5: short-8gpu-a (8 GPUs, 30 min), long-8gpu-b (8 GPUs, 90 min), no-timelimit-c (8 GPUs, None), short-16gpu-d (16 GPUs, 45 min).
- Exercise 6: Llama 3.1 8B LoRA (16 GB base + 68 GB overhead = 100 GB); 70B fine-tuning (140 GB base + 220 GB overhead = 500 GB).
```

Compare your results against the captured output above, which is the baseline this repository produced. If your numbers differ, check the input values first.

## Checkpoint questions

The questions below let you test yourself before you move on. Each answer restates one point from this chapter in shorter form, so cover it and try the question first.

<details>
<summary>**1. Why can a single Kubernetes Pod never span multiple physical worker nodes?**</summary>

A Pod is the smallest unit that runs on one host. For example, a Pod that asks for 64 GPUs on 8-GPU nodes stays Pending, because no single node has enough. When kube-scheduler places it, the scheduler binds `spec.nodeName` to one Node. On that Node, all containers share one Linux network namespace, one IPC namespace for `/dev/shm`, and one kubelet lifecycle. Because of this, the `NodeResourcesFit` filter rejects any Pod whose GPU request is larger than the allocatable GPU count of a single node.
</details>

<details>
<summary>**2. What are the four steps of PyTorch's distributed rendezvous mechanism, and why does a 7-of-8 Pod placement deadlock?**</summary>

When you start a PyTorch distributed job, its workers connect to a rendezvous store, such as a TCP store or etcd. They go through four steps. They discover all peer workers. They agree on the participant set, so each gets a rank from 0 through `world_size - 1`. They synchronize at an atomic barrier. Once all workers arrive, they exchange peer connection details. If 7 of 8 Pods are scheduled and the 8th stays Pending, the 7 running Pods wait at the barrier indefinitely and hold 56 GPUs at 0% compute.
</details>

<details>
<summary>**3. How can two 8-node training jobs submitted concurrently to a 12-node cluster deadlock 100% of the cluster if gang scheduling is disabled?**</summary>

Consider two jobs when gang scheduling is off. kube-scheduler binds Pods from both jobs as capacity appears. Job A can end up with 6 nodes and 48 GPUs, while Job B gets the remaining 6 nodes and 48 GPUs. Both jobs then wait at their 8-node rendezvous barriers for 2 more nodes that never free up. All 96 GPUs across the 12 nodes stay locked in a permanent mutual deadlock.
</details>

<details>
<summary>**4. Why does Generative AI on Kubernetes Chapter 7 configure kube-scheduler with MostAllocated and weight 5 for GPUs instead of the default LeastAllocated strategy?**</summary>

The default `LeastAllocated` strategy spreads Pods across nodes, which leaves partial GPU allocations on every server. That fragmentation blocks full-node jobs and stops cluster autoscalers from terminating idle machines that cost $10 to $30 per hour. `MostAllocated` with a GPU weight of 5, against 1 for CPU and memory, packs GPU Pods onto nodes that are already in use. The remaining nodes stay completely empty, so they can host full-node training gangs or scale down cleanly.
</details>

<details>
<summary>**5. What happens if you enable the HighNodeUtilization plugin in the Kubernetes Descheduler while kube-scheduler is using the default LeastAllocated strategy?**</summary>

The cluster falls into an infinite eviction loop across its worker nodes. `HighNodeUtilization` evicts Pods from underutilized nodes to consolidate them. The `LeastAllocated` scheduler then places the recreated Pods right back onto those same underutilized nodes. `HighNodeUtilization` must always be paired with `MostAllocated`, `LowNodeUtilization` must be paired with `LeastAllocated`, and the two plugins must never be enabled together.
</details>

<details>
<summary>**6. How do you prevent the Kubernetes Descheduler from evicting a worker Pod belonging to an active gang-scheduled training job?**</summary>

You create a PodDisruptionBudget that targets the gang label, such as `scheduling.x-k8s.io/pod-group: llm-training-group`. Set `minAvailable` to 4, the total worker count. The Descheduler checks PodDisruptionBudgets before it evicts a Pod. It skips any Pod whose eviction would drop the running gang below its minimum required members.
</details>

<details>
<summary>**7. Compare the architectural layers of the four Kubernetes gang-scheduling solutions: Coscheduling plugin, Kueue, NVIDIA KAI Scheduler, and Volcano.**</summary>

The Coscheduling PodGroup plugin is a lightweight extension inside the default kube-scheduler. Kueue is a job-level admission controller and queue manager that sits above the scheduler. It suspends jobs as Workload resources until quota is available. NVIDIA KAI Scheduler and Volcano are full alternative batch schedulers. Both combine PodGroup gang scheduling, hierarchical queues and hardware topology optimization.
</details>

<details>
<summary>**8. What is KEP-4671 in upstream Kubernetes?**</summary>

KEP-4671 is the upstream Kubernetes Enhancement Proposal for a native core Workload API. It also proposes built-in all-or-nothing gang scheduling semantics in the Kubernetes scheduler. Multi-Pod AI and ML workloads could then express atomic group scheduling without third-party CRDs.
</details>

<details>
<summary>**9. In the Coscheduling PodGroup spec, what do minMember: 4 and scheduleTimeoutSeconds: 300 control?**</summary>

`minMember: 4` sets the minimum number of Pods with the group label, leader and workers included, that must be schedulable together before any Pod is bound. `scheduleTimeoutSeconds: 300` sets the 5-minute limit on how long kube-scheduler holds partial reservations while it waits for all 4 members. If the timer runs out first, the scheduler stops the cycle and releases the held resources.
</details>

<details>
<summary>**10. Why does LeaderWorkerSet exist alongside Kubeflow PyTorchJob, and what workload pattern does it target?**</summary>

PyTorchJob is built for run-to-completion distributed training. LeaderWorkerSet is built for multi-host sharded LLM inference. When a model such as a 175B+ parameter LLM is too large for one node, it must be sharded across hosts. LeaderWorkerSet manages a leader Pod and several worker Pods across nodes. They scale, restart and gang-schedule together as one atomic inference replica unit.
</details>

<details>
<summary>**11. How do Kueue's ResourceFlavor order, flavorFungibility, and WorkloadPriorityClass interact?**</summary>

The order of the ResourceFlavor list sets the hardware preference. Kueue tries the first flavor, such as 16 NVLink and InfiniBand GPUs, before it falls back to 32 standard Ethernet GPUs. If you set `whenCanBorrow: TryNextFlavor`, Kueue to check whether the next flavor has free nominal quota before it borrows quota in the first flavor. WorkloadPriorityClass with value 10000 decides which queued job is admitted first, and it allows preempting lower-priority jobs.
</details>

<details>
<summary>**12. What is Head-of-Line Blocking in a gang-scheduled cluster, and how does Backfill Scheduling resolve it?**</summary>

If a 1,024-GPU job sits at the head of the queue while 1,000 GPUs are free and waits 45 minutes for 24 more GPUs, strict FIFO blocks every smaller job behind it. Backfill scheduling works out the head job's shadow start time, at `T + 45` minutes. It then lets smaller queued jobs run at once on the 1,000 free GPUs, as long as their declared `TimeLimit` ends before the 45-minute window expires.
</details>

<details>
<summary>**13. Why does submitting a Volcano Job with minAvailable: 1000 on a 500-node cluster risk OOM-killing kube-apiserver and etcd, and how does Kueue prevent this?**</summary>

When 1,000 Pod objects are created directly in kube-apiserver for an impossible gang on 500 nodes, the controllers and scheduler keep retrying. They emit FailedScheduling events for all 1,000 Pods. That event churn bloats etcd watch caches until kube-apiserver runs out of memory. Kueue prevents this by keeping the job suspended, with `spec.suspend: true`, as a single Workload object until quota exists. Zero Pod objects are created in etcd while the job waits.
</details>

<details>
<summary>**14. What happens to Slurm and Kubernetes when a script submits 50,000 individual jobs in 2 seconds, and what is the architectural fix on each platform?**</summary>

In Slurm, 50,000 individual `sbatch` RPCs saturate `slurmctld` internal state locks on one CPU core. That lock contention makes `slurmd` heartbeat pings time out in the queue, given `SlurmdTimeout=120`, and flips healthy nodes to `UNKNOWN`. In Kubernetes, 50,000 Pod creations overwhelm etcd. On Slurm, the fix is enforcing Job Arrays, such as `sbatch --array=1-50000`, with `MaxArraySize` raised above 1001, via a `job_submit` plugin. On Kubernetes, the fix is API Priority and Fairness with Indexed Jobs or JobSets.
</details>

<details>
<summary>**15. What are the three core daemons and authentication service in Slurm's architecture, and why is slurmdbd separated from slurmctld?**</summary>

`slurmctld` is the central controller that manages cluster state and allocations. `slurmd` is the node daemon that launches tasks through `proctrack/cgroup`. `slurmdbd` is the database daemon that records accounting in MariaDB or MySQL. Separating `slurmdbd` from `slurmctld` stops SQL database latency from blocking the main scheduling loop. The `MUNGE` daemon provides cryptographic UID and GID credential authentication across all cluster nodes.
</details>

<details>
<summary>**16. How do SchedMD's Slinky project and Sunk bridge Slurm and Kubernetes, and why is running unpartitioned co-resident kubelet and slurmd daemons dangerous?**</summary>

Slinky provides a Kubernetes Operator for Slurm CRDs, a REST client for controllers, and a unified Prometheus exporter. Sunk exposes a Slurm cluster as a virtual Kubernetes node that turns Pods into `sbatch` jobs. If you run co-resident `kubelet` and `slurmd` daemons on the same nodes without static node partitioning or MIG hardware partitioning, both schedulers can double-book the same physical GPUs. That triggers immediate CUDA OOM crashes.
</details>

<details>
<summary>**17. What are the three collective communication operations described in Generative AI on Kubernetes Chapter 7, and when is standard Ethernet sufficient versus InfiniBand or RoCE with GPUDirect RDMA?**</summary>

AllReduce sums or averages gradients across all workers in data parallelism. AllGather concatenates tensor shards across workers in tensor parallelism and FSDP. Broadcast sends identical weights from rank 0 to all workers. Standard 10 to 100 Gbps Ethernet suffices for 2 to 8 data-parallel nodes when communication takes less than 15% of step time. Once communication passes 20% to 25% of step time, the job needs 200 to 400 Gbps InfiniBand, or 100 to 400 Gbps RoCEv2 with GPUDirect RDMA. That cuts latency by 40% to 60%.
</details>

<details>
<summary>**18. In Generative AI on Kubernetes Example 7-11, what do the five NCCL environment variables and the IPC_LOCK capability do on a Multus secondary RDMA network?**</summary>

If you set `NCCL_DEBUG=INFO`, it logs the detected network interfaces and ring initialization. `NCCL_IB_HCA="mlx5_0,mlx5_1"` selects the ConnectX RDMA adapters. `NCCL_IB_GID_INDEX="3"` selects RoCEv2 Global Identifier index 3. `NCCL_NET_GDR_LEVEL="5"` enables full GPUDirect RDMA across PCIe and host bridges. `NCCL_SOCKET_IFNAME="net1"` binds bootstrap traffic to the Multus secondary interface. The `IPC_LOCK` Linux capability lets the container pin memory pages in RAM for RDMA registration.
</details>

<details>
<summary>**19. What is the rule-of-thumb formula for sizing shared ReadWriteMany checkpoint storage, and what are the sizes for Llama 3.1 8B LoRA versus 70B full fine-tuning?**</summary>

The sizing formula is `2 * base_model_size + checkpoint_overhead`. It covers base weights, periodic intermediate checkpoints, and final output artifacts. A Llama 3.1 8B LoRA fine-tuning job needs roughly 100 GB. Full fine-tuning of a 70B model needs 500 GB or more on ReadWriteMany storage, such as CephFS, NFS, EFS, Filestore, WEKA or Lustre.
</details>

<details>
<summary>**20. Why must Ray clusters and PyTorch distributed jobs be wrapped in default-deny Kubernetes NetworkPolicies, and which three TCP ports does a Ray head node use internally?**</summary>

You should know that both Ray and PyTorch Distributed are designed for trusted internal networks, and neither has built-in authentication or encryption. Both also use `cloudpickle` deserialization, which lets any network client run arbitrary Python code. A default-deny NetworkPolicy isolates each job to its own Pods. It limits Ray head node ingress to authorized internal Pods on three TCP ports: 6379 for Ray GCS, 8265 for the Ray dashboard, and 10001 for the Ray client server.
</details>

## Sources and review notes

### Primary sources read in full for this chapter
```text
Primary Sources and Technical Details Integrated:
- volume-06/04-distributed-orchestration-masterclass.md:
  Slurm slurmctld/slurmd/slurmdbd/MUNGE architecture; slurm.conf for dgx-h100-[001-128] with CPUs=224 Sockets=2 CoresPerSocket=56 ThreadsPerCore=2 RealMemory=2000000 Gres=gpu:h100:8; MessageTimeout=30, SlurmdTimeout=120, MaxJobCount=500000, MinJobAge=300; gres.conf COREs=0-27..84-111; srun --mpi=pmix -n 1024; Microservices vs Batch table; Volcano minAvailable: 8 RestartJob; Kueue; Kubeflow MPIJob mpirun -np 16 all_reduce_perf -b 8 -e 128M -f 2; Sunk/Virtual Kubelet & co-resident daemon risks; 1024-GPU vs 1000-GPU Head-of-Line blocking & Backfill; 50,000-job thundering herd & MaxArraySize=1001; 1,000-Pod Volcano etcd OOM on 500 nodes; 10,000-GPU Checkpoint Storm & burst buffers; C job_submit NO_VAL / min_nodes > 16 super_train & SPANK plugins; PyTorchJob headless service discovery.
- Roland Huß et al., Generative AI on Kubernetes (O'Reilly, 2026), Chapter 3 and Chapter 7 (Job Scheduling Optimization):
  $10-$30/hour GPU node cost; Example 7-1 binpack-scheduler MostAllocated with nvidia.com/gpu weight: 5 and cpu/memory weight: 1; Table 7-1 Descheduler HighNodeUtilization vs LowNodeUtilization eviction-loop warning; Example 7-2 PodDisruptionBudget minAvailable: 4; 7-of-8 PyTorch rendezvous barrier deadlock; Table 7-2 & Table 7-3 gang/topology schedulers; KEP-4671; Example 7-3 PodGroup minMember: 4 scheduleTimeoutSeconds: 300; Examples 7-4 to 7-9 Kueue ResourceFlavor 16 + 32 nominalQuota, nominalQuota: 10, borrowingLimit: 22, WorkloadPriorityClass 10000; KAI Scheduler gpuQuota: 8; LeaderWorkerSet LWS; Table 7-5 network technologies 40%-60% GPUDirect RDMA latency reduction, <15% vs 20%-25% Ethernet communication threshold; Examples 7-10 to 7-12 Multus IPoIB 10.0.0.0/24 whereabouts, NCCL_IB_HCA="mlx5_0,mlx5_1", NCCL_IB_GID_INDEX="3", NCCL_NET_GDR_LEVEL="5", NCCL_SOCKET_IFNAME="net1", rdma/hca: 2, IPC_LOCK, MTU 4,096; SchedMD Slinky; Table 7-6 storage & 2 * base_model_size + checkpoint_overhead 100 GB / 500 GB; Example 7-13 Ray NetworkPolicy ports 6379, 8265, 10001.
- Kubernetes for Generative AI Solutions (Packt, 2025), Chapter 10:
  GPU scheduling and cluster fragmentation.
- Chris Fregly, AI Systems Performance Engineering (O'Reilly, 2025), Chapter 3:
  Slicing a GPU with MIG single-node Pod constraint and Job Scheduling with Kubernetes and SLURM (Slinky).
```

### Related source files mapped in MIGRATION_MAP.md
- `volume-06/04-distributed-orchestration-masterclass.md` is the primary mapped source for this chapter, and all of its sections, tables, configurations, and troubleshooting scenarios are integrated above.

### Run here
- `python3 code/part11/multi_node_and_gang_scheduling_lab.py` passes all 25 self-checking assertions.

### Explicitly labelled inferences
- The hourly dollar waste of $140.0 per hour for 7 idle 8-GPU nodes at the $20 per hour midpoint, the two-job 96-GPU mutual deadlock example, and the MostAllocated node scores of 67.86 versus 39.29 are deterministic arithmetic evaluations computed in `code/part11/multi_node_and_gang_scheduling.py`.

### Not verified on live hardware
- All `kubectl`, `sbatch`, `srun`, `mpirun`, and `KubeSchedulerConfiguration` snippets targeting multi-node clusters (`Pod.spec.nodeName`, `MASTER_ADDR:MASTER_PORT` on `rank-0`, `eth0` vs `ib-network` `NET/IB/GDRDMA` across `PHB` PCIe paths, `scheduler_strategy` with `gpu_weight=5`, `cpu_weight=1`, `mem_weight=1`, `enabled_descheduler_plugins`, `MayStopSearch`, across Sections `1.2`, `1.4`, `2.1`, `2.2`, `2.4`, `3.2`, `4.1`, `4.2`, `5.1`, `5.2`, and `6.1`) are marked `(untested here)`.

### Not in the corpus
- Finalized GA YAML schema for KEP-4671, which remains in the proposal stage as of early 2026.

### Corrections to the author's notes
- The YAML manifests and commands are marked untested and were not applied to a cluster. Custom resource API versions such as `kueue.x-k8s.io/v1beta1` and `resource.k8s.io/v1` change between releases, so check them against the version you install. Console outputs quoted from the Volume notes are illustrative unless the chapter says otherwise.
- Earlier author note: required; all Kubernetes and Slurm configurations match `volume-06/04-distributed-orchestration-masterclass.md` and *Generative AI on Kubernetes* Chapter 7 verbatim.
- Manifest checked against upstream CRDs on 2026-11-11 (versions: Kueue v0.20.5, API kueue.x-k8s.io/v1beta2).
