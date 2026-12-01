---
id: "ph-k8s-06"
title: "Cluster operations, upgrades, certificates and troubleshooting"
sidebar_label: "6. Operations and troubleshooting"
sidebar_position: 6
description: "Node lifecycle and draining, upgrades and etcd backup, certificates and admission, and troubleshooting Kubernetes from the node."
---
# Cluster operations, upgrades, certificates and troubleshooting

> **Purpose:** Build an end-to-end mental model of Kubernetes: API and desired state, scheduling, node execution, networking, storage, security and operations. This is the interview-level overview; use the full chapters for implementation detail.

## Interview quick pass

**Interview quick pass.** Day-2 Kubernetes work is controlled change: observe health, drain safely, upgrade in supported version order, back up etcd and test restore. Secure the API with authentication, RBAC, admission policy, certificates, Pod Security and network controls. For incidents, move from API objects and events to node services, container runtime, kernel/network and storage; collect evidence before remediation. Know how to inspect a failing Pod with `kubectl`, then use `crictl`, `journalctl`, `dmesg`, `ip` and `tcpdump` when the fault is below Kubernetes.

## 5.19 Cluster deployment models and day-2 operations

### 3. Node lifecycle

A node that will not join the cluster, or one that a GPU fault has just taken offline, is where the lifecycle matters most. The diagram below shows every state a node moves through, from creation to decommissioning. Notice that a failed validation sends the node to repair instead of into service.
Read the diagram as a path with a side exit. A node moves forward from a bare machine to a Ready node that takes work. It can leave the path for maintenance or repair, but it must come back through validation before it takes work again. The side exit to quarantine is the one that protects your jobs. A node that fails its checks never reaches the state where a job can land on it.
```bash
kubectl cordon gpu-node-17                          # stop new pods
kubectl drain gpu-node-17 --ignore-daemonsets --delete-emptydir-data --grace-period=600 --timeout=30m --pod-selector='!batch-critical'   # evict respecting PDBs
kubectl get pods -A -o wide --field-selector spec.nodeName=gpu-node-17      # what's left
# ... maintenance (OS update, driver update, hardware swap) ...
kubectl uncordon gpu-node-17                        # after validation
```

### 6. Observability, SLOs and on-call

Your on-call engineer gets paged at night because training jobs have stopped starting. Good observability tells them, in minutes, whether the fault is in the control plane, a node, the GPUs or the network. The table below lists the minimum signals to watch at each layer. Scan it by layer, and check that each layer has at least one signal you can alert on.
#### What to monitor (minimum viable)

### 10. Common mistakes

Watch for these as you plan, because most of them show up later as outages.
- Choosing self-managed Kubernetes without staff for upgrades, etcd, certificates and security patching. The opposite mistake is choosing a managed service when you need features the provider does not expose.

### 11. Interview angles

Expect questions like these in a design interview. Each one can be answered with the material above. Practise saying the answer out loud, because the interviewer wants to hear your reasoning as much as the result.
A strong answer in an interview names the trade-off first, then gives your reasoning, and then says what you would measure to check the decision later. Interviewers rarely expect one perfect answer. They want to see that you can weigh the options with care.

### Summary

Start by looking at the managed services and existing installers you could use, whether free or licensed, before you build anything. Keep automation as the guiding principle for every system you build. Work through the architecture and topology questions, especially the uncommon requirements. Map the infrastructure dependencies and fold them into your deployment process. Decide how you will manage the machines that make up your clusters, and understand the containerized components that form the control plane. Build consistent patterns for installing add-ons. Version your platform, and set up day-2 management and upgrade paths before production workloads arrive.

## 5.20 Upgrades, etcd backup and restore, and disaster recovery

### 1. Versioning and skew

A cluster whose components have drifted out of step fails in quiet ways. A controller may call an API field that the server does not know yet. A kubelet may report a state that the new API server reads differently. Before you upgrade anything, know which version each part runs and which versions it is allowed to mix. That knowledge is the difference between a routine upgrade and a surprise.
Versions follow the form `v1.<minor>.<patch>`. A new minor release arrives roughly every 4 months, and a patch release roughly every month. The project supports the three most recent minor releases, which gives you about 14 months of patches. Think of the minor number as the big version, which can change behaviour, and the patch number as the small fix that should not.

### 2. Upgrade planning

Before you touch anything, you need a clear picture of what the upgrade must achieve and what could break. Think of it as the pre-flight check for an aircraft. The pilot does not skip the checklist because the weather looks fine. Work through this checklist first.
1. **Objective and window.** Name the target version, which is usually the latest patch of the next minor. Say who is affected, which freeze period protects critical training runs, and what rollback criteria would stop the work. Writing the stop criteria down before the work starts keeps the decision calm later.

### 3. kubeadm upgrade procedure

The block below walks through a single minor-version upgrade, from 1.30 → 1.31. Treat it as a template, and verify every command and flag against the docs for your versions. The first control-plane node gets `kubeadm upgrade apply`, and every other node gets `kubeadm upgrade node`. Read the block in order. Each numbered comment is a stage, and you should finish one stage and check it before you start the next.
Several notes apply as you run this block. The pre-flight stage is the one people skip, and it is the one that saves you. The snapshot is your way back if the first control-plane node goes wrong. etcd is upgraded by `kubeadm upgrade` to the version bundled for the target, which may change minor versions. Stacked etcd members upgrade as their control-plane node does, so do one node at a time, and confirm `etcdctl endpoint health --cluster` between nodes. Do not move on to the next node while the health check is still failing.

### 5. Backing up and restoring etcd

Suppose the data behind your control plane is gone. Every object the cluster knows about lives in etcd, so the snapshot you saved earlier decides how fast you can recover. A snapshot is a single file that captures the whole database at one moment. It is the closest thing you have to a save button for the cluster.
#### Backup
```bash
etcdctl $EP member list -w table
etcdctl $EP member remove <failed-member-id>          # remove the dead one FIRST
# rebuild the node; for kubeadm stacked etcd: on a new control-plane node run `kubeadm join --control-plane ...` (adds a learner, promotes)
etcdctl $EP member list -w table; etcdctl $EP endpoint health --cluster
```

### 8. Failure scenarios and responses

When something breaks, start with the impact and the first response. The table pairs each scenario with both, so you can find the row that matches your symptom before you change anything. Read the impact column first. It tells you whether users are already affected, which decides how fast you need to move.
Notice how many of these responses depend on a snapshot, a Velero backup or a GitOps repo. Those are the assets to confirm before you need them. The row about a failed etcd member is a good example. The fix is quick only when the quorum is still intact and a recent snapshot exists. Without the snapshot, a bad afternoon becomes a bad week.

## 5.21 Certificates, identity, admission control and policy

### 1. The Kubernetes PKI

Suppose an API call fails with a certificate error, and you need to know which certificate caused it. That question is much easier to answer once you know how the cluster's certificates fit together. A kubeadm cluster keeps a small public key infrastructure, or PKI, in `/etc/kubernetes/pki`. PKI is the whole system of certificates, keys and the authorities that vouch for them. Every certificate in it is issued by a self-managed CA, and the diagram below shows who signs whom.
Think of the PKI as a passport office. A certificate authority, or CA, is the office that stamps passports with its seal. Anyone who trusts that seal can accept a passport without checking the holder in person. A leaf certificate is an end-user passport. It proves an identity, but it cannot stamp anything for anyone else. The arrows in the diagram are the stamps. Each arrow means "signed by," so you read the diagram from the top down.

### 3. Admission control

Suppose a developer applies a Pod that requests more GPUs than the policy allows. Something has to stop that request before it reaches etcd. Admission runs after authentication and authorization, and before the object is persisted (5.5). Think of the API server as a building with a security desk. Authentication asks who you are, authorization asks whether you may do this kind of thing, and admission looks at the specific object you are trying to bring in. Admission can change the object, or it can turn the object away. There are several kinds of admission, and the table below lists them by phase:
The table is a lookup, so read it by column. The first two rows tell you where a check lives. Built-in checks are compiled into the API server, and webhook checks are separate services that the API server calls. The last row is the newest option. It runs inside the API server, like the built-in checks, but the rule itself is a short CEL expression that you write in YAML. CEL (Common Expression Language) is a small expression language, the same kind of logic you would write in a filter. You will see CEL again in the VAP example below.
```

If the Namespace is not terminating, the controller returns nothing, and the request passes. If it is terminating, the controller returns an API error saying the Namespace is being terminated, and the request is denied. Put simply, a Namespace that is shutting down stops accepting new objects. This is why deleting a Namespace takes a while. Its existing objects are removed, and the door stays closed to anything new until the last one is gone.

> **Note:** A request must pass every validating admission controller before it is stored. One rejection is enough to deny it.

### 4. Pod Security Standards and Admission

Suppose a training Pod runs in a namespace with no security settings at all. What can that Pod do to the node it lands on? The Pod Security Standards answer that question with three profiles. Each profile is cumulative, so every level includes the rules of the one before it.
The table is the reference you come back to when a Pod is rejected and you need the exact rule. Read the rows as steps on a ladder. Privileged is the top floor with no walls, baseline puts the most dangerous doors behind locks, and restricted adds the habits that good workloads follow anyway, such as running as a non-root user. A Pod that passes restricted passes baseline too, because each level keeps every rule from the level below.

### 7. Troubleshooting

When you see certificate or admission failures, they often look like general cluster trouble. A broken control plane, a failing kubectl call and a stuck node can all look alike at first. The symptom in the first column usually points to a specific cause, and the table below pairs each symptom with its likely cause and fix. Start from the symptom you see, not from the component you suspect.
When you hit a failure, read the symptom first and work through its row. Then check the fix against the section that explains it, so you know why the fix works and not only that it does. The lab exercises return to three of these failures, so you can practise them: an expired webhook caBundle, kubectl logs failing after serverTLSBootstrap is enabled, and invalid ServiceAccount tokens after sa.key is rotated.

### 9. Common mistakes

Most of the failures in this chapter come from a small set of habits, and they fall into three groups. The first group is about certificates. Watch for teams that ignore certificate expiry until the cluster dies, or that do not monitor it, renew kubelet serving certificates, or protect their CA keys. Others treat client certificates as revocable, or they issue long-lived admin certificates to humans. Each of these mistakes works fine for months, which is why it survives until the day it breaks.
The second group is about admission. Webhooks run with `Fail` and no exclusions, run as a single replica, make slow external calls, or let their certificates expire. Policies roll out cluster-wide without an audit phase, block the system namespaces, or leave exceptions undocumented. Overly permissive exceptions are another trap, such as privileged access everywhere because GPU pods need something. The fix is almost always narrower: a namespace-scoped exception with an expiry date, written down where the team can see it.

## 5.25 Troubleshooting Kubernetes from the node: crictl, nsenter, tcpdump and ip

### 1. Method

A doctor facing a patient with chest pain does not start with surgery. The doctor asks where the pain is, how long it has lasted and who else feels it, and each answer removes some causes from the list. Debugging a cluster works the same way. A failing workload rarely tells you where the fault is, so the first job is to measure how wide the failure is. Before you touch anything, define how wide the failure is: one pod, one node, one namespace, or the whole cluster. The diagram below turns that scope into a choice of layer, and each layer has its own first checks.
Read the diagram from the top. Scope comes first because it cuts the list fastest. If only one pod fails, the cause is probably in that pod, its app or its node. If every pod on one node fails, the node is the suspect. If the failures began right after a deploy, the deploy is the suspect. Recent changes come next, because most incidents follow a change. Then you pick the layer the symptom points to, form a hypothesis, and run the cheapest test that can tell it apart from the alternatives. That test is often one command, not a long investigation.

### 2. kubectl toolkit

When a pod misbehaves, kubectl is usually the first tool you reach for. Think of it as the front desk of the cluster. It tells you what the API server believes is true, which is useful, but the answer can lag behind reality. The commands below move from a cluster-wide overview to a single pod, then to debugging, and finally to API-level checks.
```

Reading `describe` comes down to three things: the events, the state and the exit code. Events run in time order, so the newest one sits at the bottom. A normal start reads Scheduled, then Pulling, Pulled, Created and Started. Warnings such as FailedScheduling, FailedMount, Unhealthy, BackOff, Evicted and Killing show where things went wrong. Here is a short example. Suppose the events end with a FailedMount warning. You now know the pod was scheduled and the image was pulled, so the problem lies in the volume, not in the image or the scheduler.

The State and Last State fields hold the exit code and the reason. Exit code 137 means SIGKILL, which covers OOM kills. A signal is a short message the kernel sends to a process, and SIGKILL is the one a process cannot catch or ignore. Exit code 143 means SIGTERM, a polite request to stop. Exit codes 1 and 2 point to an application error, and exit codes 126 and 127 mean the command could not be executed or was not found. The Conditions list shows PodScheduled, Initialized, ContainersReady and Ready. The QoS, Node, IPs, Volumes and Tolerations fields complete the picture.

Plan your debug image before you need it. Keep a team-approved toolbox image, such as `netshoot`, `busybox`, or your own image with `curl`, `dig`, `nc`, `tcpdump`, `iperf3`, `strace`, `perf`, `nvidia-smi` and `ibstat`. Ephemeral containers need the EphemeralContainers feature, which is GA, plus RBAC for `pods/ephemeralcontainers`. Once added, they cannot be removed. A `kubectl debug node/...` session runs a privileged pod with host namespaces, so restrict it with RBAC and policy, as covered in 5.16 and 5.21, and clean it up when you finish. Decide on the toolbox image before the next incident, not during it. Teams that wait until an outage to pick a toolbox end up debating image names while the GPUs sit idle.

Reading `describe` comes down to three things: the events, the state and the exit code. Events run in time order, so the newest one sits at the bottom. A normal start reads Scheduled, then Pulling, Pulled, Created and Started. Warnings such as FailedScheduling, FailedMount, Unhealthy, BackOff, Evicted and Killing show where things went wrong. Here is a short example. Suppose the events end with a FailedMount warning. You now know the pod was scheduled and the image was pulled, so the problem lies in the volume, not in the image or the scheduler.

### 3. Node-level toolkit

Some problems only show up on the worker node. Picture a pod that reports `Running` while its traffic never arrives. kubectl talks to the API server, which stores what should exist. The node is where things actually run, so kubectl cannot show you the packets, the namespaces or the runtime state. You need to look at the node itself. The tools below cover those layers one at a time.
#### 3.1 Container runtime state (crictl / ctr)

### 4. Failure playbooks

Most failures in this section follow one pattern. An event or a log names the layer, and the checks for that layer confirm it. Read each playbook as a short story. It starts with what you see, then names the layer, then lists the checks in the order that narrows the list fastest.
#### 4.1 Pod Pending

### 6. Evidence, communication and learning

Incidents leave evidence behind, but only if someone collects it and writes down what happened in time order. Keep an incident log. It holds a timeline in UTC, the observations, the commands you ran, the changes you made, and who did what. Record the exact error strings, because a search for an exact message later can find the same fault in another incident.
Collect the artifacts as you go: `kubectl get ... -o yaml` snapshots, `kubectl describe` output, pod logs (including `--previous`), node journals, `dmesg`, pcaps, and metric screenshots or links with their time ranges. Also keep `nvidia-bug-report`, Hubble flows and audit log excerpts. For support cases, add `kubectl cluster-info dump`, `sosreport` and vendor bundles. Snapshots taken during the incident are worth far more than a memory of it written down a week later.

## What to be able to explain
- Trace a workload from `kubectl apply` through API validation, persistence, scheduling and kubelet/runtime execution.
- Explain how Pods, Deployments, Services, DNS, Ingress and CNI fit together.
- Diagnose Pending, CrashLoopBackOff, ImagePullBackOff, NotReady and unreachable Service symptoms methodically.
- Explain resource requests/limits, probes, storage claims and RBAC at a practical level.
