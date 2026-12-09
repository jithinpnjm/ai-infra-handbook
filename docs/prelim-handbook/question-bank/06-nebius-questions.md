---
id: "qb-06"
title: "Nebius interview question bank (simplified)"
sidebar_label: "6. Nebius prelims, simplified"
sidebar_position: 6
description: "The Nebius Senior SRE preparation volume reduced to short questions and answers: the loop, Linux triage, Kubernetes and GPU failures, Terraform, PromQL traps, coding and incidents."
---

# Nebius interview question bank (simplified)

This is the long Nebius volume (7 chapters, about 120,000 words) cut down to questions you can answer out loud. If an answer feels thin, the full chapter is in **7. Nebius prelims** and is named at the end of each section.

![The Nebius loop and what to prepare](./img/qb-nebius-loop.svg)

*Figure B1: the loop, and the kind of task inside the technical interviews.*

{/* notes:qb-nebius-loop */}
**Notes for this figure**

- Behaviour they ask for (from the official page): say your thought process aloud, ask for a hint when needed,
- offer alternative solutions, review your code before submitting, adjust gracefully if the problem changes.
- Method for every question: clarify -&gt; hypothesis -&gt; cheapest check -&gt; evidence -&gt; fix -&gt; prevent.
- Order of attack on any broken system: what changed? -&gt; is it user-visible? -&gt; which resource or dependency? -&gt; logs and metrics -&gt; mitigate first, root-cause after.
- Nebius publishes no scoring rubric; reports from candidates vary from about 4 to 7 rounds and one week to three months.

{/* /notes */}

## The one routine for every question

1. **Clarify**: what is broken, since when, who is affected, what changed?
2. **Hypothesise** the likely layer (app, kernel, network, node, cluster, dependency).
3. **Cheapest check first**, saying why. Read evidence; do not guess.
4. **Mitigate** (roll back, drain, scale, fail over), then **find the root cause**, then **prevent** it.
5. Say all of it **aloud**. Ask for a hint if stuck. Review your answer before finishing.

## A. The loop and the role (chapters 20.1, 20.2)

### 1. What are the stages and what does Nebius say to do?
CV review (reply in about three business days) → recruiter call → three technical interviews of 60 to 90 minutes from different teams → a final hour with a team leader → offer discussion. In technical interviews: think aloud, ask for hints, offer alternatives, review your code before submitting, adapt if the problem changes.

### 2. Is there a published scoring rubric?
No. There are no weights or pass mark. Candidate reports vary (about 4 to 7 rounds; one week to three months), so treat them as a range. One report mentions a 30-minute production-incident "stress" stage that is not on the official page.

### 3. What does the role ask for, in three families?
**See** the system (telemetry, alerts, SLOs), **scale** it (autoscaling, Terraform, routing, cost) and **respond** when it breaks (failure modes, incidents, post-mortems). Core tools named together: Kubernetes, Prometheus, Grafana, Terraform. Nice to have: GPU-heavy inference (vLLM, Triton, Ray) and MLOps or model-hosting background.

### 4. How do you answer "which of these have you actually done?"
Separate what you can prove from what you only know. For each line in the posting, have one real example: what you did, the numbers, what broke, what you changed. Be honest about the gaps and say how you would learn them.

## B. Linux triage (chapters 20.3 to 20.6)

### 5. A box is slow and you have a shell. What do you do?
Ask the first questions (what makes you think there is a problem, did it ever perform well, what changed). Then the **60-second checklist** in order: `uptime`, `dmesg -T | tail`, `vmstat -SM 1`, `mpstat -P ALL 1`, `pidstat 1`, `iostat -sxz 1`, `free -m`, `sar -n DEV 1`, `sar -n TCP,ETCP 1`, `top`. Find which resource is saturated, then which process, then why.

### 6. Why can load average be high while CPUs are idle?
Linux counts tasks in uninterruptible sleep (state D, usually waiting for disk) in the load. So I/O wait raises load without using CPU. Also the 1-minute average lags: a new CPU hog takes about a minute to show; the `r` column in `vmstat` reacts at once.

### 7. What is PSI?
Pressure Stall Information, files under `/proc/pressure/{cpu,memory,io}` (Linux 4.20+). Each shows the percentage of time tasks were stalled, averaged over 10, 60 and 300 seconds. **some** = at least some tasks stalled; **full** = all non-idle tasks stalled. Rising pressure: the 10-second value above the 300-second one.

### 8. How do you prove CPU throttling in a container?
Read the cgroup v2 `cpu.stat`: `nr_periods`, `nr_throttled`, `throttled_usec`. Sample twice; a rising `throttled_usec` proves it. Example: a 1-CPU limit with five busy threads uses its 100 ms quota in 20 ms, then is throttled for 80 ms of every period.

### 9. Cgroup OOM kill vs node OOM kill?
The `oom-kill:` line in `dmesg` shows `constraint=CONSTRAINT_MEMCG` for a cgroup limit and `CONSTRAINT_NONE` for a whole-node OOM. A cgroup OOM only kills inside that container; a node OOM picks a victim by `oom_score`.

### 10. EMFILE vs ENFILE?
`EMFILE`: this process hit its open-file limit (`RLIMIT_NOFILE`; see `/proc/PID/limits`). `ENFILE`: the system-wide limit (`/proc/sys/fs/file-max`; `file-nr` shows use). `ulimit -n` in your shell does not describe a service started by systemd: read `/proc/PID/limits` of that process (or the unit's `LimitNOFILE`).

### 11. What do `socket:[N]` and `anon_inode:[eventpoll]` mean in `/proc/PID/fd`?
A socket (N is the inode, find it in `/proc/net/tcp`) and an epoll instance (a descriptor with no file behind it). Count descriptors with `ls /proc/PID/fd | wc -l`.

### 12. Why is `strace` risky on production, and what instead?
It stops the process at every syscall (ptrace), which slows it badly. For system-wide or low-overhead work use `perf`, `bpftrace`, or `strace -c` for a short summary.

### 13. Connection refused vs timeout?
**Refused**: a host answered with RST: it is up, nothing listens (or bind address wrong). **Timeout**: nobody answered: a packet or its reply was dropped (firewall, route, full queue). Default 6 SYN retries is about 127 seconds before Linux gives up.

### 14. What do Recv-Q and Send-Q show on a LISTEN socket in `ss`?
Recv-Q = connections waiting to be accepted; Send-Q = the accept queue limit. Recv-Q reaching Send-Q means new connections are dropped (the application is not calling `accept()` fast enough). The SYN backlog (half-open connections) is capped by `tcp_max_syn_backlog`; the accept queue by `somaxconn` and the application's backlog.

**Full chapters:** 20.3 to 20.6. See also the Linux and Networking chapters of this bank.

## C. The console round (chapter 20.7)

### 15. Find the client hammering the server from an access log.
```bash
awk '{print $1}' access.log | sort | uniq -c | sort -rn | head
```
`sort` must come **before** `uniq -c` because `uniq` only merges adjacent equal lines. Use `sort -n` for numbers (text sort puts 9.5 above 61.004).

### 16. How do you get the p95 latency by hand?
Sort ascending, count N, take the value at position ceil(0.95 × N) (nearest rank). Use `$NF` (the last field) for time when earlier fields contain spaces such as the user agent.

### 17. `Requires` vs `Wants` in systemd? A unit hit its start limit: what clears it?
`Requires=` is strict: if the dependency fails, this unit stops too. `Wants=` only asks and tolerates failure. After too many restarts the unit is blocked: fix the cause, then `systemctl reset-failed`.

### 18. A container exited with 137. What does that mean?
128 + 9 = SIGKILL. Usually the OOM killer, or a grace period that ran out so the runtime killed it. Check `OOMKilled` and `dmesg`.

**Full chapter:** 20.7.

## D. Coding round (chapters 20.8 to 20.10)

### 19. The routine for a coding problem?
Clarify → examples → brute force (say it aloud) → optimise → code → test by hand → state complexity. The brute force shows you can solve it and exposes what repeats, which is where the speed-up is. If stuck: trace the smallest example, ask whether a sort or hash map removes repeated work, solve a smaller version, ask for a specific hint.

### 20. Python tools for these problems?
`heapq` (min-heap; push negatives for a max-heap), `bisect_left/right` (sorted search), `collections.deque` (O(1) both ends: sliding windows, BFS), `Counter`, `defaultdict`. Strings: build with `''.join`. See the Python chapter of this bank.

### 21. Rate limiters: token bucket vs fixed window?
A fixed window resets its counter at the boundary, so a client can send the full limit just before and just after (double the limit). Sliding log is exact, sliding counter approximate, **token bucket** allows a burst up to the bucket size while enforcing the long-run rate: the right choice for a GPU endpoint that tolerates short bursts. A leaky bucket smooths output and rejects bursts.

### 22. LRU cache pitfalls?
Hash map + doubly linked list. Each node must store its **key**, otherwise when you evict the tail you cannot delete its map entry.

### 23. Complexity statements that impress.
Name the variables ("n lines, k distinct IPs"), cost per step, multiply, say average vs worst. `list.append` is amortised O(1); `list.insert(0, x)` is O(n): use `deque`. `s += piece` in a loop can be quadratic: use `join`. 99.9% availability is about 43 minutes of downtime a month.

**Full chapters:** 20.8 to 20.10.

## E. Kubernetes failure drills for GPU platforms (chapter 20.23)

### 24. A pod is Pending for ten minutes. Who owns it?
The **scheduler**: the pod never reached a kubelet. Read the `FailedScheduling` event: insufficient GPU/CPU/memory, taint not tolerated, node selector or affinity, unbound PVC. See Kubernetes chapter, question 29.

### 25. Why do GPU requests go in `limits`?
GPUs are requested through the device plugin as `nvidia.com/gpu` and are specified in `limits`. A limit alone is used as the request; both may be given if equal; a request alone is not allowed.

### 26. OOM kill or liveness kill?
`describe pod` → Last State. `OOMKilled` means the memory limit. A liveness kill shows `Unhealthy` and `Killing` events and no OOMKilled.

### 27. Restart back-off numbers?
Delay starts at 10 s, doubles, capped at 300 s, and resets after ten minutes of healthy running.

### 28. What happens to pods when a node stops sending heartbeats?
Ready becomes Unknown, `unreachable` taints appear, and by default the node controller waits five minutes before evicting; eviction is rate limited (0.1 nodes per second by default). Node-pressure eviction by the kubelet does **not** respect a PodDisruptionBudget or the grace period for hard thresholds.

**Full chapter:** 20.23.

## F. Terraform for resilient GPU clusters (chapter 20.24)

### 29. A plan says "0 to add, 0 to change, 1 to destroy" on a GPU node pool. Do you apply?
No. Find out **why** it will be destroyed. Renaming a resource key (e.g. `pool["gpu"]`) plans delete + create and can lose scarce nodes; a `moved` block keeps the object. Read the full plan, check the state, and apply only a change you can explain. Protect with `prevent_destroy` (note it does not stop you deleting the block from the code, and it blocks `terraform destroy`), plus a plan review gate.

### 30. Workspaces for staging vs production?
Poor idea: all workspaces share one backend and credentials and nothing in the code shows which is active (easy to destroy the wrong one). Use separate folders and backends.

### 31. What does the state lock protect, and a teammate wants `force-unlock`?
The lock serialises writes to the state so two runs cannot corrupt it. It does not stop two branches with different code applying in turn: apply shared environments only from main. Before `force-unlock`, confirm the other run is truly dead (check CI and who holds the lock).

**Full chapter:** 20.24.

## G. PromQL, Grafana and tracing traps (chapter 20.25)

### 32. The fifteen "what is wrong with this query" traps.

| Bad query | What is wrong | Fix |
|---|---|---|
| `rate(x[30s])` with 30 s scrape | one sample in range, empty result | range of at least 4 scrape intervals, e.g. `[2m]` |
| `irate(errors[5m]) > 1` | uses the last two samples, misses bursts, flaps | `rate(...[5m])` |
| `x - x offset 10m` | negative after a counter reset | `increase(x[10m])` |
| `rate(sum(x)[5m:1m])` | sum hides one pod's reset | `sum(rate(x[5m]))` (rate before sum) |
| `histogram_quantile(0.99, sum by (pod) (rate(b[5m])))` | dropped the `le` label: empty | `sum by (le)` |
| `avg(histogram_quantile(0.99, ...))` | average of p99s is meaningless | merge buckets, one quantile |
| `absent(up{job="vllm"})` | silent if one of two pods disappears | `count(up{job="vllm"}) < 2` |
| alert `queue > 500` with no `for` | pages on one spike | `for: 5m`, `keep_firing_for: 3m` |
| `waiting * on (pod) kube_pod_info` | many-to-one error | add `group_left (node)` |
| alert annotation uses `$labels.model` after `sum(...)` | aggregation dropped the label | `sum by (model)` |
| `increase(restarts[10m]) == 1` | extrapolated value is about 1.11 | `> 0` |
| `rate(x[5m]) offset 1h` | parse error | `rate(x[5m] offset 1h)` |
| `rate(gauge[5m])` | rate of a gauge is meaningless | `avg_over_time` / the gauge itself |
| `avg(kv_cache_usage)` | hides one saturated pod | `max(...)` |
| `avg(errors_rate / requests_rate)` | averages a ratio | sum both, then divide |

### 33. Alertmanager and recording-rule facts?
Defaults: `group_wait` 30 s, `group_interval` 5 min, `repeat_interval` 4 h. Recording rules are named `level:metric:operations`. `for` holds an alert pending; `keep_firing_for` keeps it firing after the condition clears. A `traceparent` header carries version, trace ID, parent ID and flags (the lowest bit = sampled).

**Full chapter:** 20.25.

## H. Post-mortems, on-call, incident leadership (chapter 20.27)

### 34. Roles in an incident?
Incident command, operations, communication, planning. **Only operations** changes the system; the commander holds any role not delegated.

### 35. When do you declare an incident?
A second team is needed, the outage is customer-visible, or the problem is unsolved after an hour of focused work.

### 36. Handing over command?
Say "You're now the incident commander, okay?" and stay until the successor clearly acknowledges; then tell everyone who is in charge.

### 37. What triggers a post-mortem and what makes it good?
User-visible downtime over a threshold, data loss, an on-call intervention such as a rollback, long resolution time, a monitoring failure. Sections: summary, impact, detection, timeline, root cause and trigger, what went well, what went poorly, where we got lucky, action items. Action types: **prevent, detect, mitigate**: without a *prevent* item you only described how to live with the failure. Make actions specific: not "improve monitoring" but "add a per-group TTFT p99 alert with a 2-minute window, owner, date".

### 38. "Tell me about an incident you led."
Three minutes: situation and impact in numbers, how you detected it, decisions you made under pressure (and why), the root cause, what you changed afterwards. Tell a story about **you**, not only about the system.

**Full chapter:** 20.27.

## Last-day checklist

- Say out loud: the packet path in Linux, how a pod is created, how a request reaches a pod through ingress, and what each of `exit 137`, `connection refused` and `Pending` means.
- Be ready with two real stories (an incident you led, something you automated) with numbers.
- Keep the routine: clarify, hypothesise, cheapest check, evidence, mitigate, prevent.
