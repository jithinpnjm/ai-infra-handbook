---
id: "ph-linux-08"
title: "Performance method and tools"
sidebar_label: "8. Performance and tools"
sidebar_position: 8
description: "The USE method, the 60-second checklist, drill-down, and the main observability tools: sar, perf, bpftrace."
---

# Performance method and tools

## Interview quick pass

**Method (30–45 sec).** Start with a measurable symptom and a baseline; define the affected workload and time window; apply USE (utilisation, saturation, errors) to each resource; then drill down from host to process, syscall and code path. Correlate metrics, logs and traces, change one variable at a time, and verify the result. Do not tune from a single snapshot.

**Tool selection:** counters for continuous health (`sar`, `vmstat`, `iostat`); per-process accounting (`pidstat`, `atop`); sampling profiles (`perf record/report`); event tracing (`ftrace`, BPF/bpftrace); and application-level latency histograms/traces. Use the least intrusive tool that can answer the question.

**Interview trap:** high load average does not prove CPU saturation; it also includes uninterruptible tasks. Separate CPU run-queue pressure from I/O wait and blocked tasks.


## 1.23 Performance methodology: USE, workload characterisation, drill-down

### 1. What "systems performance" covers

Start with a distributed training job that runs slower than you expect. One step is slow, but the reason could sit almost anywhere along the path the work travels. Systems performance is the study of that whole path, from the application down to the hardware. The path covers the application, the libraries, the runtime, the kernel, the drivers, the hardware and the network. For a distributed job it also covers every server and service involved, which is where the search becomes wide.

Walk that path once for a training job. The work leaves the data store and crosses the network filesystem and the CPU data pipeline. It continues through host memory, PCIe and the GPU. Then it reaches NVLink and NVSwitch, the NIC and fabric, and the collective library. Any one of those hops can be the slow one. If you have no diagram of that path, draw one first, because you cannot analyse what you have not mapped.

Most performance work aims at one of three goals. You can reduce latency, which shows up as user experience, step time or time to first token. You can raise throughput, which is the rate at which the job or the service completes work. You can also reduce cost by removing waste. On GPU clusters, idle accelerators dominate cost, so cost reduction usually means raising goodput. Goodput is the useful work you get per GPU-hour.

Many people do performance work. Administrators, SREs, developers, network and storage engineers, and dedicated performance engineers all play a part. Each usually works inside its own area, so the network team checks the network and the storage team checks the disks. Hard problems cross those boundaries, and that is why a shared method matters more than any single expert.

Performance work also spans a project's whole life. You set objectives, build models and characterise prototypes. You run non-regression testing, benchmark releases and prove the idea in the target environment. After that come production tuning, monitoring, incident analysis and tooling. Cloud makes canary and blue-green rollouts cheap, which can tempt you to skip the early steps. Do the early steps anyway when you can, because architectural performance mistakes are the most expensive to fix later.

#### Two perspectives

The same system looks different depending on where you stand, and both views are honest. Resource analysis looks up from the hardware. Workload analysis looks down from the request.

- Resource analysis is the view administrators usually take. You start with the resources and their metrics: IOPS, throughput, utilisation, saturation and errors. It serves capacity planning and one question: is any resource at its limit?
- Workload analysis is the view developers and SREs usually take. You start with the work being applied and the service's response: request rate, latency and completion, which shows up as errors. The attributes of the workload, the who, what, why and how much, reveal unnecessary or unbalanced work. The fastest request is the one you do not make.

Hard problems benefit from both views, because each one finds what the other quietly assumes away.

### 2. Vocabulary and concepts

Performance talk uses a few words loosely, and two engineers can argue for an hour before noticing they mean different things. So pin the words down before you measure anything. This chapter uses throughput for the rate of work done, such as requests, tokens or samples per second, and IOPS for operations per second. Latency is the time an operation spends waiting before service starts, and response time is waiting plus service.

Utilisation is the fraction of an interval a resource was busy. Saturation is work that cannot be serviced yet and waits in a queue. Errors are failed or retried operations, which are cheap to check and often decisive. The bottleneck is the resource that limits the whole system, and removing one reveals the next.

A good test is to say each number out loud with its unit and its interval. "Throughput is high" fails that test, because nobody could act on it. Tokens per second per GPU, averaged over a stated interval, passes it, because a colleague would measure the same thing you did.

Two points cause the most confusion. Bandwidth is the maximum possible throughput, while throughput is the rate actually achieved. A link with plenty of bandwidth can still deliver poor throughput if the work arrives in bursts. Utilisation surprises people most. A device can be 100% busy and still accept more work, because busy and full are different things: an NVMe drive with a deep queue is a good example. Likewise, a cache hit ratio is not linear in benefit. Going from 98% to 99% matters far more than going from 10% to 11%. A miss costs the same either way, so what matters is how many misses are left.

#### Latency and time scales

Convert everything to time when you can, because time is the one currency every component accepts. You cannot compare 100 network I/Os with 50 disk I/Os. You can compare 100 ms of network time with 50 ms of disk time. It also helps to know the orders of magnitude, so that a suspicious number stands out before you dig. The table below scales things so that a 0.3 ns CPU cycle equals one second. Read the scaled column as a rough map of how far apart the events are.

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
| Physical server reboot | minutes | tens of millennia |

Read the scaled column to feel the gap. A DRAM access feels like 6 minutes, and a cross-continent network round trip feels like 4 years. Keep those two feelings in mind the next time a loop touches memory or a lock waits on a remote node.

The AI-relevant rows are orders of magnitude too, and they depend on your hardware, so verify them on your own platform. HBM access takes hundreds of ns, and an NVLink hop takes around a microsecond or less. A PCIe transfer carries launch overhead in the microseconds, and a GPU kernel launch takes a few microseconds. NCCL small-message latency runs tens of microseconds inside a node and tens to hundreds across nodes. A checkpoint write to a parallel filesystem takes seconds to minutes.

Use the table to spot results that are physically implausible. A "10 µs" disk read is really a cache hit, not a disk. That single check has ended more wild theories than any profiler.

#### Other concepts

Every tuning has a price, and you can rarely have good, fast and cheap all at once. You can usually pick two, which is why "just make it faster" is not a plan. Many trade-offs pit CPU against memory, so you either cache results or recompute them. Tunables show the same tension. A small filesystem record size suits random I/O, while a large one suits streaming. Small network buffers suit many connections, and large buffers suit throughput.

Tuning pays off most when it sits close to the work. Eliminating a database query in the application can give 20x. Tuning a storage device may give 20%. For AI, removing a pointless host-device copy or fusing kernels beats tuning TCP buffers. Still, observe from the OS level too, because that view often explains application behaviour.

Depth depends on return on investment, so know when to stop. Stop when you have explained the bulk of the problem. A 3x CPU rise where the cause you found accounts for 12% of the CPU is *not* explained. Stop, too, when the potential gain is smaller than the cost of the analysis, or when a larger payoff exists elsewhere. At GPU-cluster scale, one percent of goodput is worth real money, so a deeper analysis can be justified.

Be careful with values copied from elsewhere. Tunable values from blogs, vendor slides or last year's cluster are like medicine from someone else's cabinet. They may have expired, they may be wrong for your hardware, or they may be workarounds for bugs that are already fixed. Keep each tunable in version control, with a comment that says why it is set and when to re-check it. See chapter 1.22.

Ask whether a system is slow because of load or because of its architecture. Too much load looks like a multithreaded app busy on all CPUs, with requests queueing. A poor architecture looks like a single-threaded app saturating one core while 63 cores sit idle, or threads contending for one lock. The request-rate trend helps you tell them apart. A steady rate with rising duration points at architecture or resources. A rate and duration that both rise point at load.

Scalability describes how performance changes as you add load or resources. It is linear at first. Then it reaches a knee, where contention begins, and it can eventually decline because of coherence overheads. Some resources degrade fast, such as memory when paging starts, and disks. Others degrade slowly, such as CPU. Services that return errors instead of queueing, such as a 503, keep response times flat, but they fail requests.

Metrics are not free or perfect. Collecting them costs CPU, which is the observer effect. Metrics can also be wrong or stale, or they can be defined differently between versions. Verify any surprising number with a second source.

Caches come with their own vocabulary. You track the hit ratio and the miss rate, and you describe a cache as cold, warm or hot. Warm-up can take hours when the next tier is slow. Picture a flash cache of 600 GB, fed at 16 MB/s. It takes ten hours to warm, so benchmarks must report the cache state. On AI jobs, that means the page cache, dataset caches, the first epoch versus later epochs, and the GPU memory allocator's cache.

Known-knowns, known-unknowns and unknown-unknowns form a useful ladder, and it explains why checklists beat intuition. You know the CPU is 10% busy, which is a known-known. You know you have not looked at interrupt load, which is a known-unknown. You do not know that interrupts consume cores, which is an unknown-unknown. As you learn more, unknown-unknowns turn into known-unknowns. A checklist that goes resource by resource, the USE method, is built to expose them.

Before you start measuring, agree on these terms with the people who will read your numbers.

### 3. The problem statement comes first

Suppose someone tells you the nightly training run is slower than it used to be. This is the moment where three engineers give three different guesses. Before you log in, stop and ask questions instead. Often the answers alone reveal the cause, even over the phone, and you save the trip entirely.

Ask these six questions first.

1. What makes you think there is a performance problem? Ask which metric looks wrong and which user complaint started the chase.
2. Has the system ever performed well? That tells you whether this is a regression or something that was never good.
3. What changed recently? Think software, firmware, driver, kernel, hardware, load, data, configuration and neighbours.
4. Can the problem be expressed as latency or runtime? Step time, tokens per second, time to first token and job duration all qualify.
5. Does it affect other users, nodes and jobs, or only this one?
6. What is the environment? Record the hardware, versions, topology, scheduler, container and library versions.

For GPU work, add more questions, because the shape of the job matters as much as the machine. Which model and batch size are in use? Which parallelism strategy is running, and how many nodes and GPUs does it use? What throughput do you expect, and where did that expectation come from? Published results, an earlier run and a theoretical estimate are all possible sources. Is the slowdown constant or periodic? Are all ranks slow, or is there one straggler? Does it reproduce on one node?

Write the answers down before you touch the system. They become the problem statement you test against, and later they become the record that shows whether your fix actually worked.

### 4. Anti-methods and good methods

Picture the engineer who starts with the tool they know best, because the tool is comfortable and the question is not. A method exists to stop that. It fixes the order of the questions, so your favourite tool comes after the evidence rather than before it. The table compares the habits that waste time with the ones that work.

| Method | Description | Verdict |
|---|---|---|
| **Streetlight** | Use the tools you know or that are easy, wherever the light is good (running `top` because you know it) | Anti-method: finds *an* issue, not *the* issue |
| **Random change** | Change tunables until it improves; keep what looks better | Anti-method: unexplained, fragile, may encode workarounds, risk at peak |
| **Blame-someone-else** | Hypothesise a component you do not own and hand it over without data | Anti-method: wastes other teams; demand screenshots of tools run |
| **Ad hoc checklist** | A list of known checks (e.g. `r_await` over 10 ms) | Fast, but point-in-time and limited to known issues; keep it current |
| **Problem statement** | Section 3 | Always first |
| **Scientific method** | Question, hypothesis, prediction, test, analysis. Observational test or experimental test (change one thing; if it fails, revert before the next hypothesis). "Negative tests" deliberately worsen something to confirm cause | Core |
| **Diagnosis cycle** | hypothesis → instrumentation → data → hypothesis, quickly | Core; move to data fast so bad theories die early |
| **Tools method** | List tools, metrics, interpretations | Works, but only as good as the tool inventory; unaware of what is missing |
| **USE** | For every resource: utilisation, saturation, errors | Systemic bottlenecks fast |
| **RED** | For every service: request rate, errors, duration | User-facing health of services |
| **Workload characterisation** | Who, why, what, how over time | Finds unnecessary or malicious load |
| **Drill-down** | Monitor → identify → analyse; five whys | Root cause |
| **Latency analysis** | Split an operation's time into components, descend into the largest | Binary search through the stack |
| **Method R** | Response-time-based approach from Oracle tuning | Same latency-first idea applied to databases |
| **Event tracing** | Inspect individual events (packets, I/O, syscalls) with timestamps | When summaries hide outliers |
| **Baseline statistics** | Record "normal" for comparison | Answers "is this normal for this system?" |
| **Static performance tuning** | Check configuration at rest | Finds misconfigurations (1 GbE negotiated, failed RAID member, debug mode on) |
| **Cache tuning** | Cache high in the stack; check enabled, hit ratio, size, double-caching | Targeted |
| **Micro-benchmarking** | Artificial simple workloads | Establishes component limits (chapter 1.25) |
| **Performance mantras** | Don't do it; do it but not again; do it less; do it later; do it when they're not looking; do it concurrently; do it more cheaply | Order of effectiveness for fixes |

Take the three anti-methods first, because you will meet them in yourself. Streetlight finds an issue, but not necessarily the issue you need. Random change may make a number look better, but you cannot explain why. Blame-someone-else hands your problem to another team with no evidence, which is how a ticket bounces for a week.

Begin with the problem statement instead, then run the scientific method and the diagnosis cycle. The diagnosis cycle moves from hypothesis to instrumentation to data and back. It should run quickly, so bad theories die early.

An observational test watches the system while it runs. An experimental test changes one thing, and if the change does nothing, you revert it. A negative test deliberately worsens something to confirm a cause, which sounds strange until you need to prove that a suspect is guilty.

The tools method is only as good as your tool inventory, and it cannot show you what that inventory is missing. An ad hoc checklist, such as `r_await` over 10 ms, is quick but point-in-time, so keep it current. USE sweeps every resource and finds systemic bottlenecks fast. RED looks at each service from the user's side.

Workload characterisation asks who, why, what and how, over time. Drill-down moves from monitor to identify to analyse, and five whys takes you to the root cause. Latency analysis splits an operation's time into components and descends into the largest. Method R applies the same latency-first idea to Oracle databases.

Event tracing inspects individual events with timestamps, which helps when summaries hide outliers. Baseline statistics record what normal looks like, and they turn "it feels slower" into a comparison. Static performance tuning catches misconfigurations, such as a link that negotiated 1 GbE, a failed RAID member or debug mode left on. Cache tuning checks that caches are enabled, what the hit ratio is, how big they are, and whether you are caching twice. Micro-benchmarking uses artificial, simple workloads to find component limits.

The performance mantras rank fixes, and the order is the whole point. The best fix is: don't do it. Next comes: do it, but not again. Then do it less, do it later, do it when they're not looking, do it concurrently, and do it more cheaply.

#### The Scientific Method in practice (examples)

*Observational.* Suppose training steps on node 17 are slow, and only that node. You suspect its data loader is starved by a slow local NVMe. You predict that `iostat` will show high await on that device, and that GPU `sm` activity will drop in lockstep. Then you look, and the prediction fails. The await is normal and the data loader queue is full, so the GPU is waiting in NCCL. The NVMe is not the cause. Return to step 2 with a new hypothesis, such as a slow NIC link. A failed prediction is information, not a wasted trip.

*Experimental.* Does disabling NUMA balancing raise throughput? Your hypothesis says yes, and the prediction is smaller run-to-run variance and fewer page faults. Run an A/B comparison on identical nodes, with the same data and pinned clocks. Use confidence intervals from section 9. If the setting has no effect, revert it and write down that you tried.

#### Elimination is also an answer

A resource with low utilisation, no saturation and no errors is valuable evidence. It removes that resource from the search, which is progress even though nothing was fixed. Document these negative findings as carefully as the positive ones, so other teams do not re-check the same dead end.

### 5. The Linux 60-second checklist

![Performance methodology: USE method and the 60-second checklist](/img/linux-prelims/57a-perf-methodology.jpg)

*Figure: Systems performance methodology from problem statement to drill-down.*

A host is slow, and someone wants an answer now. Run these commands in the first minute of any investigation on a Linux host. The list is deliberately short, because this is a first look and not the whole investigation. Each one is covered in later chapters, where you will learn to read its output properly. Here, read each output once before you move on.

| # | Command | What to check |
|---|---|---|
| 1 | `uptime` | Load averages 1/5/15 min: trend up or down; compare against logical CPU count; remember it includes uninterruptible tasks |
| 2 | `dmesg -T \| tail` | Kernel errors: OOM kills, hardware errors, GPU Xid/NVRM messages, link flaps, throttling |
| 3 | `vmstat -SM 1` | `r` run queue, `b` blocked, swap `si/so`, `free`, `cs`, `us/sy/id/wa/st` |
| 4 | `mpstat -P ALL 1` | One hot CPU (single-thread bottleneck or interrupts), `%steal`, `%soft` |
| 5 | `pidstat 1` | Which processes use CPU; user versus system time |
| 6 | `iostat -sxz 1` | Disk IOPS, throughput, await, `%util`, queue size |
| 7 | `free -m` | Memory and page cache; available memory |
| 8 | `sar -n DEV 1` | Interface throughput and packet rates versus line rate |
| 9 | `sar -n TCP,ETCP 1` | TCP connection rates and retransmits |
| 10 | `top` | Overview; sanity check of the above |

Add these checks when you are on a GPU node. All of them are read-only. Option names vary by driver and DCGM version, so check the flags on your own system.

| # | Command | What to check |
|---|---|---|
| 11 | `nvidia-smi` | All GPUs present; driver/CUDA versions; memory use; processes; power draw versus cap; temperature; throttle reasons (`nvidia-smi -q -d PERFORMANCE`) |
| 12 | `nvidia-smi dmon -s pucvmet -d 1` | Per-GPU power, utilisation (sm, mem, enc/dec), clocks, memory, PCIe and NVLink throughput, ECC and Xid-related counters per second |
| 13 | `nvidia-smi topo -m` and `nvidia-smi nvlink -s` | Topology matrix (NV#, PIX, PXB, PHB, SYS, NODE), NVLink active links |
| 14 | `dcgmi dmon -e 1002,1003,1004,1005,1009,1010,203,252` (field IDs vary) or `dcgmi diag -r 1` | SM activity/occupancy, tensor-pipe activity, DRAM activity, NVLink and PCIe throughput; quick health test |
| 15 | `journalctl -k \| grep -iE 'NVRM\|Xid\|nvidia'` | GPU errors (Xid 79 fallen off the bus, 48/63/64/94/95 ECC and retired pages, 74 NVLink errors; consult NVIDIA's Xid catalogue) |
| 16 | `ibstat`, `ibv_devinfo`, `rdma link`, `perfquery` or `ethtool -S` | Link state and rate, error counters (symbol errors, link downs, retransmits) |
| 17 | `cat /proc/pressure/{cpu,memory,io}` | PSI: tasks stalled on each resource |
| 18 | `numastat`, `lstopo`, `cat /proc/cmdline`, `sysctl -a` diff vs baseline | Placement and drift |

Be careful with one number in particular, because it misleads almost everyone at first. `GPU-Util` in `nvidia-smi` only means that a kernel was running on at least one SM during the sample. It does not mean the GPU is doing useful, efficient work. If you keep one tiny kernel running, the GPU still shows 100%. For a better picture, look at SM activity and occupancy, tensor-core activity and memory bandwidth. Above all, compare **achieved model FLOPs utilisation (MFU)** and tokens/s against what you expected.

### 6. The USE method

**For every resource, check utilisation, saturation and errors.** Resources are the physical components, and some software ones too. The method works through *resources*, not tools. You build the full list of questions first, then find a tool for each. Any question you cannot answer is a known unknown, and writing it down is part of the work.

The diagram below is the loop, and it is worth reading once as a picture of the habit. For each resource you ask the cheap question first, and only then the expensive ones.

When you read the results, check in this order. Errors come first, because they are cheap and objective. Saturation comes second, because any amount of it matters. Utilisation comes third, because it needs interpretation.

Express each metric in a clear form, so that a colleague can compare it with their own. Utilisation is a percent over an interval, such as "one CPU at 90%". Saturation is a queue length or wait time, such as "run queue of 4". Errors are counts, such as "50 disk errors".

As you work through the table, watch out for three traps. Trap 1 is interval length. Five-minute averages can show 40% while every second saturates, so look at 1 s data. Trap 2 is the 60% line. Above about 60% utilisation, queueing delays become frequent for non-preemptible resources, such as disks, NICs and links. CPUs can preempt, so they degrade more gracefully. Trap 3 is that the first finding is not necessarily the finding. Systems can have several issues, so you fix one, re-measure, and iterate.

Include software resources too, because a sweep that skips them is not a sweep. Mutex locks, thread pools, file descriptors, process counts and connection pools all count. So do resource controls, such as cgroup limits. For a memory cgroup, utilisation is usage versus the cap. Saturation is an allocation failure or swapping caused by the limit, even when the host itself is fine. CPU quota throttling is saturation, as chapter 1.18 explains.

#### RED for services

Now aim the same discipline at services, where the machine can look healthy and the user is still unhappy. Apply RED to every service, such as inference endpoints, schedulers, registries and feature stores. RED stands for **R**equest **r**ate, **E**rrors and **D**uration, and you should use percentiles for duration, because an average hides the users who waited. USE describes machine health, while RED describes user health, and the two complement each other. The request rate shows at once whether a slowdown comes with more load, which is a load problem, or with the same load, which points to architecture or resources.

For LLM serving, duration splits into queue time, time to first token (TTFT), time per output token (TPOT) and total. Each part points at a different fix, which is why the split repays the effort. Track tokens/s, batch size, KV-cache utilisation and the number of preemptions and evictions too, see Part 10. Fill in the USE table for your own GPU server, and treat every blank as a question to answer.

### 7. Workload characterisation

A cluster is busy and nobody can say why. Before you study how fast anything runs, look at what is being asked of it. Characterise the **input**, not the resulting performance. Ask four questions about the load:

- Who is causing the load? Name the user, job, tenant, client IP or process.
- Why is the load issued? Look for the code path, the stack trace, the API and the dataset.
- What are its characteristics? Check IOPS, bytes, read/write mix, request size, sequence lengths, batch size, collective types and sizes, and direction. Include the *variance*, not just the averages.
- How does it change over time? Look for a daily pattern, a ramp, bursts, or changes per epoch.

Check even when you expect the answer, because the surprise is where the win hides. An unexpected client is sometimes an attack, a mis-deployed cron job, or a runaway retry loop. The best wins come from eliminating unnecessary work, since removing a job beats making it faster. If you cannot eliminate it, throttle it with resource controls. Take a backup that compresses during peak training. You can limit it with cgroup CPU and I/O limits, as chapter 1.18 explains.

Use the AI version of these questions, because a training job and a web service have different anatomy. For a training run, characterise the step anatomy: data loading time, host-to-device copies, forward, backward, optimizer, all-reduce volume and count per step, and checkpoint cadence and size. For inference, study the request mix: prompt length distribution, output length distribution, concurrency and arrival process. For storage, study the access pattern: many small files versus large shards, sequential versus random, and read-after-write. These feed simulation benchmarks in chapter 1.25 and capacity plans in section 10. Before you size anything, write down the characteristics of the load.

### 8. Drill-down and latency analysis

You now have a suspect. The sweep says a resource is busy, or a user says the service feels slow. What you do not have is the one hop that explains the time. Drill-down is how you get from the suspect to the cause without guessing.

#### Three-stage drill-down

Drill-down narrows the search in three stages, from the whole fleet down to one resource. Picture a map: first the country, then the city, then the street. The order matters, because each stage tells the next one where to look.

1. Monitoring runs all the time and covers the whole cluster. It uses high-level metrics and alerts, from Prometheus, Grafana or the DCGM exporter, and exporters expose their counters over HTTP. Monitoring tells you that something is wrong and when it started. It also lets you correlate the problem with changes, such as deploys and driver updates.
2. Identification looks at a suspect node or job. You run the 60-second checklist and USE to find *which* resource or area is involved.
3. Analysis uses profilers and tracers, such as `perf`, flame graphs, bpftrace, Nsight Systems/Compute, the PyTorch profiler and NCCL traces. They find the code path, device or interaction responsible.

#### Five whys

Ask "why" repeatedly. Answer each time from evidence, and stop when you reach something you can act on. Here is how that looks in one real incident. Take a training job whose throughput dropped 20%. Its step time grew, so the all-reduce phase lengthened. One rank started that phase late, because its data loader stalls now and then. The host page cache was being evicted, so the dataset was re-read from the network filesystem every epoch. A neighbour process on that node pins a large amount of memory, so the cache no longer fits. Your action is to fix the memory budget or cgroup limits, and to add a cache-hit-ratio alert. The root cause was three layers away from the symptom, which is why stopping at the first plausible answer would have missed it.

#### Latency analysis: halve the problem

Break an operation's time into components, then descend into the larger one. Each step is a measurement, not a guess, which is what makes the halving safe. Take an LLM inference request. You find a latency problem, because the p99 TTFT is high. Is the time spent on the GPU or before it? It is before. Is the wait in the queue or in tokenization? It is in the queue. Is the queue long because arrivals exceed service capacity, or because batches are held? The batch scheduler waits for a fill timeout, so you adjust the policy. Each answer picks one of two branches, so a handful of questions covers a very wide stack.

The same procedure works on a training step. Treat the step as data, plus host-to-device copies (H2D), plus compute, plus communication, plus optimizer, plus checkpoint. Time each part, which profilers do for you, and descend into the largest.

#### Event tracing

Summaries hide outliers, and outliers are what users feel. When averages look fine but users still complain, trace individual events. Use `tcpdump -ttt` for packets, `biosnoop` for block I/O, `strace -T` or `perf trace` for syscalls, and the Nsight Systems timeline for GPU kernels and copies. You can also trace scheduler wake-ups and NCCL operations. For each event, record its input attributes, its start and end times so you get latency, and its result. A latency outlier can be caused by *previous* events, through head-of-line blocking, rather than by its own properties. Only the event sequence reveals that. Tracing costs overhead, so use short windows in production.

#### Baselines and static tuning

Baseline statistics record what normal looks like, and a baseline is a promise to your future self. On a healthy node, run a script that collects the 60-second checklist outputs, `sysctl -a`, `lscpu`, `lspci -vv` link states, `nvidia-smi -q`, firmware versions and benchmark results. Those benchmarks include `nccl-tests`, `dcgmi diag` and a small reference training step. Store the baseline with the image version. After an incident or a change, diff against it, and take baselines before and after every change. If no baseline exists, "summary since boot" counters are a coarse substitute.

Static performance tuning audits the configuration at rest. Ask whether each component makes sense for the workload, whether it is configured for it, whether it was autoconfigured wrongly, and whether it has degraded. Typical findings include a 400 Gb NIC that negotiated 100 Gb or runs at PCIe x8, a failed RAID member, and a GPU with a downgraded PCIe link. Check that last one with `lspci -vv` `LnkSta`. Other findings include a stale kernel or firmware, IP forwarding enabled, THP or governor settings that have drifted, a small `ulimit -l`, a cgroup driver mismatch, debug logging left on (`NCCL_DEBUG=INFO` in production, `CUDA_LAUNCH_BLOCKING=1`), and a filesystem nearly full. Across a fleet, this is the cheapest and highest-yield check, because configuration drift is the most common cause of "identical" nodes behaving differently.

#### Performance mantras

Performance mantras rank the fixes, from most effective to least, and the ranking is more useful than the list. Don't do it. Remove unneeded work, such as a redundant copy or a debug sync. Next, do it, but don't do it again. Cache the tokenized data, the compiled kernels or the KV prefix cache. Then do it less, by reducing polling, checkpoint frequency and logging. Do it later with async checkpointing or write-back. Do it when they're not looking, with off-peak maintenance or background compaction. Do it concurrently, overlapping communication and compute with multiple streams or data-loader workers. Last, do it more cheaply with faster hardware, lower precision or a better algorithm.

Before you tune anything, check the configuration at rest and compare it against your baseline.

### 15. Putting a method into practice: a template

Here is the whole chapter as one flow, the way you would walk through it during an incident. Nothing in it is new by this point, and that is the point: a template is only useful once each step feels familiar.

Follow the flow in the diagram. Start with the problem statement, then set a baseline. Run the 60-second checklist and a USE sweep. If a resource is implicated, drill down on it. Otherwise, analyse the workload and latency, and audit the static configuration. Form a hypothesis, change one thing, and predict the result. Then verify against the baseline, quantify the gain and document the work. Finally, add monitoring and alerts, and update the checklist or runbook.

Always write down what you observed, with commands and timestamps. Write down the hypothesis, the test, the result and the decision too. That turns firefighting into a team asset, for incident reviews and runbooks, and it is how a team stops solving the same problem twice.

### 17. Common mistakes

Most mistakes come from skipping the method, and they share a family resemblance. Starting with a favourite tool instead of a method is common. So is changing tunables without a hypothesis or a baseline. Changing several things at once is another trap, and so is not reverting failed experiments, which leaves the system carrying a change nobody understands.

Don't trust a single number. `GPU-Util`, the load average and a five-minute CPU average each look like a verdict, but none of them is one. Report averages only with percentiles and distributions.

Optimising a component that is not on the critical path, such as asynchronous work, wastes effort. Benchmarking the load generator, a warm cache or a single run gives you a number you cannot trust, because you measured the instrument rather than the system.

Forgetting resource controls, such as cgroup throttling and memlock limits, leaves holes in the USE sweep. Ignoring errors and small counters, like corrected ECC, link retrains and PCIe replays, lets them grow into outages at the worst possible moment.

Skipping baselines means you never know what normal is. Fixing the first problem you find, and then stopping, is risky. Before you close an investigation, check that your fix explains the bulk of the symptom.

### 18. Interview angles

Interviewers ask these questions to see whether you have a method, not whether you have memorised a tool list. Think through each one before you read the hints.

"A training job is 30% slower than last week. What do you do in the first 15 minutes?" Start with the problem statement and what changed. Then diff against the baseline, run the 60-second checklist and a USE sweep, check for stragglers, and drill down.

"GPU-Util shows 100% but throughput is low. Why?" Explain what utilisation means on a GPU. Then point to small kernels, communication, MFU and SM activity.

"Explain USE and RED. When do you use each?"

"What is the difference between a load problem and an architecture problem? How do you tell?"

"Explain Little's law and apply it to LLM serving capacity."

"Why not run a serving cluster at 95% utilisation?" Talk about queueing and tail latency.

"How would you prove that a kernel parameter change helped?" Talk about A/B tests, repeats, variance and confidence.

"Scaling from 8 to 64 GPUs gives only 3x. Hypotheses and tests?" Talk about Amdahl and USL, topology, message sizes, stragglers and the data pipeline.

"Describe a performance investigation you led: what was your method and how did you know when to stop?"

### Checkpoint questions (20)

<details>
<summary>1. What is the difference between latency, response time, throughput, bandwidth, and IOPS?</summary>

Response time is the total time an operation takes, which is the wait time plus the service time. Latency is the time spent waiting before service. You can qualify it as request or network latency. Throughput is the rate of work actually done, in bytes/s, tokens/s or requests/s. Bandwidth is the theoretical maximum throughput of a link or bus. IOPS counts I/O operations per second, whatever the size of each transfer.
</details>

<details>
<summary>2. Why should you convert performance metrics into time (`latency`) whenever possible?</summary>

Counts like "100 network packets" and "50 disk reads" cannot be added or compared directly. Utilisation percentages have the same problem. Convert both to time, and they become comparable. Say you spend 100 ms in network I/O and 50 ms in disk I/O along the synchronous path. Now you can compare the two directly, and you can calculate the exact Amdahl speedup of fixing each one.
</details>

<details>
<summary>3. Define Utilization, Saturation, and Errors in the USE method, and explain why `100%` time-based utilization does not always mean `100%` capacity.</summary>

Utilisation is the fraction of time a resource was busy, or the fraction of its capacity in use. Saturation is the degree to which extra work cannot be serviced at once, so it must queue. Errors are counts of failed or retried operations. Time-based utilisation can read 100% even when capacity is not full. A parallel resource, such as an NVMe SSD with 64k queues or a multi-lane NIC, counts as "100% busy" whenever a single request is active. It can still have more than 90% of its parallel capacity unused.
</details>

<details>
<summary>4. Name the three anti-methods and how the Problem Statement + Scientific Method replace them.</summary>

The three anti-methods are the streetlight anti-method, which means running familiar tools where the light is good, random change, which means guessing and tweaking tunables until something seems faster, and blame-someone-else, which means passing the ticket to another team without evidence. Replace them by first answering the 6-question problem statement. Then apply the scientific method: `Question -> Hypothesis -> Prediction -> Test -> Analysis`. Change one variable at a time, and revert the failed tests.
</details>

<details>
<summary>5. List the ten commands of the Linux 60-second checklist and what each reveals.</summary>

The ten commands, and what each one reveals, are these. `uptime` shows the 1, 5 and 15-minute load averages. `dmesg -T | tail` shows OOM kills and Xid, NVRM and other hardware errors. `vmstat -SM 1` shows the run queue `r`, blocked `b`, swap `si/so`, and the CPU split `us/sy/id/wa/st`. `mpstat -P ALL 1` shows per-core balance, a hot CPU, `%soft` and `%steal`. `pidstat 1` shows CPU per process. `iostat -sxz 1` shows disk `await`, `aqu-sz` and `%util`. `free -m` shows `MemAvailable` and the cache. `sar -n DEV 1` shows NIC throughput and packets. `sar -n TCP,ETCP 1` shows TCP connects and retransmits. Last, `top` gives a combined overview.
</details>

<details>
<summary>6. What additional commands belong on a 60-second checklist for an 8-GPU training or inference node?</summary>

Add these for an 8-GPU training or inference node. Run `nvidia-smi` and `nvidia-smi -q -d PERFORMANCE` to check presence, power draw against the cap, and thermal or power throttle reasons. Run `nvidia-smi dmon -s pucvmet -d 1` for 1-second SM and memory clocks, PCIe and NVLink throughput, and ECC. Use `nvidia-smi topo -m` and `nvidia-smi nvlink -s` for topology and active NVLink lanes. Use `dcgmi dmon` or `dcgmi diag -r 1` for SM occupancy and tensor-pipe activity. Run `journalctl -k | grep -iE 'NVRM|Xid'` to find GPU errors. Check `ibstat`, `perfquery` or `ethtool -S` for RDMA link state and symbol or CRC errors. Finally, read `cat /proc/pressure/{cpu,memory,io}`.
</details>

<details>
<summary>7. Why is `GPU-Util` in `nvidia-smi` a misleading efficiency metric, and what should you measure instead?</summary>

`GPU-Util` only reports the share of sampling intervals in which at least one kernel ran on at least one Streaming Multiprocessor (SM). Suppose a tiny kernel uses 1 of 132 SMs and runs continuously. It still shows `100% GPU-Util`. So measure what the GPU actually does. Look at DCGM SM occupancy, Tensor Core activity, DRAM bandwidth utilisation, Model FLOPs Utilization (`MFU`), and tokens/s or samples/s.
</details>

<details>
<summary>8. In what order does the USE method check U, S, and E, and why must software resources and cgroup limits be included?</summary>

Check errors first, because they are quick to read, objective and rarely harmless. Check saturation second, because any queueing adds latency directly. Check utilisation third. You must also check software resources, such as mutexes, thread pools, file descriptors and `RLIMIT_MEMLOCK`. Include container cgroup limits too, such as `cpu.stat` `nr_throttled`, and `memory.current` against `memory.max`. A container often hits its cgroup cap while the physical host is mostly idle.
</details>

<details>
<summary>9. Why do 5-minute monitoring averages hide saturation, and what is the 60% utilization rule?</summary>

Picture a resource that is 100% saturated for 10 seconds of every minute, and idle for the other 50 seconds, shows a calm 17% average over a 5-minute window. Meanwhile, requests suffer severe queueing spikes during each burst. So always inspect 1-second intervals, with `vmstat 1`, `iostat 1` or `dmon -d 1`, or check the PSI counters. For non-preemptible resources, such as disks, NICs and GPU inference streams, queueing delay rises nonlinearly above about 60% to 70% average utilisation. By 60% utilisation, the M/D/1 waiting time has doubled.
</details>

<details>
<summary>10. What is the RED method, and how does it distinguish a load problem from an architecture/resource problem?</summary>

RED monitors every service through Request rate, Errors and Duration. Duration means latency percentiles, such as p50, p95 and p99, plus `TTFT` and `TPOT` for LLM serving. If Duration rises at the same time as the Request rate spikes, applied load is driving the slowdown. If Duration rises while the Request rate stays constant, the cause is an internal resource bottleneck, configuration drift or architectural contention.
</details>

<details>
<summary>11. What four questions does Workload Characterization ask, and why can it achieve larger speedups than hardware tuning?</summary>

Workload characterisation asks four questions. Who is generating the load, by PID, user, tenant or IP? Why is it being called, by code path, stack trace or API? What is the profile, covering IOPS, bytes, the R/W ratio, batch and sequence sizes, and variance? And how does it vary over time? This can beat hardware tuning. Eliminating unnecessary work at the top of the stack is the "fastest request is the one you never make" idea. It routinely yields 10x to 20x gains, compared with 10% to 20% from low-level kernel tuning.
</details>

<details>
<summary>12. Explain the three stages of Drill-Down Analysis, Latency Analysis (binary search), and the Five Whys.</summary>

The three-stage drill-down moves from fleet-wide monitoring, with dashboards and alerts, to node-level identification, with the 60-second checklist and USE. Then it goes to deep analysis, with profiling and tracing using `perf`, `bpftrace` and `Nsight Systems`. Latency analysis splits the total operation time into two or more synchronous phases, such as `data + H2D + compute + collective + checkpoint`. It then drills into the largest fraction, and repeats. Five whys chains evidence-backed causes until you reach the root cause you can act on.
</details>

<details>
<summary>13. What is Static Performance Tuning, and what are six common static misconfigurations found on GPU nodes?</summary>

Static performance tuning audits the configured state of hardware and software at rest, not the live load. Six findings are common on GPU nodes. First, a PCIe link is downtrained, such as x8 or Gen3 instead of x16 Gen5 in `lspci -vv`. Second, a NIC negotiated at 100 GbE instead of 400 GbE, or has the wrong MTU. Third, the CPU frequency governor is left on `powersave` instead of `performance`. Fourth, `nvidia-persistenced` or `nvidia-fabricmanager` is inactive. Fifth, `ulimit -l` (`memlock`) or `vm.max_map_count` is left at defaults. Sixth, debug flags, `NCCL_DEBUG=INFO` or `CUDA_LAUNCH_BLOCKING=1`, stay enabled in production.
</details>

<details>
<summary>14. List the seven performance mantras in order from most effective to least effective.</summary>

The seven performance mantras, from most effective to least, are these. Don't do it, which means eliminating unnecessary work. Do it, but don't do it again, which means caching results. Do it less, by coalescing, sampling or reducing frequency. Do it later, by deferring work or writing back asynchronously. Do it when they're not looking, during off-peak windows. Do it concurrently, by parallelising and overlapping compute with communication. Do it more cheaply, using faster hardware or lower precision.
</details>

<details>
<summary>15. State Amdahl's Law and Gunther's Universal Scalability Law (`USL`), and explain why throughput can decline at high GPU counts under USL.</summary>

Amdahl's law is C(N) = N / (1 + α(N - 1)), where α is the serial or contended fraction. Capacity approaches a ceiling of 1 / α. Gunther's USL adds a pairwise coherence, or crosstalk, penalty, β: C(N) = N / (1 + α(N - 1) + βN(N - 1)). When β is greater than 0, as with all-to-all or all-reduce synchronisation across nodes, the quadratic term βN(N - 1) grows faster than N. Aggregate throughput then peaks and falls as you add workers.
</details>

<details>
<summary>16. State Little's Law (`L = λW`) and the M/D/1 response-time formula, and apply both to an inference server.</summary>

Little's law says that average concurrency equals the arrival rate times the mean residence time, L = λW. At λ = 200 req/s and W = 0.050 s, L = 10 requests are in flight. For an M/D/1 queue, with Poisson arrivals, a deterministic service time s and utilisation ρ, the mean response time is r = s(2 - ρ) / (2(1 - ρ)). At ρ = 60%, r = 1.75s. At ρ = 80%, r = 3.0s. At ρ = 90%, r = 5.5s.
</details>

<details>
<summary>17. Why are arithmetic averages dangerous for latency and transfer rates, and when must you use percentiles and the harmonic mean?</summary>

Latency distributions are often bimodal, with fast cache hits and slow misses, and they carry long tails. The arithmetic mean describes neither mode. So SLOs and straggler analysis in distributed training must use percentiles, such as p50, p95 and p99, plus histograms and heat maps. When you average rates, such as MB/s or tokens/s across equal or weighted work segments, use the harmonic mean: `total_work / sum(work_i / rate_i)`. Do not use the arithmetic mean.
</details>

<details>
<summary>18. Contrast the four primary observability tool types: Counters, Profiling, Tracing, and Monitoring.</summary>

Counters, such as `vmstat`, `iostat`, `sar`, `ethtool -S` and `nvidia-smi`, read cheap cumulative kernel and hardware registers. You compute rates and averages from them. Profiling, with `perf record -F 99`, `py-spy` and flame graphs, samples running stack traces to show where time goes. Tracing, with `strace`, `tcpdump`, `bpftrace` and `Nsight Systems`, captures individual events with timestamps, which exposes outliers and ordering. Monitoring, with Prometheus, Grafana and the DCGM exporter, records time series and triggers alerts across the fleet.
</details>

<details>
<summary>19. Define Model FLOPs Utilization (`MFU`), Scaling Efficiency, and Goodput on an AI training cluster.</summary>

MFU is the achieved model arithmetic FLOPs per second, worked out from the model architecture and tokens/s, divided by the GPU's peak theoretical dense FLOPs/s at that precision. Scaling efficiency is `throughput(N) / (N * throughput(1))`. Goodput is the fraction of paid cluster GPU-hours that produce committed forward training progress. It excludes time lost to node crashes, restarts, checkpoint stalls, data starvation and straggler waits.
</details>

<details>
<summary>20. In Case Study 2 ("benchmarking a data-pipeline change"), why did both library versions plateau at `700 samples/s`, and what two lessons follow?</summary>

In Case Study 2, the single-threaded load generator on the client saturated 100% of one CPU core at 700 samples/s. So it capped the test before the server was stressed. A fixed-rate test at 700/s then showed the new library used 30% CPU against 20%, which is 1.5x more CPU per sample. Parallelising the load generator revealed the true server ceilings: 3,500/s for the old version and 2,300/s for the new one. The two lessons are to benchmark the benchmarker, which is active benchmarking, and to normalise results to resource cost per request.
</details>

## 1.24 Observability tools: perf, ftrace, BPF and bpftrace

### 1. Tool coverage: what can each tool see?

Suppose a training job is slow and you finally have a shell on the node. Before you type anything, picture the machine the way the tools see it. At the top are applications, then system libraries, then the system-call interface. Below those sit the kernel subsystems: VFS and filesystems, the scheduler, the memory manager, TCP/IP and the block layer. Device drivers and devices sit at the bottom.

Most tools focus on one resource. A few are **multi-tools** that reach every layer, and those are `perf`, Ftrace, BCC and bpftrace.

It helps to think of these four names as three lenses on the same machine. `perf` samples and counts, using hardware events and stacks. Ftrace reads the kernel's own call flow through tracefs. BPF loads small programs that run whenever an event fires. Each lens sees something the other two miss, and each one costs something different to run.

**Static performance tools** examine configuration at rest. Good examples are `lscpu`, `lspci -vv`, `lsblk`, `dmidecode`, `ip` and `ethtool`, `mount`, `sysctl`, and `nvidia-smi -q`. They support the static-tuning method from 1.23. A static check catches a wrong link speed, a degraded PCIe width, a disabled cache, or a mismatched MTU. It is also the calmest work you will do all week.

**Crisis tools** are the ones you need when the system is already in trouble. That is the worst time to discover they are missing. Installing packages on a thrashing node may take minutes. A node with a full disk or a broken network may not be able to install anything at all. So bake the crisis tools into node images, or ship a privileged **debug container/image** that you can deploy on a node. Share the target's namespaces when you need to. Picture the alternative: a panicking node at three in the morning and no `perf` on it.

The table lists the recommended packages, using Debian and Ubuntu names. Other distributions name them differently.

| Package | Provides |
|---|---|
| `procps` | `ps`, `top`, `vmstat`, `uptime`, `free` |
| `util-linux` | `dmesg`, `lsblk`, `lscpu`, `lsns`, `nsenter` |
| `sysstat` | `iostat`, `mpstat`, `pidstat`, `sar` |
| `iproute2` | `ip`, `ss`, `nstat`, `tc` |
| `numactl` | `numactl`, `numastat` |
| `linux-tools-common`, `linux-tools-$(uname -r)` | `perf`, `turbostat` (kernel-matched) |
| `bpfcc-tools` (aka `bcc-tools`) | `opensnoop`, `execsnoop`, `runqlat`, `runqlen`, `biolatency`, `biosnoop`, `tcplife`, `tcpretrans`, `profile`, `funccount`, `trace`, `argdist`, `stackcount`, … |
| `bpftrace` | `bpftrace` plus tool scripts |
| `trace-cmd`, `kernelshark` | Ftrace front end and GUI |
| `perf-tools-unstable` / github perf-tools | Ftrace-based shell tools (`funccount`, `funcgraph`, `iosnoop`, `execsnoop`, `kprobe`, `uprobe`) |
| `ethtool`, `nicstat`, `iperf3`, `tcpdump` | NIC counters, throughput, packets |
| `msr-tools`, `linux-cpupower`, `rasdaemon`, `ipmitool`, `smartmontools`, `nvme-cli`, `pciutils` | Hardware state, errors and sensors |
| `rdma-core`, `infiniband-diags`, `perftest` | RDMA/IB state, counters and micro-benchmarks |
| NVIDIA: `nvidia-smi`, DCGM (`dcgmi`), Nsight Systems CLI (`nsys`), Nsight Compute (`ncu`) | GPU state, health, profiling |

The last row covers the NVIDIA tools, which later sections join to the host tools.

Installing the packages is not enough, because tracing tools also need kernel options. The kernel must provide `CONFIG_FTRACE`, `CONFIG_BPF`, `CONFIG_BPF_SYSCALL`, `CONFIG_BPF_EVENTS`, `CONFIG_KPROBES`, `CONFIG_UPROBES` and `CONFIG_PERF_EVENTS`. Modern CO-RE tools also need BTF, which is `CONFIG_DEBUG_INFO_BTF`. Scheduler and delay statistics depend on `CONFIG_SCHEDSTATS`, `CONFIG_PSI` and `CONFIG_TASK_DELAY_ACCT`.

Profilers need stack-walking support, which is a separate prerequisite from the packages. You can use frame pointers, which modern distributions are re-enabling by default. You can also use DWARF or ORC with debug symbols. Python needs perf trampoline or map support, or a Python-aware profiler.

Finally, validate each tool before the crisis arrives. Run it on a healthy node, and keep a saved example of its normal output. That saved baseline is worth more than any manual page on the day something breaks.

### 2. Tool types

A node is slow, and a dozen tool names are competing for your attention. Two questions sort them faster than any list of names. The first asks whether a tool looks at the whole system or at one process. The second asks whether it counts things or reacts to events. The table places common tools on that grid.

| | System-wide | Per-process |
|---|---|---|
| **Counters** | `vmstat`, `mpstat`, `iostat`, `nstat`, `sar`, `ethtool -S`, `nvidia-smi dmon` | `ps`, `top`, `pmap`, `pidstat`, `/proc/PID/*` |
| **Events: profiling (sampling)** | `perf record`, BCC `profile`, `perf top` | `gprof`, valgrind/cachegrind, `py-spy`, language profilers (JFR, Go pprof, Python cProfile) |
| **Events: tracing (every event)** | `perf trace`, Ftrace, BCC, bpftrace, `tcpdump`, `biosnoop`, `execsnoop` | `strace`, `ltrace`, `gdb` (stops the process) |

#### Fixed counters

The kernel keeps integer counters that go up as events happen, such as packets, I/Os, interrupts, context switches and page faults. Think of a car odometer. It only ever goes up, and you learn your speed by reading it twice. A common design here is a pair of cumulative counters. One counts the events, and the other sums the total time spent in them. Read both twice, one second apart, and the difference gives you the per-second rate and the average latency. Counters are effectively free because they are always on. The only cost is reading them.

`vmstat 1` prints deltas, but its first line is a summary since boot. On some versions that line mixes boot values with current values, so you should ignore it or understand it first. Per-process counters come from `/proc/PID/`. System-wide counters come from `/proc` and `/sys`.

#### Profiling

Profiling samples the state of the system at a fixed rate. Picture a security camera that takes one photograph per interval. For example, a profiler can record the instruction pointer, or the whole stack, at 99 Hz on every CPU for 30 seconds. It then studies the set of samples. The typical choice is 99 Hz rather than 100 Hz, so the samples do not fall in step with periodic activity. The overhead follows directly from the sampling rate, which is why timer-based profiling is generally safe in production. The result is a coarse picture of where time goes, not a record of every event.

#### Tracing

Tracing records every occurrence of an event, or runs code on each one. Its overhead therefore grows with the event rate, and it can distort timing. Logging is low-frequency tracing that is always enabled. Prefer system-wide tracers with filters, such as `perf` and BPF, over per-process stoppers such as `gdb` and `strace`. The stoppers can slow the target by 100x or more, because `ptrace` stops the process at each event.

#### Monitoring

Monitoring records metrics continuously over time. `sar` does this for a single host. For a fleet, teams use Prometheus with exporters such as node_exporter, the DCGM exporter and cAdvisor. Other options include Performance Co-Pilot, collectd, and SNMP for devices, with Grafana for dashboards. Most monitoring products show the same kernel-counter statistics that the CLI tools show. That means learning the `vmstat`, `iostat` and `sar` metrics also explains the dashboards. Prefer agents that read kernel interfaces directly, rather than agents that run tools and parse their output.

### 4. sar: system activity reporter

A job failed at 02:40 last night. By the time you log in, every counter looks healthy again. `sar` is the counter-based monitor from the `sysstat` package, and it was built for that exact moment, because it keeps history.

Two parts make it work. The collector, `sadc`, runs from cron or a systemd timer and archives system-wide statistics. The reporter, `sar` with `sadf`, reads those statistics back. The archive covers CPU, memory, paging, swap, I/O and block devices. It also covers network interfaces and protocols such as TCP, UDP, ICMP and IP errors. Interrupts, softirqs, context switches, load, run queue, power, temperature and fan sensors, and filesystems are included too. Add `-S XALL` for more breakdowns.

The tool is old, but it is reliable. Its man page names the SNMP equivalent of each statistic. It often solves a problem by itself, because it gives you **history** on a host that has no monitoring. The commands below turn on collection on Ubuntu, read the archive, and print live samples.

```bash
# enable collection (Ubuntu): set ENABLED="true" in /etc/default/sysstat, then restart; collect every 5 min, all stats:
#   */5 * * * * root command -v debian-sa1 > /dev/null && debian-sa1 1 1 -S ALL        (in /etc/cron.d/sysstat)
sudo systemctl enable --now sysstat
sar                              # today's CPU history (archive in /var/log/sysstat/saDD)
sar -u -n TCP,ETCP               # CPU, TCP rates, TCP errors/retransmits from the archive
sar -q -r -B -b -d -p -n DEV 1 5 # LIVE: run queue/load, memory, paging, I/O, disks (pretty names), NICs; 5 samples at 1 s
sar -f /var/log/sysstat/sa17 -s 02:00:00 -e 03:00:00     # a past window
sadf -j -- -n TCP | jq .         # JSON;  sadf -d (CSV/DB);  sadf -g (SVG graphs)
man sar                          # statistic definitions incl. SNMP names, e.g. active/s [tcpActiveOpens]
```

Collect at 1 to 5 minute intervals when you want history. Use live mode, `sar 1`, when you need to see per-second behaviour. As section 6 of 1.23 explains, five-minute averages hide bursts.

### 6. perf

![Performance tools: sar, perf, BPF and choosing a tool](/img/linux-prelims/57b-perf-tools.jpg)

*Figure: Which performance tool sees what, and how to choose one.*

Suppose the job is slow and you suspect the CPU side. `perf` is the first lens to reach for. It is the official Linux profiler. It is a multi-tool that lives in the kernel source tree, under `tools/perf`, and it front-ends the kernel's `perf_events` subsystem. It began with PMC counting and sampling. It later grew to trace tracepoints, kprobes, uprobes and USDT. It also gained subcommands for the scheduler, locks, memory and cache-line analysis. `perf` is especially good at **CPU profiling**, which samples stack traces. It also handles **PMC analysis** of the microarchitecture, and **scheduler tracing**. Use it to answer four kinds of question. Which code paths use the CPU? Are the CPUs stalled on memory? Why do threads leave the CPU? What does the disk I/O pattern look like?

Install the `linux-tools-$(uname -r)` package on Ubuntu, or `perf` on RHEL. The package must match the running kernel closely. Unprivileged use is governed by `kernel.perf_event_paranoid`. A value of 2 or higher blocks most access for non-root users, and `-1` allows everything. Capabilities matter too, namely `CAP_PERFMON` and `CAP_SYS_ADMIN`. Containers need these capabilities, plus an unconfined seccomp profile, which chapter 1.21 covers.

#### Subcommands

The table lists the subcommands you will use most. The last row groups the less common ones.

| Command | Purpose |
|---|---|
| `perf list` | List events (hardware, software, cache, PMU, tracepoint, probe, SDT) |
| `perf stat` | Count events (PMCs, software, tracepoints) for a command, PID or system; shows IPC |
| `perf record` | Sample/trace events to `perf.data` |
| `perf report` | Summarise `perf.data` (TUI or `--stdio`) |
| `perf script` | Print raw samples; feed flame graph generators and custom scripts |
| `perf top` | Live profile |
| `perf trace` | Live system-call and event tracing (low-overhead `strace` replacement, system-wide) |
| `perf probe` | Create kprobes, uprobes, USDT-based dynamic events |
| `perf sched` | Scheduler latency and timeline analysis (`record`, `latency`, `map`, `timehist`) |
| `perf mem`, `perf c2c` | Memory access profiling; cache-line contention and false sharing |
| `perf lock`, `perf kmem`, `perf kvm`, `perf ftrace`, `perf diff`, `perf annotate`, `perf timechart`, `perf bench`, `perf buildid-cache`, `perf inject` | Locks, slab, KVM guests, Ftrace wrapper, differential profiles, annotated disassembly, charts, micro-benchmarks, symbol cache, stream editing |

#### Events

`perf list` shows the event kinds. **Hardware events** are PMC-based, and the common ones are `cycles`, `instructions`, `branch-misses`, `cache-misses` and `bus-cycles`. **Hardware cache events** include `L1-dcache-load-misses` and `LLC-loads`. **Software events** include `cpu-clock`, `task-clock`, `page-faults`, `context-switches` and `cpu-migrations`.

**Kernel PMU and vendor events** run to many hundreds, for example `mem_load_l3_hit_retired.*` and `cycle_activity.*`. **Raw** events look like `rNNN` or `cpu/event=0x3c,umask=0x0/`. **Tracepoint events** look like `sched:sched_switch`, `block:block_rq_issue` or `syscalls:sys_enter_*`, and they include initialised kprobes and uprobes. **SDT events** are the USDT probes.

Hardware events use human-readable names, which can be wrong or missing on new processors. If a PMC result looks suspicious, try the raw event code.

**Frequency versus period sampling.** This distinction surprises people, so it is worth slowing down for. On PMC or software events, `perf record` defaults to frequency sampling, at about 4,000 Hz per CPU. It does not capture every event, so the counts in `perf.data` are samples, not totals. At about 4,000 Hz, a 30-second run collects roughly 120,000 samples per CPU. At `-F 99`, the same run collects about 2,970. Tracepoint events default to period 1, which means every event.

You can choose `-F 99` for a frequency, `-c N` for one sample per N events (overflow sampling), or `-c 1` for everything. Use `-c 1` with care, especially for context switches. `perf stat` always counts all events.

Two kernel limits apply. `kernel.perf_event_max_sample_rate` throttles sampling, and `kernel.perf_cpu_time_max_percent` sets the CPU budget for the sampling interrupt, for example 25%. Check for lost events with `perf report -D | tail`.

#### perf stat: counting

Run `perf stat` first to check an event's rate before you trace or record it. Counting is cheap, so this is always the first step, and it gives you an overhead estimate. It also gives you IPC. An *insn per cycle* below about 0.5 suggests memory stalls. Above about 1.5 to 2, the CPU is executing efficiently, as chapter 1.18 explains. Filters such as `--filter 'prev_pid == 25467'` apply to tracepoints.

```bash
sudo perf stat -a -- sleep 5                       # whole system, default counters (IPC shown as a shadow statistic)
perf stat ./prog                                   # a command: task-clock, context-switches, cpu-migrations, page-faults, cycles, instructions (insn per cycle), branches, branch-misses
perf stat -p PID -- sleep 10                       # an existing process
perf stat -e cycles,instructions,cache-misses,LLC-load-misses,dTLB-load-misses -p PID -- sleep 10
perf stat -e 'sched:sched_switch' -a -I 1000       # per-second interval counts (Ctrl-C ends)
perf stat -e sched:sched_switch -a -A -I 1000      # per-CPU (balance); --per-core, --per-socket aggregate
perf stat -G docker/<id> -a -- sleep 10            # a cgroup (containers; cgroup event name as in perf_event hierarchy)
perf stat -e raw_syscalls:sys_enter -I 1000 -a     # syscalls/sec system-wide
perf stat -e 'block:*' -a -- sleep 10              # block event rates (check before recording)
```

#### perf record / report / script: profiling and tracing

The commands below record a profile, summarise it, and print the raw samples.

```bash
sudo perf record -F 99 -a -g -- sleep 30           # system-wide CPU profile with stacks (frame-pointer unwinding)
sudo perf record -F 99 -p PID --call-graph dwarf -- sleep 10    # DWARF unwinding (needs debuginfo; big files, higher overhead)
sudo perf record -F 99 -a --call-graph lbr -- sleep 10          # Intel LBR (shallow depth)
sudo perf record -F 99 -e cpu-clock --cgroup=<cgroup-path> -a -- sleep 10    # one container/cgroup
sudo perf record -e cycles:pp -c 100000 -p PID -- sleep 5       # precise cycle sampling
sudo perf record -e LLC-load-misses -c 100 -ag -- sleep 5       # stacks leading to every 100th LLC miss
sudo perf record -e sched:sched_switch/max-stack=5/ -a -- sleep 1       # context switches with 5-frame stacks
sudo perf record -e block:block_rq_issue,block:block_rq_complete -a -- sleep 10
sudo perf report --stdio -n                        # text summary with sample counts; TUI by default
sudo perf report --stdio --no-children --sort comm,dso,sym
sudo perf script --header -F comm,pid,tid,cpu,time,event,ip,sym,dso | head      # raw samples + metadata header
```

With no `-e`, `record` picks the best CPU-profiling event it can find. It tries `cycles:ppp`, then `cycles:pp`, then `cycles:p`, then `cycles`. If PMCs are unavailable, which is common in many VMs, it falls back to the software event `cpu-clock`.

Stack walking uses frame pointers by default, through `--call-graph fp`. A binary built without frame pointers shows broken or missing stacks. Distribution packages used `-fomit-frame-pointer` as their historical default. You can fix this in three ways. Use a distribution or build that keeps frame pointers, such as Ubuntu 24.04 or Fedora, which enable them by default. Recompile with `-fno-omit-frame-pointer`. Or use `--call-graph dwarf`, which needs `-dbgsym` packages, or use LBR.

Python profiles show interpreter frames, not Python functions, unless you use Python 3.12's perf trampoline (`python -X perf`), `PYTHONPERFSUPPORT=1`, `py-spy` or perf map files. Report layouts differ too. `children` shows the cumulative time including callees, while `self` shows only the time spent in the function. `caller` and `callee` set the order of the call graph.

#### Flame graphs

Two engineers are arguing about where the time goes. A flame graph ends that argument in about a minute. It turns thousands of stack samples into one picture. Each box is a function. Its width is proportional to the time, measured in samples, spent in that function and its callees. The y-axis is the stack depth. Look for **wide plateaus**.

```bash
sudo perf record -F 99 -a -g -- sleep 30
sudo perf script > out.perf
git clone https://github.com/brendangregg/FlameGraph
./FlameGraph/stackcollapse-perf.pl out.perf | ./FlameGraph/flamegraph.pl > cpu.svg        # open in a browser (clickable, searchable)
# newer perf (5.8+):  sudo perf script report flamegraph
```

Three variants are common. **Off-CPU flame graphs** weight stacks by the time threads spend blocked, from `offcputime` or scheduler tracepoints, and they show why threads wait. **Memory flame graphs** cover malloc and page-fault stacks. **Differential flame graphs** compare a before and an after. You can also combine a flame graph with a **subsecond-offset heat map**, called FlameScope, to examine variation within a profile. Flame graphs rank among the most valuable tools once you have the basic metrics. CPU time spent in spin locks, `memcpy`, allocation, page faults, compression or slow legacy kernel paths becomes obvious in them.

#### perf trace: lightweight tracing

`perf trace` prints events live. It does not write `perf.data`. By default it traces system calls system-wide, with far less overhead than `strace`, which uses `ptrace`. Reach for it when a single syscall looks suspicious and you want the whole system's view.

```bash
sudo perf trace -p PID                                      # syscalls of a process, low overhead
sudo perf trace -e 'syscalls:sys_enter_openat' --filter 'filename ~ "*.safetensors"' -a    # filtered, system-wide
sudo perf trace -e block:block_rq_issue,block:block_rq_complete --no-syscalls
sudo perf trace --duration 10 -a                            # syscalls slower than 10 ms
```

#### Documentation

Read `man perf`, and run `perf <subcommand> --help` for the man pages named `perf-record(1)`, `perf-stat(1)` and so on. The kernel's `tools/perf/Documentation` and the perf wiki also help, along with published one-liner lists. `perf` gains features with every kernel, so check the release notes on KernelNewbies before you assume a feature exists.

### 8. BPF, BCC and bpftrace

Suppose you want a histogram of `read()` sizes across the whole machine, updated live. What would you even write that in? **Extended BPF (eBPF)** is a safe virtual machine inside the kernel, and it is the third lens. You load small programs, and they run when events fire. Those events can be tracepoints, kprobes, uprobes, USDT, timers, perf events or network hooks. The kernel **verifier** checks that the program cannot crash the kernel, using bounded loops and memory-safe access. Only then does the program get JIT-compiled.

Unlike older tracers, BPF is programmable. A program can filter events and store state in **maps**, such as hash tables, arrays, per-CPU maps and histograms. A map is a small key-value store that lives in the kernel and survives between events. A program can compute latency too. It aggregates **in the kernel** and sends only summaries to user space. That makes per-event latency histograms and stack counting affordable on production systems. Copying every event to user space would drown those systems. BPF also powers networking (XDP, tc, Cilium), security (Falco, Tetragon, seccomp-bpf) and observability products. This chapter covers the tracing front ends.

BPF needs Linux 4.9 or later for most tools, and 4.4 or later for basic BCC. The kernel options `CONFIG_BPF`, `CONFIG_BPF_SYSCALL` and `CONFIG_BPF_EVENTS` must be present. Modern **CO-RE** ("compile once, run everywhere") tools also need BTF, which lives at `/sys/kernel/btf/vmlinux`. Running a tool requires root, or `CAP_BPF` with `CAP_PERFMON`, and `CAP_SYS_ADMIN` on older kernels. Container security profiles typically block BPF, as chapter 1.21 explains. Your kernel upgrade policy matters here. kprobe-based tools can break when internal functions change, while tracepoint-based tools are more stable.

#### BCC: canned tools and a framework

BCC, the BPF Compiler Collection, is the first of the two BPF front ends, and it offers more than 80 ready-made tools. They are Python front ends with C BPF programs. Each one comes with a man page and example files under `/usr/share/bcc/tools/*` and `*_example.txt`. Start with a tool, not a script. The tool names are the vocabulary of modern Linux performance work. The table groups them by area.

| Area | Tools |
|---|---|
| CPU / scheduler | `execsnoop` (new processes), `runqlat` (run-queue latency histogram), `runqlen`, `runqslower`, `cpudist` (on/off-CPU time), `profile` (stack sampling), `offcputime` (blocked time by stack), `offwaketime`, `wakeuptime`, `cpuunclaimed`, `llcstat`, `hardirqs`, `softirqs`, `syscount` |
| Memory | `memleak`, `oomkill`, `drsnoop` (direct reclaim), `slabratetop`, `cachestat`, `cachetop` |
| File systems | `opensnoop`, `filelife`, `vfsstat`, `vfscount`, `fileslower`, `ext4slower`/`xfsslower`/`nfsslower`/`btrfsslower`, `ext4dist`/`xfsdist`/`nfsdist`, `filetop`, `mountsnoop` |
| Disk | `biolatency`, `biosnoop`, `biotop`, `bitesize`, `biopattern`, `blkthrot`, `ioprofile` |
| Network | `tcplife` (sessions with duration/bytes), `tcpconnect`, `tcpaccept`, `tcpretrans`, `tcptop`, `tcpdrop`, `tcpstates`, `tcpsynbl`, `sockstat`, `gethostlatency`, `solisten`, `netqtop` |
| Languages / apps | `funccount`, `funclatency`, `funcslower`, `stackcount`, `trace`, `argdist` (multi-tools), `dbslower`, `mysqld_qslower`, `pythoncalls`/`javacalls`/`phpflow`-style tools, `ucalls`, `uflow`, `ugc`, `gethostlatency` |
| Security / misc | `killsnoop`, `capable`, `sslsniff`, `syncsnoop`, `mountsnoop`, `bashreadline`, `criticalstat` |

The commands below show what the most common tools answer. Each one prints a histogram, a log or a count.

```bash
sudo runqlat 10 1                 # scheduler latency histogram (10 s, 1 report)
sudo runqlat --cgroupmap ...      # per-cgroup variants exist in newer versions (flag: check version)
sudo biolatency -m -D 10 1        # block I/O latency in ms, per disk
sudo biosnoop | head              # per-I/O: process, disk, bytes, latency
sudo opensnoop -T -x              # file opens with timestamps and failures
sudo execsnoop -t                 # short-lived processes (cron, health checks, 'nvidia-smi' storms)
sudo tcplife -T                   # TCP connections: pid, local/remote, tx/rx KB, duration
sudo tcpretrans -l                # retransmits with kernel state
sudo offcputime -p $(pgrep -n python) 30 > off.txt    # off-CPU stacks (feed flamegraph.pl)
sudo profile -F 99 -f 30 > cpu.folded                  # folded CPU stacks for flame graphs
sudo funccount 'vfs_*' ; sudo funccount -i 1 't:block:*' ; sudo funclatency vfs_read
sudo stackcount t:block:block_rq_insert                # which stacks create block I/O
sudo trace 'do_sys_open "%s", arg2'                    # printf-style kernel tracing
sudo argdist -H 'r::vfs_read()'                        # histogram of vfs_read return values (sizes/errors)
sudo hardirqs -d ; sudo softirqs -d                    # IRQ time distributions (NIC/NVMe cost on cores)
```

Newer distributions package the CO-RE versions as `*-bpfcc`. On Debian and Ubuntu, for example, that is `runqlat-bpfcc`. They also ship libbpf-tools, such as `runqlat`. Those need no Python or LLVM dependency, and they start up at lower cost. You can use `-h` and the examples file to learn the options. BCC resembles C programming. It is powerful but complex, and a typical tool runs 200+ lines. bpftrace resembles shell scripting.

#### bpftrace: a high-level tracing language

bpftrace is "awk for tracing". If you know awk, you already know the shape: a pattern, and an action that runs when the pattern matches. A program is a set of probes. Each probe has an optional filter and one or more actions.

```text
probe[,probe...] /filter/ { action; action; }
```

The **probe types** include `tracepoint:subsys:event` (`t:`), `kprobe:func` (`k:`), `kretprobe:func` (`kr:`), `uprobe:/path:func` (`u:`), `uretprobe:` (`ur:`), `usdt:/path:provider:probe` (`U:`), `software:`, `hardware:` for PMCs, `profile:hz:99` for timed sampling on all CPUs, and `interval:s:1` for timed reporting. There are also `watchpoint:`, `kfunc:` and `kretfunc:`, which use BPF trampolines and need BTF, plus the special `BEGIN` and `END` probes. Wildcards work too, as in `kprobe:vfs_*`. List the matches first with `bpftrace -l 'kprobe:vfs_*'`. The cap is set by `BPFTRACE_MAX_PROBES`, which defaults to 512.

The **variables** include built-ins such as `pid`, `tid`, `uid`, `comm`, `nsecs`, `elapsed`, `cpu`, `kstack`, `ustack`, `arg0..argN`, `args->field` for tracepoint fields, `retval`, `probe`, `func`, `curtask`, `cgroup`, and `$1..` for script parameters. Scratch variables such as `$x` are local to an action block. Maps such as `@name` are global, and bpftrace prints them on exit. Keys look like `@m[pid, comm]`.

The **map functions** are `count()`, `sum(x)`, `avg(x)`, `min(x)`, `max(x)`, `stats(x)`, `hist(x)` for a power-of-2 histogram, `lhist(x, min, max, step)` for a linear histogram, `delete(@m[k])`, `clear(@m)`, `print(@m)` and `zero(@m)`. The **functions** include `printf()`, `str(ptr)`, `ksym()`, `usym()`, `kaddr()`, `ntop()`, `join()`, `system()`, `cat()`, `time()`, `signal()`, `exit()`, `override()`, which is dangerous, and `cgroupid()`.

Run the one-liners below as root.

```bash
# one-liners (run as root)
bpftrace -e 'tracepoint:syscalls:sys_enter_openat { printf("%s %s\n", comm, str(args->filename)); }'
bpftrace -e 'tracepoint:raw_syscalls:sys_enter { @[comm] = count(); }'                          # syscalls by process
bpftrace -e 'profile:hz:49 /pid == 189/ { @[ustack] = count(); }'                               # user stacks of one PID
bpftrace -e 'tracepoint:syscalls:sys_exit_read { @bytes = hist(args->ret); }'                   # read() sizes
bpftrace -e 't:block:block_rq_issue { @bytes = hist(args->bytes); }'                           # block I/O size histogram
bpftrace -e 'kr:tcp_recvmsg /retval >= 0/ { @recv_bytes[comm] = hist(retval); }'               # TCP receive size by process
bpftrace -e 'kprobe:vfs_* { @[probe] = count(); }'                                              # which VFS functions run
bpftrace -e 't:sched:sched_switch { @[kstack, comm] = count(); }'                               # why threads switch (stack)
bpftrace -e 'k:vfs_read { @ts[tid] = nsecs; } kr:vfs_read /@ts[tid]/ { @us = hist((nsecs - @ts[tid]) / 1000); delete(@ts[tid]); }'
bpftrace -e 'tracepoint:syscalls:sys_enter_kill { printf("%s -> pid %d sig %d\n", comm, args->pid, args->sig); }'
bpftrace -lv 'tracepoint:syscalls:sys_enter_read'                                               # fields available in args
bpftrace -e 'k:vfs_read { @ = count(); } interval:s:1 { exit(); }'                              # measure an event's rate cheaply
```

You can also keep a program in a file, such as `vfsread.bt`. Run it with `bpftrace vfsread.bt`, or make it executable with a `#!/usr/bin/bpftrace` line. The file below times `vfs_read()` and prints a latency histogram in microseconds.

```text
// time vfs_read() and print a latency histogram in microseconds
kprobe:vfs_read { @start[tid] = nsecs; }
kretprobe:vfs_read /@start[tid]/ {
    $duration_us = (nsecs - @start[tid]) / 1000;
    @us = hist($duration_us);
    delete(@start[tid]);
}
```

The pattern is worth remembering. **An entry probe stores a timestamp in a map keyed by thread ID. The return probe computes the delta, aggregates it in a histogram, and deletes the key.** The `/@start[tid]/` filter protects against calls that were already in flight when tracing began. Without that filter, the delta would be "now minus zero". Name your maps meaningfully, such as `@us` or `@bytes`, because the name appears in the output. Extra keys give you breakdowns, such as `@us[pid, comm] = hist(...)`. For control flow, bpftrace offers `if/else`, the ternary `?:`, `unroll()`, and `while()` loops on Linux 5.3 and later kernels.

#### Overhead and safety rules

1. Count first. Measure the event rate with `perf stat -e event -a sleep 1`, `funccount`, or `bpftrace -e 'k:func { @=count(); } interval:s:1 {exit();}'`.
2. As a rough guide, under about 10k events per second is negligible, and above about 100k per second needs care. Scheduler, memory allocation, network packet and syscall-per-sample events can exceed 1M per second on busy GPU hosts.
3. Prefer tracepoints over kprobes, for stability and lower cost. Prefer kprobes over uprobes, because every uprobe hit traps into the kernel. Avoid uprobes on hot functions, such as `malloc`, `memcpy` and CUDA launch paths at high rates.
4. Prefer in-kernel aggregation, with maps and histograms, over printing every event.
5. Use filters on PID, cgroup, comm and size thresholds, and keep durations short. Stop tracing when you are done, and remove the perf and ftrace probes.
6. Test new tools on a non-production node. Watch for `perf_event_max_sample_rate` throttling and "lost events" warnings. BPF programs consume memory through their maps, and they can fail to attach on kernels that lack a feature.
7. Be careful with `override()`, `signal()` and `system()`.
8. Remember that hypervisors may block PMCs, and containers may block tracing.

### 10. Choosing a tool

You have collected three screens of numbers and still have to decide what to run next. Start with the question, and let the flowchart point you to a tool family.

Four rules of thumb cover most choices. Rule 1 is to start with counters, then profiling, then tracing. Rule 2 is to use the cheapest tool that can answer the question, and the highest-level tool that can still see the thing you are measuring. Rule 3 is to confirm important conclusions with a second tool. Rule 4 is to keep a library of your own one-liners and of saved "normal" outputs.

### 13. Common mistakes

- If you install tools during the incident, you may never test whether stacks and symbols resolve.
- You may forget that frequency-sampled `perf record` data are samples, not totals, and then trust sample counts across different events.
- If you read flame graphs from binaries without frame pointers or symbols, you may conclude that there is "nothing there".
- Avoid tracing very high-rate events, such as scheduler, `malloc` or per-packet events, system-wide on production.
- Do not run `strace` on a hot production process. `ptrace` slows it by 100x or more, so use `perf trace` or BPF instead.
- You should not believe tool output without cross-checking it. Treating `top` snapshots, five-minute averages or `GPU-Util` as the truth is a common error.
- Clean up after yourself. Probes, trace sessions and `perf.data` files left behind fill the disk and add ongoing overhead.
- If you run tracing in a container, do not conclude that the system is untraceable. Trace from the host instead.
- Read container `top`, `free` or `mpstat` output with care. Those values reflect the host, not the container alone.
- Do not treat uprobes or kprobes as stable APIs in scripts that run across kernel versions, not without testing.

### 14. Interview angles

- "Explain the difference between counters, profiling and tracing, and give overhead characteristics."
- "What is the difference between a tracepoint, a kprobe, a uprobe and USDT?"
- "How would you find why a process is slow when CPU is low?" Cover off-CPU analysis, delay accounting, `offcputime`, `strace -T` and PSI.
- "Walk through producing and reading a CPU flame graph. What do missing stacks mean?"
- "What does the IPC from `perf stat` tell you, and what are its limits in the cloud?"
- "When would you pick Ftrace over perf or BPF?" Ftrace needs no extra dependencies. It offers function_graph output, shows kernel code paths, and suits embedded systems.
- "How does eBPF stay safe in the kernel? What is a map?"
- "BCC versus bpftrace?"
- "How do you profile the host side of a GPU training job and correlate it with the GPU timeline?"
- "What are the risks of tracing in production, and how do you control them?"

### Checkpoint questions (20)

<details>
<summary>1. Contrast the three observability collection mechanisms—Counters, Profiling, and Tracing—and their overhead models.</summary>

Counters, such as `vmstat`, `iostat`, `sar` and `nvidia-smi`, increment in-memory integers in the kernel or the hardware. They are always on, and reading them costs almost nothing. Profiling, such as `perf record -F 99` or `py-spy`, takes timer- or PMC-driven samples at a fixed rate of `49` or `99` Hz. That gives predictable, low overhead. Tracing, such as `perf trace`, Ftrace, BCC or `bpftrace`, runs on every occurrence of an event. Its overhead therefore grows with the event rate.
</details>

<details>
<summary>2. Why do CPU profilers sample at `99 Hz` (or `49 Hz`) instead of `100 Hz`, and why is `strace` dangerous on production workloads?</summary>

Sampling at `99 Hz` avoids lockstep aliasing with the `100 Hz` timers that fire every `10 ms` in the operating system or in applications. `strace` is risky because it uses `ptrace(2)`. That call stops the target process and switches context twice on every single system call. Syscall-heavy workloads can slow by `10x` to `100x` or more.
</details>

<details>
<summary>3. Compare the five primary kernel/user event sources: `tracepoints`, `kprobes`, `uprobes`, `USDT`, and `PMCs`.</summary>

**Tracepoints**, such as `block:block_rq_issue`, are static kernel hooks. There are about `1,000–2,000` of them. They have a best-effort stable API and a low cost, around `~100 ns` per event. **kprobes** and **kretprobes** patch any of `50,000+` kernel functions dynamically, but they offer no API stability across kernel versions. **uprobes** and **uretprobes** instrument user-space functions, such as `libc:malloc` and `libcuda.so`. Every hit traps into the kernel, at around `~1 µs` or more, so they are expensive on hot functions. **USDT** probes are static user-space probes compiled into binaries and libraries. **PMCs** are hardware performance monitoring counter registers. They measure cycles, instructions, cache misses and TLB misses.
</details>

<details>
<summary>4. What is Gregg's event-rate rule of thumb for tracing overhead, and how do you check an event's rate before tracing it?</summary>

For kernel tracepoints and kprobes with in-kernel aggregation, rates below about `~10,000` events per second have negligible overhead. Rates above about `~100,000` events per second add measurable overhead. Examples are `sched:sched_switch`, `malloc`, and per-packet events. Count the rate first. For example, `sudo perf stat -e <event> -a -- sleep 1`, `funccount`, or `bpftrace -e 'k:func { @=count(); } interval:s:1 { exit(); }'`.
</details>

<details>
<summary>5. What does Linux Delay Accounting (`CONFIG_TASK_DELAY_ACCT`) measure, and why do `ip` and `ss` use `netlink` instead of `/proc/net`?</summary>

Delay accounting tracks how long each task spends **waiting** for four resources. Those are CPU run-queue latency, block I/O completion, swap-in paging, and memory reclaim. The `taskstats` netlink interface exposes this data to tools such as `iotop`, `atop` and `getdelays`. `ip` and `ss` use binary `AF_NETLINK` sockets, `NETLINK_ROUTE` and `NETLINK_SOCK_DIAG`. That avoids the CPU cost of formatting and parsing large text tables from `/proc/net/tcp`.
</details>

<details>
<summary>6. What are PMC multiplexing and instruction-pointer skid, and why might `perf stat` fail to report hardware counters in a cloud VM?</summary>

Each CPU core has only `4` to `8` programmable PMC registers. If you request more events at once, `perf` time-multiplexes them and scales the estimates. **Skid** is the lag between the instruction that caused a PMC overflow and the instruction pointer recorded when the interrupt fires. Precise events reduce or remove it. Intel PEBS and AMD IBS provide those precise events, written as `cycles:p`, `:pp` and `:ppp`. Cloud hypervisors often hide guest PMU access, unless the instance is bare metal or a dedicated GPU instance.
</details>

<details>
<summary>7. How does `sar` (`sysstat`) work, and why should it be enabled on every cluster node even when Prometheus is deployed?</summary>

`sadc` runs periodically, from a systemd timer or `/etc/cron.d/sysstat`. It records hundreds of kernel counters into binary daily archives in `/var/log/sysstat/saDD`. `sar` and `sadf -j`, which outputs JSON, read those archives. You can query the history, as in `sar -f /var/log/sysstat/sa17 -s 02:00:00`, or query live, as in `sar -q -r -B -d -n DEV 1 5`. Because `sadc` writes locally with almost no overhead, the history survives even when a node loses its connection to Prometheus.
</details>

<details>
<summary>8. What is the difference between `perf record -F 99` (frequency sampling) and `perf record -c 10000` (period/overflow sampling)?</summary>

`-F 99` adjusts the sampling period so that it captures about `99` samples per CPU each second. `-c 10000` records one sample for every `10,000` occurrences of the event. Without a flag, `perf record` uses frequency sampling, at about `~4,000 Hz`, on hardware and software events. On tracepoints, it uses period `1`, which means every event.
</details>

<details>
<summary>9. Compare the three `perf record --call-graph` stack-walking modes (`fp`, `dwarf`, `lbr`).</summary>

`fp` is the default. It walks the frame-pointer register chain. It is fast and low-overhead, but it produces truncated stacks when binaries were compiled with `-fomit-frame-pointer`. `dwarf` unwinds stacks with DWARF debug tables, which the `-dbgsym` packages provide. It works without frame pointers, but it creates large `perf.data` files and adds more CPU overhead. `lbr` uses Intel Last Branch Record hardware registers, which hold `16` or `32` branches.
</details>

<details>
<summary>10. How do `perf trace`, `perf sched`, and `perf c2c` work?</summary>

`perf trace` traces system calls and tracepoints live, through ring buffers. It does not stop the process the way `strace` does. `perf trace --duration 10 -p PID` shows only the syscalls slower than `10 ms`. `perf sched record`, `perf sched latency` and `timehist` measure per-task wakeup and run-queue delays. `perf c2c`, which stands for cache-to-cache, uses precise memory PMCs to pinpoint cache-line false sharing across CPU cores.
</details>

<details>
<summary>11. On `x86-64` (AMD64 ABI), which registers hold the first six function arguments when creating a raw `perf probe` or Ftrace `kprobe` without debuginfo?</summary>

On `x86-64`, under the AMD64 ABI, the first six integer and pointer arguments arrive in these registers. They are `%di` (`$arg1`), `%si` (`$arg2`), `%dx` (`$arg3`), `%cx` (`$arg4`), `%r8` (`$arg5`) and `%r9` (`$arg6`). The return value is in `$retval`, which maps to `%ax`.
</details>

<details>
<summary>12. How is Ftrace controlled without any user-space binary packages, and how do you isolate concurrent Ftrace users?</summary>

Ftrace is controlled entirely by writing strings to files, and by reading files, in the tracefs filesystem. For example, once tracefs is mounted at `/sys/kernel/tracing`, you control Ftrace with its files. It can also appear at `/sys/kernel/debug/tracing`. To run concurrent, independent Ftrace sessions without clashing over `current_tracer`, create a subdirectory under `/sys/kernel/tracing/instances/<name>`.
</details>

<details>
<summary>13. In Ftrace `tracefs`, what is the difference between `trace` and `trace_pipe`, and what does the Function Profiler (`function_profile_enabled`) provide?</summary>

`trace` is a non-consuming view of the ring buffer, so you can read it again and again. `trace_pipe` is a blocking stream that **consumes** events as you read them. When you run `echo 1 > function_profile_enabled` together with `set_ftrace_filter`, the function profiler records per-CPU call counts, total time, average time and variance for the matched kernel functions. It writes them to `trace_stat/function*`, and the overhead is very low.
</details>

<details>
<summary>14. What do the Ftrace `function_graph` duration symbols (`+`, `!`, `#`, `*`, `@`, `$`) mean, and what does the `hwlat` tracer detect?</summary>

In `function_graph` output, `+` means the duration is over 10 µs. `!` means over 100 µs, `#` over 1 ms, `*` over 10 ms, `@` over 100 ms, and `$` over 1 s. The `hwlat` tracer, for hardware latency, spins in a tight kernel loop with interrupts disabled. It detects CPU time that is stolen outside the OS kernel. Examples are BIOS System Management Interrupts (`SMI`s), BMC firmware polling, and hypervisor steal.
</details>

<details>
<summary>15. What are Ftrace event triggers (`traceoff`, `stacktrace`, `hist`) and synthetic events?</summary>

Event triggers run an action inside the kernel when a tracepoint matches a filter. `traceoff` freezes the ring buffer when an anomaly occurs, as in `traceoff if bytes > 65536`. `stacktrace` records the kernel stack. `hist:key=...` builds a histogram inside the kernel, and you read it from the event's `hist` file. Synthetic events combine two tracepoints, such as `sys_enter` and `sys_exit`. They compute and histogram latencies entirely inside tracefs.
</details>

<details>
<summary>16. How does eBPF guarantee kernel safety and low overhead compared to copying raw events to user space?</summary>

Before an eBPF program attaches, the kernel **verifier** proves three things. The program terminates, so it has no unbounded loops. It never dereferences unchecked pointers. And it stays within its stack and instruction limits. The kernel then **JIT-compiles** the program to native machine code. Counting, stacks and histograms are filtered and aggregated inside **BPF maps** in kernel memory, so only compact summaries cross to user space.
</details>

<details>
<summary>17. Match the core BCC / `libbpf-tools` utilities to their purpose: `execsnoop`, `opensnoop`, `biolatency`, `biosnoop`, `runqlat`, `offcputime`, `tcplife`, and `tcpretrans`.</summary>

`execsnoop` traces short-lived `execve()` processes. `opensnoop` traces `openat()` file opens and `ENOENT` failures. `biolatency` gives a block I/O latency histogram per disk. `biosnoop` logs each block request with its PID and latency. `runqlat` gives a scheduler run-queue latency histogram. `offcputime` gives stack traces weighted by the time spent blocked off-CPU. `tcplife` reports TCP session lifespan and byte counters. `tcpretrans` reports TCP retransmissions with socket state.
</details>

<details>
<summary>18. Write the canonical `bpftrace` program to measure the microsecond latency histogram of `vfs_read()`, and explain why `/@start[tid]/` and `delete(@start[tid])` are required.</summary>

The program is `kprobe:vfs_read { @start[tid] = nsecs; } kretprobe:vfs_read /@start[tid]/ { @us = hist((nsecs - @start[tid]) / 1000); delete(@start[tid]); }`. Keying `@start` by `tid` handles concurrent threads. The `/@start[tid]/` predicate skips return events whose entry happened before `bpftrace` attached, which would otherwise give a bogus `nsecs - 0` delta. `delete(@start[tid])` frees the map entry, so stale timestamps neither leak nor corrupt later calls.
</details>

<details>
<summary>19. When should you use BCC (`libbpf-tools`) versus `bpftrace`?</summary>

Use **BCC** or `libbpf-tools` first when one of its `80+` canned, option-rich tools already answers the question. Examples are `biolatency -D`, `tcplife -T` and `offcputime -p PID`. Use `bpftrace` when you need a quick custom one-liner, or a custom filter or histogram on specific kernel or application probes. A bpftrace program is about `~30` lines of high-level DSL, while a BCC tool is about `~230` lines of C and Python.
</details>

<details>
<summary>20. How do you combine **Nsight Systems** (`nsys`), **Nsight Compute** (`ncu`), and Linux host tracers (`perf`, `offcputime`, `biolatency`) when debugging a slow GPU training job?</summary>

Start with **Nsight Systems**, using `nsys profile -t cuda,nvtx,osrt,cudnn,cublas`. It captures a multi-step timeline, which shows whether the slowdown comes from **GPU idle bubbles** between kernels, from **exposed NCCL collectives**, or from **slow GPU kernels**. If there are GPU idle gaps, use `perf record -F 99 -g`, `offcputime`, and `biolatency` or `nfsslower` on the host. They show whether the CPU is launch-bound in Python or `ioctl`, or blocked in storage or network I/O. If one GPU kernel is slow, drill into that kernel alone with **Nsight Compute** (`ncu`).
</details>
