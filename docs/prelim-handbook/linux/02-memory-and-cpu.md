---
id: "ph-linux-02"
title: "Memory, CPU scheduling and cgroups"
sidebar_label: "2. Memory and CPU"
sidebar_position: 2
description: "Virtual memory, swap, the OOM killer, NUMA, the CPU scheduler and cgroups."
---

# Memory, CPU scheduling and cgroups

## Interview quick pass

**Memory (30–45 sec).** Every process sees a virtual address space; the MMU and page tables translate virtual pages to physical frames, with the TLB caching translations. Linux uses demand paging and reclaims page cache before treating memory as exhausted. Diagnose pressure with `/proc/meminfo`, `vmstat`, PSI (`/proc/pressure/memory`) and cgroup counters—not `free` alone. In containers, distinguish host memory from the cgroup limit and inspect `memory.current`, `memory.max`, `memory.events` and `memory.pressure`. NUMA placement and huge pages matter for latency-sensitive GPU/DPDK workloads.

**CPU (30–45 sec).** The scheduler chooses runnable tasks from per-CPU run queues; CPU saturation is different from load caused by tasks blocked on I/O. Start with `uptime`, `mpstat -P ALL 1`, `vmstat 1`, `pidstat -u -w 1` and per-cgroup `cpu.stat`. Check throttling (`nr_throttled`, `throttled_usec`) before increasing CPU requests or changing scheduler settings.

**Triage rule:** determine whether the bottleneck is capacity, contention, reclaim/thrashing, NUMA locality or a container limit before tuning.


## 1.17 Memory management: virtual memory, NUMA, huge pages, OOM

### 1. Memory at a glance

![Linux memory at a glance: virtual versus physical, page cache, anonymous memory, free -h and /proc/meminfo](/img/linux-prelims/11-memory-overview.jpg)

*Figure: virtual versus physical memory, memory types, free and available, key commands and troubleshooting.*

Before the details, follow one process's memory to where it actually lives. A process sees one large, private block of addresses, but those addresses land in several places. Some sit in RAM, some wait on disk, and some are only promises. The diagram shows the paths a page can take.

Four ideas carry the chapter. Keep them in mind as you read, because most later sections return to one of them.

1. **Virtual memory** gives each process the illusion of a large private address space. The kernel and hardware map pieces of that space to physical RAM only when they are needed.
2. **RAM is a cache** for disk and swap. The kernel fills spare memory with file data and reclaims it under pressure. Free memory that sits unused is wasted memory.
3. **Locality matters twice.** It matters at the CPU-cache level, through temporal and spatial locality, and at the socket level, through NUMA locality. Where a page lives decides how fast every access is.
4. **Limits are enforced per cgroup**, not only per machine. A container can be OOM-killed while the host still has lots of RAM free.

When a process is slow or killed, ask which of these four ideas explains it before you touch any setting. In practice, the answer is usually the second or the fourth.

### 2. Virtual memory and paging

![Virtual memory, paging, overcommit and memory hardware](/img/linux-prelims/11b-virtual-memory-hw.jpg)

*Figure: virtual memory, page tables, TLB, page faults, overcommit and memory hardware.*


A program can ask for far more memory than the machine has free, and the request still succeeds. To see why, you need two ideas. Main memory is the physical RAM in the machine, also called DRAM. Virtual memory is something else: an abstraction that each process and the kernel see as their own address space.

Most of that address space is not populated. Resident memory is the part of it that currently sits in RAM. The rest is only a promise that the kernel can fill in later, and the promise costs nothing until a program touches it.

Memory also comes in two kinds, and the names say where the bytes come from. Anonymous memory has no file behind it. It holds the heap, the stacks, and `mmap` regions created with `MAP_ANONYMOUS`. File-backed memory maps a file, such as program text, libraries, `mmap`ed data, or the page cache.

The hardware moves memory in fixed units. A page is the unit the hardware maps, and it is normally 4 KiB. Huge pages are larger units, at 2 MiB and 1 GiB. A page fault happens when a program touches a virtual page that is not yet mapped to a physical page. It is a normal event, and it is often cheap.

Paging means moving pages between RAM and storage. In Linux, swapping means paging anonymous memory out to a swap device or file. Linux does not swap whole processes; it moves individual pages. Each process has its own address space, and the kernel has one too. Segments are the areas inside an address space with a purpose: text, data, heap, stacks and mappings.

#### Why virtual memory

Virtual memory gives you several benefits at once, and each one is worth naming. Each process gets private memory no matter what the others do, which is called isolation. Programs can be larger than RAM, or only partly resident, which is called oversubscription. The system can keep one physical copy of library code and share it among many processes, which is called sharing. Files can be read and written as memory through `mmap`, and programmers get contiguous addresses that are simple to use. The cost is address translation, and the hardware handles that.

#### Translation: page tables, MMU and TLB

The CPU cannot use a virtual address directly. Its MMU translates each virtual address into a physical address, and it relies on page tables that the kernel keeps in RAM. The tables form a multi-level tree, with four or five levels on x86-64: PGD, P4D, PUD, PMD and PTE. A 64-bit virtual address is split into an index for each level, plus a page offset.

Walking that tree costs time. The walk reads one entry per level from RAM, so a naive translation would add four or five extra memory accesses to every access. The TLB exists to avoid most of that cost. It is a small, very fast cache of recent translations inside the CPU, and its full name is translation lookaside buffer.

A TLB hit costs almost nothing. A TLB miss triggers a hardware page-table walk, which takes tens to hundreds of cycles. If the table entries themselves miss the CPU caches, the walk can take a hundred nanoseconds. The TLB holds only a limited number of entries, for example 64 for 4 KiB data pages. Its reach is the entry count times the page size, so with 4 KiB pages the reach stays small. A program with a multi-gigabyte working set therefore misses constantly, and every miss sends it back to the tables in RAM.

Huge pages, at 2 MiB and 1 GiB, multiply the reach and also shorten the walk. That is why they matter for AI workloads with tens or hundreds of gigabytes of host memory. Section 8 returns to this.

The diagram traces one translation from the virtual address to the answer. Notice that a TLB hit skips the walk entirely, and a missing entry leads to a page fault.

#### Demand paging, page faults, memory states

Linux hands out virtual memory right away, but it gives out physical memory only when a page is touched. This is called demand paging. A call to `malloc(1<<30)`, or an `mmap` of a gigabyte, consumes almost no RAM until those pages are written. Each virtual page sits in one of four states. It can be unallocated. It can be allocated but not mapped, because nobody has touched it yet. It can be mapped to RAM, or mapped to swap after being paged out. Moving from allocated but unmapped to mapped is a page fault.

Faults come in two kinds, and the difference is cost:

- **Minor fault**: The kernel satisfies it without any I/O. Examples are a new zero page for the heap, or mapping a file page or shared library page that is already cached. These are cheap and frequent.
- **Major fault**: The kernel must read from storage. Examples are the first touch of an uncached file-backed page, or swapping an anonymous page back in. This is slow, taking milliseconds on spinning disks and tens to hundreds of microseconds on flash, and the thread blocks while it waits.

Two sizes help you read process memory, and people mix them up constantly. Virtual size, shown as VSZ or VIRT, counts everything allocated. Resident set size, or RSS, counts only the part in RAM. Shared memory makes RSS tricky. Shared libraries, `shmget` or shared `mmap`, and tmpfs are counted in the RSS of every process that maps them. Summing RSS over processes therefore overstates real use.

PSS, or proportional set size, fixes that problem. It divides shared pages among their users, so the sum comes out right. You can read it from `/proc/PID/smaps_rollup`, `smem`, or `pmap -X`. USS, or unique set size, counts only private memory.

The working set size, or WSS, is the memory a process actively uses. Performance collapses when the WSS exceeds available RAM. It improves greatly when the working set fits in the CPU caches. No standard WSS metric appears in common tools, which report RSS instead. Estimates are still possible. The `wss` tool uses idle-page tracking. The "memory shrinking" negative experiment reduces available memory step by step until swapping starts, but run it only in a test environment.

#### Overcommit

Linux can grant more virtual memory than RAM plus swap. That sounds reckless until you remember how programs behave: they reserve far more address space than they ever touch. Programs rarely use everything they allocate, so the kernel makes that bet. The setting `vm.overcommit_memory` controls the policy.

| Value | Policy |
|---|---|
| `0` (default) | Heuristic: refuse only obviously excessive single requests; everything else succeeds |
| `1` | Always allow (never fail `malloc`; used by some HPC/scientific and Redis-style setups) |
| `2` | Strict: total committed virtual memory limited to swap + `vm.overcommit_ratio`% of RAM (or `vm.overcommit_kbytes`); allocations fail with `ENOMEM` when exceeded |

Only the value `2` enforces a hard limit. The other two values accept requests that the machine may not be able to back later.

Overcommit defers the failure, and that is the part to remember. Instead of `malloc` returning `NULL`, memory runs out later, at first touch. Then the OOM killer, covered in section 5, picks a victim. With `2`, allocation errors show up early and predictably. Many programs misbehave under strict limits, though. That includes programs that reserve large address spaces, such as JVMs, some CUDA and GPU runtimes, and `fork` of big processes. Strict mode is rare in practice, but learn the knob anyway. Check `grep -E 'Commit' /proc/meminfo`, which shows `CommitLimit` and `Committed_AS`.

#### Utilisation and saturation

Two words from performance work will keep you honest when you look at memory. Utilisation is used memory compared with total memory, where file cache counts as available, because the kernel can reclaim it. Saturation is demand that exceeds available RAM. You see it in page scanning, paging and swapping, direct reclaim, and OOM kills. PSI, covered in section 6, measures it directly.

Errors form the third part of the picture. These are allocation failures, OOM kills, and hardware errors such as ECC problems. Check the hardware side with `edac-util`, `ipmitool sel`, or `dmesg | grep -i -E 'mce|edac'`.

#### Swap

Swap holds paged-out anonymous pages, and for tmpfs, tmpfs pages. It lets rarely used memory, such as an idle daemon's heap, make room for cache. It also gives a grace period under pressure. With swap, an endlessly growing process first slows down, and you can see and debug that. Without swap, the OOM killer ends it immediately.

The cost is that touching swapped memory blocks on disk I/O. **On GPU and latency-sensitive nodes, the usual policy is little or no swap and a low `vm.swappiness`, with the OOM killer and cgroup limits as the safety net.** A partly swapped training process slows by orders of magnitude, and it can stall collective communication for the whole job.

Large-scale services often prefer to be OOM-killed and rescheduled rather than limp along. Make sure the OOM victim is the job, not `sshd` or `kubelet`. Chapter 1.15 covers that in section 10. On small hosts, `zram` and `zswap` offer middle options, because they compress swap in RAM.

Useful commands are `swapon --show`, `free -h`, `cat /proc/swaps`, `swapoff -a` and `vm.swappiness`. Before you add swap to a GPU node, decide which failure you would rather have: a slow job or a killed one.

### 3. Memory hardware that affects performance

Before you tune anything, know how far each kind of memory sits from the CPU. A value in a cache arrives almost immediately. The same value fetched from DRAM takes a noticeable journey through the memory controller and the interconnect. The size of that gap explains much of the behaviour you will see later in this chapter.

DRAM is dense, volatile memory. DDR4 and DDR5 channels set its bandwidth. DDR5-4800 delivers 38.4 GB/s per channel. Servers have 8 to 12 channels per socket, which adds up to hundreds of GB/s.

Latency to DRAM is on the order of 80 to 100 ns. That figure includes the CAS latency, which is tens of ns, plus the memory controller and the interconnect.

CPU caches hide much of that latency. There is an L1 cache per core, an L2 cache, and a shared L3, and each one holds both instructions and data. L1 takes about 1 ns, L2 a few ns, and L3 ten-plus ns. The hardware moves data in cache lines of 64 bytes.

ECC memory detects and corrects single-bit errors. Correctable errors are logged by EDAC, and they are a leading indicator of failure. Uncorrectable errors crash processes or the whole machine.

GPUs have their own memory, HBM, which is much faster and sits next to the GPU. Grace CPU LPDDR5X memory and NVLink-C2C on GH200 and GB200 give a coherent CPU-GPU address space. Linux still treats CPU DRAM and GPU HBM as separate pools, and it exposes the Grace memory as NUMA nodes.

#### UMA versus NUMA

You will meet the NUMA trap the first time a job slows down after the scheduler moves it to the other socket. To understand why, start with the simpler design. On a UMA or SMP machine, every CPU reaches all memory with the same latency over a shared bus. Modern servers are NUMA, which stands for non-uniform memory access. Each socket has its own memory controllers and attached DRAM, and that group is called a node. Sockets are joined by an interconnect, which is UPI on Intel and Infinity Fabric or xGMI on AMD.

A CPU reaches local memory directly. It reaches remote memory through the other CPU, which is slower. Remote access commonly costs 1.3x to 2x the latency, with reduced bandwidth, and it uses interconnect bandwidth too. Many CPUs also present several NUMA nodes per socket, through sub-NUMA clustering or NPS modes. So a 2-socket server can show 2, 4 or 8 nodes.

PCIe devices such as GPUs, NICs and NVMe drives hang off one socket's root complex. That gives them a home node too.

The diagram shows a two-socket layout, with GPUs and NICs attached to each socket. Notice that the interconnect between the sockets is the slow path.

The NUMA trap is common on AI hosts, and it is easy to miss. A data-loading process runs on node 0 and allocates its buffers there. The GPU it feeds, though, is attached to node 1. Every host-to-device copy then crosses the interconnect, because the memory sits on node 0 while the GPU hangs off node 1's PCIe root. Picture a warehouse on the wrong side of town: the goods are correct, but every delivery pays the cross-town drive. The fix is to bind the loader's CPUs and memory to the GPU's node, which section 7 covers. Before you start a loader, check which node the GPU lives on, and bind to that node.

### 4. How Linux frees memory

A node raises an alarm because `free` shows very little memory. The alarm is often false, and this section explains why. Linux keeps RAM busy on purpose, and it gives memory back when something else needs it. Once you can see the machinery, an empty-looking free column stops being frightening.

Memory comes from the kernel's page allocator. It keeps free lists for each NUMA node and each memory zone, which are DMA, DMA32 and Normal. The buddy allocator organises those lists. Free blocks come in power-of-two sizes, where order 0 is one page and order 9 is 2 MiB. Neighbouring free blocks, called buddies, merge back together. Think of adjacent parking spaces opening up until a bus can park.

The kernel's own small objects, such as inodes, dentries and task structs, come from the slab or SLUB allocator. It keeps per-type caches of pre-allocated objects, which `slabtop` shows. User-space `malloc` gets pages from the kernel and subdivides them, which section 9 covers.

When free memory falls, Linux responds in stages. The diagram shows the order, roughly, as pressure rises.

The steps run roughly in order as pressure rises, and the last step is the OOM killer. The next paragraphs explain each of the knobs that shape those steps.

Watermarks are the `min`, `low` and `high` marks for each zone. They derive from `vm.min_free_kbytes`, and the `low` and `high` marks scale up from `min`. The setting `vm.watermark_scale_factor` controls the gap, and its default of 10 means 0.1% of memory. `vm.watermark_boost_factor` lets kswapd reclaim extra after fragmentation events. kswapd is the per-node background page-out daemon, and it scans the active and inactive LRU lists. Hysteresis keeps it from flapping.

Direct reclaim happens when an allocation cannot wait. The application thread does the reclaim work itself, which is why you notice it as unexplained latency spikes and high `sys` time. Raising `vm.min_free_kbytes` moderately, and `watermark_scale_factor` too, makes kswapd start earlier. On large-memory machines, that can remove direct-reclaim stalls. Test it on a canary first, because very large values waste RAM and can cause other trouble.

`vm.swappiness` decides how reclaim splits between dropping page cache and swapping anonymous pages. Its range is 0 to 100, with a default of 60, and up to 200 on cgroup v2 and newer kernels. Setting it very low keeps application memory resident, at the expense of cache. On GPU nodes, the common settings are 0 to 10, and the documentation often says 1. Even at 0, the kernel still swaps when it must.

`vm.vfs_cache_pressure`, with a default of 100, controls how eagerly dentry and inode caches are reclaimed. Lower values keep them longer. At 0, the kernel never reclaims them, and that can lead to OOM.

Dirty pages are modified file data waiting for write-back. Their limits come from `vm.dirty_ratio` and `dirty_background_ratio`, or from their `_bytes` forms, which chapter 1.12 covers. A flood of dirty data can cause stalls of its own.

Dropping caches with `echo 3 > /proc/sys/vm/drop_caches` is a test tool, not a tuning knob. The kernel refills the cache right away, so you gain nothing lasting.

Compaction defragments physical memory, so that large contiguous blocks for huge pages and high-order allocations can be found. It costs CPU and can stall, which section 8 covers. Look at `cat /proc/buddyinfo`, `/proc/pagetypeinfo` and `/proc/vmstat`. The counters to watch in `/proc/vmstat` are `compact_*`, `thp_*`, `pgscan_*`, `pgsteal_*`, `allocstall_*` and `oom_kill`.

When a node reports low free memory, check the page cache and reclaim counters before you assume a leak. Most of the time, the memory is doing exactly what it was designed to do.

### 5. The OOM killer

![Reclaim and the OOM killer: kswapd, swap, oom_score, cgroup OOM, exit code 137 and dmesg evidence](/img/linux-prelims/12-oom-killer.jpg)

*Figure: memory reclaim, swap, oom_score tuning, cgroup OOM, exit 137 and where to look.*

A training job disappears in the middle of the night, and the application logs show nothing useful. There is no traceback, no error, no goodbye. The reason is often the OOM killer. It is the kernel's last resort when memory runs out, and it leaves its trace in the kernel log rather than the application log. That is why the first place to look is `dmesg`, not your Python output.

When reclaim fails, the kernel invokes the **out-of-memory (OOM) killer**. Reclaim has already tried the gentler options: dropping cache, swapping, shrinking slab. When none of them frees enough, something has to give, and the kernel chooses a process to end. It selects that process using a "badness" score and kills it with `SIGKILL`. The event goes to the kernel ring buffer, which you can read with `dmesg` or `journalctl -k`. The key line looks like `Out of memory: Killed process 1234 (python) total-vm:... anon-rss:...`. The log also shows `oom-kill:constraint=...` and a dump of all candidate processes.

The victim gets no chance to clean up, because it receives `SIGKILL` rather than `SIGTERM`. There is no exception handler, no final checkpoint, no flush. Partial checkpoints and GPU state may be left behind. A parent process, or Kubernetes, sees the exit status `137`, which is 128 + 9.

Scoring decides who dies, and the scoring is simpler than it looks. `/proc/PID/oom_score` is a number from 0 to 1000. It roughly tracks the share of RAM, and swap, that the process uses. In some versions it also counts the process's children. You can shift the score with `/proc/PID/oom_score_adj`, which ranges from -1000 to +1000 and is added to the score. A value of `-1000` makes a process immune to the OOM killer. A value of `+1000` makes it the first choice. Older root-user bonuses no longer exist on current kernels.

Protect critical daemons, and let batch workers be preferred victims if you want that. You can run `echo -1000 > /proc/$(pidof sshd)/oom_score_adj`, or set `OOMScoreAdjust=-900` in the systemd unit, which chapter 1.15 covers. Batch workers can take `+500`.

A cgroup has its own limit, `memory.max`. When a group exceeds that limit and cannot reclaim enough, the kernel runs the OOM killer inside that cgroup. It kills one of the group's processes, or the whole group if `memory.oom.group=1`. This is exactly what happens to a container that exceeds its limit, even when the host has hundreds of gigabytes free.

The evidence for a cgroup OOM lives in `memory.events`, which has counters named `high`, `max`, `oom` and `oom_kill`. The `dmesg` messages show `constraint=CONSTRAINT_MEMCG` and the cgroup path. Kubernetes reports the reason `OOMKilled`.

A global OOM is different, because the whole machine is out of memory. A NUMA-constrained OOM is a third case. A process bound to a full node, through `--membind` or `cpuset.mems`, can hit OOM while other nodes still have free memory. Low-memory zones such as DMA32 can also run out, so check the `Node 0 DMA32 free:...` lines in the OOM report.

The kernel OOM killer reacts late, after the system has already thrashed. Userspace daemons act earlier. `systemd-oomd` uses PSI and cgroup memory data to kill whole cgroups under sustained pressure. `earlyoom` and `nohang` also act early. On clusters, the scheduler should enforce memory limits first. Slurm's cgroup plugin enforces `--mem`, and Kubernetes enforces limits and kubelet eviction thresholds. With those in place, the node as a whole seldom reaches a global OOM.

Kubelet eviction, set with `evictionHard` and `memory.available<...`, removes pods before the kernel OOM killer picks victims at random. Set node reservations with `systemReserved` and `kubeReserved`, so the system keeps room to work.

An OOM report tells you a story if you know where to look. Start with the `invoked oom-killer` line, which shows who requested memory, along with the `gfp_mask` and `order`. Next comes the memory summary, `Mem-Info`, with `active_anon`, `inactive_file`, `slab_reclaimable`, `free` and `shmem`. Then read the per-zone free counts, the task table with pid, uid, `total_vm`, `rss`, `oom_score_adj` and name, and the `Killed process` line.

Each part points to a different consumer. If `shmem` or `tmpfs` is huge, an in-memory filesystem is the consumer, such as `/dev/shm`, `/tmp` on tmpfs, or an `emptyDir` with the Memory medium. If `slab_unreclaimable` is huge, suspect a kernel or driver leak. If the `anon_rss` of one process dominates, the application is the consumer. Before you raise a memory limit, find which of these three grew.

### 6. Observing memory

![Observing memory and tuning parameters](/img/linux-prelims/11c-observe-tune-memory.jpg)

*Figure: observing memory and the main tuning knobs.*

![Observing and tuning memory](/img/linux-prelims/11c-observe-tune-memory.jpg)

*Figure: observing memory and the main tuning knobs.*

When a node feels slow, memory is one of the first places to look. The tools in this section answer three different questions, and it helps to keep them apart. How much memory is there? Is anything waiting for it? And which process or cache is using it? Work from the summary down to the suspect, and do not start with a guess about a leak.

#### The summary view: `free` and `/proc/meminfo`

Start with the summary, the way you would look at a fuel gauge before checking the engine. `free` and `/proc/meminfo` tell you how much memory the machine has and how much of it is really available. Run both before you draw any conclusion about a node.

```bash
free -h
#                total   used   free  shared  buff/cache  available
# Mem:           1.9Ti  120Gi   40Gi    1.2Gi      1.7Ti      1.7Ti
# Swap:             0B     0B     0B
free -mw                      # wide: separate 'buffers' and 'cache'
grep -E 'MemTotal|MemFree|MemAvailable|Buffers|^Cached|SwapTotal|SwapFree|Dirty|Writeback|AnonPages|Mapped|Shmem|Slab|SReclaimable|SUnreclaim|PageTables|Mlocked|HugePages|AnonHugePages|Hugepagesize|Committed_AS|CommitLimit' /proc/meminfo
```

The key number is `available`, which appears as `MemAvailable`. It estimates how much memory you can use to start new applications without swapping. It counts reclaimable page cache and slab. `free` is idle memory, and it is deliberately small. `buff/cache` is mostly reclaimable, but shared and tmpfs pages, and `mlock`ed pages, are not.

Remember this breakdown, because it answers most "where did my RAM go" questions. `AnonPages` is process private heap and stack. `Cached` is page cache, including mapped files and tmpfs through `Shmem`. `Slab` splits into `SReclaimable`, which can be freed, and `SUnreclaim`, which cannot. `PageTables` and `KernelStack` are kernel overhead. `HugePages_*` counts memory explicitly reserved, which ordinary allocation cannot use. `Mlocked` and `Unevictable` are pages that reclaim cannot touch.

#### Pressure and activity: `vmstat`, PSI, `sar`

The summary tells you how much memory is in use. Pressure tells you whether anything is waiting for it. A machine can have plenty of memory and still be saturated, so check both views.

```bash
vmstat 1 5                    # si/so = swap in/out per second; free/buff/cache; b = blocked; wa = I/O wait
cat /proc/pressure/memory     # some avg10=.. avg60=.. avg300=.. total=..  and  full ...
sar -B 1 5                    # paging: pgpgin/out, fault/s, majflt/s, pgscank/s, pgscand/s (direct scan), pgsteal/s, %vmeff
sar -r 1 5; sar -S 1 5        # memory utilisation; swap
grep -E 'pgscan|pgsteal|allocstall|oom_kill|thp_|compact_stall|numa_' /proc/vmstat
```

PSI, or pressure stall information, appeared in Linux 4.20 and later. It answers a simple question: are tasks actually waiting for memory? `some` is the percentage of time at least one task stalled while waiting for memory. `full` is the time when all non-idle tasks stalled. Both come as averages over 10, 60 and 300 seconds. Any sustained non-zero `some` value, and any `full` value, signals saturation more directly than free-memory numbers do. Per-cgroup pressure lives in `memory.pressure`.

In `sar -B`, a steady `pgscand/s` means allocating threads are reclaiming memory for themselves. Each of those reclaim passes is a stall, which is why the number matters more than the amount of free memory.

#### Per process

When one process is the suspect, look at it directly. Each command below shows a different slice of its memory, so read them together rather than picking one.

```bash
ps -eo pid,ppid,user,rss,vsz,pmem,comm --sort=-rss | head       # RSS in KiB, VSZ; %MEM
top -o %MEM                    # M sorts by resident memory; columns VIRT, RES, SHR
cat /proc/PID/status | grep -E 'VmPeak|VmSize|VmRSS|RssAnon|RssFile|RssShmem|VmSwap|VmLck|VmHWM|Threads'   # VmHWM = peak RSS
cat /proc/PID/smaps_rollup     # Rss, Pss, Shared/Private Clean/Dirty, Anonymous, Swap, Locked (summed)
pmap -x PID | tail -20         # per-mapping Rss/Dirty; pmap -X for PSS; shows [heap], [stack], libraries, big anonymous mappings
smem -rk | head                # PSS, USS per process (install smem)
numastat -p PID                # which NUMA nodes hold this process's pages
```

In `top`, `VIRT` covers everything allocated and mapped. `RES` is resident memory, and `SHR` is the shared part of `RES`. A large `VIRT` is not a problem by itself. GPU processes often show terabytes of `VIRT`, because the CUDA driver reserves large address ranges. Look at `RES` and its anonymous part instead, and compare the process against its own history rather than against a neighbour.

#### Kernel memory and caches: `slabtop`, `/proc/slabinfo`

Run `sudo slabtop -o -s c | head -15` to list the kernel caches sorted by size. You will see caches such as `dentry`, `inode_cache`, `ext4_inode_cache`, `kmalloc-*`, and `nvidia`-related caches. A huge dentry or inode cache after scanning millions of files is normal, and the kernel can reclaim it. A `kmalloc-*` or driver cache that keeps growing and never shrinks is a sign of a kernel or driver leak. Check `SUnreclaim` to confirm.

#### Tracing: `perf`, BCC, `bpftrace`

To see page faults and allocations as they happen, use `perf`: `perf stat -e page-faults,minor-faults,major-faults -p PID`, `perf record -e page-faults -g -p PID`, or `perf trace -F all`.

BCC and bpftrace tools, covered in chapter 1.24, answer narrower questions. `drsnoop` shows direct reclaim latency per process. `memleak -p PID` finds allocations that were never freed, with their stacks, but it has high overhead. `oomkill` traces OOM kills. `cachestat`, `slabratetop`, `numamove` (NUMA page migrations) and `wss` (working-set estimation) round out the set. A cheap trick is a CPU profile shown as a flame graph. Search it for `malloc`, `page_fault`, `clear_page`, `compact` and `isolate`.

#### The method for memory problems

Work through these steps in order, and change one thing at a time. A memory investigation goes wrong when someone changes three settings and then cannot tell which one helped.

1. Run the USE check. Utilisation means `available` and per-cgroup usage. Saturation means PSI, `si/so`, `pgscand` and OOM kills. Errors are allocation failures, OOM kills, and ECC or EDAC events.
2. Characterise the system. Look at system-wide usage, kernel versus user memory, cache versus anonymous memory, the biggest processes by RSS and PSS, cgroup limits and usage, NUMA distribution, huge page use, and swap.
3. Decide growth versus leak. A leak is memory allocated and never freed, which is a bug. Growth is normal use at a higher rate, or a cache warming up. Ask first whether the process is supposed to do that, by checking its configuration, cache sizes and allocator behaviour. Then watch RSS over time with `pidstat -r 60`, node_exporter `process` metrics, or `smem`. Next, find the allocation path with `memleak`, `jemalloc` or `tcmalloc` heap profiling, or a language profiler such as Python `tracemalloc`, `memray` or `objgraph`. PyTorch `torch.cuda.memory_summary` reports GPU memory, not host memory.
4. Check the static setup: total RAM and DIMM population, with all channels filled, memory speed, NUMA mode, BIOS settings, huge pages, overcommit, limits and the allocator.
5. Tune last, one change at a time, as section 10 describes.

Plan capacity for a training node by adding up its needs. Each data-loader worker may hold a copy of the dataset indexes and decoded batches. Add the pinned staging buffers, the framework overhead, the page cache you want to keep for the dataset, and a margin. Compare that total with `MemAvailable` and the cgroup limits. Then test with the real job and watch `RssAnon` and PSI. A budget on paper is a starting point, not a promise.

### 7. NUMA in practice

![NUMA and huge pages: nodes, numactl, numastat, local versus remote access, THP versus explicit huge pages](/img/linux-prelims/13-numa-hugepages.jpg)

*Figure: NUMA topology, local and remote access, numactl policies, THP versus explicit huge pages.*

NUMA settings only help once you know the layout of your machine. Start by discovering the topology, and read the distance matrix before you bind anything. Binding to the wrong node is worse than not binding at all, because it looks deliberate.

#### Discover the topology

Four commands together tell you almost everything: `lscpu` for the summary, `numactl --hardware` for the memory map, `lstopo` for the device tree, and `nvidia-smi topo -m` for the GPUs. Run them on every new platform before you trust a habit.

```bash
lscpu | grep -E 'Model name|Socket|NUMA|Thread|Core|L3'
numactl --hardware                 # nodes, CPUs per node, memory per node, node distance matrix
#   node distances:  node 0 1 / 0: 10 21 / 1: 21 10   (10 = local, 21 = about 2.1x remote cost)
ls /sys/devices/system/node/; cat /sys/devices/system/node/node0/cpulist
lstopo --of ascii                  # hwloc: sockets, caches, memory, PCI devices, GPUs, NICs
nvidia-smi topo -m                 # GPU<->GPU links (NV#, PIX, PHB, SYS) and each GPU's CPU/NUMA affinity
cat /sys/bus/pci/devices/0000:3b:00.0/numa_node        # a device's home node (-1 = unknown)
numastat                           # per-node numa_hit / numa_miss / numa_foreign / local_node / other_node
numastat -m                        # per-node meminfo-style breakdown
```

The `numa_hit` counter means an allocation landed on the node it was meant for. `numa_miss` means it landed here although another node was intended, because that node was full. `numa_foreign` means it was intended here but landed elsewhere. `other_node` means a process allocated a page while running on a different node than the page's. If `numa_miss` or `other_node` rises while a workload runs, pages are being placed remotely and traffic crosses sockets.

#### Policies and binding

The default policy is local allocation with first touch. A page lands on the node of the CPU that first writes it. That rule is sensible until a buffer is shared. If one thread initialises a huge buffer and other threads on a different node use it, that buffer is entirely remote for them. The other policies are bind, which uses only the named nodes; preferred, which tries a node and falls back; interleave, which spreads pages round-robin across nodes and suits data that every CPU reads; and local, which is the default.

```bash
numactl --cpunodebind=1 --membind=1 python train.py --gpu 4        # run on node 1's CPUs with node 1's memory
numactl --interleave=all ./big_shared_table                        # spread pages over all nodes
numactl --physcpubind=16-31 --localalloc ./prog                   # particular cores, local memory
taskset -c 16-31 ./prog; taskset -cp 16-31 PID                     # CPU affinity only (memory follows first touch)
numactl --show                                                      # current policy of this shell
```

Here is a per-GPU launch on an 8-GPU, 2-socket machine. Read it as a pattern rather than a recipe. It is illustrative, so derive the nodes from your own topology rather than hard-coding them.

```bash
for g in 0 1 2 3 4 5 6 7; do
  node=$(cat /sys/bus/pci/devices/$(nvidia-smi --query-gpu=pci.bus_id --format=csv,noheader -i $g | sed 's/^0000//;s/^00000000/0000/' | tr 'A-Z' 'a-z')/numa_node)
  CUDA_VISIBLE_DEVICES=$g numactl --cpunodebind=$node --membind=$node python train.py --rank $g &
done; wait
```

Inside frameworks, pin each data-loader worker to the GPU's node. In PyTorch, that means a `DataLoader(worker_init_fn=...)` that calls `os.sched_setaffinity` and `libnuma`. Use persistent workers so the affinity survives epochs. Create pinned host buffers from threads on the right node, and re-apply the binding inside worker processes too. One detail catches people out: a spawn start method or `exec` does not inherit the `numactl` memory policy, but `fork` does. Slurm provides `--cpu-bind`, `--mem-bind` and `--gpu-bind=closest`. Kubernetes offers the Topology Manager and the CPU and Memory Managers, covered in Part 6 and the Kubernetes chapters. For containers, use `docker run --cpuset-cpus --cpuset-mems`.

Automatic NUMA balancing, set with `kernel.numa_balancing=1`, samples page accesses and migrates pages or threads toward each other. That helps general workloads. Its scanning and page-migration faults add overhead and jitter, though, and the kernel's guesses are worse than explicit binding for GPU feeding. Many AI sites disable it with `sysctl kernel.numa_balancing=0` on nodes where processes are explicitly bound. If you keep it on, tune `kernel.numa_balancing_scan_size_mb` instead. The setting `zone_reclaim_mode` is 0 by default on modern kernels. When it is set, allocation reclaims the local node before it uses a remote one. Leave it at 0, except for specific database or NUMA-isolation reasons.

Grace-based systems, such as GH200 and GB200, expose CPU memory as NUMA nodes. Depending on configuration, GPU memory can appear as NUMA nodes too, and the distances differ a lot. The unified, coherent address space removes the need to copy data, but it does not remove the need to place data well. Always read `numactl -H` and the platform guide.

Bind by topology rather than by habit, and check `numactl -H` on every new platform. The machine will tell you where its memory and its GPUs live; the mistake is assuming they live in the same place.

### 8. Huge pages and transparent huge pages

![Huge pages, THP and memory in cgroups, containers and GPU workloads](/img/linux-prelims/13b-hugepages-cgroup-mem.jpg)

*Figure: huge pages, THP modes, memory.max/high, pinned memory and host RAM vs GPU VRAM.*

A database team once asked for huge pages on every node, and the reason was simple. Their working set was large and their TLB was thrashing. Here is the problem a huge page solves. A 256 GiB dataset mapped with 4 KiB pages needs 67 million page-table entries. The TLB can cache only a few dozen of them, so the program misses constantly and pays for a page walk on most accesses.

Huge pages, at 2 MiB and 1 GiB on x86-64, address that problem. They shrink the page table, shorten the walk, and raise TLB reach by 512x or more. The gain is typically 3% to 10%, and it can be larger on memory-heavy workloads. You also see fewer page faults during initial population.

#### Explicit huge pages (hugetlb)

Explicit huge pages are reserved at boot or at runtime, in a dedicated pool. That memory is not swappable, and it does not count as normal available memory. Only applications that ask for huge pages use them. The pool is a reservation, like a block of rooms held for a conference.

```bash
grep -i huge /proc/meminfo                                  # HugePages_Total/Free/Rsvd/Surp, Hugepagesize
echo 1024 | sudo tee /proc/sys/vm/nr_hugepages              # 1024 x 2 MiB = 2 GiB (may fail if memory is fragmented)
sudo sysctl vm.nr_hugepages=1024                            # persist in /etc/sysctl.d
# 1 GiB pages need boot parameters (they must be reserved early): default_hugepagesz=1G hugepagesz=1G hugepages=64
cat /sys/kernel/mm/hugepages/hugepages-1048576kB/nr_hugepages
mount -t hugetlbfs none /mnt/huge -o pagesize=2M           # filesystem interface
# apps: mmap(... MAP_HUGETLB), shmget(SHM_HUGETLB), libhugetlbfs, DPDK, databases (Oracle, PostgreSQL huge_pages=on), VM hypervisors (QEMU -mem-path), NCCL/RDMA in some configurations
```

Use explicit huge pages for VM guests and hypervisors, DPDK and RDMA data planes, large in-memory databases, and workloads that need a guaranteed, predictable page size. Reserve them at boot when you can, because fragmentation makes late reservation unreliable. Size the pool so the rest of the system still has memory. Per-NUMA-node pools live under `/sys/devices/system/node/node*/hugepages/`.

#### Transparent huge pages (THP)

Transparent huge pages, or THP, work differently. The kernel backs large aligned anonymous regions with 2 MiB pages on its own, and it splits or merges them as needed. Applications need no changes, which is why the word transparent appears in the name.

```bash
cat /sys/kernel/mm/transparent_hugepage/enabled      # [always] madvise never
cat /sys/kernel/mm/transparent_hugepage/defrag       # always defer defer+madvise [madvise] never
grep -E 'AnonHugePages|thp_' /proc/meminfo /proc/vmstat
echo madvise | sudo tee /sys/kernel/mm/transparent_hugepage/enabled        # runtime; or boot param transparent_hugepage=madvise
```

The `enabled` setting has three values. `enabled=always` uses huge pages wherever possible. `madvise` applies only to regions where the application calls `madvise(MADV_HUGEPAGE)`. `never` disables THP. The `defrag` setting controls how hard the kernel works, through direct compaction, to find a huge page at fault time.

THP can reduce TLB misses and page faults. That helps throughput workloads such as training, which keep big contiguous tensors in host memory. The price is latency spikes when the kernel compacts memory or `khugepaged` collapses pages. THP can also bloat memory for sparse allocations, because a few touched bytes can pin 2 MiB.

The common guidance is this. Training and throughput nodes take `always`, or `madvise` with frameworks that opt in. **Latency-critical inference servers, databases and Redis take `madvise` or `never`, with `defrag=defer` or `madvise` to avoid synchronous compaction stalls.** Test on your workload, and watch `thp_fault_alloc`, `thp_collapse_alloc` and `compact_stall` in `/proc/vmstat`, along with application tail latency. Set the policy at boot, through a kernel parameter or a `tuned` or systemd-tmpfiles unit, rather than editing `/sys` by hand.

When you use large pinned host buffers, see section 11 for `memlock`.

### 10. Tuning parameters

Defaults are usually sensible, so change a setting only when you have evidence. A default is the vendor's best guess for a typical machine, and a GPU node is not a typical machine, but that is a reason to measure, not a reason to guess. The table lists representative `vm.*` and `kernel.*` settings. The kernel documentation for them lives in `Documentation/admin-guide/sysctl/vm.rst`.

| Parameter | Default | Meaning and GPU-node practice |
|---|---|---|
| `vm.swappiness` | 60 | Bias to swap anonymous pages over dropping cache. 0 to 10 on GPU/HPC nodes |
| `vm.overcommit_memory` / `vm.overcommit_ratio` | 0 / 50 | Overcommit policy; 2 gives strict accounting (usually not for GPU nodes) |
| `vm.min_free_kbytes` | dynamic | Minimum free pool and base of watermarks. Raise moderately on large-RAM nodes to avoid direct-reclaim stalls (for example hundreds of MB to a few GB; test) |
| `vm.watermark_scale_factor` | 10 | Gap between watermarks (0.1% of RAM per unit); raise to wake kswapd earlier |
| `vm.zone_reclaim_mode` | 0 | Leave 0 |
| `vm.vfs_cache_pressure` | 100 | Dentry/inode reclaim aggressiveness |
| `vm.dirty_ratio`, `vm.dirty_background_ratio` (or `_bytes`) | 20 / 10 | Write-back thresholds; use bytes forms on huge-RAM nodes (chapter 1.12) |
| `vm.max_map_count` | 65530 | Max memory mappings per process; **raise (e.g. 262144 to 1048576)** for frameworks and Elasticsearch/JVM/PyTorch loaders with many mmaps (error: "Cannot allocate memory" in `mmap`) |
| `vm.nr_hugepages` | 0 | Explicit huge pages pool |
| `vm.panic_on_oom` | 0 | 1 reboots on OOM (some HPC sites prefer fast failure) |
| `vm.oom_kill_allocating_task` | 0 | Kill the allocating process instead of scanning for the worst |
| `kernel.numa_balancing` | 1 | Disable when binding explicitly |
| `kernel.pid_max` / `kernel.threads-max` | 32768+ / varies | Raise for dense containers and many threads |
| `vm.compact_unevictable_allowed`, `vm.compaction_proactiveness` | | Compaction behaviour (THP stalls) |

The file below is an illustrative starting point for a GPU node. It is a worked example, not a standard. Validate it on a canary node before you roll it out.

```ini
# /etc/sysctl.d/90-gpu-node-memory.conf   (illustrative; validate on a canary node)
vm.swappiness = 1
vm.max_map_count = 1048576
vm.min_free_kbytes = 4194304        # 4 GiB on a 1+ TiB machine; far too much on small ones
vm.watermark_scale_factor = 100
vm.dirty_background_bytes = 1073741824
vm.dirty_bytes = 4294967296
kernel.numa_balancing = 0
```

Kernel command line settings, covered in chapter 1.14, include `transparent_hugepage=madvise`, `default_hugepagesz=1G hugepagesz=1G hugepages=N`, `numa_balancing=disable` and `crashkernel=`. For limits, chapter 1.8 and section 11 cover `LimitMEMLOCK=infinity`. The `ulimit -v`, `-m` and `-d` options exist, but they are crude. Use cgroups instead.

### 11. Memory in cgroups, containers and GPU workloads

#### cgroup v2 memory controller

A container gets its memory from a cgroup, and the cgroup decides when that container is out of memory. That is the key idea of this section: the limit that matters may belong to the group, not to the machine. Read these files to see what a container is allowed to use and what it actually uses.

```bash
cat /sys/fs/cgroup/<path>/memory.max          # hard limit ("max" = none)
cat /sys/fs/cgroup/<path>/memory.high         # throttle/reclaim threshold
cat /sys/fs/cgroup/<path>/memory.low          # protection (best effort); memory.min is a hard protection
cat /sys/fs/cgroup/<path>/memory.current      # current usage (anon + file cache + kernel memory)
cat /sys/fs/cgroup/<path>/memory.stat         # anon, file, kernel, slab, shmem, pgfault, pgmajfault, workingset_*, thp_*
cat /sys/fs/cgroup/<path>/memory.events       # low, high, max, oom, oom_kill (counters)
cat /sys/fs/cgroup/<path>/memory.pressure     # per-cgroup PSI
cat /sys/fs/cgroup/<path>/memory.swap.max / memory.swap.current
echo 1 > /sys/fs/cgroup/<path>/memory.oom.group     # kill the whole group on OOM
```

Two points matter most, and together they explain most container OOM surprises. `memory.current` includes page cache charged to the cgroup. When usage nears `memory.max`, the kernel reclaims the cgroup's own cache first, so high usage is not necessarily a problem. The working set is the real concern, and you find it in `memory.stat` under `anon` and active file. A container whose `anon` approaches `memory.max` will be OOM-killed.

`memory.high` slows the group down before it is killed, through throttling and reclaim. That makes it a good soft limit for batch jobs, because it turns a sudden death into a slowdown you can observe.

In Kubernetes, `resources.limits.memory` sets `memory.max`. `requests.memory` influences scheduling, and it drives `memory.min/low` protection through QoS classes: Guaranteed, Burstable and BestEffort. The same classes set OOM score adjustments, and BestEffort pods are killed first. A memory-backed `emptyDir`, which is tmpfs, counts toward the pod's memory.

Slurm's `--mem`, `--mem-per-cpu` and `--mem-per-gpu` become cgroup limits, through `ConstrainRAMSpace`. Under cgroup v1, the equivalents are `memory.limit_in_bytes`, `memory.usage_in_bytes`, `memory.memsw.*` and `memory.oom_control`.

#### Swap and memory policy summary

The table brings the settings together by node type, so you can compare them side by side. Read it as a set of starting positions, not as law.

| Node type | Swap | Swappiness | THP | NUMA balancing | Limits |
|---|---|---|---|---|---|
| Training / HPC compute | None or minimal | 0 to 10 | `always` or `madvise` (measure) | off, explicit binding | cgroup `memory.max` per job, `memlock` unlimited |
| Inference / latency-critical | None | 0 to 10 | `madvise` or `never`, `defrag=defer` | off, bind | Per-service limits, `memory.high` as early warning |
| Login / shared nodes | Small swap, maybe zram | 10 to 60 | default | default | **Per-user slice `MemoryMax`** (chapter 1.15) |
| Kubernetes workers | Usually off (kubelet requires special setting for swap) | low | per workload | per policy | `systemReserved`/`kubeReserved`, QoS classes, eviction thresholds |

Start from the row that matches your node type, and change it only after you measure.

### How it fails

Use this list as a map from symptom to likely cause. Each entry names the check to run first, so start there. Check the named counters before you change a setting.

1. **Exit code 137 / "Killed".** This is an OOM kill. Check `dmesg -T | grep -i -E 'oom|killed process'` and `memory.events oom_kill`. Then decide whether it was a cgroup OOM, which points to a limit that is too low or a leak, or a global one.
2. **"Free memory is 0" panic.** Someone misread `free`. Look at `available` and PSI instead. The memory is probably cache, and the kernel will hand it back when asked.
3. **System slow, high load, `kswapd` busy or `sys` time high.** Memory pressure is the likely cause, through direct reclaim or THP compaction. Check PSI, `sar -B` and `/proc/vmstat`.
4. **Swapping a GPU job.** The node has swap enabled and swappiness is at its default, so pages from the job are going to disk. Lower swappiness or disable swap, and find the oversized consumer.
5. **Cross-socket slowdown.** One rank is fine and another is slow, and `numastat` shows remote traffic. The loader sits on the wrong NUMA node. Check `numastat -p`, bind with `numactl`, and compare against `nvidia-smi topo -m`.
6. **THP stalls, which show up as periodic latency spikes.** Latency is smooth for a while, then spikes, then recovers. Read the `compact_stall` and `thp_*` counters, then set `madvise` and `defrag=defer`.
7. **Huge pages unavailable at runtime, with `nr_hugepages` lower than requested.** The request looks right, yet the pool is smaller than asked for. Fragmentation is the cause, so reserve them at boot.
8. **`ibv_reg_mr` or pinned allocation fails.** The GPU has room, yet registration returns an error. Check the `memlock` limit with `ulimit -l`, the unit limits, and the container ulimits.
9. **"Cannot allocate memory" with free RAM.** Several limits can cause this. `vm.max_map_count` may be exhausted, or `overcommit_memory=2` may be limiting you. The address-space limit (`ulimit -v`) may be hit, or a cgroup limit may apply. A NUMA bind may point at a full node. A `fork` of a large process may also fail under strict overcommit.
10. **RSS never shrinks after freeing.** The program released the memory in its own accounting, but RSS stays high. Allocator behaviour or Python arenas cause this, and it is not necessarily a leak. Recycle workers or change the allocator.
11. **Dataloader workers each hold a full copy.** Memory grows with every worker you add, instead of staying flat. Reference counts break copy-on-write. Use shared or mmap formats.
12. **`/dev/shm` or tmpfs fills memory.** A job writes temporary files and the node runs out of memory while the files look disposable. Set size limits, and remember that a Memory `emptyDir` works the same way.
13. **Kernel slab leak, with `SUnreclaim` growing.** That points to a driver or kernel bug. Schedule a reboot window, and report it with `slabtop` evidence.
14. **ECC errors accumulate, then the node crashes.** Correctable errors climb in the logs before the failure. Watch the EDAC counters, and replace DIMMs before they fail.
15. **Kubernetes pod OOMKilled below node capacity.** The limit may be set too low, or page cache may be counted. Look at the working set in `memory.stat`. For training pods, set `requests` equal to `limits` to get Guaranteed QoS.
16. **OOM killer picks `sshd` or `kubelet`.** A login or a node daemon dies instead of the job. `OOMScoreAdjust` is missing, or the slices have no protection.

Start with the first symptom that matches, and confirm it with the counters before you change a setting. A symptom is a clue, not a diagnosis.

### Checkpoint questions (20)

<details>
<summary>1. What does virtual memory provide, and how do the MMU, multi-level page tables, and TLB translate a virtual address?</summary>

Virtual memory gives each process its own address space, lets programs run larger than RAM, shares library and file mappings through `mmap`, and offers contiguous virtual addresses. On every access, the CPU checks the **TLB** (*Translation Lookaside Buffer*). A TLB hit returns the physical address in ~1 cycle. A TLB miss makes the hardware **MMU** walk the 4- or 5-level page table tree in RAM (`CR3 -> PGD -> P4D -> PUD -> PMD -> PTE`) and load the result into the TLB. If the PTE is not present, the walk raises a page fault instead.
</details>

<details>
<summary>2. Define `VSZ` (`VIRT`), `RSS` (`RES`), `PSS`, `USS`, and `WSS`, and explain why summing `RSS` across processes is misleading.</summary>

`VSZ` is the total allocated virtual address space. `RSS` is the resident memory mapped in RAM, and it counts shared pages in full. `PSS` (*Proportional Set Size*, in `/proc/PID/smaps_rollup` and `smem`) splits each shared page evenly among the processes that map it. `USS` (*Unique Set Size*) counts only private resident memory. `WSS` (*Working Set Size*) is the part of memory a process actively references. Summing `RSS` counts shared libraries, `tmpfs` and `/dev/shm`, and copy-on-write pages several times over. Summing `PSS` gives true physical usage.
</details>

<details>
<summary>3. What is demand paging, and what is the difference between a minor page fault and a major page fault?</summary>

With demand paging, `malloc()` or `mmap()` reserves virtual address ranges without allocating RAM frames. Physical frames arrive only when a page is first read or written. A **minor page fault** maps a physical page that is already in RAM, such as a newly zeroed anonymous page or a file page already in the cache. It needs no disk I/O. A **major page fault** blocks the thread on storage I/O, either to read an uncached file page or to swap in an anonymous page.
</details>

<details>
<summary>4. What are the three modes of `vm.overcommit_memory` (`0`, `1`, `2`), and why is mode `2` rarely used on GPU nodes?</summary>

Mode `0` is the default. It uses a heuristic that allows reasonable overcommit and rejects single allocations larger than the available virtual capacity. Mode `1` always allows virtual allocations, so `malloc()` never returns `NULL`. Mode `2` enforces strict commit accounting, limited to `swap + vm.overcommit_ratio% of RAM`. You can check it in `/proc/meminfo` through `CommitLimit` and `Committed_AS`. GPU nodes avoid mode `2`, because CUDA runtimes, JVMs and `fork()` of large processes reserve huge virtual address spaces that they never fully touch.
</details>

<details>
<summary>5. In `free -h` and `/proc/meminfo`, what is the difference between `MemFree` and `MemAvailable`?</summary>

`MemFree` is RAM that nothing uses at all. Linux keeps it small, because spare RAM goes to the page cache. `MemAvailable` estimates how much memory new applications can get **without swapping**. It adds `MemFree` to reclaimable page cache (`Cached`) and reclaimable slab (`SReclaimable`). It then subtracts the watermarks and the non-reclaimable `Shmem` and `Mlocked` pages.
</details>

<details>
<summary>6. Trace what Linux does as free memory drops past the `high`, `low`, and `min` watermarks.</summary>

Above `high`, reclaim does not run. When free memory drops below the **`low`** watermark, `kswapd`, the per-node background daemon, wakes up. It reclaims clean page-cache pages, swaps out cold anonymous pages if swap exists (weighted by `vm.swappiness`), and shrinks reclaimable slab caches such as `dentries` and `inodes`. It keeps going until free memory reaches `high`. If allocations outpace `kswapd` and hit the **`min`** watermark, the allocating thread must do **direct reclaim** itself (`pgscand/s`, `allocstall`), which stalls the application. If reclaim fails completely, the **OOM killer** runs.
</details>

<details>
<summary>7. How do `vm.swappiness`, `vm.min_free_kbytes`, and `vm.watermark_scale_factor` control page reclaim?</summary>

`vm.swappiness` ranges from `0` to `200`, with a default of `60`. On GPU nodes, set it to `0` to `10`, or to `1`. It sets the preference for swapping anonymous memory over reclaiming file page cache. `vm.min_free_kbytes` sets the `min` free-memory watermark. `vm.watermark_scale_factor` sets the spacing between `min`, `low` and `high`. Its default of `10` means `0.1%` of RAM, and TiB-scale servers often raise it to `50` to `100`. The wider spacing lets `kswapd` start background reclaim earlier, before threads reach direct reclaim.
</details>

<details>
<summary>8. Why is swap usually disabled or set to minimal `swappiness` on GPU training nodes?</summary>

If part of a GPU training rank's host memory is swapped to disk, each fault stalls that rank for milliseconds. Those stalls hold up the collective `NCCL` operations across every GPU in the job. A fast failure is better. A cgroup OOM (`exit 137`) lets the orchestrator restart or reschedule the job. A whole multi-node cluster limping at 1% GPU utilization is worse.
</details>

<details>
<summary>9. How does the Linux OOM killer select a victim, and how do you use `oom_score_adj` to protect host daemons?</summary>

The kernel scores each candidate from `0` to `1000` in `/proc/PID/oom_score`, roughly in proportion to its share of RAM plus swap. It then adds `/proc/PID/oom_score_adj`, which ranges from `-1000` to `+1000`. Setting `oom_score_adj = -1000` makes a process immune, with a score of `0`. Setting `OOMScoreAdjust=-900` in `sshd.service`, `kubelet.service` and `containerd.service` means the OOM killer picks a workload process instead of a critical node daemon.
</details>

<details>
<summary>10. How do you distinguish a cgroup OOM kill from a global host OOM kill or a NUMA-constrained OOM kill?</summary>

In `dmesg -T` or `journalctl -k`, a cgroup OOM prints `oom-kill:constraint=CONSTRAINT_MEMCG,nodemask=(null),cpuset=...,mems_allowed=...,oom_memcg=/kubepods.slice/...`. It also increments `oom_kill` in that cgroup's `/sys/fs/cgroup/<path>/memory.events`, even when the host has hundreds of GiB free. A global OOM prints `constraint=CONSTRAINT_NONE`, with low host-wide `free:` counts. A NUMA-constrained OOM prints `constraint=CONSTRAINT_MEMORY_POLICY` or `CONSTRAINT_CPUSET` when a pinned NUMA node is full.
</details>

<details>
<summary>11. What is NUMA, how do you inspect a server's NUMA distance matrix and PCIe device affinity, and what do `numastat` counters mean?</summary>

In a NUMA (*Non-Uniform Memory Access*) server, each CPU socket, or sub-NUMA cluster, has local DRAM controllers and PCIe root complexes. Sockets connect through an interconnect, either `UPI` or `Infinity Fabric`/`xGMI`. Remote access runs at `1.3x` to `2.1x` the latency. `numactl --hardware` shows `10` for local and `21` for remote. To find GPU and NIC affinity, use `nvidia-smi topo -m`, `lstopo`, or `/sys/bus/pci/devices/<BDF>/numa_node`. In `numastat`, `numa_hit` is a local allocation as intended. `numa_miss` and `numa_foreign` mean a fallback to another node because the intended node was full. `other_node` means a CPU accessed memory allocated on a remote node.
</details>

<details>
<summary>12. What is the \"first-touch\" NUMA placement rule, how does it cause the GPU data-loader trap, and how do you fix it?</summary>

Under Linux's default local policy, a physical page is allocated on the NUMA node of the CPU core that first writes, or faults, that page. Suppose a data loader runs on socket `0` and faults its batch buffers there, while it feeds a GPU on socket `1`. Then every host-to-device DMA transfer crosses the inter-socket link. To fix it, launch each rank bound to its GPU's NUMA node with `numactl --cpunodebind=$node --membind=$node`. Pin the `DataLoader` workers in `worker_init_fn`, and set `kernel.numa_balancing = 0`.
</details>

<details>
<summary>13. Compare explicit huge pages (`hugetlbfs`) and Transparent Huge Pages (`THP`), and state the recommended THP policy for training vs. inference.</summary>

Explicit huge pages, at `2 MiB` or `1 GiB`, are configured with `vm.nr_hugepages` or boot parameters. They sit in a dedicated pool that cannot be swapped, and applications must opt in with `MAP_HUGETLB` or `hugetlbfs`. THP backs anonymous memory with `2 MiB` pages automatically, and its mode is `[always]`, `madvise` or `never`. Throughput-oriented training nodes benefit from `always` or `madvise`, because they get higher TLB reach. Latency-critical inference servers and databases use `madvise`, or `never`, with `defrag=defer`. That avoids synchronous compaction stalls, which show up as `compact_stall`.
</details>

<details>
<summary>14. Why does a process's `RSS` often remain high after `free()` or Python `del`, and how do `jemalloc` and `tcmalloc` help?</summary>

User-space allocators, such as glibc's ptmalloc and CPython's `pymalloc` with its `256 KiB` arenas, keep freed blocks in internal bins or arenas, ready for future allocations. An arena cannot go back to the OS while a single small object at its top stays live. Preloading `libjemalloc.so.2` or `libtcmalloc.so.4`, or setting `MALLOC_ARENA_MAX=2`, reduces arena fragmentation in multithreaded programs. It also returns unused pages more predictably.
</details>

<details>
<summary>15. Why do `fork()`ed Python `DataLoader` workers duplicate a shared Python `list` dataset in RAM, and how do you keep the dataset shared?</summary>

`fork()` shares the parent's pages copy-on-write, but reading a Python object still writes to it. Each time a worker reads an element of a `list` or `dict`, CPython increments the object's reference count (`ob_refcnt`). That count lives in the object header. The write triggers a copy-on-write fault for the whole `4 KiB` page. To keep the dataset shared, store it in contiguous `NumPy` arrays, `Apache Arrow` tables, `mmap` files, or with `torch.Tensor.share_memory_()`. Workers then read raw bytes without touching Python object headers.
</details>

<details>
<summary>16. How do you read `/proc/pressure/memory` (PSI) and `sar -B` when diagnosing node slowdowns?</summary>

In `/proc/pressure/memory`, `some` is the percentage of wall time, shown as `avg10`, `avg60` and `avg300`, in which at least one task waited on memory. That wait covers reclaim, compaction or swap-in. `full` is the percentage of time when *all* non-idle tasks were stalled. In `sar -B`, a non-zero `majflt/s` shows major page faults. `pgscank/s` shows background `kswapd` scanning. A non-zero `pgscand/s` proves that application threads are blocking in synchronous direct reclaim.
</details>

<details>
<summary>17. In `cgroup v2`, what is the difference between `memory.min`, `memory.low`, `memory.high`, and `memory.max`, and why does `memory.current` include page cache?</summary>

`memory.min` hard-protects memory from reclaim. `memory.low` protects it on a best-effort basis. `memory.high` throttles the cgroup and forces aggressive reclaim before anything is killed. `memory.max` is the hard ceiling, and reaching it triggers a cgroup OOM kill. `memory.current` includes both anonymous memory and file page cache charged to the cgroup. As it nears `memory.max`, the kernel reclaims the cgroup's clean file cache first. To see the real non-reclaimable pressure, look at `anon` in `memory.stat`.
</details>

<details>
<summary>18. What is pinned (page-locked) host memory, why do CUDA and RDMA require it, and what happens if `RLIMIT_MEMLOCK` is too small?</summary>

Pinned memory, created with `mlock()`, `cudaMallocHost()`, or PyTorch `pin_memory=True`, locks physical pages in RAM. The kernel cannot swap or move them. That lets GPUs and RDMA NICs DMA directly, with no intermediate kernel bounce buffer. The result is `2x` to `3x` faster `H2D` and `D2H` bandwidth, and true async overlap with compute. Pinned pages are unevictable, and they show up as `Mlocked` in `/proc/meminfo`. Linux caps them with `RLIMIT_MEMLOCK`, which you read with `ulimit -l`. If the limit is too small, `cudaHostAlloc` or `ibv_reg_mr` fails with an out-of-memory error. That is why AI nodes set `memlock` to `unlimited`, using `LimitMEMLOCK=infinity`.
</details>

<details>
<summary>19. What causes `mmap` or `malloc` to fail with `Cannot allocate memory` (`ENOMEM`) when `free -h` shows plenty of `MemAvailable`?</summary>

Five causes are common. The first is hitting `vm.max_map_count`, whose default is `65530` mappings per process; raise it to `1048576`. The second is hitting `RLIMIT_MEMLOCK` (`ulimit -l`) while pinning memory. The third is hitting a cgroup `memory.max` limit. The fourth is strict overcommit, `vm.overcommit_memory=2`. The fifth is binding with `numactl --membind` to a single exhausted NUMA node.
</details>

<details>
<summary>20. How do you budget host RAM for an 8-GPU training server, and which `/proc/meminfo` fields indicate a kernel/driver memory leak?</summary>

Budget the host RAM as a sum. Start with the OS and daemon reserve, about `~16 GiB`. Then add `num_gpus` x `workers_per_gpu` x the per-worker RSS and prefetch cost. Add the pinned staging buffers, the framework and NCCL host buffers, the dataset page cache, and the `/dev/shm` headroom for checkpoint staging. A kernel or driver leak shows up as `Slab` or `SUnreclaim` that grows steadily. Use `slabtop` to inspect it. A growing `PageTables` or `VmallocUsed` in `/proc/meminfo` points the same way.
</details>

## 1.18 CPU scheduling and cgroups v1 and v2

### 1. CPU basics

![CPU basics and observing CPUs: cores, threads, load, run queue, iowait, steal](/img/linux-prelims/14b-cpu-basics-observe.jpg)

*Figure: CPU topology, load average, run queue, iowait and steal, and how to read mpstat.*

Suppose two identical nodes run the same job, and one of them is consistently slower. Same image, same data, same GPU model. Before you blame the code, look at how the CPU is built, because the layout decides which threads compete for which resources.

Start with the names, since people use them loosely. A **processor**, also called a socket, is the physical chip, and it holds several cores. Each core may offer two or more hardware threads. That trick is **SMT**, short for simultaneous multithreading, and Intel calls its version Hyper-Threading. The hardware threads on one core share its execution units and caches, so they are not two full cores. The operating system sees each hardware thread as a **logical CPU**, and you can count them with `nproc` and `lscpu`.

Caches sit between the core and main memory, and they come in levels, like shelves that grow larger and slower as you move away from the core. **L1** belongs to each core and is split into instruction and data parts. It is about 32 to 64 KiB in size. It answers in about 1 ns. **L2** also belongs to each core, at about 0.5 to 2 MiB. **L3** is shared by a group of cores. It holds tens of MiB and answers in ten-plus ns. Past the caches sits DRAM, which can be local or remote. Remote memory is the NUMA effect from chapter 1.17.

The diagram below shows how these pieces fit together on a two-socket machine.

Read it slowly: two hardware threads share core 0, and each socket has its own local DRAM.

Several ideas decide how much useful work a CPU does per second. As you read them, keep one question in mind: how much of each cycle does your code actually use? Clock rate is the first number people look at, and it is easy to over-read. It counts cycles per second, but what matters is what those cycles do. A faster clock can simply mean more stall cycles spent waiting for memory. The clock also moves with load, temperature and power policy, through turbo and throttling.

A modern core can finish several instructions in one cycle. Pipelining, superscalar width, out-of-order execution and branch prediction make that possible. Think of a factory line, where the goal is to keep every station busy at once. A mispredicted branch throws away the pipeline work it caused, the way a wrong batch sends work back to the start.

**IPC**, or instructions per cycle, sums up that efficiency in one number. When IPC is low, below about 0.2 to 0.5, the CPU is mostly stalled, usually on memory. Then faster memory, better locality or fewer memory accesses help. When IPC is high, above about 1 to 2, the CPU is busy executing. The gain then comes from running fewer instructions, through a better algorithm, vectorisation or compiler options. The `perf stat` command reports IPC.

Utilisation counts every cycle that is not idle. That includes the cycles spent waiting on memory. So a CPU at 100% busy is not necessarily 100% efficient. Keep the two ideas apart in your head, because most CPU tuning mistakes come from mixing them up.

SMT lets two hardware threads share one core. Each thread gets less than a full core when its sibling is busy. The gain depends on the workload. SMT typically adds 10% to 30% throughput, but it can be a loss for latency-sensitive or memory-bound jobs. The scheduler tries to spread load, so that each core has one busy thread before it uses a sibling. Some HPC and AI sites disable SMT in the BIOS, or leave sibling CPUs idle, to get predictable per-thread performance.

User time and kernel time tell you what kind of work the CPU does. Compute-heavy jobs, such as training or simulation, spend about 95 to 99% of their time in user code. I/O-heavy servers show high system time, because of system calls, interrupts and the network stack. When a profile surprises you, this ratio is often the first clue about where to look.

Saturation is the state where runnable threads wait for a CPU. Unlike disks, CPUs degrade gracefully near 100%. The scheduler can prioritise and preempt, but latency still rises as the queue grows.

Threads and processes trade off differently. Threads share memory, so communication is cheap and the overhead is small. The cost is that one bug can crash all of them. Processes isolate each other, but they cost more to talk to and each one uses more memory. Python's GIL limits CPU parallelism inside threads, which is why data loaders use processes. Native libraries, such as PyTorch ops, BLAS and NCCL, are multithreaded.

Priority inversion happens when a low-priority thread holds a lock that a high-priority thread needs. Picture a junior engineer holding the only key to a room that the lead needs, while someone unrelated keeps asking the junior questions. A medium-priority thread then keeps running, and the high-priority thread waits. The fix is priority inheritance, using `PTHREAD_PRIO_INHERIT` mutexes or `PI` futexes.

Microarchitecture bugs, such as the Spectre and Meltdown family, can cost CPU performance. Setting `mitigations=off` trades security for speed. That is a security decision, not a tuning knob, so make it deliberately.

### 2. The Linux scheduler

![The Linux scheduler: run queues, load average, context switches, steal time, cgroup CPU control and diagnostic flow](/img/linux-prelims/14-cpu-scheduler.jpg)

*Figure: scheduler run queues, load average, saturation, steal, cgroup v2 CPU control and a diagnostic flow.*

#### Run queues, time sharing, preemption, load balancing

Picture a busy node where more threads want to run than there are CPUs. Something has to decide which threads run now and which ones wait. That is the scheduler's job.

The scheduler is the kernel subsystem that assigns runnable threads, called tasks, to logical CPUs. It does three jobs, and the rest of this section takes them one at a time. The first is **time sharing**. When more tasks are runnable than there are CPUs, each one gets slices of time, so that all of them make progress. The system timer interrupt, `scheduler_tick`, drives the accounting and the preemption decisions. Chapter 1.8 covers the clock tick.

The second job is **preemption**. When a higher-priority task becomes runnable, for example after an I/O completion wakes it, the scheduler may interrupt the running task. The new task then runs at once, which lowers its latency. The third job is **load balancing**. It moves tasks between CPUs, so that no CPU sits idle while another one has a queue.

Modern kernels keep a **run queue** for each CPU. A run queue is simply the list of runnable tasks waiting for that CPU. CFS keeps its queue as a red-black tree ordered by virtual runtime, so the next task to run is always at the left edge. Per-CPU queues do two useful things at once. They avoid a global lock, and they keep a task on the CPU where its data is cached. That second effect is called **cache warmth**, and it is a soft form of CPU affinity. On a NUMA machine, the queues also keep a task near the node where its memory lives.

The cost is that the balancer must sometimes move tasks. The kernel skips a move when the expected cost is higher than the benefit, so a cache-hot task is not moved lightly. The kernel uses **scheduling domains** that mirror the hardware topology: SMT siblings, cores that share an L3, and sockets or NUMA nodes. Migrations are cheap within a core, more expensive within a socket, and strongly resisted across NUMA nodes.

The time a runnable task waits for a CPU is **scheduler latency**, also called run-queue latency. It is the signal that CPUs are saturated. The thread states that matter here are running, which means on a CPU; runnable, which means waiting for a CPU; and sleeping, which means waiting for something else. Chapter 1.8 covers these states. When a node feels slow, look at scheduler latency first, because it shows whether tasks are queuing for a CPU.

#### Scheduling classes and policies

Suppose a real-time job spins on a CPU, and the shell you need to fix it stops responding. That happens when the scheduling class is wrong for the job. Each task has a **scheduling policy**, and each policy belongs to a **class**. The classes are strictly ordered, so a task in a higher class always runs before any task in a lower class.

| Class (highest first) | Policies | Meaning |
|---|---|---|
| **Stop** | (kernel internal) | Migration/stop tasks |
| **Deadline** | `SCHED_DEADLINE` | Earliest-deadline-first with parameters runtime, deadline, period: "run for R within D every P"; admission-controlled; for hard-ish real-time |
| **Real-time** | `SCHED_FIFO`, `SCHED_RR` | Fixed priority 1 to 99. FIFO runs until it blocks or is preempted by a higher priority; RR round-robins among equals with a time slice. A busy real-time task **starves everything of lower priority** on that CPU, including the shell you need to fix it. `RLIMIT_RTTIME` and the RT bandwidth limit (`kernel.sched_rt_runtime_us`, default 950000 of 1000000 µs) provide a safety valve |
| **Fair (CFS/EEVDF)** | `SCHED_OTHER`/`SCHED_NORMAL`, `SCHED_BATCH`, `SCHED_IDLE` | The default for ordinary processes: time-sharing weighted by nice. `BATCH` is for CPU-bound jobs (less preemption of others on wake-up). `IDLE` runs only when nothing else wants the CPU |
| **Idle** | (idle task) | Runs when nothing else is runnable; halts the CPU to save power |

Read the table from the top, and notice where the real-time class sits: above every fair task. That position is what makes it both powerful and dangerous. A real-time thread does not share politely with the rest of the machine; it takes the CPU and keeps it.

The commands below let you check and change the policy of a task.

```bash
chrt -p $$                          # policy and priority of this shell
sudo chrt -f 50 ./latency_task      # run with SCHED_FIFO priority 50
sudo chrt -r 10 -p PID              # set RR priority on a running task
chrt -m                             # priority ranges per policy
ps -eo pid,cls,rtprio,ni,pri,comm | head      # CLS: TS (normal), FF (FIFO), RR, B (batch), ISO, IDL, DLN
ulimit -r; cat /proc/sys/kernel/sched_rt_runtime_us /proc/sys/kernel/sched_rt_period_us
```

Use real-time policies sparingly. Reserve them for genuinely latency-critical threads, and combine them with CPU isolation and `RLIMIT_RTTIME`. Container runtimes usually forbid real-time priorities unless you configure them to allow it. Kubernetes needs `--cpu-rt-runtime` settings with cgroup v1's `cpu.rt_runtime_us`. That file is not available in v2, which is a known limitation: real-time work inside containers on v2 is hard.

#### Nice values and weights

Suppose you start a long build on a shared workstation, and the editor in the next terminal slows to a crawl. Nice values are the first tool for that kind of competition. The **nice value** runs from -20 to +19, with 0 as the default. It is the user-visible priority for the fair class. Each nice step changes the task's **weight** by about 25%.

The weight at nice 0 is 1024. At nice 19 it is about 15. At nice -20 it is about 88761. So under contention, a nice -5 task gets roughly 3x the CPU of a nice 0 task. Look at how far apart the ends are: at nice 19 a task is almost invisible next to a nice -20 one.

Nice matters only when tasks compete for the same CPU. When CPUs sit idle, changing nice changes nothing. Use `nice -n 10 cmd` to start a command at a lower priority, and `renice -n 10 -p PID` to change a running one. Chapter 1.8 covers both commands.

Since Linux 2.6.38, **autogroup** groups tasks by session. Its purpose is to stop a `make -j` in one terminal from drowning the interactive shells in other terminals. The side effect is that nice between sessions behaves per group, not per process. You can inspect this in `/proc/PID/autogroup` and the `kernel.sched_autogroup_enabled` setting. On a systemd host, cgroups provide the real weighting between services, through `CPUWeight`.

#### CFS and EEVDF

Consider a latency-sensitive service that sleeps between requests. How the scheduler handles its wake-ups decides how quickly it answers the next one.

The Completely Fair Scheduler, or CFS, was the default fair scheduler from Linux 2.6.23 until roughly 6.6. CFS tracks each task's **virtual runtime**, or `vruntime`. That is the time a task actually ran, scaled inversely by its weight. Tasks sit in a red-black tree ordered by `vruntime`. The scheduler always picks the leftmost task, which is the one that has had the least CPU relative to its weight. A nice -5 task's `vruntime` grows more slowly, so it stays near the left and runs more.

CFS has no fixed time slice. The target latency decides the slices. That is the period in which every runnable task should run once. The period scales with the number of tasks, and a minimum granularity applies. CFS also has one known weakness. A task that has slept for a long time has a very low `vruntime`. When it wakes, it can run for a long time and hurt other latency-sensitive tasks. Wake-up preemption heuristics try to compensate.

**EEVDF**, or Earliest Eligible Virtual Deadline First, merged in Linux 6.6. It is now the fair-class scheduler of newer distributions. EEVDF replaces most of those heuristics with an explicit model. A task is eligible if it has not received more than its fair share. Among the eligible tasks, the scheduler picks the one with the earliest virtual deadline. That deadline comes from the requested slice length and the weight. Tasks with short slices get earlier deadlines, so they see lower latency. The result is better wake-up latency for interactive tasks, without per-heuristic tuning.

For you, the interfaces stay the same. Nice, the cgroup `cpu.weight` and `cpu.max` all work as before. Some `sched_*` debug tunables under `/sys/kernel/debug/sched/` differ, such as `base_slice_ns`. Latency for mixed workloads is better. Check the kernel with `uname -r`, and read `/sys/kernel/debug/sched/features` to see which scheduler you run.

#### Load balancing and migration cost

Picture a data loader whose threads keep moving between cores, though nobody asked them to. Each move throws away the cache contents the thread has built up. Migration is a real cost, and load balancing is the reason it happens.

Per-CPU queues need rebalancing, or one CPU would hold a long queue while another sits empty. The kernel does this in three ways. It balances periodically, on the tick. It balances when a CPU goes idle, which is called idle balance or newidle. It also balances at wake-up, when wake-affine chooses where to run a woken task, near the waker or its previous CPU. Balancing walks the scheduling domains from the smallest, the SMT siblings, to the largest, the NUMA nodes.

Migrating a task across cores loses its L1 and L2 cache contents. Migrating it across sockets also loses locality to its memory. The kernel may later move the pages too, through NUMA balancing. Frequent migration is a real overhead for latency-sensitive and memory-bound code. Pin such threads with affinity, and keep their memory local.

For AI workloads, the pattern is one rank per GPU, pinned to the cores and memory closest to that GPU. Slurm's `--cpu-bind` and `--gpu-bind=closest` options, and the Kubernetes CPU Manager static policy, both implement this pattern.

The diagram shows idle balance in action. CPU 2 has nothing to run, so the balancer can pull Task D from the queue on CPU 0. The pull is cheap inside an SMT or L3 domain, and strongly resisted across NUMA nodes.

If a latency-sensitive thread keeps moving between cores, pin it with affinity and keep its memory local.

#### Interrupts and softirqs

Sometimes one CPU is busy with network work, and the application threads on that core slow down. The interrupt path is the likely cause, not your code.

Hardware interrupts come from the NIC, NVMe and GPU. They run on the CPU they are routed to, and they preempt whatever runs there. Their deferred work runs as **softirqs**. A softirq is the second half of an interrupt: the driver does the urgent part at once and schedules the rest to run a moment later, which is what `ksoftirqd` handles. Network receive processing is one example. Heavy network or storage traffic can take whole cores in interrupt context. You see this as `hi` and `si` in `top` and `mpstat`.

To control where interrupts land, use **IRQ affinity**. Read `/proc/irq/N/smp_affinity_list` and `/proc/interrupts`. For network queues, check the RSS and RPS settings with `ethtool -l` and `ethtool -L`, and with `/sys/class/net/eth0/queues/rx-*/rps_cpus`. Keep interrupts away from the cores that feed GPUs. The `irqbalance` daemon spreads IRQs for you, but it can fight manual pinning. Either stop it or give it a policy with `IRQBALANCE_BANNED_CPUS`.

Use `watch -n1 'grep -E "mlx|nvme|eth" /proc/interrupts'` to watch the NIC and NVMe interrupt counts. Run `mpstat -P ALL 1` and look for one CPU with high `%soft`. Then check `cat /proc/softirqs` to see which softirq is busy.

Before you pin any workload, check where its interrupts land, so that the cores feeding the GPUs stay clear.

### 3. Observing CPUs

Suppose a node's load average looks alarming, and a colleague asks whether the CPUs are actually busy. Several commands can answer that question, and each one shows a different part of the picture. The block below lists the most useful ones.

```bash
nproc; lscpu; lscpu -e                 # topology: socket/core/CPU, NUMA node, cache sizes, SMT siblings
cat /sys/devices/system/cpu/cpu0/topology/thread_siblings_list     # which CPUs are SMT siblings
uptime                                 # load averages 1/5/15 min
mpstat -P ALL 1                        # per-CPU %usr %sys %iowait %irq %soft %steal %idle: find the hot CPU
vmstat 1                               # r (runnable), us sy id wa st
top -H                                 # threads; press 1 for per-CPU; I toggles Irix mode (CPU % relative to one core or all)
pidstat -u -t 1                        # per-thread CPU, %usr %system %wait (time runnable but waiting for CPU) %CPU, CPU
cat /proc/pressure/cpu                 # PSI: some avg10=...  (tasks waiting for CPU)
perf stat -e cycles,instructions,cache-misses,context-switches,cpu-migrations ./prog    # IPC and migrations
sudo turbostat --quiet --interval 5    # actual frequencies, C-states, package power, temperature (Intel/AMD)
grep -E 'MHz' /proc/cpuinfo | head; cpupower frequency-info
sudo perf sched record -- sleep 5; sudo perf sched latency | head      # per-task scheduling delay
sudo runqlat 10 1; sudo runqlen 10 1    # BCC: histogram of scheduler latency; run-queue length (bcc-tools)
```

Each command answers a different question, so read them with a question in mind. Some ask how busy the CPUs are, and others ask how much of that busy time is really waiting. Here is how to read the most useful ones.

The **load average** from `uptime` is an exponentially smoothed count of tasks that are running, runnable, or in uninterruptible sleep (`D`). It is the first number people quote and the easiest one to misread. Compare it with the number of logical CPUs. A load of 90 on 64 CPUs may mean queuing. It may also mean many `D` tasks stuck on I/O, which chapter 1.8 covers.

With `mpstat -P ALL`, one CPU at 100% while the others sit idle points to a single-threaded bottleneck. It can also mean that interrupts are pinned to one core, so check `%soft` and `%irq` for that case. On a VM, `%steal` means the hypervisor ran other guests on your vCPU. Sustained steal on a cloud instance is a sign of a noisy neighbour or an over-committed host. `%iowait` is idle time with I/O outstanding, which makes it a poor metric, as chapter 1.13 explains.

The `%wait` column from `pidstat -u`, in newer sysstat, and the output of `perf sched` or `runqlat` give you **scheduler latency**. That is the true measure of CPU saturation. A non-zero **PSI cpu `some`** value means runnable tasks waited. Container CPU limits add another form of saturation, which is throttling. Section 7 covers throttling.

IPC comes from `perf stat`, or from `pmcarch`, and it tells you how efficiently the CPU works. The `pmcarch` tool prints `K_CYCLES`, `K_INSTR`, `IPC`, `BR_RETIRED`, `BR_MISPRED`, `BMR%`, `LLCREF`, `LLCMISS`, and `LLC%`. In SP Chapter 6, `IPC = 0.91` appears with `BMR% = 3.44` and `LLC% = 73.45`. When IPC is below about 0.5, suspect memory stalls from NUMA, cache misses or the TLB. Then consider huge pages, binding and data layout. A training job whose host threads show high CPU use and low IPC is memory-bound on the host.

Clock speed is the next thing to check. `turbostat` shows clocks that are lower than you expect. The cause may be a power cap, thermal throttling (look for "cpu clock throttled" in `dmesg`), or a power-saving governor.

To find where the CPU time goes, profile the node. Sample at 49 or 99 Hz with `perf record -F 99 -a -g -- sleep 30`. You can also run `perf script flamegraph -a -F 99 sleep 10`, or `bpftrace -e 'profile:hz:49 { @[ustack] = count(); }'`. The helpers `cpudist`, `hardirqs`, `softirqs` and `tlbstat` answer narrower questions. Then view a flame graph, where the plateaus show where the CPU time goes. Collect both kernel and user stacks, and use frame pointers, as chapter 1.11 section 7 explains. See chapter 1.24 and SP Section 6.5.4 for more on profiling.

#### The method for CPU problems

When a CPU problem lands on your desk, a fixed sequence keeps you from guessing. Step 1 monitors utilisation and saturation for each CPU, using `mpstat`, PSI and `runqlat`. Include limits and throttling in containers. Step 2 applies the USE method: check utilisation, saturation and errors. Errors include machine-check and EDAC events, offlined CPUs and thermal events. Use `dmesg`, `mcelog` or `rasdaemon` to find them.

Step 3 characterises the workload. Look at the user-to-system ratio, the syscall rate and the context-switch rate. Voluntary switches mean the thread blocked, and involuntary ones mean it was preempted. `pidstat -w` shows both. Also look at the interrupt rate and the thread count. Step 4 profiles the code to see which parts burn the cycles. If the job is CPU-bound, Step 4 also does cycle analysis with IPC and stall types.

Step 5 reviews the static setup. Check the CPU model, microcode, the BIOS power, SMT and NUMA settings, the kernel version and scheduler, the governors, the mitigations and the cgroup limits. Step 6 tunes priority, binding, isolation and limits. Step 7 runs micro-benchmarks only to establish the limits of the machine, with tools such as `sysbench cpu` and `stress-ng`. Benchmarks often test compiler flags more than CPUs, so read their results with care.

Finish the first three steps before you tune anything. A tuning change made without measurements is only a guess.

### 4. Controlling placement and priority

#### Affinity

Suppose a data loader keeps landing on busy cores while other cores sit idle. Affinity lets you say which CPUs a process may use.

```bash
taskset -c 0-7 ./prog                  # start on CPUs 0..7
taskset -cp 8-15 PID                   # move a running process (all its threads: -a)
taskset -pc PID                        # show affinity list
numactl --cpunodebind=1 --membind=1 ./prog      # node-level CPU + memory binding (chapter 1.17)
cat /proc/PID/status | grep -E 'Cpus_allowed_list|Mems_allowed_list'
python3 -c 'import os; os.sched_setaffinity(0, {0,1,2,3}); print(os.sched_getaffinity(0))'
```

Affinity passes down to children and to threads created later. A cgroup `cpuset` (section 6) restricts the allowed set from outside, and affinity can only narrow that set, never escape it. Think of the cpuset as the fence around a field, and affinity as the spot inside the field where you choose to stand.

A few pitfalls catch people out. Pinning on a shared host can collide with other tenants who pin the same cores, so contention rises while other CPUs stay idle. Pins can also go stale after hardware or topology changes. Pinning a multithreaded process to fewer cores than it has busy threads causes contention. Choose deliberately between pinning to both SMT siblings and pinning to one thread per core. One thread per physical core avoids SMT contention. OpenMP, MKL and BLAS thread pools can oversubscribe as well, so check `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OMP_PROC_BIND` and `OMP_PLACES`.

### 5. Control groups: the idea

![cgroups v2: hierarchy, controllers, systemd slices and Kubernetes requests and limits mapping](/img/linux-prelims/15-cgroups.jpg)

*Figure: cgroups v2 hierarchy and rules, cpu and memory controllers, systemd slices, and Kubernetes mapping.*

Suppose you want to give a whole service a fixed CPU budget, but that service forks many helper processes. A `nice` value acts on one process at a time, so it cannot express a budget for the group.

A **control group**, or **cgroup**, is a kernel mechanism. It groups processes and applies resource accounting and limits to the group as a whole. Where `nice` and `ulimit` act on a single process, a cgroup gives a set of processes a combined budget. These 40 processes together may use at most 4 CPUs and 16 GiB. The difference is like telling one person to work more slowly versus giving a whole department a fixed number of hours for the week.

Cgroups are the basis of container resource limits, such as Docker `--cpus` and `--memory`, and of Kubernetes requests and limits. They also confine Slurm jobs, and systemd uses them for resource control, such as `CPUQuota=` and `MemoryMax=`. Chapter 1.15 covers that. Cgroups are a kernel feature that does not depend on systemd, but on modern systems systemd manages most of them.

Cgroups form a **tree**, also called a hierarchy. The tree appears as a special filesystem under `/sys/fs/cgroup`. Each directory is a cgroup, so creating a directory creates a group. The files inside that directory are its interface. The `cgroup.procs` file lists the member PIDs, and the other files set limits or show statistics. A process belongs to one cgroup at a time, and its children inherit that membership.

**Controllers**, also called subsystems, are the resource-specific parts. They include `cpu`, `cpuset`, `memory`, `io` and `blkio`, `pids`, `hugetlb`, `rdma`, `devices`, `freezer`, `perf_event`, `net_cls` and `net_prio` in v1, and `misc`.

#### v1 versus v2

A GPU node that works on one distribution can behave differently on the next, because the cgroup layout may change under your tools. Knowing which version you run is the first step.

| | cgroups v1 | cgroups v2 |
|---|---|---|
| Hierarchies | **One hierarchy per controller** (`/sys/fs/cgroup/cpu/`, `/memory/`, `/blkio/`, ...) | **A single unified hierarchy**; each group can enable several controllers |
| Process membership | A process may be in a different group in each hierarchy (up to one per controller) | A process is in **exactly one** cgroup |
| Mount | many mounts (tmpfs of `cgroup` mounts) | one `cgroup2` mount at `/sys/fs/cgroup` |
| Processes in non-leaf groups | Allowed | **"No internal processes" rule**: only leaf cgroups (or the root) may contain processes when child controllers are enabled; interior nodes only distribute resources |
| Controller enabling | Implicit by mount | Explicit: write `+cpu +memory` into the parent's `cgroup.subtree_control` |
| CPU interface | `cpu.shares` (relative), `cpu.cfs_quota_us`/`cpu.cfs_period_us`, `cpuacct` separate | `cpu.weight` (1 to 10000, default 100), `cpu.max` ("quota period"), `cpu.stat` |
| Memory interface | `memory.limit_in_bytes`, `memory.usage_in_bytes`, `memsw`, `kmem` | `memory.max`, `memory.high`, `memory.low`, `memory.min`, `memory.current`, `memory.swap.max`, `memory.events`, unified accounting incl. kernel memory, page cache and swap |
| I/O | `blkio` (throttle works on direct I/O only; weights need CFQ/BFQ) | `io.max`, `io.weight`, works with buffered writeback (with cgroup-aware writeback) |
| Pressure info | none | `*.pressure` (PSI) files per group |
| Delegation | messy | clean: delegate a subtree to a less-privileged owner |
| Status | Legacy; kept for compatibility | **Default** on current distributions (RHEL 9, Ubuntu 22.04+, Debian 11+, Fedora) |

Why did the design change? In v1, each controller had its own tree, and a process could sit at a different place in each one. That sounds flexible, but the flexibility was almost never used, and it let controllers interact badly. v2 is simpler and more capable: one tree, easier to reason about and easier to delegate. A controller that is in use in v1 cannot be used in v2 at the same time. Hybrid systems mount both, usually at `/sys/fs/cgroup/unified`. They run systemd on v1 and add a v2 hierarchy for specific controllers.

Check which version you have with these commands.

```bash
stat -fc %T /sys/fs/cgroup/          # cgroup2fs = pure v2; tmpfs = v1 or hybrid
mount | grep cgroup
cat /proc/self/cgroup                # v2: single line "0::/path"; v1: many lines "N:controller:/path"
cat /sys/fs/cgroup/cgroup.controllers
grep cgroup /proc/filesystems
# switch (boot parameter): systemd.unified_cgroup_hierarchy=1 (v2) or =0 (v1); on RHEL 8 default was v1, RHEL 9 is v2
```

Older container tooling expects v1. That includes old Docker, Kubernetes before 1.25/1.19 support, some NVIDIA container toolkit and GPU monitoring tools, old cAdvisor, and Java before 15/jdk8u372 container awareness. Check compatibility before you move a fleet to v2. This is why the version check above is worth running on every node you touch.

### 6. cgroups v2 by hand

![cgroups v2 by hand and the CPU controller: weight, quota, throttling](/img/linux-prelims/15b-cgroups-v2-cpu-controller.jpg)

*Figure: cgroup v2 files, delegation, cpu.weight, cpu.max, cpu.stat throttling.*

Before you trust a container runtime with your cgroups, build one yourself. The files are plain text, and once you have created a group by hand you will know which file to read when a pod behaves strangely. The steps below need root, so work in a throwaway VM.

```bash
cd /sys/fs/cgroup
cat cgroup.controllers                 # controllers available here: cpuset cpu io memory hugetlb pids rdma misc
cat cgroup.subtree_control             # controllers enabled for children
sudo mkdir demo && ls demo             # creating a directory creates a cgroup; the kernel populates the files
echo "+cpu +memory +pids" | sudo tee cgroup.subtree_control    # enable controllers for the children of the root
cat demo/cgroup.controllers
echo $$ | sudo tee demo/cgroup.procs   # move this shell into the group (one PID per write)
cat /proc/self/cgroup                  # 0::/demo
```

Read the commands as small changes to the tree. The `mkdir` creates a group, and the kernel fills it with files. Writing to `cgroup.subtree_control` enables controllers for the children. Writing a PID to `cgroup.procs` moves that process into the group. Nothing here needs a daemon, which is the point: the filesystem itself is the interface.

Every cgroup has the same core files. The table lists the ones you will use most.

| File | Meaning |
|---|---|
| `cgroup.procs` | PIDs in the group (write a PID to move it; moves the whole process, all threads) |
| `cgroup.threads` | Thread IDs (only for "threaded" cgroups) |
| `cgroup.controllers` | Controllers available to this group |
| `cgroup.subtree_control` | Controllers enabled for children |
| `cgroup.events` | `populated 0/1`, `frozen`; pollable to learn when a group becomes empty |
| `cgroup.type` | `domain` (normal), `domain threaded`, `threaded`, `domain invalid` |
| `cgroup.max.depth`, `cgroup.max.descendants` | Limits on the subtree |
| `cgroup.freeze`, `cgroup.kill` | Freeze all processes; kill them all (kernel 5.14+) |
| `cgroup.stat` | Number of descendants and dying descendants |

Remove a cgroup with `rmdir`, not `rm -r`, and only after it has no processes and no children. The kernel refuses while either condition is unmet. Dying cgroups can linger until their memory pages are reclaimed.

#### The no-internal-processes rule and delegation

Suppose a rootless container runtime needs to create groups inside its own corner of the tree. The kernel lets you hand over that corner without handing over the whole tree.

In v2, a cgroup that enables controllers in `cgroup.subtree_control` cannot also hold processes, except the root. Put processes in leaves instead. Think of a branch in the tree: it can pass resources down to the branches below it, or it can hold a workload, but not both. So `/slice/service-a/` holds processes, and `/slice/` only organises them. That is why a container runtime or systemd creates a leaf scope or service for each workload. If `echo +cpu > cgroup.subtree_control` fails with "Device or resource busy", the group still holds processes. Move them into a child first.

**Delegation** lets an unprivileged user or a container manager run a subtree. You `chown` the directory and the files `cgroup.procs`, `cgroup.subtree_control` and `cgroup.threads` to that owner. With systemd, you set `Delegate=yes` on the unit. The delegatee can create descendants and set limits within the budget the parent grants, but it cannot exceed that budget. Rootless containers and Kubernetes pods rely on this. A runtime must not touch cgroups outside its delegated subtree.

Never run a second manager of the same cgroup tree. A custom script that writes under `/sys/fs/cgroup/system.slice` while systemd owns that tree causes conflicts. That single-writer rule is why Kubernetes uses one cgroup driver, either `systemd` or `cgroupfs`. The kubelet and the container runtime must use the same one, as section 9 explains.

Before you write to any cgroup file, check who owns that part of the tree.

### 7. The CPU controller: weight, quota and throttling


#### Weight (shares): relative fairness

Suppose two sibling groups compete for the same CPU. How much each one gets depends on its weight, and only when both groups are busy. A weight is a promise about proportions, not a cap.

`cpu.weight` runs from 1 to 10000, with a default of 100. Its v1 equivalent is `cpu.shares`, which defaults to 1024. The weight sets a group's proportion only under contention, and only among siblings. Take two sibling groups with weights 100 and 300. When both want more CPU than they get, they receive 25% and 75% of it. If one group goes idle, the other may use everything. Weights are hierarchical, so a group's share is relative to its siblings at each level.

This is the mechanism behind the Kubernetes CPU request, which is converted into shares or weight. A weight never wastes capacity, and it never limits anything on its own. On an idle machine it is invisible; under pressure it decides the split.

#### Quota: hard ceiling (CFS bandwidth control)

Picture a service with a hard budget of two CPUs' worth of time, even on a machine where other CPUs sit idle. That is what a quota does, and the quota is the ceiling that counts.

`cpu.max` takes the form `$MAX $PERIOD`, in microseconds. The default is `max 100000`. The value `200000 100000` means the group may use up to 200 ms of CPU time per 100 ms period. That is two CPUs' worth, summed across all its threads. The v1 equivalents are `cpu.cfs_quota_us` and `cpu.cfs_period_us`. The quota is the Kubernetes CPU limit, and it is what Docker's `--cpus` sets.

```bash
echo "200000 100000" | sudo tee /sys/fs/cgroup/demo/cpu.max     # at most 2 CPUs
echo 50  | sudo tee /sys/fs/cgroup/demo/cpu.weight              # half the default weight under contention
echo "max 100000" | sudo tee /sys/fs/cgroup/demo/cpu.max         # remove the ceiling
cat /sys/fs/cgroup/demo/cpu.stat
# usage_usec, user_usec, system_usec, nr_periods, nr_throttled, throttled_usec, nr_bursts, burst_usec
```

Here is how throttling works. Each period, the group receives its quota and hands it out to the per-CPU run queues in slices. The slice size is `sched_cfs_bandwidth_slice_us`, which defaults to 5 ms. When the group uses up its quota before the period ends, every thread in the group pauses until the next period starts. That happens even when other CPUs sit idle. Think of a fuel allowance for a car: once it is spent, the car waits for the next fill-up even if the road is empty.

Take a program with 16 busy threads and a 2-CPU quota. It burns the 200 ms of quota in about 12.5 ms. Then it sleeps for 87.5 ms of every period.

That leads to three consequences. The first is that average utilisation looks low, at about 2 CPUs, but tail latency is awful. Request handlers can stop for up to a full period.

The second is that more threads make it worse, not better. Thread pools sized from `nproc` oversubscribe, because `nproc` reports the host's CPUs rather than the limit. Go (`GOMAXPROCS`), Java before container support, OpenMP and Python's `os.cpu_count()` all need the limit passed in or detected. The tools for that are `automaxprocs`, `-XX:ActiveProcessorCount` and `OMP_NUM_THREADS`.

The third is a kernel detail. Bugs before 5.4, with the slice-expiry fix, caused throttling even when quota went unused. So use a recent kernel. The `cpu.max.burst` setting, in kernel 5.14 and later, lets a group save unused quota for short bursts.

To detect throttling, compare `nr_throttled` with `nr_periods` in `cpu.stat`, and check `throttled_usec`. Container metrics from cAdvisor show the same thing, in `container_cpu_cfs_throttled_periods_total` and `container_cpu_cfs_periods_total`. You can also read the group's PSI file, `cpu.pressure`.

Two rules of thumb follow from this. For latency-sensitive services, a common practice is to set CPU requests, which become weights, and to avoid tight limits. Generous limits are the other option. For batch and AI jobs, limits protect your neighbours, but make sure data-loader and communication threads are counted. Whether to run without CPU limits is still debated. The answer depends on whether noisy-neighbour protection or tail latency matters more. It also depends on the CPU Manager static policy, which gives exclusive cores to Guaranteed pods and makes quota irrelevant for them.

The diagram traces one throttling period from start to finish.

Notice that the average looks healthy while the pauses hide inside each period.

#### cpuset: which CPUs and memory nodes

Sometimes a job needs specific cores, not just a share of time. That is what a cpuset does. A quota says how much time a group may use; a cpuset says where that time may be spent.

`cpuset.cpus` and `cpuset.mems` restrict the CPUs and NUMA nodes a group may use. `cpuset.cpus.effective` and `cpuset.mems.effective` show what is actually in force, after parent constraints and hotplug. In v1 the files are `cpuset.cpus`, `cpuset.mems`, `cpuset.cpu_exclusive` and `cpuset.memory_migrate`. v2 adds **partitions**. Setting `cpuset.cpus.partition` to `root` or `isolated` makes a group with exclusive CPUs. An isolated partition comes out of the parent's scheduler load balancing. That gives you a runtime alternative to `isolcpus`.

```bash
echo "+cpuset" | sudo tee /sys/fs/cgroup/cgroup.subtree_control
echo 4-7 | sudo tee /sys/fs/cgroup/demo/cpuset.cpus
echo 0   | sudo tee /sys/fs/cgroup/demo/cpuset.mems        # NUMA node 0 only
cat /sys/fs/cgroup/demo/cpuset.cpus.effective
```

An empty `cpuset.cpus` inherits the parent's value. A cpuset gives placement, which is a hard allow-list, and it does no throttling. So it suits a job that must run on cores 4 to 7. A quota suits a job that may run on any cores, as long as it gets 4 CPUs' worth of time. Slurm's `task/cgroup` and the Kubernetes CPU Manager use cpusets for exclusive cores.

#### Other controllers in brief

Each controller has its own set of files, and each file enforces a different part of the limit. The table lists the rest.

| Controller | Key v2 files | Notes |
|---|---|---|
| `memory` | `memory.max` (hard limit, triggers cgroup OOM), `memory.high` (throttling limit, reclaim pressure before OOM), `memory.low`/`memory.min` (protection), `memory.current`, `memory.stat`, `memory.events` (`oom`, `oom_kill`, `high`, `max`), `memory.swap.max`, `memory.oom.group` | Counts anon, page cache, kernel memory, swap. See chapter 1.17 for OOM; **pinned/GPU-registered host memory and hugetlbfs count differently**: a data loader with large pinned buffers hits `memory.max` sooner than expected |
| `io` | `io.max` (`MAJ:MIN rbps= wbps= riops= wiops=`), `io.weight`, `io.latency`, `io.stat`, `io.pressure` | Works for buffered writes with cgroup-aware writeback; needs a blk-mq scheduler for weights (BFQ/`io.cost`) |
| `pids` | `pids.max`, `pids.current` | Stops fork bombs; Kubernetes `podPidsLimit` |
| `hugetlb` | `hugetlb.2MB.max`, `hugetlb.1GB.max` | Cap huge-page use |
| `rdma` | `rdma.max`, `rdma.current` | Limits RDMA/IB verbs resources per group |
| `misc` | `misc.max` | Scalar resources, e.g. SEV ASIDs |
| `devices` | v1 `devices.allow/deny`; v2 implemented as **eBPF programs** attached to the cgroup | Which device nodes (e.g. `/dev/nvidia*`) the group may open; this is how container runtimes expose GPUs to a container, and why GPU access can break after a v2 migration or a systemd reload that rewrites device rules |
| `freezer` | v1 `freezer.state`; v2 `cgroup.freeze` | Pause an entire group |

Pay attention to the memory row. Pinned, GPU-registered host memory and hugetlbfs count differently. So a data loader with large pinned buffers can hit `memory.max` sooner than you expect.

**GPUs are not a cgroup controller.** Device access is controlled through the devices cgroup, which allows nodes such as `/dev/nvidia0`, `/dev/nvidiactl` and `/dev/nvidia-uvm`. Runtime hooks, such as the NVIDIA Container Toolkit, complete the picture. GPU quantity is controlled by the Kubernetes device plugin and scheduler, and by Slurm GRES with `ConstrainDevices=yes`. Chapter 1.22 and Part 7 cover this.

#### PSI and monitoring per cgroup

When a container feels slow, you need to know which resource it lacks. Per-group pressure files answer that question.

Each cgroup has `cpu.pressure`, `memory.pressure` and `io.pressure`, which are PSI files. PSI stands for pressure stall information, and the name is literal: it measures time lost to waiting. Each one reports values in the form `some avg10=... avg60=... avg300=... total=...`. `some` means at least one task stalled. `full` means all non-idle tasks stalled. PSI per cgroup is the best signal that a container is starved for a resource. It also drives `systemd-oomd` and the Kubernetes node-pressure eviction for memory.

Tools include `systemd-cgls`, `systemd-cgtop`, `cat /proc/PID/cgroup`, `docker stats`, `kubectl top pod` and `crictl stats`. The `lscgroup` and `cgget` commands come from libcgroup.

Before you raise a limit, check the group's pressure file to confirm which resource is short.

### 8. Systemd, Docker, Slurm and the cgroup tree

![Systemd, Docker, Slurm and the cgroup tree](/img/linux-prelims/16a-cgroup-tree.jpg)

*Figure: how systemd, Docker and Slurm place workloads in the cgroup tree.*

Most of the time you do not create cgroups yourself. systemd, Docker and Slurm create them for you, and you need to know where they land. You may never have written a line under `/sys/fs/cgroup`, yet every service and every container on your node lives in a group that someone else created.

systemd owns the tree on most systems. It organises the tree into **slices**. `-.slice` is the root, `system.slice` holds services, `user.slice` holds login sessions, and `machine.slice` holds VMs and containers. Services and **scopes** sit inside the slices. A scope groups processes that were created outside systemd, such as a container or a login session. The diagram shows one part of this layout. Every process on the node ends up in one of these branches, so the tree is also your first map when a limit looks wrong.

Notice that Kubernetes gets its own slice, `kubepods.slice`, with a branch for each QoS class.

Systemd resource directives map onto cgroup files. `CPUWeight=` maps to `cpu.weight`, and `CPUQuota=200%` maps to `cpu.max`. `AllowedCPUs=` maps to `cpuset.cpus`. `MemoryMax=`, `MemoryHigh=` and `MemoryLow=` map to the memory files. `IOWeight=` and `IOReadBandwidthMax=` map to the I/O files, and `TasksMax=` maps to `pids.max`. `Delegate=`, `DevicePolicy=` and `DeviceAllow=` complete the list. Chapter 1.15 covers resource control in more detail.

To experiment, use `systemctl set-property --runtime unit CPUQuota=50%`, or `systemd-run --scope -p CPUQuota=100% -p MemoryMax=2G command`. The second is the quick fairness fence: it starts one command inside its own transient scope with the limits you name, and leaves the rest of the tree alone. Watch the result with `systemd-cgls` and `systemd-cgtop`.

**Slurm**, covered in Part 6, can confine jobs through cgroups. Set `ProctrackType=proctrack/cgroup` and `TaskPlugin=task/cgroup,task/affinity`. In `cgroup.conf`, set `ConstrainCores=yes`, `ConstrainRAMSpace=yes`, `ConstrainDevices=yes` and `ConstrainSwapSpace=yes`. Then set `CgroupPlugin=autodetect` or `cgroup/v2`. Each job gets a cgroup under the `slurmstepd` tree, with its cores, memory and GPUs confined. Memory overshoot triggers an OOM kill of the job step, which is reported as `OUT_OF_MEMORY`. Slurm must match the cgroup version that the node actually mounts. Support for v2 needs a sufficiently recent Slurm, so check the version matrix for your site.

**Docker and containerd** create a cgroup for each container. A single `docker run` command can set several limits at once, such as `docker run --cpus 2 --cpu-shares 512 --cpuset-cpus 0-3 --memory 8g --memory-swap 8g --pids-limit 512 --device /dev/nvidia0 --gpus all`. The runtime, runc, creates a cgroup for the container, writes the limits, and moves the container's init process into it. With the systemd driver, the cgroup is a transient scope named `docker-<id>.scope`.

Inside the container, `/proc/self/cgroup` shows `0::/`. That is the cgroup namespace view, which chapter 1.19 explains. `/sys/fs/cgroup/cpu.max` shows the container's own limit. Tools that read `/proc/cpuinfo` or `nproc` still see the host's CPUs, unless you use lxcfs or a runtime that understands limits.

Before you blame a limit for odd behaviour, look at the cgroup tree from inside the container and from the host.

### 9. Kubernetes and cgroups

![Kubernetes and cgroups: QoS classes, requests and limits mapped to cgroup files, throttling and OOM](/img/linux-prelims/16b-k8s-cgroups.jpg)

*Figure: Kubernetes QoS, requests/limits to cgroup files, throttling, pod OOM and troubleshooting.*

A pod asks for a certain amount of CPU and memory. On the node, that request turns into a number in one of the files you met in section 6. The kubelet and the container runtime do the translation, and they do it differently depending on the cgroup version.

The table shows how a pod spec maps to cgroup files in each version. Read each row as a question: what does your pod spec ask for, and which file on the node enforces it?

| Pod spec | cgroup v1 | cgroup v2 |
|---|---|---|
| `requests.cpu: 500m` | `cpu.shares = 512` (milli × 1024 / 1000) | `cpu.weight` (converted from shares to the 1 to 10000 range) |
| `limits.cpu: 2` | `cpu.cfs_quota_us = 200000`, period 100000 | `cpu.max = 200000 100000` |
| `requests.memory` | used for scheduling and eviction; `memory.min` only with the MemoryQoS feature on v2 | same |
| `limits.memory: 4Gi` | `memory.limit_in_bytes` | `memory.max` |
| `pids` via kubelet `podPidsLimit` | `pids.max` | `pids.max` |
| Hugepages requests | `hugetlb.*.limit_in_bytes` | `hugetlb.*.max` |

The QoS class comes from the requests and limits you set. It decides a pod's position in the cgroup tree, and its order for OOM and eviction. A **Guaranteed** pod sets requests equal to limits for every container, for both CPU and memory. A **Burstable** pod sets some request or limit, but the values are not all equal. A **BestEffort** pod sets none. Check which class your pods land in before you set limits.

The kernel's OOM score adjustment, `oom_score_adj`, follows the class. Guaranteed pods get -997, BestEffort pods get 1000, and Burstable pods fall in between. So BestEffort pods die first.

With the kubelet flag `--cpu-manager-policy=static`, Guaranteed pods that request integer CPUs get **exclusive cores**. Those cores come out of the shared pool and are set through a cpuset. Combine this with the Topology Manager, using the `single-numa-node` or `best-effort` policy. The Memory Manager and the Device Manager help too. Together they align CPU, memory and GPUs or NICs to one NUMA node. This is the standard recipe for GPU training pods that need stable host-thread performance. Reserve system cores with `--reserved-cpus`, or with `kubeReserved` and `systemReserved`. Part 5 covers Kubernetes in more detail.

The cgroup driver must match across the stack. Set `cgroupDriver: systemd` or `cgroupfs` in the kubelet, and the container runtime must use the same driver. For containerd, that means `SystemdCgroup = true` in `config.toml`. On systemd hosts, always use `systemd`, so there is one writer of the tree. A mismatch can produce nodes that run but behave strangely under resource pressure, or a kubelet that fails to start. Kubernetes supports cgroup v2 as GA from 1.25. Use a kernel 5.8 or newer, and preferably 5.14 or newer. Run `crictl info` and `stat -fc %T /sys/fs/cgroup` to see what your node really runs.

Several gotchas catch people out. CPU limit throttling is the first one, covered in section 7. Memory limits count page cache, so a container can look like it leaks memory that is only cache. The kernel reclaims that cache at the limit, but alerts fire first. Use the working set instead, and check `inactive_file` in `memory.stat`. An `OOMKilled` status with exit 137 is a different event from a node-level eviction. Limits can also make `nproc`-sized thread pools oversubscribe.

Finally, the NVIDIA device plugin and containers can lose GPU access after `systemctl daemon-reload`, or after a cgroup driver mismatch, because the device rules reset. The fix is `nvidia-ctk runtime configure --runtime=containerd --cdi.enabled`, plus matching driver settings. Verify this against the current NVIDIA Container Toolkit docs, and check both settings if you run kubelet and containerd together.

### 10. Troubleshooting

When a node gets slow, start with the flowchart below. It walks you through the first questions to ask, in the order that saves the most time.

Read the flowchart from the top, one question at a time. Each answer sends you to a different family of fixes.

Some failures show up again and again. If `echo ... > cgroup.subtree_control` fails, the group still has processes, or the parent has not enabled that controller yet. Enable controllers from the top down. If a controller is missing in v2, it is probably mounted in a v1 hierarchy, which is hybrid mode. It can also be unsupported by the kernel config, so check `cat /proc/cgroups`.

If a process will not move into a group, the first suspect is the identifier. You may have written a TID, a thread ID, instead of a PID. The target may be a threaded or invalid cgroup. You may also lack write permission on the common ancestor's `cgroup.procs`, because the v2 delegation rule requires write access to the closest common ancestor.

A limit can look ineffective inside a container. Often the tool reads the host's `/proc`. Check `/sys/fs/cgroup` from inside the container instead. A Docker or Kubernetes install that fails after a distro upgrade usually means the distro moved to v2. Old tools, such as cAdvisor, Docker before 20.10, NVIDIA toolkit before 1.4 and some monitoring agents, can misbehave on v2.

If `dmesg` shows `sched: RT throttling activated`, a real-time task has used its 95% share. Fix the task, not the limit. Interference between system services and workload cores is another cause. Check systemd `CPUAffinity`, `tuned` isolation and the `irqbalance` ban mask.

Finally, a large `nr_dying_descendants` value in `cgroup.stat` means dying cgroups are piling up after heavy container churn. Their memory has not been reclaimed yet, and this is a known source of slowdowns. The effect depends on the kernel version.

### 12. Common mistakes

These are the mistakes that show up most often in this chapter. Check your work against each one before you tune anything.

- Treating CPU utilisation as efficiency. Stall cycles count as busy time, so a busy CPU can still do little work.
- Reading the load average without counting `D` tasks and without comparing it to the logical CPU count.
- Setting tight CPU limits on latency-sensitive or highly threaded services.
- Pinning threads without considering SMT siblings, IRQs or NUMA memory.
- Using real-time priorities without isolation or bandwidth limits.
- Running two cgroup managers, such as a script plus systemd, or mismatched Kubernetes and containerd drivers.
- Assuming `nproc` reflects the container limit.
- Forgetting that v2 forbids processes in non-leaf groups that have controllers enabled.
- Disabling mitigations, or enabling `nohz_full`, without understanding the security or kernel-config consequences.

### 13. Interview angles

Use these questions to test your understanding. After each one, you will find the points a good answer should cover.

- "Explain how a Kubernetes CPU limit is enforced, and why a pod can be throttled at 30% average usage." The answer covers CFS bandwidth, the period, bursts across threads, and `nr_throttled`.
- "cgroup v1 versus v2: what changed, and why does it matter for GPU nodes?" The answer covers the unified hierarchy, eBPF device control, PSI, delegation and tooling compatibility.
- "Requests versus limits at the kernel level." The answer compares shares or weight with quota.
- "How would you give a training job stable CPU performance?" The answer covers CPU Manager static, Topology Manager, IRQ isolation, governors, SMT, binding to the GPU-local NUMA node, and avoiding quota.
- "The load average is high but the CPUs are idle." The answer points to uninterruptible sleep and I/O.
- "CFS versus EEVDF in one paragraph."

### Checkpoint questions (20)

<details>
<summary>1. What is the difference between a processor socket, a physical core, an SMT hardware thread, and a logical CPU?</summary>

A processor **socket** (package) holds several physical **cores**. With **SMT** (*Simultaneous Multithreading*, also called Hyper-Threading), each physical core presents two or more **hardware threads**. Those threads share the core's execution units and its L1 and L2 caches. Linux schedules tasks onto each hardware thread as a separate **logical CPU**, which you can see with `nproc` and `lscpu -e`.
</details>

<details>
<summary>2. Why can `100%` CPU utilization be inefficient, and what does an `IPC` below `0.5` versus above `1.0` tell you?</summary>

Picture a CPU that reads 100% busy. OS CPU utilization counts every non-idle cycle, including the **memory-stall cycles** spent waiting on cache misses or DRAM fetches. So a busy CPU can still be inefficient. An **IPC** (*instructions per cycle*, measured with `perf stat`) below about `0.5` means the CPU is mostly stalled on memory. The fixes are NUMA binding, huge pages or cache-friendly data layouts. An IPC above about `1.0` to `2.0` means the CPU is busy retiring instructions. Then you optimize with better algorithms, SIMD vectorization or compiler flags.
</details>

<details>
<summary>3. Name the five Linux scheduling classes in strict priority order and explain the danger of `SCHED_FIFO` / `SCHED_RR`.</summary>

From highest to lowest, the classes are (1) **Stop**, which handles kernel migration and stop tasks, (2) **Deadline** (`SCHED_DEADLINE`), (3) **Real-time** (`SCHED_FIFO` and `SCHED_RR`, with priorities `1` to `99`), (4) **Fair** (`CFS` and `EEVDF`, covering `SCHED_NORMAL`/`SCHED_OTHER`, `SCHED_BATCH` and `SCHED_IDLE`), and (5) **Idle**. Real-time tasks strictly preempt the Fair class. So a spinning `SCHED_FIFO` thread starves every normal process on that CPU, including `sshd` and your shell. The RT bandwidth safety valve limits this, using `kernel.sched_rt_runtime_us = 950000` out of `1000000 µs`.
</details>

<details>
<summary>4. How do `nice` values (`-20` to `+19`) map to scheduler weights, and what does `autogroup` do?</summary>

Each `nice` step changes a task's scheduler weight by about `25%`. Nice `0` has weight `1024`, nice `-20` has `88761`, and nice `+19` has `15`. A `nice -5` task, with weight `3121`, gets roughly `3x` the CPU share of a nice `0` task, but only when the two compete on the same CPU. With `kernel.sched_autogroup_enabled`, tasks are grouped by session or TTY. So a parallel build such as `make -j` in one terminal does not starve interactive shells in another.
</details>

<details>
<summary>5. How does CFS (`vruntime`) pick the next task to run, and what did EEVDF (Linux 6.6+) improve?</summary>

**CFS** (*Completely Fair Scheduler*) tracks each task's weighted **virtual runtime**, where `vruntime = actual_runtime * 1024 / weight`. It keeps the tasks in a red-black tree on each CPU, and it always runs the leftmost one, which has the smallest `vruntime`. **EEVDF** (*Earliest Eligible Virtual Deadline First*, Linux `6.6+`) first decides which tasks are *eligible*, meaning they have received no more than their fair share. Then it picks the eligible task with the **earliest virtual deadline**. That deadline depends on the requested slice length and the weight. The result is lower wake-up latency for latency-sensitive threads, and no brittle heuristics are needed.
</details>

<details>
<summary>6. Why do Linux use per-CPU run queues and scheduling domains, and why is cross-NUMA task migration costly?</summary>

Per-CPU run queues avoid contention on a global scheduler lock. They also keep a task on the CPU where its L1 and L2 caches are warm. **Scheduling domains** mirror the hardware topology: SMT siblings, then a shared L3 cache, then the socket, then the NUMA nodes. Load balancing prefers cheap local migrations. It strongly resists moving a thread across sockets, because the thread then loses its L1, L2 and L3 cache state, and its local DRAM access too.
</details>

<details>
<summary>7. What is scheduler (run-queue) latency, and which four tools measure it?</summary>

Scheduler latency is the time a runnable task, in the `R` state, spends waiting in a run queue before it gets onto a CPU core. Four tools measure it. The first is `/proc/pressure/cpu`, through the PSI `some` value. The second is the `%wait` column from `pidstat -u 1`. The third is `runqlat` and `runqlen` from BCC or bpftrace, which show histograms. The fourth is `perf sched record` followed by `perf sched latency`.
</details>

<details>
<summary>8. What does the Linux load average (`uptime`) actually count, and what does `%steal` in `mpstat` mean?</summary>

Unlike other Unix systems, Linux counts running tasks and runnable tasks that wait for a CPU. It also counts tasks in uninterruptible sleep, the `D` state, which wait on disk, NFS or lock I/O. In `mpstat -P ALL 1`, `%steal` is the percentage of time a virtual CPU had runnable work, but the hypervisor ran another guest or a host task instead.
</details>

<details>
<summary>9. How do hardware interrupts and `softirqs` steal cycles from GPU data loaders, and how do you isolate them?</summary>

NIC and NVMe interrupts run on the core their IRQ is routed to. They also trigger `NET_RX` and `BLOCK` softirqs. Both preempt the user-space threads on that core, which shows up as `%irq` and `%soft` in `mpstat -P ALL 1` and in `/proc/interrupts`. To isolate the workload cores, set `/proc/irq/N/smp_affinity_list`, or use the boot parameter `irqaffinity=0-1`. Set `IRQBALANCE_BANNED_CPUS` too, so that `irqbalance` does not move IRQs back onto the GPU-feeding cores.
</details>

<details>
<summary>10. Compare boot-time and runtime CPU isolation mechanisms (`isolcpus`, `nohz_full`, `rcu_nocbs`, and `cpuset` partitions).</summary>

`isolcpus=2-15` removes cores from general scheduler load balancing. `nohz_full=2-15` turns off the periodic timer tick when a single task runs on an isolated core. `rcu_nocbs=2-15` moves kernel RCU callback processing to the housekeeping cores. In cgroup v2, setting `cpuset.cpus.partition` to `isolated` creates an exclusive, isolated CPU partition at runtime, with no reboot.
</details>

<details>
<summary>11. How do CPU frequency governors (`performance` vs `powersave`) and deep C-states affect GPU cluster workloads?</summary>

Frequency governors, set with `cpupower frequency-set -g performance`, control the P-state clock scaling. Deep idle **C-states** power down the core's logic when it is idle. They add wake-up latency of tens of microseconds when a thread, or an RDMA or GPU completion, wakes the core. GPU nodes therefore run the `performance` governor and cap deep C-states, with `processor.max_cstate=1` or `intel_idle.max_cstate=1`, to remove wake-up jitter. Verify the actual clocks, and any thermal or power throttling, with `sudo turbostat`.
</details>

<details>
<summary>12. What is the structural difference between `cgroups v1` and `cgroups v2`, and how do you check which version a host is running?</summary>

`cgroups v1` mounts a separate hierarchy for each resource controller, such as `/sys/fs/cgroup/cpu`, `/memory` and `/blkio`. A process can sit in a different path for each controller. `cgroups v2` mounts a single unified hierarchy at `/sys/fs/cgroup`, and every process belongs to exactly one cgroup. To check your host, run `stat -fc %T /sys/fs/cgroup/`, which prints `cgroup2fs` on v2. On v2, `/proc/self/cgroup` shows a single `0::/path` line.
</details>

<details>
<summary>13. State the `cgroup v2` \"no internal processes\" rule and how controllers are enabled down the tree.</summary>

In `cgroup v2`, a non-root cgroup that enables controllers for its children, by writing `+cpu +memory` to its `cgroup.subtree_control`, cannot hold processes itself. Processes must live only in **leaf** cgroups, and interior nodes only distribute resource budgets. If the group still lists PIDs in `cgroup.procs`, enabling `subtree_control` fails with `EBUSY` (`Device or resource busy`).
</details>

<details>
<summary>14. Contrast `cpu.weight` and `cpu.max` in `cgroup v2`.</summary>

`cpu.weight` runs from `1` to `10000`, with a default of `100`, and it corresponds to the Kubernetes `requests.cpu`. It is a work-conserving relative share. It divides CPU cycles in proportion among competing siblings under contention. A group can still use `100%` of the idle CPUs when its siblings are quiet. `cpu.max`, written as `$MAX $PERIOD` with a default of `max 100000`, corresponds to the Kubernetes `limits.cpu`. You can think of `cpu.weight` as a share and `cpu.max` as a fence. It is a non-work-conserving hard ceiling, a CFS bandwidth quota. It throttles the group once the quota is spent, even if every other CPU on the machine is idle.
</details>

<details>
<summary>15. Explain quantitatively why a container with `cpu.max = "200000 100000"` (`2` CPUs) and `16` threads experiences `87.5 ms` pauses at low average CPU usage.</summary>

Suppose you run a container with `cpu.max = "200000 100000"`. That grants `200 ms` of total CPU time per `100 ms` wall-clock period. When `16` threads wake up together, they burn `16 * 12.5 ms = 200 ms` of quota in just **`12.5 ms`** of wall-clock time. After that, the kernel throttles, or pauses, all `16` threads for the remaining **`87.5 ms`** of the `100 ms` window. The `nr_throttled` and `throttled_usec` counters in `cpu.stat` climb quickly.
</details>

<details>
<summary>16. Why do thread pools inside containers often oversubscribe CPUs, and how do you fix it in Python, OpenMP/PyTorch, Go, and Java?</summary>

Inside a container, `/proc/cpuinfo`, `nproc` and `os.cpu_count()` still report the **host's** total logical CPU count, such as `128`, instead of the container's `cpu.max` quota, such as `4` cores. So runtimes start `128` threads that throttle each other right away. To fix it, check `len(os.sched_getaffinity(0))` and `/sys/fs/cgroup/cpu.max`. Then set `OMP_NUM_THREADS`, `MKL_NUM_THREADS` or `torch.set_num_threads()`. Check these values before you tune any thread count. In Go, use `GOMAXPROCS` through `automaxprocs`. In Java, use the container-aware `-XX:ActiveProcessorCount` flag.
</details>

<details>
<summary>17. How does `cpuset` (`cpuset.cpus` and `cpuset.mems`) differ from `cpu.max`, and what is `cpuset.cpus.partition=isolated`?</summary>

`cpuset.cpus` and `cpuset.mems` bind a cgroup to a specific set of physical CPU cores and NUMA memory nodes. They involve no CFS quota time-slicing and no throttling. In `cgroup v2`, setting `cpuset.cpus.partition=isolated` turns those cores into an exclusive partition. The partition is removed from the parent's scheduler load balancing.
</details>

<details>
<summary>18. How are GPUs and `/dev/nvidia*` device nodes controlled under `cgroup v1` versus `cgroup v2`?</summary>

The Linux kernel has no `gpu` cgroup controller for GPU compute or memory slices. Instead, container runtimes and Slurm (with `ConstrainDevices=yes`) limit which `/dev/nvidia*` character device nodes a cgroup may open or control with `ioctl()`. In `cgroup v1`, this uses the `devices.allow` and `devices.deny` files. In `cgroup v2`, it uses eBPF `BPF_PROG_TYPE_CGROUP_DEVICE` programs attached to the cgroup.
</details>

<details>
<summary>19. How does Kubernetes map Pod `requests` and `limits` to QoS classes (`Guaranteed`, `Burstable`, `BestEffort`) and `kubepods.slice`?</summary>

A pod is **`Guaranteed`** when every container sets `requests` equal to `limits` for both CPU and memory. Its cgroup sits under `kubepods-pod<uid>.slice`, and its `oom_score_adj` is `-997`. A pod is **`Burstable`** when at least one request or limit is set, without full equality. It sits under `kubepods-burstable.slice`. A pod is **`BestEffort`** when no requests or limits are set. It sits under `kubepods-besteffort.slice`, and its `oom_score_adj` is `1000`. With kubelet `--cpu-manager-policy=static` and the Topology Manager, `Guaranteed` pods that request integer CPUs get exclusive, NUMA-aligned `cpuset` cores.
</details>

<details>
<summary>20. Why must `kubelet` and `containerd` use the same cgroup driver (`systemd`), and what happens after `systemctl daemon-reload` if GPU CDI/device rules are misconfigured?</summary>

Under `cgroup v2`'s single-writer rule, `systemd` owns `/sys/fs/cgroup`. If the `kubelet` uses `cgroupfs` while `containerd` uses `systemd` (`SystemdCgroup = true`), two managers write conflicting cgroup trees. Also, when `systemd` manages container scopes, a `systemctl daemon-reload` can re-evaluate unit device policies. That can strip the `/dev/nvidia*` eBPF permissions from running containers. The exception is a setup where the NVIDIA Container Toolkit is properly integrated with `containerd`, using `--cdi.enabled` and the `systemd` cgroup driver.
</details>
