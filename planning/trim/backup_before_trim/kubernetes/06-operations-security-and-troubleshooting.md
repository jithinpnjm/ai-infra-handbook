---
id: "tr-k8s-06"
title: "Cluster operations, security, upgrades and troubleshooting"
sidebar_label: "6. Operations and troubleshooting"
sidebar_position: 6
description: "Node lifecycle and draining, upgrades and etcd backup, certificates and admission, security controls, observability, GPU node operations, and troubleshooting Kubernetes from the node, with console cases."
---

# Cluster operations, security, upgrades and troubleshooting

A Kubernetes platform does not end when the first workload runs. Someone has to drain nodes for patching, upgrade the control plane, renew certificates, back up the cluster database, lock down access and find the cause when a GPU job stalls at three in the morning. This chapter covers that day-two work first. Then it covers the commands you use to find a fault, from the API server down to the node. Each part starts with plain definitions, then the theory, then the depth that an interview round asks for.

## 5.19 Cluster deployment models and day-2 operations

### 1. Node lifecycle

#### Basics before you start

In simple words, a node is one machine in the cluster. It can be a virtual machine or a bare-metal server. The kubelet is the agent on each node. It starts containers and reports back to the control plane. Node lifecycle is the path a node follows, from a bare machine to a machine that takes work, and then to repair or removal.

- Node. A machine that runs pods. A GPU node has one or more GPUs attached.
- Cordon. A mark that tells the scheduler to place no new pods on a node. Pods already on the node keep running.
- Drain. Cordons the node, then asks each pod to leave through the eviction API.
- Uncordon. Removes the cordon so the node takes new pods again.
- Taint. A mark on a node that keeps pods away unless they tolerate it.
- PodDisruptionBudget (PDB). A rule that sets how many replicas of an app may be down at once.
- Golden image. A tested machine image that every node in a pool starts from.

A tiny example: before you reboot `gpu-node-17`, you cordon it so no new job lands there. Then you drain it so the running pods move elsewhere. After the reboot and the checks, you uncordon it.

The lifecycle has a clear path. A node moves forward from a bare machine to a Ready node that takes work. It can leave that path for maintenance or repair, but it must pass validation before it takes work again. A node that fails its checks goes to repair or quarantine, and no job lands on it while it waits.

#### Joining nodes safely

1. Build the node from a **golden image** or a configuration-managed baseline. The baseline holds the kernel, the NVIDIA driver, the container toolkit, OFED (the RDMA network driver stack), sysctls, the kubelet config and node-level agents. No two nodes drift apart from first boot.
2. Join with a **bootstrap taint**, for example `node.example.com/validating=true:NoSchedule`, so nothing lands yet. Then add labels for pool, rack, NVLink domain, GPU model, firmware versions and owner.
3. Run **health gates** with a Job, a DaemonSet or external tooling. The gates include `dcgmi diag` (NVIDIA's GPU health test), an NCCL all-reduce on the node and across its rack, `ib_write_bw` between peers, and disk and network checks. Remove the taint only when every gate passes. An operator can do this automatically, as covered in the GPU node operations part of this chapter.
4. Record the asset tag, serial number and BMC address (the out-of-band management controller) in labels, annotations or an inventory such as NetBox.
5. Prefer **immutable nodes**. Replace rather than patch in place: re-image through the BMC or PXE, or recreate the VM. In-place changes drift.

#### Draining and maintenance

The order is cordon first, drain second, check what remains, do the work, and uncordon after validation. Skipping the cordon lets the scheduler place new pods on the node while you drain it.

```bash
kubectl cordon gpu-node-17                          # stop new pods
kubectl drain gpu-node-17 --ignore-daemonsets --delete-emptydir-data --grace-period=600 --timeout=30m --pod-selector='!batch-critical'   # evict respecting PDBs
kubectl get pods -A -o wide --field-selector spec.nodeName=gpu-node-17      # what's left
# ... maintenance (OS update, driver update, hardware swap) ...
kubectl uncordon gpu-node-17                        # after validation
```

The drain uses the Eviction API, so it respects PDBs and blocks when a budget forbids the eviction. It honours `terminationGracePeriodSeconds`, which is the time a pod gets to shut down cleanly. It skips DaemonSet pods when you pass the flag. It refuses unmanaged pods without `--force`, and it refuses pods with local storage without `--delete-emptydir-data`. Each refusal prevents the silent deletion of data or of a workload that nobody will restart.

Training jobs need more care than web workloads. A web pod is replaced in a second, but a training job may have run for days. First ask the job to checkpoint (write its progress to storage) through a signal or an annotation. Drain only after the checkpoint completes. Then let the operator restart the job elsewhere from that checkpoint. The job loses only the work since its last checkpoint, so checkpoint frequency is a business decision as well as a technical one. Sequence drains by rack or failure domain, keep capacity headroom, and never drain more than a set percentage of a pool at once. Node maintenance operators, cluster-autoscaler hooks or Cluster API rolling updates can automate this. For evictions that follow toleration seconds, use `NoExecute` taint-based maintenance, for example `node.example.com/maintenance:NoExecute`.

Drains fail in predictable ways. A PDB blocks the eviction, so you adjust the budget or scale up first. Pods with finalizers (hold-back markers that a controller must clear) hang. `Terminating` pods stick when a volume will not unmount, which the node troubleshooting part of this chapter covers. StatefulSet pods need their volumes detached first. Long checkpoints exceed the timeout, and DaemonSet-only nodes still need attention. For a stuck drain, read the output, because it names the blocker. Classify the blocker as a PDB, a finalizer, a stuck volume or a bare pod. Fix the cause and run the drain again. Do not add `--force` or delete the pod by hand before you know why it is stuck. It may hold a lock or a checkpoint that you need.

#### Replacing and decommissioning

A GPU that falls off the bus, an Xid 79 error, ECC errors (memory bit errors that the GPU reports), a down NVLink, an InfiniBand link flap or an SSD failure means the node should be **automatically cordoned and drained**. It should also be labelled with the fault and routed to repair. Automate this, because a person may be asleep when it happens. The GPU node operations part of this chapter covers the Xid codes.

To decommission a node, drain it, power it off or remove it from the cloud, and run `kubectl delete node`. Then clean up the PV attachments and remove the node from monitoring, inventory and DNS. If the node is shared with BCM or Slurm, remove it there too. Re-provision from images rather than reusing disks that hold old kubelet state.

### 2. Observability, SLOs and on-call

#### Basics before you start

In simple words, observability means you can see what the cluster is doing from the data it emits. Metrics are numbers over time, such as request counts or GPU temperature. Logs are text lines that programs write. Events are short records that Kubernetes writes about objects, such as "pod scheduled" or "image pull failed". An SLO (service level objective) is a target for something a user feels, such as job start time. An alert is a message that wakes a person when a signal crosses a line.

A tiny example: a data scientist says their job has waited an hour in the queue. The metric for queue time is the signal that matches the complaint. A single hot GPU fan is a signal too, but it matters only if it threatens the queue.

#### What to monitor (minimum viable)

| Layer | Signals |
|---|---|
| Control plane | API availability, latency and error rate, etcd health (fsync, DB size, leader changes), scheduler pending pods and latency, controller queue depth, admission webhook latency |
| Nodes | Ready status, pressure conditions, kubelet and containerd health, PLEG (the kubelet's pod lifecycle check), disk, inode and PID usage, CPU and memory, network errors, kernel logs (Xid, ECC, OOM), time sync |
| GPUs | DCGM metrics (utilisation, memory, power, temperature, clocks, throttle reasons, ECC, XID, NVLink errors, PCIe replay), health check results, per-pod attribution |
| Network | CNI health, DNS latency and errors, conntrack, IB or RoCE link state, congestion (PFC and ECN) counters |
| Storage | PVC usage, CSI errors, attach and mount latency, filesystem throughput and latency |
| Workloads | Job success, failure and restart rates, time in queue, startup latency, checkpoint age, training throughput (tokens per second), inference latency, errors and SLO burn |
| Platform | Pending reasons, quota usage, GitOps sync status, certificate expiry, backup success, upgrade progress |

When you debug, read this table from the top down. Platform signals say whether a change went wrong. Workload signals show what users feel. Lower layers show where the fault sits. For "training jobs are not starting", check the platform first (was there a change in the last hour?). Then check the workload (is the queue stalled, or are jobs starting and failing?). Then check the GPU and node rows (is there anywhere to run?). Finally check the control plane, because a slow API server stops everything before any pod is created.

The usual stack is Prometheus (installed with kube-prometheus-stack) with Alertmanager and Grafana. Loki or Elastic stores logs. OpenTelemetry carries traces. The DCGM exporter, node problem detector, kube-state-metrics and blackbox probes supply the rest. Thanos, Mimir or VictoriaMetrics keep long-term data. The observability section of this chapter goes deeper on each piece.

#### SLOs

An SLO is a target for something a user feels. Examples are job start latency (p95 from admission to running), inference availability and latency, platform API availability, node repair time, checkpoint success and GPU health fraction. Each SLO has an error budget, which is the failure the target still allows. A data scientist cares that the job sat in the queue for an hour, not that one GPU is hot. Node and GPU signals are evidence when an SLO is at risk.

Page only for symptoms that threaten an SLO. Examples are the API being down, many nodes NotReady, a stalled queue and inference SLO burn. Everything else becomes a ticket. One failed fan is a ticket. A stalled queue for every team is a page.

#### Runbooks (examples to write and test)

A runbook is a checklist for someone who is tired and under pressure. Each step names one command or check, what a good result looks like, and what to do if the result is bad. Here is a starting set.

1. NotReady node or a GPU off the bus: cordon, collect `nvidia-bug-report`, `dmesg` and a DCGM diagnostic, drain, reboot or reset, and escalate to hardware if the problem persists.
2. High API server latency: check API priority and fairness, etcd fsync, noisy clients and webhooks. The upgrades part of this chapter covers the etcd side.
3. etcd quorum loss or restore: follow the etcd backup and restore steps in the upgrades part of this chapter.
4. Pending GPU pods: follow the pending-reason decision tree in the troubleshooting part of this chapter.
5. Stuck or hung training job: check collective timeouts, NCCL debug output, node health and rank isolation.
6. DNS failure, CNI IP address exhaustion, certificate expiry or an image registry outage: follow the DNS, network, certificate and registry checks in this chapter.
7. Failed rolling upgrade: roll back with the steps in the upgrades part.
8. Security incident: isolate a compromised pod or credential using the security controls part of this chapter.

#### Change management

Classify each change as standard (pre-approved, done many times, low risk), normal (reviewed first) or emergency (skips the wait and is written up afterwards). Use progressive delivery, such as canary clusters or pools. Freeze changes around key training runs. Keep a visible change calendar, announce drains in advance, and feed post-incident reviews back into automation and alert tuning.

### 3. Common mistakes

#### Basics before you start

In simple words, these are the habits that cause most problems in this area. Each one looks harmless on day one, and each one costs time later. Use the list as a checklist when you review a change.

A tiny example: a pod with a missing readiness probe is marked Ready too early, so traffic reaches it before the app can answer. A check of the probe in review would have caught it.

- Self-managed Kubernetes without staff for upgrades, etcd, certificates and patching. The opposite mistake is a managed service when you need features the provider does not expose.
- One giant cluster with no isolation, or dozens of tiny clusters with no fleet management.
- Patching nodes in place and letting them drift. Sending workloads to nodes that have not passed a validation gate.
- Draining everything at once, with no PDBs or checkpoint coordination.
- Upgrading Kubernetes without checking driver, CNI and operator compatibility.
- No capacity model, so shortages are found from user complaints and idle GPUs go unmeasured.
- Alert fatigue from node-level noise while user-facing SLO alerts are missing.
- No tested runbooks, and reliance on tribal knowledge.
- Treating the management cluster casually, with no backups of its GitOps or Cluster API state.
- Ignoring hardware reality: no spare nodes and no automated repair workflow.

### 4. Interview angles

#### Basics before you start

In simple words, these questions test whether you can explain the ideas and reason about them under pressure. Answer each one in two or three sentences. Start in plain words, then add the object names.

A strong answer names the trade-off first, gives the reasoning, then says what you would measure to check the decision.

- Managed or self-managed Kubernetes for a GPU training platform: how do you decide?
- One cluster or many? How do you decide where the cluster boundaries go?
- Walk me through safely maintaining 500 GPU nodes, covering patching, drains and validation.
- How do you manage capacity and prevent idle GPU waste?
- How do you keep add-ons and the GPU stack consistent across clusters?
- What do you monitor in a GPU Kubernetes platform, and what do you page on?
- What is Cluster API, and when is it useful?
- How do you handle a node with a failing GPU automatically?

### How it fails

In simple words, these are the failures seen most often in this section. Each item gives the symptom, the cause and the first check.

1. **A node joins and jobs crash on it right away.** The node took work before its drivers, fabric or storage were ready, which is a blackhole node. Check that the validating taint is still on, and run the health gates before you remove it.
2. **A drain hangs with a PDB message.** A budget allows no more evictions. Read the message, scale the app up or adjust the budget, and then run the drain again.
3. **A drain is refused for DaemonSet pods.** The command was missing `--ignore-daemonsets`. Add the flag, because node agents will restart on the node anyway.
4. **A drain is refused for pods with local storage.** The command was missing `--delete-emptydir-data`. Confirm the scratch data can be lost, or checkpoint first.
5. **A node keeps different software from its neighbours.** It was patched in place and drifted. Replace it from the golden image rather than fixing it by hand.
6. **A decommissioned node still shows in lists.** The Node object was never deleted, or its PV attachments remain. Run `kubectl delete node` and check the VolumeAttachments.
7. **Engineers are paged all night for one bad fan, but nobody is paged for a stalled queue.** The alert rules watch hardware, not the SLO. Move the page to the SLO symptom and make the hardware alert a ticket.

### Summary

Look at managed services and existing installers before you build anything, and let automation guide your choices. Work through the architecture and topology questions, especially the uncommon requirements. Map infrastructure dependencies into your deployment process. Decide how you will manage the machines under your clusters, and understand the containerized control-plane components. Build consistent patterns for installing add-ons, version your platform, and set up day-2 management and upgrade paths before production workloads arrive.

### Checkpoint questions (20)

<details>
<summary>1. At what worker-node counts should you move from colocated (stacked) `etcd` to dedicated `etcd` machines, and why shouldn't you put a load balancer between `kube-apiserver` and `etcd`?</summary>

- **Up to 50 worker nodes:** stacked `etcd` on control-plane nodes is generally enough.
- **Over 50:** strongly consider dedicated hosts so `kube-apiserver` and `kube-controller-manager` bursts cannot starve `etcd`.
- **Over 200:** plan a dedicated 3- or 5-node `etcd` cluster with dedicated local NVMe from day 1.
- **No LB:** the `etcd` Go client embedded in `kube-apiserver` knows cluster topology and Raft leadership. Give it all member URLs (`--etcd-servers=https://etcd1:2379,https://etcd2:2379,https://etcd3:2379`). It keeps health-checked gRPC streams to every member, routes writes to the leader and fails over at once. A TCP load balancer adds latency and a single point of failure.
</details>

<details>
<summary>2. What is the "Characteristic-Based" vs "Role-Based" node pool difference, and what are the CPU:Memory ratios of `C5`, `M5`, `R5`?</summary>

- **Characteristic-based:** nodes grouped by hardware profile so workloads with specific ratios or accelerators bin-pack without stranding resources. Compute-optimized `C5` is **1 vCPU : 2 GiB**, general-purpose `M5` is **1 : 4 GiB**, and memory-optimized `R5` is **1 : 8 GiB**. GPU-accelerated pools (`P4d`/`P5`, `A3`, `HGX`) carry 8 GPUs plus high-bandwidth RDMA NICs.
- **Role-based:** a pool dedicated to one operational tier, set with taints and `nodeSelector`s, which isolates blast radius and noisy neighbors. Examples are a `system` pool (CoreDNS, monitoring, operators) and a dedicated `ingress` or `edge` pool.
</details>

<details>
<summary>3. Compare "One Large Shared Cluster" vs "Cluster-per-Workload-Class" for a 1,000-GPU AI platform.</summary>

- **One shared cluster:** maximizes GPU pooling and borrowing. Inference bursts into training GPUs by day, and batch training uses them overnight through Kueue cohorts. It also has one control plane to upgrade. The downside is that a bad CRD, webhook or control-plane upgrade hits training and live inference together.
- **Per-workload-class** (a production inference cluster plus a large shared training cluster): inference gets its own SLOs, security boundaries and `KubeletConfiguration` (`single-numa-node`, strict `PDB`s). Training uses `best-effort` and gang scheduling, so a 2,000-pod training burst never hurts inference tail latency.
</details>

<details>
<summary>4. Why must a new or repaired GPU node join with a `validating` taint, and what five checks must pass before it is removed?</summary>

An untainted node lets `kube-scheduler` place production training Pods on it within milliseconds of `Ready=True`. This can happen before the GPU device plugin initializes, or with a degraded PCIe link, a bad InfiniBand cable or a missing NVMe mount. Jobs then crash immediately, which is called a "blackhole node". A validation Job that tolerates `validating=true` runs five gates. A controller removes the taint only when all of them pass:
1. GPU presence and driver or Fabric Manager health (`nvidia-smi` plus `dcgmi diag -r 2/3`).
2. Intra-node NVLink bandwidth (`nccl-tests` `all_reduce_perf` across all 8 GPUs).
3. Inter-node RDMA or InfiniBand link speed (`ib_write_bw` or `all_reduce_perf` against a reference peer).
4. End-to-end jumbo MTU (`ping -M do -s 8868`).
5. Shared storage mount, and local NVMe `fio` IOPS and throughput.
</details>

<details>
<summary>5. What is the difference between `kubectl cordon` and `kubectl drain`, and which flags are typical?</summary>

- **`cordon`:** sets `node.spec.unschedulable = true` (taint `node.kubernetes.io/unschedulable:NoSchedule`). Existing Pods keep running, and only new Pods are kept off.
- **`drain`:** cordons first, then calls the Eviction API (`POST /api/v1/namespaces/.../pods/<name>/eviction`) on every Pod. It respects `PodDisruptionBudget`s and `terminationGracePeriodSeconds`.
- **Typical:** `kubectl drain <node> --ignore-daemonsets --delete-emptydir-data --grace-period=600 --timeout=30m`. `--ignore-daemonsets` skips node agents (CNI, CSI, device plugins) that would be rescheduled straight back. `--delete-emptydir-data` confirms that scratch data is lost.
</details>

<details>
<summary>6. What four conditions make `kubectl drain` fail or hang, and how do you handle each?</summary>

1. **PDB with `disruptionsAllowed == 0`** (`minAvailable` equals the current Ready replicas, or replacements are stuck `Pending` for lack of capacity). Add capacity or fix the strict PDB.
2. **DaemonSet or `emptyDir` Pods** when `--ignore-daemonsets` or `--delete-emptydir-data` were omitted.
3. **Bare Pods with no controller.** `drain` refuses them, because nothing recreates them. Add `--force` or put them under a controller.
4. **Pods stuck `Terminating`** from hung NFS or Lustre I/O (`D` state) or from unfulfilled finalizers.
</details>

<details>
<summary>7. How should a platform drain a GPU node running a multi-day distributed training job?</summary>

1. **Cordon immediately** so no new jobs land.
2. **Trigger an on-demand checkpoint.** Send the framework's checkpoint signal (for example `SIGUSR1`), or send `SIGTERM` with `terminationGracePeriodSeconds: 600`, or set a Kueue or JobSet drain annotation. Every rank then writes a consistent checkpoint to shared storage.
3. **Evict and drain after the checkpoint completes.** Kueue, `JobSet` or `PyTorchJob` reschedules the job onto a healthy spare from the latest checkpoint.
</details>

<details>
<summary>8. What is the difference between "GPU Allocation Efficiency" and "GPU Utilization Efficiency", and what does a large gap mean?</summary>

- **Allocation:** `sum(Pod GPU Requests) / sum(Node Allocatable GPUs)`. This is the share of GPUs reserved by scheduled Pods.
- **Utilization:** `Active GPU Compute Duty Cycle (DCGM_FI_DEV_GPU_UTIL / SM_ACTIVE) / sum(Node Allocatable GPUs)`. This is the share of GPUs actually executing CUDA kernels.
- **Gap** (for example 95% allocated but 18% utilized): GPUs are held by idle Jupyter notebooks, `sleep infinity` debug pods, CPU-bottlenecked data loaders or hung NCCL jobs. Fix it with idle-notebook culling, TTLs and per-team utilization showback.
</details>

<details>
<summary>9. Why prefer "Immutable Node Replacement" over in-place `apt-get upgrade`/SSH patching on a 500-node GPU cluster?</summary>

In-place upgrades across 500 nodes drift. DKMS builds fail on 3 nodes, `nvidia-fabricmanager` versions mismatch, configs are left behind, and restarts only partly finish. The result is "snowflake" nodes where training fails mysteriously whenever a job lands on node #147.

Build a versioned, tested **golden OS image** with Packer and Ansible. The image holds the matched kernel, NVIDIA driver, OFED, `containerd` and `kubelet`. Roll it out through a Cluster API `MachineDeployment` or PXE re-imaging, and pass each node through the `Validating` taint gate. Then every node in a pool is byte-for-byte identical.
</details>

<details>
<summary>10. What belongs in a GPU Kubernetes Platform "Compatibility Matrix", and why can't components be upgraded independently?</summary>

Each release locks and tests **8 coupled versions**:
1. Host Linux kernel
2. NVIDIA GPU driver and Fabric Manager (`550.x`/`560.x`)
3. Mellanox OFED or DOCA-Host driver, plus NIC and switch firmware
4. `containerd`, `runc` and NVIDIA Container Toolkit
5. Kubernetes minor version (`1.30`/`1.31`)
6. CNI (`Cilium`/`Calico`) and CSI driver
7. NVIDIA GPU Operator and Network Operator charts
8. CUDA runtime in users' base containers (`nvcr.io/nvidia/pytorch:24.xx`)

They depend on each other. A kernel upgrade that was not tested against the NVIDIA driver and the MOFED DKMS matrix can break `nvidia-peermem.ko` (the module for GPUDirect RDMA). Kubernetes beyond what your CNI or GPU Operator supports can break CRD API versions.
</details>

<details>
<summary>11. What is `Cluster API` (`CAPI`), and what are its core Custom Resources?</summary>

Cluster API is a Kubernetes subproject. It uses declarative CRDs and operators in a **management cluster** to provision, upgrade, scale and heal **workload clusters** across cloud and bare-metal providers.
- **`Cluster`:** top-level definition (network CIDRs, control-plane endpoint, infrastructure reference).
- **`KubeadmControlPlane` (`KCP`):** lifecycle, certificates and rolling upgrades of control-plane nodes.
- **`MachineDeployment` to `MachineSet` to `Machine`:** like `Deployment` to `ReplicaSet` to `Pod`, but for nodes. Updating the OS image or the Kubernetes version triggers a rolling replacement governed by `maxSurge` and `maxUnavailable`.
- **`Metal3MachineTemplate`, `AWSMachineTemplate`, `GCPMachineTemplate`:** provider-specific spec. Metal3 uses **Ironic** over IPMI or Redfish to PXE-boot and image bare-metal GPU servers.
</details>

<details>
<summary>12. How does a Cluster API `MachineHealthCheck` automate dead-node replacement?</summary>

It watches `Node` conditions (`Ready: Unknown` or `False`, or Node Problem Detector conditions such as `GPUXidFatal: True`). If a node stays unhealthy past `timeout` (for example `5m`), the check marks the CAPI `Machine` for remediation. The node is drained. The infrastructure provider (the cloud API, or Metal3 through the Ironic BMC) terminates or re-images it, and a replacement is provisioned. Always set **`maxUnhealthy`** (for example `"10%"` or `2`). Without it, a network partition or power blip could trigger mass deletion across the cluster.
</details>

<details>
<summary>13. What is the "Self-Contained (Pivoted) Cluster API" pattern (`clusterctl move`), and why does it help with `Cluster Autoscaler`?</summary>

If a workload cluster's `Cluster` and `MachineDeployment` objects live only on an external management cluster, any outage there breaks autoscaling on every workload cluster. It also requires cross-cluster admin credentials. `clusterctl move` **pivots** the workload cluster's own CAPI controllers and custom resources into the cluster itself after bootstrap. Each cluster then becomes self-contained and autonomous for autoscaling and node healing.
</details>

<details>
<summary>14. What are `Sonobuoy` and `kube-bench`, and when do you run them?</summary>

- **`Sonobuoy`:** a CNCF conformance runner. It runs the Kubernetes end-to-end conformance tests in your cluster to verify that it (including CNI, CSI and DNS) behaves like upstream. Run it after the initial build, and after every minor Kubernetes or CNI upgrade in staging.
- **`kube-bench`:** automated **CIS Kubernetes Benchmark** checks. It inspects `/etc/kubernetes/manifests`, `/var/lib/kubelet/config.yaml`, permissions on `/etc/kubernetes/pki`, and TLS flags on control-plane and worker nodes.
</details>

<details>
<summary>15. What are the five most actionable user-facing SLOs for an internal GPU Kubernetes platform?</summary>

1. **Control-plane API availability and latency:** for example, 99.95% of non-watch calls succeed, with p99 under 1 second.
2. **GPU fleet availability ("goodput readiness"):** the share of contracted GPUs that are `Ready`, validated and un-quarantined (97% or more).
3. **Admitted job startup latency:** p95 from Kueue `Admitted=True` to `ContainersReady=True`, excluding user-code bugs, under 90 seconds with cached images.
4. **Inference gateway availability and TTFT/ITL latency:** 99.9% non-5xx responses, and p95 time to first token within target.
5. **Checkpoint storage write availability and bandwidth:** 99.99% of commits succeed at the target GB/s.
</details>

<details>
<summary>16. Why page on "Symptom / SLO Burn-Rate" alerts rather than raw single-node hardware alerts?</summary>

In a 2,000-GPU cluster, GPUs, transceivers and NVMe drives fail several times a week. Paging at 3 a.m. for each XID error, even after automation has cordoned the node, drained the job to a spare and opened a hardware ticket, causes alert fatigue and missed real outages.
- **Ticket:** a single-node GPU fault while the spare pool has headroom.
- **Page:** high SLO burn. Examples are the API server down, a degraded `etcd` quorum, more than 5% of a GPU pool `NotReady`, a spare pool that is exhausted (0 spares), or an inference gateway 5xx spike.
</details>

<details>
<summary>17. Walk through the Day-2 runbook for `Xid 79` (GPU fell off the bus) or `Xid 48/74` (DBE ECC / NVLink error).</summary>

1. **Detect and tag:** `node-problem-detector` or `dcgm-exporter` spots the fatal XID in `dmesg` or NVML, and sets Node condition `GPUHealth=False` or taint `nvidia.com/gpu-fault=Xid79:NoSchedule`.
2. **Cordon** within the concurrency budget, so no new jobs land.
3. **Collect forensics before reboot:** `nvidia-bug-report.sh`, `dmesg -T`, `lspci -vvv`, and DCGM telemetry sent to object storage.
4. **Checkpoint and drain:** signal the Pods to checkpoint, then run `kubectl drain --ignore-daemonsets --delete-emptydir-data`. Kueue or JobSet reschedules the job onto a spare.
5. **Remediate and re-validate:** apply the `validating` taint, then cold power-cycle through the BMC or Redfish (`ipmitool chassis power cycle`, because a warm reboot often cannot recover `Xid 79`). Then run `dcgmi diag -r 3` and NCCL validation.
6. **Uncordon or quarantine:** if validation passes, remove the taint and uncordon. If it fails again, set `Quarantined` and file an automated RMA ticket with the serial number and asset tag.
</details>

<details>
<summary>18. How do you prevent "Snowflake Add-On Sprawl" across 10 clusters in a multi-cluster AI fleet?</summary>

1. Manage every add-on (`cilium`, `coredns`, `cert-manager`, `gpu-operator`, `network-operator`, `kueue`, `kube-prometheus-stack`, `kyverno`) from **one GitOps repo**. Use Argo CD `ApplicationSet`s or Flux overlays in **rings** (`lab`, `staging`, `prod-canary`, `prod-fleet`).
2. Encode the **compatibility matrix** in CI, so a `gpu-operator` or `cilium` upgrade is tested in `lab` and `staging` before `prod`.
3. Enable drift detection (`selfHeal: true` or drift alerts), so a manual `helm upgrade` or `kubectl edit` is rejected or reverted.
</details>

<details>
<summary>19. How do you size N+k "Spare Node Headroom" for a 128-node (1,024-GPU) training cluster?</summary>

Track node **`MTBF`** (mean time between failures) and hardware **`MTTR`** (mean time to repair), including the RMA time. On-prem RMA often takes 3 to 7 days. With about 1.5 node failures per week and a 1-week RMA turnaround, keep **4 to 8 pre-validated spares**. That is 3 to 6% headroom, or one per rack or rail domain. Jobs then reschedule and resume from checkpoints within 2 minutes, instead of waiting days for a hardware swap.
</details>

<details>
<summary>20. How do `OpenCost`/`Kubecost` and DCGM metrics work together for GPU chargeback and showback?</summary>

- **`OpenCost`/`Kubecost`** track Pod requests (`requests.nvidia.com/gpu`, CPU, RAM, PVC storage) and duration. They group the results by namespace and labels (`team`, `project`, `cost-center`), then multiply by the amortized cost per GPU-hour to give **Allocated Cost**.
- Combined with **`DCGM_FI_DEV_GPU_UTIL` and `DCGM_FI_PROF_GR_ENGINE_ACTIVE`**, this yields a per-team efficiency and idle-waste report. For example: *"billed 10,000 H100 GPU-hours this month, 3,200 (32%) at 0% compute in idle notebooks."*
</details>
## 5.20 Upgrades, etcd backup and restore, and disaster recovery

### 1. Versioning and skew

#### Basics before you start

In simple words, version skew means the parts of a cluster run different versions. Some skew is allowed, and Kubernetes publishes exactly how much. A control plane is the set of components that run the cluster's brain: the API server, the scheduler, the controller manager and etcd. A minor version is the middle number in `v1.31.4`. The patch version is the last number.

- Control plane. The API server, scheduler, controller manager and etcd.
- Kubelet. The agent on each worker node.
- Skew policy. The published rule for which versions may run side by side.
- Deprecated API. An API version that still works but is scheduled for removal.

A tiny example: a cluster runs API server 1.31. A worker kubelet at 1.30 is allowed. A kubelet at 1.32 is not, because the kubelet must never be newer than the API server it talks to.

A cluster whose components drift out of step fails quietly. A controller might call an API field that the server does not know. A kubelet might report state that the new API server reads in a different way. Know each part's version, and know which versions it may mix with.

Versions are written `v1.<minor>.<patch>`. A new minor version arrives roughly every four months, and a patch roughly every month. The project supports the three most recent minors, which is about 14 months of patches.

The skew policy works like this. Check the current documentation before you rely on these numbers.

- HA `kube-apiserver` instances may differ by one minor during a rolling upgrade (newest `n`, oldest `n-1`).
- `kube-controller-manager`, `kube-scheduler` and `cloud-controller-manager` must not be newer than the API server, and may be up to one minor older.
- `kubelet` may be up to three minors older than the API server (two before 1.28), but never newer. `kube-proxy` follows the kubelet rule.
- `kubectl` may be one minor away from the API server in either direction.

Every component may lag the API server a little, but none may run ahead of it. The API server understands the newest objects, so it moves first. A kubelet that is ahead of it may send fields the server has never heard of.

So the order is: upgrade the control plane first, then the nodes, one minor at a time (no skipping minors on the control plane), then clients and operators. Upgrading workers first because drains feel safer breaks the rule that nodes never run ahead.

Feature stages matter too. Alpha features are off by default. Beta features are on by default for many APIs, although beta APIs have been off by default since 1.24. GA (generally available) features carry the strongest promise. Deprecated APIs are removed after at least 9 months or 3 releases, and GA APIs are not removed within v1. Removed APIs break manifests, Helm charts and operators that still use them. Two examples are `policy/v1beta1` PodSecurityPolicy and `batch/v1beta1` CronJob, which were both removed in 1.25. Another is `flowcontrol.apiserver.k8s.io/v1beta2`. Always read the changelog's "Urgent upgrade notes" and "Deprecation" sections.

Check components beyond Kubernetes too. These include the container runtime (containerd, matched to the Kubernetes version), the CNI (the Calico or Cilium matrix), CSI drivers and sidecars, ingress controllers, cert-manager, the Prometheus operator, the GPU Operator with its driver, toolkit, device plugin and DCGM, Kueue, training operators, service meshes, Argo CD or Flux, and the CoreDNS and etcd versions that kubeadm ships. Build a compatibility matrix for each target version, as described in the day-two section.

#### Platform versioning

Record the version of every piece: the OS, the packages (including the container runtime), Kubernetes and every add-on. Some teams use the Kubernetes version as the platform version. That causes a problem. A container-runtime security fix released as `v1.18.5` to `1.18.6` looks like a Kubernetes patch change, which wrongly implies the API did not move. Consider independent platform version numbers. Whatever you choose, document it and follow it.

### 2. Upgrade planning

#### Basics before you start

In simple words, planning means you decide what success looks like before you start, write the steps down, and know how to go back. A change window is the agreed time when the change may happen. A rollback is the way back to the old state. A freeze is a period when no changes happen, such as during a large training run.

A tiny example: the plan says "upgrade to 1.31.4 on Tuesday at 22:00. If the first control-plane node fails its health check, restore the etcd snapshot and stop." Everyone on the call knows the rule before the first command runs.

Pre-flight checklist:

1. **Objective and window.** Name the target version (usually the latest patch of the next minor), who is affected, the freeze periods that protect training runs, and the rollback criteria. Write the rollback criteria down before you start.
2. **Release notes.** Read the urgent notes, deprecations, changed defaults, and the notes for kubelet, containerd, CNI and CSI. Read the enhancement proposals that affect your features, such as DRA, sidecars and the cgroup v1 deprecation.
3. **Deprecated and removed APIs.** Detect them with `kubectl get --raw /metrics | grep apiserver_requested_deprecated_apis`, audit logs, `pluto detect-helm` or `detect-files`, `kubent`, `kubectl-convert`, and `helm template | kubeconform -kubernetes-version 1.xx`. Upgrade charts, operators and CRDs to versions that support both the old and new Kubernetes before the cluster upgrade.
4. **Compatibility matrix** of add-ons and the GPU stack against the target. Stage the add-ons that support both versions first.
5. **Backups.** Copy the etcd snapshot off the node. Take PV snapshots or Velero backups of critical namespaces, and export the cluster-scoped config (CRDs, RBAC, webhooks). GitOps is the source for the rest. Verify a restore at least before the first production upgrade.
6. **Health baseline.** All nodes Ready, no crashlooping system pods, normal API and etcd metrics, and `kubectl get pdb -A` audited for zero allowed disruptions. Keep capacity headroom for rolling drains.
7. **Staging rehearsal** on a representative cluster with the same CNI, CSI and GPU stack (ideally a few GPU nodes). Run Sonobuoy conformance and workload smoke tests.
8. **Communication and runbook.** Publish the schedule, the escalation path, the abort and rollback steps, and the success checks.

| Strategy | How | Pros | Cons |
|---|---|---|---|
| **In-place rolling** | Upgrade control-plane nodes one at a time, then drain and upgrade workers pool by pool | No extra capacity beyond headroom; standard | Partial-failure risk; rollback means restoring a backup or downgrading components (not supported for etcd or the API) |
| **Surge node pools** (managed) | Add new nodes on the new version, then drain the old ones | Continuous capacity | Needs spare GPU quota (rare); use `maxUnavailable` instead |
| **Blue/green cluster** | Build a new cluster, then shift workloads gradually (GitOps, MultiKueue, DNS) | Easy rollback; full testing before cutover; clean state | Double capacity (hard for GPUs), data migration, duplicated identity and networking |
| **Cluster API rolling** | Declarative upgrade of `KubeadmControlPlane` and `MachineDeployment` | Automates replace-not-patch | Needs Cluster API maturity |

Pick the strategy whose failure you can recover from fastest. For GPU clusters, in-place rolling with canary pools and strict drain choreography is typical. Blue/green suits major shifts, such as a CNI or GPU stack change, if you can borrow capacity. Each step of the rollout waits for the previous step to pass its check. Do not roll the whole GPU fleet until one canary pool has run the new version under a real job.

#### Quorum trap on dedicated etcd upgrades

Quorum is the number of etcd members that must agree before etcd accepts a write. In a three-member cluster, quorum is two.

- **Subtractive `3 -> 2 -> 3` replacement is dangerous.** Removing a member first (`etcdctl member remove`, then terminating its host) leaves 2 voting members, and quorum for 2 is 2. For the 10 to 15 minutes that the replacement takes to boot and sync, there is zero fault tolerance. One disk stall or network blip on either remaining node loses quorum, and the whole control plane stops.
- **Safer:** upgrade the binaries in place, one node at a time, because the data directory stays warm. Or use additive learner replacement (`3 -> 4 learner -> promote -> remove old -> 3`). This keeps three healthy voters throughout. A learner receives data but does not vote until it has caught up.
- **Air-gapped clusters** (follow the vendor's air-gapped install guide): pre-stage every target image in the local Harbor or mirror (`kubeadm config images list --kubernetes-version v1.31.x`), and pre-populate the OS `apt` or `yum` mirror before `kubeadm upgrade apply` or the vendor's setup workflow.

### 3. kubeadm upgrade procedure

#### Basics before you start

In simple words, kubeadm is the official tool that builds and upgrades a Kubernetes cluster on machines you manage. A static pod is a pod that the kubelet starts from a manifest file in `/etc/kubernetes/manifests`, not one that the API server schedules. The upgrade swaps the binaries and rewrites these files.

A tiny example: on the first control-plane node you run `kubeadm upgrade apply v1.31.x`. kubeadm rewrites the API server manifest to the new image tag, and the kubelet restarts the API server pod with it.

A single minor upgrade, 1.30 to 1.31, is shown below. Verify every command and flag against the documentation for your versions. The first control-plane node gets `kubeadm upgrade apply`, and every other node gets `kubeadm upgrade node`. Finish and check each stage before the next one starts.

```bash
# 0. Pre-flight (on a control-plane node)
kubeadm version; kubectl version; kubectl get nodes -o wide
sudo kubeadm upgrade plan                         # shows available versions, component versions, needed manual actions
sudo ETCDCTL_API=3 etcdctl snapshot save /backup/pre-upgrade-$(date +%F-%H%M).db \
  --endpoints=https://127.0.0.1:2379 --cacert=/etc/kubernetes/pki/etcd/ca.crt --cert=/etc/kubernetes/pki/etcd/server.crt --key=/etc/kubernetes/pki/etcd/server.key

# 1. First control-plane node
sudo apt-mark unhold kubeadm && sudo apt-get update && sudo apt-get install -y kubeadm=1.31.x-* && sudo apt-mark hold kubeadm
sudo kubeadm upgrade plan
sudo kubeadm upgrade apply v1.31.x                # upgrades static pod manifests (apiserver, controller-manager, scheduler, etcd), renews certs, updates kube-proxy and CoreDNS addons, then waits for health
# 2. Drain, upgrade kubelet/kubectl on that node, uncordon
kubectl drain cp1 --ignore-daemonsets
sudo apt-mark unhold kubelet kubectl && sudo apt-get install -y kubelet=1.31.x-* kubectl=1.31.x-* && sudo apt-mark hold kubelet kubectl
sudo systemctl daemon-reload && sudo systemctl restart kubelet
kubectl uncordon cp1

# 3. Other control-plane nodes (one at a time)
sudo apt-get install -y kubeadm=1.31.x-*    # then:
sudo kubeadm upgrade node                         # NOT `apply`: upgrades local static pods using the stored config
# drain, upgrade kubelet/kubectl, restart kubelet, uncordon

# 4. Workers (batches; canary first)
kubectl drain w1 --ignore-daemonsets --delete-emptydir-data --grace-period=600 --timeout=30m
# on w1:
sudo apt-get install -y kubeadm=1.31.x-* && sudo kubeadm upgrade node
sudo apt-get install -y kubelet=1.31.x-* && sudo systemctl daemon-reload && sudo systemctl restart kubelet
kubectl uncordon w1
kubectl get nodes   # VERSION column updates
```

Notes on the procedure:

- Pre-flight is the stage people skip. The snapshot is your way back if the first control-plane node goes wrong.
- `kubeadm upgrade` upgrades etcd to the version bundled for the target, which may change the minor version. Stacked etcd members upgrade with their control-plane node. Do them one at a time, and confirm `etcdctl endpoint health --cluster` between nodes.
- Certificates are renewed during `kubeadm upgrade` unless you pass `--certificate-renewal=false`. That renewal is a useful side effect once a year, as the certificate section explains.
- The configuration lives in `kube-system/kubeadm-config` (`ClusterConfiguration`). To change flags, edit that object and pass `kubeadm upgrade apply --config`. Hand edits under `/etc/kubernetes/manifests` are lost on upgrade unless you express them through `extraArgs`, `extraVolumes` or the `--patches` directory.
- The kubelet config (`/var/lib/kubelet/config.yaml`) is regenerated from the cluster-wide `kubelet-config` ConfigMap on `upgrade node`. Per-node overrides need patches.
- `kubeadm upgrade` updates only CoreDNS and kube-proxy among the add-ons. CNI, CSI, ingress, the GPU Operator, monitoring and the rest are your job.
- With mixed control-plane versions, controllers use older API behaviour. Keep the window short, and do not create or update new fields until every node is upgraded. Each control-plane node takes about 5 to 10 minutes. On workers, the drains take most of the time, so plan the window around them.
- There is **no in-place control-plane downgrade**. etcd data and API storage versions may have advanced. Rollback means restoring the pre-upgrade etcd snapshot with the old binaries and manifests on all control-plane nodes, which is disruptive. The other option is falling back to a blue/green cluster. This is why rehearsal and canaries are critical. Workers can be rolled back one at a time, because older kubelets within the skew are fine. The control plane is a one-way door, and workers are not.

Rehearse on staging. Write down the expected output of each check before you start, and note any gap afterwards. A stage that took longer shows where production will be tight. An unexpected warning shows which release note you skimmed.

#### Managed services

On GKE, EKS and AKS, you upgrade the control plane through the API, the console or Terraform. The provider handles the HA rollout. Then you upgrade node pools by surge or by blue/green node-pool replacement. Use maintenance windows, exclusions and release channels (rapid, regular, stable). For GPU node pools, set `maxUnavailable` and surge according to spare capacity. Disable auto-upgrade for pools with reservations, and pin node image versions until the driver stack is validated. Test the GPU driver bundled with each node image. GKE ties the driver to the node image or version. EKS-optimised GPU AMIs bundle one driver. Auto-upgrades can break custom stacks, so use maintenance exclusions during critical training runs. You still own the GPU stack.

### 4. Backing up and restoring etcd

#### Basics before you start

In simple words, etcd is the database that holds every object in the cluster, such as pods, Secrets and deployments. A snapshot is a copy of that database at one moment. A restore builds a new etcd data directory from a snapshot. A cluster's recovery speed depends on how good your last snapshot is.

- etcd member. One etcd server in the cluster.
- Snapshot. A single-file copy of the etcd database.
- RPO (recovery point objective). The most data you can afford to lose, measured as time.
- RTO (recovery time objective). The longest outage you can afford, measured as time.

A tiny example: a snapshot taken at noon is your state at noon. If the cluster breaks at 2 p.m., anything created between noon and 2 p.m. is gone after a restore.

Every object the cluster knows lives in etcd, so the snapshot decides how fast you recover.

#### Backup

```bash
export ETCDCTL_API=3
EP="--endpoints=https://127.0.0.1:2379 --cacert=/etc/kubernetes/pki/etcd/ca.crt --cert=/etc/kubernetes/pki/etcd/server.crt --key=/etc/kubernetes/pki/etcd/server.key"
etcdctl $EP snapshot save /backup/etcd-$(hostname)-$(date -u +%FT%H%M%SZ).db
etcdutl snapshot status /backup/etcd-....db -w table       # hash, revision, total keys, size (integrity check)
sha256sum /backup/etcd-....db > /backup/etcd-....db.sha256
# Ship off-cluster, encrypted, versioned, immutable (object lock); retain per policy
aws s3 cp /backup/etcd-....db s3://dr-bucket/etcd/ --sse aws:kms
# Also back up: /etc/kubernetes/pki (CA keys!), /etc/kubernetes/*.conf, /etc/kubernetes/manifests, kubeadm config, encryption config + KMS keys
```

Save the snapshot, verify it with `etcdutl snapshot status`, write a checksum, and copy it off the node with encryption and object lock. A copy on the cluster's own disk is not a backup. Also back up `/etc/kubernetes/pki` (the CA keys), `/etc/kubernetes/*.conf`, the manifests, the kubeadm config, and the encryption config with its KMS keys. Certificates and configuration sit outside etcd, so the snapshot does not include them.

Automate the backup with a CronJob on a control-plane node (using hostNetwork and hostPath mounts of the PKI and backup directory), or with a systemd timer that runs every 15 to 60 minutes. Velero does not back up etcd directly. The options are Gardener's `etcd-backup-restore` and cloud disk snapshots. Disk snapshots work at the disk level and may capture etcd in the middle of a write, so use them only as a secondary copy.

Snapshots contain every Secret. They are encrypted only if encryption at rest is enabled, and with a KMS you also need the KMS key. Treat backups as top secret. Store the cluster CA private keys securely, and alert when a backup fails or is older than your RPO.

A hot backup is a consistent point-in-time snapshot. etcd keeps a revision history (MVCC, multi-version concurrency control), so a snapshot reads one consistent moment. One healthy member is enough. The size is roughly the database size, from hundreds of MB to a few GB.

#### Restore scenarios

First ask whether quorum is intact. If a majority still answers, replace the broken member. If the majority is gone, restore from a snapshot.

#### A. One etcd member failed, quorum intact

Replace the member. Do not restore:

```bash
etcdctl $EP member list -w table
etcdctl $EP member remove <failed-member-id>          # remove the dead one FIRST
# rebuild the node; for kubeadm stacked etcd: on a new control-plane node run `kubeadm join --control-plane ...` (adds a learner, promotes)
etcdctl $EP member list -w table; etcdctl $EP endpoint health --cluster
```

Be sure you have the right member ID. Removing a healthy member turns a repair into an outage.

#### B. Quorum lost or data corrupted

A restore from a snapshot creates a **new cluster** with a new cluster ID. Every member must restore from the same snapshot.

```bash
# 1. Stop API servers and etcd on ALL control-plane nodes (kubeadm: move static pod manifests away)
sudo mkdir -p /etc/kubernetes/manifests.disabled && sudo mv /etc/kubernetes/manifests/{kube-apiserver,etcd}.yaml /etc/kubernetes/manifests.disabled/
sudo crictl ps | grep -E 'etcd|apiserver'   # wait until gone
# 2. On each control-plane node restore the snapshot into a fresh data dir with its own name/peer URL
sudo mv /var/lib/etcd /var/lib/etcd.bak-$(date +%s)
sudo etcdutl snapshot restore /backup/etcd-snap.db \
  --name cp1 --data-dir /var/lib/etcd \
  --initial-cluster cp1=https://10.0.0.11:2380,cp2=https://10.0.0.12:2380,cp3=https://10.0.0.13:2380 \
  --initial-advertise-peer-urls https://10.0.0.11:2380 --initial-cluster-token etcd-restore-$(date +%s)
# (repeat on cp2, cp3 with their names/URLs; ensure the manifest's --initial-cluster flags match, kubeadm manifests use these defaults)
# 3. Restore manifests (etcd first, wait healthy; then kube-apiserver)
sudo mv /etc/kubernetes/manifests.disabled/etcd.yaml /etc/kubernetes/manifests/
etcdctl $EP endpoint health --cluster
sudo mv /etc/kubernetes/manifests.disabled/kube-apiserver.yaml /etc/kubernetes/manifests/
kubectl get nodes; kubectl get pods -A
```

The order is deliberate. Stop the writers first, so nothing changes the data. Bring etcd back before the API server. Keep the old data directory under a backup name. Each step is reversible until the API server writes again.

In a lab, you can restore one member with `--initial-cluster cp1=...` only, which gives a one-node cluster. Then add the other members with `member add`, using empty data directories. For total loss, rebuild the nodes with the same hostnames, IPs and certificates from backups, restore the snapshot, and then rejoin the nodes.

Expect the state to rewind to the snapshot time. Objects created later are gone. Their pods keep running until the kubelets reconcile, and then the orphaned containers are removed. Deleted objects come back. PV and PVC bindings may not match cloud disks created after the snapshot. Here is an example. A snapshot is taken at noon. At 2 p.m., a team scales a Deployment from 2 to 8 replicas and creates a learning-rate ConfigMap. etcd then corrupts, and you restore the noon snapshot. The ConfigMap is gone, and the Deployment returns to 2 replicas. The 8 GPU pods linger briefly, and then the controllers remove the extras. The team must recreate the ConfigMap from Git and scale again. So any change made after the snapshot must be recorded somewhere else, such as Git, so it can be replayed.

Node leases and status refresh quickly. Controllers reconcile to the restored desired state. Jobs may run again, and operator status can be stale. Certificates and tokens issued after the snapshot are invalid. Service account tokens may be bound to objects that no longer exist. Restart the controllers and operators, and reconcile the external state, including cloud resources, DNS and load balancers. Informers must relist when resource versions reset, which causes a short burst of load.

#### C. Control plane lost but etcd data intact on disk

Rebuild the nodes, then copy the etcd data directory and the PKI back, or restore the latest snapshot. Copying the data directory keeps the newest writes, so prefer it when you still have the disk.

#### D. Certificates expired

This is a common outage after one year. Run `kubeadm certs check-expiration`, then `kubeadm certs renew all` on each control-plane node. Restart the static pods by moving the manifests out and back, or by restarting the kubelet. If rotation failed, renew the kubelet client and serving certificates too, then update the `admin.conf` copies. The certificate section covers the details. Alert on expiry well ahead of time, so renewal stays a planned task.

#### E. Namespace or critical object deleted by accident

Re-sync from GitOps, or restore from Velero. You can also restore an etcd snapshot into a scratch cluster, extract the objects with `kubectl get -o yaml`, and re-apply them to production. This is safer than rewinding production, which undoes every good change made since the snapshot.

Match the scenario to your failure before you touch any manifest. Here is an example. The API is slow, one control-plane node is unresponsive, and a certificate-expiry warning has appeared at the same time. A dead node with intact quorum is a member replacement. A slow API with healthy etcd points to clients and webhooks. The expiry warning is a renewal to do now. Sort the alerts first, rather than restoring a snapshot for everything.

#### Test restores

A backup that you never restored is only a hope. Run quarterly restore drills into an isolated VM cluster. Measure the RTO, and verify that the cluster boots, the objects exist and a sample workload runs. Disable external side effects. Scale the controllers down, block egress and remove cloud credentials. A restored cluster thinks it owns your load balancers and disks, and it can delete live production resources. Before you start, list everything the drill cluster could touch. That includes mounted cloud credentials, load balancers it could reconcile, DNS zones and buckets. If any of them reach production, change the drill cluster before you start.

### 5. Failure scenarios and responses

#### Basics before you start

In simple words, this table lists failures that happen to real clusters. For each one, it names the impact, meaning what users feel, and the response, meaning what you do first. Read the impact column to decide how urgent the failure is. Use the response column as the first draft of your runbook.

A tiny example: one control-plane node dies. The cluster still works, because two of three etcd members remain. The response is to replace the member, not to restore a snapshot.

| Scenario | Impact | Response |
|---|---|---|
| One control-plane node dies | HA continues; etcd 2 of 3 | Replace member (remove, then add), rejoin control plane |
| Two of three etcd members die | API read-only or unavailable; workloads keep running | Restore quorum: bring back a member or restore from snapshot; avoid adding members before removing the dead ones |
| etcd DB full (NOSPACE) | Writes fail | Compact, defragment, disarm the alarm; find the churn source |
| All control-plane nodes lost | No API; workloads run until nodes churn | Rebuild from snapshot and PKI backup, rejoin nodes |
| Certificates expired | API and kubelets reject TLS; nodes NotReady | Renew certs, restart components; expiry alerts and an annual renewal or upgrade cadence |
| Failed minor upgrade (control plane) | Component crash-loop, API errors | Check static pod logs; fix config; if irrecoverable, restore the pre-upgrade snapshot and old manifests |
| Bad CNI, CSI or operator upgrade | Network or storage broken for new pods | Roll back through GitOps; revert node by node; keep old DaemonSet versions available |
| Accidental `kubectl delete ns` | Namespace content destroyed (PVs may survive with `Retain`) | Re-sync from Git, Velero restore, PV `Retain` rebinding; RBAC to prevent it |
| Corrupted or poisoned admission webhook blocks everything | Writes rejected | Delete or patch the webhook configuration (emergency), fix failurePolicy, scope exclusions |
| Region or zone outage | Cluster or capacity gone | Fail over per DR tier: traffic shift, standby cluster, restore data in another region |
| Ransomware or credential compromise | Data and cluster at risk | Immutable backups, break-glass rebuild, rotate CA and secrets, forensic isolation (see the security controls section) |

Many responses depend on a snapshot, a Velero backup or a GitOps repo. Confirm that these exist and work before you need them.

### 6. Common mistakes

#### Basics before you start

In simple words, these are the habits that cause most problems in this area. Each one looks harmless on day one, and each one costs time later. Use the list as a checklist when you review a change.

A tiny example: a pod with a missing readiness probe is marked Ready too early, so traffic reaches it before the app can answer. A check of the probe in review would have caught it.

- Skipping minor versions, upgrading nodes before the control plane, or ignoring the skew policy.
- No pre-upgrade etcd snapshot, backups that were never restored, or backups stored on the same nodes or disks.
- Not scanning for deprecated APIs, or upgrading operators after the cluster when they are incompatible.
- Losing hand-edited static pod manifests in an upgrade, and not tracking the kubeadm config.
- Draining GPU nodes without checkpoint coordination, or PDBs that deadlock drains.
- Upgrading kernel, driver and Kubernetes at once, so you cannot bisect failures.
- Adding an etcd member before removing the dead one, or running two-member etcd clusters.
- Forgetting the CA private key and the encryption or KMS keys in DR plans, or leaving Secrets in unencrypted snapshots.
- Restoring a cluster that then competes with the live one for cloud resources.
- Treating snapshots as backups, or ignoring object-storage versioning and immutability.
- DR plans that assume GPUs will be available in the standby region.
- No game days, and untested runbooks.

### 7. Interview angles

#### Basics before you start

In simple words, these questions test whether you can explain the ideas and reason about them under pressure. Answer each one in two or three sentences. Start in plain words, then add the object names.

- "Walk through upgrading a production Kubernetes cluster. What order? What do you check first? How do you roll back?"
- "What is the version skew policy?"
- "How do you find deprecated API usage before an upgrade?"
- "How do you back up and restore etcd? What happens to the cluster when you restore?"
- "A control-plane node died permanently. How do you replace its etcd member?"
- "How would you design DR for a GPU training platform? What are RPO and RTO for training vs inference?"
- "How do you upgrade GPU drivers across hundreds of nodes without killing training jobs?"
- "What is in a complete Kubernetes backup strategy?"

### How it fails

In simple words, these are the failures seen most often in this section. Each item gives the symptom, the cause and the first check.

1. **A controller calls a field that the API server does not know.** A control plane was upgraded before the controller, or the controller is ahead of the API server. Check the component versions in `kubectl version` and the controller's logs, then match the versions to the skew policy.
2. **A kubelet fails to register after an upgrade.** The kubelet is newer than the API server, which breaks the skew rule. Check `kubectl get nodes -o wide` for the kubelet version, and bring the control plane up first.
3. **A manifest stops applying after a minor upgrade.** It uses an API version that was removed. Scan the manifests and the cluster for the deprecated API before the upgrade, and convert them.
4. **The control plane will not come back after `kubeadm upgrade apply`.** A component crash-loops on the new manifest. Read the static pod logs with `crictl logs`, fix the config, or restore the pre-upgrade snapshot if the failure cannot be fixed.
5. **A worker shows an old VERSION after the upgrade.** The kubelet was not restarted, or the package install failed. Check `systemctl status kubelet` and the package version on the node.
6. **Hand-edited manifest flags disappear.** The upgrade regenerated the manifest from `kubeadm-config`. Move the flag into `ClusterConfiguration` and apply it with `--config`.
7. **Etcd member health drops during a stacked upgrade.** Two members were upgraded at once. Stop, confirm health with `endpoint health --cluster`, and continue one node at a time.
8. **The restored cluster deletes production load balancers.** The drill cluster still had cloud credentials. Stop it, remove the credentials, and check the cloud audit log for what it touched.
9. **etcd reports `mvcc: database space exceeded`.** The database hit its quota (NOSPACE). Compact the revision history, defragment, then disarm the alarm. Find the source of the churn.
10. **A member will not rejoin after removal.** The node was rebuilt with the same name but with old data. Clear the old data directory on that node, then join it again as a new member.
11. **Restored objects appear, then vanish.** A controller or GitOps tool is still reconciling an old desired state. Pause it, check the source of truth, and then resume.
12. **An upgrade has no pre-upgrade snapshot.** The team skipped the backup step, so there is no way back. Take the snapshot and check it before the next upgrade.
13. **A failed minor upgrade cannot be reversed.** The etcd data was rewritten by the new version. Restore the pre-upgrade snapshot with the old binaries, which is the only supported rollback for the control plane.
14. **A CNI upgrade breaks pod networking on half the nodes.** The rollout was not staged. Revert the DaemonSet node by node, and keep the previous version available until the new one is proven.

### Checkpoint questions (20)

<details>
<summary>1. What is the Kubernetes Version Skew Policy across `kube-apiserver`, `kube-controller-manager`, `kube-scheduler`, `kubelet`, `kube-proxy` and `kubectl`, and why does it dictate the upgrade order?</summary>

- **HA `kube-apiserver` instances:** at most **1 minor** apart (`1.30` and `1.31` during a rolling upgrade).
- **`kube-controller-manager`, `kube-scheduler`, `cloud-controller-manager`:** never newer than the `kube-apiserver`, and up to **1 minor older**.
- **`kubelet` and `kube-proxy`:** never newer, and up to **3 minors older** (`n-3` from 1.28, `n-2` before).
- **`kubectl`:** **1 minor newer or older** (`n+1` to `n-1`).

No component except `kubectl` may be newer than `kube-apiserver`. So upgrade the control plane first, then the worker `kubelet`s one minor at a time.
</details>

<details>
<summary>2. How do you detect whether any workload, Helm chart or Operator still calls a deprecated Kubernetes API that the next minor removes?</summary>

1. **Live metric:** `kubectl get --raw /metrics | grep apiserver_requested_deprecated_apis` shows every deprecated `(group, version, resource, removed_release)` that is actually requested.
2. **Audit logs:** filter for the annotation **`k8s.io/deprecated: "true"`** with `k8s.io/removed-release: "1.xx"`, to find the exact `user.username` or ServiceAccount.
3. **Scanners:** `kubent` against the live cluster (it scans `helm.sh/release.v1` Secrets and `last-applied-configuration` annotations), and `pluto detect-files` in GitOps CI.
</details>

<details>
<summary>3. In a 3-node HA `kubeadm` control-plane upgrade, what is the difference between `kubeadm upgrade apply` and `kubeadm upgrade node`?</summary>

- **`kubeadm upgrade apply v1.31.x`:** runs only on the first control-plane node (`cp1`). It runs cluster-wide preflight checks, updates the `kubeadm-config` and `kubelet-config` ConfigMaps in `kube-system`, renews the PKI certificates on `cp1`, rewrites its static pod manifests to `v1.31.x`, and upgrades the cluster-wide `coredns` Deployment and `kube-proxy` DaemonSet.
- **`kubeadm upgrade node`:** runs on `cp2`, `cp3` and every worker. It downloads the updated `ClusterConfiguration` and `KubeletConfiguration`, renews local certificates, rewrites the local static pod manifests on `cp2` and `cp3`, and updates `/var/lib/kubelet/config.yaml`.
</details>

<details>
<summary>4. Why are manual edits to `/etc/kubernetes/manifests/kube-apiserver.yaml` wiped during `kubeadm upgrade`, and how should custom flags or mounts be configured instead?</summary>

`kubeadm` regenerates `/etc/kubernetes/manifests/{kube-apiserver,kube-controller-manager,kube-scheduler,etcd}.yaml` from the `ClusterConfiguration` in `kube-system/kubeadm-config`, during both `upgrade apply` and `upgrade node`. So hand edits are lost. Declare custom flags (such as `--audit-policy-file` and `--encryption-provider-config`) and mounts in `ClusterConfiguration`, through `apiServer.extraArgs`, `apiServer.extraVolumes` or `--patches`. Then pass `kubeadm upgrade apply --config kubeadm-config.yaml`.
</details>

<details>
<summary>5. Can you downgrade a control plane (`1.31 -> 1.30`) in place with the older `kubeadm`, and how do you roll back a failed control-plane upgrade?</summary>

No. The newer `kube-apiserver` and `etcd` may have written newer storage schemas or WAL formats that the `1.30` binary cannot parse. The supported rollback is to restore the pre-upgrade `etcd` snapshot with `etcdutl snapshot restore`, plus the backed-up `1.30` manifests and binaries on all control-plane nodes. That is why a verified snapshot is mandatory before `kubeadm upgrade apply`. A worker `kubelet` can be rolled back by re-imaging it to `1.30`, which is within the skew of a `1.31` API server.
</details>

<details>
<summary>6. Why is a subtractive `3 -> 2 -> 3` replacement dangerous on a 3-node dedicated `etcd` cluster, and what are the two safe patterns?</summary>

Removing one node first leaves 2 voters. Quorum for 2 is floor(2/2) + 1 = 2, so the fault tolerance is 0 while the replacement boots and syncs. A brief disk or network hiccup on either remaining node loses quorum.

Safe patterns:
1. **Additive learner replacement** (`3 -> 4 (learner) -> promote -> remove old -> 3`). Add the new node as a non-voting `--learner`, let it catch up, promote it (4 members, quorum 3, 1 tolerated failure), then remove the old node.
2. **In-place rolling upgrade** one member at a time (each restart takes about 5 seconds) while the other 2 stay online.
</details>

<details>
<summary>7. How does the GPU Operator's `ClusterPolicy.spec.driver.upgradePolicy` automate rolling GPU driver upgrades?</summary>

With `driver.upgradePolicy.autoUpgrade: true`, the upgrade controller runs a state machine. It upgrades at most `maxParallelUpgrades` nodes (1 or 2) at a time:
1. `UpgradeRequired`: cordon the node.
2. `WaitingForJobsCompletion` or `PodDeletion`: wait for GPU Jobs to finish, or drain the GPU pods according to `drain.enable` and `timeoutSeconds`.
3. Stop the device plugin and DCGM pods so nothing holds `/dev/nvidia*`, unload the old module, start the new driver container, and verify `nvidia-smi` in `Validation`.
4. Uncordon (`UpgradeDone`) and continue. If validation fails, the node stays cordoned in `UpgradeFailed`.
</details>

<details>
<summary>8. What files and keys MUST be backed up alongside an `etcd` snapshot to restore onto fresh VMs?</summary>

1. **`/etc/kubernetes/pki/`**, especially `ca.crt`, `ca.key`, `sa.key`, `sa.pub`, `front-proxy-ca.{crt,key}` and `etcd/ca.{crt,key}`. Without `ca.key`, restored control-plane nodes cannot issue certificates that workers trust. Without `sa.key` and `sa.pub`, every ServiceAccount token is invalid.
2. **The `EncryptionConfiguration` file (`/etc/kubernetes/enc/enc.yaml`) and the external KMS key** (`aws:kms` or Vault transit). Without them, `kube-apiserver` cannot decrypt restored Secrets.
3. **`/etc/kubernetes/manifests/` and `kubeadm-config.yaml`.**
</details>

<details>
<summary>9. When 1 of 3 control-plane nodes (`cp2`) in a stacked-etcd cluster permanently fails, should you run `etcdutl snapshot restore`?</summary>

No. `cp1` and `cp3` keep quorum (2 of 3), and no data is lost. A restore would take down the cluster and rewind the state. Replace the member online:
1. `etcdctl member remove <cp2-member-id>`, then `kubectl delete node cp2`.
2. Provision a new host and run `kubeadm join ... --control-plane --certificate-key <key>`. It joins the live etcd cluster and copies the current state.
</details>

<details>
<summary>10. Walk through restoring a 3-node stacked-etcd cluster when ALL 3 members are lost or corrupted.</summary>

1. Stop `kube-apiserver` and `etcd` on all three nodes. Move `/etc/kubernetes/manifests/{kube-apiserver,etcd}.yaml` to `/root/`, and move `/var/lib/etcd` to `/var/lib/etcd.bak`.
2. Copy the same `.db` snapshot to all three nodes.
3. Run `etcdutl snapshot restore` on each node with its own `--name` (`cp1`, `cp2` or `cp3`) and `--initial-advertise-peer-urls=https://<node-ip>:2380`. Use an identical `--initial-cluster="cp1=https://10.0.0.11:2380,cp2=https://10.0.0.12:2380,cp3=https://10.0.0.13:2380"` and `--initial-cluster-token=etcd-cluster-restored-1` on every node.
4. Move `/var/lib/etcd-restored` to `/var/lib/etcd`, then run `chown -R root:root /var/lib/etcd`.
5. Move the manifests back, verify `etcdctl endpoint health --cluster`, then restart `kube-controller-manager`, `kube-scheduler`, the CNI and operator pods to clear stale informer caches.
</details>

<details>
<summary>11. Why did `etcd` split `etcdctl` and `etcdutl` in 3.5+, and which runs `snapshot save` vs `snapshot restore`?</summary>

- **`etcdctl`:** a network client CLI that talks over gRPC (port `:2379`) to a live server. It runs `snapshot save`, `endpoint health`, `member list` and `member remove`, `compact` and `defrag`.
- **`etcdutl`:** an offline utility that works on local `.db` files, with no running server. It runs `snapshot status` and `snapshot restore`.
</details>

<details>
<summary>12. What happens if all 1-year leaf certificates on a `kubeadm` cluster expire together (cluster not upgraded for 13 months), and how do you recover?</summary>

When `/etc/kubernetes/pki/{apiserver,apiserver-kubelet-client,front-proxy-client,etcd/server,etcd/peer}.crt` expire, `kubectl` fails with `x509: certificate has expired or is not yet valid`. The `kubelet` and `kube-apiserver` can no longer authenticate to each other. Running containers keep running. On each control-plane node:
1. `sudo kubeadm certs check-expiration`.
2. `sudo kubeadm certs renew all` (using the 10-year local CA `ca.key`).
3. Restart the static pods: `crictl stopp $(crictl pods --name 'kube-apiserver|kube-controller-manager|kube-scheduler|etcd' -q)`.
4. Copy the renewed `/etc/kubernetes/admin.conf` to `$HOME/.kube/config`. If the worker `kubelet.conf` certificates also expired, regenerate them with `kubeadm kubeconfig user --org system:nodes --client-name system:node:<node>`, and restart `kubelet`.
</details>

<details>
<summary>13. What does `Velero` back up that an `etcd` snapshot does NOT, and what are its two volume backup modes?</summary>

An `etcd` snapshot is all-or-nothing. You cannot pull one deleted namespace (`team-a`) out of it without rewinding everything, and it does not contain PersistentVolume file data. **Velero** exports structured YAML per namespace or label to S3 or GCS. It backs up PVC data in one of two ways:
1. **Native CSI `VolumeSnapshot`s** (fast array or cloud block snapshots through the CSI snapshotter API).
2. **File-system backup with `Kopia` or `Restic`.** A node daemon reads the mounted filesystem and uploads deduplicated, encrypted chunks. This works with any storage (NFS, `emptyDir`, on-prem storage without CSI snapshots) and enables restores across providers.
</details>

<details>
<summary>14. Why do database or checkpoint PVCs backed up during active writes need Velero `pre` and `post` hooks?</summary>

A snapshot taken while PostgreSQL, MySQL, Qdrant or a metadata database is flushing dirty buffers is only crash-consistent, which means it may be corrupt. It is not application-consistent. The `pre` hook (`pre.hooks.backup.velero.io/command`, for example `CHECKPOINT`, `pg_backup_start` or `fsfreeze --freeze /data`) flushes and freezes writes for the one or two seconds the snapshot takes. The `post` hook (`post.hooks.backup.velero.io/command`, for example `fsfreeze --unfreeze /data`) resumes writes at once.
</details>

<details>
<summary>15. What dangerous side effect can happen when you restore a production Velero backup (or `etcd` snapshot) into a DR test cluster with network or cloud access to production?</summary>

If the restored cluster runs `external-dns`, `cloud-controller-manager`, `aws-load-balancer-controller`, or CronJobs or operators with production cloud credentials:
- `external-dns` can overwrite production Route53 or Cloud DNS records so they point at the test cluster.
- `cloud-controller-manager` can modify or delete production LoadBalancers, or detach RWO disks.
- Restored CronJobs or webhooks can send duplicate billing emails or change production databases.

Run DR tests in an isolated VPC or account. Strip `LoadBalancer` IPs and `external-dns` annotations with Velero restore modifiers, or restore with `restoreStatus: false` and paused controllers.
</details>

<details>
<summary>16. Define `RPO` and `RTO`, and explain why targets and mechanisms differ for (a) LLM inference, (b) 1,000-GPU training, (c) platform metadata DBs.</summary>

- **`RPO`:** the maximum acceptable age of lost data, measured back from the outage. `RPO = 30 min` means at most 30 minutes of writes or progress can be lost.
- **`RTO`:** the maximum acceptable downtime, measured forward from the disaster until service is restored. `RTO = 15 min` means service must return within 15 minutes.

1. **Stateless inference (`RPO = 0, RTO = 1–5 min`):** there is no mutable state. Use active-active or warm standby across 2 zones or clusters, with weights pre-replicated in object storage or on NVMe. Shift traffic with DNS or the Gateway API.
2. **1,000-GPU training (`RPO` = one checkpoint interval, about 15 to 30 minutes; `RTO` = hours):** 1,000 idle standby GPUs would cost more than $2M per month. Instead, replicate checkpoints asynchronously to cross-region object storage, and resume on surviving or reallocated capacity with `MultiKueue`.
3. **Platform metadata DBs** (`MLflow`, `Harbor`, `Keycloak`, `Airflow`; `RPO` of 5 minutes or less, `RTO` of 30 minutes or less): streaming WAL replication (`CloudNativePG` or `Patroni` to S3), plus cross-region object storage replication.
</details>

<details>
<summary>17. Why must `etcd` backups and `Velero` buckets use **Object Lock (`WORM`)** in a ransomware or compromise DR plan?</summary>

An attacker with `cluster-admin` credentials, or a CI runner with bucket write access, will first run `aws s3 rm --recursive s3://dr-bucket/`. S3 Object Lock in Compliance or Governance mode, with 14 to 30 days of WORM retention, in a separate account or IAM boundary, means that even root credentials in the production cluster cannot delete or overwrite historical backups.
</details>

<details>
<summary>18. What is the emergency procedure if a broken `MutatingAdmissionWebhook` or `ValidatingAdmissionWebhook` (`failurePolicy: Fail`) blocks all Pod creation, including the fix?</summary>

`DELETE` and `PATCH` calls on the webhook configuration objects themselves are not intercepted by pod webhooks, so use the admin kubeconfig:

```bash
kubectl get validatingwebhookconfigurations,mutatingwebhookconfigurations
# Either patch failurePolicy to Ignore:
kubectl patch validatingwebhookconfiguration <broken-webhook> --type='json' \
  -p='[{"op": "replace", "path": "/webhooks/0/failurePolicy", "value": "Ignore"}]'
# Or delete the webhook configuration in an emergency:
kubectl delete validatingwebhookconfiguration <broken-webhook>
```

After the webhook pod is repaired, re-apply the configuration. Exclude `kube-system` and the webhook's own namespace with a `namespaceSelector`.
</details>

<details>
<summary>19. On an air-gapped bare-metal GPU cluster (NVIDIA Base Command Manager), what extra preparation does a Kubernetes minor upgrade need?</summary>

Nodes cannot reach `registry.k8s.io`, `nvcr.io` or public package mirrors, so:
1. Run `kubeadm config images list --kubernetes-version v1.31.x` to get the exact image tags (`kube-apiserver`, `kube-controller-manager`, `kube-scheduler`, `kube-proxy`, `etcd`, `coredns`, `pause`).
2. Pull the images, verify their signatures, and push them (plus the target CNI and GPU Operator images) to the local registry, Harbor or BCM. Then set `imageRepository` in `ClusterConfiguration`, or set `containerd` `hosts.toml` mirrors.
3. Stage the target `kubeadm`, `kubelet` and `kubectl` `.deb` or `.rpm` packages in the local OS repository mirror on the head node before running `cm-kubernetes-setup` or `kubeadm upgrade`.
</details>

<details>
<summary>20. What should a quarterly DR Game Day test on an AI Kubernetes platform, and which metrics prove success?</summary>

Run the written runbooks hands-on, led by an on-call engineer who did *not* write them:
1. **Control-plane and namespace restore:** restore the latest `etcd` snapshot and `Velero` backup into an isolated sandbox. Verify API health, Secret decryption and database checksums.
2. **Inference failover:** simulate a zone or cluster outage and shift synthetic traffic to the secondary. Measure the achieved `RTO` (target under 5 minutes) and the dropped requests.
3. **Training checkpoint resume:** kill a multi-node job and restore its latest cross-region checkpoint on a second cluster or pool. Training must resume from the expected global step. The achieved `RPO` must fall within one checkpoint interval, and the loss curve must match.
</details>
## 5.21 Certificates, identity, admission control and policy

### 1. The Kubernetes PKI

#### Basics before you start

In simple words, a certificate is a signed file that proves who a server or a client is. A certificate authority (CA) is the trusted signer that creates those files. A private key is the secret half of the pair, and it must never leave the machine that owns it. PKI (public key infrastructure) is the whole set of CAs, certificates and keys. A kubeadm cluster keeps its PKI in `/etc/kubernetes/pki`.

- Leaf certificate. A certificate that signs no other certificate. It is used by one server or client.
- TLS. The encrypted connection that uses certificates to prove identity.
- Expiry. The date after which a certificate is refused. An expired certificate breaks the connection, even when everything else is healthy.

A tiny example: `kubectl` shows `x509: certificate has expired`. The cluster is not hacked. The API server's leaf certificate passed its end date, and the fix is a renewal.

A kubeadm cluster keeps a small PKI in `/etc/kubernetes/pki`. It holds certificates, keys and the certificate authorities that sign them. The list below shows who signs whom. Read each relationship as "signed by".

There are three root CAs, and each one is a separate trust domain. They are the **cluster CA**, the **etcd CA** and the **front-proxy CA**. A certificate signed by one CA is not accepted by a component that trusts another. The CA private keys live on the control-plane nodes, so back them up offline (see the etcd backup section). Leaf certificates last **1 year** by default, and the CAs last 10 years.

The service-account key pair (`sa.key`, `sa.pub`) is a key pair, not a certificate. It signs service-account tokens (JWTs), and the public key verifies them. If you rotate it, existing tokens stop working, unless the cluster accepts more than one key at once.

Each kubelet carries two certificates. The **client** certificate proves to the API server which node is calling, and it renews automatically when `rotateCertificates` is set. The **serving** certificate covers the kubelet API on port 10250. The serving certificate is self-signed by default, unless `serverTLSBootstrap` is set and the certificate signing request (CSR) is approved.

Aggregated API servers and webhooks trust their callers through CA bundles. These are stored in `APIService.spec.caBundle` and in each webhook configuration's `caBundle`. cert-manager's CA injector keeps them current. Managed services hide the control-plane PKI, but you still own the workload, webhook and ingress certificates, service mTLS and OIDC.

#### Inspecting and renewing

Renewal is far easier on a quiet afternoon than during an outage. Run the renewal steps on every control-plane node.

```bash
sudo kubeadm certs check-expiration                       # leaf certs, expiry, residual time, CA
sudo openssl x509 -in /etc/kubernetes/pki/apiserver.crt -noout -subject -issuer -dates -ext subjectAltName
sudo kubeadm certs renew all                              # renews kubeadm-managed leafs (not CAs)
# restart the static pods to load new certs:
sudo mv /etc/kubernetes/manifests/kube-apiserver.yaml /tmp/ && sleep 20 && sudo mv /tmp/kube-apiserver.yaml /etc/kubernetes/manifests/
# (or restart kubelet; same for controller-manager, scheduler, etcd)
sudo cp /etc/kubernetes/admin.conf ~/.kube/config         # admin.conf embeds a renewed client cert
kubectl get csr                                           # kubelet serving CSRs pending approval?
```

Renewing a leaf does not change the CA, so nothing downstream needs new trust. The restart is the step people forget. A renewed file does nothing until the process reads it again. For a static pod, moving the manifest out makes the kubelet stop the pod, and moving it back starts the pod again. Copy `admin.conf` too, or your old `~/.kube/config` keeps presenting the expired certificate.

`kubeadm upgrade` renews certificates automatically, which is one more reason to upgrade at least once a year. An expired certificate shows up as `x509: certificate has expired or is not yet valid` in the kubectl, kubelet and API server logs. Control-plane components crash-loop, and nodes go NotReady.

Alert on expiry long before it bites. Useful signals include `apiserver_client_certificate_expiration_seconds_bucket`, `kubelet_certificate_manager_client_ttl_seconds`, cert-manager's `certmanager_certificate_expiration_timestamp_seconds`, the `x509-certificate-exporter`, and blackbox probes of the API endpoint certificate.

### 2. Admission control

#### Basics before you start

In simple words, admission is the last check the API server runs before it saves a new or changed object. Authentication asks who you are. Authorization asks whether you may do this kind of action. Admission looks at the specific object and can either change it (mutating) or reject it (validating).

A tiny example: someone creates a pod that asks for 16 GPUs, and the cluster allows at most 8. Admission rejects the pod, and the message tells the user the rule that failed.

Admission runs after authentication and authorization, and before the object is saved. The table below lists the kinds of admission checks.

| Phase | Mechanism | Examples |
|---|---|---|
| **Built-in mutating** | Compiled into the API server (`--enable-admission-plugins`) | `NamespaceLifecycle`, `LimitRanger`, `ServiceAccount`, `DefaultStorageClass`, `DefaultTolerationSeconds`, `Priority`, `RuntimeClass`, `TaintNodesByCondition` |
| **Mutating webhooks** | External HTTPS service called with `AdmissionReview`; returns JSON patches | Istio sidecar injector, Kyverno mutate, custom GPU defaults |
| **Built-in validating** | Compiled in | `ResourceQuota`, `PodSecurity`, `NodeRestriction`, `ValidatingAdmissionPolicy` |
| **Validating webhooks** | External service returns allow or deny with a message | OPA Gatekeeper, Kyverno validate, image policy webhooks |
| **ValidatingAdmissionPolicy (VAP)** | In-process, declarative **CEL** expressions: a `ValidatingAdmissionPolicy` plus a `ValidatingAdmissionPolicyBinding` | No webhook latency or availability risk |

Built-in checks are compiled into the API server. Webhook checks are separate services that the API server calls. A VAP runs inside the API server, but its rule is a short CEL (Common Expression Language) expression written in YAML.

A webhook registration (`MutatingWebhookConfiguration` or `ValidatingWebhookConfiguration`) sets `rules` (operations, API groups, versions, resources) and `clientConfig` (a service or URL, plus a `caBundle`). It also sets `failurePolicy` (`Fail` or `Ignore`) and `timeoutSeconds` (ideally 10 or less). Narrowing fields include `namespaceSelector`, `objectSelector` and `matchConditions`. The registration also sets `sideEffects` (`None` or `NoneOnDryRun`) and `admissionReviewVersions`.

The VAP example below needs no webhook server and no certificate to renew.

```yaml
apiVersion: admissionregistration.k8s.io/v1
kind: ValidatingAdmissionPolicy
metadata: { name: gpu-request-limits }
spec:
  failurePolicy: Fail
  matchConstraints:
    resourceRules:
      - apiGroups: [""]
        apiVersions: ["v1"]
        operations: ["CREATE", "UPDATE"]
        resources: ["pods"]
  variables:
    - name: gpus
      expression: "object.spec.containers.map(c, has(c.resources.limits) && 'nvidia.com/gpu' in c.resources.limits ? int(c.resources.limits['nvidia.com/gpu']) : 0).sum()"
  validations:
    - expression: "variables.gpus <= 8"
      message: "A single pod may request at most 8 GPUs."
    - expression: "variables.gpus == 0 || has(object.spec.priorityClassName)"
      message: "GPU pods must set a priorityClassName."
      reason: Invalid
---
apiVersion: admissionregistration.k8s.io/v1
kind: ValidatingAdmissionPolicyBinding
metadata: { name: gpu-request-limits-prod }
spec:
  policyName: gpu-request-limits
  validationActions: [Deny, Audit]                # Warn | Audit | Deny
  matchResources:
    namespaceSelector: { matchLabels: { env: prod } }
```

The `gpus` variable adds up each container's GPU limit (0 if none) into a pod total. The first rule caps the total at 8. The second rule requires a `priorityClassName` on any GPU pod, so the scheduler can rank it against other work. The binding applies the policy to namespaces labelled `env: prod`. `Deny` rejects the request, `Audit` writes to the audit log, and `Warn` shows a warning without blocking.

Webhooks are production-critical, so follow these rules:

- Run 2 or 3 replicas with a PodDisruptionBudget and anti-affinity.
- Keep each webhook fast (typically under 100 ms) and idempotent, with no external dependencies in the request path.
- Use `failurePolicy: Ignore` for mutations that are not security-critical. Reserve `Fail` for cases where a bypass is worse than an outage.
- Exclude `kube-system` and the webhook's own namespace, so the webhook cannot block its own pods.
- Scope the webhook with selectors, renew its certificate automatically, and watch `apiserver_admission_webhook_admission_duration_seconds` and the rejection counters.
- Test with `kubectl --dry-run=server`, and keep a written break-glass procedure that deletes the webhook configuration.

Custom webhooks are usually built in Go with controller-runtime and Kubebuilder. A handler decodes `req.Object.Raw` into a typed struct, mutates it, and returns `admission.PatchResponseFromRaw(req.Object.Raw, marshaled)`. That call computes the RFC 6902 JSON patch for you. A `// +kubebuilder:webhook:...` marker comment generates the registration YAML.

#### How a request moves through admission

Every request follows the same path: authenticate, authorize (RBAC), run admission, then store.

1. **Mutating controllers run first**, so later steps see the finished object. The built-in `ServiceAccount` controller sets `serviceAccount` to the namespace's `default` when a pod omits it, and adds `ImagePullSecrets` and the token volume.
2. **Schema validation** checks the mutated object against the schema. Mutation can fill fields that the schema would otherwise reject as missing.
3. **Validating controllers run last.** They cannot change the object. They can only admit or reject it, using operational logic such as "is this namespace still accepting objects?".

`NamespaceLifecycle` is the classic case. A `CREATE` in a namespace whose phase is `Terminating` returns a Forbidden error: "unable to create new content in namespace ... because it is being terminated". A request must pass every validating controller, and one rejection denies it. This is why deleting a namespace takes a while. The door stays closed to new objects until the last existing one is gone.

### 3. Pod Security Standards and admission

#### Basics before you start

In simple words, a Pod Security Standard is a named set of rules for what a pod may ask the host for. Pod Security Admission is the built-in check that enforces those rules on each namespace. The three levels get stricter in order: privileged allows everything, baseline blocks the best-known escape routes, and restricted adds the hardening practices.

- Privileged. A pod that is allowed to do anything on the host. Used only for trusted system agents.
- Baseline. Blocks host namespaces, privileged containers and hostPath volumes.
- Restricted. Baseline plus rules such as running as non-root and dropping all Linux capabilities.
- Capability. A Linux permission that a process can hold, such as the right to bind network ports below 1024.

A tiny example: a team labels its namespace `restricted`. Someone applies a pod with `privileged: true`. The API server rejects the pod before any container starts, and the message names the rule that failed.

The Pod Security Standards define three cumulative profiles. Each level includes the rules of the level before it.

| Profile | Meaning | Blocks (selection) |
|---|---|---|
| **Privileged** | Unrestricted | Nothing |
| **Baseline** | Prevents known privilege escalations | hostNetwork, hostPID and hostIPC, privileged containers, hostPath volumes, host ports, most added capabilities, unsafe sysctls |
| **Restricted** | Hardened best practice | Baseline plus: non-root, `allowPrivilegeEscalation: false`, drop `ALL` capabilities (add only `NET_BIND_SERVICE`), `seccompProfile: RuntimeDefault` or `Localhost`, restricted volume types |

A pod that passes restricted also passes baseline. Pod Security Admission is built in, and it replaced PodSecurityPolicy, which was removed in 1.25. You configure it per namespace with labels:

```bash
kubectl label ns team-a pod-security.kubernetes.io/enforce=baseline pod-security.kubernetes.io/enforce-version=latest \
  pod-security.kubernetes.io/warn=restricted pod-security.kubernetes.io/audit=restricted
```

`enforce` rejects a violating pod. `audit` records it in the audit log. `warn` shows a warning to the client. Cluster-wide defaults and exemptions (usernames, runtime classes, namespaces) live in the `AdmissionConfiguration`. Roll out the standard safely. Start with `warn` and `audit` at `restricted`, fix the workloads that show up, and only then turn on `enforce`.

Four practical hardening tools help you check and tighten pod security:

1. **amicontained** (`r.j3ss.co/amicontained`). Run inside a pod, it prints the runtime, namespaces, AppArmor profile, bounding capabilities, seccomp status and the count of blocked syscalls.
2. **Server-side dry-run preview.** `kubectl label --dry-run=server --overwrite ns --all pod-security.kubernetes.io/enforce=baseline` reports every existing pod that would violate the standard, without changing anything.
3. **RuntimeClass** (`gvisor`, `kata`, `firecracker`). Setting `spec.runtimeClassName` puts a sandboxed or VM-isolated runtime between the app and the shared kernel, instead of plain `runc`.
4. **kube-bench**, run as a Job, checks the cluster against the **CIS Kubernetes Benchmark**. Examples are `--anonymous-auth=false`, `--read-only-port=0` and `RotateKubeletServerCertificate`. Each check prints `[PASS]`, `[WARN]` or `[FAIL]` with remediation steps.

GPU clusters need exceptions. The GPU Operator, the device plugin, the DCGM exporter, driver containers, the Network Operator, CNI agents, CSI node plugins and node-problem-detector all need privileged, hostPath or hostNetwork access. So they live in dedicated system namespaces labelled `privileged`. Tenant training pods usually meet `baseline`, because GPUs come through the device plugin. They often meet `restricted` if the image runs as non-root. RDMA workloads need `IPC_LOCK`, which `baseline` does not allow. They need a documented per-namespace exception, not a weakened cluster default.

#### securityContext basics

The pod-level securityContext applies to every container in the pod. The container-level securityContext applies to one container, and it can override the pod-level value.

| Field | Level | What it does | Typical setting |
|---|---|---|---|
| `runAsNonRoot` | Pod or container | The kubelet refuses to start a container whose image runs as UID 0 | `true` |
| `runAsUser`, `runAsGroup` | Pod or container | The UID and GID the process runs with | `10001` |
| `fsGroup` | Pod | The group that owns mounted volumes, so the process can write to them | Set for volumes the app writes |
| `allowPrivilegeEscalation` | Container | Stops `setuid` binaries from gaining more rights | `false` |
| `capabilities.drop` | Container | Removes Linux capabilities the app does not need | `[ALL]` |
| `readOnlyRootFilesystem` | Container | Makes the image filesystem read-only, so writes go to volumes only | `true`, with an `emptyDir` for `/tmp` |
| `seccompProfile` | Pod or container | Filters system calls | `{ type: RuntimeDefault }` |
| `privileged` | Container | Gives the container most host rights | Avoid |

GPU pods usually run as non-root. The device plugin passes the GPU device files in, and the image needs read access to them. If a GPU pod fails with a permission error on a device file, check the device's group and mode on the node before you give the pod root.

#### Admission webhooks in practice

Admission webhooks were covered above. Use these commands when a webhook is involved in a failure:

```bash
kubectl get validatingwebhookconfigurations,mutatingwebhookconfigurations
kubectl describe validatingwebhookconfiguration pod-policy
kubectl get endpoints -n policy-system pod-policy
kubectl get events -n policy-system --sort-by=.lastTimestamp
```

Typical errors look like this: `Internal error occurred: failed calling webhook "pod-policy.example.com": ... context deadline exceeded` means the backend is slow or missing. `x509: certificate signed by unknown authority` means the CA bundle is stale. Check the webhook's Service and its endpoints first, then the CA bundle. Use `failurePolicy: Ignore` only for webhooks that are not needed for safety.

### 4. Troubleshooting

#### Basics before you start

In simple words, this table lists the symptoms you see most often for certificates, identity and admission. Each row names a likely cause and the first fix to try. Read the error text first, because it usually names the broken layer.

A tiny example: `kubectl` prints `x509: certificate has expired`. The row tells you the cause is a leaf certificate, so you renew it.

Start from the symptom, not from the component you suspect.

| Symptom | Likely cause | Fix |
|---|---|---|
| `x509: certificate has expired` (kubectl, kubelet or API) | Leaf certificate expiry | `kubeadm certs renew`, restart components; add expiry alerts |
| Nodes NotReady after a year; kubelet TLS errors | Kubelet client certificate rotation failed, or CA mismatch | Re-bootstrap kubelet, check CSR approvals, `rotateCertificates` |
| `kubectl logs` fails: unknown authority or no SAN | Kubelet serving certificate self-signed, or CSR not approved | Enable `serverTLSBootstrap`, approve CSRs, install an approver |
| Webhook `failed calling webhook ... x509` or `context deadline exceeded` | Expired or mismatched `caBundle`; webhook down or slow | Fix certificate or CA injection, scale the webhook, adjust timeout or failurePolicy |
| All pod creations rejected | Broken validating webhook with `Fail` | Delete or patch the webhook configuration, restore the service, add exclusions |
| Pod rejected by Pod Security Admission | Profile violation | Read the message; fix securityContext or label the namespace appropriately |
| Policy not applied | Wrong match, audit mode only, engine pods down, namespace excluded | Check policy reports, engine logs, policy status |
| Kyverno or Gatekeeper slows the API | Heavy policies, external lookups | Optimize rules, scope with selectors, scale replicas |
| OIDC login fails | Clock skew, wrong issuer or audience, CA trust, missing groups claim | API server logs, token claims, `kubectl auth whoami` |
| Impersonation denied | Missing `impersonate` permission | RBAC for impersonate verbs |
| CSR stuck Pending | No approver | Approve manually or deploy an approver |
| ServiceAccount tokens invalid after maintenance | `sa.key` rotated without keeping the old public key | Keep the old key in the `--service-account-key-file` list during rotation |

### 5. Common mistakes

#### Basics before you start

In simple words, these are the habits that cause most problems in this area. Each one looks harmless on day one, and each one costs time later. Use the list as a checklist when you review a change.

A tiny example: a pod with a missing readiness probe is marked Ready too early, so traffic reaches it before the app can answer. A check of the probe in review would have caught it.

- **Certificates:** ignoring expiry until the cluster dies, not monitoring it, not renewing kubelet serving certificates, leaving CA keys unprotected, treating client certificates as revocable, and issuing long-lived admin certificates to humans.
- **Webhooks:** `Fail` with no exclusions, a single replica, slow external calls, and expired certificates.
- **Policies:** a cluster-wide rollout with no audit phase, blocking system namespaces, and undocumented or overly broad exceptions (privileged everywhere because GPU pods need something). Prefer a namespace-scoped exception with an expiry date.
- **Tooling and identity:** using Kyverno or Gatekeeper to make up for missing RBAC (or the reverse), policies that depend on mutable tags, admission latency that hurts API performance, hand-edited or untested policies, and IdP users whose names collide with system identity prefixes.
- **Rotation:** rotating `sa.key` without keeping the old public key, which breaks existing tokens.

### 6. Interview angles

#### Basics before you start

In simple words, these questions test whether you can explain the ideas and reason about them under pressure. Answer each one in two or three sentences. Start in plain words, then add the object names.

- "What certificates exist in a kubeadm cluster? What expires and when? How do you renew?"
- "How do kubelets get certificates? What is TLS bootstrapping, and why aren't serving CSRs auto-approved?"
- "Why can't Kubernetes revoke client certificates? What do you do after a leak?"
- "Explain admission control: mutating vs validating, webhooks vs ValidatingAdmissionPolicy. What can go wrong with webhooks?"
- "What are the Pod Security Standards? How do you roll them out in a cluster with GPU operators?"
- "Kyverno vs OPA Gatekeeper vs VAP: how do you choose?"
- "How would you enforce that only signed images from your registry run in training namespaces?"
- "Describe a guardrail set for a multi-tenant GPU cluster."

### How it fails

In simple words, these are the failures seen most often in this section. Each item gives the symptom, the cause and the first check.

1. **kubectl says the certificate has expired.** The leaf certificate passed its end date. Run `kubeadm certs check-expiration`, renew, restart the static pods, and copy `admin.conf` again.
2. **Nodes go NotReady a year after the build, with kubelet TLS errors.** Kubelet client rotation failed, or the CA does not match. Re-bootstrap the kubelet, check the CSR approvals, and confirm `rotateCertificates` is set.
3. **`kubectl logs` fails with unknown authority or a missing SAN.** The kubelet serving certificate is self-signed, or its CSR was never approved. Enable `serverTLSBootstrap`, approve the CSRs, and install an approver.
4. **A webhook call fails with `x509` or a deadline error.** The `caBundle` is expired or does not match, or the webhook is down. Fix the certificate injection, scale the webhook, and review the timeout and failure policy.
5. **Every pod create is rejected with a webhook timeout.** A validating webhook with `failurePolicy: Fail` is down. Check its endpoints, then delete or patch the configuration to restore service, and add exclusions.
6. **A policy seems not to apply.** The policy is in audit mode, the match is wrong, the engine pods are down, or the namespace is excluded. Check the policy reports and the engine logs.
7. **A namespace will not accept new objects.** It is stuck in `Terminating`. Read the namespace conditions and the finalizers on the remaining objects.
8. **A mutating webhook's changes are missing from the final pod.** A later mutator changed the object after it ran. Make the webhook idempotent, and set `reinvocationPolicy: IfNeeded`.
9. **A pod is rejected by Pod Security with a long message.** It breaks one rule, such as `hostPath` or `runAsNonRoot`. Read the message, fix the securityContext, or label the namespace with the right level.
10. **A rollout breaks after `enforce` is turned on.** The standard was enforced before the workloads were checked. Set `enforce` back to `warn` or `audit`, fix the manifests, and enforce again.
11. **A GPU pod cannot open a device file.** The device's group or mode blocks a non-root user. Check the device on the node, and fix the group or fsGroup before you use root.
12. **An RDMA pod is rejected under baseline.** It needs `IPC_LOCK`. Set a documented namespace exception, and keep privileged off.

### Checkpoint questions (20)

<details>
<summary>1. What are the three root CAs and the non-CA keypair created by kubeadm in `/etc/kubernetes/pki`, and why are they separate trust domains?</summary>

1. **Cluster CA (`ca.crt`/`ca.key`, 10 years):** signs the `kube-apiserver` serving certificate, `apiserver-kubelet-client`, the kubelet client and serving certificates, the controller-manager and scheduler client certificates, and `admin.conf`.
2. **etcd CA (`etcd/ca.*`):** used only for mutual TLS between etcd peers, the etcd server, and the API server's etcd client. A valid Kubernetes user or kubelet certificate signed by the cluster CA therefore cannot connect to `etcd:2379`.
3. **Front-proxy CA (`front-proxy-ca.*`):** covers mutual TLS between the API server and aggregated API servers (`metrics-server`, custom `APIService`s), so ordinary client certificates cannot spoof `X-Remote-User` headers.
4. **ServiceAccount keypair (`sa.key`/`sa.pub`):** a plain key pair, not an X.509 CA. It signs and verifies ServiceAccount JWTs.
</details>

<details>
<summary>2. How do you rotate the ServiceAccount signing key without invalidating running Pods' tokens?</summary>

`kube-apiserver` accepts `--service-account-key-file` more than once, for verification. A single private key (`--service-account-signing-key-file`, and the controller-manager's `--service-account-private-key-file`) signs new tokens.
1. Generate `sa-new.key` and `sa-new.pub`.
2. Add `--service-account-key-file=/etc/kubernetes/pki/sa-new.pub` next to `sa.pub` on all API servers, and restart them, so both signatures are trusted.
3. Switch the signing key to `sa-new.key`.
4. After all bound tokens signed by the old key have rotated (for example 24 hours or more), delete the legacy token Secrets and remove the old `sa.pub`.
</details>

<details>
<summary>3. Why does `kube-controller-manager` auto-approve kubelet client CSRs (`kube-apiserver-client-kubelet`) but not kubelet serving CSRs (`kubelet-serving`)?</summary>

- **Client CSR:** lets the node authenticate only as `system:node:<name>`, further restricted by the `Node` authorizer and `NodeRestriction` admission.
- **Serving CSR** (with `serverTLSBootstrap: true`): carries IP and DNS SANs that the API server trusts when it calls port `:10250` for `exec` and `logs`. Auto-approving without checking that the node owns those names would let a compromised worker obtain a certificate for another node's name, and mount a man-in-the-middle attack. Use **kubelet-csr-approver** to validate IP and hostname ownership first.
</details>

<details>
<summary>4. How are the Kubernetes username and groups encoded in an X.509 client certificate issued through the `CertificateSigningRequest` API?</summary>

The Subject Common Name (`CN`) is the username. `/CN=jane` gives `jane`. Each Organization (`O`) is a group. `/CN=jane/O=team-a-researchers/O=ml-platform` gives the groups `team-a-researchers` and `ml-platform`. Never put `O=system:masters` on a user certificate, because it bypasses RBAC completely.
</details>

<details>
<summary>5. Why configure `--oidc-username-prefix=oidc:` and `--oidc-groups-prefix=oidc:`?</summary>

Without prefixes, an IdP could issue a claim named `system:admin`, `system:masters` or `system:node:w1`, or one that collides with a certificate identity. It could then impersonate a privileged system identity. Prefixing (`oidc:jane@example.com`, `oidc:team-a`) keeps external claims separate from internal `system:*` identities.
</details>

<details>
<summary>6. What are the weaknesses of kube2iam and kiam, and how does IRSA fix them?</summary>

- **kube2iam:** runs on every node, and it needs the node's instance profile to assume every role that any pod uses. One container breakout therefore exposes all of them.
- **kiam:** centralizes role assumption on server nodes. But a pod with `spec.nodeName` set to a server node skips the scheduler, and racing the agent's IP-to-pod cache at startup has a similar effect. Either way, the pod can reach `169.254.169.254` and assume roles it should not have.
- **IRSA:** no metadata proxying. A mutating webhook injects a short-lived, audience-bound projected ServiceAccount token (`audience: sts.amazonaws.com`), plus `AWS_ROLE_ARN` and `AWS_WEB_IDENTITY_TOKEN_FILE`. The SDK calls `sts:AssumeRoleWithWebIdentity`, and IAM verifies the JWT against the cluster's OIDC discovery document and JWKS keys.
</details>

<details>
<summary>7. How does SPIFFE/SPIRE solve "secure introduction" without storing initial secrets in containers?</summary>

1. **Node attestation** (`spire-agent` to `spire-server`): the agent proves its identity with verifiable platform evidence. The evidence can be a Kubernetes projected token through `k8s_psat`, AWS or GCP instance identity documents, or TPM quotes.
2. **Workload attestation** over a local Unix socket (`/run/spire/sockets/agent.sock`): no pre-shared secret is needed. The agent reads the caller's PID (`SO_PEERCRED`), asks kubelet and containerd to confirm selectors (`k8s:ns`, `k8s:sa`, `k8s:pod-label`, image), and matches them to registration entries. It then returns a short-lived **X.509-SVID** or **JWT-SVID**, such as `spiffe://production-trust-domain/service-a`.
</details>

<details>
<summary>8. What does the built-in `NamespaceLifecycle` admission controller do?</summary>

1. Rejects any `CREATE` in a `Terminating` namespace, so nothing new appears while the namespace is being emptied.
2. Rejects requests that target a namespace that does not exist.
3. Prevents deletion of `default`, `kube-system` and `kube-public`, and ensures they exist.
</details>

<details>
<summary>9. How does controller-runtime's `admission.PatchResponseFromRaw(req.Object.Raw, marshaledObj)` simplify a Go mutating webhook?</summary>

A raw webhook must hand-build RFC 6902 JSON patch operations and base64-encode them. That is brittle with nested structs or nil slices. With controller-runtime, `Handle` unmarshals `req.Object.Raw` into a typed struct. You mutate the fields normally and marshal the struct back. `PatchResponseFromRaw` then diffs the two JSON documents and builds the exact patch response.
</details>

<details>
<summary>10. What are the advantages of `ValidatingAdmissionPolicy` (CEL) over external admission webhooks?</summary>

1. **No network hop:** CEL is compiled and evaluated inside `kube-apiserver`, with no HTTPS call and no external pod.
2. **No availability or bootstrap-deadlock risk:** a node drain, a CNI blip or an expired webhook certificate cannot block API writes.
3. **Parameterized reuse:** one policy binds to different namespaces through different bindings, parameters and `validationActions` (`Warn`, `Audit`, `Deny`).
</details>

<details>
<summary>11. What is `reinvocationPolicy: IfNeeded` on a mutating webhook, and why is it needed?</summary>

Mutating plugins run in sequence. Suppose Mutator A applies security defaults to every container and runs before Mutator B, which injects a new sidecar. The sidecar then misses A's defaults. `reinvocationPolicy: IfNeeded` makes the API server call a webhook again when a later mutator changed the object. This is why every mutating webhook must be idempotent.
</details>

<details>
<summary>12. Compare the three Pod Security Standards profiles and explain how PSA is configured on a namespace.</summary>

- **`privileged`:** unrestricted, for trusted system DaemonSets (`gpu-operator`, `cilium`, CSI).
- **`baseline`:** blocks known host escapes (`hostNetwork`, `hostPID`, `hostIPC`, `privileged: true`, `hostPath`, unsafe sysctls, arbitrary `capabilities.add`), with minimal impact on normal images.
- **`restricted`:** baseline plus `runAsNonRoot: true`, `allowPrivilegeEscalation: false`, `capabilities.drop: ["ALL"]` (only `NET_BIND_SERVICE` may be added), `seccompProfile: RuntimeDefault` or `Localhost`, and restricted volume types.

Configure it per namespace with labels, in three modes (`enforce`, `audit`, `warn`):

```yaml
pod-security.kubernetes.io/enforce: baseline
pod-security.kubernetes.io/enforce-version: latest
pod-security.kubernetes.io/audit: restricted
pod-security.kubernetes.io/warn: restricted
```
</details>

<details>
<summary>13. Which single `kubectl` command previews which existing Pods would fail `baseline` without enforcing it?</summary>

```bash
kubectl label --dry-run=server --overwrite ns --all \
  pod-security.kubernetes.io/enforce=baseline
```

The PSA plugin checks every existing pod in every namespace. It prints a `Warning:` for each violation, with the pod names and reasons (host namespaces, hostPath volumes), and changes nothing in etcd.
</details>

<details>
<summary>14. Why do GPU RDMA training Pods (NCCL over InfiniBand/RoCEv2) conflict with `restricted` and strict `baseline`, and what is the clean fix?</summary>

GPUDirect RDMA needs `capabilities.add: ["IPC_LOCK"]` to pin memory. `restricted` forbids any added capability except `NET_BIND_SERVICE`. `baseline` allows only the default capability list, which lacks `IPC_LOCK`. Making the whole tenant namespace `privileged` would also allow `hostPath: /` and `privileged: true`. Instead, keep `hostNetwork: false` and `privileged: false`, forbid `hostPath` with Kyverno, Gatekeeper or a `ValidatingAdmissionPolicy`, and permit only `IPC_LOCK` through a custom policy.
</details>

<details>
<summary>15. Compare Kyverno and OPA Gatekeeper.</summary>

| Dimension | Kyverno | OPA Gatekeeper |
|---|---|---|
| **Policy language** | Kubernetes YAML patterns, JMESPath, CEL | **Rego** in `ConstraintTemplate` plus `Constraint` CRDs |
| **Validation and audit** | `Enforce`/`Audit` plus `PolicyReport` CRs | `deny`/`dryrun`/`warn`, violations in `Constraint.status` |
| **Mutation** | Strategic-merge and JSONPatch | `Assign`/`AssignMetadata` CRDs |
| **Generation** | **`generate`**: creates default `NetworkPolicy`, `ResourceQuota`, `LimitRange` and `RoleBinding` for new namespaces | None native |
| **Image verification** | **Built-in `verifyImages`** (Cosign, SLSA attestations, digest mutation) | Needs an external provider (`Ratify`, `Connaisseur`) |
</details>

<details>
<summary>16. Why does OPA Gatekeeper need a `Config` resource for policies like `K8sUniqueIngressHost`?</summary>

By default OPA only sees `input.review.object`, the single object being admitted, not the other objects in the cluster. The `Config` resource with `spec.sync.syncOnly` (Namespace, Pod, Ingress) copies those objects into OPA's `data.inventory` cache. Rego can then check whether another Ingress already uses a hostname, or read an annotation from a Namespace.
</details>

<details>
<summary>17. How do you safely roll out a new Gatekeeper `Constraint` (`K8sAllowedRepos`) on a live cluster?</summary>

1. Apply the `ConstraintTemplate` and the `Constraint` with **`spec.enforcementAction: dryrun`** (or `warn`).
2. Wait for `gatekeeper-audit` to scan existing resources. It fills `status.totalViolations` and `status.violations`, and it exports the `gatekeeper_violations` metric.
3. Work with teams to fix every listed violation until `totalViolations: 0`.
4. Switch `enforcementAction` to **`deny`**.
</details>

<details>
<summary>18. How does Kyverno's `verifyImages` with `mutateDigest: true` prevent the mutable-tag time-of-check/time-of-use attack?</summary>

If admission verifies the signature of `trainer:v1` but the pod keeps the tag, an attacker who later overwrites `:v1` gets an unsigned image pulled on the next reschedule. `mutateDigest: true` rewrites `spec.containers[].image` to the verified immutable digest (`trainer:v1@sha256:4a8c...`). The kubelet then pulls only the exact signed bytes.
</details>

<details>
<summary>19. How does cert-manager's `cainjector` prevent `x509: certificate signed by unknown authority` on webhooks and `APIService`s?</summary>

Each webhook configuration and `APIService` has `clientConfig.caBundle`, which is the CA the API server uses to verify the webhook's TLS certificate. Annotate the object with **`cert-manager.io/inject-ca-from: <namespace>/<certificate-name>`**. `cainjector` watches the generated Secret and patches `caBundle` whenever the CA or certificate rotates.
</details>

<details>
<summary>20. Why must a multi-tenant GPU cluster deny `spec.nodeName` on tenant-submitted Pods?</summary>

A pod created with `spec.nodeName` set skips `kube-scheduler` and binds straight to that node. That bypasses taints and tolerations, so it can land on system nodes or on other teams' reserved nodes. It also bypasses node affinity, `nodeSelector`, Kueue or Volcano admission, and the `NodeResourcesFit` checks. Always deny user-set `spec.nodeName` with a `ValidatingAdmissionPolicy`, a Kyverno rule or a Gatekeeper rule.
</details>
## 5.22 Troubleshooting Kubernetes from the node: crictl, nsenter, tcpdump and ip

### 1. Method

#### Basics before you start

In simple words, troubleshooting is a search. You start with a broad question, such as "is it one pod or the whole cluster?", and you make each step narrower. A layer is one part of the stack, such as the application, the pod network, DNS, storage, the node or the control plane. Scope means how wide the failure is.

A tiny example: only one pod in a deployment fails. That points at the pod, its app or its node. If every pod on one node fails, the node is the suspect. If the failures began right after a deploy, the deploy is the suspect.

A failing workload rarely tells you where the fault is. First measure how wide the failure is: one pod, one node, one namespace, one zone, or the whole cluster. The list below turns that scope into a choice of layer, and each layer has its own first checks.

Scope comes first because it cuts the list fastest. If only one pod fails, suspect that pod, its app or its node. If every pod on one node fails, suspect the node. If failures began right after a deploy, suspect the deploy. Then pick the layer the symptom points to, form a hypothesis, and run the cheapest test that separates it from the alternatives. That test is often a single command.

Principles to keep at every step:

1. **Scope first.** One pod, a replica set, all pods on one node, all pods in one zone, or everything after a change? Differences between failing and healthy instances are the most informative clue.
2. **Observe before you change anything.** Capture `describe`, logs, events, metrics, `crictl` and `dmesg` before you restart. A restart destroys previous logs, process state and stuck I/O.
3. **Bisect the path.** Test each hop alone: pod IP against Service IP against DNS name, same node against cross-node, pod namespace against host namespace, inside the cluster against outside it.
4. **Change one thing at a time.** Keep each change reversible, and note timestamps.
5. **Prefer reproducible minimal tests** (a netshoot pod, `curl`, `nc`, `dig`, `iperf3`, `fio`, `nccl-tests`) over theory.
6. **Keep symptom and cause apart.** `CrashLoopBackOff` is a symptom. The cause is in the logs or the exit code. `OOMKilled` may be a leak, a limit that is too small, or `/dev/shm` pressure.
7. **Know the baseline.** What does healthy look like for latency, throughput and utilization? Dashboards and a known-good benchmark (iperf, fio, NCCL) shorten the diagnosis.
8. **Time-box and escalate with evidence.** Open-ended debugging drifts, and drift is expensive when GPUs sit idle.

### 2. kubectl toolkit

#### Basics before you start

In simple words, kubectl is the command-line client that talks to the API server. Every `get`, `describe` and `logs` call asks the control plane what it believes is true. The control plane is the record of what should exist, and it can lag behind reality. So kubectl tells you the desired state and the recorded state, and the node tells you the real state.

Key verbs:

- `get`. Lists objects or shows one object in short form.
- `describe`. Shows one object in detail, including its events.
- `logs`. Prints the text a container wrote to stdout and stderr.
- `events`. Lists the short records that Kubernetes writes about objects.
- `exec`. Runs a command inside a running container.
- `debug`. Starts a helper container, either inside a pod or as a new copy of a pod.
- `port-forward`. Tunnels a local port to a port in a pod.
- `top`. Shows current CPU and memory use. It needs metrics-server.
- `cp`. Copies files to or from a container.
- `auth can-i`. Asks the API server whether an identity may do an action.

A tiny example: `kubectl logs trainer-0 --previous` prints the output of the container's last run before it crashed. A plain `kubectl logs` may show only the new, empty start.

The commands move from a cluster overview to a single pod, then to debugging, and then to API-level checks.

```bash
# Orientation
kubectl get nodes -o wide; kubectl get pods -A -o wide | grep -v Running
kubectl get events -A --sort-by=.lastTimestamp | tail -30
kubectl get events --field-selector type=Warning -A
kubectl describe node <n> | sed -n '/Conditions/,/Events/p'
# Pod deep-dive
kubectl get pod <p> -o yaml | less
kubectl get pod <p> -o jsonpath='{range .status.containerStatuses[*]}{.name}{"\t"}{.state}{"\t"}{.lastState}{"\n"}{end}'
kubectl describe pod <p>
kubectl logs <p> -c <c> --previous --timestamps --tail=300
kubectl logs -l app=trainer --all-containers --prefix --since=30m --max-log-requests=50
kubectl top pod <p> --containers; kubectl top node
# Exec and debug
kubectl exec -it <p> -c <c> -- sh
kubectl attach -it <p> -c <c>                                                             # attach to PID 1 stdin/stdout when no shell is installed
kubectl debug -it <p> --image=nicolaka/netshoot --target=<c> --share-processes          # ephemeral container sharing namespaces
kubectl debug <p> -it --copy-to=<p>-debug --container=<c> --image=ubuntu -- bash         # copy with changed image/command (crashing app)
kubectl debug node/<n> -it --image=ubuntu -- chroot /host                                 # node debug pod with host filesystem at /host
kubectl cp <p>:/path ./local; kubectl port-forward pod/<p> 8080:80
# API-level
kubectl get --raw /readyz?verbose; kubectl get --raw /metrics | head
kubectl auth can-i create pods -n ns --as=system:serviceaccount:ns:sa
kubectl api-resources; kubectl explain pod.spec.containers.securityContext
kubectl diff -f manifest.yaml; kubectl rollout status deploy/x; kubectl rollout history deploy/x; kubectl rollout undo deploy/x
kubectl get pods -o custom-columns=NAME:.metadata.name,NODE:.spec.nodeName,IP:.status.podIP,QOS:.status.qosClass
kubectl get pod -A -o json | jq -r '.items[] | select(.status.containerStatuses[]?.lastState.terminated.reason=="OOMKilled") | .metadata.namespace+"/"+.metadata.name'
```

Each command answers one question, and the table below matches the question to the command.

| Question | Command |
|---|---|
| Which nodes and pods are unhealthy right now? | `kubectl get nodes -o wide`, `kubectl get pods -A -o wide \| grep -v Running` |
| What happened recently, in time order? | `kubectl get events -A --sort-by=.lastTimestamp` |
| What is the state and history of one pod? | `kubectl describe pod <p>`, then `kubectl get pod <p> -o yaml` |
| Why did the last run die? | `kubectl logs <p> -c <c> --previous --timestamps` |
| What is inside the running container? | `kubectl exec -it <p> -c <c> -- sh` (fails when no shell exists) |
| Can I debug a container that has no shell? | `kubectl debug -it <p> --image=nicolaka/netshoot --target=<c>` (ephemeral container) |
| Can I debug a pod that crashes at start? | `kubectl debug <p> --copy-to=<p>-debug -- sleep infinity` (copy with a new command) |
| How much CPU and memory is in use? | `kubectl top pod`, `kubectl top node` (needs metrics-server) |
| How do I reach a port that no Service exposes? | `kubectl port-forward pod/<p> 8080:80` |
| How do I move a file in or out? | `kubectl cp <p>:/path ./local` |
| Am I allowed to do this? | `kubectl auth can-i <verb> <resource> --as=<identity>` |
| Is the API server itself healthy? | `kubectl get --raw /readyz?verbose` |

Reading `describe` comes down to events, state and exit code. Events run from oldest to newest. A normal start reads Scheduled, Pulling, Pulled, Created and Started. Warnings such as FailedScheduling, FailedMount, Unhealthy, BackOff, Evicted and Killing show where it went wrong. If the events end with FailedMount, the pod was scheduled and the image was pulled, so the problem is the volume.

The State and Last State fields hold the exit code and reason:

- **137:** SIGKILL, which covers OOM kills.
- **143:** SIGTERM, a polite stop request.
- **1, 2:** application error.
- **126, 127:** command not executable, or not found.

The Conditions list shows PodScheduled, Initialized, ContainersReady and Ready.

Pick a team-approved toolbox image before the incident. Examples are `netshoot`, `busybox`, or your own image with `curl`, `dig`, `nc`, `tcpdump`, `iperf3`, `strace`, `perf`, `nvidia-smi` and `ibstat`. Ephemeral containers need RBAC for `pods/ephemeralcontainers`, and once added they cannot be removed. `kubectl debug node/...` runs a privileged pod with host namespaces, so restrict it with RBAC and policy (see the RBAC and admission sections of this chapter), and clean it up afterwards.

### 3. Node-level toolkit

#### Basics before you start

In simple words, the node is the machine where containers actually run. The API server only stores what should exist. To see the real packets, namespaces and processes, you use tools on the node. The container runtime (containerd here) starts and stops containers. `crictl` is the command-line client for it. `nsenter` runs a command inside a namespace of a process. A namespace is a private view of one resource, such as the network or the process list.

A tiny example: a pod has no `tcpdump` in its image. From the node, `nsenter -n` runs the node's `tcpdump` inside the pod's network namespace, so you capture the pod's traffic without installing anything in the image.

kubectl talks to the API server, which stores what should exist. The node is where things actually run, so packets, namespaces and runtime state need node-level tools.

#### 3.1 Container runtime state (crictl and ctr)

```bash
crictl pods; crictl ps -a; crictl images
crictl inspectp <pod-id> | jq '.status.network, .info.runtimeSpec.linux.namespaces, .info.cgroupPath'
crictl inspect <ctr-id> | jq '.info.pid, .status.state, .status.exitCode, .status.reason, .info.runtimeSpec.mounts, .info.runtimeSpec.linux.resources'
crictl logs --tail 100 <ctr-id>; crictl stats; crictl exec -it <ctr-id> sh
crictl pull <image>; crictl rmi <id>; crictl imagefsinfo; crictl info | jq '.config.containerd'
journalctl -u kubelet -u containerd --since "-30 min" | grep -E "error|fail|timeout|oom" -i | tail -50
ctr -n k8s.io tasks ls; ctr -n k8s.io containers info <id>
```

Kubernetes names things by pod and container. The node knows them by directory and ID. For the pod `trainer-0` in namespace `training`, the logs live in `/var/log/pods/<ns>_<name>_<uid>/`. The runtime has its own container ID, and `kubectl get pod -o jsonpath='{.status.containerStatuses[0].containerID}'` returns `containerd://<id>`. The process table has a host PID for the container's main process. Use the `--name` and `--namespace` filters on `crictl pods` to narrow the list.

#### 3.2 Namespaces: nsenter, lsns and unshare

```bash
PID=$(crictl inspect --output go-template --template '{{.info.pid}}' <ctr-id>)
sudo nsenter -t $PID -n ip addr; sudo nsenter -t $PID -n ip route; sudo nsenter -t $PID -n ss -tnap
sudo nsenter -t $PID -n -- tcpdump -ni eth0 -c 50 port 8000
sudo nsenter -t $PID -m ls /; sudo nsenter -t $PID -m cat /proc/mounts; sudo nsenter -t $PID -m df -h
sudo nsenter -t $PID -p -r ps aux            # PID namespace + its root
sudo nsenter -t $PID -a bash                   # enter all namespaces (needs a shell in the image's rootfs; use -n/-m selectively with host binaries)
sudo lsns -p $PID                              # which namespaces this process belongs to
ls -l /proc/$PID/ns; cat /proc/$PID/cgroup; cat /proc/$PID/status | grep -E 'Cap|Seccomp|NoNewPrivs'
sudo ls -l /proc/$PID/fd | head; sudo cat /proc/$PID/limits; sudo cat /proc/$PID/stack  # kernel stack (D-state)
```

`nsenter -n` runs host tools inside the pod's network namespace. The image does not need `tcpdump`, `ip`, `ss` or `curl`, and the host binaries stay under your control. `nsenter -m` shows the container filesystem as the container sees it. That is the right view when a file looks missing in the pod but is present on the node. `-a` enters every namespace and changes the root filesystem too, so only the host's trusted tools should run in that context.

#### 3.3 Networking tools

```bash
ip -br addr; ip -br link; ip route; ip rule; ip neigh; ip -s link show eth0           # errors/drops
bridge fdb show | head; bridge link; ip -d link show vxlan.calico
ss -ltnp; ss -s; ss -tin dst 10.0.0.5                                                 # listeners, summaries, TCP internals (rtt, cwnd, retrans)
nstat -az | grep -E 'Retrans|ListenOverflows|ListenDrops|TCPTimeouts'; netstat -s | head -40
conntrack -S; conntrack -L | wc -l; conntrack -L -p tcp --dport 443 | head
iptables-save | grep -E 'KUBE-SVC|KUBE-SEP|CNI|cali-|DROP|REJECT' | head -50; nft list ruleset | head -80
ipvsadm -Ln                                                                           # IPVS mode
tcpdump -ni any host 10.244.2.7 and tcp port 8000 -w /tmp/cap.pcap -c 2000            # then open in Wireshark
tcpdump -ni eth0 'icmp or (udp port 53)' -vv
tcpdump -ni any 'tcp[tcpflags] & (tcp-rst) != 0' -c 50                                  # resets
traceroute -n -T -p 8000 10.244.2.7; mtr -n -T -P 8000 10.244.2.7
ping -M do -s 1422 10.244.2.7                                                         # path MTU
curl -sv --connect-timeout 3 http://svc.ns.svc:8000/health -o /dev/null -w 'dns=%{time_namelookup} connect=%{time_connect} ttfb=%{time_starttransfer} total=%{time_total}\n'
dig +short svc.ns.svc.cluster.local @<coredns-ip>; dig +trace example.com
ethtool eth0; ethtool -S eth0 | grep -iE 'err|drop|discard'; ethtool -k eth0 | grep -E 'tso|gso|gro|udp_tnl'
ibstat; ibv_devinfo; rdma link; ibdev2netdev; perfquery; ib_write_bw -d mlx5_0 <peer>   # RDMA checks
```

To test pod connectivity, work from the client pod in a fixed order. Test DNS first, then the ClusterIP, then a specific backend pod IP, which bypasses kube-proxy. Then repeat the tests from the node in the host namespace, and from inside the pod namespace. Capture packets on the client veth, the node uplink and the server veth to see where they disappear. Then check the policy counters (`iptables -L -nv`, `cilium monitor --type drop`, `hubble observe --verdict DROPPED`), conntrack (`conntrack -E`), the MTU, and the ARP and neighbour state.

Example: if a lookup by name fails but the ClusterIP answers, the fault is DNS. If the ClusterIP fails but a backend pod IP works, suspect kube-proxy or the Service rules. The last test that fails points at the broken layer.

#### 3.4 Storage and filesystem

Start with the mount, then the filesystem, then the I/O latency. A missing, read-only or hung mount blocks the app before it reads a single byte.

```bash
findmnt -T /var/lib/kubelet/pods/<uid>/volumes/kubernetes.io~csi/<pv>/mount; findmnt -R /var/lib/kubelet | head -40
lsblk -f; blkid; df -hT; df -i; mount | grep -E 'nfs|lustre|ceph|fuse'
dmesg -T | grep -iE 'ext4|xfs|nfs|lustre|blk_update_request|I/O error|nvme'
iostat -x 1 5; pidstat -d 1 5; cat /proc/pressure/io; iotop -oPa
nfsstat -c; nfsiostat 1; mountstats /mnt/x
fio --name=rd --filename=/data/test --rw=randread --bs=4k --iodepth=32 --direct=1 --runtime=30 --time_based --size=2g
ps -eo pid,stat,wchan:30,cmd | awk '$2 ~ /D/'                                          # uninterruptible sleep
kubectl get volumeattachment; kubectl get pv,pvc -A | grep -v Bound
```

`findmnt` shows whether the volume is mounted where the pod expects it. `df` and `df -i` show whether the filesystem is full by bytes or by inodes. `dmesg` shows kernel I/O errors. `iostat` and `fio` measure latency. The `D` state in `ps` means a process is waiting on I/O and cannot be interrupted, even by a kill. That is the classic sign of a hung network mount.

#### 3.5 Processes and performance

Sample CPU, memory and I/O first, then stacks, then cgroup limits. Move from broad to narrow.

```bash
top -H; htop; pidstat -u -r -w 1; mpstat -P ALL 1; vmstat 1; sar -n DEV 1
perf top -p $PID; perf record -F 99 -g -p $PID -- sleep 30; perf report
strace -f -tt -T -p $PID -e trace=network,file -s 256 -o /tmp/strace.out       # syscalls (careful with overhead)
py-spy dump --pid $PID; py-spy top --pid $PID                                    # Python stacks without attaching a debugger
gdb -p $PID -batch -ex 'thread apply all bt' | head -80                         # native stacks (hung C/C++/CUDA processes)
cat /proc/$PID/stack; cat /proc/$PID/wchan; cat /proc/$PID/sched | head          # why is it sleeping?
cat /sys/fs/cgroup$(cut -d: -f3 /proc/$PID/cgroup)/{memory.events,cpu.stat,memory.max,memory.current,pids.current}
dmesg -T | tail -100; journalctl -k --since "-1h" | grep -iE 'oom|xid|nvrm|mlx|error|fail'
```

`top -H` and `pidstat` show which threads are busy. `perf` shows which code burns the time. `strace` shows the system calls, and it slows the process, so use it with care. `py-spy` and `gdb` show where the code is stuck. `py-spy` reads from outside, so it is safe for Python. The cgroup files show whether the kernel is throttling the process. The kernel log shows whether the kernel killed anything.

### 4. Failure playbooks

#### Basics before you start

In simple words, a playbook is a fixed set of checks for one symptom. Each playbook starts with the symptom, names the layer that most often causes it, and lists the commands in order. The pod states below are the signals you see first. Each state points to a layer, and the playbook for that layer confirms the cause.

A tiny example: a pod shows `ImagePullBackOff`. The state points at the image layer. The event message tells you whether the tag is wrong, the registry refused the login, or the network timed out.

In each case, an event or log names the layer, and that layer's checks confirm it.

#### Pod states at a glance

| State or status | What it means | First check |
|---|---|---|
| `Pending` | The scheduler has not placed the pod yet | `describe pod`, read the `FailedScheduling` message |
| `ContainerCreating` (long) | The node is preparing the sandbox, volumes or image | Events: `FailedMount`, `FailedCreatePodSandBox`, `Pulling` |
| `CreateContainerConfigError` | A referenced ConfigMap, Secret or key is missing | `describe pod`, then the named object |
| `CrashLoopBackOff` | The container starts, exits, and the kubelet waits longer each time | `logs --previous` and the exit code |
| `ErrImagePull` then `ImagePullBackOff` | The kubelet cannot pull the image, and it backs off between tries | The event message: `manifest unknown`, `unauthorized`, `toomanyrequests` |
| `OOMKilled` (reason, exit 137) | The kernel killed the container for using more memory than its limit | `lastState.terminated.reason`, and the memory limit |
| `Evicted` (phase `Failed`) | The kubelet removed the pod to relieve node pressure | `describe pod` for the eviction message, and the node conditions |
| `Terminating` (stuck) | Deletion was requested, but the pod has not gone away | `metadata.deletionTimestamp`, `metadata.finalizers`, the node |
| `Unknown` | The control plane lost contact with the node that runs the pod | Node status, then the kubelet on that node |
| `Completed` or `Error` (Jobs) | The Job's container finished, or failed | `logs`, then the Job's backoff and failure counts |

#### 4.1 Pod Pending

Pending means the scheduler has not placed the pod, so the problem is before the node.

1. Read the `FailedScheduling` message in `kubectl describe pod`. It counts the nodes by rejection reason.
2. **Resource:** for `Insufficient nvidia.com/gpu`, check `kubectl describe nodes | grep -A8 Allocated`. Also check fragmentation (free GPUs spread across nodes in pieces too small for the pod), taints, the device plugin's health, and pending Kueue admission (`kubectl get workload`).
3. **Placement:** relax affinity, selectors, taints or topology spread, or fix the labels. A label typo looks exactly like a capacity problem.
4. **Volume:** an unbound PVC, a zone conflict or the attach limits. The storage material covers these.
5. **Quota:** `exceeded quota` at creation rejects the pod rather than leaving it Pending. A Kueue job that is not admitted leaves no pods at all.
6. **Scheduler:** check its logs, the leader lease and the API latency.

#### 4.2 ContainerCreating for a long time

The container is waiting for something, and the event names it.

- `FailedMount`: CSI or the volume. Check `kubectl get volumeattachment`, the driver logs and `findmnt`.
- `FailedCreatePodSandBox`: CNI. Check `/etc/cni/net.d`, IP address management (IPAM), the MTU and the runtime logs.
- `Pulling`: a large image is still downloading. Check the registry bandwidth, `crictl images` and the mirror.
- `FailedAttachVolume`, device plugin allocation errors and `ErrImagePull` each point to their own layer.

#### 4.3 CrashLoopBackOff

Start with `kubectl logs --previous`, then let the exit code guide you:

- **137:** an OOM kill, or a SIGKILL. Check `OOMKilled`, the node pressure, and the memory limit against `/dev/shm` and the page cache.
- **139:** a segfault. This is often an image or driver mismatch, or a bad CUDA library.
- **126, 127:** the entrypoint is missing or not executable.
- **1, 2:** an application error, such as bad config, a missing secret or environment variable, a dependency that is down, or a wrong model path.
- **143:** SIGTERM, perhaps from a probe kill or an eviction.

To reproduce the crash, run `kubectl debug --copy-to` and override the command with `sleep infinity`. The copy keeps the volumes, environment and labels, but it does not exit. That lets you check the mounts, the environment, DNS, `nvidia-smi` and the permissions. Most mysterious crashes come down to a missing file or a wrong path.

#### 4.4 Network and Service failures

Traffic passes through DNS, endpoints, rules and the datapath. Use the traffic path check (DNS, endpoints, rules, datapath, backend) with these extra checks:

- Pod egress to the internet may depend on SNAT or a NAT gateway.
- Cross-node failures point to the CNI, the underlay or the MTU.
- Policy drops show up in Hubble or Calico.
- Conntrack exhaustion and `nf_conntrack` insert failures, kube-proxy not running on a node, stale IPVS entries, and NodePort source IP and traffic policy.
- Ingress or gateway 502 and 504 errors, and DNS delays of 5 seconds. The network and DNS material covers both.

Asymmetric routing with multiple NICs ties to reverse path filtering (`sysctl net.ipv4.conf.all.rp_filter`). Work from the first hop outward.

#### 4.5 Node NotReady

The control plane has stopped hearing the node's heartbeat. Run `kubectl describe node` to find the reason. Then, on the node, check the following:

- `systemctl status kubelet containerd` and `journalctl -u kubelet -n 200`
- The disk under `/var/lib/kubelet` and `/var/lib/containerd`, plus `free -h` and `dmesg -T | tail`
- The kubelet client certificate: `openssl x509 -in /var/lib/kubelet/pki/kubelet-client-current.pem -noout -dates`
- Clock sync with `chronyc tracking`, and API reachability with `curl -k https://<api>:6443/healthz`
- CNI readiness, PLEG (the kubelet's Pod Lifecycle Event Generator) and how quickly `crictl ps` answers

Node conditions tell you which pressure the kubelet sees. The kubelet sets each condition when a threshold is crossed.

| Condition | Meaning | Typical cause |
|---|---|---|
| `Ready` | The kubelet is healthy and the runtime and network are ready | `False` or `Unknown` means the node is not taking pods |
| `MemoryPressure` | Available memory is below the eviction threshold (default `memory.available<100Mi`) | Pods without limits, or system daemons using too much memory |
| `DiskPressure` | Node or image filesystem is low on space (defaults: `nodefs.available<10%`, `imagefs.available<15%`) | Old images, container logs, or checkpoints on the root disk |
| `PIDPressure` | Too many processes on the node | A fork bomb, or a leaking process pool |
| `NetworkUnavailable` | The network is not set up for the node | CNI not installed, or its agent crashed |

When the node controller loses contact, it marks the node `Unknown`. After the grace period (40 seconds by default) it adds the `node.kubernetes.io/unreachable:NoExecute` taint. Pods then stay for their toleration seconds (300 seconds by default) before the controller evicts them.

If you must take the node out for a long time, cordon it so no new pods arrive, and then drain it, as the day-two section describes.

Usual causes: kubelet certificate expiry, a runtime hang, a full disk, OOM of system daemons, a NIC going down, time skew, or a firewall change. Confirm the cause on the node before you restart anything, or the cause returns at the next busy hour.

#### 4.6 OOM and eviction

Separate the container's cgroup limit from the node's memory use. A container can be killed while the node has free memory, because it hit its own ceiling. A node can run short while every container stays under its limit.

For a pod, check `memory.events oom_kill`, the working set against the limit, and `df -h /dev/shm`. The page cache counts toward memory but can be reclaimed. GPU pinned memory counts too, and dataloader workers multiply the per-process memory. Find leaks with `tracemalloc` or `memray`. For a node-level kill, `dmesg | grep -i 'out of memory'` names the victim and the constraint (`CONSTRAINT_MEMCG` or `CONSTRAINT_NONE`).

Eviction shows as the `Evicted` state. The kubelet evicts pods in a fixed order. It picks BestEffort pods first, then Burstable pods that use more than their request, and Guaranteed pods last. Reservations for the system's own memory are covered in the scheduling material. Fix the limits and requests, reserve system memory, reduce the number of workers, and enforce Guaranteed QoS for critical pods.

#### 4.7 Terminating pods that never finish

A pod is Terminating when its `metadata.deletionTimestamp` is set. The pod is then waiting for something to finish. On the API side, check `deletionTimestamp` and `finalizers` in `kubectl get pod -o yaml`. A finalizer is a marker that a controller must remove before the object can go. A finalizer whose controller is dead holds the pod forever.

On the node, check whether the container still runs (`crictl ps`). Look for a D-state process through `/proc/PID/stack` and `wchan`, which points at NFS or Lustre hangs. Check for stuck unmounts (`lsof +D`, `fuser -vm`), an unresponsive kubelet, a hung runtime shim, or a failing CNI DEL. Fix the underlying I/O, then restart the kubelet or the runtime. If the node is gone, run `kubectl delete node`.

Use `--force --grace-period=0` only as a last resort, and only after you confirm that nothing can still write to RWO storage. Otherwise the data can be corrupted.

#### 4.8 DNS issues

Test from inside the pod. Check `/etc/resolv.conf`, run `dig @kube-dns`, and look at the search path. A long search list slows every lookup. Then check the CoreDNS pods, endpoints, logs and metrics. Also check the NodeLocal cache, the upstream resolvers, conntrack races, a NetworkPolicy that blocks UDP or TCP port 53, and the headless service readiness.

#### 4.9 Storage problems

Use the storage checks for PVC Pending, Multi-Attach and FailedMount. For a full or read-only filesystem, check `dmesg` for a remount to read-only, then check the inodes and quotas. For slow I/O, use `iostat`, `fio` and the backend metrics, and look for D-state processes. Also consider a crashed CSI node plugin or a broken FUSE mount. Decide whether the volume is full, slow or unmounted before you touch the workload.

#### 4.10 Image pull failures (ImagePullBackOff)

The kubelet asks the runtime to pull the image. If the pull fails, the pod shows `ErrImagePull`. The kubelet then waits longer between tries, and the state changes to `ImagePullBackOff`. The state does not heal by itself, so read the event message.

- `manifest unknown` or `not found`: the image name or tag is wrong, or the tag was never pushed. Check the exact reference in the pod spec.
- `unauthorized` or `denied`: the registry needs a login. Check the pod's `imagePullSecrets`, the ServiceAccount's pull secrets, and whether the token expired.
- `toomanyrequests`: a public registry rate limit. Use a mirror or an authenticated pull.
- `i/o timeout` or `no such host`: the node cannot reach the registry. Check DNS, the proxy and the firewall from the node itself.
- `x509`: the registry certificate is not trusted by the node. Install the CA, or fix the mirror configuration.

On the node, test the pull by hand with `crictl pull <image>`. Then fix the reference, the secret or the network path, and the kubelet retries on its own.

#### 4.11 Control-plane slowness

Check API latency by verb and resource with `apiserver_request_duration_seconds`. Then check the API priority and fairness rejections, the etcd fsync and database size, the controller queue depth, the webhook latency, the noisy clients in the audit logs, and the node count and watch load. Fixes include throttling clients, repairing webhooks, defragmenting etcd, or adding resources.

#### 4.12 Cluster-wide incidents after change

When many things break at once, look for the change that landed just before. Check GitOps commits, Helm upgrades, node pool updates, certificate renewals, webhook or policy changes, and CRD upgrades. Roll back the most recent risky change, and compare the working and failing zones or pools. Check the shared dependencies too: DNS, the registry, the identity provider, the storage backend, the time source and license servers.

### 5. Evidence, communication and learning

#### Basics before you start

In simple words, evidence is the proof you keep while you work, so that you can explain later what happened. A timeline lists events in UTC order. An incident is an unplanned event that hurts users. A post-incident review is the meeting after an incident, where the team learns from it. A blameless review asks how the system allowed the failure, not who caused it.

A tiny example: at 02:14 UTC an alert fires for NotReady nodes. At 02:19 you run `journalctl` on the node and save the output. The saved log is evidence, and the note with the time is the timeline.

Keep an incident log. Write down a UTC timeline, your observations, the commands you ran, the changes you made, who did what, and the exact error strings.

Collect artifacts as you go. These include `kubectl get ... -o yaml` snapshots, `describe` output, pod logs (including `--previous`), node journals, `dmesg`, packet captures, metric links with time ranges, `nvidia-bug-report`, Hubble flows and audit log excerpts. For support cases, add `kubectl cluster-info dump`, `sosreport` and the vendor bundles.

Send status updates at fixed intervals. State the impact clearly, and give an ETA only when you have a basis for it.

The post-incident review is blameless. It covers the timeline, the contributing factors (not one "root cause"), the detection gaps, how well the mitigation worked, and action items with owners for automation, alerts, guardrails, docs and tests. Turn recurring manual diagnosis into automated checks, such as preflight checks, node problem detector rules and health probes.

### 6. Common mistakes

#### Basics before you start

In simple words, these are the habits that cause most problems in this area. Each one looks harmless on day one, and each one costs time later. Use the list as a checklist when you review a change.

A tiny example: a pod with a missing readiness probe is marked Ready too early, so traffic reaches it before the app can answer. A check of the probe in review would have caught it.

- Restarting before diagnosing, or deleting a crashing pod instead of reading `--previous` logs. Trusting `Running` and ignoring readiness and events.
- Debugging the application when the node, network or storage is at fault (or the reverse). Testing only through Service names, which adds DNS, NAT and policy to the test.
- Running `tcpdump` only on the node's primary interface, which misses the veth and bridge hops.
- Changing several things at once, or leaving fixes undocumented.
- Using `kubectl delete pod --force` on stateful workloads, and removing finalizers without understanding the cleanup they do.
- Ignoring kernel logs (Xid, OOM, I/O errors).
- Leaving privileged debug pods and ephemeral containers running.
- Alerts without links to the playbook, the dashboard and the confirming command.

### 7. Interview angles

#### Basics before you start

In simple words, these questions test whether you can explain the ideas and reason about them under pressure. Answer each one in two or three sentences. Start in plain words, then add the object names.

Answer out loud, in the order you would act, rather than listing every tool you know.

- "A pod is stuck in ContainerCreating. Walk me through diagnosing it."
- "A service is intermittently failing. How do you localize whether it is DNS, kube-proxy, the CNI or the app?"
- "How do you capture traffic from inside a pod without tools in the image?" (`nsenter -n` from the node, or ephemeral containers.)
- "A training job hangs after hours. What do you check?" (Ranks, NCCL, Xid, `py-spy`, network counters, stragglers.)
- "A node goes NotReady intermittently. What are the likely causes and how do you confirm?"
- "What do exit codes 137, 139 and 143 mean?"
- "How do you debug a distroless container?"
- "How do you run effective incident response and post-incident reviews?"

### How it fails

In simple words, these are the failures seen most often in this section. Each item gives the symptom, the cause and the first check.

1. **`kubectl exec` fails with "executable file not found".** The image has no shell. Use an ephemeral container with `--target`, or a copy of the pod with a different command.
2. **`kubectl top` fails with "Metrics API not available".** metrics-server is missing or unhealthy. Check its pod and the `v1beta1.metrics.k8s.io` APIService.
3. **The logs are empty after a crash.** The current container is new and has not written yet. Read `--previous`.
4. **A debug pod is still running a day later.** It was never cleaned up. Find and delete the leftover debug pods, and tighten the RBAC that created them.
5. **A host tool shows the wrong namespace.** The PID was for a pause container or a stale container. Re-read the PID from `crictl inspect` for the running container.
6. **`tcpdump` shows nothing for the pod.** The capture ran on the primary interface, which misses the veth and bridge hops. Capture inside the pod namespace with `nsenter -n`.
7. **`ps` shows many D-state processes.** A network or storage mount is hung. Fix the storage path first, because killing the processes will not work.
8. **A pod sits in Pending with a GPU request.** The free GPUs are fragmented across nodes, or the device plugin is down. Read the `FailedScheduling` count per reason, then check the allocatable GPUs on each node.
9. **A pod is in `Unknown` after a node drops out.** The node stopped reporting, so the control plane cannot confirm the pod state. Check the node first, and do not delete the pod until the node is confirmed down.
10. **A node flaps between Ready and NotReady.** PLEG is slow, or the container runtime is overloaded. Time the CRI calls, and check the disk I/O under the runtime directory.
11. **The incident log has no timestamps.** Nobody can reconstruct the order of events. Start the log with a UTC timestamp on every line.
12. **Evidence is lost because the pod was restarted first.** The previous logs were overwritten. Capture the evidence before any restart.
13. **The review names one person as the cause.** The fix is a process change, not a warning. Rewrite the contributing factors as system gaps.
14. **The team restarts the node, and the root cause disappears.** The evidence was destroyed before anyone read it. Capture the logs, stacks and events first, then restart.
15. **A fix is applied to the application, but the problem is in the node.** The scope was never measured. Check whether the failure follows the pod or the node.
16. **Every pod on a node fails, and the team blames the deploy.** The node is the common factor. Check the node conditions and the kubelet logs first.

### Checkpoint questions (20)

<details>
<summary>1. Why is "restart the Pod / reboot the node first" an anti-pattern on a production GPU cluster, and what should you capture first?</summary>

A restart destroys the evidence. The Python and CUDA stacks of a deadlocked collective (`py-spy dump`, `gdb`), `/proc/$PID/stack` and `conntrack` state all vanish, and a repeat crash overwrites `kubectl logs --previous`. Capture first: `kubectl describe pod`, `kubectl logs --previous`, the `py-spy` or `gdb` stacks if the process is hung, `dmesg -T`, `journalctl -u kubelet -u containerd`, and `nvidia-bug-report.sh`. Then drain or reboot.
</details>

<details>
<summary>2. Decode container exit codes 1, 126, 127, 137, 139 and 143, and explain the `128 + N` rule.</summary>

A process killed by signal N reports the exit status `128 + N`.
- **1, 2:** application error. Read `kubectl logs --previous`.
- **126:** command cannot execute. The entrypoint lacks `chmod +x`, or the architecture is wrong, such as `arm64` on `amd64`.
- **127:** command not found. The entrypoint path or `$PATH` is wrong.
- **137** (`128+9`, SIGKILL): the OOM killer (`OOMKilled`), a `livenessProbe` kill, or exceeding `terminationGracePeriodSeconds`.
- **139** (`128+11`, SIGSEGV): an invalid memory access in a C, C++ or CUDA library, corrupt shared memory, or a CUDA driver and runtime ABI mismatch.
- **143** (`128+15`, SIGTERM): a graceful shutdown signal from the kubelet.
</details>

<details>
<summary>3. Compare the three modes of `kubectl debug`: ephemeral container, Pod copy and node debug.</summary>

- **Ephemeral container** (`kubectl debug -it <pod> --image=nicolaka/netshoot --target=<ctr>`): injected into the running pod. It shares the pod's network and IPC namespaces and the target's PID namespace. It is best for distroless or shell-less containers that are still running or hung.
- **Pod copy** (`--copy-to=<pod>-debug --container=<ctr> -- bash`): a clone with the same volumes, env and labels, but an overridden command or image (`bash`, `sleep infinity`). It is best for `CrashLoopBackOff` pods that exit before you can `exec`.
- **Node debug** (`kubectl debug node/<node> -it --image=ubuntu`): a privileged pod in the host network, PID and IPC namespaces, with the node's root at `/host` (`chroot /host`). It is best when SSH to the node is unavailable.
</details>

<details>
<summary>4. How do you run the host's `tcpdump`, `ss` or `ip` inside a Pod's network namespace without installing anything in the image?</summary>

On the pod's node, get the host PID (`PID=$(sudo crictl inspect <container-id> | jq -r '.info.pid')`). Then enter only the network namespace with `nsenter -t $PID -n`. You stay in the host's mount namespace, so the host binaries run against the pod's `eth0` and sockets:

```bash
sudo nsenter -t $PID -n ss -tnap
sudo nsenter -t $PID -n tcpdump -ni eth0 -nn port 8000
```
</details>

<details>
<summary>5. Why shouldn't you run `sudo nsenter -t $PID -a` on an untrusted tenant container?</summary>

`-a` includes `-m`, which switches the root filesystem to the container's. Commands like `bash` or `ls` then run the tenant's binaries with your host root privileges. A trojaned `/bin/bash` or `libc.so` would give the tenant root on the node. Use `-n` for the network namespace, or inspect `/proc/$PID/root/...` with trusted host binaries.
</details>

<details>
<summary>6. Walk through the four-hop bisection when Pod A cannot reach `http://vllm.serving.svc.cluster.local:80/health`.</summary>

From Pod A (or `nsenter -n` on its node), test in this order:
1. **Same-node backend pod IP** (`curl http://<pod-ip>:8000/health`). If this fails, check the backend app, `ss -ltnp`, `targetPort`, the local CNI or a NetworkPolicy.
2. **Cross-node backend pod IP.** If hop 1 works but this fails, check the cross-node CNI routing, the overlay firewall (UDP 4789 or 6081, BGP 179), and the MTU.
3. **Service ClusterIP.** If the pod IPs work but the ClusterIP fails, check the EndpointSlices (zero Ready, wrong selector or `targetPort`), the kube-proxy or Cilium socket-LB rules, and conntrack exhaustion.
4. **Service DNS name.** If the ClusterIP works but the name fails, check CoreDNS, `/etc/resolv.conf`, or an egress NetworkPolicy that blocks port 53.
</details>

<details>
<summary>7. After an OOM kill, what is the difference between `CONSTRAINT_MEMCG` and `CONSTRAINT_NONE` in `dmesg`?</summary>

- **`CONSTRAINT_MEMCG`** (with `oom_memcg=/kubepods.slice/...`): the container hit its own cgroup limit (`resources.limits.memory`, `memory.max`), even though the node may have free RAM. Raise `limits.memory` (remember that `/dev/shm` counts toward `memory.current`), or fix the leak.
- **`CONSTRAINT_NONE`:** the whole host ran out of RAM. Set `kubeReserved`, `systemReserved` and `evictionHard` (`memory.available`) in the `KubeletConfiguration`, so the kubelet evicts pods before the kernel kills system daemons.
</details>

<details>
<summary>8. How do you inspect a hung PyTorch process and its C++/CUDA/NCCL threads without restarting the Pod?</summary>

Get the host PID with `crictl inspect`, then:
1. `sudo py-spy dump --pid $PID` reads the interpreter from outside, and shows the exact `.py` line where the process stopped (inside `dist.all_reduce()`, `DataLoader.__next__()`, or an S3 download).
2. For native threads, `sudo cat /proc/$PID/task/*/stack` and `wchan` give the kernel sleep stack. `sudo gdb -p $PID -batch -ex 'thread apply all bt'` shows whether the threads sit in `ncclKernel_AllReduce`, `ibv_poll_cq`, `epoll_wait` or `pthread_mutex_lock`.
</details>

<details>
<summary>9. A Pod has been `Terminating` for 30 minutes. How do you find out why, from the API server and from the node?</summary>

API side: run `kubectl get pod <p> -o yaml`. Is there a `metadata.finalizers` entry that waits on a dead controller? Is the node NotReady, so the kubelet cannot confirm that the container died?

Node side: `crictl ps -a | grep <pod>` shows whether the container still runs. Look for D-state processes with `ps -eo pid,stat,wchan:30,cmd | awk '$2 ~ /D/'`, and `sudo cat /proc/$PID/stack`. A process stuck in `nfs_wait_on_request` or `ll_file_io_generic` (Lustre) cannot be killed until the storage recovers, until the mount is lazily unmounted (`umount -l`), or until the node reboots. Check `journalctl -u kubelet` for `UnmountVolume ... device or resource busy`, and find the open files with `sudo lsof +D /var/lib/kubelet/pods/<uid>`.
</details>

<details>
<summary>10. What does `ss -tin dst <peer-pod-ip>` show when debugging slow pod-to-pod TCP throughput?</summary>

It shows the kernel's live TCP state for each socket: `rtt:<ms>/<var>`, `cwnd` and `ssthresh` (the congestion window and the slow-start threshold), `retrans:<current>/<total>`, `send`, `pacing_rate`, `delivery_rate`, and the active algorithm (`bbr` or `cubic`). A rising `retrans` count with a collapsing `cwnd` proves packet loss or MTU blackholing on the path.
</details>

<details>
<summary>11. How do you check for packet drops from `conntrack` exhaustion or socket listen-queue overflow?</summary>

On the node, run `conntrack -S` and `dmesg | grep conntrack`. Check `insert_failed` and `drop`, and compare `/proc/sys/net/netfilter/nf_conntrack_count` with `nf_conntrack_max`. Then run `nstat -az | grep -E 'ListenOverflows|ListenDrops|TcpExtTCPSynRetrans'`. If `TcpExtListenOverflows` or `ListenDrops` keeps climbing inside the pod's namespace (`nsenter -t $PID -n nstat -az`), the application's `listen()` backlog is overflowing. The backlog is capped by `somaxconn`. The server accepts too slowly, or it is CPU-throttled.
</details>

<details>
<summary>12. Why does a multi-NIC GPU Pod (CNI `eth0` plus Multus `net1..net8`) silently drop incoming packets on `net1`, and which sysctl fixes it?</summary>

Reverse path filtering. With `net.ipv4.conf.all.rp_filter=1` (strict), a packet that arrives on `net1` from `192.168.50.20` is dropped if the pod's routing table would send the reply out through `eth0` (the default route). The kernel treats the packet as spoofed. The `IPReversePathFilter` counter in `nstat -az` records these drops. Set `rp_filter` to `2` (loose) or `0` on multi-homed interfaces, or add explicit subnet or policy routes for each secondary interface.
</details>

<details>
<summary>13. A GPU Pod is `Running` and `nvidia-smi` works on the host, but in the Pod it returns `command not found` or `Failed to initialize NVML: Driver/library version mismatch`. Diagnose both.</summary>

Case 1 (missing, or `No devices were found`): check that the pod requests `resources.limits["nvidia.com/gpu"]`. Without that request, the kubelet never calls the device plugin, and the runtime injects no `/dev/nvidia*` files and no `nvidia-smi`. Check that the RuntimeClass (`nvidia`) or the default containerd runtime uses the `nvidia-container-runtime` hook or CDI. Inspect the devices with `crictl inspect <ctr-id> | jq '.info.runtimeSpec.linux.devices'`.

Case 2 (version mismatch): either the host kernel module `nvidia.ko` was upgraded (for example by an unattended `apt-get upgrade`) without reloading the module and restarting pods (`cat /proc/driver/nvidia/version` shows the loaded version), or the image bind-mounted a mismatched `libnvidia-ml.so` or `libcuda.so` through `LD_LIBRARY_PATH`, which shadows the host library.
</details>

<details>
<summary>14. Why does a multi-node PyTorch job hang in `dist.init_process_group("nccl")` right after `NCCL INFO Bootstrap : Using eth0:10.244.1.15`, and how do you debug it?</summary>

NCCL builds a TCP bootstrap ring over `NCCL_SOCKET_IFNAME`. It then exchanges RDMA queue-pair and GID information to connect the data plane, using dynamic ephemeral ports. The hang happens in the step after the bootstrap. Re-run with `NCCL_DEBUG=INFO` and `NCCL_DEBUG_SUBSYS=INIT,NET,ENV` to see where the initialization stops. Common causes:
- A NetworkPolicy or host firewall allows `MASTER_PORT` (29500) but blocks the ephemeral TCP ports that NCCL opens between rank pairs.
- NCCL picks a non-routable interface (`docker0`, `lo`, or an unconfigured `net1`) because of a wrong `NCCL_SOCKET_IFNAME` or `NCCL_IB_HCA`.
- On RoCEv2, a wrong `NCCL_IB_GID_INDEX` (usually `3` for IPv4 RoCEv2) points at a RoCEv1 GID, and queue pairs time out across L3 switches.
- A too-small `/dev/shm` (64 MiB by default), or a missing `IPC_LOCK` capability (`ulimit memlock`).
</details>

<details>
<summary>15. How do you check whether a GPU's PCIe link has downtrained (for example Gen5 x16 to Gen3 x4)?</summary>

```bash
nvidia-smi --query-gpu=index,gpu_bus_id,pcie.link.gen.max,pcie.link.gen.current,pcie.link.width.max,pcie.link.width.current --format=csv
sudo lspci -vv -s <bus_id> | grep -E 'LnkCap:|LnkSta:|AER'
```

`LnkCap` is the maximum the link can reach, and `LnkSta` is what it negotiated. If `LnkCap` says `32GT/s, x16` but `LnkSta` says `8GT/s (downgraded), x4 (downgraded)`, the riser or the slot has a signal-integrity problem. Cordon the node for hardware repair.
</details>

<details>
<summary>16. What is the PyTorch/NCCL Flight Recorder, and how does it diagnose hangs on 1,000-GPU jobs?</summary>

When one rank hangs, the other 999 wait and time out (`Watchdog caught collective operation timeout`), and the log does not show who caused it. With `TORCH_NCCL_TRACE_BUFFER_SIZE=2000` and `TORCH_NCCL_DUMP_ON_TIMEOUT=1`, each rank keeps a ring buffer of recent collectives. The buffer records the sequence number, type, tensor size, and start and end times, and it is dumped on timeout. The culprits are the ranks that never entered the stalled sequence. They were stuck earlier, in a data loader, a checkpoint write or a custom kernel. The victims entered the sequence and waited.
</details>

<details>
<summary>17. How do you tell whether kubelet's PLEG or `containerd` flipped a node to `NotReady`?</summary>

Look in `kubectl describe node` or `journalctl -u kubelet` for `PLEG is not healthy: pleg was last seen active 3m12s ago; threshold is 3m0s`. Then time the CRI calls with `time sudo crictl ps` and `time sudo crictl pods`. If they hang or take more than 10 seconds, containerd is overloaded or hung. The cause is often slow disk I/O under `/var/lib/containerd` during image unpacking, or a `runc` shim stuck in D state. Check `journalctl -u containerd`, `iostat -xz 1` and `/proc/pressure/io`.
</details>

<details>
<summary>18. How do `kubectl attach`, `cp` and `port-forward` help debug a container with no shell and ephemeral containers disabled?</summary>

`kubectl attach -it <pod> -c <ctr>` connects your terminal to PID 1's stdin, stdout and stderr, and no shell is needed. `kubectl port-forward pod/<pod> 8080:8080` tunnels a local port through the API server to the pod's port. That reaches debug endpoints that a Service does not expose, such as `/debug/pprof/`, `/metrics` and `/healthz`. `kubectl cp` copies files in or out.
</details>

<details>
<summary>19. What generates an official NVIDIA diagnostic bundle on a GPU node, and what does `kubectl cluster-info dump` collect?</summary>

`sudo nvidia-bug-report.sh` writes `nvidia-bug-report.log.gz`. It contains `nvidia-smi -q`, the kernel Xid logs, the `lspci -vvv` topology, NVLink status, Fabric Manager logs and driver parameters. NVIDIA support and RMA tickets require it. `kubectl cluster-info dump --namespaces kube-system,gpu-operator,training --output-directory=./incident-bundle` exports the nodes, events, pod descriptions and container logs for the named namespaces.
</details>

<details>
<summary>20. What are the core elements of a blameless post-incident review after a major GPU cluster outage, and how should action items be structured?</summary>

1. **Impact summary:** outage duration, GPU-hours lost, the teams and SLOs affected, and the achieved RTO and RPO.
2. **UTC timeline:** the trigger, the first alert, the on-call acknowledgment (time to detect), the layer that was isolated, the mitigation (time to restore), and full recovery.
3. **Contributing factors** through Five Whys across systems, not blame. Ask why the bug happened, why validation missed it, and why detection and mitigation took as long as they did.
4. **Action items** grouped as Prevent, Detect and Mitigate. Turn each recurring manual diagnostic command into an automated preflight gate, a node problem detector rule, an admission policy, or a runbook link in the alert annotation.
</details>
## 5.23 Security controls for workloads and clusters

### 1. Least-privilege access

#### Basics before you start

In simple words, least privilege means each identity gets only the rights it needs for its job, and nothing more. An identity is a user, a group or a ServiceAccount. A right is one verb on one kind of resource, such as `list` on `pods`. The RBAC material earlier in this chapter explains how Roles and bindings are written. This part covers how to check that they are narrow.

A tiny example: a monitoring agent needs `list` and `watch` on pods. If it also holds `delete` on pods, a bug in the agent can delete your training jobs.

The checks are simple. Give each workload its own ServiceAccount. Never bind `cluster-admin` to a person, a CI job or a group that many people belong to. Avoid wildcards (`*`). Watch for the grants that are powerful even when they look small, such as `pods/exec`, `nodes/proxy`, `serviceaccounts/token` and `get` on `secrets`.

```bash
# Who holds cluster-admin, and through which binding?
kubectl get clusterrolebindings -o json | jq -r '.items[] | select(.roleRef.name=="cluster-admin") | .metadata.name + ": " + ((.subjects // []) | map(.kind + "/" + .name) | join(", "))'
# What can a CI identity do in one namespace?
kubectl auth can-i --list -n team-a --as=system:serviceaccount:ci:ci-runner
# Who can read secrets in this namespace? (krew plugin)
kubectl who-can get secrets -n team-a
```

| Narrow rule | Broad rule |
|---|---|
| `get` on named secret `hf-token` | `list` or `watch` on all secrets |
| `get`, `list` on `pods` and `pods/log` | `*` on `pods` |
| A Role inside one namespace, bound to one group | A ClusterRoleBinding to `system:authenticated` |
| `create` on `jobs` in the team namespace | `create` on `pods/exec` in production |

### 2. NetworkPolicy

#### Basics before you start

In simple words, a NetworkPolicy is a rule that allows or blocks network traffic to and from pods. Without any policy, every pod accepts traffic from every other pod. Once a policy selects a pod, only the traffic the policy allows gets through. The CNI plugin must enforce policies. Calico and Cilium do. Some simple CNI plugins accept policy objects and silently ignore them.

- Ingress. Traffic that comes into a pod.
- Egress. Traffic that leaves a pod.
- Selector. The labels that choose which pods a rule applies to.
- Default deny. A policy with no allow rules, so everything is blocked until another rule opens it.

A tiny example: a team applies a default-deny egress policy. Every pod loses name lookups at once, because DNS traffic on port 53 is now blocked. The fix is one extra rule that allows DNS.

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: { name: default-deny, namespace: team-a }
spec:
  podSelector: {}
  policyTypes: [Ingress, Egress]
---
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata: { name: allow-dns, namespace: team-a }
spec:
  podSelector: {}
  policyTypes: [Egress]
  egress:
    - to:
        - namespaceSelector: { matchLabels: { kubernetes.io/metadata.name: kube-system } }
          podSelector: { matchLabels: { k8s-app: kube-dns } }
      ports:
        - { protocol: UDP, port: 53 }
        - { protocol: TCP, port: 53 }
```

Roll the policies out one namespace at a time. Start with an allow rule for DNS and for the traffic the app really needs. Then add the default deny. Test each change from a debug pod, and check the drop counters. With Cilium, use `hubble observe --verdict DROPPED`. With Calico, read the flow logs.

```bash
kubectl get networkpolicy -A
kubectl describe networkpolicy default-deny -n team-a
kubectl run np-test --rm -it --image=nicolaka/netshoot -n team-a -- curl -m 3 -sv http://api.team-a.svc:8080/health
```

### 3. Image scanning and supply chain

#### Basics before you start

In simple words, a container image is a packaged set of files and programs. The packages inside it can contain known security flaws, called vulnerabilities, and each flaw has an ID such as a CVE number. A scanner compares the packages with a database of known flaws. An SBOM (software bill of materials) is a list of every package in an image. A signature proves who built the image. A digest is a hash of the image's exact bytes, and it never changes for a given image.

A tiny example: the tag `trainer:1.4.2` can be pushed again with new bytes. The digest `trainer@sha256:4a8c...` always means the same bytes. A policy that requires the digest and a signature stops a replaced image from running.

The supply chain has five steps. Build the image from a pinned base. Scan it in CI and fail the build on serious findings. Generate an SBOM and keep it with the image. Sign the image. At admission, verify the signature and rewrite the reference to the digest.

```bash
trivy image --severity HIGH,CRITICAL --exit-code 1 registry.example.com/trainer:1.4.2
syft registry.example.com/trainer:1.4.2 -o spdx-json > sbom.json
cosign sign --key cosign.key registry.example.com/trainer@sha256:<digest>
cosign verify --key cosign.pub registry.example.com/trainer@sha256:<digest>
kubectl get pod trainer-0 -n training -o jsonpath='{.status.containerStatuses[0].imageID}{"\n"}'
```

GPU base images are large, and they carry CUDA libraries that need scanning too. Pull base images from a trusted registry, pin their digests, and rebuild them on a schedule, so fixes arrive. A scanner finding is not always a live risk. Use an exception process that names the owner and an expiry date, instead of ignoring the finding.

### 4. Audit logs

#### Basics before you start

In simple words, the audit log is the record of who did what to which object, and when. Each entry describes one API request. It has the user, the verb, the resource, the namespace and the response status. The audit policy decides how much detail each request gets.

The audit levels are `None` (log nothing), `Metadata` (who, what and when, without the body), `Request` (the body sent by the client) and `RequestResponse` (the body in both directions). Each request passes through stages: `RequestReceived`, `ResponseStarted`, `ResponseComplete` and `Panic`.

A tiny example: someone runs `kubectl get secret hf-token -n training`. With a `Metadata` rule for secrets, the log shows who read it and when, but not the token value. With a `RequestResponse` rule, the log would contain the secret itself, and the audit log would become a new place to leak secrets.

```yaml
apiVersion: audit.k8s.io/v1
kind: Policy
omitStages: [RequestReceived]
rules:
  - level: None
    users: ["system:kube-proxy"]
    verbs: ["watch"]
    resources: [{ group: "", resources: ["endpoints", "services"] }]
  - level: Metadata                       # who read or changed secrets, never the values
    resources: [{ group: "", resources: ["secrets", "configmaps"] }]
  - level: RequestResponse
    verbs: ["create", "delete"]
    resources: [{ group: "rbac.authorization.k8s.io", resources: ["clusterrolebindings"] }]
  - level: Metadata
```

The API server reads the policy from `--audit-policy-file` and writes to `--audit-log-path`. It rotates the file with `--audit-log-maxage`, `--audit-log-maxbackup` and `--audit-log-maxsize`. A webhook backend (`--audit-webhook-config-file`) can send events to a central system instead. A kubeadm cluster needs these flags set in its `ClusterConfiguration`, because hand edits to the manifest are lost on upgrade.

```bash
# Who read secrets in the training namespace, and when?
jq -r 'select(.objectRef.resource=="secrets" and .objectRef.namespace=="training" and .verb=="get") | .requestReceivedTimestamp + " " + .user.username' /var/log/kubernetes/audit.log
```

Alert on the events that matter most. Those include a new ClusterRoleBinding, an `exec` into a production pod, a secret read by an identity that never reads secrets, and a token created for a ServiceAccount.

### 5. Secrets handling in operations

#### Basics before you start

In simple words, this part is about what you do with secrets after they exist. Secrets must stay out of Git, chat, tickets, logs and events. They must be rotated on a schedule, and you must know who can read them. The earlier Secrets material explains how to store them. This part explains how to run them.

A tiny example: a token leaks in a pasted log. You need to know three things at once: which pods mount it, who could have read it, and how to replace it without a long outage.

Rules that help in daily work:

- Never paste a secret value into a ticket or a chat. Refer to the secret by name, for example `training/hf-token`.
- Use `kubectl get secret <name> -o name` to confirm that the object exists, without printing its data.
- Rotate on a schedule, and rotate at once after any leak.
- Keep a list of the pods that mount each secret, so you can restart them after rotation.

```bash
# Which pods mount this secret?
kubectl get pods -A -o json | jq -r '.items[] | select(.spec.volumes[]?.secret.secretName=="hf-token") | .metadata.namespace + "/" + .metadata.name'
# Confirm the secret exists, without printing values
kubectl get secret hf-token -n training -o name
```

When a secret leaks, the steps are the same every time. First, revoke or disable the credential at its issuer. Second, create the new value and write it into the secret store. Third, restart the pods that read it, so they load the new value. Fourth, search the audit log for the reads and the Git history for the value. Fifth, write down the timeline for the review.

### How it fails

In simple words, these are the failures seen most often in this section. Each item gives the symptom, the cause and the first check.

1. **A CI job can read every Secret in the cluster.** A ClusterRoleBinding gave it `list` on secrets. Remove the binding, rotate the exposed secrets, and check the audit log for reads.
2. **A former team member still has access.** Their group binding was not removed when they moved teams. Review the bindings by subject each quarter, and remove the stale ones.
3. **An operator's Role grows over time.** Each upgrade added a wildcard, and no one reviewed it. Compare the chart's ClusterRole against the live one, and tighten it.
4. **A pod cannot resolve any name after a policy change.** The egress policy blocks port 53. Add the DNS allow rule, and test with `dig` from inside the pod.
5. **Traffic from another namespace is dropped.** The namespace selector does not match, often because the namespace has no label. Label the namespace, or match it with `kubernetes.io/metadata.name`.
6. **A policy has no effect at all.** The CNI does not enforce policies. Check the CNI, and confirm that its policy controller runs.
7. **A pod runs an image that was rebuilt under the same tag.** The workload pins a tag, not a digest. Pin the digest in the manifest or let the admission policy rewrite it.
8. **Admission rejects a pod because of a signature mismatch.** The image was signed with a different key, or it was never signed. Check which key the policy trusts, and re-sign from the pipeline.
9. **A scan blocks every build because of one old CVE in a base layer.** The fix exists upstream. Rebuild on the patched base image, and use a time-limited exception only if no fix exists.
10. **The audit log is empty.** The policy file or the log path flag is missing from the API server flags. Check the static pod manifest and the logs of the API server.
11. **The audit log fills the disk.** The level is too high for busy resources, such as watches. Lower the level for those resources, and set the rotation limits.
12. **Secret values appear in the audit log.** A `RequestResponse` rule covers secrets. Change the rule to `Metadata`, and rotate any value that was logged.
13. **A rotated secret still fails in the app.** The app read the old value at start, and no restart happened. Restart the workload after rotation, or have it read the file again.
14. **A secret value appears in a shared log.** The app printed its environment at start. Remove the print, rotate the value, and scrub the log store.
15. **Nobody knows which pods use a secret.** There is no list. Build the list with the command above, and label secrets with their owner.

### Checkpoint questions (4)

<details>
<summary>1. What traffic does a default-deny egress NetworkPolicy break first, and which rule restores it?</summary>

Name lookups break first, because the policy blocks DNS queries on port 53 to CoreDNS. The rule that restores them allows egress over UDP and TCP port 53 to the `kube-dns` pods in the `kube-system` namespace. Test the fix from a debug pod with `dig` before you apply the default deny to the rest of the namespace.
</details>

<details>
<summary>2. Why does an audit policy log Secrets at the `Metadata` level instead of `RequestResponse`?</summary>

At `Metadata`, the audit log records who read or changed a Secret, and when, but not the value. At `RequestResponse`, the audit log would hold the Secret's data. That turns the audit log into one more place where the secret can leak, and every reader of the log could then read the secret.
</details>

<details>
<summary>3. Why pin images by digest, and what does `cosign verify` check?</summary>

A tag such as `trainer:1.4.2` can be pushed again with new bytes, so the same name can mean different code later. A digest is a hash of the exact bytes, so it never changes. `cosign verify` checks that the image's signature was made with the trusted key, over that exact digest. Together, a digest pin and a signature check ensure that the pod runs the bytes that the pipeline built and signed.
</details>

<details>
<summary>4. How do you list every identity that can read Secrets in one namespace?</summary>

Run `kubectl who-can get secrets -n team-a` (the krew plugin), which lists the subjects through RoleBindings and ClusterRoleBindings. To confirm one subject, run `kubectl auth can-i list secrets -n team-a --as=<identity>`. Also check `kubectl get rolebindings,clusterrolebindings -A -o wide` for wildcard roles, because they grant more than their names suggest.
</details>

## 5.24 Observability for troubleshooting

### 1. The metrics pipeline (metrics-server and kubectl top)

#### Basics before you start

In simple words, a metric is a number that changes over time, such as the CPU use of a pod. Metrics are collected by a process that visits each endpoint on a timer. This is called scraping. metrics-server is a small component that collects current CPU and memory use from each kubelet, and makes it available through the API. `kubectl top` reads from it, and so does the Horizontal Pod Autoscaler (HPA).

A tiny example: `kubectl top pod trainer-0` shows the CPU and memory right now. It cannot show yesterday's peak, because metrics-server keeps only a short window. For history, you need Prometheus.

```bash
kubectl top pod -n training --containers
kubectl top node
kubectl get apiservice v1beta1.metrics.k8s.io -o yaml | grep -A4 conditions     # Available should be True
kubectl -n kube-system logs deploy/metrics-server --tail=50
```

The usual failure is "error: Metrics API not available". The APIService condition shows whether the aggregated API is reachable. If the metrics-server pod is up, look for kubelet certificate errors in its logs. metrics-server must trust the kubelet's serving certificate. The `--kubelet-insecure-tls` flag skips that check. It is a lab workaround only, and it should not reach a production cluster.

### 2. Prometheus and kube-state-metrics

#### Basics before you start

In simple words, Prometheus scrapes metrics from many endpoints, stores them as time series, and lets you query them with PromQL. A time series is one metric name with one set of labels, plus a value at each time. A label is a key-value tag, such as `namespace="training"`. kube-state-metrics reads the Kubernetes API and turns the state of each object into metrics, such as pod phase or replica counts. node-exporter exposes the operating system's view of each node. A ServiceMonitor is an object that tells the Prometheus operator which services to scrape.

A tiny example: `kube_pod_status_phase{phase="Pending"}` counts pods that are waiting to be scheduled. It comes from kube-state-metrics, so it still works when the node is down.

| Metric | Source | What it tells you |
|---|---|---|
| `kube_pod_status_phase` | kube-state-metrics | Pods by phase (Pending, Running, Failed, Unknown) |
| `kube_pod_container_status_restarts_total` | kube-state-metrics | Restart count per container |
| `kube_pod_container_status_last_terminated_reason` | kube-state-metrics | Why the last run ended, such as `OOMKilled` |
| `kube_deployment_status_replicas_unavailable` | kube-state-metrics | Replicas that are not yet available in a Deployment |
| `kube_node_status_condition` | kube-state-metrics | Node conditions such as Ready and MemoryPressure |
| `node_filesystem_avail_bytes`, `node_memory_MemAvailable_bytes` | node-exporter | Free disk and memory on the node |
| `apiserver_request_duration_seconds` | API server | Latency of each API verb and resource |
| `etcd_disk_wal_fsync_duration_seconds` | etcd | How long each write to disk takes (slow disks stall etcd) |
| `DCGM_FI_DEV_GPU_UTIL` | DCGM exporter | GPU utilization |

Here are three example queries. The first finds containers that restarted more than three times in the last half hour. The second finds deployments with unavailable replicas. The third gives the 99th percentile API latency, leaving out the long-running watch calls.

```
sum by (namespace, pod) (increase(kube_pod_container_status_restarts_total[30m])) > 3
kube_deployment_status_replicas_unavailable > 0
histogram_quantile(0.99, sum by (le, verb) (rate(apiserver_request_duration_seconds_bucket{verb!~"WATCH|CONNECT"}[5m])))
```

To open the Prometheus web UI from your laptop, use `kubectl -n monitoring port-forward svc/prometheus-operated 9090`. Then open `http://localhost:9090`. Use a port-forward for investigation, and rely on alerts for paging.

### 3. Logging

#### Basics before you start

In simple words, a log is a line of text that a program writes. Containers write their logs to standard output and standard error. The container runtime saves those lines to files on the node, under `/var/log/pods`. The kubelet rotates the files so they do not fill the disk. A log agent runs on each node, reads the files, and ships the lines to a central store such as Loki or Elasticsearch.

A tiny example: `kubectl logs trainer-0` reads the file on the node through the kubelet. If the pod is gone, and the node's file was rotated away before the agent shipped it, the line is lost.

- stdout and stderr. The two streams that a container writes to.
- Rotation. The kubelet keeps the log files at a set size and count.
- Agent. A DaemonSet such as Fluent Bit, Vector or Promtail that reads the files.
- Central store. A system that keeps logs for search, such as Loki or OpenSearch.

Kubelet settings control rotation. `containerLogMaxSize` is 10Mi by default, and `containerLogMaxFiles` is 5 by default. A training job that writes a lot to stdout can rotate its own logs out of the node within minutes. Set the log level to something sensible, and write important events as structured JSON with a job ID, so you can filter them later.

```bash
kubectl logs -l app=trainer -n training --since=30m --prefix --max-log-requests=50
kubectl logs trainer-0 -n training --previous --timestamps
sudo ls -lh /var/log/pods/ | head                          # on the node: the files the kubelet rotates
sudo crictl logs --tail 100 <ctr-id>                       # on the node: the runtime's view
```

### 4. Events

#### Basics before you start

In simple words, an event is a short record that Kubernetes writes about an object. Each event has a reason such as `FailedScheduling`, a message, a type (Normal or Warning), a count, and the time it was first and last seen. Events are the quickest way to see what the control plane did, but they are not a permanent record.

A tiny example: a pod shows `Pending`. The event says `0/12 nodes are available: 12 Insufficient nvidia.com/gpu`. That one line tells you the next command to run.

Events expire. The API server keeps them for one hour by default, set by the `--event-ttl` flag. So capture the events early, during the incident. A cluster-wide event exporter can send them to a store that keeps them longer.

```bash
kubectl get events -A --field-selector type=Warning --sort-by=.lastTimestamp | tail -40
kubectl get events -n training --field-selector involvedObject.kind=Pod,involvedObject.name=trainer-0
kubectl get events -A -o json > events-$(date -u +%FT%H%M).json      # snapshot during the incident
```

### How it fails

In simple words, these are the failures seen most often in this section. Each item gives the symptom, the cause and the first check.

1. **`kubectl top` fails for every pod.** metrics-server is not Available, or the APIService is missing. Check the APIService condition, then the pod logs.
2. **`kubectl top` works, but the HPA never scales.** The HPA reads the same metrics, so check the requests on the pods. The HPA uses the request as its base for percentages.
3. **Numbers differ between `kubectl top` and a dashboard.** The two use different windows and different sources. Compare them over the same time range before you trust either one.
4. **A metric you expect is missing.** No ServiceMonitor selects the service, or its labels do not match. Check the ServiceMonitor selector and the Prometheus targets page.
5. **Prometheus runs out of memory on a large cluster.** Cardinality is too high, usually from a label with unique values such as a pod name in a high-churn job. Drop the label in relabeling.
6. **A dashboard is empty after a Prometheus restart.** The storage volume was not kept, or the retention is too short. Check the persistent volume and the retention setting.
7. **The logs for a crashed pod are gone.** The node rotated the file before the agent shipped it, or the pod was deleted with its node. Increase the agent's buffer, and ship logs to a store with a longer retention.
8. **Lines are missing from the central store.** The agent dropped them because its queue was full, or the store rejected them. Check the agent's own logs and its error counters.
9. **The node disk is full, and the logs stop.** Old images and log files fill the root disk. Set the rotation limits, and alert on disk use before the kubelet raises `DiskPressure`.
10. **The events for last night's failure are gone.** They expired after one hour. Set up an event exporter, and check its store.
11. **The event count is high, but the messages look the same.** A pod is restarting in a loop. Read the `count` and the first and last timestamps, then check the restarts.
12. **A warning is missing from the list.** The event belongs to a different namespace, or it is a Normal event that was filtered out. Remove the filter and search all namespaces.

### Checkpoint questions (4)

<details>
<summary>1. Why does `kubectl top` fail with "Metrics API not available", and where do you look first?</summary>

The `metrics.k8s.io` APIService is not Available, because the metrics-server pod is down, or it cannot scrape the kubelets. Read the APIService `Available` condition first. Then read the metrics-server logs for kubelet certificate or connection errors. The cause is almost always the metrics-server pod or its kubelet trust, not the workload.
</details>

<details>
<summary>2. Which PromQL pattern finds containers that restarted more than three times in the last 30 minutes?</summary>

```
sum by (namespace, pod) (increase(kube_pod_container_status_restarts_total[30m])) > 3
```

`increase` turns a counter into the number of new restarts within the window. The `sum by` keeps the namespace and pod labels, so the result names the pods to check.
</details>

<details>
<summary>3. Why do events disappear, and how do you keep them longer?</summary>

The API server keeps events for one hour by default, controlled by `--event-ttl`. Events are not a permanent record. Capture them during an incident with a snapshot, and run a cluster event exporter that writes them to a store with longer retention.
</details>

<details>
<summary>4. Why does a log agent lose lines when the node disk is full?</summary>

The kubelet rotates and deletes old log files to protect the disk, and a full disk can stop new writes altogether. If the agent is behind when the kubelet rotates a file, the unread lines are lost. Set rotation limits, give the agent a buffer, and alert on disk use before the kubelet reports `DiskPressure`.
</details>

## 5.25 GPU node operations in Kubernetes

### 1. The GPU stack on Kubernetes

#### Basics before you start

In simple words, a GPU is a processor card, and its driver is the software that talks to it. The NVIDIA driver runs as a kernel module on the node. The container toolkit lets a container see the GPU devices. The device plugin tells the kubelet how many GPUs each node has, so the scheduler can place pods that ask for them. The NVIDIA GPU Operator installs and manages all of these pieces as DaemonSets.

A tiny example: a pod asks for `nvidia.com/gpu: 1`. The scheduler looks for a node that advertises that resource. The device plugin hands the pod the device file, and the container toolkit makes the device visible inside the container.

| Component | Job | Where to look first |
|---|---|---|
| Driver | Loads the NVIDIA kernel modules on the host | Driver pod logs, `lsmod`, `dmesg` |
| Container toolkit | Configures containerd so containers can use GPUs | Runtime config, RuntimeClass |
| Device plugin | Advertises `nvidia.com/gpu` on each node | Device plugin logs, node Allocatable |
| GPU feature discovery | Adds node labels such as the GPU model and count | Node labels |
| DCGM exporter | Publishes GPU health and utilization metrics on port 9400 | Exporter logs, Prometheus targets |
| MIG manager | Splits supported GPUs into partitions | MIG manager logs, node labels |
| Validator | Checks the stack in order before the node is marked ready | Validator pod logs |

The device plugin registers itself with the kubelet over a gRPC socket in `/var/lib/kubelet/device-plugins/`. Only the device plugin tells the kubelet about GPUs. If the device plugin is down, a node can have healthy GPUs and still show zero allocatable ones.

```bash
kubectl -n gpu-operator get pods -o wide
kubectl get clusterpolicy -o yaml | head -60                  # operator state (newer releases may use NVIDIADriver resources)
kubectl describe node gpu-node-17 | grep -E 'nvidia.com/gpu|Allocatable' -A2
kubectl -n gpu-operator logs ds/nvidia-device-plugin-daemonset --tail=50
kubectl -n gpu-operator logs ds/nvidia-dcgm-exporter --tail=50
```

GPU nodes often carry a taint, so that only GPU pods land on them. The GPU Operator does not add that taint on its own. The team that runs the pool sets it, for example with `nvidia.com/gpu=present:NoSchedule`. A GPU pod then needs a matching toleration.

```yaml
tolerations:
  - key: nvidia.com/gpu
    operator: Exists
    effect: NoSchedule
resources:
  limits:
    nvidia.com/gpu: 1
```

The GPU must be in `limits`. For extended resources such as GPUs, the GPU count must sit in `limits`. A pod that lists the GPU only under `requests` does not get the device.

### 2. Driver and toolkit failures

#### Basics before you start

In simple words, a driver failure means the host cannot use the GPU at all. A toolkit failure means the host sees the GPU, but a container does not. The two look alike from the outside, so check the host first. If `nvidia-smi` fails on the host, the container cannot succeed, and you fix the driver.

A tiny example: `nvidia-smi` on the host prints the GPU table, but inside the pod it says `command not found`. The host driver is fine. The pod is missing the device files or the library, so you look at the toolkit and the pod request.

Start with the host. Then check the container runtime, then the pod.

```bash
lsmod | grep -E '^nvidia'                                    # is the kernel module loaded?
cat /proc/driver/nvidia/version                              # version of the loaded module
dmesg -T | grep -i nvrm | tail -20                           # driver messages and Xid errors
kubectl -n gpu-operator logs <driver-pod> -c nvidia-driver-ctr --tail=100
sudo nvidia-ctk runtime configure --runtime=containerd --dry-run   # what the toolkit would change in containerd
grep -A5 'nvidia' /etc/containerd/config.toml
systemctl status nvidia-fabricmanager                        # needed on multi-GPU NVLink systems (HGX, NVSwitch)
```

| Symptom | Layer | First check |
|---|---|---|
| `NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver` on the host | Driver not loaded | `lsmod`, `dmesg`, the driver pod logs |
| Host works, but the pod says `No devices were found` | Toolkit or pod request | The pod's `limits`, the RuntimeClass, the containerd config |
| Pod says `Driver/library version mismatch` | Image library versus host module | `/proc/driver/nvidia/version` against the library in the image |
| Multi-GPU jobs fail on NVLink, but single-GPU jobs work | Fabric Manager | `systemctl status nvidia-fabricmanager` |
| Driver fails right after a kernel update | Kernel module built for the old kernel | `dmesg`, DKMS status, the driver pod logs |

Driver upgrades should go through the GPU Operator's upgrade controller, one node at a time, with GPU work drained first. The upgrades section of this chapter describes that state machine.

### 3. XID errors

#### Basics before you start

In simple words, an Xid is a numbered error that the NVIDIA driver writes to the kernel log when a GPU hits a fault. Each Xid number names one kind of fault. Some faults come from the application's code. Others point at the hardware. The number is the first clue, and the rest of the log and the GPU's health data confirm it.

A tiny example: `NVRM: Xid (PCI:0000:3b:00): 79, GPU has fallen off the bus` names the device by its PCI address, and the number 79 names the fault. The fix is a node-level action, not a change to the job.

```bash
sudo dmesg -T | grep -E 'NVRM: Xid' | tail -20
journalctl -k --since "-1h" | grep -i xid
kubectl get node gpu-node-17 -o jsonpath='{.status.conditions}' | jq .
```

The table below lists Xid codes that appear often. It is a summary. Check NVIDIA's Xid documentation for the driver version you run, because meanings and recommended actions change between releases.

| Xid | Usual meaning | Usual class | Typical action |
|---|---|---|---|
| 13 | Graphics engine exception | Often the application | Check the job's code; if it repeats on one GPU, test that GPU |
| 31 | GPU memory page fault | Often the application | Check the job; repeats on the same GPU point to hardware |
| 43 | GPU stopped processing (reset) | Application or hardware | Watch the GPU; reset it during a drain |
| 48 | Double-bit ECC error | Hardware memory | Drain, check row remapping, and RMA if it repeats |
| 63, 64 | ECC page retirement or row remap | Memory wear | Track the count; RMA when remapping fails |
| 74 | NVLink error | Hardware or cable | Drain, then check the fabric and the link |
| 79 | GPU has fallen off the bus | Hardware or PCIe | Drain, cold power cycle, validate, and RMA if it returns |
| 94, 95 | Contained or uncontained ECC error | Memory | Drain and reset; RMA if it repeats |

Triage is about patterns. One Xid 13 after a job crash is often the code. The same Xid 79 or 48 on the same GPU index, after a reboot, is hardware. Feed the counts into DCGM metrics, and alert on the repeat, not on the first event.

### 4. Draining a GPU node and GPU pool taints

#### Basics before you start

In simple words, a GPU pool is a group of nodes that share a GPU type. A taint keeps ordinary pods away from the pool. Draining moves the running work to other nodes before maintenance, and a cordon stops new work from arriving. Returning a node means you run the checks, remove the fault marks, and uncordon it.

A tiny example: a node shows Xid 79. You add a fault taint, so no new pod lands on it. You drain it, repair it, validate it, remove the fault taint, and uncordon it. At each step, the old pods are safe, and the new ones go to healthy nodes.

The sequence for a GPU node is the same as the general drain in the day-two section, with three GPU steps added. Checkpoint the training jobs before the drain. Mark the node with a fault taint, so the state survives a restart of the cordon controller. Run the validation gates before you return the node.

```bash
kubectl taint nodes gpu-node-17 nvidia.com/gpu-fault=Xid79:NoSchedule
kubectl cordon gpu-node-17
kubectl drain gpu-node-17 --ignore-daemonsets --delete-emptydir-data --timeout=30m
# maintenance: cold power cycle, firmware, driver, hardware swap
# validation: dcgmi diag -r 3, then an NCCL all-reduce across the node
kubectl taint nodes gpu-node-17 nvidia.com/gpu-fault-     # remove the fault taint after validation
kubectl uncordon gpu-node-17
```

Do not return a node to the pool because it looks healthy. A node that passes a quick check can still fail under a multi-GPU job. Use the full gate, and keep the node out of the pool until the gate passes. If the same fault returns, quarantine the node and open a repair ticket with the serial number.

### How it fails

In simple words, these are the failures seen most often in this section. Each item gives the symptom, the cause and the first check.

1. **A node has healthy GPUs, but the allocatable count is zero.** The device plugin is down, or it cannot reach the kubelet socket. Check the device plugin pod logs and restart it.
2. **A GPU pod is Pending and the node has free GPUs.** The pod lacks the toleration for the GPU taint, or it asks for the GPU in `requests` only. Fix the manifest.
3. **After an operator upgrade, the labels are missing.** The feature discovery pod did not finish on the node. Check the pods in the operator namespace and their restart counts.
4. **The driver pod crash-loops after a kernel update.** The module does not match the new kernel. Check the kernel version against the driver build, and roll the node back to the old kernel or rebuild the module.
5. **The pod sees a different CUDA version from the host.** The image bundles a library that shadows the host's copy. Remove the shadowing library path, and use the driver the host provides.
6. **Fabric Manager is stopped after a reboot.** It was not enabled as a service. Enable and start it, then rerun the NVLink bandwidth check before you return the node to the pool.
7. **Every job on one node fails with Xid 79.** The GPU dropped off the bus. Drain the node, collect the forensics, and do a cold power cycle before you validate.
8. **A job fails with Xid 13 and nothing else.** The application probably caused it. Re-run the job on a different node. If it fails there too, the code is at fault.
9. **The Xid counts grow slowly over weeks.** The memory is wearing out, and the errors will become fatal. Track the rate, and schedule the repair before a job is hit.
10. **A drained node takes new pods again after the repair.** The uncordon ran before the validation, or the fault taint was never added. Add the taint before the drain, and remove it only after validation.
11. **The drain stops at one job's checkpoint.** The checkpoint has not finished, so the pod is still running. Wait for the checkpoint, or check the job's checkpoint signal.
12. **A returned node fails its first job.** The validation covered one GPU, but the job uses all of them with NVLink. Run the NCCL all-reduce across every GPU on the node.

### Checkpoint questions (4)

<details>
<summary>1. What does the device plugin do, and why does a pod with no GPU limit see no GPU?</summary>

The device plugin advertises `nvidia.com/gpu` to the kubelet, so the scheduler knows how many GPUs a node has. It also hands the device files to the container that the scheduler placed. A pod with no GPU limit is never given the device by the kubelet, so the runtime injects no `/dev/nvidia*` files and no `nvidia-smi`.
</details>

<details>
<summary>2. What is the difference between a host `nvidia-smi` failure and a pod-only "No devices were found"?</summary>

A host failure means the driver is not loaded or cannot talk to the GPU, so no container can use it. Fix the driver first. A pod-only failure means the host works, but the container does not receive the device. Check the pod's GPU limit, the RuntimeClass and the containerd toolkit configuration.
</details>

<details>
<summary>3. Which Xid codes point to hardware, and what do you do when one appears?</summary>

Xid 79 (fell off the bus), 48 (double-bit ECC), 74 (NVLink) and repeated 63 or 64 (row remapping) usually point to hardware or the cable. Drain the node, collect the forensics with `nvidia-bug-report`, do a cold power cycle, validate the GPU, and open an RMA if the fault returns. Xid 13 and 31 often come from the application, so re-run the job on another node before you blame the hardware.
</details>

<details>
<summary>4. Walk through draining and returning a GPU node that has a repeated Xid 79.</summary>

1. Add a fault taint such as `nvidia.com/gpu-fault=Xid79:NoSchedule`, so no new pod lands on the node.
2. Cordon the node, and checkpoint and drain its training pods.
3. Collect the forensics, then do a cold power cycle through the BMC.
4. Run `dcgmi diag -r 3` and an NCCL all-reduce across every GPU on the node.
5. Remove the fault taint and uncordon the node only if the gate passes. If the fault returns, quarantine the node and open a repair ticket with the serial number.
</details>

### Console troubleshooting practice

In simple words, each case gives you a situation, the checks in order, what the output means and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, collect evidence, then fix the smallest thing you can. Finally, check that the symptom is gone.

These six cases use the commands and ideas from this chapter. Read each output, and decide what the next command should be. Cases 1 and 2 cover pods and nodes. Case 3 covers access. Case 4 covers GPUs. Case 5 covers rollouts. Case 6 is a full triage for a slow cluster.

#### Case 1: Pod stuck Terminating after its node lost storage

Situation: the pod `trainer-3` in namespace `training` has shown `Terminating` for 30 minutes. Its node, `gpu-node-09`, lost the connection to the NFS server an hour ago. The pod's job was already stopped by the user.

What you check first:

1. `kubectl get pod trainer-3 -n training -o wide` to see the node and the state.
2. `kubectl get pod trainer-3 -n training -o jsonpath='{.metadata.deletionTimestamp}{"\n"}{.metadata.finalizers}{"\n"}'` to see whether a finalizer holds the pod.
3. `kubectl get node gpu-node-09` to see whether the node is Ready, NotReady or Unknown.
4. On the node, `crictl ps -a | grep trainer-3` to see whether the container still runs.
5. On the node, `ps -eo pid,stat,wchan:30,cmd | awk '$2 ~ /D/'` to find processes stuck in uninterruptible I/O.
6. On the node, `journalctl -u kubelet --since "-1h" | grep -i unmount | tail -20` to see the unmount errors.

What the output tells you: a `deletionTimestamp` with no finalizers, and a Ready node, means the kubelet is still working on the cleanup. The unmount errors then name the volume. A `D` state process with the NFS wait channel in `wchan` means the kernel is waiting on the NFS server, and no signal will end it until the storage returns. A NotReady node with no `crictl` entry means the container is already gone, and the kubelet cannot confirm it.

The fix: restore the NFS path first, because the stuck process will then finish. If the storage cannot return soon, use `umount -l` on the stale mount, and the process may then exit. If the node is gone for good, make sure the node cannot write to the storage, and then mark it out of service with `kubectl taint nodes gpu-node-09 node.kubernetes.io/out-of-service=nodeshutdown:NoExecute`. That lets the volume detach. Use `kubectl delete pod trainer-3 -n training --force --grace-period=0` only after you confirm that nothing can still write to the RWO volume. Record the timeline.

#### Case 2: Node NotReady

Situation: `gpu-node-09` has been NotReady for 12 minutes. The other nodes in the pool are healthy, and the jobs on `gpu-node-09` have stopped reporting.

What you check first:

1. `kubectl describe node gpu-node-09 | sed -n '/Conditions/,/Addresses/p'` to read the conditions and their messages.
2. `kubectl get pods -A -o wide --field-selector spec.nodeName=gpu-node-09` to see what is on the node.
3. On the node, `systemctl status kubelet containerd` to see whether both services run.
4. On the node, `journalctl -u kubelet -n 200 --no-pager` to read the last errors.
5. On the node, `df -h /var/lib/kubelet /var/lib/containerd` and `free -h` to check disk and memory.
6. On the node, `chronyc tracking` and `openssl x509 -in /var/lib/kubelet/pki/kubelet-client-current.pem -noout -dates` to check the clock and the kubelet certificate.

What the output tells you: a message `PLEG is not healthy` points at a runtime that is slow or hung. A message `container runtime network not ready: NetworkReady=false` points at the CNI. `DiskPressure: True` means the root or the image disk is full. An `x509` error in the kubelet log, or a certificate date in the past, means the kubelet certificate expired. A clock that is far off means time skew. A kubelet that is stopped, with a crash message, points to a bad config change.

The fix: restart the runtime if it hangs, after you save its logs. Free disk space by removing old images and logs, if the disk is full. Renew the kubelet certificate if it expired, and check that `rotateCertificates` is set. Fix the clock with chrony. When the node is safe to keep, wait for it to return to Ready. If it needs repair, drain it as the day-two section describes, and uncordon it only after validation.

#### Case 3: kubectl cannot connect to the cluster

Situation: an engineer runs `kubectl get pods -n training` and gets an error. The same command worked yesterday, and a teammate reports that it works for them.

What you check first:

1. `kubectl config current-context` and `kubectl config view --minify` to confirm the context and the server address.
2. `kubectl cluster-info` to see whether the client can reach the server at all.
3. `kubectl get --raw /readyz` to see whether the API server answers.
4. `openssl s_client -connect <api-host>:6443 </dev/null 2>/dev/null | openssl x509 -noout -subject -dates` to read the server certificate's dates.
5. `kubectl auth whoami` once the connection works, to confirm the identity.

What the output tells you: if the current context points at another cluster, the fix is the context, not the server. An error `x509: certificate has expired or is not yet valid` means either the server certificate or the client certificate expired. The `openssl` dates show which one. A `connection refused` or an `i/o timeout` means the API server, the load balancer or the network path is down. An `Unauthorized` error with a valid connection means the login or token is expired.

The fix: for a wrong context, run `kubectl config use-context <name>`. For an expired server certificate, run `sudo kubeadm certs renew all` on each control-plane node, restart the static pods, and copy the new `admin.conf` to your kubeconfig. For an expired client login, log in again through the identity provider. For a network problem, check the load balancer and the path from your machine. Do not disable TLS verification to get past the error.

#### Case 4: GPU pod does not see the GPU

Situation: a new training pod `trainer-7` in namespace `training` stays Pending. A second pod on a node that already has GPUs runs, but it prints `No devices were found` when someone runs `nvidia-smi` inside it.

What you check first:

1. `kubectl describe pod trainer-7 -n training` and read the `FailedScheduling` message.
2. `kubectl get pod trainer-7 -n training -o jsonpath='{.spec.containers[0].resources}{"\n"}'` to check that the GPU is in `limits`.
3. `kubectl describe node gpu-node-17 | grep -A6 Allocatable` to see the GPUs the node advertises.
4. `kubectl -n gpu-operator get pods -o wide` to check the device plugin and driver pods on that node.
5. `kubectl -n gpu-operator logs ds/nvidia-device-plugin-daemonset --tail=50` to read the device plugin's errors.
6. On the node, `nvidia-smi` and `lsmod | grep nvidia` to confirm that the host sees the GPUs.

What the output tells you: a message `0/12 nodes are available: 12 Insufficient nvidia.com/gpu` means no node has a free GPU. Check the allocatable count, and the GPUs that other pods hold. An Allocatable of zero on a node with working GPUs means the device plugin is not running. A host `nvidia-smi` that works, with the pod still seeing no devices, means the pod lacks the GPU limit, or the container toolkit is not set up for the runtime. A host `nvidia-smi` that fails means the driver is the problem.

The fix: add the GPU to `limits`, and add the toleration for the GPU taint if the node has one. Restart the device plugin pod on the node if it is stuck. If the driver fails on the host, fix the driver first, using the driver section of this chapter. Once the node advertises the GPU again, the Pending pod schedules by itself. Re-run the pod after the fix to confirm that it sees the device.

#### Case 5: Deployment rollout stuck

Situation: a team pushes a new image to the Deployment `trainer-api` in namespace `serving`. `kubectl rollout status` has been waiting for 20 minutes. Two of the three old pods are still running, and the new pods do not become Ready.

What you check first:

1. `kubectl rollout status deploy/trainer-api -n serving --timeout=120s` to see the progress message.
2. `kubectl get rs -n serving -l app=trainer-api` to see the old and new ReplicaSets and their counts.
3. `kubectl get pods -n serving -l app=trainer-api -o wide` to see the state of each new pod.
4. `kubectl describe deploy trainer-api -n serving` and read the Conditions and the events.
5. `kubectl describe pod <new-pod> -n serving` to read the reason the new pod is not Ready.
6. `kubectl get pdb -n serving` to check whether a budget limits the rollout.

What the output tells you: the Conditions show `Progressing` with reason `ProgressDeadlineExceeded` once the deadline passes (600 seconds by default). A new pod in `Pending` with `FailedScheduling` means it has no room, or the GPU request is wrong. A new pod in `Running` with `Readiness probe failed` means the app is not yet ready, or the probe path is wrong. A new pod in `ImagePullBackOff` means the image reference is wrong. A PDB with zero allowed disruptions can stop old pods from leaving.

The fix: if the new version is broken, undo the rollout with `kubectl rollout undo deploy/trainer-api -n serving`, and confirm with `kubectl rollout status`. Then fix the cause on a branch. If the new pods are Pending, add capacity or fix the request. If the probe fails, check the app's readiness path, and the time it needs to start. If the PDB blocks old pods from leaving, adjust the budget for the window, and then run the rollout again.

#### Case 6: The cluster is slow (step-by-step triage)

Situation: every team reports that `kubectl` takes 10 to 30 seconds, and jobs take minutes to start. Nobody has a single failing pod. The alert says that API latency is high.

Work through these steps in order. Stop as soon as one step gives you a clear cause, and then confirm it.

1. Set the scope. Run `kubectl get --raw /readyz?verbose` and `kubectl get nodes`. If the API server reports a failing check, or many nodes are NotReady, you have a control-plane or node-level problem. If both answer quickly, the slowness is in one layer, so continue.
2. Check the API latency by verb and resource. Query `histogram_quantile(0.99, sum by (le, verb, resource) (rate(apiserver_request_duration_seconds_bucket{verb!~"WATCH|CONNECT"}[5m])))` in Prometheus. A slow `LIST` on one resource points to a large resource or a noisy client. A slow `POST` or `PUT` on every resource points to etcd or the webhooks.
3. Check etcd. Run `etcdctl $EP endpoint status -w table` and `etcdctl $EP endpoint health --cluster`. Then check `etcd_disk_wal_fsync_duration_seconds` and `etcd_mvcc_db_total_size_in_bytes`. A p99 fsync above 10 ms, or a database near its quota, explains slow writes. Fix the disk, compact and defragment, or find the churn.
4. Check API priority and fairness. Run `kubectl get --raw /metrics | grep apiserver_flowcontrol_rejected_requests_total` and look at the rejects by priority level. Rejects for one level point at the clients in that level.
5. Check the webhooks. Query `apiserver_admission_webhook_admission_duration_seconds` by webhook name. A webhook with a slow p99 slows every write that matches it. Check its endpoints, its replicas and its timeout.
6. Find the noisy client. Read the audit log for the top users by request count, for example with `jq -r '.user.username' audit.log | sort | uniq -c | sort -rn | head`. A controller in a crash loop, or a script that lists everything every second, shows up here.
7. Check the controllers. Query `workqueue_depth` and `workqueue_adds_total` for the controller manager and the scheduler. A deep queue means the controller is behind. Check its logs for repeated errors.
8. Check the nodes. Run `kubectl top nodes` and look at the pressure conditions. Then check the node's disk I/O with `iostat -x 1 3` on a suspect control-plane node, and the pressure stall file in `/proc/pressure/io`.
9. Check the recent changes. Look at the GitOps commits, Helm upgrades, webhook or policy changes, and CRD upgrades from the last few hours. If one of them lines up with the slowness, roll it back, and watch the latency fall.

What the output tells you: the first step that shows an abnormal value names the layer. Latency that is high for every verb and every resource points at etcd or the disk under it. Latency that is high for one verb on one resource points at that resource, or at its webhook. Rejections in one flow control level point at one client. A deep work queue points at one controller. A recent change that lines up with the start of the slowdown is the most likely cause.

The fix: take the fix that matches the layer. Repair or move etcd to faster storage, defragment it, and compact its history. Fix or scale the webhook, or move it out of the write path with a timeout and a `failurePolicy` that suits it. Throttle or repair the noisy client, and set a flow control rule for it. Roll back the recent change if it lines up. After the fix, watch the 99th percentile latency for at least 30 minutes, and record the timeline, the evidence and the fix in the incident log.
