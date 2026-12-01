---
id: "ph-linux-08"
title: "Performance method and tools"
sidebar_label: "8. Performance and tools"
sidebar_position: 8
description: "The USE method, the 60-second checklist, drill-down, and the main observability tools: sar, perf, bpftrace."
---
# Performance method and tools

> **Purpose:** Build a working mental model and know where to look first during an incident. This is the interview-level overview; use the full Linux chapters for deep implementation and tuning.

## Interview quick pass

**Method (30–45 sec).** Start with a measurable symptom and a baseline; define the affected workload and time window; apply USE (utilisation, saturation, errors) to each resource; then drill down from host to process, syscall and code path. Correlate metrics, logs and traces, change one variable at a time, and verify the result. Do not tune from a single snapshot.

**Tool selection:** counters for continuous health (`sar`, `vmstat`, `iostat`); per-process accounting (`pidstat`, `atop`); sampling profiles (`perf record/report`); event tracing (`ftrace`, BPF/bpftrace); and application-level latency histograms/traces. Use the least intrusive tool that can answer the question.

**Interview trap:** high load average does not prove CPU saturation; it also includes uninterruptible tasks. Separate CPU run-queue pressure from I/O wait and blocked tasks.

## 1.23 Performance methodology: USE, workload characterisation, drill-down

### 1. What "systems performance" covers

Start with a distributed training job that runs slower than you expect. One step is slow, but the reason could sit almost anywhere along the path the work travels. Systems performance is the study of that whole path, from the application down to the hardware. The path covers the application, the libraries, the runtime, the kernel, the drivers, the hardware and the network. For a distributed job it also covers every server and service involved, which is where the search becomes wide.
Walk that path once for a training job. The work leaves the data store and crosses the network filesystem and the CPU data pipeline. It continues through host memory, PCIe and the GPU. Then it reaches NVLink and NVSwitch, the NIC and fabric, and the collective library. Any one of those hops can be the slow one. If you have no diagram of that path, draw one first, because you cannot analyse what you have not mapped.

### 2. Vocabulary and concepts

Performance talk uses a few words loosely, and two engineers can argue for an hour before noticing they mean different things. So pin the words down before you measure anything. This chapter uses throughput for the rate of work done, such as requests, tokens or samples per second, and IOPS for operations per second. Latency is the time an operation spends waiting before service starts, and response time is waiting plus service.
Utilisation is the fraction of an interval a resource was busy. Saturation is work that cannot be serviced yet and waits in a queue. Errors are failed or retried operations, which are cheap to check and often decisive. The bottleneck is the resource that limits the whole system, and removing one reveals the next.

### 3. The problem statement comes first

Suppose someone tells you the nightly training run is slower than it used to be. This is the moment where three engineers give three different guesses. Before you log in, stop and ask questions instead. Often the answers alone reveal the cause, even over the phone, and you save the trip entirely.
Ask these six questions first.

### 4. Anti-methods and good methods

Picture the engineer who starts with the tool they know best, because the tool is comfortable and the question is not. A method exists to stop that. It fixes the order of the questions, so your favourite tool comes after the evidence rather than before it. The table compares the habits that waste time with the ones that work.
Take the three anti-methods first, because you will meet them in yourself. Streetlight finds an issue, but not necessarily the issue you need. Random change may make a number look better, but you cannot explain why. Blame-someone-else hands your problem to another team with no evidence, which is how a ticket bounces for a week.

### 5. The Linux 60-second checklist

![Performance methodology: USE method and the 60-second checklist](/img/linux-prelims/57a-perf-methodology.jpg)
*Figure: Systems performance methodology from problem statement to drill-down.*
A host is slow, and someone wants an answer now. Run these commands in the first minute of any investigation on a Linux host. The list is deliberately short, because this is a first look and not the whole investigation. Each one is covered in later chapters, where you will learn to read its output properly. Here, read each output once before you move on.

## 1.24 Observability tools: perf, ftrace, BPF and bpftrace

### 1. Tool coverage: what can each tool see?

Suppose a training job is slow and you finally have a shell on the node. Before you type anything, picture the machine the way the tools see it. At the top are applications, then system libraries, then the system-call interface. Below those sit the kernel subsystems: VFS and filesystems, the scheduler, the memory manager, TCP/IP and the block layer. Device drivers and devices sit at the bottom.
Most tools focus on one resource. A few are **multi-tools** that reach every layer, and those are `perf`, Ftrace, BCC and bpftrace.

### 2. Tool types

A node is slow, and a dozen tool names are competing for your attention. Two questions sort them faster than any list of names. The first asks whether a tool looks at the whole system or at one process. The second asks whether it counts things or reacts to events. The table places common tools on that grid.
#### Fixed counters

### 4. sar: system activity reporter

A job failed at 02:40 last night. By the time you log in, every counter looks healthy again. `sar` is the counter-based monitor from the `sysstat` package, and it was built for that exact moment, because it keeps history.
Two parts make it work. The collector, `sadc`, runs from cron or a systemd timer and archives system-wide statistics. The reporter, `sar` with `sadf`, reads those statistics back. The archive covers CPU, memory, paging, swap, I/O and block devices. It also covers network interfaces and protocols such as TCP, UDP, ICMP and IP errors. Interrupts, softirqs, context switches, load, run queue, power, temperature and fan sensors, and filesystems are included too. Add `-S XALL` for more breakdowns.
```

Collect at 1 to 5 minute intervals when you want history. Use live mode, `sar 1`, when you need to see per-second behaviour. As section 6 of 1.23 explains, five-minute averages hide bursts.

### 6. perf

![Performance tools: sar, perf, BPF and choosing a tool](/img/linux-prelims/57b-perf-tools.jpg)
*Figure: Which performance tool sees what, and how to choose one.*
Suppose the job is slow and you suspect the CPU side. `perf` is the first lens to reach for. It is the official Linux profiler. It is a multi-tool that lives in the kernel source tree, under `tools/perf`, and it front-ends the kernel's `perf_events` subsystem. It began with PMC counting and sampling. It later grew to trace tracepoints, kprobes, uprobes and USDT. It also gained subcommands for the scheduler, locks, memory and cache-line analysis. `perf` is especially good at **CPU profiling**, which samples stack traces. It also handles **PMC analysis** of the microarchitecture, and **scheduler tracing**. Use it to answer four kinds of question. Which code paths use the CPU? Are the CPUs stalled on memory? Why do threads leave the CPU? What does the disk I/O pattern look like?

### 8. BPF, BCC and bpftrace

Suppose you want a histogram of `read()` sizes across the whole machine, updated live. What would you even write that in? **Extended BPF (eBPF)** is a safe virtual machine inside the kernel, and it is the third lens. You load small programs, and they run when events fire. Those events can be tracepoints, kprobes, uprobes, USDT, timers, perf events or network hooks. The kernel **verifier** checks that the program cannot crash the kernel, using bounded loops and memory-safe access. Only then does the program get JIT-compiled.
Unlike older tracers, BPF is programmable. A program can filter events and store state in **maps**, such as hash tables, arrays, per-CPU maps and histograms. A map is a small key-value store that lives in the kernel and survives between events. A program can compute latency too. It aggregates **in the kernel** and sends only summaries to user space. That makes per-event latency histograms and stack counting affordable on production systems. Copying every event to user space would drown those systems. BPF also powers networking (XDP, tc, Cilium), security (Falco, Tetragon, seccomp-bpf) and observability products. This chapter covers the tracing front ends.

## What to be able to explain
- Explain the main components and the order in which work flows through them.
- Describe one common failure and how you would narrow it down using evidence.
- Name the first few commands or logs you would inspect, and explain what each tells you.
- Connect the concept to a Linux host, container, Kubernetes node or GPU workload where relevant.
