---
id: "tr-net-05"
title: "Data-centre fabric, overlays and load balancing"
sidebar_label: "5. Fabric and load balancing"
sidebar_position: 5
description: "Leaf-spine design, oversubscription, ECMP and BGP in the fabric, RoCEv2, PFC and InfiniBand for GPU clusters, VXLAN and EVPN overlays, L4 and L7 load balancing, and the fabric troubleshooting cases."
---

# Data-centre fabric, overlays and load balancing

An AI cluster is a network before it is a set of servers. Hundreds of GPU servers send large bursts to each other at the same moment, and one slow link can make all of them wait. This chapter explains how the data-centre network is built (the fabric), how traffic is carried across it (overlays and routing), and how incoming work is spread over many servers (load balancing).

Each part starts with the plain words you need. Then it goes deeper, covers the failures you will meet, and ends with the checks you run when something breaks.

## 2.18 Data-center topologies: Clos, leaf-spine, oversubscription, failure domains and resilience

### Basics before you start

In simple words, a data-centre network is a set of switches that connect servers to each other. These are the words this part uses.

- **Switch.** A device that forwards frames or packets between its ports. A top-of-rack (ToR) switch sits at the top of a server rack. In a leaf-spine network it is called a leaf.
- **Leaf and spine.** Leaves connect to servers. Spines connect to leaves. Every leaf links to every spine, and no two spines link to each other.
- **Oversubscription.** The ratio of bandwidth facing servers to bandwidth facing the rest of the fabric. A 3:1 leaf can take three times more traffic from its servers than its uplinks can carry at the same time.
- **ECMP (equal-cost multipath).** When a switch has several paths of the same cost to one destination, it spreads flows across them. It picks a path by hashing the packet's addresses and ports, so one flow always uses one path.
- **BGP (Border Gateway Protocol).** The routing protocol that switches use to share routes. In a data centre each switch usually runs eBGP, which is BGP between devices in different autonomous systems (AS). Each AS has a number, the ASN.
- **RDMA (Remote Direct Memory Access).** A way for one machine to write into the memory of another machine with very little CPU work. The network card (NIC) does the transfer. GPUs use RDMA to swap gradients quickly.
- **RoCE (RDMA over Converged Ethernet).** RDMA carried over Ethernet. RoCEv2 wraps RDMA in UDP and IP, so it can cross routed networks. RoCE works well only when the Ethernet network does not drop packets.
- **InfiniBand.** A separate network technology built for RDMA. It has its own switches, cables and a subnet manager that sets up the routes.
- **Rail.** A group of NICs that all connect to the same leaf switch. In an 8-GPU server, NIC 0 belongs to rail 0, NIC 1 to rail 1, and so on.

A tiny example. A server with 8 GPUs and 8 NICs sends data from NIC 3 to a GPU on another server. If both NICs are on rail 3, the traffic crosses one leaf switch. If the two NICs are on different rails, the traffic takes a longer path through the spines.

### 1. What makes a fabric?

"Fabric" is overused in marketing. A real fabric has three parts:

1. **Topological regularity.** It is built from many identical, interchangeable sub-topologies (pods or leaf-spine blocks), so you can replicate hardware, software and configuration. If you know how to build one block, you know how to build the hundredth.
2. **Scale-out growth.** Bandwidth and port count grow by adding more of the same equipment (another pod or spine), not by replacing devices with bigger ones. A hierarchical network scales up with bigger aggregation or core boxes, while a fabric scales out within each device's port-count limit.
3. **Specific performance goals.** Failures are measured and handled at pod, rack or link level, and workload mobility must converge quickly. The metric to watch is oversubscription (edge bandwidth versus fabric bandwidth). The goal is low jitter and queueing delay as well as low latency, usually reached by avoiding contention, not by elaborate QoS.

An overlay alone does not make a fabric, nor does a high-bandwidth network or a network full of ECMP.

### 2. Leaf-spine (folded Clos)

![Leaf-spine](/img/tr/net-05/01-leaf-spine.jpg)

*Figure 2.18.1. Leaf-spine fabric, oversubscription math and capacity under failure.*

Two rules make leaf-spine easy: every leaf reaches every spine, and no spine talks to another spine. A Clos network (Charles Clos, 1953, for telephone switching) builds one large non-blocking switch out of stages of smaller switches. A data-center leaf-spine is a *folded* Clos: the same leaf switches serve as input and output stage.

Leaves (ToR switches) are where servers and other devices attach, and all external connectivity enters through them. Spines connect leaves to each other. Spines never connect to other spines and no devices attach to spines, because cross-links add complexity.

In a 3-stage fabric every leaf connects to every spine, so any two leaves are exactly two hops apart through any of S spines, giving S equal-cost paths. The control plane stays simple because equal paths and loop-free connectivity come built in. The complexity of real fabrics comes from cross-links, overlays and traffic engineering.

Counted unfolded, leaf-spine is a 3-stage Clos (leaf, spine, leaf). A super-spine tier gives 5 stages (leaf, spine, super-spine, spine, leaf), and a 7-stage fabric adds another tier. More stages give more ports but more hops and latency.

#### Oversubscription and contention

Oversubscription is the bandwidth offered to endpoints over the bandwidth into the fabric. It is the worst-case contention when every endpoint sends at line rate. A ToR with 320 Gb/s of server ports and 180 Gb/s of uplinks is 1.78:1, about 2:1 oversubscribed.

### 3. Rails and GPU-cluster fabric design

![Rail-optimised fabric](/img/tr/net-05/02-rails.jpg)

*Figure 2.18.2. Rail-optimised GPU fabric, the three server networks and cabling checks.*

A training server with 8 GPUs usually has 8 NICs, one per GPU, at 400G or 800G each. That is about 3.2 to 6.4 Tb/s of network capacity per server. How those NICs are cabled decides how the cluster behaves under load and under failure.

#### Rail-optimised design (ROD)

In a rail-optimised design, NIC i (0 to 7, paired with GPU i) on every server connects to leaf i of an 8-leaf rail group (a stripe). All GPU i's across the servers in the stripe sit on the same leaf, one hop apart. This is intra-rail traffic. Spines above the rails connect the rails and the pods.

Traffic between different GPU indices (GPU 0 to GPU 3) is inter-rail. Without help it takes 2 hops (leaf, spine, leaf). NCCL PXN avoids those spine hops by forwarding the data inside the source server over NVLink or NVSwitch to the local GPU on the destination's rail. That GPU then sends it out on its own rail leaf in one hop.

A single leaf failure in a rail-optimised design loses only 1/8 of the bandwidth, because the other seven rails still work.

### 6. ECMP, flow polarisation and BGP in the fabric

![ECMP and BGP](/img/tr/net-05/04-ecmp-bgp.jpg)

*Figure 2.18.3. ECMP hashing, flow polarisation, elephant flows and BGP in the fabric.*

#### How ECMP spreads flows

ECMP hashes each flow's 5-tuple (source address, destination address, source port, destination port and protocol) and uses the result to pick one of the equal-cost uplinks. Every packet of a flow takes the same path, so packets stay in order. The spread is good for many small flows, and poor for a few large ones. An elephant flow is one that carries a large share of the bytes. ECMP cannot split a single flow, so two elephant flows can land on the same uplink even when the others sit idle.

#### Flow polarisation

Flow polarisation happens when every switch in every tier uses the same hash function, the same seed and the same fields. A flow that was placed on one uplink at the leaf is then placed on a correlated path at the spine, and traffic bunches onto a small subset of paths. You see some uplinks at or near 100% while others carry little.

Fixes are to give each tier a different hash seed, to hash on fields that vary between flows, and to make sure the sender varies its UDP source port. RoCE NICs do this: each queue pair (QP) uses its own UDP source port, which gives the switches entropy to spread flows.

### 7. RoCEv2 and lossless Ethernet

![RoCEv2](/img/tr/net-05/03-rocev2.jpg)

*Figure 2.18.4. RoCEv2, PFC and ECN with the counters to read.*

#### Why RoCE needs a lossless network

RoCEv2 carries RDMA traffic in UDP packets on destination port 4791. The NIC runs the RDMA transport in hardware, so it handles retransmission itself. That recovery is expensive. When a packet is lost, the usual RoCE recovery resends everything from the lost packet onward. One drop can cost far more time than the packet's own transfer. A RoCE fabric is therefore built so that the switches do not drop packets in normal operation.

#### PFC: pause frames per priority

Priority Flow Control (PFC, IEEE 802.1Qbb) lets a receiver stop one traffic class on the link from its neighbour. Ethernet has eight priority classes. When a receiver's buffer for a class fills, it sends a pause frame for that class only. The sender stops that class and keeps sending the others. RoCE usually runs in one lossless class, often priority 3.

PFC is blunt. It pauses every flow in the class on that link, including flows that did not cause the congestion. Pauses can also spread backwards through the fabric, and in the worst case they form a loop of waiting links, a deadlock. A PFC watchdog watches for a paused queue that does not drain, and it drops or disables pausing for that queue after a timeout.

#### ECN and DCQCN: slow down before the pause

Explicit Congestion Notification (ECN) lets a switch mark packets with the Congestion Experienced (CE) bit when a queue passes a threshold. It marks them instead of dropping them. The receiving NIC sees the mark and sends a congestion notification packet (CNP) back to the sender. The sender then lowers its rate. This loop is called DCQCN.

The design rule is that ECN must act before PFC. Set the ECN marking threshold below the PFC pause threshold. Then the senders slow down through rate control, and pauses stay rare. If pause frames are common in normal operation, the ECN thresholds or the buffer headroom are wrong.

#### Settings to check

- Every switch port and every NIC must agree on the lossless priority and its DSCP or PCP mapping.
- The buffer headroom must hold the bytes still in flight after a pause is sent.
- The MTU must match on every hop. Jumbo frames (9000 or more) are common for RoCE.
- Any overlay must copy the ECN bits between inner and outer headers. Otherwise DCQCN does not work across the tunnel.

Commands on the host show the state of these settings. `ethtool -a eth0` shows the pause settings on the NIC. `mlnx_qos -i eth0` (on NVIDIA NICs) shows trust mode and which priorities have PFC enabled. On a SONiC switch, `show pfc counters` shows pause frames per port and priority.

### 8. InfiniBand and the subnet manager

InfiniBand does not use IP addresses inside the fabric. Each port gets a local identifier (LID) from the subnet manager (SM). The SM is software, such as OpenSM, or part of a management product such as NVIDIA's Unified Fabric Manager (UFM).

The SM sweeps the fabric. It finds every node, assigns LIDs, computes the routes and writes the forwarding tables into the switches. Until the SM does this, ports stay in the INIT state and never reach ACTIVE. So a port that shows `PORT_INIT` usually means that no SM can reach it, not that the cable is bad.

Most clusters run a standby SM so that one can take over if the master fails. Useful commands:

```bash
sminfo                 # which SM is master, and its state
ibstat                 # local port state, physical state, rate
ibnetdiscover          # the discovered topology, node by node
ibdiagnet              # a full diagnostic sweep of the fabric
saquery                # queries the SM database for records
```

Port states go Down, Init, Armed and Active. Physical states include LinkUp, Polling and Disabled. A link that has LinkUp but is not Active is waiting for the SM.

### 9. NCCL traffic over the fabric

![NCCL bad link](/img/tr/net-05/05-nccl.jpg)

*Figure 2.18.5. Ring and tree all-reduce and how one bad link slows every step.*

NCCL is the library that runs GPU collectives. Its main operations are all-reduce (every GPU ends with the sum of all GPUs' data), all-gather, reduce-scatter and all-to-all (used by mixture-of-experts models).

#### Ring all-reduce

In a ring all-reduce, the GPUs form a ring. Each GPU's data is split into N chunks. There are N − 1 reduce-scatter steps and then N − 1 all-gather steps. Each GPU sends about 2 × (N − 1) / N times the data size in total. Every step moves one chunk to the next GPU in the ring, and the step cannot finish until the slowest transfer finishes.

Because all GPUs move in lock-step, the whole collective runs at the speed of its slowest link. One link running at half speed doubles the time of every step that uses it, and so the all-reduce takes about twice as long. Every GPU in the job waits for that one link.

#### What a bad link does to step time

A flapping link or a link full of errors does not just slow its own traffic. It holds back the collective. A link that drops packets and retransmits makes each step on its ring wait for timeouts. Those waits repeat in every step, so the job's step time grows, and the GPU utilisation shown in the job dashboard falls. The job does not fail, which makes this one of the hardest faults to notice.

Useful settings and tests:

```bash
NCCL_DEBUG=INFO                     # prints the rings, channels and NICs NCCL chose
NCCL_DEBUG_SUBSYS=NET               # adds detail for the network transport
NCCL_IB_HCA=mlx5_0,mlx5_1           # pins the InfiniBand devices NCCL may use
all_reduce_perf -b 8 -e 8G -f 2 -g 8  # nccl-tests: bus bandwidth by message size, 8 GPUs
```

Compare the bus bandwidth from `all_reduce_perf` on the healthy fabric and on the suspect rail. A drop on one rail points at that rail's links.

### 10. Monitoring the fabric: counters and commands

Counters tell you what the links have done. Read them as rates, not totals, and take two readings a few seconds apart. Counter names vary by driver and vendor, so use the names your NIC or switch shows. The table lists the usual meaning of each family.

| Command or source | What to look for | What the counter usually means |
|---|---|---|
| `ethtool -S eth0` | CRC errors, symbol errors, discards, pause frames (names such as `rx_prio3_pause`) | CRC and symbol errors mean a bad cable or optic. Discards mean the NIC dropped packets. Pause frames mean PFC is active |
| `ethtool eth0` | Link speed, `Link detected` | A link at a lower speed than expected may have negotiated down |
| `ibstat` | `State: Active`, `Physical state: LinkUp`, `Rate` | Not Active means the SM has not brought the port up |
| `ibv_devinfo -v` | `state: PORT_ACTIVE`, `active_width`, `active_speed`, `link_layer` | A width of 1X where 4X is expected, or a lower speed, means a bad link or a bad cable |
| `perfquery -x` | `SymbolErrorCounter`, `LinkErrorRecoveryCounter`, `LinkDownedCounter`, `PortRcvErrors`, `PortXmitDiscards`, `PortXmitWait` | Rising `LinkDownedCounter` means flaps. `PortXmitWait` shows time spent waiting for credits, which is congestion |
| `rdma link show` | `state ACTIVE` or `DOWN`, `physical_state` | A RoCE device that is down at the RDMA layer, even when the Ethernet link is up |
| `show interface counters` | Errors, discards and pause per port | On SONiC use `show interfaces counters`. On Cisco NX-OS use `show interface counters errors`. On Arista EOS use `show interfaces counters errors` |
| `show pfc counters` (SONiC) | Pause frames sent and received per port and priority | Pause frames that keep rising point to a receiver that cannot keep up |

A small example of a healthy and an unhealthy output for `ibstat`:

```text
healthy                              unhealthy
State: Active                        State: Down
Physical state: LinkUp               Physical state: Polling
Rate: 400                            Rate: 400
```

A port that shows `Polling` is trying to train its link. That usually points to a cable or optic, not to the switch software.

### Common mistakes

- Choosing a topology from a diagram alone. Compute ports, switches, optics, power and failure-case capacity first, because a drawing never runs out of ports. Calling a hierarchical network a fabric, or scaling up when scale-out was available.
- Setting oversubscription by habit (3:1 for collectives that need 1:1), ignoring top-tier oversubscription, or connecting devices to spines or cross-linking spines without understanding the control-plane consequences.
- Shared risk behind redundant links: a power feed, cable tray, line card or optic-vendor firmware bug can take down links that look independent.
- Rail cabling errors (two rails on one leaf, rails swapped between servers). Check with LLDP, `ibnetdiscover` and NCCL tests.
- Dismissing inter-rail traffic (PXN and MoE all-to-all make it matter), and ignoring MTU, optics reach and breakout rules.
- Designing for the average instead of the failure case, and having no maintenance and drain plan before the build starts.
- Turning PFC on everywhere without ECN and a watchdog, then reading the pause storm as a switch fault.

### How it fails

In simple words, these are the fabric failures seen most often. Each item gives the symptom, the cause and the first check.

1. **Training step time rises, but no job fails.** One link is flapping or dropping packets, and it holds back every collective that uses it. Check `perfquery -x` for rising `LinkDownedCounter` and `SymbolErrorCounter`, then compare `all_reduce_perf` results per rail.
2. **Some uplinks run near 100% while others are idle.** Flow polarisation, or a few elephant flows that ECMP placed on one link. Compare interface rates on every uplink, and check the hash seed and fields on each tier.
3. **Pause frames rise and throughput collapses.** PFC is active across a wide area, possibly from one stuck receiver. Check `show pfc counters` and the NIC pause counters, then look for the device that stops draining.
4. **A PFC deadlock stops traffic on a whole set of links.** Pauses form a waiting loop, and no queue drains. Check the PFC watchdog counters and the queues that stay paused, then break the loop at the source of the stuck queue.
5. **A new node gets no RDMA traffic.** Its port is stuck in `PORT_INIT`. No subnet manager has reached it, or its routes were never programmed. Check `sminfo` and `ibstat` on that node.
6. **Half the cluster's BGP routes are missing.** One leaf reuses another leaf's ASN, so AS-path loop prevention drops its routes. Check the ASN plan and `show ip bgp summary` on the affected spines.
7. **A route is announced but traffic does not reach the rail.** A cabling error puts two rails on one leaf or swaps rails between servers. Check LLDP and `ibnetdiscover` against the cabling plan.
8. **Large RoCE transfers fail while small ones work.** The MTU is inconsistent on one hop, so large packets are dropped. Check the MTU on every hop with `ping -M do -s 8972`.
9. **An overlay carries RoCE, but congestion control does nothing.** The overlay does not copy the ECN bits, so the sender never slows down. Check the ECN bits on the outer and inner headers.
10. **One spine failure cuts far more capacity than expected.** The fabric was built at 1:1 with no spare, so losing one spine leaves the leaves oversubscribed. Compute the surviving capacity for one spine and one rail before the build.

### Checkpoint questions (20)

<details>
<summary>1. What three characteristics define a network "fabric", and how does scale-out differ from scale-up?</summary>

Regular topology (many identical, interchangeable sub-topologies), scale-out growth (add more switches or pods of the same kind instead of replacing core switches with bigger chassis, which is scale-up), and specific east-west performance goals (bounded oversubscription, fast convergence, low queueing delay and jitter).
</details>

<details>
<summary>7. Explain a Rail-Optimized Design (ROD) for 8-GPU servers, including intra-rail vs. inter-rail traffic and NCCL PXN.</summary>

NIC i (0..7, paired with GPU i) on every server connects to leaf i of an 8-leaf rail group (a stripe). All GPU i's across the 32 servers in the stripe sit on the same leaf, one hop apart: intra-rail traffic. Traffic between different GPU indices (GPU 0 to GPU 3) is inter-rail and would normally take 2 hops (leaf, spine, leaf). NCCL PXN avoids those spine hops by forwarding the data inside the source server over NVLink/NVSwitch to the local GPU on the destination's rail, which then leaves on that rail's leaf in one hop.
</details>

<details>
<summary>16. List the five ways a single physical link failure manifests to an application.</summary>

Beyond a hard outage: (1) complete flow failure if an ACL or NAT blocks the backup path; (2) a step increase in baseline delay (longer backup path, higher serialisation delay); (3) a burst of jitter from queueing during the reroute; (4) packet loss for packets in flight on the failed link before BFD or carrier detection; (5) out-of-order and duplicate packets from micro-loops during FIB convergence.
</details>

## 2.17 Overlays: tunnels, VXLAN, EVPN, segment routing and SD-WAN

### Basics before you start

In simple words, an overlay is a virtual network that runs on top of a real one. These are the words this part uses.

- **Tunnel.** One virtual link. An outer header wraps an inner packet, and the devices in between forward the packet on the outer header only.
- **Underlay and overlay.** The underlay is the real routed network that carries the packets. The overlay is the virtual network built from tunnels on top of it.
- **VXLAN (Virtual eXtensible LAN).** A way to carry Ethernet frames inside UDP packets, so a routed network can carry layer 2 segments between hosts.
- **VNI (VXLAN Network Identifier).** A 24-bit number that names one virtual segment.
- **VTEP (VXLAN Tunnel Endpoint).** The device at each end of a VXLAN tunnel. It adds the VXLAN wrapper on the way out and removes it on the way in.
- **BUM traffic.** Broadcast, unknown-unicast and multicast traffic. It has no single destination, so it is the hard case for any overlay.
- **EVPN (Ethernet VPN).** A BGP address family that tells every VTEP which MAC and IP addresses sit behind which VTEP. With EVPN the network stops flooding to find hosts.
- **MTU overhead.** Each wrapper adds bytes. The inner packet must be smaller, so that the whole packet still fits the underlay MTU.

A tiny example. VM A on host 1 and VM B on host 2 both sit in VNI 10100. Their frames cross a routed network inside VXLAN packets. Both VMs see one switch between them, although the packets cross several routers.

### 1. What is a virtual network?

When two groups of users share one physical network and must stay separate (finance and engineering), you can create separate logical paths on the same hardware. Network virtualization builds logical topologies on top of a physical topology.

A single logical link across a bigger network is a **tunnel**. A group of virtual links that together look like a complete network is an **overlay**. The physical network that carries the tunnels is the **underlay**. Think of roads as the underlay, bus routes as the overlay and each bus line as a tunnel: passengers think in bus stops and never need to know which streets the bus took.

The aim is to separate multiple traffic flows (reachability domains) across one physical network. Virtualization is another form of multiplexing, with two distinguishing properties: different control planes can run with different reachability information on one topology, and different sets of destinations coexist without interacting.

#### A packet through a tunnel

Follow one packet from Host A to Host M. Router C's routing table says the best path to M goes through a tunnel (a virtual interface) toward H. To Router C the tunnel looks like any other interface.

1. Host A sends a packet to M, and Router C sends it into the tunnel interface toward H.
2. The virtual interface adds a new outer header (destined for H) to the inner packet (destined for M), like putting a letter inside a second envelope.
3. Router C looks up the outer destination H. This is a **recursive lookup**: a second lookup to find how to reach the tunnel's far end. It finds H is reached via E and builds the link-layer header toward E.
4. Router E strips the link header and forwards using only the outer header. It never examines the original packet.
5. Router H removes the link header, sees the outer header is for itself, removes it and processes the inner packet. M is locally attached, so H forwards it to M.

With VRFs (a separate routing table on the same router), the first lookup happens in the VRF tied to the ingress link and points into a tunnel. After encapsulation the outer packet is looked up in the underlay's base routing table, and at the tail end the egress VRF is chosen from the encapsulation (a VNI or label).

### 2. VXLAN

![VXLAN overlay: encapsulation and EVPN](/img/tr/net-05/07-vxlan-evpn.jpg)

*Figure 2.17.1. How VXLAN wraps a frame between two VTEPs, the MTU cost, and EVPN as the control plane.*

Virtual machines on hypervisors across a routed network must sit on the same Layer-2 segment and keep their address and neighbours when they move between racks. VXLAN (Virtual eXtensible LAN) carries Ethernet frames over UDP so a routed L3 network can provide L2 segments to hosts and VMs.

```text
| Outer Eth | Outer IP (VTEP src → VTEP dst) | UDP (src=hash, dst 4789) | VXLAN hdr (flags, VNI 24b) | Inner Ethernet frame | payload |
```

The outer headers carry the packet across the underlay, the VXLAN header carries the VNI, and the inner frame is the original Ethernet frame.

The **VNI** (VXLAN Network Identifier) is a 24-bit segment ID, far more than the 4094 VLANs. A **VTEP** (VXLAN Tunnel Endpoint) encapsulates frames into UDP and IP and decapsulates them, where the overlay meets the underlay. It can be a hypervisor vSwitch, a leaf switch, a Linux `vxlan` device or a DPU, each with an underlay IP (usually a loopback `/32`). A local VLAN, port or bridge maps to a VNI.

BUM traffic has no single destination. Original VXLAN used flood-and-learn: BUM frames go to a multicast group per VNI (needs PIM in the underlay), or the VTEP replicates them at the head end to a configured list of remote VTEPs. Remote MACs are learned from the source of decapsulated frames. Simple, but it floods and scales poorly. Modern deployments use a control plane, EVPN, to distribute MAC and IP reachability and suppress flooding.

#### Linux VXLAN

Building it by hand with `ip` once is the best way to see there is no magic:

```bash
# Point-to-point VXLAN between two hosts (static), VNI 42
sudo ip link add vxlan42 type vxlan id 42 local 10.0.0.1 remote 10.0.0.2 dstport 4789 dev eth0
sudo ip addr add 192.168.42.1/24 dev vxlan42 ; sudo ip link set vxlan42 up mtu 1450
# Multi-peer with head-end replication using the all-zero FDB entry
sudo ip link add vxlan100 type vxlan id 100 local 10.0.0.1 dstport 4789 nolearning
sudo bridge fdb append 00:00:00:00:00:00 dev vxlan100 dst 10.0.0.2
sudo bridge fdb append 00:00:00:00:00:00 dev vxlan100 dst 10.0.0.3
# Attach to a bridge so VMs/containers on the bridge share the segment
sudo ip link add br100 type bridge ; sudo ip link set vxlan100 master br100 ; sudo ip link set br100 up ; sudo ip link set vxlan100 up
bridge fdb show dev vxlan100 ; ip -d link show vxlan100 ; tcpdump -ni eth0 udp port 4789
# Scalable "external/metadata" mode for EVPN/FRR: one device, many VNIs via bridge vlan_tunnel
sudo ip link add vxlan0 type vxlan dstport 4789 local 10.255.0.11 nolearning external vnifilter
```

When VM A on host 1 sends a frame to VM B on host 2 (same VNI): the bridge on host 1 looks up the destination MAC. If unknown, the frame goes to the VTEP as unknown unicast. The VTEP adds the VXLAN header with the VNI, a UDP header (destination port 4789, source port a hash of the inner flow) and an outer IP header addressed to host 2's VTEP. The underlay routes it like any IP packet. On host 2, the VTEP removes the outer headers, reads the VNI and hands the inner frame to the bridge for that VNI, which learns VM A's MAC against host 1's VTEP so the next reply needs no flooding. Both VMs see only a frame that looks as if it crossed one switch.

To debug: `tcpdump -ni eth0 -vv udp port 4789` (Wireshark decodes it), check MTU with `ping -M do`, and test the underlay path between VTEP loopbacks separately from the overlay.

### 3. EVPN: the control plane for VXLAN

VXLAN says how to carry frames. It does not say how a VTEP learns where a MAC address lives. Flood-and-learn finds hosts in the data plane, by flooding. EVPN does it in the control plane. It is carried by MP-BGP in the `l2vpn evpn` address family. Each leaf announces the MAC and IP addresses of its local hosts, and every other leaf learns them without any flooding.

#### Reading EVPN state

```bash
vtysh -c "show bgp l2vpn evpn summary"           # EVPN sessions Established?
vtysh -c "show evpn vni 10100"                   # the VNI, its VTEPs and route targets
vtysh -c "show evpn mac vni 10100"              # MACs learned locally and from remote VTEPs
vtysh -c "show bgp l2vpn evpn route type macip" # Type 2 routes received and installed
bridge fdb show dev vxlan0                       # what the kernel forwarding table holds
```

### 6. Common mistakes

- Forgetting the MTU tax: tunnels look fine with small pings and hang on real traffic. Test with a large don't-fragment ping and a real transfer before sign-off.
- Non-UDP encapsulations give no ECMP entropy if you hash only on outer addresses. Do not treat the overlay as independent of the underlay: monitor both.
- Mismatched route targets or VNI maps, non-unique RDs, and not planning VNIs and VRFs in advance.
- Using EVPN or VXLAN where plain routing would do, stretching L2 widely for convenience, and believing VNI separation equals security without ACL and VRF discipline.
- Ignoring shared risk groups (which break path redundancy), and running RoCE through an overlay without checking lossless queue handling.

### How it fails

In simple words, these are the overlay failures seen most often. Each item gives the symptom, the cause and the first check.

1. **Small requests work through the overlay, but large transfers hang.** The MTU tax is not handled, and path MTU discovery is blocked or does not reach the sender. Check a large don't-fragment ping between the VTEP loopbacks, then set the underlay to 9216 or the overlay to 1450.
2. **Two hosts in the same VNI cannot reach each other.** The VTEP never learned the remote MAC, or the EVPN route was not installed. Check `show evpn mac vni`, `bridge fdb show`, and whether the route targets match on both leaves.
3. **A flood storm follows a single broadcast.** Head-end replication copies BUM frames to every VTEP in the list, in every VNI. Check the BUM counters, then move the VNI to EVPN so that flooding stops.
4. **A single underlay flap takes the overlay down.** An overlay BFD or keepalive timer is shorter than the underlay's convergence time. Compare the timers, and lengthen the overlay timer beyond the underlay's convergence.
5. **All overlay traffic lands on one underlay link.** The outer UDP source port is constant, so ECMP has nothing to hash. Check the per-link counters on the underlay, and confirm the source port varies per flow.
6. **Two "redundant" overlay paths fail together.** They share a physical failure domain (an SRLG), such as one fibre trench or one line card. Check the physical path of each overlay link.
7. **An EVPN session is up, but a remote VTEP is unreachable.** A route server changed the next hop, so the traffic goes to the spine. Check that `next-hop-unchanged` is set on the route server's `l2vpn evpn` sessions.
8. **RoCE over an overlay drops packets under load.** The overlay does not copy the ECN bits, so the sender never slows down, and PFC does the work instead. Check the ECN bits on the outer and inner headers.
9. **A migrated VM flaps between two leaves.** Two hosts claim the same MAC with the same MAC mobility sequence number. Check `show evpn mac` for duplicates, and find the old host that still claims the address.

### Checkpoint questions (20)

<details>
<summary>3. Compare `VXLAN` (RFC 7348), Geneve (RFC 8926), GRE, and IPIP across header overhead, UDP ports, and underlay ECMP entropy.</summary>

- VXLAN: 50 bytes on IPv4 (14 outer Ethernet + 20 IP + 8 UDP + 8 VXLAN), UDP destination port 4789 (legacy Linux and Flannel default 8472), 24-bit VNI giving 16,777,216 segments.
- Geneve: 50 bytes or more, UDP port 6081, 24-bit VNI plus variable TLV options (OVN-Kubernetes, Cilium, Antrea).
- GRE: 24 bytes, IP protocol 47, no UDP port.
- IPIP: 20 bytes, IP protocol 4, no UDP port.

VXLAN and Geneve set the outer UDP source port to a hash of the inner 5-tuple, so standard underlay switches spread flows across ECMP automatically.
</details>

<details>
<summary>18. Why do high-performance AI GPU back-end fabrics (RoCE v2 and InfiniBand) generally avoid running VXLAN overlays on the collective path?</summary>

(1) Every packet pays the 50-byte MTU and goodput tax. (2) Lossless QoS gets complicated: inner DSCP and ECN must be copied to the outer header on encapsulation and restored on decapsulation, and PFC acts on the physical link. (3) NICs must support stateless RDMA with VXLAN encapsulation and decapsulation and BTH UDP source-port entropy. (4) Troubleshooting spans two layers when a collective stalls.
</details>

<details>
<summary>20. Walk through the layered troubleshooting sequence when Host A in VNI `10100` on Leaf 1 cannot ping Host B in VNI `10100` on Leaf 3.</summary>

Start with the underlay: from Leaf 1 `ping -M do -s 8900` to Leaf 3's VTEP loopback (underlay reachability and jumbo MTU). Then `show bgp l2vpn evpn summary` (sessions Established?), `show evpn vni 10100` (does Leaf 1 see Leaf 3's VTEP IP in the Type 3 replication list, and do route targets match?), `show evpn mac vni 10100` and `show bgp l2vpn evpn route type macip` (was Host A learned locally on `br0` and advertised, was Host B's Type 2 route received and installed in `bridge fdb show dev vxlan0`?). Finally capture on the underlay with `tcpdump -ni swp1 udp port 4789` to confirm encapsulated packets leave and arrive.
</details>

## 2.20 Load balancing: L4, L7, ECMP hashing, proxies and inference traffic

### Basics before you start

In simple words, a load balancer takes one address that clients know and spreads their work over many servers. These are the words this part uses.

- **Load balancer (LB).** A device or program that spreads incoming work over a pool of backends.
- **VIP (virtual IP).** One stable address that clients use. The LB owns it, and the backends stay hidden behind it.
- **Backend and pool.** A backend is one server that does the work. A pool is the set of backends the LB can choose from.
- **L4 and L7.** L4 balances by connection, using the IP addresses, ports and protocol. L7 reads the HTTP request itself, so it can route by path or header.
- **Health check.** A regular test, called a probe, that decides whether a backend should get traffic.
- **Draining.** Telling a backend to finish the work it already has, while no new work arrives. Operators drain before a restart.
- **Consistent hashing.** A way to map keys to backends, so that adding or removing one backend moves only a small share of the keys.
- **Anycast.** The same IP address announced from several places. The network sends each client to the nearest one.
- **DSR (direct server return).** The backend replies straight to the client, which skips the LB on the way back.

A tiny example. Clients call `api.example.com`, which resolves to the VIP 203.0.113.10. The LB picks backend 10.0.1.7 for each new connection. If 10.0.1.7 fails its health check, the LB stops sending it new connections.

### 1. What a load balancer does

![Load balancing](/img/tr/net-05/06-load-balancing.jpg)

*Figure 2.20.1. L4 versus L7, algorithms, health checks, draining and 502 versus 504.*

A **load balancer (LB)** presents one stable address (a virtual IP, VIP, or a name) and spreads incoming work across a pool of backends. Clients never change the address they use, and adding or removing a server is invisible to them. It gives you scale (more capacity than one server), availability (health checks remove failed backends), maintainability (drain a backend, upgrade, return it), and often security and policy (TLS termination, rate limiting, WAF, authentication).

Every load balancer must answer five design questions:

1. **Where** is the decision made: client, DNS, network ECMP, a dedicated L4 device, an L7 proxy, or the server?
2. **What** identifies a unit of work: a packet, a flow/connection, an HTTP request, a gRPC stream, a token-generation job?
3. **How** is a backend chosen, by which algorithm and with what state?
4. **How** does the reply return: through the LB (proxy or NAT) or directly (DSR)?
5. **How** are failures detected and handled: health checks, outlier detection, retries, draining?

When a design feels confusing, find which question it answers badly.

#### Layers and families

| Family | Decision on | Examples | Notes |
|---|---|---|---|
| **DNS / GSLB** | Name resolution (round-robin records, weighted/geo/latency/health-checked answers) | Route 53, Cloud DNS routing policies, NS1 | Coarse; TTL and client caching limit agility; no connection awareness |
| **L3 ECMP / anycast** | Packet/flow hash across equal-cost next hops | Router ECMP, BGP-announced VIPs from many servers | Stateless, line rate; no health awareness beyond routing; flow remap on change |
| **L4 (transport)** | TCP/UDP connections (5-tuple) | IPVS/LVS, Maglev, AWS NLB, GCP Network LB, Katran (XDP), HAProxy `mode tcp`, nginx `stream` | Fast, protocol-agnostic; cannot see requests inside a connection |
| **L7 (application)** | HTTP/gRPC requests, headers, paths, cookies | HAProxy `mode http`, nginx, Envoy, Traefik, AWS ALB, GCP HTTP(S) LB, Istio gateway | Rich routing, retries, TLS, observability; more CPU, protocol-specific |
| **Client-side** | The client library | gRPC `round_robin`/`pick_first` with xDS, Finagle, Ribbon | No LB hop; needs service discovery and smart clients |
| **In-cluster / mesh** | Per-pod sidecars or node proxies | kube-proxy, Cilium eBPF, Envoy sidecar, Linkerd | Service-to-service balancing |

Lower layers decide faster but see less: an L4 balancer reads the envelope address but not the letter, while an L7 balancer reads requests (rich routing and retries) at higher CPU cost.

### 2. Algorithms

| Algorithm | How it chooses | Good for | Pitfall |
|---|---|---|---|
| **Round robin** (RR) / weighted RR | Rotate through backends (weights for unequal capacity) | Homogeneous, short, stateless requests | Ignores request cost and backend load |
| **Least connections** / weighted | Backend with fewest active connections | Variable-length requests, long-lived connections | Counts connections, not work; needs shared state across LB instances |
| **Least outstanding requests / least request** | Fewest in-flight requests | HTTP/gRPC | Same as above but request-granular |
| **Power of two random choices (P2C)** | Pick two random backends, send to the less loaded | Large pools with imperfect load info; scalable | Needs load info per backend |
| **Source/URL/header hash** | `hash(key) mod N` | Session affinity, cache locality | Remaps most keys when N changes |
| **Consistent hashing (ring, rendezvous/HRW, jump hash)** | Map keys and backends onto a ring/score space; adding/removing one backend moves only ~1/N of keys | Caches, sticky sessions, sharded stores, stateful backends | Load imbalance (virtual nodes help); hot keys |
| **Load-aware custom (GPU/queue/KV-cache)** | Use backend-reported metrics | LLM inference | Needs telemetry, careful staleness handling |

Every rule gives something up: round robin ignores cost and load, least connections counts connections rather than work (and LB instances must share the count). For LLM inference, connections say little about tokens or GPU time, so use load-aware routing.

Power of two choices works like this in one request: the balancer draws two backends at random, reads a load number from each (e.g. queued requests), and sends the request to the less loaded. Random picks mean separate LB instances rarely choose the same two backends, so they do not stampede onto one idle server, and the result is almost as good as checking every backend.

Four principles: (1) choose the metric that represents work (connections, requests, tokens and GPU-seconds differ); (2) several LB instances each running local least-connections *herd* onto the same quiet backend at the same moment, and P2C or any randomised pick breaks this up; (3) hash-based affinity serves cache locality and state but accepts uneven load, so plan for reshuffling with consistent or resilient hashing; (4) slow start ramps the weight of a new or recovered backend, avoiding flooding a cold server while its JIT, caches and GPU warm up.

### 3. Health checks, failure handling and draining

Without a health check the balancer keeps sending traffic to a dead backend that still has its address.

Active checks are probes on a schedule: a TCP connect, `GET /healthz` expecting 200, the gRPC health protocol `grpc.health.v1`, or a custom script. Four parameters control them: interval, timeout, rise (successes to mark up) and fall (failures to mark down). Detection takes about interval × fall. Too aggressive and a loaded backend flaps, too lax and dead nodes keep getting traffic.

Passive checks watch real traffic: eject a backend after N consecutive 5xx or connection failures for a period (Envoy outlier detection, HAProxy `observe layer7`, nginx `max_fails`). They catch what probes miss, including brownouts (slow or half-failing backends).

Separate liveness (is the process up?) from readiness (can it serve now: model loaded, GPU healthy, queue not full). For inference, `ready` should reflect model load state, and an extended check can consult GPU health (DCGM, Xid errors) so a failing GPU is removed.

Retries help only with idempotent requests or failures before any bytes were sent. Without limits they amplify an outage: a backend times out, every client retries, the extra load causes more timeouts. Use retry budgets (retries only a small share of normal request rate), per-try timeouts, and hedged requests carefully. Set timeouts for connect, request or stream idle, and total. LLM streams need generous read timeouts and heartbeats, and mismatched idle timeouts between client, balancer and server cause unexplained resets (see the idle-timeout rows of the troubleshooting table below).

Circuit breaking caps concurrent connections, requests and pending queue per backend, and sheds load with a 503 and `Retry-After` instead of queueing without limit.

Draining removes a backend during a deploy or scale-in: the balancer stops sending new requests but lets existing ones finish until a deadline, essential for long streams. Without it, stopping backend 2 cuts a long generation mid-way. Coordinate with the orchestrator: in Kubernetes, `terminationGracePeriodSeconds`, a `preStop` hook, and readiness turning false before shutdown all matter. Proxies like nginx and HAProxy keep old workers alive until their connections end (hours for long streams), while dynamic configuration APIs (Envoy xDS, HAProxy runtime API, nginx Plus or resolver variables) change endpoints without a reload. Set the drain deadline from your longest stream.

### 6. Cloud and Kubernetes load balancing

Check cloud and Kubernetes defaults before depending on them. A default that suits a website (short pages, idle timeout 60 s) can quietly cut an LLM stream that stays quiet longer. Read the idle timeout first.

#### Kubernetes load balancing

A Service (ClusterIP, NodePort, LoadBalancer, Headless) gives a stable virtual IP. kube-proxy implements it with iptables rules (a random probability chain), IPVS (a real L4 scheduler) or an eBPF replacement such as Cilium. EndpointSlices list ready pods, and readiness probes control membership. Ingress and Gateway API provide L7 routing and TLS through controllers (nginx, HAProxy, Envoy-based Contour, Emissary and Envoy Gateway, Traefik, cloud controllers). Meshes add per-pod proxies for mTLS, retries and L7 balancing. MetalLB, kube-vip and Cilium provide LoadBalancer VIPs on bare metal via ARP or BGP (ECMP).

In iptables mode, a Service with N pods runs each new connection through a rule chain with probabilities (1/N, then 1/(N-1), and so on): a random per-connection pick with no view of pod load, and a gRPC channel that picked a slow pod stays there for life. So long-lived gRPC needs L7 or client-side balancing.

### 7. Troubleshooting

| Symptom | Likely cause | Check/fix |
|---|---|---|
| One backend hot, others idle | L4 pinning of multiplexed connections; hash-based affinity; slow start missing; stale weights | Switch to L7/per-request; `max_connection_age`; `ss -tn` per backend; LB stats |
| Intermittent 502/504 | Backend timeouts shorter than LB; backend resets idle connection; keepalive mismatch | Align idle/keepalive timers; `upstream_response_time`; retry only idempotent |
| Streams cut during deploy | Reload/scale-in without drain; shutdown timeout | Hot reload; drain; larger grace; `terminationGracePeriodSeconds` |
| Client IP missing in logs | SNAT/proxy | `X-Forwarded-For`, PROXY protocol, DSR, `externalTrafficPolicy: Local` |
| Connection resets after N seconds idle | LB/NAT idle timeout | Keepalives below the timeout; raise timeout |
| New backend gets no traffic | Health check failing, wrong port/path, readiness false, not registered | Health status; `curl` from the LB host; service discovery |
| Existing connections break after LB change | ECMP rehash without consistent hashing; state not shared | Resilient hashing; Maglev-style hashing; connection draining |
| Source port exhaustion at LB | Many connections to few backends from one IP | More SNAT IPs, connection reuse/keepalive, DSR |
| High p99 only on some requests | Head-of-line blocking at HTTP/1.1 backend; slow backend not ejected; retry storms | Outlier detection; per-try timeouts; least-request |
| Health flapping | Aggressive interval; overloaded backend failing probes | Tune rise/fall; separate health endpoint; lighter check |

Example: a 502 on one route after a change. Compare the balancer's read timeout with the backend's deadline for that route (if the balancer gives up first it returns 502 while the backend still works), then check keepalive on both sides (a backend closing an idle connection the balancer still holds causes the same error). Change one timer, retest the same route with the same request.

Evidence tools: `ss -s`, `ss -tni`, `conntrack -L`, `ipvsadm -Ln --stats` for the kernel's view; HAProxy `show stat`/`show servers state`, Envoy `/clusters` and `/stats`, nginx `stub_status` and `$upstream_*` log variables for proxies; `curl -w` for timing and `tcpdump` on LB and backend; `wrk`, `hey`, `ghz` (gRPC) and `vegeta` for load tests.

### 8. Common mistakes

- L4 balancing over multiplexed HTTP/2 or gRPC and expecting even load.
- Connection count as the load signal for long, heterogeneous requests, and many LB instances herding with synchronised least-connection choices.
- Health checks that test only TCP or are too aggressive, and skipping slow start and outlier detection.
- Retrying without budgets, retrying non-idempotent requests, and timeouts shorter than the longest legitimate generation.
- Reloading proxies to update endpoints in long-stream workloads, and skipping drain during deploys.
- Trusting `X-Forwarded-For` from the Internet, and losing the client IP behind SNAT.
- Plain modulo hashing behind ECMP or anycast (remaps keys en masse), and announcing a VIP while the node cannot serve.
- Treating the LB as infinitely scalable, with no capacity limits and no overload shedding.

### How it fails

In simple words, these are the load-balancing failures seen most often. Each item gives the symptom, the cause and the first check.

1. **One backend takes almost all the traffic.** An L4 balancer pinned a multiplexed HTTP/2 or gRPC connection to one backend. Check the connection count per backend, then move to a per-request balancer or client-side balancing.
2. **Intermittent 502 or 504 from the balancer.** The balancer gives up before the backend does, or the backend closes an idle connection the balancer still holds. Compare the two timeouts, then the keepalive settings on both sides.
3. **Long streams are cut during a deploy.** The old pod was stopped without a drain. Check the `preStop` hook, the readiness state, and `terminationGracePeriodSeconds`.
4. **A new backend receives no traffic.** Its health check fails because of the wrong port, path or protocol, or readiness is false. Check the health status, then run `curl` from the balancer host.
5. **Every backend is ejected, and clients get 503 "no healthy upstream".** A health check depends on a shared dependency that is down, so all backends fail together. Check what the health endpoint calls, and whether a panic threshold exists that sends traffic to all endpoints.
6. **Client IP addresses are missing in the logs.** SNAT or a proxy hides the source address. Check for `X-Forwarded-For`, PROXY protocol, DSR or `externalTrafficPolicy: Local`.
7. **Existing connections break after a change to the balancer tier.** Modulo hashing remapped flows when one node left the ECMP set. Check the hashing method, and use resilient or consistent hashing.
8. **Connections reset after a quiet period.** A balancer or NAT idle timeout is shorter than the keepalive interval. Compare the timeouts, and set keepalives below the shortest one.
9. **A VIP is still announced from a node that cannot serve.** The BGP announcement is not tied to the health check. Couple the announcement to health, so the route is withdrawn when the node fails.
10. **Only HTTP/3 clients break after a client moves networks.** The balancer hashes on the 5-tuple, so a changed client address goes to another backend. Hash on the QUIC connection ID.

### Console troubleshooting practice

In simple words, each case gives you a situation, the checks in order, what the output means, and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, then get evidence, then fix the smallest thing you can, and finally check that the symptom is gone.

These four cases use the commands and ideas from this chapter. The outputs shown are examples of what you would see. Read each output, and decide what the next command should be.

#### Case 1: one flapping link slows an all-reduce

Situation: a training job on 64 servers runs about 30% slower than last week. No job has failed. GPU utilisation drops in bursts, and the NCCL all-reduce time per step is high. The team suspects the software, but the last deploy was two weeks ago.

What you check first:

1. `nccl-tests` with `all_reduce_perf -b 8 -e 1G -f 2 -g 8` on the same nodes, then on a set of nodes that excludes the suspect rail. Compare the bus bandwidth.
2. `ibstat` on the suspect nodes, one port at a time. Read `State` and `Physical state`.
3. `perfquery -x` on the suspect port, twice, a minute apart. Read the change in `LinkDownedCounter`, `SymbolErrorCounter` and `PortRcvErrors`.
4. `ibdiagnet` on the fabric, or `ibnetdiscover`, to confirm which switch port the suspect NIC is cabled to.

What the output tells you: a bus bandwidth drop only on the runs that include one rail points at that rail. `LinkDownedCounter` rising between readings means the link is flapping. `SymbolErrorCounter` rising means a bad cable or optic. An example of the unhealthy port:

```text
State: Active
Physical state: Polling
Rate: 400
```

A port that keeps moving between `Polling` and `Active` is a flapping link. Every all-reduce that uses that rail waits for its retransmits, so the step time for the whole job rises.

The fix: take that port out of the job, so the scheduler stops placing ring traffic on it, and replace the cable or optic. Do not restart the job first, because a restart hides the evidence. After the swap, rerun `all_reduce_perf` on the same nodes and check that the counters stop rising.

#### Case 2: ECMP imbalance on one uplink

Situation: one leaf's uplink to spine 2 runs at about 95% utilisation, while the other three uplinks sit near 40%. Packet drops show up only on that uplink. Only some flows are slow.

What you check first:

1. The interface rates on all four leaf uplinks, from your switch's interface rate or throughput view (the exact command varies by vendor). Read the rates side by side.
2. `vtysh -c "show ip route <remote-loopback>"` on the leaf, to see how many next hops ECMP lists for a remote leaf. Missing next hops show up here.
3. `ethtool -S` on the server behind the leaf, to see whether one NIC sends most of the bytes.
4. `ss -tin` on a busy host, to find a few connections with large `bytes_sent` values. These are the elephant flows.

What the output tells you: if the route shows all four next hops, the routing is correct, and the imbalance is in the hashing. If only three next hops appear, one session is down, so the other uplinks carry the traffic. If a few flows carry most of the bytes, ECMP cannot split them, so the one link that got them is full. Check whether the spine uses the same hash fields and seed as the leaf, because identical hashes at each tier cause flow polarisation.

The fix: give each tier a different hash seed, or hash on fields that vary more between flows, such as the L4 ports. Make sure the senders vary the UDP source port for RoCE queue pairs. If the load is still uneven, the elephant flows need adaptive routing or per-packet spraying. Then measure the uplinks again under the same load.

#### Case 3: PFC storm and pause frames

Situation: an all-to-all step in a mixture-of-experts job slows sharply. The switch graphs show pause frames climbing on several ports at once. Some hosts report `rx_prio3_pause` rising fast. Throughput on the lossless class falls well below line rate, even though the links are not full.

What you check first:

1. `show pfc counters` on the SONiC switch (or the equivalent on your platform). Read the pause frames per port and per priority over a minute.
2. `ethtool -S eth0 | grep -i pause` on the NIC of a host near the pause source. Compare the transmit and receive pause counters.
3. `ethtool -a eth0` on the same NIC, to confirm pause is enabled in the expected direction.
4. The PFC watchdog counters on the switch, and whether any queue has stayed paused past the watchdog timeout.
5. The buffer and ECN thresholds on the switch, to confirm that ECN marks before PFC pauses.

What the output tells you: pause frames that start at one host and spread outward usually mean one receiver that cannot drain its buffer. That receiver may be slow, have failed firmware, or sit behind a link with a wrong speed. If ECN marks are not rising, the senders never slow down, so PFC does all the work. If the watchdog counter shows a queue paused past its timeout, the pause loop is close to a deadlock.

The fix: find the stuck receiver first, and fix the host or the link that cannot drain. Confirm ECN thresholds sit below the PFC thresholds, so rate control acts before pausing. Enable the PFC watchdog on the lossless class. Do not turn PFC off across the fabric as a shortcut, because RoCE then drops packets and recovers slowly. Then rerun the all-to-all test and check that the pause counters stay flat.

#### Case 4: backend 502s behind an L7 balancer with failing health checks

Situation: after a rolling deploy of an inference service, clients see intermittent 502 errors from the L7 balancer. The balancer's dashboard shows several backends marked down by health checks. The pods themselves show as running in the orchestrator.

What you check first:

1. The balancer's error log, for the message that names the upstream failure. Note the timestamps and the backend address.
2. The health status of every backend on the balancer, such as `show stat` for HAProxy or `/clusters` for Envoy. Note which backends are down and the reason the check gives.
3. From the balancer host, `curl -v --connect-timeout 3 http://<backend>:<port>/healthz`, to run the same health check by hand, and read the status code and the time taken.
4. The pods' readiness state and events in the orchestrator, to compare with the balancer's view.
5. The backend's own log for the same timestamps, to see whether requests reached it and how it ended them.

What the output tells you: a health check that returns 503 or times out, while the service answers normal requests, means the health endpoint depends on something that is not ready, such as a model that is still loading or a sidecar that is not running. A 502 with `upstream prematurely closed connection` points to a backend that stopped while requests were still in flight, which means the old pods were removed without a drain. If the 502s come from the moment pods were terminated, the drain is missing, and the balancer kept sending traffic to pods that were already stopping.

The fix: point the health check at a readiness endpoint that reflects the service's actual state, and give that endpoint a short timeout that is longer than its normal response. Add a `preStop` hook that marks the pod not ready and waits for the balancer to stop sending new requests. Set `terminationGracePeriodSeconds` longer than the longest stream. Then redeploy one pod at a time, and check that the 502 count stays at zero during the rollout.

### Checkpoint questions (20)

<details>
<summary>1. What five questions must every load-balancer architecture answer, and what is the core difference between an L4 and an L7 load balancer?</summary>

(1) **Where** is the routing decision made? (2) **What** is the unit of work? (3) **How** is the backend chosen (algorithm and state)? (4) **How** does return traffic flow (via the LB or DSR)? (5) **How** are failures detected and drained?

An **L4 load balancer** (`IPVS`, `Maglev`, `Katran`, AWS `NLB`) works on **TCP/UDP connections** (5-tuples) and forwards packets at very high speed without inspecting payloads. An **L7 load balancer** (`Envoy`, `HAProxy mode http`, `nginx`, AWS `ALB`) terminates the client's TCP and TLS connection and parses **individual HTTP/1.1, HTTP/2 or gRPC requests**, enabling per-request balancing, header and path routing, and retries.
</details>

<details>
<summary>8. Compare Active Health Checks (`liveness` vs. `readiness`), Passive Outlier Detection, and Slow Start.</summary>

- **Active health checks**: periodic probes (`GET /v2/health/ready`, `grpc.health.v1`, TCP connect) controlled by `interval`, `timeout`, `fall` and `rise`. **Liveness** asks whether the process is stuck and needs a restart. **Readiness** asks whether the replica has loaded model weights into VRAM and has healthy GPUs.
- **Passive outlier detection**: watches real traffic (`consecutive_5xx: 5` in Envoy) and ejects a backend returning fast 500s or timeouts even if `/healthz` still returns 200.
- **Slow start (`slowstart 30s`)**: ramps weight linearly from 0% to 100% when a backend joins, protecting cold caches, JIT and CUDA contexts.
</details>

<details>
<summary>12. What does `externalTrafficPolicy: Local` vs. `Cluster` do on a Kubernetes `NodePort` or `LoadBalancer` Service?</summary>

- **`Cluster`** (default): a node receiving external traffic DNATs it to any ready pod in the cluster (possibly an extra node-to-node hop) and SNATs the source to the node's IP, so the original client IP is lost.
- **`Local`**: each node sends traffic only to pods on that node, removing the extra hop and preserving the client source IP without SNAT. A node with zero local ready pods fails the cloud LB's health-check probe.
</details>
