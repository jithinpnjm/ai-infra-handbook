---
id: "tr-gpu-10"
title: "RoCEv2, PFC, ECN and DCQCN"
sidebar_label: "10. RoCEv2, PFC, ECN and DCQCN"
sidebar_position: 10
description: "How RoCEv2 carries RDMA over Ethernet: encapsulation, GID tables, DSCP trust, the congestion points of a Clos fabric, ECN, PFC, DCQCN, the PFC Watchdog, retransmission styles, and console troubleshooting cases."
---

# RoCEv2, PFC, ECN and DCQCN

Many GPU training clusters run their data traffic over Ethernet. The network between GPU servers has to move very large amounts of data without losing packets. It also has to stop one busy link from stalling every other job on the fabric. This chapter explains how RoCEv2 carries RDMA traffic over Ethernet, and how three congestion tools (ECN, PFC and DCQCN) keep that traffic moving.

The chapter has three parts. Part 6.24 covers the transport itself: the packet headers, the GID table and the way the fabric is built. Part 6.25 goes deep into the congestion tools. Part 6.26 covers the quality of service settings that tie the whole system together. The chapter ends with six console cases in the style of a live troubleshooting round.

## 6.24 RoCEv2 transport and congestion management

### Basics before you start

In simple words, this part explains how two GPU servers send data to each other over an Ethernet network, using RDMA. Each word below is used in the rest of the part.

- RDMA (Remote Direct Memory Access). A way for one machine to read or write another machine's memory directly. The remote CPU does not have to copy the data for it.
- Ethernet. The most common wired network standard. Data travels in frames.
- Switch. A network device that reads each packet's addresses and forwards it toward its destination.
- NIC (network interface card). The adapter in a server that connects it to the network. An NVIDIA ConnectX card is one example.
- Packet. One small unit of data on the network. A large message is cut into many packets.
- Header. The part at the front of a packet that holds the addresses and control fields. A packet can carry several headers, one inside another.
- IP address. The address that routers use to move a packet between networks.
- UDP (User Datagram Protocol). A simple transport protocol. It sends packets without setting up a connection first and without promising delivery.
- VLAN. A label on an Ethernet frame that splits one physical network into separate logical networks.
- Queue Pair (QP). The pair of send and receive queues that one RDMA connection uses on the NIC.
- GID (Global Identifier). An address entry in the NIC's table. RDMA uses the table to pick which address to use for a connection.
- Collective operation. A group operation, such as AllReduce, where many GPUs exchange data at the same time.
- Clos fabric. A network built in layers of switches, where every leaf switch connects to every spine switch. Most AI fabrics use this design.
- ECMP (Equal-Cost Multi-Path). A way for a switch to spread flows over several paths of equal cost. It picks a path by hashing packet fields.
- Elephant flow. A large, long-lived data transfer. Few flows carry most of the bytes.
- MTU (Maximum Transmission Unit). The largest packet size a link can carry. Jumbo frames use an MTU of 9000 bytes.

A tiny example makes this concrete. GPU server A sends one gradient buffer to GPU server B across a leaf switch. The NIC on server A wraps the data in RDMA, UDP and IP headers. The switch reads the IP and UDP headers to choose a path. The NIC on server B opens the headers and writes the data straight into the GPU memory it names.

A training job can look healthy on every GPU and still run slower than it should. The GPUs show full utilization, but the step time keeps creeping up. The GPUs are not the problem. They are waiting on the network. RoCEv2 is the transport that most Ethernet AI fabrics use to keep gradient, activation and weight buffers in sync at line rate. RDMA over Converged Ethernet is the name for running RDMA on Ethernet, and "version 2" is the routable form of it.

RoCEv2 works by encapsulation, which means wrapping one set of headers inside another. Think of it as putting a letter inside an envelope that the post office already knows how to route. It places InfiniBand transport headers inside connectionless UDP and IP frames, using UDP destination port 4791. Direct Memory Access then moves data straight between GPU or host memory and the ConnectX or BlueField network adapter. Because the transfer bypasses the server CPU and the operating system kernel, RoCEv2 scales to thousands of parallel collective sessions far better than TCP transports. A collective session is one group operation that many GPUs take part in at once.

Running a lossless RDMA transport on top of lossy Ethernet creates four ways for a training job to stall. Each one has its own symptom, and each one shows up in a different place in the logs and the switch counters. The rest of this part takes them one at a time, so you can learn to recognize each symptom before you reach for a fix.

The first is the straggler. In a synchronous collective such as AllReduce, every worker waits at a barrier for the slowest one. If one congested flow stalls for 1 second, every other GPU thread sits idle for 999 ms, and the job completion time collapses. A straggler does not have to be broken. It only has to be the one flow that the fabric happened to delay.

The second is a wrong Global Identifier index. It can break RDMA connections even when ICMP `ping` and SSH succeed over the kernel routing table. After a VLAN or interface change, a hard-coded GID index can bind one node to an untagged interface while its peer binds to a VLAN sub-interface. A GID index is a local table position discovered at boot, not a portable cluster identity. The ping works because the kernel uses its own routing table. The RDMA stack uses a different table, and the reboot reordered it.

The third is congestion inside the fabric. Elephant flows are large and long-lived. When several of them with low entropy collide, they congest six distinct points of a Clos fabric, even when the topology is 1:1 non-oversubscribed. Low entropy means the traffic looks the same to the hash, so the switch cannot spread it out. If a switch buffer then overflows and drops one packet on a fast link, classic Go-Back-N error recovery discards the entire in-flight window. The sender must retransmit hundreds of intact packets, which adds load at the worst possible moment.

The fourth is congestion thresholds set in the wrong order. Explicit Congestion Notification marks packets end to end, and the receiver returns a Congestion Notification Packet. That round trip takes time, so a queue protected only by ECN still loses packets under microbursts. Priority Flow Control prevents drops with hop-by-hop pause frames, but it freezes every flow that shares the traffic class, including flows from unrelated jobs. Without ordered DCQCN thresholds and a PFC Watchdog, a pause wave can deadlock the whole fabric. The order of the thresholds decides which mechanism reacts first, and getting that order wrong is an easy mistake to make.

The table below lists each failure mode with its mechanism and the evidence that shows it, so you can match a symptom to its cause.

| Operational failure mode | Mechanism and protocol identifiers | Quantitative impact and telemetry evidence |
|---|---|---|
| 1. Straggler amplification and JCT collapse | Synchronous collective barrier (`JCT = job end time - job start time`) across `AllReduce`, `AllGather`, `ReduceScatter`, `AllToAll` | If `99` of `100` flows finish in `1 ms` (`< 100 ms`), or `9` of `10` tasks take `1 ms` while `taskX` stalls for `1 second` (`1,000 ms`), serial `JCT = 1.010 seconds` (`1 s + 10 * 1 ms`) and parallel `JCT = 1.000 second` (`999 ms` barrier wait). Even a `1 in 1,000,000` slow event stalls every million-task step |
| 2. Wrong GID index selection | Local `show_gids` table index (`-x 1` vs `-x 2`) binding to `eth0` vs VLAN `eth0.100` or link-local `RoCEv1` (`fe80::`) | `ping` and SSH work, but `ib_write_bw -d mlx5_0 -x 2` fails with `Failed to modify QP to RTR`, or drops from `392 Gb/s` (`2.1 s`) to `156 Gb/s` (`8.2 s`) with `24` `IBV_WC_RETRY_EXC_ERR` completions |
| 3. Clos incast and Go-Back-N amplification | `6` Clos congestion points plus classic `Go-Back-N` vs `Selective Repeat` on a `400 Gbps` link with `20.48 us` RTT (`1 MB` BDP = `250` packets of `4096 B`) | Dropping `1` packet forces `Go-Back-N` to discard and retransmit all `250` in-flight packets (`250x` retransmission amplification vs `1` packet under `Selective Repeat`) |
| 4. Misordered DCQCN, PFC storms and head-of-line blocking | `ECN` plus `CNP` (`IB BTH` opcode `129` / `0x81`) vs `PFC` (EtherType `0x8808`, opcode `0x0101`, MAC `01:80:c2:00:00:01`, `65,535` quanta) | Pauses all flows in Traffic Class `3` (`HoL` blocking) or cascades into a fabric-wide `PFC storm` unless `DCQCN` (`XON < ECN < XOFF`), `PFC Watchdog` (`Detection`, `Mitigation`, `Restoration`), `SFC` (`IEEE 802.1Qdw`), or `CSIG` (`draft-ravi-ippm-csig-01`) are active |

Each row pairs a failure with the evidence that reveals it. If your job shows one of these symptoms, you can start with its row. When you are unsure which row fits, read the evidence column first, because it names the counter or message you can check in a minute.

### Prerequisites and outcomes

Suppose a colleague asks you why ping works but the RDMA job will not start. Before you can answer, you need the groundwork in this section.

Before you start, you should understand Ethernet architecture and Clos fabric topologies for AI. You should also know the RDMA basics: Verbs, Queue Pairs, Memory Regions and Completion Queues. Verbs is the programming interface for RDMA. A Memory Region is a block of memory that the NIC has registered for remote access. A Completion Queue is where the NIC reports that an operation has finished. You will need to read IPv4 and IPv6 headers, UDP ports and IEEE 802.1Q VLAN tagging without trouble. IEEE 802.1Q is the standard for tagging Ethernet frames with a VLAN number. You should also be comfortable with the Linux commands `ip` and `ethtool` and with the `rdma-core` package. The `rdma-core` package is the set of user-space RDMA libraries and tools that the commands in this part depend on.

This part moves from the wire format to the fabric. It starts with how RoCEv1, RoCEv2 and iWARP differ on the wire. Then it shows how the GID table decides which address an RDMA connection really uses. To audit that table on a host, you read it with `show_gids` and `ibv_devinfo` on both ends, because the two tools show the same entries from different angles. From there it covers the six congestion points in a Clos fabric and how ECN, PFC and DCQCN respond to them. It then compares the retransmission strategies and the newer signaling standards. It ends with a five-layer ladder for isolating a fault without touching live switch settings. Each section builds on the one before it, so read them in order the first time through.

### 1. RoCEv1 vs RoCEv2 encapsulation, wire headers and RDMA session flows

Suppose you try to carry early RDMA traffic across a Layer 3 leaf-spine boundary. Layer 3 means the IP routing layer. The packets either fail to route or suffer from static hash polarization. Hash polarization means every switch makes the same hash choice, so traffic piles onto one path. Layer 2 domains cannot be routed, and they cannot scale beyond a single pod without broadcast storms. A broadcast storm is a flood of copies of one frame that clogs the network. RoCEv2 solves this by replacing the InfiniBand network layer with standard UDP and IP headers. That encapsulation lets RDMA cross Layer 3 routers and helps switches balance elephant flows.

#### 1.1 Comparing InfiniBand, RoCEv1, RoCEv2 and iWARP

When a collective communication library such as NCCL, RCCL, Gloo or OpenUCX starts a transfer, it posts a Work Queue Element through the Verbs API. A Work Queue Element is a structure that points to a registered, pinned memory buffer. Pinned memory is memory that the operating system is not allowed to move. The RDMA driver places that work request onto a Send Queue, a Receive Queue or a Completion Queue. From there, the RDMA NIC handles segmentation and reliability in hardware. Segmentation means cutting a large message into packets that fit the link. The NIC does this across four transport variants.

Native InfiniBand is governed by the InfiniBand Trade Association. It supports SDR, DDR, QDR, FDR, EDR, HDR, NDR and XDR link rates. Its link layer uses credit-based flow control, which makes it inherently lossless. It also relies on per-packet Adaptive Routing and a centralized Subnet Manager, such as OpenSM or UFM. Its framing wraps the payload in a Local Routing Header, an optional Global Routing Header, a Base Transport Header, an Invariant CRC and a Variant CRC. A CRC is a checksum that detects corrupted data. Each of those headers has one job, and reading them in order is a good way to learn the format.

RoCEv1 is also standardized by the InfiniBand Trade Association, and it runs directly over Layer 2 Ethernet. It swaps the InfiniBand Local Routing Header for an Ethernet II header that uses EtherType 0x8915. It keeps the 40-byte InfiniBand Global Routing Header and the 12-byte Base Transport Header. Because RoCEv1 has no IP header, it stays inside a single Layer 2 broadcast domain and cannot cross Layer 3 routers. That single limit is why RoCEv1 is rare in modern leaf-spine fabrics.

RoCEv2 replaces the 40-byte InfiniBand Global Routing Header with standard IPv4 or IPv6 headers and an 8-byte UDP header. The UDP destination port is fixed at 4791. That tells the receiver that an InfiniBand Base Transport Header follows immediately. The sender also hashes the Queue Pair state into the UDP source port. Here is why that matters. A switch that hashes on the five-tuple sees the source port as one of the fields it can use to split traffic. The five-tuple is the set of fields a switch hashes to choose a path: source and destination address, source and destination port, and protocol. If every RoCEv2 flow used the same fixed source port, that field would add no variety, and the hash would collapse. Deriving the source port from the Queue Pair means each connection carries its own value. The switches then get some variety to work with, even though the destination port never changes. That gives the switches 5-tuple ECMP entropy, which spreads flows across equal-cost paths in routed leaf-spine and super-spine fabrics. Entropy here means the amount of variety in the hashed fields. A fourth option, iWARP, carries RDMA over connection-oriented TCP/IP. That extra state adds latency, and it sees little adoption in GPU training clusters.

```mermaid
flowchart LR
    ETH["Ethernet L2 Header<br/>(14B + 4B VLAN opt)"] --> IP["IPv4 (20B) or IPv6 (40B)<br/>DSCP 26 + 2-bit ECN"]
    IP --> UDP["UDP Header (8B)<br/>Src: QP Hash, Dst: 4791"]
    UDP --> BTH["IB BTH (12B)<br/>Opcode, Dest QP, PSN"]
    BTH --> EXT["Optional RETH (16B)<br/>or AETH (4B)"]
    EXT --> PAY["IB Payload<br/>(e.g., 1024B or 4096B)"]
    PAY --> CRC["ICRC (4B) +<br/>Eth FCS (4B)"]
```

Read the diagram as a stack of envelopes. The outermost envelope is the one that switches read first. The innermost envelope is the one that the receiving NIC opens. The Ethernet and IP layers are what the network uses to move the packet. The UDP layer tells the receiver that RDMA follows. The BTH and the extended headers tell the NIC what to do with the payload.

The table below compares the four variants layer by layer, so you can see which header each one adds or replaces.

| Header or trailer layer | InfiniBand (native, HDR 200 Gbps about 25 GB/s, NDR 400 Gbps about 50 GB/s) | RoCEv1 (L2 Ethernet, 0x8915) | RoCEv2 (UDP/IPv4, port 4791) | RoCEv2 (UDP/IPv6, port 4791) | Key fields and operational role |
|---|---|---|---|---|---|
| Data link (L2) | IB LRH (8 B) | Ethernet II (14 B, EtherType 0x8915, plus 4 B VLAN option) | Ethernet II (14 B, EtherType 0x0800, plus 4 B VLAN option) | Ethernet II (14 B, EtherType 0x86DD, plus 4 B VLAN option) | Carries source and destination MAC and the 802.1p Priority Code Point (PCP, also called CoS 3). |
| Network (L3) | IB GRH (40 B, optional across subnets) | IB GRH (40 B, non-IPv4 routable) | IPv4 header (20 B) | IPv6 header (40 B) | Carries source and destination IP, the 6-bit DSCP (26 / AF31 or 24 / CS3), and the 2-bit ECN (00, 01, 10, 11). |
| Outer transport (L4) | None | None | UDP header (8 B, destination port 4791) | UDP header (8 B, destination port 4791) | UDP destination port 4791 identifies IB BTH. UDP source port is derived from the QP for ECMP hashing. |
| RDMA base transport (IB BTH) | IB BTH (12 B) | IB BTH (12 B) | IB BTH (12 B) | IB BTH (12 B) | Opcode (12 read request, 14 read response middle, 17 ACK, 129 CNP), PKey (65535 default), Dest QP (24-bit), AckReq (1-bit), PSN (24-bit). |
| Extended transport (RETH or AETH) | Opcode-dependent (0 to 16 B) | Opcode-dependent (0 to 16 B) | RETH (16 B) or AETH (4 B) | RETH (16 B) or AETH (4 B) | RETH: virtual address (8 B), remote key (4 B), DMA length (4 B). AETH: syndrome (ACK or NAK) plus message sequence number (MSN). |
| Payload (IB payload) | 256 B to 4096 B | 256 B to 4096 B | 256 B to 4096 B | 256 B to 4096 B | Power-of-two IB MTU payload (1024 B or 4096 B typical on 9000 B jumbo Ethernet). |
| Checksums (ICRC and FCS) | ICRC (4 B) plus VCRC (2 B) | ICRC (4 B) plus FCS (4 B) | ICRC (4 B) plus FCS (4 B) | ICRC (4 B) plus FCS (4 B) | 32-bit end-to-end invariant CRC (ICRC) that masks the mutable IP TTL, DSCP and ECN fields, plus the 32-bit link FCS. |
| Total non-payload overhead (no VLAN or RETH) | 26 B (local) or 66 B (with GRH) | 74 B (4170 B wire frame at 4096 B payload, 98.23 percent efficiency) | 62 B (4158 B wire frame at 4096 B payload, 98.51 percent efficiency vs 94.29 percent at 1024 B) | 82 B (4178 B wire frame at 4096 B payload, 98.04 percent efficiency) | RoCEv2-IPv4 saves 12 B per packet over RoCEv1 while adding full Layer 3 IP routability. |

Read the total overhead row to see how much each variant adds to every packet. For example, RoCEv2-IPv4 saves 12 B per packet over RoCEv1 while keeping full Layer 3 routability. Overhead matters because every packet pays it. A larger payload spreads the same overhead over more data, which is why the efficiency rises when the payload grows.

#### 1.2 Inside the IB BTH, RETH and AETH headers and session state machines

A packet capture of RoCEv2 raises a fair question. UDP is connectionless and unreliable, so how does RoCEv2 guarantee in-order delivery and remote memory protection? Without hardware sequence tracking and memory keys, a corrupted or reordered packet could overwrite arbitrary GPU memory. RoCEv2 therefore embeds reliability, sequence numbering and virtual memory keys inside the InfiniBand Base Transport Header and its extended headers. The UDP layer carries the packet, and the BTH carries the guarantees.

Before any payload moves across the wire, the RDMA Connection Manager sets up a Queue Pair state machine between the client and the server. A state machine is a set of states that a connection moves through, one step at a time. Whether the workload runs a 13-step RDMA Write or an 11-step RDMA Read, Phase 1 is always a three-way Connection Manager handshake. The client and server exchange Queue Pair Numbers and starting Packet Sequence Numbers across those three messages. That handshake moves the Queue Pair through the INIT, RTR and RTS states. RTR means Ready to Receive. RTS means Ready to Send. Those are the same states described in the earlier RDMA material, and the handshake is what drives them.

You will see the same phases in the capture below, so you can match each packet to its step. In Phase 2, the data transfer begins. During an RDMA Write session, the client sends the transfer size, remote address and memory region metadata before it pushes the payload. The server acknowledges each of those steps. During an RDMA Read session, the client sends one read request that names the remote virtual address, memory key and length. The server then streams the requested data back. In Phase 3, both operations end with a four-step bidirectional Connection Manager disconnect handshake.

```text
RDMA session state machine and sample wire captures (client 20.0.0.2 to server 60.0.0.2):
  1. Phase 1, CM 3-way handshake (steps 1 to 3 for both Write and Read):
     - Step 1: Client -> Server: CM connect request with client QPN
     - Step 2: Server -> Client: CM connect reply with server QPN
     - Step 3: Client -> Server: CM ready to use (transitions QP: INIT -> RTR [Ready to Receive] -> RTS [Ready to Send])

  2. Phase 2, data transfer, and Phase 3, teardown:
     - 13-step RDMA Write: steps 4 to 5 exchange transfer size and remote address + ACK; steps 6 to 7 exchange memory region info + ACK;
       steps 8 to 9 push data + ACK; steps 10 to 13 execute 4-way CM disconnect request and reply.
     - 11-step RDMA Read: steps 4 to 5 send a single request (size, remote VA, MR key) + ACK; steps 6 to 7 stream data from server + ACK;
       steps 8 to 11 execute 4-way CM disconnect request and reply.

  3. Sample packet captures (UDP destination port 4791):
     - RDMA read request (IB BTH opcode 12): Solicited Event: False, MigReq: True, Pad Count: 0, Header Version: 0,
       Partition Key: 65535 (0xffff), Dest QP: 0x0000fe1, AckReq: True, PSN: 16548361 + 16-byte RETH (Virtual Address:
       0x00007ff9de5f4000, Remote Key: 0x00207100, DMA Length: 65536 [0x00010000]) + ICRC: 0xb87e1cbc.
     - RDMA read response middle (IB BTH opcode 14): Partition Key: 65535, Dest QP: 0x00007b, AckReq: False,
       PSN: 16543980, Data: 1024 bytes, ICRC: 0x5b522360.
     - RC acknowledge (IB BTH opcode 17 + 4 B AETH): Partition Key: 65535, Dest QP: 0x000123, AckReq: False, PSN: 2592248 +
       AETH (Syndrome: 0 [ACK], OpCode: ACK 0, Credit Count: 0, Message Sequence Number [MSN]: 1) + ICRC: 0x33e6e2af.
```

Use the phase and step numbers as a checklist when you read a capture, so you know which packet should come next. Walk one RDMA Read session from start to finish. The client opens the connection with a connect request, and the server answers with a reply that carries its own Queue Pair number. The client then confirms that it is ready to use. Only after that confirmation does the client send the read request, with the address and key that name the memory it wants. The server answers with the data in one or more response packets. Each one carries a sequence number so the client can put them back in order. The disconnect at the end is the same four-message exchange that closed the setup. Once you can narrate that flow, a capture stops looking like a wall of hex. Keep a short written copy of the flow next to your capture tools, so a new engineer can follow the same steps without rebuilding them from memory. A capture that stops at a step tells you where the session got stuck. A capture that shows a step twice can mean a retransmission, which is worth noting before you change anything.

---

### 2. Addressing, GID tables, MTU and end-to-end QoS trust boundaries

A common trap appears right after a host network reconfiguration or VLAN change. You check that ICMP `ping` and SSH work between two GPU nodes. Then you launch a distributed job or `ib_write_bw`, and it fails right away. Standard kernel utilities only test the operating system routing table with small packets. They never touch the RDMA Global Identifier table, the 9000-byte jumbo MTU requirement, or the switch QoS trust boundary. A trust boundary is the point where a switch decides whether to believe the priority marking a packet arrives with.

#### 2.1 Why the GID index is a local table position, not a portable identity

Every RDMA port exposes a Global Identifier table with 128-bit IPv6-formatted entries. The driver creates a separate entry for every combination of RoCE version, address family and Linux network device. Those devices include base interfaces, 802.1Q VLAN sub-interfaces and SR-IOV Virtual Functions. An SR-IOV Virtual Function is a lightweight slice of a physical NIC that can be given to a virtual machine or container. The output below comes from a production host. Base interface `eth0` and VLAN sub-interface `eth0.100` share the IPv4 address `10.20.4.15`.

```text
$ show_gids
DEV     PORT    INDEX   GID                                     IPv4            VER     DEV
------  ----    -----   ---                                     ------------    ---     ---
mlx5_0  1       0       fe80:0000:0000:0000:...                 n/a             v1      eth0
mlx5_0  1       1       0000:0000:0000:0000:0000:ffff:0a14:040f 10.20.4.15      v2      eth0
mlx5_0  1       2       0000:0000:0000:0000:0000:ffff:0a14:040f 10.20.4.15      v2      eth0.100
mlx5_0  1       3       fe80:0000:0000:0000:...                 n/a             v1      eth0.100
```

Reading this table correctly takes three rules.

The first rule is about encoding. An IPv4 address sits in the lower 32 bits of an IPv4-mapped IPv6 GID, written in hexadecimal. Hexadecimal is a base-16 number system, where each digit runs from 0 to f. The address `10.20.4.15` ends in `0a14:040f`. Each decimal octet becomes two hex digits: 10 becomes 0a, 20 becomes 14, 4 becomes 04, and 15 becomes 0f. If you know that conversion, you can read the table without a calculator.

The second rule is that one address can appear twice. Two GID indices can show the same IPv4 address and RoCEv2 version while binding to different Layer 2 interfaces. In the output above, index 1 binds to untagged `eth0` and index 2 binds to VLAN-tagged `eth0.100`. The Linux kernel fills the table in the order interfaces come up at boot. Hard-coding `NCCL_IB_GID_INDEX=2` or `-x 2` across nodes can therefore bind one peer to `eth0.100` and the other to a `v1` entry. The connection then fails with `Failed to modify QP to RTR`. The fix is to choose the GID by its attributes, not by its number. Select the entry whose version is v2, whose address matches the peer, and whose netdev is the interface you intend to use. Do that on each host separately, because the index can differ between hosts even when the attributes match. A small script that prints the matching index on each node, and then passes that index to the job, removes the guesswork.

The third rule is about Completion Queue status codes. They tell you who owns an RDMA failure. Only `IBV_WC_SUCCESS` proves that an end-to-end RDMA transfer completed. Every non-zero work completion error points to a specific fault domain. That distinction separates fabric packet loss from remote memory permission bugs and local buffer sizing mistakes. A fault domain is the part of the system that owns the problem, such as the fabric, the remote host or the local application.

The table maps each code to its root cause, so you can see which side of the path to check first.

| Operational concept or CQ status code | Hex or wire encoding or error code | Root cause and diagnostic ownership |
|---|---|---|
| IPv4-mapped RoCEv2 GID encoding | `0000:0000:0000:0000:0000:ffff:XXXX:YYYY` becomes `0000:0000:0000:0000:0000:ffff:0a14:040f` for `10.20.4.15` (`10 = 0x0a`, `20 = 0x14`, `4 = 0x04`, `15 = 0x0f`) | Must match `VER = v2`, the expected IPv4 address, and the expected netdev (`eth0` vs `eth0.100`) across both peers |
| `IBV_WC_SUCCESS` | Completion status `0` | Proves end-to-end RDMA transfer completed cleanly into target memory |
| `IBV_WC_RETRY_EXC_ERR` | Transport retry counter exceeded (`NCCL error 12`) | Sender exhausted hardware retries without receiving an `ACK`. Points to fabric congestion drops, wrong `GID`, VLAN or MTU, or a degraded optic (`fec_uncorrected_blocks` / `packet_seq_err`) |
| `IBV_WC_REM_ACCESS_ERR` | Remote access error | Remote Memory Region (`MR`) registration or `RKey` permission mismatch |
| `IBV_WC_LOC_LEN_ERR` | Local length error | Local application buffer length programming bug, not a network fault |

Only `IBV_WC_SUCCESS` reports a clean transfer. A success status is the only one that tells you the data is in the remote memory. Any other status means the transfer did not finish, even if the application saw no crash. Log the raw status for every failed work completion. Treat a missing status as a bug in your logging, not as good news. Each error row names a different owner. The retry error points at the path. The remote access error points at the peer's memory setup. The length error points at your own code. Reading the code first saves you from searching the wrong side of the connection.

#### 2.2 End-to-end MTU and QoS classification

Even when two peers select matching RoCEv2 GID entries, one misconfigured switch port on the transit path can silently destroy throughput. If a routed hop defaults to a 1500-byte MTU or resets the incoming QoS marking, small handshake packets still succeed. Full-sized RDMA data frames, however, drop in default lossy queues. Both effective MTU and QoS classification must therefore be enforced as end-to-end path rules. When you check a path, look at every hop, not only the two hosts. A hop is any switch or router the packet crosses, and each one has its own MTU and QoS setting. Many outages of this kind are not in the host at all. They sit in a transit switch that someone configured for a different workload years ago and never updated. A successful handshake is not proof that the data path works, because the handshake packets are small and the data packets are not.

RoCEv2 frames carry power-of-two InfiniBand payloads of 1024, 2048 or 4096 bytes. A 4096-byte InfiniBand payload needs 4158 bytes on the wire for IPv4, or 4178 bytes for IPv6. Host interfaces such as `ens1f0` and VLAN sub-interfaces such as `eth0.100` must therefore be standardized to a 9000-byte jumbo MTU. Every leaf, spine and super-spine switch port along the route must match that jumbo setting. If any hop stays below 4200 bytes, 64-byte `ping` and Connection Manager setup packets still pass. The 4096-byte RDMA Write frames drop, and they trigger `IBV_WC_RETRY_EXC_ERR`. Think of the jumbo MTU as a road that every truck must be able to use. One narrow bridge on the route stops the big trucks, even though the small cars pass without trouble.

For QoS classification, the 8-bit IPv4 Type of Service or IPv6 Traffic Class byte splits into two fields. The upper 6 bits carry the Differentiated Services Code Point (DSCP). The lower 2 bits carry the Explicit Congestion Notification state. Production AI fabrics map RoCEv2 traffic into lossless Traffic Class 3 using DSCP 26 or DSCP 24. Every switch ingress port must trust the incoming DSCP value or the 802.1p Priority Code Point 3, and it must place those frames into lossless egress queue 3. A switch that does not trust the marking will classify the packet by default and place it in a lossy queue, where it can be dropped.

```text
End-to-end MTU and IP ToS / Traffic Class byte encoding:
  - Wire frame size at 4096 B IB MTU: 4158 B (RoCEv2-IPv4) or 4178 B (RoCEv2-IPv6) -> requires 4200 B or more (standard 9000 B jumbo MTU).
  - DSCP 26 (AF31, binary 011010) + ECN 10 (ECT(0)) -> binary 01101010 = 0x6a (106 decimal) on normal forward RoCEv2 data packets.
  - DSCP 26 (AF31, binary 011010) + ECN 11 (CE)     -> binary 01101011 = 0x6b (107 decimal) after a congested switch marks the packet.
  - DSCP 24 (CS3,  binary 011000)                   -> alternative lossless Class 3 marking (802.1p PCP = 3 / CoS 3).
```

Treat MTU and DSCP as path-wide settings. A single hop that differs is enough to break the path. A simple way to test the MTU is a ping with the don't-fragment flag set and a payload sized to the largest frame the path should carry. If that ping fails while a smaller one succeeds, you have found a hop that is still on the old MTU. Run the test in both directions, because a path can carry packets one way and drop them the other way when the two directions are configured differently. To check a path, walk it from the sender to the receiver and write down the MTU and the trust setting at every hop. Then compare the list against the design, and fix the first hop that does not match.

---

### 3. Six Clos congestion points, ECN and PFC

If you design a non-blocking, 1:1 non-oversubscribed Clos fabric with 400 Gbps or 800 Gbps links, you may expect congestion to disappear. During distributed training, however, synchronized GPUs burst elephant flows at line rate, and only a few flows are involved. Those bursts cause hash collisions and endpoint incast bottlenecks at six distinct locations across 3-stage and 5-stage Clos fabrics. Incast means many senders converge on one receiver at once. A non-oversubscribed design guarantees enough total capacity, but it does not guarantee that the capacity is spread evenly across the links that a burst happens to use.

#### 3.1 The six Clos congestion points in 3-stage and 5-stage AI fabrics

RoCEv2 flows carry large payloads over a small number of parallel Queue Pairs. Because of that, static 5-tuple ECMP hashing often maps several line-rate flows onto the same physical link. Worse, when multiple senders target one receiver at once, the traffic converges onto a single south-facing port, where fabric load balancing cannot help at all. A south-facing port is one that points down the tree, toward the servers. Every stage of a 3-stage leaf-spine or 5-stage super-spine fabric has its own failure mechanism.

```mermaid
flowchart TD
    SS["SuperSpineA / SuperSpineB<br/>(5-Stage Clos Core)"] -->|"CP6: SuperSpine-to-Spine<br/>(SuperSpineA -> SpineC)"| SP["SpineA .. SpineD<br/>(Aggregation Tier)"]
    SP -->|"CP5: Spine-to-SuperSpine<br/>(SpineA -> SuperSpineA)"| SS
    LF["LeafA .. LeafD<br/>(ToR / Rail Leaf Tier)"] -->|"CP2: Leaf-to-Spine Uplink<br/>(LeafA -> SpineA ECMP Hash)"| SP
    SP -->|"CP3: Spine-to-Leaf Downlink<br/>(SpineA -> LeafD Convergence)"| LF
    LF -->|"CP1: Local Leaf South-Facing<br/>(2 Servers -> 1 Storage on LeafA)"| ST["Local Storage / Node<br/>on Same LeafA"]
    LF -->|"CP4: Leaf-to-Server Egress<br/>(Multi-Spine Incast -> LeafD Host)"| SRV["Destination GPU Server<br/>Attached to LeafD"]
```

The diagram places each congestion point on the link where it happens. Some points sit between tiers, and some sit on the last hop into a server. Follow the arrows and labels to see which traffic pattern lands on each one.

The table walks through the six points in order. Read the points as places where a queue can fill, not as places where a cable can fail. The cables can be perfect, and every one of these six can still congest, because congestion comes from traffic arriving faster than a link can drain it. That is why the mitigations focus on spreading traffic and on slowing senders rather than on repairing hardware. For each point, the table gives the traffic pattern, why load balancing fails to prevent it, and the main mitigation.

| Congestion point | Topology stage and direction | Traffic pattern and why load balancing fails to prevent it | Primary mitigation |
|---|---|---|---|
| 1. Local leaf link congestion | `LeafA` south-facing port (3-stage or 5-stage) | Two servers attached to `LeafA` send line-rate traffic at the same time to a storage or compute server attached to the same `LeafA`. Traffic is switched locally at `LeafA` without ever reaching a spine, so spine load balancing does not apply. The `2:1` fan-in overloads the single south-facing link. | End-to-end `DCQCN` (`ECN` plus `CNP` rate reduction) backed by `PFC` on the south-facing queue |
| 2. Leaf-to-spine link congestion | Ingress leaf uplink (`LeafA -> SpineA`) | Two servers on `LeafA` send line-rate flows toward a destination on `LeafD`. Static 5-tuple ECMP hashes both elephant flows onto the same `LeafA -> SpineA` uplink while `SpineB` sits idle. | Dynamic Load Balancing (`DLB`), flowlet switching, or adaptive routing (`Spectrum-X` / packet spraying) plus `DCQCN` |
| 3. Spine-to-leaf link congestion | Transit spine downlink (`SpineA -> LeafD`) | One server on `LeafA` and one server on `LeafB` send line-rate flows that reach `SpineA` on separate uplinks without congestion. Both flows target destinations on `LeafD`, so they converge onto the single `SpineA -> LeafD` downlink while the `SpineB` paths to `LeafC` and `LeafD` remain unused. | Adaptive routing at ingress leaves plus `ECN` marking on the `SpineA -> LeafD` egress buffer |
| 4. Leaf-to-server link congestion | Egress leaf downlink (`LeafD -> Server`) | Servers on `LeafA` and `LeafB` spread traffic cleanly across both `SpineA` and `SpineB`, and they reach `LeafD` without fabric link congestion. Their combined rate (`2x` line rate) still exceeds the single `LeafD -> Server` NIC link. This is true endpoint incast. | Load balancing cannot fix single-NIC egress incast. It needs `DCQCN` (`ECN` plus `CNP`), `PFC`, or `SFC` or `CSIG` source throttling. |
| 5. Spine-to-super-spine link congestion | 5-stage Clos uplink (`SpineA -> SuperSpineA`) | Across an `8`-leaf (`LeafA..LeafH`), `4`-spine (`SpineA..SpineD`), `2`-super-spine (`SuperSpineA`, `SuperSpineB`) fabric, flows from `LeafA` and `LeafB` reach `SpineA` uncongested. They hash onto the same `SpineA -> SuperSpineA` link while `SuperSpineB` is underutilized. | Multi-stage adaptive routing or `DLB` across `SuperSpineA` and `SuperSpineB`, plus `ECN` and `PFC` |
| 6. Super-spine-to-spine link congestion | 5-stage Clos downlink (`SuperSpineA -> SpineC`) | Flows from `LeafA` and `LeafB` traverse `SpineA` and `SpineB` and reach `SuperSpineA` without congestion. They converge onto a single `SuperSpineA -> SpineC` downlink toward `LeafE`. | End-to-end congestion notification (`DCQCN` or `CSIG`) and inter-pod adaptive load balancing |

Load balancing handles some of these points but not all. A useful habit is to take your own cluster's wiring and mark which of the six points each job can reach. A job that stays on one leaf can only hit point 1. A job that spans several leaves can hit points 2 through 6. Once you have that map, you know where to look first when a specific job slows down. You also know which mitigations the fabric can actually apply. For example, when you see incast at a single NIC, as in point 4, you know load balancing will not help. Points 1 and 4 need congestion control at the endpoints. Points 2, 3, 5 and 6 are the ones where a smarter path choice can spread the load. Knowing which group a congestion point belongs to tells you whether to tune the fabric or the endpoints.

#### 3.2 Explicit Congestion Notification and Congestion Notification Packets

When a switch egress queue starts to fill at any of those six points, dropping packets would cause long RDMA retransmission stalls. The network needs a way to tell the sending GPU NIC to slow down before the buffer overflows. Explicit Congestion Notification (ECN) provides that end-to-end, flow-aware feedback across routed IP fabrics. It uses the lower 2 bits of the IP ToS byte. The advantage of ECN is that it marks the packet and lets it through, so nothing is lost on the way. The cost is time. A useful comparison is a warning light on a dashboard versus a stop sign on the road. The light tells the driver to ease off, but only after the car has already started to move. The signal depends on a return trip. That trip takes as long as the distance and the queueing on the way back, so the sender reacts after the burst has already happened. ECN is a good first response for steady contention. It is a weaker response for a sudden spike that fills the buffer in a few microseconds.

Suppose a server on `LeafA` transmits RoCEv2 packets toward `LeafD`. It marks the ECN bits as ECN-capable, so you can follow the marking from the sender onward. If the `SpineA` to `LeafD` egress queue crosses its Weighted Random Early Detection (WRED) marking threshold, `SpineA` rewrites the ECN bits to Congestion Experienced and forwards the packet normally. When the destination RDMA NIC on `LeafD` receives that marked packet, it generates a Congestion Notification Packet (CNP) back to the sender on `LeafA`. On receiving the CNP, the sender NIC throttles the injection rate for only that congested Queue Pair. Only the one congested flow slows down, and the other flows keep their rate.

Even with this precision, a queue protected only by ECN still counts as a lossy queue. The marked data packet must first travel forward from the congested switch to the receiver. Then the CNP must travel all the way back to the sender before rate reduction begins. During that round-trip delay, a fast incast microburst can still overflow the switch buffer and drop packets. If any transit switch along the path lacks ECN support, end-to-end congestion marking breaks completely. Marking is only as good as the least capable switch on the path.

The table lists the four ECN codepoints. A codepoint is one value of the two bits. The two bits are part of the IP header, so they travel with every packet and any switch on the path can read them. That is what makes ECN work end to end. It is also why a single switch that does not understand the bits can break the chain. Read each row as one codepoint and the behavior it triggers.

| ECT bit | CE bit | Binary codepoint | Standard name | Operational behavior and CNP wire format |
|---|---|---|---|---|
| 0 | 0 | `00` | `Non-ECT` | Transport is not ECN-capable. If a switch queue crosses its congestion threshold, the switch drops the packet instead of marking it. |
| 0 | 1 | `01` | `ECT(1)` | Transport is ECN-capable (`01` and `10` are treated equivalently by transit switches). In `RoCEv2`, the receiver sets `ECN = 01` on outbound Congestion Notification Packets (`CNPs`) sent back toward the sender. |
| 1 | 0 | `10` | `ECT(0)` | Transport ECN capability enabled. Set by the sender on forward data packets toward the receiver (and may also be used on `CNPs`). Switches mark instead of dropping upon congestion. |
| 1 | 1 | `11` | `CE` (Congestion Experienced) | Set by an intermediate congested switch when egress queue utilization crosses the configured `ECN` marking threshold (`WRED` curve). This triggers a `CNP` (`UDP 4791`, `ECN = 01`, `IB BTH` opcode `129` / `0x81` / binary `10000001`, plus the congested `QP` number). |

Only `11` means a switch has marked the packet. Follow one marked packet through the loop to see why. The switch sets the bits to 11 on the way to the receiver. The receiver sees the 11, builds a CNP, and sets the bits to 01 on that outgoing packet. The sender reads the CNP, identifies the Queue Pair in it, and slows that one flow. The two 01 values appear in different places, so the direction of a packet matters before you read its bits. The receiver sets `01` on its CNPs. The two bits are easy to mix up. When you read a capture, check which side sent the packet before you decide what the codepoint means. A `01` on a data packet and a `01` on a CNP mean different things.

#### 3.3 Priority Flow Control, frame format and the PFC Watchdog

ECN feedback takes a full network round trip to slow a sender down. Picture the feedback as a note passed back along a long line of people. The note cannot arrive before the time it takes to walk the line twice, and the water keeps rising while the note is on its way. Priority Flow Control (PFC) is the faster but blunter tool. It tells the neighbor to stop sending right now. Microbursts can overflow a switch buffer while the CNP is still in flight. To prevent drops during that window, PFC works hop by hop at Layer 2 under IEEE 802.1Qbb. It creates a lossless queue for Traffic Class 3 by pausing the immediate upstream neighbor whenever ingress headroom crosses a high-water mark. A high-water mark is a fill level that triggers an action. Here the action is the pause.

When a switch buffer crosses its `XOFF` threshold, the port transmits a Layer 2 pause frame upstream. That frame halts Traffic Class 3 for up to 65,535 pause quanta. A quantum is a unit of pause time on the link, so a larger number pauses for longer. Once the congested queue drains below the lower `XON` threshold, the switch sends an un-pause frame with the pause timer set to zero. That zero timer tells the upstream neighbor to resume transmission immediately. Setting `XOFF` requires dedicated headroom buffer, so packets already in flight on the fiber do not drop before the upstream MAC halts. The MAC is the link-layer part of the port that actually stops sending. Many switch chips manage this threshold dynamically using a shared-buffer alpha parameter.

PFC prevents packet loss, but it brings two serious hazards: head-of-line blocking and fabric-wide pause storms. Head-of-line blocking means one blocked packet holds up everything queued behind it. Because PFC pauses the entire traffic class on a link rather than a single Queue Pair, congestion at one receiver can spread hop by hop across spines. That spread freezes unrelated GPU flows that share the same class. Worse, if a malfunctioning NIC or routing loop emits continuous `XOFF` frames, backpressure can lock the entire fabric at zero percent GPU utilization. Modern switches prevent this with a hardware PFC Watchdog. The watchdog detects stalled queues, drops or drains the wedged traffic, and restores normal operation once the storm subsides.

```text
IEEE 802.1Qbb Priority Flow Control (PFC) wire anatomy and Watchdog state machine:
  1. Layer 2 PFC frame fields (64-byte wire capture):
     - Destination MAC: 01:80:c2:00:00:01 (MAC-specific control protocol 01 link-local multicast, non-bridged)
     - Source MAC:      Switch port MAC (e.g., 10:0e:7e:b7:a7:1b)
     - EtherType:       0x8808 (IEEE MAC Control frame)
     - Control opcode:  0x0101 (Class-Based Flow Control [CBFC] pause)
     - Class enable:    2 octets = 0x0008 (C3 = true; C0, C1, C2, C4, C5, C6, C7 = false)
     - Time vector:     16 octets (8 x 2-octet 16-bit unsigned integers in 512-bit-time quanta, 0 to 65,535):
                        * XOFF (transmit off): C3 pause time = 65535 (0 for C0 to C2 and C4 to C7) when crossing the XOFF threshold
                        * XON (transmit on):   C3 pause time = 0 when the buffer drains below the XON threshold

  2. HoL blocking and PFC Watchdog (3 functional blocks, e.g. 50 ms storm threshold when LeafC -> GPU102 wedges):
     - Hazard:      LeafC pauses SpineA on C3; SpineA ingress fills and pauses LeafA and LeafB, freezing innocent GPU103 -> GPU101 flows.
     - Block 1 (Detection):   Monitors received PFC pause frames and queue stall duration per port; flags a PFC storm above threshold (50 ms).
     - Block 2 (Mitigation):  Executes the 'drop' action (most common: discards queued or arriving packets and incoming pause frames so SpineA
                              stops pausing LeafA and LeafB) or the 'forward' action (ignores received PFC frames and drains the queue).
     - Block 3 (Restoration): Monitors the port and restores normal lossless PFC once incoming pause frames drop below the recovery threshold.
```

As you read the three watchdog blocks, notice that you move from detection to mitigation to restoration, in that order. Before you change any ECN threshold, compare it against the PFC XOFF threshold. The ordering decides which mechanism fires first. Detection finds the storm, mitigation stops the spread, and restoration puts normal lossless behavior back once the pauses stop arriving.

---

### 4. DCQCN, Go-Back-N vs Selective Repeat, Source Flow Control and CSIG

Suppose you have tuned a fabric with ECN and PFC, and a training run still shows short stalls during bursts. Relying on ECN alone risks buffer overflow drops during microbursts. Relying on PFC alone freezes entire switch ports with head-of-line blocking. Network engineers need one control loop that throttles only the offending sender early, and that saves link-level pauses for emergencies. Data Center Quantized Congestion Notification (DCQCN) and newer hardware signaling standards solve this coordination problem. The stalls you see are often the gap where the two mechanisms are not yet working together.

#### 4.1 Data Center Quantized Congestion Notification

DCQCN combines flow-aware, end-to-end ECN with hop-by-hop lossless PFC over DSCP-marked queues. The trick lies in the thresholds. By ordering switch buffer thresholds so that ECN marks packets well below the PFC pause threshold, DCQCN handles the vast majority of congestion events gracefully through sender rate reduction. PFC then acts strictly as a last-resort safety net, for the case where an abrupt microburst outpaces the ECN round-trip loop. Think of ECN as a gentle speed bump and PFC as the barrier at the end of the road. You want drivers to slow down on the bump. You want the barrier to stay down only in an emergency.

The diagram shows the thresholds in the order a buffer fills, from XON up to XOFF.

```mermaid
flowchart LR
    Min["Buffer Min (0 KB)"] --> XON["1. XON Threshold<br/>(e.g. 64 KB: Send XON=0)"]
    XON --> ECN["2. ECN Threshold<br/>(e.g. 150 to 1500 KB: Mark CE=11)"]
    ECN --> XOFF["3. PFC XOFF Threshold<br/>(e.g. 3000 KB: Send XOFF=65535)"]
    XOFF --> Max["Buffer Max (4096 KB)<br/>(Headroom Absorbs In-Flight)"]
```

Read the diagram from left to right as the queue fills up. The first threshold lets the switch say that the queue is calm. The middle band is where ECN marks packets and the senders slow down. The last threshold is where the switch must pause the upstream link. The top region is headroom for packets that are already on their way.

Each row of the table is one buffer stage, with what the switch does there and what happens to other flows in Class 3.

| Buffer threshold stage (`XON < ECN < XOFF`) | Representative setting (Mellanox Onyx / Spectrum) | Switch and endpoint action (99 percent or more handled by ECN) | Impact on unrelated flows in Class 3 |
|---|---|---|---|
| Below `XON` (`<= 64 KB`) | `XON` near low water mark | If previously paused, the switch sends `PFC XON` (`EtherType 0x8808`, `C3` timer `= 0`) upstream. Normal forwarding. | Zero impact. Full line-rate transmission. |
| Between `ECN_min` and `XOFF` (`150 KB` to `1500 KB`) | `congestion-control ecn minimum-absolute 150 maximum-absolute 1500` | The switch marks `ECN = 11` (`CE`) probabilistically through the WRED curve. The receiver RNIC returns `CNP` (`opcode 129`). The sender RNIC cuts rate for only the congested `QP`. | Zero head-of-line blocking. Other flows sharing Class 3 continue at full speed. |
| Above `XOFF` (`>= 3000 KB`) | `XOFF` below `Max` (preserving headroom) | Egress congestion causes ingress lossless headroom on the upstream port to breach `XOFF`. The switch emits `PFC XOFF` (`timer = 65535`) hop by hop toward the source. | Pauses the entire Class 3 queue on the paused link (`HoL` blocking), which prevents packet loss while `DCQCN` catches up. |

The middle row is the only one where ECN works without any head-of-line blocking. When you tune a fabric, the middle band is the one to protect. If the band is too narrow, the switch goes from marking to pausing with little warning. If it is too wide, the switch lets the queue grow before any sender hears about it. Then the headroom is the only thing left to absorb the burst. As you tune these thresholds, keep the ordering in mind, because it decides which mechanism reacts first. The first column is the ordering rule itself, and each later column shows what that rule costs or saves.

When a switch receives a PFC pause frame on an egress interface, backpressure spreads in five steps. First, the pause frame arrives on the egress port. Second, the switch halts transmission on egress queue 3. Third, packets from upstream keep filling the switch's own ingress lossless buffers until they cross their `XOFF` threshold. Fourth, those ingress ports send new PFC pause frames upstream. Fifth, the pause wave reaches the sender NIC. Because of this blast radius, production clusters choose among three profiles. Each one reflects a judgment about which failure is worse. Ask your team which outcome they would rather handle at 3 a.m. A pause storm is loud and easy to spot. An unnecessary drop can hide inside a slow job for weeks. Your answer to that question is a better guide to the profile than any benchmark number.

The three profiles are these. A fabric that enables PFC everywhere is the most protected against drops, but it has the widest blast radius. A fabric that restricts PFC to leaves and NICs keeps the pause inside a smaller area. An ECN-only fabric avoids pause storms completely, but it relies on adaptive routing and on senders reacting quickly enough to every burst. Each profile trades a little safety margin for a smaller blast radius. The right one depends on how much unrelated traffic you can afford to pause.

#### 4.2 Go-Back-N vs Selective Repeat retransmission amplification

Why do Ethernet AI fabrics go to such lengths to prevent a single packet drop? Picture a 400 Gbps RoCEv2 link with a 20.48 microsecond round-trip time. More than one megabyte of data is in flight on the wire at the same time. Under classic RDMA hardware recovery, losing the first packet of that window forces the receiver to discard every later packet already in flight. The link is full of data that is about to be thrown away.

Consider what happens with classic Go-Back-N error recovery when packet 1 drops at a congested switch. Packet 2 then arrives with an out-of-order Packet Sequence Number (PSN). The receiver NIC immediately raises a sequence error. It increments `packet_seq_err` or `out_of_sequence`, returns a negative acknowledgement (NAK), and drops all 249 following packets in the flight window. The sender must rewind its Send Queue and retransmit all 250 packets, a 250-fold retransmission amplification.

Modern NICs such as ConnectX-6 Dx, ConnectX-7 and BlueField-3 support Selective Repeat instead. The difference is where the out-of-order packets wait. Under Go-Back-N the receiver throws them away, so the sender has to send them again. Under Selective Repeat the NIC keeps them in its own memory, fills in the one gap when the missing packet arrives, and asks for only that packet. The NIC needs enough memory to hold the window, which is a hardware choice you make when you buy the cards. If your cluster runs one of these NICs, you get that Selective Repeat behavior.

The block below shows the arithmetic. The 250 packets of 4096 bytes make 1,024,000 bytes in flight. Go-Back-N retransmits all of them, while Selective Repeat resends one. Walk the numbers in order. First compute the bandwidth-delay product, which is how much data the pipe holds. Then divide by the packet size to get the packet count. Finally, compare the two recovery strategies against that count.

```text
Bandwidth-delay product (BDP) and retransmission amplification math:
  - Link rate = 400 Gbps (50 GB/s), fabric RTT = 20.48 us, IB payload MTU = 4096 B:
    BDP = 400 x 10^9 bps x 20.48 x 10^-6 s = 8,192,000 bits = 1,024,000 bytes (1 MB) = 250 packets of 4096 B in flight.
  - Classic Go-Back-N recovery (1 dropped packet):  discards packets #2 to #250 -> retransmits all 250 packets (1,024,000 bytes = 250x amplification).
  - Selective Repeat recovery (ConnectX-7 / BF-3):  buffers packets #2 to #250 -> retransmits only 1 missing packet (4096 bytes = 1x).
```

The key idea is the gap between the two results. Go-Back-N makes one lost packet cost the whole window, while Selective Repeat makes it cost only that one packet. The gap grows with the size of the window, so the faster and longer the link, the more the older scheme loses. That is why the newer NICs are worth the price on large fabrics, even though a small cluster with short links may never feel the difference. A single drop on a long, fast link can be very costly under the older scheme.

#### 4.3 Source Flow Control and Congestion Signaling

Even a well-tuned DCQCN loop has two structural limits. ECN feedback is slow because it must bounce off the receiver. PFC is coarse because it pauses an entire traffic class. Two emerging standards address those limits directly. One signals the sender faster. The other embeds fine-grained telemetry in the packet header. Both are still maturing, so treat them as directions to watch and test rather than defaults to rely on today.

Source Flow Control (SFC), standardized as IEEE 802.1Qdw, removes both the receiver round-trip delay and the class-wide head-of-line blocking. When a transit switch such as `SpineA` sees that its `SpineA` to `LeafD` queue has crossed the SFC threshold, it does not wait for the receiver to generate a CNP. Instead, `SpineA` trims the packet payload and swaps the source and destination IP addresses. It then sends a flow-specific SFC signal straight back to the ingress leaf and the sender. Ingress `LeafA` can pause that individual flow, forward the SFC frame to an SFC-capable NIC, or translate it into a local PFC pause on the server port. The trimmed packet is a short notice that carries the problem back to the source. The source can then react without waiting for the destination to answer.

Congestion Signaling (CSIG), defined in IETF `draft-ravi-ippm-csig-01`, takes an in-band network telemetry approach. In-band telemetry means the measurement rides inside the data packets themselves. The idea is to let the path describe its own state, instead of relying on the receiver to guess. A sender that knows the narrowest point on its path can choose a different path or slow down by the right amount. Because the standard is a draft, expect the details to change, and check the current text before you build tooling on the field layout. CSIG inserts a fixed-length Layer 2.5 tag between the Layer 2 Ethernet header and the Layer 3 IP header. As a packet crosses each switch from sender to receiver, that hop updates the CSIG tag whenever its local bottleneck state is worse than the value already recorded in the packet. The destination NIC then reflects that summarized telemetry back to the sender in CSIG reflection headers. The sender uses it to pace its injection rate and to steer around congested paths. The tag keeps the worst bottleneck seen along the path, so the sender learns about the narrowest point, not an average.

```text
Next-generation congestion control specs:
  1. Source Flow Control (SFC / Source PFC, IEEE 802.1Qdw):
     - Mechanism:  Congested switch (SpineA) trims payload, swaps src/dst IP, and sends a flow-specific SFC signal directly back to the source.
     - Latency:    If Sender -> SpineA = 2.0 us and SpineA -> Receiver -> Sender = 6.0 us + 8.0 us = 14.0 us,
                   SFC notifies the source in 2.0 us vs 14.0 us for ECN + CNP (7.0x faster) with per-flow granularity (zero class HoL blocking).

  2. Congestion Signaling (CSIG, IETF draft-ravi-ippm-csig-01):
     - Header position: Layer 2.5 tag between the L2 Ethernet header and the L3 IP header across hops CSIG1 to CSIG6, reflected by the GPU2 receiver to the GPU1 sender.
     - Section 1, signal type (3 policies):   min(ABW/C) (min available bandwidth / capacity), min(ABW) (min available bandwidth), max(PD) (max packet delay / queue occupancy).
     - Section 2, signal value:               quantized multi-bit congestion measurement.
     - Section 3, locator metadata (4 fields): (a) capacity of bottlenecks, (b) stage of bottlenecks, (c) device ID, (d) link identification (uplink or downlink).
```

Read the SFC latency line as a race between two messages. The SFC notice travels only as far as the congested switch and back. The ECN path has to reach the receiver and return. The longer route is where the extra microseconds go. For your fabric, decide early whether ECN-only marking with adaptive routing or PFC on all switches fits the blast radius you can tolerate. Write the decision down with the failure you are trying to prevent beside it. A decision made with the failure in view is much easier to defend in a review than a setting copied from another cluster.

---

### 5. Production inventory, baseline benchmarking and the 5-layer RoCEv2 evidence ladder

Picture an on-call engineer in the middle of a production training slowdown. The pull to tweak switch ECN thresholds or reboot nodes is strong. Blindly changing fabric parameters mid-incident, though, destroys forensic state. Forensic state is the record of how the system looked before the change. Once that record is gone, you cannot tell whether your change helped, hurt, or changed nothing. A short capture taken first keeps that record, and it gives the next engineer something to compare against. A careless change can also turn a single-node configuration bug into a cluster-wide outage. Before you run `perftest` benchmarks or change switch queues, capture a five-layer endpoint-to-endpoint path inventory and follow a disciplined evidence ladder. The ladder is a fixed order of checks, and it tells you when to stop.

#### 5.1 Building an endpoint-to-endpoint RoCEv2 path inventory

Investigations stall when a team cannot prove which physical port, VLAN, GID entry and PCIe root complex a collective job actually used. A PCIe root complex is the piece of the server chip that owns the PCIe lanes. Before you launch `ib_write_bw`, `ib_send_lat` or NCCL, capture a timestamped baseline across five layers on both endpoints. First, verify host link negotiation and IPv4 or IPv6 addressing with `ip` and `ethtool`. Second, map the Linux network device to its RDMA device and port state using `rdma link show`, `ibv_devinfo` and `ibstat`.

When you read `ibstat`, watch for a key difference between InfiniBand and Ethernet RDMA fabrics. On native InfiniBand, a centralized Subnet Manager assigns non-zero Local Identifiers (LIDs), such as `Base lid: 32` and `SM lid: 1`. On RoCEv2 Ethernet ports, `Base lid: 0` and `SM lid: 0` are completely normal when the port is `Active` and `LinkUp`. That happens because RoCEv2 uses distributed IP routing rather than a Subnet Manager. A zero LID on a RoCEv2 port is therefore not an error. Treating it as one sends you chasing a problem that does not exist.

Third, verify the active Layer 3 route, the 9000-byte jumbo MTU and the semantic `v2` GID index. Fourth, inspect `nvidia-smi topo -m` to confirm that the target GPU and the RDMA NIC share the same PCIe switch or root complex. Crossing the CPU socket interconnect degrades GPUDirect RDMA bandwidth. Fifth, snapshot NIC and RDMA hardware counters with a UTC timestamp. Never reset shared hardware counters on a multi-tenant node. A snapshot with a timestamp lets you compute the change over a window, which is what you actually need.

The block shows what each of the five steps looks like on a real host, so you can compare your own output line by line.

```text
5-step production RoCEv2 inventory baseline:
  1. Host link and speed:    ip -br link show dev ens1f0; ethtool ens1f0 -> Speed: 400000Mb/s, Duplex: Full, Link detected: yes.
  2. RDMA mapping and ibstat: rdma link show -> link mlx5_0/1 state ACTIVE physical_state LINK_UP netdev ens1f0.
                             - InfiniBand ibstat (CA 'mlx5_0', MT4123, FW 20.31.1014, Rate: 200 [HDR]): Base lid: 32, SM lid: 1.
                             - RoCEv2 ibstat     (CA 'mlx5_1', Rate: 400, Link layer: Ethernet):       Base lid: 0,  SM lid: 0 (normal for IP routing).
  3. Route, MTU and GID:     ip route get 10.20.8.5 -> via 10.20.0.1 dev ens1f0 src 10.20.4.15 mtu 9000; show_gids -> VER = v2 on ens1f0.
  4. PCIe and NUMA locality: nvidia-smi topo -m -> GPU0 <-> NIC0 (mlx5_0) = PIX (same PCIe root, CPU 0-31, NUMA 0) vs GPU0 <-> NIC1 = SYS (cross-socket, CPU 32-63, NUMA 1).
  5. Timestamped counters:   date -u (2026-08-07T14:32:15Z) + ethtool -S ens1f0 -> rx_packets: 1024567, rx_bytes: 892481382400,
                             tx_bytes: 481029120384, fec_corrected_blocks: 412, fec_uncorrected_blocks: 0, rx_ecn_marked_prio3: 0, rx_pfc_prio3: 0, tx_pfc_prio3: 0.
```

The five lines map to the five layers in order. Keep the output in a file with the timestamp in its name, so you can compare it with a later run from the same host.

#### 5.2 Interpreting controlled contention and the 5-layer evidence ladder

Network dashboards that alert only on interface packet drops miss RoCEv2 congestion throttling. When DCQCN and PFC work as designed, physical drop counters stay at zero, while sender injection rates are quietly cut in half. To see congestion in action, you have to compute per-second or per-run deltas across the priority-specific ECN, CNP and PFC hardware counters. A delta is the difference between two snapshots. It tells you what happened during the window.

Consider a controlled contention test where two senders drive a 400 Gbps RoCEv2 receiver on priority 3 for 60 seconds. Physical drop counters stay at zero, yet `rx_ecn_marked_prio3` jumps by 47,829 packets, and `rx_pfc_prio3` increments by 412 frames. Those feedback signals bring both senders to fair rates near 88 Gbps apiece. The point of the test is the shape of the result. Neither sender was dropped, and neither was starved. The marks and pauses did their job of sharing the link between the two flows. A dashboard that only counts drops would have shown this test as perfectly healthy, which is exactly why the marking counters need watching too. Similarly, a 1-second `mlnx_perf` sample during a slow training job may show zero buffer drops alongside 118 priority-3 congestion events per second. That counter shows that CNP throttling is inflating tail latency. A zero drop count with a high marking count is the signature of a fabric that is working, but working hard.

When throughput drops or retries spike on a single rail, walk the five-layer evidence ladder from physical optics up to GPU locality. A rail is one NIC port and the path behind it. Always stop at the first layer that diverges from baseline. In one controlled rail test, a benchmark dropped from 392 Gb/s to 156 Gb/s. It also logged 24 retry errors, because the command invoked `-d mlx5_1` on a cross-socket rail instead of `-d mlx5_0`. Walking the ladder caught the wrong device at Layer 3 and restored 392 Gb/s in 2.1 seconds. It did this without touching switch ECN or PFC settings. The ladder found a wrong argument, and nothing on the fabric needed to change.

The block below shows the counter deltas from that contention test and the 1-second live sample.

```text
Controlled contention telemetry deltas:
  - 60-second contention window (14:35:22Z to 14:36:30Z on 400 Gb/s prio3 path):
    * Packet volume:    rx_prio3_packets = 51234892 (vs 102314 idle baseline); tx_prio3_packets = 48901234 (vs 89621 idle baseline)
    * Congestion marks: rx_ecn_marked_prio3 delta = 47829; rx_pfc_prio3 = 412; tx_pfc_prio3 = 14
    * Zero loss proof:  out_of_buffer = 0, rx_discards_phy = 0, fec_uncorrected_blocks = 0
    * Fair convergence: Sender A = 89.2 Gb/s, Sender B = 87.1 Gb/s (combined 176.3 Gb/s)
  - 1-second live sample (mlnx_perf -i eth0 -t 1 during slow collective):
    * rx_bytes: 4.12 Gb/s, tx_bytes: 3.98 Gb/s, rx_prio3_bytes: 482991823104, out_of_buffer: 0, rx_discards_phy: 0, rx_prio3_congestion_events: 118
```

The flowchart shows the order of the ladder and where each layer can stop you.

```mermaid
flowchart TD
    L1["Layer 1: Physical and FEC<br/>(rdma link, ethtool, fec_uncorrected_blocks)"] -->|"Clean (LINK_UP, 0 uncorrected)"| L2["Layer 2: L3 route and MTU<br/>(ip route get, mtu 9000 on all hops)"]
    L2 -->|"Route and MTU match"| L3["Layer 3: RoCE device and GID<br/>(show_gids VER=v2, netdev, QPN RTR)"]
    L3 -->|"First divergence: mlx5_1 / GID"| Fix3["Fix process: -d mlx5_0 / -x GID<br/>(392 Gb/s restored, 0 retries)"]
    L3 -->|"GID and device match"| L4["Layer 4: QoS class and queues<br/>(DSCP 26 -> TC3, rx_ecn_marked_prio3, PFC)"]
    L4 -->|"QoS and ECN verified"| L5["Layer 5: Host memory vs GPU<br/>(ib_write_bw 23,450.5 MB/s -> PIX vs SYS)"]
```

The table lists what each layer asks, the command that answers it, and the safe corrective action.

| Evidence layer | Diagnostic question | Exact command and counter evidence | Safe corrective action |
|---|---|---|---|
| Layer 1, physical and link | Are carrier, speed and FEC clean? | `rdma link show` (`ACTIVE` / `LINK_UP`), `ethtool ens1f0` (`400000Mb/s`), `fec_uncorrected_blocks: 0` (`perfquery` `SymbolErrorCounter` / `LinkDownedCounter`, `ibdiagnet -c 1000`). | Stop testing and replace a dirty or faulty fiber or optic. Never tune QoS for a bad cable. |
| Layer 2, L3 route and MTU | Does `ip route get` exit the expected rail with `mtu 9000`? | `ip route get 10.20.8.5` (`dev ens1f0 src 10.20.4.15 mtu 9000` vs wrong `dev ens1f1 src 10.20.4.24`). | Fix host routing policy or the end-to-end switch and VLAN jumbo MTU (`9000 B`). |
| Layer 3, RoCE device and GID | Did both peers select a matching `mlx5_*` port, `VER v2`, and VLAN GID? | `show_gids`, `ibv_devinfo -d mlx5_1 -i 1 \| grep GID` (`fe80::0c42:a1ff:fec8:d79d` vs `d79b`). A wrong `-d mlx5_1` drops `ib_write_bw` from `392 Gb/s` (`2.1 s`) to `156 Gb/s` (`8.2 s`, `24` `RETRY_EXC_ERR`). | Correct the application to `-d mlx5_0` and select the semantic `v2` GID. Do not touch switch PFC or ECN. |
| Layer 4, QoS and congestion | Is traffic landing in `TC 3`, and is ECN firing before PFC? | `ethtool -S ens1f0` (`rx_ecn_marked_prio3`, `rx_pfc_prio3`, `tx_pfc_prio3`, `rx_prio3_congestion_events: 118`). Switch buffer histograms (`gNMI` / `NetQ` / `bcm11-admin` PromQL). | If PFC fires with `0` ECN marks, lower the switch `ECN minimum-absolute` (`150 KB`) or fix the `DSCP 26 -> TC 3` trust. |
| Layer 5, host RAM vs GPU | Does host-memory `ib_write_bw` pass while the GPU collective lags? | Host-memory `ib_write_bw` (`65536 B`, `5000` iterations, `23500.2 MB/sec` peak and `23450.5 MB/sec` average, `0.375208 Mpps` on `200G HDR`) vs `nvidia-smi topo -m` (`PIX` vs `SYS`). | Fix the GPU-to-NIC PCIe and NUMA binding (`PIX`), or verify `nvidia-peermem` for GPUDirect RDMA. |

The Layer 3 row fixes the process, not the fabric. When a rail slows down, start at Layer 1 and stop at the first layer that differs from your baseline. Each layer rules out a whole group of causes at once, so the order saves time even when the fault turns out to be at a lower layer.

---

### Commands and configurations that matter

The commands below are reference patterns for a live fabric. They were not run on a live fabric while this chapter was written. Read each block for the intent, then adapt the device names and addresses to your own hosts before you run anything.

#### 1. Host RoCEv2 path inventory, GID inspection and hardware counter baselines

```bash
# 1. Inspect link state, IPv4/IPv6 addressing, active L3 route, and 9000B jumbo MTU (untested here)
ip -br link show dev ens1f0
ip -br addr show dev ens1f0
ip route get 10.20.8.5
ethtool ens1f0 | egrep "Speed|Duplex|Link"

# 2. Map Ethernet netdev to RDMA mlx5 device/port and inspect GID table (untested here)
rdma link show
ibv_devinfo -l
ibstat
show_gids
ibv_devinfo -d mlx5_0 -i 1

# 3. Verify GPU-to-NIC PCIe root affinity (PIX vs SYS) and check TCP offload state (untested here)
nvidia-smi topo -m
ethtool -k ens1f0 | grep tcp-segmentation

# 4. Capture timestamped NIC ECN/PFC/FEC and RDMA hw_counters baseline without resetting (untested here)
date -u && ethtool -S ens1f0 | egrep "rx_bytes|tx_bytes|fec_uncorrected|ecn_marked|pfc_prio|rx_prio3|out_of_buffer|discard"
grep -H . /sys/class/infiniband/mlx5_0/ports/1/hw_counters/* 2>/dev/null || true
```

The first group checks the link and the route. The second maps the netdev to the RDMA device and reads the GID table. The third checks the PCIe affinity. The last group records counters with a timestamp, so later comparisons have a fixed starting point.

#### 2. Host-memory perftest smoke test and UDP 4791 packet capture

```bash
# Server side (Node A): start RDMA Write bandwidth listener on mlx5_0 port 1 (untested here)
ib_write_bw -d mlx5_0 -i 1

# Client side (Node B): run host-memory RoCEv2 bandwidth test with explicit v2 GID index (untested here)
ib_write_bw -d mlx5_0 -i 1 -x 1 -F --report_gbits 10.20.8.5

# Capture RoCEv2 headers (UDP port 4791; CNPs use IB BTH opcode 129 / 0x81) via SPAN or ibdump (untested here)
# Note: hardware-offloaded RDMA bypasses the host kernel, so use ibdump or switch port mirroring for data packets
sudo tcpdump -i ens1f0 -nn -e -v udp port 4791
```

Start the listener on the server before the client. The client's `-x 1` selects the GID index in this example. The capture commands show the two places you can look at the packets.

#### 3. Switch lossless RoCEv2 queue configuration

```text
# Mellanox Onyx / NVIDIA Spectrum illustrative switch configuration for Traffic Class / Priority 3 (untested here)
# 1. Enable ECN WRED marking thresholds (150 KB min, 1500 KB max) on Traffic Class 3 so DCQCN throttles before PFC
switch (config) # interface ethernet 1/1-1/32 traffic-class 3 congestion-control ecn minimum-absolute 150 maximum-absolute 1500

# 2. Enable IEEE 802.1Qbb Priority Flow Control (PFC) on Priority 3 only
switch (config) # dcb priority-flow-control enable force
switch (config) # dcb priority-flow-control priority 3 enable
switch (config) # interface ethernet 1/1 dcb priority-flow-control mode on force

# 3. Bind Traffic Class 3 to strict-priority scheduling
switch (config) # interface ethernet 1/1-1/32 traffic-class 3 bind strict-priority
```

The three steps set the marking thresholds, turn on PFC for priority 3 only, and bind the class to strict priority. Apply them in that order on a test switch first. A wrong threshold changes the behavior of every lossless flow on the device.

---

### How it fails

When a RoCEv2 fabric misbehaves, the first sign is usually a job that slows down or refuses to start. The cause is rarely the one you first suspect. The table maps the common failures to what you see, what is actually wrong, and the fix that matches it. Each row starts from a symptom you can observe, so you can match your own logs to a row before you change any setting.

| Failure mode | Symptom and telemetry evidence | Root cause | Fix and verification |
|---|---|---|---|
| 1. `Ping` and SSH work, but `ib_write_bw -d mlx5_0 -x 2` fails with `Failed to modify QP to RTR` | `ib_write_bw` prints `Local address: LID 0000 QPN 0x012a PSN 0x8f2c1 GID: fe80::...`, `Remote address: LID 0000 QPN 0x0000 ...`, and `Failed to modify QP to RTR`. | Cross-host GID index mismatch. Hard-coding `-x 2` selected a link-local `RoCEv1` (`fe80::`) entry or a mismatched VLAN entry (`eth0.100` vs `eth0`), because GID table ordering differs across hosts after a VLAN change. | Query `show_gids` on both endpoints. Automate semantic selection that matches `VER = v2`, `IPv4` and `DEV`. Verify the RTR and RTS completion with `ib_write_bw`. |
| 2. One rail drops from `392 Gb/s` (`2.1 s`) to `156 Gb/s` (`8.2 s`) with `24` `RETRY_EXC_ERR` completions | `rdma link show` shows both `mlx5_0` (`ens1f0`) and `mlx5_1` (`ens1f1`) `ACTIVE` and `LINK_UP` with `mtu 9000`. `ethtool -S ens1f1` shows `rx_ecn_marked_prio3: 142` and retries. | Wrong RDMA device, rail or NUMA selection. The process selected `-d mlx5_1` (`src 10.20.4.24`, `GID[3] fe80::...d79d`, crossing the `SYS` NUMA and rail) instead of the primary rail `mlx5_0` (`d79b`, `PIX`). | Walk the 5-layer evidence ladder (physical, then route and MTU, then RoCE and GID, then QoS, then workload). Fix the process argument to `-d mlx5_0` rather than changing fabric PFC or ECN. |
| 3. `NCCL AllReduce` steps swing between `10 ms` and `500 ms`, while `10` to `60 s` SNMP polling shows `20%` to `40%` link utilization | Average utilization looks idle. `out_of_buffer: 0` and `rx_discards_phy: 0`, yet `mlnx_perf -i eth0 -t 1` shows `rx_prio3_congestion_events: 118` every second. Switch Tx Pause (PFC) counters climb with low ECN marks. | Synchronized incast microbursts and a high ECN threshold. Many-to-one GPU bursts fill switch buffers in microseconds, which is invisible to `10` to `60 s` SNMP polling. They hit `PFC XOFF` before ECN marks packets. | Enable microsecond streaming telemetry (`gNMI` / `NetQ`). Lower the switch `ECN minimum-absolute` threshold (for example to `150 KB`), so DCQCN (CNP opcode `129`) throttles senders before PFC pauses the queue. |
| 4. Entire training job hangs at `0%` GPU utilization (`ib_write_bw` hangs indefinitely) | Switch ports show large PFC Tx and Rx pause frame counts (`EtherType 0x8808`, `opcode 0x0101`, `timer = 65535`) and `0` data packets forwarded. | PFC pause storm or cyclical buffer deadlock. A wedged downstream NIC (`GPU102` on `LeafC`) or a routing loop let PFC XOFF backpressure cascade across `SpineA` to `LeafA` and `LeafB` (`Switch A -> B -> C -> D -> A`). | Enforce strictly loop-free Clos topologies. Enable the PFC Watchdog (for example, a `50 ms` storm timer) in `drop` mitigation mode, so it flushes the wedged queue and stops upstream pause propagation. |
| 5. RoCEv2 traffic has heavy packet drops (`packet_seq_err` or Go-Back-N stalls) even though PFC and ECN are set on `TC 3` | `ethtool -S` shows `rx_prio3_packets: 0` while `rx_prio0_packets` increases. Default queue `0` drops packets during collectives. | Broken QoS trust or DSCP mapping boundary. Host RoCEv2 packets (DSCP 26, AF31) were remarked to `0`, or they were classified from an untrusted L2 `PCP = 0` at a switch ingress port. They landed in lossy default queue `0` instead of lossless `TC 3`. | Configure the DSCP marking (`26` or `24`) on the host through `cma_roce_tos` or `mlx5_core`. Verify the `trust dscp` to `traffic-class 3` mapping on every leaf, spine and super-spine hop. |
| 6. One hop in the path is still on a 1500-byte MTU | Small pings and CM setup pass, but full 4096-byte RDMA Write frames drop and trigger `IBV_WC_RETRY_EXC_ERR`. A ping with the don't-fragment flag fails at the large size and passes at the small size. | A transit switch port or VLAN sub-interface was not updated to the 9000-byte jumbo MTU. Only the big frames are cut. | Walk the path from sender to receiver and write down the MTU at each hop. Fix the first hop that does not match the design, then repeat the large-size ping in both directions. |
| 7. ECN marks are missing on a transit switch | `rx_ecn_marked_prio3` stays at `0` during congestion, but PFC counters climb. | One switch on the path lacks ECN support or has ECN disabled for Traffic Class 3. Marking is only as good as the least capable switch on the path, so PFC does all the work. | Check the ECN thresholds on every hop, not just the leaves. Enable ECN on the missing hop with the same thresholds as its peers. |
| 8. Go-Back-N amplifies a single drop into a long stall | `packet_seq_err` or `out_of_sequence` counters rise after each drop. Throughput collapses for a short time after every loss event, even though the fabric drops only a few packets. | The NIC or the recovery mode uses Go-Back-N. One lost packet forces the sender to resend the whole in-flight window (about 250 packets at 400 Gbps and 20.48 microseconds RTT). | Confirm which recovery mode the NIC uses. Where Selective Repeat is supported, enable it, and then check that the sequence error counters stop climbing with each drop. Reduce drops first with ECN and PFC tuning. |
| 9. A link-local or wrong-VLAN GID is picked after a reboot | The same job works before a reboot and fails after it. The GID index number has changed, while the IP address looks the same. | The kernel fills the GID table in interface bring-up order. A hard-coded index now points to a different entry. | Select the GID by its attributes (version v2, the peer's IPv4 address and the expected netdev), not by its index number. Re-check the choice after every reboot or VLAN change. |
| 10. PFC is enabled on a priority that is not the RoCE class | PFC counters are on for priority 0 or another class, while RoCE traffic on priority 3 still drops. The management or storage traffic on that class stalls when a pause wave arrives. | PFC was enabled on the wrong priority, or on too many priorities. Pausing the management class freezes unrelated traffic, and the RoCE class stays unprotected. | Enable PFC only on priority 3 (mask `0 0 0 1 0 0 0 0`). Check the PFC enable mask on each port and confirm that priority 0 is not paused. |

Read the rows as a set of questions. Each row begins with a symptom you can see from the job or the switch, and each one names the question to ask first. If the symptom is a job that will not connect, start with the GID question. If the symptom is a slow rail with retries, start with the device question. The table works like a triage sheet, not a list of facts to memorize. Row 1 asks whether the two ends picked the same GID. Row 2 asks whether the process picked the right device. Row 4 asks whether pause frames are circulating in a loop. Start with the question that matches what you see, and the table will point you to the right layer.

---

### Hands-on lab

#### Venue and scope

You can run this lab on your own machine. It uses only the Python 3 standard library. The self-checking script is named `rocev2_transport_lab.py`, and it calls a helper module named `rocev2_transport.py`. The lab verifies all 25 quantitative checks from this part. Those checks cover RoCEv1 versus RoCEv2 header efficiency, IPv4-mapped GID resolution, DSCP and ECN byte encoding, the six Clos congestion points, and DCQCN threshold ordering. The script also validates the PFC frame constants, the PFC Watchdog, Go-Back-N versus Selective Repeat amplification, Source Flow Control and Congestion Signaling. The live host and switch commands earlier in this part were not run in the lab, because no fabric is attached to the build environment. They are reference patterns, and the lab checks the model behind them.

#### Step 1: Run the self-checking RoCEv2 transport and congestion management lab

Run the self-checking script from the folder that holds it:

```bash
python3 -B rocev2_transport_lab.py
```

The captured output below shows what a passing run looks like.

```text
=== Lab: RoCEv2 Transport and Congestion Management ===
  [PASS] RoCEv1 uses EtherType 0x8915 with a 40-byte IB GRH and 0-byte UDP header (74B non-payload overhead, 4170B wire frame, 98.23% efficiency)
  [PASS] RoCEv2-IPv4 uses UDP destination port 4791, 20B IPv4 + 8B UDP + 12B IB BTH + 4B ICRC + 18B L2 (62B overhead)
  [PASS] RoCEv2-IPv6 uses 40B IPv6 + 8B UDP + 12B IB BTH + 4B ICRC + 18B L2 (82B overhead, 4178B wire frame, 98.04% efficiency)
  [PASS] Expanding RoCEv2-IPv4 payload from 1024B to 4096B raises wire payload efficiency from 94.29% to 98.51%
  [PASS] BTH opcodes match the sample captures: RDMA Read Req=12, Read Resp Middle=14, ACK=17, PKey=65535
  [PASS] IPv4 10.20.4.15 maps to RoCEv2 GID 0000:0000:0000:0000:0000:ffff:0a14:040f
  [PASS] Semantic GID lookup distinguishes base eth0 (index 1) from VLAN eth0.100 (index 2) with identical IP 10.20.4.15
  [PASS] Semantic GID lookup rejects link-local RoCEv1 (fe80::) entries when routed RoCEv2 (v2) is required
  [PASS] DSCP 26 (AF31) with ECN ECT(0) '10' encodes to IP ToS byte 0x6a (106) and with CE '11' to 0x6b (107)
  [PASS] The ECN codepoints are all 4 values (00 Non-ECT, 01 ECT(1)/CNP, 10 ECT(0), 11 CE) and CNP opcode 129 (0x81)
  [PASS] QoS path validator confirms DSCP 26 -> TC 3 lossless/ECN alignment and catches L2 PCP=0 trust mismatches
  [PASS] The model defines all 6 Clos congestion points from local south-facing leaf to 5-stage super-spine links
  [PASS] DCQCN enforces progressive buffer threshold ordering XON (64 KB) < ECN_min (150 KB) <= ECN_max (1500 KB) < XOFF (3000 KB)
  [PASS] DCQCN marks ECN before PFC XOFF fires, and triggers XOFF pause (65535 quanta) only above XOFF threshold
  [PASS] PFC frame constants: EtherType 0x8808, opcode 0x0101, MAC 01:80:c2:00:00:01, C3 enable 0x0008, pause 65535/0
  [PASS] PFC Watchdog (Detection, Mitigation, Restoration) detects >50ms pause storm and drops queue/pause frames to protect upstream fabrics
  [PASS] At 400 Gbps and 20.48 us RTT (1,024,000 bytes / 1 MB BDP), Go-Back-N retransmits 250 packets (4096B MTU) for 1 drop vs 1 packet with Selective Repeat (250x amplification)
  [PASS] 1 straggler at 1s among 10 1ms tasks yields 1.010s serial JCT and 1.000s parallel JCT (999ms barrier stall)
  [PASS] SFC (IEEE 802.1Qdw) signals the source directly from the congested switch in 2.0 us vs 14.0 us for ECN+CNP (7.0x faster) with flow granularity
  [PASS] CSIG (draft-ravi-ippm-csig-01) inserts a Layer 2.5 tag carrying 3 signal types (min(ABW/C), min(ABW), max(PD)) and 4 bottleneck locator metadata fields
  [PASS] nvidia-smi topo -m distinguishes PIX (same PCIe root) from SYS (cross-NUMA) and baselines fec_uncorrected_blocks=0
  [PASS] ib_write_bw -d mlx5_0 -x 2 'Failed to modify QP to RTR' diagnoses VLAN GID index mismatch across peers
  [PASS] 60s bounded contention on prio3 records 47,829 rx_ecn_marked_prio3 delta, 412 rx_pfc_prio3, 14 tx_pfc_prio3, and fair ~89.2 / 87.1 Gb/s throttling
  [PASS] 5-layer evidence ladder isolates mlx5_1 device-selection fault (392 -> 156 Gb/s, 24 RETRY_EXC_ERR, 8.2s vs 2.1s) without touching PFC/ECN
  [PASS] 200G HDR (~25 GB/s line rate) ib_write_bw achieves 23,500.2 MB/s peak / 23,450.5 MB/s avg at 65,536B x 5,000 iterations

Summary: 25 passed, 0 failed out of 25 checks.
```

The last line gives the total. A run that reports 25 passed and 0 failed out of 25 checks matches the captured output. If your summary differs, compare your run against this output before you rely on the rest of the part.

---

### Common mistakes (part 6.24)

These five slips are easy to make at the start, so watch for them as you work through this part.

1. Treating a successful `ping` as proof that a RoCEv2 path is healthy. Standard ICMP `ping` tests 64-byte packets over whatever interface the kernel routing table selected. It never exercises GID table selection, the 9000-byte jumbo MTU, DSCP-to-CoS queue mapping, or GPUDirect PCIe locality. A passing ping only tells you that the IP path exists. It does not tell you that the RDMA path works. Treat ping as the first check in a short list, and never as the last one. The RDMA-specific checks in this part are the ones that catch the failures that matter for training.
2. Hard-coding a numeric GID index across all cluster nodes. The kernel assigns GID indices dynamically as interfaces and VLAN sub-interfaces come up. Index 2 on one node can therefore map to a different VLAN, or to a RoCEv1 entry on a peer. Resolve the GID index from semantic attributes instead, including protocol version, network device and IPv4 address.
3. Setting ECN marking thresholds above PFC `XOFF`, or setting `XOFF` equal to the maximum buffer. If the ECN threshold sits above `XOFF`, PFC pauses the entire traffic class before DCQCN ever sends a Congestion Notification Packet. If `XOFF` equals the maximum buffer with zero headroom, in-flight packets drop while the pause frame travels upstream.
4. Resetting live interface or switch counters during an active investigation. Clearing shared hardware counters destroys the historical baselines that other operators and monitoring agents depend on. Record UTC timestamps with `date -u`, and compute counter deltas between snapshots instead.
5. Running `tcpdump` on a host ConnectX interface and expecting to see hardware-offloaded RoCEv2 payloads. Hardware-offloaded RDMA bypasses the Linux kernel networking stack completely, so `tcpdump` never sees that traffic. Use `ibdump` on the RDMA device, or configure switch port mirroring filtered on UDP port 4791, to inspect InfiniBand transport headers and CNPs.

---

### Exercises

The reference block after the six exercises gives every function signature, input parameter and target verification output. Check it when you want to confirm an expected value. Work through the exercises in order, because later ones reuse numbers from earlier ones.

1. Header overhead. Take a 4096-byte payload and calculate the non-payload bytes for RoCEv1. Calculate the wire frame size for RoCEv1. Calculate the payload efficiency for RoCEv1. Repeat the same three calculations for RoCEv2 over IPv4 and then over IPv6. Repeat the calculation at 1024 bytes. Then explain why RoCEv2 over IPv4 saves 12 bytes per packet compared with RoCEv1, while adding full Layer 3 routability.
2. A GID index after a VLAN change. A host shows four `show_gids` rows for `mlx5_0` port 1, from base interface `eth0` and VLAN interface `eth0.100`. Write out the 128-bit IPv4-mapped RoCEv2 GID for the host address. Then explain why `ib_write_bw` with a hard-coded `-x 2` failed to move the Queue Pair to the Ready to Receive state.
3. The ToS byte and the buffer thresholds. Compute the hexadecimal IP ToS byte for DSCP 26 with ECN-capable marking. Compute it again with Congestion Experienced marking. Give the BTH opcode of a CNP, and give the ECN bits it carries. Then say what the switch queue does at 40 KB of occupancy. Do the same for 500 KB and for 3200 KB, using the standard DCQCN profile.
4. Six congestion points and a pause storm. List the six Clos congestion points. Explain why spine load balancing cannot help with local leaf congestion. Explain why it cannot help with incast at the destination server. Then trace the three blocks of the PFC Watchdog when a downstream GPU port starts a pause storm lasting more than 50 milliseconds.
5. One dropped packet and one slow task. Show why a single dropped 4096-byte packet on a 400 Gbps path with a 20.48 microsecond round-trip time makes Go-Back-N retransmit 250 packets. Then count how many packets Selective Repeat retransmits. Finally, compute the serial and the parallel job completion time when one of ten 1-millisecond tasks stalls for 1 second.
6. Faster congestion signals. Calculate how much faster Source Flow Control notifies the sender than ECN plus CNP, using the sample hop delays. Explain why SFC avoids the round-trip delay. Explain why SFC avoids class-wide head-of-line blocking. Finally, name the three CSIG signal types and the four bottleneck locator fields.

```text
Exercise function signatures and expected verification targets (reference script `rocev2_transport.py`):
  - Ex 1 (compare_roce_encapsulation):   RoCEv1 (0x8915) = 74 B overhead (4170 B wire frame, 98.23% efficiency at 4096 B); RoCEv2-IPv4 (UDP 4791) = 62 B overhead (saves 12 B by replacing 40 B GRH with 20 B IPv4 + 8 B UDP; efficiency rises from 94.29% at 1024 B to 98.51% at 4096 B); RoCEv2-IPv6 = 82 B overhead (4178 B wire frame, 98.04% at 4096 B).
  - Ex 2 (ipv4_to_rocev2_gid):           ipv4_to_rocev2_gid("10.20.4.15") -> "0000:0000:0000:0000:0000:ffff:0a14:040f"; ib_write_bw -d mlx5_0 -x 2 failed with "Failed to modify QP to RTR" because index 2 bound to eth0.100 on one host and a mismatched VLAN or v1 (fe80::) entry on the peer.
  - Ex 3 (build_ip_tos_byte / DcqcnBufferProfile): DSCP 26 + ECN 10 = 0x6a (106); DSCP 26 + ECN 11 = 0x6b (107); CNP uses IB BTH opcode 129 (0x81) and ECN = 01. For XON = 64 KB, ECN = 150 to 1500 KB, XOFF = 3000 KB: 40 KB -> PFC XON (timer = 0); 500 KB -> ECN CE = 11 mark (no PFC); 3200 KB -> PFC XOFF (timer = 65535).
  - Ex 4 (SIX_CLOS_CONGESTION_POINTS):   (1) Local leaf south-facing, (2) Leaf-to-spine, (3) Spine-to-leaf, (4) Leaf-to-server egress, (5) Spine-to-super-spine, (6) Super-spine-to-spine. PFC Watchdog (Detection > 50 ms, Mitigation drop or forward, Restoration) stops LeafC -> GPU102 pause storms from freezing SpineA -> LeafA and LeafB.
  - Ex 5 (calculate_retransmission_amplification(400.0, 20.48, 4096, 1) and calculate_jct_tail_latency(10, 1.0, 1000.0)): BDP = 1,024,000 B (1 MB) = 250 packets -> Go-Back-N retransmits 250 packets vs 1 for Selective Repeat (250x). For 1 straggler at 1000.0 ms among 10 x 1.0 ms tasks: serial JCT = 1.010 s, parallel JCT = 1.000 s (999 ms stall).
  - Ex 6 (compare_congestion_signaling_latency(2.0, 6.0, 8.0)): SFC = 2.0 us vs ECN+CNP = 14.0 us (6.0 + 8.0 us) -> 7.0x speedup. CSIG (draft-ravi-ippm-csig-01) L2.5 tag carries 3 signal types (min(ABW/C), min(ABW), max(PD)) and 4 locator fields (capacity, stage, device ID, link ID uplink or downlink).
```

The block lists the target values to check your answers against. Read the targets as a way to confirm your own arithmetic, not as the only correct path to an answer. If your value matches the target, you can move on. If it does not, find the step where your number first differs from the one listed. Most differences come from a unit slip, such as bytes where the target uses kilobytes, so check units before you check logic.

---

### Interview angles (part 6.24)

1. Diagnosing wild AllReduce step-time swings when SNMP link utilization looks idle and drop counters are zero. Interviewers present an 8,000-GPU RoCEv2 cluster where NCCL AllReduce steps swing from 10 ms to 500 ms. At the same time, 60-second SNMP polling shows under 40 percent utilization and zero interface drops. Synchronized GPU incast microbursts fill switch buffers in microseconds. You would never see that in averages taken over a minute, because the averages smooth the burst out completely. Check high-frequency gNMI buffer histograms, `mlnx_perf` per-second congestion events, `ethtool -S` priority-3 ECN and PFC counters, and switch `Tx Pause` counts. If PFC triggers with few ECN marks, lower the switch ECN minimum threshold so DCQCN throttles senders before PFC halts the queue.
2. Walking the 5-layer evidence ladder when `ping` and SSH succeed after a VLAN change but NCCL fails to initialize RDMA. Rather than guessing at PFC settings or numeric GID flags, walk from Layer 1 to Layer 5 in order. Stop at the first layer that looks wrong. Verify physical link state and zero uncorrected FEC blocks at Layer 1. Next, check `ip route get` and the 9000-byte jumbo MTU on every VLAN and switch hop at Layer 2. At Layer 3, inspect `show_gids` and `ibv_devinfo` to see whether the VLAN change shifted GID table positions. If one peer selected a link-local RoCEv1 or mismatched VLAN entry, it fails with `Failed to modify QP to RTR`. Finally, confirm DSCP-to-CoS queue mapping at Layer 4 and GPU-to-NIC PCIe affinity in `nvidia-smi topo -m` at Layer 5.
3. Comparing ECN, PFC, DCQCN, Source Flow Control and Congestion Signaling across latency, granularity and failure modes. Start with end-to-end, flow-based ECN, which avoids head-of-line blocking but leaves an ECN-only queue lossy during the CNP round-trip delay. Contrast that with hop-by-hop, class-based PFC, which prevents drops but risks head-of-line blocking and pause storms that need a PFC Watchdog. Show how DCQCN orders `XON < ECN < XOFF`, so ECN handles routine contention while PFC catches microbursts. Then explain how IEEE 802.1Qdw Source Flow Control signals the sender directly from the congested switch, per flow, and how CSIG embeds Layer 2.5 bottleneck telemetry that the receiver reflects.

Each of these answers starts with the mechanism and ends with the tool that checks it. Practice saying the mechanism first, so the interviewer hears the reasoning before the product names.

---

### Checkpoint questions (part 6.24)

<details>
<summary>**1. Why does RoCEv2 scale better than TCP-based storage or data transports across thousands of GPUs, and what networking challenge does its traffic pattern introduce?**</summary>

RoCEv2 wraps InfiniBand transport headers inside UDP and IP frames on destination port 4791. The NIC handles segmentation and Direct Memory Access itself, so the host CPU and OS kernel stay out of the data path. The catch is that synchronized GPU collectives create high-bandwidth elephant flows with low entropy. Those bursts cause incast congestion across Clos fabric links and slow down Job Completion Time.
</details>

<details>
<summary>**2. How is Job Completion Time defined in an AI training cluster, and what are the exact serial and parallel JCT values when 1 out of 10 tasks experiences a 1-second tail latency instead of 1 millisecond?**</summary>

Job Completion Time is the job end time minus the job start time. A parallel collective waits for its slowest straggler. When nine tasks take 1 ms and one takes 1 second, serial execution takes 1.010 seconds. Parallel execution takes 1.000 second, and the other nine tasks sit idle for 999 ms at the barrier. If you run the numbers yourself, you will see why the parallel case looks so much shorter.
</details>

<details>
<summary>**3. Contrast the wire header stacks of native InfiniBand, RoCEv1 and RoCEv2, including the exact EtherType and UDP port numbers.**</summary>

A native InfiniBand frame carries an 8-byte Local Routing Header, an optional 40-byte Global Routing Header and a 12-byte Base Transport Header. The payload follows, then a 4-byte Invariant CRC and a 2-byte Variant CRC. RoCEv1 swaps the Local Routing Header for an Ethernet II header with EtherType 0x8915, keeps the 40-byte Global Routing Header, and stays inside Layer 2. RoCEv2 swaps the Global Routing Header for a 20-byte IPv4 or 40-byte IPv6 header plus an 8-byte UDP header on destination port 4791.
</details>

<details>
<summary>**4. What fields are carried inside the 12-byte InfiniBand Base Transport Header, the 16-byte RETH and the 4-byte AETH in RoCEv2 packets?**</summary>

```text
RoCEv2 inner RDMA transport headers:
  - IB BTH (12 B): Opcode (12 Read Req, 14 Read Resp Middle, 17 ACK, 129 / 0x81 CNP), Solicited Event, MigReq, Pad Count,
                   Header Version, Partition Key (PKey = 65535 default), Dest QP (24-bit), AckReq (1-bit), PSN (24-bit).
  - RETH (16 B):   Virtual Address (8 B, e.g. 0x00007ff9de5f4000), Remote Key (4 B, e.g. 0x00207100), DMA Length (4 B, e.g. 65536).
  - AETH (4 B):    Syndrome (ACK vs NAK, OpCode, Credit Count) + Message Sequence Number (MSN of last completed message).
```
</details>

<details>
<summary>**5. Walk through the three phases of an RDMA Write session (13 steps) and an RDMA Read session (11 steps) over RoCEv2.**</summary>

Phase 1 is a three-step Connection Manager handshake in which the client and server exchange Queue Pair Numbers. That moves the Queue Pair through the INIT, RTR and RTS states. Phase 2 moves the data. RDMA Write uses six steps to exchange size, address and memory region information before it pushes data with ACKs. RDMA Read uses four steps to send one read request and stream the data back. Phase 3 closes the session with a four-step bidirectional disconnect handshake.
</details>

<details>
<summary>**6. Why can a single RoCEv2 physical port expose multiple GID table entries, and why is hard-coding a numeric GID index dangerous in automation?**</summary>

A port's GID table gets a separate entry for each RoCE version, each IPv4 or IPv6 address, and each network device. Those devices include base interfaces, VLAN sub-interfaces and SR-IOV Virtual Functions. The kernel assigns indices in the order interfaces come up at boot, so index 2 can be a RoCEv2 VLAN entry on one host and a RoCEv1 entry on a peer. Automation should query `show_gids` and match protocol version `v2`, the device name and the IPv4 address, rather than rely on a number.
</details>

<details>
<summary>**7. How do you distinguish the owner of an RDMA failure from Completion Queue status codes: IBV_WC_SUCCESS, IBV_WC_RETRY_EXC_ERR, IBV_WC_REM_ACCESS_ERR and IBV_WC_LOC_LEN_ERR?**</summary>

`IBV_WC_SUCCESS` is the only status that proves an RDMA transfer completed end to end. `IBV_WC_RETRY_EXC_ERR` means the sender used up its transport retries without receiving an ACK. That points to fabric drops, a mismatched GID, MTU or VLAN, or a bad optic. `IBV_WC_REM_ACCESS_ERR` is a remote Memory Region or RKey permission error. Finally, `IBV_WC_LOC_LEN_ERR` is a bug in the local application's buffer length.
</details>

<details>
<summary>**8. What do Base lid: 0 and SM lid: 0 mean in ibstat output on a 400G RoCEv2 port compared to a 200G HDR InfiniBand port?**</summary>

On native InfiniBand, a centralized Subnet Manager assigns non-zero Local Identifiers, such as `Base lid: 32` and `SM lid: 1`. On a 400G RoCEv2 port, `Base lid: 0` and `SM lid: 0` are normal when the port shows `Active` and `LinkUp`, because RoCEv2 routes with standard IP and GIDs. On InfiniBand, a zero LID instead points to a broken Subnet Manager path.
</details>

<details>
<summary>**9. Describe all six Clos congestion points identified in AI data center networks and explain which ones cannot be solved by fabric load balancing alone.**</summary>

The six points are local leaf south-facing links, leaf-to-spine uplinks, spine-to-leaf downlinks, leaf-to-server egress downlinks, spine-to-super-spine uplinks, and super-spine-to-spine downlinks. Load balancing cannot fix Point 1, because local leaf switching never reaches a spine. It also cannot fix Point 4, because flows from several spines still converge on one destination server NIC link.
</details>

<details>
<summary>**10. How are the 8 bits of the IP DSCP/ToS field partitioned for QoS and ECN, and what do each of the four 2-bit ECN values signify?**</summary>

The upper 6 bits carry the DSCP value, such as DSCP 26 or DSCP 24 for Traffic Class 3. The lower 2 bits carry the ECN state. Codepoint 00 means Non-ECT, so switches drop packets on congestion. Codepoints 01 and 10 mean ECN-capable transport, and 01 also marks outbound CNPs. Codepoint 11 means a congested transit switch set Congestion Experienced. You can read the two bits as a pair, which tells you the state at a glance.
</details>

<details>
<summary>**11. What is the exact wire format of a RoCEv2 Congestion Notification Packet, who generates it, and why is a queue with only ECN enabled still considered a lossy queue?**</summary>

When the destination RDMA NIC receives a packet marked `ECN = 11`, it sends a Congestion Notification Packet back to the sender on UDP port 4791. The CNP carries ECN bits set to `01`, InfiniBand BTH opcode 129, and the congested Queue Pair number. An ECN-only queue stays lossy because the marked packet has to reach the receiver, and the CNP has to return, before throttling starts. A rapid microburst can overflow the switch buffer during that round-trip delay.
</details>

<details>
<summary>**12. Detail the Layer 2 frame fields of an IEEE 802.1Qbb Priority Flow Control XOFF and XON frame for Traffic Class 3.**</summary>

A PFC frame goes to the link-local multicast MAC `01:80:c2:00:00:01`, with the switch port's source MAC. It uses EtherType `0x8808`, control opcode `0x0101`, and a 2-octet Class Enable Vector set to `0x0008` for Class 3. Its 16-octet time field sets the Class 3 pause timer to `65535` quanta in an `XOFF` frame. An `XON` frame sets that timer to `0` when buffer occupancy drops below the `XON` threshold. You can tell the two frames apart by their timer values alone.
</details>

<details>
<summary>**13. What are the two major operational problems with PFC in AI fabrics, and how do the three functional blocks of the PFC Watchdog mitigate a PFC storm?**</summary>

PFC causes head-of-line blocking, because it pauses every flow in Traffic Class 3. It can also cascade into pause storms or cyclical buffer deadlocks across switches. The PFC Watchdog has three blocks. Detection flags a port that stays paused beyond a storm threshold such as 50 ms. Mitigation drops queued packets and incoming pause frames so the pause stops spreading upstream. Restoration brings back normal lossless operation once the pause frames subside.
</details>

<details>
<summary>**14. How does DCQCN order the XON, ECN and XOFF buffer thresholds, and what five steps occur inside a switch when it receives a PFC pause frame?**</summary>

DCQCN orders the thresholds as `XON < ECN < XOFF < Max Buffer`, for example 64 KB for `XON`, 150 to 1500 KB for ECN marking, and 3000 KB for `XOFF`. That order lets ECN slow flows before PFC pauses the link. When a switch receives a PFC frame on an egress port, it pauses that egress queue. Its ingress ports then build up lossless buffer until they cross `XOFF`, and they send new PFC frames upstream.
</details>

<details>
<summary>**15. Why does a single packet drop on a 400 Gbps RoCEv2 link with a 20.48 microsecond RTT cause a 250x retransmission amplification under Go-Back-N compared to Selective Repeat?**</summary>

At 400 Gbps over a 20.48 microsecond RTT, the bandwidth-delay product in flight is 1,024,000 bytes, or 250 packets of 4096 bytes. Under Go-Back-N, losing packet 1 makes the receiver discard the 249 following packets, so the sender retransmits all 250. Selective Repeat instead buffers the 249 intact packets and retransmits only the single lost packet. You can check the arithmetic by multiplying 250 packets by 4096 bytes, which gives 1,024,000 bytes.
</details>

<details>
<summary>**16. How does Source Flow Control (IEEE 802.1Qdw) work, and what two advantages does it hold over ECN and traditional PFC?**</summary>

When a switch crosses its SFC threshold, it trims the packet payload, swaps the source and destination IP addresses, and sends a flow-specific SFC signal straight back to the ingress leaf and sender. That removes the forward-plus-return round trip that ECN needs. It also slows only the congested flow, where PFC would pause the whole traffic class.
</details>

<details>
<summary>**17. Where is the Congestion Signaling (CSIG, draft-ravi-ippm-csig-01) tag located in a packet, and what three sections and four locator metadata fields does it carry?**</summary>

The CSIG tag sits at Layer 2.5, between the Layer 2 Ethernet header and the Layer 3 IP header, and the receiver reflects it back to the sender. Its three sections are Signal Type (`min(ABW/C)`, `min(ABW)`, `max(PD)`), Signal Value, and Locator Metadata. The Locator Metadata records bottleneck capacity, stage, device ID, and uplink or downlink identification.
</details>

<details>
<summary>**18. In a slow-throughput investigation where out_of_buffer and rx_discards_phy are both 0, what NIC counters prove that RoCEv2 congestion control is actively throttling the workload?**</summary>

Check per-second deltas from `mlnx_perf` and `ethtool -S` for `rx_prio3_congestion_events`, `rx_ecn_marked_prio3`, `rx_pfc_prio3` and `tx_pfc_prio3`. Also check the RDMA hardware counters `np_ecn_marked_roce_packets` and `rp_cnp_handled`. Zero physical drops means DCQCN and PFC throttled the sender's injection rate before the buffer overflowed.
</details>

<details>
<summary>**19. Why does running tcpdump on a ConnectX host network interface miss hardware-offloaded RoCEv2 data packets, and what two methods reliably capture UDP 4791 traffic and CNPs?**</summary>

Hardware-offloaded RDMA moves data and CNP frames between the NIC ASIC and PCIe memory. That bypasses the Linux kernel `sk_buff` path where `tcpdump` listens. To capture UDP 4791 traffic and BTH opcodes, use NVIDIA's `ibdump` utility on the RDMA device, or mirror the switch port via SPAN to an external analyzer. If you need those packets, you know which two tools to reach for.
</details>

<details>
<summary>**20. In the rail troubleshooting scenario, a process run with ib_write_bw -d mlx5_1 -i 1 achieved 156 Gb/s with 24 RETRY_EXC_ERR completions in 8.2s instead of 392 Gb/s in 2.1s. Why was tuning switch ECN/PFC the wrong action?**</summary>

Suppose you walk the evidence ladder for that run. You would find that the physical links and 9000-byte MTUs were clean. It isolated the first divergence at Layer 3, where `-d mlx5_1` forced traffic onto the secondary, cross-socket NIC rail instead of `-d mlx5_0`. Changing the argument to `-d mlx5_0` restored 392 Gb/s in 2.1 seconds with zero retries. The fault was endpoint selection in the process, not switch congestion policy, so tuning ECN or PFC would have been the wrong fix.
</details>

---

### What was checked and what was not

The lab output above came from a local run of the self-checking script. The host commands, the `ibstat` and `ethtool` output, the `ib_write_bw` results, and the switch CLI blocks were not run on live GPU or switch hardware. Treat them as reference patterns. The numbers from the contention test, the rail test and the timestamped counters are sample values from the source material. Check them against your own fabric before you use them as a target.

The point about Selective Repeat support on specific NIC models (ConnectX-6 Dx, ConnectX-7 and BlueField-3) comes from the source material. Confirm it against your card's firmware and driver release notes before you rely on it.

---

## 6.25 PFC, ECN and DCQCN in depth

### Basics before you start

In simple words, this part explains how an AI network slows down the right senders, and how it stops one class of traffic when the warning comes too late. Four mechanisms work together. Each one has a small job. Here are the terms you need first.

- Queue. A waiting line inside a switch. Packets wait in a queue for their turn to leave on an output port.
- Buffer. The memory a switch uses to hold queued packets.
- Congestion. The state where packets arrive faster than a port can send them out. The queue starts to grow.
- ECN (Explicit Congestion Notification). A 2-bit field in the IP header. A switch sets it to a "congestion happening" value when a queue gets long. The packet still goes through. It is marked, not dropped.
- CNP (Congestion Notification Packet). A short RoCEv2 message that the receiving NIC sends back to the sender after it sees a marked packet. It tells the sender to slow down.
- DCQCN (Data Center Quantized Congestion Notification). The control loop that uses ECN marks and CNPs to lower the send rate of one RDMA flow.
- PFC (Priority Flow Control). A Layer 2 pause message. It stops one priority class on one link for a short time. A priority class is one of eight traffic lanes, numbered 0 to 7.
- Pause frame. The actual PFC message. It names the priority classes to stop and how long to stop them.
- Quanta. The unit of pause time. One quantum is 512 bit-times on the link. A bit-time is the time it takes to send one bit.
- XOFF and XON. XOFF means "stop sending." XON means "you can start again." In a PFC frame, a timer value above zero means stop, and a timer of zero means go.
- Headroom. Extra buffer kept free above the XOFF point. It catches the packets that are already on the cable when the pause starts.
- DSCP (Differentiated Services Code Point). A 6-bit marking in the IP header. It tells the switch which traffic class a packet belongs to.
- Head-of-line blocking. One blocked packet or flow holds up every packet queued behind it on the same lane.
- Watchdog. A timer in the switch that notices a pause that never ends, and then breaks it.

A tiny example makes the pieces fit. Two GPU servers send a burst to the same receiver. The receiver's leaf switch queue starts to grow. It crosses the ECN point, so the switch marks packets. The receiver sends CNPs back, and both senders slow down. The queue stops growing. If the burst is too fast and the queue still reaches the XOFF point, the switch sends PFC pauses upstream as the last safety net.

### Why this matters for AI infrastructure

Imagine you are on call for an AI cluster that looks healthy on every dashboard. Every optical link is up, and every packet-drop counter reads zero. Yet a training run has slowed to a crawl during an AllReduce or all-to-all collective. A collective is a coordinated exchange in which every GPU trades data with the others. The dashboards cannot tell you why. That gap between what the dashboards show and what the training run feels is the situation this part prepares you for. Before you change any switch setting, you need a clear picture of how the network protects itself from congestion.

The stall usually begins at a single port. Think of a supermarket checkout lane where one cashier has stopped. One receiver-facing leaf egress port, which is the switch port that hands packets to the receiving server, fills its queue and starts sending PFC pause frames. Within microseconds, the upstream switch ingress buffers fill too, because they can no longer empty into the blocked port. Those buffers then send pause frames of their own to the switch before them. The jam moves backward one hop at a time, like a line of cars that stops because the car at the front has stopped. Every GPU worker whose traffic shares that traffic class is caught in the jam, even when its own flow never touched the original bottleneck.

The opposite failure hurts just as much. Suppose you turn PFC off to escape the jam. Short microbursts, which are brief spikes in which many senders hit one port at once, then overflow the queue, and RoCEv2 packets are dropped. RoCEv2 carries RDMA over ordinary UDP and IP networks, so the adapters depend on the network not to lose packets. When a packet is lost, the hardware uses Go-Back-N retransmission, which means it resends from the lost packet onward. Under heavy loss, those resends pile up into a storm across the 400 Gbps or 800 Gbps rails. A rail is the high-speed link from each GPU into the fabric.

Preventing both failures takes two mechanisms working together on every adapter and every switch hop. The first is a closed loop built from ECN and DCQCN. ECN works like a road sign that warns drivers before the traffic jam, so the warning arrives while there is still room to slow down. In the loop, a congested switch marks the IP ECN field to Congestion Experienced. The destination adapter then returns a RoCEv2 Congestion Notification Packet to the sender. The sender's hardware Reaction Point, which is the part of the adapter that controls the send rate, throttles that one Queue Pair before the buffers fill. A Queue Pair is the pair of send and receive queues that carries one RDMA connection.

Think of the two mechanisms as a team with different reaction times. ECN is the early warning that asks a sender to ease off a little. PFC is the emergency brake that stops a lane when the warning came too late. The team works only when both parts are present and configured. If one part is missing, the other has to carry more load than it was designed for. The first sign is usually a counter that climbs in the wrong place.

The second mechanism is Priority Flow Control, a link-local, hop-by-hop Layer 2 circuit breaker. It pauses one priority class at a time. It also reserves enough headroom buffer to absorb the bytes already in flight along the cable and transceiver pipeline.

```text
Coordinated RoCEv2 congestion control architecture:
  1. ECN + DCQCN (RFC 3168 / RoCEv2):
     - Switch marks the 2-bit IP ECN field to 11 (Congestion Experienced, CE)
     - Destination NIC returns CNP (InfiniBand BTH opcode 129 / 0x81, UDP port 4791)
     - Sender NIC Reaction Point (RP) throttles only the offending Queue Pair (QP)
  2. Priority Flow Control (PFC, IEEE 802.1Qbb):
     - Link-local Layer 2 MAC control frame (EtherType 0x8808, opcode 0x0101, dst MAC 01:80:C2:00:00:01)
     - Pauses a single 802.1p priority class (0 to 7) for 0 to 65,535 quanta (512 bit-times per quantum)
     - Reserves flight-time headroom buffer for cable + transceiver + ASIC pipeline delay
```

The rest of this part treats ECN and PFC as one design, not as two features you can choose between. Each one covers the weakness of the other. The part works out the PFC frame format, the pause timing, and the buffer headroom a cable needs. It follows the ECN marking curve and the DCQCN rate-cut and recovery steps. It ends with the PFC Watchdog, the newer signaling standards, and a production diagnostic workflow. Earlier material in this chapter covers the RoCEv2 transport and the queuing and QoS ideas that this part relies on.

### Prerequisites and outcomes

Imagine you are reading your first switch capture and a pause frame looks strange. Before you start, review the queuing, QoS, ECN, PFC and Data Center Bridging (DCB) basics. DCB is the family of Ethernet standards that makes a network lossless for storage and AI traffic. Then review the RDMA fundamentals and the RoCEv2 transport part earlier in this chapter.

The part walks through the six points where a Clos fabric, which is a layered network of leaf and spine switches, can congest. It explains why RoCEv2 needs coordinated congestion control. It decodes a PFC pause frame field by field and works out pause durations on links from 100 Gbps to 800 Gbps. It sizes lossless buffers from cable length, transceiver delay and MTU, and it shows how to read `mlnx_qos` output. It traces the ECN and DCQCN loop and the PFC Watchdog. It ends with the `ethtool -S` and `mlx5_cnp_stats` counters you use to isolate a pause tree in production.

---

### 1. The six Clos congestion points and why RoCEv2 needs two loops

Suppose several GPU servers start sending at line rate, which means at the full speed of their network link. That link might run anywhere from 100 Gbps to 800 Gbps. When they all start at the same moment, short microbursts appear. Equal-Cost Multi-Path (ECMP) is the switch feature that spreads flows across equal parallel paths by hashing each flow's identifiers. When two heavy flows hash onto the same path, that path overloads. The switch egress queues, which are the waiting lines for each outgoing port, start to overflow. Engineers usually notice this first as a spike in collective latency, even on a Clos topology that is not oversubscribed. A topology is oversubscribed when its downlinks can carry more traffic than its uplinks can pass on.

Engineers often ask why the latency spike shows up before any drop counter moves. The reason is that a queue fills and slows traffic well before it overflows. Latency is the first symptom, and drops come only after the buffer runs out of room. Watch latency and the queue depth together, and you will often see the problem before the drops start.

RoCEv2 wraps InfiniBand transport headers inside connectionless UDP packets, so the network sees ordinary datagrams sent to destination port 4791. Plain Ethernet offers neither the windowing that limits how many packets can be in flight nor the reliable retransmission that InfiniBand has built in. That gap matters. Congestion can build at six distinct points in a Clos fabric, in both two-tier and three-tier designs. A two-tier fabric has leaf and spine layers. A three-tier fabric adds a super-spine layer above them.

```mermaid
flowchart TB
    subgraph SuperSpine["Super-Spine Tier"]
        SSA["SuperSpineA"]
        SSB["SuperSpineB"]
    end
    subgraph Spine["Spine Tier"]
        SA["SpineA"]
        SC["SpineC"]
    end
    subgraph Leaf["Leaf Tier"]
        LA["LeafA"]
        LB["LeafB"]
        LD["LeafD"]
    end
    S1["GPU Server 1"] -->|"100-800G"| LA
    S2["GPU Server 2"] -->|"100-800G"| LA
    LA -->|"CP1: Local Leaf Link"| ST["Local Storage / Peer"]
    LA -->|"CP2: Leaf-to-Spine"| SA
    LB -->|"Line Rate"| SA
    SA -->|"CP3: Spine-to-Leaf"| LD
    LD -->|"CP4: Leaf-to-Server"| S4["Receiver GPU Server"]
    SA -->|"CP5: Spine-to-SuperSpine"| SSA
    SSA -->|"CP6: SuperSpine-to-Spine"| SC
```

The table below lists each congestion point, the path that leads to it, and what the queue shows once it fills. Read it row by row, and keep the topology diagram above it in view.

| Congestion point | Topology path | How congestion arises | Immediate symptom on queue |
|---|---|---|---|
| 1. Local leaf link congestion (CP1) | Two servers on LeafA to the south-facing storage or compute link on LeafA | Local switching bypasses spine load balancing. Two line-rate flows converge on one south-facing port. | The south-facing egress queue on LeafA fills rapidly in an N-to-1 local incast |
| 2. Leaf-to-spine link congestion (CP2) | Two servers on LeafA to the same uplink from LeafA to SpineA | ECMP hash collision places multiple high-entropy elephant flows onto the same LeafA to SpineA uplink | The northbound uplink queue on LeafA builds occupancy, while parallel uplinks to SpineB sit idle |
| 3. Spine-to-leaf link congestion (CP3) | Server on LeafA plus server on LeafB, through SpineA, to a single downlink to LeafD | Flows arrive on separate spine ingress ports without contention, then collide on the single SpineA to LeafD downlink | The southbound transit spine queue on SpineA to LeafD crosses the ECN and PFC thresholds |
| 4. Leaf-to-server link congestion (CP4) | Server on LeafA via SpineA plus server on LeafB via SpineB, to LeafD, then to the receiver server | Perfect spine load balancing delivers 2x line rate cleanly to LeafD. That exceeds the capacity of the single receiver NIC link. | The final egress leaf queue on LeafD to the server saturates in a classic destination incast |
| 5. Spine-to-super-spine link congestion (CP5) | Servers on LeafA and LeafB, through SpineA, to a single uplink to SuperSpineA | Multi-pod traffic in a 3-tier fabric hashes onto the same SpineA to SuperSpineA link, while SuperSpineB is underutilized | The northbound spine-to-super-spine queue builds backpressure toward the lower pod |
| 6. Super-spine-to-spine link congestion (CP6) | Servers across LeafA, LeafB and LeafE, through SpineA or SpineB and SuperSpineA, to SpineC | Traffic spreads cleanly upward to SuperSpineA. Then it converges onto a single SuperSpineA to SpineC downlink | The core-to-pod downlink queue on SuperSpineA becomes the fabric bottleneck |

Look at the six rows again, and a pattern appears. Nearly every point is a case of many flows converging on one port. When a queue fills, ask how many flows feed it and which port they all share.

Take CP4 as a worked example. Traffic from two different spines can reach the same leaf at the same moment. The receiving server's link can take only one line-rate stream. The leaf's egress queue for that server grows, even though both spines did their jobs correctly. The fix is not inside the spines. The pressure lands at the receiver-facing queue, so that is where ECN marking and PFC have to be ready.

#### Why neither ECN alone nor PFC alone suffices

A common design question is why AI Ethernet fabrics run both ECN and PFC instead of picking one. Relying on ECN alone leaves the fabric open to drops during fast microbursts, because the warning arrives too late. Relying on PFC alone brings head-of-line blocking, in which one blocked flow holds up the unrelated flows queued behind it. It can also build fabric-wide pause trees that freeze GPU jobs that had nothing to do with the jam.

ECN is an end-to-end control loop, and a loop takes time. Picture a road sign that warns about a jam ahead. The warning helps only after the driver reads it and slows down. When SpineA marks a packet on its congested link to LeafD, that packet must first finish the forward path through LeafD to the destination server. The destination adapter then generates a CNP, and the CNP must travel the reverse path back to the sender before transmission slows down. During that round trip, a sudden incast burst can fill the rest of the switch buffer and drop packets. Incast means many senders converging on one receiver at once. A queue with only ECN enabled can still drop packets during fast transients, so it counts as a lossy queue.

On a healthy fabric, the ECN loop does most of the work quietly. Marks appear on the congested queue, CNPs come back to the senders, and the senders ease their rates before the buffers ever approach XOFF. PFC counters stay near zero in that situation. When the PFC counters start climbing while the ECN marks stay quiet, the loop has broken somewhere, and the rest of this part shows you where to look.

PFC acts at once, but only across one link at a time. It is a local brake with a red light. The receiving port says stop, and the neighbor stops sending that one lane before the buffer overflows, which keeps the queue lossless. PFC has no idea which flow caused the jam. It stops every packet on the congested priority class on that link. If one congested flow triggers PFC on priority 3, every unrelated flow sharing priority 3 on that link waits behind it. That waiting is head-of-line blocking. If the pauses keep going, they spread backward into a fabric-wide pause tree.

DCQCN resolves this tension by using both mechanisms, each at its own level, over DSCP. DSCP, the Differentiated Services Code Point, is the marking in the IP header that tells switches which traffic class a packet belongs to. ECN acts first, at a lower buffer threshold, and it slows only the sender Queue Pairs that caused the congestion. PFC sits higher in the buffer as a last-resort safety net. It catches microbursts before any packet is dropped.

In practice, keep both mechanisms enabled on the lossless priority. Treat PFC as the backstop that catches what ECN missed, and do not treat it as the first response.

A useful test for any proposed change is to ask which mechanism it affects and which one it leaves alone. A change to the ECN thresholds should leave the PFC headroom intact. A change to the PFC thresholds should leave the ECN order intact. Keeping that separation clear makes each change easier to review and to undo.

---

### 2. Priority Flow Control frame format, quanta math and buffer headroom

#### 2.1 From global pause to per-priority pause

Consider what happens when a receiver buffer fills on an older Ethernet link. The classic answer was to stop the whole wire. That also stops SSH sessions, BGP keepalives (the small messages routers send to confirm that a neighbor is alive), storage traffic and RDMA collectives. Operators lose control-plane visibility at the exact moment the cluster is congested, which is the moment they most need it.

The original Ethernet flow control, IEEE 802.3x Global Pause, works like one red traffic light across the whole physical link, so every lane stops together. IEEE 802.1Qbb Priority Flow Control, or PFC, replaces that single light with eight separate lanes, one for each priority. The lanes match the 3-bit IEEE 802.1p Priority Code Point, which is the priority tag inside an Ethernet frame, or the DSCP classes mapped to them. When Queue 3 crosses its XOFF threshold on a receiving switch port, the receiver sends a Layer 2 MAC Control frame upstream. XOFF is the level at which the receiver asks for a pause. That frame tells its link partner to pause only Priority 3. The other seven priorities keep transmitting at full line rate.

#### 2.2 Wire-level anatomy of an 802.1Qbb PFC XOFF and XON frame

Suppose a switch port sends a malformed pause frame, or it enables the wrong class bitmask, which is the field that says which priorities to pause. The upstream peer then misbehaves in one of two ways. It may ignore the pause and drop RoCEv2 packets, or it may halt the wrong priority queue. Either way, the symptoms look like a network problem with no obvious cause. A packet capture is the best tool here, and reading it means knowing the exact byte layout on the wire.

A PFC frame is a 64-byte Layer 2 Ethernet MAC Control frame. It is addressed to the link-local peer, the device at the other end of the cable. Switches never forward it across bridges or routers, so the pause stays on that one link. That is why PFC works hop by hop.

The destination address matters more than it first appears. The address 01:80:C2:00:00:01 belongs to a reserved group that ordinary bridges never forward. That is why a pause stays on one link. Only the device at the other end of the cable is meant to read it and act on it.

The table below breaks the frame into its fields. Keep it open next to a capture, and match each byte to its meaning.

| Field | Size | Wire value (hex or binary) | Operational meaning |
|---|---|---|---|
| Destination MAC | 6 octets | `01:80:C2:00:00:01` | IEEE 802.1 reserved non-forwardable link-local MAC control multicast address |
| Source MAC | 6 octets | e.g., `10:0e:7e:b7:a7:1b` | MAC address of the congested port generating the pause frame |
| EtherType | 2 octets | `0x8808` | Identifies an Ethernet MAC Control frame |
| Control opcode | 2 octets | `0x0101` | Identifies Class-Based Flow Control (CBFC / PFC, IEEE 802.1Qbb) |
| Priority control vector (class enable vector) | 2 octets | `0x0008` (C3 = true, C0 to C2 and C4 to C7 = false) | 16-bit field (8 upper reserved bits = 0, 8 lower bits = e[7] to e[0]). `1 << 3 = 0x0008` enables Class 3 |
| Time (`time[0]` to `time[7]`) | 16 octets (8 x 2 octets) | C3 = 65535 (`0xFFFF`) for XOFF. C3 = 0 (`0x0000`) for XON | Pause duration in 512-bit quanta (0 to 65,535) for each of the 8 classes (C0 to C7) |
| Padding and FCS (CRC-32) | 26 + 4 octets | Zero-padded to 60 B, plus 4 B CRC | Brings total wire frame length to 64 bytes |

A congested port sends its pause in two steps. The first step is the XOFF pause. It fires when the Priority 3 ingress buffer crosses the XOFF threshold, and it tells the upstream neighbor to stop Priority 3 and nothing else. In the frame, the class enable vector is `0x0008`, and the Class 3 pause time is 65,535 quanta. A quantum is the unit of pause time, and the next section explains it. The other seven class timers stay at zero. While congestion lasts, every packet that crosses XOFF sends a fresh XOFF frame and resets the upstream pause timer.

The second step is the XON un-pause, which is the all-clear. It fires once the queue drains below the XON threshold, and it can fire before the pause timer runs out. The receiver sends an identical frame with the Class 3 pause time set to 0. The upstream neighbor then resumes Priority 3 at once, without waiting for the timer.

A simple way to remember the pair is this. XOFF is the red light, XON is the green light, and the timer is a safety net in case the green light never arrives.

#### 2.3 Exact PFC pause duration math across 100G, 200G, 400G and 800G

As AI fabrics move from 100 Gbps to 400 Gbps and 800 Gbps rails, the pause time of a single frame shrinks in step with the link speed. That surprises people who expect a fixed window. If you assume every pause lasts the same number of microseconds, you will misread the pause storm telemetry on the faster links. The fix is to calculate the pause from the link speed, as the rest of this section does.

In IEEE 802.1Qbb, a pause quantum is the basic unit of pause time, and it equals 512 bit-times at the negotiated link speed. A bit-time is how long one bit takes to cross the link. Because 1 Gbps equals 1 bit per nanosecond, the pause duration for a 16-bit quanta value Q depends on the link rate R in Gbps.

```text
IEEE 802.1Qbb quanta pause duration equations:
  Total bit-times      = Q * 512
  Pause duration (ns)  = (Q * 512) / R_Gbps
  Pause duration (us)  = (Q * 512) / (R_Gbps * 1000)
```

The table divides the maximum pause of 65,535 quanta by the link speed of each generation.

| Link speed (R, Gbps) | Quanta (Q) | Total bit-times (Q x 512) | Pause duration (ns) | Pause duration (us) | Operational note |
|---|---|---|---|---|---|
| 100 Gbps | 65,535 | 33,553,920 | 335,539.2 ns | 335.5392 us | Legacy 100G RoCEv2 leaf-server link |
| 200 Gbps | 65,535 | 33,553,920 | 167,769.6 ns | 167.7696 us | ConnectX-6 / HDR-era Ethernet rail |
| 400 Gbps | 65,535 | 33,553,920 | 83,884.8 ns | 83.8848 us | ConnectX-7 / Spectrum-4 400G rail |
| 800 Gbps | 65,535 | 33,553,920 | 41,942.4 ns | 41.9424 us | ConnectX-8 / Spectrum-X 800G rail |
| Any rate (XON) | 0 | 0 | 0.0 ns | 0.0 us | Explicit XON un-pause frame resumes TX immediately |

A quantum is measured in bit-times, not in wall-clock time, so the same quanta value means less time on a faster link. Doubling the link speed cuts the maximum pause of a single XOFF frame in half. Moving from 400 Gbps to 800 Gbps is exactly that case. The maximum single-frame pause falls from 83.8848 microseconds to 41.9424 microseconds. For an operator, the practical lesson is that the same pause value covers less time on a faster link, so you must read it against the link speed.

#### 2.4 Cable flight-time headroom math and `mlnx_qos` buffer thresholds

Here is the timing problem. When a receiving port crosses XOFF and sends a pause frame, bytes already on the wire keep arriving. They keep coming until the pause reaches the upstream sender. The sender's MAC, the part of the network card that frames Ethernet traffic, then stops transmitting. If the buffer above XOFF cannot absorb those in-flight bytes, the lossless queue suffers tail-drop packet loss. That means the packets arriving at the very end of a full queue are discarded.

The headroom above XOFF has to absorb three things during that reaction window. The first is the round-trip propagation delay of the cable. Light in glass travels at 5 nanoseconds per meter one way, or 10 nanoseconds per meter round trip, so a long cable holds many bytes in flight. The second is the transceiver, PHY and ASIC reaction pipeline, which is the time the hardware needs to react. The transceiver is the module that converts electrical signals to light and back. That delay is typically 600 nanoseconds. The third is the in-flight serialization of up to two jumbo MTU packets, plus the 64-byte PFC control frame. The MTU, or maximum transmission unit, is the largest packet the link carries. Serialization is the time spent pushing a packet's bits onto the wire. One jumbo frame may have just started at the sender when XOFF arrived. Another may still be finishing at the receiver when XOFF triggered.

```text
Minimum lossless flight-time headroom formula:
  Headroom_min (bytes) = ((2 * L_m * 5 ns/m + t_pipeline_ns) * R_Gbps) / 8 + (2 * MTU) + 64
```

Now compare a short copper cable inside one rack with a long optical fiber that runs across a campus, both at 400 Gbps. The table shows why the long link needs a much larger headroom buffer. The extra headroom is not wasted space. It holds the bytes that would otherwise be lost while the pause travels.

A simple rule follows from the comparison. The longer the cable, the more bytes are in flight during a pause, and the more headroom the buffer needs. Designing the headroom for the longest link you run is safer than designing it for the average link, because the longest link is where a missed byte turns into a loss.

| Link scenario (400 Gbps, MTU = 9,000 B) | Cable RTT (2 * L * 5 ns/m) | Total reaction time (RTT + 600 ns) | In-flight wire bytes (t * 400 / 8) | Serialization bytes (2 * 9,000 + 64) | Required flight headroom (B) |
|---|---|---|---|---|---|
| Short in-rack DAC (L = 2 m) | 20 ns | 620 ns | 31,000 B | 18,064 B | 49,064 B |
| Long optical fiber (L = 500 m) | 5,000 ns | 5,600 ns | 280,000 B | 18,064 B | 298,064 B (+249,000 B delta) |

On a switch or host interface, run `mlnx_qos -i swp12` to see how the buffer is split. The output lists the deployed XOFF, XON, headroom and hysteresis. Hysteresis is the gap between the two thresholds that stops the pause from flipping on and off too quickly.

```text
# (untested here)
$ mlnx_qos -i swp12
Priority trust state: pcp
Receive buffer size (bytes): 262144, 262144, 262144, ...
PFC configuration:
        priority    0   1   2   3   4   5   6   7
        enabled     0   0   0   1   0   0   0   0
        buffer      0   0   0   1   0   0   0   0

Buffer size assigned to priority 3: 65536 bytes
Xoff threshold: 49152 bytes   (75% of buffer)
Xon threshold:  32768 bytes   (50% of buffer)
```

What to look for: a lossless class should appear only on the priority that carries RoCE. The buffer should leave room above XOFF, and the gap between XOFF and XON should be wide enough that the pause does not flap.

```text
mlnx_qos -i swp12 lossless buffer invariants:
  - Narrow lossless scope:  enabled = 0 0 0 1 0 0 0 0 -> only Priority 3 (buffer 1) is lossless; Priorities 0 to 2 and 4 to 7 remain lossy
  - Port and priority pool: 262,144 B port receive buffer; 65,536 B assigned to Priority 3
  - Flight headroom:        65,536 - 49,152 = 16,384 bytes (25.0% above XOFF at 75.0%) absorbs in-flight bytes after XOFF fires
  - Drain hysteresis:       49,152 - 32,768 = 16,384 bytes (25.0% gap between 75.0% XOFF and 50.0% XON) prevents rapid XOFF/XON oscillation
```

Read each number in that output as a rule the hardware enforces. Only Priority 3 is lossless, so management traffic on Priority 0 and storage never enter a pause domain. A pause domain is the set of traffic that a pause can stop. XOFF at 75 percent leaves 16,384 bytes of headroom above it, and that room absorbs the bytes still in flight. Suppose someone set XOFF equal to the full buffer. The headroom would then be zero, and tail-drop loss would happen before the upstream sender could halt. The queue also has to drain down to 50 percent before XON lifts the pause. That gap is the hysteresis, and it works like a thermostat with a dead band. If XON equaled XOFF with zero hysteresis, one draining packet would trigger XON, and the next arriving packet would trigger XOFF again. That loop shows up as micro-oscillations and spikes in `tx_pfc_prio3`. Setting XON to zero bytes fails in the other direction. It starves the link, because resumption waits until the queue is completely empty.

Before you trust a buffer profile, check the headroom and hysteresis figures. A profile can look neat and still leave no room for in-flight bytes. A quick way to check a profile is to write down its ordering, from the lowest level to the highest, and make sure the headroom and the hysteresis both fit between them. If either gap is missing, fix the profile before you draw any conclusion from the counters.

---

### 3. Explicit Congestion Notification and DCQCN closed-loop rate control

#### 3.1 IP header DSCP and ECN bits, and CNP packet format

Think about the two bad options first. If a congested switch signals congestion by dropping packets, RoCEv2 performance collapses under Go-Back-N retransmissions. If the switch relies on PFC alone, unrelated flows freeze behind class-wide pauses. So the fabric needs a gentler signal. It has to mark individual congested flows while they are still in flight. It also has to carry that signal back to the exact sending Queue Pair without getting stuck behind the congestion it reports.

Every IP packet carries a single byte for quality of service. In IPv4 it is called the Type of Service byte, and in IPv6 it is the Traffic Class byte. The upper 6 bits hold the Differentiated Services Code Point, or DSCP, and QoS uses that code point to sort traffic into queues. The lower 2 bits hold the ECN field, which RFC 3168 defines. Those two bits can form four codepoints, which are four named values. The table shows how each codepoint is treated when congestion appears.

| ECT bit (bit 6) | CE bit (bit 7) | 2-bit ECN codepoint | Standard name | Switch and endpoint behavior under congestion |
|---|---|---|---|---|
| 0 | 0 | `00` | Not-ECT (Not ECN-Capable Transport) | Transport does not support ECN. Congested switches drop the packet instead of marking it |
| 0 | 1 | `01` | ECT(1) (ECN-Capable Transport 1) | Marks packet as ECN-capable. Set by the sender on RoCEv2 data packets and by the receiver on returning CNP frames (`01` and `10` are treated identically by transit switches) |
| 1 | 0 | `10` | ECT(0) (ECN-Capable Transport 0) | Marks packet as ECN-capable. Congested switches rewrite `10` (or `01`) to `11` (CE) instead of dropping |
| 1 | 1 | `11` | CE (Congestion Experienced) | Set by a congested transit switch when queue occupancy crosses its WRED ECN threshold. Triggers the receiver NIC to generate a CNP |

Notice that `00` is the only codepoint that gets dropped. The two ECN-capable codepoints are marked instead, so the packet survives with a warning attached.

The CE codepoint is the piece that makes the whole loop work. Without it, a transit switch has no way to tell the receiver that the path is congested while the packet is still being delivered. The mark rides along inside the data itself, so the receiver learns about the congestion from the same packet that suffered it.

When an ECN-marked RoCEv2 packet reaches its destination, the receiving adapter's Notification Point hardware builds a Congestion Notification Packet, or CNP, and sends it back toward the source IP address. The CNP is a RoCEv2 frame on UDP port 4791, and it carries InfiniBand Base Transport Header opcode 129. The opcode is the code that says what kind of message this is. The CNP names the congested destination Queue Pair, so the sender slows that one Queue Pair rather than the whole priority class. When you read a capture, the CNP tells you which Queue Pair to slow. The sender's counters then show whether it actually slowed. The receiver maps the CNP to a high-priority control class, such as DSCP 48 on strict-priority Queue 6. Carrying CNPs on Priority 6 means backward notifications are never delayed by, or paused behind, Priority 3 data congestion.

The wire profiles below set a data packet beside a CNP, so you can see which fields differ.

```text
RoCEv2 data packet vs Congestion Notification Packet (CNP) wire profile:
  - RoCEv2 data packet:  UDP dst port 4791 | DSCP 26 (AF31, Queue 3) or DSCP 46 (EF, tcpdump tos 0xb8 where 0xb8 >> 2 = 46) | ECN 01/10 -> 11 (CE)
  - RoCEv2 CNP frame:    UDP dst port 4791 | IB BTH opcode 129 (0x81, binary 10000001) | Carries congested QP ID | ECN 01 (ECT(1)) | DSCP 48 (CS6, Queue 6)
```

The CNP travels on Queue 6, so it stays clear of the congested Queue 3 data. The two traffic types never share a line.

Separating the traffic classes this way is a design choice with a clear purpose. The data is on a lossless queue that may be paused, while the feedback is on a higher-priority queue that keeps flowing. If the feedback shared the paused queue, the sender would never hear that it had to slow down, and the congestion would only get worse.

#### 3.2 WRED marking curve and the ordering `XON < K_min < K_max < XOFF`

Consider a switch that waits for one static buffer cutoff before it marks ECN. Every active sender then gets the congestion signal at the same moment, and every sender cuts its rate together. The rates rise and fall in lockstep, like a sawtooth, and the link sits underused in the troughs. There is a second trap as well. If the ECN thresholds sit above the PFC XOFF threshold, PFC fires first, and ECN never gets the chance to prevent a pause storm.

Production AI switches solve this with Weighted Random Early Detection, or WRED. Instead of one cutoff, WRED marks packets with a probability that depends on how full the queue is. Think of a shop that puts up a discount sign at a low level of footfall and raises the discount slowly as the crowd grows. The marking probability rises in a straight line as the queue occupancy q climbs between a minimum threshold K_min and a maximum threshold K_max. Below the minimum, nothing is marked. Above the maximum, everything is marked. The maximum marking probability is P_max.

```text
WRED probabilistic ECN marking function P_mark(q):
  - Green zone (q < K_min):           P_mark(q) = 0.0 (free flow)
  - Yellow zone (K_min <= q < K_max): P_mark(q) = P_max * (q - K_min) / (K_max - K_min) (linear WRED ramp)
  - Red zone (q >= K_max):            P_mark(q) = 1.0 (100 percent ECN marking)
```

Take a standard high-speed switch profile with K_min at 150 KB and K_max at 1,500 KB. The table shows the marking probability at five queue levels, from an almost empty queue up to the point where PFC takes over.

| Queue occupancy (q) | Queue zone | WRED calculation | Marking probability (P_mark) | Switch action |
|---|---|---|---|---|
| 100 KB (below 150 KB) | Green zone | `q < K_min` | 0.0 (0 percent) | Forward packets unmarked at full line rate |
| 487.5 KB (25 percent of span) | Yellow zone | (487.5 - 150) / (1500 - 150) = 337.5 / 1350 | 0.25 (25 percent) | Mark 1 in 4 packets with ECN = 11 (CE) |
| 825 KB (midpoint) | Yellow zone | (825 - 150) / (1500 - 150) = 675 / 1350 | 0.50 (50 percent) | Mark 1 in 2 packets with ECN = 11 (CE) |
| 1,600 KB (at or above 1,500 KB) | Red zone | q >= K_max | 1.0 (100 percent) | Mark 100 percent of packets with CE (below XOFF, so no PFC yet) |
| 2,000 KB or more (at or above XOFF) | PFC safety net | q >= XOFF | 1.0 plus PFC XOFF | Emit an 802.1Qbb pause frame to the upstream hop |

Read the table as a gentle ramp, not a light switch. Marking stays at zero below 150 KB, then rises in a straight line until it reaches 1.0 at 1,500 KB. At 487.5 KB, the queue sits 337.5 KB above K_min. That is a quarter of the 1,350 KB span between the two thresholds, so one packet in four gets marked. Senders feel the warning in proportion to how full the queue is, which is the whole point of a probabilistic curve.

Picture the yellow zone as a crowd that keeps growing at a busy station. The first few people are not yet a problem, so nothing happens. As the crowd thickens, a steady share of arriving passengers get a warning, and that share rises in a straight line. Only when the platform is full does every passenger get the warning, and that is the red zone.

For DCQCN to keep PFC storms away, the thresholds on every lossless queue must follow a strict order. The rule below lists that order from the lowest level to the highest. Each threshold has a job. ECN should warn before PFC pauses, and the buffer must still hold headroom above XOFF.

```text
DCQCN threshold ordering invariant:
  - Ordering rule:    0 < XON < K_min < K_max < XOFF < BufferMax
  - Valid profile:    XON (32,768 B) < K_min (150,000 B) < K_max (1,500,000 B) < XOFF (2,000,000 B) < BufferMax (2,500,000 B)
  - Broken profile:   Setting K_max = 55,000 B above XOFF = 49,152 B violates K_max < XOFF, firing PFC pauses before ECN reaches 100 percent
```

Here is what goes wrong when the order breaks. If K_max is set at or above XOFF, the switch fires hop-by-hop PFC pauses before ECN marking reaches 100 percent. The warning never gets its full chance. PFC becomes the main congestion mechanism, and it starves unrelated flows. A check on the threshold order catches this before it reaches production.

#### 3.3 The DCQCN three-actor state machine (CP, NP, RP)

Suppose the switch has marked ECN and the receiver has sent a CNP. The sending adapter now has to decide two things. It must decide how hard to cut its injection rate, which is the speed at which it pushes packets into the network. It must also decide how quickly to climb back up once the congestion clears. Cut too weakly, and PFC pauses keep firing. Cut and recover too aggressively, and throughput swings up and down like a car on a bumpy road.

DCQCN coordinates three hardware roles across the fabric. Each one follows its own state machine, which is a fixed set of states with rules for moving between them. The Congestion Point (CP) sits on a transit switch egress queue. It monitors queue depth against K_min and K_max, and it rewrites the ECN bits to CE. The Notification Point (NP) sits on the receiver adapter and inspects arriving RoCEv2 packets. When CE is present, it sends at most one CNP per coalesce timer window, typically 50 microseconds, back to the sender. Coalescing means batching several signals into one message. The Reaction Point (RP) sits on the sender adapter and keeps three state variables per active Queue Pair. They are the current transmission rate R_c, the target rate R_t saved before a cut, and the congestion estimate alpha. The estimate is updated by an exponential weighted moving average with weight g. That is a running average that gives recent samples more weight.

It helps to think of the three roles as a relay race. The Congestion Point passes a baton, the CE mark, to the receiver. The Notification Point runs the baton back to the sender as a CNP. The Reaction Point finishes the race by changing the sending rate. If any runner drops the baton, the race is lost, and the switch keeps marking until the queue reaches XOFF.

Because alpha never exceeds 1.0, one rate cut can reduce R_c by at most 50 percent. That cap keeps a single event from stopping the flow entirely. When no CNP arrives, the sender lets alpha decay toward zero each time a rate-increase timer or byte counter expires. Recovery then runs in three stages, governed by the Fast Recovery threshold F. The stages are Fast Recovery, Additive Increase and Hyper-Additive Increase. Each stage raises the rate in its own way.

Why does the cut depend on alpha at all? The estimate remembers how often recent CNPs arrived. A sender that has been hit many times in a row cuts harder, and a sender that was hit only once cuts gently. That memory is what stops the rate from collapsing on a single noisy signal.

```text
DCQCN Reaction Point (RP) equations and numerical walkthrough (g = 1/16 = 0.0625, F = 5, R_AI = 10.0 Gbps, R_HAI = 40.0 Gbps):
  - Multiplicative rate cut on CNP arrival:
    * Equations: R_t <- R_c | R_c <- R_c * (1 - alpha / 2) | alpha <- (1 - g) * alpha + g * 1.0
    * At alpha = 1.0 on a 400.0 Gbps link: R_t = 400.0 Gbps, R_c = 400.0 * (1 - 1.0/2) = 200.0 Gbps (maximum 50 percent single cut)
    * At alpha = 0.5 on a 400.0 Gbps link: R_t = 400.0 Gbps, R_c = 400.0 * (1 - 0.5/2) = 300.0 Gbps, alpha -> (1 - 0.0625) * 0.5 + 0.0625 = 0.53125
  - Three-stage rate recovery when no CNP arrives (alpha <- (1 - g) * alpha; starting from R_c = 200.0 Gbps, R_t = 300.0 Gbps, alpha = 0.8):
    1. Fast Recovery (step <= F, step 1):          keeps R_t = 300.0 Gbps; binary-searches R_c = (200.0 + 300.0) / 2 = 250.0 Gbps
    2. Additive Increase (step > F, step 6):       R_t = min(LineRate, 300.0 + 10.0) = 310.0 Gbps; R_c = (250.0 + 310.0) / 2 = 280.0 Gbps
    3. Hyper-Additive Increase (both > F, step 9): with i = 2, R_t = min(LineRate, 310.0 + 2 * 40.0) = 390.0 Gbps; R_c = (280.0 + 390.0) / 2 = 335.0 Gbps
```

Walk the first cut with plain numbers. On a 400.0 Gbps link with alpha at 1.0, the rate halves to 200.0 Gbps. With alpha at 0.5, the same link drops only to 300.0 Gbps, and alpha moves to 0.53125. A gentler congestion estimate means a gentler cut. The code block above has the full equations for each step.

The diagram below traces the same loop, from sender to switch and back to the sender again. Read the solid arrows as the normal path, and read the dashed arrow as the backstop.

```mermaid
flowchart LR
    S["Sender NIC (RP)<br/>Rc, Rt, alpha"] -->|"1. RoCEv2 UDP 4791<br/>DSCP 26, ECN 01/10"| SW["Switch Queue 3 (CP)<br/>XON < Kmin < Kmax < XOFF"]
    SW -->|"2a. q >= Kmin:<br/>Mark ECN = 11 (CE)"| R["Receiver NIC (NP)<br/>Inspects CE bit"]
    R -->|"3. CNP Opcode 129 (0x81)<br/>DSCP 48 (Prio 6), ECN 01"| S
    SW -.->|"2b. If q >= XOFF:<br/>802.1Qbb 0x8808 Pause"| S
```

Follow one congestion event through the loop in the table. Each row names the counter you check to confirm that step, so you can tell which step failed when the loop breaks.

When the loop breaks, start with the earliest step that shows a problem. If the switch marks packets but the sender counters stay still, the fault sits between those two points. If the sender counters move but the queue still fills, the rate cut is too weak. That order keeps you from changing thresholds when the real fault is in the return path.

| Loop component | Actor and hardware location | Trigger condition | Action taken | Key verification counter |
|---|---|---|---|---|
| 1. Forward data | Sender NIC (RP) | Application posts RDMA verb | Emits UDP 4791 packet with DSCP 26 (Prio 3) and ECN = 01 or 10 | `tx_prio3_packets` |
| 2a. ECN marking | Switch egress queue (CP) | Queue depth q >= K_min (WRED) | Rewrites IP ECN bits to 11 (CE) and forwards the packet normally | `rx_ecn_marked_prio3` |
| 2b. PFC backstop | Switch ingress or egress (CP) | Ingress buffer crosses XOFF (49,152 B) | Sends 64 B `0x8808` XOFF (65,535 quanta) to the link partner | `tx_pfc_prio3` / `rx_pfc_prio3` |
| 3. CNP feedback | Receiver NIC (NP) | Receives RoCEv2 packet with ECN = 11 | Sends CNP (BTH opcode 129 / `0x81`, ECN 01, DSCP 48) to the sender | `np_ecn_marked_roce_packets` |
| 4. Rate cut and recovery | Sender NIC (RP) | Receives CNP or recovery timer fires | Cuts R_c to R_c(1 - alpha/2), then runs Fast, AI or HAI recovery | `np_cnp_handled`, `rp_current_rate`, `rp_byte_reset` |

Before you change any marking threshold, check that the sender's counters show it responding to the marks. A threshold change that the sender ignores changes nothing except the risk.

---

### 4. Hop-by-hop PFC propagation, pause trees and the PFC Watchdog

#### 4.1 The 5-step hop-by-hop PFC propagation chain

Two situations push a fabric into this state. One is a congested downstream link that DCQCN cannot drain fast enough. The other is a receiver adapter that hangs. In both cases PFC propagates backward across the fabric. The backpressure builds into a pause tree, which is a branching set of paused queues that spreads back toward the sources. The tree freezes upstream spine and leaf queues, and it halts unrelated GPU jobs that share those transit links, even though those jobs never sent traffic to the broken receiver.

For AI training, the pause tree is especially painful because collectives are synchronized. Every GPU waits for the slowest exchange to finish before the next step starts. A freeze that touches one job can therefore slow down a whole group of GPUs that share the same step. That is why a small local jam can cost far more than its size suggests.

PFC moves backward through a strict five-step hardware chain, and each step is simple on its own. Picture the first step as a message. A transit switch such as SpineA receives a PFC XOFF frame on its egress interface facing LeafC or LeafD. In the second step, SpineA pauses transmission on that egress Queue 3 for the requested quanta duration, so packets have to wait inside SpineA. In the third step, packets from LeafA and LeafB keep arriving at SpineA for that paused queue. SpineA's own ingress buffer for Priority 3 fills and breaches its XOFF threshold. In the fourth step, that ingress port sends a new PFC XOFF frame upstream toward LeafA and LeafB. In the fifth step, the chain repeats hop by hop until LeafA pauses the source server GPU101. That pause freezes all Priority 3 traffic on the affected branch, including unrelated flows from GPU103 on LeafB.

When you trace a pause tree, follow the chain one hop at a time, because the freeze travels along that same path. Suppose you see a pause on one hop. Your next step is to check the hop upstream of it, since that is where the freeze goes next.

#### 4.2 The 3-stage PFC Watchdog (Detection, Mitigation, Restoration)

Picture a broken adapter driver, or a PCIe credit loop that misbehaves, which makes a downstream node such as GPU102 on LeafC emit XOFF frames continuously. PCIe is the bus that connects the adapter to the server. Its credits are the flow-control tokens that let data move across it. The result is a PFC storm that can lock up the entire fabric. Operators need an automated circuit breaker on every switch, one that isolates the broken sink before the upstream spine buffers freeze.

The cost of a storm is easy to underestimate. Every upstream switch that receives the pauses also stops forwarding, so the freeze reaches GPU jobs that have no connection to the broken node. The watchdog's job is to keep that damage inside one branch while the fault is repaired.

The PFC Watchdog runs on each switch and watches how long each port stays paused. When a pause lasts too long, the Watchdog stops the storm in three stages, which are Detection, Mitigation and Restoration. Think of it as a circuit breaker that trips and then resets only after the line stays quiet.

```mermaid
flowchart LR
    N["Normal lossless<br/>paused_ms < 100 ms"] -->|"1. Detection:<br/>paused_ms >= 100 ms"| M{"2. Mitigation mode<br/>(Drop vs Forward)"}
    M -->|"Drop mode (default)"| D["Flush existing queue,<br/>drop new pkts and XOFF"]
    M -->|"Forward mode"| F["Ignore RX PFC frames,<br/>forward all queue pkts"]
    D -->|"3. Restoration:<br/>quiet_ms >= 200 ms"| R["Resume lossless<br/>Un-pause Priority 3"]
    F -->|"3. Restoration:<br/>quiet_ms >= 200 ms"| R
```

The table lists the trigger for each stage and what that stage does to the rest of the fabric.

| Watchdog stage | Trigger condition | Switch hardware actions | Impact on upstream fabric (LeafA, LeafB, GPU101, GPU103) |
|---|---|---|---|
| 1. Detection | Port or queue remains paused by incoming XOFF frames for at least T_detect (for example 100 ms; storm tested at 150 ms) | Marks the port on SpineA facing LeafC as experiencing an abnormal PFC storm, and increments watchdog storm counters | Identifies the stuck branch before upstream ingress buffers lock the entire spine tier |
| 2a. Mitigation, drop mode (most common) | Watchdog storm state active on the queue | (1) Discards all packets already queued in the output queue. (2) Discards new packets arriving for that output queue. (3) Discards incoming pause frames from the same priority group | Stops upstream pause propagation. SpineA clears its buffer and never sends XOFF to LeafA or LeafB, which isolates the blast radius to the broken LeafC to GPU102 sink |
| 2b. Mitigation, forward mode | Watchdog storm state active when configured for forward | Ignores received PFC frames on the port and forcefully forwards both queued and newly arriving packets downstream | Drains SpineA's buffer without pausing upstream hops, pushing packets toward LeafC |
| 3. Restoration | Received PFC pause frames remain below threshold for at least T_restore (for example a 200 ms quiet window; tested at 250 ms) | Lifts mitigation drops, un-pauses the queue, and restores normal IEEE 802.1Qbb lossless behavior | The fabric returns to lossless RoCEv2 operation once the downstream fault clears |

Read the table row by row, because each stage hands off to the next. Drop mode is the most common mitigation. It contains the damage, because SpineA never sends XOFF to LeafA or LeafB, so the blast radius stays at the broken branch. Forward mode works differently. It ignores the received pause frames, keeps packets moving toward LeafC, and also never pauses the upstream hops.

Choose the mode with that trade-off in mind. Drop mode isolates the broken branch, at the cost of discarding traffic. Forward mode keeps the buffer draining toward the receiver, at the cost of ignoring the pause signal.

Pick the mode before the storm hits, not during it. Put the trade-off in your runbook so that the on-call engineer does not have to work it out under pressure while the cluster is stalled.

---

### 5. Next-generation congestion signaling: Source Flow Control and CSIG

Every ECN signal makes a forward trip and a return trip, and that round trip is the delay. PFC pauses a whole traffic class at once, and that is its blast radius. Under extreme incast, large AI clusters still see microburst stalls because of these two trade-offs. Two newer standards try to give direct, low-latency, flow-aware feedback that avoids both costs.

#### 5.1 Source Flow Control (SFC, IEEE 802.1Qdw / Source PFC)

Consider a transit spine queue that is filling up under ECN. The congestion mark has to reach the destination receiver and come back as a CNP before the sender reacts. In the meantime the queue keeps growing. Source Flow Control, defined in IEEE 802.1Qdw, removes both costs at once. It removes the forward-trip delay of ECN, and it removes the class-wide blast radius of hop-by-hop PFC.

Follow the sequence to see where the signal changes hands. A server on LeafA transmits a flow through SpineA toward LeafD. When the SpineA to LeafD queue crosses its SFC threshold, SpineA acts at once rather than waiting for the packet to reach the destination server. It trims the data packet payload, which means cutting off the data and keeping the header. It also reverses the source and destination IP addresses in that header. Then it sends a flow-specific SFC congestion signal straight back toward the source, through SpineA to LeafA. When LeafA receives that signal, it can pause the specific queue locally, or it can forward the signal to an SFC-capable server adapter. For legacy adapters, LeafA translates the signal into a standard 802.1Qbb PFC pause frame. Because SFC triggers at the congested switch in half a round-trip time and identifies the specific flow, it avoids both the forward-path delay of ECN and the unfairness of class-wide PFC.

#### 5.2 Congestion Signaling (CSIG, `draft-ravi-ippm-csig-01`)

A single ECN bit tells the sender only that some hop crossed a threshold. It hides how much bandwidth is left and which switch tier is the bottleneck. Congestion Signaling, or CSIG, takes a richer approach. It uses in-band network telemetry, which means switches write measurements into packets that are already flowing. It embeds fixed-length, multi-bit bottleneck summaries directly inside live data packets. Multi-bit means the signal carries a level, not just a yes or no.

The CSIG tag sits at Layer 2.5, between the Layer 2 Ethernet header and the Layer 3 IP header. It requires an IEEE-allocated Ethernet tag. As sender GPU1 transmits packets across hops to receiver GPU2, each switch updates the CSIG tag with its local bottleneck state. Receiver GPU2 reflects the accumulated CSIG summary back to GPU1 through CSIG reflection headers. That reflection lets the sender adjust both its injection rate and its multipath selection, which means its choice among several equal paths, in real time. As you read the CSIG tag layout, notice that it carries four locator fields for each bottleneck. Those fields are what tell an operator where the bottleneck sits.

```text
CSIG tag layout and metadata fields (draft-ravi-ippm-csig-01):
  - Wire header placement:  Ethernet (L2) -> CSIG tag (L2.5) -> IP (L3) -> UDP (L4) across CSIG1 -> CSIG2 -> CSIG3/CSIG4 -> CSIG5 -> CSIG6
  - Three CSIG tag sections:
    1. Signal type:         Selects the congestion metric requested by the server (minimum ABW / C, minimum ABW [available bandwidth], or maximum PD [packet delay])
    2. Signal value:        Carries the quantized multi-bit congestion measurement along the path
    3. Locator metadata:    Static per-port identifier encoding 4 bottleneck fields:
                            (1) capacity of bottleneck link, (2) stage in Clos topology, (3) device ID, (4) link identification (uplink or downlink)
```

The table compares the five mechanisms by granularity, feedback path and lossless behavior. Granularity means how small a unit the mechanism can act on, such as a single flow or a whole priority class.

| Mechanism | Standard or draft | Granularity | Feedback path | Lossless guarantee | Primary advantage and trade-off |
|---|---|---|---|---|---|
| ECN | RFC 3168 | Per-flow (QP) | Switch to receiver to CNP to sender (full RTT) | No (lossy queue if used alone) | No pause unfairness, but the forward plus reverse RTT is too slow for microbursts |
| PFC | IEEE 802.1Qbb | Per-priority class (0 to 7) | Congested port to upstream neighbor (1 hop) | Yes (lossless queue) | Immediate microburst protection, but causes head-of-line blocking and pause trees |
| DCQCN | SIGCOMM 2015 / RoCEv2 | ECN per QP plus PFC per class | CNP end to end (`XON < ECN < XOFF`) | Yes (when the PFC backstop is enabled) | Production standard. ECN handles steady contention, and PFC catches bursts |
| SFC | IEEE 802.1Qdw | Per-flow | Congested switch to leaf or source (direct reverse) | Yes (with leaf PFC translation) | Avoids the ECN forward-path delay and avoids class-wide PFC blocking |
| CSIG | `draft-ravi-ippm-csig-01` | Per-packet or per-flow INT | L2.5 tag, then receiver CSIG reflection, then sender | Complements rate and path control | Exposes the exact bottleneck (capacity, stage, device ID, uplink or downlink) |

ECN is lossy when used alone, and DCQCN stays lossless only while its PFC backstop is enabled. DCQCN remains the production standard in the table, because ECN handles steady contention and PFC catches bursts. Read the rows side by side, and you can see which gap each newer standard targets. SFC and CSIG are the two standards aimed at the gaps that DCQCN leaves.

For an operator, the table turns into a decision. If the steady contention is the problem, check the ECN and DCQCN settings. If the bursts are the problem, check the PFC backstop and its headroom. If the return path is the problem, check the CNP route and its priority. Each choice points at a different layer, and a good fix starts with the layer that the counters name.

---

### Commands and configurations that matter

The commands below follow a standard verification sequence from production runbooks. Each one is marked `(untested here)` because none of them ran in this part's environment. Treat them as a checklist for your own hardware, not as results.

#### 1. Inspecting PFC enablement, buffer allocation, XOFF, XON and DSCP trust (`mlnx_qos`)

Start with the switch port. The first command shows PFC state, buffer sizes, XOFF and XON for each priority. The second confirms that PFC is enabled on Priority 3 alone, which is the lossless class. Management traffic on Priority 0 should never appear there.

Read the two commands as a pair. The first gives you the full picture of the port, and the second is a narrow check that confirms the one rule that matters most. If the narrow check fails, go back to the full output and find which priority picked up PFC.

```bash
# (untested here) Inspect per-priority PFC, buffer sizes, XOFF, and XON on switch port swp12
mlnx_qos -i swp12

# (untested here) Verify PFC is enabled ONLY on Priority 3 (0 0 0 1 0 0 0 0), never on Priority 0 (management)
mlnx_qos -i swp12 | grep -A3 "PFC configuration"
```

#### 2. Walking a PFC pause tree and correlating ECN marks (`ethtool -S`)

Compare the downstream receiver-facing port with the upstream relay port. Then read the ECN mark counter twice, five seconds apart, to see how fast marking is moving. A counter that climbs quickly means the loop is busy. A counter that stays flat means the marking has stopped.

Keep a note of the values before and after a change. Write down the two readings, the time between them, and what you changed. Without that note, a counter that moved can look like a result when it was only background noise.

```bash
# (untested here) Check downstream receiver-facing leaf port (swp7) vs upstream relay port (swp3)
ethtool -S swp7 | egrep "tx_pfc_prio3|rx_pfc_prio3|rx_ecn_marked_prio3"
ethtool -S swp3 | egrep "tx_pfc_prio3|rx_pfc_prio3|rx_ecn_marked_prio3|queue3_occupancy"

# (untested here) Capture two consecutive 5-second windows on swp9 to measure active ECN marking delta
ethtool -S swp9 | grep rx_ecn_marked_prio3 && sleep 5 && ethtool -S swp9 | grep rx_ecn_marked_prio3
```

#### 3. Auditing NIC DCQCN Notification Point and Reaction Point counters (`mlx5_cnp_stats`)

The first command checks that the sender's Reaction Point receives CNPs and adjusts its rate after the switch marks packets. The second samples the current rate and the CNP count every second. That view helps you catch synchronized oscillation, where the rate swings up and down in step with the other senders.

```bash
# (untested here) Verify sender RP is receiving CNPs and adjusting rate in response to switch ECN marks
mlx5_cnp_stats -d mlx5_0

# (untested here) Sample RP current rate and CNP count at 1-second intervals to detect synchronized oscillation
mlx5_cnp_stats -d mlx5_0 --interval 1
```

#### 4. End-to-end RoCEv2 path inventory, contention test and GID evidence ladder

The first block walks the path for the baseline checks. It checks the route, the MTU of 9000, the 400G link speed, the RDMA device mapping, and whether uncorrected FEC errors stay at zero. FEC is forward error correction, the code that repairs bit errors on the link. The second block compares the healthy rail with the misaligned rail.

```bash
# (untested here) Baseline: verify route, MTU 9000, 400G link speed, RDMA netdev mapping, and zero uncorrected FEC
ip route get 10.20.8.5
ip link show dev ens1f0
ethtool ens1f0 | egrep "Speed|Duplex|Link"
rdma link show
date -u && ethtool -S ens1f0 | egrep "ecn_marked|pfc_prio|rx_prio3_packets|tx_prio3_packets|fec_uncorrected"

# (untested here) Rail comparison: healthy rail (mlx5_0, 392 Gbps in 2.1 s) vs misaligned rail (mlx5_1, 156 Gbps in 8.2 s)
ibv_devinfo -d mlx5_0 -i 1 | grep GID
ibv_devinfo -d mlx5_1 -i 1 | grep GID
ib_write_bw -d mlx5_0 -i 1 10.20.8.5
```

Compare the counters on both ends of each path before you draw a conclusion about the fabric. One end can look guilty when the problem actually sits on the other side.

---

### How it fails

When congestion control misbehaves on a production AI fabric, the counters on the switches and the network adapters tell you which failure you are looking at. They separate three cases. An upstream pause relay passes pressure along from somewhere else. A broken feedback loop means the signal never reaches the sender, or the sender ignores it. An endpoint rail bug means the process is bound to the wrong device. The snapshot below comes from the scenarios and labs in this part, so each counter has a source behind it.

```text
Production counter signatures from the scenarios and labs:
  - Scenario 1 (pause tree relay vs root):
    * Relay hop swp3: rx_pfc_prio3 = 41,823 | tx_pfc_prio3 = 41,810 | rx_ecn_marked_prio3 = 190 | queue3_occupancy = 98%
    * Receiver port swp7: tx_pfc_prio3 = 0 | rx_ecn_marked_prio3 = 2,200 (11.58x higher than swp3's 190)
  - Healthy loop vs broken feedback (swp9 and mlx5_0):
    * Healthy swp9: rx_ecn_marked_prio3 climbs 84,200 to 84,512 (delta 312) | NP = 305 | RP np_cnp_handled = 298 | rp_byte_reset = 1
    * Scenario 1 (weak RP / oversubscription): rx_ecn_marked_prio3 = 412,880 | rx_pfc_prio3 = 93,100 | np_cnp_handled = 409,500 (99.18%) | rp_current_rate = 98 Gbps on 100G
    * Scenario 2 (oscillation): t=0 s (40 CNPs, 100 Gbps) -> t=1 s (380 CNPs, 12 Gbps) -> t=2 s (2 CNPs, 95 Gbps) -> t=3 s (410 CNPs, 11 Gbps) -> t=4 s (3 CNPs, 96 Gbps)
    * Scenario 3 (broken return path): rx_ecn_marked_prio3 +15,000, rx_pfc_prio3 +4,200, but sender np_cnp_handled = 0 and rp_current_rate = 100 Gbps
  - Evidence ladder from the labs:
    * Baseline check: fec_corrected_blocks = 412, fec_uncorrected_blocks = 0
    * Contention test (60 s): rx_ecn_marked_prio3 = 47,829 | rx_pfc_prio3 = 412 | tx_pfc_prio3 = 14 | rx_prio3_packets 102,314 -> 51,234,892 (delta 51,132,578) | tx_prio3_packets 89,621 -> 48,901,234 (delta 48,811,613) | Sender A (89.2 Gbps) + Sender B (87.1 Gbps) = 176.3 Gbps
    * Rail comparison: mlx5_0 / ens1f0 (GID[3] fe80::0c42:a1ff:fec8:d79b/64) achieves 392 Gbps in 2.1 s (0 retries) vs mlx5_1 / ens1f1 (GID[3] fe80::0c42:a1ff:fec8:d79d/64) dropping to 156 Gbps in 8.2 s (2.51x slower, 3.90x longer, 24 RETRY_EXC_ERR, rx_ecn_marked_prio3 = 142)
```

The table maps each failure mode to its symptoms, root cause and fix. Start from the counters you see, then find the row that matches them.

Several failure modes look alike at first. A pause tree and a weak rate response both show high PFC activity. The difference is in where the counters move. A pause tree shows the pause relaying through one middle hop, while a weak response shows marks and pauses without a sender reacting. Compare the counters on both ends before you decide which row applies.

| Failure mode | Observable symptoms and counter signature | Root cause | Diagnostic commands and remediation |
|---|---|---|---|
| 1. Upstream PFC pause tree from a downstream receiver bottleneck (`swp3` vs `swp7`) | Collective latency spikes with 0 link errors and 0 drops. Upstream port `swp3` shows `rx_pfc_prio3: 41823`, `tx_pfc_prio3: 41810`, `rx_ecn_marked_prio3: 190`, and `queue3_occupancy: 98%`. Downstream receiver port `swp7` shows `tx_pfc_prio3: 0` and `rx_ecn_marked_prio3: 2200`. | `swp3` is a relay hop caught in the middle of a pause chain. `swp7` (`rx_ecn_marked = 2,200`, 11.58x higher than `swp3`) is marking heavily at the receiver edge. | Walk in the `rx_pfc` direction until `tx_pfc == 0` (`trace_pause_tree_origin`). Relieve the destination bottleneck through job placement, adaptive routing, or validated ECN tuning. Never blindly disable PFC. |
| 2. Management SSH freeze from an accidental priority 0 PFC leak | SSH sessions and Kubernetes heartbeats stall specifically during AllReduce bursts. `mlnx_qos -i swp12` shows `enabled: 1 0 0 1 0 0 0 0`. | PFC was accidentally enabled on Priority 0 alongside Priority 3. Congestion or shared buffer pressure then pauses management traffic. | Reconfigure `mlnx_qos` so `enabled` is set strictly to `0 0 0 1 0 0 0 0` (Priority 3 only). Verify `rx_pfc_prio0 == 0` under load. |
| 3. Heavy ECN marking and heavy PFC with weak RP throttling (98 Gbps on 100G) | Switch `swp9` shows `rx_ecn_marked_prio3: 412880` and `rx_pfc_prio3: 93100`. Sender `mlx5_0` shows `np_cnp_handled: 409500` (99.18 percent of marks), yet `rp_current_rate: 98 Gbps` on a 100 Gbps link. | The ECN and CNP feedback loop is intact (409,500 of 412,880 marks delivered, which is 99.18 percent). The endpoint RP rate-cut profile is too weak, or the destination is structurally oversubscribed and cannot drain the queue before XOFF. | Apply the vendor-qualified DCQCN RP profile, and fix destination oversubscription or job placement before you alter switch thresholds. |
| 4. Synchronized sender rate oscillation (`100 -> 12 -> 95 -> 11 -> 96 Gbps`) | Fabric utilization pulses in 1-second waves, as `rp_current_rate` collapses by 88 Gbps and rebounds every second. | The DCQCN rate-decrease factor is too aggressive, and recovery (R_AI and R_HAI) is too fast. All synchronized senders that share the bottleneck cut and overshoot in lockstep. | Restore the qualified DCQCN endpoint profile so `rp_current_rate` settles into a stable band (70 to 90 percent of line rate) instead of swinging between 11 and 96 percent. |
| 5. Broken CNP return path or asymmetric sender response (`np_cnp_handled == 0`) | Switch `rx_ecn_marked_prio3` climbs by 15,000 or more, and `rx_pfc_prio3` climbs by 4,200 or more. The sender's `np_cnp_handled` stays at 0, and `rp_current_rate` stays pinned at 100 Gbps. | A reverse-path ACL or routing rule drops CNP frames (UDP 4791, opcode 129). Or CNPs on Priority 6 are misclassified into a congested queue. Or ECN and DCQCN are disabled on the receiver or sender NIC. | Audit bidirectional CNP reachability (DSCP 48 to Queue 6). Verify that `np_ecn_marked_roce_packets` on the receiver and `np_cnp_handled` on the sender track the switch `rx_ecn_marked_prio3`. |
| 6. Misaligned RDMA device or GID selection that looks like fabric congestion (`mlx5_1` vs `mlx5_0`) | `ib_write_bw -d mlx5_1 -i 1 10.20.8.5` degrades from 392 Gbps (2.1 s, 0 retries) on `mlx5_0` to 156 Gbps (8.2 s, 2.51x slower, 3.90x longer) with 24 `RETRY_EXC_ERR` completions and `rx_ecn_marked_prio3: 142` on `ens1f1`. | The process was bound to the wrong RDMA device or rail (`mlx5_1` / `ens1f1` instead of `mlx5_0` / `ens1f0`), which forces cross-rail routing and ECN marks. | Walk the 4-layer evidence ladder: physical (`rdma link show`), then route and MTU 9000, then RoCE GID and device, then QoS counters. Fix the process binding to `-d mlx5_0`. Never tune switch PFC or ECN for an endpoint selection bug. |
| 7. XON set equal to XOFF (no hysteresis) | The pause flaps. `tx_pfc_prio3` shows many short XON and XOFF pairs with no steady pause. Throughput is jagged even though the queue never drops a packet. | One draining packet triggers XON, and the next arriving packet triggers XOFF again. Zero hysteresis removes the dead band that keeps the pause stable. | Set XON below XOFF with a gap of about 25 percent of the buffer, as in the 75 percent XOFF and 50 percent XON example above. Recheck the counters over the same window. |
| 8. XON set to zero bytes | The link starves. Throughput stays low even when the queue is nearly empty, and the pause lasts until the queue is fully drained. | Resumption waits until the queue is completely empty, so the link sits idle while there is room to send. | Set XON to a positive level that leaves a gap below XOFF. Do not use zero. |
| 9. No headroom above XOFF | Tail drops appear on the lossless class right after a pause starts, even though PFC is enabled. | XOFF is set at or near the full buffer size, so bytes already in flight after XOFF have nowhere to go. | Keep headroom above XOFF sized from the cable length, transceiver delay and MTU formula. For a 400 Gbps path, a 500 m fiber needs about 298,064 bytes of flight headroom. |
| 10. K_max set at or above XOFF (broken threshold order) | PFC pauses fire before the ECN marks reach 100 percent. `tx_pfc_prio3` climbs while `rx_ecn_marked_prio3` stays low, so the warning never gets its full chance. | The threshold order `XON < K_min < K_max < XOFF < BufferMax` is broken. PFC becomes the main congestion mechanism, and it starves unrelated flows on the same class. | Check the threshold order on every lossless queue before you deploy it. Move K_max below XOFF, and keep ECN ahead of PFC. |

Two of these cases can look like congestion at first glance, but neither one is fabric congestion. One is a PFC leak onto management traffic. The other is a process bound to the wrong RDMA device. The fix lives in the host or switch configuration, not in the congestion settings.

Each remedy points at one layer. Fix that layer, check the counters again, and leave the other layers alone, so you can tell what your change did.

---

### Hands-on lab

#### Venue and scope

You can run this lab on a local workstation or on a GPU node. It uses a self-checking Python simulator, so no live switch hardware is needed. The live switch and adapter commands in the section above are marked `(untested here)`. They need real hardware, so this lab does not touch them.

The simulator is a model of the protocol rules, not a copy of any particular switch. It checks that the formulas, the thresholds and the state transitions in this part agree with one another. That makes it useful before a change. A wrong threshold order or a headroom that is too small will fail a check long before it reaches a rack. It cannot tell you how your hardware behaves under load, which is why the live commands in the section above still matter.

#### Step 1: Run the PFC, ECN and DCQCN verification lab

Run the verification script. It executes 28 checks against the protocol model in a companion module. Each check compares a value from this part with what the model computes. The script is named `pfc_ecn_dcqcn_lab.py`, and the companion module is named `pfc_ecn_dcqcn.py`.

```bash
python3 pfc_ecn_dcqcn_lab.py
```

When the lab passes, the output looks like the block below. The last line reads 28 passed and 0 failed.

```text
=== Lab: PFC, ECN and DCQCN in Depth ===
  [PASS] IP header ECN bits: 8-bit ToS = 6-bit DSCP + 2-bit ECN (00 Not-ECT drop, 01 ECT(1), 10 ECT(0), 11 CE)
  [PASS] RoCEv2 and CNP frame: UDP destination port 4791; CNP carries IB BTH opcode 129 (0x81, binary 10000001) and ECN 01
  [PASS] DSCP markings: RoCE data DSCP 26 -> Prio 3, CNP DSCP 48 -> Prio 6, and tcpdump tos 0xb8 >> 2 == DSCP 46 (EF)
  [PASS] IEEE 802.1Qbb PFC frame: 64B wire frame, Dst MAC 01:80:C2:00:00:01, Src 10:0e:7e:b7:a7:1b, EtherType 0x8808, Opcode 0x0101, Class 3 enable vector 0x0008, 16-octet Time field
  [PASS] IEEE 802.1Qbb quanta math (100 Gbps): 65,535 quanta * 512 bit-times = 33,553,920 bit-times = 335,539.2 ns (335.5392 us)
  [PASS] IEEE 802.1Qbb quanta math (200 Gbps and 400 Gbps): 200G max pause = 167.7696 us; 400G max pause = 83,884.8 ns (83.8848 us)
  [PASS] IEEE 802.1Qbb quanta math (800 Gbps and XON = 0): 800G max pause = 41,942.4 ns (41.9424 us); quanta = 0 is explicit XON un-pause (0.0 us)
  [PASS] mlnx_qos -i swp12 buffer profile: port rx buffer = 262,144 B, prio3 buffer = 65,536 B, XOFF = 49,152 B (75.0%), XON = 32,768 B (50.0%)
  [PASS] mlnx_qos -i swp12 headroom and hysteresis: headroom = 65,536 - 49,152 = 16,384 B (25.0%); hysteresis = 49,152 - 32,768 = 16,384 B (25.0%)
  [PASS] Flight-time headroom sizing (400 Gbps, MTU 9000): 2 m DAC needs 49,064 B (31,000 B wire + 18,064 B serialization); 500 m fiber (5,000 ns RTT) needs 298,064 B (280,000 B wire + 18,064 B serialization)
  [PASS] WRED ECN green and red zones (K_min = 150 KB, K_max = 1,500 KB): 100 KB -> 0.0 (GREEN_ZONE_FREE_FLOW); 1,600 KB -> 1.0 (RED_ZONE_100PCT_ECN_MARKING)
  [PASS] WRED ECN yellow zone linear ramp: at 487.5 KB (25% of [150, 1500]), p = 0.25; at midpoint 825 KB, p = 0.50 (YELLOW_ZONE_PROBABILISTIC_ECN)
  [PASS] DCQCN threshold ordering: valid ordering satisfies XON (32,768) < K_min (150,000) < K_max (1,500,000) < XOFF (2,000,000) < BufferMax (2,500,000)
  [PASS] Invalid threshold ordering detection: catches K_min >= K_max, K_max >= XOFF (PFC fires before ECN saturates), and XOFF == BufferMax (zero headroom)
  [PASS] DCQCN RP rate cut (400 to 200 Gbps sequence): at alpha = 1.0, R_c = 400 * (1 - 1.0/2) = 200.0 Gbps (max 50% cut, R_t = 400.0 Gbps); at alpha = 0.5, R_c = 300.0 Gbps
  [PASS] DCQCN RP 3-stage recovery: Fast Recovery step 1 raises 200 to 250.0 Gbps (R_t = 300); Additive Increase step 6 raises R_t to 310, R_c = 280.0 Gbps; Hyper-Increase step 9 raises R_t to 390, R_c = 335.0 Gbps while alpha decays
  [PASS] PFC Watchdog stage 1 (Detection) and stage 2 (drop mitigation): at 150 ms >= 100 ms threshold, drop mode flushes existing queue packets, drops new packets, and discards incoming pause frames to stop upstream propagation
  [PASS] PFC Watchdog forward mode and stage 3 (Restoration): forward mode ignores PFC and forwards queue packets; after 250 ms >= 200 ms quiet interval, restoration resumes lossless Ethernet
  [PASS] Pause tree walk: swp3 (rx_pfc = 41,823, tx_pfc = 41,810, rx_ecn_marked = 190, queue3_occupancy = 98%) is a middle relay hop; swp7 (tx_pfc = 0, rx_ecn_marked = 2,200) is the downstream receiver-facing port
  [PASS] Management priority leak: mlnx_qos enabled = [1,0,0,1,0,0,0,0] enables PFC on prio0 (management) alongside prio3 (RoCE), stalling SSH during training bursts; the fix sets enabled = [0,0,0,1,0,0,0,0]
  [PASS] Healthy ECN and CNP tracking (swp9): rx_ecn_marked_prio3 climbs 84,200 to 84,512 (delta 312), mlx5_0 np_ecn_marked_roce_packets = 305, np_cnp_handled = 298, rp_byte_reset = 1 -> HEALTHY_CLOSED_LOOP_CONTAINED
  [PASS] Scenario 1 (weak RP response / capacity bottleneck): rx_ecn_marked_prio3 = 412,880, rx_pfc_prio3 = 93,100, np_cnp_handled = 409,500 (99.18% of marks), but rp_current_rate = 98 Gbps on a 100G link
  [PASS] Scenario 2 (synchronized rate oscillation) and scenario 3 (broken return path): rp_current_rate swinging 100 -> 12 -> 95 -> 11 -> 96 Gbps (88 Gbps drop) diagnoses oscillation; np_cnp_handled = 0 diagnoses a broken reverse path
  [PASS] Bounded contention (60 s, 2 senders on 400G uplink): rx_ecn_marked_prio3 = 47,829, rx_pfc_prio3 = 412, tx_pfc_prio3 = 14, rx_prio3_packets delta = 51,132,578, tx_prio3_packets delta = 48,811,613; Sender A (89.2 Gbps) + Sender B (87.1 Gbps) = 176.3 Gbps
  [PASS] Evidence ladder: baseline fec_corrected_blocks = 412, fec_uncorrected_blocks = 0; healthy mlx5_0 (392 Gbps in 2.1 s, 0 retries) vs misaligned mlx5_1 (156 Gbps in 8.2 s, 2.51x slower, 24 RETRY_EXC_ERR, rx_ecn_marked_prio3 = 142)
  [PASS] Edge-case validation: compute_pfc_pause_duration rejects quanta > 65,535; evaluate_pfc_buffer_profile enforces 0 < XON < XOFF < PriorityBuffer
  [PASS] Hysteresis validation: XON == XOFF (49,152 B) is rejected as XON_GE_XOFF_NO_HYSTERESIS to prevent rapid pause and unpause oscillation
  [PASS] Source Flow Control (SFC, IEEE 802.1Qdw) and Congestion Signaling (CSIG, draft-ravi-ippm-csig-01): CSIG locator metadata has 4 fields (capacity, stage, device ID, link direction)

Summary: 28 passed, 0 failed (total 28)
```

Each PASS line names the rule it checks. When one fails, use that name to find the matching section of this part and reread it.

Read the PASS lines as a checklist of ideas rather than as a list of numbers. Each line tells you which concept the lab exercised, such as the pause frame format, the headroom sizing, the marking curve, or the rate recovery. If you can explain each line in your own words, you understand this part well enough to debug a live fabric.

---

### Common first mistakes (part 6.25)

1. Reading rising PFC counters as a sign of a healthy fabric. They are not. PFC is a reactive safety net, so sustained `rx_pfc_prio3` or `tx_pfc_prio3` activity means something failed to drain the queue before XOFF. That failure may sit in the ECN and DCQCN loop, in the routing, or in the destination capacity.
2. Enabling PFC on several priorities, or on Priority 0. SSH, BGP and Kubernetes control traffic then sits inside a pause domain. Keep PFC restricted to the dedicated lossless RoCE priority, Priority 3, so management traffic stays out of the pause domain.
3. Setting K_max at or above XOFF, or setting XOFF equal to BufferMax. If K_max is at or above XOFF, PFC pauses fire before WRED ECN marking reaches 100 percent. If XOFF equals the priority buffer size, there is zero headroom, so in-flight cable bytes overflow the queue after XOFF is sent.
4. Assuming a switch ECN mark proves that senders are slowing down. A switch that increments `rx_ecn_marked_prio3` has only proven that the Congestion Point marked the packet. To confirm the reverse CNP loop, verify `np_ecn_marked_roce_packets` on the receiver. Then check `np_cnp_handled` and `rp_current_rate` on the sender.
5. Tuning ECN or PFC thresholds when ECN marks drop to zero, or when one job slows down. Do not do that until you have checked more. A drop of ECN marks to zero often means a QoS classification bug moved RoCEv2 traffic into a lossy best-effort queue. A single-process throughput drop with `RETRY_EXC_ERR` completions is frequently a wrong local RDMA device or GID binding.

Before you touch a threshold, confirm that traffic lands in the right queue and binds to the right device. If you skip that check, you may tune a threshold that was never the problem.

A simple habit helps here. Before any change, capture the counters for the affected ports and the sender. After the change, capture them again over the same window. Compare the two sets, and only then decide whether the change helped.

---

### Exercises

Each exercise covers one part of this chapter. Keep your units straight, because bytes, bit-times and nanoseconds all appear in the same calculations. Exercises 1 through 4 are arithmetic. The tables and equations in sections 2 and 3 let you check each answer.

Work each exercise on paper before you open the tables. The first attempt shows you which idea is still weak. Then use the matching section to check the answer, and reread only the part you got wrong.

1. A congested switch port sends an 802.1Qbb XOFF frame for Priority 3 with a pause value of 65,535 quanta. Give the destination MAC address. Give the EtherType. Give the control opcode. Give the Class Enable Vector in hex. Calculate the pause duration in microseconds at 100 Gbps. Calculate it again at 800 Gbps. Then state what pause value an XON frame carries.
2. Your job is to size the headroom for two cables at 400 Gbps. Use the flight-time headroom calculator in the reference script to find the minimum flight-time headroom for a 2 m DAC cable. Do the same for a 500 m fiber. Read the output of `mlnx_qos -i swp12` next. Work out the headroom in bytes and as a percentage. Work out the hysteresis in bytes and as a percentage. Finally, say what fails when either one is zero.
3. A switch queue has K_min at 150 KB, K_max at 1,500 KB, P_max at 1.0, and XOFF at 2,000 KB. Calculate the marking probability at 100 KB. Calculate it at 487.5 KB, at 825 KB, and at 1,600 KB. Name the zone for each of those four levels. Then explain why a K_max of 55,000 B breaks DCQCN on a queue whose XOFF is 49,152 B.
4. A 400.0 Gbps RoCEv2 sender receives a CNP on UDP port 4791. Start with alpha at 1.0. Compute the new current rate R_c. Compute the target rate R_t. Compute the updated alpha. Repeat the calculation with an alpha of 0.5. Then trace Fast Recovery at step 1. Trace Additive Increase at step 6. Trace Hyper-Additive Increase at step 9.
5. A downstream host floods SpineA with XOFF frames. Trace the three stages of the PFC Watchdog on SpineA. Contrast the three Drop-mode actions with Forward mode. Explain how Source Flow Control improves on hop-by-hop PFC. Then explain how Congestion Signaling improves on it.
6. Picture a collective that slows down on a fabric where several counters look odd. Compare the two switch ports `swp3` and `swp7` in the failure table. Compare `swp9`, where the Reaction Point throttles weakly and the rate oscillates in sync. Look at the bounded contention test. Finish with the wrong rail in the rail comparison.

---

### Interview angles (part 6.25)

In a design review or an interview, the questions below come up again and again. Each one tests whether you can explain the mechanism, not just recite the acronym.

1. "What does PFC pause: an application, a flow, a priority, or an entire link?"
   - Trap to avoid: saying that PFC pauses a congested RoCE flow, or that it pauses the entire physical link. The second answer describes IEEE 802.3x Global Pause.
   - Strong answer: PFC under IEEE 802.1Qbb pauses one 802.1p priority class, on one link, in one direction. It has no visibility into individual flows or Queue Pairs. So every flow mapped to Priority 3 on that link halts together through head-of-line blocking. That is why strict QoS classification matters. Priority 0 management and storage must stay out of Priority 3.
2. "How do you find the root of a PFC pause tree using switch counters?"
   - Strong answer: Start by reading the per-port `rx_pfc_prio3`, `tx_pfc_prio3`, `queue3_occupancy` and `rx_ecn_marked_prio3` counters on every hop. A port where both `rx_pfc` and `tx_pfc` increment at high occupancy is a middle relay hop, passing backpressure upstream. Walk downstream in the direction of `rx_pfc` until you reach the egress port where `tx_pfc == 0` and `rx_ecn_marked_prio3` is high. That downstream bottleneck is the root of the pause tree.
3. "Draw the end-to-end DCQCN feedback loop and identify the four places it can fail."
   - Strong answer: Picture the loop as four stages. First, the forward RoCEv2 packet on UDP port 4791 must be classified into lossless Queue 3 and marked CE by the switch Congestion Point. Second, the CE-marked packet must reach the receiver Notification Point. Third, the receiver adapter must generate a CNP on Priority 6 that survives the reverse path. Fourth, the sender Reaction Point must process the CNP and apply a properly tuned rate cut. If any stage breaks, the switch keeps marking until the queue hits XOFF and triggers PFC.
4. "After a configuration change, switch ECN marks drop to zero. Why is that not automatically a win?"
   - Strong answer: Zero ECN marks is ambiguous until you prove two things. First, confirm that traffic still lands in Queue 3 by checking that `tx_prio3_packets` and `rx_prio3_packets` grow at the expected rate. A trust bug often sends RoCEv2 into best-effort Queue 0, where ECN is disabled. Second, confirm that packet drops and `RETRY_EXC_ERR` completions stay at zero while job completion time improves.

---

### Checkpoint questions (part 6.25)

Suppose you are mapping a 2-tier or 3-tier Clos fabric, and someone asks where the congestion will show up. The six congestion points below are the answer to check your map against.

<details>
<summary>**1. What are the six congestion points in a 2-tier or 3-tier Clos AI Ethernet fabric?**</summary>

1. Local leaf link (CP1): two servers on LeafA send line-rate traffic to a single south-facing port on LeafA.
2. Leaf-to-spine link (CP2): two servers on LeafA hash onto the same northbound uplink, from LeafA to SpineA.
3. Spine-to-leaf link (CP3): servers on LeafA and LeafB converge at SpineA onto a single southbound downlink to LeafD.
4. Leaf-to-server link (CP4): traffic spread across SpineA and SpineB converges at LeafD onto one receiver server link.
5. Spine-to-super-spine link (CP5): flows at SpineA hash onto a single northbound uplink to SuperSpineA.
6. Super-spine-to-spine link (CP6): multi-pod flows at SuperSpineA converge onto a single southbound downlink to SpineC.
</details>

<details>
<summary>**2. Why is a switch queue with only ECN enabled called a "lossy queue", whereas a queue with PFC enabled is called a "lossless queue"?**</summary>

ECN signals congestion end to end. The marked packet has to travel forward to the receiver, and the receiver has to send a CNP back before the sender slows. If traffic bursts faster than that round trip, the buffer overflows and drops packets, which makes it a lossy queue. PFC works differently. When XOFF is crossed, it sends an 802.1Qbb XOFF frame straight to the immediate upstream neighbor, across one hop. That pause stops transmission before the headroom buffer overflows, so the queue stays lossless.
</details>

<details>
<summary>**3. How are the 8 bits of the IP ToS / Traffic Class byte partitioned between DSCP and ECN, and what do the four 2-bit ECN codepoints (`00`, `01`, `10`, `11`) mean?**</summary>

The upper 6 bits hold a DSCP value from 0 to 63, which QoS uses to mark the traffic class. The lower 2 bits hold the ECN field.

- `00` (Not-ECT): the transport is not ECN-capable, so a congested switch drops the packet.
- `01` (ECT(1)) and `10` (ECT(0)): these are ECN-capable codepoints, and switches treat them the same. `01` is also set on returning CNP frames.
- `11` (CE, Congestion Experienced): a congested switch sets this when queue depth crosses the ECN threshold.
</details>

<details>
<summary>**4. What UDP port, InfiniBand BTH opcode, ECN codepoint and DSCP value identify a RoCEv2 Congestion Notification Packet (CNP)?**</summary>

A CNP is a RoCEv2 packet on UDP destination port 4791. The destination adapter generates it with InfiniBand Base Transport Header opcode 129. It carries IP ECN bits set to `01`, and it typically carries DSCP 48, which maps to high-priority control Queue 6. That mapping keeps CNPs from waiting behind congested Priority 3 data. The CNP also carries the number of the congested destination Queue Pair. If you capture one, you can read that Queue Pair number straight from it.
</details>

<details>
<summary>**5. What are the exact Layer 2 header fields of an IEEE 802.1Qbb PFC XOFF frame for Priority 3?**</summary>

Here are the fields of a Priority 3 XOFF frame, as they appear on the wire.

```text
Wire size:            64 bytes
Destination MAC:      01:80:C2:00:00:01 (link-local MAC control multicast)
Source MAC:           Sending switch port MAC (e.g., 10:0e:7e:b7:a7:1b)
EtherType:            0x8808
Control opcode:       0x0101 (Class-Based Flow Control)
Class Enable Vector:  0x0008 (1 << 3, enabling Class 3 while C0 to C2 and C4 to C7 are 0)
Time field:           16 octets (8 classes x 2 octets), Class 3 = 65535 (0xFFFF) for XOFF or 0 (0x0000) for XON
```
</details>

<details>
<summary>**6. How many bit-times are in one IEEE 802.1Qbb pause quantum, and what is the maximum pause duration (65,535 quanta) at 100 Gbps, 200 Gbps, 400 Gbps and 800 Gbps?**</summary>

One quantum is 512 bit-times, so the maximum of 65,535 quanta is 33,553,920 bit-times. Divide that by each link speed to get the pause duration.

```text
100 Gbps:  33,553,920 / 100 = 335,539.2 ns = 335.5392 us
200 Gbps:  33,553,920 / 200 = 167,769.6 ns = 167.7696 us
400 Gbps:  33,553,920 / 400 =  83,884.8 ns =  83.8848 us
800 Gbps:  33,553,920 / 800 =  41,942.4 ns =  41.9424 us
```
</details>

<details>
<summary>**7. How do you calculate the minimum PFC headroom buffer for a 2 m DAC cable versus a 500 m optical fiber at 400 Gbps with MTU = 9,000 bytes and 600 ns transceiver/ASIC delay?**</summary>

Use the flight-time headroom equation from section 2.4, and apply it to both links:

```text
2 m DAC:      RTT_cable = 20 ns    | total = 620 ns   | wire = 31,000 B  | + 18,064 B serialization = 49,064 bytes
500 m fiber:  RTT_cable = 5,000 ns | total = 5,600 ns | wire = 280,000 B | + 18,064 B serialization = 298,064 bytes (+249,000 B delta)
```
</details>

<details>
<summary>**8. In `mlnx_qos -i swp12`, Priority 3 has a 65,536-byte buffer out of a 262,144-byte port buffer, XOFF = 49,152 bytes, and XON = 32,768 bytes. What are the headroom and hysteresis, and why are both required?**</summary>

The headroom is 16,384 bytes, or 25.0 percent above XOFF. It absorbs packets that are still in flight after XOFF is sent. The hysteresis is also 16,384 bytes. It is the 25.0 percent gap between XOFF at 75.0 percent and XON at 50.0 percent, and it stops XOFF and XON from oscillating around a single queue fill level. You need both, because headroom prevents loss and hysteresis prevents rapid toggling.
</details>

<details>
<summary>**9. How does WRED compute ECN marking probability across the green, yellow and red zones (K_min = 150 KB, K_max = 1,500 KB, P_max = 1.0)?**</summary>

Suppose you walk a queue from empty into the red zone. The probability stays at zero in the green zone, rises in a straight line through the yellow zone, and reaches 1.0 in the red zone.

```text
Green zone (q < 150 KB, e.g., 100 KB):       P_mark = 0.0 (0%, free flow)
Yellow zone (150 KB <= q < 1,500 KB):        P_mark = (q - 150) / (1500 - 150) -> 0.25 (25%) at 487.5 KB; 0.50 (50%) at 825 KB
Red zone (q >= 1,500 KB, e.g., 1,600 KB):    P_mark = 1.0 (100% of packets marked with CE)
```
</details>

<details>
<summary>**10. Why must DCQCN thresholds strictly obey `XON < K_min < K_max < XOFF < BufferMax`?**</summary>

Keeping `K_min < K_max < XOFF` lets WRED ECN marking start early and reach 100 percent before the buffer hits XOFF. That gives the DCQCN loop time to slow the offending Queue Pairs without firing class-wide PFC pauses. Keeping `XOFF < BufferMax` preserves lossless flight-time headroom, and `XON < XOFF` provides drain hysteresis.
</details>

<details>
<summary>**11. How does a DCQCN Reaction Point cut its transmission rate upon receiving a CNP, and what is the maximum single-step cut?**</summary>

When a CNP arrives, the sender saves R_t from R_c, then cuts its current rate using the congestion estimate alpha. Alpha stays between 0 and 1, so a single cut can remove at most half of the rate. At alpha = 1.0, the largest single-step cut is 50 percent. A 400.0 Gbps sender therefore cuts to at least 200.0 Gbps in one step.
</details>

<details>
<summary>**12. How do the three stages of DCQCN rate recovery (Fast Recovery, Additive Increase, Hyper-Additive Increase) work when CNPs stop arriving?**</summary>

While alpha decays toward zero, the sender moves through three recovery phases:

```text
1. Fast Recovery (step <= F):               keeps R_t fixed; R_c = (R_c + R_t) / 2 (e.g., 200.0 and 300.0 -> 250.0 Gbps)
2. Additive Increase (step > F, 1 counter): R_t = min(LineRate, R_t + R_AI); R_c = (R_c + R_t) / 2 (e.g., R_t = 310.0 -> R_c = 280.0 Gbps)
3. Hyper-Additive Increase (both > F):      R_t = min(LineRate, R_t + i * R_HAI); R_c = (R_c + R_t) / 2 (e.g., R_t = 390.0 -> R_c = 335.0 Gbps)
```
</details>

<details>
<summary>**13. List the five steps by which a PFC pause frame propagates hop by hop from an egress port to an upstream switch.**</summary>

Suppose a transit switch receives a PFC XOFF frame on an egress port. You can follow the chain in five steps.

1. The PFC XOFF frame arrives on an egress interface.
2. The switch pauses transmission on the matching egress queue.
3. Packets headed for that paused queue pile up in the ingress lossless buffer, which breaches the ingress XOFF threshold.
4. The ingress port generates a new PFC XOFF frame toward its upstream neighbor.
5. The cycle repeats hop by hop back to the sender network adapters.
</details>

<details>
<summary>**14. What are the three stages of the PFC Watchdog, and what three actions does Drop mitigation perform?**</summary>

1. Detection: the Watchdog monitors the pause duration per port. If the port stays paused for at least T_detect, such as 100 ms, it flags a PFC storm.
2. Mitigation: in Drop mode, the switch discards all packets already in the output queue, and it discards new packets arriving for that queue. It also discards incoming pause frames for that priority group, so pauses do not propagate upstream. In Forward mode, the switch ignores received PFC frames and forwards packets.
3. Restoration: once received PFC frames stay below the threshold for at least T_restore, such as 200 ms, the queue is un-paused and lossless Ethernet resumes.
</details>

<details>
<summary>**15. How does Source Flow Control (SFC, IEEE 802.1Qdw) differ from both ECN and traditional hop-by-hop PFC?**</summary>

When a transit switch queue crosses its SFC threshold, SpineA trims the packet payload and reverses the source and destination IP headers. It then sends a flow-specific SFC signal straight back to the source leaf. Unlike ECN, it skips the forward trip to the destination and back. Unlike PFC, it targets one flow instead of pausing the whole traffic class. The ingress leaf can then forward the signal, or translate it to PFC for the server.
</details>

<details>
<summary>**16. Where is a Congestion Signaling (CSIG, `draft-ravi-ippm-csig-01`) tag placed in a packet, what are its three sections, and what four fields are in its locator metadata?**</summary>

The CSIG tag sits between the Layer 2 Ethernet header and the Layer 3 IP header. Its three sections are Signal Type, Signal Value and Locator Metadata. The Locator Metadata encodes four fields: the capacity of the bottleneck, its stage, its device ID, and whether the link is an uplink or a downlink.
</details>

<details>
<summary>**17. On a leaf switch, `swp3` shows `rx_pfc_prio3 = 41,823`, `tx_pfc_prio3 = 41,810`, `rx_ecn_marked_prio3 = 190`, and `queue3_occupancy = 98%`, while `swp7` shows `tx_pfc_prio3 = 0` and `rx_ecn_marked_prio3 = 2,200`. Which port is the relay hop, and where does the fix belong?**</summary>

Port `swp3` is a middle relay hop. It receives pause from downstream and passes it upstream. Port `swp7` sits nearest the receiver. It shows heavy receiver-edge congestion, with 2,200 ECN marks and zero transmitted PFC frames. So the fix belongs at the downstream destination bottleneck, not at the middle relay hops.
</details>

<details>
<summary>**18. Why did SSH management sessions stall during training bursts when `mlnx_qos -i swp12` showed `enabled: 1 0 0 1 0 0 0 0`, and how do you verify the fix?**</summary>

That configuration enabled PFC on Priority 0, which carries default management traffic, alongside Priority 3 for RoCE. Training backpressure could therefore pause management traffic. To fix it, you set `enabled: 0 0 0 1 0 0 0 0`, then run a repeat congestion test. You verify that `rx_pfc_prio0` stays at zero and that SSH latency stays flat.
</details>

<details>
<summary>**19. Contrast the counter signatures of a healthy DCQCN loop (`swp9` delta 312), a weak RP response (412,880 marks, 98 Gbps), and synchronized oscillation (`100 -> 12 -> 95 -> 11 -> 96 Gbps`).**</summary>

On the healthy contained loop, `swp9` shows `rx_ecn_marked_prio3` rising by 312. The endpoint counters track it, with `np_ecn_marked_roce_packets` at 305 and `np_cnp_handled` at 298, and there is zero PFC. In a weak RP response, `rx_ecn_marked_prio3` reaches 412,880 and `np_cnp_handled` reaches 409,500. Yet `rp_current_rate` stays at 98 Gbps on a 100G link, and PFC forces 93,100 frames. In synchronized oscillation, `rp_current_rate` swings from 100 Gbps down to 12 Gbps and back every second, because the rate cuts are too aggressive and the recovery is too fast.
</details>

<details>
<summary>**20. In the rail comparison, why did `ib_write_bw -d mlx5_1 -i 1 10.20.8.5` drop from 392 Gbps to 156 Gbps with 24 `RETRY_EXC_ERR` completions, and which layer of the evidence ladder caught it?**</summary>

The Layer 1 physical link state and the Layer 2 route and MTU 9000 checks were clean. The Layer 3 RoCE device and GID selection caught the first divergence. Selecting `-d mlx5_1` forced traffic onto the nonpreferred rail `ens1f1`, instead of `mlx5_0` on `ens1f0`. Restoring `-d mlx5_0` returned throughput to 392 Gbps in 2.1 seconds, without touching switch QoS.
</details>

---

### What was checked and what was not (part 6.25)

The verification script above ran locally and passed 28 of 28 checks against the protocol model. It checks the arithmetic and the rules, not a live switch. None of the `mlnx_qos`, `ethtool -S`, `mlx5_cnp_stats`, `rdma link`, `ibv_devinfo` or `ib_write_bw` commands in this part ran on live switch or ConnectX hardware. Those commands are marked `(untested here)`. The counter values, such as `rx_pfc_prio3 = 41823` and `rp_current_rate = 98 Gbps`, are sample figures from the source notes.

The watchdog timers in this part (detect at 100 ms, restore after 200 ms) differ from the 50 ms example in the RoCEv2 part. Confirm the timer values for your switch model before you set them.

---

## 6.26 Data center bridging and QoS for AI

### Basics before you start

In simple words, this part explains how one Ethernet network carries many kinds of traffic without letting one kind break the others. Quality of service (QoS) means the rules that decide which packet goes first, and which one waits or gets dropped.

- Traffic class (TC). A hardware lane inside the switch or NIC. Each class has its own queue and its own rules.
- Priority. A label from 0 to 7 that a packet carries. The switch maps each priority to a traffic class.
- DSCP (Differentiated Services Code Point). A 6-bit marking in the IP header. It says which service a packet wants.
- PCP (Priority Code Point). A 3-bit marking in the Ethernet VLAN tag. It does the same job at Layer 2.
- Trust boundary. The switch port where the switch decides whether to believe the incoming marking.
- ETS (Enhanced Transmission Selection, IEEE 802.1Qaz). The rule that shares link bandwidth between classes when the link is busy.
- Strict priority. A queue that always goes first when it has packets. Without a cap, it can take the whole link.
- DWRR (Deficit Weighted Round Robin). A scheduler that serves each queue in turn, in proportion to its weight.
- DCBX (Data Center Bridging Exchange). The neighbor-to-neighbor message exchange that shares the ETS and PFC settings over LLDP.
- LLDP (Link Layer Discovery Protocol). A simple message that each link sends to its neighbor to announce its settings.
- Buffer pool. The part of the switch memory set aside for one kind of traffic. Lossless pools and shared lossy pools are different.
- Drift. A slow, unplanned change in one device's settings. It is the hardest QoS fault to see.

A tiny example makes the idea concrete. A checkpoint write sends a large burst of storage traffic. If that burst lands in the RoCE lane, it can fill the lossless buffer and pause the GPU collectives. If it lands in the storage lane, the GPUs keep running.

GPU training traffic does not travel alone. The AllReduce and AllToAll collectives on UDP port 4791 share adapters and switch ports with many other services. Those services include checkpoint writes, dataset reads, BGP routing keepalives, Kubernetes remote procedure calls (RPCs), Prometheus scrapes and operator SSH sessions. An RPC is a small request that one service sends to another and then waits on. A Prometheus scrape is a periodic pull of metrics. If the fabric treats all of these streams as one queue, a checkpoint burst can delay Congestion Notification Packets. Those late feedback messages reach the senders too slowly for them to react. The same burst can also trigger PFC pauses that stall the synchronous training steps across the cluster.

Data Center Bridging and Quality of Service give the fabric a contract, like house rules for a shared road. The contract has four parts. First, classification and marking record the workload's intent in the packet header. Second, ETS decides how the link is shared. Third, DCBX advertises or audits the ETS weights, the PFC bitmasks and the application priorities. Fourth, buffer pool carving splits the switch memory between lossless and lossy traffic. Each part depends on the others. Keep the four parts in mind as you read, because each later section tests one of them.

```text
Four pillars of AI Ethernet Data Center Bridging (DCB) and QoS:
  1. Classification and trust boundaries:
     - 6-bit DSCP in the 8-bit IP ToS / Traffic Class byte (0 to 63) or 3-bit 802.1p PCP in the 802.1Q VLAN tag (0 to 7)
     - Ingress trust enforcement (trust dscp vs trust pcp vs untrusted rewrite) prevents silent queue drift
  2. Queueing and ETS (IEEE 802.1Qaz):
     - Maps internal priorities (0 to 7) to hardware traffic classes (TC0 to TC7)
     - Rate-capped strict priority (TSA 0 / LLQ) for CNPs (TC6, BTH opcode 129 / 0x81)
     - Work-conserving DWRR (TSA 2 / CBWFQ) across RoCE (TC3), storage (TC4, NVMe-o-TCP port 8009 / NVMe-o-RDMA), control (TC2) and best effort (TC0)
  3. Data Center Bridging Exchange (DCBX, IEEE 802.1Qaz over LLDP EtherType 0x88CC):
     - Uses IEEE 802.1 OUI 00:80:C2 subtypes 9 (ETS Cfg), 10 (ETS Rec), 11 (PFC) and 12 (Application Priority, UDP 4791 to Priority 3)
     - Enforces the Willing bit state machine (SWITCH_PEER Willing = 1 or 0 vs BOTH_LOCAL_STATIC Willing = 0 or 0)
  4. Switch buffer pool carving:
     - Balances dedicated lossless PFC headroom (65,536 B, or 25 percent, per lossless priority on a 262,144 B port buffer) against shared lossy burst absorption (75 percent)
```

This part focuses on end-to-end QoS system design. It covers the ETS and DCBX state machines, the buffer pool carving math, trust-boundary drift detection and production validation. It builds on the PFC, ECN and DCQCN material earlier in this chapter.

### 1. End-to-end QoS architecture and the small class model for AI fabrics

#### 1.1 The highway lanes model and why every control has a single job

Picture one physical link carrying very different kinds of traffic. On a shared AI Ethernet fabric, one wire can carry storage, control and RDMA collectives at the same time. Each kind has its own loss and latency needs. Suppose a large storage checkpoint shares a queue with the RDMA collectives. The training steps then stall behind packets that are paused or dropped, even though the collective traffic itself was healthy.

Think of an eight-priority Ethernet link as a highway with several lanes. Each lane has its own rules, and the lanes meet only at the switch ports. Priority 0 on TC0 is the public lane. It carries bulk transfers, container image pulls and operator traffic. Under congestion, those packets wait in a lossy queue or get dropped. TCP is built for that. It notices the loss and backs off.

Priority 2 on TC2 is the service lane. It carries BGP routing updates, Kubernetes heartbeats and cluster monitoring. Those messages are small, but they must arrive on time. That lane needs a guaranteed minimum bandwidth share, so control-plane sessions never time out during a training burst. A heartbeat that arrives late can make a healthy node look dead.

Priority 4 on TC4 is the heavy-load lane. It carries large storage payloads over NVMe-o-TCP on port 8009. It also carries parallel file systems such as Lustre, GPFS, BeeGFS and WekaFS. A parallel file system spreads one file across many storage servers. This lane needs a 30 percent minimum bandwidth share under contention. TCP recovers cleanly from occasional packet drops, so the lane can stay lossy by design. Storage traffic also deserves its own review each time a new file system or backup tool joins the cluster. A new client can change the load on the lane without any setting change, so the lane needs watching as well as configuring.

Priority 3 on TC3 is the express lane for RoCEv2 AI compute traffic on UDP destination port 4791. On a 400 Gbps or 800 Gbps link, a Go-Back-N retransmission badly hurts collective completion time. One lost packet makes the sender resend a long run of data. So this lane relies on ECN for early rate control, and on narrowly scoped PFC as the backstop. It should never drop a packet because the buffer overflowed. The RoCE lane is valuable because its traffic is sensitive to delay and loss. It gets the most careful treatment, and everything else must stay out of its way.

Priority 6 on TC6 is the fast lane for CNP feedback frames. It uses rate-capped strict priority, so backward congestion notifications never wait behind jumbo data frames. The rate cap keeps this lane from carrying so much traffic that it blocks the other lanes.

A misclassified flow shows how these lanes fail, and the failures are easy to miss. Suppose a storage flow or an untrusted bulk transfer lands in Priority 3 by accident. A checkpoint write then enters the lossless RoCE lane. It fills the Priority 3 buffer, triggers PFC pause frames and freezes GPU collectives across the switch. The reverse case is harder to see. If a RoCEv2 packet is silently reclassified into Priority 0 at a downstream switch hop, ping and TCP still pass. Meanwhile RDMA collectives suffer unexplained tail drops and `RETRY_EXC_ERR` completions, which are retry-exhausted errors reported by the adapter.

The lesson from both failures is the same. A lane is only as good as the marking that places traffic into it. Most QoS incidents do not come from a missing feature. They come from a packet that was placed in the wrong lane and then behaved exactly as that lane was built to behave.

```mermaid
flowchart LR
    A["App / NCCL / Storage<br/>Sets Socket/QP DSCP"] --> N["ConnectX NIC egress<br/>Maps DSCP to Prio and TC"]
    N --> I["Switch ingress port<br/>Trust DSCP or PCP?"]
    I -->|"Trusted DSCP 26/46"| Q3["Lossless queue TC3<br/>ECN + PFC + ETS 50%"]
    I -->|"Untrusted / PCP drift"| Q0["Lossy queue TC0<br/>Best effort (WRONG)"]
    Q3 --> S["Egress scheduler (ETS)<br/>Strict TC6 + DWRR TCs"]
    Q0 -.->|"Ping and IP work; RDMA<br/>drops (rx_prio0_discard)"| DRIFT["Silent drift:<br/>no alarm fires"]
    S --> L["Next fabric hop<br/>Spine / receiver leaf"]
```

The table below lists the six control mechanisms and the one question each one answers. Start from a symptom, then ask which control should have handled it. Read the last column with care, because each mechanism leaves some jobs to the others.

| Control mechanism | Layer, header or hardware block | Primary question it answers | What it does not provide |
|---|---|---|---|
| DSCP and 802.1p PCP marking | L3 IP ToS byte (6-bit DSCP) or L2 802.1Q tag (3-bit PCP) | Which service class should this packet use? | Guaranteed end-to-end treatment if a downstream hop rewrites or ignores the tag |
| Ingress classification and trust | Switch ingress pipeline (`mlnx_qos --trust dscp` vs `pcp`) | Which internal priority (0 to 7) and egress queue (TC0 to TC7) receives the frame? | Extra link bandwidth or workload authentication |
| Queue scheduling (strict vs DWRR) | Egress port scheduler (TSA 0 strict priority vs TSA 2 DWRR) | Which non-empty egress queue is transmitted next on the wire? | Fairness across classes, unless weights and strict-priority policers are configured |
| Enhanced Transmission Selection (ETS) | IEEE 802.1Qaz bandwidth-sharing controller | What minimum bandwidth share does each traffic class receive under contention? | A hard, walled-off reservation when a class is idle, or a hard ceiling when other classes are idle |
| Explicit Congestion Notification (ECN) | RFC 3168 (2-bit IP ECN field, `10` to `11` via WRED `K_min` and `K_max`) | Should the sending RDMA Queue Pair (QP) or TCP socket reduce its injection rate? | Immediate link-local loss protection during a sub-RTT microburst |
| Priority Flow Control (PFC) | IEEE 802.1Qbb L2 MAC control (`0x8808`, opcode `0x0101`) | Can a loss-sensitive queue (Priority 3) pause its immediate upstream link peer before overflowing? | Flow-level isolation (it pauses the entire priority class) or extra fabric capacity |

Each row answers one question and states plainly what that mechanism cannot do. When you debug a QoS problem, ask which of these mechanisms should have handled the packet, and then check whether it did. Read the table from the bottom up as well. Start with PFC, then move to ETS and ECN. You will notice that the mechanisms cover for one another only partly, which is why no single row can be trusted alone.

#### 1.2 Designing a small, explainable QoS class model

A common mistake is to start from the hardware maximum of eight priorities and invent eight separate policies. Every extra class takes its share of buffer memory. It also adds `mlnx_qos` and DCBX configuration lines on thousands of ports, and it makes incidents harder to triage. Start instead from the workload intents and the failure domains. A failure domain is the set of systems that break together. Add a class only when it has a distinct congestion behavior, an owner, a failure policy and a validation test.

Name each class by its job, not by its number. That keeps the model readable. A class called storage-checkpoint tells the next engineer what to protect. A class called TC4 tells them only where the packets go.

| Workload intent | Typical protocols and ports | Recommended DSCP (hex ToS with ECT(0) or 00) | `mlnx_qos` 8-value bucket | 802.1p priority (PCP) | Hardware traffic class (TC) | Loss control (PFC and ECN) | IEEE 802.1Qaz TSA and ETS share |
|---|---|---|---|---|---|---|---|
| Best effort | Bulk TCP, image pulls, general traffic | DSCP 0 (CS0 or DF, `0x00`) or DSCP 10 (AF11, `0x28`) | `0-7`, `8-15` | Priority 0 | TC0 | Lossy (tail drop or WRED) | `dwrr` (TSA 2), 10 percent |
| Infrastructure and control | BGP, Kubernetes API, Prometheus, SSH | DSCP 24 (CS3, `0x60`) or DSCP 34 (AF41, `0x88`) | `24-31`, `32-39` | Priority 2 | TC2 | Lossy (protected minimum share) | `dwrr` (TSA 2), 10 percent |
| RoCEv2 AI compute | NCCL collectives, GPUDirect RDMA (UDP 4791) | DSCP 26 (AF31, `0x6a` with ECT(0)) or DSCP 46 (EF, `0xb8` with 00) | `24-31` or `40-47` | Priority 3 | TC3 | Lossless (PFC on and ECN on) | `dwrr` (TSA 2), 50 percent |
| Storage and checkpointing | NVMe-o-TCP (TCP 8009), parallel FS (NFS, Lustre, WekaFS) | DSCP 18 (AF21, `0x4a` with ECT(0)) | `16-23` | Priority 4 | TC4 | Lossy (PFC off, TCP ECN on) | `dwrr` (TSA 2), 30 percent |
| CNP and critical control | RoCEv2 CNP (BTH opcode `0x81`), LACP, LLDP | DSCP 48 (CS6, `0xc1` with ECT(1)) or DSCP 56 (CS7, `0xe0`) | `48-55`, `56-63` | Priority 6 | TC6 | Lossy (never paused, low occupancy) | `strict` (TSA 0), policed cap 20 Gbps (5 percent of 400G) |

The table rests on three design rules, and each one protects the fabric in a different way. The first rule is about weights. The DWRR percentages across TC0, TC2, TC3 and TC4 sum to 100 percent (10 percent + 10 percent + 50 percent + 30 percent = 100 percent). The sum has to match the whole link, or the split becomes unclear. That sum satisfies the IEEE 802.1Qaz requirement for Enhanced Transmission Selection classes. Read the weights as a promise about contention, not as a promise about idle time. When every class is busy, each one gets its share. When some classes are quiet, the busy ones can use the spare capacity.

The second rule is about lossless traffic. Only TC3 on Priority 3 has PFC enabled. When storage uses NVMe-o-TCP on TCP port 8009 or parallel NFS, keeping TC4 on Priority 4 lossy with TCP ECN preserves 75 percent of the port buffer for shared burst absorption. That shared share absorbs bursts from everyone. Keeping storage lossy also stops storage congestion from generating PFC pause frames that would freeze the GPUs. A second lossless class on Priority 4 is considered only if a deployment runs NVMe-o-RDMA over the same physical switches. Even then, dedicated storage fabrics are preferred at scale.

The third rule is about what QoS cannot do. QoS is neither tenant security nor capacity planning. An endpoint can mark any DSCP value it chooses, unless the ingress switch port enforces a trust or ACL policy. QoS decides which queue a packet enters and how contention is arbitrated. It does not authenticate a tenant, prevent lateral movement between hosts, or create bandwidth when aggregate demand exceeds link capacity. Those jobs belong to other controls.

Before you add a new class, confirm that someone owns it, that it has a failure policy and that a test proves it works. A class without those three is a guess that will eventually surprise someone.

---

### 2. Packet markings, IP ToS byte math and QoS trust boundaries

#### 2.1 Encoding and decoding the 8-bit IP ToS / Traffic Class byte vs 802.1p PCP

Suppose you run `tcpdump -v` on a GPU server to check RoCEv2 markings, and the output shows a hex value in the `tos` field. That value looks like a random number, but it is not. `tcpdump` prints the whole 8-bit IP Type of Service byte in hexadecimal. It does not print the 6-bit DSCP as a plain integer. Engineers who read the hex `tos` byte as a decimal DSCP value end up chasing marking bugs that do not exist, or they configure the wrong switch buckets.

A packet can carry class-of-service markings at Layer 2, at Layer 3, or at both. At Layer 2, an IEEE 802.1Q VLAN tag adds a 4-byte header after the source MAC (TPID `0x8100`). The TPID is the tag protocol identifier that tells the switch a VLAN tag follows. Inside that tag, the 3-bit Priority Code Point holds a value from 0 to 7. A 1-bit Drop Eligible Indicator comes next, and a 12-bit VLAN ID from 0 to 4095 follows it. Those are the bits a switch reads when it wants a Layer 2 priority.

Pure routed Layer 3 Ethernet links use untagged frames, so they carry no PCP bits on the wire. That detail becomes important in the trust-boundary discussion below. At Layer 3, every IPv4 or IPv6 packet carries an 8-bit ToS or Traffic Class byte. The upper 6 bits hold the DSCP value, and the lower 2 bits hold the ECN state. Both fields live in the same byte, so a single byte tells the switch both the class and the congestion state.

A quick way to remember the difference is this. A Layer 2 marking travels in a VLAN tag that a routed hop can strip away. A Layer 3 marking travels in the IP header, which every router forwards.

```text
IP ToS / Traffic Class byte bit-shift equations:
  ToS_byte = (DSCP << 2) | ECN
  DSCP     = ToS_byte >> 2
  ECN      = ToS_byte & 0x03
  mlnx_qos 8-value DSCP buckets: 0-7, 8-15, 16-23, 24-31, 32-39, 40-47, 48-55, 56-63
```

The math is two shifts and a mask. To build the ToS byte, you shift the DSCP left by two bits and add the ECN state. To go back, you shift right to recover the DSCP, and you mask off the low bits to recover the ECN state. Walk one example by hand. Take DSCP 26 with ECT(0), and the byte comes out as the table's 106 value. Reverse it, and you land on DSCP 26 again.

Use the table below as a lookup when you read a `tcpdump` hex value and need to know which class it belongs to. Find the hex value in the fifth column, then check the bucket and the priority beside it.

Two details trip people up. The first is that the table gives values for the whole ToS byte, not for the DSCP alone. The second is that the `mlnx_qos` bucket is a range, so DSCP 26 and DSCP 24 share a bucket. Keep both in mind when you read a capture.

| Traffic type | 6-bit DSCP (decimal and binary) | 2-bit ECN state | 8-bit ToS calculation `(DSCP << 2) \| ECN` | `tcpdump -v` hex output | `mlnx_qos` 8-value DSCP bucket | Mapped 802.1p priority |
|---|---|---|---|---|---|---|
| Best effort (CS0 / DF) | 0 (`000000`) | `00` (0, Not-ECT) | `(0 << 2) \| 0 = 0` | `tos 0x0` (`0x00`) | `0-7` | Priority 0 |
| Storage (AF21) with ECT(0) | 18 (`010010`) | `10` (2, ECT(0)) | `(18 << 2) \| 2 = 74` | `tos 0x4a` (74) | `16-23` | Priority 4 |
| Control (CS3) | 24 (`011000`) | `00` (0, Not-ECT) | `(24 << 2) \| 0 = 96` | `tos 0x60` (96) | `24-31` | Priority 2 |
| RoCEv2 data (AF31) with ECT(0) | 26 (`011010`) | `10` (2, ECT(0)) | `(26 << 2) \| 2 = 106` | `tos 0x6a` (106) | `24-31` | Priority 3 |
| RoCEv2 data (AF31) with CE | 26 (`011010`) | `11` (3, CE marked) | `(26 << 2) \| 3 = 107` | `tos 0x6b` (107) | `24-31` | Priority 3 |
| RoCEv2 data (EF) with 00 | 46 (`101110`) | `00` (0, Not-ECT) | `(46 << 2) \| 0 = 184` | `tos 0xb8` (184) | `40-47` | Priority 3 |
| RoCEv2 CNP (CS6) with ECT(1) | 48 (`110000`) | `01` (1, ECT(1)) | `(48 << 2) \| 1 = 193` | `tos 0xc1` (193) | `48-55` | Priority 6 |
| Network control (CS7) | 56 (`111000`) | `00` (0, Not-ECT) | `(56 << 2) \| 0 = 224` | `tos 0xe0` (224) | `56-63` | Priority 6 |

In NVIDIA `mlnx_qos` output, the 64 DSCP values appear in eight buckets of eight consecutive codepoints. That layout is easy to read once you know it. DSCP 26 sits in bucket `24-31`. DSCP 46 sits in bucket `40-47`, and DSCP 48 sits in bucket `48-55`. The table shows that DSCP 26 with ECT(0) and DSCP 26 with CE both map to Priority 3. The ECN state does not change the queue, which is what you want, because congestion marks must not move a packet out of its lossless lane.

#### 2.2 Trust boundaries, untrusted ingress rewrites and PCP vs DSCP across L2 and L3 hops

A GPU host can mark every RoCEv2 packet correctly, and one misconfigured switch port can still break the policy. The marking is only a request, and the port decides whether to honor it. If that port uses the wrong trust mode, it quietly sends RoCEv2 packets into a lossy queue. Every switch ingress port and adapter interface runs in one of three classification trust states.

Under `trust dscp`, the port reads the 6-bit IP DSCP field and maps it through the 64-entry DSCP-to-priority table. Each DSCP value has its own entry in that table, so the port knows the priority for every possible marking. IP headers survive Layer 3 routing across leaf, spine and super-spine switches, because routers forward the header unchanged. That means `trust dscp` keeps the classification intact end to end, without needing VLAN tags.

Under `trust pcp`, the port ignores the IP DSCP field and reads only the 3-bit PCP field in an 802.1Q VLAN header. That works on a Layer 2 segment where tags are present. Now suppose a port stays in `trust pcp` and receives an untagged routed IP packet. No 802.1Q header exists, so the switch puts the frame into Priority 0 Best Effort by default. That default strips PFC and ECN protection, even though the IP header still carries DSCP 26 or DSCP 46. The packet is marked correctly and still lands in the wrong lane.

At an untrusted rewrite boundary (`untrusted_rewrite_zero`), the port faces tenant VMs or external networks, and it does not trust host markings. It either rewrites DSCP to zero or classifies traffic with an explicit access control list (ACL). An ACL is a set of match rules that decides what a port accepts. Overlays need the same care. When traffic crosses VXLAN, GRE or IPsec, the encapsulating VTEP or DPU must copy the inner DSCP and ECN bits to the outer IP header. A VTEP is the tunnel endpoint at the edge of an overlay. Use `uniform` or `tos inherit` mode so that transit spine switches can classify and ECN-mark packets properly. Without that copy, the spines read only the outer header, so the application's markings are invisible to them.

A helpful habit is to write down the trust mode of every ingress port on a path before a job starts. Then a drifted port shows up as a difference in a list, not as a mystery in a training log. Notice that nothing about the host changed. The application still sends the same marking, and the cable still carries the same bits. Only the trust mode on one ingress port decided the outcome, which is why this problem survives a careful review of the host.

In multi-tenant or bare-metal cloud environments, NVIDIA BlueField DPUs in Embedded CPU Function Ownership (ECPF) mode put a second boundary in front of the host. In that mode, the embedded Arm subsystem and the hardware switch sit directly in front of the host PCIe function. A DPU is a data processing unit, which is a network card with its own processor. The platform administrator can enforce DSCP marking and ACL normalization inside the DPU embedded switch. That happens before frames reach the leaf switch port, and it stops an untrusted host OS from spoofing DSCP 26 or DSCP 48. The cost is a three-layer boundary across the host interface, the DPU Arm policy service and the external leaf switch port. A boundary with three layers can fail at any layer, so verify it after every boot.

Check the trust mode on every hop, not only on the port the host connects to. The host port can look perfect while a port three hops away quietly changes the outcome. Keep the trust-mode check in the same routine as the counter check. The two checks are cheap, and together they cover both the marking and the queue that the marking selected.

---

### 3. IEEE 802.1Qaz Enhanced Transmission Selection, strict priority and CBWFQ scheduling math

#### 3.1 How IEEE 802.1Qaz ETS combines strict priority (TSA 0) and DWRR (TSA 2)

Once a packet lands in its egress traffic class queue, the port scheduler decides which non-empty queue transmits next. Think of the scheduler as the person who calls the next car at a busy junction. If every queue has equal priority, 9,000-byte data frames delay urgent CNP feedback frames behind them. If the data queues use unpoliced strict priority instead, they starve routing and management traffic during collective bursts. The scheduler has to balance both risks.

IEEE 802.1Qaz Enhanced Transmission Selection defines a two-tier hierarchical scheduler across up to eight traffic classes. Two tiers means that strict queues are served first, and the weighted queues share what is left. Each traffic class gets a Transmission Selection Algorithm identifier, or TSA, which names the scheduling rule that class follows.

```text
IEEE 802.1Qaz Transmission Selection Algorithm (TSA) identifiers:
  - TSA 0 (strict priority / strict / LLQ):      Serviced ahead of all DWRR queues whenever a packet is present; used for CNPs on TC6
  - TSA 1 (credit-based shaper / cbs):           Used in audio and video bridging (AVB / TSN), not standard AI RoCE fabrics
  - TSA 2 (Enhanced Transmission Selection / ets / dwrr / CBWFQ): Shares bandwidth remaining after TSA 0 in proportion to weights w_i (sum = 100%)
  - TSA 255 (vendor-specific):                   Hardware-specific scheduling extensions
```

#### 3.2 Work-conserving CBWFQ and DWRR math: minimum guarantees under contention, not hard reservations

Engineers new to ETS often misread a configured weight. A weight of 30 percent for storage on TC4, or 50 percent for RoCE on TC3, is not a hard partition, and it is not a hard rate ceiling. People worry that 30 percent of the link sits idle when storage is quiet. Others worry that storage can never exceed 30 percent while compute is idle. Both worries come from reading a weight as a wall. A weight is a share that applies only when the link is contended.

The same reading applies in an incident. When a storage job slows down, the question is not whether its weight is high enough on paper. The question is whether the other classes were busy at the same moment. A share that looks small can still deliver the full link when the rest of the fabric is quiet.

A helpful picture is a shared kitchen with a rota. Each cook has a guaranteed turn at the stove when everyone is cooking. A cook who has nothing to make does not hold the stove empty for anyone else.

In practice, ETS under DWRR, or class-based weighted fair queueing, is work-conserving. Under full contention, where every class is backlogged, the scheduler first subtracts the bandwidth that the strict-priority TSA 0 classes consume, written R_strict. It then divides what remains across the active DWRR classes, in proportion to their weights w_i. Backlogged means the queue has packets waiting. When some classes sit idle or use less than their share, the unused bandwidth moves to the remaining backlogged DWRR classes, in exact proportion to their weights. You can check that with the formula and the worked example that follow.

```text
Work-conserving ETS bandwidth formula and 1,024 Kbps WAN CBWFQ example:
  - ETS allocation formula: B_i = (R_link - R_strict) * (w_i / sum(w_j for j in active))
  - Guaranteed shares on 1,024 Kbps WAN link: AF41 = 256 Kbps, AF31 = 128 Kbps, AF21 = 128 Kbps, Unclassified/Default = 512 Kbps
  - Lowest-terms ratio: 256 : 128 : 128 : 512 reduces to 2 : 1 : 1 : 4 across 8 clock cycles
  - All 4 classes backlogged: cycles 1 to 2 send AF41 (2 pkts), cycle 3 sends AF31 (1 pkt), cycle 4 sends AF21 (1 pkt), cycles 5 to 8 send Default (4 pkts)
  - Work-conserving redistribution (1 AF41 pkt, 0 AF21 pkts, 3 Default pkts):
    * Cycle 1 sends the single AF41 pkt; cycle 2 immediately serves AF31 (AF31 gets cycles 2 and 3)
    * Cycle 4 skips the empty AF21 and serves Default (cycles 4 to 6); when Default runs out after 3 pkts, cycle 8 serves AF31 again
```

Now apply the same work-conserving ETS formula to a 400.0 Gbps AI Ethernet link running the five-class model. The ETS simulation in the reference script produces the numbers in the table below. Each row is one contention scenario, and the columns show how the link is shared in that case.

| Contention scenario on a 400.0 Gbps link | Offered load per TC (Gbps) | TC6 (`strict`, CNP) allocated | TC0 (10 percent `dwrr`, best effort) | TC2 (10 percent `dwrr`, control) | TC3 (50 percent `dwrr`, RoCEv2) | TC4 (30 percent `dwrr`, storage) | Operational lesson |
|---|---|---|---|---|---|---|---|
| 1. All 5 classes contending | `TC6=10, TC0=100, TC2=50, TC3=400, TC4=200` | 10.0 Gbps | 39.0 Gbps (10 percent of 390G) | 39.0 Gbps (10 percent of 390G) | 195.0 Gbps (50 percent of 390G) | 117.0 Gbps (30 percent of 390G) | TC6 takes 10G first. The remaining 390G splits 10:10:50:30. No class is starved. |
| 2. Only RoCE (TC3) and storage (TC4) active | `TC3=400, TC4=400 (TC0=TC2=TC6=0)` | 0.0 Gbps | 0.0 Gbps | 0.0 Gbps | 250.0 Gbps (50/(50+30) x 400) | 150.0 Gbps (30/(50+30) x 400) | The unused 20 percent (TC0 and TC2) is shared in a 50:30 = 5:3 ratio (250G vs 150G) |
| 3. Only storage (TC4, 30 percent) active | `TC4=400 (TC0=TC2=TC3=TC6=0)` | 0.0 Gbps | 0.0 Gbps | 0.0 Gbps | 0.0 Gbps | 400.0 Gbps (100 percent of link) | A 30 percent ETS share is a minimum under contention, not a ceiling when the link is idle |
| 4. Misconfigured strict RoCE | `TC1 (Prio 3 RoCE) = 400 (strict), TC0 (mgmt) = 10 (dwrr weight 5)` | N/A (`TC1 strict` takes 400.0 Gbps) | 0.0 Gbps (STARVED) | N/A | 400.0 Gbps (`TC1 strict`) | N/A | Setting RoCE (`TC1`) to `strict` without a cap completely starves the `dwrr` management class (`TC0`). A `dwrr` 95:5 split guarantees `TC0` 20.0 Gbps (`TC1 = 380.0 Gbps`). |

Read the first row as a worked example, and check each number by hand as you go. Under full contention, 10 Gbps goes to TC6 first, because strict priority is served first. That leaves 390 Gbps, which splits 10:10:50:30. TC0 and TC2 each get 39.0 Gbps, TC3 gets 195.0 Gbps, and TC4 gets 117.0 Gbps. Row 3 shows the other side of the rule. A 30 percent share becomes the full 400.0 Gbps when no other class is active. The weight is a floor under contention, and the link belongs to whoever is using it when nobody else wants it.

Notice how little the first row depends on any single device. The numbers come from the rules alone, which is what makes the table useful as a check. If a real port shows a different split under the same load, the difference points to configuration or to a device that is not following the rules.

#### 3.3 Strict priority (LLQ) policing math and serialization jitter (9,000 B vs 64 B)

Why must a strict-priority queue always have a rate cap or a bounded offered load? If it can consume 100 percent of the link, every DWRR queue starves. A policer is a rate limiter that drops traffic above a set rate. A cap protects the rest of the link, but traffic above that cap drops during congestion, and the drops hit the whole strict-priority class. A cap is therefore a trade. You accept some loss in the strict class to keep the other classes alive.

```text
LLQ strict-priority policing and serialization jitter derivations:
  1. LLQ policing on a 1,024 Kbps WAN link (512 Kbps LLQ cap, 512 Kbps remaining):
     - Up to 8 VoIP calls at 64 Kbps (8 * 64 = 512 Kbps) fit inside the cap with 0 drops
     - 9 calls under congestion (9 * 64 = 576 Kbps): policer drops 576 - 512 = 64 Kbps across all 9 calls (class-wide drop)
     - 12 calls under congestion (12 * 64 = 768 Kbps): policer drops 768 - 512 = 256 Kbps (4 * 64 Kbps)
     - Codec change to 16 Kbps: 32 calls (32 * 16 = 512 Kbps) fit with 0 Kbps dropped
     - Uncongested exception: 10 calls at 64 Kbps (640 Kbps) when all other traffic is 384 Kbps or less (1,024 - 640 = 384 Kbps, e.g. 300 Kbps) pass with 0 drops
  2. Frame serialization delay and jitter (T_ser = bits / R_link):
     - At 100 Mbps: 64 B = 512 / 10^8 = 0.00512 ms (0.05 ms with framing in the reference); 1,500 B = 0.12 ms; 9,000 B = 0.72 ms (0.72 / 0.05 = 14.4, so more than 14x longer)
     - Mixed 7 elephant and 4 mouse frames at 100 Mbps: mouse spacing jitters between 0.05 ms and 0.288 ms; elephant spacing between 0.05 ms and 0.15 ms
     - At 400 Gbps: 9,000 B (72,000 bits) = 180.0 ns; 64 B (512 bits) = 1.28 ns (180.0 / 1.28 = 140.625x ratio)
```

The block above shows the policing arithmetic on a 1,024 Kbps WAN link with a 512 Kbps cap. Use it as a model for why a cap behaves like a fixed-size lane. Eight calls at 64 Kbps use exactly 512 Kbps, so they fit with no drops. A ninth call pushes the offer to 576 Kbps, and the policer drops 64 Kbps across all nine calls. The drop lands on the whole class, not on a single call, so every caller feels a little of the loss.

That is also why codec choice is a network decision. A smaller codec packs more calls into the same reserved lane, so the same cap can carry more calls after the change.

Serialization delay is the time a frame takes to leave the wire. It depends on the frame size and the link speed, and it is the reason a jumbo frame can hold up a small one. At 100 Mbps, a 9,000-byte frame takes 0.72 ms, and a 64-byte frame takes 0.00512 ms. At 400 Gbps, the jumbo frame takes 180.0 ns, and the small frame takes 1.28 ns.

Giving 64-byte CNPs on TC6 their own strict-priority queue avoids head-of-line delay behind jumbo packets. Head-of-line delay means a small packet waits behind a big one that happens to be ahead of it in the same queue. On a 400 Gbps link, a newly arriving CNP waits at most one in-flight 180.0 ns jumbo frame. It does not wait behind megabytes of queued 9,000-byte RoCE data payloads. That gap is the entire benefit of the separate queue.

Before you enable strict scheduling, set its rate cap. An uncapped queue can starve everything else, and management traffic is usually the first casualty. It is the quietest lane, and the least likely to be watched during an incident. A rate cap on the strict queue is not an optional tuning step. It is what turns strict scheduling from a risk into a bounded tool. Treat a missing cap as a defect in the configuration, the same way you would treat a missing failure policy.

---

### 4. IEEE 802.1Qaz DCBX TLV negotiation and switch buffer pool carving

#### 4.1 DCBX over LLDP (EtherType 0x88CC, OUI 00:80:C2, subtypes 9 to 12) and the Willing bit

Picture a switch port that is configured well, with PFC on Priority 3 and the right ETS weights. Those settings do nothing if the attached ConnectX adapter sends RoCEv2 on Priority 0 or enables PFC on Priority 4. The two ends of a link must agree. After a reboot, if the host and switch QoS settings diverge, jobs suffer silent drops or pause mismatches, and nothing on the switch looks wrong.

The lesson is that a QoS contract lives on both ends of every link. Checking one side and assuming the other is fine is how silent drops get past review.

Data Center Bridging Exchange, or DCBX, under IEEE 802.1Qaz is a link-local discovery and capability exchange. Each side tells its neighbor what it supports and what it is configured to do. It rides inside Link Layer Discovery Protocol (LLDP) frames with EtherType `0x88CC`, sent to the destination multicast MAC `01:80:C2:00:00:0E`. A TLV is a type, length and value field inside the frame. DCBX uses organizationally specific TLVs under the IEEE 802.1 OUI `00:80:C2`. The OUI is the vendor prefix that identifies the organization that defined the field.

Each TLV carries a different part of the QoS contract. The table below shows what each one advertises, and whether the two ends of the link must match. Keep the symmetric rows in mind, because a mismatch there breaks the link's behavior even when each side looks correct on its own.

| DCBX TLV name | IEEE 802.1 OUI | Subtype | Symmetric or asymmetric | Key fields carried on the wire | Purpose on a GPU host to leaf switch link |
|---|---|---|---|---|---|
| ETS Configuration TLV | `00:80:C2` | 9 (`0x09`) | Asymmetric (uses ETS Recommendation TLV 10) | Willing (1 bit), CBS (1 bit), Max TCs (3 bits), Priority Assignment Table (8 x 4 bits: Prio 0 to 7 to TC), TC Bandwidth Table (8 x 8 bits: percent weights), TSA Assignment Table (8 x 8 bits: `0` = strict, `2` = ETS) | Advertises the operational priority-to-TC map, the ETS percentage weights, and the `strict` or `dwrr` TSA assignments |
| ETS Recommendation TLV | `00:80:C2` | 10 (`0x0A`) | Asymmetric recommendation from switch to host | Priority Assignment Table (8 x 4 bits), TC Bandwidth Table (8 x 8 bits), TSA Assignment Table (8 x 8 bits) | Recommends the egress ETS scheduling profile that a Willing=1 peer should adopt |
| PFC Configuration TLV | `00:80:C2` | 11 (`0x0B`) | Symmetric (both ends of the link must use the identical PFC bitmask) | Willing (1 bit), MBC (1 bit, MACsec Bypass Capability), PFC Cap (4 bits: maximum simultaneous lossless classes), PFC Enable bitmask (8 bits, for example `00001000` = `0x08` for Priority 3) | Ensures both the NIC and the leaf switch port enable PFC pause (XOFF and XON) on the exact same priority (Priority 3) |
| Application Priority TLV | `00:80:C2` | 12 (`0x0C`) | Symmetric application-to-priority binding | List of 3-octet entries: Priority (3 bits), Selector (3 bits: 1 = EtherType, 2 = TCP or UDP port, 3 = UDP or DCCP), Protocol ID (16 bits, `4791` for RoCEv2) | Tells the endpoint to tag RoCEv2 (UDP port 4791) packets with Priority 3 |

The PFC TLV is symmetric, so both ends of the link must use the identical bitmask. If one side enables PFC on a priority and the other does not, that lane is lossless on one end only. The Application Priority TLV binds RoCEv2 to Priority 3 in the same way, so the host knows which lane its RDMA traffic belongs in.

The Willing bit decides which side yields during DCBX negotiation. A side that sets Willing to 1 accepts the other side's settings. A side that sets it to 0 keeps its own. The DCBX negotiation logic in the reference script applies that rule, and the diagram shows the four possible outcomes.

```mermaid
flowchart TB
    LLDP["LLDP frame (0x88CC, MAC 01:80:C2:00:00:0E)<br/>IEEE 802.1 OUI 00:80:C2 subtypes 9, 10, 11, 12"] --> W{"Inspect host and switch<br/>Willing bits (0 or 1)"}
    W -->|"Host Willing=1<br/>Switch Willing=0"| P1["SWITCH_PEER mode:<br/>Host adopts switch PFC and ETS"]
    W -->|"Host Willing=0<br/>Switch Willing=0"| P2["BOTH_LOCAL_STATIC mode:<br/>Automation pushes both; audit match"]
    W -->|"Host Willing=0<br/>Switch Willing=1"| P3["HOST_LOCAL mode:<br/>Switch adopts host (rare, unsafe)"]
    W -->|"Host Willing=1<br/>Switch Willing=1"| P4["CONFLICT_BOTH_WILLING:<br/>Tie-breaker ambiguity; flag error"]
    P2 --> CHK{"Do PFC, ETS, App 4791,<br/>and trust match?"}
    CHK -->|"Yes"| OK["Healthy link contract"]
    CHK -->|"No"| ERR["Drift detected:<br/>PFC / ETS / trust mismatch"]
```

Four combinations of the two Willing bits lead to four different outcomes. Read them as a short decision table. Two of them are production patterns, and the other two should never reach production. The table below names each outcome and says what to do about it.

A short example makes the rule concrete. Suppose a new leaf switch arrives with its Willing bit set to 0, and its host adapters are also set to 0. Automation then pushes one versioned profile to both ends, and the LLDP check confirms that the two sides match. Nothing has to negotiate, and nothing can flip on the next reboot.

When you explain these outcomes to a teammate, lead with the rule that exactly one side should lead, and then list the two exceptions that break it. That order makes the reason for each production pattern easy to remember. Think of the Willing bits as two people deciding who makes the rules for a shared room. If one person is willing to follow, the other leads, and that works. If both insist on leading, they argue on every reboot. If both wait for the other to start, nobody sets the rules at all. The production patterns are the ones where exactly one side leads, or where both sides follow a written plan.

| Host Willing | Switch Willing | Operational state source | Production behavior and AI fabric recommendation |
|---|---|---|---|
| 1 (True) | 0 (False) | `SWITCH_PEER` | Classic plug-and-play DCBX. The leaf switch is authoritative (Willing=0), and the host NIC (`lldpad` or firmware DCBX agent, Willing=1) adopts the switch PFC bitmask (Priority 3), ETS weights, and the UDP 4791 to Priority 3 Application Priority TLV. |
| 0 (False) | 0 (False) | `BOTH_LOCAL_STATIC` | Explicit automation mode (common in large AI clusters). Neither side accepts dynamic LLDP overrides. Automation pushes identical profiles from a single versioned source of truth to both `mlnx_qos` on the host and the switch NOS, while LLDP TLVs audit that zero mismatches exist. |
| 0 (False) | 1 (True) | `HOST_LOCAL` | The switch accepts whatever the host advertises. Avoid in production. A misconfigured or compromised host can alter switch port PFC and ETS behavior. |
| 1 (True) | 1 (True) | `CONFLICT_BOTH_WILLING` | Both sides claim willingness to be overridden. Tie-breakers vary across implementations and cause unpredictable flips on reboot. Flag as a configuration error. |

#### 4.2 Switch buffer pool carving across lossless (TC3) and lossy (TC0, TC2, TC4, TC6) classes

Why do NVIDIA Spectrum switches use a fully shared buffer architecture instead of fixed per-port slices? And why must operators still limit PFC to one, or at most two, priorities? The answer depends on how a burst behaves inside a buffer. Keep both questions in view while you read the carving math.

Take a switch with a sliced buffer first. Each port can use only its own small slice of memory, like a row of lockers that cannot be shared. If an 800 Gbps incast microburst hits Port 1, that port overflows or triggers PFC. That happens even while 95 percent of total switch memory sits empty on idle ports. A shared-buffer ASIC pools memory dynamically, so a congested port can borrow burst space from the idle ones.

Pooling does not remove the lossless reservation. Every lossless PFC-enabled priority on every port still needs a dedicated minimum reservation and flight-time headroom. Lossy queues cannot borrow that reservation, even when the pool has room. Once XOFF fires, the switch must guarantee space for the bytes already in flight on the cable. Those are the bytes that keep arriving during the pause. That is 49,064 B for a 2 m DAC cable, or 298,064 B for a 500 m optical fiber, at 400 Gbps with MTU 9,000.

The practical consequence is simple. Pooling makes the buffer more efficient for bursts, but it does not make lossless traffic cheaper. Every lossless class still pays its reservation, so the number of lossless classes is the main cost you control.

Take the 262,144-byte port receive buffer from `mlnx_qos -i swp12` as your worked example. Each lossless priority reserves 65,536 bytes of it. Inside that reservation, XON sits at 32,768 B (50 percent), XOFF at 49,152 B (75 percent), and headroom at 16,384 B (25 percent). The XOFF and headroom figures split the reservation between them, and the XON level sits halfway down.

The table shows what happens as you enable PFC on more classes. Each row adds one more lossless reservation to the same port. The buffer-carving check in the reference script produces these verdicts.

| Number of lossless (PFC) priorities enabled | Lossless priorities | Reserved per lossless priority (XON / XOFF / headroom) | Total port buffer locked in lossless reservations | Remaining shared buffer for lossy TC0, TC2, TC4, TC6 | Lossless percent vs lossy percent | Operational verdict |
|---|---|---|---|---|---|---|
| 1 lossless class (recommended) | Priority 3 (RoCEv2 compute) | 65,536 B (32,768 / 49,152 / 16,384 B) | 65,536 B (64 KiB) | 196,608 B (192 KiB) | 25.0 percent vs 75.0 percent | `HEALTHY_BUFFER_CARVING`. RoCEv2 has full lossless headroom. 75 percent of the buffer remains for storage (TC4), control (TC2), CNP (TC6) and best effort (TC0). |
| 2 lossless classes (maximum practical) | Priority 3 (RoCE) and Priority 4 (NVMe-o-RDMA) | 65,536 B each | 131,072 B (128 KiB) | 131,072 B (128 KiB) | 50.0 percent vs 50.0 percent | `HEALTHY_BUFFER_CARVING` (tight). Acceptable only when NVMe-o-RDMA shares the fabric and needs lossless transport alongside RoCE compute. |
| 4 lossless classes (anti-pattern) | Priorities 1, 2, 3 and 4 | 65,536 B each | 262,144 B (256 KiB) | 0 B (0 KiB) | 100.0 percent vs 0.0 percent | `BUFFER_EXHAUSTED_TOO_MANY_LOSSLESS_CLASSES`. 100 percent of the port buffer is locked in lossless reservations. Lossy TCP, BGP, Kubernetes and CNP queues have 0 B and drop immediately. |

Suppose you enable PFC on four priorities. The reservations then use the whole buffer, and nothing is left for the lossy queues. The lossy queues carry the TCP, control and CNP traffic, so they cannot simply go without. With one lossless class, by contrast, 75 percent of the port stays available for everything else. Enable PFC on the RoCE class first. Add a second lossless class only when NVMe-o-RDMA really shares the fabric.

#### 4.3 Comparing Ethernet DCB (PFC, ETS and DCQCN) with InfiniBand virtual lanes and storage fabrics

Architects often compare AI compute and storage fabrics by asking how each one handles QoS and lossless transport. That comparison guards against a common habit. Teams that skip the question tend to over-enable PFC on Ethernet switches. They assume that every storage protocol needs a lossless queue, and that assumption is what fills the buffer.

Native InfiniBand has up to 16 virtual lanes (VLs), and link-level credit-based flow control runs in the Link Layer Header. Credit-based flow control means the receiver hands out buffer credits in advance. A sender switch or adapter never transmits on a virtual lane unless the downstream port has returned buffer credits, so it never sends more than the receiver can hold. InfiniBand is therefore lossless without reactive XOFF pause frames. The control is proactive rather than reactive, which is the key difference from Ethernet PFC.

Over Ethernet and IP, NVMe-o-TCP on TCP port 8009 and parallel NFS run cleanly on the lossy TC4 queue without PFC. TCP handles their occasional loss itself. RoCEv2 AI training on UDP port 4791 and NVMe-o-RDMA are different. They need a lossless queue with tuned PFC, ECN and DCQCN thresholds, because their transports do not recover from loss as gracefully.

The practical result is a sorting question for each workload. Ask whether the transport recovers from loss on its own. If it does, keep it on the lossy lane. If it does not, give it a lossless lane and pay the buffer cost deliberately.

```text
Storage and interconnect latency, queueing and lossless comparison:
  - Local PCIe Gen5 x16 bus:    32 GT/s x16 delivers about 63 GB/s one-way (about 100 ns local NVMe SSD access latency) to drive 400 Gbps NICs at line rate
  - Native InfiniBand fabric:   about 300 ns switch latency | up to 16 virtual lanes (VLs; 8 to 12 workload queues) | 1 credit = 64 B in LLH (CBFC) | 16-bit LID = 48,000 nodes
  - AI Ethernet DCB fabric:     about 800 ns switch latency (700 to 900 ns port to port) | 8 priorities / TCs | reactive PFC (802.1Qbb) + ETS (802.1Qaz) + DCQCN (ECN)
  - Storage protocol matrix:
    * Parallel NFS (pNFS):      runs over TCP/IP on the lossy queue (TC4, Priority 4); no PFC required
    * NVMe-o-TCP (TCP 8009):    uses IC Req PDU, CapsuleCmd (opcode 0x01), CapsuleResp, H2CData (0x03), C2HData (0x04) with 0x01 write and 0x02 read; lossy queue (TC4)
    * NVMe-o-RDMA and RoCEv2 AI: uses UDP 4791; requires a lossless queue (PFC + ECN/DCQCN) with workload-specific threshold profiles
```

Read the block above for two things. One is the latency gap between Ethernet and InfiniBand. The other is the lossless requirement that each storage protocol carries. Confirm which storage protocol you run before you enable PFC for it. NVMe-o-TCP and parallel NFS do not need a lossless queue, so enabling PFC for them only spends buffer and adds pause risk.

---

### 5. End-to-end consistency, configuration drift detection and the 6-layer production validation plan

#### 5.1 Hop-by-hop drift analysis: how a single `trust pcp` port breaks RoCE silently

Picture a multi-hour training run that slows to a crawl, with no alarm on any dashboard. One port on a multi-hop path has drifted away from the approved QoS mapping, and that single change is enough to cause the incident. Ping and basic TCP checks keep passing. No link-down or routing alarm fires, while collective throughput collapses. Drift is the slow, unplanned change that makes this kind of incident so hard to see.

Consider the three-step diagnostic trace from a production case study. Each step checks one hop, so you can see exactly where the packet changes. First, check what the source GPU host puts on the wire at `ens1f0`, for traffic from `10.20.4.15` to `10.20.8.5`. Look at the marking, not at the throughput, because the marking is what the switches act on.

```text
# (untested here)
$ tcpdump -i eth0 -c1 -v host 10.20.8.5 and udp port 4791
IP (tos 0xb8, ttl 64, ...) 10.20.4.15.51422 > 10.20.8.5.4791: UDP, length 1200
```

Here `tos 0xb8` decodes to DSCP 46, Expedited Forwarding. The source adapter marks packets as intended. Second, check what the source leaf switch `swp4` believes about that marking, because the switch is where the marking turns into a queue choice.

```text
# (untested here)
$ mlnx_qos -i swp4
Priority trust state: dscp
DSCP to priority mapping:
        dscp    0-7  8-15  ...  40-47  48-55  56-63
        prio     0     0   ...    3      0      0
```

Port `swp4` runs in `Priority trust state: dscp`. It maps bucket `40-47` to Priority 3, the lossless RoCE class, so far this hop is correct. Third, inspect the far-side destination leaf `swp19`, where the drift happens.

```text
# (untested here)
$ mlnx_qos -i swp19
Priority trust state: pcp        <- DRIFT: ignores IP DSCP entirely
PCP to priority mapping:
        pcp      0   1   2   3   4   5   6   7
        prio     0   0   0   0   0   0   0   0    <- untagged L3 frames default to priority 0
```

Port `swp19` runs `Priority trust state: pcp`, and the routed IP packet has no 802.1Q VLAN tag. So `swp19` puts every arriving RoCEv2 frame into Priority 0 Best Effort. Nothing in the packet header has changed, and the link state looks normal too. The only sign of the problem is in the per-priority drop and pause counters on `swp19`, which is why the check has to look there.

```text
# (untested here)
$ ethtool -S swp19 | egrep "rx_prio0_discard|rx_pfc_prio3"
     rx_prio0_discard:        18420     <- 18,420 RoCE packets dropped in lossy priority 0
     rx_pfc_prio3:            0         <- lossless priority 3 never even sees the traffic
```

```mermaid
flowchart TB
    SoT["Versioned source of truth<br/>(YAML/JSON QoS schema)"] --> H["Host / ConnectX profile<br/>(mlnx_qos, dcb, mlxconfig)"]
    SoT --> L["Leaf switch policy<br/>(ingress trust, ETS, PFC)"]
    SoT --> S["Spine switch policy<br/>(DSCP trust, ECN, PFC)"]
    SoT --> V["Automated compliance tests<br/>(6-layer validation plan)"]
    V --> E["Expected class, queue,<br/>and counter deltas"]
    DRIFT["Manual per-port exception<br/>(e.g. swp19 trust: pcp)"] -.->|"Mismatch detected:<br/>rx_prio0_discard = 18,420"| E
```

The table maps each hop to the state it should have. Read down the rows in order, and the last row shows where the drift lands.

| Hop or role in source-of-truth schema | Ingress trust state | Expected DSCP to priority | Expected egress TC and TSA | Expected PFC and ECN state | Primary verification counter |
|---|---|---|---|---|---|
| GPU host NIC (`ens1f0` / `mlx5_0`) | `dscp` | DSCP 26 or 46 to Prio 3; DSCP 48 to Prio 6 | TC3 (`dwrr` 50 percent), TC6 (`strict`) | PFC on (Prio 3), DCQCN on | `tx_prio3_packets`, `np_cnp_sent`, `rp_cnp_handled` |
| Source leaf (`leafA_swp4`) | `dscp` | `24-31` or `40-47` to Prio 3 | TC3 (`dwrr` 50 percent), TC0 (`dwrr` 10 percent) | PFC on (Prio 3), ECN on | `rx_prio3_packets`, `tx_pfc_prio3`, `rx_ecn_marked_prio3` |
| Transit spine (`spine1_swp1`) | `dscp` | `24-31` or `40-47` to Prio 3 | TC3 (`dwrr` 50 percent), TC6 (`strict`) | ECN on (PFC per design) | `rx_ecn_marked_prio3`, `tx_prio3_packets` |
| Destination leaf (`leafB_swp19`) | `dscp` (drifted: `pcp`) | Expected Prio 3 (drifted: Prio 0) | Expected TC3 (drifted: TC0) | Expected PFC on (drifted: lossy) | `rx_prio0_discard` (18,420 drops) vs `rx_pfc_prio3` (0) |

Compare the expected and drifted values in the last row. The 18,420 discards on priority 0 sit next to zero pauses on priority 3. That pattern is the signature of this drift, and you can check for it on any port with a quick counter read. Make this check part of the routine. A port that drops lossless traffic into priority 0 shows the same pattern every time, so a short read of two counters can catch it before a training job does.

#### 5.2 The 6-layer production QoS validation plan

A QoS policy that compiles in a switch template but has never been tested under simultaneous multi-class contention is not yet a production policy. Compiling a config only proves that the syntax is valid. It does not show that the queues behave as intended under load. Validate every AI fabric release across six layers before you admit training jobs.

The first layer checks classification. You inject marked test traffic for RoCE, storage, CNP and best-effort classes. Then you confirm that per-priority counters rise on the intended queue at every hop. The second layer checks isolation. You drive bounded contention on Priority 3, and you prove that management traffic on Priority 0 or Priority 2 sees zero pause frames and flat SSH or BGP latency. Isolation is the proof that the lossless lane does not spill onto the lanes that keep the cluster running.

The third layer checks ETS service. Run concurrent RoCE, storage and best-effort generators through one shared bottleneck uplink. A generator is a traffic source that you run on purpose, so the test load is known. Confirm that each class gets its DWRR minimum share, and that strict priority does not starve anything. The fourth layer checks feedback. Confirm that ECN marks on TC3 generate CNPs on TC6, and that sender adapters throttle cleanly.

The fifth layer checks failure and reroute. Simulate a planned uplink drain, and confirm that the alternate paths keep the same trust, ETS, ECN and PFC profiles. A drain takes a link out of service on purpose, without dropping traffic. The sixth layer correlates switch queue counters with `nccl-tests` or `ib_write_bw`, the benchmark tools that measure what the job actually sees. It also audits host PCIe link width, NUMA locality and cluster manager interface priorities. NUMA locality means the GPU and the NIC sit in the same memory region of the host CPU.

The sixth layer is easiest to understand through the production case study. The block below records a baseline, a 60-second contention run, a PCIe downgrade, a BlueField boot failure and the Base Command Manager precedence rules. Each item is a reference value you can compare against your own counters, not a target to copy. Note the time, the node and the workload that produced each reading, so that a later comparison compares like with like.

```text
Layer 6 host topology, PCIe and cluster manager audit metrics:
  - Baseline and 60 s contention (ens1f0, 10.20.4.15 -> 10.20.8.5 via 10.20.0.1, MTU 9000, 400000Mb/s):
    * Topology: nvidia-smi topo -m -> GPU0-NIC0 PIX, GPU1-NIC1 PIX, GPU0-GPU1 NV18
    * Baseline counters (2026-08-07T14:32:15Z): rx_packets = 1,024,567 | rx_bytes = 892,481,382,400 | tx_bytes = 481,029,120,384 | fec_corrected_blocks = 412 | fec_uncorrected_blocks = 0
    * 60 s contention (2026-08-07T14:35:22Z to 14:36:30Z): rx_prio3_packets 102,314 -> 51,234,892 (delta 51,132,578) | tx_prio3_packets 89,621 -> 48,901,234 (delta 48,811,613) | rx_ecn_marked_prio3 = 47,829 | rx_pfc_prio3 = 412 | tx_pfc_prio3 = 14 | Sender A (89.2 Gbps) + Sender B (87.1 Gbps) = 176.3 Gbps
  - PCIe downgrade trap (lspci -s 41:00.0 -vv):
    * LnkCap: speed 32GT/s, width x16 (PCIe Gen5 x16, about 63 GB/s) vs LnkSta: speed 16GT/s (downgraded), width x8 (PCIe Gen4 x8 = 16 GB/s, less than the 25 GB/s required for 200 GbE)
  - BlueField DPU boot race:
    * Switch port swp14 is up at 100G for RoCE compute, but openvswitch-policy-load.service exited with status=1/FAILURE at 09:14:02 UTC, leaving host enp1s0f0np0 DOWN/DORMANT
  - NVIDIA Base Command Manager 11 (cmsh) interface priority and mlxconfig precedence:
    * onnetworkpriority ladder (0 to 4294967295): Bridge = 80, Bond = 70, Physical = 60, VLAN = 50, Alias = 40, Tunnel = 30, Netmap = 20, BMC = 10
    * Persistent MLX_ extra_values precedence: category.extra_values < node.extra_values < interface.extra_values
```

Use these values as the reference for your own counter deltas. A delta is the change between two readings taken at known times. Treat a failed layer as a blocker, and fix it before you admit a training job.

---

### Commands and configurations that matter

Each block below is marked `(untested here)`, which means these commands were not run on live hardware while this part was written. Read every command before you run it on a production host or switch. Several of them change live configuration, and a typo there can cause an outage.

#### 1. Host NIC (ConnectX) QoS, `iproute2 dcb`, `lldptool` and `mlxconfig` commands

Start with the host adapter. The first block reads and sets trust, PFC on Priority 3 and the ETS weights on the ConnectX port.

```bash
# (untested here) Inspect and configure DSCP trust, PFC on Priority 3, and ETS weights via mlnx_qos
mlnx_qos -i ens1f0
sudo mlnx_qos -i ens1f0 --trust dscp --pfc 0,0,0,1,0,0,0,0 \
  --tsa dwrr,dwrr,dwrr,dwrr,dwrr,dwrr,strict,dwrr \
  --tcbw 10,0,10,50,30,0,0,0

# (untested here) Set default RoCEv2 ToS/DSCP marking (106 = 0x6a -> DSCP 26 + ECT(0)) via sysfs / cma_roce_tos
cma_roce_tos -d mlx5_0 -t 106
cat /sys/class/infiniband/mlx5_0/tc/1/traffic_class

# (untested here) Standard Linux iproute2 dcb tool: inspect PFC, ETS and application priority TLVs
dcb pfc show dev ens1f0
dcb ets show dev ens1f0
dcb app show dev ens1f0
sudo dcb app add dev ens1f0 dgram-port-prio 4791:3

# (untested here) Inspect IEEE 802.1Qaz DCBX TLVs advertised and received over LLDP (EtherType 0x88CC)
lldptool -t -i ens1f0 -V ETS-CFG
lldptool -t -i ens1f0 -V ETS-REC
lldptool -t -i ens1f0 -V PFC
lldptool -t -i ens1f0 -V APP

# (untested here) Verify PCIe link speed and width (Gen5 32GT/s x16 vs downgraded Gen4 16GT/s x8) and GPU locality
lspci -s 41:00.0 -vv | egrep "LnkCap|LnkSta"
nvidia-smi topo -m
rdma link show
ibv_devinfo -d mlx5_0 -i 1

# (untested here) NVIDIA Base Command Manager (BCM 11) persistent ConnectX policy via cmsh
cmsh -c "device; mlxconfig node001 --adapters"
cmsh -c "category use gpu; set -e MLX_link_type_p1 ETH; commit"
cmsh -c "device; mlxconfig node001 --desired"
```

The second group covers the switch side and the packet captures that prove the markings on the wire. Use the captures to confirm what the first group configured. A configuration that looks right on paper is not proof until the wire agrees.

#### 2. Switch port (Cumulus Linux, Spectrum or SONiC) and packet-capture verification commands

```bash
# (untested here) Verify wire DSCP marking (tos 0xb8 -> DSCP 46; tos 0x6a -> DSCP 26 + ECT(0))
sudo tcpdump -i ens1f0 -c 5 -v host 10.20.8.5 and udp port 4791

# (untested here) Check switch port trust state, DSCP-to-priority map, TSA scheduler, and PFC counters
mlnx_qos -i swp4
mlnx_qos -i swp19
mlnx_qos -i swp4 | grep -A5 "tsa"

# (untested here) Capture timestamped per-priority packet, drop, ECN and PFC deltas (never reset shared counters)
date -u && ethtool -S ens1f0 | egrep "rx_bytes|tx_bytes|fec_corrected|fec_uncorrected|ecn_marked|pfc_prio|prio3_packets|prio0_discard"
ethtool -S swp19 | egrep "rx_prio0_discard|rx_pfc_prio3|rx_ecn_marked_prio3"

# (untested here) SONiC / Cumulus CLI equivalents for queue, PFC, watermark and watchdog inspection
show qos interface swp4
show pfc counters
show queue counters
show pfcwd stats
```

### How it fails (part 6.26)

The table below covers ten failure modes. The first six come from the production cases in this part. The last four are common QoS faults that follow from the same rules. For each one, the table gives the symptom you see first, the root cause with its counter signature, and the fix. Start from the symptom, then check the signature before you change anything.

| # | Failure mode | Production symptom | Root cause and counter signature | Definitive fix and prevention |
|---|---|---|---|---|
| 1 | Silent ingress trust-mode drift (`trust pcp` on a routed port) | `ping` and TCP work normally, PFC is enabled on Priority 3 everywhere, yet `nccl-tests` or RDMA jobs suffer high retries (`RETRY_EXC_ERR`) and low throughput. | The source (`ens1f0`, `tos 0xb8` / DSCP 46) and the first-hop leaf (`swp4`, `trust dscp`) map traffic to Priority 3, but the destination leaf (`swp19`) is set to `Priority trust state: pcp`. Untagged L3 packets have no 802.1Q PCP and fall into Priority 0: `rx_prio0_discard: 18420` while `rx_pfc_prio3: 0`. | Set `mlnx_qos -i swp19 --trust dscp`. Enforce automated source-of-truth compliance checks (`trace_end_to_end_qos_path`) with marked test probes across every hop. |
| 2 | Management and control-plane starvation by strict RoCE scheduling | SSH hangs, Kubernetes node heartbeats fail, or BGP sessions flap whenever a large multi-node training burst runs, even with `rx_pfc_prio0 = 0`. | `mlnx_qos -i swp4` shows `tc: 1` (carrying Priority 3 RoCE) configured as `tsa: strict` (`ratelimit: unlimited`), while `tc: 0` (Priority 0 management) is `tsa: dwrr, weight: 5`. Sustained 400 Gbps RoCE bursts keep `tc: 1` permanently non-empty, which gives `tc: 0` 0.0 Gbps. | Move RoCE (TC3) to `tsa: dwrr` (for example, a 50 or 95 percent ETS weight). Give infrastructure and control (TC2 or TC0) a guaranteed ETS minimum share of 5 to 10 percent. Reserve `strict` (TSA 0) for rate-capped CNP and link control (TC6) only. |
| 3 | Storage misses its expected bandwidth share under compute load | Checkpoint writes (NVMe-o-TCP on port 8009 or a parallel file system) collapse when GPU collectives start, even though ETS looks configured. | Either storage packets are unmarked (DSCP 0) and land in TC0 (10 percent) instead of TC4 (30 percent), or RoCE is scheduled `strict` ahead of `dwrr` storage, or an ETS share of 30 percent was promised on an oversubscribed spine cut without a test under simultaneous load. | Verify storage DSCP 18 (`tos 0x4a`, Priority 4, TC4) end to end. Make sure TC3 and TC4 both run under `dwrr` (TSA 2). Benchmark concurrent RoCE and storage flows under realistic contention. |
| 4 | DCBX Willing bit conflict or static PFC or application TLV mismatch | After a host reboot or an `lldpad` restart, the NIC either disables PFC on Priority 3, or it moves RoCE (UDP 4791) to Priority 0 or 4. | Both host and switch advertise Willing = 1 (`CONFLICT_BOTH_WILLING`), or both use Willing = 0 (`BOTH_LOCAL_STATIC`) with drifted local profiles (`host PFC=(4,)` vs `switch PFC=(3,)`). | Use either `Host Willing=1 / Switch Willing=0` (`SWITCH_PEER`) or `Host Willing=0 / Switch Willing=0` (`BOTH_LOCAL_STATIC`), generated from one versioned schema. Alert on any `lldptool` or `dcb` mismatch. |
| 5 | Buffer pool exhaustion from enabling PFC on too many priorities | TCP storage, Prometheus scrapes and CNP packets suffer heavy tail drops even at moderate link utilization (40 to 60 percent). | Enabling PFC on 4 priorities (`4 x 65,536 B = 262,144 B`) locks 100.0 percent of the port receive buffer in dedicated lossless reservations. That leaves 0 B (0.0 percent) for shared lossy queues (`BUFFER_EXHAUSTED_TOO_MANY_LOSSLESS_CLASSES`). | Restrict PFC to one lossless class (Priority 3 for RoCEv2 compute, 25.0 percent or 65,536 B), which leaves 75.0 percent (196,608 B) in the shared lossy pool. Use at most two classes if NVMe-o-RDMA shares the fabric. |
| 6 | BlueField DPU boot-policy race, or ConnectX PCIe or rail misselection | The switch port (`swp14`) reports UP 100G or 400G with zero errors, yet the host interface (`enp1s0f0np0`) stays DOWN or DORMANT. Or `ib_write_bw` drops from 392 Gbps (2.1 s) to 156 Gbps (8.2 s, with 24 `RETRY_EXC_ERR`). | On a BlueField DPU in ECPF mode, `openvswitch-policy-load.service` on the Arm subsystem failed during boot. Alternatively, on a dual-rail host, selecting `-d mlx5_1` (`ens1f1`, wrong NUMA or GID) or seating a NIC in a downgraded PCIe Gen4 x8 slot (16 GB/s, less than the 25 GB/s that 200 GbE needs) bottlenecks the host path. | Audit all three DPU layers (switch uplink, Arm policy service, host representor) before admitting jobs. Run preflight checks for `lspci` (`LnkCap` matches `LnkSta`), `nvidia-smi topo -m` (`PIX`) and `rdma link show`. |
| 7 | Untrusted ingress rewrites DSCP to zero | Ping and TCP still work. RoCE jobs run with high retries, and the RoCE class shows little traffic on the transit hops. | The edge port faces an untrusted network, and it rewrites DSCP 26 to 0. Every downstream hop then places the traffic in Priority 0, so `rx_prio3_packets` stays near zero while `rx_prio0_packets` grows. | Apply the untrusted-rewrite policy only on ports that face tenants or external networks. Keep trusted DSCP on the fabric-facing ports, and confirm the marking on each hop with a short capture. |
| 8 | Overlay tunnel hides the inner DSCP | RoCE traffic over VXLAN, GRE or IPsec runs in the lossy class on the spines, even though the leaf ports are configured correctly. | The encapsulating VTEP or DPU sets the outer IP header to a default value. The spines read only the outer header, so the inner marking is invisible to them. | Set the tunnel to `uniform` or `tos inherit` mode, so that the inner DSCP and ECN bits are copied to the outer header. Check the outer header on a spine capture. |
| 9 | ETS weight read as a ceiling | A storage job stays far below the link rate even when the rest of the fabric is idle, and the team blames the fabric. | The 30 percent weight is applied as a hard cap, so the team expects the class to stop at 30 percent. ETS under DWRR is work-conserving, so a class with a weight can use the full link when the others are idle. | Read the weights as minimum shares under contention. Test the class alone and then under contention, and compare the two results before you change a weight. |
| 10 | Storage moved into a lossless class | Training steps freeze whenever a checkpoint write runs. PFC counters on the storage priority climb with the checkpoint, and GPU collectives pause with it. | Storage was placed on a lossless priority (for example Priority 4) with PFC on. Storage congestion then generates pause frames that spread across the fabric and stall the GPU collectives. | Keep NVMe-o-TCP and parallel NFS on the lossy TC4 class with TCP ECN. Add a second lossless class only when NVMe-o-RDMA really shares the fabric, and then size its buffer reservation first. |

Row 1 matches the trace in section 5.1, where a healthy-looking network hid a trust-mode drift. Start there when your jobs slow down but ping and TCP look fine. That combination is the classic sign of a marking problem rather than a capacity problem.

---

### Hands-on lab (part 6.26)

#### Venue and scope

You can run the simulator on any Linux environment with Python 3.10 or newer. It runs the same way on a laptop, a CPU virtual machine or a GPU node, and it uses only the standard library. No switch hardware is required for the simulator. The hardware CLI commands earlier in this part are marked `(untested here)`, so this lab does not depend on them.

The core model is a reference script named `dcb_qos_ai.py`. A second script, `dcb_qos_ai_lab.py`, runs the 30 automated self-checks against that model. Think of the model as the rules and the lab as the referee.

#### Step 1: Run the 30-check DCB and QoS verification suite

Run the lab script to check the IP ToS byte encoding and decoding, and the five-class AI fabric QoS model. The script also checks the IEEE 802.1Qaz ETS bandwidth allocation, the DCBX TLV negotiation over LLDP, the switch port buffer pool carving, and the hop-by-hop trust-boundary drift detection. Each check prints one line, so a failure points at one rule.

```bash
python3 -B dcb_qos_ai_lab.py
```

Expected output from the simulator:

```text
=== Lab: Data Center Bridging and QoS for AI ===
  [PASS] tcpdump decode: tos 0xb8 (184) -> DSCP 46 (EF, 0xb8 >> 2 == 46), ECN 00, mlnx_qos bucket 40-47
  [PASS] RoCEv2 DSCP 26 + ECT(0) (10): (26 << 2) | 2 == 106 (0x6a), decodes to DSCP 26 in bucket 24-31
  [PASS] RoCEv2 CE-marked ToS 0x6b (107) and CNP DSCP 48 + ECT(1) ToS 0xc1 (193) in bucket 48-55
  [PASS] Storage DSCP 18 (AF21) + ECT(0): (18 << 2) | 2 == 74 (0x4a), mlnx_qos bucket 16-23
  [PASS] AI fabric QoS class model: DWRR weights sum to 100% (10+10+50+30), exactly 1 lossless class (TC3), and 1 strict-priority CNP class (TC6 capped at 20 Gbps)
  [PASS] 64-entry DSCP-to-priority table: DSCP 0/10 -> Prio 0, DSCP 18 -> Prio 4 (storage), DSCP 24/34 -> Prio 2 (control), DSCP 26/46 -> Prio 3 (RoCE), DSCP 48/56 -> Prio 6 (CNP)
  [PASS] IEEE 802.1Qaz Transmission Selection Algorithm (TSA) IDs: Strict=0, CBShaper=1, ETS/DWRR=2, Vendor=255
  [PASS] ETS 400G full contention (10G CNP strict + 390G DWRR split 10:10:50:30): TC6=10G, TC0=39G, TC2=39G, TC3=195G, TC4=117G, 0 starved
  [PASS] ETS work-conserving 2-class contention (TC3 50% vs TC4 30% on 400G): unused 20% redistributed in 5:3 ratio -> TC3=250.0 Gbps, TC4=150.0 Gbps
  [PASS] ETS work-conserving single-class burst: TC4 (30% ETS minimum) gets full 400.0 Gbps when other queues are empty
  [PASS] Starvation case: TC1 (Prio 3) on `strict` takes 400.0 Gbps and starves TC0 (`dwrr` weight 5 -> 0.0 Gbps); moving to ETS 95/5 guarantees TC0 20.0 Gbps
  [PASS] CBWFQ on 1,024 Kbps link (ratio 2:1:1:4 across 8 clock cycles): AF41=256 Kbps, AF31=128 Kbps, AF21=128 Kbps, Default=512 Kbps
  [PASS] LLQ under congestion (1,024 Kbps link, 512 Kbps LLQ cap): 9x64=576 Kbps drops 64 Kbps; 12x64=768 Kbps drops 256 Kbps; 32x16=512 Kbps drops 0 Kbps
  [PASS] LLQ uncongested link (640 Kbps LLQ + 300 Kbps other <= 1,024 Kbps, <= 384 Kbps remaining): all 640 Kbps passes without policing drops
  [PASS] Serialization delay: on 100 Mbps, 64B=0.00512 ms (0.05 ms with framing), 1500B=0.12 ms, 9000B=0.72 ms (14x 0.05 ms); on 400 Gbps, 9000B=180.0 ns and 64B=1.28 ns
  [PASS] DCBX over LLDP constants: EtherType 0x88CC, MAC 01:80:C2:00:00:0E, OUI 00:80:C2, subtypes 9 (ETS Cfg), 10 (ETS Rec), 11 (PFC), 12 (App Prio), RoCE UDP 4791, NVMe/TCP 8009
  [PASS] DCBX negotiation (Host Willing=1, Switch Willing=0): Host adopts switch Priority 3 PFC, ETS weights (10/10/50/30), and UDP 4791 -> Prio 3 cleanly
  [PASS] DCBX static automation mode (Host Willing=0, Switch Willing=0, matching source of truth): BOTH_LOCAL_STATIC healthy
  [PASS] DCBX static drift detection: catches PFC mismatch (Prio 4 vs 3), ETS weight mismatch, App TLV 4791 mismatch, and trust mode mismatch (pcp vs dscp)
  [PASS] DCBX Willing conflict: when both Host and Switch set Willing=1, evaluator flags CONFLICT_BOTH_WILLING
  [PASS] Buffer pool carving (1 lossless class Prio 3 on 262,144B port): 65,536B (25.0%) lossless (XOFF=49,152B, XON=32,768B, headroom=16,384B), 196,608B (75.0%) lossy
  [PASS] Buffer pool carving (2 lossless classes Prio 3 + Prio 4): 131,072B (50.0%) lossless reserved, 131,072B (50.0%) remaining for lossy classes
  [PASS] Buffer pool carving failure (4 lossless classes): 262,144B (100.0%) consumed, 0B (0.0%) left for lossy TCP/control/CNP queues -> BUFFER_EXHAUSTED_TOO_MANY_LOSSLESS_CLASSES
  [PASS] End-to-end QoS contract verified: DSCP 46 (tos 0xb8) untagged L3 frame stays in lossless Priority 3 across host_ens1f0, leafA_swp4, spine1_swp1, and leafB_swp19
  [PASS] Trust-mode drift on swp19 (`trust pcp`): untagged L3 RoCE packet falls to Priority 0 at leafB_swp19 (`rx_prio0_discard=18,420`, `rx_pfc_prio3=0`)
  [PASS] Untrusted ingress rewrite: leafA_swp4 rewrites DSCP 26 -> 0, forcing all downstream hops into Priority 0
  [PASS] Storage and QoS metrics: PCIe Gen5 32 GT/s x16 (~63 GB/s, 100 ns local SSD), IB ~300 ns (16 VLs, 64B credits, 48,000 LIDs), Ethernet ~800 ns (700-900 ns), NVMe/TCP port 8009
  [PASS] Interface priority ladder (Bridge=80, Bond=70, Physical=60, VLAN=50, Alias=40, Tunnel=30, Netmap=20, BMC=10) and PCIe Gen4 x8 (16 GB/s < 25 GB/s for 200GbE)
  [PASS] Baseline and 60s contention: MTU 9000, 400000Mb/s, fec_corrected=412, fec_uncorrected=0, rx_prio3 delta=51,132,578, tx_prio3 delta=48,811,613, ECN=47,829, RX PFC=412, TX PFC=14, 89.2+87.1=176.3 Gbps
  [PASS] Evidence ladder: mlx5_0 (392 Gbps in 2.1s, 0 retries) vs mlx5_1 (156 Gbps in 8.2s, 2.51x slower, 24 RETRY_EXC_ERR, rx_ecn_marked_prio3=142)

Summary: 30 passed, 0 failed out of 30 checks.
```

If the last line reads `Summary: 30 passed, 0 failed out of 30 checks.`, the simulator agrees with the numbers in this part. If it does not, stop and find the first check that failed before you trust any other number in this part.

---

### Common first mistakes (part 6.26)

1. Are `tcpdump` hex values decimal DSCP numbers? No. You see `tos 0xb8` or `tos 0x6a` in `tcpdump -v` and forget to shift right by 2 bits. Strip the two ECN bits first, and only then look up the `mlnx_qos` DSCP bucket.
2. Why can a routed port in `trust pcp` lose RoCE? Routed IP packets carry no 802.1Q VLAN tag. A `trust pcp` port therefore quietly maps DSCP 26 or DSCP 46 RoCEv2 packets into lossy Priority 0. That drift causes `rx_prio0_discard` drops, while `rx_pfc_prio3` stays at zero.
3. What is wrong with scheduling RoCEv2 data as strict? Scheduling RoCEv2 data on TC3 as `tsa: strict` instead of `tsa: dwrr` lets an unpoliced strict RoCE queue take 100 percent of a 400 Gbps link during collective bursts. It then starves the DWRR management queues. Keep strict priority for low-volume, rate-capped CNP feedback on TC6.
4. Is an ETS weight a reservation or a ceiling? Neither. ETS under DWRR is work-conserving. An idle class reserves no bandwidth, and a single active class can burst to the full link when the other queues are empty. If you read a weight as a ceiling, you will misjudge what the link can carry.
5. Should you enable PFC on three or four priorities just in case? Not without a reason. Every lossless priority carves out dedicated port buffer and flight-time headroom. Too many lossless classes starve the lossy TCP, storage and control queues of shared burst buffer.
6. Should you reset counters during an incident? Not if you need the evidence. Resetting live switch or NIC counters destroys evidence that other operators and monitoring collectors rely on. Capture UTC timestamps and subtract baseline snapshots instead.

---

### Exercises (part 6.26)

Work through these six exercises in order, and check each answer against the section it cites. Each one applies a part of the model from sections 1 through 5. The numbers are the same ones used in this part, so you can check your work against the text.

1. Picture a capture with several packets, each with a different ToS value. Use the bit-shift equation from section 2.1 to find the decimal and hexadecimal ToS byte for storage AF21 with ECT(0). Find the same values for RoCEv2 AF31 with ECT(0). Find them for RoCEv2 AF31 with CE. Find them for RoCEv2 EF with Not-ECT. Find them for a RoCEv2 CNP on CS6 with ECT(1). Then name the `mlnx_qos` 8-value DSCP bucket and the 802.1p priority for each packet in the five-class model.
2. Picture a 400.0 Gbps switch egress port that serves one strict queue and four DWRR classes. TC6 is set to strict, and TC0 is at 10 percent, TC2 is at 10 percent, TC3 is at 50 percent, and TC4 is at 30 percent. Compute the bandwidth each class gets under full five-class contention. Compute it under two-class contention between TC3 and TC4. Compute it under single-class load on TC4. Then explain what happens to `tc: 0` when `tc: 1` is set to `tsa: strict`. Finally, explain how `tsa: dwrr` at a 95:5 weight ratio changes that outcome.
3. Picture a 1,024 Kbps WAN link that carries CBWFQ classes. The CBWFQ minimums are 256, 128, 128 and 512 Kbps. Reduce the bandwidth ratio across 8 clock cycles. Trace which classes transmit on cycle 2. Repeat that for cycle 4. Repeat it for cycle 8, where AF41 has 1 packet, AF21 has 0 packets, and unclassified traffic has 3 packets. Next, calculate the LLQ policer drops for 9 VoIP calls under the 512 Kbps cap. Calculate them for 12 calls, for 32 calls, and for 10 calls. Finally, compute the serialization delay of a 9,000-byte frame at 100 Mbps. Compute it for a 64-byte frame at 100 Mbps. Compute both again at 400 Gbps.
4. Picture a DCBX capture from a new switch. State the LLDP EtherType. State the destination multicast MAC address. State the IEEE 802.1 OUI. State the four DCBX TLV subtype numbers. Identify which TLVs are symmetric. Identify which TLVs are asymmetric. Then determine the operational state source for each of the four Willing bit combinations. Finally, list the mismatches for each combination.
5. A leaf switch port has a 262,144-byte port receive buffer, and each lossless priority needs 65,536 bytes. Compute the total lossless bytes reserved for 1 lossless priority. Compute the remaining lossy bytes. Compute the percentage split. Read the buffer-carving verdict. Repeat those steps for 2 lossless priorities. Repeat them for 4 lossless priorities.
6. Picture an untagged routed RoCEv2 packet that travels from `host_ens1f0` through `leafA_swp4` and `spine1_swp1` to `leafB_swp19`. Assume `leafB_swp19` is set to `Priority trust state: pcp` instead of `dscp`. Explain why `ethtool -S swp19` shows 18,420 discards on Priority 0. Explain why it shows 0 pauses on Priority 3. Then contrast the bounded contention test with the rail misselection case.

#### Short form of the same exercises

The short form below repeats the same ideas in fewer words. Use it as a quick check after you finish the full set.

1. Take a 400.0 Gbps switch egress port with TC6 set to strict and four DWRR classes: TC0 at 10 percent, TC2 at 10 percent, TC3 at 50 percent and TC4 at 30 percent. Compute the bandwidth each class gets under full five-class contention, under two-class contention between TC3 and TC4, and under single-class load on TC4. Then explain what happens to `tc: 0` when `tc: 1` is set to `tsa: strict`, compared with `tsa: dwrr` at a 95:5 weight ratio.
2. On a 1,024 Kbps WAN link with CBWFQ minimums of 256, 128, 128 and 512 Kbps, reduce the bandwidth ratio across 8 clock cycles. Trace which classes transmit on cycles 2, 4 and 8 when AF41 has 1 packet, AF21 has 0 packets, and unclassified traffic has 3 packets. Next, calculate the LLQ policer drops for 9, 12, 32 and 10 VoIP calls under the 512 Kbps cap. Finally, compute the serialization delay of a 9,000-byte frame and a 64-byte frame at 100 Mbps and at 400 Gbps.
3. State the LLDP EtherType, the destination multicast MAC address, the IEEE 802.1 OUI, and the four DCBX TLV subtype numbers. Identify which TLVs are symmetric and which are asymmetric. Then determine the operational state source and the mismatch list for each of the four Willing bit combinations.
4. A leaf switch port has 262,144 bytes of port receive buffer, and each lossless priority needs 65,536 bytes. Compute the total lossless bytes reserved, the remaining lossy bytes, the percentage split, and the buffer-carving verdict for 1, 2 and 4 lossless priorities.
5. Trace an untagged routed RoCEv2 packet across `host_ens1f0`, `leafA_swp4`, `spine1_swp1` and `leafB_swp19`, where `leafB_swp19` is set to `Priority trust state: pcp` instead of `dscp`. Explain why `ethtool -S swp19` shows 18,420 discards on Priority 0 and 0 pauses on Priority 3. Then contrast the bounded contention test with the rail misselection case.

---

### Interview angles (part 6.26)

In an interview, these questions test whether you can follow one packet through the whole contract. A strong answer names the hop where the marking, the queue or the counter changes, rather than reciting a single feature.

1. "Why can a DSCP value be 100 percent correct in `tcpdump` at the sending GPU host and still land in a lossy best-effort queue at the far-side leaf switch?"
   - Strong answer: The `tcpdump` check at the sender only proves that the source adapter marked the IP header. Classification is a hop-by-hop contract. Each switch ingress port decides on its own whether to trust DSCP, trust 802.1p PCP, or rewrite the marking to zero. Suppose the destination leaf port `swp19` drifted to `Priority trust state: pcp` on a routed Layer 3 link. The frames then carry no 802.1Q VLAN tag and no PCP value. The port ignores DSCP and drops the packet into lossy Priority 0 best effort. As a result, `rx_prio0_discard` climbs while `rx_pfc_prio3` stays at zero.
2. "What is the exact operational difference between an IEEE 802.1Qaz ETS bandwidth percentage and a hard bandwidth reservation?"
   - Strong answer: An ETS percentage under TSA 2 DWRR is a work-conserving minimum share under contention. It is not a static partition or a rate cap. When several classes contend, the scheduler divides what remains after the strict-priority queues in proportion to the weights. When the other classes are idle, a 30 percent storage class can burst to the full 400 Gbps link rate.
3. "How do you prove empirically, not just by reading config files, that PFC on the RoCE class will not stall cluster management or BGP during a collective burst?"
   - Strong answer: Run a controlled contention test that saturates Priority 3 enough to produce sustained ECN marks and PFC pauses. While `rx_pfc_prio3` increments, check two things at once. First, `rx_pfc_prio0` and `rx_pfc_prio2` must stay at zero, which shows that PFC applies only to Priority 3. Second, management-plane round-trip time and throughput must stay flat, which shows that Priority 3 runs under DWRR rather than `tsa: strict`.
4. "Why is QoS not a substitute for tenant security isolation or fabric capacity planning?"
   - Strong answer: QoS decides which queue a frame enters and how the queues share a congested link. Tenant isolation decides who may send traffic or reach a peer. An untrusted host can forge DSCP 26 unless an ingress trust boundary or a BlueField DPU embedded switch normalizes the markings. Capacity planning asks whether there is enough bisection bandwidth for the aggregate demand. QoS cannot create bandwidth on an oversubscribed cut.

---

### Checkpoint questions (part 6.26)

<details>
<summary>**1. Why do AI Ethernet fabrics avoid creating eight separate lossless QoS classes even though IEEE 802.1p and IEEE 802.1Qbb support Priorities 0 to 7?**</summary>

Every lossless PFC-enabled priority needs its own per-port buffer reservation and XOFF flight-time headroom. Suppose you have a 262,144 B port buffer, where each lossless class reserves 65,536 B. Enable PFC on 4 priorities, and those reservations use 100.0 percent of the buffer. That leaves 0 B for lossy TCP, storage, control and CNP queues. More lossless classes also multiply configuration drift and head-of-line blocking risks.
</details>

<details>
<summary>**2. In `tcpdump -i eth0 -c1 -v`, an IP packet displays `tos 0xb8`. How do you decode the 6-bit DSCP value and 2-bit ECN codepoint, and which `mlnx_qos` bucket does it match?**</summary>

Hexadecimal `0xb8` equals 184 in decimal, or `10111000` in binary. Shift right by 2 bits, and you get DSCP 46, Expedited Forwarding. Mask the low 2 bits, and you get ECN 0, which means Not-ECT. In `mlnx_qos`, DSCP 46 falls in the `40-47` bucket.
</details>

<details>
<summary>**3. What hexadecimal ToS byte values appear on the wire for a RoCEv2 data packet marked DSCP 26 with ECT(0), the same packet after a switch marks CE, and a CNP marked DSCP 48 with ECT(1)?**</summary>

```text
RoCEv2 DSCP 26 + ECT(0) (2): (26 << 2) | 2 = 104 + 2 = 106 = 0x6a (bucket 24-31)
RoCEv2 DSCP 26 + CE (3):     (26 << 2) | 3 = 104 + 3 = 107 = 0x6b (bucket 24-31)
RoCEv2 CNP DSCP 48 + ECT(1): (48 << 2) | 1 = 192 + 1 = 193 = 0xc1 (bucket 48-55)
```
</details>

<details>
<summary>**4. What are the five traffic classes in our standard AI Ethernet fabric QoS model, including their DSCP markings, 802.1p priorities, TSA scheduling modes and ETS weights?**</summary>

```text
1. TC0 (Best Effort, Priority 0):              DSCP 0 / 10, lossy, dwrr (TSA 2), 10%
2. TC2 (Infrastructure and control, Priority 2): DSCP 24 / 34, lossy, dwrr (TSA 2), 10%
3. TC3 (RoCEv2 AI compute, Priority 3):        DSCP 26 / 46 (UDP 4791), lossless (PFC + ECN), dwrr (TSA 2), 50%
4. TC4 (Storage and checkpointing, Priority 4): DSCP 18 (AF21, tos 0x4a with ECT(0), NVMe-o-TCP port 8009), lossy (ECN on), dwrr (TSA 2), 30%
5. TC6 (CNP feedback and control, Priority 6):  DSCP 48 / 56 (CNP opcode 0x81), lossy, strict (TSA 0) policed at 20.0 Gbps on 400 Gbps
```
</details>

<details>
<summary>**5. What are the four IEEE 802.1Qaz Transmission Selection Algorithm (TSA) identifiers?**</summary>

- 0: strict priority, set with `strict` or LLQ.
- 1: credit-based shaper, set with `cbs`.
- 2: enhanced transmission selection, set with `ets`, `dwrr` or CBWFQ.
- 255: vendor-specific scheduling.
</details>

<details>
<summary>**6. On a 400.0 Gbps link with TC6 (strict, 10.0 Gbps offered) and DWRR weights TC0 = 10%, TC2 = 10%, TC3 = 50%, TC4 = 30%, how much bandwidth does each class receive under full contention versus two-class contention?**</summary>

```text
All 5 classes contending:       TC6 = 10.0 Gbps; remaining 390.0 Gbps splits 10:10:50:30 -> TC0 = 39.0 Gbps, TC2 = 39.0 Gbps, TC3 = 195.0 Gbps, TC4 = 117.0 Gbps
Only TC3 (50%) and TC4 (30%) on: unused 20% redistributed in 50:30 = 5:3 ratio -> TC3 = 250.0 Gbps, TC4 = 150.0 Gbps
```
</details>

<details>
<summary>**7. Why did cluster management (`tc: 0`, Priority 0) stall during training bursts when `mlnx_qos -i swp4` showed `tc: 1` (Priority 3, RoCE) set to `tsa: strict` and `tc: 0` set to `tsa: dwrr, weight: 5`?**</summary>

With strict-priority scheduling and no rate limit, the scheduler always serves `tc: 1` before any DWRR queue. During a sustained 400.0 Gbps RoCE burst, `tc: 1` never empties. So `tc: 0` gets 0.0 Gbps, whatever its DWRR weight. Move `tc: 1` to DWRR with weight 95, and `tc: 0` with weight 5 is guaranteed at least 20.0 Gbps under contention.
</details>

<details>
<summary>**8. On a 1,024 Kbps WAN link with an LLQ cap of 512 Kbps, what happens when a 9th or 12th 64 Kbps VoIP call joins under congestion, and when can 10 calls pass with zero drops?**</summary>

Under congestion, the LLQ policer treats the class as one aggregate stream. Nine calls offer 576 Kbps, and the policer drops 64 Kbps. Twelve calls offer 768 Kbps, and it drops 256 Kbps. Switch to a 16 Kbps codec, and 32 calls fit inside 512 Kbps with zero drops. Ten calls offer 640 Kbps. That passes with no loss when all other traffic stays at or below the remaining 384 Kbps, because the link is then uncongested.
</details>

<details>
<summary>**9. Compare the wire serialization delay of a 9,000-byte jumbo frame and a 64-byte control or CNP frame at 100 Mbps versus 400 Gbps.**</summary>

```text
At 100 Mbps:  9,000 B = 0.72 ms | 1,500 B = 0.12 ms | 64 B = 0.00512 ms (0.05 ms with framing overhead in textbook models, 14x ratio)
At 400 Gbps:  9,000 B = 180.0 ns | 64 B = 1.28 ns (140.625x shorter)
```
</details>

<details>
<summary>**10. What EtherType, destination MAC, IEEE OUI and TLV subtypes does IEEE 802.1Qaz DCBX use over LLDP?**</summary>

```text
LLDP EtherType:       0x88CC | Destination MAC: 01:80:C2:00:00:0E | IEEE 802.1 OUI: 00:80:C2
Four DCBX subtypes:   9 (ETS Configuration, asymmetric), 10 (ETS Recommendation, asymmetric), 11 (PFC Configuration, symmetric), 12 (Application Priority, e.g., UDP 4791 -> Priority 3)
```
</details>

<details>
<summary>**11. How do the Host Willing and Switch Willing bits interact in DCBX, and which two combinations are valid in production AI fabrics?**</summary>

When Host Willing is 1 and Switch Willing is 0 (`SWITCH_PEER`), the host adapter adopts the authoritative switch port settings. When both are 0 (`BOTH_LOCAL_STATIC`), both sides run the same profile from a versioned source of truth, and LLDP confirms there is no drift. Host Willing 0 with Switch Willing 1 (`HOST_LOCAL`) is unsafe in production. Setting both to 1 (`CONFLICT_BOTH_WILLING`) is unsafe too.
</details>

<details>
<summary>**12. On `swp12` (262,144 B total receive buffer, 65,536 B per lossless priority), compare the buffer split for 1, 2 and 4 lossless priorities.**</summary>

```text
1 lossless priority (Priority 3):   65,536 B (25.0%) lossless (16,384 B headroom), 196,608 B (75.0%) lossy -> HEALTHY_BUFFER_CARVING
2 lossless priorities (Prio 3, 4):  131,072 B (50.0%) lossless, 131,072 B (50.0%) lossy -> HEALTHY_BUFFER_CARVING
4 lossless priorities (Prio 1 to 4): 262,144 B (100.0%) lossless, 0 B (0.0%) lossy -> BUFFER_EXHAUSTED_TOO_MANY_LOSSLESS_CLASSES
```
</details>

<details>
<summary>**13. Why does a switch with a fully shared buffer handle AI incast microbursts better than a sliced-buffer switch, and why can't a buffer solve sustained link oversubscription?**</summary>

A fully shared buffer pools switch memory dynamically. An overloaded port can borrow burst space from idle ports, instead of dropping packets as soon as its fixed slice fills. A buffer, however, only absorbs short mismatches between arrival rate and drain rate during microbursts. If the offered load stays above egress capacity for milliseconds or seconds, the buffer fills anyway, and the switch triggers ECN, PFC or drops.
</details>

<details>
<summary>**14. Why did `ethtool -S swp19` show `rx_prio0_discard: 18420` and `rx_pfc_prio3: 0` even though PFC was enabled on Priority 3 on every switch?**</summary>

Consider what `mlnx_qos -i swp19` shows. It reports `Priority trust state: pcp`, while `swp4` runs `Priority trust state: dscp`. The routed RoCEv2 packets had no 802.1Q VLAN tag. So `swp19` ignored DSCP 46 and placed every RoCEv2 frame into Priority 0. PFC was disabled on Priority 0, so it discarded 18,420 packets.
</details>

<details>
<summary>**15. How do InfiniBand virtual lanes and credit-based flow control differ from Ethernet DCB, and what are the typical switch and PCIe latencies?**</summary>

```text
InfiniBand:   up to 16 VLs (8 to 12 workload queues), 48,000 LIDs (16-bit), proactive link-level CBFC (64 B per credit in LLH), about 300 ns switch latency
Ethernet DCB: 8 priorities / TCs, reactive PFC (802.1Qbb) + ETS (802.1Qaz) + DCQCN (ECN), about 800 ns (700 to 900 ns) switch latency
Local PCIe:   PCIe Gen5 32 GT/s x16 delivers about 63 GB/s one-way with about 100 ns local SSD latency
```
</details>

<details>
<summary>**16. Which AI storage protocols require a lossless Ethernet class (PFC and DCQCN), and which run over a lossy class (TC4)?**</summary>

NVMe-o-RDMA over RoCEv2 on UDP port 4791 needs a lossless queue with PFC, ECN and DCQCN. NVMe-o-TCP on TCP port 8009 and parallel NFS rely on TCP's own reliability. They run on the lossy TC4 queue, with 30 percent ETS and TCP ECN.
</details>

<details>
<summary>**17. What are the six layers of a production AI fabric QoS validation plan?**</summary>

The six validation layers are classification, isolation, service behavior, feedback, failure behavior, and application plus host correlation. Together they check hop-by-hop queue counters, management isolation under PFC, multi-class ETS shares, ECN-to-CNP sender throttling, failover persistence, and collective throughput.
</details>

<details>
<summary>**18. Why did a 200 GbE ConnectX adapter fail to reach line rate even though the switch fabric had zero ECN marks and zero PFC pauses?**</summary>

`lspci -s 41:00.0 -vv` showed `LnkCap: Speed 32GT/s, Width x16`, which is PCIe Gen5 x16. But the slot negotiated `LnkSta: Speed 16GT/s (downgraded), Width x8`, which is PCIe Gen4 x8. That tops out around 16 GB/s. Sustaining 200 GbE needs 25 GB/s, so the host slot limited the adapter before any packet reached the switch.
</details>

<details>
<summary>**19. On a server equipped with a BlueField DPU in ECPF mode, why did the host interface (`enp1s0f0np0`) remain DOWN/DORMANT while the leaf switch port (`swp14`) showed up at 100G with full RoCE compute?**</summary>

A BlueField DPU adds three separate layers: the external switch uplink `swp14`, the DPU Arm control plane with its embedded switch, and the host-facing function `enp1s0f0np0`. During boot, `openvswitch-policy-load.service` on the BlueField Arm OS exited with `status=1/FAILURE` at `09:14:02 UTC`. That failure left the embedded switch without the rules it needed to bring up the host representor, even though the physical uplink was healthy.
</details>

<details>
<summary>**20. In NVIDIA Base Command Manager (`cmsh`), what is the default `onnetworkpriority` resolution ladder across interface types, and what is the precedence order for persistent `MLX_` `mlxconfig` extra values?**</summary>

```text
onnetworkpriority ladder (0 to 4294967295): Bridge = 80, Bond = 70, Physical = 60, VLAN = 50, Alias = 40, Tunnel = 30, Netmap = 20, BMC = 10
Persistent MLX_ mlxconfig precedence:       category.extra_values < node.extra_values < interface.extra_values
```
</details>

---

### What was checked and what was not (part 6.26)

The 30-check lab suite above ran locally against the reference model. It checks the arithmetic and the rules, not a live fabric. Nothing in this part ran on live switch, ConnectX or BlueField hardware. The `mlnx_qos`, `dcb`, `lldptool`, `cma_roce_tos`, `ethtool -S`, `tcpdump`, `lspci`, `nvidia-smi`, `rdma link`, `ibv_devinfo`, `cmsh`, and SONiC or Cumulus CLI commands are marked `(untested here)`. The VoIP and WAN examples come from general QoS teaching material, so they show the policing math and not a data center setting.

---

## Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means, and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, collect evidence, fix the smallest thing you can, and then check that the symptom is gone.

Commands marked `(not verified here)` are standard tools or flags that the source material did not run on a live fabric. Check their flags against your version before you run them. Keep the counters timestamped with `date -u`, and never reset a shared counter during a case.

#### Case 1: RoCE throughput far below line rate

Situation: a 400 Gbps RoCEv2 link between two GPU nodes reaches only about 150 Gbps in `ib_write_bw`. The collective job is slow, and the team asks whether the switch QoS is broken.

What you check first:

1. Walk the 5-layer evidence ladder from the physical layer up. Start with `rdma link show`, `ethtool ens1f0` (the speed should show 400000Mb/s) and `ethtool -S ens1f0 | egrep "fec_uncorrected"` (should be 0).
2. Check the route and MTU with `ip route get 10.20.8.5` and confirm `mtu 9000`.
3. Compare `ibv_devinfo -d mlx5_0 -i 1 | grep GID` on both ends, and confirm that the process uses the same device and a `v2` GID.
4. Read `nvidia-smi topo -m` (not verified here) to see whether the GPU and the NIC share a PCIe switch (`PIX`) or cross the CPU socket (`SYS`).
5. Read the Layer 4 counters, `rx_ecn_marked_prio3` and `rx_pfc_prio3`, as a delta over a fixed window.

What the output tells you: a clean Layer 1 and Layer 2, plus a process that picked `-d mlx5_1` instead of `-d mlx5_0`, points to a device-binding fault. The same slow rate with `SYS` topology points to GPU-to-NIC placement. A high ECN mark delta with zero drops is working congestion control, not a fault. Only a rising PFC count with few ECN marks points to a broken marking loop.

The fix: correct the device argument or the GID selection in the job, or move the job to the right NUMA placement. Do not change switch PFC or ECN thresholds for an endpoint selection fault. Re-run `ib_write_bw` and compare against the baseline at the same window length.

#### Case 2: pause storm or PFC deadlock suspicion

Situation: a whole training job sits at near-zero GPU utilization. The switch shows huge PFC counts on several ports, and a colleague wants to disable PFC on the fabric to stop the freeze.

What you check first:

1. Read `ethtool -S` on the receiver-facing port and on the upstream relay ports for `tx_pfc_prio3` and `rx_pfc_prio3`, as a delta over two windows.
2. Walk the pause tree one hop at a time, in the direction of `rx_pfc`, until you reach the port where `tx_pfc` is zero (`trace_pause_tree_origin`, not verified here).
3. Check `mlnx_qos -i <port>` for the PFC enable mask. Confirm that only Priority 3 is enabled.
4. Check whether a Watchdog event was logged (`show pfcwd stats` on SONiC, not verified here, or the matching command on your NOS).
5. Look for a looped route or a stuck downstream NIC, using the routing table and the MAC of the port that keeps pausing.

What the output tells you: a relay hop with both `rx_pfc` and `tx_pfc` climbing, and a downstream port with `tx_pfc` at zero but high ECN marks, points to a real bottleneck or a wedged receiver at the end of the chain. A PFC enable mask that includes Priority 0 explains SSH or heartbeat stalls. A loop in routing or a stuck NIC explains a storm that never ends.

The fix: break the loop or restart the wedged NIC or host after it is isolated, and keep the PFC Watchdog on in drop mode so the storm stops spreading. Do not disable PFC on the whole fabric as a first step, because that drops packets on every lossless flow. Restore the enable mask to Priority 3 only. Watch the counters again until the pause delta returns to zero.

#### Case 3: ECN not marking (DCQCN not reacting)

Situation: a queue on the spine fills during a burst, and the counters show drops or PFC pauses, but `rx_ecn_marked_prio3` stays flat. The team expects ECN to act first, and it does not.

What you check first:

1. Read `ethtool -S swp9 | grep rx_ecn_marked_prio3` twice, five seconds apart (the source runbook command). A flat delta means no marks.
2. Check the ECN thresholds on the port with `mlnx_qos` or the switch CLI. Confirm that `K_min` is below `K_max`, and that both are below XOFF.
3. Check the traffic class. Confirm that the RoCE packets land in TC3 and carry an ECN-capable codepoint (`10` or `01`), not `00`. A `00` packet is dropped, not marked.
4. On the receiver, check `np_ecn_marked_roce_packets`, and on the sender, check `np_cnp_handled` and `rp_current_rate` (`mlx5_cnp_stats -d mlx5_0`, not verified here).
5. Check the threshold order. A `K_min` that is above the queue's normal level, or a `K_max` at or above XOFF, makes marking come too late.

What the output tells you: no marks and a rising PFC count means the ECN loop is broken before the switch marks, either in the codepoint, the queue class, or the thresholds. Marks on the switch with no CNP at the receiver means the return path is broken. CNPs at the receiver with no change in the sender's rate means the sender does not react, which points to the Reaction Point profile.

The fix: correct the ECN thresholds so that `XON < K_min < K_max < XOFF`, correct the trust or DSCP mapping so the packets land in TC3 with an ECN-capable codepoint, and fix the return path so CNPs reach the sender on Priority 6. Make one change at a time, and check the marks and the rate after each.

#### Case 4: wrong DSCP or priority mapping end to end

Situation: RoCE traffic from one rack is slower than traffic from another rack, with the same job and the same hardware. Pings and TCP work everywhere. The team wants to know which hop changed the marking.

What you check first:

1. Capture on the sender with `sudo tcpdump -i ens1f0 -c 5 -v host 10.20.8.5 and udp port 4791` and read the `tos` byte. Decode it as DSCP equals `tos >> 2`. A value of `0xb8` is DSCP 46, and `0x6a` is DSCP 26 with ECT(0).
2. Check the trust state on each switch ingress port with `mlnx_qos -i swp4` and `mlnx_qos -i swp19`. Each should read `Priority trust state: dscp`.
3. Check the DSCP-to-priority mapping for the bucket that holds DSCP 26 or 46 (bucket `24-31` or `40-47`), and confirm that it maps to Priority 3.
4. Read the per-priority drop and pause counters on each hop with `ethtool -S <port> | egrep "rx_prio0_discard|rx_pfc_prio3"`.
5. Check the host marking with `cma_roce_tos -d mlx5_0` and `cat /sys/class/infiniband/mlx5_0/tc/1/traffic_class` (not verified here).

What the output tells you: a host that marks `0x6a` or `0xb8` and a first hop that trusts DSCP, but a far-side port in `trust pcp`, shows `rx_prio0_discard` climbing with `rx_pfc_prio3` at zero. That is trust-mode drift. A host marked as DSCP 0 points to the host configuration. A `dcb app` entry that is missing the 4791 to Priority 3 binding points to the DCBX application table.

The fix: set the drifted port back to `trust dscp`, restore the host marking, and re-add the Application Priority binding for UDP 4791 to Priority 3 if it is missing. Then run the same trace again and confirm that the drop counter stops growing on Priority 0.

#### Case 5: packet drops on a lossless class

Situation: the monitoring shows drops on the RoCE class, and the job logs `packet_seq_err` or Go-Back-N stalls. The team asks whether PFC is broken, because the class is supposed to be lossless.

What you check first:

1. Read the drop counters for Priority 3 on the port, for example `rx_prio3_discard` or `out_of_buffer`, as a delta over a window. Do not reset the counters.
2. Check `mlnx_qos -i <port>` for the buffer size and the XOFF and XON values on Priority 3. Confirm that the headroom above XOFF is not zero.
3. Check the PFC enable mask. Confirm that Priority 3 is enabled on both ends of the link, using the `lldptool -t -i ens1f0 -V PFC` output (not verified here).
4. Check whether the lossless class also carries traffic it should not. Look at the classes on Priority 3 with the trust state and the DSCP map.
5. Check the cable and the link for CRC or FEC errors, with `fec_uncorrected_blocks` (should be 0) and the link error counters.

What the output tells you: drops with zero headroom above XOFF point to a buffer that is too small for the cable length, as the headroom formula shows. Drops with PFC enabled on the far end but not the near end point to an asymmetric PFC TLV. Drops with a clean buffer and a clean link point to traffic that lands in the lossy class by mistake. Uncorrected FEC blocks point to the optic or the cable, and no QoS change will fix that.

The fix: restore the headroom above XOFF to the level that the cable length and MTU require, make the PFC enable mask symmetric on both ends, and move mis-marked traffic back to Priority 3. If the cable or optic shows uncorrected FEC blocks, replace it, and do not tune QoS for it.

#### Case 6: one NIC with CNP counters climbing

Situation: on one GPU node, the CNP counters climb every second, while the other nodes stay quiet. The job on that node is slower, and the team asks whether the NIC is failing.

What you check first:

1. Sample the NIC's DCQCN counters with `mlx5_cnp_stats -d mlx5_0` and `mlx5_cnp_stats -d mlx5_0 --interval 1` (not verified here) on the affected node and on a healthy peer.
2. Read the rate with `rp_current_rate` and the CNP count with `np_cnp_handled`, and check whether the rate oscillates in step with the CNPs.
3. Check the PCIe link on the NIC with `lspci -s <bus> -vv | egrep "LnkCap|LnkSta"` (not verified here). A downgraded link cuts the host path.
4. Check the GPU-to-NIC placement with `nvidia-smi topo -m` (not verified here). A `SYS` path means the NIC sits across the CPU socket from the GPU.
5. Check the switch port that connects to this node for the ECN and PFC counters, to see whether the marks come from this port alone.

What the output tells you: CNPs that climb on one node while the switch marks only on that node's port point to a local bottleneck, such as a link or an endpoint that is the true congestion point. A downgraded PCIe link or a cross-socket placement explains a rate that is capped below line rate, which then keeps the queue full and triggers CNPs. A rate that swings up and down in step with the CNPs points to an oscillating Reaction Point profile, not a fault in the NIC hardware.

The fix: restore the PCIe link width and speed, fix the GPU-to-NIC placement, or move the job to a healthy NIC rail. If the rate oscillates, restore the qualified DCQCN endpoint profile. Do not reboot or swap the NIC until the PCIe and placement checks are clean, because a swap hides the cause and leaves the same placement in place.

---

### Checkpoint questions (console practice)

<details>
<summary>**1. In Case 1, why does a clean physical layer and a clean MTU not rule out a fault, and which counter pattern separates a device-binding fault from a placement fault?**</summary>

A clean physical layer and MTU only rule out Layers 1 and 2. The fault can still sit at Layer 3, in the device or GID selection, or at the PCIe placement. A device-binding fault shows as a wrong `-d` argument, with a `RETRY_EXC_ERR` count and a lower rate on one rail. A placement fault shows `SYS` in `nvidia-smi topo -m` with a rate cap that stays the same across runs.
</details>

<details>
<summary>**2. In Case 2, why is turning PFC off on the whole fabric the wrong first step, and what does the Watchdog do?**</summary>

Turning PFC off makes every lossless flow drop packets, and the RoCE job then slows down through Go-Back-N retransmission. The first step is to find the origin of the pause and fix or isolate it. The PFC Watchdog detects a pause that lasts too long, and in drop mode it flushes the wedged queue and stops the pause from spreading upstream.
</details>

<details>
<summary>**3. In Case 3, what does a flat `rx_ecn_marked_prio3` delta tell you, and why does a `00` codepoint behave differently from `10` or `01`?**</summary>

A flat delta means the switch is not marking. The likely causes are a queue that never crosses K_min, a packet in the wrong class, or a packet with codepoint `00`. A `00` packet is Not-ECT, so a congested switch drops it instead of marking it. The `10` and `01` packets are ECN-capable, so the switch marks them with `11` and keeps them in the queue.
</details>

<details>
<summary>**4. In Case 4, how do you decode a `tcpdump` `tos` byte into DSCP, and why is a `trust pcp` port at the far end a problem for a routed packet?**</summary>

Decode the byte by shifting it right by 2 bits, so `0xb8` (184) gives DSCP 46. A routed packet carries no 802.1Q tag, so a `trust pcp` port has no PCP value to read. It then puts the packet in Priority 0, even though the IP header still carries DSCP 46.
</details>

<details>
<summary>**5. In Case 5, why does a zero headroom above XOFF cause drops even when PFC is enabled, and what sets the minimum headroom?**</summary>

PFC sends the pause after XOFF, but bytes already on the cable keep arriving until the upstream MAC stops. If there is no headroom above XOFF, those bytes have nowhere to go, and they are dropped. The minimum headroom depends on the cable length, the transceiver delay and the MTU. For a 400 Gbps path, a 500 m fiber needs about 298,064 bytes.
</details>

<details>
<summary>**6. In Case 6, why does a rate that swings in step with the CNP count point to the Reaction Point profile rather than to the NIC hardware, and what should you check before you swap hardware?**</summary>

A Reaction Point with cuts that are too strong and recovery that is too fast overshoots, so every CNP cuts the rate hard and the rate then rebounds. The hardware works as designed in that case. Before you swap a NIC, check the PCIe link width and speed, the GPU-to-NIC placement and the DCQCN endpoint profile. A swap leaves the same placement and profile in place, so the same symptom returns.
</details>

