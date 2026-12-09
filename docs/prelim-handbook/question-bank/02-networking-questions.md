---
id: "qb-02"
title: "Networking question bank"
sidebar_label: "2. Networking"
sidebar_position: 2
description: "Interview questions and answers on layers, ARP, routing, TCP, DNS, NAT, load balancing and network troubleshooting, with figures."
---

# Networking question bank

## Figures to memorise

![What changes at a router](./img/qb-net-hops.svg)

*Figure N1: MAC addresses change at every hop, IP addresses do not.*

{/* notes:qb-net-hops */}
**Notes for this figure**

- Rules: MAC addresses change at every hop; IP addresses stay end to end (unless NAT rewrites them).
- A host sends to its default gateway MAC when the destination is off-subnet (ARP for the gateway IP).
- Router: lookup longest-prefix match, decrement TTL, ARP for next hop, send. TTL 0 -&gt; ICMP Time Exceeded (this is how traceroute works).

{/* /notes */}

![TCP handshake and states](./img/qb-net-tcp.svg)

*Figure N2: TCP setup, close and the states you see in `ss`.*

{/* notes:qb-net-tcp */}
**Notes for this figure**

- Symptoms: SYN_SENT forever = no answer (firewall drop / wrong IP).  Connection refused = host up, nothing listening (RST).
- Many SYN_RECV = SYN flood or backlog full.  Retransmits (nstat TcpRetransSegs) = loss or congestion.  Resets = app crash or middlebox.
- Tools: ss -tan state established | wc -l,  ss -ti (rtt, cwnd),  tcpdump -nn "tcp[tcpflags] & (tcp-syn|tcp-rst) != 0"

{/* /notes */}

![DNS resolution](./img/qb-net-dns.svg)

*Figure N3: DNS resolution path and the debugging ladder.*

{/* notes:qb-net-dns */}
**Notes for this figure**

- Debug ladder:  getent hosts name (what the app sees)  -&gt;  dig name (what DNS says)  -&gt;  dig @8.8.8.8 name (bypass local resolver)
- dig +trace name (walk from the root)   resolvectl status   cat /etc/resolv.conf
- NXDOMAIN = name does not exist.  SERVFAIL = upstream broken.  Timeout = resolver unreachable (UDP/TCP 53 blocked).
- Kubernetes: pods use CoreDNS at the kube-dns ClusterIP;  search path svc.cluster.local with ndots:5 causes extra lookups.
- Common bug: wrong search domain, stale TTL cache, IPv6 AAAA answer slow, /etc/resolv.conf overwritten.

{/* /notes */}

![Network troubleshooting ladder](./img/qb-net-ladder.svg)

*Figure N4: troubleshoot bottom up, one layer at a time.*

## Start here: networking in simple words

![Networking in simple words](./img/qb-net-simple.svg)

*Figure N5: the postal system of a network.*

### S1. Explain a network to a beginner.
**Simple:** an IP address is the postal address of a machine; a port is the apartment number of a program; a MAC address is the house number on one street; the subnet is the street; the router (gateway) is the post office that forwards to other streets; DNS is the phone book. See Figure N5.

### S2. What happens when two computers talk?
Name → IP (DNS). Is the IP on my subnet? If yes, ask for its MAC (ARP) and send. If no, send to the gateway. Then TCP handshake, optional TLS, then the request and response.

### S3. What is the difference between a switch, a router and a firewall?
Switch: connects machines on one network by MAC (L2). Router: connects different networks by IP (L3). Firewall: allows or blocks traffic by rules (IP, port, state). Load balancer: spreads connections over servers.

### S4. What is a subnet mask like /24?
The first 24 bits are the network, the rest identify hosts: 256 addresses, 254 usable (`10.0.1.0/24` = 10.0.1.1 to 10.0.1.254). /16 = 65,534 hosts, /28 = 14 hosts. Two machines talk directly only if they are in the same subnet.

### S5. What is a private IP and what is NAT?
Private ranges (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`) are not routed on the internet. NAT rewrites the source address to a public one on the way out and maps replies back (see question 17 below).

### S6. TCP vs UDP in one line each?
TCP: reliable, ordered, handshake first (web, SSH). UDP: fast, no guarantee (DNS, video, VXLAN).

### S7. Which three commands do you run first when the network is broken?
`ip -br a` and `ip route` (do I have an address and a default route?), `ping GATEWAY` then `ping 8.8.8.8` (local link, then internet), `dig name` (does DNS work?). Then `ss`, `curl -v`, `tcpdump`.

### S8. What are the well-known ports?
22 SSH, 53 DNS, 80 HTTP, 443 HTTPS, 3306 MySQL, 5432 PostgreSQL, 6379 Redis, 6443 Kubernetes API, 2379 etcd. Ephemeral (client) ports are about 32768 to 60999 on Linux.

## A. Layers and addressing

### 1. Explain the OSI/TCP-IP layers with something you can touch.
L1 cable/radio; L2 Ethernet frames and MAC addresses (switches); L3 IP packets and routing (routers); L4 TCP/UDP ports (connections); L7 HTTP, DNS, TLS apps. Each layer wraps the one above: data → segment → packet → frame. `ip link` is L2, `ip addr`/`ip route` L3, `ss` L4, `curl` L7.

### 2. What happens when you type `curl https://example.com`?
DNS lookup (UDP 53) → route lookup, ARP for the gateway → TCP three-way handshake → TLS handshake (SNI, certificate check) → HTTP request → response → close. Time each phase: `curl -w "dns:%{time_namelookup} connect:%{time_connect} tls:%{time_appconnect} ttfb:%{time_starttransfer} total:%{time_total}\n" -so /dev/null URL`.
**Connects to:** in Kubernetes the same path adds CoreDNS, a Service DNAT and possibly an ingress controller (see the "connect the dots" chapter, Figure 2).

### 3. What is ARP and what does it do?
Maps an IPv4 address to a MAC on the same subnet. A host broadcasts "who has 10.0.1.1?" and caches the answer (`ip neigh`). Off-subnet traffic goes to the gateway's MAC with the final destination IP unchanged. IPv6 uses NDP. `FAILED`/`INCOMPLETE` entries mean the neighbour does not answer (wrong VLAN, cable, firewall).

### 4. What changes and what stays the same as a packet crosses a router?
MACs change at each hop; source and destination IPs stay (unless NAT); TTL decreases by one. See Figure N1. TTL reaching 0 produces ICMP Time Exceeded, which is how `traceroute` maps the path.

### 5. Subnetting: how many hosts in a /24, /26, /16?
Hosts = 2^(32−prefix) − 2. /24 = 254, /26 = 62, /16 = 65,534. A /28 has 14 hosts. Same subnet means (IP AND mask) equal. Overlapping subnets (office VPN vs cloud VPC vs Kubernetes pod/service CIDRs) cause mysterious routing failures.

### 6. What is a default gateway and how do routes get chosen?
The next hop for destinations not in a more specific route. Linux picks the **longest prefix match**, then lowest metric. `ip route`, `ip route get 8.8.8.8` (shows which route, source IP and interface will be used).

## B. TCP and UDP

### 7. Explain the TCP three-way handshake and why it exists.
SYN (client picks sequence x) → SYN-ACK (server picks y, acks x+1) → ACK. It synchronises sequence numbers and proves both directions work. See Figure N2.

### 8. What do TIME_WAIT and CLOSE_WAIT mean?
TIME_WAIT: this side closed first and waits 2×MSL (about 60 s) so late packets die; many of them are normal with short connections. CLOSE_WAIT: the peer closed but **your application never called close()**: a bug; the count keeps growing.

### 9. "Connection refused" vs "connection timed out"?
Refused: the host answered with RST: it is up but nothing listens on that port (or a firewall REJECT). Timed out: no answer at all: packet dropped (firewall DROP, wrong IP, no route) or host down. This single distinction narrows most outages.

### 10. TCP vs UDP: when each?
TCP: reliable, ordered, congestion-controlled (web, SSH, databases). UDP: no handshake or retransmit; low latency, app handles loss (DNS, QUIC/HTTP3, streaming, VXLAN, syslog).

### 11. How does TCP handle congestion and loss?
Slow start then congestion avoidance; the congestion window shrinks on loss (retransmit timeout or duplicate ACKs). Symptoms: throughput far below link speed with retransmits (`ss -ti`, `nstat | grep Retrans`). Check loss, RTT, MTU and buffer limits.

### 12. What is MTU and what breaks when it is wrong?
Largest frame payload on a link (1500 by default). Overlays add headers (VXLAN about 50 bytes). Small packets work, large ones hang: path MTU discovery fails when ICMP is blocked. Test: `ping -M do -s 1472 host`; `tracepath host`. Fix MTU or clamp MSS.
**Connects to:** pod MTU must be node MTU minus overlay overhead, or big responses stall while small ones pass.

## C. DNS

### 13. How does DNS resolution work?
App → `getaddrinfo` → `/etc/nsswitch.conf` (files then dns) → `/etc/hosts`, local cache → resolver in `/etc/resolv.conf` → recursive resolver asks root, TLD, then authoritative servers and caches for the TTL. See Figure N3.

### 14. DNS debugging order?
`getent hosts name` (what the application sees), `dig name` (what DNS returns), `dig @8.8.8.8 name` (bypass local resolver), `dig +trace name`, `resolvectl status`. NXDOMAIN = does not exist; SERVFAIL = upstream failure; timeout = resolver unreachable (port 53 UDP/TCP blocked).

### 15. Record types?
A/AAAA address, CNAME alias, MX mail, TXT text (SPF, verification), NS delegation, PTR reverse, SRV service location, SOA zone info.

### 16. What does `ndots:5` do in Kubernetes?
Names with fewer than 5 dots are tried against the search domains first (`name.ns.svc.cluster.local`, `svc.cluster.local`, ...). So `api.example.com` (2 dots) triggers several failed lookups before the real one: extra latency and CoreDNS load. Use FQDNs with a trailing dot or lower ndots.

## D. NAT, firewalls and load balancing

### 17. What is NAT, SNAT and DNAT?
SNAT rewrites the source (private pods/hosts reach the internet through one public IP; `MASQUERADE` does it with a dynamic address). DNAT rewrites the destination (port forwards, Kubernetes Services, load balancers). conntrack remembers the mapping so replies are reversed automatically.

### 18. L4 vs L7 load balancer?
L4 (TCP/UDP) forwards connections without reading the payload: fast, any protocol (cloud NLB, IPVS, kube-proxy). L7 (HTTP) terminates the connection and routes by host, path or header, can do TLS, retries and canaries (nginx, Envoy, ALB, ingress controllers).

### 19. Stateful vs stateless firewall, security group vs network ACL?
Stateful tracks connections, so return traffic is allowed automatically (iptables with conntrack, cloud security groups). Stateless checks every packet both ways (cloud network ACLs). Always ask about both directions and about the source/destination of the return path.

### 20. What is a VLAN, a bridge, VXLAN?
VLAN: 802.1Q tag splits one switch into several L2 networks. Bridge: software switch joining interfaces at L2 (`docker0`, `cni0`). VXLAN: L2 frames wrapped in UDP (port 4789) so L2 segments can span L3 networks (overlay networks).

### 21. BGP and ECMP in one paragraph?
BGP exchanges routes between networks (internet, data centre fabrics, Calico/Cilium node peering). ECMP gives several equal-cost next hops; the router hashes the flow so one connection stays on one path. Load balancing by hash means a few large flows can still unbalance links.

### 22. What is TLS and what do you check when it fails?
TLS encrypts and authenticates the connection: client hello (SNI, ciphers) → server certificate chain → key exchange → encrypted data. Check: `openssl s_client -connect host:443 -servername host`, certificate expiry and hostname (SAN), missing intermediate certificates, clock skew, protocol/cipher mismatch.

## E. Troubleshooting

### 23. "I cannot reach host X." What do you do?
Bottom up (Figure N4): link (`ip -br link`) → neighbour (`ip neigh`) → address/route (`ip route get X`) → ping gateway, then X (ICMP may be blocked) → port (`nc -vz X 443`, `ss -tlnp` on the server) → firewall/NAT (`iptables -S`, `conntrack -L`) → app (`curl -v`, logs). Capture when unsure: `tcpdump -nn -i any host X and port 443`.

### 24. How do you read a tcpdump?
`SYN` with no `SYN-ACK`: dropped en route or host down. `RST` right after SYN: closed port. Repeated retransmits of the same segment: loss. `ICMP unreachable`/`frag needed`: routing or MTU. Capture at both ends to find where it disappears.

### 25. Ping works but the application does not. Why?
ICMP and the app's port take different firewall paths; the process may listen only on localhost; TLS or HTTP-level failure; DNS returns a different address for the app; security group allows ICMP but not the port.

### 26. Intermittent timeouts: what are the usual suspects?
conntrack table full, ephemeral port exhaustion, packet loss or a flapping link (`ip -s link`), MTU black hole, DNS timeouts (5 s retry), one bad backend behind a load balancer, TCP retransmits from congestion, asymmetric routing with a stateful firewall.

### 27. Which commands do you know cold?
```bash
ip -br a; ip -br link; ip route; ip route get 1.1.1.1; ip neigh
ss -tulpn; ss -s; ss -ti dst 10.0.0.5
ping -c3 host; mtr -rwc 20 host; tracepath host
dig +short name; dig @server name; getent hosts name
curl -v --max-time 5 https://host; curl --resolve host:443:IP https://host
nc -vz host 443; tcpdump -nn -i any 'host 10.0.0.5 and port 443'
iptables -S; iptables -t nat -S; nft list ruleset; conntrack -L | head
ethtool eth0; ethtool -S eth0 | grep -i -E "drop|err"
```
