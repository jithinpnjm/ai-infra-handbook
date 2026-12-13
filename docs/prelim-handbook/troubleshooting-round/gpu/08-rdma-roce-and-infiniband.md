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

Here is the full trip for one message. The application writes its tensor into a registered buffer that was set up at start. Then it posts a Work Request. A Work Request is one instruction to the card that names the buffer and its key. The user-space driver writes a descriptor into the Queue Pair ring and rings the doorbell. The card reads the bytes by DMA, cuts them into packets, and numbers each packet. Each packet carries the Queue Pair number and an opcode. The opcode says what kind of operation the packet is. The far card places the bytes and sends back an acknowledgement. The near card then posts a completion. Neither CPU copied the payload. The only CPU work was writing the descriptor and reading the completion.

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

The table compares the two stacks one layer at a time. Read across a row to see where the cost moves when RDMA takes over.

| Layer | Standard TCP/IP socket stack | RDMA Verbs stack (InfiniBand or RoCEv2) | Effect on AI workloads |
|---|---|---|---|
| Control path setup | `socket()`, `bind()`, `connect()` in the kernel | `ibv_open_device()`, `ibv_alloc_pd()`, `ibv_reg_mr()`, `ibv_create_qp()`, `ibv_modify_qp()` through `/dev/infiniband/uverbsN` | The kernel checks permissions, pins pages and sets up the card once, at start |
| Per-message submission | A `send()` or `recv()` system call for each message | User-space `ibv_post_send()` and `ibv_post_recv()` ring the doorbell directly | No system calls and no context switches on the data path |
| Memory copy path | User buffer, then kernel socket buffer, then kernel transport buffer, then NIC (and the reverse on receive) | Direct hardware DMA between the registered application buffer (or GPU memory) and the HCA | No CPU copies. The host CPU is free for data loading and kernel launches |
| Transport and reliability | Software on the host CPU (TCP sliding window, timers, acknowledgements) | Hardware on the HCA (packet sequence numbers, hardware ACK and NAK, hardware retry) | Small-message latency falls from tens of microseconds to low single-digit microseconds |
| Fabric requirement | Tolerates lossy Ethernet through TCP retransmission | Needs a lossless or almost lossless fabric (InfiniBand credits, or RoCEv2 with PFC and ECN/DCQCN) | Packet drops trigger Go-Back-N or retry stalls unless congestion control is active |

The last two rows matter most. RDMA moves reliability into the card. In return, the network must almost never drop packets. That trade shapes the rest of this chapter.

#### 1.2 The five node-local RDMA layers and three RDMA transport protocols

When a collective hangs or loses throughput, you need to know which layer owns each stage. Inside one server, RDMA traffic passes through five layers. Think of them as floors in a building. A request starts on the top floor and moves down until the wire carries it out.

First, the application or collective library generates work for the tensor buffers. Examples are NCCL, MPI and UCX. NCCL is the NVIDIA library for GPU collectives. MPI is the Message Passing Interface, a standard for parallel programs. UCX is a communication framework. Second, the Verbs API in `libibverbs` gives standard C functions to create resources, post work and poll for completions. Third, the provider and kernel drivers, named `mlx5_ib`, `ib_uverbs` and `ib_core`, turn the Verbs calls into hardware work queue elements. A work queue element is the hardware form of one request. These drivers also manage the address translation table. Fourth, the HCA hardware runs the DMA, cuts the data into packets, numbers them, computes the invariant CRC and sends hardware acknowledgements. A CRC is a checksum that detects damage in transit. The invariant CRC covers the fields that do not change in flight. Fifth, the physical wire carries the frames over copper or optical links.

Three RDMA transport protocols exist across the wire.

InfiniBand is governed by the InfiniBand Trade Association. It uses a native link layer with credit-based flow control, an optional network layer for routing between subnets, and the InfiniBand transport layer. Credits mean the sender only sends when the receiver has room. A subnet is a group of machines managed as one network.

RDMA over Converged Ethernet (RoCE) has two versions. RoCEv1 runs directly on Ethernet Layer 2 with EtherType `0x8915`. It stays inside one broadcast domain, which is the set of machines that hear each other's broadcasts. RoCEv1 cannot cross a router. RoCEv2 replaces the InfiniBand network layer with IPv4 or IPv6 and UDP destination port 4791. This is why RoCEv2 can be routed across the leaf-spine networks used in data centers. A leaf-spine network has leaf switches that connect to the servers and spine switches that connect the leaves.

After the UDP header come the 12-byte InfiniBand Base Transport Header, the payload, a 4-byte invariant CRC and a 4-byte Ethernet frame check sequence. The UDP source port is hashed from the Queue Pair number. That gives the switches variety to spread traffic across equal-cost paths. This is called ECMP, for Equal-Cost Multi-Path routing.

iWARP runs RDMA over hardware-offloaded TCP/IP. It does not need a lossless Ethernet. The cost is higher latency and more hardware complexity.

The block below lists link speeds, encoding and addressing limits. Use it as a lookup when a number does not match what you expect.

```text
InfiniBand link generations, coding and addressing specs:
  - SDR (8b/10b):    2.5 Gbps per lane  |   8 Gbps effective (4x) |    24 Gbps (12x)
  - DDR (8b/10b):    5.0 Gbps per lane  |  16 Gbps effective (4x) |    48 Gbps (12x)
  - QDR (8b/10b):   10.0 Gbps per lane  |  32 Gbps effective (4x) |    96 Gbps (12x)
  - FDR (64b/66b):  14.0625 Gbps/lane   |  54.4 Gbps (4x)         |   163.2 Gbps (12x)
  - EDR (64b/66b):  25.0 Gbps per lane  | 100 Gbps effective (4x)
  - HDR (64b/66b):  53.125 Gbps/lane    | 200 Gbps effective (4x) |   600 Gbps (12x)
  - NDR (256b/257b): 106.25 Gbps/lane   | 400 Gbps effective (4x) | 1,200 Gbps (12x)
  - XDR:            200 Gbps per lane   | 800 Gbps effective (4x) | 2,400 Gbps (12x)
  - GDR:            400 Gbps per lane   | 1,600 Gbps (4x)         | 4,800 Gbps (12x)
  - IB encapsulation: LRH (8 B) + optional GRH (40 B) + BTH (12 B) + payload + ICRC (4 B) + VCRC (2 B)
  - RoCEv1 vs RoCEv2: RoCEv1 uses L2 EtherType 0x8915; RoCEv2 uses IPv4 or IPv6 + UDP dst port 4791 + BTH (12 B) + payload + ICRC (4 B) + FCS (4 B)
  - iWARP stack:      RDMA over hardware-offloaded TCP/IP (MPA / DDP / RDMAP)
```

The 4x and 12x entries are lane counts. A lane is one physical pair of wires. A link bundles several lanes. The same per-lane rate on a 12x link gives three times the throughput of a 4x link. When you compare two links, check the lane count first. Many confusing benchmark results come from a link that trained at a narrower width than the team expected. When a collective stalls, first decide which of the five layers owns the stalled stage. Then check the numbers above against what the adapter reports. A mismatch often points to the layer below.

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

The table is a lookup for each object. Each row gives the call that creates the object, what the hardware does with it, and the limits you can read back. Start at the top row. Every other object depends on the device context.

| Verbs object (`libibverbs`) | Creation call | Hardware or kernel job | Key attributes and limits (`mlx5_0` example) |
|---|---|---|---|
| Device context (`ibv_context`) | `ibv_open_device()` | Opens `/dev/infiniband/uverbsN` and maps the user-space doorbell pages | Read with `ibv_query_device()` or `ibv_devinfo -v` (`fw_ver: 28.39.2048`, `vendor_id: 0x02c9`, `vendor_part_id: 4129`) |
| Protection Domain (`ibv_pd`) | `ibv_alloc_pd()` | Hardware isolation group for compatible QPs and MRs | Stops a QP in PD A from doing DMA on an MR in PD B |
| Memory Region (`ibv_mr`) | `ibv_reg_mr()` | Pins virtual pages in RAM, fills the NIC MTT, issues DMA keys | Returns `lkey` (32-bit local key) and `rkey` (32-bit remote key). `max_mr: 16777216`, `max_mr_size: 0xffffffffffffffff` |
| Completion Queue (`ibv_cq`) | `ibv_create_cq()` | Ring buffer where the HCA writes 64-byte Completion Queue Entries (CQEs) | Polled with `ibv_poll_cq()` or armed with `ibv_req_notify_cq()`. `max_cq: 16777216`, `max_cqe: 4194303` |
| Queue Pair (`ibv_qp`) | `ibv_create_qp()` | Transport endpoint with a Send Queue (SQ) and a Receive Queue (RQ) | Identified by a 24-bit `qp_num` (QPN). `max_qp: 262144`, `max_qp_wr: 32768`, `max_sge: 30` |

#### 2.1 Answering the seven capability questions before writing code

Production software should read the adapter limits, not assume them. A value that works on your test machine can fail on the next one. Here is the output of `ibv_devinfo -v -d mlx5_0` from an NVIDIA ConnectX-7 card. The vendor ID `0x02c9` names the chip maker. The part ID `4129` names the exact chip model.

```text
$ ibv_devinfo -v -d mlx5_0
hca_id: mlx5_0
    transport:                  InfiniBand (0)
    fw_ver:                     28.39.2048
    node_guid:                  08c0:eb03:00f1:a2c3
    sys_image_guid:             08c0:eb03:00f1:a2c3
    vendor_id:                  0x02c9
    vendor_part_id:             4129
    max_mr_size:                0xffffffffffffffff
    max_qp:                     262144
    max_qp_wr:                  32768
    max_sge:                    30
    max_cq:                     16777216
    max_cqe:                    4194303
    max_mr:                     16777216
    atomic_cap:                 ATOMIC_HCA (1)
        port:   1
            state:              PORT_ACTIVE (4)
            max_mtu:            4096 (5)
            active_mtu:         4096 (5)
            phys_state:         LINK_UP (5)
            link_layer:         InfiniBand
```

Each field limits how you design the job. First, `max_qp` caps the total number of Queue Pairs on the card, at 262,144. Second, `max_qp_wr` caps the depth of one send or receive queue, at 32,768. An application that asks for 100,000 outstanding work requests on one Queue Pair fails when it creates the queue. Depth is the number of slots in the queue. Third, `max_sge` caps how many memory pieces one Work Request can gather or scatter, at 30. Passing 32 Scatter-Gather Entries makes the local submission fail. Fourth, `max_cq` and `max_cqe` decide how many Queue Pairs can share one Completion Queue without overflowing its ring. A ring that overflows loses completions. The application then waits forever for an event that was dropped. Fifth, `max_mr` and `max_mr_size` cap the number and size of registered buffers. Sixth, `atomic_cap` says whether the card supports the hardware 64-bit Compare-and-Swap and Fetch-and-Add operations. These atomic operations let a remote machine update a number safely. Seventh, `state`, `phys_state` and `active_mtu` confirm that the link is ready and show the payload size that was agreed.

Here is an example of how a mismatch hides. Suppose one end has an active MTU of 4096 and its peer has 2048. If the setup asks for a 4096-byte path MTU, `ibv_modify_qp` fails the INIT to RTR step with `EINVAL`. EINVAL means an invalid argument, and here the invalid value is the MTU the peer cannot accept. The failure happens even though both ports report `PORT_ACTIVE`. So the status is healthy, but the two ends never agreed on one value. Reading the same fields on both hosts is the fastest way to catch this kind of mismatch.

A good habit is to write these seven values into a short report at the start of each job. Keep the queue depth and scatter-gather count next to them. If a later run fails, compare the report with the new adapter output. You will see at once whether the hardware changed, the firmware changed, or the configuration drifted.

---

### 3. Protection Domains, memory registration, keys and MTT math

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

### 3.2 MTT page-table scaling math and NIC cache thrashing

Even when registration succeeds, pinning tens of gigabytes of 4 KiB pages can quietly slow multi-node training. Each pinned page needs an 8-byte physical address entry in the HCA Memory Translation Table. The table grows with the number of pages. So the page size you choose decides how big it gets.

```text
Memory Translation Table (MTT) scaling math:
  Number of pinned pages = ceil(Buffer_Bytes / Page_Size_Bytes)
  MTT_Table_Bytes        = Number of pinned pages * 8 bytes (64-bit entry)

  Case 1: 64 KiB (65,536 B = 0x00010000) DMA buffer on 4 KiB (4,096 B) pages:
    65,536 / 4,096 = 16 pinned pages -> 16 x 8 B = 128 bytes of MTT entries

  Case 2: 1 GiB (1,073,741,824 B) tensor buffer on 4 KiB (4,096 B) pages:
    1,073,741,824 / 4,096 = 262,144 pinned pages -> 262,144 x 8 B = 2,097,152 bytes (2 MiB of MTT entries per GiB)

  Case 3: 1 GiB (1,073,741,824 B) tensor buffer on 2 MiB (2,097,152 B) hugepages:
    1,073,741,824 / 2,097,152 = 512 pinned hugepages -> 512 x 8 B = 4,096 bytes (4 KiB of MTT entries per GiB, a 512x reduction)
```

Case 1 is the small case. It shows the formula on a buffer of a few pages. Case 2 needs 262,144 pinned pages for one GiB of 4 KiB pages, which is 2 MiB of table. Case 3 covers the same GiB with 2 MiB hugepages. That needs only 512 entries, which is 4,096 bytes. That is the 512x reduction.

The reduction matters for tail latency. ConnectX cards keep hot MTT entries and Queue Pair contexts in a small, fast on-card memory cache. This cache is SRAM, which is fast memory that is small and costly. When a node registers tens of gigabytes of fragmented 4 KiB pages, the table overflows that cache. Each miss then forces the card to fetch a translation across PCIe before it can DMA the payload. Large hugepages and a reused pool of pre-registered buffers remove both the registration delay and most of the cache misses.

Size the buffer pool before the job starts, and write the sizes down. If the pool is too small, the application registers memory on the hot path. That is the slow path the pool was meant to avoid. If the pool is too large, it uses up the locked-memory budget the container was given. Both problems show up at the same limit, the memlock limit. Check that limit whenever registration gets slower than you expect.

### 3.3 Protection Domain and Memory Region failure semantics

When an application breaks Protection Domain isolation, key permissions or registered address bounds, the hardware stops the transfer at once. The table shows where each violation is caught and which completion status is written.

| Violation | Where it is detected | Completion status (`ibv_wc_status`) | Root cause |
|---|---|---|---|
| Local PD mismatch | Local HCA, before the wire | `IBV_WC_LOC_PROT_ERR` | The QP belongs to Protection Domain A, but the SGE uses an `lkey` from Protection Domain B |
| Local out-of-bounds or invalid `lkey` | Local HCA, before the wire | `IBV_WC_LOC_PROT_ERR` or `IBV_WC_LOC_LEN_ERR` | The SGE `addr + length` goes past the registered MR, or the MR was deregistered (`ibv_dereg_mr`) while a WQE was still in flight |
| Remote invalid `rkey`, missing flag or out-of-bounds | Remote HCA, when it reads the incoming RETH header. It returns a NAK (AETH) to the initiator | `IBV_WC_REM_ACCESS_ERR` on the initiator's CQ | The initiator used a stale or wrong `rkey`, went past the buffer (for example `32,768 + 65,536 > 65,536`), or targeted an MR without `IBV_ACCESS_REMOTE_WRITE` or `IBV_ACCESS_REMOTE_READ` |

The first two rows fail on the local side, before anything leaves the host. The last row fails on the remote side, and the error shows up on the initiator's Completion Queue. Read the status name first. It tells you which side to debug. The card writes the status at the moment it finds the problem, so it is more exact than any later message. Many applications turn the status into a generic error string, and that throws away the detail that points at the right side. Keep the raw status name in your logs.

A quick test separates the two sides. If one host can register memory and post a local loopback transfer, but the cross-host transfer fails with a remote status, look at the remote key, the access flags or the bounds on the peer. If even the local transfer fails, start with your own Protection Domain and key.

---

### 4. Work requests, SGEs, operation types and transport services

You can post RDMA operations without knowing about completion signaling or receive-queue refill. If you skip those, you risk one of two failures. The send queue can overflow silently. Or the receiver can run out of receive buffers and fail with a receiver-not-ready error. Match the flags, the verb and the transport type to the pattern your job uses. A wrong match often runs for hours before it fails, which is why these bugs are hard to catch.

### 4.1 Work Requests, Work Queue Elements and Scatter-Gather Entries

Your application sends work by building a Work Request, `struct ibv_send_wr` or `struct ibv_recv_wr`. It passes that structure to `ibv_post_send` or `ibv_post_recv`. The user-space provider turns it into a hardware Work Queue Element (WQE) in the Queue Pair ring, then rings the doorbell. Think of the Work Request as a form. The WQE is the same form in the card's own language. The doorbell is the bell that says a new form is waiting.

Each Work Request has four key fields.

First, `wr_id` is a 64-bit tag that you choose, such as `1042`. The card copies it into the matching completion. It is how you match a finished completion to the request that caused it.

Second, `opcode` picks the operation. The options are `IBV_WR_SEND`, `IBV_WR_RDMA_WRITE`, `IBV_WR_RDMA_WRITE_WITH_IMM`, `IBV_WR_RDMA_READ`, `IBV_WR_ATOMIC_CMP_AND_SWP` and `IBV_WR_ATOMIC_FETCH_AND_ADD`.

Third, `sg_list` and `num_sge` name an array of Scatter-Gather Entries, `struct ibv_sge`. Each entry holds a buffer address, a length and a local key. One Work Request can gather a header, a tensor chunk and some metadata from three separate buffers into one transfer. That avoids copying the pieces into one staging buffer first.

Fourth, `send_flags` control completions and inline data. `IBV_SEND_SIGNALED` asks for a Completion Queue Entry when the request finishes. Busy libraries post most sends unsignaled, and they signal only every 16th, 32nd or 64th request. An unsignaled request still moves data. It just produces no completion, so the cost of checking is paid now and then.

Reliable Connected queues complete work in strict first-in, first-out order. So a completion for request 64 proves that requests 1 to 63 also finished, and their send slots can be reused. Never post more than `max_qp_wr` unsignaled requests in a row. No completion would arrive to free the slots, so the send queue fills up silently. The application then keeps posting into a full ring with no error.

For tiny payloads, up to 64 or 256 bytes, `IBV_SEND_INLINE` copies the bytes into the WQE itself. That saves a separate DMA read. For a very small message, the fixed cost of that read is bigger than the message, so inline is faster.

Batching works the same way. The library posts a group of requests and rings the doorbell once for the group. Each ring is a trip across PCIe, so fewer rings means less overhead. The trade-off is latency. A request in a batch waits for the next ring, so batching suits throughput work more than the most latency-sensitive messages.

### 4.2 Two-sided Send and Receive vs one-sided RDMA Write, Read and Atomics

RDMA verbs fall into two families. Two-sided operations use a channel, and the remote CPU takes part. One-sided operations touch remote memory directly, and the remote CPU is not involved. This matters for hangs and for corrupted data. Suppose a burst arrives while the remote receive queue is empty. The remote card returns an RNR NAK. RNR means receiver not ready. A NAK is a negative acknowledgement, and it tells the sender to back off and retry.

| Operation | Remote receive WQE needed? | Remote CPU in the data path? | Wire headers (InfiniBand or RoCEv2) | Use case and operational risk |
|---|---|---|---|---|
| 1. Send and Receive (two-sided) | Yes. The remote peer must post `ibv_post_recv` before the packet arrives | Only to post the receive buffer and poll the receive CQE | BTH (12 B) + payload + ICRC (4 B) | Control messages, RPC headers and metadata. Risk: if the receive queue runs empty under a burst, the sender gets an RNR NAK and can end with `IBV_WC_RNR_RETRY_EXC_ERR` |
| 2. RDMA Write (one-sided push) | No. `WRITE_WITH_IMM` uses one receive WQE for a 32-bit immediate value | Zero. The remote CPU is silent unless told separately | First packet: BTH (12 B) + RETH (16 B) + payload + ICRC (4 B). Middle and last packets: BTH + payload + ICRC | Bulk gradient and activation streaming (NCCL ring and tree channels, `ib_write_bw`). Nuance: the initiator's local CQE proves the remote card acknowledged placement in memory. It does not prove the remote application noticed the data, unless there is an immediate value, a follow-up Send or a polled flag |
| 3. RDMA Read (one-sided pull) | No | Zero | Request: BTH (12 B) + RETH (16 B) + ICRC (4 B), 32 B in total. Response: BTH + AETH on first, last or only packets + payload + ICRC | Storage targets that pull data (NVMe over Fabrics, NFS over RDMA), and KV-cache or parameter pulls |
| 4. Atomics (CAS and FAA) | No | Zero | Request: BTH (12 B) + AtomicETH (28 B) + ICRC (4 B). Response: BTH + AtomicAckETH + ICRC | Distributed locks, queue-tail pointers and barrier counters. Needs 64-bit alignment and `atomic_cap: ATOMIC_HCA` |

The nuance in the RDMA Write row is the key point. A local completion does not mean the remote program has seen the data. Two-sided Send avoids that gap, because the receiver posted a buffer and gets its own completion. One-sided Write is faster and quieter, and that quiet is what makes it easy to misread.

Think of it as delivery. A two-sided Send is a courier who waits for someone to sign. A one-sided Write is a drop into a locker. It is fast, but the owner only learns about it from a text. The immediate value, the follow-up Send or the polled flag is that text.

### 4.3 Tracing the 13-step RDMA Write and 11-step RDMA Read CM sessions

Before one-sided packets can cross the fabric, the two ends must set up a Queue Pair connection and swap the target memory details. Those details are the remote address and the remote key. A Connection Manager (CM) session does this in three phases: a handshake, the data exchange, and teardown.

An RDMA Write session has 13 messages. The three-step handshake connects the Queue Pairs. The six-step data exchange sends the transfer size and address, then the memory region details, then the payload. Teardown takes the last four steps. Only one of the six data steps moves the payload itself. The others are setup messages.

An RDMA Read session has 11 steps. The client sends the transfer size, the remote address and the memory region details in one RDMA Read Request. The server answers with the data. Because the request carries everything at once, the data exchange is shorter.

```text
RDMA Connection Manager (CM) session sequences:

1. 13-step RDMA Write session (3 handshake + 6 RDMA Write + 4 teardown):
   Phase 1, CM handshake (3 steps):
     Step 1 (Client -> Server): CM connect request with client QPN
     Step 2 (Server -> Client): CM connect reply with server QPN
     Step 3 (Client -> Server): CM ready to use (connection established)
   Phase 2, RDMA Write exchange (6 steps):
     Step 4 (Client -> Server): Transfer size and remote address information
     Step 5 (Server -> Client): Acknowledgement
     Step 6 (Client -> Server): Memory region information
     Step 7 (Server -> Client): Acknowledgement
     Step 8 (Client -> Server): Data (one-sided RDMA Write payload pushed to server memory)
     Step 9 (Server -> Client): Acknowledgement
   Phase 3, CM teardown (4 steps):
     Step 10 (Client -> Server): CM disconnect request with server QPN
     Step 11 (Server -> Client): CM disconnect reply
     Step 12 (Client -> Server): CM disconnect request with client QPN
     Step 13 (Server -> Client): CM disconnect reply

2. 11-step RDMA Read session (3 handshake + 4 RDMA Read + 4 teardown):
   Phase 1, CM handshake (3 steps):
     Step 1 (Client -> Server): CM connect request with client QPN
     Step 2 (Server -> Client): CM connect reply with server QPN
     Step 3 (Client -> Server): CM ready to use (connection established)
   Phase 2, RDMA Read exchange (4 steps):
     Step 4 (Client -> Server): Transfer size, remote address and memory region information (RDMA READ Request, BTH opcode 12 + RETH)
     Step 5 (Server -> Client): Acknowledgement
     Step 6 (Server -> Client): Data (RDMA READ Response, BTH opcode 13/14/15/16 carrying the payload back)
     Step 7 (Client -> Server): Acknowledgement
   Phase 3, CM teardown (4 steps):
     Step 8  (Client -> Server): CM disconnect request with server QPN
     Step 9  (Server -> Client): CM disconnect reply
     Step 10 (Server -> Client): CM disconnect request with client QPN
     Step 11 (Client -> Server): CM disconnect reply
```

Match each numbered step to your packet capture. Read from the end of the capture, not the start. The last message that arrived shows how far the session got. The step after it is the one that never happened. If a Write session reaches the acknowledgement at step 9 and the teardown never starts, the data arrived but the close was not clean. That is a smaller problem than a session that stops at step 4, where the server never saw the transfer request.

### 4.4 Transport service types and Queue Pair scaling math

When you create a Queue Pair, you pick a transport service. It sets reliability, ordering, the verbs you may use and how far the design scales. A full mesh of Reliable Connected Queue Pairs for an all-to-all job on a large GPU cluster grows as the square of the cluster size. Full mesh means every rank holds a dedicated Queue Pair to every other rank. That load thrashes the NIC's SRAM cache.

| Transport | Full name | Connection model | Reliable (ACK and retry)? | Ordered? | Verbs | QPs per rank for N peers |
|---|---|---|---|---|---|---|
| RC | Reliable Connected | One dedicated peer QP per local QP | Yes (PSN, and AETH ACK or NAK) | Yes | Send and Recv, RDMA Write, RDMA Read, Atomics | N - 1 (O(N^2) across the cluster) |
| UC | Unreliable Connected | One dedicated peer QP. No ACK or retransmission | No. Corrupt or lost packets are dropped silently | Yes | Send and Recv, RDMA Write (no Read or Atomics) | N - 1 (O(N^2) across the cluster) |
| UD | Unreliable Datagram | Connectionless. Each WQE is addressed with an Address Handle (AH) | No | No | Send and Recv only (up to 1 MTU of payload, plus a 40-byte GRH) | 1. One QP reaches any peer, and it supports multicast |
| DC | Dynamic Connected (an NVIDIA or Mellanox extension) | Reliable, and one-to-many. A DC Initiator (DCI) connects to any DC Target (DCT) on demand | Yes | Yes | Send and Recv, RDMA Write, RDMA Read, Atomics | O(1). A small pool of DCI QPs per process |

Read the table with one question in mind. What does each type give up to gain its scale? RC is the most reliable, but it needs a dedicated Queue Pair per peer. UD needs one Queue Pair, but it gives up reliability and ordering. DC keeps reliability and uses a small pool, but it depends on a vendor extension.

The example below applies the O(N^2) growth to a 128-node cluster. Doubling the nodes roughly quadruples the Queue Pairs.

```text
Worked O(N^2) RC Queue Pair scaling calculation:
  Cluster configuration:     128 GPU nodes x 8 GPUs per node = 1,024 total GPU ranks (N = 1,024)
  RC QPs per GPU rank:       N - 1 = 1,024 - 1               = 1,023 RC QPs per rank
  RC QPs per 8-GPU node:     8 x 1,023                       = 8,184 RC QPs per node (vs mlx5_0 max_qp: 262144)
  Total cluster-wide RC QPs: 1,024 x 1,023                   = 1,047,552 RC QPs across the cluster
```

8,184 Queue Pairs per node is below the hard `max_qp` limit of 262,144 on one card. But the card's cache fills long before the hard limit. A large active Queue Pair count exhausts the on-card context cache. Throughput then drops from PCIe context fetches. So a count that looks safe on paper can still cause trouble.

Production libraries avoid the full-mesh explosion. They use ring and tree layouts, where each rank talks to only a few neighbors. For all-to-all Mixture-of-Experts traffic, they use Shared Receive Queues or Dynamic Connected transport. A Shared Receive Queue lets many Queue Pairs draw receive buffers from one pool. A Mixture-of-Experts layer is a model design where a router sends each token to a few expert sub-networks. Count the peers each rank really talks to, not the peers that exist. A ring talks to two neighbors, so it needs only a few Queue Pairs even on a large cluster.

---

### 5. Queue Pair state machine, completion queues and wire-level packet headers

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

| QP state | Valid next states | Required `ibv_modify_qp()` attributes | Behavior and failure signature |
|---|---|---|---|
| 1. RESET | INIT | None at creation | Queues are empty. Posting a send or receive is rejected. Going straight from RESET to RTS fails with `EINVAL` |
| 2. INIT | RTR, ERR, RESET | `port_num >= 1`, `pkey_index >= 0` (`0xFFFF` is the default P_Key), `qp_access_flags` | Receive requests can be posted now, but packets are not yet accepted from the wire |
| 3. RTR (ready to receive) | RTS, ERR, RESET | `path_mtu` (256, 512, 1024, 2048 or 4096), `dest_qp_num` (greater than 0), `rq_psn` (24-bit starting RX PSN), `ah_attr` (peer `dlid` or `dgid` with `sgid_index`, and `sl`) | Binds the QP to its peer and path. Fails with `Failed to modify QP to RTR` (`EINVAL`) if `requested_path_mtu` (4096) is above `local_active_mtu` (2048), or if the RoCEv2 GID index (`-x 2`) does not match the handshake (QPN `0x0000`) |
| 4. RTS (ready to send) | SQD, ERR, RESET | `sq_psn` (24-bit starting TX PSN), `timeout` (5-bit local ACK timer), `retry_cnt` (0 to 7), `rnr_retry` (0 to 7), `max_rd_atomic` | Full two-way Send and Receive, and one-sided Write, Read and Atomics, are active |
| 5. SQD (send queue drained) | RTS, ERR, RESET | Drain notification | Stops new sends while the work in flight finishes, so the path settings can change safely |
| 6. ERR (error state) | RESET | Set by the HCA automatically on a fatal WQE or retry failure | Stops transmission at once. Every queued WQE is flushed to the CQ with `IBV_WC_WR_FLUSH_ERR`. Move ERR to RESET, or destroy and recreate the QP, before reuse |

ERR is never a state you choose on purpose. The card enters it on a fatal failure. Think of it as a tripped breaker. You find out why it tripped, reset it, and only then try again. In practice, a fatal retry failure moves the Queue Pair into ERR. Every request behind the failed one is flushed. The application logs the first non-flush error, resets the Queue Pair, and rebuilds it through INIT, RTR and RTS. If the peer is still broken, the new connection fails the same way, with the same first error. That repetition tells you the fault is still on the far side, not in the restart.

### 5.2 Completion Queue semantics, busy polling vs events, and flush cascades

When an RDMA transfer fails in production, the logs often fill with hundreds of `IBV_WC_WR_FLUSH_ERR` lines. Operators then assume the whole fabric collapsed. That is almost never the case. The flood is a side effect of one failure. Knowing how completions and flushes work saves hours of wrong turns.

When the HCA finishes a signaled WQE, it writes a 64-byte Completion Queue Entry (CQE) into the Completion Queue by DMA. It also writes a CQE when a transport error occurs, even on an unsignaled WQE. The application must read the entries, or the ring fills and events are lost. There are two ways to read them.

Busy polling uses `ibv_poll_cq`. A thread spins in user space and checks the ring in host RAM. It wakes in under a microsecond and has steady 99th-percentile latency. NCCL proxy threads and `perftest` benchmarks busy-poll by default, which keeps one CPU core at 100 percent. The cost is CPU time. The gain is an almost immediate wake-up.

Event-driven completion uses `ibv_req_notify_cq` and `ibv_get_cq_event`. The application arms the Completion Queue and sleeps until the card raises an MSI-X interrupt. MSI-X is the interrupt method that lets a device signal a specific CPU. Event mode saves CPU during idle time, but the wake-up costs 5 to 15 microseconds. Storage and RPC engines often use hybrid polling. They spin briefly, then arm the interrupt. That catches the quick reply without the full wake-up cost.

Suppose a transfer fails mid-job, and the log fills with flush errors. Here is a captured sequence of five completions from `ibv_poll_cq`.

```text
wr_id=1042  status=IBV_WC_SUCCESS          opcode=RDMA_WRITE
wr_id=1043  status=IBV_WC_RETRY_EXC_ERR    opcode=RDMA_WRITE   vendor_err=0x81
wr_id=1044  status=IBV_WC_WR_FLUSH_ERR     opcode=RDMA_WRITE
wr_id=1045  status=IBV_WC_WR_FLUSH_ERR     opcode=SEND
wr_id=1046  status=IBV_WC_WR_FLUSH_ERR     opcode=SEND
```

Why do 1044, 1045 and 1046 all show `IBV_WC_WR_FLUSH_ERR`? Because 1043 is the root cause. The local card sent the RDMA Write for 1043. It used all 7 hardware retry attempts without a valid ACK from the peer. It then reported `IBV_WC_RETRY_EXC_ERR` with vendor error `0x81`, which NCCL reports as error 12. Once 1043 failed, the card moved the Queue Pair into ERR and flushed every later request. So skip the flushed rows. Start with the first non-success, non-flush completion. That row tells the story. The rest is the queue draining.

The same rule applies at teardown. Never call `ibv_dereg_mr`, or free a buffer, while a Queue Pair can still DMA into it. That is like pulling a rug out from under a moving car. Follow this order.

```text
Nine-step RDMA resource lifecycle and safe teardown order:
  1. Open and query device (ibv_open_device, ibv_query_device)
  2. Allocate PD and CQ    (ibv_alloc_pd, ibv_create_cq)
  3. Register memory       (ibv_reg_mr -> pins pages, programs MTT, issues lkey/rkey)
  4. Create QP             (ibv_create_qp in RESET state)
  5. Transition QP         (ibv_modify_qp: RESET -> INIT -> RTR -> RTS)
  6. Post work and poll    (ibv_post_send / ibv_post_recv, drain CQEs with ibv_poll_cq)
  7. Quiesce new work      (stop posting new WRs)
  8. Drain or flush work   (move the QP to ERR or RESET and consume all remaining CQEs)
  9. Destroy resources     (ibv_destroy_qp FIRST, then ibv_dereg_mr, then ibv_destroy_cq, then ibv_dealloc_pd)
```

Keep this order in a checklist beside the code. It is easy to get wrong under pressure. A common case is a job that crashes during shutdown after a failure. A thread frees a buffer the Queue Pair still points to. Following the order avoids that crash, and it drains the flush errors before the resources they name are gone.

### 5.3 Wire-level packet headers: BTH, RETH, AETH and ICRC

When endpoint logs do not explain a failure, engineers capture packets. They check sequence numbers, opcodes, virtual addresses and acknowledgement codes. Native InfiniBand and RoCEv2 on UDP port 4791 both carry the same InfiniBand transport headers. The headers are the envelope and the address label of each packet.

The Base Transport Header (BTH) is 12 bytes. It is in every RDMA packet. It holds the 8-bit opcode, the Solicited Event bit, the Migration Request bit, the pad count, the transport version, the 16-bit Partition Key, the 24-bit destination Queue Pair number, the Acknowledge Request bit and the 24-bit Packet Sequence Number. The card uses the sequence number to detect missing, duplicate or out-of-order packets. Read the opcode first. It names the operation.

The RDMA Extended Transport Header (RETH) is 16 bytes. It appears only on the first or only packet of an RDMA Write, and on an RDMA Read Request. It holds the 64-bit target virtual address, the 32-bit remote key and the 32-bit DMA length. Those three values are all the remote card needs to place the data. So the header appears once per message.

The ACK Extended Transport Header (AETH) is 4 bytes. It appears on RC acknowledge packets, and on the first, last or only packet of an RDMA Read Response. It holds an 8-bit syndrome, which is either a positive ACK with a credit count or a NAK reason. It also holds a 24-bit Message Sequence Number (MSN).

Every packet ends with a 4-byte Invariant CRC (ICRC). That is a checksum over the fields that do not change from the source card to the destination card. Routers may rewrite some fields in transit, such as the hop limit or the Ethernet addresses. A checksum over those fields would fail at every hop. So the invariant CRC skips them. A failed ICRC means the payload was damaged. The receiver drops the packet and does not acknowledge it.

Use the block below as a field guide. Find the opcode first. Then look up which extended header should follow.

```text
RDMA transport header layout and opcode reference:
  - BTH (12 bytes, every RDMA packet):
      Opcode (8 bits): 12 (0x0c) = RC RDMA READ Request | 14 (0x0e) = RC RDMA READ Response Middle
                       17 (0x11) = RC Acknowledge      
      Flags and version: SE (1 bit), MigReq (1 bit), PadCnt (2 bits), TVer (4 bits)
      P_Key (16 bits): default full-membership partition = 65535 (0xffff)
      Dest QP (24 bits): target Queue Pair on the receiver (for example 0x000fe1, 0x00007b, 0x000123)
      AckReq and PSN: AckReq (1 bit) + 24-bit Packet Sequence Number (0 to 0xffffff)
  - RETH (16 bytes, on RDMA WRITE First or Only, and on RDMA READ Request opcode 12):
      Virtual address (64 bits, 8 B, for example 0x00007ff9de5f4000) + rkey (32 bits, 4 B, for example 0x00207100) + DMA length (32 bits, 4 B, for example 65536 = 0x00010000)
  - AETH (4 bytes, on RC Acknowledge opcode 17 and RDMA READ Response First, Last or Only):
      Syndrome (8 bits): bits 6:5 == 00 for a positive ACK (syndrome 0), or a NAK for RNR, PSN sequence error, invalid request or remote access error
      MSN (24 bits): Message Sequence Number of the last completed WR (for example MSN 1)
  - ICRC (4 bytes): 32-bit end-to-end invariant CRC
```

The table decodes three captured packets with those headers. Start with the packet type, because it tells you how many bytes to expect. Then check the destination Queue Pair, the PSN and the Partition Key. Those three decide whether the packet belongs to your connection. A Partition Key mismatch usually means the two endpoints sit in different partitions. That is a configuration problem, not a transport fault.

| Captured packet | BTH (12 B) fields | Extended header (RETH or AETH) | Payload and ICRC (4 B) | Total transport bytes |
|---|---|---|---|---:|
| 1. RC RDMA READ Request | Opcode 12, SE false, MigReq true, Pad 0, TVer 0, P_Key 65535 (0xffff), Dest QP 0x000fe1, AckReq true, PSN 16548361 | RETH (16 B): VA `0x00007ff9de5f4000`, rkey `0x00207100`, DMA length 65536 (`0x00010000`) | 0 B payload, ICRC `0xb87e1cbc` | 32 B (12 + 16 + 0 + 4) |
| 2. RC RDMA READ Response Middle | Opcode 14, SE false, MigReq true, Pad 0, TVer 0, P_Key 65535 (0xffff), Dest QP 0x00007b, AckReq false, PSN 16543980 | None (0 B). Middle packets have no AETH | 1024 B payload, ICRC `0x5b522360` | 1040 B (12 + 0 + 1024 + 4) |
| 3. RC Acknowledge | Opcode 17, SE false, MigReq true, Pad 0, TVer 0, P_Key 65535 (0xffff), Dest QP 0x000123, AckReq false, PSN 2592248 | AETH (4 B): syndrome 0 (ACK, credit 0), MSN 1 | 0 B payload, ICRC `0x33e6e2af` | 20 B (12 + 4 + 0 + 4) |

The last column adds the header, payload and CRC bytes. Those totals help with bandwidth math. A response packet is mostly payload, so its overhead is small. An acknowledgement has almost no payload, so its overhead looks large. When a capture does not match the table, check the opcode first. A wrong opcode often explains every other mismatch in the capture.

### 5.4 What packet loss does to a Reliable Connected Queue Pair

A Reliable Connected Queue Pair treats any lost packet as a sequence error. The card first retransmits. Go-Back-N means the sender resends from the lost packet onward, so one drop costs more than one packet. The number of retries is set by `retry_cnt` in the RTS step (section 5.1). When the retries run out, the Queue Pair fails with `IBV_WC_RETRY_EXC_ERR`, and every request behind it is flushed. That is the flush pattern described in section 5.2.

So a Reliable Connected Queue Pair needs a path that almost never drops packets. When a retry error appears, check the path and the peer before you look at the application code.

---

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

#### Interview angles (part 6.23)

- "Draw the local and remote RDMA objects needed for a Reliable Connected path. Mark where buffer ownership changes in a two-sided Send versus a one-sided RDMA Write." Place the Protection Domain at the top of each end, with the Memory Region and the Queue Pair both hanging off it. Draw the Completion Queue beside them, serving one or more Queue Pairs, with the HCA in the middle. For a two-sided Send, the remote side must post a receive first. The buffer belongs to the remote card from that moment, and it returns to the application only when the receive completion arrives. For a one-sided RDMA Write, the remote receive queue is untouched. The initiator sends the remote virtual address and the remote key in the RETH header, and the remote card writes the payload into the remote Memory Region. The remote CPU does not know about the write unless it gets immediate data, a follow-up Send, or a polled flag.
- "After a VLAN or switch change, ping works and `ibstat` shows Active on every node. Yet jobs fail at connection setup with `Failed to modify QP to RTR`. How do you isolate the fault?" A ping only tests the kernel IP stack. The RTR failure means the Queue Pair reached INIT locally, and the verbs provider then rejected the remote path attributes. Compare `active_mtu` in `ibv_devinfo -v` on both ends and across every switch hop. Compare `show_gids` on both hosts, and confirm that both chose a GID with the same RoCE version, VLAN and netdev. Do not hard-code index 2 across tables that are ordered differently. On InfiniBand, also check Partition Key membership.
- "Why should a framework never call `ibv_reg_mr` per message, and how do you avoid Queue Pair cache thrashing on a 1,024-GPU cluster?" Registration asks the kernel to pin pages and writes the translations into the card. Doing it per message brings back the kernel cost that RDMA was built to avoid. Register a fixed pool of 2 MiB hugepage buffers at startup, which cuts the translation entries by 512 times. Return a buffer to the free list only after its completion has been consumed. At cluster scale, avoid a dedicated Reliable Connected Queue Pair to every peer. Use ring or tree neighbor channels, Shared Receive Queues, or Dynamic Connected transport.

### Hands-on lab

This lab was not run on live hardware. Steps 1 and 2 need no RDMA card. They use paper arithmetic and captured values from this chapter. Step 3 needs a host with an RDMA card, and its commands are marked (untested here).

#### Step 1: Work the arithmetic by hand

Work exercises 1, 2, 4, 5 and 6 below with a pencil and the values in this chapter. Check each answer against the sections named in the exercise.

#### Step 2: Read a completion stream

Work exercise 3. Read the completion list from the top. Find the first status that is neither success nor flush error. Write down its status, its vendor error, the flushed list and the fault domain.

#### Step 3: Check a live host (untested here)

On one node that has an RDMA card, run the first two command groups in section 2 of the commands above, in order. Then run `ulimit -l` in a new login session. Write down the device name, the state, the rate, the active MTU and the GID index. Keep the list with the job config. If a later run fails, compare the new values with this list.

#### Exercises

1. Start with the capability values in section 2.1. State the firmware version, vendor ID, part ID, queue limits and active MTU for `mlx5_0`. Then explain why `rc_pingpong` fails with `Failed to modify QP to RTR` (EINVAL) when the requested path MTU is 4096 and the peer's active MTU is 2048.
2. Work the page-table scaling and the locked-memory gate from section 3. For each of the three buffer cases below, calculate the number of pinned pages and the size of the 8-byte MTT table in bytes. Then explain why registering 131,072 bytes fails when `ulimit -l` is 65,536 bytes. Write the two lines for `/etc/security/limits.conf` that fix it.
3. Take the five-entry completion stream below and find the root-cause `wr_id`. Name its status, its vendor error, the flushed list and the fault domain. Then explain how the fix would change if that request had reported `IBV_WC_RNR_RETRY_EXC_ERR`, `IBV_WC_LOC_PROT_ERR` or `IBV_WC_REM_ACCESS_ERR` instead.
4. Compare the two Connection Manager sessions from section 4.3. List the three phases of the RDMA Write session and of the RDMA Read session, with the step counts for each phase. Explain why the RDMA Write exchange has 6 transfer steps and the RDMA Read exchange has 4.
5. Decode the three captured packets in section 5.3. For each one, add up the header, payload and CRC bytes to get the transport frame size. Then decode the opcode, the Queue Pair number and the PSN of each packet.
6. Work the cluster-wide scaling numbers for the 128-node cluster in section 4.4. Compute the total ranks, then the RC Queue Pair count per rank, per node and cluster-wide. Then check the line-rate utilization and the message rate in the benchmark output below. Note the unit check in the answer key below.

```text
Exercise input values from this chapter:
  - Ex 1 (rc_pingpong):  LID 0x000c, QPN 0x00012a, PSN 0x3a1f2e -> LID 0x0051, QPN 0x0000e3, PSN 0x0091ab
                         path_mtu = 4096, peer active_mtu = 2048
  - Ex 2 (MTT and ulimit): (a) 65,536 B (64 KiB) on 4,096 B pages
                           (b) 1 GiB (1,073,741,824 B) on 4,096 B pages
                           (c) 1 GiB on 2 MiB (2,097,152 B) hugepages
                           Registration test: 131,072 B buffer when ulimit -l = 65,536 B
  - Ex 3 (completion stream):
      wr_id=1042  IBV_WC_SUCCESS          RDMA_WRITE  vendor_err 0x00
      wr_id=1043  IBV_WC_RETRY_EXC_ERR    RDMA_WRITE  vendor_err 0x81
      wr_id=1044  IBV_WC_WR_FLUSH_ERR     RDMA_WRITE  vendor_err 0x00
      wr_id=1045  IBV_WC_WR_FLUSH_ERR     SEND        vendor_err 0x00
      wr_id=1046  IBV_WC_WR_FLUSH_ERR     SEND        vendor_err 0x00
  - Ex 4 (CM sessions): RDMA Write, 13 steps (steps 4 to 9 transfer data and setup)
                        RDMA Read, 11 steps (steps 4 to 7 transfer data and setup)
  - Ex 5 (wire packets): (a) RC RDMA READ Request: opcode 12, P_Key 65535, Dest QP 0x000fe1, PSN 16548361,
                             RETH VA 0x00007ff9de5f4000, rkey 0x00207100, DMA length 65536, ICRC 0xb87e1cbc
                         (b) RC RDMA READ Response Middle: opcode 14, Dest QP 0x00007b, PSN 16543980,
                             1,024 B payload, ICRC 0x5b522360
                         (c) RC Acknowledge: opcode 17, Dest QP 0x000123, PSN 2592248, AETH syndrome 0 (ACK), MSN 1,
                             ICRC 0x33e6e2af
  - Ex 6 (scale and benchmark): 128 nodes x 8 GPUs per node = 1,024 ranks
                                ib_write_bw: 65,536 B messages, 5,000 iterations, TX depth 128
                                23,450.5 MB/sec average, 23,500.2 MB/sec peak, 0.375208 Mpps on a 200 Gbps HDR link
```

Answer key notes for the exercises:

- Ex 2: 65,536 / 4,096 = 16 pages, and 16 x 8 = 128 bytes. 1 GiB / 4,096 = 262,144 pages, and 262,144 x 8 = 2,097,152 bytes (2 MiB). 1 GiB / 2 MiB = 512 pages, and 512 x 8 = 4,096 bytes.
- Ex 4: the RDMA Write exchange carries the transfer size, the address, the region details and the payload, each with an acknowledgement. The RDMA Read exchange puts the size, address and region in one request, so it needs fewer steps.
- Ex 5: 12 + 16 + 0 + 4 = 32 bytes for the Read Request. 12 + 0 + 1,024 + 4 = 1,040 bytes for the Response Middle. 12 + 4 + 0 + 4 = 20 bytes for the Acknowledge.
- Ex 6: 1,024 x 1,023 = 1,047,552 cluster-wide RC Queue Pairs. The message rate is 23,450.5 MB/sec divided by 65,536 bytes, which gives 375,208 messages per second, or 0.375208 Mpps, if MB means 2^20 bytes. The line-rate check needs the same unit. A 200 Gbps link is 23,841.9 in 2^20 bytes per second, so the average is about 98.4 percent of line rate. Dividing by 25,000 gives 93.8 percent, but that mixes decimal and binary units. Check how your perftest version counts MB before you quote a percentage.

---

### Checkpoint questions (20)

<details>
<summary>**1. Why does standard Linux TCP/IP networking bottleneck a 100 Gbps to 400 Gbps GPU cluster even when the NIC hardware is rated for line rate?**</summary>

Every socket send and receive needs a system call from user space into the kernel, a change of CPU privilege, and a buffer copy between user space and kernel socket buffers. The CPU also runs software TCP header and checksum work on transmit, and it handles hardware interrupts on receive. At 100 to 400 Gbps, millions of packets per second can pin host CPU cores at 100 percent kernel system time. That overhead capped one 100 Gbps ConnectX-5 cluster at around 30 Gbps and added tens of microseconds of tail-latency jitter.
</details>

<details>
<summary>**2. Does RDMA eliminate the operating system kernel completely? Explain the difference between the RDMA control path and data path.**</summary>

No. RDMA removes the kernel from the per-message data path, not from the whole system. The control path still goes through the Linux kernel, via `/dev/infiniband/uverbsN`. There the kernel opens the device context, allocates Protection Domains, pins virtual pages in physical RAM, and moves Queue Pairs through RESET, INIT, RTR, and RTS. Once the connection is up, the data path uses memory-mapped doorbells in user space and hardware DMA. Packets then flow without system calls, context switches, or kernel buffer copies.
</details>

<details>
<summary>**3. How does a single slow worker affect job completion time when 100 parallel tasks are compared with 10 serial tasks?**</summary>

Job completion time is set by the slowest worker when tasks synchronize at a barrier. The block below compares the serial and parallel runs:

```text
Serial vs parallel job completion time:
  - Serial (n = 10 tasks):     9 tasks x 1 ms + 1 task x 1 s (1,000 ms) = 1.010 seconds total JCT
  - Parallel (100 threads):    99 threads finish in 1 ms (< 100 ms), 1 thread takes 1 s -> 99 threads wait 999 ms at barrier, pinning JCT at 1 second
```
</details>

<details>
<summary>**4. What are the five node-local RDMA architectural layers from the application down to the physical wire?**</summary>

1. Application or collective library: generates work requests in NCCL, MPI, or UCX.
2. Verbs API: exposes standard queue, memory, and completion verbs through `libibverbs`.
3. RDMA driver: manages work queues and virtual-to-physical MTT address translation in `mlx5_ib`, `ib_uverbs`, and `ib_core`.
4. RDMA NIC or Host Channel Adapter: executes DMA, packetization, PSN sequencing, and hardware ACK and NAK reliability.
5. Physical wire: carries InfiniBand or Ethernet frames across copper or optical media.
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
<summary>**6. In the annotated mlx5_0 capability output, what do the six primary hardware limits tell an infrastructure architect?**</summary>

The six limits below show you what the adapter can take, and what it cannot:

```text
Annotated ibv_devinfo -v -d mlx5_0 Capability Limits:
  - max_qp:     262144         -> Maximum Queue Pairs supported on mlx5_0
  - max_qp_wr:  32768          -> Maximum Work Requests per QP queue (requesting 100,000 fails allocation)
  - max_sge:    30             -> Maximum Scatter-Gather Entries per Work Request
  - max_cqe:    4194303        -> Maximum entries per Completion Queue (with max_cq: 16777216)
  - atomic_cap: ATOMIC_HCA (1) -> Hardware supports 64-bit RDMA Atomic operations (CAS / FAA)
  - active_mtu: 4096 (5)       -> Negotiated payload MTU (must be >= requested_path_mtu on all hops or INIT -> RTR fails)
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
<summary>**9. Calculate the number of pinned pages and 8-byte MTT table footprint for a 1 GiB Memory Region using 4 KiB pages versus 2 MiB hugepages. Why does this affect tail latency?**</summary>

You can work the 1 GiB example two ways. With 4 KiB pages, the Memory Region needs 262,144 pinned pages, and 262,144 pages at 8 bytes each comes to 2 MiB of table. With 2 MiB hugepages, it needs only 512 pages, and the table shrinks to 4 KiB, a 512x reduction. The block below shows the arithmetic:

```text
1 GiB (1,073,741,824 B) Memory Region MTT Footprint Comparison:
  - With 4 KiB (4,096 B) pages:     1,073,741,824 / 4,096     = 262,144 pages x 8 B = 2,097,152 bytes (2 MiB of MTT entries per GiB)
  - With 2 MiB (2,097,152 B) pages: 1,073,741,824 / 2,097,152 =     512 pages x 8 B =     4,096 bytes (4 KiB of MTT entries per GiB -> 512x reduction)
```

Tail latency suffers because hundreds of thousands of MTT entries overflow the HCA on-chip SRAM cache. When that happens, the NIC must fetch page-table translations across the PCIe bus before it can run the payload DMA.
</details>

<details>
<summary>**10. What is the difference between a Work Request, a Work Queue Element, and a Scatter-Gather Entry?**</summary>

A Work Request is the user-space C structure you pass to `ibv_post_send` or `ibv_post_recv`. The provider driver turns it into a hardware Work Queue Element, a descriptor placed in the Queue Pair ring buffer, and then rings the HCA doorbell. Inside the Work Request, each Scatter-Gather Entry describes one contiguous registered memory segment by address, length, and local key. That lets one request gather or scatter up to 30 discontiguous buffers in a single hardware DMA operation.
</details>

<details>
<summary>**11. Contrast two-sided Send and Receive operations with one-sided RDMA Write and RDMA Read operations. What does a local RDMA Write completion prove and not prove?**</summary>

Two-sided Send and Receive use channel semantics. The remote application must pre-post a Receive Work Request before the packet arrives, and the remote CPU gets a completion entry. One-sided RDMA Write and Read use memory semantics. The initiator names the remote virtual address and remote key in the 16-byte RETH header, and the remote HCA does the DMA directly, with no remote CPU involvement. On a Reliable Connected Queue Pair, the initiator's local completion proves that the remote HCA placed the data into remote memory. It does not prove the remote application noticed the data, unless you notify it through `RDMA_WRITE_WITH_IMM`, a follow-up Send, or a polled memory flag.
</details>

<details>
<summary>**12. Why do high-performance RDMA applications use unsignaled Work Requests, and what happens if they never post a signaled Work Request?**</summary>

Building and DMA-writing a 64-byte Completion Queue Entry, then polling it in user space, adds PCIe and CPU cost to every Work Request. Instead, the application signals only every 16th or 32nd request with `IBV_SEND_SIGNALED`, and it relies on FIFO Send Queue ordering. When the completion for request 32 arrives, requests 1 through 31 are guaranteed complete. If your application never posts a signaled request, no completions reclaim Send Queue slots. The Send Queue then overflows after `max_qp_wr` posts.
</details>

<details>
<summary>**13. Compare the four RDMA transport service types across connection model, reliability, supported verbs, and Queue Pair scaling.**</summary>

- RC (Reliable Connected): connects 1-to-1 with a dedicated peer Queue Pair, using hardware ACK, NAK, and retry. It supports Send, Receive, RDMA Write, RDMA Read, and Atomics, and it scales quadratically across a full mesh.
- UC (Unreliable Connected): connects 1-to-1 without ACK or retry. It supports Send, Receive, and RDMA Write only, and it also scales quadratically.
- UD (Unreliable Datagram): operates connectionlessly, 1-to-M, through per-message Address Handles, without reliability or ordering. It supports single-MTU Send and Receive, plus multicast, using just 1 Queue Pair per rank.
- DC (Dynamic Connected): connects 1-to-M reliably by letting a Dynamic Connected Initiator target any remote Dynamic Connected Target per burst. It supports all verbs, including Read and Atomics, while keeping initiator Queue Pair counts constant.
</details>

<details>
<summary>**14. In a 128-node cluster with 8 GPUs per node, how many Queue Pairs are required per rank, per node, and cluster-wide for a full-mesh RC design?**</summary>

The block below works the full-mesh RC math for 128 nodes:

```text
Full-Mesh RC Queue Pair Scaling (128 nodes x 8 GPUs/node):
  - Total GPU ranks (N):       128 x 8       = 1,024 ranks
  - RC QPs per rank (N - 1):   1,024 - 1     = 1,023 QPs
  - RC QPs per 8-GPU node:     8 x 1,023     = 8,184 QPs
  - Total cluster-wide RC QPs: 1,024 x 1,023 = 1,047,552 QPs
```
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

<details>
<summary>**18. Decode the fields and byte sizes of BTH, RETH, AETH, and ICRC in an RDMA READ Request, Response Middle, and RC Acknowledge.**</summary>

You can decode the three packets with the header layout below:

```text
Wire-Level RDMA Packet Header Breakdown:
  - BTH (12 B):  Opcode (8b), SE/MigReq/PadCnt/TVer (8b), P_Key (16b, 65535), Reserved (8b), Dest QP (24b), AckReq+Reserved (8b), PSN (24b)
  - Packet 1 (RC RDMA READ Request, opcode 12, Dest QP 0x000fe1, PSN 16548361):
      12 B BTH + 16 B RETH (VA 0x00007ff9de5f4000, rkey 0x00207100, DMA len 65536 / 0x00010000) + 4 B ICRC (0xb87e1cbc) = 32 bytes total
  - Packet 2 (RC RDMA READ Response Middle, opcode 14, Dest QP 0x00007b, PSN 16543980):
      12 B BTH + 1,024 B payload + 4 B ICRC (0x5b522360) = 1,040 bytes total (no RETH or AETH)
  - Packet 3 (RC Acknowledge, opcode 17, Dest QP 0x000123, PSN 2592248):
      12 B BTH + 4 B AETH (Syndrome 0 = Ack, MSN = 1) + 4 B ICRC (0x33e6e2af) = 20 bytes total
```
</details>

<details>
<summary>**19. How do ECN, Congestion Notification Packets, Priority Flow Control, and DCQCN interact to keep RoCEv2 Queue Pairs from hitting retry timeouts?**</summary>

DCQCN depends on three steps, and the switch thresholds must be ordered as `XON < ECN < XOFF`. First, when a switch egress queue crosses the ECN threshold, the switch sets the 2-bit IP ECN field to `11` and forwards the packet. Second, the destination NIC sees `ECN = 11` and sends a RoCEv2 Congestion Notification Packet back to the sender. That packet uses UDP port 4791, BTH opcode 129 (`0x81`), and `ECN = 01`, and it slows the offending Queue Pair's injection rate. Third, if a microburst still pushes the buffer past the XOFF threshold, the switch sends an upstream Layer 2 PFC pause frame, which halts transmission before any packet is dropped. Transmission resumes once the queue drains below XON, and a PFC Watchdog guards against circular pause storms.
</details>

<details>
<summary>**20. How do GUIDs, LIDs, GIDs, directed-route SMPs, and IPoIB link-layer addresses differ in InfiniBand?**</summary>

The block below lays out the InfiniBand addressing hierarchy and the two IPoIB modes, so you can compare them side by side:

```text
InfiniBand Addressing Hierarchy and IPoIB Modes:
  - GUID (64-bit):     Manufacturer-assigned hardware ID (NodeGUID, PortGUID, SystemImage GUID); identifies components, never used as routing header address
  - LID (16-bit):      Subnet-local forwarding address assigned by Subnet Manager (OpenSM/UFM): 1..0xBFFF unicast, 0xC000..0xFFFE multicast, 0xFFFF permissive
                       Supports up to 49,151 devices/subnet and 2^LMC consecutive LIDs per port for multipath routing
  - GID (128-bit):     IPv6-formatted global port address (0xFE80::/64 link-local + 64-bit PortGUID, 0xFEC0::/64 site-local, 0xFF00::/8 multicast) in 40-byte GRH
  - Directed-Route:    Used by Subnet Management Packets (SMPs) before LIDs exist, listing explicit switch port hops (hop count, hop pointer, D bit 0/1)
  - IPoIB (ib0):       Runs TCP/IP over InfiniBand using a 20-byte hardware address (Flags + QPN + GID; requires ip addr rather than 6-byte ifconfig)
                       Operates in datagram mode (UD, up to 4K MTU) or connected mode (RC/UC, up to 64K MTU via set connectedmode yes in BCM cmsh)
```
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
