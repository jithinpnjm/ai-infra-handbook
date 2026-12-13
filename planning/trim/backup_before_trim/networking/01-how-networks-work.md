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

### 2. Step 0: the process and the URL

Typing the command touches nothing on the network yet. `curl` first splits the URL into the scheme `https` (default port 443, tells it which language to speak), the host `example.com` (who to talk to) and the path `/` (what to ask for).

`curl` hands the networking to **libcurl**, which asks the C library to resolve names and the kernel for sockets. A **socket** is the kernel's handle for one conversation, like a numbered phone line lent to your program. Three commands let you watch this stage from outside:

```bash
curl -v https://example.com/ -o /dev/null        # -v shows the steps curl itself reports
curl -sS -o /dev/null -w 'dns=%{time_namelookup} connect=%{time_connect} tls=%{time_appconnect} ttfb=%{time_starttransfer} total=%{time_total} ip=%{remote_ip} http=%{http_version}\n' https://example.com/
strace -f -tt -e trace=openat,socket,connect,sendto,recvfrom,sendmsg,recvmsg,close curl -s https://example.com/ -o /dev/null 2>&1 | head -80
```

`strace` is the program's own diary. You see `curl` open `/etc/resolv.conf`, `/etc/nsswitch.conf` and `/etc/hosts` (how to find a name), create a `socket(AF_INET, SOCK_DGRAM, ...)` for DNS, then a `socket(..., SOCK_STREAM, ...)` and `connect(...)` for TCP. The `sendto` and `recvfrom` calls that follow carry the TLS and HTTP bytes.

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

### 8. Step 6: TLS handshake (HTTPS)

Anyone can answer on a port, so before any request goes out you need proof that you reached the right server and that nobody can read or alter the conversation. For `https://`, the client and server set up an encrypted, authenticated channel on top of TCP:

1. **ClientHello.** Supported TLS versions and cipher suites, a random value, and a key share (in TLS 1.3 the client guesses a key-exchange group and sends its public key). It also carries **SNI** (sends `example.com` in clear text so a shared front end can pick the right certificate) and **ALPN** (the application protocols offered, such as `h2` and `http/1.1`).
2. **ServerHello.** The server chooses parameters, sends its key share and an X.509 certificate chain (leaf → intermediate → root), signs the handshake in CertificateVerify, then sends Finished. Both sides derive session keys, and ephemeral Diffie-Hellman gives forward secrecy. TLS 1.3 costs one round trip before application data, TLS 1.2 needs two, and 0-RTT resumption can send data earlier but has replay caveats.
3. **Verification.** The client checks the chain against its trust store (`/etc/ssl/certs` and a CA bundle), that the hostname matches a SAN, the validity period and key usage, and revocation through OCSP stapling or CRLs (often soft-fail).

```bash
openssl s_client -connect example.com:443 -servername example.com -tls1_3 </dev/null 2>/dev/null | egrep 'Protocol|Cipher|Verify|subject|issuer'
openssl s_client -connect example.com:443 -servername example.com -showcerts </dev/null | less     # whole chain
curl -v --tlsv1.3 https://example.com/ -o /dev/null 2>&1 | egrep 'TLS|ALPN|subject|issuer|expire'
echo | openssl s_client -connect example.com:443 -servername example.com 2>/dev/null | openssl x509 -noout -dates -subject -ext subjectAltName
```

Failures seen here (chapter 2.10): a missing intermediate or CA bundle in a minimal container image gives `certificate verify failed: unable to get local issuer certificate`; an expired certificate; a hostname mismatch (an IP address or the wrong SNI); a corporate proxy with an unknown CA intercepting TLS; clock skew making a valid certificate look "not yet valid"; and old servers causing protocol or cipher mismatches.

The TLS cost is `time_appconnect - time_connect`: one RTT plus the cryptography. When TLS fails, test the exact hostname with `openssl s_client` before changing anything on the server.

### 9. Step 7: the HTTP request and response

What comes back depends on which HTTP version was agreed:

- **HTTP/1.1** is plain text: `GET / HTTP/1.1`, `Host: example.com`, `User-Agent`, `Accept`, optional `Authorization`, and a blank line. The response starts with a status line (`HTTP/1.1 200 OK`), then headers (`Content-Type`, `Content-Length` or `Transfer-Encoding: chunked`, caching headers, `Set-Cookie`), a blank line and the body. Keep-alive reuses the TCP and TLS connection for several requests.
- **HTTP/2** is binary, runs over TLS with ALPN `h2`, multiplexes many streams on one connection and compresses headers. Head-of-line blocking now happens at the TCP level, so one stalled TCP packet holds up every stream.
- **HTTP/3** runs over **QUIC** (UDP/443 with TLS 1.3 built in). It recovers from loss per stream, connects faster and supports connection migration (`curl --http3` if built in).

A 301/302/307/308 redirect triggers a new request, possibly on a new connection (`curl -L` follows). Proxies, CDNs and load balancers may terminate TLS, rewrite headers such as `X-Forwarded-For`, cache responses and retry requests.

The time to first byte (TTFB, `time_starttransfer`) adds DNS, connect, TLS, server think time and one RTT for the response to start arriving. `time_total` adds the body transfer, which depends on size, bandwidth, the TCP congestion window and loss.

```bash
curl -sS -D - -o /dev/null https://example.com/                 # response headers only
curl -sS --http1.1 -I https://example.com/ ; curl -sS --http2 -I https://example.com/
curl -sS -w '\nhttp=%{http_version} code=%{http_code} size=%{size_download} speed=%{speed_download}\n' -o /dev/null https://example.com/
curl --resolve example.com:443:93.184.216.34 https://example.com/ -o /dev/null -v     # bypass DNS: test a specific backend
curl -H 'Host: example.com' http://93.184.216.34/ -I                                  # virtual hosting check without DNS
```

The last two skip DNS, handy when you suspect the name lookup. If headers look right but the page is slow, compare `time_starttransfer` with `time_total` to see whether the wait or the body is the cost.

### 10. Step 8: transfer, acknowledgements and teardown

The body arrives as TCP segments that the receiving kernel reassembles in order in the socket receive buffer. It sends **ACKs** (often one per two segments, with delayed-ACK timers) and advertises its **window**, the data it will accept right now. Loss triggers a fast retransmit after three duplicate ACKs (or through SACK), otherwise a retransmission timeout fires, and either way the congestion window collapses and regrows (TCP's cautious estimate of what the road can carry).

TCP closes with **FIN/ACK** exchanges, or **RST** on abort. The side that closes first keeps the connection in **TIME_WAIT** for about 60 seconds on Linux, so late packets cannot corrupt a new connection that reuses the same 5-tuple. Thousands of short connections can exhaust ephemeral ports or fill the table with `TIME_WAIT` entries (chapter 2.6; tuning in chapter 1.22), so watch the `TIME_WAIT` count before scaling such a service.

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

### 13. Latency, bandwidth, throughput, jitter and packet loss

In simple words, these five words all describe how well a network carries data. They are easy to mix up, and they fail in different ways.

- **Latency** is the time one piece of data takes to travel from one end to the other. It is measured in milliseconds. It depends on distance and on queues along the way, not on how big the data is. Across continents, latency is often 100 ms or more.
- **Bandwidth** is the capacity of the link, the most bits per second it can carry. A 10 Gb/s port has a bandwidth of 10 Gb/s.
- **Throughput** is what you actually get: the bits per second that reach the application. It is always at or below the bandwidth. It falls when there is loss, a small TCP window or a long round trip. A 10 Gb/s link that delivers 6.2 Gb/s has a throughput of 6.2 Gb/s.
- **Jitter** is the change in latency from one packet to the next. Packets sent every 10 ms that arrive after 12 ms, 25 ms and 11 ms show jitter. Real-time audio and synchronised GPU steps both suffer from it.
- **Packet loss** is the share of packets that never arrive. Loss of 0.1 percent means one packet in a thousand. TCP recovers by resending, and resending costs time. Loss hurts throughput far more than the percentage suggests, as the next section shows.

Latency and bandwidth are independent. A satellite link can have high bandwidth and very high latency. A short cable with a congested switch can have low bandwidth in use and high latency. Latency is what you feel with small requests, and bandwidth decides how long a big transfer takes.

```bash
ping -c 20 -i 0.2 example.com                       # RTT per packet, and the loss percentage at the end
iperf3 -c iperf.server.example -P 4 -t 10           # throughput between two hosts that you control
ip -s link show dev ens4                            # RX and TX errors, drops and overruns on the interface
nstat -az TcpRetransSegs                            # retransmitted TCP segments since boot (a counter)
```

Run the `ping` a few times and compare the loss and the spread of the times. A stable 0.2 ms with 0 percent loss is a healthy path, even when the bandwidth is poor.

### 14. Round-trip time and the bandwidth-delay product

![BDP](/img/tr/net-01/04-bdp.jpg)

*Figure 2.1.3. Latency, bandwidth, the bandwidth-delay product and why it matters for GPU clusters.*

In simple words, the round-trip time (RTT) is the time for a message to go to the other end and for the answer to come back. TCP can keep only so much data on the wire before it hears back, and the bandwidth-delay product tells you how much that is.

Every TCP handshake, every TLS handshake and every request and response costs at least one RTT. Take an RTT of 50 ms. The TCP handshake takes one RTT. TLS 1.3 takes one more. Only then does the request leave, so 100 ms passes before the request is even sent. The first byte of the reply arrives about 50 ms after that, so the first byte comes back at about 150 ms. This is why connection reuse, keep-alive and fewer round trips matter so much on long links.

The bandwidth-delay product (BDP) is the bandwidth multiplied by the RTT. It is the amount of data that must be in flight, sent but not yet acknowledged, to keep the link full.

Worked number: a 10 Gb/s link with an RTT of 50 ms has a BDP of 10,000,000,000 bit/s multiplied by 0.050 s. That is 500,000,000 bits, or 62.5 MB. The sender must keep about 62.5 MB unacknowledged to fill the pipe.

The TCP receive window limits how much can be in flight. Without window scaling the largest window is 65,535 bytes. That gives a maximum throughput of 65,535 multiplied by 8 bits, divided by 0.050 s, which is about 10.5 Mb/s. That is about 0.1 percent of the 10 Gb/s link. Window scaling, agreed in the SYN, lifts this limit, and the kernel sizes its buffers using `net.ipv4.tcp_rmem` and `net.ipv4.tcp_wmem`.

```bash
echo "BDP in bytes: $(( 10000000000 / 8 * 50 / 1000 ))"     # 10 Gb/s multiplied by 50 ms
sysctl net.ipv4.tcp_rmem net.ipv4.tcp_wmem                 # minimum, default and maximum buffer sizes
ss -tni dst 93.184.216.34                                  # per connection: cwnd, wscale, rcv_space, rtt
```

Interview point: a slow large transfer across a long link is often a window or loss problem, not a bandwidth problem. Check the BDP, then the buffers, then the loss counters, in that order.

### 15. Why GPU clusters care about latency and tail latency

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

### 17. Interview angles

- "Walk me through what happens when you run `curl https://example.com`." Follow this chapter in order and name a command for each step.
- "How does a packet get from your laptop to a server on another continent? What changes at each hop?" MAC and TTL change at every hop, IP stays constant except where NAT rewrites it at the edge.
- "Difference between 'connection refused' and 'timed out'?" A refusal is an RST that comes back at once, a timeout is silence.
- "How would you debug 'works from my machine, not from the pod'?" Resolver, route, NAT, policy, proxy.
- "What is a three-way handshake and why? What are SYN cookies?"
- "What does the TLS handshake do? How does the client know it is talking to the right server?"
- "Where does TCP end up in AI training traffic, and where does it not?"
- "A download is fast for small files and stalls for large ones. Why?" MTU and PMTUD first, then window and loss.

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
<summary>2. Why do modern resolvers query both `A` and `AAAA` records in parallel, and what is "Happy Eyeballs" (RFC 6724 / RFC 8305)?</summary>

Dual-stack clients ask for IPv4 (`A`) and IPv6 (`AAAA`) records so they can prefer IPv6. Happy Eyeballs starts an IPv6 connection first and, if it has not completed within a few tens of milliseconds, starts IPv4 in parallel, so a broken IPv6 path cannot cause a multi-second hang.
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
<summary>5. How is a TCP connection uniquely identified in the kernel, and where does the client's source port come from?</summary>

By its 5-tuple: protocol, source IP, source port, destination IP, destination port. On `connect()` the kernel picks an unused ephemeral port from `net.ipv4.ip_local_port_range` (default `32768` to `60999`).
</details>

<details>
<summary>6. How do ARP (IPv4) and NDP (IPv6) resolve the next hop's MAC address, and where does Linux cache the result?</summary>

ARP broadcasts "Who has 10.0.0.1? Tell 10.0.0.15." to `ff:ff:ff:ff:ff:ff` and the owner replies unicast with its MAC. NDP uses ICMPv6 Neighbor Solicitation and Advertisement via a solicited-node multicast address. Both fill the kernel neighbour table (`ip neigh show`: `REACHABLE`, `STALE`, `DELAY`, `PROBE`, `FAILED`).
</details>

<details>
<summary>7. When a host at `10.0.0.15/24` sends a packet to `93.184.216.34` via gateway `10.0.0.1`, what MAC address is in the Ethernet frame's Destination MAC field?</summary>

The default gateway's MAC (for `10.0.0.1`), never the remote server's. Ethernet works only on the local link.
</details>

<details>
<summary>8. Name the fields of an Ethernet II frame and the Protocol Data Units (`PDU`s) at each layer of the TCP/IP stack.</summary>

PDUs top to bottom: application **Data**, transport **Segment** (TCP) or **Datagram** (UDP), network **Packet**, link **Frame**, physical **Bits**. An Ethernet II frame has an 8-byte Preamble + SFD, 6-byte Destination MAC, 6-byte Source MAC, 2-byte EtherType (`0x0800` IPv4, `0x86DD` IPv6, `0x0806` ARP), a 46–1500-byte payload and a 4-byte `FCS` (CRC-32).
</details>

<details>
<summary>9. As a packet traverses 12 routers across the Internet (without NAT), what changes in the headers at each hop and what stays constant?</summary>

The Ethernet source and destination MACs are replaced for the next link, the IP `TTL` / `Hop Limit` drops by 1 and the IPv4 header checksum is recomputed. Source IP, destination IP, TCP ports and payload stay the same. Only a NAT gateway rewrites the source IP and port.
</details>

<details>
<summary>10. How does a Layer 2 switch decide where to forward an Ethernet frame compared to a Layer 3 router?</summary>

A switch learns source MACs per port into its MAC table and forwards to the port matching the destination MAC, flooding when it is unknown or broadcast. A router terminates the Ethernet frame, looks up the destination IP in its FIB, decrements `TTL` and wraps the packet in a new frame for the next hop.
</details>

<details>
<summary>11. Trace the TCP three-way handshake (`SYN`, `SYN-ACK`, `ACK`) and the options negotiated during `SYN`.</summary>

The client sends `SYN` with its `ISN` and options (MSS, typically `MTU - 40 = 1460`; window scale; SACK permitted; timestamps). The server replies `SYN-ACK` with its own `ISN`, `ACK = client_ISN + 1` and agreed options. The client sends `ACK` with `server_ISN + 1`, and both sockets are `ESTABLISHED`.
</details>

<details>
<summary>12. At the packet level, what is the difference between `Connection refused` and `Connection timed out`?</summary>

`Connection refused` returns in about 1 RTT: the host found no listener and sent a TCP `RST` (a firewall REJECT looks the same). `Connection timed out` takes seconds, because the client retries the `SYN` at 1 s, 2 s, 4 s while a firewall `DROP` or blackholed route never answers.
</details>

<details>
<summary>13. What happens during a TLS 1.3 handshake (`ClientHello` -> `ServerHello`), and what roles do `SNI` and `ALPN` play?</summary>

It completes in 1 RTT. `ClientHello` carries cipher suites, an ephemeral Diffie-Hellman key share, **`SNI`** (names `example.com` so a multi-tenant server or load balancer picks the right certificate) and **`ALPN`** (offers `h2` and `http/1.1`). The server answers with `ServerHello`, its key share, certificate chain, `CertificateVerify` and `Finished`. The client validates the chain against `/etc/ssl/certs` and the hostname against the SANs before sending encrypted HTTP.
</details>

<details>
<summary>14. Compare HTTP/1.1, HTTP/2, and HTTP/3 (QUIC) at the transport layer.</summary>

HTTP/1.1 sends text requests one after another over TCP with keep-alive reuse. HTTP/2 multiplexes binary streams over one TCP and TLS connection with HPACK compression, but one lost TCP packet stalls all streams (TCP head-of-line blocking). HTTP/3 runs over QUIC on UDP `443` with TLS 1.3 built in, recovers from loss per stream, and sets up in 1-RTT or 0-RTT.
</details>

<details>
<summary>15. Given cumulative `curl -w` timings (`time_namelookup`, `time_connect`, `time_appconnect`, `time_pretransfer`, `time_starttransfer`, `time_total`), how do you calculate the time spent in each phase?</summary>

All timestamps count from `t = 0`, so each phase is a difference. DNS is `time_namelookup`, the TCP handshake (1 RTT) is `time_connect - time_namelookup`, TLS (1–2 RTTs) is `time_appconnect - time_connect`, server processing plus first-byte RTT is `time_starttransfer - time_pretransfer`, and the body download is `time_total - time_starttransfer`.
</details>

<details>
<summary>16. Why does TCP keep a closed connection in `TIME_WAIT` for ~60 seconds, and which side enters `TIME_WAIT`?</summary>

The side that starts the close (sends the first `FIN`) enters `TIME_WAIT` for about 60 seconds after its final `ACK`. That stops delayed duplicates from the old connection reaching a new one that reuses the same 5-tuple, and lets the peer receive a retransmitted `ACK` if the final one was lost.
</details>

<details>
<summary>17. How does `traceroute` (or `mtr`) discover every router along a path, and how does Path MTU Discovery (`PMTUD`) work?</summary>

`traceroute` sends probes with `TTL = 1`, `2`, `3`, and so on. Each router that decrements the TTL to `0` drops the packet and replies with ICMP **Time Exceeded** from its own IP. PMTUD sets the **Don't Fragment (`DF`)** bit, and a link with a smaller MTU (such as a `1450`-byte overlay tunnel) drops the packet and returns ICMP **Fragmentation Needed** (IPv6: **Packet Too Big**) with the next-hop MTU, so the sender lowers its segment size. `ping -M do -s 1472` tests a 1500-byte path.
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

<details>
<summary>19. How does distributed training traffic (`torchrun` rendezvous vs. `NCCL` RDMA collectives) use—and bypass—this packet journey?</summary>

Rendezvous (the `torchrun` `c10d` store, MPI launch, NCCL ring and tree setup) uses the normal Linux journey: `getaddrinfo`, routing, ARP, `qdisc` and TCP sockets. After initialization, bulk collectives (`AllReduce`, `AllGather`) use RDMA verbs over InfiniBand or RoCEv2, bypassing the kernel: `libnccl` and `libmlx5` post Work Queue Elements straight to the NIC, which DMAs tensors from GPU `HBM` through GPUDirect RDMA. That traffic is invisible to `tcpdump`, `ss` and `iptables`.
</details>

<details>
<summary>20. What extra hops are added to a `curl` request when it originates inside a Kubernetes Pod?</summary>

DNS goes to CoreDNS (expanding names with `ndots:5` and search domains). A `ClusterIP` Service VIP is DNAT-ed by `kube-proxy` (`iptables` or `IPVS`) or Cilium eBPF to a backing Pod IP. The packet crosses a `veth` pair out of the container's network namespace into the host bridge or CNI router, possibly encapsulated in VXLAN or Geneve, and NetworkPolicy filters ingress and egress before it leaves the node's physical NIC.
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


### 1. Two ways to build a network

The network must decide how to carry your bytes, and that shapes everything else. You can book a whole train that nobody else may use, or let everyone take buses sharing the same roads. One design reserves a path before data moves. The other chops data into pieces that share the wires.

#### Packet switching

In a **packet-switched** network the data is cut into packets, each with a header carrying at least the destination, like an addressed envelope. Every device reads that header, looks up the destination in a forwarding table, and sends the packet out the chosen interface: hop-by-hop forwarding, with no device needing the whole route. Packets from many sources interleave on a link (statistical multiplexing), and bandwidth is used only when there is data.

Advantages: efficient links, forwarding around failures as soon as tables change (no controller needed), simple endpoints, and piecewise growth. Costs: every device must parse headers and do a lookup (modern chips do it in silicon), and nothing guarantees bandwidth, delay or order.

When more traffic arrives than a link can send, queues build and packets are dropped, so flow control and congestion control must be added on top. TCP, from 1974, supplies them.

The Internet is packet switched, but older designs left legacies: virtual circuits and label switching returned as MPLS, reserved bandwidth and QoS still serve real-time traffic, centralised control planes (SDN) are returning in hyperscale fabrics, and lossless Ethernet for RDMA uses priority flow control to create circuit-style "no drop" behaviour inside a packet network, with its own risks (chapter 2.19).

#### Flow control and congestion

Circuit networks cannot oversubscribe a circuit, so flow control is built in. Packet networks need it explicitly, in two places. TCP (Cerf and Kahn, 1973/74) provides end-to-end flow control (do not overrun the receiver) and congestion control (do not overrun the network). Link-level flow control also exists between neighbours: Ethernet PAUSE frames, PFC per priority, and InfiniBand credit-based flow control. How these interact with end-to-end control is a central topic in AI fabrics.

When you read about a network, first ask whether it reserves a path or shares one, because that sets how it handles congestion.

### 2. The four jobs of a protocol

Every protocol that carries data does some combination of four things, so you can ask the same questions of any protocol, even a new one:

1. **Transport** moves bits from one place to another, translates formats and addresses the endpoints.
2. **Multiplexing** keeps data from different senders, applications or flows separate on a shared medium and demultiplexes them at the other end.
3. **Error control** detects damaged or lost data (CRC, checksums), and can correct (FEC) or retransmit (ARQ).
4. **Flow control** matches the sender's rate to what the receiver and network can absorb (windows, credits, pause frames, rate control).

| Protocol | Transport | Multiplexing | Error control | Flow/congestion control |
|---|---|---|---|---|
| Ethernet | Link-local frames, MAC addressing | EtherType, VLAN tags | FCS (CRC32) detects errors (drops); FEC at high speed PHYs | None originally; PAUSE/PFC optional |
| IP | Network-wide addressing, routing | Protocol number | Header checksum (IPv4) only | None (ICMP signals) |
| UDP | Datagrams between ports | Ports | Optional checksum | None |
| TCP | Reliable byte stream | Ports | Checksum, sequence numbers, ACK, retransmit | Receive window, congestion window |
| TLS | Secure channel over TCP | (single stream) | MAC/AEAD integrity | None (relies on TCP) |
| HTTP/2 | Requests/responses | Streams | Relies on TCP | Per-stream flow-control windows |
| QUIC | Streams over UDP | Connection IDs, streams | Own ACKs/retransmit | Own congestion control, stream windows |
| InfiniBand (link + transport) | Packets in a lossless fabric | LIDs/QPs | ICRC/VCRC, ACK/NAK retransmit | Credit-based link flow control, CC |
| RoCE v2 | InfiniBand transport over UDP/IP/Ethernet | UDP port 4791, QP numbers | ICRC + retransmit (go-back-N or selective) | Needs PFC/ECN + DCQCN/other CC |

Also ask at what **scope** each job is done: Ethernet's jobs apply on one link, IP's across many links, TCP's end to end (the local driver owns one leg, the dispatcher the whole route, the sender and recipient the delivery). This repetition of the same functions at different scopes is the insight of the Recursive InterNetwork Architecture (RINA). When you meet a new protocol, list its four jobs and their scope before reading its header format.

### 3. Layered models

A protocol stack model groups protocols by purpose. Each layer talks to the layers above and below through an interface (for example the socket API between application and transport) and to its peer layer on the other machine through a protocol.

#### The DoD / TCP/IP model (4 layers)

Developed under DARPA sponsorship in the 1960s to 1980s, its practical goal was letting incompatible university and lab computers communicate. Four layers: **link** (frames on one network), **internet** (datagrams across networks), **transport** (end-to-end conversations) and **application** (user-visible protocols).

Many protocols can exist at each layer (several link types, TCP and UDP, thousands of applications), all connected through one protocol in the middle, IP. That is why the same programs run over home Wi-Fi and an office cable.

On a Linux host, application code (curl, nginx, PyTorch) runs in user space, and the transport layer and everything below live in the kernel, so a packet you cannot find in an application log may be visible one floor down. Exceptions: DPDK, XDP in the driver, user-space QUIC, and RDMA verbs that bypass the kernel stack.

#### The OSI model (7 layers)

ISO proposed OSI in 1977 as an alternative to the DoD stack. The protocol suite lost because its specifications were slow, complex and sold on paper, while TCP/IP specifications and implementations were free. The model survived as the universal teaching and troubleshooting vocabulary, with lasting contributions (strict modularity, defined interfaces, intermediate systems as part of the architecture). One OSI-era protocol survives widely: IS-IS, a routing protocol common in data centres and ISP backbones (chapter 2.14).

Layer shorthand in practice:

- **L1:** cables, optics, signal, link up or down.
- **L2:** Ethernet, MAC addresses, VLANs, switching (ARP lives between 2 and 3).
- **L3:** IP and routing.
- **L4:** TCP and UDP, ports, load balancers and firewalls.
- **L7:** HTTP and application-aware proxies.
- Layers 5 and 6 rarely matter (TLS is often described at L6 or "L4.5").

Translate the shorthand when you hear it: "an L2 problem" means something about frames and MAC addresses on one network.

Many protocols straddle layers: Ethernet is L1+L2, TLS sits above TCP despite its name, BGP runs over TCP but provides L3 forwarding information, VXLAN is L2 over L3 over UDP, and MPLS is "L2.5". Use the model to **ask the right questions**, not to settle classification quarrels.

#### Comparison

| TCP/IP (4) | OSI (7) | Typical protocols and devices | PDU name |
|---|---|---|---|
| Application | 7, 6, 5 | HTTP, DNS, SSH, TLS, gRPC, NFS | Message / data |
| Transport | 4 | TCP, UDP, QUIC (over UDP), SCTP | Segment (TCP) / datagram (UDP) |
| Internet | 3 | IPv4, IPv6, ICMP; routers, L3 switches | Packet |
| Link | 2, 1 | Ethernet, Wi-Fi, PPP; switches, NICs, cables | Frame / bits |

The last column tells you which layer a unit name in a capture belongs to ("the frame was dropped" means the link layer).

#### Packets, headers and payloads

Each packet has a **header** (identifying facts such as source and destination hosts and the protocol) and a **payload** (the application data), like the address side and the message of a postcard. Small pieces let a host interleave conversations and resend only a damaged piece instead of the whole file. In Linux the kernel handles the transport layer and everything below it, with a few exceptions that push packets into user space.

#### Connection-oriented and connectionless

A **connection-oriented** service sets up state (often reserving resources and a path) before sending, like a phone call: TCP at the edge, ATM, MPLS LSPs, InfiniBand queue pairs and RDMA reliable connections. A **connectionless** service carries everything needed for delivery inside each unit, like posting letters: IP datagrams, UDP and Ethernet frames.

The Internet is connectionless in the core and connection-oriented at the edges. State in the middle makes recovery expensive (every device holding state for the broken path must be told), while datagrams in the core let the network route around a failure without touching the endpoints' connections. This is the **end-to-end principle**: intelligence in the endpoints, a simple core. QoS and flow control layered on top as connection-like state can mismatch a connectionless forwarding plane when paths change, so decide where the state lives.

### 4. Encapsulation and decapsulation

![Encapsulation](/img/tr/net-01/02-encapsulation.jpg)

*Figure 2.2.1. One HTTP request wrapped layer by layer, beside the OSI and TCP/IP models.*

An HTTP request is not sent as is. Each layer wraps what it receives from above in its own header (sometimes a trailer) and passes the larger unit down: **encapsulation**. The receiver strips each header and hands the payload up: **decapsulation**.

Header sizes you will use constantly: Ethernet 14 B (an 802.1Q VLAN tag adds 4 B, FCS adds 4 B at the end), IPv4 20 B, IPv6 40 B, TCP 20 B (up to 60 B with options, timestamps being 12 B), UDP 8 B. On the wire the preamble and SFD add 8 B and the inter-frame gap 12 B, 20 B of fixed overhead per frame that never shows in a capture.

#### Worked example: one HTTP request, layer by layer

In simple words, the same request is wrapped in one header per layer. This example uses a plain HTTP request, with no TLS, so the numbers stay simple.

The application data is three lines of text. Each line ends with a carriage return and a line feed, which is written `\r\n`.

```text
GET / HTTP/1.1\r\n          16 bytes
Host: example.com\r\n       19 bytes
\r\n                        2 bytes, the blank line that ends the headers
```

The application data is 37 bytes. Each layer then adds its own header in front of it.

| Layer | What is added | Size added | Total so far | Name of the unit |
|---|---|---|---|---|
| Application | HTTP text | none | 37 bytes | message |
| Transport | TCP header, no options | 20 bytes | 57 bytes | segment |
| Internet | IPv4 header, no options | 20 bytes | 77 bytes | packet |
| Link | Ethernet II header | 14 bytes | 91 bytes | frame |
| Link trailer | Frame check sequence (CRC-32) | 4 bytes | 95 bytes | frame on the wire |

The preamble and start-of-frame delimiter (8 bytes) and the inter-frame gap (12 bytes) take time on the wire, but a capture does not show them.

The frame, decoded one header at a time, looks like this.

```text
Ethernet II   dst MAC 52:54:00:ab:cd:ef (the gateway)   src MAC 52:54:00:12:34:56   type 0x0800 (IPv4)
IPv4          version 4, header 20 bytes, total length 77, TTL 64, protocol 6 (TCP)
              src 10.0.0.15, dst 93.184.216.34
TCP           src port 51234, dst port 80, seq 1, flags PSH,ACK, window 64240, header 20 bytes
HTTP          GET / HTTP/1.1, Host: example.com, blank line (37 bytes)
FCS           CRC-32 over the frame, checked by the receiving NIC
```

The receiver works in reverse. The NIC checks the FCS and reads the EtherType. The IP layer reads protocol 6 and hands the segment to TCP. TCP reads port 80 and hands the data to the socket of the web server.

With HTTPS, the same 37 bytes become an encrypted TLS record. TLS 1.3 adds a 1-byte content type inside the encryption, a 5-byte record header and a 16-byte authentication tag. The TCP payload grows from 37 to 59 bytes, and the frame grows by the same amount. The headers of Ethernet, IP and TCP do not change size.

#### Demultiplexing: how the right code gets the bytes

The NIC does not know which program wants a frame. Each layer carries a field naming the protocol that gets the payload:

- **Ethernet EtherType** (16-bit): `0x0800` IPv4, `0x86DD` IPv6, `0x0806` ARP, `0x8100` VLAN (802.1Q), `0x88A8` QinQ, `0x8847`/`0x8848` MPLS, `0x8915` RoCE v1, `0x8808` MAC control (PAUSE and PFC), `0x88CC` LLDP.
- **IP protocol / next header** (8-bit): 1 ICMP, 6 TCP, 17 UDP, 41 IPv6-in-IPv4, 47 GRE, 50 ESP (IPsec), 58 ICMPv6, 89 OSPF, 132 SCTP.
- **UDP/TCP ports** (16-bit): well-known below 1024 (22 SSH, 53 DNS, 80/443 HTTP/HTTPS, 4791 RoCE v2), registered 1024 to 49151, ephemeral above.

Follow one frame: Ethernet reads EtherType `0x0800` and hands it to IPv4, IPv4 reads protocol 6 and hands it to TCP, TCP reads destination port 443 and passes the segment to the socket bound to that port (or the connection's 5-tuple), and the socket delivers to the process. If a key matches no handler the packet is dropped or the sender gets an error (ICMP protocol or port unreachable, TCP RST). A refused connection is the kernel saying the last key pointed at nobody.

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

### 6. Where the layers live: Linux and AI fabrics

#### The Linux stack

The kernel's unit of data is the `sk_buff` (socket buffer), a descriptor with pointers into the packet data and metadata (headers, device, timestamps, checksum state). Layers add and remove headers by moving pointers, which is cheap, instead of copying bytes.

Software constructs by layer: `lo`, `eth0` and `ens4` are L2 devices. A bridge is a software L2 switch, a bond or team does L2 link aggregation, a VLAN subinterface follows 802.1Q, and a veth is a virtual cable between namespaces. VXLAN, GRE and Geneve devices are L2/L3 overlays, and WireGuard is an L3 tunnel. Routing tables and rules are L3. Netfilter, nftables and conntrack handle L3/L4 filtering and NAT. Qdiscs handle egress queueing, and XDP runs programs at the earliest point in the driver.

```bash
ip -d link show                          # device types: bridge, bond, vlan, veth, vxlan, tun ...
ip -s link show dev eth0                 # RX/TX counters, errors, drops (L1/L2 health)
ss -s ; ss -tanp | head                  # sockets (L4) per state and process
nstat -az | egrep 'TcpRetrans|IpInDiscards|UdpInErrors'      # protocol counters
tc qdisc show ; tc -s qdisc show dev eth0                      # queueing discipline and drops
sudo nft list ruleset | head -50 ; sudo conntrack -L | head    # filtering and NAT state
sudo bpftool net list 2>/dev/null | head                       # XDP / tc eBPF programs
```

### 7. Reading a capture: labelling layers

Read a frame one layer at a time, each layer telling you what the next is. This illustrative frame is decoded by `tcpdump -nn -e -v`:

```text
12:00:01.123456 52:54:00:12:34:56 > 52:54:00:ab:cd:ef, ethertype IPv4 (0x0800), length 74:
    10.0.0.15.51234 > 93.184.216.34.443: Flags [S], seq 1, win 64240, options [mss 1460,sackOK,TS val 1 ecr 0,nop,wscale 7], length 0
    (tos 0x0, ttl 64, id 12345, offset 0, flags [DF], proto TCP (6), length 60)
```

- **L2:** source MAC 52:54:00:12:34:56, destination MAC 52:54:00:ab:cd:ef, EtherType 0x0800 (next header IPv4). Frame length 74 is 14 Ethernet plus 60 IP.
- **L3:** 10.0.0.15 to 93.184.216.34, TTL 64, DF set, protocol 6 (TCP). IP total length 60 is 20 IP header plus 40 TCP with options.
- **L4:** source port 51234 (ephemeral), destination 443, `S` flag (SYN), options MSS 1460, SACK, timestamps, window scale 7, payload length 0: the first packet of the handshake.

Wireshark shows the same headers as a tree. Label each layer before reading the flags, because most confusion in captures comes from mixing up which header a field belongs to.

### 8. Common mistakes

- Treating the OSI numbers as strict facts and arguing about where a protocol belongs. Ask what it does and at what scope.
- Forgetting overhead: assuming 100 Gb/s line rate equals 100 Gb/s application throughput, and ignoring per-packet limits for small messages.
- Ignoring MTU in tunnels, VPNs, overlays and clouds.
- Confusing hop-by-hop identifiers (MAC), end-to-end ones (IP) and application ones (port).
- Assuming a lossless fabric behaves like normal Ethernet (PFC deadlocks, head-of-line blocking and pause storms).
- Believing TCP/IP tools see all host traffic: RDMA, DPDK, XDP-redirected and offloaded flows bypass them.
- Adding one more overlay or special case without counting its state and interaction surfaces.

If a transfer is slower than expected, check MTU and per-packet overhead first.

### 9. Interview angles

Answer in your own words and name the layer each answer lives at.

- "Explain the OSI model and where TCP, IP, Ethernet, VXLAN and TLS fit." Include the caveats.
- "What does encapsulation mean? What is the overhead of VXLAN? What happens to MTU?"
- "Circuit versus packet switching: why did packet switching win, and where does circuit-like behaviour reappear?" MPLS and lossless RDMA fabrics.
- "What is the difference between the control plane and the data plane? What happens when the control plane fails?"
- "How does a frame find the right process on a server?" EtherType, IP protocol, port, socket.
- "Why can't I see RDMA traffic with tcpdump?"
- "What is the hourglass model and why did the Internet scale?"
- "Where does NCCL traffic live in these layers when it uses InfiniBand versus sockets?"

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
<summary>1. What is the fundamental difference between circuit switching and packet switching?</summary>

Circuit switching (TDM telephony) reserves a dedicated path with fixed time slots end to end before data flows, guaranteeing bandwidth and jitter but wasting capacity when the sender is silent. Packet switching slices data into self-describing packets that share links by statistical multiplexing and are forwarded independently, hop by hop.
</details>

<details>
<summary>2. Why did ATM's 53-byte fixed cells fail against variable-length Ethernet/IP, and which ATM ideas survived?</summary>

ATM's 5-byte header plus 48-byte payload made hardware switching deterministic, but slicing variable data into 48-byte chunks wasted bandwidth on headers and padding (the "cell tax"). Its label switching evolved into MPLS, and its lesson that in-network fragmentation hurts router performance led to IPv4 Path MTU Discovery (`DF` bit) and no router fragmentation in IPv6.
</details>

<details>
<summary>3. What are the four functions of any data-carrying protocol, and how does the RINA model view them?</summary>

Transport (moves bits, addresses endpoints), multiplexing (separates flows on a shared channel), error control (CRC, checksums, FEC, ARQ) and flow/congestion control (matches the sender's rate to receiver and network). RINA observes that these repeat at different scopes: Ethernet across one link, IP across an internetwork, TCP end to end.
</details>

<details>
<summary>4. Compare the 4-layer TCP/IP (DoD) model and the 7-layer ISO OSI model, and name the PDU at each layer.</summary>

Application (OSI 7, 6, 5): messages or data. Transport (OSI 4): segments (TCP) or datagrams (UDP). Internet (OSI 3): packets. Link: frames (OSI 2) and bits (OSI 1).
</details>

<details>
<summary>5. Why did the TCP/IP protocol suite beat the ISO OSI protocol suite in practice, while the 7-layer OSI numbering survived?</summary>

TCP/IP specifications were open and free and shipped as working C code in BSD Unix, while OSI was slow, committee-driven and sold as expensive paper. The OSI numbering survived as troubleshooting vocabulary (L1 optics, L2 Ethernet switching, L3 IP routing, L4 TCP/UDP load balancing, L7 HTTP proxies).
</details>

<details>
<summary>6. Give four examples of protocols that blur or straddle strict OSI layer boundaries.</summary>

ARP (between L2 and L3, EtherType `0x0806`, resolves IPv4 to MAC); MPLS ("L2.5"); BGP (runs over TCP port 179 yet builds the L3 routing table); VXLAN (L2 Ethernet frames inside L4 UDP port 4789 over L3 IP).
</details>

<details>
<summary>7. What is the difference between connection-oriented and connectionless protocols, and how does the End-to-End Principle combine them?</summary>

Connection-oriented protocols (TCP, MPLS LSPs, InfiniBand RC QPs) set up state before data moves. Connectionless ones (IP, UDP, Ethernet) route each packet independently from its header. The end-to-end principle keeps the core connectionless (routers route around failures without tearing down connections) and puts connection state and reliability at the endpoints (TCP or NIC RDMA engines).
</details>

<details>
<summary>8. Calculate the on-wire goodput efficiency of a full-size TCP/IPv4 segment at `MTU = 1500` versus `MTU = 9000` (jumbo frames).</summary>

At 1500 the MSS is 1500 − 20 − 20 = 1460 bytes. The wire carries 1500 + 14 (Ethernet) + 4 (FCS) + 8 (preamble/SFD) + 12 (gap) = 1538 byte times, so goodput is 1460 / 1538 = 94.9% (94.1% with 12-byte timestamps). At 9000 the MSS is 8960 over 9038 byte times, 99.1%.
</details>

<details>
<summary>9. What is the maximum packet rate (`Mpps`) of a `100 Gb/s` link and a `400 Gb/s` link when sending minimum 64-byte Ethernet frames?</summary>

A minimum frame (14 header + 46 payload + 4 FCS) plus 8 preamble/SFD and 12 gap is 84 byte times, 672 bits. So 100 Gb/s carries 100e9 / 672 = 148.8 Mpps, and 400 Gb/s carries 595.2 Mpps.
</details>

<details>
<summary>10. State the exact demultiplexing keys at L2 (`EtherType`), L3 (`IP Protocol`), and L4 (`Port`) for IPv4, IPv6, ARP, VLAN, TCP, UDP, ICMP, HTTPS, and RoCE v2.</summary>

- **L2 `EtherType`:** `0x0800` IPv4, `0x86DD` IPv6, `0x0806` ARP, `0x8100` 802.1Q VLAN, `0x8915` RoCE v1, `0x88CC` LLDP.
- **L3 `Protocol` / `Next Header`:** `1` ICMP, `6` TCP, `17` UDP, `47` GRE, `50` ESP, `58` ICMPv6, `89` OSPF.
- **L4 `Port`:** `22` SSH, `53` DNS, `80` HTTP, `443` HTTPS and QUIC, `4791` RoCE v2.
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
<summary>13. Name the three families of control-plane algorithms used to build loop-free forwarding paths.</summary>

Distance vector (RIP, EIGRP: exchange distances with neighbours), link state (OSPF, IS-IS: flood advertisements so every router runs Dijkstra's SPF on the same graph) and path vector (BGP: carries the `AS_PATH` to detect loops and enforce policy).
</details>

<details>
<summary>14. What is the "hourglass" (wasp-waist) model of the Internet, and how do AI RDMA fabrics intentionally violate it?</summary>

Many applications sit above and many link media below, connected through one narrow waist, IP, so each side evolves independently. RoCE v2 and InfiniBand cross layer boundaries on purpose, coupling the NIC's transport retry engine to L2 lossless flow control (PFC or credits) and L3 ECN marking, for microsecond latency and zero host CPU overhead.
</details>

<details>
<summary>15. Explain Russ White's **State / Optimization / Surface (`SOS`)** trade-off triangle and the concept of path *stretch*.</summary>

Every design balances State (routing and flow state across devices), Optimization (how closely traffic follows optimal paths and uses links) and Interaction Surface (protocol touchpoints and failure interactions). Stretch is the gap between the shortest physical path and the path traffic takes. Reducing stretch or engineering per-flow paths raises both State and Surface.
</details>

<details>
<summary>16. What is `sk_buff` inside the Linux kernel, and how does it avoid copying packet bytes as a packet moves through L4, L3, and L2?</summary>

`struct sk_buff` is the kernel's metadata descriptor for a packet, with headroom and tailroom around the payload buffer. Each layer adds or removes headers by moving the data pointers (`skb_push`, `skb_pull`), so payload bytes are never copied as the packet moves through L4, L3 and L2.
</details>

<details>
<summary>17. Where do `netfilter` (`iptables`/`nftables`), `tc qdisc`, and `XDP` sit in the Linux networking stack?</summary>

XDP runs eBPF programs at the earliest point in the NIC driver's RX ring, before an `sk_buff` is allocated. Netfilter hooks (`PREROUTING`, `INPUT`, `FORWARD`, `OUTPUT`, `POSTROUTING`) sit in the L3 IP layer, with `nftables`/`iptables` and conntrack for filtering and NAT. The `tc qdisc` (`fq_codel`, `fq`) sits between L3 and the NIC driver's TX ring, scheduling and shaping outgoing packets.
</details>

<details>
<summary>18. Why can `ethtool -k` offloads (`TSO`, `GSO`, `GRO`) make `tcpdump` show packets that appear larger than the `1500`-byte MTU?</summary>

With TSO/GSO on transmit and GRO on receive, the kernel hands one 64 KiB super-segment to the NIC driver, where `libpcap` and `tcpdump` tap the packet, so the capture shows the large packet. The NIC hardware slices it into 1500-byte frames on the wire.
</details>

<details>
<summary>19. Compare how Ethernet+TCP, RoCE v2, InfiniBand, and NVLink/NVSwitch map onto L1–L4 in an AI cluster.</summary>

- **Ethernet + TCP:** Ethernet L1/L2, IP L3, kernel TCP L4. Carries management, HTTP, S3 and bootstrap.
- **RoCE v2:** lossless Ethernet (PFC, DCB) L1/L2, IP with ECN L3, UDP port 4791 L4 with the InfiniBand Base Transport Header in NIC hardware.
- **InfiniBand:** native IB link layer (credit-based flow control, Virtual Lanes, LIDs), IB Global Route Header with GIDs at L3, IB transport (RC or UD Queue Pairs) in NIC hardware, managed by a Subnet Manager.
- **NVLink / NVSwitch:** memory-semantic GPU-to-GPU interconnect inside a node or rack (such as NVL72), used by CUDA and NCCL through load/store and DMA engines with no IP or Ethernet headers.
</details>

<details>
<summary>20. In the `tcpdump -nn -e -v` capture `frame length 74`, `IP length 60`, `Flags [S]`, `mss 1460`, `length 0`, account for every byte of the 74-byte frame.</summary>

14-byte Ethernet II header (6 destination MAC, 6 source MAC, 2 EtherType `0x0800`) plus a 60-byte IPv4 packet: a 20-byte IPv4 header and a 40-byte TCP SYN (20-byte base header plus 20 bytes of options: `mss 1460`, `sackOK`, `TS`, `nop`, `wscale 7`). The TCP payload is 0 bytes, and the NIC strips the 4-byte `FCS` before `tcpdump` sees the frame.
</details>
