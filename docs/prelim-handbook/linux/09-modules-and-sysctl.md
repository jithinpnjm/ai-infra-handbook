---
id: "ph-linux-09"
title: "Kernel modules and sysctl"
sidebar_label: "9. Modules and sysctl"
sidebar_position: 9
description: "Kernel modules, DKMS, and how sysctl parameters are read, set and made persistent."
---
# Kernel modules and sysctl

> **Purpose:** Build a working mental model and know where to look first during an incident. This is the interview-level overview; use the full Linux chapters for deep implementation and tuning.

## Interview quick pass

**Kernel modules (30 sec).** A module extends the running kernel without rebuilding it. Check the running kernel version, module presence, dependency and signature state before loading or unloading. Out-of-tree drivers often use DKMS to rebuild for each installed kernel; kernel upgrades can therefore break GPU or NIC drivers if headers, build tools or signing are missing.

**sysctl (30 sec).** `sysctl` exposes runtime kernel parameters, commonly backed by `/proc/sys`. Use `sysctl -a` to inspect, `sysctl -w key=value` for a temporary change, and a managed file under `/etc/sysctl.d/` plus `sysctl --system` for persistence. Validate the workload and rollback path; do not copy generic tuning bundles blindly.

**Useful checks:** `uname -r`, `lsmod`, `modinfo nvidia`, `modprobe -n -v MODULE`, `dmesg -T | tail -100`, `sysctl key`, `sysctl --system`.

## 1.22 Kernel modules, DKMS and sysctl tuning for GPU nodes

### 1. What a kernel module is

![Kernel modules, DKMS and sysctl: lifecycle, persistent config and tuning](/img/linux-prelims/36a-modules-sysctl.jpg)
*Figure: module lifecycle, modprobe, DKMS failures, persistent config and sysctl families.*
Suppose a CUDA job fails at startup because the NVIDIA driver is missing from the running kernel. Before you can chase that down, you need one plain idea: what a kernel module is, and where it runs.

### 2. Working with modules

When a node misbehaves, the module list is usually the first place to look, because it tells you what is actually loaded. The commands below show what is loaded, what a module expects, and what the kernel says about it.
```

#### Configuring modules persistently

Two kinds of file keep a module loaded at boot and set its options. The first lists what to load. The second sets how it loads.

```ini
#### Configuring modules persistently

### 3. Out-of-tree modules: DKMS

This is the mechanism behind the failure that opens the chapter. A kernel update lands, the node reboots, and the driver no longer matches the kernel that just booted. Distributions ship modules built for their own kernels, and those are the ones the distribution supports. Third-party drivers sit outside that set. NVIDIA is one, and so are Mellanox OFED, ZFS, VirtualBox and vendor RAID cards. Such drivers are called **out-of-tree**, and you must build them against the headers of every kernel you run. Picture a driver as a piece of furniture cut to fit one room. Change the room, and you cut the furniture again.
**DKMS**, which stands for Dynamic Kernel Module Support, automates that rebuild. The module source lives under `/usr/src/<name>-<version>/` with a `dkms.conf` file. Hooks run when a kernel is installed, and on some distributions a boot service runs them as well. The hooks compile the module for that kernel and install it into `/lib/modules/<kver>/updates/dkms/`.

### 6. sysctl and kernel parameters

Two situations catch people out here. In the first, a node was tuned by hand last month, it behaved perfectly, and after a reboot the tuning is gone. In the second, a setting was written into a file at boot and did nothing at all, because the kernel key it targets only exists once a certain module is loaded. Both are cheap to prevent once you know the mechanism.
#### Mechanics

### 9. Common mistakes

These are the mistakes teams make most often on GPU nodes. Read the list before you change a node, and look for the one your team most often skips.
- Installing a new kernel and rebooting without checking that the GPU and NIC modules exist for it.

## What to be able to explain
- Explain the main components and the order in which work flows through them.
- Describe one common failure and how you would narrow it down using evidence.
- Name the first few commands or logs you would inspect, and explain what each tells you.
- Connect the concept to a Linux host, container, Kubernetes node or GPU workload where relevant.
