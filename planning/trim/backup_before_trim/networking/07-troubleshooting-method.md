---
id: "tr-net-07"
title: "Network troubleshooting method and case studies"
sidebar_label: "7. Troubleshooting method"
sidebar_position: 7
description: "A structured troubleshooting method for networks and GPU nodes: a layered checklist, decision tables, how to bisect a path, packet-capture reading recipes and console cases."
---

# Network troubleshooting method and case studies

## 2.30 Network troubleshooting: method, models and case studies

### Basics before you start

In simple words, troubleshooting is the work of finding the one thing that stops a service from working, and fixing it without breaking anything else. This chapter gives you a method for that work. It applies to a laptop, a server, a Kubernetes node or a GPU node in a training cluster. It is written for the troubleshooting round of an SRE interview at Nebius (Token Factory), where you talk through a problem out loud as well as fix it.

Some words come up again and again in this part.

- **Symptom.** What you observe, in measurable terms. "Requests to the API time out 2% of the time" is a symptom. "The network is broken" is not, because nobody can test it.
- **Hypothesis.** A guess about the cause that you can test. Each hypothesis should predict something you can see.
- **Layer.** One level of the stack, from the cable up to the application. The layers used in this chapter are link, address, route, neighbour, firewall, DNS, transport, TLS and application.
- **Baseline.** What normal looks like on your system, such as the usual latency or the usual error count. You need a baseline before you can call a number abnormal.
- **Bisect.** To cut a path in half, test the middle, and keep the half that holds the fault. Repeat until one hop is left.
- **Packet capture.** A recording of the packets that cross an interface, usually made with `tcpdump` and read in Wireshark or `tshark`.
- **Counter.** A number that the kernel or a switch keeps and increases, such as dropped packets or retransmits. A rising counter is a fact you can compare over time.

A tiny example makes this concrete. A user says, "the web page does not load." That is a vague symptom. You narrow it to "`curl https://shop.example.com` fails after 10 seconds with a timeout." Now you can test. You run `getent hosts shop.example.com` first. If it returns the right address, you move on to the route, then to the port. Each step rules out one layer, and the method stops you from guessing.

### 1. The purpose and the components

#### Purpose first

You can check every link and every BGP session, see every light green, and still not know whether the network works. Troubleshooting is an exercise in narrowing: start with a broad, imprecise description, move to a focused one, and finally name something to change. The common failure is to narrow too fast, jump between hypotheses, and forget the overall purpose.

**A system is working only if it accomplishes what it is supposed to do.** Green gauges on each component are not enough. A cable team once insisted a repaired splice was fine because its voltage and resistance readings were correct, while the wind-speed system the splice fed could not be calibrated. The dispute lasted days, until a capacitive crosstalk test found the splice faulty. Everyone had measured what was easy to measure, not what the cable was for.

Networks work the same way. "All links up and BGP established" is not "the all-reduce reaches 90% of line rate." Define success in terms of what the application needs and measure that. That measurable target is what you check at the very end, after every fix.

Understand the business purpose too, and be honest about trade-offs. If the business asks for something impossible or very complex, explain the cost and risk instead of simply saying yes. A fix that restores service may leave a risk in place, so write the trade-off down next to the fix.

#### Components

A network is hardware (devices, cables, optics, power, cooling), software (operating systems, drivers, firmware), a control plane (protocols and policy), the specifications and designs it was built to, and the requirements of applications and the business. Nobody can hold every combination of these in their head. The remedy is abstraction by models. Before you test anything, write down the purpose and one measurable target for it.

### 2. Models

You never see the whole system at once. You work from a model, a simplified picture like a map of a city. A map showing every brick is useless, and one omitting one-way streets sends you the wrong way. Every model hides detail, so pick the right one for your question and know what it leaves out. A black box you are not allowed to understand cannot be troubleshot.

#### What models (the state of your system)

What models describe what is normal in your own system: the signal path of each application (how packets flow, queue and get processed), and the baseline (traffic by time of day, SPF run times, jitter and delay per application, ECMP balance, PFC and ECN rates, temperatures, optic power). The normal configuration lives in a source of truth. The normal reaction to events (expected convergence time, expected loss when a link fails) and your security boundaries belong here too.

A baseline is the what model in practice: write down the normal retransmit rate, latency and load on one leaf switch, and when a number moves you have a fact to compare. You learn these models only by observing repeatedly, ideally under real conditions. You cannot recognise broken without knowing normal.

Every tool has blind spots. A radar technician replaced a resistor that tested shorted and went home satisfied, which cost a second day. The real failure was an inductor in parallel with it. On a DC ohmmeter an inductor always reads as a short, so the instrument could not see it.

#### Accurate models

Accuracy means fit to purpose, not completeness. The OSI model is good for describing interfaces and building a stack, but poor for understanding what happens where and why. A model organising functions by problem fits troubleshooting better: RINA treats error control, flow control and multiplexing as things that recur at each scope. Different questions need different models: path, control plane, queues, energy and thermal, application protocol. A model should show the parts that carry the symptom and leave out the rest until the evidence asks for them.

### 3. Half-split, manipulation and simplification

![Bisecting a path](/img/tr/net-07/02-bisect-path.jpg)

*Figure 2.30.2. Halving a network path to find where packets stop.*

#### Half split and move

Hopping between models and tools at random is slow. The **half-split method** gives structure, like finding a number between one and a hundred by asking "higher or lower". Walking a long path one hop at a time takes many tests, while halving takes a handful, and the saving grows with path length.

1. Map the path of the signal through the system. The signal is something you can test: the packets of a flow, a neighbour adjacency, jitter at one point, completeness of a stream, a request.
2. Split the path roughly in half.
3. Test the signal at the midpoint. Is it correct?
4. If incorrect, move toward the source. If correct, move toward the destination.
5. Repeat on the remaining half.

At each test ask: what is the actual state here, and what should normal look like? The method forces comparison with the baseline and keeps you tied to the larger context, so you do not dive into a plausible component that is only a symptom. Choose the failing flow's path with `traceroute`, `ip route get` or an ECMP-aware `mtr`, capture at the midpoint with a packet capture or counters, then bisect. Example: for a flow failing between spine and host, test at the leaf. If its counters show the packet arrived and left, the fault is past the leaf, toward the host. If it never left, the fault is before it, toward the spine.

#### How to bisect a path with ping, traceroute, mtr and tcpdump

In simple words, bisecting a path means testing the two ends, then testing the middle, and keeping the half that is broken. You need four tools for it. `ping` tells you whether a host answers. `traceroute` or `tracepath` lists the hops. `mtr` measures loss and delay at every hop over time. `tcpdump` shows what really left and arrived at each end.

1. Write down the path. Run `ip route get 10.0.0.5` on the client, then `traceroute -n 10.0.0.5` or `tracepath -n 10.0.0.5`. Note the hops and the address of each one.
2. Test the two ends first. Run `ping -c 5 10.0.0.5` from the client, and run `sudo tcpdump -ni any -c 20 'icmp'` on the target while you ping. If the echo requests arrive and no replies leave, the fault is on the target. If nothing arrives, move on.
3. Test the middle. Pick the hop in the middle of the list, for example hop 4 of 8. Run `ping -c 20 -i 0.2 <hop 4 address>` and `mtr -n -r -c 100 10.0.0.5`. Loss that starts at a hop and continues to the target is real loss on the path. Loss only at one middle hop, with the last hop clean, is usually a router that limits its ICMP replies.
4. Capture at both ends at the same time. On the client run `sudo tcpdump -ni any -c 50 'host 10.0.0.5 and port 443' -w /var/tmp/client.pcap`. On the target run the same filter with the client address. Compare the two files. Ask four questions: did the SYN leave the client, did it arrive at the target, did the reply leave the target, and did the reply arrive at the client.
5. Decide and halve again. If the request leaves the client and arrives at the target, but no reply goes out, the fault is on the target or in its local firewall. If the request never arrives, the fault is on the path between the two ends. Take the half that holds the fault and repeat from step 3.

#### Manipulation: from correlation to causation

Sometimes a symptom coincides with an event, such as jitter starting each time SPF runs on router E. Correlation is not causation. To establish cause, **manipulate one variable while holding the others constant**: reproduce the suspected trigger on purpose (flap the same link to cause the SPF event, or replay the same traffic) and measure the signal. If the effect follows, you have a lever. If not, the correlation was a coincidence or a symptom of a deeper cause. Manipulation also teaches how a model behaves (change QoS on a test flow path and watch the application). Reality is messier: causes interact and some cannot be reproduced, so you sometimes accept a correlation and try changes in order of safety and likelihood. The closer you stay to controlled manipulation, the faster and more certain the diagnosis.

#### Simplify before testing

With many parallel paths, variables and layers, remove components until the problem goes away or only a minimal working set remains: disable ECMP to one path, drain a spine, turn off an optional feature, shift traffic to a single rail, bypass the load balancer, test on loopback or in a namespace. If the problem disappears early you have two suspects: the removed component, or a positive feedback loop or control-plane state velocity. Add components back one at a time until the problem returns (a built-in manipulation test). If it persists to the minimum, you have narrowed it hugely. Reducing redundancy during an outage feels wrong, so do it only where safe: drain rather than cut, under change control, and restore what you removed.

### 4. A practical workflow

![Layered method](/img/tr/net-07/01-layered-method.jpg)

*Figure 2.30.1. The layered method, bottom up, with one command per layer.*

At night the order of your first steps matters. An engineer who changes settings at once destroys the evidence. One who writes down the symptom, saves the counters, then changes one thing loses minutes and keeps the story.

1. **Stabilise and scope.** Who is affected, since when, what changed (deploys, config, firmware, traffic, season), is any data at risk? Name an incident lead and a communication channel, and keep a timeline.
2. **Define the symptom in measurable terms**, e.g. "rank 37 to rank 112 all-reduce latency rose from 1.2 ms to 40 ms starting 02:13", and include what works, since the negative space is often most informative.
3. **Form hypotheses from your models**, ranked by likelihood and cost of testing. Prefer cheap, safe, discriminating tests.
4. **Half-split along the signal path**, collecting evidence at each point with counters, captures, logs, telemetry.
5. **Manipulate to confirm the cause**, and simplify where that helps.
6. **Apply the immediate fix**, verify it with the purpose metric, and communicate.
7. **Finish with the permanent fix** and the learning.

Generic aids: work bottom-up (physical → link → network → transport → application) when many things fail at once or after a hardware change (physical problems are the cheapest to rule out), top-down when only one application misbehaves. Divide and conquer (half-split) for long paths. Follow the path of the actual flow end to end, including NAT, overlays and load balancers. Compare with a working peer by diffing a good node against a bad one (configs, firmware, `ethtool`, sysctls, routes, counters): configuration drift is the most common root cause in fleets. Change one thing at a time and revert failed experiments. Use the packet, because a capture beats opinion.

#### The layered method, from link to application

The layered method is the workflow above turned into a fixed order of checks. Work up one layer at a time. Stop at the first layer that fails, fix it, and only then go higher. Each layer asks one question and uses one or two commands to answer it.

1. **Link.** Is the interface up and carrying frames? Run `ip -br link` and `ip -s link show dev eth0`. Look for the state UP and for rising errors or drops. On a fibre or copper port, `ethtool eth0 | grep -i 'link detected'` should say yes.
2. **Address.** Does the host have the right address on the right interface? Run `ip -br addr`. A missing address, or a /32 where you expected a /24, explains many "cannot reach the subnet" tickets.
3. **Route.** Which interface and which gateway will the packet use? Run `ip route get 10.0.0.5` and `ip route show`. The answer should name the expected interface and gateway. If the answer is "unreachable" or the default route is missing, stop here.
4. **Neighbour.** Does the next hop answer link-layer discovery? Run `ip neigh show 10.0.0.1`. REACHABLE, STALE or DELAY is healthy. FAILED or INCOMPLETE means ARP (for IPv4) or NDP (for IPv6) got no reply, so look at the VLAN, the cable and the far end.
5. **Firewall.** Does a rule or a security group allow the traffic? Run `sudo nft list ruleset | grep -n 443` or `sudo iptables -S`, and read the packet counters with `sudo iptables -vnL`. A rule with a rising counter is the one that is dropping or rejecting.
6. **DNS.** Does the name resolve to the right address? Run `getent hosts api.example.com` (the path programs use) and `dig +short api.example.com`. If the name fails here but the IP works in step 7, the fault is DNS, not the network.
7. **Transport.** Does the TCP handshake complete? Run `nc -zv -w 3 10.0.0.5 443`. "succeeded" means the handshake finished. "refused" means the host answered with a reset. A timeout means the SYN got no reply.
8. **TLS.** Does the secure handshake and the certificate work? Run `openssl s_client -connect api.example.com:443 -servername api.example.com` and read the verify result at the end.
9. **Application.** Does the request get the right answer? Run `curl -v https://api.example.com/health`. Each line of the verbose output belongs to a layer, so the first missing line tells you which layer failed.

#### Symptom-to-command decision table

![Symptom to command](/img/tr/net-07/03-symptom-to-command.jpg)

*Figure 2.30.3. Ten common symptoms and the first commands to run.*

Use this table when a ticket arrives and you do not yet know the layer. Start with the row that matches the symptom, run the command, and read the meaning.

| Symptom | First command | What the output tells you |
|---|---|---|
| The name does not resolve, but the IP works | `getent hosts name` and `dig +short name` | An empty answer or NXDOMAIN points to DNS. A SERVFAIL or a timeout points to a resolver that is down or cannot reach upstream |
| Ping to an IP fails at once | `ip route get <ip>` and `ip neigh show <gateway>` | "Network is unreachable" means no route. A FAILED neighbour means the next hop never answered |
| TCP connect is refused at once | `ss -tlnp` on the server | Nothing listens on the port, or the listener is bound only to 127.0.0.1 |
| TCP connect times out | `nc -zv -w 3 <ip> <port>` and a SYN capture on the server | A SYN that never arrives points to the path or an upstream firewall. A SYN that arrives with no reply points to the server or its local firewall |
| Small requests work, large ones hang | `ping -M do -s 1472 <ip>` and `tracepath -n <ip>` | "Frag needed" with an MTU value confirms a smaller path MTU. Silence with ping working at small sizes suggests a black hole |
| Transfer is slow on a healthy link | `ss -ti` on the sender | `rwnd_limited` points to the receiver. `cwnd` with rising `retrans` points to loss. `sndbuf_limited` points to the local sender |
| Loss comes and goes | `mtr -n -r -c 200 <ip>` | Loss that continues to the last hop is real. Loss at one middle hop only is usually ICMP rate limiting |
| Works from host A but not host B | `diff` the two hosts' `ip route`, `ip rule`, resolv.conf and firewall output | A difference in output is the cause, or the clue to it |
| TLS handshake fails | `openssl s_client -connect <host>:443 -servername <host>` | An expired date, a missing intermediate or a wrong name in the certificate |
| Connect works, HTTP returns 401, 403 or 5xx | `curl -v` on the request | The network is fine. The fault is in the application, the proxy or authentication |
| Connections pile up on a server | `ss -tan state close-wait` and `ss -tan state time-wait` counts | Many CLOSE-WAIT is an application leak. Many TIME-WAIT on a client is port exhaustion |
| Drops that start under load | `nstat -az`, `ethtool -S <nic>` and `conntrack -S` | A rising ListenOverflows, rx_missed or insert_failed counter names the queue or table that is full |

### 5. The diagnostic kit

Keep one standard, scripted, read-only collector so anyone can gather the same evidence in under a minute on any node and attach it to the ticket, without changing the state you are trying to explain.

```bash
#!/bin/bash
# netdiag.sh: read-only network evidence collector (run as root); output to /tmp/netdiag-$(hostname)-$(date +%s)
out=/tmp/netdiag-$(hostname)-$(date +%Y%m%d-%H%M%S); mkdir -p $out; cd $out
{ date; uname -a; uptime; } > sys.txt
ip -br link > ip-link.txt; ip -br addr > ip-addr.txt; ip -d link > ip-link-detail.txt; ip -s -s link > ip-link-stats.txt
ip route show table all > routes.txt; ip -6 route show table all > routes6.txt; ip rule > rules.txt; ip neigh > neigh.txt
ss -s > ss-summary.txt; ss -tanpi > ss-tcp.txt; ss -uanp > ss-udp.txt; ss -tlnp > ss-listen.txt
nstat -az > nstat.txt; cat /proc/net/softnet_stat > softnet.txt; cat /proc/net/dev > netdev.txt
for i in $(ls /sys/class/net | grep -v '^lo$'); do { echo "== $i"; ethtool $i; ethtool -i $i; ethtool -S $i; ethtool -g $i; ethtool -k $i; ethtool -c $i; ethtool -l $i; ethtool -m $i; } > ethtool-$i.txt 2>&1; done
sysctl -a 2>/dev/null | egrep '^net\.(ipv4|ipv6|core|netfilter|bridge)' > sysctl-net.txt
nft list ruleset > nft.txt 2>&1; iptables-save > iptables.txt 2>&1; conntrack -S > conntrack-stats.txt 2>&1; conntrack -C >> conntrack-stats.txt 2>&1
tc -s qdisc > tc-qdisc.txt; tc -s class show > tc-class.txt 2>&1
cat /etc/resolv.conf > resolv.txt; resolvectl status > resolved.txt 2>&1; cat /etc/hosts > hosts.txt
lspci -vv 2>/dev/null | egrep -A3 -i 'ethernet|infiniband|mellanox|nvidia' > lspci-net.txt
dmesg -T | egrep -i 'link|eth|mlx|nic|conntrack|drop|reset|timeout|xid|error' | tail -500 > dmesg-net.txt
journalctl -k --since "-1h" --no-pager > journal-kernel-1h.txt 2>&1
ibstat > ibstat.txt 2>&1; rdma link > rdma-link.txt 2>&1; rdma statistic > rdma-stats.txt 2>&1; nvidia-smi topo -m > gpu-topo.txt 2>&1; nvidia-smi -q -d PERFORMANCE,CLOCK > gpu-q.txt 2>&1
mpstat -P ALL 1 3 > mpstat.txt 2>&1; cat /proc/interrupts > interrupts.txt; cat /proc/softirqs > softirqs.txt
tar czf $out.tgz -C /tmp $(basename $out) && echo "$out.tgz"
```

Alongside it, run tools on demand: `mtr -n -r -c 100` (repeated probes show loss that stays in one row, pointing at the hop that owns it), `tracepath`, `ping -M do -s N`, a short truncated `tcpdump` with a filter (the packet-capture recipes below show how to read one), `iperf3` and `ib_write_bw` between pairs, `nccl-tests` per rail, and the eBPF tracing tools `tcplife`, `tcpretrans` and `tcpdrop`, which follow TCP sessions, retransmits and drops per process. On the switch check `show interface counters errors`, PFC, ECN and queue drops, optics DOM, BGP and BFD state, LLDP. Attach the archive to the ticket before anyone changes the node.

#### Comparing a working and a failing host

![Working vs failing host](/img/tr/net-07/05-working-vs-failing.jpg)

*Figure 2.30.5. Capture the same state on both hosts and diff it.*

The fastest test in a homogeneous fleet is often a diff. Run the same read-only commands on a good node and on the bad node, save each output to a file, and diff the two files. Every line that differs is a candidate cause. Run it in a new empty directory so the output files do not mix.

```bash
work=$(mktemp -d); cd $work
for h in good-node bad-node; do
  ssh $h 'ip -br addr; ip route; ip rule; cat /etc/resolv.conf; ethtool -k eth0 | head -30; sysctl net.ipv4.tcp_mtu_probing net.ipv4.conf.all.rp_filter' > $h.txt 2>&1
done
diff good-node.txt bad-node.txt
```

A difference in the MTU line, a missing `ip rule`, a different `rp_filter` value, or a different resolver is a likely cause. A difference you cannot explain is still worth a note, because it may be the second cause. Keep the list short, and test each difference with one change at a time.

### 6. Decision trees

A decision tree turns a vague complaint into a short series of yes/no questions and keeps you from skipping cheap checks while reaching for clever ones.

#### Connectivity: "A cannot reach B"

Start with scope: every client, or only A? If only one client fails, the fault is near that client or on its path, which removes half the tree. Then follow the branches. A refusal (RST) points to a firewall reject or wrong port or address. A timeout means a packet was lost, so half-split the path and capture at the midpoint and both ends. If the connection works, the problem is higher up: DNS, TLS, authentication or the application.

#### Performance: "slow", "stalls", "low throughput"

1. **Quantify.** Measure throughput, latency percentiles and retransmit rate against the baseline and the theoretical limit (line rate, BDP).
2. **Find the limit.** `ss -ti` limiter flags (cwnd-, rwnd-, sndbuf-, app-limited), then CPU (`mpstat`, `top -H`, softirq), memory, disk, NIC (`ethtool -S` drops, pause), switch queues, PFC, ECN, MTU, congestion control.
3. **Find the segment.** Test pairs along the path with `iperf3` or `ib_write_bw`, halving each time, per rail and per direction.
4. **Loss or latency?** Retransmits (`nstat`, `tcpretrans`), RTT (`ss -ti`, `ping`), jitter, ICMP and TTL.
5. **One flow or all?** Look for ECMP hash collisions, elephant flows, single-core limits.
6. **Compare with a healthy node.**

#### Intermittent faults

An intermittent fault is gone by the time you look, so start recording before it appears: ring-buffer captures (`-C -W`), continuous telemetry, `ping -D -i 0.2` with timestamps, `mtr --report` loops, scheduled `ss` and `nstat` snapshots, switch syslog and counters, all lined up by time. A probe that timestamps every failure turns a feeling into a pattern.

Then look for the pattern. Periodic faults often sit on a timer (30 s, 60 s, 5 min, 1 h): cron jobs, backups, garbage collection, DHCP renewals, conntrack timeouts, BGP dampening, certificate or token expiry. Also check whether the fault follows load, temperature or specific hosts. Intermittent faults are usually capacity limits (a rising count flattening at a ceiling), timeouts (a fixed delay), flaps (state changes in logs), or one bad member of an ECMP or LAG set (one device in the counters that others do not show, and only traffic hashing onto the bad path fails).

#### Symptom-to-command decision table

The decision table above is the quick version of this tree. Use the tree when you need the reasoning behind each branch, and the table when you need the first command in a hurry.

### 7. Case studies

![Eight incidents](/img/tr/net-07/04-eight-incidents.jpg)

*Figure 2.30.4. The eight classic incident patterns and their first checks.*

Each case follows the same shape: symptom, investigation, diagnosis, resolution, lesson. On a first pass, stop after the symptom and write your first three checks, then compare with what found the problem.

#### Case 1: SNAT port exhaustion

Microservices in a private subnet intermittently time out connecting to an external managed database. The database is healthy and CPU is low. The NAT gateway's `dmesg` shows no conntrack drops, so the table is not the problem. About 5,000 containers connect through one NAT IP to one database IP and port, and a single source IP has about 60,000 usable ephemeral ports per destination IP and port. Once those run out, new connections get no mapping and time out: a car park with a fixed number of spaces where the traffic is not heavy but all spaces are taken.

Fix: add NAT gateway IPs and ports (Cloud NAT port allocation), or use a connection pooler such as PgBouncer, shorter TIME_WAIT, and connection reuse. Lesson: count the tuple dimensions (source IP, destination IP and port) when sizing NAT.

#### Case 2: Path MTU black hole

Small queries succeed, large ones hang. `ping` and `telnet port` work, so the path is up and the failure depends on packet size. The capture shows the handshake succeeds, a full-sized server packet never reaches the client, and no ICMP appears. The server has MTU 9000 but a router in the middle runs at 1500. It sends ICMP "fragmentation needed", but a firewall drops all ICMP, so the server never learns its packets are too big and keeps retransmitting the same large packet into the same hole.

Fix: align the MTUs, allow ICMP type 3 code 4 (and ICMPv6 type 2), clamp the MSS at the edge, set `tcp_mtu_probing=1`. Lesson: test with `ping -M do -s` and look for the ICMP in the capture (the packet-capture recipes below).

#### Case 3: Conntrack table full

Busy Kubernetes nodes show intermittent timeouts for new connections while CPU and bandwidth look fine, the signature of a filling state table. `dmesg` shows `nf_conntrack: table full, dropping packet`, `conntrack -C` equals `nf_conntrack_max`, and `conntrack -S` shows insert_failed. The 5-day established timeout keeps dead flows forever and the table is too small for the load. Established connections keep working, which is why only new ones fail.

Fix: raise the max and hash size, lower timeouts, find the chatty clients, use `notrack` for DNS and east-west flows. Lesson: capacity limits in state tables look like random packet loss.

#### Case 4: ARP flux and reverse-path filtering on a multi-homed host

Two hosts on the same subnet cannot communicate. `ip neigh` shows INCOMPLETE (a link address was requested but not answered). Captures show ARP requests and replies, yet the host ignores them. A host with several interfaces on one subnet answers ARP for any local IP on any interface (ARP flux), so replies leave from the wrong NIC, and strict `rp_filter` drops the asymmetric traffic.

Fix: `arp_ignore=1`, `arp_announce=2`, `rp_filter=2`, and source-based routing with a routing table per interface (`ip rule` entries that match the source address). Better: one subnet per NIC. Lesson: Linux's weak host model surprises multi-NIC designs.

#### Case 5: UDP receive buffer overflow (StatsD/syslog)

Metric graphs show gaps under load, yet the servers do not crash. UDP has no flow control and no retransmissions, so when the receiver's socket buffer (`rmem_default`) overflows the kernel drops packets silently, counting them in `UdpRcvbufErrors`. The drop is permanent and the server looks healthy.

Fix: monitor `nstat` and `ss -ump`, raise buffers (`SO_RCVBUF`, `rmem_max`), add receivers with `SO_REUSEPORT`, batch metrics, use TCP where loss matters. Lesson: silent loss needs counters, so always chart drops.

#### Case 6: veth CPU bottleneck in a pod

A pod with heavy network I/O tops out near 15 Gb/s on a 100G host, with one core at 100% softirq. Each flow crossing a veth pair is processed in softirq on a single CPU, which sets the ceiling for the pod even though the physical NIC has room.

Fix: host networking, ipvlan or macvlan, SR-IOV, RDMA secondary interfaces, or an eBPF host-routing CNI. Lesson: the pod network is a different, slower data path than the host NIC.

#### Case 7: TCP zero window stalls

A file transfer between two nodes stalls for 5 to 10 seconds, then resumes. The capture shows `TCP Window Size: 0` from the receiver: its buffer is full because the application is not reading fast enough (disk or CPU limits). The sender waits, sending small probes. The network is fine and the fix belongs on the receiving host (its I/O, CPU or buffering). Lesson: a zero window points at the receiver's application, not the path.

#### Case 8: DNS 5-second delays in Kubernetes

External calls show an occasional 5-second latency. Parallel A and AAAA queries leave from one source port, conntrack and NAT race the two queries and one is dropped, and the stub resolver waits out its default 5-second timeout. `ndots:5` multiplies the number of queries.

Fix: `single-request-reopen`, NodeLocal DNSCache, lower `ndots`, or a newer kernel that carries the fix for the A and AAAA race. Lesson: an exact N-second delay is a timer, so match it to a default.

### 8. Reading packet captures: recipes

![Capture recipes](/img/tr/net-07/06-capture-recipes.jpg)

*Figure 2.30.6. Seven packet capture recipes.*

In simple words, a packet capture records each packet that crosses an interface, with its time, its addresses and its TCP flags. It shows what really went over the wire, which is more reliable than what an application logs. Capturing has a cost. It uses disk and CPU, and the payload may hold private data. So keep the filter narrow, keep the snap length small, and stop the capture when you have enough.

#### Capture safely

```bash
sudo tcpdump -ni eth0 -s 128 -c 500 'host 10.0.0.5 and port 443' -w /var/tmp/one.pcap
sudo tcpdump -ni eth0 -s 128 -C 100 -W 20 -w /var/tmp/ring.pcap 'host 10.0.0.5'
```

The first line takes 500 packets and writes them to one file. The `-s 128` option keeps only the headers, which is enough for addresses, ports, flags and sequence numbers, but not for the payload. The second line is a ring buffer for an intermittent fault. `-C 100` starts a new file every 100 million bytes, and `-W 20` keeps only the last 20 files, so the capture runs for a long time without filling the disk.

#### Recipe 1: did the SYN leave, and did an answer come back?

```bash
sudo tcpdump -nr /var/tmp/one.pcap -ttt 'tcp[tcpflags] & tcp-syn != 0'
```

This filter shows only packets with the SYN flag, with the time gap between them. Read the result by the pattern:

| What you see | Meaning | Next step |
|---|---|---|
| SYN, then SYN again after about 1 s, 3 s and 7 s, with no reply | The SYN was dropped on the way, or the server's accept queue is full | Check the server's firewall counters and `nstat` for ListenOverflows |
| SYN, then RST at once | The host answered, and nothing listens on the port, or a reject rule resets it | Check `ss -tlnp` on the server |
| SYN, SYN-ACK, then ACK | The handshake completed, so the path and the port are fine | Look at the data packets next |

#### Recipe 2: ICMP "fragmentation needed"

```bash
sudo tcpdump -ni any 'icmp[icmptype] == 3 and icmp[icmpcode] == 4'
tshark -r /var/tmp/one.pcap -Y 'icmp.type == 3 && icmp.code == 4' -T fields -e ip.src -e icmp.nexthop_mtu
```

The first command watches live. The second reads a saved file and shows which router reported the MTU and what value it gave. If large packets are retransmitted and this command returns nothing, the ICMP is being dropped somewhere, and you have a black hole. Fix it at the place that drops ICMP.

#### Recipe 3: retransmissions and zero windows

```bash
tshark -r /var/tmp/one.pcap -Y 'tcp.analysis.retransmission' -T fields -e frame.time_relative -e ip.src -e tcp.seq
tshark -r /var/tmp/one.pcap -Y 'tcp.analysis.zero_window' -T fields -e frame.time_relative -e ip.src
```

Retransmissions with the same sequence number, close together in time, point to loss. Retransmissions that come from the same sender but only in bursts point to a timer or a queue. A zero window from the receiver points to the receiving application, as the zero window case shows. Count them over time, because a few are normal.

#### Recipe 4: resets

```bash
tshark -r /var/tmp/one.pcap -Y 'tcp.flags.reset == 1' -T fields -e frame.time_relative -e ip.src -e tcp.srcport -e tcp.dstport
```

A reset during the handshake means the connection was refused or a firewall rejected it. A reset after data has flowed means the application closed with unread data, the peer crashed, or an idle timeout in a NAT or load balancer removed the state. Look at the time of the reset in the application log.

#### Recipe 5: DNS

```bash
tshark -r /var/tmp/one.pcap -Y 'dns' -T fields -e frame.time_relative -e dns.qry.name -e dns.flags.rcode -e dns.time
```

A response code of 0 is success, 2 is SERVFAIL and 3 is NXDOMAIN. A query with no response at all is a timeout, and the `dns.time` field shows how long the answer took. If the same name is asked again at exactly 5 seconds, a resolver timeout is the likely cause.

#### Recipe 6: TLS handshake

```bash
tshark -r /var/tmp/one.pcap -Y 'tls.handshake.type == 1' -T fields -e frame.time_relative -e ip.dst -e tls.handshake.extensions_server_name
tshark -r /var/tmp/one.pcap -Y 'tls.alert_message' -T fields -e frame.time_relative -e tls.alert_message.desc
```

The first command lists each ClientHello with the server name it asks for. If the ClientHello appears but no ServerHello follows, the server or a middlebox dropped it. The second command lists TLS alerts. An alert such as "unknown CA" or "bad certificate" points to the trust store or the certificate chain, not the network.

#### Recipe 7: totals for each conversation

```bash
tshark -r /var/tmp/one.pcap -q -z conv,tcp
```

This prints one line per TCP conversation, with the packets and bytes in each direction. Use it to see which flow carried the traffic and whether the reply direction carried any data at all. A flow with bytes going out and none coming back is a one-way problem.

### 9. Common mistakes

- Starting with tools before knowing the purpose or a measurable symptom.
- Narrowing too fast and fixating on the first plausible cause ("it's always DNS"), and forgetting to climb back up the models. A quick test: write down two other causes that would produce the same symptom before you run anything.
- Trusting a single instrument (an ohmmeter cannot see an inductor failure, link-up lights do not show BER).
- Changing several things at once, with no rollback and no notes.
- Treating correlation as cause and skipping manipulation.
- Stopping at the immediate fix, letting technical debt build, skipping the review.
- Having no baselines, so "abnormal" cannot be recognised.
- Debugging the network when the application, host or storage is the real bottleneck, or the reverse.
- Not capturing evidence before the symptom disappears. A reboot erases evidence held in memory and counters, so capture first even when a reboot is quicker.

### 10. Interview angles

A good answer touches purpose, symptom, models, half-split, measurement, manipulation, fix and learning.

- "Walk me through how you troubleshoot a network problem you've never seen."
- "Users report slowness. What do you do in the first five minutes?"
- "A connection works for small payloads but hangs for large ones."
- "Training throughput dropped 30% overnight with no alarms; where do you look?"
- "How do you decide whether it's the network or the application?"
- "Describe the worst outage you debugged: what misled you, what finally revealed the cause, what changed afterwards?"
- "How do you prove causation rather than correlation?"
- "What is the difference between an immediate and a permanent fix, and why does it matter?"

### How it fails

In simple words, these are the troubleshooting mistakes that cost the most time. Each item gives the symptom, the cause, and the first thing to check.

1. **The fix seems to work, then the problem returns.** Only one hypothesis was tested, and the fix changed something unrelated. Check: write down two other causes that give the same symptom, and test them before you call it done.
2. **Two changes were made at once, and nobody knows which one helped.** Check: revert everything, then apply one change and measure again.
3. **The evidence is gone after a reboot.** The counters, the socket queues and the routing state lived in memory. Check: run the read-only collector first, and attach it to the ticket.
4. **The dashboard is green, but users still fail.** The monitor measures a component, not the purpose. Check: measure the one number the application needs, such as successful requests per second, from the client side.
5. **The comparison node is different in ways nobody noticed.** The "healthy" sibling has another driver, MTU or route table. Check: diff the two hosts with the same commands before you compare any performance number.
6. **A test passes from your laptop but fails from the pod or the node.** Each place has its own route, firewall, MTU and resolver. Check: run the same test from the failing host itself, with the same tool.
7. **Silent drops with no alert.** Nobody charts the counters that rise when packets are lost, such as UdpRcvbufErrors or rx_missed. Check: read `nstat` and the NIC counters twice, a minute apart, and chart the difference.

### Checkpoint questions (20)

<details>
<summary>1. What defines whether a network system is "working", and what lesson does the wind-speed cable splice story teach?</summary>

A system is working only when it achieves its intended end-to-end purpose for the application and the business. Green gauges on each component are not enough. In the wind-speed story the splice passed DC continuity and resistance checks but had high **capacitive crosstalk**, which corrupted the AC signal the instrument needed. In an AI cluster, "all ports UP and BGP Established" means little if `AllReduce` collectives stall at 10% of line rate.
</details>

<details>
<summary>2. Why is it impossible for any engineer to hold the entire state of a modern network in their head, and how do Models solve this?</summary>

A modern network mixes hardware (ASICs, optics, cables, power and thermal), software (NOS, drivers, firmware), distributed control planes, topology designs and application workloads, creating a **combinatorial explosion of interaction surfaces**. A model is a simplified abstraction that hides irrelevant detail so you can reason about one aspect at a time.
</details>

<details>
<summary>3. Contrast *How* Models, *What* Models, and *Accurate* Models in network troubleshooting.</summary>

**How models** explain why mechanisms work (TCP sliding windows, BGP best-path, DCQCN ECN and PFC). **What models** describe what is normal in your production network: each application's exact signal path, baseline latencies, queue depths, ECMP balance, optic power levels, expected convergence times, learned only by repeated observation and documentation. **Accurate models** fit the question at hand: for microburst debugging a queue or buffer model, or RINA's recurring error, flow and multiplexing model, fits better than the 7-layer OSI chart.
</details>

<details>
<summary>4. What lesson does the storm-radar inductor-vs-resistor story teach about diagnostic tools?</summary>

The technician replaced a burnt resistor in parallel with an inductor, measured `0 Ω` across the pair with a DC ohmmeter, and went home. The radar failed again because the inductor had also shorted, and a DC ohmmeter always reads an inductor as `0 Ω` whether healthy or shorted. **Every diagnostic tool has blind spots**: `ping` cannot see a TCP port block or MTU black hole, and host `tcpdump` cannot see kernel-bypassed RDMA or NIC ring drops. Know what your instrument cannot see.
</details>

<details>
<summary>5. What is the "Model Tree", and what is the most common mistake engineers make when navigating it?</summary>

The **model tree** arranges mental models from abstract (the end-to-end application path) at the top to concrete at the bottom, with branches such as the control plane (BGP, OSPF, convergence) and data plane (queues, QoS, physical optics). The classic mistake is diving deep into one branch (hours on QoS queue jitter) and never climbing back to the root when new evidence arrives. A flapping control-plane route or a broadcast storm from a misconfigured server may be what fills the queue.
</details>

<details>
<summary>6. State the 5-step Half-Split (Binary Search) troubleshooting method along a signal path.</summary>

1. Map the end-to-end path of the signal: Source Host, Leaf A, Spine, Leaf B, Destination Host.
2. Split it in half (the midpoint here is the Spine).
3. Test the signal at the midpoint (capture, counters or synthetic test). Is it present and healthy?
4. If unhealthy, the fault is in the upstream half toward the source. If healthy, it is downstream toward the destination.
5. Repeat on the remaining half: `O(log N)` probes.
</details>

<details>
<summary>7. How do you use "Manipulation" to prove that a correlated event is actually the root cause?</summary>

Latency spikes coinciding with SPF runs on Router E are correlation: a third factor (a power dip, a traffic burst) could cause both. Manipulate one variable and hold everything else constant: trigger an SPF calculation on Router E on purpose in a controlled window while measuring application latency. If latency spikes on command you have a causal lever. If not, keep looking.
</details>

<details>
<summary>8. How does "Simplify Before Testing" work on a complex multipath fabric, and what does it mean if the problem vanishes as soon as you simplify?</summary>

On an 8-spine, 8-rail ECMP fabric with overlays and load balancers, cut the active paths to a minimal subset: drain 7 spines so traffic uses one, test one rail with `ib_write_bw`, bypass the L7 proxy. If the problem persists on the minimal path you have removed 80% of the components and can debug a simple 3-node line. If it disappears, either a removed component was the faulty hardware (add them back one at a time to find it), or the bug is an emergent interaction or positive feedback loop such as ECMP reordering or a control-plane flood.
</details>

<details>
<summary>9. What is the difference between an Immediate Fix and a Permanent Fix, and how do unfixed root causes become Technical Debt?</summary>

The **immediate fix** (mitigation) restores service fast: draining a bad spine, rebooting a wedged NIC, rolling back a config, raising a limit. The permanent fix removes the root cause from design, code, automation and monitoring so it cannot recur. Stopping after the immediate fix leaves undocumented workarounds, manual snowflakes and latent hazards: technical debt. Track temporary mitigations with an owner and a deadline and run a blameless post-incident review.
</details>

<details>
<summary>10. Why must you run a read-only diagnostic collector (`netdiag.sh`) BEFORE rebooting a broken node or restarting network daemons?</summary>

A reboot, or a restart of `frr`, `NetworkManager` or `containerd`, destroys volatile evidence in RAM: socket queues (`ss -tanpi`), `conntrack` tables, `ip route` and `ip neigh` state, softnet counters and kernel ring buffers. The collector takes about 30 seconds and captures the scene in a tarball, so run it before mitigating by rebooting.
</details>

<details>
<summary>11. In the Connectivity Decision Tree, what is the first question to ask when Client A cannot reach Service X on Server B, and how do `Connection refused` and `Timed out` diverge?</summary>

First scope: can other clients reach Service X, or only A fails? If only A, check A's local IP, route, DNS and firewall. If all fail, check Server B. Then `nc -zv B port`.

- **`Connection refused` (RST received):** the path is open both ways. Either the daemon on B is not listening (`ss -tlnp`) or a firewall actively rejects with a TCP RST.
- **`Connection timed out` (no reply):** a SYN or SYN-ACK was silently dropped. Half-split with `tcpdump` at both ends to see whether the SYN reached B and the SYN-ACK left B.
</details>

<details>
<summary>12. Whenever an outage or stall lasts for an "exact round number of seconds or minutes" (5 s, 60 s, 5 min), what should you immediately suspect?</summary>

Random hardware errors do not keep exact durations, so suspect software or protocol timers:

- **`~40 ms`:** TCP Delayed ACK and Nagle stall
- **`200 ms`:** Linux `TCP_RTO_MIN` retransmission timeout
- **`1 s`, `3 s` or `7 s`:** TCP `SYN` retransmission backoff, from `ListenOverflows` or a dropped `SYN`
- **`5.0 s`:** the glibc `/etc/resolv.conf` default DNS query timeout (the DNS case study)
- **`60 s`, `300 s` or `350 s`:** `TIME_WAIT`, or a NAT or load-balancer idle timeout
- **`5 minutes` or `300 s`:** a BGP route-flap dampening penalty, or ARP/MAC cache aging
</details>

<details>
<summary>13. Summarize the root cause and fix of the SNAT Port Exhaustion case and the `nf_conntrack` Table Full case.</summary>

- **SNAT Port Exhaustion:** about 5,000 containers behind one NAT public IP open connections to the same external database IP:port and exhaust the roughly 60,000 ephemeral source ports for that source IP, destination IP and destination port tuple, even though `nf_conntrack` is not full. Fix: multiple SNAT IPs in the pool, a connection pooler (`PgBouncer`), keep-alives.
- **`nf_conntrack` Table Full:** total tracked flows across all destinations hit `nf_conntrack_max`, bloated by the 5-day default established TCP timeout (432,000 s), with `nf_conntrack: table full, dropping packet` in `dmesg`. Fix: shorten timeouts to `3600 s`, raise `nf_conntrack_max` and `hashsize`, `notrack` for stateless high-rate flows.
</details>

<details>
<summary>14. Summarize the root cause and fix of the multi-NIC ARP flux and `rp_filter` case.</summary>

Linux uses the weak host model, so a server with several NICs on one subnet answers ARP for any of its local IPs from whichever NIC handles the broadcast first (ARP flux), and routes replies using only the default gateway in the `main` table. Strict `rp_filter = 1` then silently drops incoming packets (counted in `IPStatsInAddrErrors`). Fix: give each NIC its own subnet and routing table (`ip rule from <ip> lookup <table>`), and set **`arp_ignore = 1`**, **`arp_announce = 2`**, **`rp_filter = 2`** (loose).
</details>

<details>
<summary>15. Summarize the root cause and fix of the UDP Receive Buffer Overflow case and the TCP Zero Window case.</summary>

- **UDP receive buffer:** UDP has no flow control and no retransmissions. When a telemetry or logging daemon (StatsD, syslog, gNMI or NetFlow collector) cannot `recvfrom()` fast enough during a burst, the socket buffer (`rmem_default`) fills and the kernel silently drops datagrams, counted in **`UdpRcvbufErrors` in `nstat -az`**. Fix: raise `net.core.rmem_max` and `SO_RCVBUF`, scale workers with **`SO_REUSEPORT`**.
- **TCP zero window:** the capture shows `win 0` from the receiver (`tcp.analysis.zero_window`): the network delivers bytes faster than the receiving application reads them, perhaps blocked on disk I/O, garbage collection or a CPU lock.
</details>

<details>
<summary>16. In the TCP checksum offload bug case, how do you distinguish a real hardware/driver checksum bug from the normal benign `[bad tcp cksum]` seen in `tcpdump`?</summary>

On the sending host `[bad tcp cksum]` is normal with TX checksum offload, because `AF_PACKET` taps the packet before the NIC computes the checksum. Run `tcpdump` on the receiving host instead. If bad checksums still appear there, after crossing the sender's NIC and the wire, and `TcpInCsumErrors` rises in `nstat -az` on the receiver, the sender's NIC driver or firmware has a real TX offload bug. Mitigate with `sudo ethtool -K <dev> tx off`, then update firmware and driver.
</details>

<details>
<summary>17. Summarize the root cause and fix of the PFC storm that collapsed an `NCCL` job.</summary>

A multi-node RoCEv2 job runs at full speed for 5 minutes, then a synchronized collective incast hits a switch whose ECN thresholds `Kmin` and `Kmax` are set higher than its PFC `XOFF` threshold. ECN and CNP should slow the sending QPs gently, but the buffers reach `XOFF` first. The switch sends link-level PFC pause frames (millions/s in `ethtool -S rx_pause`) that freeze whole priority classes hop by hop across the leaf-spine fabric. Fix: enforce `XON < ECN Kmin < ECN Kmax < PFC XOFF`, verify DSCP-to-priority trust on all NICs and switches, and enable the PFC watchdog.
</details>

<details>
<summary>18. Summarize the root cause and fix of the veth CPU bottleneck case and the asymmetric host-BGP ECMP reordering case.</summary>

- **Pod veth bottleneck:** a single high-throughput TCP flow crossing a container `veth` pair pins one core at 100% `NET_RX_SOFTIRQ`, capping the flow near 15 Gb/s. Fix: `hostNetwork: true`, Cilium eBPF host routing, `ipvlan`, or `SR-IOV` or RDMA secondary interfaces.
- **ECMP reordering:** a host advertises a VIP over BGP to two ToRs, and per-packet hashing (`balance-rr`) or miskeyed hashing spreads one TCP flow across paths of unequal latency. Packets arrive out of order and trigger triple duplicate ACKs, cutting the rate. Fix: consistent 5-tuple flow hashing (`layer3+4` or `fib_multipath_hash_policy=1`) and equal-cost paths.
</details>

<details>
<summary>19. Summarize the root cause and fix of the silent corruption and "slow rail" case in a 4,000-GPU cluster.</summary>

In synchronous training, `AllReduce` makes every rank wait for the slowest GPU or rail. A dirty or degrading optical transceiver on one port of one node shows low DOM `Rx power` in `ethtool -m`, causing a high pre-FEC bit error rate (`rx_corrected_bits`), then uncorrectable FEC codewords, CRC drops and RDMA go-back-N retransmissions. The link never goes DOWN, so alerts stay green, yet step times drop 15% across all 4,000 GPUs. Fix: alert on rising FEC and CRC error rates, low DOM optical power and per-rail RDMA retransmission counters, then cordon and drain the node and clean or replace the transceiver or fiber.
</details>

<details>
<summary>20. Why is comparing a "broken" node against a "working" sibling node (`diff`) one of the fastest troubleshooting techniques in AI clusters?</summary>

In a homogeneous GPU cluster every node runs the same image and cabling plan, so configuration or hardware drift explains most single-node anomalies: a node that negotiated `100G` instead of `400G`, a NIC on `MTU 1500`, a missing `ip rule`, an outdated `mlnx_ofed` driver, a loose optic. Run `netdiag.sh` on the slow node and a healthy sibling in the same rack, then diff their `ethtool`, `sysctl`, `ip route` and counter outputs. The discrepancy shows up in seconds.
</details>

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means, and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, then get evidence, then fix the smallest thing you can, and finally check that the symptom is gone.

These eight cases use only the commands and ideas from this chapter. Read each output, and decide what the next command should be.

#### Case 1: cannot reach a host by name

Situation: a deploy script fails with "Could not resolve host: registry.internal.example". From the same box, `ping 10.20.0.15` works, and the registry answers when you use its IP.

What you check first:

1. `getent hosts registry.internal.example` to see what the resolver returns. This is the same path the programs use.
2. `cat /etc/resolv.conf` and `resolvectl status` to see which nameservers and search domains are in use.
3. `dig +short registry.internal.example @10.20.0.2` to ask the internal DNS server directly, then `dig +short registry.internal.example` to ask the default one.
4. `ip route get 10.20.0.2` to confirm the DNS server is reachable.

What the output tells you:

```
$ getent hosts registry.internal.example
(no output)
$ dig +short registry.internal.example @10.20.0.2
10.20.0.15
$ resolvectl status eth0 | grep 'DNS Servers'
  DNS Servers: 192.0.2.53
```

The internal server knows the name, but the host asks a different resolver by default. The name is fine. The resolver is wrong. Other causes give other outputs. An NXDOMAIN from the internal server means the record is missing. A timeout or SERVFAIL from the default server means that resolver is down, or cannot reach its upstream. A stale `search` line can also hide a name that needs a full domain.

The fix: send the internal zone to the internal resolver. For a quick test, run `sudo resolvectl dns eth0 10.20.0.2`. Make the change permanent in the network configuration. Then run `getent hosts registry.internal.example` again and rerun the deploy. Do not hard-code the IP in every script as the long-term fix.

#### Case 2: port refused

Situation: a metrics agent on 10.0.3.21 cannot reach port 9100 on a GPU node. `curl` fails with "Connection refused" within a millisecond. `ping 10.0.3.21` works.

What you check first:

1. `nc -zv -w 3 10.0.3.21 9100` from the client to confirm the refusal.
2. `sudo ss -tlnp | grep 9100` on the node to see the listener and the address it is bound to.
3. `sudo systemctl status node-exporter` to see whether the service runs.
4. `sudo nft list ruleset | grep -n 9100` or `sudo iptables -vnL | grep 9100` to see whether a reject rule is answering.

What the output tells you: a line such as `LISTEN 0 4096 127.0.0.1:9100` means the daemon is bound to loopback only. The host answers with a reset because nothing listens on the public address. No listener at all means the service is down. A reject rule with a rising packet counter means the firewall is answering with a reset. The refusal tells you the path is fine, so the fault is at the listener, not in the route.

The fix: change the bind address in the exporter configuration to 0.0.0.0, or to the node's management address. Restart the service. Allow the port only from the monitoring subnet. Then run the `nc` test again from the client.

#### Case 3: intermittent timeouts

Situation: about 1 in 50 requests from a training job's data loader to an object-store gateway times out. Other hosts see the same thing. The rest of the time, latency looks fine.

What you check first:

1. `ping -c 200 -i 0.2 10.0.8.10` to measure loss and jitter to the target.
2. `mtr -n -r -c 200 10.0.8.10` to see loss at every hop.
3. `ip -s link show dev eth0` on the client for RX and TX errors and drops.
4. `ethtool -S eth0 | egrep -i 'err|drop|crc'` for NIC-level counters.
5. `nstat -az | grep -i retrans` for the TCP retransmit count.

What the output tells you:

```
HOST: client                 Loss%   Snt   Last   Avg  Best  Wrst StDev
  1.|-- 10.0.0.1              0.0%   200    0.3   0.3   0.2   0.6   0.1
  2.|-- 10.0.4.1              0.0%   200    0.6   0.6   0.5   1.1   0.1
  3.|-- 10.0.6.2              0.0%   200    1.2   1.4   0.9   4.4   0.4
  4.|-- 10.0.8.1              2.1%   200    1.8   1.9   1.4  18.0   1.8
  5.|-- 10.0.8.10             2.0%   200    1.9   2.0   1.5  18.2   1.8
```

Loss starts at hop 4 and continues to the target, so the loss is real and sits on that path. Loss at one middle hop, with the last hop clean, would instead mean a router limits its ICMP replies, and no real loss. Rising NIC error counters on the client would point to the local port, and retransmits with clean NIC counters point to the path.

The fix: if one link or port shows errors, take that path out of service, or drain the bad member of the ECMP set. Then open a ticket with the counters and the `mtr` report attached. If the loss sits in a router that only limits ICMP, change nothing there. Measure the real protocol to the target, not `ping`, because ICMP can be treated differently from TCP.

#### Case 4: asymmetric routing

Situation: a web server has two uplinks. SYNs from clients arrive on eth0, and the server sends SYN-ACKs, but about half of the connections stay in SYN-RECV. Clients keep retransmitting their SYNs. The firewall logs show "invalid" packets.

What you check first:

1. `ip route get 203.0.113.50` on the server to see which NIC replies leave through.
2. `sudo tcpdump -ni eth0 -c 20 'tcp[tcpflags] & tcp-syn != 0 and host 203.0.113.50'` and the same on eth1 to see where the SYN-ACKs leave.
3. `sysctl net.ipv4.conf.eth0.rp_filter net.ipv4.conf.eth1.rp_filter`.
4. `nstat -az | grep -i reversepath` for the count of packets dropped by reverse-path filtering.

What the output tells you: the SYN arrives on eth0 and the SYN-ACK leaves through eth1. The reply takes the other uplink, so the client's path and the server's reply path differ. A stateful firewall on the return path never saw the SYN, so it drops the reply as invalid. A rising reverse-path counter with `rp_filter = 1` means the kernel dropped the incoming packets, because their reply would have left by another interface.

The fix: make replies leave by the interface the request came in on. Use one routing table per uplink: `ip route add default via 192.0.2.1 dev eth1 table 101`, then `ip rule add from 198.51.100.20 table 101`. Set `rp_filter` to 2 (loose) if the design needs both paths. The stronger fix is to place both uplinks behind one firewall pair, so each direction passes the same device.

#### Case 5: MTU black hole

Situation: API calls with small bodies work. Uploads of 1 MB hang after the first few kilobytes. `ping` to the same host works. The client sends through a VPN tunnel.

What you check first:

1. `ping -c 3 -M do -s 1472 api.example.com` to send a 1500-byte packet with the "do not fragment" flag set. Then try `-s 1372` to check a smaller size.
2. `tracepath -n api.example.com` to find where the path MTU drops.
3. `ip link show dev tun0 | grep mtu` and `ip link show dev eth0 | grep mtu`.
4. `sudo tcpdump -ni any -c 80 'host api.example.com and tcp'` during an upload, and read the result for repeated retransmits of the same full-size segment.

What the output tells you: if the ping says "Frag needed and DF set (mtu = 1400)", a router has told you the path MTU is 1400. If there is no answer at all, the ICMP is filtered, and the black hole is silent. The capture shows the same full-size segment sent again and again, with no ICMP coming back. The tunnel adds header bytes, so its usable MTU is smaller than the physical link.

The fix: lower the tunnel MTU to 1400, with `sudo ip link set dev tun0 mtu 1400`. Or clamp the TCP MSS at the tunnel, with `sudo iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu`. Allow ICMP type 3 code 4 on the firewalls. Set `sudo sysctl -w net.ipv4.tcp_mtu_probing=1` as a safety net. Then repeat the upload to confirm.

#### Case 6: DNS is slow

Situation: a service's p99 latency jumps. Every new connection to a partner API starts about 5 seconds late. After the name is resolved, requests are fast.

What you check first:

1. `time getent hosts partner.example.com` to measure the resolver.
2. `cat /etc/resolv.conf` to see the nameserver list and the `options` line.
3. `for s in 10.0.0.53 10.0.0.54; do dig @$s partner.example.com | grep 'Query time'; done` to time each server. A server that does not answer prints "connection timed out" instead.

What the output tells you: `time` shows a real time of about 5.0 seconds, and that exact number matches the default resolver timeout. The first nameserver in `resolv.conf` is 10.0.0.53. `dig` against it times out, while 10.0.0.54 answers in a couple of milliseconds. The first server is dead, and each lookup waits out the timer before it tries the second. A fixed number of seconds like this is a timer, not a load problem.

The fix: remove the dead nameserver from the list, or put the working one first. Set `options timeout:1 attempts:2` so a dead server costs one second, not five. Repair the dead server itself. In Kubernetes, also check `ndots` and the A and AAAA race, which the `single-request-reopen` option addresses.

#### Case 7: certificate error

Situation: a Python client reports "certificate verify failed". A browser on a laptop loads the same site. `curl` on one server says "SSL certificate problem: unable to get local issuer certificate".

What you check first:

1. `echo | openssl s_client -connect api.example.com:443 -servername api.example.com 2>/dev/null | openssl x509 -noout -subject -issuer -enddate` to read the leaf certificate.
2. `openssl s_client -connect api.example.com:443 -servername api.example.com -showcerts </dev/null | grep -c 'BEGIN CERTIFICATE'` to count how many certificates the server sends.
3. `timedatectl | grep 'System clock synchronized'` to check the clock on the client.

What the output tells you: an `notAfter` date in the past means the certificate expired. A count of one certificate, with the issuer's name missing from the trust store, means the server does not send its intermediate certificate. Browsers often fetch a missing intermediate, but Python and `curl` do not. A clock that is years off can make a valid certificate look not yet valid, or expired.

The fix: serve the full chain from the server, usually the `fullchain.pem` file, and reload it. If the issuer is a private CA, install that CA in the client's trust store, and run `sudo update-ca-certificates`. Renew expired certificates, and alert on the expiry date. Fix the clock with NTP. Turning verification off, with `-k` or `verify=False`, is only a short test and never a fix.

#### Case 8: one GPU node with a bad NIC or link

Situation: a 32-node training job has run about 15% slower since last night. The scheduler shows no failures. The `nccl-tests` run on rail 3 is slow only when node gpu-07 is part of the ring.

What you check first:

1. `ibstat mlx5_3` on gpu-07 and on a healthy sibling, gpu-08, to compare the port state, the rate and the physical state. On a RoCE fabric, use `ethtool eth3` instead.
2. `sudo ethtool -m eth3` to read the optics DOM values, including the receive power.
3. `sudo ethtool -S eth3 | egrep -i 'crc|symbol|err|discard'` to read the error counters.
4. `rdma statistic` for retransmit or go-back-N counters on that device.
5. Run `netdiag.sh` on both nodes and diff the link and counter outputs, as in the comparison method above.

What the output tells you:

```
gpu-07$ ibstat mlx5_3 | egrep 'State|Physical state|Rate'
State: Active
Physical state: LinkUp
Rate: 200
gpu-08$ ibstat mlx5_3 | egrep 'Rate'
Rate: 400
```

The link on gpu-07 came up at 200 instead of 400. It is still Active, so no alarm fires. If the error counters on gpu-07 rise by thousands a minute, and its receive power is far lower than the sibling's, the cause is a dirty connector or a failing transceiver. A rate that is lower on one node, with no error counters, points to a cable or port negotiation problem.

The fix: cordon and drain the node so no new work lands on it. For example, `kubectl cordon gpu-07`, then `kubectl drain gpu-07 --ignore-daemonsets --delete-emptydir-data`. Clean the connector with the approved procedure, or replace the optic or the cable. Check that the link returns at its full rate. Run `nccl-tests` on rail 3 again before you uncordon the node. Confirm with the job owner before you drain a node that runs a live job.
