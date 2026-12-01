---
title: "Linux Prelims — Infographic Index"
sidebar_label: "Infographic Index"
sidebar_position: 11
description: "Verified map of Linux infographic assets to their handbook chapters."
---

# Linux Prelims — Infographic Index

This index maps the Linux chapter illustrations to their source sections. The image files are committed under `static/img/linux-prelims/` and referenced by the chapters at `/img/linux-prelims/<filename>`.

## How to use the posters without repeating yourself

- **One canonical overview per concept.** Use the broad overview poster for the first mental model; do not repeat the same end-to-end diagram in later posters.
- **Deep dives must add a distinct layer.** A follow-up poster should explain a specific mechanism, diagnostic workflow or failure mode—not redraw the whole overview.
- **Read the chapter once, then revise from the poster.** The poster is a recall aid, not a second copy of the chapter.
- **If two posters teach the same thing, consolidate.** Keep the clearer canonical image and remove the duplicate Markdown reference; do not preserve repetition just to increase poster count.
- **Cross-chapter references should be links, not duplicate posters.** For example, PID 1 is introduced in the boot chapter and explained operationally in the systemd chapter.
- **Boot sequence:** `01-linux-boot-stages.jpg` is the only end-to-end overview. Firmware, GRUB, kernel startup, initramfs, PID 1 and recovery posters are stage-specific references; they should not each redraw the full boot chain. The boot chapter now links systemd operations to chapter 1.15 instead of repeating its unit-management guide.
- **Memory observation:** the duplicate `11c-observe-tune-memory.jpg` reference was removed. The process chapter's `11a-resource-monitoring.jpg` remains because it focuses on per-process resource observation rather than memory tuning.

## Chapter-to-image map

### Boot and processes

[Open chapter](./01-boot-and-processes.md)

- [The seven Linux boot stages from firmware to login, with artifacts, timeline, commands and symptoms](/img/linux-prelims/01-linux-boot-stages.jpg)
- [Firmware BIOS versus UEFI: POST, MBR and GPT, EFI System Partition, NVRAM entries, efibootmgr, Secure Boot and field diagnostics](/img/linux-prelims/03-firmware-bios-uefi.jpg)
- [GRUB 2 boot flow, grub.cfg versus /etc/default/grub, kernel command line, rescue and reinstall](/img/linux-prelims/04-grub-boot-loader.jpg)
- [Kernel start-up: boot flow, command line options, built-in versus modules, dmesg and kernel panic](/img/linux-prelims/06-kernel-startup.jpg)
- [initramfs purpose, contents, flow from GRUB to switch_root, tools and cannot find root troubleshooting](/img/linux-prelims/07-initramfs.jpg)
- [init, the first user-space process: PID 1, orphan reaping, systemd and containers](/img/linux-prelims/06a-init-pid1.jpg)
- [Boot troubleshooting and recovery: symptom to stage to fix, rescue modes, chroot repair and fstab mistakes](/img/linux-prelims/08-boot-troubleshooting.jpg)
- [Linux processes: lifecycle, states, signals, memory layout, limits and troubleshooting](/img/linux-prelims/02-linux-processes.jpg)
- [What a process is: PID, address space, states, fork and exec, threads](/img/linux-prelims/02a-what-is-a-process.jpg)
- [Observing processes with ps, top, pstree, /proc and lsof, process states, zombies and D-state hangs](/img/linux-prelims/09-process-monitoring.jpg)
- [Linux signals: SIGTERM, SIGKILL, SIGHUP, handlers and kill](/img/linux-prelims/04a-signals.jpg)
- [Shell job control and resource limits: jobs, fg, bg, nohup, ulimit, prlimit](/img/linux-prelims/10c-jobcontrol-limits.jpg)
- [Job control, nice and ionice priority, taskset CPU affinity and ulimit limits with commands and troubleshooting](/img/linux-prelims/10-job-control-priority.jpg)
- [First resource monitoring: CPU time, memory and I/O per process with top, ps, pidstat, /proc, iostat and vmstat](/img/linux-prelims/11a-resource-monitoring.jpg)

### Memory and CPU

[Open chapter](./02-memory-and-cpu.md)

- [Linux memory at a glance: virtual versus physical, page cache, anonymous memory, free -h and /proc/meminfo](/img/linux-prelims/11-memory-overview.jpg)
- [Virtual memory, paging, overcommit and memory hardware](/img/linux-prelims/11b-virtual-memory-hw.jpg)
- [Reclaim and the OOM killer: kswapd, swap, oom_score, cgroup OOM, exit code 137 and dmesg evidence](/img/linux-prelims/12-oom-killer.jpg)
- [Observing memory and tuning parameters](/img/linux-prelims/11c-observe-tune-memory.jpg)
- [NUMA and huge pages: nodes, numactl, numastat, local versus remote access, THP versus explicit huge pages](/img/linux-prelims/13-numa-hugepages.jpg)
- [Huge pages, THP and memory in cgroups, containers and GPU workloads](/img/linux-prelims/13b-hugepages-cgroup-mem.jpg)
- [CPU basics and observing CPUs: cores, threads, load, run queue, iowait, steal](/img/linux-prelims/14b-cpu-basics-observe.jpg)
- [The Linux scheduler: run queues, load average, context switches, steal time, cgroup CPU control and diagnostic flow](/img/linux-prelims/14-cpu-scheduler.jpg)
- [cgroups v2: hierarchy, controllers, systemd slices and Kubernetes requests and limits mapping](/img/linux-prelims/15-cgroups.jpg)
- [cgroups v2 by hand and the CPU controller: weight, quota, throttling](/img/linux-prelims/15b-cgroups-v2-cpu-controller.jpg)
- [Systemd, Docker, Slurm and the cgroup tree](/img/linux-prelims/16a-cgroup-tree.jpg)
- [Kubernetes and cgroups: QoS classes, requests and limits mapped to cgroup files, throttling and OOM](/img/linux-prelims/16b-k8s-cgroups.jpg)

### Files and storage

[Open chapter](./03-files-and-storage.md)

- [Paths, file types, inodes and timestamps](/img/linux-prelims/40a-paths-types-inodes.jpg)
- [Inodes, hard links, symlinks, file types, ls -l fields and stat](/img/linux-prelims/16-paths-links-inodes.jpg)
- [Disks and their behaviour, and creating filesystems](/img/linux-prelims/41a-disks-mkfs.jpg)
- [From disks to filesystems: block devices, MBR versus GPT, partitioning, mkfs, UUIDs, fstab and safe change checklist](/img/linux-prelims/17-disks-partitions-fs.jpg)
- [Mounting, fstab, bind mounts, LVM, df versus du and inode exhaustion](/img/linux-prelims/18-mount-fstab-lvm.jpg)
- [Inside a filesystem: superblock, inodes, journal, extents, and the read path](/img/linux-prelims/42a-inside-fs-readpath.jpg)
- [Filesystem check and repair with fsck and xfs_repair, journaling, read-only remount and md RAID degraded recovery](/img/linux-prelims/19-fs-check-raid.jpg)
- [Filesystem performance, tuning and tools](/img/linux-prelims/43a-fs-perf-tuning-tools.jpg)
- [LVM and md software RAID](/img/linux-prelims/44a-lvm-raid.jpg)
- [NVMe in depth and block-layer tools](/img/linux-prelims/45a-nvme-block-tools.jpg)
- [Disk performance method: iostat columns, iotop, fio, NVMe health and latency tracing](/img/linux-prelims/21-disk-performance.jpg)

### Devices and syscalls

[Open chapter](./04-devices-and-syscalls.md)

- [Device files, common /dev nodes and sysfs](/img/linux-prelims/46a-device-files-sysfs.jpg)
- [procfs, sysctl, hardware inventory and driver binding](/img/linux-prelims/47a-procfs-inventory-drivers.jpg)
- [Device files, sysfs, procfs and udev: event flow, rules, udevadm, lspci, lsusb and driver binding](/img/linux-prelims/22-device-files-udev.jpg)
- [From keystroke to main(): fork, exec, loader and the process address space](/img/linux-prelims/48a-process-address-space.jpg)
- [ELF, process address space, shared libraries, system calls and strace](/img/linux-prelims/23-elf-syscalls-strace.jpg)
- [System calls, shared libraries and strace in practice](/img/linux-prelims/49a-syscalls-libs-strace.jpg)

### systemd, logging and time

[Open chapter](./05-systemd-logging-and-time.md)

- [systemd as the control plane of Linux user space: unit types, precedence, lifecycle, commands and troubleshooting](/img/linux-prelims/05-systemd-control-plane.jpg)
- [systemd unit types, systemctl, dependencies, ordering and drop-in overrides](/img/linux-prelims/31a-systemctl-deps-dropins.jpg)
- [systemd targets and timers](/img/linux-prelims/50a-targets-timers.jpg)
- [systemd resource control, slices, host protection and debugging with systemd-analyze](/img/linux-prelims/30a-systemd-resource-debug.jpg)
- [journald and logging, time synchronisation and cron versus systemd timers](/img/linux-prelims/27-journald-time-cron.jpg)
- [System logging, searching logs and log rotation](/img/linux-prelims/52a-logging.jpg)
- [Time on Linux, NTP/chrony and cron](/img/linux-prelims/51a-time-cron.jpg)

### Users, permissions and security

[Open chapter](./06-users-permissions-and-security.md)

- [Users, groups and managing accounts](/img/linux-prelims/53a-users-groups.jpg)
- [Users, groups and file permissions: rwx, octal, umask, setuid, ACLs and sudo](/img/linux-prelims/29-users-permissions.jpg)
- [ACLs, process identity, setuid and sudo](/img/linux-prelims/54a-acl-setuid-sudo.jpg)
- [Security model, PAM and SELinux vs AppArmor](/img/linux-prelims/55b-security-pam-mac.jpg)
- [Linux capabilities and seccomp](/img/linux-prelims/55a-capabilities-seccomp.jpg)
- [SSH hardening and security failure modes](/img/linux-prelims/55c-ssh-hardening-failures.jpg)

### Containers on Linux

[Open chapter](./07-containers-on-linux.md)

- [Linux namespaces: pid, net, mnt, uts, ipc, user, cgroup and how containers use them](/img/linux-prelims/38a-namespaces.jpg)
- [PID, user, UTS, IPC, cgroup and time namespaces](/img/linux-prelims/56b-pid-user-uts-ns.jpg)
- [Mount namespaces, OverlayFS and network namespaces](/img/linux-prelims/56a-mount-overlay-netns.jpg)
- [Container runtime flow, observing and failure modes](/img/linux-prelims/56c-runtime-observe-failures.jpg)

### Performance and troubleshooting

[Open chapter](./08-performance-and-troubleshooting.md)

- [Performance methodology: USE method and the 60-second checklist](/img/linux-prelims/57a-perf-methodology.jpg)
- [Performance tools: sar, perf, BPF and choosing a tool](/img/linux-prelims/57b-perf-tools.jpg)

### Kernel modules and sysctl

[Open chapter](./09-modules-and-sysctl.md)

- [Kernel modules, DKMS and sysctl: lifecycle, persistent config and tuning](/img/linux-prelims/36a-modules-sysctl.jpg)

### Shell, text and SSH

[Open chapter](./10-shell-text-and-ssh.md)

- [Shell basics: terminal, command anatomy, survival kit and help](/img/linux-prelims/58a-shell-basics.jpg)
- [Shell expansion, quoting and exit status](/img/linux-prelims/58b-expansion-exit-status.jpg)
- [Standard streams, redirection, pipes, exit status and text tools grep sed awk](/img/linux-prelims/35-shell-text-pipelines.jpg)
- [Environment, PATH, history and understanding errors](/img/linux-prelims/58c-env-history-errors.jpg)
- [Regular expressions, grep and text tools: cut, sort, uniq, sed, awk, find, xargs](/img/linux-prelims/37a-text-tools.jpg)
- [SSH: handshake, keys, agent, config, tunnels, file transfer and tmux](/img/linux-prelims/35b-ssh-tmux.jpg)

## Review status

- Image references are checked against the repository's `static/img/linux-prelims/` directory on this branch.
- Chapter mapping is based on the Markdown references, not on a claim that every image has passed a visual/technical audit.
- Visual review should focus first on concepts with multiple related posters (boot, processes, memory/cgroups, filesystems, systemd and security). Remove genuine duplicates; retain a sequence only where each poster covers a different depth or diagnostic task.
- Before publishing, run the Docusaurus build and check that all image URLs resolve.

