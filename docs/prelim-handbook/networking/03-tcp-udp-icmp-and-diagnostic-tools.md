---
id: "ph-net-03"
title: "TCP, UDP, ICMP, MTU and the diagnostic tools"
sidebar_label: "3. TCP, UDP, ICMP, tools"
sidebar_position: 3
description: "TCP handshake, windows and congestion control, UDP, ICMP, ping, traceroute and mtr, and MTU problems."
---
# TCP, UDP, ICMP, MTU and the diagnostic tools

> **Purpose:** Understand the packet path, the main network layers and how to isolate common connectivity and performance failures. Deep protocol and kernel tuning details remain in the full chapters.

## Interview quick pass

**Interview quick pass.** TCP provides a reliable, ordered byte stream using handshakes, sequence numbers, acknowledgements, retransmissions, flow control and congestion control. UDP is connectionless and leaves reliability to the application. ICMP carries network errors and diagnostics. When traffic fails, check socket state with `ss`, reachability with `ping`/`mtr`, path MTU with `tracepath` or `ping -M do`, and packet behaviour with `tcpdump`. Distinguish packet loss, retransmissions, zero windows, congestion and MTU black holes before tuning.

## 2.6 TCP in depth: handshake, windows, congestion control, tuning and troubleshooting

### 1. What a transport protocol must solve

![TCP: what it solves, header and handshake](/img/linux-prelims/63a-tcp-header-handshake.jpg)
*Figure: What TCP solves, its header and options, and the handshake, data and teardown.*
Packets cross the network with no promises. They can be dropped, duplicated, reordered, corrupted or delayed, a bit like parcels sent through a postal system that sometimes loses them and sometimes delivers two copies. Applications want something much simpler: a pipe between two processes. The transport layer closes that gap, to varying degrees. The table shows which problems it covers and how TCP and UDP each handle them.

### 3. The TCP header and options

Every TCP segment carries this header, much like every parcel carries a label. The options at the end decide how the connection behaves, so read those fields closely when you debug a connection.
The **sequence number** is the byte offset of the first payload byte in this direction's stream. SYN and FIN each use up one sequence number. The **acknowledgement number** is the next byte the receiver expects. It works as a cumulative ACK, which means "I have everything before this byte." If you have received everything up to byte 15 and say "I expect 16 next", the sender knows everything up to byte 15 arrived.

### 4. The handshake, data transfer and teardown

Every TCP connection starts with a three-packet exchange. If that exchange fails, the client sees a specific error. The error tells you where to look, so learn the exchange before you learn the errors.
Why three packets? Each side has to prove it can both send and receive. Each side also has to agree on its starting sequence number. Think of two people on a bad phone line. One says "can you hear me?", the other says "yes, can you hear me?", and the first says "yes". Only then do both know the line works in both directions. Two messages cannot do both things in both directions, so TCP needs three. The initial sequence numbers, or ISNs, are unpredictable. RFC 6528 describes a hash of the 4-tuple plus a secret. That stops off-path attackers from injecting data or forging connections. It also stops stale segments from an older connection on the same 4-tuple from being taken as new data.
```
$ netstat -nt
Active Internet connections (w/o servers)
Proto Recv-Q Send-Q Local Address Foreign Address State
tcp 0 0 10.23.2.4:47626 10.194.79.125:5222 ESTABLISHED
tcp 0 0 10.23.2.4:41475 172.19.52.144:6667 ESTABLISHED
tcp 0 0 10.23.2.4:57132 192.168.231.135:22 ESTABLISHED
```

### 8. Linux tuning reference and what each knob is for

Once you know what TCP is doing, you can adjust it, but adjust with care, because a wrong setting can be worse than the default. Most of the knobs below are sysctl settings in the kernel. Use the table as a map of what each setting affects, not as a list to copy.
Every setting in this table has a reason behind it. Change one setting at a time, and measure its effect with a benchmark, as chapter 1.25 describes. Then persist the change in `/etc/sysctl.d/`, and write down why you made it.

### 9. Reading TCP in practice

#### `ss`
Start with `ss`. It is the tool you will reach for most often, because it asks the kernel directly instead of guessing from the outside. It lists each socket, and with `-ti` it also shows the internals of each connection.

## 2.7 UDP, ICMP and the diagnostic toolkit: ping, traceroute, mtr and path MTU

### 1. UDP: the minimal transport

![UDP, ICMP and ping](/img/linux-prelims/63d-udp-icmp-ping.jpg)
*Figure: UDP as the minimal transport, ICMP as the error channel, and ping.*
Imagine sending a short metrics datagram, the kind StatsD uses, to a collector on another host. You want the packet to leave now, and you do not want a handshake in front of it. A handshake would take longer than the message is worth. UDP, defined in RFC 768, was built for that kind of message. It adds only two things to IP: ports and an optional checksum. A **datagram** is simply one self-contained message that travels alone, like a postcard.
```text
 0      7 8     15 16    23 24    31
+--------+--------+--------+--------+
| Source port     | Destination port|
+--------+--------+--------+--------+
| Length          | Checksum        |
+--------+--------+--------+--------+
| data ...
```

### 2. ICMP: the network layer's error and diagnostic channel

Suppose a firewall team wants to block "all ICMP" to tighten things up. It sounds sensible, because ping is the thing people associate with ICMP. Before you agree, you need to know what ICMP is for. ICMP (RFC 792; ICMPv6 RFC 4443) rides directly on IP as protocol 1, and ICMPv6 uses next-header 58. It reports errors about *other* packets, and it carries diagnostic queries. Each message has a type and a code. For errors, it quotes the start of the offending packet, so the sender can match the error to a flow. Think of it as the network's way of returning a letter marked "undeliverable, and here is why".
The two tables below list the types you will meet most often. The IPv4 table comes first.

### 3. ping

Your first instinct, when a node stops answering, is to run `ping`. It sends ICMP echo requests (type 8) and reports the echo replies (type 0). It is the network equivalent of calling out "are you there?" From that exchange you learn three things: whether the target is reachable, how long a round trip takes, and whether any packets are lost.
The reply line `64 bytes from 10.0.0.5: icmp_seq=1 ttl=62 time=0.31 ms` tells you more than it seems to. The TTL shows roughly how many hops away the target is. Linux starts packets at 64, Windows starts at 128, and network gear starts at 255. A TTL of 62 on a Linux host means 64 minus 62, which is 2 routers. Variation in round-trip time, shown as `mdev`, hints at queueing, which is packets waiting in line inside a device.

### 5. MTU, MSS, fragmentation and Path MTU Discovery

A file copy starts, and then it stalls. The small requests all work, and the big transfer goes nowhere. The cause is often a size limit somewhere on the path, like a narrow doorway that a small box fits through and a big one does not. **MTU** is the largest IP packet a link carries. Ethernet's default is 1500. Jumbo frames go to 9000, and switches often run at 9216 to leave room for headers. **MSS** is the largest TCP payload per segment, and TCP negotiates it from the MTU.
Here is the arithmetic, so you can check it yourself. Start with an MTU of 1500. Subtract the 20-byte IP header and the 20-byte TCP header. The result is an MSS of 1460. On IPv6 the MSS is 1440. If timestamps are on, it is 12 bytes less.

### 7. A layered reachability checklist

Picture a node that cannot reach a service on another subnet. The temptation is to jump straight to the application logs. Work through the layers in order instead. Each step isolates one layer, and skipping ahead wastes your time. The list is the whole chapter in the order you would use it on a bad day.
1. Check A's own interface and address with `ip -br addr`. Confirm the link is up.

## What to be able to explain
- Trace a request from process and DNS lookup through routing, transport and application protocol.
- Separate name-resolution, routing, firewall, transport and application-layer failures.
- Explain the first diagnostic command you would use and what evidence it provides.
- Describe how MTU, latency, packet loss and load balancing affect production workloads.
