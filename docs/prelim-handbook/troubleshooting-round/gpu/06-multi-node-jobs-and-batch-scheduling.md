---
id: "tr-gpu-06"
title: "Multi-node jobs and batch scheduling"
sidebar_label: "6. Multi-node jobs and batch scheduling"
sidebar_position: 6
description: "Why one pod cannot span nodes, gang scheduling with PodGroup, Kueue, Volcano and KAI, bin packing, the Descheduler, Kubeflow PyTorchJob, Trainer and JobSet, LeaderWorkerSet and the MPI operator, with console troubleshooting cases."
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

#### Why a Kubernetes pod is strictly bound to one node

A pod is a sandbox that runs on one node. One kubelet, which is the agent on that node, creates and manages the pod. Two facts follow from this.

First, when kube-scheduler binds a pod, it writes one node name into the field `spec.nodeName`. Only the kubelet on that node starts the pod. Second, all containers in one pod share one Linux network namespace. A network namespace is a private set of network interfaces and routes. They also share one IPC namespace, which holds the shared memory that processes use to talk on one machine. Each physical server has its own kernel, its own network stack and its own shared memory. Those cannot merge across two machines.

The scheduler applies the same rule when it picks a node. In the filter step, the scheduler checks each candidate node and removes the ones that cannot run the pod. The NodeResourcesFit plugin asks whether one single node has enough allocatable GPUs for the pod. Allocatable means the amount a node offers to pods, after the system keeps its own share. MIG, or Multi-Instance GPU, is the NVIDIA feature that splits one physical GPU into isolated slices. A pod that asks for two MIG slices needs one node that has both slices free at the same time. Two nodes that each hold one free slice are not enough.

The block below shows three requests that run into the single-node rule.

```text
Single-Node Pod Resource Boundary Examples:
- Full-GPU request: Pod requesting nvidia.com/gpu: 64 on 8-GPU nodes -> Pending (Insufficient nvidia.com/gpu).
- Multi-slice MIG request: Pod requesting nvidia.com/mig-2g.45gb: "2" (~76 SMs) when two nodes each have 1 free slice -> Pending.
- Multi-node decomposition: 64-GPU training job or 175B-parameter inference server -> 8 coordinated Pods (1 Pod x 8 GPUs per node).
```

The block below lists the failure modes and the scales at which they appear. Read each line as a symptom, the size of job that triggers it, and the cost it causes.

```text
Multi-Node Scheduling Failure Modes and Scales:
- Single-Pod node limit: 8 or 16 GPUs per baseboard (a 64-GPU or 1,024-GPU job or 175B+ LLM on two 8-GPU 80 GB A100 nodes cannot fit in 1 Pod).
- 7-of-8 partial placement deadlock: 8-Pod (64-GPU) job on 56 free GPUs (7 nodes) places Pods 0..6 and leaves Pod 7 Pending.
- Deadlock cost: 56 GPUs sit at 0% compute utilization, burning $140/hour at $20/hour per 8-GPU node ($10-$30/hour typical range).
- Two-job mutual deadlock: Two 8-Pod (64-GPU) jobs on a 12-node (96-GPU) cluster split 6 + 6 nodes (48 + 48 GPUs), deadlocking 100% of the cluster.
- Head-of-line blocking: 1,024-GPU (128-node) head job waiting 45 minutes for 24 GPUs holds 1,000 free GPUs idle (750 GPU-hours wasted).
- Thundering herd & impossible gang: 50,000 jobs in 2 seconds (25,000 jobs/s) or minAvailable: 1000 on a 500-node cluster OOM-kills etcd/kube-apiserver.
```

Once one training run becomes several pods, three failure modes appear. The first is partial-allocation rendezvous deadlock. A rendezvous is the meeting point where every worker must check in before training starts. Standard per-pod scheduling can place only some of the pods a job needs, and the job then deadlocks at that meeting point. The second is head-of-line blocking. The head of a queue is the first job waiting in line. Strict all-or-nothing gang scheduling can let that head job block everything behind it, unless the queue supports backfill. Backfill, covered later in this part, lets short jobs run in the gap. The third is control-plane overload. Unthrottled bursts of job submissions and oversized gang requests can exhaust etcd memory and stall the control plane. etcd is the database that stores the cluster state, and the control plane is the set of components that manage it.

The rest of this part follows one thread. It starts with why a pod is bounded to one node, and how PyTorch rendezvous barriers tie a multi-pod job together. Then it shows how gang scheduling removes partial-allocation deadlocks. It finishes with bin packing, the Descheduler, backfill queues, Slurm, storage and network rules. If a job needs more GPUs than one server holds, plan it as a group of pods from the start.

The rule for any job is simple. If the job needs more GPUs than one physical server holds, it must run as several pods across the network. Before you write a manifest, ask two questions. How many GPUs does one server hold? How many does the job need? If the second number is bigger, you have a multi-pod job. Each worker pod usually takes all 8 GPUs on its node. The workers talk to each other over a fast network. The common choices are InfiniBand, which is a high-speed network fabric used in GPU clusters, and RoCE, which is RDMA over Ethernet hardware. RDMA, or Remote Direct Memory Access, lets one machine read or write another machine's memory without going through the operating system on either side.

#### The change in thinking: microservices versus distributed AI batch jobs

Kubernetes was first built for stateless web services. A stateless service keeps no memory of past requests. Its replicas are independent and interchangeable, so losing one replica costs only its share of the traffic. Distributed AI training works differently. It behaves more like a tightly coupled supercomputer job. Every worker must run at the same time, or the whole job stalls.

The table compares the two styles one dimension at a time. The pod coupling row matters most for this part.

| Dimension | Traditional microservices (default Kubernetes) | Distributed AI training and multi-node inference |
|---|---|---|
| Pod lifecycle | Long-running servers. A failed pod restarts in place. | Run-to-completion batch jobs or sharded model groups. The exit code and a coordinated checkpoint decide what happens next. A checkpoint is a saved snapshot of the model and optimizer state. |
| Pod coupling and scheduling | Each pod is scheduled alone. 3 of 4 web replicas can still serve 75% of traffic. | Gang scheduling, which is all or nothing. 7 of 8 training pods serve 0% of traffic and deadlock at the rendezvous. |
| When capacity is full | Pods wait as pending objects in etcd. | The whole job waits in a queue, such as Kueue or Slurm, until the full quota and topology are free. |
| Preemption model | Eviction under node pressure, such as low disk or memory. | Priority, borrowing between teams, and fair-share preemption, with a grace period for a checkpoint. |
| Network traffic | Mostly north-south traffic, which enters the cluster from outside, and light east-west calls between services. | Heavy east-west bursts. East-west means traffic between servers inside the cluster. Collectives such as AllReduce, AllGather and ReduceScatter need 200 to 400 Gbps InfiniBand or RoCE with GPUDirect RDMA. GPUDirect RDMA lets the network card read and write GPU memory directly. This cuts latency by about 40% to 60%. |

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

### 2. Gang scheduling, bin packing and the Descheduler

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

#### Bin packing versus default spreading

Imagine many small jobs that each take one GPU. If the scheduler gives each job its own server, the cluster looks full while most GPUs sit idle. Bin packing means filling the fuller nodes first, so empty nodes stay empty. Fragmentation is the opposite problem. Free GPUs are scattered in small pieces that large jobs cannot use.

By default, the NodeResourcesFit plugin uses the LeastAllocated strategy. That strategy spreads pods across as many nodes as it can. Spreading has a cost when each node costs $10 to $30 per hour. One-GPU and two-GPU jobs spread over 8-GPU servers keep every node partly busy. Then 4-GPU and 8-GPU jobs cannot find a free node. The Cluster Autoscaler, which adds and removes cloud machines, cannot remove any node, because none of them is empty.

The fix is a binpack-scheduler profile. A profile is a named scheduler setup. A pod that asks for this scheduler name gets this scoring. The profile uses MostAllocated, with weight 5 on `nvidia.com/gpu` and weight 1 on CPU and memory.

```text
MostAllocated Bin-Packing Node Score Formula (Weights: GPU = 5, CPU = 1, Memory = 1):
- Node 1 (6/8 GPUs = 75%, 32/64 CPUs = 50%, 256/512 GiB = 50%): (75*5 + 50*1 + 50*1) / 7 = 67.86 (Selected)
- Node 2 (2/8 GPUs = 25%, 48/64 CPUs = 75%, 384/512 GiB = 75%): (25*5 + 75*1 + 75*1) / 7 = 39.29
```

Each term is a utilization percentage times its weight. The sum is divided by the total weight, which is 7. Node 1 wins at 67.86, and Node 2 scores 39.29. Node 2 has higher CPU and memory use, but the GPU term carries weight 5. So Node 1's 75% GPU use counts for more. The packing choice comes from the weights you pick.

#### Dynamic rebalancing with the Kubernetes Descheduler

Picture a cluster on a Friday afternoon. Some jobs finished early, and others are still running. The first placement was tidy, but the gaps are now scattered. Short jobs finish at different times and leave holes across the cluster. This is sometimes called Swiss cheese fragmentation. The total number of free GPUs may be large, but the free GPUs are in the wrong places for a big job.

The Kubernetes Descheduler fixes this by running on a schedule, as a CronJob. It evicts pods that sit in poor places, so kube-scheduler can pack them again. Eviction deletes the pod, and its controller creates a new one for the scheduler to place. Without strict guardrails, the Descheduler can break active training gangs or start an endless eviction loop. Enforce two rules whenever it runs on GPU nodes.

The first rule is to protect every running gang with a PodDisruptionBudget. A PodDisruptionBudget, or PDB, is a Kubernetes object that sets how many pods of a set must keep running during voluntary evictions. Evicting one worker from a running 4-node training job breaks the rendezvous. It also forces a checkpoint-and-resume cycle, which is slow and costly. A PDB with `minAvailable: 4`, matching the label `scheduling.x-k8s.io/pod-group: llm-training-group`, stops the Descheduler from evicting any worker in that gang.

The second rule is to match the Descheduler plugin to the scheduler's scoring strategy. The HighNodeUtilization plugin evicts pods from underused nodes, so a MostAllocated scheduler can pack them onto fuller nodes. But if you pair HighNodeUtilization with the default LeastAllocated scheduler, you get an infinite eviction loop. LeastAllocated places the evicted pods right back on the lightly loaded nodes. The two tools undo each other. It is like one person emptying a room of chairs while another puts them back in the same places.

Each plugin has one matching strategy, and enabling both plugins at once is never valid. The table lists the pairs.

| Descheduler plugin | Required kube-scheduler strategy | What happens when they do not match |
|---|---|---|
| HighNodeUtilization | MostAllocated (bin packing) | Infinite eviction loop if paired with LeastAllocated |
| LowNodeUtilization | LeastAllocated (spreading) | Infinite eviction loop if paired with MostAllocated |
| Both plugins enabled together | Invalid in all cases | Immediate contradictory eviction churn |

### 3. Advanced: backfill, thundering herds, Slurm, storage and security

#### Head-of-line blocking and backfill scheduling

Picture the front of a queue on a busy cluster. A 1,024-GPU job is first in line, and the cluster has 1,000 free GPUs. The job is 24 GPUs short, and running jobs will release those 24 in 45 minutes. A naive first-in-first-out queue serves jobs strictly in arrival order. It holds every job behind the head job until the head job starts. Strict gang scheduling creates that traffic jam. The 1,000 free GPUs sit idle for 45 minutes, which is 750 GPU-hours of waste. A GPU-hour is one GPU running for one hour. Short 8-GPU and 16-GPU jobs wait behind the head job the whole time.

Backfill scheduling fixes this without delaying the head job. Backfill means letting smaller jobs slip into a gap, as long as they finish before the gap closes. Slurm (`SchedulerType=sched/backfill`), Volcano and KAI all use it. The scheduler works out the shadow start time of the head job. That is the moment the head job could start if nothing else changed. If the current time is T, the shadow start time is T + 45 minutes. The scheduler then scans the queue behind the head job. A smaller job may run now if its declared `TimeLimit` finishes within the 45 minutes. Declared means the user states the maximum runtime when submitting the job.

As you read the scenario below, ask one question for each candidate. Will it finish before the shadow start time?

```text
Backfill Scheduling Scenario (Head Job: 1,024 GPUs; Free: 1,000 GPUs; Missing 24 GPUs free in 45 min):
- Candidate short-8gpu-a (8 GPUs, TimeLimit = 30 min <= 45 min): ADMITTED via backfill.
- Candidate short-16gpu-d (16 GPUs, TimeLimit = 45 min <= 45 min): ADMITTED via backfill (976 free GPUs remain).
- Candidate long-8gpu-b (8 GPUs, TimeLimit = 90 min > 45 min): BLOCKED (would delay the 1,024-GPU head job).
- Candidate no-timelimit-c (8 GPUs, TimeLimit = None / NO_VAL): BLOCKED (cannot prove completion before T + 45 min).
```

Two candidates are admitted, and two are blocked. A job that ends before the head job can start leaves the head job's GPUs alone. A job that runs past that moment would hold GPUs the head job needs. The 30-minute and 45-minute jobs finish inside the window, so they pass. The 90-minute job runs past it, so it fails.

Backfill math does not work when users leave out runtimes. If a job has no maximum wall time, meaning `time_limit == NO_VAL`, the scheduler cannot prove it will finish before the head job starts. Wall time is the elapsed clock time a job takes, as opposed to the CPU or GPU time it uses. For that reason, production AI platforms enforce mandatory wall-clock time limits. They do this with Kubernetes admission webhooks, or with Slurm `job_submit` plugins that return `ESLURM_INVALID_TIME_LIMIT`. Making the limit mandatory at submission time gives the scheduler the proof it needs.

#### Control-plane thundering herds and impossible gangs

Imagine a researcher who writes a loop to submit hyperparameter sweeps, and the loop runs without a pause. A sweep tries many settings for the same model, and each setting becomes its own job. At AI factory scale, a careless submission script like this can take down a control plane. An AI factory here means a large GPU cluster run as a production service.

The first pattern starts with a user loop that submits 50,000 individual sweep jobs in 2 seconds. In Kubernetes, creating 50,000 pod objects overwhelms the etcd Raft consensus and the kube-apiserver memory. Raft is the agreement protocol that etcd uses to keep its copies in step. kube-apiserver is the front door of the Kubernetes control plane. In Slurm, 50,000 `sbatch` requests saturate the `slurmctld` state locks on one CPU core. `sbatch` is the Slurm job submission command, and each call is one request to the controller. The flood then makes the `slurmd` pings time out, and healthy nodes flip to UNKNOWN. The slurmd daemon runs on each compute node and sends regular pings, so the controller knows the node is alive.

Platform teams guard against thundering-herd lockups on each platform. A thundering herd is a sudden burst of requests that arrives at once. On Kubernetes, they use API Priority and Fairness, together with JobSet or Indexed Job completions. API Priority and Fairness sorts incoming API requests into queues by priority, so one noisy client cannot starve the rest. In Slurm, administrators require job arrays, such as `sbatch --array=1-50000`. A job array submits many similar tasks under one submission, which is far cheaper for the controller than 50,000 separate jobs. Teams also raise `MaxArraySize` above its default of 1001 in `slurm.conf`, along with `MaxJobCount=500000` and `MinJobAge=300`. `slurm.conf` is the main Slurm configuration file. A `job_submit.lua` or C `job_submit` plugin can reject rapid single-job loops automatically. A plugin here is a small hook that runs on each submission and can refuse it.

The second pattern is an impossible gang. Suppose a user submits a Volcano Job with `minAvailable: 1000` to a cluster that has only 500 physical nodes. A gang that needs more nodes than exist can never start. If all 1,000 pods are created directly in kube-apiserver, the gang condition can never be met. The 1,000 pending pods then churn through scheduler retries and events, until etcd and kube-apiserver run out of memory. Each retry and each event adds more objects for etcd to hold and watch.

The fix is to keep impossible gangs out of etcd in the first place. Gate all batch job creation with Kueue, using the label `kueue.x-k8s.io/queue-name`. Think of Kueue as a waiting room in front of the cluster. The job waits there as one lightweight object, and nothing reaches the scheduler until room is free. Kueue keeps the job suspended as a single Workload object, marked `reason: InsufficientQuota`. No pod is created in etcd until quota is available. Admission webhooks can also reject a job whose minimum node count is larger than the target partition or the cluster can hold. An admission webhook is a check that runs before an object is saved, and it can refuse the object. A partition is a named group of nodes in Slurm.

#### Slurm and Kubernetes together

Imagine a supercomputing center that has run Slurm for years and now wants its AI teams on Kubernetes too. Many centers face this choice, and the common answer is to run both. Slurm uses four lightweight components. The `slurmctld` central controller decides which job runs where. The `slurmd` compute node daemon starts the work on each machine. The `slurmdbd` accounting daemon keeps the usage records. The MUNGE authentication service proves who sent each request. Separating `slurmdbd` from `slurmctld` means that slow database writes, in MariaDB or MySQL, never block the main scheduling loop.

The block below is a reference configuration for a 128-node DGX H100 cluster. DGX H100 is NVIDIA's eight-GPU server built on H100 GPUs. Read the block in three parts. The node line describes the hardware, the scheduler line describes how Slurm places and tracks work, and the launch line describes how a job starts.

```text
Reference 128-Node DGX H100 Slurm & MPI Configuration (from the source notes):
- Node spec: NodeName=dgx-h100-[001-128] CPUs=224 Sockets=2 CoresPerSocket=56 ThreadsPerCore=2 RealMemory=2000000 Gres=gpu:h100:8 (1,024 H100 GPUs).
- Scheduler & tracking: SelectType=select/cons_tres, TopologyPlugin=topology/tree, ProctrackType=proctrack/cgroup, MessageTimeout=30, SlurmdTimeout=120.
- NUMA GRES mapping (gres.conf): AutoDetect=nvml or explicit physical core ranges COREs=0-27, 28-55, 56-83, 84-111 across 112 physical cores.
- Job launch: srun --mpi=pmix -n 1024 ./train_script or Kubeflow MPIJob (2 Worker pods x 8 slotsPerWorker) running mpirun -np 16 all_reduce_perf -b 8 -e 128M -f 2.
```

The node line shows the GPU count. 128 nodes with 8 H100 GPUs each make 1,024 GPUs. The launch line shows the same cluster from the job side. A single `srun` can start 1,024 ranks. The Kubeflow MPIJob form starts 16 ranks on two Workers.

SchedMD, the company that develops Slurm, provides Slinky to bridge Slurm and Kubernetes. Slinky includes a Kubernetes Slurm operator, a REST client and a Prometheus exporter. The REST client lets other tools call the Slurm REST API, and the exporter publishes metrics for Prometheus to collect. Another pattern is Sunk, which exposes a Slurm cluster as a virtual Kubernetes node. A virtual kubelet makes an outside system look like one more node to the Kubernetes scheduler. Sunk turns Kubernetes Jobs into `sbatch` submissions.

Never run unpartitioned, co-resident kubelet and slurmd daemons that both claim the same 8 GPUs on one host. Partitioning means dividing the node so that each scheduler owns a fixed set of devices. Without static node partitioning, MIG slices, and separate slurmstepd and kubepods cgroups, both schedulers can double-book GPUs. The result is immediate CUDA out-of-memory crashes. A cgroup is the Linux mechanism that groups processes and limits their resources.

#### Network thresholds and the secondary RDMA network

Picture a job that trains well on a few nodes and slows badly as the team adds more. The GPUs look busy on the dashboard, but a large share of each step goes to waiting on the network. East-West traffic is the traffic between servers inside the cluster. It is different from North-South traffic that enters from outside. A step is one pass of forward and backward computation plus the weight update.

For distributed training, standard 10 to 100 Gbps TCP/IP Ethernet is enough for 2 to 8 data-parallel nodes, as long as communication stays below 15% of step time. Gbps means gigabits per second. TCP/IP is the standard network protocol suite. Once communication passes 20% to 25% of step time, the cluster needs 200 to 400 Gbps InfiniBand with an MTU of 4,096, or RoCEv2 with GPUDirect RDMA. MTU is the largest packet size a link carries. GPUDirect RDMA lets the network card read and write GPU memory directly.

The block below comes from the book *Generative AI on Kubernetes*, Chapter 7. It lists the secondary network, NCCL and storage settings. A secondary network is an extra network interface added to a pod, next to the normal cluster network. NCCL is the NVIDIA Collective Communications Library that carries collective operations between GPUs. Read the settings as a set. The network line sets up the fast path, the NCCL lines tell the library which adapters to use, and the storage lines size the shared disk.

```text
Multus Secondary RDMA Pod Environment & Storage Sizing Parameters (from the book, Chapter 7):
- Secondary network: Multus IPoIB / RoCEv2 subnet 10.0.0.0/24 via whereabouts IPAM; Pod requests rdma/hca: 2 and Linux capability IPC_LOCK.
- GPUDirect RDMA: Reduces collective latency by 40% to 60% over RoCEv2 (100-400 Gbps) and InfiniBand (200-400 Gbps).
- NCCL environment: NCCL_DEBUG=INFO, NCCL_IB_HCA="mlx5_0,mlx5_1", NCCL_IB_GID_INDEX="3" (RoCEv2), NCCL_NET_GDR_LEVEL="5", NCCL_SOCKET_IFNAME="net1".
- RWX storage formula: Storage Required = 2 * base_model_size + checkpoint_overhead.
- Llama 3.1 8B LoRA: 2 * 16 GB base weights + 68 GB checkpoint history = 100 GB on RWX storage.
- 70B full fine-tuning: 2 * 140 GB base weights + 220 GB+ optimizer/checkpoint overhead = 500 GB+ on RWX storage.
- Ray head node NetworkPolicy TCP ports: 6379 (Ray GCS), 8265 (Ray dashboard via oauth2-proxy), 10001 (Ray client server).
```

#### Checkpoint storms and shared storage

Storage is the next bottleneck. Think of the moment when every worker in a large job saves a checkpoint at once. The writes arrive together, and the shared disk has to absorb them. If the disk cannot keep up, every GPU in the job waits. When a 10,000-GPU gang job writes a checkpoint at the same moment, storage stalls can block every GPU in the cluster.

Production platforms therefore combine object storage for datasets with a local fast layer for write spikes. S3 and GCS are cloud object stores, and MinIO is an open-source object store that you can run yourself. Object storage holds datasets well, but it is not built for sudden write bursts. NVMe is a fast flash interface for local drives. A burst buffer is a fast layer that absorbs a sudden write before it trickles to slower storage. CSI, the Container Storage Interface, is how Kubernetes attaches storage volumes to pods. Shared filesystems with ReadWriteMany access, shortened to RWX, let a resumed pod on any node read the latest checkpoint. ReadWriteMany means many pods on different nodes can mount the same volume at once. Examples named in the source are CephFS, Lustre, WEKA, VAST, EFS and Filestore.

#### Security boundaries for multi-node jobs

PyTorch Distributed and Ray use cloudpickle serialization without built-in authentication. Serialization turns objects into bytes so they can travel over a network. cloudpickle can ship functions as well as data. Anyone who can reach the port can therefore send code for the cluster to run, so the network must be the first line of defense.

Wrap every job in a default-deny ingress NetworkPolicy. A NetworkPolicy is a Kubernetes rule that controls which pods may talk to which. Default-deny means nothing gets in unless a rule allows it. Allow only traffic between pods of the same job. Then restrict the Ray head node ports, 6379, 8265 and 10001, to authorized internal pods. Ray is the distributed Python framework that these ports belong to.

### Commands and configurations that matter

The manifests in this part were not run on a live cluster. Treat them as templates. Each one is marked `(untested here)` in its first comment line. Check the `apiVersion` values and resource names against your own cluster before you apply anything.

#### 1. Configuring kube-scheduler for GPU bin packing

This profile tells kube-scheduler to pack GPU pods onto fuller nodes. The profile name is what a pod asks for in its `schedulerName` field. The scoring strategy is MostAllocated, and the weights sit under each resource.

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

#### 2. Defining a Coscheduling PodGroup and protecting it with a PodDisruptionBudget

The PodGroup holds the gang size and the wait timeout. The PDB keeps the Descheduler from pulling workers out of a running group. The pod at the bottom carries the group label, so the scheduler knows it belongs to the gang.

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

#### 3. Volcano gang job

The Volcano job asks for eight workers, each with 8 GPUs. Read the `minAvailable` line first. It is the floor of the gang, the smallest number of pods that must be placeable together. With `minAvailable: 8`, the job does not start unless all eight fit.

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

The resource name `nvidia.com/gpu` must match the device plugin that your cluster runs.

### How it fails

When a multi-node job misbehaves, start with what you can see. Each row pairs a symptom with the evidence, the boundary where the cause lives, and the fix. Find the row that matches your screen, and start there.

| # | Failure mode | Symptom and evidence | Root cause | Fix |
|---|---|---|---|---|
| 1 | 7-of-8 partial allocation, rendezvous deadlock (56 GPUs at 0%) | An 8-pod job shows 7 pods Running (56 GPUs) and 1 pod Pending with `Insufficient nvidia.com/gpu`. GPU utilization is 0% on all 56 GPUs. Rank 0 logs say it waits for 1 more peer in the c10d TCP store. | The default scheduler placed 7 pods alone. The rendezvous barrier waits for all 8 ranks. | Turn on gang scheduling, with a PodGroup `minMember: 8`, Kueue, Volcano `minAvailable: 8`, or kai-scheduler. Then no pod binds until all 64 GPUs are free. |
| 2 | Descheduler infinite eviction loop | The eviction counter keeps rising on every CronJob run. Training jobs restart from checkpoints again and again, and node consolidation never improves. | HighNodeUtilization runs while the scheduler uses LeastAllocated. Or both descheduler plugins are on. | Pair HighNodeUtilization only with MostAllocated. Never enable HighNodeUtilization and LowNodeUtilization together. Protect running gangs with a PDB such as `minAvailable: 4`. |
| 3 | kube-apiserver or etcd out of memory after a 1,000-pod gang | kube-apiserver restarts again and again, and kubectl times out. Control-plane nodes show MemoryPressure, and the etcd database size jumps. The cause is a Volcano job with `minAvailable: 1000` on a 500-node cluster. | 1,000 pods that can never run were created directly in the API server. Their retries and events filled etcd. | Delete the job. Put Kueue in front of batch work, so the job stays suspended as one Workload object with reason InsufficientQuota. Reject any job whose `minAvailable` is larger than the cluster can hold, with an admission webhook. |
| 4 | Slurm controller hang, and healthy nodes show UNKNOWN during a 10,000 to 50,000 job burst | `sbatch` and `sinfo` time out. `top` shows the slurmctld process at 100% of one CPU core. Compute nodes drop to UNKNOWN. The controller log warns of a full RPC queue. | A user loop submitted thousands of single jobs instead of one job array. The flood starved the slurmd ping RPCs. | Stop the submission loop. Restart slurmctld from its state files. Require `sbatch --array`, with `MaxArraySize` raised above 1001, through a `job_submit.lua` or C plugin. On Kubernetes, set API Priority and Fairness. |
| 5 | 1,000 GPUs idle behind a 1,024-GPU queued job (head-of-line blocking) | Dozens of 8-GPU jobs wait, and 1,000 GPUs are free. No new job starts, because the first job in the first-in-first-out queue needs 1,024 GPUs and is 24 short. | Backfill is off, or queued jobs leave out a wall-clock time limit, so the scheduler cannot prove they finish in time. | Turn on backfill with `sched/backfill`, or the backfill of Volcano or KAI. Reject GPU jobs that do not set an explicit `TimeLimit`. |
| 6 | Pods in a gang restart in a loop after one worker is evicted | Every eviction of one worker restarts the whole job from the last checkpoint. The loss of work grows with each restart. | No PDB protects the gang, or the Volcano policy is RestartJob on every eviction. | Add a PDB with `minAvailable` equal to the gang size. Check which events trigger a restart, and keep the restart only for real failures. |
| 7 | Gang never starts, but all pods show Running on the scheduler | Some pods sit at the rendezvous with no GPU use. The scheduler log shows the gang timed out and released its hold. | `scheduleTimeoutSeconds` is too short for the cluster's queue wait. The gang gave up before the full set could fit. | Raise `scheduleTimeoutSeconds` if the wait is expected. Otherwise add capacity, or let Kueue hold the job before any pod exists. |
| 8 | Free GPUs stay scattered, and large jobs stay pending | Small jobs use one GPU each, and every node holds a few of them. A 4-GPU or 8-GPU job waits, even though the total free GPU count is high. The cluster autoscaler never removes a node. | The default LeastAllocated spread leaves each node partly used. | Use a binpack-scheduler profile with MostAllocated, GPU weight 5, and CPU and memory weight 1. Add the Descheduler only with a matching strategy. |
| 9 | Eviction of a running training worker in a 4-node job | The job breaks and restarts from a checkpoint. The event log shows the Descheduler evicted a pod from the gang. | No PDB matches the gang label, so the Descheduler is free to evict any worker. | Create a PDB that selects the gang label, with `minAvailable: 4`. |
| 10 | Pods wait at the barrier, even though every node has free GPUs | Rank 0 waits for peers, and the peers never connect. Their logs show a connection refused or timeout on the rendezvous port. | The rendezvous endpoint is wrong, the port is blocked by a network policy, or the pods are on the wrong network. | Check `MASTER_ADDR` and `MASTER_PORT` in each pod. Check the network policy. Confirm that the pods reach each other on the intended network, not only the default cluster network. |

The metric names in this part are the dcgm-exporter 4.8.x names. Version 4.9.0 of dcgm-exporter, released on 2026-11-06, renamed many default metrics and changed some units. For example, `DCGM_FI_DEV_GPU_UTIL` (a percentage) became `DCGM_FI_DEV_GPU_UTIL_RATIO` (0 to 1), and `DCGM_FI_DEV_FB_USED` (MiB) became `DCGM_FI_DEV_FB_USED_BYTES`. On a 4.9.0 exporter, check the full rename list in the exporter release notes. Change the alert thresholds together with the unit.

The numbered list below covers more failures from this part. Each item gives a short symptom, a cause and a first check.

1. Eight pods run, but the job never starts. The gang is only partly placed. Check the events of the pending pod. Then turn on a gang scheduler, so the pods start together.
2. The eviction counter keeps rising. The Descheduler and the scheduler use opposite strategies. Compare the plugin list with the scheduler profile, and keep only one matching pair.
3. A large job waits, but the cluster has many free GPUs. The free GPUs are scattered. Look at the free GPUs per node, and use bin packing for small jobs.
4. Every restart reloads an old checkpoint. An eviction triggered a full restart. Check the PDB and the restart policy.
5. A job sits in the queue for hours behind a big job. The queue is strict first-in-first-out and backfill is off. Turn on backfill, and make the time limit mandatory.
6. The controller reports healthy nodes as UNKNOWN after a burst of submissions. The submission loop flooded the controller. Stop the loop, and use job arrays.

### Practice exercises

Work these in order. Each one uses the inputs listed after them.

Start with the single-pod boundary. A single pod that asks for 64 GPUs on 8-GPU nodes is not schedulable. Work out how many pods the job needs when the job is split, and how many GPUs each pod gets. The answer is 8 pods, with 8 GPUs each.

Next, measure the cost of the 7-of-8 deadlock. Use 56 free GPUs, 8 pods and 8 GPUs per pod, at 20 dollars per hour per node. Compare two cases. Without gang scheduling, 7 pods place, 1 waits, 56 GPUs sit idle, and about 140 dollars per hour is wasted. With gang scheduling, 0 pods place, 0 GPUs are wasted, and the job waits in the queue.

Score the two nodes next, with GPU weight 5, CPU weight 1 and memory weight 1. Node 1 scores 67.86 and Node 2 scores 39.29. Node 1 wins, even though Node 2 has higher CPU and memory use, because the GPU term carries the most weight.

Then check the scheduler and Descheduler pairs. HighNodeUtilization with MostAllocated is valid. LowNodeUtilization with LeastAllocated is valid. HighNodeUtilization with LeastAllocated causes an eviction loop. LowNodeUtilization with MostAllocated causes an eviction loop. Enabling both Descheduler plugins at once is invalid.

Next, check the backfill decision. The head job needs 1,024 GPUs. There are 1,000 free GPUs, and the 24 missing GPUs free up in 45 minutes. Four jobs are queued. The 8-GPU job with a 30-minute limit is admitted. The 16-GPU job with a 45-minute limit is admitted. That leaves 976 free GPUs. The 8-GPU job with a 90-minute limit is blocked. The 8-GPU job with no time limit is blocked.

Finally, check the storage math. For a job that needs 16 GB of base weights and 68 GB of overhead, the total is 100 GB. For a 70B model with 140 GB of base weights and 220 GB of overhead, the total is 500 GB.

The parameters for the exercises are listed below.

```text
Exercise Input Parameters:
- Exercise 1: total_gpus=64, gpus_per_node=8.
- Exercise 2: cluster_free_gpus=56, job_pods=8, gpus_per_pod=8, node_cost_per_hour_usd=20.0.
- Exercise 3: Node 1 (6/8 GPUs, 32/64 CPUs, 256/512 GiB RAM) -> 67.86; Node 2 (2/8 GPUs, 48/64 CPUs, 384/512 GiB RAM) -> 39.29.
- Exercise 5: short-8gpu-a (8 GPUs, 30 min), long-8gpu-b (8 GPUs, 90 min), no-timelimit-c (8 GPUs, None), short-16gpu-d (16 GPUs, 45 min).
- Exercise 6: Llama 3.1 8B LoRA (16 GB base + 68 GB overhead = 100 GB); 70B fine-tuning (140 GB base + 220 GB overhead = 500 GB).
```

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
<summary>4. Why configure kube-scheduler with MostAllocated and a GPU weight of 5, instead of the default LeastAllocated strategy?</summary>

The default LeastAllocated strategy spreads pods across nodes, which leaves partial GPU allocations on every server. That fragmentation blocks full-node jobs and stops cluster autoscalers from removing idle machines that cost $10 to $30 per hour. MostAllocated with a GPU weight of 5, against 1 for CPU and memory, packs GPU pods onto nodes that are already in use. The remaining nodes stay completely empty, so they can host full-node training gangs or scale down cleanly.
</details>

<details>
<summary>5. What happens if you enable the HighNodeUtilization plugin in the Kubernetes Descheduler while kube-scheduler uses the default LeastAllocated strategy?</summary>

The cluster falls into an infinite eviction loop. HighNodeUtilization evicts pods from underused nodes to consolidate them. The LeastAllocated scheduler then places the recreated pods right back onto those same underused nodes. HighNodeUtilization must always pair with MostAllocated. LowNodeUtilization must pair with LeastAllocated. The two plugins must never be enabled together.
</details>

<details>
<summary>6. How do you stop the Kubernetes Descheduler from evicting a worker pod that belongs to an active gang-scheduled training job?</summary>

Create a PodDisruptionBudget that selects the gang label, such as `scheduling.x-k8s.io/pod-group: llm-training-group`. Set `minAvailable` to 4, the total worker count. The Descheduler checks PodDisruptionBudgets before it evicts a pod. It skips any pod whose eviction would drop the running gang below its minimum.
</details>

<details>
<summary>7. Compare the architectural layers of the four Kubernetes gang-scheduling options: the Coscheduling plugin, Kueue, NVIDIA KAI Scheduler and Volcano.</summary>

The Coscheduling PodGroup plugin is a light extension inside the default kube-scheduler. Kueue is a job-level admission controller and queue manager that sits above the scheduler. It suspends jobs as Workload objects until quota is available. NVIDIA KAI Scheduler and Volcano are full alternative batch schedulers. Both combine PodGroup gang scheduling, hierarchical queues and hardware topology placement.
</details>

<details>
<summary>8. What is KEP-4671 in upstream Kubernetes?</summary>

KEP-4671 is the upstream Kubernetes Enhancement Proposal for a native Workload API. It also proposes built-in all-or-nothing gang scheduling in the Kubernetes scheduler. Multi-pod AI and ML workloads could then ask for atomic group scheduling without third-party CRDs.
</details>

<details>
<summary>9. In the Coscheduling PodGroup spec, what do minMember: 4 and scheduleTimeoutSeconds: 300 control?</summary>

`minMember: 4` sets the minimum number of pods with the group label, leader and workers included, that must be schedulable together before any pod is bound. `scheduleTimeoutSeconds: 300` sets the 5-minute limit on how long kube-scheduler holds partial reservations while it waits for all 4 members. If the timer runs out first, the scheduler stops the cycle and releases the held resources.
</details>

<details>
<summary>10. Why does LeaderWorkerSet exist alongside Kubeflow PyTorchJob, and which workload pattern does it target?</summary>

PyTorchJob is built for run-to-completion distributed training. LeaderWorkerSet is built for multi-host sharded LLM inference. When a model such as a 175B-plus parameter LLM is too large for one node, it must be sharded across hosts. LeaderWorkerSet manages a leader pod and several worker pods across nodes. They scale, restart and gang-schedule together as one atomic inference unit.
</details>

<details>
<summary>11. How do Kueue's ResourceFlavor order, flavorFungibility and WorkloadPriorityClass work together?</summary>

The order of the ResourceFlavor list sets the hardware preference. Kueue tries the first flavor, such as 16 NVLink and InfiniBand GPUs, before it falls back to 32 standard Ethernet GPUs. If you set `whenCanBorrow: TryNextFlavor`, Kueue checks whether the next flavor has free nominal quota before it borrows quota in the first flavor. A WorkloadPriorityClass with value 10000 decides which queued job is admitted first, and it allows preempting lower-priority jobs.
</details>

<details>
<summary>12. What is head-of-line blocking in a gang-scheduled cluster, and how does backfill scheduling resolve it?</summary>

If a 1,024-GPU job sits at the head of the queue while 1,000 GPUs are free and waits 45 minutes for 24 more GPUs, strict first-in-first-out blocks every smaller job behind it. Backfill works out the head job's shadow start time, which is `T + 45` minutes. It then lets smaller queued jobs run at once on the 1,000 free GPUs, as long as their declared `TimeLimit` ends before the 45-minute window closes.
</details>

<details>
<summary>13. Why does submitting a Volcano job with minAvailable: 1000 on a 500-node cluster risk running kube-apiserver and etcd out of memory, and how does Kueue prevent this?</summary>

When 1,000 pod objects are created directly in kube-apiserver for an impossible gang on 500 nodes, the controllers and scheduler keep retrying. They emit FailedScheduling events for all 1,000 pods. That event churn bloats the etcd watch caches until kube-apiserver runs out of memory. Kueue prevents this by keeping the job suspended, with `spec.suspend: true`, as one Workload object until quota exists. No pod objects are created in etcd while the job waits.
</details>

<details>
<summary>14. What happens to Slurm and Kubernetes when a script submits 50,000 individual jobs in 2 seconds, and what is the fix on each platform?</summary>

In Slurm, 50,000 separate `sbatch` requests saturate the internal state locks of `slurmctld` on one CPU core. That lock contention makes the `slurmd` heartbeat pings time out, given `SlurmdTimeout=120`, and it flips healthy nodes to UNKNOWN. In Kubernetes, 50,000 pod creations overwhelm etcd. On Slurm, the fix is job arrays, such as `sbatch --array=1-50000`, with `MaxArraySize` raised above 1001, enforced by a `job_submit` plugin. On Kubernetes, the fix is API Priority and Fairness with Indexed Jobs or JobSets.
</details>

<details>
<summary>15. What are the three core daemons and the authentication service in Slurm's architecture, and why is slurmdbd separated from slurmctld?</summary>

`slurmctld` is the central controller that manages cluster state and allocations. `slurmd` is the node daemon that launches tasks, and it uses `proctrack/cgroup` to track them. `slurmdbd` is the database daemon that records accounting in MariaDB or MySQL. Separating `slurmdbd` from `slurmctld` stops slow database writes from blocking the main scheduling loop. The MUNGE service provides the credentials that prove the user ID and group ID of each request across all cluster nodes.
</details>

<details>
<summary>16. How do the SchedMD Slinky project and Sunk bridge Slurm and Kubernetes, and why is it dangerous to run kubelet and slurmd on the same nodes without partitioning?</summary>

Slinky provides a Kubernetes operator for Slurm objects, a REST client for the controllers, and a unified Prometheus exporter. Sunk exposes a Slurm cluster as a virtual Kubernetes node that turns pods into `sbatch` jobs. If you run kubelet and slurmd on the same nodes without static node partitioning or MIG partitioning, both schedulers can book the same physical GPUs. That causes immediate CUDA out-of-memory crashes.
</details>

<details>
<summary>17. What are the three collective operations in the Generative AI on Kubernetes book (Chapter 7), and when is standard Ethernet enough, compared with InfiniBand or RoCE with GPUDirect RDMA?</summary>

AllReduce sums or averages gradients across all workers in data parallelism. AllGather joins tensor shards across workers in tensor parallelism and FSDP. Broadcast sends identical weights from rank 0 to all workers. Standard 10 to 100 Gbps Ethernet is enough for 2 to 8 data-parallel nodes when communication takes less than 15% of step time. Once communication passes 20% to 25% of step time, the job needs 200 to 400 Gbps InfiniBand, or 100 to 400 Gbps RoCEv2 with GPUDirect RDMA. That cuts latency by 40% to 60%.
</details>

<details>
<summary>18. In the Multus secondary RDMA example from the same book, what do the NCCL environment variables and the IPC_LOCK capability do?</summary>

If you set `NCCL_DEBUG=INFO`, NCCL logs the detected network interfaces and ring setup. `NCCL_IB_HCA="mlx5_0,mlx5_1"` selects the ConnectX RDMA adapters. `NCCL_IB_GID_INDEX="3"` selects RoCEv2 Global Identifier index 3. `NCCL_NET_GDR_LEVEL="5"` allows GPUDirect RDMA across PCIe and host bridges. `NCCL_SOCKET_IFNAME="net1"` binds bootstrap traffic to the Multus secondary interface. The `IPC_LOCK` Linux capability lets the container pin memory pages in RAM for RDMA registration.
</details>

<details>
<summary>19. What is the sizing formula for shared ReadWriteMany checkpoint storage, and what are the sizes for Llama 3.1 8B LoRA and 70B full fine-tuning?</summary>

The sizing formula is `2 * base_model_size + checkpoint_overhead`. It covers base weights, periodic checkpoints, and final output files. A Llama 3.1 8B LoRA fine-tuning job needs about 100 GB. Full fine-tuning of a 70B model needs 500 GB or more on ReadWriteMany storage, such as CephFS, NFS, EFS, Filestore, WEKA or Lustre.
</details>

<details>
<summary>20. Why must Ray clusters and PyTorch distributed jobs sit behind default-deny Kubernetes NetworkPolicies, and which three TCP ports does a Ray head node use?</summary>

Ray and PyTorch Distributed are built for trusted internal networks. Neither has built-in authentication or encryption. Both use cloudpickle deserialization, which lets any client that reaches the port run Python code. A default-deny NetworkPolicy isolates each job to its own pods. It limits Ray head node ingress to authorized internal pods on three TCP ports: 6379 for Ray GCS, 8265 for the Ray dashboard, and 10001 for the Ray client server.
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

### 1. The Kubernetes scheduling framework and the Coscheduling PodGroup plugin

#### The two-cycle kube-scheduler pipeline

Picture pods from several training jobs reaching kube-scheduler at the same moment. A naive concurrent scheduler could race, and book the same physical GPU twice. The opposite design also fails. If the scheduler waited for every write to kube-apiserver to finish before it looked at the next pod, throughput would collapse. Both problems push the design toward a split between thinking and writing.

kube-scheduler therefore splits each pod placement into two sequential cycles. In the scheduling cycle, the scheduler works on one pod at a time, in memory. It picks the best node and marks that node's resources as tentatively taken. In the binding cycle, the scheduler writes `spec.nodeName` to kube-apiserver. Many binding tasks run at once, so the main loop never waits on the network. A goroutine is a lightweight Go task that runs alongside others.

```mermaid
flowchart LR
    subgraph SchedCycle["1. Scheduling Cycle (Serialized in Memory)"]
        QS["QueueSort"] --> PF["PreFilter"]
        PF --> F["Filter"]
        F --> PoF["PostFilter (Preemption)"]
        PoF --> PS["PreScore"]
        PS --> S["Score"]
        S --> R["Reserve (Tentative In-Memory Hold)"]
        R --> P["Permit (Approve / Deny / Wait up to 300s)"]
    end
    subgraph BindCycle["2. Binding Cycle (Concurrent / Async)"]
        P -->|"All minMember Pods arrive"| PB["PreBind"]
        PB --> B["Bind (Patch Pod.spec.nodeName)"]
        B --> PoB["PostBind"]
        P -->|"Timeout > 300s"| Unres["Unreserve (Release All Held GPUs)"]
    end
```

Every pod passes through 11 ordered extension points across these two cycles. An extension point is a named step where a plugin can run its own logic. The table lists them in order. Each row says what the step does for a GPU pod. Once you see what happens at each step, you can see how the Coscheduling PodGroup plugin adds gang scheduling without changing upstream Kubernetes. A fork would mean keeping a private copy of the scheduler up to date, which is costly.

| Phase | Extension point | Cycle | Role in GPU and Coscheduling placement |
|---|---|---|---|
| 1 | QueueSort | Scheduling | Orders pending pods in the active queue by PriorityClass (`critical-inference: 1000000`), creation time, or PodGroup. |
| 2 | PreFilter | Scheduling | Checks group rules first. Rejects a PodGroup (`minMember: 4`) at once if fewer than 4 pods exist or an earlier member failed. |
| 3 | Filter | Scheduling | Removes nodes that lack allocatable `nvidia.com/gpu`, do not match node affinity, have a taint the pod does not tolerate, or lack a required node port. |
| 4 | PostFilter | Scheduling | Runs only if Filter leaves zero feasible nodes. Checks whether preempting lower-priority pods would let this pod fit. |
| 5 and 6 | PreScore and Score | Scheduling | Ranks feasible nodes using ImageLocality (a cached 20 GB LLM image) and NodeResourcesFit (MostAllocated with GPU weight 5). |
| 7 | Reserve | Scheduling | Marks the chosen node's GPUs as assumed in scheduler memory, before it contacts kube-apiserver. |
| 8 | Permit | Scheduling | The gang gate. Returns Approve (`Success`), Deny (`Reject`), or `Wait` in `WaitOnPermit`, for up to `scheduleTimeoutSeconds: 300`. |
| 9 to 11 | PreBind, Bind, PostBind | Binding | When all 4 members reach Permit, the 4 binding tasks wake up and patch `Pod.spec.nodeName` at the same time. If 300 seconds pass, Unreserve frees the held GPUs. |

Take a four-pod gang as an example. Pods 0, 1 and 2 pass Filter and Score. Reserve holds their GPUs in memory, and Permit parks them in the `WaitOnPermit` map. When pod 3 reaches Permit within 300 seconds, the Coscheduling plugin signals Success to all four waiting tasks, so they bind together. The first three pods never touched a node. They only held a reservation in memory.

From outside, the parked pods are not running, and they are not failed either. They sit in a waiting state inside the scheduler. An operator who lists the pods sees them as Pending. A gang that waits for its last member can look the same as a gang that is stuck. The way to tell them apart is to read the scheduler events and check how long the group has waited. The timer is the honest signal, because it decides when the waiting stops.

Now take the failure case. If 300 seconds pass while pod 3 is still unschedulable, the timeout fires. Permit returns Reject, and Unreserve releases the held GPUs on all three nodes. Nothing was bound, so nothing needs cleaning up on the nodes. The scheduler forgets the reservation, and the job tries again later.

#### The gap that PodGroup alone leaves

Imagine a platform team that adopts PodGroup on a shared cluster. Gang waiting now works inside the scheduler, which is a real gain. Then a second team submits a large batch of jobs, and a third team asks for a share of the same H100 nodes. The gang rule does not answer either request. PodGroup on its own leaves three gaps in a multi-tenant cluster.

GPUaaS means GPU-as-a-Service, a model in which a central platform sells GPU capacity to internal teams. The first gap is that every job still creates all of its pending pods at once, in kube-apiserver and etcd. A large batch can overwhelm the control plane. The second gap is that PodGroup has no notion of quotas, borrowing between teams, or fallback to another hardware tier. The third gap is that it works on raw pods, not on higher-level job objects such as PyTorchJob, TrainJob, RayJob, JobSet or MPIJob.

#### Three control-plane layers for multi-tenant GPU batch scheduling

Picture a four-pod training job where three pods fit on the cluster, and the fourth cannot find a node. The three pods that fit sit there holding their GPUs, and the job makes no progress. Fixing that in a multi-tenant production AI cluster means answering three questions, one for each layer of Kubernetes involved. A multi-tenant cluster is one shared cluster that several teams use at the same time, and each team expects its own fair share.

The first question is about kube-scheduler itself. How does the scheduler hold three filtered pods of a four-pod job in memory, without binding them to a node, until the fourth pod also finds a valid node? Filtered means the pod has passed the checks that decide which nodes could run it. If the fourth pod fails before the timeout, how does the scheduler roll back the tentative reservations? The Kubernetes Scheduling Framework and the Coscheduling PodGroup plugin answer both parts. They use the Reserve, Permit and Unreserve extension points, which are hooks where a plugin can step into the scheduling flow.

The second question sits above kube-scheduler. Standard ResourceQuota objects act as rigid namespace ceilings, and those ceilings leave expensive GPUs idle. Say Team A has a guaranteed quota of 10 GPUs, while Team B and Team C each have 16 GPUs. With hard ResourceQuotas, Team A cannot borrow the idle GPUs when Team B and Team C are inactive. A second cost follows. If unadmitted batch jobs immediately create thousands of pending pods in kube-apiserver, the etcd watch caches and Raft consensus can stall or crash. Kueue fixes both problems. It sits above the scheduler as a job-level admission controller. It keeps each job suspended, with zero pods created, until nominal or borrowed cohort quota is reserved. Nominal quota is the share a team is guaranteed. A cohort is a group of queues that can lend unused quota to each other.

The third question comes from organizations that run high-performance computing (HPC), MPI, Ray, PyTorch and Apache Spark workloads on one set of machines. HPC means large parallel computing for scientific and engineering work. MPI is the message-passing standard those programs use. These teams often need one engine that offers gang scheduling, task failure policies, Dominant Resource Fairness and backfill together. Volcano is a full replacement batch scheduler built for that environment.

```text
Three Control-Plane Layers for Multi-Tenant GPU Batch Scheduling:
- Layer 1 (Inside kube-scheduler): 11 Scheduling Framework phases + Coscheduling PodGroup (minMember: 4, scheduleTimeoutSeconds: 300).
- Layer 2 (Above kube-scheduler - Kueue): Job-level admission (spec.suspend: true, 0 Pending Pods in etcd), ResourceFlavor tiers (16 NVLink+IB GPUs, 32 Ethernet GPUs), Cohort borrowing (nominalQuota: 10 + borrowingLimit: 22 = 32 max GPUs), and WorkloadPriorityClass (10000).
- Layer 3 (Batch Scheduler - Volcano): Monolithic batch scheduler (schedulerName: volcano) with PodGroup (minAvailable: 8, 64 GPUs) and event: PodEvicted -> action: RestartJob.
- Control-Plane Protection: etcd Raft quorum (3, 5, or 7 nodes on port 2379) and API Priority and Fairness (50 shares, 100 queues x 200 length = 20,000 buffered requests, handSize: 5).
```

Read the block from top to bottom. Each line names one layer and the job that layer does for the cluster. The first line is about the scheduler's own steps. The second is about admission above the scheduler. The third is about a batch scheduler that can replace it. The last line protects the control plane that all three layers depend on. The rest of this part covers each layer in turn.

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

#### Ordered ResourceFlavor evaluation and flavorFungibility

Picture a data scientist who submits an 8-GPU job while the fast NVLink tier is full. Kueue has to decide whether to wait, borrow, or move the job to the slower tier. A ClusterQueue can list several hardware tiers, and Kueue checks them in list order. Say the first flavor is `gpu-nvlink-infiniband` with 16 GPUs, and the second is `gpu-standard-ethernet` with 32 GPUs. Kueue first asks whether the job fits in the free nominal quota of the first flavor. If 8 free nominal GPUs exist there, the job is admitted at once, and its status reads `QuotaReserved`.

Now change the picture. All 16 nominal GPUs in the first flavor are busy, and 8 borrowable GPUs sit in the cohort for that flavor. The second flavor has 32 free nominal GPUs. Should the job borrow in the first flavor right away? If it does, the job runs on NVLink hardware. But it becomes open to preemption when the lending team reclaims its cohort quota. The `flavorFungibility` setting controls that choice. Fungibility here means how willing Kueue is to swap one flavor for another.

Work through the numbers for an 8-GPU job. The first flavor has no free nominal GPUs, so the job can run there only by borrowing 8 from the cohort. The second flavor has 32 free nominal GPUs, so the job fits there with no borrowing. The choice is between a faster tier that can be taken back at any time, and a slower tier that stays put.

```text
Kueue Flavor Fungibility Behavior (Flavor 1: 16/16 used, 8 borrowable; Flavor 2: 0/32 used nominal):
- whenCanBorrow: MayStopSearch (Kueue default):
  Borrows 8 GPUs in Flavor 1 (gpu-nvlink-infiniband) immediately and stops searching Flavor 2.
- whenCanBorrow: TryNextFlavor (book example 7-7):
  Skips borrowing in Flavor 1 and assigns 8 free NOMINAL GPUs in Flavor 2 (gpu-standard-ethernet) so the job cannot be cohort-preempted.
```

Think of the flavor list as a menu with a preference order. The first item is the one you want most. The later items are fallbacks you accept when the first is sold out. Kueue reads the menu from top to bottom and takes the first item that works under the current rule. Reordering the list changes which hardware a job lands on, even when the quotas stay the same. So the platform team should set the order on purpose, and it should match what the data scientists expect.

The source describes the first setting, `MayStopSearch`, as the default. It borrows in the first flavor and stops looking. The second setting, `TryNextFlavor`, uses the free nominal quota of the second flavor first, so the job cannot be preempted by cohort reclaim. Choose `TryNextFlavor` when a long job cannot tolerate being preempted. Keep the other setting when the fast tier matters more than stability.

The ClusterQueue example in the next section uses `whenCanBorrow: TryNextFlavor`, and it sets `whenCanPreempt: MayStopSearch`. Check the default values against the Kueue version you run, because the field names and defaults change between releases.

Once Kueue selects a flavor, it records the choice in `status.admission.podSetAssignments` for each role. It then injects that flavor's `nodeLabels` into the pod templates and sets `spec.suspend` to false. The node labels steer the pods to the right hardware. Setting `spec.suspend` to false is what finally lets the job create its pods.

#### Multi-tenant cohort borrowing and preemption

Standard ResourceQuota objects create rigid walls between teams. Suppose Team A has a hard ceiling of 10 GPUs and needs 28 GPUs for a weekend run. Team B and Team C sit idle with 16 GPUs each. Under standard ResourceQuotas, Team A is blocked, and 32 expensive GPUs stay dark. The wall means a team's quota stays closed, even when its neighbors are not using theirs.

Kueue lets several ClusterQueues join one shared cohort, such as `shared-gpu-cohort`. That makes sharing low-risk. Team A gets a guaranteed base of `nominalQuota: 10` GPUs, plus a `borrowingLimit: 22`. So it can grow to 32 GPUs when its cohort peers are idle. Opportunistic sharing means using capacity that someone else is not using right now. To make lending safe for Team B and Team C, Kueue enforces two separate preemption rules. They work alongside `BestEffortFIFO` queueing. BestEffortFIFO admits jobs in order when they fit, and it lets a smaller job pass a larger one that cannot fit yet.

Follow the example below as a story. Team A is already running 28 GPUs, which is 10 nominal plus 18 borrowed. When Team B submits an 8-GPU job to reclaim its own quota, the first rule applies. When Team A asks for a 36-GPU total (28 plus 8), that is more than its 32-GPU maximum, so the second rule applies. Each rule answers one question. The first asks who gets its quota back. The second asks who goes first inside one team.

```text
Kueue Cohort Borrowing & Preemption Mechanics (book example 7-9):
- Team A quota config: cohort: shared-gpu-cohort, nominalQuota: 10, borrowingLimit: 22 -> max effective ceiling = 32 GPUs.
- Active state: Team A is running jobs using 28 GPUs (10 nominal + 18 borrowed from cohort; 4 borrowable GPUs remain under ceiling).
- Preemption Rule 1 (reclaimWithinCohort: Any):
  When Team B submits an 8-GPU job to reclaim its own nominal quota, Kueue preempts Team A's borrowed workload regardless of priority.
- Preemption Rule 2 (withinClusterQueue: LowerPriority):
  When Team A submits a job with WorkloadPriorityClass production-priority (value: 10000) and cannot fit (28 + 8 = 36 > 32 max), Kueue preempts Team A's lower-priority experimental job (value: 100).
```

Look at the situation from Team B's side. Team B owns its 16 GPUs, and it lent the idle ones so the cluster would not sit still. When Team B returns with real work, it should not wait for Team A to finish. The first rule exists for that moment. The cohort is a loan with a recall clause, and the recall is what makes lending safe enough to offer. Without it, no team would lend idle capacity, and the cluster would return to rigid walls.

Under the first rule, Team A's borrowed workload is preempted no matter what its priority is. Under the second rule, Team A's own lower-priority job is preempted to make room for the higher-priority one. The first rule protects the lender. The second protects the more important work inside one team.

Three settings are easy to mix up, so keep them apart. The ResourceFlavor decides which hardware tier a job lands on. The WorkloadPriorityClass, with value 10000, decides which queued job is admitted first at the queue layer. A standard Kubernetes PriorityClass, such as `critical-inference` with value 1000000, works inside kube-scheduler and the kubelet. It controls pod-level preemption on nodes and the order of eviction under node pressure. Set all three on purpose, because each answers a different question.

Quota accounting tracks admitted resource requests. It does not track physical node health. Suppose `cluster-queue-h100` has `nominalQuota: 128` GPUs across 16 nodes. If 2 nodes are cordoned or NotReady, quota accounting may still admit two 64-GPU jobs. A cordoned node is one marked unavailable for new pods. The second job then cannot find 8 healthy nodes. The quota says the capacity exists on paper, but the nodes say otherwise.

Enabling `waitForPodsReady` in Kueue closes this gap. If an admitted job's pods do not reach Ready within a timeout, Kueue suspends and requeues the workload, so it cannot block the queue forever. When you size a shared queue, count healthy nodes as well as quota.

### 3. Volcano batch scheduling, layered architectures and control-plane protection

#### Volcano architecture

Picture a mixed cluster where the same nodes run PyTorch jobs in the morning, MPI simulations at noon, and Spark jobs in the evening. Kueue can admit all of them. But something still has to bind each pod to a node, with gang rules and fair sharing. Kueue hands pod-to-node binding to an underlying scheduler. Volcano takes a different route. It is a monolithic batch scheduler from the Cloud Native Computing Foundation (CNCF), and it replaces kube-scheduler when you set `schedulerName: volcano`. Monolithic means one scheduler handles the whole job, from queueing to binding.

The choice depends on who owns the scheduler. If your organization wants one batch engine for everything, Volcano fits. If it already runs kube-scheduler or the NVIDIA KAI Scheduler and wants governance on top, Kueue fits. Both can exist in one cluster. Teams that run a mix of PyTorch, MPI, Ray and Apache Spark often choose Volcano, because they want gang scheduling, task-level failure recovery, Dominant Resource Fairness and backfill inside one scheduler. Dominant Resource Fairness, or DRF, shares a cluster by each user's largest resource type. So a GPU-heavy user and a CPU-heavy user both get a fair turn.

Volcano adds three custom resources. They are Job (`batch.volcano.sh/v1alpha1`), PodGroup (`scheduling.volcano.sh/v1beta1`) and Queue (`scheduling.volcano.sh/v1beta1`). A Volcano Job can combine several task templates. It sets `minAvailable: 8` at the job level, and it applies event-driven lifecycle policies to the whole gang. An event-driven policy reacts to something that happened, such as an eviction, rather than running on a timer.

Consider an 8-pod distributed training job. Suppose one worker pod is evicted or crashes. If the other 7 pods keep running, they hang inside an NCCL AllReduce until the collective timer expires. NCCL is the NVIDIA library that runs those collectives. AllReduce is the step where every worker combines its gradients with the others. Setting `event: PodEvicted` with `action: RestartJob` in the Volcano Job tells the controller to tear down all 7 surviving pods at once. Volcano then requeues the whole 8-pod gang from its last checkpoint. A half-alive gang is worse than a dead one, because it holds GPUs and makes no progress.

#### Architectural trade-offs: Coscheduling, Kueue, Volcano and KAI Scheduler

A platform lead chooses one of these four options, or stacks two. Three questions decide it. Does the option replace kube-scheduler? Does it create pending pods while a job waits? How does it combine with the others? The table compares the four on those questions and on other points that matter in practice.

| Criterion | Coscheduling (PodGroup) | Kueue | Volcano | NVIDIA KAI Scheduler |
|---|---|---|---|---|
| Replaces kube-scheduler? | No. It is a plugin inside kube-scheduler. | No. It is an admission controller above the scheduler. | Yes (`schedulerName: volcano`) | Yes (`schedulerName: kai-scheduler`) |
| Creates pending pods in etcd while queued? | Yes. Pods wait in Permit or the active queue. | No. The job stays `spec.suspend: true` as one Workload object. | Yes, or partly. The enqueue action gates the PodGroup in the scheduler cache. | Yes, managed through PodGroup and queues. |
| Multi-tenant quota and cohort borrowing? | No | Yes (ClusterQueue, LocalQueue, cohort, `borrowingLimit`) | Yes (Queue weights and reclaim action) | Yes (Project CRD `gpuQuota` and hierarchical fair share) |
| Hardware topology awareness? | Manual node labels and affinity only | Admission-level ResourceFlavor tiers and topology-aware scheduling (TAS) | Built-in topology scoring plugins | Native NVLink, NVSwitch, MIG and fractional GPU awareness |
| Can it be layered? | Can run under Kueue. | Can sit above kube-scheduler, KAI or Volcano. | Usually standalone or under Kueue. | Runs standalone or under Kueue. |

Look at the pending-pods row first. Kueue is the only option that creates no pending pods while a job waits, and the last row shows it can sit above the others. That one difference explains much of the rest. A scheduler that holds pending pods must keep each one in etcd and in its own memory. That costs control-plane work even when nothing can run. A system that never sees the job until quota is ready avoids that cost. When you read the rows, ask which cost your cluster can afford to pay. The KAI row has a unit detail. Its `gpuQuota` on the Project CRD counts GPUs, the same kind of unit Kueue uses for `nvidia.com/gpu`. Read the quota rows as device counts, and compare them that way.

#### Protecting the etcd quorum and kube-apiserver with API Priority and Fairness

Late one night, a batch submission lands on a control plane that was sized for ordinary traffic. kubectl starts timing out, and the scheduler's bindings fall behind. Large batch scheduling sends bursts of Workload, PodGroup, Pod and Event writes. An undersized control plane can become unstable under that load. If etcd loses its Raft quorum, or its disk writes slow down, kube-apiserver rejects writes. Gang-scheduling timeouts then misfire across the whole cluster. Raft is the agreement protocol that etcd uses to keep its copies in step.

Raft needs a strict majority to commit any change. That majority is `(N // 2) + 1` healthy nodes. The `//` operator is integer division, so it drops any fraction. Run an odd number of etcd nodes, usually 3 or 5, on dedicated low-latency NVMe storage. Avoid even numbers such as 4 or 6. A fourth node raises the required quorum from 2 to 3, yet the cluster still tolerates only one failure. That adds write latency for no extra fault tolerance.

The block below works through the quorum math. Each line gives the quorum for a node count and the number of failures the cluster survives.

```text
etcd Raft Quorum Math (Quorum = N // 2 + 1) and Operational Rules (from the source notes):
- 3 nodes: Quorum = 2, tolerates 1 node failure (3 - 2 = 1).
- 4 nodes (ANTI-PATTERN): Quorum = 3, tolerates 1 node failure (4 - 3 = 1) with higher Raft write latency.
- 5 nodes (Production Recommended): Quorum = 3, tolerates 2 node failures (5 - 3 = 2).
- 6 nodes (ANTI-PATTERN): Quorum = 4, tolerates 2 node failures (6 - 4 = 2).
- 7 nodes: Quorum = 4, tolerates 3 node failures (7 - 4 = 3).
- Dead-node replacement rule (3-node cluster with 1 dead node, 2 live nodes):
  ALWAYS run `etcdctl member remove` BEFORE adding the replacement node. Adding a 4th member first raises quorum to 3 with only 3 live nodes; if 1 node blips during snapshot sync, live nodes drop to 2 < 3 and crash the control plane.
- Multi-AZ split-brain (etcd-0, etcd-1 in AZ-A; etcd-2 in AZ-B):
  If AZ-A and AZ-B partition, AZ-A (2 >= 2) keeps quorum and serves traffic; AZ-B (1 < 2) loses quorum and rejects writes.
```

The dead-node rule is the one to remember. Run `etcdctl member remove` before you add the replacement, because adding it first pushes quorum up while only 3 nodes are alive. Think of it as removing a seat from a committee before you add a new one, so that the vote still reaches a majority. A split-brain happens when a network partition leaves two halves of the cluster each thinking it is in charge. Quorum stops both halves from accepting writes at once.

A quorum is the smallest group whose agreement counts. The even-number trap comes from that rule. With four members, a split into two halves of two leaves neither half with a majority, so the cluster stops. Yet it has more members than the three-node setup. The extra member adds cost and delay without adding a failure the cluster can survive. Odd sizes avoid that waste.

In production, platform teams watch four control-plane metrics. They are `apiserver_request_total`, `apiserver_request_duration_seconds`, `etcd_disk_wal_fsync_duration_seconds` and `scheduler_scheduling_algorithm_duration_seconds`. WAL means write-ahead log, the file where etcd records a change before it applies it. Fsync is the step that forces the write to disk. To stop runaway batch controllers or user scripts from starving kubelet heartbeats, configure an API Priority and Fairness PriorityLevelConfiguration named `ai-workload-level`. A heartbeat is the regular signal a kubelet sends to say it is alive. The configuration sets 50 concurrency shares, 100 queues, a hand size of 5 and a queue length limit of 200. Together those settings buffer up to 20,000 waiting batch requests.

Shuffle sharding with a hand size of 5 means one noisy tenant can use at most 5 of the 100 queues. That is 5% of the pool. Each tenant is dealt a hand of queues from the pool, and it uses only those queues. A noisy neighbor can fill its own hand, but it cannot fill the whole pool. Size the APF queues before the first large batch submission, and treat the four metrics as your early warning.

### Commands and configurations that matter

The manifests in this part were not applied to a live cluster. Each is marked `(untested here)`. API versions change between releases, so check `apiVersion` values and field names against the version you run.

#### 1. Defining Kueue ResourceFlavors, ClusterQueue and LocalQueue

Platform administrators write these objects once. Two ResourceFlavors describe the hardware tiers. A ClusterQueue draws quota from both, and a LocalQueue points a team's namespace at it. Read the objects in dependency order. The flavors come first, because the ClusterQueue refers to them by name. The LocalQueue comes last, because it refers to the ClusterQueue.

```yaml
# kueue-topology-flavors-and-queues.yaml (Kueue v1beta2, checked against the v0.20.5 CRDs)
apiVersion: kueue.x-k8s.io/v1beta2
kind: ResourceFlavor
metadata:
  name: gpu-nvlink-infiniband
spec:
  nodeLabels:
    gpu-interconnect: nvlink
    network-fabric: infiniband
    gpu-type: nvidia-h100
---
apiVersion: kueue.x-k8s.io/v1beta2
kind: ResourceFlavor
metadata:
  name: gpu-standard-ethernet
spec:
  nodeLabels:
    gpu-interconnect: pcie
    network-fabric: ethernet
    gpu-type: nvidia-h100
---
apiVersion: kueue.x-k8s.io/v1beta2
kind: ClusterQueue
metadata:
  name: topology-aware-cluster-queue
spec:
  namespaceSelector: {}
  resourceGroups:
    - coveredResources: ["nvidia.com/gpu"]
      flavors:
        - name: gpu-nvlink-infiniband
          resources:
            - name: nvidia.com/gpu
              nominalQuota: 16
        - name: gpu-standard-ethernet
          resources:
            - name: nvidia.com/gpu
              nominalQuota: 32
  flavorFungibility:
    whenCanBorrow: TryNextFlavor
    whenCanPreempt: MayStopSearch
---
apiVersion: kueue.x-k8s.io/v1beta2
kind: LocalQueue
metadata:
  name: team-queue
  namespace: team-a
spec:
  clusterQueue: topology-aware-cluster-queue
```

Kueue evaluates flavors in list order, so the NVLink flavor comes first. The `flavorFungibility` block sets the borrowing behavior described earlier. The `nominalQuota` values are GPU counts, so 16 and 32 are device counts for `nvidia.com/gpu`.

#### 2. Configuring cohort borrowing, priority preemption and the APF PriorityLevelConfiguration

This file adds the cohort, the preemption rules, a WorkloadPriorityClass and an APF PriorityLevelConfiguration. The team's ClusterQueue can borrow up to 32 GPUs, which is its nominal 10 plus the 22 it may borrow. The file also shows how the layers of priority fit together, each in its own object.

```yaml
# kueue-cohort-priority-and-apf.yaml (Kueue v1beta2, checked against the v0.20.5 CRDs)
apiVersion: kueue.x-k8s.io/v1beta2
kind: ClusterQueue
metadata:
  name: team-a-queue
spec:
  cohortName: shared-gpu-cohort
  resourceGroups:
    - coveredResources: ["nvidia.com/gpu"]
      flavors:
        - name: default-flavor
          resources:
            - name: nvidia.com/gpu
              nominalQuota: 10
              borrowingLimit: 22
  queueingStrategy: BestEffortFIFO
  preemption:
    reclaimWithinCohort: Any
    withinClusterQueue: LowerPriority
---
apiVersion: kueue.x-k8s.io/v1beta2
kind: WorkloadPriorityClass
metadata:
  name: production-priority
value: 10000
description: "High priority for production training jobs"
---
apiVersion: flowcontrol.apiserver.k8s.io/v1
kind: PriorityLevelConfiguration
metadata:
  name: ai-workload-level
spec:
  type: Limited
  limited:
    nominalConcurrencyShares: 50
    limitResponse:
      type: Queue
      queuing:
        queues: 100
        handSize: 5
        queueLengthLimit: 200
```

The `preemption` block holds the two rules from earlier. `reclaimWithinCohort: Any` lets a lender take back borrowed GPUs. `withinClusterQueue: LowerPriority` lets a higher-priority job preempt a lower one in the same queue. The `ai-workload-level` object is a separate layer. It shapes how the API server queues requests. It does not decide which job runs.

#### 3. Inspecting Workload admission status and taking an etcd snapshot

The first two commands show why a Workload is waiting or admitted. The last two check etcd health and save a snapshot before an upgrade. A snapshot is a copy of the etcd data that you can restore if an upgrade goes wrong. Take one before you change anything in the control plane.

```bash
# 1. Inspect Kueue Workload admission and podSetAssignments (untested here)
kubectl get workloads -n team-a
kubectl get workload -n team-a -o yaml

# 2. Verify etcd endpoint health and save a pre-upgrade snapshot on port 2379 (untested here)
ETCDCTL_API=3 etcdctl --endpoints=https://127.0.0.1:2379 \
  --cacert=/etc/kubernetes/pki/etcd/ca.crt \
  --cert=/etc/kubernetes/pki/etcd/server.crt \
  --key=/etc/kubernetes/pki/etcd/server.key \
  endpoint status --write-out=table

ETCDCTL_API=3 etcdctl --endpoints=https://127.0.0.1:2379 \
  --cacert=/etc/kubernetes/pki/etcd/ca.crt \
  --cert=/etc/kubernetes/pki/etcd/server.crt \
  --key=/etc/kubernetes/pki/etcd/server.key \
  snapshot save /var/lib/etcd-backup.db
```

Once the Workload is admitted, its status looks like the block below. The admission section tells you the ClusterQueue and the flavor chosen for each role. Each role, head and worker, gets its own assignment, so you can see which tier each part of the job landed on.

```yaml
status:
  conditions:
    - type: Admitted
      status: "True"
      reason: "QuotaReserved"
      message: "The workload is admitted and quota is reserved"
  admission:
    clusterQueue: "ai-training-cluster-queue"
    podSetAssignments:
      - count: 1
        flavors:
          nvidia.com/gpu: gpu-training-flavor
        name: head
      - count: 1
        flavors:
          nvidia.com/gpu: gpu-training-flavor
        name: worker
```

When a job looks stuck, start with `kubectl get workloads`. Take the etcd snapshot before you upgrade.

### How it fails

Picture an on-call page late at night. A PyTorchJob shows no pods, a Volcano job hangs with seven pods waiting, and etcd reports trouble on a control-plane node. Each symptom points at a different layer. So the first step is to match the symptom to a row. Each row starts with a symptom you can see on screen and traces it to the layer where the cause lives. The first two rows both look like a job that is not running, but their causes sit in different places.

| # | Failure mode | Symptom and command evidence | Root cause boundary | Fix |
|---|---|---|---|---|
| 1 | PyTorchJob or TrainJob creates 0 pods and looks frozen | The user submits a PyTorchJob. `kubectl get pods -n team-a` shows no pods at all, and `kubectl get pytorchjob` shows Suspended. | Kueue holds the job. The reason is `InsufficientQuota`, or the LocalQueue is missing. Kueue set `spec.suspend: true` on submission. `kubectl get workloads -n team-a -o yaml` shows the reason. | Check `kubectl get workloads -n <ns>` first. Confirm the LocalQueue exists. Check which ClusterQueue the job uses, and how many borrowed GPUs it holds. |
| 2 | Workload borrows preemptible quota in flavor 1 while flavor 2 has free nominal quota | The ClusterQueue has `gpu-nvlink-infiniband` (16 of 16 used, borrowable in the cohort) and `gpu-standard-ethernet` (0 of 32 used). A batch job is admitted into the first flavor by borrowing, and it is preempted 10 minutes later when the lender reclaims its quota. | Under `whenCanBorrow: MayStopSearch`, Kueue borrows as soon as borrowing is possible in the first flavor. It does not check whether the next flavor has free nominal quota. | Set `flavorFungibility.whenCanBorrow: TryNextFlavor` on the ClusterQueue. Then Kueue uses all free nominal quota across acceptable flavors before it borrows from the cohort. |
| 3 | A PodGroup cycles from Reserve to Rejected every 300 seconds | Three of four pods in `llm-training-group` pass Filter and Score, wait 300 seconds in `WaitOnPermit`, and are rejected with Unreserve. The fourth pod fails node affinity or topology filters. | Permit gate timeout (`scheduleTimeoutSeconds: 300`). The cluster has no fourth node that matches the pod's selector, taint or resource needs, so the group holds three nodes for 5 minutes on each retry. | Check the FailedScheduling event on the fourth pod (`llm-training-3`). Or put Kueue ResourceFlavor checks in front of the PodGroup, so the group is not released until four matching nodes exist. |
| 4 | An evicted Volcano worker leaves 7 sibling pods hanging until NCCL times out | One node reboots under an 8-pod Volcano training job. The evicted pod is not recreated as a full gang reset, so the other 7 pods hang in AllReduce. | The Volcano Job spec has no `PodEvicted` to `RestartJob` policy, and no `PodFailed` policy. | Add `event: PodEvicted` and `event: PodFailed`, each with `action: RestartJob`, to `VolcanoJob.spec.policies`. A single-rank failure then restarts the whole gang. |
| 5 | Adding a 4th etcd node to replace a dead 3rd node crashes the control plane | In a 3-node etcd cluster (`etcd-0`, `etcd-1`, `etcd-2`), `etcd-2` has died, so 2 of 3 are healthy and the quorum of 2 holds. An operator adds `etcd-3` before removing `etcd-2`. During state sync, `etcd-1` restarts, and the API server goes down with `raft: lost quorum`. | The even-node quorum trap. Adding `etcd-3` first makes the cluster 4 nodes, so the required quorum rises from 2 to 3 (`4 // 2 + 1 = 3`). With `etcd-2` dead, a blip on one of the three remaining nodes leaves only 2 live nodes, which is below 3. | Run `etcdctl member remove <dead-member-id>` first, which brings the cluster from 3 members to 2. Then add the replacement as the third member. |
| 6 | Kueue admits a job, but its pods never become Ready | The workload shows admitted, yet the pods stay pending or unready. The queue behind it grows. | Quota counts admitted requests, not node health. Cordoned or NotReady nodes still count in the quota. | Enable `waitForPodsReady`, so Kueue requeues the job after a timeout. Compare the quota with the number of healthy nodes. |
| 7 | API requests time out during a large batch submission, and kubectl hangs | Commands to kube-apiserver are slow. The 429 or too-many-requests responses rise, and scheduling falls behind. | Batch traffic floods the API priority level that the control plane shares with other work. The APF queues fill up. | Route AI batch traffic to a dedicated PriorityLevelConfiguration, such as `ai-workload-level`, with shuffle sharding. Watch the four control-plane metrics. |
| 8 | etcd disk latency rises, and the scheduler starts to time out | The fsync duration for the write-ahead log climbs. Leader changes follow, and gang timeouts start to misfire. | Slow disks under etcd, usually shared storage or a busy node. | Move etcd to dedicated low-latency NVMe. Check `etcd_disk_wal_fsync_duration_seconds` on each member. |

Two habits help when you work through these rows. First, write down the symptom exactly as you see it, including the reason string or the event message. A vague note such as "the job is stuck" hides which layer owns the problem. Second, check the layer that owns the symptom before you touch anything else. Restarting pods does not fix a suspended Workload. Editing a flavor does not fix a Volcano policy. Matching the symptom to the layer saves you from fixing the wrong thing.

The numbered list below covers more failures from this part.

1. A PyTorchJob has no pods and no error. Kueue holds it. Check the workloads first, not the pods.
2. A job lands on the fast tier, then gets preempted. The fungibility setting lets it borrow too early. Compare the fungibility setting with the free nominal quota in the other flavor.
3. A Volcano gang stalls after one eviction. Only a RestartJob policy tears down the surviving pods. Read the Volcano Job policies.
4. A new etcd member makes the control plane unstable. The member was added before the dead one was removed. Run `etcdctl member remove` first.
5. A job waits in the queue, although the cluster has idle nodes. Those nodes may be cordoned or NotReady, so the quota math does not match the healthy capacity.
6. The apiserver rejects requests from the batch controllers. The APF queues for AI workloads are full. Check the PriorityLevelConfiguration and its queue length.

### Hands-on exercises

Work these in order. Each one gives the inputs you need. Use the values exactly as written. The cases were also checked in a local simulation that uses only the Python standard library, and all 25 checks passed. You do not need any code to work the exercises. Do the arithmetic by hand first.

Start with the Permit gate. Use min_member 4 and a timeout of 300 seconds. Case (a) is 3 pods waiting for 120 seconds. Case (b) is 3 pods waiting for 305 seconds. Case (c) is 4 pods arriving at 40 seconds. Case (a) waits, because 120 seconds is inside the window. Case (b) is rejected, and Unreserve runs. Case (c) succeeds, and all four pods bind.

Next, test the flavor choice. The first flavor has nominal quota 16, all 16 used, and 8 borrowable GPUs in the cohort. The second flavor has nominal quota 32 and none used. For an 8-GPU job under `TryNextFlavor`, the job lands in the second flavor on free nominal quota, and it does not borrow. Under `MayStopSearch`, the job borrows 8 GPUs in the first flavor and stops looking.

Then trace the cohort case. Team A has nominal quota 10 and borrowing limit 22, so its ceiling is 32. Team A is using 28 GPUs, which is 10 nominal and 18 borrowed. Four borrowable GPUs remain. When Team B submits an 8-GPU job under `reclaimWithinCohort: Any`, Team A's borrowed workload is preempted, no matter its priority. Next, Team A submits an 8-GPU job at priority 10000 while a priority-100 experimental job runs in the same queue. The total would be 36, which is above 32. So the experimental job is preempted to make room.

Then explain the Volcano policy. An 8-pod gang has `event: PodEvicted` set to `action: RestartJob`. When one worker is evicted, the controller tears down the 7 survivors, and the job goes into a Restarting state with zero active pods. It restarts the whole gang, rather than one container, because a gang is only useful when every rank is alive.

Finally, compute the quorum and the buffer. The quorum is 2 for 3 nodes, 3 for 4 nodes, 3 for 5 nodes and 4 for 7 nodes. The APF buffer is 100 queues times 200 requests, which is 20,000 requests.

```text
Exercise Input Parameters:
- Exercise 1: min_member=4, schedule_timeout_seconds=300; cases: (a) 3 Pods at 120s, (b) 3 Pods at 305s, (c) 4 Pods at 40s.
- Exercise 2: gpu-nvlink-infiniband (nominal_quota=16, used_nominal=16, cohort_borrowable_free=8, borrowing_limit=8); gpu-standard-ethernet (nominal_quota=32, used_nominal=0).
- Exercise 3 & 4: nominalQuota=10, borrowingLimit=22 (32 max effective GPUs), active=28 GPUs, new job=8 GPUs (28 + 8 = 36 > 32), priority 10000 vs 100.
- Exercise 5: minAvailable=8, replicas=8, 1 Pod evicted -> RestartJob tears down 7 survivors (active_pods=0, job_state="Restarting").
- Exercise 6: etcd nodes = 3, 4, 5, 7; APF queue capacity with 50 shares, 100 queues, hand size 5 and queue length 200 -> 20,000 buffered requests.
```

### Checkpoint questions (part 6.20)

The questions below help you test yourself. Try each one before you open the answer.

<details>
<summary>1. What are the two cycles of the Kubernetes scheduling framework, and why is the scheduling cycle serialized while the binding cycle runs concurrently?</summary>

The scheduling cycle runs QueueSort, PreFilter, Filter, PostFilter, PreScore, Score, Reserve and Permit one pod at a time. Running it one pod at a time means you never see two pods claim the same GPU in the scheduler's memory at once. After Reserve and Permit approve a pod, the binding cycle runs PreBind, Bind and PostBind in parallel tasks. That keeps API server network delay from blocking the scheduling loop.
</details>

<details>
<summary>2. How do the Reserve, Permit and Unreserve extension points work together in the Coscheduling PodGroup plugin?</summary>

Reserve holds a pod's chosen GPUs in memory once the pod passes Filter and Score. For a PodGroup with `minMember: 4`, Permit then returns Wait and parks each pod in `WaitOnPermit` for up to 300 seconds. If the 4th pod arrives in time, Permit approves all 4 pods together, so they bind. If 300 seconds pass with fewer than 4 pods, Permit rejects the group, and Unreserve runs on every held pod to free their GPUs at once.
</details>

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
<summary>6. In the Generative AI on Kubernetes book (Example 7-7), what is the difference between MayStopSearch and TryNextFlavor?</summary>

Suppose the first listed ResourceFlavor, `gpu-nvlink-infiniband` with nominal quota 16, is fully used (16 of 16), but it can borrow from the cohort. The second flavor, `gpu-standard-ethernet` with nominal quota 32, has free nominal quota. Under the MayStopSearch setting described in the source, Kueue borrows in the first flavor and stops searching. Under TryNextFlavor, Kueue checks the next flavor first, so the workload uses non-preemptible nominal quota in the fallback flavor before it borrows.
</details>

<details>
<summary>7. How does Kueue steer a PyTorchJob onto H100 nodes with NVLink and InfiniBand, without the data scientist writing nodeSelector rules in the PyTorchJob YAML?</summary>

The platform administrator defines the labels `gpu-interconnect: nvlink`, `network-fabric: infiniband` and `gpu-type: nvidia-h100` in the `gpu-nvlink-infiniband` ResourceFlavor. The data scientist only adds `kueue.x-k8s.io/queue-name: team-queue` to the PyTorchJob. When Kueue admits the Workload into that flavor, it injects those node labels as nodeSelector terms into the job's pod templates. The data scientist never writes those rules.
</details>

<details>
<summary>8. What is the difference between Kueue's reclaimWithinCohort: Any and withinClusterQueue: LowerPriority preemption settings?</summary>

`reclaimWithinCohort: Any` lets a ClusterQueue such as Team B take back its guaranteed nominal quota when that quota is lent out in the cohort. It can preempt the borrower's workloads regardless of priority, so Team B can always get its baseline capacity back. `withinClusterQueue: LowerPriority` works differently. A new high-priority workload with value 10000 can preempt a lower-priority workload inside the same ClusterQueue.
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
<summary>11. How does the Volcano architecture differ from the Kueue architecture?</summary>

Kueue is a lightweight Kubernetes SIG Scheduling controller. It works only as a job-level admission and queue manager, and it hands pod-to-node scheduling to kube-scheduler or another scheduler. Volcano is a monolithic CNCF batch scheduler. It replaces kube-scheduler when you set `schedulerName: volcano`. It bundles its own Job, PodGroup and Queue custom resources, with gang scheduling, Dominant Resource Fairness sharing, backfill and topology scoring, in one program.
</details>

<details>
<summary>12. In a Volcano Job, what do minAvailable: 8 and the PodEvicted to RestartJob policy accomplish?</summary>

`minAvailable: 8` tells volcano-scheduler not to bind any pods of the job unless at least 8 pods can be placed at the same time. The `event: PodEvicted` policy with `action: RestartJob` tells the Volcano controller to tear down all remaining pods if any pod in the running gang is evicted. Volcano then restarts the whole 8-pod gang, rather than leaving 7 pods stuck in a broken NCCL ring. Without the policy, you can end up with exactly that.
</details>

<details>
<summary>13. Why do many production AI platforms layer Kueue on top of Volcano or NVIDIA KAI Scheduler, instead of using only one tool?</summary>

Layering splits the work between two tiers. Kueue supplies multi-tenant ClusterQueue and LocalQueue governance, cohort borrowing, and ResourceFlavor routing. It keeps unadmitted jobs suspended, so they create zero pending pods in etcd. Once Kueue unsuspends a job, Volcano or NVIDIA KAI Scheduler performs the low-level atomic gang binding and NVLink or InfiniBand topology placement.
</details>

<details>
<summary>14. Why is ClusterQueue quota admission alone not always proof that 64 physical GPUs are ready on nodes, and which Kueue feature closes that gap?</summary>

Quota accounting in `cluster-queue-h100` counts admitted requests against `nominalQuota: 128`. For example, if 2 nodes with 16 GPUs each are cordoned or NotReady, the quota can still show 64 GPUs free, yet the physical nodes cannot schedule all 8 pods. Enabling `waitForPodsReady` closes that gap. If an admitted job's pods do not become Ready within a timeout, Kueue suspends and requeues the workload, so it does not block the queue indefinitely.
</details>

<details>
<summary>15. Why is a 4-node etcd cluster discouraged compared with a 3-node or 5-node cluster?</summary>

Raft consensus needs a strict majority of `(N // 2) + 1` nodes. A 3-node cluster has quorum 2 and tolerates 1 failure. A 4-node cluster has quorum 3 and also tolerates only 1 failure. A 5-node cluster has quorum 3 and tolerates 2 failures. The 4-node layout adds replication overhead and raises the quorum from 2 to 3, without adding any fault tolerance.
</details>

<details>
<summary>16. In a 3-node etcd cluster where 1 node has failed permanently, why must you run etcdctl member remove before adding the replacement node?</summary>

While 1 of 3 nodes is dead, the 2 remaining nodes still hold the quorum of 2. If you add a new fourth member before removing the dead one, the cluster has 4 members and needs quorum 3, but only 3 nodes are alive. If one existing node blips during snapshot transfer, only 2 nodes remain, which loses quorum and crashes the control plane. So remove the dead member with `etcdctl member remove` first.
</details>

<details>
<summary>17. What happens if a multi-AZ 3-node etcd cluster, with two nodes in AZ-A and one node in AZ-B, suffers a network partition between the two zones?</summary>

The AZ-A side holds 2 of the 3 nodes, so it keeps quorum, since 2 is at least 2. It keeps or elects a Raft leader and continues to serve all Kubernetes API reads and writes. The AZ-B side holds only 1 node, which is below quorum, since 1 is less than 2. It loses quorum at once and rejects all writes, and linearizable reads, until the partition heals.
</details>

<details>
<summary>18. Which four Prometheus metrics does the source's control-plane section highlight for monitoring kube-apiserver, etcd and kube-scheduler health under AI batch load?</summary>

Platform teams monitor `apiserver_request_total` for request volume, `apiserver_request_duration_seconds` for API latency, `etcd_disk_wal_fsync_duration_seconds` for write-ahead log fsync latency, and `scheduler_scheduling_algorithm_duration_seconds` for scheduling cycle latency. Spikes in etcd WAL fsync latency above a few milliseconds can cause Raft leader losses and scheduler binding timeouts.
</details>

<details>
<summary>19. In the API Priority and Fairness PriorityLevelConfiguration, what do nominalConcurrencyShares: 50, queues: 100, handSize: 5 and queueLengthLimit: 200 configure?</summary>

Setting 50 nominal concurrency shares defines the relative share of concurrent kube-apiserver execution seats for `ai-workload-level`. Setting 100 queues and a queue length limit of 200 creates 100 queues that each hold up to 200 waiting requests, for a total buffer of 20,000 requests. Setting `handSize: 5` uses shuffle sharding. It hashes each user flow into 5 of the 100 queues, so one runaway tenant can fill at most 5% of the queues.
</details>

<details>
<summary>20. When Kubeflow Trainer's TrainJob API is used with Kueue or KAI Scheduler, where do schedulerName, network annotations and NCCL environment variables go, compared with the queue-name label?</summary>

The data scientist applies the `kueue.x-k8s.io/queue-name` label to the TrainJob metadata. The platform administrator sets the low-level pod settings in the ClusterTrainingRuntime or TrainingRuntime template, which generates the underlying JobSet pods. That template holds `schedulerName`, the Multus network annotations and the `NCCL_*` environment variables.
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

#### Dissecting the Kubeflow PyTorchJob controller

The Kubeflow Training Operator provides the PyTorchJob custom resource. It automates distributed PyTorch setup on Kubernetes. Suppose an engineer submits a PyTorchJob with one Master replica and three Worker replicas. Before training starts, the controller runs a four-step setup. Each step hands a piece of the job to the next, so a failure at any step leaves the others incomplete.

```mermaid
flowchart TD
    CR["1. User submits PyTorchJob CR (Master: 1, Worker: 3)"] --> Ctrl["Kubeflow PyTorchJob Controller"]
    Ctrl --> DNS["2. Creates Headless Service (llm-training-master-0.llm-training.<ns>.svc.cluster.local)"]
    Ctrl --> Env["3. Injects MASTER_ADDR, MASTER_PORT, WORLD_SIZE=4, and RANK=0..3 into Pods"]
    Ctrl --> Gang["4. Creates PodGroup / Coordinates with Kueue or KAI Scheduler"]
    DNS --> Rendezvous["All 4 Pods resolve master-0 via CoreDNS & complete c10d / NCCL Rendezvous"]
    Env --> Rendezvous
    Gang --> Rendezvous
```

The diagram shows the setup tasks that all lead into the rendezvous, where the four pods connect. A rendezvous is the meeting point where every worker checks in, so each one learns who else is present. Read the three arrows into the rendezvous as three ingredients. The DNS name tells each pod where to call. The environment variables tell it who it is. The gang rule tells it when everyone is ready.

First, the controller reads `spec.pytorchReplicaSpecs` and finds the Master role and the Worker role. The single Master replica always acts as rank 0. It hosts the TCP rendezvous store, and it also trains on its GPUs next to the three Workers. A TCP rendezvous store is a small server that workers contact at startup to find each other.

Second, the controller creates a Kubernetes Headless Service with `clusterIP: None` for the job. Setting `clusterIP: None` makes the Service headless. CoreDNS then returns the pod addresses directly, instead of one virtual address. As soon as the Master pod has an IP address, every Worker can resolve it through CoreDNS.

Third, the controller injects `MASTER_ADDR`, `MASTER_PORT`, `WORLD_SIZE` and `RANK` into every container. PyTorch can then set up its process group with no manual bash scripting. A process group is the set of workers that will talk to each other during training. Every container gets the same address and port, and each one gets its own rank.

Fourth, when the Master pod exits with code zero, the controller marks the whole PyTorchJob as Succeeded. If any pod fails, the controller applies the configured `restartPolicy`. It also works with Kueue, Volcano or the KAI Scheduler to restart the gang cleanly. The restart policy says whether a failed pod is recreated. The gang scheduler makes sure the recreated group starts together.

The table shows what each pod receives. Check each row against the others. `RANK` is the only injected value that changes from pod to pod. Everything else is shared, so every worker agrees on where the coordinator lives and how big the group is.

| Injected variable or resource | Master pod (`llm-training-master-0`) | Worker pods (`llm-training-worker-0..2`) | Purpose in PyTorch rendezvous |
|---|---|---|---|
| Headless Service DNS | `llm-training-master-0.llm-training.<ns>.svc.cluster.local` | Resolves `master-0` through CoreDNS | Gives a stable DNS record for rank 0 (`clusterIP: None`) |
| `MASTER_ADDR` | `llm-training-master-0` | `llm-training-master-0` | Target hostname for the c10d TCPStore rendezvous |
| `MASTER_PORT` | `23456` | `23456` | Target TCP port for the c10d rendezvous barrier |
| `WORLD_SIZE` | `"4"` | `"4"` | Total number of participating nodes or processes in the gang |
| `RANK` | `"0"` | `"1"`, `"2"`, `"3"` | Unique integer rank assigned to each pod |

Every Worker depends on the Master's DNS name and on its own `RANK`. If a PyTorchJob stalls, check those two values first. A wrong DNS name makes every Worker wait for a coordinator it cannot find. A wrong rank makes two pods claim the same slot, and the rendezvous never completes.

### 2. Kubeflow Trainer v2, JobSet and PEFT/LoRA

Picture a data scientist with a working training script on a laptop. They want the same run on the cluster by tomorrow morning. The cluster asks for a Kubernetes manifest, a container image with the right CUDA version, and a scheduler name. CUDA is NVIDIA's programming platform for GPUs. A container image bundles the libraries a program needs. PyTorchJob has been the standard Kubernetes training controller for years. Even so, data scientists still struggle to write complex Kubernetes YAML, and they still have to rebuild Docker images for every code change. Kubeflow Trainer v2 solves this. It separates the cluster infrastructure template from the Python training code. Then it compiles both into a Kubernetes JobSet.

#### Why JobSet is the unified batch building block

A native batch Job in Indexed mode gives each identical pod a completion index, so the pods can tell themselves apart. It cannot coordinate several different pod templates under one network and failure boundary. Complex AI pipelines often need a dataset initializer, a parameter server or leader, and a set of workers. A parameter server holds the shared model state that workers read and update. These jobs must start in order and fail together. A dataset initializer that is still downloading data should not let the trainer start early. A trainer that dies should not leave the initializer running alone.

JobSet is a standalone Kubernetes custom resource from SIG Apps. SIG Apps is the Kubernetes special interest group for application workloads. A JobSet manages a coordinated group of Indexed Jobs, defined under `spec.replicatedJobs`. Each entry in that list is one kind of child Job. Each child can run a different container and a different number of replicas.

JobSet creates one shared headless Service across all the child `replicatedJobs`. Every pod gets a fixed DNS hostname that follows the pattern `<jobset>-<replicatedJob>-<jobIndex>-<podIndex>.<subdomain>`. The pattern is built from the names you chose, so you can work out a pod's address from its role and index. JobSet also sets the startup order, so an initializer finishes before the trainer nodes launch.

JobSet also treats the whole set as one failure domain. A failure domain is the boundary that a failure can spread across. If any child Job fails beyond its backoff limit, JobSet tears down and recreates all child `replicatedJobs` together. That keeps the ranks in step. Without it, one part of the job would restart while another part kept an old view of the group.

#### Kubeflow Trainer v2: separating the platform admin from the data scientist

Think about who edits what on a shared training cluster. The platform team owns the image, the scheduler setting and the network wiring. The data scientist owns the training function and its hyperparameters. A hyperparameter is a setting chosen before training, such as the learning rate or the number of epochs. Kubeflow Trainer v2 splits distributed training between those two personas. The controller then merges their artifacts into a JobSet at runtime.

```mermaid
flowchart LR
    Admin["Platform Admin creates ClusterTrainingRuntime (my-torch-distributed-runtime)"] --> Controller["Kubeflow Trainer Controller (v2.1.0)"]
    DS["Data Scientist runs Python SDK TrainerClient.train(CustomTrainer)"] --> TJ["Creates TrainJob CR (serialized Python func embedded)"]
    TJ --> Controller
    Controller -->|"Merges TrainJob + Runtime"| JS["Generates JobSet CR (replicatedJobs: node)"]
    JS --> K8sJobs["Creates Indexed Kubernetes Jobs & GPU Pods"]
```

The platform administrator defines a cluster-wide ClusterTrainingRuntime. A namespace-scoped TrainingRuntime does the same job for one namespace. The template sets the framework label, a curated CUDA container image, default multi-node policy settings and a JobSet template. It can also hold cluster-specific Kueue labels, scheduler names and Multus RDMA annotations. Multus is a meta-plugin that gives a pod extra network interfaces. RDMA annotations attach a fast network for GPU-to-GPU traffic.

Data scientists never write Kubernetes YAML. They use the Python `TrainerClient` with a `BuiltinTrainer`, such as TorchTune, or with a `CustomTrainer`. A `BuiltinTrainer` runs a training loop that already exists, and the user only sets options. A `CustomTrainer` wraps a self-contained Python training function. That function can use the Hugging Face TRL `SFTTrainer`, PEFT `LoraConfig` or DeepSpeed. TRL is the Hugging Face library for post-training. PEFT is its library for parameter-efficient methods.

When the data scientist calls `client.train`, the Kubeflow SDK serializes the Python function and embeds it in the TrainJob resource. Serializing means turning the function into bytes that can be stored in an object. At runtime, the base container image deserializes the function and runs it. So the image never has to be rebuilt. The image stays fixed, and only the function changes between runs.

The table lists each component with its persona and its key fields. Treat it as a map of who controls which part of the job. The first row is the platform's blueprint. The second row is the data scientist's request. The third row is a separate family that serves other purposes.

| Kubeflow Trainer component | Persona | Key fields and values | Role in execution |
|---|---|---|---|
| ClusterTrainingRuntime (`trainer.kubeflow.org/v1alpha1`) | Platform administrator | `name: my-torch-distributed-runtime`, label `trainer.kubeflow.org/framework: torch` (supports `torch`, `deepspeed`, `mlx`, `mpi`), `mlPolicy.numNodes: 1`, `mlPolicy.torch: {}` (the process count per node is set on the TrainJob as `trainer.numProcPerNode`), `replicatedJobs: [{name: node}]`, label `trainer.kubeflow.org/trainjob-ancestor-step: trainer`, image `pytorch/pytorch:2.7.1-cuda12.8-cudnn9-runtime` | A reusable infrastructure blueprint that sets the images, the schedulers and the JobSet layout |
| TrainJob through `CustomTrainer` or `BuiltinTrainer` | Data scientist | `num_nodes=8`, `cpu: 4`, `memory: "64Gi"`, `nvidia.com/gpu: 1` (8 GPUs and 32 CPUs in total). `Llama-3.2-3B` on `openai/gsm8k` with `num_epochs: 3`, `learning_rate: 2.0e-4`, `checkpoint-100`. Or DeepSpeed with `dist_backend="nccl"` and `batch_size=16`. | Embeds the serialized Python function and the hyperparameters, with no container image rebuild |
| KubeRay RayJob versus Katib or Ray Tune | Platform or MLOps team | RayJob needs code baked into images or mounted from outside. Ray Tune and Kubeflow Katib run hyperparameter optimization, such as Population Based Training. | Separates post-training model customization from hyperparameter sweeps |

In short, the runtime controls the image, the scheduler and the JobSet layout. The TrainJob carries the function and its hyperparameters. KubeRay sits apart. RayJob needs code baked into images or mounted from outside, while Ray Tune and Katib handle hyperparameter sweeps. KubeRay is the Kubernetes operator for Ray, the distributed Python framework. Katib is the Kubeflow component for automated tuning. Each tool answers a different question, so choose by the question you are asking.

#### Full fine-tuning versus parameter-efficient fine-tuning on Kubernetes

Imagine a team that wants a model to answer questions in its own internal style. It has a few hundred good examples and a budget for one modest group of GPUs. Training a foundation model from scratch across thousands of GPUs is too costly for most enterprise teams. A foundation model is a large base model trained on general data. Knowing where customization fits in the lifecycle helps architects size their GPU clusters.

The LLM creation pipeline has three phases. Pre-training runs for weeks across thousands of GPUs on raw text, and it produces a base model. Alignment teaches safety and task limits, using reinforcement learning from human feedback (RLHF), Direct Preference Optimization (DPO), Group Relative Policy Optimization (GRPO), or IBM InstructLab. These are three ways of teaching a model from preference signals, and InstructLab is an IBM approach that uses structured instruction data. The alignment stage sets the rules a model must keep. Post-training, also called model customization, then specializes an aligned model, or a Small Language Model (SLM), for a domain task. An SLM is a compact model that is cheap to run.

When you customize a model on Kubernetes, the choice between full fine-tuning and LoRA changes the storage and GPU memory footprint a great deal. Full Supervised Fine-Tuning (SFT) updates every weight in the model. LoRA freezes the base weights and trains two small matrices beside each layer. Two variants matter here. X-LoRA is for Mixture-of-Experts models, which route each input to a few specialist sub-networks. QLoRA is for 4-bit quantized tuning, which stores the frozen base model in a very compact form. Inside the training container, kernel libraries such as FlashAttention and Liger Kernel cut the use of GPU high-bandwidth memory (HBM), the fast memory on each GPU. A kernel library replaces slow generic operations with fused, faster versions.

The table compares the two approaches on the things that drive cost.

| Dimension | Full supervised fine-tuning (SFT) | PEFT with LoRA |
|---|---|---|
| Parameters modified | 100% of model weights updated | `< 1%` of model weights. For example, 0.8% of an 8B model is 64.0M parameters in the low-rank matrices A and B. |
| Labeled dataset size | 100,000 or more labeled input-output examples | 100 to 1,000 labeled examples (SLMs span 8B to 16B parameters) |
| Training duration and hardware | Days to weeks across large multi-node GPU groups. Risks catastrophic forgetting. | Hours on a small GPU group, for example 8 nodes with 1 GPU per node |
| Checkpoint or adapter size | 100% of the base model size for each variant | 1% to 10% of the base model size for each adapter. Can be merged offline for testing with `model.merge_and_unload()`. |
| Serving footprint for 10 variants | 10.0x the base model GPU memory, because there are 10 full models | 1.5x the base model GPU memory, from 1 frozen base model plus 10 adapters of 5% each. That is a 6.67x memory saving. |

Take the first row as an example. 0.8% of an 8B model is 64.0M parameters, and those sit in the low-rank matrices A and B. In the last row, ten full models need 10.0x the base model GPU memory. One frozen base model with ten 5% adapters needs 1.5x. Dividing 10.0 by 1.5 gives about 6.67, which matches the savings ratio in the table.

Catastrophic forgetting is the risk in the full fine-tuning column. The model loses general skills it had before, because the update overwrote them. LoRA leaves the base weights untouched, so the general skills stay in place. That is one reason teams with small datasets reach for it first.

Count your labeled examples first. Then compare the count with the 100 to 1,000 range that LoRA needs. If you have far fewer than 100 examples, neither approach is a good start, and a better prompt may be enough. If you have more than 100,000, full fine-tuning becomes a real option to weigh.

#### When training is the right tool

Platform teams should not start a multi-node training job when a lighter pattern meets the need. The lightest option needs no job at all. A better system prompt changes no weights and uses no training GPUs, so try it before you submit a TrainJob. A prompt is the instruction and context that you send with each request. It can often move a model most of the way to the behavior you want.

Training earns its cost when the model must learn domain rules, or a fixed output format that prompts cannot hold. A compact model tuned with LoRA is then the usual first step. Another option is a smaller model distilled from a larger teacher. Distillation trains a small student model to copy the outputs of a larger teacher. Multi-step alignment pipelines such as DPO, GRPO and InstructLab map well to JobSet, because each step is a group of pods with its own start order. A step that must run before another is exactly what JobSet's startup ordering is for.

Before you submit a TrainJob, write down why a prompt change was not enough. A short written reason makes the decision reviewable. It also stops a team from paying for training that a prompt would have solved.

#### End-to-end Kubeflow ecosystem integration

In a production platform, training is one stage of a larger chain. TrainJob and PyTorchJob form the compute stage of a four-component Kubeflow lifecycle. Each component hands its output to the next. The notebook prepares the code, the trainer runs it, the pipeline repeats it on a schedule, and the registry records what came out.

- Kubeflow Notebooks provides web-based Jupyter pods, where data scientists prototype their `SFTTrainer` and `LoraConfig` functions interactively. Inside a notebook, engineers can use `%load_ext yamlmagic` with `%%yaml training_config` to manage hyperparameters cleanly. A magic command is a notebook shortcut that runs a special action on a cell.
- Kubeflow Trainer runs the distributed fine-tuning job across GPU nodes through JobSet. It writes periodic adapter checkpoints, such as `/opt/app-root/Meta-Llama-3.1-8B-Instruct/checkpoint-100/`, to shared ReadWriteMany storage. It streams metrics to TensorBoard, MLflow or Weights and Biases while it trains. Those are common dashboards for watching a training run.
- Kubeflow Pipelines turns the notebook or the Python `TrainerClient` script into a repeatable directed acyclic graph (DAG). A DAG is a set of steps with arrows between them and no loops. A DAG suits scheduled retraining and evaluation.
- Kubeflow Model Registry catalogs the resulting LoRA adapter or merged model checkpoint. It records lineage, hyperparameters and evaluation metrics. Lineage records where an artifact came from. The registry then hands the versioned artifact to KServe or LeaderWorkerSet for production inference.

Treat the four components together, because each one hands its output to the next. If the registry has no record of a checkpoint, you cannot say which data and settings produced the model that runs in production.

### 3. LeaderWorkerSet for multi-node inference and the MPIJob operator

PyTorchJob and JobSet are built for batch training jobs that run to completion and exit. LLM inference is different. It is a long-running service behind a Kubernetes Service or a Gateway API Inference Extension. A Gateway API Inference Extension is an add-on that routes requests to model servers based on their load. Serving must stay up. A restart in the middle of a request is a visible outage.

#### LeaderWorkerSet for sharded multi-node inference

Suppose a model is too large for the memory of one eight-GPU node. One replica then has to span several nodes. The server uses tensor parallelism inside each node and pipeline parallelism across nodes. Tensor parallelism splits each layer's math across GPUs. Pipeline parallelism splits the stack of layers into stages on different nodes. Now suppose one model instance spans four nodes, and you want two replicas for high availability. A standard Deployment cannot manage the resulting eight pods as two four-pod groups. It has no idea which pods belong together.

```mermaid
flowchart TD
    LWS["LeaderWorkerSet (replicas: 2, size: 4)"] --> G0["Replica Group 0 (32 GPUs across 4 Nodes)"]
    LWS --> G1["Replica Group 1 (32 GPUs across 4 Nodes)"]
    subgraph G0["Replica Group 0 (Atomic Failure & Gang Domain)"]
        L0["Leader Pod 0 (Rank 0: vLLM / Ray Head / HTTP Ingress)"] --> W01["Worker Pod 0-1 (Rank 1)"]
        L0 --> W02["Worker Pod 0-2 (Rank 2)"]
        L0 --> W03["Worker Pod 0-3 (Rank 3)"]
    end
    subgraph G1["Replica Group 1 (Atomic Failure & Gang Domain)"]
        L1["Leader Pod 1 (Rank 0: vLLM / Ray Head / HTTP Ingress)"] --> W11["Worker Pod 1-1 (Rank 1)"]
        L1 --> W12["Worker Pod 1-2 (Rank 2)"]
        L1 --> W13["Worker Pod 1-3 (Rank 3)"]
    end
```

The diagram shows two replica groups. Each group has one leader and three workers, so each group holds four pods. Think of each group as one copy of the model, spread across four machines. The leader takes the requests, and the workers hold the rest of the model's shards.

LeaderWorkerSet (LWS) gives four things that neither a Deployment nor a StatefulSet can express for multi-node inference. The first is the grouping. The second is a restart rule for each group. The third is placement that keeps each group together on the network. The fourth is a Service that sees only the leaders.

1. It defines a two-level layout. `spec.replicas` sets the number of model replica groups. `spec.leaderWorkerTemplate.size` sets the number of pods inside each group. Each group holds one leader pod and `size` minus one worker pods.
2. It enforces per-group atomic restarts through `RecreateGroupOnPodRestart`. If one worker pod in Group 0 crashes, the missing shard makes that replica unusable. LWS tears down and recreates all pods in Group 0 together, while Group 1 keeps serving live traffic.
3. It coordinates per-group gang scheduling and topology placement with Kueue, Volcano and the KAI Scheduler. Each replica group is placed inside one InfiniBand leaf switch or one NVLink domain. Separate groups spread across failure domains. A leaf switch is the switch that connects a set of servers. An NVLink domain is the set of GPUs that share fast NVLink links.
4. It exposes a leader-only Service endpoint. Incoming HTTP or gRPC inference requests go only to the leader pods, which coordinate the distributed forward pass across their workers. gRPC is a remote procedure call protocol that many inference servers use next to HTTP.

The table works through one example, with two replicas of four pods each and eight GPUs per pod. Read the rows in order, because each one builds on the row above it. The first two rows give the shape of the deployment. The last row shows what a single failure costs.

| LeaderWorkerSet parameter | Example value | Computed cluster impact | Operational meaning |
|---|---|---|---|
| `spec.replicas` | `2` | 2 independent model replica groups | The scaling unit for traffic and high availability |
| `spec.leaderWorkerTemplate.size` | `4` | 1 leader pod and 3 worker pods per group (8 pods in total) | The number of nodes needed to hold one sharded model instance (175B or 405B parameters) |
| GPUs per pod (`nvidia.com/gpu`) | `8` | 32 GPUs per replica group, and 64 GPUs across 2 groups | A full-node GPU allocation for each pod |
| `restartPolicy: RecreateGroupOnPodRestart` | 1 pod fails in Group 0 | 4 pods restart in Group 0, and the surviving group (4 pods) stays online | Fault isolation. A single node reboot does not take down the whole service. |

Here is the arithmetic. Four pods with eight GPUs each give 32 GPUs per group. Two groups give 64 GPUs in total. If one pod fails in Group 0, four pods restart, and the four pods in the surviving group stay online. The failure costs half the capacity for a while, but the service keeps answering. That trade is the main point of the design.

When one model copy spans several pods, choose LeaderWorkerSet, because a Deployment cannot restart those pods as one group. If you use a Deployment anyway, a broken shard keeps receiving traffic. Users then see errors that look random. The restart rule turns a silent, partial failure into a clean recovery of the whole group.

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

### Commands and configurations that matter

#### 1. Installing Kubeflow Trainer and defining a ClusterTrainingRuntime

Before anyone submits a job, the platform administrator installs the Kubeflow Trainer controller and registers a ClusterTrainingRuntime. That gives data scientists a verified PyTorch and CUDA base image for distributed jobs. Think of this step as stocking the kitchen before the cooks arrive. The controller does the cooking, and the runtime is the pantry that every job draws from.

```bash
# Install Kubeflow Trainer v2.1.0 controller and built-in runtimes (untested here)
# The URL below is copied from the source notes. Check it against the Kubeflow Trainer install guide before use.
export VERSION=v2.1.0
export URL="https://github.com/kubeflow/trainer.git/manifests/overlays"
kubectl apply --server-side -k "${URL}/manager?ref=${VERSION}"
kubectl apply --server-side -k "${URL}/runtimes?ref=${VERSION}"
```

The first `kubectl apply` installs the controller. The second one installs the built-in runtimes. Both use the same version tag, so the controller and its runtimes stay in step. Server-side apply lets the API server track which fields each owner manages.

```yaml
# clustertrainingruntime-torch.yaml (book example 6-4, untested here)
apiVersion: trainer.kubeflow.org/v1alpha1
kind: ClusterTrainingRuntime
metadata:
  name: my-torch-distributed-runtime
  labels:
    trainer.kubeflow.org/framework: torch
spec:
  mlPolicy:
    numNodes: 1
    torch: {}
  template:
    spec:
      replicatedJobs:
        - name: node
          template:
            metadata:
              labels:
                trainer.kubeflow.org/trainjob-ancestor-step: trainer
            spec:
              template:
                spec:
                  containers:
                    - name: node
                      image: pytorch/pytorch:2.7.1-cuda12.8-cudnn9-runtime
```

As you read it, notice the framework label and the image line. The label marks this runtime as Torch. The image holds the PyTorch and CUDA base that the jobs run on. Its `numNodes: 1` value is different from the `num_nodes=8` request in the TrainJob example below. Keep both in mind when you read that example.

#### 2. Submitting an eight-node LoRA TrainJob through the Kubeflow Python SDK

Data scientists submit their training function from Python, using `TrainerClient` and `CustomTrainer`. The client serializes `my_custom_trainer` into the TrainJob resource and scales it across the requested nodes. From the data scientist's side, the whole cluster is one function call away.

```python
# submit_trainjob.py (book example 6-6, untested on live cluster)
from kubeflow.trainer import CustomTrainer, TrainerClient

client = TrainerClient()
torch_runtime = client.get_runtime("my-torch-distributed-runtime")

job_name = client.train(
    trainer=CustomTrainer(
        func=my_custom_trainer,
        func_args={"seed": 42, "learning_rate": 2.0e-4, "num_epochs": 3},
        num_nodes=8,
        resources_per_node={
            "cpu": 4,
            "memory": "64Gi",
            "nvidia.com/gpu": 1,
        },
    ),
    runtime=torch_runtime,
)
client.wait_for_job_status(name=job_name, status={"Running"})
```

The `num_nodes` and `resources_per_node` arguments set the size. This example asks for eight nodes, each with four CPUs, 64Gi of memory and one GPU. The `func_args` dictionary carries the hyperparameters into the function at runtime, so you can change them without touching the image. The last line waits until the job reaches the Running status. That is a useful check before you walk away.

#### 3. Deploying an MPIJob to run multi-node `all_reduce_perf`

Before a multi-day training run starts, infrastructure engineers run an MPIJob with `all_reduce_perf`. The benchmark checks that inter-node collective bandwidth matches the hardware specification. It answers a simple question: is the network as fast as the spec sheet says? If the answer is no, the team fixes the network before it spends days of GPU time.

```yaml
# mpijob-nccl-allreduce.yaml (from the source notes, untested here)
apiVersion: kubeflow.org/v2beta1
kind: MPIJob
metadata:
  name: mpi-nccl-test
spec:
  slotsPerWorker: 8
  runPolicy:
    cleanPodPolicy: Running
  mpiReplicaSpecs:
    Launcher:
      replicas: 1
      template:
        spec:
          containers:
            - name: mpi-launcher
              image: nvcr.io/nvidia/pytorch:24.08-py3
              command:
                - mpirun
                - -np
                - "16"
                - /opt/nccl-tests/build/all_reduce_perf
                - -b
                - "8"
                - -e
                - "128M"
                - -f
                - "2"
    Worker:
      replicas: 2
      template:
        spec:
          containers:
            - name: mpi-worker
              image: nvcr.io/nvidia/pytorch:24.08-py3
              resources:
                limits:
                  nvidia.com/gpu: 8
```

Only the Worker spec asks for GPUs. The Launcher spec runs on CPU alone. The `command` list is the exact `mpirun` line that the Launcher runs, split into one item per argument. The `-b`, `-e` and `-f` flags set the smallest message size, the largest message size and the step factor for the sweep.

#### 4. Deploying a LeaderWorkerSet for sharded multi-node LLM inference

This manifest deploys two replica groups of a four-node sharded vLLM server. Each pod gets eight GPUs, and a pod failure restarts its whole group. Read it in two halves. The top part sets the group shape and the restart rule. The bottom part describes the leader and worker containers.

```yaml
# lws-multinode-vllm.yaml (untested here)
apiVersion: leaderworkerset.x-k8s.io/v1
kind: LeaderWorkerSet
metadata:
  name: vllm-405b-serving
spec:
  replicas: 2
  leaderWorkerTemplate:
    size: 4
    restartPolicy: RecreateGroupOnPodRestart
    leaderTemplate:
      metadata:
        labels:
          role: leader
      spec:
        containers:
          - name: vllm-leader
            image: vllm/vllm-openai:latest
            resources:
              limits:
                nvidia.com/gpu: "8"
    workerTemplate:
      spec:
        containers:
          - name: vllm-worker
            image: vllm/vllm-openai:latest
            resources:
              limits:
                nvidia.com/gpu: "8"
```

The `restartPolicy` line sets `RecreateGroupOnPodRestart`, so a failure restarts the whole group rather than one pod. The `size` line sets how many pods make up one group. The `replicas` line sets how many groups run side by side. Both leader and worker ask for eight GPUs, because each pod in the group holds part of the model.

Apply the Trainer runtime before you ask data scientists to submit jobs, because their jobs depend on it. A TrainJob that names a missing runtime fails to start. The error can look like a problem with the job rather than with the platform. Publish the runtime first.

### How it fails

Picture an on-call page at night. The workers of a PyTorchJob show Running, and then they crash after logging a timeout. A misconfigured multi-node controller can fail in several visible ways. Jobs can hang at startup barriers, crash while Python functions are deserialized, or waste idle GPU nodes. The table maps each symptom to its root cause boundary and its fix. Read each symptom as a question you can ask the cluster. The row tells you which layer to check next.

| # | Failure mode | Exact symptom and command evidence | Root cause boundary | Fix |
|---|---|---|---|---|
| 1 | PyTorchJob workers fail with `c10d::socketTimeout` or `Name or service not known` for `MASTER_ADDR` | Worker pods show Running, then crash after logging `connect() timed out` or `gaierror: Name or service not known` for `<job>-master-0`. | Headless Service, CoreDNS or a pending `master-0`. Either `master-0` is stuck in Pending because gang scheduling is off, or a NetworkPolicy blocks DNS on port 53 or the `MASTER_PORT` (`23456`). | Turn on gang scheduling with PodGroup, Kueue or KAI, so workers never start before `master-0`. Allow DNS on port 53, and allow TCP traffic inside the job. |
| 2 | A Kubeflow Trainer TrainJob fails at once with `ModuleNotFoundError` or `PicklingError` | TrainJob pods start from the ClusterTrainingRuntime image, then exit with code 1 during function deserialization. The message says `ModuleNotFoundError` or `AttributeError: Can't pickle local object`. | The SDK serialization boundary. `my_custom_trainer` imported packages outside the function body, used outer closures, or needed a library that is missing from `pytorch:2.7.1-cuda12.8-cudnn9-runtime`. | Keep every Python `import` inside `def my_custom_trainer(**kwargs):`. Pass parameters through `func_args`. Put the required libraries into the runtime image. |
| 3 | The MPIJob Launcher hangs, or shows `Permission denied (publickey)` | `mpi-nccl-test-launcher` starts `mpirun -np 16`, then hangs. Or it exits with `ssh: connect to host mpi-nccl-test-worker-0 port 22: Connection refused` or `Permission denied`. | The Worker's sshd or SecurityContext. The worker image has no OpenSSH server, the process runs as a non-root user that cannot bind port 22, or a NetworkPolicy blocks port 22. | Make sure the worker image runs sshd on the configured port. Check that the mounted SSH Secret has `0600` permissions. Allow SSH inside the job, and allow the ephemeral MPI ports. |
| 4 | A Launcher with `nvidia.com/gpu: 8` wastes a whole 8-GPU node | A 2-worker (16-GPU) MPIJob stays Pending on a 2-node cluster with `Insufficient nvidia.com/gpu`. Or it uses 24 GPUs across 3 nodes, with 8 GPUs at 0% use. | The Launcher and Worker spec mismatch. The engineer copied `nvidia.com/gpu: 8` into `mpiReplicaSpecs.Launcher`, but the Launcher only runs `mpirun` over SSH and uses 0 GPUs. | Request `nvidia.com/gpu: 8` only under `mpiReplicaSpecs.Worker`. Give the Launcher CPU and memory only, for example `cpu: "2"` and `memory: "4Gi"`. |
| 5 | Every worker in a PyTorchJob reports rank 0, or two pods share a rank | The rendezvous never completes. Logs show duplicate ranks, or the job waits for a peer that never checks in. | The injected `RANK` values are wrong. This can follow a manual edit of the pod spec. | Compare `RANK` and `WORLD_SIZE` in each pod. Do not hand-edit injected values. Recreate the job through the operator. |
| 6 | A TrainJob shows no pods and reports a missing runtime | The TrainJob does not start, and its event names a runtime that the cluster does not have. | The runtime was not applied first. The data scientist's job depends on a ClusterTrainingRuntime that does not exist yet. | Apply the ClusterTrainingRuntime before the job. Check the runtime name in the TrainJob against `kubectl get` output for ClusterTrainingRuntime objects. |
| 7 | A LeaderWorkerSet group keeps restarting, and users see errors | One pod in a group fails again and again. Each failure restarts the whole group, so the service has a gap every time. | A bad image, a bad shard, or a GPU that fails on one node. The group restart works as designed, but the cause is not fixed. | Look at the logs of the failing pod to find the root cause. Check the GPU health on that node. Do not raise the restart count to hide the failure. |
| 8 | Pods keep GPUs after the MPI work has finished | The Launcher has exited with code 0, but the Worker pods stay Running and hold their GPUs. | `cleanPodPolicy` is not set to `Running` in `runPolicy`, so the controller does not clean up the Workers. | Set `runPolicy.cleanPodPolicy: Running` in the MPIJob. Then check that the Worker pods end after the Launcher exits. |
| 9 | A JobSet child Job fails, and the whole set restarts | One child Job reaches its backoff limit. The other child Jobs restart too, even though they did not fail on their own. | This is JobSet's single failure domain at work. Any child failure beyond its backoff limit recreates all child `replicatedJobs` together. | Read the failing child's logs first. Set the backoff limit to suit your job. Expect the whole set to restart, because the ranks must stay in step. |
| 10 | A training run starts with a dataset that is still downloading | The trainer begins before the data is ready, and it fails at the first read. | The startup order is missing. The trainer job did not wait for the dataset initializer. | Put the initializer and the trainer in one JobSet, with the startup order set between them. |

The numbered list below covers more failures from this part.

1. Worker pods crash after a timeout. The master address does not resolve. Check the headless Service, the DNS path and the port, then turn on gang scheduling.
2. A TrainJob exits at once with a pickling error. The function used something from outside its body. Move the imports inside the function.
3. An MPI launch hangs at the SSH step. The Worker has no sshd, or the key permissions are wrong. Check the Worker image and the Secret mode.
4. A GPU node sits idle, and the bill grows. The Launcher asked for GPUs. Remove the GPU request from the Launcher.
5. A LeaderWorkerSet group restarts again and again. The restart works, but the root cause is still there. Find the failing pod's logs and the node's GPU health.
6. Worker pods keep running after the Launcher exits. `cleanPodPolicy` is missing. Set it to `Running`.

The first two rows are about getting the job started. The later rows are about keeping it correct once it runs. A job that never starts rarely needs a change to its training code.

### Hands-on exercises

Work these in order. Each one gives the inputs you need. The cases were also checked in a local simulation that uses only the Python standard library, and all 25 checks passed. You do not need any code to work the exercises. Do the arithmetic by hand first.

Start with the PyTorchJob environment. Take one Master, three Workers and port 23456, for a job named `llm-training` in the namespace `ml-team-a`. The Master pod is `llm-training-master-0`, with rank 0. The world size is 4 for every pod. The master address is `llm-training-master-0`. The third Worker is `llm-training-worker-2`, with rank 3. Its world size is 4, and its master address is the same.

Next, merge the TrainJob with the runtime. An eight-node TrainJob merged with `my-torch-distributed-runtime` produces a JobSet, because Kubeflow Trainer generates a JobSet from the two inputs. The request is 8 nodes with 1 GPU and 4 CPUs each. That is 8 GPUs and 32 CPUs in total. A code change does not force a rebuild of the image, because the function is embedded in the TrainJob.

Then compare the two fine-tuning costs. For an 8B base model, LoRA tunes 0.8% of the weights. That is 64.0M parameters. Each adapter is 5% of the base model size. Ten variants on one frozen base need 1.5x base memory. Ten full models need 10.0x. The saving is about 6.67x.

Then check the LeaderWorkerSet failure. Two replicas of size four, with eight GPUs per pod, give 8 pods and 64 GPUs in total. Each replica group has 32 GPUs. If one pod in Group 0 fails, the four pods of Group 0 restart. Group 1 keeps serving during recovery.

Next, build the MPIJob spec. For two Workers with eight slots each, the hostfile has two lines, one for each Worker, with `slots=8`. The `mpirun` process count is 16. The Launcher requests zero GPUs, because it only starts processes over SSH.

Finally, look at the adapter merge. When you load an adapter checkpoint with `PeftModel.from_pretrained`, the method `merge_and_unload()` adds the low-rank weights into the base model and removes the wrapper. Production multi-adapter servers usually keep adapters unmerged. That lets many adapters share one base model in memory.

```text
Exercise Input Parameters:
- Exercise 1: llm-training, namespace ml-team-a, 1 Master, 3 Workers, port 23456.
- Exercise 2: TrainJob num_nodes=8, cpu=4, gpu=1 per node, runtime my-torch-distributed-runtime.
- Exercise 3: base model 8B, LoRA tunes 0.8% of weights, adapter size 5% of base, 10 variants.
- Exercise 4: LeaderWorkerSet replicas=2, size=4, 8 GPUs per pod; one pod fails in Group 0.
- Exercise 5: mpi-nccl-test, 2 Workers, slotsPerWorker=8.
- Exercise 6: PEFT model with a LoRA adapter checkpoint.
```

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
<summary>2. How does Kubeflow Trainer v2 separate responsibilities between the platform administrator and the data scientist?</summary>

- The platform administrator creates the TrainingRuntime or ClusterTrainingRuntime templates. Those set the container image, the framework label, the multi-node policy, the scheduler and the network settings.
- The data scientist uses the Kubeflow Python SDK `TrainerClient` with `CustomTrainer` or `BuiltinTrainer`. That call submits a TrainJob that references the runtime, and no Kubernetes YAML is written.
</details>

<details>
<summary>3. What Kubernetes custom resource does Kubeflow Trainer generate when it merges a TrainJob with a ClusterTrainingRuntime?</summary>

It generates a JobSet in the API group `jobset.x-k8s.io/v1alpha2`. That JobSet manages the group of Indexed Kubernetes Jobs as one coordinated unit.
</details>

<details>
<summary>4. How does code delivery in Kubeflow Trainer's CustomTrainer differ from code delivery in KubeRay's RayJob, and what is the trade-off?</summary>

When you call `client.train` with `CustomTrainer`, the Kubeflow SDK embeds the Python function directly in the TrainJob custom resource. Data scientists can re-run changed code right away, without building a new container image. RayJob needs scripts packaged into images or external mounts. The trade-off is that the function must keep every `import` statement inside its body. All required libraries also have to exist in the ClusterTrainingRuntime image.
</details>

<details>
<summary>5. What is the difference between a BuiltinTrainer and a CustomTrainer in Kubeflow Trainer?</summary>

- `BuiltinTrainer` runs a pre-packaged training loop, such as TorchTune. The user passes only declarative settings for the model, the dataset and LoRA.
- `CustomTrainer` takes an arbitrary Python training function. That function can use libraries such as Hugging Face TRL `SFTTrainer` or DeepSpeed.
</details>

<details>
<summary>6. What are the three phases of the LLM creation pipeline, and where does model customization fit?</summary>

1. Pre-training runs for weeks across thousands of GPUs on massive raw datasets, and it produces a base foundation model.
2. Alignment teaches the base model to follow tasks and respect safety limits, using curated data and reward methods such as RLHF, DPO, GRPO or InstructLab.
3. Model customization, or post-training, specializes an aligned model for domain knowledge or tasks through full fine-tuning or PEFT with LoRA.
</details>

<details>
<summary>7. Compare full supervised fine-tuning and parameter-efficient fine-tuning with LoRA across dataset size, parameters modified and inference serving memory.</summary>

- Full fine-tuning needs more than one hundred thousand labeled examples and updates all model weights. It produces a separate, full-sized model artifact. Serving ten variants takes ten times the base GPU memory.
- PEFT with LoRA needs one hundred to one thousand labeled examples and freezes the base model. It trains low-rank adapter matrices that cover less than one percent of the parameters. At inference time, it combines many small adapters on one shared base model.
</details>

<details>
<summary>8. What are X-LoRA and QLoRA?</summary>

- X-LoRA is a form of Low-Rank Adaptation extended for Mixture-of-Experts architectures.
- QLoRA combines LoRA with 4-bit quantization of the frozen base model weights, which cuts GPU memory needs during fine-tuning.
</details>

<details>
<summary>9. What does model.merge_and_unload() do, and when should you use it?</summary>

The `model.merge_and_unload()` method adds the trained low-rank LoRA adapter weights into the frozen base model weights. It then removes the PEFT wrapper, which leaves one standalone model checkpoint. Use it when you need standalone evaluation and testing. Multi-tenant production serving keeps adapters unmerged, so dozens of adapters can share one base model.
</details>

<details>
<summary>10. What is the difference between Ray Tune or Kubeflow Katib and Kubeflow Trainer or SFTTrainer?</summary>

Ray Tune and Kubeflow Katib are hyperparameter optimization frameworks. They run algorithms such as Population Based Training or Bayesian search across many trials. Kubeflow Trainer and TRL `SFTTrainer`, by contrast, run distributed LLM post-training and fine-tuning jobs.
</details>

<details>
<summary>11. What is a JobSet, and which limitations of a standard Kubernetes batch/v1 Job does it solve?</summary>

A standard batch Job manages only one homogeneous pod template. A JobSet groups several distinct Indexed Job templates under one parent object. It gives them shared headless DNS service discovery and ordered startup dependencies. It also applies one failure policy, so every child job restarts together if any child job fails.
</details>

<details>
<summary>12. What is LeaderWorkerSet, and why is it used for multi-node LLM inference instead of PyTorchJob or a Deployment?</summary>

PyTorchJob suits batch training that runs to completion. A standard Deployment can scale only single-pod replicas. LeaderWorkerSet is built for long-running, multi-node sharded LLM inference, where one copy of a large model spans several pods across nodes. It manages independent replica groups, each with one leader pod and several worker pods. Each group gets gang scheduling and atomic restarts of its own.
</details>

<details>
<summary>13. In a LeaderWorkerSet with 2 replicas and size 4, what happens if 1 worker pod in Group 0 crashes?</summary>

`RecreateGroupOnPodRestart` limits failure recovery to one replica group. LeaderWorkerSet tears down and restarts all four pods of Group 0 together, as one unit. Group 1 stays online and keeps serving inference traffic, so the service keeps answering while Group 0 recovers.
</details>

<details>
<summary>14. How does the Kubeflow MPIJob Operator coordinate distributed execution across Launcher and Worker pods?</summary>

The MPIJob Operator creates one Launcher pod and several Worker pods. It generates an ephemeral SSH keypair that goes into every pod, and it builds an OpenMPI hostfile that is mounted into the Launcher. When all Worker pods are ready and running `sshd`, the controller runs `mpirun` inside the Launcher pod over SSH.
</details>

<details>
<summary>15. When an MPIJob sets slotsPerWorker to 8 across 2 Workers, why does the Launcher run mpirun -np 16, and how many GPUs should the Launcher pod request?</summary>

Two Worker pods with eight slots each give sixteen MPI ranks, so each rank gets one GPU. The Launcher should request zero GPUs. It only starts `mpirun` over SSH to spawn processes on the Worker pods. Requesting GPUs on the Launcher would waste a whole GPU node.
</details>

<details>
<summary>16. What does runPolicy.cleanPodPolicy: Running do in a Kubeflow MPIJob?</summary>

In an MPIJob, the Worker pods run an `sshd` loop, so the Launcher can reach them over SSH. With `cleanPodPolicy: Running` set, the MPIJob controller terminates and cleans up all running Worker pods as soon as the Launcher finishes `mpirun` and exits with code zero.
</details>

<details>
<summary>17. How does a DeepSpeed custom trainer initialize distributed communication and map batches to the local GPU?</summary>

The trainer calls `deepspeed.init_distributed(dist_backend="nccl")` first. Then it reads `local_rank` from the function arguments and wraps the dataset in a DataLoader that uses `DistributedSampler`. It initializes the engine with `deepspeed.initialize`, and it moves each batch tensor to the local GPU with `.to(local_rank)`.
</details>

<details>
<summary>18. What is yamlmagic, and how is it used in Kubeflow Notebooks?</summary>

`yamlmagic` is a Jupyter extension, which you load with `%load_ext yamlmagic`. It adds the `%%yaml` cell magic. That magic parses a YAML block into a Python dictionary, such as `training_config`, which you can pass to `TrainerClient.train`.
</details>

<details>
<summary>19. Compare Ray (KubeRay), Kubeflow Training Operator or Trainer, and TorchX.</summary>

- KubeRay gives data scientists strong ergonomics and a built-in dashboard for Ray Train. It adds RayCluster management overhead, and it requires scripts to be packaged into container images or external mounts.
- The Kubeflow Training Operator and Kubeflow Trainer give a thin, low-overhead Kubernetes-native layer. They scale to large clusters and integrate directly with JobSet, Kueue and Volcano.
- TorchX is a lightweight PyTorch launcher that suits a small team that is still experimenting. It is less declarative and more tied to one framework than Kubeflow.
</details>

<details>
<summary>20. What are Liger Kernel and FlashAttention, and why do they matter for Kubernetes training jobs?</summary>

FlashAttention provides hardware-aware, IO-optimized attention. Liger Kernel provides Triton-optimized fused kernels for common LLM training operations, such as RMSNorm, RoPE, SwiGLU and CrossEntropy. Together, they cut the GPU memory footprint and raise per-GPU throughput inside the training container. That efficiency lets you run larger micro-batches or longer context lengths on the same GPU allocation.
</details>

### Unverified items in this part

JobSet and LeaderWorkerSet appear only briefly in the source material. The manifests and field names for those two APIs come from general working knowledge. They were not checked against upstream documentation. Check them against the controller version you install. The Kubeflow Trainer install URL, the ClusterTrainingRuntime manifest and the TrainerClient code are marked untested. The lab results are from a local simulation, not from a live cluster.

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
