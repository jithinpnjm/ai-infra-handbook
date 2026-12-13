---
id: "tr-net-02"
title: "Ethernet, IP addressing and host routing"
sidebar_label: "2. Ethernet, IP and routing"
sidebar_position: 2
description: "Frames, MAC addresses, switching, VLANs, bonding, ARP, subnetting, IPv6 basics, the routing table, MTU and multi-homed hosts."
---

# Ethernet, IP addressing and host routing

A GPU node cannot reach the storage subnet, but its neighbour can. A service works from one client and fails from another. A large file copy hangs, while a small ping works fine. Most of these problems come down to four questions. Which wire or switch port does the frame use? Which IP address and subnet does the host believe in? Which route does the kernel pick? Does a big packet fit through every hop?

This chapter answers those four questions. It starts with the frame on the cable, moves up to the IP address and the subnet, and ends with the routing table on the host. Each part starts with plain-language basics, then the theory, then the commands you run during an incident.

## 2.3 Ethernet and L2: frames, MAC addresses, switching, ARP and NDP

### Basics before you start

In simple words, this part is about how computers on the same local network find each other and send data.

- **MAC address.** A MAC address is the hardware address of a network card, written as six hex pairs such as `52:54:00:12:34:56`. It belongs to the card, so it stays the same when the IP address changes. Its meaning is local: it only matters on the one link where the frame is travelling.
- **Frame.** A frame is one package of data on a single Ethernet link. It has a header with the destination MAC and the source MAC, then the payload (the data), then a checksum at the end.
- **Switch.** A switch is a box with many ports. It reads the destination MAC of each frame and sends the frame out only the port that leads to that MAC. It learns which MAC sits behind which port by watching the source MACs of frames it receives.
- **ARP.** ARP (Address Resolution Protocol) answers one question: "Which MAC address belongs to this IP address on my local link?" The host shouts the question to everybody, and the owner of the IP answers with its MAC.
- **VLAN.** A VLAN (virtual LAN) splits one physical switch into several separate networks. A small tag inside the frame says which VLAN the frame belongs to.
- **Router.** A router connects different networks. A switch works with MAC addresses inside one network. A router works with IP addresses between networks, and it builds a new frame for every hop.
- **Gateway.** The gateway is the router a host sends traffic to when the destination is not on its own subnet. The host's default route points at it.

A tiny example. Your server at 10.23.2.4 wants to talk to 10.23.2.9, which is on the same subnet. The server ARPs for 10.23.2.9, learns its MAC, and sends a frame to that MAC. The switch forwards the frame to the right port. The server never involves a router, because the destination is on its own link.

### 1. Ethernet in one page

Ethernet was invented at Xerox PARC in the early 1970s and is now the dominant link layer. It defines physical signalling (bits onto copper, fibre or a backplane), media access control (who may transmit and when) and station addressing. The standard is IEEE 802.3, with the 802.1 family (bridging, VLANs, priority flow control) alongside.

#### Shared medium and CSMA/CD

In the original design every host shared one cable and heard everything. Stations used CSMA/CD (Carrier Sense Multiple Access with Collision Detection): transmit only when the wire is idle; if two transmit at once, each detects the collision by listening to its own signal, sends a jam signal, and waits a random back-off (binary exponential back-off) before retrying. The 64-byte minimum frame exists so a sender is still transmitting when a collision from the far end of the cable reaches it.

Today each host has its own link to a switch port, with separate transmit and receive pairs, so both ends send at once: **full duplex**, no collisions, no CSMA/CD. Half duplex survives only as a misconfiguration. A **duplex mismatch** (one side auto-negotiated half, the other forced full) causes late collisions, CRC errors and terrible throughput. The shared medium lives on as the **broadcast domain**, the set of ports that receive each other's broadcasts.

#### What Ethernet does for you, and what it does not

Ethernet does four jobs. It transports frames between stations on one link. It multiplexes traffic by MAC address, EtherType and VLAN tag. It detects errors with a 32-bit CRC (high-speed PHYs add FEC, forward error correction, which fixes small bit errors before the CRC check). It can apply flow control (PAUSE and priority-based PFC frames).

A frame with a bad FCS (frame check sequence, the CRC at the end) is silently discarded, with no retransmission. Ethernet notices damage but does not repair it. The upper layers, such as TCP, notice the missing data and resend it. When troubleshooting a link, first ask whether it is switched and full duplex, in which case there is no collision to chase.

### 2. MAC addresses

A **MAC address** is 48 bits, written as six hex octets such as `52:54:00:12:34:56`. It identifies a network interface, not a host: a server with four NICs has four MACs, and virtual NICs add more.

```text
 octet 1                       octets 1-3                    octets 4-6
 bit 0 (LSB) = I/G             OUI (assigned by IEEE)        NIC-specific (assigned by manufacturer)
   0 = individual (unicast)    bit 1 = U/L
   1 = group (multicast)         0 = universally administered (burned-in)
                                 1 = locally administered (set by software/admin)
 ff:ff:ff:ff:ff:ff  = broadcast (all ones, a group address)
 01:00:5e:xx:xx:xx  = IPv4 multicast mapping;  33:33:xx:xx:xx:xx = IPv6 multicast mapping
```

- The first three octets are the **OUI** (organisationally unique identifier) naming the vendor (NVIDIA/Mellanox, Intel, Broadcom). `ip link` shows the address, and an OUI lookup or `/usr/share/ieee-data/oui.txt` translates it, often the quickest clue to what a mystery device on a port is.
- The least significant bit of the first octet is the **I/G bit** (0 unicast, 1 multicast or broadcast). The next is the **U/L bit** (1 means locally assigned). Virtual NICs from hypervisors and container runtimes usually carry locally administered MACs: `02:`, `52:54:00` (QEMU/KVM), `02:42:` (Docker), `fa:16:3e` (OpenStack).
- The 46 usable bits give about 7×10¹³ unicast addresses. EUI-64 is a 64-bit format used for IPv6 interface identifiers.
- A MAC has meaning only on one link or broadcast domain, and routers rewrite it at every hop (the routing part of this chapter explains how). Duplicates, from careless cloning of VMs or NICs or manual assignment, cause intermittent connectivity and **MAC flapping** (a switch keeps relearning the same MAC on different ports).
- A NIC accepts frames for its own MAC, broadcast, and multicast groups it has joined, using a small hardware filter table. **Promiscuous mode** copies everything (routers, bridges and `tcpdump` use it, at a CPU cost).

```bash
ip -br link                                  # interface names, state, MACs
ip link show dev eth0                        # flags: BROADCAST,MULTICAST,UP,LOWER_UP ; link/ether MAC ; mtu
cat /sys/class/net/eth0/address ; cat /sys/class/net/eth0/addr_assign_type    # 0 = permanent, 3 = set by user
sudo ip link set dev eth0 address 02:00:00:aa:bb:cc      # change MAC (interface must usually be down)
ip maddr show dev eth0                       # multicast MAC filters joined
sudo ip link set dev eth0 promisc on         # (tcpdump does this for you)
```

Check a MAC before cloning a VM or NIC: a duplicate is the usual cause of MAC flapping.

### 3. The Ethernet frame

![Ethernet frame](/img/tr/net-02/01-ethernet-frame.jpg)

*Figure 2.3.1. The Ethernet II frame field by field, and what a MAC address is made of.*

Every frame has the same layout, which lets a NIC make decisions in hardware while the rest of the frame is still arriving.

```text
  7 B        1 B   6 B        6 B        [4 B]            2 B          46-1500 B      4 B
+----------+-----+----------+----------+----------------+-----------+------------------+------+ ...12 B idle
| Preamble | SFD | Dest MAC | Src MAC  | 802.1Q tag     | EtherType | Payload (+pad)   | FCS  | (inter-frame gap)
|  10101010| 0xAB|          |          | (TPID 0x8100,  | or length |                  |CRC-32|
|  ...     |     |          |          |  PCP,DEI,VID)  |           |                  |      |
+----------+-----+----------+----------+----------------+-----------+------------------+------+
            <-------------------- Ethernet frame: 64 to 1518 B (1522 B with VLAN tag) ------------------->
```

- The **preamble and start-of-frame delimiter (SFD)** take 8 bytes. The alternating bits let the receiver synchronise its clock and the SFD marks the frame start. They are not counted in the frame size but occupy the wire.
- The **destination MAC** comes first so the NIC can decide immediately whether to keep copying the frame into memory.
- The **EtherType** (0x0600 and above) names the payload protocol: 0x0800 IPv4, 0x0806 ARP, 0x86DD IPv6, 0x8100 VLAN tag, 0x88A8 QinQ, 0x8847 MPLS, 0x88CC LLDP, 0x8808 MAC control (PAUSE and PFC), 0x8915 RoCE v1. Values below 1536 are an 802.3 length instead.
- The **payload** is 46 to 1500 bytes (padded up to 46). The minimum frame is therefore 64 bytes (14-byte header, 46 payload, 4 FCS) and the maximum 1518 (1522 with one VLAN tag). The MTU, 1500, is the largest payload. Jumbo frames (commonly 9000 or 9216) work only if every device on the path agrees.
- The **FCS** is a CRC-32 over the frame. If the check fails, the frame is dropped and a counter rises (`rx_crc_errors`, `FCS errors`). At 25G and above, link-level FEC corrects many errors before the CRC sees them, so rising CRC errors or uncorrected FEC codewords point to a bad cable, a dirty or failing optic, or a marginal signal.
- Between frames is an idle gap of **12 byte times**. With the preamble that is the 20-byte per-frame cost from the routing part of this chapter, so a 64-byte frame occupies 84 byte times, capping a 100 Gb/s link at 148.8 Mpps.

```bash
sudo tcpdump -nn -e -XX -c 3 -i eth0                # MACs + EtherType + raw hex; FCS and preamble are stripped by the NIC
ethtool -S eth0 | egrep -i 'crc|fcs|err|drop|pause|pfc'     # driver/NIC counters; names differ by NIC (mlx5: rx_crc_errors_phy, rx_symbol_err_phy)
ethtool -m eth0                                     # transceiver module info (DOM): vendor, part, temperature, Tx/Rx optical power
```

The frame shows what is being sent and the counters show what is going wrong.

### 4. How an Ethernet switch works

![Switch learning](/img/tr/net-02/02-switch.jpg)

*Figure 2.3.2. How a switch learns source MACs and forwards or floods.*

A **switch** is a bridge with many ports. It joins stations into one layer 2 segment and forwards each frame only where it needs to go, learning where hosts sit as traffic flows.

#### Learning, forwarding and flooding

The switch keeps a **MAC address table** (forwarding database, FDB, or CAM table) mapping a VLAN and MAC to a port, with an age timer (commonly 300 s) so it forgets silent hosts. CAM stands for content-addressable memory, a hardware memory that looks up an entry by its key (the MAC address) in one step. That is why a switch can forward at line rate.

When a frame arrives on port *P*, the switch first **learns** (records the source MAC against *P* and refreshes the timer, with no control protocol needed), then **forwards** by destination MAC:

- Destination on a different port: send out that port only.
- Destination on the arrival port: discard (both stations are on the same segment).
- Unknown unicast, broadcast or unfiltered multicast: **flood** to every other port in the VLAN.
- Destination is the switch's own MAC (management traffic): to its control plane.

The first frame floods because the switch has never seen host B. B's reply teaches it where B is, and from then on the conversation is private.

Flooding shapes how large a flat network can be. Switching gives each port its own collision domain, but the broadcast domain still spans the whole VLAN. The MAC table is finite (thousands to hundreds of thousands of entries), so a MAC flood attack or a huge L2 domain of VMs and containers can overflow it and force flooding. When a host moves (VM migration, a failover with a virtual MAC, a replaced NIC), the switch relearns it from the next frame on the new port, and a gratuitous ARP announces the move at once.

#### Loops and broadcast storms

A **loop** is the most dangerous case: two switches joined by two cables with no spanning tree, or a pair of NICs bridged by accident, make floods circulate forever. Spanning tree (STP) is the protocol that switches use to block redundant links so that a loop cannot form. Ethernet frames carry no TTL, so broadcasts multiply and saturate links and CPUs within seconds (a **broadcast storm**, with the MAC table flapping between ports). Prevention: spanning tree, a loop-free design where every rack routes at layer 3 instead of stretching one big L2 domain, storm control and careful cabling.

```bash
bridge fdb show br0                        # Linux bridge MAC table (and: bridge -s fdb)
bridge link show ; bridge vlan show        # port states, VLAN membership
# Show a vendor switch table equivalent (CLI differs): "show mac address-table", "show mac-address-table dynamic", "net show bridge macs" (Cumulus)
```

Any design with two paths between switches needs spanning tree, a loop-free design or storm control before it goes live.

#### Switching versus routing (L2 versus L3)

Switching forwards on destination MAC and leaves the frame unchanged. Routing strips the L2 header, looks up the destination IP, decrements the TTL and builds a new L2 header for the next hop. You route because it connects dissimilar link types, limits state (L2 tables grow per host, IP prefixes aggregate) and contains broadcast domains (routers do not forward broadcasts). Most data-centre switches are really L3 switches, and modern fabrics push routing down to the top-of-rack switch to avoid large L2 domains.

#### Store-and-forward and cut-through

Two switching styles appear in datasheets. **Store-and-forward** receives the whole frame, checks the FCS, and only then sends it on. It drops corrupt frames but adds the full serialisation delay at every hop. **Cut-through** starts sending as soon as it has read the destination MAC. It is faster, but it cannot drop a corrupt frame before it has left. Most data-centre switches can run in either mode, and the choice shows up when you see CRC errors that appear downstream of a switch rather than on the port that caused them.

### 5. VLANs and 802.1Q trunks

![VLANs](/img/tr/net-02/03-vlan.jpg)

*Figure 2.3.3. Access ports, trunks, the 802.1Q tag and the native VLAN trap.*

#### Basics before you start

In simple words, a VLAN is a label on a frame that says "this belongs to network number N". One physical switch can then carry several separate networks, and frames from one VLAN never reach the ports of another VLAN unless a router joins them.

Think of one office building with one set of cables. A VLAN is like a colour of name badge. Only people wearing the same colour can talk in the same room, even though they share the building.

#### How the tag works

A VLAN-tagged frame carries a 4-byte **802.1Q tag** inserted after the source MAC. The tag holds three fields:

- **TPID** (tag protocol identifier), always `0x8100`. This is the EtherType value that tells the receiver a tag follows.
- **PCP** (priority code point), 3 bits for the 802.1p priority. Switches use it for QoS queues and it is one of the inputs to PFC.
- **DEI** (drop eligible indicator), 1 bit. It marks a frame that may be dropped first when a queue is full.
- **VID** (VLAN identifier), 12 bits. It gives 4096 values, but `0` and `4095` are reserved, so the usable range is `1` to `4094`.

#### Access ports and trunk ports

An **access port** belongs to one VLAN. The frames on that port are untagged, so the host behind it never sees a tag. A **trunk port** carries several VLANs between switches, or between a switch and a server that understands tags. Each frame on a trunk keeps its tag, so the far end knows which VLAN it belongs to.

Every trunk has a **native VLAN**, the one whose frames travel untagged. Both ends must agree on it. A native VLAN mismatch means frames from one side land in the wrong VLAN on the other side, and the failure can look like random loss.

```bash
ip link add link eth0 name eth0.100 type vlan id 100      # VLAN 100 subinterface on eth0
ip -d link show eth0.100                                  # shows "vlan protocol 802.1Q id 100"
bridge vlan show                                          # which VLANs each bridge port carries
cat /proc/net/vlan/config                                 # kernel VLAN devices and their IDs
sudo bridge vlan add dev veth0 vid 200 pvid untagged      # access-style port on a Linux bridge
```

A subinterface with the wrong `id` sees no traffic at all, even when the physical link is perfect. Check the VLAN ID first when one server is silent on a network that other servers reach.

### 6. Mapping between layers: ARP and Neighbor Discovery

![ARP](/img/tr/net-02/04-arp.jpg)

*Figure 2.3.4. ARP request and reply, neighbour states and IPv6 NDP.*

Hosts address packets with IP but send frames with MAC, so something must translate. Interlayer discovery follows four patterns: well-known or manual mappings (port numbers in `/etc/services`), a mapping database with a query protocol (DNS for names, DHCP for assignment), direct advertisement between peers (ARP and IPv6 Neighbor Discovery), and calculation of one identifier from the other (an IPv6 link-local address derived from a MAC, SLAAC). This section covers the last two. DNS and DHCP are covered in their own sections of the wider handbook.

#### The default gateway problem

Before sending, the host ANDs its own address and the destination with its subnet mask. If the results match, the destination is on-link and the host ARPs for it directly. Otherwise it sends the frame to the default gateway's MAC.

A wrong mask breaks this in either direction. Too wide: the host treats off-link addresses as on-link and ARPs for them, nobody answers, and you get "no route to host". Too narrow: on-link traffic goes to the router instead, which works but is inefficient and may trigger ICMP redirects.

#### IPv4 ARP (Address Resolution Protocol)

An ARP request is an Ethernet broadcast: "who has 203.0.113.12? tell 203.0.113.10". The owner replies unicast with its MAC, and the requester stores the mapping in the ARP cache (Linux calls it the neighbour table). Other hosts that see the request may also learn the sender's mapping.

An ARP packet is 28 bytes after the Ethernet header (EtherType 0x0806):

```text
ARP packet (28 bytes after the Ethernet header, EtherType 0x0806):
 hardware type (Ethernet=1) | protocol type (IPv4=0x0800) | HLEN 6 | PLEN 4 | opcode (1=request, 2=reply)
 sender MAC | sender IP | target MAC (00:00:.. in request) | target IP
```

In a request the target MAC is `00:00:..` because the requester does not know it yet.

- **Cache entries age out.** Linux entry states: `INCOMPLETE` (request sent), `REACHABLE` (confirmed recently, about 30 s), `STALE` (usable but revalidated on use), `DELAY` and `PROBE` (the unicast probes that follow), `FAILED` (resolution did not succeed), plus `PERMANENT` and `NOARP`. Timing is controlled by `base_reachable_time_ms` and `gc_stale_time` under `/proc/sys/net/ipv4/neigh/<if>/`. A shorter timeout reacts faster to moves, a longer one cuts ARP chatter.
- **Gratuitous ARP** is an unrequested announcement (sender IP equals target IP). It updates neighbours' caches and switch tables at once after a failover or VM migration (VRRP, keepalived, load balancers, live-migrated VMs), and works as duplicate address detection: if somebody replies, the address is in use (`arping -D`).
- **Proxy ARP** means a router answers ARP requests on behalf of hosts it can reach. Most systems disable it. It appears in legacy subnetting, cloud network emulation and some Kubernetes CNIs, and it hides misconfigured masks and enlarges ARP tables.
- **Security.** ARP has no authentication, so spoofing or poisoning can redirect traffic. Defences: dynamic ARP inspection and DHCP snooping on switches, static entries for critical hosts, 802.1X, private VLANs.
- **Scale.** The neighbour table has size limits (`net.ipv4.neigh.default.gc_thresh1/2/3`, defaults 128, 512, 1024). In large flat networks, or on Kubernetes nodes and routers with many peers, the kernel logs "neighbour table overflow", and you raise the limits.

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

#### Reading `ip neigh`

A typical output looks like this:

```text
$ ip neigh show dev eno1
10.20.0.1  lladdr 00:1a:2b:3c:4d:5e REACHABLE
10.20.0.9  lladdr 02:00:00:aa:bb:01 STALE
10.20.0.15 FAILED
10.20.0.22 INCOMPLETE
```

`REACHABLE` means the kernel recently had a working answer. `STALE` means the answer is old but still usable, and the kernel will check it on the next packet. `FAILED` means the kernel asked and got no answer after retries, so the host is down, on another VLAN, or filtered. `INCOMPLETE` means a request is in flight and nothing has come back yet. A host that stays in `INCOMPLETE` or `FAILED` almost always has a layer 2 problem: wrong VLAN, unplugged port, or a host that is off.

#### Linux ARP behaviour on multi-NIC hosts (important for AI nodes)

By default Linux is weak-host about ARP: it answers a request for any local IP on any interface. On a server with several NICs in one subnet, or several IPs on one interface, the wrong interface may answer, so the switch learns the IP on the wrong port and traffic returns on a different NIC. The result is asymmetric paths, RDMA and NCCL oddities, flapping MAC tables and confused bonding. Four sysctl settings control it:

| sysctl | Meaning |
|---|---|
| `net.ipv4.conf.<if>.arp_ignore` | 0 reply for any local address on any interface (default); **1** reply only if the target IP is configured on the *receiving* interface; 2 additionally require the sender in the same subnet |
| `net.ipv4.conf.<if>.arp_announce` | Which source IP to use in outgoing ARP requests: 0 any; 1 prefer same subnet; **2** always use the best source address of the outgoing interface |
| `net.ipv4.conf.<if>.arp_filter` | 1: only answer if the route to the sender would use this interface |
| `net.ipv4.conf.<if>.rp_filter` | Reverse path filtering (0 off, 1 strict, 2 loose); strict mode drops asymmetric traffic |
| `net.ipv4.conf.all.arp_notify` | Send gratuitous ARP when the interface comes up / address changes |

A common recipe for multi-homed servers with one subnet per NIC (one IP per rail or GPU NIC) is `arp_ignore=1`, `arp_announce=2` and `rp_filter=2` (loose), plus policy routing with one routing table per NIC (covered in the routing part below) so replies leave on the interface that received the request. Each setting makes the server answer only for the address belonging to the card the question arrived on. This is a frequent cause of incidents that appear only after another NIC is plugged in, so write the recipe down.

#### Clearing a stale ARP entry

An entry goes stale when an IP moves to a different NIC (different MAC). Linux invalidates idle entries after a while, so a small delay is usual. To remove one now: `ip neigh del host dev interface` (see `ip-neighbour(8)`). Do not confuse ARP with **RARP**, which maps MAC back to IP for old diskless workstations and has been replaced by DHCP.

#### IPv6 Neighbor Discovery (NDP) in brief

IPv6 has no ARP. Its job moves into **Neighbor Discovery Protocol (NDP)**, which runs on ICMPv6 and uses multicast instead of broadcast. A host sends a Neighbor Solicitation (NS) to the solicited-node multicast group of the target, and the owner replies with a Neighbor Advertisement (NA). The cache is shown by `ip -6 neigh show`, with the same state names as IPv4. NDP also finds routers (Router Solicitation and Router Advertisement) and runs duplicate address detection. The details of NDP message types are in the IPv6 section of the next part.

### 7. L2 on Linux: the objects behind the concepts

A container host is a small switched network inside one machine:

| Object | Meaning |
|---|---|
| Physical NIC (`eth0`, `ens4`, `enp129s0f0`, `ibs...` for IPoIB) | Ethernet port; queues (RSS), offloads, ring sizes |
| `lo` | Loopback; no L2 |
| **bridge** (`br0`) | Software switch: MAC learning, flooding, STP, VLAN filtering; used by libvirt, Docker, CNIs |
| **veth** pair | Virtual cable; one end in a namespace/container, the other in a bridge |
| **VLAN subinterface** (`eth0.100`) | 802.1Q tagging |
| **bond/team** | Link aggregation or active-backup (section 8 below) |
| **macvlan / ipvlan** | Multiple L2/L3 identities on one NIC |
| **tap/tun** | VM or user-space L2/L3 interfaces |
| **vxlan / geneve** | L2-over-L3 tunnels |

Observe L2 with `ip -d link`, `bridge fdb/vlan/link/mdb`, `ethtool`, `tc` and `tcpdump -e`. On a hypervisor or Kubernetes node one frame can cross several objects (pod `eth0`, veth, bridge, OVS or eBPF, host NIC, switch), so follow it through each in turn.

### 8. Link aggregation: bonding and LACP

#### Basics before you start

In simple words, link aggregation joins several physical links into one logical link. The host and the switch then treat the group as one pipe. You use it for two reasons: to survive a cable or port failure, and to carry more traffic than one link can carry.

A **bond** is the Linux name for the logical link. A **bond member** is one physical NIC inside the bond. **LACP** (Link Aggregation Control Protocol, IEEE 802.3ad) is the protocol the host and the switch use to agree on which links form the group.

#### Bonding modes

- **active-backup** (mode 1): one link carries traffic, and the others wait. When the active link fails, another takes over. No switch configuration is needed. This is the safest mode for management networks.
- **balance-rr** (mode 0): round-robin, packets spread across links. Packets of one flow can arrive out of order, which hurts TCP.
- **802.3ad / LACP** (mode 4): both ends negotiate an aggregation group, and the switch needs a matching port-channel. Traffic is spread by a hash of each flow, so packets of one flow stay in order.
- **balance-xor** (mode 2) and **balance-tlb** (mode 5) and **balance-alb** (mode 6): hash-based or adaptive variants that need no LACP negotiation.

The hash policy, set with `xmit_hash_policy` (`layer2`, `layer2+3` or `layer3+4`), decides which fields pick a member link. Layer 3+4 hashes the IP addresses and ports, which spreads flows best.

#### What one flow gets

With LACP, one TCP connection or one RDMA queue pair is hashed onto one member link. Its speed is capped at that one link's speed, even when the bond has four links. The total bandwidth grows only when many flows are running at once. This surprises people who expect a single large transfer to use the whole bond. If one big copy seems stuck at 25 Gb/s on a 100 Gb/s bond, check whether it is one flow.

#### Configuring a bond on Ubuntu

```yaml
# /etc/netplan/61-bond.yaml   (apply: sudo netplan try; sudo netplan apply)
network:
  version: 2
  ethernets:
    ens1f0: {}
    ens1f1: {}
  bonds:
    bond0:
      interfaces: [ens1f0, ens1f1]
      addresses: [10.20.0.45/24]
      parameters:
        mode: 802.3ad
        lacp-rate: fast
        mii-monitor-interval: 100
        transmit-hash-policy: layer3+4
```

The switch side needs a port-channel with a matching LACP mode. If the host says `active` and the switch says `passive`, the group forms. If the host uses LACP and the switch port is a plain access port, one side stays down or the port flaps.

```bash
cat /proc/net/bonding/bond0          # mode, MII status per member, LACP partner MAC, aggregator ID
ip -d link show bond0                 # bond mode and hash policy
ethtool bond0                         # speed and link state of the bond
ip -br link                           # members should show as UP and SLAVE/MASTER
```

In `/proc/net/bonding/bond0`, check three things. Each member should say `MII Status: up`. The `Partner Mac Address` should not be `00:00:00:00:00:00`, because that means LACP did not form. The `Aggregator ID` should be the same for every member that should be in the group.

### 9. Practical L2 summary: what each layer answers

In plain words, each layer answers one question. Frame and MAC: which card on this link should receive it. Switch table: which port leads to that card. VLAN: which network the frame belongs to. ARP: which MAC holds this IP on this link. Bond: which physical wire carries it. When a link problem looks confusing, ask these questions one layer at a time. The first layer that gives a wrong answer is the one to fix.

### How it fails

In simple words, these are the layer 2 failures seen most often, with the cause and the fix for each.

1. **The link is up, but throughput is poor.** The usual cause is a duplex mismatch or a marginal cable or optic. Look at CRC and FEC counters with `ethtool -S`, and check `ethtool eth0` for the negotiated speed and duplex.
2. **Two hosts share one MAC.** A cloned VM or a manual copy of a MAC causes traffic to come and go. The switch logs MAC flapping. Check the MACs with `ip -br link` on each host, and change one of them.
3. **A host cannot reach its gateway, and `ip neigh` shows `FAILED`.** The host is on the wrong VLAN, the port is not in the VLAN, or the gateway is down. Check `bridge vlan show` on a Linux bridge, or the port's VLAN on the switch.
4. **A new server is silent on a VLAN that other servers use.** The port is an access port on the wrong VLAN, or the subinterface has the wrong `id`. Compare with `ip -d link show` and the switch port configuration.
5. **Frames vanish across a trunk.** The native VLAN differs at the two ends, or the trunk does not carry the VLAN at all. Frames then land in the wrong VLAN or get dropped.
6. **A bond shows one member down, or the bond does not form.** The switch port-channel is missing or has a different LACP mode. Check `/proc/net/bonding/bond0` for the partner MAC.
7. **One big transfer is slow on a healthy bond.** One flow is hashed onto one member. This is normal behaviour, not a fault. Use many parallel flows or a faster link.
8. **Traffic stops after a failover.** Peers still hold the old MAC for the IP. Make sure the new owner sends gratuitous ARP, and check `ip neigh` on the peers.
9. **Intermittent failures on a multi-NIC server.** A second NIC answers ARP for an address that belongs to the first. Apply `arp_ignore=1` and `arp_announce=2` and check the switch MAC table.
10. **Kernel logs "neighbour table overflow".** The L2 domain is large and `gc_thresh` values are too small for the number of peers. Raise the thresholds.

### 10. Failure modes and diagnosis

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

### 11. Common mistakes

- Treating link-up as healthy and ignoring FEC and CRC counters and flap counts. A link can be up and still losing bits.
- Forgetting MAC addresses are per hop and per interface, and confusing the L2 destination with the final one.
- Assuming a switch never floods, and ignoring unknown-unicast and broadcast domain size.
- Creating a loop with a second cable or mis-bridged NIC, or disabling spanning tree without a loop-free design.
- Setting jumbo frames on hosts but not on every switch, port or tunnel.
- Ignoring Linux weak-host ARP on multi-NIC servers, or cloning VMs with identical MACs.
- Treating lossless Ethernet as just turning on PFC, ignoring headroom, ECN, trust and end-to-end consistency.
- Building an LACP bond without a matching switch port-channel, or expecting one flow to use every member link.
- Treating Wi-Fi's nominal PHY rate as throughput.

### 12. Interview angles

- "Walk through how a switch forwards a frame; what happens with an unknown destination?"
- "What is the difference between a collision domain and a broadcast domain?"
- "Explain ARP. What is gratuitous ARP and when is it used? What is proxy ARP?"
- "How does IPv6 replace ARP? What is DAD and SLAAC? Why solicited-node multicast?"
- "A server has two NICs on the same subnet and traffic is asymmetric. Why? How do you fix it?" (`arp_ignore/announce`, policy routing.)
- "A 400G link is up at 100G. How do you diagnose?" (cable/optic/lane/FEC/negotiation.)
- "Why is there no TTL in Ethernet and what does that imply?" (L2 loops/storms, STP.)
- "What makes RoCE need a lossless Ethernet configuration, and what can go wrong?"
- "A bond of four 100G links gives one transfer only 100G. Why, and how do you get more?" (one flow per hash, many flows.)

### Checkpoint questions (20)

<details>
<summary>1. How did CSMA/CD work on shared coaxial Ethernet, why is the minimum frame 64 bytes, and why is CSMA/CD unused on modern switched links?</summary>

Stations listened before transmitting. On a collision they sent a jam signal and backed off a random binary-exponential delay. The `64`-byte minimum ensures the sender is still transmitting when a collision from the far end returns. Modern Ethernet uses switched, point-to-point, **full-duplex** links with separate TX and RX paths, so collisions cannot occur.
</details>

<details>
<summary>2. Decode the structure of a 48-bit MAC address (`OUI`, `I/G` bit, and `U/L` bit).</summary>

The first 3 octets are the IEEE-assigned **OUI** (vendor), the last 3 the interface serial number. In the first octet, bit 0 is the **`I/G` bit** (`0` unicast, `1` multicast or broadcast such as `ff:ff:ff:ff:ff:ff`) and bit 1 is the **`U/L` bit** (`0` burned-in, `1` locally administered, as with `52:54:00:...` in QEMU).
</details>

<details>
<summary>3. List the fields of an Ethernet II frame in wire order and state why the Destination MAC comes before the Source MAC.</summary>

7-byte Preamble, 1-byte `SFD` (`0xAB`), 6-byte Destination MAC, 6-byte Source MAC, optional 4-byte `802.1Q` tag (`0x8100`), 2-byte EtherType, 46–1500-byte Payload, 4-byte `FCS` (CRC-32), then the 12-byte Inter-Frame Gap. The destination comes early so a NIC or cut-through switch ASIC can decide after 6 bytes whether to accept or forward.
</details>

<details>
<summary>4. What happens when a NIC or switch detects a Frame Check Sequence (`FCS`) CRC-32 error, and how does `RS-FEC` interact with it on 50G/100G-per-lane links?</summary>

Ethernet has no L2 NAK or retransmission: the frame is dropped silently and `rx_crc_errors` rises. On `50G`/`100G`-per-lane **PAM4** links, Reed-Solomon FEC (**RS-FEC**) corrects bit errors before the `FCS` check. Watch both: corrected codewords warn that an optic or cable is degrading, and uncorrected ones become drops.
</details>

<details>
<summary>5. Decode the Ethernet standard names `25GBASE-SR`, `100GBASE-CR4`, `400GBASE-DR4`, and `400GBASE-LR4`, and name the transceiver form factors.</summary>

- `25GBASE-SR`: `25 Gb/s`, one NRZ lane, short-reach `850 nm` multi-mode fibre, `100 m` on `OM4`, SFP28.
- `100GBASE-CR4`: `100 Gb/s`, four `25G` NRZ lanes on passive twinax `DAC`, `3–5 m`, QSFP28.
- `400GBASE-DR4`: `400 Gb/s`, four `100G` PAM4 lanes on parallel single-mode fibre, `500 m`, QSFP-DD or OSFP.
- `400GBASE-LR4`: `400 Gb/s` using WDM over duplex single-mode fibre, `10 km`, QSFP-DD or OSFP.
</details>

<details>
<summary>6. Which Linux commands inspect a NIC's negotiated speed, FEC counters, optical transceiver DOM power/temperature, link flap count, and connected switch port?</summary>

`ethtool eth0` (speed, duplex, link), `ethtool --show-fec eth0` and `ethtool -S eth0` (FEC, CRC, symbol errors, pause frames), `ethtool -m eth0` (DOM: vendor, part, temperature, TX/RX power in dBm), `mlxlink --show_module --show_ber` on NVIDIA, `cat /sys/class/net/eth0/carrier_changes` (flaps), and `sudo lldpcli show neighbors` (switch hostname and port).
</details>

<details>
<summary>7. How does an L2 Ethernet switch build its MAC address table (`FDB`) and decide whether to forward, filter, or flood a frame?</summary>

On arrival at port `P` it records `(VLAN, src_mac) -> P` with an aging timer of about `300 s`, then looks up `(VLAN, dst_mac)`. A different port `Q`: forward out `Q` only. `P` itself: filter (drop). **Unknown unicast**, **broadcast** or **multicast**: **flood** out every other port in the VLAN.
</details>

<details>
<summary>8. What is the difference between a collision domain and a broadcast domain, and why does an L2 loop cause a broadcast storm?</summary>

On a full-duplex switch every port is its own collision-free link, while the **broadcast domain** spans all ports in the VLAN. Ethernet frames have **no `TTL`**, so a loop lets flooded broadcast, multicast and unknown-unicast frames circulate and multiply, saturating links and switch CPUs within seconds.
</details>

<details>
<summary>9. Compare Store-and-Forward switching with Cut-Through switching, and calculate the serialization delay of a `1500`-byte frame at `100 Gb/s` versus `1 Gb/s`.</summary>

**Store-and-forward** buffers the whole frame and checks the `FCS` before forwarding (drops corrupt frames, adds full serialisation delay per hop). **Cut-through** forwards once it reads the destination MAC (about `300 ns–1 µs` regardless of size) but cannot drop a corrupt frame beforehand. A `1500`-byte frame is `12,000` bits: **`120 ns`** at `100 Gb/s`, **`12 µs`** at `1 Gb/s`.
</details>

<details>
<summary>10. What are the four steps of packet movement inside a network device, and how do Virtual Output Queues (`VOQ`s) and `iSLIP` prevent Head-of-Line (`HOL`) blocking?</summary>

(1) Clock bits off the wire into an RX ring buffer, (2) look up the header in the `FDB` or `FIB` and apply policy, (3) move the packet across the crossbar or shared-memory fabric to the egress port, (4) schedule it through `QoS` queues and clock it out of the TX ring. With one FIFO per input, a head packet waiting for a congested output blocks everything behind it (**HOL blocking**). **VOQs** keep a separate queue per destination at every input, and **iSLIP** iteratively matches them across the crossbar.
</details>

<details>
<summary>11. What are the four general patterns for interlayer identifier discovery?</summary>

(1) **Static or well-known configuration** (`/etc/hosts`, `/etc/services`); (2) a **central mapping database with a query protocol** (`DNS`, `DHCP`); (3) **direct peer advertisement or query on the link** (`ARP`, `NDP`); (4) **algorithmic calculation** of one identifier from the other (IPv6 EUI-64, multicast MAC `33:33:...`).
</details>

<details>
<summary>12. How does a host decide whether to ARP for the destination IP itself or for its default gateway, and what happens if its subnet mask is too wide or too narrow?</summary>

It ANDs its own IP and the destination with the mask. A match means ARP for the destination directly, otherwise ARP for the default gateway. A mask too wide (`/16` instead of `/24`) makes off-subnet hosts look on-link, nobody replies, and you get `No route to host` (unless the router runs Proxy ARP).
</details>

<details>
<summary>13. What are Gratuitous ARP and Proxy ARP, and when is each used?</summary>

**Gratuitous ARP** is an unprompted announcement (`sender IP == target IP`), sent when an interface comes up or a virtual IP fails over (`VRRP`, `keepalived`) so peers and switches update caches at once, and before binding an IP to detect duplicates (`arping -D`). **Proxy ARP** is a router answering ARP on behalf of hosts on another subnet, so senders without a proper route can still reach them.
</details>

<details>
<summary>14. Explain the Linux neighbour cache states (`REACHABLE`, `STALE`, `DELAY`, `PROBE`, `INCOMPLETE`, `FAILED`) and why `gc_thresh1/2/3` must be raised on large clusters.</summary>

`INCOMPLETE`: request out, awaiting reply. `REACHABLE`: confirmed within `base_reachable_time_ms` (about `30 s`). `STALE`: timer expired but still usable, moving to `DELAY` and then a unicast `PROBE` on the next packet. `FAILED`: resolution failed after retries. Defaults `gc_thresh1=128`, `2=512`, `3=1024` overflow on flat networks with more than `1,000` endpoints (`neighbor table overflow`), so raise them with `sysctl`.
</details>

<details>
<summary>15. Why does Linux's default weak-host ARP model cause trouble on multi-NIC GPU servers, and how do `arp_ignore=1` and `arp_announce=2` fix it?</summary>

With the defaults (`0`, `0`), IPs belong to the host, so `eth0` will answer an ARP request for `eth1`'s IP using `eth0`'s MAC. `arp_ignore=1` replies only if the target IP is on the incoming interface, and `arp_announce=2` makes requests use the best source address of the outgoing interface. With `rp_filter=2` and policy routing, each rail NIC is isolated cleanly.
</details>

<details>
<summary>16. Name the five ICMPv6 Neighbor Discovery (`NDP`) message types (`133`–`137`) and explain why Solicited-Node Multicast (`ff02::1:ffXX:XXXX`) is better than broadcast ARP.</summary>

- `133` **Router Solicitation**, to `ff02::2` (all routers).
- `134` **Router Advertisement**, to `ff02::1` (all nodes): prefixes, `A`/`M`/`O` flags, gateway lifetime, MTU.
- `135` **Neighbor Solicitation**: MAC lookup, DAD, reachability.
- `136` **Neighbor Advertisement**: the MAC reply.
- `137` **Redirect**.

An `NS` goes to `ff02::1:ffXX:XXXX` and multicast MAC `33:33:ff:XX:XX:XX`, built from the low 24 bits of the target address, so NIC hardware filters on most hosts ignore it. A broadcast would disturb every host in the VLAN.
</details>

<details>
<summary>17. How does an IPv6 host form a link-local address (`fe80::/64`), run Duplicate Address Detection (`DAD`), and configure a global address via `SLAAC`?</summary>

It combines `fe80::/64` with a 64-bit interface identifier: modified EUI-64 from its MAC (flip the U/L bit, insert `ff:fe`) or an RFC 7217 privacy hash. **DAD** sends a Neighbor Solicitation from `::` to the address's solicited-node group, and no `NA` means the address is unique. When a Router Advertisement arrives with the `A` flag on a `/64` prefix, the host combines the prefix with its interface ID: **SLAAC**.
</details>

<details>
<summary>18. Why does 802.11 Wi-Fi use `CSMA/CA` with explicit ACKs (and optional `RTS/CTS`) instead of `CSMA/CD`?</summary>

A radio's own signal overwhelms its receiver, so it cannot detect collisions while sending, and the **hidden node problem** means stations A and C can reach AP B but not each other. So 802.11 uses collision avoidance with random back-off, requires a link-layer **ACK** for every unicast frame, and can optionally exchange short `RTS`/`CTS` reservation frames.
</details>

<details>
<summary>19. What Layer 2 features are required on an Ethernet fabric carrying RoCE v2?</summary>

A **lossless queue** on every NIC and switch port: **Priority Flow Control (`PFC`, 802.1Qbb)** on the RDMA priority (for example 3) so a congested receiver pauses the sender, plus **`ECN`** marking with `DCQCN`. Also consistent **DSCP-to-PCP trust and mapping**, an end-to-end jumbo MTU (`4096` RDMA MTU inside `9000` Ethernet MTU), and tuned switch buffer headroom.
</details>

<details>
<summary>20. How do you inspect and manipulate a Linux software bridge (`br0`) and its forwarding database (`FDB`) from the command line?</summary>

Create with `ip link add br0 type bridge`, attach ports with `ip link set veth0 master br0`, check ports and STP states with `bridge link show`, inspect MAC entries with `bridge fdb show br br0` (or `bridge -s fdb`), check VLAN filtering with `bridge vlan show`, and flush with `sudo bridge fdb flush dev veth0`.
</details>

## 2.4 IP addressing, subnetting and CIDR (IPv4 and IPv6), with practice

### Basics before you start

In simple words, an IP address is a host's address on the wider network, and a subnet is the group of addresses that can reach each other directly.

- **IP address.** An IP address is a number that names an interface so that packets can find it. IPv4 addresses look like `10.23.2.37`. IPv6 addresses are longer and written in hex, such as `2001:db8::10`.
- **Subnet.** A subnet is a block of addresses that share the same network part. Hosts in one subnet can reach each other on the same link. Hosts in different subnets need a router between them.
- **Subnet mask or prefix length.** The mask tells the host where the network part ends. `/24` means the first 24 bits are the network and the last 8 bits are for hosts. `255.255.255.0` says the same thing in another form.
- **Network and broadcast address.** The network address is the first address of a subnet and names the subnet itself. The broadcast address is the last one and reaches every host in the subnet. Neither is given to a normal host.
- **Gateway.** A gateway is the router that carries traffic to other subnets. A host must have a gateway that sits inside its own subnet.
- **CIDR.** CIDR (Classless Inter-Domain Routing) is the modern way of writing a subnet as `address/prefix`, such as `10.23.2.0/24`.
- **Private address.** A private address is one from a range reserved for internal use, such as `10.0.0.0/8` or `192.168.0.0/16`. It is not routed on the public Internet.

A tiny example. The server `10.23.2.37/24` belongs to the subnet `10.23.2.0/24`. It can reach `10.23.2.200` directly. To reach `10.23.9.5`, it must send the packet to its gateway, because `10.23.9.5` is outside its subnet.

### 1. IPv4 addresses and masks

![Subnet math](/img/tr/net-02/05-subnet-math.jpg)

*Figure 2.4.1. Three worked subnet calculations and the prefix table.*


An address alone does not say who the neighbours are: the mask matters as much, like a house number without a street. An IPv4 address is 32 bits written as four decimal octets (dotted quad, `10.23.2.37`) and identifies an interface, not a host. It has a **network prefix** (the subnet) and a **host part** (the interface within it). The **subnet mask** (or prefix length) marks the split: its 1s cover the network part and its 0s the host part.

```text
Address     10.23.2.37    = 00001010.00010111.00000010.00100101
Mask /24    255.255.255.0 = 11111111.11111111.11111111.00000000
Network     10.23.2.0     = address AND mask = 00001010.00010111.00000010.00000000
Broadcast   10.23.2.255   = network OR (NOT mask) = ...00000010.11111111
Hosts       10.23.2.1 - 10.23.2.254   (2^8 - 2 = 254 usable)
```

The AND keeps the bits where the mask is 1, like a stencil over the address.

**CIDR** (Classless Inter-Domain Routing, 1993) writes the mask as a count of leading 1 bits after a slash, so `10.23.2.37/24` means 255.255.255.0. The mask must be contiguous 1s then 0s, and `10.23.2.0/24` names the whole subnet. CIDR replaced the wasteful classful scheme (Class A /8 for 0–127, B /16 for 128–191, C /24 for 192–223, D 224–239 multicast, E 240–255 reserved). People still say "a class C" for /24, but the class names no longer have technical meaning.

#### The reserved host addresses

In a normal subnet the all-zeros host part is the **network address** and the all-ones host part is the **directed broadcast address**, so *h* host bits give 2^h − 2 usable addresses (a /24 has 254). Exceptions: a **/31** is a point-to-point link under RFC 3021 with 2 usable addresses and no network or broadcast, and a **/32** is a single host route (loopbacks and service addresses). Clouds add reservations (GCP reserves the first two and last two addresses of each primary range), so check your provider before sizing a subnet.

#### Fast subnetting: the block-size method

For a prefix from /24 to /30 the split falls in the last octet. The block size is 256 minus the mask octet (also 2^(32 − p)). Subnets start at multiples of the block size, so the network address is the largest multiple at or below the host octet, and the broadcast is the next network minus 1.

Example `192.168.10.77/27`: mask 255.255.255.224, block size 32, multiples 0, 32, 64, 96. The host octet 77 falls in the 64 block, so network 192.168.10.64, broadcast 192.168.10.95, usable .65 – .94 (30 hosts).

For /8 to /23, apply the same idea to the octet where the split happens, keeping earlier octets and zeroing later ones. Example `172.20.133.9/21`: mask 255.255.248.0, third-octet block size 8, and 133 falls in the 128 block. Network 172.20.128.0, next network 172.20.136.0, broadcast 172.20.135.255, usable 172.20.128.1 – 172.20.135.254 (2^11 − 2 = 2,046 hosts).

#### Worked examples: /24, /26 and /20

Three more examples, worked the same way. Find the block size, find the block that holds the host octet, then read off the rest.

- **/24, `10.7.9.130/24`.** The split is in the third octet, and the mask is 255.255.255.0. Only the last octet is for hosts, so the block size in the last octet is 256. The network is `10.7.9.0` and the broadcast is `10.7.9.255`. Usable hosts are `10.7.9.1` to `10.7.9.254`, which is 254 hosts.
- **/26, `10.10.4.200/26`.** The mask is 255.255.255.192, so the block size in the last octet is 64 (256 − 192). The blocks start at 0, 64, 128 and 192. The host octet 200 falls in the 192 block. The network is `10.10.4.192`, the broadcast is `10.10.4.255`, and usable hosts are `10.10.4.193` to `10.10.4.254`, which is 62 hosts (2^6 − 2).
- **/20, `10.8.48.9/20`.** The mask is 255.255.240.0, so the split is in the third octet with block size 16 (256 − 240). The blocks start at 0, 16, 32, 48 and so on. The third octet 48 falls in the 48 block (48 to 63). The network is `10.8.48.0`, the broadcast is `10.8.63.255`, and usable hosts run from `10.8.48.1` to `10.8.63.254`, which is 4094 hosts (2^12 − 2).

#### Reference table

Each extra prefix bit halves the number of addresses.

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

The **wildcard mask** is the inverse of the subnet mask (used in OSPF `network` statements and ACLs): /24 is 0.0.0.255, /27 is 0.0.0.31.

#### Same subnet or not?

Two addresses share a subnet when `(A AND mask) == (B AND mask)`. Example: `10.20.37.130` against `10.20.36.0/22`. The third-octet mask is 252, block size 4, so the network covers third-octet values 36 to 39 (10.20.36.0 to 10.20.39.255). 37 is inside, but `10.20.40.1` (third octet 40) is outside.

Every host runs this check for every packet to decide between sending directly (ARP) or to the gateway (see the Ethernet part and the routing part of this chapter). If two hosts are on different subnets with no router between them, they cannot talk.

### 2. VLSM, supernetting and summarisation

Groups of different sizes should not all get the same size block. **VLSM** (variable-length subnet masks) matches each subnet to its need. Four rules: allocate the largest subnets first, align each subnet at a multiple of its block size, never overlap, and keep contiguous free space for growth.

Example: divide `10.50.0.0/22` (1,024 addresses, 10.50.0.0 to 10.50.3.255) for A with 400 hosts, B 200, C 100, D 50, and E two point-to-point links. For each, the smallest power of two that holds the need:

- A: 512 addresses, `/23`: `10.50.0.0/23` (10.50.0.0 – 10.50.1.255).
- B: 256, `/24`: `10.50.2.0/24`.
- C: 128, `/25`: `10.50.3.0/25` (.0 – .127).
- D: 64, `/26`: `10.50.3.128/26` (.128 – .191).
- E: two `/31`s `10.50.3.192/31` and `10.50.3.194/31` (or /30s). `10.50.3.196 – .255` stays free for growth.

**Summarisation** replaces several contiguous, aligned prefixes with one shorter prefix. `192.168.4.0/24` to `192.168.7.0/24` have third-octet values 4 to 7, a block of four starting at a multiple of four, so they become `192.168.4.0/22`. But `192.168.5.0/24` and `192.168.6.0/24` cannot become one /23, because 5 is not a multiple of 2 (a /23 would be 192.168.4.0/23 or 192.168.6.0/23). To find a summary, write the third octets in binary, count shared leading bits, and add the bits from earlier octets.

Summarisation shrinks routing tables and hides churn, which is why address plans are hierarchical (a region gets a /12, a site a /16, a rack a /24). A fragmented plan cannot be summarised and costs forwarding-table entries. BGP in data centres relies on rack and pod prefixes that aggregate cleanly. Longest-prefix match, the opposite rule, makes the more specific route win (covered in the routing part below).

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

When you design a plan, number racks and pods so each level summarises with one prefix.

### 3. Special-purpose IPv4 ranges

Recognise these on sight (169.254.x.x in a log means "this host failed to get an address").

| Range | Meaning | Notes |
|---|---|---|
| `0.0.0.0/8` | "This network"; `0.0.0.0` = unspecified/any | `0.0.0.0` as a listen address = all interfaces; as a route = default |
| `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` | **Private (RFC 1918)** | Not routable on the public Internet; reused by everyone, so overlaps are common |
| `100.64.0.0/10` | **Shared address space / CGNAT (RFC 6598)** | Used by ISPs and by some clouds and Kubernetes designs to avoid RFC 1918 clashes |
| `127.0.0.0/8` | **Loopback** | Entire /8 is the host itself; `127.0.0.1` conventionally; systemd-resolved stub on `127.0.0.53` |
| `169.254.0.0/16` | **Link-local (APIPA)** | Self-assigned when DHCP fails; cloud metadata server `169.254.169.254` |
| `192.0.0.0/24`, `192.0.2.0/24`, `198.51.100.0/24`, `203.0.113.0/24` | Documentation (TEST-NET) | Use in examples; never on real networks |
| `198.18.0.0/15` | Benchmarking | Used in test labs |
| `224.0.0.0/4` | **Multicast** | `224.0.0.1` all hosts, `224.0.0.5/6` OSPF, `224.0.0.18` VRRP, `239/8` administratively scoped |
| `240.0.0.0/4` | Reserved (Class E) | `255.255.255.255` = limited broadcast |

Use RFC 1918 space for nodes and fabrics, and never let ranges overlap if they might ever be connected (on-prem networks, VPNs, cloud VPCs and peerings, Kubernetes pod and service CIDRs, container bridge defaults, labs). Docker's default 172.17.0.0/16 can clash with corporate use of 172.16/12. Keep a central address registry (IPAM: NetBox, phpIPAM, Infoblox, cloud IPAM), and check every new range against VPN and peering plans.

### 4. NAT, briefly

IPv4 space ran out, so private networks share public addresses: many hosts share one public address, and the NAT/PAT device rewrites addresses and ports using a stateful translation table. Consequences for planning: private ranges can be reused by separate organisations (avoid collisions only where you connect them); applications that embed IPs in payloads, peer-to-peer and inbound connectivity need extra mechanisms; NAT hides addressing but is not a security control; and cluster-internal traffic (pod-to-pod, GPU-to-GPU fabric) should normally not be NATed.

### 5. IPv6

#### Why and what

IPv6 was designed in the 1990s because IPv4 ran out of room. It has 128-bit addresses (3.4 × 10³⁸), a simpler header, no in-network fragmentation, Neighbor Discovery and multicast instead of ARP and broadcast (see the Ethernet part), built-in autoconfiguration (SLAAC) and restored end-to-end addressing, so NAT is unnecessary.

Most deployments run **dual-stack** (IPv4 and IPv6 side by side), with applications choosing (Happy Eyeballs). AI clusters mostly run IPv4 internally today, but IPv6 is becoming a requirement: large Kubernetes clusters can run out of IPv4 pod space, public-sector mandates exist, and some back-ends are IPv6-only.

#### Notation

Write eight 16-bit groups (hextets) of four hex digits separated by colons: `2001:0db8:0a0b:12f0:0000:0000:0000:8b6e`. Two compression rules: drop leading zeros in each group (`0db8` becomes `db8`), and replace one longest run of all-zero groups with `::` (only once per address, or the count would be ambiguous). The example becomes `2001:db8:a0b:12f0::8b6e`.

Prefixes use CIDR style (`2001:db8:a0b:12f0::/64`). In a URL wrap a literal address in brackets (`http://[2001:db8::10]:8080/`) so colons are not read as the port separator. A link-local address needs an interface scope (`fe80::1%eth0`). To see the full form: `python3 -c "import ipaddress as i; print(i.ip_address('2001:db8::1').exploded)"`.

#### Address types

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

There is **no broadcast** in IPv6, multicast does that job.

#### Global and link-local addresses

Every IPv6 host normally has at least two addresses. The **global unicast** address works across the Internet (`2000::/3`, so it starts with 2 or 3). The **link-local** address works only on the local link: always `fe80::/10`, then an all-zero 54-bit network ID and a 64-bit interface ID, so every link-local address sits in `fe80::/64`. In `ip -6 address show`, `scope link` is link-local and `scope global` is the Internet-facing address.

#### Structure and the /64 convention

A global unicast address has a routing prefix, a subnet ID and a 64-bit interface ID:

```text
|<------------- 48 bits site prefix ------------>|<- 16 bits subnet ID ->|<--------- 64 bits interface ID --------->|
 2001:0db8:0a0b                                    12f0                   0000:0000:0000:8b6e
```

Almost every subnet is a /64, because SLAAC, Neighbor Discovery and many features assume a 64-bit interface ID, and saving addresses here is pointless. Exceptions: /127 for point-to-point router links (RFC 6164) and /128 for loopbacks.

Providers hand out prefixes in layers: a /32 to a provider network, a /48 to a site (65,536 /64s), sometimes a /56 to a home (256 /64s). Divide your allocation on nibble boundaries (/52, /56, /60, /64) so prefixes stay readable and aggregate. Example plan on `2001:db8:100::/48`: management `2001:db8:100:1::/64`, the 16 rail subnets in `2001:db8:100:10::/60` (`...:10::/64` through `...:1f::/64`), per-rack /64s in `2001:db8:100:100::/56`.

The interface ID can be set by hand (`::1`, `::10`), built by **EUI-64** from the MAC (flip the U/L bit and insert `ff:fe`; for `52:54:00:12:34:56`, 0x52 becomes 0x50, giving `5054:00ff:fe12:3456`), **stable privacy** hash-based per network (RFC 7217, the common Linux default), **temporary privacy** addresses rotating for outgoing connections (RFC 4941), or DHCPv6.

#### SLAAC, DAD and Router Advertisements

In simple words, SLAAC (stateless address autoconfiguration) lets a host build its own global address without a DHCP server. The router does the announcing, and the host does the rest.

1. The router sends a Router Advertisement (type 134) to `ff02::1`, with the prefix, such as `2001:db8:100:1::/64`, and the `A` flag that says "use this prefix for SLAAC".
2. The host takes the prefix and adds its own 64-bit interface ID, as set by EUI-64 or a privacy hash. That gives its global address.
3. Before the host uses the address, it runs **Duplicate Address Detection (DAD)**. It sends a Neighbor Solicitation from `::` to the address's solicited-node group. If nobody answers, the address is unique and becomes usable. If someone answers, the address is marked `dadfailed` and the host does not use it.
4. The host also learns its default router from the same advertisement. The router's source address is a link-local `fe80::` address, which is why the default route points at it.

Two useful commands follow from this. `ip -6 addr show` shows an address with the flag `tentative` while DAD runs, and `dadfailed` if it lost. `rdisc6 eth0` (from the `ndisc6` package) sends a solicitation and prints the advertised prefixes. A host with a link-local address but no global address usually has no Router Advertisement reaching it, or its `accept_ra` setting is off.

#### Configuration and inspection

```bash
ip -6 addr show ; ip -6 route show ; ip -6 neigh show
sudo ip -6 addr add 2001:db8:100:1::10/64 dev eth0
sudo ip -6 route add default via fe80::1 dev eth0         # next hop = router's link-local address (needs dev)
sysctl net.ipv6.conf.all.disable_ipv6 net.ipv6.conf.eth0.accept_ra
ping -6 -c3 2001:db8:100:1::1 ; ping -6 -c3 fe80::1%eth0
```

A default route with a link-local next hop needs `dev`, because a link-local address means nothing without its interface. Shortcuts: pinging `ff02::1%eth0` reaches every node on the link, and `getent ahostsv6 name` checks how a name resolves over IPv6. On a dual-stack host, check the /64 and the link-local address before blaming the application.

#### Running IPv4 and IPv6 side by side

In a dual-stack network the two protocols are independent, like two postal systems serving the same house. The application decides which to use (a browser chooses at connect time), and an old IPv4-only application has no IPv6 by default. Layers above the network layer are unchanged, so adding IPv6 to code is small, and most important applications support it. Check both families with `ip -4 address show` and `ip -6 address show`.

### 6. The IP headers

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

- **Version** is 4. **IHL** is the header length in 32-bit words (5 means 20 bytes).
- **DSCP** is a 6-bit QoS code point. **ECN** is 2 bits for explicit congestion notification: 00 not-ECT, 01 or 10 ECT, 11 CE. **Total Length** can reach 65,535 bytes.
- **Identification, Flags and Fragment Offset** handle fragmentation (Flags hold DF, Don't Fragment, and MF, More Fragments).
- **TTL** drops by one at each router; at 0 the router drops the packet and sends ICMP Time Exceeded. This is how `traceroute` finds each hop.
- **Protocol** names the payload: 6 TCP, 17 UDP, 1 ICMP, 47 GRE, 50 ESP, 89 OSPF.
- The **header checksum** is recomputed at every hop because the TTL changes.

#### IPv6 header (40 bytes, fixed)

```text
 Version(4) | Traffic Class(8 = DSCP6 + ECN2) | Flow Label(20)
 Payload Length(16) | Next Header(8) | Hop Limit(8)
 Source Address (128)
 Destination Address (128)
 [extension headers chained via Next Header: hop-by-hop, routing, fragment, destination options, AH, ESP]
```

It is a tidier envelope: no checksum (link and transport layers cover errors), no fragmentation fields in the base header (fragmentation uses an extension header, and only the source host may do it), a Traffic Class byte with DSCP and ECN, and a 20-bit **flow label** that helps routers keep a flow on one path when ECMP spreads traffic. The fixed header keeps hardware parsing simple, extension headers keep the design flexible, and the hop limit plays the TTL role.

#### Fragmentation and path MTU

Every link has an MTU (maximum transmission unit), the largest payload it can carry in one frame. If a packet exceeds the next link's MTU, an IPv4 router may fragment it (unless DF is set), and fragments are reassembled only at the destination, each carrying an ID, an offset in 8-byte units and the MF flag. Fragmentation is expensive and fragile: lose one fragment and the whole packet is lost, firewalls often drop fragments, and some hardware paths send them to the CPU.

Modern TCP sets DF and uses **Path MTU Discovery (PMTUD)**. A router that cannot forward a too-big DF packet drops it and sends ICMP Destination Unreachable, Fragmentation Needed (type 3, code 4) carrying the next-hop MTU. IPv6's equivalent is ICMPv6 Packet Too Big (type 2). The sender lowers its path MTU to match. If those ICMP messages are blocked, large transfers stall: a **PMTU black hole**.

The black hole is easy to miss, because small packets pass. A TCP handshake uses small packets, and so does a ping of 64 bytes. The first full-size segment is dropped with no message back to the sender, so the connection looks open but never moves data. Large transfers, file uploads, and collective operations between GPUs then hang.

Fixes: allow the required ICMP, clamp the TCP MSS on tunnels (`iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu`), use a consistent MTU across the path, or enable PLPMTUD through `net.ipv4.tcp_mtu_probing`. In IPv6 only the source fragments and routers never do.

```bash
ping -M do -s 1472 -c 2 target          # IPv4: 1472 + 8 (ICMP) + 20 (IP) = 1500; do = set DF
ping -6 -M do -s 1452 -c 2 target6      # IPv6: 1452 + 8 + 40 = 1500
tracepath target ; tracepath -6 target6  # discovers path MTU hop by hop
ip route get target ; ip link show | grep mtu ; ss -ti dst target | grep -o 'mss:[0-9]*\|pmtu:[0-9]*'
```

The ping size is the payload, so headers must be added to reach 1500. If the largest working size is smaller than expected, you have found a narrow door.

### 7. Configuring addresses on Linux

Runtime changes apply now but are lost on reboot, while persistent changes live in configuration files, and mixing them up causes surprising outages.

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

Ubuntu's Netplan reads YAML (this sets two addresses, a default route, DNS and MTU 9000):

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

Other systems use NetworkManager:

```bash
nmcli device status ; nmcli connection show
sudo nmcli connection modify "Wired connection 1" ipv4.addresses 10.23.2.4/24 ipv4.gateway 10.23.2.1 ipv4.method manual
sudo nmcli connection up "Wired connection 1"
```

After any change check three things that fail quietly: subnets must not overlap on the host (ambiguous routing), the mask must match the network's (a /16 on a /24 network makes the host ARP for off-link addresses), and only one DHCP server should answer per subnet. Addresses on different interfaces can coexist, and the kernel picks the interface by longest prefix match, then metric (covered in the routing part below).

### 8. Practice problems (with answers)

Work these by hand, then check with `ipcalc` or Python. Almost every wrong answer comes from the wrong block size.

1. Convert 203.0.113.77 to binary. **A:** `11001011.00000000.01110001.01001101`.
2. Convert 10101100.00010000.00000001.00000101 to dotted decimal. **A:** 172.16.1.5.
3. What prefix length does the mask 255.255.240.0 give? **A:** /20 (8+8+4).
4. What is the mask for /27? **A:** 255.255.255.224.
5. For `192.168.10.77/27`, find the network, broadcast, usable range and host count. **A:** 192.168.10.64 / .95 / .65–.94 / 30.
6. For `172.20.133.9/21`, find the network, broadcast and host count. **A:** 172.20.128.0 / 172.20.135.255 / 2,046.
7. Find the network and broadcast of `10.1.200.15/18`. **A:** Mask 255.255.192.0 (third octet block 64): 200 in 192–255 → network 10.1.192.0, broadcast 10.1.255.255.
8. Are `10.20.37.130` and `10.20.40.5` in the same /22? **A:** 37 is in 36–39, 40 is in 40–43: different subnets.
9. How many /26 subnets fit in a /22, and how many hosts in each? **A:** 16 subnets, 62 hosts each.
10. What is the smallest prefix that holds 500 hosts? **A:** /23 (510 usable).
11. Give the broadcast address of 192.168.1.130/25. **A:** Block 128: network .128, broadcast 192.168.1.255.
12. A /29 has how many usable addresses? Network and broadcast for 10.0.0.37/29? **A:** 6 usable; network 10.0.0.32, broadcast 10.0.0.39.
13. Summarise 172.16.8.0/24 through 172.16.15.0/24. **A:** Third octets 8–15 = 8 blocks aligned on 8 → 172.16.8.0/21.
14. Can 10.0.2.0/24, 10.0.3.0/24 and 10.0.4.0/24 be summarised into one prefix? **A:** Not exactly: 2–3 form 10.0.2.0/23; 4 is separate; the single covering prefix 10.0.0.0/21 would also include 10.0.0.0, 10.0.1.0, 10.0.5–7 (over-summarisation).
15. Split 192.168.0.0/24 into four equal subnets. **A:** .0/26, .64/26, .128/26, .192/26.
16. Using VLSM, allocate from 10.9.0.0/24 a subnet for 100 hosts, one for 50, one for 25, and two point-to-point links. **A:** /25 → 10.9.0.0/25; /26 → 10.9.0.128/26; /27 → 10.9.0.192/27; two /31 → 10.9.0.224/31, 10.9.0.226/31; free 10.9.0.228 – .255.
17. Identify 169.254.12.9, 100.64.3.4, 192.0.2.8, 224.0.0.5 and 127.0.1.1. **A:** Link-local, CGNAT shared space, documentation, OSPF multicast, loopback.
18. Compress `2001:0db8:0000:0000:0000:ff00:0042:8329`. **A:** `2001:db8::ff00:42:8329`.
19. Expand `fe80::1`. **A:** `fe80:0000:0000:0000:0000:0000:0000:0001`.
20. How many /64 subnets fit in a /48? In a /56? **A:** 65,536; 256.
21. What type is fd12:3456:789a::10? **A:** ULA (fd00::/8).
22. Form the link-local address for MAC 00:1a:2b:3c:4d:5e using EUI-64. **A:** Flip the U/L bit (00 becomes 02), insert ff:fe → `fe80::21a:2bff:fe3c:4d5e`.
23. Is 2001:db8:100:1::10 inside 2001:db8:100::/48? Inside 2001:db8:100:2::/64? **A:** Yes; no.
24. What is the TCP MSS with IPv6 at MTU 1500? **A:** 1500 − 40 − 20 = 1440.
25. A Kubernetes cluster must support 500 nodes with 110 pods each. Size the pod CIDR. **A:** /24 per node → 500 × 256 = 128,000 addresses → /15 (131,072); round to /15 or /14 for growth.
26. Why can't one host carry 10.0.0.5/24 and 10.0.0.9/24 on two interfaces attached to different physical networks? **A:** Overlapping connected prefixes make routing ambiguous (the kernel picks by metric/order); use distinct subnets or policy routing.
27. A host has 192.168.1.50/24 but its gateway is 192.168.0.1. What happens? **A:** The gateway is not on-link, so the route cannot be installed ("Nexthop has invalid gateway") or the host fails to ARP.
28. A host is given 10.0.0.10/16 on a network whose real mask is /24. **A:** It believes 10.0.1.x is on-link and ARPs for it (no answer), so off-link destinations in that /16 fail; it may also answer ARP for the wrong range.

### How it fails

In simple words, these are the addressing failures seen most often, with the cause and the fix for each.

1. **A host cannot reach a neighbour in its own subnet.** The mask is probably wrong. A /16 on a /24 network makes the host ARP for addresses that never answer. Check `ip -br addr` and fix the prefix.
2. **`Nexthop has invalid gateway` when adding a route.** The gateway is not inside any connected subnet on that interface. Either the address or the gateway is wrong, or a `/32` address needs `onlink`.
3. **Traffic to a remote network goes to the wrong place.** Two ranges overlap, such as a VPN, a peered VPC, a Docker bridge at 172.17.0.0/16 and a corporate LAN. The longest-prefix rule picks one of them. Compare every range against the others.
4. **Pods cannot be scheduled, or cannot reach hosts, as the cluster grows.** The pod CIDR is too small for the node count multiplied by the pods per node. Re-check the arithmetic in practice problem 25.
5. **Small requests work, large transfers hang.** This is a PMTU black hole. Test with `ping -M do -s` at decreasing sizes, and allow ICMP type 3 code 4.
6. **`ip -6 route` rejects a link-local next hop.** The `dev` option is missing. Add `dev <interface>`.
7. **An IPv6 address shows `dadfailed`.** Another host on the link already uses it. Find the duplicate with a Neighbor Solicitation scan, or change the interface ID.
8. **A host gets `169.254.x.x` and no service.** DHCP failed. The host self-assigned a link-local address and cannot reach anything beyond its link. Check the DHCP server and the VLAN.
9. **The address disappears after reboot.** It was added with `ip addr add`, which lasts only until the next boot. Move it into Netplan or NetworkManager.

### 9. Common mistakes

- Counting: forgetting to subtract the network and broadcast addresses or the cloud's reserved addresses, mixing up block-size arithmetic in a non-last octet, or not aligning subnets to block boundaries.
- Summaries: over-summarising (covering addresses you do not own) or under-summarising (unaggregatable fragments).
- Overlaps, especially where VPN, peering, Kubernetes and Docker defaults meet, and sizing Kubernetes pod ranges from node count alone while forgetting per-node pod CIDRs.
- Using /30 where /31 would do, or mismatching masks at the two ends of a link.
- Subnetting a /64 smaller, which breaks SLAAC, and forgetting IPv6 link-local next hops need `dev` or a scope.
- Assuming NAT will fix overlaps without understanding what breaks, or assuming 100.64/10 or link-local addresses are routable across your WAN.

### 10. Interview angles

Say your reasoning aloud, because interviewers listen for the method as much as the number.

- "Subnet 10.0.0.0/16 into 100 subnets of equal size; give a few subnets and host counts." A /23 gives 128 subnets with 510 hosts each.
- "What is the broadcast address of 172.16.5.77/27? Is 172.16.5.100 in the same subnet?" Broadcast 172.16.5.95, and no, because 172.16.5.100 sits in the 96–127 block.
- "How would you design the IP plan for a new 512-node GPU cluster with 8 rails and Kubernetes? What do you reserve for growth?"
- "Why is the pod CIDR hard to change later? How do you avoid overlaps with on-prem and with VPC peering?"
- "How many addresses are in a /64? Why not subnet below /64?"
- "What is a link-local address, and why does the default gateway use it in IPv6?"
- "Explain CIDR and summarisation. Why does the Internet need them?"
- "What is path MTU discovery, and what happens when ICMP is blocked?"
- "Why use /31 on point-to-point links? What about unnumbered interfaces?"

### Checkpoint questions (20)

<details>
<summary>1. How many bits are in an IPv4 address versus an IPv6 address, and what are the nine valid mask octet values?</summary>

IPv4 has **32 bits** (four octets in dotted decimal), IPv6 has **128 bits** (eight 16-bit hextets in hex). A mask is a run of leading `1` bits, so each mask octet is one of `{0, 128, 192, 224, 240, 248, 252, 254, 255}`.
</details>

<details>
<summary>2. Why do standard IPv4 subnets provide `2^h - 2` usable host addresses, and what are the exceptions (`/31`, `/32`, and cloud subnets)?</summary>

The **all-zeros** host address is the **network address** and the **all-ones** host address is the **directed broadcast**. Exceptions: **`/31`** point-to-point links (RFC 3021) with `2` usable addresses, and **`/32`** single-host or loopback routes. Cloud VPC subnets reserve more (GCP reserves 4 per subnet: network, default gateway, second-to-last and broadcast).
</details>

<details>
<summary>3. Explain the fast "block-size" method for finding the network and broadcast addresses of `192.168.10.77/27` and `172.20.133.9/21`.</summary>

For `/27`, the fourth-octet mask is `224`, so block size `256 - 224 = 32`, multiples `0, 32, 64, 96`, and `77` falls in `64`: network `192.168.10.64`, broadcast `192.168.10.95`, `30` hosts (`.65`–`.94`). For `/21`, the split is in the third octet (mask `248`), block size `8`, and `133` falls in `128`: network `172.20.128.0`, broadcast `172.20.135.255`, `2,046` hosts.
</details>

<details>
<summary>4. How do you test whether two IPv4 addresses (`10.20.37.130` and `10.20.40.5`) belong to the same `/22` subnet, and what is a wildcard mask?</summary>

AND each with `255.255.252.0` (third-octet block size `4`). `37` falls in `36..39` (`10.20.36.0/22`), `40` in `40..43` (`10.20.40.0/22`), so they are in different subnets. A **wildcard mask** is the bitwise inverse of the subnet mask (`/22` is `0.0.3.255`), used in OSPF `network` statements and ACLs.
</details>

<details>
<summary>5. What is Variable-Length Subnet Masking (`VLSM`), and what are its four allocation rules?</summary>

**VLSM** divides a parent block into subnets of different prefix lengths sized to each segment. Rules: allocate the **largest subnets first**, **align** each start to a multiple of its block size, never **overlap**, and leave contiguous free blocks for growth.
</details>

<details>
<summary>6. What is route summarization (aggregation), why does it matter in data-center BGP fabrics, and why can `10.0.1.0/24` + `10.0.2.0/24` NOT be summarized into a `/23`?</summary>

It replaces several contiguous, block-aligned prefixes with one shorter prefix (`192.168.4.0/24` through `7.0/24` become `192.168.4.0/22`), shrinking FIB tables and hiding flap churn inside a rack or pod. A `/23` has third-octet block size `2` and must start on an **even** number, but `10.0.1.0/24` and `10.0.2.0/24` straddle the boundary between `10.0.0.0/23` and `10.0.2.0/23`.
</details>

<details>
<summary>7. List the three RFC 1918 private IPv4 ranges, the RFC 6598 CGNAT range, the loopback range, and the APIPA link-local range.</summary>

- **RFC 1918:** `10.0.0.0/8`, `172.16.0.0/12` (`172.16.0.0`–`172.31.255.255`), `192.168.0.0/16`.
- **RFC 6598 CGNAT:** `100.64.0.0/10`, often used for large Kubernetes Pod CIDRs when RFC 1918 space is scarce.
- **Loopback:** `127.0.0.0/8` (`127.0.0.1` localhost, `127.0.0.53` the `systemd-resolved` stub).
- **Link-local (APIPA):** `169.254.0.0/16`, including `169.254.169.254`, the cloud metadata server.
</details>

<details>
<summary>8. State the two IPv6 address compression rules and why literal IPv6 addresses in URLs require square brackets.</summary>

Drop **leading zeros** in each group (`0db8` becomes `db8`), and replace at most **one** run of all-zero groups with `::` (twice is ambiguous). In a URL the colon separates the port, so a literal address goes in brackets: `http://[2001:db8::10]:8080/`.
</details>

<details>
<summary>9. Match the key IPv6 prefixes to their address types: `::1/128`, `2000::/3`, `fc00::/7` (`fd00::/8`), `fe80::/10`, `ff00::/8`, `2001:db8::/32`, and `64:ff9b::/96`.</summary>

- `::1/128`: loopback.
- `2000::/3`: global unicast (starts with `2` or `3`).
- `fc00::/7` (`fd00::/8`): Unique Local Address (`ULA`), private with a random 40-bit Global ID in a `/48`.
- `fe80::/10`: link-local, automatic per interface, needs a `%iface` scope.
- `ff00::/8`: multicast (`ff02::1` all nodes, `ff02::2` all routers).
- `2001:db8::/32`: documentation.
- `64:ff9b::/96`: NAT64 well-known prefix.
</details>

<details>
<summary>10. Why are IPv6 LAN subnets almost always `/64` (except `/127` p2p and `/128` loopback), and how many `/64` subnets are in a `/48` site allocation?</summary>

SLAAC, Neighbor Discovery and RFC 7217 privacy addresses are built around a 64-bit interface identifier. A `/48` leaves `64 - 48 = 16` subnet bits: **`2^16 = 65,536` `/64`s** (a `/56` gives `256`). Point-to-point links use `/127` (RFC 6164), which helps prevent Neighbor Cache exhaustion attacks.
</details>

<details>
<summary>11. Why do IPv6 routing protocols and Router Advertisements use the router's `fe80::` link-local address as the default gateway next hop?</summary>

A link-local address is bound to the link and does not change when the site's global or ULA prefix is renumbered, so adjacencies and host default routes stay stable.
</details>

<details>
<summary>12. Compare the 20-byte IPv4 header and the 40-byte IPv6 header.</summary>

IPv4 is variable (`20`–`60` bytes via `IHL`), carries a header checksum recomputed per hop, and has fragmentation fields (`ID`, `DF`/`MF`, `Fragment Offset`). IPv6 is a fixed `40` bytes with **no header checksum** (relying on the L2 FCS and L4 checksums), **no router fragmentation** (the source fragments via an extension header), and a 20-bit **Flow Label** used with the 5-tuple in ECMP hashes.
</details>

<details>
<summary>13. Where are the `DSCP` and `ECN` bits located in IPv4 and IPv6 headers, and how do AI RDMA fabrics use them?</summary>

Both live in one 8-bit byte (TOS in IPv4, Traffic Class in IPv6). The first `6` bits are **DSCP**, sorting traffic into QoS queues (RoCEv2, storage, management). The last `2` are **ECN**: `00` non-ECT, `01`/`10` ECT, `11` **CE**. Switches set CE when queue depth passes a threshold, and NICs slow down through DCQCN before buffers overflow.
</details>

<details>
<summary>14. Why does `ping -M do -s 1472` test a 1500-byte IPv4 MTU while `ping -6 -M do -s 1452` tests a 1500-byte IPv6 MTU?</summary>

`-s` sets only the ICMP payload. IPv4: `1472 + 8` (ICMP) `+ 20` (IPv4) `= 1500`. IPv6 has a `40`-byte header: `1452 + 8 + 40 = 1500`.
</details>

<details>
<summary>15. How do you configure IPv4 and IPv6 addresses, routes, and MTU transiently (`ip`) versus persistently (`Netplan` and `nmcli`)?</summary>

Transient: `sudo ip addr add 10.23.2.4/24 dev ens4`, `sudo ip link set ens4 mtu 9000 up`, `sudo ip route add default via 10.23.2.1 dev ens4`. Persistent on Ubuntu: `addresses:`, `routes:`, `nameservers:` and `mtu: 9000` in `/etc/netplan/60-fabric.yaml`, then `sudo netplan apply`. On RHEL or Rocky: `sudo nmcli connection modify ...` then `nmcli connection up ...`.
</details>

<details>
<summary>16. What happens if a host is configured with `192.168.1.50/24` and default gateway `192.168.0.1`?</summary>

The gateway is outside the connected `192.168.1.0/24` subnet, so the kernel cannot reach it at Layer 2 and rejects the route with `Error: Nexthop has invalid gateway`.
</details>

<details>
<summary>17. How do you size a Kubernetes cluster's Pod CIDR and Service CIDR for a 1,024-node GPU cluster?</summary>

With `maxPods = 110`, each node gets a **`/24` (`256` IPs)**. For `1,024` nodes that is `262,144` IPs, a **`/14`** (such as `10.64.0.0/14`), and a `/13` leaves 2x headroom. The Service ClusterIP CIDR needs its own non-overlapping `/16` (`65,534` IPs, such as `10.96.0.0/16`).
</details>

<details>
<summary>18. How are GKE VPC-native Pod and Service IPs allocated in Google Cloud, and why must you plan secondary ranges carefully?</summary>

Node IPs come from the subnet's primary range, and Pod and Service IPs from **alias IP secondary ranges**. GKE reserves a `/24` (`256` IPs) per node from the Pod range at the default 110 pods per node, so a `/20` secondary range (`4,096` IPs) caps the cluster at `16` nodes.
</details>

<details>
<summary>19. How should the 8 GPU back-end NICs ("rails") on an 8-GPU server be numbered in a rail-optimized AI fabric?</summary>

Give each rail `r` in `0..7` its own deterministic block, such as `10.100.<rail>.<node>/24`, a `/21` per rail with per-rack `/26`s, or `/31` host-to-leaf links, with GPU `r` on every node connecting to rail `r` leaf switches. Then `10.100.5.42` in a log means **Rail 5 (GPU 5), Node 42**.
</details>

<details>
<summary>20. What are the seven golden rules of cluster IP address planning (IPAM)?</summary>

(1) **Hierarchical and aligned** on power-of-two boundaries so routes summarize. (2) **Strictly non-overlapping** with corporate LANs, VPNs, peered VPCs and container defaults. (3) **One dedicated purpose per block** (OOB BMC, in-band management, storage, per-rail compute, Pods, Services, loopbacks, `/31` links). (4) Size for **4x growth**. (5) **Deterministic encoding** of rack, rail and node in the octets. (6) A **single source-of-truth IPAM** such as NetBox. (7) **Dual-stack or IPv6-ready** where Pod and container scale demands.
</details>

## 2.5 Routing on a host: routing tables, default gateways and forwarding

### Basics before you start

In simple words, routing is how a host decides which neighbour to hand a packet to, so that the packet eventually reaches its destination.

- **Routing table.** A routing table is a list of rules. Each rule says "packets for this prefix go out this interface, via this next hop". The kernel reads the table for every packet.
- **Route.** A route is one line in that table, such as `10.30.0.0/16 via 10.20.0.254 dev eno1`.
- **Default route.** The default route matches everything that no other route matches. It is written `default` (`0.0.0.0/0` for IPv4 and `::/0` for IPv6), and it points at the default gateway.
- **Gateway, or next hop.** The gateway is the router that receives the packet next. The host hands the frame to the gateway's MAC address, but the packet still carries the final destination IP.
- **Router.** A router moves packets between networks. A Linux host becomes a router when you turn on forwarding (section 7 below).
- **Source address.** The source address is the IP your packet claims to come from. The reply comes back to that address, so a wrong source can break the reply even when the request got through.
- **Policy routing.** Policy routing picks a routing table by a rule, for example "traffic from this address uses table 101". Without it, there is one table and one answer for each destination.

A tiny example. A server wants to reach 8.8.8.8. No specific route matches, so the kernel uses the default route. It hands the frame to the gateway 10.20.0.1, and the gateway takes it from there.

### 1. The routing decision

Every packet a host creates or forwards triggers a **route lookup** in the kernel's FIB (Forwarding Information Base, the kernel's route table organised for fast search). The kernel takes the destination address, and often the source address, input interface, TOS/DSCP and mark, and finds the next hop and the outgoing interface. The lookup ends in one of five outcomes:

- **Local delivery:** the destination is one of this host's own addresses, so the packet goes up the stack.
- **On-link (connected) delivery:** the destination is in a subnet attached to an interface. The kernel resolves its MAC with ARP or NDP and sends the frame straight there.
- **Via a gateway:** the frame goes to the gateway's MAC while the destination IP stays unchanged. The gateway continues the process.
- **Special action:** the packet is dropped silently (`blackhole`) or rejected with ICMP (`unreachable`, `prohibit`).
- **No route:** the host reports `Network is unreachable` (`ENETUNREACH`).

The rules pick a table, the lookup picks a route, and the route type decides what happens. When a packet misbehaves, ask which of the five it hit.

### 2. Reading the routing table

![Route choice](/img/tr/net-02/06-route-pick.jpg)

*Figure 2.5.1. Longest-prefix match on a sample table and how to read each column.*

```bash
ip route show                     # IPv4 main table (default view);  ip -4 route
ip -6 route show                  # IPv6
ip route show table all           # all tables (including local and any custom tables)
route -n ; netstat -rn            # legacy tools (net-tools): same information, older format
```

Example from a GPU server with management and fabric NICs:

```text
default via 10.20.0.1 dev eno1 proto dhcp src 10.20.0.45 metric 100
10.20.0.0/24 dev eno1 proto kernel scope link src 10.20.0.45 metric 100
10.100.0.0/24 dev ens1f0 proto kernel scope link src 10.100.0.45
10.100.1.0/24 dev ens2f0 proto kernel scope link src 10.100.1.45
10.30.0.0/16 via 10.20.0.254 dev eno1 proto static metric 50
172.17.0.0/16 dev docker0 proto kernel scope link src 172.17.0.1 linkdown
blackhole 192.0.2.0/24 proto static
```

Each line starts with the destination prefix (`default` means `0.0.0.0/0`), followed by attributes:

| Attribute | Meaning |
|---|---|
| `via <gateway>` | Next-hop router; absent for connected routes. The gateway must be reachable on a connected route (otherwise `Nexthop has invalid gateway`). |
| `dev <if>` | Outgoing interface |
| `proto` | Who installed it: `kernel` (from an interface address), `dhcp`, `static`, `boot`, `ra` (IPv6 router advertisement), `bgp`, `ospf`, `zebra`/`bird`/`frr`, `redirect` |
| `scope` | `global` (via a gateway), `link` (on-link), `host` (this host) |
| `src <addr>` | **Preferred source address** for packets using this route |
| `metric <n>` | Preference among routes with the *same prefix*: lower wins |
| `linkdown` / `dead` | Interface has no carrier |
| `onlink` | Treat the gateway as on-link even if no connected prefix covers it (cloud /32 setups) |
| `mtu`, `advmss`, `initcwnd` ... | Per-route TCP/path tuning |
| `nexthop ... weight` | Multipath (ECMP) members |

Connected routes are created by the kernel when you assign an address with a prefix: `ip addr add 10.100.0.45/24 dev ens1f0` adds `10.100.0.0/24 dev ens1f0 proto kernel scope link src 10.100.0.45`, and deleting the address deletes the route.

#### Longest-prefix match and metrics

When several routes match a destination, the kernel chooses in this order:

1. The **longest prefix** (most specific) wins: `10.30.0.0/16` beats `default`, and `10.30.5.0/24` beats `10.30.0.0/16`.
2. With equal prefix lengths, the **lowest metric** wins. Equal metrics count as multipath only if configured so; otherwise the first installed route is used, which you should not rely on.
3. Policy rules (below) can select a different table before any of this happens.

Destination 10.30.7.8 matches `10.30.0.0/16 via 10.20.0.254` and `default via 10.20.0.1`, and the /16 wins. Destination 8.8.8.8 matches only `default`. For a tie, two routes to the same /24 with metrics 100 and 200: the kernel uses 100, and if its interface loses carrier it takes over to 200 automatically. This is how "primary" and "backup" paths are expressed on a host.

#### The default gateway

The default route matches everything no more specific route covers, and its next hop is the default gateway (conventionally the first usable address, but only a convention). Without it a host reaches only connected and static destinations.

Multiple default routes are a common accident on multi-NIC servers, often because each NIC gets one from DHCP. With equal metrics the kernel uses the first, with different metrics the lowest, and replies arriving on the wrong NIC may be dropped by `rp_filter`. Keep exactly one default route per routing table and reach other networks with specific routes or policy routing.

```bash
ip route show default
ip route replace default via 10.20.0.1 dev eno1 metric 100        # idempotent set
ip route del default via 10.99.0.1 dev ens1f0                      # remove an unwanted default
```

`replace` is idempotent: running it twice leaves the same result, so it is safe in scripts that may rerun.

#### `ip route get`: ask the kernel

Reading the table tells you what should happen, `ip route get` runs the real lookup and tells you what will happen.

```bash
ip route get 10.30.7.8                       # 10.30.7.8 via 10.20.0.254 dev eno1 src 10.20.0.45 uid 1000
ip route get 10.100.1.77                     # on-link: 10.100.1.77 dev ens2f0 src 10.100.1.45
ip route get 8.8.8.8 from 10.100.0.45 iif lo # what if the source were this address? (policy routing)
ip route get 10.30.7.8 mark 0x10             # firewall mark (used with policy rules)
ip -6 route get 2001:db8::1
```

It reports the chosen device, gateway and **source address**, which makes it the most useful debugging command in this chapter. When a route looks right but traffic goes the wrong way, run `ip route get` before you change anything.

### 3. Routing tables, rules and special routes

One table cannot express "traffic from this NIC goes this way", so Linux keeps several (names in `/etc/iproute2/rt_tables`).

| Table | ID | Content |
|---|---|---|
| `local` | 255 | Local and broadcast addresses (`local 10.20.0.45 dev eno1`, `local 127.0.0.0/8 dev lo`), kernel-maintained; consulted first |
| `main` | 254 | The ordinary table that `ip route` shows; connected, static, DHCP and daemon routes |
| `default` | 253 | Usually empty fallback |
| custom (e.g. 100, 200, `fabric0`) | 1-252, 256+ | Policy routing: one table per NIC/tenant/VRF |

The routing policy database, managed with `ip rule`, is a prioritised list that decides which table to consult based on source, destination, incoming interface, TOS, fwmark, uid and so on. Defaults:

```text
$ ip rule show
0:      from all lookup local
32766:  from all lookup main
32767:  from all lookup default
```

#### Policy routing in plain words

Policy routing says "for this kind of traffic, use this table first". Custom rules get a lower number than the defaults, so they are checked first. If a packet matches no custom rule, it falls through to `main` as before.

For example, `ip rule add from 10.100.1.45/32 table 101` plus `ip route add default via 10.100.1.1 dev ens2f0 table 101` makes traffic sourced from that address use its own default gateway. A reply from 10.100.1.45 matches the custom rule and uses table 101, while any other source falls through to `main`. Same machine, same destination, two roads, decided by the source address.

Check it in three steps: `ip rule show` (is the rule there, and in what order?), `ip route show table 101` (does the table have the route you expect?), and `ip route get 8.8.8.8 from 10.100.1.45` (does the real lookup pick the right device?). The third step is the one that proves it works.

#### Special route types

```bash
sudo ip route add blackhole 192.0.2.0/24            # silently drop (summary routes, security, avoiding loops)
sudo ip route add unreachable 198.51.100.0/24       # drop + ICMP host unreachable
sudo ip route add prohibit 203.0.113.0/24           # drop + ICMP administratively prohibited
sudo ip route add throw 10.9.0.0/16 table 101       # in a table, "stop looking in this table"
sudo ip route add local 10.200.0.1/32 dev lo        # make an address local (anycast/VIP on loopback)
ip route show type blackhole
```

The difference is what the sender hears back: nothing for blackhole, ICMP unreachable or administratively prohibited for the other two.

#### ICMP errors that report a routing failure

ICMP is the control message protocol that routers and hosts use to report problems. A routing failure produces one of a few standard messages. The table lists the ones you will see most often.

| ICMP message | Sent by | Means |
|---|---|---|
| Destination unreachable, network (type 3, code 0) | A router | It has no route to the destination network |
| Destination unreachable, host (type 3, code 1) | The last router | The network is known, but the host did not answer ARP |
| Destination unreachable, port (type 3, code 3) | The destination host | Nothing listens on that UDP port. `traceroute` depends on this to stop |
| Fragmentation needed (type 3, code 4) | A router | The packet is too big and DF is set. It carries the next-hop MTU |
| Administratively prohibited (type 3, code 13, typically) | A firewall or a `prohibit` route | A rule rejected the packet on purpose |
| Time exceeded (type 11, code 0) | A router | TTL reached 0. `traceroute` uses this to list each hop |

IPv6 has the same idea in ICMPv6 type 1 (destination unreachable) with codes for no route, address unreachable and port unreachable, and type 2 for Packet Too Big.

The key difference is local versus remote. When the local kernel has no route, it returns `Network is unreachable` at once, and no packet ever leaves the host, so no ICMP is involved. When a router along the path has no route, the packet leaves, and an ICMP error comes back. Read the message in the error to tell which side produced it.

#### Loopback, VIPs and dummy interfaces

`lo` carries `127.0.0.1/8` and `::1`, is always up, and any `127.x.y.z` address is local (systemd-resolved uses 127.0.0.53). Hosts often add service or router-ID addresses as `/32` on `lo` or a `dummy` interface (`ip link add dummy0 type dummy; ip addr add 10.255.0.45/32 dev dummy0`). They stay up whatever happens to physical links, which is why BGP designs advertise them. To see local addresses: `ip route show table local`.

#### Adding and deleting routes by hand

To reach `192.168.45.0/24` through a router at `10.23.2.44`, tell the kernel to use that door instead of the default:

```
# ip route add 192.168.45.0/24 via 10.23.2.44
# ip route del 192.168.45.0/24
```

The return path matters too: hosts on `192.168.45.0/24` need a route back, or your new route is useless. To remove the default gateway run `ip route del default`, and to set it again `ip route add default via gw-address dev interface` (the gateway must be in a subnet attached to one of your interfaces). Keep it simple: give local hosts only a default route and let the routers do routing between subnets.

### 4. Choosing the source address

The receiver replies to the source address, so a wrong choice means the reply may never come back. For a packet the host generates, the kernel uses the address the application bound, otherwise the route's `src` if set, otherwise the primary address of the output interface in the same subnet as the next hop (`ip addr` marks others `secondary`). For IPv6, RFC 6724 rules choose by scope, prefer public over temporary addresses according to `use_tempaddr`, and look at the longest common prefix.

Practical results: a packet to the Internet leaves through the default-gateway NIC with that NIC's address; traffic to a connected subnet uses the address on that subnet; if two NICs share a subnet (bad practice) either may be used; an application bound to `0.0.0.0` gets the chosen source per destination. A service that must answer from one address has to bind to it, or you need policy routing. The `src` attribute pins the source for a route (`ip route add 10.30.0.0/16 via ... src 10.20.0.45`). If replies leave with the wrong source, check the bound address first, then the route's `src`.

### 5. Multiple interfaces: weak host model, rp_filter and asymmetric routing

Take a server with two NICs on two subnets. A request arrives on NIC B for B's address, and the reply leaves through NIC A. Linux uses the **weak host model** for IPv4: addresses belong to the whole host, not one card, so the kernel accepts a packet addressed to any local address on any interface, and (subject to the ARP policies above) may answer from any interface.

Reply routing depends only on the destination unless policy routing says otherwise, so the reply follows the main table. It may leave NIC A with B's address, and the client, a firewall or the host itself may drop it. This is **asymmetric routing**.

**Reverse path filtering** (`rp_filter`) drops packets whose source address would not route back out the interface they arrived on, assuming such a source is forged.

| `net.ipv4.conf.<if>.rp_filter` | Behaviour |
|---|---|
| 0 | No source validation |
| 1 | **Strict**: the best route back to the source must use the same interface |
| 2 | **Loose**: the source must be reachable via *any* interface |

The effective value is the maximum of `conf.all.rp_filter` and `conf.<if>.rp_filter`. On a multi-homed server with per-NIC subnets and asymmetric flows (rails, storage, VIPs), strict mode causes silent drops that look like packet loss. Find them with `nstat -z | grep -i IPReversePathFilter`. Set `rp_filter` to 2 (or 0 where that fits) and use policy routing so replies leave the NIC the requests arrived on.

```bash
sysctl net.ipv4.conf.all.rp_filter net.ipv4.conf.default.rp_filter net.ipv4.conf.eth0.rp_filter
nstat -az | egrep 'IPReversePathFilter|IpInAddrErrors'
sudo sysctl -w net.ipv4.conf.all.log_martians=1        # log packets with impossible sources (see dmesg)
```

#### Diagnosing "SSH works on NIC A but not NIC B"

1. `ip addr`, `ip route`, `ip rule`: are both NICs configured on distinct subnets with one default gateway?
2. Ping the server's B address from a client on subnet B, and run `sudo tcpdump -ni any host <client> and icmp` on the server. Do requests arrive, and on which interface do replies leave?
3. `ip route get <client IP> from <B address>`: does the reply leave on NIC B? If not, add policy routing.
4. Check `nstat` for `IPReversePathFilter` and relax `rp_filter`.
5. Check `arp_ignore` and `arp_announce` so the right NIC answers ARP for the right address.

Fix the routing with policy routing before you relax `rp_filter`.

### 6. Static routes and persistence

Routes added with `ip route add` live only in kernel memory and disappear on reboot or interface reconfiguration. To keep one, put it in your distribution's network manager. This Netplan file sets a default route and a static route on `eno1`, and gives `ens1f0` its own table with a source rule:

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

```bash
sudo nmcli connection modify eno1 +ipv4.routes "10.30.0.0/16 10.20.0.254 50"      # NetworkManager
sudo nmcli connection modify eno1 ipv4.never-default no ; sudo nmcli connection modify ens1f0 ipv4.never-default yes   # keep a NIC from installing a default route
# systemd-networkd:  [Route] Destination=10.30.0.0/16 Gateway=10.20.0.254 Metric=50   in /etc/systemd/network/*.network
# DHCP-learned routes: dhclient / NM take them from DHCP options (3 router, 121 classless static routes)
```

On a cluster, push the same routes with configuration management (Ansible templates for netplan or a `systemd-networkd` role), and check them after every boot, because one forgotten node fails later. Dynamic routing daemons such as FRR and BIRD install routes with their own `proto` and replace static configuration at scale.

Runtime commands (these change only the running system):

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

### 7. Linux as a router: forwarding

By default a Linux host does not forward packets between its interfaces, so it behaves as an end system. To make it a router, turn forwarding on:

```bash
sysctl net.ipv4.ip_forward net.ipv6.conf.all.forwarding           # 0 = host, 1 = router
sudo sysctl -w net.ipv4.ip_forward=1                               # or per interface: net.ipv4.conf.<if>.forwarding
echo 'net.ipv4.ip_forward = 1' | sudo tee /etc/sysctl.d/90-forward.conf ; sudo sysctl --system
```

The `tee` line persists the setting. With forwarding on, the host routes packets whose destination is not local, decrementing the TTL and rewriting the L2 header (before, such a packet was discarded). IPv6 forwarding changes how router advertisements are handled, and `accept_ra=2` is needed to keep SLAAC. `rp_filter` and ICMP redirect handling now matter. If traffic still does not pass, check the firewall FORWARD policy first: the nftables `forward` hook governs transit traffic, and its default policy is often `DROP` under Docker. NAT, usually a masquerade rule, lets a private network share one address.

```bash
# Minimal NAT router (nftables); replace names.
sudo nft add table ip nat
sudo nft 'add chain ip nat postrouting { type nat hook postrouting priority 100 ; }'
sudo nft add rule ip nat postrouting oifname "eno1" masquerade
```

Forwarding shows up as a lab-subnet gateway, a bastion or NAT instance, a VPN or WireGuard concentrator, or a software router running FRR. Kubernetes nodes forward pod traffic through the kernel: kubeadm and the runtimes require `ip_forward=1`, and `br_netfilter` with `net.bridge.bridge-nf-call-iptables=1` lets iptables see bridged pod traffic. At high packet rates a software router needs NIC multi-queue and IRQ affinity, and often XDP/DPDK or hardware.

#### ICMP redirects and source routing

A router sends an ICMP Redirect when it forwards a packet out the same interface it arrived on, to a next hop on the sender's own subnet ("the better door is next to you"). The host may install a cached host route marked `proto redirect`. Redirects are a legacy feature that complicates security and troubleshooting, so production hosts turn them off with `net.ipv4.conf.all.accept_redirects=0`, `send_redirects=0` and `secure_redirects=0`, and disable IP source routing with `accept_source_route=0`. Check with `sysctl -a | grep -E 'redirects|source_route'`.

### 8. Multipath (ECMP) routes

When two links of equal cost lead to the same destination, a multipath route uses both. The kernel picks one next hop per flow with a hash, so the packets of a flow stay in order. This is called **ECMP** (equal-cost multipath).

```bash
sudo ip route add 10.200.0.0/16 \
   nexthop via 10.100.0.1 dev ens1f0 weight 1 \
   nexthop via 10.100.1.1 dev ens2f0 weight 1
ip route show 10.200.0.0/16
sysctl net.ipv4.fib_multipath_hash_policy    # 0 = L3 (src/dst IP), 1 = L4 (5-tuple), 2 = inner L3 for encapsulated, 3 = custom fields
sysctl net.ipv4.fib_multipath_use_neigh      # skip next hops whose neighbour is failed
```

The hash policy decides which packet fields feed the calculation. L3-only hashing (policy 0) sends every connection between the same two hosts down the same path, because there is no port entropy (variety in the hash inputs). That is why data-centre fabrics hash on the full **5-tuple** (policy 1). In AI clusters with RDMA, the UDP source port varies per queue pair to give the fabric entropy, and NCCL, the GPU collective library, sets multiple QPs per connection for the same reason. Host-level ECMP across NICs is usually done with a bond (see the LACP section of the Ethernet part) or per-rail routing, and a default multipath route is not the usual choice unless the design wants L3 ECMP with BGP to the host.

### 9. Containers, VMs and Kubernetes: more routing tables than you think

Each network namespace has its own interfaces and routing tables. A namespace is the Linux isolation tool that containers use, and it gives each pod a private network stack. A pod's routing table is therefore separate from its node's. A pod has a default route through the CNI's gateway (the host-side veth peer or bridge address). The node holds routes to each pod's /32 or /24, possibly through overlay tunnel devices (VXLAN, Geneve, IPIP), or BGP-advertised pod prefixes as in Calico and Cilium native routing.

When pod traffic fails, check routes in both namespaces: `kubectl exec ... -- ip route` or `nsenter -t <pid> -n ip route` for the pod, and `ip route | grep -E 'cali|cni|flannel|cilium|vxlan'` on the node. Pods with `hostNetwork: true` use the node's tables. Docker's `docker0` (172.17.0.0/16) appears as a connected route and can collide with real networks, so change `default-address-pools` in `/etc/docker/daemon.json`. Cloud VMs have cloud-managed routes (a default via the subnet gateway, `/32` host routes with `onlink`, and cloud route tables outside the VM), so leave them in place.

### 10. Diagnosing routing problems

Work through these steps from the top: the route, then the neighbour, then the packets on the wire. The commands are `ip -br addr`, `ip -br link`, `ip route show table all`, `ip rule show`, `ip route get <dest> [from <src>]`, `ip neigh`, `sysctl net.ipv4.conf.all.rp_filter net.ipv4.ip_forward`, `ss -tn`, `tracepath`, `mtr -n`, `sudo tcpdump -ni any`, `nstat -z | grep -i drop`, `nft list ruleset` and `conntrack -L`. Document the intended routing for each class of server, then automate an audit that compares actual routes with it.

### How it fails

In simple words, these are the routing failures seen most often, with the cause and the fix for each.

1. **Traffic leaves through the wrong NIC.** Two default routes exist, or a rail NIC installed a default with a lower metric. Keep one default route per table, and set `ipv4.never-default yes` on the other NICs.
2. **A static route works, then disappears after a reboot.** It was added with `ip route add`, which lasts only until reboot. Move it into Netplan or NetworkManager.
3. **SSH works on NIC A but not on NIC B.** Requests arrive on B, but replies leave on A because the main table has one default. Add a policy table for B, then check `rp_filter`.
4. **Packets vanish with no error on the sender.** Strict `rp_filter` drops asymmetric packets silently. Check `nstat -az | grep -i ReversePath`, then set `rp_filter` to 2 and fix the routing.
5. **A destination is silently black-holed.** A `blackhole` route is in the table, usually a leftover summary route. Check `ip route show type blackhole`, and remove it or narrow it.
6. **The router does not forward between its interfaces.** `ip_forward` is 0, or the firewall FORWARD policy drops transit traffic. Check `sysctl net.ipv4.ip_forward` and the nftables forward chain.
7. **One ECMP link runs hot while the other is idle.** The hash policy is 0, so all connections between the same two hosts share one path. Set `fib_multipath_hash_policy=1`.
8. **A host route appears that you did not add.** `proto redirect` routes come from ICMP redirects. Set `accept_redirects=0` on production hosts.
9. **A pod cannot reach a host on another node.** The node has no route to the pod CIDR, or the remote route points at the wrong peer. Check `ip route` on both nodes, and check the pod's own table with `nsenter`.
10. **A service replies from the wrong address.** It bound to `0.0.0.0`, and the route picked a source that the client does not expect. Bind the service to the right address, or fix the route's `src`.

### 11. Common mistakes

- Two or more default routes, or a default on every DHCP-configured NIC; a gateway not on a connected subnet; a mask that disagrees with the real network; overlapping prefixes on different interfaces without understanding metric and longest-prefix rules.
- Forgetting the return path, since a route to a remote network fails if the remote side has no route back.
- Relying on routes added with `ip`, which vanish on reboot.
- Strict `rp_filter` on multi-homed hosts (silent drops), ICMP redirects left on in production, and enabling forwarding without reviewing the FORWARD policy, NAT and `rp_filter`.
- Debugging with `ping` alone, which hides the interface and source address used, and forgetting that containers and namespaces have their own routing tables.

### 12. Interview angles

- How does a Linux host decide where to send a packet? What if two routes match? (Longest prefix, metric, policy rules and tables.)
- What does `default via 10.0.0.1 dev eth0` mean? What requirement does the gateway meet?
- A server has two NICs on two subnets and the reply goes out the wrong one. Why, and how do you fix it? (Weak host model, asymmetric routing, policy routing, `rp_filter`.)
- What does `ip_forward` do? What else do you need for a NAT router?
- What is `rp_filter` and why does it drop legitimate packets sometimes?
- Explain `ip route get` output. What is the `src` field?
- How do pods reach other nodes' pods in your CNI? Where are the routes?
- What are ICMP redirects and why disable them?
- What is a blackhole route and when would you use one? (Summary-route anchors, DDoS mitigation, avoiding loops.)

### Checkpoint questions (20)

<details>
<summary>1. In what exact order does the Linux kernel select a route from a routing table?</summary>

Inside one table the kernel applies Longest-Prefix Match (`LPM`) first: a `/32` beats a `/24`, a `/24` beats a `/16`, and a `/16` beats the `/0` default, whatever the metric. Only when two routes have the same prefix length does it use the lowest metric.
</details>

<details>
<summary>2. What is the difference between a connected (`scope link`) route and an indirect (`via`) route at the ARP/NDP layer?</summary>

With a connected route (`10.0.0.0/24 dev ens4 proto kernel scope link src 10.0.0.15`) the kernel ARPs for the destination's own MAC. With an indirect route (`default via 10.0.0.1 dev ens4`) it ARPs for the gateway's MAC, addresses the frame to the gateway, and the IPv4 header keeps the final destination IP.
</details>

<details>
<summary>3. What rule must a gateway IP (`via <gw>`) satisfy, and what does the `onlink` flag do?</summary>

The gateway must sit inside a connected (`scope link`) subnet on that interface, otherwise the kernel rejects the route with `Error: Nexthop has invalid gateway`. `onlink` tells the kernel to treat the gateway as directly attached and ARP for it, used when the host's own address (such as a `/32` cloud address) does not cover the gateway's prefix.
</details>

<details>
<summary>4. What does `ip route get 93.184.216.34` (and `ip route get <dst> from <src> iif <dev>`) show that `ip route show` does not?</summary>

`ip route show` lists only the `main` table. `ip route get` runs the kernel's full FIB and `ip rule` policy-routing lookup for one destination (optionally with a source IP, interface or fwmark) and prints the winning table, next hop `via`, egress `dev`, chosen `src` IP and cached Path MTU.
</details>

<details>
<summary>5. Compare the four special route types: `local`, `blackhole`, `unreachable`, and `prohibit`.</summary>

- **`local`**: delivers to the host itself; lives in table `255` with loopback and every local interface IP.
- **`blackhole`**: drops silently with no ICMP reply; used on summary-route anchors to prevent loops and for DDoS mitigation.
- **`unreachable`**: drops and sends ICMP Host or Network Unreachable; local sockets fail at once with `EHOSTUNREACH` or `ENETUNREACH`.
- **`prohibit`**: drops and sends ICMP Administratively Prohibited; local sockets fail with `EACCES`.
</details>

<details>
<summary>6. Why do routers and GPU nodes assign `/32` (or `/128`) addresses to the loopback interface (`lo`) or a `dummy0` interface?</summary>

A physical NIC goes down when its cable or switch port flaps, and its IP goes with it. `lo` and `dummy` interfaces are virtual and stay `UP` while the kernel runs, so they make a steady router ID, BGP session source, or health-check or anycast VIP that any active uplink can reach.
</details>

<details>
<summary>7. Why must an IPv6 route with a link-local next hop (`fe80::1`) always include `dev <iface>`?</summary>

Every IPv6-enabled interface uses the same `fe80::/64` prefix, so `fe80::1` alone is ambiguous. `dev ens4` or `fe80::1%ens4` tells the kernel which link the neighbor is on.
</details>

<details>
<summary>8. What are the three default Linux routing tables (`255`, `254`, `253`) and their `ip rule` priorities (Networking and Kubernetes, chapter 2)?</summary>

Priority `0` points to the `local` table (`255`: local interface IPs and broadcast routes), priority `32766` to `main` (`254`: connected, static and DHCP routes that `ip route show` lists), and priority `32767` to `default` (`253`: a normally empty fallback). Rules are checked in ascending priority order.
</details>

<details>
<summary>9. Why is configuring a default gateway on more than one NIC a classic multi-homed server bug?</summary>

A default route matches every destination. If a storage or GPU rail NIC (or a second DHCP lease) installs a default with a lower or equal metric, outbound internet and management traffic is hijacked onto the private network and blackholed, or replies leave through the wrong NIC.
</details>

<details>
<summary>10. How does Policy-Based Routing (`ip rule` + `/etc/iproute2/rt_tables`) solve asymmetric routing on a multi-NIC server?</summary>

Create a dedicated table per extra NIC. For `eth1` with `10.100.0.15/24` and gateway `10.100.0.1`: add `100 rail0` to `/etc/iproute2/rt_tables`, `ip route add default via 10.100.0.1 dev eth1 table rail0`, then `ip rule add from 10.100.0.0/24 table rail0 priority 100`. Any packet sourced from `eth1`'s IP now routes out `eth1`.
</details>

<details>
<summary>11. What is Linux's "weak host model", and how does it cause asymmetric routing when a server has multiple NICs?</summary>

Linux treats IP addresses as belonging to the host as a whole, and the FIB lookup depends only on the destination IP. If a client sends a request to `eth1`'s IP `10.100.0.15` and the best `main` route for that client points out `ens4`, Linux accepts the packet on `eth1` and sends the reply out `ens4` with source IP `10.100.0.15`.
</details>

<details>
<summary>12. Explain the three modes of `rp_filter` (`0`, `1`, `2`), how the effective value is calculated, and how to check for `rp_filter` drops.</summary>

- `0`: disabled.
- `1` (strict): dropped unless the best route back to the source leaves through the interface it arrived on.
- `2` (loose): accepted if the source is reachable through any interface.

`effective_rp_filter = max(net.ipv4.conf.all.rp_filter, net.ipv4.conf.<if>.rp_filter)`, so lower both `all` and `<if>`. Check drops with `nstat -az | grep -iE 'InAddrErrors|ReversePath'`.
</details>

<details>
<summary>13. What four steps are required to make a Linux host act as a router between two networks (How Linux Works, chapter 9)?</summary>

(1) Enable forwarding: `sysctl -w net.ipv4.ip_forward=1` and `net.ipv6.conf.all.forwarding=1`. (2) Make sure the `nftables` or `iptables` `FORWARD` chain lets traffic pass between the interfaces. (3) Point downstream hosts at the router and give upstream routers a return route, or add `MASQUERADE` SNAT for a private downstream network. (4) Tune `rp_filter` and disable ICMP redirects with `send_redirects=0` and `accept_redirects=0`.
</details>

<details>
<summary>14. What is an ICMP Redirect, and why should `accept_redirects` and `send_redirects` be disabled (`0`) on servers?</summary>

A router sends a Redirect when it sees a host forward a packet to it although a better next-hop router sits on the same LAN subnet. Accepting redirects lets an attacker or misconfigured router inject host routes into the routing cache, so production servers set `accept_redirects=0` and `send_redirects=0`.
</details>

<details>
<summary>15. How does Equal-Cost Multipath (`ECMP`) work on a Linux host, and why must you set `net.ipv4.fib_multipath_hash_policy = 1`?</summary>

A multipath route lists several `nexthop via ... dev ... weight ...` entries for one prefix. The legacy default `fib_multipath_hash_policy = 0` hashes only source and destination IP, so all TCP connections between two hosts land on one link. Policy `1` hashes the full 5-tuple (source IP, destination IP, protocol, source port, destination port), spreading parallel connections across all uplinks. Pair it with `fib_multipath_use_neigh = 1` to skip next hops whose ARP neighbour has failed.
</details>

<details>
<summary>16. Why is per-packet round-robin load balancing across two links avoided for TCP and RDMA flows?</summary>

Consecutive packets on different paths can arrive out of order. In TCP that triggers triple duplicate ACKs and false fast-retransmit rate cuts. In RoCEv2/InfiniBand using `RC` QPs without adaptive routing, it triggers sequence-error drops and go-back-N retransmissions. Hashing on the 5-tuple keeps each flow in order on one path.
</details>

<details>
<summary>17. How do you persist static routes and policy-routing rules in `Netplan` (Ubuntu) and `NetworkManager` (`nmcli`, RHEL/Rocky)?</summary>

In `/etc/netplan/*.yaml` add `routes:` (`to:`, `via:`, `metric:`, `table:`) and `routing-policy:` (`from:`, `table:`, `priority:`) under the interface, and test with `sudo netplan try`. In NetworkManager: `nmcli connection modify <conn> +ipv4.routes "10.200.0.0/16 10.0.0.254" +ipv4.routing-rules "priority 100 from 10.100.0.0/24 table 100"`. To stop a secondary NIC adding default routes set `ipv4.never-default yes`.
</details>

<details>
<summary>18. What does a Kubernetes node's routing table look like under an overlay CNI versus a direct-routing / BGP CNI?</summary>

Both enable `net.ipv4.ip_forward=1`, and each local Pod has a `/32` host route into its `veth` (`10.244.1.5 dev cali1234 scope link`). For remote Pods, a direct-routing or BGP CNI (Calico, Cilium native routing) installs `/24` routes pointing at each peer node's underlay IP (`10.244.2.0/24 via 10.0.0.16 dev ens4`), while an overlay CNI routes the remote `/24`s into a tunnel device such as `flannel.1` or `cilium_vxlan`.
</details>

<details>
<summary>19. On an 8-GPU server with management (`eno1`), storage (`eno2`), and 8 RoCE rail NICs (`ens1f0..ens8f0`), how should routing be structured?</summary>

(1) Exactly one default route in `main`, on `eno1`, with `ipv4.never-default yes` on all other NICs. (2) A specific static route for storage, `10.30.0.0/16 via 10.30.4.1 dev eno2`. (3) Each rail NIC on its own subnet `10.100.R.0/24`; if rails are L3-routed across leaf and spine, add per-rail policy tables with `ip rule add from 10.100.R.N/32 table 10R`. (4) Set `rp_filter=2`, `arp_ignore=1` and `arp_announce=2`.
</details>

<details>
<summary>20. Walk through the 4-step command sequence to debug "Host A cannot reach Host B (`10.200.5.42`)".</summary>

(1) `ip route get 10.200.5.42` (also `from <src_ip>`) to confirm table, next-hop gateway, outgoing `dev` and `src`. (2) `ip neigh show dev <dev>` to see whether the next hop's MAC is `REACHABLE`, `FAILED` or `INCOMPLETE`. (3) `sudo tcpdump -ni <dev> host 10.200.5.42` while pinging, to see whether packets leave `<dev>` and whether replies return on it or another NIC. (4) On Host B, `ip route get <src_ip>` and `nstat -az | grep InAddrErrors` to verify the return path and `rp_filter`.
</details>

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, and a fix. Work through the checks before you touch anything. Read each output, and decide what the next command should be. The method is the same each time: say the symptom, check the route, check the neighbour, check the packets, then fix the smallest thing and verify it.

These four cases use only the commands and ideas in this chapter.

#### Case 1: cannot reach another subnet (missing route or gateway)

##### Situation

A GPU node at `10.20.0.45/24` can ping its neighbour `10.20.0.9`. It cannot reach `10.30.7.8` on the storage subnet. The application reports `Network is unreachable`.

##### What you check first

```bash
ip -br addr                    # is the node's own address and prefix right?
ip route show                  # is there a default route, or a route for 10.30.0.0/16?
ip route get 10.30.7.8         # what does the kernel do with this destination?
```

##### What the output tells you

`ip route show` lists only the connected 10.20.0.0/24 line and no `default` line. `ip route get 10.30.7.8` prints `RTNETLINK answers: Network is unreachable`. The kernel has no route that matches, so the packet never leaves the host. No ICMP is involved, because the local kernel refused the packet at once. If the default line exists but the gateway still fails, check the neighbour table next with `ip neigh show dev eno1` and look for `FAILED` on `10.20.0.1`.

##### The fix

Add the missing route, then confirm it with the kernel and not just by looking at the table:

```bash
sudo ip route replace default via 10.20.0.1 dev eno1          # if the default is missing
sudo ip route replace 10.30.0.0/16 via 10.20.0.254 dev eno1  # if a specific route is missing
ip route get 10.30.7.8                                         # must now name a gateway and a dev
```

Then make the change permanent in Netplan or NetworkManager, as shown in the routing section. A runtime route alone disappears at the next reboot.

#### Case 2: duplicate IP and ARP flapping

##### Situation

Pings to `10.20.0.45` succeed some of the time and time out at other times. A second host reports the same address. The switch log shows the MAC for `10.20.0.45` moving between two ports every few seconds.

##### What you check first

```bash
ip -br link                              # the MAC of this host's NIC
sudo arping -D -I eno1 -c 2 10.20.0.45   # duplicate address detection for MY address
ip neigh show 10.20.0.45                 # which MAC does the cache hold right now?
sudo tcpdump -nn -e -i eno1 arp          # who answers, and with which MAC?
```

##### What the output tells you

If `arping -D` gets a reply, another host already uses the address, and `arping -D` exits non-zero. The reply's source MAC differs from this host's MAC in `ip -br link`, so the other machine is the one answering. The `tcpdump` output shows two different MACs answering for the same IP, and that is what makes the switch move the entry between ports. `ip neigh` may show a `STALE` or `REACHABLE` entry that changes between runs. The cause is either a second host with the same IP, or a cloned VM with the same MAC as this one.

##### The fix

Find the other owner by its MAC. On the switch, look for that MAC (`show mac address-table`), or on a Linux bridge run `bridge fdb show | grep <mac>`. Then change the address on the wrong host, or give the cloned VM a new MAC. Changing the MAC needs the link down:

```bash
sudo ip link set dev eno1 down
sudo ip link set dev eno1 address 02:00:00:aa:bb:cc
sudo ip link set dev eno1 up
sudo ip neigh flush dev eno1                                   # drop stale entries on this host
sudo arping -D -I eno1 -c 2 10.20.0.45                         # should now get no reply
```

#### Case 3: MTU black hole (large packets hang)

##### Situation

Small requests to `10.30.7.8` work, and `ping` works. A large file copy to the same host starts, then stops after a few seconds. The TCP connection stays open, and the transfer never moves again.

##### What you check first

```bash
ip link show eno1 | grep mtu                        # the local MTU
ping -M do -s 1472 -c 2 10.30.7.8                   # 1500-byte packet, do not fragment
ping -M do -s 1372 -c 2 10.30.7.8                   # 1400-byte packet, do not fragment
tracepath 10.30.7.8                                  # path MTU, hop by hop
```

##### What the output tells you

If `ping -M do -s 1472` says `message too long, mtu=1500`, the local MTU is the limit, and the problem is in this host's own configuration. If it says `Frag needed and DF set (mtu = 1400)` from a router, the path is narrower than 1500, and `tracepath` shows the narrow hop. If the 1472 ping gets no reply at all and no ICMP message arrives, the ICMP messages are blocked somewhere on the path, which is a black hole. The 1372 ping works in that case, because it fits under the narrow link. That pattern (small works, large silently fails) is the signature of a black hole.

##### The fix

Choose the fix that matches the narrow hop. If a tunnel or an overlay is narrower, clamp the TCP MSS so that TCP never sends packets that are too large for the path:

```bash
sudo iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu
```

If the switch or router path is wrong, set the same MTU at every hop. If a firewall drops the ICMP, allow ICMP type 3 code 4 through it. As a short-term fix on a host you control, enable probing with `sudo sysctl -w net.ipv4.tcp_mtu_probing=1`. Then run the 1472 ping again and check that it now gets replies.

#### Case 4: wrong netmask

##### Situation

A server was configured as `10.20.3.50/16`, but its real subnet is `10.20.3.0/24`. It reaches the default gateway and the internet. It cannot reach `10.20.9.10`, which sits in another /24 behind the same router. Its ARP requests for that host go unanswered.

##### What you check first

```bash
ip -br addr                        # the prefix the host actually uses
ip route show                      # is there a connected route wider than the real subnet?
ip route get 10.20.9.10            # does the kernel treat it as on-link?
ip neigh show dev eno1             # what state is 10.20.9.10 in?
```

##### What the output tells you

`ip -br addr` shows `10.20.3.50/16`, and that is the mistake. `ip route show` has a connected line `10.20.0.0/16 dev eno1 proto kernel scope link`, which is wider than the real network. `ip route get 10.20.9.10` answers with `dev eno1 src 10.20.3.50` and no `via`, so the kernel treats 10.20.9.10 as on-link. It ARPs for that host directly, and the real host sits behind the router, so nobody answers. `ip neigh` shows `10.20.9.10` as `INCOMPLETE` or `FAILED`. The gateway still works, because its address is in the real /24.

##### The fix

Correct the prefix so that it matches the real subnet, then check the route the kernel now builds:

```bash
sudo ip addr del 10.20.3.50/16 dev eno1
sudo ip addr add 10.20.3.50/24 dev eno1
ip route get 10.20.9.10            # must now show "via 10.20.3.1" (the gateway)
```

Then make the prefix permanent in Netplan or NetworkManager, using the address and prefix from the real network plan. Check the planned mask in IPAM before you set it, so the host and the network agree.
