---
id: ph-02-networking
title: "2. Networking from a packet to a data center"
sidebar_label: "2. Networking"
sidebar_position: 2
description: "Networking basics to advanced in one flow: layers, Ethernet, IP, routing, TCP, DNS, NAT, data-center design, Linux networking and debugging."
---

# 2. Networking from a packet to a data center

## 2.1 Layers and encapsulation

Networking is a stack. Each layer wraps the data from the layer above with its own header. This wrapping is **encapsulation**.

| Layer | Job | Example | Address |
|---|---|---|---|
| Application | The conversation | HTTP, DNS, SSH | URL, name |
| Transport | Which program, reliable or not | TCP, UDP | Port |
| Network | Which machine, across networks | IP | IP address |
| Link | Next hop on one network | Ethernet | MAC address |
| Physical | Signals on the wire | Cable, fibre | None |

A web request is HTTP inside TCP inside IP inside Ethernet. Troubleshoot from the bottom up: link, then IP, then TCP, then application.

## 2.2 Ethernet and ARP

Devices on one local network (one **broadcast domain**) talk by **MAC address**. A switch learns which MAC is on which port and forwards frames only there. **ARP** turns an IP address into a MAC address on the local network: "who has 10.0.0.5?"

- A **VLAN** splits one switch into separate broadcast domains using a tag.
- **Spanning tree** stops loops in switched networks by blocking redundant links.
- **Link aggregation** (LACP, bonding) combines several links into one logical link.

Commands: `ip link`, `ip neigh`, `ethtool eth0`.

## 2.3 IP addressing and subnets

An IPv4 address has 32 bits written as four numbers, for example `10.0.1.37`. A **subnet mask** or prefix length such as `/24` says how many leading bits name the network. `10.0.1.0/24` is the network, and `10.0.1.1` to `10.0.1.254` are host addresses.

| Prefix | Hosts (usable) |
|---|---|
| /24 | 254 |
| /25 | 126 |
| /26 | 62 |
| /27 | 30 |
| /30 | 2 |

Rule: usable hosts are 2 to the power of (32 minus prefix), minus 2. Private ranges you must know: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`. `127.0.0.1` is the machine itself.

**Same subnet or not** decides everything. If the destination is in my subnet I send it directly (ARP then Ethernet). If not, I send it to my **default gateway**, a router.

## 2.4 Routing

A router holds a **routing table**. For each packet it picks the **longest matching prefix**, then forwards to that next hop. `0.0.0.0/0` is the default route and matches everything else.

```bash
ip addr                 # addresses
ip route                # routing table
ip route get 8.8.8.8    # which route a destination uses
traceroute 8.8.8.8      # hops along the path
```

Routers learn routes either from configuration (static) or from routing protocols. **BGP** is the protocol between large networks and, in modern data centers, between switches. OSPF is common inside one network.

## 2.5 TCP and UDP

**UDP** sends independent datagrams: no connection, no retransmit, low overhead. Used for DNS, streaming and some fast data paths.

**TCP** gives a reliable ordered byte stream.

- **Handshake**: SYN, then SYN-ACK, then ACK. Both sides now have a connection.
- **Reliability**: every byte is numbered. The receiver acknowledges. Missing data is **retransmitted**.
- **Flow control**: the receiver's window says how much it can accept.
- **Congestion control**: the sender slows down when it detects loss or delay, then speeds up again.
- **Teardown**: FIN and ACK from each side. The side that closes first keeps the socket in **TIME_WAIT** for a short period.

Connection states you will see in `ss`: LISTEN (waiting), ESTABLISHED (working), SYN_SENT (client waiting for a reply), TIME_WAIT (recently closed), CLOSE_WAIT (peer closed, my program has not).

Three failures that look alike but differ:

| What you see | Meaning |
|---|---|
| Connection refused, instantly | Host reached, nothing listening on that port (or a reset) |
| Timed out, after a long wait | Packets dropped: firewall, route, or host down |
| Connection reset mid-conversation | The other side or a middlebox ended it abruptly |

Many CLOSE_WAIT sockets mean your application is not closing connections. A growing SYN_RECV or a full accept queue means the server cannot accept fast enough.

**MTU** is the largest packet a link carries, usually 1500 bytes. If a path has a smaller MTU and the "do not fragment" flag is set, large packets vanish while small ones work. Test with `ping -M do -s 1472 host`.

## 2.6 DNS

DNS turns names into addresses. A client asks a **resolver**, which asks the root, then the top-level domain, then the domain's **authoritative** server, and caches the answer for its **TTL**.

| Record | Meaning |
|---|---|
| A / AAAA | Name to IPv4 / IPv6 address |
| CNAME | Name is an alias for another name |
| MX | Mail server |
| TXT | Text, used for verification |
| NS | Which servers are authoritative |

Commands: `dig example.com`, `dig +short example.com`, `dig @8.8.8.8 example.com`, `cat /etc/resolv.conf`. "It works by IP but not by name" is a DNS problem.

## 2.7 NAT, firewalls and load balancing

- **NAT** rewrites addresses so many private machines share one public address. The router remembers each flow in a **connection tracking** table.
- A **firewall** allows or blocks traffic by rules. On Linux the kernel does this with **netfilter** (`iptables` or `nftables`).
- A **layer 4 load balancer** spreads TCP/UDP connections by address and port. A **layer 7 load balancer** understands HTTP and can route by path or header and terminate TLS.
- **TLS** encrypts a connection and proves the server's identity with a certificate. Expired certificates and wrong names are common outages.

## 2.8 Data-center networks

Modern data centers use a **leaf-spine** design. Servers connect to **leaf** switches. Every leaf connects to every **spine** switch. Any two servers are the same number of hops apart, and adding a spine adds capacity.

- **ECMP** (equal-cost multipath) spreads traffic across all equal paths. It hashes each flow onto one path, so one big flow cannot use all paths.
- **Oversubscription** is the ratio of server bandwidth to uplink bandwidth. 1:1 means no bottleneck.
- Switches in a leaf-spine fabric often run **eBGP**, one routing protocol, so every link is routed.
- **VXLAN** wraps Layer 2 frames in UDP so one Layer 2 network can span a routed fabric. **EVPN** is the control plane that distributes where MACs live.

For AI clusters the network must also move huge amounts of data between GPUs with very low delay. **RDMA** lets one machine's network card write directly into another's memory without involving the CPUs. **RoCE** carries RDMA over Ethernet, and **InfiniBand** is a separate fabric built for it. These networks need to avoid packet loss, so they use mechanisms such as ECN and PFC to slow senders before buffers overflow.

## 2.9 Linux networking tools

```bash
ip -br addr             # addresses, short form
ip route                # routes
ss -tlnp                # listening TCP sockets and their programs
ss -tan state established | wc -l
curl -v https://host    # full HTTP and TLS detail
dig host                # DNS
ping -c3 host           # reachability and latency
mtr host                # path and loss, live
tcpdump -ni eth0 port 443   # capture packets
nc -vz host 443         # can I reach this port
ip -s link              # interface error counters
```

**The path of a packet leaving a Linux host:** application writes to a socket, TCP segments it, IP routes it, netfilter applies rules, the queueing discipline schedules it, the NIC driver sends it. Incoming traffic goes the other way. Drops can happen at any of these steps, which is why `ip -s link`, `nstat` and `iptables -L -v` all matter.

## 2.10 A debugging method

When "A cannot reach B", walk the stack:

1. **Name**: does `dig B` return the right address?
2. **Route**: does `ip route get ADDRESS` choose a sensible interface and next hop?
3. **Link**: is the next hop in `ip neigh` with a MAC?
4. **Reachability**: does `ping` work? (It may be blocked even if the service is fine.)
5. **Port**: does `nc -vz B PORT` connect? Refused means nothing listens. Timeout means filtered or dropped.
6. **Application**: does `curl -v` show a TLS or HTTP error?
7. **Capture**: if still unclear, `tcpdump` on both ends. Seeing the SYN leave but not arrive shows where it is lost.

## 2.11 Closing questions: answer aloud

1. What happens, layer by layer, when you type a URL and press Enter?
2. How does a host decide whether to use the gateway?
3. Explain the TCP handshake and what TIME_WAIT is for.
4. How do "connection refused", "timed out" and "reset" differ, and what does each suggest?
5. Subnet question: how many hosts are in a /26, and what is the broadcast of 10.0.1.64/26?
6. What does a resolver do, and what is a TTL?
7. Why do leaf-spine networks use ECMP, and what is its limit?
8. What is NAT, and what table makes it work?
9. Small packets work but large ones hang. What do you suspect?
10. A service is unreachable. Give your seven-step walk down the stack.
