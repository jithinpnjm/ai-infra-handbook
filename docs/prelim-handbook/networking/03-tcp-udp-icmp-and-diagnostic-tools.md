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

Packets cross the network with no promises. They can be dropped, duplicated, reordered, corrupted or delayed, a bit like parcels sent through a postal system that sometimes loses them and sometimes delivers two copies. Applications want something much simpler: a pipe between two processes. The transport layer closes that gap, to varying degrees. The table shows which problems it covers and how TCP and UDP each handle them.

| Problem | Mechanism | TCP | UDP |
|---|---|---|---|
| **Marshaling** (turn structures into bytes) | Fixed-length fields, type-length-value (TLV), shared dictionaries/schemas | Header uses fixed fields + options as TLV; payload is an opaque byte stream | Same: opaque datagram |
| **Error detection** | Checksums, CRCs, parity | 16-bit one's-complement checksum | 16-bit checksum (optional in IPv4, mandatory IPv6) |
| **Error correction** | Retransmission (ARQ) or forward error correction (FEC) | ARQ: ACKs, timeouts, fast retransmit, SACK | None (application's job) |
| **Multiplexing** | Port numbers to dispatch to the right process | Ports | Ports |
| **Addressing** | Host (IP) + port; unicast, multicast, anycast | Unicast (connection oriented); anycast works via routing | Unicast, multicast, broadcast |
| **Flow control** | Receiver tells sender how much it can take | Receive window | None |
| **Congestion control** | Sender infers/obtains network capacity | Congestion window, many algorithms | None (application's job, e.g. QUIC, RTP) |
| **Ordering/reliability** | Sequence numbers | Reliable, in-order byte stream | Neither |

Notice how much UDP leaves to the application, which means you must add it yourself. For error correction, flow control, congestion control and ordering, UDP has no entry at all. UDP is like handing a letter to the postman and walking away. QUIC and RTP do that work in their own code.

Marshaling means turning a data structure in memory into bytes that can travel and be rebuilt on the other side. Marshaling formats come in three families. Fixed-length fields are cheap to parse. They are also wasteful and inflexible, and the base IP and TCP headers use them. Type-length-value, or TLV, is self-describing and extensible, like a label that says what a box is, how big it is and then what is inside. A parser reads it with a length-bounded loop. TCP options, BGP attributes, LLDP and many tunnel headers use TLV. Shared dictionaries let both sides agree on a schema in advance, as protobuf with gRPC, ASN.1 and YANG-modelled data do.

Every family trades compactness and speed against flexibility and the ability to evolve. When you read a packet capture, you are reading marshaled data. The dissector is the part of the tool that knows the grammar.

Detection is cheap, and parity, checksums and CRCs all do it. Correction costs more, and it comes in two forms. ARQ asks the sender to send again, which is like asking someone to repeat a sentence you did not hear. That adds latency, and it needs buffers and timers. FEC sends redundancy up front, like saying every important sentence twice. That adds constant overhead, but no round trip. Links use strong CRCs, such as Ethernet's 32-bit FCS. TCP and UDP use a weak checksum as an end-to-end safety net. It catches bugs in routers, NICs and offload engines, not only noise on the wire.

Checksums can be offloaded to NICs, and that explains a common surprise. `tcpdump` on the sending host sometimes shows `bad cksum`. The capture happens before the NIC fills in the checksum, so you are looking at the packet one step too early. So if you see `bad cksum` in a capture, you have not found corruption.

Ports are 16-bit numbers that let many applications share one host address. Think of the IP address as the building and the port as the apartment number. A TCP connection is identified by its **4-tuple**: source IP, source port, destination IP and destination port. Ports fall into three ranges. Well-known ports, 0 to 1023, name services. SSH uses 22, DNS 53, HTTP 80, HTTPS 443 and the Kubernetes API 6443. Registered ports, 1024 to 49151, are assigned by IANA. Ephemeral ports are chosen by clients. On Linux they default to 32768 to 60999, set by `net.ipv4.ip_local_port_range`.

A server can accept a very large number of connections on one port, because each connection has its own 4-tuple. Exhaustion happens on the client side instead. When one source address connects to one destination address and port, only the source port varies. That leaves ~28k ports, and `TIME_WAIT` drains them too, as section 8 explains. If you see ports running out, look at the client side first, because that is where the shortage is.

Delivery comes in four models, and it helps to hold them side by side. Unicast is one-to-one. Multicast is one-to-group, managed with IGMP and MLD. Some discovery protocols use it, as do market data feeds and InfiniBand's collective offload. Broadcast is IPv4 only and stays on the local network. Anycast announces the same address from several places, and routing delivers each packet to the nearest one. DNS roots, CDNs and load-balanced VIPs use it.

If you run a service on anycast, know the one catch with TCP. If a route changes mid-connection, packets can reach a different instance. Anycast TCP therefore needs services that hold little state, or consistent hashing.

Flow control protects the receiver. Congestion control protects the network. The two use different signals, and people often confuse them. A driver who slows down because the passenger feels sick is doing flow control. A driver who slows down because the road ahead is jammed is doing congestion control. TCP implements both, and the sender never has more in flight than the smaller of the two windows allows. When a flow is slow, first ask whether the receiver or the network is the limit. The fix differs for each.

### 3. The TCP header and options

Every TCP segment carries this header, much like every parcel carries a label. The options at the end decide how the connection behaves, so read those fields closely when you debug a connection.

The **sequence number** is the byte offset of the first payload byte in this direction's stream. SYN and FIN each use up one sequence number. The **acknowledgement number** is the next byte the receiver expects. It works as a cumulative ACK, which means "I have everything before this byte." If you have received everything up to byte 15 and say "I expect 16 next", the sender knows everything up to byte 15 arrived.

The flags tell the other side what kind of segment this is. `SYN` opens a connection. `ACK` means the acknowledgement field is valid, and every segment except the first SYN sets it. `FIN` says the sender has finished. `RST` aborts the connection. `PSH` asks the receiver to pass the data to the application now. `URG` marks an urgent pointer, which is obsolete. `ECE` and `CWR` carry ECN signals.

The window field gives the receive window in bytes, which is how much more data the receiver is willing to take. The window-scale option multiplies that value, as a later section explains. Options are type-length-value fields that both ends agree on during the handshake. The most important is MSS, the maximum segment size. It equals the MTU minus 40 for IPv4, or minus 60 for IPv6. On a 1500 MTU link the MSS is 1460. On a 9000 MTU link it is 8960.

Window scale shifts the window by 0 to 14 bits. That allows windows up to about 1 GiB. SACK-permitted and SACK blocks support selective acknowledgements. Timestamps measure round-trip time, and they give PAWS protection against wrapped sequence numbers. TCP Fast Open is the last option. Options can only be negotiated on the SYN. A middlebox that strips them cripples every connection through it. That is a classic cause of "slow only through the firewall" tickets.

TCP is a byte stream, so it has no message boundaries. It is like water through a pipe, with no marks to show where one bucket ended. One `send(100)` can arrive as two `recv`s of 50 bytes. Two sends can also be merged into one. The application must frame its own messages, for example with a length prefix or a delimiter. That is the marshaling problem again. If a middlebox sits on the path, check that you still see these options intact. When you capture a SYN, the options are the first thing to read.

### 4. The handshake, data transfer and teardown

Every TCP connection starts with a three-packet exchange. If that exchange fails, the client sees a specific error. The error tells you where to look, so learn the exchange before you learn the errors.

Why three packets? Each side has to prove it can both send and receive. Each side also has to agree on its starting sequence number. Think of two people on a bad phone line. One says "can you hear me?", the other says "yes, can you hear me?", and the first says "yes". Only then do both know the line works in both directions. Two messages cannot do both things in both directions, so TCP needs three. The initial sequence numbers, or ISNs, are unpredictable. RFC 6528 describes a hash of the 4-tuple plus a secret. That stops off-path attackers from injecting data or forging connections. It also stops stale segments from an older connection on the same 4-tuple from being taken as new data.

On Linux, `listen(fd, backlog)` creates two queues, like the entrance and the waiting room of a clinic. The SYN queue holds half-open connections, and `tcp_max_syn_backlog` sets its size. The accept queue holds completed handshakes that are waiting for `accept()`. Its size is `min(backlog, net.core.somaxconn)`. When the accept queue is full, the server drops the final ACK or ignores the SYN. The client believes it is connected, and then it retransmits. You see the result as latency spikes of 1, 3 and 7 seconds. The `ListenOverflows` and `ListenDrops` counters in `nstat` climb at the same time.

A SYN flood, or just a sudden burst, can fill the SYN queue. SYN cookies handle that case. Set `net.ipv4.tcp_syncookies=1`. The kernel then encodes the connection state in the sequence number of the SYN-ACK, so no queue entry is needed. It is like a clinic that stops keeping a waiting-room list and hands each visitor a ticket with the details written on it. The cost is that some options are lost. To tune the accept side, raise `somaxconn` to 4096 or more. Set the application's backlog too, such as nginx's `listen ... backlog=`. Go's `net.Listen` uses `somaxconn`. And fix any slow `accept()` loop, because that loop is what fills the queue.

The error the client sees tells you which of these situations you are in, which is why the wording of the error message is worth reading carefully.

| What the client sees | Meaning |
|---|---|
| `Connection refused` (ECONNREFUSED) | A RST came back: host reachable, nobody listening on that port (or a firewall using `reject --tcp-reset`) |
| `Connection timed out` (ETIMEDOUT) | No reply to SYNs (retried with exponential backoff ~ 1, 2, 4... s, `tcp_syn_retries`=6 → ~127 s): dropped by a firewall/security group, wrong route, host down |
| `No route to host` / `Network is unreachable` | ICMP unreachable from a router, or no local route (chapter 2.5) |
| `Connection reset by peer` | RST during an established connection: peer crashed, app closed with unread data, firewall/NAT state expired, load balancer idle timeout |

A refusal means the host answered, so the listener is the place to look. Somebody was home and said no. A timeout means the SYNs never got a reply, so look at the route and the firewall. Nobody answered the door at all.

Closing also needs care, and it happens one direction at a time. This is a half-close: `shutdown(SHUT_WR)` sends a FIN, but the side can still read. The side that closes first is the active closer. It waits in `TIME_WAIT` for 2×MSL, which is 60 seconds on Linux, and that value is hard-coded. The wait absorbs delayed duplicates. It also lets the closer resend its last ACK if the peer's FIN arrives again. `TIME_WAIT` is normal in moderation. It becomes a problem only for a client that makes many short connections to one destination, which can exhaust its ports, or for clients behind NAT.

`CLOSE_WAIT` piling up on a server is a bug in your application. The peer has closed, but your code never called `close()`, so the socket leaks. It is like leaving a phone off the hook after the other person has hung up. A `RST` ends the connection at once and throws away any unsent data.

#### TCP states in the field

Use `ss -tan state <state>` to count sockets in each state, and treat the counts as symptoms. The states are `LISTEN`, `SYN-SENT`, `SYN-RECV`, `ESTAB`, `FIN-WAIT-1/2`, `CLOSE-WAIT`, `LAST-ACK`, `TIME-WAIT` and `CLOSING`. Many sockets in `SYN-SENT` mean you cannot reach the remote service. Many in `SYN-RECV` mean a SYN flood or a slow handshake. Many in `CLOSE-WAIT` mean a leak in your application. Many in `FIN-WAIT-2` mean the remote side is not closing its end. Many in `TIME-WAIT` are normal churn from short connections. If `CLOSE_WAIT` keeps climbing, look at the application code before you touch any kernel setting.

#### Ports, connections and netstat

A single IP address can serve many programs at once. TCP solves this with ports, which are numbers used together with an IP address. Think of the IP address as a building's street address and the port as the mailbox number inside it.

A connection is identified by four values: two IP addresses and two port numbers. A web browser might connect from local port `36406` to port `80` on a remote host. From the browser's point of view, `36406` is the local port and `80` is the remote port.

To see open connections, run `netstat -nt`. The `-n` option skips name lookups, so you see raw addresses. The `-t` option limits output to TCP.

```
$ netstat -nt
Active Internet connections (w/o servers)
Proto Recv-Q Send-Q Local Address Foreign Address State
tcp 0 0 10.23.2.4:47626 10.194.79.125:5222 ESTABLISHED
tcp 0 0 10.23.2.4:41475 172.19.52.144:6667 ESTABLISHED
tcp 0 0 10.23.2.4:57132 192.168.231.135:22 ESTABLISHED
```

The port numbers show who started each connection. The client picks an unused local port, called an ephemeral port, and connects to a well-known port on the server. In the first line, local port `47626` looks dynamically assigned, while remote port `5222` is a known service. So your machine is probably the client. Many desktop connections go to port `443`, the default for HTTPS.

If the local port is well known, a remote host probably started the connection. To see what your machine listens on, run `netstat -ntl`. The `-l` option lists ports that processes are listening on. A listener on `0.0.0.0` accepts connections on every interface. A listener on `127.0.0.53` accepts only local connections, as systemd-resolved does. Use `lsof` to find the process that owns a port.

#### What TCP does for you

TCP asks little of an application, and that is the whole point of it. The program only opens, reads from, writes to and closes a connection. To the program, the connection looks like a file with incoming and outgoing streams. Behind the scenes, TCP splits the outgoing stream into packets. It also reassembles incoming packets in order, even when they arrive out of order.

Errors are another job for TCP. Packets can be lost or mangled on the internet, and TCP must detect and fix those cases. You rarely need the details. The Linux TCP code lives mostly in the kernel, and transport-layer tools work by changing kernel data structures. The iptables packet filter is one example.

### 5. Reliability: ACKs, retransmission and the RTO

![TCP reliability and flow control](/img/linux-prelims/63b-tcp-reliability-flow.jpg)

*Figure: ACKs, retransmission, RTO, and the sliding window.*

TCP counts bytes, not packets. Receivers send cumulative ACKs that name the next byte they expect. Senders retransmit anything that is not acknowledged in time. This is the same idea as a courier asking for a signature on each delivery and sending again if none comes back. Two events trigger a retransmission.

The first trigger is the retransmission timeout, or RTO. The sender starts a timer for each segment. If no ACK arrives before the timer runs out, the sender retransmits and doubles the RTO. That is exponential backoff, which means each wait is twice the one before. The sender keeps going up to `tcp_retries2`, whose default is 15, or about 15 minutes. Then it declares the connection dead. The RTO comes from a smoothed RTT and its variance: `RTO = SRTT + 4 × RTTVAR`. Linux sets a minimum of 200 ms, `TCP_RTO_MIN`, and a maximum of 120 s. An RTO is the expensive loss signal. The pipe has gone quiet, so TCP collapses its congestion window to one segment, or to the initial window, and restarts slow start. When you see `TCPTimeouts` rise in `nstat`, you are paying that cost.

The second trigger is fast retransmit, and it is much cheaper. When the receiver gets segments beyond a gap, it repeats the ACK for the last in-order byte. That repeat is a duplicate ACK. It is the receiver saying, "I am still waiting for the one I told you about." After three duplicate ACKs, the sender retransmits the missing segment straight away, without waiting for the timer. It then enters fast recovery. The sender halves its window and keeps the pipe full, instead of restarting slow start. RACK can also trigger a retransmit on time, when a later segment is acknowledged beyond a time threshold.

Linux uses RACK-TLP. RACK detects loss by time rather than by packet count. TLP, the tail loss probe, resends the last segment after about 2 RTT. That avoids a full RTO when the tail of a burst is lost.

SACK, the selective acknowledgement from RFC 2018, tells the sender exactly what arrived. Imagine a student who missed one page in a handout. Without SACK, the teacher hands over everything after that page again. With SACK, the student says exactly which page was missing. The receiver reports the ranges it holds above the gap. The sender then retransmits only what is truly missing, not everything after the first hole. Without SACK, one loss in a large window can force a go-back-N style resend, or several RTTs of recovery. Keep SACK on with `net.ipv4.tcp_sack=1`, which is the default. Timestamps, set by `tcp_timestamps=1`, give an accurate RTT sample on every ACK. They cost 12 bytes per segment.

Receivers save packets by acknowledging every second full segment, or by waiting a short time first. On Linux that delay can reach 40 ms, and `quickack` modes override it. Senders using Nagle's algorithm hold small writes until earlier data is acknowledged. Put the two together and you get a trap. Nagle waits for an ACK, and delayed ACK waits to send one. Each is politely waiting for the other. The result can add about 40 ms to small request-response exchanges that write twice and then read. It is a notorious latency bug in RPC-style protocols.

You have three fixes. Set `TCP_NODELAY` to disable Nagle in latency-sensitive services, such as gRPC, Redis clients and NCCL's sockets, which set it. Coalesce writes with `writev`, `MSG_MORE` or `TCP_CORK`, instead of splitting a message across several small writes. Use `TCP_QUICKACK` where it is needed.

Reordering looks like loss to TCP. Parallel paths, multi-queue NICs and ECMP flaps can deliver packets out of order. That produces duplicate ACKs, which look exactly like loss, so TCP may retransmit data that was never lost. Linux adapts its reordering threshold, but heavy reordering still lowers throughput. Check with `nstat | grep -i reorder`, and watch the `TcpExtTCPSACKReorder` counter. When duplicate ACKs appear, look for reordering before you assume loss.

### 6. Flow control: the sliding window

Picture a receiver whose application is busy, with a buffer that is nearly full. The receiver cannot take much more data, so it has to say so. TCP does that with a receive window.

The receiver advertises `rwnd`, which is how many more bytes it can buffer. The sender may have at most the smaller of `rwnd` and `cwnd` in flight. `cwnd` is the congestion window, covered in section 7. "In flight" means sent but not yet acknowledged. As ACKs arrive, the window slides forward, like a frame moving along a long sheet of paper and always covering the bytes that may be sent right now. That lets the sender keep many segments on the wire, instead of sending one and waiting for its reply.

Here is a worked example with small numbers, so you can see the window slide. The receiver advertises a window of 20 bytes. The sender sends bytes 1 to 10. The receiver acknowledges 10 and raises its window to 30. The sender may now send up to byte 40, so it sends bytes 11 to 15. The receiver acknowledges 15 and advertises 40. The exchange continues the same way.

Acknowledging byte N implicitly acknowledges everything before it. Now suppose an acknowledgement stops short. The sender had sent bytes 16 to 35, but the receiver acknowledges only 30. The sender then knows that bytes from 30 onward are missing, so it resends them.

The receiving application can be the bottleneck too. If it reads slowly, its buffer fills, and the advertised window shrinks to zero. The sender then stops and sends periodic window probes until space opens. It is like a conveyor belt that stops when the table at the end is full. In `ss`, you can see this through `rcv_space` and `Recv-Q`. In Wireshark, a zero window means the receiving application is the bottleneck, not the network.

The window field is 16 bits, so it tops out at 65,535 bytes. That is far too small for modern paths. The window-scale option fixes this by multiplying the field by 2^shift. It is negotiated only in the SYN. Consider a 100 Gb/s link with a 1 ms RTT. Its bandwidth-delay product is 12.5 MB, which needs a scale factor of at least 8. Keep window scaling on with `tcp_window_scaling=1`, and watch for middleboxes that strip the option.

#### Bandwidth-delay product and buffers

Here is the idea behind the bandwidth-delay product. Imagine a pipe that you want to keep completely full of water. The amount of water in the pipe at any moment equals the pipe's flow rate times the time the water takes to travel its length. A network path is the same, with bandwidth as the flow rate and RTT as the travel time there and back. The maximum throughput of one connection is about `window / RTT`. To fill a path, the window must be at least the BDP, which is bandwidth times RTT. The table shows the BDP for five kinds of path.

| Path | Bandwidth | RTT | BDP |
|---|---|---|---|
| Same rack | 100 Gb/s | 20 µs | 250 KB |
| Same DC | 100 Gb/s | 100 µs | 1.25 MB |
| Metro | 10 Gb/s | 2 ms | 2.5 MB |
| Cross-continent | 10 Gb/s | 70 ms | 87.5 MB |
| Intercontinental | 10 Gb/s | 180 ms | 225 MB |

Notice how fast the BDP grows with distance. A window that fills a rack-local path can fall far short on a long one. This arithmetic explains most slow cross-region copies. A 4 MB window over a 70 ms RTT tops out at about 457 Mb/s on a 10 Gb/s link, no matter how fast the NIC is. The sender simply runs out of permitted data to send and waits for ACKs. That is why tools such as `rclone`, `aws s3 cp` and `gsutil` open many parallel connections.

Socket buffers hold unacknowledged data on the send side, and data the application has not read yet on the receive side. They are the waiting areas at either end of the pipe. Linux autotunes both buffers for each connection, within limits. You can check the current limits with these commands.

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

The first lines show the current limits. The commented lines show the maxima to raise on long, fast paths. Setting `SO_RCVBUF` in an application disables autotuning for that socket, and that is almost always a mistake. Huge buffers on short-RTT paths do not help. They add memory pressure and queueing delay, which is bufferbloat. Size the buffers for the paths you actually have. Memory is the other limit. A 128 MB buffer on each of thousands of connections exhausts RAM, and `tcp_mem` guards against that. Choose buffer sizes from the BDP of the path you use, and leave autotuning on.

### 7. Congestion control

![TCP congestion control, tuning and ss -ti](/img/linux-prelims/63c-tcp-congestion-tuning.jpg)

*Figure: Congestion control, Linux tuning knobs and reading TCP with ss.*

Flow control protects the receiver. But the network between two hosts can be the bottleneck too. Without a throttle, many senders would overload shared links together. That failure is called congestion collapse, and it was observed in 1986. Van Jacobson's answer, from 1988, is that each sender keeps a congestion window, `cwnd`, and probes for spare capacity. When it infers congestion, it backs off. Think of cars joining a motorway. Each driver eases forward until the traffic thickens, then slows down. The sender's usable window is the smaller of `cwnd` and `rwnd`. The `rwnd` value arrives in the header. `cwnd` stays private to the sender. If you have ever wondered why a fresh connection feels slow, slow start is the reason.

Several variables matter here. `cwnd` is the congestion window. `ssthresh` is the slow-start threshold. `rwnd` is the receive window. The initial window, IW10, is 10 segments on modern Linux, and you can set it per route with `initcwnd`. MSS is the segment size.

**Slow start** is anything but slow, despite its name. The window doubles each RTT, because TCP adds one MSS for every ACK, and each RTT brings back as many ACKs as segments sent. The window keeps growing from IW up to `ssthresh`. Short flows, such as a small HTTP response or an RPC, finish inside slow start and never reach line rate. For them, the initial window and the RTT decide the completion time. That is why IW10 matters, and why tricks that skip handshakes, such as QUIC, TLS 1.3 0-RTT and connection reuse, help.

Once `cwnd` reaches `ssthresh`, congestion avoidance takes over. The window grows by one segment per RTT, a cautious step instead of a doubling. That is additive increase. On loss, the window is cut, which is multiplicative decrease. Together they form AIMD, which is proven to converge to a fair share among competing flows. Add slowly, cut quickly, and everyone ends up with a similar slice.

Tahoe and Reno react to loss differently. On any loss, Tahoe sets `ssthresh = cwnd/2` and `cwnd = IW`, then restarts slow start. Reno handles loss found by duplicate ACKs differently. It halves `cwnd` and stays in congestion avoidance, using fast recovery. Only an RTO sends Reno back to slow start. NewReno and SACK-based recovery handle several losses within one window.

CUBIC has been the Linux default for many years. Its window growth is a cubic function of the time since the last loss. The curve is concave as it nears the previous maximum, `W_max`, so growth is cautious there. It is flat near `W_max`, and then it turns convex, probing for more. In plain words, it climbs quickly back to where it was, pauses near that point in case the limit is still there, and then tries gently to go beyond. Growth depends on elapsed time, not on RTT, so CUBIC fills high-BDP paths far faster than Reno. Reno can need hundreds of RTTs to recover on a fat path. After a loss, CUBIC cuts `cwnd` by a factor of β=0.7.

BBR, from Google, works differently. It is model-based, not loss-based. Where CUBIC waits for a collision to learn the road is full, BBR tries to measure the road directly. BBR estimates the bottleneck bandwidth and the minimum RTT. It paces packets at the estimated rate, and it keeps in-flight data near the BDP. So it avoids filling buffers, which keeps latency low. It also does not treat random loss as congestion, which helps on lossy paths such as Wi-Fi, satellite and long WAN links. There are caveats. BBRv1 can be unfair to loss-based flows, and it can cause many retransmits on shallow-buffered paths. BBRv2 and v3 address some of that. Older kernels need the `fq` pacing qdisc. BBR is often used on edge and egress servers, and rarely inside a data-centre fabric.

ECN, Explicit Congestion Notification, lets routers mark packets instead of dropping them when queues build. It is a polite warning, where the loss signal is a rude one. The router sets the CE bit. The receiver echoes it with `ECE`, and the sender reduces `cwnd` without any loss. Enable it with `net.ipv4.tcp_ecn=1`. The value 2 means reply to peers that request ECN. DCTCP goes further. It uses the fraction of marked packets to scale back in proportion, which keeps queueing delay low in data centres. It needs ECN marking in the switches. RoCE congestion control, DCQCN, uses the same ECN idea, and chapter 2.19 covers it.

Loss-based TCP struggles in AI data centres for a specific reason. Collectives send synchronized bursts from many senders to one receiver. This pattern is called incast. Picture a hundred people trying to squeeze through one door at the same instant. It overflows shallow switch buffers. One dropped packet can trigger a 200 ms RTO, and that can stall a whole all-reduce. The mitigations include DCTCP with ECN, a lower `tcp_rto_min` set through `ip route ... rto_min`, larger switch buffers, and keeping the collective path off TCP altogether. RDMA with PFC, ECN and adaptive routing does the last one.

```bash
sysctl net.ipv4.tcp_congestion_control net.ipv4.tcp_available_congestion_control
sudo modprobe tcp_bbr ; sudo sysctl -w net.ipv4.tcp_congestion_control=bbr net.core.default_qdisc=fq
ss -ti dst 10.0.0.5                # per-connection: cwnd, ssthresh, rtt, rttvar, retrans, delivery_rate, pacing_rate, bytes_acked
ip route change 10.0.0.0/24 dev eth0 initcwnd 20 rto_min 20ms     # per-route tuning (use with care)
```

When you run them, you see the algorithms available, switch to BBR, and show the state of one connection. In the `ss -ti` output, the `cwnd` and `retrans` fields tell you which regime the connection is in. Keep CUBIC unless you have measured a reason to change. Do not expect BBR to help inside a data-centre fabric, and when you compare the two, run both on the same path.

### 8. Linux tuning reference and what each knob is for

Once you know what TCP is doing, you can adjust it, but adjust with care, because a wrong setting can be worse than the default. Most of the knobs below are sysctl settings in the kernel. Use the table as a map of what each setting affects, not as a list to copy.

| Concern | Settings | Notes |
|---|---|---|
| Accept queue / connection bursts | `net.core.somaxconn`, application backlog, `net.ipv4.tcp_max_syn_backlog`, `tcp_syncookies` | Check `nstat` `ListenOverflows` |
| Ephemeral port exhaustion (client or NAT) | `net.ipv4.ip_local_port_range`, `tcp_tw_reuse=1`, connection pooling/keep-alive | `tcp_tw_reuse` safely allows reuse of TIME_WAIT for *outgoing* connections with timestamps; `tcp_tw_recycle` is removed and dangerous (broke NAT) |
| Buffers | `tcp_rmem`, `tcp_wmem`, `rmem_max`, `wmem_max`, `tcp_mem` | Section 6; leave autotuning on |
| Congestion control | `tcp_congestion_control`, `default_qdisc`, `tcp_ecn` | CUBIC default; BBR on WAN egress; DCTCP in controlled DC |
| Keepalives / dead peers | `tcp_keepalive_time` (7200 s), `_intvl` (75), `_probes` (9) | Dead-peer detection and keeping NAT/LB state alive; many LBs time out idle flows (e.g. 350 s on some clouds) so set app/`SO_KEEPALIVE` below that |
| Retries | `tcp_syn_retries`, `tcp_synack_retries`, `tcp_retries2`, `tcp_orphan_retries` | Lower for fast failover; defaults tuned for lossy WAN |
| FIN handling | `tcp_fin_timeout` (60) for orphaned FIN_WAIT_2 | Not the TIME_WAIT timer |
| Slow start after idle | `tcp_slow_start_after_idle=0` | Default 1 resets cwnd after idle; disable for long-lived bursty connections (gRPC, DB pools) |
| MTU probing | `tcp_mtu_probing=1` or 2 | Helps with PMTUD black holes (chapter 2.7) |
| Low-latency | `TCP_NODELAY`, `tcp_notsent_lowat`, busy polling (`net.core.busy_poll`) | App level |
| Offloads | `ethtool -k`: TSO/GSO/GRO/LRO, checksum offload | Disable only to debug; captures show "super-segments" up to 64 KB because of GRO/TSO |
| Conntrack (NAT/firewall hosts) | `nf_conntrack_max`, `nf_conntrack_tcp_timeout_established` | Table-full drops look like random TCP failures (chapter 2.23) |

Every setting in this table has a reason behind it. Change one setting at a time, and measure its effect with a benchmark, as chapter 1.25 describes. Then persist the change in `/etc/sysctl.d/`, and write down why you made it.

### 9. Reading TCP in practice

#### `ss`

Start with `ss`. It is the tool you will reach for most often, because it asks the kernel directly instead of guessing from the outside. It lists each socket, and with `-ti` it also shows the internals of each connection.

```bash
ss -tan                         # all TCP sockets, numeric
ss -tlnp                        # listeners with owning process
ss -tn state established '( dport = :443 or sport = :443 )'
ss -ti                          # internals: rtt:12.5/3 mss:1448 cwnd:10 ssthresh:7 bytes_sent bytes_retrans retrans:0/12 delivery_rate pacing_rate send rcv_space
ss -tm                          # memory: skmem (rb, tb, f, w, o, bl, d)
ss -s                           # socket summary by state
```

Read the output with a few patterns in mind, like a doctor reading a chart. A persistent non-zero `Send-Q` with growing `retrans` points to loss or a stalled receiver. A high `Recv-Q` on an established socket means the local application is not reading. A small `cwnd` with high `retrans` means congestion or loss. Newer `ss -ti` output also shows `rwnd_limited`, `sndbuf_limited` and `cwnd_limited`. Together with `rcv_space`, these fields tell you which limit constrains the flow.

#### `tcpdump`

Use `tcpdump` to see the packets themselves, when the summary from `ss` is not enough. Keep the capture narrow, so the output stays small enough to read.

```bash
sudo tcpdump -ni eth0 -c 20 'tcp port 443 and host 10.0.0.5'           # basic
sudo tcpdump -ni any 'tcp[tcpflags] & (tcp-syn|tcp-fin|tcp-rst) != 0'   # only connection events
sudo tcpdump -ni eth0 -w /tmp/c.pcap -s 128 'host 10.0.0.5'            # capture headers only to a file for Wireshark
sudo tcpdump -nr /tmp/c.pcap -tttt | head
```

Here is what one line says, and it is worth reading slowly once: `IP 10.0.0.2.51234 > 10.0.0.5.443: Flags [S], seq 1000, win 64240, options [mss 1460,sackOK,TS val 1 ecr 0,nop,wscale 7], length 0`. The flags are `S` for SYN, `.` for ACK, `P` for PSH, `F` for FIN and `R` for RST. Watch for a few patterns. A retransmitted segment shows the same sequence number twice. Duplicate ACKs, RST responses and a window that shrinks to 0 all stand out. A `[S]` with no `[S.]` reply means the SYN was blocked or dropped. Check that the MSS and wscale options appear in both SYNs. Time gaps show up when you add `-ttt`.

In Wireshark, open *Statistics → TCP Stream Graphs* for the time-sequence, throughput and RTT views. The *Expert Information* window lists retransmissions, duplicate ACKs, zero windows, window-full and out-of-order segments.

#### `nstat` and `/proc/net/netstat`

`nstat` reads the kernel's TCP counters. The counters are cumulative, so what matters is how fast each one climbs. A counter that has sat at the same value for a week tells you little, and one that jumps while a job runs tells you a lot.

```bash
nstat -az | egrep 'TcpRetransSegs|TcpExtTCPLostRetransmit|TcpExtListenOverflows|TcpExtListenDrops|TcpExtTCPTimeouts|TcpExtTCPSynRetrans|TcpExtTCPBacklogDrop|TcpExtTCPRcvCollapsed|TcpExtTCPSACKReorder|TcpExtTCPSpuriousRTOs|TcpExtTCPAbortOn'
nstat -az | egrep 'TcpExtTCPFastRetrans|TcpExtTCPSlowStartRetrans|TcpExtTCPSynRetrans|TcpExtTW'
```

An increase in `TCPTimeouts` means RTOs, and that is bad. `ListenOverflows` means the accept queue overflowed. `TCPBacklogDrop` and `TCPRcvQDrop` point to overload on the receive side. `TCPAbortOnTimeout` and `OnData` explain resets.

#### A diagnostic flow

When a TCP symptom appears, start with whether the connection succeeds, and follow the branch that matches. Following the order stops you from tuning buffers when the real problem is a closed port.

Each branch names the first place to look. Confirm the branch with the commands above before you change any setting.

### 13. Common mistakes

Many people blame the network first, because it is the part they cannot see. But when `ss -ti` shows that the flow is limited by the receiver, the application or the buffer, the network is not the problem. Check the limit before you blame the path.

Setting `SO_RCVBUF` or `SO_SNDBUF` explicitly disables autotuning, and oversized buffers on short paths only add cost. The same goes for sysctl lists copied from the internet. Some of them include removed options, such as `tcp_tw_recycle`. Measure every setting before you keep it.

Treating `TIME_WAIT` as a leak and `CLOSE_WAIT` as normal gets it backwards. `TIME_WAIT` is protocol hygiene. `CLOSE_WAIT` that keeps growing is a leak in your application. Ignoring idle timeouts on NATs, load balancers and firewalls causes silent resets on long-lived connections, unless you use keepalives. Disabling SACK, timestamps or window scaling hurts too, and so does running through middleboxes that strip options.

Splitting a small message into several writes triggers the Nagle and delayed ACK stall. Capturing on a host can mislead you as well. A bad checksum warning is usually an offload artefact, and 64 KB "packets" come from GRO and TSO. Also remember that one RTO is 200 ms or more, which is thousands of times a typical datacenter RTT.

The fix for each of these mistakes starts with a measurement, not with a setting copied from a list.

### 14. Interview angles

- "Walk through what happens from `connect()` to the first byte of data, at packet level." Cover the SYN, SYN-ACK and ACK, the queues, the ISNs and the options.
- "A service times out only under load, and some connections take exactly 1 or 3 seconds. What is it?" Think about SYN and accept queue overflow, and the SYN retransmit timers.
- "What is the difference between flow control and congestion control?"
- "Throughput over a 10 Gb/s, 80 ms path is 400 Mb/s. Why, and how do you fix it?" Think about the window and BDP, buffers, parallel streams and the choice of congestion control.
- "Explain slow start, congestion avoidance, fast retransmit and what an RTO does to throughput."
- "CUBIC versus BBR: when would you choose each?"
- "What is `TIME_WAIT`, why does it exist and when is it a problem? What does `CLOSE_WAIT` indicate?"
- "Why does TCP struggle with incast, and what do AI clusters do about it?"
- "What does `ss -ti` tell you? Which fields matter?"
- "Why is QUIC built on UDP? What does it fix?"

### Checkpoint questions (20)

<details>
<summary>1. What six problems must a full-featured transport protocol solve, and which ones does UDP omit?</summary>

A full transport protocol has to solve six problems. They are marshaling, which means framing the headers and options. Error detection comes next, then error correction, which uses ARQ retransmissions or FEC. Multiplexing uses ports. Flow control protects the receiver, and congestion control protects the network. On top of these, TCP delivers data in order. UDP provides only multiplexing, through its 16-bit ports, and an error-detection checksum. It leaves reliability, ordering, flow control and congestion control to the application, or to the NIC hardware in RoCEv2.
</details>

<details>
<summary>2. Compare the three digital marshaling grammar families (from Computer Networking Problems and Solutions, chapter 2) and where they appear in networking.</summary>

The first family is fixed-length fields. IPv4, IPv6 and the base 20-byte TCP header use them. A parser reads them at fixed offsets, so they are fast, but they are inflexible. The second is Type-Length-Value, or TLV. TCP options, BGP path attributes and LLDP use it. Each item carries its own type and length, so the format can grow. A parser, though, must read the items in order. The third is shared dictionaries and schemas. Protocol Buffers with gRPC, and YANG, use them. They are compact and strongly typed, as long as both endpoints share the schema out of band.
</details>

<details>
<summary>3. Why does TCP require a three-way handshake (`SYN`, `SYN-ACK`, `ACK`) and cryptographic random Initial Sequence Numbers (`ISN`s, RFC 6528)?</summary>

Both endpoints must prove they can send and receive. Each must also synchronize its starting sequence number, `seq = x` on one side and `seq = y` on the other. That takes at least three messages: `SYN x`, then `SYN y, ACK x+1`, then `ACK y+1`. Unpredictable ISNs are hashed from the 4-tuple, a timestamp and a kernel secret. They stop off-path attackers from forging connections or injecting segments. They also stop delayed packets from an older connection on the same 4-tuple from corrupting a new one.
</details>

<details>
<summary>4. What are the two server-side queues created by `listen(fd, backlog)` in Linux, and how do you diagnose an overflow?</summary>

The SYN queue holds half-open (`SYN_RCVD`) connections that wait for the client's final ACK. Its size comes from `tcp_max_syn_backlog`, and `tcp_syncookies = 1` defends it against floods without storing state. The accept queue holds completed (`ESTABLISHED`) connections that wait for `accept()`. Its size is `min(backlog, net.core.somaxconn)`. When the accept queue fills, `nstat -az` increments `TcpExtListenOverflows` and `TcpExtListenDrops`. In `ss -ltn`, you will see `Recv-Q` above `Send-Q`. Clients then stall for 1 s, 3 s or 7 s on SYN-ACK and ACK retransmits.
</details>

<details>
<summary>5. Contrast `TIME_WAIT` and `CLOSE_WAIT`: which side enters each state, why, and which one indicates a bug in your server code?</summary>

The active closer is the side that sends the first FIN. After it sends the final ACK, it enters `TIME_WAIT` for 2 × MSL, which is 60 s on Linux. The wait absorbs delayed duplicate packets, and it lets the closer re-ACK a lost FIN. So `TIME_WAIT` is normal protocol hygiene. The passive closer is the side that receives the peer's FIN and ACKs it in the kernel. It enters `CLOSE_WAIT` while it waits for the local application to call `close(fd)`. If you see thousands of sockets in `CLOSE_WAIT`, your application has a file-descriptor leak.
</details>

<details>
<summary>6. How does TCP calculate the Retransmission Timeout (`RTO`), what is Linux's `TCP_RTO_MIN`, and why is an `RTO` catastrophic in a data center?</summary>

The kernel tracks a smoothed RTT, `SRTT`, and a mean deviation, `RTTVAR`. RFC 6298 sets `RTO = SRTT + 4 * RTTVAR`. On Linux the result is clamped to a minimum of 200 ms, `TCP_RTO_MIN`, and a maximum of 120 s. Each consecutive timeout doubles the RTO, up to `tcp_retries2 = 15`. Take a 50 µs data-center link. One 200 ms RTO stalls the flow for 4,000 round trips, and it drops `cwnd` back to 1 MSS. For example, `ip route change ... rto_min 5ms` lowers the floor on internal subnets. You can use that only with care.
</details>

<details>
<summary>7. How do Fast Retransmit, Selective Acknowledgements (`SACK`), and `RACK-TLP` recover from packet loss without waiting for an `RTO`?</summary>

When a segment is lost but later segments arrive, the receiver sends duplicate ACKs that point at the missing sequence number. It also attaches `SACK` blocks, defined in RFC 2018, which list the exact out-of-order ranges above the gap. After 3 duplicate ACKs, the sender retransmits. Linux can also decide by time. RACK, short for Recent ACK, detects loss by the time order of acknowledgements rather than by packet count. TLP, the Tail Loss Probe, sends a probe after about 2 RTT if the tail of a burst is still unacknowledged. The sender then retransmits only the missing holes, in 1 RTT. It enters Fast Recovery without collapsing `cwnd` to 1.
</details>

<details>
<summary>8. Explain the 40 ms latency trap caused by combining Nagle's algorithm with Delayed ACKs, and state how to fix it.</summary>

Nagle's algorithm holds small writes in the sender's kernel while earlier data is still unacknowledged. Delayed ACK holds the receiver's ACK for up to 40 ms, waiting for a second segment or a reply to piggyback on. Suppose an RPC application splits one request into `write(header)` and then `write(body)`. The sender holds `body` until the ACK for `header` arrives. The receiver holds that ACK for 40 ms, which is 0.04 s, while it waits for `body`. The fix is to set `TCP_NODELAY` on the socket, and to send the whole message with one `write()` or `writev()`.
</details>

<details>
<summary>9. What is the difference between `rwnd` and `cwnd`, and what does a \"Zero Window\" in `tcpdump` / Wireshark mean?</summary>

`rwnd` is the receive window. The receiver puts it in every TCP header to say how many free bytes remain in its receive buffer. That is flow control. `cwnd` is the congestion window. The sender keeps it privately, to estimate how many bytes the path can hold without congestion. That is congestion control. The sender may have at most `min(cwnd, rwnd)` bytes in flight. A zero window, `win 0`, means the receiving application is not reading fast enough, so its receive buffer is full. If you see `win 0` in a capture, look at the receiving application first.
</details>

<details>
<summary>10. Why is the TCP Window Scale option (`wscale`) mandatory on modern networks, and why do middleboxes that strip SYN options break throughput?</summary>

The base header's window field is only 16 bits. It tops out at 65,535 bytes. The window-scale option multiplies that field by `2^shift`, where the shift runs from 0 to 14. It is negotiated only in the SYN and SYN-ACK, and it allows receive windows up to about 1 GiB. Consider a 100 Gb/s link with a 1 ms RTT. Its BDP is 12.5 MB, so the shift must be at least 8. If a firewall strips TCP options on the SYN, the window is capped at 64 KiB. That limits throughput to about 524 Mb/s.
</details>

<details>
<summary>11. Define Bandwidth-Delay Product (`BDP`), calculate `BDP` for `10 Gb/s` at `70 ms` RTT, and calculate the maximum throughput of a `4 MB` window over `70 ms` RTT.</summary>

The BDP is bandwidth times RTT, `BDP = bandwidth * RTT`. It is the amount of data that must be in flight at once to keep the pipe full. Take 10 Gb/s, which is 1,250 MB/s, with an RTT of 70 ms, or 0.070 s. Then `BDP = 1,250 MB/s * 0.070 s = 87.5 MB`. A single connection with only a 4 MB window over the same 70 ms RTT can reach at most `window / RTT = 4 MB / 0.070 s = 57.14 MB/s = 457.1 Mb/s`. That is under 5% of the 10 Gb/s link.
</details>

<details>
<summary>12. How do `net.ipv4.tcp_rmem`, `tcp_wmem`, and `tcp_moderate_rcvbuf` work in Linux, and why shouldn't applications hardcode `SO_RCVBUF`?</summary>

`tcp_rmem` and `tcp_wmem` set the minimum, default and maximum socket buffer sizes, in bytes. On high-BDP WAN paths you raise the maximum. For example, you might raise it from 6 MiB to 134217728 bytes, which is 128 MiB. With `tcp_moderate_rcvbuf = 1`, the kernel autotunes each connection's receive buffer up to `tcp_rmem[2]`, based on the measured BDP. If an application calls `setsockopt(SO_RCVBUF)`, it turns autotuning off for that socket. A hard-coded size can then be too small for a high-BDP flow, or too large and waste RAM across idle sockets.
</details>

<details>
<summary>13. Trace TCP Slow Start, Congestion Avoidance (`AIMD`), and the difference between Tahoe and Reno on loss.</summary>

In slow start, which begins at IW10, or 10 MSS, `cwnd` grows by 1 MSS for every ACK. That doubles it every RTT, until `cwnd` reaches `ssthresh` or a loss happens. Above `ssthresh`, congestion avoidance adds 1 MSS per RTT. This is additive increase. On loss, it cuts `cwnd`, which is multiplicative decrease. Together they form AIMD. On 3 duplicate ACKs, Tahoe sets `ssthresh = cwnd / 2` and resets `cwnd` to 1 MSS, then restarts slow start. Reno sets `cwnd = ssthresh = cwnd / 2`, enters fast recovery and stays in congestion avoidance.
</details>

<details>
<summary>14. Why did `CUBIC` replace `Reno` as the Linux default congestion control algorithm?</summary>

Take a high-BDP path, such as 10 Gb/s at 100 ms RTT, where the BDP is about 85,000 segments. Reno adds 1 MSS per RTT after a loss. It takes thousands of RTTs, or minutes, to climb back to `W_max`. CUBIC, defined in RFC 8312, cuts `cwnd` by `β = 0.7` on loss. That is a 30% cut instead of 50%. Its window grows as a cubic function of the time since the last loss. It climbs toward the previous `W_max`, levels off cautiously there, and then speeds up to probe for more bandwidth. That growth does not depend on RTT.
</details>

<details>
<summary>15. How does Google's `BBR` differ from loss-based algorithms (`Reno`/`CUBIC`), and when is `BBR` used?</summary>

Loss-based algorithms, Reno and CUBIC, fill switch and router queues until packets drop. That causes bufferbloat, which means high queueing latency on deep-buffered links. It also collapses throughput when random loss, which is not congestion, hits a WAN or wireless link. BBR, short for Bottleneck Bandwidth and Round-trip propagation time, is model-based. It measures the bottleneck delivery rate, `BtlBw`, and the minimum RTT, `RTprop`. It paces packets at `BtlBw` with the `fq` qdisc, and it keeps in-flight data near `1–2 * BDP` without waiting for drops. BBR suits WAN egress and cross-region dataset transfers.
</details>

<details>
<summary>16. How do `ECN` and `DCTCP` work inside a data center, and why does TCP struggle with AI collective incast?</summary>

With ECN, enabled by `net.ipv4.tcp_ecn = 1`, switches set the Congestion Experienced bits, `CE = 11`, in the IP header once a queue passes a shallow threshold. The receiver echoes `ECE` in the TCP header. DCTCP scales the sender's `cwnd` back smoothly, in proportion to the fraction of marked packets. That keeps switch queues nearly empty. Without ECN or DCTCP, synchronized many-to-one bursts, called incast, overflow shallow switch buffers. The result is packet drops and 200 ms RTOs. That is why GPU clusters move collective traffic onto lossless RDMA, InfiniBand or `RoCEv2` with PFC and DCQCN.
</details>

<details>
<summary>17. How do you read `ss -ti` output to determine whether a slow TCP connection is limited by the network, the receiver, the send buffer, or the application?</summary>

Run `ss -ti dst <peer>`. Each limit leaves its own signature. `cwnd_limited` with a small `cwnd` and rising `retrans:cur/total` points to network loss or congestion. `rwnd_limited` with a small peer window, or `win 0` in `tcpdump`, points to a slow receiving application or a small receiver `tcp_rmem`. `sndbuf_limited` with a full local `Send-Q` points to the sender's buffer, set by `tcp_wmem`. `app_limited` with an empty `Send-Q` points to a sending application that is not producing bytes fast enough.
</details>

<details>
<summary>18. Why does `tcpdump` on a sending Linux host often report `[bad tcp cksum]` and `64 KiB` segments?</summary>

Because `libpcap`, which `tcpdump` uses, taps outgoing `sk_buff` packets in the kernel before they reach the NIC hardware. With TX checksum offload (`tx-checksumming`), the kernel leaves a partial checksum, and the NIC computes the real TCP checksum on the wire. So a capture on the sending host can show `[bad tcp cksum]`. With TSO and GSO, and GRO on receive, the kernel hands a single 64 KiB super-segment to the NIC. The NIC cuts it into 1460-byte MSS frames in hardware. That is why your captures show 64 KiB segments.
</details>

<details>
<summary>19. What do `net.ipv4.tcp_slow_start_after_idle = 0` and `net.ipv4.tcp_notsent_lowat` tune?</summary>

By default, `tcp_slow_start_after_idle = 1`. Linux then resets a connection's `cwnd` to the initial window after the connection has sat idle for one RTO. That hurts bursty, long-lived connections such as gRPC streams, persistent HTTP/2 pools and storage RPCs. If you run any of these, this setting matters to you. Setting `tcp_slow_start_after_idle = 0` keeps `cwnd` across idle gaps. `tcp_notsent_lowat`, for example set to 131072 bytes, limits how many unsent bytes the application can queue in the kernel send buffer once `cwnd` is full. That reduces sender-side bufferbloat.
</details>

<details>
<summary>20. Why was `QUIC` (`RFC 9000`) built on top of `UDP`, and what four TCP limitations does it solve?</summary>

QUIC runs over UDP so that its encrypted transport headers can pass through existing NATs and firewalls without being ossified or stripped by middleboxes. Running over UDP also lets the transport be updated in user-space libraries, without waiting for kernel upgrades. It fixes four TCP limits. First, it combines the transport and TLS 1.3 handshakes, taking 1 RTT, or 0-RTT on resumption, instead of 2 to 3 RTTs. Second, its streams are independent, so one stream's loss does not block another. Third, connection IDs allow migration across IP and port changes. Fourth, monotonic packet numbers remove the RTT ambiguity caused by retransmissions.
</details>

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

The header is 8 bytes. There is no connection, no ordering, no retransmission, and no flow or congestion control. Each datagram arrives whole or not at all. A `recvfrom` call returns exactly one datagram, so message boundaries survive. TCP's byte stream does not keep them. The checksum covers the header, the data and an IP pseudo-header. It is optional in IPv4, where 0 means no checksum, and mandatory in IPv6.

Datagrams up to 65,507 bytes are possible, but anything above the path MTU gets fragmented at IP. A single lost fragment loses the whole datagram, which is like a postcard torn in pieces where one missing piece makes the rest useless. Well-behaved UDP applications therefore keep datagrams under the MTU. DNS used 512 bytes historically, EDNS(0) negotiates larger sizes, and QUIC aims for 1200 bytes or more.

**When should you pick UDP?** UDP fits small request and response traffic, such as DNS, NTP, DHCP, SNMP and syslog. It also fits latency-critical real-time media such as RTP, where a late packet is useless. Multicast and broadcast discovery use it too. UDP is also the carrier for protocols that bring their own reliability and congestion control: QUIC, RoCE v2 (where the NIC implements reliability), WireGuard, VXLAN and Geneve tunnels, game networking and metrics such as StatsD.

The catch is that the application has to supply what TCP would have supplied. That means retries and timeouts, sequence numbers, rate limiting and congestion control. If you choose UDP, you accept the job of building those parts yourself, or of picking a protocol such as QUIC that already did. Unbounded UDP senders can overwhelm a network, which is why some operators rate-limit UDP.

**UDP sockets are cheap, but the kernel can drop datagrams without telling you.** You `bind` a port and `recvfrom` from any sender. When a socket's receive buffer overflows, the kernel silently drops datagrams. Picture a postbox that is full: the postman simply throws away the next letters. You can see that in `netstat -su` as `receive buffer errors`, or in `nstat` as `UdpRcvbufErrors`. The fix is to raise `net.core.rmem_max` and set `SO_RCVBUF`. You can inspect the sockets with `ss -u -a -m`.

UDP has no "connection refused" of its own. A datagram sent to a closed port makes the host reply with ICMP port unreachable. A *connected* UDP socket reports that reply as `ECONNREFUSED` on its next call. Otherwise the sender never finds out. Firewalls and NATs track UDP flows by timeout, typically 30 to 180 seconds. Long-idle UDP sessions, such as VPNs and QUIC, therefore need keepalives, small messages that keep the firewall from forgetting the flow.

The commands below cover the common checks, from sending a single datagram by hand to measuring loss at a chosen rate.

```bash
nc -u -l 5000                         # UDP listener
echo hi | nc -u 10.0.0.5 5000         # send a datagram
ss -uanp                              # UDP sockets
nstat -az | egrep 'Udp(InErrors|NoPorts|RcvbufErrors|SndbufErrors)'
iperf3 -s ; iperf3 -c 10.0.0.5 -u -b 1G -l 1400 -t 10     # UDP throughput, loss %, jitter
```

`iperf3 -u` reports loss and jitter at the receiver, so it shows you the rate at which a path starts to drop. Jitter is the variation in delay between packets. Run the test at the rate your application really uses, or the loss you measure will not mean much. A full-rate UDP test that shows 0% loss in a lab but more than 1% in production usually points at a policer, a shallow buffer or an unexpected bottleneck link on the path.

### 2. ICMP: the network layer's error and diagnostic channel

Suppose a firewall team wants to block "all ICMP" to tighten things up. It sounds sensible, because ping is the thing people associate with ICMP. Before you agree, you need to know what ICMP is for. ICMP (RFC 792; ICMPv6 RFC 4443) rides directly on IP as protocol 1, and ICMPv6 uses next-header 58. It reports errors about *other* packets, and it carries diagnostic queries. Each message has a type and a code. For errors, it quotes the start of the offending packet, so the sender can match the error to a flow. Think of it as the network's way of returning a letter marked "undeliverable, and here is why".

The two tables below list the types you will meet most often. The IPv4 table comes first.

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

Notice that type 3 code 4 is the one that makes Path MTU Discovery work. Without it, a sender has no way to learn a smaller MTU. That one small message is the reason a blanket block is dangerous.

**Some ICMP messages must never be blocked.** In IPv4, that means type 3 code 4, which fragmentation needs, along with type 11 and type 3 in general. In IPv6, it means types 1, 2, 3 and 4. It also means all neighbour discovery. Neighbour discovery is types 133 to 137. Block these and the network breaks. You get no addresses, no neighbours and no PMTUD. Blanket "drop all ICMP" firewall policies are a recurring cause of mysterious large-transfer hangs. It is fine, and common, to rate-limit ICMP and to block echo from outside.

Hosts and routers also limit how fast they generate ICMP, because an unlimited flood of error messages could itself cause trouble. On Linux, that is controlled by `net.ipv4.icmp_ratelimit` and `icmp_ratemask`. Routers deprioritise ICMP that they handle on the control plane. This changes how you read a traceroute. A hop that shows `* * *`, or high latency at one hop with normal latency after it, is usually control-plane rate limiting. It is not a real problem. The router is busy forwarding real traffic and treats your probe as low priority.

Before you block any ICMP type on a firewall, check which of the types above it would break.

### 3. ping

Your first instinct, when a node stops answering, is to run `ping`. It sends ICMP echo requests (type 8) and reports the echo replies (type 0). It is the network equivalent of calling out "are you there?" From that exchange you learn three things: whether the target is reachable, how long a round trip takes, and whether any packets are lost.

```bash
ping -c 4 10.0.0.5                       # 4 probes
ping -c 100 -i 0.2 host                  # faster interval (root may use smaller); summarises min/avg/max/mdev
ping -s 1472 -M do 10.0.0.5              # payload 1472 + 8 ICMP + 20 IP = 1500; -M do sets DF: MTU test
ping -I eth1 10.0.0.5                    # force source interface/address (-I 10.0.0.45)
ping -6 2001:db8::5 ; ping -6 -I eth0 fe80::1     # IPv6, link-local needs the interface
ping -f -c 100000 host                   # flood (root, lab only)
ping -D -O 10.0.0.5                      # timestamps; report outstanding replies
```

The reply line `64 bytes from 10.0.0.5: icmp_seq=1 ttl=62 time=0.31 ms` tells you more than it seems to. The TTL shows roughly how many hops away the target is. Linux starts packets at 64, Windows starts at 128, and network gear starts at 255. A TTL of 62 on a Linux host means 64 minus 62, which is 2 routers. Variation in round-trip time, shown as `mdev`, hints at queueing, which is packets waiting in line inside a device.

When `ping` fails, the message tells you where to look, if you read it carefully. `Destination Host Unreachable` from your own address means ARP or NDP failed on the local subnet. The same message coming from a router means that router had no route. `Destination Net Unreachable` and `Packet filtered` point to routing or to a filter. `Request timeout`, or no output at all, means the packet was dropped silently somewhere.

Think of a concrete case. You ping a server on your own subnet and get `Destination Host Unreachable` with your own address as the source. The reply came from yourself, not from a router, so your host gave up asking for the neighbour's MAC address. That points at ARP or NDP on the local link, not at routing. The same words from a router's address would point somewhere else entirely, which is why the source of the message matters as much as the message.

Ping has limits you need to keep in mind. ICMP can be treated differently from your real traffic. It may get low priority, be blocked, be rate limited, or take different paths with different ECMP hashing. So a successful ping does not prove that an application can connect. Test the real port with `nc -zv host 443` or `curl -v`. A failed ping does not prove the host is down either. Ping answers only one narrow question, whether ICMP echo gets through.

On a cluster, `ping` has a few practical jobs. Use `fping -a -g 10.0.0.0/24` or `fping -f hosts` to sweep nodes quickly. Run `ping -c 3 <peer rail IP> -I <rail NIC>` to prove that each rail works. And `ping -M do -s 8972 <peer>` verifies 9000-byte jumbo paths end to end.

Before you call a node down, ping it, and then test the port your application actually uses.

#### Reading ping output

`ping` is often the first tool to reach for when a host seems dead. It sends ICMP echo requests, and a host set to reply sends back an echo response. By default, it sends one packet per second. A closer reading of one real output shows how much it can say.

Run `ping 10.23.2.1` and you see lines like these, from a wireless network:

```
PING 10.23.2.1 (10.23.2.1) 56(84) bytes of data.
64 bytes from 10.23.2.1: icmp_req=1 ttl=64 time=1.76 ms
64 bytes from 10.23.2.1: icmp_req=2 ttl=64 time=2.35 ms
64 bytes from 10.23.2.1: icmp_req=4 ttl=64 time=1.69 ms
64 bytes from 10.23.2.1: icmp_req=5 ttl=64 time=1.61 ms
```

The first line means 56 bytes of data, or 84 bytes with headers. Each reply carries a sequence number (`icmp_req`) and a round-trip time (`time`). The returned size is the request size plus 8 bytes. The packet contents do not matter for diagnosis.

Watch the sequence numbers. A gap, such as the jump from 2 to 4, usually means a connectivity problem, because one request or reply went missing. Packets should not arrive out of order, because `ping` sends only one a second. A reply taking more than 1,000 ms means the link is extremely slow. If the destination cannot be reached, the last router that sees the packet returns an ICMP "host unreachable" message.

On a wired LAN you should see no loss and very low round-trip times. Some internet hosts disable echo replies for security, so a site can load while `ping` gets no answer. Use `-4` or `-6` to force IPv4 or IPv6.

### 4. traceroute, tracepath and mtr

![traceroute, mtr and Path MTU Discovery](/img/linux-prelims/63e-traceroute-mtu.jpg)

*Figure: Path discovery tools and MTU, MSS, fragmentation and PMTUD.*

A user says the service is slow, and you suspect a router somewhere along the path. `traceroute` finds that path for you, one router at a time. It uses an old trick: it sends probes with an increasing TTL (IPv4) or hop limit (IPv6). Each router that decrements the TTL to 0 returns ICMP time exceeded (type 11), and that reply reveals the router's address. The first probe dies at the first router, the second at the second router, and so on, so each router introduces itself in turn. The destination answers in its own way. It sends ICMP port unreachable for UDP probes, an echo reply for ICMP probes, and SYN-ACK or RST for TCP probes.

The diagram below shows three probes, one TTL at a time.

These are the variants you will use most. Each one sends a different kind of probe, and that matters when a firewall treats the probes differently.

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

Reading the output correctly takes a few rules, and they save you from false alarms. A `* * *` at one hop only means that router does not send TTL-exceeded replies, or it rate-limits them. That matters little if the later hops respond. High latency at one hop, with low latency after it, is control-plane deprioritisation of ICMP at that hop. Only a latency or loss that persists all the way to the destination is real.

A short example shows the rules at work. Suppose a trace shows eight hops. Hop five prints `* * *`, but hops six, seven and eight reply normally. Nothing is wrong at hop five. That router simply declined to answer the probes. Now suppose hop five shows a sudden jump in loss and every later hop shows the same loss. That pattern is real, and the trouble begins at hop five or just after it.

Loss at an intermediate hop is rate limiting if the loss does not carry on to the final hop. Loss that starts at hop N and continues to every later hop is genuine. It sits at or after hop N. In the `mtr` pattern from exercise 3, one hot hop followed by clean hops is noise, while a step that persists is a real fault.

Asymmetric paths can mislead you. Traceroute shows only the forward path. The return path can differ, and the reported round-trip time includes it. For serious analysis, run `mtr` from both ends, so you see both directions.

ECMP and load balancers can make a trace look wrong. Different probes may take different equal-cost paths, so you see hops from several routers or inconsistent paths. Flow-aware tools fix this by keeping the 5-tuple constant. Use `paris-traceroute`, `dublin-traceroute`, or `mtr` with fixed ports.

MPLS and tunnels can hide hops when the TTL is not propagated, or they can show label stacks. NAT and cloud networks often hide intermediate hops entirely, because virtual routers do not decrement the TTL or respond. A cloud VPC trace typically shows only the first and last hops.

Probes are small, at 60 bytes each. Problems that affect only large packets, such as MTU problems, will not show up in them. The probe passes through a link that would reject a bigger packet. For those, use `tracepath` or `ping -M do -s`.

When a trace looks wrong, check the forward path with `mtr` from both ends before you blame a router.

### 5. MTU, MSS, fragmentation and Path MTU Discovery

A file copy starts, and then it stalls. The small requests all work, and the big transfer goes nowhere. The cause is often a size limit somewhere on the path, like a narrow doorway that a small box fits through and a big one does not. **MTU** is the largest IP packet a link carries. Ethernet's default is 1500. Jumbo frames go to 9000, and switches often run at 9216 to leave room for headers. **MSS** is the largest TCP payload per segment, and TCP negotiates it from the MTU.

Here is the arithmetic, so you can check it yourself. Start with an MTU of 1500. Subtract the 20-byte IP header and the 20-byte TCP header. The result is an MSS of 1460. On IPv6 the MSS is 1440. If timestamps are on, it is 12 bytes less.

Sometimes a packet is larger than the next link's MTU. For IPv4, if the DF (Don't Fragment) bit is clear, the router splits the packet into fragments, and the destination reassembles them. Lose one fragment and you lose the whole packet. Fragments also cause trouble with firewalls, NAT and ECMP, because later fragments carry no ports. That, along with the performance cost, is why modern practice avoids fragmentation. IPv6 routers never fragment. Only the source can, through a fragment extension header.

**Path MTU Discovery (PMTUD, RFC 1191/8201)** avoids fragmentation altogether. Instead of cutting packets up on the way, the sender finds out the smallest size the whole path allows and sends only packets that fit. The sender sets DF on its packets. When a router cannot forward a packet, it replies with ICMP "fragmentation needed" (IPv4 type 3 code 4), and that reply carries the next-hop MTU. IPv6 uses ICMPv6 Packet Too Big instead. The sender lowers its path MTU estimate and caches it per destination. You can see the cache with `ip route get`, which shows `cache expires ... mtu 1400`. The sender then re-segments its data. TCP also limits the segment size through MSS negotiation at connect time.

The diagram below shows the exchange when a router has a 1400-byte egress link.

Follow the story in the diagram step by step. The sender builds a 1500-byte packet with DF set and sends it. The router sees that its next link carries only 1400 bytes, so it cannot forward the packet and must not split it. It discards the packet and sends back a small ICMP message that says "too big, the limit here is 1400". The sender reads that message, remembers 1400 for this destination, and sends the data again in smaller pieces. The whole exchange costs one lost packet and one round trip, after which the transfer runs normally.

#### The PMTU black hole

Now suppose the ICMP error is blocked. The sender never learns the limit, like a driver who is never told the bridge ahead is too low. The TCP handshake still succeeds, because its packets are tiny, and small requests pass as well. But any packet above the path MTU is dropped silently and retransmitted forever. So large transfers hang. TLS handshakes with big certificates (the ServerHello flight), SSH key exchange and `scp` of big files hang the same way. Watch for these symptoms: `ssh` connects but hangs after `SSH2_MSG_KEXINIT`, `curl https://...` hangs after `Connected`, a website loads only partly, `git clone` stalls, or a small `ping` works while `ping -s 1472 -M do` fails.

Black holes show up in VPNs, GRE, IPsec and WireGuard tunnels, VXLAN and Geneve overlays (Kubernetes CNIs), cloud interconnects such as the GCP default VPC MTU of 1460, PPPoE links and any firewall that drops ICMP.

To detect a black hole, start with a step-down test. It is the same trick as finding the widest doorway by trying smaller and smaller boxes. Try `ping -M do -s 1472 host && echo ok`. Then step down through 1452, 1432, 1400 and so on until you find the largest size that passes.

```bash
ping -M do -s 1472 host && echo ok              # step down: 1472, 1452, 1432, 1400 ... find the largest that passes
tracepath -n host                                # shows pmtu changes per hop
ip route get host                                # cached PMTU if learned
tcpdump -ni any 'icmp[icmptype]==3 and icmp[icmpcode]==4'    # are "need frag" messages arriving?
sysctl net.ipv4.tcp_mtu_probing                  # 0 off, 1 on after black hole detected, 2 always
```

`tracepath` shows the PMTU changes at each hop. `ip route get` shows any cached PMTU. `tcpdump` tells you whether the "need frag" messages arrive at all. The `tcp_mtu_probing` setting controls the fallback: 0 is off, 1 turns probing on after a black hole is detected, and 2 keeps it always on.

Fix black holes in this order of preference, from the cleanest cure to the roughest. First, make the MTUs consistent end to end. Set the same MTU on all hops in a segment, and set the overlay MTU to the underlay MTU minus the encapsulation overhead. Second, allow ICMP type 3 code 4 and ICMPv6 type 2 through every firewall. Third, clamp MSS at the tunnel or NAT gateway. You can use `iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu`, or the nftables rule `tcp option maxseg size set rt mtu`. Fourth, enable `tcp_mtu_probing=1` on the client as a safety net. This is Packetization-Layer PMTUD, defined in RFC 4821. Last, and only as a last resort, lower the interface MTU.

#### Encapsulation overhead (compute, don't guess)

Each encapsulation adds bytes to the packet, and the overlay MTU has to shrink by the same amount. It is the same logic as putting a parcel inside a bigger parcel: the outer wrapper takes up room. The table below does that arithmetic for the common cases.

| Encapsulation | Added bytes (IPv4 underlay) | Overlay MTU on a 1500 underlay | On a 9000 underlay |
|---|---|---|---|
| VXLAN | 50 (outer Ethernet 14 [often not counted] + IP 20 + UDP 8 + VXLAN 8) | 1450 | 8950 |
| Geneve (no options) | 50 (variable with options) | ~1450 | ~8950 |
| GRE | 24 (IP 20 + GRE 4) | 1476 | 8976 |
| IPIP | 20 | 1480 | 8980 |
| WireGuard | 60 (IPv4) / 80 (IPv6) | 1420 / 1400 | 8940 / 8920 |
| IPsec ESP tunnel | ~50 to 73 (varies with cipher, NAT-T adds 8) | ~1400 to 1430 | ~8930 |
| MPLS | 4 per label | 1496 per label | |

Read each row as the underlay MTU minus the added bytes. VXLAN adds 50 bytes. On a 1500 underlay that leaves 1450, and on a 9000 underlay it leaves 8950. Verify these numbers yourself with `ip -d link show`, which shows the `mtu` and the encapsulation device. Then test with `ping -M do`.

Kubernetes CNIs such as Calico (VXLAN or IPIP), Flannel and Cilium set the pod MTU from the underlay MTU and the overlay. A mismatch there is a top cause of "services work for tiny requests only" in clusters, covered in chapter 2.25 and Part 5. Cloud networks differ too. GCP VPC defaults to MTU 1460, and it can be configured up to 8896 for VPC. AWS supports 9001 inside a VPC, but only 1500 across the Internet and on many inter-region and VPN paths. Jumbo-frame designs therefore have to be validated path by path.

### 6. More tools

![Diagnostic tools and a layered reachability checklist](/img/linux-prelims/63f-diag-toolkit-checklist.jpg)

*Figure: More diagnostic tools and the layered reachability checklist.*

Sometimes `ping` and `traceroute` are blocked, and you still need to know whether a port answers. Firewalls often allow the traffic that matters and block the probes you would normally use. The commands below probe TCP, check ports and watch packets. Each one answers a different question, from port reachability up to the full stack.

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

`hping3` and `nping` let you test one specific TCP or UDP port path with custom flags and TTLs. They help with firewall debugging, and with traceroute through firewalls that block ICMP. Use them only on networks you own or are authorised to test.

Pick the tool that matches the question you need answered, and keep probing to networks you control.

### 7. A layered reachability checklist

Picture a node that cannot reach a service on another subnet. The temptation is to jump straight to the application logs. Work through the layers in order instead. Each step isolates one layer, and skipping ahead wastes your time. The list is the whole chapter in the order you would use it on a bad day.

1. Check A's own interface and address with `ip -br addr`. Confirm the link is up.
2. Check the local subnet and gateway. Run `ping <gateway>`, then `ip neigh`. REACHABLE or STALE, set against FAILED or INCOMPLETE, shows whether neighbour resolution worked.
3. Check the route with `ip route get <B>`.
4. Test ICMP to B with `ping -c3 B`. If that fails, run `traceroute -n B` or `mtr` to find where the packets stop.
5. Test the port with `nc -zv B 443`. A refused connection (RST) and a timeout (drop) point to different places.
6. Test large packets with `ping -M do -s 1472 B` and `tracepath B`.
7. Test the application with `curl -v`, including TLS and authentication.
8. Look at the other end. Run `tcpdump` on B and ask whether the packets arrive, whether replies go out, and on which interface.

### 9. Common mistakes

Most of these mistakes come from reading one signal too literally. A single ping, a single hop or a single counter can mislead, and the cure is to cross-check.

- Treating a failed ping as proof of an outage, when ICMP may simply be filtered. The reverse is just as wrong: a successful ping does not prove the service works.
- Believing that `* * *` or one hot hop in a traceroute means a fault.
- Blocking all ICMP and ICMPv6, then chasing PMTU black holes and IPv6 neighbour failures. The same goes for debugging an MTU problem with a default-size ping.
- Mixing MTUs on the same L2 segment or in a bond, or setting jumbo frames on hosts but not on every switch port. Forgetting to subtract the encapsulation overhead for overlays and VPNs is the same class of error.
- Assuming UDP is "faster" without accounting for loss handling, buffer drops and rate limiting.

When you catch yourself taking one of these shortcuts, go back to the checklist in section 7.

### 10. Interview angles

Use these questions to test your own understanding. Each one has a mechanism behind it, so aim to explain the mechanism and not just name the tool. A calm explanation of what the packet does at each step beats a list of commands.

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

The UDP header (RFC 768) is **8 bytes** long. It has four 16-bit fields: Source Port, Destination Port, Length and Checksum. In IPv4 the checksum is optional, and `0` means it is not computed, because the IPv4 header already has its own header checksum. In **IPv6**, the base header has no header checksum. So the UDP checksum is mandatory there. It covers the IPv6 pseudo-header, the UDP header and the payload, and it confirms the packet was not corrupted in transit.
</details>

<details>
<summary>2. How does `recvfrom()` on a UDP socket differ from `recv()` on a TCP socket, and why should UDP applications avoid datagrams larger than the Path MTU?</summary>

UDP **preserves message boundaries**. Each `recvfrom()` returns exactly one complete datagram, as sent by `sendto()`. TCP is an unstructured byte stream by comparison. An IPv4 UDP datagram can theoretically reach `65,507` bytes, which is `65535 - 20 IP - 8 UDP`. But any datagram larger than the Path MTU is fragmented at the IP layer. If **any single IP fragment** is lost, the whole UDP datagram is discarded at reassembly.
</details>

<details>
<summary>3. Name six protocols in an AI/cloud data center that run over UDP and explain why each uses UDP instead of TCP.</summary>

- **DNS** (`port 53`): a single-packet query and reply, with no three-way handshake delay.
- **NTP** (`port 123`): time synchronization, without the retransmission buffering that adds jitter.
- **DHCP** (`ports 67/68`): a broadcast bootstrap that runs before an IP address exists.
- **VXLAN** (`port 4789`) and **Geneve** (`port 6081`): they encapsulate L2 and L3 packets. The outer UDP source port gives ECMP hashing entropy, and UDP avoids TCP-over-TCP meltdown.
- **QUIC / HTTP/3** (`port 443`) and **WireGuard** (`port 51820`): modern encrypted transports, with QUIC running in user space.
- **RoCE v2** (`port 4791`): carries InfiniBand RDMA transport headers across L3 Ethernet fabrics, where reliability is implemented in NIC hardware.
</details>

<details>
<summary>4. How does a sender learn that a remote UDP port is closed, and what happens when a receiver's UDP socket buffer overflows?</summary>

A datagram that reaches a host with no socket bound to its destination port gets an **ICMP Destination Unreachable, Port Unreachable** reply. That is IPv4 type `3` code `3`, or ICMPv6 type `1` code `4`. The sender's kernel turns this into `ECONNREFUSED` only if the sender called `connect()` on its UDP socket. The `nstat` counter for this case is `UdpNoPorts`. If the receiving application reads too slowly and its socket receive buffer fills, the kernel silently drops incoming datagrams. It increments **`UdpRcvbufErrors`**, which you see in `nstat -az`. The fix is to raise `net.core.rmem_max` and `SO_RCVBUF`.
</details>

<details>
<summary>5. Why do idle UDP sessions (WireGuard, QUIC, long-running RPCs) drop through firewalls and NAT gateways, and what is the fix?</summary>

UDP has no `SYN` or `FIN` state machine. So stateful firewalls and NAT gateways track UDP flows with a **conntrack inactivity timer**, typically `30` to `180` seconds. If no packet flows inside that window, the NAT mapping expires, and later packets from the peer are dropped. The fix is for applications to send periodic **UDP keepalives**, for example every `25` seconds.
</details>

<details>
<summary>6. What extra metrics does `iperf3 -u` report that TCP `iperf3` does not?</summary>

In UDP mode (`iperf3 -c host -u -b 1G -l 1400`), the sender transmits at the target bitrate set by `-b`, with no congestion control. The receiver reports the **lost datagram count and loss percentage**. It also reports **inter-arrival jitter in ms**, computed the way RFC 3550 RTP jitter is computed. TCP mode does not give you either of these.
</details>

<details>
<summary>7. Match the key IPv4 ICMP types (`0`, `3`, `5`, `8`, `11`) and codes (`3/0`, `3/1`, `3/3`, `3/4`, `3/13`, `11/0`) to their meanings.</summary>

- Type `0`: **Echo Reply** (the `ping` response)
- Type `8`: **Echo Request** (the `ping` request)
- Type `3`: **Destination Unreachable**, with these codes:
  - Code `0`: Net Unreachable
  - Code `1`: Host Unreachable
  - Code `3`: **Port Unreachable** (a closed UDP port)
  - Code `4`: **Fragmentation Needed and DF Set** (carries the next-hop MTU for PMTUD)
  - Code `13`: Communication Administratively Prohibited (a firewall reject)
- Type `5`: **Redirect**
- Type `11` code `0`: **Time Exceeded, TTL expired in transit** (what `traceroute` relies on)
</details>

<details>
<summary>8. Which ICMPv4 and ICMPv6 messages must NEVER be blocked by a firewall?</summary>

In IPv4, **type `3` code `4`** (Fragmentation Needed and DF Set) must never be blocked. Type `3` and type `11` in general should not be blocked either. In IPv6, **type `2`** (Packet Too Big) must not be blocked. Types `1`, `3` and `4` must not be blocked either. Neither should **types `133` to `137`** (Neighbor Discovery: RS, RA, NS, NA and Redirect). Blocking `3/4` or ICMPv6 type `2` causes silent Path MTU black holes. Blocking ICMPv6 types `133` to `137` breaks IPv6 neighbor resolution, which replaces ARP. It also stops SLAAC and default-router discovery completely.
</details>

<details>
<summary>9. In `ping` output `64 bytes from 10.0.0.5: icmp_seq=1 ttl=62 time=0.31 ms`, what does `ttl=62` tell you, and what is the difference between `Destination Host Unreachable` from your own IP versus from a router?</summary>

Linux starts outgoing IPv4 packets at `TTL = 64`. Windows starts at `128`, and network gear often starts at `255`. When you see `ttl=62` in a reply, it means `64 - 62 = 2` routers decremented the TTL along the return path. If `ping` prints `From 10.0.0.15 ... Destination Host Unreachable` with your **own** local IP, then ARP or NDP failed for the target or gateway on your local link. If it prints `From 10.0.0.1 ...` with a **router's** IP, that router had no route, or it failed ARP on the remote link.
</details>

<details>
<summary>10. Why does a successful `ping` not prove an application can connect, and why does a failed `ping` not prove a host is down?</summary>

Many firewalls drop ICMP Echo (`Type 8`) while they allow TCP/443. So `ping` can fail while the service is healthy. The opposite also happens. The kernel can answer ICMP Echo in the interrupt handler, so a ping succeeds even when the application daemon has crashed. It also succeeds when a firewall blocks the TCP port. And it succeeds when the path has an MTU black hole that drops `1500`-byte TCP segments while passing `84`-byte pings. Always test the actual application protocol and port with `nc -zv` or `curl -v`, and test the full MTU with `ping -M do -s 1472`.
</details>

<details>
<summary>11. How does `traceroute` work across UDP, ICMP (`-I`), and TCP (`-T -p 443`) modes?</summary>

In every mode, `traceroute` sends probes with `TTL = 1, 2, 3` and so on. Each intermediate router decrements the TTL to `0` and replies with **ICMP Time Exceeded (Type 11 Code 0)**. By default on Linux, the probes are **UDP datagrams to high ports, starting at `33434`**. The final host replies with ICMP Port Unreachable (`3/3`). `-I` sends **ICMP Echo Requests**, and the final host replies with Echo Reply (`0`). `-T -p 443` sends **TCP `SYN` packets to port 443**. That passes firewalls that drop UDP and ICMP, and the final host answers with `SYN-ACK` or `RST`.
</details>

<details>
<summary>12. In `mtr` or `traceroute`, how do you distinguish harmless control-plane ICMP rate limiting from genuine packet loss?</summary>

Routers forward transit traffic in the ASIC data plane, and they give it priority there. They strictly rate-limit or deprioritise the ICMP Time Exceeded packets that the router CPU has to generate. So suppose hop 3 shows **`50%` loss** (or `* * *`, or high latency), while hop 4 and every hop after it show `0%` loss and normal latency. Then the loss is control-plane ICMP rate limiting at hop 3 only. Genuine forwarding loss starts at hop `N` and **persists through every later hop** to the final destination.
</details>

<details>
<summary>13. Why can traditional `traceroute` report false loops or shifting routers across an ECMP leaf-spine fabric, and how does `paris-traceroute` (or `dublin-traceroute`) fix it?</summary>

Traditional `traceroute` changes the UDP destination port on every probe. That changes the packet's **5-tuple**, so ECMP switches hash each probe onto a **different** spine or leaf path. `paris-traceroute` and `dublin-traceroute` keep the flow's 5-tuple header fields constant. They vary the UDP checksum or payload instead, so every TTL probe follows the exact same ECMP path.
</details>

<details>
<summary>14. How does `tracepath` differ from `traceroute`?</summary>

`tracepath` runs without `root` privileges, and it uses UDP probes. It sets the **Don't Fragment (`DF`)** bit on full-MTU packets. That lets you discover both the hop-by-hop router path and the **Path MTU (`pmtu`)** along the route.
</details>

<details>
<summary>15. Explain how Path MTU Discovery (`PMTUD`, RFC 1191 / RFC 8201) works and what causes a PMTU black hole.</summary>

With PMTUD, the sender sets `DF = 1` (Don't Fragment) on its outgoing packets. When a router has an egress link with a smaller MTU, such as `1400` bytes, it drops the oversized packet. It then returns **ICMP Type 3 Code 4 (`Fragmentation Needed`)**, or **ICMPv6 Type 2 `Packet Too Big`**. That message carries the next-hop MTU of `1400`. The sender caches it in the route cache, which `ip route get` shows, and uses it to re-segment. If a firewall blocks that ICMP message, the sender never learns the smaller MTU. It keeps retransmitting full-size packets that are dropped. That is a **PMTU black hole**.
</details>

<details>
<summary>16. What are the classic user-visible symptoms of a Path MTU black hole?</summary>

Small packets pass, while full-MTU packets vanish. The symptoms are these:

- TCP three-way handshakes succeed immediately, as `nc -zv` or `curl` showing `Connected to...` will show.
- Interactive `ssh` connects, but it **hangs right after `SSH2_MSG_KEXINIT`**, when the large key-exchange packets are sent.
- TLS handshakes with large certificate chains hang, and HTTP or S3 downloads hang too.
- A default 56-byte `ping` succeeds, while **`ping -M do -s 1472`** times out completely.
</details>

<details>
<summary>17. List the five ways to fix a Path MTU black hole in order of preference.</summary>

Work through these in order:

- (1) **Match MTUs end to end**, by setting overlay and tunnel interfaces to `underlay_mtu - encapsulation_overhead`.
- (2) **Permit ICMP Type 3 Code 4 and ICMPv6 Type 2** across all firewalls and security groups.
- (3) **Clamp TCP MSS at the tunnel or edge router**, with `iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu`, or with the `nftables` rule `tcp option maxseg size set rt mtu`.
- (4) Enable **Packetization-Layer PMTUD**, with `sysctl net.ipv4.tcp_mtu_probing = 1`. It is defined in RFC 4821.
- (5) As a last resort, lower the endpoint interface MTU.
</details>

<details>
<summary>18. State the encapsulation overhead and resulting inner MTU on a `1500`-byte IPv4 underlay for `VXLAN`, `Geneve`, `GRE`, `IPIP`, and `WireGuard`.</summary>

If you are on a 1500-byte IPv4 underlay:

- **`VXLAN`**: `50` bytes of overhead gives an inner MTU of **`1450`**, or `8950` on a `9000` underlay.
- **`Geneve` (no options)**: `50` bytes of overhead gives an inner MTU of **`1450`**.
- **`GRE`**: `24` bytes of overhead gives an inner MTU of **`1476`**.
- **`IPIP`**: `20` bytes of overhead gives an inner MTU of **`1480`**.
- **`WireGuard`**: `60` bytes (IPv4) or `80` bytes (IPv6) of overhead gives an inner MTU of **`1420`** or **`1400`**.
</details>

<details>
<summary>19. How do you test a `1500`-byte MTU path and a `9000`-byte jumbo MTU path using `ping`, and why do switches use `9216`?</summary>

Subtract the header sizes from the MTU before you pick a payload. For IPv4, subtract `28` bytes, which is the `20`-byte IPv4 header plus the `8`-byte ICMP header. For IPv6, subtract `48` bytes, which is the `40`-byte IPv6 header plus the `8`-byte ICMPv6 header.

- `1500` IPv4: **`ping -M do -s 1472 <host>`**, or **`-s 1452`** for IPv6.
- `9000` IPv4: **`ping -M do -s 8972 <host>`**.

Switches are configured to **`MTU 9216`**, so that `9000`-byte host packets wrapped in Ethernet, VLAN (`802.1Q`) or VXLAN headers never exceed the switch port limit.
</details>

<details>
<summary>20. State the 8-step layered reachability checklist when Host A cannot reach Service B.</summary>

Work through these eight steps, in order:

- (1) Local link and IP: `ip -br link`, then `ip -br addr`.
- (2) Local gateway ARP or NDP: `ping <gw>`, then `ip neigh`.
- (3) Route lookup: `ip route get <B>`.
- (4) L3 reachability and path: `ping -c 3 <B>`, then `mtr -n <B>`.
- (5) L4 port: `nc -zv <B> <port>`, or `traceroute -T -p <port>`.
- (6) Path MTU: `ping -M do -s 1472 <B>`, then `tracepath -n <B>`.
- (7) L7 and TLS: `curl -v https://<B>/`.
- (8) Packet capture at both ends: `sudo tcpdump -ni any host <A>`.
</details>
