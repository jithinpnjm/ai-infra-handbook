---
id: "ph-net-06"
title: "Linux networking in practice"
sidebar_label: "6. Linux networking"
sidebar_position: 6
description: "Inspecting interfaces and counters, netfilter and conntrack, policy routing, bonding, MTU and tuning, namespaces and container networking, tcpdump."
---

# Linux networking in practice

## 2.22 Linux networking I: inspecting state with ip, ss, counters and the observability toolkit

### 1. The kernel's view: network interfaces

![Linux network inspection: interfaces, ip and persistent config](/img/linux-prelims/67a-linux-ip-config.jpg)

*Figure: Interfaces, the ip command family, and persistent configuration managers.*

A network card can work perfectly while its traffic still goes the wrong way, so you need the kernel's model first. The kernel keeps hardware and protocol apart. A **network interface** (netdev) connects the **physical layer** (driver, NIC, link) to the **internet layer** (IP addresses and routes). Configuring an interface means binding IP addressing to a device, and that device can be real hardware or a virtual one. The IP layer does not care whether the other side is copper, a virtual cable inside a container host, or a tunnel.

Interface names tell you where a device came from. `lo` is loopback (index 1). `eth0` is the legacy name. Predictable names encode location: `eno1` is an onboard NIC, `ens3` a hotplug slot, `enp0s31f6` PCI bus 0, slot 31, function 6, `wlp3s0` a wireless device.

Many interfaces are virtual: `bridge`, `bond`, `vlan` (`eth0.100`), `veth`, `vxlan`, `tun/tap`, `wireguard`, `dummy`, `macvlan`, `ipvlan`, `gre`, `ib0` (IPoIB), `docker0`, `cni0`, `flannel.1`, `cali*`, `br-*`. To the IP layer they behave like physical ones, which is why overlays, containers and VPNs work. Each tool you use looks at one layer, and knowing the layer tells you which tool to reach for first.

### 2. The `ip` command family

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

```text
2: enp0s31f6: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP group default qlen 1000
    link/ether 40:8d:5c:fc:24:1f brd ff:ff:ff:ff:ff:ff
    inet 10.23.2.4/24 brd 10.23.2.255 scope global noprefixroute enp0s31f6
       valid_lft forever preferred_lft forever
    inet6 2001:db8:8500:e:52b6:59cc:74e9:8b6e/64 scope global dynamic noprefixroute
       valid_lft 86054sec preferred_lft 86054sec
    inet6 fe80::d05c:97f9:7be8:bca/64 scope link noprefixroute
```

`UP` means the interface is administratively enabled. `LOWER_UP` means carrier is detected, and `NO-CARRIER` means no link. `UP` without `LOWER_UP` is what you see when the port is enabled but nobody plugged in the cable, or the far-side switch is down. You will also see `BROADCAST`, `MULTICAST`, `PROMISC`, `SLAVE`/`MASTER` (bond and bridge relationships). `state` reads `UP`, `DOWN`, `UNKNOWN` or `LOWERLAYERDOWN`. The same line carries `mtu`, `qdisc` (the egress scheduler: `fq_codel`, `mq`, or `noqueue` for virtual devices) and `qlen`. Below it, `link/ether` is the MAC, and the `inet`/`inet6` lines hold addresses with prefix lengths. The `scope`, `dynamic`, `secondary` and `noprefixroute` markers and lifetimes tell you where an address came from (DHCP and SLAAC addresses expire).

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

### 3. Persistent configuration: managers and files

Networks change constantly: DHCP assigns addresses, clouds assign addresses and routes through metadata, and interfaces appear through hotplug, containers and SR-IOV VFs. A configuration manager brings up the physical layer, configures the IP layer (static or DHCP/SLAAC), and decides what to do when connectivity is lost.

| Tool | Where used | Config location | Notes |
|---|---|---|---|
| **NetworkManager** | Desktops, many servers (RHEL/Fedora/SUSE), some Ubuntu setups | `/etc/NetworkManager/`, connections in `/etc/NetworkManager/system-connections/` | Daemon with connection profiles; `nmcli`, `nmtui`, `nm-online`; dispatcher scripts in `/etc/NetworkManager/dispatcher.d/` |
| **systemd-networkd** | Servers, minimal systems, containers | `/etc/systemd/network/*.network\|.netdev\|.link` | Static or DHCP; bonds, VLANs, bridges, VXLAN; `networkctl`; pairs with `systemd-resolved` |
| **Netplan** | Ubuntu (and others) | `/etc/netplan/*.yaml` | YAML front-end; renders for NetworkManager or networkd; `netplan try/apply/generate`; cloud-init writes it |
| **ifupdown** | Debian (older) | `/etc/network/interfaces` | `ifup/ifdown` |
| **cloud-init** | Cloud images, bare-metal provisioning | `/etc/cloud/`, `network-config` | Generates Netplan/NM/networkd config from metadata |
| **dhclient / dhcpcd** | DHCP clients | `/var/lib/dhcp/*.leases` | Chapter 2.9 |
| **udev `.link` files** | Interface naming | `/etc/systemd/network/*.link`, kernel cmdline `net.ifnames=0` | Predictable names and MAC/name pinning |

The Netplan file below has a DHCP link, a static fabric NIC with MTU 9000, and a VLAN on top of the first link. Apply it with `sudo netplan try`: it waits for confirmation and rolls back by itself if you lose the connection, a safety net when you are connected over the very interface you are changing.

```yaml
# /etc/netplan/50-gpu.yaml  (apply with: sudo netplan try)
network:
  version: 2
  renderer: networkd
  ethernets:
    eno1: { dhcp4: true, dhcp4-overrides: { use-routes: true } }
    ens1f0:
      addresses: [10.100.0.45/24]
      mtu: 9000
      dhcp4: false
      optional: true            # don't wait for this link at boot
  vlans:
    vlan200: { id: 200, link: eno1, addresses: [10.200.0.45/24] }
```

The same job with NetworkManager (`nmcli`) or systemd-networkd (`networkctl`). `nm-online` returns an exit code, so a script can wait for the network.

```bash
nmcli device status ; nmcli connection show ; nmcli -p connection show "Wired connection 1"
sudo nmcli connection add type ethernet ifname ens1f0 con-name fabric0 ipv4.method manual ipv4.addresses 10.100.0.45/24 802-3-ethernet.mtu 9000 ipv4.never-default yes
sudo nmcli connection up fabric0 ; sudo nmcli device reapply ens1f0
nm-online -q && echo network-up          # exit code usable in scripts
networkctl status ; networkctl list ; sudo networkctl reload   # systemd-networkd
```

Rules: choose one manager per interface, and keep fabric and storage NICs `unmanaged` or `never-default`. Make configuration idempotent and declarative, rendered from inventory (chapters 2.28/2.29). Test with `netplan try` or with console access before cutting the link you are connected over. Mark non-critical NICs `optional` so boot does not hang, and verify state after boot with an audit script. Before changing a manager on a remote server, confirm you have console access.

### 4. Sockets: how processes use the network

![Sockets, counters and a troubleshooting checklist](/img/linux-prelims/67b-sockets-counters-checklist.jpg)

*Figure: ss and socket queues, where packets disappear, and top-down and bottom-up checklists.*

A **socket** is the kernel interface through which a process reads and writes network data, on the boundary between user-space applications and the kernel's transport layer. Types: **stream** (`SOCK_STREAM`, TCP), **datagram** (`SOCK_DGRAM`, UDP), **raw** (`SOCK_RAW`, ICMP tools), **packet** (`AF_PACKET`, tcpdump), **netlink** (`AF_NETLINK`, kernel configuration), **Unix domain** (`AF_UNIX`, local IPC) and **vsock** (VM host to guest).

A TCP server follows a fixed life cycle: `socket()`, `bind(addr:port)`, `listen(backlog)`, then a loop where each `accept()` returns a *new* connected socket for `read/recv` and `write/send`, ending in `close()`. The server therefore holds a **listening socket** (stays open for the next caller) and one **per-connection socket** per client. Traditional servers `fork()` per connection or use pre-fork pools. Modern servers use event loops (`epoll`, `io_uring`) to handle thousands of connections per thread.

Sockets are file descriptors: they appear in `/proc/<pid>/fd`, are limited by `ulimit -n` and `fs.file-max`, and are inherited across `fork`. The bind address decides who can reach the service: `0.0.0.0` or `::` listens on all addresses, `127.0.0.1` only local clients, a specific address only that interface. `SO_REUSEADDR` and `SO_REUSEPORT` allow restarts and multi-process load sharing. `SO_KEEPALIVE`, `TCP_NODELAY` and `SO_RCVBUF/SO_SNDBUF` tune behaviour (chapter 2.6).

**Unix domain sockets** give local communication through the socket API with no network involved. They bind to a filesystem path (`/var/run/docker.sock`, `/run/dbus/system_bus_socket`), so ordinary file permissions control who can connect. They skip the IP stack, so they are faster than loopback TCP, and can pass file descriptors and credentials (`SCM_RIGHTS`, `SO_PEERCRED`). Access to `docker.sock` is equivalent to root, so protect it. `ss -xlp` and `lsof -U` list them.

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

Read `Recv-Q` and `Send-Q` with the socket state. On a listening socket they show the accept queue length and limit. On an established socket they count unread and unsent bytes. A `Recv-Q` that stays above zero means the application is not reading. A growing `Send-Q` means the network or peer is slow or stalled. Many `CLOSE-WAIT` sockets mean the application is not closing connections. Many `SYN-SENT` sockets mean the peer or path is blocking. Many `TIME-WAIT` sockets are normal churn (chapter 2.6).

`lsof -i` also lists programs using network ports. As a regular user you see only your own processes, as root the whole system. `lsof` resolves IPs to hostnames and ports to names, which is slow, so use `sudo lsof -n -P -i` on a busy host.

```text
# lsof -i
COMMAND   PID  USER FD TYPE   DEVICE SIZE/OFF NODE NAME
rpcbind   700  root  8u IPv4    10508      0t0  TCP *:sunrpc (LISTEN)
cupsd    1010  root  9u IPv6 42321174      0t0  TCP ip6-localhost:ipp (LISTEN)
ssh     14366 juser  3u IPv4 38995911      0t0  TCP thishost.local:55457->somehost.example.com:ssh (ESTABLISHED)
```

### 5. Counters: where packets disappear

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
| `tc -s qdisc show dev eth0` | Egress queue drops, requeues, backlog |
| `conntrack -S`, `dmesg` | Connection tracking failures: `insert_failed`, `drop`, `table full` |

Read each counter by type. **Errors** with CRC, frame or length labels point to the physical layer (cable, optics, FEC, speed/duplex mismatch). **Dropped**, **missed** and **no_buffer** mean the host could not keep up: larger rings, more RSS queues, correct IRQ affinity, more CPU, or XDP. Softnet `dropped` and `time_squeeze` point to softirq starvation, tuned with `net.core.netdev_budget` and `netdev_max_backlog`, or with RPS and RFS. TCP retransmits point to loss on the path (compare with a baseline, since Internet-facing flows retransmit more than rack-local ones). `ListenOverflows` means the accept queue is full, and `UdpRcvbufErrors` that socket buffers overflowed. Pause and PFC counters show backpressure (chapter 2.19).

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

### 8. Putting it together: a top-down and bottom-up checklist

Go top-down from the application symptom, or bottom-up from the hardware. If the application reports the failure, go top-down. If counters are already rising, go bottom-up. A timeout rather than a refusal already rules out a closed port.

**Top-down (application symptom to wire):**

1. Is the process running and listening (`ss -tulpn`, `systemctl status`)? On the expected address and port, loopback or all addresses? Is the accept queue (`ss -ltn` Recv-Q) full?
2. Can a local client connect (`nc -zv localhost port`)? Can a peer (`nc -zv host port`)? Refusal or timeout (chapter 2.6)?
3. Is DNS correct (`getent hosts`, `dig`, chapter 2.8)? Are proxy variables set (`env | grep -i proxy`)?
4. Which route and source address does the kernel choose (`ip route get <dst>`, chapter 2.5)? Is policy routing (`ip rule`) or rp_filter involved?
5. Does the firewall allow it (`nft list ruleset`, `iptables -S`, cloud security groups)? Check conntrack too (chapter 2.23).
6. Does `ip neigh` show FAILED or INCOMPLETE? Is the link layer reachable (`arping`)?
7. Is the interface healthy (`ip -s link`, `ethtool`, `ethtool -S`, optics, MTU, speed)?
8. Capture packets at the interface and at the peer (chapter 2.26).

**Bottom-up:** link up? speed and FEC correct? errors rising? ring buffers dropping? an IRQ or CPU saturated (`mpstat -P ALL 1`, `/proc/interrupts`, `softirqs`)? driver or firmware issue? qdisc drops? IP-layer counters? TCP retransmits? is the application reading its data?

| Symptom | First checks | Typical causes |
|---|---|---|
| Interface up but no connectivity | `ip route get`, `ip neigh`, `arping`, `tcpdump` | Wrong VLAN, gateway ARP failing, firewall, rp_filter, duplicate IP, wrong MTU |
| Throughput lower than line rate | `ethtool` speed, `ss -ti` limiter, `iperf3 -P`, CPU/IRQ, MTU | Negotiated 10G on 100G NIC, single flow limits, no offloads, IRQ on wrong NUMA node, RSS queues=1 |
| Drops with low utilisation | `ethtool -S`, `softnet_stat`, `tc -s` | Ring too small, microbursts, softirq budget, qdisc limits |
| Intermittent latency spikes | `tcpretrans`, `nstat`, `ss -ti`, `perf` | RTO retransmits, conntrack full, DNS timeouts, CPU scheduling |
| Connections refused/reset | `ss -ltn`, firewall logs, `tcpdump` RST | Not listening, backlog, firewall reject, middlebox idle-timeout resets |
| "Works for small, hangs for large" | `ping -M do -s`, `tracepath` | MTU black hole (chapter 2.7) |
| After reboot config lost | manager, `ip` vs persistent files | Manual config not persisted; manager overriding |

### 10. Common mistakes

- Using `ifconfig`, `route` or `netstat` knowledge from old guides and missing the modern fields in `ip -s` and `ss -ti`.
- Making manual `ip` changes and expecting them to persist, or two managers fighting over one interface.
- Reading cumulative counters without deltas, or ignoring physical errors while looking only at host drops.
- Blaming "the network" before checking the socket (Recv-Q/Send-Q), the application, DNS or the firewall.
- Testing throughput with one TCP flow on a 100G link, not pinned to the NIC's NUMA node.
- Capturing at a high rate on the host you are testing, which perturbs results.
- Forgetting that `lsof` and `ss` without root show only your own processes.
- Assuming loopback tests prove external reachability (the kernel short-circuits local traffic).

### 11. Interview angles

- "A service on this server is unreachable. Walk me through your debugging, top-down and bottom-up."
- "Difference between `ip addr`, `ip link`, `ip route`, `ip neigh`; what are `UP` and `LOWER_UP`?"
- "How do you find which process owns a port? Which connections are stuck? What does Recv-Q mean?"
- "How do you tell whether packet drops are in the NIC, the kernel or the application?"
- "NetworkManager vs systemd-networkd vs Netplan: how do they relate? How do you persist a static IP?"
- "What is a Unix domain socket; why is it faster; how is it secured?"
- "Explain the USE method for a network interface."
- "How would you find which process is causing TCP retransmits?" (`tcpretrans`, bpftrace.)
- "Why can a 400G NIC underperform on a Gen4 PCIe slot?"

### Checkpoint questions (20)

<details>
<summary>1. How does the Linux kernel separate hardware from network protocols (*How Linux Works*, chapter 9), and what do predictable interface names (`eno1`, `ens3`, `enp0s31f6`) mean?</summary>

The kernel wraps every physical NIC, and every virtual tunnel or bridge, in a **network device** (`struct net_device`, or `netdev`). The driver moves frames between hardware and that `netdev`, and the IPv4/IPv6 stack binds addresses and routes to the `netdev` name. `lo` is always index `1`. Predictable names encode hardware location: `eno1` is the onboard NIC, index 1; `ens3` is PCIe hotplug slot 3; `enp0s31f6` is PCI bus `0`, slot `31`, function `6`.
</details>

<details>
<summary>2. In `ip link` / `ip addr` output, what is the difference between `UP` and `LOWER_UP` (`NO-CARRIER`)?</summary>

`UP` means the interface is administratively enabled in software (`ip link set dev eth0 up`). `LOWER_UP` means the PHY detected a valid layer-1 carrier signal from the switch. `UP` with `state DOWN` and `NO-CARRIER` means enabled in the OS but something physical is wrong: unplugged cable, dead transceiver, a shut switch port, or a FEC mismatch.
</details>

<details>
<summary>3. What do `ip -br`, `ip -d`, `ip -s -s`, `ip -j`, and `ip monitor` do?</summary>

- `ip -br addr` / `ip -br link`: compact one-line-per-interface table of name, state and addresses or MAC.
- `ip -d link show <dev>`: type-specific details (VLAN ID, VXLAN VNI and ports, bond mode and hash policy, bridge STP state).
- `ip -s -s link show <dev>`: detailed RX/TX sub-counters for errors, drops and overruns.
- `ip -j ...`: JSON for `jq` and automation.
- `ip monitor`: streams netlink link, address, route and neighbor changes live.
</details>

<details>
<summary>4. Match the key `ethtool` flags (`<none>`, `-i`, `-S`, `-g/-G`, `-l/-L`, `-k/-K`, `-m`, `--show-fec`) to what they inspect or tune.</summary>

- `ethtool eth0`: negotiated speed, duplex, auto-negotiation, `Link detected`.
- `-i`: driver name, firmware version, PCI bus address.
- `-S`: per-queue hardware/driver statistics (`rx_crc_errors`, `rx_missed_errors`, `rx_no_buffer`, pause/PFC, ECN/CNP).
- `-g` / `-G`: read/set RX and TX DMA ring sizes, such as `4096`.
- `-l` / `-L`: read/set RSS channel (queue) count, such as `combined 16`.
- `-k` / `-K`: read/set hardware offloads (`tso`, `gso`, `gro`, checksums).
- `-m`: optical transceiver diagnostics (TX/RX power in dBm, temperature, voltage, part number).
- `--show-fec`: active Forward Error Correction mode (`RS-FEC`, `BaseR`/`Firecode`, `Off`).
</details>

<details>
<summary>5. How do `Netplan`, `NetworkManager` (`nmcli`), and `systemd-networkd` (`networkctl`) relate to each other, and why are manual `ip` changes dangerous on production servers?</summary>

`NetworkManager` (profiles in `/etc/NetworkManager/system-connections/`) and `systemd-networkd` (`/etc/systemd/network/*.network`) are the two daemons that configure interfaces at boot and react to link events. `Netplan` is a declarative YAML front-end (`/etc/netplan/*.yaml`) that compiles to backend files for either. Apply changes with `sudo netplan try`, which rolls back automatically if SSH drops. Manual `ip addr` and `ip route` commands are not saved, so they vanish on reboot or are overwritten when DHCP renews or the manager reapplies its profile.
</details>

<details>
<summary>6. Why should secondary storage and GPU fabric NICs set `optional: true` (Netplan) and `ipv4.never-default yes` (NetworkManager)?</summary>

`optional: true` tells `systemd-networkd-wait-online.service` not to block boot waiting for that NIC's carrier, so the server boots and accepts SSH on its management NIC even if a back-end fabric switch is off. `ipv4.never-default yes` (or `use-routes: false`) stops that NIC from installing a competing `0.0.0.0/0` default route in the `main` table.
</details>

<details>
<summary>7. Trace the system calls of a TCP server and explain the difference between a Listening Socket and a Connected Socket (*How Linux Works*, chapter 10).</summary>

The server calls `socket(AF_INET, SOCK_STREAM, 0)`, `bind(addr, port)`, `listen(backlog)`, creating one **listening socket** in state `LISTEN`. When a client completes the three-way handshake, the kernel puts the connection on the listening socket's accept queue. **`accept()`** returns a **new file descriptor**, a **connected socket** in state `ESTAB` that handles `recv()`/`send()`. The listening socket stays open for the next client.
</details>

<details>
<summary>8. What do the `Recv-Q` and `Send-Q` columns in `ss` output mean for a `LISTEN` socket versus an `ESTAB` socket?</summary>

On a `LISTEN` socket (`ss -ltn`), `Recv-Q` is the number of completed connections waiting in the accept queue for `accept()`, and `Send-Q` is the queue's maximum, `min(backlog, somaxconn)`. When `Recv-Q` reaches `Send-Q` the queue is full and new connections are dropped and counted in `TcpExtListenOverflows`.

On an `ESTAB` socket, `Recv-Q` is received bytes unread in the kernel buffer (persistently high means the application is stalled or slow) and `Send-Q` is bytes sent that the peer has not yet acknowledged.
</details>

<details>
<summary>9. What is a Unix Domain Socket (`AF_UNIX`), how do you inspect it, and why is `/var/run/docker.sock` security-critical?</summary>

A **Unix domain socket** uses a filesystem path instead of an IP and port for communication between processes on one host, and is listed with **`ss -xlp`** or **`lsof -U`**. Data moves directly between kernel socket buffers with no TCP/IP headers, checksums or routing, so it is faster than `127.0.0.1` TCP. Access is controlled by POSIX file permissions and `SO_PEERCRED`. Anyone able to write to `/var/run/docker.sock` can tell the Docker daemon to mount `/` into a privileged container, so that access is equivalent to `root`.
</details>

<details>
<summary>10. What does `rpcbind` (`TCP/UDP port 111`) do, and when should it be disabled (*How Linux Works*, chapter 10)?</summary>

`rpcbind` (formerly `portmap`) is a directory service for Sun ONC RPC. Daemons such as the legacy NFSv3 `mountd`, `statd`, `lockd`, and NIS bind to dynamic ports and register their program number, version and port with `rpcbind` on port `111` (query with `rpcinfo -p`). NFSv4 uses the single static port `TCP 2049` and does not need it. Unless the host uses NFSv3 or NIS, disable and mask `rpcbind.service` and `rpcbind.socket`, removing a frequent DDoS amplification and enumeration target.
</details>

<details>
<summary>11. How do you distinguish Physical Link Errors, NIC Ring Buffer Drops, SoftIRQ Backlog Drops, and Socket Buffer Drops across Linux counters?</summary>

- **Physical layer** (bad cable, dirty optic, wrong FEC): `rx_crc_errors` and `rx_frame_errors` in `ethtool -S`, `RX errors` in `ip -s link`.
- **NIC/DMA ring exhaustion** (frames arrive faster than the driver replenishes descriptors): `rx_missed_errors` and `rx_no_buffer` in `ethtool -S`, `RX overruns`/`dropped` in `ip -s link`. Fix with `ethtool -G` (bigger ring), `ethtool -L` (more RSS queues), IRQ/NUMA pinning.
- **SoftIRQ/NAPI starvation**: column 2 (`dropped`) and 3 (`time_squeeze`) of `/proc/net/softnet_stat`. Fix with `netdev_budget`, `netdev_max_backlog`, RPS.
- **Socket buffer overflow** (slow application): `UdpRcvbufErrors`, `TcpExtListenOverflows`, `TCPRcvPruned` in `nstat -az`.
</details>

<details>
<summary>12. What are the three columns of `/proc/net/softnet_stat` that matter most, and how are they formatted?</summary>

One row per CPU, each value a 32-bit hexadecimal integer. Column 1: packets processed by `NET_RX_SOFTIRQ` on that CPU. Column 2, `dropped`: packets dropped because that CPU's `input_pkt_queue` exceeded `net.core.netdev_max_backlog`. Column 3, `time_squeeze`: how often the NAPI poll loop ran out of budget before draining the queue, with the budget set by `net.core.netdev_budget` (default `300` packets) and `netdev_budget_usecs` (`2000 µs`). Watch column 2 over time to see drops grow.
</details>

<details>
<summary>13. Explain Brendan Gregg's `USE` Method (`Utilization, Saturation, Errors`) applied to a network interface and its PCIe bus (*Systems Performance*, chapter 10).</summary>

Apply it to every resource on the data path: NIC port RX/TX, controller ASIC, PCIe bus, softirq CPU cores, socket buffers.

1. **Errors** first, because they are fast and unambiguous: CRC, symbol or FEC uncorrectable errors, TX carrier or timeout errors.
2. **Utilization** is `measured_throughput / negotiated_link_speed`, also compared with PCIe slot bandwidth. A PCIe Gen4 x16 slot delivers about `252 Gb/s` usable, so a single `400 Gb/s` NIC bottlenecks at `63%`. A `400G` NIC needs Gen5 x16 (about `504 Gb/s`).
3. **Saturation**: qdisc backlog and drops (`tc -s qdisc`), `rx_missed_errors`, softnet `time_squeeze`, TCP retransmits.
</details>

<details>
<summary>14. How do you decompose end-to-end request latency in Network Latency Analysis (*Systems Performance*, chapter 10)?</summary>

Five intervals, from `curl -w` timing variables and `tcpconnlat`:

1. **DNS resolution**: `time_namelookup` (watch for `5 s` resolver timeouts).
2. **TCP handshake**: `time_connect - time_namelookup`, about `1 RTT` (`1 s` or `3 s` if SYN retransmits or backlog overflow).
3. **TLS handshake**: `time_appconnect - time_connect`, about `1` to `2 RTTs`.
4. **Server processing and first byte** (`TTFB`/`TTFT`): `time_starttransfer - time_appconnect`.
5. **Content transfer**: `time_total - time_starttransfer`.
</details>

<details>
<summary>15. How do you read `ss -ti` limiter percentages (`rwnd_limited`, `cwnd_limited`, `sndbuf_limited`, `app_limited`)?</summary>

Linux tracks the fraction of active transmission time (`busy:2300ms`) a socket spent held back by each constraint.

- **`rwnd_limited`**: the receiver's advertised window throttled it (slow receiving application or small peer `tcp_rmem`).
- **`sndbuf_limited`**: the local send buffer throttled it (`tcp_wmem` too small for the path's BDP).
- **`cwnd_limited`**: the congestion window throttled it (loss or congestion on the path; high `retrans:cur/total` points the same way).
- **`app_limited`**: the application is not feeding data fast enough to fill the pipe.
</details>

<details>
<summary>16. Match the `BCC` / `eBPF` network tools (`tcplife`, `tcptop`, `tcpconnect`, `tcpaccept`, `tcpconnlat`, `tcpretrans`, `tcpdrop`) to what they trace (*Systems Performance*, chapter 10).</summary>

- **`tcplife`**: one summary line per closed TCP session (`PID`, `COMM`, addresses and ports, `TX_KB`, `RX_KB`, duration `MS`), low overhead since it hooks only state changes.
- **`tcptop`**: live `top`-style TCP send/receive rates in KB/s by `PID`.
- **`tcpconnect`** / **`tcpaccept`**: every outbound `connect()` and inbound `accept()`.
- **`tcpconnlat`**: time from `SYN` sent to `SYN-ACK` received, per process.
- **`tcpretrans`**: every retransmission and Tail Loss Probe (`TLP`) with `PID`, flow 4-tuple and TCP state.
- **`tcpdrop`** (or `tracepoint:skb:kfree_skb`): kernel stack trace and drop reason whenever a packet is dropped.
</details>

<details>
<summary>17. What is Static Performance Tuning (*Systems Performance*, chapter 10), and what configuration items should be audited on a GPU server before running benchmarks?</summary>

Static Performance Tuning checks the configured state of hardware and OS against best practice before any load. On a GPU node verify: negotiated link speed (`400000Mb/s`), duplex and FEC (`ethtool`); end-to-end jumbo MTU `9000`; PCIe generation and width (`lspci -vv`: `Speed 32GT/s`, `Width x16` for Gen5); GPU and paired NIC on the same NUMA node (`nvidia-smi topo -m`, `/sys/class/net/<if>/device/numa_node`); NIC ring sizes (`-G`), RSS queues (`-L`), offloads (`-k`), IRQ CPU affinity; and `sysctl` socket buffer limits (`rmem_max`, `wmem_max`) and `somaxconn`.
</details>

<details>
<summary>18. What rules must you follow when micro-benchmarking network throughput with `iperf3` or `ib_write_bw` on `100G`–`400G` links?</summary>

(1) Pin the benchmark to CPU cores on the NIC's NUMA node (`numactl --cpunodebind=...` or `taskset -c`). (2) Use several parallel streams (`iperf3 -P 8`/`-P 16`, or `ib_write_bw -q 4` QPs), since one core cannot saturate 100G to 400G. (3) Test outside loopback: `127.0.0.1` or a local IP skips the NIC and wire. (4) Calculate expected goodput first: `1500` MTU TCPv4 gives `1460 / 1538 ≈ 94.9%` of wire rate, `9000` MTU gives `8960 / 9038 ≈ 99.1%`.
</details>

<details>
<summary>19. Why does running `lsof -i` or `ss -tulpn` as an unprivileged user hide process names (`-p`), and how can you forcibly close a stuck TCP socket without killing the daemon?</summary>

Reading `/proc/<pid>/fd/*` of other users' processes needs `root` or `CAP_SYS_PTRACE` / `CAP_DAC_READ_SEARCH`, so use **`sudo ss -tulpn`** or **`sudo lsof -i -nP`** (`-nP` skips slow DNS and port-name lookups). To tear down one stuck connection without restarting the server, run **`sudo ss -K dst <peer_ip> dport = <port>`** (needs `CONFIG_INET_DIAG_DESTROY`).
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

### 1. Netfilter architecture

![Netfilter architecture and conntrack](/img/linux-prelims/67c-netfilter-conntrack.jpg)

*Figure: Netfilter hooks, chains and tables, and connection tracking.*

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

Reverse-path filtering (chapter 2.5) drops packets with impossible source addresses, such as `127.0.0.1` arriving on an external interface. Disabling it is risky, because services trusting localhost traffic can then be attacked from the network, and a Kubernetes CVE exploited a similar assumption. Keep `rp_filter` at least in loose mode, and turn on `log_martians` while investigating.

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

#### A default-deny host firewall (server)

A default-deny ruleset drops everything, then allows only what you name. When editing a remote firewall, prepare the allow rules first, keep a second session open, and set a timer that undoes the change. Read the ruleset top to bottom: early rules carry common traffic, the last rule logs and drops the rest.

```text
#!/usr/sbin/nft -f
flush ruleset
table inet filter {
  set mgmt_nets { type ipv4_addr; flags interval; elements = { 10.20.0.0/24, 10.21.0.0/24 } }
  set blocklist { type ipv4_addr; flags timeout; }                  # dynamic bans (fail2ban / scripts add here)

  chain input {
    type filter hook input priority 0; policy drop;
    iif lo accept
    ct state invalid drop
    ct state established,related accept
    ip saddr @blocklist drop
    ip protocol icmp icmp type { echo-request, destination-unreachable, time-exceeded } limit rate 10/second accept
    ip6 nexthdr icmpv6 icmpv6 type { destination-unreachable, packet-too-big, time-exceeded, parameter-problem, nd-router-advert, nd-neighbor-solicit, nd-neighbor-advert, echo-request } accept
    tcp dport 22 ip saddr @mgmt_nets ct state new limit rate 10/minute accept     # SSH only from mgmt, rate-limited
    tcp dport { 9100, 9400 } ip saddr 10.20.0.50 accept                         # node_exporter, dcgm-exporter from Prometheus only
    udp dport 4791 ip saddr 10.100.0.0/16 accept                                 # RoCEv2 (if the host firewall is in the path)
    log prefix "nft-input-drop: " limit rate 5/minute counter drop
  }
  chain forward { type filter hook forward priority 0; policy drop; }        # not a router
  chain output  { type filter hook output  priority 0; policy accept; }
}
```

Accept loopback and established/related early, because most packets belong to existing flows. Drop `invalid`. Never block the ICMP and ICMPv6 types that PMTUD and neighbour discovery need (chapter 2.7). Limit and log drops, and keep the management allow-list in a named set owned by configuration management. Test every change with `nft -c -f` first. For a remote edit, add a safety timer such as `sleep 60 && nft flush ruleset &` (or `at`) so a lockout clears itself.

### 2. Connection tracking (conntrack)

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

**Helpers (ALGs)** read application payloads so conntrack can open expected related flows (FTP, SIP, TFTP, H.323). Automatic helper assignment is disabled by default since kernel 4.x, so an explicit `ct helper` rule is required. **Zones** (`ct zone`) separate tracking domains so overlapping address spaces (multi-tenant NAT, VRFs) do not collide. **Asymmetric routing** breaks conntrack: if requests and replies cross different gateways, the second gateway sees replies without a flow and marks them INVALID. Design NAT gateways with symmetric paths, or share state with `conntrackd`.

#### Conntrack and UDP/DNS races

Two UDP packets with the same 5-tuple sent at the same moment can race to create the conntrack entry through NAT, and one is dropped. A resolver library sends A and AAAA queries together from one source port, so on older kernels this caused the infamous 5-second DNS timeouts (chapter 2.8): the client waited the full retry period for an answer that never came. Mitigations: `single-request-reopen`, NodeLocal DNSCache, newer kernels, or `notrack` for DNS (only once the stateless rules are in place).

### 3. NAT in practice

![NAT, Kubernetes hosts, firewall design and netfilter debugging](/img/linux-prelims/67d-nat-k8s-firewall-debug.jpg)

*Figure: NAT in practice, kube-proxy, firewall strategies and debugging netfilter.*

NAT mechanics were introduced in chapter 2.9. Only the **first packet** of a flow traverses the `nat` table. The translation is stored in conntrack and applied to every later packet in both directions. So changing a NAT rule does not affect existing flows until their entries are deleted or expire (`conntrack -D`), and it is easy to fix a rule, see no improvement, and wrongly conclude the fix failed.

Choose the SNAT form with care. `snat to 203.0.113.9` uses a static address (cheaper). `masquerade` uses the interface's dynamic address and flushes conntrack entries when the interface goes down. For an address pool, use `snat to 203.0.113.9-203.0.113.12 persistent` or `fully-random`, and `--to-ports 10000-60000` to restrict the port range.

**Port exhaustion.** One source address has about 64k ports per destination address and port. Thousands of containers connecting through one gateway IP to one database IP and port share that pool, and when it runs out, connects time out ("SNAT port exhaustion") with a rising `insert_failed`. Fixes: more SNAT addresses in a pool, connection pooling (PgBouncer, HTTP keep-alive), less TIME_WAIT on the gateway, spreading connections across destinations, or avoiding NAT with routable pod IPs or private endpoints.

DNAT port forwarding needs a matching `forward` accept. Hairpin traffic (looping back through the same NAT box) needs SNAT or masquerade (chapter 2.9). For load-balanced services, source address preservation avoids SNAT: Kubernetes `externalTrafficPolicy: Local` and DSR both do this. NAT66 and NAT64 exist but are rare.

Order of operations: raw (notrack), conntrack, mangle prerouting, nat dstnat, routing, filter forward, mangle forward, nat srcnat. The forward chain sees post-DNAT destination addresses. To match the pre-NAT address use `ct original daddr`. Before changing a NAT rule on a live gateway, decide whether existing flows must move too.

### 4. Container and Kubernetes hosts

Container hosts are where most surprises happen, because the runtime writes firewall rules you did not.

**Docker** creates `docker0`, a `DOCKER` nat chain for DNAT of published ports, a `DOCKER-USER` chain for your own rules (evaluated first in FORWARD), `DOCKER-ISOLATION-*` chains and a masquerade rule for the bridge subnet. It sets the FORWARD policy to DROP and enables `ip_forward`. Because Docker inserts its rules ahead of them, it bypasses ufw and firewalld rules for published ports. Put restrictions in `DOCKER-USER`, or bind published ports to a specific address (`-p 127.0.0.1:8080:80`). Check with `iptables -t nat -S DOCKER`.

**kube-proxy in iptables mode** programs `KUBE-SERVICES`, `KUBE-NODEPORTS`, `KUBE-SVC-*`, `KUBE-SEP-*`, `KUBE-MARK-MASQ`, `KUBE-POSTROUTING` and `KUBE-FORWARD`. Each `KUBE-SVC-*` chain belongs to one Service and uses probabilistic jumps to balance load. Each `KUBE-SEP-*` chain performs the DNAT for one endpoint. Every packet to a ClusterIP walks these chains, so thousands of Services mean thousands of rules, slow full-resync updates and rising CPU. IPVS mode uses kernel hash tables with real schedulers, and the Cilium eBPF replacement programs maps instead. To debug one Service: `iptables-save | grep KUBE-SVC-xxx`, `ipvsadm -Ln`, `conntrack -L | grep <clusterIP>`, `kubectl get endpointslices`.

CNIs implement NetworkPolicy through iptables/ipset chains (Calico `cali-*`), nftables, or eBPF (Cilium). The host firewall must still allow the CNI's own traffic: VXLAN on UDP 4789 and 8472, BGP on 179, IPIP (protocol 4), Typha, health checks, node-to-node pod traffic.

Do not run a firewalld or ufw reload, or `iptables -F`, on a Kubernetes node until you know what it deletes. Keep host rules in a separate nftables table (nft tables coexist), away from the iptables tables kube-proxy owns, and remember that nft and iptables-legacy rule sets are separate and both evaluated.

Some traffic never reaches netfilter. Cilium attaches eBPF at XDP and TC, doing load balancing and policy before netfilter, often without conntrack. RDMA/RoCE traffic bypasses the kernel stack entirely, so isolate it at the switch or NIC (chapter 2.21).

### 5. Firewall design strategies

Design the firewall instead of accumulating it. Deny inbound and forwarded traffic by default and allow only needed services from needed sources. On sensitive hosts allow outbound selectively too (GPU nodes need egress allow-lists for package mirrors, registries, NTP, DNS, monitoring). Use a chain per zone (`mgmt`, `fabric`, `storage`, `tenant`), sets for host groups, care with `iifname` (names can change), and generate rules from inventory (Ansible) rather than by hand.

For very high-rate flows (storage, DNS servers) use `notrack` with stateless rules, or move filtering to switch ACLs or NIC/DPU firewalls. For speed, put the highest-hit rules first (usually established/related), use sets and maps instead of long lists, and drop garbage early in `ingress`, `netdev` or `raw prerouting`. Use rate-limited `log` with a prefix and a `counter` per rule, ship logs centrally (`ulogd`/NFLOG), and export metrics with `nftables_exporter` or `node_exporter` (nf_conntrack statistics).

For change safety keep rulesets in version control, check with `nft -c`, test on staging and canary hosts, keep out-of-band access, use automatic rollback timers, and record the owner and reason for each rule. A `flowtable` offloads established forwarded flows to a software fast path (hardware on supported NICs and switches), bypassing most of netfilter (`flow add @ft`). For DDoS-rate filtering use eBPF/XDP (Cilium, Katran, custom XDP drop programs: millions of packets per second per core), cloud security groups, or switch ACLs. Decide which layer (switch, NIC, host) owns each rule before writing the first one.

#### Default-deny rules, step by step (iptables)

The classic walk-through builds a default-deny stance one rule at a time. Change the INPUT policy so unmatched traffic is dropped, then allow what you trust:

```
# iptables -P INPUT DROP
# iptables -A INPUT -p icmp -j ACCEPT
# iptables -A INPUT -s 127.0.0.1 -j ACCEPT
# iptables -A INPUT -s my_addr -j ACCEPT
```

WARNING: do not run these one by one on a machine you reach only remotely. The first DROP blocks you at once, and you may need a reboot to regain access. If you control the whole subnet, use it in place of `my_addr` (such as `10.23.2.0/24`).

The host still needs outbound TCP. Every TCP connection starts with a SYN, so accepting every non-SYN packet lets your host open connections while blocking new inbound ones (`!` negates):

```
# iptables -A INPUT -p tcp '!' --syn -j ACCEPT
# iptables -A INPUT -p udp --source-port 53 -s ns_addr -j ACCEPT      # replies from each name server in /etc/resolv.conf
# iptables -A INPUT -p tcp --destination-port 22 -j ACCEPT            # SSH from anywhere
```

On a router use the FORWARD chain with source and destination subnets. The key idea is to permit only what you accept, rather than hunting for bad traffic.

#### Rule order and the first match

The kernel reads a chain top to bottom and uses the first matching rule, which explains most "my rule does not work" stories. Start by dropping a noisy host, then a whole subnet's port 25:

```
# iptables -A INPUT -s 192.168.34.63 -j DROP
# iptables -A INPUT -s 192.168.34.0/24 -p tcp --destination-port 25 -j DROP
```

A colleague at `192.168.34.37` cannot email you. You append an accept for her, and it does nothing because the subnet rule above it matches first:

```
Chain INPUT (policy ACCEPT)
target prot opt source destination
DROP all -- 192.168.34.63 anywhere
DROP tcp -- 192.168.34.0/24 anywhere tcp dpt:smtp
ACCEPT all -- 192.168.34.37 anywhere
```

Fix: `iptables -D INPUT 3`, then insert at the top with `iptables -I INPUT -s 192.168.34.37 -j ACCEPT` (give a number first to insert elsewhere, `iptables -I INPUT 4 ...`). Each chain also has a default policy (`iptables -P`), and `iptables -L` views the rules.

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
# 5) Capture on both sides of the box to prove what arrives and what leaves (chapter 2.26)
sudo tcpdump -ni any host 10.0.0.5 and port 443
# 6) Kernel drop locations
sudo dropwatch -l kas ; sudo bpftrace -e 'kprobe:nf_hook_slow { @[comm] = count(); }'
```

Three cases this found: (1) a packet appeared on `eth0` but never reached the application. TRACE showed it passing prerouting and input, then hitting rule #45 in filter, a stale DROP inserted by an automation job. (2) Replies from a backend never reached the client, because the backend's default gateway was not the NAT box, so the return path showed INVALID or untracked. (3) New connections stalled while `conntrack -C` equalled `nf_conntrack_max`. Check that count first whenever new connections stall.

### 9. Common mistakes

- Locking yourself out over SSH by setting policy drop before adding the allow rule, with no rollback timer.
- Flushing rules on a Docker or Kubernetes host, or mixing the iptables-legacy and nft backends.
- Allowing ESTABLISHED but forgetting the INVALID drop and the ICMP/ICMPv6 needed for PMTUD and ND.
- Assuming a changed NAT rule affects existing connections.
- Ignoring conntrack capacity until the table is full, or keeping the default 5-day established timeout.
- Putting NAT rules in the wrong hook or priority, or filtering on post-NAT addresses by accident.
- Writing long linear rule lists, or logging every drop at line rate.
- Believing the host firewall protects RDMA traffic, which it does not.

### 10. Interview angles

- "Draw the netfilter hooks and the path of a forwarded packet. Where do DNAT and SNAT occur and why there?"
- "iptables vs nftables: what changed and why does it matter at scale?"
- "What is conntrack? What do ESTABLISHED, RELATED and INVALID mean? What happens when the table is full?"
- "Pods time out connecting to an external DB through a NAT gateway. What do you check?" (SNAT port exhaustion, conntrack, MTU, DNS.)
- "How does kube-proxy implement Services in iptables mode? Scaling limits and alternatives?"
- "How would you trace which rule drops a packet?"
- "Explain default deny and stateless vs stateful rules; how would you firewall a GPU node?"
- "How do you bypass conntrack and why would you?"

### Checkpoint questions (20)

<details>
<summary>1. Name the five Linux `netfilter` hooks and state which hooks a local-in, local-out, forwarded, and loopback packet traverse (*Networking and Kubernetes*, chapter 2).</summary>

The hooks are **`prerouting`**, **`input`**, **`forward`**, **`output`**, **`postrouting`**.

- **External to local process**: `prerouting`, routing decision (local), `input`.
- **Local process to external**: `output`, `postrouting`.
- **External to external (forwarded)**: `prerouting`, routing decision (forward), `forward`, `postrouting`.
- **Local process to local process (`lo`)**: `output`, `postrouting`, loopback re-entry, `prerouting`, `input`.
</details>

<details>
<summary>2. In what priority order are `iptables` tables (and `netfilter` subsystems) visited at a hook, and what IP address does the `forward` filter chain see after `DNAT`?</summary>

Lowest priority number (earliest) to highest: **`raw` (`-300`)**, **`conntrack` (`-200`)**, **`mangle` (`-150`)**, **`nat` dstnat/DNAT (`-100`)**, **`filter` (`0`)**, **`security` (`50`)**, **`nat` srcnat/SNAT (`100`)**.

DNAT runs in `prerouting` at `-100`, before routing and before `forward` (`0`), so `forward` rules see the new post-DNAT destination IP and port. To match the original VIP in `nftables`, use `ct original daddr` or `ct status dnat`.
</details>

<details>
<summary>3. What is a Martian packet, and why is disabling `rp_filter` on `127.0.0.0/8` dangerous (*Networking and Kubernetes*, chapter 2)?</summary>

A **Martian packet** arrives on an interface with a bogon or impossible source or destination IP, such as `127.0.0.1` arriving on a physical NIC from the wire, or a source that fails Reverse-Path Filtering.

If `rp_filter` or `route_localnet` is misconfigured to accept external packets addressed to `127.0.0.1`, a LAN attacker can reach daemons bound to `127.0.0.1`, which assume "localhost" means only local processes. Set `net.ipv4.conf.all.log_martians = 1` when auditing.
</details>

<details>
<summary>4. What are the five `iptables` tables (`filter`, `nat`, `mangle`, `raw`, `security`) and their purposes?</summary>

- **`filter`**: default table for `ACCEPT`/`DROP`/`REJECT` in `INPUT`, `FORWARD`, `OUTPUT`.
- **`nat`**: translates addresses and ports on the first (`NEW`) packet of a flow.
- **`mangle`**: modifies headers (`TOS`/`DSCP`, `TTL`, `fwmark`, `TCPMSS --clamp-mss-to-pmtu`) across all five hooks.
- **`raw`**: runs before `conntrack` in `PREROUTING` and `OUTPUT`; exempts traffic from tracking (`-j CT --notrack`) or drops floods early.
- **`security`**: Mandatory Access Control labels such as `SELinux` `secmark`.
</details>

<details>
<summary>5. What five architectural improvements does `nftables` make over legacy `iptables`?</summary>

1. One CLI (`nft`) and the `inet` family covering IPv4 and IPv6, plus `arp`, `bridge` and early `netdev` `ingress`, replacing `iptables`, `ip6tables`, `arptables` and `ebtables`.
2. Built-in O(1) and O(log n) sets, maps and verdict maps (`vmap`): matching 50,000 IPs or Services is one lookup, not 50,000 linear evaluations.
3. True atomic ruleset replacement (`nft -f`).
4. Multiple independent tables per hook, so host firewall and container/CNI tables do not overwrite each other.
5. Fast-path `flowtable` offload (`flow add @ft`) bypassing the filter path for established forwarded flows.
</details>

<details>
<summary>6. What is the difference between `iptables-legacy` and `iptables-nft`, and why must you never mix them carelessly on a node?</summary>

Two binaries can sit behind `iptables` (check `iptables --version`). `iptables-legacy` programs the old `xtables` kernel API, `iptables-nft` translates commands into nftables bytecode. Both can be active at once. If an admin writes rules with `iptables-legacy` while kube-proxy or Docker uses `iptables-nft`, `iptables -L` from one will not show the other's rules, causing invisible drops.
</details>

<details>
<summary>7. In a default-deny `nftables` `input` chain, why must `iif lo accept`, `ct state invalid drop`, and `ct state established,related accept` appear at the very top of the chain?</summary>

Over 99% of packets in a normal flow are established data and ACKs after the initial `SYN`. Placing these rules first accepts almost every legitimate packet in O(1) time. Only the first `NEW` packet of a connection walks the port and set allow-list rules below.
</details>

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
<summary>10. How do you exempt a high-rate service (like UDP port 53 DNS) from `conntrack` in `nftables`, and what rule must you remember to add when you use `notrack`?</summary>

Create a chain at priority `raw` (`-300`, before conntrack at `-200`) in both `prerouting` and `output`, and apply `notrack` (`udp dport 53 notrack`, `udp sport 53 notrack`).

Untracked packets do not match `ct state established,related accept`, so you must add explicit stateless `accept` rules in `filter` `input`, `output` and `forward` for both directions. Otherwise the filter chain drops them.
</details>

<details>
<summary>11. Why does editing or deleting a `NAT` rule in `nftables`/`iptables` NOT change the translation of already-established connections?</summary>

`nat` chains are evaluated only on the first `NEW` packet of a flow. Once the translation is recorded in the `nf_conntrack` entry, conntrack translates every later packet directly without consulting the `nat` ruleset. To make an existing flow (long-lived UDP stream, keep-alive connection) use an updated rule, delete its entry with `sudo conntrack -D -s <ip>`.
</details>

<details>
<summary>12. What are `conntrack` Helpers (`ALGs`) and `conntrack` Zones (`ct zone`)?</summary>

- **Helpers (`ALGs`)**: kernel modules (`nf_conntrack_ftp`, `tftp`, `sip`) that inspect control payloads and open `RELATED` pinholes for secondary data connections. Automatic assignment is disabled by default since Linux 4.7 (`nf_conntrack_helper = 0`), because spoofed payloads could trick helpers into opening firewall ports. Attach them explicitly with `ct helper` rules.
- **Zones (`ct zone set <id>`)**: partition the conntrack table into isolated namespaces so overlapping IPs from different tenants or VRFs on one host never collide.
</details>

<details>
<summary>13. Why does `docker run -p 8080:80` bypass `ufw` or host `INPUT` firewall rules, and how do you restrict access to Docker-published ports?</summary>

Docker inserts a DNAT rule in the `DOCKER` chain in `PREROUTING`, rewriting the destination to the container's bridge IP (such as `172.17.0.x:80`). Because DNAT changes the destination before routing, the packet takes the `FORWARD` hook rather than `INPUT`, where `ufw` host rules live.

Restrict access by binding to localhost (`-p 127.0.0.1:8080:80`) or by placing filter rules in the `DOCKER-USER` chain, which Docker evaluates at the top of `FORWARD` before its own rules.
</details>

<details>
<summary>14. How does `kube-proxy` in `iptables` mode program a Kubernetes `Service` with 4 Pod endpoints?</summary>

In nat `PREROUTING` and `OUTPUT`, kube-proxy jumps to `KUBE-SERVICES`, which matches the Service `ClusterIP:port` and jumps to `KUBE-SVC-<hash>`. Inside it, four sequential rules use the `statistic` module (`--mode random --probability 0.25`, `0.3333`, `0.50`, `1.0`), giving each endpoint an exact `1/4` chance of jumping to its `KUBE-SEP-<hash>` chain, which runs `-j DNAT --to-destination <pod_ip>:<port>`. It also marks hairpin and external traffic with `KUBE-MARK-MASQ` for `MASQUERADE` in `POSTROUTING`.
</details>

<details>
<summary>15. Why must you NEVER run `nft flush ruleset` or `iptables -F` on a running Kubernetes or Docker node?</summary>

It wipes every `KUBE-SERVICES`, `KUBE-FORWARD`, `DOCKER` and CNI (`cali-*`, `cilium_*`) chain, breaking all `ClusterIP` Services, Pod egress NAT and `NetworkPolicy` enforcement until kube-proxy, the CNI daemonset and `dockerd`/`containerd` are restarted.

Put custom host rules in a dedicated table (`table inet host_firewall { ... }`) and flush only that: `nft flush table inet host_firewall`.
</details>

<details>
<summary>16. Does a Linux host firewall (`nftables` / `iptables`) filter `RoCEv2` or `InfiniBand` `GPUDirect RDMA` traffic?</summary>

**No.** True RDMA (`ibverbs`, GPUDirect RDMA over InfiniBand or RoCEv2 offload) bypasses the kernel networking stack and `netfilter` completely. Packets move between GPU HBM or pinned host memory and the NIC ASIC over PCIe DMA. Only the initial TCP bootstrap and non-offloaded control packets traverse `netfilter`. Enforce RDMA security with InfiniBand `P_Key`s, switch ACLs or VRFs, or BlueField DPU firewalls.
</details>

<details>
<summary>17. How do `nftables` `flowtable`s accelerate packet forwarding on a Linux router or firewall?</summary>

When a forwarded connection reaches `ESTABLISHED`, `flow add @ft` inserts its 5-tuple, next-hop MAC and egress interface into a `flowtable`. Later packets match at the ingress hook right after the driver and go straight to the egress NIC queue (or to switch/SmartNIC hardware with `flags offload`), skipping `prerouting`, route lookup, `forward` and `postrouting`.
</details>

<details>
<summary>18. Walk through how to trace a single dropped packet rule-by-rule using `nft monitor trace`.</summary>

1. Create a temporary table and a chain at priority `-300` (before `raw` and `conntrack`):
`sudo nft add table inet trace_t`
`sudo nft 'add chain inet trace_t pre { type filter hook prerouting priority -300; }'`
2. Add a narrow rule matching only your test packet and setting **`meta nftrace set 1`**:
`sudo nft add rule inet trace_t pre ip saddr 10.0.0.5 tcp dport 443 meta nftrace set 1`
3. Run **`sudo nft monitor trace`** while you send one packet. The kernel prints every hook, table, chain, rule and verdict (`accept`, `jump`, `drop`) it hits, pinpointing the offending rule. Clean up with `sudo nft delete table inet trace_t`.
</details>

<details>
<summary>19. What is the safest way to apply a new `nftables` ruleset on a remote server over SSH without locking yourself out?</summary>

1. Check syntax with `sudo nft -c -f /etc/nftables.conf`.
2. Keep a second SSH session open and verify out-of-band BMC or serial console access.
3. Start a background rollback timer before applying: `sudo sh -c 'sleep 60 && nft -f /etc/nftables.backup' &`. Apply with `sudo nft -f /etc/nftables.conf`, verify a new SSH connection works, and only then kill the `sleep` job.
</details>

<details>
<summary>20. Where in `netfilter` should you drop high-rate DDoS or bogon packets for maximum single-host performance?</summary>

The earlier the drop, the less CPU and memory spent.

1. Fastest: a NIC hardware ACL, or XDP (`eBPF` in the driver RX ring) before `sk_buff` allocation (`> 10 Mpps/core`).
2. Next: the `nftables` `netdev` family `ingress` hook, right after driver RX, before routing or `conntrack`.
3. Then: `raw` `prerouting` (`priority -300`) `drop`, which avoids allocating a `conntrack` entry for flooded SYN or UDP packets.
</details>

## 2.24 Linux networking III: policy routing, VRF, bonding, MTU, NIC and stack tuning

### 1. Policy routing

![Policy routing, VRF, bonding and MTU design](/img/linux-prelims/67e-policy-routing-bonding-mtu.jpg)

*Figure: Policy routing and VRF, bonding operations, and MTU design.*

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

Also set `rp_filter` to 2 (loose) or 0 (chapter 2.5), and `arp_ignore=1` with `arp_announce=2` so each NIC answers ARP only for its own addresses. On a GPU node with eight NICs, script table and rule creation from inventory (table = 100 + rail index).

#### Netplan / NetworkManager / networkd persistence

Typed commands last only until reboot, so write them into the configuration:

```yaml
# netplan
network:
  version: 2
  ethernets:
    eth1:
      addresses: [192.168.1.5/24]
      routes:
        - to: default
          via: 192.168.1.1
          table: 200
        - to: 192.168.1.0/24
          scope: link
          table: 200
      routing-policy:
        - from: 192.168.1.5
          table: 200
          priority: 1000
```

```bash
# NetworkManager
nmcli connection modify eth1 ipv4.routes "0.0.0.0/0 192.168.1.1 table=200" ipv4.routing-rules "priority 1000 from 192.168.1.5 table 200"
# systemd-networkd:  [RoutingPolicyRule] From=192.168.1.5  Table=200  Priority=1000   and   [Route] Gateway=... Table=200
```

### 3. Bonding operations

A bond can show "up" and still use only one link, or hold two links bundled to different partners. Modes and hashing are in chapter 2.12. This is the operational view: what to read on the host, what to test, what to confirm on the switch.

```bash
cat /proc/net/bonding/bond0                       # authoritative state: mode, hash policy, MII status, slaves, aggregator IDs, LACP partner
ip -d link show bond0 ; ip -br link show master bond0
ethtool bond0 ; ethtool ens1f0 ; ethtool ens1f1   # speeds must match
sudo ip link set ens1f0 down ; ping -i 0.1 <peer>  # failover test: count lost pings, then bring it back
tcpdump -ni ens1f0 ether proto 0x8809              # LACPDUs (slow protocols)
watch -n1 "cat /sys/class/net/bond0/bonding/ad_aggregator; cat /sys/class/net/bond0/bonding/slaves"
```

Every slave should sit in the same **Aggregator ID** with a non-zero partner MAC. A slave in a different aggregator is not in the bundle, and a zero partner MAC means the switch never answered. Set `lacp_rate fast`, `xmit_hash_policy layer3+4` (or an encapsulation variant for tunnels), `min_links` and `miimon 100`, and keep the MTU identical on the bond and slaves (set it on the bond). On the switch the port-channel should be up with all members `bundled`. Run a multi-flow throughput test, confirm traffic on every member (`sar -n DEV 1`, `ip -s link`), and run a failover test (pull cables, reboot a switch) against your recovery objective.

Bonding does not suit compute rails: one RDMA flow (one queue pair) cannot be split across two links by LACP. Use independent rails, each NIC with its own IP and subnet, and let NCCL or MPI stripe across them. Some NICs offer hardware LAG (mlx5 `lag_mode` keeps RoCE working across a bond for the management and storage plane). Never bond the GPU compute rails.

### 4. MTU design

Every device on a layer-2 segment must agree on the MTU: hosts, switch ports, VLAN interfaces, bonds, bridges, virtual switches and overlays. One device with a smaller value is enough to cause "small works, large hangs", because the large packet is dropped or split.

| Network | Typical MTU | Notes |
|---|---|---|
| Management / Internet-facing | 1500 | Default; compatible with everything |
| Storage (NFS, Lustre, object, NVMe/TCP) | 9000 | Fewer packets per byte; needs every hop to support jumbo |
| RoCE compute fabric | 9000 on Ethernet, RDMA MTU 4096 | Eth headers + 4096 payload fits; per NIC (`ibv_devinfo` active_mtu) |
| Overlays (VXLAN/Geneve) | underlay − 50 (8950/9000 or 1450/1500) | Chapter 2.17 |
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

TCP MSS comes from the interface MTU (1460 or 8960 here). UDP applications may fragment, which you should avoid. PMTUD depends on ICMP (chapter 2.7). Offloads (TSO, GSO, GRO) let the stack handle 64 KB super-packets, so a captured packet can be larger than the MTU. For storage and RoCE 9000 is usual: set it and verify every hop with `tracepath` before relying on it.

### 5. The packet path and where to tune it

![Linux packet path and TCP/IP stack tuning](/img/linux-prelims/67f-packet-path-stack-tuning.jpg)

*Figure: The packet path, stack tuning, a safe tuning method and scenarios.*

A packet crosses many queues and cores between wire and application, and any stage can cap a flow. The figure shows the receive path from the top (the transmit path follows the dotted arrow at the bottom). Walk it from the wire inward and ask at each stage whether it is the narrow point.

#### 5.1 Know the limits first (static tuning)

Record what the machine can do before changing anything: NIC model, firmware and driver, link speed and FEC, PCIe generation and width, CPU model, cores per NUMA node, SMT, kernel version, ring sizes, coalescing, offloads, queues, IRQ distribution, firewall rules, MTU, congestion control, workload. Find the NIC's NUMA node with `cat /sys/class/net/eth0/device/numa_node`, its PCIe link with `lspci -vv -s <bus> | grep -E 'LnkSta|LnkCap'`, and GPU affinity with `nvidia-smi topo -m`. A PCIe Gen4 x16 slot offers about 252 Gb/s usable, so it caps a 400G NIC. A NIC on a remote NUMA node adds latency and halves bandwidth, since traffic crosses the inter-socket link.

#### 5.2 Rings, interrupts and coalescing

The ring is the waiting room between NIC and kernel, and its size is the number of seats. Coalescing decides how long the NIC waits before interrupting the CPU.

```bash
ethtool -g eth0                        # ring sizes: RX/TX current and pre-set maximums
sudo ethtool -G eth0 rx 4096 tx 4096   # bigger rings absorb microbursts (costs memory and latency under overload)
ethtool -c eth0 ; sudo ethtool -C eth0 adaptive-rx on adaptive-tx on      # or fixed: rx-usecs 50 rx-frames 20
```

Bigger rings reduce `rx_missed` and `rx_out_of_buffer` drops when the CPU cannot poll fast enough, but do not fix a permanently overloaded CPU. Coalescing batches packets per interrupt, lowering CPU use and raising throughput at the cost of latency. Storage and throughput NICs suit adaptive or moderate coalescing. Latency-critical NICs (kernel-path MPI or NCCL sockets, trading) need minimal or none. RDMA NICs bypass this entirely. Verify with `/proc/interrupts` rates and `sar -I`.

#### 5.3 Queues, RSS, RPS, RFS, XPS

One core cannot process 100 Gb/s. Traffic must spread across queues and cores while each flow stays on one core, so packets keep their order and stay in cache.

**RSS** (hardware): the NIC hashes packet fields with Toeplitz over IPs and ports to pick one of N receive queues, each with its own interrupt. `ethtool -l eth0` shows channels, `sudo ethtool -L eth0 combined 32` sets them, `ethtool -x eth0` shows the indirection table and hash key, `sudo ethtool -X eth0 equal 32` spreads the table evenly, `ethtool -N eth0 rx-flow-hash tcp4 sdfn` sets hash fields. Match the queue count to the cores on the NIC's NUMA node. Overlay traffic such as VXLAN hashes only on the outer headers unless the NIC supports inner-header RSS.

Each queue's IRQ should run on a core local to the NIC. Inspect with `grep eth0 /proc/interrupts` and `cat /proc/irq/<n>/smp_affinity_list`, pin with `echo <cpu> | sudo tee /proc/irq/<n>/smp_affinity_list` (or vendor scripts `set_irq_affinity_bynode.sh <node> eth0`, `mlnx_affinity`). When pinning manually, stop `irqbalance` or exclude the NIC, and align IRQs with the application so the consuming thread runs on the same NUMA node or cache domain.

**RPS** (software): spreads packet processing to other CPUs after the interrupt, helping when the NIC has too few queues (`echo ffff > /sys/class/net/eth0/queues/rx-0/rps_cpus`, `net.core.rps_sock_flow_entries`). **RFS** steers packets to the CPU where the consuming thread runs (`rps_flow_cnt`), and **aRFS** does it in hardware. Both help on virtual and single-queue NICs. **XPS** maps CPUs to TX queues (`/sys/class/net/eth0/queues/tx-0/xps_cpus`), avoiding lock contention and cross-NUMA transmits.

Check the result with `mpstat -P ALL 1` (`%soft` and `%irq` spread, or one core at 100%?), `perf top`, per-CPU NET_RX in `/proc/softirqs`, per-queue balance (`ethtool -S eth0 | grep -E 'rx_queue_.*_packets'`), and `/proc/net/softnet_stat`. On modern NICs let RSS do the spreading and use RPS only when a device has too few queues.

#### 5.4 Offloads

Offloads move per-packet work from CPU to NIC. They save CPU, but some break routers and bridges.

| Offload | What | Notes |
|---|---|---|
| **Checksum offload** (rx/tx) | NIC computes/validates L4 checksums | Capture on the sender shows "bad cksum" (benign) |
| **TSO / GSO** | Send 64 KB buffers; NIC (TSO) or kernel late (GSO) segments into MTU-sized frames | Big CPU saver; enable |
| **GRO** | Merge received packets of a flow into larger skbs before the stack | Big CPU saver; may hurt forwarding/bridges/latency; disable on routers/VXLAN gateways case by case |
| **LRO** | Hardware merge on receive | Breaks forwarding (headers lost); avoid on routers/bridges/hypervisors |
| **Tunnel segmentation**, VLAN offload | Offload for VXLAN/Geneve and VLAN tags | Check with `ethtool -k` |
| **Scatter-gather, TX checksum, rxhash** | Zero-copy-ish transmit; hardware hash | Keep on |
| **Flow control (802.3x pause)** | Link-level pause | Usually off in modern DCs; PFC instead (chapter 2.19) |
| **TLS/IPsec/MACsec offload** | NIC encrypts | Reduces CPU for encrypted traffic (kTLS, ESP) |

```bash
ethtool -k eth0 | egrep 'rx-checksumming|tx-checksumming|scatter-gather|tcp-segmentation|generic-segmentation|generic-receive|large-receive|rx-vlan|tx-udp_tnl|hw-tc-offload'
sudo ethtool -K eth0 tso on gso on gro on lro off
```

### 6. TCP/IP stack tuning

Most TCP defaults are sane because the stack autotunes buffers, so measure first and change a setting only when a number tells you to. Tune for your bandwidth-delay product (BDP = speed × RTT, the data that fits on the wire; buffers must be at least that large to keep a fast long path full), connection rates and memory. Mechanisms are in chapter 2.6. Treat every value as a starting point and validate it on your own traffic.

| Goal | Settings (starting points; validate) |
|---|---|
| Long-fat-pipe throughput | `net.core.rmem_max/wmem_max=134217728`, `tcp_rmem="4096 131072 134217728"`, `tcp_wmem="4096 65536 134217728"`, `tcp_window_scaling=1`, `tcp_sack=1`, `tcp_timestamps=1`, `tcp_moderate_rcvbuf=1` |
| Short-RTT DC 100G | Buffers 16 to 64 MB max; keep defaults for min/default; avoid huge defaults |
| Congestion control + pacing | `net.core.default_qdisc=fq`, `tcp_congestion_control=bbr` (WAN/edge) or `cubic`, DCTCP+ECN in controlled fabrics (`tcp_ecn=1`) |
| Accept bursts | `somaxconn=4096..65535`, `tcp_max_syn_backlog=8192`, application backlog, `tcp_syncookies=1` |
| Many outbound connections / NCCL bootstrap | `ip_local_port_range="10240 65535"` (or a dedicated range such as `"50000 51000"` paired with `NCCL_SOCKET_IFNAME` and `MASTER_PORT` to prevent port exhaustion during NCCL out-of-band bootstrap; `NCCL_NSOCKS_PERTHREAD` × `NCCL_SOCKET_NTHREADS` cannot exceed `64` sockets per communicator), `tcp_tw_reuse=1`, connection pooling, spread over destination addresses |
| Idle connection hygiene | `tcp_keepalive_time/intvl/probes` (e.g. 300/30/5), `tcp_slow_start_after_idle=0` for persistent bursty connections |
| Fail-fast clients | `tcp_syn_retries=2..3`, `tcp_retries2` lower (e.g. 8), `TCP_USER_TIMEOUT` per socket |
| PMTUD black holes | `tcp_mtu_probing=1` |
| Low latency | `tcp_notsent_lowat=131072`, `TCP_NODELAY`, busy poll |
| UDP receivers (StatsD, syslog, telemetry) | larger `rmem_max`, `SO_RCVBUF`, `netdev_max_backlog`, `udp_mem`; watch `UdpRcvbufErrors` |
| Conntrack | `nf_conntrack_max`, hashsize, timeouts (chapter 2.23) |
| Forwarding / multi-homing | `ip_forward=1` (only where needed), `rp_filter=2`, `arp_ignore=1`, `arp_announce=2`, `accept_redirects=0` |
| File descriptors | `fs.file-max`, `ulimit -n` (LimitNOFILE) |

An example AI-node baseline (a starting point only, validate each line):

```ini
# /etc/sysctl.d/99-ai-node-network.conf
net.core.default_qdisc = fq
net.ipv4.tcp_congestion_control = bbr          # use cubic inside the DC if BBR shows unfairness or retransmit issues
net.core.rmem_max = 134217728
net.core.wmem_max = 134217728
net.ipv4.tcp_rmem = 4096 131072 134217728
net.ipv4.tcp_wmem = 4096 65536 134217728
net.core.netdev_max_backlog = 10000
net.core.netdev_budget = 600
net.core.somaxconn = 4096
net.ipv4.tcp_max_syn_backlog = 8192
net.ipv4.tcp_syncookies = 1
net.ipv4.ip_local_port_range = 10240 65535
net.ipv4.tcp_tw_reuse = 1
net.ipv4.tcp_slow_start_after_idle = 0
net.ipv4.tcp_mtu_probing = 1
net.ipv4.conf.all.rp_filter = 2
net.ipv4.conf.default.rp_filter = 2
net.netfilter.nf_conntrack_max = 2097152         # only if nf_conntrack is loaded
net.netfilter.nf_conntrack_tcp_timeout_established = 3600
```

A large streaming operator's published production set was only fourteen settings (`default_qdisc=fq`, `netdev_max_backlog=5000`, `rmem_max/wmem_max=16 MB`, `somaxconn=1024`, `tcp_congestion_control=bbr`, `tcp_slow_start_after_idle=0`, `tcp_tw_reuse=1`, and a few more), and some values were being revised after regression testing. The lesson: small, evidence-based sets beat 200-line cargo-cult files.

#### Socket options (per application)

Applications should set socket options on purpose rather than rely on system-wide changes. Setting `SO_RCVBUF` or `SO_SNDBUF` turns off autotuning, so avoid it. Others: `TCP_NODELAY`, `TCP_CORK`/`MSG_MORE`, `TCP_QUICKACK`, `SO_KEEPALIVE` with `TCP_KEEPIDLE/INTVL/CNT`, `TCP_USER_TIMEOUT`, `TCP_CONGESTION` (per-socket algorithm), `SO_REUSEPORT` (several listeners with kernel load balancing), `SO_BUSY_POLL`, `SO_MAX_PACING_RATE`, `SO_INCOMING_CPU`. `MSG_ZEROCOPY` and `sendfile()`/`splice()` avoid user-space copies: a static file is DMAed from the page cache to the NIC with no CPU copy. Set options only where a measurement justifies them.

### 8. A safe tuning method

Without a method, tuning becomes a pile of settings nobody can explain, and the next kernel upgrade quietly undoes half of them.

1. Define the goal and metric first (8×400G all-reduce bandwidth ≥ 90% of line rate, p99 RPC latency, zero drops at p99 load).
2. Take a baseline with representative tests (`iperf3 -P 16`, `nccl-tests`, `ib_write_bw`, an application benchmark) and record the configuration: `ethtool -k/-g/-c/-l`, a sysctl dump, IRQ map, CPU and NUMA layout, versions.
3. Find the bottleneck with the USE method and counters (chapter 2.22): link speed, PCIe, NIC drops, softirq CPU, socket buffers, application CPU.
4. Change one thing, re-measure with the same test, keep or revert, record the delta.
5. Prefer structural fixes over sysctl lore: NUMA alignment, more queues, correct MTU, removing conntrack, bypassing the stack.
6. Roll out through configuration management with canaries and persistent files (`/etc/sysctl.d`, udev rules, systemd units for ethtool and IRQ settings), plus an audit script comparing actual to intended values (chapter 1.28).
7. Re-validate after a kernel, driver, firmware or workload change.

To persist ethtool and IRQ settings, use a systemd unit, udev rule, NetworkManager dispatcher, or networkd `[Link]` section, for example `/etc/systemd/network/10-eth0.link` with `[Link] RxBufferSize=4096 TxBufferSize=4096 GenericReceiveOffload=yes`, or a oneshot unit after `network-online.target`.

### 9. Scenarios

Read the symptom, guess the cause, then read on.

1. **One transfer reaches only 25 Gb/s on a 100G link.** Try `iperf3 -P 8`, since one TCP flow is bounded by one core and by window and RTT. Check softirq on one core (`mpstat`), RSS collisions, GRO off, buffers too small for the RTT, MTU 1500 instead of 9000, PCIe slot width, NUMA mismatch. Fix: parallel streams, more queues with correct IRQ pinning, jumbo frames, buffers sized to the BDP, the local NUMA node.
2. **Packets dropped before `tcpdump` sees them.** Check `ethtool -S`: `rx_missed` or `rx_out_of_buffer` means the ring overflowed. Increase rings, add queues, fix IRQ pinning, shed per-packet overhead.
3. **One core in softirq because of a veth pair or single-queue virtual NIC.** Use RPS/RFS, multiqueue virtio (`ethtool -L`), or host networking and SR-IOV for hot pods.
4. **Replies leave on the wrong NIC.** Policy routing (section 1).
5. **Jumbo works for some traffic, not all.** One hop still runs 1500 and `ping -M do -s 8972` fails. Fix the MTU consistently, clamp MSS, permit ICMP.
6. **Outbound connections fail at high rates, or NCCL bootstrap stalls.** Likely a narrow ephemeral port range: check `net.ipv4.ip_local_port_range` (for example `"50000 51000"` or `"10240 65535"`). Set an explicit `MASTER_PORT` and `NCCL_SOCKET_IFNAME=ib0` so bootstrap does not land on `eth0`, `docker0` or `lo`. Other causes: `TIME_WAIT`, SNAT exhaustion, full conntrack. Fix with pooling, `tcp_tw_reuse`, more source IPs.
7. **UDP telemetry (StatsD, syslog) loses data.** Watch `UdpRcvbufErrors`. Raise `rmem_max`, set `SO_RCVBUF`, scale receivers with `SO_REUSEPORT`, check `netdev_max_backlog`.
8. **Latency spikes from idle to burst.** Look at coalescing and C-states: lower coalescing, `tuned network-latency`, busy polling, pinned cores.
9. **BGP sessions to two ToRs reorder packets when paths differ.** Use consistent hashing, avoid per-packet balancing.
10. **A bond is up but throughput is low.** One flow is pinned to one member, perhaps with hash policy `layer2`. Use `layer3+4` or a multi-flow test.

### 11. Common mistakes

- Pasting a 100-line sysctl file for "AI/HPC tuning" without measuring it. Setting `SO_RCVBUF` explicitly also kills autotuning.
- Setting the MTU on hosts but not on every switch port, bond, VLAN or overlay.
- Pinning IRQs to the wrong NUMA node, or leaving `irqbalance` to undo the pinning.
- Enabling LRO on a router, bridge or hypervisor, or disabling GRO/TSO globally to "fix" captures.
- Changing congestion control to fix a 25G flow when the real issue is single-core softirq.
- Forgetting persistence, so ethtool and IRQ settings vanish at reboot or driver reload.
- Strict `rp_filter` on multi-homed hosts, or skipping source-based routing.
- Benchmarking with one flow or on loopback, then extrapolating.
- Ignoring the PCIe and NUMA topology of the NIC and GPU.

### 12. Interview angles

- A multi-homed server answers on the wrong interface. Why, and how do you fix it?
- How do `ip rule`, routing tables, VRFs and namespaces differ?
- Walk through the receive path of a packet from wire to application. Where can drops occur?
- How do RSS, IRQ affinity, RPS and RFS differ?
- What are TSO, GSO, GRO and LRO, and when should you disable them?
- A single TCP stream reaches only 25 Gb/s on a 100G NIC. What do you check?
- How would you tune for long-distance bulk transfers, and for low-latency RPC?
- Why shouldn't you bond RDMA compute NICs?
- What are XDP, AF_XDP, DPDK and SR-IOV, and when would you use each?
- How do you make tuning changes safe and repeatable? (The seven-step method in section 8.)

### Checkpoint questions (20)

<details>
<summary>1. How does policy-based routing (`ip rule`) extend standard destination-based routing, and what are the three default rules?</summary>

Normally the kernel looks up the destination in a routing table. With policy routing it first walks the `ip rule` list from the lowest priority number. A rule can match source IP (`from`), destination (`to`), incoming (`iif`) or outgoing (`oif`) interface, `tos`/`DSCP`, `fwmark`, `uidrange`, IP protocol and L4 ports, and the matching rule picks which table to query. The three built-in rules:

- Priority `0`: `from all lookup local` (table `255`, local IPs and broadcast)
- Priority `32766`: `from all lookup main` (table `254`)
- Priority `32767`: `from all lookup default` (table `253`)
</details>

<details>
<summary>2. Walk through the exact commands to fix reply-on-wrong-NIC asymmetric routing for a secondary storage interface `eth1` (`192.168.1.5/24`, gateway `192.168.1.1`).</summary>

Name a table: `echo "200 storage" | sudo tee -a /etc/iproute2/rt_tables`. Add the connected route and default gateway to it:

`sudo ip route add 192.168.1.0/24 dev eth1 src 192.168.1.5 table storage`

`sudo ip route add default via 192.168.1.1 dev eth1 table storage`

Add the source-based rule: `sudo ip rule add from 192.168.1.5/32 lookup storage priority 1000`. Then set `rp_filter = 2` (loose), `arp_ignore = 1`, `arp_announce = 2`, and verify with `ip route get 10.50.0.9 from 192.168.1.5 iif lo`.
</details>

<details>
<summary>3. Why must an `nftables` chain that sets a packet mark (`meta mark set 0x64`) for policy routing on locally generated packets use `type route hook output` instead of `type filter hook output`?</summary>

For locally generated packets the kernel does the first routing lookup before the `output` hook runs. A `type filter hook output` chain does not re-run the lookup when `meta mark` changes. A chain declared `type route hook output priority mangle` makes the kernel re-run the FIB and `ip rule` lookup whenever the mark or IP header changes in `output`.
</details>

<details>
<summary>4. How does a Linux `VRF` device (`ip link add vrf-blue type vrf table 10`) differ from a Linux Network Namespace (`ip netns`)?</summary>

A network namespace virtualizes the entire network stack: interfaces, loopback, routing tables, `ip rule`s, nftables, conntrack and all port bindings. That isolates processes cleanly, which suits containers. A VRF is a lightweight netdev bound to one routing table (`table 10`). Interfaces enslaved to it (`ip link set eth2 master vrf-blue`) use that table for L3 routing but share the host's process space, filesystem and socket table. Run a process in a VRF with `sudo ip vrf exec vrf-blue <cmd>`. One daemon can accept connections across all VRFs with `net.ipv4.tcp_l3mdev_accept = 1`.
</details>

<details>
<summary>5. What are the typical `MTU` settings across the networks of an AI cluster, and why is RoCEv2's RDMA MTU `4096` when the Ethernet interface MTU is `9000`?</summary>

- Management and Internet: `1500`.
- Storage (`NFS`, `Lustre`, `NVMe/TCP`): `9000`.
- VXLAN and Geneve overlays: `underlay_mtu - 50` (`8950` for a 9000 underlay, `1450` for 1500).
- RoCEv2 compute fabric: Ethernet `MTU = 9000`, RDMA `active_mtu = 4096` (read with `ibv_devinfo`).

InfiniBand defines power-of-two payload MTUs (`256` to `4096`). A `4096`-byte RDMA payload plus the RoCEv2 `BTH` and `ICRC` fields and UDP, IP and Ethernet headers fits inside a `9000`-byte jumbo frame, with room to traverse tunnels without fragmentation.
</details>

<details>
<summary>6. Trace the 8 stages of the Linux kernel Receive (`RX`) path from the physical wire to the user-space application.</summary>

1. Wire to NIC PHY/MAC: FCS CRC check, Toeplitz **RSS hash**, one of `N` hardware RX queues selected.
2. DMA to host RAM: the frame goes into a pre-allocated descriptor in that queue's **RX ring**.
3. Hard IRQ (`MSI-X`): the queue's CPU is interrupted, further hard IRQs on the queue are disabled, and **NAPI** is scheduled with `napi_schedule`.
4. `NET_RX_SOFTIRQ` (`net_rx_action`): the kernel polls the driver, up to `net.core.netdev_budget` packets.
5. `XDP` hook (optional): an eBPF program runs in the driver before an `sk_buff` is allocated.
6. `sk_buff` allocation, `GRO`, `RPS`/`RFS`: build the `sk_buff`, merge same-flow segments, optionally steer to another CPU.
7. `tc ingress`, `netfilter prerouting`, routing, `netfilter input`, TCP/UDP handler: validate headers and state, send ACKs, queue data in the **socket receive buffer**.
8. Application wakeup (`epoll`) and `copy_to_user()`.
</details>

<details>
<summary>7. What is the trade-off when increasing NIC Ring Buffer sizes (`ethtool -G`) and Interrupt Coalescing (`ethtool -C`)?</summary>

Larger rings (`ethtool -G eth0 rx 4096 tx 4096`) absorb sub-millisecond microbursts and avoid `rx_missed_errors` and `rx_no_buffer` drops while the CPU is briefly busy. The cost is more memory and slightly higher worst-case queueing latency under sustained overload.

Interrupt coalescing (`adaptive-rx on`, or `rx-usecs 50 rx-frames 20`) batches several packets into one interrupt, reducing CPU overhead and raising bulk throughput at a few microseconds of added latency per packet. Use adaptive coalescing on bulk storage and front-end NICs and minimal coalescing on latency-critical sockets.
</details>

<details>
<summary>8. Compare `RSS`, `RPS`, `RFS` (`aRFS`), and `XPS`.</summary>

- RSS (hardware): the NIC hashes the 4-tuple (Toeplitz) into one of `N` RX queues, each with its own DMA ring and MSI-X interrupt (`ethtool -l`/`-L`).
- RPS (software): the kernel hashes packets after the driver interrupt, spreading `sk_buff` processing across CPUs. Use it with a NIC that has only one RX queue.
- RFS and aRFS (hardware-accelerated): steer a flow to the CPU core where the application thread calling `recv()` runs, maximizing L1/L2/L3 cache hits.
- XPS: maps each CPU core to a dedicated TX queue (`/sys/class/net/<dev>/queues/tx-*/xps_cpus`), removing cross-core TX lock contention and cross-NUMA DMA reads.
</details>

<details>
<summary>9. Why must a high-speed NIC's `RSS` queues and `IRQ` affinities be pinned strictly to its local `NUMA` node, and how do you check it?</summary>

Each PCIe root complex is wired to one CPU socket, its NUMA node. Check with `cat /sys/class/net/eth0/device/numa_node` and `nvidia-smi topo -m`. If a NIC on node 1 interrupts or DMAs to cores on node 0, every descriptor, `sk_buff` and payload copy crosses the inter-socket link (UPI or Infinity Fabric), adding latency, wasting interconnect bandwidth and polluting remote caches. Stop `irqbalance` (or set `IRQBALANCE_BANNED_CPUS`), set the RSS queue count (`ethtool -L`) to the local node's core count, and pin `/proc/irq/<n>/smp_affinity_list` to local CPUs.
</details>

<details>
<summary>10. Compare `TSO`, `GSO`, `GRO`, and `LRO`, and explain why `LRO` must be disabled on routers, bridges, and hypervisors.</summary>

- TSO: the kernel hands a `64 KiB` TCP buffer to the NIC, which slices it into `1460` or `8960`-byte MSS frames.
- GSO: a software fallback that delays segmentation until right before the driver.
- GRO: lossless receive coalescing (software or hardware) merging consecutive segments of one flow into one `64 KiB` `sk_buff`, keeping enough header metadata to re-segment cleanly when forwarded.
- LRO: older hardware receive coalescing that lossily merges headers into one giant packet. On a router, bridge or hypervisor the forwarded packets lose their original headers and state, breaking TCP and forwarding. Disable with `sudo ethtool -K eth0 lro off`.
</details>

<details>
<summary>11. What do `net.core.netdev_budget`, `netdev_budget_usecs`, and `netdev_max_backlog` tune?</summary>

- `netdev_budget` (default `300`, often `600`) and `netdev_budget_usecs` (default `2000` µs): how many packets and how many microseconds one `NET_RX_SOFTIRQ` NAPI poll may process before yielding. Raising them fixes a rising `time_squeeze` (column 3 of `/proc/net/softnet_stat`).
- `netdev_max_backlog` (default `1000`, often `5000` to `10000`): the per-CPU software input queue used by RPS and loopback. Raising it fixes a rising `dropped` count (column 2).
</details>

<details>
<summary>12. How do you size `net.core.rmem_max`/`wmem_max` and `net.ipv4.tcp_rmem`/`tcp_wmem`, and why did the streaming operator in Systems Performance chapter 10 use `16 MB` instead of `128 MB`?</summary>

`tcp_rmem` and `tcp_wmem` take `"min default max"`. The `max` value, and `rmem_max`/`wmem_max`, should be at least 1 to 2 times the BDP (BW × RTT) of your longest path: `128 MiB` (`134,217,728`) for 10 to 25 Gb/s cross-continent WAN, `16` to `64 MiB` for intra-DC 100G. The streaming operator capped them at `16 MiB` because each server handled tens of thousands of concurrent connections, and oversized buffers across thousands of sockets risk exhausting RAM under attack or a slow-reader stall.
</details>

<details>
<summary>13. What TCP port exhaustion and socket-limit issues occur during `NCCL` bootstrap and socket-transport runs, and how do you fix them (AI Systems Performance Engineering, chapter 4)?</summary>

(1) In multi-node NCCL out-of-band TCP bootstrap, ranks open a burst of connections to exchange RDMA queue-pair and ring metadata. If `net.ipv4.ip_local_port_range` is too narrow, or ports linger in `TIME_WAIT`, the bootstrap hangs or fails with `Cannot assign requested address`. Configure a dedicated wide range (`"50000 51000"` or `"10240 65535"` with `tcp_tw_reuse = 1`), set `MASTER_PORT`, and set `NCCL_SOCKET_IFNAME=ib0`, never `lo` or `docker0`.

(2) For NCCL over IP sockets, NCCL enforces a ceiling of `64` sockets per communicator: `NCCL_NSOCKS_PERTHREAD * NCCL_SOCKET_NTHREADS <= 64` (`4 * 8 = 32` passes).
</details>

<details>
<summary>14. How do `sendfile()` and `MSG_ZEROCOPY` reduce CPU usage during high-bandwidth data transfers?</summary>

`read(file_fd, buf)` then `write(sock_fd, buf)` copies data twice (page cache to user buffer to socket buffer) with four user-kernel context switches. `sendfile()` (and `splice()`) moves data from the page cache to the socket in one syscall, and the NIC DMAs straight from the page cache, so the CPU makes zero copies. `MSG_ZEROCOPY` on `sendmsg()` pins user-space pages and DMAs directly from user memory, worthwhile for payloads of `10 KB` or more.
</details>

<details>
<summary>15. Compare `XDP`, `AF_XDP`, `SR-IOV`, `DPDK`, and `RDMA` (`RoCEv2` / `InfiniBand`).</summary>

- XDP: an eBPF program in the NIC driver before `sk_buff` allocation (`XDP_DROP`, `XDP_TX`, `XDP_REDIRECT`, `XDP_PASS`). Suits DDoS dropping above `10 Mpps` per core and L4 load balancing (`Katran`), while the Linux stack handles normal traffic.
- AF_XDP: redirects selected frames from XDP into a zero-copy user-space ring (`UMEM`) without taking over the whole NIC.
- SR-IOV: splits one PCIe NIC (`PF`) into hardware Virtual Functions (`VF`s) passed directly into pods or VMs (`sriov_numvfs`), bypassing the host bridge and veth tax.
- DPDK: unbinds the NIC from the kernel and runs a user-space poll-mode driver (`PMD`) spinning at 100% CPU on dedicated cores.
- RDMA (RoCEv2 or InfiniBand): offloads the whole transport (Queue Pairs) into the NIC ASIC, DMAing to and from GPU HBM (GPUDirect RDMA) at `1–3 µs` latency and about 0% CPU.
</details>

<details>
<summary>16. Why can a container `veth` pair become a throughput bottleneck on a `100G` node, and what are the four alternatives?</summary>

Each packet through a `veth` pair and software bridge triggers a softirq transition (`NET_RX_SOFTIRQ`) and crosses the `tc` and netfilter hooks twice (pod namespace and host). That pins a single high-rate flow to one core, limiting each flow to about `15` to `25 Gb/s`. Alternatives: (1) `hostNetwork: true`; (2) Cilium eBPF host routing with `bpf_redirect_peer` to bypass the host stack between the `veth` ends; (3) `ipvlan` or `macvlan`; (4) `SR-IOV` or `RDMA` VF attachment through Multus.
</details>

<details>
<summary>17. Why does a single TCP stream (`iperf3 -c host`) often plateau at `15` to `30 Gb/s` on a `100 Gb/s` or `400 Gb/s` NIC even when the network path is idle?</summary>

All packets of one TCP 4-tuple hash to one RSS queue and one CPU core, which handles both the kernel softirq work and the single-threaded user-space loop. `mpstat -P ALL 1` shows one core at 100% (`%soft` plus `%usr`/`%sys`) while 63 others sit idle. To improve a single stream: jumbo MTU (`9000`), `TSO` and `GRO`, NUMA-local pinning (`numactl`), larger socket buffers. To use the link fully, run parallel streams (`iperf3 -P 8` or `-P 16`) to exercise multiple RSS queues and cores.
</details>

<details>
<summary>18. How do you tune a Linux host specifically for ultra-low-latency RPCs versus bulk throughput?</summary>

- Ultra-low latency: `tuned-adm profile network-latency`, disable deep C-states (`intel_idle.max_cstate=1`, governor `performance`), disable or lower NIC interrupt coalescing (`ethtool -C rx-usecs 0`), enable busy polling (`net.core.busy_poll = 50`, `busy_read = 50`), set `TCP_NODELAY`, cap sender bufferbloat with `net.ipv4.tcp_notsent_lowat = 131072`.
- Bulk throughput: `MTU = 9000`, `TSO`/`GSO`/`GRO` with adaptive coalescing, `rmem_max`/`wmem_max` at least `2 * BDP`, `fq` with `bbr` for WAN or `cubic`/`dctcp` in the data center.
</details>

<details>
<summary>19. How do you persist `ethtool` ring, queue, and offload settings across reboots on modern Linux servers?</summary>

`ethtool -G`, `-L` and `-K` are volatile and reset on reboot or driver reload. Persist them declaratively with a `systemd-networkd` `.link` file (`/etc/systemd/network/10-<ifname>.link`: `[Link] RxBufferSize=4096 TxBufferSize=4096 CombinedChannels=32 GenericReceiveOffload=yes LargeReceiveOffload=no`), a NetworkManager dispatcher script in `/etc/NetworkManager/dispatcher.d/`, or a systemd oneshot service `After=network-online.target`. Manage with Ansible and verify with a boot audit check.
</details>

<details>
<summary>20. Summarize the 7-step Safe Network Tuning Methodology.</summary>

(1) Define a quantitative target (`nccl-tests` algbw/busbw, `iperf3` goodput, p99 RPC latency).
(2) Record the complete baseline: hardware and NUMA topology, driver and firmware versions, `ethtool`, `sysctl`, counters, benchmark score.
(3) Locate the bottleneck with the USE method: link speed, PCIe gen and width, NIC `rx_missed`, `softnet_stat`, `ss -ti` limiter, CPU core.
(4) Change ONE parameter at a time and re-measure with the identical test.
(5) Keep only changes with a measurable improvement and revert the no-ops.
(6) Prefer structural fixes (NUMA alignment, MTU 9000, RSS queues, removing `conntrack`) over cargo-cult `sysctl` lists.
(7) Persist in version control under configuration management, with automated drift checks.
</details>

## 2.25 Linux networking IV: namespaces, veth, bridges and container networking

### 1. Network namespaces

![Container networking: namespaces, veth, bridges, CNI and Kubernetes pods](/img/linux-prelims/67g-container-networking.jpg)

*Figure: Network namespaces, building container networking by hand, CNI and Kubernetes pod networking.*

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

#### Interfaces across namespaces

A physical NIC lives in exactly one namespace. A virtual interface can be moved with `ip link set X netns Y`. Namespaces are connected with virtual devices:

| Device | What it is |
|---|---|
| **veth pair** | Two linked virtual NICs: what goes in one end comes out the other, even across namespaces (a virtual patch cable) |
| **bridge** | Software L2 switch joining several interfaces (veths, physical NICs, VXLAN devices) |
| **macvlan** | Sub-interface of a parent NIC with its own MAC; the container appears as a separate host on the parent's LAN |
| **ipvlan** | Sub-interface sharing the parent's MAC with its own IP (L2 or L3 mode); good when switches limit MACs per port |
| **dummy / tun / tap / wireguard / vxlan / vrf** | Special devices for VPNs, overlays, VMs, routing isolation |
| **SR-IOV VF** | Hardware virtual function placed directly into a namespace |

When a container misbehaves, find its namespace before running any network command, because host tools only see the host's stack.

### 2. Building container networking by hand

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

**Container A to B on the same bridge:** A's own stack routes the packet (same subnet) and ARP finds B. It leaves A's `eth0` (the veth peer), enters the host-side veth, the bridge learns the MAC and forwards to B's veth and `eth0`. Netfilter sees bridged traffic only with `br_netfilter` and `net.bridge.bridge-nf-call-iptables=1`, which Kubernetes requires so kube-proxy rules apply to pod-to-pod traffic through bridges.

**A to the internet:** A's default route points at the bridge IP, the packet enters the host IP stack, passes FORWARD and POSTROUTING masquerade, and leaves with the host's address. Return traffic is un-NATed by conntrack and delivered back through the bridge. The outside world only talks to the host.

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

#### Kubernetes network model

Each pod gets its own IP. All pods communicate with all other pods without NAT, including across nodes. Agents on a node (kubelet) can reach every pod on that node. A pod sees its own IP the same way others do. The CNI satisfies this with an overlay (VXLAN, Geneve, IPIP), routing (BGP or host routes), or cloud-native pod IPs from the VPC.

#### Common CNI implementations

| CNI | Data path | Notes |
|---|---|---|
| **Flannel** | Simple L3 overlay (VXLAN default; host-gw routed mode) | Minimal; no NetworkPolicy by itself |
| **Calico** | Routed (BGP via BIRD/Felix), optional IPIP/VXLAN overlay, eBPF dataplane; iptables/ipsets policy | Strong NetworkPolicy; no overlay needed with BGP; integrates with fabric BGP (chapter 2.16) |
| **Cilium** | eBPF datapath replacing kube-proxy/iptables, identity-based policy L3-L7, VXLAN/Geneve or native routing, Hubble observability, BGP control plane | High performance; needs modern kernels |
| **AWS VPC CNI / GKE native / Azure CNI** | Pod IPs are VPC/subnet addresses (ENIs, alias IPs) | No overlay; routable pod IPs; IP exhaustion and per-node ENI limits |
| **Antrea** | Open vSwitch-based, Geneve/VXLAN, policy | OVS offload options |
| **Multus** | **Meta-plugin** attaching multiple CNI interfaces to a pod (`NetworkAttachmentDefinition` CRDs) | Required for secondary RDMA/SR-IOV interfaces |
| **SR-IOV CNI + device plugin**, **macvlan/ipvlan/host-device CNI** | Moves a VF/NIC into the pod's namespace | RDMA/GPUDirect data plane for AI |

### 5. Kubernetes pod networking walkthrough

The question in each case is what the packet looks like on every wire it crosses.

**Same node, bridge-based CNI (bridge, Flannel host-gw).** Pod A sends out its `eth0` (a veth) to the host-side `vethXXX` on bridge `cni0`, then to pod B's veth. The node's pod CIDR (e.g. 10.244.1.0/24) is local, and the bridge IP is the gateway. **Routed CNIs** differ: Calico gives each pod a /32 host route (`10.244.1.5 dev caliXXXX scope link`), and proxy ARP answers the pod's ARP for its default gateway 169.254.1.1. Same-node traffic goes pod, veth, host routing, veth, pod, with no bridge.

**Different nodes.** With an overlay (VXLAN, IPIP, Geneve), pod A (10.244.1.5) sends to the host, where the route says 10.244.2.0/24 goes via the tunnel device (`flannel.1`, `tunl0`, `vxlan.calico`). The packet is encapsulated (UDP or IP-in-IP) to node 2's IP, decapsulated there and delivered to pod B (10.244.2.7). Costs: MTU, CPU, and pod IPs the fabric cannot see. Debug with `ip route | grep 10.244`, `bridge fdb show dev flannel.1`, and `tcpdump -ni eth0 udp port 8472` (Flannel or Cilium VXLAN; use `4789` for the standard VXLAN port).

Routed setups skip encapsulation: node 1 holds `10.244.2.0/24 via <node2 IP>`, installed by static config, BIRD or the CNI daemon. This needs L2 adjacency for host-gw or a fabric learning pod prefixes over BGP. It gives the best performance and keeps pod IPs visible for firewalling and monitoring. In cloud-native setups pod IPs come from the VPC subnet and the fabric routes them natively.

**Pod to service and to the outside.** A `ClusterIP` is DNATed to a backend pod by kube-proxy (iptables or IPVS) or eBPF (chapters 2.20 and 2.23). Traffic to the outside is masqueraded (SNAT to the node IP) unless pod IPs are routable and `ipMasq` is off. External traffic reaches pods through NodePort, LoadBalancer or Ingress.

**Host networking, pause containers, DNS.** Pods with `hostNetwork: true` share the node's namespace, skip the CNI and use host ports, with `dnsPolicy: ClusterFirstWithHostNet`. Node agents (kube-proxy, the CNI daemon, node-exporter, the DCGM exporter) and performance-critical workloads such as NCCL over sockets run this way. Check for port conflicts before scheduling them. Every pod normally has a `pause` container that owns the namespace across container restarts. The kubelet writes `/etc/resolv.conf` pointing at CoreDNS with search domains and `ndots:5` (chapter 2.8).

### 7. Debugging container networking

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

### 9. Common mistakes

- Forgetting to bring `lo` up in a namespace, forgetting `ip_forward` or masquerade, and letting container subnets overlap with host or VPN ranges.
- Assuming bridged traffic is visible to iptables without `br_netfilter` settings.
- Using `eth0` inside GPU pods for NCCL, then wondering why traffic goes through the overlay.
- Leaving the overlay MTU unreduced, or enabling jumbo frames on only some nodes.
- Debugging with host-only tools instead of `nsenter` into the right namespace.
- Expecting macvlan containers to reach the host, or macvlan/ipvlan to work on cloud networks that filter MACs or IPs.
- Treating `NetworkPolicy` as covering SR-IOV or RDMA secondary interfaces.
- Changing CNI configuration without draining nodes, or leaving stale `/etc/cni/net.d` files from an old CNI (the lexically first file wins).

### 10. Interview angles

- "What is a network namespace? What is isolated? How do two containers on a host talk?"
- "Explain veth pairs and bridges; walk a packet from container A to the internet."
- "How does Docker publish a port? What is `docker0`?"
- "What is CNI? Describe ADD/DEL, IPAM, chained plugins. How does kubelet call it?"
- "Compare Flannel, Calico and Cilium: data path, policy, performance."
- "Pod-to-pod traffic across nodes: overlay vs routed; what changes in the fabric?"
- "How do you give a training pod RDMA NICs? What are Multus and SR-IOV for?"
- "NCCL in Kubernetes uses the wrong interface: why and how do you fix it?"
- "How would you debug a pod that cannot reach another pod?"
- "hostNetwork vs CNI: trade-offs for GPU jobs."

### Checkpoint questions (20)

<details>
<summary>1. What kernel resources are isolated inside a Linux Network Namespace (`ip netns`), and why does every Kubernetes Pod run a `pause` (sandbox) container?</summary>

A network namespace (`/proc/<pid>/ns/net`) gives its contents independent copies of: network interfaces (including its own `lo`), IPv4 and IPv6 addresses, routing tables and `ip rule`s, ARP and ND neighbor tables, `netfilter` rules and the `nf_conntrack` table, the TCP, UDP and Unix socket port space, `/proc/net/*`, and `net.*` sysctls. Kubernetes starts a small `pause` container first, whose only job is to create and hold open the Pod's namespace. Every application and sidecar container joins it (`--network container:pause`) and they reach each other over `localhost`. If an app container crashes and restarts, the Pod's IP and `veth` stay in place.
</details>

<details>
<summary>2. What is a `veth` pair, and how do you find which host-side `veth` interface corresponds to a Pod's `eth0`?</summary>

A `veth` pair is a virtual patch cable of two linked interfaces: a frame sent into one end comes out the other immediately, even across network namespaces. To map a Pod's `eth0` to its host-side `vethXXXX`, run **`sudo nsenter -t <pod_pid> -n ethtool -S eth0 | grep peer_ifindex`** (or `ip -n <ns> link show eth0` and read the `@if<N>` suffix), then match `<N>` on the host with **`ip -o link | grep "^<N>:"`**.
</details>

<details>
<summary>3. Why does Kubernetes require `net.bridge.bridge-nf-call-iptables = 1` (the `br_netfilter` module) on nodes using a bridge CNI?</summary>

A Linux L2 bridge such as `cni0` or `docker0` normally forwards frames between veth ports at Layer 2, skipping L3 `iptables` and `netfilter` hooks. Suppose Pod A reaches a Service `ClusterIP` backed by Pod B on the same node. `kube-proxy` DNATs the destination to Pod B. If B's reply were bridged at L2 it would skip `netfilter` and `conntrack`, the source would not be un-DNATed back to the ClusterIP, and A would reset the connection. `bridge-nf-call-iptables = 1` sends bridged frames through iptables and conntrack.
</details>

<details>
<summary>4. Compare a Bridge (`cni0`), a Routed `veth` (`Calico`), `macvlan`, and `ipvlan` (`L2`/`L3`) for connecting containers to the network.</summary>

- **Linux bridge (`cni0`, `docker0`)**: a virtual L2 switch joining container veths on a node subnet such as `10.244.1.0/24`.
- **Routed `veth` (Calico)**: no bridge. Each host-side `caliXXXX` veth is a point-to-point L3 link with a `/32` host route (`10.244.1.5 dev caliXXXX scope link`). The host answers the Pod's ARP for the dummy gateway `169.254.1.1` via `proxy_arp`.
- **`macvlan`**: a sub-interface of a physical NIC with its own MAC on the underlay LAN. Low overhead, no NAT, but can trip switch port-security MAC limits.
- **`ipvlan` (`l2` or `l3`)**: shares the parent's MAC while giving each container a distinct IP. In L3 mode the parent acts as a pure L3 router with no broadcast traffic.
</details>

<details>
<summary>5. Why can't a Linux host communicate directly with `macvlan` or `ipvlan` containers created on its own physical parent NIC (`eth0`), and what is the fix?</summary>

By kernel design, `macvlan` and `ipvlan` send container frames straight to the wire, below the host's `eth0` stack, and only hair-pin frames between sibling sub-interfaces. They never loop packets back up into the parent. Fix: create a `macvlan` sub-interface in the host namespace too and route the container subnet through it.
</details>

<details>
<summary>6. How do you provide a custom `/etc/resolv.conf` to an `ip netns` namespace without modifying the host's `/etc/resolv.conf`?</summary>

Create **`/etc/netns/<namespace-name>/resolv.conf`**. When you run `ip netns exec <namespace-name> <cmd>`, `iproute2` creates a private mount namespace for the command and bind-mounts that file over `/etc/resolv.conf`, leaving the host's file untouched.
</details>

<details>
<summary>7. Compare Docker's `CNM` (*Container Network Model*) with CNCF's `CNI` (*Container Network Interface*; Networking and Kubernetes, chapter 3).</summary>

- **Docker `CNM` (`libnetwork`)**: defines a **sandbox** (netns), an **endpoint** (veth or port) and a **network**, managed by the long-running `dockerd`. Modes: `bridge`, `host`, `none`, `container:<id>`, `macvlan`, Swarm `overlay`.
- **CNCF `CNI`**: a minimal, runtime-agnostic specification used by Kubernetes, containerd, CRI-O and Podman, with no required daemon. When a pod starts or stops, the runtime runs a standalone binary from **`/opt/cni/bin/`**, passing `CNI_COMMAND` (`ADD`, `DEL`, `CHECK`, `VERSION`), `CNI_NETNS`, `CNI_CONTAINERID`, `CNI_IFNAME` as environment variables, piping the network JSON from **`/etc/cni/net.d/`** on `stdin` and reading the IP and route result from `stdout`.
</details>

<details>
<summary>8. What is a CNI `IPAM` plugin, and what does a chained `.conflist` CNI configuration do?</summary>

A main interface plugin (`bridge`, `ptp`, `macvlan`, `sriov`) creates the interface and hands IP allocation to an **IPAM** sub-plugin: **`host-local`** (node-local subnet stored on disk), **`whereabouts`** (cluster-wide, CRD-based, for secondary Multus networks), **`dhcp`**, or **`static`**. A **`.conflist`** chains plugins in sequence on `ADD` and in reverse on `DEL`: `bridge` creates the veth and assigns the IP, `portmap` programs `hostPort` DNAT, `bandwidth` programs `tc` token-bucket shaping, `tuning` sets netns `sysctl`s.
</details>

<details>
<summary>9. What happens if two CNI configuration files exist in `/etc/cni/net.d/` on a Kubernetes node?</summary>

The runtime loads the **lexically first** `.conf` or `.conflist` file (`05-cilium.conflist` beats `10-flannel.conflist`). Stale files left during a CNI migration are a classic reason a node returns from reboot with the wrong CNI plugin.
</details>

<details>
<summary>10. State the three fundamental rules of the Kubernetes Network Model (Networking and Kubernetes, chapter 3; Production Kubernetes, chapter 5).</summary>

1. **Every Pod gets its own unique IP address**, shared by all containers in that Pod.
2. **Every Pod can communicate with every other Pod across all nodes without NAT.**
3. **Agents on a node, such as `kubelet`, can communicate with all Pods on that node.** A Pod also sees its own IP as the same address other Pods use to reach it.
</details>

<details>
<summary>11. Compare `Flannel`, `Calico`, `Cilium`, and `AWS VPC CNI` / `GKE Alias IPs`.</summary>

- **Flannel**: simple L3 VXLAN (UDP 8472) or `host-gw`; no `NetworkPolicy` on its own.
- **Calico**: pure L3 routed, `veth` `/32` host routes and BGP (BIRD) to top-of-rack switches, or optional IPIP/VXLAN overlay. Rich L3/L4 `NetworkPolicy` via iptables and ipset or eBPF.
- **Cilium**: eBPF-native, replacing `kube-proxy` iptables rules with eBPF maps and socket load balancing. Native routing or VXLAN/Geneve, identity-based L3/L4/L7 `NetworkPolicy` including DNS-aware rules, Hubble observability.
- **AWS VPC CNI and GKE Dataplane V2 (Alias IPs)**: first-class VPC IPs assigned to pods through ENIs or alias ranges. No overlay and natively routable, but pods consume VPC subnet IPs and can hit per-instance ENI and IP limits.
</details>

<details>
<summary>12. Why do multi-node GPU training Pods in Kubernetes need secondary networks (`Multus`), and how does the NVIDIA Network Operator wire them up?</summary>

A Pod's primary `eth0` connects to the cluster CNI, often a VXLAN overlay or shared management network lacking hardware RDMA offloads, lossless `PFC`/`ECN` and rail-aligned topology. **`Multus`** is a meta-CNI: it attaches `eth0` through the primary CNI, then reads the **`k8s.v1.cni.cncf.io/networks: rail0,rail1,...`** annotation and attaches secondary **`net1..net8`** interfaces defined by **`NetworkAttachmentDefinition`** CRDs. The **NVIDIA Network Operator** automates deployment of Multus, the `whereabouts` IPAM plugin, the **SR-IOV and RDMA Shared Device Plugin** (`rdma/hca_shared_devices_a`), and NIC drivers and OFED.
</details>

<details>
<summary>13. Why does `NCCL` inside a Kubernetes Pod sometimes fall back to the slow primary `eth0` overlay instead of the RDMA rail interfaces, and how do you prevent it?</summary>

By default `NCCL` scans the container's interfaces for its out-of-band bootstrap and socket transport and ignores only `lo` and `docker0`. The primary CNI interface is **`eth0`**, so `NCCL` may pick the overlay instead of the Multus secondary **`net1`**. Always set **`NCCL_SOCKET_IFNAME=net1`** (or `^eth0,lo,docker0`) and **`NCCL_IB_HCA=mlx5_0,mlx5_1,...`** explicitly in the Pod spec.
</details>

<details>
<summary>14. Why must a Kubernetes Pod that uses `RDMA` (`RoCEv2` or `InfiniBand`) be granted the `IPC_LOCK` Linux capability?</summary>

RDMA (`ibv_reg_mr`) pins memory pages in physical RAM so the NIC can DMA to and from them without the kernel swapping them out. Pinning above the tiny default `RLIMIT_MEMLOCK` of `64 KiB` requires **`CAP_IPC_LOCK`**: `securityContext.capabilities.add: ["IPC_LOCK"]` with `ulimit -l unlimited`. Without it `ibv_reg_mr` and `NCCL` fail immediately with `Cannot allocate memory`.
</details>

<details>
<summary>15. What are the trade-offs of running GPU training Pods with `hostNetwork: true` versus `Multus` + `SR-IOV` / `macvlan`?</summary>

- **`hostNetwork: true`** (`dnsPolicy: ClusterFirstWithHostNet`): the Pod shares the host's root namespace, seeing all host RDMA NICs with zero `veth` or overlay overhead and no Multus or SR-IOV complexity. But all Pods on the node share IP and port space (collision risk), cannot use per-Pod `NetworkPolicy`, and can see host sockets.
- **`Multus` + `SR-IOV` / `macvlan`**: each Pod gets its own namespace, a dedicated `eth0` for Services and `NetworkPolicy`, and dedicated VF or RDMA interfaces `net1..netN`. Suits multi-tenant isolation and partial-node GPU jobs (such as 2 GPUs plus 2 VFs per Pod).
</details>

<details>
<summary>16. How does the Kubernetes `Topology Manager` (`single-numa-node`) prevent cross-socket PCIe bottlenecks in GPU Pods?</summary>

On a dual-socket 8-GPU server, GPUs 0 to 3 and NICs 0 to 3 sit on NUMA node 0 and GPUs 4 to 7 and NICs 4 to 7 on node 1. Without coordination the GPU plugin might allocate GPU 0 (node 0), the SR-IOV/RDMA plugin NIC 5 (node 1), and the CPU Manager cores on node 1, so every GPUDirect RDMA transfer crosses the inter-socket UPI or Infinity Fabric link. The kubelet **`Topology Manager`** policy **`single-numa-node`** forces the CPU, GPU and NIC device plugins to allocate from the same NUMA node.
</details>

<details>
<summary>17. Does a Kubernetes `NetworkPolicy` filter traffic on secondary `Multus` `SR-IOV` or `macvlan` RDMA interfaces?</summary>

No. Standard `NetworkPolicy` controllers (Calico, Cilium) enforce rules only on the primary CNI interface `eth0`. Secondary SR-IOV VFs and `macvlan` interfaces bypass the host software bridge and datapath and go straight to the NIC and switch. Isolate them at the fabric layer with VLANs, VRFs, InfiniBand `P_Key`s or BlueField DPU policies, or a specialised multi-network policy controller.
</details>

<details>
<summary>18. Why can't you run `tcpdump` or `ip route` inside a minimal/distroless production container via `kubectl exec`, and how does `nsenter` solve it?</summary>

Production images omit root shells, `tcpdump`, `ss` and `iproute2`, and lack `CAP_NET_RAW` and `CAP_NET_ADMIN`. Instead of installing debug packages, SSH to the worker node, find the container's host PID (`PID=$(crictl inspect --output json <cid> | jq .info.pid)`), and run **`sudo nsenter -t $PID -n tcpdump -ni eth0`**. That enters only the container's network namespace while running the host's binary with the host's privileges. Alternative: `kubectl debug -it <pod> --image=nicolaka/netshoot`.
</details>

<details>
<summary>19. How do you size the cluster Pod CIDR and per-node Pod CIDR mask (`--node-cidr-mask-size`) in Kubernetes?</summary>

Each node gets a slice of the cluster Pod CIDR, typically a `/24` (254 usable Pod IPs, above the default `maxPods: 110`). A `/16` cluster CIDR (`10.244.0.0/16`) split into `/24`s supports at most 256 nodes. For 1,000 or more GPU nodes, allocate at least a `/14` or `/12` cluster CIDR at creation so you never run out of node `/24` blocks.
</details>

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

### 1. How packet capture works

![Packet capture: tcpdump, BPF filters and capture-driven troubleshooting](/img/linux-prelims/67h-packet-capture.jpg)

*Figure: How capture works, tcpdump usage, and a capture-driven troubleshooting workflow.*

A capture is a camera watching one point on the packet path. The kernel copies packets it is already moving, so the packet carries on to its destination. If a packet vanished before the tap point, the capture shows nothing for it, and that silence tells you the loss happened earlier on the path.

The pieces: **libpcap** is the portable capture layer. On Linux it opens an `AF_PACKET` socket (specialised tools may use `AF_XDP` or DPDK), compiles your capture filter into BPF bytecode and attaches it to the socket, so the kernel discards non-matching packets cheaply. Matching packets are read from a memory-mapped ring buffer. For one ping, the NIC receives the echo request, the driver wraps it in an `sk_buff`, the tap copies it into the ring if the filter matches, then the normal stack produces the reply, which passes the tap on the way out, so one capture sees both directions.

**Promiscuous mode** lets the NIC accept frames not addressed to its MAC, needed to see other hosts' traffic on a hub, mirror port or TAP. On a switched network without mirroring you see only your own traffic plus broadcast and multicast, however promiscuous the NIC is.

**Snaplen** (`-s`) is how many bytes you keep per packet. The modern default is 262144 (the full packet). `-s 96` or `-s 128` keeps only headers: far lighter, exposes no payload, and usually enough. **Timestamps** come from the kernel at receive; hardware NIC timestamps are more accurate for latency work (`tcpdump -j adapter` or `--time-stamp-precision=nano`; `ethtool -T eth0` shows support).

Where the tap sits changes what you see. On receive it is before most of the stack but after GRO merging by default. On transmit it is before the NIC, so checksum offload makes outgoing packets show bad checksums (the NIC fills them in later) and TSO makes them look larger than the MTU. A capture on the sending host is not a byte-exact copy of the wire. When exact frames matter, turn offloads off briefly (`ethtool -K eth0 tso off gso off gro off rx off tx off`) or capture on a mirror port or TAP.

**Drop counts** show where packets were lost. "N packets dropped by kernel" means the capture socket's buffer overflowed: raise `-B`, narrow the filter, write to fast storage, or truncate. "N packets dropped by interface" means the NIC dropped them before capture saw them. On a busy host, a capture with kernel drops is missing packets and can look like a healthy network, the most dangerous kind of wrong answer. Stop, reduce snaplen, narrow the filter and capture again before reading anything into it.

#### Capture points

| Where | Sees | Notes |
|---|---|---|
| On the host (interface) | That interface's traffic (post-GRO RX, pre-offload TX) | Easiest; offload artefacts |
| `-i any` | All interfaces, "cooked" (SLL) headers without L2 detail | Convenient; loses VLAN/ordering details; not for exact timing |
| Inside a container/pod namespace | That namespace's veth view | `nsenter -t PID -n tcpdump` |
| On a bridge/veth host-side | Traffic crossing between namespaces | Compare both ends of a veth |
| Switch port mirror (SPAN), ERSPAN, TAP | Copy of a link, independent of the host stack | Truth source for the wire; mirrored traffic can be dropped under congestion |
| NIC/DPU embedded capture | Hardware-accelerated capture | For RDMA: `tcpdump -i mlx5_0` with `rdma-core`, or `ibdump` |
| In the kernel (tracepoints, `kfree_skb`, `pwru`) | Packet path and drop locations without copying | Complements, doesn't replace, pcap |

Ask which packets you must see and pick the closest point that sees them: for "did the server receive the request?" capture on the server, for "did it leave the client?" capture on the client (offload caveat applies).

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

#### What tcpdump shows on the wire

Running `tcpdump` with no arguments puts the NIC into promiscuous mode and prints every packet. This sample has an ARP exchange and a web connection:

```bash
# tcpdump
tcpdump: listening on eth0
20:36:25.771304 arp who-has mikado.example.com tell duplex.example.com
20:36:25.774729 arp reply mikado.example.com is-at 0:2:2d:b:ee:4e
20:36:25.774796 duplex.example.com.48455 > mikado.example.com.www: S 3200063165:3200063165(0) win 5840 <mss 1460,sackOK,timestamp 38815804[|tcp]> (DF)
20:36:25.779283 mikado.example.com.www > duplex.example.com.48455: S 3494716463:3494716463(0) ack 3200063166 win 5792 <mss 1460,sackOK,timestamp 4620[|tcp]> (DF)
20:36:25.779409 duplex.example.com.48455 > mikado.example.com.www: . ack 1 win 5840 <nop,nop,timestamp 38815805 4620> (DF)
20:36:25.779787 duplex.example.com.48455 > mikado.example.com.www: P 1:427(426) ack 1 win 5840 <nop,nop,timestamp 38815805 4620> (DF)
20:36:25.784012 mikado.example.com.www > duplex.example.com.48455: . ack 427 win 6432 <nop,nop,timestamp 4620 38815805> (DF)
20:36:25.845645 mikado.example.com.www > duplex.example.com.48455: P 1:773(772) ack 427 win 6432 <nop,nop,timestamp 4626 38815805> (DF)
20:36:25.845732 duplex.example.com.48455 > mikado.example.com.www: . ack 773 win 6948 <nop,nop,timestamp 38815812 4626> (DF)
9 packets received by filter
0 packets dropped by kernel
```

The first two lines are ARP (the client needs the server's MAC before sending a frame). Then the client's SYN, the server's SYN-ACK, the client's bare ACK, and only then data (`P`). The summary says the filter matched nine packets and the kernel dropped none, so the picture is complete.

#### Capture filter syntax (pcap-filter)

A filter is built from primitives, each with qualifiers: a type (`host`, `net`, `port`, `portrange`), a direction (`src`, `dst`, `src or dst`) and a protocol (`ether`, `ip`, `ip6`, `arp`, `tcp`, `udp`, `icmp`, `icmp6`, `vlan`). Join with `and`/`&&`, `or`/`||`, `not`/`!`, and group with parentheses whenever the meaning depends on order. `host 10.0.0.5 and not port 22` means packets involving 10.0.0.5 except port 22. `tcp port 443 or udp port 53` matches either group.

| Goal | Filter |
|---|---|
| One host / either direction | `host 10.0.0.5` ; `src host 10.0.0.5` ; `dst net 10.0.0.0/24` |
| TCP/UDP port or range | `port 443` ; `tcp dst port 22` ; `portrange 5000-5100` |
| Not SSH noise | `not port 22` (essential when capturing over SSH) |
| ICMP / ICMPv6 | `icmp` ; `icmp6` ; `icmp[icmptype] == icmp-unreach` |
| ARP / non-IP | `arp` ; `ether proto 0x8809` (LACP) ; `ether proto 0x88cc` (LLDP) |
| TCP SYN only | `tcp[tcpflags] & tcp-syn != 0` ; SYN without ACK: `tcp[tcpflags] & (tcp-syn\|tcp-ack) == tcp-syn` |
| TCP RST/FIN | `tcp[tcpflags] & (tcp-rst\|tcp-fin) != 0` |
| Large packets / MTU test | `greater 1400` ; `ip[6:2] & 0x2000 != 0` (more fragments) |
| DNS | `udp port 53 or tcp port 53` |
| DHCP | `udp port 67 or udp port 68` |
| VLAN tagged | `vlan` ; `vlan 100` (a filter after `vlan` shifts offsets) |
| VXLAN | `udp port 4789` (outer); inner filtering needs Wireshark/tshark |
| RoCEv2 | `udp dst port 4791` |
| PFC pause frames | `ether proto 0x8808` |
| TTL low | `ip[8] < 5` |
| DSCP EF | `ip[1] & 0xfc == 0xb8` ; ECN CE: `ip[1] & 0x3 == 3` |
| Specific flow | `host 10.0.0.5 and host 10.0.0.9 and tcp port 443` |

Tcpdump prints TCP flags as letters: `S` is SYN, `S.` SYN-ACK, `.` ACK, `P.` PSH-ACK, `F.` FIN-ACK, `R`/`R.` RST. A typical line: `10:00:00.123456 IP 10.0.0.2.51234 > 10.0.0.5.443: Flags [S], seq 1000, win 64240, options [mss 1460,sackOK,TS val 1 ecr 0,nop,wscale 7], length 0`. A connection opens with SYN, SYN-ACK, ACK, then data in PSH-ACK, and ends with FIN-ACK. An `R` means refusal or abrupt teardown. A SYN with no reply means the story stops at line one, and the question is who stayed silent.

Good habits: capture to a file, filter narrowly, truncate, exclude your SSH session, keep host clocks in sync (NTP or PTP) when correlating captures, capture at both ends, and record the exact command, host and interface. With unsynchronised clocks a reply can appear before the request, so match packets by sequence number, not time.

The `pcap-filter(7)` manual page is the reference (`tcpdump tcp` shows only TCP, `tcpdump udp or port 80 or port 443` shows UDP plus ports 80 and 443).

#### Permission to capture

Capture can reveal passwords in plain HTTP forms or a customer's model prompts. Before widening the snaplen or adding `-A`, decide what you need: headers often answer the question and the body is data you should not collect. Most traffic is TLS-encrypted, but who talked to whom, when and how much often tells the story. Do not capture on a network you do not own or have permission to inspect.

### 7. A capture-driven troubleshooting workflow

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

### 9. Common mistakes

- Running `tcpdump` live over SSH without excluding port 22: every printed line is carried over the watched connection, creating a feedback loop. Leaving name resolution on. Heavy bpftrace probes (per-packet printf) can hurt a busy host.
- Reading outbound bad checksums and giant frames as network faults when they are offload effects. An "out of order" flag from a multi-queue capture describes the capture, not the network. Trusting a drop-free result from an overloaded host without checking "dropped by kernel".
- `-i any` for timing analysis (hides VLAN and L2 details). Capturing one side only. Comparing captures from unsynchronised clocks. Expecting kernel captures to see RDMA traffic. Decrypting TLS in production or sharing raw captures containing secrets.

### 10. Interview angles

- "How does `tcpdump` work? What's a BPF filter and where does it run?"
- "You see a packet with a bad checksum in a capture. Is it a problem?"
- "How would you capture traffic on a busy 100G host without dropping packets?"
- "A connection works for small requests but hangs for large ones; what would the capture show?"
- "How do you read retransmissions, duplicate ACKs, SACK, zero window, RTO in a trace?"
- "How do you capture inside a Kubernetes pod? How about RoCE traffic?"
- "What is the difference between a capture filter and a display filter?"
- "When would you use BCC/bpftrace instead of tcpdump? Give three examples."
- "How do you decrypt TLS in a lab capture?"

### Checkpoint questions (20)

<details>
<summary>1. Trace how `tcpdump` captures packets on Linux (`libpcap`, `AF_PACKET`, kernel `BPF`, and `PACKET_MMAP`).</summary>

`tcpdump` uses **libpcap**, which opens an `AF_PACKET` socket on Linux. It compiles your filter string (such as `'tcp port 443'`) into BPF bytecode (inspect with `tcpdump -d`) and attaches it in the kernel with `SO_ATTACH_BPF`. As the driver and NAPI build `sk_buff`s, the kernel taps the `AF_PACKET` hook and runs the filter there. Non-matching packets are discarded immediately at almost no cost. Only matching packets are copied, cut to the `-s` snaplen, into a shared memory-mapped **`PACKET_MMAP`** (`TPACKET_V3`) ring buffer that tcpdump reads.
</details>

<details>
<summary>2. Why do captures taken on the sending host show `[bad tcp cksum]` and `64 KiB` segments even on a healthy `1500`-MTU network?</summary>

The `AF_PACKET` tap sees outgoing packets in the kernel, before the NIC. With TX checksum offload the kernel writes only a pseudo-header seed and the NIC fills in the real checksum on the wire. With TSO and GSO the kernel passes a `64 KiB` super-packet through the tap and the NIC cuts it into `1460`-byte `MSS` frames in hardware. Neither is a network error. GRO is the receive-side counterpart.
</details>

<details>
<summary>3. At the end of a `tcpdump` run, what is the difference between `"N packets dropped by kernel"` and `"N packets dropped by interface"`?</summary>

- **`dropped by kernel`**: the `AF_PACKET` capture ring buffer overflowed because tcpdump, disk I/O, terminal printing or DNS lookups could not drain it fast enough. Fix with `-nn`, `-w` to a file, `-s 96`, a narrower BPF filter, or a bigger buffer (`-B 65536`).
- **`dropped by interface`**: the NIC or driver dropped the packets before they reached the tap.
</details>

<details>
<summary>4. Why should you always pass `-nn` and `not port 22` when running `tcpdump` over an interactive SSH session, and why avoid `-i any` for latency analysis?</summary>

Without `-nn`, tcpdump does reverse DNS (`PTR`) lookups and service-name resolution, stalling output and generating DNS packets that it then captures. Without `not port 22`, every line printed over SSH becomes a new SSH packet that tcpdump captures and prints again, an endless feedback loop. `-i any` uses Linux "cooked" (`SLL`) headers that strip Ethernet and VLAN details and mix physical NICs, bridges and `veth`s, so the same packet can appear several times as it crosses internal hops.
</details>

<details>
<summary>5. How do you configure `tcpdump` to capture header-only packets into a rolling 1 GB ring buffer (`10 x 100 MB` files) or rotate files every 5 minutes?</summary>

- **Size-based ring buffer (10 files of 100 MB, overwriting the oldest)**:
`sudo tcpdump -nni eth0 -s 96 -B 65536 -C 100 -W 10 -w /var/tmp/ring.pcap 'not port 22'`
- **Time-based rotation (every `300` seconds)**:
`sudo tcpdump -nni eth0 -s 96 -G 300 -w '/var/tmp/cap-%Y%m%d-%H%M%S.pcap' 'not port 22'`

Add `-Z tcpdump` to drop root privileges after the socket opens.
</details>

<details>
<summary>6. Write the `pcap-filter` byte-offset expressions to match: (a) pure TCP `SYN`s (no `ACK`), (b) `RST` or `FIN`, (c) DSCP `EF` (`46`), and (d) ECN `CE` (`11b`).</summary>

- **Pure TCP `SYN`**: `'tcp[tcpflags] & (tcp-syn|tcp-ack) == tcp-syn'`
- **TCP `RST` or `FIN`**: `'tcp[tcpflags] & (tcp-rst|tcp-fin) != 0'`
- **DSCP `EF` (`46`)**: `46` shifted left 2 bits is `184` = `0xb8`, so `'ip[1] & 0xfc == 0xb8'`.
- **ECN `CE` (`3`)**: it sits in the bottom 2 bits of the ToS byte, so `'ip[1] & 0x03 == 3'`.
</details>

<details>
<summary>7. What happens to byte offsets when you filter on `vlan` in `tcpdump` (`pcap-filter`), and what are the EtherTypes/ports for `PFC`, `LACP`, `LLDP`, `VXLAN`, and `RoCEv2`?</summary>

The `vlan` keyword (`vlan and host 10.0.0.5`, `vlan 100 and tcp port 443`) matches `802.1Q`-tagged frames and shifts every later header offset in the expression by `+4` bytes for the tag. Identifiers:

- **PFC Pause**: `ether proto 0x8808`
- **LACP**: `ether proto 0x8809`
- **LLDP**: `ether proto 0x88cc`
- **VXLAN**: `udp port 4789` (`8472` also appears)
- **RoCEv2**: `udp dst port 4791`
</details>

<details>
<summary>8. What is the difference between a Capture Filter (`-f`) and a Display Filter (`-Y`) in `tshark` / Wireshark?</summary>

A capture filter (`tshark -f 'host 10.0.0.5 and tcp port 443'`) uses libpcap syntax and compiles to kernel BPF, discarding non-matching packets during live capture before they reach disk. Fast and disk-saving, but it cannot filter on stateful Layer 7 fields.

A display filter (`tshark -Y 'tcp.analysis.retransmission || http2.headers.status == "500"'`) uses Wireshark's dissectors after capture or when reading a file (`-r file.pcap`). It supports stateful TCP analysis and reassembled streams, and reads inner tunnel headers (`vxlan.vni == 10100`) and RoCEv2 fields (`ib.bth.opcode == 129`).
</details>

<details>
<summary>9. How do you decrypt TLS 1.2 and TLS 1.3 traffic in Wireshark or `tshark` during a lab investigation?</summary>

TLS 1.3 uses ephemeral Diffie-Hellman (forward secrecy), so the server's private key cannot decrypt a capture. Instead set the `SSLKEYLOGFILE` environment variable in the client process (curl, Chrome, Firefox, Python with OpenSSL, and Go via `KeyLogWriter` support it):

`SSLKEYLOGFILE=/tmp/keys.log curl https://api.lab.internal/`

Then pass the log to tshark: `tshark -r c.pcap -o tls.keylog_file:/tmp/keys.log -Y http2`. In Wireshark set it under Edit → Preferences → Protocols → TLS → (Pre)-Master-Secret log filename.
</details>

<details>
<summary>10. What do `editcap`, `mergecap`, and `capinfos` do when working with large `.pcap` files?</summary>

- **`capinfos c.pcap`**: summary metadata (packet count, size, start and end times, average packet and bit rates, snaplen).
- **`editcap`**: cuts a huge capture into smaller files by packet count (`editcap -c 100000 big.pcap chunk.pcap`) or time window (`editcap -A "2026-10-27 10:00:00" -B "2026-10-27 10:02:00" in.pcap slice.pcap`), and removes duplicates with `editcap -d`.
- **`mergecap -w merged.pcap a.pcap b.pcap`**: merges captures from several interfaces or hosts in timestamp order.
</details>

<details>
<summary>11. In a Wireshark / `tshark` TCP trace, how do you recognize: (a) a middlebox stripping Window Scale, (b) a Receiver bottleneck (`Zero Window`), and (c) Nagle + Delayed ACK stalls?</summary>

(a) **Stripped Window Scale**: the client's SYN has `wscale 7` and the SYN-ACK captured on the server has it too, but the SYN-ACK arriving at the client has no `wscale`. The receive window is capped at `65,535` bytes, showing as `tcp.analysis.window_full`.

(b) **Receiver bottleneck**: `tcp.analysis.zero_window` (receiver advertised `win 0`). The sender sends periodic 1-byte `ZeroWindowProbe`s until the receiving app reads its socket and sends a `WindowUpdate`.

(c) **Nagle + Delayed ACK**: recurring gaps of about `40 ms` in `frame.time_delta` between a small write (below MSS) and the receiver's bare ACK. The second part of the request is sent only after that ACK.
</details>

<details>
<summary>12. How do you prove from a packet capture that a `RST` packet was injected by an intermediate firewall/NAT rather than sent by the remote server?</summary>

Compare the `RST`'s IP TTL (and IP Identification sequence and timestamp options) with the TTL of the normal `SYN-ACK` and data packets from that server. If the server's packets arrive with `TTL = 58` (six hops) but the `RST` arrives with `TTL = 63` or `254` (one hop away), or a capture on the server itself never shows it sending that `RST`, then a middlebox (firewall, NAT idle timeout, DPI appliance) forged it.
</details>

<details>
<summary>13. Why can't standard `tcpdump -ni eth0` capture `RoCEv2` or `InfiniBand` RDMA traffic on a GPU server, and how do you capture it?</summary>

RDMA (`ibverbs`, `GPUDirect RDMA`) bypasses the kernel network stack and `AF_PACKET` hooks. Work requests go from user space or the GPU straight to the ConnectX NIC over PCIe MMIO and DMA. Capture with either NIC hardware sniffer offload (`ibdump`, `tcpdump -i mlx5_0` through `rdma-core`, or DOCA devlink packet-trap/mirror) or switch port mirroring (`SPAN`, `ERSPAN`) or a passive optical `TAP` sending a copy of the wire to a separate capture host.
</details>

<details>
<summary>14. What do you look for when inspecting a `RoCEv2` (`UDP 4791`) or `PFC` (`0x8808`) capture in Wireshark?</summary>

- **`PFC` (`eth.type == 0x8808`)**: the `Class Enable Vector` shows which priority (`0` to `7`, e.g. `3`) is paused, and the `Time` quanta: `0` is `XON` (resume), `65535` is the maximum `XOFF`. Pause frames firing continuously at multi-kHz rates are a PFC storm.
- **`RoCEv2` (`udp.dstport == 4791`, Decode As `RoCE`)**: the outer IP `DSCP` (`26` vs `48`) and `ECN` bits (`ECT(0)` as `10`, `CE` as `11`); the InfiniBand Base Transport Header (`BTH`) `opcode` (`RDMA WRITE`, `ACK`, or `0x81 = 129` Congestion Notification Packet, `CNP`); the destination queue pair (`dqpn`) and 24-bit Packet Sequence Number (`PSN`) for gaps and retransmissions.
</details>

<details>
<summary>15. Compare Switch `SPAN`, `ERSPAN`, and a Passive Optical `TAP` for capturing fabric links.</summary>

- **`SPAN`**: the switch ASIC copies RX and TX frames from source ports to a local destination port on the same switch.
- **`ERSPAN`**: the switch wraps mirrored frames in `GRE` and routes them over the IP fabric to a remote capture server.

For both, if the mirror destination is oversubscribed (for example mirroring RX and TX of a `400G` link onto a `100G` or `400G` port) the switch drops mirrored packets first.

- **Passive optical `TAP`**: an unpowered inline optical splitter sends an exact physical copy of the light, both directions, to a capture card, with zero packet loss, zero added latency, and bad-CRC and physical errors preserved.
</details>

<details>
<summary>16. How do you capture traffic inside a Kubernetes Pod when the container image does not have `tcpdump` installed?</summary>

Either SSH to the worker node, find the Pod's host PID (`PID=$(crictl inspectp <pod-id> | jq .info.pid)`) and run `sudo nsenter -t $PID -n tcpdump -nni eth0 -s 96 -w /tmp/pod.pcap`, which runs the node's `tcpdump` inside the Pod's network namespace, or attach an ephemeral debug container sharing the namespace: `kubectl debug -it <pod> --image=nicolaka/netshoot --target=<container>`. The `kubectl sniff` plugin (ksniff) also works.
</details>

<details>
<summary>17. How do `BCC` and `bpftrace` differ in architecture and use cases (Systems Performance, chapter 15)?</summary>

Both compile instrumentation into verified eBPF bytecode attached to `kprobes`, `kretprobes`, `tracepoints`, `uprobes` and USDT probes.

- **`BCC`** (and the modern CO-RE `libbpf-tools`) provides production-ready parameterised command-line tools: `tcplife`, `tcpretrans`, `tcpconnlat`, `tcpdrop`, `tcptop`, plus `funccount`, `trace`, `argdist`, `stackcount`. Written in C with Python or libbpf.
- **`bpftrace`** is a concise AWK/DTrace-like scripting language (`probe /filter/ { @map[key] = count(); }`) built for one-liners and short scripts written in seconds.
</details>

<details>
<summary>18. Why should you prefer kernel `tracepoint`s (such as `tracepoint:tcp:tcp_retransmit_skb` and `tracepoint:skb:kfree_skb`) over `kprobe`s when writing `bpftrace` scripts (Systems Performance, chapter 15)?</summary>

`kprobe`s hook internal kernel function names and raw register arguments (`arg0`, `arg1`), and functions can be renamed, inlined or have parameter order changed between kernel versions. `tracepoint`s are stable, deliberately maintained hook points (`tracepoint:tcp:*`, `skb:*`, `sock:*`, `net:*`) with named, typed `args->field` structures, inspectable with `sudo bpftrace -lv 'tracepoint:tcp:tcp_retransmit_skb'`.
</details>

<details>
<summary>19. How can you inspect the unencrypted plaintext of an application's TLS traffic on a host WITHOUT having `SSLKEYLOGFILE` enabled?</summary>

Attach a user-space `uprobe` or `uretprobe` to the TLS library functions with bpftrace or BCC's `sslsniff`: for example `uprobe:/usr/lib/x86_64-linux-gnu/libssl.so.3:SSL_write` and `SSL_read`, or Go's `crypto/tls.(*Conn).Write`, GnuTLS, NSS. The probe reads the buffer from process memory just before OpenSSL encrypts it or just after it decrypts it.
</details>

<details>
<summary>20. Walk through the 7-step Capture-Driven Troubleshooting Workflow when investigating an intermittent network stall.</summary>

1. **State a falsifiable question**: when the RPC times out after 2s, did the request leave Client A and arrive at Server B?
2. **Select simultaneous capture points** on both A's and B's interfaces, clocks synchronised by `PTP` or `chrony`.
3. **Write the narrowest BPF filter** excluding SSH (`host <A> and host <B> and tcp port <P>`), truncate with `-s 128`, use a rolling ring buffer `-C 100 -W 10`.
4. **Reproduce or wait for the trigger**, recording the exact timestamp and the client's ephemeral port.
5. **Diff the two `.pcap` files** on that 5-tuple to see what changed or vanished between A and B.
6. **Correlate with kernel counters and eBPF**: `nstat`, `ss -ti`, `tcpretrans`, `tcpdrop`.
7. **Apply the fix, capture again to prove it is gone, and delete the `.pcap` files securely.**
</details>
