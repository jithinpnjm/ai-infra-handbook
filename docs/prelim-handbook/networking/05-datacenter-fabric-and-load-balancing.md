---
id: "ph-net-05"
title: "Data-centre fabric, overlays and load balancing"
sidebar_label: "5. Fabric and load balancing"
sidebar_position: 5
description: "Leaf-spine design, oversubscription, failure domains, VXLAN overlays, and L4/L7 load balancing and ECMP."
---

# Data-centre fabric, overlays and load balancing

## 2.18 Data-center topologies: Clos, leaf-spine, oversubscription, failure domains and resilience

### 2. What makes a fabric?

![Data-center fabric, leaf-spine and resilience](/img/linux-prelims/66a-fabric-leaf-spine.jpg)

*Figure: What makes a fabric, leaf-spine Clos topology, oversubscription and resilience.*

"Fabric" is overused in marketing. A real fabric has three parts:

1. **Topological regularity.** It is built from many identical, interchangeable sub-topologies (pods or leaf-spine blocks), so you can replicate hardware, software and configuration. If you know how to build one block, you know how to build the hundredth.
2. **Scale-out growth.** Bandwidth and port count grow by adding more of the same equipment (another pod or spine), not by replacing devices with bigger ones. A hierarchical network scales up with bigger aggregation or core boxes, a fabric scales out within each device's port-count limit.
3. **Specific performance goals.** Failures are measured and handled at pod, rack or link level, and workload mobility must converge quickly. The metric to watch is oversubscription (edge bandwidth versus fabric bandwidth). The goal is low jitter and queueing delay as well as low latency, usually reached by avoiding contention, not by elaborate QoS.

An overlay alone does not make a fabric, nor does a high-bandwidth network or a network full of ECMP.

#### East-west, disaggregation and the jitter problem

In converged servers, component traffic runs on an internal bus, so the network sees mostly north-south traffic (in and out of the building). Disaggregated storage, virtualised services, microservices and distributed training put processors across the network from their data. Hyperscale operators see roughly ten bits of east-west traffic (machine to machine inside the data centre) for every bit of north-south.

As a result, application performance depends on network delay and jitter (variation in delay from packet to packet). An application waiting on many replies is as slow as the slowest, congestion that adds a fraction of a second slows the whole application, and one slow service can cascade into others. AI training is extreme because synchronous collectives make every step wait for the slowest transfer.

Terms: *converged* (all resources in one server), *disaggregated* (storage, memory and network reachable as virtual resources across the network, so hardware can be white-box), *hyperconverged* (resources stay with the compute node but are virtualised and shared), *composable* (assembled on demand). White-box switches run open NOS such as SONiC or Cumulus on merchant silicon, separating hardware, NOS and applications (chapters 2.28 and 2.29). For any AI design, treat the network as part of the computer and size it with jitter in mind.

### 3. Leaf-spine (folded Clos)

Two rules make leaf-spine easy: every leaf reaches every spine, and no spine talks to another spine. A Clos network (Charles Clos, 1953, for telephone switching) builds one large non-blocking switch out of stages of smaller switches. A data-center leaf-spine is a *folded* Clos: the same leaf switches serve as input and output stage.

Leaves (ToR switches) are where servers and other devices attach, and all external connectivity enters through them. Spines connect leaves to each other. Spines never connect to other spines and no devices attach to spines, because cross-links add complexity.

In a 3-stage fabric every leaf connects to every spine, so any two leaves are exactly two hops apart through any of S spines, giving S equal-cost paths. The control plane stays simple because equal paths and loop-free connectivity come built in. The complexity of real fabrics comes from cross-links, overlays and traffic engineering.

Counted unfolded, leaf-spine is a 3-stage Clos (leaf, spine, leaf). A super-spine tier gives 5 stages (leaf, spine, super-spine, spine, leaf), and a 7-stage fabric adds another tier. More stages give more ports but more hops and latency.

#### Sizing a 3-stage fabric

Start with switches that have R ports at the same speed. In a non-oversubscribed (1:1) leaf, half the ports face servers and half face spines:

- The number of spines is R/2 (one uplink from each leaf to each spine).
- Each spine has R ports, one per leaf, so the maximum number of leaves is R.
- The maximum number of servers/endpoints is R leaves × R/2 = **R²/2**.

Worked example, 64-port 400G switches: each leaf has 32 downlinks and 32 uplinks, so there are 32 spines and up to 64 leaves, giving up to 2,048 endpoint ports. In AI terms each GPU NIC is one endpoint, so that is 256 eight-GPU servers. The fabric needs 64 leaves plus 32 spines = 96 switches, with 2,048 server cables and 2,048 leaf-spine links.

Oversubscription changes the split: a leaf with d downlinks and u uplinks runs at d:u. 48 downlinks and 16 uplinks give 3:1, meaning that if every server transmitted at full speed together they would need three times what the uplinks carry. Hyperscale general compute often runs 3:1 because web servers rarely all transmit at once. AI back-end networks target 1:1 at the leaf-spine tier because collectives saturate every NIC at the same time.

#### Oversubscription and contention

Oversubscription is the bandwidth offered to endpoints over the bandwidth into the fabric: the worst-case contention when every endpoint sends at line rate. A ToR with 320 Gb/s of server ports and 180 Gb/s of uplinks is 1.78:1, about 2:1 oversubscribed.

**Non-blocking versus non-contending** are different. A non-blocking fabric has enough internal capacity that no connection pattern is blocked by the fabric's internals. Packet-switched networks cannot be truly non-blocking, though: several sources can send to one destination and that destination's link becomes the bottleneck. A non-contending fabric is a stronger property that avoids any two flows competing for a link at the same time, as circuit-switched networks do with inbound scheduling.

Packet-switched fabrics handle **incast** (many-to-one bursts) either by scheduling (source-side admission, credit-based or request-grant flow control) or with adequate buffers, congestion signalling (ECN, DCQCN, PFC) and load balancing. Collectives create deterministic, synchronous many-to-one patterns, so AI fabrics combine a 1:1 topology with congestion control and load balancing, and rely on bandwidth-optimal all-reduce algorithms (ring, tree).

#### Capacity under failure

Always size for the failure case, because a 1:1 design has no slack. With S spines and one down, each leaf keeps (S-1)/S of its uplink capacity: 96.9% for 32 spines, 75% for 4 spines. A 1:1 design stays oversubscribed until the failure is repaired. Build in spare capacity (N+1 spines or rails), fast detection with BFD, rerouting, and job-level resilience (checkpointing, elastic training). The concrete question: what fraction of leaf-to-leaf bandwidth survives losing a spine, a leaf, a link, a whole rail group or a power domain? Work this out for one spine, one leaf and one rail group before committing to 1:1.

### 10. Resilience and redundancy

A partial failure (a flaky cable that drops bursts, recovers, and drops again) is harder to handle than a clean one, and redundancy alone does not solve it.

#### What failures look like to applications

A link failure can cause complete flow failure (if filters or policy block the alternate path), a step change in delay (more hops, queues, serialisation), a burst of jitter, drops for packets in flight at the failure moment, duplicates (microloops with short retransmit timers), and reordering (a microloop resolves while a later packet passes an earlier one). A microloop is a brief routing loop while routers update at slightly different moments. Packet networks cannot eliminate these fully, and technologies that try often add complexity that hurts more. The tools are fast reroute, exponential backoff, graceful restart, ECMP, and application tolerance (retries, idempotency, checkpointing).

#### Measures

MTBF (mean time between failures) = total time / number of failures. MTTR (mean time to repair) = total outage time / number of outages. **Availability = MTBF / (MTBF + MTTR)** = uptime / (uptime + downtime). Availability is stated in nines: three nines (99.9%) allows about 8.8 hours of downtime per year, four nines (99.99%) about 52.6 minutes, five nines (99.999%) about 5.3 minutes. Define what counts as down before quoting a number (whole network, a service, a tenant, a rail, a percentage of capacity). For AI, a degraded fabric such as 7/8 rails may be available for a job but still fail the SLO.

Two informal measures: **MTBM** (mean time between mistakes) depends on configuration complexity and change processes, and the **2 a.m. rule** says not to build what you cannot fix at 2 a.m. **MTTI** (mean time to innocence) is how long it takes to prove the network is not at fault, which requires before-and-after telemetry.

### 13. Common mistakes

- Choosing a topology from a diagram alone. Compute ports, switches, optics, power and failure-case capacity first, because a drawing never runs out of ports. Calling a hierarchical network a fabric, or scaling up when scale-out was available.
- Setting oversubscription by habit (3:1 for collectives that need 1:1), ignoring top-tier oversubscription, or connecting devices to spines or cross-linking spines without understanding the control-plane consequences.
- Shared risk behind redundant links: a power feed, cable tray, line card or optic-vendor firmware bug can take down links that look independent.
- Rail cabling errors (two rails on one leaf, rails swapped between servers). Check with LLDP, `ibnetdiscover` and NCCL tests.
- Dismissing inter-rail traffic (PXN and MoE all-to-all make it matter), and ignoring MTU, optics reach and breakout rules.
- Designing for the average instead of the failure case, and having no maintenance and drain plan before the build starts.

### 14. Interview angles

- "Why leaf-spine? How many servers can you attach with R-port switches at 1:1?"
- "What is oversubscription? What would you choose for an AI back-end and why?"
- "Rail-optimised versus rail-unified: pros, cons, failure impact."
- "How do you scale to 32K GPUs? What are the trade-offs of 5-stage, multi-plane, dragonfly?"
- "What is a scheduled fabric / VOQ and why does it help incast?"
- "Define availability; compute downtime for four nines. What hides single points of failure?"
- "What is an SRLG? Give examples in a data centre."
- "What distinguishes a fabric from a hierarchical network?"
- "Where would you place leaves: ToR, MoR or EoR, and why?"

### Checkpoint questions (20)

<details>
<summary>1. What three characteristics define a network "fabric", and how does scale-out differ from scale-up (Computer Networking Problems and Solutions, chapter 25)?</summary>

Regular topology (many identical, interchangeable sub-topologies), scale-out growth (add more switches or pods of the same kind instead of replacing core switches with bigger chassis, which is scale-up), and specific east-west performance goals (bounded oversubscription, fast convergence, low queueing delay and jitter).
</details>

<details>
<summary>2. State the two fundamental rules of a standard 3-stage folded Clos (leaf-spine) topology.</summary>

Every leaf connects to every spine, making every leaf-to-leaf path exactly 2 switch hops (leaf, spine, leaf) across S equal-cost paths. Spines connect only to leaves: no spine-to-spine cross-links, and no servers attach directly to spines.
</details>

<details>
<summary>3. For a 3-stage folded Clos built from R-port switches at 1:1 (non-oversubscribed), derive the maximum number of spines, leaves, and endpoints (R^2 / 2), and evaluate for R = 64.</summary>

At 1:1 each leaf uses R/2 ports down and R/2 up (one uplink per spine), so S = R/2 spines. Each R-port spine connects to at most L = R leaves. Endpoints = L × R/2 = R²/2. For R = 64: 32 spines, 64 leaves (96 switches), 64²/2 = 2,048 endpoint ports (256 eight-GPU servers), 2,048 server cables and 2,048 leaf-spine cables.
</details>

<details>
<summary>4. What is the maximum number of 1:1 endpoints in a 5-stage Clos of R-port switches (R^3 / 4), and what is the hop count across a 5-stage Clos?</summary>

A 5-stage Clos (leaf, spine, super-spine, spine, leaf) has 4 switch hops end to end. Each pod spine uses R/2 ports down and R/2 up to super-spines, supporting up to R³/4 endpoints at 1:1. For R = 64: 65,536 endpoints.
</details>

<details>
<summary>5. Define Oversubscription Ratio, why AI training back-end fabrics use 1:1 at the leaf tier, and what fraction of capacity survives losing 1 of S spines.</summary>

Oversubscription ratio = aggregate downlink bandwidth to servers / aggregate uplink bandwidth to spines (48 down, 16 up = 3:1). General cloud compute can run 2:1 or 3:1 because VMs rarely burst together. AI training collectives (`AllReduce`, `AllToAll`) drive every GPU NIC at 100% line rate together, so they need 1:1. Losing 1 of S spines leaves (S-1)/S: for 32 spines 31/32 = 96.9%, a 3.1% loss.
</details>

<details>
<summary>6. What is the difference between a Non-Blocking fabric and a Non-Contending fabric (Computer Networking Problems and Solutions, chapter 25)?</summary>

A non-blocking fabric (such as a 1:1 Clos) has enough bisection bandwidth that any permutation of one-to-one sender/receiver pairs can run at full rate if routed over disjoint links. A packet-switched Clos is still contending: two flows can hash onto the same spine uplink (an ECMP collision), and several senders can transmit to one receiver at once (incast). A non-contending fabric (a credit-scheduled cell fabric with fabric-wide VOQs) arbitrates grants before transmission, so two flows never contend for the same link at the same time.
</details>

<details>
<summary>7. Explain a Rail-Optimized Design (ROD) for 8-GPU servers, including intra-rail vs. inter-rail traffic and NCCL PXN (AI Data Center Network Design and Technologies, chapter 3).</summary>

NIC i (0..7, paired with GPU i) on every server connects to leaf i of an 8-leaf rail group (a stripe). All GPU i's across the 32 servers in the stripe sit on the same leaf, one hop apart: intra-rail traffic. Traffic between different GPU indices (GPU 0 to GPU 3) is inter-rail and would normally take 2 hops (leaf, spine, leaf). NCCL PXN avoids those spine hops by forwarding the data inside the source server over NVLink/NVSwitch to the local GPU on the destination's rail, which then leaves on that rail's leaf in one hop.
</details>

<details>
<summary>8. Compare Rail-Optimized (ROD), Rail-Only, and Rail-Unified (RUD) topologies.</summary>

- Rail-optimised (ROD): one NIC per GPU to its matching rail leaf (Leaf 0..7), with spines connecting rails and pods. Intra-rail latency is one hop, and a single leaf failure loses only 1/8 of the bandwidth.
- Rail-only: eight independent rail networks with no spines between rails. All inter-rail traffic is routed inside servers over NVLink/NVSwitch, removing inter-rail spine cost and isolating faults per rail.
- Rail-unified (RUD): all eight NICs of a server connect to the same local ToR leaf, allowing short in-rack copper DAC cabling, but one ToR leaf failure takes down the whole server (8/8 GPUs).
</details>

<details>
<summary>9. Compare ToR (Top-of-Rack), MoR (Middle-of-Row), and EoR (End-of-Row) switch placements for GPU clusters (AI Data Center Network Design and Technologies, chapter 3).</summary>

- ToR: leaf switches inside each server rack. Shortest cables (copper DAC or AEC), suits rail-unified designs, but uses rack space and power in dense GPU racks (20 to 40+ kW).
- MoR: leaves for all 8 rails in network racks in the middle of the row (about 6 racks each way). Keeps switch heat and power out of GPU racks. Each server cables its 8 NICs to the 8 rail leaves.
- EoR: leaves in dedicated racks at the end of the row. Longest cables (about 10 racks), needing AOC or optical transceivers.
</details>

<details>
<summary>10. How does a Scheduled (Cell-Based) Fabric with Fabric-Wide VOQs work (AI Data Center Network Design and Technologies, chapter 3)?</summary>

In a scheduled cell fabric (Broadcom Jericho3-AI with Ramon3, Cisco Silicon One), the ingress leaf slices packets into fixed-size cells (64 to 256 bytes) held in virtual output queues, one per destination egress port across the whole fabric. The egress leaf's credit scheduler grants bandwidth, the cells spray evenly across every spine link in parallel, and the egress leaf reassembles the packet in order. The result is about 100% link utilisation with no ECMP elephant-flow collisions and no incast buffer drops.
</details>

<details>
<summary>11. Compare a Dragonfly (and Sparse Dragonfly) topology with a 5-stage Clos (AI Data Center Network Design and Technologies, chapter 3).</summary>

A 5-stage Clos needs 4 switch hops plus a full super-spine layer and its optics. A dragonfly groups local switches (fully meshed in a canonical dragonfly, a 2-tier leaf-spine Clos in a sparse dragonfly) and links each group directly to every other group through global links. Diameter stays about 3 hops with fewer switches and optical transceivers. The cost is adaptive or non-minimal Valiant routing, needed when direct inter-group links saturate.
</details>

<details>
<summary>12. What is the diameter formula for a k-dimensional Torus, and why is a Torus well-suited to nearest-neighbor workloads but poor for random all-to-all?</summary>

Diameter = sum of floor(n_i / 2) over the dimensions (a 4 × 4 × 4 3D torus: 2+2+2 = 6 hops). Each node needs only 2k ports and no spine switches. Nearest-neighbour hops (stencil, pipeline or tensor rings) are one hop, but random all-to-all crosses many intermediate nodes and has lower bisection bandwidth than a Clos.
</details>

<details>
<summary>13. How does a Multi-Planar GPU fabric work (AI Data Center Network Design and Technologies, chapter 3)?</summary>

Instead of one giant 5-stage Clos with a single shared failure domain, each GPU's high-speed NIC (400G or 800G) is split through breakout cables into 2 or 4 independent 2-tier fabrics (planes), each with its own leaves, spines and control plane. The NIC sprays one flow's packets across all planes in parallel and the receiving NIC reorders them. Hop count stays at 2 tiers and the fabric survives the complete loss of one plane.
</details>

<details>
<summary>14. How do an AI Inference data center and the three server fabrics (Front-End, Storage, Back-End) differ in topology (AI Data Center Network Design and Technologies, chapter 3)?</summary>

Every training server connects to three networks: the back-end compute fabric (1:1, rail-optimised or multi-plane RoCEv2/InfiniBand for GPU-to-GPU collectives), the storage fabric (sized for parallel dataset reads and synchronous checkpoint bursts), and the front-end and management fabric (north-south client ingress, SSH, Kubernetes control). Dedicated inference data centers, where a model fits inside one server or NVLink domain, carry mostly north-south client and API traffic and use a conventional 3- or 5-stage Clos with L4 and L7 load balancers, not rail-aligned fabrics.
</details>

<details>
<summary>15. Explain how Exponential Backoff and Link-State Flooding Reduction (RFC 8099) protect a dense fabric control plane (Computer Networking Problems and Solutions, chapter 20).</summary>

- Exponential backoff (`timers throttle spf 50 100 5000`): the first SPF and update run after 50 ms for fast convergence after a single failure, and if a link keeps flapping the wait doubles (100, 200, 400 ms ... up to 5,000 ms), slowing state change before the CPU overloads.
- Link-state flooding reduction (RFC 8099, `distoptflood`): with 64 leaves each connected to 32 spines, naive flooding sends 64 × 32 = 2,048 copies of every LSA. Electing a minimal flooding tree over the mesh removes more than 95% of the duplicates.
</details>

<details>
<summary>16. List the five ways a single physical link failure manifests to an application (Computer Networking Problems and Solutions, chapter 23).</summary>

Beyond a hard outage: (1) complete flow failure if an ACL or NAT blocks the backup path; (2) a step increase in baseline delay (longer backup path, higher serialisation delay); (3) a burst of jitter from queueing during the reroute; (4) packet loss for packets in flight on the failed link before BFD or carrier detection; (5) out-of-order and duplicate packets from micro-loops during FIB convergence.
</details>

<details>
<summary>17. State the formulas for MTBF, MTTR, and Availability, and state the allowed annual downtime for Three, Four, and Five Nines.</summary>

MTBF = total operating time / number of failures. MTTR = total downtime / number of failures. Availability = MTBF / (MTBF + MTTR). A year is 525,600 minutes: three nines (99.9%) allows 8.76 hours (525.6 minutes), four nines (99.99%) 52.6 minutes, five nines (99.999%) 5.26 minutes.
</details>

<details>
<summary>18. What are MTBM (and the "2 a.m. rule") and MTTI (Computer Networking Problems and Solutions, chapter 23)?</summary>

MTBM, mean time between mistakes, measures how often human or automation errors cause an outage and is proportional to design complexity. The 2 a.m. rule: never deploy a clever design the on-call engineer cannot understand and troubleshoot at 2 a.m. MTTI, mean time to innocence, measures how quickly the network team can prove, with objective telemetry (BFD, queue counters, synthetic probes), whether a slow training job is caused by the network or by the application or storage.
</details>

<details>
<summary>19. Why do data-center operators prefer "Drain -> Upgrade -> Undrain" over ISSU (In-Service Software Upgrade)?</summary>

ISSU upgrades a switch's NOS while the data plane keeps forwarding, using stateful control-plane handoffs through graceful restart, and those complex handoffs often hit software bugs that drop the switch anyway. A Clos fabric has N-way ECMP redundancy, so operators drain the switch first (`bgp graceful-shutdown`, IS-IS `overload`, OSPF `max-metric`), verify no traffic remains, do a clean reboot upgrade, and undrain. Far simpler and safer.
</details>

<details>
<summary>20. Reproduce the switch and cable counts for the Section 11 4,096-GPU (512 servers x 8 GPUs) 5-stage Clos fabric using 64 x 400G switches.</summary>

- Leaves: 32 down and 32 up per leaf, so 4,096 / 32 = 128 leaf switches, in 4 pods of 1,024 GPUs with 32 leaves each.
- Spines: 32 per pod × 4 pods = 128 spines, with 32 ports down to pod leaves and 32 up toward super-spines (4,096 spine uplinks).
- Super-spines: at 2:1 inter-pod oversubscription, 2,048 links go up, and 2,048 / 64 = 32 super-spine switches (64 at 1:1).
- Total: 128 + 128 + 32 = 288 switches, with 4,096 server cables, 4,096 leaf-spine cables and 2,048 spine-to-super-spine cables. Losing 1 spine in a pod costs 1/32 = 3.1% of capacity, within the 5% target.
</details>

## 2.17 Overlays: tunnels, VXLAN, EVPN, segment routing and SD-WAN

### 1. What is a virtual network?

![Overlays, tunnels and VXLAN](/img/linux-prelims/66b-overlays-vxlan.jpg)

*Figure: Virtual networks, tunnels, and VXLAN with VNI, VTEP and MTU overhead.*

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

**Definition used here.** A tunnel is a virtual link: an outer header wraps an inner header, the inner header is at the same layer or lower than the outer (Ethernet inside IPv6 and UDP), and at least some devices on the path forward on the outer header alone. Underlay and overlay usually describe a whole virtual topology, not a single VPN session.

#### What every virtualization solution must solve

1. **Encapsulation.** How do you place traffic inside the tunnel so packets and control-plane information stay separate from the underlay? The underlay hardware must support the encapsulation (ASICs must parse and hash it), and every encapsulation adds overhead that shrinks the payload. PMTUD handles encapsulated packets poorly, so tune the MTU by hand at the encapsulation point (chapter 2.7).
2. **Reachability advertisement.** How does the headend learn which destinations sit behind which tunnel endpoint? In the *integrated* model the tunnel is just another link in one routing table and recursive lookups resolve it. In the *overlay (over-the-top)* model a separate control plane, database or VRF carries overlay reachability and a classifier picks the table (by ingress interface or VNI).
3. **Optional: QoS.** Copy markings (DSCP, PCP, ECN) between inner and outer headers, and optionally traffic-engineer the tunnel's path (chapter 2.19).

### 3. VXLAN

Virtual machines on hypervisors across a routed network must sit on the same Layer-2 segment and keep their address and neighbours when they move between racks. VXLAN (Virtual eXtensible LAN) carries Ethernet frames over UDP so a routed L3 network can provide L2 segments to hosts and VMs.

```text
| Outer Eth | Outer IP (VTEP src → VTEP dst) | UDP (src=hash, dst 4789) | VXLAN hdr (flags, VNI 24b) | Inner Ethernet frame | payload |
```

The outer headers carry the packet across the underlay, the VXLAN header carries the VNI, and the inner frame is the original Ethernet frame.

The **VNI** (VXLAN Network Identifier) is a 24-bit segment ID, far more than the 4094 VLANs. A **VTEP** (VXLAN Tunnel Endpoint) encapsulates frames into UDP and IP and decapsulates them, where the overlay meets the underlay. It can be a hypervisor vSwitch, a leaf switch, a Linux `vxlan` device or a DPU, each with an underlay IP (usually a loopback `/32`). A local VLAN, port or bridge maps to a VNI.

**BUM traffic** (unknown-unicast, broadcast, multicast) has no single destination. Original VXLAN used flood-and-learn: BUM frames go to a multicast group per VNI (needs PIM in the underlay), or the VTEP replicates them at the head end to a configured list of remote VTEPs. Remote MACs are learned from the source of decapsulated frames. Simple, but it floods and scales poorly. Modern deployments use a control plane, EVPN, to distribute MAC and IP reachability and suppress flooding.

VXLAN adds 50 bytes to every packet. Set jumbo frames on the underlay (e.g. 9216) so tenants keep 1500, or with a 9100+ underlay tenants can use 9000. Data-centre switches and many NICs encapsulate and decapsulate at line rate (check `ethtool -k` for `tx-udp_tnl-segmentation` and tunnel checksum offload).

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

### 9. Common mistakes

- Forgetting the MTU tax: tunnels look fine with small pings and hang on real traffic. Test with a large don't-fragment ping and a real transfer before sign-off.
- Non-UDP encapsulations give no ECMP entropy if you hash only on outer addresses. Do not treat the overlay as independent of the underlay: monitor both.
- Mismatched route targets or VNI maps, non-unique RDs, and not planning VNIs and VRFs in advance.
- Using EVPN or VXLAN where plain routing would do, stretching L2 widely for convenience, and believing VNI separation equals security without ACL and VRF discipline.
- Ignoring shared risk groups (breaks path redundancy), and running RoCE through an overlay without checking lossless queue handling.

### 10. Interview angles

- "What are underlay and overlay? What happens to a packet in a tunnel hop by hop?"
- "How does VXLAN differ from a VLAN; what is a VTEP; how is BUM traffic handled?"
- "What does EVPN add to VXLAN? Name the route types and their purposes."
- "Symmetric versus asymmetric IRB; what is an anycast gateway?"
- "How do you handle MTU in an overlay?"
- "How does the underlay get entropy for ECMP with VXLAN?"
- "Explain segment routing node and adjacency SIDs; what are PUSH/POP/CONTINUE?"
- "What are SD-WAN's building blocks?"
- "What is an SRLG and why does it matter for overlay redundancy?"
- "Why do GPU back-end fabrics usually avoid overlays?"

### Checkpoint questions (20)

<details>
<summary>1. Define a Tunnel, an Overlay, an Underlay, and a Recursive Lookup.</summary>

A tunnel is a virtual point-to-point link: an outer header wraps an inner packet and devices in between forward on the outer header alone. An overlay is a complete virtual network built from tunnels. The underlay is the physical or routed network that carries the tunnel packets. A recursive lookup happens when a headend routes an inner packet into a tunnel interface and then looks up the tailend's IP (the VTEP address) in the underlay routing table to get the next hop and outgoing interface.
</details>

<details>
<summary>2. What two fundamental questions (plus one optional question) must every network virtualization technology answer?</summary>

(1) How packets are encapsulated: the wrapping must isolate virtual traffic from the underlay and account for the MTU tax and hash support in ASICs and ECMP. (2) How reachability is advertised: headends must learn which inner MAC and IP destinations sit behind which tailend, via one integrated routing table or a separate overlay control plane or VRF. Optional third: QoS, copying inner DSCP, PCP and ECN to the outer header and mapping onto underlay queues.
</details>

<details>
<summary>3. Compare `VXLAN` (RFC 7348), Geneve (RFC 8926), GRE, and IPIP across header overhead, UDP ports, and underlay ECMP entropy.</summary>

- VXLAN: 50 bytes on IPv4 (14 outer Ethernet + 20 IP + 8 UDP + 8 VXLAN), UDP destination port 4789 (legacy Linux and Flannel default 8472), 24-bit VNI giving 16,777,216 segments.
- Geneve: 50 bytes or more, UDP port 6081, 24-bit VNI plus variable TLV options (OVN-Kubernetes, Cilium, Antrea).
- GRE: 24 bytes, IP protocol 47, no UDP port.
- IPIP: 20 bytes, IP protocol 4, no UDP port.

VXLAN and Geneve set the outer UDP source port to a hash of the inner 5-tuple, so standard underlay switches spread flows across ECMP automatically.
</details>

<details>
<summary>4. What are a `VNI` and a `VTEP` in VXLAN, and how does VXLAN handle `BUM` (*Broadcast, Unknown-unicast, Multicast*) traffic without EVPN?</summary>

The VNI is a 24-bit segment ID naming a virtual L2 or L3 domain. The VTEP is whatever encapsulates and decapsulates VXLAN (switch, hypervisor, DPU, Linux `vxlan0`), using an underlay IP, usually a loopback `/32`. Without a control plane, VXLAN uses flood-and-learn: BUM frames go to an underlay multicast group per VNI or are replicated at the head end (one unicast copy to each remote VTEP in the `00:00:00:00:00:00` FDB entry), and the VTEP learns remote MACs from incoming data packets.
</details>

<details>
<summary>5. What does `BGP EVPN` (RFC 7432 / RFC 8365, address family `l2vpn evpn`) replace in VXLAN?</summary>

It replaces data-plane flood-and-learn with a proactive MP-BGP control plane. Each leaf VTEP learns attached hosts' MAC and IP (from the port, ARP or ND) and advertises them to every other VTEP in `l2vpn evpn` updates. Unknown-unicast flooding stops, leaves answer ARP and ND locally, and bridging and routing (IRB) end up in one protocol.
</details>

<details>
<summary>6. Match all five `BGP EVPN` Route Types (1 through 5) to their exact functions.</summary>

- Type 1, Ethernet Auto-Discovery: reachability per Ethernet Segment and per EVI, supporting active-active multihoming aliasing and fast mass withdrawal on link failure.
- Type 2, MAC/IP Advertisement: a host MAC and optionally its IP, with L2 VNI, L3 VNI, VTEP next hop and MAC mobility sequence number.
- Type 3, Inclusive Multicast Ethernet Tag (IMET): announces a VTEP is in a VNI, building the head-end replication list for BUM.
- Type 4, Ethernet Segment: finds VTEPs attached to the same multihomed 10-byte ESI and elects the Designated Forwarder (DF) for BUM toward the server.
- Type 5, IP Prefix: IPv4 and IPv6 subnet prefixes (RFC 9136) and external routes into tenant IP-VRFs.
</details>

<details>
<summary>7. What is the difference between a Route Distinguisher (`RD`) and a Route Target (`RT`) in EVPN / VPNs?</summary>

- RD: a 64-bit value (e.g. 10.255.0.11:100) prepended to a MAC or IP prefix so overlapping tenant addresses stay unique in BGP updates. Without it a route reflector or spine would overwrite one tenant's 10.0.0.0/24 with another's.
- RT: a BGP extended community (e.g. 65000:10100) controlling import and export policy: which MAC-VRFs and IP-VRFs on a receiving VTEP import the route.
</details>

<details>
<summary>8. How does EVPN `ARP/ND Suppression` work, and how does EVPN handle VM/container live migration (`MAC Mobility`)?</summary>

Type 2 routes give every leaf in the VNI the (MAC, IP) bindings, so a leaf receiving an ARP request or IPv6 Neighbor Solicitation for a remote host answers from its own EVPN ARP cache instead of flooding (ARP/ND suppression). When a VM or container live-migrates, the new leaf originates a Type 2 route with a higher MAC Mobility sequence number, and every VTEP updates its FDB to the new VTEP.
</details>

<details>
<summary>9. Contrast `Asymmetric IRB` and `Symmetric IRB` (*Integrated Routing and Bridging*), and explain why Symmetric IRB scales better.</summary>

In asymmetric IRB the ingress leaf routes straight into the destination subnet's L2 VNI and the egress leaf only bridges, so every leaf must configure every L2 VNI and subnet. In symmetric IRB the ingress leaf routes into a per-tenant L3 VNI (an IP-VRF) and the egress leaf routes from it into the local L2 VNI. Each leaf needs only its locally attached L2 VNIs plus one L3 VNI per tenant, so it scales better.
</details>

<details>
<summary>10. What is a Distributed Anycast Gateway in an EVPN fabric, and what must match across all leaf switches?</summary>

Every leaf serving a subnet configures the same default gateway IP and the same virtual MAC on its local VLAN SVI. A host always reaches its gateway on its own top-of-rack leaf in one hop, and if a VM live-migrates to another rack its cached gateway IP and MAC stay valid, so it need not ARP again.
</details>

<details>
<summary>11. Why must spine switches acting as EVPN route servers set `next-hop-unchanged` on `l2vpn evpn` eBGP sessions?</summary>

The BGP `NEXT_HOP` of a Type 2, 3 or 5 route is the originating leaf's VTEP loopback IP, which remote leaves use as the outer VXLAN destination. By default eBGP rewrites the next hop to the spine's own IP, so unless the spine leaves it unchanged (or terminates and re-originates the tunnels), it would attract encapsulated packets it cannot bridge.
</details>

<details>
<summary>12. How do you configure a scalable Single-VXLAN-Device (`vxlan0` with `external` / `vnifilter`) on Linux for FRR EVPN?</summary>

Instead of a `vxlanN` and `brN` per VNI, create one VLAN-aware bridge (`ip link add br0 type bridge vlan_filtering 1`) and one VXLAN device (`ip link add vxlan0 type vxlan dstport 4789 local 10.255.0.11 nolearning external vnifilter`), enslave `vxlan0` to `br0`, then map VLANs to VNIs with `bridge vlan add dev vxlan0 vid 100` and `bridge vni add dev vxlan0 vni 10100`.
</details>

<details>
<summary>13. What are a `Node SID` and an `Adjacency SID` in Segment Routing (RFC 8402)?</summary>

- Node SID: a globally unique segment ID advertised in the IGP (OSPF or IS-IS) representing one router's loopback. Any router forwards a packet carrying it along the shortest IGP path (including ECMP) to that node.
- Adjacency SID: a locally significant ID for one outgoing interface to one neighbour, forcing traffic onto that specific link without ECMP hashing.
</details>

<details>
<summary>14. How do `PUSH`, `POP`, and `CONTINUE` work in `SR-MPLS`?</summary>

An SR-MPLS label is a 32-bit shim holding a 20-bit label from the SR Global Block (SRGB), 3-bit Traffic Class, 1-bit Bottom-of-Stack and 8-bit TTL. The ingress router PUSHes an ordered stack of Node and Adjacency SIDs (e.g. [103, 107]). Transit routers on the shortest path to 103 CONTINUE (an MPLS SWAP with the same label 103). At node 103 (or its penultimate hop via PHP), label 103 is POPped, exposing 107 as the new top label toward node 107.
</details>

<details>
<summary>15. How does `SRv6` (RFC 8754 / RFC 8986) encode segments without MPLS, and what are `Locator`, `Function`, `Argument`, and `uSID`?</summary>

SRv6 encodes each segment as a 128-bit IPv6 address, carried in a Segment Routing Header (SRH) or, with uSIDs, directly in the IPv6 destination address. Each SID is Locator : Function : Argument. The Locator is the routable IPv6 prefix of the target node. The Function is the local action on arrival (End advances the segment, End.X cross-connects out an adjacency, End.DT4/End.DT6 decapsulate and look up in an IPv4/IPv6 VRF). The Argument passes optional parameters. A uSID packs several 16-bit micro-segments into one 128-bit address (e.g. six with a 32-bit block).
</details>

<details>
<summary>16. What are the core architectural components of an `SD-WAN` solution?</summary>

(1) Edge appliances (vEdge, cEdge) terminating several underlay transports (MPLS, broadband Internet, 5G/LTE). (2) Encrypted IPsec or WireGuard overlay tunnels across all transports. (3) A central control plane or orchestrator (OMP or BGP over TLS) distributing routes, keys and security policies, avoiding a full mesh of IKE sessions. (4) Continuous active and passive probing of loss, latency and jitter, steering each application onto a transport that meets its SLA.
</details>

<details>
<summary>17. What are "Interaction Surfaces" and "Shared Risk Link Groups" (SRLGs) in virtualized networks?</summary>

Interaction surfaces are the points where overlay and underlay control planes touch: for example, an overlay BFD or keepalive timer shorter than the underlay's ECMP or BFD convergence time lets a single underlay flap tear the overlay down and cause churn. An SRLG is a set of logically separate overlay links sharing one physical failure domain (a fibre trench, patch panel, line card, spine switch), so "redundant" overlay paths fail together (fate sharing).
</details>

<details>
<summary>18. Why do high-performance AI GPU back-end fabrics (RoCE v2 and InfiniBand) generally avoid running VXLAN overlays on the collective path?</summary>

(1) Every packet pays the 50-byte MTU and goodput tax. (2) Lossless QoS gets complicated: inner DSCP and ECN must be copied to the outer header on encapsulation and restored on decapsulation, and PFC acts on the physical link. (3) NICs must support stateless RDMA with VXLAN encapsulation and decapsulation and BTH UDP source-port entropy. (4) Troubleshooting spans two layers when a collective stalls.
</details>

<details>
<summary>19. If RoCE v2 traffic MUST traverse a VXLAN overlay, what three QoS/hardware requirements must be verified?</summary>

(1) The VTEP copies inner DSCP and ECN to the outer VXLAN IP header on encapsulation and copies the outer ECN marking (CE = 11) back to the inner header on decapsulation, so DCQCN still works end to end. (2) Outer UDP source ports keep per-QP hash entropy. (3) Underlay switches map the outer DSCP or PCP into lossless PFC queues, with an MTU of 9216.
</details>

<details>
<summary>20. Walk through the layered troubleshooting sequence when Host A in VNI `10100` on Leaf 1 cannot ping Host B in VNI `10100` on Leaf 3.</summary>

Start with the underlay: from Leaf 1 `ping -M do -s 8900` to Leaf 3's VTEP loopback (underlay reachability and jumbo MTU). Then `show bgp l2vpn evpn summary` (sessions Established?), `show evpn vni 10100` (does Leaf 1 see Leaf 3's VTEP IP in the Type 3 replication list, and do route targets match?), `show evpn mac vni 10100` and `show bgp l2vpn evpn route type macip` (was Host A learned locally on `br0` and advertised, was Host B's Type 2 route received and installed in `bridge fdb show dev vxlan0`?). Finally capture on the underlay with `tcpdump -ni swp1 udp port 4789` to confirm encapsulated packets leave and arrive.
</details>

## 2.20 Load balancing: L4, L7, ECMP hashing, proxies and inference traffic

### 1. What a load balancer does

![Load balancing: L4 vs L7, algorithms and health checks](/img/linux-prelims/66c-load-balancing-basics.jpg)

*Figure: What a load balancer does, algorithms, health checks and draining.*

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

#### Packet paths

- **Proxy mode** (L4 or L7): the balancer terminates the client connection and opens a separate one to the backend, so it can modify, buffer, retry and inspect. The backend sees the balancer's address, so preserve the client IP with `X-Forwarded-For`, `Forwarded` or PROXY protocol. Stateful, costs CPU and memory, bounded by the balancer's capacity.
- **NAT mode**: the balancer rewrites the destination IP (DNAT) and the source if needed (SNAT/masquerade). Replies must come back through it: the backend's default gateway is the balancer, or SNAT is used, which hides the client IP.
- **Direct Server Return (DSR, `DR` in IPVS)**: the reply goes straight to the client. The balancer rewrites only the destination MAC on the same L2 segment, or tunnels with IPIP, GRE or GUE. The backend holds the VIP on a non-ARPing interface (`lo` with `arp_ignore=1` and `arp_announce=2`, chapter 2.3) and replies with the VIP as source. Because replies are usually much larger than requests, skipping the balancer gives huge throughput and the backend sees the real client IP. Limits: L2 adjacency or tunnels, no L7 features, careful health checking, asymmetric flows complicate firewalls.
- **Tunnel/encapsulation** (Maglev, Katran): the original packet is wrapped in GRE, IPIP or GUE, the backend unwraps it and replies directly, so it is DSR too.

Pick the packet path first, because it decides whether replies pass through your balancer and what backends can see.

### 2. Algorithms

| Algorithm | How it chooses | Good for | Pitfall |
|---|---|---|---|
| **Round robin** (RR) / weighted RR | Rotate through backends (weights for unequal capacity) | Homogeneous, short, stateless requests | Ignores request cost and backend load |
| **Least connections** / weighted | Backend with fewest active connections | Variable-length requests, long-lived connections | Counts connections, not work; needs shared state across LB instances |
| **Least outstanding requests / least request** | Fewest in-flight requests | HTTP/gRPC | Same as above but request-granular |
| **Least response time / EWMA / peak-EWMA** | Lowest recent latency × in-flight | Heterogeneous backends | Needs measurement; can oscillate (herding) |
| **Power of two random choices (P2C)** | Pick two random backends, send to the less loaded | Large pools with imperfect load info; scalable | Needs load info per backend |
| **Source/URL/header hash** | `hash(key) mod N` | Session affinity, cache locality | Remaps most keys when N changes |
| **Consistent hashing (ring, rendezvous/HRW, jump hash)** | Map keys and backends onto a ring/score space; adding/removing one backend moves only ~1/N of keys | Caches, sticky sessions, sharded stores, stateful backends | Load imbalance (virtual nodes help); hot keys |
| **Maglev hashing** | Lookup table built from backend preference permutations; near-uniform load with minimal disruption | L4 LBs behind ECMP (Google Maglev) | Table rebuild cost; small disruption on change |
| **Random** | Uniform random | Simple | Variance |
| **Locality-aware / zone-aware** | Prefer same zone/rack | Cost, latency | Capacity imbalance across zones |
| **Priority/failover groups** | Use group 2 only if group 1 unhealthy | DR, spillover | Cold backups |
| **Load-aware custom (GPU/queue/KV-cache)** | Use backend-reported metrics | LLM inference | Needs telemetry, careful staleness handling |

Every rule gives something up: round robin ignores cost and load, least connections counts connections rather than work (and LB instances must share the count). For LLM inference, connections say little about tokens or GPU time, so use load-aware routing.

**Power of two choices** in one request: the balancer draws two backends at random, reads a load number from each (e.g. queued requests), and sends the request to the less loaded. Random picks mean separate LB instances rarely choose the same two backends, so they do not stampede onto one idle server, and the result is almost as good as checking every backend.

Four principles: (1) choose the metric that represents work (connections, requests, tokens and GPU-seconds differ); (2) several LB instances each running local least-connections *herd* onto the same quiet backend at the same moment, and P2C or any randomised pick breaks this up; (3) hash-based affinity serves cache locality and state but accepts uneven load, so plan for reshuffling with consistent or resilient hashing; (4) slow start ramps the weight of a new or recovered backend, avoiding flooding a cold server while its JIT, caches and GPU warm up.

### 3. Health checks, failure handling and draining

Without a health check the balancer keeps sending traffic to a dead backend that still has its address.

**Active checks** are probes on a schedule: a TCP connect, `GET /healthz` expecting 200, the gRPC health protocol `grpc.health.v1`, or a custom script. Four parameters: interval, timeout, rise (successes to mark up) and fall (failures to mark down). Detection takes about interval × fall. Too aggressive and a loaded backend flaps, too lax and dead nodes keep getting traffic.

**Passive checks** watch real traffic: eject a backend after N consecutive 5xx or connection failures for a period (Envoy outlier detection, HAProxy `observe layer7`, nginx `max_fails`). They catch what probes miss, including brownouts (slow or half-failing backends).

Separate **liveness** (is the process up?) from **readiness** (can it serve now: model loaded, GPU healthy, queue not full). For inference, `ready` should reflect model load state, and an extended check can consult GPU health (DCGM, Xid errors) so a failing GPU is removed.

**Retries** help only with idempotent requests or failures before any bytes were sent. Without limits they amplify an outage: a backend times out, every client retries, the extra load causes more timeouts. Use **retry budgets** (retries only a small share of normal request rate), per-try timeouts, and hedged requests carefully. Set timeouts for connect, request or stream idle, and total. LLM streams need generous read timeouts and heartbeats, and mismatched idle timeouts between client, balancer and server cause unexplained resets (chapter 2.10).

**Circuit breaking** caps concurrent connections, requests and pending queue per backend, and sheds load with a 503 and `Retry-After` instead of queueing without limit.

**Draining** removes a backend during a deploy or scale-in: the balancer stops sending new requests but lets existing ones finish until a deadline, essential for long streams. Without it, stopping backend 2 cuts a long generation mid-way. Coordinate with the orchestrator: in Kubernetes, `terminationGracePeriodSeconds`, a `preStop` hook, and readiness turning false before shutdown all matter. Proxies like nginx and HAProxy keep old workers alive until their connections end (hours for long streams), while dynamic configuration APIs (Envoy xDS, HAProxy runtime API, nginx Plus or resolver variables) change endpoints without a reload. Set the drain deadline from your longest stream.

### 4. ECMP, anycast and scaling out the L4 tier

![ECMP, anycast, TLS and cloud/Kubernetes load balancing](/img/linux-prelims/66d-ecmp-anycast-lb-scale.jpg)

*Figure: Scaling the L4 tier with ECMP and anycast, TLS and L4/L7 interplay, cloud and Kubernetes load balancing.*

A single L4 node serving a VIP is a throughput limit and a single point of failure. The standard fix puts the L4 tier behind ECMP:

1. Each L4 node announces the VIP to the upstream router or leaf over BGP (FRR, BIRD, ExaBGP). The router sees N equal-cost next hops and spreads flows by 5-tuple hash.
2. A node fails or is drained: its BGP session drops (BFD makes this under a second) and the router removes it from the ECMP set, remapping its flows. With plain modulo hashing all flows may be rehashed and existing connections break. With resilient or consistent hashing in the router only the failed node's flows move.
3. Surviving nodes receive flows they hold no state for. L4 balancers use consistent hashing on the 5-tuple (Maglev style), so any node computes the same backend for the same flow without synchronised state (Google Maglev, Meta Katran). Alternatively nodes share or replicate connection state.
4. The L4 node forwards to the backend by DSR, encapsulation or proxying.

This is anycast within a data centre, and the same mechanism serves DNS anycast and global anycast across data centres (BGP picks the nearest healthy site). Caveats: BGP convergence time sets failover speed, a route change can move a flow to a different site and break long-lived TCP, asymmetric routing and `rp_filter` (chapter 2.5) and path MTU and ICMP (chapter 2.7) need attention, the hash must stay stable across the whole tier, and health and announcement must be coupled so the VIP is withdrawn when a node cannot serve. The same ideas apply inside AI fabrics (chapter 2.12): ECMP hashing balances flows, a few elephant flows cause imbalance, RoCE varies UDP source ports per QP, tunnels need inner-header hashing, and adaptive routing reacts to load. Decide your failover budget first.

### 7. TLS, client identity and L4/L7 interplay

Where the balancer opens the TLS envelope decides what it can read:

- **Termination at the LB**: decrypts, can inspect and route at L7 (headers, WAF), then re-encrypts or sends plaintext to backends.
- **Passthrough**: an L4 balancer routes on SNI and keeps encryption end to end (including mTLS) but loses L7 features.
- **Re-encryption**: traffic stays encrypted inside the data centre. Certificate management is in chapter 2.10.

**Preserving the client IP.** At L7 use `X-Forwarded-For` or `Forwarded`, trusting them only from known proxies (anyone can type a header). At L4, PROXY protocol (v1 or v2) puts a short header in front of the backend connection naming the client address and port (and TLS info). The proxy's second connection otherwise carries its own address as source. The backend must be configured to expect the header, or it treats it as garbage. DSR and Kubernetes `externalTrafficPolicy: Local` avoid SNAT. Cloud load balancers differ on source IP preservation.

**HTTP/2 and gRPC pinning.** They put many requests on one connection, so an L4 balancer assigns the whole convoy to one backend. Fixes: an L7 proxy that balances per request or stream (nginx `grpc_pass`, Envoy, HAProxy `proto h2`, ALB for gRPC), client-side `round_robin` across resolved addresses or xDS, or capping connection age with `MAX_CONNECTION_AGE` so clients reconnect and rebalance.

WebSockets and SSE are long-lived: configure idle timeouts and heartbeats and disable response buffering. **HTTP/3/QUIC** runs over UDP, so an L4 balancer must hash on QUIC connection IDs rather than the 5-tuple, so a connection survives a client IP or port change (Wi-Fi to mobile data). Rate limiting and fairness belong at the gateway: per-client token buckets, per-tenant concurrency limits, priority queues, and 429 with `Retry-After`. Decide where TLS ends first, because it sets what the balancer can route on.

### 8. Cloud and Kubernetes load balancing (overview)

Check cloud and Kubernetes defaults before depending on them: a default that suits a website (short pages, idle timeout 60 s) can quietly cut an LLM stream that stays quiet longer. Read the idle timeout first.

**Cloud.** GCP: external and internal Application LBs (L7, global or regional, built on Envoy/GFE), Network LBs (L4 pass-through or proxy), internal TCP/UDP LBs. AWS: ALB (L7), NLB (L4), GLB (L3 gateway for appliances), CLB (legacy). Azure: Application Gateway, Load Balancer, Front Door. Differences that matter: source IP preservation, idle timeouts (often 60 s for HTTP LBs, 350 s for some L4), protocol support (gRPC, WebSockets, HTTP/2 end to end), connection draining, health check semantics, quotas, cross-zone behaviour, cost per GB (chapter 2.32 for GCP).

**Kubernetes** (details in Part 5). A Service (ClusterIP, NodePort, LoadBalancer, Headless) gives a stable virtual IP. kube-proxy implements it with iptables rules (a random probability chain), IPVS (a real L4 scheduler) or an eBPF replacement such as Cilium. EndpointSlices list ready pods and readiness probes control membership. Ingress and Gateway API provide L7 routing and TLS through controllers (nginx, HAProxy, Envoy-based Contour, Emissary and Envoy Gateway, Traefik, cloud controllers). Meshes add per-pod proxies for mTLS, retries and L7 balancing. MetalLB, kube-vip and Cilium provide LoadBalancer VIPs on bare metal via ARP or BGP (ECMP).

In iptables mode, a Service with N pods runs each new connection through a rule chain with probabilities (1/N, then 1/(N-1), and so on): a random per-connection pick with no view of pod load, and a gRPC channel that picked a slow pod stays there for life. So long-lived gRPC needs L7 or client-side balancing.

### 10. Troubleshooting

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

### 12. Common mistakes

- L4 balancing over multiplexed HTTP/2 or gRPC and expecting even load.
- Connection count as the load signal for long, heterogeneous requests, and many LB instances herding with synchronised least-connection choices.
- Health checks that test only TCP or are too aggressive, and skipping slow start and outlier detection.
- Retrying without budgets, retrying non-idempotent requests, and timeouts shorter than the longest legitimate generation.
- Reloading proxies to update endpoints in long-stream workloads, and skipping drain during deploys.
- Trusting `X-Forwarded-For` from the Internet, and losing the client IP behind SNAT.
- Plain modulo hashing behind ECMP or anycast (remaps keys en masse), and announcing a VIP while the node cannot serve.
- Treating the LB as infinitely scalable, with no capacity limits and no overload shedding.

### 13. Interview angles

- "L4 versus L7 load balancing: when and why? What's DSR?"
- "Walk me through scaling a load balancer horizontally behind ECMP/anycast. What breaks on a change?"
- "Consistent hashing: how does it work and why use it? What's Maglev?"
- "Why does round-robin L4 in front of gRPC give uneven load? How do you fix it?"
- "Design load balancing for an LLM inference service with streaming responses."
- "How do health checks, outlier detection and circuit breaking differ?"
- "How do you do a zero-downtime deploy for long-lived streaming connections?"
- "How do you preserve the client IP through a load balancer?"
- "What does kube-proxy do and what are its limits for load balancing?"

### Checkpoint questions (20)

<details>
<summary>1. What five questions must every load-balancer architecture answer, and what is the core difference between an L4 and an L7 load balancer?</summary>

(1) **Where** is the routing decision made? (2) **What** is the unit of work? (3) **How** is the backend chosen (algorithm and state)? (4) **How** does return traffic flow (via the LB or DSR)? (5) **How** are failures detected and drained?

An **L4 load balancer** (`IPVS`, `Maglev`, `Katran`, AWS `NLB`) works on **TCP/UDP connections** (5-tuples) and forwards packets at very high speed without inspecting payloads. An **L7 load balancer** (`Envoy`, `HAProxy mode http`, `nginx`, AWS `ALB`) terminates the client's TCP and TLS connection and parses **individual HTTP/1.1, HTTP/2 or gRPC requests**, enabling per-request balancing, header and path routing, and retries.
</details>

<details>
<summary>2. How does Direct Server Return (`DSR` / IPVS `-g`) work, why must backends set `arp_ignore=1` and `arp_announce=2`, and what is DSR's main advantage?</summary>

The L4 balancer receives the client packet addressed to the `VIP` and forwards it to the chosen backend **without changing the destination IP** (it stays `VIP`), by rewriting only the **destination MAC** on the same L2 VLAN or wrapping it in an **IPIP, GRE or GUE tunnel**. Each backend puts `VIP/32` on its **`lo`** interface and sets `arp_ignore=1` and `arp_announce=2` so it never answers ARP for the `VIP` on the LAN. It accepts the packet locally and replies straight to the client with `src = VIP`, bypassing the balancer on the return path. Responses (model weights, video, token streams) are much larger than requests, so DSR multiplies outbound throughput and preserves the true client IP.
</details>

<details>
<summary>3. How do you preserve the original client IP address when using an L4 Proxy/SNAT load balancer versus an L7 HTTP reverse proxy?</summary>

- **Layer 7**: the proxy inserts **`X-Forwarded-For`** or the RFC 7239 **`Forwarded`** header. Backends should trust it **only** when the TCP connection comes from known proxy IPs.
- **Layer 4**: prepend HAProxy's **`PROXY protocol`** header (v1 text or v2 binary) at the start of the backend TCP connection, or use `DSR`, or Kubernetes `externalTrafficPolicy: Local`, to avoid SNAT altogether.
</details>

<details>
<summary>4. Why does Round-Robin fail for heterogeneous AI requests, why can Least-Connections "herd" across multiple LBs, and how does Power of Two Choices (`P2C`) fix it?</summary>

**Round-Robin** assumes every request costs the same: one prompt generates 20 tokens (`200 ms`), the next 4,000 tokens (`60 s`). **Least-Connections** works on one LB, but when dozens of independent LB instances see Backend 5 just became idle (`0` active), they all send their next burst there at once: **herding**. **P2C** (Envoy `LEAST_REQUEST`) picks **two backends at random** and sends to the less loaded, which exponentially suppresses max-load tail spikes and avoids synchronised herding.
</details>

<details>
<summary>5. How do Ring Consistent Hashing, Rendezvous (`HRW`) Hashing, and `Maglev` Hashing work, and why do they move only `~1 / N` of keys when a backend changes?</summary>

Naive `hash(key) % N` remaps **`90%` of keys** when `N` goes from `10` to `9`, invalidating caches and breaking sessions. **Ring Consistent Hashing** places backends (with virtual nodes) and keys on a `2^32` ring. **Rendezvous (*Highest Random Weight*) Hashing** computes `score = hash(key, backend)` per backend and picks the highest. **Google's `Maglev` Hashing** generates a permutation preference list per backend and fills a fixed-size lookup table of `M = 65537` prime slots with near-perfect uniformity. In all three, adding or removing one of `N` backends disturbs only **`~1 / N`** of keys.
</details>

<details>
<summary>6. How do you scale out an L4 load-balancer tier horizontally using `eBGP`, `ECMP`, and `Maglev` consistent hashing?</summary>

Deploy `K` stateless L4 nodes (`IPVS`/`Katran`/`Maglev`), each advertising the **same `/32` VIP** to the leaf or border routers over **eBGP + BFD**. Routers spread client TCP flows across the `K` nodes with **resilient 5-tuple ECMP**. Every L4 node runs **Maglev consistent hashing** on the 5-tuple over the same backend list, so if a router rehashes an established flow from Node 1 to Node 2, Node 2 still maps it to the **same backend**, with no shared cross-node connection table.
</details>

<details>
<summary>7. Explain the `gRPC` / `HTTP/2` L4 Connection-Pinning problem and state three ways to solve it (*Production Kubernetes* Chapter 6 / *Networking and Kubernetes* Chapter 2).</summary>

`gRPC` runs over **`HTTP/2`**, which multiplexes hundreds of concurrent RPCs as streams inside a **single long-lived TCP connection**. Through an **L4 load balancer** (`kube-proxy` iptables/IPVS, `nginx stream`, AWS NLB) one decision is made at `SYN` time, and then **100% of that channel's RPCs go to a single pod** while siblings sit idle. Fixes: (1) an **L7 HTTP/2-aware proxy** (`Envoy`, `HAProxy proto h2`, `nginx grpc_pass`, a mesh) balancing each RPC; (2) **client-side gRPC load balancing** with `round_robin` over a **Headless Service** (`clusterIP: None`) or **`xDS`**; (3) **`MAX_CONNECTION_AGE`** on the server so clients reconnect and rebalance periodically.
</details>

<details>
<summary>8. Compare Active Health Checks (`liveness` vs. `readiness`), Passive Outlier Detection, and Slow Start.</summary>

- **Active health checks**: periodic probes (`GET /v2/health/ready`, `grpc.health.v1`, TCP connect) controlled by `interval`, `timeout`, `fall` and `rise`. **Liveness** asks whether the process is stuck and needs a restart. **Readiness** asks whether the replica has loaded model weights into VRAM and has healthy GPUs.
- **Passive outlier detection**: watches real traffic (`consecutive_5xx: 5` in Envoy) and ejects a backend returning fast 500s or timeouts even if `/healthz` still returns 200.
- **Slow start (`slowstart 30s`)**: ramps weight linearly from 0% to 100% when a backend joins, protecting cold caches, JIT and CUDA contexts.
</details>

<details>
<summary>9. Why are unbudgeted retries dangerous during a partial outage, and how do Retry Budgets and Circuit Breakers prevent cascading failure?</summary>

If 50% of requests time out and every client retries `3` times immediately, load quadruples (`4x`): a **retry storm** that can knock over the healthy replicas. Prevent it by (1) retrying only **idempotent requests** or connection failures before any bytes are sent, (2) a cluster-wide **Retry Budget** (e.g. at most `10%–20%` of active requests as retries), and (3) **Circuit Breakers** (`max_connections`, `max_pending_requests`, `max_requests`) that fail fast with `503` instead of queueing forever.
</details>

<details>
<summary>10. Why does `nginx -s reload` cause problems for long-lived LLM token streams (`SSE` / `gRPC`), and how do Envoy (`xDS`) and HAProxy solve it?</summary>

A reload starts a fresh set of workers and tells old ones to shut down once their connections close. With long-lived HTTP/2, gRPC or WebSocket/SSE streams, old workers can linger for hours and exhaust RAM, or when `worker_shutdown_timeout` expires they abruptly cut active token streams. **Envoy** updates endpoints in memory through its **`xDS` (`EDS`) API** and **HAProxy** through its runtime Unix socket or DNS SRV, with no new processes or dropped connections.
</details>

<details>
<summary>11. Compare the three `kube-proxy` modes in Kubernetes (`iptables`, `IPVS`, and Cilium `eBPF`, *Production Kubernetes* Chapter 6).</summary>

- **`iptables`** (legacy default): sequential chains (`KUBE-SERVICES`, `KUBE-SVC-*`, `KUBE-SEP-*`) with `--mode random --probability` picking a pod on `SYN`. Rule evaluation is **`O(N)`** in Services, slowing above a few thousand, and offers only random L4 selection.
- **`IPVS`**: in-kernel hash tables, **`O(1)`** lookup at 10,000+ Services, with real L4 schedulers (`rr`, `lc`, `wlc`, `sh`, `mh` Maglev).
- **Cilium `eBPF`**: intercepts `connect()` and `sendmsg()` at the **socket layer** (`sockmap` / cgroup eBPF) and rewrites the `ClusterIP` to the pod IP once at connection setup, skipping per-packet `iptables` and DNAT.
</details>

<details>
<summary>12. What does `externalTrafficPolicy: Local` vs. `Cluster` do on a Kubernetes `NodePort` or `LoadBalancer` Service (*Production Kubernetes* Chapter 6)?</summary>

- **`Cluster`** (default): a node receiving external traffic DNATs it to any ready pod in the cluster (possibly an extra node-to-node hop) and SNATs the source to the node's IP, so the original client IP is lost.
- **`Local`**: each node sends traffic only to pods on that node, removing the extra hop and preserving the client source IP without SNAT. A node with zero local ready pods fails the cloud LB's health-check probe.
</details>

<details>
<summary>13. Why is active TCP connection count (`leastconn`) a poor load metric for LLM inference backends, and what metrics should an inference router use instead?</summary>

A `32,000`-token prompt or `4,000`-token reasoning chain consumes **`100x` more GPU compute and HBM KV-cache** than a `50`-token prompt, yet both count as "`1` active connection". An LLM-aware router (`Gateway API Inference Extension`, `vLLM`/`SGLang`/`Triton` routers) uses engine telemetry: **(1) running and waiting sequences in the batch scheduler queue**, **(2) GPU KV-cache block occupancy %**, **(3) estimated prompt and decode token load**.
</details>

<details>
<summary>14. What is Prefix-Cache-Aware Routing in LLM serving, and why must it be paired with Bounded Load?</summary>

Engines such as `vLLM` (Automatic Prefix Caching), `SGLang` (RadixAttention) and `TensorRT-LLM` cache the **KV-cache blocks** of shared prompt prefixes (system prompts, few-shot examples, long RAG documents, chat history) in GPU HBM or host DRAM. Routing requests with a shared prefix to the **same replica** avoids recomputing prefill and cuts `TTFT`, but pure affinity overloads a GPU when a popular prefix hashes to it. **Bounded-Load Consistent Hashing** routes to the affinity replica only while its queue and KV load stay below a threshold (`<= 1.25x` average) and spills excess to the next candidate.
</details>

<details>
<summary>15. How does Disaggregated Prefill/Decode Serving change the inference load-balancing architecture?</summary>

Prefill is compute-bound (high parallel FLOPs) and determines `TTFT`. Decode is memory-bandwidth-bound and determines inter-token latency (`TPOT`). Mixing long prefills and decodes on one GPU stalls running decode streams. A **disaggregated router** sends prompts first to a **Prefill pool** optimised for compute, then coordinates moving the KV-cache blocks over **RDMA (`NVLink`/`RoCEv2`/`InfiniBand` via `Mooncake`/`NIXL`)** to a **Decode pool** replica chosen by available KV-cache memory, which streams the tokens out.
</details>

<details>
<summary>16. What specific proxy configuration settings are required in `nginx`, `HAProxy`, and `Envoy` for Server-Sent Events (`SSE`) token streaming?</summary>

(1) **Disable response buffering**: `proxy_buffering off; proxy_cache off;` in nginx (plus a small `grpc_buffer_size 4k`), so each token flushes as soon as it leaves the model. (2) **Raise read and stream-idle timeouts** above the longest thinking pause: `proxy_read_timeout 600s;` in nginx, `timeout server 300s` and `timeout tunnel 1h` in HAProxy, `stream_idle_timeout: 600s` in Envoy. (3) **Keep upstream connections alive**: `proxy_http_version 1.1; proxy_set_header Connection "";`, or use `HTTP/2`.
</details>

<details>
<summary>17. Walk through the exact sequence of a zero-downtime rolling deployment for an LLM inference pod with 5-minute streaming responses.</summary>

(1) Kubernetes sends `SIGTERM` to the terminating pod and removes it from `EndpointSlices`. A `preStop` hook can flip `/health/ready` to `503` and sleep `5–10 s` so the L7 Ingress or Envoy propagates the removal before the app stops accepting connections. (2) The L7 proxy stops sending **new** requests but keeps in-flight streams open. (3) Set `terminationGracePeriodSeconds` and the LB's deregistration/drain timeout to **`>= 360` seconds**, longer than the 5-minute maximum generation. (4) Once in-flight streams reach `[DONE]`, the server exits cleanly before `SIGKILL`.
</details>

<details>
<summary>18. What is Envoy's "Panic Threshold" (default `50%`), and why does it exist?</summary>

Normally Envoy routes only to endpoints the active health checks mark **healthy**. If a network blip, bad health-check dependency or partial overload pushes the healthy share **below the Panic Threshold (default `50%`)**, sending 100% of traffic to the remaining `< 50%` would crush them in a cascading failure. Below the threshold Envoy enters **panic mode** and spreads traffic across **all** endpoints, healthy and unhealthy alike, so the cluster can survive the brownout.
</details>

<details>
<summary>19. Why does `HTTP/3` (`QUIC` over UDP) require special support at the L4 load-balancer tier?</summary>

`QUIC` (`RFC 9000`) supports **connection migration**: when a client switches from Wi-Fi to 5G or rebinds its NAT port, its **source IP and UDP source port change** while its **QUIC Connection ID (`CID`)** stays the same. A naive L4 balancer hashing only on the UDP 5-tuple sends the migrated packet to a **different** backend, breaking the connection. QUIC-aware L4 balancers (`Envoy`, `Cloudflare`, `Katran` with CID routing) route by the server-generated **Connection ID**.
</details>

<details>
<summary>20. Give the end-to-end reference architecture for a production multi-tenant LLM inference ingress and load-balancing stack.</summary>

`Client` -> **Anycast / DNS GSLB** -> **L3 ECMP (`eBGP + BFD`, resilient hashing)** -> **Stateless L4 tier (`Maglev` / `Katran` / Cloud NLB)** -> **L7 Gateway tier (`Envoy` / `Gateway API`: terminate TLS 1.3, authenticate JWT/API keys, per-tenant token-bucket rate limits, SSE buffering disabled)** -> **LLM-aware endpoint picker (`P2C` over queue depth + KV-cache occupancy + bounded-load prefix-hash affinity)** -> **Inference pods (`vLLM` / `SGLang` / `Triton` / `NIM` with `/v2/health/ready`, a DCGM GPU health gate and a 600s graceful drain)**.
</details>
