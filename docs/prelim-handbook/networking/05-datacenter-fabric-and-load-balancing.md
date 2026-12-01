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

"Fabric" is overused in marketing, so it helps to pin down the useful definition. When a vendor calls a product a fabric, ask three questions, because a real fabric has three parts.

1. Topological regularity. The topology is built from many identical, interchangeable sub-topologies, such as pods or leaf-spine blocks that all look the same. That sameness lets you replicate hardware, software and configuration. If you know how to build one block, you know how to build the hundredth.

2. Scale-out growth. Bandwidth and port count grow by adding more of the same equipment, such as another pod or another spine. You do not replace devices with bigger ones. A hierarchical network scales up, using bigger aggregation or core boxes and links, while a fabric scales out, within the port-count limit of each device. Think of adding checkout lanes to a supermarket versus replacing the one lane with a faster conveyor belt.

3. Specific performance goals. Failures are measured and handled at the pod, rack or link level, because applications can tolerate being moved. Workload mobility has to converge very quickly. The metric to watch is oversubscription, which compares edge bandwidth with fabric bandwidth. The goal is low jitter and low queueing delay as well as low latency, and you usually reach it by avoiding contention, not by elaborate QoS.

An overlay alone does not make a fabric. Neither does a high-bandwidth network, a network full of ECMP, or any network treated as one single thing. The disaggregation trend explains why fabrics became important. Storage, memory and compute became network-attached or distributed, so east-west traffic now dwarfs north-south traffic.

#### East-west, disaggregation and the jitter problem

In converged servers, all component traffic runs on an internal bus, so the network sees mostly north-south traffic, which is traffic entering and leaving the building. Disaggregated storage, virtualised services, microservices and distributed training change that, because processors now fetch data across the network. Hyperscale operators see roughly ten bits of east-west traffic for every bit of north-south traffic. East-west traffic is the conversation between machines inside the data centre.

As a result, application performance depends on network delay and jitter. Jitter is the variation in delay from one packet to the next, and it hurts because an application that waits for many replies is as slow as the slowest. Congestion that adds a fraction of a second to a transfer slows the whole application, and one slow service can cascade into others. AI training is an extreme case, because synchronous collectives make every step wait for the slowest transfer.

A few terms come up here. Converged means all resources sit in one server. Disaggregated means storage, memory and network resources are reachable as virtual resources across the network, and standard virtual interfaces make brands interchangeable, so the hardware can be white-box. Hyperconverged means resources stay with the compute node but are virtualised and shared across nodes. Composable means resources are assembled on demand. Disaggregation reached networking too. White-box switches run open NOS such as SONiC or Cumulus on merchant silicon, which separates hardware, NOS and applications. It also enables the network-as-software operating models discussed in chapters 2.28 and 2.29.

For any AI design, treat the network as part of the computer, and size it with jitter in mind.

### 3. Leaf-spine (folded Clos)

Picture a team that has been given a room and a budget and told to fit as many servers into it as the switches allow. The first thing they must decide is not which brand to buy. It is the shape of the wiring, because the shape sets how many servers the room can ever hold. The leaf-spine idea answers that question with two rules that are easy to remember: every leaf reaches every spine, and no spine talks to another spine. Those two rules make the sums in the next pages come out cleanly, and the walkthrough below shows each sum in turn.

Picture a data center that needs more ports than any single switch can offer. The biggest switch you can buy has, say, a few dozen ports, and you need thousands. A Clos network solves that by building one large non-blocking switch out of stages of smaller switches. Charles Clos described the idea in 1953, for telephone switching. A data center leaf-spine is a folded Clos. "Folded" means that instead of drawing the input stage on the left and the output stage on the right, you fold the picture so that the same leaf switches serve as both.

Leaves, also called ToR switches, are where servers and other devices attach, and all external connectivity enters through the leaves. Spines connect the leaves to each other. Two standard rules keep the design simple. Spines never connect to other spines, and no devices attach to spines. Cross-links would add complexity, so the design avoids them.

In a 3-stage fabric, every leaf connects to every spine. Any two leaves are therefore exactly two hops apart, through any one of the S spines, which gives you S equal-cost paths. The control plane stays simple, because equal paths and loop-free connectivity come built in. The complexity in real fabrics comes from cross-links, overlays and traffic engineering.

The number of stages decides how far the fabric can grow. Counted unfolded, a leaf-spine is a 3-stage Clos: leaf, spine, leaf. Add a super-spine tier and you get a 5-stage fabric: leaf, spine, super-spine, spine, leaf. A 7-stage fabric adds another tier. More stages give you more ports, but also more hops and more latency.

#### Sizing a 3-stage fabric

Let us count it out loud, one line at a time, the way you would on a whiteboard in a design review. Start with the switch and ask how many ports it has in total. Half of them face servers, so the other half must face the spines. That fixes the number of spines, because each leaf needs one uplink to each spine. Next, ask how many leaves one spine can serve, since each spine port faces one leaf. That fixes the number of leaves. Multiply the leaves by the servers per leaf and you have the answer to the room question. Each line depends on the one before it, so when someone changes the switch model, you can rerun the whole sum in a minute.

Start with switches that have R ports, all at the same speed. Suppose you are asked how many servers you can attach, and you want to be able to work it out on paper. In a non-oversubscribed (1:1) leaf, half the ports face servers and half face spines. The arithmetic follows from that split.

- The number of spines is R/2, with one uplink from each leaf to each spine.
- Each spine has R ports, one to each leaf, so the maximum number of leaves is R.
- The maximum number of servers, or endpoints, is R leaves × R/2 = **R²/2**.

Take 64-port, 400G switches as a worked example. Each leaf uses 32 downlinks and 32 uplinks, so the fabric has 32 spines and up to 64 leaves. That gives up to 2,048 endpoint ports. In AI terms, each GPU NIC is one endpoint, so 2,048 endpoints means 256 servers with eight GPUs each. The leaves carry 2,048 spine-facing links. The fabric needs 64 leaves plus 32 spines, which is 96 switches. The cabling comes to 2,048 server cables and 2,048 leaf-spine links.

Oversubscription changes that split. A leaf with d downlinks and u uplinks runs at a ratio of d:u. For example, 48 downlinks and 16 uplinks give 3:1. That means that if every server on the leaf transmitted at full speed together, they would need three times what the uplinks can carry. Hyperscale general compute often runs at 3:1, because web servers rarely all transmit at once. AI back-end networks target 1:1 at the leaf-spine tier, meaning no oversubscription, because collectives saturate every NIC at the same time.

#### Oversubscription and contention

Oversubscription is the ratio of the bandwidth offered to endpoints over the bandwidth into the fabric. Put another way, it is the worst-case contention when every endpoint sends at line rate across the tier. Take a ToR with 320 Gb/s of server ports and 180 Gb/s of uplinks. The ratio is 1.78:1, or about 2:1 oversubscribed. A road with more lanes feeding the junction than leaving it behaves the same way: it is fine when traffic is light and jams the moment everyone drives at once.

Non-blocking and non-contending are different properties, and people mix them up. A non-blocking fabric has enough internal capacity that no connection pattern is blocked by the internals of the fabric. Packet-switched networks cannot be truly non-blocking, though. Several sources can send to one destination, and the link of that destination becomes the bottleneck, even when the fabric itself is rich. A non-contending fabric is a stronger scheduling property. It avoids any two flows competing for a link at the same time, much as circuit-switched networks do when scheduling on the inbound side prevents conflicts.

Packet-switched fabrics handle incast in one of two ways. Incast is the many-to-one burst, where many senders answer one receiver in the same instant. One way is scheduling, through source-side admission or credit-based or request-grant flow control. The other is adequate buffers, congestion signalling with ECN, DCQCN or PFC, and load balancing. Collectives create deterministic, synchronous, many-to-one patterns, so AI fabrics combine a 1:1 topology with congestion control and load balancing. They also rely on all-reduce algorithms, such as ring and tree, which are designed to use bandwidth-optimal patterns.

#### Capacity under failure

Picture the morning after a spine fails in the night. The dashboards show that jobs are still running, but one uplink from every leaf has gone quiet, and the training step times are a little longer than yesterday. Nobody is hurt, yet the fabric is no longer the design it was on paper. The arithmetic in this section is what you would have needed to predict that morning. It tells you how much bandwidth remains, which failure to plan for, and which parts of the design have no slack at all.

Always size the fabric for the failure case, because a 1:1 design has no slack. With S spines and one spine down, each leaf keeps (S-1)/S of its uplink capacity. For 32 spines that is 96.9%. For 4 spines it is 75%. A 1:1 design stays oversubscribed until the failure is repaired. Spare capacity, such as N+1 spines or rails, belongs in the design, and so do fast detection with BFD, rerouting, and job-level resilience such as checkpointing and elastic training. The question to answer is concrete: what fraction of leaf-to-leaf bandwidth survives losing a spine, a leaf, a link, a whole rail group or a power domain?

Before you commit to a 1:1 leaf tier, work out what survives losing one spine, one leaf and one rail group.

### 10. Resilience and redundancy

Picture a training run that has been going for two days when a cable in one rack starts to fail. The link does not go down cleanly. It drops packets in bursts, comes back for a few seconds, and drops again. The job slows, the retransmissions climb, and the monitoring graph looks noisy rather than broken. This section explains why a partial failure is harder to handle than a clean one, why redundancy alone does not solve it, and what the team must measure to tell the difference.

Picture a link that fails in the middle of a training run. The link is down, but a clean outage is only the simplest outcome. Applications feel a failure in several other ways, and it helps to know them by name.

#### What failures look like to applications

A link failure can cause complete flow failure, if filters or policy block the alternate path. It can cause a step change in delay, from more hops, queues and serialisation. A burst of jitter is possible, and packets in flight at the failure moment are dropped. Duplicate packets can appear when microloops combine with short retransmit timers. A microloop is a brief routing loop that lasts while routers update at slightly different moments. Reordering happens when a microloop resolves while a later packet passes an earlier one. Packet networks cannot eliminate these fully, and technologies that try often add complexity that hurts more than it helps. The tools you have are fast reroute, exponential backoff, graceful restart, ECMP, and application tolerance, meaning retries, idempotency and checkpointing.

#### Measures

Walk through one availability calculation as if it were your own. Suppose a component fails about once in a long stretch of time, and each failure takes a short time to repair. The average time between failures and the average repair time together give the share of time the component is up. The more often it fails and the longer it takes to fix, the lower that share. The nines in this section are simply a short way of naming that share. Work the figure out yourself once, and the nines will stop feeling like jargon.

To compare designs you need a few measures. MTBF, the mean time between failures, equals total time divided by the number of failures. MTTR, the mean time to repair, equals total outage time divided by the number of outages. Availability equals MTBF divided by MTBF plus MTTR, which is uptime divided by uptime plus downtime.

Availability is usually stated in nines. Three nines, 99.9%, allows about 8.8 hours of downtime per year. Four nines, 99.99%, allows about 52.6 minutes, which is close to an hour. Five nines, 99.999%, allows about 5.3 minutes. Define what counts as down before you quote a number. It might be the whole network, a service, a tenant, a rail, or a percentage of capacity. For AI, a degraded fabric such as 7/8 rails may be available for a job but still fail the SLO.

Two informal measures help too. MTBM, the mean time between mistakes, depends on configuration complexity and change processes. The 2 a.m. rule says not to build what you cannot fix at 2 a.m. MTTI, the mean time to innocence, measures how long it takes to prove the network is not at fault, and that requires before-and-after telemetry.

### 13. Common mistakes

Picture a design review that goes well until someone asks what happens when the single leaf in a rack fails. The room goes quiet, because the design was drawn as if no part ever broke. The mistakes below are the ones that produce that silence. Each one looks reasonable on a diagram and turns into an outage on the day something fails, so read them as a checklist to run against your own drawing before the review.

Check your design against each of the mistakes below before you show it to anyone, and note which ones your draft already avoids.

Do not choose a topology from a diagram alone. Compute ports, switches, optics, power and failure-case capacity first. A drawing never runs out of ports, and a real switch does. Do not call a hierarchical network a fabric, and do not scale up when scale-out was available.

Do not set oversubscription by habit. Using 3:1 for collectives that need 1:1 is a common error, and so is ignoring oversubscription at the top tier. Also avoid connecting devices to spines, or cross-linking spines, without understanding the control-plane consequences.

Watch for shared risk behind redundant links. A power feed, a cable tray, a line card or a firmware bug from an optic vendor can take down links that look independent.

Rail cabling errors are easy to make. Two rails can land on one leaf, or rails can be swapped between servers. Check the cabling with LLDP, `ibnetdiscover` and NCCL tests.

Measure inter-rail traffic before you dismiss it. PXN and all-to-all traffic in MoE can make it matter. Also check MTU, optics reach and breakout rules, and order the right cable types.

Design for the failure case, not the average, and write a maintenance and drain plan before the build starts.

Put the failure-case check and the drain plan into the review before anyone approves the cabling.

### 14. Interview angles

Interviewers use these questions to test whether you can defend a design, not just draw one. Practise answering each one in plain words, with the numbers. Say the answer out loud, because an interview answer has to sound clear when spoken.

- "Why leaf-spine? How many servers can you attach with R-port switches at 1:1?"
- "What is oversubscription? What would you choose for an AI back-end and why?"
- "Rail-optimised versus rail-unified: pros, cons, failure impact."
- "How do you scale to 32K GPUs? What are the trade-offs of 5-stage, multi-plane, dragonfly?"
- "What is a scheduled fabric / VOQ and why does it help incast?"
- "Define availability; compute downtime for four nines. What hides single points of failure?"
- "What is an SRLG? Give examples in a data centre."
- "What distinguishes a fabric from a hierarchical network?"
- "Where would you place leaves: ToR, MoR or EoR, and why?"

Pick the three questions you find hardest, and write a two-minute answer for each, with the arithmetic.

### Checkpoint questions (20)

<details>
<summary>1. What three characteristics define a network \"fabric\", and how does scale-out differ from scale-up (Computer Networking Problems and Solutions, chapter 25)?</summary>

A fabric has three defining traits. First, its topology is regular, built from many identical, interchangeable sub-topologies. Second, it grows by scale-out: you add more switches or pods of the same kind, instead of replacing core switches with bigger chassis, which is scale-up. Third, it has specific east-west performance goals, including bounded oversubscription, fast convergence, and low queueing delay and jitter.
</details>

<details>
<summary>2. State the two fundamental rules of a standard 3-stage folded Clos (leaf-spine) topology.</summary>

The first rule is that every leaf connects to every spine. That makes every leaf-to-leaf path exactly 2 switch hops, leaf to spine to leaf, across S equal-cost paths. The second rule is that spines connect only to leaves. No spine-to-spine cross-links exist, and no servers attach directly to spines.
</details>

<details>
<summary>3. For a 3-stage folded Clos built from R-port switches at 1:1 (non-oversubscribed), derive the maximum number of spines, leaves, and endpoints (R^2 / 2), and evaluate for R = 64.</summary>

At 1:1, each R-port leaf uses R / 2 ports down to endpoints and R / 2 ports up to spines, with one uplink per spine. So there are S = R / 2 spines. Each R-port spine has R ports, so it connects to at most L = R leaves. Total endpoints equal L times R / 2, which is R^2 / 2. For R = 64, that gives 32 spines, 64 leaves (96 switches in total), and 64^2 / 2 = 2,048 endpoint ports. Those ports serve 256 eight-GPU servers, with 2,048 server cables and 2,048 leaf-spine cables.
</details>

<details>
<summary>4. What is the maximum number of 1:1 endpoints in a 5-stage Clos of R-port switches (R^3 / 4), and what is the hop count across a 5-stage Clos?</summary>

A 5-stage Clos runs leaf, spine, super-spine, spine, leaf. That is 4 switch hops end to end. Each pod spine uses R / 2 ports down to pod leaves and R / 2 ports up to super-spines. That supports up to R^3 / 4 endpoints at 1:1. For R = 64, the figure is 65,536 endpoints.
</details>

<details>
<summary>5. Define Oversubscription Ratio, why AI training back-end fabrics use 1:1 at the leaf tier, and what fraction of capacity survives losing 1 of S spines.</summary>

The oversubscription ratio is aggregate downlink bandwidth to servers divided by aggregate uplink bandwidth to spines. For example, 48 downlinks and 16 uplinks give 3:1. General cloud compute can run at 2:1 or 3:1, because VMs rarely burst at the same time. Distributed AI training collectives, such as `AllReduce` and `AllToAll`, drive every GPU NIC at 100% line rate together, so they need 1:1 leaf-to-spine bandwidth. When 1 of S spines fails, the surviving capacity is (S - 1) / S. With 32 spines, that is 31/32, or 96.9%, which is a 3.1% loss.
</details>

<details>
<summary>6. What is the difference between a Non-Blocking fabric and a Non-Contending fabric (Computer Networking Problems and Solutions, chapter 25)?</summary>

A non-blocking fabric, such as a 1:1 Clos, has enough internal bisection bandwidth that any permutation of one-to-one sender and receiver pairs can run at full line rate, if they route over disjoint links. A packet-switched Clos is still contending, though. Two flows can hash onto the same spine uplink, which is an ECMP collision. Several senders can also transmit to one receiver at once, which is incast. A non-contending fabric, such as a credit-scheduled cell fabric with fabric-wide VOQs, arbitrates grants before transmission. So two flows never contend for the same link at the same time.
</details>

<details>
<summary>7. Explain a Rail-Optimized Design (ROD) for 8-GPU servers, including intra-rail vs. inter-rail traffic and NCCL PXN (AI Data Center Network Design and Technologies, chapter 3).</summary>

In a rail-optimised fabric, NIC i, numbered 0..7 and paired with GPU i, on every server connects to leaf i of an 8-leaf rail group, called a stripe. All the GPU i's across the 32 servers in the stripe sit on the same leaf, one hop apart. That is intra-rail traffic. Traffic between different GPU indices, such as GPU 0 to GPU 3, is inter-rail. It would normally take 2 hops, leaf to spine to leaf. NCCL PXN avoids those spine hops. It forwards the data inside the source server over NVLink or NVSwitch to the local GPU on the destination's rail. From there, it leaves on that rail's leaf in one hop.
</details>

<details>
<summary>8. Compare Rail-Optimized (ROD), Rail-Only, and Rail-Unified (RUD) topologies.</summary>

- Rail-optimised (ROD): one NIC per GPU goes to its matching rail leaf, Leaf 0..7, and spines connect the rails and pods. Intra-rail latency is one hop. A single leaf failure loses only 1/8 of the bandwidth.
- Rail-only: eight independent rail networks have no spines connecting different rails. All inter-rail traffic is routed inside the servers over NVLink and NVSwitch. That removes the inter-rail spine cost and isolates faults per rail.
- Rail-unified (RUD): all eight NICs of a server connect to the same local ToR leaf. This allows short in-rack copper DAC cabling. A single ToR leaf failure, however, takes down the whole server, which is 8/8 GPUs.
</details>

<details>
<summary>9. Compare ToR (Top-of-Rack), MoR (Middle-of-Row), and EoR (End-of-Row) switch placements for GPU clusters (AI Data Center Network Design and Technologies, chapter 3).</summary>

- ToR (Top-of-Rack): leaf switches sit inside each server rack. Server cables are the shortest, using copper DAC or AEC. This suits rail-unified designs. It does use rack space and power inside dense GPU racks, which run at 20 to 40+ kW.
- MoR (Middle-of-Row): leaves for all 8 rails sit in network racks in the middle of the row, spanning about 6 racks each way. Switch heat and power stay out of the GPU racks. Each server cables its 8 NICs to the 8 rail leaves.
- EoR (End-of-Row): leaves sit in dedicated racks at the end of the row. The cables are the longest, spanning about 10 racks, so they need AOC or optical transceivers.
</details>

<details>
<summary>10. How does a Scheduled (Cell-Based) Fabric with Fabric-Wide VOQs work (AI Data Center Network Design and Technologies, chapter 3)?</summary>

In a scheduled cell fabric, such as Broadcom Jericho3-AI with Ramon3, or Cisco Silicon One, the ingress leaf slices arriving packets into fixed-size cells of 64 to 256 bytes. It holds them in virtual output queues, one per destination egress port across the whole fabric. The egress leaf's credit scheduler grants bandwidth. Then the cells spray evenly across every spine link in parallel. The egress leaf reassembles the packet in order. The result is about 100% link utilisation, with no ECMP elephant-flow collisions and no incast buffer drops.
</details>

<details>
<summary>11. Compare a Dragonfly (and Sparse Dragonfly) topology with a 5-stage Clos (AI Data Center Network Design and Technologies, chapter 3).</summary>

A 5-stage Clos needs 4 switch hops, plus a full layer of super-spine switches and their optics. A dragonfly groups local switches. They are fully meshed in a canonical dragonfly, or form a 2-tier leaf-spine Clos in a sparse dragonfly. Each group links directly to every other group through global links. The diameter stays at about 3 hops, with fewer switches and optical transceivers. The cost is adaptive or non-minimal Valiant routing, which you need when direct inter-group links saturate.
</details>

<details>
<summary>12. What is the diameter formula for a k-dimensional Torus, and why is a Torus well-suited to nearest-neighbor workloads but poor for random all-to-all?</summary>

In a k-dimensional torus with side lengths n_1 through n_k and wraparound links, the diameter is the sum of floor(n_i / 2) over the dimensions. For example, a 4 × 4 × 4 3D torus has diameter 2 + 2 + 2 = 6 hops. Each node needs only 2k ports, and no spine switches are required. Neighbour-to-neighbour hops, used in stencil and pipeline or tensor rings, are one hop away. Random all-to-all traffic, however, crosses many intermediate nodes and has lower bisection bandwidth than a Clos.
</details>

<details>
<summary>13. How does a Multi-Planar GPU fabric work (AI Data Center Network Design and Technologies, chapter 3)?</summary>

Instead of one giant 5-stage Clos with a single shared failure domain, a multi-planar design splits each GPU's high-speed NIC, 400G or 800G, through breakout cables. That feeds 2 or 4 completely independent 2-tier fabrics, called planes. Each plane has its own leaf switches, spine switches and control plane. The NIC sprays packets of a single flow across all planes in parallel. The receiving NIC reorders them. The hop count stays at 2 tiers, and the fabric survives the complete loss of one plane.
</details>

<details>
<summary>14. How do an AI Inference data center and the three server fabrics (Front-End, Storage, Back-End) differ in topology (AI Data Center Network Design and Technologies, chapter 3)?</summary>

Every training server connects to three networks. The first is the back-end compute fabric, which runs at 1:1 as a rail-optimised or multi-plane RoCEv2 or InfiniBand fabric for GPU-to-GPU collectives. The second is the storage fabric, sized for parallel dataset reads and synchronous checkpoint bursts. The third is the front-end and management fabric, which handles north-south client ingress, SSH and Kubernetes control. Dedicated inference data centers, where a model fits inside one server or NVLink domain, carry mostly north-south client and API traffic. They use a conventional 3- or 5-stage Clos with L4 and L7 load balancers, not rail-aligned fabrics.
</details>

<details>
<summary>15. Explain how Exponential Backoff and Link-State Flooding Reduction (RFC 8099) protect a dense fabric control plane (Computer Networking Problems and Solutions, chapter 20).</summary>

- Exponential backoff, configured with `timers throttle spf 50 100 5000`, runs the first SPF and update at once, after 50 ms, for fast convergence after a single failure. If a link keeps flapping, the wait doubles: 100 ms, 200 ms, 400 ms, up to 5,000 ms. That slows the rate of state change before the CPU overloads.
- Link-state flooding reduction, through RFC 8099 or `distoptflood`, matters in dense Clos fabrics. Take 64 leaves that each connect to 32 spines. Naive flooding sends 64 × 32 = 2,048 copies of every LSA. Electing a minimal flooding tree over the mesh removes more than 95% of the duplicate LSA transmissions.
</details>

<details>
<summary>16. List the five ways a single physical link failure manifests to an application (Computer Networking Problems and Solutions, chapter 23).</summary>

Beyond a hard outage, a link failure can cause five effects. First, complete flow failure, if an ACL or NAT blocks the backup path. Second, a step increase in baseline delay, from a longer backup path or higher serialisation delay. Third, a burst of jitter from queueing during the reroute. Fourth, packet loss for packets in flight on the failed link, before BFD or carrier detection. Fifth, out-of-order and duplicate packets from micro-loops during FIB convergence.
</details>

<details>
<summary>17. State the formulas for MTBF, MTTR, and Availability, and state the allowed annual downtime for Three, Four, and Five Nines.</summary>

MTBF, the mean time between failures, equals total operating time divided by the number of failures. MTTR, the mean time to repair, equals total downtime divided by the number of failures. Availability equals MTBF divided by MTBF plus MTTR. A year has 365 days, or 525,600 minutes. Three nines, at 99.9%, allows 8.76 hours a year, or 525.6 minutes. Four nines, at 99.99%, allows 52.6 minutes a year, about one hour. Five nines, at 99.999%, allows 5.26 minutes a year.
</details>

<details>
<summary>18. What are MTBM (and the \"2 a.m. rule\") and MTTI (Computer Networking Problems and Solutions, chapter 23)?</summary>

MTBM, the mean time between mistakes, measures how often human or automation errors cause an outage. It is directly proportional to design complexity. The 2 a.m. rule says never to deploy a clever network design that the on-call engineer cannot understand and troubleshoot at 2 a.m.

MTTI, the mean time to innocence, measures how quickly the network team can prove, with objective telemetry such as BFD, queue counters and synthetic probes, whether a slow training job is caused by the network or by the application or storage.
</details>

<details>
<summary>19. Why do data-center operators prefer \"Drain -> Upgrade -> Undrain\" over ISSU (In-Service Software Upgrade)?</summary>

ISSU tries to upgrade a switch's NOS while the data plane keeps forwarding, using stateful control-plane handoffs through graceful restart. In practice, those complex handoffs often hit software bugs that drop the switch anyway. A Clos fabric has N-way ECMP redundancy. So operators drain the switch first, using `bgp graceful-shutdown`, IS-IS `overload`, or OSPF `max-metric`. They verify that no traffic remains on its ports, perform a clean reboot upgrade, and undrain. That is far simpler and safer.
</details>

<details>
<summary>20. Reproduce the switch and cable counts for the Section 11 4,096-GPU (512 servers x 8 GPUs) 5-stage Clos fabric using 64 x 400G switches.</summary>

- Leaves: 32 downlinks and 32 uplinks per leaf give 4,096 GPUs / 32 = 128 leaf switches, grouped into 4 pods of 1,024 GPUs with 32 leaves each.
- Spines: 32 spines per pod times 4 pods gives 128 spine switches, with 32 ports down to pod leaves and 32 ports up toward super-spines. That is 4,096 spine uplinks.
- Super-spines: at 2:1 inter-pod oversubscription, 2,048 links go upward. 2,048 / 64 gives 32 super-spine switches, versus 64 at 1:1.
- Total: 128 + 128 + 32 gives 288 switches. There are 4,096 server cables, 4,096 leaf-spine cables and 2,048 spine-to-super-spine cables. Losing 1 spine in a pod costs 1/32 = 3.1% of capacity, which is within the 5% target.
</details>

## 2.17 Overlays: tunnels, VXLAN, EVPN, segment routing and SD-WAN

### 1. What is a virtual network?

![Overlays, tunnels and VXLAN](/img/linux-prelims/66b-overlays-vxlan.jpg)

*Figure: Virtual networks, tunnels, and VXLAN with VNI, VTEP and MTU overhead.*

Suppose two groups of users share one physical network, and each group must stay separate from the other. Finance must not see engineering, and engineering must not see finance. You could buy more cables and more switches, or you could create separate logical paths on the same hardware. Network virtualization does the second. It builds logical topologies on top of a physical topology.

A single logical link across a bigger network is a **tunnel**. A group of virtual links that together look like a complete network is an **overlay**. The physical network, or lower-layer network, that carries the tunnels is the **underlay**. A simple way to hold these three words in your head is a road map and a bus route map laid on top of it. The roads are the underlay, the bus routes are the overlay, and each bus line is a tunnel. Passengers think in bus stops and never need to know which streets the bus took.

Why accept the extra complexity? The aim is to separate multiple traffic flows, or reachability domains, across one physical network. Virtualization is another form of multiplexing, which means sharing one resource among many users. It has two distinguishing properties. Different control planes can run with different reachability information on one topology, and different sets of destinations can coexist without interacting.

#### A packet through a tunnel

The easiest way to understand a tunnel is to follow one packet through it. Read the diagram first, then the numbered steps that describe what each router actually does.

Follow one packet from Host A to Host M. The routing table of Router C says the best path to M goes through a tunnel, a virtual interface, toward H. To Router C, the tunnel looks like any other interface, with a single router on the far end.

1. Host A sends a packet to M, and Router C sends it into the tunnel interface toward H.
2. The virtual interface adds a new outer header, destined for H, to the inner packet, which is destined for M. Think of putting a letter inside a second envelope with a different address on it.
3. Router C then looks up the outer destination, H. This is a recursive lookup, because the router has to run a second lookup to find out how to reach the tunnel's far end. It finds that H is reached via E, and it builds the link-local (Ethernet) header toward E.
4. Router E strips the link header and forwards using only the outer header. It never examines the original packet from A. For E, this is just another packet going to H.
5. Router H removes the link header and sees that the outer header is destined for itself. It removes that header and processes the inner packet. Since M is locally attached, H forwards the packet to M.

VRFs change the picture in a few places. A VRF is a separate routing table on the same router, so one box can behave like several. If VRFs are used instead of tunnel interfaces, the first lookup happens in the VRF tied to the ingress link, and that result points into a tunnel. After encapsulation, the outer packet is looked up in the base routing table of the underlay. At the tailend, the egress VRF is chosen from the encapsulation, using a VNI or a label.

**Definition used here.** A tunnel is a virtual link. An outer header wraps an inner header, and two conditions hold. The inner header sits at the same layer or a lower one than the outer, for example Ethernet inside IPv6 and UDP. At least some devices on the path forward on the outer header alone. The terms underlay and overlay usually describe a full virtual topology, not a single VPN session.

Before you add a tunnel, decide whether you need a separate control plane, a separate table, or both. That single question tends to separate a clean design from a tangled one.

#### What every virtualization solution must solve

Whatever the technology, a virtualization solution has to answer two questions, and it may also have to meet one optional requirement. If you ever have to judge an unfamiliar product, these are the questions to ask it.

The first question is encapsulation. How do you place traffic inside the tunnel, so that packets and control-plane information stay separate from the underlay? Two things matter. The underlay hardware must support the encapsulation, so the ASICs can parse and hash it. Every encapsulation also adds overhead, which shrinks the payload. PMTUD, which is the mechanism that lets two hosts discover the largest packet that fits, handles encapsulated packets poorly, so you must tune the MTU by hand at the encapsulation point. Chapter 2.7 covers the MTU.

The second question is reachability advertisement. How does the headend learn which destinations sit behind which tunnel endpoint? There are two models. In the integrated model, the tunnel is just another link in one routing table, and recursive lookups resolve it. In the overlay, or over-the-top, model, a separate control plane, database or VRF carries the overlay reachability, and a classifier then decides which table a packet uses, for example by ingress interface or by VNI.

The optional third requirement is QoS. You can copy markings, such as DSCP, PCP and ECN, between the inner and outer headers, and you can also traffic-engineer the tunnel's path. Chapter 2.19 covers that.

Before you pick an encapsulation, check whether the underlay hardware can parse it and hash it.

### 3. VXLAN

Picture hypervisors spread across a routed network. Each virtual machine must sit on the same Layer-2 segment as its peers, even though the network between them is routed. A virtual machine can move from one rack to another while it is running, and it expects to keep its address and its neighbours. VXLAN solves this. Virtual eXtensible LAN carries Ethernet frames over UDP, so a routed L3 network can provide L2 segments to hosts and VMs.

```text
| Outer Eth | Outer IP (VTEP src → VTEP dst) | UDP (src=hash, dst 4789) | VXLAN hdr (flags, VNI 24b) | Inner Ethernet frame | payload |
```

Read the frame from left to right. The outer headers carry the packet across the underlay, the VXLAN header carries the VNI, and the inner frame is the original Ethernet frame. It is the two-envelope picture again, with the inner envelope being a complete Ethernet frame.

The VNI, the VXLAN Network Identifier, is a 24-bit segment ID. That space holds far more segments than the 4094 VLANs you may be used to, which matters when each tenant needs several segments of its own.

A VTEP, the VXLAN Tunnel Endpoint, encapsulates frames into UDP and IP, and decapsulates them. It is the place where the overlay meets the underlay. It can be a hypervisor vSwitch, a leaf switch, a Linux `vxlan` device or a DPU. Each VTEP has an underlay IP address, usually a loopback `/32`.

A local VLAN, port or bridge maps to a VNI, and frames on that VLAN then travel as VXLAN with that VNI.

Some frames need special care. Unknown-unicast, broadcast and multicast frames, known together as BUM traffic, have no single destination, so the network must decide who receives them. Think of someone shouting a question in a large office: it has to reach everyone who might know the answer. Original VXLAN used flood-and-learn. BUM frames go to a multicast group per VNI, which needs PIM in the underlay. Alternatively, the VTEP replicates them at the head end, to a configured list of remote VTEPs. Remote MACs are learned from the source of decapsulated frames, the way a switch learns them. This is simple, but it floods and scales poorly. Modern deployments use a control plane, EVPN, to distribute MAC and IP reachability and to suppress flooding.

VXLAN adds 50 bytes to every packet. Set jumbo frames on the underlay, for example 9216, so tenants can keep 1500. With a 9100 or larger underlay, tenants can use 9000 instead. The extra room on the underlay absorbs the cost of the extra headers, so tenants never notice.

Data-centre switches and many NICs handle VXLAN encapsulation and decapsulation at line rate. You can check the offloads with `ethtool -k`, which shows `tx-udp_tnl-segmentation` and checksum offload for tunnels.

#### Linux VXLAN

On a Linux host you can build all of this by hand with `ip`, and doing it once is the best way to see that there is no magic. The commands below start with a point-to-point link, add multi-peer replication, and attach the segment to a bridge. The last command is the EVPN and FRR variant.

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

Here is what happens when VM A on host 1 sends a frame to VM B on host 2, both on the same VNI. VM A hands its Ethernet frame to the bridge on host 1. The bridge looks up the destination MAC. If that MAC is not yet known on the local bridge, the frame goes out to the VTEP as unknown unicast, which is the same flooding case described earlier. The VTEP then wraps the frame. It adds the VXLAN header with the VNI, a UDP header whose destination port is 4789 and whose source port is a hash of the inner flow, and an outer IP header addressed to the VTEP on host 2. The underlay routes that packet like any other IP packet, and it never looks inside.

On host 2, the VTEP removes the outer headers, reads the VNI and hands the inner frame to the bridge that serves that VNI. The bridge learns the source MAC of VM A against host 1's VTEP, so the next reply needs no flooding. VM B receives a frame that looks as if it came across one switch. The whole trip was invisible to both VMs, and that invisibility is the point of the design.

To debug, run `tcpdump -ni eth0 -vv udp port 4789`. Wireshark decodes the VXLAN header and the inner frame. Check the MTU with `ping -M do`. Test the underlay path between the VTEP loopbacks separately from the overlay, so you know which layer has the fault.

### 9. Common mistakes

Picture a team that tests a new overlay with a short ping, sees replies, and declares the design ready. Two days later, a file copy stalls at the same point every time. The short ping never reached the size where the lost headers matter, so it proved nothing about the real traffic. Check the overlay with a large, don't-fragment ping and with a real transfer before you sign off, because the mistake is quiet until the packets get big.

The most common trap is forgetting the MTU tax. Tunnels look fine for small pings, then hang on real traffic. The small packets fit inside the reduced limit, and the big ones quietly do not. Non-UDP encapsulations give you no ECMP entropy if you hash only on the outer addresses. Do not treat the overlay as independent of the underlay. Monitor both.

Configuration mismatches cause many faults. Mismatched route targets or VNI maps break reachability, and non-unique RDs do the same. So does failing to plan VNIs and VRFs in advance.

Two design mistakes are easy to make, and you should watch for both. Using EVPN or VXLAN where plain routing would do adds complexity for nothing, and stretching L2 widely for convenience does the same. Believing that VNI separation equals security, without ACL and VRF discipline, is a third mistake.

Ignoring shared risk groups breaks any claim of path redundancy. Running RoCE through an overlay without checking lossless queue handling is a mistake too.

Before you go live, check the route targets, the MTU and the shared risk groups.

### 10. Interview angles

Practise these questions aloud, and answer each one in your own words, as you would to a colleague. If an answer needs more than a minute, you probably have not yet found the simple version.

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

A tunnel is a virtual point-to-point link. An outer header wraps an inner packet, and the devices in between forward on the outer header alone. An overlay is a complete virtual network built from tunnels. The underlay is the physical or routed network that carries the tunnel packets. A recursive lookup happens when a headend routes an inner packet into a tunnel interface. The router then looks up the tunnel tailend's IP address, which is the VTEP address, in the underlay routing table. That lookup gives the next hop and the outgoing interface toward the tailend.
</details>

<details>
<summary>2. What two fundamental questions (plus one optional question) must every network virtualization technology answer?</summary>

The first question is how packets are encapsulated. The wrapping has to isolate virtual traffic from the underlay, and it has to account for the MTU tax and for hash support in the ASICs and ECMP. The second question is how reachability is advertised. Tunnel headends must learn which inner MAC and IP destinations sit behind which tailend. The answer is either one integrated routing table or a separate overlay control plane or VRF. The optional third question is QoS. Inner markings, DSCP, PCP and ECN, must be copied to the outer header and mapped onto underlay queues.
</details>

<details>
<summary>3. Compare `VXLAN` (RFC 7348), Geneve (RFC 8926), GRE, and IPIP across header overhead, UDP ports, and underlay ECMP entropy.</summary>

- VXLAN adds 50 bytes of overhead on IPv4. That is 14 bytes of outer Ethernet, 20 bytes of IP, 8 bytes of UDP and 8 bytes of VXLAN. Its UDP destination port is 4789, while legacy Linux and Flannel default to 8472. The fixed 8-byte header carries a 24-bit VNI, which gives 16,777,216 segments.
- Geneve adds 50 bytes or more. Its UDP destination port is 6081. It has a 24-bit VNI plus variable-length TLV options, and OVN-Kubernetes, Cilium and Antrea use it.
- GRE adds 24 bytes. It uses IP protocol 47 and has no UDP port.
- IPIP adds 20 bytes. It uses IP protocol 4 and has no UDP port.

VXLAN and Geneve wrap packets in UDP, and they set the outer UDP source port to a hash of the inner packet's 5-tuple. Standard underlay switches then spread flows across ECMP links automatically.
</details>

<details>
<summary>4. What are a `VNI` and a `VTEP` in VXLAN, and how does VXLAN handle `BUM` (*Broadcast, Unknown-unicast, Multicast*) traffic without EVPN?</summary>

The VNI, the VXLAN Network Identifier, is a 24-bit segment ID that names a virtual L2 or L3 domain. The VTEP, the VXLAN Tunnel Endpoint, is whatever encapsulates and decapsulates VXLAN packets. That can be a switch, a hypervisor, a DPU or the Linux `vxlan0` interface, and it uses an underlay IP, usually a loopback `/32`. Without a control plane, VXLAN uses flood-and-learn. BUM frames go either to an underlay multicast group per VNI, or they are replicated at the head end. Head-end replication sends one unicast copy to each remote VTEP listed in the `00:00:00:00:00:00` FDB entry. The VTEP learns remote MACs from incoming data packets.
</details>

<details>
<summary>5. What does `BGP EVPN` (RFC 7432 / RFC 8365, address family `l2vpn evpn`) replace in VXLAN?</summary>

BGP EVPN replaces data-plane flood-and-learn with a proactive MP-BGP control plane. Each leaf VTEP learns its attached hosts' MAC and IP addresses, from the port, ARP or ND. It then advertises them to every other VTEP in `l2vpn evpn` BGP updates. Unknown-unicast flooding stops, and leaves can answer ARP and ND locally. Bridging and routing, which is IRB, also end up in one protocol.
</details>

<details>
<summary>6. Match all five `BGP EVPN` Route Types (1 through 5) to their exact functions.</summary>

- Route Type 1, Ethernet Auto-Discovery: advertises reachability per Ethernet Segment and per EVI. It supports active-active multihoming aliasing and fast mass withdrawal when a link fails.
- Route Type 2, MAC/IP Advertisement: advertises a host MAC, and optionally its IPv4 or IPv6 address, with the L2 VNI, the L3 VNI, the VTEP next hop and the MAC mobility sequence number.
- Route Type 3, Inclusive Multicast Ethernet Tag (IMET): announces that a VTEP is in a given VNI. That builds the head-end replication list for BUM traffic.
- Route Type 4, Ethernet Segment: finds the VTEPs attached to the same multihomed 10-byte ESI. It then elects the Designated Forwarder (DF) for BUM traffic toward the server.
- Route Type 5, IP Prefix: advertises IPv4 and IPv6 subnet prefixes, as RFC 9136 defines, and external routes into tenant IP-VRFs.
</details>

<details>
<summary>7. What is the difference between a Route Distinguisher (`RD`) and a Route Target (`RT`) in EVPN / VPNs?</summary>

- Route Distinguisher (RD): a 64-bit value, for example 10.255.0.11:100. It is prepended to a MAC or IP prefix so that overlapping tenant addresses stay unique inside BGP updates. Without it, route reflectors or spines would overwrite one tenant's 10.0.0.0/24 with another tenant's 10.0.0.0/24.
- Route Target (RT): a BGP extended community, for example 65000:10100. It controls import and export policy, deciding which MAC-VRFs and IP-VRFs on a receiving VTEP import the route.
</details>

<details>
<summary>8. How does EVPN `ARP/ND Suppression` work, and how does EVPN handle VM/container live migration (`MAC Mobility`)?</summary>

EVPN Route Type 2 gives every leaf in the VNI the (MAC, IP) bindings. So when a leaf receives an ARP request, or an IPv6 Neighbor Solicitation, for a remote host, it answers from its own EVPN ARP cache. It does not flood the broadcast across the fabric. That is ARP/ND suppression. When a VM or container live-migrates to a new leaf, the new leaf originates a Type 2 route with a higher MAC Mobility sequence number. Every VTEP then updates its FDB to point to the new VTEP.
</details>

<details>
<summary>9. Contrast `Asymmetric IRB` and `Symmetric IRB` (*Integrated Routing and Bridging*), and explain why Symmetric IRB scales better.</summary>

In asymmetric IRB, the ingress leaf routes the packet straight into the destination subnet's L2 VNI, and the egress leaf only bridges it. So every leaf in the data centre must configure every L2 VNI and subnet, even if it hosts none of them. In symmetric IRB, the ingress leaf routes the packet into a per-tenant L3 VNI, which is an IP-VRF. The egress leaf routes from that L3 VNI into the local L2 VNI. Each leaf needs only its locally attached L2 VNIs plus one L3 VNI per tenant, so it scales better.
</details>

<details>
<summary>10. What is a Distributed Anycast Gateway in an EVPN fabric, and what must match across all leaf switches?</summary>

Every leaf that serves a subnet configures the same default gateway IP and the same virtual MAC on its local VLAN SVI. A host always reaches its gateway on its own top-of-rack leaf, in one hop. If a VM live-migrates to another rack, its cached gateway IP and MAC stay valid on the new leaf, so it does not need to ARP again.
</details>

<details>
<summary>11. Why must spine switches acting as EVPN route servers set `next-hop-unchanged` on `l2vpn evpn` eBGP sessions?</summary>

In an EVPN overlay, the BGP `NEXT_HOP` of a Type 2, Type 3 or Type 5 route is the originating leaf's VTEP loopback IP. Remote leaves use that address as the outer VXLAN destination. By default, eBGP rewrites the next hop to the spine's own IP. Unless the spine leaves the next hop unchanged, or terminates and re-originates the VXLAN tunnels itself, it would attract encapsulated packets it cannot bridge. So the spine must set `next-hop-unchanged` on the `l2vpn evpn` eBGP sessions.
</details>

<details>
<summary>12. How do you configure a scalable Single-VXLAN-Device (`vxlan0` with `external` / `vnifilter`) on Linux for FRR EVPN?</summary>

Instead of separate `vxlanN` netdevs and `brN` bridges, one per VNI, create one VLAN-aware bridge and one VXLAN device. Run `ip link add br0 type bridge vlan_filtering 1` for the bridge. Run `ip link add vxlan0 type vxlan dstport 4789 local 10.255.0.11 nolearning external vnifilter` for the device, and enslave `vxlan0` to `br0`. Then map VLANs to VNIs with `bridge vlan add dev vxlan0 vid 100` and `bridge vni add dev vxlan0 vni 10100`.
</details>

<details>
<summary>13. What are a `Node SID` and an `Adjacency SID` in Segment Routing (RFC 8402)?</summary>

- Node SID: a globally unique segment ID, advertised in the IGP (OSPF or IS-IS), that represents one router's loopback. Any router forwards a packet carrying it along the shortest IGP path toward that node, including ECMP paths.
- Adjacency SID: a locally significant segment ID for one outgoing interface to one neighbour. It forces traffic onto that specific link, without ECMP hashing.
</details>

<details>
<summary>14. How do `PUSH`, `POP`, and `CONTINUE` work in `SR-MPLS`?</summary>

An SR-MPLS label is a 32-bit shim header. It holds a 20-bit label from the SR Global Block (SRGB), a 3-bit Traffic Class, a 1-bit Bottom-of-Stack flag and an 8-bit TTL. At the ingress router, PUSH imposes an ordered stack of Node and Adjacency SIDs, for example [103, 107]. Transit routers on the shortest path to 103 perform CONTINUE, which is an MPLS SWAP with the same label 103. When the packet reaches node 103, or its penultimate hop via PHP, label 103 is popped. That exposes 107 as the new top label, toward node 107.
</details>

<details>
<summary>15. How does `SRv6` (RFC 8754 / RFC 8986) encode segments without MPLS, and what are `Locator`, `Function`, `Argument`, and `uSID`?</summary>

SRv6 encodes each segment as a 128-bit IPv6 address. These addresses sit in a Segment Routing Header (SRH), or, with uSIDs, directly in the IPv6 destination address. Each SRv6 SID has the form Locator : Function : Argument. The Locator is the routable IPv6 prefix of the target node. The Function is the local action taken on arrival. End advances the segment, End.X cross-connects out an adjacency, and End.DT4 and End.DT6 decapsulate and look up in an IPv4 or IPv6 VRF. The Argument passes optional parameters. A uSID packs several 16-bit micro-segments into one 128-bit IPv6 address, for example six with a 32-bit block.
</details>

<details>
<summary>16. What are the core architectural components of an `SD-WAN` solution?</summary>

An SD-WAN has four main parts. First, edge appliances, vEdge or cEdge, terminate several different underlay transports, such as MPLS, broadband Internet, and 5G or LTE. Second, encrypted IPsec or WireGuard overlay tunnels run across all of those transports. Third, a central control plane or orchestrator, using OMP or BGP over TLS, distributes routes, keys and security policies, so you avoid a full mesh of IKE sessions. Fourth, the edges run continuous active and passive probing of loss, latency and jitter, and steer each application onto a transport that meets its SLA.
</details>

<details>
<summary>17. What are "Interaction Surfaces" and "Shared Risk Link Groups" (SRLGs) in virtualized networks?</summary>

Interaction surfaces are the points where the overlay and underlay control planes touch. For example, if an overlay BFD or keepalive timer is shorter than the underlay's ECMP or BFD convergence time, a single underlay link flap can tear the whole overlay down and cause churn. A Shared Risk Link Group (SRLG) is a set of logically separate overlay links that share one physical failure domain in the underlay, such as a fibre trench, a patch panel, a line card or a spine switch. When that domain fails, the "redundant" overlay paths fail together. This is called fate sharing.
</details>

<details>
<summary>18. Why do high-performance AI GPU back-end fabrics (RoCE v2 and InfiniBand) generally avoid running VXLAN overlays on the collective path?</summary>

There are four reasons. First, every packet pays the MTU and goodput tax of 50 bytes. Second, lossless QoS gets complicated. Inner DSCP and ECN bits must be copied to the outer header on encapsulation and restored on decapsulation, and PFC pause frames act on the physical link. Third, NICs must support stateless RDMA together with VXLAN encapsulation and decapsulation, and with BTH UDP source-port entropy. Fourth, troubleshooting spans two layers when a collective stalls.
</details>

<details>
<summary>19. If RoCE v2 traffic MUST traverse a VXLAN overlay, what three QoS/hardware requirements must be verified?</summary>

The first requirement is that the VTEP copies the inner DSCP and ECN bits to the outer VXLAN IP header on encapsulation. On decapsulation, it copies the outer ECN marking, CE equal to 11, back to the inner header, so that DCQCN congestion control still works end to end. The second is that the outer UDP source ports keep per-QP hash entropy. The third is that underlay switches map the outer DSCP or PCP into lossless PFC queues, with an MTU of 9216.
</details>

<details>
<summary>20. Walk through the layered troubleshooting sequence when Host A in VNI `10100` on Leaf 1 cannot ping Host B in VNI `10100` on Leaf 3.</summary>

Start with the underlay. From Leaf 1, run `ping -M do -s 8900` to the Leaf 3 VTEP loopback. That confirms underlay reachability and jumbo MTU between the VTEPs. Next, run `show bgp l2vpn evpn summary` to check whether the EVPN sessions are Established. Then run `show evpn vni 10100`. Does Leaf 1 see Leaf 3's VTEP IP in the Type 3 replication list, and do the route targets match? Next, run `show evpn mac vni 10100` and `show bgp l2vpn evpn route type macip`. Was Host A learned locally on `br0` and advertised? Was Host B's Type 2 route received and installed in `bridge fdb show dev vxlan0`? Last, capture on the underlay with `tcpdump -ni swp1 udp port 4789` to confirm that encapsulated packets leave and arrive.
</details>

## 2.20 Load balancing: L4, L7, ECMP hashing, proxies and inference traffic

### 1. What a load balancer does

![Load balancing: L4 vs L7, algorithms and health checks](/img/linux-prelims/66c-load-balancing-basics.jpg)

*Figure: What a load balancer does, algorithms, health checks and draining.*

Picture a single server that is now too busy to answer every request. Clients have been given one address, and they keep sending their requests to it. The load balancer stands between the clients and the servers, so the work is shared. Nobody has to change the address the clients use, and when a server is added or removed, the clients never notice. The rest of this section explains how that trick is done, and what it costs.

Suppose one server can no longer handle the traffic for a service, but clients should still use one address. Nobody wants to tell a million users to rotate through a list of servers by hand. A **load balancer (LB)** solves that. It presents one stable address, a virtual IP (VIP) or a name, and spreads incoming work across a pool of backends, which are the real servers. Think of the host at a busy restaurant: guests ask for "a table" and the host decides which waiter gets them.

A load balancer gives you three things. It adds scale, because the pool holds more capacity than one server. It adds availability, because health checks remove failed backends. It adds maintainability, because you can drain a backend, upgrade it and return it to the pool. Often it also adds security and policy, such as TLS termination, rate limiting, a WAF or authentication.

Every load balancer must answer five design questions:

1. Where is the decision made: on the client, in DNS, in the network with ECMP, on a dedicated L4 device, on an L7 proxy, or on the server?
2. What identifies a unit of work: a packet, a flow or connection, an HTTP request, a gRPC stream, or a token-generation job?
3. How is a backend chosen, by which algorithm and with what state?
4. How does the reply return: through the LB as a proxy or NAT, or directly as DSR?
5. How are failures detected and handled, through health checks, outlier detection, retries and draining?

The rest of the chapter keeps coming back to these five. When a design feels confusing, find out which question it answers badly.

#### Layers and families

The table groups the common families by the decision each one makes, with examples and the trade-offs to know.

| Family | Decision on | Examples | Notes |
|---|---|---|---|
| **DNS / GSLB** | Name resolution (round-robin records, weighted/geo/latency/health-checked answers) | Route 53, Cloud DNS routing policies, NS1 | Coarse; TTL and client caching limit agility; no connection awareness |
| **L3 ECMP / anycast** | Packet/flow hash across equal-cost next hops | Router ECMP, BGP-announced VIPs from many servers | Stateless, line rate; no health awareness beyond routing; flow remap on change |
| **L4 (transport)** | TCP/UDP connections (5-tuple) | IPVS/LVS, Maglev, AWS NLB, GCP Network LB, Katran (XDP), HAProxy `mode tcp`, nginx `stream` | Fast, protocol-agnostic; cannot see requests inside a connection |
| **L7 (application)** | HTTP/gRPC requests, headers, paths, cookies | HAProxy `mode http`, nginx, Envoy, Traefik, AWS ALB, GCP HTTP(S) LB, Istio gateway | Rich routing, retries, TLS, observability; more CPU, protocol-specific |
| **Client-side** | The client library | gRPC `round_robin`/`pick_first` with xDS, Finagle, Ribbon | No LB hop; needs service discovery and smart clients |
| **In-cluster / mesh** | Per-pod sidecars or node proxies | kube-proxy, Cilium eBPF, Envoy sidecar, Linkerd | Service-to-service balancing |

Lower layers decide faster but see less. An L4 balancer sees connections, so it cannot read a request inside one. It is like a postal sorter who can read the address on the envelope but not the letter. An L7 balancer reads requests, which gives rich routing and retries, but it costs more CPU.

#### Packet paths

The two diagrams show where the reply goes. That path decides throughput and what the backend can see.

In proxy mode, at L4 or L7, the balancer terminates the client connection and opens a separate one to the backend. That lets it modify, buffer, retry and inspect traffic. The backend sees the address of the balancer, so you must preserve the client IP with `X-Forwarded-For`, the `Forwarded` header or PROXY protocol. Proxy mode is stateful, costs CPU and memory, and is bounded by the capacity of the balancer.

In NAT mode, the balancer rewrites the destination IP (DNAT) to the backend, and the source too if needed (SNAT/masquerade). The replies must then come back through the balancer. Either the default gateway of the backend is the balancer, or SNAT is used, which hides the client IP.

Direct Server Return, called `DR` in IPVS, sends the reply straight to the client. The balancer forwards the packet by rewriting only the destination MAC on the same L2 segment, or by tunnelling it with IPIP, GRE or GUE. The backend holds the VIP on a non-ARPing interface, `lo` with `arp_ignore=1` and `arp_announce=2`, which chapter 2.3 covers. It replies with the VIP as its source. Replies are usually much larger than requests, so skipping the balancer gives huge throughput, and the backend sees the real client IP. A short request such as "give me this video" leads to a very long answer, and DSR lets the long answer bypass the balancer. The limits are real, though. You need L2 adjacency or tunnels, L7 features are unavailable, health checking needs care, and asymmetric flows complicate firewalls.

Tunnel and encapsulation, as in Maglev or Katran, wrap the original packet in GRE, IPIP or GUE for the backend. The backend unwraps it and replies directly to the client, so this is DSR as well.

Pick the packet path before anything else, because it decides whether replies pass through your balancer and what your backends can see.

### 2. Algorithms

Picture two backends behind one address and a stream of requests of very different sizes. The balancer must choose a backend for each request, and the rule it uses decides how evenly the work spreads. The table compares the common rules, what each one looks at, and where each one breaks.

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

Every rule trades something away, so notice what you give up. Round robin is simple, but it ignores request cost and backend load. Least connections adapts better, yet a connection is not the same as work, and several balancer instances must share that count. For LLM inference, the table points toward load-aware routing, because connections say little about tokens or GPU time.

Walk through power of two choices with a single request, so the idea feels concrete. The balancer receives one request for an inference backend. It does not scan all of the backends, which would be slow in a large pool. Instead it draws two backends at random, and it reads a load number from each one, such as the count of queued requests. It sends the request to the less loaded of the two and forgets the rest. Because the pick is random, two balancer instances rarely pick the same two backends, so they do not stampede onto the same idle one. The result is almost as good as checking every backend, at the cost of looking at only two.

Four principles follow from the table. First, choose the metric that represents work, since connections, requests, tokens and GPU-seconds are different things. Second, when several balancer instances each use local least connections, they herd onto the same backend. Each one sees the same quiet server and sends its next request there at the same moment, like several drivers following the same satnav to the same empty car park. Power of two choices, or any randomised pick, breaks up those synchronised stampedes. Third, hash-based affinity serves cache locality and state, but it accepts uneven load, so plan for reshuffling with consistent or resilient hashing. Fourth, slow start ramps up the weight of a newly added or recovered backend, which avoids flooding a cold server while its JIT, caches and GPU warm up.

Name the unit of work first, then pick the algorithm that counts it, so you know exactly what your balancer measures.

### 3. Health checks, failure handling and draining

Picture a backend that stops answering, yet its address is still in the pool. Requests keep going to it, and users see timeouts that the dashboard cannot explain. Health checks are how the balancer notices, and draining is the polite way to take a healthy backend out of service. The paragraphs below describe how each mechanism works, so you can choose the right one for each kind of failure.

A backend can stop answering yet keep its address. Without a health check, the balancer keeps sending it traffic, and users see timeouts that nobody can explain from the dashboard. Health checks come in two kinds.

Active checks are probes the balancer sends on a schedule. It can open a TCP connection, call `GET /healthz` and expect a 200, use the gRPC health protocol `grpc.health.v1`, or run a custom script. Four parameters control them: the interval, the timeout, rise (the successes needed to mark a backend up) and fall (the failures needed to mark it down). Detection takes about the interval multiplied by fall. If you set the checks too aggressively, a loaded backend flaps. If you set them too lax, dead nodes keep receiving traffic.

Passive checks watch real traffic instead of probing. The balancer ejects a backend after N consecutive 5xx responses or connection failures, for a period. Envoy calls this outlier detection, HAProxy uses `observe layer7`, and nginx uses `max_fails`. Passive checks catch the failures a probe misses, along with brownouts. A brownout is a backend that is not dead but is answering slowly or half the time.

A health check should separate liveness from readiness. Liveness asks whether the process is up. Readiness asks whether the backend can serve right now: the model is loaded, the GPU is healthy and the queue is not full. For inference, `ready` should reflect the model load state. An extended check can also consult GPU health through DCGM or Xid errors, so a failing GPU is removed, but that needs integration work.

Picture a backend that starts timing out during a traffic peak. Every client retries its request, and each retry adds load to the backend that was already struggling. The backend now times out more, so even more retries fire. Retries that were meant to hide a fault end up multiplying it. A retry budget stops that loop by allowing retries only as a small share of the normal request rate, so a broken backend receives a little extra work rather than a flood.

Retries help only with idempotent requests, or with failures that happen before any bytes were sent. An idempotent request is one that can safely be done twice, such as reading a record, and a non-idempotent one is, for example, charging a card. Use retry budgets and per-try timeouts so retries do not amplify load during an outage. Use hedged requests carefully.

Set timeouts for the connect step, for request or stream idle time, and for the total. LLM streams need generous read timeouts and heartbeats. When the client, the balancer and the server use mismatched idle timeouts, connections reset with no obvious cause, as chapter 2.10 explains.

Circuit breaking protects a backend from overload. Cap the concurrent connections, requests and pending queue for each backend. When a cap is reached, shed the load with a 503 and `Retry-After` instead of queueing without limit. The name comes from the electrical device: when the current is too high, the breaker trips so the wiring does not burn.

Picture a long video generation running on backend 2 when a deploy begins. The deploy wants to stop backend 2 and start a newer build. Without a drain, the stop cuts the generation at its midpoint, and the user sees an error after waiting minutes. With a drain, the balancer marks backend 2 as draining and sends new requests to the others. The generation keeps running on backend 2. When it finishes, or when the drain deadline arrives, backend 2 stops. The deploy costs a little time, and no user loses an answer.

Draining matters when you remove a backend during a deploy or a scale-in. The balancer stops sending it new requests but lets existing ones finish until a deadline. That is essential for long streams. Coordinate with the orchestrator. In Kubernetes, `terminationGracePeriodSeconds`, a `preStop` hook, and readiness turning false before shutdown all play a part.

Proxies such as nginx and HAProxy keep old workers alive until their connections end. For long streams, a worker can live for hours. Dynamic configuration APIs avoid that problem: Envoy xDS, the HAProxy runtime API, and nginx Plus or resolver variables let endpoints change without a reload.

Set the drain deadline with your longest stream in mind, because a deadline shorter than a generation cuts that generation off.

### 4. ECMP, anycast and scaling out the L4 tier

![ECMP, anycast, TLS and cloud/Kubernetes load balancing](/img/linux-prelims/66d-ecmp-anycast-lb-scale.jpg)

*Figure: Scaling the L4 tier with ECMP and anycast, TLS and L4/L7 interplay, cloud and Kubernetes load balancing.*

Suppose a single L4 node serves a VIP. You get a throughput limit and a single point of failure. The standard fix is to put the L4 tier behind ECMP, which works in four steps. We follow one VIP through them.

In step 1, each L4 node announces the VIP to the upstream router, or leaf, over BGP using FRR, BIRD or ExaBGP. The router now sees N equal-cost next hops, and it spreads flows across them by a 5-tuple hash. The 5-tuple is the source and destination address, the two ports and the protocol, which together identify one flow.

In step 2, a node fails or is drained. Its BGP session drops, and BFD makes that happen in under a second. The router removes the node from the ECMP set, so flows that hashed to it get remapped. With plain modulo hashing, all flows may be rehashed, and existing connections break. With resilient or consistent hashing in the router, only the flows of the failed node move.

In step 3, surviving nodes receive flows they hold no state for. To avoid breaking established connections, L4 balancers use consistent hashing keyed on the 5-tuple, in the Maglev style. Any node then computes the same backend for the same flow, without synchronised state. Google Maglev and Meta Katran work this way. Alternatively, nodes can share or replicate connection state.

In step 4, the L4 node forwards to the backend by DSR, by encapsulation, or by proxying.

This is anycast within a data centre: the same VIP announced from many nodes. The same mechanism serves DNS anycast and global anycast across data centres, where BGP path selection picks the nearest healthy site. Several caveats apply. BGP convergence time sets how fast failover happens. A route change can move a flow to a different site, which breaks long-lived TCP. Asymmetric routing and `rp_filter` (chapter 2.5) need attention, as do path MTU and ICMP (chapter 2.7). The hash must stay stable across the whole tier. Finally, health and announcement must be coupled, so the VIP is withdrawn when a node cannot serve.

The same ideas apply inside the AI fabric, as chapter 2.12 describes. ECMP hashing at fabric tiers balances flows, and it carries the same caveats. A few elephant flows cause imbalance. RoCE varies UDP source ports per QP for entropy. Tunnels need hashing on the inner header. Adaptive routing reacts to load.

Decide your failover budget first, because BGP convergence sets how quickly a failed node's traffic moves.

### 7. TLS, client identity and L4/L7 interplay

Picture a request that arrives over TLS. It is a sealed envelope, and where the balancer opens it decides what the balancer can read, which shapes routing, WAF rules and mTLS. Three placements are available.

With TLS termination at the LB, the balancer decrypts traffic, can inspect and route it at L7, and then re-encrypts it or sends plaintext to the backends. That enables routing on headers and a WAF. With passthrough, an L4 balancer routes on SNI and keeps encryption end to end, including mTLS, but it loses L7 features. With re-encryption, traffic stays encrypted inside the data centre. Certificate management is covered in chapter 2.10.

Preserving the client IP depends on the layer. At L7, use `X-Forwarded-For` or `Forwarded`, and trust them only from known proxies to avoid spoofing. Anyone can type a header, so a header from the open Internet proves nothing. Follow one client through an L4 proxy that uses PROXY protocol. The client opens a TCP connection to the proxy, with its real address as the source. The proxy opens a second connection to the backend, and the second connection now carries its own address as the source, which hides the client. Before sending any application bytes, the proxy writes a short PROXY header that names the client address and port. The backend reads that header first, records the client as the true source, and then reads the application data as usual. The backend must be configured to expect the header, because a backend that does not expect it will treat the header as garbage.

At L4, the PROXY protocol (v1 or v2) adds a header in front of the connection, so the backend can learn the original client address and TLS information. DSR and `externalTrafficPolicy: Local` in Kubernetes avoid SNAT. Cloud load balancers differ on preserving source IP.

HTTP/2 and gRPC put many requests on one connection. At L4, balancing happens per connection, so all streams from one client connection go to one backend. That is connection pinning. Imagine a motorway with many lanes where the toll booth assigns one whole convoy to a single exit. You can fix it in three ways. Use an L7 proxy that balances per request or per stream, such as nginx `grpc_pass`, Envoy, HAProxy with `proto h2`, or ALB for gRPC. Balance on the client side with `round_robin` across resolved addresses, or with xDS. Or cap the connection age with `MAX_CONNECTION_AGE`, so clients reconnect and rebalance.

WebSockets and SSE are long-lived. Configure idle timeouts and heartbeats, and disable response buffering.

HTTP/3 and QUIC run over UDP. An L4 balancer must hash on QUIC connection IDs rather than the 5-tuple, so a connection survives a change in the client IP or port. A phone that moves from Wi-Fi to mobile data changes its address in the middle of a call, and the connection ID lets the balancer recognise it anyway.

Rate limiting and fairness belong at the gateway. Use per-client token-bucket limits, concurrency limits per tenant and priority queues. When a client goes over its limit, return 429 with `Retry-After`.

Decide where TLS ends before anything else, because that choice sets what the balancer can route on.

### 8. Cloud and Kubernetes load balancing (overview)

Most teams do not build their own balancers from scratch. They rent one from a cloud provider or get one from Kubernetes. Both come with defaults you should check before you depend on them, because a default that suits a website may quietly cut an LLM stream.

Picture a team that chose a cloud load balancer because its defaults suit a website. The site serves short pages, and nothing has ever run for more than a minute. Then the team moves an LLM stream onto the same load balancer. A generation that is quiet for longer than the idle timeout gets cut, and the client sees a reset. Read the idle timeout first, because that single default decides whether your streams survive.

On the cloud side, GCP offers external and internal Application LBs, which are L7 HTTP(S) balancers that are global or regional and built on Envoy and GFE. It also offers Network LBs, which are L4 pass-through or proxy, and internal TCP/UDP LBs. AWS has ALB (L7), NLB (L4), GLB (L3 gateway for appliances) and CLB (legacy). Azure has Application Gateway, Load Balancer and Front Door. The differences that matter are source IP preservation, idle timeouts, supported protocols such as gRPC, WebSockets and HTTP/2 end to end, connection draining, health check semantics, quotas, cross-zone behaviour and cost per GB. Idle timeouts are often 60 s for HTTP LBs, while some L4 services use 350 s. Chapter 2.32 covers the GCP specifics.

In Kubernetes, the details sit in Part 5. A Service (ClusterIP, NodePort, LoadBalancer or Headless) gives a stable virtual IP. kube-proxy implements it with iptables rules (a random probability chain), with IPVS (a real L4 scheduler), or with an eBPF replacement such as Cilium. EndpointSlices list the ready pods, and readiness probes control membership. Ingress and Gateway API provide L7 HTTP routing and TLS through controllers. Those controllers include nginx, HAProxy, Envoy-based Contour, Emissary and Envoy Gateway, Traefik and cloud controllers. Service meshes add per-pod proxies for mTLS, retries and L7 balancing between services. MetalLB, kube-vip and Cilium provide LoadBalancer VIPs on bare metal, using ARP or BGP (ECMP).

Picture kube-proxy in its iptables mode for a Service with N pods. Each new connection goes through a chain of rules, and each rule has a probability. The first rule matches with probability one over N, the next rule with one over N minus one, and so on down the chain. Each decision is random and made per connection, with no view of how busy each pod is. A pod that is slow still receives its random share, and a gRPC channel that picked it stays there for its whole life. That is the reason the warning matters for long-lived streams.

One warning applies to the Kubernetes side. The iptables mode of kube-proxy balances connections randomly and is not load-aware. Long-lived gRPC connections therefore need L7 or client-side balancing to spread load evenly.

### 10. Troubleshooting

When a balancer misbehaves, the symptom usually points to a short list of causes. Find the row that matches what you see, then run the check in the third column.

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

Walk through a 502 that appears on one route after a change. Start at the row of the table that says backend timeouts shorter than the balancer. Compare the balancer's read timeout with the backend's own deadline for the same route. If the balancer gives up first, it returns the 502 while the backend is still working. Next, check the keepalive setting on both sides, because a backend that closes an idle connection the balancer still holds causes the same error. Only then change one timer, and retest the same route with the same request.

When you need evidence, reach for these tools. Use `ss -s`, `ss -tni`, `conntrack -L` and `ipvsadm -Ln --stats` to read the view of the kernel. Use HAProxy `show stat` or `show servers state`, Envoy `/clusters` and `/stats`, and nginx `stub_status` with its `$upstream_*` log variables for the proxies. Use `curl -w` for timing and `tcpdump` on the LB and the backend to see the packets. For load tests, `wrk`, `hey`, `ghz` (a gRPC load generator) and `vegeta` all work. Application metrics complete the picture.

Start with the row that matches your symptom, and only then change the configuration.

### 12. Common mistakes

Most of these mistakes come from treating connections as if they were requests. Watch for them when you review a design.

- Running L4 balancing over multiplexed HTTP/2 or gRPC traffic, then expecting even load.
- Using connection count as the load signal for long, heterogeneous requests, and letting many LB instances herd with synchronised least-connection choices.
- Writing health checks that test only TCP or that are too aggressive, and skipping slow start and outlier detection.
- Retrying without budgets, retrying non-idempotent requests, and setting timeouts shorter than the longest legitimate generation.
- Reloading proxies to update endpoints in long-stream workloads, and skipping drain during deploys.
- Trusting `X-Forwarded-For` from the Internet, and losing the client IP behind SNAT.
- Using plain modulo hashing behind ECMP or anycast, which remaps keys en masse, and announcing a VIP while the node cannot serve.
- Treating the LB as infinitely scalable, with no capacity limits and no overload shedding.

### 13. Interview angles

Be ready to answer these questions out loud. A good answer names the layer first, then the mechanism, then the trade-off.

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

The five questions are these. (1) **Where** is the routing decision made? (2) **What** is the unit of work? (3) **How** is the backend chosen, by algorithm and state? (4) **How** does the return traffic flow, via the LB or via DSR? (5) **How** are backend failures detected and drained?

An **L4 load balancer** (`IPVS`, `Maglev`, `Katran`, AWS `NLB`) works on **TCP/UDP connections**, identified by 5-tuples. It forwards packets at very high speed without inspecting application payloads. An **L7 load balancer** (`Envoy`, `HAProxy mode http`, `nginx`, AWS `ALB`) terminates the client's TCP and TLS connection. It parses **individual HTTP/1.1, HTTP/2 or gRPC requests**, which enables per-request balancing, header and path routing, and retries.
</details>

<details>
<summary>2. How does Direct Server Return (`DSR` / IPVS `-g`) work, why must backends set `arp_ignore=1` and `arp_announce=2`, and what is DSR's main advantage?</summary>

In **DSR**, the L4 load balancer receives the client packet addressed to the `VIP`. It forwards that packet to the chosen backend **without changing the destination IP**, which stays `VIP`. It does this either by rewriting only the outer **destination MAC** on the same L2 VLAN, or by wrapping the packet in an **IPIP, GRE or GUE tunnel**.

Each backend puts `VIP/32` on its own **`lo` (loopback)** interface. It sets `arp_ignore=1` and `arp_announce=2`, so it never answers ARP for the `VIP` on the LAN. The backend then accepts the packet locally and sends the reply straight to the client, with `src = VIP`. That bypasses the load balancer on the return path. Responses such as model weights, video and token streams are much larger than requests. So if you run DSR, it multiplies outbound throughput, and it preserves the true client IP.
</details>

<details>
<summary>3. How do you preserve the original client IP address when using an L4 Proxy/SNAT load balancer versus an L7 HTTP reverse proxy?</summary>

- **At Layer 7 (HTTP/HTTPS)**: the proxy inserts the **`X-Forwarded-For`** header, or the RFC 7239 **`Forwarded`** header. Backends should trust `X-Forwarded-For` **only** when the TCP connection comes from known proxy IPs.
- **At Layer 4 (TCP proxy/SNAT)**: prepend HAProxy's **`PROXY protocol`** header, in v1 text or v2 binary form, at the start of the backend TCP connection. Alternatively, use `DSR`, or Kubernetes `externalTrafficPolicy: Local`, to avoid SNAT altogether.
</details>

<details>
<summary>4. Why does Round-Robin fail for heterogeneous AI requests, why can Least-Connections "herd" across multiple LBs, and how does Power of Two Choices (`P2C`) fix it?</summary>

**Round-Robin** assumes every request costs the same time. You see that break when one prompt generates 20 tokens (`200 ms`) and the next generates 4,000 tokens (`60 s`). **Least-Connections** (or Least-Requests) works well on a single LB. But when dozens of independent LB instances see that Backend 5 just became idle, with `0` active requests, all of them send their next burst to Backend 5 at once. That is **herding**.

**Power of Two Choices (`P2C`, used by Envoy `LEAST_REQUEST`)** picks **two backends at random**, then sends the request to the less loaded of the two. This exponentially suppresses max-load tail spikes, and it avoids synchronised herding.
</details>

<details>
<summary>5. How do Ring Consistent Hashing, Rendezvous (`HRW`) Hashing, and `Maglev` Hashing work, and why do they move only `~1 / N` of keys when a backend changes?</summary>

With naive `hash(key) % N`, changing `N` from `10` to `9` remaps **`90%` of all keys**. That invalidates caches and breaks stateful sessions. **Ring Consistent Hashing** places backends, with virtual nodes, and keys on a `2^32` ring. **Rendezvous (*Highest Random Weight*, `HRW`) Hashing** computes `score = hash(key, backend)` for each backend and picks the highest score. **Google's `Maglev` Hashing** generates a permutation preference list per backend, then fills a fixed-size lookup table of `M = 65537` prime slots with near-perfect uniformity.

In all three, adding or removing one of `N` backends disturbs only **`~1 / N`** of keys.
</details>

<details>
<summary>6. How do you scale out an L4 load-balancer tier horizontally using `eBGP`, `ECMP`, and `Maglev` consistent hashing?</summary>

Deploy `K` stateless L4 load-balancer nodes (`IPVS` / `Katran` / `Maglev`). Each one advertises the **exact same `/32` VIP** to the leaf or border routers over **eBGP + BFD**. The routers spread incoming client TCP flows across the `K` nodes using **resilient 5-tuple ECMP**.

Every L4 node runs **Maglev consistent hashing** on the packet's 5-tuple, over the same backend list. So if a router ECMP-rehashes an established TCP flow from L4 Node 1 to L4 Node 2, Node 2 still maps the packet to the **exact same backend server**. It needs no shared cross-node connection table to do that.
</details>

<details>
<summary>7. Explain the `gRPC` / `HTTP/2` L4 Connection-Pinning problem and state three ways to solve it (*Production Kubernetes* Chapter 6 / *Networking and Kubernetes* Chapter 2).</summary>

`gRPC` runs over **`HTTP/2`**, which multiplexes hundreds of concurrent RPC calls as streams inside a **single long-lived TCP connection**. Suppose a client opens one gRPC channel through an **L4 load balancer**, such as `kube-proxy` in its default `iptables` or `IPVS` mode, `nginx stream`, or AWS NLB. The L4 balancer makes one decision at `SYN` time. From then on, **100% of the RPCs on that channel go to a single backend pod**, while sibling pods sit idle.

You can fix it in three ways. (1) Place an **L7 HTTP/2-aware proxy** in the path, such as `Envoy`, `HAProxy proto h2`, `nginx grpc_pass` or a service mesh, to balance each RPC. (2) Use **client-side gRPC load balancing**, with a `round_robin` policy that resolves a **Headless Service** (`clusterIP: None`) or uses **`xDS`**. (3) Configure **`MAX_CONNECTION_AGE`** on the server, so clients reconnect and rebalance periodically.
</details>

<details>
<summary>8. Compare Active Health Checks (`liveness` vs. `readiness`), Passive Outlier Detection, and Slow Start.</summary>

- **Active Health Checks** are periodic synthetic probes, such as `GET /v2/health/ready`, `grpc.health.v1` or a TCP connect. They are controlled by `interval`, `timeout`, `fall` (the consecutive failures that mark a backend down) and `rise` (the successes that mark it up). **Liveness** asks whether the process is stuck and needs a restart. **Readiness** asks whether the replica has finished loading model weights into VRAM and has healthy GPUs to take traffic.
- **Passive Outlier Detection** watches real client traffic, for example `consecutive_5xx: 5` in Envoy. It temporarily ejects a backend that returns fast 500s or timeouts, even if its `/healthz` endpoint still returns 200.
- **Slow Start (`slowstart 30s`)** ramps traffic weight linearly from 0% to 100% when a new or recovered backend joins the pool. That keeps cold caches, JIT and CUDA contexts from being overwhelmed.
</details>

<details>
<summary>9. Why are unbudgeted retries dangerous during a partial outage, and how do Retry Budgets and Circuit Breakers prevent cascading failure?</summary>

If 50% of requests time out when a backend pool is overloaded, and every client retries `3` times immediately, the applied load quadruples (`4x`). That is a **retry storm**, or **traffic amplification**, and it can knock over the remaining healthy replicas. Three measures help you prevent it. (1) Retry only **idempotent requests** or connection failures that happen before any bytes are sent. (2) Enforce a cluster-wide **Retry Budget**, for example at most `10%–20%` of active requests as retries. (3) Configure **Circuit Breakers** (`max_connections`, `max_pending_requests`, `max_requests`) that fail fast with `503 Service Unavailable` instead of queueing forever.
</details>

<details>
<summary>10. Why does `nginx -s reload` cause problems for long-lived LLM token streams (`SSE` / `gRPC`), and how do Envoy (`xDS`) and HAProxy solve it?</summary>

When open-source `nginx` reloads (`nginx -s reload`) to pick up new backend pod IPs, the master process starts a fresh set of workers. It tells the old workers to shut down once their active connections close. With long-lived HTTP/2, gRPC or WebSocket/SSE streams, the old workers can linger in memory for hours and exhaust RAM. Or, when `worker_shutdown_timeout` expires, they abruptly cut active token streams.

If you run **Envoy**, it updates endpoints in memory through its **`xDS` (`EDS`) API**. **HAProxy** does so through its runtime Unix socket or DNS SRV. Neither spawns new processes or drops connections to make the change.
</details>

<details>
<summary>11. Compare the three `kube-proxy` modes in Kubernetes (`iptables`, `IPVS`, and Cilium `eBPF`, *Production Kubernetes* Chapter 6).</summary>

- **`iptables` mode (legacy default)** programs sequential chain rules: `KUBE-SERVICES`, then `KUBE-SVC-*`, then `KUBE-SEP-*`. It uses `--mode random --probability` to pick a pod on `SYN`. Rule evaluation scales as **`O(N)`** with the number of Services, which slows packet processing above a few thousand Services. It supports only random L4 connection selection.
- **`IPVS` mode** uses in-kernel Linux Virtual Server hash tables, which give **`O(1)`** lookup at 10,000+ Services. It supports real L4 schedulers: `rr`, `lc`, `wlc`, `sh`, and `mh` (Maglev).
- **Cilium `eBPF` kube-proxy replacement** intercepts `connect()` and `sendmsg()` directly at the **socket layer** (`sockmap` / cgroup eBPF). It rewrites the destination `ClusterIP` to the pod IP once, at connection setup. Packets then skip per-packet `iptables` and DNAT traversal entirely.
</details>

<details>
<summary>12. What does `externalTrafficPolicy: Local` vs. `Cluster` do on a Kubernetes `NodePort` or `LoadBalancer` Service (*Production Kubernetes* Chapter 6)?</summary>

- **`Cluster` (default)**: a node that receives external traffic DNATs it to any ready pod in the cluster. That can add an extra node-to-node hop. It also SNATs the source IP to the node's own IP, so return traffic comes back to that node. The original client IP is lost.
- **`Local`**: each node sends traffic only to pods running on that same node. That removes the extra hop and preserves the original client source IP without SNAT. A node with zero local ready pods fails the cloud load balancer's health-check probe.
</details>

<details>
<summary>13. Why is active TCP connection count (`leastconn`) a poor load metric for LLM inference backends, and what metrics should an inference router use instead?</summary>

A request with a `32,000`-token prompt, or a `4,000`-token reasoning chain, consumes **`100x` more GPU compute and HBM KV-cache memory** than a short `50`-token prompt. Yet both count as "`1` active connection/request". If you run an LLM-aware router, such as the `Gateway API Inference Extension` or a `vLLM`, `SGLang` or `Triton` router, it makes its decisions from real-time engine telemetry.

The signals are **(1) the number of running and waiting sequences in the batch scheduler queue**, **(2) the GPU KV-cache block occupancy percentage**, and **(3) the estimated prompt and decode token load**.
</details>

<details>
<summary>14. What is Prefix-Cache-Aware Routing in LLM serving, and why must it be paired with Bounded Load?</summary>

Modern engines, such as `vLLM` with Automatic Prefix Caching, `SGLang` with RadixAttention and `TensorRT-LLM`, cache the **KV-cache blocks** of shared prompt prefixes. Those prefixes include system prompts, few-shot examples, long RAG documents and multi-turn chat history. The cache lives in GPU HBM or host DRAM.

If you route requests that share a prefix to the **same replica**, you avoid recomputing the expensive prefill phase, which cuts `TTFT` dramatically. But pure affinity has a catch. If a popular prefix hashes to one replica, that single GPU overloads. **Bounded-Load Consistent Hashing** fixes this. It routes to the affinity replica only while its queue and KV load stay below a threshold, `<= 1.25x` the average load. Excess requests spill to the next candidate.
</details>

<details>
<summary>15. How does Disaggregated Prefill/Decode Serving change the inference load-balancing architecture?</summary>

Prefill is compute-bound, with high parallel FLOPs, and it determines `TTFT`. Decode is memory-bandwidth-bound, with low batch FLOPs, and it determines the inter-token latency, `TPOT`. Mixing long prefills and decodes on the same GPU stalls the decode token streams that are already running.

A **disaggregated router** therefore sends incoming prompts first to a **Prefill pool**, which is optimized for compute throughput. It then coordinates moving the resulting KV-cache blocks over **RDMA (`NVLink` / `RoCEv2` / `InfiniBand` via `Mooncake` / `NIXL`)** to a selected **Decode pool** replica, chosen by available KV-cache memory. The decoded tokens stream out from that Decode replica.
</details>

<details>
<summary>16. What specific proxy configuration settings are required in `nginx`, `HAProxy`, and `Envoy` for Server-Sent Events (`SSE`) token streaming?</summary>

(1) **Disable response buffering** with `proxy_buffering off; proxy_cache off;` in nginx, plus a small `grpc_buffer_size 4k`. Each generated token then flushes to the client as soon as it leaves the model.

(2) **Raise read and stream-idle timeouts** above the longest reasoning or thinking pause. Use `proxy_read_timeout 600s;` in nginx, `timeout server 300s` and `timeout tunnel 1h` in HAProxy, and `stream_idle_timeout: 600s` in Envoy.

(3) **Keep upstream connections alive** with `proxy_http_version 1.1; proxy_set_header Connection "";`, or use `HTTP/2`.
</details>

<details>
<summary>17. Walk through the exact sequence of a zero-downtime rolling deployment for an LLM inference pod with 5-minute streaming responses.</summary>

(1) When you roll a pod out, Kubernetes sends `SIGTERM` to the terminating pod and removes it from `EndpointSlices`. A `preStop` hook can also flip `/health/ready` to `503` and sleep for `5–10 s`. That gives the L7 Ingress or Envoy time to propagate the endpoint removal before the app stops accepting connections.

(2) The L7 proxy stops sending **new** requests to the pod, but it keeps existing **in-flight streaming connections** open.

(3) Set `terminationGracePeriodSeconds` on the Pod spec, and the LB's deregistration or drain timeout, to **`>= 360` seconds**. That is longer than the 5-minute maximum generation time.

(4) Once the in-flight streams reach `[DONE]`, the server exits cleanly before `SIGKILL`.
</details>

<details>
<summary>18. What is Envoy's "Panic Threshold" (default `50%`), and why does it exist?</summary>

Normally, if you run Envoy with active health checks, it routes traffic only to endpoints those checks mark **healthy**. But suppose a network blip, a bad health-check dependency or a partial overload pushes the share of healthy endpoints in a cluster **below the Panic Threshold (default `50%`)**. Sending 100% of the traffic to the remaining `< 50%` of backends would crush them at once, in a cascading failure.

Below that threshold, Envoy enters **panic mode**. It spreads traffic across **all** endpoints, healthy and unhealthy alike, so the cluster can survive the brownout.
</details>

<details>
<summary>19. Why does `HTTP/3` (`QUIC` over UDP) require special support at the L4 load-balancer tier?</summary>

A core feature of `QUIC` (`RFC 9000`) is **connection migration**. When a mobile or roaming client switches from Wi-Fi to 5G, or rebinds its NAT port, its **source IP and UDP source port change**. Its **QUIC Connection ID (`CID`)** in the packet header stays the same.

If you use a naive L4 load balancer that hashes only on the UDP 5-tuple, it sends the migrated packet to a **different** backend, which breaks the connection. QUIC-aware L4 load balancers, such as `Envoy`, `Cloudflare` or `Katran` with CID routing, coordinate and route by the server-generated **Connection ID**.
</details>

<details>
<summary>20. Give the end-to-end reference architecture for a production multi-tenant LLM inference ingress and load-balancing stack.</summary>

You can read the chain from the client to the pods, one tier at a time. `Client` -> **Anycast / DNS GSLB** -> **L3 ECMP (`eBGP + BFD`, resilient hashing)** -> **Stateless L4 tier (`Maglev` / `Katran` / Cloud NLB)** -> **L7 Gateway tier (`Envoy` / `Gateway API` terminating TLS 1.3, authenticating JWT/API keys, enforcing per-tenant token-bucket rate limits, and disabling SSE buffering)** -> **LLM-Aware Endpoint Picker (`P2C` over queue depth + KV-cache occupancy + bounded-load prefix-hash affinity)** -> **Inference Pods (`vLLM` / `SGLang` / `Triton` / `NIM` with `/v2/health/ready`, DCGM GPU health gate, and 600s graceful drain)**.
</details>
