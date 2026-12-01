---
id: "ph-net-04"
title: "DNS, DHCP, NAT, HTTP and TLS"
sidebar_label: "4. DNS, DHCP, NAT, TLS"
sidebar_position: 4
description: "How DNS resolution works and fails, DHCP, NAT and PAT, HTTP basics, TLS and certificates."
---
# DNS, DHCP, NAT, HTTP and TLS

> **Purpose:** Understand the packet path, the main network layers and how to isolate common connectivity and performance failures. Deep protocol and kernel tuning details remain in the full chapters.

## Interview quick pass

**Interview quick pass.** DNS maps names to records and addresses; DHCP supplies host configuration; NAT rewrites addresses or ports; HTTP defines request/response semantics; TLS protects the connection and verifies server identity. For a slow or failing API call, break timing into DNS, TCP connect, TLS handshake, time to first byte and total time with `curl -w`. Use `dig`/`getent`, `ip route`, `nc`, `openssl s_client` and `curl -v` to isolate the failing layer.

## 2.8 DNS in depth: resolution, records, resolvers and caching

### 1. The structure of DNS

![DNS structure and how a lookup works](/img/linux-prelims/64a-dns-structure-lookup.jpg)
*Figure: DNS hierarchy, recursive and authoritative servers, and caching.*
When a name does not resolve, you first need a picture of what DNS stores. Think of a phone book that has been split across thousands of offices, each responsible for its own pages, with a clear rule for finding the right office. DNS maps **names to data**, mostly addresses. It is a distributed, hierarchical, replicated database, and its namespace is a tree. At the top sits the root (`.`). Below it come top-level domains such as `com`, `org`, `io` and country codes, then second-level domains such as `example.com`, then subdomains such as `gpu01.dc1.example.com`.

### 2. How a lookup actually works

Suppose a service calls a hostname and the answer is slow or wrong. To find the cause, you need to know which server walks the tree and how long each answer is kept. The diagram follows one lookup from the application to the authoritative server.
Read the diagram from the top. The stub asks once, and the recursive resolver does the rest of the work, like an assistant who is sent to ask several offices on your behalf while you wait at your desk.

### 3. Resource records

![DNS records, dig and Linux name resolution](/img/linux-prelims/64b-dns-records-dig-resolv.jpg)
*Figure: Resource records, dig, and how a Linux host resolves names.*
Each record type answers a different question, so know which one you need before you edit a zone. If you think of the zone as a table of facts about names, each record type is one kind of fact. The table lists the types you will meet most often.

### 6. DNS in Kubernetes and containers

![DNS in Kubernetes, diagnosis and the 5-second delay case](/img/linux-prelims/64c-dns-k8s-diagnose.jpg)
*Figure: CoreDNS and ndots, DNS diagnosis, and the random 5-second delay case study.*
When a pod resolves names slowly, look at its resolver settings first. A pod is just a process in its own small network world, and its resolver settings are different from the node's. Inside a pod, the kubelet generates `/etc/resolv.conf`:
```text
search my-ns.svc.cluster.local svc.cluster.local cluster.local dc1.example.com
nameserver 10.96.0.10
options ndots:5

### 10. Diagnosing DNS problems

A name that will not resolve can fail at any layer, so the way to stay calm is to test one layer at a time. The flowchart sorts the symptoms, and the routine below tests each layer in turn.
Work through the routine in order.

## 2.9 DHCP, NAT and PAT

### 1. DHCP: automatic configuration

![DHCP, NAT types and NAT/PAT on Linux](/img/linux-prelims/65a-dhcp-nat.jpg)
*Figure: DHCP DORA and leases, why NAT exists, NAT types, and NAT on Linux.*
Picture a new GPU node with no address, no gateway and no DNS server. It cannot call anyone, because it does not even know who is on the line. Something has to hand it those settings, or it cannot talk to anyone. That job belongs to the Dynamic Host Configuration Protocol (RFC 2131 for IPv4). DHCP gives a host what it needs to join a network: an IP address and mask, a default gateway, DNS servers, a search domain, NTP servers, a lease time, and vendor options such as the PXE boot file, the MTU or classless static routes.

The `dhcp-match` line picks out UEFI x86-64 clients, and only those clients receive `ipxe.efi`. The Kea fragment below does the same job with a JSON structure.


### 2. Private addressing and why NAT exists

Picture a site with far more devices than public addresses, like an office building with one street number and hundreds of desks. IPv4 has only 32 bits of address space, which is not enough for every device to have a unique public address. To cope, RFC 1918 reserved private blocks that are not routed on the public Internet: `10.0.0.0/8`, `172.16.0.0/12` and `192.168.0.0/16`.
Two more ranges matter here. `100.64.0.0/10` is the carrier-grade NAT shared space from RFC 6598. `169.254.0.0/16` is the link-local range.

### 3. Types of NAT

NAT comes in several forms, and each one rewrites a different part of the packet. When you choose a type, ask which side of the connection needs the address, and whether many hosts must share it. The table lists each type with its typical use.
PAT is the type you will meet most often, because it lets many hosts share one address. If you see `MASQUERADE` in a rule, you are looking at PAT. The rest are narrower tools for specific jobs. The trick that makes sharing possible is the port number. Many hosts can use the same address because each connection gets its own port.

### 4. NAT on Linux

On Linux, NAT is done by netfilter, and conntrack tracks each flow. Packets pass through hooks along the way, which are fixed points where rules can act. DNAT happens at PREROUTING, before routing. SNAT and masquerade happen at POSTROUTING, after routing. Only the first packet of a flow walks the NAT chains. Later packets are translated by the conntrack entry that the first packet created. Chapter 2.23 covers the full ruleset model. The essentials are below.
The block below sets up a gateway. Forwarding must be on first, as chapter 2.5 explains.

### 6. Troubleshooting

When an inside host cannot reach the Internet, work through the flowchart from the top. Each question rules out one layer, so you never have to guess which layer failed. The point is to replace theories with checks.
Counters tell you what the gateway actually did, which is often different from what the rules say it should do. Run `conntrack -S` to see the insert_failed, drop and early_drop counters, and `dmesg | grep conntrack` for kernel messages. `ss -s` gives a summary of sockets. `iptables -t nat -L -v -n` shows packet counters on each rule, and `nft list ruleset` shows counters too. Run `tcpdump -ni any host X` on both interfaces to compare what goes in and what comes out.

## 2.10 HTTP, TLS and PKI basics

### 1. HTTP in practice

![HTTP in practice and TLS concepts](/img/linux-prelims/65b-http-tls-concepts.jpg)
*Figure: HTTP methods, status codes and headers, TLS security goals and crypto building blocks.*
When your API call fails, the answer is often in the HTTP exchange itself. HTTP is the language that web clients and servers speak, and it is close to a polite letter exchange. HTTP is a request and response protocol that works at the application layer. The client sends a request with a method, a target, headers and an optional body. The server returns a response with a status, headers and an optional body. HTTP is stateless by design, so state has to travel in cookies, tokens or application sessions.
```

The `-w` timing output shows where the time goes. A long `time_namelookup` points to DNS. A long gap between `time_connect` and `time_appconnect` is the TLS handshake. A long gap before `time_starttransfer` is server processing, and for inference that means model latency. Start with this breakdown, because it shows which stage holds the delay for your request. It turns "the API feels slow" into a specific claim you can investigate.

#### Reading a protocol trace

A summary can hide the detail you need, so sometimes you must see the bytes. It is like asking a colleague for a recording of the call instead of their recollection. `curl --trace-ascii` writes a full log of the conversation to a file:


### 2. Security goals and cryptographic building blocks

Suppose an attacker controls the Wi-Fi network your client uses. Everything you send passes through their hands. Transport security is the set of protections that keeps your traffic safe on a network like that. It addresses four problems. It proves that data was not altered in transit. It stops others from reading the data. It proves who you are talking to. It also protects users' privacy from traffic analysis, sometimes called data exhaust.
The building blocks are in the table below. Each one covers a different part of the job, and TLS combines them. As you read it, notice that no single tool does everything. Encryption hides data but does not prove who sent it. A signature proves who sent it but does not hide anything. TLS needs both.

### 3. TLS

TLS, short for Transport Layer Security, sits between the application and TCP, or inside QUIC. It gives you an authenticated, encrypted, integrity-protected byte stream. In everyday terms, it makes the connection act like a sealed, signed envelope. SSL is its obsolete predecessor. TLS has three parts: the handshake protocol, which negotiates parameters, authenticates the peer and derives keys; the record protocol, which fragments and protects each record; and alerts. HTTPS is HTTP over TLS on port 443. Other protocols use STARTTLS upgrades, as SMTP and IMAP do, or implicit TLS on a different port.
#### The handshake (TLS 1.3)

### 4. Certificates and public-key infrastructure

![TLS handshake, certificates, PKI and troubleshooting](/img/linux-prelims/65c-tls-pki-troubleshoot.jpg)
*Figure: TLS handshake, certificate chain of trust, and TLS and HTTP troubleshooting.*
A client that refuses to connect is often reacting to a certificate. To read the error, you need to know what a certificate contains. A **certificate** (X.509) binds a public key to an identity, and a certificate authority (CA) signs it. It is a bit like a passport, where a trusted office vouches that this photograph belongs to this name. The important fields are the subject, the issuer, the validity dates (notBefore and notAfter), the public key, and the Subject Alternative Names (SAN). The SAN lists the DNS names or IPs the certificate is valid for. Browsers and modern libraries ignore the old CN field. The remaining fields are key usage and extended key usage (serverAuth, clientAuth), basic constraints (whether this is a CA), authority and subject key identifiers, CRL and OCSP URLs, and the issuer's signature.

### 6. Troubleshooting TLS and HTTP

A TLS or HTTP failure usually comes down to one short error message. The table below maps common messages to their likely causes and to the check that confirms each one. Use it as a lookup when you see one of these messages, and read the message itself before you change anything.
Several rows come down to a missing CA, a name missing from the SAN, or a clock that has drifted. When you cannot tell which layer fails, work up the stack. Use `dig` for DNS, `nc -zv` or `ss` for TCP, `openssl s_client -servername` for TLS, and `curl -v` for HTTP. Only then look at the application. Compare against a known-good client, and capture the traffic with `tcpdump` and Wireshark. The TLS 1.3 handshake is encrypted after the ServerHello, so export `SSLKEYLOGFILE` to decrypt it in Wireshark in labs.

## What to be able to explain
- Trace a request from process and DNS lookup through routing, transport and application protocol.
- Separate name-resolution, routing, firewall, transport and application-layer failures.
- Explain the first diagnostic command you would use and what evidence it provides.
- Describe how MTU, latency, packet loss and load balancing affect production workloads.
