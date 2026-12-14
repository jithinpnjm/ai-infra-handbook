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

### 3. The handshake, data transfer and teardown

![Handshake](/img/tr/net-03/01-handshake.jpg)

*Figure 2.6.1. The three-way handshake, the four-step teardown and the states on each side.*

#### Why three messages

Three packets let each side prove it can both send and receive, and agree on its starting sequence number. They are `SYN x`, then `SYN y, ACK x+1`, then `ACK y+1`.

Here is the same exchange step by step.

1. The client sends SYN with its starting sequence number `x`.
2. The server answers with SYN-ACK. It carries its own starting number `y`, and it acknowledges `x+1`.
3. The client sends ACK for `y+1`. Both sides now move to `ESTABLISHED`, and data can flow.

#### The two queues on a listening socket

On Linux, `listen(fd, backlog)` creates two queues.

- The **SYN queue** holds half-open connections, the ones that got a SYN but have not finished the handshake. Its size is set by `tcp_max_syn_backlog`.
- The **accept queue** holds completed handshakes that are waiting for the application to call `accept()`. Its size is `min(backlog, net.core.somaxconn)`.

When the accept queue is full, the server drops the final ACK or ignores the SYN. The client believes it is connected, and it retransmits. You see latency spikes of 1, 3 and 7 seconds, while `ListenOverflows` and `ListenDrops` climb in `nstat`.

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

### 4. Reliability: ACKs, retransmission and the RTO

TCP counts bytes, not packets. Receivers send cumulative ACKs, and senders retransmit anything that is not acknowledged in time. Two events trigger a retransmission.

#### RTO (retransmission timeout)

The sender starts a timer for each segment. If no ACK arrives before the timer ends, the sender retransmits, and it doubles the RTO each time (exponential backoff). The sender keeps trying up to `tcp_retries2` (default 15, about 15 minutes) before it declares the connection dead.

`RTO = SRTT + 4 × RTTVAR`. Linux clamps the result to a minimum of 200 ms (`TCP_RTO_MIN`) and a maximum of 120 s.

An RTO is the expensive loss signal. It means the pipe has gone quiet. TCP collapses `cwnd` to one segment (or to the initial window) and restarts slow start. Rising `TCPTimeouts` in `nstat` means you are paying that cost.

### 5. Flow control: the sliding window

![Flow and congestion control](/img/tr/net-03/03-flow-congestion.jpg)

*Figure 2.6.3. Receive window, congestion window and how to inspect them.*

The receiver advertises `rwnd`, which is how many more bytes it can buffer. The sender may have at most the smaller of `rwnd` and `cwnd` in flight. In flight means sent but not yet acknowledged. The congestion window `cwnd` is explained in the congestion section below. As ACKs arrive, the window slides forward. This keeps many segments on the wire, instead of one at a time.

Worked example. The receiver advertises 20 bytes. The sender sends bytes 1 to 10. The receiver acknowledges 10 and advertises 30, so the sender may send up to byte 40, and it sends 11 to 15. The receiver acknowledges 15 and advertises 40, and so on. Acknowledging byte N acknowledges everything before it. If the receiver acknowledges only 30 after bytes 16 to 35 were sent, the sender knows that bytes from 30 onward are missing, and it resends them.

If the receiving application reads slowly, its buffer fills. The window shrinks to zero, and the sender sends periodic window probes until space opens. In `ss`, look at `rcv_space` and `Recv-Q`. In Wireshark, a zero window means the receiving application is the bottleneck, not the network.

### 6. Congestion control

Flow control protects the receiver, but the network can be the bottleneck too. Without a throttle, many senders overload shared links together. This is called congestion collapse, and it was observed in 1986. Van Jacobson's answer, from 1988, is that each sender keeps a congestion window, `cwnd`. The sender probes for spare capacity, and it backs off when it infers congestion. The usable window is the smaller of `cwnd`, which is private to the sender, and `rwnd`, which is in the header. A fresh connection feels slow because of slow start.

Key variables are `cwnd`, `ssthresh` (the slow-start threshold), `rwnd`, and the initial window IW10. Modern Linux starts with 10 segments, and `initcwnd` can change that per route.

#### Slow start

Slow start is not slow. The window doubles each RTT, because one MSS is added per ACK. It grows from IW up to `ssthresh`. Short flows, such as a small HTTP response or an RPC, finish inside slow start and never reach line rate. So the initial window and the RTT decide how long they take. That is why IW10 matters, and why tricks that skip handshakes (QUIC, TLS 1.3 0-RTT and connection reuse) help.

#### Congestion avoidance

Congestion avoidance takes over at `ssthresh`. The window grows by one segment per RTT, which is additive increase. On loss it is cut, which is multiplicative decrease. Together this is **AIMD**. It is proven to converge to a fair share among competing flows.

#### Incast

AI collectives send synchronized bursts from many senders to one receiver. Those bursts overflow shallow switch buffers. One drop can trigger a 200 ms RTO, and that can stall a whole all-reduce. Mitigations are DCTCP with ECN, a lower minimum RTO with `ip route ... rto_min`, larger switch buffers, or keeping the collective path off TCP entirely. The last option uses RDMA, PFC, ECN and adaptive routing.

```bash
sysctl net.ipv4.tcp_congestion_control net.ipv4.tcp_available_congestion_control
sudo modprobe tcp_bbr ; sudo sysctl -w net.ipv4.tcp_congestion_control=bbr net.core.default_qdisc=fq
ss -ti dst 10.0.0.5                # per-connection: cwnd, ssthresh, rtt, rttvar, retrans, delivery_rate, pacing_rate, bytes_acked
ip route change 10.0.0.0/24 dev eth0 initcwnd 20 rto_min 20ms     # per-route tuning (use with care)
```

In `ss -ti`, the `cwnd` and `retrans` fields tell you which regime the connection is in. A small `cwnd` with rising `retrans` means loss or congestion. A large `cwnd` with no retransmits means the limit is somewhere else.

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
<summary>9. What is the difference between `rwnd` and `cwnd`, and what does a "Zero Window" in `tcpdump` / Wireshark mean?</summary>

`rwnd` is the receive window the receiver puts in every header (free bytes in its buffer): flow control. `cwnd` is the sender's private congestion window estimating what the path can hold: congestion control. At most `min(cwnd, rwnd)` bytes are in flight. A zero window (`win 0`) means the receiving application is not reading fast enough and its buffer is full, so look at the receiving application first.
</details>

<details>
<summary>17. How do you read `ss -ti` output to determine whether a slow TCP connection is limited by the network, the receiver, the send buffer, or the application?</summary>

Run `ss -ti dst <peer>`. `cwnd_limited` with a small `cwnd` and rising `retrans:cur/total` means network loss or congestion. `rwnd_limited` with a small peer window (or `win 0` in `tcpdump`) means a slow receiving application or small receiver `tcp_rmem`. `sndbuf_limited` with a full local `Send-Q` means the sender's buffer (`tcp_wmem`). `app_limited` with an empty `Send-Q` means the sending application is not producing bytes fast enough.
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

### 4. traceroute, tracepath and mtr

![ping traceroute mtr](/img/tr/net-03/05-ping-mtr.jpg)

*Figure 2.7.1. How ping, traceroute and mtr work and how to read them.*

In simple words, these tools draw the path from your host to a destination, one router at a time. They also show where the packets are lost or slowed.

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
<summary>10. Why does a successful `ping` not prove an application can connect, and why does a failed `ping` not prove a host is down?</summary>

Many firewalls drop ICMP Echo (`Type 8`) while allowing TCP/443, so ping can fail while the service is healthy. Conversely the kernel answers Echo in the interrupt handler, so ping succeeds even when the daemon has crashed, a firewall blocks the TCP port, or an MTU black hole drops `1500`-byte TCP segments while passing `84`-byte pings. Test the real protocol and port with `nc -zv` or `curl -v`, and the full MTU with `ping -M do -s 1472`.
</details>

<details>
<summary>12. In `mtr` or `traceroute`, how do you distinguish harmless control-plane ICMP rate limiting from genuine packet loss?</summary>

Routers forward transit traffic in the ASIC data plane with priority, but strictly rate-limit or deprioritise the ICMP Time Exceeded packets their CPU generates. If hop 3 shows **`50%` loss** (or `* * *`, or high latency) while hop 4 and every later hop show `0%` loss and normal latency, it is control-plane rate limiting at hop 3 only. Genuine forwarding loss starts at hop `N` and **persists through every later hop** to the destination.
</details>

<details>
<summary>15. Explain how Path MTU Discovery (`PMTUD`, RFC 1191 / RFC 8201) works and what causes a PMTU black hole.</summary>

The sender sets `DF = 1`. A router whose egress link has a smaller MTU (say `1400`) drops the oversized packet and returns **ICMP Type 3 Code 4 (`Fragmentation Needed`)** or **ICMPv6 Type 2 `Packet Too Big`** carrying the next-hop MTU. The sender caches it (visible in `ip route get`) and re-segments. If a firewall blocks that ICMP message, the sender keeps retransmitting full-size packets that are dropped: a **PMTU black hole**.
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
