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

When a name does not resolve, you first need a picture of what DNS stores. Think of a phone book that has been split across thousands of offices, each responsible for its own pages, with a clear rule for finding the right office. DNS maps **names to data**, mostly addresses. It is a distributed, hierarchical, replicated database, and its namespace is a tree. At the top sits the root (`.`). Below it come top-level domains such as `com`, `org`, `io` and country codes, then second-level domains such as `example.com`, then subdomains such as `gpu01.dc1.example.com`.

A **fully qualified domain name (FQDN)** ends with a dot, as in `gpu01.dc1.example.com.`. The trailing dot marks the name as absolute, which means "start from the root, do not guess". Without it, a resolver may append **search domains** to the name.

The rest of the section explains the terms that describe this tree. A **zone** is an administrative portion of the tree, served by a set of authoritative servers. `example.com` can hold its subdomains inside the same zone, or delegate them to other zones with NS records. A **domain** is a position in the tree, while a zone is a unit of management. A useful way to keep them apart is that a domain is a place on the map and a zone is the area one office looks after.

**Delegation** runs through the parent zone, the way a head office hands a branch its own phone book. The parent holds NS records, plus glue `A` and `AAAA` records when the name servers sit inside the delegated zone. Those records point to the child zone's servers. Glue exists because of a chicken-and-egg problem: to find the server for `example.com`, you would otherwise have to resolve a name inside `example.com` first.

**Authoritative servers** hold the zone data and answer for it, with the `aa` flag set. They are the source of truth. **Recursive resolvers** are the caching "DNS servers" listed in `resolv.conf`. They walk the tree for clients and cache the answers. **Stub resolvers**, the libc or systemd-resolved code on each host, simply ask a recursive resolver. Keep these roles separate. A server that is both authoritative and open-recursive is a security problem, because it allows reflection and amplification.

**Replication** works through a primary, also called the master, which holds the editable zone. Secondaries, also called slaves, copy it by **zone transfer**. They use AXFR for a full copy or IXFR for an incremental one. A NOTIFY message triggers the copy, and the SOA serial number governs it. In plain words, the secondary asks "has the version number gone up?" and copies only when it has. Modern setups often use API-driven zone management with a provider such as Route 53 or Cloud DNS instead.

When you set up replication, decide early which server holds the editable copy of each zone, because every other copy depends on it.

### 2. How a lookup actually works

Suppose a service calls a hostname and the answer is slow or wrong. To find the cause, you need to know which server walks the tree and how long each answer is kept. The diagram follows one lookup from the application to the authoritative server.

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

Read the diagram from the top. The stub asks once, and the recursive resolver does the rest of the work, like an assistant who is sent to ask several offices on your behalf while you wait at your desk.

**Iterative versus recursive.** The stub sends one *recursive* query, with the RD bit set. That is a request that says "please get me the final answer". The recursive resolver then makes *iterative* queries of its own, following **referrals** down the tree. A referral is a server saying "I do not know, but ask that server". It relies on its cache of NS records and answers. The root and TLD NS sets are almost always cached, so a typical lookup costs 0 to 1 upstream queries.

Walk through a cold-cache lookup of `www.example.com` to see the pieces move. The stub asks the recursive resolver. The resolver has never heard of the name, so it asks a root server, which answers "I do not know, but the `com` servers do". It asks a `com` server, which answers "I do not know, but these are the servers for `example.com`". It asks one of those, which is authoritative and finally returns the address. The resolver hands the address to the stub and keeps a copy for the length of the TTL. The next person who asks within that time gets the answer immediately, with no upstream trip at all.

**TTL.** Every record has a time-to-live in seconds, and caches may reuse it until it expires. Low TTLs allow fast failover but cost more queries. High TTLs reduce load but delay changes. To plan a change, lower the TTL *before* you make it, at least one old-TTL interval earlier. The reason is that caches around the world are still holding the old answer for up to the old TTL, so you must give them time to forget.

**Negative caching.** NXDOMAIN and NODATA answers are cached for the negative TTL, which is the `minimum` field of the SOA record, as defined in RFC 2308. In other words, "that name does not exist" is remembered too. A name queried before it was created can keep failing for minutes after you create it.

**Transport.** DNS uses UDP port 53 by default, because most questions and answers are tiny. It switches to TCP port 53 for large answers, which the `TC` (truncation) bit signals, for zone transfers, and for the DoT and DoH variants. **EDNS(0)** advertises larger UDP payloads, commonly 1232 bytes, to avoid fragmentation, and it carries DNSSEC flags. Firewalls that block TCP/53 or fragments break big answers, such as DNSSEC responses and long TXT records.

**Response codes.** `NOERROR` means the query succeeded, with or without data. `NXDOMAIN` means the name does not exist. `SERVFAIL` means the resolver could not get an answer, for example because of an upstream timeout, a DNSSEC failure or a lame delegation. `REFUSED` means the server refused for policy reasons. `FORMERR` is the last code in this set.

**Anycast and latency.** Public resolvers and root servers are anycast, so the nearest instance answers. Your latency to your own resolver, usually the cloud-provided resolver at 169.254.169.254 or the VPC resolver, dominates the DNS cost your users see. A resolver that is one millisecond away adds almost nothing, and one that is far away adds a delay to every uncached lookup.

Check the latency to your own resolver first, because it usually decides how fast DNS feels.

### 3. Resource records

![DNS records, dig and Linux name resolution](/img/linux-prelims/64b-dns-records-dig-resolv.jpg)

*Figure: Resource records, dig, and how a Linux host resolves names.*

Each record type answers a different question, so know which one you need before you edit a zone. If you think of the zone as a table of facts about names, each record type is one kind of fact. The table lists the types you will meet most often.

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

A minimal zone file shows how these records sit together. It is the written-down version of everything above. Notice the per-NIC names, such as `gpu01-ib`, which give the fabric interface its own name.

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

**Round-robin DNS** returns several A records for one name in rotating order, and clients usually try the first one. It is like a receptionist who gives out the three desk numbers in turn. It is a crude way to spread load, because it has no health checks, and it keeps sending people to a desk that has closed. Production setups use health-checked records from cloud DNS routing policies, anycast or a load balancer instead. See chapter 2.20 for the load balancer option.

**Reverse DNS** maps an address back to a name, and it matters more than people expect. It is the question asked the other way round: "who lives at this address?" SSH and mail servers may do reverse lookups. MPI, Slurm, Kerberos and NFS sometimes require forward and reverse lookups to agree, which is called **forward-confirmed reverse DNS**. Logs are easier to read with names. Slow reverse lookups also cause slow logins, through the `UseDNS` setting in sshd, where `UseDNS no` turns it off. Reverse zones follow the octet-reversed form, such as `0.20.10.in-addr.arpa`. Delegation falls on prefix boundaries such as /8, /16 and /24. Smaller blocks need classless delegation, which is done with CNAME tricks.

The octet reversal looks odd until you see the reason. An address is most specific at its right end, but DNS names are most specific at their left end, so the octets are flipped to line the two up. The address `10.20.0.45` therefore becomes the name `45.0.20.10.in-addr.arpa.`, and the delegation can follow the same boundaries as the address blocks.

When you add a node, create its forward and reverse records together, because some services check that the two agree.

### 4. Tools: `dig` and friends

When a name misbehaves, start with these commands. Each one asks a different layer, so their answers can disagree, and the disagreement is itself the clue.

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

A `dig` answer has several parts, and it is worth learning to read them in order. The **header** shows the status, such as `status: NOERROR`, the flags `qr rd ra aa tc ad`, and the counts. Next come the **question** and the **answer**, which gives the name, the remaining TTL, class IN, the type and the data. The **authority** and **additional** sections follow, and the footer shows the query time, the server and the message size.

The flags tell you the most. `aa` means an authoritative answer. `ra` means recursion is available. `tc` means the answer was truncated, so retry over TCP. `ad` means the resolver validated the data with DNSSEC. If a repeated query is served from a cache, its TTL counts down. That makes the TTL a quick way to tell a cached answer from a fresh one. Ask twice, a few seconds apart. If the number has dropped, you were talking to a cache.

**There is an important distinction here.** `dig` and `nslookup` talk DNS straight to the server you name, or to the first server in `resolv.conf`. They skip `/etc/hosts`, nsswitch, the search path logic of libc and the NSS modules. `getent hosts`, `ping` and `curl` go through the C library, just as your application does. When `dig` works but the application fails, or the other way round, compare `dig` with `getent hosts`. Then check `nsswitch.conf`, the search domains, and which resolver the application uses, because Go, Java and musl-based images each have their own behaviour.

Run `getent hosts` on the failing machine before you blame the DNS server.

### 5. How a Linux host resolves names

When a name lookup hangs on one host and not another, the cause is often the local path rather than the server. Before a question ever leaves the machine, it passes through several local files and helpers. The diagram shows the path a `getaddrinfo()` call takes on a host.

Each file in this path has its own job, and the order matters.

`/etc/nsswitch.conf` sets the order of sources for `hosts:`. The sources include `files`, which means `/etc/hosts`, `dns`, `myhostname`, `resolve` for systemd-resolved, and `mdns4_minimal`, which is multicast DNS for `.local` names. Changing this file affects every libc-based program.

`/etc/hosts` holds static mappings, and on each line the first match wins. Use it for the loopback entry `127.0.0.1 localhost`, the host's own name and a few bootstrap entries. Do not use it as a cluster-wide database. Use DNS or configuration management instead. A classic Debian quirk makes it worse. The line `127.0.1.1 hostname` makes the host resolve its own name to loopback, which breaks MPI and Kerberos assumptions. Every other machine then hears "I am at 127.0.0.1", which is no address at all from their point of view.

`/etc/resolv.conf` holds `nameserver` lines, of which up to 3 are used. It also holds `search` domains for unqualified names, the `domain` line, and `options` such as `ndots:N`, `timeout:`, `attempts:`, `rotate` and `edns0`. The file is often a symlink managed by systemd-resolved (`/run/systemd/resolve/stub-resolv.conf`), NetworkManager, `resolvconf` or cloud-init. Hand edits are overwritten, so configure the manager instead, through netplan `nameservers`, `nmcli` or `resolved.conf`.

systemd-resolved provides a local stub at 127.0.0.53, with a cache, per-interface DNS servers and routing domains. Routing domains give you **split DNS**: you can send `corp.example.com` to the VPN's resolver and everything else to the default. systemd-resolved also handles LLMNR and mDNS, and it supports DNSSEC and DoT. Inspect it with `resolvectl status/query/statistics/flush-caches`, and configure it in `/etc/systemd/resolved.conf`.

Search domains and `ndots` work together, and a worked example makes them easy. Suppose `search dc1.example.com example.com` and `ndots:1` are set, where `ndots:1` is the glibc default. The name `gpu01` is tried as `gpu01.dc1.example.com`, then as `gpu01.example.com`, and last as `gpu01.`. A name with at least `ndots` dots is tried as an absolute name *first*. A trailing dot, as in `gpu01.dc1.example.com.`, always means absolute and skips the search list. Every failed expansion costs a query and its latency.

Now compare that with the same machine looking up a name that already has a trailing dot. The resolver sees the dot, treats the name as complete and sends exactly one query, with no search list applied. That single character is why FQDNs with a trailing dot are the first fix for slow lookups in a busy cluster.

Timeouts can add the most delay, because a resolver that waits for a dead server does nothing useful while it waits. The glibc default is 5 s per attempt, with 2 attempts per nameserver. One dead resolver at the front of the list therefore stalls every lookup for 5 to 10 s. You can mitigate this with `options timeout:1 attempts:2 rotate`, or with a local caching resolver such as systemd-resolved, dnsmasq or unbound, which fails over quickly.

Caching depends on the program, and that surprises people who assume DNS is always cached the same way. glibc does **not** cache, unless `nscd` or systemd-resolved does it for it. Long-running programs may cache on their own. The JVM caches positive lookups per `networkaddress.cache.ttl`, and forever by default under a security manager. Go caches nothing and resolves on each call. nginx resolves upstream names **only at startup**, unless you use a variable plus a `resolver`. Know your application's behaviour before you rely on DNS failover.

#### Hostnames

The system hostname lives in `/etc/hostname`, and `hostnamectl set-hostname` sets it. The FQDN should resolve, which `hostname -f` shows, to the host's primary address. Cloud images on GCP set names through DHCP, the metadata server and an internal DNS zone, `<instance>.<zone>.c.<project>.internal`. Give clusters predictable names such as `gpu-rack03-node07`. Slurm node definitions, MPI hostfiles, monitoring labels and certificates all depend on those names, so a naming scheme chosen carelessly on day one is expensive to change later.

Check the order in `nsswitch.conf` first, because it decides which source answers every lookup on the host.

#### Following one lookup, step by step

DNS is an application-layer service, and it runs entirely in user space. It sits a little outside the internet and physical-layer story. Still, a connection is nearly useless without it. Nobody publishes raw IP addresses for websites and mail servers, because addresses change and numbers are hard to remember.

Most programs never talk to DNS directly. They ask a shared library to look up a name. The simplified path looks like this:

1. The application calls a library function to get the IP address for a hostname. It does not need to know how the lookup works, so the details can change without breaking it.
2. The library follows the rules in `/etc/nsswitch.conf`. Those rules usually say to check `/etc/hosts` before anything else.
3. If the library chooses DNS, it reads a configuration file to find a name server, given as an IP address.
4. It sends a DNS request over the network to that server.
5. The server replies with the address, and the library returns it to the application.

Real systems add helpers to speed things up. The simple path is still the right model to learn, because every helper is a shortcut on that same road. When names resolve slowly or wrongly, start at `/etc/nsswitch.conf` and trace downward.

#### The hosts file and its limits

On most systems, `/etc/hosts` can override a lookup. A small one looks like this:

```
127.0.0.1 localhost
10.23.2.3 atlantic.aem7.net atlantic
10.23.2.4 pacific.aem7.net pacific
::1 localhost ip6-localhost
```

You will nearly always see the localhost entries. The other lines show a simple way to add hosts on a small local subnet. Keep the file short. If a host has a DNS entry, it does not belong here. The file is also useful early in boot, before the network is up. In the past, one central hosts file was copied to every machine. As the internet grew, that approach fell apart, because no one could keep thousands of copies current.

#### Caching daemons and the resolv.conf file

The traditional `/etc/resolv.conf` has two problems. The local machine does not cache replies, so repeated lookups hit the name server every time. The file is also inflexible for local names. A typical file looks like this:

```
search mydomain.example.com example.com
nameserver 10.32.45.23
nameserver 10.3.2.3
```

The `search` line tells the resolver which suffixes to try for a short name. With that line, `myserver` is tried as `myserver.mydomain.example.com`, then as `myserver.example.com`.

Many systems run a caching daemon between programs and the name server. The most common is systemd-resolved. You may also see dnsmasq, nscd or BIND set up as a cache. A clue is `127.0.0.53` or `127.0.0.1` in `/etc/resolv.conf`. With systemd-resolved, `/etc/resolv.conf` is often a link to a generated file under `/run`.

Zero-configuration name systems fill the local-name gap. Multicast DNS (mDNS) and Link-Local Multicast Name Resolution (LLMNR) broadcast a request for a name. If the target host exists, it replies with its address. These protocols can also share information about services.

Check the current settings with `resolvectl status`. It lists global settings, then one block per interface. Older systems call the tool `systemd-resolve`. To change settings, edit `/etc/systemd/resolved.conf`, and read the resolved.conf(5) manual page first. DNS is a large topic, so plan to study it further.

### 6. DNS in Kubernetes and containers

![DNS in Kubernetes, diagnosis and the 5-second delay case](/img/linux-prelims/64c-dns-k8s-diagnose.jpg)

*Figure: CoreDNS and ndots, DNS diagnosis, and the random 5-second delay case study.*

When a pod resolves names slowly, look at its resolver settings first. A pod is just a process in its own small network world, and its resolver settings are different from the node's. Inside a pod, the kubelet generates `/etc/resolv.conf`:

```text
search my-ns.svc.cluster.local svc.cluster.local cluster.local dc1.example.com
nameserver 10.96.0.10
options ndots:5
```

The nameserver is the **CoreDNS** service, called `kube-dns`. It resolves `<service>.<namespace>.svc.cluster.local` to ClusterIPs. For **headless** services, which StatefulSets and distributed training frameworks use, it returns pod IPs instead, such as `worker-0.trainer.ns.svc.cluster.local`. It forwards everything else to the node's upstream resolvers.

**`ndots:5`** means any name with fewer than five dots is first tried through every search domain. Take a lookup for `api.example.com`, which has 2 dots. It produces `api.example.com.my-ns.svc.cluster.local`, then `...svc.cluster.local`, then `...cluster.local`, then `...dc1.example.com`. Each of those returns NXDOMAIN, and they all come before the real query. That is 5 queries for each of `A` and `AAAA`. Imagine a receptionist who tries four wrong extensions before dialling the right one, and does it for every call. The extra load overloads CoreDNS and adds latency. Conntrack and UDP races can also cause the infamous 5-second delays on older kernels.

There are several fixes you can make, and you can combine them. Use FQDNs with a trailing dot in hot paths. Set `dnsConfig.options: ndots: 1` or `2` on each pod. Deploy NodeLocal DNSCache, a per-node cache on a link-local IP that avoids conntrack and cross-node hops. Scale CoreDNS with an autoscaler or more replicas, and tune its `cache` and `forward` plugins.

To debug, you can begin by reading the pod's resolver file with `kubectl exec pod -- cat /etc/resolv.conf`. Next, start a helper pod with `kubectl run -it --rm dnsutils --image=registry.k8s.io/e2e-test-images/jessie-dnsutils -- sh`, and run `dig` or `nslookup` inside it. Read the CoreDNS logs with `kubectl logs -n kube-system -l k8s-app=kube-dns`. Check the `Corefile` with `kubectl -n kube-system get cm coredns -o yaml`. Its metrics show the load: `coredns_dns_requests_total`, `coredns_dns_responses_total{rcode}` and the latency histograms. Also confirm that the nodes' own resolvers work.

Docker and Podman containers copy or proxy the host's resolvers. Custom networks have an embedded DNS at 127.0.0.11, which resolves container names.

Alpine and musl have historically handled search lists and TCP fallback differently from glibc. Their `ndots` and parallel behaviour has also differed. Behaviour changes by image and version, so run your DNS tests inside the same image the pod uses.

### 10. Diagnosing DNS problems

A name that will not resolve can fail at any layer, so the way to stay calm is to test one layer at a time. The flowchart sorts the symptoms, and the routine below tests each layer in turn.

Work through the routine in order.

1. Compare `getent hosts NAME`, `dig NAME` and `resolvectl query NAME`. Do they agree?
2. Run `dig +trace NAME` to test the authoritative chain without the caches. Then run `dig @auth-ns NAME` against each authoritative server. Inconsistent answers mean a broken secondary, so compare the SOA serials.
3. Check EDNS size issues with `dig +tcp`, with `+bufsize=512` against `1232`, and with `+ignore`. Confirm that the firewall allows UDP and TCP 53, and fragments.
4. Measure latency with `dig +stats` and `resolvectl statistics`, then repeat the query to see the cache effect. `tcpdump -ni any port 53` shows retries, timeouts and search-domain expansion.
5. In Kubernetes, check the pod `resolv.conf`, the CoreDNS logs and metrics, NodeLocal DNSCache, and `ndots`.
6. Check the time-related causes: expired DNSSEC signatures, TTLs that have not yet expired, and negative caching. Use `rndc flush`, `resolvectl flush-caches` or `unbound-control flush` only after you know the cause.

Start with step 1 every time, because it tells you which layer to test next.

### 11. Case study: "random 5-second delays" in a GPU inference cluster

An inference service in a GPU cluster calls `https://models.internal.example.com` from its pods. Now and then, a call stalls for exactly 5 s. Nothing is broken, and nothing logs an error, which is what makes it so annoying. A `tcpdump` on the node showed two UDP queries, `A` and `AAAA`, sent from the same source port within microseconds. The AAAA query was lost in the node's conntrack. The cause was a race on parallel same-5-tuple UDP flows through NAT, a known kernel behaviour that newer kernels fix. The stub then retried after its default 5 s timeout.

Several fixes address this. As a short-term fix, add `dnsConfig.options: [{name: single-request-reopen}]`, or use `use-vc`. NodeLocal DNSCache bypasses conntrack for DNS. A kernel upgrade also helps. Reduce `ndots`, and add a dashboard on CoreDNS latency and the node's `nf_conntrack` insert-failed counters. If you see the same stall, check those counters first.

The lesson is that DNS problems often show up as delays of exactly one fixed number of seconds. That number is a resolver timeout, here 5 s from glibc, multiplied by retries. Match the number to a timer, and you will find the layer that caused it.

### 13. Common mistakes

These mistakes come up again and again, so check for them before you blame the server. Many of them come from looking at only one layer of the lookup path.

Testing only with `dig` bypasses `/etc/hosts`, nsswitch and the search path, so a clean `dig` does not prove that DNS is fine. Editing a managed `/etc/resolv.conf` by hand is another trap, and running two managers that fight over the file is worse.

A dead first nameserver adds multi-second delays to every lookup. Too many search domains, and ignoring `ndots` in Kubernetes, add more queries on top of that.

Forgetting negative caching and long TTLs can make a change look broken. Not lowering the TTL before a migration causes the same trouble. Forgetting to increment the SOA serial means secondaries never update.

A CNAME at the apex, or alongside other records, is illegal. Trailing-dot mistakes are also common. A name like `ns1.example.com` without the dot becomes `ns1.example.com.example.com.`.

Blocking TCP/53 or fragments causes intermittent failures for big answers, and so do MTU and EDNS size issues. Missing reverse records for nodes cause trouble too, and so do hostnames that resolve to loopback or to the wrong NIC.

Application caches, such as the JVM or nginx upstreams, can make DNS failover ineffective. Running an open recursive resolver on the Internet is a mistake of its own.

Before you call a record change finished, confirm that the SOA serial moved and that the secondaries picked it up.

### 14. Interview angles

If you are preparing for an interview, these questions test whether you can follow a lookup from the stub resolver to the authoritative server. Tell the story out loud, one server at a time, and name the cache at each step.

- "What happens when you type a URL in the browser? Focus on DNS." Cover the stub, the recursive resolver, the root, TLD and authoritative servers, caching and TTL.
- "Difference between recursive and authoritative servers? Between a zone and a domain?"
- "Why can't you put a CNAME at the zone apex?" The SOA and NS records must coexist with it, and a CNAME excludes other records. ALIAS or ANAME can replace it.
- "A Kubernetes pod resolves slowly. What are the usual causes?" Think about `ndots`, CoreDNS load, the conntrack race and NodeLocal DNSCache.
- "`dig` works, but `curl` fails by name. Why?" Look at nsswitch, the hosts file, the search path, IPv6 and proxy settings.
- "How do you migrate a service to a new IP with minimal downtime?" Lower the TTL ahead of time, switch the IP, wait, then restore the TTL.
- "What does `SERVFAIL` mean? How do you find the cause?" Use `dig +trace`, check DNSSEC, and look for a lame delegation.
- "Explain DNSSEC in two minutes."
- "How would you design DNS for a 1,000-GPU cluster with several networks per node?"

### Checkpoint questions (20)

<details>
<summary>1. What is the difference between a DNS domain and a DNS zone, and what is a Fully Qualified Domain Name (`FQDN`)?</summary>

A **domain** is any complete subtree of the DNS namespace, such as everything under `example.com`. A **zone** is a specific administrative slice of that tree, hosted on a set of authoritative nameservers. For example, `dc1.example.com` can be delegated into its own zone. When you write an **FQDN**, it ends with a trailing dot, as in `gpu01.dc1.example.com.`. That dot marks the name as absolute, starting from the DNS root (`.`), so resolvers do not append `search` suffixes.
</details>

<details>
<summary>2. What are `NS` delegation records and \"glue\" records, and why are glue records necessary?</summary>

A parent zone, such as `.com`, delegates a child zone, such as `example.com.`, by publishing `NS` records. Those records point to the child's authoritative nameservers, such as `ns1.example.com.`. Suppose that nameserver's own name sits inside the zone it serves. This is called *in-bailiwick*. The resolver would then face a circular dependency, because it needs the address of `ns1.example.com.` before it can ask for `example.com.`. Glue records solve this. They are the `A` and `AAAA` addresses for `ns1.example.com.`, and the parent returns them directly in the Additional section of the referral.
</details>

<details>
<summary>3. Contrast a Stub Resolver, a Recursive Resolver, and an Authoritative Nameserver.</summary>

- **Stub resolver**: the lightweight client library in each OS, such as glibc `getaddrinfo()` or `systemd-resolved` at `127.0.0.53`. It forwards recursive queries, with the `RD` bit set, to a configured nameserver.
- **Recursive (caching) resolver**: the workhorse server, such as Unbound, CoreDNS, BIND or the cloud VPC resolver. It walks the tree from root to TLD to authoritative server on the client's behalf, and it caches the answers for their `TTL`.
- **Authoritative nameserver**: holds the ground-truth zone records. It answers for its zones with the `aa` (*Authoritative Answer*) flag set.
</details>

<details>
<summary>4. How do positive `TTL` caching and negative caching (`RFC 2308`) work, and how do you migrate a service IP cleanly?</summary>

Every resource record has a **TTL**, in seconds, that tells recursive resolvers how long they may serve it from cache. With **negative caching** under RFC 2308, `NXDOMAIN` (the name does not exist) and `NODATA` responses are cached too. They are cached for the zone's `SOA` negative TTL, which is its `minimum` field. So if you query a hostname before you create its record, the failure can stay cached for minutes. To migrate an IP, lower the record's TTL first, for example from `3600 s` to `60 s`. Do this at least one full old TTL, `3600 s`, in advance. Then switch the IP, verify it, and raise the TTL back.
</details>

<details>
<summary>5. Why does DNS use both UDP port 53 and TCP port 53, and what does `EDNS(0)` (`1232` bytes) do?</summary>

Standard DNS queries use **UDP port 53**, because you get one round trip with low overhead. Classic DNS capped UDP responses at `512` bytes. **EDNS(0)**, defined in RFC 6891, lets the client advertise a larger UDP buffer. The usual choice is `1232` bytes, which keeps the packet safely below IPv6 and tunnel fragmentation limits. EDNS(0) also carries DNSSEC flags. When a response still exceeds the UDP limit, the server sets the **`TC` (*Truncated*) flag**. The client then retries over **TCP port 53**, which zone transfers with `AXFR` and `IXFR` also use. Blocking TCP/53 in a firewall breaks large TXT, SRV and DNSSEC responses.
</details>

<details>
<summary>6. Match the DNS response codes `NOERROR`, `NXDOMAIN`, `SERVFAIL`, and `REFUSED` to their meanings.</summary>

- **`NOERROR`**: the query succeeded. Either the Answer section holds matching records, or it has zero answers. Zero answers is NODATA, which means the name exists but has no records of that type.
- **`NXDOMAIN`**: the queried name does not exist in the zone.
- **`SERVFAIL`**: the recursive resolver could not get a valid answer. The causes are that all authoritative servers timed out, a lame delegation, or a failed DNSSEC signature check.
- **`REFUSED`**: the server refused for policy reasons. For example, a non-recursive authoritative server gets a query for an outside domain, or an unauthorized `AXFR` request.
</details>

<details>
<summary>7. Why is a `CNAME` record forbidden at the zone apex (`@`), and how do cloud DNS providers work around it?</summary>

A **`CNAME` record cannot share its owner name with any other record type**, except DNSSEC `RRSIG` and `NSEC` records (RFC 1034 and RFC 2181). The zone apex, `example.com.`, must hold `SOA` and `NS` records. A CNAME at `@` is therefore illegal, and it breaks delegation and mail. Cloud providers work around this with synthetic records, which are called **`ALIAS`**, **`ANAME`** or CNAME flattening. Standardized **`SVCB` / `HTTPS`** records also work, because they resolve the target's `A` and `AAAA` addresses at the authoritative server.
</details>

<details>
<summary>8. Explain the fields of an `SOA` record and an `SRV` record (`_slurmctld._tcp IN SRV 0 0 6817 slurm-ctl`).</summary>

An **`SOA`** (*Start of Authority*) record holds the primary master NS, the admin email with `@` written as `.`, the serial number, and the refresh, retry and expire timers. It also holds the negative-caching TTL. The serial, such as `2026102301`, **must go up on every edit**. Secondaries compare it to decide whether to fetch the zone with `AXFR` or `IXFR`. An **`SRV`** record has the form `_service._proto.name`, and it holds `priority`, `weight`, the **`port` (`6817`)** and the **`target` hostname (`slurm-ctl`)**. Clients such as Slurm or `etcd` use it to find both the host and the port through DNS.
</details>

<details>
<summary>9. How is IPv4 and IPv6 Reverse DNS structured (`in-addr.arpa` and `ip6.arpa`), and why does missing Reverse DNS cause slow SSH or job startup?</summary>

Reverse DNS maps an IP address back to a canonical hostname, using **`PTR`** records. For IPv4, the records sit under the octet-reversed **`in-addr.arpa`** tree. So `10.20.0.45` becomes **`45.0.20.10.in-addr.arpa.`**. For IPv6, the tree is **`ip6.arpa`**, with nibbles reversed. Services that do reverse or forward-confirmed reverse lookups on incoming connections stall when the reverse zones are missing. Examples are `sshd` with `UseDNS yes`, NFS hostname exports, Kerberos, and Slurm or MPI. Each one waits 5 to 10 seconds for PTR queries to time out.
</details>

<details>
<summary>10. Why can `dig www.example.com` succeed while `curl https://www.example.com/` or `ping` fails to resolve on the same Linux machine?</summary>

`dig`, `nslookup` and `host` speak the DNS protocol directly to the nameserver in `/etc/resolv.conf`. That bypasses the C library (`getaddrinfo`) completely. It also skips `/etc/nsswitch.conf`, `/etc/hosts`, systemd-resolved's D-Bus APIs, and the `search` and `ndots` rules. To test what an application really sees, use `getent hosts <name>` or `getent ahosts <name>`.
</details>

<details>
<summary>11. Trace how `/etc/nsswitch.conf`, `/etc/hosts`, `/etc/resolv.conf`, and `systemd-resolved` (`127.0.0.53`) work together on Ubuntu/RHEL.</summary>

When an application calls `getaddrinfo()`, glibc reads the `hosts:` line in `/etc/nsswitch.conf`, which might read `files mdns4_minimal [NOTFOUND=return] resolve [UNAVAIL=return] dns`. It checks `/etc/hosts` first, through `files`. Then it queries **systemd-resolved**. It can do this through the NSS `resolve` module, or through the local stub at `127.0.0.53` named in `/etc/resolv.conf`. systemd-resolved checks its cache, then sends the query to the right upstream DNS server for each interface. That routing is called **split DNS**.
</details>

<details>
<summary>12. How do `search` domains and `ndots` in `/etc/resolv.conf` interact, and what happens if the first `nameserver` in `/etc/resolv.conf` is dead?</summary>

The stub resolver checks `ndots` against the name it was given. If a name without a trailing dot has fewer than `ndots` dots, the resolver appends each `search` domain before it tries the bare name. If the name has `ndots` dots or more, it tries the bare name first. glibc's default timeout is `5` seconds per attempt, which is `options timeout:5 attempts:2`. So a dead first `nameserver` adds a `5` to `10` second delay to every uncached lookup, until the resolver fails over to the second `nameserver`. You can reduce that with `options timeout:1 attempts:2 rotate`, or with a local caching stub.
</details>

<details>
<summary>13. How do `glibc`, the JVM, Go, and `nginx` differ in how they cache DNS lookups in user space?</summary>

- **`glibc`** does no caching inside the process. Each time you call `getaddrinfo()`, it asks the OS stub or the files.
- **JVM (Java)** caches positive lookups per `networkaddress.cache.ttl`. Historically, it cached forever under a SecurityManager when that was not configured.
- **Go** resolves on every connection attempt, with no internal cache.
- **Open-source `nginx`** resolves upstream names in `proxy_pass http://backend;` only once, at startup or reload. The exception is a `resolver` directive used with a variable.
</details>

<details>
<summary>14. Why does Kubernetes default Pod `/etc/resolv.conf` to `ndots:5`, and how does that overload CoreDNS?</summary>

Kubernetes sets `ndots:5` so that multi-segment in-cluster names, such as `svc.namespace` or `pod.svc.namespace.svc`, match the pod's search list, `<ns>.svc.cluster.local svc.cluster.local cluster.local`. Those names have 1 to 3 dots, which is fewer than 5. The side effect hits external names. When you query a name like `s3.us-west-2.amazonaws.com`, it has 3 dots, so it gets 4 search-domain expansions. Each expansion is queried for `A` and `AAAA`, which makes 8 NXDOMAIN queries to CoreDNS before the real query goes out.
</details>

<details>
<summary>15. What is a Kubernetes Headless Service (`clusterIP: None`), and how do distributed PyTorch / StatefulSet jobs use it?</summary>

A normal Kubernetes `Service` gets one virtual `ClusterIP` and load-balances connections across pods. A **Headless Service**, with `clusterIP: None`, gets no virtual IP. CoreDNS returns each pod IP directly, and it creates a predictable `A` and `AAAA` record for each pod. The record name is **`<pod-name>.<service-name>.<namespace>.svc.cluster.local`**, such as `worker-0.pytorch-job.train.svc.cluster.local`. `torchrun` and MPI use these names for rank-0 rendezvous and peer discovery.
</details>

<details>
<summary>16. Explain the Linux conntrack UDP race that caused \"random 5-second DNS delays\" in Kubernetes Pods and how `NodeLocal DNSCache` fixes it.</summary>

A Pod sent parallel `A` and `AAAA` UDP queries from the same socket, which means the same 5-tuple. Both went to the `kube-dns` Service ClusterIP, `10.96.0.10`, at the exact same microsecond. The two packets raced in the `nf_conntrack` DNAT table. The losing packet was dropped, so the stub resolver waited `5.0` seconds before it retried. **NodeLocal DNSCache** runs a caching agent on every node. The agent is bound to a link-local IP and uses `NOTRACK` iptables rules. Cache hits are served locally in sub-millisecond time. The agent bypasses `conntrack` and DNAT, and it upgrades upstream misses to TCP.
</details>

<details>
<summary>17. Why is Debian/Ubuntu's `/etc/hosts` entry `127.0.1.1 <hostname>` a trap on HPC and GPU clusters?</summary>

When a node resolves its own hostname to `127.0.1.1`, the loopback address, instead of its real cluster or fabric IP, the trouble starts. Distributed launchers such as Slurm, OpenMPI, NCCL, Ray and Gloo advertise `127.0.1.1` to peer nodes. Those peers then try to connect to themselves on loopback and fail. You should map the node's hostname to its real management IP, and give each network an explicit hostname, such as `gpu01-mgmt` and `gpu01-ib0`.
</details>

<details>
<summary>18. How does `DNSSEC` verify record authenticity (`DNSKEY`, `RRSIG`, `DS`, `ad` flag), and why does a broken DNSSEC config return `SERVFAIL`?</summary>

In DNSSEC, each zone signs its RRsets with a private key. The signature is published in an **`RRSIG`** record, and the public key is in a **`DNSKEY`** record. The parent zone publishes a hash of the child's key in a **`DS` (*Delegation Signer*)** record, which chains trust up to the root (`.`). When the chain checks out, a validating resolver sets the **`ad` (*Authenticated Data*)** flag. If a signature has expired or was tampered with, the resolver refuses to return the data and returns **`SERVFAIL`**. To debug, you can bypass validation with **`dig +cd`** (*Checking Disabled*).
</details>

<details>
<summary>19. Compare `DNSSEC` with `DoT` (*DNS over TLS*) and `DoH` (*DNS over HTTPS*).</summary>

**`DNSSEC`** gives origin authentication and data integrity. It proves that records were not forged, but it does not encrypt queries, so anyone on the wire can read the name you asked for. **`DoT`** (`TCP port 853`) and **`DoH`** (`HTTPS port 443`, `RFC 8484`) encrypt the channel between the stub resolver and the recursive resolver. That protects against on-path eavesdroppers. Neither one proves by itself that the upstream zone data was signed, unless you combine it with DNSSEC.
</details>

<details>
<summary>20. How do you verify whether all authoritative nameservers for a zone are synchronized?</summary>

First list the zone's authoritative nameservers with `dig +short example.com NS`. Then query the **`SOA` record** straight from each one, with `dig +norecurse @ns1.example.com example.com SOA` and `dig +norecurse @ns2.example.com example.com SOA`. If their **SOA serial numbers** match, the servers are in sync.
</details>

## 2.9 DHCP, NAT and PAT

### 1. DHCP: automatic configuration

![DHCP, NAT types and NAT/PAT on Linux](/img/linux-prelims/65a-dhcp-nat.jpg)

*Figure: DHCP DORA and leases, why NAT exists, NAT types, and NAT on Linux.*

Picture a new GPU node with no address, no gateway and no DNS server. It cannot call anyone, because it does not even know who is on the line. Something has to hand it those settings, or it cannot talk to anyone. That job belongs to the Dynamic Host Configuration Protocol (RFC 2131 for IPv4). DHCP gives a host what it needs to join a network: an IP address and mask, a default gateway, DNS servers, a search domain, NTP servers, a lease time, and vendor options such as the PXE boot file, the MTU or classless static routes.

Without DHCP, an administrator configures each host by hand, which is like writing a name badge for every visitor in a hotel lobby. With DHCP, hosts are configured from one place. Addresses are leased, which means they are handed out for a fixed time and reused after they expire. It works like a coat check ticket that is valid for an evening.

#### DORA

The exchange between client and server has four messages, remembered as DORA: Discover, Offer, Request and Acknowledge. Read the diagram from top to bottom, because the first two messages are broadcasts. The client has no address yet and does not know where the server is. So it shouts to the whole network, "is there a DHCP server here?", and any server that hears it can answer.

The messages travel over UDP. If you capture this traffic, you will see these ports on every packet. The client uses port 68 and the server uses port 67. The client identifies itself by its MAC address (chaddr), and it can also send a client identifier (option 61). A server that sees the same client ID again can give it the same address, which is how a static reservation works.

Walk through it as a short conversation. The new node says "I need an address" to everyone. A server answers "you can have this one, for this long". The node replies "yes, I will take that one", again to everyone, so that any other server whose offer was ignored knows to withdraw it. The server then confirms "it is yours". Only after that last message does the node configure the address on its interface and start using it.

The REQUEST is broadcast so that every other server that made an offer learns that the client chose a different one. After the ACK, the client may run an ARP probe to check that the address is unused. If it finds a conflict, it sends a decline. In effect, the client checks that nobody is already sitting in the seat it was just given.

When you troubleshoot a lease, start with the timers, because they control renewal. T1 is the renewal point, at 50 percent of the lease. T2 is the rebind point, at 87.5 percent. Take a 12-hour lease from the dnsmasq example later in this section. The client tries to renew 6 hours in, quietly asking the same server to extend the lease. If the server never answers, rebinding starts at 10.5 hours, and now the client asks any server it can reach. When the lease runs out, the client has to stop using the address and start over. A long job on a node with a short lease and an unreachable DHCP server is a failure waiting to happen. For servers, use long leases or static addressing.

Two less common messages matter too. INFORM asks for options only, which suits a host that already has a static address and just wants the DNS settings. A NAK tells a client that the address it requested is not valid here, usually because it moved networks, so the client must restart.

#### Relays, scopes and options

A broadcast does not cross routers, since routers exist to keep broadcasts local. That is why a central DHCP server cannot hear a request from a rack VLAN by default. A DHCP relay agent fixes this. It runs on the switch or router, listens for the broadcast, and forwards it on. You will see it configured with `ip helper-address` on a switch SVI or router interface, with `dhcrelay`, or with `dnsmasq --dhcp-relay`.

The relay adds its interface address to the `giaddr` field and unicasts the request to the central DHCP server. The server reads `giaddr` to pick the scope, meaning the subnet pool, for the answer. It is like a receptionist who notes which office a request came from and picks the right box of keys. Option 82 (relay agent information) can carry a circuit ID or remote ID that identifies the switch port. That lets data centres assign addresses based on the port a server is plugged into.

The table below lists the options a DHCP server commonly sends. Look for options 66 and 67 when you troubleshoot PXE, because they carry the boot server and the boot file.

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

On a Linux host, several DHCP clients can do the work, so the first step is to find out which one is in charge. They are `dhclient` (legacy), `systemd-networkd` (built in), NetworkManager (`internal` or `dhclient`), `dhcpcd`, and cloud-init with netplan. To see what a host received, check `ip addr` (look for `dynamic` and `valid_lft`), `networkctl status eth0`, `nmcli device show eth0`, and the lease files, such as `/var/lib/dhcp/dhclient.leases` or `/run/systemd/netif/leases/`. The logs from `journalctl -u systemd-networkd` show what the client did.

To force a renewal, run `sudo networkctl renew eth0`, `sudo dhclient -r eth0 && sudo dhclient eth0`, or `nmcli device reapply eth0`.

On the server side, you have several choices. ISC dhcpd is end-of-life but still widely deployed. ISC Kea is the modern option, with JSON configuration, a REST API, HA hooks and database backends. dnsmasq is a small DHCP, DNS and TFTP server that suits labs and appliances. Cloud-provided DHCP (VPC metadata services) and the built-in DHCP in routers and BMCs are the other options.

A small dnsmasq file is enough for a provisioning VLAN. It hands out addresses, pins one node to a fixed address, and points UEFI clients at iPXE. Read it as a short list of promises the server makes.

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

The `dhcp-match` line picks out UEFI x86-64 clients, and only those clients receive `ipxe.efi`. The Kea fragment below does the same job with a JSON structure.

```json
// Kea DHCPv4 fragment: subnet with pool and a reservation
{ "subnet4": [{ "subnet": "10.50.0.0/24",
   "pools": [{ "pool": "10.50.0.100 - 10.50.0.200" }],
   "option-data": [{ "name": "routers", "data": "10.50.0.1" }],
   "reservations": [{ "hw-address": "aa:bb:cc:dd:ee:01", "ip-address": "10.50.0.11", "hostname": "gpu01" }] }] }
```

#### Hardening and diagnostics

On switches, turn on DHCP snooping and dynamic ARP inspection, and restrict which ports may answer as DHCP servers. Snooping teaches the switch which ports are allowed to speak as servers. Reserve infrastructure addresses by MAC or client ID instead of leaving them in the pool. Keep pools separate from static ranges, because a static address inside the pool can produce duplicate IPs.

To capture DHCP traffic, run `sudo tcpdump -ni eno2 -vvv 'port 67 or port 68'` and read the options. The tools `dhcping` and `nmap --script broadcast-dhcp-discover` can probe servers, but only on networks you are authorised to test. On the server, check the lease database and logs, and watch pool utilisation so you can alert before the pool runs out.

Several symptoms point to specific causes, so each one is worth memorising as a clue. A node that gets a 169.254.x.x address has fallen back to link-local, which means no DHCP reply arrived. Check the VLAN, the relay, the server and the pool. A wrong gateway points to a rogue server. Duplicate IPs mean a static address sits inside the pool. A PXE boot that hangs at "TFTP" suggests a firewall or MTU problem, and a PXE loop suggests a boot order or UEFI/BIOS mismatch.

Decide on lease lengths and pool sizes before you add the next rack, not after a node stops booting.

### 2. Private addressing and why NAT exists

Picture a site with far more devices than public addresses, like an office building with one street number and hundreds of desks. IPv4 has only 32 bits of address space, which is not enough for every device to have a unique public address. To cope, RFC 1918 reserved private blocks that are not routed on the public Internet: `10.0.0.0/8`, `172.16.0.0/12` and `192.168.0.0/16`.

Two more ranges matter here. `100.64.0.0/10` is the carrier-grade NAT shared space from RFC 6598. `169.254.0.0/16` is the link-local range.

Many networks reuse the same private ranges, so a private address means nothing outside its own network. A Network Address Translator at the boundary therefore rewrites addresses and ports in packets. That lets private hosts reach public ones through one or a few public addresses. It is the building's reception desk, which makes calls on everyone's behalf and routes the answers back to the right desk.

NAT also became an accidental security boundary, because inbound connections are not forwarded without an explicit mapping. It is not a firewall, though, and by itself it gives no real security. A closed door is not the same as a lock.

### 3. Types of NAT

NAT comes in several forms, and each one rewrites a different part of the packet. When you choose a type, ask which side of the connection needs the address, and whether many hosts must share it. The table lists each type with its typical use.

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

PAT is the type you will meet most often, because it lets many hosts share one address. If you see `MASQUERADE` in a rule, you are looking at PAT. The rest are narrower tools for specific jobs. The trick that makes sharing possible is the port number. Many hosts can use the same address because each connection gets its own port.

#### How PAT works

Follow one connection through the gateway in the diagram. The inside host sends from `10.0.0.5:51000`, and the gateway rewrites that source to its own outside address and a new port.

Say it in words as well. The inside host `10.0.0.5` opens a connection from port 51000. The gateway rewrites the source to its own outside address and picks a new port, 40001. It writes the pair in its table. When the reply comes back addressed to port 40001, the gateway looks it up, rewrites the destination back to `10.0.0.5` and port 51000, and passes it inside. The outside server never learns that the inside address exists.

The gateway keeps a translation table, which is its memory of who started what. On Linux, this is the conntrack table, which chapter 2.23 covers in detail. The table is keyed by the flow's 5-tuple. The first outbound packet creates an entry, and replies match that entry and are rewritten back. Entries expire on timers. A TCP connection in the established state lasts hours, a TCP connection after FIN lasts seconds, UDP lasts 30 to 120 s, and ICMP lasts 30 s. NAT also fixes up the IP and TCP/UDP checksums and the payloads of ICMP errors.

NAT has consequences you have to plan for, and each one has caught real teams by surprise. The first is that inbound connections are blocked. With PAT, outside hosts cannot start a connection to an inside host unless a DNAT or static mapping exists. Port forwarding, UPnP or NAT-PMP, and STUN or ICE hole punching for peer-to-peer traffic are the usual ways around this.

The second consequence is that NAT is stateful, so its state becomes a failure domain. If the memory is lost, the connections that depended on it are lost too. A gateway reboot drops every connection. HA pairs must sync their state, and asymmetric routing around a NAT breaks flows. The table also consumes memory, and it can fill up. When it does, Linux logs `nf_conntrack: table full, dropping packet`.

Port exhaustion is the quieter problem. Imagine a hotel switchboard that has only so many outside lines. One outside address has about 64k ports per destination 3-tuple. When many clients connect to the same destination, such as a package mirror, an API endpoint or an object store, they can use up the mapping space. Cloud NAT gateways document this problem. The fixes are to allocate more addresses or ports per VM, reuse connections, shorten TCP time-wait on the gateway, and spread traffic across destinations.

A rough count shows how it happens. If one outside address offers about 64,000 ports toward a single destination, then 64,000 simultaneous connections to that destination use every port, and the next connection has nothing to map to. Exercise 5 asks you to run exactly this arithmetic for a 500-node cluster pulling from one registry.

Some protocols carry IP addresses and ports inside their payload. Active FTP, SIP, H.323 and IRC DCC do this, and some RPC protocols do too. These need an application-level gateway (ALG) helper, or they fail. Modern protocols such as TLS and HTTP avoid the problem.

NAT also gets in the way of some end-to-end traffic. IPsec AH is incompatible with NAT. ESP needs NAT-T, which wraps it in UDP port 4500. Peer-to-peer traffic needs STUN, TURN or ICE. Logging gets harder too. Auditing requires matching the NAT mapping log back to the original address, as CGNAT logs require.

Fragmentation is another trap. Later fragments carry no ports, so they may not match an entry. Path MTU discovery is still needed, as chapter 2.7 explains.

With IPv6 there are enough addresses for end-to-end addressing again. Use a stateful firewall for policy instead of NAT.

Before you put a NAT gateway in front of a service, decide which inbound paths it needs and how many ports the destination will use.

### 4. NAT on Linux

On Linux, NAT is done by netfilter, and conntrack tracks each flow. Packets pass through hooks along the way, which are fixed points where rules can act. DNAT happens at PREROUTING, before routing. SNAT and masquerade happen at POSTROUTING, after routing. Only the first packet of a flow walks the NAT chains. Later packets are translated by the conntrack entry that the first packet created. Chapter 2.23 covers the full ruleset model. The essentials are below.

The block below sets up a gateway. Forwarding must be on first, as chapter 2.5 explains.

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

The last four lines show you what the gateway is doing. Use them to confirm that a rule works, rather than assuming it does.

Reading a conntrack entry takes some practice, so take it in two halves. Here is one: `tcp 6 431999 ESTABLISHED src=10.0.0.5 dst=198.51.100.7 sport=51000 dport=443 src=198.51.100.7 dst=203.0.113.9 sport=443 dport=40001 [ASSURED]`. The first tuple is the original direction, with the inside address. The second is the expected reply tuple, whose destination is the translated address and port. The difference between the two tuples shows the NAT mapping. Here the inside host `10.0.0.5` appears as `203.0.113.9` on port 40001 to the outside world.

Masquerade and SNAT do the same job in different ways, and the difference is how they find the address to write. `MASQUERADE` looks up the outgoing interface address for every new flow, and it flushes mappings when the interface goes down. That suits dynamic addresses from DHCP or PPP. `SNAT --to-source` uses a fixed address. It is slightly cheaper, and it does not drop conntrack entries on link flaps. Use it with static public IPs.

Hairpin NAT happens when an inside client reaches a DNAT-published inside server through the public address. It is like a colleague calling the company's public phone number to reach someone who sits in the next room. Trace the packet to see the problem. DNAT delivers it to the server with the client's inside source address. The server then replies directly to the client, bypassing the NAT. The client sees a reply from an unexpected address and drops it.

You have two fixes. The first is to SNAT, or masquerade, such traffic on the way, using `-s 10.0.0.0/24 -d 10.0.0.20 -j MASQUERADE`. The second is to use split DNS, so inside clients resolve the server's inside address. Split DNS is usually the better choice.

#### Container and Kubernetes NAT

Docker's default `bridge` network gives containers addresses from 172.17.0.0/16 on `docker0`. Containers are just processes in their own small networks, so Docker uses NAT to let them out. Outbound traffic is masqueraded with a `POSTROUTING ... MASQUERADE` rule. Published ports, such as `-p 8080:80`, add DNAT rules in a `DOCKER` chain. Docker also changes iptables itself, including the FORWARD policy. To inspect this, run `iptables -t nat -S` and `docker network inspect`.

Kubernetes Services of type ClusterIP, NodePort and LoadBalancer are built from DNAT rules that kube-proxy installs. In iptables mode, the chains are `KUBE-SERVICES`, `KUBE-SVC-*` and `KUBE-SEP-*`, and they balance load with probabilities. IPVS mode uses virtual servers with DNAT. Cilium offers an eBPF replacement for kube-proxy. Pod egress to the Internet is usually SNATed to the node address through masquerade, unless the CNI uses routable pod IPs. `externalTrafficPolicy: Local` preserves client IPs. NAT adds conntrack load, which matters at high connection rates. Inspect these rules with `iptables-save | grep KUBE-`, `ipvsadm -Ln` and `conntrack -L`.

Connections through kube-proxy depend on conntrack. That makes node conntrack tuning (`nf_conntrack_max`, hash size and timeouts) and UDP/DNS behaviour (chapter 2.8) part of running the cluster.

### 6. Troubleshooting

When an inside host cannot reach the Internet, work through the flowchart from the top. Each question rules out one layer, so you never have to guess which layer failed. The point is to replace theories with checks.

Counters tell you what the gateway actually did, which is often different from what the rules say it should do. Run `conntrack -S` to see the insert_failed, drop and early_drop counters, and `dmesg | grep conntrack` for kernel messages. `ss -s` gives a summary of sockets. `iptables -t nat -L -v -n` shows packet counters on each rule, and `nft list ruleset` shows counters too. Run `tcpdump -ni any host X` on both interfaces to compare what goes in and what comes out.

For inbound DNAT, ask three questions. Does the reply leave through the same gateway? Is the server's default gateway the NAT box? Is a conflicting firewall sitting in the FORWARD chain? Also check `sysctl net.ipv4.conf.*.rp_filter`.

Work through the flowchart in order, because each check depends on the one above it.

### 8. Common mistakes

The first group of mistakes you will meet is about DHCP. Two DHCP servers on one segment, or a lab router left on, cause trouble. So do pools that overlap static addresses. Short leases for servers and reliance on one DHCP instance are mistakes too. A routed VLAN without a relay (`helper-address`), or a relay that points at the wrong server, leaves clients with no answer. In each case the symptom is a machine that cannot get an address, and the cause is one step upstream.

Gateway mistakes come next. A masquerade rule with the wrong interface or source does nothing useful. Forgetting `ip_forward`, or the FORWARD allow for DNAT traffic, breaks forwarding. Treating NAT as a firewall is a mistake, and so is leaving the FORWARD policy at accept.

The last group is about capacity. Ignoring conntrack capacity and timeouts leads to port exhaustion on shared egress addresses. Overlapping private ranges cause trouble when sites or clusters connect. And NAT has no place inside an RDMA fabric.

Check each of these before you bring up a new gateway or subnet.

### 9. Interview angles

These questions ask you to follow a lease or a packet through the network. The hints in brackets show where a good answer starts. Tell each answer as a short story with a beginning and an end.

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

You can read DORA as Discover, Offer, Request and Acknowledge. It runs over UDP port `68` for the client and UDP port `67` for the server. Both DISCOVER and REQUEST go to the broadcast address (`255.255.255.255`). REQUEST is broadcast so that every server that made an offer sees which one the client accepted (Option `54`). Those servers can then return their unaccepted offered IPs to their pools right away.
</details>

<details>
<summary>2. What happens at DHCP lease timers `T1` (`50%`), `T2` (`87.5%`), and `100%` expiry, and why are short leases dangerous on compute nodes?</summary>

At T1, which is 50% of the lease, the client sends a unicast REQUEST straight to the original DHCP server to renew. If the server has not answered by T2, which is 87.5% of the lease, the client broadcasts a REQUEST to any reachable DHCP server to rebind. At 100% expiry, the client must remove its IP address and restart DORA. That kills active TCP, MPI and NCCL connections if the provisioning DHCP server was down during a maintenance window.
</details>

<details>
<summary>3. How does a DHCP Relay Agent (`ip helper-address` / `dhcrelay`) allow one central DHCP server to serve multiple routed rack subnets?</summary>

As you design a routed network, remember that broadcast DISCOVER packets (`255.255.255.255`) do not cross L3 routers. So the top-of-rack switch SVI or router runs a DHCP relay agent. It catches the broadcast on the rack VLAN and writes its own rack-interface IP into the `giaddr` (gateway IP address) field. It can also insert the switch-port circuit ID into Option `82`. Then it forwards the packet as a unicast to the central server, which reads `giaddr` to know which subnet pool to allocate from.
</details>

<details>
<summary>4. Match the key DHCPv4 option numbers (`1`, `3`, `6`, `12`, `15`/`119`, `26`, `42`, `51`, `60`, `66`/`67`, `82`, `93`, `121`) to their meanings.</summary>

Option `1` is the subnet mask, and option `3` is the default router. Option `6` gives the DNS servers, and option `12` the hostname. Options `15` and `119` carry the domain name and the domain search list. Option `26` sets the interface MTU, and option `42` the NTP servers. Option `51` is the lease time. Option `60` is the vendor class identifier, which for PXE is `PXEClient`. Options `66` and `67` carry the TFTP `next-server` and the boot `filename`. Option `82` is Relay Agent Information, which holds the switch-port circuit ID. Option `93` gives the client system architecture, where `7` means UEFI x86-64. Option `121` carries classless static routes.
</details>

<details>
<summary>5. Trace the 4-step PXE / iPXE network boot chain used to provision bare-metal GPU nodes.</summary>

First, the NIC's UEFI PXE ROM broadcasts a DHCP DISCOVER with Option `60` (`PXEClient`) and Option `93` (architecture `7`, UEFI x86-64). Second, the provisioning server (BCM, MAAS, Ironic, dnsmasq or Kea) replies with an address, plus `next-server` (Option `66`) and the boot `filename` (`ipxe.efi`, Option `67`), or a UEFI HTTP Boot URL. Third, the firmware downloads and runs `ipxe.efi` over TFTP (`UDP 69`) or HTTP, and that fetches the Linux kernel (`vmlinuz`), `initrd` and the installer or image profile over HTTP. Last, the booted installer writes the golden image to NVMe and reboots.
</details>

<details>
<summary>6. What is a rogue DHCP server, what symptom does it cause, and how does switch DHCP Snooping prevent it?</summary>

A rogue DHCP server is an unauthorised device, such as a misconfigured container, a VM or a lab router, that answers DISCOVER broadcasts on a VLAN. If it answers faster than the real server, nodes receive wrong IPs, gateways or DNS servers. DHCP Snooping on the switch marks server and downlink ports as untrusted, so it drops any OFFER or ACK coming from them. It allows DHCP server replies only on trusted uplink ports. It also records valid bindings of MAC, IP, VLAN and port for Dynamic ARP Inspection (`DAI`).
</details>

<details>
<summary>7. What does it mean when a host configures itself with a `169.254.x.x/16` IPv4 address?</summary>

`169.254.0.0/16` is the IPv4 link-local range, also called APIPA, defined in RFC 3927. A DHCP client sends DISCOVER and retries. If it still gets zero OFFER replies, it gives itself a `169.254.x.x` address. That points to one of four causes: a wrong switch VLAN, a missing `ip helper-address` relay, an exhausted DHCP pool, or a DHCP server that is down.
</details>

<details>
<summary>8. How does `DHCPv6` (`UDP 546/547`) interact with ICMPv6 Router Advertisements (`M` and `O` flags), and why does `DHCPv6` never supply the default gateway?</summary>

Router Advertisements (`RA`, ICMPv6 Type `134`) always supply the default gateway, which is the router's `fe80::` link-local address, along with the prefix. The `A` (Autonomous) flag tells hosts to use SLAAC. The `O` (Other) flag tells hosts to use stateless DHCPv6 for options such as DNS and NTP. The `M` (Managed) flag tells hosts to request a stateful address lease from a DHCPv6 server. That server listens on UDP `546` for clients and `547` for servers, and it identifies the client by its `DUID`. DHCPv6 does not carry the default gateway, because it comes only from RAs.
</details>

<details>
<summary>9. Contrast Static NAT (1:1), Dynamic NAT, PAT / NAPT (`MASQUERADE`), `SNAT`, and `DNAT`.</summary>

Static NAT (1:1) maps one private IP to one dedicated public IP in both directions, as a cloud Elastic IP does. Dynamic NAT maps private IPs to a pool of public IPs, one to one, on demand. PAT, or NAPT (Port Address Translation, also called IP masquerading), maps many private hosts onto one or a few public addresses by rewriting both the source IP and the source TCP or UDP port. SNAT rewrites the source address and port on outbound packets, at POSTROUTING. DNAT rewrites the destination address and port on inbound packets, at PREROUTING. It is used for port forwarding and Kubernetes Service VIPs.
</details>

<details>
<summary>10. Why do `DNAT` and `SNAT` attach to `PREROUTING` and `POSTROUTING` respectively in Linux `netfilter`?</summary>

DNAT must run in PREROUTING, before the kernel's routing lookup. Changing the destination IP there lets routing forward the packet to the real backend server instead of delivering it locally. SNAT and MASQUERADE run in POSTROUTING, after the routing lookup has chosen the outgoing interface. That lets the source IP be rewritten to match the chosen egress interface.
</details>

<details>
<summary>11. What is the difference between `iptables -j MASQUERADE` and `iptables -j SNAT --to-source <IP>`?</summary>

MASQUERADE looks up the outgoing interface's IP on every new flow. If that interface goes down, it purges its conntrack entries. It suits interfaces with dynamic or DHCP addresses. SNAT `--to-source <IP>` uses a fixed IP. It skips the per-flow interface lookup and keeps conntrack state across brief link flaps. That makes it the usual choice on production gateways with static IPs.
</details>

<details>
<summary>12. Decode the `conntrack -L` entry: `tcp 6 431999 ESTABLISHED src=10.0.0.5 dst=198.51.100.7 sport=51000 dport=443 src=198.51.100.7 dst=203.0.113.9 sport=443 dport=40001 [ASSURED]`.</summary>

conntrack prints two 5-tuples for each flow. The first is the original direction, `10.0.0.5:51000` to `198.51.100.7:443`. The second is the expected reply direction, `198.51.100.7:443` to `203.0.113.9:40001`. The reply goes to `203.0.113.9:40001`, not to the original source `10.0.0.5:51000`. So this entry shows an outbound SNAT or PAT translation, with 431,999 seconds left on the established TCP timer.
</details>

<details>
<summary>13. Why does Linux `netfilter` evaluate `nat` table chains only on the FIRST packet (`NEW`) of a connection?</summary>

The `nat` table chains (PREROUTING, OUTPUT and POSTROUTING) are checked only on the first `NEW` packet of a flow. That packet sets the translation, which conntrack records in its entry. Every later packet in both directions (`ESTABLISHED` or `RELATED`) is translated by the conntrack state machine at the hook. It does not walk the `nat` rules again. So a new `nat` rule does not affect connections that are already open, until their conntrack entry is flushed.
</details>

<details>
<summary>14. What is Hairpin NAT (NAT Loopback), why does it fail by default on the same L2 subnet, and what are the two fixes?</summary>

Hairpin NAT happens when an inside host (`10.0.0.5`) connects to an inside server (`10.0.0.20`) using the gateway's public IP (`203.0.113.9:8443`). The gateway DNATs the destination to `10.0.0.20:443` and leaves the source as `10.0.0.5`. Both hosts sit on the same `/24` L2 subnet, so the server sends its `SYN-ACK` straight to `10.0.0.5` on the LAN, with source `10.0.0.20`. The client expected the reply from `203.0.113.9`, so it rejects it with `RST`. You can fix this with split-horizon DNS, so that inside clients resolve `10.0.0.20` directly. Or you can add an inside-to-inside `MASQUERADE` rule.
</details>

<details>
<summary>15. How does a NAT gateway suffer Port Exhaustion when 500 GPU nodes pull containers from the same registry simultaneously, and how do you prevent it?</summary>

A single public IP on a NAT gateway has at most about `64,000` ephemeral source ports for each remote destination (IP and port pair). If 500 nodes open hundreds of parallel HTTPS (`:443`) streams to the same registry VIP, the ports for that destination run out. Sockets lingering in `TIME_WAIT` make it worse, and new connections then fail. Three fixes help. Attach multiple public IPs to the Cloud NAT or SNAT pool. Use Private Google Access, VPC endpoints or an internal registry mirror (Harbor or Dragonfly) that bypasses NAT. And pool HTTP/2 connections.
</details>

<details>
<summary>16. List five protocol behaviors or features that NAT breaks or complicates.</summary>

First, NAT breaks unsolicited inbound connections, which need an explicit `DNAT` or `STUN`, `ICE` or `TURN` hole punching. Second, it complicates protocols that embed IP addresses and ports in the payload, such as active FTP, SIP and H.323, which need ALGs. Third, IPsec Authentication Header (`AH`) hashes the outer IP header, so NAT breaks it. IPsec `ESP` needs NAT-T encapsulation inside `UDP port 4500`. Fourth, IP fragmentation complicates things, because non-first fragments lack TCP or UDP port headers. Fifth, NAT creates a stateful single point of failure, and a full table causes `nf_conntrack: table full` packet drops.
</details>

<details>
<summary>17. Why is NAT NOT a substitute for a stateful firewall?</summary>

Remember that NAT only rewrites addresses. It applies zero security policy by itself. If routing sends traffic to an inside address, or if DNAT rules exist, NAT does nothing to stop it. You need explicit `FORWARD` chain filter rules, usually a `default drop` policy that allows only established or related flows and authorized traffic.
</details>

<details>
<summary>18. How does `kube-proxy` implement Kubernetes `ClusterIP` Services using NAT?</summary>

When a Pod connects to a virtual `ClusterIP:port`, kube-proxy catches the packet in PREROUTING or OUTPUT. In iptables mode, the path runs through `KUBE-SERVICES`, then `KUBE-SVC-*`, then `KUBE-SEP-*`. IPVS, or Cilium's eBPF socket-level translation, can do the same job. The packet's destination IP and port are DNATed to one healthy backing Pod IP from the `EndpointSlice`. The mapping goes into conntrack, so return packets from the Pod are rewritten back to the ClusterIP.
</details>

<details>
<summary>19. Why must NAT never be used inside an InfiniBand or RoCE v2 GPU back-end fabric?</summary>

During RDMA Queue Pair (`QP`) connection setup, ranks exchange their local IP or GID addresses and QP numbers in control messages. They program those values straight into NIC hardware work queues. If a middlebox rewrites IP addresses or ports in flight, the RDMA QP state becomes invalid. That breaks hardware offloads and adds latency at a stateful bottleneck.
</details>

<details>
<summary>20. Walk through the command checklist when an inside cluster node cannot reach the Internet through a Linux NAT gateway.</summary>

Start on the node. Check the IP, the default route and ARP to the gateway with `ip -br addr`, `ip route` and `ping <gw>`. Then, on the gateway, confirm that `sysctl net.ipv4.ip_forward` is `1`, and check the FORWARD chain drop counters with `nft list ruleset` or `iptables -L FORWARD -v -n`. Next, run `sudo tcpdump -ni <outside_if> icmp or port 443` while you test from the node. If the source is still private on the outside interface, the POSTROUTING `MASQUERADE` or `SNAT` rule is wrong. Last, check `conntrack -S` and `dmesg | grep conntrack` for `table full` or `insert_failed` drops.
</details>

## 2.10 HTTP, TLS and PKI basics

### 1. HTTP in practice

![HTTP in practice and TLS concepts](/img/linux-prelims/65b-http-tls-concepts.jpg)

*Figure: HTTP methods, status codes and headers, TLS security goals and crypto building blocks.*

When your API call fails, the answer is often in the HTTP exchange itself. HTTP is the language that web clients and servers speak, and it is close to a polite letter exchange. HTTP is a request and response protocol that works at the application layer. The client sends a request with a method, a target, headers and an optional body. The server returns a response with a status, headers and an optional body. HTTP is stateless by design, so state has to travel in cookies, tokens or application sessions.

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

The first line of each message matters most, so read it first when you debug. It holds the method and target in a request, and the status in a response. The table below lists the parts of a message. Methods matter most when you retry a call, because `GET`, `PUT` and `DELETE` are idempotent and `POST` is not. Idempotent means that doing it twice has the same effect as doing it once, so a retry is safe.

| Part | Notes |
|---|---|
| Methods | `GET` (read, safe, idempotent), `HEAD`, `POST` (create/process, not idempotent), `PUT` (replace, idempotent), `PATCH`, `DELETE` (idempotent), `OPTIONS` (CORS preflight, capabilities) |
| Status codes | 1xx informational, 2xx success (200, 201, 204), 3xx redirection (301/302/307/308, 304 Not Modified), 4xx client error (400, 401 unauthenticated, 403 forbidden, 404, 408, 409, 413, 429 rate limited), 5xx server error (500, 502 bad gateway, 503 unavailable, 504 gateway timeout) |
| Headers | `Host`, `Content-Type/Length`, `Authorization`, `Cookie/Set-Cookie`, `Cache-Control`, `ETag`/`If-None-Match`, `Accept-*`, `User-Agent`, `X-Forwarded-For`/`Forwarded`, `Retry-After`, `Upgrade` (WebSocket) |
| Bodies | JSON, form data, multipart, binary; streaming via chunked transfer encoding or SSE for token streams; large uploads via multipart or presigned URLs |

Status codes also point to where a failure happened, which is why they are worth memorising. A 502, 503 or 504 from a load balancer or ingress points to the upstream, not to the client. A 504 is an upstream timeout. The model server may be slow, or the proxy timeout may be shorter than the inference time. A 499 from nginx means the client went away. A 429 means rate limiting. A 413 means the body is larger than a proxy limit, which is common with big prompts or uploads. A 401 means the caller is unauthenticated, while a 403 means the caller is unauthorised.

#### Connections and versions

HTTP/1.0 opened one TCP connection per request, which meant a full handshake for every page element. HTTP/1.1 added persistent connections, called keep-alive, along with the `Host` header for virtual hosting, chunked encoding and caching controls. It still handles only one request in flight per connection, because pipelining is not used in practice. So browsers open several connections, and head-of-line blocking still happens at the HTTP layer.

HTTP/2 (RFC 9113) multiplexes many streams over one TCP connection, using binary frames. Think of a single road that carries many lanes of traffic at once, instead of many separate roads. It compresses headers with HPACK, and it applies flow control to each stream. Server push exists, but it has largely been abandoned. Browsers require TLS for HTTP/2, negotiated through the ALPN value `h2`. gRPC runs on HTTP/2. Its weakness is that a single lost TCP packet stalls all streams. That is TCP-level head-of-line blocking, covered in chapter 2.6.

HTTP/3 (RFC 9114) runs on QUIC over UDP. It removes the weakness that HTTP/2 inherits from TCP. Its streams are independent, so a lost packet on one stream does not block the others. Handshakes are faster, connections can migrate, and TLS 1.3 is built in. Clients discover it through the `Alt-Svc` header or `HTTPS` DNS records. It is useful at the edge and in CDNs. Inside data centres, HTTP/2 over TCP remains the standard.

Reusing a connection saves the TCP and TLS handshake costs, which are 1 RTT + 1 RTT (chapter 2.6). Your clients must therefore reuse sessions through connection pools, `requests.Session` or gRPC channels. Servers and middleboxes also have idle timeouts. Examples are nginx `keepalive_timeout` at 75 s, and cloud load balancers at 60 to 350 s. The timing has to line up, so that stale connections are not reused. The server's idle timeout must be longer than the client's idle period, or shorter than the client's pool lifetime. Here is the arithmetic with numbers from this chapter. A load balancer that closes idle connections after 60 s, paired with a client pool that keeps them for 120 s, hands the client connections that are already closed. The next request then fails with a connection reset.

Long-lived connections, such as WebSocket, Server-Sent Events (SSE) and token streams, need care. Proxies must not buffer the stream, and their read timeouts must be raised. Heartbeats keep the connection alive between messages. Picture a chatbot that streams its answer word by word. If a proxy holds the words back until the answer is complete, the user sees nothing for a long time and then everything at once.

Caching reuses responses, so the same bytes do not have to travel twice. `Cache-Control`, `ETag`, `Last-Modified` and validators let clients and CDNs reuse what they already hold. Container registries and model hubs depend on content-addressed, immutable URLs, where the name of a file is derived from its content, so a given name always means the same bytes.

Proxies sit in the path. Forward proxies, set with `HTTP_PROXY` or `HTTPS_PROXY`, use `CONNECT` tunnels for HTTPS. Reverse proxies and ingress controllers (nginx, Envoy, HAProxy, Traefik) are discussed in chapter 2.20. API gateways and service meshes add TLS termination, routing, retries, rate limiting and observability.

#### `curl` as a diagnostic tool

`curl` shows each stage of a request, so you can see which stage is slow or failing. It is the first tool to reach for when an API call misbehaves. The commands below show headers, timing, a DNS bypass, a verification skip for testing, mTLS and proxies.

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

The `-w` timing output shows where the time goes. A long `time_namelookup` points to DNS. A long gap between `time_connect` and `time_appconnect` is the TLS handshake. A long gap before `time_starttransfer` is server processing, and for inference that means model latency. Start with this breakdown, because it shows which stage holds the delay for your request. It turns "the API feels slow" into a specific claim you can investigate.

#### Reading a protocol trace

A summary can hide the detail you need, so sometimes you must see the bytes. It is like asking a colleague for a recording of the call instead of their recollection. `curl --trace-ascii` writes a full log of the conversation to a file:

```bash
$ curl --trace-ascii trace_file http://www.example.org/
```

Open the file and read it from the top. The `==` lines are curl's own notes, and the first ones show the TCP connection being set up. Next comes the request, marked `=>` because curl sends it. The server's reply comes back marked `<=`:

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

The hexadecimal numbers such as `0000:` are offsets that curl adds to track how many bytes moved. They are not part of the data. curl does not count headers toward the offsets, which is why the offsets restart at zero after the headers. A blank line marks the end of the headers in HTTP. When curl reads that blank line, it knows that everything after it is the requested document.

This split tells you something important about the application layer. The operating system and the network handle the headers and the document in exactly the same way. The difference exists only inside the user-space `curl` program. The server works the same way in reverse: its kernel does not separate headers from document data.

### 2. Security goals and cryptographic building blocks

Suppose an attacker controls the Wi-Fi network your client uses. Everything you send passes through their hands. Transport security is the set of protections that keeps your traffic safe on a network like that. It addresses four problems. It proves that data was not altered in transit. It stops others from reading the data. It proves who you are talking to. It also protects users' privacy from traffic analysis, sometimes called data exhaust.

The building blocks are in the table below. Each one covers a different part of the job, and TLS combines them. As you read it, notice that no single tool does everything. Encryption hides data but does not prove who sent it. A signature proves who sent it but does not hide anything. TLS needs both.

| Primitive | Purpose | Examples |
|---|---|---|
| **Symmetric encryption** | Fast bulk confidentiality with one shared secret key; modern **AEAD** modes also provide integrity | AES-128/256-GCM, ChaCha20-Poly1305 |
| **Key exchange** | Two parties agree a shared secret over an insecure channel without sending it | (EC)DHE: X25519, P-256 |
| **Public-key signatures** | Prove possession of a private key; verify with the public key; bind identity to a key | RSA, ECDSA, Ed25519 |
| **Cryptographic hashes** | Fixed-size fingerprint, collision/second-preimage resistant; integrity checks | SHA-256, SHA-384 |
| **MAC / HMAC** | Authenticate a message with a shared key | HMAC-SHA256 (GCM and Poly1305 embed their own) |
| **Key derivation** | Turn shared secrets into session keys | HKDF |

Encryption works like a substitution whose table depends on the key. Plaintext and a key go in, and ciphertext comes out. A 128-bit key, for example, selects one of `2^128` possible substitution tables. Only the key holder can reverse the process. Symmetric keys are fast, but they must somehow be shared. Public-key schemes solve the sharing problem, but they are slow. So protocols use public-key methods to agree on a session key, then switch to symmetric encryption for the data itself. It is like using a slow, careful courier to deliver the key to a fast safe, and then using the safe for everything else.

Forward secrecy comes from ephemeral Diffie-Hellman. Ephemeral means the keys are made fresh for each session and then thrown away. Session keys cannot be derived from the server's long-term key. So if that key leaks later, recorded traffic still cannot be decrypted.

Cryptographic hashes map any input to a fixed-length digest, and they resist collisions. A digest is a short fingerprint of the input, so a one-bit change in the input changes the fingerprint completely. The birthday paradox sets the strength you need. It takes only 23 people in a room for a probability above 50% that two of them share a birthday. So an `n`-bit hash gives `2^(n/2)` collision resistance. For a 256-bit hash, n/2 is 128, which gives `2^128`. That reasoning motivates the 256-bit and 384-bit SHA-2 and SHA-3 hashes. A hash alone gives integrity only against accidental change. Against an active attacker, you need a MAC or a signature.

A man-in-the-middle (MitM) attack starts when an attacker can redirect traffic. Picture a person who intercepts your letters, reads them, reseals them and passes them on, while pretending to each of you to be the other. Common routes include DNS spoofing, ARP spoofing, rogue Wi-Fi, a BGP hijack and a compromised proxy. The attacker can then hold one encrypted session with the client and another with the server. The attacker can read everything in between, if the client cannot tell that the server's key is not the real one. Encryption alone is therefore not enough. You need to authenticate the peer's key. Hierarchical PKI does this, through the certificates and CA system described in section 4. A decentralized web of trust, as in PGP, works differently, because users vouch for each other's keys directly. Pre-shared or pinned keys also work, as in SSH `known_hosts` and WireGuard keys.

Even encrypted traffic leaks metadata. An observer can see who talks to whom, when, and how much, which is traffic analysis. Destination names leak as well, through SNI and DNS. Mitigations include encrypted SNI and ECH, along with DoT and DoH. MAC-address randomisation on Wi-Fi clients defeats location tracking across access points, though timing, sequence-number and capability fingerprints can partly re-identify devices. Onion routing builds nested encrypted hops. The entry node knows the source but not the destination, and the exit node knows the reverse.

In a data-centre setting, treat metadata exposure in multi-tenant networks and logs as the practical privacy concern.

### 3. TLS

TLS, short for Transport Layer Security, sits between the application and TCP, or inside QUIC. It gives you an authenticated, encrypted, integrity-protected byte stream. In everyday terms, it makes the connection act like a sealed, signed envelope. SSL is its obsolete predecessor. TLS has three parts: the handshake protocol, which negotiates parameters, authenticates the peer and derives keys; the record protocol, which fragments and protects each record; and alerts. HTTPS is HTTP over TLS on port 443. Other protocols use STARTTLS upgrades, as SMTP and IMAP do, or implicit TLS on a different port.

#### The handshake (TLS 1.3)

The diagram follows the TLS 1.3 handshake from the first client message to the first request. As you read it, ask at each arrow what the sender has just told the other side and what the other side can now do with that information.

Notice where encryption starts. After the `ServerHello`, both sides hold handshake keys, so everything else is encrypted, including the certificate.

TLS 1.3 needs one round trip instead of two. The client does not wait to be told which key exchange to use. It guesses and sends its key share in the first message. Both sides send their key shares immediately. Only forward-secret key exchange is allowed, so static-RSA key transport is gone. The certificate and handshake messages are encrypted. The cipher suites come from a reduced set of strong AEAD options, such as AES-GCM and ChaCha20-Poly1305. Compression and renegotiation are removed. 0-RTT resumption allows early data, but that data can be replayed, so use it only for idempotent requests.

Count the round trips to see the difference. TCP setup takes 1 RTT, and TCP plus TLS 1.2 takes `3` RTTs. TLS 1.3 adds only 1 RTT, so TCP plus TLS 1.3 takes `2` RTTs. On a long path, that saves a whole round trip before the first byte of the request can even be sent.

In TLS 1.2, the handshake had client hello, server hello, certificate, server key exchange, client key exchange, change cipher spec and finished messages. In older RSA key transport, the client encrypted a random pre-master secret under the server's public key. Stealing the server key later could then decrypt recorded sessions. Forward secrecy fixes exactly that. The change cipher spec and finished messages still do their jobs. One signals that encryption starts. The other authenticates the whole handshake transcript to detect tampering.

Several extensions matter in practice. SNI (Server Name Indication) lets the client name the host in `ClientHello`. One IP address can then serve many certificates, which is virtual hosting, and load balancers route on that name. It is like telling a switchboard which person you want before it picks up. Encrypted ClientHello can hide it. If you test an IP address directly, without SNI, you often get a default certificate. Use `--resolve` with `curl`, or `-servername` with `openssl`, to send the right name.

ALPN negotiates the application protocol inside the handshake, such as `h2`, `http/1.1` or `h3`. Session tickets or PSKs let a returning client skip the full handshake, which lowers latency and CPU use. With OCSP stapling, the server attaches a signed, recent revocation status to the handshake.

Mutual TLS (mTLS) goes one step further. In ordinary TLS only the server proves who it is. Here the server also requests and verifies a client certificate. Service meshes, the Kubernetes API and kubelet, etcd and Prometheus targets use it for service-to-service identity. That way, every workload proves its identity cryptographically.

TLS costs CPU mainly at the handshake, where public-key operations run. Per byte, the cost is small, because AES-NI makes it cheap. Terminating at load balancers or ingress concentrates those handshakes in one place. Disable TLS 1.0, TLS 1.1 and SSLv3, and prefer TLS 1.3 with a TLS 1.2 fallback. Use modern cipher suites, such as the Mozilla "intermediate" profile, and enable HSTS for browsers. Re-check the configuration with `testssl.sh` or `nmap --script ssl-enum-ciphers`.

#### Inspecting TLS with openssl

The commands below show the handshake, the chain, the verify result and the certificate fields. They let you watch the handshake from the diagram happen against a real server.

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

Start with the first command against your own endpoint, and compare its output with the handshake diagram above.

### 4. Certificates and public-key infrastructure

![TLS handshake, certificates, PKI and troubleshooting](/img/linux-prelims/65c-tls-pki-troubleshoot.jpg)

*Figure: TLS handshake, certificate chain of trust, and TLS and HTTP troubleshooting.*

A client that refuses to connect is often reacting to a certificate. To read the error, you need to know what a certificate contains. A **certificate** (X.509) binds a public key to an identity, and a certificate authority (CA) signs it. It is a bit like a passport, where a trusted office vouches that this photograph belongs to this name. The important fields are the subject, the issuer, the validity dates (notBefore and notAfter), the public key, and the Subject Alternative Names (SAN). The SAN lists the DNS names or IPs the certificate is valid for. Browsers and modern libraries ignore the old CN field. The remaining fields are key usage and extended key usage (serverAuth, clientAuth), basic constraints (whether this is a CA), authority and subject key identifiers, CRL and OCSP URLs, and the issuer's signature.

The diagram shows how trust flows down from a root. The client does not know the server, but it knows the root, and the root vouches for an intermediate, which vouches for the server. Trust travels along that chain, one signature at a time.

A client validates a certificate in several steps, and each step can fail for a different reason. It builds a chain from the leaf to a trusted root, using the intermediates the server presents. It checks each signature, the validity dates against its own clock, the key usage and basic constraints, the name against the SAN, and the revocation status if revocation checking is enabled.

Who is trusted depends on the trust store, which is the list of roots a given program has decided to believe. OS bundles live at `/etc/ssl/certs/ca-certificates.crt`. Others include Java `cacerts`, Python `certifi`, language-specific bundles, the Kubernetes service-account CA, and container images, which use `update-ca-certificates`. An "unknown authority" error usually means that a private CA is missing from the relevant store, or that the server left out its intermediate. Servers must send the full chain except the root. Missing intermediates work in browsers, which fetch them through Authority Information Access (AIA). The same gap makes curl, Java and Go fail.

#### Certificate authorities

Public CAs, such as Let's Encrypt, DigiCert and Google Trust Services, issue certificates for names that the Internet can reach. They check control of the domain, using DV (domain validation) through a DNS or HTTP challenge. In plain words, they ask you to prove you control the name by placing a specific value where only the owner could. OV and EV certificates add organisation checks. ACME (RFC 8555) automates issuance and renewal. Tools include certbot, acme.sh, Caddy and cert-manager. Let's Encrypt certificates last 90 days, and the industry is moving toward even shorter lifetimes. Automation is therefore mandatory.

Private or internal CAs cover internal names, mTLS and cluster components, where a public CA cannot or should not be used. Options include HashiCorp Vault PKI, step-ca from Smallstep, cfssl and EJBCA. Cloud services include GCP CA Service and AWS Private CA. Others include Active Directory Certificate Services, Kubernetes' built-in cluster CA from kubeadm, and the service-mesh CAs in Istio and Linkerd. Keep the root offline, and issue certificates from intermediates. Also use name constraints, short lifetimes and automated rotation. Distribute the root to all trust stores through configuration management.

Certificate Transparency (CT) requires public CAs to log every issued certificate in append-only public logs. Anyone can read them, so a certificate that should not exist cannot stay hidden. Monitor those logs for unexpected certificates issued for your domains. CAA DNS records restrict which CAs may issue certificates for a domain.

#### Revocation and lifetimes

Revocation is hard. It means cancelling a certificate before its expiry date, like cancelling a stolen credit card. CRLs are large lists, and OCSP offers online status checks, but it raises privacy and availability problems. Stapling helps with those. Browsers can also use pushed sets, such as CRLite. The modern answer is short-lived certificates with automated renewal, so revocation matters less. Always monitor expiry. Prometheus `x509-certificate-exporter` and the blackbox exporter's `probe_ssl_earliest_cert_expiry` both help. Alert at 21, 7 and 3 days. The first alert at 21 days leaves three weeks to renew.

### 6. Troubleshooting TLS and HTTP

A TLS or HTTP failure usually comes down to one short error message. The table below maps common messages to their likely causes and to the check that confirms each one. Use it as a lookup when you see one of these messages, and read the message itself before you change anything.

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

Several rows come down to a missing CA, a name missing from the SAN, or a clock that has drifted. When you cannot tell which layer fails, work up the stack. Use `dig` for DNS, `nc -zv` or `ss` for TCP, `openssl s_client -servername` for TLS, and `curl -v` for HTTP. Only then look at the application. Compare against a known-good client, and capture the traffic with `tcpdump` and Wireshark. The TLS 1.3 handshake is encrypted after the ServerHello, so export `SSLKEYLOGFILE` to decrypt it in Wireshark in labs.

Work through the layers in order, rather than guessing at the application you run.

### 8. Common mistakes

The first mistake is turning off verification. It is tempting, because it makes an error go away at once. Teams add `-k`, `verify=False` or `InsecureSkipVerify` to make an error go away, then leave it in production. Another is treating HTTPS as proof of a trustworthy site, or treating encryption as authentication.

Expiry is the next group. If you have no expiry monitoring or automated renewal, cluster certificates are forgotten for a year. Servers that omit the intermediate certificate break many clients, and certificates without a SAN fail name checks. Wildcard certificates copied everywhere have a large blast radius.

Keys and trust come next. Private keys that are world-readable, committed to Git, or shared across environments are a serious risk. A private root trusted on only some nodes, images or runtimes causes errors that appear in some places and not others.

Finally, protocol and operations choices matter. Terminating TLS everywhere without a plan for mTLS, idle timeouts and buffering of streaming responses causes trouble. So does ignoring clock synchronisation, or leaving old protocol versions and weak ciphers enabled for convenience.

Use this list as a checklist for your own certificate setup.

### 9. Interview angles

These questions come up when the topic is interviewed. Each one points back to a part of this chapter. Answer them as short stories, naming each party and what it knows at each step.

- What happens in a TLS handshake, and how is TLS 1.3 different from 1.2?
- How does a client decide to trust a server certificate? Think about the chain, the trust store, SAN, validity and revocation.
- What is the difference between a CA, an intermediate and a leaf, and why keep the root offline?
- What are SNI, ALPN, mTLS and forward secrecy?
- A service works by IP but fails by name with TLS errors, or the other way round. Why? Think about SAN, SNI and the default certificate.
- Your cluster's API server certificate expired. What happens, and how do you recover and prevent it?
- How would you issue and rotate certificates for thousands of pods? Consider cert-manager, a mesh CA, SPIFFE and short lifetimes.
- What changes between HTTP/1.1, HTTP/2 and HTTP/3, and what are the trade-offs?
- Why do you get 504s from an inference endpoint on long generations? Think about proxy timeouts and streaming or buffering.

### Checkpoint questions (20)

<details>
<summary>1. Which HTTP methods are idempotent, how do `401` and `403` differ, and how do `502`, `503` and `504` differ?</summary>

`GET`, `HEAD`, `PUT`, `DELETE` and `OPTIONS` are idempotent. If you repeat an identical request, its intended effect on state is the same as sending it once. `POST` is not idempotent. For status codes, `401 Unauthorized` means the caller is unauthenticated, so the credentials or token are missing or invalid. `403 Forbidden` means the caller is authenticated but not allowed by the access policy. At a reverse proxy or load balancer, `502 Bad Gateway` means the upstream server reset the connection or sent an invalid response. `503 Service Unavailable` means no healthy upstream endpoint is in the pool. `504 Gateway Timeout` means the upstream server, such as a slow LLM inference call, did not respond before the proxy's read timeout expired.
</details>

<details>
<summary>2. Compare `HTTP/1.1`, `HTTP/2` (`RFC 9113`), and `HTTP/3` (`RFC 9114`).</summary>

- `HTTP/1.1`: text-based framing over TCP. It supports keep-alive connection reuse, `Host:` virtual hosting and chunked streaming. In practice, though, it allows only one request in flight per TCP connection, which is HTTP-layer head-of-line blocking.
- `HTTP/2`: binary framing over a single TCP and TLS connection (`ALPN: h2`), used by gRPC. It multiplexes many concurrent request and response streams, with `HPACK` header compression and per-stream flow control. A single lost TCP packet still stalls all streams on that connection, which is TCP-level head-of-line blocking.
- `HTTP/3`: runs over QUIC, which uses UDP with built-in TLS 1.3 (`ALPN: h3`). Each stream recovers from loss on its own, so there is no cross-stream head-of-line blocking. Connection setup takes `1-RTT` or `0-RTT`.
</details>

<details>
<summary>3. Why do long-lived HTTP/gRPC connection pools occasionally fail with `Connection reset by peer` on the first request after an idle gap, and how do you fix it?</summary>

The cause is an idle timeout on a middlebox. A reverse proxy, cloud load balancer or NAT gateway may have an idle timeout, such as `60 s`, that is shorter than the client pool's keep-alive lifetime, such as `120 s`. The middlebox then closes or drops the idle connection, while the client still believes the socket in its pool is open. Then your client's next write triggers a `RST`. To fix it, you set the server or load balancer `keepalive_timeout` longer than the client pool's maximum idle time, and enable TCP or HTTP/2 keepalive pings.
</details>

<details>
<summary>4. What four security properties does transport security address in chapter 10 of Computer Networking Problems and Solutions, and why does TLS combine public-key and symmetric cryptography?</summary>

Transport security addresses four properties. Confidentiality stops eavesdroppers from reading data. Integrity proves that data was not altered in transit. Authentication proves the peer's identity, which prevents man-in-the-middle attacks. Privacy from traffic analysis limits metadata, or data exhaust. Public-key algorithms solve key exchange and identity checks over an untrusted network, but they are expensive to compute. Symmetric AEAD ciphers, such as `AES-GCM` and `ChaCha20-Poly1305`, are orders of magnitude faster, especially with the `AES-NI` instructions on a CPU. They encrypt the bulk of the session data.
</details>

<details>
<summary>5. What is Forward Secrecy (PFS), how is it achieved in TLS, and why was static-RSA key exchange removed in TLS 1.3?</summary>

Forward secrecy guarantees that even if a server's long-term private key is stolen years later, an attacker who recorded past encrypted traffic still cannot decrypt those sessions. TLS achieves this by agreeing a fresh shared secret for each session, using ephemeral Diffie-Hellman (`ECDHE`) with curves such as `X25519` or `P-256`. The ephemeral private keys are destroyed as soon as the session ends. Static-RSA key transport lacked forward secrecy. In it, the client encrypted the pre-master secret directly with the server's long-term RSA public key. TLS 1.3 removed it completely.
</details>

<details>
<summary>6. What is an AEAD cipher, and why is an unkeyed cryptographic hash (`SHA-256`) alone insufficient to authenticate a message?</summary>

An AEAD (Authenticated Encryption with Associated Data) cipher, such as `AES-128-GCM`, `AES-256-GCM` or `ChaCha20-Poly1305`, encrypts the payload and computes a keyed authentication tag in one operation. That gives both confidentiality and integrity. An unkeyed hash such as `SHA-256` only detects accidental corruption. An active attacker who changes a message in transit can trivially recompute a new valid `SHA-256` hash, unless the message also uses a keyed MAC (`HMAC`) or a digital signature.
</details>

<details>
<summary>7. Trace the 1-RTT TLS 1.3 handshake (`RFC 8446`) and list five ways it improves upon TLS 1.2 (`RFC 5246`).</summary>

In TLS 1.3, `ClientHello` carries the supported cipher suites, SNI, ALPN and an ephemeral `key_share` using `X25519` right away. The server replies with `ServerHello` and its own `key_share`. Both sides can then derive handshake keys in 1 RTT. Here are five improvements over TLS 1.2. The first is 1 RTT instead of two. The second is mandatory forward secrecy with `ECDHE`. The third is that only modern AEAD ciphers remain, which removes CBC, RC4, 3DES, MD5, SHA-1, compression and renegotiation. The fourth is that every handshake message after `ServerHello`, including the server's `Certificate`, is encrypted. The fifth is optional `0-RTT` resumption.
</details>

<details>
<summary>8. What is the security risk of TLS 1.3 `0-RTT` early data, and when is it safe to use?</summary>

With `0-RTT` resumption, the client sends application data in its very first packet, alongside `ClientHello`. That data is encrypted under a pre-shared resumption key (`PSK`). If you allow a network middlebox or an attacker to replay that packet, the server could run the request twice. This is a replay attack. So `0-RTT` is safe only for idempotent requests, such as `GET`, that have no state-changing side effects.
</details>

<details>
<summary>9. What do SNI (*Server Name Indication*) and ALPN (*Application-Layer Protocol Negotiation*) do in `ClientHello`?</summary>

SNI sends the target DNS hostname, such as `api.example.com`, inside `ClientHello`. An ingress controller, load balancer or server hosting several domains on one IP address uses it to choose the X.509 certificate to present. It also decides where TLS passthrough traffic goes. ALPN negotiates the inner application protocol during the TLS handshake, such as `h2` for HTTP/2 or `http/1.1`, without an extra round trip.
</details>

<details>
<summary>10. What is Mutual TLS (`mTLS`), and how is it used in Kubernetes and service meshes?</summary>

In standard TLS, only the server presents a certificate, with `extendedKeyUsage = serverAuth`. In mutual TLS, the server also sends a `CertificateRequest` during the handshake. The client then presents its own X.509 certificate, with `extendedKeyUsage = clientAuth`, and signs the transcript with `CertificateVerify`. Kubernetes uses this between the kubelet and the kube-apiserver, and between etcd peers. Service meshes such as Istio, Linkerd and Cilium use short-lived SPIFFE workload identities for zero-trust service authentication.
</details>

<details>
<summary>11. Contrast the Root CA, Intermediate CA, and Leaf Certificate in a Hierarchical PKI, and explain why the Root CA must stay offline.</summary>

- The root CA is a self-signed trust anchor stored in client trust stores, such as `/etc/ssl/certs/ca-certificates.crt`. It is kept completely offline in an air-gapped HSM. If a root CA is compromised, every system that trusts it is compromised too, and every trust store must be replaced.
- An intermediate CA is signed by the root, with `basicConstraints = critical, CA:TRUE`. It stays online, in Vault, step-ca or CA infrastructure, to sign day-to-day leaf certificates. It can be revoked if it is compromised.
- A leaf, or end-entity, certificate is signed by an intermediate CA, with `basicConstraints = CA:FALSE`. It is deployed on a server or client together with its private key.
</details>

<details>
<summary>12. Why do modern TLS clients ignore the Subject `CN` (*Common Name*), and what are the RFC 6125 rules for `SAN` (*Subject Alternative Name*) wildcards?</summary>

Per RFC 6125 and the CA/Browser Forum baseline requirements, TLS clients check the hostname or IP address exclusively against the Subject Alternative Name (SAN) extension, which holds `DNS:...` and `IP:...` entries. The CN is not used for this. A wildcard SAN, for example `*.lab.internal`, matches only one leftmost DNS label, so it matches `api.lab.internal`. It never matches several labels, such as `a.b.lab.internal`, or the bare zone apex, `lab.internal`.
</details>

<details>
<summary>13. Which certificates must a server send during the TLS handshake, and why does omitting the Intermediate CA break `curl` and Go while working in Chrome?</summary>

The server must send its leaf certificate, followed by all the required intermediate CA certificates. The root CA is omitted, because the client already holds it in its trust store. Desktop browsers work around a missing intermediate. They download it from the Authority Information Access (AIA) URL in the leaf certificate, or they use their cache. CLI and API clients such as `curl`, Go, Python, Java and `containerd` do not chase AIA. They fail at once with `unable to get local issuer certificate` or `x509: certificate signed by unknown authority`.
</details>

<details>
<summary>14. How does the `ACME` protocol (`RFC 8555`) automate certificate issuance, and when must you use `DNS-01` instead of `HTTP-01`?</summary>

An ACME client, such as cert-manager, certbot or Caddy, generates a keypair and a CSR. It then asks the CA, such as Let's Encrypt with its 90-day lifetime, for a certificate. To prove domain control, the client completes an automated challenge. `HTTP-01` serves a token file at `http://<domain>/.well-known/acme-challenge/<token>`. It needs port 80 reachable from the CA, and it cannot issue wildcards. `DNS-01` creates a signed `_acme-challenge.<domain>` `TXT` record through a DNS API. You must use it for wildcard certificates, such as `*.example.com`, and for internal or private clusters that are not exposed to the public Internet.
</details>

<details>
<summary>15. Compare `CRL`s, `OCSP`, `OCSP Stapling`, and Short-Lived Certificates for handling certificate revocation.</summary>

CRLs (Certificate Revocation Lists) grow large to download. Live OCSP queries add handshake latency. They also reveal to the CA which site the client visits, and they fail open if the OCSP responder is down. For example, with OCSP stapling, the server periodically fetches a signed, timestamped OCSP response from the CA, and attaches it to the handshake. Modern infrastructure increasingly uses short-lived automated certificates, lasting days or hours, through cert-manager or SPIFFE. A compromised credential then expires on its own, without relying on revocation checks.
</details>

<details>
<summary>16. How do you test a specific backend server IP (`10.0.0.5`) with `curl` while still sending the right `SNI` and verifying the `api.example.com` certificate?</summary>

Run `curl --resolve api.example.com:443:10.0.0.5 https://api.example.com/`. If you compare that with `curl https://10.0.0.5/ -H 'Host: api.example.com'`. The second form omits the DNS name from the TLS SNI, so it fails SAN verification unless you add `-k`. `--resolve` overrides only the IP lookup. It keeps SNI, SAN verification and the HTTP `Host:` header set to `api.example.com`.
</details>

<details>
<summary>17. How do you install a private Root CA on Ubuntu/Debian, RHEL/Rocky, and `containerd` for a private container registry?</summary>

- Ubuntu or Debian: copy `ca.crt` to `/usr/local/share/ca-certificates/my-ca.crt`, then run `sudo update-ca-certificates`.
- RHEL or Rocky: copy `ca.crt` to `/etc/pki/ca-trust/source/anchors/`, then run `sudo update-ca-trust`.
- `containerd`: configure `/etc/containerd/certs.d/<registry-host>/hosts.toml` with `ca = "/path/to/ca.crt"`. Minimal containers, such as distroless images, and Python `certifi` or Java `cacerts` bundles inside pods may need the CA mounted through a ConfigMap or Secret.
</details>

<details>
<summary>18. Where do `kubeadm` Kubernetes cluster certificates live, when do they expire, and how do you check and renew them?</summary>

`kubeadm` stores its cluster CAs, `ca.crt`, `etcd/ca.crt` and `front-proxy-ca.crt`, which are valid for 10 years. It also stores leaf component certificates, such as `apiserver.crt`, `apiserver-kubelet-client.crt` and `etcd/server.crt`, which are valid for **1 year**. All of them live in `/etc/kubernetes/pki/`. You check expiration dates with `sudo kubeadm certs check-expiration`. You renew them with `sudo kubeadm certs renew all`, then restart the control-plane static pods.
</details>

<details>
<summary>19. Compare edge TLS termination, TLS re-encryption, and TLS passthrough on a Kubernetes Ingress or Gateway, according to chapter 6 of Production Kubernetes.</summary>

- Edge termination: the Ingress or Gateway decrypts TLS at the cluster edge, then forwards plain HTTP to the pod over the CNI network. It is the simplest option, and it takes the TLS work off the application.
- Re-encryption: the Ingress terminates the external TLS, reads the L7 HTTP headers to route, and opens a new internal TLS or mTLS connection to the pod.
- Passthrough: the Ingress or load balancer reads only the unencrypted SNI hostname in `ClientHello`. It forwards the raw TCP and TLS stream to the pod, which terminates TLS itself. You need this when the backend must verify end-to-end client mTLS certificates.
</details>

<details>
<summary>20. What proxy settings must be tuned when serving streaming LLM token responses (`Server-Sent Events` / chunked HTTP or gRPC) behind an Ingress/reverse proxy?</summary>

You turn off response buffering, so generated tokens reach the client at once instead of waiting for a buffer to fill. In nginx, set `proxy_buffering off;`, or send `X-Accel-Buffering: no`. Raise the upstream read and send timeouts above the longest multi-minute reasoning generation, for example with `proxy_read_timeout 600s;`. Otherwise the proxy aborts with `504 Gateway Timeout`. Last, turn on HTTP/2 or gRPC keepalive pings.
</details>
