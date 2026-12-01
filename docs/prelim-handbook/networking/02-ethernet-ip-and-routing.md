---
id: "ph-net-02"
title: "Ethernet, IP addressing and host routing"
sidebar_label: "2. Ethernet, IP and routing"
sidebar_position: 2
description: "Frames, MAC addresses, switching, ARP, subnetting, IPv6 basics, the routing table and multi-homed hosts."
---
# Ethernet, IP addressing and host routing

> **Purpose:** Understand the packet path, the main network layers and how to isolate common connectivity and performance failures. Deep protocol and kernel tuning details remain in the full chapters.

## Interview quick pass

**Interview quick pass.** Ethernet delivers frames on a local link using MAC addresses; IP provides addressing and routing across networks. A host compares the destination with its routes, chooses the longest-prefix match, selects a source address and sends to either the destination MAC or the gateway MAC. ARP resolves IPv4 neighbours and NDP does the equivalent for IPv6. Start with `ip -br addr`, `ip route`, `ip route get <destination>`, `ip neigh` and `tcpdump`.

## 2.3 Ethernet and L2: frames, MAC addresses, switching, ARP and NDP

### 1. Ethernet in one page

![Ethernet, MAC addresses and the frame](/img/linux-prelims/62a-ethernet-mac-frame.jpg)
*Figure: Ethernet in one page, MAC addresses and the frame layout.*
Think of the cable that runs from your laptop to the wall. Ethernet was invented at Xerox PARC in the early 1970s, and you will find it on almost every link you touch, because it is now the dominant link layer. It defines physical signalling, which is how bits go onto copper, fibre or a backplane. It also defines media access control, which sets who may transmit and when, and how stations are addressed. The standard is IEEE 802.3. The 802.1 family, covering bridging, VLANs and priority flow control, sits alongside it.

### 2. MAC addresses

Imagine a mailroom where every desk has a number. Mail can only be delivered if the number is on the envelope. Every network interface needs an address that identifies it on the local wire, and that address is the MAC. A **MAC address** is 48 bits, written as six hex octets such as `52:54:00:12:34:56`. It identifies a network interface, not a host. A server with four NICs has four MAC addresses, and virtual NICs add more. The bits inside the address carry meaning, and you can read them straight off the diagram.
```text
 octet 1                       octets 1-3                    octets 4-6
 bit 0 (LSB) = I/G             OUI (assigned by IEEE)        NIC-specific (assigned by manufacturer)
   0 = individual (unicast)    bit 1 = U/L
   1 = group (multicast)         0 = universally administered (burned-in)
                                 1 = locally administered (set by software/admin)
 ff:ff:ff:ff:ff:ff  = broadcast (all ones, a group address)
 01:00:5e:xx:xx:xx  = IPv4 multicast mapping;  33:33:xx:xx:xx:xx = IPv6 multicast mapping
```
- The first three octets form the **OUI**, the organisationally unique identifier, which names the vendor. NVIDIA/Mellanox, Intel and Broadcom are examples. `ip link` shows the address, and an online OUI lookup or `/usr/share/ieee-data/oui.txt` translates it. This helps when you need to recognise a device from a captured frame or a switch MAC table. If a mystery device shows up on a port, its OUI is often the quickest clue to what it is.

### 3. The Ethernet frame

Every frame on the wire has the same layout, the way every envelope has the address in the same place. That predictability is what lets a network card make decisions in hardware while the rest of the frame is still arriving. The diagram shows the fields in order. Keep it nearby when a capture or a counter points at one field.
- The preamble and the start-of-frame delimiter (SFD) take 8 bytes. The alternating bits in the preamble let the receiver synchronise its clock, and the SFD marks where the frame begins. They are not counted in the frame size, but they still occupy the wire.

### 5. How an Ethernet switch works

![Ethernet switch, ARP/NDP and L2 on Linux](/img/linux-prelims/62b-switch-arp-l2linux.jpg)
*Figure: Switch learning and forwarding, ARP and NDP, and L2 objects on Linux.*
Picture a receptionist in a building who has never met anyone. At first they do not know which office anyone is in, but every time someone walks past, they note which door they came from. After a while they never need to ask. A **switch** works the same way. It is a bridge with many ports. It joins stations into one layer 2 segment, and it forwards each frame only to the place that frame needs to go. A switch starts with no knowledge of where hosts sit. You can watch it learn that as traffic flows.

### 10. Failure modes and diagnosis

If you are chasing a fault, the table maps each symptom to its likely cause and the first checks to run. Read each row from left to right: the symptom, the likely cause, then the checks. Most of the rows should now feel familiar, since each one is a story from an earlier section.
Use the first-checks column as your starting point for each symptom.

## 2.4 IP addressing, subnetting and CIDR (IPv4 and IPv6), with practice

### 2. IPv4 addresses and masks

![IPv4 addresses, masks, CIDR and VLSM](/img/linux-prelims/62c-ipv4-cidr-vlsm.jpg)
*Figure: IPv4 addressing, CIDR, VLSM and summarisation.*
Suppose a node reports the address 10.23.2.37, and you need to know which other hosts it can reach directly. The answer depends on the mask as much as on the address. An address on its own does not say who the neighbours are, in the same way that a house number is meaningless without the street. An IPv4 address is 32 bits, written as four decimal octets. This notation is called dotted quad, and an example is `10.23.2.37`. The address identifies an interface, not a host. It has two parts. The network prefix names the subnet, and the host part names the interface inside that subnet. The subnet mask, or prefix length, marks where the split falls. Its 1s cover the network part, and its 0s cover the host part.
```text
Address     10.23.2.37    = 00001010.00010111.00000010.00100101
Mask /24    255.255.255.0 = 11111111.11111111.11111111.00000000
Network     10.23.2.0     = address AND mask = 00001010.00010111.00000010.00000000
Broadcast   10.23.2.255   = network OR (NOT mask) = ...00000010.11111111
Hosts       10.23.2.1 - 10.23.2.254   (2^8 - 2 = 254 usable)
```

### 3. VLSM, supernetting and summarisation

Suppose one block has to serve several groups of different sizes. A rack of servers, a management network and a handful of router links do not need the same number of addresses, and giving each the same size would waste most of the block. VLSM, or variable-length subnet masks, lets you match each subnet to its need. A large group gets a large subnet, and a small group gets a small one. Follow four rules. Allocate the largest subnets first. Align each subnet at a multiple of its block size. Never let two subnets overlap. Keep contiguous free space for growth.
The diagram shows how each split leaves a remainder for the next subnet.

### 4. Special-purpose IPv4 ranges

![Special IPv4 ranges, NAT and IPv6](/img/linux-prelims/62d-special-ranges-ipv6.jpg)
*Figure: Special-purpose IPv4 ranges, NAT in brief, and IPv6 addressing.*
Some IPv4 ranges have fixed meanings, and you should recognise them on sight. When you see 169.254.x.x in a log, for example, you should immediately think "this host failed to get an address". The table lists each range with its meaning and the notes you need to use it correctly.

### 5. NAT, briefly (more in chapter 2.9)

IPv4 space ran out, so most private networks share public addresses. Think of a large office where hundreds of people all share one phone number, and the receptionist keeps track of who made which call. Private addressing combines with NAT or PAT, and many hosts then share one public address. The device rewrites addresses and ports, using a stateful translation table. Chapter 2.9 covers NAT in more depth.
Four consequences matter when you plan addresses, and each one affects a real decision. Private ranges can be reused by separate organisations, so you only need to avoid collisions where you connect them. Applications that embed IP addresses in their payloads, peer-to-peer connections and inbound connectivity need extra mechanisms. NAT hides internal addressing from outsiders, but it is not a security control. Cluster-internal traffic, such as pod-to-pod or GPU-to-GPU fabric traffic, should normally not be NATed.

### 6. IPv6

#### Why and what
IPv6 was designed in the 1990s to replace IPv4, and the main reason was simply that IPv4 ran out of room. It uses 128-bit addresses, which gives 3.4 × 10³⁸ of them. The header is simpler, and in-network fragmentation is gone. Neighbor Discovery and multicast replace ARP and broadcast, as chapter 2.3 explains. Autoconfiguration (SLAAC) is built in. End-to-end addressing returns, so NAT becomes unnecessary.

## 2.5 Routing on a host: routing tables, default gateways and forwarding

### 1. The routing decision

![Host routing: decision, table and rules](/img/linux-prelims/62f-host-routing.jpg)
*Figure: The routing decision, reading ip route, and routing tables and rules.*
Suppose a packet is about to leave your server for a remote address. Before it leaves, the kernel has to decide where it goes, much as a driver at a junction has to choose a road. Every outgoing packet a host creates, and every packet it forwards, triggers a **route lookup** in the kernel's FIB (Forwarding Information Base). The FIB is simply the kernel's table of routes, organised for fast searching. The kernel takes the destination address, and often the source address, input interface, TOS/DSCP and mark. From those it finds the next hop and the outgoing interface.

### 2. Reading the routing table

When a node cannot reach something, its routing table is the first place to look, the way you would check a map before blaming the car. You read it with `ip route show`. The commands below show the IPv4 main table, the IPv6 table, and every table on the machine.
```bash
ip route show                     # IPv4 main table (default view);  ip -4 route
ip -6 route show                  # IPv6
ip route show table all           # all tables (including local and any custom tables)
route -n ; netstat -rn            # legacy tools (net-tools): same information, older format
```
The example below comes from a GPU server with management and fabric NICs. Read each line from left to right.

### 3. Routing tables, rules and special routes

A single routing table is not enough for a server with several networks, because one list cannot express "traffic from this NIC goes this way". So Linux keeps several. Each table has a number. Names for some of them live in `/etc/iproute2/rt_tables`. Linux has up to 2^32 routing tables in total.
When you look at the `local` table, you see the addresses the kernel treats as its own. The routing policy database, managed with `ip rule`, is a prioritised list. It decides which table or tables to consult, based on source address, destination, incoming interface, TOS, fwmark, uid and so on. It is like a receptionist's checklist of which department to ask first. The default rules look like this:

### 5. Multiple interfaces: weak host model, rp_filter and asymmetric routing

Consider a server with two NICs on two subnets. A request arrives on NIC B, addressed to B's address, and the reply leaves through NIC A. That happens because Linux uses the weak host model for IPv4. In plain words, "weak host" means the machine thinks of its addresses as belonging to the whole host, not to one particular card. The kernel accepts a packet addressed to any of its local addresses, on any interface. Subject to the ARP policies in chapter 2.3, it may also answer from any interface.
Routing for replies depends only on the destination, unless policy routing says otherwise. The reply therefore follows the main table. It may leave NIC A with A's source address, or leave NIC A with B's address. The client or an intermediate firewall may drop that reply, and the host itself may drop it on input. This is asymmetric routing. The request came in one door and the answer went out a different one.

### 11. Diagnosing routing problems

When a host cannot reach a destination, you can work through the diagram from the top. Each branch names the next check you run, from the route, to the neighbour, to the packets on the wire. If your first check shows a sensible route, move on to the neighbour check. Following the order stops you from jumping to a favourite theory.
The checklist below lists the commands for these checks. They are `ip -br addr`, `ip -br link`, `ip route show table all`, `ip rule show`, `ip route get <dest> [from <src>]`, `ip neigh`, `sysctl net.ipv4.conf.all.rp_filter net.ipv4.ip_forward`, `ss -tn`, `tracepath`, `mtr -n`, `sudo tcpdump -ni any`, `nstat -z | grep -i drop`, `nft list ruleset` and `conntrack -L`.

## What to be able to explain
- Trace a request from process and DNS lookup through routing, transport and application protocol.
- Separate name-resolution, routing, firewall, transport and application-layer failures.
- Explain the first diagnostic command you would use and what evidence it provides.
- Describe how MTU, latency, packet loss and load balancing affect production workloads.
