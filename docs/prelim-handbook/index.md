---
id: prelim-handbook-index
title: "Prelims Handbook"
sidebar_label: "Start here"
sidebar_position: 0
description: "The parts of the handbook needed for the prelims interview, carved from the full volumes with the original text kept."
---

:::caution Temporary
Delete the whole `docs/prelim-handbook` folder after the interview.
:::

This is not a summary. Every chapter here is the original text from the full volumes. Only whole sections that are not needed for the prelims were removed: parameter catalogues, labs, exercises, GPU and HPC specifics, vendor detail and history. Concepts, debugging commands with sample output, failure tables, key tunables and checkpoint questions stay.

## Study order

0. **Question bank** (start here if you are short of time): Linux, networking, Docker, Kubernetes, Python, GPU workloads (training, inference, monitoring, Slurm) and a simplified Nebius chapter as questions and answers, with flow figures that connect all the layers. Read the **Study path** chapter first to see what to skip.

1. **Linux** (10 chapters): boot and processes, memory and CPU, files and storage, devices and syscalls, systemd and logs, security, namespaces, performance, modules and sysctl, shell and SSH.
2. **Networking** (7 chapters): packet journey and layers, Ethernet and IP, TCP and tools, DNS, DHCP, NAT and TLS, fabric and load balancing, Linux networking, troubleshooting method.
3. **Kubernetes** (6 chapters): control plane, pods and kubelet, services and networking, config and storage, scheduling, operations and troubleshooting.
4. **Python** (3 revision chapters plus a 40-problem practice set): core and idioms, classes, errors, files and scripting, then practice.
5. **IaC** (Ansible, Terraform) and **Observability** (metrics, SLOs, incidents, on-call).
6. **Nebius prelims** (7 chapters): the loop and role, triage drills, the console round, the coding round, Kubernetes drills, Terraform, PromQL traps and post-mortems.
