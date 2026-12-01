---
id: "ph-linux-01"
title: "Boot and processes"
sidebar_label: "1. Boot and processes"
sidebar_position: 1
description: "How a Linux machine boots, and how processes, signals, limits and resource monitoring work."
---
# Boot and processes

> **Purpose:** Build a working mental model and know where to look first during an incident. This is the interview-level overview; use the full Linux chapters for deep implementation and tuning.

## 1.14 Boot: firmware, GRUB, kernel, initramfs

### 1. The big picture

![The seven Linux boot stages from firmware to login, with artifacts, timeline, commands and symptoms](/img/linux-prelims/01-linux-boot-stages.jpg)
*Figure: the seven boot stages, what each hands over, the boot artifacts, a typical timeline, and symptoms mapped to stages.*
**Interview answer (30–45 seconds).** Linux boot is a chain of hand-offs: firmware (BIOS/UEFI) selects a boot entry; GRUB loads the kernel and initramfs with the kernel command line; the kernel initialises CPU, memory and drivers, then uses the initramfs to discover and mount the real root filesystem; it starts PID 1 (normally systemd), which brings up targets and services until the host is usable. The key diagnostic skill is identifying the *last successful hand-off*, then inspecting only the next stage.

### 2. Firmware: BIOS, UEFI and the hardware settings that matter

![Firmware BIOS versus UEFI: POST, MBR and GPT, EFI System Partition, NVRAM entries, efibootmgr, Secure Boot and field diagnostics](/img/linux-prelims/03-firmware-bios-uefi.jpg)
*Figure: BIOS versus UEFI, the boot flow, NVRAM entries, Secure Boot, commands and troubleshooting.*
The first stage of boot happens before Linux exists. Long before any kernel code runs, the machine's firmware has already tested the memory, woken the devices and decided what to start. When a node will not boot at all, this is where the story begins.
```bash
[ -d /sys/firmware/efi ] && echo "UEFI boot" || echo "legacy BIOS boot"
efibootmgr -v                       # boot entries, order, paths; add -t/-n/-o to change timeout/next-boot/order
sudo efibootmgr -n 0003             # boot entry 3 only on the next reboot (handy for one-time PXE or rescue)
lsblk -f | grep -i vfat; findmnt /boot/efi; ls /boot/efi/EFI
sudo mokutil --sb-state             # is Secure Boot enabled?
bootctl status 2>/dev/null          # systemd-boot view (if used)
```

### 6. `init`: the first user-space process

![init, the first user-space process: PID 1, orphan reaping, systemd and containers](/img/linux-prelims/06a-init-pid1.jpg)
*Figure: what PID 1 does, orphan reaping, systemd as init, init in containers and what happens if it dies.*
The kernel has one job left, and it is the smallest and most important one. It starts a single program, `/sbin/init`, or the program named by `init=`. If that fails, the kernel tries several standard locations. It panics if none of them works.

### 7. Diagnosing and repairing boot problems

![Boot troubleshooting and recovery: symptom to stage to fix, rescue modes, chroot repair and fstab mistakes](/img/linux-prelims/08-boot-troubleshooting.jpg)
*Figure: symptom to boot stage to fix, rescue and emergency modes, live ISO chroot repair and fstab pitfalls.*
The moment a node will not boot, it is tempting to start changing things. Resist that, because every change you make without a note hides the cause a little further. Follow the same routine every time, because it stops you changing too much at once.

### How it fails

Each item below is a failure you can meet on a real node. The item names the symptom and the usual cause, then the commands that confirm it.
1. **The machine boots into the old kernel after an update.** The default entry may be `GRUB_DEFAULT=saved`, or the update did not regenerate the config. Run `update-grub`, check `grub-editenv list`, and compare `/proc/cmdline` with `uname -r`.

**Common failure patterns**
1. **The machine boots into the old kernel after an update.** The default entry may be `GRUB_DEFAULT=saved`, or the update did not regenerate the config. Run `update-grub`, check `grub-editenv list`, and compare `/proc/cmdline` with `uname -r`.
2. **The new kernel has no GPU.** The DKMS build may have failed because headers were missing or the driver was too old. Secure Boot may reject the module. Or the initramfs lacks `blacklist` handling, so `nouveau` grabbed the device. Check with `dkms status`, `dmesg | grep -i nvidia` and `mokutil --sb-state`.
3. **`/boot` is full, the kernel install is half-done, or the initramfs is missing.** Remove old kernels, reinstall, and run `update-initramfs -u -k all`.
4. **A `fstab` typo, or a removed disk, makes the boot hang for 90 seconds and land in emergency mode.** Use UUIDs and `nofail`, and test with `mount -a`.
5. **The root UUID changed** after you re-created the filesystem or cloned it. The GRUB entry and `fstab` need updates, and the initramfs holds `root=` information too.

## 1.8 Processes, signals and job control

### 1. What the kernel does for processes

![Linux processes: lifecycle, states, signals, memory layout, limits and troubleshooting](/img/linux-prelims/02-linux-processes.jpg)
*Figure: process lifecycle, anatomy, states, signals, limits, commands and common production problems.*
#### The operating system in one picture

### 2. What a process is

![What a process is: PID, address space, states, fork and exec, threads](/img/linux-prelims/02a-what-is-a-process.jpg)
*Figure: what a process is: identity, memory, file descriptors, states, fork and exec, threads.*
Suppose a colleague asks you to look at "the thing that is eating the node". You run `ps`, and you get a wall of numbers with one line per something. Before any of those numbers can mean anything, you need a clear idea of what one of those somethings is.

### 3. Looking at processes from outside

![Observing processes with ps, top, pstree, /proc and lsof, process states, zombies and D-state hangs](/img/linux-prelims/09-process-monitoring.jpg)
*Figure: process tools, states, /proc layout, zombies and D-state hangs, with commands and troubleshooting.*
You now have the model. The next skill is observation: given a real machine and a real complaint, how do you see what is actually happening instead of guessing? Every tool in this section reads the same kernel bookkeeping, and each one reads it from a different angle.

### 4. Signals

![Linux signals: SIGTERM, SIGKILL, SIGHUP, handlers and kill](/img/linux-prelims/04a-signals.jpg)
*Figure: common signals, default actions, handlers, kill usage and what cannot be caught.*
Picture a moment every Linux user meets eventually. A long job is running in your terminal, and you press Ctrl-C. Sometimes the program stops at once, and sometimes it ignores you completely. Another time you press Ctrl-Z by accident, and the shell reports `Stopped` instead of ending the job. Both keys did the same kind of thing: each sent the program a short message, and the program decided how to respond. That message is a signal.

### How it fails

Most cluster failures in this chapter come down to a handful of patterns. When you see a symptom, find it below. Each item gives the symptom, then the cause, and then the fix you can apply.
1. **`kill -9` does nothing.** The process is in `D` state, which means it is waiting on the kernel. Typical causes are a hung NFS or Lustre mount, a dying disk, or a GPU in error. Fix the resource. As a last resort, reboot. To find such processes, run `ps axo stat,pid,wchan,comm | grep '^D'`.

**Common failure patterns**
1. **`kill -9` does nothing.** The process is in `D` state, which means it is waiting on the kernel. Typical causes are a hung NFS or Lustre mount, a dying disk, or a GPU in error. Fix the resource. As a last resort, reboot. To find such processes, run `ps axo stat,pid,wchan,comm | grep '^D'`.
2. **A process "cannot be killed" but shows `Z`.** It is already dead, and its parent has not called `wait()`. Restart or signal the parent. In containers, make PID 1 a reaping init.
3. **Orphans after the login node closes your session.** The job received `SIGHUP`. Use `tmux`, `nohup`, `setsid`, or submit the job to the scheduler.
4. **`Too many open files`.** The `nofile` limit is too low, and the default soft limit is 1024. Raise `LimitNOFILE` for a service, `limits.conf` for a login, or `--ulimit nofile` for a container. Check the current state with `ls /proc/PID/fd | wc -l` and `/proc/PID/limits`.
5. **`Cannot allocate memory` when pinning for RDMA or GPU.** The `memlock` limit is too low. Set it to unlimited with `limits.conf`, with `LimitMEMLOCK=infinity`, or with `--ulimit memlock=-1:-1` in a container.

## What to be able to explain
- Explain the main components and the order in which work flows through them.
- Describe one common failure and how you would narrow it down using evidence.
- Name the first few commands or logs you would inspect, and explain what each tells you.
- Connect the concept to a Linux host, container, Kubernetes node or GPU workload where relevant.
