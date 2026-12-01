---
id: "ph-linux-07"
title: "Containers on Linux: namespaces"
sidebar_label: "7. Containers on Linux"
sidebar_position: 7
description: "Namespaces, mount and network namespaces, OverlayFS and what a container runtime does."
---
# Containers on Linux: namespaces

> **Purpose:** Build a working mental model and know where to look first during an incident. This is the interview-level overview; use the full Linux chapters for deep implementation and tuning.

## Interview quick pass

**Container model (30–45 sec).** A container is a normal Linux process with an isolated view of selected resources. Namespaces isolate views (PID, mount, network, UTS, IPC, user, cgroup and time); cgroups account for and limit resources; capabilities, seccomp and LSMs constrain privilege. The runtime configures these kernel primitives, mounts the root filesystem (often OverlayFS), then starts the container process. There is no separate container kernel.

**Troubleshooting order:** identify the host PID and cgroup; inspect namespace membership; inspect cgroup limits/events; verify mounts and networking; then inspect runtime logs. A process showing as PID 1 inside a container has a different host PID.

**Useful checks:** `lsns -p PID`, `readlink /proc/PID/ns/*`, `cat /proc/PID/cgroup`, `nsenter -t PID -n ip addr`, `findmnt -T /proc/PID/root`, and the relevant `memory.*`/`cpu.*` cgroup files.

## 1.19 Namespaces: the kernel feature behind containers

### 1. A container is not a kernel object

Here is a fact that surprises almost everyone: the Linux kernel has no object called a container. Ask the kernel for its container objects and you will find none. A "container" is user-space tooling, such as Docker, containerd with runc, Podman, LXC or Enroot, that combines several separate kernel features. The table shows the four pieces and the chapter that covers each one.
Two of those pieces are this chapter's subject: namespaces and the root filesystem. The other two belong to chapters 1.18 and 1.21. The diagram below shows how several containers sit on one shared kernel.

### 5. Network namespaces

When a pod's network misbehaves, start in its network namespace. The namespace decides which devices, addresses and routes the pod can use. A new network namespace contains only a loopback interface, and that interface is down. It has no other devices, no routes and no firewall rules. Each namespace has its own IP addresses, routing tables, ARP table, `iptables` or `nftables` rules, sockets and port space, plus its own `/proc/net`. That is why two containers can both listen on port 80. Moving a physical or virtual interface into a namespace removes it from the original one.
The standard way to connect a namespace is a **veth pair**. Think of it as a virtual Ethernet cable with two ends, each one a separate interface. One end stays in the host namespace and attaches to a **bridge**, such as `docker0` or `cni0`, or it is routed. The other end moves into the container's namespace, is renamed `eth0`, and gets an address. Traffic leaving the host is usually **NAT**ed, or masqueraded, by iptables or nftables. Published ports use DNAT rules.

### 7. UTS, IPC, cgroup and time namespaces

A PyTorch job crashes with a bus error, and its logs say nothing about memory. You may suspect the code, but a common cause is the IPC namespace and the size of `/dev/shm`. The four namespaces in this section are smaller than the ones before, but each one still changes what a process sees.
- **UTS**: The container has its own hostname, which `hostname` or `uname -n` shows. Kubernetes sets it to the pod name. Change it inside the container and the host never notices. Gregg notes that the UTS nodename works as a convenient container identifier for BPF tools.

### 8. Putting it together: what a runtime does

![Container runtime flow, observing and failure modes](/img/linux-prelims/56c-runtime-observe-failures.jpg)
*Figure: What a runtime does, how to observe containers from the host, and how they fail.*
When you run `docker run` or the kubelet starts a pod, a chain of programs does the work. Knowing that chain tells you which step failed. The sequence below is simplified, but it shows which program makes each kernel call.

### 13. Failure modes and diagnosis

A container misbehaves during an on-call shift, and you need to get from symptom to cause quickly. This table is built for that moment. It maps common symptoms to their likely causes and fixes. Scan the symptom column first, then read the fix in the right-hand column.
Most rows trace back to a namespace or a limit that this chapter explains. Notice that many fixes say what to leave alone, such as not baking driver libraries into images.

## What to be able to explain
- Explain the main components and the order in which work flows through them.
- Describe one common failure and how you would narrow it down using evidence.
- Name the first few commands or logs you would inspect, and explain what each tells you.
- Connect the concept to a Linux host, container, Kubernetes node or GPU workload where relevant.
