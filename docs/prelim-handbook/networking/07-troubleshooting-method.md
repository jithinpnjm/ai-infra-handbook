---
id: "ph-net-07"
title: "Network troubleshooting method and case studies"
sidebar_label: "7. Troubleshooting method"
sidebar_position: 7
description: "A structured troubleshooting method, decision trees and real case studies."
---

# Network troubleshooting method and case studies

## 2.30 Network troubleshooting: method, models and case studies

### 1. The purpose and the components

![Network troubleshooting method: models, half-split and simplification](/img/linux-prelims/68a-troubleshoot-method.jpg)

*Figure: Troubleshooting purpose, models, half-split, manipulation and simplification.*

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

#### Half split and move

Hopping between models and tools at random is slow. The **half-split method** gives structure, like finding a number between one and a hundred by asking "higher or lower". Walking a long path one hop at a time takes many tests, while halving takes a handful, and the saving grows with path length.

1. Map the path of the signal through the system. The signal is something you can test: the packets of a flow, a neighbour adjacency, jitter at one point, completeness of a stream, a request.
2. Split the path roughly in half.
3. Test the signal at the midpoint. Is it correct?
4. If incorrect, move toward the source. If correct, move toward the destination.
5. Repeat on the remaining half.

At each test ask: what is the actual state here, and what should normal look like? The method forces comparison with the baseline and keeps you tied to the larger context, so you do not dive into a plausible component that is only a symptom. Choose the failing flow's path with `traceroute`, `ip route get` or an ECMP-aware `mtr`, capture at the midpoint with a packet capture or counters, then bisect. Example: for a flow failing between spine and host, test at the leaf. If its counters show the packet arrived and left, the fault is past the leaf, toward the host. If it never left, the fault is before it, toward the spine.

#### Manipulation: from correlation to causation

Sometimes a symptom coincides with an event, such as jitter starting each time SPF runs on router E. Correlation is not causation. To establish cause, **manipulate one variable while holding the others constant**: reproduce the suspected trigger on purpose (flap the same link to cause the SPF event, or replay the same traffic) and measure the signal. If the effect follows, you have a lever. If not, the correlation was a coincidence or a symptom of a deeper cause. Manipulation also teaches how a model behaves (change QoS on a test flow path and watch the application). Reality is messier: causes interact and some cannot be reproduced, so you sometimes accept a correlation and try changes in order of safety and likelihood. The closer you stay to controlled manipulation, the faster and more certain the diagnosis.

#### Simplify before testing

With many parallel paths, variables and layers, remove components until the problem goes away or only a minimal working set remains: disable ECMP to one path, drain a spine, turn off an optional feature, shift traffic to a single rail, bypass the load balancer, test on loopback or in a namespace. If the problem disappears early you have two suspects: the removed component, or a positive feedback loop or control-plane state velocity. Add components back one at a time until the problem returns (a built-in manipulation test). If it persists to the minimum, you have narrowed it hugely. Reducing redundancy during an outage feels wrong, so do it only where safe: drain rather than cut, under change control, and restore what you removed.

### 4. A practical workflow

![Troubleshooting workflow, diagnostic kit, decision trees and case studies](/img/linux-prelims/68b-troubleshoot-workflow-cases.jpg)

*Figure: A practical workflow, the diagnostic kit, decision trees and case studies.*

At night the order of your first steps matters. An engineer who changes settings at once destroys the evidence. One who writes down the symptom, saves the counters, then changes one thing loses minutes and keeps the story.

1. **Stabilise and scope.** Who is affected, since when, what changed (deploys, config, firmware, traffic, season), is any data at risk? Name an incident lead and a communication channel, and keep a timeline.
2. **Define the symptom in measurable terms**, e.g. "rank 37 to rank 112 all-reduce latency rose from 1.2 ms to 40 ms starting 02:13", and include what works, since the negative space is often most informative.
3. **Form hypotheses from your models**, ranked by likelihood and cost of testing. Prefer cheap, safe, discriminating tests.
4. **Half-split along the signal path**, collecting evidence at each point with counters, captures, logs, telemetry.
5. **Manipulate to confirm the cause**, and simplify where that helps.
6. **Apply the immediate fix**, verify it with the purpose metric, and communicate.
7. **Finish with the permanent fix** and the learning.

Generic aids: work bottom-up (physical → link → network → transport → application) when many things fail at once or after a hardware change (physical problems are the cheapest to rule out), top-down when only one application misbehaves. Divide and conquer (half-split) for long paths. Follow the path of the actual flow end to end, including NAT, overlays and load balancers. Compare with a working peer by diffing a good node against a bad one (configs, firmware, `ethtool`, sysctls, routes, counters): configuration drift is the most common root cause in fleets. Change one thing at a time and revert failed experiments. Use the packet, because a capture beats opinion.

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

Alongside it, run tools on demand: `mtr -n -r -c 100` (repeated probes show loss that stays in one row, pointing at the hop that owns it), `tracepath`, `ping -M do -s N`, a short truncated `tcpdump` with a filter (chapter 2.26), `iperf3` and `ib_write_bw` between pairs, `nccl-tests` per rail, and `tcplife/tcpretrans/tcpdrop` (chapters 2.22, 2.26). On the switch check `show interface counters errors`, PFC, ECN and queue drops, optics DOM, BGP and BFD state, LLDP. Attach the archive to the ticket before anyone changes the node.

### 6. Decision trees

A decision tree turns a vague complaint into a short series of yes/no questions and keeps you from skipping cheap checks while reaching for clever ones.

#### Connectivity: "A cannot reach B"

Start with scope: every client, or only A? If only one client fails, the fault is near that client or on its path, which removes half the tree. Then follow the diagram: a refusal (RST) points to a firewall reject or wrong port or address. A timeout means a packet was lost, so half-split the path and capture at the midpoint and both ends. If the connection works, the problem is higher up: DNS, TLS, authentication or the application.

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

### 7. Case studies

Each case follows the same shape: symptom, investigation, diagnosis, resolution, lesson. On a first pass, stop after the symptom and write your first three checks, then compare with what found the problem.

#### Case 1: SNAT port exhaustion

Microservices in a private subnet intermittently time out connecting to an external managed database. The database is healthy and CPU is low. The NAT gateway's `dmesg` shows no conntrack drops, so the table is not the problem. About 5,000 containers connect through one NAT IP to one database IP and port, and a single source IP has about 60,000 usable ephemeral ports per destination IP and port. Once those run out, new connections get no mapping and time out: a car park with a fixed number of spaces where the traffic is not heavy but all spaces are taken.

Fix: add NAT gateway IPs and ports (Cloud NAT port allocation), or use a connection pooler such as PgBouncer, shorter TIME_WAIT, and connection reuse. Lesson: count the tuple dimensions (source IP, destination IP and port) when sizing NAT.

#### Case 2: Path MTU black hole

Small queries succeed, large ones hang. `ping` and `telnet port` work, so the path is up and the failure depends on packet size. The capture shows the handshake succeeds, a full-sized server packet never reaches the client, and no ICMP appears. The server has MTU 9000 but a router in the middle runs at 1500. It sends ICMP "fragmentation needed", but a firewall drops all ICMP, so the server never learns its packets are too big and keeps retransmitting the same large packet into the same hole.

Fix: align the MTUs, allow ICMP type 3 code 4 (and ICMPv6 type 2), clamp the MSS at the edge, set `tcp_mtu_probing=1`. Lesson: test with `ping -M do -s` and look for the ICMP in the capture (chapter 2.7).

#### Case 3: Conntrack table full

Busy Kubernetes nodes show intermittent timeouts for new connections while CPU and bandwidth look fine, the signature of a filling state table. `dmesg` shows `nf_conntrack: table full, dropping packet`, `conntrack -C` equals `nf_conntrack_max`, and `conntrack -S` shows insert_failed. The 5-day established timeout keeps dead flows forever and the table is too small for the load. Established connections keep working, which is why only new ones fail.

Fix: raise the max and hash size, lower timeouts, find the chatty clients, use `notrack` for DNS and east-west flows. Lesson: capacity limits in state tables look like random packet loss.

#### Case 4: ARP flux and reverse-path filtering on a multi-homed host

Two hosts on the same subnet cannot communicate. `ip neigh` shows INCOMPLETE (a link address was requested but not answered). Captures show ARP requests and replies, yet the host ignores them. A host with several interfaces on one subnet answers ARP for any local IP on any interface (ARP flux), so replies leave from the wrong NIC, and strict `rp_filter` drops the asymmetric traffic.

Fix: `arp_ignore=1`, `arp_announce=2`, `rp_filter=2`, and source-based routing (chapter 2.24). Better: one subnet per NIC. Lesson: Linux's weak host model surprises multi-NIC designs.

#### Case 5: UDP receive buffer overflow (StatsD/syslog)

Metric graphs show gaps under load, yet the servers do not crash. UDP has no flow control and no retransmissions, so when the receiver's socket buffer (`rmem_default`) overflows the kernel drops packets silently, counting them in `UdpRcvbufErrors`. The drop is permanent and the server looks healthy.

Fix: monitor `nstat` and `ss -ump`, raise buffers (`SO_RCVBUF`, `rmem_max`), add receivers with `SO_REUSEPORT`, batch metrics, use TCP where loss matters. Lesson: silent loss needs counters, so always chart drops.

#### Case 9: veth CPU bottleneck in a pod

A pod with heavy network I/O tops out near 15 Gb/s on a 100G host, with one core at 100% softirq. Each flow crossing a veth pair is processed in softirq on a single CPU, which sets the ceiling for the pod even though the physical NIC has room.

Fix: host networking, ipvlan or macvlan, SR-IOV, RDMA secondary interfaces, or an eBPF host-routing CNI. Lesson: the pod network is a different, slower data path than the host NIC.

#### Case 10: TCP zero window stalls

A file transfer between two nodes stalls for 5 to 10 seconds, then resumes. The capture shows `TCP Window Size: 0` from the receiver: its buffer is full because the application is not reading fast enough (disk or CPU limits). The sender waits, sending small probes. The network is fine and the fix belongs on the receiving host (its I/O, CPU or buffering). Lesson: a zero window points at the receiver's application, not the path.

#### Case 13: DNS 5-second delays in Kubernetes

External calls show an occasional 5-second latency. Parallel A and AAAA queries leave from one source port, conntrack and NAT race the two queries and one is dropped, and the stub resolver waits out its default 5-second timeout. `ndots:5` multiplies the number of queries.

Fix: `single-request-reopen`, NodeLocal DNSCache, lower `ndots`, or a newer kernel (chapter 2.8). Lesson: an exact N-second delay is a timer, so match it to a default.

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

### Checkpoint questions (20)

<details>
<summary>1. What defines whether a network system is "working", and what lesson does the wind-speed cable splice story teach (Computer Networking Problems and Solutions, chapter 24)?</summary>

A system is working only when it achieves its intended end-to-end purpose for the application and the business. Green gauges on each component are not enough. In the wind-speed story the splice passed DC continuity and resistance checks but had high **capacitive crosstalk**, which corrupted the AC signal the instrument needed. In an AI cluster, "all ports UP and BGP Established" means little if `AllReduce` collectives stall at 10% of line rate.
</details>

<details>
<summary>2. Why is it impossible for any engineer to hold the entire state of a modern network in their head, and how do Models solve this?</summary>

A modern network mixes hardware (ASICs, optics, cables, power and thermal), software (NOS, drivers, firmware), distributed control planes, topology designs and application workloads, creating a **combinatorial explosion of interaction surfaces**. A model is a simplified abstraction that hides irrelevant detail so you can reason about one aspect at a time.
</details>

<details>
<summary>3. Contrast *How* Models, *What* Models, and *Accurate* Models in network troubleshooting (Computer Networking Problems and Solutions, chapter 24).</summary>

**How models** explain why mechanisms work (TCP sliding windows, BGP best-path, DCQCN ECN and PFC). **What models** describe what is normal in your production network: each application's exact signal path, baseline latencies, queue depths, ECMP balance, optic power levels, expected convergence times, learned only by repeated observation and documentation. **Accurate models** fit the question at hand: for microburst debugging a queue or buffer model, or RINA's recurring error, flow and multiplexing model, fits better than the 7-layer OSI chart.
</details>

<details>
<summary>4. What lesson does the storm-radar inductor-vs-resistor story teach about diagnostic tools (Computer Networking Problems and Solutions, chapter 24)?</summary>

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
<summary>7. How do you use "Manipulation" to prove that a correlated event is actually the root cause (Computer Networking Problems and Solutions, chapter 24)?</summary>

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
- **`5.0 s`:** the glibc `/etc/resolv.conf` default DNS query timeout (Case 13)
- **`60 s`, `300 s` or `350 s`:** `TIME_WAIT`, or a NAT or load-balancer idle timeout
- **`5 minutes` or `300 s`:** a BGP route-flap dampening penalty, or ARP/MAC cache aging (Case 6)
</details>

<details>
<summary>13. Summarize the root cause and fix of Case 1 (SNAT Port Exhaustion) and Case 3 (`nf_conntrack` Table Full).</summary>

- **Case 1 (SNAT Port Exhaustion):** about 5,000 containers behind one NAT public IP open connections to the same external database IP:port and exhaust the roughly 60,000 ephemeral source ports for that source IP, destination IP and destination port tuple, even though `nf_conntrack` is not full. Fix: multiple SNAT IPs in the pool, a connection pooler (`PgBouncer`), keep-alives.
- **Case 3 (`nf_conntrack` Table Full):** total tracked flows across all destinations hit `nf_conntrack_max`, bloated by the 5-day default established TCP timeout (432,000 s), with `nf_conntrack: table full, dropping packet` in `dmesg`. Fix: shorten timeouts to `3600 s`, raise `nf_conntrack_max` and `hashsize`, `notrack` for stateless high-rate flows.
</details>

<details>
<summary>14. Summarize the root cause and fix of Case 4 (Multi-NIC ARP Flux and `rp_filter`).</summary>

Linux uses the weak host model, so a server with several NICs on one subnet answers ARP for any of its local IPs from whichever NIC handles the broadcast first (ARP flux), and routes replies using only the default gateway in the `main` table. Strict `rp_filter = 1` then silently drops incoming packets (counted in `IPStatsInAddrErrors`). Fix: give each NIC its own subnet and routing table (`ip rule from <ip> lookup <table>`), and set **`arp_ignore = 1`**, **`arp_announce = 2`**, **`rp_filter = 2`** (loose).
</details>

<details>
<summary>15. Summarize the root cause and fix of Case 5 (UDP Receive Buffer Overflow) and Case 10 (TCP Zero Window).</summary>

- **Case 5:** UDP has no flow control and no retransmissions. When a telemetry or logging daemon (StatsD, syslog, gNMI or NetFlow collector) cannot `recvfrom()` fast enough during a burst, the socket buffer (`rmem_default`) fills and the kernel silently drops datagrams, counted in **`UdpRcvbufErrors` in `nstat -az`**. Fix: raise `net.core.rmem_max` and `SO_RCVBUF`, scale workers with **`SO_REUSEPORT`**.
- **Case 10:** the capture shows `win 0` from the receiver (`tcp.analysis.zero_window`): the network delivers bytes faster than the receiving application reads them, perhaps blocked on disk I/O, garbage collection or a CPU lock.
</details>

<details>
<summary>16. In Case 7 (TCP Checksum Offload Bug), how do you distinguish a real hardware/driver checksum bug from the normal benign `[bad tcp cksum]` seen in `tcpdump`?</summary>

On the sending host `[bad tcp cksum]` is normal with TX checksum offload, because `AF_PACKET` taps the packet before the NIC computes the checksum. Run `tcpdump` on the receiving host instead. If bad checksums still appear there, after crossing the sender's NIC and the wire, and `TcpInCsumErrors` rises in `nstat -az` on the receiver, the sender's NIC driver or firmware has a real TX offload bug. Mitigate with `sudo ethtool -K <dev> tx off`, then update firmware and driver.
</details>

<details>
<summary>17. Summarize the root cause and fix of Case 8 (`PFC` Storm Collapsing an `NCCL` Job).</summary>

A multi-node RoCEv2 job runs at full speed for 5 minutes, then a synchronized collective incast hits a switch whose ECN thresholds `Kmin` and `Kmax` are set higher than its PFC `XOFF` threshold. ECN and CNP should slow the sending QPs gently, but the buffers reach `XOFF` first. The switch sends link-level PFC pause frames (millions/s in `ethtool -S rx_pause`) that freeze whole priority classes hop by hop across the leaf-spine fabric. Fix: enforce `XON < ECN Kmin < ECN Kmax < PFC XOFF`, verify DSCP-to-priority trust on all NICs and switches, and enable the PFC watchdog.
</details>

<details>
<summary>18. Summarize the root cause and fix of Case 9 (Pod `veth` CPU Bottleneck) and Case 11 (Asymmetric Host-BGP ECMP Reordering).</summary>

- **Case 9:** a single high-throughput TCP flow crossing a container `veth` pair pins one core at 100% `NET_RX_SOFTIRQ`, capping the flow near 15 Gb/s. Fix: `hostNetwork: true`, Cilium eBPF host routing, `ipvlan`, or `SR-IOV` or RDMA secondary interfaces.
- **Case 11:** a host advertises a VIP over BGP to two ToRs, and per-packet hashing (`balance-rr`) or miskeyed hashing spreads one TCP flow across paths of unequal latency. Packets arrive out of order and trigger triple duplicate ACKs, cutting the rate. Fix: consistent 5-tuple flow hashing (`layer3+4` or `fib_multipath_hash_policy=1`) and equal-cost paths.
</details>

<details>
<summary>19. Summarize the root cause and fix of Case 14 (Silent Corruption and a "Slow Rail" in a 4,000-GPU Cluster).</summary>

In synchronous training, `AllReduce` makes every rank wait for the slowest GPU or rail. A dirty or degrading optical transceiver on one port of one node shows low DOM `Rx power` in `ethtool -m`, causing a high pre-FEC bit error rate (`rx_corrected_bits`), then uncorrectable FEC codewords, CRC drops and RDMA go-back-N retransmissions. The link never goes DOWN, so alerts stay green, yet step times drop 15% across all 4,000 GPUs. Fix: alert on rising FEC and CRC error rates, low DOM optical power and per-rail RDMA retransmission counters, then cordon and drain the node and clean or replace the transceiver or fiber.
</details>

<details>
<summary>20. Why is comparing a "broken" node against a "working" sibling node (`diff`) one of the fastest troubleshooting techniques in AI clusters?</summary>

In a homogeneous GPU cluster every node runs the same image and cabling plan, so configuration or hardware drift explains most single-node anomalies: a node that negotiated `100G` instead of `400G`, a NIC on `MTU 1500`, a missing `ip rule`, an outdated `mlnx_ofed` driver, a loose optic. Run `netdiag.sh` on the slow node and a healthy sibling in the same rack, then diff their `ethtool`, `sysctl`, `ip route` and counter outputs. The discrepancy shows up in seconds.
</details>
