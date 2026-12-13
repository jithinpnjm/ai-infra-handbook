---
id: "qb-00"
title: "Start here: how Linux, networking and Kubernetes connect"
sidebar_label: "0. Start here: connect the dots"
sidebar_position: 0
description: "One mental model that ties Linux, networking, Docker and Kubernetes together, with the two figures to memorise."
---

# Start here: how Linux, networking and Kubernetes connect

**Read this first.** Kubernetes is not a separate world. It is a scheduler that drives ordinary Linux features (processes, namespaces, cgroups, mounts, netfilter, routing) over an ordinary IP network. Every Kubernetes symptom is a Linux or network symptom wearing a Kubernetes name.

## The five-sentence model

1. A **container** is a normal Linux process with namespaces (what it sees), cgroups (what it can use) and an overlay root filesystem.
2. A **pod** is containers that share one network namespace, so they share one IP and talk over localhost.
3. **Pod networking** is veth pairs, a bridge or routes, and sometimes VXLAN. It is plain Linux routing; the CNI plugin sets it up.
4. A **Service** is iptables (or IPVS, or eBPF) DNAT rules written by kube-proxy. ClusterIP exists only inside those rules.
5. **Everything else** is a control loop: components watch the API server, compare desired state with actual state, and act.

## Figure 1: the translation table

Use it both ways. Given a Kubernetes symptom, find the Linux cause. Given a Linux fact, find where it shows up in Kubernetes.

![Rosetta stone: Kubernetes concept, Linux primitive, network or command](./img/qb-link-rosetta.svg)

*Figure 1: Kubernetes concept, what Linux really does, and the command that proves it.*

## Figure 2: one request, three views

Every failure is one of these columns breaking. Decide which column, then use that column's tools.

![One HTTP request through network, Linux and Kubernetes](./img/qb-link-request.svg)

*Figure 2: the same nine steps seen by the network, the kernel and Kubernetes.*

## How to answer an interview question

Use the same three lines every time. It shows you understand the layers, not just the command.

1. **What it is** in one sentence.
2. **How it works underneath** (the Linux or network mechanism).
3. **How you would debug it** (two or three commands, in order).

Example: "Why is my pod being restarted?" Kubernetes: the container exited or was killed. Linux: exit code 137 means SIGKILL, usually the cgroup memory limit hit the OOM killer; 1 is an app error. Debug: `kubectl describe pod` (Last State), `kubectl logs --previous`, `dmesg -T | grep -i oom` on the node.

## Chapters in this bank

| Chapter | What is in it |
|---|---|
| 1. Linux | boot, processes, memory, disk, packet path in the kernel, troubleshooting, systemd |
| 2. Networking | layers, TCP, DNS, routing, NAT, load balancing, troubleshooting ladder |
| 3. Docker and containers | Dockerfile, images, layers, commands, namespaces and cgroups |
| 4. Kubernetes | pod creation, internals, CRI/CNI/CSI, packet flows, troubleshooting |
| 5. Python | what interviews ask, tricks, one-liners, tested snippets |
| 6. Nebius, simplified | the long Nebius volume reduced to questions and short answers |
| 7. Coding, 20 problems | HackerRank-style problems with how to think and tested solutions |
| 10. GPU: training, inference, monitoring | Distributed training, inference serving and KV cache, DCGM and Xid triage |
| 11. Study path | What to read, skip and how much, so you are not overloaded |
| 9. Linux: chapter to video map | Which free video or course matches each Linux section |
| 8. GPU, GPU networking, Slurm | GPUs in Kubernetes, NVLink/InfiniBand/RoCE/NCCL, Slurm basics |
| Basics: key flows and measuring | kubectl connection flow, uptime, performance, SSH, TLS, ports and numbers (read second) |

Each question has a short answer and, where it helps, a figure. Answers end with a **Connects to** line that points to the other layers.
