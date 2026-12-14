---
id: "tr-net-06"
title: "Linux networking in practice"
sidebar_label: "6. Linux networking"
sidebar_position: 6
description: "Inspecting interfaces and counters with ip and ethtool, persistent network configuration, sockets, netfilter and conntrack, policy routing, bonding, MTU and tuning, namespaces and container networking, and packet capture for Linux, Kubernetes and GPU-node troubleshooting."
---

# Linux networking in practice

A Linux server can have a perfect network card and still lose traffic, send replies out the wrong port, or drop new connections when a table fills up. This chapter gives you the Linux side of the network, in the order you need it during an incident. You will look at interfaces and addresses first, then sockets and counters, then the firewall and connection table, then routing, bonding and MTU, then the containers and pods that run on the node, and finally the packet capture tools that prove what really happened.

## 2.22 Linux networking I: inspecting state with ip, ss, counters and the observability toolkit

### Basics before you start

In simple words, this part is about looking at the network of one Linux machine. Some words come up again and again.

- **Interface.** A network device the kernel knows about. It can be a physical port, a virtual cable or a bridge. Each one has a name, such as `eth0` or `ens3`.
- **MAC address.** The hardware address of an interface. It is used only on the local link, the cable or the switch segment that the interface sits on.
- **IP address.** The address that routing uses, such as 10.23.2.4/24. The `/24` is the prefix length. It says how many leading bits name the network.
- **Route.** A rule that says which interface, and which next hop, to use for a destination. The `default` route catches everything that no other route matches.
- **Neighbour.** A machine on the same link whose MAC address the kernel has learned. IPv4 learns neighbours with ARP and IPv6 with NDP. The `ip neigh` table is the cache of those answers.
- **Link and carrier.** The link is the connection itself. Carrier means a signal is detected on it. No carrier usually means no cable, a dead transceiver or a switch port that is down.
- **Counter.** A number that only goes up, such as bytes received or packets dropped. You learn something from how fast it changes, not from its total.

A tiny example. Your server has `eth0` with address 10.0.0.5/24 and a default route through 10.0.0.1. `ip -br addr` shows `eth0` as UP with that address. `ip route get 8.8.8.8` shows the packet leaving `eth0` towards 10.0.0.1. If `ip neigh` shows 10.0.0.1 as FAILED, the server cannot even reach its gateway. The problem sits one layer below the routes, so you check the link and the neighbour before you touch the application.

### 1. The kernel's view: network interfaces

A network card can work perfectly while its traffic still goes the wrong way, so you need the kernel's model first. The kernel keeps hardware and protocol apart. A **network interface** (netdev) connects the **physical layer** (driver, NIC, link) to the **internet layer** (IP addresses and routes). Configuring an interface means binding IP addressing to a device, and that device can be real hardware or a virtual one. The IP layer does not care whether the other side is copper, a virtual cable inside a container host, or a tunnel.

Interface names tell you where a device came from. `lo` is loopback (index 1). `eth0` is the legacy name. Predictable names encode location: `eno1` is an onboard NIC, `ens3` a hotplug slot, `enp0s31f6` PCI bus 0, slot 31, function 6, `wlp3s0` a wireless device.

Many interfaces are virtual: `bridge`, `bond`, `vlan` (`eth0.100`), `veth`, `vxlan`, `tun/tap`, `wireguard`, `dummy`, `macvlan`, `ipvlan`, `gre`, `ib0` (IPoIB), `docker0`, `cni0`, `flannel.1`, `cali*`, `br-*`. To the IP layer they behave like physical ones, which is why overlays, containers and VPNs work. Each tool you use looks at one layer, and knowing the layer tells you which tool to reach for first.

### 2. The `ip` command family

![ip command family](/img/tr/net-06/01-ip-family.jpg)

*Figure 2.22.1. The six ip subcommands and the bottom-up check order.*

The `ip` command (iproute2) replaced `ifconfig`, `route`, `arp` and `netstat -r`. It talks to the kernel over netlink and handles IPv4, IPv6 and every virtual device type. The `-br` flag prints one line per interface, `-c` adds colour, `-j` prints JSON.

```bash
ip -br addr                 # brief: interface, state, addresses       (ip -c for colour, ip -j for JSON)
ip -br link                 # link state and MAC
ip addr show dev enp0s31f6  # full details of one interface
ip -d link show vxlan0      # -d: type-specific details (bond mode, vlan id, vxlan params)
ip -s link show eth0        # RX/TX counters: bytes, packets, errors, dropped, overrun, carrier, collisions
ip -s -s link show eth0     # extra detail on errors
ip route ; ip route get 10.30.7.8 ; ip -6 route
ip neigh                    # ARP/NDP cache and states (REACHABLE, STALE, DELAY, PROBE, FAILED, INCOMPLETE)
ip rule ; ip route show table all
ip maddr                    # multicast memberships
ip netns list ; ip -n ns1 addr   # namespaces
ip monitor                  # live netlink events: link, addr, route, neigh changes
ip -j addr | jq '.[] | {ifname, addr_info}'     # machine-readable output for scripts
```

Use the brief view first (does the interface exist and hold the expected address?), then the full view (carrier, MTU, where each address came from). Read `ip addr` from top to bottom: the first line describes the link, the indented lines its addresses.

#### The six `ip` subcommands

Each subcommand manages one part of the kernel's network state. Learn which part each one owns, and you will know where to look first.

| Subcommand | What it manages | First command to try |
|---|---|---|
| `ip link` | Interfaces: up or down, MTU, MAC address, device type | `ip -br link` |
| `ip addr` | IP addresses bound to each interface | `ip -br addr` |
| `ip route` | The routing table: where each destination network goes | `ip route get 10.30.7.8` |
| `ip neigh` | The neighbour cache: ARP entries for IPv4 and NDP entries for IPv6 | `ip neigh` |
| `ip rule` | Policy rules that choose which routing table to query | `ip rule` |
| `ip netns` | Network namespaces, which are separate copies of the network stack | `ip netns list` |

The neighbour states tell you how fresh each entry is. REACHABLE means the neighbour answered recently. STALE means the kernel still has the MAC address but has not confirmed it lately, and it will use it while it checks again. DELAY and PROBE mean the kernel is actively checking. FAILED means it asked and got no answer. INCOMPLETE means the request is still waiting. A gateway in FAILED or INCOMPLETE state is the most common reason a host can reach nothing outside its subnet.

`UP` means the interface is administratively enabled. `LOWER_UP` means carrier is detected, and `NO-CARRIER` means no link. `UP` without `LOWER_UP` is what you see when the port is enabled but nobody plugged in the cable, or the far-side switch is down. You will also see `BROADCAST`, `MULTICAST`, `PROMISC`, `SLAVE`/`MASTER` (bond and bridge relationships). `state` reads `UP`, `DOWN`, `UNKNOWN` or `LOWERLAYERDOWN`. The same line carries `mtu`, `qdisc` (the egress scheduler: `fq_codel`, `mq`, or `noqueue` for virtual devices) and `qlen`. Below it, `link/ether` is the MAC, and the `inet`/`inet6` lines hold addresses with prefix lengths. The `scope`, `dynamic`, `secondary` and `noprefixroute` markers and lifetimes tell you where an address came from (DHCP and SLAAC addresses expire).

```text
2: enp0s31f6: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP group default qlen 1000
    link/ether 40:8d:5c:fc:24:1f brd ff:ff:ff:ff:ff:ff
    inet 10.23.2.4/24 brd 10.23.2.255 scope global noprefixroute enp0s31f6
       valid_lft forever preferred_lft forever
    inet6 2001:db8:8500:e:52b6:59cc:74e9:8b6e/64 scope global dynamic noprefixroute
       valid_lft 86054sec preferred_lft 86054sec
    inet6 fe80::d05c:97f9:7be8:bca/64 scope link noprefixroute
```

These commands change configuration temporarily. The changes are lost on reboot or when a manager reconfigures the interface.

```bash
sudo ip link set eth1 up ; sudo ip link set eth1 mtu 9000
sudo ip addr add 10.100.0.45/24 dev eth1 ; sudo ip addr del 10.100.0.45/24 dev eth1
sudo ip route add default via 10.100.0.1 dev eth1
sudo ip link add link eth0 name eth0.100 type vlan id 100
sudo ip link set eth1 down ; sudo ip addr flush dev eth1
```

Manual configuration suits experiments and emergencies, but a route added by hand at 2 a.m. is gone at the next reboot. It also conflicts with the manager that owns the interface, because a running DHCP client or NetworkManager will undo or fight your change. Once you know what works, move it into the manager's configuration file. The legacy tools (`ifconfig`, `route`, `arp`, `netstat`, from `net-tools`) may not be installed and miss newer features, but you will still see them in old documentation.

#### `ethtool`: the hardware side

Where `ip` shows the kernel's view, `ethtool` shows the NIC itself: link speed, driver, ring buffers (the queue of packet slots shared between NIC and driver), queues, offloads (jobs such as checksumming the NIC does for the CPU) and optics.

```bash
ethtool eth0                  # link status, speed/duplex, auto-negotiation, supported/advertised modes, port
ethtool -i eth0               # driver, firmware, bus info
ethtool -S eth0               # driver/NIC statistics (per-queue, rx_missed, rx_no_buffer, tx_timeouts, pause frames, ecn marks)
ethtool -g eth0 ; sudo ethtool -G eth0 rx 4096 tx 4096    # ring buffer sizes
ethtool -l eth0 ; sudo ethtool -L eth0 combined 16        # queue/channel counts (RSS)
ethtool -k eth0 ; sudo ethtool -K eth0 gro off            # offloads: tso gso gro lro rxhash, checksums, tunnel segmentation
ethtool -c eth0 ; sudo ethtool -C eth0 adaptive-rx on     # interrupt coalescing
ethtool -a eth0                                          # pause frame (802.3x) settings
ethtool -x eth0 ; ethtool -n eth0                        # RSS indirection table, flow classification rules
ethtool -m eth0                                          # transceiver/optics diagnostics (power, temperature, vendor)
ethtool --show-fec eth0 ; ethtool -T eth0                # forward error correction ; timestamping/PTP capabilities
```

`Link detected: no` means a pulled cable or a down switch port. A 100 GbE NIC negotiating 25 GbE shows the lower figure in `Speed:`. A half-duplex or wrong-speed link is a classic cause of mystery throughput loss, and `ethtool -m` reveals dirty optics (low RX power) before they cause CRC errors. Example: a server moved to a new rack trains at a fraction of the expected rate. `ethtool` shows a lower speed than the NIC supports, `ethtool -m` shows low receive power, and cleaning the connector restores the speed. Check `ethtool` first whenever a link is slower than expected.

### 4. Sockets: how processes use the network

A **socket** is the kernel interface through which a process reads and writes network data, on the boundary between user-space applications and the kernel's transport layer. Types: **stream** (`SOCK_STREAM`, TCP), **datagram** (`SOCK_DGRAM`, UDP), **raw** (`SOCK_RAW`, ICMP tools), **packet** (`AF_PACKET`, tcpdump), **netlink** (`AF_NETLINK`, kernel configuration), **Unix domain** (`AF_UNIX`, local IPC) and **vsock** (VM host to guest).

A TCP server follows a fixed life cycle: `socket()`, `bind(addr:port)`, `listen(backlog)`, then a loop where each `accept()` returns a *new* connected socket for `read/recv` and `write/send`, ending in `close()`. The server therefore holds a **listening socket** (stays open for the next caller) and one **per-connection socket** per client. Traditional servers `fork()` per connection or use pre-fork pools. Modern servers use event loops (`epoll`, `io_uring`) to handle thousands of connections per thread.

Sockets are file descriptors: they appear in `/proc/<pid>/fd`, are limited by `ulimit -n` and `fs.file-max`, and are inherited across `fork`. The bind address decides who can reach the service: `0.0.0.0` or `::` listens on all addresses, `127.0.0.1` only local clients, a specific address only that interface. `SO_REUSEADDR` and `SO_REUSEPORT` allow restarts and multi-process load sharing. `SO_KEEPALIVE`, `TCP_NODELAY` and `SO_RCVBUF/SO_SNDBUF` tune behaviour (see the TCP tuning material).

#### Inspecting sockets

```bash
ss -tulpn                     # listening TCP/UDP sockets with owning processes (root for -p of others)
ss -tan state established     # established TCP; states: listen, syn-sent, syn-recv, fin-wait-1/2, time-wait, close-wait, last-ack...
ss -tn dst 10.0.0.5           # filter: dst/src, sport/dport (e.g. 'sport = :443')
ss -ti                        # TCP internals per socket (rtt, cwnd, retrans, delivery_rate, bytes_acked, limits)
ss -tiepm                     # + extended info, processes, memory
ss -s                         # summary: totals per state
ss -xlp                       # Unix domain listeners
ss -K dst 10.0.0.5 dport = 22 # kill matching sockets (CONFIG_INET_DIAG_DESTROY)
sudo lsof -iTCP -sTCP:LISTEN -nP          # which process listens on which port
sudo lsof -i :443 -nP                     # who uses port 443 ; lsof -i@10.0.0.5 ; lsof -U for Unix sockets
sudo lsof -p <pid> -a -i -nP              # a process's network sockets
netstat -tulpn ; netstat -s                # legacy equivalents (netstat -s = protocol statistics)
nc -zv 10.0.0.5 22 443 ; nc -l 5000 ; echo hi | nc -u host 5000    # netcat: connect/listen/test (-z scan, -u UDP)
telnet example.org 80          # raw TCP client: type GET / HTTP/1.1 / Host: example.org
curl -v --trace-ascii trace.txt http://example.org/    # protocol-level view: connect, headers, body
```

A TCP service is an uninterrupted two-way byte stream, and the header/data split of HTTP exists only inside the user-space program, so you can debug any text protocol by hand with `telnet` or `curl`.

Read `Recv-Q` and `Send-Q` with the socket state. On a listening socket they show the accept queue length and limit. On an established socket they count unread and unsent bytes. A `Recv-Q` that stays above zero means the application is not reading. A growing `Send-Q` means the network or peer is slow or stalled. Many `CLOSE-WAIT` sockets mean the application is not closing connections. Many `SYN-SENT` sockets mean the peer or path is blocking. Many `TIME-WAIT` sockets are normal churn (see the TCP handshake and teardown material).

`lsof -i` also lists programs using network ports. As a regular user you see only your own processes, as root the whole system. `lsof` resolves IPs to hostnames and ports to names, which is slow, so use `sudo lsof -n -P -i` on a busy host.

```text
# lsof -i
COMMAND   PID  USER FD TYPE   DEVICE SIZE/OFF NODE NAME
rpcbind   700  root  8u IPv4    10508      0t0  TCP *:sunrpc (LISTEN)
cupsd    1010  root  9u IPv6 42321174      0t0  TCP ip6-localhost:ipp (LISTEN)
ssh     14366 juser  3u IPv4 38995911      0t0  TCP thishost.local:55457->somehost.example.com:ssh (ESTABLISHED)
```

### 5. Counters: where packets disappear

![Packet drops](/img/tr/net-06/02-packet-drops.jpg)

*Figure 2.22.2. The receive path and the counter that shows a drop at each stage.*

Nobody sees a packet vanish, so counters are the evidence, and each layer records its own drops.

| Tool | What it shows |
|---|---|
| `ip -s link` | Per-interface RX/TX bytes, packets, **errors**, **dropped**, **overrun**, carrier errors |
| `ethtool -S eth0` | NIC/driver counters: `rx_crc_errors`, `rx_missed_errors`, `rx_no_buffer`, `tx_timeout`, per-queue stats, pause and ECN/CNP counters |
| `nstat -az` / `nstat -d 1` | Kernel SNMP/netstat counters as deltas: `TcpRetransSegs`, `TcpExtListenOverflows`, `TcpExtTCPTimeouts`, `IpInDiscards`, `UdpRcvbufErrors` |
| `netstat -s` | The same counters grouped by protocol (verbose) |
| `cat /proc/net/softnet_stat` | Per-CPU softirq processing: column 2 `dropped` (backlog full), column 3 `time_squeeze` (budget exhausted) |
| `sar -n DEV,EDEV,TCP,ETCP,SOCK 1` | Time series: throughput, packet rates, errors, TCP rates, retransmits |
| `nicstat 1` | Per-interface **utilisation** and **saturation** |
| `tc -s qdisc show dev eth0` | Egress queue drops, requeues, backlog (queueing basics are in the tc and qdisc section of the tuning material) |
| `conntrack -S`, `dmesg` | Connection tracking failures: `insert_failed`, `drop`, `table full` |

Read each counter by type. **Errors** with CRC, frame or length labels point to the physical layer (cable, optics, FEC, speed/duplex mismatch). **Dropped**, **missed** and **no_buffer** mean the host could not keep up: larger rings, more RSS queues, correct IRQ affinity, more CPU, or XDP. Softnet `dropped` and `time_squeeze` point to softirq starvation, tuned with `net.core.netdev_budget` and `netdev_max_backlog`, or with RPS and RFS. TCP retransmits point to loss on the path (compare with a baseline, since Internet-facing flows retransmit more than rack-local ones). `ListenOverflows` means the accept queue is full, and `UdpRcvbufErrors` that socket buffers overflowed. Pause and PFC counters show backpressure (the lossless fabric and flow-control topic).

Always work with **deltas**: counters only grow, and a million drops might have happened last year. Read once, wait with the workload running, read again, subtract. A zero difference is old history, a rising one is live and tells you which layer to start at. `nstat` and `sar` do this for you.

A quick first-pass script for links, speeds, errors, TCP, softnet and conntrack:

```bash
echo "== links ==";   ip -br link; ip -br addr
echo "== speeds ==";  for i in /sys/class/net/*/speed; do echo "$i: $(cat $i 2>/dev/null)"; done
echo "== errors ==";  ip -s link | awk '/^[0-9]+:/{n=$2} /RX:/{getline; rx=$3" err,"$4" drop,"$5" over"} /TX:/{getline; print n, "RX", rx, " TX", $3" err,"$4" drop,"$5" carr"}'
echo "== tcp ==";     nstat -az | egrep 'TcpRetransSegs|TcpExtListenOverflows|TcpExtTCPTimeouts|TcpExtTCPSynRetrans|IpInDiscards|UdpRcvbufErrors'
echo "== softnet =="; awk '{print NR-1, "dropped="strtonum("0x"$2), "squeezed="strtonum("0x"$3)}' /proc/net/softnet_stat
echo "== conntrack =="; conntrack -C 2>/dev/null; sysctl -n net.netfilter.nf_conntrack_max 2>/dev/null
```

### 6. Putting it together: a top-down and bottom-up checklist

Go top-down from the application symptom, or bottom-up from the hardware. If the application reports the failure, go top-down. If counters are already rising, go bottom-up. A timeout rather than a refusal already rules out a closed port.

#### Top-down: from the application symptom to the wire

Start at the top and work down.

1. Is the process running and listening (`ss -tulpn`, `systemctl status`)? On the expected address and port, loopback or all addresses? Is the accept queue (`ss -ltn` Recv-Q) full?
2. Can a local client connect (`nc -zv localhost port`)? Can a peer (`nc -zv host port`)? Refusal or timeout (see the TCP troubleshooting topics)?
3. Is DNS correct (`getent hosts`, `dig`, DNS basics)? Are proxy variables set (`env | grep -i proxy`)?
4. Which route and source address does the kernel choose (`ip route get <dst>`, routing basics)? Is policy routing (`ip rule`) or rp_filter involved?
5. Does the firewall allow it (`nft list ruleset`, `iptables -S`, cloud security groups)? Check conntrack too (netfilter and conntrack).
6. Does `ip neigh` show FAILED or INCOMPLETE? Is the link layer reachable (`arping`)?
7. Is the interface healthy (`ip -s link`, `ethtool`, `ethtool -S`, optics, MTU, speed)?
8. Capture packets at the interface and at the peer (packet capture).

#### Bottom-up: from the hardware up

Start at the bottom and work up. Is the link up? speed and FEC correct? errors rising? ring buffers dropping? an IRQ or CPU saturated (`mpstat -P ALL 1`, `/proc/interrupts`, `softirqs`)? driver or firmware issue? qdisc drops? IP-layer counters? TCP retransmits? is the application reading its data?

| Symptom | First checks | Typical causes |
|---|---|---|
| Interface up but no connectivity | `ip route get`, `ip neigh`, `arping`, `tcpdump` | Wrong VLAN, gateway ARP failing, firewall, rp_filter, duplicate IP, wrong MTU |
| Throughput lower than line rate | `ethtool` speed, `ss -ti` limiter, `iperf3 -P`, CPU/IRQ, MTU | Negotiated 10G on 100G NIC, single flow limits, no offloads, IRQ on wrong NUMA node, RSS queues=1 |
| Drops with low utilisation | `ethtool -S`, `softnet_stat`, `tc -s` | Ring too small, microbursts, softirq budget, qdisc limits |
| Intermittent latency spikes | `tcpretrans`, `nstat`, `ss -ti`, `perf` | RTO retransmits, conntrack full, DNS timeouts, CPU scheduling |
| Connections refused/reset | `ss -ltn`, firewall logs, `tcpdump` RST | Not listening, backlog, firewall reject, middlebox idle-timeout resets |
| "Works for small, hangs for large" | `ping -M do -s`, `tracepath` | MTU black hole (the MTU section of the diagnostic tools) |
| After reboot config lost | manager, `ip` vs persistent files | Manual config not persisted; manager overriding |

### 7. Common mistakes

- Using `ifconfig`, `route` or `netstat` knowledge from old guides and missing the modern fields in `ip -s` and `ss -ti`.
- Making manual `ip` changes and expecting them to persist, or two managers fighting over one interface.
- Reading cumulative counters without deltas, or ignoring physical errors while looking only at host drops.
- Blaming "the network" before checking the socket (Recv-Q/Send-Q), the application, DNS or the firewall.
- Testing throughput with one TCP flow on a 100G link, not pinned to the NIC's NUMA node.
- Capturing at a high rate on the host you are testing, which perturbs results.
- Forgetting that `lsof` and `ss` without root show only your own processes.
- Assuming loopback tests prove external reachability (the kernel short-circuits local traffic).

### How it fails

In simple words, these are the interface and configuration failures seen most often. Each item gives the symptom, the cause and the first check.

1. **The interface is UP, but there is no connectivity.** The state shows `UP` but not `LOWER_UP`, so no carrier is seen. The cause is an unplugged cable, a dead optic or a far-side switch port that is down. Check `ip -s link`, `ethtool eth0` for `Link detected`, and `ethtool -m` for optics.
2. **A link trains at a fraction of its speed.** `ethtool` reports a lower `Speed:` than the NIC supports, often with a half-duplex or wrong-speed negotiation. Check the switch port settings, then clean or replace the optics, and re-run `ethtool`.
3. **Routes or addresses disappear after a reboot.** They were added with `ip` by hand and never written to a manager file. Move them into Netplan, NetworkManager or networkd, and test with `netplan try` first.
4. **Two managers fight over one interface.** The address changes or the default route flaps every few minutes. Check `nmcli device status` and `networkctl list` for the same link, and keep one owner.
5. **Drops rise while the link looks healthy.** `ip -s link` shows no errors, but `dropped` or `overrun` climbs. Check `ethtool -S` for `rx_missed` or `rx_no_buffer`, then the ring sizes with `ethtool -g`.
6. **A gateway shows FAILED in the neighbour table.** The host cannot reach anything off its subnet. Check `ip neigh`, the VLAN tag and the switch port, then send a manual ARP probe with `arping`.
7. **Counters look huge, so the team assumes a current problem.** The totals are old history. Take two readings and subtract, or use `nstat -d 1` to see the live rate.

### Checkpoint questions (20)

<details>
<summary>2. In `ip link` / `ip addr` output, what is the difference between `UP` and `LOWER_UP` (`NO-CARRIER`)?</summary>

`UP` means the interface is administratively enabled in software (`ip link set dev eth0 up`). `LOWER_UP` means the PHY detected a valid layer-1 carrier signal from the switch. `UP` with `state DOWN` and `NO-CARRIER` means enabled in the OS but something physical is wrong: unplugged cable, dead transceiver, a shut switch port, or a FEC mismatch.
</details>

<details>
<summary>8. What do the `Recv-Q` and `Send-Q` columns in `ss` output mean for a `LISTEN` socket versus an `ESTAB` socket?</summary>

On a `LISTEN` socket (`ss -ltn`), `Recv-Q` is the number of completed connections waiting in the accept queue for `accept()`, and `Send-Q` is the queue's maximum, `min(backlog, somaxconn)`. When `Recv-Q` reaches `Send-Q` the queue is full and new connections are dropped and counted in `TcpExtListenOverflows`.

On an `ESTAB` socket, `Recv-Q` is received bytes unread in the kernel buffer (persistently high means the application is stalled or slow) and `Send-Q` is bytes sent that the peer has not yet acknowledged.
</details>

<details>
<summary>11. How do you distinguish Physical Link Errors, NIC Ring Buffer Drops, SoftIRQ Backlog Drops, and Socket Buffer Drops across Linux counters?</summary>

- **Physical layer** (bad cable, dirty optic, wrong FEC): `rx_crc_errors` and `rx_frame_errors` in `ethtool -S`, `RX errors` in `ip -s link`.
- **NIC/DMA ring exhaustion** (frames arrive faster than the driver replenishes descriptors): `rx_missed_errors` and `rx_no_buffer` in `ethtool -S`, `RX overruns`/`dropped` in `ip -s link`. Fix with `ethtool -G` (bigger ring), `ethtool -L` (more RSS queues), IRQ/NUMA pinning.
- **SoftIRQ/NAPI starvation**: column 2 (`dropped`) and 3 (`time_squeeze`) of `/proc/net/softnet_stat`. Fix with `netdev_budget`, `netdev_max_backlog`, RPS.
- **Socket buffer overflow** (slow application): `UdpRcvbufErrors`, `TcpExtListenOverflows`, `TCPRcvPruned` in `nstat -az`.
</details>

<details>
<summary>20. Walk through the 8-step Top-Down checklist when a remote client cannot connect to a service on a Linux host.</summary>

1. **Process and socket:** `sudo ss -tulpn`. Listening on `0.0.0.0`/`::` or only `127.0.0.1`? Is `Recv-Q` below `Send-Q`?
2. **Local vs remote connect:** `nc -zv 127.0.0.1 <port>` locally, `nc -zv <host_ip> <port>` from a peer. `Connection refused` is a RST, `timed out` is a drop.
3. **DNS and proxy environment:** `getent hosts <name>`, `env | grep -i proxy`.
4. **Routing and `rp_filter`:** `ip route get <client_ip>`, `ip rule show`.
5. **Firewall and conntrack:** `sudo nft list ruleset`, cloud security groups, `conntrack -S`.
6. **Layer 2 neighbor:** `ip neigh show`, `REACHABLE` or `FAILED`?
7. **NIC and counters:** `ip -br link`, `ethtool <dev>`, `ip -s link`, `nstat -az`.
8. **Packet capture:** `sudo tcpdump -ni <dev> host <client_ip> and port <port>`.
</details>

## 2.23 Linux networking II: netfilter, nftables, conntrack and NAT

### Basics before you start

In simple words, this part is about the firewall and address-rewriting code that lives inside the Linux kernel. Some words come up again and again.

- **Netfilter.** The kernel framework that lets code inspect and change packets as they pass through the stack. Firewalls, NAT and connection tracking all plug into it.
- **Hook.** A fixed point on the packet's path where netfilter calls its handlers. There are five: `prerouting`, `input`, `forward`, `output` and `postrouting`.
- **Chain.** An ordered list of rules attached to a hook, or a named list you jump to from another chain. The kernel reads it from top to bottom.
- **Rule.** A match plus an action. For example, "if the destination port is 22 and the source is 10.20.0.0/24, accept". The first rule that matches a packet decides its fate, unless the action is only to continue.
- **Default policy.** What happens when no rule matches. A chain with policy `drop` discards everything it does not explicitly accept.
- **NAT (network address translation).** Rewriting the source or destination address, or port, of a packet. The reply is rewritten back so both sides keep talking.
- **Conntrack.** The kernel's table of active flows. It remembers each connection so that replies are recognised and NAT can be reversed.

A tiny example. A server should accept SSH only from the office subnet 10.20.0.0/24, and drop everything else that comes in. You set the `input` chain to policy `drop`, then add one rule: accept TCP port 22 from 10.20.0.0/24. A packet from 10.20.0.7 to port 22 matches that rule and is accepted. A packet from 203.0.113.9 to port 22 matches nothing and is dropped by the default policy. The order of the rules matters, and that is the first thing to check when a rule "does not work".

### 1. Netfilter architecture

![NAT on Linux: SNAT, DNAT and conntrack](/img/tr/net-06/10-nat-conntrack.jpg)

*Figure 2.23.1. SNAT, DNAT and masquerade at the netfilter hooks, conntrack state and common NAT failures.*

![Netfilter hooks](/img/tr/net-06/03-netfilter.jpg)

*Figure 2.23.1. Netfilter hooks, tables and rule evaluation.*

Netfilter is the framework of inspection points, called hooks, along the kernel's packet path. Subsystems (iptables, nftables, conntrack, NAT, IPVS, SELinux secmark, bridge filters) register handlers on a hook with a priority. The kernel calls them in order and each returns a verdict: accept, drop, queue to userspace, stolen, or continue. `iptables` and `nftables` are user-space front ends to different kernel implementations of rule evaluation.

| Hook | iptables chain | Triggered when |
|---|---|---|
| `prerouting` | PREROUTING | Any packet arrives from an interface, before the routing decision (DNAT happens here) |
| `input` | INPUT | The routing decision says the packet is for this host |
| `forward` | FORWARD | The routing decision says to route it to another host |
| `output` | OUTPUT | A locally generated packet leaves a local process |
| `postrouting` | POSTROUTING | Any packet is about to leave an interface, after routing (SNAT/masquerade happens here) |

DNAT has to change the destination before the kernel decides where to send the packet, so it lives in `prerouting` (and `output` for local traffic). SNAT has to wait until the outgoing interface is chosen, so it lives in `postrouting` (and `input`).

| Source → destination | Hooks (in order) |
|---|---|
| Local process → local (loopback) | output, postrouting, then loopback re-entry: prerouting, input |
| Local process → external | output, postrouting |
| External → this host | prerouting, input |
| External → external (routed) | prerouting, forward, postrouting |

Reverse-path filtering (covered with the routing basics) drops packets with impossible source addresses, such as `127.0.0.1` arriving on an external interface. Disabling it is risky, because services trusting localhost traffic can then be attacked from the network, and a Kubernetes CVE exploited a similar assumption. Keep `rp_filter` at least in loose mode, and turn on `log_martians` while investigating.

#### Tables and chains in iptables

iptables groups rules into tables, each with a purpose, and a table holds chains (hook points or user-defined chains).

| Table | Purpose | Built-in chains |
|---|---|---|
| `filter` | Accept/drop/reject (default table) | INPUT, FORWARD, OUTPUT |
| `nat` | Address translation (first packet of a flow only) | PREROUTING, INPUT, OUTPUT, POSTROUTING |
| `mangle` | Modify fields (TOS/DSCP, TTL, marks, MSS clamping) | all five |
| `raw` | Exempt from conntrack (`NOTRACK`/`CT --notrack`), early drop | PREROUTING, OUTPUT |
| `security` | SELinux secmark | INPUT, FORWARD, OUTPUT |

Within a hook, tables run in priority order: raw → mangle → nat(dnat) → filter → security → nat(snat). Each rule has a match and a target (`ACCEPT`, `DROP`, `REJECT`, `LOG`, `DNAT`, `SNAT`, `MASQUERADE`, `MARK`, `TCPMSS`, `RETURN`, or a jump to a user chain), and every chain has a default policy. Rules are checked one at a time until a terminating target matches, so the cost grows with rule count. That is a real problem on Kubernetes nodes with many services (kube-proxy in iptables mode).

#### nftables

nftables (kernel 3.13+, default in modern distributions) replaces iptables, ip6tables, arptables and ebtables with one framework and one tool, `nft`. Rules compile to bytecode evaluated by a small in-kernel virtual machine. The ruleset can be replaced atomically (the old rules stay active until the new set is complete), and it offers efficient hash, rbtree and interval sets and maps.

On many systems the `iptables` binary is really `iptables-nft`, a compatibility layer translating old syntax into nftables objects (check with `iptables --version`). Do not mix legacy and nft variants carelessly.

The model has five parts:

- **Family**: `ip`, `ip6`, `inet` (IPv4 and IPv6 in one table), `arp`, `bridge`, `netdev` (ingress on an interface, before most of the stack).
- **Table**: a namespace for chains, sets and maps, such as `table inet filter`.
- **Chain**: a base chain attaches to a hook with a `type` (filter, nat, route), a `hook`, a `priority` (lower runs earlier) and a `policy`. Regular chains are jump targets.
- **Rule**: expressions that match then act, such as `tcp dport 22 ct state new accept`, `ip saddr @blocklist drop`, `counter`, `log prefix "x "`, `limit rate 10/second`, `masquerade`, `dnat to 10.0.0.20:443`, `meta mark set 0x10`.
- **Set or map**: a collection of addresses, ports or interfaces (`type ipv4_addr; flags interval; timeout 1h`), or a key-to-value map for DNAT tables and verdict maps.

```bash
sudo nft list ruleset                           # everything
sudo nft list table inet filter -a              # with handles (to delete a rule)
sudo nft -f /etc/nftables.conf                  # atomically load a file ; -c to check syntax only
sudo nft monitor trace                          # live packet tracing (with 'nftrace set 1' rules)
sudo nft add rule inet filter input tcp dport 22 accept
sudo nft delete rule inet filter input handle 5
sudo nft flush ruleset                          # careful: opens a default-deny box or drops your SSH if policy drop
sudo systemctl enable --now nftables            # loads /etc/nftables.conf at boot
```

### 2. Connection tracking (conntrack)

![Conntrack](/img/tr/net-06/04-conntrack.jpg)

*Figure 2.23.2. Conntrack states, an entry, timeouts and a full table.*

Conntrack (module `nf_conntrack`) is the kernel's table of active flows. It lets netfilter make stateful decisions and lets NAT translate replies back to the right client. Each entry stores the original tuple (source, destination, protocol, ports as they arrived), the reply tuple (how the reply looks after NAT), a state, a timeout, a mark, a zone and counters. It is required for `ct state` filtering, NAT, kube-proxy in iptables mode, Docker published ports and many helpers.

#### States

| State | Meaning |
|---|---|
| `NEW` | First packet of a flow; no reply seen |
| `ESTABLISHED` | Traffic seen in both directions |
| `RELATED` | New flow related to an existing one (FTP data connection, ICMP error for an existing flow) |
| `INVALID` | Matches no known flow or violates the state machine (out-of-window TCP, unsolicited ACK); usually drop |
| `UNTRACKED` | Explicitly exempted (raw/NOTRACK) |
| `DNAT` / `SNAT` (as `ct status`) | The flow has been translated |

Without conntrack, a firewall accepting inbound replies must open ephemeral port ranges for every outbound connection. With it, "allow established" is enough, and NAT maps replies back. TCP states follow the real state machine (SYN_SENT ... TIME_WAIT). UDP uses a pseudo-state, UNREPLIED, which becomes ASSURED after bidirectional traffic. ICMP is tracked too.

#### Inspecting and managing

```bash
sudo conntrack -L | head                  # entries: protocol, timeout, state, original tuple, reply tuple, [ASSURED]
sudo conntrack -L -p tcp --dport 443 ; sudo conntrack -L -s 10.0.0.5
sudo conntrack -C                          # count ; also /proc/sys/net/netfilter/nf_conntrack_count
sudo conntrack -S                          # per-CPU stats: found, invalid, insert, insert_failed, drop, early_drop, error, search_restart
sudo conntrack -E                          # event stream (NEW, UPDATE, DESTROY) ; -E -e NEW for new flows
sudo conntrack -D -s 10.0.0.5              # delete matching entries (e.g. after changing a NAT rule)
sysctl net.netfilter.nf_conntrack_max net.netfilter.nf_conntrack_buckets net.netfilter.nf_conntrack_count
sysctl net.netfilter.nf_conntrack_tcp_timeout_established net.netfilter.nf_conntrack_udp_timeout
```

Read an entry left to right: `tcp 6 431999 ESTABLISHED src=10.0.0.5 dst=198.51.100.7 sport=51000 dport=443 src=198.51.100.7 dst=203.0.113.9 sport=443 dport=40001 [ASSURED] mark=0 use=1`. The first tuple is the original direction, the second the reply direction as it appears after NAT (NAT address 203.0.113.9, translated port 40001).

#### Sizing, timeouts and exhaustion

Entries live in a hash table (`nf_conntrack_buckets`, module parameter `hashsize`) capped by `nf_conntrack_max`. Each entry costs roughly 300 to 400 bytes plus hash overhead. When the table is full, new connections are dropped silently: `dmesg` shows `nf_conntrack: table full, dropping packet` and `conntrack -S` counts `insert_failed` and `drop`. CPU and bandwidth look fine, so this classic cause of intermittent timeouts on busy NAT gateways and Kubernetes nodes is easy to miss. The default established timeout is 5 days (432,000 s); lowering it to 3600 s lets idle entries expire 120 times sooner.

Remedies, in order:

1. Find who creates the flows (`conntrack -L | awk ... | sort | uniq -c`, `conntrack -E`) and fix chatty clients with connection pooling or keep-alives.
2. Shorten timeouts: established 600 to 86,400 s, `time_wait` 30 s, UDP and `generic` 30 to 120 s.
3. Raise `nf_conntrack_max`, memory permitting, with buckets at max/4 to max/8 (each lookup costs O(chain length)).
4. Bypass conntrack for traffic needing neither NAT nor stateful rules (`CT --notrack` or `notrack` in `raw`): east-west storage, high-rate DNS, load-balancer VIP traffic. Untracked traffic needs explicit stateless allow rules in both directions.
5. Move to an eBPF datapath that avoids netfilter.

```bash
# raise limits persistently
printf 'net.netfilter.nf_conntrack_max=2097152\nnet.netfilter.nf_conntrack_tcp_timeout_established=3600\nnet.netfilter.nf_conntrack_tcp_timeout_time_wait=30\n' | sudo tee /etc/sysctl.d/90-conntrack.conf
echo 262144 | sudo tee /sys/module/nf_conntrack/parameters/hashsize
# nftables: exempt a high-rate service from tracking
nft add table inet raw
nft 'add chain inet raw prerouting { type filter hook prerouting priority raw; }'
nft add rule inet raw prerouting udp dport 53 notrack
```

### 4. Container and Kubernetes hosts

Container hosts are where most surprises happen, because the runtime writes firewall rules you did not.

#### kube-proxy in iptables mode

kube-proxy programs `KUBE-SERVICES`, `KUBE-NODEPORTS`, `KUBE-SVC-*`, `KUBE-SEP-*`, `KUBE-MARK-MASQ`, `KUBE-POSTROUTING` and `KUBE-FORWARD`. Each `KUBE-SVC-*` chain belongs to one Service and uses probabilistic jumps to balance load. Each `KUBE-SEP-*` chain performs the DNAT for one endpoint. Every packet to a ClusterIP walks these chains, so thousands of Services mean thousands of rules, slow full-resync updates and rising CPU. IPVS mode uses kernel hash tables with real schedulers, and the Cilium eBPF replacement programs maps instead. To debug one Service: `iptables-save | grep KUBE-SVC-xxx`, `ipvsadm -Ln`, `conntrack -L | grep <clusterIP>`, `kubectl get endpointslices`.

### 6. Debugging netfilter

When a packet goes missing, find the rule that touched it: counters first (which rules matched), then trace one packet through the hooks.

```bash
# 1) Where did it go? counters on every rule
sudo nft list ruleset | less ; sudo iptables -L -n -v ; sudo iptables -t nat -L -n -v
# 2) Trace a specific packet through all hooks (nftables)
sudo nft add table inet trace_t
sudo nft 'add chain inet trace_t pre { type filter hook prerouting priority -300; }'
sudo nft add rule inet trace_t pre ip saddr 10.0.0.5 tcp dport 443 meta nftrace set 1
sudo nft monitor trace                          # shows each rule evaluated with verdicts and the final decision
# iptables TRACE (needs a netfilter log backend on newer kernels: modprobe nf_log_ipv4; sysctl net.netfilter.nf_log.2=nf_log_ipv4)
sudo iptables -t raw -A PREROUTING -s 10.0.0.5 -p tcp --dport 443 -j TRACE ; sudo dmesg -w
# 3) Log drops at the end of a chain with a prefix and rate limit; correlate in journalctl -k
# 4) Look at conntrack: is the flow tracked? what is the state? NAT mapping?
sudo conntrack -L -s 10.0.0.5 ; sudo conntrack -E -s 10.0.0.5
# 5) Capture on both sides of the box to prove what arrives and what leaves (packet capture)
sudo tcpdump -ni any host 10.0.0.5 and port 443
# 6) Kernel drop locations
sudo dropwatch -l kas ; sudo bpftrace -e 'kprobe:nf_hook_slow { @[comm] = count(); }'
```

Three cases this found: (1) a packet appeared on `eth0` but never reached the application. TRACE showed it passing prerouting and input, then hitting rule #45 in filter, a stale DROP inserted by an automation job. (2) Replies from a backend never reached the client, because the backend's default gateway was not the NAT box, so the return path showed INVALID or untracked. (3) New connections stalled while `conntrack -C` equalled `nf_conntrack_max`. Check that count first whenever new connections stall.

### 7. Common mistakes

- Locking yourself out over SSH by setting policy drop before adding the allow rule, with no rollback timer.
- Flushing rules on a Docker or Kubernetes host, or mixing the iptables-legacy and nft backends.
- Allowing ESTABLISHED but forgetting the INVALID drop and the ICMP/ICMPv6 needed for PMTUD and ND.
- Assuming a changed NAT rule affects existing connections.
- Ignoring conntrack capacity until the table is full, or keeping the default 5-day established timeout.
- Putting NAT rules in the wrong hook or priority, or filtering on post-NAT addresses by accident.
- Writing long linear rule lists, or logging every drop at line rate.
- Believing the host firewall protects RDMA traffic, which it does not.

### How it fails

In simple words, these are the firewall, NAT and conntrack failures seen most often. Each item gives the symptom, the cause and the first check.

1. **A new allow rule has no effect.** The rule was appended below an earlier drop that already matches the traffic. Check the rule order with `iptables -L -n --line-numbers` or `nft list chain inet filter input -a`, then insert the rule above the drop.
2. **You are locked out of a remote server after a firewall change.** The default policy became `drop` before the allow rules existed. Use the console or out-of-band access, and from then on use a rollback timer and keep a second session open.
3. **New connections stall, but existing ones work.** The conntrack table is full, so new flows are dropped silently. Check `conntrack -C` against `nf_conntrack_max`, and look for `table full` in `dmesg`.
4. **A changed NAT rule seems to do nothing.** Existing flows keep their old translation from the conntrack entry. Delete the matching entries with `conntrack -D`, or wait for them to expire.
5. **Pods time out to an external database through a NAT gateway.** SNAT ports are used up for one destination. Check `insert_failed` and the number of connections per source address, then add SNAT addresses or pool connections.
6. **A published Docker port is reachable even though ufw blocks it.** Docker's DNAT runs before the host INPUT rules. Put the restriction in `DOCKER-USER`, or bind the port to a specific address.
7. **A firewall reload breaks every Service on a Kubernetes node.** The reload deleted kube-proxy's chains. Restore kube-proxy's rules by restarting kube-proxy, and keep host rules in their own table from now on.

### Checkpoint questions (20)

<details>
<summary>8. Define the five `nf_conntrack` states (`NEW`, `ESTABLISHED`, `RELATED`, `INVALID`, `UNTRACKED`).</summary>

- **`NEW`**: first packet of a flow (TCP `SYN`, first UDP datagram); no reply seen yet.
- **`ESTABLISHED`**: valid packets seen in both directions.
- **`RELATED`**: a new flow tied to an existing `ESTABLISHED` one: mainly ICMP/ICMPv6 errors (`Fragmentation Needed`, `Packet Too Big`, `Time Exceeded`) quoting an active flow, and helper-tracked FTP and SIP data channels.
- **`INVALID`**: breaks the protocol state machine or matches no flow (unsolicited `ACK`/`RST`, out-of-window segment, often asymmetric routing). Always `drop` it.
- **`UNTRACKED`**: exempted in the `raw` hook with `notrack`.
</details>

<details>
<summary>9. What happens when the Linux `nf_conntrack` table fills up, how do you diagnose it, and what are the five ordered remedies?</summary>

When `nf_conntrack_count` reaches `nf_conntrack_max`, the kernel silently drops all new connections. It prints `nf_conntrack: table full, dropping packet` in `dmesg`/`journalctl -k` and increments `insert_failed` and `drop` in `sudo conntrack -S`.

Fix in order:

1. Find the top flow creators (`conntrack -L`, `conntrack -E`) and fix unpooled chatty clients.
2. Shorten timeouts: `nf_conntrack_tcp_timeout_established` defaults to 5 days (432,000 s), so lower it to 3600 s, and lower `tcp_timeout_time_wait` (30 s).
3. Raise `nf_conntrack_max` (e.g. `2097152`; about 350 bytes per entry, roughly `700 MiB`), with `hashsize` at `max / 4` or `max / 8` (`262144`).
4. Bypass conntrack with `notrack` for high-rate stateless traffic such as DNS or storage.
5. Move to an eBPF datapath such as Cilium.
</details>

<details>
<summary>15. Why must you NEVER run `nft flush ruleset` or `iptables -F` on a running Kubernetes or Docker node?</summary>

It wipes every `KUBE-SERVICES`, `KUBE-FORWARD`, `DOCKER` and CNI (`cali-*`, `cilium_*`) chain, breaking all `ClusterIP` Services, Pod egress NAT and `NetworkPolicy` enforcement until kube-proxy, the CNI daemonset and `dockerd`/`containerd` are restarted.

Put custom host rules in a dedicated table (`table inet host_firewall { ... }`) and flush only that: `nft flush table inet host_firewall`.
</details>

## 2.24 Linux networking III: policy routing, VRF, bonding, MTU, NIC and stack tuning

### Basics before you start

In simple words, this part covers how the kernel chooses where a packet goes, how several links are combined, how big a packet may be, and how the kernel's knobs change all of that. Some words come up again and again.

- **Routing table.** A list of destination networks and the route to each one. A host can have several tables, and a rule picks which one to use.
- **Policy routing.** Choosing a routing table by something other than the destination, such as the source address. It lets one server use different gateways for different traffic.
- **Bond.** Several physical links combined into one logical interface. A bond can spread traffic across links, or keep a backup link ready for failover.
- **MTU (maximum transmission unit).** The largest packet a link carries. Ethernet is 1500 bytes by default, and jumbo frames are 9000 bytes.
- **Offload.** Work the NIC does for the CPU, such as splitting large sends into packets or computing checksums.
- **Queue.** A waiting line for packets. The NIC has receive and transmit rings, and the kernel has a qdisc (queueing discipline) in front of each transmit path.
- **sysctl.** The interface for reading and changing kernel settings under `/proc/sys`. The network settings have names that start with `net.`.

A tiny example. A server has `eth0` on the office network with default gateway 10.0.0.1, and `eth1` on the storage network with gateway 192.168.1.1. A storage client sends a request to 192.168.1.5 on `eth1`. Without policy routing, the reply leaves through the default route on `eth0`, which is the wrong interface. A rule that says "traffic from 192.168.1.5 uses the storage table" sends the reply back out `eth1`. That is the whole idea of this part in small form.

### 1. Policy routing

![Policy routing: how Linux picks a route](/img/tr/net-06/09-policy-routing.jpg)

*Figure 2.24.2. ip rule priority, routing tables, longest-prefix match and the multi-homed asymmetric routing fix.*

Normal routing looks only at the destination. A server with two NICs often needs more: a reply should leave by the NIC the request arrived on. **Policy-based routing (PBR)** adds selectors. The kernel first checks a prioritised list of **rules** (`ip rule`), each choosing a routing table by source address, destination, input interface, TOS/DSCP, fwmark, UID/GID range, IP protocol and ports. Then it does the longest-prefix lookup in that table.

```bash
ip rule show
# 0:      from all lookup local
# 32766:  from all lookup main
# 32767:  from all lookup default
cat /etc/iproute2/rt_tables              # name ↔ number map for tables (255 local, 254 main, 253 default) ; add your own
```

Rules are checked in order until one yields a route. Match fields: `from`, `to`, `iif`, `oif`, `tos`, `fwmark`, `uidrange`, `ipproto`, `sport`, `dport`. Actions: `lookup <table>`, `blackhole`, `unreachable`, `prohibit`, `goto`. A lower `priority N` is evaluated first.

#### Fixing multi-homed asymmetric routing

A server has `eth0` at 10.0.0.5/24 (default gateway 10.0.0.1) and `eth1` at 192.168.1.5/24 for storage (gateway 192.168.1.1). A remote storage client connects to 192.168.1.5. The request arrives on `eth1`, but the reply is routed by destination, so the main table's default route sends it out `eth0` with source 192.168.1.5. The upstream router sees a packet from 192.168.1.5 on the wrong VLAN and drops it (unicast reverse path forwarding), or the client rejects a reply from an unexpected path. Symptom: the connection starts, the first packet is seen, and everything after times out.

The fix gives each NIC its own routing table and selects it by **source address**:

```bash
echo "200 storage" | sudo tee -a /etc/iproute2/rt_tables
sudo ip route add 192.168.1.0/24 dev eth1 src 192.168.1.5 table storage          # connected route in the table
sudo ip route add default via 192.168.1.1 dev eth1 table storage                  # that table's own default
sudo ip rule add from 192.168.1.5/32 lookup storage priority 1000
ip route get 10.50.0.9 from 192.168.1.5 iif lo          # verify: shows via 192.168.1.1 dev eth1
```

Also set `rp_filter` to 2 (loose) or 0, and `arp_ignore=1` with `arp_announce=2` so each NIC answers ARP only for its own addresses. On a GPU node with eight NICs, script table and rule creation from inventory (table = 100 + rail index).

### 3. MTU design

![MTU: why big packets stall](/img/tr/net-06/08-mtu.jpg)

*Figure 2.24.1. Path MTU, tunnel overhead, the MTU black hole, how to test it and where to fix it.*

Every device on a layer-2 segment must agree on the MTU: hosts, switch ports, VLAN interfaces, bonds, bridges, virtual switches and overlays. One device with a smaller value is enough to cause "small works, large hangs", because the large packet is dropped or split.

| Network | Typical MTU | Notes |
|---|---|---|
| Management / Internet-facing | 1500 | Default; compatible with everything |
| Storage (NFS, Lustre, object, NVMe/TCP) | 9000 | Fewer packets per byte; needs every hop to support jumbo |
| RoCE compute fabric | 9000 on Ethernet, RDMA MTU 4096 | Eth headers + 4096 payload fits; per NIC (`ibv_devinfo` active_mtu) |
| Overlays (VXLAN/Geneve) | underlay − 50 (8950/9000 or 1450/1500) | The overlay material |
| Kubernetes pod network | node MTU − overlay overhead | CNI config |
| Cloud VPC | cloud-specific (1460 GCP default, 9001 AWS inside VPC) | Check per path |

```bash
sudo ip link set eth1 mtu 9000                                  # runtime
ip -d link show eth1 | grep mtu ; cat /sys/class/net/eth1/mtu
ping -M do -s 8972 -c 3 <peer>                                  # 9000 − 28 bytes of IP/ICMP header
tracepath -n <peer>                                             # discovers the path MTU hop by hop
# persistence: netplan 'mtu: 9000', nmcli 802-3-ethernet.mtu 9000, networkd [Link] MTUBytes=9000
sudo iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu     # MSS clamping on gateways
sysctl net.ipv4.tcp_mtu_probing                                 # 1: probe after black-hole detection ; 2: always probe
```

TCP MSS comes from the interface MTU (1460 or 8960 here). UDP applications may fragment, which you should avoid. PMTUD depends on ICMP (the MTU and ICMP material). Offloads (TSO, GSO, GRO) let the stack handle 64 KB super-packets, so a captured packet can be larger than the MTU. For storage and RoCE 9000 is usual: set it and verify every hop with `tracepath` before relying on it.

### 8. A safe tuning method

Without a method, tuning becomes a pile of settings nobody can explain, and the next kernel upgrade quietly undoes half of them.

1. Define the goal and metric first (8×400G all-reduce bandwidth ≥ 90% of line rate, p99 RPC latency, zero drops at p99 load).
2. Take a baseline with representative tests (`iperf3 -P 16`, `nccl-tests`, `ib_write_bw`, an application benchmark) and record the configuration: `ethtool -k/-g/-c/-l`, a sysctl dump, IRQ map, CPU and NUMA layout, versions.
3. Find the bottleneck with the USE method and counters (the counters section of this part): link speed, PCIe, NIC drops, softirq CPU, socket buffers, application CPU.
4. Change one thing, re-measure with the same test, keep or revert, record the delta.
5. Prefer structural fixes over sysctl lore: NUMA alignment, more queues, correct MTU, removing conntrack, bypassing the stack.
6. Roll out through configuration management with canaries and persistent files (`/etc/sysctl.d`, udev rules, systemd units for ethtool and IRQ settings), plus an audit script comparing actual to intended values (the configuration audit topics).
7. Re-validate after a kernel, driver, firmware or workload change.

To persist ethtool and IRQ settings, use a systemd unit, udev rule, NetworkManager dispatcher, or networkd `[Link]` section, for example `/etc/systemd/network/10-eth0.link` with `[Link] RxBufferSize=4096 TxBufferSize=4096 GenericReceiveOffload=yes`, or a oneshot unit after `network-online.target`.

### 10. Common mistakes

- Pasting a 100-line sysctl file for "AI/HPC tuning" without measuring it. Setting `SO_RCVBUF` explicitly also kills autotuning.
- Setting the MTU on hosts but not on every switch port, bond, VLAN or overlay.
- Pinning IRQs to the wrong NUMA node, or leaving `irqbalance` to undo the pinning.
- Enabling LRO on a router, bridge or hypervisor, or disabling GRO/TSO globally to "fix" captures.
- Changing congestion control to fix a 25G flow when the real issue is single-core softirq.
- Forgetting persistence, so ethtool, tc and IRQ settings vanish at reboot or driver reload.
- Strict `rp_filter` on multi-homed hosts, or skipping source-based routing.
- Turning on `ip_forward` on hosts that should not route, or leaving it off on a router.
- Benchmarking with one flow or on loopback, then extrapolating.
- Ignoring the PCIe and NUMA topology of the NIC and GPU.

### How it fails

In simple words, these are the routing, bonding, MTU and tuning failures seen most often. Each item gives the symptom, the cause and the first check.

1. **Replies leave on the wrong NIC.** The reply is routed by destination, so the main default route wins. Check `ip route get <client> from <local-ip> iif <nic>`, add a table and a source rule for that NIC.
2. **A bond is up, but one link carries all the traffic.** One flow always hashes to one member, or the hash policy is `layer2`. Check `/proc/net/bonding/bond0` for the hash policy and the aggregator IDs, then test with several flows.
3. **Small transfers work, large ones hang after an MTU change.** One hop on the path still runs 1500. Run `ping -M do -s 8972` to each hop, and fix the device that disagrees.
4. **One flow is capped near 25 Gb/s on a fast NIC.** One core handles the whole flow, or the window is too small for the RTT. Check `mpstat -P ALL 1` for a single hot core, then try `iperf3 -P 8`.
5. **Drops rise with low utilisation.** The ring is too small or softirq runs out of budget. Check `ethtool -S` for `rx_missed` and `/proc/net/softnet_stat` column 2 and 3, then tune the ring or budget.
6. **A tuning change disappears after a reboot.** The change was typed by hand and never saved. Move it into `/etc/sysctl.d/`, a networkd `.link` file or a systemd unit, and run `sudo sysctl --system` to check the file.
7. **A host that should route drops transit traffic.** `net.ipv4.ip_forward` is 0, so packets for other hosts vanish without an error at the sender. Check `sysctl net.ipv4.ip_forward`, then the per-interface forwarding flags.

### Checkpoint questions (20)

<details>
<summary>2. Walk through the exact commands to fix reply-on-wrong-NIC asymmetric routing for a secondary storage interface `eth1` (`192.168.1.5/24`, gateway `192.168.1.1`).</summary>

Name a table: `echo "200 storage" | sudo tee -a /etc/iproute2/rt_tables`. Add the connected route and default gateway to it:

`sudo ip route add 192.168.1.0/24 dev eth1 src 192.168.1.5 table storage`

`sudo ip route add default via 192.168.1.1 dev eth1 table storage`

Add the source-based rule: `sudo ip rule add from 192.168.1.5/32 lookup storage priority 1000`. Then set `rp_filter = 2` (loose), `arp_ignore = 1`, `arp_announce = 2`, and verify with `ip route get 10.50.0.9 from 192.168.1.5 iif lo`.
</details>

## 2.25 Linux networking IV: namespaces, veth, bridges and container networking

### Basics before you start

In simple words, this part explains how one Linux machine can host many separate network stacks, such as containers and Kubernetes pods, and still let them talk. Some words come up again and again.

- **Network namespace.** A separate copy of the network stack: its own interfaces, addresses, routes, firewall rules and port numbers. Processes inside one namespace cannot see the host's interfaces unless you connect them.
- **veth pair.** Two virtual interfaces joined like the two ends of a patch cable. A frame sent into one end comes out of the other, even if the two ends are in different namespaces.
- **Bridge.** A software switch. It learns which MAC address sits behind which port, and forwards frames only to the right port.
- **CNI (Container Network Interface).** A standard contract. The container runtime runs a small program, a CNI plugin, to give each new pod an interface and an address.
- **Pod.** The smallest unit Kubernetes runs. A pod has one IP address, and its containers share it. Each pod starts with a small `pause` container that holds the network namespace open.
- **Service and ClusterIP.** A stable virtual IP and port in front of a set of pods. Kubernetes rewrites traffic for that IP to one of the pod addresses, using kube-proxy or an eBPF datapath.

A tiny example. Two containers on one host both listen on port 8080. Each lives in its own namespace, so there is no clash. A veth pair links each namespace to a bridge on the host. The bridge forwards a request from one container to the other, as a switch would. When the request needs to leave the host, the host translates the source address, so the outside world sees only the host.

### 1. Network namespaces

Two containers on one host can both serve on port 8080 because each has its own port space. That isolation comes from the **network namespace**: a complete, independent copy of the network stack with its own interfaces, IP addresses, routing tables, ARP/ND neighbour tables, netfilter rules, conntrack table, `/proc/net`, sockets, port numbers and `net.*` sysctls. Processes inside see only that namespace. It solves the "one TCP/IP stack per OS" problem without a separate kernel.

```bash
sudo ip netns add red                             # creates /run/netns/red (a bind mount to the namespace)
ip netns list
sudo ip netns exec red ip link                    # run any command inside; initially only a down loopback
sudo ip -n red link set lo up                     # '-n' is shorthand for netns exec for ip commands
sudo ip netns exec red bash                       # a shell inside the namespace
sudo ip netns del red
lsns -t net                                       # all network namespaces and their processes
sudo nsenter -t <pid> -n ip addr                  # enter a process's (container's) namespace by PID, run host tools inside
ls -l /proc/<pid>/ns/net                          # identity of a process's netns (compare inode numbers)
```

Container runtimes create anonymous namespaces not under `/run/netns`. Find the container's PID (`docker inspect -f '{{.State.Pid}}'`, `crictl inspectp`, or `kubectl` plus node access) and run `nsenter -t PID -n`. A Kubernetes pod shares one namespace among its containers, created by the `pause` (sandbox) container, so containers in a pod talk over `localhost`.

### 2. Building container networking by hand

![Container networking by hand](/img/tr/net-06/05-container-net.jpg)

*Figure 2.25.1. Namespaces, veth pairs, a bridge and masquerade.*

Container networking is the primitives above, assembled by software. Build it once by hand and a CNI plugin or Docker's network driver reads as a script you have already run. This creates two "containers" on a host bridge, with NAT to the outside:

```bash
# 1. Two "containers" (namespaces) connected through a bridge on the host, with NAT to the outside
sudo ip link add br0 type bridge ; sudo ip addr add 10.10.0.1/24 dev br0 ; sudo ip link set br0 up
for n in c1 c2; do
  sudo ip netns add $n
  sudo ip link add veth-$n type veth peer name eth0-$n          # host end, container end
  sudo ip link set eth0-$n netns $n                              # move the container end into the namespace
  sudo ip link set veth-$n master br0 ; sudo ip link set veth-$n up
  sudo ip -n $n link set lo up ; sudo ip -n $n link set eth0-$n name eth0 ; sudo ip -n $n link set eth0 up
done
sudo ip -n c1 addr add 10.10.0.11/24 dev eth0 ; sudo ip -n c2 addr add 10.10.0.12/24 dev eth0
sudo ip -n c1 route add default via 10.10.0.1 ; sudo ip -n c2 route add default via 10.10.0.1
sudo ip netns exec c1 ping -c2 10.10.0.12                     # container to container via the bridge (L2 switching)
# 2. Outbound access: forwarding + masquerade for the container subnet
sudo sysctl -w net.ipv4.ip_forward=1
sudo iptables -t nat -A POSTROUTING -s 10.10.0.0/24 ! -o br0 -j MASQUERADE
sudo iptables -I FORWARD -i br0 -j ACCEPT ; sudo iptables -I FORWARD -o br0 -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
sudo ip netns exec c1 ping -c2 8.8.8.8
# 3. Inbound port publishing: host:8080 -> c1:80 (DNAT)
sudo iptables -t nat -A PREROUTING -p tcp --dport 8080 -j DNAT --to-destination 10.10.0.11:80
sudo iptables -t nat -A OUTPUT -p tcp -d 127.0.0.1 --dport 8080 -j DNAT --to-destination 10.10.0.11:80     # for local clients
# 4. DNS inside: per-namespace resolv.conf under /etc/netns/<ns>/resolv.conf
sudo mkdir -p /etc/netns/c1 && echo "nameserver 1.1.1.1" | sudo tee /etc/netns/c1/resolv.conf
```

Each step adds one capability (bridge connectivity, outbound access, inbound publishing, DNS) and depends on the earlier ones. This is almost literally Docker's default bridge network: `docker0`, a veth per container, an IPAM address from a private pool, a default route via the bridge, masquerade for outbound, DNAT for published ports, and a bind-mounted `/etc/resolv.conf`.

#### A to the internet

A's default route points at the bridge IP, the packet enters the host IP stack, passes FORWARD and POSTROUTING masquerade, and leaves with the host's address. Return traffic is un-NATed by conntrack and delivered back through the bridge. The outside world only talks to the host.

Alternatives to bridge plus NAT: a **routed veth** (no bridge, one /32 route per container pointing at the host end, with proxy ARP or a routing protocol: Calico's model); **macvlan** (container directly on the physical LAN with its own MAC; host-to-container on the same parent does not work unless the host has a macvlan sub-interface too); **ipvlan L3** (routes container IPs through the parent, no MAC explosion); **host networking** (skips the namespace); **SR-IOV and DPDK** (hardware or user-space bypass).

```bash
# macvlan: container directly on the LAN (bridge mode among macvlans on the same parent)
sudo ip link add mv0 link eth0 type macvlan mode bridge ; sudo ip link set mv0 netns c1
sudo ip -n c1 addr add 192.168.1.60/24 dev mv0 ; sudo ip -n c1 link set mv0 up
# ipvlan L3: shared MAC, routed
sudo ip link add ipv0 link eth0 type ipvlan mode l3 ; sudo ip link set ipv0 netns c2
```

Choose the model the workload needs: a NAT path, a LAN address, or a bypass.

### 4. CNI: the Container Network Interface

Kubernetes uses CNI (from CoreOS, now CNCF), not Docker's CNM. A CNI **plugin** is an executable: you give it a JSON network configuration and environment variables describing the container, and it configures networking. No daemon is needed. The contract: when a container starts the runtime runs the plugin once with ADD, and when it ends, once with DEL.

#### How it works

1. The container runtime (containerd or CRI-O) creates the pod sandbox: a network namespace, usually held open by the `pause` container.
2. The runtime reads the CNI configuration in `/etc/cni/net.d/*.conf|*.conflist` and runs the plugin binary from `/opt/cni/bin/` with environment variables `CNI_COMMAND` (`ADD`, `DEL`, `CHECK`, `VERSION`), `CNI_CONTAINERID`, `CNI_NETNS` (namespace path), `CNI_IFNAME` (such as `eth0`), `CNI_ARGS`, `CNI_PATH`. The network config arrives on stdin.
3. The plugin creates interfaces (veth, macvlan), moves one end into the namespace, calls an **IPAM plugin** (IP address management: `host-local`, `dhcp`, `static`, or a CNI-specific allocator), sets routes, and returns a JSON result with IPs, routes and DNS.
4. When the pod is deleted the runtime calls `DEL`. Plugins can be chained: a `.conflist` runs several in order, for example `bridge`, then `portmap`, `bandwidth`, `tuning`.

```json
{
  "cniVersion": "1.0.0",
  "name": "mynet",
  "plugins": [
    { "type": "bridge", "bridge": "cni0", "isGateway": true, "ipMasq": true, "mtu": 1450,
      "ipam": { "type": "host-local", "subnet": "10.244.1.0/24", "routes": [ { "dst": "0.0.0.0/0" } ] } },
    { "type": "portmap", "capabilities": { "portMappings": true } },
    { "type": "bandwidth", "capabilities": { "bandwidth": true } }
  ]
}
```

Reference plugins (containernetworking/plugins): **main** plugins create interfaces (`bridge`, `ptp`, `macvlan`, `ipvlan`, `host-device`, `vlan`, `loopback`, `dummy`), **IPAM** plugins (`host-local`, `dhcp`, `static`), and **meta** plugins add behaviour (`tuning` for sysctls, `portmap`, `bandwidth`, `firewall`, `sbr` source-based routing, `vrf`). Test a plugin by hand: create a namespace, run `CNI_COMMAND=ADD CNI_CONTAINERID=x CNI_NETNS=/run/netns/test CNI_IFNAME=eth0 CNI_PATH=/opt/cni/bin /opt/cni/bin/bridge < config.json` (or `cnitool`), then `DEL` to check cleanup.

### 5. Kubernetes pod networking walkthrough

The question in each case is what the packet looks like on every wire it crosses.

#### Same node

Same node, bridge-based CNI (bridge, Flannel host-gw). Pod A sends out its `eth0` (a veth) to the host-side `vethXXX` on bridge `cni0`, then to pod B's veth. The node's pod CIDR (e.g. 10.244.1.0/24) is local, and the bridge IP is the gateway. **Routed CNIs** differ: Calico gives each pod a /32 host route (`10.244.1.5 dev caliXXXX scope link`), and proxy ARP answers the pod's ARP for its default gateway 169.254.1.1. Same-node traffic goes pod, veth, host routing, veth, pod, with no bridge.

#### Different nodes

With an overlay (VXLAN, IPIP, Geneve), pod A (10.244.1.5) sends to the host, where the route says 10.244.2.0/24 goes via the tunnel device (`flannel.1`, `tunl0`, `vxlan.calico`). The packet is encapsulated (UDP or IP-in-IP) to node 2's IP, decapsulated there and delivered to pod B (10.244.2.7). Costs: MTU, CPU, and pod IPs the fabric cannot see. Debug with `ip route | grep 10.244`, `bridge fdb show dev flannel.1`, and `tcpdump -ni eth0 udp port 8472` (Flannel or Cilium VXLAN; use `4789` for the standard VXLAN port).

Routed setups skip encapsulation: node 1 holds `10.244.2.0/24 via <node2 IP>`, installed by static config, BIRD or the CNI daemon. This needs L2 adjacency for host-gw or a fabric learning pod prefixes over BGP. It gives the best performance and keeps pod IPs visible for firewalling and monitoring. In cloud-native setups pod IPs come from the VPC subnet and the fabric routes them natively.

#### Pod to Service and to the outside

A `ClusterIP` is DNATed to a backend pod by kube-proxy (iptables or IPVS) or eBPF (the eBPF and netfilter material). Traffic to the outside is masqueraded (SNAT to the node IP) unless pod IPs are routable and `ipMasq` is off. External traffic reaches pods through NodePort, LoadBalancer or Ingress.

#### Tracing a packet from a pod to a Service

![Pod to Service](/img/tr/net-06/06-pod-to-service.jpg)

*Figure 2.25.2. Six hops from a pod to a Service, with a check command at each.*

Trace one request from a client pod, through the node, to the backend pod. Each step names the command that shows that hop.

1. **Name lookup.** The client resolves the Service name to its ClusterIP through CoreDNS. Check with `kubectl exec <client> -- getent hosts <svc>`.
2. **Leave the pod.** The packet goes out the pod's `eth0`, which is the host end's veth peer. Check the pod's route with `kubectl exec <client> -- ip route`.
3. **Service rewrite.** On the node, the packet hits the Service rules in the nat table, or the IPVS entry, and its destination changes from the ClusterIP to one backend pod IP and port. Check with `sudo iptables-save -t nat | grep <clusterIP>` or `sudo ipvsadm -Ln | grep -A3 <clusterIP>`.
4. **Route to the backend.** The kernel looks up the backend pod IP. If it is on this node, the bridge or the veth carries it. If it is on another node, the route points at the tunnel or the next-hop node. Check with `ip route get <backendPodIP>` on the node.
5. **Conntrack remembers it.** The connection gets an entry with the original tuple (client to ClusterIP) and the reply tuple (backend to client). Check with `sudo conntrack -L -d <clusterIP>`.
6. **The backend answers.** The backend replies from its own pod IP. Conntrack rewrites the reply's source back to the ClusterIP, so the client sees the answer come from the address it asked.

If the client gets no answer, the trace shows where it stopped. A missing name lookup is a DNS problem. A missing Service rule is a kube-proxy or endpoint problem. A correct rewrite followed by no reply means the route, the overlay or the backend itself.

### 6. Debugging container networking

Stop guessing and walk the path one hop at a time, from the node where the pods run, inside the pod's namespace.

```bash
# Find the pod's netns on the node
crictl pods --name trainer-0 ; crictl inspectp <pod-id> | jq .info.pid         # or: crictl inspect <ctr> | jq .info.pid
sudo nsenter -t <pid> -n ip -br addr ; sudo nsenter -t <pid> -n ip route ; sudo nsenter -t <pid> -n ss -tulpn
sudo nsenter -t <pid> -n tcpdump -ni eth0 -c 20 port 8080                      # capture inside the pod's namespace
# Map pod veth to host veth: ifindex pairing
sudo nsenter -t <pid> -n ethtool -S eth0 | grep peer_ifindex ; ip -o link | grep "^<ifindex>:"
# Ephemeral debug container
kubectl debug -it trainer-0 --image=nicolaka/netshoot --target=pytorch
kubectl exec trainer-0 -- cat /etc/resolv.conf ; kubectl exec trainer-0 -- ip route
# Node-side
ip route | grep -E 'cali|cni|flannel|vxlan|tunl' ; bridge fdb show ; iptables-save | grep -E 'KUBE-|cali-'
cat /etc/cni/net.d/* ; ls /opt/cni/bin ; journalctl -u containerd | grep -i cni ; kubectl -n kube-system logs <cni-pod>
```

`nsenter` runs the host's tools inside the pod's namespace, so you can use `ip`, `ss` and `tcpdump` on a pod that ships without them. Eight checks, in order:

1. Both pods have IPs and routes (`ip route` in each namespace).
2. A reaches its gateway and the host: ARP resolves, the veth and host-side interface are up.
3. Host `net.ipv4.ip_forward`, `rp_filter` and `bridge-nf-call-iptables` on the node.
4. Cross-node: a route or tunnel to B's node exists and nodes reach each other (underlay ping, MTU, UDP 8472 or 4789, BGP TCP 179 allowed by security groups).
5. NetworkPolicy and iptables rules (counters, `conntrack -L`).
6. The destination listens on the right address (`ss -tulpn` in pod B). A service bound to localhost rejects other pods.
7. If names are involved, DNS.
8. Capture on A's veth, node 1's uplink, node 2's uplink and B's veth to see where the packet stops.

### 7. Common mistakes

- Forgetting to bring `lo` up in a namespace, forgetting `ip_forward` or masquerade, and letting container subnets overlap with host or VPN ranges.
- Assuming bridged traffic is visible to iptables without `br_netfilter` settings.
- Using `eth0` inside GPU pods for NCCL, then wondering why traffic goes through the overlay.
- Leaving the overlay MTU unreduced, or enabling jumbo frames on only some nodes.
- Debugging with host-only tools instead of `nsenter` into the right namespace.
- Expecting macvlan containers to reach the host, or macvlan/ipvlan to work on cloud networks that filter MACs or IPs.
- Treating `NetworkPolicy` as covering SR-IOV or RDMA secondary interfaces.
- Changing CNI configuration without draining nodes, or leaving stale `/etc/cni/net.d` files from an old CNI (the lexically first file wins).
- Trusting a Service that "works" in the iptables view while kube-proxy runs in IPVS mode, or the reverse.

### How it fails

In simple words, these are the container and pod networking failures seen most often. Each item gives the symptom, the cause and the first check.

1. **Two pods on the same node cannot reach each other.** The bridge is down, a veth is not attached to it, or the pod has no route. Check `ip -br link` on the node, `bridge link show`, and `nsenter -t <pid> -n ip route` in each pod.
2. **A pod can reach IPs but not a Service name.** DNS is failing, or the Service has no endpoints. Check `getent hosts <svc>` inside the pod, `kubectl get endpointslices`, and the Service rules for that ClusterIP.
3. **Cross-node pod traffic works for small requests only.** The pod MTU is larger than the overlay can carry. Compare the pod interface MTU with the underlay MTU minus the overlay overhead, then run `ping -M do` between nodes.
4. **A macvlan container cannot reach the host.** The host and its macvlan containers sit on the same parent, but the host has no macvlan sub-interface of its own. Create one on the host side and route the container subnet through it.
5. **NCCL traffic runs over the slow overlay instead of the rail.** The primary `eth0` was chosen. Set `NCCL_SOCKET_IFNAME` and `NCCL_IB_HCA` explicitly in the pod spec.
6. **A node comes back from reboot with the wrong pod network.** Two CNI files exist in `/etc/cni/net.d/`, and the lexically first one wins. Remove the stale file and drain the node before you change CNI configuration.
7. **A pod has no network after a node change.** The CNI daemon is down or its config is missing. Check `ls /etc/cni/net.d/`, `ls /opt/cni/bin`, and the CNI pod logs.

### Checkpoint questions (20)

<details>
<summary>20. Walk through the 8-step checklist when Pod A on Node 1 cannot reach Pod B on Node 2.</summary>

1. Inspect both Pods' IPs and routes (`nsenter -t <pid> -n ip addr`, `ip route`).
2. Verify Pod A's veth and host-side peer (via `peer_ifindex`) are `UP` and ARP resolves.
3. On Node 1 verify `net.ipv4.ip_forward = 1`, `rp_filter`, `bridge-nf-call-iptables`.
4. Check Node 1's route to Pod B's `/24` (`ip route get <podB_ip>`): the tunnel (`flannel.1`, `cilium_vxlan`) or a BGP peer via `<node2_ip>`?
5. Test underlay reachability and MTU (`ping -M do -s 1472 <node2_ip>`) and that firewalls or security groups allow VXLAN (UDP 8472 or 4789) or BGP (TCP 179).
6. Check for `NetworkPolicy` drops (`cilium monitor --type drop`, `iptables -L -v -n`).
7. Verify the process in Pod B listens on `0.0.0.0`, not `127.0.0.1` (`nsenter -t <pidB> -n ss -tulpn`).
8. Capture with `tcpdump` at four points: Pod A `eth0`, Node 1 uplink, Node 2 uplink, Pod B `eth0`.
</details>

## 2.26 Packet capture from scratch: tcpdump, tshark, Wireshark and BPF-based tracing

### Basics before you start

In simple words, this part shows how to see the packets themselves, not just the counters. Some words come up again and again.

- **Capture.** A copy of packets taken at one point on the path. The copy is for reading; the original packet still goes on to its destination.
- **pcap file.** The standard file format that stores a capture. Tools such as tcpdump, tshark and Wireshark read and write it.
- **BPF filter.** A small program the kernel runs on each packet to decide whether to keep it. Capture filters are written in the same syntax that tcpdump uses, and the kernel runs them, so unwanted packets are discarded early.
- **Snaplen.** The number of bytes to keep from each packet. Keeping only the headers, with `-s 96`, makes captures small and avoids storing private payload data.
- **tracepoint and kprobe.** Hooks inside the kernel. A tracepoint is a named, stable hook the kernel maintainers provide. A kprobe attaches to almost any kernel function, but the function can change between kernel versions.
- **eBPF.** A safe way to run small verified programs inside the kernel, used here to count events and trace kernel functions without rebuilding the kernel.

A tiny example. You want to know whether a client's SYN reaches a server. On the server, run `sudo tcpdump -nni eth0 -c 10 'tcp port 443 and host 10.0.0.2'` and send one request from the client. If you see the SYN, the packet arrived. If you see nothing, the loss happened earlier on the path. The silence itself is the answer.

### 1. How packet capture works

A capture is a camera watching one point on the packet path. The kernel copies packets it is already moving, so the packet carries on to its destination. If a packet vanished before the tap point, the capture shows nothing for it, and that silence tells you the loss happened earlier on the path.

The pieces: **libpcap** is the portable capture layer. On Linux it opens an `AF_PACKET` socket (specialised tools may use `AF_XDP` or DPDK), compiles your capture filter into BPF bytecode and attaches it to the socket, so the kernel discards non-matching packets cheaply. Matching packets are read from a memory-mapped ring buffer. For one ping, the NIC receives the echo request, the driver wraps it in an `sk_buff`, the tap copies it into the ring if the filter matches, then the normal stack produces the reply, which passes the tap on the way out, so one capture sees both directions.

### 2. tcpdump

```bash
sudo tcpdump -D                                   # list capture interfaces
sudo tcpdump -ni eth0                             # -n no DNS ; -nn no port names either ; -i interface
sudo tcpdump -ni eth0 -c 100 'tcp port 443'       # stop after 100 packets
sudo tcpdump -nni eth0 -s 96 -w /tmp/c.pcap 'host 10.0.0.5 and tcp'      # write truncated capture to a file (preferred over live reading)
sudo tcpdump -nr /tmp/c.pcap                      # read ; add -tttt (date+time), -ttt (delta), -q (brief), -vvv (verbose), -e (link layer), -X / -XX (hex+ASCII), -A (ASCII)
sudo tcpdump -nn -i eth0 -tttt -e vlan and host 10.0.0.5      # show Ethernet header + VLAN tags
sudo tcpdump -ni eth0 -B 4096 -w - 'port 80' | gzip > /tmp/c.pcap.gz     # kernel buffer 4096 KiB; stream out
sudo tcpdump -ni any -C 100 -W 10 -w /var/tmp/ring.pcap          # ring buffer: 10 files of 100 MB (-C MB, -W count)
sudo tcpdump -ni eth0 -G 300 -w '/var/tmp/%Y%m%d-%H%M%S.pcap'     # rotate every 300 s (time-based)
sudo tcpdump -ni eth0 -Z tcpdump -w /tmp/c.pcap                   # drop privileges after opening
sudo tcpdump -ni eth0 --time-stamp-precision nano -j adapter_unsynced -w /tmp/hw.pcap      # NIC hardware timestamps
sudo tcpdump -d 'tcp port 22'                     # show the compiled BPF bytecode of a filter (-dd/-ddd variants)
```

`-n`/`-nn` stop name lookups (which slow output), `-w` writes to a file (safer than live reading), `-C`/`-W` make a ring buffer, `-G` rotates on a timer. Read `sudo tcpdump -nni eth0 -s 96 -w /tmp/c.pcap 'host 10.0.0.5 and tcp'` piece by piece: `sudo` allows a raw socket, `-nni eth0` is no lookups on eth0, `-s 96` keeps 96 bytes per packet, `-w` writes to a file, and the single-quoted filter stops the shell reading spaces and `&`.

### 4. A capture-driven troubleshooting workflow

![Packet capture: from question to answer](/img/tr/net-06/07-packet-capture.jpg)

*Figure 2.26.1. Where to capture, tcpdump flags and filters, reading a handshake, and the capture workflow.*

A capture of everything answers nothing, while one aimed at a precise question often answers it in a minute. For an intermittent reset, put a ring buffer on both client and server that stops when a reset appears, so both files hold the moments before it, then open them together to see whether the reset started on the client, the server or a middlebox.

1. **State the question precisely** ("Does the SYN reach the server? Where is it dropped?").
2. **Choose capture points**: client, server, both sides of a firewall, NAT or load balancer, or a switch mirror.
3. **Write the narrowest filter** that answers it, excluding your management session. For intermittent events use a file with a ring buffer.
4. **Reproduce the problem**, noting exact times, addresses and application log lines.
5. **Open the files together** aligned by time. Follow one connection and compare what left A with what arrived at B. Any difference points to the device between them: NAT rewriting, MSS clamping, dropped options, injected resets, MTU mismatch. (If the client sees a SYN-ACK and the server shows the same SYN-ACK leaving with the same sequence numbers, the packet was lost between hosts, so look at the route and NAT.)
6. **Confirm with counters and BPF tools**: `nstat`, `ss -ti`, `tcpretrans`, `tcpdrop`, `conntrack`, firewall counters.
7. **Fix and capture again** to verify the symptom is gone.

Recurring patterns and likely causes:

- SYN at the server with no SYN-ACK back: server firewall or full listen queue.
- SYN-ACK seen at the server but not at the client: return path, asymmetric route or NAT.
- Repeated retransmissions with no ICMP: MTU black hole or a stateful device dropping packets.
- Duplicate ACKs and SACK: loss on the path.
- RST with a different TTL: a middlebox.
- Long idle then reset: a timeout.
- Gaps of exactly 200 ms or 1 s: RTO or delayed ACK. DNS answers after 5 s: resolver timeout.
- ClientHello followed by nothing: TLS interception or MTU (post-quantum key shares make ClientHellos large).
- Pause frames at multi-kHz rates on one priority: a PFC storm.
- ECN-marked packets arriving but no CNP returning: the NIC's DCQCN is probably misconfigured.

Treat these as first guesses and confirm each with a second source. A retransmit storm with no ICMP might be an MTU black hole, but a stateful firewall causes the same picture, so check firewall counters and path MTU before changing anything.

### 5. Common mistakes

- Running `tcpdump` live over SSH without excluding port 22: every printed line is carried over the watched connection, creating a feedback loop. Leaving name resolution on. Heavy bpftrace probes (per-packet printf) can hurt a busy host.
- Reading outbound bad checksums and giant frames as network faults when they are offload effects. An "out of order" flag from a multi-queue capture describes the capture, not the network. Trusting a drop-free result from an overloaded host without checking "dropped by kernel".
- `-i any` for timing analysis (hides VLAN and L2 details). Capturing one side only. Comparing captures from unsynchronised clocks. Expecting kernel captures to see RDMA traffic. Decrypting TLS in production or sharing raw captures containing secrets.
- Running a bpftrace one-liner copied from an old kernel, where the tracepoint fields have different names.

### How it fails

In simple words, these are the capture and tracing mistakes that give a wrong answer most often. Each item gives the symptom, the cause and the first check.

1. **The capture shows nothing at all for a request.** The request was lost before the tap point, or the capture is on the wrong interface. Check the capture point with `tcpdump -D` and `ip route get`, then capture one hop earlier or one hop later.
2. **The capture reports packets dropped by the kernel.** The capture buffer overflowed, so the picture is incomplete. Check the final line of the output, then capture with `-s 96`, `-n` and a narrower filter, or write to a file.
3. **A live capture over SSH floods the screen and the session freezes.** The capture is catching its own SSH traffic. Add `not port 22` to the filter and write to a file.
4. **Retransmits are visible but no ICMP error arrives.** Either a PMTU black hole or a stateful device is dropping packets quietly. Check the path with `ping -M do -s 1472`, then look at the firewall counters on the device in the path.
5. **The application shows RDMA traffic problems but tcpdump sees nothing.** RDMA bypasses the kernel stack, so `AF_PACKET` never sees it. Use the NIC's own capture tool or a switch mirror, and read the counters instead.
6. **A bpftrace script makes the host noticeably slower.** The script prints every event, or it runs with no time limit. Count into maps, wrap the run in `timeout`, and stop it when you have the answer.
7. **A bad checksum or a 64 KB packet is reported as corruption.** The capture was taken on the sending host before the NIC filled in the checksum or split the super-packet. Repeat the capture on the receiving side or with offloads off.

### Console troubleshooting practice

In simple words, each case below gives you a symptom, the checks in order, what the output means, and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, then get evidence, then fix the smallest thing you can, and finally check that the symptom is gone.

These four cases use the commands and ideas from the whole chapter. Read each output, and decide what the next command should be.

#### Case 1: SSH from the office is still blocked after an allow rule was added

Situation: an engineer on the office subnet 10.20.0.0/24 cannot SSH to a host. An allow rule for port 22 was added yesterday, and the rule is in the file. SSH from other subnets is blocked, which is expected.

What you check first:

1. `sudo iptables -L INPUT -n -v --line-numbers` to read the rules in order, with their counters.
2. Look for the allow rule and its counter. A counter of `0` means no packet has matched it.
3. `sudo iptables -L INPUT -n -v --line-numbers | grep -n 'dpt:22'` to see every rule that mentions port 22 and its position.
4. `sudo tcpdump -ni eth0 'tcp port 22 and src net 10.20.0.0/24' -c 5` on the host, while the engineer retries, to see whether the SYN arrives at all.

What the output tells you: the counter on the office allow rule is zero, and an earlier `DROP` rule for the same subnet, or a `REJECT` for port 22, sits above it and matches first. The tcpdump shows SYNs arriving, so the packets reach the host and are dropped by the rules above the allow. The rule order is the fault, not the route or the client.

The fix: delete the earlier matching drop with `sudo iptables -D INPUT <number>`, insert the allow above it with `sudo iptables -I INPUT <number> -s 10.20.0.0/24 -p tcp --dport 22 -j ACCEPT`, then retry the SSH connection and read the counter again. It should now rise. Save the ruleset in the persistent firewall file so a reboot keeps the order.

#### Case 2: new connections stall while existing ones keep working

Situation: a NAT gateway serving a batch of containers starts timing out new connections. Existing long-lived connections still work. CPU and bandwidth look normal. Retries sometimes succeed.

What you check first:

1. `cat /proc/sys/net/netfilter/nf_conntrack_count` and `cat /proc/sys/net/netfilter/nf_conntrack_max`, then again one minute later.
2. `sudo conntrack -S` and read the `insert_failed` and `drop` columns, then run it again to see the change.
3. `dmesg -T | grep -i conntrack | tail -5` for `table full, dropping packet`.
4. `sudo conntrack -L | awk '{print $5}' | sort | uniq -c | sort -rn | head` to see which source addresses create most flows.

What the output tells you: the count is at or very close to the maximum, `insert_failed` and `drop` rise during the stall, and `dmesg` shows the table-full message. The new flows are dropped silently at the gateway, while flows already in the table keep running. One or two source addresses create most entries, which points at a client that opens connections and never closes them.

The fix: first, fix the chatty client with connection pooling or keep-alives, and check that the count falls. For immediate relief, raise `nf_conntrack_max` and `hashsize` in the sysctl file, and shorten `nf_conntrack_tcp_timeout_established` from its 5-day default to a value that matches the application's idle time. Then confirm that `conntrack -C` stays below the limit under the same load and that `insert_failed` stops rising.

#### Case 3: a router host drops traffic that passes through it

Situation: hosts on subnet 10.30.1.0/24 cannot reach hosts on 10.30.2.0/24, which sits behind a Linux router. The router answers ping on both of its own addresses. Connections from the 10.30.1.0/24 side time out.

What you check first:

1. On the router, `sysctl net.ipv4.ip_forward` and `sysctl net.ipv4.conf.all.forwarding`.
2. `ip route get 10.30.2.20 from 10.30.1.15 iif eth0` to see that the router knows the way.
3. `sudo tcpdump -ni eth0 'host 10.30.1.15 and host 10.30.2.20' -c 5` on the router, while the client retries.
4. `sudo tcpdump -ni eth1 'host 10.30.2.20 and host 10.30.1.15' -c 5` on the router, while the client retries.
5. `sudo iptables -S FORWARD` or `sudo nft list chain inet filter forward` to check the forward policy.

What the output tells you: `ip_forward` is `0`. The tcpdump on `eth0` shows the SYN arriving from the client, and the tcpdump on `eth1` shows nothing leaving. The router's own addresses still answer ping because the router is the destination of those packets, not a forwarder. Transit traffic is dropped without an ICMP reply, so the sender only sees a timeout.

The fix: set `net.ipv4.ip_forward = 1` with `sudo sysctl -w`, then write the same line into a file in `/etc/sysctl.d/` so it survives a reboot. Check that the forward policy allows the two subnets. Run the client test again, and confirm with the `eth1` capture that the SYN now leaves the router.

#### Case 4: a pod cannot reach a Service, but the pod IP works

Situation: a client pod can reach a backend pod by its pod IP, but a request to the Service name `api` on port 8080 times out. Other clients in the same namespace have the same failure.

What you check first:

1. `kubectl exec <client> -- getent hosts api` to see whether the name resolves to a ClusterIP.
2. `kubectl get svc api -o wide` for the ClusterIP and its port.
3. `kubectl get endpointslices -l kubernetes.io/service-name=api` to see whether any backend pod IPs are listed.
4. `kubectl get pods -l app=api -o wide` to compare the pod labels with the Service selector, and to see whether the pods are Ready.
5. On the node that runs the client, `sudo iptables-save -t nat | grep <clusterIP>` (or `sudo ipvsadm -Ln | grep -A3 <clusterIP>` in IPVS mode).

What the output tells you: the name resolves and the ClusterIP is correct, but the endpoint list is empty. So the Service is not finding any backends, and kube-proxy has no real server to forward to. The pods themselves are running, which points at a label mismatch between the Service selector and the pod labels, or at pods that are not Ready. Because the endpoints are empty, the node rules for that ClusterIP are either missing or lead nowhere.

The fix: correct the Service selector or the pod labels so they match, or fix the readiness probe so the pods become Ready. Check that the endpoint list fills in, then confirm the node rules for the ClusterIP now point at the pod IPs, and repeat the request from the client pod. If the endpoints are correct but the rules are still missing, restart the kube-proxy pod on that node and check its logs.

### Checkpoint questions (20)

<details>
<summary>4. Why should you always pass `-nn` and `not port 22` when running `tcpdump` over an interactive SSH session, and why avoid `-i any` for latency analysis?</summary>

Without `-nn`, tcpdump does reverse DNS (`PTR`) lookups and service-name resolution, stalling output and generating DNS packets that it then captures. Without `not port 22`, every line printed over SSH becomes a new SSH packet that tcpdump captures and prints again, an endless feedback loop. `-i any` uses Linux "cooked" (`SLL`) headers that strip Ethernet and VLAN details and mix physical NICs, bridges and `veth`s, so the same packet can appear several times as it crosses internal hops.
</details>

<details>
<summary>12. How do you prove from a packet capture that a `RST` packet was injected by an intermediate firewall/NAT rather than sent by the remote server?</summary>

Compare the `RST`'s IP TTL (and IP Identification sequence and timestamp options) with the TTL of the normal `SYN-ACK` and data packets from that server. If the server's packets arrive with `TTL = 58` (six hops) but the `RST` arrives with `TTL = 63` or `254` (one hop away), or a capture on the server itself never shows it sending that `RST`, then a middlebox (firewall, NAT idle timeout, DPI appliance) forged it.
</details>

<details>
<summary>16. How do you capture traffic inside a Kubernetes Pod when the container image does not have `tcpdump` installed?</summary>

Either SSH to the worker node, find the Pod's host PID (`PID=$(crictl inspectp <pod-id> | jq .info.pid)`) and run `sudo nsenter -t $PID -n tcpdump -nni eth0 -s 96 -w /tmp/pod.pcap`, which runs the node's `tcpdump` inside the Pod's network namespace, or attach an ephemeral debug container sharing the namespace: `kubectl debug -it <pod> --image=nicolaka/netshoot --target=<container>`. The `kubectl sniff` plugin (ksniff) also works.
</details>
