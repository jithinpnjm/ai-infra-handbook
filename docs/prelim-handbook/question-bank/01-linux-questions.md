---
id: "qb-01"
title: "Linux question bank"
sidebar_label: "1. Linux"
sidebar_position: 1
description: "Interview questions and answers on Linux boot, processes, memory, disk, the kernel packet path and troubleshooting, with figures."
---

# Linux question bank

## Figures to memorise

![How a received packet moves through the Linux host](./img/qb-linux-rx.svg)

*Figure L1: receive path. NIC, NAPI, XDP, sk_buff, tc, netfilter PREROUTING, routing decision, INPUT or FORWARD, socket.*

![Sending and forwarding a packet in Linux](./img/qb-linux-tx-fwd.svg)

*Figure L2: send path and forward path. The same netfilter hooks, in a different order.*

![Linux troubleshooting by resource](./img/qb-linux-troubleshoot.svg)

*Figure L3: troubleshooting by resource (CPU, memory, disk, network).*

![Linux boot stages and failures](./img/qb-linux-boot.svg)

*Figure L4: boot stages and where each fails.*

## A. Packets in the Linux kernel

### 1. Walk me through what happens when a packet arrives at a Linux host.
The NIC DMAs the frame into a ring buffer and raises an interrupt. The kernel switches to polling (NAPI) in a softirq, builds an `sk_buff`, and may merge segments (GRO). Optional hooks run first: XDP (earliest, in the driver) and tc ingress. Then netfilter PREROUTING runs (raw, conntrack, mangle, nat/DNAT). The routing decision asks: is the destination one of my addresses? If yes, INPUT chain, then the TCP/UDP layer finds the socket by the 4-tuple, puts data in its receive buffer and wakes the process (epoll). If no and `ip_forward=1`, it goes FORWARD, then POSTROUTING (SNAT), qdisc and out of a NIC. If forwarding is off, it is dropped. See Figure L1.
**Connects to:** a Kubernetes node is exactly this forwarding box. kube-proxy Service rules are PREROUTING DNAT; masquerade is POSTROUTING SNAT.

### 2. Where do iptables / netfilter hooks sit, and in what order?
Received for this host: PREROUTING, INPUT. Forwarded: PREROUTING, FORWARD, POSTROUTING. Sent by this host: OUTPUT, POSTROUTING. Tables (raw, mangle, nat, filter) decide what each rule may do. DNAT belongs before routing (PREROUTING/OUTPUT); SNAT after (POSTROUTING). conntrack tracks connections so replies are un-NATed automatically.

### 3. What is conntrack and when does it hurt?
A kernel table of connection state used by NAT and stateful firewalls. When it fills (`nf_conntrack: table full, dropping packet` in dmesg) new connections time out randomly while old ones work. Check `conntrack -S`, `conntrack -L | wc -l`, `sysctl net.netfilter.nf_conntrack_max`. Kubernetes nodes with many short connections hit this.

### 4. A process sends data with `send()`. What happens in the kernel?
The syscall moves from user to kernel mode and copies the data into the socket send buffer. TCP segments it (sequence numbers, congestion window), IP picks the route and source address, OUTPUT and POSTROUTING run, the qdisc queues it, the driver DMAs it to the NIC (with TSO/GSO offload). ARP/NDP resolves the next-hop MAC first if needed.

### 5. What does the host do with a packet whose destination is not its own?
Drops it unless `net.ipv4.ip_forward=1`. With forwarding on, it routes it by longest prefix match, decrements TTL, and sends it out. This is why enabling forwarding is the first step of any router, NAT box or Kubernetes node.

### 6. How do you see where packets are dropped?
In order: `ip -s link` (interface errors/drops), `ethtool -S eth0` (rx_dropped, rx_missed), `cat /proc/net/softnet_stat` (softirq drops), `nstat -az | grep -i drop`, `iptables -L -v -n` (rule counters), `conntrack -S`, `tc -s qdisc` (queue drops), and `tcpdump` on both sides to see which hop loses it.

## B. Boot and systemd

### 7. Describe the Linux boot process.
Firmware (UEFI/BIOS) runs POST and finds a boot device, loads the bootloader (GRUB), which loads the kernel and initramfs. The kernel initialises CPUs, memory and drivers, runs the initramfs (a tiny root filesystem that loads the drivers needed to find the real root), mounts `/` and starts PID 1 (systemd). systemd reaches a target (e.g. `multi-user.target`), starting services. See Figure L4.
**Debug:** `journalctl -b -1` (previous boot), `systemctl --failed`, `systemd-analyze blame`, `dmesg -T`. Rescue: boot to rescue target, remount read-write, fix `/etc/fstab`, rebuild initramfs, reinstall GRUB.

### 8. A server will not boot: "cannot find root". What do you check?
That is the initramfs stage: it cannot see the root device. Likely a wrong `root=` or UUID on the kernel command line, a missing storage driver in the initramfs, a changed disk name, or a broken `/etc/fstab`. From rescue media: mount the root, `chroot`, regenerate the initramfs (`update-initramfs -u` or `dracut -f`), fix GRUB (`grub-mkconfig`, `grub-install`).

### 9. What is systemd and how do you work with units?
PID 1: starts and supervises services, mounts, timers and targets. `systemctl status|start|stop|restart|enable|disable|mask|daemon-reload svc`. Unit files live in `/usr/lib/systemd/system` (packages) and `/etc/systemd/system` (yours; drop-ins via `systemctl edit`). `Restart=on-failure` auto-restarts; `After=`/`Requires=` set ordering and dependencies. Logs: `journalctl -u svc -f`, `-S "10 min ago"`, `-p err`.
**Connects to:** kubelet and containerd are systemd services. A "NotReady" node often means one of them is failed: `systemctl status kubelet containerd`.

### 10. How do systemd timers differ from cron?
Timers are units (`foo.timer` triggers `foo.service`), log to the journal, support `Persistent=true` (run missed jobs after downtime) and dependencies. Cron is simpler and per-user. Check with `systemctl list-timers`.

## C. Processes and signals

### 11. What is a process, and how do you inspect one?
An instance of a program: PID, memory map, open files, state, parent. `ps -ef`, `pstree -p`, `top`/`htop`, `/proc/PID/{status,cmdline,fd,maps,limits,cgroup,ns}`, `lsof -p PID`, `strace -p PID -f`. States: R running, S sleeping, D uninterruptible (usually I/O; cannot be killed), T stopped, Z zombie (finished, parent has not reaped it).

### 12. What is a zombie and how do you remove it?
A dead child whose parent has not called `wait()`. It uses no memory, only a PID slot. Fix the parent (or kill the parent so init reaps the child). **In containers:** PID 1 must reap children, which is why `tini` / `--init` exists.

### 13. SIGTERM vs SIGKILL vs SIGHUP?
SIGTERM (15) asks politely and can be handled (graceful shutdown). SIGKILL (9) cannot be caught. SIGHUP (1) often means reload config. SIGINT (2) is Ctrl-C. Exit code = 128 + signal: 143 = SIGTERM, 137 = SIGKILL, 139 = SIGSEGV.
**Connects to:** `kubectl delete pod` sends SIGTERM, waits `terminationGracePeriodSeconds` (30s), then SIGKILL. Exit 137 in `describe pod` = killed, often OOM.

### 14. What is load average?
The average number of tasks running or waiting (including D state) over 1, 5 and 15 minutes. Compare with the core count. High load with idle CPU means tasks wait on I/O; check `vmstat 1` (`wa`, `b` columns) and `iostat -x 1`.

## D. Memory

### 15. `free -h` shows little free memory. Is that a problem?
No. Linux uses spare RAM as page cache. Look at **available**, not free. Trouble is: `available` near zero, swap in/out (`vmstat si/so`), or OOM kills in dmesg.

### 16. How does the OOM killer decide?
When memory cannot be reclaimed, the kernel picks a victim using `oom_score` (more memory used = higher, adjustable with `oom_score_adj`) and sends SIGKILL. Evidence: `dmesg -T | grep -i "killed process"`. Inside a cgroup, hitting `memory.max` triggers an OOM kill for that cgroup only.
**Connects to:** pod `limits.memory` becomes `memory.max`; `OOMKilled` / exit 137 in Kubernetes is this event. Node memory pressure triggers kubelet eviction before the kernel OOM.

### 17. What is virtual memory, and what is the difference between VSZ and RSS?
Each process sees its own address space; the kernel maps pages to physical RAM on demand through page tables. VSZ is the address space reserved; RSS is what is actually resident in RAM. Big VSZ alone is not a leak.

### 18. NUMA and huge pages: why do they matter?
On multi-socket servers, memory attached to the local CPU is faster than remote memory. `numactl --hardware`, `numastat`. Huge pages (2 MB / 1 GB) cut page-table overhead for databases and GPU workloads. Kubernetes exposes this through topology manager and hugepages resources.

## E. Disk and filesystems

### 19. `df` says 40% used but writes fail with "No space left on device". Why?
Inodes exhausted (`df -i`), or a deleted file is still held open by a process (`lsof +L1`; restart the process), or a quota/reserved blocks. Also check the filesystem went read-only after errors (`mount | grep ro,`; `dmesg`).

### 20. Explain the layers from disk to file.
Block device (`/dev/nvme0n1`) → partition table (GPT) → optional LVM/RAID → filesystem (ext4/xfs, made with `mkfs`) → mounted at a path (`mount`, `/etc/fstab`). Tools: `lsblk`, `blkid`, `findmnt`, `df -h`. Bad `fstab` entries are a classic boot failure: use `nofail` for non-critical mounts.
**Connects to:** a PersistentVolume is a block device or network filesystem that CSI formats and mounts, then bind-mounts into the pod.

### 21. How do you tell if the disk is the bottleneck?
`iostat -x 1`: high `%util` and `await`, long `aqu-sz`; `iotop`/`pidstat -d` to find the process; `vmstat` `wa`. Compare against what the device can do (`fio`). On cloud, also check provisioned IOPS/throughput limits.

### 22. Hard link vs symbolic link?
A hard link is another name for the same inode (same filesystem, survives deleting the original). A symlink is a small file holding a path (can cross filesystems, can dangle). `ls -li`, `stat`.

## F. Containers in the kernel (see also the Docker chapter)

### 23. What are namespaces and cgroups?
Namespaces limit what a process sees: pid, net, mnt, uts, ipc, user, cgroup (and time). Cgroups limit what it uses: cpu, memory, io, pids. A container is one process with both, plus an overlay rootfs, dropped capabilities and a seccomp filter. Inspect: `lsns`, `ls -l /proc/PID/ns`, `nsenter -t PID -n ip a`, `/sys/fs/cgroup/...`. See the container figure in the Docker chapter.

### 24. CPU limit vs CPU request: what actually happens?
A **request** sets relative weight (`cpu.weight`) under contention and is the scheduler's bookkeeping. A **limit** sets a hard quota (`cpu.max` like `50000 100000` = 0.5 CPU). Exceeding it **throttles** the process (it is paused until the next period), it is not killed. Symptom: latency spikes with low average CPU; `cat cpu.stat` shows `nr_throttled`.

## G. Everyday troubleshooting

### 25. The 60-second checklist on a slow server.
`uptime` (load trend), `dmesg -T | tail` (OOM, I/O errors), `vmstat 1` (r, b, si/so, us/sy/wa/st), `mpstat -P ALL 1` (one hot core?), `pidstat 1` (who), `iostat -xz 1` (disk), `free -h`, `sar -n DEV 1` / `ss -s` (network), `top`. Then follow the resource that is saturated. See Figure L3.

### 26. How do you find what is using a port or a file?
`ss -tulpn | grep :8080` (listener and PID), `lsof -i :8080`, `fuser -v /path`, `lsof +D /dir`.

### 27. A service is "active" but not reachable. Order of checks?
Is it listening (`ss -tlnp`)? On the right address (127.0.0.1 vs 0.0.0.0)? Local firewall (`iptables -S`, `nft list ruleset`, `ufw status`)? Route and reverse-path filter (`ip route get`)? Then from the client: `curl -v`, `nc -vz`, `tcpdump` on the server to see whether packets arrive and replies leave.

### 28. How do you debug a hung process?
`cat /proc/PID/status` (state), `cat /proc/PID/stack` or `wchan`, `strace -p PID -f` (stuck syscall), `lsof -p PID`, `perf top -p PID`. A process in `D` state is stuck in the kernel (often NFS or a failing disk) and cannot be killed.

### 29. Permissions: what do `rwx`, setuid and sudo mean?
rwx for user/group/other (files: read/write/execute; directories: list/modify/enter). `chmod 640`, `chown user:group`. setuid runs a program as its owner. `sudo -l` shows allowed commands. ACLs: `getfacl`/`setfacl`. Capabilities split root power into pieces (`NET_BIND_SERVICE`, `NET_ADMIN`).

### 30. Text-tool one-liners worth remembering.
```bash
grep -rn "error" /var/log/app/ | head          # search
awk '{print $1}' access.log | sort | uniq -c | sort -rn | head   # top IPs
journalctl -u myapp --since "1 hour ago" -p err
find / -xdev -type f -size +500M 2>/dev/null   # big files
ss -tan | awk '{print $1}' | sort | uniq -c    # TCP states
tail -f log | grep --line-buffered ERROR
```
