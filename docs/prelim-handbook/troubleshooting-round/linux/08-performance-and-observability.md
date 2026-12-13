---
id: "tr-linux-08"
title: "Performance and observability"
sidebar_label: "8. Performance and observability"
sidebar_position: 8
description: "How to find the slow resource on a Linux or GPU node: the USE method, the 60-second checklist, load average and PSI, perf, ftrace, bpftrace, GPU health checks, and safe benchmarking with fio, iperf3, stress-ng and sysbench."
---

# Performance and observability

A training job that ran at full speed last week now takes one hour longer. Nobody changed the code. The dashboard shows the GPUs at 100%, but the team is sure something is wrong. Or an inference node answers slowly at lunchtime, and the logs say nothing. In both cases you have a problem that could sit almost anywhere: the data disk, the network card, the CPU, the memory, the driver or the job itself.

This chapter gives you a method for that moment. The first part shows how to think about performance and how to look at a machine in its first minute. The second part shows the tools that see inside Linux, from simple counters to kernel tracing, and the GPU checks you need on an AI node. The third part shows how to measure a machine yourself with fio, iperf3, stress-ng and sysbench, and how to avoid the common ways a benchmark lies.

## 1.23 Performance methodology: USE, workload characterisation, drill-down

### Basics before you start

In simple words, performance work means finding out what limits the speed of a job, and then changing that one thing.

Four ideas come up again and again in this part.

- **Resource.** A resource is a part of the machine that work must use. The CPU, the memory, a disk, a network card, a GPU and a PCIe link are all resources. Each one can be busy, full or broken.
- **Utilisation.** Utilisation is how busy a resource was over a time window. A CPU that was busy for 9 seconds of a 10-second window is 90% utilised.
- **Queue.** A queue is a line of work waiting its turn. When a resource is full, new work waits in a queue. The waiting is called saturation.
- **Error.** An error is a failed operation, such as a disk read that failed, a packet that was dropped, or a GPU memory bit that flipped. Errors are often the quickest clue of all.

Think of a busy bank. The tellers are the resource. Tellers who are always busy show high utilisation. A line out of the door shows saturation. A till that jams and rejects cards shows errors. A good investigation asks these three questions about every teller, not only about the one that looks busiest.

### 1. What "systems performance" covers

A distributed training job runs slower than expected. The reason could sit anywhere along the path the work travels: application, libraries, runtime, kernel, drivers, hardware and network, and for a distributed job every server and service involved. For a training job that path runs from the data store across the network filesystem and CPU data pipeline, through host memory, PCIe and the GPU, then NVLink and NVSwitch, the NIC and fabric, and the collective library. Any hop can be the slow one. If you have no diagram of that path, draw one first, because you cannot analyse what you have not mapped.

Performance work aims at one of three goals: reduce **latency** (user experience, step time, time to first token), raise **throughput** (rate of completed work), or reduce **cost** by removing waste. On GPU clusters idle accelerators dominate cost, so cost reduction usually means raising **goodput**, the useful work per GPU-hour. Hard problems cross team boundaries (network, storage, application), which is why a shared method matters more than any single expert.

#### Two perspectives

- **Resource analysis** (the administrator's view) starts with resources and their metrics (IOPS, throughput, utilisation, saturation, errors). It serves capacity planning and one question: is any resource at its limit?
- **Workload analysis** (the developer's and SRE's view) starts with the work applied and the service's response (request rate, latency, errors). The attributes of the workload (who, what, why, how much) reveal unnecessary or unbalanced work. The fastest request is the one you do not make.

Hard problems benefit from both views.

### 2. Vocabulary and concepts

Pin the words down before you measure. Each term below has one meaning in this chapter.

- **Throughput** is the rate of work done, such as requests, tokens or samples per second. **IOPS** is input and output operations per second.
- **Latency** is the time spent waiting before service starts. **Response time** is waiting plus service.
- **Utilisation** is the fraction of an interval a resource was busy.
- **Saturation** is work that cannot be serviced yet and waits in a queue.
- **Errors** are failed or retried operations. They are cheap to check and often decisive.
- **Bottleneck** is the resource that limits the whole system. Removing one bottleneck reveals the next.

Say each number with its unit and interval. "Tokens per second per GPU, averaged over 60 s" is actionable. "Throughput is high" is not.

Bandwidth is the maximum possible throughput, while throughput is the rate achieved. A device can be 100% busy and still accept more work (an NVMe drive with a deep queue), because busy and full are different. A cache hit ratio is not linear in benefit: going from 98% to 99% matters far more than 10% to 11%, since what counts is how many misses are left.

#### Latency and time scales

Convert everything to time, the one currency every component accepts. You cannot compare 100 network I/Os with 50 disk I/Os, but you can compare 100 ms of network time with 50 ms of disk time. The table scales a 0.3 ns CPU cycle to one second, so that you can feel the size of each delay.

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

AI-relevant orders of magnitude (verify on your platform): HBM access hundreds of ns, an NVLink hop around a microsecond or less, a GPU kernel launch a few microseconds, NCCL small-message latency tens of µs within a node and tens to hundreds across nodes, and a checkpoint write to a parallel filesystem seconds to minutes. Use the table to spot physically implausible results. A "10 µs" disk read is really a cache hit.

#### Other concepts

- **Trade-offs.** You can rarely have good, fast and cheap at once. Many trade-offs pit CPU against memory (cache or recompute). A small filesystem record size suits random I/O, and a large one suits streaming.
- **Tune close to the work.** Eliminating a database query in the application can give 20x, while tuning a storage device gives 20%. For AI, removing a pointless host-device copy or fusing kernels beats tuning TCP buffers. Still observe at the OS level too.
- **Know when to stop.** Stop when you have explained the bulk of the problem. A 3x CPU rise where your cause accounts for 12% of CPU is *not* explained. Stop also when the possible gain is smaller than the cost of the analysis. At GPU-cluster scale one percent of goodput is real money.
- **Copied tunables go stale.** Values from blogs, vendor slides or last year's cluster may be wrong for your hardware, or may work around a bug that is already fixed. Keep each tunable in version control with a comment on why it is set and when to re-check it.
- **Load or architecture?** Too much load looks like a multithreaded app busy on all CPUs with requests queueing. Poor architecture looks like a single-threaded app saturating one core while 63 cores sit idle, or threads contending for one lock. A steady request rate with rising duration points at architecture or resources, while rate and duration both rising point at load.
- **Scalability** is linear at first, then reaches a knee where contention begins, and can decline because of coherence overheads. Memory (when paging starts) and disks degrade fast, while CPU degrades slowly. Services that return errors instead of queueing (a 503) keep response times flat but fail requests.
- **Metrics are not free or perfect.** Collecting them costs CPU (the observer effect), and they can be wrong, stale, or defined differently between versions. Verify surprising numbers with a second source.
- **Caches** are tracked by hit ratio and miss rate and described as cold, warm or hot. A 600 GB flash cache fed at 16 MB/s takes ten hours to warm, so benchmarks must report cache state. On AI jobs that means the page cache, dataset caches, first epoch versus later epochs, and the GPU allocator's cache.
- **Known-knowns, known-unknowns, unknown-unknowns.** You know the CPU is 10% busy. You know you have not looked at interrupt load. You do not know that interrupts can consume whole cores. A resource-by-resource checklist such as USE is built to expose the last kind.

### 3. The problem statement comes first

When someone says the nightly training run is slower than it used to be, ask before you log in. The answers alone often reveal the cause.

1. What makes you think there is a performance problem? Which metric looks wrong?
2. Has the system ever performed well? Is this a regression, or was it never good?
3. What changed recently? Consider software, firmware, driver, kernel, hardware, load, data, configuration and neighbours.
4. Can the problem be expressed as latency or runtime? Examples are step time, tokens per second, time to first token and job duration.
5. Does it affect other users, nodes and jobs, or only this one?
6. What is the environment? Consider hardware, versions, topology, scheduler, container and library versions.

For GPU work add these questions: What are the model and batch size? What is the parallelism strategy? How many nodes and GPUs are in use? What throughput do you expect, and where did that expectation come from? Is the slowdown constant or periodic? Are all ranks slow, or is there one straggler? Does it reproduce on one node? Write the answers down. They become the problem statement you test against, and the record that shows whether your fix worked.

### 4. Anti-methods and good methods

A method fixes the order of the questions, so your favourite tool comes after the evidence, not before.

| Method | Description | Verdict |
|---|---|---|
| **Streetlight** | Use the tools you know or that are easy, wherever the light is good (running `top` because you know it) | Anti-method: finds *an* issue, not *the* issue |
| **Random change** | Change tunables until it improves, and keep what looks better | Anti-method: unexplained, fragile, may encode workarounds, risky at peak |
| **Blame-someone-else** | Hypothesise a component you do not own and hand it over without data | Anti-method: wastes other teams' time; ask for the tool output they ran |
| **Ad hoc checklist** | A list of known checks (for example, `r_await` over 10 ms) | Fast, but point-in-time and limited to known issues; keep it current |
| **Problem statement** | Section 3 | Always first |
| **Scientific method** | Question, hypothesis, prediction, test, analysis. An observational test watches the system. An experimental test changes one thing. "Negative tests" deliberately worsen something to confirm a cause | Core |
| **Diagnosis cycle** | Hypothesis, then instrumentation, then data, then a new hypothesis, quickly | Core; move to data fast so bad theories die early |
| **USE** | For every resource: utilisation, saturation, errors | Finds systemic bottlenecks fast |
| **RED** | For every service: request rate, errors, duration | User-facing health of services |
| **Workload characterisation** | Who, why, what and how the load changes over time | Finds unnecessary or malicious load |
| **Drill-down** | Monitor, identify, analyse; then five whys | Root cause |
| **Latency analysis** | Split an operation's time into components, and descend into the largest | A binary search through the stack |
| **Event tracing** | Inspect individual events (packets, I/O, syscalls) with timestamps | Used when summaries hide outliers |
| **Baseline statistics** | Record what "normal" looks like | Answers "is this normal for this system?" |
| **Static performance tuning** | Check configuration at rest | Finds misconfigurations, such as a 1 GbE link negotiated, a failed RAID member, or debug mode left on |
| **Micro-benchmarking** | Artificial, simple workloads | Establishes component limits (part 1.25 of this chapter) |
| **Performance mantras** | Don't do it; do it, but not again; do it less; do it later; do it when they're not looking; do it concurrently; do it more cheaply | Order of effectiveness for fixes |

An **observational** test watches the system while it runs. An **experimental** test changes one thing and reverts it if nothing changes. A **negative** test deliberately worsens something to confirm a cause.

#### The scientific method in practice

Here is an observational test. Training steps on node 17 are slow, and only that node is affected. You suspect its data loader is starved by a slow local NVMe disk. You predict that `iostat` will show high await, and that GPU `sm` activity will drop in step with it. The prediction fails. Await is normal, and the data loader queue is full, so the GPU is waiting inside NCCL. Return to step 2 with a new hypothesis, such as a slow NIC link. A failed prediction is information, not a wasted trip.

Here is an experimental test. Does disabling NUMA balancing raise throughput? Predict less run-to-run variance and fewer page faults. Run an A/B comparison on identical nodes, with the same data and pinned clocks, and use confidence intervals. If there is no effect, revert the change and write down that you tried it.

#### Elimination is also an answer

A resource with low utilisation, no saturation and no errors removes that resource from the search. Document negative findings as carefully as positive ones, so that other teams do not check the same dead end again.

### 5. The Linux 60-second checklist

![60-second checklist](/img/tr/linux-08/01-60-second-checklist.jpg)

*Figure 1.23.1. The ten first-minute commands, the question each answers and what to look for.*

Run these commands in the first minute of any investigation on a Linux host. Each one answers one question. It is a first look, not the whole investigation.

| # | Command | What to check |
|---|---|---|
| 1 | `uptime` | Load averages 1, 5 and 15 minutes: is the trend up or down? Compare against the logical CPU count. The figure includes uninterruptible tasks |
| 2 | `dmesg -T \| tail` | Kernel errors: OOM kills, hardware errors, GPU Xid and NVRM messages, link flaps, throttling |
| 3 | `vmstat -SM 1` | `r` run queue, `b` blocked, swap `si/so`, `free`, `cs`, and the `us/sy/id/wa/st` CPU split |
| 4 | `mpstat -P ALL 1` | One hot CPU (a single-thread bottleneck or interrupts), `%steal`, `%soft` |
| 5 | `pidstat 1` | Which processes use the CPU, and the user versus system time for each |
| 6 | `iostat -sxz 1` | Disk IOPS, throughput, await, `%util`, queue size |
| 7 | `free -m` | Memory and page cache, and available memory |
| 8 | `sar -n DEV 1` | Interface throughput and packet rates versus line rate |
| 9 | `sar -n TCP,ETCP 1` | TCP connection rates and retransmits |
| 10 | `top` | Overview, and a sanity check of the above |

#### Run the list in order

The table above keeps the original command forms. The order below is the one to use at the terminal. It adds a sample count to each command, so that every command stops by itself and the list cannot run forever.

```bash
uptime                       # 1. load trend against the CPU count
dmesg -T | tail -n 30        # 2. recent kernel errors, OOM kills, Xid lines
vmstat 1 5                   # 3. run queue, blocked tasks, swap, CPU split
mpstat -P ALL 1 5            # 4. each core, to find one hot CPU
pidstat 1 5                  # 5. which processes use the CPU
iostat -xz 1 5               # 6. per-disk await, queue size, %util
free -m                      # 7. memory and page cache
sar -n DEV 1 5               # 8. NIC throughput and packets
top -b -n 1 | head -n 20     # 10. one snapshot of the busiest processes
```

Use `vmstat 1` with `-SM` if you want memory in megabytes, as in the table. The first line of `vmstat` and `iostat` is an average since boot, so ignore it and read the lines after it. Some sysstat builds accept `-s` on `iostat` as a short-form option. If your `iostat` rejects `-s`, drop it. Run `top` interactively only when you need it, and press `q` to quit.

On a GPU node add these read-only checks. Option names vary by driver and DCGM version.

| # | Command | What to check |
|---|---|---|
| 11 | `nvidia-smi` | All GPUs present; driver and CUDA versions; memory; processes; power against the cap; temperature; throttle reasons (`nvidia-smi -q -d PERFORMANCE`) |
| 12 | `nvidia-smi dmon -s pucvmet -d 1` | Per-GPU power, utilisation, clocks, memory, PCIe and NVLink throughput, ECC per second |
| 13 | `nvidia-smi topo -m` and `nvidia-smi nvlink -s` | Topology matrix (NV#, PIX, PXB, PHB, SYS, NODE), NVLink active links |
| 14 | `dcgmi dmon -e ...` (field IDs vary) or `dcgmi diag -r 1` | SM activity and occupancy, tensor-pipe activity, DRAM activity, NVLink and PCIe throughput. A quick health test |
| 15 | `journalctl -k \| grep -iE 'NVRM\|Xid\|nvidia'` | GPU errors (Xid 79 fallen off the bus; 48, 63, 64, 94 and 95 for ECC and retired pages; 74 for NVLink errors) |
| 16 | `ibstat`, `ibv_devinfo`, `rdma link`, `perfquery` or `ethtool -S` | Link state and rate, and error counters (symbol errors, link downs, retransmits) |
| 17 | `cat /proc/pressure/{cpu,memory,io}` | PSI: how long tasks stalled on each resource (section 6) |
| 18 | `numastat`, `lstopo`, `cat /proc/cmdline`, `sysctl -a` diff against baseline | Placement and drift from the known-good state |

`GPU-Util` in `nvidia-smi` only means a kernel was running on at least one SM during the sample. One tiny kernel running continuously still shows 100%. Look at SM activity and occupancy, tensor-core activity and memory bandwidth. Above all, compare **achieved model FLOPs utilisation (MFU)** and tokens per second against what you expected.

### 6. Load average and PSI

![Load average and PSI](/img/tr/linux-08/02-load-psi.jpg)

*Figure 1.23.2. What load average counts, how to read PSI and the commands to check.*

#### Basics before you start

In simple words, load average and PSI are two ways of asking whether work is waiting. Load average is an old, single number. PSI, which stands for pressure stall information, is a newer and more exact measure of how long work waited for a resource.

A small example makes both easier to read. `uptime` prints something like `load average: 3.20, 2.85, 2.10`. Those three numbers are the averages over the last 1, 5 and 15 minutes. On a 4-CPU node, a load of 3.2 means that, on average, about 3 tasks were ready to run or stuck waiting for I/O at any moment.

#### What the load average counts

The load average is an exponentially damped average of the number of tasks that are either runnable (state `R`, waiting for a CPU) or in uninterruptible sleep (state `D`, waiting for the kernel, usually for disk or a network filesystem). Linux counts `D` tasks in the load, which is why a node can show a high load while its CPUs are idle.

Read the number against the CPU count. You can find the count with `nproc`. A load per CPU that stays above about 1 means that, on average, work is queueing for CPU or I/O. A load that falls steadily after a spike means the spike is over. A load that climbs while `%idle` stays high points at tasks stuck in `D` state, so look at `vmstat` `b` and `wa`, and at `iostat`. The raw values are in `/proc/loadavg`. The fourth field, such as `4/812`, shows the runnable tasks over the total tasks.

#### Pressure stall information (PSI)

PSI reports how much time tasks spent stalled because a resource was not available. It is exposed in three files, one each for CPU, memory and I/O.

```bash
cat /proc/pressure/cpu
# some avg10=4.12 avg60=2.90 avg300=1.80 total=8123456
cat /proc/pressure/io
# some avg10=35.40 avg60=20.11 avg300=9.77 total=991234567
# full avg10=30.02 avg60=17.85 avg300=8.20 total=870123456
```

Each line uses the same format. The `some` line counts the share of time in which at least one task was stalled. The `full` line counts the share of time in which every non-idle task was stalled, which means that nothing useful ran. The `avg10`, `avg60` and `avg300` numbers are percentages over 10, 60 and 300 seconds. The `total` number is the cumulative stall time in microseconds since boot. Many kernels report only the `some` line for the CPU, so the `full` figure is not meaningful there.

Use the `total` value to find a rate. Read it twice, a known number of seconds apart, and subtract. The difference divided by the interval, and then divided by a million, gives the stall fraction. Per-cgroup PSI is also available. In a container's cgroup directory, `cpu.pressure`, `memory.pressure` and `io.pressure` show the same figures for that group alone.

PSI answers the question that load average cannot. Memory `full` pressure above zero means that all tasks stopped for memory at some point. I/O `some` pressure of 35% means that a task was waiting for I/O for about a third of the window. The number points at the resource, and the next command finds the process.

### 7. The USE method

![USE method](/img/tr/linux-08/03-use-method.jpg)

*Figure 1.23.3. Utilization, saturation and errors for CPU, memory, disk and network.*

The core rule is to check utilisation, saturation and errors for every resource. Resources are physical components and some software ones. Build the full list of questions first, then find a tool for each. A question you cannot answer is a known unknown, and writing it down is part of the work.

Check in this order: errors first (cheap and objective), saturation second (any amount matters), and utilisation third (it needs interpretation). Express each metric so that a colleague can compare it. Give utilisation as a percentage over an interval ("one CPU at 90%"), saturation as a queue length or wait time ("run queue of 4"), and errors as counts.

Three traps catch people. The first is interval length. Five-minute averages can show 40% while every second saturates, so look at 1-second data. The second is the 60% line. Above about 60% utilisation, queueing delays become frequent for non-preemptible resources such as disks, NICs and links. CPUs can preempt work and degrade more gracefully. The third is the first finding. The first problem you find is not always the real one. Fix it, measure again, and iterate.

Include software resources: mutex locks, thread pools, file descriptors, process counts, connection pools, and resource controls such as cgroup limits. For a memory cgroup, utilisation is usage against the cap, and saturation is an allocation failure or swapping caused by the limit, even when the host itself is fine. CPU quota throttling is saturation.

#### USE per resource

The table below is the working list. Fill in every row for your platform. The commands are starting points. Each blank is a known unknown to close over time. A table with three honest blanks teaches you more than a table filled with guesses.

| Resource | Utilisation | Saturation | Errors |
|---|---|---|---|
| CPU (per logical CPU) | `mpstat -P ALL 1` (`%usr` plus `%sys`) | Run queue (`vmstat r`), `runqlat`, PSI `cpu some`, cgroup throttling in `cpu.stat` | Machine-check events (`rasdaemon`, `mcelog`), EDAC, thermal throttling in `dmesg` |
| Host memory (capacity) | `free -m`, `MemAvailable` | Swapping (`vmstat si/so`), reclaim (`sar -B`), PSI `memory`, OOM events | `dmesg` OOM lines, EDAC ECC corrected and uncorrected counts, failed allocations |
| NUMA and memory bandwidth | PMU counters (`perf stat`), `numastat` | High cycles per instruction, remote-node access ratio | Hardware errors through EDAC |
| Swap | Swap used (`free -m`, `swapon --show`) | `vmstat si/so` above zero for a sustained time | Swap device I/O errors in `dmesg` |
| Storage capacity | `df -h`, inode use `df -i` | Write stalls, a growing `iostat` queue, PSI `io` | Filesystem errors, `smartctl`, `nvme smart-log` media errors |
| Local NVMe devices | Throughput against the drive's spec (`iostat -x`, `%util` is weak for NVMe) | `aqu-sz`, `await`, PSI `io`, `biolatency` | `nvme smart-log` integrity errors, `dmesg` I/O errors |
| Network interface (Ethernet or InfiniBand) | `sar -n DEV`, `ethtool -S`, `ibstat` rate against line rate | Drops and overruns, retransmits (`nstat`, `ss -ti`), pause frames | CRC and symbol errors, link flaps, `port_rcv_errors`, `perfquery` |
| PCIe (GPU, NIC, NVMe) | `nvidia-smi dmon` PCIe throughput against link capability; `lspci -vv` link speed and width | Indirect: copy stalls | AER errors in `dmesg`, Xid 79, replay counters |
| GPU compute (SMs, tensor cores) | DCGM SM activity and occupancy, tensor activity | Work queued behind other streams or processes; MPS or time-slice contention | Xid errors; thermal and power throttling reasons |
| GPU memory (HBM) capacity | `nvidia-smi` memory used against total; allocator statistics | Allocation failures and OOM; unified-memory page migration traffic | Single and double-bit ECC errors, retired pages, row-remapping failures |
| GPU memory bandwidth | DCGM DRAM activity | Indirect | ECC |
| NVLink and NVSwitch | `nvidia-smi nvlink -s`, DCGM NVLink bandwidth against peak | Stalls visible in profiler timelines | NVLink CRC and replay errors, Xid 74, fabric manager health |
| Power and thermal | `nvidia-smi` power draw against limit, `ipmitool sdr`, `turbostat` | Clock throttling from the power cap or thermal reasons | Thermal and power faults in the BMC event log |
| Software: file descriptors | `ls /proc/PID/fd \| wc -l` against `ulimit -n` | Waits on allocation | `EMFILE` and `ENFILE` errors |
| Software: pinned memory (`memlock`) | Locked pages against `ulimit -l` | Allocation stalls | Failed pinning (`cudaHostAlloc` errors) |
| Software: threads and PIDs | `pids.current` against `pids.max` | Fork waits | "Resource temporarily unavailable", "cannot fork" |
| Software: communication (NCCL) | NCCL logs with `NCCL_DEBUG=INFO`; `nccl-tests` bus bandwidth against expected | Stragglers, where one rank is late to a collective | NCCL errors and timeouts, watchdog messages |
| Containers (cgroup limits) | `cpu.stat`, `memory.current` against `memory.max`, `io.stat` | CPU throttling, `memory.events` high and max counts, PSI per cgroup | OOM kills (`memory.events` `oom_kill`), pids max |

The interconnects are easy to forget, and you should check them anyway. The CPU, memory and I/O buses are usually over-provisioned, which is exactly why nobody suspects them. On GPU servers, though, two things can become the real bottleneck. One is PCIe topology. A NIC and a GPU on different root complexes, or sharing an oversubscribed switch uplink, can limit throughput. The other is host memory bandwidth for data loading. `nvidia-smi topo -m` and a link-speed check are the cheapest static audit, and they take about a minute.

#### RED for services

Apply RED to every service, including inference endpoints, schedulers, registries and feature stores. RED stands for **R**equest rate, **E**rrors and **D**uration. Use percentiles for duration, because an average hides the users who waited longest. USE describes machine health and RED describes user health.

The request rate shows whether a slowdown comes with more load or with the same load. More load points at a load problem. The same load points at architecture or resources. For LLM serving, duration splits into queue time, time to first token (TTFT), time per output token (TPOT) and total time, and each part points at a different fix. Track tokens per second, batch size, KV-cache utilisation, and the number of preemptions and evictions too.

### 8. Workload characterisation

Before you study how fast anything runs, look at what is being asked of it. Characterise the input with four questions.

- **Who** is causing the load: which user, job, tenant, client IP or process?
- **Why** is it issued: which code path, stack trace, API or dataset?
- **What** are its characteristics: IOPS, bytes, read and write mix, request size, sequence lengths, batch size, collective types and sizes, and the *variance*, not just the averages?
- **How** does it change over time: a daily pattern, a ramp, bursts, or per-epoch changes?

An unexpected client can be an attack, a mis-deployed cron job or a runaway retry loop. The best wins come from eliminating unnecessary work. If you cannot eliminate it, throttle it with cgroup CPU and I/O limits, such as a backup that compresses during peak training.

For a training run, characterise the step anatomy. Measure data loading time, host-to-device copies, forward pass, backward pass, optimizer step, all-reduce volume and count per step, and checkpoint cadence and size. For inference, study the request mix: the prompt and output length distributions, concurrency and arrival pattern. For storage, study the access pattern: many small files or large shards, sequential or random.

### 9. Drill-down and latency analysis

#### Three-stage drill-down

1. **Monitoring** runs all the time across the cluster. Prometheus, Grafana and the DCGM exporter tell you that something is wrong and when it started. They also let you correlate the start with changes such as deploys and driver updates.
2. **Identification** looks at a suspect node or job. The 60-second checklist and the USE method find which resource is involved.
3. **Analysis** uses profilers and tracers, such as `perf`, flame graphs, bpftrace, Nsight Systems, Nsight Compute, the PyTorch profiler and NCCL traces, to find the code path, device or interaction responsible.

#### Five whys

Ask "why" repeatedly, answer each time from evidence, and stop at something you can act on. Take a training job whose throughput dropped by 20%. Step time grew, so the all-reduce lengthened. One rank started it late because its data loader stalls now and then. The host page cache was being evicted, so the dataset was re-read from the network filesystem every epoch. A neighbour process pins a large amount of memory, so the cache no longer fits. The action is to fix the memory budget or the cgroup limits, and to add a cache-hit-ratio alert. The root cause was three layers away from the symptom.

#### Latency analysis: halve the problem

Break an operation's time into components, and descend into the largest one. Make each step a measurement, not a guess. Suppose an LLM request has a high p99 time to first token. Is the time spent on the GPU, or before it? It is before. Is it in the queue, or in tokenization? It is in the queue. Is the queue long because arrivals exceed capacity, or because batches are held? The batch scheduler waits for a fill timeout, so you adjust the policy. The same method works on a training step: data, host-to-device copies, compute, communication, optimizer and checkpoint. Time each part with a profiler, and descend into the largest.

#### Event tracing

Summaries hide outliers, and outliers are what users feel. Use `tcpdump -ttt` for packets, `biosnoop` for block I/O, `strace -T` or `perf trace` for system calls, and the Nsight Systems timeline for GPU kernels and copies. A latency outlier can be caused by an earlier event, a case called head-of-line blocking. Only the event sequence reveals that. Tracing costs overhead, so use short windows in production.

#### Baselines and static tuning

On a healthy node, collect the 60-second checklist output, `sysctl -a`, `lscpu`, `lspci -vv` link states, `nvidia-smi -q`, firmware versions, and benchmark results such as `nccl-tests`, `dcgmi diag` and a small reference training step. Store them with the image version. After an incident or a change, diff the node against that baseline.

Static performance tuning audits the configuration at rest. It asks whether each component is right for the workload, whether it is configured for it, whether it was autoconfigured wrongly, or whether it has degraded. Typical findings include a 400 Gb NIC negotiated at 100 Gb or running at PCIe x8, a failed RAID member, a GPU with a downgraded PCIe link (check `LnkSta` in `lspci -vv`), stale kernel or firmware, drifted transparent huge page or governor settings, a small `ulimit -l`, a cgroup driver mismatch, debug logging left on (`NCCL_DEBUG=INFO`, `CUDA_LAUNCH_BLOCKING=1`), and a nearly full filesystem. Across a fleet this is the cheapest, highest-yield check, because configuration drift is the most common reason that "identical" nodes behave differently.

#### Performance mantras

In order of effectiveness, the mantras are these. Don't do it: remove a redundant copy or a debug sync. Do it, but don't do it again: cache tokenized data, compiled kernels and the KV prefix cache. Do it less: reduce polling, checkpoint frequency and logging. Do it later: use async checkpointing and write-back. Do it when they're not looking: schedule off-peak maintenance. Do it concurrently: overlap communication and compute. Do it more cheaply: use faster hardware, lower precision or a better algorithm.

### 10. Putting a method into practice

Start with the problem statement, then set a baseline. Run the 60-second checklist and a USE sweep. If a resource is implicated, drill down on it. Otherwise analyse the workload and the latency, and audit the static configuration. Form a hypothesis, change one thing, predict the result, verify against the baseline, quantify the gain and document the work. Finally, add monitoring and alerts, and update the checklist or runbook. Always write down what you observed (commands and timestamps), the hypothesis, the test, the result and the decision. That habit is how a team stops solving the same problem twice.

### 11. Common mistakes

- Starting with a favourite tool instead of a method.
- Changing tunables without a hypothesis or a baseline, changing several things at once, or not reverting failed experiments.
- Trusting a single number, such as `GPU-Util`, the load average or a five-minute CPU average. Report averages together with percentiles and distributions.
- Optimising a component that is not on the critical path, such as asynchronous work.
- Benchmarking the load generator, a warm cache, or a single run.
- Forgetting resource controls, such as cgroup throttling and memlock limits, in the USE sweep.
- Ignoring errors and small counters, such as corrected ECC events, link retrains and PCIe replays, which can grow into an outage.
- Skipping baselines, or fixing the first problem found and stopping before checking whether the fix explains the bulk of the symptom.

### 12. Interview angles

- "A training job is 30% slower than last week. What do you do in the first 15 minutes?" Answer with the problem statement and what changed, then a diff against the baseline, then the 60-second checklist and the USE sweep, then a check for stragglers, and then drill-down.
- "GPU-Util shows 100% but throughput is low. Why?" Explain what utilisation means on a GPU, then cover small kernels, communication, MFU and SM activity.
- "Explain USE and RED. When do you use each?"
- "What is the difference between a load problem and an architecture problem? How do you tell?"
- "Explain Little's law and apply it to LLM serving capacity."
- "Why not run a serving cluster at 95% utilisation?" Answer with queueing and tail latency.
- "How would you prove that a kernel parameter change helped?" Answer with A/B tests, repeats, variance and confidence.
- "Scaling from 8 to 64 GPUs gives only 3x. What are your hypotheses and tests?" Answer with Amdahl and USL, topology, message sizes, stragglers and the data pipeline.
- "Describe a performance investigation you led. What was your method, and how did you know when to stop?"

### How it fails

In simple words, these are the performance mistakes that cost the most time, with the cause and the fix for each.

1. **The team tunes the first thing it sees.** Someone spots a high CPU number and changes a setting, but the CPU was not the limit. The cause is a streetlight method. Fix it by writing the problem statement first, then running the 60-second checklist, and only then tuning.
2. **Load average looks high, but the CPUs are idle.** Tasks in `D` state count in the load. The cause is I/O or a hung network mount. Check `vmstat` `b` and `wa`, `iostat -xz 1`, and `/proc/pressure/io`. Fix the storage path.
3. **A five-minute average looks calm, while the users complain.** The saturation lasted only seconds. The cause is the averaging window. Fix it by looking at 1-second data with `vmstat 1`, `iostat -xz 1` and `sar 1`, and by reading PSI.
4. **`GPU-Util` says 100%, but the job is slow.** One small kernel keeps the metric busy. The cause is that the metric only measures whether any kernel ran. Fix it by checking SM occupancy, tensor activity, MFU and tokens per second.
5. **A "fix" makes one run faster, and the next run is slower.** The cause is noise, a warm cache, a thermal state or a neighbour. Fix it by repeating the run, reporting the median and the spread, and changing one thing at a time.
6. **Two identical nodes behave differently.** The cause is configuration drift, such as a changed governor, a different firmware, a downtrained PCIe link or a debug flag. Fix it by diffing the node against the baseline, with `sysctl -a`, `lspci -vv` and `nvidia-smi -q`.
7. **A node's throughput drops after a reboot.** The cause is often a changed boot parameter, a turned-off persistence mode or a missing service. Fix it by comparing `/proc/cmdline` and the service list with the baseline.
8. **A cgroup limit hides the problem from the host.** The host looks idle, but the container is throttled. The cause is `cpu.max` or `memory.max`. Fix it by reading `cpu.stat` (`nr_throttled`) and `memory.events` inside the container's cgroup.
9. **Errors are ignored because the numbers look small.** The cause is a counter that grows slowly, such as corrected ECC or link retrains. Fix it by alerting on the rate of change of every error counter, not on the value alone.
10. **The first fix is declared the final fix.** The cause is that nobody checked whether the change explains most of the symptom. Fix it by re-measuring against the problem statement, and by keeping the old measurement for comparison.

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

### Basics before you start

In simple words, an observability tool shows you what a machine is doing. Linux has dozens of them. Each one sees a different slice, and each one costs a different amount.

Five words come up in this part.

- **Counter.** A counter is a number the kernel keeps and adds to, such as the number of disk reads since boot. Read it twice, subtract, and divide by the time between the reads, and you have a rate.
- **Profile (sampling).** A profile takes a snapshot of what the CPU is doing at a fixed rate, such as 99 times per second, and counts the snapshots. It is cheap, and it shows the big picture.
- **Trace.** A trace records every single event with a timestamp, such as every system call. It is complete, but it can slow a busy system down.
- **Probe.** A probe is a hook that makes code run when something happens. A tracepoint is a hook the kernel developers placed on purpose. A kprobe is a hook on almost any kernel function. A uprobe is a hook on a function in a user program.
- **eBPF.** Extended BPF is a small program that runs inside the kernel when an event fires. The kernel checks the program before it runs, so a bad program cannot crash the machine.

A tiny example shows the difference between a counter and a sample. `sudo perf stat -a -- sleep 5` counts the events of every CPU for five seconds. `sudo perf record -F 99 -a -g -- sleep 30` takes 99 snapshots of every CPU per second, with the call stacks, for 30 seconds.

### 1. Tool coverage: what can each tool see?

Picture the machine the way the tools see it. At the top are applications, then system libraries, then the system-call interface. Below that are the kernel subsystems: the virtual filesystem and filesystems, the scheduler, the memory manager, the TCP/IP stack and the block layer. At the bottom are the drivers and devices. Most tools focus on one resource. A few multi-tools reach every layer: `perf`, Ftrace, BCC and bpftrace.

Think of them as three lenses. `perf` samples and counts, using hardware events and stacks. Ftrace reads the kernel's own call flow through tracefs. BPF loads small programs that run whenever an event fires. Each lens sees something the others miss, and each costs something different.

#### Static performance tools

Static performance tools examine configuration at rest: `lscpu`, `lspci -vv`, `lsblk`, `dmidecode`, `ip`, `ethtool`, `mount`, `sysctl` and `nvidia-smi -q`. They catch a wrong link speed, a degraded PCIe width, a disabled cache or a mismatched MTU.

#### Crisis tools

Crisis tools are what you need when the system is already in trouble. That is the worst time to find them missing, because a node with a full disk or a broken network may not be able to install anything. Bake the tools into the node image, or keep a privileged debug image that you can run on the node and that shares its namespaces. These are the recommended packages, with Debian and Ubuntu names.

| Package | Provides |
|---|---|
| `procps` | `ps`, `top`, `vmstat`, `uptime`, `free` |
| `util-linux` | `dmesg`, `lsblk`, `lscpu`, `lsns`, `nsenter` |
| `sysstat` | `iostat`, `mpstat`, `pidstat`, `sar` |
| `iproute2` | `ip`, `ss`, `nstat`, `tc` |
| `numactl` | `numactl`, `numastat` |
| `linux-tools-common`, `linux-tools-$(uname -r)` | `perf`, `turbostat` (kernel-matched) |
| `bpfcc-tools` (aka `bcc-tools`) | `opensnoop`, `execsnoop`, `runqlat`, `biolatency`, `biosnoop`, `tcplife`, `tcpretrans`, `profile`, `funccount`, `trace`, `argdist`, `stackcount`, and more |
| `bpftrace` | `bpftrace` plus tool scripts |
| `trace-cmd`, `kernelshark` | Ftrace front end and GUI |
| `ethtool`, `nicstat`, `iperf3`, `tcpdump` | NIC counters, throughput and packets |
| `rasdaemon`, `ipmitool`, `smartmontools`, `nvme-cli`, `pciutils` | Hardware state, errors and sensors |
| `rdma-core`, `infiniband-diags`, `perftest` | RDMA and InfiniBand state, counters and micro-benchmarks |
| NVIDIA: `nvidia-smi`, DCGM (`dcgmi`), Nsight Systems (`nsys`), Nsight Compute (`ncu`) | GPU state, health and profiling |

Packages are not enough on their own. Tracing tools also need kernel options: `CONFIG_FTRACE`, `CONFIG_BPF`, `CONFIG_BPF_SYSCALL`, `CONFIG_BPF_EVENTS`, `CONFIG_KPROBES`, `CONFIG_UPROBES` and `CONFIG_PERF_EVENTS`. Modern CO-RE tools need BTF, which is `CONFIG_DEBUG_INFO_BTF`. Delay statistics need `CONFIG_SCHEDSTATS`, `CONFIG_PSI` and `CONFIG_TASK_DELAY_ACCT`. Profilers need stack-walking support, which comes from frame pointers (modern distributions are re-enabling them) or from DWARF or ORC data with debug symbols. Python needs perf trampoline support or a Python-aware profiler. Validate each tool on a healthy node, and keep a saved example of its normal output.

### 2. Tool types

Two questions sort the tools. Does the tool look at the whole system or at one process? Does it count things, or does it react to events?

| | System-wide | Per-process |
|---|---|---|
| **Counters** | `vmstat`, `mpstat`, `iostat`, `nstat`, `sar`, `ethtool -S`, `nvidia-smi dmon` | `ps`, `top`, `pmap`, `pidstat`, `/proc/PID/*` |
| **Events: profiling (sampling)** | `perf record`, BCC `profile`, `perf top` | `py-spy`, language profilers (JFR, Go pprof, Python cProfile) |
| **Events: tracing (every event)** | `perf trace`, Ftrace, BCC, bpftrace, `tcpdump`, `biosnoop`, `execsnoop` | `strace`, `ltrace`, `gdb` (stops the process) |

#### Fixed counters

The kernel keeps integer counters that only go up. These include packets, I/Os, interrupts, context switches and page faults. They work like an odometer: you learn the speed by reading it twice. A common design pairs a count with a cumulative time, so reading both twice, one second apart, gives a rate and an average latency. Counters are effectively free because they are always on. `vmstat 1` prints deltas, but its first line is a summary since boot, so ignore that line.

#### Profiling by sampling

Profiling samples the system state at a fixed rate, like a camera that takes one photograph per interval. An example is the stack on every CPU at 99 Hz for 30 seconds. The rate is 99 rather than 100 because 99 avoids falling in step with periodic activity. Overhead follows directly from the sampling rate, so timer-based profiling is generally safe in production. The result is a coarse picture of where time goes.

#### Tracing every event

Tracing records every occurrence of an event, or runs code on each one. Overhead grows with the event rate, and tracing can distort timing. Prefer system-wide tracers with filters, such as `perf` and BPF, over per-process stoppers such as `gdb` and `strace`. Those stoppers can slow the target by 100x or more, because `ptrace` stops the process at each event.

#### Monitoring

Monitoring records metrics continuously. `sar` does this for a single host. Prometheus with exporters (node_exporter, the DCGM exporter and cAdvisor) and Grafana do it for a fleet. Most monitoring shows the same kernel counters as the command-line tools. Learning `vmstat`, `iostat` and `sar` therefore also explains the dashboards.

### 3. ss, netstat and lsof: the network and file views

#### Basics before you start

In simple words, a socket is one end of a network connection, and a file descriptor is the number a process uses to refer to an open file or socket. `ss` lists sockets. `lsof` lists open files and sockets, and says which process holds each one. Both answer a common question: who is using this port, or this file, right now?

#### ss: sockets and TCP internals

`ss` reads socket data through netlink, which is a fast kernel interface. It replaces the older `netstat`, which reads text files under `/proc/net`. `netstat` still works on many systems, but it is slower on busy hosts, and minimal images may not include it.

```bash
ss -s                          # socket summary: established, time-wait and orphan counts
ss -tanp state established     # established TCP sockets, with the owning process
ss -ltnp                       # listening TCP sockets and the process behind each one
ss -tin                        # TCP internals per socket: rtt, cwnd, retransmits
ss -ti dst 10.0.0.12           # the same, for one peer
netstat -s | grep -i retrans   # legacy: retransmit counters from net-tools
nstat -az TcpRetransSegs TcpExtListenOverflows   # kernel counters, absolute values
```

Read `ss -s` first. A long list of `timewait` sockets is normal after many short connections. A growing count of `orphan` or `synrecv` sockets is not. `ss -ti` shows the round-trip time and the congestion window for each connection. A small window together with rising retransmits points at loss on the path. A listen overflow counter that grows means that the accept queue of a server is full, so the server is too slow to accept new connections.

#### lsof: what has this file or port open?

```bash
lsof -p 4242 | head              # every open file, socket and library of one process
lsof -i :8000                    # which process holds port 8000
lsof -nP -iTCP -sTCP:LISTEN      # listening TCP ports, with numeric addresses and ports
lsof +L1                         # files that were deleted but are still open (disk space still held)
lsof +D /scratch/data            # open files under a directory (slow on large trees)
ls -l /proc/4242/fd | wc -l      # quick count of open file descriptors
```

The `-n` and `-P` flags stop `lsof` from doing slow DNS and service-name lookups. Use `+D` with care, because it walks the whole directory tree. A disk that is full while `du` shows free space usually means a deleted file is still open, and `lsof +L1` finds it.

### 4. sar: system activity reporter

A job failed at 02:40 last night, and every counter looks healthy now. `sar`, from the `sysstat` package, keeps history. The collector `sadc` runs from cron or a systemd timer. It archives system-wide statistics: CPU, memory, paging, swap, I/O, block devices, network interfaces, TCP, UDP and ICMP errors, interrupts, softirqs, context switches, load, run queue, sensors and filesystems. `sar` and `sadf` read the archive back. The archive can solve a problem by itself on a host that has no monitoring.

```bash
# enable collection (Ubuntu): set ENABLED="true" in /etc/default/sysstat; collects every 5 min via /etc/cron.d/sysstat
sudo systemctl enable --now sysstat
sar                              # today's CPU history (archive in /var/log/sysstat/saDD)
sar -u -n TCP,ETCP               # CPU, TCP rates, TCP errors/retransmits from the archive
sar -q -r -B -b -d -p -n DEV 1 5 # LIVE: run queue/load, memory, paging, I/O, disks, NICs; 5 samples at 1 s
sar -f /var/log/sysstat/sa17 -s 02:00:00 -e 03:00:00     # a past window
sadf -j -- -n TCP | jq .         # JSON;  sadf -d (CSV/DB);  sadf -g (SVG graphs)
```

Collect at 1 to 5 minute intervals for history, and use live mode (`sar 1`) for per-second behaviour, because five-minute averages hide bursts. The archive is written locally, so the history survives even when the node loses its link to the monitoring system.

### 5. perf

![perf](/img/tr/linux-08/04-perf.jpg)

*Figure 1.24.1. perf subcommands, counting versus sampling, IPC and the flame graph flow.*

#### Basics before you start

In simple words, `perf` is the standard Linux profiler and counter tool. It asks the CPU's hardware counters and the kernel's event system what happened. It can say which code uses the CPU, whether the CPU is waiting for memory, and why threads leave the CPU.

Here is a first try that is safe on any node. `sudo perf top` shows a live list of the functions that use the most CPU, the same way `top` shows processes.

#### What perf is

`perf` is the official Linux profiler. It is a multi-tool in the kernel source tree (`tools/perf`) that front-ends the kernel's `perf_events` subsystem. It began with hardware counting and sampling, and then grew to trace tracepoints, kprobes, uprobes and USDT probes. It also has subcommands for the scheduler, locks, memory and cache-line analysis. It is especially good at CPU profiling with sampled stack traces, at measuring the microarchitecture with performance counters, and at scheduler tracing. It answers these questions: which code paths use the CPU, are CPUs stalled on memory, why do threads leave the CPU, and what does the disk I/O pattern look like?

Install `linux-tools-$(uname -r)` on Ubuntu, or `perf` on RHEL. It must closely match the running kernel. Unprivileged use is governed by `kernel.perf_event_paranoid`. A value of 2 or higher blocks most access for non-root users, and `-1` allows everything. The `CAP_PERFMON` and `CAP_SYS_ADMIN` capabilities also matter. Containers need those capabilities and an unconfined seccomp profile, which the security chapter of this round covers.

#### Subcommands

| Command | Purpose |
|---|---|
| `perf list` | List events (hardware, software, cache, PMU, tracepoint, probe, SDT) |
| `perf stat` | Count events for a command, PID or system; shows IPC |
| `perf record` | Sample or trace events to `perf.data` |
| `perf report` | Summarise `perf.data` (TUI, or `--stdio` for text) |
| `perf script` | Print raw samples; feed flame graph generators |
| `perf top` | Live profile |
| `perf trace` | Live syscall and event tracing (a low-overhead `strace` replacement, system-wide) |
| `perf probe` | Create kprobes, uprobes and USDT-based dynamic events |
| `perf sched` | Scheduler latency and timeline analysis (`record`, `latency`, `map`, `timehist`) |
| `perf mem`, `perf c2c` | Memory access profiling; cache-line contention and false sharing |
| `perf lock`, `perf kmem`, `perf diff`, `perf annotate`, `perf bench` and others | Locks, slab allocator, differential profiles, annotated disassembly, micro-benchmarks |

#### Events

Hardware events are based on performance monitoring counters (PMCs). Examples are `cycles`, `instructions`, `branch-misses`, `cache-misses` and `bus-cycles`. Cache variants include `L1-dcache-load-misses` and `LLC-loads`. Software events include `cpu-clock`, `task-clock`, `page-faults`, `context-switches` and `cpu-migrations`. There are also hundreds of vendor PMU events and raw events, written `rNNN` or `cpu/event=0x3c,umask=0x0/`. Tracepoints include `sched:sched_switch`, `block:block_rq_issue` and `syscalls:sys_enter_*`. SDT (USDT) probes are also available. Named hardware events can be wrong or missing on new processors, so if a PMC result looks suspicious, try the raw code.

#### Frequency versus period sampling

On PMC and software events, `perf record` defaults to frequency sampling at about 4,000 Hz per CPU. It does not capture every event. The counts in `perf.data` are therefore samples, not totals. A 30-second run at that rate gives roughly 120,000 samples per CPU. At `-F 99` it gives about 2,970. Tracepoints default to a period of 1, which means every event. Choose `-F 99` for a frequency, `-c N` for one sample per N events, or `-c 1` for everything, used with care, especially for context switches. `perf stat` always counts all events. Check for lost events with `perf report -D | tail`. The kernel settings `kernel.perf_event_max_sample_rate` and `kernel.perf_cpu_time_max_percent` also throttle sampling.

#### perf stat: counting

Run `perf stat` first, to check an event's rate before you trace or record it. Counting is cheap. It gives an overhead estimate and the instructions per cycle (IPC). An IPC below about 0.5 suggests memory stalls. An IPC above about 1.5 to 2 means the CPU is executing efficiently.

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

#### perf record, report and script: profiling and tracing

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

With no `-e`, `record` picks the best CPU-profiling event it can find, in the order `cycles:ppp`, `:pp`, `:p` and `cycles`. If PMCs are unavailable, which is common in virtual machines, it falls back to the software event `cpu-clock`.

Stack walking uses frame pointers by default (`--call-graph fp`). Binaries built with `-fomit-frame-pointer` therefore show broken or missing stacks. Fix this in one of three ways. Use a build that keeps frame pointers (Ubuntu 24.04 and Fedora enable them by default), recompile with `-fno-omit-frame-pointer`, or use `--call-graph dwarf` (which needs the `-dbgsym` packages) or LBR. Python profiles show interpreter frames, not Python functions, unless you use the Python 3.12 perf trampoline (`python -X perf`), `py-spy`, or perf map files. In reports, `children` shows cumulative time including callees, and `self` shows only the function itself.

#### Flame graphs

A flame graph turns thousands of stack samples into one picture. Each box is a function. Its width is proportional to the samples spent in it and its callees, and the y-axis is the stack depth. Look for wide plateaus.

```bash
sudo perf record -F 99 -a -g -- sleep 30
sudo perf script > out.perf
git clone https://github.com/brendangregg/FlameGraph
./FlameGraph/stackcollapse-perf.pl out.perf | ./FlameGraph/flamegraph.pl > cpu.svg        # open in a browser (clickable, searchable)
# newer perf (5.8+):  sudo perf script report flamegraph
```

There are three useful variants. Off-CPU flame graphs weight stacks by the time spent blocked, using data from `offcputime` or scheduler tracepoints, and they show why threads wait. Memory flame graphs cover malloc and page-fault stacks. Differential flame graphs compare a before run with an after run. Time in spin locks, `memcpy`, allocation, page faults, compression or slow legacy kernel paths becomes obvious in these pictures.

#### perf trace: lightweight tracing

`perf trace` prints events live, and it does not write a `perf.data` file. By default it traces system calls across the whole system, with far less overhead than `strace`.

```bash
sudo perf trace -p PID                                      # syscalls of a process, low overhead
sudo perf trace -e 'syscalls:sys_enter_openat' --filter 'filename ~ "*.safetensors"' -a    # filtered, system-wide
sudo perf trace -e block:block_rq_issue,block:block_rq_complete --no-syscalls
sudo perf trace --duration 10 -a                            # syscalls slower than 10 ms
```

The next command shows OOM kill victims as they happen.

```bash
bpftrace -e 'tracepoint:oom:mark_victim { printf("OOM victim %s pid %d\n", args->comm, args->pid); }'   # OOM kill victims as they happen
```



`perf` gains features with every kernel release, so check the release notes before you assume that a feature exists.

### 6. strace and ltrace: tracing one process

#### Basics before you start

In simple words, `strace` shows every system call a process makes, such as opening a file or reading from a socket. `ltrace` shows calls to shared library functions, such as `malloc`. Both are good for a single stuck or strange process, and both are slow, because they stop the process at each event.

Here is a tiny example. A process seems to pause, so you ask what it is doing. `strace -p 4242` prints a line for each system call. If the last line is `futex(...)` or `read(3, ...` and nothing follows, the process is waiting on that call.

#### strace: what is the process asking the kernel?

```bash
strace -c -p 4242                                       # count system calls; press Ctrl-C to print the summary
strace -f -tt -T -p 4242 -e trace=openat,read,write     # follow threads, time stamps, time spent in each call
strace -f -p 4242 -o /scratch/strace.out                # write the trace to a file instead of the terminal
```

The `-f` flag follows child threads, which matters for multithreaded programs such as Python data loaders. `-tt` adds timestamps to microseconds. `-T` shows how long each call took. A long `read` on a network filesystem points at storage. A long `futex` wait points at a lock between threads. Many quick `openat` calls that fail with `ENOENT` point at a search path problem.

#### ltrace: what library functions does it call?

```bash
ltrace -c -p 4242                    # count library calls; Ctrl-C to print the summary
ltrace -p 4242                       # live library calls with arguments and return values
```

`ltrace` reads the dynamic linker's symbols. A statically linked or stripped binary shows little. It is most useful for small C programs and for finding how a wrapper calls a library.

#### Overhead and safety

Both tools stop the target at each event, so a busy process can run 100 times slower under them. Use them on a quiet copy of the service if you can, or on a production process only for a short window. For a busy production process, prefer `perf trace` or BPF tools, which do not stop the process.

### 7. Ftrace: the kernel's own tracer

#### Basics before you start

In simple words, Ftrace is a tracer that is built into the kernel. It needs no extra package. You control it by writing text into files in a special folder, which is called tracefs. The folder is usually `/sys/kernel/tracing`, and on older systems it is `/sys/kernel/debug/tracing`.

A tiny example makes this clear. Writing `1` to `tracing_on` starts recording, and writing `0` stops it. Reading the `trace` file shows what was recorded. Nothing else is needed.

Because the folder is under `/sys`, a plain `echo 1 > file` run with `sudo` often fails, since the redirection runs as your own user. Use `echo 1 | sudo tee file` instead, or open a root shell first.

#### Tracefs basics

```bash
cd /sys/kernel/tracing                     # or /sys/kernel/debug/tracing on older systems
cat available_tracers                      # for example: function, function_graph, hwlat, nop
cat current_tracer                         # the tracer in use now
echo function_graph | sudo tee current_tracer
echo vfs_read | sudo tee set_ftrace_filter # trace only functions whose names match
echo 1 | sudo tee tracing_on               # start recording
sleep 2
echo 0 | sudo tee tracing_on               # stop recording
head -n 40 trace                           # non-consuming view of the ring buffer
echo nop | sudo tee current_tracer         # back to no tracer
echo | sudo tee set_ftrace_filter          # clear the function filter
```

The `trace` file can be read again and again. The `trace_pipe` file is a blocking stream that consumes events as you read them. Use `trace` for a snapshot and `trace_pipe` for live watching. To run an independent session without clashing with other users of `current_tracer`, create a folder under `instances`, for example `/sys/kernel/tracing/instances/mytest`.

#### Function profiler: counts and times

The function profiler counts how often each matched kernel function ran, and how long it took. It has very low overhead, so it is safe to use on a busy node for a short time.

```bash
cd /sys/kernel/tracing
echo 'vfs_*' | sudo tee set_ftrace_filter
echo 1 | sudo tee function_profile_enabled
sleep 10
echo 0 | sudo tee function_profile_enabled
head -n 20 trace_stat/function0            # per-CPU hit counts, total and average time
echo | sudo tee set_ftrace_filter
```

The file `trace_stat/function0` holds the counts and the times for one CPU, and the numbered files hold the other CPUs. The output lists the average time and the variance for each function.

#### Function graph: the call flow

The `function_graph` tracer shows the call flow with the time spent in each function. A duration symbol at the start of each line marks slow functions. `+` means more than 10 µs, `!` means more than 100 µs, `#` means more than 1 ms, `*` means more than 10 ms, `@` means more than 100 ms, and `$` means more than 1 s. Read the output from top to bottom. An indented function is called by the function above it.

`trace-cmd` is a friendlier front end, and it is in the `trace-cmd` package:

```bash
sudo trace-cmd record -p function_graph -g vfs_read -- sleep 5   # record vfs_read and its callees for 5 s
trace-cmd report | head -n 40                                     # read the recording
```

#### Event tracing: tracepoints and filters

Each tracepoint has an `enable` switch in `events`, and an optional filter and trigger. The example below traces block I/O issue events, and it stops when a large request arrives.

```bash
cd /sys/kernel/tracing
echo 1 | sudo tee events/block/block_rq_issue/enable
cat trace_pipe | head -n 20                                # consuming stream; Ctrl-C to stop
echo 0 | sudo tee events/block/block_rq_issue/enable
echo 'bytes > 65536' | sudo tee events/block/block_rq_issue/filter     # only requests above 64 KiB
echo 'traceoff if bytes > 65536' | sudo tee events/block/block_rq_issue/trigger   # freeze the buffer on a large request
```

Event triggers run an action inside the kernel when a tracepoint matches a filter. The `traceoff` action freezes the buffer on an anomaly, so the events before the anomaly are preserved. The `stacktrace` action records the kernel stack. The `hist` action builds a histogram in the kernel, which you read from the event's `hist` file. Synthetic events combine two tracepoints, such as `sys_enter` and `sys_exit`, to compute and histogram a latency entirely inside tracefs.

#### kprobe events and the hwlat tracer

A kprobe event attaches to a kernel function by name, and its arguments are read from registers. On x86-64, the first six arguments arrive in `%rdi`, `%rsi`, `%rdx`, `%rcx`, `%r8` and `%r9`. The return value is in `%rax`. Kprobe events are useful when no tracepoint exists, but their names can change between kernel versions.

The `hwlat` tracer spins in a tight kernel loop with interrupts disabled, to detect CPU time that was stolen from the operating system. The thief can be a BIOS System Management Interrupt (SMI), BMC firmware polling, or a hypervisor. Use it when latency spikes have no software cause. Run it with `echo hwlat | sudo tee current_tracer`, and read the samples from the `trace` file.

#### Ftrace or perf, or bpftrace?

Ftrace needs no extra packages, and it is the simplest tool on a locked-down node. It is also the most direct way to see the kernel call flow. `perf` is better for counting and sampling across the system. bpftrace is better for a custom filter, histogram or aggregation. Use Ftrace when the other tools are missing, or when you need the call flow itself.

### 8. BPF, BCC and bpftrace

![BPF tracing](/img/tr/linux-08/05-bpf.jpg)

*Figure 1.24.2. How eBPF tracing works safely and which tool answers which question.*

#### Basics before you start

In simple words, BPF lets you attach a small, checked program to a kernel event, such as a disk request finishing or a process starting. The program counts, measures or filters events inside the kernel, and sends only the summary to your terminal. BCC and bpftrace are two ways to write those programs. BCC gives you ready-made tools. bpftrace gives you a short language for your own one-liners.

#### eBPF: a safe program in the kernel

#### eBPF in one paragraph

Extended BPF, or eBPF, is a safe virtual machine inside the kernel. You load small programs that run when events fire. The events can be tracepoints, kprobes, uprobes, USDT probes, timers, perf events or network hooks. The kernel verifier checks that the program cannot crash the kernel. It checks for bounded loops and memory-safe access, before the program is compiled to machine code.

BPF is programmable. A program can filter events, store state in maps, compute latency and aggregate in the kernel. A map is a key-value store in the kernel, such as a hash table, an array, a per-CPU map or a histogram. Maps keep their values between events. Because aggregation happens in the kernel, only summaries cross into user space. That makes per-event latency histograms and stack counting affordable in production. Copying every event to user space would overwhelm a busy system. BPF also powers networking (XDP, tc and Cilium) and security tools (Falco, Tetragon and seccomp-bpf).

BPF needs Linux 4.9 or later for most tools, and 4.4 or later for basic BCC. It needs the `CONFIG_BPF`, `CONFIG_BPF_SYSCALL` and `CONFIG_BPF_EVENTS` options. Modern CO-RE tools also need BTF, which is `/sys/kernel/btf/vmlinux`. Running a tool needs root, or `CAP_BPF` together with `CAP_PERFMON` (and `CAP_SYS_ADMIN` on older kernels). Container security profiles often block BPF. Tools that attach to kprobes can break when internal function names change. Tools based on tracepoints are more stable.

#### BCC: canned tools and a framework

BCC offers more than 80 ready-made tools. Each one is a Python front end with a C BPF program. Each has a man page, and an example file under `/usr/share/bcc/tools/*`. Start with a tool, not a script.

| Area | Tools |
|---|---|
| CPU and scheduler | `execsnoop` (new processes), `runqlat` (run-queue latency histogram), `runqlen`, `cpudist`, `profile` (stack sampling), `offcputime` (blocked time by stack), `hardirqs`, `softirqs`, `syscount` |
| Memory | `memleak`, `oomkill`, `drsnoop` (direct reclaim), `slabratetop`, `cachestat` |
| File systems | `opensnoop`, `filelife`, `vfsstat`, `fileslower`, `ext4slower`, `xfsslower`, `nfsslower`, `ext4dist`, `xfsdist`, `filetop` |
| Disk | `biolatency`, `biosnoop`, `biotop`, `bitesize` |
| Network | `tcplife` (sessions with duration and bytes), `tcpconnect`, `tcpaccept`, `tcpretrans`, `tcptop`, `tcpdrop`, `tcpstates` |
| Multi-tools | `funccount`, `funclatency`, `stackcount`, `trace`, `argdist` |
| Security and misc | `killsnoop`, `capable`, `sslsniff`, `syncsnoop`, `mountsnoop` |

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

Newer distributions package CO-RE versions as `*-bpfcc` (for example `runqlat-bpfcc`), and they ship `libbpf-tools`. Those need no Python or LLVM, and they start faster. A BCC tool is often 200 or more lines of C and Python, while bpftrace resembles shell scripting.

#### bpftrace: a high-level tracing language

bpftrace is awk for tracing. A program is a set of probes, and each probe has an optional filter and one or more actions.

```text
probe[,probe...] /filter/ { action; action; }
```

#### Probe types

The probe types are `tracepoint:subsys:event` (short form `t:`), `kprobe:func` (`k:`), `kretprobe:func` (`kr:`), `uprobe:/path:func` (`u:`), `uretprobe:`, `usdt:`, `software:`, `hardware:` (PMCs), `profile:hz:99` (timed sampling on all CPUs), `interval:s:1` (timed reporting), and `BEGIN` and `END`. Wildcards work, such as `kprobe:vfs_*`. List the matches first with `bpftrace -l 'kprobe:vfs_*'`.

#### Variables and maps

The built-in variables include `pid`, `tid`, `uid`, `comm`, `nsecs`, `cpu`, `kstack`, `ustack`, `arg0..argN`, `args->field` for tracepoint fields, `retval` and `cgroup`. Scratch variables such as `$x` are local to one action block. Maps such as `@name` are global, and they print when the program exits. Keys look like `@m[pid, comm]`.

Map functions include `count()`, `sum()`, `avg()`, `min()`, `max()`, `stats()`, `hist(x)` (a power-of-2 histogram), `lhist(x, min, max, step)` (a linear histogram), `delete(@m[k])`, `clear()` and `print()`. Other functions include `printf()`, `str()`, `ksym()`, `usym()`, `join()`, `system()` and `exit()`. The function `override()` is dangerous, and it should be avoided on production systems.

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

A program can live in a file, such as `vfsread.bt`. The following program times `vfs_read()` and prints a latency histogram in microseconds.

```text
kprobe:vfs_read { @start[tid] = nsecs; }
kretprobe:vfs_read /@start[tid]/ {
    $duration_us = (nsecs - @start[tid]) / 1000;
    @us = hist($duration_us);
    delete(@start[tid]);
}
```

The pattern to remember is this. An entry probe stores a timestamp in a map keyed by thread ID. The return probe computes the difference, adds it to a histogram, and deletes the key. The `/@start[tid]/` filter protects against calls that were already in flight when tracing began. Without it, the difference would be "now minus zero". Extra keys give breakdowns, such as `@us[pid, comm] = hist(...)`.

#### Overhead and safety rules

1. Count first. Measure the event rate with `perf stat -e event -a sleep 1`, `funccount`, or `bpftrace -e 'k:func { @=count(); } interval:s:1 {exit();}'`.
2. A rate below about 10,000 events per second is usually negligible. Above about 100,000 per second, you need care. Scheduler, malloc, network packet and syscall events can exceed 1 million per second on a busy GPU host.
3. Prefer tracepoints over kprobes, for stability and cost. Prefer kprobes over uprobes, because every uprobe hit traps into the kernel. Avoid uprobes on hot functions such as `malloc`, `memcpy` and CUDA launch paths.
4. Prefer in-kernel aggregation, using maps and histograms, over printing every event.
5. Filter by PID, cgroup, command name and size. Keep durations short, and remove probes when you finish.
6. Test new tools on a non-production node, and watch for throttling and "lost events" warnings. BPF maps use memory, and a program can fail to attach on a kernel that lacks a feature.
7. Be careful with `override()`, `signal()` and `system()`.
8. Hypervisors may block PMCs, and containers may block tracing.

### 9. GPU-node performance

![GPU bottleneck](/img/tr/linux-08/06-gpu-bottleneck.jpg)

*Figure 1.24.3. A decision tree for GPU-bound, CPU-bound, IO-bound and network-bound jobs.*

#### Basics before you start

In simple words, a GPU node is a server with several GPUs, and each GPU is a separate processor with its own memory. A training job uses the CPU to prepare data, the GPU to do the maths, and the links between them to move data. Each of these parts can be the slow one. GPU-node checks ask which part is limiting the job.

Four GPU terms come up in this section. The **SM** (streaming multiprocessor) is one of the GPU's compute units. **HBM** is the high-bandwidth memory on the GPU card. **NVLink** is a fast link between GPUs. **PCIe** is the slower bus that connects the GPU, the NIC and the disks to the CPU.

#### The GPU command-line tools

`nvidia-smi` is the basic tool. A snapshot shows memory, power, temperature and processes. A streaming mode prints one line per second. The `dmon` and `pmon` modes do this for all GPUs and for each process.

```bash
nvidia-smi                                   # snapshot: memory, power, temperature, processes
nvidia-smi dmon -s pucvmet -d 1 -c 10        # 10 one-second samples: power, util, clocks, memory, ECC, PCIe
nvidia-smi pmon -s um -d 1 -c 10             # per-process SM and memory use
nvidia-smi topo -m                           # GPU, NIC and CPU affinity matrix
nvidia-smi -q -d PERFORMANCE                 # clock event (throttle) reasons
nvidia-smi -q -d ECC                         # ECC counts
nvidia-smi nvlink -s                         # NVLink link state
nvidia-smi nvlink -e                         # NVLink error counters
nvidia-smi --query-gpu=pcie.link.gen.current,pcie.link.width.current,pcie.link.gen.max,pcie.link.width.max --format=csv
dcgmi diag -r 1                              # quick health test (about a minute)
```

DCGM, the Data Center GPU Manager, is NVIDIA's tool for fleet health and telemetry. `dcgmi dmon` streams chosen metrics, and the DCGM exporter sends the same metrics to Prometheus. DCGM metric names are stable, but the numeric field IDs change between DCGM versions, so check the IDs for your version before you script them. An example of a streaming command is `dcgmi dmon -e 203,204,1002,1003,1004,1005,155,150 -d 1000`, which samples every second. Here `-d` sets the delay in milliseconds.

#### GPU utilisation, SM activity and occupancy

These metrics answer different questions, and they are easy to confuse.

| Metric | What it measures | How to read it |
|---|---|---|
| GPU utilisation (`nvidia-smi`, DCGM GPU util) | The share of time in which at least one kernel ran on the GPU | Coarse. A single tiny kernel gives 100% |
| SM activity (DCGM `SM_ACTIVE`) | The share of time the streaming multiprocessors were active | Better. Low values mean idle compute units |
| SM occupancy (DCGM `SM_OCCUPANCY`) | How full the active SMs are, measured as resident warps against the maximum | Low occupancy means the kernels are too small or too few |
| Tensor pipe activity (DCGM `PIPE_TENSOR_ACTIVE`) | The share of time the tensor cores were busy | Shows whether the matrix units do the work |
| DRAM activity (DCGM `DRAM_ACTIVE`) | The share of time the memory interface was busy | High values mean the job is limited by memory bandwidth |
| Memory utilisation (`nvidia-smi`) | The share of time the memory interface was busy, not how much memory is in use | Do not confuse it with memory used |
| Memory used (`nvidia-smi`) | How much of the GPU memory is allocated | Near the total means a risk of out-of-memory errors |

Use the metrics together. A GPU with high utilisation, low SM activity and low tensor activity is running many tiny kernels. A GPU with high SM activity and low model FLOPs utilisation is doing work that does not count as useful training. Compare the achieved tokens per second with the expected value, and let that comparison decide.

#### Power, clocks and throttle reasons

The GPU lowers its clock speed when it hits a limit. Read the reasons with `nvidia-smi -q -d PERFORMANCE`. The main reasons are a software power cap, which means the power limit was reached, a hardware slowdown, which usually means a thermal or power protection event, a software thermal slowdown, and an idle state. Driver versions name these reasons slightly differently, so read the list your driver prints.

Read the pattern of clocks, power and temperature together. A GPU whose clock falls while its power sits at the cap is power-limited. Check the power limit and the rack power budget. A GPU whose temperature climbs and whose thermal reason is active is cooling-limited. Check the fans, the airflow, the dust filters and the inlet temperature. A GPU whose clock is steady and whose utilisation is low is not throttled, so look at the workload instead.

#### ECC and Xid errors

ECC (error-correcting code) memory fixes single-bit errors and detects double-bit errors. A corrected single-bit error is harmless in itself, but a rising rate is a warning. A double-bit error is serious, because the GPU may need a reset or the node may need draining.

Xid errors are the GPU driver's error codes. They appear in the kernel log, so search there first:

```bash
journalctl -k -b | grep -iE 'NVRM|Xid'       # this boot's GPU driver messages
dmesg -T | grep -iE 'Xid|NVRM' | tail -n 20  # the same, from the ring buffer
nvidia-smi -q -d ECC                          # ECC counts, volatile and aggregate
```

Some Xid codes matter most. Xid 79 means the GPU has fallen off the bus, which is serious and usually needs a node drain. Xids 48, 63, 64, 94 and 95 relate to ECC errors and retired pages. Xid 74 relates to NVLink errors. Xid 13 and 43 are often caused by the application rather than the hardware. Record the Xid number, the time and the GPU index for every event, and compare the counts across the fleet.

#### PCIe and NVLink bandwidth checks

PCIe is the link between the GPU and the rest of the host. A GPU that trained at Gen5 x16 but now reports Gen3 x8 is a static fault, and it can cut data-transfer speed sharply. Check the current and maximum link width and generation with the query above. For a closer look, run `sudo lspci -vv -s BUS_ID | grep -E 'LnkCap|LnkSta'`, where `BUS_ID` is the PCI address shown by `lspci`. Compare `LnkCap`, which is the capability, with `LnkSta`, which is the status.

`nvidia-smi dmon -s t` prints the PCIe receive and transmit throughput in MB/s. A copy-heavy job can saturate the link, so compare the throughput with the link capability, not with a guess.

NVLink is the link between GPUs in the same node. `nvidia-smi nvlink -s` shows the speed of each link, and `nvidia-smi nvlink -e` shows the error counters. Check that the number of active links in `nvidia-smi topo -m` (the NV entries) matches the design. For measured bandwidth, use NVIDIA's `nvbandwidth` tool, or the bandwidth tests in the CUDA samples. Compare the results with the peak figure for your GPU model, and remember that the achieved figure is always lower than the peak.

#### NUMA affinity

NUMA means non-uniform memory access. A server with two CPU sockets has two NUMA nodes, and each node has its own local memory. Memory on the other node is reachable, but more slowly. A GPU is attached to one node, and a NIC is too. A data loader that runs on the far node, and copies data across the socket link, loses speed. The same is true of a NIC on one node that feeds GPUs on the other.

```bash
nvidia-smi topo -m                                    # CPU Affinity and NUMA Affinity columns per GPU
numactl -H                                            # NUMA nodes, their CPUs and their memory
cat /sys/bus/pci/devices/0000:3b:00.0/numa_node       # NUMA node of a PCI device (use the BUS_ID of your GPU)
numastat -p PID                                       # memory per NUMA node for one process; a large remote share is a warning
taskset -cp PID                                       # CPU list that a process may run on
numactl --cpunodebind=1 --membind=1 python train.py   # run on node 1 and allocate memory on node 1
```

The topology matrix uses short codes for the path between each pair of devices. From fastest to slowest, they are `NV#` for NVLink with that many links, `PIX` for one PCIe bridge, `PXB` for several PCIe bridges, `PHB` for the host bridge through the CPU, `NODE` for the same NUMA node across host bridges, and `SYS` for across NUMA nodes or sockets. A GPU and NIC that show `SYS` between them will share a slow path for GPU-direct traffic. Put the data loader, the GPU and the NIC that serve one rank on the same NUMA node where possible.

#### CPU-bound data loader versus an idle GPU

A common pattern is this. GPU SM activity dips in a regular rhythm, and each dip lines up with the moment the next batch is fetched. The question is whether the CPU is too slow at preparing data, or whether the read from disk or the network is too slow.

Start with the CPU. Run `top -H -p PID` or `pidstat -t -p PID 1` to see the data loader worker threads. Workers at 100% CPU, with the main process waiting, point at CPU-bound decoding or augmentation. Use `py-spy dump --pid PID` on the training process. A stack that sits in the data loader's fetch call during each dip confirms that the GPU is waiting for data.

Next check storage. High I/O wait in `vmstat 1`, rising `await` in `iostat -xz 1`, and high `some` pressure in `/proc/pressure/io` point at storage. A workers-at-low-CPU pattern with rising I/O wait means the workers are waiting for files, not computing.

Finally, run a negative test. Replace the real dataset with a synthetic in-memory batch of the same shape. If the GPU then runs at full speed, the data path is the limit. If it does not, the problem is inside the model or the communication. Record the result either way.

#### Deciding: GPU-bound, CPU-bound, IO-bound or network-bound

Work through the checks in this order. Each step tests one resource, so you do not guess.

1. Measure the rate first, in tokens per second or samples per second, and compute MFU. Write the numbers down, with the expected value and its source.
2. Look at the GPUs for 60 seconds with `nvidia-smi dmon` and the DCGM SM activity. If SM activity is high on every GPU, power is near the cap, and the host shows no waiting, the job is GPU-bound. Improve the kernels, the precision, the batch size or the parallelism, or add GPUs.
3. If SM activity has gaps, check the CPU with `mpstat -P ALL 1`. If one or more CPUs are pegged, and the gaps line up with batch preparation, the job is CPU-bound.
4. If the CPUs are not busy, check I/O with `vmstat 1`, `iostat -xz 1` and PSI `io`. High `wa`, high `await` and high `io` pressure during the gaps mean the job is IO-bound.
5. If the gaps sit inside the collective operation, and the NCCL time grows, look at the network. A NIC running at line rate, retransmits in `ss -ti` or `nstat`, and symbol errors on the InfiniBand port all point to a network-bound job. Compare the step time of each rank, because one slow rank can stall all the others.
6. Confirm the answer with a negative test. Remove the suspected limit, for example with synthetic data for I/O, or with a single node for the network, and check whether the rate recovers.

The table below gives the signature for each case.

| Bound by | Main signature | Confirming check |
|---|---|---|
| GPU | SM activity high on all GPUs; power near the cap; CPU idle | Tokens per second and MFU match the expected value |
| CPU | Data loader workers at 100%; SM activity dips with each batch fetch | Synthetic in-memory data restores full GPU speed |
| IO | I/O wait and PSI `io` high during the gaps; `await` rising | Cached or synthetic data restores full GPU speed |
| Network | Collective time grows; NIC at line rate; retransmits or link errors | One rank or one link slow in per-rank timings |

### 10. Choosing a tool

Four rules of thumb guide the choice. Start with counters, then profiling, then tracing. Use the cheapest tool that can answer the question, and the highest-level tool that can still see the thing you are measuring. Confirm important conclusions with a second tool. Keep a library of your own one-liners, and of saved normal outputs, so that you can compare the next incident with a healthy node.

### 11. Common mistakes

- Installing tools during the incident, without testing that stacks and symbols resolve.
- Forgetting that frequency-sampled `perf record` data are samples, not totals, and comparing sample counts across different events.
- Reading flame graphs from binaries without frame pointers or symbols, and concluding that there is nothing there.
- Tracing very high-rate events, such as the scheduler, `malloc` or per-packet events, system-wide on a production node.
- Running `strace` on a hot production process. `ptrace` can slow it 100x or more, so use `perf trace` or BPF instead.
- Believing tool output without a cross-check, such as a `top` snapshot, a five-minute average or `GPU-Util`.
- Leaving probes, trace sessions and `perf.data` files behind, which can fill the disk and add ongoing overhead.
- Concluding that a system cannot be traced because tracing from inside a container is blocked. Trace from the host instead.
- Reading the output of `top`, `free` or `mpstat` inside a container as if it described the container. It describes the host.
- Treating uprobes or kprobes as stable APIs in scripts that run across kernel versions.

### 12. Interview angles

- "Explain the difference between counters, profiling and tracing, and give their overhead characteristics."
- "What is the difference between a tracepoint, a kprobe, a uprobe and USDT?"
- "How would you find out why a process is slow when its CPU use is low?" Answer with off-CPU analysis, delay accounting, `offcputime`, `strace -T` and PSI.
- "Walk through producing and reading a CPU flame graph. What do missing stacks mean?"
- "What does the IPC from `perf stat` tell you, and what are its limits in the cloud?"
- "When would you pick Ftrace over perf or BPF?" Answer with no extra dependencies, `function_graph` output, kernel code paths, and embedded systems.
- "How does eBPF stay safe in the kernel? What is a map?"
- "BCC versus bpftrace?"
- "How do you profile the host side of a GPU training job and correlate it with the GPU timeline?"
- "What are the risks of tracing in production, and how do you control them?"
- "A GPU shows 100% utilisation, but the job is slow. What do you check?" Answer with SM activity, tensor activity, DRAM activity, MFU and the data path.

### How it fails

In simple words, these are the observability mistakes and the tool failures seen most often, with the cause and the fix for each.

1. **`perf record` shows no stacks, only addresses.** The binary has no frame pointers or symbols. Use a build with frame pointers, install the debug symbols, or use `--call-graph dwarf`. Test this on a healthy node before the incident.
2. **`perf` says "Permission denied" or "Access to performance monitoring and observability operations is limited".** The `kernel.perf_event_paranoid` value is too high for a non-root user. Use `sudo`, or lower the setting for a debugging host.
3. **`perf stat` shows `<not supported>` for hardware counters.** The VM does not expose the PMU, or the event name is wrong for this CPU. Use software events such as `cpu-clock`, or the raw event code.
4. **BCC tools fail with "cannot attach" or "not supported".** The kernel lacks BPF, BTF or kprobe support, or the container blocks BPF. Check the kernel config and the seccomp profile. Trace from the host.
5. **The Ftrace folder is empty, or `echo` to a file fails with "Permission denied".** Tracefs is not mounted, or the shell redirection ran without root. Mount `tracefs` and write with `tee` under `sudo`.
6. **A trace fills the disk or the buffer.** The filter was missing, and the buffer wrapped or grew. Set a filter, a short window and a buffer size, and check `trace` for lost events.
7. **`strace` makes the service much slower.** The target stops at each call. Use `perf trace`, or BPF, which do not stop the process.
8. **The flame graph looks flat.** The process was mostly waiting, so the CPU profile shows little. Use an off-CPU profile, such as `offcputime`, to see where it waits.
9. **A `sar` history has gaps.** The collector was not enabled, or it was disabled in `/etc/default/sysstat`. Enable `sysstat` on every node and check the cron job or the timer.
10. **`ss` shows many `TIME-WAIT` or `CLOSE-WAIT` sockets.** `TIME-WAIT` is normal after many short connections. `CLOSE-WAIT` means the local application did not close its socket. Check the application code, and check the socket owner with `ss -tanp`.
11. **`lsof` takes minutes on a busy host.** The `+D` option walks the whole tree, or DNS lookups are on. Use `-n -P`, and narrow the target with `-p` or `-i`.
12. **`nvidia-smi` shows `N/A` for many fields.** The driver or the GPU does not report that counter. Use DCGM for the counter, and do not treat `N/A` as zero.
13. **A GPU looks idle, but its SM activity is high.** The metric was read from the wrong GPU index, or the process runs in a container that sees a different device order. Compare the UUID, not the index.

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

## 1.25 Benchmarking correctly

### Basics before you start

In simple words, a benchmark is a test that gives a machine a known job and measures how it performs. A benchmark answers a question, such as "can this disk deliver 3 GB/s of random reads?" or "is node 17 as fast as its neighbours?"

Five terms come up in this part.

- **Workload.** The work you give the machine, such as reading 4 KiB blocks at random, or sending data over TCP.
- **Warm-up.** The first seconds or minutes of a test, when caches fill and clocks settle. You throw these results away.
- **Steady state.** The part of the test after warm-up, when the numbers stop drifting. You measure only here.
- **Variance.** How much the results move from one run to the next. A small variance means the result can be trusted. A large one means you need more runs.
- **Median.** The middle value of a set of runs. It is less easily fooled by one unusual run than the average.

A tiny example shows why. Run the same disk read test three times. If the results are 3.1, 2.9 and 1.2 GB/s, the single 3.1 result is misleading, and the median of 2.9 is a far more honest number to report.

### 1. Why benchmark, and what goes wrong

A benchmark is worth doing when you need a number that you can act on. You might compare two hardware models, accept a new node into the fleet, or prove that a kernel parameter change helped. A benchmark is not worth doing to satisfy curiosity alone, because a bad benchmark can drive a costly purchase decision.

Benchmarks fail in predictable ways. The result looks good for a bad reason, and nobody in the room is lying. The tool is not broken either. The result simply falls into one of a few familiar failure patterns, and a flawed result looks exactly like a sound one. The failures below are the ones that matter most for AI infrastructure.

| Failure | What goes wrong | Cure |
|---|---|---|
| Casual benchmarking | You benchmark A, but you measure B, and conclude that you measured C. A disk tool may test the page cache, and a GPU tool may test the launch rate | Check what is measured, with tracing and metrics |
| Testing the wrong thing | A disk benchmark for a workload that runs from memory, or a vendor's standard test that does not resemble your job | Characterise the real workload first, and agree the test with its audience |
| Ignoring the environment | A default test server is compared with a tuned production node, or the firmware, driver or power profile differs | Match the environment, or write down every difference |
| Ignoring errors | The tool reports a number, but most operations failed. A latency number may simply be the client timeout | Check error counts and status codes before you read the latency |
| Ignoring variance | A steady average hides periodic bursts, such as write-back or checkpoint bursts | Include the distribution, not just the mean |
| Ignoring perturbations | A backup, a monitoring agent, an interrupt storm, a noisy neighbour or a cron job runs during the test | Run long enough, repeat, and check the standard deviation |
| Changing several things at once | Two hosts are compared over different networks, or on different days | Change one thing, and use the median of several instances |
| Benchmarking the benchmarker | The load generator is one thread, and it saturates before the server does | Check the tool's own CPU use while it runs |
| Misleading summaries | "2x faster" with the cost, configuration and caveats left out | Read the fine print, and treat vendor results as upper bounds |

The cures share a theme. Most of them ask you to check something before you believe the number. You check the limiter, the errors, the variance or the environment. Each check takes minutes, and each one separates a measurement from a claim.

### 2. A reproducible benchmarking procedure

Before you choose a tool, fix the procedure. Most bad benchmarks fail at the procedure, not at the tool. No tool repairs a procedure that was never written down.

1. **Write the question and the pass criterion.** For example: does node X deliver at least 95% of the fleet median on a reference step? Without a criterion, the result can never pass or fail.
2. **Record the environment automatically.** Capture the hardware, such as the CPU model, BIOS version, DIMMs, GPU model, NIC firmware and PCIe link width and speed. Capture the OS, including the kernel, boot parameters, sysctls, CPU governor and transparent huge pages. Capture the drivers and libraries, such as the NVIDIA driver, CUDA, NCCL and the framework, and the container image digest. Keep a script that dumps all of this next to the results.
3. **Control what you can.** Drain the node, so that no other work runs on it. When you compare hardware, fix the GPU clocks and the persistence mode with `nvidia-smi -pm 1`, and lock clocks with `-lgc` where the card allows it. Set the CPU governor to `performance`. Pin processes with the topology in mind, covering NUMA and GPU-NIC affinity. Use the same dataset and the same container image every time.
4. **Warm up, then measure steady state.** The first iterations carry one-time costs: CUDA context creation, autotuning, compilation, cold caches, memory allocation and the power ramp. Discard them. For thermal comparisons, run long enough for the hardware to heat-soak, which can take minutes to an hour, and record clocks, temperature and power for the whole run.
5. **Repeat.** A single run is an anecdote with a decimal point. Use at least five repetitions where you can. Report the median and the spread, which means the minimum, the maximum, the standard deviation and the percentiles. Randomise the order of A/B runs, so that drift from thermal state, time of day or neighbours does not favour one side.
6. **Observe while the test runs.** Collect `sar`, `mpstat`, `iostat`, `nvidia-smi dmon`, network counters and PSI during the run, and use them to confirm the limiter. Heavy tracing adds overhead, so run tracing in separate runs, and keep the measured runs clean.
7. **Sanity-check the result.** Compare each number with its theoretical limit, such as line rate, memory bandwidth or the PCIe link. Then check it with a second tool.
8. **Report the number with its limiter, variance, environment and caveats.** Keep the raw data and the scripts under version control, so that someone else can repeat the run.

A short result record has one row per run. Each row holds the date, the node, the tool and its version, the command line, a configuration hash, the duration, whether warm-up was discarded, the primary metric, the error count, the limiter, and links to the raw logs.

#### The six questions

Put every result through six questions before you accept it. Each one catches a different way a result can mislead you.

1. **Why not double?** What is the limiter? It is often not the thing you meant to test.
2. **Did it break a known limit?** Check the result against the known maximum.
3. **Did it error?** Failed operations can be cheap or expensive in different ways, and they skew the result.
4. **Does it reproduce?** Repeat the run, look at the variation, and test other instances.
5. **Does it matter?** Is the workload relevant to production?
6. **Did it actually happen?** Was the intended operation performed, or was it blocked, cached or optimised away?

### 3. fio: storage and filesystems

`fio` is the standard micro-benchmark for block devices and filesystems. It is also the tool most likely to measure the page cache by mistake, because that is where a careless test quietly ends up.

Each command below aims at a different part of the storage path. Read the comment above each one first.

```bash
# Raw NVMe sequential read throughput (read tests are safe; write tests destroy data, so use a scratch device)
sudo fio --name=seqread --filename=/dev/nvme1n1 --rw=read --bs=1M --iodepth=32 --numjobs=4 \
  --ioengine=io_uring --direct=1 --time_based --runtime=60 --group_reporting --ramp_time=10
# Random 4 KiB read IOPS and latency percentiles
sudo fio --name=randread --filename=/dev/nvme1n1 --rw=randread --bs=4k --iodepth=64 --numjobs=8 \
  --ioengine=io_uring --direct=1 --time_based --runtime=60 --group_reporting --lat_percentiles=1 --percentile_list=50:90:99:99.9
# Filesystem test: working set much larger than RAM, direct I/O to bypass the page cache
fio --name=fs --directory=/scratch/fio --size=64G --rw=randrw --rwmixread=70 --bs=16k --iodepth=32 \
  --numjobs=8 --ioengine=io_uring --direct=1 --time_based --runtime=120 --group_reporting
# Checkpoint-like large sequential writes, with fsync at the end
fio --name=ckpt --directory=/scratch/fio --size=32G --rw=write --bs=4M --numjobs=4 --ioengine=psync --end_fsync=1 --group_reporting
```

The first two commands read a raw device. Only run them on a scratch device. The read tests are safe, but a write test to a device destroys its contents.

A few rules keep `fio` honest. Use `--direct=1` unless you are deliberately measuring the page cache. Compare the working-set size with RAM, because a 1 GiB file on a 512 GiB host measures memory and nothing else. Vary `iodepth` and `numjobs`. An NVMe drive needs queue depth to reach its IOPS, and a single synchronous thread measures latency, not capacity.

Reach a steady state. SSDs show fresh-out-of-box bursts before they settle into their garbage-collection steady state. Precondition the drive by filling it, and use `--ramp_time` and long runs. Report latency percentiles, not only IOPS or MB/s. The terms `clat` and `lat` differ, so say which one you report. Disable CPU power saving, pin the job to the NVMe drive's NUMA node, and check that `fio` itself is not the limit, by using several jobs and `--cpus_allowed`.

A RAID, LVM or filesystem layer changes the result, so benchmark each layer and say which one you measured. The `iostat` `%util` figure is a poor measure for NVMe, so read IOPS and throughput together with `await` and `aqu-sz`. Thermal throttling shows up as a drop in the middle of a run. Log the bandwidth over time with `--write_bw_log` to catch it.

GPU data paths need their own tests, because a storage number tells you nothing about them. For dataloader performance, test the real pipeline, including decode, augmentation and shuffling. A storage benchmark ignores CPU decode cost, so it will never show you that cost.

### 4. iperf3: network throughput

Network tests need to cover the TCP path and the RDMA path, and the two fail for different reasons. `iperf3` covers TCP and UDP. It runs as a server on one node and a client on the other. Start the server first.

```bash
# On node B (server): iperf3 -s
# On node A (client): TCP throughput, 4 parallel streams, 30 s, with interval stats
iperf3 -c nodeB -P 4 -t 30 -i 5 --json > iperf.json
iperf3 -c nodeB -P 4 -t 30 -R          # reverse: the server sends, so you test the other direction
iperf3 -c nodeB -u -b 10G -l 1400 -t 30   # UDP at a target rate of 10 Gb/s, reporting loss and jitter
```

The `-R` flag matters because a link can be fast in one direction and slow in the other. The `-J` flag, which is the same as `--json`, gives output you can parse. The `-P` flag sets the number of parallel streams. A single TCP stream rarely fills a link of 100 Gb/s or more.

Several traps catch people. A single stream rarely fills a fast link, so use `-P`, tune the buffers, and pin the streams to cores that sit near the NIC. The `iperf3` tool is single-threaded per process, so run several processes when one is not enough. Watch for MTU mismatches. Jumbo frames are 9000 bytes on Ethernet fabrics, and the InfiniBand MTU is 4096. The line rate is not the goodput, because headers take a share of every packet. Check the NIC counters, such as `ethtool -S` and `nstat`, for drops and errors during the run.

For RDMA, the `perftest` suite gives the same kind of test. Commands such as `ib_write_bw` and `ib_write_lat` measure bandwidth and small-message latency. They need `rdma-core`, the right device name such as `mlx5_0`, and matching GID settings on both ends. Test every node pair and every link when you accept a new fabric, because one bad cable or transceiver is the most common cluster defect.

### 5. stress-ng: load and burn-in

`stress-ng` puts a chosen load on the CPU, memory, disks or other parts of the machine. It is a load generator, not a measurement tool, so pair it with monitoring. Use it to test cooling and power, to check for memory errors under pressure, and to run a burn-in before a node goes into service.

```bash
stress-ng --cpu 0 --cpu-method matrixprod --timeout 300s --metrics-brief   # all CPUs, 5 minutes, bogo-ops per second
stress-ng --vm 2 --vm-bytes 75% --verify --timeout 120s --metrics-brief    # memory with data verification
stress-ng --io 4 --timeout 60s --metrics-brief                             # I/O sync calls on temp files in the current folder
```

In these commands, `--cpu 0` means all online CPUs. The `--metrics-brief` flag prints a summary, and the unit is bogo operations per second, which is useful only when you compare the same command on two machines. The `--verify` flag checks the data written to memory, so it can find a memory fault. The `--io` and `--hdd` stressors write temporary files in the current folder, so run them in a scratch folder with enough free space.

Watch the node while the load runs. Use `dmon` or DCGM for GPU clocks and temperatures, `sensors` for the CPU, and `dmesg` for machine-check or memory errors. A run that finishes with clean numbers but a rising temperature or a falling clock tells you about the cooling, not the speed.

### 6. sysbench: quick CPU, memory and file checks

`sysbench` is a small, quick tool. It is good for a first sanity check of CPU, memory and file performance, and for comparing two nodes with the same command. For serious storage numbers, use `fio`.

```bash
sysbench cpu --cpu-max-prime=20000 --threads=8 run                       # CPU: time to find primes, lower is better
sysbench memory --memory-block-size=1M --memory-total-size=32G --threads=8 run   # memory transfer speed
sysbench fileio --file-total-size=8G --file-test-mode=rndrw prepare      # create the test files
sysbench fileio --file-total-size=8G --file-test-mode=rndrw --time=60 --threads=8 run   # random read and write
sysbench fileio --file-total-size=8G cleanup                             # delete the test files
```

The CPU test reports the time taken, and a lower time is better. The memory test reports a transfer speed. The file test reports throughput and latency percentiles. The `fileio` results come from the page cache unless you add `--file-extra-flags=direct`, so check which one you measured.

### 7. How to benchmark correctly

#### Basics before you start

In simple words, a correct benchmark is one whose number you can explain. You know what it measured, what limited it, how far it varied, and whether it can happen again. The rules below make that possible.

#### The rules

Warm up, and discard the first part of the run. Repeat the run, and report the median and the spread. Measure steady state, not the first burst. Name the cache state, because a warm cache and a cold cache give different numbers. Check the limiter with a monitoring tool while the test runs. Compare the result with its theoretical maximum, and treat vendor numbers as upper bounds. Benchmark the benchmark too. If the load generator is at 100% of a core, the number describes the generator, not the server.

#### Cache state

A cold-cache test starts with nothing in memory. A warm-cache test starts with the data already loaded. Both are valid, but they answer different questions. Name the state in every report. To make a cold cache on a lab node, flush the dirty pages and then drop the caches, with `sync` followed by `echo 3 | sudo tee /proc/sys/vm/drop_caches`. Do not drop caches on a production node, because every process on it will slow down while the cache refills.

#### Active benchmarking

Active benchmarking means you watch the system while the benchmark runs. Run `mpstat -P ALL 1` to see whether one CPU is pegged. Run `iostat -xz 1` to see whether the disk is the limit. Run `sar -n DEV 1` to see whether the network is the limit. Run `nvidia-smi dmon` to see whether the GPU is the limit. If the tool itself is at 100% CPU, then the number describes the tool.

#### Benchmarking an AI node

The same rules apply to GPU and collective benchmarks. Use `nccl-tests` (for example `all_reduce_perf`) to measure the collective, and `dcgmi diag` for GPU health. Run a fixed reference training step for the end-to-end number. Compare the tokens per second and the MFU, not only the raw bandwidth. Keep the GPU clocks and the power limit the same across runs, and record them.

#### Benchmark cross-checks

Do not trust one tool. If `fio` says the disk gives 3 GB/s, check the number against the drive's spec and against `iostat`. If `iperf3` says the link gives 90 Gb/s, check the NIC counters and the expected line rate. A second tool that disagrees is a clue, not an embarrassment.

### How it fails

In simple words, these are the benchmark mistakes seen most often, with the cause and the fix for each.

1. **A disk test shows memory speed.** The file was smaller than RAM, or the page cache served the reads. The cause is a missing direct-I/O flag and a small working set. Fix it with `--direct=1` and a file several times the size of RAM.
2. **A random-read IOPS number looks too high.** The test ran at a queue depth of 1, or it measured a cache hit. The cause is a wrong workload shape. Fix it by checking `iodepth`, the working set and the `await` values.
3. **The first run is fast, and the next runs are slow.** The drive was in a fresh state, or the node heated up. The cause is burst behaviour or thermal drift. Fix it by preconditioning the drive, discarding warm-up, and logging the temperature.
4. **A network test reports a much lower number than the link speed.** A single stream was used, the MTU was wrong, or the NIC was at PCIe x8. The cause is one of several limits. Fix it with more parallel streams (`-P`), a correct MTU, and a check of `lspci -vv`.
5. **`iperf3` reports a good speed one way and a poor one the other way.** The cause is an asymmetric path, such as a duplex mismatch, a bad cable or a flow-control setting. Fix it by running both directions with `-R`, and by checking the NIC counters on both ends.
6. **A `stress-ng` run finishes, but the node later throttles.** The cooling could not keep up for long periods. The cause is a short test that did not heat-soak the node. Fix it by running long enough to reach a stable temperature, and by logging clocks and temperatures.
7. **Two nodes give different benchmark results.** The cause is a configuration difference, such as the governor, the firmware, the NUMA placement or a debug flag. Fix it by recording the environment on both and diffing the records.
8. **A benchmark result is reported without its errors.** Most of the requests failed, and the latency is only the timeout value. The cause is ignored errors. Fix it by checking the error counts before reading the latency.
9. **A cold-cache result is compared with a warm-cache result.** The two runs measured different things. Fix it by naming the cache state in the report and comparing like with like.

### Checkpoint questions (5)

<details>
<summary>1. Why must a `fio` storage test use `--direct=1`, and what happens when the working set is smaller than RAM?</summary>

`--direct=1` bypasses the page cache, so the test reads and writes the device itself. Without it, repeated reads are served from memory, and the result measures RAM speed. A working set smaller than RAM also fills the cache, so the number describes memory and not storage. Use a file several times the size of RAM, with direct I/O.
</details>

<details>
<summary>2. Why does a single-threaded `iperf3` test often under-report a fast link, and what two checks confirm the result?</summary>

One TCP stream is limited by its window, its congestion control and the speed of one CPU core, so it rarely fills a link of 100 Gb/s or more. Use `-P` with several streams and check that the CPU of the client is not the limit. Confirm the result with the NIC counters, which show drops and errors during the run, and with the expected line rate after headers.
</details>

<details>
<summary>3. Why are the first iterations of a GPU benchmark discarded, and what does heat-soak mean?</summary>

The first iterations carry one-time costs, such as context creation, autotuning, compilation, cold caches and the power ramp. Discarding them measures the steady state. Heat-soak means running long enough for the GPU and its cooling to reach a stable temperature, so that the clocks stop falling. Short tests often look faster than the sustained rate.
</details>

<details>
<summary>4. Why must you report the median and the spread, and not only the best run?</summary>

A single run is one sample, and the best run flatters the system. The median is the middle value, which one unusual run cannot move. The spread (the minimum, the maximum and the standard deviation) shows whether the number can be trusted. A large spread means more runs or a noisy environment, not a better or worse machine.
</details>

<details>
<summary>5. In the six questions for checking a result, what does "Did it actually happen?" catch, and which example from this part shows it?</summary>

It catches a test whose intended operation was blocked, cached or optimised away. A `fileio` run that reports a huge speed because the page cache served every read is one example. A network test that reports a speed while most connections were refused is another. Check the error counts and confirm that the data really moved.
</details>

### Console troubleshooting practice

In simple words, each practice case gives you a symptom, a short list of checks in order, and a fix. Work through the checks before you touch anything. Use the method. Name the symptom, look wide, pick the resource, get evidence, fix the smallest thing, and then check that the symptom is gone.

These four cases use only the commands and ideas from this chapter. Read each output, and decide what the next command should be.

#### Case 1: high load but low CPU (IO wait and D state)

Situation: a training node shows a load of 28 on a 16-CPU host. The CPUs look mostly idle, and the users say that the jobs are slow to start. A checkpoint writer seems stuck.

What you check first:

1. `uptime` and `nproc`, to compare the load with the number of CPUs.
2. `vmstat 1 5`, reading the lines after the first one, for `r`, `b`, `wa` and `us/sy/id`.
3. `ps axo stat,pid,wchan:32,comm | awk '$1 ~ /^D/'` to list the tasks in uninterruptible sleep, and what each waits on.
4. `iostat -xz 1 5` and `cat /proc/pressure/io`, to see whether the disk or the network filesystem is the limit.

What the output tells you: a load of 28 with idle CPUs means that many tasks are in `D` state, and the load average counts them. In `vmstat`, a high `b` with a high `wa` and a low `us` confirms that the work is waiting on I/O. The `wchan` column names the kernel function where each task sleeps, and a cluster of tasks in the same network-filesystem function points at a hung mount. High `io` pressure confirms the stall. A low `await` on the local disks, together with the hung mount, points at the shared storage.

The fix: restore the hung mount or the failing device first. Check the storage server, the network path to it, and the mount options. Do not start with `kill -9`, because a `D` task ignores signals until its wait ends. Once the storage is back, the load should fall over the next few minutes. Then add an alert on `io` pressure and on the count of `D` tasks.

#### Case 2: GPU utilisation low because the data loader is starved

Situation: an 8-GPU training job runs at 55% of its expected tokens per second. The `nvidia-smi` utilisation dips between steps, and the SM activity falls in a regular rhythm.

What you check first:

1. `nvidia-smi dmon -s pucvmet -d 1 -c 20` for SM activity and utilisation over 20 seconds, with power.
2. `mpstat -P ALL 1 5`, to see whether the CPUs are busy with the data workers.
3. `top -H -p PID` or `pidstat -t -p PID 1 5`, to see the data loader worker threads and their CPU use.
4. `py-spy dump --pid PID` on the training process, to see where the main process waits during a dip.
5. `vmstat 1 5` and `iostat -xz 1 5`, to rule storage in or out.

What the output tells you: SM activity that dips in a rhythm, with the power falling at each dip, means the GPUs are waiting for a batch. Data loader workers at 100% CPU, with the main process in the fetch call, point at CPU-bound decoding or augmentation. Workers at low CPU with high `wa` and a high `await` point at storage. A node where the CPUs are busy but the batch time is still long points at too few workers, or at an expensive transform.

The fix: if the workers are CPU-bound, raise the number of data workers, move the expensive decode or augmentation to the GPU, or cache the decoded data. Pin the workers to the NUMA node that has the GPU and the NIC. If the storage is the limit, use a local cache or prefetch the next shards. Confirm the fix with a negative test: run the job on synthetic in-memory data for a few minutes. If the GPU then runs at full speed, the data path was the limit, and the fix is correct.

#### Case 3: node slow because of swap or throttling

Situation: one inference node answers slowly at peak hours. Its latency is twice that of its neighbours, but it has no errors. `free -m` shows that the node is using swap, and the GPU clock seems low.

What you check first:

1. `free -m` and `swapon --show`, to see how much swap is in use, and how much memory is available.
2. `vmstat 1 5`, for `si` and `so`, to see whether the node is swapping now.
3. `sar -B 1 5` and `cat /proc/pressure/memory`, to see paging and memory stalls.
4. `nvidia-smi -q -d PERFORMANCE` and `nvidia-smi dmon -s pucvmet -d 1 -c 10`, for the throttle reasons, clocks, power and temperature.
5. `dmesg -T | tail -n 40`, for OOM kills, thermal events and throttling messages.

What the output tells you: a non-zero `so` and `si` that keep rising, with memory `some` pressure, mean the node is short of memory and is swapping. Its latency comes from page-ins. A GPU clock that falls while the power sits at the cap means a power limit. A thermal reason with a rising temperature means a cooling problem. A clean `dmesg` rules out an OOM kill. A node that shows both swap and throttling has two problems, and you fix the memory first, because the swap can make the GPU idle.

The fix: stop or move the largest memory user, or raise the memory budget, and set a memory limit for the service so that one process cannot take the whole node. Disable swap for the inference service, or reduce its swappiness. For throttling, check the fans, the airflow and the inlet temperature in the rack. Check the power limit against the rack budget. Once the node is fixed, compare its clocks and latency with the neighbours to confirm that they match.

#### Case 4: a latency spike traced with biolatency and perf

Situation: a database-backed service has a p99 latency spike every few minutes, lasting a few seconds. The average latency looks normal. The team asks for the cause, and the disks are the first suspect.

What you check first:

1. `iostat -xz 1 30`, to see whether the disks show await spikes at the same times as the latency spikes.
2. `sudo biolatency -m -D 10 1`, to get a histogram of block I/O latency per disk over 10 seconds, in milliseconds.
3. `sudo runqlat 10 1`, to check the scheduler delay, in case the spikes are CPU waits instead.
4. `sudo perf record -F 99 -a -g -- sleep 10`, taken during a spike, followed by `perf report --stdio --no-children`, to see which code is on the CPU when the spike happens.
5. `sudo offcputime -p PID 10 > off.txt`, to see where the service sleeps when it is blocked.

What the output tells you: a `biolatency` histogram with a second mode at 50 ms or more, for the same disk during the spike, points at slow disk I/O. A `runqlat` histogram with long tails points at CPU scheduling delays. A `perf` report that shows the CPU busy in a single function during the spike points at that function. An `offcputime` report that shows the service blocked on a single lock or on a single file read points at that wait. Compare the timestamps of the spikes with the disk, the scheduler and the CPU data before you conclude anything. If the disk histogram is flat during the spikes, the disk is cleared as the cause.

The fix: if the disk shows the slow tail, move the write-ahead log or the hot data to a faster device, check the disk for errors in `dmesg`, and check for a neighbour that runs a backup at the same times. If the scheduler shows the delay, lower the priority of the batch work with `nice` or `ionice`, or set a CPU weight for the batch cgroup. If the profile shows one hot function, fix that code path. Repeat the same histogram after the change, and keep the before and after numbers together.
