---
id: "tr-gpu-11"
title: "InfiniBand and fabric diagnostics"
sidebar_label: "11. InfiniBand and fabric diagnostics"
sidebar_position: 11
description: "How an InfiniBand fabric works and how to diagnose it: signaling and lane width, port states, LIDs, GUIDs, GIDs, partition keys, Virtual Lanes and credits, IP over InfiniBand, the Subnet Manager, routing and rails, the diagnostic tools, error counters, UFM alarms, and console troubleshooting cases."
---

# InfiniBand and fabric diagnostics

A GPU training job depends on a fast network between nodes. InfiniBand is the network type that most large AI clusters use for this traffic. It moves data straight from GPU or host memory to the remote machine, with very little work done by the CPU.

When a training job stalls, the first clue is often vague. The application logs say that a collective timed out. A collective is a group operation, such as an AllReduce, where every GPU must take part before any of them can continue. The timeout says that something did not finish. It does not say which link caused the delay.

This chapter teaches you how to find that link. It starts with the physical signal on the cable and works upward. It covers addressing, the rules that let two ports talk, the control plane that keeps the map of the fabric, and the tools that read the health of each part. The chapter ends with six console cases in the style of a live troubleshooting round.

The rule for the whole chapter is simple. Start with the lowest layer, check port state and lane width first, and use error counters over time before you blame the application.

## 6.27 InfiniBand fundamentals and addressing

### Basics before you start

In simple words, InfiniBand is a high-speed network built for data centers and clusters. It is not Ethernet. It has its own cables, its own switches, and its own addresses. Each machine plugs into the fabric with a network card. On InfiniBand, that card is called a Host Channel Adapter, or HCA.

Some terms come up often in this part.

- Port. One connector on an HCA or a switch. A port can have one or more lanes.
- Lane. One pair of wires that carries data in one direction. A 4x link uses four lanes. A 1x link uses one lane.
- Link. The working connection between two ports. A link can be up, or it can be down.
- Subnet. One InfiniBand network. A subnet has one Subnet Manager that controls it.
- Subnet Manager, or SM. The control program that finds every port, gives each port an address, and loads the switch routing tables. OpenSM and UFM are common examples.
- LID, or Local Identifier. A 16-bit address that the Subnet Manager gives to each port inside one subnet. It is like a temporary house number. It can change when the fabric is swept again.
- GUID, or Global Unique Identifier. A permanent 64-bit identity that the hardware carries from the factory. It is like a serial number.
- GID, or Global Identifier. A 128-bit address. It is used when traffic must cross between subnets, and it works in the same way as an IPv6 address.
- Queue Pair, or QP. A connection object on an HCA. A program creates a QP before it can send or receive data.
- Partition Key, or P_Key. A tag that puts ports into a group. Two ports can talk only when their keys match in the right way.
- Virtual Lane, or VL. A separate logical lane inside one physical link. Traffic classes use different virtual lanes, so one busy class does not block the others.
- Credit. Permission to send a packet. A receiver gives credits to a sender when it has room in its buffer.

A tiny example: a node has one HCA with a green link light. Its port shows `LinkUp`, but it has no LID yet. The Subnet Manager has not finished the sweep. The link light is green, but the port cannot carry a job. This is the most common surprise in InfiniBand work, and the rest of the part explains why.

In this part you learn how the physical layer works, how each port gets its address, and how the fabric decides which traffic can move. Each section ends with the signs that tell you where a fault sits.

### Why this matters for AI infrastructure

Think of a relay race where every runner must finish a lap before the next one can start. Distributed training works the same way. Every rank synchronizes across the network at the end of every step, so one slow link does not hurt only itself. A rank is one process in the training job, usually one per GPU. If even one network link slows down or stalls, the entire cluster waits for that single slow path to finish. In a large GPU cluster, a small fabric problem can turn short network delays into hours of wasted GPU time, because every GPU sits idle while the slow path finishes.

The relay picture also explains why averages mislead. A team with a fast runner and a slow runner looks fine on paper, but the race is decided by the handoff that waits longest. A training step behaves the same way. The step ends when the last rank finishes, so the slow tail of the latency distribution matters more than the middle.

Picture a brand-new cluster on the day you hand it to the research team. Every switch port shows a green physical light, and the basic ping tests pass. Then a real training job starts, and it fails or crawls. You may lose days chasing collective timeouts. A collective timeout is a symptom, not a cause. It tells you that a step did not finish, but not which link held it back. Those timeouts often come from four quiet fabric failure modes, and you can check each one with the tools in this chapter.

None of the four failures produces a clear error message. Each one either hides behind a green light or shows up as a timeout far away from its cause. That is why this chapter pairs every failure with a counter or a command. A reading you can repeat is worth more than a vague feeling that the fabric seems slow.

1. The first is physical versus logical port state divergence. Think of a phone that shows full signal bars but cannot place a call until the network registers it. A port negotiates its electrical link and turns the transceiver light green. However, it stays logically uninitialized until the Subnet Manager assigns a Local Identifier and programs the switch forwarding tables.
2. The second is silent lane-width degradation. A four-lane cable with one dirty optical fiber can negotiate down to a single active lane. The port still reports an active logical state. Meanwhile, every collective that touches that server runs at about one quarter of its design speed. Nothing fails loudly, so the job simply runs slow.
3. The third is credit backpressure and Virtual Lane contention. InfiniBand uses link-by-link credit flow control across Virtual Lanes. It does not drop packets when buffers fill. When a slow receiver or a shared storage queue stops returning credits, the upstream switch ports pause transmission. That pause spreads waiting across the fabric with zero packet drops. The damage shows up as waiting time, not as missing packets, which is why the drop counters stay quiet.
4. The fourth is identity and partition mismatches. Scripts that treat temporary Local Identifiers as permanent server names break whenever the Subnet Manager sweeps the fabric again. Mismatched Partition Keys, or shifting Global Identifier table indexes, can silently block the Queue Pair connections that a job needs before any data moves.

A useful habit is to check the four failures in order of cost. Port state and lane width are cheap to read, so check them first. Partition and identity problems take more thought. Credit backpressure needs a trend over time, so it comes last, once the cheap checks are clean. Working in this order keeps you from chasing a subtle cause while a simple one is still present.

Suppose a job has stalled, and the application logs say only that a collective timed out. Where do you look first? This part answers that by building InfiniBand from the bottom up. It starts with physical signaling and line encoding, then moves to hardware and logical addressing. Along the way it shows how native frames, Virtual Lane credits, IP over InfiniBand and the OpenFabrics diagnostic tools work together in production. OpenFabrics is the open-source software group that maintains the InfiniBand driver stack. The short rule is to start with port state, lane width and error-counter trends before you blame the application.

Stalls rarely come from one cause at a time. A bad cable can lower a port's lane width. That lower speed can then create credit backpressure that looks like a software slowdown. Read the layers from the bottom up, and fix the lowest broken layer before you judge the layers above it.

### Prerequisites and outcomes

Before you start, it helps to know what a GPU training job expects from the network. Know what a collective operation is, and know that a rank is one training process. It also helps to know the basics of RDMA, which is remote direct memory access. RDMA lets one machine read or write another machine's memory without using the remote CPU for each transfer. The RDMA and RoCE material in the networking topics of this book covers that background in more depth.

Outcomes: at the end of this part you can do the following.

- Work out the raw signaling rate and the usable bandwidth for each InfiniBand generation, from SDR through GDR.
- Tell apart the hardware GUID, the subnet LID, the LMC multipath range, the global GID, and a directed-route packet that works before any LID exists.
- Evaluate Partition Key membership, including the full and limited member bits.
- Decode a native InfiniBand packet header and trace credit flow control across data and management Virtual Lanes.
- Set up IP over InfiniBand in datagram and connected modes.
- Diagnose a live fabric with the standard InfiniBand command-line tools.

---

### 1. Why InfiniBand exists and how the layered fabric works

#### 1.1 Tightly coupled collectives and the separation of data and control planes

Why does a network that works well for a web service struggle under a training job? Consider a web service first. It sends independent requests. It tolerates a kernel socket copy or a short latency spike without anyone noticing. Distributed AI training is different. Every GPU rank must synchronize at every iteration barrier. A barrier is a point where all ranks must arrive before any of them can go on. The finish time of an AllReduce or AllToAll collective therefore equals the finish time of its slowest participant. Ordinary operating system sockets add system calls, kernel buffer copies, CPU interrupts and scheduler jitter to every transfer. Each of those adds delay that the slowest rank must wait for.

This is also why training teams care about fabric details that web teams rarely see. A web service can retry a slow request and move on. A training step cannot move on until every rank has reported in. A small delay on one path becomes a delay for the whole job.

The InfiniBand Trade Association standardized InfiniBand to remove CPU and kernel overhead from the transfer path. The design is a purpose-built fabric. Open-source software stacks such as OFED, MLNX_OFED and DOCA-OFED expose that hardware directly to training libraries and storage clients. OFED, the OpenFabrics Enterprise Distribution, is the common driver and library bundle. MLNX_OFED is the version from Mellanox, the company that made much of the InfiniBand hardware. DOCA-OFED is the newer NVIDIA bundle. InfiniBand gets low latency and predictable throughput by keeping the hardware data plane separate from a central control plane. The data plane moves the bytes. The control plane decides where the bytes go.

```mermaid
flowchart TD
    App0["Training Rank 0"] --> GPU0["GPU0 Memory: Registered MR"]
    GPU0 <-->|"DMA: No CPU Payload Copy"| HCA0["HCA0: mlx5_0, QP and CQ"]
    HCA0 <-->|"4x NDR: LinkUp + Active"| Leaf0["Leaf Switch: Linear FDB"]
    Leaf0 <-->|"CBFC: 64B Credits on VL0..14"| Spine["Spine Switch Layer"]
    Spine <-->|"CBFC: 64B Credits on VL0..14"| Leaf1["Remote Leaf Switch"]
    Leaf1 <-->|"4x NDR: LinkUp + Active"| HCA1["HCA1: Remote QP and CQ"]
    HCA1 <-->|"DMA Placement"| GPU1["GPU1 Memory: Remote MR"]
    GPU1 --> App1["Training Rank 1"]
    SM["Subnet Manager: OpenSM or UFM"] -.->|"VL15 SMP: Discover and LID"| HCA0
    SM -.->|"VL15 SMP: Program FDB"| Leaf0
    SM -.->|"VL15 SMP: Program FDB"| Spine
    SM -.->|"VL15 SMP: Program FDB"| Leaf1
    SM -.->|"VL15 SMP: Discover and LID"| HCA1
```

The fabric has several parts, and each one has a different job. Think of a city's road network. The adapters are the on-ramps. The switches are the junctions. The Subnet Manager is the traffic authority that keeps the map. The table shows what each part owns, how you can confirm it is healthy, and what breaks when it fails. Use it as a checklist when you audit a fabric.

Each part can also fail in a way that looks like a different part. A switch with no forwarding table can make an adapter look dead. A Subnet Manager that is slow to sweep can make a switch look unprogrammed. Before you replace hardware, ask which part owns the symptom you see, and check that part's evidence first.

| Fabric component or plane | Primary responsibility | Operational evidence of health | What breaks if it fails |
|---|---|---|---|
| Host Channel Adapter (HCA) | Owns Queue Pairs and Completion Queues, enforces Protection Domains and Memory Region keys (`L_Key` and `R_Key`), runs DMA directly to GPU or host memory, and splits payloads into packets. A simpler storage variant called Target Channel Adapter (TCA) was defined by the IBTA but never became widespread. | `ibv_devinfo -v` shows `PORT_ACTIVE (4)`, `LINK_UP (5)`, and `active_mtu: 4096 (5)`, with local PCIe and NUMA affinity to the paired GPU. | Cross-socket traffic over UPI or QPI happens if the GPU and HCA sit on different NUMA nodes. A NUMA node is one memory and CPU region of a server. Key mismatches trigger `IBV_WC_LOC_PROT_ERR` or `REM_ACCESS_ERR`. |
| InfiniBand switch and virtual Port 0 | Forwards packets in hardware with cut-through forwarding (about `~300 ns` per switch). Cut-through means the switch starts sending before the whole packet has arrived. It uses Linear Forwarding Tables (LFTs) keyed by the `16`-bit Destination LID (`D-LID`). It enforces the SL-to-VL mapping and `64`-byte CBFC credit exchange. Every switch exposes a dedicated virtual Port `0` for switch management. | `ibroute` shows a valid egress port for each `D-LID`. `perfquery` reports `SymbolErrorCounter = 0` and a low `PortXmitWait`. | Unlike Ethernet switches, InfiniBand switches do not learn MAC addresses or build spanning trees. An unprogrammed switch drops or strands all data traffic. |
| Subnet Manager (SM, OpenSM or UFM) | Central control plane. It runs on a host or on a switch. It sweeps the topology with directed-route SMPs on VL15, assigns the Base LID and LMC, programs switch forwarding tables, enforces P_Key partitions, and configures SHARP in-network reductions through NVIDIA Unified Fabric Manager (UFM). SHARP moves reduction math into the switches. | `sminfo` shows one master (`SMINFO_MASTER`) and one or more standbys. `ibstat` shows `State: Active` and a non-zero `Base lid` and `SM lid`. | Ports stay at `Physical state: LinkUp` and `State: Initializing` with `Base lid: 0` and `SM lid: 0`. This causes the classic outage where the light is green but the port is dead. |
| InfiniBand routers | Connect several InfiniBand subnets (up to `49,151` unicast ports per subnet) using `128`-bit GIDs in the `40`-byte Global Routing Header (GRH). | Valid site-local (`0xFEC0::/64`) or global GID prefixes, and router path records, are present. | Link-local `0xFE80::/64` packets stay inside their subnet. They are never forwarded across routers. |

The switch row explains why an unprogrammed switch strands data traffic. The Subnet Manager row explains the classic green-light outage. Keep both in mind as you read the rest of this part. A switch with no forwarding table is like a junction with no signs. A Subnet Manager that never finished its sweep leaves ports without addresses.

#### 1.2 Predictability versus peak speed: reading `ib_write_bw` under contention

Picture the common case. You run a quick two-node bandwidth test on an idle cluster. You see full line rate, and you declare the network healthy. That result proves less than it seems. Peak speed on an empty wire only shows that one Queue Pair can push bytes for a brief moment. Synchronized AI training depends on sustained average bandwidth and tight tail latency, when every server transmits at once. An idle test cannot show either one.

This habit matters for every benchmark you run. Record the peak and the average. Record the message rate. Note whether other jobs were running at the same time. A benchmark without that context tells you about one moment, not about the fabric you will use for a month.

When several nodes share an oversubscribed switch path, or when the routing is poor, link-layer credit stalls pause the sending Queue Pair between bursts. Oversubscribed means that more traffic can enter a switch than the uplinks can carry. The peak counter still records the brief moments when credits are available. So it hides a severe throughput collapse. To catch fabric contention, compare peak bandwidth with average bandwidth and message rate in `ib_write_bw`. Use the columns together. The average and the message rate are where the collapse shows.

Credit stalls are easy to misread, because they look like slowness on one end. The sender waits, the receiver seems quiet, and the cable reports no errors. The waiting time is recorded in a counter, and that counter is the only evidence. That is why this part keeps returning to counter changes over time.

```text
# Benchmark parameters:
# 2,097,152-byte (2 MiB) messages, 1 Reliable Connected QP on mlx5_0, 10 seconds
# Local:  LID 0x0c (12), QPN 0x012a, PSN 0x3a1f2e, RKey 0x1c0a00
# Remote: LID 0x51 (81), QPN 0x00e3, PSN 0x0091ab, RKey 0x1c0b00
# Cluster symptoms: 256-GPU or 128-node jobs showing 20% step-time oscillation

# 1. Uncongested 400 Gbps NDR path (0.28% spread between peak and average):
 #bytes  #iterations  BW peak[Gb/sec]  BW average[Gb/sec]  MsgRate[Mpps]
 2097152 237000       399.82           398.71              0.0238

# 2. Same path under concurrent upstream switch contention (39.69% average drop):
 #bytes  #iterations  BW peak[Gb/sec]  BW average[Gb/sec]  MsgRate[Mpps]
 2097152 144000       399.71           241.06              0.0144
```

Read the two runs side by side, and let the average column do the judging. On the uncongested path, average throughput tracks the peak almost exactly across the whole ten-second window. Under upstream switch contention, the peak column still reports full wire speed, so a simple peak threshold check passes. Average bandwidth, however, drops by nearly forty percent, because short credit pauses stall the sender. An alarm set on the peak column stays silent through this whole incident. That is the lesson of the pair. Judge a fabric by its average bandwidth under load, not by its peak on an idle wire.

When you write up a benchmark for a team, show the two runs as a before and after pair. State the path, the load, the time window, and the two averages. A reader who sees only one run cannot tell whether the result is normal. A pair makes the effect of contention clear without extra explanation.

---

### 2. Physical layer generations, lane widths, encoding, and port state machines

### 2.1 Link generations, four-lane versus twelve-lane widths, and line encoding

Suppose a server port trains at a slower signaling generation, or it drops three of its four lanes. Every collective that uses that server slows down in proportion, and the job feels it at every step. Operators who confuse raw signaling rates with effective data bandwidth misread port status tools and miscalculate collective step times. Understanding how parallel lanes and line encoding set the usable throughput prevents both mistakes.

Lane width is a quiet failure. A port that trains down still shows up on the status page, and its neighbors look fine. The first sign is usually a job that runs about a quarter slower than the last run, with no error logged. Comparing the lane count with the design count is the fastest way to catch it.

An InfiniBand cable bundles several bidirectional serial lanes that carry data in parallel. A lane is one serial pair that carries bits. A port's width counts how many of its lanes are working. Think of a four-lane cable as four parallel roads between two cities. Most HCA cables and switch links use four lanes. Dense switch backplanes and trunk links often use twelve lanes, or two-lane and eight-lane breakouts. Each new generation raises the raw bit rate per lane and upgrades the line encoding to reduce overhead.

Line encoding is the step that helps the bits survive the trip. It adds clock recovery information and keeps the signal balanced, so receivers can detect and correct bit errors. Think of it as adding timing marks and check symbols to a message, so the receiver can keep time and spot damage. The early generations, SDR to QDR, use 8b/10b encoding. Every eight data bits become ten wire bits, so you lose twenty percent to overhead. The middle generations, FDR10 to HDR, use 64b/66b encoding. The modern NDR, XDR and GDR fabrics use PAM4 modulation with Forward Error Correction and 256b/257b blocks. PAM4 is a signal format that carries two bits per symbol. Forward Error Correction adds extra bits so the receiver can repair small errors. The price of all that protection is the extra wire bits, and the efficiency column measures that price.

Encoding also explains why generations that share a name can behave differently. A port that reports a rate of 56 is not running at 56 Gbps of usable data. Keep the raw rate, the encoding and the effective rate in mind together, and you will avoid most of the confusion that appears in capacity planning.

The table is a lookup. Find the generation your port reports, then read the effective columns, because those are the numbers that matter for throughput. Notice that the 4x and 12x columns grow directly from the 1x lane. Each one is a multiple of the effective 1x lane value, so the arithmetic is easy to check by hand.

| Generation | Raw lane rate (Gbps) | Line encoding | Encoding efficiency | Effective `1x` lane (Gbps) | Raw `4x` rate (Gbps) | Effective `4x` bandwidth (Gbps) | Effective `12x` bandwidth (Gbps) |
|---|---:|---|---:|---:|---:|---:|---:|
| SDR (Single Data Rate) | `2.5` | `8b/10b` | `80.00%` | `2.0` | `10.0` | `8.0` | `24.0` |
| DDR (Double Data Rate) | `5.0` | `8b/10b` | `80.00%` | `4.0` | `20.0` | `16.0` | `48.0` |
| QDR (Quad Data Rate) | `10.0` | `8b/10b` | `80.00%` | `8.0` | `40.0` | `32.0` | `96.0` |
| FDR10 (Fourteen-10) | `10.3125` | `64b/66b` | `96.97%` | `10.0` | `41.25` | `40.0` | `120.0` |
| FDR (Fourteen Data Rate) | `14.0625` | `64b/66b` | `96.97%` | `13.6` | `56.25` (`56` in `ibstat`) | `54.4` | `163.2` |
| EDR (Enhanced Data Rate) | `25.78125` | `64b/66b` | `96.97%` | `25.0` | `103.125` | `100.0` | `300.0` |
| HDR (High Data Rate) | `53.125` | `64b/66b` | `96.97%` | `50.0` | `212.5` | `200.0` | `600.0` |
| NDR (Next Data Rate) | `106.25` | `256b/257b` | `99.61%` | `100.0` | `425.0` | `400.0` | `1,200.0` |
| XDR (eXtended Data Rate) | `200.0` (nominal) | `256b/257b` | `99.61%` | `200.0` | `800.0+` | `800.0` | `2,400.0` |
| GDR (Giga Data Rate) | `400.0` (nominal) | `256b/257b` | `99.61%` | `400.0` | `1,600.0+` | `1,600.0` | `4,800.0` |

The raw and effective numbers differ in every row. That gap is the line-encoding cost. It is also why `ibstat` can show `56` for an FDR port while the usable rate is lower. When a rate looks wrong, run the arithmetic yourself, using the block below, before you open a ticket.

Capacity plans should use effective numbers. A plan built on raw rates promises more throughput than the wire can deliver, and the gap appears only when the collectives are already running. Use the effective columns for every estimate, and keep the raw columns for hardware discussions.

```text
# Line-encoding efficiency derivations and FDR / NDR rate checks:
8b/10b efficiency   = 8 / 10     = 80.0%     (20.0% encoding overhead)
64b/66b efficiency  = 64 / 66    = 96.9697%  (~3.03% encoding overhead)
256b/257b efficiency= 256 / 257  = 99.6109%  (~0.39% block overhead)

4x FDR raw rate     = 4 * 14.0625 Gbps = 56.25 Gbps (displayed as "Rate: 56" in ibstat)
4x FDR effective BW = 4 * 13.6 Gbps    = 54.4 Gbps  (12x FDR = 163.2 Gbps)
4x NDR degraded 1x  = 1 * 100.0 Gbps   = 100.0 Gbps (25% of 400.0 Gbps design bandwidth)
```

A 4x NDR port that degrades to one lane therefore runs at 100 Gbps. That is a quarter of its 400 Gbps design speed, and the job's collectives feel the full drop, not just the lane that failed.

### 2.2 Physical state versus logical link-layer port state machine

A common trap starts with a solid green link light. Picture a technician walking a row of racks. The technician sees the green light on a switch port and assumes the server is ready for jobs. On InfiniBand, though, a green light only means the physical transceivers have locked onto each other's signal. A transceiver is the small module that turns electrical signals into light, or back again. If the logical link state has not reached the active stage, every application Queue Pair on that port fails to send data.

A green light is still useful. It tells you the cable and the transceivers work at the physical layer. The mistake is treating it as the whole story. Treat the light as the first of several checks. The logical state, the Base LID and the lane width are the rest of the checks.

Every InfiniBand port runs two separate state machines. A state machine is a fixed set of states that a device moves through in order. You must check both together in `ibstat` and `ibstatus`. The physical state machine handles lane training on the wire. It moves from polling through configuration to link up. The logical state machine handles Subnet Manager admission. It moves from down to initialize, then to armed, and finally to active. The two machines advance one after the other, so a port can be physically up and logically stuck.

The two state machines also set the order of recovery steps. After a cable is reseated, the physical layer retrains first. Only then can the Subnet Manager bring the logical state up. If you check the logical state too early, it still looks broken, and that result says nothing about whether the repair worked.

| State machine | State name and numeric code | Traffic permitted | Operational transition rule |
|---|---|---|---|
| Physical (`phys state`) | `Disabled` | None | Port is administratively shut down. |
| Physical (`phys state`) | `Polling` | Training sequences | Initial power-on state, searching for a remote link partner. |
| Physical (`phys state`) | `Configuration` | Negotiation frames | Link partner detected. Ports negotiate speed and lane width (`1x`, `2x`, `4x`, `12x`). |
| Physical (`phys state`) | `LinkUp` (`5: LinkUp`) | Wire symbols | Physical layer is up, and symbols can cross the medium. |
| Physical (`phys state`) | `Recovery` | Retraining symbols | Link lost synchronization and is attempting hardware recovery. The `Link Error Recovery Counter` increments. |
| Logical (`State`) | `Down` (`1`) | None | Physical layer is not yet `LinkUp`. No packets can be sent. |
| Logical (`State`) | `Initialize` or `Initializing` (`2`) | VL15 SMPs only | Entered as soon as the physical state reaches `LinkUp`. Application Queue Pairs cannot send data. |
| Logical (`State`) | `Armed` (`3`) | VL15 SMPs only | Subnet Manager assigned the `Base LID` and P_Key tables, but full forwarding is not yet enabled. |
| Logical (`State`) | `Active` (`4: ACTIVE`) | All data (VL0 to VL14) and VL15 | Subnet Manager finished programming the switch Linear Forwarding Tables. RDMA verbs and IPoIB can flow. |

As you read the table, remember that application data moves only after the logical state reaches active. Before that point, only VL15 management packets pass. The Subnet Manager needs that window to hand out addresses and tables. When a port looks healthy, read both state machines before you trust it.

---

### 3. Component identification, addressing, and partitioning

InfiniBand uses five distinct identifiers. Each one covers a different job: hardware identity, switch forwarding inside a subnet, routing between subnets, bootstrap discovery, and multi-tenant isolation. Think of them as five kinds of address. One is a name stamped on the box. One is a street number inside a single city. One is a postal route between cities. Another is a way to knock on a door nobody has labeled yet. The last is a locked gate for each tenant. Confuse them, and you get broken inventory databases and silent connection failures.

Mixing these identifiers in code is a common source of bugs. A script that reads a LID where it should read a GUID works on the day it is written, and then fails after the next sweep. Name the variables for the identifier they hold. Keep the types distinct in any inventory tool you write.

```mermaid
flowchart LR
    subgraph PortID["HCA Physical Port Identities"]
        GUID["64-bit PortGUID<br/>0x08c0eb0300f1a2c3"]
        LID["16-bit Base LID: 12<br/>LMC=2 -> LIDs 12..15"]
        GID0["128-bit GID 0<br/>fe80::08c0:eb03:00f1:a2c3"]
        PKEY["16-bit P_Key Table<br/>0xffff, 0x8021"]
    end
    SA["Subnet Admin: SA<br/>Path Record Query"]
    QP["Connected QP: RTR to RTS<br/>MTU 4096, SL, Rate, R_Key"]
    GUID -->|"Lower 64 bits"| GID0
    LID --> SA
    GID0 --> SA
    PKEY --> SA
    SA -->|"Validated Path Record"| QP
```

The table gives each identifier its bit width, its owner, and its role in an AI fabric. Bit width tells you how many values the field can hold. The owner tells you who is allowed to change it. Read the mutability column with care, because it decides which identifiers are safe to store in a database. Mutable means the value can change at runtime.

Mutability is the column that causes the most trouble in practice. A value that the Subnet Manager can change belongs in a runtime view, not in a permanent record. Keep permanent records to the values that the hardware owns. Treat everything the Subnet Manager assigns as a cache that may need refreshing.

| Identifier or attribute | Bit width | Assigned by | Mutability and scope | Operational role in AI fabrics |
|---|---:|---|---|---|
| NodeGUID, PortGUID, SystemImage GUID | `64` bits | Hardware manufacturer, in firmware | Persistent across reboots and SM sweeps. Global hardware identity. | Anchor your CMDB and inventory on PortGUID. Every HCA has `1` NodeGUID and `1` PortGUID per port. A switch has `1` NodeGUID and uses the same PortGUID across all switch ports. SystemImage GUID groups the switch chips inside one modular chassis. Multiple HCAs in one server have distinct SystemImage GUIDs, because each runs independent firmware. |
| Local Identifier (LID) | `16` bits (`0..65,535`) | Subnet Manager, at sweep time | Mutable runtime state. Unique within one subnet. | Used in the `8`-byte Local Route Header (`S-LID` and `D-LID`) as the lookup key in switch forwarding tables. Each HCA end port, and each switch as a whole (Port `0`), receives at least one LID. |
| LID Mask Control (LMC) | `3` bits (`LMC` `0..7`, giving `2^LMC` LIDs) | Subnet Manager | Mutable runtime policy. Intra-subnet only. | Assigns 2 to the power of LMC consecutive LIDs (from `Base LID` to `Base LID + 2^LMC - 1`) to one port. The lower LMC bits of `Base LID` must be `0`. Switches can then spread traffic across 2 to the power of LMC parallel paths. |
| Global Identifier (GID) | `128` bits (IPv6 format) | A `64`-bit prefix from the SM, plus the `64`-bit PortGUID | Depends on context (`show_gids` index `0..N`). Works within and between subnets. | Placed in the `40`-byte Global Routing Header for routing between subnets, and used by RoCEv2 and container setups. The default prefix `0xFE80::/64` is link-local. `0xFEC0::/64` is site-local. `0xFF00::/8` is multicast. |
| Directed Route (SMP) | Hop list (`hop_count`, `hop_pointer`, and the `D` bit) | Subnet Manager, on VL15 | Used for bootstrap and diagnostics. `LID = 0xFFFF` is permissive. | Lists the exact switch egress port numbers before LIDs or forwarding tables exist. `D=0` outbound records the `return_path`. `D=1` returns the response. |
| Partition Key (P_Key) | `16` bits (`15`-bit ID plus `1`-bit membership) | Subnet or Partition Manager | Policy-driven logical isolation across a shared fabric. | Enforces tenant and job partition membership in hardware, in the BTH (Base Transport Header). Bit `15` (`0x8000`) is `1` for Full members (`0xffff`, `0x8021`) and `0` for Limited members (`0x7fff`, `0x0021`). |

The PortGUID is the identifier to anchor on, because it survives reboots and sweeps. The LID is assigned at sweep time and can change, as the next subsection shows. Anchor your records on the thing that does not move.

A PortGUID-keyed inventory also makes hardware swaps easier to trace. When a card is replaced, its new PortGUID appears in the record, and the old one is retired with a note. The history of the slot stays readable, and the next person can see exactly what changed.

### 3.1 Sixteen-bit LID address space and LMC multipath math

Suppose an operator keys a cluster inventory script on Local Identifiers. A routine Subnet Manager restart or cable swap can renumber ports, and maintenance commands then reach the wrong servers. Architects designing large clusters face a related limit, the hard unicast ceiling of a single InfiniBand subnet. That ceiling is a design limit, not a bug. Once you know it, you can plan the number of subnets before the cluster is built.

The LID problem has a simple fix that many teams skip. Store the GUID in the inventory. Look up the current LID through the Subnet Manager each time you need it. The lookup is cheap, and it keeps the record correct after every sweep.

The Local Identifier field in the Local Route Header is sixteen bits wide. That gives sixty-five thousand values. The specification splits them into reserved, unicast, multicast and permissive ranges. Unicast forwarding uses only the lower three-quarters of that space. Think of a LID as a street number that only has meaning inside one city. The arithmetic below shows the result. A single subnet can address at most forty-nine thousand one hundred fifty-one end ports and switches. Scaling beyond that limit requires InfiniBand routers or independent multi-rail subnets. A rail is one separate fabric plane, with its own adapters and switches.

Address space is finite, so it is worth planning early. A cluster that grows past its subnet limit needs a routed design. A routed design needs GIDs that work across routers. Choosing the subnet layout before the first rack is installed is much cheaper than splitting a live fabric later.


```text
# 16-bit LID address space (2^16 = 65,536 total values):
LID = 0x0000 (0)                  : Reserved; never assigned to any port
LID = 0x0001..0xBFFF (1..49,151)  : Unicast LIDs for switches and HCA end ports
  Max Unicast LIDs = 2^15 + 2^14 - 1 = 32,768 + 16,383 = 49,151 (~48,000 end nodes)
LID = 0xC000..0xFFFE (49,152..65,534): Multicast LIDs (16,383 multicast groups)
LID = 0xFFFF (65,535)             : Permissive LID (processed by first receiving port)

# LID Mask Control (LMC 0..7) alignment and range rules:
Alignment rule : (Base_LID & (2^LMC - 1)) == 0
Assigned range : [Base_LID, Base_LID + 2^LMC - 1] (consumes 2^LMC unicast LIDs per port)
Switch default : LMC = 0 -> 2^0 = 1 LID per switch (Port 0)
HCA examples   :
  Base LID = 913 (0x391), LMC = 0 -> 1 LID  : [913] (aligned = True)
  Base LID = 12 (0b00001100), LMC = 2 -> 4 LIDs: [12, 13, 14, 15] (lower 2 bits 00, aligned = True)
  Base LID = 16 (0b00010000), LMC = 3 -> 8 LIDs: [16, 17, 18, 19, 20, 21, 22, 23] (aligned = True)
  Base LID = 13 (0b00001101), LMC = 2 -> 4 LIDs: [13, 14, 15, 16] (lower 2 bits 01, aligned = False)
```

Now suppose the subnet has several parallel paths between leaves and spines. The Subnet Manager can give one HCA port a contiguous block of LIDs using LID Mask Control, or LMC. The port's Base LID must have its lowest LMC bits set to zero, so the block lines up cleanly in binary. The Subnet Manager then programs the switch tables so that each LID in the block sends across a different spine link. Use the alignment rule as a check. A Base LID of 13 with an LMC of 2 fails, because its lower two bits are 01, not 00.

### 3.2 Global Identifiers and why hardcoded GID indices fail

Suppose you run a containerized GPU cluster where every job starts with `NCCL_IB_GID_INDEX=3` hardcoded on all nodes. NCCL is the NVIDIA library that moves data between GPUs. Jobs fail at startup. One node brought up its IP over InfiniBand interfaces or virtual functions in a slightly different order. On that server, index three points to a different address family or subnet. The Queue Pair connection then fails during the Ready to Receive transition. That is the step where one side tells the other that it is ready to accept data.

A containerized job makes the problem worse, because the container may see a different interface order than the host. The safe pattern is to select the GID by its prefix and address type, which stays stable. Do not select it by its position in a table, which can shift between boots.

A Global Identifier is a standard IPv6 address assigned to every InfiniBand end port. Think of it as a full mailing address, with a prefix that names the area and a suffix that names the building. Its lower sixty-four bits hold the persistent hardware PortGUID. Its upper sixty-four bits hold a subnet prefix that the Subnet Manager assigns. Every port has a mandatory default link-local GID at index zero. That GID never crosses InfiniBand routers. Ports can also hold site-local, global unicast, multicast or IPv4-mapped entries. Select the GID by matching its subnet prefix and address type, not by trusting a blind table index.

Link-local, site-local and global addresses answer different questions. The link-local address is enough to talk to a neighbor on the same subnet. The site-local address is for traffic that must cross a router inside one site. Global addresses are for traffic that leaves the site entirely. Picking the wrong scope is a common cause of connections that work on one node and fail on another.

| GID type or `show_gids` entry | Upper `64`-bit prefix or format | Routing scope and RFC reference | Example value from production fabrics |
|---|---|---|---|
| Link-local default (`GID[0]`) | `0xFE80::/64` plus the `64`-bit `PortGUID` | Strictly local to the subnet. Never forwarded by InfiniBand routers. | `fe80:0000:0000:0000:08c0:eb03:00f1:a2c3` (from `PortGUID 0x08c0eb0300f1a2c3`), or EUI-64 form `fe80:0000:0000:0000:08c0:ebff:fe03:00f1` |
| Site-local unicast | `0xFEC0::/64` plus the `64`-bit `PortGUID` | Routable across InfiniBand routers within a site. Must not leave the site. | `fec0:0000:0000:0000:0012:3456:0000:73f0` (or custom SM prefixes `fe90::` or `fea0::`) |
| Global unicast | Standard global IPv6 prefix | Routable across inter-subnet InfiniBand routers | Assigned by the SM during initialization |
| Multicast GID | `0xFF00::/8` (high byte `0xFF`) | InfiniBand multicast groups (`RFC 2373` and `RFC 2375`) | Used for collective and IPoIB multicast groups |
| IPv4-mapped GID (`v1` or `v2`) | `0000:0000:0000:0000:0000:ffff:w.x.y.z` | Dual-mode ConnectX, IPoIB and container namespace entry (`INDEX 0, 1, 2, 3...`) | `0000:0000:0000:0000:0000:ffff:0a01:0203` for IPv4 `10.1.2.3` (`0x0a010203`). Never hardcode `-g 3` blindly. |

Each row shows the prefix, the distance the address can travel, and an example you may see on a real fabric. Even when one entry matches the address you want, do not hardcode `-g 3` blindly. A table index that was right on one node can be wrong on the next.

Reading the table row by row also trains your eye. Once you recognize the prefix families, a GID printed in a log tells you its scope at a glance. That speed matters during an incident, when every minute spent decoding an address is a minute the job stays stalled.

### 3.3 Directed-route Subnet Management Packets

What does the fabric look like at cold boot? Imagine switching on a building with no room numbers and no signs. Every port has a Base LID of zero, and every switch forwarding table is empty. Normal LID-based forwarding cannot work in that state. Without a bootstrap method that bypasses the forwarding tables, the Subnet Manager could never reach the switches to assign LIDs.

InfiniBand solves this bootstrap problem with directed-route Subnet Management Packets, or SMPs. An SMP is a management packet that the Subnet Manager uses to read and set the state of a device. Directed-route SMPs travel to the permissive LID on management Virtual Lane fifteen. An outbound directed-route packet has no destination address. Instead, it carries an explicit list of switch egress port numbers, and that list tells each switch which physical port to exit. Think of it as a letter with a written route, like turn-by-turn directions that the sender wrote before leaving. As each switch forwards the request, it records the port where the packet arrived in a return path array.

The bootstrap process also explains why a freshly cabled fabric can look dead for a short while. Until the first sweep completes, the only traffic that moves is the directed-route management traffic. Give the Subnet Manager time to finish, and then check the logical states.

When the packet reaches the target port, the local Subnet Management Agent handles the request and flips the direction bit from zero to one. The agent is the small program on each device that answers SMPs. On the return trip, each switch reads its recorded port number from the return path array. It then steps the hop pointer backward until the reply reaches the Subnet Manager. InfiniBand also supports combined directed routing. In that mode, a packet uses normal LID forwarding up to an initialized switch. It then crosses an uninitialized link with a hop list.

The trace below follows one three-hop request, step by step. Read the outbound steps first, then the return. Watch the hop pointer and the return path array as they change.

```text
# Directed-route SMP header fields (VL15, Permissive LID = 0xFFFF):
hop_count    : Total number of switch hops in the route list (e.g., 3)
hop_pointer  : Current hop index (1..hop_count) being traversed
D (Direction): 0 = Outbound Request (SM -> Target), 1 = Return Response (Target -> SM)
initial_path : Array of switch egress port numbers to exit on outbound path
return_path  : Array of switch ingress port numbers recorded dynamically on outbound path

# Step-by-step 3-hop trace: egress_ports=[4, 11, 2], ingress_ports_on_switches=[1, 7, 3]
1. Outbound (D = 0):
   - Switch hop 1: arrives on port 1 -> writes return_path[1]=1, exits initial_path[1]=4, hop_pointer -> 2
   - Switch hop 2: arrives on port 7 -> writes return_path[2]=7, exits initial_path[2]=11, hop_pointer -> 3
   - Switch hop 3: arrives on port 3 -> writes return_path[3]=3, exits initial_path[3]=2, hop_pointer == hop_count (3)
   - State at target: d_bit=0, hop_count=3, hop_pointer=3, initial_path=(0, 4, 11, 2), return_path=(0, 1, 7, 3)
2. Turnaround at Target SMA:
   - Target processes SMP, generates reply, flips D = 1
3. Return (D = 1):
   - Switches forward out return_path[hop_pointer] (ports 3 -> 7 -> 1) without modifying return_path
   - hop_pointer decrements 3 -> 2 -> 1 -> 0 until reply reaches the SM (d_bit=1, hop_pointer=0)
```

When you trace the way back, watch the hop pointer. It drops from three to zero, and then the reply lands at the Subnet Manager. The return path array is what makes the trip home possible without any forwarding table.

### 3.4 Partition Keys: full versus limited membership

In a shared AI cluster, operators use Partition Keys to isolate tenant jobs and to restrict access to management or storage networks. Think of a partition as a guest list for a private room. Here is a subtle outage. An administrator updates the partition configuration and accidentally marks compute nodes as limited members instead of full members. Every compute node can still ping the full-member head node and mount shared storage. Yet all GPU-to-GPU collective communication between compute nodes silently times out.

Partition design should be written down before it is applied. A short document that lists which nodes are full members, which are limited, and which partitions they share is the best defense against this kind of outage. Review that document whenever a partition changes, because a single flag can break the whole job.

Each port holds a table of sixteen-bit Partition Keys that the Subnet Manager programs. The lower fifteen bits identify the partition number. The highest bit decides whether the port is a full member or a limited member. Switch and HCA hardware apply one strict rule to every packet. Two ports can communicate only when their fifteen-bit partition numbers match and at least one of them is a full member. In the guest-list picture, a full member is a guest with a key to the room. A limited member can enter only when someone with a key is present.

Partition planning is a naming problem as much as a hardware problem. Give each partition a clear purpose, such as tenant job, storage or management. Record which membership type each node uses. A name that says what a partition is for makes the review faster and the mistakes rarer.

The table lists six pairings and the verdict that hardware gives each one. Read each row in two steps. First check the partition number, then check the membership bit.

| Port A `P_Key` | Port B `P_Key` | `15`-bit Partition ID match (`& 0x7FFF`) | Membership pairing (`bit 15 = 0x8000`) | Hardware forwarding verdict |
|---|---|---|---|---|
| `0xffff` | `0x7fff` | Match: default partition `0x7fff` | Full (`0xffff`) to Limited (`0x7fff`) | `ALLOWED` |
| `0x8021` | `0x8021` | Match: tenant partition `0x0021` | Full (`0x8021`) to Full (`0x8021`) | `ALLOWED` |
| `0x8021` | `0x0021` | Match: tenant partition `0x0021` | Full (`0x8021`) to Limited (`0x0021`) | `ALLOWED` (for example, storage or head node to compute node) |
| `0x0021` | `0x0021` | Match: tenant partition `0x0021` | Limited (`0x0021`) to Limited (`0x0021`) | `LIMITED_TO_LIMITED_DENIED` (silently dropped by the fabric) |
| `0x8021` (`LID 12`) | `0x8035` (`LID 87`) | Mismatch: `0x0021` is not `0x0035` | Full to Full, on different partitions | `PARTITION_ID_MISMATCH` (dropped) |
| `0x0000` | `0x8000` | Invalid: `0x0000` is unused | Zero partition ID | `INVALID_ZERO_PARTITION_ID` (rejected) |

Two limited members in the same partition are dropped silently. When you see a compute-to-compute path fail, check the membership bit first. The mismatch is invisible to basic health checks.

A practical test follows from this. For every pair of node roles, write down whether they should communicate. Then check the partition table against that list. Any pair that should communicate but cannot is a membership problem, and the fix belongs in the partition configuration.

---

### 4. InfiniBand frame format, Virtual Lanes, and Credit-Based Flow Control

### 4.1 Native InfiniBand data frame headers

Think about what a switch has to read on every frame. With Ethernet-based RDMA, the transport headers sit inside Ethernet, IP and UDP headers. That wrapping adds framing overhead, and switches must parse deep into each packet. Native InfiniBand drops that legacy encapsulation. Switches can then forward frames in roughly three hundred nanoseconds, using a compact eight-byte local header. Less to parse means less time per hop, and that is the whole point of the design.

The design choice has a cost on the other side. Native InfiniBand needs its own fabric and its own tools. An organization that already runs Ethernet must weigh the effort of a second network. Compare the latency gain against the operational cost before you commit to either path.

Every native InfiniBand packet starts with a mandatory eight-byte Local Route Header. That header carries the Virtual Lane, the Service Level, and the sixteen-bit source and destination LIDs. A packet that stays inside one subnet skips the forty-byte Global Routing Header. It moves straight on to the twelve-byte Base Transport Header and the optional sixteen-byte RDMA Extended Transport Header. Two cyclic redundancy checks close the frame. A CRC is a short checksum that lets the receiver detect corrupted bits. One is a four-byte end-to-end Invariant CRC. The other is a two-byte link-by-link Variant CRC, recomputed at every switch hop.

Overhead matters most for small messages. A large tensor transfer spreads the headers over many bytes, so the efficiency stays high. A small control message carries the same headers for far fewer payload bytes, so its efficiency drops. Keep that in mind when you judge the traffic mix on a fabric.

```mermaid
flowchart LR
    LRH["LRH: 8B<br/>VL, SL, DLID, SLID"] --> GRH["GRH: 40B, Optional<br/>Src GID, Dst GID"]
    GRH --> BTH["BTH: 12B<br/>Opcode, P_Key, Dest QP, PSN"]
    BTH --> ETH["ETH or RETH: 16B<br/>VA, R_Key, DMA Len"]
    ETH --> PAY["Data Payload<br/>Up to 4096B or NVMe Capsule"]
    PAY --> ICRC["ICRC: 4B<br/>End-to-End CRC"]
    ICRC --> VCRC["VCRC: 2B<br/>Link-by-Link CRC"]
```

Use the table to see which headers you must expect on every packet, and which appear only in some operations.

A quick way to read a frame in a capture is to walk the headers in order. Start at the Local Route Header. Check whether a Global Routing Header follows. Then read the Base Transport Header. The optional header tells you the operation, and the remaining fields tell you where the data goes.

| Frame header or trailer | Size | Mandatory? | Key fields and hardware function |
|---|---:|---|---|
| Local Route Header (LRH) | `8` bytes | Yes (every native IB packet) | Carries the `4`-bit Virtual Lane (VL), the `4`-bit Service Level (SL), the `16`-bit Destination LID (`D-LID`), the `11`-bit Packet Length in `4`-byte dwords (up to a `4,096` B MTU payload), and the `16`-bit Source LID (`S-LID`). Switches forward purely on `D-LID`. |
| Global Routing Header (GRH) | `40` bytes | Optional (inter-subnet or GID-addressed) | Uses the standard `40`-byte IPv6 header layout, carrying the `128`-bit Source GID and Destination GID. Omitted for pure intra-subnet LID traffic. Intra-subnet switches ignore it when the destination LID is local. |
| Base Transport Header (BTH) | `12` bytes | Yes (all verbs and data frames) | Carries the `8`-bit RDMA Opcode, the Solicited Event (SE) bit, the `16`-bit P_Key, the `24`-bit Destination Queue Pair (`Dest QP`), the Acknowledge Request bit (`A`), and the `24`-bit Packet Sequence Number (PSN). The receiving HCA uses `Dest QP` to place data into registered memory. |
| Extended Transport Header (ETH, RETH or DETH) | `0..28` bytes (`16` B for RETH) | Depends on the operation | In `RDMA_WRITE` and `RDMA_READ`, the RETH (`16` B) carries the `64`-bit Remote Virtual Address (VA), the `32`-bit Remote Key (`R_Key`), and the `32`-bit DMA Length. In datagram (UD) traffic, the DETH carries the `24`-bit Source QP and the `32`-bit `Q_Key`. |
| Data payload | Up to `4,096` bytes (`active_mtu`) | Payload packets | A raw tensor gradient chunk, an MPI message, or an NVMe-o-RDMA command and response capsule (`SQE`, `CQE` and `SGL` descriptors). |
| Invariant CRC (ICRC) | `4` bytes (`32` bits) | Yes | End-to-end CRC. It covers every field that does not change from the source HCA to the destination HCA. It masks out the mutable LRH VL field and the GRH hop limit field. |
| Variant CRC (VCRC) | `2` bytes (`16` bits) | Yes (native IB link layer) | Link-by-link CRC. It covers the whole packet, including the mutable LRH fields. It is recomputed at every switch hop, so single-link bit errors show up right away. |

Only the GRH is optional for intra-subnet traffic. The ETH, RETH or DETH depends on the operation you run. The next block turns these headers into overhead and efficiency numbers. Work the first case by hand: 8 + 12 + 4 + 2 = 26 bytes.

This is also why an inter-subnet frame costs more than an intra-subnet one. The extra forty bytes of routing header are the price of crossing a router. When you size a design, add that cost to every path that leaves the subnet.

```text
# Framing overhead and wire efficiency for a 4,096-byte MTU payload (vs RoCEv2 UDP port 4791):
1. Intra-subnet SEND (LRH 8B + BTH 12B + ICRC 4B + VCRC 2B):
   Overhead = 26 B | Wire frame = 4,122 B | Payload efficiency = 4096 / 4122 = 99.37% (99.3692%)
2. Intra-subnet RDMA_WRITE (adds RETH 16B):
   Overhead = 42 B | Wire frame = 4,138 B | Payload efficiency = 4096 / 4138 = 98.99% (98.9850%)
3. Inter-subnet routed RDMA_WRITE (adds GRH 40B + RETH 16B):
   Overhead = 82 B | Wire frame = 4,178 B | Payload efficiency = 4096 / 4178 = 98.04% (98.0373%)
```

Each added header lowers the payload efficiency a little. Even the inter-subnet case keeps about 98 percent of the frame as payload. The cost of extra headers is small compared with the cost of a stalled collective.

Overhead is also a lesson in measuring the right thing. A benchmark that reports only peak line rate hides the header cost. A benchmark that reports payload bytes per second shows it. Use payload throughput when you compare two fabrics, so the comparison reflects what your application actually receives.

### 4.2 Virtual Lanes, Service Levels, and Credit-Based Flow Control

How does InfiniBand compare with lossless Ethernet? On lossless Ethernet, a switch reacts only after its receive queue crosses a threshold. It then sends an IEEE 802.1Qbb Priority Flow Control pause frame upstream. While the pause travels, the switch absorbs in-flight data from the cable into headroom buffers. InfiniBand prevents buffer overflow before it happens, at the link layer. Still, when a receiver stalls, or when storage traffic shares a queue with training collectives, upstream switch ports run out of transmit credits and pause. They do this without recording a single packet drop.

The difference is easiest to remember as a question of timing. Ethernet pauses after the queue fills. InfiniBand grants permission before the queue fills. Both approaches avoid dropped packets. The proactive approach avoids the reaction window that Ethernet must cover with headroom.

Each packet header carries a four-bit Service Level. If you trace one packet through a switch, this is the field that picks its lane. The Service Level names the traffic class, such as collective training, storage, or IP over InfiniBand. At every switch hop, a lookup table maps that Service Level to one of up to sixteen hardware Virtual Lanes. Virtual Lanes zero through fourteen each get their own data buffers and credit pools. Virtual Lane fifteen is reserved for Subnet Management Packets only. The Subnet Manager can therefore always reach the switches during severe data congestion.

Service Level planning is a design decision for the whole fabric. Give collective traffic its own level. Give storage its own level. Give management its own level. A plan like that makes the counters on each Virtual Lane readable, because each lane then carries one kind of traffic.

Credit-Based Flow Control works on every link hop, and it runs separately for each data Virtual Lane. A downstream receiver measures its free buffer space in sixty-four-byte credit units. It keeps advertising that limit upstream in link-layer Flow Control Packets. An upstream switch port never sends a frame on a Virtual Lane unless the downstream port has already granted enough sixty-four-byte credits to hold the entire packet. The sender therefore waits for permission instead of hoping the receiver has room.

Credits also explain why a single slow receiver can hurt a whole subnet. Each upstream port that has run out of credits for a Virtual Lane must wait, and the waiting spreads upstream one hop at a time. The fix is to find the receiver that stopped returning credits. Do not focus on the senders that are waiting for it.

Picture an incast, where many senders converge on one receiver that stops draining a Virtual Lane. Downstream credits then dry up. The upstream port increments its `PortXmitWait` counter on every clock tick it spends waiting to send. This backpressure spreads upstream and forms a congestion tree. The tree lasts until the root receiver drains, or until traffic classes move onto different Virtual Lanes. The source states that the Ultra Ethernet Consortium later adopted this same link-level credit model. That claim is not verified in this chapter.

The block below lists the lane and credit parameters, then works one credit calculation. Read the Case A and Case B lines together, since they show the same frame against two different advertised limits.

```text
# Virtual Lane (VL) and Credit-Based Flow Control (CBFC) hardware parameters:
Service Levels (SL0..SL15) : 4-bit QoS label in LRH mapped via SM SL-to-VL table at each hop
Data Virtual Lanes         : VL0..VL14 (15 data VLs; typically 8 to 12 active queues in hardware)
Management Virtual Lane    : VL15 (dedicated to uncredited SMPs; immune to data-plane starvation)
CBFC credit unit size      : 1 credit = 64 bytes of downstream per-VL receive buffer

# Credit math for a 4,122-byte intra-subnet SEND frame on VL1:
Credits required           = ceil(4,122 / 64) = 65 credits (65 * 64 = 4,160 bytes reserved)
Case A (100 credits = 6,400 B advertised) : Frame transmits immediately; 35 credits remain
Case B (50 credits  = 3,200 B advertised) : Port halts VL1 transmission and increments PortXmitWait
Telemetry signature        : PortXmitWait = 184,320 ticks on congested port 3 (vs 41 on port 7), SymbolErrorCounter = 0
```

In Case B, the port halts VL1, and the `PortXmitWait` counter starts to climb. That rising counter is the telemetry signature to look for. A port that waits this way is healthy in every other respect. That is why the counter is the only sign.

---

### 5. Verbs execution model, IP over InfiniBand, storage transports, and alternatives

### 5.1 Verbs resource hierarchy and `ibv_devinfo -v`

Picture an AI framework that opens thousands of Queue Pairs across a cluster. If it never checks the adapter limits or the path MTU, connections fail during startup. Or they crash mid-step with memory protection errors. Deregistering a memory buffer while DMA operations are still in flight causes immediate Queue Pair faults too. The limits in the table below are the budget the framework must stay inside.

Connection setup is a common place to lose time. Opening Queue Pairs lazily, when a collective first needs them, spreads the cost across the run. Opening them all at startup concentrates the cost in one place. That can cause a timeout that looks like a fabric problem.

RDMA applications bypass the operating system kernel for data. They post Work Requests straight to hardware queues. The programming interface for this is called verbs. On Linux, the verbs library is `libibverbs`, and it ships with the `rdma-core` package. Before you debug a collective failure, inspect the adapter's exact hardware capabilities and its active port MTU with `ibv_devinfo -v -d mlx5_0` `(untested here)`. The output below shows what a healthy adapter reports.

Reading the limits table is also a planning exercise. Before a large job starts, compare the number of processes, peers and rails with the Queue Pair budget. A job that fits the budget in a test may not fit it at full scale. Put the check in the launch checklist.

```text
# (untested here)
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

The table below sets each limit beside the failure you see when you cross it. Read the limits as a budget for your job. Remember that the budget is shared by every process on the node.

| Verbs resource or state | Hardware limit on MT4129 (`ConnectX-7`, `vendor_id: 0x02c9 = 713`, `fw_ver: 28.39.2048`) | Operational boundary and failure signature |
|---|---|---|
| Queue Pairs (QP) and Completion Queues (CQ) | `max_qp: 262144` (2 to the power of 18), `max_qp_wr: 32768` (2 to the power of 15 WRs per QP), `max_cq: 16777216` (2 to the power of 24), `max_cqe: 4194303` (2 to the power of 22, minus 1) | A full-mesh design with one QP per peer multiplies QPs by processes times peers times rails. Production libraries share CQs across QPs, use hierarchical or rail topologies, or use Dynamically Connected (DC) transports. |
| Scatter-Gather Entries (SGE) and Atomics | `max_sge: 30` segments per Work Request (WR) or Work Queue Element (WQE). `atomic_cap: ATOMIC_HCA (1)` | Bounds how many separate local buffers (header, tensor chunk, metadata) one WQE can link together. Confirms that the hardware supports 64-bit atomic fetch-and-add and compare-and-swap. |
| Protection Domains (PD) and Memory Regions (MR) | `max_mr: 16777216`, `max_mr_size: 0xffffffffffffffff` (`cudaMalloc` with `cuFileBufRegister` or `nvidia-peermem`) | A QP in `PD_A` cannot access an MR in `PD_B`. Registering memory returns a local `L_Key` and a remote `R_Key`. Deregistering an MR before in-flight WQEs drain triggers `IBV_WC_LOC_PROT_ERR` or `IBV_WC_REM_ACCESS_ERR`. |
| QP state machine (`RESET -> INIT -> RTR -> RTS -> SQD / ERR`) | `active_mtu: 4096 (5)` versus `2048`. Local `LID 0x000c` (`12`), `QPN 0x00012a` (`298`), `PSN 0x3a1f2e`, to remote `LID 0x0051` (`81`), `QPN 0x0000e3` (`227`), `PSN 0x0091ab` | `RESET -> INIT` sets the port, the P_Key index and the access flags. `INIT -> RTR` sets the remote LID and GID, the QPN, the starting receive PSN, the SL and the path MTU. Requesting a `4096` MTU against a `2048` peer port fails with `EINVAL` (`Failed to modify QP to RTR`). `RTR -> RTS` sets the send PSN, the retry count and the RNR retry timer. RNR means receiver not ready. |

### 5.2 IP over InfiniBand: hardware address, datagram versus connected modes, and BCM provisioning

GPU collectives move tensors over RDMA verbs. Job launchers such as Slurm and MPI still need ordinary TCP/IP addresses to set up their connections. Slurm is a job scheduler, and MPI is the message passing library that many training jobs use. If you run a legacy Ethernet tool like `ifconfig` on an InfiniBand interface, the hardware address looks truncated. That is a display quirk, not a fault. Clusters that pick the wrong IP over InfiniBand mode can also run out of Queue Pair memory at scale.

The Internet Engineering Task Force standardized IP over InfiniBand. So standard IP stacks can run over native InfiniBand interfaces such as `ib0` and `ib1`. An Ethernet MAC address is six bytes long. An IP over InfiniBand link-layer address is twenty bytes long instead. It packs capability flags, a twenty-four-bit Queue Pair Number, and a full sixteen-byte Global Identifier. Inspect `ib0` with `ip addr show ib0` or `ip link`, not with `ifconfig`, because the newer tools print the full address.

IP over InfiniBand is mostly used for bootstrap traffic, such as launchers and monitoring. Keep it separate from the RDMA data path in your design. Then a busy IP stack does not compete with the collectives that matter most.

You can run IP over InfiniBand in datagram mode or connected mode. Datagram mode uses Unreliable Datagram Queue Pairs with a four-kilobyte MTU ceiling. One Queue Pair can talk to every peer in the cluster. Connected mode opens a dedicated connected Queue Pair per peer, and it raises the MTU to sixty-four kilobytes. That mode trades growing Queue Pair state for higher single-stream TCP throughput on older adapters.

```text
# IPoIB RFC standards and 20-byte (160-bit) link-layer hardware address layout:
IETF standards : RFC 4391, RFC 4392, RFC 4755
Address format : [1-byte Flags] || [3-byte QPN (24 bits)] || [16-byte Port GID (128 bits)] vs 6-byte (48-bit) Ethernet MAC
Example decode : 80:00:01:2a:fe:80:00:00:00:00:00:00:08:c0:eb:03:00:f1:a2:c3
  - Flags      : 0x80 (connected-mode capability flag)
  - QPN        : 0x00012a (decimal 298)
  - Port GID   : fe80::08c0:eb03:00f1:a2c3
```

The table compares the two modes and the Base Command Manager provisioning path side by side. Base Command Manager is NVIDIA's cluster management software, often called BCM. Scale is the thing to watch, so read the middle column with the cluster size in mind.

| IPoIB aspect | Datagram mode (`UD`, default) | Connected mode (`RC` or `UC`, optional) | NVIDIA Base Command Manager (`bcm11-admin`) `ibnet` provisioning |
|---|---|---|---|
| Transport and MTU limit | Unreliable Datagram (UD) QP. Maximum IP MTU of `4 KB` (`4,096` B link MTU, `4,092` B after the `4`-byte IPoIB header). | Dedicated Reliable or Unreliable Connected (RC or UC) QP per peer. Maximum IP MTU of `64 KB` (`65,536` or `65,520` B). | Default `ibnet` network (domain `ib.cluster`, type `internal`, base `10.149.0.0`, netmask `16` bits, so `10.149.0.0/16`). Head node `basecm11` at `10.149.255.254`. Nodes `node001` to `node150` start at `10.149.0.1`. |
| Cluster scaling and driver support | Queue Pair state of order O(1) per node. Default in BCM and in modern `mlx5` drivers with Enhanced IPoIB hardware offloads. | Queue Pair memory overhead of order N squared (N²) across large clusters. Used on older `mlx4_ib` adapters for single-stream TCP. | The post-boot `rdma` service (`rdma-load-modules@rdma` on RHEL, or `openibd` on SLES) loads `ib_ipoib`, `rdma_ucm`, `ib_ucm`, `ib_uverbs`, `ib_umad`, `rdma_cm`, `ib_cm`, `iw_cm`, `ib_addr`, `ib_sa`, `ib_mad` and `ib_core`. |
| Booting over `ib0` | Set with `echo datagram > /cm/node-installer/scripts/ipoib_mode`. | Enabled with `set connectedmode yes` in `cmsh`. | Requires `cmsh -c "network; set ibnet nodebooting yes; commit"`. Also inject `mlx4_ib` or `mlx5_ib`, `ib_ipoib` and `ib_umad` into the `initrd`. Avoid `BOOTIF=ib0` conflicts in `CMDaemon`. Keep `BOOTIF` on `eth0`, and set `provisioninginterface` to `ib0`. |

Choose the mode with scale in mind. Datagram mode keeps Queue Pair state flat per node. Connected mode grows with the square of the node count. A setting that is harmless on a small lab can exhaust Queue Pair memory on a large cluster.

A simple rule of thumb helps here. Start with datagram mode, because it keeps the state small. Move a group of nodes to connected mode only when a measured throughput gap justifies the extra Queue Pair memory. Record the reason in the cluster configuration.

### 5.3 InfiniBand for AI storage and fabric alternatives

During a long training run, checkpoint saves and dataset reads can stall your GPUs. That happens when storage traffic bounces through host CPU memory, or when it competes with TCP retransmission timers. When you design storage and compute networks, weigh native InfiniBand against Ethernet RoCEv2, HPE Slingshot and the emerging Ultra Ethernet fabrics. Each option trades cost, scale and ecosystem differently. RoCEv2 is RDMA carried over routed Ethernet.

Storage design has a timing side as well. Checkpoints are bursty, so they arrive in waves rather than as a steady stream. A fabric that handles the average checkpoint size well can still stall the GPUs during the peak wave. Size the storage path for the peak, not the average.

High-performance storage systems such as NVMe over RDMA, Lustre, IBM Storage Scale, BeeGFS, WekaFS and VAST place storage commands directly inside RDMA Queue Pair payloads. NVMe is the fast flash storage protocol. Combine that with NVIDIA GPUDirect Storage, and the storage adapter moves checkpoints straight between NVMe drives and pinned GPU memory. Pinned memory is memory that the system keeps at a fixed address so a device can reach it directly. The host CPU bounce buffers are skipped, and the CPU stays free for the training process.

The block below lists the ports and paths that storage traffic uses. Read it as a map of which port carries which storage transport.

```text
# NVMe-o-RDMA protocol constants and GPUDirect Storage (GDS) registration path:
Discovery port  : TCP port 8009 (exchanges RDMA_PRTYPE: 02 = InfiniBand, 04 = RoCEv2, 05 = iWARP)
RoCEv2 ports    : UDP port 4420 (RDMA CM negotiation) and UDP port 4791 (NVMe capsule data; up to 66% lower write latency vs NVMe-o-TCP)
Native IB path  : NVMe capsules (SQE/CQE + SGL descriptors mapped 1:1 to RDMA QPs) sit directly inside BTH/RETH payload without IP/UDP headers
GDS zero-copy   : cudaMalloc + cuFileBufRegister pins GPU HBM memory for direct NIC/HCA DMA
```

Notice that the native IB path carries NVMe capsules with no IP or UDP headers at all. That is why its latency sits so low in the comparison table.

The storage comparison also shows a trade-off that is easy to miss. The native path is the fastest, but it requires the whole fabric to be InfiniBand. A mixed Ethernet and InfiniBand site may find that the RoCEv2 path gives most of the gain with far less change to the rest of the network.

The table compares the options on the characteristics that matter for this decision. Start with the lossless and scale rows, because they decide whether one subnet can hold your cluster.

| Characteristic | `(P)NFS` | `NVMe-o-TCP` | `NVMe-o-RDMA` (`RoCEv2`) | Native InfiniBand | HPE Slingshot |
|---|---|---|---|---|---|
| Switch cut-through latency | Microseconds | Microseconds | `~500–800 ns` | `~300 ns` | Low-latency HPC |
| Lossless mechanism | TCP retransmit | TCP (`SYN/ACK`) | Reactive PFC (`802.1Qbb`) plus ECN and DCQCN | Proactive link CBFC (`64B` credits, `16 VLs`) | Fabric Manager plus credit and QoS |
| Control plane and routing | Standard IP IGP or BGP | Standard IP IGP or BGP | Distributed BGP, ECMP and DLB | Centralized Subnet Manager (`OpenSM` or `UFM`) plus SHARP | Centralized `FabricManager` |
| Maximum single-subnet scale | Unlimited IP | Unlimited IP | Unlimited IP | `49,151` unicast LIDs (about `48,000` nodes; routers above that) | High-radix dragonfly |
| 400G, 800G and 1.6T support | Yes | Yes | Yes | Yes (NDR `400G`, XDR `800G`, GDR `1.6T`) | `200G` and `400G` Cassini |
| Vendor ecosystem and API | Multi-vendor POSIX | Multi-vendor Ethernet | Multi-vendor Ethernet (`rdma-core` verbs) | Single-vendor (NVIDIA) native IB verbs | Ethernet-compatible. Uses `libfabric`, which adds wrapper overhead compared with raw IB verbs. |

The scale row sets the limit for a single InfiniBand subnet. Beyond about 48,000 nodes, you need routers. Compare the lossless and scale rows first, since they decide whether one subnet can hold your cluster. A subnet that is too small for the job forces a redesign. It is far cheaper to check that before the hardware arrives.

Scale planning is easier when it is written as a table of numbers rather than a vague goal. List the expected node count, the number of subnets, and the router plan. Then compare that list with the limits in this chapter before any hardware is ordered.

---

### Commands and configurations that matter

Every command in this section is marked `(untested here)`. The commands show a standard production workflow on Linux hosts that run `rdma-core` and NVIDIA Base Command Manager. Read each one before you run it, because some commands change persistent state.

#### 1. Local HCA and port state inspection: `ibstat`, `ibstatus`, and `ibdev2netdev` `(untested here)`

When a node drops out of a job, the LID values can mislead you. `ibstat` prints the Base LID and SM LID in decimal, while `ibstatus` prints the same numbers in hexadecimal. Check both the physical link state and the logical port state every time. Then run `ibdev2netdev` to see which RDMA adapter maps to `eth0` and which maps to `ib0`. Run `ofed_info -s` to check the installed OFED version before you compare anything else.

A dropped node often leaves a trail across several tools. The LID changes in one tool, the GUID stays the same in another, and the hostname comes from the Subnet Manager's database. Follow the GUID from start to finish. It is the one identifier that does not change during the incident.

```text
# (untested here) — Decimal vs hexadecimal LID equivalents on dual-port MT4113 (Connect-IB, 56 Gb/sec 4X FDR):
# Port 1: Base lid 913 == 0x391, SM lid 43 == 0x2b
# Port 2: Base lid 1361 == 0x551, SM lid 698 == 0x2ba
$ ibstat
CA 'mlx5_0'
    CA type: MT4113
    Number of ports: 2
    Firmware version: 10.12.1100
    Hardware version: 0
    Node GUID: 0x00123456000073f0
    System image GUID: 0x00123456000073f0
    Port 1:
        State: Active
        Physical state: LinkUp
        Rate: 56
        Base lid: 913
        LMC: 0
        SM lid: 43
        Capability mask: 0x26516848
        Port GUID: 0x00123456000073f0
        Link layer: InfiniBand
    Port 2:
        State: Active
        Physical state: LinkUp
        Rate: 56
        Base lid: 1361
        LMC: 0
        SM lid: 698
        Capability mask: 0x26516848
        Port GUID: 0x00265802000073f8
        Link layer: InfiniBand

$ ibstatus
InfiniBand device 'mlx5_0' port 1 status:
    default gid:     fe90:0000:0000:0000:0000:0026:5802:0000:73f0
    base lid:        0x391
    sm lid:          0x2b
    state:           4: ACTIVE
    phys state:      5: LinkUp
    rate:            56 Gb/sec (4X FDR)
    link_layer:      InfiniBand

InfiniBand device 'mlx5_0' port 2 status:
    default gid:     fea0:0000:0000:0000:0000:0012:3456:0000:73f8
    base lid:        0x551
    sm lid:          0x2ba
    state:           4: ACTIVE
    phys state:      5: LinkUp
    rate:            56 Gb/sec (4X FDR)
    link_layer:      InfiniBand

$ ibdev2netdev
mlx5_0 port 1 ==> eth0 (Up)
mlx5_1 port 1 ==> ib0 (Up)
```

Compare the two outputs. Port 1 reads 913 in one tool and 0x391 in the other. Both mean the same LID. Converting between the two number bases is a habit worth building early.

Converting between decimal and hexadecimal is a small skill with a large payoff. Write both forms in your notes whenever you record a LID. A log line in one base and a tool output in the other will then match on sight, and you will not waste time on a false mismatch.

#### 2. Node and Subnet Administration queries: `smpquery`, `saquery`, `ibping`, `ibnetdiscover`, and `ibdiagnet` `(untested here)`

A switch counter alert gives you a numeric LID. You need to map that temporary LID back to a server hostname and a persistent hardware GUID. You also need to know whether the Subnet Manager's cached database still matches the live hardware on the wire.

Start with `smpquery`. It sends a direct management packet on Virtual Lane fifteen to the node itself. Next, compare its answer with `saquery`. That tool reads the Subnet Manager's Subnet Administration database. If `smpquery` succeeds while `saquery` returns a stale hostname or times out, the Subnet Manager is stalled or out of sync with the fabric.

The order of the three checks matters. A direct query tells you whether the node answers at all. The database query tells you whether the Subnet Manager knows about it. The topology scan tells you whether the whole fabric agrees. Running them in that order separates a dead node from a stale database.

The commands below resolve one LID, then test the management layer and the full topology. Run them in that order, so that each result narrows the next question.

```text
# (untested here) — Use -C <ca_name> -P <port_num> (ports start at 1) to select local HCA port
# Resolving LID 914 (0x392) to hostname n51001 HCA-1 and GUID 0x0012345600003740 (partition_cap 0x80 = 128, device_id 0x1011 = 4113):
$ smpquery nodedesc 914
Node Description:....................n51001 HCA-1

$ saquery 914
NodeRecord dump:
    lid.....................914
    reserved................0x0
    base_version............0x1
    class_version...........0x1
    node_type...............Channel Adapter
    num_ports...............2
    sys_guid................0x0012345600003740
    node_guid...............0x0012345600003740
    port_guid...............0x0012345600003740
    partition_cap...........0x80
    device_id...............0x1011
    revision................0x0
    port_num................1
    vendor_id...............0x2C9
    NodeDescription.........n51001 HCA-1

# Test IB management-layer connectivity between two ports (requires server on remote LID 123):
$ ibping -S                 # Run on target node (LID 123)
$ ibping -C mlx5_0 -P 1 123 # Run on source node

# Full-fabric topology discovery, inventory, and health audit:
$ ibswitches
$ ibnodes
$ iblinkinfo
$ ibnetdiscover > /tmp/ibnetdiscover.topology
$ ibdiagnet -o /tmp/ibdiagnet_out
```

Run the discovery commands at the end, when you need the full topology and not a single port. They read the whole fabric, so they are heavier than the single-port checks above them.

#### 3. Physical counters, `PortXmitWait`, and optical transceiver DOM: `perfquery`, `ibqueryerrors`, and `mlxlink` `(untested here)`

During a live slowdown, it is tempting to clear the error counters with `perfquery -R` or `ibqueryerrors -k`. Do not do that. A reset wipes out the historical baseline and blinds every other engineer who is investigating the outage. Query the cumulative counters without resetting them. Inspect optical transceiver diagnostics with `mlxlink`. DOM stands for digital optical monitoring. It is the sensor data that a transceiver reports about its own temperature, voltage, and light levels.

Good incident notes make the next investigation shorter. Record the time, the command, the output and the node name for each reading. A set of dated readings lets the next engineer compute the same changes without repeating the work.

From one management node, `perfquery` reads 64-bit port counters from any LID or GUID in the subnet. Then `mlxlink` shows you the per-lane bit error rates, the clock and data recovery lock, the module temperature, the supply voltage, the laser bias current and the optical power levels. Those readings tell you whether a port is failing because of its optics, its cable or its lanes.

```text
# (untested here)
$ perfquery -a 123
$ perfquery -x -G 0x00123456000073f0
$ ibqueryerrors

# Inspect physical BER counters (-c) and optical transceiver module DOM (-m) with mlxlink (--json for scripts):
$ mlxlink -d mlx5_1 -c -m
Operational Info
----------------
State                           : Active
Physical state                  : LinkUp
Speed                           : IB-EDR
Width                           : 4x
FEC                             : No FEC
Loopback Mode                   : No Loopback
Auto Negotiation                : ON

Supported Info
--------------
Enabled Link Speed              : 0x0000003f (EDR,FDR,FDR10,QDR,DDR,SDR)
Supported Cable Speed           : 0x0000003f (EDR,FDR,FDR10,QDR,DDR,SDR)

Troubleshooting Info
--------------------
Status Opcode                   : 0
Group Opcode                    : N/A
Recommendation                  : No issue was observed.

Physical Counters and BER Info
------------------------------
Time Since Last Clear [Min]     : 12824.8
Effective Physical Errors       : 0
Effective Physical BER          : 15E-255
Raw Physical BER                : 15E-255
Raw Physical Errors Per Lane    : 0,0,0,0
Link Down Counter               : 0
Link Error Recovery Counter     : 0

Module Info
-----------
Identifier                      : QSFP+
Cable Technology                : 850 nm VCSEL
Cable Type                      : Active cable (active copper / optics)
Vendor Name                     : Mellanox
Vendor Part Number              : MFXXXXX-EXXX
Vendor Serial Number            : MT2135FT12345
Rev                             : B2
Wavelength [nm]                 : 850
Transfer Distance [m]           : 10
Digital Diagnostic Monitoring   : Yes
Power Class                     : 2.5 W max
CDR RX                          : ON,ON,ON,ON
CDR TX                          : ON,ON,ON,ON
Temperature [C]                 : 38 [-10..80]
Voltage [mV]                    : 3255.2 [3100..3500]
Bias Current [mA]               : 6.750,6.750,6.750,6.750 [5.492..8.5]
Rx Power Current [dBm]          : 0,0,0,0 [-14..6]
Tx Power Current [dBm]          : 0,0,0,0 [-12..6]
```

The `Raw Physical Errors Per Lane` line and the `Rx Power Current [dBm]` line are the ones the failure section below uses to find a dead lane. Read them on both ends of a suspect cable before you replace anything.

#### 4. NVIDIA Base Command Manager `mlxconfig`, Subnet Manager, and `ib0` setup `(untested here)`

If you change adapter firmware by hand, or edit `ib0` IP addresses on individual compute nodes, those edits are overwritten the next time the cluster image reboots. In NVIDIA Base Command Manager, you declare these settings centrally in `cmsh` instead. That covers persistent `mlxconfig` parameters, redundant Subnet Manager roles, and `ibnet` interface addresses. A central declaration survives reboots, and a hand edit does not.

```text
# (untested here) — Inspect and declare persistent mlxconfig policy in BCM cmsh
# Hardware reference: PCI 0000:03:00.0, MCX653105A-HDA_Ax_Bx, MT4123, FW 20.31.2006, GUID 0xb8599f0300e4222a
[basecm11->device]% mlxconfig node001 --interface ib0
[basecm11->device]% mlxconfig node001 --pci-address 0000:03:00.0 --port 1 --set link_type=IB
[basecm11->device[node001]]% set -e MLX_num_vfs 16
[basecm11->device]% mlxconfig node001 --desired

# Assign redundant Subnet Manager roles (recommended: 2 SMs per subnet, 1 active + 1 passive):
[root@basecm11 ~]# cmsh -c "device roles basecm11; assign subnetmanager; commit"
[root@basecm11 ~]# cmsh -c "device roles node001; assign subnetmanager; commit"

# Create ib0 interfaces on ibnet (10.149.0.0/16) across node001..node150 and head node:
[root@basecm11 ~]# echo "device
addinterface -n node001..node150 physical ib0 ibnet 10.149.0.1
commit" | cmsh -x
[basecm11->device[basecm11]->interfaces]% add physical ib0; set network ibnet; set ip 10.149.255.254; commit

# Optional: switch ib0 from default datagram mode (4 KB MTU) to connected mode (64 KB MTU):
[basecm11->device[node001]->interfaces[ib0]]% set connectedmode yes; commit
```

The comment in the Subnet Manager block recommends two Subnet Managers per subnet, one active and one passive. A passive Subnet Manager takes over if the active one fails, so the fabric keeps its address map. Set connected mode only on nodes that need the 64 KB MTU. Connected mode trades Queue Pair memory for throughput.

Redundancy has a cost to plan for. A second Subnet Manager needs its own host or switch role, and it must see the same topology. Test the failover once, on purpose, during a maintenance window. Then you know how long the takeover takes before a real failure forces the test.

---

### How it fails

When an InfiniBand job hangs or runs slowly, start at the bottom and work upward. Walk the seven-layer diagnostic ladder. The layers, from the bottom, are hardware inventory and physical link state, Subnet Manager LID assignment, P_Key and GID routing, host verbs, GPU locality, and application collectives. Stop at the first layer that differs from its baseline. A layer that matches its baseline is cleared, so you do not need to check it again during this incident.

The ladder is also a way to explain an incident to others. Naming the layer where the difference began turns a vague report into a specific finding. It also tells the owner of that layer what to fix first.

The table lists six failure modes. Each row gives the symptom you will see, the root cause, and the fix. Match the symptom to a row before you change any setting.

| Failure mode | Exact CLI symptom and telemetry signature | Root cause | Production resolution |
|---|---|---|---|
| 1. Green LED, dead port (`LinkUp` and `Initializing`, `Base lid: 0`) | `ibstat mlx5_2` shows `Physical state: LinkUp` and `Rate: 400`. The LEDs are green, yet `State: Initializing`, `Base lid: 0`, and `SM lid: 0`. Jobs hang at init. | Physical lane training succeeded, but the Subnet Manager (OpenSM or UFM) is down, unreachable on VL15, stuck in a slow sweep because of a bad fabric cable, or rejecting the port through topology policy. | Run `sminfo` to confirm exactly one active master SM (`SMINFO_MASTER`). Inspect the SM sweep logs and run `ibdiagnet`. Confirm the port moves to `State: Active` with a non-zero `Base lid`. |
| 2. Silent lane-width degradation (`Active` at one quarter of the rate) | `ibstat mlx5_0` reports `State: Active` and `Physical state: LinkUp`, so basic up and down checks pass. But `Rate: 100` appears instead of `Rate: 400` on an NDR port. Collectives that touch that rack run at `25%` speed. | Only one of the four parallel lanes (`1x` instead of `4x`) passed link training. The cause is a dirty optical ferrule, a bent QSFP or OSFP pin, or a marginal transceiver. | Run `iblinkinfo` and `mlxlink -d mlx5_0 -c -m`. Read `Raw Physical Errors Per Lane` and `Rx Power Current [dBm]` to find the dead lane. Clean or reseat the cable, or replace it, one end at a time. |
| 3. Lossless credit backpressure (`PortXmitWait` spike with zero drops) | All ports show `Active` at `400G`, with `SymbolErrorCounter = 0` and `LinkDownedCounter = 0`. Yet the `ib_write_bw` average drops `39.69%` (`398.71` to `241.06 Gbps`). `perfquery <sw-lid> 3` shows `PortXmitWait: 184320`, against `41` on port `7`. | A slow downstream receiver, an `N:1` collective incast, or storage traffic that shares the same SL-to-VL mapping used up the downstream `64`-byte CBFC credits. That created a head-of-line blocking tree. | Trace the high `PortXmitWait` downstream, in the direction of egress traffic, to find the root bottleneck. The root is where `PortXmitWait` is low (`0`). Put storage and training on separate SLs and VLs, and verify that routing is balanced. |
| 4. P_Key partition or limited-membership mismatch | Both ports are `Active` (`LID 12` and `LID 87`). `ibping` and management queries work on `PKey[0]: 0xffff`, but application QPs time out silently. `smpquery pkeys` shows `0x8021` against `0x8035`, or both nodes show `0x0021`. | Either the 15-bit partition IDs differ (`0x0021` is not `0x0035`), or both nodes lack the `0x8000` full-membership bit. A `0x0021` limited-to-limited pair is dropped by hardware, while full-member head nodes still reach both. | Diff `smpquery pkeys -C mlx5_0 -P 1 <lid>` against the intended `partitions.conf` policy. Make sure peer compute nodes have the `0x8000` full-member bit (`0x8021`). Then trigger an SM resweep. |
| 5. GID index drift and mutable LID inventory corruption | After a reboot or firmware update, an operations script maps `LID 12` to the wrong server. Or a workload that hardcodes `-g 3` (GID index `3`) works on half the cluster and fails with path or RTR errors on the rest. | LIDs are mutable runtime addresses that the SM reassigns. The `show_gids` table order (`v1` or `v2`, `fe80::` against IPv4-mapped `::ffff:0a01:0203`) shifts with IPoIB, virtual functions, or boot order. | Key the CMDB inventory strictly on the persistent 64-bit PortGUID. Look up the LID dynamically with `saquery` or `smpquery`. Select GIDs by their value and subnet policy, not by a blind index. |
| 6. Queue Pair RTR rejection and `IBV_WC_WR_FLUSH_ERR` cascades | Application logs show hundreds of `IBV_WC_WR_FLUSH_ERR` completions (`wr_id=1044..1046`), or startup fails with `Failed to modify QP to RTR`. | `Failed to modify QP to RTR` happens when the requested path MTU (`4096`) is larger than the port's `active_mtu` (`2048`), or when the PSN, QPN or SL does not match. Flush errors are secondary noise. One primary error (`wr_id=1043` with `IBV_WC_RETRY_EXC_ERR`, `vendor_err=0x81`) moves the QP to `ERR`. | Find and diagnose the first non-SUCCESS CQE first. For `wr_id=1043`, check for a remote process crash, an empty receive queue (RNR), or a broken path. Ignore the later `WR_FLUSH_ERR` entries. |

If you see a symptom in the table, match the row before you change any setting. Flush errors look urgent, but they are secondary noise that follows one primary failure. When you see a cascade like row 6, find the first non-SUCCESS completion and check the layer it points to.

Write down the matched row, the command you ran, and the output you saw before you change any setting. That short note turns a fix into a record. It also helps the next engineer decide whether the same row applies to a new incident.

The table covers the main cases. Four more failure patterns come up often, and the table above does not list them.

- Seven. Single Subnet Manager with no standby. One SM restart or crash stops every new port from reaching `Active`. Ports that are already active keep working for a while. The symptom appears only when a new port or a rebooted node tries to join.
- Eight. Connected mode turned on for every node. Queue Pair memory grows with the square of the node count. Jobs then run out of memory at scale, even when a small test ran well.
- Nine. Reading the Ethernet MAC view of `ib0`. A 20-byte IPoIB hardware address looks cut short in old tools. Engineers then suspect a bad link. The address is fine.
- Ten. Storage and training on one Service Level. A checkpoint burst fills the shared Virtual Lane credits. Collective traffic then stalls, and no packets are dropped.

---

### Hands-on lab

This chapter includes a deterministic, self-checking Python simulation. It is meant to be run as a model, and it checks the rules rather than live hardware. The source script is `code/part12/infiniband_fundamentals_lab.py`, with a helper module `code/part12/infiniband_fundamentals.py`. Those files are not part of this book, so you need the source repository to run them. The simulation models InfiniBand link generations from SDR to GDR. It also models LID and LMC address ranges, GIDs, directed-route SMPs, P_Key membership rules, twenty-byte IPoIB addresses, native frame overhead, Virtual Lane credit math, and the diagnostic decision tree. Because it is a model, it checks the rules rather than live hardware.

Running the simulation first is a good way to learn the tables. Each check ties one rule to one number. A failing check points you at the exact idea that you still need to study.

### Run the lab (tested here)

Run the lab with the command below. It prints one line per check, and the last line gives the summary.

```bash
python3 -B code/part12/infiniband_fundamentals_lab.py
```

```text
=== Chapter 12.6 Lab: InfiniBand Fundamentals and Addressing ===
  [PASS] 8b/10b generations (80.0% eff): SDR 2.5G raw -> 8G (4x)/24G (12x); DDR 5G raw -> 16G (4x)/48G (12x); QDR 10G raw -> 32G (4x)/96G (12x)
  [PASS] 64b/66b generations (96.9697% eff): FDR10 40G (4x); FDR 14.0625G raw -> 54.4G (4x)/163.2G (12x); EDR 25.78125G raw -> 100G (4x); HDR 53.125G raw -> 200G (4x)/600G (12x)
  [PASS] modern generations (256b/257b, 99.6109% eff): NDR 106.25G raw -> 400G (4x)/1200G (12x); XDR -> 800G (4x)/2400G (12x); GDR -> 1600G (4x)/4800G (12x)
  [PASS] 16-bit LID space: 0x0000 reserved, 0x0001..0xBFFF (1..49,151 = 2^15 + 2^14 - 1, ~48,000 nodes) unicast, 0xC000..0xFFFE (49,152..65,534) multicast, 0xFFFF (65,535) permissive
  [PASS] LMC math: LMC=0 at Base LID 913 (0x391) -> 1 LID (913); LMC=2 at Base LID 12 -> 4 LIDs (12..15, aligned); LMC=3 at Base LID 16 -> 8 LIDs (16..23)
  [PASS] 64-bit GUID and 128-bit GID: fe80::/64 link-local (fe80:0000:0000:0000:08c0:eb03:00f1:a2c3), fec0::/64 site-local, 0xff multicast
  [PASS] Directed-Route SMP (3 hops): forward D=0 increments hop_pointer 0->3 and records return_path (0, 1, 7, 3); reply D=1 decrements hop_pointer 3->0
  [PASS] P_Key rules (15-bit ID + 0x8000 full-member bit): 0xffff<->0x7fff ALLOWED; 0x8021<->0x8035 PARTITION_ID_MISMATCH; 0x8021<->0x0021 ALLOWED; 0x0021<->0x0021 LIMITED_TO_LIMITED_DENIED
  [PASS] IPoIB: 20-byte hardware address (1B flags + 3B QPN + 16B GID vs 6B Ethernet MAC), datagram max MTU 4 KB (4096) vs connected max MTU 64 KB (65536), ibnet 10.149.0.0/16
  [PASS] IB frame format: LRH(8B)+BTH(12B)+ICRC(4B)+VCRC(2B) = 26B base overhead (99.3692% eff at 4096B); +RETH(16B)=42B (98.985% eff); +GRH(40B)=82B (98.0373% eff)
  [PASS] IB QoS and CBFC: 16 VLs (VL0..VL14 data + VL15 SMP), 64B credit unit; 4,122B frame needs ceil(4122/64)=65 credits (100 credits -> TX OK, 35 rem; 50 credits -> stall)
  [PASS] NVMe-oF and IB storage constants: RDMA_PRTYPE 02 (IB), 04 (RoCEv2), 05 (iWARP); TCP 8009 discovery, UDP 4420 CM, UDP 4791 RoCEv2; ~300 ns IB switch latency
  [PASS] ibv_devinfo -v capabilities (MT4129, FW 28.39.2048, vendor 0x02c9): max_qp=262,144, max_qp_wr=32,768, max_sge=30, max_cq=16,777,216, max_cqe=4,194,303, active_mtu=4096
  [PASS] Scenario 1 (mlx5_2 LinkUp + Initializing + Base lid 0 + SM lid 0): diagnoses SM_CONTROL_PLANE_UNINITIALIZED_NO_LID
  [PASS] Scenario 2 (Active at Rate 100 vs 400 design): 1x NDR = 100.0 Gbps (25% of 4x 400G) -> DEGRADED_LANE_WIDTH_OR_SPEED
  [PASS] ib_write_bw (2,097,152 B = 2 MiB): uncongested 399.82 peak / 398.71 avg (0.28% spread, 237,000 iters, 0.0238 Mpps) vs congested 399.71 peak / 241.06 avg (39.69% drop, 144,000 iters, 0.0144 Mpps)
  [PASS] Scenario 3 perfquery PortXmitWait: port 3 (184,320 ticks, 0 symbol errors) -> CREDIT_BACKPRESSURE_CONGESTION_TREE vs port 7 (41 ticks) -> HEALTHY_ACTIVE_PATH
  [PASS] Scenario 4 CQE cascade: wr_id=1042 SUCCESS -> wr_id=1043 IBV_WC_RETRY_EXC_ERR (0x81) -> wr_id=1044..1046 IBV_WC_WR_FLUSH_ERR diagnoses VERBS_TRANSPORT_ERROR_IBV_WC_RETRY_EXC_ERR
  [PASS] Scenario 1 diagnostic ladder: Active port with P_Key mismatch (0x8021 vs 0x8035) -> PKEY_PARTITION_OR_MEMBERSHIP_MISMATCH
  [PASS] smpquery/saquery LID 914 (n51001 HCA-1): partition_cap 0x80 = 128 P_Keys, device_id 0x1011 = 4113 (MT4113 Connect-IB), vendor_id 0x2C9
  [PASS] mlxlink -d mlx5_1 telemetry: Speed mask 0x0000003f (6 speeds: SDR,DDR,QDR,FDR10,FDR,EDR), 850 nm VCSEL, 10 m, 2.5 W, 38 C in [-10..80], 3255.2 mV in [3100..3500], 6.750 mA in [5.492..8.5]
  [PASS] Edge-case validation: classify_lid rejects LID > 65535 and compute_lmc_lid_range rejects reserved LID 0
  [PASS] Edge-case validation: P_Key with zero 15-bit Partition ID (0x0000 or 0x8000) is rejected as INVALID_ZERO_PARTITION_ID
  [PASS] show_gids IPv4-mapped GID: 10.1.2.3 encodes as 0x0a010203 -> 0000:0000:0000:0000:0000:ffff:0a01:0203
  [PASS] NDR lane-width scaling (1x, 2x, 4x, 8x, 12x): effective bandwidth scales 100.0, 200.0, 400.0, 800.0, 1200.0 Gbps
  [PASS] ibstat vs ibstatus LID conversion: Port 1 Base lid 913 (0x391), SM lid 43 (0x2b); Port 2 Base lid 1361 (0x551), SM lid 698 (0x2ba), Rate 56 Gb/s (4X FDR)
  [PASS] rc_pingpong QP RTR transition: local LID 0x000c (12), QPN 0x00012a (298), PSN 0x3a1f2e vs remote LID 0x0051 (81), QPN 0x0000e3 (227), PSN 0x0091ab; MTU 4096 > 2048 fails RTR
  [PASS] Provisioning check: 150 nodes (node001..node150) on ibnet 10.149.0.0/16 (head node 10.149.255.254, node001 10.149.0.1), MLX_num_vfs=16

Summary: 28 passed, 0 failed (total 28)
```

The summary should show zero failures. Any line that does not read `[PASS]` tells you which check to reread.

### Live cluster workflow on Nebius GPU or InfiniBand hosts `(untested here)`

On a live multi-node InfiniBand testbed, work through the four operational labs in order. The table lists each lab, the evidence bundle it writes to, and the commands to run. Keep the bundle names, because each lab compares its evidence with the earlier ones.

A testbed run should follow the same order as the labs. Capture the inventory first, benchmark second, read the counters third, and inject the fault last. Keeping that order makes each result a clean baseline for the next step.

| Lab module | Evidence bundle folder | Commands to execute `(untested here)` |
|---|---|---|
| Lab 01: Inventory the fabric | `volume08-lab01` (archive with `tar -czf volume08-lab01-evidence.tar.gz volume08-lab01`, keyed by PortGUID) | Capture `ibv_devices`, `ibv_devinfo -v`, `ibstat`, `show_gids`, `lspci -nn \| grep -i -E 'infiniband\|network'`, `numactl --hardware`, `iblinkinfo`, and the active `sminfo` state. |
| Lab 02: Benchmark bandwidth and latency | `volume08-lab02` | Pin to the HCA's local NUMA domain (`numactl --cpunodebind=<node> --membind=<node> ib_write_lat -d mlx5_0 -i 1 -a` and `ib_write_bw -d mlx5_0 -i 1 --report_gbits -F --duration 10 <server>`). Test same-leaf, cross-leaf and bidirectional runs while you capture `perfquery` changes. Clean up with `pkill -f 'ib_.*_(lat\|bw)' \|\| true`. |
| Lab 03: Inspect subnet routing and counters | `volume08-lab03` | Record the `ibroute <switch-lid-or-guid>` forwarding entries. Compare `ibqueryerrors` and `perfquery` before and after a controlled load window, to match `PortXmitWait` with spine path use. |
| Lab 04: Troubleshoot a degraded path | `volume08-lab04` | Inject a safe, process-scoped, reversible fault, such as a remote NUMA binding (`numactl --cpunodebind=<remote-node> --membind=<remote-node>`) or a non-preferred rail selection. Prove which layer diverges first, restore the binding, and verify that the baseline comes back. |

Lab 01 captures the inventory, and you can compare it with the other labs later. Lab 04 injects a fault, proves which layer diverges, and checks that the baseline comes back. Running the faulty step on purpose is what turns a guess into evidence.

Keep the evidence bundles together with the cluster version they describe. A bundle from before a firmware change describes a different fabric. Comparing it with a bundle from after the change needs that context.

---

#### Common mistakes (part 6.27)

1. Treating an active port or a green cable light as proof that the link is healthy. A physical link that is up only proves that the electrical signal has locked. The port may still sit in the initializing state with a Base LID of zero. A logical state can also read active while a four-lane NDR port silently trains down to one lane at 100 gigabits per second. Check the physical state, the logical state, the negotiated rate, the lane width and the error-counter trends together.
2. Keying inventory or alerts on LIDs instead of PortGUIDs. This causes trouble after the first renumbering. LIDs are runtime forwarding addresses owned by the Subnet Manager. An SM restart, a cable swap or an LMC change can renumber LIDs across the subnet. Anchor the inventory on the persistent hardware PortGUID instead.
3. Hardcoding a GID table index across mixed or containerized nodes. This breaks in ways that are hard to spot. GID table indices depend on IPoIB, SR-IOV virtual functions and interface bring-up order. Select the GID by verified address context or subnet prefix, not by a blind integer index.
4. Forgetting the high membership bit in a 16-bit P_Key. Two compute nodes configured as limited members can still reach a full-member management or storage node. That hides the bug during basic health checks, while every compute-to-compute RDMA collective stays blocked.
5. Clearing fabric counters during an active incident. This destroys evidence. Resetting with `perfquery -R` removes the baseline you need to compute rate-of-change deltas. It also blinds other engineers and monitoring collectors that are investigating the same outage.
6. Chasing hundreds of flush completions instead of the first failing CQE. Once a Queue Pair hits a single transport failure, such as `IBV_WC_RETRY_EXC_ERR`, it moves to the error state. It then flushes every later queued Work Request with `IBV_WC_WR_FLUSH_ERR`. Only the first non-success CQE points to the root cause.

If you see one of these symptoms in production, check the failure table above first. Most of these mistakes show up as one of its failure modes.

---

### Exercises

Work through these in order. Use the functions named in each part to check your numbers. Each exercise has a situation, a few questions, and a code block with the inputs to use. The named functions come from the source lab code, which is not part of this book.

Some exercises ask for the same idea in two forms. Repeat the calculation in the second form to confirm that you understand it, rather than memorizing the answer from the first form.

Work each exercise on paper before you check the answer. The first attempt shows you which rule you still need to review. The check afterward tells you whether your reasoning held up.

1. Use `compute_ib_link_bandwidth` and the generation table in section 2.1 to answer the first question. State the raw lane rate for QDR through GDR. State the line encoding scheme for each one. State the exact encoding efficiency percentage. State the effective four-lane bandwidth. State the effective twelve-lane bandwidth.
   - Explain why `ibstat` displays fifty-six gigabits per second on an FDR port when its effective user data rate is lower.
   - Calculate the effective bandwidth of a four-lane NDR port that degrades to single-lane width.

2. Work out the 16-bit LID address space and the LMC multipath ranges.
   - State the exact hexadecimal and decimal boundaries of the four LID regions.
   - Derive why a single InfiniBand subnet is limited to 49,151 unicast ports and switches.
   - Using `compute_lmc_lid_range`, calculate the number of assigned LIDs for each case below.
   - Work out the exact LID list for each case.
   - Check whether low-bit alignment holds for each case.

```text
Case 1 : Base LID = 913 (0x391), LMC = 0
Case 2 : Base LID = 12,          LMC = 2
Case 3 : Base LID = 16,          LMC = 3
Case 4 : Base LID = 13,          LMC = 2
```

3. Format a Global Identifier and trace a directed-route SMP.
   - Construct the full GID string for the first PortGUID and prefix pair below.
   - State the routing scope for that GID, and then do the same for the second pair.
   - Explain how the multicast prefix and the IPv4-mapped GID shown below are used.
   - Trace `simulate_directed_route_smp` across the three uninitialized switches on VL15 for the port lists below.
   - Give the direction bit, the hop count, the hop pointer, the initial path, and the return path at the target.
   - Give the same values back at the Subnet Manager.

```text
Part A inputs : PortGUID 0x08c0eb0300f1a2c3 with 0xFE80::/64 vs PortGUID 0x00123456000073f0 with 0xFEC0::/64
                Multicast 0xFF00::/8 and IPv4-mapped 0000:0000:0000:0000:0000:ffff:0a01:0203 (10.1.2.3)
Part B inputs : egress_ports=[4, 11, 2], ingress_ports_on_switches=[1, 7, 3]
```

4. Work through the Partition Key membership matrix and decode a 20-byte IPoIB address.
   - Using `evaluate_pkey_communication`, determine whether communication is allowed for each pair in the block below.
   - State the exact hardware reason for each pair.
   - Explain why `ifconfig` fails on `ib0` while `ip addr` succeeds.
   - Decode the 20-byte IPoIB hardware address for the parameters below.
   - Compare datagram mode with connected mode in Base Command Manager.

```text
Part A P_Key pairs : 0xffff <-> 0x7fff | 0x8021 <-> 0x8035 | 0x8021 <-> 0x0021 | 0x0021 <-> 0x0021 | 0x0000 <-> 0x8000
Part B IPoIB inputs: flags = 0x80, QPN = 0x00012a, GID = fe80::08c0:eb03:00f1:a2c3
```

5. Work out the native frame overhead and the Virtual Lane credit math.
   - Using `compute_ib_frame_overhead` for a four-kilobyte payload, compute the framing overhead for an intra-subnet SEND.
   - Compute the total wire bytes and the payload efficiency for the same SEND.
   - Repeat both calculations for an intra-subnet RDMA_WRITE, and then for an inter-subnet routed RDMA_WRITE.
   - Using `evaluate_cbfc_vl_transmission`, calculate how many credits on VL1 are required to transmit a `4,122`-byte frame.
   - State how many buffer bytes 100 credits represent.
   - Explain what happens when the advertised credits equal 100, and then what happens when they equal 50.

6. Triage the four production observations in the block below. For each one, diagnose the exact root cause and name the next command.

```text
Case A: mlx5_2 shows Physical state: LinkUp, Rate: 400, State: Initializing, Base lid: 0, SM lid: 0.
Case B: ib_write_bw (2 MiB) shows BW peak = 399.71 Gb/sec but BW average = 241.06 Gb/sec (MsgRate = 0.0144 Mpps), while perfquery <sw-lid> 3 shows SymbolErrorCounter: 0, LinkDownedCounter: 0, and PortXmitWait: 184320 (vs 41 on port 7).
Case C: smpquery nodedesc 914 returns n51001 HCA-1, whereas saquery 914 returns a stale hostname or times out.
Case D: ./rc_pingpong -d mlx5_0 -g 0 prints Failed to modify QP to RTR, while another node pair logs wr_id=1042 IBV_WC_SUCCESS, wr_id=1043 IBV_WC_RETRY_EXC_ERR (vendor_err=0x81), and wr_id=1044..1046 IBV_WC_WR_FLUSH_ERR.
```

If you are short on time, Exercise 6 ties the chapter's failure modes together. Start there, and then return to the other exercises for the numbers.

---

### Interview angles

Interviewers often start with a symptom that looks healthy, such as a green light or a passing ping. The useful answers name the state that the symptom does not cover. Then they say which counter or command would reveal it.

Use these as practice. Each strong answer names the mechanism you need to be able to explain. You can check your reasoning against the sections above.

1. "A port's physical light is solid green and `ibstat` shows physical link up at four hundred gigabits per second, yet no RDMA or IPoIB traffic can use it. Why?"
   - Strong answer: Lane negotiation and Subnet Manager admission are two separate steps. Right after the port reaches `LinkUp`, it sits in the initializing state with a Base LID and SM LID of zero. Only VL15 Subnet Management Packets pass in that state. The port stays there until an active master Subnet Manager discovers it, assigns a unicast LID, programs the switch Linear Forwarding Tables, and moves the logical state to active. Until then, application Queue Pairs cannot transmit.
2. "Why should cluster inventories anchor on GUIDs instead of LIDs, and why can two nodes with the same P_Key partition number still fail to communicate?"
   - Strong answer: A PortGUID is a 64-bit hardware identity burned into adapter firmware, so it stays put. A LID is a 16-bit runtime address. The Subnet Manager can reassign it after a sweep or an LMC change, so it is a poor key for inventory. In a P_Key, the lower fifteen bits hold the Partition ID, and bit fifteen is the full-membership flag. Two limited members of the same partition can both reach a full member. Packets sent directly between those two limited members, however, are silently dropped by hardware.
3. "How does InfiniBand's lossless flow control differ from Ethernet's PFC, and how do you prove congestion on a lossless InfiniBand link when packet drops and symbol errors are zero?"
   - Strong answer: Ethernet PFC is reactive. It pauses traffic after a receive buffer crosses a threshold, and it needs headroom buffers for the data still in flight on the cable. InfiniBand Credit-Based Flow Control is proactive. It grants credits link by link across fifteen data Virtual Lanes, and each credit stands for 64 bytes of downstream receive buffer. A port never transmits without credits. So congestion shows up as rising `PortXmitWait` ticks in `perfquery`, and as a sharp gap between average and peak bandwidth in `ib_write_bw`.
4. "How does the Subnet Manager configure a brand-new switch fabric when no switch has a forwarding table and every port has a LID of zero?"
   - Strong answer: The Subnet Manager sends directed-route Subnet Management Packets to the Permissive LID on Virtual Lane fifteen. An outbound request carries an explicit array of switch egress port numbers. Its hop pointer increases at each hop, and each switch records the arrival port in a return path array. The target flips the direction bit to one. The reply then follows the recorded return path, and each switch decrements the hop pointer until it reaches zero.

---

### Checkpoint questions (part 6.27)

<details>
<summary>**1. Why does network tail latency and jitter matter more for distributed AI training than average throughput?**</summary>

Collectives such as AllReduce, AllGather and ReduceScatter make every rank wait at each step barrier. No rank can move on until the slowest transfer finishes. One delayed path, or one short credit stall, therefore holds back the whole GPU group.
</details>

<details>
<summary>**2. What are the raw lane rates, line encodings, and effective 4x and 12x bandwidths for SDR, DDR, QDR, FDR10, FDR, EDR, HDR, NDR, XDR, and GDR?**</summary>

Each row gives the raw lane rate first, then the effective 4x and 12x bandwidth. The first group uses 8b/10b encoding.

```text
8b/10b (80.0% eff)   : SDR 2.5G raw -> 8G (4x), 24G (12x) | DDR 5.0G raw -> 16G (4x), 48G (12x) | QDR 10.0G raw -> 32G (4x), 96G (12x)
64b/66b (96.97% eff) : FDR10 10.3125G raw -> 40G (4x), 120G (12x) | FDR 14.0625G raw (56G raw 4x) -> 54.4G (4x), 163.2G (12x)
                       EDR 25.78125G raw -> 100G (4x), 300G (12x) | HDR 53.125G raw -> 200G (4x), 600G (12x)
256b/257b (99.61% eff): NDR 106.25G raw -> 400G (4x), 1,200G (12x) | XDR 200G eff lane -> 800G (4x), 2,400G (12x) | GDR 400G eff lane -> 1,600G (4x), 4,800G (12x)
```
</details>

<details>
<summary>**3. What is the difference between Physical state LinkUp and logical State Active in ibstat?**</summary>

`LinkUp` in physical state means the lanes finished electrical or optical training, passing through polling, configuration and link up. `Active` in logical state means the Subnet Manager has discovered the port, assigned a Base LID, programmed the switch forwarding tables and enabled data traffic. The logical state moves through down, initialize, armed and active on the way. In the initialize state, only VL15 SMPs can pass.
</details>

<details>
<summary>**4. How do NodeGUID, PortGUID, and SystemImage GUID differ across HCAs and switches?**</summary>

All three are 64-bit identifiers that the manufacturer assigns. Every HCA has one NodeGUID. It also has a distinct PortGUID for each physical port, and a SystemImage GUID for each independent adapter firmware instance. A switch has one NodeGUID and uses the same PortGUID on all its switch ports, managed through virtual Port 0. In a modular director chassis, every elementary switch chip shares one SystemImage GUID.
</details>

<details>
<summary>**5. How is the 16-bit LID space partitioned, and why is a single InfiniBand subnet limited to 49,151 unicast devices?**</summary>

The LID space splits into four regions, shown below.

```text
0x0000 (0)                  : Reserved
0x0001..0xBFFF (1..49,151)  : Unicast LIDs (2^15 + 2^14 - 1 = 32,768 + 16,383 = 49,151 ports/switches, ~48,000 end nodes)
0xC000..0xFFFE (49,152..65,534): Multicast LIDs (16,383 groups)
0xFFFF (65,535)             : Permissive LID for directed-route SMPs
```
</details>

<details>
<summary>**6. How does LID Mask Control assign multiple LIDs to a single port, and what alignment rule applies to Base LID?**</summary>

With an LMC value from zero to seven, the lower LMC bits of Base LID must be zero. The port receives 2 to the power of LMC consecutive LIDs, from Base LID through Base LID plus 2 to the power of LMC, minus 1. A Base LID of twelve with an LMC of two therefore gives four LIDs, from twelve through fifteen. Those four LIDs enable multipath routing across parallel switch paths.
</details>

<details>
<summary>**7. How is a 128-bit GID structured, and what are the scopes of the link-local, site-local, and multicast prefixes?**</summary>

A GID is a standard IPv6 address. Its lower 64 bits hold the PortGUID, and its upper 64 bits hold the GID prefix. The prefix `0xFE80::/64` is the mandatory link-local scope, and it never crosses routers. The prefix `0xFEC0::/64` is the site-local scope, which routers can carry within a site. The prefix `0xFF00::/8` marks multicast.
</details>

<details>
<summary>**8. How does a directed-route Subnet Management Packet traverse switches before LIDs and forwarding tables exist?**</summary>

Sent on VL15 with the Permissive LID, an outbound SMP carries three things: an initial path array of switch egress port numbers, a hop count and a hop pointer. At each hop, the switch sends the packet out the port that the initial path names at the hop pointer. It records the arrival port in the return path array, then increments the hop pointer. The target flips the direction bit to one. The switches then send the reply back along the return path, decrementing the hop pointer to zero.
</details>

<details>
<summary>**9. How is a 16-bit Partition Key encoded, and why can full and limited members talk while two limited ports cannot communicate?**</summary>

Bits zero through fourteen hold the 15-bit Partition ID. Bit fifteen, `0x8000`, is the membership bit. A one means Full Member, and a zero means Limited Member. Hardware needs matching Partition IDs and at least one Full Member. So `0x8021` to `0x0021` is allowed. By contrast, `0x0021` to `0x0021` is silently dropped.
</details>

<details>
<summary>**10. What are the sections and byte lengths of a native InfiniBand data frame?**</summary>

Think of the frame as a stack, with the mandatory headers first.

```text
LRH  (8 B, mandatory) : VL, SL, D-LID, S-LID, packet length
GRH  (40 B, optional) : IPv6-format Src GID and Dst GID for inter-subnet routing
BTH  (12 B, mandatory): RDMA Opcode, P_Key, 24-bit Dest QP, 24-bit PSN
RETH (16 B, optional) : 64-bit VA, 32-bit R_Key, 32-bit DMA Length
Payload               : Up to 4,096 B (active_mtu)
ICRC (4 B) + VCRC (2 B): 26 B base framing overhead (42 B with RETH, 82 B with GRH + RETH)
```
</details>

<details>
<summary>**11. How many Virtual Lanes does InfiniBand support, what is VL15, and how big is one Credit-Based Flow Control credit?**</summary>

InfiniBand has sixteen Virtual Lanes, numbered VL0 through VL15. VL0 through VL14 carry user, storage and AI traffic, which the Service Levels map onto them. VL15 belongs only to Subnet Management Packets. Each CBFC credit stands for sixty-four bytes of downstream per-VL receive buffer space.
</details>

<details>
<summary>**12. How many 64-byte CBFC credits are required to transmit a 4,122-byte intra-subnet InfiniBand packet on VL1?**</summary>

Suppose a 4,122-byte frame needs to cross VL1. Divide the frame size by 64, then round up, and you get 65 credits.

```text
Credits Required = ceil(4,122 / 64) = 65 credits (65 * 64 = 4,160 bytes reserved)
100 advertised credits (6,400 B) -> transmits immediately, leaving 35 credits
50 advertised credits  (3,200 B) -> stalls transmission and increments PortXmitWait
```
</details>

<details>
<summary>**13. Why is an IPoIB link-layer hardware address 20 bytes long, what are its three fields, and why does ifconfig fail on it?**</summary>

An IPoIB hardware address is twenty bytes because it joins three parts: one byte of capability flags, three bytes for the 24-bit Queue Pair Number, and sixteen bytes for the Port GID. Legacy `ifconfig` assumes a six-byte Ethernet MAC address, so it truncates the twenty-byte address. Modern `ip addr` and `ip link` show all twenty bytes.
</details>

<details>
<summary>**14. How do IPoIB Datagram Mode and Connected Mode differ in transport type, maximum MTU, and cluster scalability?**</summary>

Datagram mode uses Unreliable Datagram Queue Pairs and supports an MTU up to four kilobytes. Its Queue Pair state stays at order O(1), because one UD QP talks to all peers. Connected mode opens a dedicated connected Queue Pair per peer and supports an MTU up to sixty-four kilobytes. The price is Queue Pair memory that grows at order N squared, in exchange for higher single-stream TCP throughput.
</details>

<details>
<summary>**15. What are the states in the RDMA Queue Pair state machine, and what causes Failed to modify QP to RTR?**</summary>

A Queue Pair moves through reset, init, ready to receive, ready to send, send queue drain and error. The init-to-RTR step binds the remote path attributes: LID or GID, QPN, starting PSN, SL and path MTU. If you request a four-kilobyte path MTU, but the peer port's `active_mtu` in `ibv_devinfo -v` is two kilobytes, the verbs provider rejects the RTR transition.
</details>

<details>
<summary>**16. In a Completion Queue poll showing wr_id 1042 SUCCESS, wr_id 1043 RETRY_EXC_ERR, and wr_id 1044..1046 WR_FLUSH_ERR, which entry is the root cause?**</summary>

The root cause is Work Request `wr_id=1043`, which returned `IBV_WC_RETRY_EXC_ERR`. The HCA used up its transport retry limit while it waited for an acknowledgment from the remote peer. Once that request fails, the Queue Pair moves to the error state. It then flushes every later queued Work Request with `IBV_WC_WR_FLUSH_ERR`.
</details>

<details>
<summary>**17. What is the difference between smpquery and saquery, and what does a discrepancy between them prove?**</summary>

`smpquery` sends a direct VL15 Subnet Management Packet to the target node, so the answer comes live from the node's own HCA. `saquery` reads the cached Subnet Administration database on the Subnet Manager. If `smpquery` succeeds while `saquery` fails or returns different node records, the Subnet Manager is stalled, unreachable or holding stale sweep data.
</details>

<details>
<summary>**18. How do you distinguish a physical layer or cable error from lossless credit backpressure using perfquery and mlxlink?**</summary>

A physical or cable fault shows rising symbol error, link down or link recovery counters in `perfquery`. It also shows high raw BER or out-of-spec optical power in `mlxlink`. Credit backpressure looks different. Symbol errors stay at zero, while `perfquery` reports a large `PortXmitWait` delta. That delta shows the port waited for downstream 64-byte CBFC credits.
</details>

<details>
<summary>**19. In ibstat vs ibstatus, why does Port 1 show Base lid 913 and SM lid 43 in ibstat but 0x391 and 0x2b in ibstatus?**</summary>

The two tools print the same numbers in different bases.

```text
They are the exact same numbers printed in different bases:
Port 1 : Base lid 913 (decimal in ibstat) == 0x391 (hex in ibstatus) | SM lid 43  == 0x2b
Port 2 : Base lid 1361 (decimal in ibstat) == 0x551 (hex in ibstatus) | SM lid 698 == 0x2ba
```
</details>

<details>
<summary>**20. How does NVMe-o-RDMA discovery identify InfiniBand versus RoCEv2 and iWARP, and how does HPE Slingshot differ from InfiniBand?**</summary>

During NVMe-oF discovery over TCP port `8009`, the controller exchanges `RDMA_PRTYPE` values. The value `02` means InfiniBand, `04` means RoCEv2, and `05` means iWARP. HPE Slingshot is an HPC interconnect. It uses a centralized Fabric Manager and dragonfly topologies, and it stays Ethernet compatible. You reach it through the `libfabric` abstraction layer, not through raw InfiniBand verbs.
</details>

---

## 6.28 InfiniBand diagnostics, UFM and operations

### Basics before you start

In simple words, this part teaches you how to find out whether an InfiniBand fabric is healthy, and how to prove where a problem sits. A fabric is the whole network made of adapters, cables, switches and the software that controls them. Diagnosis means reading the fabric's own records, called counters and states, and comparing them with a healthy baseline.

Some terms come up often in this part.

- Counter. A number that the hardware keeps for one event type, such as a symbol error. Counters only go up until someone clears them.
- Symbol error. A bit-level error on a lane. A small number is normal. A fast-rising number is a warning.
- Link down counter. A count of how many times a link dropped.
- Link error recovery counter. A count of how many times a link tried to retrain itself after a fault.
- PortXmitWait. A counter that grows each time a port wants to send and must wait for credits.
- Baseline. A record of healthy values, taken while the fabric was working well. You compare every later reading with it.
- Bit error rate, or BER. The share of bits that arrive damaged. A rising BER means the signal path is getting worse.
- Forward error correction, or FEC. Extra coding that repairs small bit errors before the software sees them.
- Optical transceiver. The small module that turns electrical signals into light and back again. Its digital optical monitoring, or DOM, data includes temperature, voltage, bias current and optical power.
- Unified Fabric Manager, or UFM. NVIDIA's central software for managing, monitoring and alerting on an InfiniBand fabric.
- Mellanox Firmware Tools, or MFT. A set of tools that talk to the adapter firmware. Its `mst` and `mlxlink` commands are used in this part.

A tiny example: a port shows `State: Active` today. But its `SymbolErrorCounter` rose from 4 to 890 in four days. The port is up, but it is getting worse. Only the counter trend shows that.

In this part you learn to check the fabric from the bottom up, to read counters as trends and not as totals, and to use UFM for central alarms. You also learn the order of steps that keeps the evidence safe during an incident.

### Why this matters for AI infrastructure

Picture a training job that stays green on every reachability dashboard, yet slows a little more each day. An InfiniBand fabric can behave exactly like that, and the erosion is hard to see. Every rank in a collective barrier waits for the slowest link in the cluster. A barrier is the point where every rank stops until all of them have arrived, so one slow link holds up the whole group. When one cable negotiates down to a single lane, or starts piling up physical bit errors, the stalls spread across thousands of GPUs. If you only check whether a port is up, or you keep tuning collective timeout variables, you can lose hours while the real link keeps degrading. The dashboard is not lying. It answers a much smaller question than the one you need answered.

Think of the dashboard as a smoke detector that senses only one kind of smoke. It stays quiet during many real fires, and its silence does not prove the building is safe. The fabric has many more failure modes than a port-state check can see. A green port tells you that one door is locked. It does not tell you that the building is secure.

Three production incidents show why shallow checks fail at cluster scale. In the first, every port reported active status, yet step times varied widely because one cable had trained at reduced width. In the second, multi-day throughput declined while a switch port's physical symbol errors grew faster and faster. In the third, engineers spent hours raising collective timeouts while a narrow, error-prone link corrupted RDMA retries underneath. Each one looked healthy from the top of the stack, and each one was obvious from the bottom.

That pattern is the reason this part starts at the bottom of the stack. The physical layer carries evidence that the higher layers cannot show. That evidence is cheap to read once you know the counter names. An engineer who can read it can often end a long investigation much sooner.

The table below sets out each incident as a surface symptom, the root cause in the fabric, and the telemetry that exposed it.

| Production incident | Surface symptom | Underlying fabric root cause | Key telemetry numbers |
|---|---|---|---|
| 1. Multi-rack step variance | Every port reported `State: Active` and `Physical state: LinkUp`, yet step times varied by `> 20%` across `128` GPU nodes | A replacement cable negotiated down from `4x` to `1x` width. Adaptive Routing was misconfigured on the active SL. Ranks were bound to remote NUMA HCAs. | `128` nodes, `> 20%` step-time variance, `4x -> 1x` width (`400 Gbps -> 100 Gbps`) |
| 2. The fabric failed slowly | Multi-day training throughput declined steadily, while every switch and HCA link stayed `State: Active` | Switch port `12` suffered accelerating physical symbol errors and repeated link downs before a hard failure | `SymbolErrorCounter`: day 1 at `4`, day 4 at `890` (`+886`, `295.33` per day), day 7 at `41,200` (`+40,310`, `13,436.67` per day, a `45.5x` acceleration). `LinkDownedCounter`: `0`, then `3`, then `11`. |
| 3. The NCCL timeout that was not an NCCL problem | Engineers repeatedly raised `NCCL` timeout variables while multi-node jobs hung and aborted | An `Active` port running at `1x` width, with rising physical symbol errors, triggered RDMA transport timeouts | `1x` against `4x` negotiated width (`25%` bandwidth), plus rising `SymbolErrorCounter` and `LinkErrorRecoveryCounter` changes |

Read each row from left to right, from the symptom to the root cause and the numbers that prove it. The first column is what the application team reported. The second is what the fabric was actually doing. The last column is the evidence that connects the two.

Operating a production AI fabric takes two capabilities that work together. First, you need to know the low-level diagnostic tools. These come from the OpenFabrics Enterprise Distribution, usually called OFED. OFED is the driver and utility package for RDMA hardware. The `rdma-core` package is the userspace library for RDMA verbs. Mellanox Firmware Tools, or MFT, talk to the adapter firmware. You must know which tool reads local host state, which one crawls the subnet, and which one reads hardware error counters or optical power. Second, you need central fabric management through NVIDIA Unified Fabric Manager. You also need a strict seven-gate, bottom-up troubleshooting workflow. That workflow stops at the lowest layer that is not yet proven. It preserves counter evidence before any port reset. Treat a green port as the start of your investigation, not the end of it.

In practice, a green port should move your attention down to the counters and the optics, not up to the application. The application team is usually right that something is slow. The fabric is usually where the slowness starts.

### Prerequisites and outcomes

This part builds on the basics from the previous part of this chapter. Know what RDMA verbs, Queue Pairs and Completion Queues are. Know the InfiniBand link speeds, the addressing types, partition keys and credit flow control. A partition key, or P_Key, is the tag that groups ports into a tenant partition. The previous part explains these terms in detail. You should also know what the Subnet Manager routing engines do, and what Adaptive Routing and congestion control do. Adaptive Routing lets switches pick less busy paths. Congestion control slows senders when a path is full.

The part starts by separating the observability layers. Then it tells apart state, cumulative counters, and rates of change. It lays out the toolkit of core utilities and shows how to read the counter families and the optical telemetry. Next it covers the UFM tiers, the high-availability rules and the SuperPOD sizing numbers. A SuperPOD is NVIDIA's large reference cluster design. The part closes with the seven-gate method, the percentile check, the evidence bundle and the post-repair checklist. Each section ends with a short set of commands or checks, so you can practice the method as you read.

Along the way you will meet the counter and optics commands, `perfquery`, `ibqueryerrors`, `mst`, `mlxlink`, `smpquery`, `saquery` and `ibportstate`. Each one comes with the mode that makes it safe to run.

If you have access to a test fabric, run each command as you reach it. If you do not, read the output blocks slowly and predict the values before you look. Prediction is a good test of understanding, because a wrong guess shows you exactly which idea is still unclear.

---

### 1. InfiniBand observability layers: state, counters, rates, and inventory context

Think of a fabric as a stack of layers, where each layer depends on the one below it. A problem in a lower layer can look like a problem in a higher one. This section explains how to walk that stack from the bottom. It shows how to read the data each layer gives you, and why identifiers matter as much as the numbers themselves.

#### 1.1 The six-layer observability stack and why "port Active" is never enough

Picture a Friday afternoon when a team notices that a large job is running about a fifth slower than it did last week. The port dashboard is green everywhere. A simple up-or-down port check misses the failures that hurt most AI clusters. A four-lane cable that trains down to one lane still shows an active link, but it has lost three quarters of its bandwidth. A transceiver with a rising pre-FEC bit error rate looks green on basic dashboards too. So does a switch with imbalanced static routes. Pre-FEC means the error rate measured before the error correction repairs the bits. Production observability has to connect six layers, from physical inventory up to distributed collectives. Each layer needs an explicit baseline check, so you can prove it is not the source of performance drift.

A baseline is the set of values you recorded while the fabric was healthy. Without it, every reading is just a number with no reference point. With it, a single comparison can clear a layer in seconds. That is how the walk up the stack stays fast.

The diagram shows how the layers link together, and where a walk from the bottom up would stop.

```mermaid
flowchart TB
    L1["1. Asset & Cable Inventory<br/>(64b GUID, Rack, Rail, FW)"] -->|"Maps alert to physical<br/>cage, peer & cable"| L2["2. Subnet Control Plane<br/>(OpenSM / UFM, Sweeps, LIDs)"]
    L2 -->|"sminfo: 1 Master (state 3),<br/>fresh sweep, valid LID"| L3["3. Physical & Link Layer<br/>(Speed, Width, BER, Credits)"]
    L3 -->|"ibstat/iblinkinfo/mlxlink:<br/>4x rate, 0 error delta"| L4["4. Fabric Routing & QoS<br/>(LFT, AR_group, VL, P_Key)"]
    L4 -->|"ibroute/perfquery: balanced<br/>XmitData, low PortXmitWait"| L5["5. RDMA Verbs Transport<br/>(QP, CQ, MR, Retries, OOO)"]
    L5 -->|"CQE == SUCCESS, ib_write_lat<br/>p99/p99.9 within baseline"| L6["6. GPUDirect & Collectives<br/>(NUMA/PCIe, SHARP, NCCL)"]
    Slow["Symptom: Training Throughput<br/>Declines Over Days"] --> Walk{"Walk Bottom-Up:<br/>First Layer Deviating<br/>From Baseline?"}
    Walk -->|"L3: SymbolError rate<br/>accelerating 45.5x"| FixL3["Physical Degradation:<br/>Fence Port & Replace Cable"]
    Walk -->|"L4: PortXmitData 20:1 or<br/>PortXmitWait climbing"| FixL4["Route Imbalance or Congestion:<br/>Check AR/CC & Placement"]
    Walk -->|"L1-L6 all match baseline"| FixApp["Outside Fabric:<br/>Storage, CPU Loader, or Model"]
```

Walk the diagram from layer 1 upward. The first layer that deviates from its baseline is where you stop and fix things. A walk from the top would start with the application, and every symptom would look like a software problem. Starting at the bottom makes each layer prove itself before the next one is trusted.

A useful picture is a building inspection. The inspector checks the foundation before the walls, and the walls before the wiring. Nobody signs off on the wiring while the foundation is cracked, even if the wiring itself looks new.

The table lists, for each layer, its identifiers, how you verify its baseline, and what a divergence proves.

| Observability layer | Primary identifiers and objects | Baseline health verification | What divergence proves |
|---|---|---|---|
| 1. Asset and topology inventory | `64`-bit `NodeGUID`, `PortGUID`, `SystemImage GUID`, cable serial (`MT2135FT12345`), rack and U position, rail index (`0..7`), HCA and switch firmware (`28.39.2048`) | The discovered `ibnetdiscover` or `iblinkinfo` graph matches the source-of-truth bill of materials (`BOM`) | A missing device, a rail cable swapped after maintenance, or unapproved firmware drift |
| 2. Subnet control plane | Master and standby SM (`OpenSM` or `UFM`), `Base LID` (`1..49,151`), `LMC` (`2` to the power of LMC), `GID` (`0xFE80::/64`, `0xFEC0::/64`), `P_Key` tables, `Trap 128` sweeps | `sminfo` reports one authoritative `SMINFO_MASTER` (`state 3`, `priority 15`) with a climbing `activity count`. `smpquery` matches `saquery`. | A port stuck in `State: Initializing` (`Base lid: 0`), split SM authority, a stale SA database, or a heavy sweep storm |
| 3. Physical and link layer | SERDES lanes (`4x`, `12x`), line coding (`8b/10b`, `64b/66b`, `256b/257b`), optical `Rx` and `Tx` power in dBm, `SymbolErrorCounter`, `LinkDownedCounter`, `64`-byte `CBFC` credits (`VL0..VL15`) | Negotiated speed (from `SDR` `8G` to `NDR` `400G`, `XDR` `800G` and `GDR` `1600G`) and width (`4x`) match the design. Error counter changes are `0`. | Degraded fiber or transceiver (a `45.5x` error-rate acceleration), a `1x` width fallback (`25%` bandwidth), or link flaps |
| 4. Fabric routing and congestion | Switch virtual `Port 0`, `LFT` (`ibroute`), `AR_group`, `PortXmitData` and `PortRcvData` (in `4`-octet words), `PortXmitWait`, `PortXmitDiscards`, `FECN` and `BECN` | Traffic is spread evenly across sibling spine uplinks. The `PortXmitWait` gradient is low. The `PortXmitDiscards` change is `0`. | A static `LFT` uplink collision (`20:1`), a `2:1` leaf oversubscription cut, or an `N:1` destination congestion tree |
| 5. RDMA transport (verbs) | Protection Domains (`PD`), Memory Regions (`MR`), Queue Pairs (`QP`, `max_qp: 262144`), Completion Queues (`CQ`), and `RNR` NAK and timeout retries | `ib_write_bw` average tracks the peak. `ib_write_lat` `99%` (`1.71 µs`) and `99.9%` (`1.98 µs`) percentiles match the baseline. `CQE == IBV_WC_SUCCESS`. | `Failed to modify QP to RTR` (an MTU, P_Key or GID mismatch), `IBV_WC_RETRY_EXC_ERR` (`0x81`), or a `2.91x` `p99.9` tail stall (`5.77 µs`) |
| 6. GPUDirect and collectives | PCIe root complex, NUMA affinity (`numactl`), `nvidia-peermem` or `DMA-BUF`, `IPoIB` (`ib0`, `20`-byte address, `4 KB` datagram against `64 KB` connected), `SHARP`, `NCCL` | `nvidia-smi topo -m` shows `PIX` or `NODE` GPU-to-HCA affinity. Multi-node `AllReduce` bus bandwidth scales within the baseline. | A cross-socket NUMA hairpin (`NUMA 1` against `NUMA 0`), a silent host-staged buffer copy, or a single-rank compute straggler |

Check the rows in order, because a fault in a lower layer can hide behind the symptoms of a higher one. A slow collective often looks like a routing problem at layer 4. The cause can turn out to be a degraded cable at layer 3. The table gives you the question to ask at each level, so you do not have to guess where to start.

Each row of the table is a question you can answer with one or two commands. Asking the questions in order keeps the investigation short. A lower layer that is clean removes a whole branch of possible causes at once.

#### 1.2 State versus cumulative counters versus rates of change

Picture an engineer staring at a port counter during a slowdown. The counter reads a very large number, and the engineer assumes it is the cause. A big total can be old news. Swapping a cable because of an old total wastes a maintenance window, and it leaves the real failing link in place. The opposite mistake is just as costly. A small error count that climbs fast can mean a dying transceiver, and that transceiver can stall the whole job. You need to separate three telemetry primitives: instantaneous state, cumulative counters, and rates of change over time.

State is the condition of a port at one instant. It covers the physical link state, the logical port state, the negotiated link rate, the lane width, the assigned Local ID and the routing table entries. A snapshot is a reading of state at one moment, so it answers a question about now. Cumulative counters are hardware registers that only go up. Each port's Performance Management Agent keeps them. The agent is the part of the device that counts. The counters accumulate since the last reboot or explicit clear. A non-zero total proves only that something happened at some point. Rates and deltas measure change across an observation window, written as t1 minus t0. They show whether a fault is active right now.

A delta is simple to compute. Read the counter, wait for a fixed time, read it again, and subtract. The difference tells you how many errors happened in that window. Dividing by the window length gives a rate. A rate that rises from one window to the next is the sign of a fault that is getting worse.

The table compares the three primitives, with an example for each.

| Telemetry primitive | Form | Example fields and values | Operational meaning |
|---|---|---|---|
| 1. State | Instantaneous snapshot, S(t) | `Physical state`: `LinkUp`, `Polling`, `Disabled`, `Recovery`. `State`: `Active`, `Initialize`, `Armed`, `Down`. `Rate`: `56` (`4x FDR`), `100` (`4x EDR`), `200` (`4x HDR`), `400` (`4x NDR`), `800` (`4x XDR`), `1600` (`4x GDR`). `Width`: `4x` or `1x`. `Base lid`: `1..49,151`. | Proves whether physical training and Subnet Manager admission succeeded right now |
| 2. Cumulative counter | Monotonic register, C(t), since the last reset (`Time Since Last Clear [Min]: 12824.8`) | `SymbolErrorCounter`, `LinkErrorRecoveryCounter`, `LinkDownedCounter`, `PortRcvErrors`, `PortXmitDiscards`, `PortXmitWait`, `PortXmitData`, `PortRcvData` | Proves that an event occurred at some point in the past. A raw total alone cannot prove an active fault. |
| 3. Rate and acceleration | Change, C(t1) minus C(t0). Rate is that change divided by the window length. Acceleration is the ratio of consecutive rates. | Scenario A (`port 9` over `300 s`): `12,034` to `12,034`, a change of `0`. Scenario B (`port 12` over `6` days): `4` to `890` (`+886`, `295.33` per day), then `41,200` (`+40,310`, `13,436.67` per day, a `45.5x` acceleration). | Proves whether physical degradation or credit backpressure is actively happening, and whether it is speeding up |

Only the rate tells you whether the problem is still happening.

Picture a water tank that has been filling for a year. The total tells you how much water has ever come in. The flow rate tells you whether the tank is overflowing right now. Engineers who alert on totals are watching the history of the tank. The flow rate is what protects the floor. A total can only tell you that something happened once. A delta tells you that it is happening during the window you watched.

Consider two real production counter stories. They look identical to a naive non-zero alert rule, yet they need opposite actions.

```text
# Scenario A: High cumulative counter, zero delta ("Historical Scar Tissue", untested here)
$ perfquery <lid> 9 | grep SymbolErrorCounter; sleep 300; perfquery <lid> 9 | grep SymbolErrorCounter
SymbolErrorCounter:.............12034
SymbolErrorCounter:.............12034

# Scenario B: Low initial counter, 45.5x rate acceleration ("The Fabric Failed Slowly", untested here)
# Day 1:
$ perfquery <switch-lid> 12 | grep -E 'SymbolErrorCounter|LinkDownedCounter'
SymbolErrorCounter:.............4
LinkDownedCounter:..............0
# Day 4 (3 days later):
SymbolErrorCounter:.............890
LinkDownedCounter:..............3
# Day 7 (3 days later):
SymbolErrorCounter:.............41200
LinkDownedCounter:..............11
```

In Scenario A, switch port nine reads `12,034`. Two snapshots taken five minutes apart, under active traffic, show no change at all. Those errors are historical scar tissue from an old cable reseat. Replacing the cable would waste time, and it could introduce a real fault. In Scenario B, switch port twelve starts with a count of only four on day one. Over two consecutive three-day windows, the daily error rate jumps by a factor of 45.5x. Link-down events climb to eleven in the same period. A link-down event is the moment the physical link drops and has to retrain. That is much more serious than a small symbol error.

Here is the arithmetic for port twelve:

```text
Acceleration Factor = (40,310 / 3 days) / (886 / 3 days) = 13,436.67 / 295.33 = 45.5x
```

An alert built on the rate of change and its acceleration flags port twelve on Day 4. That is days before the degrading transceiver drags down training throughput across the cluster. The same rule leaves port nine alone, because its static total is harmless. Alert on the rate and the acceleration of errors, not on the raw total. The alert is a simple comparison between two readings, and it runs on the same counters you already collect.

That simplicity is what makes the approach practical. You do not need a new data source, and you do not need a machine learning model to start. Two readings, a window and a threshold are enough to catch a dying transceiver days before it stalls the training job.

#### 1.3 Why inventory context and immutable GUIDs anchor every metric

Picture a page that fires at two in the morning and names a switch by its LID. The on-call engineer has to find the rack, the rail and the cable behind that name before anything can be fixed. An alert that names a switch LID is only useful if you can find the cable behind it. If that takes an hour of tracing, the alert has lost most of its value. Local IDs can change. The Subnet Manager may reassign them during a heavy sweep, or after a failover to a standby. Suppose your monitoring database keys each time series by Local ID. A subnet resweep would then scramble the historical trends across ports. Production monitoring should anchor every metric to immutable hardware GUIDs, and join those to rack, rail and cable metadata. A GUID is burned into the device, so it stays the same through every reboot and resweep.

InfiniBand uses three address families, one for each layer. Hardware identifiers are 64 bits wide, and they are burned in at the factory. They label every adapter, port and switch chassis. Subnet Local IDs are 16 bits wide, and the Subnet Manager assigns them dynamically. They give compact forwarding addresses inside one subnet. Global IDs are 128 bits wide. IP over InfiniBand link addresses are 20 bytes long. Together they make global routing and TCP/IP encapsulation possible. The three families answer three different questions.

The hardware GUID is the name tag on the device, and it never changes. The LID is the street address inside the current subnet, and it can change when the map is redrawn. The GID is the full address that another network uses to reach the device. Keeping the three questions apart stops you from using the wrong identifier in the wrong place. The hardware GUID says which device this is. The LID says where it is inside one subnet right now. The GID says how to reach it from outside that subnet.

The table lists each family, its width, and the rules that matter in practice.

| Address family and scope | Bit width and structure | Key ranges, examples, and operational rules |
|---|---|---|
| 1. Hardware GUIDs (`NodeGUID`, `PortGUID`, `SystemImage GUID`) | `64`-bit IEEE EUI-64 value, burned into NVM | Dual-port `MT4113` FDR HCA: `NodeGUID` and Port 1 `PortGUID = 0x00123456000073f0`, Port 2 `PortGUID = 0x00265802000073f8`. Single-port `MT4129` ConnectX-7 NDR HCA: `0x08c0eb0300f1a2c3`. Switches share one `PortGUID` across ports, and one `SystemImage GUID` across chassis ASICs. Always key inventory and time-series databases by `PortGUID`. |
| 2. Subnet `LID` (Local ID) and `LMC` (LID Mask Control) | `16`-bit dynamic address assigned by the SM. `LMC` (`0..7`) allocates 2 to the power of LMC consecutive LIDs, from `Base LID` to `Base LID` plus 2 to the power of LMC, minus 1. | `0x0000` (`0`): reserved. `0x0001..0xBFFF` (`1..49,151`, which is 2 to the power of 15, plus 2 to the power of 14, minus 1): unicast limit. `0xC000..0xFFFE` (`49,152..65,534`): multicast. `0xFFFF` (`65,535`): permissive LID for directed-route `SMP`s on `VL15`. Can change after an SM resweep or a failover. |
| 3. Global `GID` and `IPoIB` link address (`RFC 2373` and `RFC 2375`) | `128`-bit IPv6 format (`64`-bit prefix plus `64`-bit `PortGUID`). `20`-byte `IPoIB` hardware address (`1` B flags, `3` B `QPN`, `16` B `GID`). | `0xFE80::/64` is the link-local default. `0xFEC0::/64` is site-local, and routable across IB routers. `0xFF00::/8` (`0xFF`) is multicast. BCM `ibnet` (`10.149.0.0/16` on `ib0` and `ib1`) supports a `4 KB` (`4,096` B) datagram MTU or a `64 KB` (`65,536` B) connected MTU. Legacy `ifconfig` truncates the `20`-byte address to `6` bytes. Always use `ip addr` or `ip link`, and use static IPs. |

Key your inventory and time-series databases by `PortGUID`, not by LID. That one choice keeps your history intact through every resweep.

A useful test is to ask what happens to your dashboard after a failover. If every series survives the failover unchanged, the keys are right. If the history splits or merges, the keys are tied to something that changes. The fix is to re-key before the next incident. The rule costs almost nothing when you build the database. It saves a great deal of confusion when a failover reassigns addresses.

---

### 2. The complete InfiniBand diagnostic toolkit (`OFED`, `rdma-core`, and `MFT`)

During a live outage, the wrong diagnostic tool can stall the management plane, or erase the evidence you need. Picture a technician who runs a reset command on a switch port to clear a noisy counter, and then finds that the evidence of the earlier fault is gone. Some utilities read local kernel files in microseconds. Others crawl the whole subnet over the management Virtual Lane. Two utilities can change live port states or non-volatile adapter firmware. Call one of them carelessly, and it can trigger a fabric-wide rerouting sweep. Learn the mechanism and the safety profile of all 27 core utilities, and you can inspect any layer without causing harm.

### 2.1 Functional taxonomy of the 27 InfiniBand utilities

Consider how the table groups the utilities by layer. Its "Mutates state?" column tells you which tools can change something on the fabric.

Read the column as a safety check before any command. A tool that only reads state is safe to run during an investigation. A tool that changes state needs a reason, a saved snapshot, and usually a change approval before it runs on production hardware. Think of the groups as drawers in a toolbox. The first drawer holds the tools that read the local host. The second holds the tools that map the subnet. The last drawer holds the tools that change things. You reach for the first drawers while you investigate, and you open the last drawer only after the evidence is saved.

| Category | Utility | Target or mechanism | Mutates state? | Primary operational use and key flags |
|---|---|---|---|---|
| 1. Local host and verbs | `ibstat` | Local HCA sysfs | No | Prints HCA type (`MT4113`, `MT4129`), firmware (`10.12.1100`, `28.39.2048`), `Node GUID`, `System image GUID`, and per-port `State`, `Physical state`, `Rate`, decimal `Base lid` and `SM lid`, `LMC`, `Capability mask`, `Port GUID`, and `Link layer` |
| 1. Local host and verbs | `ibstatus` | Local HCA sysfs script | No | Prints compact port status with `default gid`, hexadecimal `base lid` (`0x391`) and `sm lid` (`0x2b`), numeric state (`4: ACTIVE`, `5: LinkUp`), and explicit width and mode (`56 Gb/sec (4X FDR)`) |
| 1. Local host and verbs | `ibdev2netdev` | Local kernel netdev map | No | Maps RDMA verbs devices and ports to OS network interfaces (`mlx5_0 port 1 ==> eth0 (Up)`, `mlx5_1 port 1 ==> ib0 (Up)`) |
| 1. Local host and verbs | `ibv_devices` | Userspace verbs | No | Lists RDMA devices visible to userspace (`mlx5_0`, `mlx5_1`). This is the first check when containers or VMs cannot see HCAs. |
| 1. Local host and verbs | `ibv_devinfo` | Userspace verbs (`-v -d`) | No | Detailed HCA capabilities: `fw_ver`, `vendor_id` (`0x02c9`), `vendor_part_id` (`4129`), `max_qp` (`262144`), `max_qp_wr` (`32768`), `max_sge` (`30`), `active_mtu` (`4096`) |
| 1. Local host and verbs | `show_gids` | Local GID table | No | Displays per-port GID indexes, IPv4-mapped GIDs, and RoCEv1, RoCEv2 or IB protocol versions |
| 1. Local host and verbs | `ofed_info` | Package metadata (`-s`) | No | Prints the installed `MLNX_OFED` or `DOCA-OFED` release version and the driver component stack |
| 2. Subnet inventory | `ibhosts` | Subnet crawl or cache | No | Lists all Channel Adapter nodes (compute and storage hosts) discovered in the subnet, with `PortGUID`, `LID`, and `NodeDescription` |
| 2. Subnet inventory | `ibswitches` | Subnet crawl or cache | No | Lists all InfiniBand switch ASICs in the subnet, with `SwitchGUID`, `LID` (`Port 0`), port count, and switch name |
| 2. Subnet inventory | `ibnodes` | Subnet crawl or cache | No | Combined inventory of all discovered hosts and switches in the subnet |
| 2. Subnet inventory | `ibnetdiscover` | `VL15` `SMP` crawl | No | Crawls the entire subnet topology (switches, HCAs, routers, and port-to-port links). Supports `-p` (ports report) and topology cache export. |
| 2. Subnet inventory | `iblinkinfo` | `VL15` `SMP` and link query | No | Reports every switch port's state, negotiated speed (`400.0 Gbps`), lane width (`4x` or `1x`), and connected peer GUID, LID and description |
| 3. Path and forwarding | `ibaddr` | Local or remote MAD query | No | Resolves the GID and the LID range (`start_lid..end_lid` from `LMC`) of a local or specified port (`-C <ca> -P <port> <lid>`) |
| 3. Path and forwarding | `ibping` | GSI vendor MAD ping | No | Tests management-datagram connectivity between two ports. Run the server `ibping -S` on the target first, then run the client `ibping <lid>` (`-c 10`). |
| 3. Path and forwarding | `ibsysstat` | GSI sysstat MAD | No | Queries a remote node's hostname, CPU count and memory information over InfiniBand management datagrams (`ibsysstat -S` for the server, `ibsysstat <lid> cpu` for the client) |
| 3. Path and forwarding | `ibtracert` | Switch `LFT` or `MFT` trace | No | Traces the exact hop-by-hop switch ingress and egress path between a source and a destination `LID` (`ibtracert <src-lid> <dst-lid>`, or `-m <mlid>` for multicast) |
| 3. Path and forwarding | `ibroute` | `VL15` `SMP`, `LFT` or `MFT` | No | Dumps a switch's programmed Linear Forwarding Table (`ibroute <sw-lid>`), or its Multicast Forwarding Table (`-M`), showing `DLID -> Egress Port` |
| 4. SM and control plane | `sminfo` | `VL15` `SMP` (`SMInfo`) | No | Queries the authoritative Subnet Manager (`sm lid 1`, `sm guid`, `activity count 184223`, `priority 15`, `state 3 SMINFO_MASTER`) |
| 4. SM and control plane | `smpquery` | Direct `VL15` `SMP` to a node | No | Queries hardware attributes directly from a target node (`smpquery nodedesc 914`, `portinfo`, `switchinfo`, `pkeys`, `sl2vl`, `vlarb`) |
| 4. SM and control plane | `saquery` | GSI query to the SM `SA` database | No | Queries the Subnet Manager's cached Subnet Administration database (`saquery 914` for `NodeRecord`, `PathRecord`, `MCMemberRecord`) |
| 5. Counters and PHY | `perfquery` | GSI `PMA` port counters | Only with `-R` | Reads hardware error, wait and throughput counters from any `LID` or port (`-a` for all ports, `-x` for extended 64-bit counters, `-G` to select by GUID). Avoid the `-R` reset during triage. |
| 5. Counters and PHY | `ibqueryerrors` | Subnet-wide `PMA` sweep | Only with `-k` or `-K` | Sweeps all switches in the subnet and prints only ports with non-zero error or wait counters (supports `--counters` and `--data`). Avoid the `-k` or `-K` clear. |
| 5. Counters and PHY | `ibdiagnet` | Full multi-stage fabric audit | No | Checks for duplicate GUIDs, SM state, link speed and width, `PMA` counters, BER, routing loops, and `SHARP`. Writes its output to `/var/tmp/ibdiagnet2/`. |
| 5. Counters and PHY | `mlxlink` | Firmware register access | Only with `-a` | Reads SERDES BER (`-c`), optical module DDM (`-m`: temperature, voltage, bias mA, Rx and Tx dBm), eye opening (`-e`), and JSON output (`--json`), on `mlx5_0` or on switch ports (`-p`) |
| 5. Counters and PHY | `mst` | MFT PCI device manager | No | Starts and inspects the Mellanox Software Tools device nodes under `/dev/mst/*` (`mst start`, `mst status -v`). Legacy MFT tools need these nodes. |
| 6. State mutation | `mlxconfig` | Non-volatile HCA NVM | Yes (`set`) | Queries (`mlxconfig -d <dev> q`) or changes (`set`) HCA firmware parameters, such as `LINK_TYPE_P1` (`1` for IB, `2` for ETH), `SRIOV_EN` and `NUM_OF_VFS` |
| 6. State mutation | `ibportstate` | `VL15` `SMP` `SubnSet` | Yes | Queries or changes port state (`ibportstate <sw-lid> <port> disable`, `enable`, `reset`, `speed`, `width`) to isolate a flapping link |

Most rows are read-only. Only `perfquery`, `ibqueryerrors`, `mlxlink`, `mlxconfig` and `ibportstate` can change anything, and then only with the flags shown in the table.

#### Selecting the adapter (`-C`) and port (`-P`) on multi-rail hosts

Multi-rail GPU servers connect each Host Channel Adapter to a separate InfiniBand rail and subnet. A rail is one separate fabric plane. Because Local IDs are scoped to a single subnet, the same LID number can refer to different servers on different rails. Nearly all diagnostic utilities accept `-C` for the adapter name and `-P` for the one-indexed port number, so you can target a specific rail. Always pass both flags on a multi-rail host, so you know which rail the number came from. Even these tools are read-only in their default form. The risk comes from one flag, so read the flag before you run the command.

The reset flags are the usual trap. A command that only reads becomes a command that erases history the moment a reset flag is added to it. Before you run any tool in the mutating group, read its help text, find the flag that clears or changes state, and decide whether you really need it.

### 2.2 Local HCA inspection: `ibstat` versus `ibstatus`, `ibdev2netdev`, and `ibv_devinfo`

Formatting differences between local tools often cause false alarms. Picture two engineers who read the same port on two different screens. One of them thinks the link is broken, because the numbers look different. When you compare host output with switch tables, a mismatch may mean nothing at all. `ibstat` and `ibstatus` read the same kernel files under `/sys/class/infiniband/`. One prints decimal addresses, and the other prints hexadecimal. `ibstat` also shows only a bare rate number. That hides whether a link reached full four-lane width or fell back to one lane. Run both tools alongside `ibdev2netdev`, and you can settle addressing, lane width and kernel interface mapping in seconds.

The block below shows `ibstat` and then `ibstatus` on the same dual-port FDR HCA.

```text
# 1. `ibstat` output on a dual-port MT4113 FDR HCA (decimal LIDs; untested here):
$ ibstat
CA 'mlx5_0'
    CA type: MT4113
    Number of ports: 2
    Firmware version: 10.12.1100
    Hardware version: 0
    Node GUID: 0x00123456000073f0
    System image GUID: 0x00123456000073f0
    Port 1:
        State: Active
        Physical state: LinkUp
        Rate: 56
        Base lid: 913
        LMC: 0
        SM lid: 43
        Capability mask: 0x26516848
        Port GUID: 0x00123456000073f0
        Link layer: InfiniBand
    Port 2:
        State: Active
        Physical state: LinkUp
        Rate: 56
        Base lid: 1361
        LMC: 0
        SM lid: 698
        Capability mask: 0x26516848
        Port GUID: 0x00265802000073f8
        Link layer: InfiniBand

# 2. `ibstatus` output on the exact same HCA (hexadecimal LIDs and explicit width/mode; untested here):
$ ibstatus
InfiniBand device 'mlx5_0' port 1 status:
    default gid:     fe90:0000:0000:0000:0000:0026:5802:0000:73f0
    base lid:        0x391
    sm lid:          0x2b
    state:           4: ACTIVE
    phys state:      5: LinkUp
    rate:            56 Gb/sec (4X FDR)
    link_layer:      InfiniBand

InfiniBand device 'mlx5_0' port 2 status:
    default gid:     fea0:0000:0000:0000:0000:0012:3456:0000:73f8
    base lid:        0x551
    sm lid:          0x2ba
    state:           4: ACTIVE
    phys state:      5: LinkUp
    rate:            56 Gb/sec (4X FDR)
    link_layer:      InfiniBand
```

The table compares what each tool prints for the same port.

| Diagnostic aspect | `ibstat` output | `ibstatus` output | Operational interpretation |
|---|---|---|---|
| Port 1 `Base lid` and `SM lid` | Decimal `Base lid: 913`, `SM lid: 43` | Hexadecimal `base lid: 0x391` (3 times 256, plus 9 times 16, plus 1, which is 913), `sm lid: 0x2b` (2 times 16, plus 11, which is 43) | Both tools read the same port. Convert hex and decimal before comparing against `ibroute` or `saquery`. |
| Port 2 `Base lid` and `SM lid` | Decimal `Base lid: 1361`, `SM lid: 698` | Hexadecimal `base lid: 0x551` (`1361`), `sm lid: 0x2ba` (`698`) | The different SM LIDs (`43` against `698`) show that Port 1 and Port 2 are cabled into two separate InfiniBand subnets, or rails. |
| Negotiated speed and width | Bare number `Rate: 56` (or `Rate: 400` on NDR) | Explicit text `56 Gb/sec (4X FDR)` (or `400 Gb/sec (4X NDR)`) | Shows at once whether a `100 Gb/sec` port is a healthy `4X EDR` link or a degraded `1X NDR` link. For reference, an FDR lane is `14.0625` Gbps raw with `64b/66b` encoding, which gives `56.25` Gbps raw, `54.4` Gbps effective at `4x`, and `163.2` Gbps effective at `12x`. |

Convert the hexadecimal values before you compare them with `ibroute` or `saquery` output. That one conversion keeps addressing mismatches from turning into false alarms.

The conversion is worth practicing once on paper. Take a hexadecimal value, multiply each digit by its place value, and add the results. Then compare your answer with the decimal field from the other tool. Doing this a few times makes the mismatch easy to spot in a live incident.

Servers that mix Ethernet and InfiniBand ports need one more mapping. You need to know which RDMA device backs each network interface. `ibdev2netdev` prints that mapping straight from the kernel.

```text
# Mapping RDMA devices to Linux network interfaces (untested here)
$ ibdev2netdev
mlx5_0 port 1 ==> eth0 (Up)
mlx5_1 port 1 ==> ib0 (Up)
```

The output tells you two things. `mlx5_0` runs in Ethernet or RoCE mode and maps to `eth0`, so you read its hardware counters with `ethtool -S eth0`. `mlx5_1` runs in native InfiniBand mode and maps to `ib0`, so you query its fabric counters with `perfquery` and `ibqueryerrors`. Confirm the mapping before you read any counter, so that you query the right device.

A short habit prevents most of these mistakes. Run the mapping tool first. Write the device name next to the port you care about. Only then run the counter command. The extra minute is cheaper than an hour spent reading the wrong card. Reading a counter from the wrong device is one of the quickest ways to chase a problem that does not exist.

### 2.3 Comparing `smpquery` versus `saquery` to detect Subnet Manager database drift

Suppose a job cannot resolve a path, or a technician swapped cables during maintenance. The Subnet Manager database may no longer match the physical fabric. Picture the Subnet Manager as a receptionist with a card file. The card file may be out of date after a move, and the receptionist will still read from it with confidence. If you query only the Subnet Manager cache, stale records can send you to the wrong server. They can also hide a wedged control plane. Pair a direct node query from `smpquery` with a Subnet Administration query from `saquery`. The comparison shows at once whether the control plane matches physical reality.

```text
# 1. Direct VL15 SMP query to the node itself (bypasses the SM database; untested here):
$ smpquery nodedesc 914
Node Description:....................n51001 HCA-1

# 2. Subnet Administration (SA) query to the Subnet Manager's cached database (untested here):
$ saquery 914
NodeRecord dump:
        lid.....................914
        reserved................0x0
        base_version............0x1
        class_version...........0x1
        node_type...............Channel Adapter
        num_ports...............2
        sys_guid................0x0012345600003740
        node_guid...............0x0012345600003740
        port_guid...............0x0012345600003740
        partition_cap...........0x80
        device_id...............0x1011
        revision................0x0
        port_num................1
        vendor_id...............0x2C9
        NodeDescription.........n51001 HCA-1
```

The two commands take different paths, and they ask different agents. `smpquery` sends a Subnet Management Packet on Virtual Lane 15 straight to the target port. The adapter on compute node `n51001` builds the reply itself. `saquery` sends a General Services Interface query to the Subnet Manager, which returns the node record it cached in memory. Comparing the two replies isolates three distinct control-plane states.

The three states are the healthy case, the stale case, and the unreachable case. Each one points at a different part of the control plane, so the right repair depends on which state you see. A reply that matches tells you that the database and the hardware agree. That is the outcome you want before any change.

| `smpquery nodedesc 914` result | `saquery 914` result | Operational diagnosis and meaning |
|---|---|---|
| Returns `n51001 HCA-1` | Returns `NodeDescription: n51001 HCA-1` (`sys_guid 0x0012345600003740`, `partition_cap 0x80 = 128` P_Keys, `device_id 0x1011 = 4113` `MT4113`, `vendor_id 0x2C9`) | `CONSISTENT_NODE_AND_SA_RECORD`: the physical node and the cached Subnet Administration database agree. |
| Returns `n51001 HCA-1` | Returns a different hostname (`n50999 HCA-1`) or a mismatched GUID | `SM_SA_DATABASE_STALE_NEEDS_RESWEEP`: the cable or LID changed, and the SM heavy sweep is blocked or incomplete. |
| Returns `n51001 HCA-1` | Times out, or returns an SA query error | `SA_QUERY_FAILED_SM_UNREACHABLE_OR_WEDGED`: the physical path to `LID 914` is up, but the Subnet Manager or SA daemon is down or unreachable. |

Use the table as a decision rule. Whichever row matches tells you which part of the control plane to repair.

Work through the rows in order, and write down which one matched before you touch anything. A written decision makes the next step clear to the rest of the team. It also stops two engineers from repairing the same thing in different ways. The first row is the healthy case. The second means the card file is stale. The third means the receptionist is not answering at all.

---

### 3. Deep counter semantics (`perfquery`, `ibqueryerrors`) and optical and SERDES telemetry (`mlxlink`, `ibdiagnet`)

When a distributed training job slows down, you need to know quickly whether the bottleneck is a bad optical cable, a routing black hole, or lossless credit congestion. Each of those three causes leaves a different trace in the counters. Each trace points to a different fix. This section explains how to read the counters that matter, how to read the optical and SERDES telemetry, and how to run one audit across the whole subnet. SERDES is the serializer and deserializer circuit that turns parallel data into a serial lane and back.

Rising error counters point to hardware. Rising wait counters, with clean error counters, point to congestion.

### 3.1 `perfquery` and `ibqueryerrors`: counter families, units, and diagnostic matrix

Picture a training run that loses speed on one leaf switch. An engineer has to decide in ten minutes whether to pull a fiber. Misreading a counter name can send a team to pull clean fibers, when the real culprit is backpressure further downstream. `perfquery` reads Performance Management Agent registers over the fabric. One engineer on a single management node can inspect any remote switch or host port. You do not have to log into each compute server during an incident. The same tool also reads the congestion counters that tell you whether the port is busy or broken.

That single tool covers both questions. A busy port shows high wait counters with clean error counters. A broken port shows the opposite. Reading both families in one pass is what lets you separate the two cases quickly.

The table maps each counter to what it measures, its most likely root cause when the change is above zero, and the action to take.

| `perfquery` counter name | Hardware semantics and unit | Primary root cause when the change is above zero | Operational action |
|---|---|---|---|
| `SymbolErrorCounter` | Minor link coding violations (`8b/10b`, `64b/66b`, `256b/257b`) detected on physical lanes | Contaminated fiber end face, a marginal optical transceiver (low `Rx dBm`), a bent DAC pin, or a cable bent beyond its radius | Check the rate of change. Run `mlxlink -c -m`. Clean or replace the cable or optic during maintenance, before FEC saturates. |
| `LinkErrorRecoveryCounter` | Times the physical link state machine entered `Recovery` and retrained successfully, without dropping the logical link | A severe, short burst of bit errors that exceeds the FEC recovery window | High-priority physical warning. Inspect per-lane errors with `mlxlink`, then reseat or replace the transceiver. |
| `LinkDownedCounter` | Times link recovery failed, and the physical port dropped to `Down` or `Polling` (this generates an OpenSM `Trap 128`) | A flapping cable, a failing laser (low `Bias Current` or `Tx Power`), or a peer reboot or reset | Critical. Every increment triggers an SM heavy sweep (`Trap 128`). Fence the port with `ibportstate disable`, and replace the hardware. |
| `PortRcvErrors` | Total packets received with a bad `VCRC` or `ICRC`, a malformed length, or a local physical link error | Corrupted frames arriving from the remote peer or from a transit cable | Inspect the peer transmitter (`Tx`) and the connecting cable with `iblinkinfo` and `mlxlink`. |
| `PortRcvRemotePhysicalErrors` | Packets received with an End-of-Packet (`EBP`) marker, which shows that corruption happened upstream of this link | Upstream link corruption that spread through cut-through switching | Trace backward with `ibtracert` to find the upstream port whose `SymbolErrorCounter` or `PortRcvErrors` is rising. |
| `PortXmitDiscards` | Packets that the transmitter discarded before they left the port | An invalid `DLID` or an unprogrammed `LFT` entry (`ibroute`), a `P_Key` violation, an exceeded neighbor MTU, or a switch head-of-queue (`HoQ`) lifetime timeout | Check `sminfo` sweep status, `ibroute` LFT coverage, `smpquery pkeys`, or a severe downstream credit stall. |
| `PortXmitWait` | Clock ticks where the port had packets ready to send but had zero downstream 64-byte CBFC credits on that Virtual Lane | Lossless fabric congestion, such as a downstream `N:1` incast, a `2:1` oversubscription cut, or an LFT route collision | If `SymbolErrorCounter` and `LinkDownedCounter` are both zero, do not replace cables. Trace the `PortXmitWait` gradient to the congestion root. |
| `PortXmitData` and `PortRcvData` | Payload and framing data sent or received, counted in 4-octet (32-bit) words. Use `perfquery -x` for 64-bit extended counters, so the counters do not wrap at `16 GiB` in under `0.35 s` at `400G`. | Normal traffic flow. A `20:1` ratio across equal-cost uplinks (`5,368,709,120` words, which is `21,474,836,480` B, against `268,435,456` words, which is `1,073,741,824` B) shows that static routing is concentrating traffic. | Multiply the raw counter change by 4 to get bytes. Bytes equals the change in words times 4. Check `AR_group` and LFT balance. |

When you read each row, look at its change, not at its total. A rising `SymbolErrorCounter` points at the cable or optic. A rising `PortXmitWait`, with clean error counters, points at congestion. The table is a matrix, so read across a row to see the counter, its meaning, and the action.

Read down a column when you want to compare counters that behave alike. The error counters sit together, and the congestion counters sit together. That grouping shows you which family a given symptom belongs to, before you pick a single counter to chase.

### 3.2 `mlxlink` and `mst`: SERDES bit error rate (BER) and optical DDM link budgets

A fast link can start to degrade at the SERDES or optical layer days before `perfquery` shows a single symbol error. SERDES stands for serializer and deserializer, the circuit that turns parallel data into a fast serial stream and back. Modern adapters and switches use Forward Error Correction, or FEC. FEC quietly repairs a growing burst of raw bit errors on a failing lane. Then, once the correction limit is used up, the damage shows up all at once. A cliff like that is why the raw rate matters more than a clean result.

The FEC repair is like a seawall. It holds back small waves without anyone noticing, and the wall looks perfect until a large storm arrives. The raw rate shows how much water is hitting the wall. It is the early warning that the wall is about to be overtopped. `mlxlink`, from Mellanox Firmware Tools, lets you read the pre-FEC bit error rate on each lane. It also reads the transceiver's own sensors for optical power, bias current, voltage and temperature. A bit error rate, or BER, is the share of bits that arrive damaged. It is the measure of how close a lane is to that cliff.

The first block shows the SERDES counters. The second shows the optical module's own telemetry.

```text
# 1. Reading physical SERDES counters and BER with `mlxlink -c` (untested here):
# mlxlink -d mlx5_1 -c
Operational Info
----------------
State                           : Active
Physical state                  : LinkUp
Speed                           : IB-EDR
Width                           : 4x
FEC                             : No FEC
Loopback Mode                   : No Loopback
Auto Negotiation                : ON
Supported Info
--------------
Enabled Link Speed              : 0x0000003f (EDR,FDR,FDR10,QDR,DDR,SDR)
Supported Cable Speed           : 0x0000003f (EDR,FDR,FDR10,QDR,DDR,SDR)
Troubleshooting Info
--------------------
Status Opcode                   : 0
Group Opcode                    : N/A
Recommendation                  : No issue was observed.
Physical Counters and BER Info
------------------------------
Time Since Last Clear [Min]     : 12824.8
Effective Physical Errors       : 0
Effective Physical BER          : 15E-255
Raw Physical BER                : 15E-255
Raw Physical Errors Per Lane    : 0,0,0,0
Link Down Counter               : 0
Link Error Recovery Counter     : 0

# 2. Reading optical module DDM telemetry with `mlxlink -m` (untested here):
# mlxlink -d mlx5_1 -m
...
Module Info
-----------
Identifier                      : QSFP+
Compliance                      : N/A
Cable Technology                : 850 nm VCSEL
Cable Type                      : Active cable (active copper / optics)
OUI                             : Mellanox
Vendor Name                     : Mellanox
Vendor Part Number              : MFXXXXX-EXXX
Vendor Serial Number            : MT2135FT12345
Rev                             : B2
Attenuation (5g,7g,12g) [dB]    : N/A
FW Version                      : XX.XX.XXX
Wavelength [nm]                 : 850
Transfer Distance [m]           : 10
Digital Diagnostic Monitoring   : Yes
Power Class                     : 2.5 W max
CDR RX                          : ON,ON,ON,ON
CDR TX                          : ON,ON,ON,ON
LOS Alarm                       : N/A
Temperature [C]                 : 38 [-10..80]
Voltage [mV]                    : 3255.2 [3100..3500]
Bias Current [mA]               : 6.750,6.750,6.750,6.750 [5.492..8.5]
Rx Power Current [dBm]          : 0,0,0,0 [-14..6]
Tx Power Current [dBm]          : 0,0,0,0 [-12..6]
```

Experienced fabric engineers check three groups of fields in this output. First, they compare the raw pre-FEC error rates with the effective post-FEC rates on all four lanes. Second, they check every Digital Diagnostic Monitoring (DDM) reading against the alarm bracket printed in square brackets. DDM is the transceiver's built-in sensor set. The bracket is the safe range for each reading. Third, they read the part and serial numbers from the module EEPROM. That way, a technician can replace the exact cable without guessing on the data center floor. An EEPROM is the small memory chip in the module that stores its identity.

The table sets the healthy baseline against the degraded signature for each field group.

| `mlxlink` field group | Healthy baseline | Degraded fault signature | What it proves |
|---|---|---|---|
| 1. `Raw Physical BER` against `Effective Physical BER`, and per-lane errors | `Time Since Last Clear [Min]: 12824.8` (about `8.9` days), `Raw Physical BER: 15E-255`, `Effective Physical BER: 15E-255`, `Raw Physical Errors Per Lane: 0,0,0,0` | Lane 2 shows `18,420` raw errors (`0` on lanes 0, 1 and 3), with `Raw Physical BER: 2E-5`, while `Effective Physical BER` reads `1E-13` | The lane 2 fiber ferrule or VCSEL is physically failing, and FEC is barely masking it before link recovery. |
| 2. Optical DDM threshold brackets (`[min..max]`) | `Temperature [C]: 38 [-10..80]`, `Voltage [mV]: 3255.2 [3100..3500]`, `Bias Current [mA]: 6.750 [5.492..8.5]`, `Rx Power [dBm]: 0,0,0,0 [-14..6]`, `Tx Power [dBm]: 0,0,0,0 [-12..6]` | Lane 2 `Rx Power Current` drops to `-16.8 dBm`, below the `-14 dBm` floor (`rx_power_dbm_per_lane = (-1.2, -1.4, -16.8, -1.3)`), while the peer `Tx Power` is normal (`0.4 dBm`). Or the temperature nears `70` to `80 C`. | Optical attenuation or contamination on lane 2 (`OPTICAL_POWER_OUT_OF_SPEC`), or thermal laser drift |
| 3. EEPROM provenance | `QSFP+`, `850 nm VCSEL`, `Vendor Part Number: MFXXXXX-EXXX`, `Vendor Serial Number: MT2135FT12345`, `Transfer Distance [m]: 10`, `Power Class: 2.5 W max`, speed mask `0x0000003f` | Negotiated `Width: 1x` on a `4x` cable (`LANE_WIDTH_DEGRADED`), or a mismatched cable speed mask | Lets you raise an exact RMA ticket, with serial `MT2135FT12345`, before you touch the rack. |

Use the healthy column as your baseline.

A practical habit is to save a copy of the healthy values for every lane and every optic in the fabric, while the fabric is new. Then a future reading can be compared with the exact values of that port, rather than with a general rule that may not fit the hardware. If a reading looks like the degraded column, suspect the optic or lane behind it. The last column tells you what each reading proves, so you can explain your finding to the people who will act on it.

### 3.3 `ibdiagnet`: multi-stage fabric-wide auditing

Checking ports one at a time, with `perfquery` and `mlxlink`, is too slow after a maintenance window. Picture a cluster with several hundred ports, where a technician has just finished a day of cable moves. You want one command that sweeps every switch and adapter. It should check link widths, measure counter changes across a timed pause, and audit routing tables for credit loops. NVIDIA's `ibdiagnet` runs that full multi-stage check from a management or UFM host. It writes structured, machine-readable reports to `/var/tmp/ibdiagnet2/`. A stage is one pass of the audit. The stages run in order, so the first one that fails tells you where to look.

| `ibdiagnet` stage | What it audits across the subnet | Key output file in `/var/tmp/ibdiagnet2/` | Failure signature |
|---|---|---|---|
| 1. Discovery and duplicate GUIDs | Crawls all switches and HCAs with `VL15` `SMP`s, and verifies that each `64`-bit `NodeGUID` and `PortGUID` is unique | `ibdiagnet2.log`, `ibdiagnet2.db_csv`, `ibdiagnet2.lst` | An unreachable switch ASIC, or a duplicate hardware GUID on the subnet |
| 2. Links and speed or width check | Compares negotiated speed and lane width (`4x` or `1x`) against `Enabled Link Speed` and `Supported Cable Speed` | `ibdiagnet2.lst`, `ibdiagnet2.log` | A port that trained at `1x` width, or at a lower speed generation, after cable maintenance |
| 3. Subnet Manager check | Verifies that exactly one authoritative `SMINFO_MASTER` (`state 3`) exists, and that standby SMs respond | `ibdiagnet2.sm` | A missing master SM, a split-brain election, or an unresponsive standby SM |
| 4. Performance Manager (PM) sweep | Samples all `PMA` port counters, sleeps for `--pm_pause_time 30` seconds, samples again, and computes the changes | `ibdiagnet2.pm`, `ibdiagnet2.mlnx_cntrs` | Any port whose error or discard counters went up during the pause |
| 5. BER validation (`--ber_test`) | Checks the pre-FEC and effective SERDES bit error rates against generation thresholds (`10^-12` or `10^-15`) | `ibdiagnet2.log`, `ibdiagnet2.db_csv` | A marginal optical transceiver or DAC cable that exceeds the BER threshold |
| 6. Routing, credit loops and SHARP | Audits every switch LFT and MFT for unreachable LIDs, routing loops, credit dependency cycles, and SHARP trees | `ibdiagnet2.fdbs` | A deadlocked routing cycle, a missing `DLID` entry, or a broken SHARP aggregation tree |

Note which stage fails first, because that is where your investigation starts.

A stage that fails after an earlier one may only repeat the same problem. The first failure is the one to chase. Once it is fixed, rerun the audit, because the later stages often clear on their own when the first problem is gone. A failure in the discovery stage means the audit cannot see the subnet at all, so the later stages would only repeat the problem. Start at the earliest failing stage, and move down the list only once it passes.

---

### 4. NVIDIA Unified Fabric Manager (UFM) architecture and production operations

A cluster of this size needs more than a set of command-line tools. Someone has to watch the counters all day, keep a standby ready, and tie the fabric to the scheduler. This section explains how NVIDIA Unified Fabric Manager fits around the Subnet Manager and the CLI tools. It also explains how the high-availability and cluster-manager parts work together.

### 4.1 How UFM relates to OpenSM and the CLI tools: Enterprise, Telemetry, and Cyber-AI

Many people assume that NVIDIA Unified Fabric Manager replaces the Subnet Manager, along with the low-level diagnostic tools. That belief is risky. If you treat UFM as a black box and forget the command-line tools, you are helpless when the management network itself goes down. In reality, UFM is the central operations platform, built directly on top of OpenSM and the diagnostic mechanisms. OpenSM is the open-source Subnet Manager.

A helpful analogy is a hospital monitoring station. The station collects the readings, raises the alarms and keeps the records. The bedside instruments still do the measuring. A nurse who has never used the bedside instruments cannot tell when the station itself is wrong. UFM packages subnet management, high-frequency counter collection, topology-aware routing and predictive analytics into three modular tiers. Think of UFM as the control room. The command-line tools are the hand tools that the control room still depends on.

The table shows what each tier runs, what it is responsible for, and where other systems connect to it.

| UFM tier | Core engine and mechanisms | Operational responsibilities | Integration endpoints |
|---|---|---|---|
| 1. UFM Telemetry | High-frequency streaming collectors (based on `clx` or `ibdiagnet`) | Polls hardware `PMA` counters, congestion counters (`PortXmitWait`, `FECN` and `BECN`), optical `DDM` sensors (temperature, `Rx` and `Tx` dBm), and BER across thousands of ports every few seconds, without overloading `VL15` | Prometheus, InfluxDB, Grafana, and time-series storage |
| 2. UFM Enterprise | Authoritative `OpenSM` (`updn`, `ftree`, `ar_ftree`, `dor`, `dfsssp`), plus the `SHARP` Aggregation Manager (`AM`) | Supervises the Subnet Manager and the switch-offloaded collective reductions. Joins counter changes with the physical rack, rail and cable BOM, and with Slurm or Kubernetes job placement. Enforces `Unhealthy Ports Policy` isolation. | WebUI and REST API (`/ufmRest/resources/systems`, `/ufmRest/resources/ports`, `/ufmRest/resources/pkeys`, `/ufmRest/app/events`, `/ufmRest/actions`) |
| 3. UFM Cyber-AI | Machine-learning analytics and baseline correlation engine | Ingests historical UFM Telemetry and job logs to learn cluster baselines. Predicts coming cable failures from multi-day BER, thermal and power drift. It catches the day 1 to day 4 to day 7 curve automatically, and correlates degraded jobs with spine and leaf cuts. | Automated predictive maintenance alerts and security anomaly feeds |

You can think of the three tiers as three jobs: collect the data, run the fabric, and predict failures. The first tier feeds the other two, so a broken telemetry feed also blinds the enterprise and analytics tiers. Keep that dependency in mind when a dashboard goes quiet.

A quiet dashboard can mean that the fabric is fine. It can also mean that the telemetry tier has stopped. Check the collector before you trust the silence. A short test is to look for a recent timestamp on any series, and to confirm that the timestamp moves forward.

### 4.2 UFM high availability (HA), SM priority handover, and Base Command Manager (BCM 11) integration

The Subnet Manager and the SHARP Aggregation Manager control path creation and in-network reductions for the whole cluster. So a single management node failure must never take down the fabric. Picture a failover at the worst possible moment, when the standby appliance comes up with a different partition file than the primary had. A standby that takes over with a different routing configuration or partition file is just as dangerous. Tenant jobs can silently lose connectivity, or suffer severe routing congestion. For that reason, production clusters deploy UFM Enterprise on redundant appliance pairs. The two appliances sit in separate rack and power failure domains, so one power event cannot take out both.

The two UFM appliances form an active-passive High Availability cluster. They share DRBD replicated storage. DRBD is the software that mirrors a disk between two machines. Pacemaker and Corosync manage a floating Virtual IP. Pacemaker and Corosync decide which machine is active. The floating Virtual IP is the address that follows the active machine. OpenSM elects the master instance by priority, from zero to fifteen. When priorities tie, the numerically lowest 64-bit Port GUID wins. Both appliances must hold identical checksums for `opensm.conf` and `partitions.conf`. That way, a failover keeps the same routing engine and partition keys. At cluster scale, NVIDIA DGX SuperPOD reference architectures and Base Command Manager build UFM appliances and topology discovery into rack layouts and Slurm job scheduling.

The table gives the HA rules, the sizing numbers for each SuperPOD reference, and the Base Command Manager settings.

| Operational domain | Architecture and configuration parameters | Key numbers, limits, and verification rules |
|---|---|---|
| 1. UFM HA and OpenSM election | Active and passive UFM appliances with `DRBD` storage, `Pacemaker` and `Corosync`, a floating Virtual IP, and dual HCA fabric ports | The highest `sm_priority` (`0..15`) wins `state 3: SMINFO_MASTER` (for example, a master at `priority 15`, `sm lid 1`, `sm guid 0x0002c903004a1b20`, `activity count 184223`. A standby at `priority 8` or `14`, `state 2: SMINFO_STANDBY`, `GUID 0x08c0eb0300f1a2c3`). Equal-priority ties go to the lowest numerical GUID. Identical SHA-256 checksums (for example `sha256:9f86d08`) for `opensm.conf` and `partitions.conf` are mandatory. A `Trap 128` on `LID 44 port 3` triggers a resweep. |
| 2. DGX B200 SuperPOD UFM sizing (`superpod-b200-dc`) | `400 Gbps` NDR Quantum-2 switches (`458 kW` per Scalable Unit). One physical UFM appliance in `SU1` displaces one of the `32` DGX B200 compute nodes. | Across `1, 2, 3 and 4` SUs: `31, 63, 95 and 127` DGX B200 compute nodes (`248, 504, 760 and 1,016` GPUs), `8, 16, 24 and 32` leaf switches, `4, 8, 12 and 16` spine switches, `252, 508, 764 and 1,020` node cables (`248` compute plus `4` UFM or management links in `SU1`), and `256, 512, 768 and 1,024` ISLs. Enforces passive `DAC` at `5 m` or less (`100G`) and `3 m` or less (`400G`), `AOC` at `30 m` or less, a cable distance margin under `90%` of the maximum, and zero patch panels. Compare with the `512`-GPU `16`-down and `16`-up `400G` nonblocking leaf baseline. |
| 3. DGX GB300 SuperPOD scaling (`superpod-gb300-ra`) | `800 Gbps` XDR Quantum-X800 `Q3400-RD` switches with `144` ports, with `SHARP`, `AR` and `SHIELD`, in a two-layer fat tree under UFM | Scales across `2, 4, 8 and 16` Scalable Units (`1,152, 2,304, 4,608 and 9,216` GPUs), using `16, 32, 64 and 128` leaf switches and `8, 18, 36 and 72` spine switches. |
| 4. Base Command Manager (`bcm11-admin` sections 3.6.3 and 7.5) | The `cmsh` `subnetmanager` role (`device roles <node>; assign subnetmanager`, with `opensm` set to `autostart yes` and `monitored yes`), the `ibnet` network (`10.149.0.0/16`), and the `topograph` (`topograph4`) daemon | `topograph` listens on HTTPS port `49021` (`/etc/topograph/topograph-config.yaml`, with `Fetch timeout: 20 s`, `Fetch attempts: 12`, `Fetch wait time: 15 s`). It exports `26` Prometheus measurables at `https://localhost:49021/metrics`. It writes `/cm/shared/apps/slurm/etc/<cluster>/topology.conf` for Slurm `topology/tree` and `topology/block`. |

The HA row is the one to check after any change to `opensm.conf` or `partitions.conf`. Do the checksum comparison every time, even when the change looks trivial. A one-line difference is enough to change routing after a failover.

Make the checksum comparison part of the change review. The person who edits the file should not be the only one who checks it, and the comparison should be recorded with the change. That habit catches the one-line drift that a human reviewer would otherwise miss.

---

### 5. The seven-gate bottom-up production troubleshooting method

Incidents usually arrive as complaints from the application side, and the complaint rarely names the layer that is broken. The gate method turns that complaint into an ordered list of questions. It stops at the first question that the evidence cannot answer. This section explains the method, the percentile check that goes with it, the evidence bundle you collect before any change, and the checklist that closes out a repair.

### 5.1 Stopping at the first unproven layer

InfiniBand incidents usually arrive as vague complaints from applications. A collective timed out, a rank is straggling, or training throughput dropped after switch maintenance. If you react by tuning collective environment variables, or by swapping cables at random, you can waste hours on layers above the real fault. Consider a physical link that runs at single-lane width. Every transport and collective benchmark on that path is meaningless until the link is fixed. So walk a strict seven-gate bottom-up sequence. Stop at the first gate whose evidence differs from a known-good baseline. A gate is a yes-or-no check. It either passes against the baseline, or it stops the investigation right there.

The diagram shows the order of the gates, and where each one stops the investigation.

```mermaid
flowchart TD
    S["Application Symptom<br/>(NCCL Hang / Slow Step)"] --> G1{"Gate 1: Inventory & BOM<br/>GUIDs/cables match design?"}
    G1 -->|No| Stop1["STOP at Gate 1:<br/>Fix swapped/missing cables"]
    G1 -->|Yes| G2{"Gate 2: Physical & Link<br/>LinkUp, 4x rate, 0 error delta?"}
    G2 -->|No| Stop2["STOP at Gate 2:<br/>Fix optic/cable (mlxlink/perfquery)"]
    G2 -->|Yes| G3{"Gate 3: SM Control Plane<br/>1 Master, Active, valid LID?"}
    G3 -->|No| Stop3["STOP at Gate 3:<br/>Fix UFM/OpenSM (sminfo/saquery)"]
    G3 -->|Yes| G4{"Gate 4: Route & P_Key<br/>LFT balanced, P_Keys match?"}
    G4 -->|No| Stop4["STOP at Gate 4:<br/>Fix ibroute / partitions.conf"]
    G4 -->|Yes| G5{"Gate 5: Host-Memory RDMA<br/>ib_write_bw & p99.9 lat OK?"}
    G5 -->|No| Stop5["STOP at Gate 5:<br/>Fix Verbs transport / congestion"]
    G5 -->|Yes| G6{"Gate 6: GPUDirect & NUMA<br/>Local PCIe/NUMA, GPU RDMA OK?"}
    G6 -->|No| Stop6["STOP at Gate 6:<br/>Fix numactl / nvidia-peermem"]
    G6 -->|Yes| G7["Gate 7: Collective & App<br/>Now inspect NCCL / stragglers"]
```

The table gives each gate, the layer it checks, the pass criterion, and what a failure proves.

| Gate | Layer and verification tools | Pass criterion against baseline | What failing this gate proves (STOP rule) |
|---|---|---|---|
| Gate 1: Inventory and recent change | `ibnetdiscover`, `iblinkinfo`, `ibhosts`, `ibswitches`, `ibv_devinfo -v` (`MT4129`, `fw_ver: 28.39.2048`, `node_guid: 08c0:eb03:00f1:a2c3`, `vendor_id: 0x02c9`, `vendor_part_id: 4129`, `max_qp: 262144`, `max_qp_wr: 32768`, `max_sge: 30`) | All expected HCAs, switches, firmware versions and peer switch ports match the pre-maintenance snapshot | Topology drift after maintenance, such as swapped rail cables or a missing device. Fix the wiring before you run any benchmarks. |
| Gate 2: Physical and link state | `ibstat`, `ibstatus`, `iblinkinfo`, `perfquery`, `ibqueryerrors`, `mlxlink -c -m` | `Physical state: LinkUp`, negotiated rate (`400` or `800` Gbps) and width (`4x`) match the design, and the `SymbolErrorCounter` and `LinkDownedCounter` changes are `0` | A degraded `1x` width (the degraded-width story earlier in this part), a dirty fiber (`Rx Power` outside `[-14..6 dBm]`), or a flapping link. Every layer above Gate 2 is unproven while Gate 2 fails. |
| Gate 3: Subnet Management (SM) | `sminfo`, `ibstat` (`State: Active`, `Base lid: 12`, `LMC: 0`, `SM lid: 1`, `Capability mask: 0x2651e848`, `Port GUID: 0x08c0eb0300f1a2c3`), and `smpquery nodedesc 914` against `saquery 914` | Exactly one `SMINFO_MASTER` (`state 3`, `priority 15`) with a climbing `activity count` (`184,223`). `Base lid` of `1` or more. `smpquery` matches `saquery`. | A port stuck in `State: Initializing` (`Base lid: 0`), split SM authority, or a wedged SA database. Do not touch Queue Pairs or NCCL. |
| Gate 4: Routing and partitioning | `ibroute`, `ibtracert`, `smpquery pkeys <lid> 1`, `perfquery` (`PortXmitData`, `PortXmitDiscards`) | A valid LFT entry on every hop. A compatible P_Key (`0xffff` or `0x8021`) on both endpoints. `PortXmitData` balanced across spine uplinks. | A missing route, a P_Key partition rejection (`0x8021` against `0x8035`), or static LFT concentration at `20:1` (`21,474,836,480` B and `21,489,234,432` B, against `1,073,741,824` B and `1,081,654,272` B) |
| Gate 5: Host-memory RDMA | `numactl`, `ib_write_bw --report_gbits`, `ib_write_lat` (`2` B, `1,000` iterations, with `99%` and `99.9%` percentiles), `perfquery` (`PortXmitWait`) | Host-to-host bandwidth (`397.62 Gbps` same-leaf) and `99.9%` tail latency (`1.98 µs`) match the Lab 02 baseline in this part. `CQE == IBV_WC_SUCCESS`. | The fault is in the RDMA verbs transport or in fabric congestion. Examples are `PortXmitWait = 998,432` or `184,320` against `41` on `port 7`, and a leaf gradient of `340, 298, 51204, 47890, 312`. The fault sits below GPUDirect and NCCL. |
| Gate 6: GPUDirect RDMA and locality | `nvidia-smi topo -m`, `numactl --hardware`, `lspci -nn`, `perftest` with `--use_cuda` | The process and GPU are bound to the NUMA node local to the selected HCA (`NUMA 0` with `mlx5_0`). `nvidia-peermem` or `DMA-BUF` is active, without a host bounce. | A cross-socket NUMA hairpin (`NUMA node 1` bound to the `NUMA node 0` HCA, as in Lab 04 of this part), or a container that is missing `/dev/infiniband/*` |
| Gate 7: Collective and application | `nccl-tests` (`all_reduce_perf`), `NCCL_DEBUG=INFO`, UFM job-to-port correlation, rank timelines | Multi-node collective bus bandwidth scales within the baseline across `2..N` racks | Only when Gates 1 to 6 pass is the issue inside collective ring or tree scheduling. Other causes are `2:1` multi-rack oversubscription (`397.62` against `201.18 Gbps`) or a straggler rank that is not caused by the network. |

Treat every gate as a yes-or-no question. Never skip ahead when a gate fails.

A gate that fails is a stop sign. The right response is to fix that gate before you read the next one. When the team agrees on this rule in advance, the incident has a clear sequence. Nobody argues about whether the higher layers are worth checking first. Skipping ahead is the habit that turns a one-hour fix into a two-day investigation. The higher gates look interesting, and the lower gate is easy to ignore.

### 5.2 Reading `ib_write_lat` percentile tails against a baseline

Gate 5 has a trap. If you check only the typical or average latency from `ib_write_lat`, you may declare the RDMA transport healthy too early. Every rank in a collective waits at barriers for the slowest transfer. So short stalls in the 99th percentile slow down every step. Consider the degraded trace, and compare it with the known-good baseline. Both use a two-byte, thousand-iteration Reliable Connected test. The comparison shows how averages hide tail regressions. A percentile tells you the latency that a given share of the transfers stayed under. The 99th percentile is the value that 99 out of every 100 transfers beat.

That is the 99th percentile in plain words, and it is the number that matters for a barrier. One slow transfer in a hundred can hold up a whole collective. So a tail number is closer to the training job's experience than an average is.

The first block is the degraded run from the incident. The last line is the known-good baseline from the Lab 02 run in this part, on the same node pair with the same parameters.

```text
# Degraded path during incident investigation (untested here):
$ ib_write_lat -d mlx5_0 -i 1 -F <server>
---------------------------------------------------------------------------------------
                    RDMA_Write Latency Test
Connection type : RC          Using SRQ      : OFF
---------------------------------------------------------------------------------------
 #bytes #iterations    t_min[usec]    t_max[usec]  t_typical[usec]    t_avg[usec]    99% percentile[usec]   99.9% percentile[usec]
 2       1000           1.42           6.81         1.58              1.61            2.90                    5.77
---------------------------------------------------------------------------------------

# Known-good Lab 02 baseline on the exact same node pair and parameters:
 2       1000           1.41           2.03         1.55              1.56            1.71                    1.98
```

The table sets the baseline against the incident run, metric by metric.

| Latency metric (`2` B, `1,000` iterations) | Known-good baseline | Degraded incident run | Ratio against baseline, and operational meaning |
|---|---|---|---|
| `t_min`, `t_typical` and `t_avg` | `1.41 µs`, `1.55 µs` and `1.56 µs` | `1.42 µs`, `1.58 µs` and `1.61 µs` | `1.02x` at `t_typical`, within `2` to `3%` of the baseline (`average_looks_healthy = True`). This misleads engineers who ignore the percentiles. |
| `99% percentile` | `1.71 µs` | `2.90 µs` | `1.70x` the baseline. This proves intermittent credit waits or physical lane recovery that affect the slowest `1%` of writes. |
| `99.9% percentile` and `t_max` | `1.98 µs` (`t_max = 2.03 µs`) | `5.77 µs` (`t_max = 6.81 µs`) | `2.91x` the baseline (`tail_is_degraded = True`). The slowest `0.1%` of RDMA writes stall almost three times longer, and they hold up collective barriers. |

The average looks healthy, but the tail does not. Judge Gate 5 by its percentiles.

A simple way to remember the rule is to ask what the slowest one percent is doing. If the answer is worse than the baseline, the transport has a tail problem, even when the median looks calm. Write the percentile next to the median in every report, so nobody reads only the friendly number. A median that matches the baseline says the typical transfer is fine. It says nothing about the one transfer in a hundred that holds up the barrier.

### 5.3 Incident evidence bundle and post-repair verification checklist

Resetting a switch port, restarting OpenSM, or running `perfquery -R` before you save telemetry destroys the evidence you need. Once counters are cleared, neither your peers nor vendor support can tell whether a link had symbol errors or downstream credit stalls. So before you change any fabric state, capture a timestamped, read-only incident evidence bundle. It covers all seven layers.

Each layer adds one folder to the bundle, so the evidence is organized by the same stack you use during the investigation. A reader who opens the bundle can walk the layers in order, without asking which command produced which file. A bundle is a folder you can hand to someone else. It lets them see exactly what you saw, without rerunning the commands on a fabric that has already changed.

The bundle is a folder with one subfolder for each kind of evidence, as shown below.

```text
incident-id/
  timeline.txt          # UTC start time, symptom statement, maintenance correlation
  affected-nodes.txt    # Hostnames, GPUs, HCAs, rails, Slurm/K8s job IDs
  topology/             # ibnetdiscover, iblinkinfo, ibswitches, ibhosts snapshots
  port-state/           # ibstat, ibstatus, ibv_devinfo -v, show_gids, mlxlink -m
  counters-before/      # perfquery -x, ibqueryerrors, mlxlink -c at t0 (NO reset)
  counters-after/       # perfquery -x, ibqueryerrors, mlxlink -c at t1 + computed deltas
  sm-logs/              # sminfo, smpquery vs saquery, /var/log/opensm.log (Trap 128)
  routes/               # ibroute, ibtracert, smpquery pkeys / sl2vl
  host-rdma/            # numactl-pinned ib_write_lat (p99/p99.9) & ib_write_bw
  gpu-rdma/             # nvidia-smi topo -m, CUDA/GPUDirect bandwidth & latency
  collectives/          # nccl-tests / job collective logs
  versions/             # uname -a, ofed_info -s, HCA/switch FW, UFM version
  recent-changes/       # Diff against pre-maintenance topology/config snapshot
```

Replacing a degraded cable, or fixing a configuration error, is not the end of the job.

The post-repair checks are the proof that the fix worked. A cable that trains at full width and carries traffic without error changes is a repaired cable. A cable that only shows a green light is still a suspect, and the checklist is what separates the two. Never return nodes to production just because the link light is green. A repair is complete only when all nine post-repair verification gates pass against the cluster baseline. The checklist below lists those gates.

| Post-repair gate | Verification check |
|---|---|
| 1. Topology against BOM | `ibnetdiscover` and `iblinkinfo` match the intended rail-to-leaf bill of materials, with zero missing or swapped links |
| 2. Negotiated speed and width | `ibstatus`, `iblinkinfo` and `mlxlink` confirm the full design rate (`400G` or `800G`) and width (`4x`) |
| 3. Zero error counter changes | `perfquery -x` and `ibqueryerrors` show zero new `SymbolErrorCounter`, `LinkErrorRecoveryCounter` and `LinkDownedCounter` changes under load |
| 4. Subnet Manager health | `sminfo` confirms one `SMINFO_MASTER` (`state 3`, `priority 15`), standby readiness, and matching `smpquery` and `saquery` records |
| 5. Route and P_Key validity | `ibroute`, `ibtracert` and `smpquery pkeys` confirm balanced LFT and AR forwarding, and correct partition membership |
| 6. Host-memory RDMA baseline | NUMA-pinned `ib_write_bw` (`397.62 Gbps`) and the `ib_write_lat` `99.9%` percentile (`1.98 µs`) match the baseline |
| 7. GPUDirect RDMA baseline | `nvidia-smi topo -m` and GPU-memory RDMA bandwidth and latency match the local PCIe and NUMA baseline |
| 8. Multi-node collective scaling | `nccl-tests` (`all_reduce_perf`) scales within the baseline across all repaired rails and racks |
| 9. Alert and runbook update | The incident evidence bundle is archived, and the rate and acceleration alert thresholds are updated |

Keep each gate's result with the evidence bundle, so the repair is documented.

When a repair is documented this way, the next incident on the same rail starts with a baseline that someone already checked. That saves time, and it stops the same fault from being rediscovered from scratch. A future engineer who reads the bundle can tell what was broken, what was changed, and what proved the repair.

---

### Commands and configurations that matter

The commands in this section follow the same order as the investigation. Start with the inventory. Then check the Subnet Manager and the routes. Then sample the counters and the optics, and finally check the UFM API. Each block is marked `(untested here)`, because these commands were not run against a live fabric in this build. Run them on a maintenance host that has the right access, and save the output before you change anything.

#### 1. Host and fabric inventory bundle

Run these commands first. They take a snapshot of the host and the fabric before anything changes. The snapshot is the reference you will compare against after any repair. Create one folder per incident, so every snapshot has a clear home.

```bash
# Create a read-only timestamped inventory workspace (untested here)
mkdir -p volume08-lab01/{host,fabric,versions}
date --iso-8601=seconds | tee volume08-lab01/timestamp.txt
uname -a | tee volume08-lab01/versions/kernel.txt
ofed_info -s | tee volume08-lab01/versions/ofed.txt

# Enumerate local RDMA verbs devices, firmware, and queue-pair limits (untested here)
ibv_devices | tee volume08-lab01/host/ibv-devices.txt
ibv_devinfo -v -d mlx5_0 | tee volume08-lab01/host/ibv-devinfo-mlx5_0.txt

# Compare decimal (`ibstat`) and hex (`ibstatus`) port state + OS netdev mapping (untested here)
ibstat | tee volume08-lab01/host/ibstat.txt
ibstatus | tee volume08-lab01/host/ibstatus.txt
ibdev2netdev | tee volume08-lab01/host/ibdev2netdev.txt
show_gids 2>/dev/null | tee volume08-lab01/host/gids.txt || true
lspci -nn | grep -i -E 'infiniband|network' | tee volume08-lab01/host/pci-devices.txt
numactl --hardware | tee volume08-lab01/host/numa.txt

# Subnet-wide node, switch, and link discovery from an authorized management host (untested here)
ibhosts | tee volume08-lab01/fabric/ibhosts.txt
ibswitches | tee volume08-lab01/fabric/ibswitches.txt
ibnodes | tee volume08-lab01/fabric/ibnodes.txt
ibnetdiscover -p | tee volume08-lab01/fabric/ibnetdiscover-ports.txt
iblinkinfo | tee volume08-lab01/fabric/iblinkinfo.txt
```

The commands write each output into the folder, so the snapshot survives the session. Keep the timestamp file with the rest. The timestamp is what lets you line this snapshot up with the switch logs later.

#### 2. Subnet Manager, addressing, path tracing, and `smpquery` against `saquery`

These commands check the Subnet Manager, test reachability to a node, and trace a path through the switches. Run them from the management host, and read the outputs in the order they appear. The first command tells you who is in charge. The later ones test the paths that the Subnet Manager programmed.

```bash
# Verify authoritative Master SM (`state 3 SMINFO_MASTER`, `priority 15`, climbing `activity count`; untested here)
sminfo

# Resolve port LID range / GID and test IB management-datagram reachability (untested here)
ibaddr -C mlx5_0 -P 1 914
# On target node (LID 914): ibping -S  |  ibsysstat -S
ibping -c 5 914
ibsysstat 914 host
ibsysstat 914 cpu

# Compare live node VL15 SMP response (`smpquery`) against SM cached SA database (`saquery`; untested here)
smpquery -C mlx5_0 -P 1 nodedesc 914
saquery -C mlx5_0 -P 1 914
smpquery -C mlx5_0 -P 1 pkeys 12 1

# Trace hop-by-hop path and inspect switch Linear Forwarding Table (`LFT`; untested here)
ibtracert 12 81
ibroute 44 | head -n 30
```

Compare each reply with the baseline before you act.

Keep a short note of the comparison in the incident log. Write the value you expected, the value you received, and the decision you made. A reader who joins the incident later can then follow the reasoning without rerunning the commands. A reachable node with a stale database record is a different problem from an unreachable node. The comparison is what tells you which one you have.

#### 3. Hardware counter change collection, optical DDM (`mlxlink`), `ibdiagnet`, and safe port isolation

Take counter snapshots without a reset, check optical health, and fence a port only after the evidence is saved. Fencing means disabling the port, so that it stops flapping and disturbing the subnet. It is a deliberate step, and it should happen only after the snapshots exist.

```bash
# Capture read-only before/after counter snapshots WITHOUT `-R` reset (untested here)
perfquery -x 44 12 > /tmp/port12_t0.txt
ibqueryerrors --counters > /tmp/fabric_errors_t0.txt
sleep 300
perfquery -x 44 12 > /tmp/port12_t1.txt
ibqueryerrors --counters > /tmp/fabric_errors_t1.txt
diff -u /tmp/port12_t0.txt /tmp/port12_t1.txt

# Inspect low-level SERDES BER (`-c`), optical transceiver DDM (`-m`), and JSON (`--json`; untested here)
mst start && mst status -v
mlxlink -d mlx5_1 -c -m
mlxlink -d mlx5_1 -c -m --json > /tmp/mlx5_1_mlxlink.json

# Run multi-stage fabric-wide `ibdiagnet` audit (untested here)
ibdiagnet -o /var/tmp/ibdiagnet2 --ber_test --pm_pause_time 30

# Safely fence (`disable`) a flapping switch port after capturing evidence, then re-enable after cable swap (untested here)
ibportstate 44 4
ibportstate 44 4 disable
# After physical optic/cable replacement and `mlxlink` verification:
ibportstate 44 4 enable
```

Save each snapshot in a place that survives the session. The temporary files in this example are not kept after a reboot. The fence command is the only one here that changes the fabric, so run it only after the evidence bundle is complete.

Fencing is a deliberate action. It should have a named owner and a rollback plan. Write down the command that re-enables the port before you disable it, so the reversal is ready when the cable is replaced.

#### 4. NUMA-pinned pairwise RDMA baseline and UFM Enterprise REST API

Pin the benchmarks to the HCA's local NUMA node, and query the UFM REST API for fabric health. The benchmark tells you what the path can carry. The REST API tells you what UFM has already noticed. Compare both with the baseline before you decide anything.

```bash
# Pin host-memory RDMA latency & bandwidth benchmarks to the HCA's local NUMA node (untested here)
# On server (NUMA 0): numactl --cpunodebind=0 --membind=0 ib_write_lat -d mlx5_0 -i 1 -F
# On client (NUMA 0):
numactl --cpunodebind=0 --membind=0 ib_write_lat -d mlx5_0 -i 1 -F <server-hostname>
numactl --cpunodebind=0 --membind=0 ib_write_bw -d mlx5_0 -i 1 --report_gbits -D 10 <server-hostname>

# Query UFM Enterprise REST API for fabric health, active alarms, and P_Key partitions (untested here)
curl -sk -u admin:<password> https://ufm-vip.cluster.local/ufmRest/app/ufm_version
curl -sk -u admin:<password> https://ufm-vip.cluster.local/ufmRest/app/events
curl -sk -u admin:<password> https://ufm-vip.cluster.local/ufmRest/resources/pkeys
```

Start with the inventory bundle, and keep its output before you run any command that changes state.

Benchmarks and REST queries are read-only, but they still generate traffic. Running them during a busy window can add load to the same links you are trying to measure. Schedule them for a quiet window whenever the job allows it, and note the load in the log, so the result is read in context.

---

### How it fails

Each failure below has a symptom that the application team sees, a gate that proves the cause, and a fix that matches the proof. The table lists six failure modes you are likely to meet. Each row gives what you see, the gate and tool that prove the cause, and the fix. Read the table as a set of stories, where each row starts with a complaint and ends with a repair.

Each row also tells you how much evidence you need before you act. Some rows need only one counter. Others need a counter, an optical reading and a route check together. The more evidence a row asks for, the more carefully you should document the decision before the fix goes in.

| Failure mode | Observable symptom | Root-cause diagnosis (gate and tool evidence) | Production remediation |
|---|---|---|---|
| 1. The fabric failed slowly (accelerating physical BER) | Multi-day training throughput declines while every port reports `State: Active` and `LinkUp` on green dashboards | Gate 2 (`perfquery` and `mlxlink`): switch `port 12` `SymbolErrorCounter` climbs from `Day 1: 4` to `Day 4: 890` (`+886`, `295.33` per day) to `Day 7: 41,200` (`+40,310`, `13,436.67` per day, a `45.5x` acceleration). `LinkDownedCounter` goes `0`, then `3`, then `11`, and `mlxlink -m` shows `Rx Power` below `-14 dBm`. | Fence the port (`ibportstate <lid> 12 disable`). Clean or replace the transceiver or cable, using the serial number from `mlxlink -m`. Alert on counter rate and acceleration, not on a static `Active` state. |
| 2. Silent lane-width degradation (`1x` against `4x` NDR) | Distributed training step time varies by more than `20%`, or `NCCL` times out under load. `ibstat` still prints `State: Active`. | Gate 2 (`iblinkinfo`, `ibstatus` and `mlxlink`): one lane fails training after a cable replacement. The port negotiates `1x` width (`100 Gbps`) instead of `4x` (`400 Gbps`), which bottlenecks every collective that crosses that rail. | Find all ports below `4x` with `iblinkinfo` or `ibdiagnet`. Reseat or replace the damaged cable. Verify that `4x` width is restored. Alert whenever the negotiated width is below the BOM design width. |
| 3. Port stuck in `State: Initializing` (`Base lid: 0`) | The switch cage LED is solid green and shows `Physical state: LinkUp`, but the node cannot join IPoIB or `NCCL` collectives. | Gate 3 (`ibstat`, `sminfo`, and `smpquery` against `saquery`): the physical layer succeeded, but `State: Initializing` and `Base lid: 0` show that the Subnet Manager has not programmed the port. The cause is zero active masters in `sminfo`, a frozen `activity count`, or a broken VL15 path. | Check `sminfo` and the UFM or OpenSM logs. Compare `smpquery nodedesc <lid>` with `saquery <lid>` to confirm SM reachability. Then trigger a controlled sweep. |
| 4. Pure lossless congestion mistaken for a bad cable | Throughput drops under multi-job concurrency, and engineers prepare to replace a clean optical cable. | Gate 4 and Gate 5 (`perfquery`): switch `port 3` shows `PortXmitWait = 998,432` (or `184,320` against `41` on the sibling `port 7`), while `SymbolErrorCounter = 0` and `LinkDownedCounter = 0`. | Do not replace the cable. Follow the `PortXmitWait` gradient downstream to the root of the congestion tree (ports 3 and 4, at `51,204` and `47,890`). Verify `AR_group` and `ar_sl_mask`, or fix the placement of `2:1` oversubscribed jobs. |
| 5. Host RDMA passes (`ib_write_bw`), but GPU RDMA and collectives degrade | Pairwise host-memory `ib_write_bw` reaches `397.62 Gbps`, but GPU collectives run at half speed, with high CPU system time. | Gate 6 (`numactl`, `nvidia-smi topo -m`, and the Lab 04 degraded-path test): the process or GPU is bound to `NUMA node 1`, while `mlx5_0` is attached to `NUMA node 0`. Or `nvidia-peermem` or container access to `/dev/infiniband` is missing, which forces host-staged copies. | Pin the rank CPU, memory and GPU affinity to the HCA's local NUMA domain (`numactl --cpunodebind=0 --membind=0`). Verify `PIX` or `NODE` GPUDirect DMA-BUF registration. |
| 6. UFM or OpenSM standby failover config drift | The fabric survives a primary UFM appliance reboot, but cross-rack `AllReduce` slows down, or tenant jobs lose connectivity after the takeover. | Gate 3 and Gate 4 (`evaluate_ufm_enterprise_ha`, `sminfo`, and `ibroute`): the standby SM (`priority 8` or `14`) took over `SMINFO_MASTER` with a drifted `opensm.conf` (`minhop` instead of `ar_ftree`), or with a stale `partitions.conf` checksum. | Enforce identical SHA-256 checksums for `opensm.conf` and `partitions.conf` on both UFM HA appliances, through `DRBD` or Base Command Manager configuration overlays. Run scheduled SM failover game days. |
| 7. Reading `ibstat` alone for lane width | The team says the port is fine, because `ibstat` shows a healthy-looking rate, but a job is slow. | The bare `Rate: 56` integer hides whether the link is `4x` or `1x`. The `ibstatus` line `(4X FDR)` shows the width. | Read `ibstatus` or `iblinkinfo` to see the width text, and compare it with the design width in the BOM. |
| 8. Counters read from the wrong device | An engineer reads `ethtool -S eth0` counters for an InfiniBand job, and sees nothing wrong. | `ibdev2netdev` shows that the InfiniBand device is `mlx5_1` on `ib0`. The Ethernet counters on `eth0` belong to a different card. | Run `ibdev2netdev` first, then read the counters for the device that carries the job traffic (`perfquery` on `mlx5_1`). |
| 9. Clearing counters during triage | After an incident, the baseline is gone, and no one can compute a change. | `perfquery -R` or `ibqueryerrors -k` cleared the cumulative history before anyone saved it. | Save read-only snapshots first. Use the evidence bundle in section 5.3 before any reset. |
| 10. Multi-rail confusion | A LID number is copied from one rail to a command on another rail, and the wrong server is checked. | LIDs are scoped to one subnet, so the same number can mean different servers on different rails. | Always pass `-C` and `-P` on multi-rail hosts, and record which rail each number came from. |

Start with the row whose symptom matches what your jobs show, then walk the gate it names.

When two rows seem to match, do not guess which one is right. Walk the gates named by both rows, starting from the lowest, and let the first failing gate decide. The method is designed to make that choice mechanical.

---

### Hands-on lab

This part's deterministic verification lab runs locally, using only the Python 3 standard library. It checks the logic in `code/part12/infiniband_diagnostics_ufm.py` and `code/part12/infiniband_diagnostics_ufm_lab.py`. Those files are not part of this book, so you need the source repository to run them. You can run it on a GPU node, or on any Linux or macOS workstation. It runs twenty-eight self-checks. Those cover every diagnostic utility, the counter change equation, the optical DDM thresholds, the Subnet Manager audit, the UFM High Availability rule, and the seven-gate troubleshooting scenario. The lab does not touch any hardware, so it is safe to run anywhere. Its job is to confirm that the rules you have just read agree with the code.

A useful way to use the lab is to change one input at a time and watch which check fails. That exercise shows you how each rule connects to a result. That is easier to remember than a list of rules read once.

Run the lab with this command.

```bash
python3 -B code/part12/infiniband_diagnostics_ufm_lab.py
```

Each check prints one line, marked PASS or FAIL, and the run ends with a summary. The expected output looks like this. The steps in this section were not run on a live fabric, so the block below is the reference for what a clean run should print.

```text
=== Lab: InfiniBand Diagnostics, UFM and Operations ===
  [PASS] Addressing and IPoIB: 49,151 unicast LIDs (0x0001..0xBFFF), multicast 0xC000..0xFFFE, permissive 0xFFFF, GID 0xFE80/0xFEC0/0xFF, 16 VLs (VL15 SMP, 64B credit), 20B IPoIB MAC (4KB datagram / 64KB connected)
  [PASS] Generation bandwidths: SDR (8/24G), DDR (16/48G), QDR (32/96G), FDR (54.4/163.2G), EDR (100/300G), HDR (200/600G), NDR (400/1200G), XDR (800/2400G), GDR (1600/4800G)
  [PASS] ibstat vs ibstatus formatting: Port 1 Base LID 913 == 0x391, SM LID 43 == 0x2b; Port 2 Base LID 1361 == 0x551, SM LID 698 == 0x2ba
  [PASS] OFED / MFT utility taxonomy: all 27 diagnostic utilities cataloged; only `mlxconfig` and `ibportstate` flagged as state-mutating
  [PASS] HCA and port inventory (`MT4129` ConnectX-7): fw 28.39.2048, vendor 0x02c9, GUID 0x08c0eb0300f1a2c3, max_qp 262,144, max_qp_wr 32,768, max_sge 30, Base lid 12, SM lid 1, cap_mask 0x2651e848
  [PASS] Historical scar tissue (`perfquery <lid> 9` over 300 s): SymbolErrorCounter 12,034 -> 12,034 (delta=0) classified as HISTORICAL_SCAR_TISSUE
  [PASS] Pure congestion (`switch port 3`): PortXmitWait delta=998,432 with SymbolErrorCounter=0 & LinkDownedCounter=0 classified as PURE_CONGESTION
  [PASS] Physical link fault (`switch port 4`): SymbolErrorCounter=41 & LinkDownedCounter=2 classified as FLAPPING_LINK_FAULT
  [PASS] perfquery PortXmitDiscards delta=250 classified as ROUTING_OR_POLICY_DISCARD (LFT, P_Key, MTU, or HoQ lifetime drop)
  [PASS] PortXmitData 4-octet conversion: Port 5 (5,368,709,120 words = 21,474,836,480 B) vs Port 7 (268,435,456 words = 1,073,741,824 B) = 20.0:1 ratio
  [PASS] Fabric failed slowly (port 12): Day 1 (4) -> Day 4 (890, +886 = 295.33/day) -> Day 7 (41,200, +40,310 = 13,436.67/day) = 45.5x acceleration, LinkDowned 0->3->11
  [PASS] mlxlink -d mlx5_1 -c -m healthy baseline: IB-EDR 4x, mask 0x3f, 12824.8 min, BER 15E-255, 850nm VCSEL 10m 2.5W, 38C [-10..80], 3255.2mV [3100..3500], 6.750mA [5.492..8.5], Rx/Tx 0 dBm -> HEALTHY
  [PASS] mlxlink degraded lane 2 Rx optical power (-16.8 dBm < -14.0 dBm floor): rx_power_in_spec=False -> OPTICAL_POWER_OUT_OF_SPEC
  [PASS] Width degradation: Active port negotiated at 1x instead of 4x classified as LANE_WIDTH_DEGRADED
  [PASS] smpquery vs saquery on LID 914 (`n51001 HCA-1`, GUID 0x0012345600003740): detects consistent SA, stale SA record, and unreachable SM
  [PASS] ibdiagnet multi-stage parser: clean 8-stage run passes (0 errors), degraded run pinpoints first failing stage ('Links Check') and tallies 7 errors
  [PASS] Post-maintenance topology drift audit: detects 1 missing link, 2 swapped rail cables, and 1 width-downgraded (1x@400G) link
  [PASS] UFM Enterprise HA and sminfo election: priority 15 master (GUID 0x0002c903004a1b20, activity 184,223, state 3, Trap 128) is HA ready; tie-breaker selects lowest GUID and flags config drift
  [PASS] superpod-b200-dc UFM appliance and cabling: 458 kW/SU, 1 UFM appliance displaces 1 node (31, 63, 95, 127 nodes; 248, 504, 760, 1,016 GPUs; 1,020 node + 1,024 ISL cables at 4 SUs; DAC <=5m/3m, AOC <=30m, 90% margin)
  [PASS] superpod-gb300-ra Quantum-X800 scaling: 144-port Q3400-RD at 800 Gbps scales across 2, 4, 8, 16 SUs (1,152, 2,304, 4,608, 9,216 GPUs; 16..128 leaves; 8..72 spines)
  [PASS] Base Command Manager (sections 3.6.3 and 7.5): ibnet 10.149.0.0/16, Topograph HTTPS port 49021, timeout 20s, 12 attempts, 15s wait, 26 Prometheus measurables
  [PASS] ib_write_lat percentile audit (2B, 1000 iters): typical 1.58 vs 1.55 us (1.02x, looks healthy), but p99 is 2.90 vs 1.71 us (1.70x) and p99.9 is 5.77 vs 1.98 us (2.91x -> tail_is_degraded)
  [PASS] 7-gate triage Gate 2: stops at GATE_2_PHYSICAL when width or errors fail, even if higher layers also report timeouts
  [PASS] 7-gate triage Gate 3: stops at GATE_3_SM_CONTROL when port is LinkUp but stuck in Initializing (Base lid: 0)
  [PASS] 7-gate triage Gate 4: stops at GATE_4_ROUTING_PKEY when P_Key or LFT route is invalid
  [PASS] 7-gate triage Gate 5: stops at GATE_5_HOST_RDMA when host-memory ib_write_bw or ib_write_lat fails below GPUDirect
  [PASS] 7-gate triage Gate 6: stops at GATE_6_GPUDIRECT_NUMA when host RDMA passes but GPU and NUMA locality is remote
  [PASS] 7-gate triage Gate 7: reaches GATE_7_APPLICATION only after Gates 1-6 match baseline

Summary: 28 passed, 0 failed
```

If the summary reports any failures, start with the first FAIL line.

A failure in an early check often explains failures that appear later in the list. Fix the first one, rerun the lab, and only then look at the rest. Reading the list from the top keeps the work in the same order as this part. The check name tells you which section owns the rule, so reread that section before you change any code.

---

#### Common mistakes (part 6.28)

These mistakes are the ones that cost the most time on a real fabric. Each one feels reasonable at the moment someone makes it, which is why they keep coming back.

1. Clearing counters before you capture a change. Resetting hardware counters with `perfquery -R` or `ibqueryerrors -k` during an incident erases the cumulative error and wait history. That history proves which port degraded. The reset also blinds peer engineers and UFM Telemetry collectors. Take two read-only snapshots separated by a fixed window, and compute the difference. A window is a set number of seconds, chosen before you start, so the two snapshots can be compared fairly. Most of the time, a window of a few minutes is enough to show an active fault. Shorter windows can miss a burst. Longer windows can blend two events into one number. Write the window length next to the result, so that someone else can reproduce the rate later.
2. Replacing optical cables based on a single non-zero cumulative total. A counter of several thousand on a switch port that has been up for weeks may have a current change of zero. A port with a modest total can still be failing actively if its daily error rate has accelerated forty-five-fold. Alert on the rate of change and the acceleration, not on the raw total.
3. Tuning collective timeouts while a physical port runs at single-lane width. In the opening production incident, raising the collective retry and timeout variables only made the job hang longer before it aborted. The physical link at Gate 2 was already degraded. No amount of higher-layer tuning could restore the lost bandwidth. A timeout only changes how long you wait, not how fast the wire is.
4. Relying on `ibstat` alone for link width, or on typical latency alone in `ib_write_lat`. On many adapters, `ibstat` prints an active state and a rate number. It does not flag a four-lane port that fell back to one lane. When you check the lane width, use `iblinkinfo`, `ibstatus` or `mlxlink`. A normal typical latency can also hide a nearly threefold regression in the tail percentile.
5. Running `ibping` without starting the target server, or using `ifconfig` on `ib0`. Unlike ICMP ping, both `ibping` and `ibsysstat` need a user-space management datagram server, started with `-S`, on the destination node first. IP over InfiniBand hardware addresses are twenty bytes long, and legacy `ifconfig` truncates them. Inspect InfiniBand network interfaces with `ip addr`.

---

### Exercises

Work through the six exercises below. They use the functions in the source lab code, `code/part12/infiniband_diagnostics_ufm.py`, and the test cases in `code/part12/infiniband_diagnostics_ufm_lab.py`. That code is not part of this book. Every input parameter, counter snapshot, optical DDM reading and topology table sits in the reference table that follows the list. Read the reference table once before you start, so you know where each input lives.

1. You begin with the OFED utility selection and addressing audit. For Exercise 1 in the table below, convert the decimal LIDs from `ibstat` to the hexadecimal format shown by `ibstatus`. Explain why the effective four-lane FDR user bandwidth is lower than the raw rate. State what the two different Subnet Manager LIDs prove about the cabling. Then classify all three `smpquery` against `saquery` outcomes on `LID 914`.
2. Next, classify the counter changes. For Exercise 2 in the table below, classify the root cause and state the correct fix for each of the four switch ports. Then compute the three-day changes, the daily error rates and the exact acceleration factor for switch port twelve.
3. Then audit the SERDES BER and optical DDM link budget. For Exercise 3 in the table below, verify why the baseline `mlxlink` module telemetry evaluates as healthy. Then determine the health classification when Lane 2 reports degraded optical receive power and raw errors, or when an NDR port trains at single-lane width.
4. Check the multi-stage fabric audit and the post-maintenance topology drift. For Exercise 4 in the table below, evaluate the six-stage `ibdiagnet` summary. State whether the fabric is healthy, which stage failed first, and the total error count. Then compare the expected four-link rail map against the post-maintenance `iblinkinfo` snapshot. Identify the missing, swapped and width-downgraded links.
5. Next, work through the UFM High Availability election and the SuperPOD scaling. For Exercise 5 in the table below, determine which UFM appliance wins master election, and whether High Availability is ready, in both scenarios. Then explain the DGX B200 and DGX GB300 SuperPOD scaling numbers. Then explain how Base Command Manager updates the Slurm topology configuration.
6. Finish with the seven-gate bottom-up triage and the percentile latency audit. For Exercise 6 in the table below, compute the typical, 99th percentile and 99.9th percentile latency ratios. Explain why average latency misleads operators. Then identify the exact stopping gate and layer number for each of the five incident profiles.

The reference table holds every input for the six exercises.

| Exercise | Input scenario | Parameters and telemetry values |
|---|---|---|
| Exercise 1 (Part A) | `ibstat` against `ibstatus` on `MT4113` (`FW 10.12.1100`) | Port 1: `Base lid: 913`, `SM lid: 43`, `Rate: 56`. Port 2: `Base lid: 1361`, `SM lid: 698`, `Rate: 56`. FDR raw lane rate `14.0625 Gbps` with `64b/66b` encoding (`54.4 Gbps` at `4x`, `163.2 Gbps` at `12x`). |
| Exercise 1 (Part B) | `compare_smpquery_and_saquery` on `LID 914` (`n51001 HCA-1`, `GUID 0x0012345600003740`) | Case (i): `smpquery` and `saquery` both return `n51001 HCA-1`. Case (ii): `smpquery` returns `n51001 HCA-1`, while `saquery` returns `n50999 HCA-1`. Case (iii): `smpquery` succeeds, while `saquery` times out. |
| Exercise 2 (Part A) | `audit_perfquery_counter_deltas` across four switch ports | (i) `port 9` over `300 s`: `SymbolErrorCounter` `12,034` to `12,034`, `PortXmitData` `0` to `5,368,709,120` words (`21,474,836,480` B). (ii) `port 3` over `60 s`: `PortXmitWait` `0` to `998,432`, `SymbolErrorCounter = 0`, `LinkDownedCounter = 0`. (iii) `port 4` over `60 s`: `PortXmitWait` `0` to `2,109`, `SymbolErrorCounter` `0` to `41`, `LinkDownedCounter` `0` to `2`. (iv) `port 11` over `60 s`: `PortXmitDiscards` `10` to `260` (`+250`). |
| Exercise 2 (Part B) | `evaluate_error_rate_acceleration` on switch `port 12` | `SymbolErrorCounter`: `Day 1: 4`, `Day 4: 890`, `Day 7: 41,200`. `LinkDownedCounter`: `0`, then `3`, then `11`. |
| Exercise 3 (Part A) | Baseline `mlxlink -d mlx5_1 -c -m` (`evaluate_mlxlink_module_health`) | `IB-EDR`, `4x`, speed mask `0x0000003f`, `12,824.8 min`, `BER = 15E-255`, `850 nm` VCSEL, `10 m`, `2.5 W`, `38 C` `[-10..80]`, `3255.2 mV` `[3100..3500]`, `6.750 mA` `[5.492..8.5]`, `Rx 0 dBm` `[-14..6]`, `Tx 0 dBm` `[-12..6]` |
| Exercise 3 (Part B) | Degraded lane 2 and width fallback | Lane 2 `Rx Power Current = -16.8 dBm` (`rx_power_dbm_per_lane = (-1.2, -1.4, -16.8, -1.3)`), with `18,420` raw physical errors on lane 2 (`BER = 2E-5`). Or `IB-NDR` negotiated at `1x` instead of `4x`. |
| Exercise 4 (Part A) | `evaluate_ibdiagnet_stages` (`6` stages) | `Discovery`: `(0 warnings, 0 errors)`. `Duplicated GUIDs`: `(0, 0)`. `Links Check`: `(1 warning, 2 errors)`. `Subnet Manager`: `(0, 0)`. `Port Counters`: `(3 warnings, 4 errors)`. `BER Test`: `(0 warnings, 1 error)`. |
| Exercise 4 (Part B) | `audit_topology_against_source_of_truth` | Expected `4`-link `400G` `4x` rail map (`n01` and `n02` to `leaf01` and `leaf02`). The post-maintenance snapshot has `n01:mlx5_0:p1` and `n01:mlx5_1:p1` swapped across leaves, `n02:mlx5_0:p1` trained at `1x@400G`, and `n02:mlx5_1:p1` missing. |
| Exercise 5 (Part A) | `evaluate_ufm_enterprise_ha` | Case (i): `ufm-appliance-01` (`GUID 0x0002c903004a1b20`, `priority 15`, hash `sha256:9f86d08`) and `ufm-appliance-02` (`GUID 0x08c0eb0300f1a2c3`, `priority 8`, same hash). Case (ii): both at `priority 14`, with mismatched hashes. |
| Exercise 5 (Part B) | SuperPOD and BCM `Topograph` scaling | DGX B200 (`458 kW` per SU, `1` to `4` SUs): `1` UFM appliance displaces `1` node, giving `31, 63, 95, 127` nodes (`248, 504, 760, 1,016` GPUs). At `4` SUs there are `1,020` node cables and `1,024` ISLs. DGX GB300 (`2` to `16` SUs, `144`-port `800G` `Q3400-RD`): `1,152` to `9,216` GPUs, `16` to `128` leaves, `8` to `72` spines. BCM `Topograph`: HTTPS port `49021`, `26` measurables, writes the Slurm `topology.conf`. |
| Exercise 6 (Part A) | `evaluate_ib_write_lat_percentiles` (`2` B, `1,000` iterations) | `t_typical = 1.58 µs` against `1.55 µs` baseline. `99% = 2.90 µs` against `1.71 µs`. `99.9% = 5.77 µs` against `1.98 µs`. |
| Exercise 6 (Part B) | `run_seven_gate_bottom_up_triage` (`GATE_1` to `GATE_7`, layers `1` to `7`) | (i) A `1x` width cable causing NCCL timeouts. (ii) A port with `LinkUp` and `State: Initializing` (`Base lid: 0`). (iii) A P_Key mismatch (`0x8021` against `0x8035`). (iv) A host RDMA `p99.9` tail regression. (v) A benchmark bound to `NUMA node 1` while `mlx5_0` is on `NUMA node 0`. |

Start with Exercise 1, and keep the numbers from the table in front of you as you work. Write each intermediate result on its own line, so a slip in one step is easy to find.

---

### Interview angles

Start with how you tell historical scar tissue, active physical degradation, and lossless congestion apart in `perfquery`. Hardware Performance Management Agent counters accumulate monotonically since the last reboot or explicit clear. A high symbol error total with a zero change across a five-minute active workload window is historical scar tissue, so replacing the cable would waste time. When symbol error and link-down changes climb and accelerate across consecutive windows, the cable or transceiver is degrading. Confirm that physical fault by checking per-lane BER and optical power in `mlxlink`. When `PortXmitWait` climbs quickly while symbol and link-down changes stay at zero, the link is clean, and the port is stalling for downstream flow-control credits. Never run `perfquery -R` during triage, because clearing counters destroys the evidence trail.

Next, be ready to explain how UFM fits with OpenSM and the CLI toolkit. UFM does not replace the Subnet Manager or the low-level CLI tools. It is the centralized platform built on top of them. UFM Enterprise supervises the authoritative OpenSM instance, with standby High Availability handover, and runs the SHARP Aggregation Manager for in-network collectives. UFM Telemetry streams hardware counters, congestion metrics and optical DDM sensors into time-series storage, without overloading Virtual Lane 15. UFM Cyber-AI correlates multi-day BER and thermal drift with job placement, so it can predict cable failures before links drop. Engineers still rely on `ibstat`, `sminfo`, `smpquery`, `saquery`, `perfquery`, `mlxlink` and `ibdiagnet` for host-side verification. They also rely on them for any outage where the management plane itself is under investigation.

Finally, you may be asked to walk the seven-gate workflow when a 128-node NCCL job times out. Increasing collective timeout variables only masks the underlying physical or transport fault, and it makes broken jobs hang longer. Walk the seven gates bottom-up, and stop at the first one that fails. At Gate 1, verify inventory against the bill of materials. At Gate 2, confirm four-lane link width and zero physical error changes. At Gate 3, verify a single active master Subnet Manager, with matching `smpquery` and `saquery` records. At Gate 4, check Linear Forwarding Table balance and partition keys. At Gate 5, run NUMA-pinned host RDMA bandwidth and tail latency checks. At Gate 6, verify GPU-to-HCA NUMA locality and GPUDirect DMA-BUF registration. Inspect collective scheduling or rank stragglers at Gate 7, and only after Gates 1 through 6 match the baseline.

In an interview, lead with the gate order, because it shows you stop at the first unproven layer.

A strong answer also says what you would not do. You would not replace a cable before the physical gate fails, and you would not change a timeout before the transport gate is proven. Naming the actions you avoid shows that you understand the method, rather than just reciting it.

---

### Checkpoint questions (part 6.28)

<details>
<summary>**1. Why is a green "port Active" dashboard insufficient for operating an AI InfiniBand fabric?**</summary>

An active port only shows that lane training and the first Subnet Manager admission worked. The port can stay active after it has been negotiated down to single-lane width, or while its symbol errors accelerate. It can also carry a 20-to-1 static routing imbalance, or stall on downstream credit backpressure. A green dashboard can miss all of these.
</details>

<details>
<summary>**2. What is the difference between state, cumulative counters, and rates or deltas in InfiniBand telemetry?**</summary>

State is the port's instantaneous setup: link state, speed, width and assigned LID. Cumulative counters only go up, counting events since the last reset or reboot. Rates and deltas measure change across a time window. They show whether errors or stalls are happening, and whether they are speeding up, right now.
</details>

<details>
<summary>**3. Contrast the counter evidence on switch port 9 with switch port 12 in the counter section of this part.**</summary>

On port 9, the change over five minutes of active traffic is zero. That proves the 12,034 total is historical scar tissue, so the cable needs no replacement. On port 12, the three-day change rises from +886 (295.33 errors per day) to +40,310 (13,436.67 errors per day). That is a 45.5x acceleration, and eleven link-down events came with it. The acceleration shows active physical degradation, so the port must be isolated and the cable replaced.
</details>

<details>
<summary>**4. Why must monitoring systems anchor InfiniBand metrics on 64-bit GUIDs rather than 16-bit LIDs, and what are the four 16-bit LID ranges?**</summary>

Hardware NodeGUID and PortGUID values are burned in permanently. Local IDs are dynamic forwarding addresses, and they can change after a Subnet Manager sweep or a failover. The 16-bit LID space has four ranges: reserved `0x0000`, unicast `0x0001` to `0xBFFF`, multicast `0xC000` to `0xFFFE`, and permissive `0xFFFF`. The permissive LID is used by directed-route management packets on Virtual Lane 15.
</details>

<details>
<summary>**5. How do `ibstat` and `ibstatus` differ when reporting Base lid, SM lid, and link speed on the dual-port MT4113 FDR HCA?**</summary>

`ibstat` prints Base lid and SM lid in decimal. On Port 1 these are `913` and `43`. On Port 2 they are `1361` and `698`. It prints the rate as a bare number. `ibstatus` prints the same LIDs in hexadecimal. On Port 1 these are `0x391` and `0x2b`. On Port 2 they are `0x551` and `0x2ba`. It also shows the default GID, and it prints the explicit width and mode text for four-lane FDR.
</details>

<details>
<summary>**6. What is the difference between `ibhosts`, `ibswitches`, `ibnodes`, `ibnetdiscover`, and `iblinkinfo`?**</summary>

`ibhosts` lists every Channel Adapter host node in the subnet. `ibswitches` lists every switch ASIC. `ibnodes` combines both lists. `ibnetdiscover` crawls the whole subnet over Virtual Lane 15 and outputs the full port-to-port topology graph. `iblinkinfo` prints one line per switch port, showing the negotiated state, speed, lane width and the connected peer.
</details>

<details>
<summary>**7. How do `ibping` and `ibsysstat` work, and why does `ibping` fail if you treat it like ICMP ping?**</summary>

Both `ibping` and `ibsysstat` exchange user-space General Services Interface management datagrams, not kernel ICMP packets. You must start a server daemon on the target node first, with `ibping -S` or `ibsysstat -S`, before you run the client command from another host.
</details>

<details>
<summary>**8. What is the difference between `smpquery` and `saquery` on LID 914, and what does a mismatch between them prove?**</summary>

`smpquery` sends a direct Virtual Lane 15 Subnet Management Packet to LID 914, and reads the live description from the target adapter. `saquery` asks the Subnet Manager's cached Subnet Administration database for the stored node record. If `smpquery` succeeds while `saquery` fails, or returns a different host record, the Subnet Manager database is down, wedged or stale.
</details>

<details>
<summary>**9. How do you distinguish the six primary error, discard, and wait counters in `perfquery`?**</summary>

`SymbolErrorCounter` counts physical lane coding violations. `LinkErrorRecoveryCounter` counts link retraining events. `LinkDownedCounter` counts failed recoveries that dropped the link and triggered an OpenSM Trap 128. `PortRcvErrors` counts corrupted incoming frames. `PortXmitDiscards` counts outbound packets dropped because of invalid routing, partition violations or Switch Head-of-Queue lifetime timeouts. `PortXmitWait` counts clock ticks spent waiting for downstream 64-byte flow-control credits. When the physical error changes are zero, a rising `PortXmitWait` means pure lossless congestion.
</details>

<details>
<summary>**10. Why must you multiply `perfquery` transmit and receive data changes by 4, and why should you pass `-x` on 400G and 800G links?**</summary>

The InfiniBand specification counts `PortXmitData` and `PortRcvData` in 4-octet, or 32-bit, words rather than bytes. So you multiply the word change by four to get bytes. Pass `-x` to select the 64-bit extended counters. Without `-x`, the standard 32-bit data counters wrap at 16 GiB, which takes less than 0.35 seconds on a 400 Gbps NDR link.
</details>

<details>
<summary>**11. In `mlxlink`, what is the difference between Raw Physical BER and Effective Physical BER, and what are the healthy DDM ranges in the `mlxlink` section of this part?**</summary>

Raw Physical BER measures the pre-FEC bit error rate across the SERDES lanes. Effective Physical BER measures the post-FEC residual errors that reach the link layer. On the 850 nm VCSEL module in that section, the healthy readings are 38 C for temperature, 3255.2 mV for voltage, 6.750 mA for bias current, and 0 dBm for both Rx and Tx optical power. All five readings sit inside their hardware alarm brackets.
</details>

<details>
<summary>**12. What stages does `ibdiagnet` execute across a subnet, and which output files does it generate?**</summary>

`ibdiagnet` runs topology discovery, duplicate GUID checks, link speed and width verification, Subnet Manager audits, a timed Performance Manager counter change sweep, BER threshold tests, routing and credit-loop checks, and SHARP tree validation. It writes its output to `/var/tmp/ibdiagnet2/`. Those files include the main log, the CSV database, the link list, the Performance Manager report, the Subnet Manager report, the forwarding database dump and the Mellanox counter file.
</details>

<details>
<summary>**13. How do `ibportstate` and `mlxconfig` differ from the other read-only diagnostic utilities, and how do you safely isolate a flapping switch port?**</summary>

Unlike the read-only inspection tools, `ibportstate` and `mlxconfig` change live port states or non-volatile adapter firmware settings. After you capture a read-only evidence bundle, you isolate a flapping switch port with `ibportstate` and the `disable` action. That stops the port from generating Trap 128 heavy sweeps until the cable is replaced.
</details>

<details>
<summary>**14. Compare NVIDIA UFM Telemetry, UFM Enterprise, and UFM Cyber-AI.**</summary>

UFM Telemetry is the high-frequency streaming collector. It polls hardware counters, congestion metrics, optical DDM sensors and BER, and exports them to Prometheus or Grafana. UFM Enterprise is the full control-plane and management platform. It hosts OpenSM, the SHARP Aggregation Manager, topology-aware congestion maps, unhealthy port policies and the REST API. UFM Cyber-AI is the machine-learning analytics engine. It learns cluster baselines, predicts cable failures from multi-day drift, and correlates job slowdowns with fabric anomalies.
</details>

<details>
<summary>**15. How does UFM Enterprise High Availability handle OpenSM election, and why is configuration checksum parity mandatory?**</summary>

UFM Enterprise High Availability runs across two redundant appliances. It uses DRBD replicated storage and a floating Virtual IP. OpenSM elects the instance with the highest priority, from 0 to 15, and breaks equal-priority ties by the lowest numerical 64-bit Port GUID. Both appliances must keep identical checksums for `opensm.conf` and `partitions.conf`. That way, an HA takeover does not change the active routing engine or drop tenant partitions.
</details>

<details>
<summary>**16. How are UFM appliances and cables sized in the DGX B200 and DGX GB300 SuperPOD reference architectures?**</summary>

In a DGX B200 SuperPOD, each Scalable Unit draws 458 kW. One UFM appliance in the first SU displaces one compute node. That layout gives 31, 63, 95 and 127 compute nodes, or 248, 504, 760 and 1,016 GPUs, across one to four SUs. It needs up to 1,020 node cables and 1,024 ISLs. In a DGX GB300 SuperPOD, 144-port 800 Gbps Q3400-RD switches build a two-layer fat tree. It scales across 2, 4, 8 and 16 SUs, which is 1,152 to 9,216 GPUs, with 16 to 128 leaves and 8 to 72 spines.
</details>

<details>
<summary>**17. How does NVIDIA Base Command Manager integrate InfiniBand and fabric topology with Slurm?**</summary>

Base Command Manager provisions IP over InfiniBand on `ibnet` and manages OpenSM through the `subnetmanager` role in `cmsh`. Its `topograph` daemon listens on HTTPS port 49021 and exports 26 Prometheus measurables. It also generates the Slurm `topology.conf` file, which lets Slurm schedule topology-aware jobs.
</details>

<details>
<summary>**18. State the seven gates of the bottom-up InfiniBand troubleshooting workflow in exact order.**</summary>

In bottom-up order, the seven gates are Gate 1 Inventory and Recent Change, Gate 2 Physical and Link State, Gate 3 Subnet Management Control Plane, Gate 4 Routing and Partitioning, Gate 5 Host-Memory RDMA, Gate 6 GPUDirect RDMA and PCIe or NUMA Locality, and Gate 7 Collective and Application Layer.
</details>

<details>
<summary>**19. Why does the `ib_write_lat` trace in the percentile section fail Gate 5, even though its typical latency is within 2% of baseline?**</summary>

Typical latency is 1.02x baseline (1.58 µs against 1.55 µs), so it looks healthy on its own. The 99% percentile is 1.70x baseline (2.90 µs against 1.71 µs). The 99.9% percentile is 2.91x baseline (5.77 µs against 1.98 µs). Synchronized collectives wait for the slowest rank at every barrier. So tail stalls in host-memory RDMA point to a transport or fabric problem below GPUDirect and NCCL.
</details>

<details>
<summary>**20. How do you inject a safe, reversible, process-scoped fault to validate the troubleshooting runbook on a shared cluster without touching switch ports?**</summary>

Bind the `ib_write_bw` or `ib_write_lat` benchmark to a remote CPU and memory NUMA node, using `numactl --cpunodebind=1 --membind=1`, when `mlx5_0` sits on NUMA node 0. Gates 1 through 4 stay healthy, so the regression is isolated at Gate 6. Restoring `--cpunodebind=0 --membind=0` returns performance to baseline right away.
</details>

---

## Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means, and a fix. Work through the checks before you change anything. Start with the symptom. Look at the wide picture first, collect evidence, fix the smallest thing you can, and then check that the symptom is gone.

Commands marked `(not verified here)` are standard tools or flags that the source material did not run on a live fabric. Check their flags against your version before you run them.

#### Case 1: ibstat shows a port in Down or Polling, and never reaches Initializing

Situation: a new GPU node was cabled into the InfiniBand rail today. Its job cannot start. On the node, `ibstat` shows `State: Down` and `Physical state: Polling` on `mlx5_2`. The green light on the switch port is off.

What you check first:

1. `ibstat mlx5_2` and `ibstatus mlx5_2` on the node, to read both the physical and the logical state in one pass.
2. `ibdev2netdev` (not verified here) to confirm that `mlx5_2` is the port you think it is.
3. `iblinkinfo` (not verified here) on the switch, to read the far-end port state, speed and width.
4. `mlxlink -d mlx5_2 -c -m` on the node, to check whether the transceiver and the cable answer at all.
5. Physical inspection of the cable seating and the transceiver, with the cable end looked over for dirt.

What the output tells you: `Polling` in the physical state means the port has not found a link partner yet. The node is still searching. `State: Down` is the logical state that goes with it, so no packet can move. If the far-end switch port also shows no link, the fault is in the cable, the optic or the switch port. If the far-end port is up and this node's port still polls, the fault is on the node side, such as a loose or wrong transceiver. Logical `Initializing` only appears after the physical state reaches `LinkUp`, so you do not work on the logical state yet.

The fix: reseat the cable and the transceiver at both ends, and clean the optical end faces. If `mlxlink` still cannot read the module, replace the cable or the transceiver. Run `ibstat` again. Wait for `Physical state: LinkUp`, and then watch the logical state move through `Initializing` to `Active`. Do not reset the switch port until the cable check is done. A reset without evidence makes the next step harder.

#### Case 2: Every new port stays in Initializing, with Base lid 0 and SM lid 0

Situation: after maintenance on the management host, several ports show `Physical state: LinkUp`, but `State: Initializing`, `Base lid: 0` and `SM lid: 0`. Existing jobs still run. New jobs hang at startup.

What you check first:

1. `sminfo` from a management host, to see whether one authoritative master exists, and whether its activity count is still climbing.
2. `ibstat` on one affected node, to confirm the Base LID and SM LID are both zero.
3. On the SM host, check the Subnet Manager service and its log (`systemctl status opensm` and the OpenSM log path are not verified here). If you run UFM, check the UFM HA state in its interface.
4. `smpquery nodedesc <lid>` and `saquery <lid>` for an affected LID that you know is cabled, to test whether the database and the hardware still agree.
5. `ibdiagnet -o /var/tmp/ibdiagnet2`, to run the Subnet Manager stage and see the summary.

What the output tells you: `sminfo` with no master, or with a frozen activity count, means the Subnet Manager is down or stuck. The ports are physically fine. They are waiting for an address from a control plane that is not working. A `saquery` timeout, with a good `smpquery` answer, is the same pattern. It points to a wedged SA daemon. If `sminfo` shows a master but the ports still sit at LID zero, look at the sweep log for a blocked heavy sweep.

The fix: restore one active master Subnet Manager. Before you start it, check that `opensm.conf` and `partitions.conf` match the approved copies, using the checksum comparison from the HA section. If UFM runs as an HA pair, fail over to the healthy appliance. Then watch `ibstat` on the affected ports until `Base lid` is non-zero and `State: Active`. Do not restart the host HCA drivers to fix a Subnet Manager problem.

#### Case 3: Intermittent collective timeouts, with a switch port that shows link-down and symbol-error changes

Situation: a training job reports collective timeouts that come and go. One switch port, on leaf `12`, appears in the `iblinkinfo` output with a state that keeps changing. The team asks whether to replace the cable.

What you check first:

1. `iblinkinfo` (not verified here) on the leaf switch, and filter to the suspect port, to read its current state, speed and width.
2. `perfquery -x <switch-lid> 12` to read the 64-bit counters for that port, and write down every value.
3. Wait five minutes under the same load, and run `perfquery -x <switch-lid> 12` again. Subtract the two readings for each counter.
4. `ibqueryerrors --counters` (not verified here) for a subnet-wide view of ports with non-zero counters, to see whether the problem is isolated.
5. `mlxlink -d <hca-or-switch-device> -c -m` on both ends of the link, to read per-lane BER and the optical power levels.

What the output tells you: if `SymbolErrorCounter` and `LinkDownedCounter` both rise between the two readings, the problem is physical. Compare the rate with the earlier window. A rate that is speeding up points to a failing optic or cable. If the error counters stay flat and `PortXmitWait` rises, the link is clean, and the port is waiting for downstream credits. That is congestion, not a bad cable. Do not replace a cable on congestion evidence alone.

The fix: for a physical fault, save the evidence first, then isolate the port with `ibportstate <switch-lid> 12 disable`. Clean or replace the optic or cable, using the serial number from `mlxlink -m`. Re-enable the port with `ibportstate <switch-lid> 12 enable`, and confirm that the error counter changes are zero under load. For a congestion finding, follow the `PortXmitWait` gradient to the root of the congestion tree instead.

#### Case 4: A fabric-wide ibdiagnet sweep finds a bad cable or optic after maintenance

Situation: a technician moved several cables during a maintenance window. Afterwards, multi-node jobs are slower, and no single port has been flagged by the team. The request is to find the faulty link, not to guess.

What you check first:

1. Run `ibdiagnet -o /var/tmp/ibdiagnet2 --ber_test --pm_pause_time 30` from a management host, and wait for it to finish.
2. Read the stage summary in order, starting from discovery. Note the first stage that reports an error.
3. Open `ibdiagnet2.lst` and `ibdiagnet2.log` in `/var/tmp/ibdiagnet2/`, and find the lines for the failing stage.
4. For the port named in the failing line, run `mlxlink -d <device> -c -m` on the local end, and on the far end if you can reach it.
5. Compare the topology with the rail map from before maintenance, using `ibnetdiscover` (not verified here) on the subnet.

What the output tells you: a Links Check error with a width below `4x` points to a damaged cable or a dirty connector. A BER Test error with normal width points to a marginal optic or DAC. The `mlxlink` output then tells you which lane is bad. One lane with out-of-range Rx power, against normal values on the other lanes, is a dirty or failing optic on that lane. A topology mismatch in the Discovery or Links Check stage points to a swapped cable, not a bad part.

The fix: replace the cable or module that the report names. Record its serial number from `mlxlink -m` in the change log. Then rerun the same `ibdiagnet` command, and confirm that every stage passes. Fix the first failing stage first, and only then check the later ones.

#### Case 5: One node shows about a quarter of the bandwidth that its peers show

Situation: `ib_write_bw` between two nodes shows about `100 Gbps`. Its peers, on the same rail, show about `400 Gbps`. Collectives that touch this node run slowly, and the node is the slowest in every step.

What you check first:

1. `ibstatus` on the slow node, and on a healthy peer, to compare the `rate` line for the same device.
2. `iblinkinfo` (not verified here) for the switch port that connects to the slow node, to read the negotiated width and speed from the far end.
3. `mlxlink -d <device> -c` on the slow node, to read the speed mask, the cable speed and the lane status.
4. `ibv_devinfo -v -d mlx5_0`, to check `active_mtu`, `phys_state` and `state` on the slow node.
5. `ibdev2netdev` (not verified here), to confirm that the device you tested is the one that carries the job traffic.

What the output tells you: `100 Gb/sec` with a width of `1X` means that only one lane trained, so the link is degraded. A `100 Gb/sec` result with a width of `4X` means the link trained at a lower speed generation than the design, so the cable or the firmware speed setting needs a look. If `phys_state` is not `LINK_UP`, the cause is the physical link, not the bandwidth tuning. An `active_mtu` of `2048` does not explain a bandwidth drop by itself. It causes a QP to RTR failure, if the requested path MTU is higher.

The fix: for a width fault, clean and reseat the cable and the optics, or replace the cable, and confirm that `ibstatus` shows `4X` at full rate. For a speed-generation mismatch, check the cable's supported speed mask in `mlxlink`, and replace a cable that cannot carry the design speed. Do not change adapter firmware with `mlxconfig` during the incident unless the change is approved. Rerun `ib_write_bw` with NUMA pinning, and compare the result with the peers.

#### Case 6: UFM raises a burst of alarms and the on-call engineer must triage them

Situation: UFM shows dozens of alarms within ten minutes. They include port health alarms, a Trap 128 storm and one event that says the Subnet Manager role moved. The on-call engineer must decide what to act on first, and what to leave alone.

What you check first:

1. Open the UFM events list through the REST API, for example `curl -sk -u admin:<password> https://ufm-vip.cluster.local/ufmRest/app/events`, and sort the alarms by time. The address and the password must come from your own environment.
2. `sminfo`, to check that exactly one master exists, and that the role change finished. A master that is stable is more important than any single port alarm.
3. The ports resource through the REST API, for example `/ufmRest/resources/ports`, to map each alarm to a LID or PortGUID. Use PortGUID, because LIDs can change after a sweep.
4. `ibnetdiscover` (not verified here), to confirm that the topology names match the alarm names.
5. The counter history from UFM Telemetry, for the alarming ports. Look at the change, not the total.

What the output tells you: a Trap 128 storm that follows a `LinkDownedCounter` rise is a physical problem on the ports that dropped. The storm is the result, not the cause. A Subnet Manager role change with a stable master and a short gap in the events is a control-plane event that has ended. A P_Key or partition alarm points at the partition configuration, not at the cables. Alarms that all share one rail, leaf or switch point at that shared part.

The fix: work the gates from the bottom. Start with the physical alarms on the earliest port in time, and isolate that port only after the evidence is saved. Check the Subnet Manager state, and confirm that the HA checksums match. Acknowledge or close each alarm only after its gate has a recorded result. Afterwards, update the alert thresholds so they use the rate of change, and archive the incident evidence bundle with the alarm export.

---

