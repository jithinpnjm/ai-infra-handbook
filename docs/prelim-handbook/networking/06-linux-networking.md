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

Picture a GPU server that loses its network in the middle of a training run. The job log shows a timeout, and the other nodes are waiting. The first question is always the same: is the interface even there? This section gives you the model that answers it, starting from the kernel's view of an interface rather than from the cable.

A network card can be working perfectly while its traffic still goes the wrong way. To debug that, you first need the model of networking that the kernel uses. The Linux kernel deliberately keeps hardware and protocol apart. A **network interface** (netdev) is the object that connects the **physical layer** (driver, NIC and link) to the **internet layer** (IP addresses and routes). Configuring an interface means binding IP addressing to a device, and that device can be real hardware or a virtual one. You can think of the interface as a socket in a wall: the IP layer plugs into it, and it does not care whether the other side is a copper cable, a virtual cable inside a container host, or a tunnel.

Interface names tell you where a device came from. `lo` is the loopback interface. `eth0` is the legacy name. Predictable names such as `enp0s31f6` encode the PCI bus and slot. `eno1` is the firmware name for an onboard NIC, `ens3` is a hotplug slot, and `wlp3s0` is a wireless device. Interface index 1 is almost always `lo`.

Many interfaces are virtual. The list includes `bridge`, `bond`, `vlan` (`eth0.100`), `veth`, `vxlan`, `tun/tap`, `wireguard`, `dummy`, `macvlan`, `ipvlan`, `gre`, `ib0` for IPoIB, `docker0`, `cni0`, `flannel.1`, `cali*`, `lxc*` and `br-*`. Virtual interfaces behave like physical ones to the IP layer. That is why overlays, containers and VPNs can work at all.

Keep this stack in mind when you read the rest of the chapter. Each tool you use looks at one of these layers, and knowing the layer tells you which tool to reach for first.

### 2. The `ip` command family

Suppose a server has lost connectivity, and you need to see what the kernel thinks is configured. The `ip` command from the iproute2 package is where you start. It replaced `ifconfig`, `route`, `arp` and `netstat -r`. It talks to the kernel over netlink, which is the kernel's channel for configuration messages, and it handles IPv4, IPv6 and every virtual device type.

The commands below cover the views you will use most. The `-br` flag prints one line per interface, `-c` adds colour, and `-j` prints JSON for scripts.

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

Picture a job that reports its interface as up, while the training nodes cannot reach it. An engineer runs `ip -br addr` and sees the name, the state and an address, and the job still fails. The brief view is a good first filter, because it answers whether the interface exists and holds the expected address. The full view, shown next, answers whether the link has carrier, which MTU it uses, and where each address came from. Work through the two views in that order, so the cheap check settles the easy cases before you read the detail.

Read the `ip addr` output from top to bottom. The first line describes the link, and the indented lines describe its addresses.

```text
2: enp0s31f6: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP group default qlen 1000
    link/ether 40:8d:5c:fc:24:1f brd ff:ff:ff:ff:ff:ff
    inet 10.23.2.4/24 brd 10.23.2.255 scope global noprefixroute enp0s31f6
       valid_lft forever preferred_lft forever
    inet6 2001:db8:8500:e:52b6:59cc:74e9:8b6e/64 scope global dynamic noprefixroute
       valid_lft 86054sec preferred_lft 86054sec
    inet6 fe80::d05c:97f9:7be8:bca/64 scope link noprefixroute
```

The flags in the first line tell you the state of the link. `UP` means the interface is administratively enabled in software. `LOWER_UP` means carrier is detected, and `NO-CARRIER` means there is no link. The difference matters in practice: `UP` without `LOWER_UP` is what you see when you have enabled the port but nobody has plugged in the cable, or the switch on the far side is down. You will also see `BROADCAST`, `MULTICAST`, `PROMISC`, and `SLAVE` or `MASTER` for bond and bridge relationships. The `state` field reads `UP`, `DOWN`, `UNKNOWN` or `LOWERLAYERDOWN`.

The same line carries `mtu`, the largest packet size the interface accepts. It also carries `qdisc`, the egress scheduler, which is `fq_codel`, `mq` or `noqueue` for virtual devices. `qlen` is the txqueuelen.

The indented lines show the MAC address on the `link/ether` line and the addresses on the `inet` and `inet6` lines, each with its prefix length. The `scope`, `dynamic`, `secondary` and `noprefixroute` markers, along with the lifetimes, tell you where an address came from. DHCP and SLAAC addresses expire, so their lifetimes matter.

The commands below change the configuration temporarily. Those changes are lost on reboot or when a manager reconfigures the interface.

```bash
sudo ip link set eth1 up ; sudo ip link set eth1 mtu 9000
sudo ip addr add 10.100.0.45/24 dev eth1 ; sudo ip addr del 10.100.0.45/24 dev eth1
sudo ip route add default via 10.100.0.1 dev eth1
sudo ip link add link eth0 name eth0.100 type vlan id 100
sudo ip link set eth1 down ; sudo ip addr flush dev eth1
```

Picture a fix made at two in the morning. An engineer adds a route by hand, the job starts, and everyone goes to bed. At the next reboot the route is gone, and the job fails again at the same hour. The manual command did what it said, but nothing recorded it anywhere the boot process reads. The commands above are fine for finding out what works. The result then has to move into the configuration file of the manager that owns the interface, or the fix will disappear.

Manual configuration is useful for experiments and emergencies, but it is fragile. It disappears on reboot. It also conflicts with the manager that owns the interface, because a running DHCP client or NetworkManager will undo or fight your change. The legacy tools (`ifconfig`, `route`, `arp`, `netstat`) come from the `net-tools` package. They may not be installed, and they miss newer features, but you will still see them in old documentation.

#### `ethtool`: the hardware side

Where `ip` shows the kernel's view, `ethtool` shows the NIC itself. Use it to check link speed, driver, ring buffers, queues, offloads and optics. A ring buffer is the queue of packet slots shared between the NIC and the driver, and an offload is a job, such as checksumming, that the NIC does so the CPU does not have to.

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

Walk through a common ethtool case. A server is moved to a new rack, and its training job runs at a fraction of the expected rate. The first check is the link speed in the ethtool output. It shows a lower speed than the NIC supports, and the second check is the optics. The `ethtool -m` output shows that the receive power is low, which points to a dirty connector. Cleaning the connector restores the speed. The order matters here, because the speed line alone could suggest a switch setting, while the optics line points at the cable.

A cable that has been pulled, or a switch port that is down, shows `Link detected: no`. A 100 GbE NIC that negotiates 25 GbE shows the lower figure in `Speed:`. A half-duplex link or a wrong-speed link is a classic cause of mystery throughput loss. `ethtool -m` reveals dirty optics, such as low RX power, before they cause CRC errors. Check `ethtool` first whenever a link is slower than you expect.

### 3. Persistent configuration: managers and files

Why not just run a boot script? Because networks change all the time. A laptop moves between wired, Wi-Fi and VPN. Servers get their addresses from DHCP. Clouds assign addresses and routes through metadata. Interfaces also appear and disappear through hotplug, containers and SR-IOV VFs. A configuration manager has to decide which interface to use. It brings up the physical layer and configures the IP layer, either static or DHCP/SLAAC. It lets users change connectivity without being root, and it decides what to do when connectivity is lost.

The table lists the common tools and where each keeps its files. Use it to find which manager a given machine runs.

| Tool | Where used | Config location | Notes |
|---|---|---|---|
| **NetworkManager** | Desktops, many servers (RHEL/Fedora/SUSE), some Ubuntu setups | `/etc/NetworkManager/`, connections in `/etc/NetworkManager/system-connections/` (keyfiles) | Daemon with connections (profile = device + settings); `nmcli`, `nmtui`, `nm-online`; plugins for legacy formats (`ifupdown`, `ifcfg-rh`); `unmanaged-devices`; dispatcher scripts in `/etc/NetworkManager/dispatcher.d/` |
| **systemd-networkd** | Servers, minimal systems, containers | `/etc/systemd/network/*.network\|.netdev\|.link` | Static or DHCP; bonds, VLANs, bridges, VXLAN; `networkctl`; pairs with `systemd-resolved` |
| **Netplan** | Ubuntu (and others) | `/etc/netplan/*.yaml` | YAML front-end; renders for NetworkManager or networkd; `netplan try/apply/generate`; cloud-init writes it |
| **ifupdown** | Debian (older) | `/etc/network/interfaces`, `/etc/network/if-up.d/` | `ifup/ifdown` |
| **cloud-init** | Cloud images, bare-metal provisioning | `/etc/cloud/`, `network-config` | Generates Netplan/NM/networkd config from metadata |
| **dhclient / dhcpcd / NM internal DHCP** | DHCP clients | `/var/lib/dhcp/*.leases` | Chapter 2.9 |
| **wpa_supplicant / iwd** | Wi-Fi | | Wireless authentication |
| **udev `.link` files** | Interface naming | `/etc/systemd/network/*.link`, kernel cmdline `net.ifnames=0` | Predictable names and MAC/name pinning |

The Netplan file below gives one server three different kinds of interface. One is a DHCP link, one is a static fabric NIC with a 9000 MTU, and the third is a VLAN on top of the first link. Apply it with `sudo netplan try`, as the comment in the file says. The `try` form waits for you to confirm, and it rolls the change back by itself if you lose the connection, which is a safety net when you are connected over the very interface you are changing.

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

The same job can be done with NetworkManager or systemd-networkd, and the commands below show both. Use `nmcli` to inspect and create connections, and `networkctl` to inspect systemd-networkd. The `nm-online` command returns an exit code, so a script can wait for the network before it continues.

```bash
nmcli device status ; nmcli connection show ; nmcli -p connection show "Wired connection 1"
sudo nmcli connection add type ethernet ifname ens1f0 con-name fabric0 ipv4.method manual ipv4.addresses 10.100.0.45/24 802-3-ethernet.mtu 9000 ipv4.never-default yes
sudo nmcli connection up fabric0 ; sudo nmcli device reapply ens1f0
nm-online -q && echo network-up          # exit code usable in scripts
networkctl status ; networkctl list ; sudo networkctl reload   # systemd-networkd
```

Several rules govern how you use these tools. Choose one manager per interface, and keep fabric and storage NICs `unmanaged` or `never-default`. Make the configuration idempotent and declarative, so it is rendered from inventory (chapter 2.28/2.29). Idempotent means that running it twice gives the same result as running it once. Test with `netplan try`, or with console or serial access, before you cut the link you are connected over. Mark non-critical NICs `optional` so boot does not hang, and verify the state after boot with an audit script (chapter 1.28). The localhost interface is normally excluded from managers. Its configuration never changes, and basic services need it early.

Before you change a manager on a remote server, confirm that you have console access.

#### Talking to NetworkManager with nmcli

Most desktop users click the network applet. From the shell, `nmcli` with no arguments gives a quick summary of interfaces and their settings. It is like `ip`, with more detail for wireless. The `nmcli` command also controls NetworkManager, and its manual page has examples in nmcli-examples(5).

The utility `nm-online` reports whether the network is up. It returns exit code `0` when the network is up and a nonzero code otherwise, which makes it handy in shell scripts.

### 4. Sockets: how processes use the network

![Sockets, counters and a troubleshooting checklist](/img/linux-prelims/67b-sockets-counters-checklist.jpg)

*Figure: ss and socket queues, where packets disappear, and top-down and bottom-up checklists.*

Picture a web server handling thousands of clients at the same time, each with its own conversation. The server cannot hold every conversation in its head at once, and it cannot start a new server for every client. Sockets are the handles that let one process keep many conversations open together. The section explains how a server uses them, and what the kernel keeps for it.

Picture a web server that accepts thousands of clients at once. Each connection needs its own handle, and the process needs a way to read and write it. That handle is a **socket**. It is the kernel interface through which a process reads and writes network data, and it sits on the boundary between user-space applications and the transport layer of the kernel. If the interface is a socket in the wall, a network socket is the phone handset: each call gets its own.

Sockets come in several types. **Stream** (`SOCK_STREAM`, TCP) carries a two-way byte stream. **Datagram** (`SOCK_DGRAM`, UDP) sends messages. **Raw** (`SOCK_RAW`) serves ICMP tools and packet crafting. **Packet** (`AF_PACKET`) is what tcpdump uses. **Netlink** (`AF_NETLINK`) handles kernel configuration. **Unix domain** (`AF_UNIX`) handles local inter-process communication, and **vsock** handles communication between a VM host and its guests.

A typical TCP server follows a fixed life cycle. It calls `socket()`, then `bind(addr:port)`, then `listen(backlog)`. After that it loops. Each `accept()` returns a *new* connected socket, the server calls `read/recv` and `write/send` on it, and then it calls `close()`. The server therefore holds two kinds of sockets. The **listening socket** stays with the master process, and each **per-connection socket** carries the reads and writes of one client. A receptionist who answers the front desk phone and then transfers each caller to a different extension is a good picture: the front desk line stays free for the next caller. Traditional servers `fork()` a process per connection or use pre-fork worker pools. Modern servers use event loops (`epoll`, `io_uring`) to handle thousands of connections per thread.

Sockets are file descriptors. They show up in `/proc/<pid>/fd`, they are limited by `ulimit -n` and `fs.file-max`, and they are inherited across `fork`. The address you bind to decides who can reach the service. Binding to `0.0.0.0` or `::` listens on all addresses. `127.0.0.1` accepts only local clients, and a specific address listens only on that interface. `SO_REUSEADDR` and `SO_REUSEPORT` allow restarts and multi-process load sharing. `SO_KEEPALIVE`, `TCP_NODELAY` and `SO_RCVBUF/SO_SNDBUF` tune how the connection behaves, as chapter 2.6 explains.

**Unix domain sockets** give you local communication through the socket API, with no network involved. They can be bound to a filesystem path, such as `/var/run/docker.sock`, `/run/dbus/system_bus_socket` or `/var/run/mysqld/mysqld.sock`. Ordinary file permissions then control who can connect, and the socket stays off the network. They also skip the IP stack, so they are faster than loopback TCP. Programs use them to pass file descriptors and credentials (`SCM_RIGHTS`, `SO_PEERCRED`). Access to `docker.sock` is equivalent to root, so protect it. `ss -xlp` and `lsof -U` list them.

#### Inspecting sockets

The commands below show listening ports, established connections, per-socket TCP internals and the Unix sockets on a host.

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

The `telnet` and `curl` exercises show something useful. A TCP service is an uninterrupted two-way byte stream. The split between an HTTP header and its data exists only inside the user-space program, and the kernel and the network treat the two identically. That is why you can debug any text protocol by hand.

Read `Recv-Q` and `Send-Q` together with the state of the socket. On a listening socket, they show the accept queue length and its limit. On an established socket, they count unread and unsent bytes. A `Recv-Q` that stays above zero means the application is not reading. A `Send-Q` that keeps growing means the network or the peer is slow or stalled. Many `CLOSE-WAIT` sockets mean the application is not closing its connections. Many `SYN-SENT` sockets mean the peer or the path is blocking. Many `TIME-WAIT` sockets are normal churn, as chapter 2.6 explains.

#### Who is using a port: `lsof -i`

You have seen `lsof` track open files. It can also list the programs that use or listen on network ports. Run `sudo lsof -i` to see them all. As a regular user you see only your own processes, while as root you see the whole system:

```bash
# lsof -i
COMMAND PID USER FD TYPE DEVICE SIZE/OFF NODE NAME
rpcbind 700 root 6u IPv4 10492 0t0 UDP *:sunrpc
rpcbind 700 root 8u IPv4 10508 0t0 TCP *:sunrpc (LISTEN)
avahi-dae 872 avahi 13u IPv4 21736375 0t0 UDP *:mdns
cupsd 1010 root 9u IPv6 42321174 0t0 TCP ip6-localhost:ipp (LISTEN)
ssh 14366 juser 3u IPv4 38995911 0t0 TCP thishost.local:55457->somehost.example.com:ssh (ESTABLISHED)
chromium- 26534 juser 8r IPv4 42525253 0t0 TCP thishost.local:41551->anotherhost.example.com:https (ESTABLISHED)
```

Read the output from the top. The first rows are old-style RPC services. The `avahi` service provides multicast DNS, and `cupsd` is an IPv6-ready printer service. The last two rows are client connections: an SSH session, and a secure web connection from the Chromium browser. Long output is hard to scan, so filter it when you know the port you want.

By default, `lsof` tries to turn every IP address into a hostname, and that slows the output. Add `-n` to skip the lookup. Add `-P` to skip the port-name lookup in `/etc/services`. Use `sudo lsof -n -i` on a busy host.

### 5. Counters: where packets disappear

Many network problems are packets that never arrived, or that arrived late. Nobody sees the packet vanish, so you need the evidence it leaves behind. Counters tell you which layer lost it. The diagram follows a received packet from the wire up to the application, and it marks where each layer records its drops.

The table lists the tools that read those counters. Start with the tool closest to the symptom you see.

| Tool | What it shows |
|---|---|
| `ip -s link` | Per-interface RX/TX bytes, packets, **errors**, **dropped**, **overrun**, carrier errors (kernel/driver view) |
| `ethtool -S eth0` | NIC/driver counters: `rx_crc_errors`, `rx_missed_errors`, `rx_no_buffer`, `tx_timeout`, per-queue stats, pause and ECN/CNP counters on RDMA NICs |
| `nstat -az` / `nstat -d 1` | Kernel SNMP/netstat counters as deltas: `TcpRetransSegs`, `TcpExtListenOverflows`, `TcpExtTCPTimeouts`, `IpInDiscards`, `UdpRcvbufErrors`, `IpExtInNoRoutes`, etc. |
| `netstat -s` | The same counters, grouped by protocol (verbose) |
| `cat /proc/net/dev` | Raw per-interface counters used by many exporters |
| `cat /proc/net/softnet_stat` | Per-CPU softirq packet processing: column 2 `dropped` (backlog full), column 3 `time_squeeze` (budget exhausted) |
| `cat /proc/net/snmp` / `/proc/net/netstat` | Raw protocol counters (source for nstat) |
| `sar -n DEV,EDEV,TCP,ETCP,SOCK 1` | Time series: throughput, packet rates, errors, TCP connection rates, retransmits |
| `nicstat 1` | Per-interface **utilisation** and **saturation** (rare among tools) with throughput |
| `tc -s qdisc show dev eth0` | Egress queue drops, requeues, backlog (qdisc-level saturation) |
| `conntrack -S`, `dmesg` | Connection tracking failures: `insert_failed`, `drop`, `table full` messages |
| `cat /sys/class/net/eth0/statistics/*` ; `cat /sys/class/net/eth0/speed` | Same as ip -s; negotiated speed |

Read each counter by its type. **Errors** with CRC, frame or length labels point to the physical layer, such as a cable, the optics, FEC, or a speed or duplex mismatch. **Dropped**, **missed** and **no_buffer** counters mean the host could not keep up. The fixes there are larger rings, more RSS queues, correct IRQ affinity, lower per-packet cost, more CPU, or XDP. Softnet `dropped` and `time_squeeze` point to softirq starvation, which you tune with `net.core.netdev_budget` and `netdev_max_backlog`, or with RPS and RFS. TCP retransmits point to loss somewhere on the path. Compare them with a baseline, because Internet-facing flows retransmit more than rack-local ones. `ListenOverflows` means the accept queue is full, and `UdpRcvbufErrors` means socket buffers overflowed. Pause and PFC counters show backpressure, which chapter 2.19 covers.

Picture a host whose receive drop counter has a large number, and an engineer who wants to know whether the drops are happening now. The counter has been climbing since the machine was installed, so the number says nothing about today. The engineer reads it once, waits a short time with the workload running, reads it again, and subtracts. If the difference is zero, the drops are old history, and the team can look elsewhere. If the difference keeps rising during the job, the drops are live, and the team starts at the layer where the counter lives.

Always work with deltas over an interval, because counters only grow. A counter that reads a million drops tells you nothing by itself, since those drops might have happened last year. `nstat` and `sar` do this for you. Take two readings a few seconds apart, and act on the difference rather than the running total.

The script below runs a quick first pass over links, speeds, errors, TCP, softnet and conntrack.

```bash
echo "== links ==";   ip -br link; ip -br addr
echo "== speeds ==";  for i in /sys/class/net/*/speed; do echo "$i: $(cat $i 2>/dev/null)"; done
echo "== errors ==";  ip -s link | awk '/^[0-9]+:/{n=$2} /RX:/{getline; rx=$3" err,"$4" drop,"$5" over"} /TX:/{getline; print n, "RX", rx, " TX", $3" err,"$4" drop,"$5" carr"}'
echo "== tcp ==";     nstat -az | egrep 'TcpRetransSegs|TcpExtListenOverflows|TcpExtTCPTimeouts|TcpExtTCPSynRetrans|IpInDiscards|UdpRcvbufErrors'
echo "== softnet =="; awk '{print NR-1, "dropped="strtonum("0x"$2), "squeezed="strtonum("0x"$3)}' /proc/net/softnet_stat
echo "== conntrack =="; conntrack -C 2>/dev/null; sysctl -n net.netfilter.nf_conntrack_max 2>/dev/null
```

Run the script when you first reach a host, and compare its output with the counters you saw before.

### 8. Putting it together: a top-down and bottom-up checklist

Work from the symptom inward. When a service is unreachable, you can start at the application and move down toward the wire. Or you can start at the hardware and move up toward the application. Both directions end at the same place, and the table at the end maps common symptoms to their first checks.

**Picture a monitoring alert that says the batch job cannot reach a service, while the same service works from an engineer's laptop. The laptop test proves that the service runs, so the team starts at the top of the checklist and moves down one question at a time. The job's logs show a timeout rather than a refusal, which already rules out a closed port. The next questions are about DNS, the route the job takes, and the firewall. The list is long, but each answer removes a whole group of causes.

Top-down (application symptom to wire).**

1. Is the process running and listening (`ss -tulpn`, `systemctl status`)? Is it listening on the expected address and port, loopback or all addresses? Is the accept queue (`ss -ltn` Recv-Q) full?
2. Can a local client connect (`nc -zv localhost port`)? Can a peer connect (`nc -zv host port`)? Is the failure a refusal or a timeout (chapter 2.6)?
3. Is DNS correct (`getent hosts`, `dig`, chapter 2.8)? Are proxy variables set (`env | grep -i proxy`)?
4. Which route and source address does the kernel choose (`ip route get <dst>`, chapter 2.5)? Is policy routing (`ip rule`) involved, and is rp_filter in the way?
5. Does the firewall allow the traffic (`nft list ruleset`, `iptables -S`, cloud security groups)? Check conntrack too (`conntrack -L | grep ...`, chapter 2.23).
6. Does neighbour resolution work? Does `ip neigh` show FAILED or INCOMPLETE? Is the link-layer reachable (`arping`)?
7. Is the interface healthy (`ip -s link`, `ethtool`, `ethtool -S`, optics, MTU, speed)?
8. Capture packets at the interface and at the peer, to confirm what is sent and received (chapter 2.26).

**Bottom-up (hardware symptom to application).** Is the link up? Are the speed and FEC correct? Are errors rising? Are the ring buffers dropping? Is an IRQ or CPU saturated (`mpstat -P ALL 1`, `/proc/interrupts`, `softirqs`)? Is there a known driver or firmware issue? Are qdisc drops occurring? What do the IP-layer counters show? Are TCP retransmits rising? Is the application reading its data?

**Common root causes by symptom.**

| Symptom | First checks | Typical causes |
|---|---|---|
| Interface up but no connectivity | `ip route get`, `ip neigh`, `arping`, `tcpdump` | Wrong VLAN, gateway ARP failing, firewall, rp_filter, duplicate IP, wrong MTU/jumbo |
| Throughput lower than line rate | `ethtool` speed, `ss -ti` limiter, `iperf3 -P`, CPU/IRQ, MTU | Negotiated 10G on 100G NIC, single flow limits, no offloads, IRQ on wrong NUMA node, RSS queues=1 |
| Drops with low utilisation | `ethtool -S`, `softnet_stat`, `tc -s` | Ring too small, microbursts, softirq budget, qdisc limits |
| Intermittent latency spikes | `tcpretrans`, `nstat`, `ss -ti`, `perf` | RTO retransmits, conntrack full, DNS timeouts, CPU scheduling, GC pauses |
| Connections refused/reset | `ss -ltn`, firewall logs, `tcpdump` RST | Not listening, backlog, firewall reject, idle-timeout resets from middleboxes |
| "Works for small, hangs for large" | `ping -M do -s`, `tracepath` | MTU black hole (chapter 2.7) |
| After reboot config lost | manager, `ip` vs persistent files | Manual config not persisted; manager overriding |

Choose the direction based on what you know. If the application reports the failure, go top-down. If the counters are already rising, go bottom-up. The table then tells you where to look first.

### 10. Common mistakes

Most of these mistakes come from trusting a tool that shows only one layer.

- Using `ifconfig`, `route` or `netstat` knowledge from old guides, and missing the modern fields in `ip -s` and `ss -ti`.
- Making manual `ip` changes and expecting them to persist. Two managers fighting over one interface is the same trap in another form.
- Reading cumulative counters without taking deltas. Another is ignoring physical errors while you look only at host drops.
- Blaming "the network" before checking the socket (Recv-Q and Send-Q), the application, DNS or the firewall.
- Testing throughput with one TCP flow on a 100G link, and not pinning the test to the NUMA node of the NIC.
- Capturing at a high rate on the same host you are testing, which perturbs the results.
- Forgetting that `lsof` and `ss` without root show only your own processes.
- Assuming loopback tests prove external reachability. The kernel short-circuits local traffic, so it never reaches the NIC.

### 11. Interview angles

Interviewers ask these to test your reasoning, not your memory of commands. Practise each one out loud.

- "A service on this server is unreachable. Walk me through your debugging, top-down and bottom-up."
- "Difference between `ip addr`, `ip link`, `ip route`, `ip neigh`; what are the flags `UP` and `LOWER_UP`?"
- "How do you find which process owns a port? Which connections are stuck? What does Recv-Q mean?"
- "How do you tell whether packet drops are in the NIC, the kernel or the application?"
- "NetworkManager vs systemd-networkd vs Netplan: how do they relate? How do you persist a static IP?"
- "What is a Unix domain socket; why is it faster; how is it secured?"
- "Explain the USE method for a network interface."
- "How would you find which process is causing TCP retransmits on a host?" (`tcpretrans`, bpftrace.)
- "Why can a 400G NIC underperform on a Gen4 PCIe slot?"

### Checkpoint questions (20)

<details>
<summary>1. How does the Linux kernel separate hardware from network protocols (*How Linux Works*, chapter 9), and what do predictable interface names (`eno1`, `ens3`, `enp0s31f6`) mean?</summary>

The kernel wraps every physical NIC, and every virtual tunnel or bridge, in a **network device** (`struct net_device`, or `netdev`). The driver moves frames between the hardware and that `netdev`. The IPv4 and IPv6 stack then binds addresses and routes to the `netdev` name. The loopback interface `lo` is always interface index `1`. Predictable names encode where the hardware sits. `eno1` is the motherboard's onboard NIC, index 1. `ens3` is PCIe hotplug slot 3. `enp0s31f6` is PCI bus `0`, slot `31`, function `6`.
</details>

<details>
<summary>2. In `ip link` / `ip addr` output, what is the difference between `UP` and `LOWER_UP` (`NO-CARRIER`)?</summary>

`UP` in the flags list means the interface is administratively enabled in software, which you do with `ip link set dev eth0 up`. `LOWER_UP` means the transceiver (the PHY) has detected a valid layer-1 carrier signal from the switch, such as light or an electrical link pulse. If you see `UP` with `state DOWN` and `NO-CARRIER`, the interface is enabled in the OS, yet something physical is wrong. The cable may be unplugged, the transceiver may be dead, or the switch port may be shut down or have a FEC mismatch.
</details>

<details>
<summary>3. What do `ip -br`, `ip -d`, `ip -s -s`, `ip -j`, and `ip monitor` do?</summary>

- `ip -br addr` and `ip -br link` print a compact table with one line per interface, showing its name, state and addresses or MAC.
- `ip -d link show <dev>` prints details specific to the device type, such as the VLAN ID, the VXLAN VNI, local and remote addresses and port, the bond mode and hash policy, or the bridge STP and VLAN state.
- `ip -s -s link show <dev>` prints the detailed RX and TX sub-counters for errors, drops and overruns.
- `ip -j ...` prints machine-readable JSON for `jq` and automation scripts.
- `ip monitor` subscribes to kernel `netlink` broadcasts and streams link, address, route and neighbor changes as they happen.
</details>

<details>
<summary>4. Match the key `ethtool` flags (`<none>`, `-i`, `-S`, `-g/-G`, `-l/-L`, `-k/-K`, `-m`, `--show-fec`) to what they inspect or tune.</summary>

- `ethtool eth0` shows the negotiated link speed, the duplex, auto-negotiation, and `Link detected: yes/no`.
- `ethtool -i eth0` shows the kernel driver name, the NIC firmware version, and the PCI bus address (`0000:c1:00.0`).
- `ethtool -S eth0` shows hardware and driver per-queue statistics, such as `rx_crc_errors`, `rx_missed_errors`, `rx_no_buffer`, pause or PFC frames, and ECN or CNP marks.
- `ethtool -g` and `-G` read and set the RX and TX DMA ring buffer sizes, such as `4096`.
- `ethtool -l` and `-L` read and set the RSS channel or queue count, such as `combined 16`.
- `ethtool -k` and `-K` read and set the hardware offload features, such as `tso`, `gso`, `gro` and checksums.
- `ethtool -m eth0` shows optical transceiver DOM diagnostics, including laser TX and RX power in dBm, temperature, voltage and part number.
- `ethtool --show-fec eth0` shows the active Forward Error Correction mode, which is `RS-FEC`, `BaseR`/`Firecode` or `Off`.
</details>

<details>
<summary>5. How do `Netplan`, `NetworkManager` (`nmcli`), and `systemd-networkd` (`networkctl`) relate to each other, and why are manual `ip` changes dangerous on production servers?</summary>

`NetworkManager`, controlled with `nmcli` and storing its profiles in `/etc/NetworkManager/system-connections/`, and `systemd-networkd`, controlled with `networkctl` and reading `/etc/systemd/network/*.network`, are the two main daemons that configure interfaces at boot and react to link events. `Netplan` is a declarative YAML front-end, read from `/etc/netplan/*.yaml` on Ubuntu. It compiles its configuration into backend files for either `systemd-networkd` or `NetworkManager`. Run `sudo netplan try` to apply a change, because it rolls back automatically if you lose SSH. Manual `ip addr` and `ip route` commands are not saved to disk. They are wiped on reboot, or overwritten mid-run when DHCP renews or the manager reapplies its profile.
</details>

<details>
<summary>6. Why should secondary storage and GPU fabric NICs set `optional: true` (Netplan) and `ipv4.never-default yes` (NetworkManager)?</summary>

For example, `optional: true` tells `systemd-networkd-wait-online.service` not to block the boot sequence while it waits for that NIC to get carrier. The server can then boot and accept SSH on its management NIC, even if a back-end fabric switch is powered off. `ipv4.never-default yes`, or `use-routes: false`, stops that NIC from ever installing a competing `0.0.0.0/0` default route in the `main` routing table.
</details>

<details>
<summary>7. Trace the system calls of a TCP server and explain the difference between a Listening Socket and a Connected Socket (*How Linux Works*, chapter 10).</summary>

A TCP server calls `socket(AF_INET, SOCK_STREAM, 0)`, then `bind(addr, port)`, then `listen(backlog)`. That creates one **listening socket** in state `LISTEN`. When a client completes the three-way handshake, the kernel places the connection on the accept queue of the listening socket. When the server calls **`accept()`**, the kernel returns a **new file descriptor** for that one connection, a **connected socket** in state `ESTAB`, which handles `recv()` and `send()`. The listening socket stays open on the port, ready for the next client.
</details>

<details>
<summary>8. What do the `Recv-Q` and `Send-Q` columns in `ss` output mean for a `LISTEN` socket versus an `ESTAB` socket?</summary>

On a `LISTEN` socket (`ss -ltn`), `Recv-Q` is the number of completed connections waiting in the accept queue for the application to call `accept()`. `Send-Q` is the maximum capacity of that queue, `min(backlog, somaxconn)`. When `Recv-Q` reaches `Send-Q`, the queue is full, and new connections are dropped and counted in `TcpExtListenOverflows`.

On an `ESTAB` socket (`ss -tn`), `Recv-Q` is the number of received bytes that sit unread in the kernel receive buffer. When you run `ss`, a `Recv-Q` that stays high proves the application is stalled or reading too slowly. `Send-Q` is the number of bytes in the kernel send buffer that the remote peer has not yet acknowledged.
</details>

<details>
<summary>9. What is a Unix Domain Socket (`AF_UNIX`), how do you inspect it, and why is `/var/run/docker.sock` security-critical?</summary>

A **Unix domain socket** (`SOCK_STREAM` or `SOCK_DGRAM` under `AF_UNIX`) is listed with **`ss -xlp`** or **`lsof -U`**. It uses a filesystem path, not an IP address and port, for communication between processes on the same host. Data moves directly between kernel socket buffers, with no TCP/IP headers, checksums or routing. That makes it faster and lower-latency than `127.0.0.1` loopback TCP. Access is controlled by ordinary POSIX file permissions (`chmod` and `chown`) and by `SO_PEERCRED`. Anyone with write access to `/var/run/docker.sock` can tell the Docker daemon to mount `/` into a privileged container. That makes access to `docker.sock` 100% equivalent to `root`.
</details>

<details>
<summary>10. What does `rpcbind` (`TCP/UDP port 111`) do, and when should it be disabled (*How Linux Works*, chapter 10)?</summary>

`rpcbind`, formerly `portmap`, is a directory service for Sun ONC RPC. RPC daemons, such as the legacy NFSv3 `mountd`, `statd` and `lockd`, and NIS, bind to dynamic ports at startup. They register their RPC program number, version and port with `rpcbind` on port `111`. You can query the registrations with `rpcinfo -p`. Modern NFSv4 uses a single static port, `TCP 2049`, and does not need `rpcbind`. Unless the host actively uses NFSv3 or NIS, disable and mask `rpcbind.service` and `rpcbind.socket`. Doing so removes a frequent DDoS amplification and enumeration target.
</details>

<details>
<summary>11. How do you distinguish Physical Link Errors, NIC Ring Buffer Drops, SoftIRQ Backlog Drops, and Socket Buffer Drops across Linux counters?</summary>

- **Physical layer** (a bad cable, a dirty optic, or the wrong FEC): look at `rx_crc_errors` and `rx_frame_errors` in `ethtool -S`, and at the `RX errors` in `ip -s link`.
- **NIC hardware and DMA ring exhaustion** (the NIC received frames faster than the driver replenished its descriptors): look at `rx_missed_errors` and `rx_no_buffer` in `ethtool -S`, and at `RX overruns` and `dropped` in `ip -s link`. The fixes are a larger ring with `ethtool -G`, more RSS queues with `ethtool -L`, and IRQ or NUMA pinning.
- **Kernel SoftIRQ and NAPI starvation**: look at column 2 (`dropped`) and column 3 (`time_squeeze`) in `/proc/net/softnet_stat`. The fixes are `net.core.netdev_budget`, `netdev_max_backlog` and RPS.
- **Transport socket buffer overflow** (a slow application): look at `UdpRcvbufErrors`, `TcpExtListenOverflows` and `TCPRcvPruned` in `nstat -az`.
</details>

<details>
<summary>12. What are the three columns of `/proc/net/softnet_stat` that matter most, and how are they formatted?</summary>

`/proc/net/softnet_stat` has one row per CPU core, and every value is a 32-bit hexadecimal integer. Column 1 is the total number of packets processed by `NET_RX_SOFTIRQ` on that CPU. Column 2, `dropped`, counts packets dropped because that CPU's `input_pkt_queue` exceeded `net.core.netdev_max_backlog`. Column 3, `time_squeeze`, counts how often the NAPI poll loop ran out of its budget before it drained all the queued packets. That budget is set by `net.core.netdev_budget`, which defaults to `300` packets, and by `netdev_budget_usecs`, which is `2000 µs`. Watch column 2 over time, and you can see the drops grow.
</details>

<details>
<summary>13. Explain Brendan Gregg's `USE` Method (`Utilization, Saturation, Errors`) applied to a network interface and its PCIe bus (*Systems Performance*, chapter 10).</summary>

Apply the method to every hardware and software resource on the data path. These include the NIC port RX and TX, the NIC controller ASIC, the PCIe bus, the softirq CPU cores and the socket buffers.

1. **Errors** come first, because they are fast and unambiguous. Check CRC errors, symbol or FEC uncorrectable errors, and TX carrier or timeout errors.
2. **Utilization** is `measured_throughput / negotiated_link_speed`. Also compare it with the PCIe slot bandwidth. A PCIe Gen4 x16 slot delivers only about `252 Gb/s` of usable payload, so it bottlenecks a single `400 Gb/s` NIC at `63%` link utilization. A `400G` NIC needs a PCIe Gen5 x16 slot, at about `504 Gb/s`.
3. **Saturation** shows up in the qdisc backlog and drops (`tc -s qdisc`), the NIC `rx_missed_errors`, the softnet `time_squeeze`, and TCP retransmits.
</details>

<details>
<summary>14. How do you decompose end-to-end request latency in Network Latency Analysis (*Systems Performance*, chapter 10)?</summary>

Break every network call into five measurable intervals, using `curl -w` timing variables and `tcpconnlat`.

1. **DNS resolution time** is `time_namelookup`. Watch for `5 s` resolver timeouts.
2. **TCP three-way handshake time** is `time_connect - time_namelookup`. It takes about `1 RTT`, or `1 s` or `3 s` if SYN retransmits or a backlog overflow occur.
3. **TLS handshake time** is `time_appconnect - time_connect`, which takes about `1` to `2 RTTs`.
4. **Server processing and first-byte latency** (`TTFB` or `TTFT`) is `time_starttransfer - time_appconnect`.
5. **Content transfer duration** is `time_total - time_starttransfer`.
</details>

<details>
<summary>15. How do you read `ss -ti` limiter percentages (`rwnd_limited`, `cwnd_limited`, `sndbuf_limited`, `app_limited`)?</summary>

The Linux TCP stack tracks the fraction of active transmission time, shown as `busy:2300ms`, that a socket spent held back by each constraint.

- **`rwnd_limited`** means the remote receiver's advertised window throttled the socket. The cause is usually a slow receiving application or a small peer `tcp_rmem`.
- **`sndbuf_limited`** means the local send buffer throttled the socket. The `tcp_wmem` setting may be too small for the path's BDP.
- **`cwnd_limited`** means the network congestion window throttled the socket. Packet loss or congestion along the path is the usual cause. A high `retrans:cur/total` points the same way.
- **`app_limited`** means the local application is not feeding data fast enough to fill the pipe.
</details>

<details>
<summary>16. Match the `BCC` / `eBPF` network tools (`tcplife`, `tcptop`, `tcpconnect`, `tcpaccept`, `tcpconnlat`, `tcpretrans`, `tcpdrop`) to what they trace (*Systems Performance*, chapter 10).</summary>

- **`tcplife`** logs one summary line per closed TCP session, with the `PID`, the process `COMM`, the `LADDR:LPORT` and `RADDR:RPORT` pairs, `TX_KB`, `RX_KB` and the `MS` duration. It has low overhead, because it hooks only state changes.
- **`tcptop`** is a live, `top`-style view of TCP send and receive rates in KB/s, grouped by `PID` and process.
- **`tcpconnect`** and **`tcpaccept`** trace every outbound active `connect()` and every inbound passive `accept()`.
- **`tcpconnlat`** measures the time from the `SYN` being sent by `connect()` to the `SYN-ACK` arriving, per process.
- **`tcpretrans`** prints every TCP retransmission and every Tail Loss Probe (`TLP`), with the `PID`, the flow 4-tuple and the TCP state.
- **`tcpdrop`**, or `tracepoint:skb:kfree_skb`, prints the exact kernel stack trace and drop reason whenever the kernel frees or drops a packet.
</details>

<details>
<summary>17. What is Static Performance Tuning (*Systems Performance*, chapter 10), and what configuration items should be audited on a GPU server before running benchmarks?</summary>

Static Performance Tuning checks the configured state of the hardware and the OS against best practice, before any load is applied. On a GPU node, you should verify the negotiated link speed (`400000Mb/s`), the duplex and the FEC with `ethtool`. Confirm an end-to-end jumbo MTU of `9000`. Check the PCIe slot generation and link width with `lspci -vv`, which should show `Speed 32GT/s` for Gen5 and `Width x16`. Confirm that each GPU and its paired NIC share a NUMA node, using `nvidia-smi topo -m` and `/sys/class/net/<if>/device/numa_node`. Audit the NIC ring sizes (`-G`), the RSS queue counts (`-L`), the hardware offloads (`-k`) and the IRQ CPU affinity. Finally, check the `sysctl` socket buffer limits (`rmem_max` and `wmem_max`) and `somaxconn`.
</details>

<details>
<summary>18. What rules must you follow when micro-benchmarking network throughput with `iperf3` or `ib_write_bw` on `100G`–`400G` links?</summary>

Follow four rules. First, pin the benchmark process to CPU cores on the same NUMA node as the NIC, with `numactl --cpunodebind=...` or `taskset -c`. Second, use several parallel streams, such as `iperf3 -P 8` or `-P 16`, or multiple QPs in `ib_write_bw -q 4`, because a single CPU core cannot saturate a 100G to 400G link. Third, test outside loopback. A test to `127.0.0.1`, or to a local IP on the same host, short-circuits the physical NIC and the wire completely. Fourth, calculate the expected goodput first. A `1500` MTU TCPv4 flow gives `1460 / 1538 ≈ 94.9%` of the wire rate. A `9000` MTU flow gives `8960 / 9038 ≈ 99.1%`.
</details>

<details>
<summary>19. Why does running `lsof -i` or `ss -tulpn` as an unprivileged user hide process names (`-p`), and how can you forcibly close a stuck TCP socket without killing the daemon?</summary>

Reading `/proc/<pid>/fd/*` for other users' processes requires `root`, or the `CAP_SYS_PTRACE` or `CAP_DAC_READ_SEARCH` capability. For example, run **`sudo ss -tulpn`** or **`sudo lsof -i -nP`**. The `-nP` flags skip slow DNS and `/etc/services` port-name lookups. To tear down one stuck TCP connection without restarting the server, run **`sudo ss -K dst <peer_ip> dport = <port>`**. That command needs `CONFIG_INET_DIAG_DESTROY`.
</details>

<details>
<summary>20. Walk through the 8-step Top-Down checklist when a remote client cannot connect to a service on a Linux host.</summary>

1. **Process and socket:** run `sudo ss -tulpn`. Is the daemon listening on `0.0.0.0` or `::`, or only on `127.0.0.1`? Is `Recv-Q` smaller than `Send-Q`?
2. **Local versus remote connect:** run `nc -zv 127.0.0.1 <port>` locally, and `nc -zv <host_ip> <port>` from a peer. If you get `Connection refused`, that means a RST. A `timed out` result means a drop.
3. **DNS and proxy environment:** run `getent hosts <name>` and `env | grep -i proxy`.
4. **Routing and `rp_filter`:** run `ip route get <client_ip>` and `ip rule show`.
5. **Firewall and conntrack:** run `sudo nft list ruleset`, check the cloud security groups, and run `conntrack -S`.
6. **Layer 2 neighbor:** run `ip neigh show`. Is the entry `REACHABLE` or `FAILED`?
7. **NIC and counters:** run `ip -br link`, `ethtool <dev>`, `ip -s link` and `nstat -az`.
8. **Packet capture:** run `sudo tcpdump -ni <dev> host <client_ip> and port <port>`.
</details>

## 2.23 Linux networking II: netfilter, nftables, conntrack and NAT

### 1. Netfilter architecture

![Netfilter architecture and conntrack](/img/linux-prelims/67c-netfilter-conntrack.jpg)

*Figure: Netfilter hooks, chains and tables, and connection tracking.*

Suppose a packet arrives at a server and vanishes without an error. To find out where it went, you need to know where the kernel inspects packets. Netfilter is the framework that provides those inspection points, called hooks. Think of them as checkpoints along a corridor. Subsystems such as iptables, nftables, conntrack, NAT, IPVS, SELinux secmark and bridge filters register handlers on a hook, each with a priority. The kernel calls the handlers in order, and each one returns a verdict: accept, drop, queue to userspace, stolen, or repeat/continue. `iptables` and `nftables` are user-space front ends to different kernel implementations of rule evaluation.

There are five IPv4 and IPv6 hooks. Each one is a fixed point in the packet path, and the table below shows when a packet reaches it.

| Hook | iptables chain | Triggered when |
|---|---|---|
| `prerouting` | PREROUTING | Any packet arrives from an interface, before the routing decision (DNAT happens here) |
| `input` | INPUT | The routing decision says the packet is for this host |
| `forward` | FORWARD | The routing decision says to route it to another host |
| `output` | OUTPUT | A locally generated packet leaves a local process, before routing is finalised |
| `postrouting` | POSTROUTING | Any packet is about to leave an interface, after routing (SNAT/masquerade happens here) |

Notice that `prerouting` runs before the routing decision. That is why destination NAT (DNAT) happens there, while source NAT (SNAT) and masquerade happen in `postrouting`, after routing. DNAT has to change the destination before the kernel decides where to send the packet, and SNAT has to wait until the kernel has chosen the outgoing interface.

The path a packet takes depends on where it starts and where it ends. The table lists the hooks each path visits, in order.

| Source → destination | Hooks (in order) |
|---|---|
| Local process → local (loopback) | output, then (re-entering) prerouting? No: output, postrouting, then input after the loopback re-entry (prerouting, input) |
| Local process → external | output, postrouting |
| External → this host | prerouting, input |
| External → external (routed) | prerouting, forward, postrouting |

A host that talks to itself is a special case. Its packet passes through output and postrouting, leaves through the loopback, and re-enters like any other packet. It then hits prerouting and input.

NAT changes the routing decision only at `prerouting`, for DNAT, and at `output`, for locally generated DNAT. Once a packet reaches `input`, no routing decision is made. That is why destination NAT lives in `prerouting` and `output`, and source NAT lives in `postrouting` and `input`.

Reverse-path filtering drops packets that have impossible source addresses, unless you disable it. One example is a source of 127.0.0.1 arriving on an external interface. Another is a source that cannot be reached through the interface it arrived on. Reverse-path filtering is covered in chapter 2.5. Disabling it is risky, because services that trust localhost traffic can then be attacked from the network, and a Kubernetes CVE exploited a similar assumption. Keep `rp_filter` at least in loose mode, and turn on `log_martians` while you investigate.

#### Tables and chains in iptables

Think of a building with several security checkpoints. Some checkpoints only look at the visitor's name on a list. Others check bags. Others write down where the visitor is going. Each checkpoint has its own job, and the order matters, because a visitor who is turned away early never reaches the later desks. The tables work the same way. Each table is a checkpoint with a purpose, and each rule in a chain is a line on the checkpoint's list. Walk one packet through the checkpoints in order and you will see why a rule in one table can be ignored by a rule in another.

iptables groups its rules into tables, and each table has a purpose. A table holds chains, which are either hook points or user-defined chains.

| Table | Purpose | Built-in chains |
|---|---|---|
| `filter` | Accept/drop/reject (default table) | INPUT, FORWARD, OUTPUT |
| `nat` | Address translation (first packet of a flow only) | PREROUTING, INPUT, OUTPUT, POSTROUTING |
| `mangle` | Modify fields (TOS/DSCP, TTL, marks, MSS clamping) | all five |
| `raw` | Exempt from conntrack (`NOTRACK`/`CT --notrack`), early drop | PREROUTING, OUTPUT |
| `security` | SELinux secmark | INPUT, FORWARD, OUTPUT |

Within a hook, the tables run in priority order: raw → mangle → nat(dnat) → filter → security → nat(snat). Each rule has a match, which selects packets, and a target, which says what to do with them. Targets include `ACCEPT`, `DROP`, `REJECT`, `LOG`, `DNAT`, `SNAT`, `MASQUERADE`, `MARK`, `TCPMSS` and `RETURN`, plus a jump to a user chain. Every chain also has a default policy.

Rules are checked one at a time until a terminating target matches. Consider a node with 10,000 rules. A packet that matches only near the end of the list is compared against every rule before it, so the cost grows with the rule count. That is a real problem on Kubernetes nodes with many services, such as kube-proxy in iptables mode.

#### nftables

Picture a kitchen drawer full of single-purpose gadgets, one for each job, and a single tool that replaces all of them. nftables is that single tool. A rule in nftables is written once, in one language, and the kernel compiles it into a small program that runs on every packet. Because the whole ruleset is compiled as one unit, a change can be loaded in one step, so there is no moment when the firewall is half updated. The walkthrough below shows how the parts fit together, starting from the family and working down to a single rule.

nftables needs kernel 3.13+ and is the default in modern distributions. It replaces iptables, ip6tables, arptables and ebtables with one framework and one tool, `nft`. Rules compile to bytecode, which a small virtual machine in the kernel evaluates. The ruleset can be replaced atomically, which means the old rules stay active until the new set is complete, so there is no moment when the firewall is half loaded. The framework also offers efficient hash, rbtree and interval sets, along with maps.

On many systems, the `iptables` binary is really `iptables-nft`, a compatibility layer that translates the old syntax into nftables objects. Check which one you have with `iptables --version`. Legacy and nft variants must not be mixed carelessly.

Five parts make up the nftables model:

- Family: `ip`, `ip6`, `inet` (IPv4 and IPv6 in one table), `arp`, `bridge`, and `netdev` (ingress on an interface, before most of the stack).
- Table: a namespace for chains, sets and maps, such as `table inet filter`.
- Chain: a base chain attaches to a hook with a `type` (filter, nat or route), a `hook` (prerouting, input, forward, output, postrouting or ingress), a `priority` (lower runs earlier) and a `policy`. Regular chains are jump targets.
- Rule: expressions that match and then act, such as `tcp dport 22 ct state new accept`, `ip saddr @blocklist drop`, `counter`, `log prefix "x "`, `limit rate 10/second`, `masquerade`, `dnat to 10.0.0.20:443` and `meta mark set 0x10`.
- Set or map: a collection of addresses, ports or interfaces (`type ipv4_addr; flags interval; timeout 1h`), or a key-to-value map used for DNAT tables and verdict maps.

The commands below cover daily work: listing, loading, adding and deleting rules.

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

Be careful with `flush ruleset`. With a drop policy in place, it can cut off your own SSH session.

#### A default-deny host firewall (server)

Picture an engineer who edits a firewall on a remote server over SSH, adds a drop policy, and loses the session. The server is still running, but nobody can reach it. The safest habit is the one this section keeps returning to: prepare the allow rules first, keep a second session open, and set a timer that undoes the change if you cannot confirm it in time. The ruleset below follows that order, with the allowed traffic placed before the final drop.

Suppose you must lock down a server that is reachable from the network. A default-deny ruleset drops everything, then allows only what you name. It is the difference between a club with a guest list and a club with a list of banned people. Read the ruleset from top to bottom. The early rules carry the common traffic, and the last rule logs and drops whatever is left.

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

Start with a default drop policy and add explicit accepts. Accept loopback and established or related traffic early, because most packets belong to flows that already exist. Drop packets in the invalid state. Never block the ICMP and ICMPv6 types that PMTUD and neighbour discovery need (chapter 2.7). Limit and log your drops, and keep the management allow-list in a named set that configuration management owns.

Test every change with `nft -c -f` first, and keep a second session open. When you edit a remote firewall, add a safety timer, such as `sleep 60 && nft flush ruleset &` or `at`, so that a lockout clears itself.

### 2. Connection tracking (conntrack)

If you run Kubernetes or a NAT gateway, you will eventually read this table. Conntrack is the kernel's table of active flows. It lets netfilter make stateful decisions, and it lets NAT translate replies back to the right client. A bank teller who remembers that you just asked to withdraw money can answer "yes, I was expecting you" when you return, and a conntrack table works the same way for packets. The module is `nf_conntrack`. Each entry stores the original tuple, which is the source, destination, protocol and ports as they arrived. A tuple is simply the set of values that identifies one flow. Each entry also stores the reply tuple, which shows how the reply looks after NAT, along with a state, a timeout, a mark, a zone and counters. Conntrack is required for stateful filtering with `ct state`, for NAT, for kube-proxy in iptables mode, for Docker published ports and for many helpers.

#### States

Think of conntrack states as stages in a visit. A new visitor arrives at the gate and is written in a book, and that is NEW. Once a reply comes back from the house they went to, the visit is known to be real, and the state becomes ESTABLISHED. A reply that belongs to an earlier visit but comes through a different gate is RELATED. A message that matches no visit at all is INVALID. Walk through a simple web request with these four stages in mind, and the rules that mention them will read like plain sentences.

Every entry carries one of the states below. The state tells the firewall where the flow is in its life.

| State | Meaning |
|---|---|
| `NEW` | First packet of a flow; no reply seen |
| `ESTABLISHED` | Traffic seen in both directions |
| `RELATED` | New flow related to an existing one (FTP data connection, ICMP error for an existing flow) |
| `INVALID` | Doesn't match a known flow or violates the state machine (out-of-window TCP, unsolicited ACK); usually drop |
| `UNTRACKED` | Explicitly exempted from tracking (raw/NOTRACK) |
| `DNAT` / `SNAT` (as `ct status`) | The flow has been translated |

Conntrack changes what a firewall has to allow. Without it, a firewall that accepts inbound replies must open ephemeral port ranges for every outbound connection. With conntrack, a rule that says "allow established" is enough, and NAT knows how to map replies back. The state machine follows TCP details such as SYN_SENT, SYN_RECV, ESTABLISHED, FIN_WAIT, CLOSE_WAIT, TIME_WAIT and CLOSE. For UDP it uses a pseudo-state, UNREPLIED, which becomes ASSURED after bidirectional traffic. ICMP is tracked as well.

#### Inspecting and managing

Picture a support engineer who is asked why a particular connection is failing. The engineer looks in the book of open visits, finds the entry, and reads it. The commands in this section are that book. Start with the simplest view, look at one entry in full, and only then change anything. Reading first costs nothing, and it often shows the answer before any change is needed.

When you suspect the table is involved, reach for these commands. Each one answers a different question you may have.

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

Read an entry like this one from left to right: `tcp 6 431999 ESTABLISHED src=10.0.0.5 dst=198.51.100.7 sport=51000 dport=443 src=198.51.100.7 dst=203.0.113.9 sport=443 dport=40001 [ASSURED] mark=0 use=1`. The first tuple is the original direction, as the packet arrived. The second tuple is the reply direction, as it will look on the wire after NAT. Here that means the NAT address 203.0.113.9 and the translated port 40001.

#### Sizing, timeouts and exhaustion

Imagine a busy gateway at night. New connections from many services start to time out, but nobody has changed anything, CPU is low, and the bandwidth graph looks calm. The problem is a table that has quietly filled up. Every flow the gateway handles takes one entry, and entries stay alive for as long as their timeouts allow. When the table is full, the gateway does not tell the client anything. It drops the new connection. The paragraphs below explain what fills the table, how long entries live, and the order in which to fix it.

A conntrack table has a fixed capacity. Entries live in a hash table whose bucket count is set by `nf_conntrack_buckets`, and the total is capped by `nf_conntrack_max`. The module parameter for the bucket count is `hashsize`. Each entry costs roughly 300 to 400 bytes, plus hash overhead.

When the table is full, new connections are dropped silently. The kernel still logs the event, so `dmesg` shows `nf_conntrack: table full, dropping packet`, and `conntrack -S` counts `insert_failed` and `drop`. This is a classic cause of intermittent timeouts on busy NAT gateways and Kubernetes nodes. CPU and bandwidth look fine on a box in this state, which is why the problem is easy to miss.

Here is the timeout arithmetic. The default established timeout is 5 days. In seconds, that is 432,000. Lowering it to 3600 seconds, the value in the sysctl example below, lets idle entries expire 120 times sooner.

When the table fills, work through five remedies in order.

1. Find who creates the flows, using `conntrack -L | awk ... | sort | uniq -c` and `conntrack -E`. Then fix chatty clients, and add connection pooling or keep-alives.
2. Shorten the timeouts. The default `nf_conntrack_tcp_timeout_established` of 5 days is far too long for many workloads, so use values from 600 s to 86,400 s. Set `time_wait` to 30 s, and use 30 s or 120 s for UDP, along with the `generic` timeout.
3. Raise `nf_conntrack_max`, memory permitting. Set the buckets to max/4 to max/8 to limit hash collisions, because each lookup costs O(chain length).
4. Bypass conntrack for traffic that needs neither NAT nor stateful rules. Use `CT --notrack` or `notrack` in the `raw` hook. Typical candidates are east-west storage or RDMA-adjacent traffic, high-rate DNS, and load-balancer VIP traffic. Untracked traffic needs explicit stateless allow rules in both directions.
5. Move to an eBPF datapath that avoids netfilter.

Start with the first remedy, because it addresses the cause. The commands below raise the limits, set the hash size, and exempt a high-rate service from tracking.

```bash
# raise limits persistently
printf 'net.netfilter.nf_conntrack_max=2097152\nnet.netfilter.nf_conntrack_tcp_timeout_established=3600\nnet.netfilter.nf_conntrack_tcp_timeout_time_wait=30\n' | sudo tee /etc/sysctl.d/90-conntrack.conf
echo 262144 | sudo tee /sys/module/nf_conntrack/parameters/hashsize
# nftables: exempt a high-rate service from tracking
nft add table inet raw
nft 'add chain inet raw prerouting { type filter hook prerouting priority raw; }'
nft add rule inet raw prerouting udp dport 53 notrack
```

Helpers, also called ALGs, read application payloads so that conntrack can open expected related flows. They cover FTP, SIP, TFTP and H.323. Since kernel 4.x, automatic helper assignment is disabled by default, so an explicit `ct helper` rule is required, for security. Zones (`ct zone`) separate tracking domains, so overlapping address spaces, such as multi-tenant NAT or VRFs, do not collide.

Watch for asymmetric routing, because it also breaks conntrack. If you run several gateways, requests and replies may take different paths. If requests and replies take different paths through different gateways, the second gateway sees replies without a flow and marks them INVALID. Design NAT gateways with symmetric paths, or share state with `conntrackd`.

#### Conntrack and UDP/DNS races

Walk through the race one step at a time. A client sends two questions to the same resolver at almost the same moment, both from one source port. Each question tries to create the same entry in the table. The first one wins the creation, and the second finds the entry half made and is discarded. The client waits for an answer that never comes, and only the timeout rescues it. The walkthrough shows why the problem only appears under NAT, and why the fixes all try to separate the two questions or to skip the table for them.

Two UDP packets with the same 5-tuple, sent at the same moment, can race to create the conntrack entry through NAT. Take A and AAAA DNS queries sent from one source port as an example. Both ask the same question in two forms, and a resolver library sends them together. One of the two is dropped. On older kernels, this race caused the infamous 5-second DNS timeouts (chapter 2.8), because the client waited the full retry period for an answer that never came. Mitigations include `single-request-reopen`, NodeLocal DNSCache, newer kernels, or `notrack` for DNS. Use `notrack` for DNS only once you have the stateless rules in place.

### 3. NAT in practice

![NAT, Kubernetes hosts, firewall design and netfilter debugging](/img/linux-prelims/67d-nat-k8s-firewall-debug.jpg)

*Figure: NAT in practice, kube-proxy, firewall strategies and debugging netfilter.*

Consider a team that changes a NAT rule in the morning and sees no effect on connections already open. The change is correct. It applies only to new flows, because the mapping for each open flow was written into conntrack when that flow began. Once you know that, NAT stops being magic. It becomes a set of decisions taken at the start of each flow and remembered afterwards, and that memory is why the sections below worry so much about ports and tables.

NAT mechanics were introduced in chapter 2.9. This section covers the Linux specifics.

Only the first packet of a flow traverses the nat table. The translation is then stored in conntrack and applied automatically to every later packet, in both directions. So changing a NAT rule does not affect existing flows until their entries are deleted or expire, for example with `conntrack -D`. The NAT rule is only consulted when a flow begins, so it is easy to fix a rule, see no improvement, and wrongly conclude that the fix did not work.

Choose the SNAT form with care. `snat to 203.0.113.9` uses a static address, which is cheaper. `masquerade` uses the dynamic address of the interface, and it flushes conntrack entries when the interface goes down. For a pool of addresses, use `snat to 203.0.113.9-203.0.113.12 persistent` or `fully-random`. Add `--to-ports 10000-60000` to restrict the port range.

Port exhaustion is easy to underestimate, so work through the arithmetic. A single source address can use about 64k ports per destination address and port. Suppose thousands of containers connect through one gateway IP to one database IP and port. All of them share that pool, and when it runs out, connects time out with "SNAT port exhaustion". The symptoms are connect timeouts and a rising `insert_failed` counter. You can fix this by adding more SNAT addresses in a round-robin pool, or by using connection pooling such as PgBouncer or HTTP keep-alive. You can also reduce TIME_WAIT on the gateway, spread connections across destinations, or avoid NAT entirely with routable pod IPs or private endpoints.

Port forwarding with DNAT needs a matching `forward` accept. Hairpin traffic, which loops back through the same NAT box, needs SNAT or masquerade (chapter 2.9). The `ct status dnat` match picks out translated flows.

For load-balanced services, source address preservation avoids SNAT altogether. Kubernetes `externalTrafficPolicy: Local` and DSR both do this. NAT66 and NAT64 are possible but rare, because IPv6 normally needs no NAT.

The order of operations decides what each rule sees. The sequence is raw (notrack), conntrack, mangle prerouting, nat dstnat, routing, filter forward, mangle forward and nat srcnat. The forward chain sees post-DNAT destination addresses. To match the address from before NAT, use `ct original daddr`.

Before you change a NAT rule on a live gateway, decide whether existing flows must move too. They will keep the old translation until their entries are deleted.

### 4. Container and Kubernetes hosts

Picture a host where three different tools all believe they own the firewall. The container runtime wrote its rules first, the cluster's proxy added thousands more, and the administrator added a few of their own. A packet now passes through all of them, and the order is not obvious from any one file. This section explains which tool writes which chain, and how to read the combined result without breaking the parts that the other tools depend on.

Container hosts are where most surprises happen, because the runtime writes firewall rules that you did not. You install a firewall, test it, and later find that a port you never opened is reachable. Docker creates the `docker0` bridge. It adds a `DOCKER` nat chain for DNAT of published ports, and a `DOCKER-USER` chain for your own rules, which is evaluated first in FORWARD. It also adds `DOCKER-ISOLATION-*` chains and a masquerade rule for the bridge subnet. Docker sets the FORWARD policy to DROP and enables `ip_forward`. Because Docker inserts its rules ahead of them, it bypasses ufw and firewalld rules for published ports. Put restrictions in `DOCKER-USER`, or bind published ports to a specific address, such as `-p 127.0.0.1:8080:80`. Check the result with `iptables -t nat -S DOCKER`.

kube-proxy in iptables mode programs `KUBE-SERVICES`, `KUBE-NODEPORTS`, `KUBE-SVC-*`, `KUBE-SEP-*`, `KUBE-MARK-MASQ`, `KUBE-POSTROUTING` and `KUBE-FORWARD`. Each `KUBE-SVC-*` chain belongs to one Service and uses probabilistic jumps to balance load. Each `KUBE-SEP-*` chain performs the DNAT for one endpoint. Every packet sent to a ClusterIP walks these chains. With thousands of Services, you get thousands of rules, slow rule updates that need a full resync, and rising CPU at scale. IPVS mode uses kernel hash tables with real schedulers instead. The Cilium eBPF kube-proxy replacement programs maps instead. To debug one Service, run `iptables-save | grep KUBE-SVC-xxx`, `ipvsadm -Ln`, `conntrack -L | grep <clusterIP>` and `kubectl get endpointslices`.

CNIs implement NetworkPolicy through iptables or ipset chains (Calico uses `cali-*`), through nftables, or through eBPF in Cilium. The host firewall must still allow the own traffic of the CNI. That includes VXLAN on UDP 4789 and 8472, BGP on 179, IPIP as protocol 4, Typha, health checks, and node-to-node pod traffic.

Some rules are easy to break by accident. Do not run a firewalld or ufw reload, or `iptables -F`, on a Kubernetes node until you know what it deletes. Prefer tools that preserve chains they do not own. Keep host rules in a separate nftables table, because nft tables coexist, and keep them out of the iptables tables that kube-proxy owns. Also remember that nft and iptables-legacy rule sets are separate, and both are evaluated.

Some traffic never reaches netfilter at all. Cilium attaches eBPF programs at the XDP and TC hooks, so it performs load balancing and policy before netfilter. It can run many flows without conntrack, because it keeps its own maps. For GPU and RDMA traffic, the fast path uses the NIC and bypasses the kernel stack entirely, as RoCE does. Host netfilter never sees that traffic, so apply isolation at the switch or the NIC instead (chapter 2.21).

On a Kubernetes node, put your own rules in their own nftables table, and leave the chains of kube-proxy alone.

### 5. Firewall design strategies

Imagine a team that has grown its firewall one emergency rule at a time for five years. Nobody knows why half the rules exist, and every change feels risky. The strategies below are the habits that stop that growth. They ask you to design the zones first, decide the policy, keep the rules in version control, and test every change on a copy. The practice is slower in the first week and far faster in the second year.

A firewall is easiest to keep safe when it is designed, not accumulated. Start with the policy. Deny inbound and forwarded traffic by default, then allow only the services you need, from the sources that need them. On sensitive hosts, allow outbound traffic selectively too. GPU nodes, for example, need egress allow-lists for package mirrors, registries, NTP, DNS and monitoring.

Give the structure the same care. Use a separate chain for each zone, such as `mgmt`, `fabric`, `storage` and `tenant`. Use sets for host groups. Interface matches with `iifname` need care, because interface names can change. Generate rules from inventory with templates, such as Ansible, rather than editing them by hand.

Very high-rate flows, such as storage or DNS servers, are the exception to stateful rules. For those, use `notrack` with stateless rules, or move the filtering to switch ACLs or to NIC and DPU firewalls.

Order matters for speed. Put the highest-hit rules first, which is usually the established and related accept. Use sets and maps instead of long lists. Drop obvious garbage early, in `ingress`, `netdev` or `raw prerouting`. Avoid per-rule logging at line rate, and use `limit` to keep log volume down.

For visibility, use rate-limited `log` with a prefix, and a `counter` on each rule. Ship the logs to your central logging system. `ulogd` or NFLOG give you structured logs. Metrics come from `nftables_exporter` or `node_exporter`, which exposes the nf_conntrack statistics.

Change safety comes from process. Keep rulesets in version control, check them with `nft -c`, and test them on staging and canary hosts first. Keep out-of-band access, use automatic rollback timers, and document the owner and the reason for each rule.

Flowtables handle the hardware side. A `flowtable` offloads established forwarded flows to a software fast path, and to hardware on supported NICs and switches. Long flows then bypass most of netfilter. Use `flow add @ft` to add a flow to the table. For OVS and offload work, `ethtool -K eth0 hw-tc-offload on` and TC flower are the relevant tools.

For DDoS-rate filtering, look at eBPF or XDP firewalls, such as Cilium, Katran or custom XDP drop programs. They can handle millions of packets per second per core. Cloud security groups, cloud network firewalls and hardware ACLs on switches are other options.

Decide which layer owns each rule, whether switch, NIC or host, before you write the first one.

#### Default-deny rules, step by step

A firewall is safest when it allows only what you trust. The classic iptables walk-through below builds that stance one rule at a time, so you can see why each rule is needed. Start by changing the INPUT chain policy so that unmatched traffic is dropped:

```
# iptables -P INPUT DROP
```

Allow ping and other ICMP traffic:

```
# iptables -A INPUT -p icmp -j ACCEPT
```

Make sure your host still receives packets sent to 127.0.0.1 and to its own address. Assuming the address of your host is `my_addr`:

```
# iptables -A INPUT -s 127.0.0.1 -j ACCEPT
# iptables -A INPUT -s my_addr -j ACCEPT
```

WARNING: do not run these commands one by one on a machine you reach only remotely. The first DROP blocks you at once, and you may need a reboot to regain access. If you control the whole subnet, use it in place of `my_addr`, such as `10.23.2.0/24`.

Your host still needs outbound TCP. Every TCP connection starts with a SYN packet, so accepting every TCP packet that is not a SYN lets your host open connections while blocking new inbound ones. The `!` means negation, so `! --syn` matches any non-SYN packet:

```
# iptables -A INPUT -p tcp '!' --syn -j ACCEPT
```

If you use remote DNS over UDP, accept replies from each name server listed in `/etc/resolv.conf`. Replace `ns_addr` with the address of the server:

```
# iptables -A INPUT -p udp --source-port 53 -s ns_addr -j ACCEPT
```

Finally, allow SSH from anywhere:

```
# iptables -A INPUT -p tcp --destination-port 22 -j ACCEPT
```

These settings suit many situations, especially a broadband host that an intruder might port-scan. On a router, use the FORWARD chain instead, with source and destination subnets. For complex setups, a tool such as Shorewall can help. The key idea is to permit only what you accept, rather than hunting for bad traffic.

#### Rule order and the first match

Walk through one packet against a short chain, the way the kernel does. It reads the first rule. If the rule matches, the kernel obeys it and stops reading. If the rule does not match, the kernel moves on to the next line. This simple loop explains why a broad drop near the top can hide a narrow accept further down. The example below builds that situation one line at a time, so you can see the moment the accept stops working and the reason why.

The kernel reads a chain from top to bottom and uses the first rule that matches. That one fact explains most "my rule does not work" stories. Start with one rule that drops a noisy host:

```
# iptables -A INPUT -s 192.168.34.63 -j DROP
```

`-A INPUT` appends the rule to the INPUT chain. `-s` sets the source address, and `-j DROP` discards matching packets. Later, you also block TCP port 25 from a whole subnet:

```
# iptables -A INPUT -s 192.168.34.0/24 -p tcp --destination-port 25 -j DROP
```

Then a colleague at `192.168.34.37` says she cannot email you. You append an accept rule for her, and it does not work, because the subnet rule above it matches first. The chain now reads:

```
Chain INPUT (policy ACCEPT)
target prot opt source destination
DROP all -- 192.168.34.63 anywhere
DROP tcp -- 192.168.34.0/24 anywhere tcp dpt:smtp
ACCEPT all -- 192.168.34.37 anywhere
```

The fix is to move the accept rule up. Delete rule 3 with `iptables -D INPUT 3`. Then insert the rule at the top with `iptables -I INPUT -s 192.168.34.37 -j ACCEPT`. To insert at another position, give the number first, as in `iptables -I INPUT 4 ...`.

Each chain also has a default policy for packets that no rule matches. ACCEPT lets them through, and DROP discards them. Set a policy with `iptables -P`. View the current rules with `iptables -L`.

### 6. Debugging netfilter

Picture a packet that reaches the host, is accepted by the network card, and never appears in the application log. Somewhere between the wire and the socket, a rule discarded it. The work in this section is a search for that rule. Counters tell you which rules matched at all. The trace tells you which rule made the decision for one packet. Read the three stories below first, so the commands feel like tools you have already seen used.

When a packet goes missing, your job is to find the rule that touched it. Start with counters, which show which rules matched. Then trace one packet through the hooks. The commands below follow that order.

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

Here are three cases where this sequence found the problem. In the first, a packet appeared on `eth0` but never reached the application, even though routing was correct. Enabling TRACE showed the packet passing prerouting and entering input, then hitting rule #45 in the filter table. That rule was a stale DROP inserted by an automation job.

In the second, replies from a backend never reached the client. The default gateway of the backend was not the NAT box, so the connection showed as INVALID or untracked on the return path.

In the third, new connections stalled while `conntrack -C` equalled `nf_conntrack_max`. Check that count against the maximum first whenever new connections stall.

### 9. Common mistakes

Picture an engineer who wants to be careful. They write a new rule, test it from their own laptop, see it work, and push it to every node at once. Later that week, a host behind a different network cannot reach its database, and nobody connects the two events for hours. The mistakes below are the quiet habits behind stories like that one. Read them as a short checklist before every firewall change.

Each of these mistakes appears in the sections above. Check a change against this list before you apply it.

- Locking yourself out over SSH by setting policy drop before adding the allow rule, with no rollback timer.
- Flushing rules on a Docker or Kubernetes host, or mixing the iptables-legacy and nft backends.
- Allowing ESTABLISHED but forgetting the INVALID drop and the ICMP and ICMPv6 requirements for PMTUD and ND.
- Assuming a changed NAT rule affects existing connections.
- Ignoring conntrack capacity until the table is full, or keeping the default 5-day established timeout.
- Putting NAT rules in the wrong hook or priority, or filtering on post-NAT addresses by accident.
- Writing long linear rule lists, or logging every drop at line rate.
- Believing the host firewall protects RDMA traffic, which it does not.

### 10. Interview angles

You may hear these questions in an interview. Each one asks you to explain a mechanism, not just name a command. For each question, start with the hook or table involved, then state the consequence.

- "Draw the netfilter hooks and the path of a forwarded packet. Where do DNAT and SNAT occur and why there?"
- "iptables vs nftables: what changed and why does it matter at scale?"
- "What is conntrack? What do ESTABLISHED, RELATED and INVALID mean? What happens when the table is full?"
- "Pods time out connecting to an external DB through a NAT gateway. What do you check?" (SNAT port exhaustion, conntrack, MTU, DNS.)
- "How does kube-proxy implement Services in iptables mode? What are the scaling limits and alternatives?"
- "How would you trace which rule drops a packet?"
- "Explain default deny and stateless vs stateful rules; how would you firewall a GPU node?"
- "How do you bypass conntrack and why would you?"

### Checkpoint questions (20)

<details>
<summary>1. Name the five Linux `netfilter` hooks and state which hooks a local-in, local-out, forwarded, and loopback packet traverse (*Networking and Kubernetes*, chapter 2).</summary>

The five hooks are **`prerouting`**, **`input`**, **`forward`**, **`output`**, and **`postrouting`**.

- **External to local process**: `prerouting`, then the routing decision selects local, then `input`.
- **Local process to external**: `output`, then `postrouting`.
- **External to external (routed or forwarded)**: `prerouting`, then the routing decision selects forward, then `forward`, then `postrouting`.
- **Local process to local process (loopback `lo`)**: `output`, then `postrouting`, then loopback re-entry, then `prerouting`, then `input`.
</details>

<details>
<summary>2. In what priority order are `iptables` tables (and `netfilter` subsystems) visited at a hook, and what IP address does the `forward` filter chain see after `DNAT`?</summary>

From the lowest priority number (earliest) to the highest (latest): **`raw` (`-300`)**, **`conntrack` (`-200`)**, **`mangle` (`-150`)**, **`nat` dstnat/DNAT (`-100`)**, **`filter` (`0`)**, **`security` (`50`)**, and **`nat` srcnat/SNAT (`100`)**.

DNAT runs in `prerouting` at priority `-100`, before the routing decision and before `forward` (priority `0`). So rules in the `forward` filter chain see the new post-DNAT destination IP and port. To match the original pre-DNAT VIP in `nftables`, use `ct original daddr` or `ct status dnat`.
</details>

<details>
<summary>3. What is a Martian packet, and why is disabling `rp_filter` on `127.0.0.0/8` dangerous (*Networking and Kubernetes*, chapter 2)?</summary>

A **Martian packet** arrives on an interface with a bogon or impossible source or destination IP. Examples are `127.0.0.1` arriving on a physical Ethernet NIC from the wire, or a source IP that fails Reverse-Path Filtering (`rp_filter`).

If `rp_filter` or `route_localnet` is misconfigured to accept external packets addressed to `127.0.0.1`, an attacker on the LAN can reach daemons bound to `127.0.0.1`. Those daemons assume that "localhost" means only local processes. Set `net.ipv4.conf.all.log_martians = 1` when you audit.
</details>

<details>
<summary>4. What are the five `iptables` tables (`filter`, `nat`, `mangle`, `raw`, `security`) and their purposes?</summary>

- **`filter`**: the default table for packet filtering, with `ACCEPT`, `DROP` and `REJECT` in `INPUT`, `FORWARD` and `OUTPUT`.
- **`nat`**: translates addresses and ports on the first (`NEW`) packet of a flow, in `PREROUTING`, `INPUT`, `OUTPUT` and `POSTROUTING`.
- **`mangle`**: modifies headers, such as `TOS`/`DSCP`, `TTL`, `fwmark`, and `TCPMSS --clamp-mss-to-pmtu` across all five hooks.
- **`raw`**: runs before `conntrack`, in `PREROUTING` and `OUTPUT`. It exempts traffic from connection tracking (`-j CT --notrack`) or drops floods early.
- **`security`**: applies Mandatory Access Control labels, such as the `SELinux` `secmark`.
</details>

<details>
<summary>5. What five architectural improvements does `nftables` make over legacy `iptables`?</summary>

1. A single CLI (`nft`) and the `inet` family, which covers IPv4 and IPv6, plus `arp`, `bridge` and early `netdev` `ingress`. This replaces four separate tools: `iptables`, `ip6tables`, `arptables` and `ebtables`.
2. Built-in O(1) and O(log n) sets, maps and verdict maps (`vmap`). Matching 50,000 IPs or Services takes one lookup, not 50,000 linear rule evaluations.
3. True atomic ruleset replacement (`nft -f`), without lock contention.
4. Multiple independent tables per hook, so host firewall tables and container or CNI tables do not overwrite each other.
5. Fast-path `flowtable` offload (`flow add @ft`), which bypasses the filter path for established forwarded flows.
</details>

<details>
<summary>6. What is the difference between `iptables-legacy` and `iptables-nft`, and why must you never mix them carelessly on a node?</summary>

Modern distributions ship two binaries behind the `iptables` command. Check which one you have with `iptables --version`. `iptables-legacy` programs the old `xtables` kernel API. `iptables-nft` translates `iptables` commands into nftables kernel bytecode.

Both subsystems can be active in the kernel at the same time. If an admin writes rules with `iptables-legacy` while kube-proxy or Docker uses `iptables-nft`, `iptables -L` from one binary will not show the rules the other one programmed. That causes invisible drops.
</details>

<details>
<summary>7. In a default-deny `nftables` `input` chain, why must `iif lo accept`, `ct state invalid drop`, and `ct state established,related accept` appear at the very top of the chain?</summary>

Over 99% of packets in a normal TCP/UDP flow are established data and ACK packets, sent after the initial `SYN`. Putting `iif lo accept`, `ct state invalid drop` and `ct state established,related accept` first means almost every legitimate packet is accepted in O(1) time.

Only the first `NEW` packet of a connection walks the port and set allow-list rules below.
</details>

<details>
<summary>8. Define the five `nf_conntrack` states (`NEW`, `ESTABLISHED`, `RELATED`, `INVALID`, `UNTRACKED`).</summary>

- **`NEW`**: the first packet of a flow, such as a TCP `SYN` or the first UDP datagram. Conntrack has not yet seen a reply in the reverse direction.
- **`ESTABLISHED`**: conntrack has seen valid packets in both the original and reply directions.
- **`RELATED`**: a new flow logically tied to an existing `ESTABLISHED` flow. The main examples are ICMP and ICMPv6 error messages, such as `Fragmentation Needed` or `Packet Too Big`, and `Time Exceeded`, that quote an active flow's header. Helper-tracked FTP and SIP data channels also count.
- **`INVALID`**: a packet that breaks the protocol state machine or matches no known flow. An example is an unsolicited TCP `ACK` or `RST`, or an out-of-window segment, often caused by asymmetric routing. Always `drop` it.
- **`UNTRACKED`**: exempted from connection tracking in the `raw` hook with `notrack`.
</details>

<details>
<summary>9. What happens when the Linux `nf_conntrack` table fills up, how do you diagnose it, and what are the five ordered remedies?</summary>

When `nf_conntrack_count` reaches `nf_conntrack_max`, the kernel silently drops all new connections. It prints `nf_conntrack: table full, dropping packet` in `dmesg` or `journalctl -k`, and it increments `insert_failed` and `drop` in `sudo conntrack -S`.

Fix it in this order:

1. Identify the top flow creators with `sudo conntrack -L` or `conntrack -E`, and fix unpooled chatty clients.
2. Shorten conntrack timeouts. The main one is `net.netfilter.nf_conntrack_tcp_timeout_established`, whose default is 5 days, or 432,000 s. That is far too long, so lower it to 3600 s. Also lower `tcp_timeout_time_wait`, which is 30 s.
3. Raise `nf_conntrack_max`, for example to `2097152`. Each entry costs about 350 bytes, which is roughly `700 MiB` of RAM. Scale `hashsize` (`nf_conntrack_buckets`) to `max / 4` or `max / 8`, which gives `262144`, so hash chains stay O(1).
4. Bypass conntrack with `notrack` for high-rate stateless traffic, such as DNS or storage.
5. Move to an eBPF datapath, such as Cilium.
</details>

<details>
<summary>10. How do you exempt a high-rate service (like UDP port 53 DNS) from `conntrack` in `nftables`, and what rule must you remember to add when you use `notrack`?</summary>

Create a chain at priority `raw` (`-300`, which runs before conntrack at `-200`) in both `prerouting` and `output`. Apply `notrack` there, for example `udp dport 53 notrack` and `udp sport 53 notrack`.

Untracked packets do not match `ct state established,related accept`. So you must also add explicit stateless `accept` rules in your `filter` `input`, `output` and `forward` chains for both directions of that traffic. Otherwise the filter chain drops it.
</details>

<details>
<summary>11. Why does editing or deleting a `NAT` rule in `nftables`/`iptables` NOT change the translation of already-established connections?</summary>

The `nat` chains (`prerouting`, `output`, `postrouting`) are evaluated only on the first `NEW` packet of a flow. Once the translation is recorded in the `nf_conntrack` entry, conntrack translates every later packet directly, without consulting the `nat` ruleset.

To make an existing flow, such as a long-lived UDP stream or keep-alive connection, use an updated NAT rule, flush its conntrack entry with `sudo conntrack -D -s <ip>`.
</details>

<details>
<summary>12. What are `conntrack` Helpers (`ALGs`) and `conntrack` Zones (`ct zone`)?</summary>

- **Helpers (`ALGs`)**: kernel modules, such as `nf_conntrack_ftp`, `tftp` and `sip`, that inspect control payloads and open `RELATED` pinholes for secondary data connections. Since Linux 4.7+, automatic helper assignment is disabled by default (`nf_conntrack_helper = 0`), because spoofed payloads could trick helpers into opening firewall ports. You must attach helpers explicitly with `ct helper` rules.
- **Zones (`ct zone set <id>`)**: partition the conntrack table into isolated virtual namespaces, so overlapping IP addresses from different tenants or VRFs on one host never collide.
</details>

<details>
<summary>13. Why does `docker run -p 8080:80` bypass `ufw` or host `INPUT` firewall rules, and how do you restrict access to Docker-published ports?</summary>

When Docker publishes a container port with `-p 8080:80`, it inserts a DNAT rule in `PREROUTING`, in the `DOCKER` chain. That rule rewrites the destination IP to the container's bridge IP, such as `172.17.0.x:80`.

Because DNAT changes the destination before routing, the packet takes the `FORWARD` hook instead of the host's `INPUT` hook, where `ufw` host rules live. Docker also places its `DOCKER` chain late in `FORWARD`.

To restrict access, do one of two things. Bind published ports to localhost with `-p 127.0.0.1:8080:80`. Or place your filter rules in the `DOCKER-USER` chain, which Docker evaluates at the very top of `FORWARD`, before its own rules.
</details>

<details>
<summary>14. How does `kube-proxy` in `iptables` mode program a Kubernetes `Service` with 4 Pod endpoints?</summary>

In nat `PREROUTING` and `OUTPUT`, kube-proxy jumps to `KUBE-SERVICES`. That chain matches the Service `ClusterIP:port` and jumps to `KUBE-SVC-<hash>`.

Inside `KUBE-SVC-<hash>`, four sequential rules use the `statistic` module (`--mode random --probability 0.25`, `0.3333`, `0.50`, and `1.0`). Each rule gives an exact `1/4` (`25%`) chance of jumping to its endpoint chain, `KUBE-SEP-<hash>`. That chain runs `-j DNAT --to-destination <pod_ip>:<port>`. It also marks hairpin and external traffic with `KUBE-MARK-MASQ`, for `MASQUERADE` in `POSTROUTING`.
</details>

<details>
<summary>15. Why must you NEVER run `nft flush ruleset` or `iptables -F` on a running Kubernetes or Docker node?</summary>

Either command wipes out every `KUBE-SERVICES`, `KUBE-FORWARD`, `DOCKER` and CNI (`cali-*` or `cilium_*`) chain in the kernel. That breaks all Kubernetes `ClusterIP` Services, Pod egress NAT and `NetworkPolicy` enforcement across the node. The breakage lasts until kube-proxy, the CNI daemonset and `dockerd` or `containerd` are restarted.

Put custom host firewall rules in a dedicated `nftables` table, such as `table inet host_firewall { ... }`. Then flush only that table, with `nft flush table inet host_firewall`.
</details>

<details>
<summary>16. Does a Linux host firewall (`nftables` / `iptables`) filter `RoCEv2` or `InfiniBand` `GPUDirect RDMA` traffic?</summary>

**No.** True RDMA, meaning `ibverbs` and GPUDirect RDMA over InfiniBand or RoCEv2 hardware offload, bypasses the Linux kernel networking stack and `netfilter` hooks completely. Packets travel directly between GPU HBM or host pinned memory and the NIC ASIC over PCIe DMA.

Only the initial TCP socket bootstrap, and non-offloaded control packets, traverse `netfilter`. Enforce RDMA security with InfiniBand `P_Key`s, switch ACLs or VRFs, or BlueField DPU hardware firewalls.
</details>

<details>
<summary>17. How do `nftables` `flowtable`s accelerate packet forwarding on a Linux router or firewall?</summary>

Once a forwarded TCP or UDP connection reaches the `ESTABLISHED` state (`ct state established`), the rule `flow add @ft` inserts the flow's 5-tuple, next-hop MAC and outgoing interface into an `nftables` `flowtable`.

Later packets of that flow are matched at the ingress hook right after the driver. They go straight to the egress NIC queue, or into switch or SmartNIC hardware with `flags offload`. They skip `prerouting`, the routing table lookup, `forward` and `postrouting` entirely.
</details>

<details>
<summary>18. Walk through how to trace a single dropped packet rule-by-rule using `nft monitor trace`.</summary>

1. Create a temporary trace table and a chain at priority `-300`, which runs before `raw` and `conntrack`:
`sudo nft add table inet trace_t`
`sudo nft 'add chain inet trace_t pre { type filter hook prerouting priority -300; }'`
2. Add a narrow rule that matches only your test packet and sets **`meta nftrace set 1`**:
`sudo nft add rule inet trace_t pre ip saddr 10.0.0.5 tcp dport 443 meta nftrace set 1`
3. Run **`sudo nft monitor trace`** while you send one test packet. The kernel prints every hook, table, chain, rule expression and verdict (`accept`, `jump`, `drop`) the packet hits. That pinpoints the exact offending rule. Clean up with `sudo nft delete table inet trace_t`.
</details>

<details>
<summary>19. What is the safest way to apply a new `nftables` ruleset on a remote server over SSH without locking yourself out?</summary>

1. Check the file's syntax first with `sudo nft -c -f /etc/nftables.conf`.
2. Keep a second active SSH session open, and verify out-of-band BMC or serial console access.
3. Start an automatic rollback timer in the background before you apply anything: `sudo sh -c 'sleep 60 && nft -f /etc/nftables.backup' &`. Then apply the new ruleset with `sudo nft -f /etc/nftables.conf`. Verify that you can open a new SSH connection, and only then kill the `sleep` rollback job.
</details>

<details>
<summary>20. Where in `netfilter` should you drop high-rate DDoS or bogon packets for maximum single-host performance?</summary>

The earlier you drop a packet, the less CPU and memory the kernel spends on it.

1. Fastest: a NIC hardware ACL, or XDP (`eBPF` in the driver RX ring), before `sk_buff` allocation (`> 10 Mpps/core`).
2. Second fastest: the `nftables` `netdev` family `ingress` hook, which runs right after driver RX, before L3 routing or `conntrack`.
3. Third: `raw` `prerouting` (`priority -300`) with `drop`, which avoids allocating a `conntrack` entry for flooded SYN or UDP packets.
</details>

## 2.24 Linux networking III: policy routing, VRF, bonding, MTU, NIC and stack tuning

### 1. Policy routing

![Policy routing, VRF, bonding and MTU design](/img/linux-prelims/67e-policy-routing-bonding-mtu.jpg)

*Figure: Policy routing and VRF, bonding operations, and MTU design.*

Picture a house with two front doors, one on a quiet lane and one on a main road. A visitor who rings the main-road bell should be sent home along the main road, not the lane. A server with two network cards is in the same position. A reply has to leave by the card the request arrived on, and the normal routing table, which looks only at the destination, cannot remember which door the visitor used. Policy routing adds that memory. The rest of this section shows how to write it down.

Normal routing looks only at the destination. That works for most traffic, but a server with two NICs often needs more. Imagine a house with two front doors, one on a quiet street and one on a main road. A visitor who rings the main-road bell should be sent home along the main road, and a destination-only rule has no way to remember which door they used. **Policy-based routing (PBR)** adds selectors. The kernel first checks a prioritised list of **rules** (`ip rule`). Each rule chooses which routing table to use, based on source address, destination, input interface, TOS/DSCP, fwmark, UID/GID range, IP protocol and ports. After a rule picks the table, the kernel does the longest-prefix lookup in that table.

The first command below prints the rule list the kernel checks. The second shows which name maps to which table number.

```bash
ip rule show
# 0:      from all lookup local
# 32766:  from all lookup main
# 32767:  from all lookup default
cat /etc/iproute2/rt_tables              # name ↔ number map for tables (255 local, 254 main, 253 default) ; add your own
```

Rules are checked in order until one yields a route. Each rule has match fields: `from`, `to`, `iif`, `oif`, `tos`, `fwmark`, `uidrange`, `ipproto`, `sport` and `dport`. Its action can be `lookup <table>`, `blackhole`, `unreachable`, `prohibit` or `goto`. The `priority N` value sets the order, and a lower number is evaluated first.

#### Fixing multi-homed asymmetric routing

Walk through the failure the way the packets do. A request comes in on the storage card. The server answers using the default route, which points out of the management card. The reply leaves with the storage address as its source, but from the wrong door. The router upstream sees an address on a port where it does not belong, and it drops the reply. The client waits, retries, and gets nothing. The steps below undo that chain, one link at a time, so each command can be checked against the packet it is meant to change.

Consider a server with `eth0` at 10.0.0.5/24, whose default gateway is 10.0.0.1. Its second NIC, `eth1`, is 192.168.1.5/24 for storage, with gateway 192.168.1.1. A client on a remote storage subnet connects to 192.168.1.5. The request arrives on `eth1`, but the reply is routed by destination. The default route of the main table points out `eth0`, and the reply keeps source 192.168.1.5. The upstream router at 10.0.0.1 sees a packet from 192.168.1.5 on the wrong VLAN and drops it, because of unicast reverse path forwarding. Or the client drops a reply that arrives from an unexpected path. The symptom is maddening: the connection starts, the first packet is seen, and everything after it times out.

The fix gives each NIC its own routing table, and then selects that table by **source address**. A reply carries the address of the NIC it should leave through, so the rule says: packets from this address use this table.

```bash
echo "200 storage" | sudo tee -a /etc/iproute2/rt_tables
sudo ip route add 192.168.1.0/24 dev eth1 src 192.168.1.5 table storage          # connected route in the table
sudo ip route add default via 192.168.1.1 dev eth1 table storage                  # that table's own default
sudo ip rule add from 192.168.1.5/32 lookup storage priority 1000
ip route get 10.50.0.9 from 192.168.1.5 iif lo          # verify: shows via 192.168.1.1 dev eth1
```

The last command confirms the fix. It should show the route via 192.168.1.1 on `eth1`.

Two more settings help on a multi-NIC host. Set `rp_filter` to 2 (loose) or 0, as chapter 2.5 explains. Then set `arp_ignore=1` and `arp_announce=2`, so each NIC answers ARP only for its own addresses. On a GPU node with eight NICs, script the table and rule creation from inventory, with table = 100 + rail index, rather than typing each one.

#### Netplan / NetworkManager / networkd persistence

Picture a server that works perfectly after you type the routes by hand, and then comes back from a reboot with none of them. The change was real but temporary, because nothing wrote it down where the boot process reads it. The examples below show the same routes written into three different managers. Choose the one your machine already uses, and write the change there before you rely on it.

Commands you type stay in effect only until the next reboot. To keep the same routes and rules, write them into the network configuration. The examples below show Netplan, NetworkManager and systemd-networkd.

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

The Netplan file declares the same table, route and rule as the commands above. The NetworkManager command and the networkd lines do the same job in their own syntax.

### 3. Bonding operations

Picture two network cables tied together so that they behave like one thicker cable. Traffic flows along both cables, and if one breaks, the other keeps the link alive. That is a bond. The operating questions are practical ones. Are both cables really in the same bundle? Does the switch on the far end agree? Does one busy flow stay on one cable, or does it spread? The walkthrough below asks those questions in order, so that a bond that looks healthy is also a bond that is working.

How do you know a bond is really working? A bond can show "up" and still use only one of its links, or hold two links that are bundled to different partners. Mode choices and hashing are covered in chapter 2.12. This section covers the operational view: what to read on the host, what to test, and what to confirm on the switch.

Start with the authoritative state file, and then check each interface.

```bash
cat /proc/net/bonding/bond0                       # authoritative state: mode, hash policy, MII status, slaves, aggregator IDs, LACP partner
ip -d link show bond0 ; ip -br link show master bond0
ethtool bond0 ; ethtool ens1f0 ; ethtool ens1f1   # speeds must match
sudo ip link set ens1f0 down ; ping -i 0.1 <peer>  # failover test: count lost pings, then bring it back
tcpdump -ni ens1f0 ether proto 0x8809              # LACPDUs (slow protocols)
watch -n1 "cat /sys/class/net/bond0/bonding/ad_aggregator; cat /sys/class/net/bond0/bonding/slaves"
```

The `watch` line shows how the aggregator and the members change while a test runs. The `ethtool` lines confirm that the member speeds match.

After any change, check the bond against this list. Every slave should sit in the same **Aggregator ID**, with a non-zero partner MAC. A slave in a different aggregator is not part of the bundle, and a zero partner MAC means the switch never answered. Set `lacp_rate fast`, `xmit_hash_policy layer3+4` (or an encapsulation variant for tunnels), `min_links` and `miimon 100`. Keep the MTU identical on the bond and its slaves. Set it on the bond, and the slaves inherit it.

On the switch, the port-channel should be up, with all members `bundled`. Run a throughput test with many flows, and confirm traffic on every member with `sar -n DEV 1` or `ip -s link`. Finally, run a failover test by pulling cables or rebooting a switch, and check that recovery meets your recovery objective.

Bonding does not suit compute rails. One RDMA flow, which uses one queue pair, cannot be split across two links by LACP. For compute fabrics, use independent rails instead, with each NIC on its own IP address and subnet. Then let NCCL or MPI stripe traffic across the NICs. Some NICs offer hardware LAG. The mlx5 `lag_mode` setting, for example, keeps RoCE working across a bond for the management and storage plane. Never bond the GPU compute rails.

### 4. MTU design

Imagine a team whose small requests work perfectly, while every large download hangs. A ping of ordinary size gets an answer, and the application log shows nothing unusual. The usual culprit is a link on the path that accepts smaller packets than the others, so a large packet that cannot fit is quietly dropped. MTU design is the discipline of agreeing on one size everywhere, and checking that agreement with a test that refuses to fragment. The sections below explain how to set the size and how to prove it.

How large can a packet be on this network, and does every device agree? The MTU is a deliberate property of each network. Every device on a layer-2 segment has to agree on it, including hosts, switch ports, VLAN interfaces, bonds, bridges, virtual switches and overlays. One device with a smaller value is enough to cause trouble, because the large packet either gets dropped or has to be split.

The table gives the usual MTU for each network, along with what to watch for. Each row sets its own value, so check the MTU for each network separately.

| Network | Typical MTU | Notes |
|---|---|---|
| Management / Internet-facing | 1500 | Default; compatible with everything |
| Storage (NFS, Lustre, object, NVMe/TCP) | 9000 | Fewer packets per byte; needs every hop to support jumbo |
| RoCE compute fabric | 9000 on Ethernet, RDMA MTU 4096 | Eth headers + 4096 payload fits; configured per NIC (`ibv_devinfo` active_mtu) |
| Overlays (VXLAN/Geneve) | underlay − 50 (e.g. 8950/9000 or 1450/1500) | Chapter 2.17 |
| Kubernetes pod network | node MTU − overlay overhead | CNI config; mismatches cause "small works, large hangs" |
| Cloud VPC | cloud-specific (e.g. 1460 GCP default, configurable; 9001 AWS inside VPC) | Check per path |

Set the MTU, then test the path end to end with a do-not-fragment ping.

```bash
sudo ip link set eth1 mtu 9000                                  # runtime
ip -d link show eth1 | grep mtu ; cat /sys/class/net/eth1/mtu
ping -M do -s 8972 -c 3 <peer>                                  # 9000 − 28 bytes of IP/ICMP header
tracepath -n <peer>                                             # discovers the path MTU hop by hop
# persistence: netplan 'mtu: 9000', nmcli 802-3-ethernet.mtu 9000, networkd [Link] MTUBytes=9000
sudo iptables -t mangle -A FORWARD -p tcp --tcp-flags SYN,RST SYN -j TCPMSS --clamp-mss-to-pmtu     # MSS clamping on gateways
sysctl net.ipv4.tcp_mtu_probing                                 # 1: probe after black-hole detection ; 2: always probe
```

The `-s 8972` value is the 9000-byte MTU less 28 bytes of IP and ICMP header. Keep three more details in mind. TCP MSS comes from the interface MTU, so it works out to 1460 or 8960 here. UDP applications may fragment, which you should avoid. PMTUD depends on ICMP, which chapter 2.7 covers.

Offloads also change what you capture. TSO, GSO and GRO let the stack handle 64 KB super-packets, which the NIC segments on the wire. A captured packet can therefore be larger than the MTU. Jumbo frames gain less on offload-capable NICs, but CPU and interrupt costs still drop. For storage and RoCE, 9000 is the usual choice, so set it and verify every hop with `tracepath` before you rely on it.

### 5. The packet path and where to tune it

![Linux packet path and TCP/IP stack tuning](/img/linux-prelims/67f-packet-path-stack-tuning.jpg)

*Figure: The packet path, stack tuning, a safe tuning method and scenarios.*

Picture a 100G link that moves only 25G for one transfer, while other transfers on the same host run at full speed. The link is not the problem. The packet passes through a long chain of queues and cores, and one stage in that chain has a narrow limit for this flow. The diagram that follows shows the chain. Each stage can be tuned on its own, and each stage can be the one that caps the flow. Walk the path from the wire inwards, the way a packet does, and ask at every stage whether it is the narrow point.

A packet crosses many stages between the wire and your application, and a bottleneck can sit in any of them. The diagram shows the path in order. The sections below tune each stage, so that you can place each knob on the picture as you meet it.

Read the receive path from the top. If you want the transmit path, follow the dotted arrow at the bottom.

#### 5.1 Know the limits first (static tuning)

Before you change anything, write down what the machine can do. A tuning session without that list is a guess in the dark. Record the NIC model, firmware and driver, the link speed and FEC, and the PCIe generation and width. Also note the CPU model, the cores per NUMA node, SMT, the kernel version, the ring sizes, coalescing, offloads and queues, the IRQ distribution, firewall rules, MTU, congestion control and the workload. Find the NUMA node of the NIC with `cat /sys/class/net/eth0/device/numa_node`, its PCIe link with `lspci -vv -s <bus> | grep -E 'LnkSta|LnkCap'`, and its GPU affinity with `nvidia-smi topo -m`.

The numbers make the limits concrete. A PCIe Gen4 x16 slot offers about 252 Gb/s usable, so the slot caps a 400G NIC. A NIC on the remote NUMA node adds latency and halves bandwidth, because traffic crosses the inter-socket link. A NUMA node is a group of CPU cores with their own local memory, and reaching the memory of another node is slower.

#### 5.2 Rings, interrupts and coalescing

Walk through what happens when a burst of packets reaches the card. The card writes each packet into a slot of the ring. Each time a slot fills, the card can either raise an interrupt straight away or wait a little and raise one interrupt for a batch. Waiting saves the processor from many small interruptions, but it adds a little delay to each packet. The ring is the waiting room, and coalescing decides how long the card waits before calling the processor. The steps below show the trade-off with one burst in mind.

Traffic arrives in bursts, and the CPU does not always poll the NIC fast enough. Ring sizes and interrupt coalescing decide how much a burst can absorb. The ring is the waiting room between the NIC and the kernel, and its size is the number of seats.

```bash
ethtool -g eth0                        # ring sizes: RX/TX current and pre-set maximums
sudo ethtool -G eth0 rx 4096 tx 4096   # bigger rings absorb microbursts (costs memory and latency under overload)
ethtool -c eth0 ; sudo ethtool -C eth0 adaptive-rx on adaptive-tx on      # or fixed: rx-usecs 50 rx-frames 20
```

Bigger rings reduce `rx_missed` and `rx_out_of_buffer` drops when the CPU cannot poll fast enough. They do not fix a CPU that is permanently overloaded. Interrupt coalescing waits a little before it raises an interrupt, so one interrupt carries several packets. That lowers CPU use and raises throughput, but it adds latency. Storage and throughput NICs usually suit adaptive or moderate coalescing. Latency-critical NICs, such as kernel-path MPI or NCCL sockets and trading systems, need minimal coalescing or none. RDMA NICs bypass this entirely. Verify with `/proc/interrupts` rates and `sar -I` while you test.

#### 5.3 Queues, RSS, RPS, RFS, XPS

Walk through one flow from the wire to the application to see why the spreading matters. The card hashes the flow's addresses and ports and places it in one queue. That queue raises an interrupt on one core. The core handles the packets of that flow in order, and the application reads them from memory that the core has just touched, which keeps the cache warm. If the same flow were spread across several cores, packets could arrive out of order and the cache would be thrashed. The steps below show how the four mechanisms in this heading decide where each step of that walk happens.

One core cannot process 100 Gb/s on its own. Traffic has to spread across many queues and cores, while each flow stays on one core, so packets keep their order and stay in cache. If two cores worked on the same flow, packets could be handled out of order and the cache lines would bounce between them.

RSS, receive-side scaling, is the hardware option. The NIC hashes packet fields with Toeplitz over IPs and ports to pick one of N receive queues, and each queue has its own interrupt. Use `ethtool -l eth0` to see the channels, `sudo ethtool -L eth0 combined 32` to set them, `ethtool -x eth0` to see the indirection table and hash key, and `sudo ethtool -X eth0 equal 32` to spread the table evenly. Set hash fields with `ethtool -N eth0 rx-flow-hash tcp4 sdfn`. Match the queue count to the cores on the NUMA node of the NIC, which is not always all the cores. Overlay traffic such as VXLAN hashes only on the outer headers, unless the NIC supports inner-header RSS.

The IRQ of each queue should run on a core that is local to the NIC. Inspect the IRQs with `grep eth0 /proc/interrupts`, and check the current CPU list of a queue with `cat /proc/irq/<n>/smp_affinity_list`. Pin it with `echo <cpu> | sudo tee /proc/irq/<n>/smp_affinity_list`. Vendor scripts such as `set_irq_affinity_bynode.sh <node> eth0` and `mlnx_affinity` do the same job. When you pin manually, stop `irqbalance` or exclude the NIC from it. Then align the IRQs with the application, so the thread that consumes the data runs on the same NUMA node or cache domain.

RPS, short for receive packet steering, is the software option. It spreads packet processing to other CPUs after the interrupt, which helps when the NIC has too few queues. Enable it with `echo ffff > /sys/class/net/eth0/queues/rx-0/rps_cpus` and `net.core.rps_sock_flow_entries`. RFS steers packets to the CPU where the consuming application thread runs, through `/sys/class/net/eth0/queues/rx-0/rps_flow_cnt`. aRFS does the same in hardware. RPS and RFS are useful on virtual NICs and single-queue devices. Modern multi-queue NICs usually rely on RSS.

XPS, transmit packet steering, maps CPUs to TX queues through `/sys/class/net/eth0/queues/tx-0/xps_cpus`. That avoids lock contention and cross-NUMA transmits.

Check the result with `mpstat -P ALL 1`. Are `%soft` and `%irq` spread across cores, or is one core at 100%? Also look at `perf top`, the NET_RX column per CPU in `/proc/softirqs`, per-queue balance from `ethtool -S eth0 | grep -E 'rx_queue_.*_packets'`, and `cat /proc/net/softnet_stat` for drops and squeezes. On modern NICs, let RSS do the spreading, and reach for RPS only when a device has too few queues.

#### 5.4 Offloads

Picture a clerk who checks every envelope for a correct postcode before it goes out. Offloads hand that clerk's job to the card. The card checks the checksum, or cuts large data into packets, or joins small packets back into larger ones, so the processor does not have to. The saving is real, but a clerk who changes the envelopes can break the mail for everyone downstream. The paragraphs below describe each offload, and the situations in which switching it off is the right move.

Offloads move per-packet work from the CPU to the NIC. They save CPU time, but some of them break routers and bridges, so you need to know which is which. The table lists each offload, what it does and when it matters.

| Offload | What | Notes |
|---|---|---|
| **Checksum offload** (rx/tx) | NIC computes/validates L4 checksums | Capture on the sender shows "bad cksum" (benign) |
| **TSO / GSO** | Send 64 KB buffers; NIC (TSO) or kernel late (GSO) segments into MTU-sized frames | Big CPU saver; enable |
| **GRO** | Merge received packets of a flow into larger skbs before the stack | Big CPU saver; may hurt forwarding/bridges/latency; disable on routers/VXLAN gateways (use `rx-gro-hw`/`gro` per case) |
| **LRO** | Hardware merge on receive | Breaks forwarding (headers lost); avoid on routers/bridges/hypervisors |
| **Tunnel segmentation** (`tx-udp_tnl-segmentation`), VLAN offload, `rx-vlan-offload` | Offload for VXLAN/Geneve and VLAN tags | Check with `ethtool -k` |
| **Scatter-gather, TX checksum, rxhash** | Zero-copy-ish transmit; hardware hash | Keep on |
| **Flow control (802.3x pause)** | Link-level pause | Usually off in modern DCs; PFC instead (chapter 2.19) |
| **TLS/IPsec/MACsec offload** | NIC encrypts | Reduces CPU for encrypted traffic (kTLS, ESP) |

The first command lists the offloads that are on. The second turns on TSO, GSO and GRO, and turns LRO off.

```bash
ethtool -k eth0 | egrep 'rx-checksumming|tx-checksumming|scatter-gather|tcp-segmentation|generic-segmentation|generic-receive|large-receive|rx-vlan|tx-udp_tnl|hw-tc-offload'
sudo ethtool -K eth0 tso on gso on gro on lro off
```

### 6. TCP/IP stack tuning

Most TCP defaults are sane, because the stack autotunes buffers for you. That is why copying a long list of settings from a blog rarely helps and sometimes hurts. Measure first, and change a setting only when a number tells you to. Tune the stack for your bandwidth-delay product, your connection rates and your memory. The bandwidth-delay product is the amount of data that fits on the wire between two hosts, which is the speed multiplied by the round-trip time, and the buffers must be at least that large to keep a fast long path full. Chapter 2.6 explains the mechanisms behind each setting.

The table maps each goal to the settings to start from. Treat every value as a starting point, and validate it on your own traffic.

| Goal | Settings (starting points; validate) |
|---|---|
| Long-fat-pipe throughput | `net.core.rmem_max/wmem_max=134217728`, `net.ipv4.tcp_rmem="4096 131072 134217728"`, `tcp_wmem="4096 65536 134217728"`, `tcp_window_scaling=1`, `tcp_sack=1`, `tcp_timestamps=1`, `tcp_moderate_rcvbuf=1` |
| Short-RTT DC 100G | Buffers 16 to 64 MB max; keep defaults for min/default; avoid huge defaults that waste memory |
| Congestion control + pacing | `net.core.default_qdisc=fq`, `net.ipv4.tcp_congestion_control=bbr` (WAN/edge) or `cubic` (default), DCTCP+ECN in controlled fabrics (`tcp_ecn=1`) |
| Accept bursts | `net.core.somaxconn=4096..65535`, `tcp_max_syn_backlog=8192`, application backlog; `tcp_syncookies=1` |
| Many outbound connections / NCCL bootstrap | `ip_local_port_range="10240 65535"` (or a dedicated range such as `net.ipv4.ip_local_port_range="50000 51000"` in `/etc/sysctl.conf` / `/proc/sys/net/ipv4/ip_local_port_range` paired with `NCCL_SOCKET_IFNAME` and `MASTER_PORT` to prevent TCP port exhaustion during `NCCL` out-of-band bootstrap handshakes; for socket/TCP transport paths, `NCCL_NSOCKS_PERTHREAD` × `NCCL_SOCKET_NTHREADS` cannot exceed `64` sockets total per communicator), `tcp_tw_reuse=1`, connection pooling, spread over destination addresses |
| Idle connection hygiene | `tcp_keepalive_time/intvl/probes` (e.g. 300/30/5), `tcp_slow_start_after_idle=0` for persistent bursty connections |
| Fail-fast clients | `tcp_syn_retries=2..3`, `tcp_retries2` lower (e.g. 8) for dead peer detection, `TCP_USER_TIMEOUT` per socket |
| PMTUD black holes | `tcp_mtu_probing=1` |
| Low latency | `tcp_notsent_lowat=131072`, `TCP_NODELAY`, `tcp_low_latency` obsolete; busy poll |
| UDP receivers (StatsD, syslog, telemetry) | `rmem_max` larger, `SO_RCVBUF`, `net.core.netdev_max_backlog`, `net.ipv4.udp_mem`; watch `UdpRcvbufErrors` |
| Conntrack | `nf_conntrack_max`, hashsize, timeouts (chapter 2.23) |
| Forwarding / multi-homing | `ip_forward=1` (only where needed), `rp_filter=2`, `arp_ignore=1`, `arp_announce=2`, `accept_redirects=0` |
| File descriptors | `fs.file-max`, `ulimit -n` (LimitNOFILE) for servers with many sockets |

The block below is an example AI-node baseline. It is a starting point only, so validate each line before you keep it.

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

The conntrack line applies only when `nf_conntrack` is loaded, so skip it on hosts without that module.

The literature also gives a production example from a large streaming operator. Its fourteen settings include `default_qdisc=fq`, `netdev_max_backlog=5000` and `rmem_max/wmem_max=16 MB`. The rest include `somaxconn=1024`, `ip_local_port_range=10240 65535`, `tcp_abort_on_overflow=1`, `tcp_congestion_control=bbr` and `tcp_max_syn_backlog=8192`. The remaining settings are `tcp_rmem` and `tcp_wmem="4096 12582912 16777216"`, `tcp_slow_start_after_idle=0`, `tcp_syn_retries=2` and `tcp_tw_reuse=1`. That set is not a recipe, and some values were being revised after regression testing. The lesson is that small, evidence-based sets beat 200-line cargo-cult files.

#### Socket options (per application)

Applications can set socket options too, and they should do so on purpose, rather than rely on system-wide changes. Setting `SO_RCVBUF` or `SO_SNDBUF` turns off autotuning, so avoid it. Other options include `TCP_NODELAY`, `TCP_CORK` and `MSG_MORE`, and `TCP_QUICKACK`. Keepalives use `SO_KEEPALIVE` with `TCP_KEEPIDLE/INTVL/CNT`. `TCP_USER_TIMEOUT` sets a per-socket timeout, and `TCP_CONGESTION` picks a congestion algorithm for one socket. `SO_REUSEPORT` lets several processes listen with kernel load balancing. `SO_BUSY_POLL`, `SO_MAX_PACING_RATE` and `SO_INCOMING_CPU` complete the list.

`MSG_ZEROCOPY` and `sendfile()`/`splice()` avoid user-space copies. A static file, for example, is DMAed from the page cache to the NIC with no CPU copy. That saves two copies and context switches. Set socket options in the application that owns the socket, and only where a measurement justifies them.

### 8. A safe tuning method

Imagine a colleague who changes six kernel settings on Monday and says the cluster is faster on Tuesday. Nobody knows which setting helped, one of them may have hurt, and the next kernel upgrade may quietly undo the lot. The method in this section exists to prevent that story. It asks you to name the goal first, measure a baseline, change one thing, measure again, and roll out only what the numbers justify. Each step is small, and together they make tuning something you can explain to someone else.

You need a method that shows which change helped. Without one, tuning becomes a pile of settings that nobody can explain, and the next kernel upgrade quietly undoes half of them. The seven steps below build on each other.

1. Define the goal and the metric first. An example is 8×400G all-reduce bandwidth ≥ 90% of line rate. Others are p99 RPC latency, and zero drops at the 99th percentile load.
2. Take a baseline with representative tests, such as `iperf3 -P 16`, `nccl-tests`, `ib_write_bw` or an application benchmark. Record the configuration too: the output of `ethtool -k`, `-g`, `-c` and `-l`, a sysctl dump, the IRQ map, the CPU and NUMA layout, and the versions.
3. Find the bottleneck with the USE method and counters, as chapter 2.22 describes. Check link speed, PCIe, NIC drops, softirq CPU, socket buffers and application CPU.
4. Change one thing, then measure again with the same test. Keep the change or revert it, and record the delta.
5. Prefer structural fixes over sysctl lore. NUMA alignment, more queues, the correct MTU, removing conntrack and bypassing the stack are structural fixes.
6. Roll out through configuration management, with canaries and persistent files such as `/etc/sysctl.d`, udev rules or systemd units for ethtool and IRQ settings. Add an audit script that compares actual values with intended values (chapter 1.28).
7. Re-validate after a kernel, driver, firmware or workload change.

To keep ethtool and IRQ settings across a reboot, use a systemd unit, a udev rule, or a NetworkManager dispatcher or networkd `[Link]` section. For example, `/etc/systemd/network/10-eth0.link` can hold `[Link] RxBufferSize=4096 TxBufferSize=4096 GenericReceiveOffload=yes`. You can also run `ethtool` calls in a oneshot unit that starts after `network-online.target`.

Write the metric down before you touch any setting.

### 9. Scenarios

Read each scenario below as a short story. The story starts with a symptom that a user or a dashboard reports, and then it walks through what the engineer checks, in the order they check it. Try to guess the cause before reading the rest of each story. The guess is good practice, and when it is wrong, the reason it was wrong is usually the most useful lesson.

Each scenario below starts with a symptom you might see on a live host. It then tells you what to check and how to fix it. Read the symptom, guess the cause, and only then read on.

1. Suppose one transfer reaches only 25 Gb/s on a 100G link. Start with `iperf3 -P 8`, because one TCP flow is bounded by one core and by its window and RTT. Next, check softirq on one core with `mpstat`. Look for RSS collisions, check whether GRO is off, and see whether the buffers are too small for the RTT. Confirm the MTU is 9000 rather than 1500, check the PCIe slot width, and look for any NUMA mismatch. The fix is parallel streams, more queues with correct IRQ pinning, jumbo frames, buffers sized to the bandwidth-delay product, and the local NUMA node.
2. Some packets are dropped before `tcpdump` can see them, so you check `ethtool -S` instead. Counters such as `rx_missed` or `rx_out_of_buffer` mean the ring overflowed. Increase the rings, add queues, fix IRQ pinning, and shed per-packet overhead.
3. One core spends its time in softirq because of a veth pair or a single-queue virtual NIC. Use RPS or RFS, multiqueue virtio with `ethtool -L`, or host networking and SR-IOV for hot pods.
4. When replies leave on the wrong NIC, you need the policy routing in section 1.
5. Jumbo frames work for some traffic but not all. One hop still runs at 1500. A `ping -M do -s 8972` fails. Fix the MTU consistently, clamp MSS, and permit ICMP.
6. Outbound connections fail at high rates, or the NCCL bootstrap handshake stalls. The likely cause is a narrow ephemeral port range. Check `net.ipv4.ip_local_port_range` in `/etc/sysctl.conf`. One example uses `"50000 51000"`, and `"10240 65535"` is another option. Also set an explicit `MASTER_PORT` and `NCCL_SOCKET_IFNAME=ib0`, so bootstrap handshakes do not land on `eth0`, `docker0` or `lo`. Other causes are `TIME_WAIT`, SNAT exhaustion and a full conntrack table. Fix them with connection pooling, `tcp_tw_reuse`, or more source IPs. When you tune NCCL socket transport across multiple NICs, `NCCL_NSOCKS_PERTHREAD` × `NCCL_SOCKET_NTHREADS` must not exceed `64` sockets total per communicator.
7. UDP telemetry, such as StatsD or syslog, loses data. If you see it, watch `UdpRcvbufErrors`. Raise `rmem_max`, set `SO_RCVBUF`, scale the receivers with `SO_REUSEPORT`, and check `netdev_max_backlog`.
8. Latency spikes when traffic goes from idle to a burst. Look at coalescing and C-states. Lower the coalescing, apply `tuned network-latency`, enable busy polling, and pin cores.
9. If your hosts have BGP sessions to two ToRs, packets can reorder when the paths differ. Use consistent hashing, and avoid per-packet balancing.
10. A bond reports as up, but you see low throughput. One flow is pinned to one member, and the hash policy may be `layer2`. Use `layer3+4`, or run a multi-flow test.

### 11. Common mistakes

Picture an engineer who copies a long tuning file from a forum, applies it to every node, and sees the throughput fall. Nobody measured the baseline, so nobody knows which line caused the fall, and the file is now part of the team's routine. The mistakes below are the habits behind stories like this one. Each habit feels like progress when you do it, and each one hides the cause that you need to see.

Most tuning mistakes come from a few habits.

- Pasting a 100-line sysctl file for "AI/HPC tuning" without measuring it. Setting `SO_RCVBUF` explicitly also kills autotuning.
- Setting the MTU on the hosts but not on every switch port, bond, VLAN or overlay.
- Pinning IRQs to the wrong NUMA node, or leaving `irqbalance` in place to undo the manual pinning.
- Turning on LRO on a router, bridge or hypervisor. Disabling GRO or TSO globally to "fix" captures is also a mistake.
- Changing congestion control to fix a 25G flow problem when the real issue is single-core softirq.
- Forgetting persistence, so that ethtool and IRQ settings are lost at reboot or on driver reload.
- Using strict `rp_filter` on multi-homed hosts, or skipping source-based routing.
- Benchmarking with one flow, or on loopback, and then extrapolating the result.
- Ignoring the PCIe and NUMA topology of the NIC and the GPU.

If you measure every setting before you copy it, you avoid the first mistake.

### 12. Interview angles

Interviewers ask these questions to see how you reason, not just what you remember. For each one, start with the layer where the problem lives, name the mechanism at that layer, and only then name the tool. A good answer sounds like a walk through the packet, step by step, with a clear point where the problem appears.

Use these questions to test yourself. Answer each one in your own words before you move on.

- A multi-homed server answers on the wrong interface. Why does that happen, and how do you fix it?
- How do `ip rule`, routing tables, VRFs and namespaces differ?
- Walk through the receive path of a packet, from the wire to the application. Where can drops occur?
- How do RSS, IRQ affinity, RPS and RFS differ?
- What are TSO, GSO, GRO and LRO, and when should you disable them?
- A single TCP stream reaches only 25 Gb/s on a 100G NIC. What do you check?
- How would you tune a server for long-distance bulk transfers, and how would you tune it for low-latency RPC?
- Why shouldn't you bond RDMA compute NICs?
- What are XDP, AF_XDP, DPDK and SR-IOV, and when would you use each?
- How do you make tuning changes safe and repeatable?

The last question ties the chapter together. Its answer is the seven-step method in section 8.

### Checkpoint questions (20)

<details>
<summary>1. How does policy-based routing (`ip rule`) extend standard destination-based routing, and what are the three default rules?</summary>

Normally the kernel looks up the destination in a routing table. With policy-based routing, it first walks the `ip rule` list, starting from the lowest priority number. A rule can match on source IP (`from`), destination IP (`to`), incoming interface (`iif`), outgoing interface (`oif`), `tos`/`DSCP`, `fwmark`, `uidrange`, IP protocol and L4 ports (`sport`/`dport`). The matching rule picks which routing table to query. The three built-in rules are:

- Priority `0`: `from all lookup local` (table `255`, local IPs and broadcast)
- Priority `32766`: `from all lookup main` (table `254`)
- Priority `32767`: `from all lookup default` (table `253`)
</details>

<details>
<summary>2. Walk through the exact commands to fix reply-on-wrong-NIC asymmetric routing for a secondary storage interface `eth1` (`192.168.1.5/24`, gateway `192.168.1.1`).</summary>

Start by naming a routing table: `echo "200 storage" | sudo tee -a /etc/iproute2/rt_tables`. Next, add the connected subnet route and the default gateway to that table:

`sudo ip route add 192.168.1.0/24 dev eth1 src 192.168.1.5 table storage`

`sudo ip route add default via 192.168.1.1 dev eth1 table storage`

Then add the source-based rule: `sudo ip rule add from 192.168.1.5/32 lookup storage priority 1000`. Finally, set `rp_filter = 2` (loose), set `arp_ignore = 1` and `arp_announce = 2`, and verify with `ip route get 10.50.0.9 from 192.168.1.5 iif lo`.
</details>

<details>
<summary>3. Why must an `nftables` chain that sets a packet mark (`meta mark set 0x64`) for policy routing on locally generated packets use `type route hook output` instead of `type filter hook output`?</summary>

For packets the host generates, the kernel does the first routing lookup before the `output` hook runs. A `type filter hook output` chain can accept or drop the packet, but you should know it does not re-run the routing lookup when `meta mark` changes. A chain declared as `type route hook output priority mangle` tells the kernel to re-run the FIB and `ip rule` lookup whenever the mark, or the IP header, changes in `output`.
</details>

<details>
<summary>4. How does a Linux `VRF` device (`ip link add vrf-blue type vrf table 10`) differ from a Linux Network Namespace (`ip netns`)?</summary>

A network namespace (`ip netns`) virtualizes the entire network stack. That covers interfaces, loopback, routing tables, `ip rule`s, nftables and conntrack, and all TCP and UDP port bindings. This isolates processes cleanly, which suits containers. A Linux VRF is a lightweight netdev bound to one kernel routing table, such as `table 10`. Interfaces enslaved to `vrf-blue` (with `ip link set eth2 master vrf-blue`) use table `10` for L3 routing. They still share the host's process space, filesystem and global socket table. You run a process in a VRF with `sudo ip vrf exec vrf-blue <cmd>`. A single daemon can accept connections across all VRFs when `net.ipv4.tcp_l3mdev_accept = 1`.
</details>

<details>
<summary>5. What are the typical `MTU` settings across the networks of an AI cluster, and why is RoCEv2's RDMA MTU `4096` when the Ethernet interface MTU is `9000`?</summary>

- Management and Internet: `1500` bytes.
- Storage (`NFS`, `Lustre`, `NVMe/TCP`): `9000` bytes.
- VXLAN and Geneve overlays: `underlay_mtu - 50`, For example, a 9000-byte underlay less 50 leaves `8950` bytes, and a 1500-byte underlay leaves `1450`.
- RoCEv2 compute fabric: Ethernet interface `MTU = 9000`, and InfiniBand/RDMA `active_mtu = 4096`, which you read with `ibv_devinfo`.

The InfiniBand specification defines power-of-two payload MTUs: `256`, `512`, `1024`, `2048` and `4096`. A `4096`-byte RDMA payload, plus the RoCEv2 `BTH` and `ICRC` fields and the UDP, IP and Ethernet headers, fits inside a `9000`-byte Ethernet jumbo frame. Two 4 KB RDMA packets can even coalesce or traverse tunnels without fragmentation.
</details>

<details>
<summary>6. Trace the 8 stages of the Linux kernel Receive (`RX`) path from the physical wire to the user-space application.</summary>

1. Wire to NIC PHY/MAC: the NIC checks the FCS CRC, computes the Toeplitz **RSS hash**, and selects one of `N` hardware RX queues.
2. DMA to host RAM: the NIC DMAs the frame into a pre-allocated buffer descriptor in that queue's **RX ring**.
3. Hard IRQ (`MSI-X`): the NIC raises the queue's CPU interrupt. That disables further hard IRQs on the queue and schedules **NAPI** with `napi_schedule`.
4. `NET_RX_SOFTIRQ` (`net_rx_action`): the kernel polls the driver with `poll()`, up to `net.core.netdev_budget` packets.
5. `XDP` hook (optional): an eBPF program runs in the driver before an `sk_buff` is allocated.
6. `sk_buff` allocation, `GRO` and `RPS`/`RFS`: the kernel builds the `sk_buff`, merges same-flow segments with GRO, and optionally steers them to another CPU.
7. `tc ingress`, `netfilter prerouting`, routing, `netfilter input` and the TCP/UDP protocol handler: the kernel validates headers and state, sends ACKs, and queues data in the **socket receive buffer**.
8. Application wakeup (`epoll`) and `copy_to_user()`: the application reads the data.
</details>

<details>
<summary>7. What is the trade-off when increasing NIC Ring Buffer sizes (`ethtool -G`) and Interrupt Coalescing (`ethtool -C`)?</summary>

Larger RX and TX rings, set with `ethtool -G eth0 rx 4096 tx 4096`, absorb sub-millisecond microbursts. They avoid `rx_missed_errors` and `rx_no_buffer` drops while the CPU is briefly busy. The cost is a larger memory footprint and slightly higher worst-case queueing latency under sustained overload.

Interrupt coalescing, set with `ethtool -C eth0 adaptive-rx on` or `rx-usecs 50 rx-frames 20`, batches several arriving packets into one hardware interrupt. That reduces CPU interrupt overhead and increases bulk throughput. The cost is a few microseconds of added latency per packet. Enable adaptive coalescing on bulk storage and front-end NICs, and keep coalescing minimal on latency-critical sockets.
</details>

<details>
<summary>8. Compare `RSS`, `RPS`, `RFS` (`aRFS`), and `XPS`.</summary>

- RSS (receive-side scaling, hardware): the NIC hashes the packet's 4-tuple with a Toeplitz hash into one of `N` hardware RX queues. Each queue has its own DMA ring and MSI-X interrupt. Use `ethtool -l` and `-L` to manage them.
- RPS (receive packet steering, software): the kernel hashes packets in software after the driver interrupt, which spreads `sk_buff` processing across CPUs. If you have a NIC with only one hardware RX queue, as some older virtual NICs do, use it.
- RFS (receive flow steering) and aRFS (hardware-accelerated RFS): these steer a flow's packets to the exact CPU core where the application thread calling `recv()` is running. That maximizes cache hits in L1, L2 and L3.
- XPS (transmit packet steering): maps each CPU core to a dedicated hardware TX queue, through `/sys/class/net/<dev>/queues/tx-*/xps_cpus`. That removes cross-core TX lock contention and cross-NUMA DMA reads.
</details>

<details>
<summary>9. Why must a high-speed NIC's `RSS` queues and `IRQ` affinities be pinned strictly to its local `NUMA` node, and how do you check it?</summary>

Each PCIe root complex is wired to one specific CPU socket, which is its NUMA node. Check it with `cat /sys/class/net/eth0/device/numa_node` and `nvidia-smi topo -m`. If a NIC on NUMA node 1 fires interrupts or DMAs `sk_buff`s to cores on NUMA node 0, every packet descriptor, `sk_buff` and payload copy crosses the inter-socket link (UPI or Infinity Fabric). That adds latency, wastes interconnect bandwidth and pollutes remote caches. Stop `irqbalance` or set `IRQBALANCE_BANNED_CPUS`. Set the RSS queue count with `ethtool -L` to the core count of the local NUMA node, and pin `/proc/irq/<n>/smp_affinity_list` to local NUMA CPUs.
</details>

<details>
<summary>10. Compare `TSO`, `GSO`, `GRO`, and `LRO`, and explain why `LRO` must be disabled on routers, bridges, and hypervisors.</summary>

- TSO (TCP Segmentation Offload): the kernel hands a `64 KiB` TCP buffer to the NIC, and the NIC hardware slices it into `1460` or `8960`-byte MSS frames on the wire.
- GSO (Generic Segmentation Offload): a software fallback that delays segmentation in the kernel until right before the driver.
- GRO (Generic Receive Offload): a lossless receive coalescing step, in software or hardware, that merges consecutive segments of one flow into one `64 KiB` `sk_buff`. It keeps enough header metadata to re-segment cleanly if the packets are forwarded.
- LRO (Large Receive Offload): older hardware receive coalescing that lossily merges headers into one giant packet. On a Linux router, bridge or hypervisor, forwarded packets lose their original headers and state, which breaks TCP and forwarding. Disable it with `sudo ethtool -K eth0 lro off`.
</details>

<details>
<summary>11. What do `net.core.netdev_budget`, `netdev_budget_usecs`, and `netdev_max_backlog` tune?</summary>

- `net.core.netdev_budget` (default `300`, often raised to `600`) and `netdev_budget_usecs` (default `2000` µs) control how many packets, and for how many microseconds, one `NET_RX_SOFTIRQ` NAPI poll cycle may process before it yields the CPU. Raising them fixes a rising `time_squeeze` (column 3 of `/proc/net/softnet_stat`).
- `net.core.netdev_max_backlog` (default `1000`, often raised to `5000` to `10000`) sizes the per-CPU software input queue that RPS and loopback use. Raising it fixes a rising `dropped` count (column 2 of `/proc/net/softnet_stat`).
</details>

<details>
<summary>12. How do you size `net.core.rmem_max`/`wmem_max` and `net.ipv4.tcp_rmem`/`tcp_wmem`, and why did the streaming operator in Systems Performance chapter 10 use `16 MB` instead of `128 MB`?</summary>

`tcp_rmem` and `tcp_wmem` take three byte values, `"min default max"`. The `max` value, and `net.core.rmem_max` and `wmem_max`, must be at least 1 to 2 times the bandwidth-delay product (BDP = BW × RTT) of your longest path. That gives `128 MiB` (`134,217,728` bytes) for 10 to 25 Gb/s cross-continent WAN paths, and `16` to `64 MiB` for intra-DC 100G paths. The streaming operator in Systems Performance chapter 10 capped `rmem_max` and `wmem_max` at `16 MiB` (`16,777,216`). Each server handled tens of thousands of concurrent client connections, and oversized buffers across thousands of sockets risk exhausting host RAM under an attack or a slow-reader stall.
</details>

<details>
<summary>13. What TCP port exhaustion and socket-limit issues occur during `NCCL` bootstrap and socket-transport runs, and how do you fix them (AI Systems Performance Engineering, chapter 4)?</summary>

(1) During multi-node NCCL out-of-band TCP bootstrap, ranks open a burst of TCP connections to exchange RDMA queue-pair and ring metadata. If `net.ipv4.ip_local_port_range` is too narrow, or ports stay in `TIME_WAIT`, the bootstrap hangs or fails with `Cannot assign requested address`. Configure a dedicated, wide `net.ipv4.ip_local_port_range`, such as `"50000 51000"` from the book's isolated-port example or `"10240 65535"` with `tcp_tw_reuse = 1`. Set `MASTER_PORT`, and set `NCCL_SOCKET_IFNAME=ib0`, never `lo` or `docker0`.

(2) When you use NCCL over IP sockets, with `NCCL_SOCKET_NTHREADS` threads and `NCCL_NSOCKS_PERTHREAD` sockets per thread, NCCL enforces a hard ceiling of `64` sockets per communicator. The rule is `NCCL_NSOCKS_PERTHREAD * NCCL_SOCKET_NTHREADS <= 64`, so `4 * 8 = 32` passes.
</details>

<details>
<summary>14. How do `sendfile()` and `MSG_ZEROCOPY` reduce CPU usage during high-bandwidth data transfers?</summary>

If you use the traditional `read(file_fd, buf)` followed by `write(sock_fd, buf)`, the CPU copies data twice. The data moves from the kernel page cache to a user-space buffer, and then to the kernel socket buffer. It also costs four user-kernel context switches. `sendfile()`, and `splice()` as well, moves data from the kernel page cache to the socket in one syscall. The NIC DMAs the payload straight out of the page cache, so the CPU makes zero copies. `MSG_ZEROCOPY` on `sendmsg()` pins user-space memory pages and DMAs directly from user memory, for payloads of `10 KB` or more.
</details>

<details>
<summary>15. Compare `XDP`, `AF_XDP`, `SR-IOV`, `DPDK`, and `RDMA` (`RoCEv2` / `InfiniBand`).</summary>

- XDP (eXpress Data Path): runs an eBPF program inside the NIC driver, before `sk_buff` allocation. Its verdicts are `XDP_DROP`, `XDP_TX`, `XDP_REDIRECT` and `XDP_PASS`. It suits DDoS dropping above `10 Mpps` per core, and L4 load balancing such as `Katran`, while the Linux stack keeps handling normal traffic.
- AF_XDP: redirects selected frames from an XDP program into a zero-copy user-space ring (`UMEM`), without taking over the whole NIC.
- SR-IOV: splits one physical PCIe NIC (`PF`) into several hardware Virtual Functions (`VF`s), which pass directly into pods or VMs (`sriov_numvfs`). That bypasses the host software bridge and the veth tax.
- DPDK: unbinds the NIC from the kernel and runs a user-space poll-mode driver (`PMD`) that spins at 100% CPU on dedicated cores.
- RDMA (RoCEv2 or InfiniBand): offloads the whole transport protocol, with its Queue Pairs, into the NIC ASIC. It DMAs directly to and from GPU HBM (GPUDirect RDMA), with `1–3 µs` latency and about 0% CPU.
</details>

<details>
<summary>16. Why can a container `veth` pair become a throughput bottleneck on a `100G` node, and what are the four alternatives?</summary>

When a pod sends or receives packets through a Linux `veth` pair and a software bridge, each packet triggers a softirq transition (`NET_RX_SOFTIRQ`). It also crosses the `tc` and netfilter hooks twice, once inside the pod namespace and once on the host. That pins a single high-rate flow to one CPU core, which limits each flow to about `15` to `25 Gb/s`. For high-bandwidth pods, the four alternatives are: (1) `hostNetwork: true`, which shares the host namespace directly; (2) Cilium eBPF host routing, using `bpf_redirect_peer` to bypass the host stack between the `veth` ends; (3) `ipvlan` or `macvlan`; or (4) `SR-IOV` or `RDMA` VF attachment through Multus.
</details>

<details>
<summary>17. Why does a single TCP stream (`iperf3 -c host`) often plateau at `15` to `30 Gb/s` on a `100 Gb/s` or `400 Gb/s` NIC even when the network path is idle?</summary>

All packets of a single TCP 4-tuple hash to one RSS queue, and one CPU core processes them. That core handles both the kernel softirq work and the single-threaded user-space `read` and `write` loop. Check `mpstat -P ALL 1`. You will see one CPU core pinned at 100% (`%soft` plus `%usr` or `%sys`), while 63 other cores sit idle. To fix single-stream speed, use jumbo MTU (`9000`), the `TSO` and `GRO` offloads, NUMA-local CPU pinning (`numactl`), and larger socket buffers. For example, if one core sits at 100% while 63 others sit idle, that core is the limit. Use parallel streams, such as `iperf3 -P 8` or `-P 16`, to exercise multiple RSS queues and cores.
</details>

<details>
<summary>18. How do you tune a Linux host specifically for ultra-low-latency RPCs versus bulk throughput?</summary>

- Ultra-low latency: when you care about RPC latency, set `tuned-adm profile network-latency`, disable deep CPU C-states (`intel_idle.max_cstate=1`, CPU governor `performance`), and disable or lower NIC interrupt coalescing (`ethtool -C rx-usecs 0`). Enable socket busy polling (`net.core.busy_poll = 50`, `net.core.busy_read = 50`), set `TCP_NODELAY` on sockets, and cap sender bufferbloat with `net.ipv4.tcp_notsent_lowat = 131072`.
- Bulk throughput: set `MTU = 9000`, enable `TSO`, `GSO` and `GRO` with adaptive interrupt coalescing, size `rmem_max` and `wmem_max` to at least `2 * BDP`, and use `fq` with `bbr` for WAN or `cubic` or `dctcp` for the data center.
</details>

<details>
<summary>19. How do you persist `ethtool` ring, queue, and offload settings across reboots on modern Linux servers?</summary>

`ethtool -G`, `-L` and `-K` commands are volatile. They reset on reboot or driver reload. If you want them to survive a reboot, persist them declaratively with `systemd-networkd` `.link` files in `/etc/systemd/network/10-<ifname>.link`, which hold `[Link] RxBufferSize=4096 TxBufferSize=4096 CombinedChannels=32 GenericReceiveOffload=yes LargeReceiveOffload=no`. You can also use a NetworkManager dispatcher script in `/etc/NetworkManager/dispatcher.d/`, or a systemd oneshot service ordered `After=network-online.target`. Manage any of these with Ansible, and verify them with a boot audit check.
</details>

<details>
<summary>20. Summarize the 7-step Safe Network Tuning Methodology.</summary>

(1) Define a quantitative target metric, such as `nccl-tests` algbw/busbw, `iperf3` goodput, or p99 RPC latency.
(2) Record the complete baseline: hardware and NUMA topology, driver and firmware versions, `ethtool`, `sysctl`, counters, and the benchmark score.
(3) Locate the active bottleneck with the USE method: link speed, PCIe gen and width, NIC ring `rx_missed`, `softnet_stat`, the `ss -ti` limiter, or the CPU core.
(4) Change ONE parameter at a time, and re-measure with the identical test.
(5) Keep only the changes that produce a measurable improvement, and revert the no-ops.
(6) Prefer structural fixes, such as NUMA alignment, MTU 9000, RSS queues, and removing `conntrack`, over cargo-cult `sysctl` lists.
(7) Persist the configuration in version control under configuration management, with automated drift checks.
</details>

## 2.25 Linux networking IV: namespaces, veth, bridges and container networking

### 1. Network namespaces

![Container networking: namespaces, veth, bridges, CNI and Kubernetes pods](/img/linux-prelims/67g-container-networking.jpg)

*Figure: Network namespaces, building container networking by hand, CNI and Kubernetes pod networking.*

Suppose two containers on one host both want to serve on port 8080. You can run both, because each container has its own port space. That isolation comes from the network namespace, a mechanism you need to understand before anything else in this chapter.

A **network namespace** is a complete, independent copy of the network stack. Each copy has its own network interfaces, IP addresses, routing tables, ARP and ND neighbour tables, netfilter rules, conntrack table, `/proc/net`, sockets, port numbers, and sysctls under `net.*`. Processes inside a namespace see only that namespace. It is like giving each tenant of a building their own private phone exchange, with their own extension numbers, instead of one shared switchboard. The namespace also solves the "one TCP/IP stack per OS" problem that motivated hypervisors, and it does so without a separate kernel.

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

The commands above create a namespace, run commands inside it, and compare namespace identities. Run them in order, and delete the namespace when you finish.

Container runtimes create anonymous namespaces that do not live under `/run/netns`. To inspect one, find the PID of the container with `docker inspect -f '{{.State.Pid}}'`, `crictl inspectp`, or `kubectl` plus access to the node. Then run `nsenter -t PID -n`. A Kubernetes pod shares one namespace among its containers. The `pause` container, also called the sandbox, creates that namespace, so containers in a pod talk to each other over `localhost`.

#### Interfaces across namespaces

Walk through the moment a new container gets its network. A virtual cable, a veth pair, is created with two ends. One end is pushed into the container's namespace and becomes its eth0. The other end stays on the host, where a bridge or a route can reach it. Whatever goes into one end comes out of the other, so the container's packets travel out through the host side. The steps below perform that wiring by hand, so you can see that the container really is only a namespace plus a cable.

A physical NIC lives in exactly one namespace. A virtual interface can be moved into another namespace with `ip link set X netns Y`. To connect namespaces, you use virtual devices, which the table below describes.

| Device | What it is |
|---|---|
| **veth pair** | Two linked virtual NICs: what goes in one end comes out the other, even across namespaces: a virtual patch cable |
| **bridge** | Software L2 switch joining several interfaces (veths, physical NICs, VXLAN devices) |
| **macvlan** | Sub-interface of a parent NIC with its own MAC; packets go straight to the wire; container appears as a separate host on the parent's LAN |
| **ipvlan** | Sub-interface sharing the parent's MAC with its own IP (L2 or L3 mode); good when switches limit MACs per port |
| **dummy / tun / tap / wireguard / vxlan / vrf** | Special devices used by VPNs, overlays, VMs, routing isolation |
| **SR-IOV VF** | Hardware virtual function placed directly into a namespace |

The veth pair is the basic link between namespaces. Think of it as a short patch cable with one plug in each room: whatever goes into one end comes out of the other. A bridge joins several interfaces together, and macvlan and ipvlan put a container on the network of the parent NIC. Read the table as a menu, where each row answers a different question about how a namespace reaches the network. When a container misbehaves, find its namespace before you run any network command, because host tools only see the stack of the host.

### 2. Building container networking by hand

Picture a host with two containers that each believe they are alone on the network. Each has its own address, its own routes and its own ports. The host has to connect them, let them reach the outside, and let the outside reach one chosen port. Container runtimes do this quietly, so people rarely see the parts. Building it once by hand shows you the parts, and after that a CNI plugin or Docker's network driver is just a script you have already run.

Container networking is nothing more than the primitives from the last section, assembled by software. You learn what the software does by building the same thing yourself, once, with plain commands. After that, a CNI plugin or Docker's network driver reads as a long script that you have already run.

The first script creates two containers, `c1` and `c2`, on a host bridge. It adds NAT so they can reach the outside.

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

Each numbered step adds one capability: connectivity through the bridge, outbound access, inbound port publishing, and DNS. Run the steps in order, because later steps depend on the bridge and the addresses from earlier ones.

This is almost literally what the default bridge network of Docker does. It creates `docker0`, a veth for each container, and an IPAM-assigned address from a private pool. It adds a default route via the bridge, masquerade for outbound traffic, DNAT for published ports, and a bind-mounted `/etc/resolv.conf`.

Follow a packet from container A to container B on the same bridge, slowly, one step at a time. The own stack of A routes the packet, because both containers share a subnet, and ARP finds B. The packet leaves through the `eth0` of A, which is the veth peer, and enters the host-side veth. The bridge learns the MAC address and forwards the frame to the veth of B, and then to the `eth0` of B. Netfilter hooks in the bridge path, through `br_netfilter` and `net.bridge.bridge-nf-call-iptables=1`, let iptables see this bridged traffic. Kubernetes requires that setting, so that kube-proxy rules apply to pod-to-pod traffic through bridges.

A packet from A to the internet takes a different path. The default route of A points at the bridge IP, and the packet enters the host IP stack. It passes FORWARD and then POSTROUTING masquerade, and it leaves through the NIC with the address of the host. Return traffic is un-NATed by conntrack and delivered back through the bridge. The outside world never learns that the container exists. It only talks to the host.

Bridge and NAT are not the only option. A routed veth has no bridge. Instead, it uses one /32 route per container that points at the host end of the veth, with proxy ARP or a routing protocol. This is the model of Calico. Macvlan puts the container directly on the physical LAN with its own MAC address. Host-to-container traffic on the same parent does not work unless the host has a macvlan sub-interface too. Ipvlan L3 routes container IPs through the parent, so there is no MAC explosion. Host networking skips the namespace entirely, and SR-IOV and DPDK bypass the kernel with hardware or user-space paths.

The next commands, which you can run in order, put one container on the LAN with macvlan and another behind an ipvlan L3 interface.

```bash
# macvlan: container directly on the LAN (bridge mode among macvlans on the same parent)
sudo ip link add mv0 link eth0 type macvlan mode bridge ; sudo ip link set mv0 netns c1
sudo ip -n c1 addr add 192.168.1.60/24 dev mv0 ; sudo ip -n c1 link set mv0 up
# ipvlan L3: shared MAC, routed
sudo ip link add ipv0 link eth0 type ipvlan mode l3 ; sudo ip link set ipv0 netns c2
```

If you run the macvlan commands, the container gets its own address on the physical LAN. The ipvlan container shares the MAC address of the parent NIC while keeping its own IP. Choose the model that matches what the workload needs: a NAT path, a LAN address, or a bypass.

### 4. CNI: the Container Network Interface

Kubernetes does not use the CNM of Docker. It uses CNI, a simpler specification that came from CoreOS and now belongs to the CNCF. A CNI **plugin** is an executable. You give it a JSON network configuration and some environment variables that describe the container, and it configures networking for that container. CNI needs no daemon, and it is cross-platform. The whole contract fits in one sentence: when a container starts, the runtime runs the plugin once with the word ADD, and when the container ends, it runs it once with DEL.

#### How it works

Walk through the life of one new pod, step by step. The runtime creates the empty namespace that the pod will live in. It then looks in the configuration folder and finds the network plugin's instructions. It runs the plugin with the word ADD, and passes in the namespace path and the name of the interface. The plugin creates the cable, asks the address manager for a free address, sets the routes, and reports back what it did. When the pod is deleted, the same plugin runs again with the word DEL, so nothing is left behind.

When a new pod starts, you can trace the steps that the runtime and the plugin take. Each step hands work to the next one.

1. The container runtime, containerd or CRI-O, creates the pod sandbox. That is a network namespace, usually held open by the `pause` container.
2. The runtime reads the CNI configuration in `/etc/cni/net.d/*.conf|*.conflist` and runs the plugin binary from `/opt/cni/bin/`. It sets the environment variables `CNI_COMMAND` (`ADD`, `DEL`, `CHECK`, `VERSION`), `CNI_CONTAINERID`, `CNI_NETNS`, `CNI_IFNAME`, `CNI_ARGS` and `CNI_PATH`. `CNI_NETNS` holds the path of the namespace, and `CNI_IFNAME` names the interface, such as `eth0`. The network config goes to the plugin on stdin.
3. The plugin creates interfaces such as veth or macvlan and moves one end into the namespace. It then calls an **IPAM plugin** for an address. IPAM stands for IP address management. The IPAM plugin can be `host-local`, `dhcp`, `static`, or a CNI-specific allocator. The plugin then sets routes and returns a JSON result with the IPs, routes and DNS.
4. When the pod is deleted, the runtime calls `DEL` to clean up. Plugins can also be chained. A `.conflist` file runs several plugins in order, for example `bridge`, then `portmap`, `bandwidth` and `tuning`.

A bridge-based network with chained plugins looks like the JSON below. Notice the `ipam` block inside the bridge plugin, which hands out addresses from the subnet of the node.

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

The reference plugins come from containernetworking/plugins, and they fall into three groups. The main plugins create interfaces: `bridge`, `ptp`, `macvlan`, `ipvlan`, `host-device`, `vlan`, `loopback` and `dummy`. The IPAM plugins are `host-local`, `dhcp` and `static`. The meta plugins add extra behaviour, such as `tuning` for sysctls, `portmap`, `bandwidth`, `firewall`, `sbr` for source-based routing, and `vrf`.

You can test a plugin by hand before you trust it. Create a namespace, then run `CNI_COMMAND=ADD CNI_CONTAINERID=x CNI_NETNS=/run/netns/test CNI_IFNAME=eth0 CNI_PATH=/opt/cni/bin /opt/cni/bin/bridge < config.json`, or use `cnitool`. Run `ADD` first, because that call creates the interface and the address. Then run `DEL` to check the cleanup.

#### Kubernetes network model (requirements)

Kubernetes makes four assumptions about the network. Each pod gets its own IP. All pods can communicate with all other pods without NAT, including pods on other nodes. Agents on a node, such as kubelet, can reach every pod on that node. Finally, a pod sees its own IP the same way other pods see it. The cluster must satisfy these rules, and the CNI does that work. It can use an overlay (VXLAN, Geneve or IPIP), routing (BGP or host routes), or cloud-native pod IPs from the VPC.

#### Common CNI implementations

Picture three ways to build a house. One builder uses a plain, reliable design that anyone can maintain. Another adds locks and alarms to every room. A third brings its own power and water supply. Each CNI plugin in the table is one of those builders. The table is easier to use when you ask what each plugin adds beyond basic connectivity, such as policy, encryption or secondary interfaces, and what it costs in return.

Many CNI implementations exist, and they differ in their data path and in what they add. The table compares the common ones. Use it as a lookup when you choose a CNI for a cluster.

| CNI | Data path | Notes |
|---|---|---|
| **Flannel** | Simple L3 overlay (VXLAN default; host-gw routed mode) using Kubernetes API/etcd for allocations | Minimal; no NetworkPolicy by itself |
| **Calico** | Routed (BGP via BIRD or Felix), optional IPIP/VXLAN overlay, eBPF dataplane; iptables/ipsets policy | Strong NetworkPolicy; no overlay needed with BGP; scales; integrates with fabric BGP (chapter 2.16) |
| **Cilium** | eBPF datapath replacing kube-proxy/iptables, identity-based policy L3-L7, optional VXLAN/Geneve or native routing, Hubble observability, BGP control plane | High performance; requires modern kernels |
| **AWS VPC CNI / GKE native / Azure CNI** | Pod IPs are VPC/subnet addresses (ENIs, alias IPs) | No overlay; pod IPs routable in the cloud network; IP exhaustion and per-node ENI limits |
| **Antrea** | Open vSwitch-based, Geneve/VXLAN, policy | OVS offload options |
| **Weave, Canal, kube-router, Kube-OVN** | Various | |
| **Multus** | **Meta-plugin** that attaches multiple CNI interfaces to a pod (`NetworkAttachmentDefinition` CRDs) | Required for secondary RDMA/SR-IOV interfaces |
| **SR-IOV CNI + device plugin**, **macvlan/ipvlan/host-device CNI** | Moves a VF/NIC into the pod's namespace | RDMA/GPUDirect data plane for AI |

Flannel is the simplest of these, and it does not enforce NetworkPolicy by itself. Calico and Cilium add strong policy. Multus is the piece you need when a GPU pod requires secondary RDMA or SR-IOV interfaces. Cilium requires modern kernels, so check your node kernels before you choose it.

### 5. Kubernetes pod networking walkthrough

The walkthrough follows a packet in four situations: the same node, different nodes, out to a service or the Internet, and host networking. In each case the question is the same, which is what the packet looks like on every wire it crosses.

#### Same node, bridge-based CNI (e.g. bridge/Flannel host-gw)

Start with two pods on one node that share a bridge, and follow the packet as you read. Pod A sends traffic out of its `eth0`, which is a veth. The packet reaches the host-side `vethXXX` on the bridge `cni0`, then the veth of pod B, and finally pod B. The pod CIDR of the node, such as 10.244.1.0/24, is local, and the bridge IP of the node is the gateway.

Routed CNIs take a different path, and you can see it in the routes. Calico gives each pod a /32 route on the host, such as `10.244.1.5 dev caliXXXX scope link`. Proxy ARP answers the ARP request of the pod for its default gateway at 169.254.1.1. Pod-to-pod traffic on the same node then goes pod, veth, host routing, veth, pod, with no bridge at all.

#### Different nodes

Follow one request from a pod on node 1 to a pod on node 2, step by step. The packet leaves the first pod through its veth and reaches the node's routing table. The route says the destination lives on another node, and it points at a tunnel device. The tunnel wraps the whole packet inside a new outer packet addressed to node 2. Node 2 unwraps it, sees the inner packet is for its local pod, and delivers it. The walkthrough is the same whichever overlay you use. Only the names of the devices and the port numbers change.

With an overlay such as VXLAN, IPIP or Geneve, the packet is wrapped in an outer packet. Take pod A at 10.244.1.5. Its packet goes to the host, where the route says that 10.244.2.0/24 goes via the tunnel device, which might be `flannel.1`, `tunl0` or `vxlan.calico`. The packet is encapsulated in UDP, or in IP-in-IP, and sent to the IP of node 2. Node 2 decapsulates it and delivers it to pod B at 10.244.2.7. The costs are MTU, CPU, and pod IPs that the fabric cannot see. To debug this path, run `ip route | grep 10.244`, `bridge fdb show dev flannel.1`, and `tcpdump -ni eth0 udp port 8472` for Flannel or Cilium VXLAN. For the port `4789` case, run the same `tcpdump` command with `4789` in place of `8472`.

Routed setups skip the encapsulation. Node 1 holds a route such as `10.244.2.0/24 via <node2 IP>`, which static config, BIRD or the CNI daemon installs. This needs L2 adjacency between the nodes for host-gw, or a fabric that learns the pod prefixes over BGP. It gives the best performance, and pod IPs stay visible in the fabric, which makes firewalling and monitoring easier.

In cloud-native setups, the pod IPs you see come from the VPC subnet, and the fabric routes them natively.

#### Pod to service and to the outside

Picture a pod that calls a service by a stable name. The pod has no idea which backend will answer. The packet is addressed to the service's virtual address, and the node's rules rewrite it to one real pod address chosen from a list. The reply is rewritten back, so the calling pod never sees the change. Traffic to the internet takes a different route, where the node replaces the pod address with its own address. The walkthrough below shows each of these two paths.

Traffic from a pod to a `ClusterIP` goes through kube-proxy, using iptables or IPVS, or through eBPF. These DNAT the traffic to a backend pod, as chapters 2.20 and 2.23 explain. Traffic from a pod to the outside is masqueraded, meaning SNAT to the node IP, unless pod IPs are routable and `ipMasq` is off. External traffic reaches pods through NodePort, LoadBalancer or Ingress.

#### Host networking, pause containers, DNS

Pods with `hostNetwork: true` share the namespace of the node. They skip the CNI and use host ports. Their DNS policy is `dnsPolicy: ClusterFirstWithHostNet`, which uses the DNS config of the host. Node agents such as kube-proxy, the CNI daemon, node-exporter and the DCGM exporter run this way. So do performance-critical workloads like NCCL over sockets.

Every pod normally has a `pause` container. It owns the namespace and keeps the namespace alive across container restarts. The kubelet writes `/etc/resolv.conf` so that it points at CoreDNS, with search domains and `ndots:5` (chapter 2.8). Kubernetes `Service` and `NetworkPolicy` semantics are covered in Part 5.

Host-network pods share the IP and port space of the node, so check for port conflicts before you schedule them there.

### 7. Debugging container networking

Picture an on-call engineer at night with a pod that cannot reach its peer. The fastest route to the answer is to stop guessing and to walk the path, one hop at a time, with the same checks each time. The checklist below does that. The commands run in the pod's namespace, not on the host, so they show the view the pod actually has.

Picture pod A that cannot reach pod B. Both pods report healthy, and both have an address. Someone suggests restarting the pods. This section offers a better habit. You find the namespace of the pod from the node, walk the path one hop at a time, and check each hop before moving on. Each check removes one layer from the suspect list, so the search narrows with every step.

When pod A cannot reach pod B, guessing wastes time. Work through a fixed order of checks instead, starting on the node where the pods run.

The commands below find the network namespace of the pod from the node, then inspect it.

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

Notice that `nsenter` runs the tools of the host inside the namespace of the pod. That is how you can use `ip`, `ss` and `tcpdump` on a pod that ships without them.

Work through the following eight checks in order. Each one rules out a layer before you move to the next.

1. Confirm that both pods have IPs and routes, using `ip route` in each namespace.
2. Confirm that A can reach its gateway and the host. That means the ARP entry resolves, the veth is up, and the host-side interface is up.
3. Check host forwarding (`net.ipv4.ip_forward`), `rp_filter`, and `bridge-nf-call-iptables` on the node.
4. For cross-node traffic, confirm that a route or tunnel to the node of B exists, and that the nodes can reach each other. Check the underlay ping, the MTU, and whether UDP 8472 or 4789, or BGP on TCP 179, is allowed by security groups or firewalls.
5. Check NetworkPolicy and iptables rules, using counters and `conntrack -L`.
6. Confirm that the destination listens on the right address, using `ss -tulpn` inside pod B. A service bound to localhost will not accept traffic from other pods.
7. If names are involved, check DNS.
8. Capture packets on the veth of A, the uplink of node 1, the uplink of node 2 and the veth of B. The captures show where the packet stops.

### 9. Common mistakes

Picture a team that spent a day chasing a slow training job, only to find that the job used the overlay interface, which nobody had named. Each mistake below leaves a similar trail. Read the list as a set of questions to ask before the first pod is scheduled, not after the first complaint.

Eight mistakes come up again and again. Keep them in mind when you debug.

- Forgetting to bring `lo` up inside a namespace is common. So are forgetting `ip_forward` or masquerade, and letting container subnets overlap with host or VPN ranges.
- Assuming bridged traffic is visible to iptables without `br_netfilter` settings. Kubernetes requires those settings.
- Using `eth0` inside GPU pods for NCCL, then wondering why the traffic goes through the overlay.
- Leaving the overlay MTU unreduced, or enabling jumbo frames on only some nodes.
- Debugging with tools that exist only in the host namespace. Use `nsenter` so you can run them inside the right namespace.
- Expecting macvlan containers to reach the host, or expecting macvlan and ipvlan to work on cloud networks that filter MACs or IPs.
- Treating `NetworkPolicy` as if it covers SR-IOV or RDMA secondary interfaces.
- Changing the CNI configuration without draining nodes, or leaving stale `/etc/cni/net.d` files from an old CNI. The lexically first file wins.

### 10. Interview angles

Interviewers ask these questions to see whether you can walk a packet through the layers in your own words. Start from the namespace, then describe the cable, then the bridge or route, then the NAT or tunnel, and finally the policy. Naming the layers in that order is itself a sign of understanding.

Interviewers use these questions to check whether you can explain the layers, not just name them. Practise answering each one out loud, in a few plain sentences.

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

A network namespace (`/proc/<pid>/ns/net`) gives its contents an independent copy of eight things. These are the network interfaces (including its own `lo`), IPv4 and IPv6 addresses, routing tables and `ip rule`s, ARP and ND neighbor tables, `netfilter` (`iptables` or `nftables`) rules and the `nf_conntrack` table, the TCP, UDP and Unix socket port space, `/proc/net/*`, and `net.*` sysctls. Kubernetes starts a small `pause` (sandbox) container first. Its only job is to create the Pod's network namespace and hold it open. Every application and sidecar container joins that namespace with `--network container:pause`, and they reach each other over `localhost`. If an app container crashes and restarts, the Pod's IP and `veth` stay in place.
</details>

<details>
<summary>2. What is a `veth` pair, and how do you find which host-side `veth` interface corresponds to a Pod's `eth0`?</summary>

A `veth` (*virtual Ethernet*) pair is a virtual patch cable made of two linked interfaces. A frame sent into one end comes out of the other end immediately, even when the two ends sit in different network namespaces. To map a Pod's `eth0` to its host-side `vethXXXX`, run **`sudo nsenter -t <pod_pid> -n ethtool -S eth0 | grep peer_ifindex`**. You can also run `ip -n <ns> link show eth0` and read the `@if<N>` suffix. Then match that index `<N>` on the host with **`ip -o link | grep "^<N>:"`**.
</details>

<details>
<summary>3. Why does Kubernetes require `net.bridge.bridge-nf-call-iptables = 1` (the `br_netfilter` module) on nodes using a bridge CNI?</summary>

A Linux L2 software bridge, such as `cni0` or `docker0`, normally forwards frames between its veth ports at Layer 2. It does not pass them through L3 `iptables` or `netfilter` hooks. Suppose Pod A on `cni0` reaches a Kubernetes `Service` `ClusterIP` backed by Pod B on the same node. `kube-proxy` DNATs the destination to Pod B. If Pod B's reply were bridged straight at L2, it would skip `netfilter` and `conntrack`. The source address would then not be un-DNATed back to the ClusterIP, and Pod A would reset the connection. Setting `bridge-nf-call-iptables = 1` sends bridged frames through the host's `iptables` and conntrack.
</details>

<details>
<summary>4. Compare a Bridge (`cni0`), a Routed `veth` (`Calico`), `macvlan`, and `ipvlan` (`L2`/`L3`) for connecting containers to the network.</summary>

- **Linux bridge (`cni0` or `docker0`)**: a virtual L2 switch that joins container veths on a node subnet, such as `10.244.1.0/24`.
- **Routed `veth` (Calico)**: no bridge. Each host-side `caliXXXX` veth is a point-to-point L3 link with a `/32` host route, such as `10.244.1.5 dev caliXXXX scope link`. The host answers the Pod's ARP for a dummy link-local gateway, `169.254.1.1`, using `proxy_arp`.
- **`macvlan`**: a sub-interface of a physical NIC with its own unique MAC address on the underlay LAN. It has low overhead and needs no NAT, but it can trip switch port-security MAC limits.
- **`ipvlan` (`mode l2` or `mode l3`)**: a sub-interface that shares the parent physical NIC's MAC address while giving each container a distinct IP. In L3 mode, the parent acts as a pure L3 router with zero broadcast traffic.
</details>

<details>
<summary>5. Why can't a Linux host communicate directly with `macvlan` or `ipvlan` containers created on its own physical parent NIC (`eth0`), and what is the fix?</summary>

By kernel design, `macvlan` and `ipvlan` send outgoing container frames straight toward the physical wire, below the host's `eth0` stack. They only hair-pin frames between sibling `macvlan` sub-interfaces. They never loop packets back up into the parent `eth0` interface. If you need the host to reach its own local `macvlan` containers, create a `macvlan` sub-interface in the host namespace too. Then route the container subnet through that sub-interface.
</details>

<details>
<summary>6. How do you provide a custom `/etc/resolv.conf` to an `ip netns` namespace without modifying the host's `/etc/resolv.conf`?</summary>

Create the file **`/etc/netns/<namespace-name>/resolv.conf`**. Whenever you run `ip netns exec <namespace-name> <cmd>`, `iproute2` creates a private mount namespace for that command. It then bind-mounts `/etc/netns/<namespace-name>/resolv.conf` over `/etc/resolv.conf`, so you never edit the host's own file.
</details>

<details>
<summary>7. Compare Docker's `CNM` (*Container Network Model*) with CNCF's `CNI` (*Container Network Interface*; Networking and Kubernetes, chapter 3).</summary>

- **Docker `CNM` (`libnetwork`)**: defines a **sandbox** (netns), an **endpoint** (veth or port), and a **network**. A long-running daemon, `dockerd`, manages them. The modes are `bridge`, `host`, `none`, `container:<id>`, `macvlan`, and Swarm `overlay`.
- **CNCF `CNI`**: a minimal, runtime-agnostic specification that Kubernetes adopts, along with containerd, CRI-O and Podman. It needs no required daemon. When a pod starts or stops, the container runtime runs a standalone CNI binary from **`/opt/cni/bin/`**. It passes `CNI_COMMAND` (`ADD`, `DEL`, `CHECK`, `VERSION`), `CNI_NETNS`, `CNI_CONTAINERID` and `CNI_IFNAME` as environment variables. It pipes the network JSON from **`/etc/cni/net.d/`** on `stdin`, and it reads the allocated IP and route result from `stdout`.
</details>

<details>
<summary>8. What is a CNI `IPAM` plugin, and what does a chained `.conflist` CNI configuration do?</summary>

A main CNI interface plugin, such as `bridge`, `ptp`, `macvlan` or `sriov`, creates the interface and hands IP allocation to an **IPAM** (*IP Address Management*) sub-plugin. The sub-plugin can be **`host-local`**, which allocates from a node-local subnet stored on disk. It can also be **`whereabouts`**, a cluster-wide, CRD-based IPAM for secondary Multus networks, or **`dhcp`**, or **`static`**. A **`.conflist`** file chains plugins in sequence on `ADD`, and in reverse order on `DEL`. For example, `bridge` creates the veth and assigns the IP, `portmap` programs `hostPort` DNAT, `bandwidth` programs `tc` token-bucket shaping, and `tuning` sets netns `sysctl`s.
</details>

<details>
<summary>9. What happens if two CNI configuration files exist in `/etc/cni/net.d/` on a Kubernetes node?</summary>

The container runtime, containerd or CRI-O, loads the **lexically first** `.conf` or `.conflist` file in `/etc/cni/net.d/`. For example, `05-cilium.conflist` beats `10-flannel.conflist`. If you leave stale config files behind during a CNI migration, they are a classic reason a node comes back after a reboot with the wrong CNI plugin.
</details>

<details>
<summary>10. State the three fundamental rules of the Kubernetes Network Model (Networking and Kubernetes, chapter 3; Production Kubernetes, chapter 5).</summary>

1. **Every Pod gets its own unique IP address**, shared by all containers inside that Pod.
2. **Every Pod can communicate with every other Pod across all nodes without NAT.**
3. **Agents on a node, such as `kubelet`, can communicate with all Pods on that node.** A Pod also sees its own IP address as the same address that other Pods see when they talk to it.
</details>

<details>
<summary>11. Compare `Flannel`, `Calico`, `Cilium`, and `AWS VPC CNI` / `GKE Alias IPs`.</summary>

- **Flannel**: a simple L3 VXLAN (UDP 8472) or `host-gw` CNI. It does not implement `NetworkPolicy` on its own.
- **Calico**: a pure L3 routed CNI, using `veth` `/32` host routes and BGP through BIRD to top-of-rack switches, or an optional IPIP or VXLAN overlay. It offers rich L3 and L4 `NetworkPolicy`, enforced with iptables and ipset or with eBPF.
- **Cilium**: an eBPF-native CNI that replaces the iptables rules of `kube-proxy` with eBPF maps and socket load balancing. It supports native routing or VXLAN and Geneve, enforces identity-based L3, L4 and L7 `NetworkPolicy`, including DNS-aware rules, and provides Hubble observability.
- **AWS VPC CNI and GKE Dataplane V2 (Alias IPs)**: assign first-class cloud VPC IP addresses directly to pods through ENIs or alias ranges. No overlay encapsulation is needed, and pod IPs are natively routable across the VPC. The cost is that pods consume VPC subnet IPs, and they can hit per-instance ENI and IP limits.
</details>

<details>
<summary>12. Why do multi-node GPU training Pods in Kubernetes need secondary networks (`Multus`), and how does the NVIDIA Network Operator wire them up?</summary>

A Pod's primary `eth0` connects to the cluster CNI, which is often a VXLAN overlay or a shared management network. That network lacks hardware RDMA offloads, lossless `PFC` and `ECN`, and rail-aligned topology. **`Multus`** is a meta-CNI plugin. It attaches `eth0` through the primary CNI, then reads the Pod's **`k8s.v1.cni.cncf.io/networks: rail0,rail1,...`** annotation. It then attaches secondary **`net1..net8`** interfaces, which are defined by **`NetworkAttachmentDefinition`** CRDs. The **NVIDIA Network Operator** automates the deployment of Multus, the `whereabouts` IPAM plugin, the **SR-IOV and RDMA Shared Device Plugin** (`rdma/hca_shared_devices_a`), and the NIC drivers and OFED.
</details>

<details>
<summary>13. Why does `NCCL` inside a Kubernetes Pod sometimes fall back to the slow primary `eth0` overlay instead of the RDMA rail interfaces, and how do you prevent it?</summary>

By default, `NCCL` scans the interfaces inside the container namespace for its out-of-band bootstrap and socket transport. It ignores only `lo` and `docker0`. Inside a Pod, the primary CNI interface is named **`eth0`**, so `NCCL` may pick `eth0`, the overlay, instead of the Multus secondary interface **`net1`**. Always set **`NCCL_SOCKET_IFNAME=net1`** (or `^eth0,lo,docker0`) and **`NCCL_IB_HCA=mlx5_0,mlx5_1,...`** explicitly in the Pod spec.
</details>

<details>
<summary>14. Why must a Kubernetes Pod that uses `RDMA` (`RoCEv2` or `InfiniBand`) be granted the `IPC_LOCK` Linux capability?</summary>

RDMA (`ibv_reg_mr`) requires pinning, or locking, memory pages in physical RAM. That lets the NIC's ASIC DMA directly to and from those addresses without the kernel paging them out to swap. In Linux, pinning memory above the default tiny `RLIMIT_MEMLOCK` of `64 KiB` requires the **`CAP_IPC_LOCK`** capability. In the Pod spec, that means `securityContext.capabilities.add: ["IPC_LOCK"]` together with `ulimit -l unlimited`. Without `IPC_LOCK`, `ibv_reg_mr` and `NCCL` fail immediately with `Cannot allocate memory`.
</details>

<details>
<summary>15. What are the trade-offs of running GPU training Pods with `hostNetwork: true` versus `Multus` + `SR-IOV` / `macvlan`?</summary>

- **`hostNetwork: true`** (with `dnsPolicy: ClusterFirstWithHostNet`): the Pod shares the host node's root network namespace directly. It gets instant visibility of all host RDMA NICs, with zero `veth` or overlay overhead and no Multus or SR-IOV complexity. However, all Pods on the node share the same IP and port space, which risks port collisions. These Pods cannot use per-Pod `NetworkPolicy`, and they can see host network sockets.
- **`Multus` + `SR-IOV` / `macvlan`**: each Pod gets its own isolated network namespace, a dedicated `eth0` for Kubernetes Services and `NetworkPolicy`, and dedicated hardware VF or RDMA interfaces, `net1..netN`. This suits multi-tenant isolation and partial-node GPU jobs, such as 2 GPUs plus 2 VFs per Pod.
</details>

<details>
<summary>16. How does the Kubernetes `Topology Manager` (`single-numa-node`) prevent cross-socket PCIe bottlenecks in GPU Pods?</summary>

On a dual-socket 8-GPU server, GPUs 0 to 3 and NICs 0 to 3 sit on NUMA node 0. GPUs 4 to 7 and NICs 4 to 7 sit on NUMA node 1. Without coordination, the GPU device plugin might allocate GPU 0 on node 0, while the SR-IOV or RDMA device plugin allocates NIC 5 on node 1, and the CPU Manager allocates cores on node 1. Every GPUDirect RDMA transfer then crosses the inter-socket UPI or Infinity Fabric link. Setting the kubelet **`Topology Manager`** policy to **`single-numa-node`** forces the CPU, GPU and NIC device plugins to allocate from the exact same NUMA node.
</details>

<details>
<summary>17. Does a Kubernetes `NetworkPolicy` filter traffic on secondary `Multus` `SR-IOV` or `macvlan` RDMA interfaces?</summary>

No. Standard Kubernetes `NetworkPolicy` controllers, such as Calico and Cilium, enforce rules only on the primary CNI interface, `eth0`. Secondary SR-IOV Virtual Functions and `macvlan` interfaces bypass the host software bridge and datapath, and they go straight to the NIC and switch. You must isolate them at the fabric layer, using VLANs, VRFs, InfiniBand `P_Key`s or BlueField DPU policies. A specialised multi-network policy controller can also do this.
</details>

<details>
<summary>18. Why can't you run `tcpdump` or `ip route` inside a minimal/distroless production container via `kubectl exec`, and how does `nsenter` solve it?</summary>

Production AI and microservice images leave out root shells, `tcpdump`, `ss` and `iproute2`. They also lack `CAP_NET_RAW` and `CAP_NET_ADMIN`. Instead of installing debug packages in the container, SSH to the Kubernetes worker node. Find the container's host PID with `PID=$(crictl inspect --output json <cid> | jq .info.pid)`. Then run **`sudo nsenter -t $PID -n tcpdump -ni eth0`**. That enters only the container's network namespace, while running the host's binary with the host's root privileges. As an alternative, use `kubectl debug -it <pod> --image=nicolaka/netshoot`.
</details>

<details>
<summary>19. How do you size the cluster Pod CIDR and per-node Pod CIDR mask (`--node-cidr-mask-size`) in Kubernetes?</summary>

Each node receives a slice of the cluster Pod CIDR, typically a `/24` per node. That gives 256 minus 2, or 254, usable Pod IPs, which is safely above the default `maxPods: 110`. A `/16` cluster CIDR, such as `10.244.0.0/16`, split into `/24`s supports at most 256 nodes. For a cluster of 1,000 or more GPU nodes, allocate at least a `/14` or `/12` cluster CIDR when you create the cluster. That way you never run out of node `/24` blocks.
</details>

<details>
<summary>20. Walk through the 8-step checklist when Pod A on Node 1 cannot reach Pod B on Node 2.</summary>

1. Inspect the Pod A and Pod B IPs and routes, using `nsenter -t <pid> -n ip addr` and `ip route`.
2. Verify that Pod A's veth and its host-side peer, found through `peer_ifindex`, are `UP`, and that ARP resolves.
3. On Node 1, verify `sysctl net.ipv4.ip_forward = 1`, `rp_filter`, and `bridge-nf-call-iptables`.
4. Check Node 1's route to Pod B's `/24` with `ip route get <podB_ip>`. Does it point to the tunnel (`flannel.1` or `cilium_vxlan`), or to a BGP peer via `<node2_ip>`?
5. Test underlay node-to-node reachability and MTU with `ping -M do -s 1472 <node2_ip>`. Verify that firewalls or security groups allow VXLAN (UDP 8472 or 4789) or BGP (TCP 179).
6. Check for `NetworkPolicy` drops with `cilium monitor --type drop` or `iptables -L -v -n`.
7. Verify that the process inside Pod B listens on `0.0.0.0`, not `127.0.0.1`, using `nsenter -t <pidB> -n ss -tulpn`.
8. Capture with `tcpdump` at four points: Pod A `eth0`, the Node 1 uplink, the Node 2 uplink, and Pod B `eth0`.
</details>

## 2.26 Packet capture from scratch: tcpdump, tshark, Wireshark and BPF-based tracing

### 1. How packet capture works

![Packet capture: tcpdump, BPF filters and capture-driven troubleshooting](/img/linux-prelims/67h-packet-capture.jpg)

*Figure: How capture works, tcpdump usage, and a capture-driven troubleshooting workflow.*

Picture a server that sends a reply, and the client says it never arrived. Before you blame the network, you need to know whether the packet ever left the machine, and exactly where a tool could have seen it. A capture is a camera that watches one point on the path. This section explains what the camera sees, what it does not see, and why two cameras on the same path can disagree. Once you know the camera's position, its footage becomes evidence you can trust.

Suppose a packet leaves your server and never reaches the peer. Before you blame the network, you need to know where in the kernel a capture can see that packet. The diagram shows the path a packet takes on the way in.

Here is what a capture actually does when it runs. Your tool asks the kernel for a copy of every packet that crosses one chosen point. The copy is taken from data the kernel is already moving, so the tool does not hold the packet back on its normal path. The packet keeps going to its destination. If a packet vanished before the tap point, the capture shows nothing for it, and that silence is itself a clue. It tells you the loss happened earlier on the path, not inside the application that is waiting for the reply.

Capture is a chain of pieces, and the first piece is the libpcap library. It is the portable capture layer. On Linux it opens an `AF_PACKET` socket, though specialised tools may use `AF_XDP` or DPDK instead. libpcap compiles your capture filter into BPF bytecode and attaches it to that socket. The kernel then discards packets that do not match, which costs very little. The matching packets are read from a memory-mapped ring buffer. In effect, the kernel does the sorting at the door, and only the guests on your list are carried inside.

Follow one ping through this chain to see the order of events. The NIC receives the echo request and hands the frame to its driver. The driver wraps the frame in the kernel's packet structure, the `sk_buff`, and the packet reaches the tap. If a capture is running with a matching filter, a copy goes into the ring buffer. Only then does the normal stack take over and produce the reply. The reply then passes the tap on its way out, so the same capture sees both directions. Each step adds a little time, and the capture adds its own small share on top.

Promiscuous mode lets the NIC accept frames that are not addressed to its own MAC. You need it to see the traffic of other hosts on a hub, a mirror port or a TAP. On a switched network without mirroring, you see only your own traffic, plus broadcast and multicast.

Think of a switch as a sorting office that delivers each letter only to its addressee. A mirror port is the office manager's copy of every letter that passes through one section. If you plug your capture host into the mirror, promiscuous mode lets it read letters it is not addressed to. Without the mirror, the switch never sends you someone else's frames, however promiscuous your NIC is set to be.

Snaplen, set with `-s`, is how many bytes you keep from each packet. The modern tcpdump default is 262144, which keeps the full packet. Truncating with `-s 96` or `-s 128` keeps only the headers. That is far lighter, exposes no payload, and is usually enough for the job.

A worked example makes the trade concrete. Take a web response packet that is a full 1500 bytes long. With `-s 96`, the capture stores only the first 96 bytes. Those bytes hold the Ethernet, IP and TCP headers and a few bytes of payload. The rest of the packet is discarded before it reaches the file. Most of the bytes never touch the disk, and the headers that answer most questions are still there. You give up the body, and in return the file stays small.

Timestamps come from the kernel when a packet is received, in microseconds or nanoseconds. Hardware NIC timestamps are more accurate for latency work. You request them with `tcpdump -j adapter` or `--time-stamp-precision=nano`. Run `ethtool -T eth0` to see whether your NIC supports them.

Where the tap sits changes what you see. On receive, the tap comes before most of the stack but after GRO merging by default. On transmit, the tap comes before the NIC. Checksum offload therefore makes outgoing packets show bad checksums, and TSO makes them look larger than the MTU. The kernel has not yet handed the packet to the NIC, so the checksum has not been filled in, and the NIC will do it later. A capture taken on the sending host is not a byte-exact copy of what reaches the wire. When exact wire frames matter, turn offloads off for a while with `ethtool -K eth0 tso off gso off gro off rx off tx off`, or capture on a mirror port or TAP.

Drop counts tell you where packets were lost. "N packets dropped by kernel" means the buffer of the capture socket overflowed. Raise `-B`, narrow the filter, write to fast storage, or truncate the packets. "N packets dropped by interface" means the NIC dropped them before the capture saw them. Capturing is best effort, and it uses CPU of its own.

A busy host is the usual place to see drops. Suppose you start a capture on a node that is already pushing its CPUs hard, and the summary reports drops by the kernel. The file you hold is missing packets, so any conclusion drawn from it is weak. Stop the capture, reduce the snaplen, narrow the filter, and capture again before you read anything into the first file. A capture that lost packets can look like a healthy network, and that is the most dangerous kind of wrong answer.

#### Capture points

Pick the capture point before you start, because each point shows a different slice of the traffic. The table lists the common choices and what each one sees.

| Where | Sees | Notes |
|---|---|---|
| On the host (interface) | Traffic of that interface (post-GRO RX, pre-offload TX) | Easiest; offload artefacts |
| `-i any` | All interfaces, "cooked" (SLL) headers without L2 detail | Convenient; loses VLAN/ordering details; do not use for exact timing |
| Inside a container/pod namespace | That namespace's veth view | `nsenter -t PID -n tcpdump` |
| On a bridge/veth host-side | Traffic crossing between namespaces | Compare both ends of a veth |
| Switch port mirror (SPAN), ERSPAN, TAP | Copy of a link, independent of host stack | Truth source for the wire; mirrored traffic can be dropped under congestion |
| NIC/DPU embedded capture | Hardware-accelerated capture | For RDMA: `tcpdump -i mlx5_0` with `rdma-core` supports RoCE mirror via the NIC; `ibdump` |
| In the kernel (tracepoints, `kfree_skb`, `pwru`) | Packet's path and drop locations without copying | Complements, doesn't replace, pcap |

Read the table as a guide to where your evidence will come from. The `-i any` row is the convenient choice, but it hides the details you need for timing. The switch mirror and TAP rows give you the wire itself, independent of the host.

A simple way to choose a point is to ask which packets you must see, and then pick the closest point that sees them. If the question is whether the server received the request, a capture on the server is the closest point. If the question is whether the request left the client at all, a capture on the client interface shows it, and the offload caveat above still applies. Moving the tap closer to the place you suspect is the habit that makes captures quick to read.

### 2. tcpdump

You can run `tcpdump` on the host where the problem shows up. The commands below cover the common cases, from listing interfaces to rotating files. Each line keeps the flags you need and a short note on what it does.

Picture an on-call engineer on a GPU node at two in the morning. The job on that node has stopped sending heartbeats, and the engineer has only a shell. Everything that follows is what that engineer would type, starting with the smallest command that proves whether a packet arrives at all.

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

The flags do most of the work. The `-n` and `-nn` flags stop name lookups, which would otherwise slow the output. The `-w` flag writes to a file, which is safer than reading live. The `-C` and `-W` flags create a ring buffer, and `-G` rotates files on a timer.

Read the sample command from left to right. Take `sudo tcpdump -nni eth0 -s 96 -w /tmp/c.pcap 'host 10.0.0.5 and tcp'` one piece at a time. `sudo` gives the process the right to open a raw socket. `-nni eth0` says no name lookups and listen on the eth0 interface. `-s 96` keeps the first 96 bytes of each packet. `-w` sends the packets to a file rather than the screen. The quoted text is the filter, and the single quotes stop the shell from reading the spaces and the ampersand. Each piece has one job, and you can change one piece without touching the others.

#### What tcpdump shows on the wire

Your system normally ignores traffic that is not addressed to one of its MAC addresses. To see everything that crosses the network, `tcpdump` puts the network interface card into promiscuous mode. It then reports every packet it sees. Running `tcpdump` with no arguments produces output like this, which includes an ARP request and a web connection:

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

The first line is an ARP request, asking who owns an address, and the reply follows it. The remaining lines are the TCP packets of the web connection. The last two lines are the summary. They count the packets the filter matched and the packets the kernel dropped.

Read the output the way you would read a short conversation. The first two lines are the two hosts finding each other's link address, because the client needs the server's MAC address before it can send a frame. The third line is the client's SYN, the packet that asks to open a connection. The fourth is the server's SYN-ACK, which says yes and asks for the same in return. The fifth line is the client's bare ACK. Only after those three packets does data start, on the sixth line. The closing summary says that the filter matched nine packets and the kernel dropped none, so the picture is complete.

#### Capture filter syntax (pcap-filter)

A capture filter is an expression built from primitives. Each primitive can carry a qualifier, such as a type (`host`, `net`, `port` or `portrange`), a direction (`src`, `dst` or `src or dst`) and a protocol (`ether`, `ip`, `ip6`, `arp`, `tcp`, `udp`, `icmp`, `icmp6` or `vlan`). You join the pieces with `and`/`&&`, `or`/`||` and `not`/`!`, and group them with parentheses when the order matters. Read the expression like a sentence: "host this and port that, but not from there".

Take the expression `host 10.0.0.5 and not port 22` and read it as a sentence. It means packets that involve 10.0.0.5, but not the ones that touch port 22. Now add an `or`. The expression `tcp port 443 or udp port 53` matches two separate groups, and a packet needs to fit only one of them. Putting `and` and `or` side by side without parentheses invites mistakes, so group the parts with parentheses whenever the meaning depends on the order.

The table turns common goals into filters you can copy.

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
| VLAN tagged | `vlan` ; `vlan 100` (filter after `vlan` keyword shifts offsets) |
| VXLAN | `udp port 4789` (outer); inner filtering needs Wireshark/tshark or `udp[8:2]` offsets |
| RoCEv2 | `udp dst port 4791` |
| PFC pause frames | `ether proto 0x8808` |
| TTL low | `ip[8] < 5` |
| DSCP EF | `ip[1] & 0xfc == 0xb8` ; ECN CE: `ip[1] & 0x3 == 3` |
| Specific flow | `host 10.0.0.5 and host 10.0.0.9 and tcp port 443` |

Tcpdump prints TCP flags as short letters in each line. `S` means SYN, and `S.` means SYN-ACK. A dot alone means ACK, `P.` means PSH-ACK, `F.` means FIN-ACK, and `R` or `R.` means RST. A typical line looks like this: `10:00:00.123456 IP 10.0.0.2.51234 > 10.0.0.5.443: Flags [S], seq 1000, win 64240, options [mss 1460,sackOK,TS val 1 ecr 0,nop,wscale 7], length 0`.

The flags tell a story when you read them in order. A connection opens with a SYN from the client. The server answers with a SYN-ACK, which carries its own SYN and an acknowledgement of the client's. The client sends a plain ACK to finish the handshake. Data then flows in PSH-ACK packets, which push bytes up to the application. When one side is done, it sends FIN-ACK. A reset with an R means the other side refuses the connection or tears it down at once. If you see a SYN with no reply after it, the story stops at the first line, and the next question is who stayed silent.

Good habits make these captures easier to trust. Capture to a file, filter narrowly, truncate, and leave out your SSH session. Keep the clocks of your hosts in sync with NTP or PTP when you correlate captures, and capture at both ends to see what each side saw. Record the exact command, the host and the interface in your case notes so that someone else can repeat the capture.

Consider why the advice about clocks matters. Two captures, one on each side of a connection, can seem to disagree about the order of events. A server's reply can appear to arrive before the request was sent, only because the two clocks differ. Before you conclude that a packet was reordered, check the clocks. Then match the packets by sequence number rather than by time, because sequence numbers do not depend on any clock.

#### Primitives and operators

A filter is built from primitives, which are its basic elements. The table lists the most important ones.

| Primitive | Packet specification |
|---|---|
| `tcp` | TCP packets |
| `udp` | UDP packets |
| `ip` | IPv4 packets |
| `ip6` | IPv6 packets |
| `port` *port* | TCP and/or UDP packets to or from port *port* |
| `host` *host* | Packets to or from host *host* |
| `net` *network* | Packets to or from network *network* |

Operators combine primitives. The `or` operator passes a packet when either side of it is true. The `and` operator requires both sides to be true, and `!` negates a condition. You can group operators with parentheses. Two examples show the difference:

```bash
sudo tcpdump tcp
sudo tcpdump udp or port 80 or port 443
```

The first command shows only TCP packets. The second shows UDP packets, plus any packet on port 80 or port 443. If you do serious work with `tcpdump`, read the `pcap-filter(7)` manual page. Its section on primitives is the reference you will return to.

#### Permission to capture

Here is a moment of temptation that comes up often. A developer is sure the API returns a wrong field, and wants to see the whole body in the capture. The capture can show the body, and it can also show a password typed into a plain HTTP form, or a model prompt that a customer wrote in confidence. Before you widen the snaplen or add `-A`, decide what you really need to see. Often the headers answer the question, and the body is data you should not collect at all.

`tcpdump` shows more than most people expect. The output in this chapter includes only the TCP and IP header details. You can also make `tcpdump` print the entire packet contents. Most important network traffic is now encrypted with TLS, but headers and metadata still reveal a lot. Who talked to whom, when, and how much is often enough to tell a story.

Even though most traffic is encrypted, you should not snoop around on a network unless you own it or have permission. Ask before you capture on a network that someone else runs.

### 7. A capture-driven troubleshooting workflow

Picture an intermittent reset that happens on a connection between two services. Nobody can reproduce it on demand, and the logs say only that the peer closed the connection. A capture is the right tool, but only if you set it up before the next reset and know what question it must answer. The workflow below is the order of work that turns a vague complaint into a question a capture can answer.

Walk through the setup for this kind of fault. You put a ring buffer on the client and another on the server, and each one stops when a reset appears, so the packets from before the reset are kept. The next time the reset fires, both files hold the moments before it. Opening the two files together shows whether the reset started on the client, on the server, or on a middlebox between them.

Captures work best when you follow a fixed sequence, because a vague question produces a vague capture. A capture of everything answers nothing, and a capture aimed at one question often answers it in a minute. The steps below take you from a precise question to a verified fix.

A short example shows how the sequence pays off. Suppose the client capture shows a SYN-ACK arriving, and the server capture shows that same SYN-ACK leaving with the same sequence numbers. The packet is gone between the two hosts, not inside the server. Your next question moves to the route and the NAT that sit between them. The pattern is useful because it turns a vague 'connection failed' into one segment of the path that you can inspect.

1. **State the question precisely** ("Does the SYN reach the server? Where is it dropped?").
2. **Choose capture points**: the client, the server, both sides of a firewall, NAT or load balancer, or a switch mirror.
3. **Write the narrowest filter** that answers the question. Leave out your management session, and if the event is intermittent, capture to file with a ring buffer.
4. **Reproduce the problem**, and note the exact times, addresses and the log lines of the application.
5. **Open the files together** and align them by time. Follow one connection, and compare what left A with what arrived at B. Any difference points to the device between them, such as NAT rewriting, MSS clamping, dropped options, injected resets or an MTU mismatch.
6. **Confirm with counters and BPF tools**, using `nstat`, `ss -ti`, `tcpretrans`, `tcpdrop`, `conntrack`, and your firewall counters.
7. **Fix the problem and capture again** to verify that the symptom has gone.

Certain patterns show up again and again, and they point to a cause. A SYN at the server with no SYN-ACK back suggests a server firewall or a full listen queue. A SYN-ACK seen at the server but not at the client suggests the return path, an asymmetric route or NAT. Data sent with repeated retransmissions and no ICMP points to an MTU black hole or a stateful device that drops the packets. Duplicate ACKs and SACK show loss on the path. An RST from a different TTL points to a middlebox. A long idle period followed by a reset points to a timeout. Gaps of exactly 200 ms or 1 s point to RTO or delayed ACK, and DNS answers that arrive after 5 s point to a resolver timeout. A ClientHello followed by nothing suggests TLS interception or an MTU problem, since post-quantum key shares make ClientHellos large. Pause frames at multi-kHz rates on one priority point to a PFC storm. Finally, if ECN-marked packets arrive but no CNP comes back, the DCQCN of the NIC is probably misconfigured.

Use the patterns as first guesses, and confirm each one with a second source. A retransmit storm with no ICMP reply might be an MTU black hole, but a stateful firewall can cause the same picture. Check the firewall counters and the path MTU before you change any setting. A guess that a counter agrees with is a conclusion, and a guess that nothing else supports is only a hypothesis.

### 9. Common mistakes

Imagine an engineer who runs `tcpdump` live over an SSH session to a busy node. Within seconds the terminal fills with lines, and each line is a new SSH packet that the capture then records and prints again. Nothing is broken on the node, but the capture is useless, and the session slows down. That is the feedback loop the next paragraph describes, and it is the most common self-inflicted problem with live captures.

The first group concerns the command itself. Running `tcpdump` live over SSH without excluding the SSH port creates a feedback loop, because every packet you print is carried over the connection that you are watching, and that produces more packets to print. Name resolution left on is a mistake too. Heavy bpftrace probes, such as a per-packet printf, can hurt a busy production host.

The second group concerns reading the evidence. Outbound bad checksums and giant frames look like network faults, but they are usually offload effects. The expert warnings of Wireshark also need context. An "out of order" flag from a multi-queue capture tells you about the capture, not the network. Do not trust a drop-free result from an overloaded host, and check for "dropped by kernel".

The third group concerns scope and timing. `-i any` hides VLAN and L2 details, so it is poor for timing analysis. Capturing one side only leaves the other side a guess. Captures from unsynchronised clocks cannot be compared reliably. Kernel captures miss RDMA traffic, and you should never decrypt TLS in production or share a raw capture that contains secrets.

Avoid these habits, and the capture is far more likely to show what happened on the wire.

### 10. Interview angles

Each question below comes from the chapter. Use them to check whether you can explain the material out loud. Each one tests a different part of it, from how a filter runs in the kernel to how you would capture RoCE traffic.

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

`tcpdump` hands the work to **libpcap**, which opens an `AF_PACKET` socket on Linux. It compiles your filter string, such as `'tcp port 443'`, into BPF bytecode, which you can inspect with `tcpdump -d`. The filter is attached in the kernel with `SO_ATTACH_BPF`. As the driver and NAPI build `sk_buff`s, the kernel taps the `AF_PACKET` hook and runs the BPF filter there. Non-matching packets are discarded right away at almost no cost. Only matching packets are copied, cut to the `-s` snaplen, into a shared memory-mapped **`PACKET_MMAP`** (`TPACKET_V3`) ring buffer, which tcpdump reads.
</details>

<details>
<summary>2. Why do captures taken on the sending host show `[bad tcp cksum]` and `64 KiB` segments even on a healthy `1500`-MTU network?</summary>

The `AF_PACKET` tap sees outgoing packets in the kernel, before they reach the NIC hardware. With TX checksum offload, the kernel writes only a pseudo-header seed, and the NIC fills in the real TCP checksum on the wire. With TSO (TCP Segmentation Offload) and GSO, the kernel passes a `64 KiB` super-packet through the tap, and the NIC cuts it into `1460`-byte `MSS` frames in hardware. GRO is the receive-side counterpart. Neither effect is a network error, unless the receiving side sees the problem after the wire.
</details>

<details>
<summary>3. At the end of a `tcpdump` run, what is the difference between `"N packets dropped by kernel"` and `"N packets dropped by interface"`?</summary>

- **`N packets dropped by kernel`**: the `AF_PACKET` capture ring buffer overflowed. tcpdump, disk I/O, terminal printing or DNS lookups could not drain the packets fast enough. To fix it, use `-nn`, write to a file with `-w`, truncate headers with `-s 96`, narrow the BPF filter, or increase the buffer with `-B 65536`.
- **`N packets dropped by interface`**: the NIC or driver dropped the packets before they reached the capture tap.
</details>

<details>
<summary>4. Why should you always pass `-nn` and `not port 22` when running `tcpdump` over an interactive SSH session, and why avoid `-i any` for latency analysis?</summary>

Without `-nn`, tcpdump performs reverse DNS (`PTR`) lookups for every IP address and resolves service names too. That stalls the output and creates a storm of DNS packets, which the capture then records. Without `not port 22`, every line tcpdump prints over your SSH session becomes a new SSH packet. tcpdump captures that packet and prints it again, which makes an endless feedback loop. The `-i any` option uses Linux "cooked" (`SLL`) headers. These strip the Layer 2 Ethernet and VLAN details and mix packets from physical NICs, bridges and `veth`s. The same packet can therefore appear several times as it crosses internal hops.
</details>

<details>
<summary>5. How do you configure `tcpdump` to capture header-only packets into a rolling 1 GB ring buffer (`10 x 100 MB` files) or rotate files every 5 minutes?</summary>

- **Size-based ring buffer (`10` files of `100 MB` each, overwriting the oldest)**:
`sudo tcpdump -nni eth0 -s 96 -B 65536 -C 100 -W 10 -w /var/tmp/ring.pcap 'not port 22'`
- **Time-based rotation (every `300` seconds)**:
`sudo tcpdump -nni eth0 -s 96 -G 300 -w '/var/tmp/cap-%Y%m%d-%H%M%S.pcap' 'not port 22'`

Add `-Z tcpdump` to drop root privileges after the socket opens.
</details>

<details>
<summary>6. Write the `pcap-filter` byte-offset expressions to match: (a) pure TCP `SYN`s (no `ACK`), (b) `RST` or `FIN`, (c) DSCP `EF` (`46`), and (d) ECN `CE` (`11b`).</summary>

- **Pure TCP `SYN`**: `'tcp[tcpflags] & (tcp-syn|tcp-ack) == tcp-syn'`
- **TCP `RST` or `FIN`**: `'tcp[tcpflags] & (tcp-rst|tcp-fin) != 0'`
- **DSCP `EF` (`46`)**: `46` shifted left by 2 bits gives `184`, which is `0xb8`. The filter is `'ip[1] & 0xfc == 0xb8'`.
- **ECN `CE` (`3`)**: `3` sits in the bottom 2 bits of the ToS byte. The filter is `'ip[1] & 0x03 == 3'`.
</details>

<details>
<summary>7. What happens to byte offsets when you filter on `vlan` in `tcpdump` (`pcap-filter`), and what are the EtherTypes/ports for `PFC`, `LACP`, `LLDP`, `VXLAN`, and `RoCEv2`?</summary>

When you put the `vlan` keyword in a `pcap-filter` expression, such as `vlan and host 10.0.0.5` or `vlan 100 and tcp port 443`, the filter matches `802.1Q`-tagged frames. It also shifts every later header offset in the expression by `+4` bytes to allow for the VLAN tag. The AI fabric identifiers are these:

- **PFC Pause**: `ether proto 0x8808`
- **LACP**: `ether proto 0x8809`
- **LLDP**: `ether proto 0x88cc`
- **VXLAN**: `udp port 4789`, and `8472` also appears
- **RoCEv2**: `udp dst port 4791`
</details>

<details>
<summary>8. What is the difference between a Capture Filter (`-f`) and a Display Filter (`-Y`) in `tshark` / Wireshark?</summary>

A capture filter, such as `tshark -f 'host 10.0.0.5 and tcp port 443'`, uses libpcap syntax and compiles to kernel BPF. It discards non-matching packets during the live capture, before they reach disk. That is fast and saves disk space, but it cannot filter on stateful Layer 7 fields.

A display filter, such as `tshark -Y 'tcp.analysis.retransmission || http2.headers.status == "500"'`, uses Wireshark's protocol dissectors after the capture, or when you read a file with `-r file.pcap`. It supports stateful TCP analysis and reassembled streams. It also reads inner tunnel headers, such as `vxlan.vni == 10100`, and RoCEv2 fields, such as `ib.bth.opcode == 129`.
</details>

<details>
<summary>9. How do you decrypt TLS 1.2 and TLS 1.3 traffic in Wireshark or `tshark` during a lab investigation?</summary>

TLS 1.3 uses ephemeral Diffie-Hellman, which gives forward secrecy. So the server's private key file cannot decrypt a capture. Instead, set the `SSLKEYLOGFILE` environment variable in the client process. Curl, Chrome, Firefox, Python with OpenSSL, and Go through `KeyLogWriter` all support it:

`SSLKEYLOGFILE=/tmp/keys.log curl https://api.lab.internal/`

Then pass the key log to `tshark` with `tshark -r c.pcap -o tls.keylog_file:/tmp/keys.log -Y http2`. In Wireshark, set the same file under Edit → Preferences → Protocols → TLS → (Pre)-Master-Secret log filename.
</details>

<details>
<summary>10. What do `editcap`, `mergecap`, and `capinfos` do when working with large `.pcap` files?</summary>

- **`capinfos c.pcap`** prints summary metadata: the packet count, file size, capture start and end times, average packet and bit rates, and the snaplen.
- **`editcap`** cuts a huge capture into smaller files by packet count, as in `editcap -c 100000 big.pcap chunk.pcap`, or by time window, as in `editcap -A "2026-10-27 10:00:00" -B "2026-10-27 10:02:00" in.pcap slice.pcap`. It can also remove duplicate packets with `editcap -d`.
- **`mergecap -w merged.pcap a.pcap b.pcap`** merges captures from several interfaces or hosts in chronological timestamp order.
</details>

<details>
<summary>11. In a Wireshark / `tshark` TCP trace, how do you recognize: (a) a middlebox stripping Window Scale, (b) a Receiver bottleneck (`Zero Window`), and (c) Nagle + Delayed ACK stalls?</summary>

(a) **Stripped Window Scale**: the client's SYN includes `wscale 7`, and the server's SYN-ACK, captured on the server, includes `wscale 7` too. But the SYN-ACK that arrives at the client has no `wscale`. That caps the receive window at `65,535` bytes, which shows up as `tcp.analysis.window_full`.

(b) **Receiver bottleneck**: you see `tcp.analysis.zero_window`, because the receiver advertised `win 0`. The sender then sends periodic 1-byte `ZeroWindowProbe` packets until the receiving app reads its socket and the receiver sends a `WindowUpdate`.

(c) **Nagle + Delayed ACK**: recurring gaps of about `40 ms` (`0.040 s`) in `frame.time_delta` appear between a small write, smaller than the MSS, and the receiver's bare ACK. The second part of the request is sent only after that ACK.
</details>

<details>
<summary>12. How do you prove from a packet capture that a `RST` packet was injected by an intermediate firewall/NAT rather than sent by the remote server?</summary>

Compare the `RST` packet's IP TTL, along with its IP Identification sequence and timestamp options, against the TTL of the normal `SYN-ACK` and data packets you already received from that server. Suppose the server's normal packets arrive with `TTL = 58`, six hops away, but the `RST` arrives with `TTL = 63` or `254`, one hop away. Or suppose a capture taken directly on the remote server never shows the server sending that `RST`. Either way, a middlebox such as a firewall, a NAT idle timeout or a DPI appliance forged and injected the `RST`.
</details>

<details>
<summary>13. Why can't standard `tcpdump -ni eth0` capture `RoCEv2` or `InfiniBand` RDMA traffic on a GPU server, and how do you capture it?</summary>

RDMA, whether through `ibverbs` or `GPUDirect RDMA`, bypasses the Linux kernel network stack and the `AF_PACKET` hooks completely. Work requests go straight from user space or the GPU to the ConnectX NIC hardware, over PCIe MMIO and DMA. So you must use one of two methods. The first is NIC hardware sniffer offload, with `ibdump` or `tcpdump -i mlx5_0` through `rdma-core`, or DOCA devlink packet-trap or mirror. The second is switch port mirroring with `SPAN` or `ERSPAN`, or a passive optical `TAP` that sends a copy of the wire to a separate capture host.
</details>

<details>
<summary>14. What do you look for when inspecting a `RoCEv2` (`UDP 4791`) or `PFC` (`0x8808`) capture in Wireshark?</summary>

- **In `PFC` (`eth.type == 0x8808`)**: check the `Class Enable Vector`, which shows the paused priority, from `0` to `7`, for example priority `3`. Then check the `Time` quanta. A value of `0` means `XON`, which resumes traffic, and `65535` is the maximum `XOFF` pause. Watch for pause frames that fire continuously at multi-kHz rates. That pattern is a PFC storm.
- **In `RoCEv2` (`udp.dstport == 4791`, Decode As `RoCE`)**: check the outer IP `DSCP`, `26` against `48`, and the `ECN` bits, `ECT(0)` as `10` against `CE` as `11`. Check the InfiniBand Base Transport Header (`BTH`) `opcode`. It can be `RDMA WRITE`, `ACK`, or the `0x81 = 129` Congestion Notification Packet (`CNP`). Last, check the destination queue pair (`dqpn`) and the 24-bit Packet Sequence Number (`PSN`) for gaps and retransmissions.
</details>

<details>
<summary>15. Compare Switch `SPAN`, `ERSPAN`, and a Passive Optical `TAP` for capturing fabric links.</summary>

- **`SPAN` (local port mirror)**: the switch ASIC copies RX and TX frames from source ports to a local destination port on the same switch.
- **`ERSPAN` (Encapsulated Remote SPAN)**: the switch wraps mirrored frames in `GRE` and routes them over the IP fabric to a remote capture server.

For both SPAN and ERSPAN, a caveat applies. If the mirror destination port is oversubscribed, for example when you mirror both RX and TX of a `400G` link onto a `100G` or `400G` port, the switch drops mirrored packets first.

- **Passive optical `TAP`**: an unpowered optical prism splitter placed inline on the fiber sends an exact physical copy of the light, in both directions, to a capture card. It has zero packet loss and zero added latency, and it keeps bad-CRC and physical errors intact.
</details>

<details>
<summary>16. How do you capture traffic inside a Kubernetes Pod when the container image does not have `tcpdump` installed?</summary>

You can do either of two things. First, SSH to the worker node, find the Pod's host PID with `PID=$(crictl inspectp <pod-id> | jq .info.pid)`, and run `sudo nsenter -t $PID -n tcpdump -nni eth0 -s 96 -w /tmp/pod.pcap`. That runs the node's `tcpdump` binary inside the Pod's network namespace. Second, attach an ephemeral debug container that shares the Pod's network namespace, with `kubectl debug -it <pod> --image=nicolaka/netshoot --target=<container>`. The `kubectl sniff` plugin, ksniff, also works.
</details>

<details>
<summary>17. How do `BCC` and `bpftrace` differ in architecture and use cases (Systems Performance, chapter 15)?</summary>

Both compile instrumentation into verified eBPF kernel bytecode, attached to `kprobes`, `kretprobes`, `tracepoints`, `uprobes` and USDT probes. They differ in what you get from them.

- **`BCC` (*BPF Compiler Collection*)**, along with the modern CO-RE `libbpf-tools`, provides production-ready, parameterised command-line tools. Examples are `tcplife`, `tcpretrans`, `tcpconnlat`, `tcpdrop` and `tcptop`, plus the multi-purpose `funccount`, `trace`, `argdist` and `stackcount`. They are written in C with Python or libbpf.
- **`bpftrace`** is a concise, AWK- and DTrace-like scripting language, in the form `probe /filter/ { @map[key] = count(); }`. It is built for writing one-liners and short scripts on the fly, in seconds.
</details>

<details>
<summary>18. Why should you prefer kernel `tracepoint`s (such as `tracepoint:tcp:tcp_retransmit_skb` and `tracepoint:skb:kfree_skb`) over `kprobe`s when writing `bpftrace` scripts (Systems Performance, chapter 15)?</summary>

`kprobe`s hook internal kernel C function names and register arguments, such as `arg0` and `arg1`. The compiler can rename or inline those functions, and the parameter order can change between Linux kernel versions. Kernel `tracepoint`s are stable, deliberately maintained hook points that kernel developers place. Examples include `tracepoint:tcp:*`, `tracepoint:skb:*`, `tracepoint:sock:*` and `tracepoint:net:*`. Each one has named, typed `args->field` structures, which you can inspect with `sudo bpftrace -lv 'tracepoint:tcp:tcp_retransmit_skb'`.
</details>

<details>
<summary>19. How can you inspect the unencrypted plaintext of an application's TLS traffic on a host WITHOUT having `SSLKEYLOGFILE` enabled?</summary>

Attach a user-space `uprobe` or `uretprobe` directly to the TLS library functions, using bpftrace or BCC's `sslsniff`. Examples are `uprobe:/usr/lib/x86_64-linux-gnu/libssl.so.3:SSL_write` and `SSL_read`, or Go's `crypto/tls.(*Conn).Write`, GnuTLS, or NSS. The probe reads the buffer from the process's memory just before OpenSSL encrypts it, or just after OpenSSL decrypts it.
</details>

<details>
<summary>20. Walk through the 7-step Capture-Driven Troubleshooting Workflow when investigating an intermittent network stall.</summary>

1. **State a falsifiable question**, such as: when the RPC times out after 2s, did the request packet leave Client A, and did it arrive at Server B?
2. **Select simultaneous capture points** on both Client A's and Server B's interfaces, with clocks synchronised by `PTP` or `chrony`.
3. **Write the narrowest BPF capture filter** that excludes SSH, such as `host <A> and host <B> and tcp port <P>`. Truncate headers with `-s 128` and use a rolling ring buffer, `-C 100 -W 10`.
4. **Reproduce the problem or wait for the trigger**, and record the exact timestamp and the client's ephemeral port.
5. **Diff the two `.pcap` files** on that exact 5-tuple, to see what changed or vanished between A and B.
6. **Correlate with kernel counters and eBPF**, using `nstat`, `ss -ti`, `tcpretrans` and `tcpdrop`.
7. **Apply the fix, capture again to prove the problem is gone, and delete the `.pcap` files securely.**
</details>
