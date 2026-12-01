---
id: "ph-net-04"
title: "DNS, DHCP, NAT, HTTP and TLS"
sidebar_label: "4. DNS, DHCP, NAT, TLS"
sidebar_position: 4
description: "How DNS resolution works and fails, DHCP, NAT and PAT, HTTP basics, TLS and certificates."
---

# DNS, DHCP, NAT, HTTP and TLS

## 2.8 DNS in depth: resolution, records, resolvers and caching

### 1. The structure of DNS

![DNS structure and how a lookup works](/img/linux-prelims/64a-dns-structure-lookup.jpg)

*Figure: DNS hierarchy, recursive and authoritative servers, and caching.*

DNS maps **names to data**, mostly addresses. It is a distributed, hierarchical, replicated database whose namespace is a tree: the root (`.`), then top-level domains (`com`, `org`, `io`, country codes), then second-level domains (`example.com`), then subdomains (`gpu01.dc1.example.com`).

A **fully qualified domain name (FQDN)** ends with a dot (`gpu01.dc1.example.com.`). The trailing dot marks the name as absolute ("start from the root"). Without it a resolver may append **search domains**.

A **zone** is an administrative portion of the tree served by a set of authoritative servers: `example.com` can hold its subdomains in the same zone or delegate them to other zones with NS records. A **domain** is a position in the tree, a zone is a unit of management.

**Delegation** runs through the parent zone, which holds NS records for the child plus glue `A`/`AAAA` records when the name servers sit inside the delegated zone. Glue solves a chicken-and-egg problem: to find the server for `example.com` you would otherwise have to resolve a name inside `example.com` first.

**Authoritative servers** hold the zone data and answer with the `aa` flag set. **Recursive resolvers** are the caching "DNS servers" in `resolv.conf`: they walk the tree for clients and cache answers. **Stub resolvers** (libc or systemd-resolved on each host) just ask a recursive resolver. Keep these roles separate: a server that is both authoritative and open-recursive is a security problem (reflection and amplification).

**Replication.** A primary holds the editable zone, and secondaries copy it by **zone transfer** (AXFR full, IXFR incremental), triggered by NOTIFY and governed by the SOA serial ("has the version number gone up?"). Modern setups often use API-driven zone management (Route 53, Cloud DNS). Decide early which server holds the editable copy of each zone.

### 2. How a lookup actually works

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

**Iterative versus recursive.** The stub sends one *recursive* query (RD bit set: "get me the final answer"). The recursive resolver makes *iterative* queries, following **referrals** ("I do not know, ask that server") down the tree. Root and TLD NS sets are almost always cached, so a typical lookup costs 0 to 1 upstream queries. On a cold cache: root says "ask the `com` servers", the `com` server says "ask the `example.com` servers", and the authoritative server returns the address, which the resolver caches for the TTL.

**TTL.** Every record has a time-to-live in seconds. Low TTLs allow fast failover but cost queries, high TTLs reduce load but delay changes. To plan a change, lower the TTL *before* it, at least one old-TTL interval earlier, because caches worldwide still hold the old answer for up to the old TTL.

**Negative caching.** NXDOMAIN and NODATA answers are cached for the negative TTL (the SOA `minimum` field, RFC 2308). A name queried before it was created can keep failing for minutes after you create it.

**Transport.** DNS uses UDP/53 by default and TCP/53 for large answers (signalled by the `TC` truncation bit), zone transfers, and DoT/DoH. **EDNS(0)** advertises larger UDP payloads (commonly 1232 bytes, to avoid fragmentation) and carries DNSSEC flags. Firewalls that block TCP/53 or fragments break big answers (DNSSEC, long TXT).

**Response codes.** `NOERROR` (succeeded, with or without data), `NXDOMAIN` (name does not exist), `SERVFAIL` (resolver could not get an answer: upstream timeout, DNSSEC failure, lame delegation), `REFUSED` (policy), `FORMERR`.

**Anycast and latency.** Public resolvers and root servers are anycast. Your latency to your own resolver (cloud-provided at 169.254.169.254 or the VPC resolver) dominates the DNS cost users see, so check it first.

### 3. Resource records

![DNS records, dig and Linux name resolution](/img/linux-prelims/64b-dns-records-dig-resolv.jpg)

*Figure: Resource records, dig, and how a Linux host resolves names.*

| Type | Purpose | Example |
|---|---|---|
| **A** | IPv4 address | `gpu01  IN A 10.20.0.45` |
| **AAAA** | IPv6 address | `gpu01  IN AAAA 2001:db8::45` |
| **CNAME** | Alias to another name (no other records may coexist at the same name; not allowed at the zone apex) | `www IN CNAME lb.example.com.` |
| **NS** | Name servers for a zone/delegation | `example.com. IN NS ns1.example.com.` |
| **SOA** | Start of authority: primary NS, admin mailbox, serial, refresh, retry, expire, negative TTL | one per zone |
| **MX** | Mail exchanger (priority, host) | `IN MX 10 mail.example.com.` |
| **TXT** | Free text: SPF, DKIM, DMARC, domain verification, ACME challenges | `_acme-challenge IN TXT "..."` |
| **SRV** | Service location: priority, weight, port, target | `_etcd-server-ssl._tcp IN SRV 0 5 2380 etcd1` |
| **PTR** | Reverse mapping (address to name) in `in-addr.arpa` / `ip6.arpa` | `45.0.20.10.in-addr.arpa. IN PTR gpu01.example.com.` |
| **CAA** | Which CAs may issue certificates | `IN CAA 0 issue "letsencrypt.org"` |
| **SVCB / HTTPS** | Service binding: ALPN (h2, h3), ports, IP hints | newer, used by browsers for HTTP/3 |
| **DS / DNSKEY / RRSIG / NSEC(3)** | DNSSEC chain-of-trust material | section 8 |
| **ALIAS/ANAME** | Provider-specific "CNAME at the apex" | Route 53 alias, Cloudflare flattening |

A minimal zone file (note per-NIC names such as `gpu01-ib` for fabric interfaces):

```text
$ORIGIN dc1.example.com.
$TTL 300
@        IN SOA ns1.dc1.example.com. hostmaster.example.com. (
                2026102301 ; serial (YYYYMMDDnn)
                3600       ; refresh
                600        ; retry
                1209600    ; expire
                300 )      ; negative TTL
         IN NS  ns1
         IN NS  ns2
ns1      IN A   10.20.0.10
ns2      IN A   10.20.0.11
gpu01    IN A   10.20.0.45
gpu01-ib IN A   10.100.0.45      ; per-NIC names for fabric interfaces
gpu01    IN AAAA 2001:db8:20::45
login    IN CNAME gpu-login01
_slurmctld._tcp IN SRV 0 0 6817 slurm-ctl
```

**Round-robin DNS** returns several A records in rotating order and clients usually try the first. It has no health checks, so production uses health-checked records (cloud DNS routing policies), anycast or a load balancer (chapter 2.20).

**Reverse DNS** answers "who lives at this address?" SSH and mail servers may do reverse lookups, and MPI, Slurm, Kerberos and NFS sometimes require forward and reverse to agree (**forward-confirmed reverse DNS**). Slow reverse lookups cause slow logins (`UseDNS no` in sshd turns it off). Octets are reversed because an address is most specific at its right end while DNS names are most specific at the left: `10.20.0.45` becomes `45.0.20.10.in-addr.arpa.`, so delegation follows the address blocks (/8, /16, /24; smaller blocks need classless delegation via CNAME tricks). When you add a node, create its forward and reverse records together.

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

A `dig` answer has a **header** (status such as `NOERROR`, flags `qr rd ra aa tc ad`, counts), the **question**, the **answer** (name, remaining TTL, class, type, data), **authority** and **additional** sections, and a footer with query time, server and size. Flags tell you most: `aa` authoritative, `ra` recursion available, `tc` truncated (retry over TCP), `ad` validated with DNSSEC. A cached answer's TTL counts down, so ask twice a few seconds apart: if the number dropped, you hit a cache.

**Important distinction.** `dig` and `nslookup` talk DNS straight to the server you name (or the first in `resolv.conf`), skipping `/etc/hosts`, nsswitch, libc search-path logic and NSS modules. `getent hosts`, `ping` and `curl` go through the C library like your application. When `dig` works but the application fails (or the reverse), compare `dig` with `getent hosts`, then check `nsswitch.conf`, search domains and which resolver the application uses (Go, Java and musl images each behave differently). Run `getent hosts` on the failing machine before you blame the DNS server.

### 5. How a Linux host resolves names

A `getaddrinfo()` call passes through several local files and helpers before a question leaves the machine, and when a lookup hangs on one host and not another the cause is often this local path.

1. The application calls a library function and does not care how the lookup works.
2. The library follows `/etc/nsswitch.conf`, which usually says to check `/etc/hosts` first.
3. If it chooses DNS, it reads the configured name server and sends the request over the network.
4. The server replies with the address and the library returns it.

Real systems add helpers, but every helper is a shortcut on this road. When names resolve slowly or wrongly, start at `/etc/nsswitch.conf` and trace downward.

`/etc/nsswitch.conf` sets the order of sources for `hosts:` (`files` = `/etc/hosts`, `dns`, `myhostname`, `resolve` for systemd-resolved, `mdns4_minimal` for `.local`). Changing it affects every libc-based program.

`/etc/hosts` holds static mappings (first match wins). Use it for `127.0.0.1 localhost`, the host's own name and a few bootstrap entries, not as a cluster-wide database. A classic Debian quirk: `127.0.1.1 hostname` makes the host resolve its own name to loopback, which breaks MPI and Kerberos assumptions because peers hear "I am at 127.0.0.1".

`/etc/resolv.conf` holds `nameserver` lines (up to 3 used), `search` domains, and `options` such as `ndots:N`, `timeout:`, `attempts:`, `rotate`, `edns0`. It is often a symlink managed by systemd-resolved (`/run/systemd/resolve/stub-resolv.conf`), NetworkManager, `resolvconf` or cloud-init, so hand edits are overwritten: configure the manager instead (netplan `nameservers`, `nmcli`, `resolved.conf`). A `127.0.0.53` or `127.0.0.1` nameserver means a local caching daemon (systemd-resolved, dnsmasq, nscd, BIND).

systemd-resolved provides a stub at 127.0.0.53 with a cache, per-interface DNS servers and routing domains, which give you **split DNS** (send `corp.example.com` to the VPN's resolver, everything else to the default). It also handles LLMNR and mDNS and supports DNSSEC and DoT. Inspect with `resolvectl status/query/statistics/flush-caches`, configure in `/etc/systemd/resolved.conf`. mDNS and LLMNR fill the local-name gap by multicasting a request for a name.

**Search domains and `ndots`.** With `search dc1.example.com example.com` and `ndots:1` (glibc default), `gpu01` is tried as `gpu01.dc1.example.com`, then `gpu01.example.com`, then `gpu01.`. A name with at least `ndots` dots is tried as absolute *first*. A trailing dot always means absolute and sends exactly one query, which is why trailing-dot FQDNs are the first fix for slow lookups in a busy cluster. Every failed expansion costs a query and its latency.

**Timeouts** add the most delay. glibc defaults to 5 s per attempt with 2 attempts per nameserver, so one dead resolver at the front of the list stalls every lookup 5 to 10 s. Mitigate with `options timeout:1 attempts:2 rotate` or a local caching resolver that fails over quickly.

**Caching depends on the program.** glibc does **not** cache (unless nscd or systemd-resolved does). The JVM caches positive lookups per `networkaddress.cache.ttl` (forever by default under a security manager). Go caches nothing and resolves on each call. nginx resolves upstream names **only at startup** unless you use a variable plus a `resolver`. Know your application's behaviour before relying on DNS failover.

#### Hostnames

The hostname lives in `/etc/hostname` (`hostnamectl set-hostname`), and `hostname -f` should resolve to the primary address. GCP sets names via DHCP, metadata and an internal zone (`<instance>.<zone>.c.<project>.internal`). Give clusters predictable names such as `gpu-rack03-node07`, because Slurm node definitions, MPI hostfiles, monitoring labels and certificates all depend on them.

### 6. DNS in Kubernetes and containers

![DNS in Kubernetes, diagnosis and the 5-second delay case](/img/linux-prelims/64c-dns-k8s-diagnose.jpg)

*Figure: CoreDNS and ndots, DNS diagnosis, and the random 5-second delay case study.*

A pod's resolver settings differ from the node's. The kubelet generates `/etc/resolv.conf`:

```text
search my-ns.svc.cluster.local svc.cluster.local cluster.local dc1.example.com
nameserver 10.96.0.10
options ndots:5
```

The nameserver is the **CoreDNS** service (`kube-dns`). It resolves `<service>.<namespace>.svc.cluster.local` to ClusterIPs. For **headless** services (used by StatefulSets and distributed training frameworks) it returns pod IPs, such as `worker-0.trainer.ns.svc.cluster.local`. Everything else is forwarded to the node's upstream resolvers.

**`ndots:5`** means any name with fewer than five dots is first tried through every search domain. A lookup for `api.example.com` (2 dots) produces `api.example.com.my-ns.svc.cluster.local`, then `...svc.cluster.local`, then `...cluster.local`, then `...dc1.example.com`, each returning NXDOMAIN before the real query: 5 queries for each of `A` and `AAAA`. This overloads CoreDNS and adds latency, and conntrack and UDP races cause the infamous 5-second delays on older kernels.

Fixes (combinable): use FQDNs with a trailing dot in hot paths, set `dnsConfig.options: ndots: 1` or `2` per pod, deploy NodeLocal DNSCache (a per-node cache on a link-local IP that avoids conntrack and cross-node hops), and scale CoreDNS (autoscaler or more replicas, tune `cache` and `forward`).

To debug: `kubectl exec pod -- cat /etc/resolv.conf`, start a helper pod (`kubectl run -it --rm dnsutils --image=registry.k8s.io/e2e-test-images/jessie-dnsutils -- sh`) and run `dig` inside it, read CoreDNS logs (`kubectl logs -n kube-system -l k8s-app=kube-dns`), check the Corefile (`kubectl -n kube-system get cm coredns -o yaml`), and watch metrics (`coredns_dns_requests_total`, `coredns_dns_responses_total{rcode}`, latency histograms). Also confirm the nodes' own resolvers work.

Docker and Podman containers copy or proxy the host's resolvers, and custom networks have an embedded DNS at 127.0.0.11 that resolves container names. Alpine/musl handle search lists and TCP fallback differently from glibc, so run DNS tests inside the same image the pod uses.

### 10. Diagnosing DNS problems

Test one layer at a time:

1. Compare `getent hosts NAME`, `dig NAME` and `resolvectl query NAME`. Do they agree? (Start here every time.)
2. `dig +trace NAME` tests the authoritative chain without caches, then `dig @auth-ns NAME` against each authoritative server. Inconsistent answers mean a broken secondary, so compare SOA serials.
3. Check EDNS size issues with `dig +tcp` and `+bufsize=512` against `1232`. Confirm the firewall allows UDP and TCP 53 and fragments.
4. Measure latency with `dig +stats` and `resolvectl statistics`, repeat the query to see the cache effect. `tcpdump -ni any port 53` shows retries, timeouts and search-domain expansion.
5. In Kubernetes, check the pod `resolv.conf`, CoreDNS logs and metrics, NodeLocal DNSCache, and `ndots`.
6. Check time-related causes: expired DNSSEC signatures, TTLs not yet expired, negative caching. Flush (`rndc flush`, `resolvectl flush-caches`, `unbound-control flush`) only after you know the cause.

### 11. Case study: "random 5-second delays" in a GPU inference cluster

An inference service calling `https://models.internal.example.com` stalled for exactly 5 s now and then, with no errors logged. `tcpdump` on the node showed two UDP queries (`A` and `AAAA`) from the same source port within microseconds, and the AAAA query was lost in the node's conntrack: a race on parallel same-5-tuple UDP flows through NAT, a known kernel behaviour newer kernels fix. The stub retried after its default 5 s timeout.

Fixes: short-term `dnsConfig.options: [{name: single-request-reopen}]` or `use-vc`; NodeLocal DNSCache bypasses conntrack for DNS; upgrade the kernel; reduce `ndots`; and add dashboards on CoreDNS latency and the node's `nf_conntrack` insert-failed counters.

The lesson: DNS problems often show up as delays of exactly one fixed number of seconds, which is a resolver timeout (here glibc's 5 s) times retries. Match the number to a timer and you find the layer.

### 13. Common mistakes

- Testing only with `dig` (bypasses `/etc/hosts`, nsswitch and the search path), editing a managed `/etc/resolv.conf` by hand, or running two managers that fight over it.
- A dead first nameserver (multi-second delays on every lookup), too many search domains, and ignoring `ndots` in Kubernetes.
- Forgetting negative caching and long TTLs, not lowering the TTL before a migration, and forgetting to increment the SOA serial (secondaries never update).
- A CNAME at the apex or alongside other records (illegal), and trailing-dot mistakes (`ns1.example.com` without the dot becomes `ns1.example.com.example.com.`).
- Blocking TCP/53 or fragments (intermittent failures for big answers), missing reverse records, and hostnames that resolve to loopback or the wrong NIC.
- Application caches (JVM, nginx upstreams) that defeat DNS failover, and running an open recursive resolver on the Internet.

### 14. Interview angles

- "What happens when you type a URL in the browser? Focus on DNS." (Stub, recursive resolver, root, TLD, authoritative, caching and TTL.)
- "Difference between recursive and authoritative servers? Between a zone and a domain?"
- "Why can't you put a CNAME at the zone apex?" (SOA and NS must coexist with it, and a CNAME excludes other records; ALIAS or ANAME can replace it.)
- "A Kubernetes pod resolves slowly. What are the usual causes?" (`ndots`, CoreDNS load, the conntrack race, NodeLocal DNSCache.)
- "`dig` works, but `curl` fails by name. Why?" (nsswitch, hosts file, search path, IPv6, proxy settings.)
- "How do you migrate a service to a new IP with minimal downtime?" (Lower the TTL ahead of time, switch the IP, wait, restore the TTL.)
- "What does `SERVFAIL` mean? How do you find the cause?" (`dig +trace`, DNSSEC, lame delegation.)
- "Explain DNSSEC in two minutes."
- "How would you design DNS for a 1,000-GPU cluster with several networks per node?"

### Checkpoint questions (20)

<details>
<summary>1. What is the difference between a DNS domain and a DNS zone, and what is a Fully Qualified Domain Name (`FQDN`)?</summary>

A **domain** is any complete subtree of the DNS namespace (everything under `example.com`). A **zone** is a specific administrative slice of that tree hosted on a set of authoritative nameservers (`dc1.example.com` can be delegated into its own zone). An **FQDN** ends with a trailing dot (`gpu01.dc1.example.com.`), marking the name as absolute from the root so resolvers do not append `search` suffixes.
</details>

<details>
<summary>2. What are `NS` delegation records and "glue" records, and why are glue records necessary?</summary>

A parent zone (`.com`) delegates a child (`example.com.`) by publishing `NS` records pointing to the child's nameservers (`ns1.example.com.`). If that nameserver's own name sits inside the zone it serves (*in-bailiwick*), the resolver faces a circular dependency: it needs the address of `ns1.example.com.` before it can ask for `example.com.`. Glue records are the `A` and `AAAA` addresses for `ns1.example.com.`, returned by the parent in the Additional section of the referral.
</details>

<details>
<summary>3. Contrast a Stub Resolver, a Recursive Resolver, and an Authoritative Nameserver.</summary>

- **Stub resolver**: the lightweight client library in each OS (glibc `getaddrinfo()`, `systemd-resolved` at `127.0.0.53`), forwarding recursive queries (`RD` bit set) to a configured nameserver.
- **Recursive (caching) resolver**: the workhorse (Unbound, CoreDNS, BIND, cloud VPC resolver) that walks root to TLD to authoritative on the client's behalf and caches answers for their `TTL`.
- **Authoritative nameserver**: holds the ground-truth zone records and answers with the `aa` flag set.
</details>

<details>
<summary>4. How do positive `TTL` caching and negative caching (`RFC 2308`) work, and how do you migrate a service IP cleanly?</summary>

Every record has a **TTL** in seconds telling resolvers how long to serve it from cache. With **negative caching**, `NXDOMAIN` and `NODATA` responses are cached too, for the zone's `SOA` negative TTL (its `minimum` field), so querying a hostname before creating it can leave the failure cached for minutes. To migrate an IP, lower the TTL first (say `3600 s` to `60 s`) at least one full old TTL in advance, switch the IP, verify, and raise the TTL back.
</details>

<details>
<summary>5. Why does DNS use both UDP port 53 and TCP port 53, and what does `EDNS(0)` (`1232` bytes) do?</summary>

Standard queries use **UDP/53** for one cheap round trip. Classic DNS capped UDP responses at `512` bytes. **EDNS(0)** (RFC 6891) lets the client advertise a larger UDP buffer, usually `1232` bytes to stay below IPv6 and tunnel fragmentation limits, and carries DNSSEC flags. When a response still exceeds the limit, the server sets the **`TC` flag** and the client retries over **TCP/53**, which `AXFR`/`IXFR` also use. Blocking TCP/53 breaks large TXT, SRV and DNSSEC responses.
</details>

<details>
<summary>6. Match the DNS response codes `NOERROR`, `NXDOMAIN`, `SERVFAIL`, and `REFUSED` to their meanings.</summary>

- **`NOERROR`**: query succeeded; either records are present, or zero answers (NODATA: the name exists but has no records of that type).
- **`NXDOMAIN`**: the queried name does not exist in the zone.
- **`SERVFAIL`**: the recursive resolver could not get a valid answer (all authoritative servers timed out, a lame delegation, or a failed DNSSEC check).
- **`REFUSED`**: refused for policy reasons (a non-recursive authoritative server asked for an outside domain, an unauthorized `AXFR`).
</details>

<details>
<summary>7. Why is a `CNAME` record forbidden at the zone apex (`@`), and how do cloud DNS providers work around it?</summary>

A **`CNAME` cannot share its owner name with any other record type** except DNSSEC `RRSIG` and `NSEC` (RFC 1034, RFC 2181). The apex must hold `SOA` and `NS`, so a CNAME at `@` is illegal and breaks delegation and mail. Providers use synthetic **`ALIAS`**, **`ANAME`** or CNAME flattening, and the standardized **`SVCB`/`HTTPS`** records also work.
</details>

<details>
<summary>8. Explain the fields of an `SOA` record and an `SRV` record (`_slurmctld._tcp IN SRV 0 0 6817 slurm-ctl`).</summary>

An **`SOA`** holds the primary master NS, the admin email (`@` written as `.`), the serial, the refresh, retry and expire timers, and the negative-caching TTL. The serial (e.g. `2026102301`) **must go up on every edit**, because secondaries compare it to decide whether to fetch the zone. An **`SRV`** record (`_service._proto.name`) holds `priority`, `weight`, the **`port` (`6817`)** and the **`target` hostname (`slurm-ctl`)**, so clients such as Slurm or `etcd` find both host and port through DNS.
</details>

<details>
<summary>9. How is IPv4 and IPv6 Reverse DNS structured (`in-addr.arpa` and `ip6.arpa`), and why does missing Reverse DNS cause slow SSH or job startup?</summary>

Reverse DNS uses **`PTR`** records. IPv4 sits under the octet-reversed **`in-addr.arpa`** tree (`10.20.0.45` becomes **`45.0.20.10.in-addr.arpa.`**) and IPv6 under **`ip6.arpa`** with nibbles reversed. Services that do reverse or forward-confirmed reverse lookups on incoming connections (`sshd` with `UseDNS yes`, NFS exports, Kerberos, Slurm, MPI) each wait 5 to 10 seconds for PTR queries to time out when reverse zones are missing.
</details>

<details>
<summary>10. Why can `dig www.example.com` succeed while `curl https://www.example.com/` or `ping` fails to resolve on the same Linux machine?</summary>

`dig`, `nslookup` and `host` speak DNS directly to the nameserver in `/etc/resolv.conf`, bypassing the C library (`getaddrinfo`), `/etc/nsswitch.conf`, `/etc/hosts`, systemd-resolved's D-Bus APIs, and the `search`/`ndots` rules. To test what an application sees, use `getent hosts <name>` or `getent ahosts <name>`.
</details>

<details>
<summary>11. Trace how `/etc/nsswitch.conf`, `/etc/hosts`, `/etc/resolv.conf`, and `systemd-resolved` (`127.0.0.53`) work together on Ubuntu/RHEL.</summary>

`getaddrinfo()` reads the `hosts:` line in `/etc/nsswitch.conf` (e.g. `files mdns4_minimal [NOTFOUND=return] resolve [UNAVAIL=return] dns`). It checks `/etc/hosts` first (`files`), then queries **systemd-resolved** through the NSS `resolve` module or the stub at `127.0.0.53` named in `/etc/resolv.conf`. systemd-resolved checks its cache, then sends the query to the right upstream server per interface: **split DNS**.
</details>

<details>
<summary>12. How do `search` domains and `ndots` in `/etc/resolv.conf` interact, and what happens if the first `nameserver` in `/etc/resolv.conf` is dead?</summary>

If a name without a trailing dot has fewer than `ndots` dots, the resolver appends each `search` domain before trying the bare name. With `ndots` dots or more it tries the bare name first. glibc's default is `options timeout:5 attempts:2`, so a dead first `nameserver` adds a `5` to `10` second delay to every uncached lookup until failover. Reduce with `options timeout:1 attempts:2 rotate` or a local caching stub.
</details>

<details>
<summary>13. How do `glibc`, the JVM, Go, and `nginx` differ in how they cache DNS lookups in user space?</summary>

- **`glibc`** does no caching in the process; each `getaddrinfo()` asks the OS stub or files.
- **JVM (Java)** caches positive lookups per `networkaddress.cache.ttl`, historically forever under a SecurityManager when unconfigured.
- **Go** resolves on every connection attempt, with no internal cache.
- **Open-source `nginx`** resolves `proxy_pass http://backend;` names only once at startup or reload, unless a `resolver` directive is used with a variable.
</details>

<details>
<summary>14. Why does Kubernetes default Pod `/etc/resolv.conf` to `ndots:5`, and how does that overload CoreDNS?</summary>

`ndots:5` makes multi-segment in-cluster names (`svc.namespace`, `pod.svc.namespace.svc`, 1 to 3 dots) match the pod's search list (`<ns>.svc.cluster.local svc.cluster.local cluster.local`). The side effect hits external names: `s3.us-west-2.amazonaws.com` has 3 dots, so it gets 4 search-domain expansions, each queried for `A` and `AAAA`, making 8 NXDOMAIN queries to CoreDNS before the real query.
</details>

<details>
<summary>15. What is a Kubernetes Headless Service (`clusterIP: None`), and how do distributed PyTorch / StatefulSet jobs use it?</summary>

A normal `Service` gets one virtual `ClusterIP` and load-balances across pods. A **Headless Service** gets no virtual IP: CoreDNS returns each pod IP directly and creates a predictable record per pod, **`<pod-name>.<service-name>.<namespace>.svc.cluster.local`** (e.g. `worker-0.pytorch-job.train.svc.cluster.local`). `torchrun` and MPI use these names for rank-0 rendezvous and peer discovery.
</details>

<details>
<summary>16. Explain the Linux conntrack UDP race that caused "random 5-second DNS delays" in Kubernetes Pods and how `NodeLocal DNSCache` fixes it.</summary>

A Pod sent parallel `A` and `AAAA` UDP queries from the same socket (same 5-tuple) to the `kube-dns` ClusterIP `10.96.0.10` at the same microsecond. The two packets raced in the `nf_conntrack` DNAT table, the loser was dropped, and the stub waited `5.0` seconds before retrying. **NodeLocal DNSCache** runs a caching agent on every node bound to a link-local IP with `NOTRACK` rules: hits are served locally in sub-millisecond time, it bypasses `conntrack` and DNAT, and it upgrades upstream misses to TCP.
</details>

<details>
<summary>17. Why is Debian/Ubuntu's `/etc/hosts` entry `127.0.1.1 <hostname>` a trap on HPC and GPU clusters?</summary>

When a node resolves its own hostname to loopback `127.0.1.1` instead of its real cluster or fabric IP, launchers such as Slurm, OpenMPI, NCCL, Ray and Gloo advertise `127.0.1.1` to peers, who then try to connect to themselves and fail. Map the hostname to the real management IP and give each network an explicit name (`gpu01-mgmt`, `gpu01-ib0`).
</details>

<details>
<summary>18. How does `DNSSEC` verify record authenticity (`DNSKEY`, `RRSIG`, `DS`, `ad` flag), and why does a broken DNSSEC config return `SERVFAIL`?</summary>

Each zone signs its RRsets with a private key: the signature is an **`RRSIG`**, the public key a **`DNSKEY`**. The parent publishes a hash of the child's key in a **`DS`** record, chaining trust up to the root. When the chain checks out a validating resolver sets the **`ad`** flag. If a signature expired or was tampered with, the resolver refuses the data and returns **`SERVFAIL`**. Debug by bypassing validation with **`dig +cd`**.
</details>

<details>
<summary>19. Compare `DNSSEC` with `DoT` (*DNS over TLS*) and `DoH` (*DNS over HTTPS*).</summary>

**`DNSSEC`** gives origin authentication and integrity (records were not forged) but does not encrypt, so anyone on the wire can read your queries. **`DoT`** (`TCP 853`) and **`DoH`** (`HTTPS 443`, RFC 8484) encrypt the channel between the stub and recursive resolver against on-path eavesdroppers, but do not prove the upstream data was signed unless combined with DNSSEC.
</details>

<details>
<summary>20. How do you verify whether all authoritative nameservers for a zone are synchronized?</summary>

List the nameservers with `dig +short example.com NS`, then query the **`SOA`** from each (`dig +norecurse @ns1.example.com example.com SOA`, same for `ns2`). Matching **SOA serial numbers** mean they are in sync.
</details>

## 2.9 DHCP, NAT and PAT

### 1. DHCP: automatic configuration

![DHCP, NAT types and NAT/PAT on Linux](/img/linux-prelims/65a-dhcp-nat.jpg)

*Figure: DHCP DORA and leases, why NAT exists, NAT types, and NAT on Linux.*

A new node with no address, gateway or DNS server needs something to hand it those settings. That is the Dynamic Host Configuration Protocol (RFC 2131 for IPv4). DHCP gives a host an IP address and mask, default gateway, DNS servers, search domain, NTP servers, lease time and vendor options (PXE boot file, MTU, classless static routes). Addresses are leased: handed out for a fixed time and reused after expiry, so hosts are configured from one place.

#### DORA

The exchange has four messages: Discover, Offer, Request, Acknowledge. The first two are broadcasts because the client has no address and does not know where the server is. Messages travel over UDP: the client uses port 68 and the server port 67. The client identifies itself by MAC address (chaddr) and optionally a client identifier (option 61), so a server seeing the same client ID again can give the same address (how a static reservation works).

The new node says "I need an address" to everyone, a server answers "you can have this one, for this long", the node replies "I will take that one" (again broadcast, so other servers whose offers were ignored withdraw them), and the server confirms. Only after the ACK does the node configure the address. It may run an ARP probe to check for conflicts and send a decline if it finds one.

**Lease timers.** T1 (renewal) is at 50% of the lease: the client quietly asks the same server to extend. T2 (rebind) is at 87.5%: the client asks any reachable server. At expiry the client must stop using the address and restart. A long job on a node with a short lease and an unreachable DHCP server is a failure waiting to happen, so use long leases or static addressing for servers. INFORM asks for options only (a host with a static address that wants DNS settings). A NAK tells a client its requested address is not valid here (usually it moved networks), so it restarts.

#### Relays, scopes and options

Broadcasts do not cross routers, so a central DHCP server cannot hear a rack VLAN's request by default. A DHCP relay agent on the switch or router listens for the broadcast and forwards it (`ip helper-address` on a switch SVI or router interface, `dhcrelay`, `dnsmasq --dhcp-relay`). The relay writes its interface address into `giaddr` and unicasts the request to the server, which reads `giaddr` to pick the scope (subnet pool). Option 82 (relay agent information) can carry a circuit ID or remote ID identifying the switch port, so data centres can assign addresses by the port a server is plugged into.

| Option | Meaning |
|---|---|
| 1 | Subnet mask |
| 3 | Router(s) (default gateway) |
| 6 | DNS servers |
| 12 | Hostname |
| 15 | Domain name; 119 domain search list |
| 26 | Interface MTU |
| 42 | NTP servers |
| 51 | Lease time |
| 53 | Message type (Discover, Offer, Request, ACK, NAK, Decline, Release, Inform) |
| 54 | Server identifier |
| 66 / 67 | TFTP server name / boot file name (PXE) |
| 121 / 249 | Classless static routes |
| 60 / 77 / 93 | Vendor class (e.g. `PXEClient`), user class, client architecture (BIOS vs UEFI) |

#### Linux clients and servers

Find out which client is in charge: `dhclient` (legacy), `systemd-networkd`, NetworkManager (`internal` or `dhclient`), `dhcpcd`, or cloud-init with netplan. To see what a host received: `ip addr` (look for `dynamic` and `valid_lft`), `networkctl status eth0`, `nmcli device show eth0`, lease files (`/var/lib/dhcp/dhclient.leases`, `/run/systemd/netif/leases/`) and `journalctl -u systemd-networkd`. Force a renewal with `sudo networkctl renew eth0`, `sudo dhclient -r eth0 && sudo dhclient eth0`, or `nmcli device reapply eth0`.

Server options: ISC dhcpd (end-of-life but widely deployed), ISC Kea (modern: JSON config, REST API, HA hooks, database backends), dnsmasq (small DHCP+DNS+TFTP for labs and appliances), and cloud-provided DHCP or router/BMC built-ins.

A small dnsmasq file for a provisioning VLAN hands out addresses, pins one node and points UEFI clients at iPXE:

```text
# dnsmasq: DHCP + PXE for a provisioning VLAN
interface=eno2
dhcp-range=10.50.0.100,10.50.0.200,255.255.255.0,12h
dhcp-option=option:router,10.50.0.1
dhcp-option=option:dns-server,10.50.0.10
dhcp-host=aa:bb:cc:dd:ee:01,gpu01,10.50.0.11,infinite      # static reservation by MAC
dhcp-match=set:efi64,option:client-arch,7
dhcp-boot=tag:efi64,ipxe.efi,boot-server,10.50.0.10        # UEFI x86-64 PXE
enable-tftp
tftp-root=/srv/tftp
```

The Kea equivalent:

```json
// Kea DHCPv4 fragment: subnet with pool and a reservation
{ "subnet4": [{ "subnet": "10.50.0.0/24",
   "pools": [{ "pool": "10.50.0.100 - 10.50.0.200" }],
   "option-data": [{ "name": "routers", "data": "10.50.0.1" }],
   "reservations": [{ "hw-address": "aa:bb:cc:dd:ee:01", "ip-address": "10.50.0.11", "hostname": "gpu01" }] }] }
```

#### Hardening and diagnostics

On switches, turn on DHCP snooping and dynamic ARP inspection and restrict which ports may answer as DHCP servers. Reserve infrastructure addresses by MAC or client ID, and keep pools separate from static ranges (a static address inside the pool produces duplicate IPs). Capture with `sudo tcpdump -ni eno2 -vvv 'port 67 or port 68'`. `dhcping` and `nmap --script broadcast-dhcp-discover` can probe servers, only on networks you are authorised to test. Watch pool utilisation and alert before it runs out.

Symptoms: a **169.254.x.x** address means no DHCP reply arrived (check VLAN, relay, server, pool). A **wrong gateway** points to a rogue server. **Duplicate IPs** mean a static address sits inside the pool. A **PXE boot that hangs at "TFTP"** suggests a firewall or MTU problem, and a **PXE loop** suggests a boot order or UEFI/BIOS mismatch.

### 2. Private addressing and why NAT exists

IPv4's 32 bits cannot give every device a unique public address. RFC 1918 reserved private blocks that are not routed on the public Internet: `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`. Also relevant: `100.64.0.0/10` (carrier-grade NAT shared space, RFC 6598) and `169.254.0.0/16` (link-local). Many networks reuse the same private ranges, so a Network Address Translator at the boundary rewrites addresses and ports, letting private hosts reach public ones through one or a few public addresses. NAT also became an accidental security boundary because inbound connections are not forwarded without an explicit mapping, but it is not a firewall and gives no real security by itself.

### 3. Types of NAT

| Type | What changes | Typical use |
|---|---|---|
| **Static NAT (1:1)** | A fixed inside address ↔ fixed outside address | Publish a server on a public IP; elastic IPs in the cloud |
| **Dynamic NAT** | Inside addresses mapped to a pool of outside addresses on demand | Rare today |
| **PAT / NAPT / masquerade** | Many inside hosts share one outside address, distinguished by translated **source port** | Home routers, NAT gateways, Cloud NAT, `iptables -j MASQUERADE` |
| **SNAT** | Rewrite the **source** address (the outbound direction) | Egress to the Internet, forcing a known source IP |
| **DNAT** | Rewrite the **destination** (inbound) | Port forwarding, load balancing (Kubernetes Services, Docker `-p`) |
| **Hairpin / NAT loopback** | Inside client reaches an inside server via its public address | Needs SNAT as well, or the reply bypasses the NAT and the client rejects it |
| **CGNAT / LSN** | Provider-level NAT44 shared by many subscribers (100.64/10) | ISPs |
| **NAT64 / DNS64, 464XLAT** | Translate IPv6 clients to IPv4 servers | IPv6-only networks reaching IPv4 content |
| **NAT66 / NPTv6** | Stateless prefix translation for IPv6 | Rare; multihoming |

PAT is the type you meet most often (`MASQUERADE` in a rule means PAT): many hosts share one address because each connection gets its own port.

#### How PAT works

The inside host `10.0.0.5` opens a connection from port 51000. The gateway rewrites the source to its own outside address and a new port (say 40001) and records the pair. When the reply comes back to port 40001, the gateway looks it up and rewrites the destination back to `10.0.0.5:51000`. The outside server never learns the inside address.

The gateway keeps a translation table keyed by the flow's 5-tuple (on Linux the conntrack table, chapter 2.23). The first outbound packet creates an entry, replies match and are rewritten back. Entries expire on timers: established TCP lasts hours, TCP after FIN seconds, UDP 30 to 120 s, ICMP 30 s. NAT also fixes up IP and TCP/UDP checksums and the payloads of ICMP errors.

Consequences to plan for:

- **Inbound connections are blocked** unless a DNAT or static mapping exists. Usual ways around it: port forwarding, UPnP or NAT-PMP, STUN or ICE hole punching.
- **NAT is stateful, so its state is a failure domain.** A gateway reboot drops every connection, HA pairs must sync state, asymmetric routing around a NAT breaks flows, and a full table logs `nf_conntrack: table full, dropping packet`.
- **Port exhaustion.** One outside address has about 64k ports per destination 3-tuple. When many clients connect to the same destination (a package mirror, API endpoint, object store) they exhaust the mapping space: 64,000 simultaneous connections to one destination use every port and the next has nothing to map to. Cloud NAT documents this. Fixes: more addresses or ports per VM, reuse connections, shorten TCP time-wait on the gateway, spread traffic across destinations. Exercise 5 asks you to run this arithmetic for a 500-node cluster pulling from one registry.
- **Embedded addresses.** Active FTP, SIP, H.323, IRC DCC and some RPC protocols carry IPs and ports in the payload and need an application-level gateway (ALG) helper or fail.
- **End-to-end traffic.** IPsec AH is incompatible with NAT, ESP needs NAT-T (UDP 4500), peer-to-peer needs STUN/TURN/ICE, and auditing requires matching NAT mapping logs back to the original address (as CGNAT logs require).
- **Fragmentation.** Later fragments carry no ports and may not match an entry. PMTUD is still needed (chapter 2.7).

With IPv6 there are enough addresses for end-to-end addressing again, so use a stateful firewall for policy instead of NAT. Before putting a NAT gateway in front of a service, decide which inbound paths it needs and how many ports the destination will use.

### 4. NAT on Linux

NAT is done by netfilter, and conntrack tracks each flow. DNAT happens at PREROUTING (before routing), SNAT and masquerade at POSTROUTING (after routing). Only the first packet of a flow walks the NAT chains, and later packets are translated by the conntrack entry. Chapter 2.23 covers the full ruleset model.

```bash
# Prerequisites: forwarding on (chapter 2.5)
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

Use the last four lines to confirm a rule works instead of assuming it does.

**Reading a conntrack entry:** `tcp 6 431999 ESTABLISHED src=10.0.0.5 dst=198.51.100.7 sport=51000 dport=443 src=198.51.100.7 dst=203.0.113.9 sport=443 dport=40001 [ASSURED]`. The first tuple is the original direction (inside address). The second is the expected reply tuple, whose destination is the translated address and port, so the difference shows the mapping: inside `10.0.0.5` appears as `203.0.113.9:40001` to the outside.

**Masquerade versus SNAT.** `MASQUERADE` looks up the outgoing interface address for every new flow and flushes mappings when the interface goes down, which suits dynamic addresses (DHCP, PPP). `SNAT --to-source` uses a fixed address, is slightly cheaper and keeps conntrack entries across link flaps, so use it with static public IPs.

**Hairpin NAT** happens when an inside client reaches a DNAT-published inside server through the public address. DNAT delivers it with the client's inside source address, the server replies directly to the client bypassing the NAT, and the client drops the reply from an unexpected address. Fixes: SNAT or masquerade such traffic (`-s 10.0.0.0/24 -d 10.0.0.20 -j MASQUERADE`), or (usually better) split DNS so inside clients resolve the server's inside address.

#### Container and Kubernetes NAT

Docker's default `bridge` gives containers addresses from 172.17.0.0/16 on `docker0`. Outbound traffic is masqueraded (`POSTROUTING ... MASQUERADE`), published ports (`-p 8080:80`) add DNAT rules in a `DOCKER` chain, and Docker also changes the FORWARD policy. Inspect with `iptables -t nat -S` and `docker network inspect`.

Kubernetes ClusterIP, NodePort and LoadBalancer Services are built from DNAT rules installed by kube-proxy. In iptables mode the chains are `KUBE-SERVICES`, `KUBE-SVC-*`, `KUBE-SEP-*` (load balanced with probabilities), IPVS mode uses virtual servers with DNAT, and Cilium offers an eBPF replacement. Pod egress to the Internet is usually SNATed to the node address through masquerade unless the CNI uses routable pod IPs. `externalTrafficPolicy: Local` preserves client IPs. Inspect with `iptables-save | grep KUBE-`, `ipvsadm -Ln` and `conntrack -L`. Because kube-proxy connections depend on conntrack, node conntrack tuning (`nf_conntrack_max`, hash size, timeouts) and UDP/DNS behaviour (chapter 2.8) are part of running the cluster.

### 6. Troubleshooting

When an inside host cannot reach the Internet, work through the flowchart from the top, one layer at a time. Counters tell you what the gateway actually did: `conntrack -S` (insert_failed, drop, early_drop), `dmesg | grep conntrack`, `ss -s`, `iptables -t nat -L -v -n` (per-rule packet counters), `nft list ruleset`, and `tcpdump -ni any host X` on both interfaces to compare in and out.

For inbound DNAT, ask: does the reply leave through the same gateway? Is the server's default gateway the NAT box? Is a conflicting firewall in the FORWARD chain? Also check `sysctl net.ipv4.conf.*.rp_filter`.

### 8. Common mistakes

- DHCP: two servers on one segment (or a lab router left on), pools overlapping static addresses, short leases for servers, reliance on one DHCP instance, a routed VLAN without a relay or with a relay pointing at the wrong server.
- Gateways: a masquerade rule with the wrong interface or source, forgetting `ip_forward` or the FORWARD allow for DNAT traffic, treating NAT as a firewall, leaving the FORWARD policy at accept.
- Capacity: ignoring conntrack capacity and timeouts (port exhaustion on shared egress addresses), overlapping private ranges when sites or clusters connect, and NAT inside an RDMA fabric.

### 9. Interview angles

- "Walk through DHCP DORA; what if there is a relay?"
- "A node PXE boots but hangs after getting an IP. What do you check?" (TFTP/HTTP boot server, filename option, firewall, UEFI/BIOS arch.)
- "What is the difference between SNAT, DNAT, masquerade and PAT?"
- "Explain what a conntrack entry shows."
- "Pods can't reach the Internet but nodes can. Where would you look?" (Masquerade rule, CNI egress, NetworkPolicy, MTU, DNS.)
- "What breaks with NAT?" (Inbound, embedded addresses, IPsec AH, P2P; state and port exhaustion.)
- "Why don't we NAT RoCE traffic?"
- "How do cloud NAT gateways run out of ports and how do you avoid it?"

### Checkpoint questions (20)

<details>
<summary>1. What do the four letters of `DORA` stand for, which UDP ports do they use, and why is `REQUEST` broadcast even after the client knows the server's IP?</summary>

Discover, Offer, Request, Acknowledge, over UDP port `68` (client) and `67` (server). Both DISCOVER and REQUEST go to the broadcast address (`255.255.255.255`). REQUEST is broadcast so every server that made an offer sees which one the client accepted (Option `54`) and can return its unaccepted offered IPs to its pool.
</details>

<details>
<summary>2. What happens at DHCP lease timers `T1` (`50%`), `T2` (`87.5%`), and `100%` expiry, and why are short leases dangerous on compute nodes?</summary>

At T1 the client unicasts a REQUEST to the original server to renew. If unanswered by T2 it broadcasts a REQUEST to any reachable server to rebind. At 100% expiry it must remove its IP and restart DORA, killing active TCP, MPI and NCCL connections if the provisioning DHCP server was down during maintenance.
</details>

<details>
<summary>3. How does a DHCP Relay Agent (`ip helper-address` / `dhcrelay`) allow one central DHCP server to serve multiple routed rack subnets?</summary>

Broadcast DISCOVERs (`255.255.255.255`) do not cross L3 routers, so the top-of-rack SVI or router runs a relay agent. It catches the broadcast on the rack VLAN, writes its rack-interface IP into `giaddr`, optionally inserts the switch-port circuit ID into Option `82`, and forwards it as a unicast to the central server, which reads `giaddr` to pick the subnet pool.
</details>

<details>
<summary>4. Match the key DHCPv4 option numbers (`1`, `3`, `6`, `12`, `15`/`119`, `26`, `42`, `51`, `60`, `66`/`67`, `82`, `93`, `121`) to their meanings.</summary>

`1` subnet mask, `3` default router, `6` DNS servers, `12` hostname, `15`/`119` domain name and search list, `26` interface MTU, `42` NTP servers, `51` lease time, `60` vendor class (PXE: `PXEClient`), `66`/`67` TFTP `next-server` and boot `filename`, `82` Relay Agent Information (switch-port circuit ID), `93` client system architecture (`7` = UEFI x86-64), `121` classless static routes.
</details>

<details>
<summary>5. Trace the 4-step PXE / iPXE network boot chain used to provision bare-metal GPU nodes.</summary>

(1) The NIC's UEFI PXE ROM broadcasts a DHCP DISCOVER with Option `60` (`PXEClient`) and Option `93` (architecture `7`). (2) The provisioning server (BCM, MAAS, Ironic, dnsmasq, Kea) replies with an address plus `next-server` (Option `66`) and boot `filename` (`ipxe.efi`, Option `67`), or a UEFI HTTP Boot URL. (3) The firmware downloads and runs `ipxe.efi` over TFTP (`UDP 69`) or HTTP, which fetches the kernel (`vmlinuz`), `initrd` and installer or image profile over HTTP. (4) The installer writes the golden image to NVMe and reboots.
</details>

<details>
<summary>6. What is a rogue DHCP server, what symptom does it cause, and how does switch DHCP Snooping prevent it?</summary>

A rogue DHCP server is an unauthorised device (misconfigured container, VM, lab router) answering DISCOVERs on a VLAN. If faster than the real server, nodes get wrong IPs, gateways or DNS. DHCP Snooping marks server and downlink ports untrusted and drops any OFFER or ACK from them, allowing server replies only on trusted uplinks, and records valid MAC/IP/VLAN/port bindings for Dynamic ARP Inspection (`DAI`).
</details>

<details>
<summary>7. What does it mean when a host configures itself with a `169.254.x.x/16` IPv4 address?</summary>

It is the IPv4 link-local (APIPA) range (RFC 3927): the DHCP client got zero OFFERs after retrying. Causes: a wrong switch VLAN, a missing `ip helper-address` relay, an exhausted DHCP pool, or a DHCP server that is down.
</details>

<details>
<summary>8. How does `DHCPv6` (`UDP 546/547`) interact with ICMPv6 Router Advertisements (`M` and `O` flags), and why does `DHCPv6` never supply the default gateway?</summary>

Router Advertisements (ICMPv6 Type `134`) always supply the default gateway (the router's `fe80::` link-local address) and the prefix. The `A` flag tells hosts to use SLAAC, `O` tells hosts to use stateless DHCPv6 for options such as DNS and NTP, and `M` tells hosts to request a stateful lease from a DHCPv6 server (UDP `546` clients, `547` servers, client identified by `DUID`). DHCPv6 does not carry the gateway because it comes only from RAs.
</details>

<details>
<summary>9. Contrast Static NAT (1:1), Dynamic NAT, PAT / NAPT (`MASQUERADE`), `SNAT`, and `DNAT`.</summary>

Static NAT maps one private IP to one dedicated public IP both ways (cloud Elastic IP). Dynamic NAT maps private IPs to a pool of public IPs one to one on demand. PAT/NAPT maps many private hosts onto one or a few public addresses by rewriting source IP and source port. SNAT rewrites the source on outbound packets (POSTROUTING). DNAT rewrites the destination on inbound packets (PREROUTING), used for port forwarding and Kubernetes Service VIPs.
</details>

<details>
<summary>10. Why do `DNAT` and `SNAT` attach to `PREROUTING` and `POSTROUTING` respectively in Linux `netfilter`?</summary>

DNAT must run before the routing lookup so that changing the destination lets routing forward the packet to the real backend instead of delivering it locally. SNAT and MASQUERADE run after the routing lookup has chosen the outgoing interface, so the source can be rewritten to match it.
</details>

<details>
<summary>11. What is the difference between `iptables -j MASQUERADE` and `iptables -j SNAT --to-source <IP>`?</summary>

MASQUERADE looks up the outgoing interface IP on every new flow and purges its conntrack entries if the interface goes down, suiting dynamic or DHCP addresses. SNAT `--to-source <IP>` uses a fixed IP, skips the per-flow lookup and keeps conntrack state across link flaps, the usual choice on production gateways with static IPs.
</details>

<details>
<summary>12. Decode the `conntrack -L` entry: `tcp 6 431999 ESTABLISHED src=10.0.0.5 dst=198.51.100.7 sport=51000 dport=443 src=198.51.100.7 dst=203.0.113.9 sport=443 dport=40001 [ASSURED]`.</summary>

conntrack prints two 5-tuples per flow. The original direction is `10.0.0.5:51000` to `198.51.100.7:443`. The expected reply direction is `198.51.100.7:443` to `203.0.113.9:40001`, so replies go to `203.0.113.9:40001`, not `10.0.0.5:51000`. This entry shows an outbound SNAT/PAT translation with 431,999 seconds left on the established TCP timer.
</details>

<details>
<summary>13. Why does Linux `netfilter` evaluate `nat` table chains only on the FIRST packet (`NEW`) of a connection?</summary>

The `nat` chains (PREROUTING, OUTPUT, POSTROUTING) are checked only on the first `NEW` packet, which sets the translation that conntrack records. Every later packet in both directions (`ESTABLISHED` or `RELATED`) is translated by the conntrack state machine without walking the `nat` rules, so a new `nat` rule does not affect open connections until their conntrack entry is flushed.
</details>

<details>
<summary>14. What is Hairpin NAT (NAT Loopback), why does it fail by default on the same L2 subnet, and what are the two fixes?</summary>

An inside host (`10.0.0.5`) connects to an inside server (`10.0.0.20`) using the gateway's public IP (`203.0.113.9:8443`). The gateway DNATs the destination to `10.0.0.20:443` and leaves the source as `10.0.0.5`. Both are on the same `/24`, so the server sends its `SYN-ACK` straight to `10.0.0.5` with source `10.0.0.20`. The client expected the reply from `203.0.113.9` and rejects it with `RST`. Fixes: split-horizon DNS so inside clients resolve `10.0.0.20`, or an inside-to-inside `MASQUERADE` rule.
</details>

<details>
<summary>15. How does a NAT gateway suffer Port Exhaustion when 500 GPU nodes pull containers from the same registry simultaneously, and how do you prevent it?</summary>

A single public IP has at most about `64,000` ephemeral source ports per remote destination (IP and port pair). If 500 nodes open hundreds of parallel HTTPS streams to the same registry VIP, ports for that destination run out, `TIME_WAIT` makes it worse, and new connections fail. Fixes: multiple public IPs in the Cloud NAT or SNAT pool, Private Google Access / VPC endpoints / an internal registry mirror (Harbor, Dragonfly) that bypasses NAT, and pooled HTTP/2 connections.
</details>

<details>
<summary>16. List five protocol behaviors or features that NAT breaks or complicates.</summary>

(1) Unsolicited inbound connections, needing `DNAT` or `STUN`/`ICE`/`TURN` hole punching. (2) Protocols embedding IPs and ports in the payload (active FTP, SIP, H.323), needing ALGs. (3) IPsec `AH`, which hashes the outer IP header (`ESP` needs NAT-T in `UDP 4500`). (4) IP fragmentation, since non-first fragments lack port headers. (5) NAT as a stateful single point of failure, where a full table causes `nf_conntrack: table full` drops.
</details>

<details>
<summary>17. Why is NAT NOT a substitute for a stateful firewall?</summary>

NAT only rewrites addresses and applies no security policy. If routing sends traffic to an inside address, or DNAT rules exist, NAT does nothing to stop it. You need explicit `FORWARD` chain rules, usually a `default drop` policy allowing only established/related flows and authorized traffic.
</details>

<details>
<summary>18. How does `kube-proxy` implement Kubernetes `ClusterIP` Services using NAT?</summary>

When a Pod connects to a virtual `ClusterIP:port`, kube-proxy catches the packet in PREROUTING or OUTPUT. In iptables mode it runs through `KUBE-SERVICES`, `KUBE-SVC-*`, `KUBE-SEP-*` (IPVS or Cilium eBPF socket-level translation can do the same job). The destination is DNATed to one healthy backing Pod IP from the `EndpointSlice`, and the mapping goes into conntrack so return packets are rewritten back to the ClusterIP.
</details>

<details>
<summary>19. Why must NAT never be used inside an InfiniBand or RoCE v2 GPU back-end fabric?</summary>

During RDMA Queue Pair (`QP`) setup, ranks exchange local IP or GID addresses and QP numbers in control messages and program them into NIC hardware work queues. A middlebox rewriting IPs or ports invalidates the QP state, breaks hardware offloads and adds latency at a stateful bottleneck.
</details>

<details>
<summary>20. Walk through the command checklist when an inside cluster node cannot reach the Internet through a Linux NAT gateway.</summary>

On the node: `ip -br addr`, `ip route`, `ping <gw>` (IP, default route, ARP to the gateway). On the gateway: confirm `sysctl net.ipv4.ip_forward` is `1` and check FORWARD chain drop counters (`nft list ruleset` or `iptables -L FORWARD -v -n`). Run `sudo tcpdump -ni <outside_if> icmp or port 443` while testing from the node: a still-private source on the outside interface means the POSTROUTING `MASQUERADE`/`SNAT` rule is wrong. Last, `conntrack -S` and `dmesg | grep conntrack` for `table full` or `insert_failed` drops.
</details>

## 2.10 HTTP, TLS and PKI basics

### 1. HTTP in practice

![HTTP in practice and TLS concepts](/img/linux-prelims/65b-http-tls-concepts.jpg)

*Figure: HTTP methods, status codes and headers, TLS security goals and crypto building blocks.*

HTTP is a request and response protocol at the application layer. The client sends a method, target, headers and optional body, and the server returns a status, headers and optional body. HTTP is stateless by design, so state travels in cookies, tokens or application sessions.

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

Read the first line of each message first: method and target in a request, status in a response. Methods matter most when you retry: `GET`, `PUT` and `DELETE` are idempotent (doing it twice equals doing it once), `POST` is not.

| Part | Notes |
|---|---|
| Methods | `GET` (read, safe, idempotent), `HEAD`, `POST` (create/process, not idempotent), `PUT` (replace, idempotent), `PATCH`, `DELETE` (idempotent), `OPTIONS` (CORS preflight, capabilities) |
| Status codes | 1xx informational, 2xx success (200, 201, 204), 3xx redirection (301/302/307/308, 304 Not Modified), 4xx client error (400, 401 unauthenticated, 403 forbidden, 404, 408, 409, 413, 429 rate limited), 5xx server error (500, 502 bad gateway, 503 unavailable, 504 gateway timeout) |
| Headers | `Host`, `Content-Type/Length`, `Authorization`, `Cookie/Set-Cookie`, `Cache-Control`, `ETag`/`If-None-Match`, `Accept-*`, `User-Agent`, `X-Forwarded-For`/`Forwarded`, `Retry-After`, `Upgrade` (WebSocket) |
| Bodies | JSON, form data, multipart, binary; streaming via chunked transfer encoding or SSE for token streams; large uploads via multipart or presigned URLs |

Status codes point to where a failure happened. A 502, 503 or 504 from a load balancer or ingress points to the upstream, not the client. A 504 is an upstream timeout (the model server may be slow, or the proxy timeout shorter than the inference time). A 499 from nginx means the client went away. A 429 is rate limiting. A 413 means the body exceeds a proxy limit (common with big prompts or uploads). A 401 means unauthenticated, a 403 unauthorised.

#### Connections and versions

HTTP/1.0 opened one TCP connection per request. HTTP/1.1 added persistent connections (keep-alive), the `Host` header for virtual hosting, chunked encoding and caching controls, but handles one request in flight per connection, so browsers open several and head-of-line blocking still occurs at the HTTP layer.

HTTP/2 (RFC 9113) multiplexes many streams over one TCP connection using binary frames, compresses headers with HPACK and applies flow control per stream. Server push has largely been abandoned. Browsers require TLS for it (ALPN `h2`), and gRPC runs on it. Its weakness: one lost TCP packet stalls all streams (TCP-level head-of-line blocking, chapter 2.6).

HTTP/3 (RFC 9114) runs on QUIC over UDP, removing that weakness: streams are independent, handshakes faster, connections can migrate, TLS 1.3 is built in. Clients discover it through `Alt-Svc` or `HTTPS` DNS records. It is useful at the edge and in CDNs, while inside data centres HTTP/2 over TCP remains standard.

Reusing a connection saves the TCP and TLS handshake costs (1 RTT + 1 RTT), so clients should reuse sessions (connection pools, `requests.Session`, gRPC channels). Servers and middleboxes have idle timeouts (nginx `keepalive_timeout` 75 s, cloud load balancers 60 to 350 s), and they must line up: a load balancer that closes idle connections after 60 s with a client pool keeping them for 120 s hands the client already-closed connections, and the next request fails with a reset.

Long-lived connections (WebSocket, Server-Sent Events, token streams) need proxies that do not buffer the stream, raised read timeouts, and heartbeats. If a proxy holds a chatbot's words back until the answer is complete, the user sees nothing for a long time and then everything at once.

Caching reuses responses (`Cache-Control`, `ETag`, `Last-Modified`). Container registries and model hubs depend on content-addressed, immutable URLs where the name derives from the content. Forward proxies (`HTTP_PROXY`/`HTTPS_PROXY`) use `CONNECT` tunnels for HTTPS. Reverse proxies and ingress controllers (nginx, Envoy, HAProxy, Traefik, chapter 2.20), API gateways and service meshes add TLS termination, routing, retries, rate limiting and observability.

#### `curl` as a diagnostic tool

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

The `-w` timing shows where time goes: a long `time_namelookup` points to DNS, a long gap between `time_connect` and `time_appconnect` is the TLS handshake, and a long gap before `time_starttransfer` is server processing (for inference, model latency). It turns "the API feels slow" into a specific claim.

#### Reading a protocol trace

`curl --trace-ascii trace_file http://www.example.org/` logs the whole conversation. `==` lines are curl's notes, `=>` marks what curl sends, `<=` what comes back:

```text
== Info: Trying 93.184.216.34...
== Info: TCP_NODELAY set
== Info: Connected to www.example.org (93.184.216.34) port 80 (#0)
=> Send header, 79 bytes (0x4f)
0000: GET / HTTP/1.1
0010: Host: www.example.org
0027: User-Agent: curl/7.58.0
0040: Accept: */*
004d:
<= Recv header, 17 bytes (0x11)
0000: HTTP/1.1 200 OK
<= Recv header, 22 bytes (0x16)
0000: Accept-Ranges: bytes
<= Recv header, 12 bytes (0xc)
0000: Age: 17629
...
<= Recv header, 22 bytes (0x16)
0000: Content-Length: 1256
<= Recv header, 2 bytes (0x2)
0000:
<= Recv data, 1256 bytes (0x4e8)
0000: <!doctype html>.<html>.<head>. <title>Example Domain</title>.
0040: . <meta charset="utf-8" />. <meta http-equiv="Content-type
...
```

The hexadecimal numbers such as `0000:` are offsets curl adds, not data, and restart at zero after the headers. A blank line marks the end of the headers, and everything after it is the document. This split exists only inside user-space `curl`: the kernel and network treat headers and document identically.

### 2. Security goals and cryptographic building blocks

Transport security protects traffic on a network an attacker may control. It addresses four problems: proving data was not altered in transit (integrity), stopping others from reading it (confidentiality), proving who you are talking to (authentication), and protecting users' privacy from traffic analysis (data exhaust).

| Primitive | Purpose | Examples |
|---|---|---|
| **Symmetric encryption** | Fast bulk confidentiality with one shared secret key; modern **AEAD** modes also provide integrity | AES-128/256-GCM, ChaCha20-Poly1305 |
| **Key exchange** | Two parties agree a shared secret over an insecure channel without sending it | (EC)DHE: X25519, P-256 |
| **Public-key signatures** | Prove possession of a private key; verify with the public key; bind identity to a key | RSA, ECDSA, Ed25519 |
| **Cryptographic hashes** | Fixed-size fingerprint, collision/second-preimage resistant; integrity checks | SHA-256, SHA-384 |
| **MAC / HMAC** | Authenticate a message with a shared key | HMAC-SHA256 (GCM and Poly1305 embed their own) |
| **Key derivation** | Turn shared secrets into session keys | HKDF |

No single tool does everything: encryption hides data but does not prove who sent it, a signature proves the sender but hides nothing, and TLS needs both. A 128-bit key selects one of `2^128` possible substitution tables, and only the key holder can reverse it. Symmetric keys are fast but must somehow be shared, public-key schemes solve sharing but are slow, so protocols use public-key methods to agree on a session key and then switch to symmetric encryption for the data.

**Forward secrecy** comes from ephemeral Diffie-Hellman: keys are made fresh per session and thrown away, so if the server's long-term key leaks later, recorded traffic still cannot be decrypted.

**Hashes** map any input to a fixed-length digest, so a one-bit change changes the fingerprint completely. The birthday paradox sets the strength: an `n`-bit hash gives `2^(n/2)` collision resistance (256-bit gives `2^128`), motivating SHA-2 and SHA-3 at 256 and 384 bits. A hash alone gives integrity only against accidental change. Against an active attacker you need a MAC or signature.

**Man-in-the-middle.** An attacker who can redirect traffic (DNS spoofing, ARP spoofing, rogue Wi-Fi, BGP hijack, compromised proxy) can hold one encrypted session with the client and another with the server, reading everything in between unless the client can tell the server's key is not the real one. Encryption alone is not enough, you must authenticate the peer's key: hierarchical PKI (certificates and CAs, section 4), a decentralized web of trust (PGP), or pre-shared/pinned keys (SSH `known_hosts`, WireGuard).

Even encrypted traffic leaks metadata (who talks to whom, when, how much; destination names via SNI and DNS). Mitigations: ECH, DoT and DoH, MAC-address randomisation, onion routing. In a data centre, the practical concern is metadata exposure in multi-tenant networks and logs.

### 3. TLS

TLS sits between the application and TCP (or inside QUIC) and gives an authenticated, encrypted, integrity-protected byte stream. SSL is its obsolete predecessor. TLS has the handshake protocol (negotiates parameters, authenticates the peer, derives keys), the record protocol (fragments and protects each record) and alerts. HTTPS is HTTP over TLS on port 443. Other protocols use STARTTLS upgrades (SMTP, IMAP) or implicit TLS on a different port.

#### The handshake (TLS 1.3)

The diagram follows the handshake from the first client message to the first request. After the `ServerHello`, both sides hold handshake keys, so everything else is encrypted, including the certificate.

TLS 1.3 needs one round trip instead of two: the client guesses the key exchange and sends its key share in the first message, and both sides send key shares immediately. Only forward-secret key exchange is allowed (static-RSA key transport is gone), certificate and handshake messages are encrypted, ciphers come from a reduced set of strong AEAD options (AES-GCM, ChaCha20-Poly1305), and compression and renegotiation are removed. 0-RTT resumption allows early data, but it can be replayed, so use it only for idempotent requests.

Round trips: TCP setup is 1 RTT, TCP plus TLS 1.2 takes `3` RTTs, TCP plus TLS 1.3 takes `2` RTTs, saving a whole round trip before the first request byte.

TLS 1.2 had client hello, server hello, certificate, server key exchange, client key exchange, change cipher spec and finished messages. With old RSA key transport the client encrypted a random pre-master secret under the server's public key, so stealing the server key later could decrypt recorded sessions, which forward secrecy fixes. Change cipher spec signals encryption starts, and finished authenticates the whole transcript to detect tampering.

Extensions that matter in practice:

- **SNI** (Server Name Indication) names the host in `ClientHello`, so one IP can serve many certificates and load balancers route on the name. ECH can hide it. Testing an IP directly without SNI often returns a default certificate: use `curl --resolve` or `openssl -servername`.
- **ALPN** negotiates the application protocol (`h2`, `http/1.1`, `h3`).
- **Session tickets or PSKs** let a returning client skip the full handshake.
- **OCSP stapling** attaches a signed, recent revocation status to the handshake.

**Mutual TLS (mTLS)**: the server also requests and verifies a client certificate. Service meshes, the Kubernetes API and kubelet, etcd and Prometheus targets use it for service-to-service identity.

TLS costs CPU mainly at the handshake (public-key operations), little per byte (AES-NI). Terminating at load balancers or ingress concentrates handshakes. Disable TLS 1.0, 1.1 and SSLv3, prefer TLS 1.3 with a TLS 1.2 fallback, use modern ciphers (Mozilla "intermediate" profile), enable HSTS for browsers, and re-check with `testssl.sh` or `nmap --script ssl-enum-ciphers`.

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

![TLS handshake, certificates, PKI and troubleshooting](/img/linux-prelims/65c-tls-pki-troubleshoot.jpg)

*Figure: TLS handshake, certificate chain of trust, and TLS and HTTP troubleshooting.*

A **certificate** (X.509) binds a public key to an identity and is signed by a certificate authority (CA), like a passport. Important fields: subject, issuer, validity dates (notBefore, notAfter), public key, and the Subject Alternative Names (SAN: the DNS names or IPs it is valid for; browsers and modern libraries ignore the old CN). Also key usage and extended key usage (serverAuth, clientAuth), basic constraints (is this a CA), authority and subject key identifiers, CRL/OCSP URLs, and the issuer's signature.

Trust flows down from a root: the client knows the root, the root vouches for an intermediate, which vouches for the server. A client builds a chain from leaf to a trusted root using the intermediates the server presents, then checks each signature, the validity dates against its own clock, key usage and basic constraints, the name against the SAN, and revocation status if enabled.

The **trust store** is the list of roots a program believes. OS bundles live at `/etc/ssl/certs/ca-certificates.crt`. Others: Java `cacerts`, Python `certifi`, language bundles, the Kubernetes service-account CA, and container images (`update-ca-certificates`). "Unknown authority" usually means a private CA is missing from the relevant store, or the server left out its intermediate. Servers must send the full chain except the root. Browsers fetch missing intermediates via Authority Information Access (AIA), but curl, Java and Go fail.

#### Certificate authorities

Public CAs (Let's Encrypt, DigiCert, Google Trust Services) issue certificates for Internet-reachable names after checking domain control (DV, via a DNS or HTTP challenge). OV and EV add organisation checks. ACME (RFC 8555) automates issuance and renewal (certbot, acme.sh, Caddy, cert-manager). Let's Encrypt certificates last 90 days and lifetimes are shrinking, so automation is mandatory.

Private CAs cover internal names, mTLS and cluster components: HashiCorp Vault PKI, step-ca, cfssl, EJBCA, GCP CA Service, AWS Private CA, Active Directory Certificate Services, the kubeadm cluster CA, Istio and Linkerd mesh CAs. Keep the root offline, issue from intermediates, use name constraints, short lifetimes and automated rotation, and distribute the root to all trust stores through configuration management.

**Certificate Transparency (CT)** requires public CAs to log every certificate in append-only public logs, so monitor them for unexpected certificates for your domains. **CAA** DNS records restrict which CAs may issue for a domain.

#### Revocation and lifetimes

Revocation (cancelling a certificate before expiry) is hard: CRLs are large, OCSP raises privacy and availability problems (stapling helps), and browsers can use pushed sets (CRLite). The modern answer is short-lived certificates with automated renewal. Always monitor expiry (Prometheus `x509-certificate-exporter`, blackbox exporter `probe_ssl_earliest_cert_expiry`) and alert at 21, 7 and 3 days.

### 6. Troubleshooting TLS and HTTP

| Symptom (typical message) | Likely cause | Check |
|---|---|---|
| `certificate has expired` / `not yet valid` | Expired cert, or clock skew | `openssl x509 -dates`, `date`, `chronyc tracking` |
| `unable to get local issuer certificate` / `unknown authority` | Missing intermediate on server, or CA not in trust store | `s_client -showcerts`, `openssl verify`, `update-ca-certificates` |
| `hostname mismatch` / `no alternative certificate subject name matches` | Name not in SAN; connecting by IP or by an alias; wrong default cert (no SNI) | `x509 -ext subjectAltName`, `-servername`, `--resolve` |
| `self-signed certificate in chain` | Private CA not trusted by this client | Install the CA; do not disable verification |
| `handshake failure` / `no shared cipher` / `protocol version` | TLS version/cipher policy mismatch (old client, FIPS profile) | `s_client -tls1_2/-tls1_3`, `nmap --script ssl-enum-ciphers`, server config |
| `bad certificate` / `certificate required` (mTLS) | Client cert missing/invalid/not signed by the expected CA, wrong EKU | server logs, `s_client -cert -key` |
| Intermittent `connection reset` after idle | Idle timeouts differ across client, LB, server | `curl -v` timing, LB settings, keepalive/pool lifetimes |
| Works with `curl -k` only | Verification problem (see above); never leave `-k` in production | |
| `502`/`503`/`504` | Upstream down / slow / unhealthy / wrong port / protocol (HTTP vs HTTPS to backend) | proxy and upstream logs, `curl --resolve` direct to backend |
| Large uploads fail | Body size limits (`client_max_body_size`), timeouts, MTU/MSS (chapter 2.7) | proxy config, `413` |
| HTTP/2 stalls | Single TCP loss affects all streams; GOAWAY on max-age; proxy buffering | `curl --http2 -v`, tcpdump, `nstat` |

Several rows come down to a missing CA, a name missing from the SAN, or a drifted clock. When you cannot tell which layer fails, work up the stack: `dig` for DNS, `nc -zv` or `ss` for TCP, `openssl s_client -servername` for TLS, `curl -v` for HTTP, then the application. Compare against a known-good client, and capture with `tcpdump` and Wireshark (the TLS 1.3 handshake is encrypted after ServerHello, so export `SSLKEYLOGFILE` to decrypt it in Wireshark in labs).

### 8. Common mistakes

- Turning off verification (`-k`, `verify=False`, `InsecureSkipVerify`) to make an error go away and leaving it in production, treating HTTPS as proof of a trustworthy site, or treating encryption as authentication.
- No expiry monitoring or automated renewal, servers omitting the intermediate, certificates without a SAN, and wildcard certificates copied everywhere (large blast radius).
- World-readable, Git-committed or cross-environment-shared private keys, and a private root trusted on only some nodes, images or runtimes.
- Terminating TLS everywhere without a plan for mTLS, idle timeouts and buffering of streaming responses, ignoring clock synchronisation, and leaving old protocol versions and weak ciphers enabled for convenience.

### 9. Interview angles

- What happens in a TLS handshake, and how is TLS 1.3 different from 1.2?
- How does a client decide to trust a server certificate? (Chain, trust store, SAN, validity, revocation.)
- What is the difference between a CA, an intermediate and a leaf, and why keep the root offline?
- What are SNI, ALPN, mTLS and forward secrecy?
- A service works by IP but fails by name with TLS errors, or the other way round. Why? (SAN, SNI, default certificate.)
- Your cluster's API server certificate expired. What happens, and how do you recover and prevent it?
- How would you issue and rotate certificates for thousands of pods? (cert-manager, mesh CA, SPIFFE, short lifetimes.)
- What changes between HTTP/1.1, HTTP/2 and HTTP/3, and what are the trade-offs?
- Why do you get 504s from an inference endpoint on long generations? (Proxy timeouts, streaming or buffering.)

### Checkpoint questions (20)

<details>
<summary>1. Which HTTP methods are idempotent, how do `401` and `403` differ, and how do `502`, `503` and `504` differ?</summary>

`GET`, `HEAD`, `PUT`, `DELETE` and `OPTIONS` are idempotent (repeating an identical request has the same intended effect as sending it once), `POST` is not. `401 Unauthorized` means unauthenticated (credentials missing or invalid), `403 Forbidden` means authenticated but not allowed by policy. At a reverse proxy or load balancer, `502 Bad Gateway` means the upstream reset the connection or sent an invalid response, `503 Service Unavailable` means no healthy upstream endpoint in the pool, and `504 Gateway Timeout` means the upstream (such as a slow LLM inference call) did not respond before the proxy's read timeout.
</details>

<details>
<summary>2. Compare `HTTP/1.1`, `HTTP/2` (`RFC 9113`), and `HTTP/3` (`RFC 9114`).</summary>

- `HTTP/1.1`: text framing over TCP, keep-alive reuse, `Host:` virtual hosting, chunked streaming, but one request in flight per connection (HTTP-layer head-of-line blocking).
- `HTTP/2`: binary framing over one TCP and TLS connection (`ALPN: h2`, used by gRPC), many concurrent streams, `HPACK` header compression, per-stream flow control. One lost TCP packet still stalls all streams (TCP-level head-of-line blocking).
- `HTTP/3`: over QUIC (UDP with built-in TLS 1.3, `ALPN: h3`). Each stream recovers from loss independently, and setup takes `1-RTT` or `0-RTT`.
</details>

<details>
<summary>3. Why do long-lived HTTP/gRPC connection pools occasionally fail with `Connection reset by peer` on the first request after an idle gap, and how do you fix it?</summary>

A middlebox (reverse proxy, cloud load balancer, NAT gateway) has an idle timeout (say `60 s`) shorter than the client pool's keep-alive lifetime (say `120 s`). It closes the idle connection while the client still thinks the pooled socket is open, so the next write triggers a `RST`. Fix: set the server or load balancer `keepalive_timeout` longer than the client pool's maximum idle time, and enable TCP or HTTP/2 keepalive pings.
</details>

<details>
<summary>4. What four security properties does transport security address in chapter 10 of Computer Networking Problems and Solutions, and why does TLS combine public-key and symmetric cryptography?</summary>

Confidentiality (eavesdroppers cannot read data), integrity (data not altered in transit), authentication (the peer's identity, preventing man-in-the-middle), and privacy from traffic analysis (limiting metadata, or data exhaust). Public-key algorithms solve key exchange and identity checks over an untrusted network but are expensive. Symmetric AEAD ciphers (`AES-GCM`, `ChaCha20-Poly1305`) are orders of magnitude faster, especially with `AES-NI`, and encrypt the bulk of the session.
</details>

<details>
<summary>5. What is Forward Secrecy (PFS), how is it achieved in TLS, and why was static-RSA key exchange removed in TLS 1.3?</summary>

Forward secrecy means that even if a server's long-term private key is stolen years later, recorded past traffic still cannot be decrypted. TLS achieves it by agreeing a fresh secret per session with ephemeral Diffie-Hellman (`ECDHE`, curves like `X25519` or `P-256`) and destroying the ephemeral keys when the session ends. Static-RSA key transport had the client encrypt the pre-master secret directly with the server's long-term RSA public key, so it lacked forward secrecy, and TLS 1.3 removed it.
</details>

<details>
<summary>6. What is an AEAD cipher, and why is an unkeyed cryptographic hash (`SHA-256`) alone insufficient to authenticate a message?</summary>

An AEAD (Authenticated Encryption with Associated Data) cipher (`AES-128-GCM`, `AES-256-GCM`, `ChaCha20-Poly1305`) encrypts the payload and computes a keyed authentication tag in one operation, giving confidentiality and integrity. An unkeyed hash detects only accidental corruption: an active attacker who changes a message can trivially recompute a valid `SHA-256`, unless the message also uses a keyed MAC (`HMAC`) or a digital signature.
</details>

<details>
<summary>7. Trace the 1-RTT TLS 1.3 handshake (`RFC 8446`) and list five ways it improves upon TLS 1.2 (`RFC 5246`).</summary>

`ClientHello` carries supported cipher suites, SNI, ALPN and an ephemeral `key_share` (`X25519`) right away, and the server replies with `ServerHello` and its own `key_share`, so both derive handshake keys in 1 RTT. Improvements: (1) 1 RTT instead of two; (2) mandatory forward secrecy with `ECDHE`; (3) only modern AEAD ciphers (CBC, RC4, 3DES, MD5, SHA-1, compression and renegotiation removed); (4) every message after `ServerHello`, including the `Certificate`, is encrypted; (5) optional `0-RTT` resumption.
</details>

<details>
<summary>8. What is the security risk of TLS 1.3 `0-RTT` early data, and when is it safe to use?</summary>

The client sends application data in its first packet alongside `ClientHello`, encrypted under a pre-shared resumption key (`PSK`). A middlebox or attacker can replay that packet and the server could run the request twice (a replay attack). So `0-RTT` is safe only for idempotent requests such as `GET` with no state-changing side effects.
</details>

<details>
<summary>9. What do SNI (*Server Name Indication*) and ALPN (*Application-Layer Protocol Negotiation*) do in `ClientHello`?</summary>

SNI sends the target hostname (`api.example.com`) so an ingress controller, load balancer or multi-domain server on one IP can choose the X.509 certificate to present and decide where TLS passthrough traffic goes. ALPN negotiates the inner application protocol during the handshake (`h2` or `http/1.1`) without an extra round trip.
</details>

<details>
<summary>10. What is Mutual TLS (`mTLS`), and how is it used in Kubernetes and service meshes?</summary>

In standard TLS only the server presents a certificate (`extendedKeyUsage = serverAuth`). In mTLS the server also sends a `CertificateRequest`, and the client presents its own certificate (`extendedKeyUsage = clientAuth`) and signs the transcript with `CertificateVerify`. Kubernetes uses it between the kubelet and kube-apiserver and between etcd peers, and service meshes (Istio, Linkerd, Cilium) use short-lived SPIFFE workload identities for zero-trust service authentication.
</details>

<details>
<summary>11. Contrast the Root CA, Intermediate CA, and Leaf Certificate in a Hierarchical PKI, and explain why the Root CA must stay offline.</summary>

- The root CA is a self-signed trust anchor stored in client trust stores (`/etc/ssl/certs/ca-certificates.crt`), kept offline in an air-gapped HSM. If compromised, every system trusting it is compromised and every trust store must be replaced.
- An intermediate CA is signed by the root (`basicConstraints = critical, CA:TRUE`), stays online (Vault, step-ca) to sign day-to-day leaf certificates, and can be revoked if compromised.
- A leaf (end-entity) certificate is signed by an intermediate (`basicConstraints = CA:FALSE`) and deployed on a server or client with its private key.
</details>

<details>
<summary>12. Why do modern TLS clients ignore the Subject `CN` (*Common Name*), and what are the RFC 6125 rules for `SAN` (*Subject Alternative Name*) wildcards?</summary>

Per RFC 6125 and the CA/Browser Forum baseline requirements, clients check the hostname or IP only against the SAN extension (`DNS:...`, `IP:...`), not the CN. A wildcard SAN such as `*.lab.internal` matches only one leftmost DNS label: `api.lab.internal` yes, `a.b.lab.internal` or the bare apex `lab.internal` no.
</details>

<details>
<summary>13. Which certificates must a server send during the TLS handshake, and why does omitting the Intermediate CA break `curl` and Go while working in Chrome?</summary>

The leaf certificate followed by all required intermediates, not the root (the client already holds it). Desktop browsers download a missing intermediate from the leaf's Authority Information Access (AIA) URL or use their cache. CLI and API clients (`curl`, Go, Python, Java, `containerd`) do not chase AIA and fail at once with `unable to get local issuer certificate` or `x509: certificate signed by unknown authority`.
</details>

<details>
<summary>14. How does the `ACME` protocol (`RFC 8555`) automate certificate issuance, and when must you use `DNS-01` instead of `HTTP-01`?</summary>

An ACME client (cert-manager, certbot, Caddy) generates a keypair and CSR and asks the CA (such as Let's Encrypt, 90-day lifetime) for a certificate, proving domain control with an automated challenge. `HTTP-01` serves a token at `http://<domain>/.well-known/acme-challenge/<token>`, needs port 80 reachable from the CA, and cannot issue wildcards. `DNS-01` creates a signed `_acme-challenge.<domain>` `TXT` record via a DNS API, and is required for wildcard certificates (`*.example.com`) and for internal clusters not exposed to the Internet.
</details>

<details>
<summary>15. Compare `CRL`s, `OCSP`, `OCSP Stapling`, and Short-Lived Certificates for handling certificate revocation.</summary>

CRLs grow large to download. Live OCSP queries add handshake latency, reveal to the CA which site the client visits, and fail open if the responder is down. With OCSP stapling the server periodically fetches a signed, timestamped OCSP response and attaches it to the handshake. Modern infrastructure increasingly uses short-lived automated certificates (days or hours, via cert-manager or SPIFFE), so a compromised credential expires on its own without relying on revocation checks.
</details>

<details>
<summary>16. How do you test a specific backend server IP (`10.0.0.5`) with `curl` while still sending the right `SNI` and verifying the `api.example.com` certificate?</summary>

`curl --resolve api.example.com:443:10.0.0.5 https://api.example.com/`. By contrast `curl https://10.0.0.5/ -H 'Host: api.example.com'` omits the name from TLS SNI and fails SAN verification unless you add `-k`. `--resolve` overrides only the IP lookup and keeps SNI, SAN verification and the HTTP `Host:` header as `api.example.com`.
</details>

<details>
<summary>17. How do you install a private Root CA on Ubuntu/Debian, RHEL/Rocky, and `containerd` for a private container registry?</summary>

- Ubuntu or Debian: copy `ca.crt` to `/usr/local/share/ca-certificates/my-ca.crt`, run `sudo update-ca-certificates`.
- RHEL or Rocky: copy `ca.crt` to `/etc/pki/ca-trust/source/anchors/`, run `sudo update-ca-trust`.
- `containerd`: configure `/etc/containerd/certs.d/<registry-host>/hosts.toml` with `ca = "/path/to/ca.crt"`. Minimal containers (distroless), Python `certifi` or Java `cacerts` bundles inside pods may need the CA mounted via ConfigMap or Secret.
</details>

<details>
<summary>18. Where do `kubeadm` Kubernetes cluster certificates live, when do they expire, and how do you check and renew them?</summary>

`kubeadm` stores cluster CAs (`ca.crt`, `etcd/ca.crt`, `front-proxy-ca.crt`, valid 10 years) and leaf component certificates (`apiserver.crt`, `apiserver-kubelet-client.crt`, `etcd/server.crt`, valid **1 year**) in `/etc/kubernetes/pki/`. Check with `sudo kubeadm certs check-expiration`, renew with `sudo kubeadm certs renew all`, then restart the control-plane static pods.
</details>

<details>
<summary>19. Compare edge TLS termination, TLS re-encryption, and TLS passthrough on a Kubernetes Ingress or Gateway, according to chapter 6 of Production Kubernetes.</summary>

- Edge termination: the Ingress or Gateway decrypts TLS at the edge and forwards plain HTTP to the pod. Simplest, and takes TLS work off the application.
- Re-encryption: the Ingress terminates external TLS, reads L7 headers to route, and opens a new internal TLS or mTLS connection to the pod.
- Passthrough: the Ingress or load balancer reads only the unencrypted SNI in `ClientHello` and forwards the raw TCP/TLS stream to the pod, which terminates TLS itself. Needed when the backend must verify end-to-end client mTLS certificates.
</details>

<details>
<summary>20. What proxy settings must be tuned when serving streaming LLM token responses (`Server-Sent Events` / chunked HTTP or gRPC) behind an Ingress/reverse proxy?</summary>

Turn off response buffering so tokens reach the client at once (nginx `proxy_buffering off;` or `X-Accel-Buffering: no`), raise upstream read and send timeouts above the longest multi-minute generation (e.g. `proxy_read_timeout 600s;`, otherwise the proxy aborts with `504 Gateway Timeout`), and turn on HTTP/2 or gRPC keepalive pings.
</details>
