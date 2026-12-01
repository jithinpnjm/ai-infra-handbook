---
id: "ph-net-05"
title: "Data-centre fabric, overlays and load balancing"
sidebar_label: "5. Fabric and load balancing"
sidebar_position: 5
description: "Leaf-spine design, oversubscription, failure domains, VXLAN overlays, and L4/L7 load balancing and ECMP."
---
# Data-centre fabric, overlays and load balancing

> **Purpose:** Understand the packet path, the main network layers and how to isolate common connectivity and performance failures. Deep protocol and kernel tuning details remain in the full chapters.

## Interview quick pass

**Interview quick pass.** A leaf-spine fabric gives predictable east-west paths and multiple equal-cost routes; oversubscription determines how much aggregate demand can exceed uplink capacity. Overlays such as VXLAN extend L2 segments over an L3 underlay. ECMP distributes flows across paths, while L4 load balancers distribute connections and L7 proxies route requests using application information. Understand failure domains, health checks, draining, hashing and capacity during link or node failure. Avoid assuming that a healthy link means a healthy end-to-end path.

## 2.18 Data-center topologies: Clos, leaf-spine, oversubscription, failure domains and resilience

### 2. What makes a fabric?

![Data-center fabric, leaf-spine and resilience](/img/linux-prelims/66a-fabric-leaf-spine.jpg)
*Figure: What makes a fabric, leaf-spine Clos topology, oversubscription and resilience.*
"Fabric" is overused in marketing, so it helps to pin down the useful definition. When a vendor calls a product a fabric, ask three questions, because a real fabric has three parts.

### 3. Leaf-spine (folded Clos)

Picture a team that has been given a room and a budget and told to fit as many servers into it as the switches allow. The first thing they must decide is not which brand to buy. It is the shape of the wiring, because the shape sets how many servers the room can ever hold. The leaf-spine idea answers that question with two rules that are easy to remember: every leaf reaches every spine, and no spine talks to another spine. Those two rules make the sums in the next pages come out cleanly, and the walkthrough below shows each sum in turn.
Picture a data center that needs more ports than any single switch can offer. The biggest switch you can buy has, say, a few dozen ports, and you need thousands. A Clos network solves that by building one large non-blocking switch out of stages of smaller switches. Charles Clos described the idea in 1953, for telephone switching. A data center leaf-spine is a folded Clos. "Folded" means that instead of drawing the input stage on the left and the output stage on the right, you fold the picture so that the same leaf switches serve as both.

### 10. Resilience and redundancy

Picture a training run that has been going for two days when a cable in one rack starts to fail. The link does not go down cleanly. It drops packets in bursts, comes back for a few seconds, and drops again. The job slows, the retransmissions climb, and the monitoring graph looks noisy rather than broken. This section explains why a partial failure is harder to handle than a clean one, why redundancy alone does not solve it, and what the team must measure to tell the difference.
Picture a link that fails in the middle of a training run. The link is down, but a clean outage is only the simplest outcome. Applications feel a failure in several other ways, and it helps to know them by name.

### 13. Common mistakes

Picture a design review that goes well until someone asks what happens when the single leaf in a rack fails. The room goes quiet, because the design was drawn as if no part ever broke. The mistakes below are the ones that produce that silence. Each one looks reasonable on a diagram and turns into an outage on the day something fails, so read them as a checklist to run against your own drawing before the review.
Check your design against each of the mistakes below before you show it to anyone, and note which ones your draft already avoids.

### 14. Interview angles

Interviewers use these questions to test whether you can defend a design, not just draw one. Practise answering each one in plain words, with the numbers. Say the answer out loud, because an interview answer has to sound clear when spoken.
- "Why leaf-spine? How many servers can you attach with R-port switches at 1:1?"

## 2.17 Overlays: tunnels, VXLAN, EVPN, segment routing and SD-WAN

### 1. What is a virtual network?

![Overlays, tunnels and VXLAN](/img/linux-prelims/66b-overlays-vxlan.jpg)
*Figure: Virtual networks, tunnels, and VXLAN with VNI, VTEP and MTU overhead.*
Suppose two groups of users share one physical network, and each group must stay separate from the other. Finance must not see engineering, and engineering must not see finance. You could buy more cables and more switches, or you could create separate logical paths on the same hardware. Network virtualization does the second. It builds logical topologies on top of a physical topology.

### 3. VXLAN

Picture hypervisors spread across a routed network. Each virtual machine must sit on the same Layer-2 segment as its peers, even though the network between them is routed. A virtual machine can move from one rack to another while it is running, and it expects to keep its address and its neighbours. VXLAN solves this. Virtual eXtensible LAN carries Ethernet frames over UDP, so a routed L3 network can provide L2 segments to hosts and VMs.
```text
| Outer Eth | Outer IP (VTEP src → VTEP dst) | UDP (src=hash, dst 4789) | VXLAN hdr (flags, VNI 24b) | Inner Ethernet frame | payload |
```
Read the frame from left to right. The outer headers carry the packet across the underlay, the VXLAN header carries the VNI, and the inner frame is the original Ethernet frame. It is the two-envelope picture again, with the inner envelope being a complete Ethernet frame.

### 9. Common mistakes

Picture a team that tests a new overlay with a short ping, sees replies, and declares the design ready. Two days later, a file copy stalls at the same point every time. The short ping never reached the size where the lost headers matter, so it proved nothing about the real traffic. Check the overlay with a large, don't-fragment ping and with a real transfer before you sign off, because the mistake is quiet until the packets get big.
The most common trap is forgetting the MTU tax. Tunnels look fine for small pings, then hang on real traffic. The small packets fit inside the reduced limit, and the big ones quietly do not. Non-UDP encapsulations give you no ECMP entropy if you hash only on the outer addresses. Do not treat the overlay as independent of the underlay. Monitor both.

### 10. Interview angles

Practise these questions aloud, and answer each one in your own words, as you would to a colleague. If an answer needs more than a minute, you probably have not yet found the simple version.
- "What are underlay and overlay? What happens to a packet in a tunnel hop by hop?"

### Checkpoint questions (20)

A tunnel is a virtual point-to-point link. An outer header wraps an inner packet, and the devices in between forward on the outer header alone. An overlay is a complete virtual network built from tunnels. The underlay is the physical or routed network that carries the tunnel packets. A recursive lookup happens when a headend routes an inner packet into a tunnel interface. The router then looks up the tunnel tailend's IP address, which is the VTEP address, in the underlay routing table. That lookup gives the next hop and the outgoing interface toward the tailend.
The first question is how packets are encapsulated. The wrapping has to isolate virtual traffic from the underlay, and it has to account for the MTU tax and for hash support in the ASICs and ECMP. The second question is how reachability is advertised. Tunnel headends must learn which inner MAC and IP destinations sit behind which tailend. The answer is either one integrated routing table or a separate overlay control plane or VRF. The optional third question is QoS. Inner markings, DSCP, PCP and ECN, must be copied to the outer header and mapped onto underlay queues.

## 2.20 Load balancing: L4, L7, ECMP hashing, proxies and inference traffic

### 1. What a load balancer does

![Load balancing: L4 vs L7, algorithms and health checks](/img/linux-prelims/66c-load-balancing-basics.jpg)
*Figure: What a load balancer does, algorithms, health checks and draining.*
Picture a single server that is now too busy to answer every request. Clients have been given one address, and they keep sending their requests to it. The load balancer stands between the clients and the servers, so the work is shared. Nobody has to change the address the clients use, and when a server is added or removed, the clients never notice. The rest of this section explains how that trick is done, and what it costs.

### 3. Health checks, failure handling and draining

Picture a backend that stops answering, yet its address is still in the pool. Requests keep going to it, and users see timeouts that the dashboard cannot explain. Health checks are how the balancer notices, and draining is the polite way to take a healthy backend out of service. The paragraphs below describe how each mechanism works, so you can choose the right one for each kind of failure.
A backend can stop answering yet keep its address. Without a health check, the balancer keeps sending it traffic, and users see timeouts that nobody can explain from the dashboard. Health checks come in two kinds.

### 7. TLS, client identity and L4/L7 interplay

Picture a request that arrives over TLS. It is a sealed envelope, and where the balancer opens it decides what the balancer can read, which shapes routing, WAF rules and mTLS. Three placements are available.
With TLS termination at the LB, the balancer decrypts traffic, can inspect and route it at L7, and then re-encrypts it or sends plaintext to the backends. That enables routing on headers and a WAF. With passthrough, an L4 balancer routes on SNI and keeps encryption end to end, including mTLS, but it loses L7 features. With re-encryption, traffic stays encrypted inside the data centre. Certificate management is covered in chapter 2.10.

### 8. Cloud and Kubernetes load balancing (overview)

Most teams do not build their own balancers from scratch. They rent one from a cloud provider or get one from Kubernetes. Both come with defaults you should check before you depend on them, because a default that suits a website may quietly cut an LLM stream.
Picture a team that chose a cloud load balancer because its defaults suit a website. The site serves short pages, and nothing has ever run for more than a minute. Then the team moves an LLM stream onto the same load balancer. A generation that is quiet for longer than the idle timeout gets cut, and the client sees a reset. Read the idle timeout first, because that single default decides whether your streams survive.

### 10. Troubleshooting

When a balancer misbehaves, the symptom usually points to a short list of causes. Find the row that matches what you see, then run the check in the third column.
Walk through a 502 that appears on one route after a change. Start at the row of the table that says backend timeouts shorter than the balancer. Compare the balancer's read timeout with the backend's own deadline for the same route. If the balancer gives up first, it returns the 502 while the backend is still working. Next, check the keepalive setting on both sides, because a backend that closes an idle connection the balancer still holds causes the same error. Only then change one timer, and retest the same route with the same request.

## What to be able to explain
- Trace a request from process and DNS lookup through routing, transport and application protocol.
- Separate name-resolution, routing, firewall, transport and application-layer failures.
- Explain the first diagnostic command you would use and what evidence it provides.
- Describe how MTU, latency, packet loss and load balancing affect production workloads.
