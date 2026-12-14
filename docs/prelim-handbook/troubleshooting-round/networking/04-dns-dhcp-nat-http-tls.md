---
id: "tr-net-04"
title: "DNS, DHCP, NAT, HTTP and TLS"
sidebar_label: "4. DNS, DHCP, NAT, TLS"
sidebar_position: 4
description: "How DNS resolution works and fails, DHCP, NAT and PAT, HTTP basics, TLS and certificates."
---

# DNS, DHCP, NAT, HTTP and TLS

Most "the service is down" tickets look like a network problem, but they often start with a name that does not resolve, an address that changes under a client, a certificate that expired at midnight, or a proxy that gave up on a slow answer. This chapter covers the four layers that sit above TCP and UDP and that break most often in production. The first part is DNS, which turns names into addresses. The second part is DHCP, which hands out addresses, and NAT, which lets many private hosts share a few public ones. The third part is HTTP and TLS, which carry the requests and protect them with certificates.

## 2.8 DNS in depth: resolution, records, resolvers and caching

### Basics before you start

In simple words, DNS is the phone book of the network. You give it a name such as `gpu01.dc1.example.com`, and it gives back an address such as `10.20.0.45`. Machines need the address to connect, but people and config files use the name, because names are easier to remember and they can change without breaking clients.

Some words come up again and again in this part.

- **Resolver.** A program or server that looks up names for you. Your machine has a small one built in, and that one asks a bigger one.
- **Record.** One fact stored in DNS, such as "this name has this IPv4 address". One name can hold several records of different types.
- **Zone.** A part of the DNS tree that one team or one server set manages.
- **TTL (time to live).** The number of seconds a cache may keep an answer before it must ask again.
- **Cache.** A saved copy of an answer, kept so that the next question is answered at once.

A tiny example makes the idea concrete. You run `curl https://gpu01.dc1.example.com`. Your machine asks its local resolver for the address. If the resolver has the answer cached, it replies at once. If not, it asks the servers that own the name, gets `10.20.0.45` back, stores it for the TTL, and returns it to `curl`. Then `curl` opens a connection to that address.

Why does this matter on an SRE rotation? Most name-related incidents are one of three things: a resolver that is slow or dead, a search list that adds delay to every lookup, or an old answer kept alive by a cache. Knowing the path lets you test one layer at a time.

### 2. How a lookup actually works

![DNS lookup](/img/tr/net-04/01-dns-lookup.jpg)

*Figure 2.8.1. The DNS resolution path from application to authoritative server.*

The diagram follows one lookup from the application to the authoritative server.

```mermaid
sequenceDiagram
  participant App as Application
  participant Stub as Stub resolver (libc / systemd-resolved)
  participant Rec as Recursive resolver (cache)
  participant Root as Root server
  participant TLD as .com TLD server
  participant Auth as example.com authoritative
  App->>Stub: getaddrinfo("www.example.com")
  Stub->>Rec: query www.example.com A (recursion desired)
  Note over Rec: cache miss
  Rec->>Root: www.example.com A ?
  Root-->>Rec: referral: NS for com (+ glue)
  Rec->>TLD: www.example.com A ?
  TLD-->>Rec: referral: NS for example.com (+ glue)
  Rec->>Auth: www.example.com A ?
  Auth-->>Rec: A 93.184.216.34, TTL 300 (aa)
  Rec-->>Stub: answer (cached for 300 s)
  Stub-->>App: address
```

#### TTL

Every record has a time-to-live in seconds. A low TTL allows fast failover but costs more queries. A high TTL reduces load but delays changes. To plan a change, lower the TTL *before* it, at least one old-TTL interval earlier, because caches worldwide still hold the old answer for up to the old TTL.

#### NXDOMAIN, SERVFAIL or timeout

![DNS failures](/img/tr/net-04/02-dns-failures.jpg)

*Figure 2.8.2. What each DNS result means, the Linux resolution path and the first commands.*

These three results look alike to an application ("the name does not work"), but each one points to a different layer.

| What you see | What it means | First check |
|---|---|---|
| `NXDOMAIN` | A server answered that the name does not exist. The answer may be cached as a negative answer | Spelling, the search list, the zone contents, the negative TTL |
| `SERVFAIL` | The resolver got no valid answer. Typical causes are dead authoritative servers, a lame delegation or broken DNSSEC | `dig +trace NAME`, then `dig +cd NAME` to skip validation |
| Timeout, no answer at all | No server replied in time. The resolver list may start with a dead server, or UDP and TCP 53 may be blocked | Order of `nameserver` lines, `dig @SERVER NAME` for each one, firewall rules on port 53 |

`NXDOMAIN` is a real answer, so retrying does not help. `SERVFAIL` and timeouts are failures of the path, so the fix is somewhere along that path.

### 4. Tools: `dig` and friends

```bash
dig www.example.com                      # A record via the resolver in /etc/resolv.conf; shows the full response
dig +short www.example.com AAAA
dig @8.8.8.8 www.example.com             # ask a specific server
dig +trace www.example.com               # follow the delegation chain from the root yourself (bypass caches)
dig +norecurse @a.root-servers.net com NS   # act like a resolver
dig -x 10.20.0.45                        # reverse lookup
dig example.com SOA +multi ; dig example.com NS ; dig example.com ANY    # ANY is often refused today
dig +tcp example.com TXT                 # force TCP
dig +dnssec example.com                  # request DNSSEC records (look for ad flag for validated)
dig +noall +answer +stats www.example.com   # compact with query time and server
dig +nsid @resolver name                 # identify which anycast instance answered
dig AXFR example.com @ns1                # zone transfer (only if allowed)
host www.example.com ; nslookup www.example.com                # simpler tools
getent hosts www.example.com             # what applications get: follows nsswitch.conf (files, dns, mdns...)
resolvectl query www.example.com         # systemd-resolved's view, per-link DNS, shows which interface/server answered
resolvectl status                        # per-interface DNS servers and search domains
```

A `dig` answer has a **header** (status such as `NOERROR`, flags `qr rd ra aa tc ad`, and counts), the **question**, the **answer** (name, remaining TTL, class, type and data), the **authority** and **additional** sections, and a footer with query time, server and size. The flags tell you most of what you need. `aa` means authoritative, `ra` means recursion is available, `tc` means truncated (retry over TCP), and `ad` means validated with DNSSEC. A cached answer's TTL counts down, so ask twice a few seconds apart. If the number dropped, you hit a cache.

#### Important distinction

`dig` and `nslookup` talk DNS straight to the server you name (or the first one in `resolv.conf`). They skip `/etc/hosts`, nsswitch, the libc search-path logic and the NSS modules. `getent hosts`, `ping` and `curl` go through the C library, the same way your application does. When `dig` works but the application fails (or the reverse), compare `dig` with `getent hosts`, then check `nsswitch.conf`, the search domains, and which resolver the application uses. Go, Java and musl-based images each behave differently. Run `getent hosts` on the failing machine before you blame the DNS server.

### 5. How a Linux host resolves names

A `getaddrinfo()` call passes through several local files and helpers before a question leaves the machine. When a lookup hangs on one host and not another, the cause is often this local path.

1. The application calls a library function and does not care how the lookup works.
2. The library follows `/etc/nsswitch.conf`, which usually says to check `/etc/hosts` first.
3. If it chooses DNS, it reads the configured name server and sends the request over the network.
4. The server replies with the address, and the library returns it.

Real systems add helpers, but every helper is a shortcut on this road. When names resolve slowly or wrongly, start at `/etc/nsswitch.conf` and trace downward.

#### /etc/hosts

`/etc/hosts` holds static mappings, and the first match wins. Use it for `127.0.0.1 localhost`, the host's own name and a few bootstrap entries. Do not use it as a cluster-wide database. A classic Debian quirk is the line `127.0.1.1 hostname`. It makes the host resolve its own name to loopback, which breaks MPI and Kerberos assumptions, because peers hear "I am at 127.0.0.1".

#### /etc/resolv.conf

`/etc/resolv.conf` holds `nameserver` lines (up to 3 are used), `search` domains, and `options` such as `ndots:N`, `timeout:`, `attempts:`, `rotate` and `edns0`. The file is often a symlink managed by systemd-resolved (`/run/systemd/resolve/stub-resolv.conf`), NetworkManager, `resolvconf` or cloud-init. Hand edits get overwritten, so configure the manager instead (netplan `nameservers`, `nmcli`, `resolved.conf`). A `127.0.0.53` or `127.0.0.1` nameserver means a local caching daemon, such as systemd-resolved, dnsmasq, nscd or BIND.

#### systemd-resolved

systemd-resolved provides a stub at 127.0.0.53 with a cache, per-interface DNS servers and routing domains. Those give you **split DNS**: send `corp.example.com` to the VPN's resolver, and everything else to the default resolver. It also handles LLMNR and mDNS and supports DNSSEC and DoT. Inspect it with `resolvectl status`, `query` and `statistics`, and `flush-caches`. Configure it in `/etc/systemd/resolved.conf`. mDNS and LLMNR fill the local-name gap by multicasting a request for a name.

#### Search domains and ndots

With `search dc1.example.com example.com` and `ndots:1` (the glibc default), `gpu01` is tried as `gpu01.dc1.example.com`, then `gpu01.example.com`, then `gpu01.` A name with at least `ndots` dots is tried as absolute *first*. A trailing dot always means absolute, and it sends exactly one query. That is why trailing-dot FQDNs are the first fix for slow lookups in a busy cluster. Every failed expansion costs a query and its latency.

### 6. DNS in Kubernetes and containers

A pod's resolver settings differ from the node's. The kubelet generates `/etc/resolv.conf` for each pod:

```text
search my-ns.svc.cluster.local svc.cluster.local cluster.local dc1.example.com
nameserver 10.96.0.10
options ndots:5
```

The nameserver is the **CoreDNS** service (`kube-dns`). It resolves `<service>.<namespace>.svc.cluster.local` to ClusterIPs. For **headless** services (used by StatefulSets and distributed training frameworks) it returns pod IPs, such as `worker-0.trainer.ns.svc.cluster.local`. Everything else is forwarded to the node's upstream resolvers.

#### ndots:5 in practice

`ndots:5` means any name with fewer than five dots is first tried through every search domain. A lookup for `api.example.com` (2 dots) produces `api.example.com.my-ns.svc.cluster.local`, then `...svc.cluster.local`, then `...cluster.local`, then `...dc1.example.com`. Each one returns NXDOMAIN before the real query, so that is 5 queries for each of `A` and `AAAA`. This overloads CoreDNS and adds latency. Conntrack and UDP races cause the well-known 5-second delays on older kernels.

Fixes can be combined. Use FQDNs with a trailing dot in hot paths, set `dnsConfig.options: ndots: 1` or `2` per pod, deploy NodeLocal DNSCache (a per-node cache on a link-local IP that avoids conntrack and cross-node hops), and scale CoreDNS with an autoscaler or more replicas, tuning its `cache` and `forward` settings.

#### Debugging DNS in a cluster

Start with `kubectl exec pod -- cat /etc/resolv.conf` to see what the pod gets. Start a helper pod (`kubectl run -it --rm dnsutils --image=registry.k8s.io/e2e-test-images/jessie-dnsutils -- sh`) and run `dig` inside it. Read the CoreDNS logs (`kubectl logs -n kube-system -l k8s-app=kube-dns`), check the Corefile (`kubectl -n kube-system get cm coredns -o yaml`), and watch the metrics (`coredns_dns_requests_total`, `coredns_dns_responses_total` by `rcode`, and the latency histograms). Also confirm that the nodes' own resolvers work.

Docker and Podman containers copy or proxy the host's resolvers. Custom networks have an embedded DNS at 127.0.0.11 that resolves container names. Alpine and musl handle search lists and TCP fallback differently from glibc, so run DNS tests inside the same image the pod uses.

### 8. Diagnosing DNS problems

Test one layer at a time.

1. Compare `getent hosts NAME`, `dig NAME` and `resolvectl query NAME`. Do they agree? Start here every time.
2. Run `dig +trace NAME` to test the authoritative chain without caches. Then run `dig @auth-ns NAME` against each authoritative server. Inconsistent answers mean a broken secondary, so compare the SOA serials.
3. Check EDNS size issues with `dig +tcp`, and with `+bufsize=512` against `1232`. Confirm that the firewall allows UDP and TCP 53 and fragments.
4. Measure latency with `dig +stats` and `resolvectl statistics`, and repeat the query to see the cache effect. `tcpdump -ni any port 53` shows retries, timeouts and search-domain expansion.
5. In Kubernetes, check the pod `resolv.conf`, the CoreDNS logs and metrics, NodeLocal DNSCache, and `ndots`.
6. Check the time-related causes: expired DNSSEC signatures, TTLs that have not yet expired, and negative caching. Flush the cache (`rndc flush`, `resolvectl flush-caches`, `unbound-control flush`) only after you know the cause.

### 9. Case study: "random 5-second delays" in a GPU inference cluster

An inference service calling `https://models.internal.example.com` stalled for exactly 5 seconds now and then, with no errors logged. `tcpdump` on the node showed two UDP queries (`A` and `AAAA`) from the same source port within microseconds. The AAAA query was lost in the node's conntrack table. That was a race on parallel same-5-tuple UDP flows through NAT, a known kernel behaviour that newer kernels fix. The stub retried after its default 5-second timeout.

The fixes were short-term `dnsConfig.options: [{name: single-request-reopen}]` or `use-vc`. NodeLocal DNSCache bypasses conntrack for DNS, so upgrading the kernel is the long-term fix. Reducing `ndots` also helps, and dashboards on CoreDNS latency and the node's `nf_conntrack` insert-failed counters show the problem early.

The lesson: DNS problems often show up as delays of exactly one fixed number of seconds, which is a resolver timeout (here glibc's 5 seconds) times the retries. Match the number to a timer and you find the layer.

### 10. Common mistakes

- Testing only with `dig`, which bypasses `/etc/hosts`, nsswitch and the search path. Editing a managed `/etc/resolv.conf` by hand, or running two managers that fight over it.
- A dead first nameserver (multi-second delays on every lookup), too many search domains, and ignoring `ndots` in Kubernetes.
- Forgetting negative caching and long TTLs, not lowering the TTL before a migration, and forgetting to increment the SOA serial (secondaries never update).
- A CNAME at the apex or alongside other records (illegal), and trailing-dot mistakes (`ns1.example.com` without the dot becomes `ns1.example.com.example.com.`).
- Blocking TCP/53 or fragments (intermittent failures for big answers), missing reverse records, and hostnames that resolve to loopback or the wrong NIC.
- Application caches (JVM, nginx upstreams) that defeat DNS failover, and running an open recursive resolver on the Internet.

### How it fails

In simple words, these are the DNS failures seen most often. Each item gives the symptom, the cause and the first check.

1. **DNS works for some names only.** Short names resolve, but a long external name takes 5 seconds. The cause is the search list and `ndots`, or a dead first nameserver. Run `getent hosts` on the bare name and on the name with a trailing dot. Use a trailing dot in the config, lower `ndots`, or fix the resolver order.
2. **Every lookup is slow by exactly 5 seconds.** The first nameserver is dead, or a UDP reply was lost and the stub waited for its timeout. Check the order of the `nameserver` lines, then run `dig @SERVER NAME` against each one. Add `timeout:1 attempts:2 rotate`, or repair the dead resolver.
3. **`NXDOMAIN` for a name that exists.** The name was queried before it was created, so the negative answer is cached. Or the name is in a different zone, or a typo is in the search path. Check `dig +trace`, the SOA serial and the negative TTL. Wait for the negative TTL, flush the cache, or correct the zone.
4. **`SERVFAIL` on a name that worked yesterday.** The cause is a lame delegation, expired DNSSEC signatures, or authoritative servers that cannot be reached. Run `dig +trace NAME` and then `dig +cd NAME`. Repair the delegation, re-sign the zone, or open the firewall path to the servers.
5. **Small answers work, large ones time out.** TCP/53 or fragments are blocked, so big responses (DNSSEC, long TXT) never arrive. Compare `dig +tcp` with the default, and test `+bufsize=512` against `1232`. Allow TCP/53 and fragments on the path.
6. **`dig` works, but `curl` fails by name.** The application uses a different path. Compare `getent hosts`, read `nsswitch.conf`, and check the proxy variables and IPv6 handling. Fix the path the application actually uses.
7. **The host resolves its own name to `127.0.1.1`.** The Debian `/etc/hosts` line is wrong for a cluster node. Check `getent hosts $(hostname)`. Map the name to the real management IP.
8. **Your edit to `/etc/resolv.conf` disappears after a reboot.** A manager owns the file (systemd-resolved, NetworkManager, cloud-init). Check whether the file is a symlink, then configure the manager.
9. **Pods resolve slowly, but nodes do not.** `ndots:5` expands each external name, and CoreDNS takes the extra load, or the conntrack race hits. Read the pod's `resolv.conf`, check the CoreDNS metrics, and set `dnsConfig` options or NodeLocal DNSCache.
10. **A changed IP is still used by some clients.** Either the old TTL was long, or the application caches the lookup (JVM, nginx upstream). Watch the TTL count down with `dig +noall +answer`, and restart the application if it caches on its own.
11. **Logins over SSH take 10 seconds.** The reverse lookup for the client address is missing or slow. Check `dig -x CLIENT_IP`, and add the PTR record, or set `UseDNS no`.
12. **One secondary serves old data.** The SOA serial was not incremented, or NOTIFY and AXFR are blocked. Compare the SOA serial on each server, increment it, and check the transfer path.

### Checkpoint questions (20)

<details>
<summary>3. Contrast a Stub Resolver, a Recursive Resolver, and an Authoritative Nameserver.</summary>

- **Stub resolver**: the lightweight client library in each OS (glibc `getaddrinfo()`, `systemd-resolved` at `127.0.0.53`), forwarding recursive queries (`RD` bit set) to a configured nameserver.
- **Recursive (caching) resolver**: the workhorse (Unbound, CoreDNS, BIND, cloud VPC resolver) that walks root to TLD to authoritative on the client's behalf and caches answers for their `TTL`.
- **Authoritative nameserver**: holds the ground-truth zone records and answers with the `aa` flag set.
</details>

<details>
<summary>10. Why can `dig www.example.com` succeed while `curl https://www.example.com/` or `ping` fails to resolve on the same Linux machine?</summary>

`dig`, `nslookup` and `host` speak DNS directly to the nameserver in `/etc/resolv.conf`, bypassing the C library (`getaddrinfo`), `/etc/nsswitch.conf`, `/etc/hosts`, systemd-resolved's D-Bus APIs, and the `search`/`ndots` rules. To test what an application sees, use `getent hosts <name>` or `getent ahosts <name>`.
</details>

<details>
<summary>12. How do `search` domains and `ndots` in `/etc/resolv.conf` interact, and what happens if the first `nameserver` in `/etc/resolv.conf` is dead?</summary>

If a name without a trailing dot has fewer than `ndots` dots, the resolver appends each `search` domain before trying the bare name. With `ndots` dots or more it tries the bare name first. glibc's default is `options timeout:5 attempts:2`, so a dead first `nameserver` adds a `5` to `10` second delay to every uncached lookup until failover. Reduce with `options timeout:1 attempts:2 rotate` or a local caching stub.
</details>

<details>
<summary>14. Why does Kubernetes default Pod `/etc/resolv.conf` to `ndots:5`, and how does that overload CoreDNS?</summary>

`ndots:5` makes multi-segment in-cluster names (`svc.namespace`, `pod.svc.namespace.svc`, 1 to 3 dots) match the pod's search list (`<ns>.svc.cluster.local svc.cluster.local cluster.local`). The side effect hits external names: `s3.us-west-2.amazonaws.com` has 3 dots, so it gets 4 search-domain expansions, each queried for `A` and `AAAA`, making 8 NXDOMAIN queries to CoreDNS before the real query.
</details>

<details>
<summary>16. Explain the Linux conntrack UDP race that caused "random 5-second DNS delays" in Kubernetes Pods and how `NodeLocal DNSCache` fixes it.</summary>

A Pod sent parallel `A` and `AAAA` UDP queries from the same socket (same 5-tuple) to the `kube-dns` ClusterIP `10.96.0.10` at the same microsecond. The two packets raced in the `nf_conntrack` DNAT table, the loser was dropped, and the stub waited `5.0` seconds before retrying. **NodeLocal DNSCache** runs a caching agent on every node bound to a link-local IP with `NOTRACK` rules: hits are served locally in sub-millisecond time, it bypasses `conntrack` and DNAT, and it upgrades upstream misses to TCP.
</details>

## 2.9 DHCP, NAT and PAT

### Basics before you start

In simple words, DHCP is the service that hands a new machine its address and its settings. NAT is the trick that lets many private machines share one or a few public addresses. Both sit on the edge of the network, and both break in ways that look like "the machine is cut off".

Some words come up again and again in this part.

- **Lease.** An address handed out for a fixed time. When the time runs out, the address goes back into the pool unless the machine renews it.
- **Pool or scope.** The range of addresses a DHCP server may hand out on one subnet.
- **Private address.** An address such as `10.0.0.5` or `192.168.1.20` that is not routed on the public Internet. Many networks reuse these ranges.
- **Gateway.** The router a host sends traffic to when the destination is not on its own subnet.
- **NAT (network address translation).** A device rewrites the addresses (and often the ports) of packets as they pass through, so that replies find their way back.
- **Connection tracking (conntrack).** The Linux table that remembers each flow, so that the reply to a translated packet is rewritten back to the right inside host.

A tiny example. A new GPU node has no address. It broadcasts "I need an address". The DHCP server answers with `10.50.0.11`, the gateway `10.50.0.1` and the DNS server `10.50.0.10`, for 12 hours. Later, the node sends a request to a public API. The gateway rewrites the source address to its own public address and a new port, and it remembers the pair. When the reply comes back, the gateway rewrites it back to `10.50.0.11`.

### 1. DHCP: automatic configuration

The Dynamic Host Configuration Protocol (DHCP, RFC 2131 for IPv4) is how a new node gets its settings. A node with no address, gateway or DNS server needs something to hand it those settings. DHCP gives a host an IP address and mask, a default gateway, DNS servers, a search domain, NTP servers, a lease time and vendor options (PXE boot file, MTU, classless static routes). Addresses are leased: handed out for a fixed time and reused after expiry, so hosts are configured from one place.

#### DORA

![DHCP](/img/tr/net-04/03-dhcp.jpg)

*Figure 2.9.1. DHCP DORA, the lease timers and what to check when no lease arrives.*

The exchange has four messages: Discover, Offer, Request and Acknowledge. The first two are broadcasts, because the client has no address and does not know where the server is. The messages travel over UDP. The client uses port 68 and the server uses port 67. The client identifies itself by its MAC address (chaddr) and optionally by a client identifier (option 61). A server that sees the same client ID again can give the same address, which is how a static reservation works.

In simple words, the new node says "I need an address" to everyone. A server answers "you can have this one, for this long". The node replies "I will take that one". This request is again a broadcast, so other servers whose offers were ignored withdraw them. Finally the server confirms. Only after the ACK does the node configure the address. It may run an ARP probe to check for conflicts, and it sends a decline if it finds one.

### 2. Private addressing and why NAT exists

IPv4 has 32 bits, which cannot give every device a unique public address. RFC 1918 reserves private blocks that are not routed on the public Internet: `10.0.0.0/8`, `172.16.0.0/12` and `192.168.0.0/16`. Two other ranges matter too. `100.64.0.0/10` is carrier-grade NAT shared space (RFC 6598), and `169.254.0.0/16` is link-local.

Many networks reuse the same private ranges. So a Network Address Translator at the boundary rewrites addresses and ports, and that lets private hosts reach public ones through one or a few public addresses. NAT also became an accidental security boundary, because inbound connections are not forwarded without an explicit mapping. But NAT is not a firewall, and it gives no real security by itself.

### 3. Types of NAT

| Type | What changes | Typical use |
|---|---|---|
| **Static NAT (1:1)** | A fixed inside address matches a fixed outside address | Publish a server on a public IP; elastic IPs in the cloud |
| **PAT / NAPT / masquerade** | Many inside hosts share one outside address, distinguished by the translated **source port** | Home routers, NAT gateways, Cloud NAT, `iptables -j MASQUERADE` |
| **SNAT** | Rewrite the **source** address (the outbound direction) | Egress to the Internet, forcing a known source IP |
| **DNAT** | Rewrite the **destination** (inbound) | Port forwarding, load balancing (Kubernetes Services, Docker `-p`) |

PAT is the type you meet most often. A `MASQUERADE` rule is PAT: many hosts share one address because each connection gets its own port.

### 4. NAT on Linux

![NAT and PAT](/img/tr/net-04/04-nat.jpg)

*Figure 2.9.2. SNAT, DNAT, conntrack and hairpin NAT on Linux.*

NAT is done by netfilter, and conntrack tracks each flow. Netfilter has tables (filter, nat, mangle) and chains that are hooked at fixed points in the packet path. DNAT happens at PREROUTING, before the routing decision. SNAT and masquerade happen at POSTROUTING, after it. Only the first packet of a flow walks the NAT chains. Later packets are translated by the conntrack entry.

```bash
# Prerequisite: IP forwarding turned on
sudo sysctl -w net.ipv4.ip_forward=1

# --- iptables (legacy / iptables-nft) ---
sudo iptables -t nat -A POSTROUTING -s 10.0.0.0/24 -o eth0 -j MASQUERADE           # PAT, uses the outgoing interface's current address
sudo iptables -t nat -A POSTROUTING -s 10.0.0.0/24 -o eth0 -j SNAT --to-source 203.0.113.9   # PAT with a fixed address (faster, for static IPs)
sudo iptables -t nat -A PREROUTING -i eth0 -p tcp --dport 8443 -j DNAT --to-destination 10.0.0.20:443   # port forward
sudo iptables -A FORWARD -p tcp -d 10.0.0.20 --dport 443 -j ACCEPT                 # the filter still has to allow it
sudo iptables -t nat -L -n -v --line-numbers

# --- nftables equivalent ---
sudo nft add table ip nat
sudo nft 'add chain ip nat prerouting  { type nat hook prerouting  priority dstnat ; }'
sudo nft 'add chain ip nat postrouting { type nat hook postrouting priority srcnat ; }'
sudo nft add rule ip nat postrouting ip saddr 10.0.0.0/24 oifname "eth0" masquerade
sudo nft add rule ip nat prerouting  iifname "eth0" tcp dport 8443 dnat to 10.0.0.20:443
sudo nft list ruleset

# --- inspect translations ---
sudo conntrack -L | head            # entries show original and reply tuples
sudo conntrack -L -p tcp --dport 443
sudo conntrack -C ; sysctl net.netfilter.nf_conntrack_max net.netfilter.nf_conntrack_count
sudo conntrack -E                   # live events (NEW, UPDATE, DESTROY)
```

Use the last four lines to confirm that a rule works, instead of assuming it does.

#### Container and Kubernetes NAT

Docker's default `bridge` network gives containers addresses from 172.17.0.0/16 on `docker0`. Outbound traffic is masqueraded (`POSTROUTING ... MASQUERADE`). Published ports (`-p 8080:80`) add DNAT rules in a `DOCKER` chain, and Docker also changes the FORWARD policy. Inspect these with `iptables -t nat -S` and `docker network inspect`.

Kubernetes ClusterIP, NodePort and LoadBalancer Services are built from DNAT rules installed by kube-proxy. In iptables mode the chains are `KUBE-SERVICES`, `KUBE-SVC-*` and `KUBE-SEP-*`, where the endpoints are load balanced with probabilities. IPVS mode uses virtual servers with DNAT, and Cilium offers an eBPF replacement. Pod egress to the Internet is usually SNATed to the node address through masquerade, unless the CNI uses routable pod IPs. `externalTrafficPolicy: Local` preserves client IPs. Inspect with `iptables-save | grep KUBE-`, `ipvsadm -Ln` and `conntrack -L`. Because kube-proxy connections depend on conntrack, node conntrack tuning (`nf_conntrack_max`, hash size, timeouts) and UDP and DNS behaviour (retries and conntrack races) are part of running the cluster.

### 5. Troubleshooting

When an inside host cannot reach the Internet, work through the checks from the top, one layer at a time. Start with the host's own address, route and gateway. Then check the gateway's forwarding and rules, then the translation itself, then the return path. Counters tell you what the gateway actually did. Use `conntrack -S` (insert_failed, drop, early_drop), `dmesg | grep conntrack`, `ss -s`, `iptables -t nat -L -v -n` (per-rule packet counters), `nft list ruleset`, and `tcpdump -ni any host X` on both interfaces, so you can compare what goes in with what comes out.

For inbound DNAT, ask these questions. Does the reply leave through the same gateway? Is the server's default gateway the NAT box? Is a conflicting firewall rule in the FORWARD chain? Also check `sysctl net.ipv4.conf.*.rp_filter`, because strict reverse-path filtering can drop replies that take another path.

### 6. Common mistakes

- DHCP: two servers on one segment (or a lab router left on), pools that overlap static addresses, short leases for servers, reliance on one DHCP instance, and a routed VLAN without a relay, or with a relay that points at the wrong server.
- Gateways: a masquerade rule with the wrong interface or source, forgetting `ip_forward` or the FORWARD allow for DNAT traffic, treating NAT as a firewall, and leaving the FORWARD policy at accept.
- Capacity: ignoring conntrack capacity and timeouts (port exhaustion on shared egress addresses), overlapping private ranges when sites or clusters connect, and NAT inside an RDMA fabric.

### How it fails

In simple words, these are the DHCP and NAT failures seen most often. Each item gives the symptom, the cause and the first check.

1. **The node has a `169.254.x.x` address.** No DHCP reply arrived. The cause is a wrong VLAN, a missing relay, a full pool or a server that is down. Capture with `tcpdump` on the node while you run `networkctl renew`. If DISCOVER goes out and nothing comes back, the problem is between the node and the server.
2. **The node has an address, but the gateway is wrong.** A rogue DHCP server is answering faster than the real one. Check which server address sent the OFFER in the capture. Turn on DHCP snooping on the switch, and shut down the rogue device.
3. **Two machines have the same IP.** A static address sits inside the DHCP pool, or two servers handed out the same address. Run `arping -D -I eno1 10.50.0.11` to detect the duplicate. Move the static address outside the pool.
4. **A long job loses its network in the middle of the run.** The lease ran out while the DHCP server was down for maintenance. Check the lease timers in `networkctl status`. Use longer leases for compute nodes, or static addresses for servers.
5. **A PXE boot hangs at "TFTP".** The boot file is blocked, the path is wrong, or an MTU problem stops large transfers. Check the firewall, the `filename` option and the MTU, then capture the TFTP or HTTP requests on the boot server.
6. **Inside hosts cannot reach the Internet, but the gateway can.** IP forwarding is off, the FORWARD policy blocks the traffic, or the masquerade rule names the wrong interface. Check `sysctl net.ipv4.ip_forward`, `nft list ruleset`, and the packet counters on each rule.
7. **Replies to a DNAT-published service never arrive.** The return path does not go through the NAT box, or strict reverse-path filtering drops the reply. Check the default route on the backend, and `sysctl net.ipv4.conf.all.rp_filter`.
8. **Connections fail under load, and `dmesg` shows `table full`.** The conntrack table is full. Compare `conntrack -C` with `nf_conntrack_max`, then raise the maximum or shorten the timeouts. Count the flows per destination to find the source of the load.
9. **Many nodes fail to reach one registry after a while.** The shared SNAT address has run out of ports for that destination. Count the flows to that destination with `conntrack -L`. Add outside addresses to the SNAT pool, or use a mirror that stays inside the network.
10. **An inside client is reset when it uses the public name of an inside server.** Hairpin NAT delivers the reply to the wrong place. Use split DNS, so inside clients resolve the inside address, or add a masquerade rule for inside-to-inside traffic.

### Checkpoint questions (20)

<details>
<summary>7. What does it mean when a host configures itself with a `169.254.x.x/16` IPv4 address?</summary>

It is the IPv4 link-local (APIPA) range (RFC 3927): the DHCP client got zero OFFERs after retrying. Causes: a wrong switch VLAN, a missing `ip helper-address` relay, an exhausted DHCP pool, or a DHCP server that is down.
</details>

<details>
<summary>15. How does a NAT gateway suffer Port Exhaustion when 500 GPU nodes pull containers from the same registry simultaneously, and how do you prevent it?</summary>

A single public IP has at most about `64,000` ephemeral source ports per remote destination (IP and port pair). If 500 nodes open hundreds of parallel HTTPS streams to the same registry VIP, ports for that destination run out, `TIME_WAIT` makes it worse, and new connections fail. Fixes: multiple public IPs in the Cloud NAT or SNAT pool, Private Google Access / VPC endpoints / an internal registry mirror (Harbor, Dragonfly) that bypasses NAT, and pooled HTTP/2 connections.
</details>

<details>
<summary>20. Walk through the command checklist when an inside cluster node cannot reach the Internet through a Linux NAT gateway.</summary>

On the node: `ip -br addr`, `ip route`, `ping <gw>` (IP, default route, ARP to the gateway). On the gateway: confirm `sysctl net.ipv4.ip_forward` is `1` and check FORWARD chain drop counters (`nft list ruleset` or `iptables -L FORWARD -v -n`). Run `sudo tcpdump -ni <outside_if> icmp or port 443` while testing from the node: a still-private source on the outside interface means the POSTROUTING `MASQUERADE`/`SNAT` rule is wrong. Last, `conntrack -S` and `dmesg | grep conntrack` for `table full` or `insert_failed` drops.
</details>

## 2.10 HTTP, TLS and PKI basics

### Basics before you start

In simple words, HTTP is the language that web and API clients use to ask for things, and TLS is the lock that keeps those requests private and proves who answered. A certificate is the identity card that the server shows during the lock step. Most API failures sit in one of these three layers, so you need to know where each one begins.

Some words come up again and again in this part.

- **Request and response.** A client sends a request (for example "GET the models list"). The server sends back a response with a status code, headers and an optional body.
- **Header.** A line of metadata, such as `Content-Type: application/json`. Headers tell both sides how to read the body, how long to keep it and who is asking.
- **Proxy.** A middle server that forwards requests for you. A reverse proxy sits in front of the servers and receives requests from clients. An ingress controller is a reverse proxy inside Kubernetes.
- **Certificate.** A signed document that ties a public key to a name, such as `api.example.com`.
- **Certificate authority (CA).** The trusted party that signs certificates. Your machine trusts a list of CAs.

A tiny example. Your client asks for `https://api.example.com/v1/models`. The client first checks the name with DNS, then sets up TLS. The server shows its certificate, the client checks that the name matches and that a trusted CA signed it, and then the request travels inside the encrypted channel. The server replies `200 OK`. If any step fails, the client stops and reports the error at that step, which is why the error message tells you where to look.

### 1. HTTP in practice

HTTP is a request and response protocol at the application layer. The client sends a method, a target, headers and an optional body. The server returns a status, headers and an optional body. HTTP is stateless by design, so state travels in cookies, tokens or application sessions.

```text
GET /v1/models HTTP/1.1
Host: api.example.com
Accept: application/json
Authorization: Bearer eyJ...

HTTP/1.1 200 OK
Content-Type: application/json
Content-Length: 142
Cache-Control: max-age=60
```

Read the first line of each message first. That is the method and target in a request, and the status in a response. Methods matter most when you retry. `GET`, `PUT` and `DELETE` are idempotent, which means doing the same request twice has the same effect as doing it once. `POST` is not idempotent, so a retry can create a second record.

| Part | Notes |
|---|---|
| Methods | `GET` (read, safe, idempotent), `HEAD`, `POST` (create or process, not idempotent), `PUT` (replace, idempotent), `PATCH`, `DELETE` (idempotent), `OPTIONS` (CORS preflight, capabilities) |
| Status codes | 1xx informational, 2xx success (200, 201, 204), 3xx redirection (301/302/307/308, 304 Not Modified), 4xx client error (400, 401 unauthenticated, 403 forbidden, 404, 408, 409, 413, 429 rate limited), 5xx server error (500, 502 bad gateway, 503 unavailable, 504 gateway timeout) |
| Headers | `Host`, `Content-Type` and `Content-Length`, `Authorization`, `Cookie` and `Set-Cookie`, `Cache-Control`, `ETag` and `If-None-Match`, `Accept-*`, `User-Agent`, `X-Forwarded-For` and `Forwarded`, `Retry-After`, `Upgrade` (WebSocket) |
| Bodies | JSON, form data, multipart, binary. Streaming uses chunked transfer encoding or SSE for token streams. Large uploads use multipart or presigned URLs |

#### Status codes point to the layer

![HTTP status codes](/img/tr/net-04/05-http.jpg)

*Figure 2.10.1. Status codes by family, HTTP versions and curl options.*

Status codes show where a failure happened. A 502, 503 or 504 from a load balancer or ingress points to the upstream, not to the client. A 504 is an upstream timeout, which means the model server may be slow, or the proxy timeout is shorter than the inference time. A 499 from nginx means the client went away first. A 429 is rate limiting. A 413 means the body is bigger than a proxy limit, which is common with big prompts or uploads. A 401 means the request is unauthenticated, and a 403 means it is authenticated but not allowed.

#### curl as a diagnostic tool

```bash
curl -v https://api.example.com/v1/models                  # request/response headers, TLS handshake summary
curl -sS -o /dev/null -w 'dns=%{time_namelookup} tcp=%{time_connect} tls=%{time_appconnect} ttfb=%{time_starttransfer} total=%{time_total} code=%{http_code}\n' https://api.example.com/
curl --resolve api.example.com:443:10.0.0.5 https://api.example.com/    # bypass DNS (test a specific backend with correct SNI/Host)
curl -k https://10.0.0.5/ -H 'Host: api.example.com'                   # skip verification (testing only)
curl --cacert /etc/ssl/internal-ca.pem --cert client.pem --key client.key https://mesh.internal/   # mTLS
curl --http2 -I https://example.com ; curl --http3 -I https://example.com
curl -x http://proxy:3128 https://example.com               # via proxy
curl --connect-timeout 3 --max-time 10 --retry 2 URL
```

The `-w` timing shows where time goes. A long `time_namelookup` points to DNS. A long gap between `time_connect` and `time_appconnect` is the TLS handshake. A long gap before `time_starttransfer` is server processing, which for inference means model latency. The timing turns "the API feels slow" into a specific claim.

### 3. TLS

TLS sits between the application and TCP, or inside QUIC, and gives an authenticated, encrypted, integrity-protected byte stream. SSL is its obsolete predecessor. TLS has three parts. The handshake protocol negotiates parameters, authenticates the peer and derives keys. The record protocol fragments and protects each record. Alerts report errors. HTTPS is HTTP over TLS on port 443. Other protocols use STARTTLS upgrades (SMTP, IMAP) or implicit TLS on a different port.

#### The handshake (TLS 1.3)

![TLS](/img/tr/net-04/06-tls.jpg)

*Figure 2.10.2. The TLS 1.3 handshake and how to check a certificate.*

The steps below follow the handshake from the first client message to the first request. After the `ServerHello`, both sides hold handshake keys, so everything else is encrypted, including the certificate.

TLS 1.3 needs one round trip instead of two. The client guesses the key exchange and sends its key share in the first message, and the server sends its key share straight back. Only forward-secret key exchange is allowed, so static-RSA key transport is gone. The certificate and handshake messages are encrypted. Ciphers come from a reduced set of strong AEAD options (AES-GCM and ChaCha20-Poly1305), and compression and renegotiation are removed. 0-RTT resumption allows early data, but that data can be replayed, so use it only for idempotent requests.

Round trips matter. TCP setup takes 1 RTT. TCP plus TLS 1.2 takes 3 RTTs, and TCP plus TLS 1.3 takes 2 RTTs, so TLS 1.3 saves a whole round trip before the first request byte.

TLS 1.2 had client hello, server hello, certificate, server key exchange, client key exchange, change cipher spec and finished messages. With old RSA key transport, the client encrypted a random pre-master secret under the server's public key. So stealing the server key later could decrypt recorded sessions, which forward secrecy fixes. Change cipher spec signals that encryption starts. The finished message authenticates the whole transcript, so tampering is detected.

#### Inspecting TLS with openssl

```bash
openssl s_client -connect api.example.com:443 -servername api.example.com -showcerts </dev/null    # handshake, chain, verify result
openssl s_client -connect host:443 -servername host -tls1_3 -alpn h2 </dev/null 2>&1 | egrep 'Protocol|Cipher|ALPN|Verify|subject|issuer'
openssl s_client -connect host:443 -servername host </dev/null 2>/dev/null | openssl x509 -noout -subject -issuer -dates -ext subjectAltName,basicConstraints,keyUsage,extendedKeyUsage
openssl x509 -in cert.pem -noout -text                  # everything in a certificate
openssl x509 -in cert.pem -noout -checkend 2592000      # exit non-zero if it expires within 30 days
openssl verify -CAfile ca.pem -untrusted intermediate.pem leaf.pem
openssl s_client -connect host:443 -servername host -status </dev/null | grep -A5 'OCSP'      # stapled OCSP
echo | openssl s_client -connect host:443 2>/dev/null | openssl x509 -noout -fingerprint -sha256
```

### 4. Certificates and public-key infrastructure

A **certificate** (X.509) binds a public key to an identity, and a certificate authority (CA) signs it, much like a passport. The important fields are the subject, the issuer, the validity dates (notBefore and notAfter), the public key, and the Subject Alternative Names (SAN). The SAN lists the DNS names or IPs the certificate is valid for. Browsers and modern libraries ignore the old CN field. Other fields include key usage and extended key usage (serverAuth, clientAuth), basic constraints (whether this certificate is a CA), the authority and subject key identifiers, the CRL and OCSP URLs, and the issuer's signature.

Trust flows down from a root. The client knows the root, the root vouches for an intermediate, and the intermediate vouches for the server. A client builds a chain from the leaf up to a trusted root, using the intermediates that the server presents. It then checks each signature, the validity dates against its own clock, the key usage and basic constraints, the name against the SAN, and the revocation status if that is enabled.

### 5. Troubleshooting TLS and HTTP

| Symptom (typical message) | Likely cause | Check |
|---|---|---|
| `certificate has expired` / `not yet valid` | Expired cert, or clock skew | `openssl x509 -dates`, `date`, `chronyc tracking` |
| `unable to get local issuer certificate` / `unknown authority` | Missing intermediate on the server, or CA not in the trust store | `s_client -showcerts`, `openssl verify`, `update-ca-certificates` |
| `hostname mismatch` / `no alternative certificate subject name matches` | Name not in SAN; connecting by IP or by an alias; wrong default cert (no SNI) | `x509 -ext subjectAltName`, `-servername`, `--resolve` |
| `self-signed certificate in chain` | Private CA not trusted by this client | Install the CA. Do not disable verification |
| `handshake failure` / `no shared cipher` / `protocol version` | TLS version or cipher policy mismatch (old client, FIPS profile) | `s_client -tls1_2` or `-tls1_3`, `nmap --script ssl-enum-ciphers`, server config |
| `bad certificate` / `certificate required` (mTLS) | Client cert missing, invalid, not signed by the expected CA, or wrong EKU | Server logs, `s_client -cert -key` |
| Intermittent `connection reset` after idle | Idle timeouts differ across client, LB and server | `curl -v` timing, LB settings, keepalive and pool lifetimes |
| Works with `curl -k` only | Verification problem (see above). Never leave `-k` in production | |
| `502` / `503` / `504` | Upstream down, slow, unhealthy, wrong port, or wrong protocol (HTTP vs HTTPS to the backend) | Proxy and upstream logs, `curl --resolve` direct to the backend |
| Large uploads fail | Body size limits (`client_max_body_size`), timeouts, MTU and MSS problems | Proxy config, `413` |
| HTTP/2 stalls | One TCP loss affects all streams. GOAWAY on max-age. Proxy buffering | `curl --http2 -v`, tcpdump, `nstat` |

Several rows come down to a missing CA, a name missing from the SAN, or a drifted clock. When you cannot tell which layer fails, work up the stack. Use `dig` for DNS, `nc -zv` or `ss` for TCP, `openssl s_client -servername` for TLS, `curl -v` for HTTP, and then the application. Compare against a known-good client. Capture with `tcpdump` and Wireshark. The TLS 1.3 handshake is encrypted after the ServerHello, so export `SSLKEYLOGFILE` if you need to decrypt it in Wireshark in a lab.

### 6. Common mistakes

- Turning off verification (`-k`, `verify=False`, `InsecureSkipVerify`) to make an error go away and leaving it in production. Treating HTTPS as proof of a trustworthy site, or treating encryption as authentication.
- No expiry monitoring or automated renewal, servers that omit the intermediate, certificates without a SAN, and wildcard certificates copied everywhere (a large blast radius).
- World-readable, Git-committed or cross-environment-shared private keys, and a private root trusted on only some nodes, images or runtimes.
- Terminating TLS everywhere without a plan for mTLS, idle timeouts and buffering of streaming responses. Ignoring clock synchronisation. Leaving old protocol versions and weak ciphers enabled for convenience.

### How it fails

In simple words, these are the HTTP and TLS failures seen most often. Each item gives the symptom, the cause and the first check.

1. **A request returns 401 or 403, and the team thinks the network is broken.** A 401 means the credentials are missing or invalid. A 403 means the credentials work, but the policy says no. Read the response body and the `WWW-Authenticate` header, then check the token or the role.
2. **A 502 appears right after a deploy.** The proxy could not reach the new backend. The usual causes are a wrong port, HTTP sent to an HTTPS backend, or a pod that is not ready. Read the proxy error log. A line about `connect() failed (111: Connection refused)` means nothing listens on that port.
3. **A 504 appears only on long generations.** The proxy's read timeout is shorter than the generation time. Check that the `curl -w` total time is close to the timeout value. Raise the proxy read timeout above the longest generation.
4. **A 413 appears on large prompts or uploads.** The proxy body limit is too small. Check `client_max_body_size` (or its equivalent) and raise it to fit the largest request.
5. **The first request after an idle gap fails with a reset.** A load balancer closed the idle connection before the client pool did. Make the server or load balancer idle timeout longer than the client pool's idle time, and enable keepalive pings.
6. **Streaming tokens arrive in one burst at the end.** The proxy buffers the response. Turn off buffering for that route, and send `X-Accel-Buffering: no` where it is supported.
7. **`certificate has expired`.** The leaf or an intermediate is past its `notAfter` date. Check with `openssl x509 -noout -dates` and `-checkend`, and check the clock with `date`. Renew through the ACME client, cert-manager or the kubeadm renewal path.
8. **`unable to get local issuer certificate`, but the browser works.** The server did not send its intermediate. A browser can fetch it, but curl, Go and Python cannot. Fix the server's chain, for example by using the full-chain file in nginx.
9. **`hostname mismatch` when you connect by IP.** The name is not in the SAN, or SNI is missing, so the server sent a default certificate. Connect by name with `--resolve`, and confirm the SAN with `-ext subjectAltName`.
10. **The call works only with `curl -k`.** That is a verification problem, not a network problem. Fix the trust store or the chain. Never leave `-k` in production code.
11. **`handshake failure` after a client upgrade or a policy change.** The client and server share no protocol version or cipher. Compare `s_client -tls1_2` and `-tls1_3` results, and check the server's cipher policy.
12. **`certificate required` for an mTLS service.** The client did not present a certificate, or the certificate was signed by a CA the server does not trust, or its extended key usage is wrong. Check the server log, then run `s_client -cert -key` with the client's files.
13. **`not yet valid` on a machine that was just set up.** The clock is wrong, so the certificate looks like it is from the future. Check `chronyc tracking`, and fix the NTP source before you touch the certificate.

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, then get evidence, then fix the smallest thing you can, and finally check that the symptom is gone.

These four cases use only the commands and ideas from this chapter. Read each output, and decide what the next command should be.

#### Case 1: DNS works for some names only

Situation: on a GPU node, `gpu01` and other short names resolve at once. A call to `storage.partner.net` takes about 5 seconds before it succeeds. Adding a trailing dot, `storage.partner.net.`, makes the same call return at once. Other nodes in the same rack do not show the delay.

What you check first:

1. `cat /etc/resolv.conf` to read the `search` line, the `ndots` option and the order of the `nameserver` lines.
2. `time getent hosts storage.partner.net` and `time getent hosts storage.partner.net.`, to compare the two timings.
3. `resolvectl status` to see which interface and server systemd-resolved uses for the lookup.
4. `sudo tcpdump -ni any port 53` in one window, and `getent hosts storage.partner.net` in another. Read the names in the queries.

What the output tells you: the capture shows queries such as `storage.partner.net.dc1.example.com` and `storage.partner.net.example.com` that come back NXDOMAIN, before the bare name is queried. That is the search list at work. A name with fewer than `ndots` dots (here 2 dots, with `ndots:5`) is expanded through every search domain first. A trailing-dot name is sent once and returns at once. If the 5-second pause is one query that was never answered, look at the nameserver order. The first server may be dead.

The fix: use the trailing-dot name in the application configuration, or lower `ndots` for this host or pod. If one resolver is dead, move it down the list, or set `options timeout:1 attempts:2 rotate`. Then run the two `getent` timings again to confirm that the delay is gone.

#### Case 2: certificate expired or chain incomplete

Situation: a training job's client fails to reach `https://models.internal.example.com`. Its error is either `certificate has expired`, or `unable to get local issuer certificate`. A browser on a laptop opens the same URL with no warning.

What you check first:

1. `date` and `chronyc tracking` to confirm that the local clock is right.
2. `echo | openssl s_client -connect models.internal.example.com:443 -servername models.internal.example.com 2>/dev/null | openssl x509 -noout -subject -issuer -dates` to read the leaf certificate.
3. `openssl s_client -connect models.internal.example.com:443 -servername models.internal.example.com -showcerts </dev/null | grep -c 'BEGIN CERTIFICATE'` to count the certificates that the server sends.
4. `openssl verify -CAfile /etc/ssl/certs/ca-certificates.crt -untrusted chain.pem leaf.pem` if you have the server's intermediate, or the same check with the internal CA file.

What the output tells you: a `notAfter` date in the past means the certificate has expired. The verify output then shows `error 10 at 0 depth lookup: certificate has expired`. If the count is 1 and the verify output shows `unable to get local issuer certificate` (code 20), the server sent only the leaf, so the intermediate is missing. A browser works because it fetches the intermediate by itself. The job's client does not.

The fix: for an expired certificate, renew it through the ACME client, cert-manager or the internal CA, and deploy it. Then check `-checkend` for the new lifetime. For a missing intermediate, change the server to serve the full chain, meaning the leaf followed by the intermediate, and reload it. If the root is private, install it in the client's trust store. Never fix it with `-k`. Confirm with `curl -v` that the handshake now verifies.

#### Case 3: DHCP lease not obtained

Situation: a new GPU node boots, and its management interface `eno1` shows a `169.254.x.x` address. It never gets the `10.50.0.x` address that the provisioning VLAN should give it.

What you check first:

1. `ip -br addr show eno1` and `ip link show eno1` to see the address and the link state.
2. `networkctl status eno1` and `journalctl -u systemd-networkd -b | grep -i dhcp` for the client's side of the exchange.
3. `sudo tcpdump -ni eno1 -vvv 'port 67 or port 68'` in one window, then `sudo networkctl renew eno1` in another. Read the packets.
4. On the switch, check the access VLAN of the port, and on the router check `ip helper-address` for that subnet.
5. On the DHCP server, check how many addresses are free in the scope.

What the output tells you: if the capture shows DISCOVERs with no OFFER back, the DHCP server does not receive or answer the request. Check the VLAN and the relay, then the server's logs and pool. If an OFFER comes back but the node never sends a REQUEST, the client is rejecting it. Check the link and the client's logs. If the server sends a NAK, the requested address is not valid on this subnet, which often means the node moved networks. If the link is down, the capture is empty, so fix the cable, the port or the speed first.

The fix: put the switch port into the provisioning VLAN, or add the relay on the router. If the scope is full, free stale leases or enlarge the pool. Then run `sudo networkctl renew eno1` and read `ip addr show eno1` again. A real lease shows the `dynamic` flag and a `valid_lft` value that counts down.

#### Case 4: 502 and 504 behind a proxy

Situation: an inference API behind an nginx ingress returns `502 Bad Gateway` for some requests and `504 Gateway Timeout` for long generations. The backend pods show `Running` and no restarts.

What you check first:

1. `curl -sS -o /dev/null -w 'code=%{http_code} ttfb=%{time_starttransfer} total=%{time_total}\n' https://api.example.com/v1/chat` to see the status and where the time goes. Run it with a short prompt and with a long one.
2. `kubectl -n ingress-nginx logs <ingress-pod> --since=15m | grep -E ' (502|504) '` to read the error lines the proxy wrote.
3. `kubectl get endpoints <service-name> -o wide` to confirm that the service has ready backends.
4. `curl -sS -o /dev/null -w '%{http_code}\n' --resolve api.example.com:443:<pod-ip> https://api.example.com/v1/chat` to call a backend pod directly. For a plain HTTP backend, use an `http://` URL on the pod's port.

What the output tells you: a 504 with a total time close to the proxy read timeout, and a log line that reads `upstream timed out (110: Connection timed out) while reading response header from upstream`, means the model answered too late for the proxy. A 502 with `connect() failed (111: Connection refused)` means the proxy reached an address where nothing listens, which often means a wrong port or an unready pod. A 502 with `upstream prematurely closed connection` means the backend closed the connection mid-request, and an out-of-memory kill is a common reason. If the direct call to the pod works and the call through the proxy fails, the fault is in the proxy layer.

The fix: raise the proxy read timeout above the longest generation, and turn off buffering on the streaming route. Fix the backend port or protocol, and fix the readiness probe if pods are added before they are ready. If the backend dies mid-request, read its logs for out-of-memory events. Then repeat the same `curl` call and confirm that both codes are gone.

### Checkpoint questions (20)

<details>
<summary>1. Which HTTP methods are idempotent, how do `401` and `403` differ, and how do `502`, `503` and `504` differ?</summary>

`GET`, `HEAD`, `PUT`, `DELETE` and `OPTIONS` are idempotent (repeating an identical request has the same intended effect as sending it once), `POST` is not. `401 Unauthorized` means unauthenticated (credentials missing or invalid), `403 Forbidden` means authenticated but not allowed by policy. At a reverse proxy or load balancer, `502 Bad Gateway` means the upstream reset the connection or sent an invalid response, `503 Service Unavailable` means no healthy upstream endpoint in the pool, and `504 Gateway Timeout` means the upstream (such as a slow LLM inference call) did not respond before the proxy's read timeout.
</details>

<details>
<summary>13. Which certificates must a server send during the TLS handshake, and why does omitting the Intermediate CA break `curl` and Go while working in Chrome?</summary>

The leaf certificate followed by all required intermediates, not the root (the client already holds it). Desktop browsers download a missing intermediate from the leaf's Authority Information Access (AIA) URL or use their cache. CLI and API clients (`curl`, Go, Python, Java, `containerd`) do not chase AIA and fail at once with `unable to get local issuer certificate` or `x509: certificate signed by unknown authority`.
</details>

<details>
<summary>16. How do you test a specific backend server IP (`10.0.0.5`) with `curl` while still sending the right `SNI` and verifying the `api.example.com` certificate?</summary>

`curl --resolve api.example.com:443:10.0.0.5 https://api.example.com/`. By contrast `curl https://10.0.0.5/ -H 'Host: api.example.com'` omits the name from TLS SNI and fails SAN verification unless you add `-k`. `--resolve` overrides only the IP lookup and keeps SNI, SAN verification and the HTTP `Host:` header as `api.example.com`.
</details>

<details>
<summary>18. Where do `kubeadm` Kubernetes cluster certificates live, when do they expire, and how do you check and renew them?</summary>

`kubeadm` stores cluster CAs (`ca.crt`, `etcd/ca.crt`, `front-proxy-ca.crt`, valid 10 years) and leaf component certificates (`apiserver.crt`, `apiserver-kubelet-client.crt`, `etcd/server.crt`, valid **1 year**) in `/etc/kubernetes/pki/`. Check with `sudo kubeadm certs check-expiration`, renew with `sudo kubeadm certs renew all`, then restart the control-plane static pods.
</details>
