---
id: "ph-linux-02"
title: "Memory, CPU scheduling and cgroups"
sidebar_label: "2. Memory and CPU"
sidebar_position: 2
description: "Virtual memory, swap, the OOM killer, NUMA, the CPU scheduler and cgroups."
---
# Memory, CPU scheduling and cgroups

> **Purpose:** Build a working mental model and know where to look first during an incident. This is the interview-level overview; use the full Linux chapters for deep implementation and tuning.

## Interview quick pass

**Memory (30–45 sec).** Every process sees a virtual address space; the MMU and page tables translate virtual pages to physical frames, with the TLB caching translations. Linux uses demand paging and reclaims page cache before treating memory as exhausted. Diagnose pressure with `/proc/meminfo`, `vmstat`, PSI (`/proc/pressure/memory`) and cgroup counters—not `free` alone. In containers, distinguish host memory from the cgroup limit and inspect `memory.current`, `memory.max`, `memory.events` and `memory.pressure`. NUMA placement and huge pages matter for latency-sensitive GPU/DPDK workloads.

**CPU (30–45 sec).** The scheduler chooses runnable tasks from per-CPU run queues; CPU saturation is different from load caused by tasks blocked on I/O. Start with `uptime`, `mpstat -P ALL 1`, `vmstat 1`, `pidstat -u -w 1` and per-cgroup `cpu.stat`. Check throttling (`nr_throttled`, `throttled_usec`) before increasing CPU requests or changing scheduler settings.

**Triage rule:** determine whether the bottleneck is capacity, contention, reclaim/thrashing, NUMA locality or a container limit before tuning.

## 1.17 Memory management: virtual memory, NUMA, huge pages, OOM

### 1. Memory at a glance

![Linux memory at a glance: virtual versus physical, page cache, anonymous memory, free -h and /proc/meminfo](/img/linux-prelims/11-memory-overview.jpg)
*Figure: virtual versus physical memory, memory types, free and available, key commands and troubleshooting.*
Before the details, follow one process's memory to where it actually lives. A process sees one large, private block of addresses, but those addresses land in several places. Some sit in RAM, some wait on disk, and some are only promises. The diagram shows the paths a page can take.

### 2. Virtual memory and paging

![Virtual memory, paging, overcommit and memory hardware](/img/linux-prelims/11b-virtual-memory-hw.jpg)
*Figure: virtual memory, page tables, TLB, page faults, overcommit and memory hardware.*
A program can ask for far more memory than the machine has free, and the request still succeeds. To see why, you need two ideas. Main memory is the physical RAM in the machine, also called DRAM. Virtual memory is something else: an abstraction that each process and the kernel see as their own address space.

### 3. Memory hardware and NUMA

CPU caches (L1/L2/L3) are much faster and smaller than DRAM. DRAM bandwidth and memory locality can become bottlenecks even when CPU utilisation is high. **ECC** detects and corrects many memory errors; monitor corrected-error trends with EDAC/`rasdaemon`.
GPUs have separate high-bandwidth memory (**HBM**). Host DRAM, GPU HBM and device memory are distinct resources; do not confuse host RAM usage with GPU VRAM usage.

### 7. NUMA in practice

![NUMA and huge pages: nodes, numactl, numastat, local versus remote access, THP versus explicit huge pages](/img/linux-prelims/13-numa-hugepages.jpg)
*Figure: NUMA topology, local and remote access, numactl policies, THP versus explicit huge pages.*
NUMA settings only help once you know the layout of your machine. Start by discovering the topology, and read the distance matrix before you bind anything. Binding to the wrong node is worse than not binding at all, because it looks deliberate.
```

Use `numastat -p PID` to see where a process's memory resides. Rising remote/other-node allocation counters can indicate poor locality, but interpret them with the workload's binding policy and available memory.

#### Policies and binding

The default policy is local allocation with first touch. A page lands on the node of the CPU that first writes it. That rule is sensible until a buffer is shared. If one thread initialises a huge buffer and other threads on a different node use it, that buffer is entirely remote for them. The other policies are bind, which uses only the named nodes; preferred, which tries a node and falls back; interleave, which spreads pages round-robin across nodes and suits data that every CPU reads; and local, which is the default.

```bash

### How it fails

Use this list as a map from symptom to likely cause. Each entry names the check to run first, so start there. Check the named counters before you change a setting.
1. **Exit code 137 / "Killed".** This is an OOM kill. Check `dmesg -T | grep -i -E 'oom|killed process'` and `memory.events oom_kill`. Then decide whether it was a cgroup OOM, which points to a limit that is too low or a leak, or a global one.

**Common failure patterns**
1. **Exit code 137 / "Killed".** This is an OOM kill. Check `dmesg -T | grep -i -E 'oom|killed process'` and `memory.events oom_kill`. Then decide whether it was a cgroup OOM, which points to a limit that is too low or a leak, or a global one.
2. **"Free memory is 0" panic.** Someone misread `free`. Look at `available` and PSI instead. The memory is probably cache, and the kernel will hand it back when asked.
3. **System slow, high load, `kswapd` busy or `sys` time high.** Memory pressure is the likely cause, through direct reclaim or THP compaction. Check PSI, `sar -B` and `/proc/vmstat`.
4. **Swapping a GPU job.** The node has swap enabled and swappiness is at its default, so pages from the job are going to disk. Lower swappiness or disable swap, and find the oversized consumer.
5. **Cross-socket slowdown.** One rank is fine and another is slow, and `numastat` shows remote traffic. The loader sits on the wrong NUMA node. Check `numastat -p`, bind with `numactl`, and compare against `nvidia-smi topo -m`.

## 1.18 CPU scheduling and cgroups v1 and v2

### 1. CPU basics

![CPU basics and observing CPUs: cores, threads, load, run queue, iowait, steal](/img/linux-prelims/14b-cpu-basics-observe.jpg)
*Figure: CPU topology, load average, run queue, iowait and steal, and how to read mpstat.*
Suppose two identical nodes run the same job, and one of them is consistently slower. Same image, same data, same GPU model. Before you blame the code, look at how the CPU is built, because the layout decides which threads compete for which resources.

### 2. The Linux scheduler

![The Linux scheduler: run queues, load average, context switches, steal time, cgroup CPU control and diagnostic flow](/img/linux-prelims/14-cpu-scheduler.jpg)
*Figure: scheduler run queues, load average, saturation, steal, cgroup v2 CPU control and a diagnostic flow.*
#### Run queues, time sharing, preemption, load balancing
```bash
chrt -p $$                          # policy and priority of this shell
sudo chrt -f 50 ./latency_task      # run with SCHED_FIFO priority 50
sudo chrt -r 10 -p PID              # set RR priority on a running task
chrt -m                             # priority ranges per policy
ps -eo pid,cls,rtprio,ni,pri,comm | head      # CLS: TS (normal), FF (FIFO), RR, B (batch), ISO, IDL, DLN
ulimit -r; cat /proc/sys/kernel/sched_rt_runtime_us /proc/sys/kernel/sched_rt_period_us
```

### 3. Observing CPUs

Suppose a node's load average looks alarming, and a colleague asks whether the CPUs are actually busy. Several commands can answer that question, and each one shows a different part of the picture. The block below lists the most useful ones.
Each command answers a different question, so read them with a question in mind. Some ask how busy the CPUs are, and others ask how much of that busy time is really waiting. Here is how to read the most useful ones.

### 6. cgroups v2 by hand

![cgroups v2 by hand and the CPU controller: weight, quota, throttling](/img/linux-prelims/15b-cgroups-v2-cpu-controller.jpg)
*Figure: cgroup v2 files, delegation, cpu.weight, cpu.max, cpu.stat throttling.*
You rarely create cgroups manually in production; systemd, containerd, Kubernetes and Slurm manage them. Still, know the cgroup v2 interface: directories represent groups, controller files enforce limits, `cgroup.procs` lists/moves processes, `cgroup.controllers` shows available controllers, and `cgroup.subtree_control` enables controllers for child groups.

### 10. Troubleshooting

When a node gets slow, start with the flowchart below. It walks you through the first questions to ask, in the order that saves the most time.
Read the flowchart from the top, one question at a time. Each answer sends you to a different family of fixes.

## What to be able to explain
- Explain the main components and the order in which work flows through them.
- Describe one common failure and how you would narrow it down using evidence.
- Name the first few commands or logs you would inspect, and explain what each tells you.
- Connect the concept to a Linux host, container, Kubernetes node or GPU workload where relevant.
