---
id: "tr-linux-02"
title: "Memory, CPU scheduling and cgroups"
sidebar_label: "2. Memory and CPU"
sidebar_position: 2
description: "Virtual memory, swap, the OOM killer, NUMA, the CPU scheduler and cgroups."
---

# Memory, CPU scheduling and cgroups

## 1.17 Memory management: virtual memory, NUMA, huge pages, OOM

### Basics before you start

In simple words, memory is where a program keeps the data it is working on. The kernel decides how much memory each program gets, and when it must take some back.

Six terms come up in this part.

- **RAM.** Random access memory is the fast, short-term memory of a machine. Its contents are lost when the power goes off. A GPU server can hold a terabyte or more of it.
- **Physical and virtual memory.** Physical memory is the real RAM chips. Virtual memory is the address space that each program sees as its own. The kernel links the two. A program can ask for 4 GB without that RAM being used at once, because the kernel fills in real memory only when the program writes to it.
- **Page.** The kernel hands out memory in small blocks called pages. A common page is 4 KiB. Think of pages as the boxes the kernel packs memory into.
- **Page cache.** When a program reads a file, the kernel keeps a copy in spare RAM, so the next read is fast. That copy is the page cache. The kernel can drop it at any time, because the file is still on disk. A server whose RAM looks full, but is mostly cache, is usually healthy.
- **Swap.** Swap is space on disk that the kernel uses as overflow for memory that a program is not using right now. Disk is much slower than RAM, so a program that touches swapped memory stalls. When a machine spends most of its time moving pages in and out of swap, that is called thrashing.
- **OOM kill.** OOM stands for out of memory. When the kernel cannot free enough memory, it stops a process with `SIGKILL`. The process gets no warning and no chance to clean up.

A tiny example. A program calls `malloc` for 1 GiB. The `free -h` output barely changes at first, because nothing has been written yet. RAM use rises only as the program fills the buffer.

Why this matters on a GPU node: a model loader or a training job can need far more RAM than its own work. The kernel then decides who keeps memory and who gets stopped, so you need to know what the kernel counts.

### 1. Memory at a glance

![Memory at a glance: where data lives](/img/tr/linux-02/15-memory-hierarchy.jpg)

*Figure 1.17.1. The memory hierarchy, NUMA placement, and where page cache, swap and pinned memory sit.*

A process sees one large, private block of addresses, but those addresses land in several places. Some sit in RAM, some wait on disk, and some are only promises. Four ideas carry the chapter, and most later sections return to one of them.

1. **Virtual memory** gives each process the illusion of a large private address space. The kernel and hardware map pieces of that space to physical RAM only when they are needed.
2. **RAM is a cache** for disk and swap. The kernel fills spare memory with file data and reclaims it under pressure. Free memory that sits unused is wasted memory.
3. **Locality matters twice.** It matters at the CPU-cache level, through temporal and spatial locality, and at the socket level, through NUMA locality. Where a page lives decides how fast every access is.
4. **Limits are enforced per cgroup**, not only per machine. A container can be OOM-killed while the host still has lots of RAM free.

When a process is slow or killed, ask which of these four ideas explains it before you touch any setting. In practice, the answer is usually the second or the fourth.

### 2. Virtual memory and paging

![Virtual memory and paging](/img/tr/linux-02/01-virtual-memory.jpg)

*Figure 1.17.2. Virtual to physical translation, the TLB, page faults and the main memory counters.*

A program can ask for far more memory than the machine has free, and the request still succeeds. Main memory is the physical RAM in the machine, also called DRAM. Virtual memory is an abstraction that each process and the kernel see as their own address space. Most of that address space is not populated. Resident memory is the part of it that currently sits in RAM. The rest is only a promise that the kernel can fill in later, and the promise costs nothing until a program touches it.

Memory also comes in two kinds. Anonymous memory has no file behind it. It holds the heap, the stacks, and `mmap` regions created with `MAP_ANONYMOUS`. File-backed memory maps a file, such as program text, libraries, `mmap`ed data, or the page cache.

A page is the unit the hardware maps, and it is normally 4 KiB. Huge pages are larger units, at 2 MiB and 1 GiB. A page fault happens when a program touches a virtual page that is not yet mapped to a physical page. It is a normal event, and it is often cheap. Paging means moving pages between RAM and storage. In Linux, swapping means paging anonymous memory out to a swap device or file. Linux does not swap whole processes; it moves individual pages. Segments are the areas inside an address space with a purpose: text, data, heap, stacks and mappings.

#### Why virtual memory

Each process gets private memory no matter what the others do (isolation). Programs can be larger than RAM, or only partly resident (oversubscription). The system can keep one physical copy of library code and share it among many processes (sharing). Files can be read and written as memory through `mmap`, and programmers get contiguous addresses. The cost is address translation, and the hardware handles that.

#### Translation: page tables, MMU and TLB

The CPU cannot use a virtual address directly. Its MMU translates each virtual address into a physical address, and it relies on page tables that the kernel keeps in RAM. The tables form a multi-level tree, with four or five levels on x86-64: PGD, P4D, PUD, PMD and PTE. A 64-bit virtual address is split into an index for each level, plus a page offset.

Walking that tree reads one entry per level from RAM, so a naive translation would add four or five extra memory accesses to every access. The TLB, the translation lookaside buffer, avoids most of that cost. It is a small, very fast cache of recent translations inside the CPU. A TLB hit costs almost nothing. A TLB miss triggers a hardware page-table walk, which takes tens to hundreds of cycles, and can take a hundred nanoseconds if the table entries themselves miss the CPU caches. The TLB holds only a limited number of entries, for example 64 for 4 KiB data pages. Its reach is the entry count times the page size, so with 4 KiB pages the reach stays small, and a program with a multi-gigabyte working set misses constantly.

Huge pages, at 2 MiB and 1 GiB, multiply the reach and also shorten the walk. That is why they matter for AI workloads with tens or hundreds of gigabytes of host memory. Section 8 returns to this.

#### Demand paging, page faults, memory states

Linux hands out virtual memory right away, but it gives out physical memory only when a page is touched. This is called demand paging. A call to `malloc(1<<30)`, or an `mmap` of a gigabyte, consumes almost no RAM until those pages are written. Each virtual page sits in one of four states: unallocated, allocated but not mapped (nobody has touched it yet), mapped to RAM, or mapped to swap after being paged out. Moving from allocated but unmapped to mapped is a page fault.

Faults come in two kinds, and the difference is cost:

- **Minor fault**: The kernel satisfies it without any I/O. Examples are a new zero page for the heap, or mapping a file page or shared library page that is already cached. These are cheap and frequent.
- **Major fault**: The kernel must read from storage. Examples are the first touch of an uncached file-backed page, or swapping an anonymous page back in. This is slow, taking milliseconds on spinning disks and tens to hundreds of microseconds on flash, and the thread blocks while it waits.

Two sizes help you read process memory, and people mix them up constantly. Virtual size, shown as VSZ or VIRT, counts everything allocated. Resident set size, or RSS, counts only the part in RAM. Shared libraries, `shmget` or shared `mmap`, and tmpfs are counted in the RSS of every process that maps them, so summing RSS over processes overstates real use. PSS, or proportional set size, divides shared pages among their users, so the sum comes out right. You can read it from `/proc/PID/smaps_rollup`, `smem`, or `pmap -X`. USS, or unique set size, counts only private memory.

The working set size, or WSS, is the memory a process actively uses. Performance collapses when the WSS exceeds available RAM. It improves greatly when the working set fits in the CPU caches. No standard WSS metric appears in common tools, which report RSS instead. The `wss` tool estimates it using idle-page tracking.

#### Overcommit

Linux can grant more virtual memory than RAM plus swap. Programs reserve far more address space than they ever touch, so the kernel makes that bet. The setting `vm.overcommit_memory` controls the policy.

| Value | Policy |
|---|---|
| `0` (default) | Heuristic: refuse only obviously excessive single requests; everything else succeeds |
| `1` | Always allow (never fail `malloc`; used by some HPC/scientific and Redis-style setups) |
| `2` | Strict: total committed virtual memory limited to swap + `vm.overcommit_ratio`% of RAM (or `vm.overcommit_kbytes`); allocations fail with `ENOMEM` when exceeded |

Only the value `2` enforces a hard limit. Overcommit defers the failure: instead of `malloc` returning `NULL`, memory runs out later, at first touch, and then the OOM killer (section 5) picks a victim. With `2`, allocation errors show up early and predictably. Many programs misbehave under strict limits, though, including programs that reserve large address spaces, such as JVMs, some CUDA and GPU runtimes, and `fork` of big processes. Check `grep -E 'Commit' /proc/meminfo`, which shows `CommitLimit` and `Committed_AS`.

#### Utilisation and saturation

Utilisation is used memory compared with total memory, where file cache counts as available, because the kernel can reclaim it. Saturation is demand that exceeds available RAM. You see it in page scanning, paging and swapping, direct reclaim, and OOM kills. PSI, covered in section 6, measures it directly. Errors are the third part: allocation failures, OOM kills, and hardware errors such as ECC problems. Check the hardware side with `edac-util`, `ipmitool sel`, or `dmesg | grep -i -E 'mce|edac'`.

#### Swap

Swap holds paged-out anonymous pages, and for tmpfs, tmpfs pages. It lets rarely used memory, such as an idle daemon's heap, make room for cache. It also gives a grace period under pressure: with swap, an endlessly growing process first slows down, and you can see and debug that. Without swap, the OOM killer ends it immediately.

The cost is that touching swapped memory blocks on disk I/O. On GPU and latency-sensitive nodes, the usual policy is little or no swap and a low `vm.swappiness`, with the OOM killer and cgroup limits as the safety net. A partly swapped training process slows by orders of magnitude, and it can stall collective communication for the whole job. Large-scale services often prefer to be OOM-killed and rescheduled rather than limp along. Make sure the OOM victim is the job, not `sshd` or `kubelet`. On small hosts, `zram` and `zswap` offer middle options, because they compress swap in RAM. Useful commands are `swapon --show`, `free -h`, `cat /proc/swaps`, `swapoff -a` and `vm.swappiness`.

### 3. Memory hardware that affects performance

DRAM is dense, volatile memory. DDR4 and DDR5 channels set its bandwidth. DDR5-4800 delivers 38.4 GB/s per channel. Servers have 8 to 12 channels per socket, which adds up to hundreds of GB/s. Latency to DRAM is on the order of 80 to 100 ns, including the CAS latency, the memory controller and the interconnect.

CPU caches hide much of that latency. There is an L1 cache per core, an L2 cache, and a shared L3. L1 takes about 1 ns, L2 a few ns, and L3 ten-plus ns. The hardware moves data in cache lines of 64 bytes.

ECC memory detects and corrects single-bit errors. Correctable errors are logged by EDAC, and they are a leading indicator of failure. Uncorrectable errors crash processes or the whole machine.

GPUs have their own memory, HBM, which is much faster and sits next to the GPU. Grace CPU LPDDR5X memory and NVLink-C2C on GH200 and GB200 give a coherent CPU-GPU address space. Linux still treats CPU DRAM and GPU HBM as separate pools, and it exposes the Grace memory as NUMA nodes.

#### UMA versus NUMA

On a UMA or SMP machine, every CPU reaches all memory with the same latency over a shared bus. Modern servers are NUMA, which stands for non-uniform memory access. Each socket has its own memory controllers and attached DRAM, and that group is called a node. Sockets are joined by an interconnect, which is UPI on Intel and Infinity Fabric or xGMI on AMD.

A CPU reaches local memory directly. It reaches remote memory through the other CPU, which is slower. Remote access commonly costs 1.3x to 2x the latency, with reduced bandwidth, and it uses interconnect bandwidth too. Many CPUs also present several NUMA nodes per socket, through sub-NUMA clustering or NPS modes. So a 2-socket server can show 2, 4 or 8 nodes. PCIe devices such as GPUs, NICs and NVMe drives hang off one socket's root complex, which gives them a home node too.

The NUMA trap is common on AI hosts. A data-loading process runs on node 0 and allocates its buffers there. The GPU it feeds, though, is attached to node 1. Every host-to-device copy then crosses the interconnect. The fix is to bind the loader's CPUs and memory to the GPU's node, which section 7 covers. Check which node the GPU lives on, and bind to that node.

### 4. How Linux frees memory

![How Linux frees memory](/img/tr/linux-02/02-free-memory.jpg)

*Figure 1.17.3. Watermarks, kswapd, direct reclaim and swap.*

Linux keeps RAM busy on purpose, and it gives memory back when something else needs it. An empty-looking `free` column is often a false alarm.

Memory comes from the kernel's page allocator. It keeps free lists for each NUMA node and each memory zone, which are DMA, DMA32 and Normal. The buddy allocator organises those lists. Free blocks come in power-of-two sizes, where order 0 is one page and order 9 is 2 MiB. Neighbouring free blocks, called buddies, merge back together. The kernel's own small objects, such as inodes, dentries and task structs, come from the slab or SLUB allocator, which keeps per-type caches of pre-allocated objects that `slabtop` shows.

When free memory falls, Linux responds in stages, and the last step is the OOM killer. These are the knobs that shape those steps.

Watermarks are the `min`, `low` and `high` marks for each zone. They derive from `vm.min_free_kbytes`, and the `low` and `high` marks scale up from `min`. The setting `vm.watermark_scale_factor` controls the gap, and its default of 10 means 0.1% of memory. kswapd is the per-node background page-out daemon, and it scans the active and inactive LRU lists.

Direct reclaim happens when an allocation cannot wait. The application thread does the reclaim work itself, which is why you notice it as unexplained latency spikes and high `sys` time. Raising `vm.min_free_kbytes` moderately, and `watermark_scale_factor` too, makes kswapd start earlier. On large-memory machines, that can remove direct-reclaim stalls. Test it on a canary first, because very large values waste RAM and can cause other trouble.

`vm.swappiness` decides how reclaim splits between dropping page cache and swapping anonymous pages. Its range is 0 to 100, with a default of 60, and up to 200 on cgroup v2 and newer kernels. Setting it very low keeps application memory resident, at the expense of cache. On GPU nodes, the common settings are 0 to 10. Even at 0, the kernel still swaps when it must.

`vm.vfs_cache_pressure`, with a default of 100, controls how eagerly dentry and inode caches are reclaimed. Lower values keep them longer. At 0, the kernel never reclaims them, and that can lead to OOM. Dirty pages are modified file data waiting for write-back, and their limits come from `vm.dirty_ratio` and `dirty_background_ratio` (chapter 1.12). Dropping caches with `echo 3 > /proc/sys/vm/drop_caches` is a test tool, not a tuning knob, because the kernel refills the cache right away.

Compaction defragments physical memory, so that large contiguous blocks for huge pages and high-order allocations can be found. It costs CPU and can stall (section 8). Look at `cat /proc/buddyinfo` and `/proc/vmstat`. The counters to watch in `/proc/vmstat` are `compact_*`, `thp_*`, `pgscan_*`, `pgsteal_*`, `allocstall_*` and `oom_kill`. When a node reports low free memory, check the page cache and reclaim counters before you assume a leak.

### 5. The OOM killer

![The OOM killer](/img/tr/linux-02/03-oom-killer.jpg)

*Figure 1.17.4. How the OOM killer picks a victim, and cgroup OOM compared with host OOM.*

A training job that disappears with no traceback is often an OOM kill. It leaves its trace in the kernel log rather than the application log, so the first place to look is `dmesg`, not your Python output.

When reclaim fails, the kernel invokes the **out-of-memory (OOM) killer**. Reclaim has already tried dropping cache, swapping and shrinking slab. When none of them frees enough, the kernel chooses a process using a "badness" score and kills it with `SIGKILL`. The event goes to the kernel ring buffer (`dmesg` or `journalctl -k`). The key line looks like `Out of memory: Killed process 1234 (python) total-vm:... anon-rss:...`. The log also shows `oom-kill:constraint=...` and a dump of all candidate processes. The victim gets no chance to clean up: no exception handler, no final checkpoint, no flush. A parent process, or Kubernetes, sees the exit status `137`, which is 128 + 9.

`/proc/PID/oom_score` is a number from 0 to 1000. It roughly tracks the share of RAM and swap that the process uses. You can shift the score with `/proc/PID/oom_score_adj`, which ranges from -1000 to +1000 and is added to the score. A value of `-1000` makes a process immune to the OOM killer. A value of `+1000` makes it the first choice. Protect critical daemons, and let batch workers be preferred victims: `echo -1000 > /proc/$(pidof sshd)/oom_score_adj`, or `OOMScoreAdjust=-900` in the systemd unit. Batch workers can take `+500`.

A cgroup has its own limit, `memory.max`. When a group exceeds that limit and cannot reclaim enough, the kernel runs the OOM killer inside that cgroup. It kills one of the group's processes, or the whole group if `memory.oom.group=1`. This is exactly what happens to a container that exceeds its limit, even when the host has hundreds of gigabytes free. The evidence lives in `memory.events`, which has counters named `high`, `max`, `oom` and `oom_kill`. The `dmesg` messages show `constraint=CONSTRAINT_MEMCG` and the cgroup path. Kubernetes reports the reason `OOMKilled`.

A global OOM is different, because the whole machine is out of memory. A NUMA-constrained OOM is a third case: a process bound to a full node, through `--membind` or `cpuset.mems`, can hit OOM while other nodes still have free memory. Low-memory zones such as DMA32 can also run out, so check the `Node 0 DMA32 free:...` lines in the OOM report.

The kernel OOM killer reacts late, after the system has already thrashed. Userspace daemons act earlier. `systemd-oomd` uses PSI and cgroup memory data to kill whole cgroups under sustained pressure. `earlyoom` and `nohang` also act early. On clusters, the scheduler should enforce memory limits first. Slurm's cgroup plugin enforces `--mem`, and Kubernetes enforces limits and kubelet eviction thresholds. Kubelet eviction, set with `evictionHard` and `memory.available<...`, removes pods before the kernel OOM killer picks victims at random. Set node reservations with `systemReserved` and `kubeReserved`, so the system keeps room to work.

To read an OOM report, start with the `invoked oom-killer` line, which shows who requested memory, along with the `gfp_mask` and `order`. Next comes the memory summary, `Mem-Info`, with `active_anon`, `inactive_file`, `slab_reclaimable`, `free` and `shmem`. Then read the per-zone free counts, the task table with pid, uid, `total_vm`, `rss`, `oom_score_adj` and name, and the `Killed process` line. If `shmem` or `tmpfs` is huge, an in-memory filesystem is the consumer, such as `/dev/shm`, `/tmp` on tmpfs, or an `emptyDir` with the Memory medium. If `slab_unreclaimable` is huge, suspect a kernel or driver leak. If the `anon_rss` of one process dominates, the application is the consumer. Before you raise a memory limit, find which of these three grew.

### 6. Observing memory

![Observing memory](/img/tr/linux-02/04-observing-memory.jpg)

*Figure 1.17.5. Reading free, meminfo, pressure and per-process memory, normal against worrying.*

The tools in this section answer three different questions. How much memory is there? Is anything waiting for it? And which process or cache is using it? Work from the summary down to the suspect, and do not start with a guess about a leak.

#### The summary view: `free` and `/proc/meminfo`

```bash
free -h
#                total   used   free  shared  buff/cache  available
# Mem:           1.9Ti  120Gi   40Gi    1.2Gi      1.7Ti      1.7Ti
# Swap:             0B     0B     0B
free -mw                      # wide: separate 'buffers' and 'cache'
grep -E 'MemTotal|MemFree|MemAvailable|Buffers|^Cached|SwapTotal|SwapFree|Dirty|Writeback|AnonPages|Mapped|Shmem|Slab|SReclaimable|SUnreclaim|PageTables|Mlocked|HugePages|AnonHugePages|Hugepagesize|Committed_AS|CommitLimit' /proc/meminfo
```

The key number is `available`, which appears as `MemAvailable`. It estimates how much memory you can use to start new applications without swapping. It counts reclaimable page cache and slab. `free` is idle memory, and it is deliberately small. `buff/cache` is mostly reclaimable, but shared and tmpfs pages, and `mlock`ed pages, are not.

This breakdown answers most "where did my RAM go" questions. `AnonPages` is process private heap and stack. `Cached` is page cache, including mapped files and tmpfs through `Shmem`. `Slab` splits into `SReclaimable`, which can be freed, and `SUnreclaim`, which cannot. `PageTables` and `KernelStack` are kernel overhead. `HugePages_*` counts memory explicitly reserved, which ordinary allocation cannot use. `Mlocked` and `Unevictable` are pages that reclaim cannot touch.

#### Pressure and activity: `vmstat`, PSI, `sar`

The summary tells you how much memory is in use. Pressure tells you whether anything is waiting for it. A machine can have plenty of memory and still be saturated, so check both views.

```bash
vmstat 1 5                    # si/so = swap in/out per second; free/buff/cache; b = blocked; wa = I/O wait
cat /proc/pressure/memory     # some avg10=.. avg60=.. avg300=.. total=..  and  full ...
sar -B 1 5                    # paging: pgpgin/out, fault/s, majflt/s, pgscank/s, pgscand/s (direct scan), pgsteal/s, %vmeff
sar -r 1 5; sar -S 1 5        # memory utilisation; swap
grep -E 'pgscan|pgsteal|allocstall|oom_kill|thp_|compact_stall|numa_' /proc/vmstat
```

PSI, or pressure stall information, answers a simple question: are tasks actually waiting for memory? `some` is the percentage of time at least one task stalled while waiting for memory. `full` is the time when all non-idle tasks stalled. Both come as averages over 10, 60 and 300 seconds. Any sustained non-zero `some` value, and any `full` value, signals saturation more directly than free-memory numbers do. Per-cgroup pressure lives in `memory.pressure`. In `sar -B`, a steady `pgscand/s` means allocating threads are reclaiming memory for themselves, and each of those reclaim passes is a stall.

#### Per process

When one process is the suspect, each command below shows a different slice of its memory, so read them together.

```bash
ps -eo pid,ppid,user,rss,vsz,pmem,comm --sort=-rss | head       # RSS in KiB, VSZ; %MEM
top -o %MEM                    # M sorts by resident memory; columns VIRT, RES, SHR
cat /proc/PID/status | grep -E 'VmPeak|VmSize|VmRSS|RssAnon|RssFile|RssShmem|VmSwap|VmLck|VmHWM|Threads'   # VmHWM = peak RSS
cat /proc/PID/smaps_rollup     # Rss, Pss, Shared/Private Clean/Dirty, Anonymous, Swap, Locked (summed)
pmap -x PID | tail -20         # per-mapping Rss/Dirty; pmap -X for PSS; shows [heap], [stack], libraries, big anonymous mappings
smem -rk | head                # PSS, USS per process (install smem)
numastat -p PID                # which NUMA nodes hold this process's pages
```

In `top`, `VIRT` covers everything allocated and mapped. `RES` is resident memory, and `SHR` is the shared part of `RES`. A large `VIRT` is not a problem by itself: GPU processes often show terabytes of `VIRT`, because the CUDA driver reserves large address ranges. Look at `RES` and its anonymous part instead, and compare the process against its own history rather than against a neighbour.

#### Kernel memory and caches: `slabtop`, `/proc/slabinfo`

Run `sudo slabtop -o -s c | head -15` to list the kernel caches sorted by size. A huge dentry or inode cache after scanning millions of files is normal, and the kernel can reclaim it. A `kmalloc-*` or driver cache that keeps growing and never shrinks is a sign of a kernel or driver leak. Check `SUnreclaim` to confirm.

#### Tracing: `perf`, BCC, `bpftrace`

To see page faults and allocations as they happen, use `perf`: `perf stat -e page-faults,minor-faults,major-faults -p PID`, `perf record -e page-faults -g -p PID`. BCC and bpftrace tools (chapter 1.24) answer narrower questions: `drsnoop` shows direct reclaim latency per process, `memleak -p PID` finds allocations that were never freed (high overhead), `oomkill` traces OOM kills, and `cachestat`, `numamove` and `wss` round out the set. A CPU profile shown as a flame graph, searched for `malloc`, `page_fault`, `clear_page` and `compact`, is a cheap trick.

#### The method for memory problems

Work through these steps in order, and change one thing at a time.

1. Run the USE check. Utilisation means `available` and per-cgroup usage. Saturation means PSI, `si/so`, `pgscand` and OOM kills. Errors are allocation failures, OOM kills, and ECC or EDAC events.
2. Characterise the system: kernel versus user memory, cache versus anonymous memory, the biggest processes by RSS and PSS, cgroup limits and usage, NUMA distribution, huge page use, and swap.
3. Decide growth versus leak. A leak is memory allocated and never freed, which is a bug. Growth is normal use at a higher rate, or a cache warming up. Watch RSS over time with `pidstat -r 60` or `smem`. Then find the allocation path with `memleak`, `jemalloc` or `tcmalloc` heap profiling, or a language profiler such as Python `tracemalloc` or `memray`. PyTorch `torch.cuda.memory_summary` reports GPU memory, not host memory.
4. Check the static setup: total RAM and DIMM population, with all channels filled, memory speed, NUMA mode, BIOS settings, huge pages, overcommit, limits and the allocator.
5. Tune last, one change at a time, as section 9 describes.

To plan capacity for a training node, add up each data-loader worker's copy of the dataset indexes and decoded batches, the pinned staging buffers, the framework overhead, the page cache you want to keep for the dataset, and a margin. Compare that total with `MemAvailable` and the cgroup limits, then test with the real job and watch `RssAnon` and PSI.

### 7. NUMA in practice

![NUMA in practice](/img/tr/linux-02/11-numa.jpg)

*Figure 1.17.6. Local and remote memory, the distance matrix, and binding CPU and memory to the GPU's node.*

Read the distance matrix before you bind anything. Binding to the wrong node is worse than not binding at all, because it looks deliberate.

#### Discover the topology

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

The default policy is local allocation with first touch: a page lands on the node of the CPU that first writes it. That rule is sensible until a buffer is shared. If one thread initialises a huge buffer and other threads on a different node use it, that buffer is entirely remote for them. The other policies are bind, which uses only the named nodes; preferred, which tries a node and falls back; interleave, which spreads pages round-robin across nodes and suits data that every CPU reads; and local, which is the default.

```bash
numactl --cpunodebind=1 --membind=1 python train.py --gpu 4        # run on node 1's CPUs with node 1's memory
numactl --interleave=all ./big_shared_table                        # spread pages over all nodes
numactl --physcpubind=16-31 --localalloc ./prog                   # particular cores, local memory
taskset -c 16-31 ./prog; taskset -cp 16-31 PID                     # CPU affinity only (memory follows first touch)
numactl --show                                                      # current policy of this shell
```

On an 8-GPU, 2-socket machine, derive each GPU's node from `/sys/bus/pci/devices/<bus-id>/numa_node` and launch one process per GPU under `numactl --cpunodebind=$node --membind=$node`, rather than hard-coding node numbers.

Inside frameworks, pin each data-loader worker to the GPU's node. In PyTorch, that means a `DataLoader(worker_init_fn=...)` that calls `os.sched_setaffinity`. Use persistent workers so the affinity survives epochs, and create pinned host buffers from threads on the right node. A spawn start method or `exec` does not inherit the `numactl` memory policy, but `fork` does. Slurm provides `--cpu-bind`, `--mem-bind` and `--gpu-bind=closest`. Kubernetes offers the Topology Manager and the CPU and Memory Managers. For containers, use `docker run --cpuset-cpus --cpuset-mems`.

Automatic NUMA balancing, set with `kernel.numa_balancing=1`, samples page accesses and migrates pages or threads toward each other. That helps general workloads. Its scanning and page-migration faults add overhead and jitter, though, and the kernel's guesses are worse than explicit binding for GPU feeding. Many AI sites disable it with `sysctl kernel.numa_balancing=0` on nodes where processes are explicitly bound. The setting `zone_reclaim_mode` is 0 by default on modern kernels. Leave it at 0, except for specific database or NUMA-isolation reasons.

Grace-based systems, such as GH200 and GB200, expose CPU memory as NUMA nodes. Depending on configuration, GPU memory can appear as NUMA nodes too, and the distances differ a lot. The unified, coherent address space removes the need to copy data, but it does not remove the need to place data well. Always read `numactl -H` and the platform guide.

### 8. Huge pages and transparent huge pages

![Huge pages and THP](/img/tr/linux-02/05-huge-pages.jpg)

*Figure 1.17.7. Page sizes, TLB reach, static huge pages and THP, and when THP hurts.*

A 256 GiB dataset mapped with 4 KiB pages needs 67 million page-table entries. The TLB can cache only a few dozen of them, so the program misses constantly and pays for a page walk on most accesses. Huge pages, at 2 MiB and 1 GiB on x86-64, shrink the page table, shorten the walk, and raise TLB reach by 512x or more. The gain is typically 3% to 10%, and it can be larger on memory-heavy workloads. You also see fewer page faults during initial population.

#### Explicit huge pages (hugetlb)

Explicit huge pages are reserved at boot or at runtime, in a dedicated pool. That memory is not swappable, and it does not count as normal available memory. Only applications that ask for huge pages use them.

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

With THP, the kernel backs large aligned anonymous regions with 2 MiB pages on its own, and it splits or merges them as needed. Applications need no changes.

```bash
cat /sys/kernel/mm/transparent_hugepage/enabled      # [always] madvise never
cat /sys/kernel/mm/transparent_hugepage/defrag       # always defer defer+madvise [madvise] never
grep -E 'AnonHugePages|thp_' /proc/meminfo /proc/vmstat
echo madvise | sudo tee /sys/kernel/mm/transparent_hugepage/enabled        # runtime; or boot param transparent_hugepage=madvise
```

The `enabled` setting has three values. `always` uses huge pages wherever possible. `madvise` applies only to regions where the application calls `madvise(MADV_HUGEPAGE)`. `never` disables THP. The `defrag` setting controls how hard the kernel works, through direct compaction, to find a huge page at fault time.

THP can reduce TLB misses and page faults. That helps throughput workloads such as training, which keep big contiguous tensors in host memory. The price is latency spikes when the kernel compacts memory or `khugepaged` collapses pages. THP can also bloat memory for sparse allocations, because a few touched bytes can pin 2 MiB.

Training and throughput nodes take `always`, or `madvise` with frameworks that opt in. Latency-critical inference servers, databases and Redis take `madvise` or `never`, with `defrag=defer` or `madvise` to avoid synchronous compaction stalls. Test on your workload, and watch `thp_fault_alloc`, `thp_collapse_alloc` and `compact_stall` in `/proc/vmstat`, along with application tail latency. Set the policy at boot, through a kernel parameter or a `tuned` or systemd-tmpfiles unit, rather than editing `/sys` by hand.

### 9. Tuning parameters

Defaults are usually sensible, so change a setting only when you have evidence. The table lists representative `vm.*` and `kernel.*` settings. The kernel documentation for them lives in `Documentation/admin-guide/sysctl/vm.rst`.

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

An illustrative starting point for a GPU node follows. It is a worked example, not a standard, so validate it on a canary node before you roll it out.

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

Kernel command line settings (chapter 1.14) include `transparent_hugepage=madvise`, `default_hugepagesz=1G hugepagesz=1G hugepages=N` and `numa_balancing=disable`. For limits, see `LimitMEMLOCK=infinity` (chapter 1.8 and section 10). The `ulimit -v`, `-m` and `-d` options exist, but they are crude. Use cgroups instead.

### 10. Memory in cgroups, containers and GPU workloads

![Memory limits and tuning knobs](/img/tr/linux-02/06-memory-limits-tuning.jpg)

*Figure 1.17.8. cgroup memory limits and protections, pinned GPU host memory, and the key vm settings.*

#### cgroup v2 memory controller

A container gets its memory from a cgroup, and the cgroup decides when that container is out of memory. The limit that matters may belong to the group, not to the machine. Read these files to see what a container is allowed to use and what it actually uses.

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

Two points explain most container OOM surprises. `memory.current` includes page cache charged to the cgroup. When usage nears `memory.max`, the kernel reclaims the cgroup's own cache first, so high usage is not necessarily a problem. The working set is the real concern, and you find it in `memory.stat` under `anon` and active file. A container whose `anon` approaches `memory.max` will be OOM-killed.

`memory.high` slows the group down before it is killed, through throttling and reclaim. That makes it a good soft limit for batch jobs, because it turns a sudden death into a slowdown you can observe.

In Kubernetes, `resources.limits.memory` sets `memory.max`. `requests.memory` influences scheduling, and it drives `memory.min/low` protection through QoS classes (Guaranteed, Burstable, BestEffort). The same classes set OOM score adjustments, so BestEffort pods are killed first. A memory-backed `emptyDir`, which is tmpfs, counts toward the pod's memory. Slurm's `--mem`, `--mem-per-cpu` and `--mem-per-gpu` become cgroup limits, through `ConstrainRAMSpace`. Under cgroup v1, the equivalents are `memory.limit_in_bytes`, `memory.usage_in_bytes` and `memory.oom_control`.

#### Swap and memory policy summary

Read the table as a set of starting positions, not as law. Start from the row that matches your node type, and change it only after you measure.

| Node type | Swap | Swappiness | THP | NUMA balancing | Limits |
|---|---|---|---|---|---|
| Training / HPC compute | None or minimal | 0 to 10 | `always` or `madvise` (measure) | off, explicit binding | cgroup `memory.max` per job, `memlock` unlimited |
| Inference / latency-critical | None | 0 to 10 | `madvise` or `never`, `defrag=defer` | off, bind | Per-service limits, `memory.high` as early warning |
| Login / shared nodes | Small swap, maybe zram | 10 to 60 | default | default | **Per-user slice `MemoryMax`** (chapter 1.15) |
| Kubernetes workers | Usually off | low | per workload | per policy | `systemReserved`/`kubeReserved`, QoS classes, eviction thresholds |

### 11. Memory failure modes on GPU and inference nodes

![Memory troubleshooting from symptom to fix](/img/tr/linux-02/14-memory-troubleshooting.jpg)

*Figure 1.17.9. Four memory failure modes: first command, what confirms it, the fix.*

In simple words, these are the memory problems that wake an SRE on a GPU or inference node. Each one leaves a sign in the kernel log, the cgroup files, or the Kubernetes objects. Read the sign before you change a limit.

#### Container OOM kill versus host OOM kill

A pod that uses more memory than its limit is stopped by the kernel, even when the node has plenty of free RAM. The kernel runs the OOM killer inside the pod's cgroup. This is a cgroup OOM.

A host OOM is different. The whole machine runs out of memory, and the global killer can pick a victim from any process on the node. The table lists the differences.

| Question | Container (cgroup) OOM | Host (global) OOM |
|---|---|---|
| Which limit was hit | The cgroup's `memory.max` | The machine's RAM and swap together |
| Kernel log constraint | `CONSTRAINT_MEMCG`, with an `oom_memcg=` path | `CONSTRAINT_NONE`, with low `free` counts in `Mem-Info` |
| Kubernetes signal | Pod reason `OOMKilled`, exit code 137, `RESTARTS` grows | Node condition `MemoryPressure`, pods `Evicted`, or a random process killed |
| Free RAM on the host | Can be hundreds of GiB | Almost none |
| Other workloads | Usually not affected | Any process can die, including `sshd` and `kubelet`, unless protected |

To confirm a container OOM, start at the pod and then move to the node.

```bash
kubectl describe pod llm-server-7d9c8-x2k4q -n inference | grep -A3 "Last State"
kubectl get pod llm-server-7d9c8-x2k4q -n inference           # RESTARTS counts the kills
kubectl top pod llm-server-7d9c8-x2k4q -n inference --containers
dmesg -T | grep -E 'oom-kill|Killed process' | tail -4       # on the node, as root
```

The output looks like this.

```text
    Last State:     Terminated
      Reason:       OOMKilled
      Exit Code:    137
NAME                       READY   STATUS    RESTARTS      AGE
llm-server-7d9c8-x2k4q     1/1     Running   3 (4m ago)    2d
POD                        NAME     CPU(cores)   MEMORY(bytes)
llm-server-7d9c8-x2k4q     server   412m         15872Mi
[Thu Dec 10 22:41:07 2026] oom-kill:constraint=CONSTRAINT_MEMCG,nodemask=(null),cpuset=cri-containerd-4b1e0c.scope,mems_allowed=0-1,oom_memcg=/kubepods.slice/kubepods-pod9a7c2f.slice/cri-containerd-4b1e0c.scope,task_memcg=/kubepods.slice/kubepods-pod9a7c2f.slice/cri-containerd-4b1e0c.scope,task=python,pid=318745,uid=0
[Thu Dec 10 22:41:07 2026] Memory cgroup out of memory: Killed process 318745 (python) total-vm:98712344kB, anon-rss:16441120kB, file-rss:0kB, shmem-rss:0kB, UID:0 pgtables:33120kB oom_score_adj:968
```

Exit code 137 means the process received `SIGKILL`, because 128 plus 9 is 137. `kubectl top` shows the working set, which is close to what the kernel counts against the limit. A pod at 15.9 GiB under a 16 GiB limit is at the edge. The `constraint=CONSTRAINT_MEMCG` line, with an `oom_memcg` path, proves that the group limit caused the kill, even though the host has free RAM.

#### memory.high and memory.max in practice

Two limits shape a container's memory story, and they behave differently.

`memory.high` is the early stage. Above it, the kernel slows the group's allocations and reclaims its cache. The process gets slower, but it stays alive, and each crossing adds one to the `high` counter. `memory.max` is the hard line. Each time usage reaches it, the `max` counter goes up, even when reclaim saves the process. The `oom_kill` counter goes up only when a process is really killed.

Kubernetes sets `memory.max` from `resources.limits.memory`. On a default setup `memory.high` is usually not set, so the slow stage does not appear. A container moves straight from fine to killed. Some platforms set `memory.high` through the MemoryQoS feature. Check the file rather than assume. A value of `max` means no high limit is set.

```bash
cat /sys/fs/cgroup/kubepods.slice/kubepods-pod9a7c2f.slice/memory.high   # "max" = not set
cat /sys/fs/cgroup/kubepods.slice/kubepods-pod9a7c2f.slice/memory.events
```

```text
low 0
high 0
max 412
oom 3
oom_kill 3
oom_group_kill 0
```

Here the `max` counter shows 412 hits on the line, and three real kills. Reclaim saved the process many times before the last three attempts failed.

#### Host swap thrash

On a host, swap causes a slow failure. The machine does not die at once. It becomes sluggish. SSH takes seconds to answer, GPU feeding stalls, and the node keeps moving pages in and out of swap. The sign is non-zero `si` and `so` in `vmstat` for a long time, a high `wa` (time waiting on I/O), and a high PSI `full` value for memory.

```bash
free -h
vmstat 1 5
cat /proc/pressure/memory
swapon --show
ps -eo pid,user,rss,comm --sort=-rss | head -5
```

```text
procs -----------memory---------- ---swap-- -----io---- -system-- ------cpu-----
 r  b   swpd   free   buff  cache   si   so    bi    bo   in   cs us sy id wa st
 1  9 8214016  63112   2048  30118 6421 7804  5120  8830 2310 6902  2  2 12 84  0
some avg10=91.37 avg60=88.02 avg300=71.56 total=3184410927
full avg10=78.40 avg60=69.11 avg300=55.90 total=2706118344
NAME      SIZE  USED PRIO
/dev/sda3 32G   8G   -2
  PID USER            RSS COMM
41877 loader      222298112 python
```

Both `si` and `so` are busy, `swpd` holds 8 GB, and `wa` is 84%. That is thrashing. The biggest process holds 212 GB, so the loader is the first suspect. Do not run `swapoff -a` until you know the free RAM is larger than the swapped amount (`swpd`), because `swapoff` pulls every swapped page back into RAM. Kubelet refuses to start with swap on by default (`failSwapOn`), so a node with swap usually has it on purpose. On GPU and inference nodes, keep swap off, keep `vm.swappiness` low, and reduce the consumer.

#### Page-cache pressure from model-weight loading

Loading a large model reads every weight shard from disk. The kernel keeps those bytes in the page cache, and on a container the cache is charged to the cgroup. Cache is reclaimable, so it does not normally cause an OOM kill. It still causes three problems.

The first is double memory. A loader that copies the weights into anonymous memory holds the data twice, once as cache and once as a private copy, until the cache is reclaimed. The second is cache thrash. When several replicas or models share a node, one load can evict the shards another process needs, so those shards are read from disk again. The third is a false alarm. `memory.current` near `memory.max` looks dangerous, but the file cache is not the working set.

```bash
free -h                                                    # buff/cache grows while shards are read
grep -E '^(Cached|MemAvailable|Active\(file\))' /proc/meminfo
sar -B 1 5                                                 # majflt/s rising = data read from disk again
cat /sys/fs/cgroup/kubepods.slice/kubepods-pod9a7c2f.slice/memory.stat | grep -E '^(anon|file) '
```

```text
anon 16039178240
file 61207904256
```

Here `file` holds about 57 GiB of cache, which is mostly weights, and `anon` holds about 15 GiB of real private memory. The cache is reclaimable, so the pod is fine until `anon` approaches `memory.max`. If `majflt/s` climbs during the load, the cache is too small for the weights you are loading.

The fix is to avoid copies. Map the weight files with `mmap`, for example with safetensors, so that one set of cached pages serves every reader on the node. Size the limit for `anon` plus the cache you want to keep. Stagger loads on a shared node. For files that are already loaded, a small tool such as `vmtouch` can show what is cached and evict it. Avoid `echo 3 > /proc/sys/vm/drop_caches` in production, because the cache refills at once and the load time is wasted.

### How it fails

Each entry names the check to run first. Check the named counters before you change a setting.

1. **Exit code 137 / "Killed".** This is an OOM kill. Check `dmesg -T | grep -i -E 'oom|killed process'` and `memory.events oom_kill`. Then decide whether it was a cgroup OOM, which points to a limit that is too low or a leak, or a global one.
2. **"Free memory is 0" panic.** Someone misread `free`. Look at `available` and PSI instead. The memory is probably cache, and the kernel hands it back when asked.
3. **System slow, high load, `kswapd` busy or `sys` time high.** Memory pressure, through direct reclaim or THP compaction. Check PSI, `sar -B` and `/proc/vmstat`.
4. **Swapping a GPU job.** Swap is enabled and swappiness is at its default. Lower swappiness or disable swap, and find the oversized consumer.
5. **Cross-socket slowdown.** One rank is fine and another is slow, and `numastat` shows remote traffic. The loader sits on the wrong NUMA node. Check `numastat -p`, bind with `numactl`, and compare against `nvidia-smi topo -m`.
6. **THP stalls, seen as periodic latency spikes.** Read the `compact_stall` and `thp_*` counters, then set `madvise` and `defrag=defer`.
7. **Huge pages unavailable at runtime, with `nr_hugepages` lower than requested.** Fragmentation is the cause, so reserve them at boot.
8. **`ibv_reg_mr` or pinned allocation fails.** The GPU has room, yet registration returns an error. Check the `memlock` limit with `ulimit -l`, the unit limits and the container ulimits.
9. **"Cannot allocate memory" with free RAM.** `vm.max_map_count` may be exhausted, `overcommit_memory=2` may be limiting you, the address-space limit (`ulimit -v`) may be hit, a cgroup limit may apply, or a NUMA bind may point at a full node. A `fork` of a large process may also fail under strict overcommit.
10. **RSS never shrinks after freeing.** Allocator behaviour or Python arenas cause this, and it is not necessarily a leak. Recycle workers or change the allocator.
11. **Dataloader workers each hold a full copy.** Memory grows with every worker. Reference counts break copy-on-write. Use shared or mmap formats.
12. **`/dev/shm` or tmpfs fills memory.** A job writes temporary files and the node runs out of memory. Set size limits, and remember that a Memory `emptyDir` works the same way.
13. **Kernel slab leak, with `SUnreclaim` growing.** That points to a driver or kernel bug. Schedule a reboot window, and report it with `slabtop` evidence.
14. **ECC errors accumulate, then the node crashes.** Correctable errors climb in the logs before the failure. Watch the EDAC counters, and replace DIMMs early.
15. **Kubernetes pod OOMKilled below node capacity.** The limit may be too low, or page cache may be counted. Look at the working set in `memory.stat`. For training pods, set `requests` equal to `limits` to get Guaranteed QoS.
16. **OOM killer picks `sshd` or `kubelet`.** `OOMScoreAdjust` is missing, or the slices have no protection.

### Checkpoint questions (20)

<details>
<summary>1. What does virtual memory provide, and how do the MMU, multi-level page tables, and TLB translate a virtual address?</summary>

Virtual memory gives each process its own address space, lets programs run larger than RAM, shares library and file mappings through `mmap`, and offers contiguous virtual addresses. On every access, the CPU checks the **TLB** (*Translation Lookaside Buffer*). A hit returns the physical address in ~1 cycle. A miss makes the hardware **MMU** walk the 4- or 5-level page table tree in RAM (`CR3 -> PGD -> P4D -> PUD -> PMD -> PTE`) and load the result into the TLB. If the PTE is not present, the walk raises a page fault instead.
</details>

<details>
<summary>2. Define `VSZ` (`VIRT`), `RSS` (`RES`), `PSS`, `USS`, and `WSS`, and explain why summing `RSS` across processes is misleading.</summary>

`VSZ` is the total allocated virtual address space. `RSS` is the resident memory mapped in RAM, and it counts shared pages in full. `PSS` (*Proportional Set Size*, in `/proc/PID/smaps_rollup` and `smem`) splits each shared page evenly among the processes that map it. `USS` counts only private resident memory. `WSS` (*Working Set Size*) is the part of memory a process actively references. Summing `RSS` counts shared libraries, `tmpfs` and copy-on-write pages several times over. Summing `PSS` gives true physical usage.
</details>

<details>
<summary>3. What is demand paging, and what is the difference between a minor page fault and a major page fault?</summary>

With demand paging, `malloc()` or `mmap()` reserves virtual address ranges without allocating RAM frames. Physical frames arrive only when a page is first read or written. A **minor page fault** maps a page that is already in RAM, such as a newly zeroed anonymous page or a cached file page, with no disk I/O. A **major page fault** blocks the thread on storage I/O, to read an uncached file page or to swap in an anonymous page.
</details>

<details>
<summary>4. What are the three modes of `vm.overcommit_memory` (`0`, `1`, `2`), and why is mode `2` rarely used on GPU nodes?</summary>

Mode `0` is the default heuristic: it allows reasonable overcommit and rejects single allocations larger than the available virtual capacity. Mode `1` always allows virtual allocations. Mode `2` enforces strict commit accounting, limited to `swap + vm.overcommit_ratio% of RAM` (see `CommitLimit` and `Committed_AS` in `/proc/meminfo`). GPU nodes avoid mode `2`, because CUDA runtimes, JVMs and `fork()` of large processes reserve huge virtual address spaces that they never fully touch.
</details>

<details>
<summary>5. In `free -h` and `/proc/meminfo`, what is the difference between `MemFree` and `MemAvailable`?</summary>

`MemFree` is RAM that nothing uses at all. Linux keeps it small, because spare RAM goes to the page cache. `MemAvailable` estimates how much memory new applications can get **without swapping**. It adds `MemFree` to reclaimable page cache and reclaimable slab, then subtracts the watermarks and the non-reclaimable `Shmem` and `Mlocked` pages.
</details>

<details>
<summary>6. Trace what Linux does as free memory drops past the `high`, `low`, and `min` watermarks.</summary>

Above `high`, reclaim does not run. Below the **`low`** watermark, `kswapd` wakes up. It reclaims clean page-cache pages, swaps out cold anonymous pages if swap exists (weighted by `vm.swappiness`), and shrinks reclaimable slab caches, until free memory reaches `high`. If allocations outpace `kswapd` and hit the **`min`** watermark, the allocating thread must do **direct reclaim** itself (`pgscand/s`, `allocstall`), which stalls the application. If reclaim fails completely, the **OOM killer** runs.
</details>

<details>
<summary>7. How do `vm.swappiness`, `vm.min_free_kbytes`, and `vm.watermark_scale_factor` control page reclaim?</summary>

`vm.swappiness` (`0` to `200`, default `60`) sets the preference for swapping anonymous memory over reclaiming file page cache. On GPU nodes, set it to `0` to `10`, or `1`. `vm.min_free_kbytes` sets the `min` watermark. `vm.watermark_scale_factor` sets the spacing between `min`, `low` and `high`. Its default of `10` means `0.1%` of RAM, and TiB-scale servers often raise it to `50` to `100` so that `kswapd` starts background reclaim earlier, before threads reach direct reclaim.
</details>

<details>
<summary>8. Why is swap usually disabled or set to minimal `swappiness` on GPU training nodes?</summary>

If part of a training rank's host memory is swapped to disk, each fault stalls that rank for milliseconds, and those stalls hold up the collective `NCCL` operations across every GPU in the job. A fast failure is better: a cgroup OOM (`exit 137`) lets the orchestrator restart or reschedule the job, while a whole multi-node cluster limping at 1% GPU utilization is worse.
</details>

<details>
<summary>9. How does the Linux OOM killer select a victim, and how do you use `oom_score_adj` to protect host daemons?</summary>

The kernel scores each candidate in `/proc/PID/oom_score`, roughly in proportion to its share of RAM plus swap, and adds `/proc/PID/oom_score_adj` (`-1000` to `+1000`). `-1000` makes a process immune. Setting `OOMScoreAdjust=-900` in `sshd.service`, `kubelet.service` and `containerd.service` means the OOM killer picks a workload process instead of a critical node daemon.
</details>

<details>
<summary>10. How do you distinguish a cgroup OOM kill from a global host OOM kill or a NUMA-constrained OOM kill?</summary>

In `dmesg -T` or `journalctl -k`, a cgroup OOM prints `oom-kill:constraint=CONSTRAINT_MEMCG,...,oom_memcg=/kubepods.slice/...` and increments `oom_kill` in that cgroup's `memory.events`, even when the host has hundreds of GiB free. A global OOM prints `constraint=CONSTRAINT_NONE` with low host-wide `free:` counts. A NUMA-constrained OOM prints `CONSTRAINT_MEMORY_POLICY` or `CONSTRAINT_CPUSET` when a pinned node is full.
</details>

<details>
<summary>11. What is NUMA, how do you inspect a server's NUMA distance matrix and PCIe device affinity, and what do `numastat` counters mean?</summary>

In a NUMA (*Non-Uniform Memory Access*) server, each CPU socket has local DRAM controllers and PCIe root complexes, and sockets connect through `UPI` or `Infinity Fabric`/`xGMI`. Remote access costs `1.3x` to `2.1x` the latency. `numactl --hardware` shows `10` for local and `21` for remote. For GPU and NIC affinity use `nvidia-smi topo -m`, `lstopo`, or `/sys/bus/pci/devices/<BDF>/numa_node`. In `numastat`, `numa_hit` is a local allocation as intended. `numa_miss` and `numa_foreign` mean a fallback to another node because the intended node was full. `other_node` means a process allocated memory while running on a different node.
</details>

<details>
<summary>12. What is the "first-touch" NUMA placement rule, how does it cause the GPU data-loader trap, and how do you fix it?</summary>

Under the default local policy, a page is allocated on the NUMA node of the CPU core that first writes it. If a data loader runs on socket `0` and faults its batch buffers there while feeding a GPU on socket `1`, every host-to-device DMA transfer crosses the inter-socket link. Launch each rank bound to its GPU's node with `numactl --cpunodebind=$node --membind=$node`, pin the `DataLoader` workers in `worker_init_fn`, and set `kernel.numa_balancing = 0`.
</details>

<details>
<summary>13. Compare explicit huge pages (`hugetlbfs`) and Transparent Huge Pages (`THP`), and state the recommended THP policy for training vs. inference.</summary>

Explicit huge pages (`2 MiB` or `1 GiB`) are configured with `vm.nr_hugepages` or boot parameters, sit in a dedicated pool that cannot be swapped, and applications must opt in with `MAP_HUGETLB` or `hugetlbfs`. THP backs anonymous memory with `2 MiB` pages automatically (`always`, `madvise` or `never`). Training nodes benefit from `always` or `madvise` for higher TLB reach. Latency-critical inference servers and databases use `madvise` or `never`, with `defrag=defer`, to avoid synchronous compaction stalls (`compact_stall`).
</details>

<details>
<summary>14. Why does a process's `RSS` often remain high after `free()` or Python `del`, and how do `jemalloc` and `tcmalloc` help?</summary>

User-space allocators such as glibc's ptmalloc and CPython's `pymalloc` keep freed blocks in internal bins or arenas for future allocations, and an arena cannot go back to the OS while one small object near its top stays live. Preloading `libjemalloc.so.2` or `libtcmalloc.so.4`, or setting `MALLOC_ARENA_MAX=2`, reduces arena fragmentation in multithreaded programs and returns unused pages more predictably.
</details>

<details>
<summary>15. Why do `fork()`ed Python `DataLoader` workers duplicate a shared Python `list` dataset in RAM, and how do you keep the dataset shared?</summary>

`fork()` shares the parent's pages copy-on-write, but reading a Python object still writes to it: CPython increments the object's reference count in its header, which triggers a copy-on-write fault for the whole `4 KiB` page. Store the dataset in contiguous `NumPy` arrays, `Apache Arrow` tables, `mmap` files, or with `torch.Tensor.share_memory_()`, so workers read raw bytes without touching Python object headers.
</details>

<details>
<summary>16. How do you read `/proc/pressure/memory` (PSI) and `sar -B` when diagnosing node slowdowns?</summary>

In `/proc/pressure/memory`, `some` is the percentage of time (`avg10`, `avg60`, `avg300`) in which at least one task waited on memory (reclaim, compaction or swap-in). `full` is the time when *all* non-idle tasks were stalled. In `sar -B`, `majflt/s` shows major faults, `pgscank/s` shows background `kswapd` scanning, and a non-zero `pgscand/s` proves that application threads are blocking in synchronous direct reclaim.
</details>

<details>
<summary>17. In `cgroup v2`, what is the difference between `memory.min`, `memory.low`, `memory.high`, and `memory.max`, and why does `memory.current` include page cache?</summary>

`memory.min` hard-protects memory from reclaim. `memory.low` protects it best-effort. `memory.high` throttles the cgroup and forces aggressive reclaim before anything is killed. `memory.max` is the hard ceiling, and reaching it triggers a cgroup OOM kill. `memory.current` includes both anonymous memory and file page cache charged to the cgroup. Near `memory.max` the kernel reclaims the cgroup's clean file cache first, so look at `anon` in `memory.stat` for the real non-reclaimable pressure.
</details>

<details>
<summary>18. What is pinned (page-locked) host memory, why do CUDA and RDMA require it, and what happens if `RLIMIT_MEMLOCK` is too small?</summary>

Pinned memory, created with `mlock()`, `cudaMallocHost()` or PyTorch `pin_memory=True`, locks physical pages in RAM so the kernel cannot swap or move them. That lets GPUs and RDMA NICs DMA directly, giving `2x` to `3x` faster `H2D` and `D2H` bandwidth and true async overlap with compute. Pinned pages are unevictable and show up as `Mlocked` in `/proc/meminfo`. They are capped by `RLIMIT_MEMLOCK` (`ulimit -l`). If it is too small, `cudaHostAlloc` or `ibv_reg_mr` fails with an out-of-memory error, which is why AI nodes set `memlock` to `unlimited` (`LimitMEMLOCK=infinity`).
</details>

<details>
<summary>19. What causes `mmap` or `malloc` to fail with `Cannot allocate memory` (`ENOMEM`) when `free -h` shows plenty of `MemAvailable`?</summary>

Five causes are common: hitting `vm.max_map_count` (default `65530` mappings per process; raise it to `1048576`), hitting `RLIMIT_MEMLOCK` while pinning memory, hitting a cgroup `memory.max` limit, strict overcommit (`vm.overcommit_memory=2`), or binding with `numactl --membind` to a single exhausted NUMA node.
</details>

<details>
<summary>20. How do you budget host RAM for an 8-GPU training server, and which `/proc/meminfo` fields indicate a kernel/driver memory leak?</summary>

Budget it as a sum: the OS and daemon reserve (about `16 GiB`), plus `num_gpus` x `workers_per_gpu` x the per-worker RSS and prefetch cost, plus the pinned staging buffers, the framework and NCCL host buffers, the dataset page cache, and the `/dev/shm` headroom for checkpoint staging. A kernel or driver leak shows up as `Slab` or `SUnreclaim` growing steadily (inspect with `slabtop`), or a growing `PageTables` or `VmallocUsed`.
</details>

## 1.18 CPU scheduling and cgroups v1 and v2

### Basics before you start

In simple words, CPU work is the job of running many threads on a few cores. The scheduler decides which thread runs where, and for how long.

Six terms come up in this part.

- **Core.** A core is one unit that can run instructions. A server chip holds many cores.
- **Thread.** A thread is one stream of work inside a program. A program with 16 threads can run on up to 16 CPUs at the same time, if the machine has that many free.
- **Logical CPU.** Linux counts each hardware thread as one logical CPU. With SMT, one physical core shows up as two logical CPUs. `nproc` prints the count that Linux sees.
- **Scheduler.** The scheduler is the part of the kernel that decides which thread runs on which CPU, and for how long. A thread that is ready to run, but has no free CPU, waits in a line called the run queue.
- **Cgroup.** A control group, or cgroup, is a kernel feature that puts processes into a group and sets limits on the group as a whole. A container or a Kubernetes pod runs inside a cgroup. Its limits appear as files under `/sys/fs/cgroup`.
- **Quota and weight.** A quota is a hard cap on CPU time, for example two CPUs' worth of time per period. A weight is a share. It matters only when the CPUs are busy.

A tiny example. A program with 16 busy threads runs on a machine with 4 free cores. Only 4 threads run at a time, and the other 12 wait in the run queue. Now give the same program a quota of 2 CPUs. It can use only 2 CPUs' worth of time in each period, even when the other 2 cores sit idle.

Why this matters: a service can look slow while its CPU use looks low, because a quota pauses the whole group at the end of each period. Section 7 explains this in full.

### 1. CPU basics

![CPU basics: sockets, cores, threads, caches](/img/tr/linux-02/07-cpu-basics.jpg)

*Figure 1.18.1. Sockets, cores, hardware threads, caches and logical CPUs.*

Two identical nodes run the same job and one is consistently slower. Before you blame the code, look at how the CPU is built, because the layout decides which threads compete for which resources.

A **processor**, also called a socket, is the physical chip, and it holds several cores. Each core may offer two or more hardware threads. That is **SMT** (simultaneous multithreading), and Intel calls it Hyper-Threading. The hardware threads on one core share its execution units and caches, so they are not two full cores. The operating system sees each hardware thread as a **logical CPU**. Count them with `nproc` and `lscpu`.

Caches sit between the core and main memory. **L1** belongs to each core, at about 32 to 64 KiB and about 1 ns. **L2** also belongs to each core, at about 0.5 to 2 MiB. **L3** is shared by a group of cores, holds tens of MiB, and answers in ten-plus ns. Past the caches sits DRAM, which can be local or remote. Remote memory is the NUMA effect from chapter 1.17.

Several ideas decide how much useful work a CPU does per second.

- **Clock rate** counts cycles per second, but what matters is what those cycles do. A faster clock can simply mean more stall cycles spent waiting for memory. The clock also moves with load, temperature and power policy, through turbo and throttling.
- **IPC**, or instructions per cycle, sums up efficiency in one number. A modern core finishes several instructions per cycle through pipelining, superscalar width, out-of-order execution and branch prediction. When IPC is low, below about 0.2 to 0.5, the CPU is mostly stalled, usually on memory. Then faster memory, better locality or fewer memory accesses help. When IPC is high, above about 1 to 2, the CPU is busy executing. The gain then comes from running fewer instructions, through a better algorithm, vectorisation or compiler options. `perf stat` reports IPC.
- **Utilisation** counts every cycle that is not idle, including cycles spent waiting on memory. A CPU at 100% busy is not necessarily 100% efficient. Most CPU tuning mistakes come from mixing the two up.
- **SMT** gives each thread less than a full core when its sibling is busy. It typically adds 10% to 30% throughput, but it can be a loss for latency-sensitive or memory-bound jobs. The scheduler puts one busy thread on each core before it uses a sibling. Some HPC and AI sites disable SMT in the BIOS, or leave sibling CPUs idle, for predictable per-thread performance.
- **User versus kernel time** shows the kind of work. Compute-heavy jobs such as training spend about 95 to 99% of their time in user code. I/O-heavy servers show high system time, because of system calls, interrupts and the network stack.
- **Saturation** is the state where runnable threads wait for a CPU. CPUs degrade gracefully near 100%, because the scheduler can prioritise and preempt, but latency still rises as the queue grows.
- **Threads versus processes.** Threads share memory, so communication is cheap, but one bug can crash all of them. Processes isolate each other, at a higher cost in memory and communication. Python's GIL limits CPU parallelism inside threads, which is why data loaders use processes. Native libraries such as PyTorch ops, BLAS and NCCL are multithreaded.
- **Priority inversion** happens when a low-priority thread holds a lock that a high-priority thread needs, while a medium-priority thread keeps running. The fix is priority inheritance, with `PTHREAD_PRIO_INHERIT` mutexes or `PI` futexes.
- **Spectre and Meltdown mitigations** cost CPU performance. Setting `mitigations=off` trades security for speed. That is a security decision, not a tuning knob.

### 2. The Linux scheduler

![The Linux scheduler](/img/tr/linux-02/08-scheduler.jpg)

*Figure 1.18.2. Per-CPU run queues, scheduling classes, fair scheduling, preemption and load balancing.*

#### Run queues, time sharing, preemption, load balancing

The scheduler is the kernel subsystem that assigns runnable threads, called tasks, to logical CPUs. It does three jobs.

1. **Time sharing.** When more tasks are runnable than there are CPUs, each one gets slices of time so that all of them make progress. The timer interrupt, `scheduler_tick`, drives the accounting and preemption decisions.
2. **Preemption.** When a higher-priority task becomes runnable, for example after an I/O completion wakes it, the scheduler may interrupt the running task so that the new one runs at once.
3. **Load balancing.** It moves tasks between CPUs so that no CPU sits idle while another one has a queue.

Each CPU has its own **run queue**, the list of runnable tasks waiting for that CPU. CFS keeps its queue as a red-black tree ordered by virtual runtime, so the next task to run is always at the left edge. Per-CPU queues avoid a global lock, and they keep a task on the CPU where its data is cached. That is **cache warmth**, a soft form of CPU affinity.

The balancer sometimes has to move tasks, and it skips a move when the expected cost is higher than the benefit. It uses **scheduling domains** that mirror the hardware: SMT siblings, cores that share an L3, and sockets or NUMA nodes. Migrations are cheap within a core, more expensive within a socket, and strongly resisted across NUMA nodes.

The time a runnable task waits for a CPU is **scheduler latency**, or run-queue latency. It is the signal that CPUs are saturated. When a node feels slow, look at it first.

#### Scheduling classes and policies

Each task has a **scheduling policy**, and each policy belongs to a **class**. The classes are strictly ordered, so a task in a higher class always runs before any task in a lower class.

| Class (highest first) | Policies | Meaning |
|---|---|---|
| **Stop** | (kernel internal) | Migration/stop tasks |
| **Deadline** | `SCHED_DEADLINE` | Earliest-deadline-first: "run for R within D every P"; admission-controlled; for hard-ish real-time |
| **Real-time** | `SCHED_FIFO`, `SCHED_RR` | Fixed priority 1 to 99. FIFO runs until it blocks or is preempted by a higher priority; RR round-robins among equals. A busy real-time task **starves everything of lower priority** on that CPU, including the shell you need to fix it. `RLIMIT_RTTIME` and the RT bandwidth limit (`kernel.sched_rt_runtime_us`, default 950000 of 1000000 µs) are the safety valve |
| **Fair (CFS/EEVDF)** | `SCHED_OTHER`/`SCHED_NORMAL`, `SCHED_BATCH`, `SCHED_IDLE` | The default for ordinary processes: time-sharing weighted by nice. `BATCH` is for CPU-bound jobs. `IDLE` runs only when nothing else wants the CPU |
| **Idle** | (idle task) | Runs when nothing else is runnable |

```bash
chrt -p $$                          # policy and priority of this shell
sudo chrt -f 50 ./latency_task      # run with SCHED_FIFO priority 50
sudo chrt -r 10 -p PID              # set RR priority on a running task
ps -eo pid,cls,rtprio,ni,pri,comm | head      # CLS: TS (normal), FF (FIFO), RR, B (batch), IDL, DLN
```

Use real-time policies sparingly, for genuinely latency-critical threads, together with CPU isolation and `RLIMIT_RTTIME`. Container runtimes usually forbid real-time priorities unless configured otherwise. cgroup v1 has `cpu.rt_runtime_us` for this, and v2 does not, so real-time work inside containers on v2 is hard.

#### Nice values and weights

The **nice value** runs from -20 to +19, with 0 as the default. It is the user-visible priority for the fair class. Each nice step changes the task's **weight** by about 25%. The weight at nice 0 is 1024, at nice 19 about 15, and at nice -20 about 88761. Under contention, a nice -5 task gets roughly 3x the CPU of a nice 0 task.

Nice matters only when tasks compete for the same CPU. When CPUs sit idle, it changes nothing. Use `nice -n 10 cmd` to start a command at a lower priority, and `renice -n 10 -p PID` to change a running one.

Since Linux 2.6.38, **autogroup** groups tasks by session, so that a `make -j` in one terminal does not drown the interactive shells in other terminals. As a side effect, nice between sessions behaves per group, not per process (`/proc/PID/autogroup`, `kernel.sched_autogroup_enabled`). On a systemd host, cgroups provide the real weighting between services, through `CPUWeight`.

#### CFS and EEVDF

The Completely Fair Scheduler (CFS) was the default fair scheduler from Linux 2.6.23 until roughly 6.6. It tracks each task's **virtual runtime** (`vruntime`), which is the time a task actually ran, scaled inversely by its weight. Tasks sit in a red-black tree ordered by `vruntime`, and the scheduler always picks the leftmost one, the task that has had the least CPU relative to its weight. A nice -5 task's `vruntime` grows more slowly, so it stays near the left and runs more. There is no fixed time slice: a target latency, the period in which every runnable task should run once, decides the slices. CFS has one known weakness. A task that slept for a long time has a very low `vruntime`, so when it wakes it can run for a long time and hurt latency-sensitive neighbours.

EEVDF (Earliest Eligible Virtual Deadline First) was merged in Linux 6.6 and is the fair-class scheduler of newer distributions. A task is eligible if it has not received more than its fair share. Among the eligible tasks, the scheduler picks the one with the earliest virtual deadline, which comes from the requested slice length and the weight. Tasks with short slices get earlier deadlines and so lower latency. The result is better wake-up latency without per-heuristic tuning.

For you, the interfaces stay the same: nice, `cpu.weight` and `cpu.max` all work as before. Check which kernel you run with `uname -r`.

#### Load balancing and migration cost

The kernel rebalances in three ways: periodically on the tick, when a CPU goes idle (idle balance), and at wake-up, when wake-affine picks a CPU near the waker or the task's previous CPU. Balancing walks the scheduling domains from the smallest, SMT siblings, to the largest, NUMA nodes.

Migrating a task across cores loses its L1 and L2 contents. Migrating it across sockets also loses locality to its memory. Frequent migration is a real overhead for latency-sensitive and memory-bound code, so pin such threads with affinity and keep their memory local. For AI workloads the pattern is one rank per GPU, pinned to the cores and memory closest to that GPU. Slurm's `--cpu-bind` and `--gpu-bind=closest`, and the Kubernetes CPU Manager static policy, both implement it.

#### Interrupts and softirqs

If one CPU is busy with network work and the application threads on that core slow down, the interrupt path is the likely cause, not your code.

Hardware interrupts from the NIC, NVMe and GPU run on the CPU they are routed to and preempt whatever runs there. Their deferred work runs as **softirqs**: the driver does the urgent part at once and schedules the rest a moment later, which `ksoftirqd` handles. Heavy network or storage traffic can take whole cores in interrupt context. You see it as `hi` and `si` in `top` and `mpstat`.

To control where interrupts land, use **IRQ affinity**: `/proc/irq/N/smp_affinity_list` and `/proc/interrupts`. For network queues, check RSS and RPS with `ethtool -l` and `/sys/class/net/eth0/queues/rx-*/rps_cpus`. Keep interrupts away from the cores that feed GPUs. The `irqbalance` daemon spreads IRQs for you, but it can fight manual pinning, so stop it or set `IRQBALANCE_BANNED_CPUS`. To find the culprit, run `mpstat -P ALL 1` and look for one CPU with high `%soft`, then `cat /proc/softirqs` to see which softirq is busy.

### 3. Observing CPUs

![Observing CPUs](/img/tr/linux-02/09-observing-cpus.jpg)

*Figure 1.18.3. The CPU numbers to read and what each one tells you.*

Each of the commands below shows a different part of the picture. Some ask how busy the CPUs are, and others ask how much of that busy time is really waiting.

```bash
nproc; lscpu; lscpu -e                 # topology: socket/core/CPU, NUMA node, cache sizes, SMT siblings
uptime                                 # load averages 1/5/15 min
mpstat -P ALL 1                        # per-CPU %usr %sys %iowait %irq %soft %steal %idle: find the hot CPU
vmstat 1                               # r (runnable), us sy id wa st
top -H                                 # threads; press 1 for per-CPU
pidstat -u -t 1                        # per-thread CPU, %wait (runnable but waiting for a CPU)
cat /proc/pressure/cpu                 # PSI: some avg10=...  (tasks waiting for CPU)
perf stat -e cycles,instructions,cache-misses,context-switches,cpu-migrations ./prog    # IPC and migrations
sudo turbostat --quiet --interval 5    # actual frequencies, C-states, package power, temperature
sudo perf sched record -- sleep 5; sudo perf sched latency | head      # per-task scheduling delay
sudo runqlat 10 1; sudo runqlen 10 1    # BCC: histogram of scheduler latency; run-queue length
```

- **Load average** from `uptime` is a smoothed count of tasks that are running, runnable, or in uninterruptible sleep (`D`). Compare it with the number of logical CPUs. A load of 90 on 64 CPUs may mean queuing, or it may mean many `D` tasks stuck on I/O (chapter 1.8).
- **`mpstat -P ALL`:** one CPU at 100% while the others sit idle points to a single-threaded bottleneck, or to interrupts pinned to one core (check `%soft` and `%irq`). On a VM, `%steal` means the hypervisor ran other guests on your vCPU, a sign of a noisy neighbour. `%iowait` is idle time with I/O outstanding, a poor metric (chapter 1.13).
- **Scheduler latency** is the true measure of CPU saturation. It comes from `%wait` in `pidstat -u`, `perf sched` and `runqlat`. A non-zero **PSI cpu `some`** value means runnable tasks waited. Container CPU limits add another form of saturation, throttling (section 7).
- **IPC** from `perf stat` shows how efficiently the CPU works. Below about 0.5, suspect memory stalls from NUMA, cache misses or the TLB, and consider huge pages, binding and data layout. A training job whose host threads show high CPU use and low IPC is memory-bound on the host.
- **Clock speed:** if `turbostat` shows clocks lower than you expect, the cause may be a power cap, thermal throttling ("cpu clock throttled" in `dmesg`), or a power-saving governor.
- **Profiling:** to find where the CPU time goes, sample at 99 Hz with `perf record -F 99 -a -g -- sleep 30` and view a flame graph. Collect both kernel and user stacks (chapter 1.24).

#### The method for CPU problems

1. Monitor utilisation and saturation for each CPU, using `mpstat`, PSI and `runqlat`. Include limits and throttling in containers.
2. Apply the USE method: utilisation, saturation and errors. Errors include machine-check and EDAC events, offlined CPUs and thermal events (`dmesg`, `mcelog`, `rasdaemon`).
3. Characterise the workload: user-to-system ratio, syscall rate, context-switch rate (voluntary means the thread blocked, involuntary means it was preempted; `pidstat -w` shows both), interrupt rate and thread count.
4. Profile the code to see which parts burn the cycles, and for CPU-bound jobs do cycle analysis with IPC and stall types.
5. Review the static setup: CPU model, microcode, BIOS power, SMT and NUMA settings, kernel version, governors, mitigations and cgroup limits.
6. Tune priority, binding, isolation and limits.
7. Run micro-benchmarks (`sysbench cpu`, `stress-ng`) only to establish the limits of the machine. They often test compiler flags more than CPUs.

Finish the first three steps before you tune anything. A tuning change made without measurements is only a guess.

### 4. Controlling placement and priority

#### Affinity

Affinity says which CPUs a process may use.

```bash
taskset -c 0-7 ./prog                  # start on CPUs 0..7
taskset -cp 8-15 PID                   # move a running process (all its threads: -a)
taskset -pc PID                        # show affinity list
numactl --cpunodebind=1 --membind=1 ./prog      # node-level CPU + memory binding (chapter 1.17)
cat /proc/PID/status | grep -E 'Cpus_allowed_list|Mems_allowed_list'
python3 -c 'import os; os.sched_setaffinity(0, {0,1,2,3}); print(os.sched_getaffinity(0))'
```

Affinity passes down to children and to threads created later. A cgroup `cpuset` (section 6) restricts the allowed set from outside, and affinity can only narrow that set, never escape it.

A few pitfalls catch people out.

- Pinning on a shared host can collide with other tenants who pin the same cores, so contention rises while other CPUs sit idle.
- Pins go stale after hardware or topology changes.
- Pinning a multithreaded process to fewer cores than it has busy threads causes contention.
- One thread per physical core avoids SMT contention, so choose deliberately between pinning to both siblings and pinning to one.
- OpenMP, MKL and BLAS thread pools can oversubscribe, so check `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `OMP_PROC_BIND` and `OMP_PLACES`.

### 5. Control groups: the idea

A **control group**, or **cgroup**, is a kernel mechanism that groups processes and applies resource accounting and limits to the group as a whole. `nice` and `ulimit` act on a single process. A cgroup gives a set of processes a combined budget: these 40 processes together may use at most 4 CPUs and 16 GiB.

Cgroups are the basis of container limits (Docker `--cpus` and `--memory`) and Kubernetes requests and limits. They also confine Slurm jobs, and systemd uses them for `CPUQuota=` and `MemoryMax=` (chapter 1.15). Cgroups are a kernel feature that does not depend on systemd, but on modern systems systemd manages most of them.

Cgroups form a **tree** that appears as a special filesystem under `/sys/fs/cgroup`. Each directory is a cgroup, so creating a directory creates a group. The files inside are its interface: `cgroup.procs` lists the member PIDs, and the other files set limits or show statistics. A process belongs to one cgroup at a time, and its children inherit that membership.

Controllers are the resource-specific parts: `cpu`, `cpuset`, `memory`, `io` (`blkio` in v1), `pids`, `hugetlb`, `rdma`, `devices`, `freezer` and `misc`.

#### v1 versus v2

A GPU node that works on one distribution can behave differently on the next, because the cgroup layout may change under your tools. Know which version you run.

| | cgroups v1 | cgroups v2 |
|---|---|---|
| Hierarchies | **One hierarchy per controller** (`/sys/fs/cgroup/cpu/`, `/memory/`, ...) | **A single unified hierarchy** |
| Process membership | A process may sit in a different group in each hierarchy | A process is in **exactly one** cgroup |
| Mount | many mounts | one `cgroup2` mount at `/sys/fs/cgroup` |
| Processes in non-leaf groups | Allowed | **"No internal processes" rule**: only leaf cgroups may contain processes when child controllers are enabled |
| Controller enabling | Implicit by mount | Explicit: write `+cpu +memory` into the parent's `cgroup.subtree_control` |
| CPU interface | `cpu.shares`, `cpu.cfs_quota_us`/`cpu.cfs_period_us` | `cpu.weight` (1 to 10000, default 100), `cpu.max` ("quota period"), `cpu.stat` |
| Memory interface | `memory.limit_in_bytes`, `memory.usage_in_bytes` | `memory.max`, `memory.high`, `memory.low`, `memory.min`, `memory.current`, `memory.events`; unified accounting of kernel memory, page cache and swap |
| I/O | `blkio` (throttle works on direct I/O only) | `io.max`, `io.weight`, works with buffered writeback |
| Pressure info | none | `*.pressure` (PSI) files per group |
| Status | Legacy | **Default** on current distributions (RHEL 9, Ubuntu 22.04+, Debian 11+, Fedora) |

v1 gave each controller its own tree. That flexibility was almost never used, and it let controllers interact badly. v2 has one tree, which is easier to reason about and to delegate. Hybrid systems mount both, usually v2 at `/sys/fs/cgroup/unified`.

```bash
stat -fc %T /sys/fs/cgroup/          # cgroup2fs = pure v2; tmpfs = v1 or hybrid
cat /proc/self/cgroup                # v2: single line "0::/path"; v1: many lines "N:controller:/path"
cat /sys/fs/cgroup/cgroup.controllers
# switch (boot parameter): systemd.unified_cgroup_hierarchy=1 (v2) or =0 (v1)
```

Older container tooling expects v1: old Docker, Kubernetes before 1.25, some NVIDIA container toolkit and GPU monitoring tools, old cAdvisor, and older Java versions. Check compatibility before you move a fleet to v2.

### 6. cgroups v2 by hand

![Control groups v2 by hand](/img/tr/linux-02/10-cgroups-v2.jpg)

*Figure 1.18.4. The cgroup v2 tree, controllers, creating a group by hand, and the no-internal-processes rule.*

The files are plain text, and once you have created a group by hand you know which file to read when a pod behaves strangely. The steps need root, so work in a throwaway VM.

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

`mkdir` creates a group and the kernel fills it with files. Writing to `cgroup.subtree_control` enables controllers for the children. Writing a PID to `cgroup.procs` moves that process into the group. Nothing here needs a daemon: the filesystem itself is the interface.

Every cgroup has the same core files.

| File | Meaning |
|---|---|
| `cgroup.procs` | PIDs in the group (write a PID to move it; moves all its threads) |
| `cgroup.controllers` | Controllers available to this group |
| `cgroup.subtree_control` | Controllers enabled for children |
| `cgroup.events` | `populated 0/1`, `frozen`; pollable to learn when a group becomes empty |
| `cgroup.freeze`, `cgroup.kill` | Freeze all processes; kill them all (kernel 5.14+) |
| `cgroup.stat` | Number of descendants and dying descendants |

Remove a cgroup with `rmdir`, not `rm -r`, and only when it has no processes and no children.

#### The no-internal-processes rule and delegation

In v2, a cgroup that enables controllers in `cgroup.subtree_control` cannot also hold processes, except the root. A branch can pass resources down, or it can hold a workload, but not both. So `/slice/service-a/` holds processes and `/slice/` only organises them. That is why a container runtime or systemd creates a leaf scope or service for each workload. If `echo +cpu > cgroup.subtree_control` fails with "Device or resource busy", the group still holds processes. Move them into a child first.

Delegation lets an unprivileged user or a container manager run a subtree. You `chown` the directory and the files `cgroup.procs`, `cgroup.subtree_control` and `cgroup.threads` to that owner, or set `Delegate=yes` on a systemd unit. The delegatee can create descendants and set limits within the budget the parent grants, but cannot exceed it. Rootless containers and Kubernetes pods rely on this.

Never run a second manager of the same cgroup tree. A custom script that writes under `/sys/fs/cgroup/system.slice` while systemd owns that tree causes conflicts. That single-writer rule is why the kubelet and the container runtime must use the same cgroup driver (section 9).

### 7. The CPU controller: weight, quota and throttling

![CPU weight, quota and throttling](/img/tr/linux-02/12-cpu-weight-quota.jpg)

*Figure 1.18.5. cpu.weight compared with cpu.max, why a quota throttles, and cpuset.*

#### Weight (shares): relative fairness

`cpu.weight` runs from 1 to 10000, with a default of 100. Its v1 equivalent is `cpu.shares`, which defaults to 1024. The weight sets a group's proportion only under contention, and only among siblings. Two sibling groups with weights 100 and 300 receive 25% and 75% of the CPU when both want more than they get. If one goes idle, the other may use everything. This is the mechanism behind the Kubernetes CPU request. A weight never wastes capacity and never limits anything on its own: on an idle machine it is invisible, and under pressure it decides the split.

#### Quota: hard ceiling (CFS bandwidth control)

`cpu.max` takes the form `$MAX $PERIOD`, in microseconds, with a default of `max 100000`. The value `200000 100000` means the group may use up to 200 ms of CPU time per 100 ms period, which is two CPUs' worth summed across all its threads. The v1 equivalents are `cpu.cfs_quota_us` and `cpu.cfs_period_us`. The quota is the Kubernetes CPU limit, and it is what Docker's `--cpus` sets.

```bash
echo "200000 100000" | sudo tee /sys/fs/cgroup/demo/cpu.max     # at most 2 CPUs
echo 50  | sudo tee /sys/fs/cgroup/demo/cpu.weight              # half the default weight under contention
echo "max 100000" | sudo tee /sys/fs/cgroup/demo/cpu.max         # remove the ceiling
cat /sys/fs/cgroup/demo/cpu.stat
# usage_usec, user_usec, system_usec, nr_periods, nr_throttled, throttled_usec, nr_bursts, burst_usec
```

How throttling works. Each period, the group receives its quota and hands it out to the per-CPU run queues in slices (`sched_cfs_bandwidth_slice_us`, default 5 ms). When the group uses up its quota before the period ends, every thread in the group pauses until the next period starts, even when other CPUs sit idle. A program with 16 busy threads and a 2-CPU quota burns its 200 ms of quota in about 12.5 ms, then sleeps for 87.5 ms of every period.

Three consequences follow.

1. Average utilisation looks low, at about 2 CPUs, but tail latency is awful, because request handlers can stop for up to a full period.
2. More threads make it worse. Thread pools sized from `nproc` oversubscribe, because `nproc` reports the host's CPUs rather than the limit. Go (`GOMAXPROCS`), Java before container support, OpenMP and Python's `os.cpu_count()` all need the limit passed in or detected (`automaxprocs`, `-XX:ActiveProcessorCount`, `OMP_NUM_THREADS`).
3. Kernels before 5.4 had a slice-expiry bug that throttled even when quota went unused, so use a recent kernel. `cpu.max.burst` (5.14+) lets a group save unused quota for short bursts.

To detect throttling, compare `nr_throttled` with `nr_periods` in `cpu.stat`, and check `throttled_usec`. cAdvisor exposes `container_cpu_cfs_throttled_periods_total` and `container_cpu_cfs_periods_total`. The group's `cpu.pressure` file shows it too.

For latency-sensitive services, a common practice is to set CPU requests, which become weights, and to avoid tight limits. For batch and AI jobs, limits protect your neighbours, but make sure data-loader and communication threads are counted. The CPU Manager static policy gives exclusive cores to Guaranteed pods and makes quota irrelevant for them.

#### cpuset: which CPUs and memory nodes

A quota says how much time a group may use. A cpuset says where that time may be spent. `cpuset.cpus` and `cpuset.mems` restrict the CPUs and NUMA nodes a group may use, and `cpuset.cpus.effective` and `cpuset.mems.effective` show what is actually in force. v2 adds **partitions**: setting `cpuset.cpus.partition` to `root` or `isolated` makes a group with exclusive CPUs, taken out of the parent's scheduler load balancing. That is a runtime alternative to `isolcpus`.

```bash
echo "+cpuset" | sudo tee /sys/fs/cgroup/cgroup.subtree_control
echo 4-7 | sudo tee /sys/fs/cgroup/demo/cpuset.cpus
echo 0   | sudo tee /sys/fs/cgroup/demo/cpuset.mems        # NUMA node 0 only
cat /sys/fs/cgroup/demo/cpuset.cpus.effective
```

A cpuset is a hard allow-list with no throttling, so it suits a job that must run on cores 4 to 7. A quota suits a job that may run on any cores, as long as it gets 4 CPUs' worth of time. Slurm's `task/cgroup` and the Kubernetes CPU Manager use cpusets for exclusive cores.

#### Other controllers in brief

| Controller | Key v2 files | Notes |
|---|---|---|
| `memory` | `memory.max`, `memory.high`, `memory.low`/`memory.min`, `memory.current`, `memory.stat`, `memory.events`, `memory.swap.max`, `memory.oom.group` | Counts anon, page cache, kernel memory, swap (chapter 1.17). **Pinned/GPU-registered host memory and hugetlbfs count differently**: a data loader with large pinned buffers hits `memory.max` sooner than expected |
| `io` | `io.max` (`MAJ:MIN rbps= wbps= riops= wiops=`), `io.weight`, `io.latency`, `io.stat` | Works for buffered writes with cgroup-aware writeback |
| `pids` | `pids.max`, `pids.current` | Stops fork bombs; Kubernetes `podPidsLimit` |
| `hugetlb` | `hugetlb.2MB.max`, `hugetlb.1GB.max` | Cap huge-page use |
| `rdma` | `rdma.max`, `rdma.current` | Limits RDMA/IB verbs resources per group |
| `devices` | v1 `devices.allow/deny`; v2 implemented as **eBPF programs** attached to the cgroup | Which device nodes (e.g. `/dev/nvidia*`) the group may open. This is how runtimes expose GPUs to a container, and why GPU access can break after a v2 migration or a systemd reload that rewrites device rules |
| `freezer` | v1 `freezer.state`; v2 `cgroup.freeze` | Pause an entire group |

GPUs are not a cgroup controller. Device access is controlled through the devices cgroup, which allows nodes such as `/dev/nvidia0`, `/dev/nvidiactl` and `/dev/nvidia-uvm`. Runtime hooks such as the NVIDIA Container Toolkit complete the picture. GPU quantity is controlled by the Kubernetes device plugin and scheduler, and by Slurm GRES with `ConstrainDevices=yes`.

#### PSI and monitoring per cgroup

Each cgroup has `cpu.pressure`, `memory.pressure` and `io.pressure`, in the form `some avg10=... avg60=... avg300=... total=...`. `some` means at least one task stalled. `full` means all non-idle tasks stalled. Per-cgroup PSI is the best signal that a container is starved for a resource, and it drives `systemd-oomd` and Kubernetes node-pressure eviction. Other tools: `systemd-cgls`, `systemd-cgtop`, `cat /proc/PID/cgroup`, `docker stats`, `kubectl top pod`, `crictl stats`. Before you raise a limit, check the pressure file to confirm which resource is short.

### 8. Systemd, Docker, Slurm and the cgroup tree

![Who owns the cgroup tree](/img/tr/linux-02/13-cgroup-tree-owner.jpg)

*Figure 1.18.6. systemd as the owner, Docker, Slurm and Kubernetes subtrees, and how to find a workload's cgroup.*

Most of the time you do not create cgroups yourself. systemd, Docker and Slurm create them, and you need to know where they land.

systemd owns the tree on most systems and organises it into **slices**: `-.slice` is the root, `system.slice` holds services, `user.slice` holds login sessions, and `machine.slice` holds VMs and containers. Services and **scopes** sit inside the slices. A scope groups processes that were created outside systemd, such as a container or a login session. Kubernetes gets its own `kubepods.slice`, with a branch for each QoS class.

systemd directives map onto cgroup files.

| systemd | cgroup file |
|---|---|
| `CPUWeight=` | `cpu.weight` |
| `CPUQuota=200%` | `cpu.max` |
| `AllowedCPUs=` | `cpuset.cpus` |
| `MemoryMax=`, `MemoryHigh=`, `MemoryLow=` | the memory files |
| `IOWeight=`, `IOReadBandwidthMax=` | the I/O files |
| `TasksMax=` | `pids.max` |

To experiment, use `systemctl set-property --runtime unit CPUQuota=50%`, or `systemd-run --scope -p CPUQuota=100% -p MemoryMax=2G command`, which starts one command inside its own transient scope with the limits you name. Watch the result with `systemd-cgls` and `systemd-cgtop`.

Slurm confines jobs through cgroups. Set `ProctrackType=proctrack/cgroup` and `TaskPlugin=task/cgroup,task/affinity`. In `cgroup.conf`, set `ConstrainCores=yes`, `ConstrainRAMSpace=yes`, `ConstrainDevices=yes` and `ConstrainSwapSpace=yes`. Each job gets a cgroup under the `slurmstepd` tree, with its cores, memory and GPUs confined. Memory overshoot triggers an OOM kill of the job step, reported as `OUT_OF_MEMORY`. Slurm must match the cgroup version that the node actually mounts, and v2 support needs a recent Slurm.

Docker and containerd create a cgroup for each container. For example: `docker run --cpus 2 --cpu-shares 512 --cpuset-cpus 0-3 --memory 8g --memory-swap 8g --pids-limit 512 --gpus all`. runc creates the cgroup, writes the limits and moves the container's init process into it. With the systemd driver, the cgroup is a transient scope named `docker-<id>.scope`. Inside the container, `/proc/self/cgroup` shows `0::/` (the cgroup namespace view, chapter 1.19), and `/sys/fs/cgroup/cpu.max` shows the container's own limit. Tools that read `/proc/cpuinfo` or `nproc` still see the host's CPUs, unless you use lxcfs or a runtime that understands limits.

### 9. Kubernetes and cgroups

On the node, a pod's request turns into a number in one of the files from section 6. The kubelet and the container runtime do the translation.

| Pod spec | cgroup v1 | cgroup v2 |
|---|---|---|
| `requests.cpu: 500m` | `cpu.shares = 512` | `cpu.weight` (converted from shares) |
| `limits.cpu: 2` | `cpu.cfs_quota_us = 200000`, period 100000 | `cpu.max = 200000 100000` |
| `requests.memory` | used for scheduling and eviction | same (`memory.min` only with the MemoryQoS feature) |
| `limits.memory: 4Gi` | `memory.limit_in_bytes` | `memory.max` |
| `podPidsLimit` | `pids.max` | `pids.max` |

The QoS class comes from the requests and limits you set, and it decides a pod's position in the cgroup tree and its order for OOM and eviction. A **Guaranteed** pod sets requests equal to limits for every container, for both CPU and memory. A **Burstable** pod sets some request or limit, but not all equal. A **BestEffort** pod sets none. `oom_score_adj` follows the class: Guaranteed gets -997, BestEffort gets 1000, and Burstable falls in between, so BestEffort pods die first.

With `--cpu-manager-policy=static`, Guaranteed pods that request integer CPUs get **exclusive cores** set through a cpuset. Combine this with the Topology Manager (`single-numa-node` or `best-effort`), the Memory Manager and the Device Manager to align CPU, memory and GPUs or NICs to one NUMA node. This is the standard recipe for GPU training pods that need stable host-thread performance. Reserve system cores with `--reserved-cpus`, or `kubeReserved` and `systemReserved`.

The cgroup driver must match across the stack. Set `cgroupDriver: systemd` in the kubelet and `SystemdCgroup = true` in containerd's `config.toml`. On systemd hosts, always use `systemd`, so there is one writer of the tree. A mismatch can give nodes that behave strangely under resource pressure, or a kubelet that fails to start. Kubernetes supports cgroup v2 as GA from 1.25, with kernel 5.8 or newer, preferably 5.14. Run `crictl info` and `stat -fc %T /sys/fs/cgroup` to see what your node really runs.

Gotchas: CPU limit throttling (section 7). Memory limits count page cache, so a container can look like it leaks memory that is only cache. The kernel reclaims that cache at the limit, but alerts fire first, so use the working set and check `inactive_file` in `memory.stat`. `OOMKilled` with exit 137 is a different event from a node-level eviction. And containers can lose GPU access after `systemctl daemon-reload` or a cgroup driver mismatch, because the device rules reset. The fix is `nvidia-ctk runtime configure --runtime=containerd --cdi.enabled` with matching driver settings. Verify against the current NVIDIA Container Toolkit docs.

### 10. Troubleshooting

When a node gets slow, ask the questions in this order: is a CPU saturated (PSI, `runqlat`, load versus logical CPUs, `D` tasks)? Is it throttled by a quota? Are interrupts landing on the wrong cores? Is the cause memory (chapter 1.17) or I/O (chapter 1.13)?

Recurring cgroup failures:

- **`echo ... > cgroup.subtree_control` fails.** The group still has processes, or the parent has not enabled that controller yet. Enable controllers top down.
- **A controller is missing in v2.** It is probably mounted in a v1 hierarchy (hybrid mode), or unsupported by the kernel config. Check `cat /proc/cgroups`.
- **A process will not move into a group.** You may have written a TID instead of a PID, the target may be a threaded or invalid cgroup, or you lack write permission on the closest common ancestor's `cgroup.procs`.
- **A limit looks ineffective inside a container.** The tool probably reads the host's `/proc`. Check `/sys/fs/cgroup` from inside the container instead.
- **Docker or Kubernetes breaks after a distro upgrade.** The distro probably moved to v2, and old tools (cAdvisor, Docker before 20.10, NVIDIA toolkit before 1.4, some monitoring agents) misbehave on v2.
- **`dmesg` shows `sched: RT throttling activated`.** A real-time task used its 95% share. Fix the task, not the limit.
- **Interference between system services and workload cores.** Check systemd `CPUAffinity`, `tuned` isolation and the `irqbalance` ban mask.
- **A large `nr_dying_descendants` in `cgroup.stat`.** Dying cgroups pile up after heavy container churn, with their memory not yet reclaimed. This is a known source of slowdowns, depending on the kernel version.

### 11. CPU failure modes on GPU and inference nodes

![CPU troubleshooting from symptom to fix](/img/tr/linux-02/16-cpu-troubleshooting.jpg)

*Figure 1.18.7. Five CPU failure modes: first command, evidence, fix, and the common mistakes.*

In simple words, these are the CPU problems that make a GPU or inference service slow. Most of them look like a busy machine that is not busy. Measure the quota and the placement before you add cores.

#### CFS quota throttling in Kubernetes

A pod with `limits.cpu: 4` gets a quota of 400 ms of CPU time in every 100 ms period. Its average use can stay under 4 CPUs, and it can still be throttled. When the quota runs out before the period ends, every thread in the pod pauses until the next period. The result is latency spikes of tens of milliseconds, while the averages look fine. The sign is a `nr_throttled` counter that keeps rising.

```bash
kubectl get pod llm-server-7d9c8-x2k4q -n inference -o jsonpath='{.spec.containers[0].resources}'
kubectl top pod llm-server-7d9c8-x2k4q -n inference --containers
cat /sys/fs/cgroup/kubepods.slice/kubepods-pod9a7c2f.slice/cri-containerd-4b1e0c.scope/cpu.stat
cat /sys/fs/cgroup/kubepods.slice/kubepods-pod9a7c2f.slice/cri-containerd-4b1e0c.scope/cpu.max
```

The same signal is available from cAdvisor in Prometheus. The ratio below is the share of periods that ended in a throttle.

```text
rate(container_cpu_cfs_throttled_periods_total{pod="llm-server-7d9c8-x2k4q"}[5m])
  / rate(container_cpu_cfs_periods_total{pod="llm-server-7d9c8-x2k4q"}[5m])
```

```text
usage_usec 1834771200
user_usec 1702440000
system_usec 132331200
nr_periods 48210
nr_throttled 31902
throttled_usec 1184000000
400000 100000
```

About two in three periods (31902 of 48210) ended with the quota spent, and `kubectl top` shows only around 1.4 cores on average. That is the signature. A sustained throttle ratio in the tens of percent on a latency-critical pod is worth fixing. The fix is to raise or remove the CPU limit for that pod, or to make the thread count fit the limit. Give a Guaranteed pod integer CPUs with the static CPU Manager policy, and it gets exclusive cores with no quota. After a change, watch the throttle ratio fall, and check p99 latency, not just the average.

#### Thread pools that ignore the quota

A quota limits time, but the thread count is set by what the runtime sees. `nproc` and `os.cpu_count()` report the host's CPUs. `os.sched_getaffinity` reports the CPUs the cgroup cpuset allows, and that is still the host's set when no cpuset is used. Neither one shows the quota. Check both values, and the quota file.

```bash
python3 -c "import os; print(os.cpu_count(), len(os.sched_getaffinity(0)))"
cat /sys/fs/cgroup/cpu.max
```

```text
128 128
400000 100000
```

A pod with a 4-CPU quota on a 128-core host starts 128 threads, and they throttle one another. Set the thread count from the quota. Use `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, `GOMAXPROCS` (through automaxprocs in Go), `-XX:ActiveProcessorCount` in Java, or `torch.set_num_threads()` in PyTorch.

#### NUMA mismatch with GPU affinity

A pod can have its CPUs on one NUMA node and its GPU on another. Every host-to-device copy then crosses the interconnect, and the GPU waits on the host. The first step is to read the GPU's home node, and then the placement of the process.

```bash
nvidia-smi topo -m
cat /sys/bus/pci/devices/0000:3b:00.0/numa_node
numastat -p <pid>
taskset -cp <pid>
```

```text
        GPU0   GPU1   GPU2   GPU3   CPU Affinity   NUMA Affinity
GPU0     X     NV12   SYS    SYS    0-31,64-95     0
GPU1    NV12    X     SYS    SYS    0-31,64-95     0
GPU2    SYS    SYS     X     NV12   32-63,96-127   1
GPU3    SYS    SYS    NV12    X     32-63,96-127   1
numastat -p 41877
Per-node process memory usage (in MBs) for PID 41877 (python)
                           Node 0          Node 1           Total
                  --------------- --------------- ---------------
Huge                         0.00            0.00            0.00
Heap                         1.02           18.44           19.46
Stack                        0.05            0.03            0.08
Private                      1.09           12.14           13.23
----------------  --------------- --------------- ---------------
Total                        2.16           30.61           32.77
```

Here GPU0 belongs to node 0, while `taskset` shows that the loader is pinned to CPUs 32 to 63 on node 1. Its memory is split across both nodes, and `numa_miss` and `other_node` rise in `numastat`. The fix is to bind each rank to its GPU's node, with `numactl --cpunodebind` and `--membind`. In Kubernetes, set `topologyManagerPolicy: single-numa-node` and `cpuManagerPolicy: static` in the kubelet config (check the file with `grep -i topologymanager /var/lib/kubelet/config.yaml`). Then the scheduler aligns the CPUs, memory and device to one node.

#### Noisy neighbour and CPU steal

A noisy neighbour is another workload that takes the cores your service needs. There are two forms. On a VM, the hypervisor runs other guests on your vCPU, and that shows as `%steal`. On a shared node, another pod's threads run on the same cores, because neither pod has an exclusive cpuset. Your service then waits in the run queue, and its PSI `cpu` value rises.

```bash
mpstat -P ALL 1                                           # %steal on a VM; one hot CPU
ps -eo pid,psr,pcpu,comm --sort=-pcpu | head              # psr = the CPU each thread last ran on
cat /sys/fs/cgroup/kubepods.slice/kubepods-pod3c81a7.slice/cpu.pressure
crictl stats                                              # CPU per container on the node
```

The fix depends on the form. For steal, move the VM or ask the platform team for a dedicated host. On a shared node, move the batch job to another node, or cap it with a CPU limit. For the inference service, use Guaranteed QoS with integer CPUs and the static CPU Manager, so it owns its cores. Keep the request in step with the real need, because the request sets the cgroup weight when the node is busy.

#### Interrupts and power caps on the GPU feeder cores

Two more causes often look like a slow service. The first is interrupts. One core at high `%soft` in `mpstat -P ALL 1` means network or storage softirqs are running there, and they steal time from the threads on that core. Check `cat /proc/interrupts` and move the IRQs, as described in the CPU section above.

The second is a power or thermal cap. The clock falls, and the same code runs slower. Check it with `sudo turbostat --quiet --interval 5` and with `dmesg -T | grep -i "clock throttled"`. If the actual frequency is well below the rated one, look at the power limit or the cooling, not the code.

### 12. Common mistakes

- Treating CPU utilisation as efficiency. Stall cycles count as busy time.
- Reading the load average without counting `D` tasks or comparing it to the logical CPU count.
- Setting tight CPU limits on latency-sensitive or highly threaded services.
- Pinning threads without considering SMT siblings, IRQs or NUMA memory.
- Using real-time priorities without isolation or bandwidth limits.
- Running two cgroup managers, such as a script plus systemd, or mismatched Kubernetes and containerd drivers.
- Assuming `nproc` reflects the container limit.
- Forgetting that v2 forbids processes in non-leaf groups that have controllers enabled.
- Disabling mitigations, or enabling `nohz_full`, without understanding the security or kernel-config consequences.

### 13. Interview angles

- "Explain how a Kubernetes CPU limit is enforced, and why a pod can be throttled at 30% average usage." CFS bandwidth, the period, bursts across threads, `nr_throttled`.
- "cgroup v1 versus v2: what changed, and why does it matter for GPU nodes?" Unified hierarchy, eBPF device control, PSI, delegation, tooling compatibility.
- "Requests versus limits at the kernel level." Shares or weight versus quota.
- "How would you give a training job stable CPU performance?" CPU Manager static, Topology Manager, IRQ isolation, governors, SMT, binding to the GPU-local NUMA node, and avoiding quota.
- "The load average is high but the CPUs are idle." Uninterruptible sleep and I/O.
- "CFS versus EEVDF in one paragraph."

### How it fails

In simple words, these are the CPU failures seen most often, with the check to run first and the fix for each.

1. **Latency spikes while CPU use looks low.** The quota is throttling the group. Check `nr_throttled` in `cpu.stat` and the throttle ratio in cAdvisor. Raise or remove the CPU limit for that service, and match the thread count to it.
2. **Every core busy, but the GPUs idle.** Host threads are starved, or they run far from their GPU. Check `nvidia-smi topo -m`, `numastat -p`, and the run queue with `runqlat` or PSI `cpu`. Bind the loader to the GPU's node, and use the static CPU Manager for exclusive cores.
3. **Load average high, CPUs idle.** Tasks in `D` state count in the load average, so the wait is on I/O or a stuck mount. Check `ps axo stat,pid,wchan,comm | grep '^D'`, then `vmstat 1` and its `b` and `wa` columns.
4. **One CPU at 100% in `mpstat`, the rest idle.** Interrupts or softirqs are pinned to one core. Check `%soft` and `%irq`, then `/proc/interrupts`, and move the IRQ affinity away from the feeder cores.
5. **Steal time on a VM.** The hypervisor runs other guests on your vCPUs. Check `%steal` in `mpstat -P ALL 1`. Ask for a dedicated host or a different placement. Tuning inside the guest does not fix it.
6. **Clocks well below the rated speed.** A power cap, thermal throttling, or a power-saving governor is holding the clock down. Check `turbostat` and `dmesg` for "clock throttled", then check the governor with `cpupower frequency-info`.
7. **`dmesg` shows `sched: RT throttling activated`.** A real-time task used its share of the CPU time. Fix the task, not the limit.
8. **Pods do not start, or behave oddly under pressure, after a kubelet or containerd change.** The cgroup drivers disagree. Check `stat -fc %T /sys/fs/cgroup`, `crictl info`, and the kubelet `cgroupDriver`. Set `systemd` on both sides.
9. **A pod with a fine average still misses its latency target.** Its threads wait in the run queue behind a neighbour. Check `psr` in `ps` for the neighbour, and the victim's `cpu.pressure`. Give the service exclusive cores, or move the neighbour.
10. **`nproc` says 128, the container has 4 CPUs, and throughput is poor.** The runtime starts too many threads. Check `os.sched_getaffinity` and `/sys/fs/cgroup/cpu.max`, then set the thread-count variables.

### Checkpoint questions (20)

<details>
<summary>1. What is the difference between a processor socket, a physical core, an SMT hardware thread, and a logical CPU?</summary>

A processor **socket** (package) holds several physical **cores**. With **SMT** (*Simultaneous Multithreading*, also called Hyper-Threading), each core presents two or more **hardware threads** that share the core's execution units and its L1 and L2 caches. Linux schedules tasks onto each hardware thread as a separate **logical CPU**, which you can see with `nproc` and `lscpu -e`.
</details>

<details>
<summary>2. Why can `100%` CPU utilization be inefficient, and what does an `IPC` below `0.5` versus above `1.0` tell you?</summary>

OS CPU utilization counts every non-idle cycle, including the **memory-stall cycles** spent waiting on cache misses or DRAM fetches. An **IPC** (*instructions per cycle*, from `perf stat`) below about `0.5` means the CPU is mostly stalled on memory. The fixes are NUMA binding, huge pages or cache-friendly data layouts. An IPC above about `1.0` to `2.0` means the CPU is busy retiring instructions, and you optimize with better algorithms, SIMD vectorization or compiler flags.
</details>

<details>
<summary>3. Name the five Linux scheduling classes in strict priority order and explain the danger of `SCHED_FIFO` / `SCHED_RR`.</summary>

From highest to lowest: (1) **Stop**, (2) **Deadline** (`SCHED_DEADLINE`), (3) **Real-time** (`SCHED_FIFO` and `SCHED_RR`, priorities `1` to `99`), (4) **Fair** (`CFS`/`EEVDF`, covering `SCHED_NORMAL`, `SCHED_BATCH` and `SCHED_IDLE`), and (5) **Idle**. Real-time tasks strictly preempt the Fair class, so a spinning `SCHED_FIFO` thread starves every normal process on that CPU, including `sshd` and your shell. The RT bandwidth limit (`kernel.sched_rt_runtime_us = 950000` of `1000000 µs`) is the safety valve.
</details>

<details>
<summary>4. How do `nice` values (`-20` to `+19`) map to scheduler weights, and what does `autogroup` do?</summary>

Each `nice` step changes a task's weight by about `25%`. Nice `0` has weight `1024`, nice `-20` has `88761`, and nice `+19` has `15`. A `nice -5` task gets roughly `3x` the CPU share of a nice `0` task, but only when the two compete on the same CPU. With `kernel.sched_autogroup_enabled`, tasks are grouped by session, so a parallel `make -j` in one terminal does not starve interactive shells in another.
</details>

<details>
<summary>5. How does CFS (`vruntime`) pick the next task to run, and what did EEVDF (Linux 6.6+) improve?</summary>

CFS tracks each task's weighted **virtual runtime**, keeps tasks in a red-black tree on each CPU, and always runs the leftmost one, which has the smallest `vruntime`. **EEVDF** first decides which tasks are *eligible*, meaning they have received no more than their fair share, then picks the eligible task with the **earliest virtual deadline**, which depends on the requested slice length and the weight. The result is lower wake-up latency for latency-sensitive threads, without brittle heuristics.
</details>

<details>
<summary>6. Why does Linux use per-CPU run queues and scheduling domains, and why is cross-NUMA task migration costly?</summary>

Per-CPU run queues avoid contention on a global scheduler lock and keep a task on the CPU where its L1 and L2 caches are warm. **Scheduling domains** mirror the hardware: SMT siblings, then a shared L3, then the socket, then the NUMA nodes. Load balancing prefers cheap local migrations and strongly resists moving a thread across sockets, because the thread loses its cache state and its local DRAM access.
</details>

<details>
<summary>7. What is scheduler (run-queue) latency, and which four tools measure it?</summary>

It is the time a runnable (`R`) task waits in a run queue before it gets onto a CPU. Four tools measure it: `/proc/pressure/cpu` (the PSI `some` value), the `%wait` column from `pidstat -u 1`, `runqlat` and `runqlen` from BCC or bpftrace, and `perf sched record` followed by `perf sched latency`.
</details>

<details>
<summary>8. What does the Linux load average (`uptime`) actually count, and what does `%steal` in `mpstat` mean?</summary>

Linux counts running and runnable tasks, and also tasks in uninterruptible sleep (`D` state), which wait on disk, NFS or lock I/O. `%steal` in `mpstat -P ALL 1` is the percentage of time a virtual CPU had runnable work, but the hypervisor ran another guest or a host task instead.
</details>

<details>
<summary>9. How do hardware interrupts and `softirqs` steal cycles from GPU data loaders, and how do you isolate them?</summary>

NIC and NVMe interrupts run on the core their IRQ is routed to and trigger `NET_RX` and `BLOCK` softirqs. Both preempt the user-space threads on that core, which shows up as `%irq` and `%soft` in `mpstat -P ALL 1` and in `/proc/interrupts`. To isolate the workload cores, set `/proc/irq/N/smp_affinity_list` or the boot parameter `irqaffinity=0-1`, and set `IRQBALANCE_BANNED_CPUS` so `irqbalance` does not move IRQs back onto the GPU-feeding cores.
</details>

<details>
<summary>10. Compare boot-time and runtime CPU isolation mechanisms (`isolcpus`, `nohz_full`, `rcu_nocbs`, and `cpuset` partitions).</summary>

`isolcpus=2-15` removes cores from general scheduler load balancing. `nohz_full=2-15` turns off the periodic timer tick when a single task runs on an isolated core. `rcu_nocbs=2-15` moves kernel RCU callback processing to the housekeeping cores. In cgroup v2, setting `cpuset.cpus.partition` to `isolated` creates an exclusive, isolated CPU partition at runtime, with no reboot.
</details>

<details>
<summary>11. How do CPU frequency governors (`performance` vs `powersave`) and deep C-states affect GPU cluster workloads?</summary>

Governors, set with `cpupower frequency-set -g performance`, control the P-state clock scaling. Deep idle **C-states** power down a core's logic and add wake-up latency of tens of microseconds when a thread, or an RDMA or GPU completion, wakes the core. GPU nodes therefore run the `performance` governor and cap deep C-states (`processor.max_cstate=1` or `intel_idle.max_cstate=1`) to remove wake-up jitter. Verify actual clocks and any throttling with `sudo turbostat`.
</details>

<details>
<summary>12. What is the structural difference between `cgroups v1` and `cgroups v2`, and how do you check which version a host is running?</summary>

`cgroups v1` mounts a separate hierarchy for each controller (`/sys/fs/cgroup/cpu`, `/memory`, `/blkio`), and a process can sit in a different path for each. `cgroups v2` mounts a single unified hierarchy at `/sys/fs/cgroup`, and every process belongs to exactly one cgroup. Run `stat -fc %T /sys/fs/cgroup/`, which prints `cgroup2fs` on v2. On v2, `/proc/self/cgroup` shows a single `0::/path` line.
</details>

<details>
<summary>13. State the `cgroup v2` "no internal processes" rule and how controllers are enabled down the tree.</summary>

A non-root cgroup that enables controllers for its children, by writing `+cpu +memory` to its `cgroup.subtree_control`, cannot hold processes itself. Processes live only in **leaf** cgroups, and interior nodes only distribute budgets. If the group still lists PIDs in `cgroup.procs`, enabling `subtree_control` fails with `EBUSY` (`Device or resource busy`).
</details>

<details>
<summary>14. Contrast `cpu.weight` and `cpu.max` in `cgroup v2`.</summary>

`cpu.weight` (`1` to `10000`, default `100`) matches the Kubernetes `requests.cpu`. It is a work-conserving relative share that divides CPU among competing siblings under contention, and a group can still use `100%` of the idle CPUs when its siblings are quiet. `cpu.max` (`$MAX $PERIOD`, default `max 100000`) matches `limits.cpu`. It is a hard CFS bandwidth ceiling that throttles the group once the quota is spent, even if every other CPU on the machine is idle. Think of `cpu.weight` as a share and `cpu.max` as a fence.
</details>

<details>
<summary>15. Explain quantitatively why a container with `cpu.max = "200000 100000"` (`2` CPUs) and `16` threads experiences `87.5 ms` pauses at low average CPU usage.</summary>

The quota grants `200 ms` of total CPU time per `100 ms` period. When `16` threads wake up together, they burn `16 * 12.5 ms = 200 ms` of quota in just **`12.5 ms`** of wall-clock time. The kernel then throttles all `16` threads for the remaining **`87.5 ms`** of the period. The `nr_throttled` and `throttled_usec` counters in `cpu.stat` climb quickly.
</details>

<details>
<summary>16. Why do thread pools inside containers often oversubscribe CPUs, and how do you fix it in Python, OpenMP/PyTorch, Go, and Java?</summary>

Inside a container, `/proc/cpuinfo`, `nproc` and `os.cpu_count()` still report the **host's** logical CPU count, such as `128`, not the container's `cpu.max` quota, such as `4`. Runtimes then start `128` threads that throttle each other. Check `len(os.sched_getaffinity(0))` and `/sys/fs/cgroup/cpu.max`, then set `OMP_NUM_THREADS`, `MKL_NUM_THREADS` or `torch.set_num_threads()`. In Go, use `GOMAXPROCS` through `automaxprocs`. In Java, use the container-aware `-XX:ActiveProcessorCount` flag.
</details>

<details>
<summary>17. How does `cpuset` (`cpuset.cpus` and `cpuset.mems`) differ from `cpu.max`, and what is `cpuset.cpus.partition=isolated`?</summary>

`cpuset.cpus` and `cpuset.mems` bind a cgroup to specific physical CPU cores and NUMA memory nodes, with no quota time-slicing and no throttling. In `cgroup v2`, `cpuset.cpus.partition=isolated` turns those cores into an exclusive partition, removed from the parent's scheduler load balancing.
</details>

<details>
<summary>18. How are GPUs and `/dev/nvidia*` device nodes controlled under `cgroup v1` versus `cgroup v2`?</summary>

The kernel has no `gpu` cgroup controller for GPU compute or memory slices. Container runtimes and Slurm (with `ConstrainDevices=yes`) limit which `/dev/nvidia*` device nodes a cgroup may open. In `cgroup v1` this uses the `devices.allow` and `devices.deny` files. In `cgroup v2` it uses eBPF `BPF_PROG_TYPE_CGROUP_DEVICE` programs attached to the cgroup.
</details>

<details>
<summary>19. How does Kubernetes map Pod `requests` and `limits` to QoS classes (`Guaranteed`, `Burstable`, `BestEffort`) and `kubepods.slice`?</summary>

A pod is **`Guaranteed`** when every container sets `requests` equal to `limits` for CPU and memory. It sits under `kubepods-pod<uid>.slice`, with `oom_score_adj` `-997`. A pod is **`Burstable`** when at least one request or limit is set without full equality, and sits under `kubepods-burstable.slice`. A pod is **`BestEffort`** when none is set. It sits under `kubepods-besteffort.slice`, with `oom_score_adj` `1000`. With `--cpu-manager-policy=static` and the Topology Manager, `Guaranteed` pods that request integer CPUs get exclusive, NUMA-aligned `cpuset` cores.
</details>

<details>
<summary>20. Why must `kubelet` and `containerd` use the same cgroup driver (`systemd`), and what happens after `systemctl daemon-reload` if GPU CDI/device rules are misconfigured?</summary>

Under the single-writer rule, `systemd` owns `/sys/fs/cgroup`. If the `kubelet` uses `cgroupfs` while `containerd` uses `systemd` (`SystemdCgroup = true`), two managers write conflicting cgroup trees. Also, a `systemctl daemon-reload` can re-evaluate unit device policies and strip the `/dev/nvidia*` eBPF permissions from running containers. The exception is a setup where the NVIDIA Container Toolkit is properly integrated with `containerd`, using `--cdi.enabled` and the `systemd` cgroup driver.
</details>

### Console troubleshooting practice

In simple words, each practice case gives you a symptom, the checks in order, and a fix. Work through the checks before you touch anything. Use the method from this chapter: state the symptom, look wide, find the resource that is short, get evidence, fix the smallest thing, then check that the symptom is gone.

These four cases cover memory and CPU on a GPU or inference node. Read each output, and decide what the next command should be.

#### Case 1: container OOM-killed with exit code 137

Situation: an inference pod has restarted three times in ten minutes. Users see short 502 errors during each restart. The node still has more than 300 GiB of free RAM when you check it.

What you check first:

1. `kubectl describe pod llm-server-7d9c8-x2k4q -n inference`, and read the `Last State` block.
2. `kubectl get pod llm-server-7d9c8-x2k4q -n inference`, to see the `RESTARTS` count.
3. `kubectl top pod llm-server-7d9c8-x2k4q -n inference --containers`, to see the memory in use now.
4. On the node, `dmesg -T | grep -E 'oom-kill|Killed process' | tail -4`, to see the kernel's reason.
5. The pod's `memory.events` file, to see whether the `oom_kill` counter matches the restarts.

What the output tells you: `Reason: OOMKilled` with `Exit Code: 137` means the kernel sent `SIGKILL`. A `constraint=CONSTRAINT_MEMCG` line with an `oom_memcg` path means the pod's own limit caused the kill, even though the host has free RAM. So this is not a node problem. The question is whether the limit is too low, or whether the process is leaking. Check the `anon` value in `memory.stat` over time, or the `kubectl top` history. If `anon` climbs with every request and never levels off, that is a leak. If it levels off just under the limit, the limit is too low for the real load.

The fix: for a leak, fix the code and restart the pod on a schedule until then. For a limit that is too low, raise `limits.memory` to the measured peak plus a margin, and set `requests.memory` equal to it so that the pod gets Guaranteed QoS. Then check that `oom_kill` stops rising and that `kubectl top` stays below the new limit.

#### Case 2: host out of memory with swap thrash

Situation: SSH to a GPU node takes 20 seconds to answer. The training log has stopped moving. The node image enables a 32 GiB swap file by default, and nobody changed it.

What you check first:

1. `free -h`, to see how much RAM and swap are in use.
2. `vmstat 1 5`, to read the `si`, `so`, `b` and `wa` columns.
3. `cat /proc/pressure/memory`, to see whether tasks are waiting for memory.
4. `ps -eo pid,user,rss,comm --sort=-rss | head -5`, to find the largest process.
5. `dmesg -T | grep -i "killed process" | tail -3`, to see whether the kernel already killed something.

What the output tells you: `si` and `so` both stay busy, swap is nearly full, and `wa` is high. That is thrashing, and the node is spending its time on the disk. The PSI `full` value is high, so every task is stalled.

```text
              total        used        free      shared  buff/cache   available
Mem:           503Gi       497Gi       1.2Gi       2.0Gi        4.1Gi       1.9Gi
Swap:           32Gi        31Gi       1.0Gi
[Thu Dec 10 03:12:55 2026] oom-kill:constraint=CONSTRAINT_NONE,nodemask=(null),cpuset=/,mems_allowed=0-1,global_oom,task_memcg=/system.slice/containerd.service,task=python,pid=20411,uid=1000
[Thu Dec 10 03:12:55 2026] Out of memory: Killed process 20411 (python) total-vm:231882104kB, anon-rss:201113664kB, file-rss:0kB, shmem-rss:0kB, UID:1000 pgtables:412201kB oom_score_adj:0
```

`constraint=CONSTRAINT_NONE` means the whole machine ran out, not one cgroup. The killed process is an embedding loader that held 192 GiB, which is the process to fix. `oom_score_adj:0` means nothing protected `sshd` or `kubelet`, so the kernel could have picked them.

The fix: first stop the biggest consumer, or reduce its memory, so that the node has room again. Run `swapoff -a` only after `free` shows more free RAM than the swap in use, because `swapoff` pulls the pages back. Then remove the swap line from `/etc/fstab`, set `vm.swappiness` low through a sysctl file, and confirm with `swapon --show` that nothing is active. Make sure kubelet reserves memory for the system (`systemReserved` and `kubeReserved`), so that pods are evicted before the host runs out. Set `OOMScoreAdjust=-900` for `sshd` and `kubelet`, so the kernel never picks them.

#### Case 3: CPU throttling makes a service slow while CPU use looks low

Situation: the p99 latency of an inference API is 900 ms, while the median is 40 ms. The pod shows about 1.4 CPUs in use against a 4-CPU limit. The GPUs are at 35% use, and nobody has changed the code.

What you check first:

1. `kubectl top pod llm-server-7d9c8-x2k4q -n inference --containers`, to compare use with the limit.
2. `cat` of `cpu.max` and `cpu.stat` in the container's cgroup directory on the node.
3. The Prometheus ratio of `container_cpu_cfs_throttled_periods_total` to `container_cpu_cfs_periods_total`.
4. `python3 -c "import os; print(os.cpu_count(), len(os.sched_getaffinity(0)))"` inside the container, and the thread variables such as `OMP_NUM_THREADS`.

What the output tells you: the `cpu.stat` shows `nr_throttled` at about two-thirds of `nr_periods`. The pod hits its quota early in most periods, then waits for the next one, and the average use stays low. The serving process starts far more threads than the quota allows, so the quota is spent within a few milliseconds of each period.

```text
nr_periods 48210
nr_throttled 31902
throttled_usec 1184000000
400000 100000
OMP_NUM_THREADS=64
```

The fix: set `OMP_NUM_THREADS` and the framework thread count to 4, which fits the limit. Raise the CPU limit to 6 for this pod, or remove it if the cluster policy allows, because this service is latency-critical. Give the pod integer CPUs and a Guaranteed QoS class with the static CPU Manager policy. After the change, check that the throttle ratio is near zero and that the p99 latency falls. A change that only lowers the median is not the fix.

#### Case 4: one noisy neighbour hogging cores

Situation: a batch embedding job runs on the same node as an inference pod. Tokens per second from the inference pod have dropped by half. Nothing has restarted, and no memory alarm has fired.

What you check first:

1. `mpstat -P ALL 1`, to see which CPUs are busy.
2. `ps -eo pid,psr,pcpu,comm --sort=-pcpu | head -12`, to see which threads run on which CPU.
3. `cat /sys/fs/cgroup/kubepods.slice/kubepods-pod3c81a7.slice/cpu.pressure`, for the inference pod's PSI.
4. `crictl stats`, to compare CPU use per container on the node.
5. `cat` of `cpuset.cpus.effective` for both pods, to see whether either one has exclusive cores.

What the output tells you: the batch workers run at close to 800% on CPUs 8 to 15, and the inference threads also show `psr` values in that range. The inference pod's `cpu.pressure` shows `some avg10=35`, so its threads wait in the run queue. Both `cpuset.cpus.effective` files show `0-31`, which means neither pod has exclusive cores. The batch job is not limited, so it competes with the inference pod for the same cores.

```text
  PID PSR  %CPU COMM
41102   9 790.3 python
41117  12 788.9 python
40988  10  96.4 vllm-worker
CONTAINER           CPU %     MEM USAGE
batch-embed         790.12    38.2GiB
llm-server          41.80     15.9GiB
```

The fix: move the batch job to another node, or cap it with a CPU limit so that it cannot take the whole node. For the inference service, switch to Guaranteed QoS with integer CPUs and the static CPU Manager policy, so that it owns its cores. Check that its `cpuset.cpus.effective` now lists only its own CPUs, and that the `cpu.pressure` value falls back toward zero.

