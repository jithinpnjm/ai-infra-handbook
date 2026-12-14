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

### 5. VLANs and 802.1Q trunks

![VLANs](/img/tr/net-02/03-vlan.jpg)

*Figure 2.3.3. Access ports, trunks, the 802.1Q tag and the native VLAN trap.*

#### Basics before you start

In simple words, a VLAN is a label on a frame that says "this belongs to network number N". One physical switch can then carry several separate networks, and frames from one VLAN never reach the ports of another VLAN unless a router joins them.

Think of one office building with one set of cables. A VLAN is like a colour of name badge. Only people wearing the same colour can talk in the same room, even though they share the building.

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

### Checkpoint questions (20)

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
<summary>12. How does a host decide whether to ARP for the destination IP itself or for its default gateway, and what happens if its subnet mask is too wide or too narrow?</summary>

It ANDs its own IP and the destination with the mask. A match means ARP for the destination directly, otherwise ARP for the default gateway. A mask too wide (`/16` instead of `/24`) makes off-subnet hosts look on-link, nobody replies, and you get `No route to host` (unless the router runs Proxy ARP).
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

#### Same subnet or not?

Two addresses share a subnet when `(A AND mask) == (B AND mask)`. Example: `10.20.37.130` against `10.20.36.0/22`. The third-octet mask is 252, block size 4, so the network covers third-octet values 36 to 39 (10.20.36.0 to 10.20.39.255). 37 is inside, but `10.20.40.1` (third octet 40) is outside.

Every host runs this check for every packet to decide between sending directly (ARP) or to the gateway (see the Ethernet part and the routing part of this chapter). If two hosts are on different subnets with no router between them, they cannot talk.

### 4. NAT, briefly

IPv4 space ran out, so private networks share public addresses: many hosts share one public address, and the NAT/PAT device rewrites addresses and ports using a stateful translation table. Consequences for planning: private ranges can be reused by separate organisations (avoid collisions only where you connect them); applications that embed IPs in payloads, peer-to-peer and inbound connectivity need extra mechanisms; NAT hides addressing but is not a security control; and cluster-internal traffic (pod-to-pod, GPU-to-GPU fabric) should normally not be NATed.

### 5. IPv6

#### Why and what

IPv6 was designed in the 1990s because IPv4 ran out of room. It has 128-bit addresses (3.4 × 10³⁸), a simpler header, no in-network fragmentation, Neighbor Discovery and multicast instead of ARP and broadcast (see the Ethernet part), built-in autoconfiguration (SLAAC) and restored end-to-end addressing, so NAT is unnecessary.

Most deployments run **dual-stack** (IPv4 and IPv6 side by side), with applications choosing (Happy Eyeballs). AI clusters mostly run IPv4 internally today, but IPv6 is becoming a requirement: large Kubernetes clusters can run out of IPv4 pod space, public-sector mandates exist, and some back-ends are IPv6-only.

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

#### Structure and the /64 convention

A global unicast address has a routing prefix, a subnet ID and a 64-bit interface ID:

```text
|<------------- 48 bits site prefix ------------>|<- 16 bits subnet ID ->|<--------- 64 bits interface ID --------->|
 2001:0db8:0a0b                                    12f0                   0000:0000:0000:8b6e
```

Almost every subnet is a /64, because SLAAC, Neighbor Discovery and many features assume a 64-bit interface ID, and saving addresses here is pointless. Exceptions: /127 for point-to-point router links (RFC 6164) and /128 for loopbacks.

Providers hand out prefixes in layers: a /32 to a provider network, a /48 to a site (65,536 /64s), sometimes a /56 to a home (256 /64s). Divide your allocation on nibble boundaries (/52, /56, /60, /64) so prefixes stay readable and aggregate. Example plan on `2001:db8:100::/48`: management `2001:db8:100:1::/64`, the 16 rail subnets in `2001:db8:100:10::/60` (`...:10::/64` through `...:1f::/64`), per-rack /64s in `2001:db8:100:100::/56`.

The interface ID can be set by hand (`::1`, `::10`), built by **EUI-64** from the MAC (flip the U/L bit and insert `ff:fe`; for `52:54:00:12:34:56`, 0x52 becomes 0x50, giving `5054:00ff:fe12:3456`), **stable privacy** hash-based per network (RFC 7217, the common Linux default), **temporary privacy** addresses rotating for outgoing connections (RFC 4941), or DHCPv6.

#### Configuration and inspection

```bash
ip -6 addr show ; ip -6 route show ; ip -6 neigh show
sudo ip -6 addr add 2001:db8:100:1::10/64 dev eth0
sudo ip -6 route add default via fe80::1 dev eth0         # next hop = router's link-local address (needs dev)
sysctl net.ipv6.conf.all.disable_ipv6 net.ipv6.conf.eth0.accept_ra
ping -6 -c3 2001:db8:100:1::1 ; ping -6 -c3 fe80::1%eth0
```

A default route with a link-local next hop needs `dev`, because a link-local address means nothing without its interface. Shortcuts: pinging `ff02::1%eth0` reaches every node on the link, and `getent ahostsv6 name` checks how a name resolves over IPv6. On a dual-stack host, check the /64 and the link-local address before blaming the application.

### 6. The IP headers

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

### Checkpoint questions (20)

<details>
<summary>2. Why do standard IPv4 subnets provide `2^h - 2` usable host addresses, and what are the exceptions (`/31`, `/32`, and cloud subnets)?</summary>

The **all-zeros** host address is the **network address** and the **all-ones** host address is the **directed broadcast**. Exceptions: **`/31`** point-to-point links (RFC 3021) with `2` usable addresses, and **`/32`** single-host or loopback routes. Cloud VPC subnets reserve more (GCP reserves 4 per subnet: network, default gateway, second-to-last and broadcast).
</details>

<details>
<summary>4. How do you test whether two IPv4 addresses (`10.20.37.130` and `10.20.40.5`) belong to the same `/22` subnet, and what is a wildcard mask?</summary>

AND each with `255.255.252.0` (third-octet block size `4`). `37` falls in `36..39` (`10.20.36.0/22`), `40` in `40..43` (`10.20.40.0/22`), so they are in different subnets. A **wildcard mask** is the bitwise inverse of the subnet mask (`/22` is `0.0.3.255`), used in OSPF `network` statements and ACLs.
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

### Checkpoint questions (20)

<details>
<summary>1. In what exact order does the Linux kernel select a route from a routing table?</summary>

Inside one table the kernel applies Longest-Prefix Match (`LPM`) first: a `/32` beats a `/24`, a `/24` beats a `/16`, and a `/16` beats the `/0` default, whatever the metric. Only when two routes have the same prefix length does it use the lowest metric.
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
