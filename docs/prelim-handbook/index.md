---
id: prelim-handbook-index
title: "Prelims Handbook"
sidebar_label: "Start here"
sidebar_position: 0
description: "A focused interview study path for Linux, networking and Kubernetes, with deeper references kept in the full handbook."
---

:::caution Temporary
This is an interview-preparation copy. Keep the full reference chapters as the long-term source of truth; remove this prelim section after the interview if it is no longer useful.
:::

# How to use this section

This is a **mental-model and interview-readiness guide**, not a second technical encyclopedia. The Linux, networking and Kubernetes chapters have been deliberately shortened to focus on how the systems fit together, the mechanisms you should be able to explain, the commands that help you investigate failures, and the production implications.

You do **not** need to memorise every command, number, kernel parameter or implementation detail. If a topic is not clear after this overview, use the corresponding full chapter for deeper study. Do not repeatedly read both versions.

## Recommended study order

1. **Linux** — understand how a machine boots, runs processes, manages memory and CPU, stores data, handles devices, enforces permissions, runs services and hosts containers.
2. **Networking** — follow a request from a process through DNS, routing, Ethernet, TCP/UDP and TLS; then understand Linux networking, firewalls, load balancing and systematic troubleshooting.
3. **Kubernetes** — follow a workload from `kubectl apply` through the API server, etcd, controllers and scheduler to the kubelet and container runtime; then understand Services, DNS, CNI, storage, security and operations.

Python, IaC, observability and the Nebius-specific material remain separate preparation areas. Study them after you have a clear working model of these three foundations, and prioritise according to the interview format.

## A practical way to study each chapter

- **First pass:** Read the chapter title, diagrams and any interview quick-pass summary. Understand the flow; do not stop to memorise details.
- **Second pass:** Read the selected core concepts and the common failure patterns. Ask yourself what you would inspect first on a production system.
- **Recall:** Close the page and explain the topic aloud in your own words. Use the final “What to be able to explain” checklist.
- **Deep dive only when needed:** Follow the link or reference to the full chapter when you cannot explain a core mechanism or when the topic is especially relevant to the role.

## What good interview readiness looks like

You do not need to know every obscure parameter. You should be able to:

- Draw or describe the main components and explain how a request or workload moves through them.
- Explain the purpose of each major component and what happens when it fails.
- Start troubleshooting from observable evidence rather than guessing or changing settings.
- Name a small set of useful commands and explain what their output would tell you.
- Connect the fundamentals to real production systems, Kubernetes nodes and GPU workloads where relevant.

**Target:** a clear overall picture, sound troubleshooting reasoning and honest explanations of what you know. Use the full handbook for depth; use this section to prepare efficiently.
