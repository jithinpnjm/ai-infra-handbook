---
id: "qb-09"
title: "GPU workloads, GPU networking and Slurm: the basics"
sidebar_label: "8. GPU, GPU networking, Slurm"
sidebar_position: 8
description: "Simple, important questions on GPUs in Kubernetes, GPU networking (NVLink, InfiniBand, RoCE, NCCL) and Slurm, with three figures."
---

# GPU workloads, GPU networking and Slurm: the basics

Short and simple. Learn the one-line answers first; the detail is there if you are asked to go deeper.

## A. GPUs in Kubernetes

![GPUs in Kubernetes](./img/qb-gpu-k8s.svg)

*Figure G1: from node driver to running pod, with the common failures.*

{/* notes:qb-gpu-k8s */}
**Notes for this figure**

**Common failures and the first command**

- Pod Pending: not enough free GPUs, or no toleration for the GPU taint -&gt; kubectl describe pod (FailedScheduling).
- Node shows 0 GPUs: device plugin pod crashed or driver not loaded -&gt; kubectl -n gpu-operator get pods; nvidia-smi on the node.
- nvidia-smi fails inside the pod: driver / toolkit version mismatch -&gt; check the runtime class and toolkit logs.
- Xid errors in dmesg (GPU fell off the bus, ECC error): drain the node, run DCGM diagnostics (dcgmi diag -r 2), replace if it repeats.
- GPU underused: data loading or CPU-bound input, small batch, network wait in NCCL -&gt; DCGM_FI_DEV_GPU_UTIL, nvidia-smi dmon.
- Training job hangs after some steps: one rank died or a network path failed -&gt; check NCCL logs, restart the whole job (all ranks must be alive).

{/* /notes */}

### 1. How does a pod get a GPU?
The node has the **NVIDIA driver** and the **container toolkit**. A **device plugin** tells the kubelet how many GPUs exist (`nvidia.com/gpu: 8`). A pod asks for them under `resources.limits` (`nvidia.com/gpu: 2`). The scheduler places the pod on a node with that many free GPUs; the kubelet and runtime then mount `/dev/nvidia*` and the driver libraries into the container. The **GPU Operator** installs and manages all of this (driver, toolkit, device plugin, DCGM exporter, node labels).
```yaml
resources:
  limits:
    nvidia.com/gpu: 2
```

### 2. Why do GPU requests go in `limits`?
GPUs are an "extended resource" and are whole units. A limit alone is used as the request; a request alone is not allowed; if both are given they must be equal. You cannot ask for half a GPU this way.

### 3. How do you share one GPU?
Whole GPU (default and safest), **MIG** (hardware slices of an A100/H100 with isolated memory), or **time-slicing** (pods take turns, no memory isolation). Use MIG for many small inference pods.

### 4. How do you keep normal pods off GPU nodes?
Taint the GPU nodes (`nvidia.com/gpu=present:NoSchedule`) and add a matching toleration only to GPU pods. Use node labels from GPU feature discovery to pick the GPU type.

### 5. A GPU pod is Pending. What do you do?
`kubectl describe pod` → `FailedScheduling`: not enough free GPUs, missing toleration, node selector mismatch, or the node shows 0 GPUs. Check `kubectl describe node` for `nvidia.com/gpu` under Capacity/Allocatable.

### 6. The node shows 0 GPUs. Why?
The device plugin pod is down or the driver is not loaded. `kubectl -n gpu-operator get pods`, `nvidia-smi` on the node, `dmesg | grep -i nvrm`, driver/toolkit version mismatch after an upgrade.

### 7. How do you monitor GPUs?
**DCGM exporter** exposes GPU metrics to Prometheus (utilisation, memory used, temperature, power, ECC and Xid errors). On a node: `nvidia-smi`, `nvidia-smi dmon`, `dcgmi diag -r 2` for a health test. Alert on temperature, ECC errors, Xid errors and idle-but-allocated GPUs.

### 8. What is an Xid error?
A GPU error code the driver logs to `dmesg` (e.g. a GPU that fell off the bus, a memory (ECC) error, a hung kernel). One-off: investigate; repeated: **drain the node** (`kubectl cordon`, `drain`), run diagnostics, and replace the GPU or send it for repair.

### 9. The GPUs are allocated but utilisation is low. Why?
Usually the GPU is waiting: slow data loading or CPU preprocessing, a small batch, storage reads, or waiting for other GPUs over the network (NCCL). Check `nvidia-smi dmon`, CPU use, I/O wait and the NCCL logs. Allocated is not the same as busy.

## B. GPU networking

![GPU networking](./img/qb-gpu-network.svg)

*Figure G2: GPUs inside a server (NVLink/NVSwitch) and between servers (InfiniBand or RoCE).*

{/* notes:qb-gpu-network */}
**Notes for this figure**

**In simple words**

- Training splits work over many GPUs; they must constantly exchange results (all-reduce). Slow links make GPUs wait, so the network decides training speed.
- NVLink/NVSwitch: fast links between GPUs in one server.  InfiniBand or RoCE: fast, low-latency links between servers.
- NCCL: the library that does GPU collectives (all-reduce); it chooses NVLink inside a node and the network between nodes.
- GPUDirect RDMA: the NIC reads and writes GPU memory directly, skipping the CPU and system memory.
- RoCE needs a lossless Ethernet (PFC, ECN, correct MTU); InfiniBand is lossless by design. A single bad cable or wrong setting slows the whole job.
- Check: nvidia-smi topo -m (how GPUs and NICs connect)   nvidia-smi nvlink -s   ibstat / ibv_devinfo (port state, rate)   rdma link   ethtool
- Test: nccl-tests all_reduce_perf (compare bandwidth with the expected value)   ib_write_bw between two nodes   NCCL_DEBUG=INFO for which path it chose.
- Symptoms: low all-reduce bandwidth, one slow node ("straggler"), job hangs, NCCL timeout. Look for link flaps, errors counters, wrong MTU, a NIC running at lower speed.

{/* /notes */}

### 10. Why does the network matter so much for training?
Training spreads work over many GPUs, and they must constantly exchange results (all-reduce). If the links are slow, GPUs wait. The slowest link or the slowest node (a "straggler") sets the speed of the whole job.

### 11. What are NVLink, NVSwitch, InfiniBand and RoCE?
**NVLink/NVSwitch**: very fast links between GPUs **inside one server**. **InfiniBand**: a very fast, low-latency, lossless fabric **between servers**. **RoCE**: the same RDMA idea over Ethernet; needs a **lossless** Ethernet setup (PFC, ECN, correct MTU). A typical 8-GPU server has about one NIC per GPU, connected to leaf/spine switches ("rails").

### 12. What are NCCL and GPUDirect RDMA?
**NCCL** is the library that runs GPU collective operations (all-reduce, all-gather). It uses NVLink inside a node and InfiniBand/RoCE between nodes. **GPUDirect RDMA** lets the NIC read and write GPU memory directly without passing through the CPU and system memory, which saves latency and bandwidth.

### 13. A multi-node training job is slow or hangs. What do you check?
1. All ranks alive? (one dead process hangs the others.) 2. `NCCL_DEBUG=INFO` to see which transport it chose (it may have fallen back to slow TCP). 3. Run `nccl-tests` (`all_reduce_perf`) and compare with the expected bandwidth. 4. Link state and speed: `ibstat`, `ibv_devinfo`, `rdma link`, `ethtool`; link flaps and error counters. 5. Topology: `nvidia-smi topo -m`. 6. A single slow or bad node (swap it out). 7. MTU and PFC/ECN settings on RoCE.

### 14. How do GPU networks connect to Kubernetes?
Normal pod traffic uses the CNI over Ethernet. High-speed GPU traffic often uses extra interfaces: **Multus** (a second NIC in the pod), SR-IOV or the RDMA device plugin, and `hostNetwork` or host devices, so NCCL can use the InfiniBand/RoCE NICs directly. Check inside the pod: `ip a`, `ibstat`, `nvidia-smi topo -m`.

## C. Slurm

![Slurm](./img/qb-slurm.svg)

*Figure G3: how a Slurm job runs, the commands and common reasons for pending.*

{/* notes:qb-slurm */}
**Notes for this figure**

- Why is my job pending? squeue -j JOBID -o "%R" shows the reason; scontrol show job; sinfo to see free GPUs.
- Node in drain or down: scontrol show node NAME shows the Reason (bad GPU, ECC, NHC check failed). Fix, then scontrol update nodename=NAME state=resume.
- GPUs are scheduled as GRES (gres=gpu:8). cgroups give each job only its GPUs, CPUs and memory.
- Slurm vs Kubernetes: Slurm = batch queue for HPC and training (fixed nodes, gang start, fair share). Kubernetes = long-running services and flexible workloads.
- Same Linux underneath: both use cgroups, namespaces (optional in Slurm), the same GPU drivers and the same InfiniBand network.
- Multi-node training in Slurm: srun starts one process per GPU on every node; they find each other through MASTER_ADDR / rank variables, then NCCL connects them.

{/* /notes */}

### 15. What is Slurm and how does it differ from Kubernetes?
Slurm is a **batch scheduler** for HPC and training clusters: you submit a job, it waits in a queue, starts when the requested nodes and GPUs are free, runs and ends. Kubernetes is built for long-running services and flexible workloads. Both use the same Linux underneath: cgroups, GPU drivers, InfiniBand.

### 16. What are the Slurm components?
`slurmctld` (controller: queue, scheduling, state), `slurmd` (daemon on every compute node that starts jobs), `slurmdbd` (accounting database), and the client commands (`sbatch`, `srun`, `squeue`, `sinfo`, `scancel`, `scontrol`, `sacct`).

### 17. How do you run a GPU job?
```bash
#!/bin/bash
#SBATCH --job-name=train
#SBATCH --partition=gpu
#SBATCH --nodes=2 --ntasks-per-node=8
#SBATCH --gres=gpu:8
#SBATCH --time=04:00:00
srun python train.py
```
Submit with `sbatch job.sh`. GPUs are scheduled as **GRES** (`--gres=gpu:8`); cgroups give the job only its GPUs, CPUs and memory.

### 18. How do you see the state of the cluster and jobs?
`squeue -u me` (R running, PD pending), `sinfo -N -l` (node states: idle, mix, alloc, drain, down), `scontrol show job ID`, `scontrol show node NAME`, `sacct -j ID` (history and exit codes), `scancel ID`.

### 19. A job is pending. Why?
`squeue -j ID -o "%R"` shows the reason: **Resources** (waiting for free nodes/GPUs), **Priority** (others ahead), **ReqNodeNotAvail** (a requested node is drained or down), a QOS or account limit. Look at `sinfo` for free GPUs and at the partition limits.

### 20. A node is in `drain` or `down`. What now?
`scontrol show node NAME` shows the **Reason** (health check failed, bad GPU, ECC error, unresponsive). `drain` means no new jobs but running ones finish. Fix the cause (`nvidia-smi`, `dmesg`, `dcgmi diag`, network), then `scontrol update nodename=NAME state=resume`.

### 21. How does multi-node training start in Slurm?
`srun` launches one process per GPU on every node and sets rank environment variables (`SLURM_PROCID`, `SLURM_LOCALID`). The processes find the first node's address (`MASTER_ADDR`), initialise the framework (e.g. PyTorch distributed), and NCCL then connects the GPUs.

### 22. One sentence to connect it all.
A GPU job is a Linux process with cgroup limits and device access on a node with a driver; Kubernetes or Slurm decides **where** it runs; NVLink and InfiniBand/RoCE decide **how fast** many of them work together; DCGM and the logs tell you **when something is wrong**.
