---
id: "ph-net-01"
title: "How networks work: a packet's journey and the layers"
sidebar_label: "1. Packet journey and layers"
sidebar_position: 1
description: "What happens when you curl a URL end to end, and the layered model, encapsulation and the planes of a network."
---
# How networks work: a packet's journey and the layers

> **Purpose:** Understand the packet path, the main network layers and how to isolate common connectivity and performance failures. Deep protocol and kernel tuning details remain in the full chapters.

## Interview quick pass

**Interview quick pass.** A request starts in a process, resolves a name through the host resolver, selects a route and source address, resolves the next-hop MAC with ARP/NDP, then travels through Ethernet and IP. TCP establishes a reliable byte stream; TLS authenticates and encrypts it; HTTP carries the application request. Diagnose by separating DNS, routing, L2 reachability, TCP, TLS and application latency. Start with `curl -v`, `curl -w`, `getent`, `dig`, `ip route get`, `ss` and `tcpdump`.

## 2.1 What happens when you curl a URL: a packet's journey end to end

### 1. The whole journey in one picture

![curl journey: process, URL and name resolution](/img/linux-prelims/60a-curl-journey-dns.jpg)
*Figure: The curl journey from process and URL through name resolution.*
Before we go step by step, look at the whole trip once. Think of sending a parcel to a friend in another city. You write a name on it, someone has to find the street address for that name, the local post office decides which truck takes it, the truck hands it on at depots, and at the far end somebody checks it is really for them. A network request is the same story told in milliseconds. Read the diagram from top to bottom. The numbered arrows show the order in which things happen.

### 3. Step 1: name resolution (what is the IP address?)

Right now `curl` has a name and nowhere to send anything. Computers route by numbers, which are IP addresses, and people type names. It is like having a friend's name but no street address, so the parcel cannot leave the house. The C library function `getaddrinfo()` bridges the two by turning `example.com` into one or more addresses. On a typical Linux system the lookup runs in 7 stages, in this order. Picture a person looking someone up, starting with the cheapest places to look and only then walking to the library.
Stage 1 is the C library reading `/etc/nsswitch.conf`. This file is a short rule sheet that says where to look for each kind of answer and in what order. Its `hosts:` line sets the lookup order. On older systems that line is usually `files dns`. On systemd systems it is usually `files mdns4_minimal [NOTFOUND=return] resolve [!UNAVAIL=return] dns`. In both cases, `files` comes first, so `/etc/hosts` is read before anything else.
```bash
getent hosts example.com                    # what the C library (nsswitch order) returns
getent ahosts example.com                   # all addresses with socket types, in sorted order
cat /etc/nsswitch.conf | grep ^hosts ; cat /etc/resolv.conf ; resolvectl status | head -30
resolvectl query example.com                # through systemd-resolved, shows cache/transport/source
dig example.com A +noall +answer +ttlid     # direct query, TTL visible (use @server to choose resolver)
dig example.com AAAA +short ; dig +trace example.com | head -40     # walk the hierarchy from the root
time getent hosts example.com               # first call vs repeated call: cache effect
```

### 4. Step 2: the socket, the route and the source address

![curl journey: socket, route, source address and ARP](/img/linux-prelims/60b-curl-socket-arp.jpg)
*Figure: Socket, route lookup, source address and ARP or NDP out of the NIC.*
Now `curl` has an address and wants a connection to it. Before any packet leaves the host, the kernel has to decide where it goes, in the same way a driver must pick a road before leaving the garage. Say the address is 93.184.216.34, the one you will see in the examples below. `curl` makes these two calls.

### 5. Step 3: from IP to Ethernet (ARP or NDP) and out of the NIC

Routing has picked the next hop, but the kernel still cannot build a frame. Think of the router's address as a name and the device's hardware address as the actual door the parcel is handed through. An IP packet needs a link-layer destination before it can go into an Ethernet frame. So the next hop's IP address, which is the gateway `10.0.0.1` or the destination itself when it is on the same link, must be mapped to a **MAC address**, the hardware address of that device's network card.
In IPv4 the host uses **ARP**, the Address Resolution Protocol. It shouts a question to the whole local network: broadcasts "who has 10.0.0.1? tell 10.0.0.15" to `ff:ff:ff:ff:ff:ff`, and the owner replies unicast with its MAC. The result goes into the **neighbour table**, which is a small cache so the shout does not have to be repeated for every packet. `ip neigh` displays it with the states `REACHABLE`, `STALE`, `DELAY`, `PROBE` and `FAILED`. In IPv6 the host uses **NDP**, Neighbor Discovery. It sends a neighbour solicitation to a solicited-node multicast address, and the owner answers with a neighbour advertisement.

### 6. Step 4: the switch, the router, NAT and the Internet

![curl journey: switch, router, NAT and TCP establishment](/img/linux-prelims/60c-curl-switch-router-nat-tcp.jpg)
*Figure: Switch, router, NAT and the TCP handshake on the way out.*
Suppose your frame reaches the first switch in the rack. What happens to it? A **switch** works at layer 2 and receives the frame on a port. It **learns** that the source MAC lives on that port and records it in the MAC address table, the way a receptionist writes down which desk each visitor came from. It then forwards the frame to the port where the destination MAC was learned. If the destination is unknown or broadcast, it **floods** the frame to every port except the one it came in on. For plain L2 switching, the switch ignores IP addresses. What it does define is the **broadcast domain**, the set of machines that hear each other's shouts. ARP broadcasts reach every host in the VLAN or subnet, which chapters 2.3 and 2.11 cover.

## 2.2 How networks work: layers, encapsulation, the TCP/IP model

### 1. Two ways to build a network

![Circuit vs packet switching and the four jobs of a protocol](/img/linux-prelims/61a-two-ways-protocol-jobs.jpg)
*Figure: Two ways to build a network and what every protocol must do.*
Suppose you need to send a file to a server on the other side of the country. The network has to decide how to carry your bytes, and that decision shapes everything else in this chapter. Compare two ways of moving a crowd of people across a city. You could book a whole train for them, which nobody else may use, or you could let everyone take buses that share the same roads. There are two basic designs in networks as well. One reserves a path before any data moves. The other chops the data into pieces and lets those pieces share the wires.

### 2. The four jobs of a protocol

When a transfer stalls or a connection breaks, you need to know what each protocol in the path is supposed to do. Every protocol that carries data does some combination of four things. Once you know the four, you can ask the same questions about any protocol, including ones you have never seen before. Read the four jobs slowly, because the rest of the chapter keeps coming back to them.
1. Transport moves bits from one place to another. It also translates between data formats and addresses the endpoints.

### 3. Layered models

![Layered models and encapsulation](/img/linux-prelims/61b-layered-models-encapsulation.jpg)
*Figure: OSI and TCP/IP layers, and how headers wrap and unwrap.*
A web page loads slowly, and you need to know which part of the stack to blame. A protocol stack model gives you the map. It groups protocols by purpose and shows how the pieces fit together. Each layer talks to the layer above and below it through a well-defined interface. For example, the socket API sits between the application and the transport. Each layer also talks to its peer layer on the other machine, using a protocol. So every message has two directions of conversation at once, one up and down inside a machine, and one across to the matching layer on the far machine.

### 4. Encapsulation and decapsulation

Think about one HTTP request leaving your laptop. The request text is not sent as it is. Picture writing a letter, putting it in an envelope, putting that envelope in a courier bag and putting the bag in a van. Each layer adds its own header on the way down. When an application sends data, each layer wraps what it receives from above in its own header, and sometimes a trailer. It then passes the larger unit down. This is encapsulation. On the receiving side, each layer strips its header and hands the payload up. That reverse step is decapsulation, like unpacking the van, then the bag, then the envelope.
The headers are small, but they add up, and you will use these numbers constantly. A typical Ethernet header is 14 B, and an 802.1Q VLAN tag adds 4 B more. The FCS adds 4 B at the end of the frame. An IPv4 header is 20 B, while an IPv6 header is 40 B. A TCP header is 20 B, and it can grow to 60 B with options. Timestamps add 12 B of that. A UDP header is 8 B.

### 7. Where the layers live: Linux and AI fabrics

![Where layers live on Linux and AI fabrics, and labelling a capture](/img/linux-prelims/61c-layers-live-capture.jpg)
*Figure: Where each layer lives in Linux and AI fabrics, and how to label a capture.*
Suppose a packet from your training job disappears somewhere between an application and the NIC. You need to know which layer to inspect first, and in what order the packet passes through the software that handles it. The Linux stack and the AI fabric tables below show where each layer lives.
```bash
ip -d link show                          # device types: bridge, bond, vlan, veth, vxlan, tun ...
ip -s link show dev eth0                 # RX/TX counters, errors, drops (L1/L2 health)
ss -s ; ss -tanp | head                  # sockets (L4) per state and process
nstat -az | egrep 'TcpRetrans|IpInDiscards|UdpInErrors'      # protocol counters
tc qdisc show ; tc -s qdisc show dev eth0                      # queueing discipline and drops
sudo nft list ruleset | head -50 ; sudo conntrack -L | head    # filtering and NAT state
sudo bpftool net list 2>/dev/null | head                       # XDP / tc eBPF programs
```

## What to be able to explain
- Trace a request from process and DNS lookup through routing, transport and application protocol.
- Separate name-resolution, routing, firewall, transport and application-layer failures.
- Explain the first diagnostic command you would use and what evidence it provides.
- Describe how MTU, latency, packet loss and load balancing affect production workloads.
