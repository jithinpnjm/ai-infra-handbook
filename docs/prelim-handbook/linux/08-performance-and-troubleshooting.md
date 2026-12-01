---
id: "ph-linux-08"
title: "Performance method and tools"
sidebar_label: "8. Performance and tools"
sidebar_position: 8
description: "The USE method, the 60-second checklist, drill-down, and the main observability tools: sar, perf, bpftrace."
---

# Performance method and tools

## 1.23 Performance methodology: USE, workload characterisation, drill-down

### 1. What "systems performance" covers

A distributed training job runs slower than expected. The reason could sit anywhere along the path the work travels: application, libraries, runtime, kernel, drivers, hardware and network, and for a distributed job every server and service involved. For a training job that path runs from the data store across the network filesystem and CPU data pipeline, through host memory, PCIe and the GPU, then NVLink and NVSwitch, the NIC and fabric, and the collective library. Any hop can be the slow one. If you have no diagram of that path, draw one first, because you cannot analyse what you have not mapped.

Performance work aims at one of three goals: reduce **latency** (user experience, step time, time to first token), raise **throughput** (rate of completed work), or reduce **cost** by removing waste. On GPU clusters idle accelerators dominate cost, so cost reduction usually means raising **goodput**, the useful work per GPU-hour. Hard problems cross team boundaries (network, storage, application), which is why a shared method matters more than any single expert.

#### Two perspectives

- **Resource analysis** (the administrator's view) starts with resources and their metrics (IOPS, throughput, utilisation, saturation, errors). It serves capacity planning and one question: is any resource at its limit?
- **Workload analysis** (the developer's and SRE's view) starts with the work applied and the service's response (request rate, latency, errors). The attributes of the workload (who, what, why, how much) reveal unnecessary or unbalanced work. The fastest request is the one you do not make.

Hard problems benefit from both views.

### 2. Vocabulary and concepts

Pin the words down before you measure. **Throughput** is the rate of work done (requests, tokens or samples per second) and **IOPS** is operations per second. **Latency** is time waiting before service starts, and **response time** is waiting plus service. **Utilisation** is the fraction of an interval a resource was busy. **Saturation** is work that cannot be serviced yet and waits in a queue. **Errors** are failed or retried operations (cheap to check and often decisive). The **bottleneck** is the resource that limits the whole system, and removing one reveals the next. Say each number with its unit and interval: "tokens per second per GPU, averaged over 60 s" is actionable, "throughput is high" is not.

**Bandwidth** is the maximum possible throughput, while throughput is the rate achieved. A device can be 100% busy and still accept more work (an NVMe drive with a deep queue), because busy and full are different. A cache hit ratio is not linear in benefit: going from 98% to 99% matters far more than 10% to 11%, since what counts is how many misses are left.

#### Latency and time scales

Convert everything to time, the one currency every component accepts: you cannot compare 100 network I/Os with 50 disk I/Os, but you can compare 100 ms of network time with 50 ms of disk time. The table scales a 0.3 ns CPU cycle to one second.

| Event | Typical latency | Scaled |
|---|---|---|
| CPU cycle | 0.3 ns | 1 s |
| L1 cache | 1 ns | 3 s |
| L2 cache | 3 ns | 10 s |
| L3 cache | 10 ns | 33 s |
| DRAM | 100 ns | 6 minutes |
| NVMe / flash I/O | 10 to 100 µs | 9 to 90 hours |
| Rotational disk I/O | 1 to 10 ms | 1 to 12 months |
| Same-datacentre network round trip | 50 µs to 0.5 ms | days |
| InfiniBand RDMA one-way (switched) | about 1 to 2 µs | hours |
| Cross-continent network (SF to NY) | 40 ms | 4 years |
| TCP retransmit timeout | 1 to 3 s | centuries |

AI-relevant orders of magnitude (verify on your platform): HBM access hundreds of ns, an NVLink hop around a microsecond or less, a GPU kernel launch a few microseconds, NCCL small-message latency tens of µs within a node and tens to hundreds across nodes, and a checkpoint write to a parallel filesystem seconds to minutes. Use the table to spot physically implausible results: a "10 µs" disk read is really a cache hit.

#### Other concepts

- **Trade-offs.** You can rarely have good, fast and cheap at once. Many pit CPU against memory (cache or recompute). A small filesystem record size suits random I/O, a large one streaming.
- **Tune close to the work.** Eliminating a database query in the application can give 20x, tuning a storage device 20%. For AI, removing a pointless host-device copy or fusing kernels beats tuning TCP buffers. Still observe at the OS level too.
- **Know when to stop.** Stop when you have explained the bulk of the problem (a 3x CPU rise where your cause accounts for 12% of CPU is *not* explained), or when the potential gain is smaller than the cost of analysis. At GPU-cluster scale one percent of goodput is real money.
- **Copied tunables go stale.** Values from blogs, vendor slides or last year's cluster may be wrong for your hardware or work around bugs already fixed. Keep each tunable in version control with a comment on why it is set and when to re-check it.
- **Load or architecture?** Too much load looks like a multithreaded app busy on all CPUs with requests queueing. Poor architecture looks like a single-threaded app saturating one core while 63 idle, or threads contending for one lock. A steady request rate with rising duration points at architecture or resources, while rate and duration both rising point at load.
- **Scalability** is linear at first, then reaches a knee where contention begins, and can decline because of coherence overheads. Memory (when paging starts) and disks degrade fast, CPU slowly. Services that return errors instead of queueing (a 503) keep response times flat but fail requests.
- **Metrics are not free or perfect.** Collecting them costs CPU (observer effect), and they can be wrong, stale, or defined differently between versions. Verify surprising numbers with a second source.
- **Caches** are tracked by hit ratio and miss rate and described as cold, warm or hot. A 600 GB flash cache fed at 16 MB/s takes ten hours to warm, so benchmarks must report cache state. On AI jobs that means the page cache, dataset caches, first epoch versus later epochs, and the GPU allocator's cache.
- **Known-knowns, known-unknowns, unknown-unknowns.** You know the CPU is 10% busy; you know you have not looked at interrupt load; you do not know interrupts consume cores. A resource-by-resource checklist like USE is built to expose the last kind.

### 3. The problem statement comes first

When someone says the nightly training run is slower than it used to be, ask before you log in. The answers alone often reveal the cause.

1. What makes you think there is a performance problem? Which metric looks wrong?
2. Has the system ever performed well? (regression, or never good)
3. What changed recently? (software, firmware, driver, kernel, hardware, load, data, configuration, neighbours)
4. Can the problem be expressed as latency or runtime? (step time, tokens per second, time to first token, job duration)
5. Does it affect other users, nodes and jobs, or only this one?
6. What is the environment? (hardware, versions, topology, scheduler, container and library versions)

For GPU work add: model and batch size, parallelism strategy, node and GPU count, expected throughput and where the expectation came from, constant or periodic slowdown, all ranks slow or one straggler, reproducible on one node? Write the answers down. They become the problem statement you test against and the record that shows whether your fix worked.

### 4. Anti-methods and good methods

A method fixes the order of the questions, so your favourite tool comes after the evidence, not before.

| Method | Description | Verdict |
|---|---|---|
| **Streetlight** | Use the tools you know or that are easy, wherever the light is good (running `top` because you know it) | Anti-method: finds *an* issue, not *the* issue |
| **Random change** | Change tunables until it improves; keep what looks better | Anti-method: unexplained, fragile, may encode workarounds, risk at peak |
| **Blame-someone-else** | Hypothesise a component you do not own and hand it over without data | Anti-method: wastes other teams; demand screenshots of tools run |
| **Ad hoc checklist** | A list of known checks (e.g. `r_await` over 10 ms) | Fast, but point-in-time and limited to known issues; keep it current |
| **Problem statement** | Section 3 | Always first |
| **Scientific method** | Question, hypothesis, prediction, test, analysis. Observational test or experimental test (change one thing; if it fails, revert before the next hypothesis). "Negative tests" deliberately worsen something to confirm cause | Core |
| **Diagnosis cycle** | hypothesis → instrumentation → data → hypothesis, quickly | Core; move to data fast so bad theories die early |
| **USE** | For every resource: utilisation, saturation, errors | Systemic bottlenecks fast |
| **RED** | For every service: request rate, errors, duration | User-facing health of services |
| **Workload characterisation** | Who, why, what, how over time | Finds unnecessary or malicious load |
| **Drill-down** | Monitor → identify → analyse; five whys | Root cause |
| **Latency analysis** | Split an operation's time into components, descend into the largest | Binary search through the stack |
| **Event tracing** | Inspect individual events (packets, I/O, syscalls) with timestamps | When summaries hide outliers |
| **Baseline statistics** | Record "normal" for comparison | Answers "is this normal for this system?" |
| **Static performance tuning** | Check configuration at rest | Finds misconfigurations (1 GbE negotiated, failed RAID member, debug mode on) |
| **Micro-benchmarking** | Artificial simple workloads | Establishes component limits (chapter 1.25) |
| **Performance mantras** | Don't do it; do it but not again; do it less; do it later; do it when they're not looking; do it concurrently; do it more cheaply | Order of effectiveness for fixes |

An **observational** test watches the system while it runs. An **experimental** test changes one thing and reverts it if nothing changes. A **negative** test deliberately worsens something to confirm a cause.

#### The scientific method in practice

*Observational.* Training steps on node 17 are slow, only that node. You suspect its data loader is starved by a slow local NVMe, so you predict `iostat` will show high await and GPU `sm` activity will drop in lockstep. The prediction fails: await is normal and the data loader queue is full, so the GPU is waiting in NCCL. Return to step 2 with a new hypothesis (a slow NIC link). A failed prediction is information, not a wasted trip.

*Experimental.* Does disabling NUMA balancing raise throughput? Predict less run-to-run variance and fewer page faults, run an A/B comparison on identical nodes with the same data and pinned clocks, and use confidence intervals. If there is no effect, revert it and write down that you tried.

**Elimination is also an answer.** A resource with low utilisation, no saturation and no errors removes that resource from the search. Document negative findings as carefully as positive ones so other teams do not re-check the same dead end.

### 5. The Linux 60-second checklist

![Performance methodology: USE method and the 60-second checklist](/img/linux-prelims/57a-perf-methodology.jpg)

*Figure: Systems performance methodology from problem statement to drill-down.*

Run these in the first minute of any investigation on a Linux host. It is a first look, not the whole investigation.

| # | Command | What to check |
|---|---|---|
| 1 | `uptime` | Load averages 1/5/15 min: trend up or down; compare against logical CPU count; includes uninterruptible tasks |
| 2 | `dmesg -T \| tail` | Kernel errors: OOM kills, hardware errors, GPU Xid/NVRM messages, link flaps, throttling |
| 3 | `vmstat -SM 1` | `r` run queue, `b` blocked, swap `si/so`, `free`, `cs`, `us/sy/id/wa/st` |
| 4 | `mpstat -P ALL 1` | One hot CPU (single-thread bottleneck or interrupts), `%steal`, `%soft` |
| 5 | `pidstat 1` | Which processes use CPU; user versus system time |
| 6 | `iostat -sxz 1` | Disk IOPS, throughput, await, `%util`, queue size |
| 7 | `free -m` | Memory and page cache; available memory |
| 8 | `sar -n DEV 1` | Interface throughput and packet rates versus line rate |
| 9 | `sar -n TCP,ETCP 1` | TCP connection rates and retransmits |
| 10 | `top` | Overview; sanity check of the above |

On a GPU node add these read-only checks (option names vary by driver and DCGM version):

| # | Command | What to check |
|---|---|---|
| 11 | `nvidia-smi` | All GPUs present; driver/CUDA versions; memory; processes; power versus cap; temperature; throttle reasons (`nvidia-smi -q -d PERFORMANCE`) |
| 12 | `nvidia-smi dmon -s pucvmet -d 1` | Per-GPU power, utilisation, clocks, memory, PCIe and NVLink throughput, ECC per second |
| 13 | `nvidia-smi topo -m` and `nvidia-smi nvlink -s` | Topology matrix (NV#, PIX, PXB, PHB, SYS, NODE), NVLink active links |
| 14 | `dcgmi dmon -e ...` (field IDs vary) or `dcgmi diag -r 1` | SM activity/occupancy, tensor-pipe activity, DRAM activity, NVLink and PCIe throughput; quick health test |
| 15 | `journalctl -k \| grep -iE 'NVRM\|Xid\|nvidia'` | GPU errors (Xid 79 fallen off the bus, 48/63/64/94/95 ECC and retired pages, 74 NVLink errors) |
| 16 | `ibstat`, `ibv_devinfo`, `rdma link`, `perfquery` or `ethtool -S` | Link state and rate, error counters (symbol errors, link downs, retransmits) |
| 17 | `cat /proc/pressure/{cpu,memory,io}` | PSI: tasks stalled on each resource |
| 18 | `numastat`, `lstopo`, `cat /proc/cmdline`, `sysctl -a` diff vs baseline | Placement and drift |

**`GPU-Util` in `nvidia-smi` only means a kernel was running on at least one SM during the sample.** One tiny kernel running continuously still shows 100%. Look at SM activity and occupancy, tensor-core activity and memory bandwidth, and above all compare **achieved model FLOPs utilisation (MFU)** and tokens/s against what you expected.

### 6. The USE method

**For every resource, check utilisation, saturation and errors.** Resources are physical components and some software ones. Build the full list of questions first, then find a tool for each. A question you cannot answer is a known unknown, and writing it down is part of the work.

Check in this order: **errors first** (cheap and objective), **saturation second** (any amount matters), **utilisation third** (needs interpretation). Express each metric so a colleague can compare it: utilisation as a percent over an interval ("one CPU at 90%"), saturation as a queue length or wait time ("run queue of 4"), errors as counts.

Three traps. **Interval length:** five-minute averages can show 40% while every second saturates, so look at 1 s data. **The 60% line:** above about 60% utilisation, queueing delays become frequent for non-preemptible resources (disks, NICs, links); CPUs can preempt and degrade more gracefully. **The first finding is not necessarily the finding:** fix one, re-measure, iterate.

Include software resources: mutex locks, thread pools, file descriptors, process counts, connection pools, and resource controls such as cgroup limits. For a memory cgroup, utilisation is usage versus the cap, and saturation is an allocation failure or swapping caused by the limit even when the host is fine. CPU quota throttling is saturation (chapter 1.18).

#### RED for services

Apply RED to every service (inference endpoints, schedulers, registries, feature stores): **R**equest rate, **E**rrors, **D**uration, using percentiles for duration because an average hides users who waited. USE describes machine health and RED describes user health. The request rate shows whether a slowdown comes with more load (a load problem) or the same load (architecture or resources). For LLM serving, duration splits into queue time, time to first token (TTFT), time per output token (TPOT) and total, and each part points at a different fix. Track tokens/s, batch size, KV-cache utilisation, and preemptions and evictions too.

### 7. Workload characterisation

Before studying how fast anything runs, look at what is being asked of it. Characterise the **input**:

- **Who** is causing the load (user, job, tenant, client IP, process)?
- **Why** is it issued (code path, stack trace, API, dataset)?
- **What** are its characteristics (IOPS, bytes, read/write mix, request size, sequence lengths, batch size, collective types and sizes, and the *variance*, not just averages)?
- **How** does it change over time (daily pattern, ramp, bursts, per-epoch changes)?

An unexpected client can be an attack, a mis-deployed cron job or a runaway retry loop. The best wins come from eliminating unnecessary work, and if you cannot eliminate it, throttle it with cgroup CPU and I/O limits (a backup compressing during peak training). For a training run, characterise step anatomy: data loading time, host-to-device copies, forward, backward, optimizer, all-reduce volume and count per step, checkpoint cadence and size. For inference, study the request mix: prompt and output length distributions, concurrency, arrival process. For storage, the access pattern: many small files versus large shards, sequential versus random.

### 8. Drill-down and latency analysis

#### Three-stage drill-down

1. **Monitoring** runs all the time across the cluster (Prometheus, Grafana, the DCGM exporter). It tells you that something is wrong and when it started, and lets you correlate with changes such as deploys and driver updates.
2. **Identification** looks at a suspect node or job: the 60-second checklist and USE find *which* resource is involved.
3. **Analysis** uses profilers and tracers (`perf`, flame graphs, bpftrace, Nsight Systems/Compute, the PyTorch profiler, NCCL traces) to find the code path, device or interaction responsible.

#### Five whys

Ask "why" repeatedly, answering from evidence, and stop at something you can act on. A training job's throughput dropped 20%: step time grew, so the all-reduce lengthened; one rank started it late because its data loader stalls now and then; the host page cache was being evicted so the dataset was re-read from the network filesystem every epoch; a neighbour process pins a large amount of memory so the cache no longer fits. The action: fix the memory budget or cgroup limits and add a cache-hit-ratio alert. The root cause was three layers away from the symptom.

#### Latency analysis: halve the problem

Break an operation's time into components and descend into the larger one, each step a measurement, not a guess. An LLM request has a high p99 TTFT: is time spent on the GPU or before it? Before. In the queue or in tokenization? The queue. Because arrivals exceed capacity, or because batches are held? The batch scheduler waits for a fill timeout, so adjust the policy. The same works on a training step: data, H2D copies, compute, communication, optimizer, checkpoint. Time each (profilers do) and descend into the largest.

#### Event tracing

Summaries hide outliers, and outliers are what users feel. Use `tcpdump -ttt` for packets, `biosnoop` for block I/O, `strace -T` or `perf trace` for syscalls, and the Nsight Systems timeline for GPU kernels and copies. A latency outlier can be caused by *previous* events (head-of-line blocking), which only the event sequence reveals. Tracing costs overhead, so use short windows in production.

#### Baselines and static tuning

On a healthy node, collect the 60-second checklist outputs, `sysctl -a`, `lscpu`, `lspci -vv` link states, `nvidia-smi -q`, firmware versions and benchmark results (`nccl-tests`, `dcgmi diag`, a small reference training step), and store them with the image version. After an incident or change, diff against it.

Static performance tuning audits configuration at rest: is each component right for the workload, configured for it, autoconfigured wrongly, or degraded? Typical findings: a 400 Gb NIC negotiated at 100 Gb or running at PCIe x8, a failed RAID member, a GPU with a downgraded PCIe link (`lspci -vv` `LnkSta`), stale kernel or firmware, drifted THP or governor settings, a small `ulimit -l`, a cgroup driver mismatch, debug logging left on (`NCCL_DEBUG=INFO`, `CUDA_LAUNCH_BLOCKING=1`), a nearly full filesystem. Across a fleet this is the cheapest, highest-yield check, because configuration drift is the most common cause of "identical" nodes behaving differently.

#### Performance mantras

In order of effectiveness: **don't do it** (remove a redundant copy or debug sync), **do it but don't do it again** (cache tokenized data, compiled kernels, KV prefix cache), **do it less** (reduce polling, checkpoint frequency, logging), **do it later** (async checkpointing, write-back), **do it when they're not looking** (off-peak maintenance), **do it concurrently** (overlap communication and compute), **do it more cheaply** (faster hardware, lower precision, a better algorithm).

### 15. Putting a method into practice: a template

Start with the problem statement, then set a baseline. Run the 60-second checklist and a USE sweep. If a resource is implicated, drill down on it; otherwise analyse the workload and latency and audit the static configuration. Form a hypothesis, change one thing, predict the result, then verify against the baseline, quantify the gain and document the work. Finally add monitoring and alerts and update the checklist or runbook. Always write down what you observed (commands and timestamps), the hypothesis, the test, the result and the decision: that is how a team stops solving the same problem twice.

### 17. Common mistakes

- Starting with a favourite tool instead of a method.
- Changing tunables without a hypothesis or baseline, changing several things at once, or not reverting failed experiments.
- Trusting a single number (`GPU-Util`, load average, a five-minute CPU average). Report averages with percentiles and distributions.
- Optimising a component that is not on the critical path (asynchronous work).
- Benchmarking the load generator, a warm cache or a single run.
- Forgetting resource controls (cgroup throttling, memlock limits) in the USE sweep.
- Ignoring errors and small counters (corrected ECC, link retrains, PCIe replays) that grow into outages.
- Skipping baselines, or fixing the first problem found and stopping before checking that the fix explains the bulk of the symptom.

### 18. Interview angles

- "A training job is 30% slower than last week. What do you do in the first 15 minutes?" Problem statement and what changed, diff against baseline, 60-second checklist and USE sweep, check for stragglers, drill down.
- "GPU-Util shows 100% but throughput is low. Why?" What utilisation means on a GPU; small kernels, communication, MFU, SM activity.
- "Explain USE and RED. When do you use each?"
- "What is the difference between a load problem and an architecture problem? How do you tell?"
- "Explain Little's law and apply it to LLM serving capacity."
- "Why not run a serving cluster at 95% utilisation?" Queueing and tail latency.
- "How would you prove that a kernel parameter change helped?" A/B tests, repeats, variance, confidence.
- "Scaling from 8 to 64 GPUs gives only 3x. Hypotheses and tests?" Amdahl and USL, topology, message sizes, stragglers, data pipeline.
- "Describe a performance investigation you led: what was your method and how did you know when to stop?"

### Checkpoint questions (20)

<details>
<summary>1. What is the difference between latency, response time, throughput, bandwidth, and IOPS?</summary>

Response time is the total time an operation takes (wait plus service). Latency is the time spent waiting before service. Throughput is the rate of work actually done (bytes/s, tokens/s, requests/s). Bandwidth is the theoretical maximum throughput of a link or bus. IOPS counts I/O operations per second regardless of transfer size.
</details>

<details>
<summary>2. Why should you convert performance metrics into time (`latency`) whenever possible?</summary>

Counts like "100 network packets" and "50 disk reads", or utilisation percentages, cannot be added or compared directly. Converted to time (100 ms of network I/O versus 50 ms of disk I/O on the synchronous path) they become comparable, and you can compute the Amdahl speedup of fixing each.
</details>

<details>
<summary>3. Define Utilization, Saturation, and Errors in the USE method, and explain why `100%` time-based utilization does not always mean `100%` capacity.</summary>

Utilisation is the fraction of time a resource was busy (or of capacity in use). Saturation is the degree to which extra work cannot be serviced at once and must queue. Errors are counts of failed or retried operations. A parallel resource (an NVMe SSD with 64k queues, a multi-lane NIC) reads "100% busy" whenever one request is active while still having more than 90% of its parallel capacity unused.
</details>

<details>
<summary>4. Name the three anti-methods and how the Problem Statement + Scientific Method replace them.</summary>

Streetlight (running familiar tools where the light is good), random change (tweaking tunables until something seems faster), and blame-someone-else (passing the ticket on without evidence). Replace them by answering the 6-question problem statement, then applying the scientific method (`Question -> Hypothesis -> Prediction -> Test -> Analysis`), changing one variable at a time and reverting failed tests.
</details>

<details>
<summary>5. List the ten commands of the Linux 60-second checklist and what each reveals.</summary>

`uptime` (1/5/15-minute load), `dmesg -T | tail` (OOM kills, Xid, NVRM, hardware errors), `vmstat -SM 1` (run queue `r`, blocked `b`, swap `si/so`, CPU split), `mpstat -P ALL 1` (per-core balance, hot CPU, `%soft`, `%steal`), `pidstat 1` (CPU per process), `iostat -sxz 1` (disk `await`, `aqu-sz`, `%util`), `free -m` (`MemAvailable`, cache), `sar -n DEV 1` (NIC throughput and packets), `sar -n TCP,ETCP 1` (TCP connects and retransmits), and `top` (combined overview).
</details>

<details>
<summary>6. What additional commands belong on a 60-second checklist for an 8-GPU training or inference node?</summary>

`nvidia-smi` and `nvidia-smi -q -d PERFORMANCE` (presence, power versus cap, throttle reasons), `nvidia-smi dmon -s pucvmet -d 1` (1-second clocks, PCIe and NVLink throughput, ECC), `nvidia-smi topo -m` and `nvlink -s` (topology, active lanes), `dcgmi dmon` or `dcgmi diag -r 1` (SM occupancy, tensor-pipe activity), `journalctl -k | grep -iE 'NVRM|Xid'` (GPU errors), `ibstat`, `perfquery` or `ethtool -S` (RDMA link state and errors), and `cat /proc/pressure/{cpu,memory,io}`.
</details>

<details>
<summary>7. Why is `GPU-Util` in `nvidia-smi` a misleading efficiency metric, and what should you measure instead?</summary>

It only reports the share of sampling intervals in which at least one kernel ran on at least one SM. A tiny kernel using 1 of 132 SMs running continuously still shows `100%`. Measure DCGM SM occupancy, Tensor Core activity, DRAM bandwidth utilisation, Model FLOPs Utilization (`MFU`), and tokens/s or samples/s.
</details>

<details>
<summary>8. In what order does the USE method check U, S, and E, and why must software resources and cgroup limits be included?</summary>

Errors first (quick, objective, rarely harmless), saturation second (any queueing adds latency), utilisation third. Software resources (mutexes, thread pools, file descriptors, `RLIMIT_MEMLOCK`) and container cgroup limits (`cpu.stat` `nr_throttled`, `memory.current` against `memory.max`) must be included, because a container often hits its cgroup cap while the host is mostly idle.
</details>

<details>
<summary>9. Why do 5-minute monitoring averages hide saturation, and what is the 60% utilization rule?</summary>

A resource 100% saturated for 10 seconds of every minute and idle for 50 shows a calm 17% average, while requests suffer severe queueing during each burst. Inspect 1-second intervals (`vmstat 1`, `iostat 1`, `dmon -d 1`) or PSI. For non-preemptible resources (disks, NICs, GPU inference streams), queueing delay rises nonlinearly above about 60% to 70% average utilisation. By 60%, the M/D/1 waiting time has doubled.
</details>

<details>
<summary>10. What is the RED method, and how does it distinguish a load problem from an architecture/resource problem?</summary>

RED monitors every service through Request rate, Errors and Duration (latency percentiles such as p50, p95, p99, plus `TTFT` and `TPOT` for LLM serving). If Duration rises while the Request rate spikes, applied load drives the slowdown. If Duration rises while the Request rate stays constant, the cause is an internal resource bottleneck, configuration drift or architectural contention.
</details>

<details>
<summary>11. What four questions does Workload Characterization ask, and why can it achieve larger speedups than hardware tuning?</summary>

Who generates the load (PID, user, tenant, IP)? Why is it called (code path, stack trace, API)? What is its profile (IOPS, bytes, R/W ratio, batch and sequence sizes, variance)? How does it vary over time? Eliminating unnecessary work at the top of the stack ("the fastest request is the one you never make") routinely yields 10x to 20x, compared with 10% to 20% from low-level kernel tuning.
</details>

<details>
<summary>12. Explain the three stages of Drill-Down Analysis, Latency Analysis (binary search), and the Five Whys.</summary>

Drill-down moves from fleet-wide monitoring (dashboards, alerts) to node-level identification (60-second checklist, USE) to deep analysis (profiling and tracing with `perf`, `bpftrace`, `Nsight Systems`). Latency analysis splits total time into synchronous phases (`data + H2D + compute + collective + checkpoint`), drills into the largest, and repeats. Five whys chains evidence-backed causes until you reach a root cause you can act on.
</details>

<details>
<summary>13. What is Static Performance Tuning, and what are six common static misconfigurations found on GPU nodes?</summary>

It audits the configured state of hardware and software at rest, not live load. Six common findings: a downtrained PCIe link (x8 or Gen3 instead of x16 Gen5 in `lspci -vv`); a NIC negotiated at 100 GbE instead of 400 GbE, or wrong MTU; the CPU governor on `powersave`; `nvidia-persistenced` or `nvidia-fabricmanager` inactive; `ulimit -l` or `vm.max_map_count` at defaults; debug flags (`NCCL_DEBUG=INFO`, `CUDA_LAUNCH_BLOCKING=1`) left on in production.
</details>

<details>
<summary>14. List the seven performance mantras in order from most effective to least effective.</summary>

Don't do it (eliminate unnecessary work). Do it, but don't do it again (cache). Do it less (coalesce, sample, reduce frequency). Do it later (defer, write back asynchronously). Do it when they're not looking (off-peak). Do it concurrently (parallelise, overlap compute and communication). Do it more cheaply (faster hardware, lower precision).
</details>

<details>
<summary>15. State Amdahl's Law and Gunther's Universal Scalability Law (`USL`), and explain why throughput can decline at high GPU counts under USL.</summary>

Amdahl: C(N) = N / (1 + α(N - 1)), where α is the serial or contended fraction, with a ceiling of 1 / α. USL adds a pairwise coherence penalty β: C(N) = N / (1 + α(N - 1) + βN(N - 1)). When β > 0 (all-to-all or all-reduce synchronisation across nodes), the quadratic term grows faster than N, so aggregate throughput peaks and then falls as you add workers.
</details>

<details>
<summary>16. State Little's Law (`L = λW`) and the M/D/1 response-time formula, and apply both to an inference server.</summary>

Little: average concurrency equals arrival rate times mean residence time, L = λW. At λ = 200 req/s and W = 0.050 s, L = 10 requests in flight. M/D/1 (Poisson arrivals, deterministic service time s, utilisation ρ): r = s(2 - ρ) / (2(1 - ρ)). At ρ = 60%, r = 1.75s. At 80%, 3.0s. At 90%, 5.5s.
</details>

<details>
<summary>17. Why are arithmetic averages dangerous for latency and transfer rates, and when must you use percentiles and the harmonic mean?</summary>

Latency distributions are often bimodal (fast hits, slow misses) with long tails, and the arithmetic mean describes neither mode. SLOs and straggler analysis must use percentiles (p50, p95, p99), histograms and heat maps. When averaging rates (MB/s, tokens/s) across work segments, use the harmonic mean `total_work / sum(work_i / rate_i)`.
</details>

<details>
<summary>18. Contrast the four primary observability tool types: Counters, Profiling, Tracing, and Monitoring.</summary>

Counters (`vmstat`, `iostat`, `sar`, `ethtool -S`, `nvidia-smi`) read cheap cumulative kernel and hardware registers, and you compute rates from them. Profiling (`perf record -F 99`, `py-spy`, flame graphs) samples stack traces to show where time goes. Tracing (`strace`, `tcpdump`, `bpftrace`, `Nsight Systems`) captures individual events with timestamps, exposing outliers and ordering. Monitoring (Prometheus, Grafana, DCGM exporter) records time series and alerts across the fleet.
</details>

<details>
<summary>19. Define Model FLOPs Utilization (`MFU`), Scaling Efficiency, and Goodput on an AI training cluster.</summary>

MFU is achieved model arithmetic FLOPs per second (from the model architecture and tokens/s) divided by the GPU's peak theoretical dense FLOPs/s at that precision. Scaling efficiency is `throughput(N) / (N * throughput(1))`. Goodput is the fraction of paid GPU-hours that produce committed forward training progress, excluding time lost to crashes, restarts, checkpoint stalls, data starvation and straggler waits.
</details>

<details>
<summary>20. In Case Study 2 ("benchmarking a data-pipeline change"), why did both library versions plateau at `700 samples/s`, and what two lessons follow?</summary>

The single-threaded load generator saturated one CPU core at 700 samples/s, capping the test before the server was stressed. A fixed-rate test at 700/s showed the new library using 30% CPU against 20% (1.5x more CPU per sample). Parallelising the load generator revealed the true ceilings: 3,500/s for the old version and 2,300/s for the new. The lessons: benchmark the benchmarker (active benchmarking), and normalise results to resource cost per request.
</details>

## 1.24 Observability tools: perf, ftrace, BPF and bpftrace

### 1. Tool coverage: what can each tool see?

Picture the machine the way the tools see it: applications, system libraries, the system-call interface, then the kernel subsystems (VFS and filesystems, scheduler, memory manager, TCP/IP, block layer), then drivers and devices. Most tools focus on one resource. A few **multi-tools** reach every layer: `perf`, Ftrace, BCC and bpftrace. Think of them as three lenses: `perf` samples and counts (hardware events and stacks), Ftrace reads the kernel's own call flow through tracefs, and BPF loads small programs that run whenever an event fires. Each sees something the others miss and costs something different.

**Static performance tools** examine configuration at rest: `lscpu`, `lspci -vv`, `lsblk`, `dmidecode`, `ip`, `ethtool`, `mount`, `sysctl`, `nvidia-smi -q`. They catch a wrong link speed, a degraded PCIe width, a disabled cache or a mismatched MTU.

**Crisis tools** are what you need when the system is already in trouble, which is the worst time to find them missing (a node with a full disk or broken network may not be able to install anything). Bake them into node images, or keep a privileged **debug image** you can deploy on a node that shares the target's namespaces. Recommended packages (Debian/Ubuntu names):

| Package | Provides |
|---|---|
| `procps` | `ps`, `top`, `vmstat`, `uptime`, `free` |
| `util-linux` | `dmesg`, `lsblk`, `lscpu`, `lsns`, `nsenter` |
| `sysstat` | `iostat`, `mpstat`, `pidstat`, `sar` |
| `iproute2` | `ip`, `ss`, `nstat`, `tc` |
| `numactl` | `numactl`, `numastat` |
| `linux-tools-common`, `linux-tools-$(uname -r)` | `perf`, `turbostat` (kernel-matched) |
| `bpfcc-tools` (aka `bcc-tools`) | `opensnoop`, `execsnoop`, `runqlat`, `biolatency`, `biosnoop`, `tcplife`, `tcpretrans`, `profile`, `funccount`, `trace`, `argdist`, `stackcount`, … |
| `bpftrace` | `bpftrace` plus tool scripts |
| `trace-cmd`, `kernelshark` | Ftrace front end and GUI |
| `ethtool`, `nicstat`, `iperf3`, `tcpdump` | NIC counters, throughput, packets |
| `rasdaemon`, `ipmitool`, `smartmontools`, `nvme-cli`, `pciutils` | Hardware state, errors and sensors |
| `rdma-core`, `infiniband-diags`, `perftest` | RDMA/IB state, counters and micro-benchmarks |
| NVIDIA: `nvidia-smi`, DCGM (`dcgmi`), Nsight Systems (`nsys`), Nsight Compute (`ncu`) | GPU state, health, profiling |

Packages are not enough: tracing tools also need kernel options (`CONFIG_FTRACE`, `CONFIG_BPF`, `CONFIG_BPF_SYSCALL`, `CONFIG_BPF_EVENTS`, `CONFIG_KPROBES`, `CONFIG_UPROBES`, `CONFIG_PERF_EVENTS`; modern CO-RE tools need BTF, `CONFIG_DEBUG_INFO_BTF`; delay statistics need `CONFIG_SCHEDSTATS`, `CONFIG_PSI`, `CONFIG_TASK_DELAY_ACCT`). Profilers need stack-walking support (frame pointers, which modern distributions are re-enabling, or DWARF/ORC with debug symbols), and Python needs perf trampoline support or a Python-aware profiler. Validate each tool on a healthy node and keep a saved example of its normal output.

### 2. Tool types

Two questions sort tools: does it look at the whole system or one process, and does it count things or react to events?

| | System-wide | Per-process |
|---|---|---|
| **Counters** | `vmstat`, `mpstat`, `iostat`, `nstat`, `sar`, `ethtool -S`, `nvidia-smi dmon` | `ps`, `top`, `pmap`, `pidstat`, `/proc/PID/*` |
| **Events: profiling (sampling)** | `perf record`, BCC `profile`, `perf top` | `py-spy`, language profilers (JFR, Go pprof, Python cProfile) |
| **Events: tracing (every event)** | `perf trace`, Ftrace, BCC, bpftrace, `tcpdump`, `biosnoop`, `execsnoop` | `strace`, `ltrace`, `gdb` (stops the process) |

**Fixed counters.** The kernel keeps integer counters that only go up (packets, I/Os, interrupts, context switches, page faults), like an odometer: you learn the speed by reading it twice. A common design pairs a count with a cumulative time, so reading both twice, one second apart, gives a rate and an average latency. Counters are effectively free because they are always on. `vmstat 1` prints deltas, but its first line is a summary since boot, so ignore it.

**Profiling** samples system state at a fixed rate (like a camera taking one photograph per interval): for example the stack on every CPU at 99 Hz for 30 seconds. 99 rather than 100 Hz avoids falling in step with periodic activity. Overhead follows directly from the sampling rate, so timer-based profiling is generally safe in production, and the result is a coarse picture of where time goes.

**Tracing** records every occurrence of an event or runs code on each one, so overhead grows with the event rate and can distort timing. Prefer system-wide tracers with filters (`perf`, BPF) over per-process stoppers (`gdb`, `strace`), which can slow the target by 100x or more because `ptrace` stops it at each event.

**Monitoring** records metrics continuously: `sar` for a single host, Prometheus with exporters (node_exporter, DCGM exporter, cAdvisor) and Grafana for a fleet. Most monitoring shows the same kernel counters as the CLI tools, so learning `vmstat`, `iostat` and `sar` also explains the dashboards.

### 4. sar: system activity reporter

A job failed at 02:40 last night and every counter looks healthy now. `sar` (from `sysstat`) keeps **history**. The collector `sadc` runs from cron or a systemd timer and archives system-wide statistics (CPU, memory, paging, swap, I/O, block devices, network interfaces and TCP/UDP/ICMP errors, interrupts, softirqs, context switches, load, run queue, sensors, filesystems), and `sar` and `sadf` read them back. It often solves a problem by itself on a host with no monitoring.

```bash
# enable collection (Ubuntu): set ENABLED="true" in /etc/default/sysstat; collects every 5 min via /etc/cron.d/sysstat
sudo systemctl enable --now sysstat
sar                              # today's CPU history (archive in /var/log/sysstat/saDD)
sar -u -n TCP,ETCP               # CPU, TCP rates, TCP errors/retransmits from the archive
sar -q -r -B -b -d -p -n DEV 1 5 # LIVE: run queue/load, memory, paging, I/O, disks, NICs; 5 samples at 1 s
sar -f /var/log/sysstat/sa17 -s 02:00:00 -e 03:00:00     # a past window
sadf -j -- -n TCP | jq .         # JSON;  sadf -d (CSV/DB);  sadf -g (SVG graphs)
```

Collect at 1 to 5 minute intervals for history and use live mode (`sar 1`) for per-second behaviour, because five-minute averages hide bursts.

### 6. perf

![Performance tools: sar, perf, BPF and choosing a tool](/img/linux-prelims/57b-perf-tools.jpg)

*Figure: Which performance tool sees what, and how to choose one.*

`perf` is the official Linux profiler, a multi-tool in the kernel source tree (`tools/perf`) that front-ends the kernel's `perf_events` subsystem. It began with PMC counting and sampling, then grew to trace tracepoints, kprobes, uprobes and USDT, with subcommands for the scheduler, locks, memory and cache-line analysis. It is especially good at **CPU profiling** (sampled stack traces), **PMC analysis** of the microarchitecture, and **scheduler tracing**. It answers: which code paths use the CPU, are CPUs stalled on memory, why do threads leave the CPU, what does the disk I/O pattern look like?

Install `linux-tools-$(uname -r)` on Ubuntu or `perf` on RHEL (it must closely match the running kernel). Unprivileged use is governed by `kernel.perf_event_paranoid` (2 or higher blocks most access for non-root, `-1` allows everything), plus `CAP_PERFMON` and `CAP_SYS_ADMIN`. Containers need those capabilities and an unconfined seccomp profile (chapter 1.21).

#### Subcommands

| Command | Purpose |
|---|---|
| `perf list` | List events (hardware, software, cache, PMU, tracepoint, probe, SDT) |
| `perf stat` | Count events for a command, PID or system; shows IPC |
| `perf record` | Sample/trace events to `perf.data` |
| `perf report` | Summarise `perf.data` (TUI or `--stdio`) |
| `perf script` | Print raw samples; feed flame graph generators |
| `perf top` | Live profile |
| `perf trace` | Live syscall and event tracing (low-overhead `strace` replacement, system-wide) |
| `perf probe` | Create kprobes, uprobes, USDT-based dynamic events |
| `perf sched` | Scheduler latency and timeline analysis (`record`, `latency`, `map`, `timehist`) |
| `perf mem`, `perf c2c` | Memory access profiling; cache-line contention and false sharing |
| `perf lock`, `perf kmem`, `perf diff`, `perf annotate`, `perf bench`, others | Locks, slab, differential profiles, annotated disassembly, micro-benchmarks |

#### Events

**Hardware events** are PMC-based (`cycles`, `instructions`, `branch-misses`, `cache-misses`, `bus-cycles`), with cache variants (`L1-dcache-load-misses`, `LLC-loads`). **Software events**: `cpu-clock`, `task-clock`, `page-faults`, `context-switches`, `cpu-migrations`. There are also hundreds of vendor PMU events and **raw** events (`rNNN`, `cpu/event=0x3c,umask=0x0/`), **tracepoints** (`sched:sched_switch`, `block:block_rq_issue`, `syscalls:sys_enter_*`) and **SDT** (USDT) probes. Named hardware events can be wrong or missing on new processors, so if a PMC result looks suspicious try the raw code.

**Frequency versus period sampling.** On PMC or software events, `perf record` defaults to frequency sampling at about 4,000 Hz per CPU and does not capture every event, so counts in `perf.data` are samples, not totals. A 30-second run at that rate gives roughly 120,000 samples per CPU, and at `-F 99` about 2,970. Tracepoints default to period 1 (every event). Choose `-F 99` for a frequency, `-c N` for one sample per N events, or `-c 1` for everything (with care, especially for context switches). `perf stat` always counts all events. Check for lost events with `perf report -D | tail`, and note `kernel.perf_event_max_sample_rate` and `kernel.perf_cpu_time_max_percent` throttle sampling.

#### perf stat: counting

Run `perf stat` first to check an event's rate before you trace or record it. Counting is cheap, gives an overhead estimate, and gives IPC: *insn per cycle* below about 0.5 suggests memory stalls, above about 1.5 to 2 the CPU is executing efficiently.

```bash
sudo perf stat -a -- sleep 5                       # whole system, default counters (IPC shown)
perf stat ./prog                                   # a command: task-clock, context-switches, page-faults, cycles, instructions, branch-misses
perf stat -p PID -- sleep 10                       # an existing process
perf stat -e cycles,instructions,cache-misses,LLC-load-misses,dTLB-load-misses -p PID -- sleep 10
perf stat -e 'sched:sched_switch' -a -I 1000       # per-second interval counts
perf stat -e sched:sched_switch -a -A -I 1000      # per-CPU (balance)
perf stat -e raw_syscalls:sys_enter -I 1000 -a     # syscalls/sec system-wide
perf stat -e 'block:*' -a -- sleep 10              # block event rates (check before recording)
```

#### perf record / report / script: profiling and tracing

```bash
sudo perf record -F 99 -a -g -- sleep 30           # system-wide CPU profile with stacks (frame-pointer unwinding)
sudo perf record -F 99 -p PID --call-graph dwarf -- sleep 10    # DWARF unwinding (needs debuginfo; big files, higher overhead)
sudo perf record -F 99 -a --call-graph lbr -- sleep 10          # Intel LBR (shallow depth)
sudo perf record -F 99 -e cpu-clock --cgroup=CGROUP_PATH -a -- sleep 10    # one container/cgroup
sudo perf record -e LLC-load-misses -c 100 -ag -- sleep 5       # stacks leading to every 100th LLC miss
sudo perf record -e sched:sched_switch/max-stack=5/ -a -- sleep 1       # context switches with 5-frame stacks
sudo perf record -e block:block_rq_issue,block:block_rq_complete -a -- sleep 10
sudo perf report --stdio -n                        # text summary with sample counts; TUI by default
sudo perf report --stdio --no-children --sort comm,dso,sym
sudo perf script --header -F comm,pid,tid,cpu,time,event,ip,sym,dso | head      # raw samples + metadata header
```

With no `-e`, `record` picks the best CPU-profiling event it can (`cycles:ppp`, then `:pp`, `:p`, `cycles`), and falls back to the software event `cpu-clock` if PMCs are unavailable (common in VMs).

Stack walking uses frame pointers by default (`--call-graph fp`), so binaries built with `-fomit-frame-pointer` show broken or missing stacks. Fix by using a build that keeps frame pointers (Ubuntu 24.04 and Fedora enable them by default), recompiling with `-fno-omit-frame-pointer`, or using `--call-graph dwarf` (needs `-dbgsym` packages) or LBR. Python profiles show interpreter frames, not Python functions, unless you use Python 3.12's perf trampoline (`python -X perf`), `py-spy` or perf map files. In reports, `children` shows cumulative time including callees and `self` only the function itself.

#### Flame graphs

A flame graph turns thousands of stack samples into one picture. Each box is a function, its width is proportional to the samples spent in it and its callees, and the y-axis is stack depth. Look for **wide plateaus**.

```bash
sudo perf record -F 99 -a -g -- sleep 30
sudo perf script > out.perf
git clone https://github.com/brendangregg/FlameGraph
./FlameGraph/stackcollapse-perf.pl out.perf | ./FlameGraph/flamegraph.pl > cpu.svg        # open in a browser (clickable, searchable)
# newer perf (5.8+):  sudo perf script report flamegraph
```

Variants: **off-CPU flame graphs** weight stacks by time spent blocked (from `offcputime` or scheduler tracepoints) and show why threads wait; **memory flame graphs** cover malloc and page-fault stacks; **differential flame graphs** compare before and after. CPU time in spin locks, `memcpy`, allocation, page faults, compression or slow legacy kernel paths becomes obvious.

#### perf trace: lightweight tracing

`perf trace` prints events live (no `perf.data`). By default it traces system calls system-wide, with far less overhead than `strace`.

```bash
sudo perf trace -p PID                                      # syscalls of a process, low overhead
sudo perf trace -e 'syscalls:sys_enter_openat' --filter 'filename ~ "*.safetensors"' -a    # filtered, system-wide
sudo perf trace -e block:block_rq_issue,block:block_rq_complete --no-syscalls
sudo perf trace --duration 10 -a                            # syscalls slower than 10 ms
```

`perf` gains features with every kernel, so check the release notes before assuming a feature exists.

### 8. BPF, BCC and bpftrace

**Extended BPF (eBPF)** is a safe virtual machine inside the kernel. You load small programs that run when events fire (tracepoints, kprobes, uprobes, USDT, timers, perf events, network hooks). The kernel **verifier** checks the program cannot crash the kernel (bounded loops, memory-safe access) before it is JIT-compiled. BPF is programmable: a program can filter events and store state in **maps** (in-kernel key-value stores such as hash tables, arrays, per-CPU maps and histograms that survive between events), compute latency, and aggregate **in the kernel**, sending only summaries to user space. That makes per-event latency histograms and stack counting affordable in production, where copying every event to user space would drown the system. BPF also powers networking (XDP, tc, Cilium) and security (Falco, Tetragon, seccomp-bpf).

BPF needs Linux 4.9+ for most tools (4.4+ for basic BCC), with `CONFIG_BPF`, `CONFIG_BPF_SYSCALL`, `CONFIG_BPF_EVENTS`. Modern **CO-RE** ("compile once, run everywhere") tools also need BTF (`/sys/kernel/btf/vmlinux`). Running a tool needs root, or `CAP_BPF` with `CAP_PERFMON` (and `CAP_SYS_ADMIN` on older kernels). Container security profiles typically block BPF. kprobe-based tools can break when internal functions change, while tracepoint-based tools are more stable.

#### BCC: canned tools and a framework

BCC offers more than 80 ready-made tools (Python front ends with C BPF programs), each with a man page and example file under `/usr/share/bcc/tools/*`. Start with a tool, not a script.

| Area | Tools |
|---|---|
| CPU / scheduler | `execsnoop` (new processes), `runqlat` (run-queue latency histogram), `runqlen`, `cpudist`, `profile` (stack sampling), `offcputime` (blocked time by stack), `hardirqs`, `softirqs`, `syscount` |
| Memory | `memleak`, `oomkill`, `drsnoop` (direct reclaim), `slabratetop`, `cachestat` |
| File systems | `opensnoop`, `filelife`, `vfsstat`, `fileslower`, `ext4slower`/`xfsslower`/`nfsslower`, `ext4dist`/`xfsdist`, `filetop` |
| Disk | `biolatency`, `biosnoop`, `biotop`, `bitesize` |
| Network | `tcplife` (sessions with duration/bytes), `tcpconnect`, `tcpaccept`, `tcpretrans`, `tcptop`, `tcpdrop`, `tcpstates` |
| Multi-tools | `funccount`, `funclatency`, `stackcount`, `trace`, `argdist` |
| Security / misc | `killsnoop`, `capable`, `sslsniff`, `syncsnoop`, `mountsnoop` |

```bash
sudo runqlat 10 1                 # scheduler latency histogram (10 s, 1 report)
sudo biolatency -m -D 10 1        # block I/O latency in ms, per disk
sudo biosnoop | head              # per-I/O: process, disk, bytes, latency
sudo opensnoop -T -x              # file opens with timestamps and failures
sudo execsnoop -t                 # short-lived processes (cron, health checks, 'nvidia-smi' storms)
sudo tcplife -T                   # TCP connections: pid, local/remote, tx/rx KB, duration
sudo tcpretrans -l                # retransmits with kernel state
sudo offcputime -p $(pgrep -n python) 30 > off.txt    # off-CPU stacks (feed flamegraph.pl)
sudo profile -F 99 -f 30 > cpu.folded                  # folded CPU stacks for flame graphs
sudo funccount 'vfs_*' ; sudo funclatency vfs_read
sudo stackcount t:block:block_rq_insert                # which stacks create block I/O
sudo hardirqs -d ; sudo softirqs -d                    # IRQ time distributions (NIC/NVMe cost on cores)
```

Newer distributions package CO-RE versions as `*-bpfcc` (for example `runqlat-bpfcc`) and ship libbpf-tools, which need no Python or LLVM and start faster. BCC resembles C programming (a typical tool is 200+ lines), while bpftrace resembles shell scripting.

#### bpftrace: a high-level tracing language

bpftrace is "awk for tracing": a program is a set of probes, each with an optional filter and actions.

```text
probe[,probe...] /filter/ { action; action; }
```

**Probe types:** `tracepoint:subsys:event` (`t:`), `kprobe:func` (`k:`), `kretprobe:func` (`kr:`), `uprobe:/path:func` (`u:`), `uretprobe:`, `usdt:`, `software:`, `hardware:` (PMCs), `profile:hz:99` (timed sampling on all CPUs), `interval:s:1` (timed reporting), and `BEGIN`/`END`. Wildcards work (`kprobe:vfs_*`); list matches first with `bpftrace -l 'kprobe:vfs_*'`.

**Variables:** built-ins such as `pid`, `tid`, `uid`, `comm`, `nsecs`, `cpu`, `kstack`, `ustack`, `arg0..argN`, `args->field` (tracepoint fields), `retval`, `cgroup`. Scratch variables (`$x`) are local to an action block. Maps (`@name`) are global and printed on exit, with keys like `@m[pid, comm]`. **Map functions:** `count()`, `sum()`, `avg()`, `min()`, `max()`, `stats()`, `hist(x)` (power-of-2 histogram), `lhist(x, min, max, step)`, `delete(@m[k])`, `clear()`, `print()`. Functions include `printf()`, `str()`, `ksym()`, `usym()`, `join()`, `system()`, `exit()`, and the dangerous `override()`.

```bash
bpftrace -e 'tracepoint:syscalls:sys_enter_openat { printf("%s %s\n", comm, str(args->filename)); }'
bpftrace -e 'tracepoint:raw_syscalls:sys_enter { @[comm] = count(); }'                          # syscalls by process
bpftrace -e 'profile:hz:49 /pid == 189/ { @[ustack] = count(); }'                               # user stacks of one PID
bpftrace -e 'tracepoint:syscalls:sys_exit_read { @bytes = hist(args->ret); }'                   # read() sizes
bpftrace -e 't:block:block_rq_issue { @bytes = hist(args->bytes); }'                           # block I/O size histogram
bpftrace -e 'kr:tcp_recvmsg /retval >= 0/ { @recv_bytes[comm] = hist(retval); }'               # TCP receive size by process
bpftrace -e 't:sched:sched_switch { @[kstack, comm] = count(); }'                               # why threads switch (stack)
bpftrace -e 'k:vfs_read { @ = count(); } interval:s:1 { exit(); }'                              # measure an event's rate cheaply
bpftrace -lv 'tracepoint:syscalls:sys_enter_read'                                               # fields available in args
```

A program can live in a file (`vfsread.bt`). This one times `vfs_read()` and prints a latency histogram in microseconds:

```text
kprobe:vfs_read { @start[tid] = nsecs; }
kretprobe:vfs_read /@start[tid]/ {
    $duration_us = (nsecs - @start[tid]) / 1000;
    @us = hist($duration_us);
    delete(@start[tid]);
}
```

The pattern to remember: **an entry probe stores a timestamp in a map keyed by thread ID, the return probe computes the delta, aggregates it in a histogram and deletes the key.** The `/@start[tid]/` filter protects against calls already in flight when tracing began (without it the delta would be "now minus zero"). Extra keys give breakdowns, such as `@us[pid, comm] = hist(...)`.

#### Overhead and safety rules

1. **Count first.** Measure the event rate with `perf stat -e event -a sleep 1`, `funccount`, or `bpftrace -e 'k:func { @=count(); } interval:s:1 {exit();}'`.
2. Under about 10k events per second is negligible, and above about 100k per second needs care. Scheduler, malloc, network packet and syscall events can exceed 1M per second on busy GPU hosts.
3. Prefer tracepoints over kprobes (stability, cost), and kprobes over uprobes (each uprobe hit traps into the kernel). Avoid uprobes on hot functions (`malloc`, `memcpy`, CUDA launch paths).
4. Prefer in-kernel aggregation (maps, histograms) over printing every event.
5. Filter on PID, cgroup, comm and size, keep durations short, and remove probes when done.
6. Test new tools on a non-production node, and watch for throttling and "lost events" warnings. BPF maps use memory, and programs can fail to attach on kernels that lack a feature.
7. Be careful with `override()`, `signal()` and `system()`.
8. Hypervisors may block PMCs, and containers may block tracing.

### 10. Choosing a tool

Four rules of thumb: (1) start with counters, then profiling, then tracing; (2) use the cheapest tool that can answer the question, and the highest-level tool that can still see the thing you are measuring; (3) confirm important conclusions with a second tool; (4) keep a library of your own one-liners and of saved "normal" outputs.

### 13. Common mistakes

- Installing tools during the incident, without testing that stacks and symbols resolve.
- Forgetting that frequency-sampled `perf record` data are samples, not totals, and comparing sample counts across different events.
- Reading flame graphs from binaries without frame pointers or symbols and concluding there is "nothing there".
- Tracing very high-rate events (scheduler, `malloc`, per-packet) system-wide on production.
- Running `strace` on a hot production process (`ptrace` slows it 100x or more): use `perf trace` or BPF.
- Believing tool output without cross-checking (`top` snapshots, five-minute averages, `GPU-Util`).
- Leaving probes, trace sessions and `perf.data` files behind (disk fill and ongoing overhead).
- Concluding a system is untraceable because tracing from inside a container is blocked: trace from the host.
- Reading container `top`, `free` or `mpstat` as if it described the container (it is the host).
- Treating uprobes or kprobes as stable APIs in scripts that run across kernel versions.

### 14. Interview angles

- "Explain the difference between counters, profiling and tracing, and give overhead characteristics."
- "What is the difference between a tracepoint, a kprobe, a uprobe and USDT?"
- "How would you find why a process is slow when CPU is low?" Off-CPU analysis, delay accounting, `offcputime`, `strace -T`, PSI.
- "Walk through producing and reading a CPU flame graph. What do missing stacks mean?"
- "What does the IPC from `perf stat` tell you, and what are its limits in the cloud?"
- "When would you pick Ftrace over perf or BPF?" No extra dependencies, `function_graph` output, kernel code paths, embedded systems.
- "How does eBPF stay safe in the kernel? What is a map?"
- "BCC versus bpftrace?"
- "How do you profile the host side of a GPU training job and correlate it with the GPU timeline?"
- "What are the risks of tracing in production, and how do you control them?"

### Checkpoint questions (20)

<details>
<summary>1. Contrast the three observability collection mechanisms—Counters, Profiling, and Tracing—and their overhead models.</summary>

Counters (`vmstat`, `iostat`, `sar`, `nvidia-smi`) are in-memory integers in the kernel or hardware, always on, with almost no read cost. Profiling (`perf record -F 99`, `py-spy`) takes timer- or PMC-driven samples at a fixed rate (`49` or `99` Hz), giving predictable low overhead. Tracing (`perf trace`, Ftrace, BCC, `bpftrace`) runs on every occurrence of an event, so overhead grows with the event rate.
</details>

<details>
<summary>2. Why do CPU profilers sample at `99 Hz` (or `49 Hz`) instead of `100 Hz`, and why is `strace` dangerous on production workloads?</summary>

`99 Hz` avoids lockstep aliasing with `100 Hz` timers (every `10 ms`) in the OS or applications. `strace` uses `ptrace(2)`, which stops the target and switches context twice per system call, so syscall-heavy workloads can slow `10x` to `100x` or more.
</details>

<details>
<summary>3. Compare the five primary kernel/user event sources: `tracepoints`, `kprobes`, `uprobes`, `USDT`, and `PMCs`.</summary>

**Tracepoints** (`block:block_rq_issue`) are static kernel hooks (about `1,000–2,000`), with a best-effort stable API and low cost (`~100 ns`/event). **kprobes/kretprobes** patch any of `50,000+` kernel functions dynamically, with no API stability across kernels. **uprobes/uretprobes** instrument user-space functions (`libc:malloc`, `libcuda.so`); every hit traps into the kernel (`~1 µs`+), so they are expensive on hot functions. **USDT** probes are static user-space probes compiled into binaries and libraries. **PMCs** are hardware counters (cycles, instructions, cache and TLB misses).
</details>

<details>
<summary>4. What is Gregg's event-rate rule of thumb for tracing overhead, and how do you check an event's rate before tracing it?</summary>

With in-kernel aggregation, below about `~10,000` events/s is negligible and above about `~100,000` events/s adds measurable overhead (`sched:sched_switch`, `malloc`, per-packet events). Count first: `sudo perf stat -e EVENT -a -- sleep 1`, `funccount`, or `bpftrace -e 'k:func { @=count(); } interval:s:1 { exit(); }'`.
</details>

<details>
<summary>5. What does Linux Delay Accounting (`CONFIG_TASK_DELAY_ACCT`) measure, and why do `ip` and `ss` use `netlink` instead of `/proc/net`?</summary>

Delay accounting tracks how long each task **waits** for CPU run-queue latency, block I/O completion, swap-in paging and memory reclaim, exposed through the `taskstats` netlink interface to tools like `iotop`, `atop` and `getdelays`. `ip` and `ss` use binary `AF_NETLINK` sockets (`NETLINK_ROUTE`, `NETLINK_SOCK_DIAG`) to avoid the CPU cost of formatting and parsing large text tables from `/proc/net/tcp`.
</details>

<details>
<summary>6. What are PMC multiplexing and instruction-pointer skid, and why might `perf stat` fail to report hardware counters in a cloud VM?</summary>

Each core has only `4` to `8` programmable PMC registers, so if you request more events `perf` time-multiplexes them and scales the estimates. **Skid** is the lag between the instruction that caused a PMC overflow and the instruction pointer recorded when the interrupt fires. Precise events (Intel PEBS, AMD IBS; `cycles:p`, `:pp`, `:ppp`) reduce it. Cloud hypervisors often hide guest PMU access unless the instance is bare metal or dedicated.
</details>

<details>
<summary>7. How does `sar` (`sysstat`) work, and why should it be enabled on every cluster node even when Prometheus is deployed?</summary>

`sadc` runs periodically (systemd timer or `/etc/cron.d/sysstat`) and records hundreds of counters into binary daily archives in `/var/log/sysstat/saDD`. `sar` and `sadf -j` read them, either as history (`sar -f /var/log/sysstat/sa17 -s 02:00:00`) or live (`sar -q -r -B -d -n DEV 1 5`). Because `sadc` writes locally with almost no overhead, the history survives even when a node loses its connection to Prometheus.
</details>

<details>
<summary>8. What is the difference between `perf record -F 99` (frequency sampling) and `perf record -c 10000` (period/overflow sampling)?</summary>

`-F 99` adjusts the period to capture about `99` samples per CPU per second. `-c 10000` records one sample per `10,000` occurrences of the event. By default `perf record` uses frequency sampling (about `~4,000 Hz`) on hardware and software events, and period `1` (every event) on tracepoints.
</details>

<details>
<summary>9. Compare the three `perf record --call-graph` stack-walking modes (`fp`, `dwarf`, `lbr`).</summary>

`fp` (default) walks the frame-pointer chain: fast and low-overhead, but truncated for binaries built with `-fomit-frame-pointer`. `dwarf` unwinds with DWARF debug tables (`-dbgsym` packages): works without frame pointers, but produces large `perf.data` files and more CPU overhead. `lbr` uses Intel Last Branch Record registers holding `16` or `32` branches.
</details>

<details>
<summary>10. How do `perf trace`, `perf sched`, and `perf c2c` work?</summary>

`perf trace` traces syscalls and tracepoints live through ring buffers without stopping the process like `strace` (`perf trace --duration 10 -p PID` shows only syscalls slower than `10 ms`). `perf sched record`, `latency` and `timehist` measure per-task wakeup and run-queue delays. `perf c2c` (cache-to-cache) uses precise memory PMCs to find cache-line false sharing across cores.
</details>

<details>
<summary>11. On `x86-64` (AMD64 ABI), which registers hold the first six function arguments when creating a raw `perf probe` or Ftrace `kprobe` without debuginfo?</summary>

`%di` (`$arg1`), `%si` (`$arg2`), `%dx` (`$arg3`), `%cx` (`$arg4`), `%r8` (`$arg5`), `%r9` (`$arg6`). The return value is `$retval` (`%ax`).
</details>

<details>
<summary>12. How is Ftrace controlled without any user-space binary packages, and how do you isolate concurrent Ftrace users?</summary>

Entirely by writing strings to and reading files in the tracefs filesystem (mounted at `/sys/kernel/tracing`, or `/sys/kernel/debug/tracing`). To run independent sessions without clashing over `current_tracer`, create a subdirectory under `/sys/kernel/tracing/instances/NAME`.
</details>

<details>
<summary>13. In Ftrace `tracefs`, what is the difference between `trace` and `trace_pipe`, and what does the Function Profiler (`function_profile_enabled`) provide?</summary>

`trace` is a non-consuming view of the ring buffer you can reread. `trace_pipe` is a blocking stream that **consumes** events as you read them. `echo 1 > function_profile_enabled` with `set_ftrace_filter` records per-CPU call counts, total time, average time and variance for matched kernel functions in `trace_stat/function*`, at very low overhead.
</details>

<details>
<summary>14. What do the Ftrace `function_graph` duration symbols (`+`, `!`, `#`, `*`, `@`, `$`) mean, and what does the `hwlat` tracer detect?</summary>

`+` means over 10 µs, `!` over 100 µs, `#` over 1 ms, `*` over 10 ms, `@` over 100 ms, `$` over 1 s. The `hwlat` tracer spins in a tight kernel loop with interrupts disabled to detect CPU time stolen outside the OS kernel, such as BIOS System Management Interrupts (`SMI`s), BMC firmware polling and hypervisor steal.
</details>

<details>
<summary>15. What are Ftrace event triggers (`traceoff`, `stacktrace`, `hist`) and synthetic events?</summary>

Event triggers run an action inside the kernel when a tracepoint matches a filter: `traceoff` freezes the ring buffer on an anomaly (`traceoff if bytes > 65536`), `stacktrace` records the kernel stack, and `hist:key=...` builds a histogram in the kernel, read from the event's `hist` file. Synthetic events combine two tracepoints (`sys_enter` and `sys_exit`) to compute and histogram latencies entirely inside tracefs.
</details>

<details>
<summary>16. How does eBPF guarantee kernel safety and low overhead compared to copying raw events to user space?</summary>

The kernel **verifier** proves the program terminates (no unbounded loops), never dereferences unchecked pointers, and stays within stack and instruction limits. It is then **JIT-compiled** to native code. Counting, stacks and histograms are filtered and aggregated inside **BPF maps** in kernel memory, so only compact summaries cross to user space.
</details>

<details>
<summary>17. Match the core BCC / `libbpf-tools` utilities to their purpose: `execsnoop`, `opensnoop`, `biolatency`, `biosnoop`, `runqlat`, `offcputime`, `tcplife`, and `tcpretrans`.</summary>

`execsnoop`: short-lived `execve()` processes. `opensnoop`: `openat()` opens and `ENOENT` failures. `biolatency`: block I/O latency histogram per disk. `biosnoop`: each block request with PID and latency. `runqlat`: scheduler run-queue latency histogram. `offcputime`: stack traces weighted by time blocked off-CPU. `tcplife`: TCP session lifespan and byte counters. `tcpretrans`: TCP retransmissions with socket state.
</details>

<details>
<summary>18. Write the canonical `bpftrace` program to measure the microsecond latency histogram of `vfs_read()`, and explain why `/@start[tid]/` and `delete(@start[tid])` are required.</summary>

`kprobe:vfs_read { @start[tid] = nsecs; } kretprobe:vfs_read /@start[tid]/ { @us = hist((nsecs - @start[tid]) / 1000); delete(@start[tid]); }`. Keying by `tid` handles concurrent threads. The `/@start[tid]/` predicate skips return events whose entry happened before attach (which would give a bogus `nsecs - 0` delta). `delete` frees the map entry so stale timestamps neither leak nor corrupt later calls.
</details>

<details>
<summary>19. When should you use BCC (`libbpf-tools`) versus `bpftrace`?</summary>

Use **BCC** or `libbpf-tools` first when one of its `80+` canned, option-rich tools already answers the question (`biolatency -D`, `tcplife -T`, `offcputime -p PID`). Use `bpftrace` for a quick custom one-liner or a custom filter or histogram on specific kernel or application probes: about `~30` lines of high-level DSL versus about `~230` lines of C and Python for a BCC tool.
</details>

<details>
<summary>20. How do you combine **Nsight Systems** (`nsys`), **Nsight Compute** (`ncu`), and Linux host tracers (`perf`, `offcputime`, `biolatency`) when debugging a slow GPU training job?</summary>

Start with **Nsight Systems** (`nsys profile -t cuda,nvtx,osrt,cudnn,cublas`): a multi-step timeline shows whether the slowdown is **GPU idle bubbles** between kernels, **exposed NCCL collectives**, or **slow GPU kernels**. For idle gaps, use `perf record -F 99 -g`, `offcputime`, and `biolatency` or `nfsslower` on the host to see whether the CPU is launch-bound in Python or `ioctl`, or blocked in storage or network I/O. For one slow kernel, drill into it alone with **Nsight Compute** (`ncu`).
</details>
