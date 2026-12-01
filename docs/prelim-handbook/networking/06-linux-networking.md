---
id: "ph-net-06"
title: "Linux networking in practice"
sidebar_label: "6. Linux networking"
sidebar_position: 6
description: "Inspecting interfaces and counters, netfilter and conntrack, policy routing, bonding, MTU and tuning, namespaces and container networking, tcpdump."
---
# Linux networking in practice

> **Purpose:** Understand the packet path, the main network layers and how to isolate common connectivity and performance failures. Deep protocol and kernel tuning details remain in the full chapters.

## Interview quick pass

**Interview quick pass.** Linux networking is a kernel packet path: NIC/driver, queues, interface, routing, netfilter/conntrack, socket and application. Use `ip` to inspect links, addresses and routes; `ss` for sockets; `ethtool` and counters for NIC health; `nft`/iptables and conntrack for filtering/NAT; and `tcpdump` to prove where packets arrive or disappear. Namespaces, veth pairs and bridges form the basis of container networking. Do not tune rings, queues, offloads or TCP sysctls until measurements identify the bottleneck.

## 2.22 Linux networking I: inspecting state with ip, ss, counters and the observability toolkit

### 1. The kernel's view: network interfaces

![Linux network inspection: interfaces, ip and persistent config](/img/linux-prelims/67a-linux-ip-config.jpg)
*Figure: Interfaces, the ip command family, and persistent configuration managers.*
Picture a GPU server that loses its network in the middle of a training run. The job log shows a timeout, and the other nodes are waiting. The first question is always the same: is the interface even there? This section gives you the model that answers it, starting from the kernel's view of an interface rather than from the cable.

### 2. The `ip` command family

Suppose a server has lost connectivity, and you need to see what the kernel thinks is configured. The `ip` command from the iproute2 package is where you start. It replaced `ifconfig`, `route`, `arp` and `netstat -r`. It talks to the kernel over netlink, which is the kernel's channel for configuration messages, and it handles IPv4, IPv6 and every virtual device type.
The commands below cover the views you will use most. The `-br` flag prints one line per interface, `-c` adds colour, and `-j` prints JSON for scripts.
```

Picture a job that reports its interface as up, while the training nodes cannot reach it. An engineer runs `ip -br addr` and sees the name, the state and an address, and the job still fails. The brief view is a good first filter, because it answers whether the interface exists and holds the expected address. The full view, shown next, answers whether the link has carrier, which MTU it uses, and where each address came from. Work through the two views in that order, so the cheap check settles the easy cases before you read the detail.

Read the `ip addr` output from top to bottom. The first line describes the link, and the indented lines describe its addresses.

```text

### 4. Sockets: how processes use the network

![Sockets, counters and a troubleshooting checklist](/img/linux-prelims/67b-sockets-counters-checklist.jpg)
*Figure: ss and socket queues, where packets disappear, and top-down and bottom-up checklists.*
Picture a web server handling thousands of clients at the same time, each with its own conversation. The server cannot hold every conversation in its head at once, and it cannot start a new server for every client. Sockets are the handles that let one process keep many conversations open together. The section explains how a server uses them, and what the kernel keeps for it.

### 5. Counters: where packets disappear

Many network problems are packets that never arrived, or that arrived late. Nobody sees the packet vanish, so you need the evidence it leaves behind. Counters tell you which layer lost it. The diagram follows a received packet from the wire up to the application, and it marks where each layer records its drops.
The table lists the tools that read those counters. Start with the tool closest to the symptom you see.

### 8. Putting it together: a top-down and bottom-up checklist

Work from the symptom inward. When a service is unreachable, you can start at the application and move down toward the wire. Or you can start at the hardware and move up toward the application. Both directions end at the same place, and the table at the end maps common symptoms to their first checks.
**Picture a monitoring alert that says the batch job cannot reach a service, while the same service works from an engineer's laptop. The laptop test proves that the service runs, so the team starts at the top of the checklist and moves down one question at a time. The job's logs show a timeout rather than a refusal, which already rules out a closed port. The next questions are about DNS, the route the job takes, and the firewall. The list is long, but each answer removes a whole group of causes.

## 2.23 Linux networking II: netfilter, nftables, conntrack and NAT

### 1. Netfilter architecture

![Netfilter architecture and conntrack](/img/linux-prelims/67c-netfilter-conntrack.jpg)
*Figure: Netfilter hooks, chains and tables, and connection tracking.*
Suppose a packet arrives at a server and vanishes without an error. To find out where it went, you need to know where the kernel inspects packets. Netfilter is the framework that provides those inspection points, called hooks. Think of them as checkpoints along a corridor. Subsystems such as iptables, nftables, conntrack, NAT, IPVS, SELinux secmark and bridge filters register handlers on a hook, each with a priority. The kernel calls the handlers in order, and each one returns a verdict: accept, drop, queue to userspace, stolen, or repeat/continue. `iptables` and `nftables` are user-space front ends to different kernel implementations of rule evaluation.
```

Start with a default drop policy and add explicit accepts. Accept loopback and established or related traffic early, because most packets belong to flows that already exist. Drop packets in the invalid state. Never block the ICMP and ICMPv6 types that PMTUD and neighbour discovery need (chapter 2.7). Limit and log your drops, and keep the management allow-list in a named set that configuration management owns.

Test every change with `nft -c -f` first, and keep a second session open. When you edit a remote firewall, add a safety timer, such as `sleep 60 && nft flush ruleset &` or `at`, so that a lockout clears itself.

### 2. Connection tracking (conntrack)

If you run Kubernetes or a NAT gateway, you will eventually read this table. Conntrack is the kernel's table of active flows. It lets netfilter make stateful decisions, and it lets NAT translate replies back to the right client. A bank teller who remembers that you just asked to withdraw money can answer "yes, I was expecting you" when you return, and a conntrack table works the same way for packets. The module is `nf_conntrack`. Each entry stores the original tuple, which is the source, destination, protocol and ports as they arrived. A tuple is simply the set of values that identifies one flow. Each entry also stores the reply tuple, which shows how the reply looks after NAT, along with a state, a timeout, a mark, a zone and counters. Conntrack is required for stateful filtering with `ct state`, for NAT, for kube-proxy in iptables mode, for Docker published ports and for many helpers.
#### States

### 3. NAT in practice

![NAT, Kubernetes hosts, firewall design and netfilter debugging](/img/linux-prelims/67d-nat-k8s-firewall-debug.jpg)
*Figure: NAT in practice, kube-proxy, firewall strategies and debugging netfilter.*
Consider a team that changes a NAT rule in the morning and sees no effect on connections already open. The change is correct. It applies only to new flows, because the mapping for each open flow was written into conntrack when that flow began. Once you know that, NAT stops being magic. It becomes a set of decisions taken at the start of each flow and remembered afterwards, and that memory is why the sections below worry so much about ports and tables.

### 4. Container and Kubernetes hosts

Picture a host where three different tools all believe they own the firewall. The container runtime wrote its rules first, the cluster's proxy added thousands more, and the administrator added a few of their own. A packet now passes through all of them, and the order is not obvious from any one file. This section explains which tool writes which chain, and how to read the combined result without breaking the parts that the other tools depend on.
Container hosts are where most surprises happen, because the runtime writes firewall rules that you did not. You install a firewall, test it, and later find that a port you never opened is reachable. Docker creates the `docker0` bridge. It adds a `DOCKER` nat chain for DNAT of published ports, and a `DOCKER-USER` chain for your own rules, which is evaluated first in FORWARD. It also adds `DOCKER-ISOLATION-*` chains and a masquerade rule for the bridge subnet. Docker sets the FORWARD policy to DROP and enables `ip_forward`. Because Docker inserts its rules ahead of them, it bypasses ufw and firewalld rules for published ports. Put restrictions in `DOCKER-USER`, or bind published ports to a specific address, such as `-p 127.0.0.1:8080:80`. Check the result with `iptables -t nat -S DOCKER`.

### 5. Firewall design strategies

Imagine a team that has grown its firewall one emergency rule at a time for five years. Nobody knows why half the rules exist, and every change feels risky. The strategies below are the habits that stop that growth. They ask you to design the zones first, decide the policy, keep the rules in version control, and test every change on a copy. The practice is slower in the first week and far faster in the second year.
A firewall is easiest to keep safe when it is designed, not accumulated. Start with the policy. Deny inbound and forwarded traffic by default, then allow only the services you need, from the sources that need them. On sensitive hosts, allow outbound traffic selectively too. GPU nodes, for example, need egress allow-lists for package mirrors, registries, NTP, DNS and monitoring.

## 2.24 Linux networking III: policy routing, VRF, bonding, MTU, NIC and stack tuning

### 1. Policy routing

![Policy routing, VRF, bonding and MTU design](/img/linux-prelims/67e-policy-routing-bonding-mtu.jpg)
*Figure: Policy routing and VRF, bonding operations, and MTU design.*
Picture a house with two front doors, one on a quiet lane and one on a main road. A visitor who rings the main-road bell should be sent home along the main road, not the lane. A server with two network cards is in the same position. A reply has to leave by the card the request arrived on, and the normal routing table, which looks only at the destination, cannot remember which door the visitor used. Policy routing adds that memory. The rest of this section shows how to write it down.
```bash
ip rule show
# 0:      from all lookup local
# 32766:  from all lookup main
# 32767:  from all lookup default
cat /etc/iproute2/rt_tables              # name ↔ number map for tables (255 local, 254 main, 253 default) ; add your own
```

### 3. Bonding operations

Picture two network cables tied together so that they behave like one thicker cable. Traffic flows along both cables, and if one breaks, the other keeps the link alive. That is a bond. The operating questions are practical ones. Are both cables really in the same bundle? Does the switch on the far end agree? Does one busy flow stay on one cable, or does it spread? The walkthrough below asks those questions in order, so that a bond that looks healthy is also a bond that is working.
How do you know a bond is really working? A bond can show "up" and still use only one of its links, or hold two links that are bundled to different partners. Mode choices and hashing are covered in chapter 2.12. This section covers the operational view: what to read on the host, what to test, and what to confirm on the switch.

### 4. MTU design

Imagine a team whose small requests work perfectly, while every large download hangs. A ping of ordinary size gets an answer, and the application log shows nothing unusual. The usual culprit is a link on the path that accepts smaller packets than the others, so a large packet that cannot fit is quietly dropped. MTU design is the discipline of agreeing on one size everywhere, and checking that agreement with a test that refuses to fragment. The sections below explain how to set the size and how to prove it.
How large can a packet be on this network, and does every device agree? The MTU is a deliberate property of each network. Every device on a layer-2 segment has to agree on it, including hosts, switch ports, VLAN interfaces, bonds, bridges, virtual switches and overlays. One device with a smaller value is enough to cause trouble, because the large packet either gets dropped or has to be split.

### 5. The packet path and where to tune it

![Linux packet path and TCP/IP stack tuning](/img/linux-prelims/67f-packet-path-stack-tuning.jpg)
*Figure: The packet path, stack tuning, a safe tuning method and scenarios.*
Picture a 100G link that moves only 25G for one transfer, while other transfers on the same host run at full speed. The link is not the problem. The packet passes through a long chain of queues and cores, and one stage in that chain has a narrow limit for this flow. The diagram that follows shows the chain. Each stage can be tuned on its own, and each stage can be the one that caps the flow. Walk the path from the wire inwards, the way a packet does, and ask at every stage whether it is the narrow point.

### 9. Scenarios

Read each scenario below as a short story. The story starts with a symptom that a user or a dashboard reports, and then it walks through what the engineer checks, in the order they check it. Try to guess the cause before reading the rest of each story. The guess is good practice, and when it is wrong, the reason it was wrong is usually the most useful lesson.
Each scenario below starts with a symptom you might see on a live host. It then tells you what to check and how to fix it. Read the symptom, guess the cause, and only then read on.

## 2.25 Linux networking IV: namespaces, veth, bridges and container networking

### 1. Network namespaces

![Container networking: namespaces, veth, bridges, CNI and Kubernetes pods](/img/linux-prelims/67g-container-networking.jpg)
*Figure: Network namespaces, building container networking by hand, CNI and Kubernetes pod networking.*
Suppose two containers on one host both want to serve on port 8080. You can run both, because each container has its own port space. That isolation comes from the network namespace, a mechanism you need to understand before anything else in this chapter.

### 2. Building container networking by hand

Picture a host with two containers that each believe they are alone on the network. Each has its own address, its own routes and its own ports. The host has to connect them, let them reach the outside, and let the outside reach one chosen port. Container runtimes do this quietly, so people rarely see the parts. Building it once by hand shows you the parts, and after that a CNI plugin or Docker's network driver is just a script you have already run.
Container networking is nothing more than the primitives from the last section, assembled by software. You learn what the software does by building the same thing yourself, once, with plain commands. After that, a CNI plugin or Docker's network driver reads as a long script that you have already run.
```bash
# macvlan: container directly on the LAN (bridge mode among macvlans on the same parent)
sudo ip link add mv0 link eth0 type macvlan mode bridge ; sudo ip link set mv0 netns c1
sudo ip -n c1 addr add 192.168.1.60/24 dev mv0 ; sudo ip -n c1 link set mv0 up
# ipvlan L3: shared MAC, routed
sudo ip link add ipv0 link eth0 type ipvlan mode l3 ; sudo ip link set ipv0 netns c2
```

### 4. CNI: the Container Network Interface

Kubernetes does not use the CNM of Docker. It uses CNI, a simpler specification that came from CoreOS and now belongs to the CNCF. A CNI **plugin** is an executable. You give it a JSON network configuration and some environment variables that describe the container, and it configures networking for that container. CNI needs no daemon, and it is cross-platform. The whole contract fits in one sentence: when a container starts, the runtime runs the plugin once with the word ADD, and when the container ends, it runs it once with DEL.
#### How it works

### 5. Kubernetes pod networking walkthrough

The walkthrough follows a packet in four situations: the same node, different nodes, out to a service or the Internet, and host networking. In each case the question is the same, which is what the packet looks like on every wire it crosses.
#### Same node, bridge-based CNI (e.g. bridge/Flannel host-gw)

### 7. Debugging container networking

Picture an on-call engineer at night with a pod that cannot reach its peer. The fastest route to the answer is to stop guessing and to walk the path, one hop at a time, with the same checks each time. The checklist below does that. The commands run in the pod's namespace, not on the host, so they show the view the pod actually has.
Picture pod A that cannot reach pod B. Both pods report healthy, and both have an address. Someone suggests restarting the pods. This section offers a better habit. You find the namespace of the pod from the node, walk the path one hop at a time, and check each hop before moving on. Each check removes one layer from the suspect list, so the search narrows with every step.

## 2.26 Packet capture from scratch: tcpdump, tshark, Wireshark and BPF-based tracing

### 1. How packet capture works

![Packet capture: tcpdump, BPF filters and capture-driven troubleshooting](/img/linux-prelims/67h-packet-capture.jpg)
*Figure: How capture works, tcpdump usage, and a capture-driven troubleshooting workflow.*
Picture a server that sends a reply, and the client says it never arrived. Before you blame the network, you need to know whether the packet ever left the machine, and exactly where a tool could have seen it. A capture is a camera that watches one point on the path. This section explains what the camera sees, what it does not see, and why two cameras on the same path can disagree. Once you know the camera's position, its footage becomes evidence you can trust.

### 2. tcpdump

You can run `tcpdump` on the host where the problem shows up. The commands below cover the common cases, from listing interfaces to rotating files. Each line keeps the flags you need and a short note on what it does.
Picture an on-call engineer on a GPU node at two in the morning. The job on that node has stopped sending heartbeats, and the engineer has only a shell. Everything that follows is what that engineer would type, starting with the smallest command that proves whether a packet arrives at all.
```bash
sudo tcpdump tcp
sudo tcpdump udp or port 80 or port 443
```

### 7. A capture-driven troubleshooting workflow

Picture an intermittent reset that happens on a connection between two services. Nobody can reproduce it on demand, and the logs say only that the peer closed the connection. A capture is the right tool, but only if you set it up before the next reset and know what question it must answer. The workflow below is the order of work that turns a vague complaint into a question a capture can answer.
Walk through the setup for this kind of fault. You put a ring buffer on the client and another on the server, and each one stops when a reset appears, so the packets from before the reset are kept. The next time the reset fires, both files hold the moments before it. Opening the two files together shows whether the reset started on the client, on the server, or on a middlebox between them.

### 9. Common mistakes

Imagine an engineer who runs `tcpdump` live over an SSH session to a busy node. Within seconds the terminal fills with lines, and each line is a new SSH packet that the capture then records and prints again. Nothing is broken on the node, but the capture is useless, and the session slows down. That is the feedback loop the next paragraph describes, and it is the most common self-inflicted problem with live captures.
The first group concerns the command itself. Running `tcpdump` live over SSH without excluding the SSH port creates a feedback loop, because every packet you print is carried over the connection that you are watching, and that produces more packets to print. Name resolution left on is a mistake too. Heavy bpftrace probes, such as a per-packet printf, can hurt a busy production host.

### 10. Interview angles

Each question below comes from the chapter. Use them to check whether you can explain the material out loud. Each one tests a different part of it, from how a filter runs in the kernel to how you would capture RoCE traffic.
- "How does `tcpdump` work? What's a BPF filter and where does it run?"

## What to be able to explain
- Trace a request from process and DNS lookup through routing, transport and application protocol.
- Separate name-resolution, routing, firewall, transport and application-layer failures.
- Explain the first diagnostic command you would use and what evidence it provides.
- Describe how MTU, latency, packet loss and load balancing affect production workloads.
