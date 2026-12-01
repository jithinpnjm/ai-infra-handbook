---
id: "ph-linux-05"
title: "systemd, logging, time and cron"
sidebar_label: "5. systemd, logs and time"
sidebar_position: 5
description: "systemd units, targets, timers and journald; logging, log rotation, time synchronisation and cron."
---
# systemd, logging, time and cron

> **Purpose:** Build a working mental model and know where to look first during an incident. This is the interview-level overview; use the full Linux chapters for deep implementation and tuning.

## Interview quick pass

**systemd (30–45 sec).** PID 1 manages units and their dependencies. A unit's `Wants/Requires` describe dependency relationships; `After/Before` describe ordering, not requirement. Targets group units into system states. Use drop-ins for local overrides rather than editing vendor unit files, then `systemctl daemon-reload` and verify the effective unit.

**Logs and time (30 sec).** The journal records structured events; query by boot, unit, priority and time. Reliable incident timelines require correct time synchronisation (chrony or systemd-timesyncd), UTC-aware timestamps and consistent clocks across nodes.

**First checks:** `systemctl --failed`, `systemctl status UNIT`, `systemctl cat UNIT`, `systemctl show UNIT`, `journalctl -b -u UNIT`, `journalctl -p warning..alert -b`, `timedatectl`, `chronyc tracking`.

## 1.15 systemd: units, targets, timers, journald

### 1. What systemd is

![systemd as the control plane of Linux user space: unit types, precedence, lifecycle, commands and troubleshooting](/img/linux-prelims/05-systemd-control-plane.jpg)
*Figure: systemd unit types, file precedence and drop-ins, lifecycle, journald, daily commands and boot-time troubleshooting.*
**systemd** is the init system and service manager on most mainstream Linux distributions. It runs as PID 1 (chapter 1.14), supervises service processes in cgroups, mounts filesystems, manages sessions, and can activate services through sockets, timers, paths and devices. Related components provide logging (`journald`), device management (`udevd`), DNS (`resolved`), time synchronisation (`timesyncd`) and network configuration (`networkd`).

### 2. Units

Suppose you want systemd to do something: run a daemon, mount a disk, watch a file. Everything systemd manages is a **unit**. Each unit is described by a **unit file**, written in an INI-like syntax derived from the XDG desktop-entry format. Sections are marked in `[Brackets]`, settings are `Key=value` lines, and `#` or `;` starts a comment. Once you know the unit types in the table below, most of the rest of this chapter becomes easier to follow. You will meet these names in almost every unit file you write.
The full list and options live in `systemd.unit(5)` and the per-type manual pages (`systemd.service(5)`, `systemd.exec(5)`, `systemd.socket(5)`, `systemd.timer(5)`, `systemd.mount(5)`, `systemd.slice(5)`, `systemd.resource-control(5)`, `systemd.kill(5)`, `systemd.special(7)`). Read the table first, then open the manual page for the type you are working with. And if you edit a unit, you should know which file systemd will read.

### 3. Operating systemd: `systemctl`

![systemd unit types, systemctl, dependencies, ordering and drop-in overrides](/img/linux-prelims/31a-systemctl-deps-dropins.jpg)
*Figure: unit types, systemctl essentials, Wants/Requires vs After/Before, and drop-in overrides.*
Picture a node that came up wrong: one unit is failed, one service will not stay up, and you do not yet know which file is involved. Most of your day-to-day work with systemd happens through one command, `systemctl`. The commands below cover the tasks you will repeat most often, from listing failed units to changing a unit's enablement, so keep them somewhere you can find them.

### 4. Dependencies and ordering

You add `Wants=B` to a unit, reboot, and A still starts before B every time. Two ideas control how systemd starts units, and they are easy to confuse, so let us pin both down early. **Requirement dependencies** say what else must also start. **Ordering dependencies** say in which order units start, once both of them are going to start.
This is the sentence worth memorising. By themselves, `Requires=` and `Wants=` do not order anything. Both units start in parallel. To start A after B and also pull B in, you need two settings. One is `Wants=B`, or `Requires=B`. The other is `After=B`.
```ini
# sudo systemctl edit containerd.service      -> creates /etc/systemd/system/containerd.service.d/override.conf
[Unit]
After=nvidia-fabricmanager.service nvidia-persistenced.service
Wants=nvidia-fabricmanager.service nvidia-persistenced.service
```

### How it fails

Most failures in this chapter come from a few habits, and the twenty items below are the ones that come up most often. Each one gives the symptom and the first thing to check. If you hit one of these, start with the first check listed. Read each item as a question you can ask about your own node.
1. **The unit was edited but still behaves the old way.** Either `daemon-reload` was skipped, the file sits in the wrong directory, or a drop-in overrides it. Check with `systemctl cat`, then run `daemon-reload` and `restart`.

**Common failure patterns**
1. **The unit was edited but still behaves the old way.** Either `daemon-reload` was skipped, the file sits in the wrong directory, or a drop-in overrides it. Check with `systemctl cat`, then run `daemon-reload` and `restart`.
2. **You assumed ordering from `Requires=` or `Wants=`.** Both start in parallel, so add `After=`.
3. **A hard dependency cascades a failure.** A login or the whole node becomes unavailable because an optional service failed. Prefer `Wants=`.
4. **The service works in a shell but not as a unit.** The environment, user, working directory, limits, sandbox (`PrivateTmp`, `ProtectSystem`), SELinux context or `PATH` differ. Reproduce it with `systemd-run --pty -p User=...`, and read `journalctl -xeu`.
5. **`Type=simple` is used for a program that daemonises.** systemd thinks the service died when the parent exits. The service goes inactive even though the daemon runs, and it gets restarted or killed. Use `forking` with `PIDFile=`, or run the program in the foreground.

## 1.16 Logging, time synchronisation, cron and batch jobs

### 1. System logging

![System logging, searching logs and log rotation](/img/linux-prelims/52a-logging.jpg)
*Figure: syslog/rsyslog, /var/log, searching logs and logrotate.*
It is three in the morning and a node has started misbehaving. The first thing you want to know is what it logged. Most programs report what they are doing to a system logger, and on Linux that has traditionally been the syslog service. A program calls `syslog()`, or it writes to `/dev/log`, which is a Unix datagram socket. The syslog daemon then sorts each message and sends it to files, the console, logged-in users, a database or another machine.
```text
Aug 19 17:59:48 duplex sshd[484]: Server listening on 0.0.0.0 port 22.
```

### 2. Searching and monitoring logs

A job slows down, or a node drops out of the cluster, and you need the right slice of the journal quickly. The full set of options is in chapter 1.15, section 12, so this section sticks to the questions you ask most often. The table pairs each question with the filter that answers it.
One detail is easy to miss. `-S` accepts a relative time such as `-4h`, or an absolute one such as a date. Use `-p` to filter by severity, where 0 is the most severe and 7 the least.

### 3. Rotating logs

Text logs grow without limit, so something has to trim them, and that job falls to log rotation. Rotation splits a log into a series of chunks. On a typical host you might find `auth.log` as the current file, with `auth.log.1`, `.2.gz` and `.3.gz` behind it. Deleting the oldest lines from the front of a file is impractical, so rotation renames files instead. It deletes the oldest file, shifts each number up, renames the current file to `.1`, and creates a fresh empty file.
Distributions run `logrotate` once a day, either from a cron job or from a systemd timer called `logrotate.timer`. The global settings live in `/etc/logrotate.conf`, and each package adds its own file in `/etc/logrotate.d/`. Here is an example for Slurm logs:

### 5. Final notes on logging

A log line is only useful if someone, or something, can read it later without asking you what it means. Treat logging as a pipeline, not as a file on a disk. Standardise formats where you can, using JSON lines with a consistent schema. Keep time in UTC, and put a request or job ID in every message. Avoid multi-line stack traces, because they break line-based shippers, and use the shipper's multiline parser if you must log them. Never rely on a human tailing a file. Finally, remember the trust model: the sender's claim about who it is can be false unless the transport authenticates it.
Trust is the last piece, and the oldest version of it was no trust at all. The original syslog had no authentication to speak of. A server simply believed the machine or program it heard from. Logs also travelled without encryption, which left them open to snooping on networks with strict security needs.

### How it fails

Most of these failures show up as a symptom long before anyone suspects the cause. Each item below names a failure and its fix.
1. Disk fills up from logs. Unrotated application or container logs, a missing `copytruncate`, a deleted but open log, or an unbounded journal can each cause it. Set limits and rotation everywhere, and consider a separate `/var/log` filesystem or a quota.

**Common failure patterns**
1. Disk fills up from logs. Unrotated application or container logs, a missing `copytruncate`, a deleted but open log, or an unbounded journal can each cause it. Set limits and rotation everywhere, and consider a separate `/var/log` filesystem or a quota.
2. Logs are lost on reboot when the journal lives only in memory. Use persistent storage, and ship logs off the node.
3. Messages go missing when journald or rsyslog rate limits drop a burst, when UDP syslog drops packets, or when a forwarder dies. Use reliable transport and queues, and raise the limits.
4. Messages appear twice when journald forwards to rsyslog, which also reads the journal. Pick one path.
5. Timestamps look wrong, or logs arrive out of order, after clock skew or mixed time zones. Use UTC and NTP.

## What to be able to explain
- Explain the main components and the order in which work flows through them.
- Describe one common failure and how you would narrow it down using evidence.
- Name the first few commands or logs you would inspect, and explain what each tells you.
- Connect the concept to a Linux host, container, Kubernetes node or GPU workload where relevant.
