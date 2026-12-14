---
id: "tr-net-01"
title: "How networks work: a packet's journey and the layers"
sidebar_label: "1. Packet journey and layers"
sidebar_position: 1
description: "What happens when you curl a URL end to end, and the layered model, encapsulation and the planes of a network."
---

# How networks work: a packet's journey and the layers


A training job cannot reach its object store, or a pod cannot resolve a name, and the team starts to blame the server. Most of these problems are network problems, and the first skill is to find which step of the journey failed. This chapter follows one request from the command line to the server and back. Then it explains the layers and planes that make that journey work.

## Basics before you start

In simple words, a network is a set of machines that pass messages to each other over wires and radio links.

- **Network.** Several devices connected so that they can exchange data. Your laptop, a router and a server together already form a small network.
- **Packet.** A packet is a small chunk of data with a header in front. The header holds the addresses the network needs to move it, a bit like the address written on an envelope. A large file is sent as many packets.
- **Protocol.** A protocol is an agreed set of rules for one kind of conversation. HTTP says how a web request is written. DNS says how a name is looked up. Both sides must follow the same rules, like two people agreeing to speak the same language.
- **Layer.** A layer is one level of the stack, with one job. Each layer uses the layer below it and offers a service to the layer above. Part 2.2 explains the layers in full.
- **Address.** An address says where a device is. An IP address, such as 93.184.216.34, identifies a machine and is used for routing across networks. A MAC address identifies one network card on one local link. A name such as example.com is for people, and DNS turns it into an IP address.
- **Port.** A port is a number from 0 to 65535 that tells the receiving machine which program should get the data. One IP address can run many services, each on its own port. HTTPS uses port 443 by default.
- **Socket.** A socket is a program's handle for one network conversation. The kernel creates it, and the program reads and writes through it, like a numbered phone line. A connection is identified by the pair of sockets at its two ends.

Tiny example: when your browser opens `https://example.com`, it asks DNS for an IP address, opens a socket to that address on port 443, and sends an HTTPS request through that socket.

## 2.1 What happens when you curl a URL: a packet's journey end to end

### Basics before you start

In simple words, one `curl` command needs several small steps, and each step has its own job and its own way of failing.

- **DNS (Domain Name System)** turns a name into an IP address. It is the phone book of the Internet.
- **TCP (Transmission Control Protocol)** makes a reliable connection. It checks that the data arrives, in order, and it resends whatever is lost.
- **TLS (Transport Layer Security)** encrypts the connection, and it proves the server's identity with a certificate. HTTPS is plain HTTP carried inside TLS.
- **HTTP (HyperText Transfer Protocol)** is the request and response language. A request such as `GET /` asks the server for its home page.

Tiny example: `curl https://example.com/` runs these four steps in this order: DNS, TCP, TLS and then HTTP. Each step can be timed and tested on its own, which is why the rest of this part goes through them one at a time.


### 1. The whole journey at a glance

![curl journey](/img/tr/net-01/01-curl-journey.jpg)

*Figure 2.1.1. The nine steps of one curl request and the command that shows each.*

A network request is like sending a parcel: you need the street address for a name, the local post office picks a truck, depots hand it on, and the far end checks it is really for them. Read the sequence top to bottom, following the steps in order.

Every packet between user and server crosses the same sequence: process → socket → TCP/IP stack → queueing discipline → NIC driver → wire → switch → router(s) → … → server NIC → stack → process. Each stop gets its own section below, so keep this order in mind.

### 3. Step 1: name resolution (what is the IP address?)

`curl` has a name but computers route by IP addresses. The C library function `getaddrinfo()` turns `example.com` into addresses. On a typical Linux system the lookup runs in seven stages, cheapest first:

1. **`/etc/nsswitch.conf`** is the rule sheet saying where to look and in what order. Its `hosts:` line is usually `files dns` on older systems, or `files mdns4_minimal [NOTFOUND=return] resolve [!UNAVAIL=return] dns` on systemd systems. Either way `files` comes first.
2. **`/etc/hosts`** is your machine's private address book of static overrides (`127.0.0.1 localhost`). A match ends the lookup with no network traffic, which is also why a forgotten line here can silently point a name somewhere unexpected. Keep it short.
3. **A stub resolver or local cache.** On systemd distributions `/etc/resolv.conf` often points at `127.0.0.53`, the `systemd-resolved` stub (or a caching daemon such as `dnsmasq`, `unbound` or `nscd`). `resolvectl status` shows the real upstream servers and DNS domains per link.
4. **`search` domains and `ndots`.** If a name has fewer dots than `ndots`, the resolver tries it with each `search` suffix first, so a bare `myhost` may become `myhost.corp.example.com`. The default `ndots` is 1, and Kubernetes sets it to 5. This helps with short names but quietly turns one lookup into several.
5. **The DNS query itself.** The resolver sends a UDP datagram to port 53 of the configured name server, retries, and switches to TCP when the answer is truncated or large. Modern resolvers ask for **A** (IPv4) and **AAAA** (IPv6) records in parallel. So the first packet your command sends is a question to a name server, not to the website.
6. **The recursive resolver** (ISP, cloud provider or internal server) answers from cache or walks the hierarchy: root, then `.com` TLD servers, then the `example.com` authoritative servers. Each answer is cached for its **TTL**, the seconds the owner allows it to be remembered. A long TTL makes lookups fast and changes slow to spread.
7. **Choosing among the answers.** `getaddrinfo` orders addresses by RFC 6724 rules, which prefer IPv6 when usable. Many clients use "Happy Eyeballs", racing IPv6 and IPv4 with a small head start so a broken IPv6 path does not leave you waiting.

```bash
getent hosts example.com                    # what the C library (nsswitch order) returns
getent ahosts example.com                   # all addresses with socket types, in sorted order
cat /etc/nsswitch.conf | grep ^hosts ; cat /etc/resolv.conf ; resolvectl status | head -30
resolvectl query example.com                # through systemd-resolved, shows cache/transport/source
dig example.com A +noall +answer +ttlid     # direct query, TTL visible (use @server to choose resolver)
dig example.com AAAA +short ; dig +trace example.com | head -40     # walk the hierarchy from the root
time getent hosts example.com               # first call vs repeated call: cache effect
```

Run `time getent hosts example.com` twice: the second call shows the cache effect.

Name resolution fails in many ways (chapter 2.8 covers DNS in detail): a wrong resolver in `/etc/resolv.conf` (hand-set or from DHCP), split-horizon DNS giving different internal and external answers, a stale cache after a change (the TTL controls it), `search`/`ndots` settings multiplying queries in Kubernetes pods, AAAA answers for hosts you cannot reach over IPv6, firewalls blocking UDP/53 or TCP/53, DNSSEC failures, and a slow first lookup caused by timeouts to a dead first resolver.

The symptom is usually `Could not resolve host` (curl exit code 6), `Temporary failure in name resolution`, or a long pause that shows up as a large `time_namelookup`. A long pause followed by success is the quiet one, and it is easy to blame the server for something the resolver did.

### 4. Step 2: the socket, the route and the source address

Before any packet leaves, the kernel must decide where it goes. For the example address 93.184.216.34, `curl` makes two calls:

```c
fd = socket(AF_INET, SOCK_STREAM, 0);      // or AF_INET6; creates a TCP socket (a kernel object with send/receive buffers)
connect(fd, {93.184.216.34, port 443});    // triggers the whole connection setup
```

`connect()` makes the kernel answer **where do I send it?** with a **routing table lookup**:

```bash
ip route show                                 # the host's table
ip route get 93.184.216.34                    # the decision for THIS destination: next hop, device, chosen source address
# example output:  93.184.216.34 via 10.0.0.1 dev ens4 src 10.0.0.15 uid 1000 \ cache
ip -6 route get 2606:2800:220:1:248:1893:25c8:1946
```

`via` is the gateway, `dev` the outgoing interface and `src` the source address (chapter 2.5 goes deeper).

Each route pairs a destination **prefix** (a block of addresses written with a slash) with a way to reach it: directly on a link (`dev ens4 scope link`) or through a **gateway** (`via 10.0.0.1`). When several routes match, the kernel picks the **longest matching prefix**, so the most specific directions win. The **default route** (`default via 10.0.0.1`, which is `0.0.0.0/0` in IPv4 and `::/0` in IPv6) matches anything else, and ties are broken by metric.

If the destination is inside a connected subnet such as 10.0.0.0/24, the host sends straight to it. Otherwise it hands the packet to the gateway. For our `curl`, 93.184.216.34 is nowhere near 10.0.0.0/24, so the kernel uses the default route to 10.0.0.1.

The kernel also chooses the source IP: the primary address of the outgoing interface in the same subnet as the next hop, unless a configured `src` overrides it. The source port is an **ephemeral port**, a short-lived number picked for this connection from `net.ipv4.ip_local_port_range` (default 32768 to 60999). A connection is identified by its 5-tuple (protocol, source IP, source port, destination IP, destination port), so two connections to the same server differ only in source port, which is how replies find the right one.

Policy routing, VRFs, VPN interfaces and container networks can change the answer: `ip rule show` and `ip route show table all` reveal them.

Two errors sound alike but differ. `Network is unreachable` (`ENETUNREACH`) means there is no route at all, for example no default gateway. `No route to host` (`EHOSTUNREACH`) means a route exists but the next hop could not be resolved, or an ICMP unreachable came back. A route sending traffic out the wrong interface or with the wrong source address is a classic cause of connections that work in one direction only (asymmetric routing, multiple NICs). When a connection fails right away, run `ip route get` for the destination first.

### 5. Step 3: from IP to Ethernet (ARP or NDP) and out of the NIC

An IP packet needs a link-layer destination before it can go into an Ethernet frame, so the next hop's IP (the gateway `10.0.0.1`, or the destination itself if on the same link) must be mapped to a **MAC address**, the hardware address of that device's network card.

- **IPv4 uses ARP.** The host broadcasts "who has 10.0.0.1? tell 10.0.0.15" to `ff:ff:ff:ff:ff:ff`, and the owner replies unicast with its MAC. The result goes into the **neighbour table** (a cache), shown by `ip neigh` with states `REACHABLE`, `STALE`, `DELAY`, `PROBE` and `FAILED`.
- **IPv6 uses NDP (Neighbor Discovery).** A neighbour solicitation goes to a solicited-node multicast address, and the owner answers with a neighbour advertisement.

```bash
ip neigh show                      # IP -> MAC mappings and their states
ip neigh flush dev ens4            # force re-resolution (careful on production hosts)
sudo tcpdump -nn -e -i ens4 arp or icmp6        # watch ARP/NDP with Ethernet headers (-e)
arping -I ens4 10.0.0.1            # active ARP probe (also detects duplicate addresses)
```

The kernel builds the packet one layer at a time, each layer adding its own **Protocol Data Unit (PDU)**: application **Data**, TCP **Segment** (ports), IP **Packet** (source and destination IP, TTL), Ethernet **Frame**, and physical **Bits**. ISO/IEC 7498 defines the 7-layer OSI model and the IETF RFCs (such as RFC 1122) define the 4-layer TCP/IP model.

An Ethernet II frame on the wire has an **8-byte Preamble + SFD**, a **6-byte Destination MAC** (for traffic leaving the subnet, the next hop's MAC, i.e. the gateway's, not the final destination's), a **6-byte Source MAC** (this NIC), a **2-byte EtherType** (`0x0800` IPv4, `0x86DD` IPv6, `0x0806` ARP), a **46 to 1,500-byte payload**, and a **4-byte Frame Check Sequence (`FCS`)** CRC trailer.

MAC addresses change at every router hop, but IP addresses stay the same end to end unless NAT is involved. The IP address is the street address on the parcel, and the MAC is the "next depot" label rewritten at every stop.

The frame then passes the egress **queueing discipline (qdisc)**, the waiting line that decides departure order (`tc qdisc show dev ens4`; the default is `fq_codel`, or `fq`/`mq`). It goes to the NIC driver and a DMA transmit ring, and the NIC may compute checksums (offload), segment large TCP chunks (TSO/GSO), and serialise the bits onto the medium. On a VM the "NIC" is virtual (virtio-net or a cloud-specific NIC) and its next hop is the cloud's virtual network (chapter 2.32).

When a host cannot reach its gateway, check `ip neigh show` first. An entry stuck in `FAILED` means the shout got no answer, which is a very different problem from a bad route.

### 6. Step 4: the switch, the router, NAT and the Internet

A **switch** works at layer 2. It **learns** which port each source MAC lives on (its MAC address table), forwards frames to the port where the destination MAC was learned, and **floods** frames with unknown or broadcast destinations to every port except the incoming one. It ignores IP addresses, but it defines the **broadcast domain**, the set of machines that hear each other's shouts (ARP broadcasts reach every host in the VLAN or subnet; chapters 2.3 and 2.11).

The default gateway is a router. It receives frames addressed to its own MAC, strips the Ethernet header, examines the IP header, and then:

1. checks the destination against its **routing table** (longest prefix match in the FIB);
2. decrements the **TTL** (hop limit) and recomputes the IPv4 header checksum. At zero it drops the packet and sends back ICMP **Time Exceeded**, which is how `traceroute` works;
3. chooses the egress interface and next hop, resolves the next hop's MAC with ARP or ND, builds a new Ethernet header and forwards (the "next depot" label rewrite);
4. if the packet exceeds the egress MTU (the largest packet a link carries), fragments it for IPv4 when DF is not set, otherwise drops it and sends ICMP **Fragmentation Needed** or **Packet Too Big**. That exchange is Path MTU Discovery, and blackholed ICMP breaks it.

At the **edge of a private network** (home router, corporate firewall, cloud NAT gateway), NAT/PAT replaces a private source address and port with a public one, because private addresses mean nothing on the Internet. RFC 1918 private ranges: 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16. The device keeps a translation table (connection tracking) and reverses the rewrite for replies, so the server sees the NAT's public IP (chapter 2.9).

Across the Internet each router repeats the lookup-and-forward step, typically 8 to 20 hops. Routers build tables with routing protocols: OSPF/IS-IS inside networks and BGP between them (chapters 2.13 to 2.16). Large services use **anycast** (the same IP announced from many places, BGP delivering you to the nearest), CDNs, load balancers and reverse proxies (chapter 2.20), so the "server" you reach is typically a front end.

```bash
traceroute -n example.com            # or: mtr -n -c 20 --report example.com   (hops via TTL expiry)
ping -c 4 example.com                # ICMP echo: reachability and RTT
ip -s link show dev ens4             # TX/RX packets, errors, drops on the first hop
```

`traceroute` and `mtr` send packets designed to die early so each router introduces itself. If the destination looks slow, trace the path first to learn whether the delay is in the network or at the server.

### 7. Step 5: TCP connection establishment

`connect()` on a TCP socket triggers the **three-way handshake**, and many connection failures show up here.

1. **SYN.** The client sends its initial sequence number and options: MSS (maximum segment size, typically MTU minus 40, e.g. 1460), window scale, SACK permitted, timestamps, optionally ECN.
2. **SYN-ACK.** The server acknowledges and sends its own sequence number and options. Two different failures happen here. If no process listens on port 443, the server's kernel answers **RST** and the client sees `Connection refused` at once (somebody is home and says no). If a firewall silently drops the SYN, the client gets nothing, retries after 1 s, 2 s, 4 s with backoff, and ends with `Connection timed out`.
3. **ACK.** The connection is **ESTABLISHED** on both sides and `connect()` returns.

On the server, a `listen()` socket keeps a SYN queue and an accept queue (the backlog), and `accept()` returns a new socket per connection. TCP then gives a reliable, ordered byte stream using sequence numbers, acknowledgements and retransmission timers, with flow control from the receiver's advertised window and congestion control from the sender's congestion window (slow start, then CUBIC or BBR; chapter 2.6).

```bash
sudo tcpdump -nn -i any 'host 93.184.216.34 and tcp' -c 20      # watch SYN, SYN-ACK, ACK, TLS bytes, FIN
ss -tni dst 93.184.216.34                                       # per-connection info: rtt, cwnd, mss, retrans, bytes
ss -s ; ss -ltnp                                                # summary; listening sockets with owning processes
```

`time_connect` in `curl -w` is about one round-trip time (RTT) plus any DNS time before it. Intra-datacentre RTTs are about 0.05 to 0.5 ms, and across continents 100 ms or more, which is why connection reuse and fewer round trips matter. If `time_connect` is far above the RTT `ping` reports, look for loss (a lost SYN is retried) or an overloaded accept queue.

### 11. Timing: reading `curl -w`

![curl timing](/img/tr/net-01/03-curl-timing.jpg)

*Figure 2.1.2. The curl -w timing variables and how to map a slow interval to a cause.*

A single total time hides where the wait happened. `curl -w` splits the request into phases:

```bash
cat > curl-format.txt <<'EOF'
     namelookup:  %{time_namelookup}s
        connect:  %{time_connect}s
     appconnect:  %{time_appconnect}s   (TLS done)
    pretransfer:  %{time_pretransfer}s
  starttransfer:  %{time_starttransfer}s   (first byte)
          total:  %{time_total}s
      remote_ip:  %{remote_ip}   local_ip: %{local_ip}   http: %{http_version}   connects: %{num_connects}
EOF
curl -sS -o /dev/null -w @curl-format.txt https://example.com/
```

All values count from the start, so each phase is a difference: DNS is namelookup, TCP is connect minus namelookup, TLS is appconnect minus connect, request plus server time plus first byte is starttransfer minus pretransfer, and transfer is total minus starttransfer. Example: with `time_namelookup` 0.012 s and `time_connect` 0.032 s, DNS took 0.012 s and TCP took 0.020 s.

Read the largest phase against its likely cause:

- **Large DNS:** the resolver or a search-domain explosion.
- **Large TCP:** distance, loss (a SYN retransmit adds 1 s) or an overloaded accept queue.
- **Large TLS:** distance, the certificate chain or CPU load.
- **Large TTFB:** the server, application or backend.
- **Large transfer:** bandwidth, loss, window limits or response size.

### 12. A map from symptom to layer

![Symptom to layer](/img/tr/net-01/05-symptom-layer.jpg)

*Figure 2.1.4. curl symptoms mapped to the layer at fault and the first check.*

When `curl` fails, the message and exit code point to a layer. Start with the layer the row names.

| Symptom (curl) | Exit code / message | Layer and likely cause | First tools |
|---|---|---|---|
| `Could not resolve host` | 6 | Name resolution: wrong/dead resolver, NXDOMAIN, firewall on port 53, nsswitch | `getent`, `resolvectl`, `dig @server`, `/etc/resolv.conf` |
| Long pause, then success | | DNS timeout to a dead first resolver, IPv6 fallback delay, slow ARP | `strace -tt`, `curl -w`, `tcpdump port 53` |
| `Network is unreachable` | 7 | Routing: no route/default gateway | `ip route`, `ip route get` |
| `No route to host` | 7 | ARP/ND failure, ICMP unreachable | `ip neigh`, `tcpdump arp` |
| `Connection refused` | 7 | Transport: server reachable, no listener (RST), or firewall REJECT | `ss -ltn` on server, `nc -vz`, `tcpdump` |
| `Connection timed out` / `Operation timed out` | 28/7 | Packet loss or firewall DROP, security group, wrong route/NAT, asymmetric routing | `tcpdump` both ends, `mtr`, firewall logs |
| `SSL: certificate problem`, `certificate verify failed` | 60 | TLS/PKI: chain, expiry, hostname, interception, clock | `openssl s_client`, `date`, CA bundle |
| `SSL_ERROR_SYSCALL`/`wrong version number` | 35 | TLS vs plain-HTTP port mismatch, middlebox reset | `tcpdump`, `openssl s_client` |
| `HTTP 4xx/5xx` | 22 with `-f` | Application layer: auth, routing rules, backend down, rate limit | `curl -v`, server logs, load balancer logs |
| Works for small, stalls for big transfers | | MTU/PMTUD blackhole (ICMP filtered), TCP window/loss | `ping -M do -s 1472`, `tracepath`, `ss -ti`, `tcpdump` |
| Works from A, fails from B | | Different route, firewall, DNS view, proxy settings (`HTTP(S)_PROXY`) | `curl -v` from both, `env \| grep -i proxy` |

The method is in chapter 2.30: test each layer from the bottom up (link, address, route, ARP, ping the gateway, ping the destination, DNS, TCP port, TLS, HTTP), or bisect from the middle (gateway, then an Internet IP, then name resolution), like finding a dead bulb in a string of lights by testing the middle first.

### 15. Why GPU clusters care about latency and tail latency

![BDP](/img/tr/net-01/04-bdp.jpg)

*Figure 2.1.3. Latency, bandwidth, the bandwidth-delay product and why it matters for GPU clusters.*

In simple words, a training job is many GPUs that must wait for each other. The slowest message in a step sets the pace for every GPU.

A collective operation is a group exchange. AllReduce adds up the gradients on every GPU and gives each GPU the result. AllGather and ReduceScatter are its building blocks. Each collective runs in steps, and each step waits until every transfer in it has finished. So a step lasts as long as its slowest transfer, not its average one.

Tail latency is the slow end of the spread, such as the 99th or 99.9th percentile. An average hides it. Worked number: suppose a step runs 8 parallel flows, and each flow has a 1 percent chance of a 10 ms stall. The chance that at least one flow stalls is 1 minus 0.99 to the power of 8, which is about 7.7 percent. So about one step in 13 is delayed by 10 ms, even though each flow is healthy 99 percent of the time. Over a training run with many thousands of steps, almost every iteration contains a stall.

This is why jitter and loss matter as much as bandwidth in an AI fabric. One lost packet on a link that uses go-back-N retransmission can stall a whole flow. Inside a node, NVLink carries the GPU-to-GPU traffic, so the Ethernet and TCP path mostly carries rendezvous, storage and management traffic.

```bash
ethtool -S ens4 | grep -iE 'drop|discard|pause|err'      # NIC counters that point to loss or back-pressure
nvidia-smi topo -m                                        # which GPUs and NICs share a PCIe or NVLink path
```

When a multi-node job is slow but no single link looks broken, look at the tail first: per-step timings, the slowest rank and the loss counters on each NIC.

### 16. Common mistakes

- Treating "the network" as one thing instead of a path with layers that fail differently.
- Forgetting DNS when the network feels slow (`search`/`ndots`, IPv6 AAAA).
- Thinking the destination MAC belongs to the final server, or forgetting NAT hides your address.
- Testing with `ping` alone: ICMP may be filtered, and `ping` says nothing about TCP ports, TLS or HTTP.
- Using an IP instead of the name for HTTPS, or omitting SNI, then being surprised by certificate errors.
- Ignoring MTU and ICMP filtering, which breaks large transfers.
- Reading `time_total` without the phase breakdown.
- Assuming the client's problem is the server's: ignoring proxy variables, split DNS and different routes from different hosts.
- In AI clusters, assuming RDMA traffic is visible to `tcpdump`, `iptables` or `ss`. It is not, so use RDMA tools and NIC counters.

Check the client side first, including its proxy settings and DNS view: it is the cheapest place to look.

### How it fails

In simple words, these are the network failures seen most often in this part, with the cause and the first fix for each.

1. **A name resolves slowly the first time, then quickly.** The first resolver in `/etc/resolv.conf` is dead, so each lookup waits for its timeout before the second resolver answers. Check the order with `resolvectl status`, time the lookup with `time getent hosts`, and fix or remove the dead server.
2. **`curl` works by IP but not by name.** The name lookup fails, while the route and the server are fine. Check `getent hosts` and `dig` against the configured resolver, then fix the resolver, not the server.
3. **A connection hangs, then reports a timeout.** The SYN is dropped somewhere, by a firewall rule, a security group or a missing route. Run `tcpdump` on both ends and see whether the SYN arrives.
4. **A connection fails at once with "Connection refused".** The host is reachable, but nothing listens on that port, or the service listens only on 127.0.0.1. Check `ss -ltnp` on the server.
5. **Small requests work, but large downloads stall.** This is an MTU problem, usually a black hole, where ICMP "fragmentation needed" messages are filtered. Test with `ping -M do -s 1472` and lower the MTU or clamp the MSS on the tunnel.
6. **Certificate errors on some clients only.** A missing intermediate certificate, a minimal image with an old CA bundle, or a proxy that re-signs TLS. Check the chain with `openssl s_client -showcerts`.
7. **The first byte is slow, but the transfer is fast after that.** The time is in the server or its backend, not in the network. Compare `time_starttransfer` with `time_connect` in `curl -w`.
8. **Connections work in one direction only.** The route or the source address sends replies out a different interface, which is asymmetric routing. Check `ip route get` for both directions, and `ip rule show` for policy rules.
9. **It works from host A but not from host B.** The proxy variables (`HTTP_PROXY`, `HTTPS_PROXY`), the DNS view or the route differ between the hosts. Compare `env | grep -i proxy` and `resolvectl status` on both.
10. **Loss comes and goes.** Some packets are dropped on a bad cable, optic, switch port or full queue. Compare the interface counters and TCP retransmissions over a few minutes, and do not judge by a single ping.

### Checkpoint questions (20)

<details>
<summary>1. Which C library function resolves a hostname in Linux, and how do `/etc/nsswitch.conf`, `/etc/hosts`, and `/etc/resolv.conf` interact?</summary>

`getaddrinfo()` reads the `hosts:` line of `/etc/nsswitch.conf` (typically `files resolve dns` or `files dns`). Because of `files`, it checks `/etc/hosts` first, then asks the local stub resolver (`systemd-resolved` at `127.0.0.53`) or the nameservers listed in `/etc/resolv.conf`.
</details>

<details>
<summary>3. What do `search` domains and `ndots` in `/etc/resolv.conf` do, and why does `ndots:5` in Kubernetes matter?</summary>

A name with fewer dots than `ndots` is first tried with each `search` suffix appended. The Linux default is `1`, and Kubernetes Pods use `5`. `api.openai.com` has 2 dots, so the resolver first tries `api.openai.com.<ns>.svc.cluster.local`, `...svc.cluster.local` and `...cluster.local` (each with `A` and `AAAA`) before the absolute name.
</details>

<details>
<summary>4. What does `ip route get 93.184.216.34` show, and how does the Linux kernel choose between multiple matching routes?</summary>

It shows the FIB's decision: next-hop gateway (`via 10.0.0.1`), outgoing interface (`dev ens4`) and source IP (`src 10.0.0.15`). With several matches the kernel picks the longest matching prefix (a `/24` beats a `/16`, which beats `0.0.0.0/0`), with ties broken by `metric`.
</details>

<details>
<summary>6. How do ARP (IPv4) and NDP (IPv6) resolve the next hop's MAC address, and where does Linux cache the result?</summary>

ARP broadcasts "Who has 10.0.0.1? Tell 10.0.0.15." to `ff:ff:ff:ff:ff:ff` and the owner replies unicast with its MAC. NDP uses ICMPv6 Neighbor Solicitation and Advertisement via a solicited-node multicast address. Both fill the kernel neighbour table (`ip neigh show`: `REACHABLE`, `STALE`, `DELAY`, `PROBE`, `FAILED`).
</details>

<details>
<summary>12. At the packet level, what is the difference between `Connection refused` and `Connection timed out`?</summary>

`Connection refused` returns in about 1 RTT: the host found no listener and sent a TCP `RST` (a firewall REJECT looks the same). `Connection timed out` takes seconds, because the client retries the `SYN` at 1 s, 2 s, 4 s while a firewall `DROP` or blackholed route never answers.
</details>

<details>
<summary>15. Given cumulative `curl -w` timings (`time_namelookup`, `time_connect`, `time_appconnect`, `time_pretransfer`, `time_starttransfer`, `time_total`), how do you calculate the time spent in each phase?</summary>

All timestamps count from `t = 0`, so each phase is a difference. DNS is `time_namelookup`, the TCP handshake (1 RTT) is `time_connect - time_namelookup`, TLS (1–2 RTTs) is `time_appconnect - time_connect`, server processing plus first-byte RTT is `time_starttransfer - time_pretransfer`, and the body download is `time_total - time_starttransfer`.
</details>

<details>
<summary>18. Map `curl` exit codes `6`, `7`, `22`, `28`, `35`, and `60` to their exact failure layers.</summary>

- `6`: DNS resolution failure (`Could not resolve host`).
- `7`: L3/L4 connect failure (`Connection refused`, `No route to host`, `Network is unreachable`).
- `22`: HTTP 4xx or 5xx with `-f` / `--fail`.
- `28`: operation timeout (dropped SYN or read timeout).
- `35`: SSL/TLS handshake error (wrong version, non-TLS server on a TLS port, middlebox reset).
- `60`: X.509 verification failure (expired certificate, untrusted CA, wrong SAN, skewed clock).
</details>

## 2.2 How networks work: layers, encapsulation, the TCP/IP model

### Basics before you start

In simple words, layers split one big job into smaller jobs, so that each job can change without breaking the others.

- **Layer.** One level of the network with its own job. A layer that moves bits on a cable does not need to know what a web page is.
- **Header.** The information a layer adds in front of the data it receives. Each layer adds its own header.
- **Encapsulation.** Wrapping data in headers as it goes down the layers. It is like putting a letter in an envelope, then putting the envelope in a box for the courier.
- **Frame and packet.** A frame is the unit that travels on one local link, such as Ethernet. A packet is the unit that crosses many links, using IP.
- **Plane.** One of three kinds of work a network device does: moving packets, deciding the routes, or being configured and watched by people.

Tiny example: your browser writes plain HTTP text, which is the data. TCP adds a header with port numbers, IP adds a header with IP addresses, and Ethernet adds a header with MAC addresses. The receiver removes the headers in the reverse order, and hands the text to the web server.


### 3. Layered models

A protocol stack model groups protocols by purpose. Each layer talks to the layers above and below through an interface (for example the socket API between application and transport) and to its peer layer on the other machine through a protocol.

#### The DoD / TCP/IP model (4 layers)

Developed under DARPA sponsorship in the 1960s to 1980s, its practical goal was letting incompatible university and lab computers communicate. Four layers: **link** (frames on one network), **internet** (datagrams across networks), **transport** (end-to-end conversations) and **application** (user-visible protocols).

Many protocols can exist at each layer (several link types, TCP and UDP, thousands of applications), all connected through one protocol in the middle, IP. That is why the same programs run over home Wi-Fi and an office cable.

On a Linux host, application code (curl, nginx, PyTorch) runs in user space, and the transport layer and everything below live in the kernel, so a packet you cannot find in an application log may be visible one floor down. Exceptions: DPDK, XDP in the driver, user-space QUIC, and RDMA verbs that bypass the kernel stack.

### 4. Encapsulation and decapsulation

![Encapsulation](/img/tr/net-01/02-encapsulation.jpg)

*Figure 2.2.1. One HTTP request wrapped layer by layer, beside the OSI and TCP/IP models.*

An HTTP request is not sent as is. Each layer wraps what it receives from above in its own header (sometimes a trailer) and passes the larger unit down: **encapsulation**. The receiver strips each header and hands the payload up: **decapsulation**.

Header sizes you will use constantly: Ethernet 14 B (an 802.1Q VLAN tag adds 4 B, FCS adds 4 B at the end), IPv4 20 B, IPv6 40 B, TCP 20 B (up to 60 B with options, timestamps being 12 B), UDP 8 B. On the wire the preamble and SFD add 8 B and the inter-frame gap 12 B, 20 B of fixed overhead per frame that never shows in a capture.

#### MTU, MSS and tunnels

In one paragraph: MTU (maximum transmission unit) is the largest IP packet a link carries, and MSS (maximum segment size) is the largest TCP payload that fits inside one packet. For IPv4 without options, MSS equals MTU minus 40 bytes, which is 20 for the IP header and 20 for the TCP header, so a 1500-byte Ethernet MTU gives an MSS of 1460. TCP announces its MSS in the SYN, and both sides then send segments no larger than that. TCP timestamps take 12 more bytes in every segment, so the usable payload per segment is then 1448 bytes. A tunnel adds its own header, so the MTU inside it must be smaller, or the MSS must be clamped (lowered) at the tunnel edge. If a path has a smaller MTU than the sender assumes, and the ICMP messages that report it are blocked, large packets vanish while small ones still work.

The **MTU** is the largest IP packet a link can carry: 1500 on standard Ethernet, commonly 9000 on storage and AI fabrics, 1460 on some cloud networks. The **MSS** is the largest TCP payload per segment, announced in SYN options, and for IPv4 equals MTU minus 40. The MTU is the pipe size and the MSS is the cargo TCP loads to fit.

Tunnels and overlays add outer headers and shrink what inner packets can carry: VXLAN adds 50 bytes (outer Ethernet 14, IP 20, UDP 8, VXLAN 8), GRE adds 24 over IPv4, IPsec ESP 50 to 70 or more, WireGuard 60. If the inner MTU is not reduced or the MSS not clamped, large packets exceed the path MTU and are fragmented (slow) or dropped with ICMP "fragmentation needed". If that ICMP is filtered, connections hang on large transfers, a **black hole**: small requests work and large ones vanish. Always verify end-to-end MTU in AI clusters, since one link at 1500 in a 9000 fabric cripples throughput or breaks RoCE.

### 5. The three planes: data, control and management

![Three planes](/img/tr/net-01/06-planes.jpg)

*Figure 2.2.2. Data, control and management planes and how to inspect each.*

In simple words, every network device does three kinds of work, and each kind can fail on its own.

A router or switch moves packets, decides where the packets should go, and can be configured and watched by people. Each kind of work is called a plane.

- **The data plane** moves packets. It reads each header, looks up the destination in the forwarding table (the FIB), and sends the packet out of the right port. Switch chips do this in hardware at line rate. On a Linux host, the kernel forwarding path and the NIC do it.
- **The control plane** decides the routes. Routing protocols such as OSPF, IS-IS and BGP, spanning tree, and ARP or NDP, work out the paths. The best paths are written into the forwarding table. In an InfiniBand fabric, the Subnet Manager does this job. It is slower than the data plane, measured in seconds, and it talks to its peers over the network.
- **The management plane** configures the device and watches it. SSH, NETCONF, gNMI, SNMP and Prometheus exporters belong here. It lets an operator change a setting or read a counter. A server's BMC is a management device too, and it works even when the operating system is down.

The planes can fail separately, and that is useful to know. If the control plane restarts but the data plane keeps its last good forwarding table, traffic keeps flowing on the old routes until they change or expire. If the management plane is lost, for example SSH stops answering, traffic still flows, but nobody can log in to fix it. The interview point is that a device that forwards packets does not prove its routing protocol is healthy.

```bash
ip route show                                  # the routes the kernel forwards with (data plane table)
vtysh -c 'show ip route' 2>/dev/null | head    # the routes a routing daemon chose, if FRR runs here (control plane)
ss -tlnp | grep -E ':22 |:9100 '               # management services listening: sshd and node_exporter
```

The RIB is the full set of candidate routes that the control plane has, and the FIB is the smaller set that the data plane uses. Checkpoint 12 at the end of this part covers the difference.

### 8. Common mistakes

- Treating the OSI numbers as strict facts and arguing about where a protocol belongs. Ask what it does and at what scope.
- Forgetting overhead: assuming 100 Gb/s line rate equals 100 Gb/s application throughput, and ignoring per-packet limits for small messages.
- Ignoring MTU in tunnels, VPNs, overlays and clouds.
- Confusing hop-by-hop identifiers (MAC), end-to-end ones (IP) and application ones (port).
- Assuming a lossless fabric behaves like normal Ethernet (PFC deadlocks, head-of-line blocking and pause storms).
- Believing TCP/IP tools see all host traffic: RDMA, DPDK, XDP-redirected and offloaded flows bypass them.
- Adding one more overlay or special case without counting its state and interaction surfaces.

If a transfer is slower than expected, check MTU and per-packet overhead first.

### How it fails

In simple words, these are the layer-level failures seen most often in this part, with the cause and the first fix for each.

1. **A device forwards traffic, but its routing protocol has no neighbours.** The data plane still uses the last good table, so the outage shows up later. Check the control plane daemon, not only the traffic.
2. **Large packets are dropped on a tunnel or overlay.** The inner MTU is still 1500 while the overlay adds 50 to 70 bytes. Lower the inner MTU, or clamp the MSS at the tunnel edge.
3. **Traffic in a fabric runs at a fraction of its speed.** One link in the path is 1500-byte MTU in a 9000-byte fabric, so the path falls back or drops. Check the MTU on every hop, not only the first one.
4. **A frame is dropped, but the application log shows nothing.** The drop happened at layer 2 or in the driver, before the socket existed. Check `ip -s link`, `ethtool -S` and `tc -s qdisc`.
5. **A firewall rule seems right, but traffic still fails.** The rule is in a different table or chain, or it matches the wrong protocol number. Check the whole ruleset with `nft list ruleset` and look at the packet counters.
6. **Packets from one process go out with a different source address.** The route chooses another source IP, so the far side sees traffic from an address it does not expect. Check `ip route get` with the destination.
7. **A RoCE or InfiniBand job stalls, while `tcpdump` shows nothing.** RDMA traffic bypasses the kernel, so the normal tools cannot see it. Use the NIC counters and the RDMA tools instead.
8. **A flood of ARP requests fills the neighbour table.** A duplicate IP or a broken gateway keeps the entries in `FAILED` or `PROBE`. Check `ip neigh show` and look for two MACs behind one IP.

### Console troubleshooting practice

In simple words, each practice case gives you a symptom, a short list of checks in order, and a fix. Work through the checks before you change anything. The method is the same as in the boot chapter: say the symptom, look wide, pick the layer, get evidence, fix the smallest thing, and check that the symptom is gone.

These four cases use only the commands and ideas from this part. Read each output, and decide what the next command should be.

#### Case 1: curl works by IP but not by name

Situation: an inference client on a GPU node fails with "Could not resolve host: registry.example.com". The same node can reach the registry by its IP address, because `curl -I http://93.184.216.34/` returns a response.

What you check first:

1. `getent hosts registry.example.com`, which uses the same resolver order as the applications.
2. `cat /etc/resolv.conf` and `resolvectl status | head -20` to see which name servers the node uses.
3. `dig @10.0.0.2 registry.example.com A +short` against the configured server, and then against a second known-good resolver.
4. `grep ^hosts /etc/nsswitch.conf` to confirm that `files` and `dns` are in the order you expect.

What the output tells you: `getent` prints nothing and exits with code 2, which means the name was not found. The `dig` to the configured server prints a timeout, so that server is dead or unreachable from this node. If `dig` works against the second resolver but not the first, the first resolver is the problem. If `getent` returns the right address but `curl` still fails, look at the proxy variables before you blame DNS.

```text
$ getent hosts registry.example.com
$ echo $?
2
$ dig @10.0.0.2 registry.example.com A +short
;; connection timed out; no servers could be reached
```

The fix: point the node at a working resolver, with `resolvectl dns eth0 10.0.0.3` for a systemd host, or fix the DHCP option that set the dead one. For a pod, check the CoreDNS service and its endpoints. Do not hard-code the IP in `/etc/hosts` for long. If you use it as a temporary workaround, remove it once the resolver is fixed.

#### Case 2: connection timeout or connection refused

Situation: a client cannot reach the inference API on port 8080. On one server the connection is refused at once. On another server the client waits 30 seconds and then times out.

What you check first:

1. `nc -vz -w 3 10.0.0.20 8080` and `nc -vz -w 3 10.0.0.21 8080` from the same client, to compare the two servers.
2. On the first server, `ss -ltnp | grep 8080` to see whether anything listens, and on which address.
3. On the client, `sudo tcpdump -nn -i any 'host 10.0.0.21 and port 8080' -c 10` while you retry the connection.
4. On the second server, `sudo nft list ruleset | grep -n 8080` and the cloud security group, to see whether a rule drops the traffic.

What the output tells you: a refusal comes back in about a millisecond, because the server's kernel sent a TCP RST. The host is reachable, but nothing listens on that address and port, or a REJECT rule answered. If `ss` shows the service on `127.0.0.1:8080` only, the service is bound to the wrong address. A timeout shows in `tcpdump` as SYN packets with no SYN-ACK and no RST, and the client repeats the SYN after about 1 s, 3 s and 7 s. Something drops the packet silently, such as a DROP rule or a security group.

```text
$ nc -vz -w 3 10.0.0.20 8080
nc: connect to 10.0.0.20 port 8080 (tcp) failed: Connection refused
$ sudo tcpdump -nn -i any 'host 10.0.0.21 and port 8080' -c 4
10.0.0.15.52110 > 10.0.0.21.8080: Flags [S], seq 1001, length 0
10.0.0.15.52110 > 10.0.0.21.8080: Flags [S], seq 1001, length 0   (retransmit)
```

The fix: for the refusal, start the service, or bind it to the address the clients use, such as `0.0.0.0:8080` instead of `127.0.0.1:8080`. For the timeout, open the port on the path, either in the firewall rule or the security group, and confirm with the same `nc` and `tcpdump`.

#### Case 3: slow first byte

Situation: a call to an internal health endpoint returns a small body, but the first byte takes about 2.5 seconds. The total time is almost the same, so the body is not the cost.

What you check first:

1. `curl -sS -o /dev/null -w 'dns=%{time_namelookup} tcp=%{time_connect} tls=%{time_appconnect} ttfb=%{time_starttransfer} total=%{time_total}\n' https://api.internal.example/v1/health`.
2. The same command three times, to see whether the delay is steady or only sometimes.
3. `ping -c 5 api.internal.example` to compare the network round-trip time with the delay.
4. The server's own request log, or the application timer, for the same request.

What the output tells you: `dns` shows the resolver time, `tcp` and `tls` show the connection cost, and `ttfb` shows the wait for the first byte. A typical output looks like this.

```text
dns=0.003 tcp=0.005 tls=0.013 ttfb=2.511 total=2.528
```

Here the handshakes take about 13 ms and the network is fast. The 2.5 seconds are spent between the request and the first response byte. So the cost is in the server, the application or the backend it calls. A large `dns` value would point to the resolver, and a large `tcp` value to distance, loss or a full accept queue.

The fix: move the investigation to the service. Look at connection pool limits, slow calls to a database or another service, thread or GPU queues, and the upstream timing in the proxy logs. Tuning TCP will not help this case, because the network is not the slow part.

#### Case 4: intermittent packet loss

Situation: a multi-node job has slow steps every few minutes. Most peers answer `ping` with 0 percent loss, but one peer shows about 4 percent loss for part of the time.

What you check first:

1. `ping -c 200 -i 0.05 10.0.1.12 | tail -3` for the loss percentage and the spread of the round-trip times.
2. `mtr -n -c 100 --report 10.0.1.12` to find the hop where the loss starts.
3. `ip -s link show dev ens4` twice, a few minutes apart, to see whether RX errors or drops grow.
4. `nstat -az TcpRetransSegs`, run twice, 60 seconds apart, to see whether retransmissions grow.
5. `ethtool -S ens4 | grep -iE 'err|drop|discard|miss|pause'` for the NIC counters.

What the output tells you: a loss that starts at one middle hop and stops there is often a router that rate-limits its ICMP replies, so it is not a real loss. A loss that carries on to the last hop is real. Growing RX drops or `rx_missed` on the local NIC point to a full ring buffer or a slow host. Growing CRC or symbol errors in `ethtool` point to a physical problem, such as a cable, an optic or a switch port. Growing retransmissions with no local errors point to loss somewhere on the path.

```text
HOST: gpu-node-a                     Loss%  Snt  Last  Avg  Best  Wrst  StDev
  2.|-- 10.0.1.1                      0.0%   100   0.3  0.3   0.2   0.5    0.1
  3.|-- 10.0.2.9                      4.0%   100   0.9  1.1   0.8  12.3    1.6
  4.|-- 10.0.1.12                     4.0%   100   1.2  1.2   1.0   2.1    0.2
```

The fix: for a physical error, clean or replace the optic or cable, or move the port on the switch, then confirm with the same counters. For RX drops from a full ring, raise the ring buffer with `sudo ethtool -G ens4 rx 4096` and watch the drops stop. Do not change TCP settings to hide the loss, because the job will still be slow.

### Checkpoint questions (20)

<details>
<summary>4. Compare the 4-layer TCP/IP (DoD) model and the 7-layer ISO OSI model, and name the PDU at each layer.</summary>

Application (OSI 7, 6, 5): messages or data. Transport (OSI 4): segments (TCP) or datagrams (UDP). Internet (OSI 3): packets. Link: frames (OSI 2) and bits (OSI 1).
</details>

<details>
<summary>7. What is the difference between connection-oriented and connectionless protocols, and how does the End-to-End Principle combine them?</summary>

Connection-oriented protocols (TCP, MPLS LSPs, InfiniBand RC QPs) set up state before data moves. Connectionless ones (IP, UDP, Ethernet) route each packet independently from its header. The end-to-end principle keeps the core connectionless (routers route around failures without tearing down connections) and puts connection state and reliability at the endpoints (TCP or NIC RDMA engines).
</details>

<details>
<summary>11. How many bytes of header overhead does VXLAN add, and what happens if the inner container/VM MTU is not reduced?</summary>

50 bytes (14 outer Ethernet, 20 outer IPv4, 8 UDP, 8 VXLAN), or 70 with outer IPv6. On a 1500-MTU underlay the inner MTU must drop to 1450, otherwise full-size inner packets exceed the underlay MTU and are fragmented or dropped. The alternative is a 9000-byte jumbo underlay.
</details>

<details>
<summary>12. Distinguish the Data Plane, Control Plane, and Management Plane, and explain `RIB` versus `FIB`.</summary>

The data plane forwards packets at line rate (switch ASICs, kernel and NIC fast paths) using the FIB. The control plane (OSPF, IS-IS, BGP, STP, ARP, an InfiniBand Subnet Manager) discovers topology and fills the RIB with candidate routes, and the best are programmed into the FIB. The management plane (SSH, NETCONF, gNMI, SNMP, Prometheus) configures and monitors the device.
</details>

<details>
<summary>17. Where do `netfilter` (`iptables`/`nftables`), `tc qdisc`, and `XDP` sit in the Linux networking stack?</summary>

XDP runs eBPF programs at the earliest point in the NIC driver's RX ring, before an `sk_buff` is allocated. Netfilter hooks (`PREROUTING`, `INPUT`, `FORWARD`, `OUTPUT`, `POSTROUTING`) sit in the L3 IP layer, with `nftables`/`iptables` and conntrack for filtering and NAT. The `tc qdisc` (`fq_codel`, `fq`) sits between L3 and the NIC driver's TX ring, scheduling and shaping outgoing packets.
</details>

<details>
<summary>18. Why can `ethtool -k` offloads (`TSO`, `GSO`, `GRO`) make `tcpdump` show packets that appear larger than the `1500`-byte MTU?</summary>

With TSO/GSO on transmit and GRO on receive, the kernel hands one 64 KiB super-segment to the NIC driver, where `libpcap` and `tcpdump` tap the packet, so the capture shows the large packet. The NIC hardware slices it into 1500-byte frames on the wire.
</details>
