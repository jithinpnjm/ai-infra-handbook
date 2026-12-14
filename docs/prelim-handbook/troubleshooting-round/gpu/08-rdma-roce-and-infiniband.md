---
id: "tr-gpu-08"
title: "RDMA fundamentals: verbs, queue pairs and memory registration"
sidebar_label: "8. RDMA fundamentals"
sidebar_position: 8
description: "How RDMA moves data between GPU nodes with little CPU work: the Verbs objects, memory registration and keys, work requests, the Queue Pair state machine and completion handling. Ends with six console troubleshooting cases."
---

# RDMA fundamentals: verbs, queue pairs and memory registration

In a multi-node GPU job, the GPUs in one server must trade data with GPUs in other servers. For training and inference at scale, that traffic usually moves over RDMA. RDMA stands for Remote Direct Memory Access. It lets one machine write into the memory of another machine with very little CPU work.

This chapter covers the software side of RDMA. It starts with why the normal network path is slow for AI traffic. Then it covers the Verbs objects a program creates, how memory is registered with the card, the work requests that move data, and the Queue Pair states that must be ready before any transfer. It ends with console cases for a port that is down, a memory limit that is too low, a wrong GID index, a slow node pair and a Queue Pair stuck in error.

The study order is simple. First learn why RDMA exists. Then learn how the software sets it up. Then learn how a transfer runs and how it fails. Last, work through the console checks.

## 6.23 RDMA fundamentals: verbs, queue pairs and memory registration

![RDMA: verbs, queue pairs and memory registration](/img/tr/gpu-08/10-rdma-verbs.jpg)

*Figure 6.23.1. TCP kernel path versus RDMA, the verbs objects, QP states and operations.*

### Basics before you start

In simple words, RDMA lets one computer place data straight into another computer's memory. The normal network path asks the operating system to handle every packet. RDMA skips most of that work. The network card does the work in hardware.

Some terms come up often in this part.

- RDMA (Remote Direct Memory Access). A way to move data between two machines' memory with almost no CPU work on either side.
- Kernel. The core of the Linux operating system. It runs the hardware and the system calls.
- System call. A request from a program to the kernel, such as "send this data." Each one costs time.
- HCA (Host Channel Adapter). The InfiniBand name for an RDMA network card.
- NIC (Network Interface Card). A network card. In RDMA work, it is usually an HCA or a ConnectX card from NVIDIA.
- DMA (Direct Memory Access). The card reads or writes memory directly, without the CPU copying each byte.
- Verbs. The standard set of C functions that a program calls to use RDMA. The library is called `libibverbs`.
- Queue Pair (QP). A pair of queues, one for sending and one for receiving, that form one RDMA connection endpoint.
- Completion Queue (CQ). A queue where the card reports that a request finished.
- Memory Region (MR). A block of memory that you have registered with the card so the card can use it.
- MTT (Memory Translation Table). A table on the card that maps the addresses of a registered buffer to real memory pages.
- MTU (Maximum Transmission Unit). The largest packet a link can carry in one piece.

A small example helps. A program wants to send one tensor to another GPU node. A tensor is a block of numbers, such as a set of gradients. With RDMA, the program writes a short request into a queue and rings a doorbell. The doorbell is a register that tells the card new work is waiting. The card reads the data from memory and sends it. The other card writes the data into a registered buffer on the far side. Neither CPU copies the payload.

The rule for this part is simple. Before you blame the network, read the detailed error from the completion queue. The job often shows a vague timeout, but the card already knows the real reason.

### 1. Why TCP/IP stalls AI collectives and how RDMA bypasses the kernel

When a distributed training job syncs gradients across nodes, network speed decides how long the GPUs wait. The total time from the job start to the job end is called Job Completion Time (JCT). Collective operations wait until every worker finishes a step. One slow transfer therefore holds up the whole cluster.

#### 1.1 The 7-step TCP/IP kernel penalty vs RDMA kernel bypass

Standard TCP/IP adds latency, jitter and CPU load on 100 Gbps to 800 Gbps AI fabrics. The host CPU and the kernel handle every packet. Picture one tensor sent over a normal Linux TCP socket. Seven steps happen across the sender and the receiver.

The sender does most of the work. First, the application prepares the bytes in its own memory. Second, it calls a send system call into the kernel. Third, the CPU stops user code and switches into kernel mode. A privilege ring is the CPU's split between user code and kernel code, and crossing it costs time. Fourth, the CPU copies the bytes from the user buffer into kernel socket buffers. Fifth, the CPU runs the TCP/IP stack. That work builds headers, computes checksums, manages the congestion window and cuts the data into packets. Sixth, the kernel signals the NIC driver over PCIe. PCIe is the bus that connects the card to the server.

The receiver pays too. Seventh, incoming packets cause hardware interrupts, kernel reassembly and another CPU copy into the application buffer. Each step uses CPU time that the training job needs.

On a 10 Gbps web server, the CPU can absorb this cost. On a 100 Gbps to 400 Gbps GPU cluster, millions of packets arrive every second. They pin the host CPU cores at 100 percent kernel use. One example shows a 100 Gbps ConnectX-5 link capped near 30 Gbps. The link could carry more, but the CPU ran out of time first. A faster link does not help when the CPU is the bottleneck.

RDMA fixes this with two hardware mechanisms. First, DMA lets the card read and write host RAM, or GPU memory through the GPU's BAR1 window, directly over PCIe. BAR1 is the window that lets the host reach GPU memory. Second, kernel bypass and transport offload take the operating system out of the hot path. Transport offload means the card does the packet work that the CPU used to do.

Under RDMA, the kernel runs only in the control path, which is the setup phase. The kernel opens the device, allocates a Protection Domain, pins and registers Memory Regions, and moves Queue Pairs into the connected state. After setup, the data path skips the kernel on both ends. Setup happens once. The data path runs for the rest of the job.

```mermaid
flowchart LR
    subgraph TCP["1. Standard TCP/IP Path (CPU and kernel bound)"]
        TA["App buffer (user)"] -->|"1. syscall and copy"| TK["Kernel socket and TCP"]
        TK -->|"2. Driver DMA"| TN["Standard NIC"]
        TN -->|"3. Wire"| RN["Remote NIC"]
        RN -->|"4. IRQ and copy"| RK["Remote kernel TCP"]
        RK -->|"5. Copy to user"| RA["Remote app buffer"]
    end
    subgraph RDMA["2. RDMA path (kernel bypass and zero-copy DMA)"]
        MA["Registered memory"] <-->|"Direct PCIe DMA"| HA["HCA / ConnectX NIC"]
        HA <-->|"Lossless IB or RoCEv2"| HB["Remote HCA / NIC"]
        HB <-->|"Direct PCIe DMA"| MB["Remote registered MR"]
        KC["Kernel control plane"] -. "Setup only (MR / QP)" .-> HA
        KC -. "Setup only (MR / QP)" .-> HB
    end
```

The top path touches the kernel at every hop. The bottom path touches it only at setup. The dotted lines are the control plane, which is used once. The solid lines are the data plane, which carries the traffic.

RDMA moves reliability into the card. In return, the network must almost never drop packets. That trade shapes the rest of this chapter.

### 2. The Verbs object hierarchy and capability inspection

If your application asks for more Queue Pairs, Work Requests or Scatter-Gather Entries than the adapter supports, allocation fails at job start. A Scatter-Gather Entry (SGE) is one piece of memory that a Work Request reads or writes. Before you post any RDMA operation, your software must build a strict set of Verbs objects. It must also check the hardware limits. Think of the objects as nested permits. You cannot get a Queue Pair until you have the right Protection Domain. You cannot use a Memory Region until it is bound to the same domain.

The diagram shows which object depends on which. Each arrow points from an object to the object it needs.

```mermaid
flowchart TD
    Ctx["1. Device context (ibv_context)<br/>ibv_open_device(mlx5_0)"] --> PD["2. Protection Domain (ibv_pd)<br/>ibv_alloc_pd() security boundary"]
    Ctx --> CQ["3. Completion Queue (ibv_cq)<br/>ibv_create_cq() shared by 1..N QPs"]
    PD --> MR["4. Memory Region (ibv_mr)<br/>ibv_reg_mr() pins pages, MTT, lkey/rkey"]
    PD --> QP["5. Queue Pair (ibv_qp)<br/>ibv_create_qp() Send Queue + Receive Queue"]
    CQ -. "Associated for TX/RX CQEs" .-> QP
    MR -. "Authorized via lkey / rkey" .-> QP
    QP -->|"ibv_post_send / ibv_post_recv"| HCA["6. ConnectX HCA hardware<br/>Executes WQEs and emits CQEs"]
```

### 3. Protection Domains, memory registration, and keys

A common mistake is to assume that an RDMA card can read or write any pointer your allocator returns. Ordinary memory works for the CPU, because the CPU can load missing pages on demand. The card cannot do that. If you pass an unregistered pointer to an RDMA work request, the hardware stops the Queue Pair at once with a local protection error.

### 3.1 What memory registration actually does in the kernel and on the NIC

When a CPU reads a virtual address, the Memory Management Unit (MMU) walks the page tables in hardware. The MMU is the part of the CPU that turns the program's addresses into physical addresses. If the page is not in RAM, the CPU raises a page fault. The kernel then loads the page, updates the table and resumes the instruction. The CPU can pause and try again. That is what makes ordinary memory easy to use.

An RDMA card moving data at line rate over PCIe cannot wait for a page fault. A packet that is arriving does not wait. The card also cannot risk writing into a RAM frame that the operating system has quietly given to another process. So calling `ibv_reg_mr` runs four mandatory steps in the kernel and on the card. Registration is the moment you give the card a fixed, checked map of the memory it may touch.

First, the kernel either pins the pages behind the buffer in RAM, or maps the GPU BAR1 pages through `nvidia-peermem` or `dma-buf`. Pinning means the operating system can never swap or move those pages while the Memory Region exists. dma-buf is a standard Linux way to share a buffer between devices. nvidia-peermem is the NVIDIA module that makes GPU memory visible to the NIC.

Second, Linux checks the locked-memory quota of the process. Pinned pages cannot be paged out, so Linux charges them against `RLIMIT_MEMLOCK`. You read and set this limit with `ulimit -l`. On an unconfigured Linux host or container, the limit is 64 KiB. Registering a 128 KiB buffer under a 64 KiB limit makes `ibv_reg_mr` fail with `ENOMEM`, which means the system could not lock that much memory. On every AI compute node, the soft and hard `memlock` limits must be set to `unlimited`, both in `/etc/security/limits.conf` and in the container security settings:

```text
# /etc/security/limits.conf
# Default unconfigured Linux ulimit -l is 64 KiB (65,536 bytes). Registering 128 KiB (131,072 bytes) fails with IBV_REG_MR_ENOMEM_MEMLOCK
* soft memlock unlimited
* hard memlock unlimited
```

The comment explains the failure. The two lines set the fix. A soft limit is the default a process starts with. A hard limit is the ceiling the process may raise itself to. Setting both keeps the container from being capped by either one.

Third, the driver programs the HCA Memory Translation Table. It writes the virtual-to-physical page mappings into the card. The card uses those entries to turn addresses into PCIe physical DMA addresses. The card now holds its own copy of the map, so it never has to ask the kernel where a page is.

Fourth, the HCA issues hardware protection keys. It binds the Memory Region to the Protection Domain and stores the allowed access flags. The flags include `IBV_ACCESS_LOCAL_WRITE`, `IBV_ACCESS_REMOTE_WRITE`, `IBV_ACCESS_REMOTE_READ` and `IBV_ACCESS_REMOTE_ATOMIC`. The call returns two 32-bit tokens. A key proves you may use the memory, and the flags say what you may do with it.

Think of the two keys as a badge and a room key. The local key (`lkey`) is the badge you wear on your own host. The card checks it on every local access. It must be given in every local Scatter-Gather Entry, so the local card can check Protection Domain membership and buffer bounds. The remote key (`rkey`) is the room key you hand to a peer. The peer gets it out of band, which means over a side channel such as the control connection, not inside the RDMA data. The peer then includes the remote key, the virtual address and the DMA length in each one-sided RDMA packet. A peer without the right key is refused. The key does not expire on its own. It stops working only when the memory is deregistered. That is why deregistering too early causes errors on the peer.

### 4. Work requests, SGEs, operation types and transport services

You can post RDMA operations without knowing about completion signaling or receive-queue refill. If you skip those, you risk one of two failures. The send queue can overflow silently. Or the receiver can run out of receive buffers and fail with a receiver-not-ready error. Match the flags, the verb and the transport type to the pattern your job uses. A wrong match often runs for hours before it fails, which is why these bugs are hard to catch.

### 4.2 Two-sided Send and Receive vs one-sided RDMA Write, Read and Atomics

RDMA verbs fall into two families. Two-sided operations use a channel, and the remote CPU takes part. One-sided operations touch remote memory directly, and the remote CPU is not involved. This matters for hangs and for corrupted data. Suppose a burst arrives while the remote receive queue is empty. The remote card returns an RNR NAK. RNR means receiver not ready. A NAK is a negative acknowledgement, and it tells the sender to back off and retry.

- Send and Receive (two-sided). The remote peer must post a receive before the packet arrives, and its CPU polls the receive completion. Used for control messages and metadata. Risk: if the receive queue runs empty under a burst, the sender gets an RNR NAK and can end with `IBV_WC_RNR_RETRY_EXC_ERR`.
- RDMA Write (one-sided push). No remote receive is needed, and the remote CPU stays silent. Used for bulk gradient and activation streaming (NCCL ring and tree channels, `ib_write_bw`). The local completion proves the remote card placed the data. It does not prove the remote application noticed it.
- RDMA Read (one-sided pull). No remote CPU. Used by storage targets (NVMe over Fabrics, NFS over RDMA) and parameter pulls.
- Atomics (compare-and-swap, fetch-and-add). No remote CPU. Used for distributed locks and barrier counters. Needs 64-bit alignment.

The nuance in the RDMA Write rowThe nuance in the RDMA Write item is the key point. A local completion does not mean the remote program has seen the data. Two-sided Send avoids that gap, because the receiver posted a buffer and gets its own completion. One-sided Write is faster and quieter, and that quiet is what makes it easy to misread.

Think of it as delivery. A two-sided Send is a courier who waits for someone to sign. A one-sided Write is a drop into a locker. It is fast, but the owner only learns about it from a text. The immediate value, the follow-up Send or the polled flag is that text.

### 5. Queue Pair state machine, and completion queues

A new Queue Pair cannot send or receive yet. If you skip a required state change, or you send mismatched MTU or GID values during setup, the verbs provider fails with `EINVAL`. That happens even when the links are up. The cause is usually a setting the two ends did not agree on, not a broken cable.

### 5.1 The 6-state Queue Pair lifecycle

Every Queue Pair starts in RESET after `ibv_create_qp`. You then move it through a fixed state machine with `ibv_modify_qp`. A state machine means each state has a fixed list of allowed next states. You cannot skip one. In INIT, the application binds the local port and the Partition Key. The Partition Key is a tag that groups the endpoints allowed to talk. It can also pre-post receive requests, although no packets are accepted from the wire yet.

Moving to Ready to Receive (RTR) binds the remote Queue Pair number, the address handle for the peer, the starting receive Packet Sequence Number (PSN) and the path MTU. The PSN is the counter that orders packets. The address handle is the path description to the peer. Moving to Ready to Send (RTS) sets the starting send PSN, the ACK timeout and the retry counters. After that, both ways of transfer can run. Each step is a checkpoint where both ends agree on a little more.

```mermaid
flowchart LR
    R["1. RESET<br/>newly created QP"] -->|"local port, pkey_index"| I["2. INIT<br/>post initial RX WRs"]
    I -->|"path_mtu, dest_qp_num, rq_psn"| RTR["3. RTR (ready to receive)<br/>remote path bound"]
    RTR -->|"sq_psn, retry_cnt, rnr_retry"| RTS["4. RTS (ready to send)<br/>full TX and RX active"]
    RTS -->|"drain outbound SQ"| SQD["5. SQD (SQ drained)<br/>controlled pause"]
    SQD -->|"resume"| RTS
    RTS -->|"retry or protection failure"| ERR["6. ERR (error state)<br/>flushes queued WRs"]
    ERR -->|"reset to recover"| R
```

ERR is never a state you choose on purpose. The card enters it on a fatal failure. Think of it as a tripped breaker. You find out why it tripped, reset it, and only then try again. In practice, a fatal retry failure moves the Queue Pair into ERR. Every request behind the failed one is flushed. The application logs the first non-flush error, resets the Queue Pair, and rebuilds it through INIT, RTR and RTS. If the peer is still broken, the new connection fails the same way, with the same first error. That repetition tells you the fault is still on the far side, not in the restart.

### 5.2 Completion Queue semantics, busy polling vs events, and flush cascades

When an RDMA transfer fails in production, the logs often fill with hundreds of `IBV_WC_WR_FLUSH_ERR` lines. Operators then assume the whole fabric collapsed. That is almost never the case. The flood is a side effect of one failure. Knowing how completions and flushes work saves hours of wrong turns.

When the HCA finishes a signaled WQE, it writes a 64-byte Completion Queue Entry (CQE) into the Completion Queue by DMA. It also writes a CQE when a transport error occurs, even on an unsignaled WQE. The application must read the entries, or the ring fills and events are lost. There are two ways to read them.

Busy polling uses `ibv_poll_cq`. A thread spins in user space and checks the ring in host RAM. It wakes in under a microsecond and has steady 99th-percentile latency. NCCL proxy threads and `perftest` benchmarks busy-poll by default, which keeps one CPU core at 100 percent. The cost is CPU time. The gain is an almost immediate wake-up.

Event-driven completion uses `ibv_req_notify_cq` and sleeps until the card raises an interrupt. It saves idle CPU, but the wake-up costs 5 to 15 microseconds.

Suppose a transfer fails mid-job, and the log fills with flush errors. Here is a captured sequence of five completions from `ibv_poll_cq`.

```text
wr_id=1042  status=IBV_WC_SUCCESS          opcode=RDMA_WRITE
wr_id=1043  status=IBV_WC_RETRY_EXC_ERR    opcode=RDMA_WRITE   vendor_err=0x81
wr_id=1044  status=IBV_WC_WR_FLUSH_ERR     opcode=RDMA_WRITE
wr_id=1045  status=IBV_WC_WR_FLUSH_ERR     opcode=SEND
wr_id=1046  status=IBV_WC_WR_FLUSH_ERR     opcode=SEND
```

Why do 1044, 1045 and 1046 all show `IBV_WC_WR_FLUSH_ERR`? Because 1043 is the root cause. The local card sent the RDMA Write for 1043. It used all 7 hardware retry attempts without a valid ACK from the peer. It then reported `IBV_WC_RETRY_EXC_ERR` with vendor error `0x81`, which NCCL reports as error 12. Once 1043 failed, the card moved the Queue Pair into ERR and flushed every later request. So skip the flushed rows. Start with the first non-success, non-flush completion. That row tells the story. The rest is the queue draining.

The same rule applies at teardown. Never deregister memory or free a buffer while a Queue Pair can still DMA into it. Drain the completions first, then destroy the Queue Pair, then deregister the memory.

### Commands and configurations that matter

No command in this section was run on live hardware. Each command heading carries the label (untested here). Check every flag against your installed driver version before you run it.

#### 1. Locked memory, driver version and kernel modules (untested here)

Before you run an RDMA job on a bare-metal Linux host or a BCM 11 node, check three things. Locked memory must be unlimited. The RDMA kernel modules must be loaded. The adapter link type must match the fabric. OFED is the OpenFabrics Enterprise Distribution, the bundle of RDMA drivers and tools. DOCA-OFED is NVIDIA's packaged version of it.

```bash
# 1. Set unlimited locked memory for Memory Region page pinning (untested here)
cat << 'EOF' | sudo tee /etc/security/limits.d/99-rdma-memlock.conf
* soft memlock unlimited
* hard memlock unlimited
EOF
# A new login session is needed. The current shell keeps the old limit.
ulimit -l

# 2. Check the installed OFED version and the loaded kernel modules (untested here)
ofed_info -s
lsmod | egrep "mlx5_ib|mlx5_core|ib_uverbs|ib_core|rdma_cm"

# 3. BCM 11: list the supported DOCA-OFED versions and print the install script options (untested here)
cat /cm/local/apps/cluster-tools/doca/etc/doca-ofed-versions.conf
/cm/local/apps/cluster-tools/bin/cm-doca-ofed-install.sh -h
cat /etc/cm-ofed

# 4. BCM 11 cmsh: set the ConnectX port 1 link type to Ethernet, and set SR-IOV virtual functions (untested here)
cmsh -c "device; mlxconfig node001 --adapters"
cmsh -c "category use default; set -e MLX_link_type_p1 ETH; commit"
cmsh -c "device use node001; set -e MLX_num_vfs 16; commit"
```

The first command writes the locked-memory limit to a file and then prints it. The new limit reaches only new login sessions and new containers. The OFED checks confirm the driver version and the kernel modules. The BCM commands are cluster-level, so run them from the head node. Read back each change before you move on.

#### 2. Enumerate RDMA devices, port states and GIDs (untested here)

Use the libibverbs and port-state tools to check the device limits, the port state and the GID table. A GID is a global identifier that names a port in the GID table. On RoCEv2 each GID entry carries an IP address and a RoCE version. So choose the GID index by its version and interface, not by a fixed number.

```bash
# 1. List RDMA devices and print the full capability limits (untested here)
ibv_devices
ibv_devinfo -v -d mlx5_0

# 2. Check port state: State (Active), Physical state (LinkUp), rate and the network interface name (untested here)
ibstat
ibstatus
ibdev2netdev

# 3. Print the GID table, with index, GID, IPv4 address, netdev and RoCE version (untested here)
show_gids
```

Run the first group to learn what the adapter is. Run the second to learn whether its ports are ready. Run the third to pick the right GID index on each host.

#### 3. Check Queue Pair setup, latency and bandwidth (untested here)

Before you launch a multi-node training job, run a ping-pong test and a pinned perftest pair. They confirm that a Queue Pair moves to RTS and reaches the expected bandwidth. Pinning the benchmark to the NUMA node that holds the HCA keeps the test from crossing the slow link between CPU sockets. NUMA stands for non-uniform memory access, the layout where each CPU socket has its own local memory.

```bash
# 1. Raw-verbs RC Queue Pair handshake test. It shows INIT to RTR MTU and GID mismatches (untested here)
# Server (node A):
ibv_rc_pingpong -d mlx5_0 -g 0
# Client (node B):
ibv_rc_pingpong -d mlx5_0 -g 0 <node-a-ip>

# 2. NUMA-pinned RDMA Write latency and bandwidth (untested here)
# Server (node A):
numactl --cpunodebind=0 --membind=0 ib_write_lat -d mlx5_0 -i 1 -a
numactl --cpunodebind=0 --membind=0 ib_write_bw -d mlx5_0 -i 1 --report_gbits
# Client (node B):
numactl --cpunodebind=0 --membind=0 ib_write_lat -d mlx5_0 -i 1 -a <node-a-ip>
numactl --cpunodebind=0 --membind=0 ib_write_bw -d mlx5_0 -i 1 --report_gbits <node-a-ip>

# 3. Read the RDMA hardware counters for sequence errors, RNR NAKs and timeouts (untested here)
head -n 20 /sys/class/infiniband/mlx5_0/ports/1/hw_counters/*
```

Run the ping-pong test first. If it fails with the RTR message, stop there, because the benchmarks cannot succeed on a Queue Pair that never reached RTS. The counters at the end show whether the link is quietly dropping or retransmitting packets while the benchmark looks fine.

---

### How it fails

In simple words, these are the RDMA failures you meet most often. Most of them show up as a vague job hang or a crash at start. The real cause sits in a completion status, a port state or a limit. Match your log to one row, then confirm the cause on both ends of the connection before you change a setting.

When a job stalls, resist the urge to restart it. A restart clears the completion log and the counters that show which side failed. Read the status name and the counter first. Then check the peer.

| # | Failure | Symptom | Root cause | Fix |
|---|---|---|---|---|
| 1 | Queue Pair fails INIT to RTR (`Failed to modify QP to RTR`, `EINVAL`) | `ibv_rc_pingpong` or `ib_write_bw -x 2` prints `Failed to modify QP to RTR`. `ibstat` shows both ports Active, and a plain ping works. | The requested path MTU (4096) is larger than one port's `active_mtu` (2048). Or the GID index points to different interfaces on the two hosts, so the peer GID is not accepted. | Compare `active_mtu` in `ibv_devinfo -v` on both peers. Compare `show_gids` on both peers. Set the same MTU on every hop (4096 for InfiniBand, jumbo frames of 9000 bytes on Ethernet). Pick the GID by RoCE version and interface. |
| 2 | Receive queue starvation (`IBV_WC_RNR_RETRY_EXC_ERR`) | Send and Receive traffic stalls under a burst. The sender's completion shows `IBV_WC_RNR_RETRY_EXC_ERR`, and the `rnr_nak_retry_err` counter rises. | A Send reached the remote card while no receive was posted. The remote card sent RNR NAKs until the retries ran out (`rnr_retry` allows up to 7). | Post enough receive requests before the burst. Refill them early, in batches. For bulk data, use one-sided RDMA Write, or a Shared Receive Queue. |
| 3 | Memory protection error (`IBV_WC_LOC_PROT_ERR` or `IBV_WC_REM_ACCESS_ERR`) | One transfer fails at once. The status name tells you whether the local or the remote side failed. | A Protection Domain mismatch, a stale or wrong key, a transfer past the end of the buffer, missing access flags, or a deregistration while work was still pending. | Check that the Queue Pair and the Memory Region share one Protection Domain. Check `addr + length` against the Memory Region size, and check the `IBV_ACCESS_*` flags. Deregister only after the completions are drained. |
| 4 | Flush storm after one failure (hundreds of `IBV_WC_WR_FLUSH_ERR` lines) | The logs fill with flush errors, and the team blames the whole fabric. | One earlier request failed, for example with `IBV_WC_RETRY_EXC_ERR`. The Queue Pair entered ERR and flushed every queued request behind it. | Find the first non-flush error. Check the `packet_seq_err` and `local_ack_timeout_err` counters, and check that the peer process is alive. Reset the Queue Pair (ERR to RESET), or recreate it, before you resume. |
| 5 | Memory registration fails at startup (`ENOMEM`, `Cannot allocate memory`) | NCCL or perftest crashes while it registers buffers, before any traffic moves. | The `memlock` limit is the Linux default of 64 KiB (65,536 bytes), so the kernel refuses the pin. | Set `memlock` to unlimited in `/etc/security/limits.conf` on the host, or set `LimitMEMLOCK=infinity` for a systemd service. In a container, set the memlock limit to -1 (unlimited). |
| 6 | High CPU or bandwidth collapse at scale | One core per rank sits at 100 percent, or bandwidth falls on large clusters that use 4 KiB pages. | Busy polling is intentional, so the core stays busy. Pinning many 4 KiB pages, and running a full mesh of Reliable Connected Queue Pairs, overflows the card's cache. | Pin the polling threads to the HCA's NUMA node. Register pools backed by 2 MiB hugepages. Use ring or tree layouts, or Dynamic Connected transport, instead of a full mesh. |
| 7 | A port stays Down or Polling (`ibstat`) | `ibstat` shows State Down on one port, with the physical state Polling. Traffic on that port fails or never starts. | Polling means the port is trying to train its link and no working peer answers. Common causes are a loose or bad cable or optic, a peer port that is down, or a link type mismatch between Ethernet and InfiniBand. On InfiniBand, a port also stays Initializing without a subnet manager. | Check the cable and optics at both ends, and check the peer port state. Check the link type with `mlxconfig`. Compare the port with a known-good one. On InfiniBand, check the subnet manager. |
| 8 | No RDMA device is listed | `ibv_devices` shows no device, and `ibv_devinfo` reports that no devices were found. Every RDMA program fails when it opens the device. | The kernel modules are not loaded, or the container cannot see `/dev/infiniband`. | Check `lsmod` on the host for `mlx5_ib` and `ib_uverbs`. Check that the device path is mounted into the pod. Load the matching driver package for the running kernel. |
| 9 | Wrong GID index on RoCE | The same RTR failure as row 1, but the MTU matches on both ends. A hard-coded `-x 2` works on one host and fails on the next. | The GID table order depends on the order the kernel finds interfaces. The same index can point to another netdev, another VLAN, or a RoCE v1 entry. | Select the GID on each host by RoCE v2, interface and subnet. Print `show_gids` on both hosts and compare them before you set the index in the job config. |
| 10 | One slow node pair, the other pairs are fine | `ib_write_bw` shows far less bandwidth on one pair than on the others. | The link trained at a narrower width or a lower rate than expected. Or the benchmark is not pinned to the HCA's NUMA node. Or one side uses a different MTU. | Compare the `ibstat` rate on both ends with the other pairs. Re-run with `numactl` pinning. Compare the MTU. Replace the cable or optic if the rate is still low. |

#### Common first mistakes (part 6.23)

- Discarding completion status codes and logging a generic network timeout. Every non-success status, such as `IBV_WC_LOC_PROT_ERR`, `IBV_WC_REM_ACCESS_ERR`, `IBV_WC_RNR_RETRY_EXC_ERR` or `IBV_WC_RETRY_EXC_ERR`, points to one fault domain. Log the status with the request that caused it.
- Investigating `IBV_WC_WR_FLUSH_ERR` completions instead of the first failing Work Request. Once a Queue Pair enters ERR, every later request flushes. Alert on the first non-flush error.
- Hard-coding RoCEv2 GID index numbers across a cluster. Resolve the GID index by matching the RoCE version, interface name and subnet.
- Assuming a local RDMA Write completion means the remote application has processed the buffer. The local completion proves only that the remote card placed the data. Use `IBV_WR_RDMA_WRITE_WITH_IMM`, a follow-up Send, or a polled flag when the remote side must know.
- Deregistering or freeing memory before draining the Queue Pair. Transition the Queue Pair to ERR or RESET, and drain every completion, before you destroy the Memory Region.
- Forgetting unlimited locked memory in the container spec, or registering 4 KiB buffers on the hot path. Set `memlock` to unlimited, and register a reusable hugepage-backed buffer pool at startup. Registration belongs in the setup phase, not in the middle of the training loop.

### Checkpoint questions (8)

<details>
<summary>**2. Does RDMA eliminate the operating system kernel completely? Explain the difference between the RDMA control path and data path.**</summary>

No. RDMA removes the kernel from the per-message data path, not from the whole system. The control path still goes through the Linux kernel, via `/dev/infiniband/uverbsN`. There the kernel opens the device context, allocates Protection Domains, pins virtual pages in physical RAM, and moves Queue Pairs through RESET, INIT, RTR, and RTS. Once the connection is up, the data path uses memory-mapped doorbells in user space and hardware DMA. Packets then flow without system calls, context switches, or kernel buffer copies.
</details>

<details>
<summary>**5. Compare InfiniBand, RoCEv1, RoCEv2, and iWARP in terms of network and transport encapsulation and routing scope.**</summary>

Each protocol wraps the RDMA payload in different headers. The block lists the headers each one adds:

```text
RDMA Transport Protocol Comparison:
  - InfiniBand (IB): Native IB LRH (8 B, credit-based lossless) + optional GRH (40 B) + BTH (12 B) + Payload + ICRC (4 B) + VCRC (2 B)
  - RoCEv1:          Ethernet L2 header (EtherType 0x8915) + IB GRH + IB BTH + Payload + ICRC + Ethernet FCS (L2 broadcast domain only)
  - RoCEv2:          Ethernet L2 + IPv4/IPv6 + UDP (dst port 4791, src port hashed from QPN) + IB BTH (12 B) + Payload + ICRC (4 B) + FCS (L3 routable)
  - iWARP:           RDMA over hardware-offloaded TCP/IP (MPA / DDP / RDMAP); tolerates lossy Ethernet but adds latency and silicon complexity
```
</details>

<details>
<summary>**7. What is a Protection Domain, and what happens if Queue Pair A in PD A references a Memory Region registered in PD B?**</summary>

A Protection Domain is the hardware isolation container that groups compatible Queue Pairs and Memory Regions. Suppose Queue Pair A, in Protection Domain A, posts a Work Request whose Scatter-Gather Entry uses a local key from a Memory Region in Protection Domain B. The local HCA blocks the DMA before it reaches the wire. Queue Pair A then moves to the ERR state, and the completion entry carries status `IBV_WC_LOC_PROT_ERR`.
</details>

<details>
<summary>**8. What four actions occur when an application calls ibv_reg_mr, and why is ulimit -l a frequent source of container startup failures?**</summary>

`ibv_reg_mr` does four things, in order. It pins the virtual pages in physical RAM, so the kernel cannot swap or move them during DMA. It checks the pinned byte count against the process `RLIMIT_MEMLOCK` quota. It programs the virtual-to-physical translations into the HCA Memory Translation Table. Last, it returns the 32-bit local key and remote key. Unconfigured Linux hosts and containers default `ulimit -l` to 64 KiB. Any larger registration, such as 128 KiB, then fails with `ENOMEM` until soft and hard `memlock` limits are set to `unlimited`.
</details>

<details>
<summary>**11. Contrast two-sided Send and Receive operations with one-sided RDMA Write and RDMA Read operations. What does a local RDMA Write completion prove and not prove?**</summary>

Two-sided Send and Receive use channel semantics. The remote application must pre-post a Receive Work Request before the packet arrives, and the remote CPU gets a completion entry. One-sided RDMA Write and Read use memory semantics. The initiator names the remote virtual address and remote key in the 16-byte RETH header, and the remote HCA does the DMA directly, with no remote CPU involvement. On a Reliable Connected Queue Pair, the initiator's local completion proves that the remote HCA placed the data into remote memory. It does not prove the remote application noticed the data, unless you notify it through `RDMA_WRITE_WITH_IMM`, a follow-up Send, or a polled memory flag.
</details>

<details>
<summary>**15. Walk through the six states of the Queue Pair state machine and the mandatory attributes for INIT to RTR and RTR to RTS.**</summary>

- RESET: the initial state after `ibv_create_qp`.
- RESET to INIT: requires `port_num`, `pkey_index`, and `qp_access_flags`, and it lets you pre-post Receive Work Requests.
- INIT to RTR: requires `path_mtu`, `dest_qp_num`, `rq_psn`, and `ah_attr`, which holds the remote LID or GID, `sgid_index`, and service level.
- RTR to RTS: requires `sq_psn`, `timeout`, `retry_cnt`, `rnr_retry`, and `max_rd_atomic`.
- RTS to SQD: drains in-flight sends cleanly before attributes are modified or the Queue Pair returns to RTS.
- ERR: entered on a fatal transport or protection failure. It flushes remaining requests with `IBV_WC_WR_FLUSH_ERR`, and the Queue Pair must transition to RESET to recover.
</details>

<details>
<summary>**16. A polling loop returns success on request 1042, retry exceeded on request 1043, and flush errors on requests 1044 through 1046. Which request is the root cause, and why did 1044 through 1046 fail?**</summary>

Request `wr_id=1043` (`IBV_WC_RETRY_EXC_ERR`, `vendor_err=0x81`) is the only root cause. Its local HCA exhausted the hardware retry counter while waiting for an ACK from the remote peer. That failure moved the Queue Pair into the ERR state. The HCA then drained every later queued request, `wr_id=1044..1046`, into the Completion Queue with `IBV_WC_WR_FLUSH_ERR`.
</details>

<details>
<summary>**17. Compare busy polling and event-driven completion. Why can 100 percent CPU utilization on one core be normal in an RDMA job?**</summary>

Busy polling via `ibv_poll_cq` spins in user space and checks the Completion Queue ring buffer. It detects completions in under a microsecond, with minimal tail-latency jitter, but it keeps the polling CPU core at 100 percent. Event-driven completion sleeps until a hardware interrupt wakes the thread. That saves CPU during idle periods, but it adds interrupt and scheduler wake-up latency. So 100 percent CPU on a dedicated polling thread is a deliberate low-latency choice, not a broken fallback. Pin that polling thread to the local NUMA node of the HCA.
</details>

---

## Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means, and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, collect evidence, fix the smallest thing you can, and then check that the symptom is gone.

The commands in these cases are marked (untested here). The output blocks are typical shapes, not captured output from a live host. Check the field names against your driver version before you rely on them.

#### Case 1: ibstat shows a port Down or Polling

Situation: a new GPU node joins the fabric. Its second ConnectX port shows State Down, and the nightly job uses that port for RDMA. The first port is fine.

What you check first:

1. `ibstat mlx5_0` (untested here) and read the State and Physical state of each port.
2. `ibstatus` (untested here) for a short status line per port.
3. `ibdev2netdev` (untested here) to map the port to its network interface name.
4. The cable and optic at both ends. Check that they are seated, and that the link LEDs on the optic are lit.
5. The matching port on the switch or on the peer host. Check whether that port is up.

What the output tells you: a port in Polling is trying to train its link and cannot find a working peer. A port in Down with the physical state Disabled is not enabled in the configuration. On InfiniBand, a port that stays in Initializing needs a subnet manager. A healthy port reports State Active and Physical state LinkUp. A typical shape of the output looks like this:

```text
CA 'mlx5_0'
        Port 2:
                State: Down
                Physical state: Polling
                Rate: 200
                Link layer: InfiniBand
```

The fix: reseat or replace the cable or optic, then check the peer port. If the port still shows Polling with a known good cable, check the link type with `mlxconfig` (untested here) and the peer port state. Do not change any Queue Pair settings for this case, because no Queue Pair exists yet. Run `ibstat` again, and start the job only when the port reports Active.

#### Case 2: ibv_devinfo shows no devices

Situation: after an image update, the training pod fails at start with a message that no RDMA device was found. The same host worked last week.

What you check first:

1. `ibv_devices` on the host, and then inside the pod (untested here).
2. `lspci | grep -i mellanox` (untested here) on the host, to confirm that the card is on the PCIe bus.
3. `lsmod | egrep "mlx5_ib|ib_uverbs|ib_core"` (untested here) on the host, to confirm that the driver modules are loaded.
4. `ls /dev/infiniband` on the host and inside the pod (untested here). The device files should be listed on both.
5. `dmesg | grep -i mlx5` (untested here) on the host, to find driver errors from the boot.

What the output tells you: a card visible in `lspci` but no loaded modules means the driver is missing, usually after a kernel change. Modules loaded on the host but an empty `/dev/infiniband` inside the pod means the device path was never mounted into the container. A card that is missing from `lspci` is a hardware or seating problem, not a software one.

The fix: install or reload the driver package that matches the running kernel, using the OFED or DOCA-OFED version the cluster standard names. Add the device path to the pod spec, through the device plugin or a mount, then restart the pod. If the card is missing from `lspci`, drain the node and open a hardware ticket. Do not restart the pod again and again, because the restarts do not change the host.

#### Case 3: memlock limit too low (ibv_reg_mr fails)

Situation: an NCCL job fails at start with `Cannot allocate memory` while it registers buffers. The same job runs on the host itself, but fails inside the container.

What you check first:

1. `ulimit -l` in the container shell (untested here). The value is in KiB.
2. `grep "locked memory" /proc/self/limits` (untested here) in the same shell, to see the same limit in bytes.
3. `ulimit -l` on the host, in a new login session (untested here).
4. The memlock setting in the pod spec or the container runtime config (untested here).
5. The error text in the job log, to confirm that the failure is an `ENOMEM` on memory registration.

What the output tells you: a value of 64 means 64 KiB, which is the Linux default and too small. A value of unlimited means the limit is fine, so look elsewhere. A host that reports unlimited, with a container that reports 64, means the runtime setting never reached the container. A new login session is needed to see a limits.conf change, because the current shell keeps its old limit.

The fix: set memlock to unlimited in the container runtime setting, and set it in `/etc/security/limits.conf` on the host. Restart the container, since the running one keeps the old limit. Confirm that `ulimit -l` shows unlimited, then rerun the registration test. Do not fix this by lowering the buffer size, because the pool size is what the job needs.

#### Case 4: RoCE GID index is wrong

Situation: `ib_write_bw` works between hosts A and B with the default GID index. With index 2, which the runbook names, it fails. A training job also fails with `Failed to modify QP to RTR` on one pair, after a VLAN was added to one host.

What you check first:

1. `show_gids` (untested here) on both hosts, and compare the index, GID, netdev and RoCE version columns.
2. `ibv_devinfo -v -d mlx5_0` (untested here) on both hosts, and compare `active_mtu`.
3. `ib_write_bw -d mlx5_0 -x <index>` (untested here) with the index you picked from step 1, between the two hosts.

What the output tells you: if index 2 is RoCE v2 on a VLAN interface on host A, but a different entry on host B, the same number points to two different paths. An error that names a peer QPN of 0x0000 means the peer GID was not accepted. Matching MTU values with mismatched GID entries point to the GID, not the MTU.

The fix: choose the GID index on each host by its RoCE version, interface and subnet, and write that choice into the job config. Do not hard-code one number across hosts. Match `active_mtu` on both ends. Re-run the ping-pong test after the change, and confirm that the Queue Pair reaches RTS.

#### Case 5: ib_write_bw shows one slow node pair

Situation: the nightly all-pairs bandwidth test shows that one pair, node-07 to node-12, reaches about 40 percent of the bandwidth of the other pairs. The other pairs are near line rate.

What you check first:

1. `ibstat` (untested here) on both ends of the slow pair, and compare the Rate with a normal pair.
2. `cat /sys/class/infiniband/mlx5_0/device/numa_node` (untested here) on both ends, and `numactl --hardware` (untested here) to see the NUMA nodes.
3. `ib_write_bw` (untested here) on the slow pair, first unpinned and then pinned with `numactl --cpunodebind=0 --membind=0` to the HCA's NUMA node.
4. `ibv_devinfo -v -d mlx5_0` (untested here) on both ends, to compare `active_mtu`.
5. `head -n 20 /sys/class/infiniband/mlx5_0/ports/1/hw_counters/*` (untested here), to see whether sequence errors or timeouts are rising.

What the output tells you: a Rate lower than the normal pairs means the link trained at a narrower width or a lower speed. A pinned run that is much faster than the unpinned run means the job was crossing the slow link between CPU sockets. Rising sequence-error or timeout counters mean the link is dropping packets. A bandwidth figure in MB/sec that is far below the others, with the same Rate, points to the cable or optic.

The fix: for a narrow or slow link, reseat or replace the cable or optic on the slow port, then re-check the Rate. For a NUMA problem, pin the job and the benchmark to the HCA's node. For an MTU mismatch, align the MTU on both ends. Re-run the all-pairs test, and compare the slow pair with the others before you release the node.

#### Case 6: Queue Pair stuck in error state, with flush errors

Situation: a distributed job reports hundreds of flush errors after one transfer. The application log shows the Queue Pair in the ERR state, and the job does not recover on its own.

What you check first:

1. The completion log. Find the first completion whose status is neither success nor `IBV_WC_WR_FLUSH_ERR`.
2. `head -n 20 /sys/class/infiniband/mlx5_0/ports/1/hw_counters/*` (untested here). Look at `packet_seq_err`, `local_ack_timeout_err` and `rnr_nak_retry_err`.
3. The peer process on the other host. Check that it is alive, and that it still posts receive requests.
4. The path between the hosts. Check the IP interface with a ping, and check `ibstat` on both ends.
5. The application's own state for that Queue Pair. Confirm that it reads ERR, and not RTS.

What the output tells you: the first non-flush status decides the case. `IBV_WC_RETRY_EXC_ERR` with vendor error 0x81 means the retries ran out, so the path or the peer is at fault. `IBV_WC_RNR_RETRY_EXC_ERR` means the peer had no receive posted. `IBV_WC_LOC_PROT_ERR` or `IBV_WC_REM_ACCESS_ERR` means a key or a permission problem. Every flush error after that first one is a copy of the same failure.

The fix: fix the root cause first, on the peer or on the path. Drain every remaining completion. Then reset the Queue Pair from ERR to RESET, or destroy and recreate it, and rebuild it through INIT, RTR and RTS. Do not deregister any Memory Region until the completions are drained. If the rebuilt Queue Pair fails with the same first error, the fault is still on the far side, so go back to the peer and the path.
