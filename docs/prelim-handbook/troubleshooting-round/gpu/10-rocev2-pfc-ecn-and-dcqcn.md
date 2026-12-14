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

![RoCEv2: ECN, DCQCN and PFC](/img/tr/gpu-10/10-roce-ecn-pfc.jpg)

*Figure 6.24.1. ECN marking, CNP, DCQCN rate cuts, PFC as the safety net, and checks.*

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

The four things that go wrong most often are a straggler that stalls a collective, a wrong GID index, congestion inside the Clos fabric, and ECN, PFC and buffer thresholds set in the wrong order. The sections below explain the last three, and the failure tables later in this chapter give the symptoms.

### 3. Six Clos congestion points, ECN and PFC

![RoCEv2: PFC, ECN and DCQCN](/img/tr/gpu-10/01-pfc-ecn-dcqcn.jpg)

*Figure 6.24.1. How PFC, ECN and DCQCN work together, and the three failure patterns.*

If you design a non-blocking, 1:1 non-oversubscribed Clos fabric with 400 Gbps or 800 Gbps links, you may expect congestion to disappear. During distributed training, however, synchronized GPUs burst elephant flows at line rate, and only a few flows are involved. Those bursts cause hash collisions and endpoint incast bottlenecks at six distinct locations across 3-stage and 5-stage Clos fabrics. Incast means many senders converge on one receiver at once. A non-oversubscribed design guarantees enough total capacity, but it does not guarantee that the capacity is spread evenly across the links that a burst happens to use.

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

### Common mistakes (part 6.24)

These five slips are easy to make at the start, so watch for them as you work through this part.

1. Treating a successful `ping` as proof that a RoCEv2 path is healthy. Standard ICMP `ping` tests 64-byte packets over whatever interface the kernel routing table selected. It never exercises GID table selection, the 9000-byte jumbo MTU, DSCP-to-CoS queue mapping, or GPUDirect PCIe locality. A passing ping only tells you that the IP path exists. It does not tell you that the RDMA path works. Treat ping as the first check in a short list, and never as the last one. The RDMA-specific checks in this part are the ones that catch the failures that matter for training.
2. Hard-coding a numeric GID index across all cluster nodes. The kernel assigns GID indices dynamically as interfaces and VLAN sub-interfaces come up. Index 2 on one node can therefore map to a different VLAN, or to a RoCEv1 entry on a peer. Resolve the GID index from semantic attributes instead, including protocol version, network device and IPv4 address.
3. Setting ECN marking thresholds above PFC `XOFF`, or setting `XOFF` equal to the maximum buffer. If the ECN threshold sits above `XOFF`, PFC pauses the entire traffic class before DCQCN ever sends a Congestion Notification Packet. If `XOFF` equals the maximum buffer with zero headroom, in-flight packets drop while the pause frame travels upstream.
4. Resetting live interface or switch counters during an active investigation. Clearing shared hardware counters destroys the historical baselines that other operators and monitoring agents depend on. Record UTC timestamps with `date -u`, and compute counter deltas between snapshots instead.
5. Running `tcpdump` on a host ConnectX interface and expecting to see hardware-offloaded RoCEv2 payloads. Hardware-offloaded RDMA bypasses the Linux kernel networking stack completely, so `tcpdump` never sees that traffic. Use `ibdump` on the RDMA device, or configure switch port mirroring filtered on UDP port 4791, to inspect InfiniBand transport headers and CNPs.

---

### Checkpoint questions (part 6.24)

<details>
<summary>**1. Why does RoCEv2 scale better than TCP-based storage or data transports across thousands of GPUs, and what networking challenge does its traffic pattern introduce?**</summary>

RoCEv2 wraps InfiniBand transport headers inside UDP and IP frames on destination port 4791. The NIC handles segmentation and Direct Memory Access itself, so the host CPU and OS kernel stay out of the data path. The catch is that synchronized GPU collectives create high-bandwidth elephant flows with low entropy. Those bursts cause incast congestion across Clos fabric links and slow down Job Completion Time.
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
<summary>**9. Describe all six Clos congestion points identified in AI data center networks and explain which ones cannot be solved by fabric load balancing alone.**</summary>

The six points are local leaf south-facing links, leaf-to-spine uplinks, spine-to-leaf downlinks, leaf-to-server egress downlinks, spine-to-super-spine uplinks, and super-spine-to-spine downlinks. Load balancing cannot fix Point 1, because local leaf switching never reaches a spine. It also cannot fix Point 4, because flows from several spines still converge on one destination server NIC link.
</details>

<details>
<summary>**10. How are the 8 bits of the IP DSCP/ToS field partitioned for QoS and ECN, and what do each of the four 2-bit ECN values signify?**</summary>

The upper 6 bits carry the DSCP value, such as DSCP 26 or DSCP 24 for Traffic Class 3. The lower 2 bits carry the ECN state. Codepoint 00 means Non-ECT, so switches drop packets on congestion. Codepoints 01 and 10 mean ECN-capable transport, and 01 also marks outbound CNPs. Codepoint 11 means a congested transit switch set Congestion Experienced. You can read the two bits as a pair, which tells you the state at a glance.
</details>

<details>
<summary>**13. What are the two major operational problems with PFC in AI fabrics, and how do the three functional blocks of the PFC Watchdog mitigate a PFC storm?**</summary>

PFC causes head-of-line blocking, because it pauses every flow in Traffic Class 3. It can also cascade into pause storms or cyclical buffer deadlocks across switches. The PFC Watchdog has three blocks. Detection flags a port that stays paused beyond a storm threshold such as 50 ms. Mitigation drops queued packets and incoming pause frames so the pause stops spreading upstream. Restoration brings back normal lossless operation once the pause frames subside.
</details>

<details>
<summary>**18. In a slow-throughput investigation where out_of_buffer and rx_discards_phy are both 0, what NIC counters prove that RoCEv2 congestion control is actively throttling the workload?**</summary>

Check per-second deltas from `mlnx_perf` and `ethtool -S` for `rx_prio3_congestion_events`, `rx_ecn_marked_prio3`, `rx_pfc_prio3` and `tx_pfc_prio3`. Also check the RDMA hardware counters `np_ecn_marked_roce_packets` and `rp_cnp_handled`. Zero physical drops means DCQCN and PFC throttled the sender's injection rate before the buffer overflowed.
</details>

<details>
<summary>**20. In the rail troubleshooting scenario, a process run with ib_write_bw -d mlx5_1 -i 1 achieved 156 Gb/s with 24 RETRY_EXC_ERR completions in 8.2s instead of 392 Gb/s in 2.1s. Why was tuning switch ECN/PFC the wrong action?**</summary>

Suppose you walk the evidence ladder for that run. You would find that the physical links and 9000-byte MTUs were clean. It isolated the first divergence at Layer 3, where `-d mlx5_1` forced traffic onto the secondary, cross-socket NIC rail instead of `-d mlx5_0`. Changing the argument to `-d mlx5_0` restored 392 Gb/s in 2.1 seconds with zero retries. The fault was endpoint selection in the process, not switch congestion policy, so tuning ECN or PFC would have been the wrong fix.
</details>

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

### How it fails

When congestion control misbehaves on a production AI fabric, the counters on the switches and the network adapters tell you which failure you are looking at. They separate three cases. An upstream pause relay passes pressure along from somewhere else. A broken feedback loop means the signal never reaches the sender, or the sender ignores it. An endpoint rail bug means the process is bound to the wrong device. The snapshot below comes from the scenarios and labs in this part, so each counter has a source behind it.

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

Two of these cases can look like congestion at first glance, but neither one is fabric congestion. One is a PFC leak onto management traffic. The other is a process bound to the wrong RDMA device. The fix lives in the host or switch configuration, not in the congestion settings.

Each remedy points at one layer. Fix that layer, check the counters again, and leave the other layers alone, so you can tell what your change did.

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
<summary>**10. Why must DCQCN thresholds strictly obey `XON < K_min < K_max < XOFF < BufferMax`?**</summary>

Keeping `K_min < K_max < XOFF` lets WRED ECN marking start early and reach 100 percent before the buffer hits XOFF. That gives the DCQCN loop time to slow the offending Queue Pairs without firing class-wide PFC pauses. Keeping `XOFF < BufferMax` preserves lossless flight-time headroom, and `XON < XOFF` provides drain hysteresis.
</details>

<details>
<summary>**14. What are the three stages of the PFC Watchdog, and what three actions does Drop mitigation perform?**</summary>

1. Detection: the Watchdog monitors the pause duration per port. If the port stays paused for at least T_detect, such as 100 ms, it flags a PFC storm.
2. Mitigation: in Drop mode, the switch discards all packets already in the output queue, and it discards new packets arriving for that queue. It also discards incoming pause frames for that priority group, so pauses do not propagate upstream. In Forward mode, the switch ignores received PFC frames and forwards packets.
3. Restoration: once received PFC frames stay below the threshold for at least T_restore, such as 200 ms, the queue is un-paused and lossless Ethernet resumes.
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

### How it fails (part 6.26)

The table below covers the most common QoS failure modes. For each one, the table gives the symptom you see first, the root cause with its counter signature, and the fix. Start from the symptom, then check the signature before you change anything.

| # | Failure mode | Production symptom | Root cause and counter signature | Definitive fix and prevention |
|---|---|---|---|---|
| 1 | Silent ingress trust-mode drift (`trust pcp` on a routed port) | `ping` and TCP work normally, PFC is enabled on Priority 3 everywhere, yet `nccl-tests` or RDMA jobs suffer high retries (`RETRY_EXC_ERR`) and low throughput. | The source (`ens1f0`, `tos 0xb8` / DSCP 46) and the first-hop leaf (`swp4`, `trust dscp`) map traffic to Priority 3, but the destination leaf (`swp19`) is set to `Priority trust state: pcp`. Untagged L3 packets have no 802.1Q PCP and fall into Priority 0: `rx_prio0_discard: 18420` while `rx_pfc_prio3: 0`. | Set `mlnx_qos -i swp19 --trust dscp`. Enforce automated source-of-truth compliance checks (`trace_end_to_end_qos_path`) with marked test probes across every hop. |
| 2 | Management and control-plane starvation by strict RoCE scheduling | SSH hangs, Kubernetes node heartbeats fail, or BGP sessions flap whenever a large multi-node training burst runs, even with `rx_pfc_prio0 = 0`. | `mlnx_qos -i swp4` shows `tc: 1` (carrying Priority 3 RoCE) configured as `tsa: strict` (`ratelimit: unlimited`), while `tc: 0` (Priority 0 management) is `tsa: dwrr, weight: 5`. Sustained 400 Gbps RoCE bursts keep `tc: 1` permanently non-empty, which gives `tc: 0` 0.0 Gbps. | Move RoCE (TC3) to `tsa: dwrr` (for example, a 50 or 95 percent ETS weight). Give infrastructure and control (TC2 or TC0) a guaranteed ETS minimum share of 5 to 10 percent. Reserve `strict` (TSA 0) for rate-capped CNP and link control (TC6) only. |
| 7 | Untrusted ingress rewrites DSCP to zero | Ping and TCP still work. RoCE jobs run with high retries, and the RoCE class shows little traffic on the transit hops. | The edge port faces an untrusted network, and it rewrites DSCP 26 to 0. Every downstream hop then places the traffic in Priority 0, so `rx_prio3_packets` stays near zero while `rx_prio0_packets` grows. | Apply the untrusted-rewrite policy only on ports that face tenants or external networks. Keep trusted DSCP on the fabric-facing ports, and confirm the marking on each hop with a short capture. |
| 8 | Overlay tunnel hides the inner DSCP | RoCE traffic over VXLAN, GRE or IPsec runs in the lossy class on the spines, even though the leaf ports are configured correctly. | The encapsulating VTEP or DPU sets the outer IP header to a default value. The spines read only the outer header, so the inner marking is invisible to them. | Set the tunnel to `uniform` or `tos inherit` mode, so that the inner DSCP and ECN bits are copied to the outer header. Check the outer header on a spine capture. |

Row 1 is the classic case of a healthy-looking network hiding a trust-mode drift. Start there when your jobs slow down but ping and TCP look fine. That combination is the classic sign of a marking problem rather than a capacity problem.

---

### Common first mistakes (part 6.26)

1. Are `tcpdump` hex values decimal DSCP numbers? No. You see `tos 0xb8` or `tos 0x6a` in `tcpdump -v` and forget to shift right by 2 bits. Strip the two ECN bits first, and only then look up the `mlnx_qos` DSCP bucket.
2. Why can a routed port in `trust pcp` lose RoCE? Routed IP packets carry no 802.1Q VLAN tag. A `trust pcp` port therefore quietly maps DSCP 26 or DSCP 46 RoCEv2 packets into lossy Priority 0. That drift causes `rx_prio0_discard` drops, while `rx_pfc_prio3` stays at zero.
3. What is wrong with scheduling RoCEv2 data as strict? Scheduling RoCEv2 data on TC3 as `tsa: strict` instead of `tsa: dwrr` lets an unpoliced strict RoCE queue take 100 percent of a 400 Gbps link during collective bursts. It then starves the DWRR management queues. Keep strict priority for low-volume, rate-capped CNP feedback on TC6.
4. Is an ETS weight a reservation or a ceiling? Neither. ETS under DWRR is work-conserving. An idle class reserves no bandwidth, and a single active class can burst to the full link when the other queues are empty. If you read a weight as a ceiling, you will misjudge what the link can carry.
5. Should you enable PFC on three or four priorities just in case? Not without a reason. Every lossless priority carves out dedicated port buffer and flight-time headroom. Too many lossless classes starve the lossy TCP, storage and control queues of shared burst buffer.
6. Should you reset counters during an incident? Not if you need the evidence. Resetting live switch or NIC counters destroys evidence that other operators and monitoring collectors rely on. Capture UTC timestamps and subtract baseline snapshots instead.

---

### Checkpoint questions (part 6.26)

<details>
<summary>**1. Why do AI Ethernet fabrics avoid creating eight separate lossless QoS classes even though IEEE 802.1p and IEEE 802.1Qbb support Priorities 0 to 7?**</summary>

Every lossless PFC-enabled priority needs its own per-port buffer reservation and XOFF flight-time headroom. Suppose you have a 262,144 B port buffer, where each lossless class reserves 65,536 B. Enable PFC on 4 priorities, and those reservations use 100.0 percent of the buffer. That leaves 0 B for lossy TCP, storage, control and CNP queues. More lossless classes also multiply configuration drift and head-of-line blocking risks.
</details>

<details>
<summary>**7. Why did cluster management (`tc: 0`, Priority 0) stall during training bursts when `mlnx_qos -i swp4` showed `tc: 1` (Priority 3, RoCE) set to `tsa: strict` and `tc: 0` set to `tsa: dwrr, weight: 5`?**</summary>

With strict-priority scheduling and no rate limit, the scheduler always serves `tc: 1` before any DWRR queue. During a sustained 400.0 Gbps RoCE burst, `tc: 1` never empties. So `tc: 0` gets 0.0 Gbps, whatever its DWRR weight. Move `tc: 1` to DWRR with weight 95, and `tc: 0` with weight 5 is guaranteed at least 20.0 Gbps under contention.
</details>

<details>
<summary>**11. How do the Host Willing and Switch Willing bits interact in DCBX, and which two combinations are valid in production AI fabrics?**</summary>

When Host Willing is 1 and Switch Willing is 0 (`SWITCH_PEER`), the host adapter adopts the authoritative switch port settings. When both are 0 (`BOTH_LOCAL_STATIC`), both sides run the same profile from a versioned source of truth, and LLDP confirms there is no drift. Host Willing 0 with Switch Willing 1 (`HOST_LOCAL`) is unsafe in production. Setting both to 1 (`CONFLICT_BOTH_WILLING`) is unsafe too.
</details>

<details>
<summary>**14. Why did `ethtool -S swp19` show `rx_prio0_discard: 18420` and `rx_pfc_prio3: 0` even though PFC was enabled on Priority 3 on every switch?**</summary>

Consider what `mlnx_qos -i swp19` shows. It reports `Priority trust state: pcp`, while `swp4` runs `Priority trust state: dscp`. The routed RoCEv2 packets had no 802.1Q VLAN tag. So `swp19` ignored DSCP 46 and placed every RoCEv2 frame into Priority 0. PFC was disabled on Priority 0, so it discarded 18,420 packets.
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

