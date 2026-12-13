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

### 1. The structure of DNS

DNS maps **names to data**, mostly addresses. It is a distributed, hierarchical, replicated database whose namespace is a tree: the root (`.`), then top-level domains (`com`, `org`, `io`, country codes), then second-level domains (`example.com`), then subdomains (`gpu01.dc1.example.com`).

A **fully qualified domain name (FQDN)** ends with a dot (`gpu01.dc1.example.com.`). The trailing dot marks the name as absolute ("start from the root"). Without it a resolver may append **search domains**.

A **zone** is an administrative portion of the tree served by a set of authoritative servers. `example.com` can hold its subdomains in the same zone, or delegate them to other zones with NS records. A **domain** is a position in the tree, and a zone is a unit of management.

#### Delegation

Delegation runs through the parent zone, which holds NS records for the child plus glue `A` and `AAAA` records when the name servers sit inside the delegated zone. Glue solves a chicken-and-egg problem. To find the server for `example.com` you would otherwise have to resolve a name inside `example.com` first.

Authoritative servers hold the zone data and answer with the `aa` flag set. Recursive resolvers are the caching "DNS servers" in `resolv.conf`. They walk the tree for clients and cache the answers. Stub resolvers (libc or systemd-resolved on each host) just ask a recursive resolver. Keep these roles separate. A server that is both authoritative and open-recursive is a security problem, because it can be used for reflection and amplification attacks.

#### Replication

A primary holds the editable zone, and secondaries copy it by **zone transfer** (AXFR for a full copy, IXFR for changes only). The primary sends a NOTIFY when the zone changes, and the secondaries compare the SOA serial number to decide whether to fetch it. The question they ask is "has the version number gone up?" Modern setups often use API-driven zone management (Route 53, Cloud DNS). Decide early which server holds the editable copy of each zone.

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

#### Iterative versus recursive

The stub sends one *recursive* query (RD bit set, meaning "get me the final answer"). The recursive resolver makes *iterative* queries, following **referrals** ("I do not know, ask that server") down the tree. Root and TLD NS sets are almost always cached, so a typical lookup costs 0 to 1 upstream queries. On a cold cache, the root says "ask the `com` servers", the `com` server says "ask the `example.com` servers", and the authoritative server returns the address, which the resolver caches for the TTL.

#### TTL

Every record has a time-to-live in seconds. A low TTL allows fast failover but costs more queries. A high TTL reduces load but delays changes. To plan a change, lower the TTL *before* it, at least one old-TTL interval earlier, because caches worldwide still hold the old answer for up to the old TTL.

#### Negative caching

NXDOMAIN and NODATA answers are cached for the negative TTL (the SOA `minimum` field, RFC 2308). A name queried before it was created can keep failing for minutes after you create it.

#### Transport

DNS uses UDP/53 by default and TCP/53 for large answers (signalled by the `TC` truncation bit), zone transfers, and DoT or DoH. **EDNS(0)** advertises larger UDP payloads (commonly 1232 bytes, to avoid fragmentation) and carries DNSSEC flags. Firewalls that block TCP/53 or fragments break big answers, such as DNSSEC responses and long TXT records.

#### Response codes

`NOERROR` means the query succeeded, with or without data. `NXDOMAIN` means the name does not exist. `SERVFAIL` means the resolver could not get an answer, because of an upstream timeout, a DNSSEC failure or a lame delegation. `REFUSED` means policy, and `FORMERR` means a malformed query.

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

#### Anycast and latency

Public resolvers and root servers are anycast. Your latency to your own resolver (cloud-provided at 169.254.169.254 or the VPC resolver) dominates the DNS cost users see, so check it first.

### 3. Resource records

Each record has an owner name, a TTL, a class (always `IN` on the Internet), a type and data. The types below are the ones you meet in daily operations.

| Type | Purpose | Example |
|---|---|---|
| **A** | IPv4 address | `gpu01  IN A 10.20.0.45` |
| **AAAA** | IPv6 address | `gpu01  IN AAAA 2001:db8::45` |
| **CNAME** | Alias to another name (no other records may coexist at the same name; not allowed at the zone apex) | `www IN CNAME lb.example.com.` |
| **NS** | Name servers for a zone or delegation | `example.com. IN NS ns1.example.com.` |
| **SOA** | Start of authority: primary NS, admin mailbox, serial, refresh, retry, expire, negative TTL | one per zone |
| **MX** | Mail exchanger (priority, host) | `IN MX 10 mail.example.com.` |
| **TXT** | Free text: SPF, DKIM, DMARC, domain verification, ACME challenges | `_acme-challenge IN TXT "..."` |
| **SRV** | Service location: priority, weight, port, target | `_etcd-server-ssl._tcp IN SRV 0 5 2380 etcd1` |
| **PTR** | Reverse mapping (address to name) in `in-addr.arpa` or `ip6.arpa` | `45.0.20.10.in-addr.arpa. IN PTR gpu01.example.com.` |
| **CAA** | Which CAs may issue certificates | `IN CAA 0 issue "letsencrypt.org"` |
| **SVCB / HTTPS** | Service binding: ALPN (h2, h3), ports, IP hints | newer, used by browsers for HTTP/3 |
| **DS / DNSKEY / RRSIG / NSEC(3)** | DNSSEC chain-of-trust material | covered in the DNSSEC section below |
| **ALIAS / ANAME** | Provider-specific "CNAME at the apex" | Route 53 alias, Cloudflare flattening |

A minimal zone file shows how these records sit together. Note the per-NIC names, such as `gpu01-ib`, for fabric interfaces.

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

#### Round-robin DNS

Round-robin DNS returns several A records in rotating order, and clients usually try the first one. It has no health checks, so production uses health-checked records (cloud DNS routing policies), anycast, or a load balancer in front of the servers.

#### Reverse DNS

Reverse DNS answers the question "who lives at this address?" SSH and mail servers may do reverse lookups, and MPI, Slurm, Kerberos and NFS sometimes require forward and reverse records to agree (**forward-confirmed reverse DNS**). Slow reverse lookups cause slow logins, and `UseDNS no` in sshd turns that lookup off.

Octets are reversed because an address is most specific at its right end, while DNS names are most specific at the left. So `10.20.0.45` becomes `45.0.20.10.in-addr.arpa.`. Delegation follows the address blocks (/8, /16, /24). Smaller blocks need classless delegation tricks. When you add a node, create its forward and reverse records together.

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

#### dig versus getent

#### Important distinction

`dig` and `nslookup` talk DNS straight to the server you name (or the first one in `resolv.conf`). They skip `/etc/hosts`, nsswitch, the libc search-path logic and the NSS modules. `getent hosts`, `ping` and `curl` go through the C library, the same way your application does. When `dig` works but the application fails (or the reverse), compare `dig` with `getent hosts`, then check `nsswitch.conf`, the search domains, and which resolver the application uses. Go, Java and musl-based images each behave differently. Run `getent hosts` on the failing machine before you blame the DNS server.

### 5. How a Linux host resolves names

A `getaddrinfo()` call passes through several local files and helpers before a question leaves the machine. When a lookup hangs on one host and not another, the cause is often this local path.

1. The application calls a library function and does not care how the lookup works.
2. The library follows `/etc/nsswitch.conf`, which usually says to check `/etc/hosts` first.
3. If it chooses DNS, it reads the configured name server and sends the request over the network.
4. The server replies with the address, and the library returns it.

Real systems add helpers, but every helper is a shortcut on this road. When names resolve slowly or wrongly, start at `/etc/nsswitch.conf` and trace downward.

#### nsswitch.conf

`/etc/nsswitch.conf` sets the order of sources for the `hosts:` line. `files` means `/etc/hosts`, `dns` means the DNS servers, `myhostname` answers for the local host name, `resolve` hands the lookup to systemd-resolved, and `mdns4_minimal` handles `.local` names. Changing this file affects every libc-based program on the machine.

#### /etc/hosts

`/etc/hosts` holds static mappings, and the first match wins. Use it for `127.0.0.1 localhost`, the host's own name and a few bootstrap entries. Do not use it as a cluster-wide database. A classic Debian quirk is the line `127.0.1.1 hostname`. It makes the host resolve its own name to loopback, which breaks MPI and Kerberos assumptions, because peers hear "I am at 127.0.0.1".

#### /etc/resolv.conf

`/etc/resolv.conf` holds `nameserver` lines (up to 3 are used), `search` domains, and `options` such as `ndots:N`, `timeout:`, `attempts:`, `rotate` and `edns0`. The file is often a symlink managed by systemd-resolved (`/run/systemd/resolve/stub-resolv.conf`), NetworkManager, `resolvconf` or cloud-init. Hand edits get overwritten, so configure the manager instead (netplan `nameservers`, `nmcli`, `resolved.conf`). A `127.0.0.53` or `127.0.0.1` nameserver means a local caching daemon, such as systemd-resolved, dnsmasq, nscd or BIND.

#### systemd-resolved

systemd-resolved provides a stub at 127.0.0.53 with a cache, per-interface DNS servers and routing domains. Those give you **split DNS**: send `corp.example.com` to the VPN's resolver, and everything else to the default resolver. It also handles LLMNR and mDNS and supports DNSSEC and DoT. Inspect it with `resolvectl status`, `query` and `statistics`, and `flush-caches`. Configure it in `/etc/systemd/resolved.conf`. mDNS and LLMNR fill the local-name gap by multicasting a request for a name.

#### Search domains and ndots

With `search dc1.example.com example.com` and `ndots:1` (the glibc default), `gpu01` is tried as `gpu01.dc1.example.com`, then `gpu01.example.com`, then `gpu01.` A name with at least `ndots` dots is tried as absolute *first*. A trailing dot always means absolute, and it sends exactly one query. That is why trailing-dot FQDNs are the first fix for slow lookups in a busy cluster. Every failed expansion costs a query and its latency.

#### Timeouts

Timeouts add the most delay. glibc defaults to 5 seconds per attempt with 2 attempts per nameserver, so one dead resolver at the front of the list stalls every lookup for 5 to 10 seconds. Mitigate it with `options timeout:1 attempts:2 rotate`, or with a local caching resolver that fails over quickly.

#### Caching depends on the program

glibc does **not** cache, unless nscd or systemd-resolved does. The JVM caches positive lookups per `networkaddress.cache.ttl`, which is forever under a security manager by default. Go caches nothing and resolves on each call. nginx resolves upstream names **only at startup** unless you use a variable plus a `resolver`. Know your application's behaviour before you rely on DNS failover.

#### Hostnames

The hostname lives in `/etc/hostname` (set it with `hostnamectl set-hostname`), and `hostname -f` should resolve to the primary address. GCP sets names through DHCP, metadata and an internal zone (`<instance>.<zone>.c.<project>.internal`). Give clusters predictable names such as `gpu-rack03-node07`, because Slurm node definitions, MPI hostfiles, monitoring labels and certificates all depend on them.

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

### 7. DNSSEC: signed answers

In simple words, DNSSEC lets a resolver check that an answer really came from the zone owner, and was not changed on the way. It does not hide the answer. It adds a signature next to it.

Plain DNS has no proof. Anyone on the path who can reply faster than the real server can forge an answer, a problem called cache poisoning. DNSSEC fixes this by signing the records in each zone. The zone owner holds a private key and signs each set of records (an **RRSIG** record holds the signature). The matching public key is published as a **DNSKEY** record. The parent zone publishes a hash of the child's key in a **DS** record, and that chain of hashes runs up to the root, whose key is widely known.

A validating resolver checks the chain. If every signature checks out, it sets the **`ad`** flag in its answer. If a signature is missing, expired or wrong, the resolver refuses the data and returns **SERVFAIL**. That is why a DNSSEC mistake looks like a total outage for the zone, even though the records are fine.

```bash
dig +dnssec www.example.com              # look for RRSIG records and the ad flag
dig +cd www.example.com                  # checking disabled: get the raw data to see what is wrong
delv www.example.com                     # a validating lookup that explains each step, if installed
```

The common mistakes are expired signatures after a zone was not re-signed, a DS record in the parent that no longer matches the child's key, and an operator who forgot to publish the new DNSKEY before a key rollover. The first two show up as SERVFAIL. Check the signature dates before anything else.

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

### 11. Interview angles

- "What happens when you type a URL in the browser? Focus on DNS." (Stub, recursive resolver, root, TLD, authoritative, caching and TTL.)
- "Difference between recursive and authoritative servers? Between a zone and a domain?"
- "Why can't you put a CNAME at the zone apex?" (SOA and NS must coexist with it, and a CNAME excludes other records. ALIAS or ANAME can replace it.)
- "A Kubernetes pod resolves slowly. What are the usual causes?" (`ndots`, CoreDNS load, the conntrack race, NodeLocal DNSCache.)
- "`dig` works, but `curl` fails by name. Why?" (nsswitch, hosts file, search path, IPv6, proxy settings.)
- "How do you migrate a service to a new IP with minimal downtime?" (Lower the TTL ahead of time, switch the IP, wait, then restore the TTL.)
- "What does `SERVFAIL` mean? How do you find the cause?" (`dig +trace`, DNSSEC, lame delegation.)
- "Explain DNSSEC in two minutes."
- "How would you design DNS for a 1,000-GPU cluster with several networks per node?"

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

#### Lease timers

T1 (renewal) is at 50% of the lease. The client quietly asks the same server to extend. T2 (rebind) is at 87.5%, and the client asks any reachable server. At expiry the client must stop using the address and restart. A long job on a node with a short lease and an unreachable DHCP server is a failure waiting to happen, so use long leases or static addressing for servers. INFORM asks for options only, which suits a host with a static address that wants DNS settings. A NAK tells a client that its requested address is not valid here, usually because it moved networks, so it restarts.

#### Relays, scopes and options

Broadcasts do not cross routers, so a central DHCP server cannot hear a rack VLAN's request by default. A DHCP relay agent on the switch or router listens for the broadcast and forwards it. Examples are `ip helper-address` on a switch SVI or router interface, `dhcrelay`, and `dnsmasq --dhcp-relay`. The relay writes its interface address into `giaddr` and unicasts the request to the server. The server reads `giaddr` to pick the scope (subnet pool). Option 82 (relay agent information) can carry a circuit ID or remote ID that identifies the switch port, so data centres can assign addresses by the port a server is plugged into.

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

First find out which client is in charge. It may be `dhclient` (legacy), `systemd-networkd`, NetworkManager (with its internal client or `dhclient`), `dhcpcd`, or cloud-init with netplan. To see what a host received, use `ip addr` (look for `dynamic` and `valid_lft`), `networkctl status eth0`, `nmcli device show eth0`, the lease files and `journalctl -u systemd-networkd`. Force a renewal with `sudo networkctl renew eth0`, `sudo dhclient -r eth0 && sudo dhclient eth0`, or `nmcli device reapply eth0`.

#### What a lease file holds

A lease file is a plain-text record of what the client was given and when it must renew. The `dhclient` format looks like this:

```text
lease {
  interface "eno1";
  fixed-address 10.50.0.11;
  option subnet-mask 255.255.255.0;
  option routers 10.50.0.1;
  option domain-name-servers 10.50.0.10;
  renew 2 2026/12/15 06:00:00;
  expire 2 2026/12/15 12:00:00;
}
```

The `renew` and `expire` lines are the T1 and lease-end times in human form. `systemd-networkd` keeps its lease data in `/run/systemd/netif/leases/` in a key and value form (ADDRESS, ROUTER, DNS and similar). When the lease file and `ip addr` disagree, trust the lease file only as a record of the last exchange, and ask the server what it currently holds.

#### DHCP servers

Server options include ISC dhcpd (end-of-life but widely deployed), ISC Kea (modern, with JSON config, a REST API, HA hooks and database backends), dnsmasq (a small DHCP, DNS and TFTP server for labs and appliances), and the DHCP built into cloud networks, routers or BMCs.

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

The Kea equivalent is a JSON fragment:

```json
// Kea DHCPv4 fragment: subnet with pool and a reservation
{ "subnet4": [{ "subnet": "10.50.0.0/24",
   "pools": [{ "pool": "10.50.0.100 - 10.50.0.200" }],
   "option-data": [{ "name": "routers", "data": "10.50.0.1" }],
   "reservations": [{ "hw-address": "aa:bb:cc:dd:ee:01", "ip-address": "10.50.0.11", "hostname": "gpu01" }] }] }
```

#### Hardening and diagnostics

On switches, turn on DHCP snooping and dynamic ARP inspection, and restrict which ports may answer as DHCP servers. Reserve infrastructure addresses by MAC or client ID. Keep pools separate from static ranges, because a static address inside the pool produces duplicate IPs. Capture the exchange with `sudo tcpdump -ni eno2 -vvv 'port 67 or port 68'`. The tools `dhcping` and `nmap --script broadcast-dhcp-discover` can probe servers, but only on networks you are authorised to test. Watch pool utilisation and alert before it runs out.

Symptoms point to causes. A **169.254.x.x** address means no DHCP reply arrived, so check the VLAN, the relay, the server and the pool. A **wrong gateway** points to a rogue server. **Duplicate IPs** mean a static address sits inside the pool. A **PXE boot that hangs at "TFTP"** suggests a firewall or MTU problem, and a **PXE loop** suggests a boot order or a UEFI and BIOS mismatch.

### 2. Private addressing and why NAT exists

IPv4 has 32 bits, which cannot give every device a unique public address. RFC 1918 reserves private blocks that are not routed on the public Internet: `10.0.0.0/8`, `172.16.0.0/12` and `192.168.0.0/16`. Two other ranges matter too. `100.64.0.0/10` is carrier-grade NAT shared space (RFC 6598), and `169.254.0.0/16` is link-local.

Many networks reuse the same private ranges. So a Network Address Translator at the boundary rewrites addresses and ports, and that lets private hosts reach public ones through one or a few public addresses. NAT also became an accidental security boundary, because inbound connections are not forwarded without an explicit mapping. But NAT is not a firewall, and it gives no real security by itself.

### 3. Types of NAT

| Type | What changes | Typical use |
|---|---|---|
| **Static NAT (1:1)** | A fixed inside address matches a fixed outside address | Publish a server on a public IP; elastic IPs in the cloud |
| **Dynamic NAT** | Inside addresses map to a pool of outside addresses on demand | Rare today |
| **PAT / NAPT / masquerade** | Many inside hosts share one outside address, distinguished by the translated **source port** | Home routers, NAT gateways, Cloud NAT, `iptables -j MASQUERADE` |
| **SNAT** | Rewrite the **source** address (the outbound direction) | Egress to the Internet, forcing a known source IP |
| **DNAT** | Rewrite the **destination** (inbound) | Port forwarding, load balancing (Kubernetes Services, Docker `-p`) |
| **Hairpin / NAT loopback** | Inside client reaches an inside server via its public address | Needs SNAT as well, or the reply bypasses the NAT and the client rejects it |
| **CGNAT / LSN** | Provider-level NAT44 shared by many subscribers (100.64/10) | ISPs |
| **NAT64 / DNS64, 464XLAT** | Translate IPv6 clients to IPv4 servers | IPv6-only networks reaching IPv4 content |
| **NAT66 / NPTv6** | Stateless prefix translation for IPv6 | Rare; multihoming |

PAT is the type you meet most often. A `MASQUERADE` rule is PAT: many hosts share one address because each connection gets its own port.

#### How PAT works

The inside host `10.0.0.5` opens a connection from port 51000. The gateway rewrites the source to its own outside address and a new port (say 40001), and it records the pair. When the reply comes back to port 40001, the gateway looks it up and rewrites the destination back to `10.0.0.5:51000`. The outside server never learns the inside address.

The gateway keeps a translation table keyed by the flow's 5-tuple. On Linux that is the conntrack table. The first outbound packet creates an entry, and replies match it and are rewritten back. Entries expire on timers. Established TCP lasts hours, TCP after FIN lasts seconds, UDP lasts 30 to 120 seconds, and ICMP lasts 30 seconds. NAT also fixes up IP and TCP or UDP checksums, and the payloads of ICMP errors.

Consequences to plan for:

- **Inbound connections are blocked** unless a DNAT or static mapping exists. The usual ways around this are port forwarding, UPnP or NAT-PMP, and STUN or ICE hole punching.
- **NAT is stateful, so its state is a failure domain.** A gateway reboot drops every connection. HA pairs must sync their state. Asymmetric routing around a NAT breaks flows. A full table logs `nf_conntrack: table full, dropping packet`.
- **Port exhaustion.** One outside address has about 64k ports per destination 3-tuple. When many clients connect to the same destination (a package mirror, an API endpoint, an object store), they exhaust the mapping space. Then 64,000 simultaneous connections to one destination use every port, and the next connection has nothing to map to. Cloud NAT documents this behaviour. The fixes are more addresses or ports per VM, connection reuse, shorter TCP time-wait on the gateway, and spreading traffic across destinations. Work the same arithmetic for a 500-node cluster that pulls from one registry, and decide how many outside addresses that needs.
- **Embedded addresses.** Active FTP, SIP, H.323, IRC DCC and some RPC protocols carry IPs and ports inside the payload. They need an application-level gateway (ALG) helper, or they fail.
- **End-to-end traffic.** IPsec AH is incompatible with NAT. ESP needs NAT-T (UDP 4500). Peer-to-peer traffic needs STUN, TURN or ICE. Auditing requires matching NAT mapping logs back to the original address, as CGNAT logs do.
- **Fragmentation.** Later fragments carry no ports and may not match an entry. Path MTU discovery is still needed, so that the sender learns the smallest MTU on the path.

With IPv6 there are enough addresses for end-to-end addressing again, so use a stateful firewall for policy instead of NAT. Before you put a NAT gateway in front of a service, decide which inbound paths it needs and how many ports the destination will use.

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

#### Reading a conntrack entry

`tcp 6 431999 ESTABLISHED src=10.0.0.5 dst=198.51.100.7 sport=51000 dport=443 src=198.51.100.7 dst=203.0.113.9 sport=443 dport=40001 [ASSURED]` is a typical entry. The first tuple is the original direction, from the inside address. The second is the expected reply tuple, whose destination is the translated address and port. The difference between the two shows the mapping. Inside `10.0.0.5` appears to the outside as `203.0.113.9:40001`.

#### Masquerade versus SNAT

`MASQUERADE` looks up the outgoing interface address for every new flow. It flushes the mappings when the interface goes down, which suits dynamic addresses from DHCP or PPP. `SNAT --to-source` uses a fixed address. It is slightly cheaper, and it keeps conntrack entries across link flaps, so use it with static public IPs.

#### Hairpin NAT

Hairpin NAT happens when an inside client reaches a DNAT-published inside server through the public address. DNAT delivers the packet with the client's inside source address. The server then replies directly to the client, bypassing the NAT, and the client drops the reply because it came from an unexpected address. The fixes are to SNAT or masquerade such traffic (`-s 10.0.0.0/24 -d 10.0.0.20 -j MASQUERADE`), or, usually better, to use split DNS so that inside clients resolve the server's inside address.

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

### 7. Interview angles

- "Walk through DHCP DORA. What changes if there is a relay?"
- "A node PXE boots but hangs after getting an IP. What do you check?" (TFTP or HTTP boot server, the filename option, the firewall, UEFI or BIOS architecture.)
- "What is the difference between SNAT, DNAT, masquerade and PAT?"
- "Explain what a conntrack entry shows."
- "Pods can't reach the Internet, but nodes can. Where would you look?" (Masquerade rule, CNI egress, NetworkPolicy, MTU, DNS.)
- "What breaks with NAT?" (Inbound connections, embedded addresses, IPsec AH, peer-to-peer; state and port exhaustion.)
- "Why don't we NAT RoCE traffic?"
- "How do cloud NAT gateways run out of ports, and how do you avoid it?"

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

#### Connections and versions

HTTP/1.0 opened one TCP connection per request. HTTP/1.1 added persistent connections (keep-alive), the `Host` header for virtual hosting, chunked encoding and cache controls. It still handles one request in flight per connection, so browsers open several connections, and head-of-line blocking still occurs at the HTTP layer.

HTTP/2 (RFC 9113) multiplexes many streams over one TCP connection using binary frames. It compresses headers with HPACK and applies flow control per stream. Server push has largely been abandoned. Browsers require TLS for it (ALPN `h2`), and gRPC runs on it. Its weakness is that one lost TCP packet stalls all streams. That is TCP-level head-of-line blocking.

HTTP/3 (RFC 9114) runs on QUIC over UDP, which removes that weakness. Streams are independent, handshakes are faster, connections can migrate, and TLS 1.3 is built in. Clients discover it through `Alt-Svc` or `HTTPS` DNS records. It is useful at the edge and in CDNs, while inside data centres HTTP/2 over TCP remains the usual choice.

Reusing a connection saves the TCP and TLS handshake costs (1 RTT plus 1 RTT). Clients should reuse sessions through connection pools, `requests.Session`, or gRPC channels. Servers and middleboxes have idle timeouts. nginx's `keepalive_timeout` defaults to 75 seconds, and cloud load balancers use 60 to 350 seconds. These timeouts must line up. A load balancer that closes idle connections after 60 seconds, paired with a client pool that keeps them for 120 seconds, hands the client connections that are already closed. The next request then fails with a reset.

Long-lived connections (WebSocket, Server-Sent Events, token streams) need proxies that do not buffer the stream, raised read timeouts, and heartbeats. If a proxy holds a chatbot's words back until the answer is complete, the user sees nothing for a long time and then everything at once.

Caching reuses responses (`Cache-Control`, `ETag`, `Last-Modified`). Container registries and model hubs depend on content-addressed, immutable URLs, where the name derives from the content. Forward proxies (`HTTP_PROXY` and `HTTPS_PROXY`) use `CONNECT` tunnels for HTTPS. Reverse proxies and ingress controllers (nginx, Envoy, HAProxy, Traefik) sit in front of the servers. API gateways and service meshes add TLS termination, routing, retries, rate limiting and observability.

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

#### Reading a protocol trace

`curl --trace-ascii trace_file http://www.example.org/` logs the whole conversation. Lines that start with `==` are curl's notes, `=>` marks what curl sends, and `<=` marks what comes back:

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

The hexadecimal numbers such as `0000:` are offsets that curl adds. They are not data, and they restart at zero after the headers. A blank line marks the end of the headers, and everything after it is the document. This split exists only inside user-space `curl`. The kernel and the network treat headers and document identically.

### 2. Security goals and cryptographic building blocks

Transport security protects traffic on a network that an attacker may control. It addresses four problems. It proves that data was not altered in transit (integrity). It stops others from reading the data (confidentiality). It proves who you are talking to (authentication). And it protects users' privacy from traffic analysis, which is the data exhaust that reveals who talks to whom.

| Primitive | Purpose | Examples |
|---|---|---|
| **Symmetric encryption** | Fast bulk confidentiality with one shared secret key. Modern **AEAD** modes also provide integrity | AES-128/256-GCM, ChaCha20-Poly1305 |
| **Key exchange** | Two parties agree on a shared secret over an insecure channel without sending it | (EC)DHE: X25519, P-256 |
| **Public-key signatures** | Prove possession of a private key, verify with the public key, and bind an identity to a key | RSA, ECDSA, Ed25519 |
| **Cryptographic hashes** | Fixed-size fingerprint, resistant to collisions and second preimages. Used for integrity checks | SHA-256, SHA-384 |
| **MAC / HMAC** | Authenticate a message with a shared key | HMAC-SHA256 (GCM and Poly1305 embed their own) |
| **Key derivation** | Turn shared secrets into session keys | HKDF |

No single tool does everything. Encryption hides data but does not prove who sent it. A signature proves the sender but hides nothing. TLS needs both. A 128-bit key selects one of `2^128` possible substitution tables, and only the key holder can reverse the result. Symmetric keys are fast but must somehow be shared. Public-key schemes solve the sharing problem but are slow. So protocols use public-key methods to agree on a session key, and then switch to symmetric encryption for the data.

#### Forward secrecy

Forward secrecy comes from ephemeral Diffie-Hellman. Keys are made fresh for each session and thrown away afterwards. So if the server's long-term key leaks later, recorded traffic still cannot be decrypted.

#### Hashes

Hashes map any input to a fixed-length digest, so a one-bit change completely changes the fingerprint. The birthday paradox sets the strength. An `n`-bit hash gives `2^(n/2)` collision resistance, so a 256-bit hash gives `2^128`. That is the reason for SHA-2 and SHA-3 at 256 and 384 bits. A hash alone gives integrity only against accidental change. Against an active attacker, you need a MAC or a signature.

#### Man-in-the-middle

An attacker who can redirect traffic can hold one encrypted session with the client and another with the server. The attacker reads everything in between, unless the client can tell that the server's key is not the real one. Such redirection can come from DNS spoofing, ARP spoofing, a rogue Wi-Fi network, a BGP hijack or a compromised proxy. Encryption alone is not enough. You must authenticate the peer's key. That is done with a hierarchical PKI (certificates and certificate authorities), a decentralized web of trust (PGP), or pre-shared or pinned keys (SSH `known_hosts`, WireGuard).

Even encrypted traffic leaks metadata: who talks to whom, when, how much, and destination names through SNI and DNS. Mitigations include ECH, DoT and DoH, MAC-address randomisation and onion routing. In a data centre, the practical concern is metadata exposure in multi-tenant networks and in logs.

### 3. TLS

TLS sits between the application and TCP, or inside QUIC, and gives an authenticated, encrypted, integrity-protected byte stream. SSL is its obsolete predecessor. TLS has three parts. The handshake protocol negotiates parameters, authenticates the peer and derives keys. The record protocol fragments and protects each record. Alerts report errors. HTTPS is HTTP over TLS on port 443. Other protocols use STARTTLS upgrades (SMTP, IMAP) or implicit TLS on a different port.

#### The handshake (TLS 1.3)

![TLS](/img/tr/net-04/06-tls.jpg)

*Figure 2.10.2. The TLS 1.3 handshake and how to check a certificate.*

The steps below follow the handshake from the first client message to the first request. After the `ServerHello`, both sides hold handshake keys, so everything else is encrypted, including the certificate.

TLS 1.3 needs one round trip instead of two. The client guesses the key exchange and sends its key share in the first message, and the server sends its key share straight back. Only forward-secret key exchange is allowed, so static-RSA key transport is gone. The certificate and handshake messages are encrypted. Ciphers come from a reduced set of strong AEAD options (AES-GCM and ChaCha20-Poly1305), and compression and renegotiation are removed. 0-RTT resumption allows early data, but that data can be replayed, so use it only for idempotent requests.

Round trips matter. TCP setup takes 1 RTT. TCP plus TLS 1.2 takes 3 RTTs, and TCP plus TLS 1.3 takes 2 RTTs, so TLS 1.3 saves a whole round trip before the first request byte.

TLS 1.2 had client hello, server hello, certificate, server key exchange, client key exchange, change cipher spec and finished messages. With old RSA key transport, the client encrypted a random pre-master secret under the server's public key. So stealing the server key later could decrypt recorded sessions, which forward secrecy fixes. Change cipher spec signals that encryption starts. The finished message authenticates the whole transcript, so tampering is detected.

#### Extensions that matter in practice

- **SNI** (Server Name Indication) names the host in `ClientHello`. One IP can serve many certificates, and load balancers can route on the name. ECH can hide it. Testing an IP directly without SNI often returns a default certificate, so use `curl --resolve` or `openssl -servername`.
- **ALPN** negotiates the application protocol (`h2`, `http/1.1`, `h3`).
- **Session tickets or PSKs** let a returning client skip the full handshake.
- **OCSP stapling** attaches a signed, recent revocation status to the handshake.

#### Mutual TLS (mTLS)

In mTLS, the server also requests and verifies a client certificate. Service meshes, the Kubernetes API and kubelet, etcd and Prometheus targets use it for service-to-service identity.

TLS costs CPU mainly at the handshake, because the public-key operations are expensive. It costs little per byte, thanks to AES-NI. Terminating TLS at load balancers or ingress concentrates the handshakes in one place. Disable TLS 1.0, 1.1 and SSLv3. Prefer TLS 1.3 with a TLS 1.2 fallback, use modern ciphers (the Mozilla "intermediate" profile), enable HSTS for browsers, and re-check the setup with `testssl.sh` or `nmap --script ssl-enum-ciphers`.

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

#### Trust stores

The **trust store** is the list of roots a program believes. OS bundles live at `/etc/ssl/certs/ca-certificates.crt`. Other programs keep their own: Java `cacerts`, Python `certifi`, language bundles, the Kubernetes service-account CA, and container images (`update-ca-certificates`). "Unknown authority" usually means a private CA is missing from the relevant store, or the server left out its intermediate. Servers must send the full chain except the root. Browsers fetch a missing intermediate through Authority Information Access (AIA), but curl, Java and Go fail.

#### Certificate authorities

Public CAs (Let's Encrypt, DigiCert, Google Trust Services) issue certificates for names reachable from the Internet, after they check domain control (DV, through a DNS or HTTP challenge). OV and EV add organisation checks. ACME (RFC 8555) automates issuance and renewal (certbot, acme.sh, Caddy, cert-manager). Let's Encrypt certificates last 90 days, and lifetimes are shrinking, so automation is mandatory.

Private CAs cover internal names, mTLS and cluster components. Examples are HashiCorp Vault PKI, step-ca, cfssl, EJBCA, GCP CA Service, AWS Private CA, Active Directory Certificate Services, the kubeadm cluster CA, and the Istio and Linkerd mesh CAs. Keep the root offline, issue from intermediates, use name constraints, short lifetimes and automated rotation, and distribute the root to all trust stores through configuration management.

#### Certificate Transparency

Certificate Transparency (CT) requires public CAs to log every certificate in append-only public logs. Monitor those logs for unexpected certificates for your domains. **CAA** DNS records restrict which CAs may issue for a domain.

#### Revocation and lifetimes

Revocation, which means cancelling a certificate before it expires, is hard. CRLs are large, OCSP raises privacy and availability problems (stapling helps), and browsers can use pushed sets (CRLite). The modern answer is short-lived certificates with automated renewal. Always monitor expiry with Prometheus `x509-certificate-exporter` or the blackbox exporter's `probe_ssl_earliest_cert_expiry`, and alert at 21, 7 and 3 days.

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

### 7. Interview angles

- What happens in a TLS handshake, and how is TLS 1.3 different from 1.2?
- How does a client decide to trust a server certificate? (Chain, trust store, SAN, validity, revocation.)
- What is the difference between a CA, an intermediate and a leaf, and why keep the root offline?
- What are SNI, ALPN, mTLS and forward secrecy?
- A service works by IP but fails by name with TLS errors, or the other way round. Why? (SAN, SNI, default certificate.)
- Your cluster's API server certificate expired. What happens, and how do you recover and prevent it?
- How would you issue and rotate certificates for thousands of pods? (cert-manager, mesh CA, SPIFFE, short lifetimes.)
- What changes between HTTP/1.1, HTTP/2 and HTTP/3, and what are the trade-offs?
- Why do you get 504s from an inference endpoint on long generations? (Proxy timeouts, streaming or buffering.)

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
<summary>4. What four security properties does transport security address, and why does TLS combine public-key and symmetric cryptography?</summary>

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
<summary>19. Compare edge TLS termination, TLS re-encryption, and TLS passthrough on a Kubernetes Ingress or Gateway.</summary>

- Edge termination: the Ingress or Gateway decrypts TLS at the edge and forwards plain HTTP to the pod. Simplest, and takes TLS work off the application.
- Re-encryption: the Ingress terminates external TLS, reads L7 headers to route, and opens a new internal TLS or mTLS connection to the pod.
- Passthrough: the Ingress or load balancer reads only the unencrypted SNI in `ClientHello` and forwards the raw TCP/TLS stream to the pod, which terminates TLS itself. Needed when the backend must verify end-to-end client mTLS certificates.
</details>

<details>
<summary>20. What proxy settings must be tuned when serving streaming LLM token responses (`Server-Sent Events` / chunked HTTP or gRPC) behind an Ingress/reverse proxy?</summary>

Turn off response buffering so tokens reach the client at once (nginx `proxy_buffering off;` or `X-Accel-Buffering: no`), raise upstream read and send timeouts above the longest multi-minute generation (e.g. `proxy_read_timeout 600s;`, otherwise the proxy aborts with `504 Gateway Timeout`), and turn on HTTP/2 or gRPC keepalive pings.
</details>
