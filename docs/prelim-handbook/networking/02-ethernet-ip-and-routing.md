---
id: "ph-net-02"
title: "Ethernet, IP addressing and host routing"
sidebar_label: "2. Ethernet, IP and routing"
sidebar_position: 2
description: "Frames, MAC addresses, switching, ARP, subnetting, IPv6 basics, the routing table and multi-homed hosts."
---

# Ethernet, IP addressing and host routing

## 2.3 Ethernet and L2: frames, MAC addresses, switching, ARP and NDP

### 1. Ethernet in one page

![Ethernet, MAC addresses and the frame](/img/linux-prelims/62a-ethernet-mac-frame.jpg)

*Figure: Ethernet in one page, MAC addresses and the frame layout.*

Think of the cable that runs from your laptop to the wall. Ethernet was invented at Xerox PARC in the early 1970s, and you will find it on almost every link you touch, because it is now the dominant link layer. It defines physical signalling, which is how bits go onto copper, fibre or a backplane. It also defines media access control, which sets who may transmit and when, and how stations are addressed. The standard is IEEE 802.3. The 802.1 family, covering bridging, VLANs and priority flow control, sits alongside it.

**Shared medium and CSMA/CD.** In the original design, every host shared one cable. Whatever one host sent, every other host heard, much like a conversation in an open room. To keep that from turning into chaos, stations used CSMA/CD, which stands for Carrier Sense Multiple Access with Collision Detection. People in a room avoid talking over each other by listening first, and a station does the same: it transmits only when the wire is idle. If two stations transmit at once, their signals collide. Each one notices the collision by listening to its own transmission, then sends a jam signal long enough for everyone to notice. Both then wait a random back-off time, called binary exponential back-off, before they retry. The randomness matters, because two people who both pause for exactly one second will just interrupt each other again. That is why the minimum frame size is 64 bytes. A sender must still be transmitting when a collision from the far end of the cable reaches it.

Today's networks do not share a medium. Each host has its own link to a switch port, like a private phone line instead of a party line. Transmit and receive use separate wire pairs, or separate fibres or lanes, so both ends can send at the same time. This is full duplex, and there is no collision and no CSMA/CD. Half duplex, where the link must still arbitrate, survives only as a misconfiguration. A duplex mismatch, where one side auto-negotiated half and the other was forced to full, causes late collisions, CRC errors and terrible throughput. The shared medium lives on as the broadcast domain, the set of ports that receive each other's broadcasts.

In the four-function vocabulary of chapter 2.2, Ethernet provides transport of frames between stations on one link or switched segment. It multiplexes traffic by MAC address, EtherType and VLAN tag. It detects errors with a 32-bit CRC, and high-speed PHYs add forward error correction. It can also apply flow control, using PAUSE frames and priority-based PFC frames. A frame with a bad FCS is silently discarded, and there is no retransmission at this layer. In other words, Ethernet notices damage but does not repair it. Reliability and end-to-end flow control are left to higher layers, such as TCP, or to the lossless-fabric engineering of RDMA networks.

When you troubleshoot an Ethernet link, ask first whether it is switched and full duplex. If it is, you have no collision to chase, and you can put the old collision stories aside.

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
- The least significant bit of the first octet is the I/G bit. A 0 means unicast, and a 1 means multicast or broadcast. The next bit is the U/L bit. A 1 means the address was assigned locally. Virtual NICs made by hypervisors, container runtimes and software usually carry locally administered MACs. Examples are `02:`, `52:54:00` for QEMU/KVM, `02:42:` for Docker and `fa:16:3e` for OpenStack.
- The 46 usable bits give about 7×10¹³ unicast addresses. EUI-64 is a 64-bit format used for IPv6 interface identifiers and by some link types.
- A MAC address only has meaning on one link or broadcast domain. Routers rewrite it at every hop (chapter 2.1). Uniqueness is strictly required only within that domain, but manufacturers assign globally unique addresses anyway. Duplicates appear after careless cloning of VMs or NICs, or after manual assignment. They cause intermittent connectivity and **MAC flapping**, where a switch keeps relearning the same MAC on different ports.
- A NIC accepts frames addressed to its own MAC, to broadcast, and to multicast groups it has joined. It does this with a small hardware filter table. **Promiscuous mode** copies everything. Routers, bridges and packet monitors such as `tcpdump` use it, at a CPU cost.

The commands below show the address from the host side, which is the easiest place to begin, since you can compare what the machine reports with what a switch or a capture shows.

```bash
ip -br link                                  # interface names, state, MACs
ip link show dev eth0                        # flags: BROADCAST,MULTICAST,UP,LOWER_UP ; link/ether MAC ; mtu
cat /sys/class/net/eth0/address ; cat /sys/class/net/eth0/addr_assign_type    # 0 = permanent, 3 = set by user
sudo ip link set dev eth0 address 02:00:00:aa:bb:cc      # change MAC (interface must usually be down)
ip maddr show dev eth0                       # multicast MAC filters joined
sudo ip link set dev eth0 promisc on         # (tcpdump does this for you)
```

Before you clone a VM or a NIC, check its MAC address, because a duplicate is the usual cause of MAC flapping. Two desks with the same number make the mail carrier shuttle back and forth between them.

### 3. The Ethernet frame

Every frame on the wire has the same layout, the way every envelope has the address in the same place. That predictability is what lets a network card make decisions in hardware while the rest of the frame is still arriving. The diagram shows the fields in order. Keep it nearby when a capture or a counter points at one field.

```text
  7 B        1 B   6 B        6 B        [4 B]            2 B          46-1500 B      4 B
+----------+-----+----------+----------+----------------+-----------+------------------+------+ ...12 B idle
| Preamble | SFD | Dest MAC | Src MAC  | 802.1Q tag     | EtherType | Payload (+pad)   | FCS  | (inter-frame gap)
|  10101010| 0xAB|          |          | (TPID 0x8100,  | or length |                  |CRC-32|
|  ...     |     |          |          |  PCP,DEI,VID)  |           |                  |      |
+----------+-----+----------+----------+----------------+-----------+------------------+------+
            <-------------------- Ethernet frame: 64 to 1518 B (1522 B with VLAN tag) ------------------->
```

- The preamble and the start-of-frame delimiter (SFD) take 8 bytes. The alternating bits in the preamble let the receiver synchronise its clock, and the SFD marks where the frame begins. They are not counted in the frame size, but they still occupy the wire.
- The destination MAC arrives before anything else. That lets the NIC decide straight away whether to keep copying the frame into memory. It is like a receptionist who glances at the name on each envelope and bins the ones that are not for the building before opening anything.
- The EtherType, at 0x0600 and above, names the protocol in the payload. 0x0800 is IPv4, 0x0806 is ARP, 0x86DD is IPv6 and 0x8100 is a VLAN tag. 0x88A8 is QinQ, 0x8847 is MPLS, 0x88CC is LLDP and 0x8808 is MAC control, which carries PAUSE and PFC. 0x8915 is RoCE v1. Values below 1536 are an 802.3 length instead.
- In standard frames the payload is 46 to 1500 bytes, padded up to 46 when it is shorter. The minimum frame is therefore 64 bytes: a 14-byte header, 46 bytes of payload and a 4-byte FCS. The maximum is 1518 bytes, or 1522 with one VLAN tag. The MTU, 1500, is the largest payload you can send. Jumbo frames extend this, commonly to 9000 or 9216 bytes, but only if every device on the path agrees.
- The FCS is a CRC-32 over the frame. A CRC is a short check value computed from the data, so the receiver can tell whether any bits changed on the way. If the check fails, the frame is dropped and an error counter goes up, such as `rx_crc_errors` or `FCS errors`. At 25G and above, link-level FEC corrects many errors before the CRC sees them. So rising uncorrected FEC codewords or CRC errors point to a bad cable, a dirty or failing optic, or a marginal signal.
- Between frames sits an idle gap of 12 byte times, or 96 bit times. Add the preamble and that is the 20-byte per-frame cost from chapter 2.2. A 64-byte frame therefore occupies 84 byte times on the wire. At 100 Gb/s, that caps the link at 148.8 Mpps.

The first command shows what a frame looks like, and the second shows whether the NIC is counting errors or drops. Use them together: the frame tells you what is being sent, and the counters tell you what is going wrong.

```bash
sudo tcpdump -nn -e -XX -c 3 -i eth0                # MACs + EtherType + raw hex; FCS and preamble are stripped by the NIC
ethtool -S eth0 | egrep -i 'crc|fcs|err|drop|pause|pfc'     # driver/NIC counters; names differ by NIC (mlx5: rx_crc_errors_phy, rx_symbol_err_phy)
ethtool -m eth0                                     # transceiver module info (DOM): vendor, part, temperature, Tx/Rx optical power
```

### 5. How an Ethernet switch works

![Ethernet switch, ARP/NDP and L2 on Linux](/img/linux-prelims/62b-switch-arp-l2linux.jpg)

*Figure: Switch learning and forwarding, ARP and NDP, and L2 objects on Linux.*

Picture a receptionist in a building who has never met anyone. At first they do not know which office anyone is in, but every time someone walks past, they note which door they came from. After a while they never need to ask. A **switch** works the same way. It is a bridge with many ports. It joins stations into one layer 2 segment, and it forwards each frame only to the place that frame needs to go. A switch starts with no knowledge of where hosts sit. You can watch it learn that as traffic flows.

#### Learning, forwarding and flooding

The switch keeps a **MAC address table**, also called the forwarding database (FDB) or CAM table. Each entry maps a VLAN and a MAC address to a port. Each entry also has an age timer, commonly 300 s. If a host goes silent for that long, the switch forgets it, which keeps the table from filling with machines that left.

When a frame arrives on port *P*, the switch does two things. First it learns: it records the source MAC against *P* and refreshes the timer. No control protocol is needed, so the table builds itself. Then it forwards by looking up the destination MAC. There are four possible outcomes.

- If the destination is on a different port, the switch sends the frame out that port only. This is selective forwarding.
- If the destination is on the port the frame came in on, the switch discards it. Both stations sit on the same segment, so the frame has no work to do.
- If the destination is unknown unicast, broadcast or unfiltered multicast, the switch floods the frame to every other port in the VLAN.
- Frames addressed to the switch's own MAC, such as management traffic, go to its control plane.

Read the diagram from top to bottom, and you will see the first frame flood, because the switch has never seen host B. B's reply teaches the switch where B is, so the next frames go to one port only. In the first frame, the switch learns where A is. In the reply, it learns where B is. From then on the conversation is private.

Flooding has three consequences, and each shapes how large you can build a flat network. Switching gives every port its own collision domain, but the broadcast domain still spans the whole VLAN, since broadcasts and unknown unicast get flooded. The MAC table is also a finite resource, holding thousands to hundreds of thousands of entries. A MAC flood attack, or a large layer 2 domain full of VMs and containers, can overflow it and force flooding.

When a host moves, the switch relearns its location from the next frame that arrives on the new port. A VM migration, a failover with a virtual MAC or a replaced NIC all cause this. A gratuitous ARP helps by announcing the move at once.

A loop in the topology is the most dangerous case, and it is the one that wakes people at night. Two switches joined by two cables with no spanning tree, or a pair of NICs bridged by accident, make floods circulate forever. Ethernet frames carry no TTL, so broadcasts multiply and saturate links and CPUs within seconds. Imagine a rumour that every listener repeats to everyone else, with no way to expire. This is a broadcast storm, and the MAC table flaps between ports as well. Spanning tree (chapter 2.11), loop-free designs with L3 to the rack (chapter 2.18), storm control and careful cabling prevent it.

```bash
bridge fdb show br0                        # Linux bridge MAC table (and: bridge -s fdb)
bridge link show ; bridge vlan show        # port states, VLAN membership
# Show a vendor switch table equivalent (CLI differs): "show mac address-table", "show mac-address-table dynamic", "net show bridge macs" (Cumulus)
```

If you build any design with two paths between switches, it needs spanning tree, a loop-free design or storm control before it goes live.

#### Switching versus routing (L2 versus L3)

Switching forwards on the destination MAC and leaves the frame unchanged. Routing strips the L2 header, looks up the destination IP in a forwarding table, decrements the TTL and builds a new L2 header for the next hop. In the postal picture, a switch moves the letter between desks in one office, while a router re-addresses it for the next building. You route rather than switch for three reasons. Routing connects dissimilar link types. It limits state, because L2 tables grow with every host while IP prefixes aggregate. It also contains broadcast domains, since routers do not forward broadcasts. Most data-centre switches are really L3 switches, meaning routers with Ethernet ports. Modern fabrics push routing down to the top-of-rack switch to avoid large L2 domains (chapters 2.16, 2.18).

For a large fabric, decide early whether routing to the rack keeps your broadcast domains small enough.

### 6. Mapping between layers: ARP and Neighbor Discovery

Your program says "send this to 203.0.113.12", but the wire understands only MAC addresses. Hosts address packets with IP addresses but send frames with MAC addresses, so something has to translate between the two. This is interlayer discovery, which maps an identifier at one layer to one at another. There are four patterns. The first uses well-known or manually configured mappings, such as the port numbers in `/etc/services`. The second uses a mapping database with a query protocol: DNS for names, and DHCP for assignment. The third advertises the mapping directly between peers, as ARP and IPv6 Neighbor Discovery do. The fourth calculates one identifier from the other, as an IPv6 link-local address derived from a MAC does, or as SLAAC does. This section covers the third and fourth patterns, at the boundary of layers 2 and 3. DNS and DHCP come in chapters 2.8 and 2.9.

#### The default gateway problem

Before your host sends anything, it has to decide whether the destination is on the same wire. This is the first decision, and everything else depends on it. It ANDs its own address and the destination with its subnet mask. If the two results match, the destination is on-link, and the host ARPs for the destination itself. If they differ, the host sends the frame to the default gateway's MAC address.

A wrong mask causes trouble in either direction, because the host's picture of "who is on my street" is wrong. If the mask is too wide, the host treats off-link addresses as on-link and ARPs for them. Nobody answers, so you get "no route to host". If the mask is too narrow, on-link traffic goes to the router instead. That still works, but it is inefficient, and it may trigger ICMP redirects.

#### IPv4 ARP (Address Resolution Protocol)

An ARP request is an Ethernet broadcast. It asks a question to the whole room: "who has 203.0.113.12? tell 203.0.113.10". If you capture one with `tcpdump`, you will see every host receive it. The owner replies with a unicast ARP reply that carries its MAC address. The requester stores the mapping in the ARP cache, which Linux calls the neighbour table. Other hosts that see the request may also learn the sender's mapping. You can think of the whole exchange as asking "who is Alice?" in a hall and Alice answering "me, I am at desk 12".

An ARP packet is 28 bytes long. It sits after the Ethernet header, with EtherType 0x0806. Its fields are laid out below.

```text
ARP packet (28 bytes after the Ethernet header, EtherType 0x0806):
 hardware type (Ethernet=1) | protocol type (IPv4=0x0800) | HLEN 6 | PLEN 4 | opcode (1=request, 2=reply)
 sender MAC | sender IP | target MAC (00:00:.. in request) | target IP
```

The sender and target fields tell you who asked and who should answer. In a request, the target MAC is `00:00:..`, because the requester does not know it yet. That empty field is the question mark of the message.

- **Cache entries age out.** Linux marks each entry with a state. `INCOMPLETE` means a request has gone out. `REACHABLE` means the entry was confirmed recently, typically about 30 s, give or take. `STALE` means the entry is still usable but must be revalidated when it is used. `DELAY` and `PROBE` cover the unicast probes that follow. `FAILED` means resolution did not succeed. `PERMANENT` and `NOARP` complete the list. Two tunables control the timing, `base_reachable_time_ms` and `gc_stale_time`, which live under `/proc/sys/net/ipv4/neigh/<if>/`. If you shorten the timeout, the table reacts faster to moves. A long one cuts ARP chatter, so choose based on how often your hosts move.
- **Gratuitous ARP** is an announcement a host makes without being asked. Its sender IP equals its target IP. It has two uses. It updates neighbours' caches and switch tables at once after a failover or a VM migration, as with VRRP, keepalived, load balancers and live-migrated VMs. It also works as duplicate address detection: if somebody replies, the address is already in use (`arping -D`).
- **Proxy ARP** means a router answers ARP requests on behalf of hosts it can reach. Most systems disable it by default. It shows up occasionally in legacy subnetting, cloud network emulation and some Kubernetes CNIs. It hides misconfigured masks and enlarges ARP tables.
- **Security.** ARP has no authentication, so ARP spoofing or poisoning lets an attacker redirect traffic. Dynamic ARP inspection and DHCP snooping on switches help. So do static entries for critical hosts, 802.1X and private VLANs.
- **Scale.** Every host in a layer 2 domain caches entries for its peers, and the neighbour table has a size limit. The limits live in `net.ipv4.neigh.default.gc_thresh1/2/3`, and they default to 128, 512 and 1024. In large flat networks, or on Kubernetes nodes and routers with many peers, the kernel logs "neighbour table overflow". Raise the limits when you see it.

```bash
ip neigh show                                   # table with states
ip -s neigh show ; ip neigh show nud stale      # filter by state; counters
sudo ip neigh add 10.0.0.9 lladdr 02:00:00:00:00:09 dev eth0 nud permanent      # static entry (rarely needed)
sudo ip neigh del 10.0.0.9 dev eth0 ; sudo ip neigh flush dev eth0
sudo arping -I eth0 10.0.0.1 -c 3               # who has / reply; round-trip at L2
sudo arping -D -I eth0 -c 2 10.0.0.15           # duplicate address detection for MY address
sudo arp-scan -l                                # enumerate the local segment (needs arp-scan)
sudo tcpdump -nn -e -i eth0 arp                 # watch requests/replies
sysctl net.ipv4.neigh.default.gc_thresh{1,2,3}
```

#### Linux ARP behaviour on multi-NIC hosts (important for AI nodes)

By default, Linux is weak-host about ARP. It answers an ARP request for any local IP on any interface. On a server with several NICs in the same subnet, or with several IPs on one interface, the wrong interface may answer. The switch then learns the IP on the wrong port. Traffic comes back on a different NIC from the one you intended. The result is asymmetric paths, RDMA and NCCL oddities, flapping MAC tables and confused bonding. Four sysctl settings control this.

| sysctl | Meaning |
|---|---|
| `net.ipv4.conf.<if>.arp_ignore` | 0 reply for any local address on any interface (default); **1** reply only if the target IP is configured on the *receiving* interface; 2 additionally require the sender in the same subnet |
| `net.ipv4.conf.<if>.arp_announce` | Which source IP to use in outgoing ARP requests: 0 any; 1 prefer same subnet; **2** always use the best source address of the outgoing interface |
| `net.ipv4.conf.<if>.arp_filter` | 1: only answer if the route to the sender would use this interface |
| `net.ipv4.conf.<if>.rp_filter` | Reverse path filtering (0 off, 1 strict, 2 loose); strict mode drops asymmetric traffic |
| `net.ipv4.conf.all.arp_notify` | Send gratuitous ARP when the interface comes up / address changes |

Each row is set per interface, through the `<if>` part of the key.

A common recipe for multi-homed servers, with one subnet per NIC (for example one IP per rail or GPU NIC), is `arp_ignore=1`, `arp_announce=2` and `rp_filter=2` in loose mode. Add policy routing with one routing table per NIC (chapter 2.24), so replies leave on the interface that received the request. This is a frequent cause of incidents that appear only after another NIC is plugged in, so if you run this design, write the recipe down. The reason it helps is plain. Each setting makes the server answer only for the address that belongs to the card the question arrived on.

#### Clearing a stale ARP entry

An ARP entry can go stale when an IP address moves to a different network card. Each card has its own MAC address, so the cache may still point at the old card. It is like a phone book entry for a person who changed numbers. Linux invalidates idle entries after a while, so a small delay is the usual result. If you need the entry gone now, run `ip neigh del host dev interface`, with the IP address as `host` and the interface name as `interface`.

The `ip-neighbour(8)` manual page explains how to set entries by hand. You should rarely need that. Note the spelling of "neighbour" in the page name.

Do not confuse ARP with the Reverse Address Resolution Protocol (RARP). RARP turns a MAC address back into an IP address. Some diskless workstations once used it to learn their configuration. DHCP replaced most of that job, so RARP is rare today.

### 7. L2 on Linux: the objects behind the concepts

Linux builds layer 2 out of software objects as well as hardware ports. A container host looks like a small switched network inside a single machine, and each object below is a piece of that network. The table lists the ones you will meet most often on a server or a hypervisor.

| Object | Meaning |
|---|---|
| Physical NIC (`eth0`, `ens4`, `enp129s0f0`, `ibs...` for IPoIB) | Ethernet port; queues (RSS), offloads, ring sizes |
| `lo` | Loopback; no L2 |
| **bridge** (`br0`) | Software switch: MAC learning, flooding, STP, VLAN filtering; used by libvirt, Docker, CNIs |
| **veth** pair | Virtual cable; one end in a namespace/container, the other in a bridge |
| **VLAN subinterface** (`eth0.100`) | 802.1Q tagging |
| **bond/team** | Link aggregation or active-backup |
| **macvlan / ipvlan** | Multiple L2/L3 identities on one NIC |
| **tap/tun** | VM or user-space L2/L3 interfaces |
| **vxlan / geneve** | L2-over-L3 tunnels |

Chapter 2.25 covers these objects in depth. To observe layer 2 on Linux, use `ip -d link`, `bridge fdb/vlan/link/mdb`, `ethtool`, `tc` and `tcpdump -e`. On a hypervisor or Kubernetes node, one frame can cross several of these objects. It may run from a pod's `eth0` through a veth, then a bridge, OVS or eBPF, then the host NIC, and finally out to the switch. Follow the frame through each object in turn when you trace a problem on such a node.

### 10. Failure modes and diagnosis

If you are chasing a fault, the table maps each symptom to its likely cause and the first checks to run. Read each row from left to right: the symptom, the likely cause, then the checks. Most of the rows should now feel familiar, since each one is a story from an earlier section.

| Symptom | Likely cause | First checks |
|---|---|---|
| Link down / flapping | Cable, optic, seating, dirty fibre, speed/FEC mismatch, power, switch port | `ethtool`, `dmesg -T`, `carrier_changes`, `ethtool -m` (DOM), swap cable/optic |
| Link up at lower speed | Cable/optic rated lower, lane failure, auto-neg limits, switch config | `ethtool eth0`, `ethtool -m`, switch port status |
| CRC / FEC errors, slow throughput | Dirty/marginal fibre, bad DAC, bent fibre, wrong cable type, EMI | Counters over time, clean connectors, replace |
| Duplex mismatch | One side forced, the other auto | `ethtool`, late collision/runt counters |
| Intermittent connectivity, "works for some hosts" | Duplicate IP/MAC, MAC flapping, ARP cache poisoning, stale ARP after failover | `arping -D`, `ip neigh`, switch MAC-flap logs, `tcpdump arp` |
| "No route to host" on local subnet | ARP unanswered: host down, wrong VLAN, port security, filter, wrong mask | `ip neigh` shows FAILED/INCOMPLETE, `tcpdump arp` both ends |
| Network melts down | L2 loop / broadcast storm | Switch CPU/port rates, STP topology changes, `tcpdump -c` shows repeating broadcasts, unplug suspicious links |
| Large frames dropped | MTU mismatch on some hop | `ping -M do -s 8972`, switch MTU configs, `ip link` |
| Wrong NIC answers | Linux weak-host ARP on multi-NIC host | `arp_ignore`/`arp_announce`, `ip neigh` on peers, switch MAC table |
| RDMA retransmits / stalls | Lossy class, PFC/ECN missing, congestion, pause storm | Switch PFC counters, `ethtool -S` pause/ECN counters, topology |
| Neighbour table overflow messages | Large L2 domain, small gc_thresh | `dmesg`, raise `gc_thresh*` |

Use the first-checks column as your starting point for each symptom.

### 12. Common mistakes

Each of these mistakes comes from a point covered above, and each one is easy to make on a busy day.

- Treating link-up as healthy, and ignoring FEC and CRC counters and flap counts.
- Forgetting that MAC addresses are per hop and per interface, and confusing the L2 destination with the final destination.
- Assuming a switch never floods, and ignoring unknown-unicast and broadcast domain size.
- Creating a loop with a second cable or a mis-bridged NIC, or disabling spanning tree without a loop-free design.
- Setting jumbo frames on hosts but not on every switch, port or tunnel.
- Ignoring Linux weak-host ARP behaviour on multi-NIC servers, or cloning VMs with identical MACs.
- Treating lossless Ethernet as just turning on PFC, and ignoring headroom, ECN, trust and end-to-end consistency.
- Treating Wi-Fi's nominal PHY rate as throughput.

Before you call a link healthy, look at its counters, not just its state. A link can be up and still be losing bits.

### 13. Interview angles

- "Walk through how a switch forwards a frame; what happens with an unknown destination?"
- "What is the difference between a collision domain and a broadcast domain?"
- "Explain ARP. What is gratuitous ARP and when is it used? What is proxy ARP?"
- "How does IPv6 replace ARP? What is DAD and SLAAC? Why solicited-node multicast?"
- "A server has two NICs on the same subnet and traffic is asymmetric. Why? How do you fix it?" (`arp_ignore/announce`, policy routing.)
- "A 400G link is up at 100G. How do you diagnose?" (cable/optic/lane/FEC/negotiation.)
- "Why is there no TTL in Ethernet and what does that imply?" (L2 loops/storms, STP.)
- "What makes RoCE need a lossless Ethernet configuration, and what can go wrong?"

### Checkpoint questions (20)

<details>
<summary>1. How did CSMA/CD work on shared coaxial Ethernet, why is the minimum frame 64 bytes, and why is CSMA/CD unused on modern switched links?</summary>

On shared half-duplex media, stations listened before transmitting. If two stations sent at once, they detected the collision, sent a jam signal, and backed off for a random binary-exponential delay. The `64`-byte minimum frame made sure the sender was still transmitting when a collision from the far end of the cable came back. Modern Ethernet uses switched, point-to-point, **full-duplex** links with separate TX and RX paths, so collisions cannot occur.
</details>

<details>
<summary>2. Decode the structure of a 48-bit MAC address (`OUI`, `I/G` bit, and `U/L` bit).</summary>

When you read a MAC address, the first 3 octets, `24` bits in all, form the IEEE-assigned **OUI** (*Organizationally Unique Identifier*), which names the vendor. The last 3 octets are the interface serial number. In the first octet, bit 0 is the **`I/G` bit**. A `0` means individual unicast, and a `1` means group multicast or broadcast, as in `ff:ff:ff:ff:ff:ff`. Bit 1 is the **`U/L` bit**. A `0` means universally administered, burned-in MAC. A `1` means locally administered, set in software, as with `52:54:00:...` in QEMU.
</details>

<details>
<summary>3. List the fields of an Ethernet II frame in wire order and state why the Destination MAC comes before the Source MAC.</summary>

In wire order, the frame has a `7`-byte Preamble and a `1`-byte Start Frame Delimiter (`SFD`, `0xAB`). Then come the `6`-byte Destination MAC and the `6`-byte Source MAC, an optional `4`-byte `802.1Q` VLAN tag (`0x8100`), and the `2`-byte EtherType. Next is the `46–1500`-byte Payload, the `4`-byte `FCS` (CRC-32), and the `12`-byte Inter-Frame Gap. The Destination MAC comes early so that the NIC hardware, or a cut-through switch ASIC, can decide after reading just 6 bytes whether to accept or forward the frame.
</details>

<details>
<summary>4. What happens when a NIC or switch detects a Frame Check Sequence (`FCS`) CRC-32 error, and how does `RS-FEC` interact with it on 50G/100G-per-lane links?</summary>

Ethernet does not send NAKs or retransmit at L2. A frame that fails the `FCS` check is dropped silently, and `rx_crc_errors` goes up. On `50G` and `100G`-per-lane **PAM4** links, Reed-Solomon forward error correction (**RS-FEC**) corrects bit errors on the fly, before the `FCS` check runs. You should watch both counters. Corrected FEC codewords warn you that an optic or cable is degrading. Uncorrected codewords turn into frame drops.
</details>

<details>
<summary>5. Decode the Ethernet standard names `25GBASE-SR`, `100GBASE-CR4`, `400GBASE-DR4`, and `400GBASE-LR4`, and name the transceiver form factors.</summary>

- `25GBASE-SR`: `25 Gb/s` over one NRZ lane of short-reach `850 nm` multi-mode fibre, reaching `100 m` on `OM4`, in an SFP28.
- `100GBASE-CR4`: `100 Gb/s` over four `25G` NRZ lanes on passive twinax copper `DAC`, reaching `3–5 m`, in a QSFP28.
- `400GBASE-DR4`: `400 Gb/s` over four `100G` PAM4 lanes on parallel single-mode fibre (`SMF`), reaching `500 m`, in a QSFP-DD or OSFP.
- `400GBASE-LR4`: `400 Gb/s` using WDM over duplex single-mode fibre (`SMF`), reaching `10 km`, in a QSFP-DD or OSFP.
</details>

<details>
<summary>6. Which Linux commands inspect a NIC's negotiated speed, FEC counters, optical transceiver DOM power/temperature, link flap count, and connected switch port?</summary>

If you run `ethtool eth0`, it shows the speed, duplex and link state. `ethtool --show-fec eth0` and `ethtool -S eth0` show the FEC, CRC and symbol errors, and the pause frames. `ethtool -m eth0` shows the transceiver DOM data: vendor, part number, temperature, and TX and RX optical power in dBm. On NVIDIA hardware, `mlxlink --show_module --show_ber` gives the same view. `cat /sys/class/net/eth0/carrier_changes` is the link flap counter. `sudo lldpcli show neighbors` shows the switch hostname and port, learned through LLDP.
</details>

<details>
<summary>7. How does an L2 Ethernet switch build its MAC address table (`FDB`) and decide whether to forward, filter, or flood a frame?</summary>

When a frame arrives on port `P`, the switch records `(VLAN, src_mac) -> P` in its FDB, with an aging timer of about `300 s`. It then looks up `(VLAN, dst_mac)`. If the entry points to a different port `Q`, the switch forwards the frame out `Q` only. If it points to `P` itself, the switch filters, or drops, the frame. If `dst_mac` is **not in the FDB (unknown unicast)**, or the frame is **broadcast** or **multicast**, the switch **floods** it out every other port in that VLAN.
</details>

<details>
<summary>8. What is the difference between a collision domain and a broadcast domain, and why does an L2 loop cause a broadcast storm?</summary>

On a modern full-duplex switch, every port is its own collision-free point-to-point link. The **broadcast domain**, however, spans all ports in the same VLAN. Ethernet frames have **no `TTL` (Time To Live) field**. So a physical or logical loop between switches lets flooded broadcast, multicast and unknown-unicast frames circulate and multiply indefinitely. Within seconds they saturate link bandwidth and switch CPUs.
</details>

<details>
<summary>9. Compare Store-and-Forward switching with Cut-Through switching, and calculate the serialization delay of a `1500`-byte frame at `100 Gb/s` versus `1 Gb/s`.</summary>

**Store-and-forward** buffers the entire frame and checks the trailing 4-byte `FCS` before it forwards. It drops corrupt frames, but it adds the full serialisation delay at each hop. **Cut-through** starts forwarding as soon as it has read the destination MAC. Its latency is about `300 ns–1 µs`, whatever the frame size. The cost is that a corrupt frame cannot be dropped before transmission starts. If you work it out, serialisation delay is bits divided by rate. A `1500`-byte frame is `12,000` bits, so it takes **`120 ns`** at `100 Gb/s`, and **`12,000 ns`, or `12 µs`**, at `1 Gb/s`.
</details>

<details>
<summary>10. What are the four steps of packet movement inside a network device (Computer Networking Problems and Solutions, chapter 7), and how do Virtual Output Queues (`VOQ`s) and `iSLIP` prevent Head-of-Line (`HOL`) blocking?</summary>

The four steps are: (1) clock bits off the wire into an RX ring buffer, (2) look up the header in the `FDB` or `FIB` and apply policy checks, (3) move the packet across the internal crossbar or shared-memory fabric to the egress port, and (4) schedule it through the `QoS` queues and clock it out of the TX ring. With a single FIFO queue per input, a packet at the head that waits for a congested output blocks every packet behind it, even those bound for idle outputs. That is **HOL blocking**. **VOQs** keep a separate queue per destination port at every input. Iterative matching, called **iSLIP**, schedules those queues across the crossbar.
</details>

<details>
<summary>11. What are the four general patterns for interlayer identifier discovery (Computer Networking Problems and Solutions, chapter 6)?</summary>

The four patterns are: (1) **static or well-known configuration**, such as `/etc/hosts` and `/etc/services`; (2) a **centralized mapping database with a query protocol**, such as `DNS` for names to IPs and `DHCP` for assignment; (3) **direct peer-to-peer advertisement or query on the link**, such as `ARP` in IPv4 and `NDP` in IPv6; and (4) **algorithmic calculation of one identifier from the other**, such as deriving an IPv6 EUI-64 interface identifier, or the multicast MAC `33:33:...`, directly from the MAC or IP address.
</details>

<details>
<summary>12. How does a host decide whether to ARP for the destination IP itself or for its default gateway, and what happens if its subnet mask is too wide or too narrow?</summary>

The host ANDs its own IP and the destination IP with its subnet mask. If the results match, it ARPs for the destination IP directly. If they differ, it ARPs for the default gateway's IP. If the mask is too wide, for example `/16` where `/24` is correct, the host treats off-subnet hosts as on-link and ARPs for them directly. Nobody replies, so you get `No route to host`, unless the router runs Proxy ARP.
</details>

<details>
<summary>13. What are Gratuitous ARP and Proxy ARP, and when is each used?</summary>

**Gratuitous ARP** is an unprompted announcement, where `sender IP == target IP`. A host sends one when an interface comes up, or when a virtual IP fails over under `VRRP` or `keepalived`. Peers and switches then update their ARP and FDB tables at once. A host also sends one before binding an IP, to detect duplicate addresses (`arping -D`). **Proxy ARP** is when a router answers ARP requests on behalf of hosts on another subnet or interface. Senders without a proper route can still reach those hosts that way.
</details>

<details>
<summary>14. Explain the Linux neighbour cache states (`REACHABLE`, `STALE`, `DELAY`, `PROBE`, `INCOMPLETE`, `FAILED`) and why `gc_thresh1/2/3` must be raised on large clusters.</summary>

`INCOMPLETE` means an ARP or NS request is out and the host is waiting for a reply. `REACHABLE` means the neighbour was confirmed within `base_reachable_time_ms`, about `30 s`. `STALE` means the timer has expired, but the entry is still usable. On the next packet it moves to `DELAY`, then to a unicast `PROBE`. `FAILED` means resolution failed after retries. The default limits are `gc_thresh1=128`, `gc_thresh2=512` and `gc_thresh3=1024`. If you run flat cluster networks with more than `1,000` endpoints, these overflow and log `neighbor table overflow` unless you raise them with `sysctl`.
</details>

<details>
<summary>15. Why does Linux's default weak-host ARP model cause trouble on multi-NIC GPU servers, and how do `arp_ignore=1` and `arp_announce=2` fix it?</summary>

By default (`arp_ignore=0`, `arp_announce=0`), Linux treats IP addresses as owned by the host rather than by the interface. So `eth0` will happily answer an ARP request for `eth1`'s IP address, using `eth0`'s MAC. `arp_ignore=1` allows a reply only if the target IP is configured on the incoming interface. `arp_announce=2` makes ARP requests use the best source address on the outgoing interface. Together with `rp_filter=2` and policy routing, they isolate each rail NIC cleanly.
</details>

<details>
<summary>16. Name the five ICMPv6 Neighbor Discovery (`NDP`) message types (`133`–`137`) and explain why Solicited-Node Multicast (`ff02::1:ffXX:XXXX`) is better than broadcast ARP.</summary>

- `133`: **Router Solicitation (`RS`)**, sent by a host to `ff02::2`, the all-routers group.
- `134`: **Router Advertisement (`RA`)**, sent by a router to `ff02::1`, the all-nodes group. It carries prefixes, the `A`, `M` and `O` flags, the gateway lifetime and the MTU.
- `135`: **Neighbor Solicitation (`NS`)**, used for MAC lookup, DAD and reachability checks.
- `136`: **Neighbor Advertisement (`NA`)**, the MAC reply.
- `137`: **Redirect**.

An `NS` goes to `ff02::1:ffXX:XXXX`, and to the Ethernet multicast MAC `33:33:ff:XX:XX:XX`. Both are formed from the low 24 bits of the target IPv6 address. NIC hardware filters on most other hosts ignore that traffic. A broadcast (`ff:ff:ff:ff:ff:ff`) would disturb every host in the VLAN.
</details>

<details>
<summary>17. How does an IPv6 host form a link-local address (`fe80::/64`), run Duplicate Address Detection (`DAD`), and configure a global address via `SLAAC`?</summary>

The host combines `fe80::/64` with a 64-bit interface identifier. That identifier is either the modified EUI-64 made from its MAC, which flips the U/L bit and inserts `ff:fe`, or an RFC 7217 privacy hash. Before using the address, the host runs **DAD**. It sends a Neighbor Solicitation from `::` to the address's solicited-node group. If no `NA` comes back, the address is unique. When a Router Advertisement (`134`) arrives with the Autonomous (`A`) flag set on a `/64` prefix, the host combines that prefix with its interface ID. That is **SLAAC**.
</details>

<details>
<summary>18. Why does 802.11 Wi-Fi use `CSMA/CA` with explicit ACKs (and optional `RTS/CTS`) instead of `CSMA/CD`?</summary>

A radio transmitter's own signal overwhelms its receiver, so it cannot detect a collision while it sends. Obstacles also create the **hidden node problem**: stations A and C can both reach AP B but cannot hear each other. So 802.11 uses **Collision Avoidance (`CSMA/CA`)**, with random back-off. It requires an immediate link-layer **ACK** for every unicast frame, and it can optionally exchange short `RTS` and `CTS` reservation frames.
</details>

<details>
<summary>19. What Layer 2 features are required on an Ethernet fabric carrying RoCE v2 (`RDMA over Converged Ethernet`)?</summary>

If you run RoCE v2, you need a **lossless Ethernet queue** on every NIC and switch port. That means **Priority Flow Control (`PFC`, IEEE 802.1Qbb)** on the RDMA priority class, for example priority 3. A congested receiver then pauses the sender before its buffers overflow. **Explicit Congestion Notification (`ECN`)** marking, using `DCQCN`, works alongside it. The fabric also needs consistent **DSCP-to-PCP QoS trust and mapping**, an end-to-end jumbo MTU (a `4096` RDMA MTU inside a `9000` Ethernet MTU), and tuned switch buffer headroom.
</details>

<details>
<summary>20. How do you inspect and manipulate a Linux software bridge (`br0`) and its forwarding database (`FDB`) from the command line?</summary>

You create the bridge with `ip link add br0 type bridge`, and attach ports with `ip link set veth0 master br0`. Check the attached ports and STP states with `bridge link show`. Inspect learned and static MAC entries per port and VLAN with `bridge fdb show br br0`, or `bridge -s fdb`. Check VLAN filtering with `bridge vlan show`. Flush learned entries with `sudo bridge fdb flush dev veth0`.
</details>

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

Read the block from top to bottom. The AND keeps the bits where the mask is 1, which gives the network address. In plain words, the mask works like a stencil laid over the address, and only the bits showing through the holes survive. Notice that only the last octet changes between the network and the broadcast address.

CIDR, or Classless Inter-Domain Routing, dates from 1993. It writes the mask as a count of leading 1 bits after a slash. So `10.23.2.37/24` means the mask 255.255.255.0. The mask must be contiguous 1s followed by 0s. The prefix `10.23.2.0/24` names the whole subnet, which holds every address that shares the first 24 bits. CIDR replaced the older classful scheme, which wasted addresses. Under that scheme, Class A used /8 for 0–127, Class B used /16 for 128–191, and Class C used /24 for 192–223. Class D covers 224–239 and is for multicast. Class E covers 240–255 and is reserved. People still say "a class C" to mean /24, but the class names no longer have a technical meaning.

#### The reserved host addresses

Why can a subnet not hand out every address in it? In a normal subnet, two host numbers cannot go to a host. The all-zeros host part is the network address, which is the name of the subnet. The all-ones host part is the directed broadcast address, which means "everyone in this subnet". So a subnet with *h* host bits has 2^h − 2 usable addresses. For a /24, the host part has 8 bits, so 256 addresses minus those two leaves 254.

There are two exceptions to keep in mind. A /31 is a point-to-point link under RFC 3021. It has 2 usable addresses and no network or broadcast address. A /32 is a single host route, which you use for loopbacks and service addresses. Clouds add their own reservations. For example, a cloud may take the first address as the gateway, a second for DNS, and the last as broadcast. GCP reserves the first two and the last two addresses of each primary range. Check your provider's rules before you size a subnet.

#### Fast subnetting: the block-size method

You can do subnet arithmetic in your head with one trick, and it pays off every day. The block-size method works for a prefix between /24 and /30, where the split falls inside the last octet. The block size equals 256 minus the mask octet, which is also 2^(32 − p). Subnets start at multiples of the block size, like parking bays numbered in steps. The network address is the largest multiple of the block size that is at or below the host octet. The broadcast address is the next network minus 1.

Work it through with `192.168.10.77/27`. The mask is 255.255.255.224, so the block size is 32. The multiples of 32 are 0, 32, 64, 96, and so on. The host octet 77 falls in the 64 block, because 77 is at least 64 but less than 96. So the network is 192.168.10.64, and the broadcast is 192.168.10.95, which is 96 − 1. The usable range is 192.168.10.65 – .94, which gives 30 hosts.

For prefixes that split an earlier octet, from /8 to /23, use the same idea on the octet where the split happens. Keep the earlier octets, and set the later ones to zero. Take `172.20.133.9/21`. The /21 mask is 255.255.248.0, so the split falls in the third octet. The block size there is 256 − 248 = 8. The multiples of 8 near 133 are 128 and 136, so 133 falls in the 128 block. The network is 172.20.128.0, and the next network starts at 172.20.136.0. The broadcast is 172.20.135.255, one step before the next network. The usable range is 172.20.128.1 – 172.20.135.254, which gives 2^11 − 2 = 2,046 hosts.

#### Reference table

Use this table as a lookup. It lists the common prefixes, their masks, and how many addresses each one holds. Each extra bit in the prefix halves the number of addresses.

| Prefix | Mask | Addresses | Usable hosts | Typical use |
|---|---|---|---|---|
| /8 | 255.0.0.0 | 16,777,216 | 16,777,214 | Large private block (10/8) |
| /12 | 255.240.0.0 | 1,048,576 | 1,048,574 | 172.16/12 private |
| /16 | 255.255.0.0 | 65,536 | 65,534 | VPC, large site, pod range |
| /20 | 255.255.240.0 | 4,096 | 4,094 | Large subnet, GKE node subnet |
| /21 | 255.255.248.0 | 2,048 | 2,046 | |
| /22 | 255.255.252.0 | 1,024 | 1,022 | |
| /23 | 255.255.254.0 | 512 | 510 | |
| /24 | 255.255.255.0 | 256 | 254 | Classic LAN/rack subnet |
| /25 | 255.255.255.128 | 128 | 126 | |
| /26 | 255.255.255.192 | 64 | 62 | |
| /27 | 255.255.255.224 | 32 | 30 | |
| /28 | 255.255.255.240 | 16 | 14 | |
| /29 | 255.255.255.248 | 8 | 6 | Small server group |
| /30 | 255.255.255.252 | 4 | 2 | Legacy point-to-point |
| /31 | 255.255.255.254 | 2 | 2 (RFC 3021) | Point-to-point |
| /32 | 255.255.255.255 | 1 | 1 | Loopback / host route |

The wildcard mask is the inverse of the subnet mask. You meet it in OSPF `network` statements and in some ACLs. The inverse of /24 is 0.0.0.255, and the inverse of /27 is 0.0.0.31.

#### Same subnet or not?

Two addresses share a subnet when `(A AND mask) == (B AND mask)`. In everyday terms, they live on the same street. Here is a check you can run in your head. Take `10.20.37.130` and the prefix `10.20.36.0/22`. The mask's third octet is 252, so the block size is 4. The network covers third-octet values 36 to 39, which means 10.20.36.0 to 10.20.39.255. The third octet 37 falls inside that range, so the address is in the subnet. The address `10.20.40.1` has third octet 40, which is outside it.

Every host runs this check for every packet it sends. It decides whether to send the packet directly, using ARP, or to the gateway. Chapter 2.3/2.5 covers the details. Use this test whenever you are unsure whether two hosts can talk directly. If they are on different subnets and no router sits between them, they cannot.

### 3. VLSM, supernetting and summarisation

Suppose one block has to serve several groups of different sizes. A rack of servers, a management network and a handful of router links do not need the same number of addresses, and giving each the same size would waste most of the block. VLSM, or variable-length subnet masks, lets you match each subnet to its need. A large group gets a large subnet, and a small group gets a small one. Follow four rules. Allocate the largest subnets first. Align each subnet at a multiple of its block size. Never let two subnets overlap. Keep contiguous free space for growth.

The diagram shows how each split leaves a remainder for the next subnet.

Now divide `10.50.0.0/22`, which holds 1,024 addresses from 10.50.0.0 to 10.50.3.255. You need subnets for five needs: A with 400 hosts, B with 200, C with 100, D with 50, and E with two point-to-point links. For each group, find the smallest block that holds its hosts. The smallest block is always a power of two that is at least as big as the need.

- A needs 400 hosts, which means 512 addresses, so the prefix is /23: `10.50.0.0/23`, covering 10.50.0.0 – 10.50.1.255.
- B needs 200 hosts, which means 256 addresses, so the prefix is /24: `10.50.2.0/24`.
- C needs 100 hosts, which means 128 addresses, so the prefix is /25: `10.50.3.0/25`, covering 10.50.3.0 – .127.
- D needs 50 hosts, which means 64 addresses, so the prefix is /26: `10.50.3.128/26`, covering .128 – .191.
- E needs two point-to-point links, so use two /31s: `10.50.3.192/31` and `10.50.3.194/31`. You could use /30s instead. Either way, the range `10.50.3.196 – .255` stays free for growth.

Summarisation runs the same process in reverse. It replaces several contiguous, properly aligned prefixes with one shorter prefix. It is like replacing four street names with the name of the district that contains them. Take `192.168.4.0/24`, `192.168.5.0/24`, `192.168.6.0/24` and `192.168.7.0/24`. Their third-octet values 4 to 7 form a block of four that starts at a multiple of four. So they collapse into `192.168.4.0/22`.

Now try the pair `192.168.5.0/24` and `192.168.6.0/24`. They look adjacent, but they cannot become one /23, because 5 is not a multiple of 2. A /23 would have to be 192.168.4.0/23 or 192.168.6.0/23. To find a summary yourself, write the third octets in binary, count the leading bits they share, and add the bits from the earlier octets.

Summarisation shrinks routing tables and hides churn, which is the constant small changes that would otherwise ripple through every router. It is the reason address plans are hierarchical. A region gets a /12, a site gets a /16, and a rack gets a /24. A badly planned, fragmented numbering scheme cannot be summarised, so it costs forwarding-table entries and creates operational pain. BGP in data centres relies on rack and pod prefixes that aggregate cleanly, as chapter 2.16 explains. The opposite rule, longest-prefix match, makes the more specific route win. Chapter 2.5 covers it.

Try these commands on a machine that has the tools installed. The `ipcalc` and `sipcalc` lines report the same ranges that you worked out above, so you can see whether your head and the tool agree. The Python block uses the standard `ipaddress` module to repeat several of these checks.

```bash
ipcalc 10.50.0.0/22                    # (package ipcalc/sipcalc) network, broadcast, ranges, wildcard
sipcalc 10.50.3.128/26
python3 - <<'EOF'
import ipaddress as ip
n = ip.ip_network("10.50.0.0/22")
print(list(n.subnets(new_prefix=24)))                       # split
print(list(ip.collapse_addresses([ip.ip_network(f"192.168.{i}.0/24") for i in range(4,8)])))   # summarise
a = ip.ip_interface("172.20.133.9/21"); print(a.network, a.network.broadcast_address, a.network.num_addresses - 2)
print(ip.ip_address("10.20.37.130") in ip.ip_network("10.20.36.0/22"))
print(ip.ip_network("10.0.0.0/8").address_exclude(ip.ip_network("10.1.0.0/16")).__next__())
EOF
```

When you design a plan, number the racks and pods so that each level can be summarised with one prefix.

### 4. Special-purpose IPv4 ranges

![Special IPv4 ranges, NAT and IPv6](/img/linux-prelims/62d-special-ranges-ipv6.jpg)

*Figure: Special-purpose IPv4 ranges, NAT in brief, and IPv6 addressing.*

Some IPv4 ranges have fixed meanings, and you should recognise them on sight. When you see 169.254.x.x in a log, for example, you should immediately think "this host failed to get an address". The table lists each range with its meaning and the notes you need to use it correctly.

| Range | Meaning | Notes |
|---|---|---|
| `0.0.0.0/8` | "This network"; `0.0.0.0` = unspecified/any | `0.0.0.0` as a listen address = all interfaces; as a route = default |
| `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` | **Private (RFC 1918)** | Not routable on the public Internet; reused by everyone, so overlaps are common |
| `100.64.0.0/10` | **Shared address space / CGNAT (RFC 6598)** | Used by ISPs and by some clouds and Kubernetes designs to avoid RFC 1918 clashes (e.g. GKE can use 100.64/10-like ranges) |
| `127.0.0.0/8` | **Loopback** | Entire /8 is the host itself; `127.0.0.1` conventionally; systemd-resolved stub on `127.0.0.53` |
| `169.254.0.0/16` | **Link-local (APIPA)** | Self-assigned when DHCP fails; cloud metadata server `169.254.169.254` |
| `192.0.0.0/24`, `192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24` | Documentation (TEST-NET) | Use in examples; never on real networks |
| `198.18.0.0/15` | Benchmarking | Used in test labs |
| `224.0.0.0/4` | **Multicast** | `224.0.0.1` all hosts, `224.0.0.5/6` OSPF, `224.0.0.18` VRRP, `239/8` administratively scoped |
| `240.0.0.0/4` | Reserved (Class E) | `255.255.255.255` = limited broadcast |

Private ranges are the working vocabulary of cluster design. Use RFC 1918 space for nodes and fabrics. Never let ranges overlap if they might ever be connected. That covers on-premises networks, VPNs, cloud VPCs and peerings, Kubernetes pod and service CIDRs, container bridge defaults and lab ranges. Docker, for example, uses 172.17.0.0/16 by default, and that can clash with corporate use of 172.16/12. Keep a central address registry, which is called IPAM. Tools such as NetBox, phpIPAM, Infoblox and cloud IPAM do this job. It is the shared notebook that stops two teams from giving out the same street.

Check every new range against your VPN and peering plans before you assign it.

### 5. NAT, briefly (more in chapter 2.9)

IPv4 space ran out, so most private networks share public addresses. Think of a large office where hundreds of people all share one phone number, and the receptionist keeps track of who made which call. Private addressing combines with NAT or PAT, and many hosts then share one public address. The device rewrites addresses and ports, using a stateful translation table. Chapter 2.9 covers NAT in more depth.

Four consequences matter when you plan addresses, and each one affects a real decision. Private ranges can be reused by separate organisations, so you only need to avoid collisions where you connect them. Applications that embed IP addresses in their payloads, peer-to-peer connections and inbound connectivity need extra mechanisms. NAT hides internal addressing from outsiders, but it is not a security control. Cluster-internal traffic, such as pod-to-pod or GPU-to-GPU fabric traffic, should normally not be NATed.

Keep the cluster fabric addressed so that its traffic is never translated.

### 6. IPv6

#### Why and what

IPv6 was designed in the 1990s to replace IPv4, and the main reason was simply that IPv4 ran out of room. It uses 128-bit addresses, which gives 3.4 × 10³⁸ of them. The header is simpler, and in-network fragmentation is gone. Neighbor Discovery and multicast replace ARP and broadcast, as chapter 2.3 explains. Autoconfiguration (SLAAC) is built in. End-to-end addressing returns, so NAT becomes unnecessary.

Most deployments run dual-stack, with IPv4 and IPv6 side by side, because nobody can switch a whole network over in one day. Applications choose between them, and Happy Eyeballs describes how. Many public clouds, CDNs and ISPs offer IPv6. AI clusters mostly run IPv4 internally today. IPv6 is becoming a requirement anyway, for three reasons. Large Kubernetes clusters can run out of IPv4 pod space. Public-sector mandates exist. Some back-ends are IPv6-only.

#### Notation

An IPv6 address looks intimidating at first sight, and the compression rules are what make it readable. Write an IPv6 address as eight groups of 16 bits, called hextets. Each group is written as four hex digits, and the groups are separated by colons: `2001:0db8:0a0b:12f0:0000:0000:0000:8b6e`. Two compression rules make it shorter. First, drop the leading zeros in each group, so `0db8` becomes `db8`. Second, replace one longest run of all-zero groups with `::`. You can use `::` only once per address, because otherwise nobody could tell how many zero groups each one stood for. The example becomes `2001:db8:a0b:12f0::8b6e`.

Prefixes use CIDR style, as in `2001:db8:a0b:12f0::/64`. In a URL, wrap a literal address in brackets, as in `http://[2001:db8::10]:8080/`. Colons would otherwise be read as the port separator, and the browser could not tell where the address ends. A link-local address needs an interface scope, written as `fe80::1%eth0`. To see the full form of an address, run `python3 -c "import ipaddress as i; print(i.ip_address('2001:db8::1').exploded)"`.

#### Address types

The table lists the prefixes you will meet most often. The first few digits tell you the address type, so learn to read them. It is like recognising a country from the first digits of a phone number.

| Prefix | Type | Notes |
|---|---|---|
| `::/128` | Unspecified | Source before an address exists (DAD) |
| `::1/128` | Loopback | |
| `::ffff:0:0/96` | IPv4-mapped | `::ffff:192.0.2.1`: dual-stack sockets present IPv4 clients this way |
| `64:ff9b::/96` | NAT64 well-known prefix | IPv6-only clients reaching IPv4 servers via NAT64/DNS64 |
| `2000::/3` | **Global unicast** (publicly routable); begins with 2 or 3 | Allocated by RIRs: e.g. `2001:db8::/32` is documentation |
| `fc00::/7` (in practice `fd00::/8`) | **Unique local addresses (ULA)** | Private, like RFC 1918; generate a random 40-bit Global ID (`fdXX:XXXX:XXXX::/48`) |
| `fe80::/10` | **Link-local** | Automatic on every interface; valid only on the link; used for NDP, routing protocol adjacencies and default gateway next hops |
| `ff00::/8` | **Multicast** | `ff02::1` all nodes (link), `ff02::2` all routers, `ff02::1:ffXX:XXXX` solicited-node, `ff02::5/6` OSPFv3, `ff02::1:2` DHCPv6 |
| `2001:db8::/32` | Documentation | Use in examples |

There is **no broadcast** in IPv6. Multicast does that job instead.

#### Global and link-local addresses

Every IPv6 host normally has at least two addresses, and that surprises people coming from IPv4. The global unicast address works across the internet. Its prefix is `2000::/3`. The first byte begins with the bits 001, so that byte is either 0010 or 0011. A global unicast address therefore always starts with 2 or 3.

The second is the link-local address, which only works on the local network. Think of it as the address you use to talk to your next-door neighbour, before you know anything else about the street. Link-local addresses always use the `fe80::/10` prefix. After that come an all-zero 54-bit network ID and a 64-bit interface ID. So every link-local address on your machine sits in the `fe80::/64` subnet.

When `ip -6 address show` labels an address `scope link`, it is link-local. A label of `scope global` marks the internet-facing address.

#### Structure and the /64 convention

A global unicast address usually has three parts: a routing prefix, a subnet ID and a 64-bit interface ID. The first part says which organisation, the second says which network inside it, and the third says which interface. The block below shows that split for one example.

```text
|<------------- 48 bits site prefix ------------>|<- 16 bits subnet ID ->|<--------- 64 bits interface ID --------->|
 2001:0db8:0a0b                                    12f0                   0000:0000:0000:8b6e
```

The 48-bit site prefix and the 16-bit subnet ID together fill the first 64 bits. Almost every subnet is a /64. SLAAC, Neighbor Discovery and many other features assume a 64-bit interface ID, and the address space is so large that saving addresses here is unnecessary. If a /64 feels wasteful, remember that the point of IPv6 is to stop counting addresses. There are two exceptions. A /127 suits point-to-point router links under RFC 6164, and a /128 suits loopbacks.

Providers hand out prefixes in layers, like a nested set of boxes. An ISP or cloud gives a /32 to a provider network. A site or customer gets a /48, which holds 65,536 /64 subnets. A home sometimes gets a /56, which holds 256 /64s. Inside your allocation, divide on hex nibble boundaries, such as /52, /56, /60 and /64. Those boundaries keep the prefixes readable and let them aggregate cleanly.

Here is one plan built on a /48, to show how the pieces fit. The cluster gets `2001:db8:100::/48`. Management takes `2001:db8:100:1::/64`. The 16 rail subnets fit in `2001:db8:100:10::/60`, which runs from `...:10::/64` through `...:1f::/64`. Per-rack /64s sit in `2001:db8:100:100::/56`.

The interface ID, the host half of the address, can come from several sources. You can set it by hand, as `::1` or `::10`. EUI-64 builds it from the MAC address. You flip the U/L bit and insert `ff:fe` in the middle. For MAC `52:54:00:12:34:56`, the first octet 0x52 is 01010010. Flipping bit 1, which has the value 0x02, gives 01010000, which is 0x50. So the interface ID is `5054:00ff:fe12:3456`. Stable privacy addresses, defined in RFC 7217, are hash-based and stay constant for each network. That is the common Linux default. Temporary privacy addresses, under RFC 4941, rotate for outgoing connections. DHCPv6 is the remaining option.

#### Configuration and inspection

Use these commands to see and change IPv6 on a host. They mirror the IPv4 commands you already know, with a `-6` added.

```bash
ip -6 addr show ; ip -6 route show ; ip -6 neigh show
sudo ip -6 addr add 2001:db8:100:1::10/64 dev eth0
sudo ip -6 route add default via fe80::1 dev eth0         # next hop = router's link-local address (needs dev)
sysctl net.ipv6.conf.all.disable_ipv6 net.ipv6.conf.eth0.accept_ra
ping -6 -c3 2001:db8:100:1::1 ; ping -6 -c3 fe80::1%eth0
```

The `ip -6` commands show addresses, routes and neighbours. A default route that uses a link-local next hop needs `dev`, because a link-local address means nothing without its interface. The `sysctl` line checks the kernel settings, and the two `ping -6` commands test a global address and a link-local address.

Three shortcuts are handy. `::1` is the loopback address. Pinging `ff02::1%eth0` reaches every node on the link, which reveals your neighbours. And `getent ahostsv6 name` checks how a name resolves over IPv6.

On a dual-stack host, check the /64 and the link-local address before you blame the application.

#### Running IPv4 and IPv6 side by side

Many hosts run both protocols at once. People call this a dual-stack network. The word "stack" is a little loose here, because only the network layer is duplicated. Still, IPv4 and IPv6 are independent and can run at the same time, like two postal systems serving the same house.

The application decides which one to use. A web browser, for example, chooses IPv4 or IPv6 when it connects. An older application written only for IPv4 has no IPv6 support by default. The good news is that the layers above the network layer stay the same, so the code needed to add IPv6 is small. Most important applications and servers support it now.

Check both families on Linux with `ip -4 address show` and `ip -6 address show`.

### 7. The IP headers

![IP headers, Linux address configuration and subnetting practice](/img/linux-prelims/62e-ip-headers-linux-config.jpg)

*Figure: IPv4 and IPv6 headers, configuring addresses with ip, and practice problems.*

Every packet starts with a header, and the header fields tell the routers what to do with it. If the address says where the packet is going, the other fields say how long it may live, what is inside and how urgent it is. Here is the IPv4 header first.

#### IPv4 header (20 bytes minimum)

```text
 0                   1                   2                   3
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|Version|  IHL  |    DSCP   |ECN|         Total Length          |
+-------+-------+-----------+---+-----+-------------------------+
|        Identification         |Flags|     Fragment Offset     |
+---------------+---------------+-----+-------------------------+
|      TTL      |   Protocol    |        Header Checksum          |
+---------------+---------------+---------------------------------+
|                       Source Address                            |
+-----------------------------------------------------------------+
|                    Destination Address                          |
+-----------------------------------------------------------------+
|                    Options (rare) ...                           |
```

The Version field is 4. IHL gives the header length in 32-bit words, so 5 means 20 bytes. DSCP is a 6-bit quality-of-service code point, a label that says how urgent the packet is. ECN is a 2-bit field for explicit congestion notification: 00 means not-ECT, 01 or 10 means ECT, and 11 means CE. Total Length can reach 65,535 bytes.

Identification, Flags and Fragment Offset handle fragmentation. The Flags hold DF, which means Don't Fragment, and MF, which means More Fragments. The TTL drops by one at each router, like a counter that stops a lost packet from wandering forever. When it reaches 0, the router drops the packet and sends ICMP Time Exceeded. Protocol names the payload that follows, such as 6 for TCP, 17 for UDP, 1 for ICMP, 47 for GRE, 50 for ESP and 89 for OSPF, among others. The header checksum must be recomputed at every hop, because the TTL changes at every hop. The header ends with the source and destination addresses.

#### IPv6 header (40 bytes, fixed)

```text
 Version(4) | Traffic Class(8 = DSCP6 + ECN2) | Flow Label(20)
 Payload Length(16) | Next Header(8) | Hop Limit(8)
 Source Address (128)
 Destination Address (128)
 [extension headers chained via Next Header: hop-by-hop, routing, fragment, destination options, AH, ESP]
```

The IPv6 header is a fixed 40 bytes. It is a tidier envelope than the IPv4 one. It has no checksum, because the link and transport layers cover errors. Its base header has no fragmentation fields. Fragmentation uses an extension header, and only the source host may do it. The Traffic Class byte holds DSCP and ECN, as the IPv4 byte does. The 20-bit flow label helps routers keep a flow on one path when ECMP spreads traffic. A fixed header keeps hardware parsing simple, and extension headers keep the design flexible. The hop limit plays the role of the TTL.

#### Fragmentation and path MTU

Imagine moving a large sofa through a series of doors. If one door is narrower than the rest, you have to cut the sofa up or stop. A packet faces the same problem. Every link has a maximum transmission unit, or MTU, which is the largest packet it can carry. If a packet is larger than the next link's MTU, an IPv4 router may fragment it, unless DF is set. Fragments are reassembled only at the destination. Each fragment carries an ID, an offset in 8-byte units and the MF flag. Fragmentation is expensive and fragile. Lose one fragment and you lose the whole packet. Firewalls and middleboxes often drop fragments, and some hardware paths send fragments to the CPU.

In modern practice, TCP sets DF and uses Path MTU Discovery, or PMTUD. Instead of cutting the sofa up, the sender asks the doorways how wide they are. A router that cannot forward a too-big DF packet drops it. It then sends ICMP Destination Unreachable, Fragmentation Needed, which is type 3, code 4, and that message carries the next-hop MTU. In IPv6 the equivalent is ICMPv6 Packet Too Big, type 2. The sender lowers its path MTU to match. If those ICMP messages are blocked, large transfers stall. That failure is called a PMTU black hole.

You have four ways to fix a black hole. Allow the required ICMP messages. Clamp the TCP MSS on tunnels with `iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu`. Use a consistent MTU across the path. Enable PLPMTUD through `net.ipv4.tcp_mtu_probing`. In IPv6, only the source may fragment, and routers never do.

Use these commands to test the path. Each ping size is the payload, so the headers must be added to reach 1500 bytes.

```bash
ping -M do -s 1472 -c 2 target          # IPv4: 1472 + 8 (ICMP) + 20 (IP) = 1500; do = set DF
ping -6 -M do -s 1452 -c 2 target6      # IPv6: 1452 + 8 + 40 = 1500
tracepath target ; tracepath -6 target6  # discovers path MTU hop by hop
ip route get target ; ip link show | grep mtu ; ss -ti dst target | grep -o 'mss:[0-9]*\|pmtu:[0-9]*'
```

The IPv4 test sends 1472 bytes of payload. Add 8 for the ICMP header and 20 for the IPv4 header, and you reach 1500. The IPv6 test sends 1452 bytes, which plus 8 for ICMP and 40 for the IPv6 header also gives 1500. Run `tracepath` when you need the path MTU discovered hop by hop. If the largest working size is smaller than you expected, you have found a narrow door.

### 8. Configuring addresses on Linux

Linux address changes come in two kinds, and mixing them up causes surprising outages. Runtime changes apply now, but they are lost on reboot. Persistent changes live in configuration files.

```bash
# Manual, runtime-only (lost on reboot):
sudo ip addr add 10.23.2.4/24 dev ens4
sudo ip link set ens4 up
sudo ip route add default via 10.23.2.1 dev ens4
sudo ip addr del 10.23.2.4/24 dev ens4
ip -br addr ; ip -4 addr show dev ens4 ; ip addr show dev ens4 scope global
# Multiple addresses on an interface (secondary), labels:
sudo ip addr add 10.23.2.5/24 dev ens4 label ens4:vip
# Persistent: Netplan (Ubuntu), NetworkManager (nmcli), systemd-networkd, or distribution files
```

The first block adds an address, brings the interface up and sets the default route. The `del` line removes the address again. If you need a second address on the same interface, give it a label such as `ens4:vip`.

If you run Ubuntu, Netplan reads YAML files. The example below sets two addresses, a default route, a DNS server and an MTU of 9000.

```yaml
# /etc/netplan/60-fabric.yaml   (apply: sudo netplan try; sudo netplan apply)
network:
  version: 2
  ethernets:
    ens4:
      dhcp4: false
      addresses: [10.23.2.4/24, "2001:db8:100:1::4/64"]
      routes:
        - to: default
          via: 10.23.2.1
      nameservers: {addresses: [10.23.0.2]}
      mtu: 9000
```

Apply it with `sudo netplan try` and then `sudo netplan apply`. Other systems use NetworkManager, systemd-networkd or distribution files.

```bash
nmcli device status ; nmcli connection show
sudo nmcli connection modify "Wired connection 1" ipv4.addresses 10.23.2.4/24 ipv4.gateway 10.23.2.1 ipv4.method manual
sudo nmcli connection up "Wired connection 1"
```

The `modify` command sets the address, gateway and manual method, and `up` applies them.

Check three things after any change, because each of them fails quietly. The subnets must not overlap on the host, because overlapping prefixes on two interfaces lead to ambiguous routing. The mask must match the network's, since a /16 on a /24 network makes the host ARP for off-link addresses. Only one DHCP server should answer per subnet. Addresses on different interfaces can coexist, and the kernel picks the interface by longest prefix match, then by metric, as chapter 2.5 explains.

### 10. Practice problems (with answers)

Work these by hand first, and then check your answers with `ipcalc` or Python. If you get a result that differs from the answer, recheck the block size before anything else. Almost every wrong answer comes from using the wrong block size, so that is the first place to look.

1. Convert 203.0.113.77 to binary. **A:** `11001011.00000000.01110001.01001101`.
2. Convert 10101100.00010000.00000001.00000101 to dotted decimal. **A:** 172.16.1.5.
3. What prefix length does the mask 255.255.240.0 give? **A:** /20 (8+8+4).
4. What is the mask for /27? **A:** 255.255.255.224.
5. For `192.168.10.77/27`, find the network, broadcast, usable range and host count. **A:** 192.168.10.64 / .95 / .65–.94 / 30.
6. For `172.20.133.9/21`, find the network, broadcast and host count. **A:** 172.20.128.0 / 172.20.135.255 / 2,046.
7. Find the network and broadcast of `10.1.200.15/18`. **A:** Mask 255.255.192.0 (third octet block 64): 200 in 192–255 → network 10.1.192.0, broadcast 10.1.255.255.
8. Are `10.20.37.130` and `10.20.40.5` in the same /22? **A:** 37 is in 36–39, 40 is in 40–43: different subnets.
9. How many /26 subnets fit in a /22, and how many hosts would you get in each one? **A:** 16 subnets, 62 hosts each.
10. What is the smallest prefix that holds 500 hosts? **A:** /23 (510 usable).
11. Give the broadcast address of 192.168.1.130/25. **A:** Block 128: network .128, broadcast 192.168.1.255.
12. A /29 has how many usable addresses? What are the network and broadcast addresses for 10.0.0.37/29? **A:** 6 usable; network 10.0.0.32, broadcast 10.0.0.39.
13. Summarise 172.16.8.0/24 through 172.16.15.0/24. **A:** Third octets 8–15 = 8 blocks aligned on 8 → 172.16.8.0/21.
14. Can 10.0.2.0/24, 10.0.3.0/24 and 10.0.4.0/24 be summarised into one prefix? **A:** Not exactly: 2–3 form 10.0.2.0/23; 4 is separate; the single covering prefix 10.0.0.0/21 would also include 10.0.0.0, 10.0.1.0, 10.0.5–7 (over-summarisation).
15. Split 192.168.0.0/24 into four equal subnets. **A:** .0/26, .64/26, .128/26, .192/26.
16. Using VLSM, allocate from 10.9.0.0/24 a subnet for 100 hosts, one for 50, one for 25, and two point-to-point links. **A:** /25 → 10.9.0.0/25; /26 → 10.9.0.128/26; /27 → 10.9.0.192/27; two /31 → 10.9.0.224/31, 10.9.0.226/31; free 10.9.0.228 – .255.
17. Identify 169.254.12.9, 100.64.3.4, 192.0.2.8, 224.0.0.5 and 127.0.1.1. **A:** Link-local, CGNAT shared space, documentation, OSPF multicast, loopback.
18. Compress `2001:0db8:0000:0000:0000:ff00:0042:8329`. **A:** `2001:db8::ff00:42:8329`.
19. Expand `fe80::1`. **A:** `fe80:0000:0000:0000:0000:0000:0000:0001`.
20. How many /64 subnets could you fit in a /48? In a /56? **A:** 65,536; 256.
21. What type is fd12:3456:789a::10? **A:** ULA (fd00::/8).
22. Form the link-local address for MAC 00:1a:2b:3c:4d:5e using EUI-64. **A:** Flip the U/L bit so that 00 becomes 02, then insert ff:fe → `fe80::21a:2bff:fe3c:4d5e`.
23. Is 2001:db8:100:1::10 inside 2001:db8:100::/48? Is it inside 2001:db8:100:2::/64? **A:** Yes; no.
24. What is the TCP MSS with IPv6 at MTU 1500? **A:** 1500 − 40 − 20 = 1440.
25. A Kubernetes cluster must support 500 nodes with 110 pods each. Size the pod CIDR. **A:** /24 per node → 500 × 256 = 128,000 addresses → /15 (131,072); round to /15 or /14 for growth.
26. Why can't one host carry 10.0.0.5/24 and 10.0.0.9/24 on two interfaces attached to different physical networks? **A:** Overlapping connected prefixes make routing ambiguous (the kernel picks by metric/order); use distinct subnets or policy routing.
27. A host has 192.168.1.50/24, but its gateway is configured as 192.168.0.1. What happens? **A:** The gateway is not on-link (not in the connected subnet), so the route cannot be installed ("Nexthop has invalid gateway") or the host will fail to ARP.
28. What happens if a host is given 10.0.0.10/16 on a network whose real mask is /24? **A:** It believes 10.0.1.x is on-link and ARPs for it (no answer): off-link destinations in that /16 fail; also the host may answer ARP for the wrong range.

### 12. Common mistakes

These mistakes come in three groups, and the first group is about counting. Forgetting to subtract the network and broadcast addresses leaves you short, and so does forgetting the cloud's reserved addresses. Mixing up block-size arithmetic in a non-last octet, or failing to align subnets to block boundaries, gives you ranges that do not fit the plan.

Summaries go wrong in two ways. Over-summarising covers addresses you do not own, and under-summarising leaves unaggregatable fragments. Overlaps cause the other big problems, especially where VPN, peering, Kubernetes and Docker defaults meet. Sizing Kubernetes pod ranges from node count alone is another trap, because it forgets the per-node pod CIDRs.

The last group is about links and IPv6. Using /30 where /31 would do is a common slip, and so is mismatching masks at the two ends of a link. Treating a /64 as wasteful and subnetting it smaller breaks SLAAC. Giving hosts addresses from the wrong scope is another mistake. In route commands, IPv6 link-local next hops need `dev` or a scope. Assuming NAT will fix overlaps is wrong unless you understand what breaks. Finally, do not assume that 100.64/10 or link-local addresses are routable across your WAN.

### 13. Interview angles

Interviewers return to the same ideas, so practise each of these on paper before you read an answer. The first two questions test arithmetic, and the rest test whether you can explain a design. Each item below pairs a question with its short answer. Say your reasoning aloud as you go, because interviewers listen for the method as much as for the number.

- "Subnet 10.0.0.0/16 into 100 subnets of equal size; give a few subnets and host counts." A /23 gives 128 subnets with 510 hosts each.
- "What is the broadcast address of 172.16.5.77/27? Is 172.16.5.100 in the same subnet?" The broadcast is 172.16.5.95, and the answer is no, because 172.16.5.100 sits in the 96–127 block.
- "How would you design the IP plan for a new 512-node GPU cluster with 8 rails and Kubernetes? What do you reserve for growth?"
- "Why is the pod CIDR hard to change later? How do you avoid overlaps with on-prem and with VPC peering?"
- "How many addresses are in a /64? Why not subnet below /64?"
- "What is a link-local address, and why does the default gateway use it in IPv6?"
- "Explain CIDR and summarisation. Why does the Internet need them?"
- "What is path MTU discovery, and what happens when ICMP is blocked?"
- "Why use /31 on point-to-point links? What about unnumbered interfaces?"

### Checkpoint questions (20)

<details>
<summary>1. How many bits are in an IPv4 address versus an IPv6 address, and what are the nine valid non-zero mask octet values?</summary>

If you count the bits, an IPv4 address has **32 bits**, written as four octets in dotted decimal. An IPv6 address has **128 bits**, written as eight 16-bit hextets in hexadecimal. A subnet mask is a run of leading `1` bits, so every mask octet must be one of `{0, 128, 192, 224, 240, 248, 252, 254, 255}`.
</details>

<details>
<summary>2. Why do standard IPv4 subnets provide `2^h - 2` usable host addresses, and what are the exceptions (`/31`, `/32`, and cloud subnets)?</summary>

A standard subnet with `h` host bits reserves two addresses. The **all-zeros** host address is the **network address**, and the **all-ones** host address is the **directed broadcast address**. The exceptions are the **`/31` point-to-point links** (RFC 3021), which have `2` usable addresses and no network or broadcast overhead, and the **`/32`**, which is a single-address host or loopback route. Cloud VPC subnets reserve more. GCP, for example, reserves 4 addresses per subnet: the network address, the default gateway, the second-to-last address and the broadcast address.
</details>

<details>
<summary>3. Explain the fast "block-size" method for finding the network and broadcast addresses of `192.168.10.77/27` and `172.20.133.9/21`.</summary>

For `192.168.10.77/27`, the mask is `255.255.255.224` in the fourth octet, so the block size is `256 - 224 = 32`. The multiples of 32 are `0, 32, 64, 96`, and `77` falls in the `64` block. That gives network `192.168.10.64`, broadcast `192.168.10.95` (`96 - 1`) and `30` usable hosts (`.65` to `.94`). For `172.20.133.9/21`, the split falls in the third octet with mask `248`, so the block size is `256 - 248 = 8`. The multiples of 8 are `..., 128, 136`, and `133` falls in the `128` block. That gives network `172.20.128.0`, broadcast `172.20.135.255` and `2,046` usable hosts.
</details>

<details>
<summary>4. How do you test whether two IPv4 addresses (`10.20.37.130` and `10.20.40.5`) belong to the same `/22` subnet, and what is a wildcard mask?</summary>

You AND each address with the `/22` mask, `255.255.252.0`, whose third-octet block size is `4`. The address `37` falls in the block `36..39`, which is `10.20.36.0/22`. The address `40` starts the next block, `40..43`, which is `10.20.40.0/22`. So the two addresses are in different subnets. A **wildcard mask** is the bitwise inverse of the subnet mask. For `/22` it is `0.0.3.255`, and routers use it in OSPF `network` statements and ACLs.
</details>

<details>
<summary>5. What is Variable-Length Subnet Masking (`VLSM`), and what are its four allocation rules?</summary>

**VLSM** divides a parent CIDR block into child subnets with different prefix lengths, sized to each segment's needs. The four rules are these. Allocate the **largest subnets first**. **Align** each subnet's starting address to a multiple of its block size. Never let ranges **overlap**. Leave contiguous unallocated blocks for future growth.
</details>

<details>
<summary>6. What is route summarization (aggregation), why does it matter in data-center BGP fabrics, and why can `10.0.1.0/24` + `10.0.2.0/24` NOT be summarized into a `/23`?</summary>

Route summarization replaces several contiguous, block-aligned prefixes with one shorter covering prefix. For example, `192.168.4.0/24` through `7.0/24` become `192.168.4.0/22`. This shrinks router FIB tables and hides link-flap churn inside a rack or pod. A `/23` has a third-octet block size of `2`, so it must start on an **even** number, such as `0, 2, 4`. The pair `10.0.1.0/24` and `10.0.2.0/24` straddles the boundary between `10.0.0.0/23` and `10.0.2.0/23`, so it cannot become a single `/23`.
</details>

<details>
<summary>7. List the three RFC 1918 private IPv4 ranges, the RFC 6598 CGNAT range, the loopback range, and the APIPA link-local range.</summary>

- **RFC 1918 private:** `10.0.0.0/8`, `172.16.0.0/12` (from `172.16.0.0` to `172.31.255.255`) and `192.168.0.0/16`.
- **RFC 6598 CGNAT / shared space:** `100.64.0.0/10` (from `100.64.0.0` to `100.127.255.255`). Large Kubernetes Pod CIDRs often use it when RFC 1918 space is scarce.
- **Loopback:** `127.0.0.0/8`, where `127.0.0.1` is localhost and `127.0.0.53` is the `systemd-resolved` stub.
- **Link-local (APIPA):** `169.254.0.0/16`, which includes `169.254.169.254`, the cloud Instance Metadata Server.
</details>

<details>
<summary>8. State the two IPv6 address compression rules and why literal IPv6 addresses in URLs require square brackets.</summary>

The first rule drops **leading zeros** within each 16-bit hex group, so `0db8` becomes `db8` and `0000` becomes `0`. The second rule replaces at most **one** run of all-zero groups with `::`. Using `::` twice in one address is ambiguous, so it is illegal. When you write a URL, colons separate the port number, so a literal IPv6 address goes in brackets, as in `http://[2001:db8::10]:8080/`.
</details>

<details>
<summary>9. Match the key IPv6 prefixes to their address types: `::1/128`, `2000::/3`, `fc00::/7` (`fd00::/8`), `fe80::/10`, `ff00::/8`, `2001:db8::/32`, and `64:ff9b::/96`.</summary>

- `::1/128` is the loopback address.
- `2000::/3` is global unicast, which is publicly routable and starts with `2` or `3`.
- `fc00::/7`, in practice `fd00::/8`, is the Unique Local Address range (`ULA`). It is private, with a random 40-bit Global ID in a `/48`.
- `fe80::/10`, in practice `fe80::/64`, is link-local. Every interface gets one automatically, and it needs a `%iface` scope ID.
- `ff00::/8` is multicast, with `ff02::1` for all nodes and `ff02::2` for all routers.
- `2001:db8::/32` is reserved for documentation.
- `64:ff9b::/96` is the NAT64 well-known prefix.
</details>

<details>
<summary>10. Why are IPv6 LAN subnets almost always `/64` (except `/127` p2p and `/128` loopback), and how many `/64` subnets are in a `/48` site allocation?</summary>

SLAAC, Neighbor Discovery and RFC 7217 privacy addresses are all built around a 64-bit interface identifier. That makes 64 prefix bits plus 64 interface bits, which is 128 bits in total. A `/48` site prefix leaves `64 - 48 = 16` bits for the subnet ID. That gives **`2^16 = 65,536` `/64` subnets**. A `/56` gives `2^8 = 256` of them. Point-to-point router links use `/127` under RFC 6164, which helps prevent Neighbor Cache exhaustion attacks.
</details>

<details>
<summary>11. Why do IPv6 routing protocols and Router Advertisements use the router's `fe80::` link-local address as the default gateway next hop?</summary>

A link-local address is bound to the physical link. It does not change when the site's global unicast prefix (`2000::/3`) or ULA prefix is renumbered. Routing adjacencies and host default routes therefore stay stable through a renumbering.
</details>

<details>
<summary>12. Compare the 20-byte IPv4 header and the 40-byte IPv6 header.</summary>

If you compare the two, the IPv4 header is variable in length, from `20` to `60` bytes as set by `IHL`. It carries a header checksum that is recomputed at every router hop, and it has fragmentation fields in the header (`ID`, `DF`/`MF` and `Fragment Offset`). The IPv6 header is a fixed `40` bytes. It has **no header checksum**, relying on the L2 FCS and the L4 TCP or UDP checksums. It has **no in-network router fragmentation**, because only the source host fragments, using an extension header. It also has a 20-bit **Flow Label**, which is used with the 5-tuple in ECMP load-balancing hashes.
</details>

<details>
<summary>13. Where are the `DSCP` and `ECN` bits located in IPv4 and IPv6 headers, and how do AI RDMA fabrics use them?</summary>

Both headers keep them in an 8-bit byte, called TOS in IPv4 and Traffic Class in IPv6. The first `6` bits are **DSCP**, the Differentiated Services Code Point, which sorts traffic into QoS queues such as RoCEv2 RDMA, storage and management. The last `2` bits are **ECN**, Explicit Congestion Notification. The value `00` means non-ECT, `01` or `10` means ECT-capable, and `11` is **CE**, Congestion Experienced. Switches set CE when the queue depth passes a threshold. The NICs then slow their sending rate through DCQCN before the buffers overflow.
</details>

<details>
<summary>14. Why does `ping -M do -s 1472` test a 1500-byte IPv4 MTU while `ping -6 -M do -s 1452` tests a 1500-byte IPv6 MTU?</summary>

The `-s` flag sets only the ICMP payload size. In IPv4, the `1472` payload, plus the `8`-byte ICMP header and the `20`-byte IPv4 header, comes to `1500` bytes. In IPv6, the header is `40` bytes instead of `20`. So the `1452` payload, plus the `8`-byte ICMPv6 header and the `40`-byte IPv6 header, also comes to `1500` bytes.
</details>

<details>
<summary>15. How do you configure IPv4 and IPv6 addresses, routes, and MTU transiently (`ip`) versus persistently (`Netplan` and `nmcli`)?</summary>

For a transient change, use `sudo ip addr add 10.23.2.4/24 dev ens4`, `sudo ip link set ens4 mtu 9000 up` and `sudo ip route add default via 10.23.2.1 dev ens4`. For a persistent change on Ubuntu, add `addresses:`, `routes:`, `nameservers:` and `mtu: 9000` to `/etc/netplan/60-fabric.yaml`, then run `sudo netplan apply`. On RHEL or Rocky, run `sudo nmcli connection modify ...` and then `nmcli connection up ...`.
</details>

<details>
<summary>16. What happens if a host is configured with `192.168.1.50/24` and default gateway `192.168.0.1`?</summary>

The gateway `192.168.0.1` is outside the host's connected `192.168.1.0/24` subnet. The kernel knows it cannot reach that gateway directly at Layer 2 on this interface, so it rejects the route with `Error: Nexthop has invalid gateway`.
</details>

<details>
<summary>17. How do you size a Kubernetes cluster's Pod CIDR and Service CIDR for a 1,024-node GPU cluster?</summary>

If you keep the standard kubelet `maxPods = 110`, Kubernetes gives each node a **`/24` (`256` IPs)** Pod CIDR slice. For `1,024` nodes, you need `1024 * 256 = 262,144` IPs, which is a **`/14` block**, such as `10.64.0.0/14`. A `/13` leaves 2x growth headroom. The Service ClusterIP CIDR needs its own non-overlapping `/16`, which holds `65,534` IPs, such as `10.96.0.0/16`.
</details>

<details>
<summary>18. How are GKE VPC-native Pod and Service IPs allocated in Google Cloud, and why must you plan secondary ranges carefully?</summary>

GKE VPC-native clusters take Node IPs from the subnet's primary CIDR range. They take Pod IPs and Service IPs from **alias IP secondary ranges** on the VPC subnet. GKE reserves a `/24` (`256` IPs) from the Pod secondary range for every node, at the default limit of 110 pods per node. So a `/20` secondary range (`4,096` IPs) caps the cluster at `16` nodes.
</details>

<details>
<summary>19. How should the 8 GPU back-end NICs ("rails") on an 8-GPU server be numbered in a rail-optimized AI fabric?</summary>

Give each rail index `r` in `0..7` its own deterministic address block. Examples are `10.100.<rail>.<node>/24`, a `/21` per rail with per-rack `/26`s, or `/31` point-to-point links from host to leaf. Then GPU `r` on every node connects to the rail `r` leaf switches. If you read `10.100.5.42` in a log, you know at once that this is **Rail 5 (GPU 5), Node 42**.
</details>

<details>
<summary>20. What are the seven golden rules of cluster IP address planning (IPAM)?</summary>

The seven rules are these. (1) Keep the plan **hierarchical and aligned** on power-of-two block boundaries, so routes summarize cleanly. (2) Keep it **strictly non-overlapping** with corporate LANs, VPNs, peered VPCs and container defaults. (3) Give each block **one dedicated purpose**, such as OOB BMC, in-band management, storage, per-rail compute, Pods, Services, loopbacks or `/31` links. (4) Size it for **4x growth**. (5) Use a **deterministic encoding** of rack, rail and node in the octets. (6) Track everything in a **single source-of-truth IPAM**, such as NetBox. (7) Be **dual-stack or IPv6-ready** where Pod and container scale demands it.
</details>

## 2.5 Routing on a host: routing tables, default gateways and forwarding

### 1. The routing decision

![Host routing: decision, table and rules](/img/linux-prelims/62f-host-routing.jpg)

*Figure: The routing decision, reading ip route, and routing tables and rules.*

Suppose a packet is about to leave your server for a remote address. Before it leaves, the kernel has to decide where it goes, much as a driver at a junction has to choose a road. Every outgoing packet a host creates, and every packet it forwards, triggers a **route lookup** in the kernel's FIB (Forwarding Information Base). The FIB is simply the kernel's table of routes, organised for fast searching. The kernel takes the destination address, and often the source address, input interface, TOS/DSCP and mark. From those it finds the next hop and the outgoing interface.

The lookup ends in one of five outcomes.

- Local delivery: the destination is one of this host's own addresses, so the packet goes up the stack.
- On-link (connected) delivery: the destination sits in a subnet attached directly to an interface. The kernel resolves its MAC with ARP or NDP and sends the frame straight there.
- Via a gateway: the destination is elsewhere. The frame goes to the gateway's MAC, which ARP or NDP resolves, while the destination IP stays unchanged. The gateway continues the process.
- Special action: the packet is dropped silently (`blackhole`), or rejected with ICMP (`unreachable`, `prohibit`), or handled by another route type.
- No route: the host reports `Network is unreachable` (`ENETUNREACH`).

The diagram shows the same decision in order. The rules pick a table, the lookup picks a route, and the route type decides what happens to the packet.

Keep these five outcomes in mind, because every command in this chapter is a way of finding out which one applies. When a packet misbehaves, ask which of the five it hit.

### 2. Reading the routing table

When a node cannot reach something, its routing table is the first place to look, the way you would check a map before blaming the car. You read it with `ip route show`. The commands below show the IPv4 main table, the IPv6 table, and every table on the machine.

```bash
ip route show                     # IPv4 main table (default view);  ip -4 route
ip -6 route show                  # IPv6
ip route show table all           # all tables (including local and any custom tables)
route -n ; netstat -rn            # legacy tools (net-tools): same information, older format
```

The example below comes from a GPU server with management and fabric NICs. Read each line from left to right.

```text
default via 10.20.0.1 dev eno1 proto dhcp src 10.20.0.45 metric 100
10.20.0.0/24 dev eno1 proto kernel scope link src 10.20.0.45 metric 100
10.100.0.0/24 dev ens1f0 proto kernel scope link src 10.100.0.45
10.100.1.0/24 dev ens2f0 proto kernel scope link src 10.100.1.45
10.30.0.0/16 via 10.20.0.254 dev eno1 proto static metric 50
172.17.0.0/16 dev docker0 proto kernel scope link src 172.17.0.1 linkdown
blackhole 192.0.2.0/24 proto static
```

Each line starts with the destination prefix, where `default` means `0.0.0.0/0`. The attributes after it say how the route works. Read them as the directions that go with each destination. The table below explains each one.

| Attribute | Meaning |
|---|---|
| `via <gateway>` | Next-hop router address; absent for connected routes. The gateway must be reachable on a connected route (the kernel refuses `Nexthop has invalid gateway` otherwise). |
| `dev <if>` | Outgoing interface |
| `proto` | Who installed it: `kernel` (from an interface address), `dhcp`, `static`, `boot`, `ra` (IPv6 router advertisement), `bgp`, `ospf`, `zebra`/`bird`/`frr`, `redirect`, `unspec` |
| `scope` | `global` (via a gateway), `link` (on-link), `host` (this host) |
| `src <addr>` | **Preferred source address** the kernel uses for packets using this route |
| `metric <n>` | Preference among routes with the *same prefix*: lower wins |
| `linkdown` / `dead` | Interface has no carrier |
| `onlink` | Treat the gateway as on-link even if no connected prefix covers it (cloud /32 setups) |
| `mtu`, `advmss`, `initcwnd`, `rto_min` ... | Per-route TCP/path tuning (`ip route show` shows them) |
| `nexthop ... weight` | Multipath (ECMP) members |

Connected routes have no `via`, because their destinations are reached directly on that link. The kernel creates these routes for you, so you never have to write them by hand. When you assign an address with a prefix to an interface, the kernel adds a route marked `proto kernel scope link`. For example, `ip addr add 10.100.0.45/24 dev ens1f0` adds `10.100.0.0/24 dev ens1f0 ... src 10.100.0.45`. Deleting the address deletes the route.

#### Longest-prefix match and metrics

Several routes often match the same destination, so the kernel needs a rule for choosing one. Think of two signposts at a junction, one saying "town centre" and another saying "Mill Street, number 12". You follow the more specific one. The kernel applies these checks in order.

1. The longest prefix, the most specific route, wins. `10.30.0.0/16` beats `default`, and `10.30.5.0/24` beats `10.30.0.0/16`. The order of tables does not matter here.
2. If the prefix lengths are equal, the lowest metric wins, because the metric is the priority. If the metrics are also equal, the routes count as multipath only when they are configured that way. Otherwise the first installed route is used, and you should not rely on that.
3. Policy rules, covered below, can select a different table before any of this happens.

Here is a worked example. Suppose the destination is 10.30.7.8. Two routes match it: `10.30.0.0/16 via 10.20.0.254` and `default via 10.20.0.1`. The /16 wins because it is more specific, since it describes a smaller set of addresses. A destination of 8.8.8.8 matches only the `default` route, so it has no competition.

Try one more case, this time with a tie. Imagine two routes to the same /24 prefix, one with metric 100 and one with metric 200. The kernel uses the one with metric 100. If its interface loses carrier, that route stops being usable and the metric 200 route takes over without anyone touching the table. This is why metrics are the usual way to describe "primary" and "backup" paths on a host.

#### The default gateway

The default route matches everything that no more specific route covers. It is the "everywhere else" sign. Its next hop is the default gateway. By convention the gateway is the first usable address in the subnet, such as 10.20.0.1, but that is only a convention. Without a default route, a host reaches only its connected and static destinations.

Multiple default routes are a common accident on multi-NIC servers, often because each NIC gets one from DHCP. Picture two signposts that both say "everywhere else", pointing in different directions. With equal metrics, the kernel uses the first one. With different metrics, it uses the lowest. If the preferred NIC goes down, the other one takes over, and replies that arrive on the wrong NIC may be dropped by `rp_filter`. Keep exactly one default route per routing table, and reach other networks with specific routes or policy routing.

```bash
ip route show default
ip route replace default via 10.20.0.1 dev eno1 metric 100        # idempotent set
ip route del default via 10.99.0.1 dev ens1f0                      # remove an unwanted default
```

The `replace` form is idempotent, which means running it twice leaves the same result as running it once. That makes it safe in a script that may be run again after a failure. Use it when a script sets the default route.

#### `ip route get`: ask the kernel

Reading the table tells you what should happen. `ip route get` tells you what will happen, because it runs the real lookup, the same one the kernel does for a live packet. It is the difference between reading a recipe and tasting the dish.

```bash
ip route get 10.30.7.8                       # 10.30.7.8 via 10.20.0.254 dev eno1 src 10.20.0.45 uid 1000
ip route get 10.100.1.77                     # on-link: 10.100.1.77 dev ens2f0 src 10.100.1.45
ip route get 8.8.8.8 from 10.100.0.45 iif lo # what if the source were this address? (outputs route for policy routing)
ip route get 10.30.7.8 mark 0x10             # firewall mark (used with policy rules)
ip -6 route get 2001:db8::1
```

The first command returns a gateway, the second is on-link, and the third asks what would happen if the source were `10.100.0.45`, which matters for policy routing. `ip route get` reports the chosen device, gateway and **source address**, which makes it the single most useful debugging command in this chapter. When a route looks right but traffic still goes the wrong way, ask the kernel with `ip route get` before you change anything.

### 3. Routing tables, rules and special routes

A single routing table is not enough for a server with several networks, because one list cannot express "traffic from this NIC goes this way". So Linux keeps several. Each table has a number. Names for some of them live in `/etc/iproute2/rt_tables`. Linux has up to 2^32 routing tables in total.

| Table | ID | Content |
|---|---|---|
| `local` | 255 | Routes for local and broadcast addresses (`local 10.20.0.45 dev eno1`, `broadcast ...`, `local 127.0.0.0/8 dev lo`), maintained by the kernel; consulted first |
| `main` | 254 | The ordinary table: what `ip route` shows by default; where connected, static, DHCP and daemon-installed routes live |
| `default` | 253 | Usually empty fallback |
| custom (e.g. 100, 200, `fabric0`) | 1-252, 256+ | Used by policy routing: one table per NIC/tenant/VRF |

When you look at the `local` table, you see the addresses the kernel treats as its own. The routing policy database, managed with `ip rule`, is a prioritised list. It decides which table or tables to consult, based on source address, destination, incoming interface, TOS, fwmark, uid and so on. It is like a receptionist's checklist of which department to ask first. The default rules look like this:

```text
$ ip rule show
0:      from all lookup local
32766:  from all lookup main
32767:  from all lookup default
```

Read the rules from the top, the way the kernel does. They send lookups to `local`, then `main`, then `default`, in that order. Custom rules with a lower number have higher priority, and they add source-based routing. For example, `ip rule add from 10.100.1.45/32 table 101` followed by `ip route add default via 10.100.1.1 dev ens2f0 table 101` makes traffic sourced from that address use its own default gateway. Chapter 2.24 covers this in more depth. The kernel's routing cache was removed in 3.6, so lookups use the FIB trie directly, and each route carries its own attributes.

Follow one packet through those rules to see why they matter. A reply sourced from 10.100.1.45 reaches the lookup. The kernel walks the rules in priority order. The custom rule matches the source address, so the lookup goes to table 101 and finds the default route there. A reply from any other source skips that rule, falls through to `main`, and takes the ordinary default route. Same machine, same destination, two different roads, decided purely by who the packet says it is from.

#### Special route types

Sometimes you want a destination dropped, rejected or treated as local, instead of sent to a gateway. A route does not always have to be a direction. It can also be a "do not go there" sign. The commands below add those special route types.

```bash
sudo ip route add blackhole 192.0.2.0/24            # silently drop (used for summary routes, security, avoiding loops)
sudo ip route add unreachable 198.51.100.0/24       # drop + ICMP host unreachable
sudo ip route add prohibit 203.0.113.0/24           # drop + ICMP administratively prohibited
sudo ip route add throw 10.9.0.0/16 table 101       # in a table, "stop looking in this table"
sudo ip route add local 10.200.0.1/32 dev lo        # make an address local (anycast/VIP on loopback)
ip route show type blackhole
```

Each type treats the packet differently, and the difference is in what the sender hears back. A blackhole drops it silently, which suits summary routes, security and avoiding loops. The sender simply gets no answer. An unreachable route drops it and sends back an ICMP host unreachable. A prohibit route drops it and sends back an ICMP administratively prohibited message. A `throw` route tells the lookup to stop looking in that table. A `local` route makes an address local, which is how you place an anycast or VIP address on loopback.

#### Loopback, VIPs and dummy interfaces

`lo` carries `127.0.0.1/8` and `::1`. This is the loopback interface, a virtual one that always stays up and exists only inside the host. Any `127.x.y.z` address counts as local, so services can bind distinct loopback addresses. systemd-resolved uses 127.0.0.53. Hosts often add service or router-ID addresses as `/32` addresses on `lo` or on a `dummy` interface. For example, `ip link add dummy0 type dummy; ip addr add 10.255.0.45/32 dev dummy0` creates one. These addresses stay up whatever happens to physical links, which is why BGP and BGP-unnumbered designs advertise them (chapter 2.16). To see the addresses the kernel treats as local, run `ip route show table local`.

#### Adding and deleting routes by hand

The default route is not always enough. Suppose your host is on `10.23.2.0/24`, and you need to reach `192.168.45.0/24`. You know that the host at `10.23.2.44` can route to that network. Add a route that sends that traffic to the router. You are telling the kernel: for that destination, use this door instead of the default one.

```
# ip route add 192.168.45.0/24 via 10.23.2.44
```

To delete the route, you do not need to name the router:

```
# ip route del 192.168.45.0/24
```

Routes are often harder than they look. The return path matters too. Hosts on `192.168.45.0/24` must have a way back to `10.23.2.0/24`, or your new route is useless. A route is only half of a conversation. Replies need a road too.

To remove the default gateway, run `ip route del default`. To set it again, run `ip route add default via gw-address dev interface`. The `gw-address` must be an address in a subnet already attached to one of your interfaces.

Keep it simple where you can. Give local hosts only a default route. When you need several subnets, let the routers that act as default gateways do the routing between them.

### 4. Choosing the source address

![Source address, multiple interfaces and static routes](/img/linux-prelims/62g-source-addr-multihome-static.jpg)

*Figure: Source address selection, weak host model, rp_filter, asymmetric routing and static routes.*

Suppose a server has several addresses and an application opens a connection. Which address does the packet carry as its source? The receiver will use that address to reply, so a wrong choice means the reply may never come back. For a packet the host generates itself, the kernel follows a fixed order. If the application bound a specific address, the kernel uses that address. If not, it uses the route's `src`, when one is set. If neither applies, it uses the primary address of the output interface, in the same subnet as the next hop. `ip addr` marks the primary address and labels the others `secondary`.

For IPv6, RFC 6724 rules choose among the candidate addresses. They match scope, prefer public over temporary addresses according to `use_tempaddr`, and look at the longest common prefix.

These rules have practical results that you can predict. A packet to the Internet leaves through the default-gateway NIC, with that NIC's address. Traffic to a connected subnet uses the address on that subnet. If two NICs share a subnet, which is bad practice, either one may be used. An application that binds `0.0.0.0` gets the chosen source for each destination. A service that must answer from one particular address has to bind to it, or you need policy routing so that replies take the correct path.

The `src` attribute pins the source for a route. For example, `ip route add 10.30.0.0/16 via ... src 10.20.0.45` does that. DHCP and NetworkManager often set it for you. If replies leave with the wrong source address, check the bound address first, then the route's `src`.

### 5. Multiple interfaces: weak host model, rp_filter and asymmetric routing

Consider a server with two NICs on two subnets. A request arrives on NIC B, addressed to B's address, and the reply leaves through NIC A. That happens because Linux uses the weak host model for IPv4. In plain words, "weak host" means the machine thinks of its addresses as belonging to the whole host, not to one particular card. The kernel accepts a packet addressed to any of its local addresses, on any interface. Subject to the ARP policies in chapter 2.3, it may also answer from any interface.

Routing for replies depends only on the destination, unless policy routing says otherwise. The reply therefore follows the main table. It may leave NIC A with A's source address, or leave NIC A with B's address. The client or an intermediate firewall may drop that reply, and the host itself may drop it on input. This is asymmetric routing. The request came in one door and the answer went out a different one.

Reverse path filtering (`rp_filter`) is a check that drops packets whose source address would not route back out the interface they arrived on. It is a guard that asks, "if I wanted to answer this sender, would I use the door they came through?" If the answer is no, the guard assumes the source address is forged. The modes below control how strict that check is.

| `net.ipv4.conf.<if>.rp_filter` | Behaviour |
|---|---|
| 0 | No source validation |
| 1 | **Strict**: the best route back to the source must use the same interface (RFC 3704 strict) |
| 2 | **Loose**: the source must be reachable via *any* interface |

The effective value for an interface is the maximum of `conf.all.rp_filter` and `conf.<if>.rp_filter`. Many distributions default to strict (1) or loose (2). On a multi-homed server with per-NIC subnets and asymmetric flows, such as rails, storage and VIPs, strict mode causes silent drops. Those drops look like packet loss in `ethtool`. You can find them with `nstat -z | grep -i IPReversePathFilter`, or in the `IPReversePathFilter` counter in `/proc/net/netstat`. Set `rp_filter` to 2 (loose) or 0 where that fits, and use policy routing so that replies leave the same NIC the requests arrived on.

The commands below read the settings and counters, and turn on logging for impossible source addresses.

```bash
sysctl net.ipv4.conf.all.rp_filter net.ipv4.conf.default.rp_filter net.ipv4.conf.eth0.rp_filter
nstat -az | egrep 'IPReversePathFilter|IpInAddrErrors'
sudo sysctl -w net.ipv4.conf.all.log_martians=1        # log packets with impossible sources (see dmesg)
```

#### Diagnosing "SSH works on NIC A but not NIC B"

When SSH works on one NIC but not on the other, work through these checks. Each one narrows down the cause, and the order is deliberate, from the cheapest question to the more detailed one.

1. Start with `ip addr`, `ip route` and `ip rule`. Are both NICs configured, on distinct subnets, with one default gateway?
2. From a client on subnet B, `ping` the server's B address. On the server, run `sudo tcpdump -ni any host <client> and icmp`. Do the requests arrive, and on which interface do the replies leave?
3. Run `ip route get <client IP> from <B address>`. Does the reply leave on NIC B? If not, add policy routing.
4. Check `nstat` for `IPReversePathFilter`, and relax `rp_filter`.
5. Check the ARP behaviour (`arp_ignore` and `arp_announce`), so that the right NIC answers ARP for the right address.

If the reply leaves on the wrong NIC, fix the routing with policy routing before you relax `rp_filter`.

### 6. Static routes and persistence

Suppose you add a route by hand, reboot the server, and the route is gone. That is expected, because routes added with `ip route add` disappear on reboot or when the interface is reconfigured. They live only in the kernel's memory. To keep a route, put it in the network manager your distribution uses. The Netplan file below sets a default route and a static route on `eno1`. It also gives `ens1f0` its own table with a source rule.

```yaml
# Netplan (Ubuntu): /etc/netplan/60-routes.yaml
network:
  version: 2
  ethernets:
    eno1:
      addresses: [10.20.0.45/24]
      routes:
        - to: default
          via: 10.20.0.1
        - to: 10.30.0.0/16
          via: 10.20.0.254
          metric: 50
    ens1f0:
      addresses: [10.100.0.45/24]
      routing-policy:
        - from: 10.100.0.45
          table: 101
      routes:
        - to: default
          via: 10.100.0.1
          table: 101
```

The other managers use different files and commands. The block below shows the NetworkManager and systemd-networkd forms, and where DHCP-learned routes come from.

```bash
sudo nmcli connection modify eno1 +ipv4.routes "10.30.0.0/16 10.20.0.254 50"      # NetworkManager
sudo nmcli connection modify eno1 ipv4.never-default no ; sudo nmcli connection modify ens1f0 ipv4.never-default yes   # keep a NIC from installing a default route
# systemd-networkd:  [Route] Destination=10.30.0.0/16 Gateway=10.20.0.254 Metric=50   in /etc/systemd/network/*.network
# DHCP-learned routes: dhclient / NM take them from DHCP options (3 router, 121 classless static routes)
```

On a cluster, you do not want to repeat this by hand on every node, because one forgotten node becomes the odd one out that fails later. Push the same routes with configuration management, such as the Ansible `ansible.builtin.template` module for netplan or the `systemd-networkd` role. Check them after boot with an audit (chapter 1.28). Dynamic routing daemons such as FRR and BIRD install routes with their own `proto`, and at scale they replace static configuration (chapters 2.13 to 2.16).

Until a route is persisted, the commands below change only the running system. They cover adding, changing, deleting and watching routes.

```bash
ip route add 10.30.0.0/16 via 10.20.0.254            # add
ip route change 10.30.0.0/16 via 10.20.0.253         # change next hop
ip route replace 10.30.0.0/16 via 10.20.0.253 dev eno1 metric 50      # add or replace (preferred in scripts)
ip route del 10.30.0.0/16                            # delete (no need to specify gateway)
ip route flush dev ens1f0                            # remove all routes of a device (careful)
ip route add 10.31.0.0/24 dev ens2f0 src 10.100.1.45                 # on-link route with source pin
ip route add 10.32.0.0/24 via 10.100.1.254 onlink dev ens2f0         # gateway not in a connected subnet (cloud, /32 hosts)
ip -6 route add 2001:db8:200::/48 via fe80::1 dev eno1               # IPv6 needs dev with link-local next hop
ip monitor route                                      # watch route changes live (netlink events)
```

Use `ip route replace` in scripts, because it adds the route or updates an existing one. Treat `ip route flush` with care, since it removes every route on a device.

### 7. Linux as a router: forwarding

![Linux as a router, ECMP and diagnosing routing](/img/linux-prelims/62h-linux-router-ecmp-diagnose.jpg)

*Figure: ip_forward, ECMP, containers and Kubernetes routing, and routing diagnosis.*

Suppose a lab subnet needs to reach another network through this server. By default, a Linux host does not forward packets between its interfaces. It behaves as an end system, which is a machine that sends and receives its own traffic but does not carry other people's. To make it a router, you turn forwarding on, usually with the `ip_forward` setting.

```bash
sysctl net.ipv4.ip_forward net.ipv6.conf.all.forwarding           # 0 = host, 1 = router
sudo sysctl -w net.ipv4.ip_forward=1                               # or per interface: net.ipv4.conf.<if>.forwarding
echo 'net.ipv4.ip_forward = 1' | sudo tee /etc/sysctl.d/90-forward.conf ; sudo sysctl --system
```

The value 0 means host and 1 means router. The `tee` line writes the setting to a file in `/etc/sysctl.d`, so it persists, and `sysctl --system` loads it.

If you turn on forwarding and traffic still does not pass, check the firewall FORWARD policy first. Forwarding changes how the host behaves. The host now routes packets whose destination is not local, decrementing the TTL and rewriting the L2 header. IPv6 forwarding changes how router advertisements are accepted, and `accept_ra=2` is needed to keep SLAAC while forwarding. Both `rp_filter` and ICMP redirect handling matter now. The firewall FORWARD chain, which is the nftables `forward` hook, governs transit traffic, and its default policy is `DROP` under Docker. NAT, usually added as a masquerade rule, lets a private network share one address.

A short example shows what forwarding changes. Imagine a host with one interface on 10.1.0.0/24 and another on 10.2.0.0/24. Before forwarding is on, a packet arriving for 10.2.0.2 on the first interface is discarded, because that address is not the host's own. After forwarding is on, the same packet is looked up, its TTL goes down by one, a new frame header is built, and it leaves on the second interface. The host has quietly become a router, and nothing in the packet itself changed except those two fields.

The commands below build a minimal NAT router with nftables. For the iptables syntax, see chapter 2.23.

```bash
# Minimal NAT router (nftables); replace names. For iptables syntax see chapter 2.23.
sudo nft add table ip nat
sudo nft 'add chain ip nat postrouting { type nat hook postrouting priority 100 ; }'
sudo nft add rule ip nat postrouting oifname "eno1" masquerade
```

Forwarding shows up in several roles, and it helps to recognise them. A host can be a gateway for a lab subnet, a bastion or NAT instance, a VPN or WireGuard concentrator, or a software router that runs FRR. Kubernetes nodes forward pod traffic through the kernel. kubeadm and the container runtimes require `ip_forward=1`, and `br_netfilter` with `net.bridge.bridge-nf-call-iptables=1` lets iptables see bridged pod traffic. A software router at high packet rates needs NIC multi-queue and IRQ affinity, and often XDP/DPDK or a hardware router. Per-core forwarding on a modern kernel is on the order of a few Mpps.

#### ICMP redirects and source routing

A router sends an ICMP Redirect when it forwards a packet out the same interface it arrived on, to a next hop on the sender's own subnet. It is the router saying, "you did not need to ask me, the better door is right next to you." The message says, in effect, use gateway X for that destination. The host may then install a cached host route marked `proto redirect`. Redirects are mostly a legacy feature that complicates security and troubleshooting. Production hosts turn them off with `net.ipv4.conf.all.accept_redirects=0`, `send_redirects=0` and `secure_redirects=0`. Do the same for IP source routing, which is an attack vector, with `accept_source_route=0`. To check these settings, run `sysctl -a | grep -E 'redirects|source_route'`.

### 8. Multipath (ECMP) routes

Suppose two links lead to the same destination, and both cost the same. It would be wasteful to leave one idle. A multipath route lets the host use both. A route can have several equal-cost next hops. The kernel picks one next hop per flow, using a hash, so that the packets of a flow stay in order. A hash is a quick calculation that turns details of a packet into a number, so the same flow always lands on the same path.

```bash
sudo ip route add 10.200.0.0/16 \
   nexthop via 10.100.0.1 dev ens1f0 weight 1 \
   nexthop via 10.100.1.1 dev ens2f0 weight 1
ip route show 10.200.0.0/16
sysctl net.ipv4.fib_multipath_hash_policy    # 0 = L3 (src/dst IP), 1 = L4 (5-tuple), 2 = inner L3 for encapsulated, 3 = custom fields
sysctl net.ipv4.fib_multipath_use_neigh      # skip next hops whose neighbour is failed
```

If you want flows spread across your links, the hash policy is the first setting to check. It decides what the kernel hashes, which means which details of the packet feed the calculation. Policy `0` hashes the source and destination IP. Policy `1` hashes the 5-tuple. Policy `2` hashes the inner L3 header of encapsulated traffic, and policy `3` uses custom fields. The `fib_multipath_use_neigh` setting skips next hops whose neighbour has failed.

L3-only hashing has a weakness. Every connection between the same two hosts uses the same path, because there is no port entropy. Entropy here just means variety. If every input to the hash is identical, the output is identical too. That is why data-centre fabrics hash on the full **5-tuple**, with policy 1. In AI clusters with RDMA, the UDP source port varies per queue pair to give the fabric entropy. NCCL even sets multiple QPs per connection for the same reason (chapter 2.20 and Part 12).

Host-level ECMP across NICs is usually done with a bond (L2, chapter 2.12) or with per-rail routing. A default multipath route is not the usual choice, unless the design explicitly wants L3 ECMP with BGP to the host.

### 10. Containers, VMs and Kubernetes: more routing tables than you think

Each network namespace has its own interfaces and routing tables (chapter 2.25). A namespace is a separate copy of the network stack, a bit like a separate apartment with its own front door. So a pod's routing table is separate from the table on the node it runs on. A pod's namespace has a default route through the CNI's gateway, which is the host-side veth peer or bridge address. The node holds routes to each pod's /32 or /24. Those routes may go through overlay tunnel devices (VXLAN, Geneve, IPIP), or they may be BGP-advertised pod prefixes, as in Calico and Cilium native routing.

When traffic fails between pods or to the Internet, check the routes in both namespaces, because the fault may be on either side. Run `kubectl exec ... -- ip route` for the pod, or `nsenter -t <pid> -n ip route`. On the node, run `ip route | grep -E 'cali|cni|flannel|cilium|vxlan'`. Pods with `hostNetwork: true` use the node's tables instead, so if you see the node's routes inside such a pod, that is why.

Docker's `docker0` (172.17.0.0/16) appears as a connected route, and it can collide with real networks. To avoid the collision, change `default-address-pools` in `/etc/docker/daemon.json`. Cloud VMs have routes that the cloud manages: a default route via the subnet gateway, `/32` host routes with `onlink`, and cloud route tables outside the VM (chapter 2.32). If you find one of these routes on a cloud VM, leave it in place, because you did not create it and the cloud manages it.

### 11. Diagnosing routing problems

When a host cannot reach a destination, you can work through the diagram from the top. Each branch names the next check you run, from the route, to the neighbour, to the packets on the wire. If your first check shows a sensible route, move on to the neighbour check. Following the order stops you from jumping to a favourite theory.

The checklist below lists the commands for these checks. They are `ip -br addr`, `ip -br link`, `ip route show table all`, `ip rule show`, `ip route get <dest> [from <src>]`, `ip neigh`, `sysctl net.ipv4.conf.all.rp_filter net.ipv4.ip_forward`, `ss -tn`, `tracepath`, `mtr -n`, `sudo tcpdump -ni any`, `nstat -z | grep -i drop`, `nft list ruleset` and `conntrack -L`.

Document the intended routing for each class of server. Then automate an audit that compares the actual routes with the intended ones.

### 14. Common mistakes

These mistakes are all easy to make, because each one looks reasonable when you make it. The most common mistake is adding two or more default routes, or a default route on every NIC that DHCP configures. A gateway that is not on a connected subnet is another. So is a mask that disagrees with the real network. Overlapping prefixes on different interfaces cause trouble when you do not understand the metric and longest-prefix rules.

Forgetting the return path is a mistake too. A route to a remote network does not work if the remote side has no route back. Relying on routes added with `ip` is another mistake, because those routes vanish on reboot.

Leaving `rp_filter` strict on multi-homed hosts causes silent drops. Leaving ICMP redirects enabled on production machines is another mistake. Enabling forwarding without reviewing the firewall FORWARD policy, NAT and `rp_filter` causes trouble as well. Debugging with `ping` alone hides which interface and source address were used. Finally, forgetting that containers and namespaces have their own routing tables sends you looking in the wrong place. If a fix does not change the behaviour, check which namespace and interface the traffic really uses.

### 15. Interview angles

- How does a Linux host decide where to send a packet? What if two routes match? A good answer covers longest prefix, metric, policy rules and tables.
- What does `default via 10.0.0.1 dev eth0` mean? What requirement does the gateway meet?
- A server has two NICs on two subnets and the reply goes out the wrong one. Why? How do you fix it? A good answer covers the weak host model, asymmetric routing, policy routing and `rp_filter`.
- What does `ip_forward` do? What else do you need to build a NAT router?
- What is `rp_filter` and why does it drop legitimate packets sometimes?
- Explain `ip route get` output. What's the `src` field?
- How do pods reach other nodes' pods in your CNI of choice? Where are the routes?
- What are ICMP redirects and why disable them?
- What is a blackhole route and when would you use one? A good answer covers summary-route anchors, DDoS mitigation and avoiding loops.

### Checkpoint questions (20)

<details>
<summary>1. In what exact order does the Linux kernel select a route from a routing table?</summary>

Inside one routing table, the kernel applies Longest-Prefix Match (`LPM`) first, so you can often predict the winner from the prefix length alone. A `/32` beats a `/24`, a `/24` beats a `/16`, and a `/16` beats the `/0` default route, whatever the metric. Only when two routes have exactly the same prefix length does the kernel look at the metric. It picks the lowest one, which is the preference.
</details>

<details>
<summary>2. What is the difference between a connected (`scope link`) route and an indirect (`via`) route at the ARP/NDP layer?</summary>

With a connected route, such as `10.0.0.0/24 dev ens4 proto kernel scope link src 10.0.0.15`, the destination is on the local link. The kernel therefore ARPs for the destination's own MAC address. With an indirect route, such as `default via 10.0.0.1 dev ens4`, the kernel ARPs for the gateway's MAC address instead. It addresses the Ethernet frame to the gateway, and the IPv4 header keeps the final destination IP.
</details>

<details>
<summary>3. What rule must a gateway IP (`via <gw>`) satisfy, and what does the `onlink` flag do?</summary>

Normally the gateway in `via <gw>` must sit inside a connected (`scope link`) subnet on that interface. Otherwise the kernel rejects the route with `Error: Nexthop has invalid gateway`. The `onlink` flag tells the kernel to treat the gateway as directly attached and to ARP for it. You use it when the host's own address, such as a `/32` cloud address, does not cover the gateway's prefix.
</details>

<details>
<summary>4. What does `ip route get 93.184.216.34` (and `ip route get <dst> from <src> iif <dev>`) show that `ip route show` does not?</summary>

`ip route show` lists only the `main` routing table. `ip route get` runs the kernel's full FIB and `ip rule` policy-routing lookup for one destination. It can also take a source IP, an interface or a fwmark. It then prints the winning table, the next hop `via`, the egress `dev`, the chosen `src` IP and the cached Path MTU.
</details>

<details>
<summary>5. Compare the four special route types: `local`, `blackhole`, `unreachable`, and `prohibit`.</summary>

- **`local`**: delivers packets to the host itself. It lives in table `255` and holds loopback and every local interface IP.
- **`blackhole`**: drops matching packets silently, with no ICMP reply. It is used on summary-route anchors to prevent routing loops, and for DDoS mitigation.
- **`unreachable`**: drops matching packets and sends ICMP Host or Network Unreachable. Local sockets fail at once with `EHOSTUNREACH` or `ENETUNREACH`.
- **`prohibit`**: drops matching packets and sends ICMP Administratively Prohibited. Local sockets fail with `EACCES`.
</details>

<details>
<summary>6. Why do routers and GPU nodes assign `/32` (or `/128`) addresses to the loopback interface (`lo`) or a `dummy0` interface?</summary>

A physical NIC goes down when its cable or switch port flaps, and its interface IP goes with it. Loopback (`lo`) and `dummy` interfaces are virtual. They stay `UP` for as long as the kernel is running. That makes them a steady router ID, a BGP session source IP, or a health-check or anycast VIP that any active physical uplink can reach.
</details>

<details>
<summary>7. Why must an IPv6 route with a link-local next hop (`fe80::1`) always include `dev <iface>`?</summary>

Every IPv6-enabled interface on a host uses the same link-local prefix, `fe80::/64`. So `fe80::1` on its own is ambiguous, because it could belong to any of those interfaces. `dev ens4`, or `fe80::1%ens4`, tells the kernel which link that neighbor is on.
</details>

<details>
<summary>8. What are the three default Linux routing tables (`255`, `254`, `253`) and their `ip rule` priorities (Networking and Kubernetes, chapter 2)?</summary>

`ip rule show` lists three built-in rules, checked in ascending priority order. Priority `0` points to the `local` table (`255`), which holds local interface IPs and broadcast routes. It cannot be overridden unless you add custom rules at priority below 0 or at early priorities. Priority `32766` points to the `main` table (`254`), which holds the normal connected, static and DHCP routes that `ip route show` lists. Priority `32767` points to the `default` table (`253`), a fallback that is normally empty.
</details>

<details>
<summary>9. Why is configuring a default gateway on more than one NIC a classic multi-homed server bug?</summary>

A default route (`0.0.0.0/0`) matches every destination. If a secondary NIC, such as a storage or GPU rail NIC, installs a default route with a lower or equal metric, the problem starts. The same happens when DHCP installs a second default route. Outbound internet and management traffic is then hijacked onto the private storage or rail network and blackholed, or replies leave through the wrong NIC.
</details>

<details>
<summary>10. How does Policy-Based Routing (`ip rule` + `/etc/iproute2/rt_tables`) solve asymmetric routing on a multi-NIC server?</summary>

For each extra routed NIC, create a dedicated routing table. For example, `eth1` has IP `10.100.0.15/24` and gateway `10.100.0.1`. The table `100 rail0` in `/etc/iproute2/rt_tables` holds that NIC's connected route and its default gateway, added with `ip route add default via 10.100.0.1 dev eth1 table rail0`. Then add a source-based policy rule, `ip rule add from 10.100.0.0/24 table rail0 priority 100`. That rule guarantees that any packet sourced from `eth1`'s IP routes out `eth1`.
</details>

<details>
<summary>11. What is Linux's "weak host model", and how does it cause asymmetric routing when a server has multiple NICs?</summary>

Linux follows the weak host model. It treats IP addresses as belonging to the host as a whole, not to each interface. The standard FIB lookup depends only on the destination IP. Suppose a client sends a request to `eth1`'s IP, `10.100.0.15`, and the best route in `main` for that client's subnet points out `ens4`. Linux accepts the packet on `eth1`, and it sends the reply out `ens4` with source IP `10.100.0.15`.
</details>

<details>
<summary>12. Explain the three modes of `rp_filter` (`0`, `1`, `2`), how the effective value is calculated, and how to check for `rp_filter` drops.</summary>

- `0`: disabled, with no source validation.
- `1` (strict): the packet is dropped unless the best route back to its source IP leaves through the exact same interface it arrived on.
- `2` (loose): the packet is accepted as long as its source IP is reachable through any interface.

The effective value is `effective_rp_filter = max(net.ipv4.conf.all.rp_filter, net.ipv4.conf.<if>.rp_filter)`. So you must lower both `all` and `<if>` to `2` or to `0`. To check for drops, run `nstat -az | grep -iE 'InAddrErrors|ReversePath'`.
</details>

<details>
<summary>13. What four steps are required to make a Linux host act as a router between two networks (How Linux Works, chapter 9)?</summary>

The four steps are these. First, enable kernel packet forwarding with `sysctl -w net.ipv4.ip_forward=1` and `net.ipv6.conf.all.forwarding=1`. Second, make sure the firewall `FORWARD` chain, in `nftables` or `iptables`, lets traffic pass between the interfaces. Third, point downstream hosts at the Linux router, and give upstream routers a return route back. Or, if the downstream network is private, add `MASQUERADE` SNAT. Fourth, tune `rp_filter` and disable ICMP redirects with `send_redirects=0` and `accept_redirects=0`.
</details>

<details>
<summary>14. What is an ICMP Redirect, and why should `accept_redirects` and `send_redirects` be disabled (`0`) on servers?</summary>

A router sends an ICMP Redirect when it sees a host forward a packet to it, even though a better next-hop router sits on the same LAN subnet. On production servers, accepting redirects lets an attacker or a misconfigured router on the LAN inject host routes into the routing cache. If you run production hosts, always set `accept_redirects=0` and `send_redirects=0`.
</details>

<details>
<summary>15. How does Equal-Cost Multipath (`ECMP`) work on a Linux host, and why must you set `net.ipv4.fib_multipath_hash_policy = 1`?</summary>

A multipath route lists several `nexthop via ... dev ... weight ...` entries for the same prefix. The legacy default, `fib_multipath_hash_policy = 0`, is an L3 hash. It hashes only the source IP and destination IP, so all TCP connections between two hosts land on one link. Setting `fib_multipath_hash_policy = 1` selects an L4 hash instead. It hashes the full 5-tuple, meaning source IP, destination IP, protocol, source port and destination port, so parallel connections spread across all uplinks. Pair it with `fib_multipath_use_neigh = 1` to skip next hops whose ARP neighbour has failed.
</details>

<details>
<summary>16. Why is per-packet round-robin load balancing across two links avoided for TCP and RDMA flows?</summary>

Suppose consecutive packets of the same TCP or RDMA flow take different physical paths. Even slightly different queue depths or cable lengths can make them arrive out of order at the receiver. In TCP, that out-of-order arrival triggers triple duplicate ACKs and false fast-retransmit rate cuts. In traditional RoCEv2/InfiniBand, using `RC` QPs without adaptive routing, out-of-order packets trigger sequence-error drops and go-back-N retransmissions. Hashing on the 5-tuple keeps each flow in order on one path.
</details>

<details>
<summary>17. How do you persist static routes and policy-routing rules in `Netplan` (Ubuntu) and `NetworkManager` (`nmcli`, RHEL/Rocky)?</summary>

In Netplan, the files live in `/etc/netplan/*.yaml`. Add `routes:` (with `to:`, `via:`, `metric:` and `table:`) and `routing-policy:` (with `from:`, `table:` and `priority:`) under the interface. Test the change safely with `sudo netplan try`. In NetworkManager, use `nmcli connection modify <conn> +ipv4.routes "10.200.0.0/16 10.0.0.254" +ipv4.routing-rules "priority 100 from 10.100.0.0/24 table 100"`. To stop a secondary NIC from adding default routes, set `ipv4.never-default yes`.
</details>

<details>
<summary>18. What does a Kubernetes node's routing table look like under an overlay CNI versus a direct-routing / BGP CNI?</summary>

In both modes, `net.ipv4.ip_forward=1` is enabled. Each local Pod has a `/32` host route that points into its `veth` interface, such as `10.244.1.5 dev cali1234 scope link`. For remote Pods on other nodes, the two modes differ. A direct-routing or BGP CNI, such as Calico or Cilium native routing, installs `/24` routes that point straight at each peer node's underlay IP, such as `10.244.2.0/24 via 10.0.0.16 dev ens4`. An overlay CNI instead routes the remote `/24`s into a tunnel device, such as `flannel.1` or `cilium_vxlan`.
</details>

<details>
<summary>19. On an 8-GPU server with management (`eno1`), storage (`eno2`), and 8 RoCE rail NICs (`ens1f0..ens8f0`), how should routing be structured?</summary>

Structure it in four steps. First, install exactly one default route in `main`, on the management NIC `eno1`, and set `ipv4.never-default yes` on all other NICs. Second, add a specific static prefix route, `10.30.0.0/16 via 10.30.4.1 dev eno2`, for the storage cluster. Third, give each rail NIC its own subnet, `10.100.R.0/24`. If the rails are L3-routed across leaf and spine, add per-rail policy-routing tables with `ip rule add from 10.100.R.N/32 table 10R`. Fourth, set `rp_filter=2`, `arp_ignore=1` and `arp_announce=2`.
</details>

<details>
<summary>20. Walk through the 4-step command sequence to debug "Host A cannot reach Host B (`10.200.5.42`)".</summary>

Work through four steps, so that you can narrow the fault down. First, run `ip route get 10.200.5.42`, and also `ip route get 10.200.5.42 from <src_ip>`, to confirm the table, next-hop gateway, outgoing `dev` and `src` IP the kernel selects. Second, run `ip neigh show dev <dev>` to see whether the next hop's MAC is `REACHABLE`, or `FAILED` or `INCOMPLETE`. Third, run `sudo tcpdump -ni <dev> host 10.200.5.42` while you ping. It shows whether packets leave `<dev>` and whether replies return on `<dev>` or on another NIC. Fourth, on Host B, check `ip route get <src_ip>` and `nstat -az | grep InAddrErrors` to verify the return path and `rp_filter`.
</details>
