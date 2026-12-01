---
id: "ph-net-07"
title: "Network troubleshooting method and case studies"
sidebar_label: "7. Troubleshooting method"
sidebar_position: 7
description: "A structured troubleshooting method, decision trees and real case studies."
---
# Network troubleshooting method and case studies

> **Purpose:** Understand the packet path, the main network layers and how to isolate common connectivity and performance failures. Deep protocol and kernel tuning details remain in the full chapters.

## Interview quick pass

**Interview quick pass.** Troubleshoot from a precise symptom and a defined source/destination/port/protocol. Compare a working and failing path, test one layer at a time, and use packet captures and counters to prove where behaviour changes. For reachability: DNS → route/source address → neighbour resolution → firewall/conntrack → TCP handshake → application. For performance: measure latency, loss, retransmits, MTU, queue drops and throughput. Record timestamps, commands and evidence before changing configuration.

## 2.30 Network troubleshooting: method, models and case studies

### 1. The purpose and the components

![Network troubleshooting method: models, half-split and simplification](/img/linux-prelims/68a-troubleshoot-method.jpg)
*Figure: Troubleshooting purpose, models, half-split, manipulation and simplification.*
#### Purpose first

### 2. Models

When you troubleshoot, you never see the whole system at once. You work from a model of it, which is a simplified picture in your head, much like a map of a city. Every model is incomplete, and it is still useful. A map that showed every brick would be useless, and a map that omitted the one-way streets would send you the wrong way. A model makes a system understandable, but it also hides detail. So pick the right model for your question, and know what it leaves out. A black box that you are not allowed to understand cannot be troubleshot. It also makes troubleshooting any larger system that contains it much harder.
Picture a doctor who sees a patient only through a few readings. The readings are not the patient, but the doctor uses a picture of how a body works to decide which reading matters. A network engineer does the same. The model is the picture, and the readings are the counters, the logs and the captures.

### 3. Half-split, manipulation and simplification

Picture a long path, several hops from one host to another, with a flow that fails somewhere along it. Testing every hop one by one takes a long time, and a guess can send you down the wrong branch. The techniques in this section narrow the search quickly and with evidence. Each one cuts the problem in a different way, and together they turn a vague failure into a single component you can check.
Why halves and not single hops? A long path takes many tests if you walk it one hop at a time. The same path takes only a handful of tests if each test cuts the remaining path in half. The saving grows with the length of the path, and that is why half-split is the first method to reach for on a long flow.

### 4. A practical workflow

![Troubleshooting workflow, diagnostic kit, decision trees and case studies](/img/linux-prelims/68b-troubleshoot-workflow-cases.jpg)
*Figure: A practical workflow, the diagnostic kit, decision trees and case studies.*
When an alert fires in the middle of the night, the order of your first steps matters. This workflow gives you that order, so that the pressure of the moment does not make you skip a step.

### 5. The diagnostic kit

A kit saves time at 2 a.m., when nobody remembers the right commands. Keep one standard, scripted collector, so anyone can gather the same evidence in under a minute on any node and attach it to the ticket. The script is read-only, so gathering evidence never changes the state you are trying to explain.
A kit is a set of answers you wrote down while you were calm. When the page arrives, you do not have to reinvent the commands. You run the script, attach its output to the ticket, and then read the output with a clear head. The archive is also the evidence you will need if the fault comes back.

Alongside the script, you run a few tools on demand. Use `mtr -n -r -c 100`, `tracepath` and `ping -M do -s N` to check paths and packet sizes. Take a short, truncated `tcpdump` on suspect interfaces, with a filter (chapter 2.26). Run `iperf3` and `ib_write_bw` between pairs of hosts, and `nccl-tests` per rail. Use `tcplife/tcpretrans/tcpdrop` (chapters 2.22 and 2.26) for kernel-side views. On the switch side, check the counters: `show interface counters errors`, PFC, ECN and queue drops, optics DOM, BGP and BFD state, and LLDP.

The repeated view matters for loss. A single ping reports one answer, so a loss that appears only at one hop can be missed. The mtr tool repeats its probes along the path, and a loss that stays in one row points at the hop that owns it. Use the repeated view when the symptom is loss rather than a total failure.

Attach the archive from the script to the ticket before anyone changes the node.

## What to be able to explain
- Trace a request from process and DNS lookup through routing, transport and application protocol.
- Separate name-resolution, routing, firewall, transport and application-layer failures.
- Explain the first diagnostic command you would use and what evidence it provides.
- Describe how MTU, latency, packet loss and load balancing affect production workloads.
