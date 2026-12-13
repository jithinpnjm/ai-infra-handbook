---
id: "tr-neb-03"
title: "CPU, memory, disk and network debugging"
sidebar_label: "3. CPU, memory, disk, network"
sidebar_position: 3
description: "Interview practice for CPU, memory, disk and network triage: load and pressure, throttling, steal, memory and OOM, disk latency, sockets, queues, DNS, MTU and streams, with five console practice cases."
---

# CPU, memory, disk and network debugging

This chapter is the interview-practice version of two topics for the Nebius console round. Part 1 covers the CPU, memory, disk and the scheduler, and how to find which resource is short. Part 2 covers network debugging, from the socket on one host to the switch that carries the packets. The Linux and networking volumes teach each command in depth. This chapter keeps the full source material, so you can practise the reasoning out loud. It also adds basics for each part, a table of common failures for each part, and five console practice cases at the end.

The worked scenarios ran in a throwaway `ubuntu:24.04` container on a Linux kernel with two CPUs, cgroup v2 and no swap. A container shares the kernel of its host and hides parts of it, so some outputs differ from a real server. Each scenario says where it ran. The helper scripts that produced the outputs are not included in this study chapter.

## Part 1. CPU, memory, disk and the scheduler

### Basics before you start

In simple words, this part is about four parts of a Linux machine: the CPU, the memory, the disk and the scheduler. The kernel is the core program that manages all four for every other program. The scheduler is the part of the kernel that decides which thread runs next, and on which CPU. A process is a running program. A thread is one line of work inside a process. A process can hold many threads.

Every resource answers the same three questions. How busy is it? How long do things wait for it? Is it failing? If you keep these three questions in mind, you can read almost any Linux graph.

Some terms come up again and again in this part.

- CPU. The processor that runs threads.
- Run queue. The line of threads that are ready to run and wait for a CPU turn.
- Load average. Three numbers that show recent demand, averaged over 1, 5 and 15 minutes.
- State D. A thread that waits in the kernel for something it cannot be interrupted from, usually a disk read. Tools show it as `D`.
- Memory and page cache. Memory is RAM, the fast working memory. The page cache is spare RAM that the kernel uses to keep recently read file data.
- Swap. Disk space the kernel uses as overflow when RAM runs low. Disks are far slower than RAM.
- cgroup. A kernel group of processes that shares resource limits. Containers use cgroups for their CPU and memory limits.
- OOM killer. The kernel tool that ends a process when memory runs out. OOM stands for out of memory.
- Throttling. A container that is stopped because it used up its own CPU quota.
- Steal. CPU time that the hypervisor takes from a virtual machine.
- I/O. Input and output, such as reads and writes to a disk.
- Await. The average time one disk request takes, in milliseconds, including the wait in the queue.
- PSI. Pressure stall information. It is a kernel file that shows how long tasks waited for the CPU, memory or I/O.

A tiny example: a dashboard shows a load average of 30 and CPUs that are mostly idle. The load average alone does not prove that the CPU is busy. You ask which resource is short, then you prove it with one number from that resource.

### What the interviewer is testing

A pod serving a model has become slow, and the on-call channel is full of messages. You are on the node with a shell, and the interviewer wants to hear how you would think about the first ten minutes. This chapter serves the Linux console round. Nebius describes the technical interviews as including "practical tasks in the Linux console", and as covering "coding, troubleshooting, debugging". The job posting asks for debugging "from kernel to application layer". One candidate reported a one-hour Linux troubleshooting stage done through the command line, and a separate 30-minute production incident stage. These are anecdotes, not a promise. Prepare for the hardest version of each.

The interviewer is checking whether you can name the resource that is short, prove it with one number, and say what you would change. Systems Performance by Brendan Gregg is on the official Nebius reading list. This chapter follows its chapters on CPUs, memory, disks, perf and BPF, and adds the container and GPU host parts that an inference platform needs.

A realistic question in the interviewer's voice: "A pod serving a model has p99 latency three times higher than yesterday. On the node, load average is 30, CPU is 40 percent busy, and free memory is under 200 MB. Walk me through what you check and in what order."

Each number in that sentence misleads on its own. Load average is not CPU demand on Linux. Forty percent CPU can hide a throttled container. Low free memory is normal. Be ready to say why, and how to prove it. The rest of this chapter gives you the reasons, and each section gives you the one command that settles the question.

### The core ideas

Every resource has three questions: how busy is it, how long do things wait for it, and is it failing. The three questions are the same whether you are looking at a CPU, a memory bank or a disk. Items 1 to 5 apply them to the CPU. Items 6 to 8 cover memory, item 9 covers disk, and the rest give you tools to look inside.

Picture a map that you can walk down under pressure. Start at the symptom, read the pressure numbers for the three resources, and follow the branch that is high. Only at the bottom do you reach for a profiler, because a profiler is the most expensive tool on the list and it answers the question "which code" only after you know "which resource".

#### 1. Load average, utilisation and saturation

An alert says load average is 30. A junior engineer says the CPUs are overloaded. A senior engineer asks which kind of load. On Linux the answer matters, because the number is not what most people think it is. Think of a shop with a long line at one slow cashier. From the door the shop looks busy, yet most of its staff are standing idle, and the line is the only part that is actually stuck.

Utilisation is how busy a resource is. Saturation is how much work is waiting because the resource is already full. Errors are things that failed. Systems Performance uses these three for every resource, and calls it the USE method. For a CPU, saturation is the run queue, the list of threads that are ready to run but have no CPU yet.

Load average is a count of busy and queued tasks, smoothed over 1, 5 and 15 minutes. Systems Performance explains that Linux changed it in 1993 to include tasks in the uninterruptible state, shown as state D in tools. A task is in state D when it waits for something like disk and cannot be interrupted. So a Linux load average mixes CPU demand and I/O waiting. A host with idle CPUs and thirty tasks stuck on a slow disk shows a load of thirty.

This is why the number misleads. Suppose a batch job starts writing a large file to a slow volume. Each writer sleeps in state D while it waits for the disk, and each sleeping writer adds to the count. The CPUs are free the whole time, and yet the load rises steadily. An engineer who reads only the load number will go looking for a busy CPU that does not exist. The fix is in the storage path, and a CPU upgrade would leave the load exactly where it was.

Two more facts keep you honest. The average is exponentially damped, which means it reacts slowly and remembers the past. In Systems Performance's experiment with one CPU-bound thread, each average had reached about 61 percent of the true load of 1.0 at its own 1, 5 and 15 minute mark. Its advice is to spend no more than five minutes on load averages before moving to better metrics.

The first thing to decide: use load average only to see whether things are getting worse or better, then move to pressure and per-CPU numbers.

#### 2. The run queue and pressure stall information

Pressure stall information, or PSI, was added in Linux 4.20. It answers the question load average cannot: for each resource, what share of time was something waiting? The word stall means a task could not make progress because the resource was not ready. There are three files, `/proc/pressure/cpu`, `/proc/pressure/memory` and `/proc/pressure/io`.

Each file has a line starting with `some` and, for memory and io, a line starting with `full`. The kernel documentation defines `some` as the share of time in which at least some tasks are stalled on the resource. It defines `full` as the share of time in which all non-idle tasks are stalled at once. The three averages cover 10, 60 and 300 seconds and are percentages. The `total` field is cumulative stall time in microseconds. The cpu file has a `full` line only for compatibility, and the kernel documentation says CPU full is undefined at the system level.

Systems Performance gives the cleanest way to see the difference between the two measures. On a two-CPU host, three busy threads give a load average of 3.0 and a CPU pressure of 50.0. Four busy threads give 4.0 and 100.0. Two busy threads give 2.0 and 0.0, because nobody waits. Load grows forever as work piles up. Pressure tops out at 100 and tells you the share of time that a task had to wait.

Walk through the table one row at a time. With one thread on two CPUs, a CPU is always free, so nothing waits and the pressure stays at zero. With three threads, one of them must wait for a CPU at every moment, and the pressure reads half of the time. With four threads, both CPUs are always taken and somebody is always waiting. The load number keeps climbing in every row, because it counts the threads. The pressure number stops climbing at its ceiling, because it counts the time that somebody waited. That difference is the whole reason PSI exists.

| Situation (2 CPUs) | Load average | PSI cpu some |
|---|---|---|
| 1 busy thread | 1.0 | 0.0 |
| 2 busy threads | 2.0 | 0.0 |
| 3 busy threads | 3.0 | 50.0 |
| 4 busy threads | 4.0 | 100.0 |

The three windows also give you a trend. Systems Performance reads an io file with avg10 of 63.11 and avg300 of 8.62 as pressure that is rising fast. The short window reacts to what is happening now, and the long window shows what the last few minutes looked like. When the short number is far above the long one, the problem started recently. The helper `c05_psi_parse.py` compares them. On that book line, run on this Mac, it printed `io.txt -> ALL non-idle tasks stalled 60.76% of 10s, trend rising`.

Pressure also exists per cgroup. A cgroup is the kernel's grouping of processes, and it is the structure that containers use for their limits. In cgroup v2 each cgroup directory has `cpu.pressure`, `memory.pressure` and `io.pressure`. That lets you ask whether one container is waiting, not only the node. For the run queue itself, `vmstat 1` shows runnable threads in the `r` column and blocked threads in `b`. The first line is an average since boot, so ignore it. `mpstat -P ALL 1` shows each CPU, which catches one hot CPU hiding in an average.

The first thing to decide: read `/proc/pressure/*` before anything else, because it tells you which of the three resources to chase.

#### 3. CPU throttling from cgroup limits in containers

A model-serving pod has a CPU limit of 2. The node dashboard shows 40 percent CPU. Latency is bad anyway. This is the most common modern version of a CPU saturation question, and it is the one interviewers love, because the physical CPU is not the thing that is full. The limit is the thing that is full. The container is being stopped by its own allowance while the machine sits half idle.

Kubernetes turns a CPU request into cgroup CPU shares and a CPU limit into a CFS quota. CFS is the Completely Fair Scheduler, the default Linux scheduler for ordinary threads. Production Kubernetes explains both. Shares are relative and only matter when the CPU is contended. The quota is an absolute cap per period. By default the period is 100 ms. A limit of 0.5 CPUs gives 50 ms of CPU time in each 100 ms. Once the quota is spent, every thread of the container waits until the next period starts.

Picture a metered tap that is open for part of every window and shut for the rest of it. Nothing about the water pressure in the pipe has changed. The tap itself is what stops the flow, and that is exactly how a quota behaves.

The trap is threads. The book gives the example: a limit of 1 CPU and 5 busy threads. The 100 ms quota is gone after 20 ms, and the container is throttled for the remaining 80 ms. The container averages one CPU, so every monitoring graph looks calm, yet requests stall in 80 ms blocks. That is exactly what a p99 graph shows, because the slowest one percent of requests are the ones that land in a stalled block.

You prove throttling with counters, not with feelings. In cgroup v2 the file `cpu.stat` has `nr_periods`, `nr_throttled` and `throttled_usec`. In cgroup v1 the same idea is `nr_throttled` and `throttled_time` in nanoseconds. Systems Performance shows a v1 example of 74 throttled periods out of 507 and 3.8 seconds throttled. The helper `c05_cpu_throttle.py` turns two samples into a ratio. On that book sample it printed `THROTTLED in 15% of periods`. Scenario 2 shows it on a live container. The file `cpu.max` shows the limit itself as quota and period, and `max 100000` means no limit.

A worked read of `cpu.stat` makes the counters concrete. Take two samples a few seconds apart, and subtract the first from the second. If `nr_periods` grew and `nr_throttled` did not, the container ran in every period and was never stopped. If both grew, the quota was spent in some periods. If `throttled_usec` keeps rising in step with `nr_throttled`, the stall is real, and the ratio of the two growths tells you how often the container was stopped. Only the difference between samples matters, because the counters only ever go up.

Systems Performance also gives a flow chart for container CPU throttling that uses five statistics, including non-voluntary context switches in `/proc/PID/status` and whether the host has idle CPU. A growing throttled time is the straightforward test for bandwidth limits. Shares have no counter, which is why they are harder to diagnose.

For monitoring, cAdvisor documents `container_cpu_cfs_periods_total` and `container_cpu_cfs_throttled_periods_total`. The ratio of the second to the first is the throttle ratio. Alert on it for latency-sensitive pods, not on CPU usage, because a pod can be throttled hard and still show modest usage.

The fix is a trade-off with two sides. Setting limits equal to requests removes variability, which matters for benchmarks and latency-sensitive services. Otherwise an upper bound is not needed, because shares already divide a contended CPU fairly, and idle cycles are not wasted. There is also a kernel bug that throttled containers unnecessarily, fixed in Linux 5.4 and backported to 4.14.154, 4.19.84 and 5.3.9. Check the kernel version before you blame the application.

The first thing to decide: for a slow container, read `cpu.stat` before you read CPU usage graphs.

#### 4. Steal time

On a virtual machine, a CPU can be taken away by the hypervisor. The hypervisor is the software that shares the physical machine among several virtual machines. The guest sees a CPU that is not running its threads, and counts the time as steal. Picture a rented desk in a shared office. The desk is yours on paper, but when another tenant uses the room's power, your desk goes dark for a while. You do not see the other tenant, you only see that your work pauses.

This matters for diagnosis. Inside the guest, the threads look runnable and the run queue grows, but the CPU itself seems to do nothing unusual. Without steal in the picture, the tempting move is to tune the guest's scheduler or its priorities, and none of that gives back the time the hypervisor took. In `vmstat` it is the `st` column. In `mpstat` it is `%steal`. Systems Performance, in its cloud computing chapter, calls it CPU time not available to the guest, which may be consumed by other tenants, or lost to throttling by the instance type.

The book shows a Xen guest where most CPU time was stolen under an aggressive limiting policy. It also shows `runqlat` on a lightly loaded cloud instance with 88 events between 65 and 131 ms of scheduler latency, caused by hypervisor throttling. The lesson is that a guest can be idle and still wait, because the wait happens below it.

If a VM shows high run queue latency while its own CPU is idle, check steal and stop tuning inside the guest. Tuning the guest's scheduler cannot give back time the hypervisor has taken.

The first thing to decide: if `st` is non-zero and rising, move the workload or ask the provider.

#### 5. NUMA basics

A server with two CPU sockets has two memory banks. Each socket reaches its own bank quickly and the other bank through an interconnect, which is the wire between the sockets. That is non-uniform memory access, or NUMA. The word non-uniform means the cost depends on where the memory sits. Systems Performance describes Linux as trying to allocate on the nearest node, and `numastat` shows how well it succeeds.

A small walk shows how a remote access happens. A thread runs on socket 0 and needs a page that lives on socket 1. The request crosses the interconnect, the memory answers, and the data travels back. Each step is slower than a local access, and a loop that touches that memory millions of times pays the penalty every time. Nothing crashes, so the program simply runs slower than its benchmark promised.

The keys to read are `numa_hit`, allocations on the intended node, and `numa_miss` plus `numa_foreign`, allocations that landed elsewhere. A high hit count compared to the rest is healthy. AI Systems Performance Engineering gives one experiment where local access took about 80 ns and remote access about 139 ns, roughly 75 percent slower. It also says the default balancing is usually not enough for performance-critical AI work, and recommends binding CPU and memory with `numactl --cpunodebind=<node> --membind=<node>`.

On a GPU host each GPU is attached closer to one CPU socket. The book shows eight GPUs split four and four across two nodes, and recommends running each worker on the node of its GPU. A data loader that runs on the wrong socket pulls its batches across the interconnect every time, and the GPU waits for them. It warns that NUMA policy is not always inherited by child processes and Python workers, so apply it inside each worker and check.

The first thing to decide: on a multi-socket GPU host, ask which node the GPU belongs to before you ask why the data loader is slow.

#### 6. Page cache, anonymous memory and swap

An engineer sees `free` report 163 MB free out of 1950 MB and files a ticket. Systems Performance addresses this directly: if there is spare memory, the kernel uses it to cache files, and the cache can be reclaimed quickly when applications need it. Free memory shrinking to near zero after boot is normal, and a healthy host often looks like that for most of its life.

Memory has two broad kinds. File pages belong to the page cache and have a copy on disk. Anonymous memory is the heap and stack of processes and has no file behind it. The cgroup v2 documentation describes `anon` as memory in anonymous mappings and `file` as memory used to cache filesystem data. Clean file pages can be dropped for free, because the disk still has the data. Anonymous pages can only be written to swap or killed, because nothing else holds a copy of them.

Linux frees memory in an order, which Systems Performance draws as a diagram in its memory chapter. It uses the free list first, then the page cache, then swapping of application pages, then reaping by the kernel. The OOM killer comes last. The `vm.swappiness` setting, 0 to 100 with a default of 60, tilts the choice between paging out applications and dropping cache.

Think of the reclaim order as a series of drawers. The free list is the empty drawer, and the kernel opens it first. When it is empty, the kernel drops clean cache, which is cheap because the data can be read again from disk. Only after that does it start pushing application pages to swap, which is slow, and the OOM killer waits behind all of them as the last resort. Each drawer costs more to open than the one before it, so a host under growing pressure moves steadily down the list.

The column to trust is `available` in `free`, which is read from `MemAvailable` in `/proc/meminfo`. It is the memory available without swapping, and accounts for memory that cannot be reclaimed. The helper `c05_meminfo_parse.py` reports both. On a fixture built from a typical `free -m` output it printed `healthy: 60.9% available (free is only 8.4%, the rest is reclaimable cache)`.

Swap is a trade-off. Systems Performance notes that with swap a growth bug first appears as slowness, which gives you time to debug live. Without swap the process is killed, and Netflix runs instances that way, preferring a fast kill and redirect over a slow instance. AI Systems Performance Engineering recommends avoiding swap on GPU hosts, because swapped host memory stalls the GPU. For an inference fleet behind a router, kill-and-replace fits better as long as the router notices. That last clause is reasoning, not a quote from the book.

Swap activity shows as `si` and `so` in `vmstat`, and as I/O in `iostat`. The signs of real shortage are sustained swapping, page scanning and memory PSI, not a small `free` value. A short spike in swap-in after a restart is normal warm-up, while swap-in that keeps climbing over a long period is a problem.

The first thing to decide: alert on memory PSI and `MemAvailable`, never on `MemFree`.

#### 7. The OOM killer and how to read its log

A process vanishes. No error appears in the application log, and the pod restarts with no message that explains it. This is how the OOM killer behaves, because it sends SIGKILL, which cannot be caught. The program gets no chance to write a final line or run its cleanup. The kernel log is the only witness. Read it with `dmesg -T | grep -i -B2 -A25 'invoked oom-killer'` or `journalctl -k`.

There are two kinds of event. A global OOM happens when the whole node runs out. A cgroup OOM happens when one container reaches its own memory limit, even if the node has plenty free. Systems Performance, in its memory chapter, says a system may have abundant free memory and still hit the OOM killer because a container exhausted its cgroup limit. The log tells you which kind. The exact line shapes come from the Linux 6.6 kernel source.

| Line | What it tells you |
|---|---|
| `NAME invoked oom-killer: gfp_mask=..., order=N, oom_score_adj=N` | Who asked for memory when it ran out. Not always the victim |
| `Tasks state (memory values in pages)` table | Every candidate task with `rss` in pages and `oom_score_adj` |
| `oom-kill:constraint=CONSTRAINT_MEMCG,...,oom_memcg=PATH,task_memcg=PATH,task=NAME,pid=N` | `CONSTRAINT_MEMCG` means a cgroup limit. `CONSTRAINT_NONE` plus `global_oom` means the node |
| `Memory cgroup out of memory: Killed process PID (NAME) total-vm:..kB, anon-rss:..kB, file-rss:..kB, shmem-rss:..kB` | The victim and how big it really was. `Out of memory:` without `Memory cgroup` is the global kind |

Read it in four steps. First look at the constraint to learn the scope. Second look at `oom_memcg` to learn which cgroup, which maps to a pod through its path. Third compare the victim's `anon-rss` to the limit. Fourth look at the table for who else was large. The kernel source picks the victim by a score. It starts from resident pages plus swap entries plus page tables, then shifts it by `oom_score_adj` scaled to the total memory. A task whose `oom_score_adj` equals the minimum value is skipped and cannot be chosen.

A short example makes the four steps concrete. Imagine a line says the constraint is a memory cgroup, the path ends in a pod's container, and the victim's anonymous resident memory is close to the container's limit. You have three facts in under a minute. The kill was a cgroup limit, not a node shortage. The container really used its allowance. The question left is whether the usage was expected or whether a leak grew over time, and that answer comes from the application's own metrics.

The helper `c05_oom_parse.py` automates the reading. On a log built from the kernel format strings, with invented numbers, it printed `python (pid 2301) killed for container/cgroup limit; anon-rss 100 MiB, file-rss 2 MiB`. That one is a fixture. Scenario 3 has a real log from kernel 6.18, whose task table has three extra columns, `rss_anon`, `rss_file` and `rss_shmem`, that the 6.6 layout lacks. The parser mis-read that table until it was fixed, so a line layout in a book or a kernel source tree can differ from your kernel.

In Kubernetes the same event appears as `OOMKilled` in `kubectl describe pod`, under Last State. Kubernetes documentation says memory limits are enforced reactively by the kernel, so a container that over-allocates may not be killed at the instant it crosses the limit. The kubelet can also evict pods under node pressure, first BestEffort, then Burstable pods above their requests. Eviction by the kubelet and a kill by the kernel are different events with different evidence, so do not use the same fix for both.

The first thing to decide: read the constraint line first, because it separates a node problem from a limit problem.

#### 8. cgroup memory limits versus node memory

A pod has a memory limit of 24 GiB on a node with 512 GiB. The node is fine. The pod is killed. The kernel does not care about the node. It cares about the cgroup, which is the box the pod was given. Production Kubernetes explains why: memory cannot be throttled the way CPU can, so when the limit is reached the process must be killed.

The cgroup v2 files to know are `memory.max`, the hard limit, `memory.high`, a throttle limit that sends processes into direct reclaim, `memory.current`, current use, and `memory.events`. Direct reclaim means the process itself stops to free memory before it can continue. The events file counts `high`, `max`, `oom` and `oom_kill`, among others. A rising `oom_kill` is your proof. The `memory.oom.group` file decides whether the whole cgroup is killed as one unit. How Linux Works, chapter 8, shows `memory.max` reading `max` when there is no limit and explains that cgroup v2 allows a process in one cgroup only.

A useful way to hold the two cgroup numbers apart is to ask what each one is for. The limit is the wall. The current value is how close the container is to the wall, but the closeness includes cache that could be given back for free. The working set is the part of usage that the kernel cannot give back cheaply, so it is the honest measure of how close the container really is.

The key detail for inference hosts is that `memory.current` includes page cache. The kernel documentation lists file cache in the memory statistics of the cgroup. So reading a 15 GiB weights file adds cache to the container. That cache is reclaimable, so it rarely causes a kill, but it makes `memory.current` look alarming. cAdvisor documents `container_memory_working_set_bytes` and `container_memory_cache` as separate gauges for this reason. Alert on the working set against the limit, because the working set is the part the kernel cannot take back for free.

Kubernetes sets QoS classes from requests and limits. QoS means quality of service, and the class decides which pods are evicted first under pressure. Guaranteed needs every container to have equal request and limit for both CPU and memory. Burstable is anything with some request or limit. BestEffort has none. AI Systems Performance Engineering points out that a high limit alone gives Burstable, not Guaranteed.

| Class | Rule | Under node memory pressure |
|---|---|---|
| Guaranteed | Request equals limit for CPU and memory in every container | Evicted last |
| Burstable | Some request or limit, not Guaranteed | Evicted after BestEffort, only if above requests |
| BestEffort | No requests or limits | Evicted first |

AI Systems Performance Engineering warns that a memory limit on a model server must sit above what you expect to use, or you are killed days into a long job. A limit that fits a normal day can fail on the day a longer prompt arrives. Production Kubernetes advises against oversubscribing memory on production nodes, because it trades stability for density.

The first thing to decide: compare working set to the cgroup limit, not to node memory.

#### 9. Disk latency versus throughput

A database host feels slow and `iostat` shows 100 percent utilisation. Is the disk the problem? Maybe not. Systems Performance warns that `%util` is only busy time. For devices that serve many requests in parallel, such as NVMe or arrays, 100 percent does not mean saturated. A device that is busy every moment can still take each request quickly. Judge by latency and by the load applied.

Think of a disk as a bakery with one oven. Throughput is how many loaves leave the oven in an hour, IOPS is how many separate orders it takes, and latency is how long one customer waits from ordering to receiving a loaf. A bakery can bake a great many loaves and still make each customer wait, if every order is a single small bun that needs its own trip to the oven. The disk is the same. Large sequential work can show high throughput while small random reads show poor latency.

Throughput is megabytes per second, IOPS is operations per second, and latency is how long one operation takes. A disk can have high throughput and poor latency for small random reads. The book also notes that on-disk cache hits return in under 100 microseconds while misses take 1 to 8 ms or more, and an average hides that two-mode shape. A mean of the two can look acceptable while a meaningful share of requests are slow.

The command is `iostat -sxz 1`. Read these columns.

| Column | Meaning |
|---|---|
| `tps` | I/O requests completed per second |
| `kB/s` | Throughput |
| `rqm/s` | Requests merged before reaching the device, a sign of some sequential access |
| `await` | Average response time in ms, including queueing in the OS. The most important column for delivered performance |
| `aqu-sz` | Average number of requests waiting and active |
| `areq-sz` | Average request size in kB after merging. 8 kB or less suggests random I/O |
| `%util` | Percent of time the device was busy |

Use `-x` without `-s` to split `r_await` from `w_await`. Reads usually matter more to applications, because write-back caching hides writes. Write-back caching means the operating system acknowledges a write before it reaches the disk. A common rule of thumb is to look for devices over 60 percent busy or with service times over about 10 ms. PSI for io, `/proc/pressure/io`, gives the same idea from the task side. To find who causes the I/O, use `pidstat -d` or `iotop`, which shows threads. How Linux Works, chapter 8, covers both. To see latency as a histogram, `biolatency` from BCC shows it in power-of-two buckets, which means each bar counts requests in a range that doubles from the last.

Walk through a single `iostat` row the same way each time. Start with `await`, because it is the time a request spends from submission to completion. Next read `aqu-sz`, because a large queue with a high `await` says requests are waiting in line. Then read `areq-sz`, because a small request size with a high `%util` points at many tiny random operations. Only then look at `%util`, which is one piece of evidence among these and not the verdict on its own.

The helper `c05_iostat_parse.py` applies those rules. On a sample NVMe row, 100 percent util with 0.44 ms await, it printed `busy but fast: judge by IOPS and MB/s, not %util`. On an invented row with 38.5 ms await it printed `slow: await 38.50 ms`.

The first thing to decide: look at `await` and queue size before you look at `%util`.

#### 10. perf and flame graphs

Everything above points you at a resource. Sometimes the question left is which code is using it. For CPU the answer is a profile, and `perf` is the standard Linux tool. A profile samples the program's call stack at regular intervals, so the code that is on the CPU most often appears most often in the samples. Systems Performance, in its perf chapter, gives the core command: `perf record -F 99 -a -g -- sleep 10` samples every CPU 99 times per second for ten seconds, with call stacks.

A flame graph turns thousands of stacks into one picture. In `perf` 5.8 and newer, `perf script report flamegraph` makes one directly. For older kernels use `perf script`, then `stackcollapse-perf.pl`, then `flamegraph.pl`. The script `c05_perf_flamegraph.sh` runs either path.

Reading rules, from Systems Performance section 6.7.3. Each box is a function. The vertical axis is stack depth, and the top box is what was on CPU. The horizontal axis is the share of samples, and the left-to-right order has no meaning, it is alphabetical. Wider means more time. Look at the widest towers first. A wide box could be slow or just called often, since sampling does not show call counts.

Flame graphs are not only for CPU. They can also show context-switch stacks to see why threads leave the CPU, and block I/O creation stacks to see which code issues disk I/O. For a container you can profile by cgroup with `perf record --cgroup=...`.

Be careful on a production host. Sampling at 99 Hz is the standard example. Tracing every scheduler event can cost far more, as the `runqlat` note in item 11 below shows. Say that you would sample first, and trace only if sampling does not answer the question.

To read a finished flame graph in practice, start from the bottom of the widest tower and walk upward until the boxes stop being wide. The top of that path is the function that spends the most time on CPU. Then check whether it is a single hot function or many small callers of the same thing, because the fix differs. A single hot function may need a better algorithm, while many callers may need less work overall.

The first thing to decide: reach for a profile only after a resource is proven short, and sample before you trace.

#### 11. eBPF tools at a high level

eBPF lets the kernel run small verified programs at events such as a disk request or a scheduler wakeup. Verified means the kernel checks the program before it runs, so a buggy program cannot crash the kernel. For an SRE the useful point is that it gives you histograms and per-process answers that `iostat` and `top` cannot. Systems Performance, in its BPF chapter, splits the tooling in two. BCC has more than 80 ready-made tools and suits complex ones. bpftrace is a short scripting language suited to one-off questions. Netflix, as Systems Performance reports, installs both by default on cloud instances and uses them after dashboards point at a problem.

| Question | Tool | Note |
|---|---|---|
| How long do threads wait for a CPU? | `runqlat` | Instruments every wakeup and switch. Can exceed one million events per second, so use with caution |
| How long is the run queue? | `runqlen` | Samples at 99 Hz, negligible overhead. A cheaper approximation |
| What is the disk latency distribution? | `biolatency` | Histogram, can split by flags |
| Which process does the I/O? | `biotop`, `biosnoop` | Per process and per I/O |
| Who was OOM killed? | `oomkill` | Extra detail on kill events |
| Is the page cache working? | `cachestat` | Experimental, uses kprobes, may break across kernels |
| What files are opened? | `opensnoop` | Pairs with the open files topic in the Linux volume |
| Why are threads off CPU? | `offcputime` | Feeds off-CPU flame graphs |

The honest interview answer about eBPF is short. Use a canned BCC tool to answer one specific question after a metric points at the resource. Know that some cost more at high event rates. Write a bpftrace one-liner when no canned tool fits. A one-liner is useful for a quick question, such as how many times a particular system call fires per second, and it should be read as a short experiment rather than a monitoring setup. If the interviewer pushes further, say that you would start with the cheapest tool that answers the question, and that you would check its overhead on a test host first.

The first thing to decide: name the exact question before you name the eBPF tool.

### How to answer out loud

Rehearse these five. The pattern is the same each time: say the three-question frame, name the first command, give the number you expect to see, then say what you would change. The interviewer is listening for the order of your thinking more than for the flag names, so practise saying the sequence before you practise typing it.

#### Question 1. Load average is 30 and CPU is 40 percent. What do you do?

Order to speak: say that on Linux load includes tasks in uninterruptible sleep, so this may be I/O and not CPU. Run `uptime` to see the trend, then `/proc/pressure/cpu`, `memory` and `io`. Run `vmstat 1` and look at `r`, `b`, `wa` and `st`. List D state tasks with `ps`. Then `iostat -sxz 1` for `await`. Numbers to state: pressure percentages and `b` count. Trade-off: load is cheap to read but ambiguous. Follow-ups: a container, a VM, a kernel without PSI. When you are asked about a kernel without PSI, say that `vmstat` and `iostat` still give you the blocked count and the wait time.

#### Question 2. A container has bad p99 but the node CPU is low.

Say throttling first. The limit is a quota per 100 ms period, so a multi-threaded process can spend it in a few milliseconds. Read `cpu.stat` for `nr_throttled` and `throttled_usec`, twice, a few seconds apart. Give the example: limit 1, five threads, 80 ms throttled per period. Fix options: raise the limit, reduce threads, set requests equal to limits for predictability, or remove the limit and rely on shares. Name the trade-off. Follow-ups: the kernel bug, alerting, shares versus quota.

#### Question 3. A pod was OOMKilled. The node has free memory.

Say that the memory limit belongs to the cgroup, not the node. Confirm with `kubectl describe pod`, then the kernel log. Read the constraint line: `CONSTRAINT_MEMCG`. Compare `anon-rss` with the limit. Check `memory.events` for `oom_kill`. Then decide whether it is a leak, a mis-sized limit, or something the workload pins. Follow-ups: eviction versus OOM kill, `oom_score_adj`, page cache.

#### Question 4. `free` shows almost no free memory. Is that a problem?

Say no, not by itself. Cache is reclaimable. Look at `MemAvailable`, swap activity and memory PSI. State the kernel's order of reclaim. Follow-ups: swappiness, swap trade-offs, alerts.

#### Question 5. A GPU inference pod is killed on host memory while the GPUs are idle.

List what lives in host memory: runtime per worker, pinned buffers, weights staging, page cache. Say pinned memory cannot be swapped and is bounded by `ulimit -l` for unprivileged processes. Give the budget method and the arithmetic. Say what you would watch: `memory.current`, working set, `oom_kill`, pool size. Follow-ups: NUMA placement of pinned buffers, THP, scale-up time.

### Worked scenarios

Each scenario has a helper script. The scripts are not included in this study chapter, but the commands, outputs and reasoning are. The scenarios are short broken systems, and each one follows the same pattern: a symptom, the reasoning that points at a cause, the script that reproduces it, and the answer. All of them ran except the `perf` script, and the three that start containers ran as separate `docker run` commands. The environment was a throwaway `ubuntu:24.04` container, image digest `sha256:fe81560990fae86dc4743202b2cb4d3df98d0bcf949173cecef15ce1127ef852`, arm64, on the Docker VM kernel `6.18.37-0-virt` with 2 CPUs, cgroup v2, no swap and no PSI. Scenarios 1, 4 and 5 ran inside that container. Scenarios 2, 3 and 6 start their own containers, so their `docker run` commands were run from the Mac against the same Docker daemon, with `alpine@sha256:d9e853e87e55526f6b2917df91a2115c36dd7c696a35be12163d44e6e2a4b6bc` and `python@sha256:78387bc3881b8273120a12ebe6c1ab22b018ccc2c9adf565ae1ac9b536e184ea` (3.12-slim). Where the output below is marked "real output", it was captured there. The source also lists corrections to the first runs, and that list is not included in this chapter.

#### Scenario 1. High load, idle CPUs

An alert shows load average 30 on an inference node. `top` shows CPUs mostly idle. The first reaction on most teams is to add CPUs, and that would be the wrong fix.

Reasoning. Load includes state D tasks, so ask what they wait for. `vmstat 1` shows blocked threads in `b`. `/proc/pressure/io` shows stall time. `ps -eo stat,pid,comm` lists D tasks. Then `iostat -sxz 1` and `pidstat -d 1` find the device and the process. The script starts a small, capped number of direct writers to create the same picture, so you can see each signal on a machine you control.

```bash
# code/part20/c05_s1_dstate_load.sh
#!/usr/bin/env bash
# Scenario 1: load average is high but CPUs are idle. Tasks wait on disk (state D).
# Safe: 8 writers x 512 MiB by default, in one scratch directory that is removed on exit.
# Run on a Linux VM, not on a shared production host.
set -euo pipefail
[ "$(uname -s)" = "Linux" ] || { echo "Linux only"; exit 1; }
WORKERS="${WORKERS:-8}"
MB="${MB:-512}"
DIR="${DIR:-/var/tmp/c05_s1}"
[ "$WORKERS" -le 16 ] && [ "$MB" -le 512 ] || { echo "refusing: keep WORKERS<=16 MB<=512"; exit 1; }
mkdir -p "$DIR"
trap 'kill $(jobs -p) 2>/dev/null || true; rm -rf "$DIR"' EXIT

for i in $(seq "$WORKERS"); do
  dd if=/dev/zero of="$DIR/f$i" bs=1M count="$MB" oflag=direct conv=fsync status=none &
done

sleep 1
echo "== uptime (load average counts D-state tasks on Linux)"
uptime
echo "== tasks in D state"
ps -eo stat,pid,comm | awk '$1 ~ /^D/' || true
echo "== vmstat: r is runnable, b is blocked, wa is iowait"
vmstat 1 3
echo "== PSI io (some = at least one task stalled)"
if [ -r /proc/pressure/io ]; then
  cat /proc/pressure/io
  python3 "$(dirname "$0")/c05_psi_parse.py" /proc/pressure/io /proc/pressure/cpu
else
  echo "no /proc/pressure/io on this kernel (PSI not enabled): read vmstat b and wa instead"
fi
wait
echo "done; scratch directory removed"
```

Real output, 8 writers of 512 MiB: `b` was 6 to 8 in `vmstat`, `wa` was 97 to 100, `us` and `sy` were 0 to 3, and `ps` listed seven `dd` processes in state `D`. `uptime` printed `load average: 0.76, 0.34, 0.20` one second in, so the load average had not caught up, which is the lag described in item 1 above. There was no `/proc/pressure/io`, because this kernel has no PSI, and the script now says so and carries on. The first version of the script, with 4 writers of 128 MiB, finished in under a second and showed no `D` tasks at all.

Answer. The load is I/O wait. Fix the storage or the process behind it, not the CPUs.

#### Scenario 2. Slow container, idle node

A pod with a CPU limit of 0.5 has stalls every few hundred milliseconds. Node CPU is 10 percent. Nobody on the node can see a problem, and the pod still feels slow.

Reasoning. The quota is 50 ms per 100 ms. With four busy threads the quota is spent in 12.5 ms, so each period has 87.5 ms of forced waiting. That is `burst_throttle_ms(0.5, 4)` in the helper. Prove it with two reads of `cpu.stat`. The script runs a container with `--cpus=0.5` and four busy loops for five seconds, then runs the helper on the before and after files.

```bash
# code/part20/c05_s2_cpu_throttle.sh
#!/usr/bin/env bash
# Scenario 2: a container is slow while the node is mostly idle. CFS quota throttling.
# Needs Docker on Linux. Uses a 0.5 CPU limit and 4 busy loops for 5 seconds.
set -euo pipefail
command -v docker >/dev/null || { echo "docker not found"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

# cpu.stat lives at /sys/fs/cgroup/cpu.stat on cgroup v2 and under cpu/ on v1.
docker run --rm --cpus=0.5 alpine:3.20 sh -c '
  f=/sys/fs/cgroup/cpu.stat; [ -r "$f" ] || f=/sys/fs/cgroup/cpu/cpu.stat
  cat "$f" > /tmp/before
  for i in 1 2 3 4; do timeout 5 sh -c "while :; do :; done" & done
  wait
  cat "$f" > /tmp/after
  echo "--- before"; cat /tmp/before; echo "--- after"; cat /tmp/after
  echo "--- cpu.max (v2 only)"; cat /sys/fs/cgroup/cpu.max 2>/dev/null || true
' | tee "$TMP/out.txt"

awk '/--- before/{f="b";next} /--- after/{f="a";next} /--- cpu.max/{f="";next}
     f=="b"{print > "'"$TMP"'/before"} f=="a"{print > "'"$TMP"'/after"}' "$TMP/out.txt"
python3 "$HERE/c05_cpu_throttle.py" "$TMP/before" "$TMP/after"
```

Real output, `--cpus=0.5` and four busy loops for 5 seconds: `cpu.max` read `50000 100000`, `nr_periods` went from 1 to 51, `nr_throttled` from 0 to 50, and `throttled_usec` from 0 to 7428341. The helper printed `THROTTLED in 100% of periods`. Note that 7.4 seconds throttled happened in 5 seconds of wall time, because `throttled_usec` adds up the waiting of all four threads. That detail trips people up, so say it before the interviewer does.

Answer. The container is throttled by its own quota. Raise the limit, reduce parallelism, or set requests equal to limits for predictable behaviour. Check the kernel version for the pre-5.4 bug.

#### Scenario 3. OOMKilled with free node memory

A pod restarts. `kubectl describe` shows `OOMKilled`. The node has 400 GiB free, and the dashboard looks calm.

Reasoning. The container has a 100 MiB limit and holds more. The script runs such a container, then reads `docker inspect` for the `OOMKilled` flag, then pipes `dmesg` through the parser. The constraint must be `CONSTRAINT_MEMCG`. If it is not, the kill came from the node, and the fix is different.

```bash
# code/part20/c05_s3_cgroup_oom.sh
#!/usr/bin/env bash
# Scenario 3: a container is OOM killed while the node has plenty of free memory.
# Needs Docker on Linux. The container has a 100 MiB limit and tries to hold 300 MiB.
set -euo pipefail
command -v docker >/dev/null || { echo "docker not found"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
NAME=c05_oom_demo
trap 'docker rm -f "$NAME" >/dev/null 2>&1 || true' EXIT

docker run -d --name "$NAME" --memory=100m --memory-swap=100m python:3.12-slim \
  python -c "x = b'x' * (300 * 1024 * 1024); print(len(x))" >/dev/null
docker wait "$NAME" >/dev/null
echo "== OOMKilled flag and exit code"
docker inspect -f 'OOMKilled={{.State.OOMKilled}} ExitCode={{.State.ExitCode}}' "$NAME"
echo "== host memory is not the problem"
free -m
echo "== kernel log (may need sudo; this prints nothing if dmesg is restricted)"
if dmesg 2>/dev/null | tail -n 200 > /tmp/c05_s3_dmesg.txt && [ -s /tmp/c05_s3_dmesg.txt ]; then
  python3 "$HERE/c05_oom_parse.py" < /tmp/c05_s3_dmesg.txt
else
  echo "dmesg unavailable: rerun with sudo or read: journalctl -k | grep -i oom"
fi
rm -f /tmp/c05_s3_dmesg.txt
```

Real output: `OOMKilled=true ExitCode=137`. The kernel log, read from a container with `--cap-add SYSLOG`, held this, trimmed:

```text
python invoked oom-killer: gfp_mask=0x100cca(GFP_HIGHUSER_MOVABLE), order=0, oom_score_adj=0
oom-kill:constraint=CONSTRAINT_MEMCG,nodemask=(null),...,oom_memcg=/docker/d3f7cf...,task_memcg=/docker/d3f7cf...,task=python,pid=30221,uid=0
Memory cgroup out of memory: Killed process 30221 (python) total-vm:320776kB, anon-rss:101640kB, file-rss:52kB, shmem-rss:0kB, UID:0 pgtables:264kB oom_score_adj:0
```

Inside a 100 MiB container, `memory.events` read `max 30`, `oom 1`, `oom_kill 1`, and `memory.max` read `104857600`. The parser printed `python (pid 30221) killed for container/cgroup limit; anon-rss 99 MiB, file-rss 0 MiB`. Without `SYSLOG` or root, `dmesg` is refused in a container, so use `journalctl -k` on a host.

Walk through the evidence in the order you would show it to a colleague. The container status says `OOMKilled=true`, which tells you the kill came from a memory limit and not a crash in the code. The kernel line names the constraint, and the constraint names the cgroup. The parsed line converts the victim's resident memory into mebibytes, so you can compare it with the 100 MiB limit directly. Only then do you decide whether the process was expected to need that much memory.

Answer. This is a cgroup limit kill. Compare `anon-rss` to the limit, decide leak or mis-sizing, and watch `oom_kill` in `memory.events`.

#### Scenario 4. No free memory

A ticket says the node has 8 percent free memory and asks for more RAM. Before anyone orders hardware, it is worth checking whether the memory is really gone or just being used for cache.

Reasoning. The script writes a 512 MiB file, prints the memory lines, deletes the file and prints again. If the free number drops and the available number holds steady, the difference is cache, and cache goes back to the pool when the file is removed.

```bash
# code/part20/c05_s4_page_cache.sh
#!/usr/bin/env bash
# Scenario 4: "free memory is almost zero". Page cache grows, then shrinks when the file is deleted.
# Safe: writes one 512 MiB file (override with MB) and removes it. Linux only.
set -euo pipefail
[ "$(uname -s)" = "Linux" ] || { echo "Linux only"; exit 1; }
MB="${MB:-512}"
[ "$MB" -le 2048 ] || { echo "refusing: MB<=2048"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
FILE="${FILE:-/var/tmp/c05_s4.bin}"
trap 'rm -f "$FILE"' EXIT

show() {
  echo "== $1"
  grep -E '^(MemFree|MemAvailable|Cached|Dirty):' /proc/meminfo
  python3 "$HERE/c05_meminfo_parse.py"
}
show "before"
dd if=/dev/zero of="$FILE" bs=1M count="$MB" status=none
show "after writing $MB MiB (Cached up, MemAvailable barely moves)"
cat "$FILE" > /dev/null
rm -f "$FILE"
show "after deleting the file (its cache pages are freed)"
```

Real output with a 512 MiB file: `Cached` went from 2249340 kB to 2773628 kB, `MemFree` from 3240588 to 2698228 kB, `MemAvailable` from 4934840 to 4921872 kB, and `Dirty` from 2448 to 364880 kB. After the delete, `Cached` returned to 2249340 kB and `MemFree` to 3253872 kB. The helper moved from `81.4% available` to `81.2%` and back to `81.6%`. On the sample `free -m` numbers it reads 8.4 percent free and 60.9 percent available.

Answer. Not a problem. Alert on `MemAvailable`, swap and memory PSI.

#### Scenario 5. Slow disk or just a busy one

Two nodes show 99 to 100 percent `%util`. One is fine. One has slow requests. The same utilisation number describes two very different situations, and the scenario exists to show you how to tell them apart.

Reasoning. The script runs small synchronous writes, then large direct writes, captures `iostat -sxz 1`, and runs the helper. Small synchronous writes make the disk do many tiny jobs, so it looks busy. Large writes make it do a few big jobs, so the time per job is the thing to watch.

```bash
# code/part20/c05_s5_disk_latency.sh
#!/usr/bin/env bash
# Scenario 5: same disk, two workloads. Many small synchronous writes versus big sequential ones.
# Compare await, areq-sz and %util. Safe: 20 MiB of 4 KiB writes, then 256 MiB of 1 MiB writes.
# Writes to a real disk under DIR. Do not run on a busy production host.
set -euo pipefail
[ "$(uname -s)" = "Linux" ] || { echo "Linux only"; exit 1; }
command -v iostat >/dev/null || { echo "install sysstat for iostat"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR="${DIR:-/var/tmp/c05_s5}"
mkdir -p "$DIR"
trap 'kill $(jobs -p) 2>/dev/null || true; rm -rf "$DIR"' EXIT

run() {  # $1 label, rest = dd arguments
  local label="$1"; shift
  iostat -sxz 1 6 > "$DIR/iostat.txt" &
  sleep 1
  dd if=/dev/zero of="$DIR/f" status=none "$@"
  wait
  echo "== $label"
  python3 "$HERE/c05_iostat_parse.py" < "$DIR/iostat.txt"
  rm -f "$DIR/f"
}
run "small synchronous writes (4 KiB, dsync)" bs=4k count=5000 oflag=dsync
run "large sequential writes (1 MiB, direct)" bs=1M count=256 oflag=direct
```

Real output from raw `iostat -sxz 1` on the container's `vda`: the 4 KiB `dsync` run showed about 5900 `tps`, `areq-sz` 9.3 kB, `await` 0.14 ms, `aqu-sz` 1.1 and `%util` 78 to 81. The 1 MiB direct run showed 256 `tps`, `areq-sz` 1024 kB, `await` 0.23 ms and `%util` 6.1. So the small-write disk was busier but not slow, and the helper printed `busy but fast`, which is exactly the lesson. The first iostat report is an average since boot, so the helper now skips it. On the invented slow row, `aqu-sz` of 4.60 matches 120 requests per second times 38.5 ms, about 4.62, which is a useful arithmetic check on any iostat row.

Walk through the two runs in order. The small synchronous run keeps the disk working on tiny jobs, so `%util` runs near the top of its range, but each job still returns in a fraction of a millisecond. The large run asks for a few big transfers, so `%util` stays low while each request is large. Put the two side by side and the lesson is plain. Utilisation alone tells you the disk was busy, and it does not tell you whether anyone was waiting.

Answer. Utilisation is not saturation. Judge by `await`, queue size and request size, then find the process with `pidstat -d`.

### Drill questions

Answer without notes. Each answer is hidden below its question. Say your answer out loud first, then open it to check the reasoning.

<details><summary>1. Why can load average be high when CPUs are idle?</summary>

Linux counts tasks in uninterruptible sleep, state D, as part of load. Tasks waiting on disk count, so I/O waiting raises load without using CPU.

</details>

<details><summary>2. What do the `some` and `full` lines in a PSI file mean?</summary>

Some is the share of time at least some tasks were stalled on the resource. Full is the share of time all non-idle tasks were stalled at once. The averages are percentages over 10, 60 and 300 seconds.

</details>

<details><summary>3. On a two-CPU host with three busy threads, what are load average and CPU pressure?</summary>

Load average is 3.0 and CPU some pressure is 50.0, from the Systems Performance table on pressure.

</details>

<details><summary>4. A container limited to 1 CPU runs five busy threads. What happens in each 100 ms period?</summary>

The 100 ms quota is used in 20 ms. The container is then throttled for 80 ms.

</details>

<details><summary>5. Which counters prove CPU throttling in cgroup v2?</summary>

In `cpu.stat`, `nr_periods`, `nr_throttled` and `throttled_usec`. Sample twice and compare. A rising `throttled_usec` means throttling.

</details>

<details><summary>6. How do you tell a cgroup OOM kill from a node one in the log?</summary>

The `oom-kill:` line shows `constraint=CONSTRAINT_MEMCG` for a cgroup limit, and `CONSTRAINT_NONE` with `global_oom` for the node. The final line says `Memory cgroup out of memory` for a cgroup kill and `Out of memory` for the node.

</details>

<details><summary>7. Why is a small `free` value not an alert?</summary>

The kernel uses spare memory for the page cache, which can be reclaimed quickly. Use `MemAvailable`, swap activity and memory PSI.

</details>

<details><summary>8. Why can `%util` of 100 percent mislead?</summary>

It measures only busy time. A device that serves many requests in parallel, such as NVMe, can be 100 percent busy and still be fast. Judge by `await`, queue size, IOPS and throughput.

</details>

<details><summary>9. How do you read a flame graph?</summary>

Each box is a function, the top box is on CPU, width is share of samples, and left-to-right order has no meaning. Start with the widest towers.

</details>

<details><summary>10. Why does pinned memory cause host-memory trouble on GPU hosts?</summary>

Pinned pages cannot be swapped, and unprivileged processes are limited by `ulimit -l`. Pinned buffers, runtime memory and weights add up against the pod memory limit and cannot be reclaimed like cache.

</details>

### Common mistakes and weak answers

- Saying "CPU is high so add CPU". Say which saturation measure shows it, and check throttling before node capacity. Adding cores to a throttled container changes nothing, because the quota stays where it was.
- Treating load average as CPU demand. Say that Linux includes uninterruptible tasks, and use PSI.
- Alerting on free memory. Say `MemAvailable`, swap activity and PSI. A host with little free memory and a healthy available number is working as designed, and an alert on `MemFree` will fire every day for no reason.
- Judging a container by the node's CPU graph. The node can be idle while the container is throttled, so the graph that matters is the container's own throttle ratio.
- Saying "the node has memory, so it cannot be OOM". Say that the limit belongs to the cgroup.
- Reading `%util` as saturation. Say `await` and queue size.
- Reaching for `perf` or eBPF first. Say that you prove which resource is short, then profile. A profile of the wrong resource wastes the first ten minutes of an incident.
- Quoting a threshold as a rule of nature. The 60 percent busy and 10 ms await figures are a book rule of thumb.
- Claiming Nebius settings. Say what you would check, not what they run.

### How it fails

In simple words, these are the CPU, memory and disk failures that come up most often. Each row gives the symptom a user or an interviewer sees, the evidence that proves the cause, and the fix. Read each row from left to right.

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | Load average read as CPU percent | Load of 30 with CPUs mostly idle, and the team adds CPUs | Load counts state D tasks waiting on disk. `vmstat` `b` and `wa` are high, `r` is low, PSI `io` is high | Read the run queue and PSI, then pick the resource. Start with storage when `wa` is high |
| 2 | Node CPU read as the container's CPU | Node at 40 percent CPU, and pod p99 is three times higher | The CFS quota throttles the container. `cpu.stat` `nr_throttled` and `throttled_usec` keep rising | Raise or remove the limit, reduce threads, or set requests equal to limits. Check the kernel version for the pre-5.4 bug |
| 3 | Steal ignored on a VM | Run queue grows, but the guest CPU looks idle | `st` in `vmstat` or `%steal` in `mpstat` is non-zero and rising | Move the workload or ask the provider. Do not tune the guest scheduler |
| 4 | `MemFree` used for alerts | An alert fires every day on a healthy host | Most spare memory is page cache, which is reclaimable. `MemAvailable` is healthy | Alert on `MemAvailable`, swap activity and memory PSI |
| 5 | Node memory checked for a container kill | Pod shows `OOMKilled` while the node has free memory | `CONSTRAINT_MEMCG` in the kernel log, and `oom_kill` rising in `memory.events` | Compare the working set with the cgroup limit. Fix the leak, or raise the limit with margin |
| 6 | Limit set just above a normal day | The job dies on a day with a longer prompt | The working set nears the limit, and `anon-rss` is near the limit in the kernel log | Size the limit above the expected peak with margin, and alert on working set against the limit |
| 7 | `%util` read as saturation | `iostat` shows 100 percent on one NVMe device, and the app is not slow | `await` is low and the queue is near 0. The device is busy but fast | Judge by `await`, `aqu-sz`, IOPS and MB/s. Find the process with `pidstat -d` |
| 8 | Slow disk with low `%util` | Writes are slow, and utilisation looks normal | `await` is high on one device while `%util` looks low. Few large requests can hide the wait | Read `await` and `aqu-sz` per device before you read `%util` |
| 9 | Swapping read as a CPU problem | CPU looks full and the run queue looks quiet | `si` and `so` rise, `sy` is high, and `free` shows little cache | Find the growing process and stop or limit it. Adding CPU gives the kernel more processors to spend on paging |
| 10 | Profile before proof | Hours go to flame graphs while the disk is the real limit | The profile shows kernel code, and no resource was proven short | Prove the short resource with PSI, `vmstat` and `iostat` first, then sample with `perf` |

## Part 2. Network debugging from socket to switch

### Basics before you start

In simple words, a network request is a set of packets that travel from one program to another. A packet is one small piece of data with a header that says where it goes. A socket is the program's handle for one end of a network connection. A port is a number that tells the host which program should get the packet. An IP address names the host.

Some terms come up again and again in this part.

- TCP. The transport protocol that gives a reliable stream of bytes. It needs a handshake before data moves.
- SYN and SYN-ACK. The first two packets of the TCP handshake. A SYN asks to open a connection. A SYN-ACK answers yes.
- LISTEN. The state of a server socket that waits for new connections.
- Listen queue. The line of connections waiting for the program to accept them. A full queue means new connections are dropped or delayed.
- TIME_WAIT. A state that a closed connection holds for a short time so that late packets are not mixed up with a new connection.
- CLOSE-WAIT. A state that means the other side closed, but your program has not closed its side yet.
- Ephemeral port. A temporary source port the kernel picks for an outgoing connection.
- conntrack. The kernel table that remembers each tracked flow. NAT and Service load balancing depend on it.
- DNS and resolver. DNS turns a name into an address. The resolver is the client part that asks.
- MTU. Maximum transmission unit, the largest packet a link will carry. Ethernet is usually 1,500 bytes.
- Tunnel or overlay. A way to wrap one packet inside another, such as VXLAN. The wrapper takes up room.
- TLS. The encryption layer that runs on top of TCP. It has its own handshake and certificates.
- Keepalive and heartbeat. Small messages that keep an idle connection marked as in use.
- Middlebox. Any device between the two ends that keeps its own table of connections, such as a load balancer, a NAT gateway or a firewall.

A tiny example: a client says a call "failed". Ask which error it saw. A refused connection, a timeout and a reset point to three different places to look.

### What the interviewer is testing

Picture the console round. The interviewer shares a terminal with you, a client somewhere is reporting an error, and the interviewer wants to watch how you go from that error to a fault. This part serves the Linux console round, and it also feeds the 30-minute production-incident round. Nebius states that technical interviews include "practical tasks in the Linux console", "coding, troubleshooting, debugging" and knowledge of "service management, Linux/Unix, networks". The job posting asks for debugging "from kernel to application layer". One candidate reported a Linux server troubleshooting round of one hour on the command line. Nebius has not published which network faults it uses, so this chapter teaches the method and the common faults.

The interviewer is checking three things. Can you name what an error message really means? Can you pick the next command by reasoning, not by habit? Can you say what you would change, and what you would not touch on a live system? A candidate who answers all three well can handle a fault they have never seen before, because the method carries over.

A realistic question, in the interviewer's voice: "A client calls our streaming endpoint and the response stops after about a minute, mid-answer, with no error in our logs. You have a shell on the gateway node. Walk me through it."

The answer needs a mechanism, not a guess. The rest of this part builds that answer step by step, with real commands, and then gives you five more answers in the same style.

### The core ideas

#### 1. Refused, timed out, reset: three different stories

An engineer says "the network is down", and the room goes quiet. The first useful thing you can do is ask which error the client saw. Each error points to a different place, so the words are evidence. The question costs nothing, and it narrows the search before you type a single command.

From the client's side the three errors look very different, even though each one ends the call. A refusal returns at once, so the caller sees the failure in milliseconds. A timeout keeps the caller waiting, and the wait itself is the clue, because it matches a retry schedule. A reset often arrives in the middle of a conversation, after some data has already flowed. Asking the client how long it waited, and whether any bytes came back first, often tells you which of the three you are dealing with before you have logged into anything.

Connection refused means a host answered the first packet and said no. The kernel at the other end sent a reset because nothing listens on that port. So the path works, the host is up, and the service is not there. A closed local port shows it. In the lab for this chapter, a Python connect to port 1 on 127.0.0.1 gave `ConnectionRefusedError: [Errno 61] Connection refused`, and the OpenSSL client printed `connect:errno=61`. In an Ubuntu 24.04 container on Linux the same OpenSSL client printed `connect:errno=111`. The error number differs between operating systems, so read the name, not the number.

Connection timed out means nobody answered. A packet was dropped on the way, or a firewall silently discards it, or the host is gone, or its queue is full. The client keeps retrying the SYN until it gives up. A SYN is the first packet of the TCP handshake, the one that asks to open a connection. The Linux man page for tcp says the default for the syn retries setting is 6, which is about 127 seconds of trying. A hung connect that ends after two minutes is this case, and the client's long wait is the retry schedule, not a slow server.

Connection reset during an established session means the other side, or something in the middle, destroyed the connection state and answered your next packet with a reset. The classic cause is a device that forgot the connection, such as a balancer that closed an idle flow. The session looked fine until the moment someone wrote to it.

The listen man page adds a twist that matters for scenario 1. When the queue of pending connections is full, "the client may receive an error with an indication of ECONNREFUSED". Or the request "may be ignored so that a later reattempt at connection succeeds". So a full queue can look like either a refusal or a timeout, depending on the kernel and its settings. That is why the exact words matter, and why you should check the queue before you conclude that the service is missing.

When someone reports an error, ask for the exact words. Refused points to the service, timeout points to the path or the queue, reset points to state in a middlebox. A middlebox is any device between the two ends that keeps its own table of connections, such as a load balancer, a NAT gateway or a firewall.

#### 2. The method: split the path in half

Picture a pager going off at night. The first instinct is to run twenty commands at once and hope one of them explains the fault. Under stress that feels productive, and it usually wastes the most time. Computer Networking Problems and Solutions, in its Troubleshooting chapter, describes a better habit called half split. Map the path of the signal. Split it roughly in half. Test the signal at the middle. If it is wrong there, move toward the source. If it is right, move toward the destination.

Take the pod-to-database path as a worked example. A reader on the team says the database is "unreachable" from one pod. Your first test is from the node the pod runs on, toward the database address. If that works, the fault is between the pod and the node, which points you at the pod network, its resolver or its policy. If it fails, the fault is further along, in the fabric or on the database side, and your next test moves toward the database. Each answer removes a large part of the path, and you never needed to inspect every hop to get there.

Half split works because each test eliminates about half of the remaining places the fault can hide. A few well-chosen tests find the fault faster than many scattered ones, and each result tells you which half to search next. It is the same idea as a binary search in a sorted list, applied to a network path.

For a request from a pod to a database, the path has these hops: the application, the resolver, the pod network, the node, the fabric, the remote node and the remote service. A good first test is in the middle. Can the node reach the destination IP at all? You then learn which half to search. If the node reaches the IP, the fault is probably above the network layer, in names, ports or the application. If it does not, the fault is in the fabric or in the remote node.

The same book stresses that the purpose is what the system must do, not what one number says. A link can show zero errors while the user's stream still dies. So you test the thing the user cares about, which is a long-lived streaming call that stays up. A clean counter is not the same as a working service.

Say the order of the hops above aloud in the interview, then walk down it in that order.

Before you type, say which half of the path you are testing and what result you expect. Saying the expectation out loud is what turns a command into a test. If the result matches, you have learned something. If it does not, you have found the place to look.

#### 3. Reading ss: states and the two numbers

Suppose you land on a gateway node with an alert about connect failures. The fastest honest picture of the host's TCP world is `ss`. Systems Performance, in the Network chapter, introduces it as the socket statistics tool from the iproute2 package, which is maintained by the kernel network engineers. Its default output has columns for state, Recv-Q, Send-Q, local address and peer address. Each row is one socket, which is one end of one connection, or one listener waiting for connections.

The book lists the TCP states: LISTEN, SYN-SENT, SYN-RECEIVED, ESTABLISHED, FIN-WAIT-1, FIN-WAIT-2, CLOSE-WAIT, CLOSING, LAST-ACK, TIME-WAIT and CLOSED. The ss manual page uses the spellings syn-recv and listening in its filters. The table below is the lookup you need, and it is worth reading each row as a question about what the state means for your service.

In practice you rarely read the whole list. You run one command, count the states, and look for the one that is out of place. A healthy gateway has a steady mix of ESTABLISHED and a few LISTEN rows. A gateway with a growing pile of CLOSE-WAIT rows is leaking connections, and a gateway with a pile of SYN-RECV rows is either under a flood or waiting on clients that never finish. The count is the first clue, and the queue numbers on the listener are the second.

| State | What it tells you | What to suspect when there are many |
|---|---|---|
| LISTEN | A server socket is waiting | Not applicable. Check its queue numbers |
| SYN-SENT | We sent a SYN, no answer yet | The remote drops or ignores us, or the path is cut |
| SYN-RECV | We got a SYN and answered, handshake unfinished | A SYN flood, or clients that vanish |
| ESTABLISHED | Active session | Normal. Idle ones may hide a dead peer |
| CLOSE-WAIT | The peer closed, our application has not | A bug in our application, usually a leaked connection |
| FIN-WAIT-2 | We closed, the peer has not yet | A slow or stuck peer |
| TIME-WAIT | A closed session is kept briefly | Many short connections, see item 5 below |

CLOSE-WAIT deserves emphasis because interviewers like it. The kernel has done its part. The remote side sent its close, and the kernel is waiting for your program to call close. A pile of CLOSE-WAIT sockets is nearly always a leak in the application, such as a forgotten response body. The fault sits with your code, and the kernel is simply holding the socket open for the program that has forgotten it.

For a LISTEN socket the two queue columns change meaning. On Linux, Recv-Q is the number of connections waiting to be accepted and Send-Q is the limit. The ss manual page does not define these columns, but the kernel source does. The kernel file `net/ipv4/tcp_diag.c`, which answers ss, fills the two numbers for a listening socket from `sk_ack_backlog`, the current queue length, and `sk_max_ack_backlog`, the limit. A live run confirms it: a listener created with backlog 5 and never accepted showed `LISTEN 6 5` once it was full. The queue holds one more than the limit, so a full listener reads Recv-Q one above Send-Q. The parser below flags a listener whose Recv-Q has reached its Send-Q, which catches both the at-limit and the over-limit row.

For one connection, `ss -tiepm` gives a deep view. A typical output shows the process and file descriptor, the retransmission timeout, the round-trip time, the maximum segment size, the congestion window, and flags such as `app_limited`, `rwnd_limited` and `sndbuf_limited`. You use those flags to learn which side is the bottleneck. `app_limited` means the application is not handing data over fast enough, `rwnd_limited` means the receiver's window is the limit, and `sndbuf_limited` means the sender's buffer is full. You will use them again when a stream slows down.

Here is the parser from the code folder. It turns `ss -tan` text into counts and finds a full accept queue.

```python
# code/part20/net06_ss_parser.py
#!/usr/bin/env python3
"""Summarise `ss -tan` output: states, full accept queues, port budget.
For LISTEN sockets Recv-Q is the current accept queue length and Send-Q is
the configured limit (see the chapter, scenario 1). Standard library only."""
import sys
from collections import Counter

STATE = {"ESTAB": "ESTABLISHED", "LISTEN": "LISTEN", "TIME-WAIT": "TIME-WAIT",
         "CLOSE-WAIT": "CLOSE-WAIT", "SYN-SENT": "SYN-SENT",
         "SYN-RECV": "SYN-RECV", "FIN-WAIT-1": "FIN-WAIT-1",
         "FIN-WAIT-2": "FIN-WAIT-2", "LAST-ACK": "LAST-ACK",
         "CLOSING": "CLOSING", "ESTABLISHED": "ESTABLISHED"}

def parse(text):
    """Return rows (state, recvq, sendq, local, peer). Skips header and junk."""
    rows = []
    for line in text.splitlines():
        f = line.split()
        if len(f) < 5 or f[0] not in STATE:
            continue
        if not (f[1].isdigit() and f[2].isdigit()):
            continue
        rows.append((STATE[f[0]], int(f[1]), int(f[2]), f[3], f[4]))
    return rows

def summarize(rows):
    counts = Counter(r[0] for r in rows)
    full = [r for r in rows if r[0] == "LISTEN" and r[2] > 0 and r[1] >= r[2]]
    return {"counts": dict(counts), "full_listeners": [r[3] for r in full]}

def max_new_conn_rate(port_lo, port_hi, time_wait_s=60):
    """Sustained connects per second to one dst ip:port before ports run out.
    Every closed connection holds its source port for time_wait_s."""
    return (port_hi - port_lo + 1) / time_wait_s

if __name__ == "__main__":
    print(summarize(parse(sys.stdin.read())))
```

Start every network incident with ss, then say which states dominate and what that means. A large count of one state is the clue, and the table above tells you which story that state supports.

#### 4. SYN backlog and accept queue

Picture a busy gateway that gets a burst of new connections during a deploy. The application is slow to call accept because its threads are busy. What happens to new clients? The answer depends on the two queues that Linux keeps for every listening socket, and that is the mechanism this item explains.

Systems Performance explains that Linux keeps two queues. The first holds connections that are still completing the handshake, called the SYN backlog. The second holds established sessions waiting for the program to accept them, called the listen backlog. The earlier design used a single queue and was weak against SYN floods, so the split lets the first queue be long and cheap. A SYN flood is an attack that sends SYNs without ever finishing the handshake, so the server's queue fills with half-open connections.

Think of the two queues as a reception desk and a waiting room. The reception desk takes each new arrival and records their request, which costs little. The waiting room holds people whose paperwork is complete and who are waiting to be called in. If the doctor is slow, the waiting room fills, and new arrivals can no longer be seated. That is when the gateway starts to turn clients away.

Both lengths can be tuned. The accept queue is limited by the backlog argument to listen, and the kernel caps it at net.core.somaxconn. The listen man page says that since Linux 5.4 the default of that cap is 4096, and in earlier kernels it was 128. The SYN queue is limited by net.ipv4.tcp_max_syn_backlog. The tcp man page gives its default as 256, raised to 1024 on systems with at least 128 MB of memory. Systems Performance shows one production tuning with 1024 for somaxconn and 8192 for tcp_max_syn_backlog, and calls it a point-in-time example, not a recipe.

When the accept queue is full, SYN packets are dropped and later retransmitted by the client. The client sees this as slow connects, with a gap of seconds, then success or a timeout. Backlog drops and SYN retransmits are signs of host overload. The kernel counter documentation says that when the accept queue has no room the kernel drops the SYN and adds one to TcpExtListenOverflows. TcpExtListenDrops counts any packet the kernel drops on a listening socket. Both counters are cumulative, so you read them twice and compare the difference.

There is a switch that changes the client's view. The tcp man page describes tcp_abort_on_overflow, disabled by default, as enabling reset of connections when the service is too slow. A well-known Netflix tuning example sets it to 1. With it on, clients get a fast refusal instead of a silent retry. That is a policy choice. Fast failure is good when a load balancer can retry elsewhere, and bad for a client with no other option. A fast refusal tells the client to try somewhere else, and a silent drop makes the client wait and wonder.

Walk the deploy scenario from the start. A new version rolls out, and every instance restarts at about the same time. Each restarted process is slow for a while as its caches warm up, so the accept loop falls behind. Clients that arrive during that gap fill the waiting room. From outside you see slow connects that clear up on their own after a minute. That shape, a spike that heals by itself, is the signature of a backlog that absorbed a burst, and it is different from a permanent overload that keeps climbing.

The cure is rarely a bigger queue alone. A longer queue hides a slow application and adds waiting time, because each extra connection in the queue waits longer before anyone serves it. You find out why accept is slow, for example a single-threaded accept loop or a saturated CPU, and you raise the queue only to absorb short bursts.

When connects are slow, read the listener queue, then the overflow counters, then the application.

#### 5. TIME_WAIT and ephemeral ports

A different story. A service makes thousands of short calls per second to one downstream API, and after a while its calls fail with errors about addresses in use or time out on connect. The cause is port exhaustion, and the first reaction, to suspect the downstream API, is usually wrong.

Systems Performance explains the mechanism. A fully closed session enters TIME_WAIT so late packets are not mixed with a new session on the same ports. The state is typically held for about two minutes, though the same book later describes it as possibly 60 seconds, and the Linux fin timeout default in the tcp man page is 60 seconds. Which value applies depends on the kernel, so state your assumption aloud. The point of the state is safety. A late packet from an old session could otherwise be taken as part of a new one that happens to reuse the same ports.

A connection is identified by source address, source port, destination address and destination port. When a client talks to one server address and one port, only the source port can vary. That port comes from the ephemeral range, which is the pool of temporary port numbers the kernel hands out to outgoing connections. With 65,536 ports and a 60-second TIME_WAIT, a rate above 65,536 connections in 60 seconds can clash.

Think of it as a parking lot with a fixed number of spaces, where each departing car must keep its space reserved for a minute before anyone else can use it. Cars arriving faster than the lot can turn over will find it full, even though the road outside is clear. The lot is the port range, the reserved minute is TIME_WAIT, and the cars are connections.

Where do those bursts of short calls come from? Usually from a loop in the client that opens a new connection for every request, instead of reusing one. Each loop iteration leaves a TIME_WAIT behind, and the rate of iterations sets the rate at which the port budget drains. The sudden failure after a few minutes is what a steady drain looks like once the budget runs out. The fix is in that loop, and the server beside it is innocent.

The arithmetic is short. The code folder has it as a function.

| Input | Value | Source |
|---|---|---|
| Ports in the range 0 to 65535 | 65,536 | Systems Performance, Network |
| TIME_WAIT hold | 60 seconds | same chapter |
| Sustained safe rate | 65,536 / 60 = about 1,092 per second | worked here |
| Netflix range 10240 to 65535 | 55,296 ports, about 922 per second | worked here |

The real range on your host is smaller than 65,536 unless it was widened, and the default is set by net.ipv4.ip_local_port_range. The source did not fetch the default value, so read it with sysctl on the machine.

The usual fixes are reuse and recycle behavior in the kernel, more server IP addresses, or a low SO_LINGER time. SO_LINGER controls what happens to a socket when it closes, and a low value can cut the wait short but risks losing data that is still in transit. The tcp man page describes tcp_tw_reuse as allowing reuse of TIME_WAIT sockets "when it is safe from protocol viewpoint" and tells you not to change it without expert knowledge. The best fix is usually in the client. Use connection pooling and keep-alive so you do not open a fresh connection per request. A pool that keeps connections open turns thousands of closes into a handful, and the parking lot stops filling.

A useful check before any tuning is to count the TIME_WAIT rows per destination. If they all point at one address and port, the budget argument applies. If they are spread across many destinations, the budget is fine and the problem is somewhere else, such as a client that closes connections too early. The count separates the two cases in one command.

Do not say "TIME_WAIT is a bug". It is a safety feature, and the answer is to open fewer connections.

#### 6. Conntrack: the table that fills quietly

Another story. Pods on one node begin to lose new connections at random, while existing connections are fine. CPU is low and every service is healthy. Suspect the connection tracking table, because a full table fails quietly and leaves every existing flow untouched.

The Networking and Kubernetes book explains it in the Linux Networking chapter. Conntrack is part of Netfilter, the kernel's packet filtering framework. It tracks flows by a tuple of source address, source port, destination address, destination port and protocol, and it stores them in a hash table. A hash table is a lookup structure that finds an entry by computing a key, so each packet can be matched quickly. NAT depends on it, because the kernel has to remember which original address each reply belongs to. The book connects this to Kubernetes directly. Kube-proxy builds Service load balancing with iptables, and without connection tracking every packet would need to be mapped to the same backend, which cannot be done when the backend list changes.

The danger is that conntrack runs out of space for connection tracking, and new connections cannot be made. The maximum is read from /proc/sys/net/nf_conntrack_max and the hash table size from /sys/module/nf_conntrack/parameters/hashsize. The kernel documentation says nf_conntrack_count is the current number of allocated entries, and that the bucket count defaults to total memory divided by 16384, with a floor of 1024 and a ceiling of 262144. The same page lists the default established-state timeout as 432000 seconds, which is five days. So an idle but tracked flow can occupy a slot for a very long time unless something shortens it.

Picture a guest list with a hard cap. People already inside can keep talking and leave when they like, but the door stays shut for newcomers once the cap is reached. Nobody is hurt, the party looks fine, and yet every new guest is turned away. That is the failure a full conntrack table produces, and it is why the symptom is "new fail, old work".

You check it with two numbers and one division. The code below turns sysctl text into a percentage and a verdict.

```python
# code/part20/net06_conntrack_check.py
#!/usr/bin/env python3
"""Judge conntrack table pressure from sysctl-style text.
Input lines look like: net.netfilter.nf_conntrack_count = 31000
Exit code 2 when usage is at or above the alert fraction."""
import re, sys

def read_values(text):
    vals = {}
    for m in re.finditer(r"nf_conntrack_(count|max)\s*=\s*(\d+)", text):
        vals[m.group(1)] = int(m.group(2))
    return vals

def usage(text):
    v = read_values(text)
    if "count" not in v or "max" not in v or v["max"] == 0:
        raise ValueError("need nf_conntrack_count and nf_conntrack_max")
    return v["count"] / v["max"]

def verdict(frac, alert=0.8):
    if frac >= 1.0:
        return "FULL: no space left, new connections cannot be made"
    if frac >= alert:
        return "HOT: raise nf_conntrack_max or cut short-lived flows"
    return "ok"

if __name__ == "__main__":
    f = usage(sys.stdin.read())
    print(f"{f:.1%} {verdict(f)}")
    sys.exit(2 if f >= 0.8 else 0)
```

On a live host you run `conntrack -L` to list flows, and `conntrack -C` for the count. You may need to install the conntrack tool and load the nf_conntrack module. In the Ubuntu test container, started with `--cap-add NET_ADMIN`, the count stayed at 0 at first, because a fresh container namespace tracks nothing until a rule needs tracking. After one iptables rule that matches on connection state was added and a single curl request was made, the tools showed a real flow.

```text
$ conntrack -L
tcp      6 119 TIME_WAIT src=127.0.0.1 dst=127.0.0.1 sport=42460 dport=8000 src=127.0.0.1 dst=127.0.0.1 sport=8000 dport=42460 [ASSURED] mark=0 use=1
conntrack v1.4.8 (conntrack-tools): 1 flow entries have been shown.
$ sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max net.netfilter.nf_conntrack_tcp_timeout_established
net.netfilter.nf_conntrack_count = 1
net.netfilter.nf_conntrack_max = 262144
net.netfilter.nf_conntrack_tcp_timeout_established = 432000
```

The last number is 432,000 seconds, which is the five days the kernel documentation gives for the established timeout. The table could not be filled in the test container, which may not write that sysctl, and Docker refused to set it at start. So the full-table message in scenario 3 is the checker run on real values at 0.0 percent, and the full case stays a test with sample input.

Before you change anything, watch the count move. Take a reading, wait a little, and take another. If the count climbs toward the maximum and stays there, flows are arriving faster than they leave, and the table will fill. If the count rises and then falls back, the table is handling a burst, and the fix may be to wait for the burst to pass. The trend tells you which of the two problems you have, and it costs nothing to collect.

The fix has layers. Raise the maximum if memory allows. Reduce the number of short-lived flows through connection reuse. Look for a client that opens connections in a loop. And in Kubernetes, remember that every pod-to-Service flow passes through here on the node, so a busy node pays for every Service call its pods make.

For any "new connections fail, old ones work" symptom, compare conntrack count to max before you touch anything else.

#### 7. DNS failures and ndots in Kubernetes

An engineer reports that a pod's calls to an external API are slow, and sometimes fail, but pinging the IP is fast. That points to name resolution. The fix often hides in one line of a file, and the file is the one the pod reads before it asks anyone for an address.

How Linux Works describes the resolver. The C library follows rules in nsswitch.conf, often checks the hosts file first, then asks the name server found in resolv.conf. The search line defines rules for incomplete names. A name server cache such as systemd-resolved may sit in front. Each step is a place where time can go, and the slow step may not be the one you expect.

Kubernetes sets the pod's resolv.conf for you. The Kubernetes documentation on DNS for Services and Pods shows an example with the nameserver as the cluster DNS Service, a search line with the pod's namespace domain, the svc domain and the cluster domain, and `options ndots:5`. The docs note that a query for just a short name may be expanded using those search domains.

The ndots value is the number of dots below which a name is first tried with the search list. With ndots 5, a name like api.example.com has two dots, so the resolver tries it with each search suffix before it tries it as written. Each candidate costs an A query and an AAAA query. The script in the code folder lists the candidates and counts the cost.

```python
# code/part20/net06_resolv_ndots.py
#!/usr/bin/env python3
"""Show the lookups a resolver tries for a name, given a resolv.conf.
Rule (resolv.conf(5)): a name with at least ndots dots is tried as written
first, then with each search domain. A name with fewer dots tries the search
domains first, then as written. A trailing dot means absolute: no search.
Each candidate costs two queries (A and AAAA) in a dual-stack pod."""
import sys

def parse_conf(text):
    search, ndots = [], 1
    for line in text.splitlines():
        f = line.split()
        if not f:
            continue
        if f[0] == "search":
            search = f[1:]
        elif f[0] == "options":
            for o in f[1:]:
                if o.startswith("ndots:"):
                    ndots = int(o.split(":")[1])
    return search, ndots

def candidates(name, search, ndots):
    if name.endswith("."):
        return [name]
    expanded = [f"{name}.{d}" for d in search]
    if name.count(".") >= ndots:
        return [name] + expanded
    return expanded + [name]

def queries_until_hit(name, conf, answers):
    """Count queries sent until a candidate in `answers` is found."""
    search, ndots = parse_conf(conf)
    sent = 0
    for c in candidates(name, search, ndots):
        sent += 2          # A + AAAA
        if c in answers:
            break
    return sent

if __name__ == "__main__":
    conf = sys.stdin.read()
    s, n = parse_conf(conf)
    for c in candidates(sys.argv[1], s, n):
        print(c)
```

For api.example.com from the namespace ml, the script prints three suffixed names and then the real name. That is four candidates, or eight queries, for one useful answer. The cluster DNS topic in the Kubernetes material goes further into the problem and the fixes: a trailing dot on the name, a lower ndots through dnsConfig, and NodeLocal DNSCache.

The Networking and Kubernetes book adds that CoreDNS has an Autopath feature that does the search work on the server side, at the cost of more CoreDNS memory. It also lists the limits: at most three name server addresses and at most six search domains in a pod.

The trailing dot works because it tells the resolver the name is already complete. A name that ends in a dot is absolute, so the search list is skipped and only one query is sent per record type. That is why the fix in the scenario is a one-character change in the configuration rather than a new component. The cost is that the name must be written with the dot, so a config that is shared with other tools needs a check.

A quick way to see the search cost without writing code is to time two lookups from the pod. Look up the short name, then the same name with a trailing dot. If the second is much faster, the search list is doing the work. The difference is the cost you are paying on every call, and it adds up across a busy service.

Debug in this order. First read resolv.conf inside the pod. Then look up a name with the short and the full form. Then check whether CoreDNS pods are running and whether queries are slow or failing. The Kubernetes debug guide itself uses this ladder: `nslookup hostnames`, then `nslookup hostnames.default`, then the full `hostnames.default.svc.cluster.local`, and the first one that fails shows where to look.

When names are slow, count the lookups a single call causes before you blame CoreDNS capacity. Often the server is fine, and the client is asking eight questions where one would do.

#### 8. MTU and path MTU black holes

The oddest bug in this list: small requests work, large responses hang. A health check passes. A long answer stalls forever. This is the signature of a path MTU black hole, and it is confusing because every simple test looks green. The handshake and the health check are small, so they pass, and the first big packet is the only one that disappears.

Systems Performance describes the cause. Packet size is limited by the interface MTU, usually 1,500 bytes on Ethernet. MTU stands for maximum transmission unit, the largest packet a link will carry. Devices that cannot carry a larger packet either fragment it or send an ICMP can't-fragment message. The book says that some firewalls were configured to block all ICMP after ping-of-death attacks, which "prevents the helpful can't fragment messages from reaching the sender and causes network packets to be silently dropped once their packet size increases beyond 1,500."

The networking book, in the chapter on higher layer transports, explains Path MTU Discovery. The sender learns the smallest MTU on the path, and the learning relies on the ICMP packet-too-big reply. The book calls the assumption that this works on large public networks "a fairly bad assumption". So the handshake, with tiny packets, succeeds. The first full-size data packet vanishes. Nothing tells the sender why.

Tunnels cause this inside your own platform. A tunnel wraps one packet inside another, and the wrapper takes up room. The overlay network topic in the networking volume says VXLAN adds 50 bytes, so a 1,500-byte underlay leaves 1,450 for the pod. If the pod's MTU is still 1,500, full-size packets exceed the tunnel. The sender thinks the path can carry them, the tunnel cannot, and the packet is dropped.

The script below does the arithmetic. Headers are 20 bytes for IPv4, 20 for TCP and 8 for ICMP, so the largest TCP payload at MTU 1,500 is 1,460, and the largest ping payload is 1,472.

```python
# code/part20/net06_mtu_math.py
#!/usr/bin/env python3
"""MTU, MSS and ping-size arithmetic for black-hole debugging.
Header sizes: IPv4 20, TCP 20 (no options), ICMP 8. VXLAN adds 50 bytes
(networking volume, overlay topic). ping -s sets only the ICMP payload."""
IP, TCP, ICMP = 20, 20, 8

def inner_mtu(link_mtu, overhead=0):
    return link_mtu - overhead

def tcp_mss(mtu):
    return mtu - IP - TCP

def ping_payload_for(mtu):
    """Largest `ping -M do -s N` that fits without fragmenting."""
    return mtu - IP - ICMP

def blackhole_risk(path_mtu, sender_mtu, icmp_frag_needed_arrives):
    """A DF packet that is too big is dropped. Only the ICMP message lets
    the sender shrink. If ICMP is filtered, small packets pass, big ones hang."""
    if sender_mtu <= path_mtu:
        return "fits"
    return "shrinks via PMTUD" if icmp_frag_needed_arrives else "BLACK HOLE"

if __name__ == "__main__":
    for mtu in (1500, 1450, 9000):
        print(mtu, "mss", tcp_mss(mtu), "ping -s", ping_payload_for(mtu))
```

To test a path, send pings of a chosen size with the do-not-fragment flag set. At MTU 1,500 you would try `ping -M do -s 1472 host` and, if it fails, step down. The do-not-fragment flag tells every router on the path to drop the packet rather than split it, so the answer tells you exactly what fits. The ping command line is the Linux iputils form. It was run in the test container against a dummy interface set to MTU 1,450, which needs `--cap-add NET_ADMIN`. The oversize probe failed at once on the sender with the message below, and the probe sized for 1,450 was sent.

```text
$ ping -c1 -W1 -M do -s 1472 10.9.0.2
PING 10.9.0.2 (10.9.0.2) 1472(1500) bytes of data.
ping: local error: message too long, mtu=1450
$ ping -c1 -W1 -M do -s 1422 10.9.0.2
PING 10.9.0.2 (10.9.0.2) 1422(1450) bytes of data.
```

The second probe got no reply only because the dummy interface has no peer. The point is where the error comes from. This one is local. On a real overlay the same step shows up as a missing reply or an ICMP packet-too-big message from a router on the path. The book says a default ping sends 56 bytes of payload, which is 84 bytes with headers, and that matches the numbers above.

Here is the sequence the sender goes through, in plain steps. It sends a full-size packet with the do-not-fragment bit set. A router whose link is too small drops that packet and returns an ICMP message that says the packet was too big and names the largest size it can carry. The sender reads that message, lowers its size, and tries again. If the ICMP message is filtered somewhere, the sender never hears it. It keeps sending full-size packets that vanish, and the connection looks frozen. Small packets never trigger the problem, which is why the handshake and the health check both pass.

The fixes are to repair ICMP filtering, to set the right MTU on the tunnel interface, or to clamp the TCP maximum segment size so endpoints never send more than fits. Say which you prefer and why. Fixing ICMP is cleanest, because it lets every path learn its own limit. Clamping is a practical bandage when you do not own the whole path, because it works even when the ICMP messages never arrive.

When small works and large hangs, test packet size before you test anything exotic. Write down the largest size that passes and the smallest that fails, because that pair is the evidence you will hand to the network team, and it tells them exactly where to look.

#### 9. Retransmits and reading tcpdump

At some point the interviewer says "show me on the wire". You need to read a capture, not just run one. A capture is a record of each packet that crossed an interface, and reading it is where the story of a fault becomes visible. The counters tell you that something went wrong, and the capture tells you what happened, packet by packet.

Systems Performance shows both the capture and the read. You write packets to a file with `tcpdump -i eth4 -w /tmp/out.tcpdump`, then read them with `tcpdump -nr /tmp/out.tcpdump`. The `-n` flag skips name lookups. The book warns that capture is expensive in CPU and storage, that the kernel may drop packets when the rate is high, and that you should use it for short periods. Filters run in the kernel using BPF, so a tight filter lowers the cost, because the kernel discards the packets you do not need before they reach tcpdump. A safe capture starts with a host and port filter, runs for a short and fixed time, and writes to a file on a disk with room. Stopping the capture as soon as you have the failing exchange is part of the discipline, because a long capture on a busy host can hurt the very service you are trying to help.

A line has a time, source and destination with ports, flags, sequence range, acknowledgement, window and length. The flags you meet most: S is a SYN, S. is a SYN-ACK, P. is a push with data and an ack, a single dot is a pure ack, F is a FIN and R is a reset. Read the flags first, because they tell you the stage of the conversation at a glance.

The signals to look for:

- A SYN repeated several times with no SYN-ACK. The packet or its answer is dropped, or the queue is full.
- The same sequence range sent twice. That is a retransmit.
- An R flag arriving. Someone destroyed the connection.
- Data packets of full size sent but never acked, while small ones pass. That points to MTU.

The book describes two ways TCP retransmits. A timer-based retransmit waits for the retransmit timeout, which on Linux is at least 200 ms for the first retransmit and doubles on later ones. A fast retransmit starts after duplicate acknowledgements and does not wait for the timer. Tail loss probe sends an extra packet to catch loss of the last segment. Many timer retransmits mean packets are vanishing without any later traffic to trigger the faster path. The gap between two copies of the same segment tells you which mechanism ran.

Counters give you the same story without a capture. The nstat and netstat -s output contains lines such as segments retransmitted, and TCPSynRetrans, which can be caused by the remote endpoint dropping SYNs from a full listen backlog. For per-event tracing, tcpretrans helps. A high rate in the ESTABLISHED state can point to an external network problem, while a high rate in SYN_SENT can point to an overloaded server application. The counter tells you where to look, and the capture tells you why.

The parser below reads tcpdump text and finds repeated segments and unanswered SYNs. Its fixture combines lines that follow the standard output format with synthetic lines.

```python
# code/part20/net06_tcpdump_reader.py
#!/usr/bin/env python3
"""Read `tcpdump -nn` text lines: find retransmitted data and unanswered SYNs.
A retransmit here means the same flow sent the same seq range twice.
Line shape (Systems Performance ch 10):
  01:20:46.769073 IP 10.2.203.2.22 > 10.2.0.2.33771: Flags [P.], seq 1:193, ack 5, win 132, length 192"""
import re, sys

LINE = re.compile(r"IP (\S+) > (\S+?): Flags \[([^\]]+)\](?:, seq (\d+)(?::(\d+))?)?.*length (\d+)")

def parse(text):
    out = []
    for ln in text.splitlines():
        m = LINE.search(ln)
        if m:
            src, dst, flags, s1, s2, ln_ = m.groups()
            out.append({"src": src, "dst": dst, "flags": flags,
                        "seq": int(s1) if s1 else None, "len": int(ln_)})
    return out

def retransmits(pkts):
    seen, dup = set(), []
    for p in pkts:
        if p["len"] > 0 and p["seq"] is not None:
            key = (p["src"], p["dst"], p["seq"], p["len"])
            if key in seen:
                dup.append(key)
            seen.add(key)
    return dup

def unanswered_syns(pkts):
    """SYN (flags exactly 'S') whose reverse flow never shows 'S.'"""
    answered = {(p["dst"], p["src"]) for p in pkts if p["flags"] == "S."}
    syns = [p for p in pkts if p["flags"] == "S"]
    return [(p["src"], p["dst"]) for p in syns if (p["src"], p["dst"]) not in answered]

if __name__ == "__main__":
    pk = parse(sys.stdin.read())
    print("retransmits:", retransmits(pk))
    print("unanswered SYN:", unanswered_syns(pk))
```

Name the signal before you name the fault. "I see the same sequence range twice, so this is a retransmit, and the gap is 300 ms, so it was timer driven." That sentence does three things in order. It names what was seen, it names what that means, and it says what evidence supports the claim.

#### 10. TLS handshake failures

A new client cannot connect to the endpoint over HTTPS, but a plain TCP connect works. The TCP handshake is fine, so the fault is in the layer above it. TLS is the encryption layer that runs on top of TCP, and it has its own handshake, certificates and names. A fault can sit there while the socket looks perfectly healthy.

The TLS and certificates topic in the networking volume covers the details, so here the failures are only sorted by what you see. The command for a quick view is `openssl s_client -connect host:443 -servername host`. The servername flag sets SNI, the name the client asks for, which matters when one address serves many names. The test used a local server started with `openssl s_server` and a self-signed certificate. Four results are worth knowing by sight.

| Situation | What `s_client` printed |
|---|---|
| Good handshake with the certificate trusted and the right name | `New, TLSv1.3, Cipher is TLS_AES_256_GCM_SHA384` and `Verification: OK` |
| Server name does not match | `Verification error: hostname mismatch`, return code 62 |
| Certificate not trusted | `verify error:num=18:self-signed certificate`, return code 18 |
| Closed port | `connect:errno=111`, the refused case from item 1 above |

A client that speaks plain HTTP to the TLS port got no answer at all. `curl -sS https://127.0.0.1:8443/` said `SSL certificate problem: self-signed certificate`. An OpenSSL client pointed at a plain HTTP port printed `wrong version number` and `no peer certificate available`. The messages depend on the version. These came from OpenSSL 3.0.13 in Ubuntu 24.04.

Ask where the failure occurs. If it occurs at connect, it is not TLS at all. If the server sends an alert straight after the hello, suspect a protocol or cipher mismatch, or a wrong SNI. If the handshake completes but the client rejects the certificate, suspect expiry, an incomplete chain, a name that does not match, or a client clock that is wrong. If the failure appears only after hours, suspect a rotated certificate that a long-lived process never reloaded. This last one matters for a platform with long-lived gateway pods. These are general TLS causes, and the exact messages differ per client library, so read the message and do not guess.

A small example shows the split. Suppose the TCP connect succeeds, and the TLS handshake then fails with a hostname mismatch. You now know that the path, the port and the listener are fine. The fault is the name the client asks for, or the certificate the server presents for that name. The next command checks the certificate's names against the name you typed, and the search has narrowed to one object.

Separate the TCP result from the TLS result first, and then name the failing step.

#### 11. Idle timeouts and keepalive, the streaming problem

Now the question from the start of the chapter. A token stream starts well, runs for about a minute, and then stops in the middle of an answer. The client sees the connection end. The model server logs show nothing wrong, and the GPUs are busy with other requests. This is the most important item for an inference platform, because streaming is one of the main ways chat answers reach a user, and a stream that dies at a fixed moment is a classic symptom.

Think of a streaming connection as a radio channel that a network device watches on a timer. If nobody speaks on it for a while, the device closes the channel to free the frequency for other callers. Nobody on either end was told. The next time someone presses the button, the channel is simply gone. Heartbeats are the regular short messages that keep the channel marked as in use.

An LLM response may produce no bytes for a long time, for example while a long prompt is being processed before the first token. Between tokens the gap can also be long under load. A load balancer, a NAT gateway or a firewall in the path keeps a table of flows. If a flow sends nothing for longer than that device's idle timeout, the device forgets it. The next packet then meets either a reset or silence, and the stream breaks. The server never sent an error, because from its side the connection was healthy.

The tcp man page gives the Linux defaults for TCP keepalive. The time before probes begin is 7200 seconds. The interval is 75 seconds and the probe count is 9. Probes are sent only when the SO_KEEPALIVE socket option is on. So with defaults, a connection would be silent for two hours before a probe, which is far too late for a device with a short idle timeout. Systems Performance mentions the same long keepalive timer on ESTABLISHED. The conntrack idle timeout for established flows is 432000 seconds on Linux by default, so the shorter limit is normally set by a cloud or hardware device, not by Linux conntrack.

The rule is simple. Make some bytes flow more often than the shortest idle timeout on the whole path. Two ways exist. Set TCP keepalive on the sockets with a short time. Or send application heartbeats, such as an SSE comment line or an empty chunk, every few seconds. Application heartbeats also survive proxies that do not forward TCP keepalives, so they are the safer choice for HTTP streaming. Which devices sit in your path, and what their idle timeouts are, is a fact you must look up in their documentation. The source did not fetch any vendor value, and Nebius has not published its balancer settings. So the right interview answer is to say that you would find the lowest idle timeout and set the heartbeat below it with margin.

The demo in the code folder shows the whole behavior on one machine. A small server plays the middlebox and closes a connection idle for 0.6 seconds. One client stays silent and its writes fail with a broken pipe. The other sends a ping every 0.3 seconds and stays alive.

```python
# code/part20/net06_idle_reset_demo.py
#!/usr/bin/env python3
"""Idle-timeout demo: a middlebox forgets an idle connection, then resets it.
Localhost only. The 'middlebox' is a small server that closes any connection
idle for IDLE seconds, like a load balancer idle timeout. A streaming client
that stays silent longer than IDLE loses the stream. A client that sends a
heartbeat every IDLE/2 seconds keeps it."""
import socket, threading, time

IDLE = 0.6

def middlebox(srv, log):
    srv.settimeout(5)
    conn, _ = srv.accept()
    conn.settimeout(IDLE)
    while True:
        try:
            if not conn.recv(64):
                log.append("peer closed"); break
        except socket.timeout:
            log.append("idle timeout, closing")
            conn.close(); break

def client(heartbeat, quiet_for):
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(1)
    log = []
    t = threading.Thread(target=middlebox, args=(srv, log)); t.start()
    c = socket.create_connection(srv.getsockname())
    end = time.time() + quiet_for
    while time.time() < end:
        if heartbeat:
            c.sendall(b"ping")
        time.sleep(IDLE / 2)
    try:
        c.sendall(b"token")      # first write after the close may succeed
        time.sleep(0.1)
        c.sendall(b"token")      # second write sees the reset or broken pipe
        outcome = "still alive"
    except OSError as e:
        outcome = type(e).__name__
    c.close(); t.join(); srv.close()
    return outcome, log

if __name__ == "__main__":
    print("silent  :", client(heartbeat=False, quiet_for=IDLE * 2))
    print("heartbeat:", client(heartbeat=True, quiet_for=IDLE * 2))
```

There is a second stream killer: timeouts that are not idle timeouts. A proxy may have a maximum total request duration, or a read timeout that counts the gap before the first byte. Those need different settings. A heartbeat does not extend a hard total-duration limit, because the limit counts the whole request no matter how many bytes move. A stream can be healthy every second and still be cut at a fixed total time.

For a streaming symptom that fails at a constant time, find which timer in the path has that value.

#### 12. The Kubernetes Service path

Last story. A pod cannot reach a Service by name, or it can but the calls go nowhere. In Kubernetes there are more hops than on a plain host, so the half-split matters more. Each hop is a place where the request can be sent to the wrong address, dropped or rejected, and the error message seldom says which hop failed.

The Kubernetes debug guide gives an order that you can recite. First confirm that the pods themselves work, by calling a pod IP and the pod port directly from another pod. Then check that the Service exists, because without it the lookup fails with `Name or service not known`. Then check DNS with the short, namespaced and full names. Then check that the Service has endpoints. The guide's command is `kubectl get endpointslices -l kubernetes.io/service-name=hostnames`, and it says that if the ENDPOINTS column is `<none>` you should check that the Service's selector matches the pods' labels. Then check the ports. The guide asks whether the Service port is listed, whether the targetPort is correct for the pods, whether a numeric or a string value was meant, and whether a named port has a match.

Then you look at kube-proxy. In iptables mode, each Service port should have one rule in the KUBE-SERVICES chain and one KUBE-SVC chain, and each endpoint should have a KUBE-SEP chain. You see them with `iptables-save | grep hostnames`. In IPVS mode you use `ipvsadm -ln`. The kube-proxy log should include a line saying which proxier is in use. The Kubernetes Service topic explains how a Service becomes those rules, and the NetworkPolicy topic covers the same netfilter machinery.

The script `net06_k8s_service_path.sh` runs the read-only part of this ladder with kubectl. It does not change anything. It was syntax checked but not run, because there is no cluster here.

A hint about how this meets conntrack. The Networking and Kubernetes book states that the Service load balancing by iptables depends on connection tracking. So an exhausted table shows up as Service flakiness even though the rules are right. A pod that works for some calls and fails for others may be a conntrack problem wearing a Service disguise. Also check whether the failing calls share a source node. Pods on one node share that node's table, so a pattern tied to a node points at the table rather than the Service.

The endpoint step is the one that surprises people most. A Service can exist, resolve and show a correct port, and still have zero endpoints, because its selector labels do not match the pods. The listing shows `<none>` in the ENDPOINTS column, and the fix is a label change, not a network change. Reading that column first saves a long detour through the rules.

When a Service fails, confirm in order: pod, Service, DNS, endpoints, ports, kube-proxy rules, and then conntrack.

### How to answer out loud

The five answers below are the ones to rehearse. Each one follows the same shape. You name the signal, you state the mechanism in a sentence, you give the test, and you name the trade-off. Practise them until the order feels natural, because the interviewer will judge your reasoning as much as the facts.

#### Question 1. "A connect fails. Walk me through it."

Speak in this order. Ask for the exact error: refused, timeout or reset. Say what each means in one sentence. Pick the half-split test: from a host on the same network, can I connect to the port? Then run `ss -ltn` on the target to see whether anything listens and on which address. Name two follow-ups: a listener bound to 127.0.0.1 only, and a full accept queue. Expect to be asked how a full queue differs from a closed port. The answer is that a full queue can cause timeouts with SYN retransmits, while a closed port gives an immediate refusal.

#### Question 2. "Users see slow connects at peak, CPU is fine."

Say that slow connect with seconds of delay is the signature of a dropped SYN retransmitted after the timer. State the two queues. Check Recv-Q against Send-Q on the listener, then the ListenOverflows counter, then why accept is slow. Name the trade-off of enlarging the backlog, which is more hidden waiting. Name the other trade-off, tcp_abort_on_overflow, which turns silent retries into fast refusals.

#### Question 3. "Thousands of TIME_WAIT sockets. Is that a problem?"

Say no by itself. It is a safety state. It becomes a problem when one client opens connections to one destination faster than the ephemeral range divided by the hold time. State the calculation: ports in range divided by 60 seconds. Name the cure order: pool connections, then widen the range, then more destination addresses, and last the reuse setting with caution.

#### Question 4. "Large responses hang, small ones are fine."

Say path MTU black hole. Explain that ICMP packet-too-big is the signal, that filtering it leaves the sender blind, and that an overlay takes 50 bytes. Show the arithmetic, 1,500 minus 50 is 1,450. Describe the test with the do-not-fragment ping at sizes around the suspected limit. Offer the fixes in your order of preference.

#### Question 5. "The stream drops after about 60 seconds."

Say the constant time points to a timer. List the timers in the path: client, ingress proxy, cloud balancer, gateway, server. Say that Linux keepalive defaults start probing at 7200 seconds, which is too late. Propose application heartbeats below the shortest idle timeout with margin, and keepalive on the sockets as a second layer. Say you would confirm with a capture that shows a reset or silence at the failure time. Expect the follow-up "how do you know which device did it?" and answer with a capture on both sides of the suspect hop.

### Worked scenarios

Every scenario below is a short broken system. The scripts that produced the outputs are not included in this study chapter. They were safe: localhost only and read-only. The demos need no root. Every scenario ran in an Ubuntu 24.04 container on Linux kernel 6.18.37, and the outputs below are from there. Each one follows the same path: a problem, the reasoning that points at a cause, the commands that test it, and the answer.

#### Scenario 1: the full accept queue

##### Problem

A gateway listens on port 8000. During bursts some clients wait seconds to connect and a few time out. CPU is low.

##### Reasoning

Slow connects with gaps of seconds suggest SYN retransmits. Retransmits suggest the listener's queue is full, because SYNs are dropped when the backlog is full. So look at the queue, not the network. The low CPU is a hint too. A server that is not busy but is not accepting has a slow accept loop, not a slow processor.

##### Commands

On a Linux host you run `ss -ltn` and read the listener row. A row like `LISTEN 129 128 0.0.0.0:8000` means the queue is over its limit of 128. Then `nstat -az TcpExtListenOverflows TcpExtListenDrops` shows whether the kernel counted drops. The snapshot script `net06_linux_net_snapshot.sh` collects these. Here is the real result of the demo below with backlog 5 and ten clients, sampled while the server held the queue full.

```text
$ python3 net06_accept_queue_demo.py 5 10 4
backlog=5 results=['connected', 'connected', 'connected', 'connected', 'connected', 'connected', 'timeout', 'timeout', 'timeout', 'timeout']
$ ss -ltn          (from a second shell, during the hold)
State  Recv-Q Send-Q Local Address:Port  Peer Address:PortProcess
LISTEN 6      5          127.0.0.1:39459      0.0.0.0:*
$ ss -tn state syn-sent
Recv-Q Send-Q Local Address:Port  Peer Address:Port Process
0      1          127.0.0.1:54448    127.0.0.1:39459
$ nstat -az TcpExtListenOverflows TcpExtListenDrops
TcpExtListenOverflows           8                  0.0
TcpExtListenDrops               8                  0.0
```

Backlog 5 let six connections in, so the rule is the limit plus one. The listener row reads 6 and 5, the four late clients sit in SYN-SENT, and both counters rose. Each late client sent its SYN again about once a second. In a separate run, a `listen(1)` socket was held full and let `nc -w 5` try to connect. A loopback capture showed the SYN from one source port repeating at intervals of 1.02 seconds, four more times, and `nstat` counted four `TcpExtTCPSynRetrans`. That is not the doubling you may remember. The kernel documentation for `tcp_syn_linear_timeouts`, default 4 on this kernel, says the first four retries use a linear one second timeout, and doubling starts after that.

The demo reproduces the effect in Python.

```python
# code/part20/net06_accept_queue_demo.py
#!/usr/bin/env python3
"""Accept-queue overflow demo. Localhost only, no root, finishes in seconds.
A server calls listen(backlog) but never calls accept(). Clients then connect.
Linux: the first backlog+1 connects succeed, the rest time out (SYN dropped).
Other kernels differ (macOS did not enforce a tiny backlog), so the demo
prints what it saw. An optional third argument holds the sockets open for
that many seconds, so you can run ss -ltn and nstat from a second shell."""
import socket, sys, time

def classify(port, timeout):
    c = socket.socket()
    c.settimeout(timeout)
    try:
        c.connect(("127.0.0.1", port))
        return c, "connected"
    except socket.timeout:
        c.close()
        return None, "timeout"
    except ConnectionRefusedError:
        c.close()
        return None, "refused"
    except ConnectionResetError:
        c.close()
        return None, "reset"

def run(backlog=1, clients=6, timeout=1.0, hold=0.0):
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(backlog)          # never accept(): queue fills and stays full
    port = srv.getsockname()[1]
    held, results = [], []
    for i in range(clients):
        sock, outcome = classify(port, timeout)
        results.append(outcome)
        if sock:
            held.append(sock)
    time.sleep(hold)
    for s in held:
        s.close()
    srv.close()
    return results

if __name__ == "__main__":
    backlog = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    clients = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    hold = float(sys.argv[3]) if len(sys.argv) > 3 else 0.0
    res = run(backlog, clients, hold=hold)
    print(f"backlog={backlog} results={res}")
    print("connected:", res.count("connected"), "timeout:", res.count("timeout"),
          "refused:", res.count("refused"), "reset:", res.count("reset"))
```

##### What the run showed

On Linux with backlog 1 and six clients, the run printed `connected: 2 timeout: 4`. With backlog 5 and six clients it printed `connected: 6`, as in the capture above. So Linux admits the backlog plus one and times out the rest. An earlier run of this demo on a Mac printed `connected: 6` for backlog 1, and once a connection reset. So macOS does not enforce a tiny backlog the way Linux does. Do not present the Mac result as Linux behavior.

##### Answer

The accept loop is too slow, so the queue overflows. Find out why accept is slow, then size the queue for bursts, and decide whether fast refusal with tcp_abort_on_overflow suits your clients.

#### Scenario 2: ports run out

##### Problem

A service calls one API at a high rate. After a few minutes calls fail. `ss -tan` shows tens of thousands of TIME-WAIT rows to one address and port.

##### Reasoning

All those rows share a destination, so only the source port varies. The budget is the range size divided by the hold time. If the call rate is above that budget, the ports run out no matter how fast the server is, and the fix lives in the client.

##### Commands

`ss -tan | awk 'NR>1 {c[$1]++} END {for (s in c) print s, c[s]}'` gives counts by state. Then `sysctl net.ipv4.ip_local_port_range` reads the range. The parser in the core ideas, item 3, gives counts, and its port budget function gives the rate: 55,296 ports over 60 seconds is about 922 connects per second for the Netflix range. Both the counting and the budget function were tested with pytest, and the parser was run on real `ss -tan` output in the container, where it counted the states and named the full listener. The default range on this kernel, read with `sysctl`, is 32768 to 60999. That is 28,232 ports, so about 470 connects per second over 60 seconds. The Netflix range gives the larger 922. Read the range on your own host before you quote a number.

##### Answer

If the call rate is above the budget, the client must reuse connections. Pooling with keep-alive removes the problem. Widening the range raises the budget a little. Several destination addresses multiply it.

#### Scenario 3: conntrack is full

##### Problem

On one node, new connections to Services fail while established ones work. Pods are healthy.

##### Reasoning

New flows need a table slot, and old flows already have theirs. That pattern matches a full table. The healthy pods rule out the application, and the working old flows rule out the network path, so the table is the remaining suspect.

##### Commands

On the node, read the two sysctl values and pipe them to the checker.

```bash
sysctl net.netfilter.nf_conntrack_count net.netfilter.nf_conntrack_max | python3 net06_conntrack_check.py
```

The full case prints a line such as `100.0% FULL: no space left, new connections cannot be made`, with exit code 2. Feeding the checker a sample of equal count and max prints that line. On the real container values it printed `0.0% ok`. The sysctl commands ran, and their output is shown in item 6 above.

##### Answer

Confirm usage, find which clients create the flows, cut short-lived flows by reuse, and raise the maximum with an eye on memory. Remember the established timeout default of five days when you look for stale entries.

#### Scenario 4: the slow external call in a pod

##### Problem

A pod in namespace ml calls api.example.com. Calls are slow, and CoreDNS shows a high query rate.

##### Reasoning

The name has two dots and ndots is 5. So the resolver tries three suffixed names first. Each of those misses costs a query, and the real name comes last. The slowness is in the lookups, not in the API.

##### Commands

Inside the pod, `cat /etc/resolv.conf` shows the search list and ndots. Then pipe a copy to the script:

```bash
printf 'search ml.svc.cluster.local svc.cluster.local cluster.local\noptions ndots:5\n' | python3 net06_resolv_ndots.py api.example.com
```

Run in the Linux container, it printed the three suffixed names and then `api.example.com`. The container's own `/etc/resolv.conf` came from Docker and has no search list or ndots line, so the sample stands in for a pod. The test suite checks that the cost is eight queries for the unsuffixed hit and two with a trailing dot.

##### Answer

Use the fully qualified name with a trailing dot in configuration, or set a lower ndots in the pod's dnsConfig, or add NodeLocal DNSCache. Do not start by scaling CoreDNS, because that treats the symptom.

#### Scenario 5: large responses hang over an overlay

##### Problem

Pod to pod requests under a kilobyte work. A response of a few hundred kilobytes stalls. A capture on the sender shows full-size data packets repeated with growing gaps.

##### Reasoning

Handshakes use small packets, so they pass. Full packets of 1,500 bytes exceed a VXLAN tunnel path whose pod MTU should be 1,450. The growing gaps say the sender is retrying, and the retries are not getting through, so the failure is the size, not the rate.

##### Commands

`ip link show` on the pod interface shows its mtu. Then the capture reader finds repeats:

```bash
tcpdump -nn -r capture.pcap | python3 net06_tcpdump_reader.py
```

The reader was run on a real `tcpdump -nn` capture taken on loopback during the accept queue demo. It printed `retransmits: []`, because those were SYN retries and the reader looks for repeated data segments. It listed the three SYNs that never got an answer under `unanswered SYN`. The data retransmit case was tested only on fixture text. The MTU math script prints the sizes to test: 1,450 gives a TCP payload of 1,410 and a ping payload of 1,422.

##### Answer

Set the pod and tunnel MTU to the underlay MTU minus 50, or use a jumbo underlay, or clamp the maximum segment size. Check that ICMP packet-too-big can pass.

#### Scenario 6: the stream that dies at one minute

##### Problem

Streaming completions stop after roughly the same time for some clients. Server logs show no error.

##### Reasoning

A constant time implies a timer. A silent stage, such as waiting for the first token, can exceed a middlebox's idle timeout. The server logs are clean because the server never saw anything wrong. The middlebox forgot the flow, and only the next write revealed it.

##### Commands

Run the demo.

```bash
python3 code/part20/net06_idle_reset_demo.py
```

The silent client ended with `BrokenPipeError` after the middlebox logged an idle timeout. The heartbeat client reported `still alive`. A capture with `tcpdump -i lo -nn` shows something the code comment does not say. The demo's middlebox closes politely, so the capture shows a FIN from the server, then the client's ACK. Silence follows. The client's next write, 0.6 seconds later, is answered with `Flags [R]`, a reset, from the server. So the reset appears only when the client speaks again.

```text
20:52:02.458899 IP 127.0.0.1.33653 > 127.0.0.1.56856: Flags [F.], seq 1, ack 1, ...
20:52:02.460148 IP 127.0.0.1.56856 > 127.0.0.1.33653: Flags [.], ack 2, ...
20:52:03.058692 IP 127.0.0.1.56856 > 127.0.0.1.33653: Flags [P.], seq 1:6, ack 2, ..., length 5
20:52:03.058700 IP 127.0.0.1.33653 > 127.0.0.1.56856: Flags [R], seq 1744103780, win 0, length 0
```

A real middlebox that silently drops its state sends nothing at the idle moment and the same reset when the next packet arrives. That is why a client sees the failure only at its next write. On the real path you would find the timer with captures on both sides of each suspect device and note which side sends the first reset.

##### Answer

Heartbeats below the lowest idle timeout, keepalive on the sockets as a second layer, and a check that no hard total-duration limit applies. Add an alert on streams that end without a finish reason, tying this to the latency topic.

### Drill questions

Answer these without notes, then open the answers. Say each answer aloud first, as you would in the room, and only then check it.

<details><summary>1. What does connection refused mean, and what does it not mean?</summary>

It means a host answered the first packet and rejected it, normally because nothing listens on that port. It does not mean the path is broken. The host is up and reachable, and the problem is the service or its bind address.

</details>

<details><summary>2. What does a connect timeout tell you, and how long does Linux try by default?</summary>

Nobody answered, so a packet or its reply was dropped, or a queue was full. With the default of 6 SYN retries, the tcp man page puts the total at about 127 seconds.

</details>

<details><summary>3. On a LISTEN socket in ss, what do Recv-Q and Send-Q show, and when is it a problem?</summary>

On Linux, Recv-Q is the number of connections waiting to be accepted and Send-Q is the limit. It is a problem when Recv-Q reaches Send-Q, since new connections are then dropped. On the tested kernel a full listener read one above the limit, `LISTEN 6 5`. The kernel source for ss fills these two numbers from the accept queue length and its limit.

</details>

<details><summary>4. Name the two queues for incoming connections and the settings that cap them.</summary>

The SYN backlog holds half-open connections and is capped by tcp_max_syn_backlog. The accept queue holds established connections awaiting accept, and it is capped by the listen backlog argument and net.core.somaxconn. Since Linux 5.4 the somaxconn default is 4096, before that 128.

</details>

<details><summary>5. Many CLOSE-WAIT sockets. Who is at fault?</summary>

Your own application. The peer has closed, and the program has not called close on its side. Look for leaked connections or unclosed response bodies.

</details>

<details><summary>6. How fast can a client open new connections to one server address and port before TIME_WAIT exhausts its ports?</summary>

The number of ports in the ephemeral range divided by the TIME_WAIT hold time. With 65,536 ports and 60 seconds, about 1,092 per second. With the range 10240 to 65535, about 922 per second.

</details>

<details><summary>7. A pod's resolv.conf has ndots 5. How many queries does api.example.com cost with three search domains, and how do you cut it?</summary>

It tries the three suffixed names first, then the real name. That is four candidates, and with A and AAAA queries, eight. Cut it with a trailing dot, a lower ndots in dnsConfig, or a node-local DNS cache.

</details>

<details><summary>8. Small requests work and large responses hang. What is your first suspect and your test?</summary>

A path MTU black hole, where ICMP packet-too-big is filtered or an overlay lowered the real MTU. Test with a do-not-fragment ping at sizes near the limit, such as a payload of 1,472 for a 1,500 MTU.

</details>

<details><summary>9. Why does a default Linux keepalive not protect a streaming connection from a balancer idle timeout?</summary>

The default time before the first probe is 7200 seconds, and probes need SO_KEEPALIVE. A balancer idle timeout is much shorter. You need application heartbeats or short keepalive settings below the shortest idle timeout on the path.

</details>

<details><summary>10. A Service has no response. List your checks in order.</summary>

Pods work when called by pod IP and port. Service exists. DNS resolves the short and full names. Endpoint slices list endpoints. Ports and targetPort are right. Kube-proxy rules exist, in iptables or IPVS. Then conntrack usage and network policy.

</details>

### Common mistakes and weak answers

- Saying "the network is down" without asking which error occurred. Say what refused, timeout and reset each mean, then pick a test. The error text is free evidence, and skipping it wastes the first minute.
- Running tcpdump on a busy host without a filter. Say that capture costs CPU and storage and can drop packets, so you filter in the kernel and capture briefly.
- Raising somaxconn as the only fix for slow connects. Say you would find why accept is slow, since a deeper queue only hides it.
- Calling TIME_WAIT a fault. Say it is a safety state and show the port arithmetic.
- Changing sysctls on a live host to see what happens. Say you would read first, and change one setting with a rollback plan and a reason from evidence.
- Quoting a vendor's idle timeout from memory. Say you would look up the documented value for each device on the path.
- Blaming CoreDNS capacity for slow lookups before counting the queries per call.
- Claiming Nebius uses a particular balancer or setting. Nebius has not published this. Say what you would check.

### How it fails

In simple words, these are the network failures that come up most often. Each row gives the symptom a user or an interviewer sees, the evidence that proves the cause, and the fix. Read each row from left to right.

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | Refused read as a network fault | The client reports "network down" on a fast connection error | Refused means a host answered and no listener exists. `ss -ltn` shows no LISTEN row on that port, or a bind to 127.0.0.1 only | Start the service, or fix the bind address and port. Do not touch the path first |
| 2 | Full accept queue read as a closed port | Connects wait seconds, then succeed or time out at peak | Recv-Q reaches Send-Q on the LISTEN row, and `TcpExtListenOverflows` rises | Find why accept is slow. Size the queue only for short bursts |
| 3 | TIME_WAIT called a bug | Thousands of TIME-WAIT rows, and the team restarts the server | TIME_WAIT is a safety state. Ports run out only when one destination gets more than the range divided by 60 per second | Pool connections in the client, then widen the range or add destination addresses |
| 4 | CLOSE-WAIT blamed on the network | The CLOSE-WAIT count grows day by day | The peer closed, and the application has not called close. Leaked connections or unclosed response bodies | Fix the application code that leaks the connection |
| 5 | Full conntrack read as a Service bug | New connections fail on one node, and old work still runs | `nf_conntrack_count` near `nf_conntrack_max`, and failures tied to one node | Cut short-lived flows through reuse. Raise the maximum only with a memory check |
| 6 | DNS ndots cost read as CoreDNS capacity | External calls are slow, and CoreDNS query rate is high | `resolv.conf` has `ndots:5`, and a name with two dots tries the search domains first | Use a trailing dot in names, a lower ndots through dnsConfig, or a node-local DNS cache |
| 7 | Small works and large hangs read as an app bug | Health checks pass, and large responses stall | Full-size packets are lost. ICMP packet-too-big is filtered, or an overlay lowered the real MTU | Set the MTU to the underlay minus 50, repair ICMP, or clamp the MSS |
| 8 | Stream cut at a constant time read as an app bug | Streams end at about 60 seconds, with no server error | A middlebox idle timeout, or a total-duration limit. A constant time points to a timer | Send heartbeats below the shortest idle timeout. Check any hard total-duration limit |
| 9 | TLS failure read as a TCP failure | The TCP connect works, but HTTPS fails | `s_client` reports hostname mismatch or an untrusted certificate, after a good TCP connect | Check the certificate names and chain, the client clock, and whether the process reloaded after rotation |
| 10 | Service blamed when endpoints are empty | The Service exists, but calls fail | The ENDPOINTS column shows `<none>`, and the selector labels do not match the pods | Fix the labels or the selector. The network is not the problem |

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, get evidence, then fix the smallest thing you can, and finally check that the symptom is gone. Say each step out loud, as you would in the round.

Each case uses the commands from this chapter. Commands that were not run in the source material are marked `(not verified here)`. Check their flags on your own system before you run them. The full list is at the end of this section.

#### Case 1: high load average with idle CPUs (D state and I/O wait)

Situation: an alert says the load average on an inference node is 30. `top` shows the CPUs mostly idle. The users say answers are slow. A colleague suggests adding CPUs.

What you check first:

1. Read the three load numbers and the trend. Run `uptime`. Note whether the 1-minute number is above the 15-minute number.
2. Read the CPU split and the blocked count. Run `vmstat 1 5`, skip the first line, and read `r`, `b`, `wa`, `us`, `sy` and `id`.
3. List the tasks in state D. Run `ps -eo stat,pid,comm | awk '$1 ~ /^D/'`.
4. Read the I/O pressure. Run `cat /proc/pressure/io`.
5. Read each device. Run `iostat -sxz 1 3` and read `await`, `aqu-sz` and `%util` for each device.
6. Find the process that does the I/O. Run `pidstat -d 1` (not verified here). Check whether the path is a network mount with `findmnt` (not verified here).

What the output tells you: a high load with idle `us` and `sy`, a high `wa`, a `b` count above zero, D tasks in the list and a high I/O pressure figure all mean the threads wait on I/O. The CPUs are not the limit. A high `await` on one device points to that disk. A network mount that stops answering points to the server or the network path. If the PSI file is missing, read `b` and `wa` in `vmstat` instead.

The fix: fix the storage path or the process that writes. Pause or slow the writer if its owner agrees. Do not add CPUs to fix an I/O wait. Save the `uptime`, `vmstat` and `iostat` output before you change anything, because a restart clears the evidence.

<details><summary>Checkpoint: why does a high load average not prove that the CPUs are busy?</summary>

Linux counts tasks in state D in the load average. Those tasks wait for I/O and use no CPU. So a high load can come from a slow disk while the CPUs sit idle. Read `vmstat`, PSI and `iostat` to see which resource is short.

</details>

#### Case 2: memory pressure and OOM kill

Situation: a pod restarts with no error in its application log. The node shows free memory. Kubernetes shows the last state as `OOMKilled`.

What you check first:

1. Find the kill in the kernel log. Run `dmesg -T | grep -i -B2 -A25 'invoked oom-killer'`, or `journalctl -k | grep -i oom` (not verified here).
2. Read the constraint line in the `oom-kill:` entry. `CONSTRAINT_MEMCG` means a cgroup limit. `CONSTRAINT_NONE` with `global_oom` means the node.
3. Read the cgroup event counters. Run `cat /sys/fs/cgroup/memory.events` and check whether `oom_kill` is above zero and rising.
4. Read the limit and the current use. Run `cat /sys/fs/cgroup/memory.max`, then `cat /sys/fs/cgroup/memory.current` (not verified here).
5. Check the node and the pressure. Run `free -m` and `cat /proc/pressure/memory`. Run `kubectl describe pod` for the last state (not verified here).

What the output tells you: a `CONSTRAINT_MEMCG` line and a rising `oom_kill` count prove that the container hit its own limit. A victim whose `anon-rss` is close to the limit means the container really used its allowance. Free node memory and a calm memory pressure figure mean the node was not short. The open question is whether the use was expected or whether a leak grew over time, and the application's own metrics answer that.

The fix: if the growth is a leak, fix the code that holds the memory. If the limit is too small for a normal peak, raise it with margin above that peak. Watch the working set against the limit afterward, not the node's free memory. Save the kernel log and `memory.events` before any restart, because a restart clears them.

<details><summary>Checkpoint: which line in the kernel log tells you the kill came from a cgroup limit?</summary>

The `oom-kill:` line with `constraint=CONSTRAINT_MEMCG`. The final line then reads `Memory cgroup out of memory`. Node free memory does not change this answer, because the limit belongs to the cgroup.

</details>

#### Case 3: disk latency spike

Situation: a database host is slow. `iostat` shows 100 percent `%util` on one NVMe device. Some reads take hundreds of milliseconds, and the team asks whether the disk is saturated.

What you check first:

1. Read the device table, skipping the first report. Run `iostat -sxz 1 5` and read `tps`, `await`, `aqu-sz`, `areq-sz` and `%util` for each device.
2. Split the reads from the writes. Run `iostat -x 1 5` and read `r_await` and `w_await` (not verified here for this exact flag set).
3. Check the arithmetic. The average queue is about the request rate times the await in seconds. For example, 120 requests per second at 38.5 ms gives an average queue of about 4.6.
4. Read the pressure on I/O. Run `cat /proc/pressure/io`.
5. Find the process. Run `pidstat -d 1` (not verified here).
6. Check the kernel log for device errors. Run `dmesg -T | tail -n 50` and look for I/O errors on the device (the error pattern is not verified here).

What the output tells you: 100 percent `%util` with a low `await` and a queue near zero means the device is busy but fast. A high `await` with a queue above one means requests wait in line, so the device is saturated. Small `areq-sz` with high `%util` points at many tiny random reads. A high `r_await` with a normal `w_await` points at reads, which the application waits for, while write-back caching hides writes. I/O errors in the kernel log point to a failing device, and that is a different fix.

The fix: find the process that issues the reads or writes. Reduce the random I/O, move the hot data, or add cache or a faster device. Do not judge the disk by `%util` alone. If the kernel log shows device errors, involve the owner of the hardware before any change. Save the `iostat` output and the process list first.

<details><summary>Checkpoint: why is %util alone not enough to call a disk saturated?</summary>

`%util` only says the device was busy for part of the interval. A device that serves many requests in parallel can be fully busy and still fast. Saturation needs a long queue or a high `await`, so read those columns with `%util`.

</details>

#### Case 4: TCP retransmits and listen queue overflow

Situation: clients of a gateway on port 8000 see slow connects with gaps of several seconds. Some connects time out. The CPU of the gateway is low.

What you check first:

1. Read the socket summary. Run `ss -s` (not verified here) to see the totals by state.
2. Read the listener row. Run `ss -ltn` and compare Recv-Q with Send-Q on the row for port 8000.
3. Read the overflow and retransmit counters twice, a few seconds apart. Run `nstat -az TcpExtListenOverflows TcpExtListenDrops` and compare the two readings. Run `nstat -az TcpRetransSegs` the same way (not verified here).
4. Count the half-open connections. Run `ss -tn state syn-sent` and read the rows.
5. Check whether accept is slow. Read the application's own metrics or logs for the time it takes to accept connections. Check its threads with `top` (not verified here for this use).

What the output tells you: a Recv-Q equal to Send-Q, or one above it, means the accept queue is full. Rising `TcpExtListenOverflows` drops mean the kernel is turning clients away at the queue. Rising `TcpRetransSegs` and SYN-SENT rows mean clients are sending their SYNs again after a delay. Slow connects with gaps of seconds are the shape of dropped SYNs that the client retries on a timer. A low CPU with a full queue points at a slow accept loop, not at a slow processor.

The fix: find why the application calls accept slowly, such as a busy thread pool or a blocked accept loop. Raise the backlog only to absorb short bursts, because a longer queue adds hidden waiting. Consider `tcp_abort_on_overflow` only if a fast refusal suits clients that have another place to go. Change one setting at a time, with a rollback plan, and never change sysctls on a live host to see what happens.

<details><summary>Checkpoint: why do slow connects with gaps of seconds point to dropped SYNs?</summary>

A dropped SYN is not answered, so the client waits for its retransmit timer and sends again. The gap is the timer, not a slow server. A full accept queue drops the SYN, so the rising overflow counter and the full Recv-Q confirm it.

</details>

#### Case 5: steal time or CPU throttling in a container

Situation: a model-serving pod has a CPU limit of 2. Its p99 latency is up, and the node dashboard shows 40 percent CPU. On a different virtual machine, the run queue grows while the guest CPU looks idle.

What you check first:

1. Read the container's CPU limit. Run `cat /sys/fs/cgroup/cpu.max`. A value of `max 100000` means no limit.
2. Read the throttle counters twice, a few seconds apart. Run `cat /sys/fs/cgroup/cpu.stat` both times, then subtract the first reading from the second.
3. Compare the periods with the throttled periods. The ratio of the growth in `nr_throttled` to the growth in `nr_periods` is the throttle ratio.
4. Read the steal on a virtual machine. Run `vmstat 1 5` and read the `st` column. Run `mpstat -P ALL 1` and read `%steal` (not verified here).
5. Check the kernel version for the old throttling bug. Run `uname -r` (not verified here) and compare with 5.4 or later.

What the output tells you: a throttle ratio above zero that rises while the node is idle means the container's own quota stops it. Remember that `throttled_usec` adds up the waiting of all threads, so it can grow faster than the wall clock. A non-zero and rising `st` means the hypervisor takes the CPU, and the guest cannot fix that by tuning its own scheduler.

The fix: for throttling, raise the limit, reduce the number of busy threads, or set requests equal to limits for predictable behaviour. For steal, move the workload to another host or ask the provider. Do not tune the guest's scheduler to recover stolen time. Save the `cpu.stat` readings before any change.

<details><summary>Checkpoint: why can a container at 40 percent node CPU still be throttled?</summary>

The node has idle CPU, but the container has a quota per 100 ms period. Once its own quota is spent, the container waits for the next period even though the physical CPUs are free. The node graph averages that away, so read the container's `cpu.stat` instead.

</details>

### Not verified here

The commands and flags below appear in the sections above, but the source material did not run them in the container. Check them on your system before you rely on them in the round.

- `ss -s`, which the console cases use for the socket summary.
- `journalctl -k`, and the exact `dmesg -T | grep -i -B2 -A25 'invoked oom-killer'` form. The source ran `dmesg` but not this grep as written.
- `cat /sys/fs/cgroup/memory.current`, and the `memory.max` read on a host, which the source ran only inside the container.
- `kubectl describe pod`, which the source mentions as the Kubernetes view of an OOM kill but did not run.
- `pidstat -d 1` and `pidstat -d`, and `iotop`.
- `findmnt`, and its flags.
- `iostat -x 1 5` without `-s`, and `r_await` and `w_await` in the output.
- `nstat -az TcpRetransSegs`, and `top` used for thread counts.
- `mpstat -P ALL 1`, and `%steal` in its output.
- `uname -r`.
- The device error lines in `dmesg` that point to a failing disk.
- The two source lists, "What the container run showed" and the list of corrections to the first runs, which are not in the source file.
