---
id: "tr-neb-03"
title: "CPU, memory, disk and network debugging"
sidebar_label: "3. CPU, memory, disk, network"
sidebar_position: 3
description: "Interview practice for CPU, memory, disk and network triage: load and pressure, throttling, memory and OOM, sockets, conntrack, DNS and retransmits, with five console practice cases."
---

# CPU, memory, disk and network debugging

This chapter is the interview-practice version of two topics for the Nebius console round. Part 1 covers the CPU, memory, disk and the scheduler, and how to find which resource is short. Part 2 covers network debugging, from the socket on one host to the switch that carries the packets. The Linux and networking volumes teach each command in depth. Use it to practise the reasoning out loud. It also adds basics for each part, a table of common failures for each part, and five console practice cases at the end.

The outputs here ran in a throwaway `ubuntu:24.04` container on a Linux kernel with two CPUs, cgroup v2 and no swap. A container shares the kernel of its host and hides parts of it, so some outputs differ from a real server.

## Part 1. CPU, memory, disk and the scheduler

### Basics before you start

In simple words, this part is about four parts of a Linux machine: the CPU, the memory, the disk and the scheduler. The kernel is the core program that manages all four for every other program. The scheduler is the part of the kernel that decides which thread runs next, and on which CPU. A process is a running program. A thread is one line of work inside a process. A process can hold many threads.

Every resource answers the same three questions. How busy is it? How long do things wait for it? Is it failing? If you keep these three questions in mind, you can read almost any Linux graph.

Some terms come up again and again in this part.

- **CPU.** The processor that runs threads.
- **Run queue.** The line of threads that are ready to run and wait for a CPU turn.
- **Load average.** Three numbers that show recent demand, averaged over 1, 5 and 15 minutes.
- **State D.** A thread that waits in the kernel for something it cannot be interrupted from, usually a disk read. Tools show it as `D`.
- **Memory and page cache.** Memory is RAM, the fast working memory. The page cache is spare RAM that the kernel uses to keep recently read file data.
- **Swap.** Disk space the kernel uses as overflow when RAM runs low. Disks are far slower than RAM.
- cgroup. A kernel group of processes that shares resource limits. Containers use cgroups for their CPU and memory limits.
- **OOM killer.** The kernel tool that ends a process when memory runs out. OOM stands for out of memory.
- **Throttling.** A container that is stopped because it used up its own CPU quota.
- **Steal.** CPU time that the hypervisor takes from a virtual machine.
- **I/O.** Input and output, such as reads and writes to a disk.
- **Await.** The average time one disk request takes, in milliseconds, including the wait in the queue.
- **PSI.** Pressure stall information. It is a kernel file that shows how long tasks waited for the CPU, memory or I/O.

A tiny example: a dashboard shows a load average of 30 and CPUs that are mostly idle. The load average alone does not prove that the CPU is busy. You ask which resource is short, then you prove it with one number from that resource.

### The core ideas

Every resource has three questions: how busy is it, how long do things wait for it, and is it failing. The three questions are the same whether you are looking at a CPU, a memory bank or a disk. The two items below are the ones interviewers ask about most: CPU throttling inside a container, and reading an OOM kill.

Picture a map that you can walk down under pressure. Start at the symptom, read the pressure numbers for the three resources, and follow the branch that is high. Only at the bottom do you reach for a profiler, because a profiler is the most expensive tool on the list and it answers the question "which code" only after you know "which resource".

#### 1. CPU throttling from cgroup limits in containers

A model-serving pod has a CPU limit of 2. The node dashboard shows 40 percent CPU. Latency is bad anyway. This is the most common modern version of a CPU saturation question, and it is the one interviewers love, because the physical CPU is not the thing that is full. The limit is the thing that is full. The container is being stopped by its own allowance while the machine sits half idle.

Kubernetes turns a CPU request into cgroup CPU shares and a CPU limit into a CFS quota. CFS is the Completely Fair Scheduler, the default Linux scheduler for ordinary threads. Production Kubernetes explains both. Shares are relative and only matter when the CPU is contended. The quota is an absolute cap per period. By default the period is 100 ms. A limit of 0.5 CPUs gives 50 ms of CPU time in each 100 ms. Once the quota is spent, every thread of the container waits until the next period starts.

Picture a metered tap that is open for part of every window and shut for the rest of it. Nothing about the water pressure in the pipe has changed. The tap itself is what stops the flow, and that is exactly how a quota behaves.

The trap is threads. The book gives the example: a limit of 1 CPU and 5 busy threads. The 100 ms quota is gone after 20 ms, and the container is throttled for the remaining 80 ms. The container averages one CPU, so every monitoring graph looks calm, yet requests stall in 80 ms blocks. That is exactly what a p99 graph shows, because the slowest one percent of requests are the ones that land in a stalled block.

You prove throttling with counters, not with feelings. In cgroup v2 the file `cpu.stat` has `nr_periods`, `nr_throttled` and `throttled_usec`. In cgroup v1 the same idea is `nr_throttled` and `throttled_time` in nanoseconds. Systems Performance shows a v1 example of 74 throttled periods out of 507 and 3.8 seconds throttled. The helper `c05_cpu_throttle.py` turns two samples into a ratio. On that book sample it printed `THROTTLED in 15% of periods`. It was also run on a live container in the test setup. The file `cpu.max` shows the limit itself as quota and period, and `max 100000` means no limit.

A worked read of `cpu.stat` makes the counters concrete. Take two samples a few seconds apart, and subtract the first from the second. If `nr_periods` grew and `nr_throttled` did not, the container ran in every period and was never stopped. If both grew, the quota was spent in some periods. If `throttled_usec` keeps rising in step with `nr_throttled`, the stall is real, and the ratio of the two growths tells you how often the container was stopped. Only the difference between samples matters, because the counters only ever go up.

Systems Performance also gives a flow chart for container CPU throttling that uses five statistics, including non-voluntary context switches in `/proc/PID/status` and whether the host has idle CPU. A growing throttled time is the straightforward test for bandwidth limits. Shares have no counter, which is why they are harder to diagnose.

For monitoring, cAdvisor documents `container_cpu_cfs_periods_total` and `container_cpu_cfs_throttled_periods_total`. The ratio of the second to the first is the throttle ratio. Alert on it for latency-sensitive pods, not on CPU usage, because a pod can be throttled hard and still show modest usage.

The fix is a trade-off with two sides. Setting limits equal to requests removes variability, which matters for benchmarks and latency-sensitive services. Otherwise an upper bound is not needed, because shares already divide a contended CPU fairly, and idle cycles are not wasted. There is also a kernel bug that throttled containers unnecessarily, fixed in Linux 5.4 and backported to 4.14.154, 4.19.84 and 5.3.9. Check the kernel version before you blame the application.

The first thing to decide: for a slow container, read `cpu.stat` before you read CPU usage graphs.

#### 2. The OOM killer and how to read its log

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

The helper `c05_oom_parse.py` automates the reading. On a log built from the kernel format strings, with invented numbers, it printed `python (pid 2301) killed for container/cgroup limit; anon-rss 100 MiB, file-rss 2 MiB`. That one is a fixture. A real log from kernel 6.18 in the test setup has whose task table has three extra columns, `rss_anon`, `rss_file` and `rss_shmem`, that the 6.6 layout lacks. The parser mis-read that table until it was fixed, so a line layout in a book or a kernel source tree can differ from your kernel.

In Kubernetes the same event appears as `OOMKilled` in `kubectl describe pod`, under Last State. Kubernetes documentation says memory limits are enforced reactively by the kernel, so a container that over-allocates may not be killed at the instant it crosses the limit. The kubelet can also evict pods under node pressure, first BestEffort, then Burstable pods above their requests. Eviction by the kubelet and a kill by the kernel are different events with different evidence, so do not use the same fix for both.

The first thing to decide: read the constraint line first, because it separates a node problem from a limit problem.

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

![Network debugging: from socket to switch](/img/tr/neb-03/01-network-ladder.jpg)

*Figure 8.3.1. The network debugging ladder from the listening socket out to the switch.*

### Basics before you start

In simple words, a network request is a set of packets that travel from one program to another. A packet is one small piece of data with a header that says where it goes. A socket is the program's handle for one end of a network connection. A port is a number that tells the host which program should get the packet. An IP address names the host.

Some terms come up again and again in this part.

- **TCP.** The transport protocol that gives a reliable stream of bytes. It needs a handshake before data moves.
- **SYN and SYN-ACK.** The first two packets of the TCP handshake. A SYN asks to open a connection. A SYN-ACK answers yes.
- **LISTEN.** The state of a server socket that waits for new connections.
- **Listen queue.** The line of connections waiting for the program to accept them. A full queue means new connections are dropped or delayed.
- **TIME_WAIT.** A state that a closed connection holds for a short time so that late packets are not mixed up with a new connection.
- **CLOSE-WAIT.** A state that means the other side closed, but your program has not closed its side yet.
- **Ephemeral port.** A temporary source port the kernel picks for an outgoing connection.
- conntrack. The kernel table that remembers each tracked flow. NAT and Service load balancing depend on it.
- **DNS and resolver.** DNS turns a name into an address. The resolver is the client part that asks.
- **MTU.** Maximum transmission unit, the largest packet a link will carry. Ethernet is usually 1,500 bytes.
- **Tunnel or overlay.** A way to wrap one packet inside another, such as VXLAN. The wrapper takes up room.
- **TLS.** The encryption layer that runs on top of TCP. It has its own handshake and certificates.
- **Keepalive and heartbeat.** Small messages that keep an idle connection marked as in use.
- **Middlebox.** Any device between the two ends that keeps its own table of connections, such as a load balancer, a NAT gateway or a firewall.

A tiny example: a client says a call "failed". Ask which error it saw. A refused connection, a timeout and a reset point to three different places to look.

### The core ideas

#### 1. Refused, timed out, reset: three different stories

An engineer says "the network is down", and the room goes quiet. The first useful thing you can do is ask which error the client saw. Each error points to a different place, so the words are evidence. The question costs nothing, and it narrows the search before you type a single command.

From the client's side the three errors look very different, even though each one ends the call. A refusal returns at once, so the caller sees the failure in milliseconds. A timeout keeps the caller waiting, and the wait itself is the clue, because it matches a retry schedule. A reset often arrives in the middle of a conversation, after some data has already flowed. Asking the client how long it waited, and whether any bytes came back first, often tells you which of the three you are dealing with before you have logged into anything.

Connection refused means a host answered the first packet and said no. The kernel at the other end sent a reset because nothing listens on that port. So the path works, the host is up, and the service is not there. A closed local port shows it. In the lab for this chapter, a Python connect to port 1 on 127.0.0.1 gave `ConnectionRefusedError: [Errno 61] Connection refused`, and the OpenSSL client printed `connect:errno=61`. In an Ubuntu 24.04 container on Linux the same OpenSSL client printed `connect:errno=111`. The error number differs between operating systems, so read the name, not the number.

Connection timed out means nobody answered. A packet was dropped on the way, or a firewall silently discards it, or the host is gone, or its queue is full. The client keeps retrying the SYN until it gives up. A SYN is the first packet of the TCP handshake, the one that asks to open a connection. The Linux man page for tcp says the default for the syn retries setting is 6, which is about 127 seconds of trying. A hung connect that ends after two minutes is this case, and the client's long wait is the retry schedule, not a slow server.

Connection reset during an established session means the other side, or something in the middle, destroyed the connection state and answered your next packet with a reset. The classic cause is a device that forgot the connection, such as a balancer that closed an idle flow. The session looked fine until the moment someone wrote to it.

The listen man page adds a twist that matters here. When the queue of pending connections is full, "the client may receive an error with an indication of ECONNREFUSED". Or the request "may be ignored so that a later reattempt at connection succeeds". So a full queue can look like either a refusal or a timeout, depending on the kernel and its settings. That is why the exact words matter, and why you should check the queue before you conclude that the service is missing.

When someone reports an error, ask for the exact words. Refused points to the service, timeout points to the path or the queue, reset points to state in a middlebox. A middlebox is any device between the two ends that keeps its own table of connections, such as a load balancer, a NAT gateway or a firewall.

#### 2. Reading ss: states and the two numbers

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
| TIME-WAIT | A closed session is kept briefly | Many short connections (many ports held briefly) |

CLOSE-WAIT deserves emphasis because interviewers like it. The kernel has done its part. The remote side sent its close, and the kernel is waiting for your program to call close. A pile of CLOSE-WAIT sockets is nearly always a leak in the application, such as a forgotten response body. The fault sits with your code, and the kernel is simply holding the socket open for the program that has forgotten it.

For a LISTEN socket the two queue columns change meaning. On Linux, Recv-Q is the number of connections waiting to be accepted and Send-Q is the limit. The ss manual page does not define these columns, but the kernel source does. The kernel file `net/ipv4/tcp_diag.c`, which answers ss, fills the two numbers for a listening socket from `sk_ack_backlog`, the current queue length, and `sk_max_ack_backlog`, the limit. A live run confirms it: a listener created with backlog 5 and never accepted showed `LISTEN 6 5` once it was full. The queue holds one more than the limit, so a full listener reads Recv-Q one above Send-Q. The helper parser flags a listener whose Recv-Q has reached its Send-Q, which catches both the at-limit and the over-limit row.

For one connection, `ss -tiepm` gives a deep view. A typical output shows the process and file descriptor, the retransmission timeout, the round-trip time, the maximum segment size, the congestion window, and flags such as `app_limited`, `rwnd_limited` and `sndbuf_limited`. You use those flags to learn which side is the bottleneck. `app_limited` means the application is not handing data over fast enough, `rwnd_limited` means the receiver's window is the limit, and `sndbuf_limited` means the sender's buffer is full. You will use them again when a stream slows down.

Start every network incident with ss, then say which states dominate and what that means. A large count of one state is the clue, and the table above tells you which story that state supports.

#### 3. Conntrack: the table that fills quietly

Another story. Pods on one node begin to lose new connections at random, while existing connections are fine. CPU is low and every service is healthy. Suspect the connection tracking table, because a full table fails quietly and leaves every existing flow untouched.

The Networking and Kubernetes book explains it in the Linux Networking chapter. Conntrack is part of Netfilter, the kernel's packet filtering framework. It tracks flows by a tuple of source address, source port, destination address, destination port and protocol, and it stores them in a hash table. A hash table is a lookup structure that finds an entry by computing a key, so each packet can be matched quickly. NAT depends on it, because the kernel has to remember which original address each reply belongs to. The book connects this to Kubernetes directly. Kube-proxy builds Service load balancing with iptables, and without connection tracking every packet would need to be mapped to the same backend, which cannot be done when the backend list changes.

The danger is that conntrack runs out of space for connection tracking, and new connections cannot be made. The maximum is read from /proc/sys/net/nf_conntrack_max and the hash table size from /sys/module/nf_conntrack/parameters/hashsize. The kernel documentation says nf_conntrack_count is the current number of allocated entries, and that the bucket count defaults to total memory divided by 16384, with a floor of 1024 and a ceiling of 262144. The same page lists the default established-state timeout as 432000 seconds, which is five days. So an idle but tracked flow can occupy a slot for a very long time unless something shortens it.

Picture a guest list with a hard cap. People already inside can keep talking and leave when they like, but the door stays shut for newcomers once the cap is reached. Nobody is hurt, the party looks fine, and yet every new guest is turned away. That is the failure a full conntrack table produces, and it is why the symptom is "new fail, old work".

You check it with two numbers and one division: `nf_conntrack_count` divided by `nf_conntrack_max`. Above about 80 percent is hot.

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

The last number is 432,000 seconds, which is the five days the kernel documentation gives for the established timeout. The table could not be filled in the test container, which may not write that sysctl, and Docker refused to set it at start. So the full-table message came from the checker run on real values at 0.0 percent, and the full case stays a test with sample input.

Before you change anything, watch the count move. Take a reading, wait a little, and take another. If the count climbs toward the maximum and stays there, flows are arriving faster than they leave, and the table will fill. If the count rises and then falls back, the table is handling a burst, and the fix may be to wait for the burst to pass. The trend tells you which of the two problems you have, and it costs nothing to collect.

The fix has layers. Raise the maximum if memory allows. Reduce the number of short-lived flows through connection reuse. Look for a client that opens connections in a loop. And in Kubernetes, remember that every pod-to-Service flow passes through here on the node, so a busy node pays for every Service call its pods make.

For any "new connections fail, old ones work" symptom, compare conntrack count to max before you touch anything else.

#### 4. DNS failures and ndots in Kubernetes

An engineer reports that a pod's calls to an external API are slow, and sometimes fail, but pinging the IP is fast. That points to name resolution. The fix often hides in one line of a file, and the file is the one the pod reads before it asks anyone for an address.

How Linux Works describes the resolver. The C library follows rules in nsswitch.conf, often checks the hosts file first, then asks the name server found in resolv.conf. The search line defines rules for incomplete names. A name server cache such as systemd-resolved may sit in front. Each step is a place where time can go, and the slow step may not be the one you expect.

Kubernetes sets the pod's resolv.conf for you. The Kubernetes documentation on DNS for Services and Pods shows an example with the nameserver as the cluster DNS Service, a search line with the pod's namespace domain, the svc domain and the cluster domain, and `options ndots:5`. The docs note that a query for just a short name may be expanded using those search domains.

The ndots value is the number of dots below which a name is first tried with the search list. With ndots 5, a name like api.example.com has two dots, so the resolver tries it with each search suffix before it tries it as written. Each candidate costs an A query and an AAAA query.

Take api.example.com from the namespace ml. The resolver tries `api.example.com.ml.svc.cluster.local`, then `api.example.com.svc.cluster.local`, then `api.example.com.cluster.local`, and only then the real name. That is four candidates, or eight queries, for one useful answer. The cluster DNS topic in the Kubernetes material goes further into the problem and the fixes: a trailing dot on the name, a lower ndots through dnsConfig, and NodeLocal DNSCache.

The Networking and Kubernetes book adds that CoreDNS has an Autopath feature that does the search work on the server side, at the cost of more CoreDNS memory. It also lists the limits: at most three name server addresses and at most six search domains in a pod.

The trailing dot works because it tells the resolver the name is already complete. A name that ends in a dot is absolute, so the search list is skipped and only one query is sent per record type. That is why the fix is a one-character change in the configuration rather than a new component. The cost is that the name must be written with the dot, so a config that is shared with other tools needs a check.

A quick way to see the search cost without writing code is to time two lookups from the pod. Look up the short name, then the same name with a trailing dot. If the second is much faster, the search list is doing the work. The difference is the cost you are paying on every call, and it adds up across a busy service.

Debug in this order. First read resolv.conf inside the pod. Then look up a name with the short and the full form. Then check whether CoreDNS pods are running and whether queries are slow or failing. The Kubernetes debug guide itself uses this ladder: `nslookup hostnames`, then `nslookup hostnames.default`, then the full `hostnames.default.svc.cluster.local`, and the first one that fails shows where to look.

When names are slow, count the lookups a single call causes before you blame CoreDNS capacity. Often the server is fine, and the client is asking eight questions where one would do.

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

Each case uses the commands from this chapter. Commands that were not run in the source material are marked `(not verified here)`. Check their flags on your own system before you run them.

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
