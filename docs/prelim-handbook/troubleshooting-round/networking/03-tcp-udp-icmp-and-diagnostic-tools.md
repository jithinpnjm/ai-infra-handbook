---
id: "tr-net-03"
title: "TCP, UDP, ICMP, MTU and the diagnostic tools"
sidebar_label: "3. TCP, UDP, ICMP, tools"
sidebar_position: 3
description: "TCP handshake, states, retransmission, windows and congestion control, UDP, ICMP, ping, traceroute and mtr, MTU problems, and how to tell a firewall drop from a closed port."
---

# TCP, UDP, ICMP, MTU and the diagnostic tools

A service works for most users, but a few requests hang for exactly three seconds. A large file copy stalls while small requests work fine. A port looks open from one laptop and closed from another. These symptoms come from the transport layer, the layer that sits between the network and your application. This chapter explains how TCP and UDP move bytes, what ICMP reports, and which tools show you what is really happening on the wire.

The first part is TCP, because most production traffic uses it. The second part covers UDP, ICMP, the path tools (ping, traceroute and mtr), MTU and the layered checklist you run when something cannot connect.

## 2.6 TCP in depth: handshake, windows, congestion control, tuning and troubleshooting

### Basics before you start

In simple words, TCP is the part of the network stack that turns unreliable packets into a reliable stream of bytes. Some words come up again and again in this part.

- **Port.** A number from 0 to 65535 that tells the machine which program should receive the data. If the IP address is the building, the port is the apartment number. A web server usually listens on port 443.
- **Socket.** One end of a connection, held by a program. The program writes into its socket, and the kernel sends the bytes. A socket has an IP address and a port.
- **Connection.** A TCP connection is the pair of sockets, identified by four values: the two IP addresses and the two ports. Those four values are called the **4-tuple**.
- **Segment.** The piece of data that TCP puts into one IP packet. Each segment carries a sequence number, so the receiver can put the bytes back in order.
- **Handshake.** The three messages that open a connection (SYN, SYN-ACK and ACK). After the handshake, each side knows the other can send and receive.
- **Window.** How many bytes a side can take before it must wait. The receive window protects the receiver's memory.
- **RTT (round-trip time).** The time from sending a packet to hearing back about it. A ping measures RTT.

A tiny example makes this concrete. Your laptop at 10.0.0.2 opens an SSH session to 10.0.0.5, port 22. The laptop's kernel picks a free source port, say 51234. The connection is now the 4-tuple 10.0.0.2:51234 to 10.0.0.5:22. Every packet in that session carries those four values, so the kernel knows which socket gets the data.

### 1. What a transport protocol must solve

Packets cross the network with no promises. They can be dropped, duplicated, reordered, corrupted or delayed. Applications want a simple pipe between two processes, and the transport layer closes that gap to varying degrees.

| Problem | Mechanism | TCP | UDP |
|---|---|---|---|
| **Marshaling** (turn structures into bytes) | Fixed-length fields, type-length-value (TLV), shared schemas | Fixed header fields + TLV options; payload is an opaque byte stream | Opaque datagram |
| **Error detection** | Checksums, CRCs, parity | 16-bit one's-complement checksum | 16-bit checksum (optional in IPv4, mandatory IPv6) |
| **Error correction** | Retransmission (ARQ) or forward error correction (FEC) | ARQ: ACKs, timeouts, fast retransmit, SACK | None (application's job) |
| **Multiplexing** | Port numbers | Ports | Ports |
| **Addressing** | Host (IP) + port; unicast, multicast, anycast | Unicast (connection oriented) | Unicast, multicast, broadcast |
| **Flow control** | Receiver says how much it can take | Receive window | None |
| **Congestion control** | Sender infers network capacity | Congestion window, many algorithms | None (application's job, e.g. QUIC, RTP) |
| **Ordering/reliability** | Sequence numbers | Reliable, in-order byte stream | Neither |

UDP leaves error correction, flow control, congestion control and ordering to the application. QUIC and RTP do that work in their own code.

#### Marshaling

Marshaling turns a data structure into bytes that can travel and be rebuilt on the other side. There are three families.

- Fixed-length fields are cheap to parse but inflexible. The base IP and TCP headers use them.
- Type-length-value (TLV) is self-describing and extensible. Each item says its type and its length, and the reader loops over the items. TCP options, BGP attributes, LLDP and tunnel headers use TLV.
- Shared dictionaries let both sides agree on a schema in advance. Protocol Buffers with gRPC, ASN.1 and YANG are examples.

A packet capture is marshaled data, and the dissector is the part of the tool that knows the grammar.

#### Detection versus correction

Detection is cheap. Parity, checksums and CRCs can tell you that something changed. Correction is more expensive. It is either ARQ, where the receiver asks for a resend (this adds latency and needs buffers and timers), or FEC, where the sender adds redundancy up front (this costs constant overhead, but there is no round trip).

Links use strong CRCs such as Ethernet's 32-bit FCS. TCP and UDP use a weak checksum as an end-to-end safety net against bugs in routers, NICs and offload engines.

Checksums can be offloaded to NICs. So `tcpdump` on the sending host sometimes shows `bad cksum`, because the capture happens before the NIC fills in the checksum. That is not corruption.

#### Ports and the 4-tuple

Ports are 16-bit numbers that let many applications share one host address. A TCP connection is identified by its **4-tuple**: source IP, source port, destination IP and destination port.

Well-known ports run from 0 to 1023. Examples are SSH 22, DNS 53, HTTP 80, HTTPS 443 and the Kubernetes API 6443. Registered ports run from 1024 to 49151. Ephemeral ports are chosen by clients, and on Linux the default range is 32768 to 60999 (set by `net.ipv4.ip_local_port_range`).

A server can hold a huge number of connections on one port, because each connection has its own 4-tuple. Exhaustion happens on the client side. If one client talks to one destination address and port, only the source port varies, which leaves about 28,000 usable ports. `TIME_WAIT` drains them too (covered in the handshake and teardown section below).

#### Delivery models

- **Unicast** is one-to-one.
- **Multicast** is one-to-group, using IGMP or MLD to join the group.
- **Broadcast** works in IPv4 only, and only on the local network.
- **Anycast** announces the same address from several places, and routing delivers each packet to the nearest one. DNS roots, CDNs and virtual IPs use it.

Anycast TCP has one catch. If a route changes in the middle of a connection, packets can reach a different instance. So anycast services need little per-connection state, or they use consistent hashing so that the same client keeps reaching the same instance.

#### Flow control and congestion control

Flow control protects the receiver. Congestion control protects the network. TCP implements both, and the sender never has more data in flight than the smaller of the two windows allows. When a flow is slow, first ask whether the receiver or the network is the limit, because the fix is different for each.

### 2. The TCP header and options

The **sequence number** is the byte offset of the first payload byte in this direction's stream. SYN and FIN each use one sequence number. The **acknowledgement number** is the next byte the receiver expects. It is a cumulative ACK, which means "I have everything before this byte."

#### Flags

- `SYN` opens a connection.
- `ACK` means the acknowledgement field is valid. It is set on every segment except the very first SYN.
- `FIN` says the sender has finished sending.
- `RST` aborts the connection at once.
- `PSH` asks for the data to be passed to the application now.
- `URG` is obsolete.
- `ECE` and `CWR` carry the ECN signals (explained in the congestion section below).

The window field gives the receive window in bytes. **Options** are TLV fields that both sides agree on during the handshake.

- **MSS** (maximum segment size) is the MTU minus 40 for IPv4, or minus 60 for IPv6. That gives 1460 on a 1500 MTU, and 8960 on a 9000 MTU.
- **Window scale** shifts the window by 0 to 14 bits, which allows windows up to about 1 GiB.
- **SACK-permitted** and SACK blocks support selective acknowledgements.
- **Timestamps** measure RTT and give PAWS protection against wrapped sequence numbers.
- **TCP Fast Open** lets data travel in the SYN for repeat connections.

Options can only be negotiated on the SYN. A middlebox that strips them cripples every connection through it. This is a classic cause of "slow only through the firewall" tickets. When you capture a SYN, read the options first.

#### Byte stream, not messages

TCP is a byte stream with no message boundaries. One `send(100)` can arrive as two `recv` calls of 50 bytes each, and two sends can merge into one read. So the application must frame its own messages, usually with a length prefix or a delimiter.

### 3. The handshake, data transfer and teardown

![Handshake](/img/tr/net-03/01-handshake.jpg)

*Figure 2.6.1. The three-way handshake, the four-step teardown and the states on each side.*

#### Why three messages

Three packets let each side prove it can both send and receive, and agree on its starting sequence number. They are `SYN x`, then `SYN y, ACK x+1`, then `ACK y+1`.

Here is the same exchange step by step.

1. The client sends SYN with its starting sequence number `x`.
2. The server answers with SYN-ACK. It carries its own starting number `y`, and it acknowledges `x+1`.
3. The client sends ACK for `y+1`. Both sides now move to `ESTABLISHED`, and data can flow.

#### Initial sequence numbers

Initial sequence numbers (ISNs) are unpredictable. RFC 6528 suggests a hash of the 4-tuple plus a secret. This stops off-path attackers from forging connections or injecting data. It also stops stale segments from an older connection on the same 4-tuple from being accepted.

#### The two queues on a listening socket

On Linux, `listen(fd, backlog)` creates two queues.

- The **SYN queue** holds half-open connections, the ones that got a SYN but have not finished the handshake. Its size is set by `tcp_max_syn_backlog`.
- The **accept queue** holds completed handshakes that are waiting for the application to call `accept()`. Its size is `min(backlog, net.core.somaxconn)`.

When the accept queue is full, the server drops the final ACK or ignores the SYN. The client believes it is connected, and it retransmits. You see latency spikes of 1, 3 and 7 seconds, while `ListenOverflows` and `ListenDrops` climb in `nstat`.

#### SYN cookies

A SYN flood or a burst of new clients can fill the SYN queue. **SYN cookies** (`net.ipv4.tcp_syncookies=1`) solve this. The server encodes the connection state inside the sequence number of its SYN-ACK. It then needs no queue entry for the half-open connection. The cost is that some TCP options are lost for those connections.

#### Tuning the accept side

To tune the accept side, raise `somaxconn` to 4096 or more. Set the application's own backlog too, for example nginx with `listen ... backlog=`. Go's `net.Listen` uses `somaxconn`. Most important, fix any slow `accept()` loop, because that is what fills the queue in the first place.

#### What the client sees

| What the client sees | Meaning |
|---|---|
| `Connection refused` (ECONNREFUSED) | A RST came back: host reachable, nobody listening on that port (or a firewall using `reject --tcp-reset`) |
| `Connection timed out` (ETIMEDOUT) | No reply to SYNs (retried with backoff, `tcp_syn_retries`=6, about 127 s): dropped by a firewall/security group, wrong route, host down |
| `No route to host` / `Network is unreachable` | ICMP unreachable from a router, or no local route (the routing lesson earlier in this volume) |
| `Connection reset by peer` | RST on an established connection: peer crashed, app closed with unread data, firewall/NAT state expired, load balancer idle timeout |

A refusal means the host answered, so look at the listener. A timeout means the SYNs got no reply, so look at the route and the firewall.

#### Closing one direction at a time

Closing happens one direction at a time. `shutdown(SHUT_WR)` sends a FIN, but the side can still read. A normal close works like this.

1. The active closer sends FIN.
2. The peer sends ACK. The active closer now waits for the peer's own FIN.
3. The peer finishes its work and sends its FIN.
4. The active closer sends the final ACK.

The active closer then waits in `TIME_WAIT` for 2 × MSL. On Linux, MSL is set so that this is 60 seconds, and the value is hard-coded. The wait absorbs delayed duplicates, and it lets the closer resend its last ACK if the peer's FIN arrives again. `TIME_WAIT` is normal. It is a problem only for a client that makes many short connections to one destination (port exhaustion), or for clients behind NAT.

#### CLOSE_WAIT on a server

`CLOSE_WAIT` piling up on a server is a bug in your application. The peer has closed, and your side has ACKed the FIN, but your code never called `close()`. A `RST` ends a connection at once and discards any unsent data, so a reset is not a clean close.

#### TCP states in the field

![TCP states](/img/tr/net-03/02-states.jpg)

*Figure 2.6.2. What a pile of each TCP state means in ss output.*

Count sockets with `ss -tan state <state>`. The state names in `ss` are lowercase, such as `syn-sent` and `close-wait`. The table lists the states you will meet.

| State (kernel name) | Who is in it | Meaning | A pile of them means |
|---|---|---|---|
| `LISTEN` | Server | Waiting for SYNs on a port | Not a problem by itself. Check `Recv-Q` for accept-queue backlog |
| `SYN-SENT` | Client | SYN sent, waiting for SYN-ACK | You cannot reach the remote service. Check route and firewall |
| `SYN-RECV` (SYN_RCVD) | Server | SYN-ACK sent, waiting for the final ACK | A SYN flood, slow clients or half-open connections |
| `ESTABLISHED` | Both | Data can flow | Normal in quantity. Check whether that many should exist |
| `FIN-WAIT-1` | Active closer | FIN sent, waiting for the ACK | Brief. Many means the peer is not ACKing |
| `FIN-WAIT-2` | Active closer | The ACK arrived, waiting for the peer's FIN | The remote side is not closing its end |
| `CLOSE-WAIT` | Passive closer | Peer's FIN received, waiting for the app to call `close()` | An application leak. Look at the code before any kernel setting |
| `CLOSING` | Both | Both sides sent FIN at the same moment | Brief. Rarely a problem |
| `LAST-ACK` | Passive closer | Its own FIN sent, waiting for the final ACK | The peer is not ACKing. Brief in normal use |
| `TIME-WAIT` | Active closer | Waiting 2 × MSL before the socket is freed | Normal churn. Port exhaustion on busy clients |

In practice, many in `SYN-SENT` means you cannot reach the remote service. Many in `SYN-RECV` means a SYN flood or a slow handshake. Many in `CLOSE-WAIT` means an application leak. Many in `FIN-WAIT-2` means the remote side is not closing its end. Many in `TIME-WAIT` is normal churn.

#### Ports, connections and netstat

```
$ netstat -nt
Active Internet connections (w/o servers)
Proto Recv-Q Send-Q Local Address Foreign Address State
tcp 0 0 10.23.2.4:47626 10.194.79.125:5222 ESTABLISHED
tcp 0 0 10.23.2.4:41475 172.19.52.144:6667 ESTABLISHED
tcp 0 0 10.23.2.4:57132 192.168.231.135:22 ESTABLISHED
```

`-n` skips name lookups and `-t` limits output to TCP. The port numbers show who started each connection. The client picks an unused ephemeral port and connects to a well-known server port. In the first line, local port `47626` looks dynamic and remote `5222` is a known service, so this machine is the client. If the local port is well known, a remote host probably started the connection.

`netstat -ntl` lists listeners. `0.0.0.0` means the service accepts on every interface. `127.0.0.53` means it accepts only locally (systemd-resolved does this). Use `lsof` to find the process that owns a port.

To the program, a TCP connection looks like a file with incoming and outgoing streams. TCP splits the outgoing stream into packets, reassembles the incoming packets in order, and detects and repairs loss. Most of this work happens in the kernel.

### 4. Reliability: ACKs, retransmission and the RTO

TCP counts bytes, not packets. Receivers send cumulative ACKs, and senders retransmit anything that is not acknowledged in time. Two events trigger a retransmission.

#### RTO (retransmission timeout)

The sender starts a timer for each segment. If no ACK arrives before the timer ends, the sender retransmits, and it doubles the RTO each time (exponential backoff). The sender keeps trying up to `tcp_retries2` (default 15, about 15 minutes) before it declares the connection dead.

`RTO = SRTT + 4 × RTTVAR`. Linux clamps the result to a minimum of 200 ms (`TCP_RTO_MIN`) and a maximum of 120 s.

An RTO is the expensive loss signal. It means the pipe has gone quiet. TCP collapses `cwnd` to one segment (or to the initial window) and restarts slow start. Rising `TCPTimeouts` in `nstat` means you are paying that cost.

#### Fast retransmit

Fast retransmit is much cheaper. When the receiver gets segments beyond a gap, it repeats the ACK for the last in-order byte. This is a duplicate ACK. After three duplicate ACKs, the sender retransmits at once and enters fast recovery. It halves the window and keeps the pipe full, instead of restarting slow start.

#### RACK-TLP on Linux

Linux uses RACK-TLP. RACK detects loss by time rather than by packet count. TLP (tail loss probe) resends the last segment after about 2 RTT. This avoids a full RTO when the tail of a burst is lost.

#### SACK and timestamps

SACK (RFC 2018) tells the sender exactly what arrived above the gap. The sender then retransmits only the missing pieces, instead of resending everything after the gap. Keep it on with `net.ipv4.tcp_sack=1`, which is the default.

Timestamps (`tcp_timestamps=1`) give an RTT sample on every ACK. They cost 12 bytes per segment.

#### Nagle versus delayed ACK

Receivers acknowledge every second full segment, or they wait up to 40 ms on Linux before they send an ACK. The `quickack` modes override this. Nagle holds small writes until earlier data is acknowledged.

Together they stall. Nagle waits for an ACK, and delayed ACK waits to send one. That adds about 40 ms to small request-response exchanges, especially when the application writes twice and then reads. This is a notorious latency bug in RPC protocols.

Fixes are to set `TCP_NODELAY` in latency-sensitive services (gRPC, Redis clients and NCCL's sockets are examples). You can also coalesce writes with `writev`, `MSG_MORE` or `TCP_CORK`, and use `TCP_QUICKACK` where it is needed.

#### Reordering looks like loss

Parallel paths, multi-queue NICs and ECMP flaps can deliver packets out of order. Out-of-order packets produce duplicate ACKs, and those cause spurious retransmits. Linux adapts its reordering threshold, but heavy reordering still lowers throughput. Check `nstat | grep -i reorder` and `TcpExtTCPSACKReorder` before you assume the path is losing packets.

### 5. Flow control: the sliding window

![Flow and congestion control](/img/tr/net-03/03-flow-congestion.jpg)

*Figure 2.6.3. Receive window, congestion window and how to inspect them.*

The receiver advertises `rwnd`, which is how many more bytes it can buffer. The sender may have at most the smaller of `rwnd` and `cwnd` in flight. In flight means sent but not yet acknowledged. The congestion window `cwnd` is explained in the congestion section below. As ACKs arrive, the window slides forward. This keeps many segments on the wire, instead of one at a time.

Worked example. The receiver advertises 20 bytes. The sender sends bytes 1 to 10. The receiver acknowledges 10 and advertises 30, so the sender may send up to byte 40, and it sends 11 to 15. The receiver acknowledges 15 and advertises 40, and so on. Acknowledging byte N acknowledges everything before it. If the receiver acknowledges only 30 after bytes 16 to 35 were sent, the sender knows that bytes from 30 onward are missing, and it resends them.

If the receiving application reads slowly, its buffer fills. The window shrinks to zero, and the sender sends periodic window probes until space opens. In `ss`, look at `rcv_space` and `Recv-Q`. In Wireshark, a zero window means the receiving application is the bottleneck, not the network.

#### Window scale

The window field is 16 bits, which is 65,535 bytes. That is too small for modern paths. So **window scale** multiplies the field by 2^shift. The shift is negotiated only in the SYN. A 100 Gb/s link with 1 ms RTT has a bandwidth-delay product of 12.5 MB, and it needs a shift of at least 8. Keep `tcp_window_scaling=1`, and watch for middleboxes that strip the option.

#### Bandwidth-delay product and buffers

A network path is a pipe. Bandwidth is the flow rate, and RTT is the travel time there and back. The maximum throughput of one connection is about `window / RTT`. To fill a path, the window must be at least the **BDP** (bandwidth × RTT).

| Path | Bandwidth | RTT | BDP |
|---|---|---|---|
| Same rack | 100 Gb/s | 20 µs | 250 KB |
| Same DC | 100 Gb/s | 100 µs | 1.25 MB |
| Metro | 10 Gb/s | 2 ms | 2.5 MB |
| Cross-continent | 10 Gb/s | 70 ms | 87.5 MB |
| Intercontinental | 10 Gb/s | 180 ms | 225 MB |

This explains most slow cross-region copies. A 4 MB window over a 70 ms RTT tops out at about 457 Mb/s on a 10 Gb/s link, however fast the NIC is. That is why `rclone`, `aws s3 cp` and `gsutil` open many parallel connections.

Socket buffers hold unacknowledged data on the send side, and unread data on the receive side. Linux autotunes both within limits.

```bash
sysctl net.ipv4.tcp_rmem net.ipv4.tcp_wmem       # min default max, bytes  (e.g. 4096 131072 6291456)
sysctl net.core.rmem_max net.core.wmem_max       # cap for explicit SO_RCVBUF/SO_SNDBUF
sysctl net.ipv4.tcp_mem                          # system-wide pages: low, pressure, high
sysctl net.ipv4.tcp_moderate_rcvbuf              # receive autotuning (1)
# For 10-100 Gb/s long paths raise the maxima, e.g.
#   net.ipv4.tcp_rmem = 4096 131072 134217728
#   net.ipv4.tcp_wmem = 4096 65536 134217728
#   net.core.rmem_max = net.core.wmem_max = 134217728
sysctl net.ipv4.tcp_notsent_lowat                # limit unsent data queued in the send buffer (reduces latency/bufferbloat; e.g. 131072)
```

Setting `SO_RCVBUF` in an application disables autotuning for that socket, which is almost always a mistake. Huge buffers on short-RTT paths only add memory pressure and queueing delay, which is called bufferbloat. A 128 MB buffer on thousands of connections can exhaust RAM, and `tcp_mem` guards against that. Size buffers from the BDP of the paths you use, and leave autotuning on.

### 6. Congestion control

Flow control protects the receiver, but the network can be the bottleneck too. Without a throttle, many senders overload shared links together. This is called congestion collapse, and it was observed in 1986. Van Jacobson's answer, from 1988, is that each sender keeps a congestion window, `cwnd`. The sender probes for spare capacity, and it backs off when it infers congestion. The usable window is the smaller of `cwnd`, which is private to the sender, and `rwnd`, which is in the header. A fresh connection feels slow because of slow start.

Key variables are `cwnd`, `ssthresh` (the slow-start threshold), `rwnd`, and the initial window IW10. Modern Linux starts with 10 segments, and `initcwnd` can change that per route.

#### Slow start

Slow start is not slow. The window doubles each RTT, because one MSS is added per ACK. It grows from IW up to `ssthresh`. Short flows, such as a small HTTP response or an RPC, finish inside slow start and never reach line rate. So the initial window and the RTT decide how long they take. That is why IW10 matters, and why tricks that skip handshakes (QUIC, TLS 1.3 0-RTT and connection reuse) help.

#### Congestion avoidance

Congestion avoidance takes over at `ssthresh`. The window grows by one segment per RTT, which is additive increase. On loss it is cut, which is multiplicative decrease. Together this is **AIMD**. It is proven to converge to a fair share among competing flows.

#### Tahoe and Reno

On any loss, Tahoe sets `ssthresh = cwnd/2` and `cwnd = IW`, which restarts slow start. Reno handles a loss that is signalled by duplicate ACKs by halving `cwnd` and staying in congestion avoidance (fast recovery). Only an RTO sends Reno back to slow start. NewReno and SACK-based recovery handle several losses in one window.

#### CUBIC

CUBIC has been the Linux default for years. Its window grows as a cubic function of the time since the last loss. It climbs quickly back toward the previous maximum `W_max`, flattens near it in case the limit is still there, and then probes beyond it. Growth depends on elapsed time, not on RTT. So CUBIC fills high-BDP paths much faster than Reno, which can need hundreds of RTTs. After a loss it cuts `cwnd` by β = 0.7.

#### BBR

BBR (from Google) is model-based rather than loss-based. It estimates the bottleneck bandwidth and the minimum RTT. It paces packets at the estimated rate, and it keeps the data in flight near the BDP. So it avoids filling buffers, which gives low latency. It also does not treat random loss as congestion, which makes it good on Wi-Fi, satellite and long WAN links.

BBR has caveats. BBRv1 can be unfair to loss-based flows, and on shallow-buffered paths it can cause many retransmits. BBRv2 and BBRv3 address some of this. Older kernels need the `fq` qdisc. BBR is common on edge and egress servers, and rare inside a data-centre fabric.

#### CUBIC versus BBR

| Question | CUBIC | BBR |
|---|---|---|
| What does it react to? | Packet loss | A model of bandwidth and RTT |
| Typical use | Default; data-centre and general servers | WAN egress, cross-region transfers, lossy links |
| Queue behaviour | Fills buffers until a drop happens | Keeps queues short |
| Random loss (Wi-Fi, satellite) | Throughput drops | Mostly unaffected |
| Known risk | Bufferbloat on deep buffers | Unfairness to CUBIC flows, retransmits on shallow buffers |

Keep CUBIC unless you have measured a reason to change. When you do test, compare the two algorithms on the same path.

#### ECN

ECN lets routers mark packets (with the CE bit) instead of dropping them when queues build up. The receiver echoes the mark with `ECE`, and the sender reduces `cwnd` without any loss. Enable it with `net.ipv4.tcp_ecn=1`. The value 2 means reply to peers that request ECN.

DCTCP scales back in proportion to the fraction of marked packets. That keeps queueing delay low in data centres, but it needs ECN marking in the switches. RoCE's DCQCN uses the same idea (the RoCE and RDMA lessons in this volume).

#### Incast

AI collectives send synchronized bursts from many senders to one receiver. Those bursts overflow shallow switch buffers. One drop can trigger a 200 ms RTO, and that can stall a whole all-reduce. Mitigations are DCTCP with ECN, a lower minimum RTO with `ip route ... rto_min`, larger switch buffers, or keeping the collective path off TCP entirely. The last option uses RDMA, PFC, ECN and adaptive routing.

```bash
sysctl net.ipv4.tcp_congestion_control net.ipv4.tcp_available_congestion_control
sudo modprobe tcp_bbr ; sudo sysctl -w net.ipv4.tcp_congestion_control=bbr net.core.default_qdisc=fq
ss -ti dst 10.0.0.5                # per-connection: cwnd, ssthresh, rtt, rttvar, retrans, delivery_rate, pacing_rate, bytes_acked
ip route change 10.0.0.0/24 dev eth0 initcwnd 20 rto_min 20ms     # per-route tuning (use with care)
```

In `ss -ti`, the `cwnd` and `retrans` fields tell you which regime the connection is in. A small `cwnd` with rising `retrans` means loss or congestion. A large `cwnd` with no retransmits means the limit is somewhere else.

### 7. Linux tuning reference and what each knob is for

Use this table as a map of what each setting affects. Do not copy it as a list.

| Concern | Settings | Notes |
|---|---|---|
| Accept queue / connection bursts | `net.core.somaxconn`, application backlog, `net.ipv4.tcp_max_syn_backlog`, `tcp_syncookies` | Check `nstat` `ListenOverflows` |
| Ephemeral port exhaustion (client or NAT) | `net.ipv4.ip_local_port_range`, `tcp_tw_reuse=1`, connection pooling/keep-alive | `tcp_tw_reuse` safely allows reuse of TIME_WAIT for *outgoing* connections with timestamps; `tcp_tw_recycle` is removed and dangerous (broke NAT) |
| Buffers | `tcp_rmem`, `tcp_wmem`, `rmem_max`, `wmem_max`, `tcp_mem` | See the flow control section above; leave autotuning on |
| Congestion control | `tcp_congestion_control`, `default_qdisc`, `tcp_ecn` | CUBIC default; BBR on WAN egress; DCTCP in controlled DC |
| Keepalives / dead peers | `tcp_keepalive_time` (7200 s), `_intvl` (75), `_probes` (9) | Dead-peer detection and keeping NAT/LB state alive; many LBs time out idle flows (e.g. 350 s on some clouds), so set app/`SO_KEEPALIVE` below that |
| Retries | `tcp_syn_retries`, `tcp_synack_retries`, `tcp_retries2`, `tcp_orphan_retries` | Lower for fast failover; defaults tuned for lossy WAN |
| FIN handling | `tcp_fin_timeout` (60) for orphaned FIN_WAIT_2 | Not the TIME_WAIT timer, and it does not clear CLOSE_WAIT |
| Slow start after idle | `tcp_slow_start_after_idle=0` | Default 1 resets cwnd after idle; disable for long-lived bursty connections (gRPC, DB pools) |
| MTU probing | `tcp_mtu_probing=1` or 2 | Helps with PMTUD black holes (the Path MTU section in the next part) |
| Low-latency | `TCP_NODELAY`, `tcp_notsent_lowat`, busy polling (`net.core.busy_poll`) | App level |
| Offloads | `ethtool -k`: TSO/GSO/GRO/LRO, checksum offload | Disable only to debug; captures show "super-segments" up to 64 KB because of GRO/TSO |
| Conntrack (NAT/firewall hosts) | `nf_conntrack_max`, `nf_conntrack_tcp_timeout_established` | Table-full drops look like random TCP failures (see conntrack basics below) |

Change one setting at a time. Measure with a benchmark (the iperf3 section below), persist the change in `/etc/sysctl.d/`, and write down why you made it.

### 8. Reading TCP in practice

#### ss

`ss` asks the kernel directly. With `-ti` it shows the internals of each connection.

```bash
ss -tan                         # all TCP sockets, numeric
ss -tlnp                        # listeners with owning process
ss -tn state established '( dport = :443 or sport = :443 )'
ss -ti                          # internals: rtt:12.5/3 mss:1448 cwnd:10 ssthresh:7 bytes_sent bytes_retrans retrans:0/12 delivery_rate pacing_rate send rcv_space
ss -tm                          # memory: skmem (rb, tb, f, w, o, bl, d)
ss -s                           # socket summary by state
ss -tano                        # adds the timer for each socket (on = retransmit timer running)
```

#### ss filters

`ss` takes a state name and a filter expression. Use `state` to pick a state, such as `state close-wait` or `state syn-recv`. Use `dst` and `src` to filter by address, and `dport` and `sport` to filter by port. Keep the filter expression in single quotes so that the shell does not read the parentheses. The examples above show the common forms.

#### How to read the -i fields

Each field in `ss -ti` answers a simple question.

- `rtt:srtt/rttvar` is the smoothed RTT and its variation, in milliseconds. A big variation means a jittery path.
- `mss` is the segment size the two sides agreed on.
- `cwnd` and `ssthresh` show the congestion state. The congestion section above explains them.
- `bytes_sent`, `bytes_acked` and `bytes_received` show how much data moved.
- `retrans:cur/total` shows the retransmits now, and the total for the connection.
- `lost` and `reordering` show packets the kernel believes were lost, and how far packets were reordered.
- `delivery_rate` is the measured rate of acknowledged data. `pacing_rate` is the rate the sender is allowed to use (BBR sets this).
- `send` is the estimated sending rate, from `cwnd` and `rtt`.
- `rcv_space` is the receive buffer space that the kernel has measured.
- `rwnd_limited`, `sndbuf_limited` and `cwnd_limited` show which limit held the connection back, and for what share of its life.

#### Patterns in ss output

A persistent non-zero `Send-Q` with growing `retrans` points to loss or a stalled receiver. A high `Recv-Q` on an established socket means the local application is not reading. A small `cwnd` with high `retrans` means congestion or loss. Newer output shows `rwnd_limited`, `sndbuf_limited` and `cwnd_limited`. Together with `rcv_space`, these tell you which limit constrains the flow.

#### tcpdump

```bash
sudo tcpdump -ni eth0 -c 20 'tcp port 443 and host 10.0.0.5'           # basic
sudo tcpdump -ni any 'tcp[tcpflags] & (tcp-syn|tcp-fin|tcp-rst) != 0'   # only connection events
sudo tcpdump -ni eth0 -w /tmp/c.pcap -s 128 'host 10.0.0.5'            # capture headers only to a file for Wireshark
sudo tcpdump -nr /tmp/c.pcap -tttt | head
```

The filter language has three parts. Primitives such as `host`, `net`, `port`, `src` and `dst` select packets by address or port. Protocol fields, written as `tcp[tcpflags]`, select by header bits. Operators `and`, `or` and `not` combine them.

Useful filters:

- `host 10.0.0.5 and port 443` selects one peer and one port.
- `tcp[tcpflags] == tcp-syn` selects only the pure SYN packets, which are the connection starts.
- `tcp[tcpflags] & (tcp-syn|tcp-ack) == (tcp-syn|tcp-ack)` selects SYN-ACK packets.
- `tcp[tcpflags] & tcp-rst != 0` selects resets.
- `tcp[tcpflags] & tcp-push != 0` selects segments that carry the PSH flag.

Options:

- `-n` skips DNS names. `-nn` also skips port names.
- `-i any` captures on every interface, which is useful when you do not know which one carries the traffic.
- `-c 20` stops after 20 packets.
- `-s 0` captures the full packet, and `-s 128` captures only the first 128 bytes, which is enough for headers.
- `-w` writes to a file, and `-r` reads it back.
- `-tttt` prints a full timestamp, and `-ttt` prints the gap since the previous packet.

One line reads like this: `IP 10.0.0.2.51234 > 10.0.0.5.443: Flags [S], seq 1000, win 64240, options [mss 1460,sackOK,TS val 1 ecr 0,nop,wscale 7], length 0`.

The flags are `S` for SYN, `.` for ACK, `P` for PSH, `F` for FIN and `R` for RST. A combined flag such as `S.` means SYN-ACK, and `P.` means data with ACK. A retransmitted segment shows the same sequence number twice. Watch for duplicate ACKs, RSTs and a window that shrinks to 0. A `[S]` with no `[S.]` reply means the SYN was blocked or dropped. Check that MSS and wscale appear in both SYNs, and add `-ttt` to see time gaps.

#### Reading a capture for the common patterns

![TCP capture patterns](/img/tr/net-03/04-capture.jpg)

*Figure 2.6.4. Four capture patterns and what each one means.*

The table lists the patterns you will meet most often in a capture.

| What you see | What it usually means | Next step |
|---|---|---|
| `[S]` sent again at 1 s, 3 s, 7 s, with no reply | SYN dropped by a firewall, a missing route, or a server whose accept queue or SYN queue is full | Check the server's firewall counters, then `nstat` for `ListenOverflows` |
| `[S]` answered at once by `[R.]` | Host is up, port is closed (or a REJECT rule resets) | Check `ss -tlnp` on the server |
| `[S]` and `[S.]`, then a `[R]` later | Application crashed, or closed with unread data | Read the server log for the time of the reset |
| `win 0` in an ACK | Receiving application is not reading, and its buffer is full | Check the receiver's process and `Recv-Q` |
| The same sequence number seen twice | Retransmission | Count them. A few are normal, many means loss |
| The same ACK number repeated three times | Duplicate ACKs, so a segment is missing ahead of them | Fast retransmit is recovering. Repeats often mean loss on the path |
| A long time gap with `-ttt` | Idle, or a stall in the sender, the path or the receiver | Compare with the other side's capture |
| No MSS or wscale option in the SYN | A middlebox stripped the options | Test the same path without the middlebox |

In Wireshark, *Statistics → TCP Stream Graphs* gives time-sequence, throughput and RTT views. *Expert Information* lists retransmissions, duplicate ACKs, zero windows and out-of-order segments.

#### nstat and /proc/net/netstat

Counters are cumulative, so what matters is how fast they climb while a job runs. Take two readings a few seconds apart, or use `nstat` in its default delta mode.

```bash
nstat -az | egrep 'TcpRetransSegs|TcpExtTCPLostRetransmit|TcpExtListenOverflows|TcpExtListenDrops|TcpExtTCPTimeouts|TcpExtTCPSynRetrans|TcpExtTCPBacklogDrop|TcpExtTCPRcvCollapsed|TcpExtTCPSACKReorder|TcpExtTCPSpuriousRTOs|TcpExtTCPAbortOn'
nstat -az | egrep 'TcpExtTCPFastRetrans|TcpExtTCPSlowStartRetrans|TcpExtTCPSynRetrans|TcpExtTW'
netstat -s | egrep -i 'retrans|listen|overflow|reset'     # the same counters in netstat's format
```

Rising `TCPTimeouts` means RTOs, which are expensive. `ListenOverflows` means the accept queue overflowed. `TCPBacklogDrop` and `TCPRcvQDrop` point to receive-side overload. `TCPAbortOnTimeout` and `OnData` explain resets.

#### Testing a port with nc and curl

When you need to know whether a port answers, test it directly. These tools open a real TCP connection and report what happened.

```bash
nc -zv -w 3 10.0.0.5 443         # -z: no data sent, only connect; -w 3: wait 3 s; -v: say what happened
nc -zv 10.0.0.5 22 443           # test several ports at once
curl -v --connect-timeout 5 https://10.0.0.5/        # DNS, TCP, TLS and HTTP, step by step
curl -vI https://example.com/    # headers only, still verbose
```

The result is the answer. `succeeded` or `Connected to` means the handshake completed. `Connection refused` means a RST came back. A timeout means the SYN got no reply. The `curl -v` output shows each step in order, so the first missing line tells you which layer failed.

#### iperf3 over TCP

`iperf3` measures throughput between two hosts. Run it on both ends, and use it to test a path before you blame the application.

```bash
iperf3 -s                                  # on the server
iperf3 -c 10.0.0.5 -t 10 -i 1              # 10 s test, report every second
iperf3 -c 10.0.0.5 -t 10 -P 4              # 4 parallel streams: shows whether one stream is the limit
iperf3 -c 10.0.0.5 -t 10 -R                # reverse: the server sends, so you test the other direction
```

The sender summary has a `Retr` column. Retransmits there point to loss on the path. Setting `-w` changes the socket buffer, and that disables autotuning, so use it only to test a specific buffer size.

#### conntrack basics

Stateful firewalls and NAT gateways keep a table of the connections they see. This table is called conntrack, and it lives in the kernel's netfilter code. Each entry records the 5-tuple and a state, and the entry has a timeout.

```bash
cat /proc/sys/net/netfilter/nf_conntrack_count        # entries in use now
cat /proc/sys/net/netfilter/nf_conntrack_max          # table limit
conntrack -L | head                                   # list entries (conntrack-tools package)
conntrack -C                                          # count entries
dmesg | grep -i conntrack                             # "table full, dropping packet" means the table is too small
```

When the table is full, new connections are dropped. The failures look random, because existing connections keep working. Some connections fail only when the table is at its limit. The timeouts matter too. Established TCP entries can last for days by default, while UDP entries expire after about 30 seconds of silence (or about 120 seconds once the flow is seen as a stream). A flow that goes idle longer than that loses its entry, and the next packet is dropped or reset.

#### Firewall drop or closed port

The most useful question in a connection failure is whether something refused the connection or silently dropped it. The two answers point to different places.

- A quick **refusal** (`Connection refused`, a RST, or an ICMP port unreachable) means the host is up and the packet got there. Nothing is listening on that port, or a firewall is set to reject with a reset. Look at the listener on the server with `ss -tlnp`.
- A **timeout** (no reply, `Connection timed out`) means the SYN was dropped. A firewall or security group with a DROP rule, a missing route, or a host that is down all look like this. Look at the route, and at the firewall rules and counters.
- A **success** means the handshake completed, and the port is open to this client.

To split the timeout cases, capture on the server. If the SYN arrives at the server and no reply goes out, the problem is on the server, in its firewall or its local rules. If the SYN never arrives, the problem is upstream, in a route, a cloud firewall or a security group. `traceroute -T -p 443` is a useful extra check, because its TCP probes pass through firewalls that drop ICMP.

#### A diagnostic flow

Start with whether the connection succeeds, and follow the matching branch. Each branch names the first place to look. So you do not tune buffers when the real problem is a closed port.

1. The connection succeeds, but it is slow. Go to `ss -ti` and read `cwnd`, `rwnd_limited`, `sndbuf_limited` and `retrans`. Decide whether the receiver, the sender, the buffer or the network is the limit.
2. The connection is refused. The host is up. Check the listener with `ss -tlnp`, the bind address (0.0.0.0 or 127.0.0.1), and the service's log.
3. The connection times out. Check the route with `ip route get`, then the firewall on both ends, then capture the SYN on the server.
4. The connection works for small requests but hangs on large ones. Suspect the MTU. Go to the Path MTU section in the next part.
5. The connection works but drops after a long idle time. Suspect a NAT or load balancer idle timeout, and add keepalives below that timeout.

### 9. Common mistakes

- Blaming the network first. When `ss -ti` shows that the flow is limited by the receiver, the application or the buffer, the network is not the problem.
- Setting `SO_RCVBUF` or `SO_SNDBUF` explicitly, which disables autotuning. Also avoid oversized buffers on short paths, and sysctl lists copied from the internet, which can include removed options such as `tcp_tw_recycle`.
- Treating `TIME_WAIT` as a leak and `CLOSE_WAIT` as normal. This is backwards. `TIME_WAIT` is usually normal, and `CLOSE_WAIT` almost always points to an application bug.
- Ignoring idle timeouts on NATs, load balancers and firewalls. These cause silent resets unless keepalives are set. Also avoid disabling SACK, timestamps or window scaling, and avoid running through middleboxes that strip options.
- Splitting a small message into several writes, which triggers the Nagle plus delayed ACK stall.
- Trusting captures on the sending host. A `bad cksum` warning is an offload artefact, and 64 KB "packets" come from GRO and TSO. One RTO is 200 ms or more, which is thousands of times a typical data-centre RTT.

### 10. Interview angles

- "Walk through what happens from `connect()` to the first byte of data, at packet level." (SYN, SYN-ACK, ACK, the queues, ISNs and options.)
- "A service times out only under load, and some connections take exactly 1 or 3 seconds. What is it?" (SYN and accept queue overflow, and the SYN retransmit timers.)
- "What is the difference between flow control and congestion control?"
- "Throughput over a 10 Gb/s, 80 ms path is 400 Mb/s. Why, and how do you fix it?" (Window and BDP, buffers, parallel streams and congestion control.)
- "Explain slow start, congestion avoidance, fast retransmit and what an RTO does to throughput."
- "CUBIC versus BBR: when would you choose each?"
- "What is `TIME_WAIT`, why does it exist and when is it a problem? What does `CLOSE_WAIT` indicate?"
- "Why does TCP struggle with incast, and what do AI clusters do about it?"
- "What does `ss -ti` tell you? Which fields matter?"
- "Why is QUIC built on UDP? What does it fix?"
- "A connection times out. How do you tell a firewall drop from a closed port?" (Refused versus timed out, the SYN capture on the server.)

### How it fails

In simple words, these are the TCP failures seen most often. Each item gives the symptom, the cause, and the first thing to check.

1. **A connection times out on the SYN.** The SYNs got no reply. The cause is a firewall or security group that drops the packet, a missing route, or a host that is down. Check `ip route get`, the firewall rules on both ends, and capture the SYN on the server.
2. **A connection is refused at once.** The host answered with a RST. Nothing is listening on that port, or the service is bound only to 127.0.0.1. Check `ss -tlnp` on the server.
3. **Some connections take exactly 1, 3 or 7 seconds under load.** The accept queue overflowed, and the client is retransmitting its SYN or its final ACK. Check `nstat` for `ListenOverflows`, then raise the backlog and fix the slow `accept()` loop.
4. **Thousands of `CLOSE-WAIT` sockets.** The peer closed, and the application never called `close()`. Check `ss -tan state close-wait`, then the code. Kernel tuning does not fix this.
5. **Port exhaustion on a client.** A client that makes many short connections to one destination runs out of ephemeral ports, and `connect` fails with "Cannot assign requested address". Use connection pooling and keep-alive, widen `ip_local_port_range`, and use `tcp_tw_reuse` for outgoing connections.
6. **A long-lived connection resets after being idle.** A NAT, firewall or load balancer dropped the state after its idle timeout. Send keepalives below that timeout, and check the device's timeout.
7. **A transfer over a long path is slow.** The window is smaller than the BDP. Check `ss -ti` for `rwnd_limited` and `cwnd`. Use autotuning, parallel streams, or a better congestion control such as BBR on WAN links.
8. **Throughput is capped on a fast, long path.** A middlebox stripped the window scale option, so the window stays at 64 KB, and one connection cannot exceed about 64 KB divided by the RTT. Compare the SYN options on both sides of the middlebox.
9. **Transfers stall with `win 0`.** The receiving application is not reading its socket. Look at the receiver's process and its `Recv-Q`, not the network.
10. **Small request-response exchanges take about 40 ms too long.** Nagle and delayed ACK are interacting. Set `TCP_NODELAY`, and send each message with one write.
11. **Spurious retransmits and lower throughput across ECMP or bonded NICs.** Packets are reordered, not lost. Check `TcpExtTCPSACKReorder` before you tune anything.
12. **Rising `TCPTimeouts`.** RTOs are happening, and each one collapses the window. This points to a real loss problem on the path, so measure the path with `mtr`.
13. **Many `SYN-RECV` sockets.** A SYN flood, or clients that never finish the handshake. Confirm `tcp_syncookies=1`, and check the source addresses.

### Checkpoint questions (20)

<details>
<summary>1. What six problems must a full-featured transport protocol solve, and which ones does UDP omit?</summary>

Marshaling (framing headers and options), error detection, error correction (ARQ retransmissions or FEC), multiplexing (ports), flow control (protects the receiver) and congestion control (protects the network), plus in-order delivery for TCP. UDP provides only multiplexing through 16-bit ports and an error-detection checksum. It leaves reliability, ordering, flow control and congestion control to the application, or to NIC hardware in RoCEv2.
</details>

<details>
<summary>2. Compare the three digital marshaling grammar families (from the marshaling discussion in Computer Networking Problems and Solutions) and where they appear in networking.</summary>

Fixed-length fields (IPv4, IPv6, the base 20-byte TCP header) parse at fixed offsets: fast but inflexible. Type-Length-Value (TCP options, BGP path attributes, LLDP) carries its own type and length so the format can grow, but must be read in order. Shared dictionaries and schemas (Protocol Buffers with gRPC, YANG) are compact and strongly typed, as long as both endpoints share the schema out of band.
</details>

<details>
<summary>3. Why does TCP require a three-way handshake (`SYN`, `SYN-ACK`, `ACK`) and cryptographic random Initial Sequence Numbers (`ISN`s, RFC 6528)?</summary>

Both endpoints must prove they can send and receive and synchronize starting sequence numbers, which takes three messages: `SYN x`, `SYN y, ACK x+1`, `ACK y+1`. Unpredictable ISNs (hashed from the 4-tuple, a timestamp and a kernel secret) stop off-path attackers from forging connections or injecting segments, and stop delayed packets from an older connection on the same 4-tuple from corrupting a new one.
</details>

<details>
<summary>4. What are the two server-side queues created by `listen(fd, backlog)` in Linux, and how do you diagnose an overflow?</summary>

The SYN queue holds half-open (`SYN_RCVD`) connections awaiting the final ACK (`tcp_max_syn_backlog`; `tcp_syncookies = 1` defends it against floods without storing state). The accept queue holds completed (`ESTABLISHED`) connections awaiting `accept()`, sized `min(backlog, net.core.somaxconn)`. When it fills, `nstat -az` increments `TcpExtListenOverflows` and `TcpExtListenDrops`, `ss -ltn` shows `Recv-Q` above `Send-Q`, and clients stall for 1 s, 3 s or 7 s on retransmits.
</details>

<details>
<summary>5. Contrast `TIME_WAIT` and `CLOSE_WAIT`: which side enters each state, why, and which one indicates a bug in your server code?</summary>

The active closer (first FIN sender) enters `TIME_WAIT` for 2 × MSL (60 s on Linux) after the final ACK, to absorb delayed duplicates and re-ACK a lost FIN: normal protocol hygiene. The passive closer enters `CLOSE_WAIT` after ACKing the peer's FIN, until the application calls `close(fd)`. Thousands of `CLOSE_WAIT` sockets mean a file-descriptor leak in your application.
</details>

<details>
<summary>6. How does TCP calculate the Retransmission Timeout (`RTO`), what is Linux's `TCP_RTO_MIN`, and why is an `RTO` catastrophic in a data center?</summary>

RFC 6298: `RTO = SRTT + 4 * RTTVAR`, clamped on Linux to a minimum of 200 ms (`TCP_RTO_MIN`) and maximum of 120 s, doubling on each consecutive timeout up to `tcp_retries2 = 15`. On a 50 µs data-center link, one 200 ms RTO stalls the flow for 4,000 round trips and drops `cwnd` to 1 MSS. `ip route change ... rto_min 5ms` lowers the floor on internal subnets, to be used with care.
</details>

<details>
<summary>7. How do Fast Retransmit, Selective Acknowledgements (`SACK`), and `RACK-TLP` recover from packet loss without waiting for an `RTO`?</summary>

When a segment is lost but later ones arrive, the receiver sends duplicate ACKs for the missing sequence number plus `SACK` blocks (RFC 2018) listing the out-of-order ranges. After 3 duplicate ACKs the sender retransmits. RACK detects loss by the time order of acknowledgements rather than packet count, and TLP sends a probe after about 2 RTT if a burst's tail is unacknowledged. The sender retransmits only the holes, in 1 RTT, entering Fast Recovery without collapsing `cwnd` to 1.
</details>

<details>
<summary>8. Explain the 40 ms latency trap caused by combining Nagle's algorithm with Delayed ACKs, and state how to fix it.</summary>

Nagle holds small writes while earlier data is unacknowledged, and Delayed ACK holds the receiver's ACK up to 40 ms hoping to piggyback. If an RPC splits a request into `write(header)` then `write(body)`, the sender holds `body` until the header is ACKed, and the receiver holds that ACK for 40 ms waiting for `body`. Fix: set `TCP_NODELAY` and send the whole message with one `write()` or `writev()`.
</details>

<details>
<summary>9. What is the difference between `rwnd` and `cwnd`, and what does a "Zero Window" in `tcpdump` / Wireshark mean?</summary>

`rwnd` is the receive window the receiver puts in every header (free bytes in its buffer): flow control. `cwnd` is the sender's private congestion window estimating what the path can hold: congestion control. At most `min(cwnd, rwnd)` bytes are in flight. A zero window (`win 0`) means the receiving application is not reading fast enough and its buffer is full, so look at the receiving application first.
</details>

<details>
<summary>10. Why is the TCP Window Scale option (`wscale`) mandatory on modern networks, and why do middleboxes that strip SYN options break throughput?</summary>

The base window field is 16 bits (max 65,535 bytes). Window scale multiplies it by `2^shift` (0 to 14), negotiated only in the SYN and SYN-ACK, allowing windows up to about 1 GiB. A 100 Gb/s link with 1 ms RTT has a 12.5 MB BDP and needs a shift of at least 8. If a firewall strips options on the SYN, the window is capped at 64 KiB, limiting throughput to about 524 Mb/s.
</details>

<details>
<summary>11. Define Bandwidth-Delay Product (`BDP`), calculate `BDP` for `10 Gb/s` at `70 ms` RTT, and calculate the maximum throughput of a `4 MB` window over `70 ms` RTT.</summary>

`BDP = bandwidth * RTT`, the data that must be in flight to keep the pipe full. At 10 Gb/s (1,250 MB/s) and 0.070 s, `BDP = 87.5 MB`. A single connection with a 4 MB window over 70 ms RTT reaches at most `4 MB / 0.070 s = 57.14 MB/s = 457.1 Mb/s`, under 5% of the link.
</details>

<details>
<summary>12. How do `net.ipv4.tcp_rmem`, `tcp_wmem`, and `tcp_moderate_rcvbuf` work in Linux, and why shouldn't applications hardcode `SO_RCVBUF`?</summary>

`tcp_rmem` and `tcp_wmem` set minimum, default and maximum socket buffer sizes in bytes. On high-BDP WAN paths you raise the maximum (for example to 134217728, 128 MiB). With `tcp_moderate_rcvbuf = 1` the kernel autotunes each connection's receive buffer up to `tcp_rmem[2]` from the measured BDP. `setsockopt(SO_RCVBUF)` turns autotuning off for that socket, so a hard-coded size can be too small for a high-BDP flow or waste RAM across idle sockets.
</details>

<details>
<summary>13. Trace TCP Slow Start, Congestion Avoidance (`AIMD`), and the difference between Tahoe and Reno on loss.</summary>

Slow start begins at IW10 and grows `cwnd` by 1 MSS per ACK (doubling every RTT) until `ssthresh` or loss. Above `ssthresh`, congestion avoidance adds 1 MSS per RTT (additive increase), and loss cuts `cwnd` (multiplicative decrease): AIMD. On 3 duplicate ACKs Tahoe sets `ssthresh = cwnd / 2` and `cwnd` to 1 MSS, restarting slow start, while Reno sets `cwnd = ssthresh = cwnd / 2`, enters fast recovery and stays in congestion avoidance.
</details>

<details>
<summary>14. Why did `CUBIC` replace `Reno` as the Linux default congestion control algorithm?</summary>

On a high-BDP path such as 10 Gb/s at 100 ms RTT (about 85,000 segments), Reno adds 1 MSS per RTT after loss and needs thousands of RTTs, minutes, to regain `W_max`. CUBIC (RFC 8312) cuts `cwnd` by only `β = 0.7` and grows it as a cubic function of time since the last loss: it climbs toward `W_max`, levels off, then probes for more, independent of RTT.
</details>

<details>
<summary>15. How does Google's `BBR` differ from loss-based algorithms (`Reno`/`CUBIC`), and when is `BBR` used?</summary>

Reno and CUBIC fill queues until packets drop, causing bufferbloat on deep-buffered links and collapsing throughput under random non-congestion loss on WAN or wireless links. BBR is model-based: it measures bottleneck delivery rate (`BtlBw`) and minimum RTT (`RTprop`), paces at `BtlBw` with the `fq` qdisc, and keeps in-flight data near `1–2 * BDP` without waiting for drops. It suits WAN egress and cross-region dataset transfers.
</details>

<details>
<summary>16. How do `ECN` and `DCTCP` work inside a data center, and why does TCP struggle with AI collective incast?</summary>

With `net.ipv4.tcp_ecn = 1`, switches set the Congestion Experienced bits (`CE = 11`) once a queue passes a shallow threshold, and the receiver echoes `ECE`. DCTCP scales `cwnd` back in proportion to the fraction of marked packets, keeping queues nearly empty. Without them, synchronized many-to-one bursts (incast) overflow shallow buffers, causing drops and 200 ms RTOs, which is why GPU clusters move collectives onto lossless RDMA, InfiniBand or `RoCEv2` with PFC and DCQCN.
</details>

<details>
<summary>17. How do you read `ss -ti` output to determine whether a slow TCP connection is limited by the network, the receiver, the send buffer, or the application?</summary>

Run `ss -ti dst <peer>`. `cwnd_limited` with a small `cwnd` and rising `retrans:cur/total` means network loss or congestion. `rwnd_limited` with a small peer window (or `win 0` in `tcpdump`) means a slow receiving application or small receiver `tcp_rmem`. `sndbuf_limited` with a full local `Send-Q` means the sender's buffer (`tcp_wmem`). `app_limited` with an empty `Send-Q` means the sending application is not producing bytes fast enough.
</details>

<details>
<summary>18. Why does `tcpdump` on a sending Linux host often report `[bad tcp cksum]` and `64 KiB` segments?</summary>

`libpcap` taps outgoing packets in the kernel before the NIC. With TX checksum offload the kernel leaves a partial checksum and the NIC computes the real one on the wire, so the capture shows `[bad tcp cksum]`. With TSO/GSO (and GRO on receive) the kernel hands the NIC one 64 KiB super-segment, which the NIC cuts into 1460-byte frames in hardware.
</details>

<details>
<summary>19. What do `net.ipv4.tcp_slow_start_after_idle = 0` and `net.ipv4.tcp_notsent_lowat` tune?</summary>

By default (`tcp_slow_start_after_idle = 1`) Linux resets `cwnd` to the initial window after one RTO of idleness, which hurts bursty long-lived connections (gRPC streams, HTTP/2 pools, storage RPCs). Setting 0 keeps `cwnd` across idle gaps. `tcp_notsent_lowat` (for example 131072 bytes) limits how many unsent bytes an application can queue in the kernel send buffer once `cwnd` is full, reducing sender-side bufferbloat.
</details>

<details>
<summary>20. Why was `QUIC` (`RFC 9000`) built on top of `UDP`, and what four TCP limitations does it solve?</summary>

QUIC runs over UDP so its encrypted transport headers pass existing NATs and firewalls without being ossified or stripped by middleboxes, and so the transport can be updated in user-space libraries without kernel upgrades. It fixes four TCP limits: (1) transport and TLS 1.3 handshakes combined into 1 RTT (0-RTT on resumption) instead of 2 to 3; (2) independent streams, so one stream's loss does not block another; (3) connection IDs that allow migration across IP and port changes; (4) monotonic packet numbers that remove RTT ambiguity from retransmissions.
</details>

## 2.7 UDP, ICMP and the diagnostic toolkit: ping, traceroute, mtr and path MTU

### Basics before you start

In simple words, this part covers the lighter transport, UDP, and the messages that the network uses to talk about itself, ICMP. It then covers the tools that use those messages to map a path.

- **Packet.** The unit that IP moves across the network. A TCP segment or a UDP datagram travels inside an IP packet.
- **Datagram.** One self-contained message. It travels alone, and it either arrives whole or not at all.
- **MTU (maximum transmission unit).** The largest packet a link can carry. Ethernet's default is 1500 bytes.
- **TTL (time to live).** A counter inside each IP packet. Every router lowers it by one. A router that sees 0 drops the packet and says so. Tools use this to find routers one at a time.
- **ICMP.** The side channel of IP. Routers and hosts use it to report errors, such as "destination unreachable", and to answer ping.
- **ping.** Sends ICMP echo requests and times the replies. It tests reachability and round-trip time.

A tiny example. You run `ping -c 1 10.0.0.5`, and the reply says `ttl=62`. The sender started at 64, so two routers lowered the counter on the way back. The reply itself proves the path works for small ICMP packets. It does not prove that TCP on port 443 works.

### 1. UDP: the minimal transport

In simple words, UDP sends a message with almost no extra rules. It is fast and light, and the application must handle anything that goes wrong.

For a short metrics datagram, such as the kind StatsD uses, a handshake would take longer than the message is worth. UDP (RFC 768) adds only two things to IP: ports and an optional checksum. A **datagram** is one self-contained message that travels alone.

```text
 0      7 8     15 16    23 24    31
+--------+--------+--------+--------+
| Source port     | Destination port|
+--------+--------+--------+--------+
| Length          | Checksum        |
+--------+--------+--------+--------+
| data ...
```

The header is 8 bytes. There is no connection, ordering, retransmission, flow control or congestion control. Each datagram arrives whole or not at all. One `recvfrom` returns exactly one datagram, so message boundaries survive, which TCP's byte stream does not keep. The checksum covers the header, the data and an IP pseudo-header. It is optional in IPv4 (0 means no checksum), and mandatory in IPv6.

Datagrams up to 65,507 bytes are possible. But anything above the path MTU is fragmented at IP, and one lost fragment loses the whole datagram. Well-behaved UDP applications keep datagrams under the MTU. DNS used 512 bytes historically, EDNS(0) negotiates larger sizes, and QUIC aims for 1200 bytes or more.

#### UDP versus TCP at a glance

| Question | TCP | UDP |
|---|---|---|
| Connection set-up | Three-way handshake | None |
| Delivery | Reliable, in order | Best effort |
| Message boundaries | Lost (byte stream) | Kept (one datagram per call) |
| Flow and congestion control | Built in | None, the application adds it |
| Typical cost | Handshake and buffering delays | Lost packets stay lost |
| Good for | Web, databases, file transfer | DNS, NTP, DHCP, media, QUIC |

#### When to pick UDP

Pick UDP for small request and response traffic, such as DNS, NTP, DHCP, SNMP and syslog. It also fits latency-critical real-time media, where a late packet is useless (RTP). Multicast and broadcast discovery need it. It is also the carrier for protocols that bring their own reliability and congestion control, such as QUIC, RoCE v2 (reliability in the NIC), WireGuard, VXLAN and Geneve tunnels, game networking and StatsD.

The catch is that the application must supply retries, timeouts, sequence numbers, rate limiting and congestion control. Or it must pick a protocol like QUIC that already does this. Unbounded UDP senders can overwhelm a network, which is why some operators rate-limit UDP.

#### The kernel can drop UDP datagrams silently

When a socket's receive buffer overflows, the kernel discards datagrams without telling the sender. Look at `netstat -su` (the `receive buffer errors` line) or `nstat` (`UdpRcvbufErrors`). The fix is to raise `net.core.rmem_max` and set `SO_RCVBUF` in the application. Inspect the buffers with `ss -u -a -m`.

#### UDP and closed ports

UDP has no "connection refused" of its own. A datagram sent to a closed port gets an ICMP port unreachable back. Only a *connected* UDP socket reports that as `ECONNREFUSED`. Firewalls and NATs track UDP flows by timeout, typically 30 to 180 seconds. So long-idle sessions, such as VPNs and QUIC, need keepalives.

```bash
nc -u -l 5000                         # UDP listener
echo hi | nc -u 10.0.0.5 5000         # send a datagram
ss -uanp                              # UDP sockets
nstat -az | egrep 'Udp(InErrors|NoPorts|RcvbufErrors|SndbufErrors)'
iperf3 -s ; iperf3 -c 10.0.0.5 -u -b 1G -l 1400 -t 10     # UDP throughput, loss %, jitter
```

#### Reading iperf3 UDP results

`iperf3 -u` reports loss and jitter (the variation in delay between packets) at the receiver. Run it at the rate your application really uses. A 0% loss in the lab, but more than 1% loss in production, usually points at a policer, a shallow buffer or an unexpected bottleneck link.

### 2. ICMP: the network layer's error and diagnostic channel

In simple words, ICMP is how the network reports problems about packets it could not deliver. It also carries the questions that ping and traceroute ask.

ICMP (RFC 792, and ICMPv6 in RFC 4443) rides directly on IP. It uses IP protocol 1, and ICMPv6 uses next-header 58. It reports errors about *other* packets and carries diagnostic queries. Each message has a type and a code. Errors quote the start of the offending packet, so the sender can match the error to a flow. A request to "block all ICMP" needs this context first.

| IPv4 type | Meaning | Notes |
|---|---|---|
| 0 | Echo reply | `ping` response |
| 3 | Destination unreachable | Codes: 0 net, 1 host, 2 protocol, 3 **port**, **4 fragmentation needed and DF set** (PMTUD), 9/10/13 administratively prohibited |
| 5 | Redirect | Disable in production (the routing lesson earlier in this volume) |
| 8 | Echo request | `ping` request |
| 11 | Time exceeded | Code 0 TTL expired in transit (**traceroute**); code 1 fragment reassembly timeout |
| 12 | Parameter problem | Malformed header |

| ICMPv6 type | Meaning |
|---|---|
| 1 | Destination unreachable (codes: no route, admin prohibited, address, port) |
| 2 | **Packet Too Big** (PMTUD; *mandatory*, routers never fragment IPv6) |
| 3 | Time exceeded (hop limit) |
| 128 / 129 | Echo request / reply |
| 133 to 137 | Router solicitation/advertisement, **neighbour solicitation/advertisement** (replace ARP), redirect |

Type 3 code 4 is what makes Path MTU Discovery work.

#### Never block these

- In IPv4: type 3 code 4, and type 11, and type 3 in general.
- In IPv6: types 1, 2, 3 and 4, and all neighbour discovery (types 133 to 137).

Block these and you get no addresses, no neighbours and no PMTUD. Blanket "drop all ICMP" policies are a recurring cause of mysterious large-transfer hangs. Rate-limiting ICMP and blocking echo from outside is fine.

#### Rate limiting of ICMP

Hosts and routers rate-limit the ICMP they generate (`net.ipv4.icmp_ratelimit` and `icmp_ratemask`). Routers also deprioritise ICMP that their control plane must create. So a traceroute hop that shows `* * *`, or high latency at one hop with normal latency after it, is usually rate limiting. It is rarely a real problem.

### 3. ping

In simple words, ping sends a small question to a host and times the answer. It is the first test for reachability.

`ping` sends ICMP echo requests (type 8) and reports replies (type 0). It tells you whether the target is reachable, the round-trip time and the packet loss.

```bash
ping -c 4 10.0.0.5                       # 4 probes
ping -c 100 -i 0.2 host                  # faster interval (root may use smaller); summarises min/avg/max/mdev
ping -s 1472 -M do 10.0.0.5              # payload 1472 + 8 ICMP + 20 IP = 1500; -M do sets DF: MTU test
ping -I eth1 10.0.0.5                    # force source interface/address (-I 10.0.0.45)
ping -6 2001:db8::5 ; ping -6 -I eth0 fe80::1     # IPv6, link-local needs the interface
ping -f -c 100000 host                   # flood (root, lab only)
ping -D -O 10.0.0.5                      # timestamps; report outstanding replies
```

#### Reading a ping reply

A reply line looks like `64 bytes from 10.0.0.5: icmp_seq=1 ttl=62 time=0.31 ms`.

- The TTL shows roughly how many hops away the target is. Linux starts at 64, Windows at 128 and network gear at 255. So 62 from a Linux host means 2 routers.
- `mdev` hints at queueing. A large spread between min and max means a jittery path.
- The first line of output, `56(84) bytes of data`, means 56 bytes of data, and 84 bytes with the headers.
- Watch the sequence numbers. A gap, such as 2 then 4, means a request or reply went missing. Ping sends one per second, so there should be no reordering.
- On a wired LAN, expect no loss and a very low RTT.
- Some internet hosts disable echo replies, so a site can load while ping gets no answer.
- Use `-4` or `-6` to force an address family.

#### When ping fails, the message tells you where to look

`Destination Host Unreachable` from **your own address** means ARP or NDP failed on the local subnet. The same message from a **router's address** means that router had no route. `Destination Net Unreachable` and `Packet filtered` point to routing or a filter. `Request timeout`, or nothing at all, means a silent drop somewhere. The source of the message matters as much as the message itself.

#### Limits of ping

ICMP may get low priority, be blocked, be rate limited, or hash to different ECMP paths. So a successful ping does not prove that an application can connect. Test the port with `nc -zv host 443` or `curl -v`. A failed ping does not prove the host is down.

#### Ping on a cluster

On a cluster, sweep nodes with `fping -a -g 10.0.0.0/24` or `fping -f hosts`. Prove each rail with `ping -c 3 <peer rail IP> -I <rail NIC>`. Verify 9000-byte jumbo paths end to end with `ping -M do -s 8972 <peer>`.

### 4. traceroute, tracepath and mtr

![ping traceroute mtr](/img/tr/net-03/05-ping-mtr.jpg)

*Figure 2.7.1. How ping, traceroute and mtr work and how to read them.*

In simple words, these tools draw the path from your host to a destination, one router at a time. They also show where the packets are lost or slowed.

#### How traceroute works

`traceroute` finds the path one router at a time. It sends probes with an increasing TTL (IPv4) or hop limit (IPv6). The first probe has TTL 1, so the first router drops it and reports back. The second probe has TTL 2, and so on. Each router that decrements the TTL to 0 returns ICMP time exceeded (type 11), which reveals its address.

The destination answers differently for each probe type. A UDP probe gets an ICMP port unreachable. An ICMP echo probe gets an echo reply. A TCP probe gets a SYN-ACK or a RST.

#### The commands

```bash
traceroute -n 8.8.8.8                    # default: UDP probes to high ports, 3 per hop
sudo traceroute -I -n 8.8.8.8            # ICMP echo probes
sudo traceroute -T -p 443 -n example.com # TCP SYN probes: passes firewalls that allow 443
traceroute -6 -n 2001:4860:4860::8888
traceroute -n -q 1 -w 1 -m 20 host       # one probe per hop, 1 s wait, max 20 hops
tracepath -n 10.0.0.5                    # no root; also reports path MTU (pmtu) per hop
mtr -n -r -c 100 8.8.8.8                 # report mode: per-hop loss%, last/avg/best/worst/stdev
mtr -n -r -c 100 -T -P 443 host          # TCP mode
sudo mtr -n -r -c 100 -u host            # UDP
```

#### Reading the mtr table

`mtr` runs many probes and keeps running totals for each hop. Its report has these columns.

- `Loss%` is the share of probes that got no reply from that hop.
- `Snt` is the number of probes sent to that hop.
- `Last`, `Avg`, `Best` and `Wrst` are the latest, average, best and worst round-trip times.
- `StDev` is the spread of those times. A large value means jitter.

Read the last rows most closely, because the destination's line is the one that matters for the user.

#### Reading the output

- `* * *` at one hop only means that router does not send, or rate-limits, its TTL-exceeded replies. It is harmless if later hops respond.
- High latency or loss at one hop, with clean later hops, is control-plane deprioritisation. Only latency or loss that **persists all the way to the destination** is real. Loss that starts at hop N and continues at every later hop sits at or after hop N.
- Traceroute shows only the forward path, and the RTT includes the return path, which can differ. For serious analysis, run `mtr` from both ends.
- ECMP and load balancers make probes take different paths, so you see inconsistent hops. Flow-aware tools keep the 5-tuple constant, such as `paris-traceroute`, `dublin-traceroute`, or `mtr` with fixed ports.
- MPLS and tunnels can hide hops when TTL is not propagated. Cloud networks often hide intermediate hops entirely, so a VPC trace may show only the first and last.
- Probes are small, about 60 bytes. So problems that affect only large packets, such as an MTU problem, will not show. Use `tracepath` or `ping -M do -s`.

### 5. MTU, MSS, fragmentation and Path MTU Discovery

![MTU black hole](/img/tr/net-03/06-mtu.jpg)

*Figure 2.7.2. The MTU black hole, how to find it and how to fix it.*

In simple words, every link has a size limit. When a big transfer stalls while small requests work, a size limit on the path is the first suspect.

MTU is the largest IP packet a link carries. Ethernet's default is 1500, and jumbo frames are 9000. Switches often run 9216 to leave room for headers. MSS is the largest TCP payload per segment, negotiated from the MTU. For IPv4 it is 1500 − 20 (IP) − 20 (TCP) = 1460. For IPv6 it is 1440, and it is 12 bytes less when timestamps are on.

When a packet is larger than the next link's MTU, an IPv4 router with DF clear splits it into fragments. The destination reassembles them. One lost fragment loses the whole packet. Fragments also cause trouble with firewalls, NAT and ECMP, because later fragments carry no ports. IPv6 routers never fragment. Only the source can, using a fragment extension header.

#### Path MTU Discovery

Path MTU Discovery (PMTUD, RFC 1191 and RFC 8201) avoids fragmentation. The sender sets DF (don't fragment). A router that cannot forward the packet replies with ICMP "fragmentation needed" (IPv4 type 3 code 4). That message carries the next-hop MTU. In IPv6 the reply is ICMPv6 Packet Too Big. The sender lowers and caches its path MTU for that destination. `ip route get` shows the cached value, such as `cache expires ... mtu 1400`, and the sender re-segments. TCP also limits segment size through MSS negotiation when the connection opens.

As an example, a 1500-byte DF packet meets a 1400-byte link. The router discards it and sends "too big, limit 1400". The sender remembers 1400 and resends in smaller pieces. The cost is one lost packet and one round trip.

#### The PMTU black hole

If the ICMP error is blocked, the sender never learns the limit. The TCP handshake still succeeds, because the packets are tiny. Small requests pass. But any packet above the path MTU is dropped silently. It is retransmitted again and again, so large transfers hang.

The symptoms are these. `ssh` connects but hangs after `SSH2_MSG_KEXINIT`. `curl https://...` hangs after `Connected`. TLS handshakes with big certificates hang. A website loads partly. `git clone` stalls. A small `ping` works, while `ping -s 1472 -M do` fails.

Black holes show up in VPNs, GRE, IPsec and WireGuard tunnels, VXLAN and Geneve overlays (Kubernetes CNIs), cloud interconnects (the GCP default VPC MTU is 1460), PPPoE links and any firewall that drops ICMP.

To detect one, step down through sizes until you find the largest that passes.

```bash
ping -M do -s 1472 host && echo ok              # step down: 1472, 1452, 1432, 1400 ... find the largest that passes
tracepath -n host                                # shows pmtu changes per hop
ip route get host                                # cached PMTU if learned
tcpdump -ni any 'icmp[icmptype]==3 and icmp[icmpcode]==4'    # are "need frag" messages arriving?
sysctl net.ipv4.tcp_mtu_probing                  # 0 off, 1 on after black hole detected, 2 always
```

#### Fixing a black hole

Fix it in this order of preference.

1. Make MTUs consistent end to end. Use the same MTU on all hops of a segment. Set overlay MTU to the underlay MTU minus the encapsulation overhead.
2. Allow ICMP type 3 code 4 and ICMPv6 type 2 through every firewall.
3. Clamp MSS at the tunnel or NAT gateway. For example, `iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu`, or the nftables rule `tcp option maxseg size set rt mtu`.
4. Enable `tcp_mtu_probing=1` on the client as a safety net (Packetization-Layer PMTUD, RFC 4821).
5. Only as a last resort, lower the interface MTU.

#### Encapsulation overhead (compute, don't guess)

Each encapsulation adds bytes, and the overlay MTU shrinks by the same amount.

| Encapsulation | Added bytes (IPv4 underlay) | Overlay MTU on a 1500 underlay | On a 9000 underlay |
|---|---|---|---|
| VXLAN | 50 (outer Ethernet 14 [often not counted] + IP 20 + UDP 8 + VXLAN 8) | 1450 | 8950 |
| Geneve (no options) | 50 (variable with options) | ~1450 | ~8950 |
| GRE | 24 (IP 20 + GRE 4) | 1476 | 8976 |
| IPIP | 20 | 1480 | 8980 |
| WireGuard | 60 (IPv4) / 80 (IPv6) | 1420 / 1400 | 8940 / 8920 |
| IPsec ESP tunnel | ~50 to 73 (varies with cipher, NAT-T adds 8) | ~1400 to 1430 | ~8930 |
| MPLS | 4 per label | 1496 per label | |

Verify with `ip -d link show` and `ping -M do`. Kubernetes CNIs (Calico VXLAN or IPIP, Flannel and Cilium) set the pod MTU from the underlay and the overlay. A mismatch is a top cause of "services work for tiny requests only". The Kubernetes networking lessons later in this book cover this in more detail. GCP VPC defaults to MTU 1460, which can be configured up to 8896. AWS supports 9001 inside a VPC, but only 1500 across the internet and on many inter-region and VPN paths. So validate jumbo-frame designs path by path.

### 6. More tools

In simple words, when ping and traceroute are blocked, you can still test a TCP port or a single path with tools that send custom packets.

When `ping` and `traceroute` are blocked, probe TCP and ports directly.

```bash
sudo hping3 -S -p 443 -c 5 host                 # TCP SYN probes, shows RTT and flags, bypasses ICMP blocks
sudo nping --tcp -p 443 --flags syn host         # nmap's packet crafter
nc -zv host 22 443 ; nc -zvu host 53             # port checks (TCP/UDP)
curl -v --connect-timeout 3 https://host/        # full-stack check (DNS, TCP, TLS, HTTP)
arping -I eth0 10.0.0.5                           # layer-2 reachability (ARP), the ARP and neighbour lesson earlier in this volume
fping -c3 -g 10.0.0.0/24                          # parallel sweep
sudo tcpdump -ni any icmp or icmp6               # watch ICMP
ip -s -s neigh ; nstat -az | grep -i icmp         # ICMP counters: InDestUnreachs, OutTimeExcds, InEchoReps, etc.
```

`hping3` and `nping` test one TCP or UDP port path with custom flags and TTLs. They are useful for firewall debugging, and for traceroute through firewalls that block ICMP. Use them only on networks you own or are authorised to test.

### 7. A layered reachability checklist

When a node cannot reach a service on another subnet, work through the layers in order. Do not jump straight to application logs.

1. Check A's own interface and address with `ip -br addr`. Confirm that the link is up.
2. Check the local subnet and the gateway with `ping <gateway>`, then `ip neigh`. A REACHABLE or STALE entry is healthy. FAILED or INCOMPLETE is not.
3. Check the route with `ip route get <B>`.
4. Test ICMP to B with `ping -c3 B`. If that fails, run `traceroute -n B` or `mtr` to find where packets stop.
5. Test the port with `nc -zv B 443`. A refusal (RST) and a timeout (drop) point to different places.
6. Test large packets with `ping -M do -s 1472 B` and `tracepath B`.
7. Test the application with `curl -v`, including TLS and authentication.
8. Look at the other end with `tcpdump` on B. Do packets arrive? Do replies go out? On which interface?

### 8. Common mistakes

- Treating a failed ping as proof of an outage, when ICMP may simply be filtered. Or treating a successful ping as proof that the service works.
- Believing that `* * *`, or one hot hop in a traceroute, means a fault.
- Blocking all ICMP and ICMPv6, then chasing PMTU black holes and IPv6 neighbour failures. Or debugging an MTU problem with a default-size ping.
- Mixing MTUs on the same L2 segment or in a bond. Setting jumbo frames on hosts but not on every switch port. Forgetting the encapsulation overhead for overlays and VPNs.
- Assuming UDP is "faster" without accounting for loss handling, buffer drops and rate limiting.

### 9. Interview angles

- "Explain how traceroute works. Why might a hop be missing or show high latency?"
- "Large file transfers hang but small requests work. What do you check?" (PMTUD and MSS clamping.)
- "What ICMP messages should a firewall allow, and why?"
- "How is UDP different from TCP? Give three protocols that use UDP and why."
- "How do you test jumbo frames end to end?"
- "What is the MTU inside a VXLAN overlay on a 1500 underlay? On 9000?"
- "How does mtr help versus traceroute? How do you read loss in it?"

### How it fails

In simple words, these are the UDP, ICMP and path failures seen most often. Each item gives the symptom, the cause and the first check.

1. **Ping works, but TCP hangs on large transfers.** This is a PMTU black hole. An ICMP "fragmentation needed" message is blocked somewhere on the path. Run `ping -M do -s 1472` and step down the size. Then allow the ICMP type or clamp the MSS.
2. **Ping fails, but the service works.** ICMP echo is filtered. Test the real port with `nc -zv host 443` or `curl -v`, and do not conclude that the host is down.
3. **A traceroute hop shows `* * *`, but the hops after it are fine.** That router rate-limits its TTL-exceeded replies. Ignore it unless the loss continues to the destination.
4. **A firewall blocks all ICMP, and IPv6 breaks.** Neighbour discovery and Packet Too Big are blocked, so IPv6 addresses and PMTUD fail. Allow types 1 to 4 and 133 to 137 for IPv6, and type 3 code 4 for IPv4.
5. **UDP packets disappear with no error on the sender.** The receiver's socket buffer overflowed. Check `UdpRcvbufErrors` in `nstat`, and raise `rmem_max` and `SO_RCVBUF`.
6. **A UDP session, such as a VPN or QUIC, dies after a quiet period.** A NAT or firewall expired the UDP flow after about 30 to 180 seconds. Send keepalives more often than that timeout.
7. **In Kubernetes, small requests work, but large ones do not.** The pod MTU is larger than the overlay can carry. Check the MTU of the overlay interface, and compare it with the underlay minus the encapsulation overhead.
8. **Traceroute shows loops or a different router at every try.** ECMP is hashing each probe onto another path. Use a flow-aware tool such as `paris-traceroute`, or `mtr` with fixed ports.
9. **`ping -M do` fails with "Message too long".** The local interface MTU is smaller than the packet you asked for. Check `ip link` on the sending host, and then the path.
10. **`Destination Host Unreachable` comes from your own address.** ARP or NDP failed on the local link. Check `ip neigh`, the VLAN and the switch port.
11. **Jumbo frames work to one host, but not to another.** One switch port or one hop in the path still runs at 1500. Verify each hop with `ping -M do -s 8972`.
12. **iperf3 UDP shows loss in production, but none in the lab.** A policer, a shallow buffer or a bottleneck link on the production path drops the traffic. Run the test at the production rate, and ask the network owner about rate limits.

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means, and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, then get evidence, then fix the smallest thing you can, and finally check that the symptom is gone.

These four cases use only the commands and ideas from this part and the previous one. Read each output, and decide what the next command should be.

#### Case 1: thousands of CLOSE_WAIT sockets on an API server

Situation: an API server's file descriptors climb. The service slows down, and the process logs "too many open files". The count of `CLOSE-WAIT` sockets runs into the thousands.

What you check first:

1. `ss -tan state close-wait | wc -l` to count the sockets now, and run it again a minute later to see the trend.
2. `sudo ss -tanp state close-wait | head` to see which process owns them.
3. `ls /proc/<pid>/fd | wc -l` to compare the open file count with the process's `nofile` limit in `/proc/<pid>/limits`.
4. `ss -tan state close-wait | awk '{print $4}' | sort | uniq -c | sort -rn | head` to see which local port holds most of them. The local port is your server's port.

What the output tells you: many `CLOSE-WAIT` sockets on one local port, all owned by one process, mean that the peers closed and the server never called `close()`. The count rises with traffic. This is an application bug, a leaked socket in the code. It is not a kernel problem, and `tcp_fin_timeout` does not clear `CLOSE-WAIT`.

The fix: find the code path that handles the closed peer, and make sure it calls `close()` on every exit path, including error paths. Add a read or idle timeout so that dead peers are dropped. Restart the service only to stop the damage. Then confirm that the count stays flat under the same load.

#### Case 2: SYN backlog overflow under a traffic burst

Situation: during a load test, a few requests take exactly 1, 3 or 7 seconds. The rest are fast. The service is healthy in the CPU and memory graphs.

What you check first:

1. `nstat -az | egrep 'TcpExtListenOverflows|TcpExtListenDrops|TcpExtTCPSynRetrans'` and then run it again after a minute. Read the change, not the total.
2. `ss -ltn 'sport = :8443'` (use your own port). For a LISTEN socket, `Recv-Q` is the current accept queue length, and `Send-Q` is the backlog limit.
3. `sysctl net.core.somaxconn net.ipv4.tcp_max_syn_backlog net.ipv4.tcp_syncookies`.
4. `ss -tan state syn-recv | wc -l` to count half-open connections.

What the output tells you: `ListenOverflows` and `ListenDrops` rising during the burst mean the accept queue is full. A `Recv-Q` that sits close to `Send-Q` on the listener shows the same thing. The 1, 3 and 7 second delays are SYN and ACK retransmits, which the client sends while the server ignores its packets. A `SYN-RECV` pile that is large but not in a burst points more toward a SYN flood, so check the source addresses.

The fix: raise the application's own backlog (for example `listen(... backlog=...)` or nginx's `backlog=`), and raise `net.core.somaxconn` to 4096 or more. Fix the slow `accept()` loop, because a busy accept loop is what fills the queue. Leave `tcp_syncookies=1` on. Then rerun the load test and check that the counters stop rising.

#### Case 3: a port is blocked by a firewall, or it is simply closed

Situation: a new client service cannot reach a database on port 5432 in another subnet. The app logs show a connect error, and nobody can tell whether the port is closed or blocked.

What you check first:

1. `nc -zv -w 3 db.internal 5432`, which gives a fast answer. Note the exact message and how long it took.
2. `curl -v --connect-timeout 3 telnet://db.internal:5432` or the matching client command, to see the same failure in the real stack.
3. `ip route get <db-ip>` on the client, to see whether a route exists.
4. On the database host, `ss -tlnp 'sport = :5432'` to see whether anything listens, and on which address.
5. On the database host, `sudo tcpdump -ni any 'tcp port 5432 and host <client-ip>'`, then run the client test again. Read whether the SYN arrives, and what is sent back.

What the output tells you: a quick `Connection refused` means the SYN arrived and a RST came back. So the host is reachable and nothing is listening on that address and port, or it is bound to 127.0.0.1 only. A `Connection timed out` after 3 seconds, with no reply, means the SYN was dropped. If the capture on the database host shows no SYN, the drop is upstream, in a security group, a cloud firewall or a route. If the SYN arrives and no reply goes out, the drop is in the database host's own firewall.

The fix: for a closed port, start the listener, or change its bind address from 127.0.0.1 to the interface that clients use. For a firewall drop, open the port for the client's source subnet in the security group or the host firewall. Do not open the port to every source as a shortcut. Then rerun `nc -zv` to confirm the change.

#### Case 4: high retransmits on one network path

Situation: transfers from one data centre to another are slow, and only that path is affected. Other paths from the same host are fine. The retransmit counters on the sender are high.

What you check first:

1. `mtr -n -r -c 100 <dest>` from the sender, and `mtr -n -r -c 100 <sender-ip>` from the far end if you can get access.
2. `ss -ti dst <dest> | head -20` to read `cwnd`, `rtt`, `retrans:cur/total` and `rwnd_limited` for active connections.
3. `nstat -az | egrep 'TcpRetransSegs|TcpExtTCPTimeouts|TcpExtTCPFastRetrans'` and read the rate of change.
4. `ping -M do -s 1472 <dest>` and a smaller size, to rule out an MTU black hole on this path only.
5. `sudo tcpdump -ni any 'host <dest> and tcp' -c 500 -w /tmp/c.pcap`, then look for repeated sequence numbers and duplicate ACKs in Wireshark.

What the output tells you: loss that starts at one hop and continues to the destination points at the path, not at the application. Rising `TCPTimeouts` means the sender is waiting out RTOs, which is the expensive kind of loss. A small `cwnd` with `retrans` climbing confirms that TCP is reacting to loss. Fast retransmits with no RTOs, and a `reordering` count that rises, point to reordering instead of loss. A failing large packet test points to MTU.

The fix: do not start by tuning buffers, because the buffers are not the cause. Send the `mtr` evidence to the owner of the path, and ask them to check the interface errors and the queue on the bad hop. Route around the path if you can. On a long WAN link, you can test BBR and parallel streams with `iperf3 -P 4`, to see whether a different congestion control reduces the damage. Keep the change only if the test shows it is better on the same path.

### Checkpoint questions (20)

<details>
<summary>1. What are the size and fields of the UDP header, and why is the UDP checksum mandatory in IPv6?</summary>

The UDP header (RFC 768) is **8 bytes**: Source Port, Destination Port, Length and Checksum (16 bits each). In IPv4 the checksum is optional (`0` means not computed) because the IPv4 header has its own checksum. The **IPv6** base header has no header checksum, so the UDP checksum is mandatory: it covers the IPv6 pseudo-header, UDP header and payload.
</details>

<details>
<summary>2. How does `recvfrom()` on a UDP socket differ from `recv()` on a TCP socket, and why should UDP applications avoid datagrams larger than the Path MTU?</summary>

UDP **preserves message boundaries**: each `recvfrom()` returns exactly one datagram as sent by `sendto()`, while TCP is an unstructured byte stream. An IPv4 UDP datagram can reach `65,507` bytes (`65535 - 20 IP - 8 UDP`), but anything above the Path MTU is fragmented at IP, and if **any single fragment** is lost the whole datagram is discarded at reassembly.
</details>

<details>
<summary>3. Name six protocols in an AI/cloud data center that run over UDP and explain why each uses UDP instead of TCP.</summary>

- **DNS** (`port 53`): single-packet query and reply, no handshake delay.
- **NTP** (`port 123`): time sync without retransmission buffering that adds jitter.
- **DHCP** (`ports 67/68`): a broadcast bootstrap that runs before an IP address exists.
- **VXLAN** (`port 4789`) and **Geneve** (`port 6081`): encapsulate L2 and L3 packets; the outer UDP source port gives ECMP hashing entropy, and UDP avoids TCP-over-TCP meltdown.
- **QUIC / HTTP/3** (`port 443`) and **WireGuard** (`port 51820`): modern encrypted transports, QUIC in user space.
- **RoCE v2** (`port 4791`): carries InfiniBand RDMA transport headers across L3 Ethernet, with reliability in NIC hardware.
</details>

<details>
<summary>4. How does a sender learn that a remote UDP port is closed, and what happens when a receiver's UDP socket buffer overflows?</summary>

A datagram to a host with no socket on that port gets **ICMP Destination Unreachable, Port Unreachable** (IPv4 type `3` code `3`, ICMPv6 type `1` code `4`). The sender's kernel turns this into `ECONNREFUSED` only if the sender called `connect()` on its UDP socket (`nstat` counter `UdpNoPorts`). If the receiving application reads too slowly, the kernel silently drops datagrams and increments **`UdpRcvbufErrors`**. Fix: raise `net.core.rmem_max` and `SO_RCVBUF`.
</details>

<details>
<summary>5. Why do idle UDP sessions (WireGuard, QUIC, long-running RPCs) drop through firewalls and NAT gateways, and what is the fix?</summary>

UDP has no `SYN` or `FIN` state machine, so stateful firewalls and NATs track flows with a **conntrack inactivity timer**, typically `30` to `180` seconds. With no packets in that window the mapping expires and later packets are dropped. Fix: send periodic **UDP keepalives**, for example every `25` seconds.
</details>

<details>
<summary>6. What extra metrics does `iperf3 -u` report that TCP `iperf3` does not?</summary>

In UDP mode (`iperf3 -c host -u -b 1G -l 1400`) the sender transmits at the `-b` bitrate with no congestion control, and the receiver reports the **lost datagram count and loss percentage** and **inter-arrival jitter in ms** (computed like RFC 3550 RTP jitter). TCP mode gives neither.
</details>

<details>
<summary>7. Match the key IPv4 ICMP types (`0`, `3`, `5`, `8`, `11`) and codes (`3/0`, `3/1`, `3/3`, `3/4`, `3/13`, `11/0`) to their meanings.</summary>

- Type `0`: **Echo Reply** (`ping` response)
- Type `8`: **Echo Request** (`ping` request)
- Type `3`: **Destination Unreachable**, with codes:
  - `0`: Net Unreachable
  - `1`: Host Unreachable
  - `3`: **Port Unreachable** (closed UDP port)
  - `4`: **Fragmentation Needed and DF Set** (carries next-hop MTU for PMTUD)
  - `13`: Communication Administratively Prohibited (firewall reject)
- Type `5`: **Redirect**
- Type `11` code `0`: **Time Exceeded, TTL expired in transit** (what `traceroute` relies on)
</details>

<details>
<summary>8. Which ICMPv4 and ICMPv6 messages must NEVER be blocked by a firewall?</summary>

IPv4: **type `3` code `4`** (Fragmentation Needed and DF Set), and type `3` and `11` in general. IPv6: **type `2`** (Packet Too Big), types `1`, `3` and `4`, and **types `133` to `137`** (Neighbor Discovery: RS, RA, NS, NA, Redirect). Blocking `3/4` or ICMPv6 type `2` causes silent Path MTU black holes. Blocking `133` to `137` breaks IPv6 neighbor resolution (which replaces ARP), SLAAC and default-router discovery.
</details>

<details>
<summary>9. In `ping` output `64 bytes from 10.0.0.5: icmp_seq=1 ttl=62 time=0.31 ms`, what does `ttl=62` tell you, and what is the difference between `Destination Host Unreachable` from your own IP versus from a router?</summary>

Linux starts IPv4 packets at `TTL = 64` (Windows `128`, network gear often `255`), so `ttl=62` means `64 - 62 = 2` routers decremented it on the return path. `From 10.0.0.15 ... Destination Host Unreachable` with your **own** IP means ARP or NDP failed for the target or gateway on your local link. `From 10.0.0.1 ...` with a **router's** IP means that router had no route or failed ARP on the remote link.
</details>

<details>
<summary>10. Why does a successful `ping` not prove an application can connect, and why does a failed `ping` not prove a host is down?</summary>

Many firewalls drop ICMP Echo (`Type 8`) while allowing TCP/443, so ping can fail while the service is healthy. Conversely the kernel answers Echo in the interrupt handler, so ping succeeds even when the daemon has crashed, a firewall blocks the TCP port, or an MTU black hole drops `1500`-byte TCP segments while passing `84`-byte pings. Test the real protocol and port with `nc -zv` or `curl -v`, and the full MTU with `ping -M do -s 1472`.
</details>

<details>
<summary>11. How does `traceroute` work across UDP, ICMP (`-I`), and TCP (`-T -p 443`) modes?</summary>

In every mode it sends probes with `TTL = 1, 2, 3...`, and each router decrements TTL to `0` and replies **ICMP Time Exceeded (Type 11 Code 0)**. Linux's default probes are **UDP datagrams to high ports starting at `33434`**, and the final host replies ICMP Port Unreachable (`3/3`). `-I` sends **ICMP Echo Requests** (final host replies Echo Reply). `-T -p 443` sends **TCP `SYN` packets to port 443**, which passes firewalls that drop UDP and ICMP, and the final host answers `SYN-ACK` or `RST`.
</details>

<details>
<summary>12. In `mtr` or `traceroute`, how do you distinguish harmless control-plane ICMP rate limiting from genuine packet loss?</summary>

Routers forward transit traffic in the ASIC data plane with priority, but strictly rate-limit or deprioritise the ICMP Time Exceeded packets their CPU generates. If hop 3 shows **`50%` loss** (or `* * *`, or high latency) while hop 4 and every later hop show `0%` loss and normal latency, it is control-plane rate limiting at hop 3 only. Genuine forwarding loss starts at hop `N` and **persists through every later hop** to the destination.
</details>

<details>
<summary>13. Why can traditional `traceroute` report false loops or shifting routers across an ECMP leaf-spine fabric, and how does `paris-traceroute` (or `dublin-traceroute`) fix it?</summary>

Traditional `traceroute` changes the UDP destination port on every probe, changing the **5-tuple**, so ECMP switches hash each probe onto a **different** path. `paris-traceroute` and `dublin-traceroute` keep the 5-tuple constant and vary the UDP checksum or payload instead, so every TTL probe follows the same ECMP path.
</details>

<details>
<summary>14. How does `tracepath` differ from `traceroute`?</summary>

`tracepath` runs without `root`, uses UDP probes, and sets the **Don't Fragment (`DF`)** bit on full-MTU packets, so it discovers both the hop-by-hop path and the **Path MTU (`pmtu`)** along the route.
</details>

<details>
<summary>15. Explain how Path MTU Discovery (`PMTUD`, RFC 1191 / RFC 8201) works and what causes a PMTU black hole.</summary>

The sender sets `DF = 1`. A router whose egress link has a smaller MTU (say `1400`) drops the oversized packet and returns **ICMP Type 3 Code 4 (`Fragmentation Needed`)** or **ICMPv6 Type 2 `Packet Too Big`** carrying the next-hop MTU. The sender caches it (visible in `ip route get`) and re-segments. If a firewall blocks that ICMP message, the sender keeps retransmitting full-size packets that are dropped: a **PMTU black hole**.
</details>

<details>
<summary>16. What are the classic user-visible symptoms of a Path MTU black hole?</summary>

Small packets pass, full-MTU packets vanish:

- TCP three-way handshakes succeed immediately (`nc -zv` or `curl` shows `Connected to...`).
- Interactive `ssh` connects but **hangs right after `SSH2_MSG_KEXINIT`**, when large key-exchange packets are sent.
- TLS handshakes with large certificate chains hang, and HTTP or S3 downloads hang.
- A default 56-byte `ping` succeeds while **`ping -M do -s 1472`** times out completely.
</details>

<details>
<summary>17. List the five ways to fix a Path MTU black hole in order of preference.</summary>

- (1) **Match MTUs end to end**, setting overlay and tunnel interfaces to `underlay_mtu - encapsulation_overhead`.
- (2) **Permit ICMP Type 3 Code 4 and ICMPv6 Type 2** across all firewalls and security groups.
- (3) **Clamp TCP MSS at the tunnel or edge router**: `iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu`, or `nftables` `tcp option maxseg size set rt mtu`.
- (4) Enable **Packetization-Layer PMTUD** with `sysctl net.ipv4.tcp_mtu_probing = 1` (RFC 4821).
- (5) As a last resort, lower the endpoint interface MTU.
</details>

<details>
<summary>18. State the encapsulation overhead and resulting inner MTU on a `1500`-byte IPv4 underlay for `VXLAN`, `Geneve`, `GRE`, `IPIP`, and `WireGuard`.</summary>

- **`VXLAN`**: `50` bytes, inner MTU **`1450`** (`8950` on a `9000` underlay).
- **`Geneve` (no options)**: `50` bytes, inner MTU **`1450`**.
- **`GRE`**: `24` bytes, inner MTU **`1476`**.
- **`IPIP`**: `20` bytes, inner MTU **`1480`**.
- **`WireGuard`**: `60` bytes (IPv4) or `80` bytes (IPv6), inner MTU **`1420`** or **`1400`**.
</details>

<details>
<summary>19. How do you test a `1500`-byte MTU path and a `9000`-byte jumbo MTU path using `ping`, and why do switches use `9216`?</summary>

Subtract the headers from the MTU: `28` bytes for IPv4 (`20` IPv4 + `8` ICMP) and `48` bytes for IPv6 (`40` + `8`).

- `1500` IPv4: **`ping -M do -s 1472 <host>`**, or **`-s 1452`** for IPv6.
- `9000` IPv4: **`ping -M do -s 8972 <host>`**.

Switches use **`MTU 9216`** so `9000`-byte host packets wrapped in Ethernet, VLAN (`802.1Q`) or VXLAN headers never exceed the port limit.
</details>

<details>
<summary>20. State the 8-step layered reachability checklist when Host A cannot reach Service B.</summary>

- (1) Local link and IP: `ip -br link`, `ip -br addr`.
- (2) Local gateway ARP or NDP: `ping <gw>`, `ip neigh`.
- (3) Route lookup: `ip route get <B>`.
- (4) L3 reachability and path: `ping -c 3 <B>`, `mtr -n <B>`.
- (5) L4 port: `nc -zv <B> <port>`, or `traceroute -T -p <port>`.
- (6) Path MTU: `ping -M do -s 1472 <B>`, `tracepath -n <B>`.
- (7) L7 and TLS: `curl -v https://<B>/`.
- (8) Packet capture at both ends: `sudo tcpdump -ni any host <A>`.
</details>
