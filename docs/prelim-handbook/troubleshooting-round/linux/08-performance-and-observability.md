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

### 3. The problem statement comes first

When someone says the nightly training run is slower than it used to be, ask before you log in. The answers alone often reveal the cause.

1. What makes you think there is a performance problem? Which metric looks wrong?
2. Has the system ever performed well? Is this a regression, or was it never good?
3. What changed recently? Consider software, firmware, driver, kernel, hardware, load, data, configuration and neighbours.
4. Can the problem be expressed as latency or runtime? Examples are step time, tokens per second, time to first token and job duration.
5. Does it affect other users, nodes and jobs, or only this one?
6. What is the environment? Consider hardware, versions, topology, scheduler, container and library versions.

For GPU work add these questions: What are the model and batch size? What is the parallelism strategy? How many nodes and GPUs are in use? What throughput do you expect, and where did that expectation come from? Is the slowdown constant or periodic? Are all ranks slow, or is there one straggler? Does it reproduce on one node? Write the answers down. They become the problem statement you test against, and the record that shows whether your fix worked.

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

### 11. Common mistakes

- Starting with a favourite tool instead of a method.
- Changing tunables without a hypothesis or a baseline, changing several things at once, or not reverting failed experiments.
- Trusting a single number, such as `GPU-Util`, the load average or a five-minute CPU average. Report averages together with percentiles and distributions.
- Optimising a component that is not on the critical path, such as asynchronous work.
- Benchmarking the load generator, a warm cache, or a single run.
- Forgetting resource controls, such as cgroup throttling and memlock limits, in the USE sweep.
- Ignoring errors and small counters, such as corrected ECC events, link retrains and PCIe replays, which can grow into an outage.
- Skipping baselines, or fixing the first problem found and stopping before checking whether the fix explains the bulk of the symptom.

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
<summary>3. Define Utilization, Saturation, and Errors in the USE method, and explain why `100%` time-based utilization does not always mean `100%` capacity.</summary>

Utilisation is the fraction of time a resource was busy (or of capacity in use). Saturation is the degree to which extra work cannot be serviced at once and must queue. Errors are counts of failed or retried operations. A parallel resource (an NVMe SSD with 64k queues, a multi-lane NIC) reads "100% busy" whenever one request is active while still having more than 90% of its parallel capacity unused.
</details>

<details>
<summary>5. List the ten commands of the Linux 60-second checklist and what each reveals.</summary>

`uptime` (1/5/15-minute load), `dmesg -T | tail` (OOM kills, Xid, NVRM, hardware errors), `vmstat -SM 1` (run queue `r`, blocked `b`, swap `si/so`, CPU split), `mpstat -P ALL 1` (per-core balance, hot CPU, `%soft`, `%steal`), `pidstat 1` (CPU per process), `iostat -sxz 1` (disk `await`, `aqu-sz`, `%util`), `free -m` (`MemAvailable`, cache), `sar -n DEV 1` (NIC throughput and packets), `sar -n TCP,ETCP 1` (TCP connects and retransmits), and `top` (combined overview).
</details>

<details>
<summary>7. Why is `GPU-Util` in `nvidia-smi` a misleading efficiency metric, and what should you measure instead?</summary>

It only reports the share of sampling intervals in which at least one kernel ran on at least one SM. A tiny kernel using 1 of 132 SMs running continuously still shows `100%`. Measure DCGM SM occupancy, Tensor Core activity, DRAM bandwidth utilisation, Model FLOPs Utilization (`MFU`), and tokens/s or samples/s.
</details>

<details>
<summary>8. In what order does the USE method check U, S, and E, and why must software resources and cgroup limits be included?</summary>

Errors first (quick, objective, rarely harmless), saturation second (any queueing adds latency), utilisation third. Software resources (mutexes, thread pools, file descriptors, `RLIMIT_MEMLOCK`) and container cgroup limits (`cpu.stat` `nr_throttled`, `memory.current` against `memory.max`) must be included, because a container often hits its cgroup cap while the host is mostly idle.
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

#### Overhead and safety

Both tools stop the target at each event, so a busy process can run 100 times slower under them. Use them on a quiet copy of the service if you can, or on a production process only for a short window. For a busy production process, prefer `perf trace` or BPF tools, which do not stop the process.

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
<summary>3. Compare the five primary kernel/user event sources: `tracepoints`, `kprobes`, `uprobes`, `USDT`, and `PMCs`.</summary>

**Tracepoints** (`block:block_rq_issue`) are static kernel hooks (about `1,000–2,000`), with a best-effort stable API and low cost (`~100 ns`/event). **kprobes/kretprobes** patch any of `50,000+` kernel functions dynamically, with no API stability across kernels. **uprobes/uretprobes** instrument user-space functions (`libc:malloc`, `libcuda.so`); every hit traps into the kernel (`~1 µs`+), so they are expensive on hot functions. **USDT** probes are static user-space probes compiled into binaries and libraries. **PMCs** are hardware counters (cycles, instructions, cache and TLB misses).
</details>

<details>
<summary>7. How does `sar` (`sysstat`) work, and why should it be enabled on every cluster node even when Prometheus is deployed?</summary>

`sadc` runs periodically (systemd timer or `/etc/cron.d/sysstat`) and records hundreds of counters into binary daily archives in `/var/log/sysstat/saDD`. `sar` and `sadf -j` read them, either as history (`sar -f /var/log/sysstat/sa17 -s 02:00:00`) or live (`sar -q -r -B -d -n DEV 1 5`). Because `sadc` writes locally with almost no overhead, the history survives even when a node loses its connection to Prometheus.
</details>

<details>
<summary>17. Match the core BCC / `libbpf-tools` utilities to their purpose: `execsnoop`, `opensnoop`, `biolatency`, `biosnoop`, `runqlat`, `offcputime`, `tcplife`, and `tcpretrans`.</summary>

`execsnoop`: short-lived `execve()` processes. `opensnoop`: `openat()` opens and `ENOENT` failures. `biolatency`: block I/O latency histogram per disk. `biosnoop`: each block request with PID and latency. `runqlat`: scheduler run-queue latency histogram. `offcputime`: stack traces weighted by time blocked off-CPU. `tcplife`: TCP session lifespan and byte counters. `tcpretrans`: TCP retransmissions with socket state.
</details>

<details>
<summary>19. When should you use BCC (`libbpf-tools`) versus `bpftrace`?</summary>

Use **BCC** or `libbpf-tools` first when one of its `80+` canned, option-rich tools already answers the question (`biolatency -D`, `tcplife -T`, `offcputime -p PID`). Use `bpftrace` for a quick custom one-liner or a custom filter or histogram on specific kernel or application probes: about `~30` lines of high-level DSL versus about `~230` lines of C and Python for a BCC tool.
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

### 7. How to benchmark correctly

![Benchmarking correctly: fio and iperf3](/img/tr/linux-08/07-benchmarking.jpg)

*Figure 1.25.1. fio and iperf3 basics and the eight-step method for a trustworthy benchmark.*

#### The rules

Warm up, and discard the first part of the run. Repeat the run, and report the median and the spread. Measure steady state, not the first burst. Name the cache state, because a warm cache and a cold cache give different numbers. Check the limiter with a monitoring tool while the test runs. Compare the result with its theoretical maximum, and treat vendor numbers as upper bounds. Benchmark the benchmark too. If the load generator is at 100% of a core, the number describes the generator, not the server.

#### Cache state

A cold-cache test starts with nothing in memory. A warm-cache test starts with the data already loaded. Both are valid, but they answer different questions. Name the state in every report. To make a cold cache on a lab node, flush the dirty pages and then drop the caches, with `sync` followed by `echo 3 | sudo tee /proc/sys/vm/drop_caches`. Do not drop caches on a production node, because every process on it will slow down while the cache refills.

#### Active benchmarking

Active benchmarking means you watch the system while the benchmark runs. Run `mpstat -P ALL 1` to see whether one CPU is pegged. Run `iostat -xz 1` to see whether the disk is the limit. Run `sar -n DEV 1` to see whether the network is the limit. Run `nvidia-smi dmon` to see whether the GPU is the limit. If the tool itself is at 100% CPU, then the number describes the tool.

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
<summary>4. Why must you report the median and the spread, and not only the best run?</summary>

A single run is one sample, and the best run flatters the system. The median is the middle value, which one unusual run cannot move. The spread (the minimum, the maximum and the standard deviation) shows whether the number can be trusted. A large spread means more runs or a noisy environment, not a better or worse machine.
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
