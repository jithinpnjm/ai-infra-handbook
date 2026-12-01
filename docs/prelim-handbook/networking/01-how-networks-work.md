---
id: "ph-net-01"
title: "How networks work: a packet's journey and the layers"
sidebar_label: "1. Packet journey and layers"
sidebar_position: 1
description: "What happens when you curl a URL end to end, and the layered model, encapsulation and the planes of a network."
---

# How networks work: a packet's journey and the layers

## 2.1 What happens when you curl a URL: a packet's journey end to end

### 1. The whole journey in one picture

![curl journey: process, URL and name resolution](/img/linux-prelims/60a-curl-journey-dns.jpg)

*Figure: The curl journey from process and URL through name resolution.*

Before we go step by step, look at the whole trip once. Think of sending a parcel to a friend in another city. You write a name on it, someone has to find the street address for that name, the local post office decides which truck takes it, the truck hands it on at depots, and at the far end somebody checks it is really for them. A network request is the same story told in milliseconds. Read the diagram from top to bottom. The numbered arrows show the order in which things happen.

Every packet between user and server crosses the same physical sequence: process → socket → TCP/IP stack → queueing discipline → NIC driver → wire → switch → router(s) → … → server NIC → stack → process. Do not worry yet about what each word means. You will meet every one of them in its own section, and by the end the sequence will read like a sentence. Keep that order in your head. The next sections walk along it one stop at a time.

### 2. Step 0: the process and the URL

Start with what you actually did. You typed a command and pressed Enter, and at this moment nothing has touched the network. The first job belongs to `curl` alone, and it is simply to read what you typed. `curl` splits the URL into three parts: the scheme `https`, whose default port is 443, the host `example.com`, and the path `/`. The scheme tells it which language to speak. The host tells it who to talk to. The path tells it what to ask for once the conversation starts.

`curl` does not do the networking work itself. It hands that job to **libcurl**, and libcurl in turn asks the C library to resolve names and asks the kernel for sockets. A **socket** is the kernel's handle for one conversation, a bit like a numbered phone line the kernel lends to your program. You will see that word again in a moment.

You cannot see any of this by staring at the screen, so let the machine tell you. Three commands let you watch this stage from the outside. The first shows the steps `curl` reports about itself. The second prints timing numbers. The third traces the system calls, which are the requests a program makes to the kernel.

```bash
curl -v https://example.com/ -o /dev/null        # -v shows the steps curl itself reports
curl -sS -o /dev/null -w 'dns=%{time_namelookup} connect=%{time_connect} tls=%{time_appconnect} ttfb=%{time_starttransfer} total=%{time_total} ip=%{remote_ip} http=%{http_version}\n' https://example.com/
strace -f -tt -e trace=openat,socket,connect,sendto,recvfrom,sendmsg,recvmsg,close curl -s https://example.com/ -o /dev/null 2>&1 | head -80
```

The `strace` output tells the story best, because it is the program's own diary. You will see `curl` open `/etc/resolv.conf`, `/etc/nsswitch.conf` and `/etc/hosts`, which is it looking up how to find a name. Then it creates a `socket(AF_INET, SOCK_DGRAM, ...)` for DNS, which is the phone line it will use to ask the question. After that come a `socket(AF_INET6 or AF_INET, SOCK_STREAM, ...)` and a `connect(...)` for TCP, which is a second line for the real conversation. The `sendto` and `recvfrom` calls that follow carry the TLS and HTTP bytes.

### 3. Step 1: name resolution (what is the IP address?)

Right now `curl` has a name and nowhere to send anything. Computers route by numbers, which are IP addresses, and people type names. It is like having a friend's name but no street address, so the parcel cannot leave the house. The C library function `getaddrinfo()` bridges the two by turning `example.com` into one or more addresses. On a typical Linux system the lookup runs in 7 stages, in this order. Picture a person looking someone up, starting with the cheapest places to look and only then walking to the library.

Stage 1 is the C library reading `/etc/nsswitch.conf`. This file is a short rule sheet that says where to look for each kind of answer and in what order. Its `hosts:` line sets the lookup order. On older systems that line is usually `files dns`. On systemd systems it is usually `files mdns4_minimal [NOTFOUND=return] resolve [!UNAVAIL=return] dns`. In both cases, `files` comes first, so `/etc/hosts` is read before anything else.

Stage 2 is `/etc/hosts`, which is your machine's private address book. It holds static overrides such as `127.0.0.1 localhost`. A match ends the lookup right there, with no network traffic at all. That speed is useful, but it is also why a forgotten line in this file can make a name point somewhere you did not expect, and nobody else can see why. Keep the file short, because entries that DNS can serve do not belong in it.

Stage 3 is a stub resolver or a local cache, which may answer next. On systemd distributions, `/etc/resolv.conf` often points at `127.0.0.53`, the `systemd-resolved` stub. It may also point at a local caching daemon such as `dnsmasq`, `unbound` or `nscd`. To see the real upstream servers for each interface and the DNS domains for each link, run `resolvectl status`.

Stage 4 is the `search` domains. Suppose you type just `myhost`, the way you would at the office. The resolver does not know which company domain you mean, so it has a list of suffixes to try. If a name has fewer dots than `ndots`, the resolver tries it with each `search` suffix first. The default `ndots` is 1, and Kubernetes sets it to 5. So a bare `myhost` may become `myhost.corp.example.com` before it is tried as typed. This helps with short names, and it is also the reason one lookup can quietly turn into several.

Stage 5 is the DNS query itself. Now the machine really does ask someone else. The resolver sends a UDP datagram to port 53 of the configured name server, retries when needed, and switches to TCP when the answer is truncated or large. Modern resolvers ask for both **A** (IPv4) and **AAAA** (IPv6) records in parallel. An A record is the answer that holds an IPv4 address, and an AAAA record holds an IPv6 address. The question travels through the same routing, ARP/ND and Ethernet steps as any other packet, which sections 4 and 5 cover. So the very first packet your command sends is not to the website at all. It is a question to a name server.

Stage 6 is the recursive resolver, which does the legwork on your behalf. It may be your ISP, your cloud provider or an internal server. It either answers from its cache or walks the DNS hierarchy: the root, then the `.com` TLD servers, then the `example.com` authoritative servers. It caches each answer for its **TTL**, the number of seconds the owner of the name says the answer may be remembered. A long TTL makes lookups fast and changes slow to spread. A short TTL does the opposite.

Stage 7 is choosing among the answers, because a name often has more than one address. `getaddrinfo` orders the addresses by the RFC 6724 rules, which prefer IPv6 when it is usable. Many clients also use "Happy Eyeballs", which tries IPv6 and IPv4 with a small head start, so a broken IPv6 path does not leave you waiting. In plain words, the client races the two families and keeps whichever connects first.

Each of these commands shows one stage of the lookup.

```bash
getent hosts example.com                    # what the C library (nsswitch order) returns
getent ahosts example.com                   # all addresses with socket types, in sorted order
cat /etc/nsswitch.conf | grep ^hosts ; cat /etc/resolv.conf ; resolvectl status | head -30
resolvectl query example.com                # through systemd-resolved, shows cache/transport/source
dig example.com A +noall +answer +ttlid     # direct query, TTL visible (use @server to choose resolver)
dig example.com AAAA +short ; dig +trace example.com | head -40     # walk the hierarchy from the root
time getent hosts example.com               # first call vs repeated call: cache effect
```

Run `time getent hosts example.com` twice. The first call may take noticeable time, because someone has to ask the DNS hierarchy. The second call shows the cache effect, because the answer is already close at hand.

Name resolution fails in more ways than most people expect, and chapter 2.8 covers DNS in detail. Think of the lookup chain as a row of doors. Any door can be locked, and each one fails with a different symptom. Common causes include a wrong resolver in `/etc/resolv.conf`, whether it was set by hand or by DHCP, and split-horizon DNS that gives internal and external answers. A stale cache after a change, which the TTL controls, is another.

Other causes are `search`/`ndots` settings that multiply queries in Kubernetes pods, IPv6 AAAA answers for hosts you cannot reach over IPv6, and firewalls that block UDP/53 or TCP/53. DNSSEC failures also appear here, and so does a slow first lookup caused by timeouts to a dead first resolver.

When resolution fails, the symptom is usually `Could not resolve host`, which comes with curl exit code 6. You may instead see `Temporary failure in name resolution`. Or you may see a long pause before anything else happens, which shows up as a large `time_namelookup`. A long pause followed by success is the quiet one, and it is easy to blame the server for something the resolver did.

### 4. Step 2: the socket, the route and the source address

![curl journey: socket, route, source address and ARP](/img/linux-prelims/60b-curl-socket-arp.jpg)

*Figure: Socket, route lookup, source address and ARP or NDP out of the NIC.*

Now `curl` has an address and wants a connection to it. Before any packet leaves the host, the kernel has to decide where it goes, in the same way a driver must pick a road before leaving the garage. Say the address is 93.184.216.34, the one you will see in the examples below. `curl` makes these two calls.

```c
fd = socket(AF_INET, SOCK_STREAM, 0);      // or AF_INET6; creates a TCP socket (a kernel object with send/receive buffers)
connect(fd, {93.184.216.34, port 443});    // triggers the whole connection setup
```

`connect()` asks the kernel to deliver a packet to that destination. So the kernel first answers one question: **where do I send it?** It answers with a **routing table lookup**.

```bash
ip route show                                 # the host's table
ip route get 93.184.216.34                    # the decision for THIS destination: next hop, device, chosen source address
# example output:  93.184.216.34 via 10.0.0.1 dev ens4 src 10.0.0.15 uid 1000 \ cache
ip -6 route get 2606:2800:220:1:248:1893:25c8:1946
```

In the output, `via` gives the gateway, `dev` gives the outgoing interface, and `src` gives the source address. Routing follows a few rules, and chapter 2.5 covers them in depth.

Each route pairs a destination prefix with a way to reach it. A **prefix** is a block of addresses written with a slash, and the routing table is simply a list of such blocks with directions beside each. The way to reach a block is either directly on a link, as in `dev ens4 scope link`, or through a **gateway**, as in `via 10.0.0.1`. When several routes match, the kernel picks the **longest matching prefix**, which means the most specific directions win, like preferring "take the first left onto Mill Street" over "head toward the city". The **default route**, `default via 10.0.0.1`, matches anything that no more specific route covers. Its IPv4 form is `0.0.0.0/0`, and its IPv6 form is `::/0`. Ties are broken by metric.

A worked example makes the choice concrete. If the destination sits inside a connected subnet, such as 10.0.0.0/24, the host sends straight to it, because it is a neighbour on the same street. Otherwise it hands the packet to the gateway, which is the router, and the router worries about the rest of the Internet. For our `curl`, the address 93.184.216.34 is nowhere near 10.0.0.0/24, so the kernel falls back on the default route and hands the packet to 10.0.0.1.

The kernel also has to write a return address on the packet. It chooses the source IP, and it takes the primary address of the outgoing interface in the same subnet as the next hop, unless a configured `src` overrides it. The source port is an **ephemeral port**, a short-lived port number the kernel picks for this one connection, drawn from `net.ipv4.ip_local_port_range`, whose default range is 32768 to 60999. The connection is then identified by its 5-tuple: protocol, source IP, source port, destination IP and destination port. Two connections from your machine to the same server differ only in the source port, which is how replies find the right one.

Policy routing with multiple tables, VRFs, VPN interfaces and container networks can all change the answer. `ip rule show` and `ip route show table all` reveal them.

Two errors come from this step, and they sound alike but mean different things. `Network is unreachable` (`ENETUNREACH`) means there is no route at all, for example when you have no default gateway. The kernel could not even pick a road. `No route to host` (`EHOSTUNREACH`) means a route exists, but the next hop could not be resolved, or an ICMP unreachable came back. The kernel picked a road and found it blocked.

A route that sends traffic out the wrong interface, or with the wrong source address, is a classic cause of connections that work in one direction only. Asymmetric routing and multiple NICs are two common ways to end up there. When a connection fails right away, run `ip route get` for the destination before you check anything else.

### 5. Step 3: from IP to Ethernet (ARP or NDP) and out of the NIC

Routing has picked the next hop, but the kernel still cannot build a frame. Think of the router's address as a name and the device's hardware address as the actual door the parcel is handed through. An IP packet needs a link-layer destination before it can go into an Ethernet frame. So the next hop's IP address, which is the gateway `10.0.0.1` or the destination itself when it is on the same link, must be mapped to a **MAC address**, the hardware address of that device's network card.

In IPv4 the host uses **ARP**, the Address Resolution Protocol. It shouts a question to the whole local network: broadcasts "who has 10.0.0.1? tell 10.0.0.15" to `ff:ff:ff:ff:ff:ff`, and the owner replies unicast with its MAC. The result goes into the **neighbour table**, which is a small cache so the shout does not have to be repeated for every packet. `ip neigh` displays it with the states `REACHABLE`, `STALE`, `DELAY`, `PROBE` and `FAILED`. In IPv6 the host uses **NDP**, Neighbor Discovery. It sends a neighbour solicitation to a solicited-node multicast address, and the owner answers with a neighbour advertisement.

```bash
ip neigh show                      # IP -> MAC mappings and their states
ip neigh flush dev ens4            # force re-resolution (careful on production hosts)
sudo tcpdump -nn -e -i ens4 arp or icmp6        # watch ARP/NDP with Ethernet headers (-e)
arping -I ens4 10.0.0.1            # active ARP probe (also detects duplicate addresses)
```

The kernel then builds the packet one layer at a time, like packing a parcel inside a box inside a bigger box. Each layer adds its own **Protocol Data Unit (PDU)**, which is just the name for the unit of data at that layer. The chain runs from application **Data** to TCP **Segment**, which carries the source and destination ports. Next comes the IP **Packet**, which carries the source and destination IP and the TTL. Then comes the Ethernet **Frame**, and finally the physical **Bits** on the wire. The standards behind these layers come from Networking and Kubernetes, chapter 1. ISO/IEC 7498-1..4 defines the 7-layer OSI model. IETF RFCs define the 4-layer TCP/IP model, such as `RFC 1122`, and they move from *Proposed Standard* to *Internet Standard*.

Now look at the frame itself, keeping in mind that the next hop's MAC is the one that goes in it. On the wire, an Ethernet II frame starts with an **8-byte Preamble + Start Frame Delimiter (`SFD`)**, which reads `10101010...10101011`. Next comes the **6-byte Destination MAC**. For traffic that leaves the subnet, this is the next hop's MAC, which is the gateway's, not the final destination's. The **6-byte Source MAC** is this NIC. The **2-byte EtherType** says what is inside: `0x0800` for IPv4, `0x86DD` for IPv6 or `0x0806` for ARP. Then come the **46 to 1,500-byte payload** and a **4-byte Frame Check Sequence (`FCS`)**, which is a CRC trailer.

This detail trips up many beginners, so say it out loud once. **MAC addresses change at every router hop, but IP addresses stay the same end to end unless NAT is involved.** The postal comparison helps here. The street address on the parcel never changes on the way to your friend, but each truck driver only cares about which depot is next, and that "next depot" label is rewritten at every stop. The IP address is the street address. The MAC address is the next-depot label.

The frame then passes through the egress **queueing discipline (qdisc)**, which is the waiting line that decides the order in which frames leave. You can inspect it with `tc qdisc show dev ens4`, and the default is `fq_codel`, or `fq`/`mq`. From there the frame goes to the NIC driver and into a transmit ring in DMA-able memory. The NIC reads the frame and may compute checksums, which is called offload. It also segments large TCP chunks through TSO/GSO, and it serialises the bits onto the medium. In short, the kernel hands the work to the hardware as soon as the frame is ready, so the CPU can get on with other things.

On a VM, the "NIC" is a virtual device, such as virtio-net or a cloud-specific NIC. Its next hop is the cloud's virtual network, which chapter 2.32 covers.

When a host cannot reach its gateway, check `ip neigh show` before you look anywhere else. A neighbour entry stuck in `FAILED` tells you the shout got no answer, which is a very different problem from a bad route.

### 6. Step 4: the switch, the router, NAT and the Internet

![curl journey: switch, router, NAT and TCP establishment](/img/linux-prelims/60c-curl-switch-router-nat-tcp.jpg)

*Figure: Switch, router, NAT and the TCP handshake on the way out.*

Suppose your frame reaches the first switch in the rack. What happens to it? A **switch** works at layer 2 and receives the frame on a port. It **learns** that the source MAC lives on that port and records it in the MAC address table, the way a receptionist writes down which desk each visitor came from. It then forwards the frame to the port where the destination MAC was learned. If the destination is unknown or broadcast, it **floods** the frame to every port except the one it came in on. For plain L2 switching, the switch ignores IP addresses. What it does define is the **broadcast domain**, the set of machines that hear each other's shouts. ARP broadcasts reach every host in the VLAN or subnet, which chapters 2.3 and 2.11 cover.

The default gateway is a router, and it behaves differently from the switch. It receives frames addressed to its own MAC, strips the Ethernet header and examines the IP header. That is the moment the local conversation ends and the wider journey begins. Then it works through four steps.

In step 1, the router checks the destination against its **routing table**, using a longest prefix match in the FIB. In step 2, it decrements the **TTL**, also called the hop limit, and recomputes the header checksum for IPv4. If the TTL reaches zero, the router drops the packet and sends back an ICMP **Time Exceeded** message. That is how `traceroute` works.

In step 3, the router chooses the egress interface and the next hop, resolves the next hop's MAC with ARP or ND, builds a new Ethernet header and forwards the frame. This is exactly the point where the "next depot" label gets rewritten. In step 4, if the packet is larger than the egress MTU, the router fragments it for IPv4 when DF is not set. Otherwise it drops the packet and sends ICMP **Fragmentation Needed** or **Packet Too Big**. The MTU is the largest packet a link will carry. That exchange is Path MTU Discovery, and blackholed ICMP breaks it.

At the **edge of a private network**, such as a home router, a corporate firewall or a cloud NAT gateway, NAT/PAT rewrites outgoing packets. Your laptop has a private address that is meaningless on the public Internet, so something has to swap in a public one on the way out. It replaces a private source address and port with a public one. RFC 1918 defines the private ranges: 10.0.0.0/8, 172.16.0.0/12 and 192.168.0.0/16. The device keeps a translation table, also known as connection tracking, and reverses the rewrite for replies. The server therefore sees the NAT's public IP, not your private address. Chapter 2.9 covers this.

Across the Internet, each router on the path repeats the same lookup and forward step. A typical path has 8 to 20 hops. The routers build their tables with routing protocols: OSPF/IS-IS inside networks, and BGP between them. Chapters 2.13 to 2.16 cover those.

Large services are often reached through **anycast**, where the same IP is announced from many locations and BGP delivers you to the nearest one. CDNs, load balancers and reverse proxies are common too, and chapter 2.20 covers them. So the "server" you reach is typically a front end, not the machine that finally generates the page.

```bash
traceroute -n example.com            # or: mtr -n -c 20 --report example.com   (hops via TTL expiry)
ping -c 4 example.com                # ICMP echo: reachability and RTT
ip -s link show dev ens4             # TX/RX packets, errors, drops on the first hop
```

`traceroute` and `mtr` show each hop through TTL expiry, which means they send packets that are designed to die early so each router along the road introduces itself. `ping` gives reachability and round-trip time. `ip -s link show` shows errors and drops on the first hop.

If the destination looks slow, trace the path first. That tells you whether the delay is in the network or at the server, and it saves you from tuning a server that was never the problem.

### 7. Step 5: TCP connection establishment

Before a single byte of your request moves, both ends must agree to talk. It is like a phone call, where each side says "hello, can you hear me" before the real conversation begins. TCP does that with a handshake, and many connection failures show up right here.

`connect()` on a TCP socket triggers the **three-way handshake**. In step 1, the client sends a **SYN**. It carries the client's initial sequence number and its options: MSS, the maximum segment size, which is typically the MTU minus 40, for example 1460; window scale; SACK permitted; timestamps; and optionally ECN.

In step 2, the server answers with a **SYN-ACK**. It acknowledges the client and carries the server's own sequence number and options. Two quite different things can go wrong here, and the difference is worth learning. If no process listens on port 443, the server's kernel answers with **RST** instead, and the client sees `Connection refused` at once. Somebody is home and says "no". If a firewall silently drops the SYN, the client gets nothing back. Nobody answers the door. It retries after 1 s, then 2 s, then 4 s, with backoff, and the attempt ends with `Connection timed out`.

In step 3, the client sends an **ACK**. The connection is now **ESTABLISHED** on both sides, and `connect()` returns.

On the server, a `listen()` socket keeps a SYN queue and an accept queue, which is the backlog. `accept()` returns a new socket for each connection. TCP then provides a reliable, ordered byte stream. It uses sequence numbers, acknowledgements and retransmission timers. Flow control runs through the receiver's advertised window, and congestion control runs through the sender's congestion window. That window goes through slow start, then congestion avoidance with CUBIC or BBR. Chapter 2.6 covers all of this.

```bash
sudo tcpdump -nn -i any 'host 93.184.216.34 and tcp' -c 20      # watch SYN, SYN-ACK, ACK, TLS bytes, FIN
ss -tni dst 93.184.216.34                                       # per-connection info: rtt, cwnd, mss, retrans, bytes
ss -s ; ss -ltnp                                                # summary; listening sockets with owning processes
```

`tcpdump` shows the handshake and the TLS bytes as they cross the wire, so you can watch each step yourself. `ss -tni` shows per-connection numbers such as RTT, congestion window, MSS and retransmissions. `ss -s` and `ss -ltnp` give a summary and the listening sockets with their owning processes.

`time_connect` in `curl -w` equals about one round-trip time (RTT) to the server, plus any DNS time before it. The RTT is the time a message needs to go there and for the reply to come back. Intra-datacentre RTTs are about 0.05 to 0.5 ms. Across continents, RTTs reach 100 ms or more. That gap is why connection reuse and fewer round trips matter. A page that needs many separate connections pays that price many times.

If `time_connect` is far above the RTT that `ping` reports, look for loss or an overloaded accept queue. The handshake should cost about one round trip, so anything much larger means a SYN was lost and retried, or the server was too busy to answer.

### 8. Step 6: TLS handshake (HTTPS)

![curl journey: TLS, HTTP and teardown](/img/linux-prelims/60d-curl-tls-http-teardown.jpg)

*Figure: TLS handshake, HTTP request and response, transfer and teardown.*

A server that answers on port 443 is reachable, but you have no reason to trust it yet. Anyone can answer on a port. Before any request goes out, you need proof that you reached the right server and that nobody on the road can read or alter the conversation, and the TLS handshake supplies it. For `https://`, the client and server now set up an encrypted, authenticated channel on top of the TCP connection.

In step 1, the client sends a **ClientHello**. It lists the supported TLS versions and cipher suites, along with a random value and a key share. In TLS 1.3, the client guesses a key-exchange group and sends its public key in that share. The hello also carries **SNI**, the Server Name Indication, which sends `example.com` in clear text so that a shared front end can pick the right certificate. Last, **ALPN** offers the application protocols the client can speak, such as `h2` and `http/1.1`.

In step 2, the server replies with a **ServerHello**, its key share and its certificate chain, followed by **Finished**. The server chooses the parameters and proves its identity with an X.509 certificate chain that runs leaf → intermediate → root. It signs the handshake in a CertificateVerify message. Both sides then derive the session keys, and ephemeral Diffie-Hellman gives forward secrecy. In TLS 1.3 this costs one round trip before application data can flow. TLS 1.2 needs two round trips. 0-RTT resumption can send data earlier, but it has replay caveats.

In step 3, the client **verifies** the chain, in the way a bouncer checks an ID. It checks the chain against its trust store, `/etc/ssl/certs` and a CA bundle, which is a list of authorities it already trusts. It checks that the hostname matches a SAN, which must be `example.com` here, and it checks the validity period and key usage. It also checks revocation through OCSP stapling or CRLs, which is often soft-fail, meaning a failed check is tolerated rather than fatal.

```bash
openssl s_client -connect example.com:443 -servername example.com -tls1_3 </dev/null 2>/dev/null | egrep 'Protocol|Cipher|Verify|subject|issuer'
openssl s_client -connect example.com:443 -servername example.com -showcerts </dev/null | less     # whole chain
curl -v --tlsv1.3 https://example.com/ -o /dev/null 2>&1 | egrep 'TLS|ALPN|subject|issuer|expire'
echo | openssl s_client -connect example.com:443 -servername example.com 2>/dev/null | openssl x509 -noout -dates -subject -ext subjectAltName
```

`curl -v` shows the TLS and ALPN details in one place, so it is a good first look before you reach for heavier tools.

Chapter 2.10 covers the failures that show up here. A missing intermediate or CA bundle in a minimal container image produces `certificate verify failed: unable to get local issuer certificate`. An expired certificate fails here too, and so does a hostname mismatch, such as using an IP address or the wrong SNI. A corporate proxy with an unknown CA can intercept TLS. Clock skew can make a valid certificate look "not yet valid", and old servers can cause protocol and cipher mismatches.

The TLS cost is `time_appconnect - time_connect`. It covers one RTT plus the cryptography. When you read a timing report later in this chapter, this is the slice to look at if the secure part feels slow.

When TLS fails, test the exact hostname with `openssl s_client` before you change anything on the server.

### 9. Step 7: the HTTP request and response

The encrypted channel is ready, so `curl` finally sends its request through it. This is the step most people think of as "the web", and it turns out to be the last of many. What comes back depends on which HTTP version the two sides agreed on.

With **HTTP/1.1**, the request is plain text. It holds `GET / HTTP/1.1`, `Host: example.com`, `User-Agent`, `Accept`, optional `Authorization`, and a blank line. The response starts with a status line such as `HTTP/1.1 200 OK`. Headers follow, such as `Content-Type`, `Content-Length` or `Transfer-Encoding: chunked`, caching headers and `Set-Cookie`. A blank line comes next, then the body. Persistent connections, called keep-alive, reuse the TCP and TLS connection for several requests.

**HTTP/2** is binary and runs over TLS with ALPN `h2`. It multiplexes many request and response streams on one connection, and it compresses headers. Head-of-line blocking now happens at the TCP level, so one stalled TCP packet holds up every stream.

**HTTP/3** runs over **QUIC**, which uses UDP/443 and includes TLS 1.3. It recovers from loss per stream, sets up connections faster and supports connection migration. If your `curl` build supports it, try `curl --http3`.

A redirect with status 301/302/307/308 triggers a new request, which may need a new connection. `curl -L` follows redirects for you. Proxies, CDNs and load balancers may terminate TLS, rewrite headers such as `X-Forwarded-For`, cache responses and retry requests.

The time to first byte, or TTFB, is `time_starttransfer`. It adds up DNS, connect, TLS, server think time and one RTT for the response to start arriving. In other words, it is how long you waited before anything at all came back. `time_total` adds the body transfer, which depends on size, bandwidth, the TCP congestion window and loss.

```bash
curl -sS -D - -o /dev/null https://example.com/                 # response headers only
curl -sS --http1.1 -I https://example.com/ ; curl -sS --http2 -I https://example.com/
curl -sS -w '\nhttp=%{http_version} code=%{http_code} size=%{size_download} speed=%{speed_download}\n' -o /dev/null https://example.com/
curl --resolve example.com:443:93.184.216.34 https://example.com/ -o /dev/null -v     # bypass DNS: test a specific backend
curl -H 'Host: example.com' http://93.184.216.34/ -I                                  # virtual hosting check without DNS
```

The last two commands skip DNS. One tests a specific backend, and the other checks virtual hosting without DNS. They are handy when you suspect the name lookup and want to take it out of the picture.

If the headers look right but the page is still slow, compare `time_starttransfer` with `time_total` to see whether the wait or the body is the cost.

### 10. Step 8: transfer, acknowledgements and teardown

The response body arrives as TCP segments, and the receiving kernel has to put them back in order, because packets can arrive shuffled. It reassembles them in the socket receive buffer. It sends **ACKs**, often one for every second segment, with delayed ACK timers. It also advertises its **window**, the amount of data it is ready to accept right now. Then `curl` reads the data with `recv`.

Loss triggers a fast retransmit after three duplicate ACKs, or through SACK. Otherwise a retransmission timeout fires. Either way, the congestion window collapses and then regrows. You can think of the window as TCP's cautious estimate of how much the road can carry, which it shrinks quickly after a scare and rebuilds slowly.

When both sides are done, TCP closes with **FIN/ACK** exchanges, or with **RST** on abort. The side that closes first keeps the connection in **TIME_WAIT** for about 60 seconds on Linux. That delay stops late packets from corrupting a new connection that reuses the same 5-tuple. It is a little like keeping a closed file on your desk for a minute in case a late letter about it arrives.

Thousands of short connections can exhaust ephemeral ports or fill the table with `TIME_WAIT` entries. Chapter 2.6 covers this, and chapter 1.22 covers the tuning.

If your service opens thousands of short connections, watch the `TIME_WAIT` count before you scale it up.

### 11. Timing: reading `curl -w`

![curl timing and the symptom-to-layer map](/img/linux-prelims/60e-curl-timing-layer-map.jpg)

*Figure: Reading curl -w timings and mapping symptoms to layers.*

A single total time hides where the wait happened. Imagine telling a doctor only "I felt unwell for a while". A slow request is only useful to you once you know which phase was slow, and `curl -w` splits the request into phases.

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

All values count from the start, so each phase is a difference between two of them. DNS is namelookup. TCP is connect minus namelookup. TLS is appconnect minus connect. The request, server time and first byte together are starttransfer minus pretransfer. The transfer is total minus starttransfer.

Let us work one example with the numbers from exercise 5. Suppose `time_namelookup` is 0.012 s and `time_connect` is 0.032 s. DNS takes 0.012 s, because the clock started at zero. TCP takes 0.032 minus 0.012, which is 0.020 s, because the connect number already includes the time DNS took. Every other phase follows the same pattern of taking one number and subtracting the one before it.

Then read each phase against its likely cause. A large DNS phase points to the resolver or a search-domain explosion. A large TCP phase points to distance, loss (a SYN retransmit adds 1 s) or an overloaded accept queue. A large TLS phase points to distance, the certificate chain or CPU load. A large TTFB points to the server, the application or the backend. A large transfer points to bandwidth, loss, window limits or response size.

Start with the largest phase, since that is where the time went.

### 12. A map from symptom to layer

When `curl` fails, the message and the exit code point to a layer. You now know every layer in the trip, so you can use the table below as a lookup. Match your symptom to a row and start with the layer that row names.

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

The method is in chapter 2.30. You can test each layer from the bottom up: link, address, route, ARP, ping the gateway, ping the destination, DNS, TCP port, TLS and HTTP. Or you can bisect from the middle. Ask whether you can reach the gateway, then whether you can reach an IP on the Internet, then whether you can resolve names. Bisecting is like finding a break in a long string of lights by testing the middle bulb first.

Either way, start with the layer that the message points to, and test one layer at a time.

### 15. Common mistakes

Most network debugging goes wrong in the same few ways, and nearly all of them come from losing the picture of the path. The first is treating "the network" as one thing. It is a path with layers, and each layer fails in its own way. Another is forgetting DNS when the network feels slow, including `search`/`ndots` and IPv6 AAAA.

If you think the destination MAC belongs to the final server, you will be confused, because MAC addresses change at every hop. Forgetting that NAT hides your address leads to the same confusion. Testing with `ping` alone is another trap. ICMP may be filtered, and `ping` says nothing about TCP ports, TLS or HTTP. A reply to `ping` is real evidence, but only about ICMP.

Using the IP in place of the name for HTTPS surprises people with certificate errors, and so does omitting SNI. Ignoring MTU and ICMP filtering breaks large transfers. Reading `time_total` without the phase breakdown hides the cause.

Assuming that the client's problem is the server's problem ignores proxy variables, split DNS and different routes from different hosts. In AI clusters, the classic mistake is assuming RDMA traffic is visible to `tcpdump`, `iptables` or `ss`. It is not, so use RDMA tools and NIC counters instead.

Check the client side first, including its proxy settings and DNS view. It is the cheapest place to look, and it is surprisingly often where the answer is.

### 16. Interview angles

Interviewers use these questions to check whether you can narrate the path step by step, with a command for each step. A calm walk through the trip, in order, impresses more than a list of memorised facts.

- "Walk me through what happens when you run `curl https://example.com`." Follow the sections of this chapter in order, and name a command for each step.
- "How does a packet get from your laptop to a server in another continent? What changes at each hop?" The MAC address and the TTL change at every hop. The IP address stays constant, except where NAT changes it at the edge.
- "Difference between 'connection refused' and 'timed out'?" A refusal is an RST that comes back at once. A timeout is silence.
- "How would you debug 'works from my machine, not from the pod'?" Check the resolver, the route, NAT, policy and the proxy.
- "What is a three-way handshake and why? What are SYN cookies?"
- "What does the TLS handshake do? How does the client know it is talking to the right server?"
- "Where does TCP end up in AI training traffic, and where does it not?"
- "A download is fast for small files and stalls for large ones. Why?" Look at MTU and PMTUD first, then at the window and loss.

### Checkpoint questions (20)

<details>
<summary>1. Which C library function resolves a hostname in Linux, and how do `/etc/nsswitch.conf`, `/etc/hosts`, and `/etc/resolv.conf` interact?</summary>

When your program needs a name, it calls `getaddrinfo()`. That function reads the `hosts:` line in `/etc/nsswitch.conf`, which is typically `files resolve dns` or `files dns`. Because of `files`, it checks `/etc/hosts` first. If that does not answer, it asks the local stub resolver, `systemd-resolved` at `127.0.0.53`, or the DNS nameservers listed in `/etc/resolv.conf`.
</details>

<details>
<summary>2. Why do modern resolvers query both `A` and `AAAA` records in parallel, and what is \"Happy Eyeballs\" (RFC 6724 / RFC 8305)?</summary>

Resolvers ask for both IPv4 (`A`) and IPv6 (`AAAA`) records, so dual-stack clients can prefer IPv6. Happy Eyeballs starts an IPv6 connection first. If it has not completed within a few tens of milliseconds, the client starts an IPv4 attempt in parallel. A broken IPv6 path therefore cannot cause a multi-second hang.
</details>

<details>
<summary>3. What do `search` domains and `ndots` in `/etc/resolv.conf` do, and why does `ndots:5` in Kubernetes matter?</summary>

A hostname with fewer dots than `ndots` is first queried with each `search` suffix appended. The default is `1` on Linux, and Kubernetes Pods use `5`. For example, `api.openai.com` has `2` dots in Kubernetes, which is less than `5`. So the resolver first tries `api.openai.com.<ns>.svc.cluster.local`, then `api.openai.com.svc.cluster.local`, then `api.openai.com.cluster.local`, with both `A` and `AAAA` queries for each. Only after those does it query `api.openai.com.` as an absolute name.
</details>

<details>
<summary>4. What does `ip route get 93.184.216.34` show, and how does the Linux kernel choose between multiple matching routes?</summary>

If you run `ip route get`, the kernel's Forwarding Information Base (FIB) gives the answer. It prints the route, the next-hop gateway (`via 10.0.0.1`), the outgoing interface (`dev ens4`) and the source IP (`src 10.0.0.15`) that the kernel will use. When several routes match, the kernel picks the longest matching prefix. A `/24` beats a `/16`, and a `/16` beats the default `0.0.0.0/0`. Ties are broken by route `metric`.
</details>

<details>
<summary>5. How is a TCP connection uniquely identified in the kernel, and where does the client's source port come from?</summary>

A TCP connection is identified by its **5-tuple**: the protocol (TCP), the source IP, the source port, the destination IP and the destination port. When an unbound client socket calls `connect()`, the kernel picks an unused **ephemeral port** from `net.ipv4.ip_local_port_range`. The default range is `32768` to `60999`.
</details>

<details>
<summary>6. How do ARP (IPv4) and NDP (IPv6) resolve the next hop's MAC address, and where does Linux cache the result?</summary>

In IPv4, your host broadcasts an **ARP Request** to `ff:ff:ff:ff:ff:ff`, asking "Who has 10.0.0.1? Tell 10.0.0.15." The owner replies unicast with its 6-byte MAC address. In IPv6, **NDP**, the Neighbor Discovery Protocol, uses ICMPv6 Neighbor Solicitation and Advertisement messages sent to a solicited-node multicast address. Both methods fill the kernel **neighbour table**. You can read it with `ip neigh show`, which shows states such as `REACHABLE`, `STALE`, `DELAY`, `PROBE` and `FAILED`.
</details>

<details>
<summary>7. When a host at `10.0.0.15/24` sends a packet to `93.184.216.34` via gateway `10.0.0.1`, what MAC address is in the Ethernet frame's Destination MAC field?</summary>

The frame carries the default gateway's MAC address, the one for `10.0.0.1`. It never carries the remote server's MAC address. Ethernet works only on the local link, so you can think of the frame as addressed to your local router.
</details>

<details>
<summary>8. Name the fields of an Ethernet II frame and the Protocol Data Units (`PDU`s) at each layer of the TCP/IP stack (Networking and Kubernetes, chapter 1).</summary>

From top to bottom, the PDUs are: application **Data**, transport **Segment** for TCP or **Datagram** for UDP, network **Packet** for IP, link **Frame** for Ethernet, and physical **Bits**. An Ethernet II frame has an `8`-byte Preamble + SFD, a `6`-byte Destination MAC, a `6`-byte Source MAC, a `2`-byte EtherType (`0x0800` for IPv4, `0x86DD` for IPv6, `0x0806` for ARP), a `46–1500`-byte payload and a `4`-byte `FCS` (CRC-32).
</details>

<details>
<summary>9. As a packet traverses 12 routers across the Internet (without NAT), what changes in the headers at each hop and what stays constant?</summary>

For example, as your packet crosses each router, the outer Ethernet source and destination MAC addresses are replaced with the MACs for the next link. The IP header's `TTL` (IPv4) or `Hop Limit` (IPv6) drops by `1`, and the IPv4 header checksum is recomputed. The source IP, the destination IP, the TCP ports and the payload stay the same. The exception is a NAT gateway, which rewrites the source IP and port at a private-network boundary.
</details>

<details>
<summary>10. How does a Layer 2 switch decide where to forward an Ethernet frame compared to a Layer 3 router?</summary>

A Layer 2 switch reads the source MAC of each incoming frame to learn which port that MAC lives on, and it stores this in its MAC address table. It forwards the frame out the one port that matches the destination MAC. If the destination MAC is unknown or is broadcast (`ff:ff:ff:ff:ff:ff`), it **floods** the frame out all ports in the VLAN. A Layer 3 router works differently. It ends the Ethernet frame and looks up the destination IP in its routing table, the FIB. It decrements `TTL` and wraps the packet in a new Ethernet frame for the next hop.
</details>

<details>
<summary>11. Trace the TCP three-way handshake (`SYN`, `SYN-ACK`, `ACK`) and the options negotiated during `SYN`.</summary>

The client sends a `SYN` with its initial sequence number, `ISN`, and TCP options: **MSS**, typically `MTU - 40 = 1460` bytes; a window scale factor; SACK permitted; and timestamps. The server answers with a `SYN-ACK` that carries its own `ISN`, `ACK = client_ISN + 1`, and the options it agrees to. The client then sends an `ACK` with `server_ISN + 1`. Both sockets are now `ESTABLISHED`.
</details>

<details>
<summary>12. At the packet level, what is the difference between `Connection refused` and `Connection timed out`?</summary>

When you see `Connection refused`, the answer came back in about one round trip, 1 RTT. The packet reached the host, found no listener on that port, and got a TCP **`RST`** (Reset) in return. A firewall that sends REJECT produces the same fast refusal. `Connection timed out` takes several seconds, because the client retries the `SYN` at `1 s`, `2 s`, `4 s` and so on. A firewall `DROP` or a blackholed route never answers, so every retry goes unanswered.
</details>

<details>
<summary>13. What happens during a TLS 1.3 handshake (`ClientHello` -> `ServerHello`), and what roles do `SNI` and `ALPN` play?</summary>

In TLS 1.3, the handshake completes in 1 RTT. The client's `ClientHello` carries its cipher suites, an ephemeral Diffie-Hellman key share, **`SNI`** and **`ALPN`**. `SNI`, which stands for Server Name Indication, names `example.com`, so a multi-tenant server or load balancer can select the right X.509 certificate. `ALPN`, Application-Layer Protocol Negotiation, offers `h2` and `http/1.1`. The server answers with `ServerHello`, its key share, its certificate chain, a `CertificateVerify` signature and `Finished`. The client checks the chain against `/etc/ssl/certs` and the hostname against the SANs before it sends encrypted HTTP data.
</details>

<details>
<summary>14. Compare HTTP/1.1, HTTP/2, and HTTP/3 (QUIC) at the transport layer.</summary>

With HTTP/1.1, you send text requests one after another over TCP, and connections are reused with keep-alive. HTTP/2 multiplexes several binary request and response streams over one TCP and TLS connection, with HPACK header compression. The catch is that one lost TCP packet stalls all of them. That is TCP head-of-line blocking. HTTP/3 runs over QUIC, on UDP port `443`, with TLS 1.3 built in. Each stream recovers from loss on its own, so there is no head-of-line blocking, and setup takes 1-RTT or 0-RTT.
</details>

<details>
<summary>15. Given cumulative `curl -w` timings (`time_namelookup`, `time_connect`, `time_appconnect`, `time_pretransfer`, `time_starttransfer`, `time_total`), how do you calculate the time spent in each phase?</summary>

All `curl -w` timestamps count from `t = 0`, so each phase is a difference between two of them. DNS lookup is `time_namelookup`. The TCP handshake, which takes 1 RTT, is `time_connect - time_namelookup`. The TLS handshake, which takes 1–2 RTTs, is `time_appconnect - time_connect`. Server processing and the first-byte RTT are `time_starttransfer - time_pretransfer`. The response body download is `time_total - time_starttransfer`.
</details>

<details>
<summary>16. Why does TCP keep a closed connection in `TIME_WAIT` for ~60 seconds, and which side enters `TIME_WAIT`?</summary>

The side that starts the close, and so sends the first `FIN`, enters `TIME_WAIT`. It stays there for about 60 seconds after it sends the final `ACK`. That stops delayed duplicate packets from the old connection from reaching a new connection that reuses the same 5-tuple. It also lets the peer receive a retransmitted `ACK` if the final `ACK` was lost.
</details>

<details>
<summary>17. How does `traceroute` (or `mtr`) discover every router along a path, and how does Path MTU Discovery (`PMTUD`) work?</summary>

`traceroute` sends probes with `TTL = 1`, then `TTL = 2`, then `TTL = 3`, and so on. Each router that decrements the TTL to `0` drops the packet and replies with an ICMP **Time Exceeded** message from its own IP. PMTUD sets the **Don't Fragment (`DF`)** bit on IPv4 packets. If a link on the path has a smaller MTU, such as an overlay tunnel at `1450` bytes, the router drops the oversized packet. It returns ICMP **Fragmentation Needed**, or IPv6 **Packet Too Big**, with the next-hop MTU, so the sender lowers its TCP segment size. `ping -M do -s 1472` tests a 1500-byte path.
</details>

<details>
<summary>18. Map `curl` exit codes `6`, `7`, `22`, `28`, `35`, and `60` to their exact failure layers.</summary>

- `6` is a DNS resolution failure, shown as `Could not resolve host`.
- `7` is an L3/L4 connect failure, shown as `Connection refused`, `No route to host` or `Network is unreachable`.
- `22` is an HTTP 4xx or 5xx error, which appears when `-f` or `--fail` is passed.
- `28` is an operation timeout, from a dropped SYN or a read timeout.
- `35` is an SSL/TLS handshake error, such as a wrong version, a non-TLS server on a TLS port or a middlebox reset.
- `60` is an X.509 PKI verification failure, such as an expired certificate, an untrusted CA, a wrong hostname SAN or a skewed system clock.
</details>

<details>
<summary>19. How does distributed training traffic (`torchrun` rendezvous vs. `NCCL` RDMA collectives) use—and bypass—this packet journey?</summary>

Job rendezvous uses the standard Linux TCP/IP journey: `getaddrinfo`, the routing table, ARP, `qdisc` and TCP sockets. That covers the `torchrun` `c10d` store, the MPI launch and NCCL's ring and tree setup. After initialization, the bulk gradient and activation collectives, such as `AllReduce` and `AllGather`, use RDMA verbs over InfiniBand or RoCEv2. That path bypasses the kernel. `libnccl` and `libmlx5` post Work Queue Elements straight to the NIC hardware. The NIC DMAs tensors out of GPU `HBM` through GPUDirect RDMA, and it segments and acknowledges packets in its own silicon. That traffic is completely invisible to `tcpdump`, `ss` and `iptables`.
</details>

<details>
<summary>20. What extra hops are added to a `curl` request when it originates inside a Kubernetes Pod?</summary>

First, DNS queries go to CoreDNS, which expands names with `ndots:5` and the search domains. Second, if the target is a Kubernetes `Service` VIP (`ClusterIP`), `kube-proxy` (`iptables` or `IPVS`) or Cilium eBPF rewrites the destination IP, through DNAT, to a backing Pod endpoint IP. Third, the packet crosses a `veth` pair out of the container's network namespace into the host bridge or CNI router, and it may be encapsulated in VXLAN or Geneve. Last, NetworkPolicy filters ingress and egress before the packet leaves the node's physical NIC.
</details>

## 2.2 How networks work: layers, encapsulation, the TCP/IP model

### 1. Two ways to build a network

![Circuit vs packet switching and the four jobs of a protocol](/img/linux-prelims/61a-two-ways-protocol-jobs.jpg)

*Figure: Two ways to build a network and what every protocol must do.*

Suppose you need to send a file to a server on the other side of the country. The network has to decide how to carry your bytes, and that decision shapes everything else in this chapter. Compare two ways of moving a crowd of people across a city. You could book a whole train for them, which nobody else may use, or you could let everyone take buses that share the same roads. There are two basic designs in networks as well. One reserves a path before any data moves. The other chops the data into pieces and lets those pieces share the wires.

#### Packet switching

In a **packet-switched** network, the data is cut into packets. Each packet carries a header with at least the destination, like a letter with an address on the envelope. Every device on the path reads that header, looks up the destination in a forwarding table, and sends the packet out the chosen interface. This is hop-by-hop forwarding: each device decides for each packet on its own, and none of them needs to know the whole route. Packets from many sources interleave on the same link, which is called statistical multiplexing. Bandwidth is used only when there is data to send.

Packet switching has real advantages. Links are used efficiently, because a silent sender uses nothing. If a link fails, devices forward around it as soon as their tables change, without asking a controller. Endpoints stay simple, and the network can grow piece by piece. The costs are different. Every device must parse headers and do a table lookup, which early hardware found expensive and modern chips do in silicon. And nothing guarantees bandwidth, delay or order. Your letter may arrive after the one you posted later.

What happens when more traffic arrives than a link can send? Think of a motorway slip road at rush hour. Cars queue, and when the queue is full, the next car is turned away. In a network, queues build up and packets are dropped. Flow control and congestion control must then be added on top. TCP, from 1974 onwards, supplies them.

The Internet is packet switched, but the older design left legacies. Virtual circuits and label switching came back as MPLS. Reserved bandwidth and QoS still serve real-time traffic. Centralised control planes, known as SDN, are returning in hyperscale fabrics. Lossless Ethernet for RDMA is another legacy: priority flow control creates circuit-style "no drop" behaviour inside a packet network, and that brings its own risks. Chapter 2.19 covers them.

#### Flow control and congestion

Circuit-switched networks cannot oversubscribe a circuit, because the slots are pre-allocated, so flow control is built in. Packet networks need it explicitly, and there are two places it can live. TCP, from the work of Cerf and Kahn in 1973/74, provides end-to-end flow control, so the sender does not overrun the receiver. It also provides congestion control, so the sender does not overrun the network. Link-level flow control exists too, between two neighbouring devices. Ethernet has PAUSE frames, PFC works per priority, and InfiniBand uses credit-based flow control. How these interact with end-to-end control is a central topic in AI fabrics.

When you read about a network, first ask whether it reserves a path or shares one. That choice sets how the network handles congestion, and it explains why the same traffic can feel perfectly smooth on one network and stuttery on another.

### 2. The four jobs of a protocol

When a transfer stalls or a connection breaks, you need to know what each protocol in the path is supposed to do. Every protocol that carries data does some combination of four things. Once you know the four, you can ask the same questions about any protocol, including ones you have never seen before. Read the four jobs slowly, because the rest of the chapter keeps coming back to them.

1. Transport moves bits from one place to another. It also translates between data formats and addresses the endpoints.
2. Multiplexing keeps data from different senders, applications or flows separate on a shared medium or connection. It demultiplexes them again at the other end.
3. Error control detects damaged or lost data, using CRC or checksums. It can correct errors with FEC, or retransmit lost data with ARQ.
4. Flow control matches the sender's rate to what the receiver and the network can absorb. It uses windows, credits, pause frames or rate control to do this.

These four group naturally into two pairs: transport with multiplexing, and error control with flow control. The first pair is about getting data to the right place and keeping conversations apart. The second pair is about getting it there intact and at a sensible speed. The table below shows how common protocols handle each job.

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

Read the table with one question in mind. The most reliable way to learn a protocol is to ask which of the four jobs it does, and at what scope. Scope means one link or the whole path, end to end. Ethernet's jobs apply on one link. IP's job applies across many links. TCP's apply end to end. A courier analogy fits: the local driver is responsible for one leg, the dispatcher for the whole route, and the sender and recipient for making sure the goods arrive complete.

This same pattern, the same four functions repeated at different scopes, is the insight of the Recursive InterNetwork Architecture (RINA) model. When you meet a new protocol, list its four jobs and their scope before you read its header format. You will find that a header format becomes much easier to read once you know what jobs its fields exist to do.

### 3. Layered models

![Layered models and encapsulation](/img/linux-prelims/61b-layered-models-encapsulation.jpg)

*Figure: OSI and TCP/IP layers, and how headers wrap and unwrap.*

A web page loads slowly, and you need to know which part of the stack to blame. A protocol stack model gives you the map. It groups protocols by purpose and shows how the pieces fit together. Each layer talks to the layer above and below it through a well-defined interface. For example, the socket API sits between the application and the transport. Each layer also talks to its peer layer on the other machine, using a protocol. So every message has two directions of conversation at once, one up and down inside a machine, and one across to the matching layer on the far machine.

#### The DoD / TCP/IP model (4 layers)

The DoD model was developed in the 1960s to 1980s under DARPA sponsorship. It was not built to survive nuclear war. Its goal was much more practical. It aimed to let incompatible computers at universities and labs communicate. The model split the problem into four layers: link for frames on one network, internet for datagrams across networks, transport for end-to-end conversations, and application for user-visible protocols.

Its key feature is that many protocols can exist at each layer. There are several link types, TCP and UDP, and thousands of applications. Everything is connected through one protocol in the middle, IP. That is why you can plug a laptop into Wi-Fi at home and a cable at work and run the same programs. Earlier seven-layer variants of the DoD model, which added utility, network and internetwork layers, were dropped.

On a Linux host, the practical question is where each layer lives. Start by checking whether the problem sits in the kernel or in user space. Application code runs in user space: curl, nginx and PyTorch are examples. The transport layer and everything below it live in the kernel, so a packet you cannot find in an application log may still be visible one floor down. There are exceptions, including user-space networking such as DPDK, XDP in the driver, QUIC in user space, and RDMA verbs that bypass the kernel stack.

#### The OSI model (7 layers)

ISO proposed the OSI model in 1977 as an alternative to the DoD stack. It tried to blend circuit-oriented and packet-oriented thinking, and telecom and database interests drove it. The full OSI protocol suite never won. Its specifications were slow, complex and sold in paper form to members, while the TCP/IP specifications and implementations were free. When two designs are both reasonable, the one that people can download and try tends to win.

The model itself became the universal teaching and troubleshooting vocabulary, even though the protocols did not. It also made lasting contributions: strict modularity, well-defined interfaces, and the idea that intermediate systems such as routers and switches are part of the architecture. Several OSI-era protocols survive. The most notable is IS-IS, which stands for Intermediate System to Intermediate System. It is a routing protocol widely used in data centres and ISP backbones, and chapter 2.14 covers it.

In practice, people use the layers as shorthand, and you will hear the numbers in every network conversation. L1 means cables, optics, signal, and link up or down. L2 means Ethernet, MAC addresses, VLANs and switching, and ARP lives between layers 2 and 3. L3 means IP and routing. L4 means TCP and UDP, ports, load balancers and firewalls. L7 means HTTP and application-aware proxies. Layers 5 and 6 rarely matter in practice, although TLS is often described at L6 or as "L4.5". A good habit is to translate the shorthand when you hear it. "An L2 problem" means "something about frames and MAC addresses on one network".

Many protocols straddle layers, so do not expect a clean fit. Ethernet is L1+L2. TCP covers parts of L4 and L5. TLS is called Transport Layer Security, yet it sits above TCP. BGP runs over TCP, which is an application protocol, but it provides the L3 forwarding information. IPsec is arguably L3 or L4. VXLAN is L2 over L3 over UDP, and MPLS is "L2.5". If that sounds untidy, it is. The model is a tool, and real protocols were never obliged to follow it.

Do not spend too long on classification quarrels. Use the model to **ask the right questions**.

#### Comparison

| TCP/IP (4) | OSI (7) | Typical protocols and devices | PDU name |
|---|---|---|---|
| Application | 7, 6, 5 | HTTP, DNS, SSH, TLS, gRPC, NFS | Message / data |
| Transport | 4 | TCP, UDP, QUIC (over UDP), SCTP | Segment (TCP) / datagram (UDP) |
| Internet | 3 | IPv4, IPv6, ICMP; routers, L3 switches | Packet |
| Link | 2, 1 | Ethernet, Wi-Fi, PPP; switches, NICs, cables | Frame / bits |

Read the table from left to right. Each TCP/IP layer maps to one or more OSI layers, and the last column names the unit of data at that layer. When you see a unit name in a capture, this table tells you which layer it belongs to. For instance, if someone says "the frame was dropped", you now know they are talking about the link layer, not about TCP.

#### Packets, headers and payloads

Data crosses a network in small chunks called packets. Each packet has two parts: a header and a payload. The header holds identifying facts, such as the source and destination hosts and the basic protocol. The payload is the real application data, such as an HTML page or an image. Think of a postcard: the header is the address side, and the payload is the message.

A host can send, receive and process packets in any order, which lets several hosts talk at once. A host sending to two others can alternate between them packet by packet. Small pieces also make errors easier to detect and fix, because only a damaged piece needs to be sent again, not the whole file. The operating system does this splitting for you, but knowing the role of packets helps when you read the lower layers.

#### Where the layers blur

Layers do not always stay in neat order. For speed, some devices look at transport and internet data together, even though they once handled only the physical layer. The names can mislead too. TLS stands for Transport Layer Security, but it lives in the application layer, one level higher. Do not worry about these details while you learn the basics.

In Linux, the kernel mostly handles the transport layer and everything below it. A few exceptions send packets into user space for processing.

#### Connection-oriented and connectionless

A connection-oriented service sets up state before it sends data. Often it also reserves resources and a path. It is like a phone call, where you dial, wait for an answer and then talk. After that, data flows with little overhead for each packet. TCP at the edge works this way, and so do ATM, MPLS LSPs, InfiniBand queue pairs and RDMA reliable connections.

A connectionless service carries everything needed to deliver each unit inside the unit itself. It is like posting letters, where each envelope carries the full address and nobody sets up anything first. IP datagrams, UDP and Ethernet frames are examples.

The Internet mixes the two. It is connectionless in the core and connection-oriented at the edges. Think about what happens when a link fails. State in the middle, as in a circuit, makes recovery expensive, because every device holding state for the broken path must be told. State at the edges and datagrams in the core let the network route around the failure without touching the endpoints' connections. This is the end-to-end principle: put intelligence in the endpoints and keep the core simple.

QoS and flow control are often layered on top as connection-like state. That can create mismatches with a connectionless forwarding plane when paths change. When you design a path, decide where the state lives: in the endpoints, or in the middle of the network.

### 4. Encapsulation and decapsulation

Think about one HTTP request leaving your laptop. The request text is not sent as it is. Picture writing a letter, putting it in an envelope, putting that envelope in a courier bag and putting the bag in a van. Each layer adds its own header on the way down. When an application sends data, each layer wraps what it receives from above in its own header, and sometimes a trailer. It then passes the larger unit down. This is encapsulation. On the receiving side, each layer strips its header and hands the payload up. That reverse step is decapsulation, like unpacking the van, then the bag, then the envelope.

The headers are small, but they add up, and you will use these numbers constantly. A typical Ethernet header is 14 B, and an 802.1Q VLAN tag adds 4 B more. The FCS adds 4 B at the end of the frame. An IPv4 header is 20 B, while an IPv6 header is 40 B. A TCP header is 20 B, and it can grow to 60 B with options. Timestamps add 12 B of that. A UDP header is 8 B.

On the wire, the preamble and SFD add 8 B, and the inter-frame gap adds 12 B. Together that is 20 B of fixed overhead for every frame. These two are not part of the frame you see in a capture, but the wire still has to spend time on them.

#### Demultiplexing: how the right code gets the bytes

A frame arrives at the NIC. How does it end up in the right process? The network card does not know which program wants it, and neither does the cable. Each layer includes a field that tells the receiver which protocol should get the payload, a bit like the department name on an internal mail label. Three fields do this job.

- The Ethernet EtherType is a 16-bit field. Its values include `0x0800` for IPv4, `0x86DD` for IPv6, `0x0806` for ARP, `0x8100` for a VLAN tag (802.1Q), `0x88A8` for QinQ, `0x8847` and `0x8848` for MPLS, `0x8915` for RoCE v1, `0x8808` for MAC control, which carries PAUSE and PFC, and `0x88CC` for LLDP.
- The IP protocol field, also called the next header, is 8 bits wide. Its values are 1 for ICMP, 6 for TCP, 17 for UDP, 41 for IPv6 in IPv4, 47 for GRE, 50 for ESP, which IPsec uses, 58 for ICMPv6, 89 for OSPF and 132 for SCTP.
- The UDP and TCP port numbers are 16 bits each. They identify the endpoint application. Ports below 1024 are well-known ports. Among them, 22 is SSH, 53 is DNS, 80 and 443 are HTTP and HTTPS, and 4791 is RoCE v2. Registered ports run from 1024 to 49151, and ephemeral ports sit above that.

Each key picks the next handler, so follow one frame from the bottom up. Ethernet reads EtherType `0x0800` and hands the frame to IPv4. IPv4 reads protocol 6 and hands the packet to TCP. TCP reads destination port 443 and passes the segment to the socket bound to that port, or to the connection's 5-tuple. The socket then delivers the data to the process. Three small numbers, read one after another, carry the data from a wire to a program.

If a key matches no handler, the packet is dropped. Or the sender gets an error back, such as an ICMP protocol or port unreachable message, or a TCP RST. So a refused connection is not a mystery. It is the kernel saying that the last key pointed at nobody.

#### MTU, MSS and tunnels

The MTU, or maximum transmission unit, is the largest IP packet a link can carry. It is 1500 on standard Ethernet, commonly 9000 on storage and AI fabrics, and 1460 on some cloud networks. The MSS is the largest TCP payload per segment. It is announced in SYN options, and for IPv4 it equals the MTU minus 40 bytes. In plain words, the MTU is the size of the pipe and the MSS is how much cargo TCP loads so it fits through.

Tunnels and overlays add outer headers, and each one shrinks what the inner packets can carry. This is like putting a parcel inside a second, slightly larger parcel for a leg of the trip. VXLAN adds 50 bytes, made up of an outer Ethernet header of 14, an IP header of 20, a UDP header of 8 and a VXLAN header of 8. GRE adds 24 bytes over IPv4. IPsec ESP adds 50 to 70 bytes or more, and WireGuard adds 60. Kubernetes overlays and VPNs therefore reduce the effective MTU of the inner traffic.

If the inner packets are not reduced, or the MSS is not clamped, large packets exceed the path MTU. They are then either fragmented, which is slow, or dropped with an ICMP "fragmentation needed" message. If that ICMP is filtered, connections hang on large transfers. That failure is called a black hole. Small requests work and large ones vanish, which is exactly the kind of symptom that wastes a day. Always verify the end-to-end MTU in AI clusters. A single link at 1500 in a 9000 fabric cripples throughput or breaks RoCE.

Before you deploy an overlay, measure the end-to-end MTU across it.

### 7. Where the layers live: Linux and AI fabrics

![Where layers live on Linux and AI fabrics, and labelling a capture](/img/linux-prelims/61c-layers-live-capture.jpg)

*Figure: Where each layer lives in Linux and AI fabrics, and how to label a capture.*

Suppose a packet from your training job disappears somewhere between an application and the NIC. You need to know which layer to inspect first, and in what order the packet passes through the software that handles it. The Linux stack and the AI fabric tables below show where each layer lives.

#### The Linux stack

The unit of data inside the kernel is the `sk_buff`, or socket buffer. It is a descriptor with pointers into the packet data and metadata, such as headers, device, timestamps and checksum state. Layers add and remove headers by moving pointers, which is cheap, instead of copying the bytes. It is like sliding a stack of papers into a different folder instead of retyping each page.

Many software constructs map onto the layer model, and it helps to attach a layer number to the names you already know. `lo`, `eth0` and `ens4` are L2 devices. A bridge is a software switch at L2, and a bond or team does link aggregation at L2. A VLAN subinterface follows 802.1Q at L2, and a veth is a virtual cable between namespaces. VXLAN, GRE and Geneve devices are L2/L3 overlays, and WireGuard is an L3 tunnel.

Routing tables and rules work at L3. Netfilter, nftables and conntrack handle L3 and L4 filtering and NAT. Qdiscs handle egress queueing, and XDP runs programs at the earliest point in the driver.

Run these commands on a Linux host to see each layer at work. Each one reports on a different part of the stack, so note which layer each output belongs to.

```bash
ip -d link show                          # device types: bridge, bond, vlan, veth, vxlan, tun ...
ip -s link show dev eth0                 # RX/TX counters, errors, drops (L1/L2 health)
ss -s ; ss -tanp | head                  # sockets (L4) per state and process
nstat -az | egrep 'TcpRetrans|IpInDiscards|UdpInErrors'      # protocol counters
tc qdisc show ; tc -s qdisc show dev eth0                      # queueing discipline and drops
sudo nft list ruleset | head -50 ; sudo conntrack -L | head    # filtering and NAT state
sudo bpftool net list 2>/dev/null | head                       # XDP / tc eBPF programs
```

### 8. Reading a capture: labelling layers

Suppose a server's capture shows a SYN packet heading to port 443. You can read the frame one layer at a time, and each layer tells you what the next one is, like opening a set of nested boxes. The frame below is illustrative. It is decoded by `tcpdump -nn -e -v`.

```text
12:00:01.123456 52:54:00:12:34:56 > 52:54:00:ab:cd:ef, ethertype IPv4 (0x0800), length 74:
    10.0.0.15.51234 > 93.184.216.34.443: Flags [S], seq 1, win 64240, options [mss 1460,sackOK,TS val 1 ecr 0,nop,wscale 7], length 0
    (tos 0x0, ttl 64, id 12345, offset 0, flags [DF], proto TCP (6), length 60)
```

Start at L2. The source MAC is 52:54:00:12:34:56, and the destination MAC is 52:54:00:ab:cd:ef. The EtherType 0x0800 says the next header is IPv4. The frame length of 74 is 14 for Ethernet plus 60 for IP.

At L3, the source is 10.0.0.15 and the destination is 93.184.216.34. The TTL is 64, and the DF flag is set. Protocol 6 says the next header is TCP. The IP total length of 60 is 20 for the IP header plus 40 for TCP with its options.

At L4, the TCP source port is 51234, an ephemeral port, and the destination port is 443. The S flag means SYN. The options are MSS 1460, SACK, timestamps and window scale 7. The payload length is 0, so this is the first packet of the handshake.

The same frame in Wireshark expands each header's fields as a tree. The OSI and TCP/IP models are the table of contents for that tree. When you open a capture, label each layer before you read the flags. It is a good discipline, because most confusion in captures comes from mixing up which header a field belongs to.

### 10. Common mistakes

Watch for these habits, because you will meet each one on a real cluster. Each one leads to a wrong conclusion about where a problem lives, and each one can cost you real debugging time. They look harmless until the day they cost you an afternoon.

- Treating the OSI numbers as strict facts, and arguing about where a protocol belongs. Ask what it does and at what scope instead.
- Forgetting overhead. Assuming 100 Gb/s of line rate equals 100 Gb/s of application throughput, and ignoring per-packet limits for small messages.
- Ignoring MTU in tunnels, VPNs, overlays and clouds.
- Confusing hop-by-hop identifiers, such as MAC, with end-to-end identifiers, such as IP, and with application identifiers, such as port.
- Assuming a lossless fabric behaves like a normal Ethernet network. PFC deadlocks, head-of-line blocking and pause storms can all result from that assumption.
- Believing that TCP/IP tools see all traffic on a host. RDMA, DPDK, XDP-redirected traffic and offloaded flows bypass them.
- Adding just one more overlay or special case without counting its state and interaction surfaces.

If a transfer is slower than expected, check the MTU and the per-packet overhead first.

### 11. Interview angles

These are questions an interviewer may ask. Answer each one in your own words, and name the layer every answer lives at. If you can say the layer out loud each time, you will sound like someone who has debugged real networks.

- "Explain the OSI model and where TCP, IP, Ethernet, VXLAN and TLS fit." Include the caveats.
- "What does encapsulation mean? What is the overhead of VXLAN? What happens to MTU?"
- "Circuit versus packet switching: why did packet switching win, and where does circuit-like behaviour reappear?" Mention MPLS and lossless RDMA fabrics.
- "What is the difference between the control plane and the data plane? What happens when the control plane fails?"
- "How does a frame find the right process on a server?" Walk through EtherType, then the IP protocol, then the port, then the socket.
- "Why can't I see RDMA traffic with tcpdump?"
- "What is the hourglass model and why did the Internet scale?"
- "Where does NCCL traffic live in these layers when it uses InfiniBand versus sockets?"

### Checkpoint questions (20)

<details>
<summary>1. What is the fundamental difference between circuit switching and packet switching?</summary>

In circuit switching, such as TDM telephony, a dedicated path with fixed bandwidth time slots is reserved end to end before any data flows. That guarantees bandwidth and jitter, but the reserved capacity is wasted whenever the sender is silent. If you have used a classic telephone call, you have seen this design at work. In packet switching, the data is sliced into self-describing packets. The packets share links through statistical multiplexing, and each one is forwarded independently, hop by hop.
</details>

<details>
<summary>2. Why did ATM's 53-byte fixed cells fail against variable-length Ethernet/IP, and which ATM ideas survived?</summary>

ATM used 53-byte cells, with a 5-byte header and a 48-byte payload, so that hardware switching would be deterministic. But slicing variable-length data into 48-byte chunks wasted bandwidth on headers and padding. That cost is known as the "cell tax". ATM's label switching evolved directly into MPLS. Its proof that in-network fragmentation hurts router performance led to IPv4 Path MTU Discovery, which uses the `DF` bit, and to the removal of router fragmentation in IPv6. When you size MTUs today, you are still living with both lessons.
</details>

<details>
<summary>3. What are the four functions of any data-carrying protocol, and how does the RINA model view them?</summary>

The four functions are transport, which moves bits and addresses endpoints; multiplexing, which separates multiple flows on a shared channel; error control, which uses CRC, checksums, FEC and ARQ retransmissions; and flow and congestion control, which match the sender's rate to what the receiver and the network can absorb. The RINA model, Recursive InterNetwork Architecture, observes that these four functions repeat at different scopes. Ethernet works across one link, IP across an internetwork, and TCP end to end between processes. When you meet a new protocol, you can ask the same four questions.
</details>

<details>
<summary>4. Compare the 4-layer TCP/IP (DoD) model and the 7-layer ISO OSI model, and name the PDU at each layer.</summary>

The 4-layer TCP/IP model has four layers. The application layer uses messages or data, and it covers OSI layers 7, 6 and 5. The transport layer uses segments for TCP and datagrams for UDP, and it maps to OSI layer 4. The internet layer uses packets and maps to OSI layer 3. The link layer uses frames at OSI layer 2 and bits at OSI layer 1.
</details>

<details>
<summary>5. Why did the TCP/IP protocol suite beat the ISO OSI protocol suite in practice, while the 7-layer OSI numbering survived?</summary>

The DARPA TCP/IP specifications were open and free, and they shipped as working C code inside BSD Unix. The ISO OSI specifications were slow and committee-driven, and they were sold as expensive paper documents. The 7-layer OSI numbering survived anyway. L1 is physical optics, L2 is Ethernet switching, L3 is IP routing, L4 is TCP and UDP load balancing, and L7 is HTTP proxies. The numbering separates physical from data link, and it gives a clear troubleshooting vocabulary.
</details>

<details>
<summary>6. Give four examples of protocols that blur or straddle strict OSI layer boundaries.</summary>

The first is ARP. It sits between L2 and L3, travels in Ethernet frames with EtherType `0x0806`, and resolves L3 IPv4 addresses to L2 MAC addresses. The second is MPLS, which sits at "L2.5" between Ethernet and IP. The third is BGP. It runs over TCP port 179, which is an L7 application socket, yet it builds the L3 IP routing table. The fourth is VXLAN. It encapsulates L2 Ethernet frames inside L4 UDP datagrams on port 4789, and those ride over L3 IP packets.
</details>

<details>
<summary>7. What is the difference between connection-oriented and connectionless protocols, and how does the End-to-End Principle combine them?</summary>

A connection-oriented protocol, such as TCP, MPLS LSPs or InfiniBand RC QPs, sets up state at the endpoints or along the path before data moves. A connectionless protocol, such as IP, UDP or Ethernet, routes each packet independently, using only its header. The End-to-End Principle combines the two. The Internet keeps the core connectionless with IP, so routers can route around link failures instantly without tearing down connections. Connection state and reliability sit at the endpoints, in TCP or in NIC RDMA engines. When you review a design, check where the connection state lives.
</details>

<details>
<summary>8. Calculate the on-wire goodput efficiency of a full-size TCP/IPv4 segment at `MTU = 1500` versus `MTU = 9000` (jumbo frames).</summary>

At `MTU = 1500`, the MSS is 1500 minus 20 bytes of IPv4 header minus 20 bytes of TCP header, which is 1460 bytes of payload. On the Ethernet wire, the frame takes 1500 bytes plus 14 for the Ethernet header, 4 for the FCS, 8 for the preamble and SFD, and 12 for the inter-frame gap. That totals 1538 byte times, so goodput is 1460 / 1538 = 94.9%. With 12-byte TCP timestamps, the payload is 1448 bytes, and goodput is 1448 / 1538 = 94.1%. At `MTU = 9000`, the MSS is 8960 over 9038 wire byte times, which gives 99.1% goodput.
</details>

<details>
<summary>9. What is the maximum packet rate (`Mpps`) of a `100 Gb/s` link and a `400 Gb/s` link when sending minimum 64-byte Ethernet frames?</summary>

A minimum 64-byte Ethernet frame has a 14-byte header, a 46-byte payload and a 4-byte FCS. Add the 8-byte preamble and SFD and the 12-byte inter-frame gap, and the frame occupies 84 byte times, or 672 bits, on the wire. For example, a 100 Gb/s link can carry at most 100e9 / 672, which is 148.8 million packets per second. A 400 Gb/s link can carry at most 595.2 Mpps.
</details>

<details>
<summary>10. State the exact demultiplexing keys at L2 (`EtherType`), L3 (`IP Protocol`), and L4 (`Port`) for IPv4, IPv6, ARP, VLAN, TCP, UDP, ICMP, HTTPS, and RoCE v2.</summary>

- **L2 `EtherType` (16-bit)**: `0x0800` is IPv4, `0x86DD` is IPv6, `0x0806` is ARP, `0x8100` is an 802.1Q VLAN tag, `0x8915` is RoCE v1, and `0x88CC` is LLDP.
- **L3 `Protocol` / `Next Header` (8-bit)**: `1` is ICMP, `6` is TCP, `17` is UDP, `47` is GRE, `50` is IPsec ESP, `58` is ICMPv6, and `89` is OSPF.
- **L4 `Port` (16-bit)**: `22` is SSH, `53` is DNS, `80` is HTTP, `443` is HTTPS and QUIC, and `4791` is RoCE v2.
</details>

<details>
<summary>11. How many bytes of header overhead does VXLAN add, and what happens if the inner container/VM MTU is not reduced?</summary>

VXLAN adds 50 bytes of outer headers. Those are 14 bytes of outer Ethernet, 20 bytes of outer IPv4, 8 bytes of UDP and 8 bytes of VXLAN header. With outer IPv6 the total is 70 bytes. On a 1500-MTU underlay, the inner virtual interface MTU must drop to 1450 bytes. If you leave it alone, full-size inner packets exceed the underlay MTU, and they are either fragmented or dropped. The other option is to raise the underlay to a jumbo 9000-byte MTU.
</details>

<details>
<summary>12. Distinguish the Data Plane, Control Plane, and Management Plane, and explain `RIB` versus `FIB`.</summary>

The data plane forwards packets at line rate, in switch ASICs or in kernel and NIC fast paths, using the FIB, or Forwarding Information Base. The control plane runs protocols such as OSPF, IS-IS, BGP, STP and ARP, or an InfiniBand Subnet Manager. It discovers the topology and fills the RIB, or Routing Information Base, with candidate routes. The best routes are then programmed into the FIB. The management plane, using SSH, NETCONF or gNMI, SNMP or Prometheus, configures and monitors the device. If you ever lose the control plane, ask what the data plane still does.
</details>

<details>
<summary>13. Name the three families of control-plane algorithms used to build loop-free forwarding paths.</summary>

The three families are distance vector, link state and path vector. Distance vector, used by RIP and EIGRP, has routers exchange distance vectors with immediate neighbours, hop by hop. Link state, used by OSPF and IS-IS, has routers flood link-state advertisements across an area, so every router runs Dijkstra's SPF algorithm on the same topology graph. Path vector, used by BGP, carries the explicit sequence of Autonomous Systems in the `AS_PATH`. That sequence detects loops and enforces policy.
</details>

<details>
<summary>14. What is the \"hourglass\" (wasp-waist) model of the Internet, and how do AI RDMA fabrics intentionally violate it?</summary>

The Internet hourglass has many application protocols at the top and many physical and link media at the bottom. It connects them through one narrow waist, which is IP. That lets new applications and new link technologies be deployed independently, without knowing each other's internals. AI RDMA fabrics, RoCE v2 and InfiniBand, cross layer boundaries on purpose. They couple the NIC's transport retry engine to L2 lossless flow control, such as PFC or credits, and to L3 ECN marking. The payoff is microsecond latency and zero host CPU overhead. That lets you reason about a fabric's latency without treating it as ordinary Ethernet.
</details>

<details>
<summary>15. Explain Russ White's **State / Optimization / Surface (`SOS`)** trade-off triangle and the concept of path *stretch*.</summary>

Every network design balances three coupled quantities. State is the amount of routing and flow state stored across devices. Optimization is how closely traffic follows the optimal path and uses the links. Interaction Surface is the number of protocol touchpoints and failure interactions. Stretch is the gap between the shortest physical path and the path traffic actually takes. Reducing stretch, or engineering custom per-flow paths for higher Optimization, inevitably increases both State and Interaction Surface. If you chase one corner, you pay in the other two.
</details>

<details>
<summary>16. What is `sk_buff` inside the Linux kernel, and how does it avoid copying packet bytes as a packet moves through L4, L3, and L2?</summary>

`struct sk_buff`, the socket buffer, is the kernel's metadata descriptor for a packet. It allocates headroom and tailroom around the payload buffer. Each layer adds or removes headers by advancing or retreating the data pointers, using `skb_push` and `skb_pull`. When you read kernel code, look for those calls to see headers come and go. The payload bytes are never copied in memory as the packet moves through L4, L3 and L2.
</details>

<details>
<summary>17. Where do `netfilter` (`iptables`/`nftables`), `tc qdisc`, and `XDP` sit in the Linux networking stack?</summary>

XDP, the eXpress Data Path, runs eBPF programs at the earliest point in the NIC driver's RX ring, before an `sk_buff` is even allocated. Netfilter hooks, namely `PREROUTING`, `INPUT`, `FORWARD`, `OUTPUT` and `POSTROUTING`, sit inside the L3 IP layer. Filtering and NAT there use `nftables` or `iptables`, together with conntrack. The `tc qdisc`, or queueing discipline, such as `fq_codel` or `fq`, sits between L3 IP and the NIC driver's TX ring. It schedules and shapes outgoing packets, which is where you look when outgoing traffic queues up.
</details>

<details>
<summary>18. Why can `ethtool -k` offloads (`TSO`, `GSO`, `GRO`) make `tcpdump` show packets that appear larger than the `1500`-byte MTU?</summary>

If you see a packet bigger than the MTU in tcpdump, offloads are the likely cause. With TSO, which is TCP Segmentation Offload, and GSO on transmit, and with GRO, which is Generic Receive Offload, on receive, the kernel hands a single 64 KiB super-segment to the NIC driver. The driver is where `libpcap` and `tcpdump` tap the packet, so the capture shows that large packet. The NIC hardware then slices it into 1500-byte MTU frames on the wire.
</details>

<details>
<summary>19. Compare how Ethernet+TCP, RoCE v2, InfiniBand, and NVLink/NVSwitch map onto L1–L4 in an AI cluster.</summary>

- **Ethernet + TCP**: L1 and L2 are Ethernet, L3 is IP, and L4 is kernel TCP. It carries management, HTTP and S3 traffic, and bootstrap.
- **RoCE v2**: L1 and L2 are lossless Ethernet with PFC and DCB, L3 is IP with ECN, and L4 is UDP on port 4791, with the InfiniBand Base Transport Header (BTH) implemented in NIC hardware.
- **InfiniBand**: L1 and L2 are the native IB link layer, with credit-based flow control, Virtual Lanes and LIDs. L3 is the IB Global Route Header (GRH) with GIDs. L4 is the IB transport, with RC or UD Queue Pairs, in NIC hardware, managed by a Subnet Manager.
- **NVLink / NVSwitch**: a high-speed, memory-semantic GPU-to-GPU interconnect inside a node or rack, such as NVL72. CUDA and NCCL use it directly, through load/store and DMA engines, with no IP or Ethernet headers.
</details>

<details>
<summary>20. In the `tcpdump -nn -e -v` capture `frame length 74`, `IP length 60`, `Flags [S]`, `mss 1460`, `length 0`, account for every byte of the 74-byte frame.</summary>

For example, start with the 14-byte Ethernet II header. The 74 bytes are that header followed by a 60-byte IPv4 packet. The Ethernet header holds a 6-byte destination MAC, a 6-byte source MAC and a 2-byte EtherType of `0x0800`. Inside the 60-byte packet, a 20-byte IPv4 header comes first. A 40-byte TCP SYN header follows. It has a 20-byte base TCP header and 20 bytes of TCP options: `mss 1460`, `sackOK`, `TS`, `nop` and `wscale 7`. The TCP payload is 0 bytes. The NIC strips the 4-byte Ethernet `FCS` before `tcpdump` sees the frame.
</details>
