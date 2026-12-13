---
id: "qb-12"
title: "Study path: what to read, what to skip, and how much"
sidebar_label: "11. Study path (not overloaded)"
sidebar_position: 11
description: "A priority map of the whole prelims book and the main handbook, so you learn what the next rounds need and no more."
---

# Study path: what to read, what to skip, and how much

The prelims book holds about 640,000 words. You cannot read that, and you do not need to. This page tells you what matters for the next rounds. The question bank (chapters 0 to 11) is the core. The long volumes are for looking things up.

## The rule

1. **Question bank first.** About 60 short questions per topic, with figures. It covers what interviewers actually ask.
2. **Long volumes second, by lookup.** When a question bank answer feels thin, open the matching long chapter and read only the section you need.
3. **Say it aloud.** If you cannot explain a section in your own words, you do not know it yet.

## Priority map

| Topic | Must know (question bank) | Go deeper only if weak (long volume) | Skip for now |
|---|---|---|---|
| **Linux** | Linux chapter: packet path, boot and systemd, processes and signals, memory, disk, troubleshooting; the Linux video map | Linux 02 memory, 08 performance and troubleshooting, 04 devices and syscalls (fds, strace) | LVM and RAID detail, modules and sysctl catalogues, shell text-tools detail |
| **Networking** | Networking chapter: hops, TCP, DNS, ladder, simple words | Networking 03 TCP and tools, 06 Linux networking, 07 troubleshooting method | DHCP and datacenter fabric detail beyond the basics |
| **Kubernetes** | Kubernetes chapter: pod creation, internals, CRI/CNI/CSI, ingress and egress, troubleshooting | Kubernetes 03 services and networking, 06 operations and troubleshooting, 05 scheduling | RBAC and storage edge cases |
| **GPU workloads** | Chapters 9 and 10: GPUs in K8s, GPU networking, Slurm, training, inference, monitoring, Xid | Main handbook parts 10.8 and 10.21 (GPU nodes, health, Xid), 11 (GPU Operator and scheduling), 14 (training), 15 (inference), 17 (monitoring) | CUDA programming, kernels, roofline, vGPU and passthrough, BlueField |
| **Slurm** | Slurm sections in chapters 9 and 10 | Main handbook part 6 chapters 7 to 14 (architecture, GRES, sbatch, multi-node, operations) | PMIx and MPI tuning, Lustre, provisioning, facilities |
| **Observability** | Basics chapter and the Nebius chapter (SLOs, PromQL traps) | Observability volume and main part 17 chapters 1 to 7 | Loki and tracing detail |
| **Python and coding** | The 30 problems chapter and the Python Q&A | Python practice set if you want more problems | Classes and library detail |
| **Interview skills** | Nebius chapter; incident stories (your own) | Nebius prelim volume 7 chapters | |

## A realistic week

| Day | Do this |
|---|---|
| 1 | Linux: question bank and video map, run the commands on a real box |
| 2 | Networking and Kubernetes: the flow figures, say each flow aloud |
| 3 | GPU workloads: chapters 9 and 10, the three new figures |
| 4 | Troubleshooting drills: pod Pending, slow service, node NotReady, GPU job hang, written as symptom, evidence, fix |
| 5 | Coding: 8 to 10 problems from memory, timed |
| 6 | Your project deep dive and 3 incident stories (situation, action, result, what you changed) |
| 7 | Rest of the weak list; skim Nebius chapter; sleep |

## Am I learning enough?

Use this list. If you can answer each aloud in under two minutes, you are in good shape.

- Walk through `kubectl apply` from kubeconfig to etcd, and a pod from scheduling to a running container.
- Follow a packet through a Linux host and through a Kubernetes Service.
- Name the CPU, memory, disk and network checks for a slow server, and what each number means.
- Explain a load average, an OOM kill, a deleted-but-open file, and a file descriptor leak.
- Explain training versus inference, DDP versus sharding, KV cache, TTFT, and continuous batching.
- Explain GPU utilisation traps, Xid tiers, and how you drain a bad GPU node.
- Submit and debug a Slurm job (pending reasons, drained node).
- Write a small script: parse a log, count, top-K, percentile.
- Tell one incident from alert to post-mortem.

## About the figures

- The question bank figures were redrawn so each shows one idea with larger text. The long notes sit beside each figure as text.
- The older Linux chapter images are dense reference posters with several topics each. Use them to revise after you understand a topic, not to learn it.
