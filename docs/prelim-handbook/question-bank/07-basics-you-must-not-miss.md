---
id: "qb-07"
title: "Basics you must not miss: key flows and measuring a system"
sidebar_label: "Basics: key flows and measuring"
sidebar_position: 0.6
description: "The basic flows interviewers ask first: how kubectl connects (kubeconfig, DNS, TCP, TLS, CA, authentication, API server), uptime and performance measurement, SSH, shell, TLS, and the numbers to remember."
---

# Basics you must not miss

Short, important and basic. If you can say each answer in your own words, you are covered for the opening questions of any round.

## 1. How does `kubectl apply` connect and work?

![kubectl apply connection flow](./img/qb-basics-kubectl.svg)

*Figure B2: the connection flow, step by step, with the error you see when each step fails.*

**Say it like this (about 60 seconds):**

1. **kubeconfig.** kubectl reads `~/.kube/config` (or `$KUBECONFIG`). It has three lists: **clusters** (API server URL and the CA certificate data used to trust it), **users** (client certificate and key, a token, or an exec plugin that fetches a token, such as `aws` or `gke-gcloud-auth-plugin`), and **contexts** (a cluster + a user + a default namespace). `current-context` picks which one is used.
2. **DNS.** The server name in the URL is resolved to an IP (skipped if the URL is already an IP). Failure: `no such host`.
3. **TCP.** kubectl opens a connection to the API server port (6443, or 443 behind a load balancer): SYN, SYN-ACK, ACK. A firewall drop shows as `i/o timeout`; nothing listening shows as `connection refused`.
4. **TLS and CA verification.** Handshake with SNI. The server sends its certificate. kubectl checks that the certificate chain is signed by the CA in kubeconfig, that the server name or IP is in the certificate's SAN list, and that it is not expired. Failures: `x509: certificate signed by unknown authority`, `valid for X, not Y`, `expired`. (This also protects against someone impersonating the API server.)
5. **Authentication.** Over the encrypted channel kubectl proves who it is: a client certificate (the CN becomes the user name, O becomes groups) or a bearer token (ServiceAccount JWT, OIDC token). Failure: `401 Unauthorized`.
6. **Discovery and request.** kubectl learns which API kinds exist (`GET /api`, `/apis`, cached in `~/.kube/cache`), validates your YAML, and sends a `PATCH`/`POST` for the object.
7. **API server pipeline.** Authorization (RBAC: can this user do this verb on this resource?) → mutating admission → schema validation → validating admission. Failure: `403 Forbidden` or an admission webhook denial.
8. **etcd.** The object is stored in etcd and the API returns 200/201. Controllers, the scheduler and kubelets then react by watching (see the Kubernetes chapter).

**Debug in this order:**
```bash
kubectl config current-context ; kubectl config view --minify      # which cluster, user?
getent hosts API_HOST                                              # DNS
nc -vz API_HOST 6443                                               # TCP
openssl s_client -connect API_HOST:6443 -showcerts </dev/null      # TLS, certificate, CA
kubectl -v=8 get pods                                              # shows each HTTP call
kubectl auth can-i create deployments -n NS                        # RBAC
kubectl get --raw /readyz?verbose                                  # API server health
```
**Connects to:** the DNS, TCP and TLS steps are the same as `curl https://...` (Networking chapter, question 2). Authentication and authorization are API features; the network steps are plain Linux networking.

### What is the difference between authentication, authorization and admission?
**Authentication**: who are you (certificate, token). **Authorization**: are you allowed (RBAC rules). **Admission**: should this object be accepted or changed (defaults, policies, quotas, security rules). Order: authN → authZ → admission → etcd.

### What is a CA and why does kubeconfig contain one?
A Certificate Authority is the trusted signer. The cluster's API server certificate is signed by the cluster CA; kubeconfig carries the CA certificate so kubectl can verify the server is genuine. `kubectl --insecure-skip-tls-verify` skips this check and should never be used in production.

### What does `kubectl get pods` do differently from `apply`?
Same connection steps 1 to 5, then a `GET /api/v1/namespaces/NS/pods` and formatting of the response. With `-w` it keeps a long-lived **watch** connection and streams changes.

## 2. `uptime` and how do you measure system performance?

![uptime and performance measurement](./img/qb-basics-uptime.svg)

*Figure B3: reading uptime, then measuring each resource (USE) and each service (golden signals).*

{/* notes:qb-basics-uptime */}
**Notes for this figure**

- Quick order: uptime -&gt; dmesg -T | tail -&gt; vmstat 1 -&gt; mpstat -P ALL 1 -&gt; pidstat 1 -&gt; iostat -xz 1 -&gt; free -h -&gt; sar -n DEV 1 -&gt; top. Find the saturated resource, then the process.
- Uptime facts: uptime -p (pretty), cat /proc/uptime (seconds), who -b or last reboot (when it booted). Uptime resetting means a reboot or crash.
- Always compare with a baseline ("what is normal for this box?") and with the time something changed.
- Availability maths: 99.9% = about 43 minutes downtime per month; 99.99% = about 4.4 minutes. SLI = what you measure, SLO = the target, SLA = the contract.
- Latency numbers to remember: memory ~100 ns, SSD ~100 microseconds, same-datacentre round trip ~0.5 ms, cross-continent ~100 ms.

{/* /notes */}

### What does `uptime` show?
Current time, how long the machine has been up, number of logged-in users, and the **load average** over the last 1, 5 and 15 minutes. Example: `up 41 days, 3:12, 2 users, load average: 6.20, 3.10, 1.40`.
Other ways: `uptime -p` (pretty), `cat /proc/uptime` (seconds), `who -b` and `last reboot` (when it booted). A small uptime means a recent reboot or crash.

### How do you read the load average?
Load is the average number of tasks **running or waiting to run, plus tasks in uninterruptible sleep (usually waiting for disk)**. Compare it with the CPU count (`nproc`): about 1.0 per core means fully busy; well above means queueing. Trend: 1-minute higher than 15-minute means it is getting worse. High load with idle CPU points to I/O wait (`vmstat` `wa` and `b` columns, `iostat -x`).

### How do you measure the performance of a server?
Use the **USE method** for every resource: **U**tilisation (how busy), **S**aturation (queueing/waiting), **E**rrors.
- **CPU:** `top`/`mpstat -P ALL 1` (us, sy, idle, wa, st); saturation: load > cores, `vmstat` `r`, PSI; errors: throttling.
- **Memory:** `free -h` (look at *available*), `vmstat 1` (si/so = swapping), `dmesg` for OOM kills.
- **Disk:** `iostat -xz 1` (`%util`, `await`, `aqu-sz`), `df -h` and `df -i`, `dmesg` for I/O errors.
- **Network:** `sar -n DEV 1`, `ip -s link` (drops/errors), `ss -s`, `nstat` (retransmits).
Then find the process: `pidstat 1`, `top`, `iotop`. Compare with a baseline: what is normal for this host?

### How do you measure the performance of a service?
The **four golden signals**: **latency** (p50/p95/p99, not just the average; split successes from errors), **traffic** (requests/second), **errors** (5xx rate, timeouts), **saturation** (queue depth, headroom). A shorter form is **RED**: Rate, Errors, Duration. Tools: Prometheus + Grafana, application metrics, load tests (`wrk`, `hey`, `k6`), `curl -w` timings.

### What are SLI, SLO, SLA, and what does 99.9% mean?
SLI = the measurement (e.g. fraction of requests under 300 ms). SLO = the internal target (99.9% over 30 days). SLA = the contract with penalties. 99.9% allows about 43 minutes of downtime a month; 99.99% about 4.4 minutes. The **error budget** is the allowed failure (0.1%); spend it on releases, stop releases when it is gone.

### What is a good first minute on a slow server?
`uptime` → `dmesg -T | tail` → `vmstat 1` → `mpstat -P ALL 1` → `pidstat 1` → `iostat -xz 1` → `free -h` → `sar -n DEV 1` → `top`. Then explain which resource is saturated and which process causes it.

## 3. Other basic flows

### How does an SSH connection work?
TCP to port 22 → both sides agree on versions and algorithms → key exchange creates a session key (encrypted from here) → the client checks the **server host key** against `~/.ssh/known_hosts` (first time: trust on first use; changed key = warning) → client authenticates (public key: the server sends a challenge that only the private key can sign; or password) → a shell or command runs in a session. Debug: `ssh -vvv user@host`; common failures: permission denied (key not in `authorized_keys`, wrong user, wrong file modes: `~/.ssh` 700, keys 600), connection timed out (firewall), host key changed.

### What happens when you type `ls` in a shell?
The shell parses the line (expands variables, globs, quotes), finds `ls` (builtin? alias? else search each directory in `$PATH`), calls `fork()` to clone itself, the child calls `execve("/bin/ls")`, the kernel loads the program, it runs and writes to standard output (file descriptor 1), exits with a status the parent collects with `wait()`; `echo $?` shows it (0 = success).

### What is TLS and how does a certificate chain work?
TLS gives encryption and server identity. The server presents a certificate (its public key, names in the SAN field, validity dates) signed by an intermediate CA, which is signed by a root CA the client already trusts. The client verifies the chain, the name and the dates, then both sides derive a shared session key. Check: `openssl s_client -connect host:443 -servername host`, `openssl x509 -noout -dates -subject -ext subjectAltName`. Expired certificates and missing intermediates are the top causes of failures. In Kubernetes, kubeadm certificates last one year (`kubeadm certs check-expiration`).

### What is a load balancer health check and why does it matter?
The balancer probes each backend (TCP connect or HTTP path) and only sends traffic to healthy ones. Wrong path, wrong port or a slow startup makes all backends "unhealthy" and causes 502/503. In Kubernetes the same idea is the **readiness probe**.

### What does each HTTP status family mean?
2xx success; 3xx redirect; 4xx client problem (400 bad request, 401 not authenticated, 403 not allowed, 404 not found, 429 rate limited); 5xx server problem (500 error, 502 bad gateway: upstream sent garbage or closed, 503 unavailable/no backend, 504 gateway timeout: upstream too slow).

## 4. Numbers and names to remember

| Thing | Value |
|---|---|
| SSH / DNS / HTTP / HTTPS | 22 / 53 (UDP and TCP) / 80 / 443 |
| Kubernetes API server / etcd client / etcd peer | 6443 / 2379 / 2380 |
| kubelet API / kube-proxy health / NodePort range | 10250 / 10256 / 30000-32767 |
| VXLAN / BGP / NTP | UDP 4789 / TCP 179 / UDP 123 |
| Exit codes | 0 ok, 1 error, 2 misuse, 126 not executable, 127 not found, 130 Ctrl-C, 137 SIGKILL (often OOM), 139 segfault, 143 SIGTERM |
| Signals | 1 HUP (reload), 2 INT, 9 KILL (cannot be caught), 15 TERM (graceful), 18 CONT, 19 STOP |
| Process states | R running, S sleeping, D uninterruptible I/O, T stopped, Z zombie |
| Default MTU | 1500 (VXLAN overlay about 50 less) |
| Pod restart back-off | 10 s doubling to 300 s |
| Node NotReady grace / pod eviction default | about 40 s / 300 s |
| TCP default SYN retries | 6 (about 127 s before giving up) |

Remember the pattern: **name** (DNS) → **route** (IP) → **connect** (TCP) → **secure** (TLS) → **identify** (auth) → **allow** (RBAC/firewall) → **do the work** (app). Almost every basic question is one of these steps.
