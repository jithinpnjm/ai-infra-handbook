---
id: ph-01-linux
title: "1. Linux from boot to troubleshooting"
sidebar_label: "1. Linux"
sidebar_position: 1
description: "Linux basics to advanced in one flow: boot, processes, memory, storage, services, permissions, containers and performance troubleshooting."
---

# 1. Linux from boot to troubleshooting

## 1.1 The big picture

A Linux machine has three layers. Hardware at the bottom. The **kernel** in the middle, which owns the hardware and gives every program a safe, private view of it. **User space** on top: your shell, services and applications. A program never touches hardware directly. It asks the kernel through a **system call** (syscall), such as `read`, `write`, `open` or `fork`.

Almost everything in Linux is a **file**: regular files, directories, devices in `/dev`, kernel state in `/proc` and `/sys`. This is why the same few tools (`cat`, `grep`, `ls`) work everywhere.

## 1.2 How a machine boots

1. **Firmware** (BIOS or UEFI) tests the hardware and finds a boot device. On servers it can instead boot over the network (PXE).
2. The **bootloader** (GRUB) loads the kernel and an initial RAM filesystem (**initramfs**) into memory.
3. The **kernel** starts, detects hardware, and uses the initramfs to load the drivers it needs to find the real root disk.
4. The kernel mounts the real root filesystem and starts **PID 1**, which is `systemd`.
5. `systemd` starts services in dependency order until the target (for example `multi-user.target`) is reached.

Servers also have a **BMC** (baseboard management controller), a tiny separate computer on the board. It works when the main machine is off or hung. You reach it with IPMI or Redfish, and it gives power control, sensors and a remote console.

If a machine will not boot, ask which step failed. No disk found points to firmware or storage. A GRUB prompt points to the bootloader. A kernel panic on mount points to a driver missing from the initramfs or a bad root device.

## 1.3 Processes

A **process** is a running program with its own memory and file descriptors. A **thread** is a path of execution inside a process that shares its memory.

- `fork` copies a process, and `exec` replaces the copy with a new program. That is how a shell starts every command.
- Each process has a PID, a parent (PPID), an owner and a state.

| State | Meaning |
|---|---|
| R | Running or waiting for CPU |
| S | Sleeping, waiting for an event (normal) |
| D | Uninterruptible sleep, usually waiting on disk or network storage. Cannot be killed. |
| Z | Zombie: finished, but the parent has not collected its exit status |
| T | Stopped |

**Signals** are messages to a process. `SIGTERM` (15) asks it to exit cleanly. `SIGKILL` (9) cannot be caught and ends it at once. `SIGHUP` (1) often means reload configuration. `SIGINT` is Ctrl+C.

Useful commands:

```bash
ps aux --sort=-%cpu | head        # top CPU users
ps -eo pid,ppid,stat,cmd | less   # states and parents
top, htop                          # live view
kill -TERM PID ; kill -9 PID       # polite, then forceful
```

**Load average** is the average number of processes running or waiting to run (and, on Linux, those in D state). Read it against the number of CPUs from `nproc`. A load of 8 on 8 CPUs is full. A load of 8 on 64 CPUs is quiet. High load with low CPU use usually means processes are stuck waiting on disk or network.

## 1.4 Memory

Each process sees a private **virtual address space**. The kernel maps those addresses to real RAM pages through page tables. This gives isolation and lets the kernel overcommit memory.

- **Page cache**: free RAM holds recently read file data. This is why "used" memory looks high on a healthy server. Read `available` in `free -h`, not `free`.
- **Swap**: disk space used when RAM runs short. Heavy swapping makes everything slow.
- **OOM killer**: when memory runs out and cannot be reclaimed, the kernel kills a process to survive. Look for it with `dmesg -T | grep -i "out of memory"` or `journalctl -k`.
- **Cgroup limits**: a container or service with a memory limit is OOM-killed when it exceeds that limit, even if the host has free RAM. The container exit code is 137 (128 plus signal 9).
- **NUMA**: on multi-socket servers memory is closer to some CPUs than others. Cross-socket access is slower.
- **Huge pages**: bigger pages that reduce page-table overhead for large-memory programs.

Commands: `free -h`, `vmstat 1`, `cat /proc/meminfo`, `ps -eo pid,rss,cmd --sort=-rss | head`.

## 1.5 Storage and filesystems

The chain from application to disk is: application, **VFS** (the common filesystem layer), the filesystem (ext4 or XFS), the **block layer**, the device driver, then the disk.

- A **block device** (`/dev/sda`, `/dev/nvme0n1`) is raw storage. You partition it, put a filesystem on it with `mkfs`, then `mount` it. `/etc/fstab` lists mounts for boot.
- A filesystem stores data blocks plus **inodes**, which hold a file's metadata. You can run out of space (`df -h`) or out of inodes (`df -i`) independently.
- **Writeback**: writes go to the page cache first and reach disk later. `sync` forces them out. A crash can lose unsynced data.
- **LVM** lets you resize volumes. **RAID** combines disks for speed or redundancy.
- A **hard link** is another name for the same inode. A **symlink** is a file that points to a path.

Commands: `lsblk`, `df -h`, `df -i`, `du -sh *`, `mount`, `findmnt`, `iostat -x 1`.

Disk full but `du` shows less? A deleted file is still open by a process. Find it with `lsof +L1`.

## 1.6 Users, permissions and security

Every file has an owner, a group and permission bits for owner, group and others: read (4), write (2), execute (1). `chmod 640 file` means owner read-write, group read, others nothing. On a directory, execute means "may enter".

- `sudo` runs one command as root. Prefer it to logging in as root.
- **Capabilities** split root's power into small pieces, such as binding low ports, so a process needs only the piece it uses.
- **SELinux** and **AppArmor** add mandatory access rules on top of ordinary permissions.
- **SSH**: use key pairs, disable password login and root login, and keep `~/.ssh` at mode 700.

Commands: `id`, `ls -l`, `chmod`, `chown`, `sudo -l`, `getfacl`.

## 1.7 Services, logs and time

`systemd` manages services through **unit files**. A service unit says what to run, what it depends on, and how to restart it.

```bash
systemctl status nginx
systemctl start|stop|restart|reload nginx
systemctl enable --now nginx      # start now and at boot
systemctl list-units --failed
journalctl -u nginx -f            # follow a service's logs
journalctl -b -p err              # errors since boot
```

- **Timers** replace cron for scheduled jobs. `cron` still works with `crontab -e`.
- **journald** stores logs. `logrotate` keeps log files from filling the disk.
- Time must be correct: use `chrony` or NTP. Wrong time breaks TLS, logs and distributed systems. Check with `timedatectl` and `chronyc tracking`.

## 1.8 Devices and the kernel interface

- `/proc` shows processes and kernel state (`/proc/cpuinfo`, `/proc/PID/...`).
- `/sys` shows devices and drivers. `udev` creates device files in `/dev`.
- Kernel **modules** are drivers loaded on demand: `lsmod`, `modprobe`, `modinfo`.
- `sysctl` reads and sets kernel parameters, for example `sysctl net.ipv4.ip_forward`.
- `lspci` lists PCI devices (GPUs and network cards). `dmesg` shows kernel messages, including driver and hardware errors.
- Every process has **file descriptors** (0 input, 1 output, 2 error, then more). The limit is `ulimit -n`. "Too many open files" means you hit it.

## 1.9 What a container is

A container is a normal process with three Linux features applied:

- **Namespaces** give it a private view of processes (PID), network, mounts, hostname and users.
- **Cgroups** limit and account for its CPU, memory and I/O.
- A **layered filesystem** (OverlayFS) gives it its own root, built from image layers.

There is no separate kernel. All containers share the host kernel, which is why a kernel bug affects all of them. Tools: `runc` starts the process, `containerd` manages containers, and Docker or Kubernetes sit above them.

```bash
lsns                      # list namespaces
nsenter -t PID -n ip a    # enter a process's network namespace
cat /sys/fs/cgroup/...    # cgroup v2 limits
```

## 1.10 The performance method

Do not guess. Use the same order every time.

**The 60-second checklist:**

```bash
uptime                 # load trend
dmesg -T | tail        # kernel errors, OOM, disk errors
vmstat 1               # CPU, memory, swap, run queue
mpstat -P ALL 1        # per-CPU use
pidstat 1              # per-process CPU
iostat -xz 1           # disk latency and utilisation
free -h                # memory
sar -n DEV 1           # network throughput
ss -s                  # socket summary
top                    # overview
```

**USE method:** for each resource (CPU, memory, disk, network), check **U**tilisation (how busy), **S**aturation (is work queued), **E**rrors. Saturation is the signal people miss: a CPU at 100 percent with a long run queue is saturated. A disk with high `await` is saturated.

**Reading common cases**

| Symptom | Likely cause | Check |
|---|---|---|
| High load, low CPU | Waiting on I/O | `iostat -x`, D-state processes |
| High CPU, one process | Busy loop or heavy work | `pidstat`, `perf top`, `strace -p` |
| Slow, swap in use | Memory pressure | `free -h`, `vmstat` si/so |
| Process vanishes | OOM kill | `dmesg`, container exit 137 |
| "No space left" | Blocks or inodes full | `df -h`, `df -i`, `lsof +L1` |
| Cannot connect | Service, firewall or route | `ss -tlnp`, `curl`, `ip route` |

`strace -p PID` shows the syscalls a process makes. It is the fastest way to see what a hung process is waiting for.

## 1.11 Closing questions: answer aloud

1. Describe every step from power on to a login prompt.
2. A server has load 40 but CPU is idle. What do you check, in order?
3. A container keeps restarting with exit code 137. Why, and how do you confirm?
4. `df -h` says the disk is full but `du` cannot find the files. Explain.
5. What is the difference between a process, a thread and a container?
6. What do namespaces and cgroups each do?
7. A service will not start after a reboot. Which commands do you run?
8. What is the USE method, and why does saturation matter?
9. Why is "used memory" high on a healthy server?
10. How do you find what a hung process is waiting on?
