---
id: "ph-linux-04"
title: "Devices, /proc and system calls"
sidebar_label: "4. Devices and syscalls"
sidebar_position: 4
description: "Device files, sysfs, procfs, udev, and how a program runs: ELF, system calls, libraries and strace."
---
# Devices, /proc and system calls

> **Purpose:** Build a working mental model and know where to look first during an incident. This is the interview-level overview; use the full Linux chapters for deep implementation and tuning.

## Interview quick pass

**Device model (30 sec).** Linux exposes devices through driver interfaces: `/dev` provides device nodes, `sysfs` exposes the kernel device hierarchy and attributes, `procfs` exposes process/kernel state, and udev reacts to device events to create stable names and permissions. Prefer persistent identifiers (UUID, WWN, by-id) over enumeration names such as `/dev/sdX`.

**Program-to-kernel path (30 sec).** A process normally calls a library API; the library issues a system call, which crosses into kernel mode and invokes the relevant subsystem/driver. Use `strace` to see system calls and errors, `ltrace` for dynamic-library calls, and `readelf`/ `ldd` to inspect ELF dependencies (do not run `ldd` on untrusted binaries).

**Useful commands:** `lsblk -o NAME,TYPE,SIZE,FSTYPE,UUID,MODEL`, `udevadm monitor --kernel --udev`, `udevadm info --query=all --name=/dev/...`, `lspci -nnk`, `lsmod`, `strace -f -ttT -p PID`.

## 1.10 Devices, udev, sysfs and procfs

### 1. Device files: hardware as files

![Device files, common /dev nodes and sysfs](/img/linux-prelims/46a-device-files-sysfs.jpg)
*Figure: block vs character devices, major/minor, common device files and sysfs.*
Think about what a program must do to talk to a hard disk. One option is to learn that disk's own protocol. The other is to open a file and write bytes to it. The second is the Unix way, and Linux follows it, which is why so much of this chapter looks familiar.
```bash
echo blah > /dev/null      # the kernel's null driver accepts and discards the data
```

### 2. The common device files

Know the patterns that appear in incident logs; use lsblk, ls -l /dev and udevadm info for the actual device.
Network interfaces are not device nodes; they use the socket API and netlink. Paths such as /dev/shm, /dev/pts and /dev/mqueue are mount points, not hardware devices.

### 4. sysfs: the kernel's device model as a tree

**sysfs** (/sys) exposes the kernel's device model: devices, buses, classes, drivers and selected attributes. It is a virtual filesystem, not persistent storage. The same device can be viewed through /sys/devices (hardware hierarchy), /sys/bus, /sys/class and /sys/block (convenient links).
Some attributes are writable, but a write can change live hardware/kernel behaviour. Changes are usually not persistent and can disrupt production. Understand the attribute, record the old value, and use the owning configuration mechanism (udev, module options, kernel command line or a service) when persistence is required. Do not copy generic tuning values between hardware models.

### 8. Hardware inventory: PCI, USB, CPU, memory, firmware

Use the tool that matches the hardware layer; capture the output for fleet comparisons.
For GPU/NIC performance, compare PCIe LnkSta with LnkCap, check NUMA locality, and inspect nvidia-smi topo -m. NV# indicates NVLink connectivity; PIX/PXB/PHB describe PCIe paths; NODE/SYS indicate wider NUMA/socket paths. A slower-than-expected path can affect NCCL, RDMA and data movement.

### How it fails

Use this list when something breaks. Find the symptom you are seeing, read the cause it names, and check that cause before you change anything. Pattern matching is the fastest route to a diagnosis, and it is also the fastest route to the wrong one if you skip the check.
1. **A disk name changed after reboot, and `fstab` mounted the wrong disk.** The `sdX` names depend on order. Use UUIDs, labels, `by-id` links or LVM names instead.

**Common failure patterns**
1. **A disk name changed after reboot, and `fstab` mounted the wrong disk.** The `sdX` names depend on order. Use UUIDs, labels, `by-id` links or LVM names instead.
2. **`/dev/nvidia*` is missing, or it exists but `nvidia-smi` fails.** The module may not be loaded, or it may have failed. Secure boot, a kernel and driver mismatch, or a missing DKMS build can cause that. The nodes may not have been created, or the driver and library versions may disagree. Check `lsmod`, `dmesg`, `ls -l /dev/nvidia*` and `journalctl -k`.
3. **The GPU is visible on the host but invisible in the container.** The runtime may not be configured, because the toolkit is missing. The device nodes may not have been injected, or the device cgroup may deny them. The user may also lack permission on the node.
4. **A udev rule does nothing.** The rule may not match, so check it with `udevadm info -a` and `udevadm test`. The prefix order may be wrong, which lets a later vendor rule override yours. There may be a syntax error. The rules may not have been reloaded, or the events may not have been retriggered. The device may also have been created before the rule existed, in which case run `udevadm trigger`.
5. **Permissions reset to 0660 after a driver reload or reboot.** The cause is a `chmod` where a udev rule belongs.

## 1.11 How a program runs: system calls, libraries, ELF, strace and ldd

### 1. From keystroke to `main()`

![From keystroke to main(): fork, exec, loader and the process address space](/img/linux-prelims/48a-process-address-space.jpg)
*Figure: fork/exec/loader flow and the process address space, /proc/PID/maps.*
Suppose a program fails before it prints its first log line. None of your own code has run yet, so the fault must sit in the machinery that starts it. To find the broken step, you need the whole sequence in order. It starts when you type `./train` in a shell. The diagram below shows every hand-off, from the shell to the kernel, then to the dynamic linker, and finally to your program.

### 3. The process address space

A process has its own **virtual address space**. Typical regions include code, data/BSS, heap, memory-mapped files and shared libraries, thread stacks, vDSO/vvar and kernel space. The heap may grow through `brk`; mappings are created with `mmap`. Each thread has its own stack.
Inspect the live layout with:
```bash
cat /proc/PID/maps                 # mappings, permissions, backing file
pmap -x PID                        # mapping sizes and resident memory
grep -E 'Vm(Size|RSS|Data|Stk)' /proc/PID/status
```

### 4. System calls

![System calls, shared libraries and strace in practice](/img/linux-prelims/49a-syscalls-libs-strace.jpg)
*Figure: syscall mechanics, shared libraries and ld.so, strace and ltrace usage.*
A program that opens a file, sends a packet or asks the GPU to do work crosses the same line every time. That line is the system call boundary. Once you can see it, most questions about what a program is doing become answerable. This section explains the crossing, then shows how to read it in `strace`.

### 6. Watching a program: `strace` and `ltrace` in practice

When an application hangs, fails silently or cannot find a file, `strace` shows the system-call boundary. Start with a short, filtered trace:
Interpret common patterns:

### How it fails

Most of these failures show up with a clear message. The message rarely says which layer is at fault, though, so each item below gives you the cause and then the first thing to check.
1. **"cannot open shared object file".** The library is missing, is not in the cache, is not on the search path, or has the wrong architecture. Check it with `ldd` or `readelf -d`, `ldconfig -p`, and `LD_DEBUG=libs`.

**Common failure patterns**
1. **"cannot open shared object file".** The library is missing, is not in the cache, is not on the search path, or has the wrong architecture. Check it with `ldd` or `readelf -d`, `ldconfig -p`, and `LD_DEBUG=libs`.
2. **"version `GLIBC_x' not found".** The binary is newer than the OS. Build it on an older base, or upgrade the OS or the container base.
3. **Two copies of a library, and the wrong one loads.** The cause is the precedence of `LD_LIBRARY_PATH` and `RPATH`. Use `LD_DEBUG=libs` and `/proc/PID/maps` to see which copy loaded. Then remove the wrong copy or reorder the paths.
4. **The job works as root but fails as a user, or the reverse.** The environment differs. `sudo` may drop `LD_LIBRARY_PATH`, and the permissions on a library directory may differ too. A `noexec` mount of `/tmp` is another cause, because a library or binary extracted there cannot run. Set `TMPDIR` to a directory that allows execution.
5. **`LD_PRELOAD` breaks everything.** A preloaded library for the wrong architecture, or one with missing symbols, can break every program. Unset the variable first, and then debug.

## What to be able to explain
- Explain the main components and the order in which work flows through them.
- Describe one common failure and how you would narrow it down using evidence.
- Name the first few commands or logs you would inspect, and explain what each tells you.
- Connect the concept to a Linux host, container, Kubernetes node or GPU workload where relevant.
