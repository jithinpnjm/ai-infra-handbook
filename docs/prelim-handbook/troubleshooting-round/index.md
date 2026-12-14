---
id: "tr-index"
title: "Linux and Kubernetes troubleshooting round"
sidebar_label: "Start here: troubleshooting round"
sidebar_position: 0
description: "Hands-on console scenarios for the troubleshooting interview round: symptom, commands in order, what the output means, and the fix."
---

# Linux and Kubernetes troubleshooting round

This section is for the live console round: you get a broken machine or cluster and must find the fault out loud. It is separate from the study chapters so you can practise on its own after you know the basics.

## How to work every scenario

1. **Say the symptom** in one sentence, and what "working" would look like.
2. **Look wide first:** `uptime`, `df -h`, `free -h`, `dmesg -T | tail`, `systemctl --failed`, `journalctl -p err -b`.
3. **Pick the resource or layer** that is wrong: CPU, memory, disk, network, a service, a permission.
4. **Get evidence** with one command, then read it before the next command.
5. **Fix the smallest thing**, then check that the symptom is gone.
6. **Say what you would do to stop it happening again.**

## What this section is

A complete, self-contained study book for the troubleshooting round. Every chapter is copied from the matching Prelims chapter, rewritten from zero (basics first, then theory, then interview depth), with new one-concept-per-image figures and worked console scenarios at the end of each chapter. You should not need to open another book to learn the topic.

## Contents

Build order: Linux, Networking, Kubernetes, GPU workloads, Nebius preliminaries, Python last.

**Linux** (13 chapters)

1. Boot and processes
2. Memory, CPU and cgroups
3. Files, disks, LVM, RAID and NVMe
4. Devices and system calls
5. systemd, logging, time and cron
6. Users, permissions and security
7. Namespaces and containers (with the build-a-container lab)
8. Performance and observability tools
9. Kernel modules, sysctl and GPU node tuning
10. Shell, text processing and SSH
11. Packages and software installation (new)
12. Shell scripting that survives production (new)
13. Linux troubleshooting playbook (new)

**Networking** (7 chapters)

1. How networks work
2. Ethernet, IP and routing
3. TCP, UDP, ICMP and diagnostic tools
4. DNS, DHCP, NAT, HTTP and TLS
5. Datacenter fabric and load balancing
6. Linux networking
7. Troubleshooting method

**Kubernetes** (7 chapters)

1. Architecture and control plane
2. Pods, workloads and the node
3. Services, DNS, ingress and pod networking
4. Config, secrets, RBAC and storage
5. Scheduling and autoscaling
6. Operations, security and troubleshooting
7. Bare-metal Kubernetes

**GPU workloads** (11 chapters)

1. Operating GPU nodes and the NVIDIA stack
2. NVLink, Fabric Manager and GPU health
3. GPU troubleshooting scenarios, training and inference basics
4. GPUs in Kubernetes
5. Slurm for GPU clusters
6. Multi-node jobs and batch scheduling
7. GPU end to end: flow and triage
8. RDMA fundamentals
9. NCCL, GPUDirect and pod networking
10. RoCEv2, PFC, ECN and DCQCN
11. InfiniBand and fabric diagnostics

**Nebius interview** (6 chapters)

1. The loop and the role
2. Linux triage, files and syscalls
3. CPU, memory, disk and network
4. The console round
5. Kubernetes, Terraform and PromQL
6. Post-mortems and on-call

**Observability** (2 chapters)

1. Metrics, logs, traces and alerting
2. Reliability, incidents and on-call

**Python for the coding round** (8 chapters)

1. Python basics for SREs
2. Data structures and the standard library tools SREs use
3. Files, text, regex, JSON/CSV and log parsing
4. Scripting for operations
5. Classes, dataclasses, typing, generators and context managers
6. Concurrency: threads, asyncio and processes
7. Algorithm patterns for SRE problems
8. The coding round itself: a 20-minute plan and 12 timed problems
