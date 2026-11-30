---
id: "c11-19"
title: "11.19 The Run:ai platform view"
sidebar_label: "11.19 The Run:ai platform view"
sidebar_position: 19
description: "How the enterprise NVIDIA Run:ai platform layers multi-cluster governance, department/project hierarchies, workload portals, and multi-tenant security above the KAI Scheduler engine."
status: "drafted"
tier: "1"
level: "I"
lab_venue: "GCP / GKE"
---

# 11.19 The Run:ai platform view

| | |
|---|---|
| Level | Intermediate |
| Priority tier | 1 |
| Lab venue | GCP / GKE |
| Part | Part 11: GPUs on Kubernetes, scheduling and virtualization |
| Coverage file | `planning/coverage/chapters/11-19.md` |

## Why this matters for AI infrastructure

Picture a platform team that runs GPU capacity for dozens of research groups spread across several clusters. One morning an administrator asks a simple question. Who is allowed to spend which department's GPU budget? No single cluster scheduler can answer that, because each scheduler only sees the cluster it runs in. Meanwhile a researcher spends most of an hour writing Kubernetes manifests just to start a short notebook session. Another team quietly assumes that separate queues also mean separate hardware. Then a neighbor's job reads its model weights and metrics, and the assumption turns out to be wrong.

Chapters 11.13 through 11.18 covered the open-source NVIDIA KAI Scheduler. NVIDIA released that core scheduling engine under the Apache 2.0 license in early 2025, after acquiring Run:ai. A license of this kind is the legal text that says what other people may do with the code, such as use it, change it, and share it. KAI Scheduler handles Pod placement inside one cluster, along with gang scheduling and queue priorities. A Pod is the smallest unit that Kubernetes runs, and gang scheduling means a group of Pods starts together or not at all. The commercial NVIDIA Run:ai platform sits above that engine. It adds multi-cluster fleet management, single sign-on (one login that works across several tools), departmental showback (reports that show each department what its GPU use would cost, without sending a bill), and self-service workload templates (ready-made forms that let a researcher start a workspace without writing YAML by hand).

> **Update, November 2026.** The enterprise control plane described in this chapter is no longer closed. NVIDIA published the Run:ai platform as open source on 2026-10-13 in the `dsx-ai-factory/run-ai` repository, and a separate support-entitled release is the commercial path with enterprise support. The architecture below still holds. Chapter 11.31 covers what is open, what remains commercial, and how Run:ai fits with the other NVIDIA open-source Kubernetes projects. It also records what was not verified, such as a feature comparison between the community and support-entitled releases.

Architecture reviews often make one mistake. They treat Run:ai as a way to share a GPU in hardware. Run:ai is a queueing, fairness, and quota layer above Kubernetes. It does not slice silicon, and it does not replace Multi-Instance GPU (MIG) partitions or device-plugin time-slicing. MIG is a feature that cuts one physical GPU into separate slices, each with its own memory. Device-plugin time-slicing is a setting that lets several Pods take turns on one GPU. Run:ai places workloads on whole GPUs, MIG slices, and fractional reservations, and it applies fairness and preemption rules to them. Preemption means stopping a running job so that a more important job can use its resources.

```text
Enterprise Scale Challenges Addressed by the Platform Layer:
- 50 competing research teams sharing 200 L40S GPUs across 25 nodes
- 4 DGX SuperPODs (128 nodes, 1,024 GPUs) split across Slurm and Kubernetes/Run:ai
- Funding-to-quota showback ($10K hardware investment -> 50 GPU-hours/month)
- Self-service templates for 5-minute interactive workspaces, 72-hour training jobs, and production inference
- Separation of scheduling/fairness/quota policy from MIG and time-slicing hardware sharing
```

This chapter connects the open-source KAI Scheduler engine to the NVIDIA Run:ai platform. It covers a seven-layer security model for tenants and two worked designs, one for a research cluster and one for a 1,024-GPU AI Factory. An AI Factory here means a large facility built to train and serve models at scale. Before you evaluate any multi-tenant GPU platform, separate the scheduling policy from the hardware isolation underneath it. Most of the confusion in this topic comes from mixing those two layers.

## Prerequisites and outcomes

### Prerequisites

Before you start, work through Chapters 11.13 through 11.18. They cover KAI Scheduler architecture, hierarchical queues, gang scheduling, fractional GPUs, and MIG. If one of those ideas feels unfamiliar when you read this chapter, go back to the earlier chapter first, since this one builds on it.

You should also know the basics of Kubernetes role-based access control, namespaces, and persistent storage provisioning. Role-based access control (RBAC) is the system that decides who may do what inside a cluster. A namespace is a named section of a cluster that keeps one team's objects apart from another team's. Persistent storage provisioning is the step where a cluster creates a disk or file share that outlasts the Pod using it.

### Outcomes

A new platform engineer often sees the words Run:ai and KAI on the same slide and assumes they name one product. This chapter untangles that first. It then walks through a seven-layer security model, a split of administrative duties into four planes, and the fairness rules that tie the two together. Last, it works through two worked designs. The first is a 50-team, 200-GPU research cluster that uses contribution-weighted deficit fair-share, graceful checkpoint preemption, tiered storage, and a full total cost of ownership calculation. The second is a full-stack 1,024-GPU AI Factory that spans bare-metal provisioning, InfiniBand and RoCEv2 fabrics, Lustre storage, Slurm, and Kubernetes with Run:ai. Fair-share here means each team gets a share of the cluster that matches what it funded. Total cost of ownership, or TCO, is the full cost of owning the system over its life, not only the purchase price.

## Concepts: basics to intermediate to advanced

![Two panels comparing per-cluster setup with a control plane.](./img/g-1239.jpg)
*Figure 11.19.V. A fleet needs one place for quota decisions.*


### 1. Basics: How the Run:ai Platform relates to KAI Scheduler, MIG, and Time-Slicing

Think about what happens when a department grows past a single Kubernetes cluster. Each cluster keeps its own list of queues. The budget that finance approved in one place now has to be typed in again, by hand, for every other cluster. Managing GPU quotas through raw custom resources works well enough for one cluster, but it grows fragile as the count of clusters grows. A custom resource is an extra kind of object that you add to Kubernetes, so that the scheduler can read it. A Queue, for example, is a custom resource that describes a team's quota.

Platform engineers need a central place to make these decisions. A control plane is the layer that decides things for the whole fleet, as opposed to the workers that carry out those decisions inside each cluster. The Run:ai control plane maps organizational budgets to cluster queues, so researchers do not have to write complex YAML files. YAML is the text format used to describe Kubernetes objects, and it is easy to get wrong in small ways.

NVIDIA split the architecture into two tiers after acquiring Run:ai. The first tier is the cluster-level scheduling engine. It runs inside each Kubernetes cluster as the KAI Scheduler or the Run:ai cluster agent. During its six-stage scheduling session, the engine evaluates custom resources for queues, pod groups, bind requests, and network topologies. A pod group is a set of Pods that the scheduler treats as one unit. A bind request is the instruction that attaches a Pod to a node after the scheduler has chosen one. A topology describes how nodes and their network links are arranged.

The second tier is the NVIDIA Run:ai enterprise control plane. It sits above one or more Kubernetes clusters. Administrators use this central portal and REST API to organize tenants into Departments and Projects. A REST API is a web address that a program can call to read or change settings, and the portal is the screen that a person uses for the same job. Departments map to level-one parent queues. Projects map to level-two child queues and managed Kubernetes namespaces. Corporate single sign-on binds researchers, department leads, and platform administrators to their respective scopes. A scope is the set of things a person is allowed to see and change.

The block below lays out both tiers side by side, with the microservices, custom resources, and session pipeline for the first tier.

```text
Two-Tier Run:ai and KAI Scheduler Architecture (Generative AI on Kubernetes, Chapter 7):
1. Cluster-Level Engine (KAI Scheduler / Run:ai Cluster Agent):
   - Microservices: operator, kai-scheduler, pod-grouper, binder, queue-controller, admission, pod-group-controller
   - Custom Resources: Queue (department -> project), PodGroup, BindRequest, Topology
   - Session Pipeline: Preempt -> Reclaim -> Staleness -> Over-quota -> Allocate -> Consolidate
2. Enterprise Control Plane (NVIDIA Run:ai Platform):
   - Organizational Hierarchy: Multi-cluster Departments (L1 Queues) -> Projects (L2 Queues + Namespaces)
   - Identity & RBAC: Corporate SSO/OIDC roles (Researcher, L1 Department Admin, Platform Admin)
   - First-Class Workload Types:
     a. Interactive Workspaces (Jupyter / VS Code / RStudio) using 0.25 or 0.5 fractions or 1g.10gb MIG slices
     b. Training Workloads (Standard & Distributed PyTorch / MPI / Kubeflow) with over-quota borrowing & checkpoint preemption
     c. Inference Workloads (Triton / vLLM / KServe / Knative) with non-preemptible GPU/MIG reservations & autoscaling
   - Fleet Governance: Showback, chargeback, Jain's fairness analytics, and reusable asset catalog (NFS, S3, PVC)
```

The session pipeline in that block is a fixed order of checks that the engine runs each time it decides where work goes. Preempt means stopping lower-priority work when a higher-priority job needs room. Reclaim means taking back GPUs that a team borrowed beyond its quota. Staleness means ignoring a job whose request has gone out of date. Over-quota means handling jobs that ask for more than their team's guaranteed share. Allocate means placing a job on resources that are free. Consolidate means moving work together so that fewer nodes stay partly filled. You do not need to memorize the order. You need to know that the engine makes these decisions in one cycle, every time.

If you read the diagram from the top, the path is clear. The enterprise plane feeds the cluster layer, and the cluster scheduler decides how workloads reach the GPU resources at the bottom. The top is where budgets are set, and the bottom is where the GPUs sit.

```mermaid
flowchart TD
    subgraph Enterprise["NVIDIA Run:ai Enterprise Control Plane"]
        UI["Researcher & Admin Portal / REST API / CLI"]
        Org["Multi-Cluster Departments, Projects, SSO & Asset Catalog"]
        Acct["Showback, Chargeback & Jain's Fairness Analytics"]
        UI --> Org --> Acct
    end
    subgraph Cluster["Kubernetes Cluster Scheduling Layer (KAI Scheduler Engine)"]
        Queues["Hierarchical Queues (Department -> Project Quotas & Weights)"]
        Sched["kai-scheduler + pod-grouper + binder (Gang, Topology, Fractions)"]
        Queues --> Sched
    end
    subgraph Node["Node & Silicon Resource Layer (GPU Operator & Network Operator)"]
        Full["Whole GPUs (nvidia.com/gpu)"]
        MIG["Hardware MIG Slices (1g.10gb, 2g.20gb, 3g.40gb)"]
        TS["Fractional Reservation Pods & Time-Sliced Pools"]
        SRIOV["SR-IOV ConnectX VFs & RDMA Secondary Networks"]
    end
    Enterprise --> Cluster
    Sched --> Full
    Sched --> MIG
    Sched --> TS
    Sched --> SRIOV
```

#### The Golden Rule: Run:ai Is a Scheduler and Fairness Layer, Not a Hardware Sharing Mechanism

Customers and interview candidates often confuse Run:ai with the mechanisms that share a GPU in hardware. **Run:ai is an orchestration, queueing, fairness, and quota layer above Kubernetes, not a hardware sharing mechanism.**

Hardware and driver sharing boundaries come from MIG, device-plugin time-slicing, CUDA Multi-Process Service, or NVIDIA vGPU. CUDA Multi-Process Service (MPS) lets several processes share one GPU's compute with less isolation than MIG. NVIDIA vGPU offers a virtual GPU to a virtual machine. Each of these sets a hard or semi-hard limit on what a tenant can touch on the chip or the driver. The NVIDIA GPU Operator and device plugin expose those resources in the Kubernetes node capacity table. The node capacity table is the list that tells the scheduler how many of each resource a node offers.

Run:ai and KAI Scheduler sit above the device plugin. They decide which tenant workload receives which published GPU resource. Along the way, they enforce fair-share quotas, over-quota borrowing, and gang scheduling across those allocations. Over-quota borrowing means a team uses GPUs beyond its guaranteed share while the owner is idle, and it gives them back when the owner returns.

A parking garage makes the split easy to remember. The garage's floor plan decides how many spaces exist and how big each one is. That is the hardware layer. The attendant decides which car gets which space and who waits in line. That is the scheduling layer. Changing who parks where never changes the size of the spaces, and changing the floor plan never settles who gets priority.

Always choose your hardware isolation primitive first, then layer Run:ai above it for quota governance. A primitive here means the basic tool the hardware offers, such as a MIG slice. If you start with the quota rules and only then decide how the chip is cut, you will often find that the cut no longer matches the quota.

---

### 2. Intermediate: Multi-tenant security, threat modeling, and fairness governance

Putting two research teams into separate Run:ai Projects, on separate GPU devices, does not isolate them by itself. Both teams might still share an unhardened Linux host, a common NFS storage credential, or an unscoped Prometheus dashboard. An unhardened host is a machine whose settings were never tightened against misuse. NFS (Network File System) is a shared disk that many machines mount at once. A Prometheus dashboard shows metrics, and an unscoped one shows everything to everyone. In that setup, a compromised notebook in one project can still steal model weights or starve host memory in the other.

#### 1. The 7-Layer Multi-Tenant Boundary and Threat Model

Your actual blast radius in a shared cluster depends on the weakest control along the end-to-end execution path. Blast radius is the amount of damage that one failure can reach before it stops. A complete multi-tenant design therefore enforces isolation across seven distinct boundary layers. A useful picture is a building with seven doors. Each door checks a different thing, and a visitor who gets past one door still meets the next. The table walks through each layer, the controls that enforce it, and the threat and check that go with it.

| Tenant Boundary Layer | Example Controls in a Run:ai / KAI Cluster | Concrete Threat & Verification |
|---|---|---|
| **1. Identity** | Corporate SSO/OIDC, Kubernetes RBAC, short-lived workload `ServiceAccount` tokens | *Threat:* Unauthorized user requests a protected GPU class. *Check:* Review RoleBindings per `Project` namespace. |
| **2. Admission** | Signed/approved container images, Pod Security Admission (`restricted`), no `privileged: true` or `hostPath` | *Threat:* Container escapes into host device or driver control. *Check:* Admission webhook rejects privileged pod specs. |
| **3. Kubernetes** | Per-Project `Namespace`, `ResourceQuota`, `LimitRange`, `NetworkPolicy` | *Threat:* Team B's `memory-bomb` (`50Gi`) starves host RAM for Team A. *Check:* `kubectl describe resourcequota` enforces host RAM limits. |
| **4. Data** | Scoped S3 prefixes / NFS mounts (`1 TB` per team), rotatable per-tenant credentials | *Threat:* Compromised notebook reads another team's model weights/checkpoints. *Check:* Scoped read/write test with tenant identity. |
| **5. GPU** | Dedicated whole GPU, **MIG** (zero-trust hard isolation), **vGPU** (VM boundary), or **Fractional/Time-Sliced** (trusted co-workers only) | *Threat:* Team A sees Team B's CUDA PIDs or OOM-kills Team B. *Check:* Inside a MIG pod, `nvidia-smi --query-processes=pid,process_name,gpu_memory_usage --format=csv` must list **only** Team A's process. |
| **6. Host** | Restricted SSH, immutable BCM/node image, change-controlled MIG/device-plugin config | *Threat:* User modifies MIG geometry or device-plugin ConfigMap on a live node. *Check:* Node operations restricted to platform admins. |
| **7. Observability** | Role-scoped Run:ai / Grafana views and redacted audit logs | *Threat:* Team B queries Prometheus `nvidia_smi_memory_used_mib \| grep -i "team_a"` and discovers Team A's model names. *Check:* Two-identity scope test proves cross-tenant queries return empty. |

Each row pairs a control with the threat it stops and a check that proves the boundary holds. You can read the last column as the proof for that row. A control that nobody checks is only a hope, so every row names a test you could run.

Take the GPU row as a walkthrough. The control is the choice of how the GPU is shared. A dedicated whole GPU gives the tenant the chip alone, which is the strongest choice. MIG gives hard partitions on one chip, so a tenant cannot see the other tenant's slice. Time-slicing lets several workloads take turns, which is only safe between parties who trust each other. The threat is that one team sees or kills another team's process. The check runs `nvidia-smi` inside the pod and confirms that only that team's process appears in the output. If the output lists another team's process, the boundary is broken, whatever the dashboard says.

#### 2. Separating the Four Administrative Planes

To prevent privilege escalation, platform architects split cluster operations into four administrative planes. Privilege escalation means a user gains powers that were never granted to them, for example by moving from a notebook account into an account that can change the host. A researcher identity in the Workload plane must never gain permissions in the Node, Management, or Observability planes.

Think of the planes as four rooms in an office. The people who work in the workload room can use the tools there, but they do not hold the keys to the server room, the admin office, or the reporting room. Each room has its own keys, and a key to one room opens nothing in another. When a design keeps the rooms separate, a single compromised account stays in one room.

The block below names each plane, along with the six fairness contract elements that go with them. A fairness contract is the written agreement that says what each team is promised and what it must accept in return.

```text
Four Administrative Planes and Six Fairness Contract Elements:
- Administrative Planes:
  1. Workload Plane: Tenant Pods, VMs, service accounts, container images, and scoped dataset mounts.
  2. Node Plane: Host Linux OS, GPU driver, container runtime, device plugin, and physical MIG geometry.
  3. Management Plane: Kubernetes cluster admin, Run:ai control plane, vGPU license server, image registry, and BMC/Redfish.
  4. Observability Plane: Fleet-wide raw Prometheus metrics, Grafana admin views, retention rules, and audit logs.
- Six Fairness Contract Elements:
  1. Entitlement | 2. Priority | 3. Borrowing | 4. Limits | 5. Cost | 6. Appeals
```

The point of the split is to stop privilege escalation from one plane into another. A BMC, which is the small management controller on each server, sits in the Management plane, and a user with access to the Workload plane should never reach it. The plane names are simple, but they settle a lot of arguments. When someone asks whether a team lead may change a MIG layout, the answer depends on which plane that change lives in.

#### 3. Fairness Across Three Time Scales and Six Onboarding Gates

Picture one lab that floods the queue with multi-day training runs. Every other lab, including the students who need a five-minute debugging session, waits behind it. The problem here is not one bad job. It is the lack of a rule that works at the right speed. Fairness rules fix this at three time scales. Within seconds, at admission, queue quotas and security policies decide which jobs may start. Within minutes to hours, concurrency caps, MIG partitions, and graceful preemption protect running services from noisy neighbors. A noisy neighbor is a workload that uses more than its share and slows down everyone else. Over weeks to months, showback reports and reservation expiry reviews keep teams from hoarding idle quota. Hoarding means holding a reservation that nobody uses.

Before a new project gets any GPU quota, the platform team passes it through six sequential onboarding control gates. A gate is a test that a project must pass before the next step is allowed. The gates run one after another, in the order shown. If a project fails an early gate, the later gates do not run, because there is no point testing capacity for an account that cannot yet be trusted.

```text
Six Sequential Tenant Onboarding Control Gates:
Gate 1. Identity     -> Verify scoped RBAC role bindings and short-lived ServiceAccount tokens.
Gate 2. Workload     -> Run admission test proving unapproved images and privileged specs are rejected.
Gate 3. Network      -> Validate NetworkPolicy rules so only authorized peer pods are reachable.
Gate 4. Data         -> Execute scoped storage read/write probe proving least-privilege S3/NFS access.
Gate 5. Capacity     -> Run controlled Queue allocation test verifying baseline quota and preemption priority.
Gate 6. Observability -> Perform two-identity dashboard and Prometheus query test proving zero cross-tenant leakage.
+ Offboarding Gate   -> Revoke credentials, release Queue quotas, and purge saved dashboard exports at project end.
```

The first gate asks who the project's users are and what they may do. The second gate asks whether the software they run is approved and whether it is allowed to touch the host. The third gate checks the network paths between pods. The fourth gate checks that the storage access is as narrow as the project needs. The fifth gate proves that the quota and the priority settings work as the paperwork says. The sixth gate uses two different identities to confirm that one tenant cannot see another tenant's dashboards or metrics. The offboarding gate closes the loop, so that a finished project leaves no credentials or quota behind.

Audit all seven boundary layers and complete all six onboarding gates before allowing a new tenant to launch a single GPU pod. Skipping a gate because the team is in a hurry is the most common way that a boundary fails in practice.

---

### 3. Advanced: End-to-end system design — Research GPU cluster and the 1,024-GPU AI Factory

Imagine being asked to size a GPU cluster for a whole university, with a budget that someone else approved. The two case studies below work through that kind of design, first for a research cluster and then for a full AI Factory. Read them in order. The first shows how a shared pool of GPUs stays fair across many labs. The second shows how the same ideas scale to a fleet that needs two different kinds of scheduler.

#### Case Study A: Designing a 50-Team, 200-GPU Research Infrastructure

Picture a university or corporate research center where 50 labs share 200 NVIDIA L40S GPUs across 25 nodes. Without fair-share accounting and preemption guardrails, a single well-funded lab can flood the queue with multi-day training runs. Those runs then block every student's five-minute interactive debugging session. The opposite problem is also real. Aggressive preemption without checkpointing destroys hours of training progress and saturates shared NFS storage. A checkpoint is a saved copy of a training job's state, so that the job can resume later instead of starting over.

The design combines four ideas. The first is a bimodal workload policy, which means the workload mix is split into short jobs and long jobs, each handled differently. The second is contribution-weighted deficit fair-share, which means a lab's share of the cluster depends on what it paid into it. The third is graceful 30-second checkpoint preemption, which gives a running job half a minute to save its state before it is stopped. The fourth is a three-tier storage hierarchy, which puts checkpoints in three places with different speeds and different risks. Each $10,000 of hardware funding grants a lab 50 GPU-hours per month. A GPU-hour is one GPU running for one hour. Self-funded students receive a guaranteed baseline floor. If a lab borrows idle GPUs beyond its monthly quota, the scheduler records a deficit. That deficit lowers the lab's effective quota the following month.

The specification below covers the workload profile, the quota math, the scoring formula, the preemption timeline, and the costs. Each item builds on the one before it, from workload mix to cost per GPU-hour. Read it top to bottom once before you try to check any single number.

```text
50-Team, 200-GPU (25 Nodes x 8 L40S) Research Cluster Specifications:
1. Bimodal Workload Profile:
   - Durations: 5 minutes minimum, 2 hours median, 72 hours maximum
   - Mix: 60% short (< 1 hour, non-preemptible interactive workspaces; cancel oldest expired if > 10 queue up)
          30% medium (1-8 hours, preemptible with 30-second SIGTERM notice)
          10% long (> 24 hours / > 8 hours, preempted only when team exceeds > 2x its quota)

2. Contribution-Weighted Quota & Month-to-Month Deficit Reconciliation:
   - Funding Rule: $10,000 hardware investment -> 50 GPU-hours/month (50 GPU-hours/month student floor, or 10 GPU-hours/month minimum floor)
   - Professor A ($100K funded): 500 GPU-hours/month quota; uses 600 GPU-hours in Month 1 -> -100 GPU-hour deficit -> Month 2 effective quota = 500 - 100 = 400 GPU-hours
   - Professor B ($50K funded): 250 GPU-hours/month quota; uses 100 GPU-hours in Month 1 -> +150 GPU-hour surplus -> Month 2 effective quota = 250 + 150 = 400 GPU-hours
   - Month 1 Combined Usage: 600 + 100 = 700 GPU-hours consumed out of 750 quota GPU-hours (93% utilization)

3. Fair-Share Scheduler Priority Scoring Formula (FairShareScheduler.score_job):
   - deficit = (current_usage - quota) / quota
   - priority = -deficit + (0.1 if job.gpu_count < 4 else 0.0)
   - Example 1 (Under-quota small job): usage 400 / 500 (80%), 2 GPUs (< 4) -> priority = +0.2 + 0.1 = +0.3 (front of queue)
   - Example 2 (Over-quota large job): usage 300 / 250 (120%, -50 deficit), 8 GPUs -> priority = -0.2 + 0.0 = -0.2 (deprioritized)

4. Graceful Preemption Timeline (0s -> 30s -> 45s -> 90s) & 3-Tier Checkpointing (< 5% total overhead):
   - t = 0 s: Pod receives SIGTERM; Python handler saves model, optimizer, epoch, and step in 5-10 s
   - t = 30 s: SIGKILL fires if process has not exited
   - t = 45 s: Higher-priority job starts on the freed GPUs
   - t = 90 s: Preempted job restarts on available GPUs and resumes from checkpoint (~2 minutes wall-clock loss, zero lost compute)
   - Tier 1 Local NVMe (every 100 steps / hourly): 0 extra CapEx, < 5 minutes recovery time
   - Tier 2 Shared NFS (1 TB quota/team, every 8 hours): 1-2% async write overhead, survives full node failure (8 jobs relaunch in ~5 min)
   - Tier 3 Nightly Tape Archive (daily): Negligible off-hours overhead, protects 72-hour jobs against catastrophic NFS loss

5. 3-Year TCO, Annual OpEx, and 5x Scaling to 1,000 GPUs:
   - CapEx ($2.7M): 25 nodes x 8 L40S x $12K = $2.4M hardware + $100K (10 Gbps Ethernet) network + $200K NFS storage = $2.7M
   - Annual Power OpEx: 200 GPUs x 400 W = 80 kW x 8,760 hours/year x $0.15/kWh = $105,120/year (~$105K/year, correcting the 10x $1.05M slip)
   - Total Annual OpEx (~$0.9M/year): ~$105K power + $350K cooling + $300K staff (1.5 FTE) + $150K maintenance = ~$0.9M/year
   - Delivered Cost per GPU-Hour ($0.86/GPU-hour): At 60% target utilization (60-70% band), 200 x 8,760 x 0.60 = 1,051,200 GPU-hours/year -> $0.9M / 1,051,200 = ~$0.86/GPU-hour
   - 5x Scale to 1,000 GPUs: $13.5M CapEx, ~$4.5M/year OpEx, O(log n) hierarchical scheduling, sharded NFS mounts, staggered checkpoints
   - Admin Alert Thresholds: Jain's Fairness Index target > 0.85 (alert & deprioritize if < 0.80); utilization < 50% for 1 week or > 90%; failed checkpoint recovery > 5%
```

Start with the workload profile. The three duration bands tell the scheduler how long a job is expected to run, and that expectation drives how the job may be interrupted. A short interactive workspace that gets stopped in the middle is a nuisance. A long training run that gets stopped with no checkpoint is a disaster, which is why the long band is protected more strongly than the medium band.

The quota math is the heart of the design. Read the Professor A line first. A quota of 500 GPU-hours means the lab may use 500 hours in a month without any penalty. Using 600 hours overspends by 100 hours. That overspend becomes a deficit, and the deficit cuts the next month's effective quota from 500 to 400. Professor B shows the opposite case. Using only 100 of 250 hours leaves a surplus of 150, which raises the next month's effective quota to 400. The two labs end up with the same effective quota even though they paid different amounts. That is the contribution-weighted rule at work, and it is also the reason a fair-share chart needs both the quota and the history behind it.

The scoring formula turns the quota into a queue position. A team using less than its quota has a negative deficit, so the minus sign in front of the deficit makes its priority positive, and its jobs move toward the front. A team above its quota gets a negative priority and waits. The small bonus of 0.1 favors jobs that ask for fewer than 4 GPUs. Small requests are easier to fit into the gaps that large jobs leave behind, so the bonus keeps the nodes from filling up with partial space that nothing can use.

The preemption timeline walks through what happens when a job must give up its GPUs. Preemption is the scheduler's way of making room for a more urgent job. The graceful version gives the job time to save first. At time zero, the job is asked to stop with a SIGTERM signal. SIGTERM is the standard Linux request for a process to shut down cleanly, and a program can catch it and run its own code. If the job does not exit within 30 seconds, the scheduler sends SIGKILL, which stops the process with no chance to clean up. Between 30 and 45 seconds, the freed GPUs go to the higher-priority job. At 90 seconds, the preempted job comes back on whatever GPUs are free and loads its last checkpoint.

The three checkpoint tiers trade speed against safety. Local NVMe is the fast disk inside the node, so it saves quickly and costs nothing extra in hardware. Its weakness is that it stays with the node, so it does not help if the node itself dies. Shared NFS is slower but survives a full node failure, because every node can reach it. Nightly tape is the slowest tier, and it protects long runs against the loss of the shared storage. The point of having all three is that each one covers a different kind of failure, and no single tier covers all of them.

#### Case Study B: The Full-Stack 1,024-GPU AI Factory

Now consider an enterprise that buys four DGX SuperPODs, for 128 nodes and 1,024 GPUs in total. A DGX SuperPOD is a large group of DGX GPU servers that the design treats as one building block. Executive leadership wants 75 percent of the fleet dedicated to pre-training a flagship foundation model. Pre-training means the long first phase of teaching a model from a large data set. The other 25 percent is shared across ten internal research and inference teams. Inference means running a trained model to answer requests. Forcing the 768-GPU foundation model onto a multi-tenant Kubernetes cluster adds unnecessary overlay complexity. An overlay is an extra software layer that sits on top of the base system and must be kept working. Forcing ten interactive research teams onto bare-metal Slurm login nodes, on the other hand, gives up cloud-native service isolation and MIG flexibility. Slurm is the batch scheduler common in supercomputing, and a login node is the machine where users sign in to submit their work.

The design therefore splits the fleet by workload physics. The large training job needs tight, synchronized communication between many nodes, so it gets a fabric and a scheduler built for that. The many small teams need flexible sharing and strong separation, so they get a Kubernetes layer. A fabric here means the network that connects the nodes. Both halves still share the same bottom layers, which keeps the fleet easier to run.

The flowchart below traces the stack from bare metal to fleet observability. Bare metal means a physical server with no virtual machine in between.

```mermaid
flowchart TD
    L1["1. Bare-Metal Out-of-Band: Redfish APIs -> BMCs on 128 DGX Nodes (BIOS, Firmware, PXE Boot)"] --> L2["2. Cluster Provisioning: NVIDIA Base Command Manager (BCM) -> Pushes Unified Linux OS, GPU Drivers & MLNX_OFED to RAM"]
    L2 --> L3["3. Shared Storage: Lustre Parallel File System + GPUDirect Storage (GDS) DMA Direct to GPU VRAM"]
    L3 --> P1["4a. 75% Partition (768 GPUs / 96 Nodes): Slurm + InfiniBand NDR Fat-Tree for Gang-Scheduled Foundation Model Training"]
    L3 --> P2["4b. 25% Partition (256 GPUs / 32 Nodes): Kubernetes + Run:ai (KAI) + RoCEv2 Spectrum-X + MIG/SR-IOV for 10 Research Teams"]
    P1 --> Obs["5. Fleet Observability: DCGM-Exporter -> Prometheus/Grafana -> Auto-Cordon Node in BCM/Slurm/K8s on Double-Bit ECC"]
    P2 --> Obs
```

We solve this by provisioning the entire 128-node fleet from one bare-metal control plane. We also split the compute partitions by workload physics. Out-of-band Redfish APIs configure the Baseboard Management Controllers across all 128 nodes. Redfish is a standard web interface for managing servers, and the Baseboard Management Controller (BMC) is a small computer on each server board that stays on even when the main system is off. They standardize BIOS settings and trigger PXE network boot. PXE boot lets a server load its operating system over the network instead of from its own disk. NVIDIA Base Command Manager then streams an identical Linux OS, GPU driver, and OFED image into node RAM across all 1,024 GPUs. OFED is the software stack that drives the high-speed network cards.

The block below lists each layer, from out-of-band management to the two orchestration partitions.

```text
Full-Stack 4-DGX-SuperPOD (128 Nodes, 1,024 GPUs) AI Factory Split:
- Layer 1 Out-of-Band Management: Redfish REST APIs -> BMCs on 128 DGX nodes (flash BIOS/firmware, configure RAID, set PXE boot)
- Layer 2 Bare-Metal Provisioning: NVIDIA Base Command Manager (BCM, formerly Bright Cluster Manager) DHCP/TFTP head node -> unified OS, driver, MLNX_OFED
- Layer 3 Dual-Fabric Networking:
  * 75% Partition (768 GPUs / 96 nodes): Non-blocking InfiniBand NDR fat-tree for synchronous AllReduce collectives
  * 25% Partition (256 GPUs / 32 nodes): RoCEv2 on Spectrum-X Ethernet with SR-IOV Virtual Functions (VFs, the NIC equivalent of GPU MIG)
- Layer 4 High-Performance Storage: Lustre parallel file system + GPUDirect Storage (GDS) DMA directly from NICs to GPU VRAM bypassing host CPUs
- Layer 5 Dual Orchestration:
  * 768-GPU Partition: Slurm for millisecond-synchronized gang-scheduled foundation model pre-training
  * 256-GPU Partition: Kubernetes + Run:ai (KAI Scheduler) with MIG and fractional GPUs for 10 internal research teams
- Layer 6 Fleet Observability: DCGM-Exporter -> Prometheus & Grafana -> automatic node cordoning in BCM, Slurm, and Kubernetes on double-bit ECC errors
```

Notice that the two partitions differ in their fabric and their scheduler. Both sit on the same provisioning and storage layers. That shared base is what keeps the design from becoming two separate data centers.

#### Comparing Slurm, Vanilla Kubernetes, and Kubernetes with Run:ai Across the AI Factory

When you present this hybrid architecture to an enterprise architecture board, contrast how Pure Slurm, Vanilla Kubernetes, and Kubernetes with Run:ai handle each operational requirement. Vanilla Kubernetes here means the stock scheduler with no extra fairness layer. The board will usually ask the same questions. Can the system start a big job all at once? Can it share GPUs fairly? Can it protect a tenant from its neighbors? The table compares the three options on each one.

| Architectural Dimension | Pure Slurm (`75%` / `768`-GPU Partition) | Vanilla Kubernetes (Default `kube-scheduler`) | Kubernetes + NVIDIA Run:ai / KAI Scheduler (`25%` / `256`-GPU Partition) |
|---|---|---|---|
| **Primary Workload Fit** | Massive synchronous distributed training (`512`–`768` GPUs) & MPI/NCCL batch runs | Stateless web microservices, CPU APIs, and basic whole-GPU services | Multi-tenant interactive notebooks (`5 min`), research training (`1–72h`), and autoscaled LLM inference |
| **Scheduling Unit & Gang Semantics** | Native whole-job gang scheduling (`sbatch` / `srun`) with millisecond-synchronized launch | Pod-by-pod FIFO scheduling (`NoPodGroup`); deadlocks on partial multi-node allocations | `PodGroup` gang scheduling (`minMember`) + `Topology` leaf-switch / NVLink affinity |
| **GPU Allocation Granularity** | Whole GPUs or static GRES/MIG definitions | Whole integers only (`nvidia.com/gpu: 1`) or uniform static device-plugin replicas | Dynamic **`gpu-fraction`** (`0.25`, `0.5`) and **`gpu-memory`** bin-packing via `binder` reservation pods + hardware **MIG** |
| **Multi-Tenant Fairness & Borrowing** | Hierarchical Fair-Share Tree (`Account` -> `User`) with historical usage decay | Static namespace `ResourceQuota` ceilings with zero elastic borrowing or reclamation | Hierarchical `Department -> Project` (`Queue`) guaranteed **`quota`**, elastic **`limit`**, **`overQuotaWeight`**, and deficit tracking |
| **Preemption & Recovery Contract** | Preempts batch jobs via `SIGTERM` + checkpoint restart | PriorityClass eviction kills individual Pods without gang awareness or quota reclamation | Reclaims over-quota `PodGroups` gracefully (`30 s` `SIGTERM` checkpoint window -> `45 s` new job -> `90 s` resume) |
| **Enterprise Multi-Tenancy & Security** | Shared POSIX UID/GID login node model; requires careful container (`Pyxis`/`Enroot`) isolation | Strong namespace, `NetworkPolicy`, `ServiceAccount`, and Pod Security Admission primitives | Combines Kubernetes 7-layer isolation (`Identity -> Admission -> K8s -> Data -> GPU -> Host -> Observability`) with `Project`-scoped portals |

Pure Slurm fits the 768-GPU training partition, while Kubernetes with Run:ai fits the 256-GPU partition.

#### Exception Management and Three-Contract Service Catalog

Running a shared AI platform sustainably requires packaging GPU capacity into three explicit service contracts, not one unstructured pool. A service contract is a promise about what a team gets, what it must accept, and how it is protected. Without the contracts, every team asks for the best hardware, and every exception becomes a special case that nobody can track.

1. Contract 1 covers best-effort development for student and exploratory notebooks. Best-effort means the team gets capacity when it is free and may lose it under load. It uses fractional GPUs or time-sliced pools that may be reclaimed under load, and access stays restricted.
2. Contract 2 covers scheduled research and fine-tuning across the 50 research teams. Fine-tuning means adapting an existing model to a new task. It uses contribution-weighted fair-share quotas, over-quota borrowing, and verified checkpoint preemption.
3. Contract 3 covers protected production serving and regulated workloads. These are the services that must not slow down or leak data. It uses hardware-isolated MIG slices or vGPU virtual machines, with non-preemptible reservations and zero cross-tenant visibility.

The catalog below spells out each contract, its limits, and the fields every exception record needs. An exception is a request to step outside the normal contract, and each one needs a record so that someone can review it later.

```text
Three-Contract Service Catalog & Policy Exception Governance:
- Contract 1 (Best-Effort Dev Pool): Fractional GPUs (0.25 / 0.5) or time-sliced replicas; bounded Project quotas; preemptible.
- Contract 2 (Scheduled Research Pool): $10K -> 50 GPU-hrs/month fair-share, over-quota borrowing, SIGTERM checkpointing, whole GPUs or 2g.20gb / 3g.40gb MIG.
- Contract 3 (Protected Production Pool): Hardware MIG (1g.10gb, 2g.20gb) or NVIDIA vGPU VMs; non-preemptible; strict p99 < 100 ms SLO; zero telemetry leak.
- Exception Record Fields: Requester, approver, scope, business reason, compensating security controls, start timestamp, and automatic expiry date.
```

Every exception record carries the fields in the last line of that block. The requester and the approver are different people, so that no one can grant an exception to themselves. The compensating controls describe what extra protection covers the risk the exception creates. The automatic expiry date keeps a temporary exception from quietly becoming permanent.

Never grant permanent cluster-admin exceptions that bypass your tenant boundary. Require an expiring exception record with compensating controls for every emergency override. An emergency override is a fast change made under pressure, and it is exactly the kind of change that is easiest to forget after the emergency ends.

## Commands and configurations that matter

![Table of queue settings.](./img/g-1240.jpg)
*Figure 11.19.V. Queues in a file can be reviewed and reapplied after a rebuild.*


### 1. Declarative Department and Project Hierarchy in Run:ai and KAI Scheduler

A declarative setup means you write down the desired state in a file, and the cluster works to match it. Instead of clicking through a portal, you keep the queues in a file that can be reviewed, stored in version control, and applied again after a rebuild. The manifest below defines a department queue and a project queue beneath it. Each queue sets a guaranteed quota, a burst limit, and an over-quota weight. The burst limit is the ceiling a queue may climb to when other queues are idle. The over-quota weight decides how the spare capacity is shared among queues that want more than their guarantee.

```yaml
# runai-department-and-project-queues.yaml
apiVersion: scheduling.run.ai/v2
kind: Queue
metadata:
  name: dept-nlp-research
spec:
  resources:
    gpu:
      quota: 64          # Guaranteed baseline GPUs for the NLP Department
      limit: 128         # Can burst up to 128 GPUs when sibling departments are idle
      overQuotaWeight: 2
---
apiVersion: scheduling.run.ai/v2
kind: Queue
metadata:
  name: proj-prof-a
spec:
  parentQueue: dept-nlp-research
  resources:
    gpu:
      quota: 32
      limit: 64
      overQuotaWeight: 2
```

You can see the link in `parentQueue`, where the project queue names its parent. That one field is what makes the project a child of the department. If the name in `parentQueue` does not match a real department, the project has no parent to draw from, so a typo here is worth checking first. The two queues share the same shape, which makes the file easy to scan. Each `---` line separates one object from the next.

### 2. Verifying Multi-Tenant MIG Process Isolation and Prometheus Scoping

Two checks confirm the process and telemetry boundaries from the earlier sections. The first runs inside Team A's pod. It asks the GPU which processes are visible from inside that container. The second uses Team B's bearer token. A bearer token is a secret string that a client sends to prove who it is, and the Prometheus query then shows what that identity can see. The two checks look at different things, so you need both. One proves that the GPU hides other teams' processes. The other proves that the metrics system hides other teams' data.

```bash
# 1. Verify inside Team A's MIG container that Team B's host PIDs are invisible
kubectl exec -n proj-prof-a pod/interactive-workspace-0 -- \
  nvidia-smi --query-processes=pid,process_name,gpu_memory_usage --format=csv

# 2. Verify with Team B's bearer token that Prometheus does not leak Team A's metrics
curl -s -H "Authorization: Bearer $TEAM_B_TOKEN" \
  "http://prometheus:9090/api/v1/query?query=nvidia_smi_memory_used_mib" | grep -i "proj_prof_a"
```

If you run the first command, it should list only Team A's process. The second should return no series that belong to Team A. A series here means one stream of metric values with its labels. Both results are a pass only when they are empty of the other team's data. If either one shows another team's name or process, treat it as a boundary failure and stop the rollout until it is fixed.

### 3. Graceful SIGTERM Checkpoint Handler for Preemptible Research Jobs

A preemptible job needs a handler that saves its state before the scheduler kills it. A handler is a function that runs when a specific signal arrives. The class below traps `SIGTERM` and writes a checkpoint to NFS before it exits. The idea is simple. When the scheduler says stop, the job writes out what it has done so far, and when it runs again, it can pick up from that point.

```python
# Graceful 30-second SIGTERM checkpoint handler
import os
import signal
import sys
import torch

class CheckpointedTrainer:
    def __init__(self, model, optimizer, checkpoint_dir="/nfs/checkpoints"):
        self.model = model
        self.optimizer = optimizer
        self.checkpoint_dir = checkpoint_dir
        self.epoch = 0
        self.step = 0
        signal.signal(signal.SIGTERM, self.on_sigterm)

    def on_sigterm(self, sig, frame):
        job_id = os.getenv("RUNAI_JOB_ID", os.getenv("SLURM_JOB_ID", "unknown"))
        path = f"{self.checkpoint_dir}/job-{job_id}.pt"
        torch.save(
            {
                "model": self.model.state_dict(),
                "optimizer": self.optimizer.state_dict(),
                "epoch": self.epoch,
                "step": self.step,
            },
            path,
        )
        sys.exit(0)
```

The handler saves the model, optimizer, epoch, and step, then exits with status `0`. The optimizer is the part of training that keeps track of how the model should change next, so it is saved too. Without it, the resumed run would take a different path than the original one. The job ID comes from environment variables, which are named settings that the scheduler puts into the container. Exit status `0` tells the system that the job ended normally.

## How it fails

A multi-tenant Run:ai or KAI cluster rarely fails in a dramatic way. More often, a job that was supposed to resume comes back with its progress gone, or a dashboard shows a number it should not show. When that happens in production, the cause almost always comes back to one of three things. The first is an unverified checkpoint handler. The second is a leaky observability or storage boundary. The third is missing preemption guardrails. You will find five failure modes below. The table pairs each one with its symptom, its root cause, and the fix. Read each row from left to right, starting with the symptom you would see. If you have seen one of these symptoms before, find its row first.

![A hub box for three causes of lost progress.](./img/g-1241.jpg)
*Figure 11.19.V. Most failures trace back to one of three things.*


| Failure mode | Exact symptom & command evidence | Root cause boundary | Remediation |
|---|---|---|---|
| **1. Preempted training job loses `8 hours` of progress when reclaimed by Run:ai / KAI** | A lower-priority over-quota training job is evicted to admit a high-priority workspace, and when rescheduled at `t = 90 s` it restarts from `epoch 0`. | **Preemption Without Verified Checkpoint Consent:** The workload did not trap `SIGTERM` or failed to flush its checkpoint within the `30-second` `terminationGracePeriodSeconds` window before `SIGKILL`. | Require every preemptible training template to register a `SIGTERM` handler (`CheckpointedTrainer`), write periodic checkpoints (`every 100 steps` to local NVMe and `every 8 hours` to NFS), and verify resume in staging before enabling preemption. |
| **2. Team B discovers Team A's proprietary model and dataset names via Grafana / Prometheus** | A researcher in `proj-prof-b` queries `nvidia_smi_memory_used_mib` or exports a dashboard JSON and sees `namespace="proj-prof-a"` and command-line args containing dataset paths. | **Layer 7 Observability Plane Data Leak:** Dashboards were deployed with a shared cluster-wide Prometheus data-source credential instead of tenant-scoped RBAC views. | Enforce Run:ai / Grafana role-scoped views per `Project`, strip sensitive command-line/path labels from long-term metric exports, and validate with a two-identity scope test. |
| **3. Run:ai `Project` can schedule GPU pods, but containers crash-loop with `Permission denied` loading `/nfs/checkpoints`** | `PodGroup` is scheduled and `nvidia-smi` succeeds inside the pod, but Python throws `PermissionError` on the model bucket or NFS prefix. | **Layer 4 Data Plane vs Layer 3 Kubernetes RBAC Mismatch:** Granting a user Run:ai `Project` quota to create GPU Pods does not automatically configure their `ServiceAccount` or NFS/S3 storage credentials. | Provision least-privilege, per-Project storage credentials during **Onboarding Gate 4 (`Data`)** and test with a scoped read/write probe before releasing the `Project` to users (`never` mount a shared cluster-admin storage key). |
| **4. Over-quota research lab's `72-hour` job is preempted every `2 hours` ("preemption thrashing")** | A long-running job repeatedly checkpoints and restarts every `2 hours` during daytime interactive notebook bursts, wasting network/NFS bandwidth. | **Missing Long-Job Preemption Guardrails:** Medium and long jobs were placed in the same flat preemption pool without age-based priority or over-quota thresholds. | Protect long jobs (`> 8 hours`) so they are only preempted when a team is `> 2x` over quota, add age-based priority boosting for older jobs, or schedule long jobs into a reserved off-peak window (`3:00 AM – 7:00 AM`). |
| **5. Simultaneous checkpoint writes from `1,000` GPUs saturate NFS and exceed `> 5%` checkpoint failure rate** | At the `1,000`-GPU scale, synchronized preemption or hourly checkpoints cause NFS timeouts and the `Failed checkpoint recovery > 5%` alert fires. | **Unsharded Storage & Unstaggered Checkpoint Burst:** `1,000` workers writing multi-gigabyte state dicts to a single NFS mount simultaneously saturate the storage fabric. | Write high-frequency (`every 100 steps`) checkpoints to node-local NVMe (`< 5 min` recovery), shard NFS mounts per department/team, and stagger/throttle asynchronous NFS flushes (`1–2%` overhead). |

Failure mode 1 is the one that costs the most, because it looks like a normal preemption on the dashboard. The job was stopped, the GPUs were freed, and the cluster behaved correctly. Only when the job restarts at epoch 0 does the loss become visible. The fix is to test resume in staging before preemption is ever turned on for that template.

Preemption should stay off for any template that has not proven it can resume correctly in staging. If you cannot show that resume works, leave preemption disabled for that template. A job that cannot be stopped safely should run with a reservation, not with a preemptible share.

## Hands-on lab

### Venue and scope

Picture a change that has to pass review before it reaches a production cluster. A quick local check that the figures still agree is the first gate. This lab runs locally with the Python 3 standard library, using `code/part11/run_ai_platform_view.py` and `code/part11/run_ai_platform_view_lab.py`. The standard library is the set of modules that ship with Python, so you do not need to install anything extra. It checks the seven-layer threat model, the four administrative planes, the six onboarding gates, and the contribution-weighted deficit fair-share scheduler. It also checks the preemption timeline, the research cluster total cost of ownership model, and the 1,024-GPU hybrid AI Factory design. The cluster commands in this chapter were not run on live hardware. Treat the lab as a check on the arithmetic and the design rules, not as proof that a real cluster behaves this way.

### Step 1: Run the self-checking Run:ai platform view and AI Factory design lab

The lab is a short script that prints a pass or fail line for each check. Each check repeats one fact from the chapter, so a failing line tells you which number or rule has drifted. From the repository root, you run the lab script.

```bash
python3 code/part11/run_ai_platform_view_lab.py
```

The block below shows what a passing run prints, so you can compare your own output against it.

```text
=== Chapter 11.19 Lab: The Run:ai Platform View, Governance & AI Factory Design ===
  [PASS] Volume 11 Ch 8 threat model spans 7 layers (Identity, Admission, Kubernetes, Data, GPU, Host, Observability)
  [PASS] Volume 11 Ch 8 separates controls across 4 administrative planes (Workload, Node, Management, Observability)
  [PASS] Volume 11 Ch 8 tenant onboarding verifies 6 sequential control gates before granting access
  [PASS] Professor A ($100K -> 500 GPU-hrs quota, 600 used) carries -100 GPU-hrs deficit into Month 2
  [PASS] Professor B ($50K -> 250 GPU-hrs quota, 100 used) carries +150 GPU-hrs surplus into Month 2
  [PASS] Combined Month 1 usage (600 + 100 = 700 GPU-hrs out of 750 quota) achieves 93% utilization
  [PASS] Contribution rule maps $10K hardware funding to 50 GPU-hours/month ($100K=500, $50K=250)
  [PASS] Under-quota team (400/500 = 80%) submitting a 2-GPU (< 4) job receives priority +0.3 (+0.2 + 0.1 boost)
  [PASS] Over-quota team (300/250 = 120%, -50 deficit) submitting an 8-GPU job receives negative priority -0.2
  [PASS] Research cluster workload mix is 60% short (<1h), 30% medium (1-8h), and 10% long (>24h)
  [PASS] Graceful preemption gives 30s SIGTERM checkpoint window, starts new job at 45s, and resumes old job at 90s (~2 min loss)
  [PASS] Long jobs (> 8 hours) are only preempted when a team exceeds 2x its quota
  [PASS] 25 nodes x 8 L40S GPUs = 200 GPUs at $12K ($2.4M hardware + $100K net + $200K NFS = $2.7M CapEx)
  [PASS] 200 GPUs x 400W = 80 kW x 8,760 hrs x $0.15/kWh = $105,120 (~$105K/yr) power OpEx
  [PASS] Total annual OpEx (~$0.9M/yr) divided by 1,051,200 GPU-hrs (60% util) yields $0.86/GPU-hour
  [PASS] Scaling 5x to 1,000 GPUs requires $13.5M CapEx and ~$4.5M/year OpEx with O(log n) hierarchical scheduling
  [PASS] Admin fairness dashboard targets Jain's fairness index > 0.85 and alerts when < 0.80
  [PASS] 4 DGX SuperPODs (128 nodes, 1,024 GPUs) split 75% (768 GPUs) to Slurm and 25% (256 GPUs) to Kubernetes + Run:ai
  [PASS] 768-GPU Slurm partition uses InfiniBand NDR fat-tree while 256-GPU Run:ai research partition uses RoCEv2 Spectrum-X + MIG
  [PASS] Storage layer pairs Lustre parallel file system with GPUDirect Storage (GDS) to bypass host CPU
  [PASS] Volume 11 Ch 7 distinguishes Run:ai (orchestration/quota/fairness layer) from MIG/time-slicing (hardware/plugin sharing)
  [PASS] Tiered checkpointing combines Local NVMe (< 5 min recovery), NFS (1-2% overhead every 8h), and nightly Tape (< 5% failure alert)
  [PASS] SR-IOV slices ConnectX NICs into VFs at the PCIe silicon level just as MIG slices GPUs into isolated compute/memory instances
  [PASS] Base Command Manager (BCM) PXE-boots the 1,024 nodes after Redfish APIs flash BIOS/firmware via BMC
  [PASS] University 50-team research cluster supports min 5m, median 2h, and max 72h jobs with 1 TB NFS quota per team

Summary: 25 passed, 0 failed out of 25 checks.
```

### Exercises

Try these six exercises on your own, using the lab output above as a reference.

- A customer says Run:ai slices the GPU. Is the customer right? Say what the GPU Operator does instead. Then say what the KAI Scheduler does, and what the Run:ai control plane does.
- Open `code/part11/run_ai_platform_view.py` and list the seven tenant boundary layers. Then list the four administrative planes. Finally, name the two checks that show Team A and Team B cannot see each other's MIG processes or Prometheus metrics.
- Two professors share the research cluster. Work out each one's Month 1 balance and Month 2 effective quota. Then find the cluster's Month 1 utilization. Last, score the priority of an under-quota two-GPU job and an over-quota eight-GPU job.
- A medium training job is preempted. Trace what happens at 0 seconds. Then trace what happens at 30 seconds, 45 seconds, and 90 seconds. Finally, compare recovery time and failure domain for checkpoints on Local NVMe, Shared NFS, and Nightly Tape.
- Cost the 200-GPU L40S cluster. What is the hardware CapEx? What is the total CapEx? What are the annual power cost and the total OpEx? Then work out the delivered GPU-hours per year at 60 percent utilization and the cost per GPU-hour. Finish with the figures for scaling to 1,000 GPUs.
- Walk through the six layers of the 128-node, 1,024-GPU AI Factory. Start with provisioning. Then cover the InfiniBand and RoCEv2 fabrics, Lustre with GPUDirect Storage, Slurm versus Kubernetes with Run:ai, and monitoring. For each layer, which choice did the design make? Why was it the right choice for that workload?

## Checkpoint questions

<details>
<summary>**1. What is the relationship between the commercial NVIDIA Run:ai platform and the open-source NVIDIA KAI Scheduler?**</summary>

After it acquired Run:ai, NVIDIA open-sourced the core Kubernetes GPU scheduling engine. That engine is KAI Scheduler, released under Apache 2.0 in early 2025. The commercial NVIDIA Run:ai Platform sits above it. It adds a multi-cluster control plane, Department and Project governance, and corporate single sign-on. It also brings self-service workload templates and chargeback analytics.
</details>

<details>
<summary>**2. Why is Run:ai not a GPU-sharing mechanism itself?**</summary>

Run:ai does not carve GPU silicon into MIG instances, and it does not create device-plugin time-sliced replicas. MIG, time-slicing, MPS, and vGPU are the sharing mechanisms at the node and device level. If you look at the stack, Run:ai sits above the device plugin. It handles workload orchestration, queueing, fairness, and quota. It decides which tenant workload receives which published GPU resource.
</details>

<details>
<summary>**3. List the seven layers of the Multi-Tenant Boundary and Threat Model.**</summary>

- Identity covers workload identity, RBAC, and short-lived tokens.
- Admission enforces signed images, restricted privilege, and no unauthorized host access.
- Kubernetes enforces Namespace, ResourceQuota, LimitRange, NetworkPolicy, and Pod Security admission.
- Data enforces separate storage credentials, scoped S3 and NFS prefixes, and encrypted paths.
- GPU matches dedicated whole GPUs, MIG, time-slicing, or vGPU to the tenant trust model.
- Host hardens the node OS, restricts SSH, and change-controls device-plugin and MIG configuration.
- Observability enforces tenant-scoped dashboards and redacted audit logs.
</details>

<details>
<summary>**4. How do you verify inside a multi-tenant MIG cluster that Team A cannot see Team B's GPU processes and Team B cannot query Team A's metrics in Prometheus?**</summary>

- For process isolation, you exec into Team A's pod on its MIG instance and run `nvidia-smi --query-processes=pid,process_name,gpu_memory_usage --format=csv`. Only Team A's container process should appear.
- For telemetry isolation, query Prometheus with Team B's bearer token for `nvidia_smi_memory_used_mib`. Filter the results for Team A's project name. Zero cross-tenant series should come back.
</details>

<details>
<summary>**5. What are the four administrative planes separated in the multi-tenant design, and why must a workload namespace never have authority over the Node or Management planes?**</summary>

- The Workload plane covers Pods, VMs, service accounts, images, and dataset access.
- The Node plane covers the host OS, device plugin, container runtime, GPU driver, and physical MIG state.
- The Management plane covers cluster admin, the Run:ai control plane, the vGPU license server, registry admin, and BMC or Redfish.
- The Observability plane covers role-scoped dashboards, metric retention, and audit logs.

A tenant who could alter the Node or Management plane could reconfigure MIG geometry or device plugins. That would disrupt every other tenant on the host.
</details>

<details>
<summary>**6. What are the six policy elements of a multi-tenant Fairness Contract?**</summary>

- Entitlement sets the baseline quota per tenant or project, measured in requested, allocated, and idle GPU-hours.
- Priority sets which service classes may preempt or borrow capacity.
- Borrowing sets when unused reserved capacity is reclaimable, the recall warning window, and the required checkpoint state.
- Limits set the maximum concurrent shared allocations, which prevents physical saturation.
- Cost sets the showback or chargeback unit and the guarantee level.
- Appeals set who resolves policy conflicts and tracks remediation dates.
</details>

<details>
<summary>**7. How do fairness controls operate across the three time scales?**</summary>

- At admission time, which is real time, class eligibility, quota, and approvals stop unauthorized or unbounded workloads from starting.
- At execution time, concurrency limits, protected MIG or dedicated pools, and priority preemption rules keep noisy neighbors from degrading active SLO workloads.
- At lifecycle time, measured in weeks and months, showback reports, reservation expiry reviews, and demand forecasting eliminate quota hoarding and profile fragmentation.
</details>

<details>
<summary>**8. What are the six sequential Tenant Onboarding Control Gates?**</summary>

- Identity verifies scoped tenant roles and ServiceAccount bindings.
- Workload runs an approved container image and manifest admission test.
- Network validates NetworkPolicy rules, proving that only required peers are reachable.
- Data runs a scoped read and write test, proving least-privilege access to artifacts and checkpoints.
- Capacity runs a controlled allocation test that verifies Queue quota and priority behavior.
- Observability performs a two-identity scope test, proving dashboards and logs do not leak cross-tenant context.
</details>

<details>
<summary>**9. In the research infrastructure design, what is the bimodal job duration distribution across short, medium, and long jobs?**</summary>

Job durations run from a 5-minute minimum, through a 2-hour median, up to a 72-hour maximum. If you split the workload, you get three buckets.
- Short jobs under 1 hour make up 60 percent of workloads. They run as non-preemptible interactive notebooks and hyperparameter probes.
- Medium jobs, between 1 and 8 hours, make up 30 percent of workloads. They are preemptible, with a 30-second `SIGTERM` checkpoint notice.
- Long jobs over 24 hours make up 10 percent of workloads. They are preempted only when a team exceeds twice its quota.
</details>

<details>
<summary>**10. Walk through the contribution-weighted quota and deficit-tracking calculation for Professor A and Professor B across Month 1 and Month 2.**</summary>

Each $10K of hardware investment entitles a lab to 50 GPU-hours per month.

```text
Professor A ($100K funded): 500 GPU-hours/month quota; uses 600 GPU-hours in Month 1 -> -100 GPU-hour deficit -> Month 2 effective quota = 500 - 100 = 400 GPU-hours.
Professor B ($50K funded): 250 GPU-hours/month quota; uses 100 GPU-hours in Month 1 -> +150 GPU-hour surplus -> Month 2 effective quota = 250 + 150 = 400 GPU-hours.
Total Month 1 usage: 600 + 100 = 700 GPU-hours out of 750 quota (93% utilization).
```
</details>

<details>
<summary>**11. Write the job priority scoring formula used by FairShareScheduler.score_job, and explain why it adds +0.1 for jobs requesting fewer than 4 GPUs.**</summary>

```text
deficit = (current_usage - quota) / quota
priority = -deficit + (0.1 if job.gpu_count < 4 else 0)
```

If you read the formula, you see that teams under quota have a negative deficit. That produces a positive priority score and moves their jobs to the front of the queue. The +0.1 bonus for small jobs requesting fewer than 4 GPUs helps pack small interactive requests into idle node gaps. It also reduces cluster fragmentation.
</details>

<details>
<summary>**12. Trace the exact preemption timeline at 0s, 30s, 45s, and 90s when a research training job is preempted.**</summary>

You can follow the preemption one step at a time. Each step below is a point on the clock.

- At 0 seconds, the scheduler sends `SIGTERM` to the container. The Python handler saves model, optimizer, epoch, and step state within 5 to 10 seconds.
- At 30 seconds, `SIGKILL` forcibly terminates the process if it has not exited cleanly.
- At 45 seconds, the higher-priority job starts on the freed GPUs.
- At 90 seconds, the preempted job restarts on available GPUs and resumes from its saved checkpoint. It loses about 2 minutes of wall-clock time and zero training steps.
</details>

<details>
<summary>**13. Compare the three tiers of checkpoint storage in the research infrastructure design.**</summary>

- Tier 1 writes to local NVMe every 100 steps or hourly, at zero additional hardware cost. It recovers in under 5 minutes and serves as a fallback if NFS disconnects.
- Tier 2 shared NFS enforces a 1 TB quota per team and writes every 8 hours. It adds 1 to 2 percent asynchronous overhead, and it survives a full node hardware failure.
- Tier 3 nightly tape archive runs off-hours with negligible overhead. It protects 72-hour runs against a catastrophic primary NFS storage failure.
</details>

<details>
<summary>**14. Calculate the 3-year CapEx, annual OpEx, and cost per GPU-hour for the 200-GPU L40S research cluster.**</summary>

```text
CapEx ($2.7M): 25 nodes x 8 L40S x $12K = $2.4M hardware + $100K network + $200K NFS storage = $2.7M.
Annual OpEx (~$0.9M/year): Power (200 x 400 W = 80 kW x 8,760 h x $0.15/kWh = $105,120 ~ $105K/yr) + Cooling ($350K) + Staff (1.5 FTE = $300K) + Maintenance ($150K) = ~$0.9M/year.
Cost per GPU-hour (~$0.86/GPU-hour): At 60% utilization (200 x 8,760 x 0.6 = 1,051,200 GPU-hours/year), $0.9M / 1,051,200 = ~$0.86/GPU-hour.
```
</details>

<details>
<summary>**15. What are the four administrative dashboard alert thresholds in the research infrastructure design for a shared research cluster?**</summary>

- Jain's Fairness Index dropping below 0.80, against a target above 0.85, automatically deprioritizes over-quota teams.
- Cluster utilization staying below 50 percent for 1 week signals a chance to onboard more workloads.
- Cluster utilization above 90 percent, past the 60 to 70 percent target band, triggers capacity expansion or quota tightening.
- Failed checkpoint recovery above 5 percent triggers an immediate NFS and storage health investigation.
</details>

<details>
<summary>**16. How do you prevent a research team's 72-hour job from being preempted every 2 hours during daytime bursts?**</summary>

- Require a team to exceed twice its quota before any long job over 8 hours can be preempted.
- Add age-based priority boosting, so older running jobs gain priority over time.
- Offer a dedicated off-peak reservation window from 3:00 AM to 7:00 AM, or let the lab fund more baseline quota.
</details>

<details>
<summary>**17. How do Redfish/BMC and NVIDIA Base Command Manager work together to provision 1,000+ bare-metal DGX nodes?**</summary>

- Out-of-band Redfish REST APIs talk to the dedicated Baseboard Management Controller on each motherboard. They flash BIOS, configure RAID, and enable PXE boot.
- NVIDIA Base Command Manager acts as the central DHCP and TFTP provisioning head node, and it PXE-boots all nodes. It streams a bit-for-bit identical software image into node RAM. That image holds the Linux OS, NVIDIA drivers, `MLNX_OFED`, and cluster agents.
</details>

<details>
<summary>**18. When should a Solutions Architect recommend Slurm, plain Kubernetes, or Kubernetes with Run:ai?**</summary>

- For massive, tightly coupled distributed training across 512 or 768 GPUs, you recommend Slurm. Those runs need millisecond gang scheduling and whole-job checkpoint restart.
- Recommend plain Kubernetes for stateless web microservices and CPU APIs. They do not need gang scheduling, hierarchical GPU fair-share queues, or fractional GPU memory bin-packing.
- Recommend Kubernetes with Run:ai and KAI Scheduler for multi-tenant research, fine-tuning, and inference. It mixes cloud-native flexibility with HPC-grade fair-share quotas, preemption, MIG orchestration, and dynamic fractional GPUs.
</details>

<details>
<summary>**19. Why do architect interview answers describe SR-IOV and MIG as philosophically the same thing for different pieces of silicon?**</summary>

- Single-Root I/O Virtualization, which you can picture as a slicer, partitions a physical ConnectX network adapter at the PCIe silicon level into isolated Virtual Functions. Those functions bypass the software hypervisor for line-rate RDMA and RoCE.
- Multi-Instance GPU partitions a physical GPU at the silicon level into isolated GPU instances. Each one gets dedicated streaming multiprocessors, HBM memory channels, and L2 cache banks. Together, MIG and SR-IOV give a tenant hardware-isolated compute and hardware-isolated networking.
</details>

<details>
<summary>**20. Walk through the 6-layer architecture for the 4-DGX-SuperPOD customer design.**</summary>

- Out-of-Band Management uses Redfish APIs to reach the BMCs across all 128 DGX nodes, and it unifies BIOS and firmware.
- Cluster Provisioning uses a highly available BCM head node. It PXE-boots all 128 nodes and 1,024 GPUs with a hardened OS, NVIDIA driver, and `MLNX_OFED` image.
- Networking pairs a non-blocking InfiniBand NDR fat-tree for the 75 percent, 768-GPU training partition with RoCEv2 on Spectrum-X Ethernet for the 25 percent, 256-GPU research partition.
- Storage deploys a Lustre parallel file system with GPUDirect Storage, which DMA-moves data directly from NICs to GPU VRAM.
- Orchestration runs Slurm on the 768-GPU foundation model partition. Kubernetes with Run:ai and MIG runs on the 256-GPU partition for the 10 internal research teams.
- Observability streams `DCGM-Exporter` metrics into Prometheus and Grafana across all 1,024 GPUs. Double-bit ECC faults trigger automatic node cordoning in BCM, Slurm, and Kubernetes.
</details>

## Sources and review notes

```text
Primary sources read in full for this chapter:
- Author's Volume 11 and Volume 23 notes:
  * nvidia-zero-to-hero/volume-11/chapter-07-kubernetes-scheduling-for-shared-gpus.md ("NVIDIA Operational Reference — Run:ai": Run:ai as a workload-orchestration, queueing, fairness, and quota layer above Kubernetes rather than a hardware GPU-sharing mechanism).
  * nvidia-zero-to-hero/volume-11/chapter-08-tenant-isolation-security-and-fairness.md (Figure 11.8.1 7-layer tenant boundary, MIG process & Prometheus query verification, 6 fairness policy elements, 4 administrative planes, 3 fairness time scales, 6 tenant onboarding gates, and the 3-tier university architecture).
  * nvidia-zero-to-hero/volume-23/chapter-12-system-design-research-infrastructure.md (50 research teams, 200 L40S GPUs across 25 nodes x 8 GPUs, bimodal duration 5 min / 2h median / 72h max, 60%/30%/10% split, $10K -> 50 GPU-hrs/month, Professor A $100K -> 500 uses 600 -> -100 deficit, Professor B $50K -> 250 uses 100 -> +150 surplus, 700/750 = 93%, FairShareScheduler.score_job(), 0s -> 30s -> 45s -> 90s SIGTERM checkpoint protocol, 3-tier NVMe/NFS/Tape storage, $2.7M CapEx, $0.9M/yr OpEx with $105K/yr corrected 80 kW power, $0.86/GPU-hr at 60% utilization, 1,000-GPU $13.5M CapEx / $4.5M/yr OpEx scaling, and Jain's fairness index > 0.85 / < 0.8).
  * nvidia-zero-to-hero/volume-23/chapter-13-ai-factory-architect-interview-cheatsheet.md (Redfish/BMC, Base Command Manager BCM, Slurm vs Kubernetes vs Run:ai, SR-IOV vs MIG, and the 4 DGX SuperPOD 128-node 1,024-GPU 75% 768-GPU Slurm + 25% 256-GPU Kubernetes/Run:ai system design).
- Book sources from the local TOON-RAG corpus:
  * Roland Huß et al., Generative AI on Kubernetes (O'Reilly, 2026), Chapter 7 (Job Scheduling Optimization, "NVIDIA KAI Scheduler" open-sourced after NVIDIA's acquisition of Run:ai).
- Related source files mapped in MIGRATION_MAP.md:
  * No separate nvidia-devops file was exclusively mapped to 11.19 in brief.py; this chapter synthesizes volume-11/chapter-07, volume-11/chapter-08, volume-23/chapter-12, volume-23/chapter-13, and Generative AI on Kubernetes Chapter 7.
```

### Run here

- `python3 code/part11/run_ai_platform_view_lab.py` passes all 25 checks.

### Explicitly labelled inferences

- Mapping the Run:ai Department and Project hierarchy to KAI Scheduler's two-level Queue custom resource follows Chapter 7 of *Generative AI on Kubernetes*.

### Not verified on live hardware

- All `kubectl` (`queue.yaml`, `kai.scheduler/queue`, `kai.scheduler/v1alpha1`, `kueue.x-k8s.io/v1beta1`, `resource.k8s.io/v1`, `SEVEN_TENANT_BOUNDARY_LAYERS`, `FOUR_ADMINISTRATIVE_PLANES`, `1.85` / `44` metrics, `volume-10/00c-slurm-bcm-interview-lab.md`, cross-referenced with Chapters `11.20`, `11.21`, `11.22`, `11.23`, and `11.25`), `nvidia-smi`, `curl`, and PyTorch `SIGTERM` checkpoint snippets are marked untested here and were not executed on a live GPU cluster.

### Not in the corpus

- Version-specific commercial Run:ai SaaS and self-hosted installer Helm values and licensing server endpoints are outside the local corpus.

### Corrections to the author's notes

- Corpus coverage: Run:ai product behavior across the control plane, projects, departments, and licensing is described in the Volume notes and books at a high level. Product names, licensing, and the relationship to the open-source KAI Scheduler change over time, so verify them with NVIDIA documentation before production deployment.
- KAI Scheduler check: this chapter's KAI details were compared with the upstream documentation as summarized in Chapter 11.14 and Chapter 11.17.
- The YAML manifests and commands are marked untested and were not applied to a live cluster.
- Arithmetic correction preserved from Volume 23 Chapter 12 Phase 6: 200 GPUs at 400 W equals 80 kW, which over 8,760 hours at $0.15 per kWh costs $105,120 per year, yielding roughly $0.9M per year in total OpEx and $0.86 per GPU-hour at 60 percent utilization.
