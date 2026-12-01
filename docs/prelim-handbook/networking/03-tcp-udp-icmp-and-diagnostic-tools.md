---
id: "ph-net-03"
title: "TCP, UDP, ICMP, MTU and the diagnostic tools"
sidebar_label: "3. TCP, UDP, ICMP, tools"
sidebar_position: 3
description: "TCP handshake, windows and congestion control, UDP, ICMP, ping, traceroute and mtr, and MTU problems."
---

# TCP, UDP, ICMP, MTU and the diagnostic tools

## 2.6 TCP in depth: handshake, windows, congestion control, tuning and troubleshooting

### 1. What a transport protocol must solve

![TCP: what it solves, header and handshake](/img/linux-prelims/63a-tcp-header-handshake.jpg)

*Figure: What TCP solves, its header and options, and the handshake, data and teardown.*

Packets cross the network with no promises: they can be dropped, duplicated, reordered, corrupted or delayed. Applications want a simple pipe between two processes, and the transport layer closes that gap to varying degrees.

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

**Marshaling** turns a data structure into bytes that can travel and be rebuilt. There are three families. Fixed-length fields are cheap to parse but inflexible (the base IP and TCP headers). Type-length-value (TLV) is self-describing and extensible, read with a length-bounded loop (TCP options, BGP attributes, LLDP, tunnel headers). Shared dictionaries let both sides agree on a schema in advance (protobuf with gRPC, ASN.1, YANG). A packet capture is marshaled data, and the dissector is the part of the tool that knows the grammar.

**Detection versus correction.** Detection is cheap (parity, checksums, CRCs). Correction is either ARQ (ask for a resend: adds latency, needs buffers and timers) or FEC (send redundancy up front: constant overhead, no round trip). Links use strong CRCs such as Ethernet's 32-bit FCS, and TCP/UDP use a weak checksum as an end-to-end safety net against bugs in routers, NICs and offload engines.

Checksums can be offloaded to NICs, so `tcpdump` on the sending host sometimes shows `bad cksum`: the capture happens before the NIC fills in the checksum. That is not corruption.

**Ports** are 16-bit numbers that let many applications share one host address. A TCP connection is identified by its **4-tuple**: source IP, source port, destination IP, destination port. Well-known ports are 0 to 1023 (SSH 22, DNS 53, HTTP 80, HTTPS 443, Kubernetes API 6443), registered ports 1024 to 49151, and ephemeral ports are chosen by clients (Linux default 32768 to 60999, `net.ipv4.ip_local_port_range`).

A server can hold a huge number of connections on one port because each has its own 4-tuple. Exhaustion happens on the client side: one source address to one destination address and port varies only the source port, leaving about 28k ports, and `TIME_WAIT` drains them too (section 4).

**Delivery models:** unicast (one-to-one), multicast (one-to-group, IGMP/MLD), broadcast (IPv4 only, local network) and anycast (same address announced from several places, routing delivers to the nearest: DNS roots, CDNs, VIPs). Anycast TCP has one catch: if a route changes mid-connection, packets can reach a different instance, so services need little state or consistent hashing.

**Flow control protects the receiver, congestion control protects the network.** TCP implements both, and the sender never has more in flight than the smaller of the two windows. When a flow is slow, first ask whether the receiver or the network is the limit, because the fix differs.

### 3. The TCP header and options

The **sequence number** is the byte offset of the first payload byte in this direction's stream (SYN and FIN each use one). The **acknowledgement number** is the next byte the receiver expects: a cumulative ACK meaning "I have everything before this byte."

Flags: `SYN` opens, `ACK` means the ack field is valid (set on every segment except the first SYN), `FIN` says the sender is finished, `RST` aborts, `PSH` asks for data to be passed to the application now, `URG` is obsolete, `ECE` and `CWR` carry ECN signals.

The window field gives the receive window in bytes. **Options** are TLV fields agreed during the handshake:

- **MSS** (maximum segment size) is MTU minus 40 for IPv4 or minus 60 for IPv6: 1460 on a 1500 MTU, 8960 on a 9000 MTU.
- **Window scale** shifts the window by 0 to 14 bits, allowing windows up to about 1 GiB.
- **SACK-permitted** and SACK blocks support selective acknowledgements.
- **Timestamps** measure RTT and give PAWS protection against wrapped sequence numbers.
- TCP Fast Open.

Options can only be negotiated on the SYN. A middlebox that strips them cripples every connection through it, a classic cause of "slow only through the firewall" tickets. When you capture a SYN, read the options first.

TCP is a byte stream with no message boundaries: one `send(100)` can arrive as two `recv`s of 50 bytes, and two sends can merge. The application must frame its own messages (length prefix or delimiter).

### 4. The handshake, data transfer and teardown

Three packets let each side prove it can both send and receive and agree on its starting sequence number: `SYN x`, then `SYN y, ACK x+1`, then `ACK y+1`. Initial sequence numbers (ISNs) are unpredictable (RFC 6528: a hash of the 4-tuple plus a secret), which stops off-path attackers from forging connections or injecting data, and stops stale segments from an older connection on the same 4-tuple from being accepted.

On Linux, `listen(fd, backlog)` creates two queues. The **SYN queue** holds half-open connections (`tcp_max_syn_backlog`). The **accept queue** holds completed handshakes waiting for `accept()`, sized `min(backlog, net.core.somaxconn)`. When the accept queue is full, the server drops the final ACK or ignores the SYN, the client believes it is connected and retransmits, and you see latency spikes of 1, 3 and 7 seconds while `ListenOverflows` and `ListenDrops` climb in `nstat`.

A SYN flood or burst can fill the SYN queue. **SYN cookies** (`net.ipv4.tcp_syncookies=1`) encode the connection state in the SYN-ACK's sequence number so no queue entry is needed, at the cost of losing some options. To tune the accept side, raise `somaxconn` (4096 or more), set the application's backlog (nginx `listen ... backlog=`; Go's `net.Listen` uses `somaxconn`), and fix any slow `accept()` loop, because that is what fills the queue.

| What the client sees | Meaning |
|---|---|
| `Connection refused` (ECONNREFUSED) | A RST came back: host reachable, nobody listening on that port (or a firewall using `reject --tcp-reset`) |
| `Connection timed out` (ETIMEDOUT) | No reply to SYNs (retried with backoff, `tcp_syn_retries`=6, about 127 s): dropped by a firewall/security group, wrong route, host down |
| `No route to host` / `Network is unreachable` | ICMP unreachable from a router, or no local route (chapter 2.5) |
| `Connection reset by peer` | RST on an established connection: peer crashed, app closed with unread data, firewall/NAT state expired, load balancer idle timeout |

A refusal means the host answered, so look at the listener. A timeout means the SYNs got no reply, so look at the route and firewall.

**Closing** happens one direction at a time (`shutdown(SHUT_WR)` sends a FIN but the side can still read). The active closer waits in `TIME_WAIT` for 2×MSL (60 seconds on Linux, hard-coded) to absorb delayed duplicates and to resend its last ACK if the peer's FIN arrives again. `TIME_WAIT` is normal, and a problem only for a client making many short connections to one destination (port exhaustion) or clients behind NAT.

`CLOSE_WAIT` piling up on a server is a bug in your application: the peer closed but your code never called `close()`. A `RST` ends the connection at once and discards unsent data.

#### TCP states in the field

Count sockets with `ss -tan state <state>`. Many in `SYN-SENT` means you cannot reach the remote service. Many in `SYN-RECV` means a SYN flood or slow handshake. Many in `CLOSE-WAIT` means an application leak (look at the code before any kernel setting). Many in `FIN-WAIT-2` means the remote side is not closing its end. Many in `TIME-WAIT` is normal churn.

#### Ports, connections and netstat

```
$ netstat -nt
Active Internet connections (w/o servers)
Proto Recv-Q Send-Q Local Address Foreign Address State
tcp 0 0 10.23.2.4:47626 10.194.79.125:5222 ESTABLISHED
tcp 0 0 10.23.2.4:41475 172.19.52.144:6667 ESTABLISHED
tcp 0 0 10.23.2.4:57132 192.168.231.135:22 ESTABLISHED
```

`-n` skips name lookups and `-t` limits output to TCP. The port numbers show who started each connection: the client picks an unused ephemeral port and connects to a well-known server port. In the first line, local port `47626` looks dynamic and remote `5222` is a known service, so this machine is the client. If the local port is well known, a remote host probably started the connection. `netstat -ntl` lists listeners: `0.0.0.0` accepts on every interface, `127.0.0.53` only locally (systemd-resolved). Use `lsof` to find the process that owns a port.

To the program, a TCP connection looks like a file with incoming and outgoing streams, while TCP splits the outgoing stream into packets, reassembles incoming ones in order, and detects and repairs loss. Most of this lives in the kernel.

### 5. Reliability: ACKs, retransmission and the RTO

![TCP reliability and flow control](/img/linux-prelims/63b-tcp-reliability-flow.jpg)

*Figure: ACKs, retransmission, RTO, and the sliding window.*

TCP counts bytes, not packets. Receivers send cumulative ACKs, and senders retransmit anything not acknowledged in time. Two events trigger a retransmission.

**RTO (retransmission timeout).** The sender starts a timer per segment. If no ACK arrives, it retransmits and doubles the RTO (exponential backoff), up to `tcp_retries2` (default 15, about 15 minutes) before declaring the connection dead. `RTO = SRTT + 4 × RTTVAR`, with a Linux minimum of 200 ms (`TCP_RTO_MIN`) and maximum of 120 s. An RTO is the expensive loss signal: the pipe has gone quiet, so TCP collapses `cwnd` to one segment (or the initial window) and restarts slow start. Rising `TCPTimeouts` in `nstat` means you are paying that cost.

**Fast retransmit** is much cheaper. When the receiver gets segments beyond a gap, it repeats the ACK for the last in-order byte (a duplicate ACK). After three duplicate ACKs the sender retransmits at once and enters fast recovery: it halves the window and keeps the pipe full instead of restarting slow start.

Linux uses **RACK-TLP**: RACK detects loss by time rather than packet count, and TLP (tail loss probe) resends the last segment after about 2 RTT, avoiding a full RTO when the tail of a burst is lost.

**SACK** (RFC 2018) tells the sender exactly what arrived above the gap, so it retransmits only the missing pieces instead of a go-back-N style resend. Keep it on (`net.ipv4.tcp_sack=1`, the default). **Timestamps** (`tcp_timestamps=1`) give an RTT sample on every ACK at 12 bytes per segment.

**Nagle versus delayed ACK.** Receivers acknowledge every second full segment or wait up to 40 ms on Linux (`quickack` modes override). Nagle holds small writes until earlier data is acknowledged. Together they stall: Nagle waits for an ACK and delayed ACK waits to send one, adding about 40 ms to small request-response exchanges that write twice then read, a notorious latency bug in RPC protocols. Fixes: set `TCP_NODELAY` in latency-sensitive services (gRPC, Redis clients and NCCL's sockets do), coalesce writes with `writev`, `MSG_MORE` or `TCP_CORK`, and use `TCP_QUICKACK` where needed.

**Reordering looks like loss.** Parallel paths, multi-queue NICs and ECMP flaps deliver packets out of order, producing duplicate ACKs that cause spurious retransmits. Linux adapts its reordering threshold, but heavy reordering still lowers throughput. Check `nstat | grep -i reorder` and `TcpExtTCPSACKReorder` before assuming loss.

### 6. Flow control: the sliding window

The receiver advertises `rwnd`, how many more bytes it can buffer. The sender may have at most the smaller of `rwnd` and `cwnd` (congestion window, section 7) in flight, meaning sent but not yet acknowledged. As ACKs arrive the window slides forward, keeping many segments on the wire instead of one at a time.

Worked example: the receiver advertises 20 bytes. The sender sends bytes 1 to 10, the receiver acknowledges 10 and advertises 30, so the sender may send up to byte 40 and sends 11 to 15. The receiver acknowledges 15 and advertises 40, and so on. Acknowledging byte N acknowledges everything before it. If the receiver acknowledges only 30 after bytes 16 to 35 were sent, the sender knows bytes from 30 onward are missing and resends them.

If the receiving application reads slowly, its buffer fills, the window shrinks to zero, and the sender sends periodic window probes until space opens. In `ss` look at `rcv_space` and `Recv-Q`. In Wireshark, a zero window means the receiving application is the bottleneck, not the network.

The window field is 16 bits (65,535 bytes), too small for modern paths, so **window scale** multiplies it by 2^shift, negotiated only in the SYN. A 100 Gb/s link with 1 ms RTT has a bandwidth-delay product of 12.5 MB and needs a shift of at least 8. Keep `tcp_window_scaling=1` and watch for middleboxes that strip the option.

#### Bandwidth-delay product and buffers

A network path is a pipe: bandwidth is the flow rate and RTT is the travel time there and back. Maximum throughput of one connection is about `window / RTT`, and to fill a path the window must be at least the **BDP** (bandwidth × RTT).

| Path | Bandwidth | RTT | BDP |
|---|---|---|---|
| Same rack | 100 Gb/s | 20 µs | 250 KB |
| Same DC | 100 Gb/s | 100 µs | 1.25 MB |
| Metro | 10 Gb/s | 2 ms | 2.5 MB |
| Cross-continent | 10 Gb/s | 70 ms | 87.5 MB |
| Intercontinental | 10 Gb/s | 180 ms | 225 MB |

This explains most slow cross-region copies: a 4 MB window over 70 ms RTT tops out at about 457 Mb/s on a 10 Gb/s link, however fast the NIC. That is why `rclone`, `aws s3 cp` and `gsutil` open many parallel connections.

Socket buffers hold unacknowledged data on the send side and unread data on the receive side, and Linux autotunes both within limits:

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

Setting `SO_RCVBUF` in an application disables autotuning for that socket, almost always a mistake. Huge buffers on short-RTT paths only add memory pressure and queueing delay (bufferbloat), and a 128 MB buffer on thousands of connections exhausts RAM (`tcp_mem` guards against that). Size buffers from the BDP of the paths you use and leave autotuning on.

### 7. Congestion control

![TCP congestion control, tuning and ss -ti](/img/linux-prelims/63c-tcp-congestion-tuning.jpg)

*Figure: Congestion control, Linux tuning knobs and reading TCP with ss.*

Flow control protects the receiver, but the network can be the bottleneck too. Without a throttle, many senders overload shared links together (congestion collapse, observed in 1986). Van Jacobson's 1988 answer is that each sender keeps a congestion window, `cwnd`, probes for spare capacity, and backs off when it infers congestion. The usable window is the smaller of `cwnd` (private to the sender) and `rwnd` (in the header). A fresh connection feels slow because of slow start.

Key variables: `cwnd`, `ssthresh` (slow-start threshold), `rwnd`, and the initial window IW10 (10 segments on modern Linux, settable per route with `initcwnd`).

**Slow start** is not slow: the window doubles each RTT (one MSS added per ACK), from IW up to `ssthresh`. Short flows such as a small HTTP response or RPC finish inside slow start and never reach line rate, so the initial window and RTT decide completion time. That is why IW10 matters, and why handshake-skipping tricks (QUIC, TLS 1.3 0-RTT, connection reuse) help.

**Congestion avoidance** takes over at `ssthresh`: the window grows by one segment per RTT (additive increase), and on loss it is cut (multiplicative decrease). Together this is **AIMD**, proven to converge to a fair share among competing flows.

**Tahoe and Reno.** On any loss, Tahoe sets `ssthresh = cwnd/2` and `cwnd = IW`, restarting slow start. Reno handles duplicate-ACK loss by halving `cwnd` and staying in congestion avoidance (fast recovery), and only an RTO sends it back to slow start. NewReno and SACK-based recovery handle several losses in one window.

**CUBIC** has been the Linux default for years. Its window grows as a cubic function of the time since the last loss: it climbs quickly back toward the previous maximum `W_max`, flattens near it in case the limit is still there, then probes beyond. Growth depends on elapsed time, not RTT, so CUBIC fills high-BDP paths far faster than Reno (which can need hundreds of RTTs). After loss it cuts `cwnd` by β=0.7.

**BBR** (Google) is model-based rather than loss-based. It estimates the bottleneck bandwidth and minimum RTT, paces packets at the estimated rate, and keeps in-flight data near the BDP, so it avoids filling buffers (low latency) and does not treat random loss as congestion (good on Wi-Fi, satellite and long WAN). Caveats: BBRv1 can be unfair to loss-based flows and cause many retransmits on shallow-buffered paths (v2/v3 address some of this), and older kernels need the `fq` qdisc. It is common on edge and egress servers, rare inside a data-centre fabric.

**ECN** lets routers mark packets (CE bit) instead of dropping them when queues build. The receiver echoes it with `ECE` and the sender reduces `cwnd` without loss. Enable with `net.ipv4.tcp_ecn=1` (2 means reply to peers that request it). **DCTCP** scales back in proportion to the fraction of marked packets, keeping queueing delay low in data centres (needs ECN marking in switches). RoCE's DCQCN uses the same idea (chapter 2.19).

**Incast.** AI collectives send synchronized bursts from many senders to one receiver, overflowing shallow switch buffers. One drop can trigger a 200 ms RTO and stall a whole all-reduce. Mitigations: DCTCP with ECN, lower `tcp_rto_min` via `ip route ... rto_min`, larger switch buffers, or keeping the collective path off TCP entirely with RDMA, PFC, ECN and adaptive routing.

```bash
sysctl net.ipv4.tcp_congestion_control net.ipv4.tcp_available_congestion_control
sudo modprobe tcp_bbr ; sudo sysctl -w net.ipv4.tcp_congestion_control=bbr net.core.default_qdisc=fq
ss -ti dst 10.0.0.5                # per-connection: cwnd, ssthresh, rtt, rttvar, retrans, delivery_rate, pacing_rate, bytes_acked
ip route change 10.0.0.0/24 dev eth0 initcwnd 20 rto_min 20ms     # per-route tuning (use with care)
```

In `ss -ti`, the `cwnd` and `retrans` fields tell you which regime the connection is in. Keep CUBIC unless you have measured a reason to change, and compare algorithms on the same path.

### 8. Linux tuning reference and what each knob is for

Use this table as a map of what each setting affects, not as a list to copy.

| Concern | Settings | Notes |
|---|---|---|
| Accept queue / connection bursts | `net.core.somaxconn`, application backlog, `net.ipv4.tcp_max_syn_backlog`, `tcp_syncookies` | Check `nstat` `ListenOverflows` |
| Ephemeral port exhaustion (client or NAT) | `net.ipv4.ip_local_port_range`, `tcp_tw_reuse=1`, connection pooling/keep-alive | `tcp_tw_reuse` safely allows reuse of TIME_WAIT for *outgoing* connections with timestamps; `tcp_tw_recycle` is removed and dangerous (broke NAT) |
| Buffers | `tcp_rmem`, `tcp_wmem`, `rmem_max`, `wmem_max`, `tcp_mem` | Section 6; leave autotuning on |
| Congestion control | `tcp_congestion_control`, `default_qdisc`, `tcp_ecn` | CUBIC default; BBR on WAN egress; DCTCP in controlled DC |
| Keepalives / dead peers | `tcp_keepalive_time` (7200 s), `_intvl` (75), `_probes` (9) | Dead-peer detection and keeping NAT/LB state alive; many LBs time out idle flows (e.g. 350 s on some clouds), so set app/`SO_KEEPALIVE` below that |
| Retries | `tcp_syn_retries`, `tcp_synack_retries`, `tcp_retries2`, `tcp_orphan_retries` | Lower for fast failover; defaults tuned for lossy WAN |
| FIN handling | `tcp_fin_timeout` (60) for orphaned FIN_WAIT_2 | Not the TIME_WAIT timer |
| Slow start after idle | `tcp_slow_start_after_idle=0` | Default 1 resets cwnd after idle; disable for long-lived bursty connections (gRPC, DB pools) |
| MTU probing | `tcp_mtu_probing=1` or 2 | Helps with PMTUD black holes (chapter 2.7) |
| Low-latency | `TCP_NODELAY`, `tcp_notsent_lowat`, busy polling (`net.core.busy_poll`) | App level |
| Offloads | `ethtool -k`: TSO/GSO/GRO/LRO, checksum offload | Disable only to debug; captures show "super-segments" up to 64 KB because of GRO/TSO |
| Conntrack (NAT/firewall hosts) | `nf_conntrack_max`, `nf_conntrack_tcp_timeout_established` | Table-full drops look like random TCP failures (chapter 2.23) |

Change one setting at a time, measure with a benchmark (chapter 1.25), persist in `/etc/sysctl.d/`, and write down why.

### 9. Reading TCP in practice

#### `ss`

`ss` asks the kernel directly. With `-ti` it shows the internals of each connection.

```bash
ss -tan                         # all TCP sockets, numeric
ss -tlnp                        # listeners with owning process
ss -tn state established '( dport = :443 or sport = :443 )'
ss -ti                          # internals: rtt:12.5/3 mss:1448 cwnd:10 ssthresh:7 bytes_sent bytes_retrans retrans:0/12 delivery_rate pacing_rate send rcv_space
ss -tm                          # memory: skmem (rb, tb, f, w, o, bl, d)
ss -s                           # socket summary by state
```

Patterns: a persistent non-zero `Send-Q` with growing `retrans` points to loss or a stalled receiver. A high `Recv-Q` on an established socket means the local application is not reading. A small `cwnd` with high `retrans` means congestion or loss. Newer output shows `rwnd_limited`, `sndbuf_limited` and `cwnd_limited`, which together with `rcv_space` tell you which limit constrains the flow.

#### `tcpdump`

```bash
sudo tcpdump -ni eth0 -c 20 'tcp port 443 and host 10.0.0.5'           # basic
sudo tcpdump -ni any 'tcp[tcpflags] & (tcp-syn|tcp-fin|tcp-rst) != 0'   # only connection events
sudo tcpdump -ni eth0 -w /tmp/c.pcap -s 128 'host 10.0.0.5'            # capture headers only to a file for Wireshark
sudo tcpdump -nr /tmp/c.pcap -tttt | head
```

One line reads: `IP 10.0.0.2.51234 > 10.0.0.5.443: Flags [S], seq 1000, win 64240, options [mss 1460,sackOK,TS val 1 ecr 0,nop,wscale 7], length 0`. Flags: `S` SYN, `.` ACK, `P` PSH, `F` FIN, `R` RST. A retransmitted segment shows the same sequence number twice. Watch duplicate ACKs, RSTs and a window shrinking to 0. A `[S]` with no `[S.]` reply means the SYN was blocked or dropped. Check that MSS and wscale appear in both SYNs, and add `-ttt` for time gaps.

In Wireshark, *Statistics → TCP Stream Graphs* gives time-sequence, throughput and RTT views, and *Expert Information* lists retransmissions, duplicate ACKs, zero windows and out-of-order segments.

#### `nstat` and `/proc/net/netstat`

Counters are cumulative, so what matters is how fast they climb while a job runs.

```bash
nstat -az | egrep 'TcpRetransSegs|TcpExtTCPLostRetransmit|TcpExtListenOverflows|TcpExtListenDrops|TcpExtTCPTimeouts|TcpExtTCPSynRetrans|TcpExtTCPBacklogDrop|TcpExtTCPRcvCollapsed|TcpExtTCPSACKReorder|TcpExtTCPSpuriousRTOs|TcpExtTCPAbortOn'
nstat -az | egrep 'TcpExtTCPFastRetrans|TcpExtTCPSlowStartRetrans|TcpExtTCPSynRetrans|TcpExtTW'
```

Rising `TCPTimeouts` means RTOs (bad). `ListenOverflows` means the accept queue overflowed. `TCPBacklogDrop` and `TCPRcvQDrop` point to receive-side overload. `TCPAbortOnTimeout` and `OnData` explain resets.

#### A diagnostic flow

Start with whether the connection succeeds and follow the matching branch. Each branch names the first place to look, so you do not tune buffers when the real problem is a closed port.

### 13. Common mistakes

- Blaming the network first. When `ss -ti` shows the flow is limited by the receiver, the application or the buffer, the network is not the problem.
- Setting `SO_RCVBUF`/`SO_SNDBUF` explicitly (disables autotuning), oversized buffers on short paths, and sysctl lists copied from the internet (some include removed options such as `tcp_tw_recycle`).
- Treating `TIME_WAIT` as a leak and `CLOSE_WAIT` as normal, which is backwards.
- Ignoring idle timeouts on NATs, load balancers and firewalls (silent resets without keepalives), disabling SACK, timestamps or window scaling, and running through middleboxes that strip options.
- Splitting a small message into several writes (Nagle plus delayed ACK stall).
- Trusting captures on a host: bad checksum warnings are offload artefacts and 64 KB "packets" come from GRO/TSO. One RTO is 200 ms or more, thousands of times a typical datacenter RTT.

### 14. Interview angles

- "Walk through what happens from `connect()` to the first byte of data, at packet level." (SYN, SYN-ACK, ACK, the queues, ISNs, options.)
- "A service times out only under load, and some connections take exactly 1 or 3 seconds. What is it?" (SYN and accept queue overflow, SYN retransmit timers.)
- "What is the difference between flow control and congestion control?"
- "Throughput over a 10 Gb/s, 80 ms path is 400 Mb/s. Why, and how do you fix it?" (Window and BDP, buffers, parallel streams, congestion control.)
- "Explain slow start, congestion avoidance, fast retransmit and what an RTO does to throughput."
- "CUBIC versus BBR: when would you choose each?"
- "What is `TIME_WAIT`, why does it exist and when is it a problem? What does `CLOSE_WAIT` indicate?"
- "Why does TCP struggle with incast, and what do AI clusters do about it?"
- "What does `ss -ti` tell you? Which fields matter?"
- "Why is QUIC built on UDP? What does it fix?"

### Checkpoint questions (20)

<details>
<summary>1. What six problems must a full-featured transport protocol solve, and which ones does UDP omit?</summary>

Marshaling (framing headers and options), error detection, error correction (ARQ retransmissions or FEC), multiplexing (ports), flow control (protects the receiver) and congestion control (protects the network), plus in-order delivery for TCP. UDP provides only multiplexing through 16-bit ports and an error-detection checksum. It leaves reliability, ordering, flow control and congestion control to the application, or to NIC hardware in RoCEv2.
</details>

<details>
<summary>2. Compare the three digital marshaling grammar families (from Computer Networking Problems and Solutions, chapter 2) and where they appear in networking.</summary>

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

### 1. UDP: the minimal transport

![UDP, ICMP and ping](/img/linux-prelims/63d-udp-icmp-ping.jpg)

*Figure: UDP as the minimal transport, ICMP as the error channel, and ping.*

For a short metrics datagram (the kind StatsD uses), a handshake would take longer than the message is worth. UDP (RFC 768) adds only two things to IP: ports and an optional checksum. A **datagram** is one self-contained message that travels alone.

```text
 0      7 8     15 16    23 24    31
+--------+--------+--------+--------+
| Source port     | Destination port|
+--------+--------+--------+--------+
| Length          | Checksum        |
+--------+--------+--------+--------+
| data ...
```

The header is 8 bytes. There is no connection, ordering, retransmission, or flow or congestion control. Each datagram arrives whole or not at all, and one `recvfrom` returns exactly one datagram, so message boundaries survive (TCP's byte stream does not keep them). The checksum covers the header, data and an IP pseudo-header: optional in IPv4 (0 means none), mandatory in IPv6.

Datagrams up to 65,507 bytes are possible, but anything above the path MTU is fragmented at IP, and one lost fragment loses the whole datagram. Well-behaved UDP applications keep datagrams under the MTU (DNS used 512 bytes historically, EDNS(0) negotiates larger, QUIC aims for 1200 or more).

**When to pick UDP.** Small request and response traffic (DNS, NTP, DHCP, SNMP, syslog), latency-critical real-time media (RTP, where a late packet is useless), multicast and broadcast discovery, and carriers for protocols that bring their own reliability and congestion control: QUIC, RoCE v2 (reliability in the NIC), WireGuard, VXLAN and Geneve tunnels, game networking, StatsD. The catch is that the application must supply retries, timeouts, sequence numbers, rate limiting and congestion control, or pick a protocol like QUIC that did. Unbounded UDP senders can overwhelm a network, which is why some operators rate-limit UDP.

**The kernel can drop UDP datagrams silently.** When a socket's receive buffer overflows, datagrams are discarded: see `netstat -su` (`receive buffer errors`) or `nstat` (`UdpRcvbufErrors`). The fix is raising `net.core.rmem_max` and setting `SO_RCVBUF`. Inspect with `ss -u -a -m`.

UDP has no "connection refused" of its own: a datagram to a closed port gets an ICMP port unreachable, and only a *connected* UDP socket reports it as `ECONNREFUSED`. Firewalls and NATs track UDP flows by timeout (typically 30 to 180 seconds), so long-idle sessions (VPNs, QUIC) need keepalives.

```bash
nc -u -l 5000                         # UDP listener
echo hi | nc -u 10.0.0.5 5000         # send a datagram
ss -uanp                              # UDP sockets
nstat -az | egrep 'Udp(InErrors|NoPorts|RcvbufErrors|SndbufErrors)'
iperf3 -s ; iperf3 -c 10.0.0.5 -u -b 1G -l 1400 -t 10     # UDP throughput, loss %, jitter
```

`iperf3 -u` reports loss and jitter (variation in delay between packets) at the receiver. Run it at the rate your application really uses. 0% loss in a lab but more than 1% in production usually points at a policer, a shallow buffer or an unexpected bottleneck link.

### 2. ICMP: the network layer's error and diagnostic channel

ICMP (RFC 792; ICMPv6 RFC 4443) rides directly on IP (protocol 1; ICMPv6 uses next-header 58). It reports errors about *other* packets and carries diagnostic queries. Each message has a type and code, and errors quote the start of the offending packet so the sender can match it to a flow. A request to "block all ICMP" needs this context first.

| IPv4 type | Meaning | Notes |
|---|---|---|
| 0 | Echo reply | `ping` response |
| 3 | Destination unreachable | Codes: 0 net, 1 host, 2 protocol, 3 **port**, **4 fragmentation needed and DF set** (PMTUD), 9/10/13 administratively prohibited |
| 5 | Redirect | Disable in production (chapter 2.5) |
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

Type 3 code 4 is what makes Path MTU Discovery work. **Never block:** in IPv4, type 3 code 4 (and type 11 and type 3 generally); in IPv6, types 1, 2, 3 and 4 and all neighbour discovery (133 to 137). Block these and you get no addresses, no neighbours and no PMTUD. Blanket "drop all ICMP" policies are a recurring cause of mysterious large-transfer hangs. Rate-limiting ICMP and blocking echo from outside is fine.

Hosts and routers rate-limit ICMP generation (`net.ipv4.icmp_ratelimit`, `icmp_ratemask`), and routers deprioritise ICMP handled on the control plane. So a traceroute hop showing `* * *`, or high latency at one hop with normal latency after it, is usually control-plane rate limiting, not a real problem.

### 3. ping

`ping` sends ICMP echo requests (type 8) and reports replies (type 0). It tells you whether the target is reachable, the round-trip time, and packet loss.

```bash
ping -c 4 10.0.0.5                       # 4 probes
ping -c 100 -i 0.2 host                  # faster interval (root may use smaller); summarises min/avg/max/mdev
ping -s 1472 -M do 10.0.0.5              # payload 1472 + 8 ICMP + 20 IP = 1500; -M do sets DF: MTU test
ping -I eth1 10.0.0.5                    # force source interface/address (-I 10.0.0.45)
ping -6 2001:db8::5 ; ping -6 -I eth0 fe80::1     # IPv6, link-local needs the interface
ping -f -c 100000 host                   # flood (root, lab only)
ping -D -O 10.0.0.5                      # timestamps; report outstanding replies
```

A reply line looks like `64 bytes from 10.0.0.5: icmp_seq=1 ttl=62 time=0.31 ms`. The TTL shows roughly how many hops away the target is: Linux starts at 64, Windows 128, network gear 255, so 62 from a Linux host is 2 routers. `mdev` hints at queueing. The first line of output (`56(84) bytes of data`) means 56 bytes of data, 84 with headers. Watch sequence numbers: a gap (2 then 4) means a request or reply went missing, and since `ping` sends one per second there should be no reordering. On a wired LAN expect no loss and very low RTT. Some internet hosts disable echo replies, so a site can load while `ping` gets no answer. Use `-4` or `-6` to force a family.

When `ping` fails, the message says where to look. `Destination Host Unreachable` from **your own address** means ARP or NDP failed on the local subnet. The same message from a **router's address** means that router had no route. `Destination Net Unreachable` and `Packet filtered` point to routing or a filter. `Request timeout` (or nothing) means a silent drop somewhere. The source of the message matters as much as the message.

Limits: ICMP may get low priority, be blocked, be rate limited, or hash to different ECMP paths, so a successful ping does not prove an application can connect (test the port with `nc -zv host 443` or `curl -v`), and a failed ping does not prove the host is down.

On a cluster: sweep nodes with `fping -a -g 10.0.0.0/24` or `fping -f hosts`, prove each rail with `ping -c 3 <peer rail IP> -I <rail NIC>`, and verify 9000-byte jumbo paths end to end with `ping -M do -s 8972 <peer>`.

### 4. traceroute, tracepath and mtr

![traceroute, mtr and Path MTU Discovery](/img/linux-prelims/63e-traceroute-mtu.jpg)

*Figure: Path discovery tools and MTU, MSS, fragmentation and PMTUD.*

`traceroute` finds the path one router at a time by sending probes with an increasing TTL (IPv4) or hop limit (IPv6). Each router that decrements TTL to 0 returns ICMP time exceeded (type 11), revealing its address. The destination answers differently per probe type: ICMP port unreachable for UDP probes, echo reply for ICMP probes, SYN-ACK or RST for TCP probes. The diagram shows three probes, one TTL at a time.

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

Reading the output:

- `* * *` at one hop only means that router does not send (or rate-limits) TTL-exceeded replies. It is harmless if later hops respond.
- High latency or loss at one hop with clean later hops is control-plane deprioritisation. Only latency or loss that **persists all the way to the destination** is real: loss starting at hop N and continuing at every later hop sits at or after hop N.
- Traceroute shows only the forward path, and the RTT includes the return path, which can differ. For serious analysis run `mtr` from both ends.
- ECMP and load balancers make probes take different paths, so you see inconsistent hops. Flow-aware tools keep the 5-tuple constant: `paris-traceroute`, `dublin-traceroute`, or `mtr` with fixed ports.
- MPLS and tunnels can hide hops when TTL is not propagated, and cloud networks often hide intermediate hops entirely (a VPC trace may show only first and last).
- Probes are small (about 60 bytes), so problems affecting only large packets (MTU) will not show. Use `tracepath` or `ping -M do -s`.

### 5. MTU, MSS, fragmentation and Path MTU Discovery

When a big transfer stalls while small requests work, suspect a size limit on the path. **MTU** is the largest IP packet a link carries: Ethernet's default is 1500, jumbo frames 9000 (switches often run 9216 to leave room for headers). **MSS** is the largest TCP payload per segment, negotiated from the MTU: 1500 − 20 (IP) − 20 (TCP) = 1460 on IPv4, 1440 on IPv6, and 12 bytes less with timestamps.

When a packet is larger than the next link's MTU, an IPv4 router with DF clear splits it into fragments that the destination reassembles. One lost fragment loses the whole packet, and fragments cause trouble with firewalls, NAT and ECMP because later fragments carry no ports. IPv6 routers never fragment, only the source can (fragment extension header).

**Path MTU Discovery (PMTUD, RFC 1191/8201)** avoids fragmentation: the sender sets DF, and a router that cannot forward replies with ICMP "fragmentation needed" (IPv4 type 3 code 4) carrying the next-hop MTU, or ICMPv6 Packet Too Big. The sender lowers and caches its path MTU per destination (`ip route get` shows `cache expires ... mtu 1400`) and re-segments. TCP also limits segment size through MSS negotiation at connect time.

In the diagram, a 1500-byte DF packet meets a 1400-byte link. The router discards it and sends "too big, limit 1400", the sender remembers 1400 and resends in smaller pieces. The cost is one lost packet and one round trip.

#### The PMTU black hole

If the ICMP error is blocked, the sender never learns the limit. The TCP handshake succeeds (tiny packets) and small requests pass, but any packet above the path MTU is dropped silently and retransmitted forever, so large transfers hang. Symptoms: `ssh` connects but hangs after `SSH2_MSG_KEXINIT`, `curl https://...` hangs after `Connected`, TLS handshakes with big certificates hang, a website loads partly, `git clone` stalls, and a small `ping` works while `ping -s 1472 -M do` fails.

Black holes show up in VPNs, GRE, IPsec and WireGuard tunnels, VXLAN and Geneve overlays (Kubernetes CNIs), cloud interconnects (GCP default VPC MTU 1460), PPPoE links and any firewall that drops ICMP. To detect one, step down through sizes to find the largest that passes:

```bash
ping -M do -s 1472 host && echo ok              # step down: 1472, 1452, 1432, 1400 ... find the largest that passes
tracepath -n host                                # shows pmtu changes per hop
ip route get host                                # cached PMTU if learned
tcpdump -ni any 'icmp[icmptype]==3 and icmp[icmpcode]==4'    # are "need frag" messages arriving?
sysctl net.ipv4.tcp_mtu_probing                  # 0 off, 1 on after black hole detected, 2 always
```

Fix in this order of preference:

1. Make MTUs consistent end to end (same MTU on all hops of a segment, overlay MTU = underlay MTU minus encapsulation overhead).
2. Allow ICMP type 3 code 4 and ICMPv6 type 2 through every firewall.
3. Clamp MSS at the tunnel or NAT gateway: `iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu`, or nftables `tcp option maxseg size set rt mtu`.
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

Verify with `ip -d link show` and `ping -M do`. Kubernetes CNIs (Calico VXLAN or IPIP, Flannel, Cilium) set the pod MTU from the underlay and overlay, and a mismatch is a top cause of "services work for tiny requests only" (chapter 2.25 and Part 5). GCP VPC defaults to MTU 1460 (configurable up to 8896); AWS supports 9001 inside a VPC but only 1500 across the Internet and many inter-region and VPN paths, so validate jumbo-frame designs path by path.

### 6. More tools

![Diagnostic tools and a layered reachability checklist](/img/linux-prelims/63f-diag-toolkit-checklist.jpg)

*Figure: More diagnostic tools and the layered reachability checklist.*

When `ping` and `traceroute` are blocked, probe TCP and ports directly:

```bash
sudo hping3 -S -p 443 -c 5 host                 # TCP SYN probes, shows RTT and flags, bypasses ICMP blocks
sudo nping --tcp -p 443 --flags syn host         # nmap's packet crafter
nc -zv host 22 443 ; nc -zvu host 53             # port checks (TCP/UDP)
curl -v --connect-timeout 3 https://host/        # full-stack check (DNS, TCP, TLS, HTTP)
arping -I eth0 10.0.0.5                           # layer-2 reachability (ARP), chapter 2.3
fping -c3 -g 10.0.0.0/24                          # parallel sweep
sudo tcpdump -ni any icmp or icmp6               # watch ICMP
ip -s -s neigh ; nstat -az | grep -i icmp         # ICMP counters: InDestUnreachs, OutTimeExcds, InEchoReps, etc.
```

`hping3` and `nping` test one TCP or UDP port path with custom flags and TTLs, useful for firewall debugging and traceroute through firewalls that block ICMP. Use them only on networks you own or are authorised to test.

### 7. A layered reachability checklist

When a node cannot reach a service on another subnet, work through the layers in order instead of jumping to application logs.

1. Check A's own interface and address with `ip -br addr`. Confirm the link is up.
2. Check the local subnet and gateway: `ping <gateway>`, then `ip neigh` (REACHABLE or STALE versus FAILED or INCOMPLETE).
3. Check the route with `ip route get <B>`.
4. Test ICMP to B with `ping -c3 B`. If that fails, run `traceroute -n B` or `mtr` to find where packets stop.
5. Test the port with `nc -zv B 443`. A refusal (RST) and a timeout (drop) point to different places.
6. Test large packets with `ping -M do -s 1472 B` and `tracepath B`.
7. Test the application with `curl -v`, including TLS and authentication.
8. Look at the other end: `tcpdump` on B. Do packets arrive, do replies go out, and on which interface?

### 9. Common mistakes

- Treating a failed ping as proof of an outage (ICMP may be filtered), or a successful ping as proof the service works.
- Believing that `* * *` or one hot hop in a traceroute means a fault.
- Blocking all ICMP and ICMPv6, then chasing PMTU black holes and IPv6 neighbour failures, or debugging an MTU problem with a default-size ping.
- Mixing MTUs on the same L2 segment or in a bond, setting jumbo frames on hosts but not every switch port, or forgetting encapsulation overhead for overlays and VPNs.
- Assuming UDP is "faster" without accounting for loss handling, buffer drops and rate limiting.

### 10. Interview angles

- "Explain how traceroute works. Why might a hop be missing or show high latency?"
- "Large file transfers hang but small requests work. What do you check?" (PMTUD, MSS clamping.)
- "What ICMP messages should a firewall allow, and why?"
- "How is UDP different from TCP; give three protocols using UDP and why."
- "How do you test jumbo frames end to end?"
- "What is the MTU inside a VXLAN overlay on a 1500 underlay? On 9000?"
- "How does mtr help versus traceroute? How do you read loss in it?"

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
