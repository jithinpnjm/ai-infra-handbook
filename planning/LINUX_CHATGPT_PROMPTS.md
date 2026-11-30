# ChatGPT prompt list: Linux prelim subtopic images

Workflow: paste TEMPLATE + one line below into ChatGPT, save the JPG into ~/Downloads/GPT-AI-INFRA-IMAGES/ using the FILE name shown, tell Claude "insert" and it goes to static/img/linux-prelims/ and into the chapter at the HEAD shown.
Already done: 01 boot stages, 02 processes, 05 systemd.

## TEMPLATE (paste first, every time)
Create ONE highly detailed, colourful infographic, landscape 16:9, polished cheat-sheet style like a professional engineering poster. Dark navy title bar with the chapter tag and subtopic title, a Goal box top right, 8 to 10 rounded coloured panels with small icons and mini diagrams, a flow or architecture diagram, a Practical Commands terminal panel (dark background, real commands with short comments), a Troubleshooting panel (symptom, cause, where to look), and a Key Takeaways bar at the bottom. Large readable text, exact spelling and exact command syntax, consistent colour coding, no overlapping, no filler. Technically accurate for Linux on servers and AI/GPU nodes. Topic:

## Prompts (FILE | CHAPTER | HEAD | topic)
- **03-firmware-bios-uefi.jpg** | 01 boot | HEAD: `### 2. Firmware: BIOS, UEFI and the hardware settings that matter`
  Topic: Linux Boot and Processes, Subtopic: Firmware BIOS vs UEFI: POST, MBR and BIOS boot partition, GPT and EFI System Partition, NVRAM boot entries, efibootmgr, Secure Boot, field diagnostics
- **04-grub-boot-loader.jpg** | 01 boot | HEAD: `### 3. The boot loader`
  Topic: Linux Boot and Processes, Subtopic: GRUB 2: stages and core.img, grub.cfg vs /etc/default/grub, update-grub / grub2-mkconfig, kernel command line, grub rescue, reinstalling GRUB on BIOS and UEFI
- **06-kernel-startup.jpg** | 01 boot | HEAD: `### 4. The kernel starts`
  Topic: Linux Boot and Processes, Subtopic: Kernel start-up: decompress, early init, dmesg, kernel command line (root=, quiet, console=), built-in vs modules, handing over to init, kernel panic causes
- **07-initramfs.jpg** | 01 boot | HEAD: `### 5. The initial RAM filesystem (initramfs)`
  Topic: Linux Boot and Processes, Subtopic: initramfs: why it exists, what it contains, flow from GRUB to switch_root, dracut/update-initramfs/lsinitramfs, failure: cannot find root
- **08-boot-troubleshooting.jpg** | 01 boot | HEAD: `### 7. Diagnosing and repairing boot problems`
  Topic: Linux Boot and Processes, Subtopic: Boot troubleshooting and recovery: symptom to stage table, rescue and emergency modes, single-user, chroot repair from live ISO, journalctl -b -1, fstab mistakes
- **09-process-monitoring.jpg** | 01 boot | HEAD: `### 3. Looking at processes from outside`
  Topic: Linux Boot and Processes, Subtopic: Observing processes: ps, top/htop, pstree, /proc/PID files, lsof, strace, states R S D T Z, finding zombies and D-state hangs
- **10-job-control-priority.jpg** | 01 boot | HEAD: `### 6. Priority: `nice`, `ionice`, CPU affinity`
  Topic: Linux Boot and Processes, Subtopic: Job control, nice/ionice, CPU affinity (taskset) and ulimit/prlimit limits
- **11-memory-overview.jpg** | 02 memory | HEAD: `### 1. Memory at a glance`
  Topic: Linux Memory and CPU, Subtopic: Memory at a glance: virtual vs physical, page cache, anonymous memory, free -h, /proc/meminfo, available vs free
- **12-oom-killer.jpg** | 02 memory | HEAD: `### 5. The OOM killer`
  Topic: Linux Memory and CPU, Subtopic: Reclaim and the OOM killer: kswapd, swap, oom_score, oom_score_adj, dmesg evidence, cgroup OOM, exit 137
- **13-numa-hugepages.jpg** | 02 memory | HEAD: `### 7. NUMA in practice`
  Topic: Linux Memory and CPU, Subtopic: NUMA and huge pages: nodes, numactl, numastat, local vs remote access, THP vs explicit huge pages
- **14-cpu-scheduler.jpg** | 02 memory | HEAD: `### 2. The Linux scheduler`
  Topic: Linux Memory and CPU, Subtopic: CPU scheduler (CFS/EEVDF): run queue, load average, context switches, steal, vmstat/mpstat/pidstat, throttling
- **15-cgroups.jpg** | 02 memory | HEAD: `### 5. Control groups: the idea`
  Topic: Linux Memory and CPU, Subtopic: cgroups v2: hierarchy, controllers (cpu, memory, io, pids), memory.max, cpu.max, systemd slices, Kubernetes requests and limits mapping
- **16-paths-links-inodes.jpg** | 03 files | HEAD: `### 5. Links: hard and symbolic`
  Topic: Linux Files and Storage, Subtopic: Inodes, hard links, symlinks, file types and ls -l fields, stat
- **17-disks-partitions-fs.jpg** | 03 files | HEAD: `### 3. Partitioning`
  Topic: Linux Files and Storage, Subtopic: Disks to filesystems: block devices, MBR vs GPT, partitioning tools, mkfs, mount, fstab, lsblk, blkid
- **18-mount-fstab-lvm.jpg** | 03 files | HEAD: `### 5. Mounting`
  Topic: Linux Files and Storage, Subtopic: Mounting, fstab options, bind mounts, LVM layers PV VG LV, df vs du, inode exhaustion
- **19-fs-check-repair.jpg** | 03 files | HEAD: `### 7. Checking and repairing filesystems`
  Topic: Linux Files and Storage, Subtopic: Filesystem check and repair: fsck, journaling, read-only remount, xfs_repair, dmesg evidence
- **20-raid-nvme.jpg** | 03 files | HEAD: `### 3. Software RAID with `md``
  Topic: Linux Files and Storage, Subtopic: md RAID levels and NVMe: mdadm, /proc/mdstat, degraded array recovery, NVMe namespaces, nvme-cli, smartctl
- **21-disk-performance.jpg** | 03 files | HEAD: `### 5. Disk performance: the method`
  Topic: Linux Files and Storage, Subtopic: Disk performance method: iostat -x fields (await, util, aqu-sz), iotop, blktrace idea, fio basics, reading the numbers
- **22-device-files-udev.jpg** | 04 devices | HEAD: `### 6. udev: from hardware events to device files`
  Topic: Linux Devices and Syscalls, Subtopic: Device files, sysfs, udev: from hardware event to /dev node, udevadm, rules, lspci, lsusb, driver binding
- **23-elf-address-space.jpg** | 04 devices | HEAD: `### 3. The process address space`
  Topic: Linux Devices and Syscalls, Subtopic: ELF and process address space: text/data/bss/heap/stack, /proc/PID/maps, shared libraries, ldd, ld.so
- **24-syscalls-strace.jpg** | 04 devices | HEAD: `### 4. System calls`
  Topic: Linux Devices and Syscalls, Subtopic: System calls: user vs kernel mode, common syscalls, strace -f -tt -e, reading strace output, errno values
- **25-systemctl-operations.jpg** | 05 systemd | HEAD: `### 3. Operating systemd: `systemctl``
  Topic: Linux systemd, Subtopic: systemctl operations: status, enable, mask, daemon-reload, Restart= policies, failed units, exit codes
- **26-targets-dropins.jpg** | 05 systemd | HEAD: `### 5. Overriding units: drop-ins`
  Topic: Linux systemd, Subtopic: Targets and drop-ins: multi-user.target, systemctl edit, override.conf, Wants/Requires/After
- **27-journald-logging.jpg** | 05 systemd | HEAD: `### 12. Journald and `journalctl``
  Topic: Linux systemd, Subtopic: journald and logging: journalctl -u -b -p --since, persistent journal, rsyslog, logrotate
- **28-time-cron-timers.jpg** | 05 systemd | HEAD: `### 9. Timers: the cron replacement`
  Topic: Linux systemd, Subtopic: Time and scheduling: chrony vs NTP, timedatectl, cron syntax, systemd timers vs cron
- **29-users-permissions.jpg** | 06 security | HEAD: `### 3. File permissions: read, write, execute`
  Topic: Linux Users, Permissions and Security, Subtopic: Users, groups and permissions: rwx bits, octal, umask, setuid/setgid/sticky, ACLs getfacl/setfacl, sudo
- **30-pam-capabilities.jpg** | 06 security | HEAD: `### 4. Capabilities: splitting root into pieces`
  Topic: Linux Users, Permissions and Security, Subtopic: PAM, capabilities, seccomp, SELinux/AppArmor and SSH hardening overview
- **31-namespaces.jpg** | 07 containers | HEAD: `### 1. A container is not a kernel object`
  Topic: Linux Containers: namespaces (pid, mnt, net, user, uts, ipc, cgroup) plus cgroups plus OverlayFS, what a runtime does, lsns, nsenter, unshare
- **32-use-method.jpg** | 08 performance | HEAD: `### 6. The USE method`
  Topic: Linux Performance Troubleshooting, Subtopic: USE method and the 60-second checklist: uptime, dmesg, vmstat, mpstat, pidstat, iostat, free, sar, ss, top
- **33-perf-bpf.jpg** | 08 performance | HEAD: `### 6. perf`
  Topic: Linux Performance Tools, Subtopic: perf, flame graphs, eBPF/bpftrace, tool coverage map
- **34-modules-sysctl.jpg** | 09 modules | HEAD: `### 2. Working with modules`
  Topic: Linux Kernel Modules and sysctl: lsmod, modprobe, modinfo, DKMS, /etc/modprobe.d, sysctl -a, /etc/sysctl.d persistence
- **35-shell-redirection.jpg** | 10 shell | HEAD: `### 6. Standard streams, redirection and pipes`
  Topic: Linux Shell: stdin/stdout/stderr, redirection, pipes, exit status, quoting and expansion rules
- **36-text-tools.jpg** | 10 shell | HEAD: `### 4. Slicing, ordering and counting: `cut`, `tr`, `sort`, `uniq`, `wc`, `head`, `tail``
  Topic: Linux Text Processing: grep, sed, awk, cut, sort, uniq, xargs, find, with one worked log-analysis pipeline
- **37-ssh.jpg** | 10 shell | HEAD: `### 1. How SSH works`
  Topic: SSH: handshake, key pairs, authorized_keys, ssh-agent, config file, scp/rsync, tmux sessions, tunnels
