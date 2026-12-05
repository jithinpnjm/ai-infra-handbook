---
id: "ph-k8s-06"
title: "Cluster operations, upgrades, certificates and troubleshooting"
sidebar_label: "6. Operations and troubleshooting"
sidebar_position: 6
description: "Node lifecycle and draining, upgrades and etcd backup, certificates and admission, and troubleshooting Kubernetes from the node."
---

# Cluster operations, upgrades, certificates and troubleshooting

## 5.19 Cluster deployment models and day-2 operations

### 3. Node lifecycle

![Kubernetes node lifecycle: join, cordon, drain, PDBs, replace](/img/linux-prelims/k8s-node-lifecycle.jpg)

*Figure: Node lifecycle from join to replacement, with safe drain commands and PDB guardrails.*

The diagram shows every state a node moves through, from creation to decommissioning. A node moves forward from a bare machine to a Ready node that takes work; it can leave the path for maintenance or repair but must come back through validation before taking work again. A node that fails its checks is routed to repair/quarantine and never reaches the state where a job can land on it.

#### Joining nodes safely

1. Build the node from a **golden image** or configuration-managed baseline (4.17): kernel, NVIDIA driver, container toolkit, OFED, sysctls, kubelet config and node-level agents, so no two nodes drift apart from first boot.
2. Join with a **bootstrap taint** (e.g. `node.example.com/validating=true:NoSchedule`) so nothing lands yet, then add labels for pool, rack, NVLink domain, GPU model, firmware versions and owner.
3. Run **health gates** with a Job, DaemonSet or external tooling: `dcgmi diag`, an NCCL all-reduce on the node and across its rack, `ib_write_bw` between peers, disk and network checks (4.17, Part 17). Remove the taint only when every gate passes; an operator can do this automatically (5.32).
4. Record asset tag, serial number and BMC address in labels, annotations or an inventory such as NetBox (Part 7).
5. Prefer **immutable nodes**: replace rather than patch in place (re-image through BMC or PXE, or recreate the VM); in-place changes drift.

#### Draining and maintenance

Order: cordon (no new pods), drain (evict existing pods), check what remains, do the work, uncordon after validation. Skipping the cordon lets the scheduler place new pods while you drain.

```bash
kubectl cordon gpu-node-17                          # stop new pods
kubectl drain gpu-node-17 --ignore-daemonsets --delete-emptydir-data --grace-period=600 --timeout=30m --pod-selector='!batch-critical'   # evict respecting PDBs
kubectl get pods -A -o wide --field-selector spec.nodeName=gpu-node-17      # what's left
# ... maintenance (OS update, driver update, hardware swap) ...
kubectl uncordon gpu-node-17                        # after validation
```

The drain uses the Eviction API, so it respects PDBs (PodDisruptionBudgets: how many replicas may be down at once) and blocks when a budget forbids eviction; it honours `terminationGracePeriodSeconds`, skips DaemonSet pods with the flag, refuses unmanaged pods without `--force`, and refuses pods with local storage without `--delete-emptydir-data`. Each refusal prevents silently deleting data or a workload nobody will restart.

Training jobs need more care than web workloads: a web pod is replaced in a second, but a training job may have run for days. First ask the job to checkpoint (a signal or annotation), drain only after the checkpoint completes, and let the operator restart the job elsewhere from the checkpoint; the job loses only work since its last checkpoint, so checkpoint frequency is a business decision as well as a technical one. Sequence drains by rack or failure domain, keep capacity headroom, and never drain more than N% of a pool at once. Node maintenance operators, cluster-autoscaler hooks or CAPI rolling updates can automate this. For evictions that follow toleration seconds, use `NoExecute` taint-based maintenance (`node.example.com/maintenance:NoExecute`).

Drains fail predictably: a PDB blocks (adjust the budget or scale up first), pods with finalizers hang, `Terminating` pods stick on unmount (5.8), StatefulSet pods need volumes detached (5.17), long checkpoints exceed timeouts, DaemonSet-only nodes still need attention. For a stuck drain, read the output (it names the blocker), classify it (PDB, finalizer, stuck volume, bare pod), fix the cause and re-run. Don't add `--force` or delete the pod by hand before knowing why: it may hold a lock or a checkpoint you need.

#### Replacing and decommissioning

A GPU falling off the bus, Xid 79, ECC errors, NVLink down, an IB link flap, or an SSD failure means the node should be **automatically cordoned and drained**, labelled with the fault and routed to repair (5.32, Part 17); automate because a person may be asleep.

To decommission: drain, power off or remove from the cloud, `kubectl delete node`, then clean up PV attachments and remove the node from monitoring, inventory and DNS (and BCM or Slurm if shared). Re-provision from images rather than reusing disks holding old kubelet state.

### 6. Observability, SLOs and on-call

#### What to monitor (minimum viable)

| Layer | Signals |
|---|---|
| Control plane | API availability/latency/error rate, etcd health (fsync, DB size, leader changes), scheduler pending pods and latency, controller queue depth, admission webhook latency |
| Nodes | Ready status, pressure conditions, kubelet/containerd health, PLEG, disk/inode/PID usage, CPU/memory, network errors, kernel logs (Xid, ECC, OOM), time sync |
| GPUs | DCGM metrics (utilisation, memory, power, temperature, clocks, throttle reasons, ECC, XID, NVLink errors, PCIe replay), health check results, per-pod attribution |
| Network | CNI health, DNS latency/errors, conntrack, IB/RoCE link state, congestion (PFC/ECN) counters (Part 12) |
| Storage | PVC usage, CSI errors, attach/mount latency, filesystem throughput/latency (Part 13) |
| Workloads | Job success/failure/restart rates, time in queue, startup latency, checkpoint age, training throughput (tokens/s), inference latency/error/SLO burn |
| Platform | Pending reasons, quota usage, GitOps sync status, certificate expiry, backup success, upgrade progress |

When debugging read it bottom-up: platform signals say whether a change went wrong, workload signals what users feel, lower layers where the fault sits. For "training jobs are not starting": check platform (a change in the last hour?), then workload (stalled queue, or jobs starting and failing?), then GPU and node rows (anywhere to run?), then control plane (a slow API server stops everything before any pod is created).

The usual stack: Prometheus (kube-prometheus-stack) with Alertmanager and Grafana; Loki or Elastic for logs; OpenTelemetry for traces; DCGM exporter, node problem detector, kube-state-metrics and blackbox probes; Thanos, Mimir or VictoriaMetrics for long-term storage (5.24, Part 17).

#### SLOs

An SLO is a target for something a user feels: *job start latency* (p95 admission to running), *inference availability and latency*, *platform API availability*, *node repair time*, *checkpoint success*, *GPU health fraction*, each with an error budget (the failure the target still allows). A data scientist cares that the job sat in the queue for an hour, not that one GPU is hot; node and GPU signals are evidence when an SLO is at risk.

Page only for symptoms threatening an SLO (API down, many nodes NotReady, stalled queue, inference SLO burn); everything else is a ticket. One failed fan is a ticket; a stalled queue for every team is a page.

#### Runbooks (examples to write and test)

A runbook is a checklist for someone tired and under pressure: each step names one command or check, what a good result looks like and what to do if bad. Starting set:

1. NotReady node or GPU off the bus: cordon, collect `nvidia-bug-report`, `dmesg` and a DCGM diag, drain, reboot or reset, escalate to hardware if it persists.
2. High API server latency: check APF, etcd fsync, noisy clients and webhooks (5.5).
3. etcd quorum loss or restore: 5.20.
4. Pending GPU pods: the pending-reason decision tree (5.18).
5. Stuck or hung training job: collective timeouts, NCCL debug output, node health, rank isolation (Part 14).
6. DNS failure, CNI IPAM exhaustion, certificate expiry, image registry outage: 5.11, 5.13, 5.21, 5.1.
7. Failed rolling upgrade: roll back per 5.20.
8. Security incident: isolation procedures for a compromised pod or credential (Part 18).

#### Change management

Classify changes as standard (pre-approved, done many times, low risk), normal (reviewed first) or emergency (skips the wait, written up afterwards). Use progressive delivery (canary clusters or pools), freeze changes around key training runs, keep a visible change calendar, announce drains in advance, and feed post-incident reviews into automation and alert tuning.

### 10. Common mistakes

- Self-managed Kubernetes without staff for upgrades, etcd, certificates and patching; or managed when you need features the provider doesn't expose.
- One giant cluster with no isolation, or dozens of tiny clusters with no fleet management.
- Patching nodes in place and letting them drift; sending workloads to nodes that haven't passed a validation gate.
- Draining everything at once, with no PDBs or checkpoint coordination.
- Upgrading Kubernetes without checking driver, CNI and operator compatibility.
- No capacity model: shortages found from user complaints, idle GPUs unmeasured.
- Alert fatigue from node-level noise while missing user-facing SLO alerts.
- No tested runbooks, relying on tribal knowledge.
- Treating the management cluster casually, with no backups of its GitOps or CAPI state.
- Ignoring hardware reality: no spare nodes, no automated repair workflow.

### 11. Interview angles

A strong answer names the trade-off first, gives reasoning, then says what you would measure to check the decision.

- Managed or self-managed Kubernetes for a GPU training platform: how do you decide?
- One cluster or many? How do you decide where the cluster boundaries go?
- Walk me through safely maintaining 500 GPU nodes, covering patching, drains and validation.
- How do you manage capacity and prevent idle GPU waste?
- How do you keep add-ons and the GPU stack consistent across clusters?
- What do you monitor in a GPU Kubernetes platform, and what do you page on?
- What is Cluster API, and when is it useful?
- How do you handle a node with a failing GPU automatically?

### Summary

Look at managed services and existing installers before building anything, and keep automation the guiding principle. Work through the architecture and topology questions (especially uncommon requirements), map infrastructure dependencies into your deployment process, decide how to manage the machines under your clusters and understand the containerized control-plane components. Build consistent patterns for installing add-ons, version your platform, and set up day-2 management and upgrade paths before production workloads arrive.

### Checkpoint questions (20)

<details>
<summary>1. At what worker-node counts should you move from colocated (stacked) `etcd` to dedicated `etcd` machines, and why shouldn't you put a load balancer between `kube-apiserver` and `etcd`? (*Production Kubernetes* ch. 2)</summary>

- **Up to 50 worker nodes:** stacked `etcd` on control-plane nodes is generally enough.
- **Over 50:** strongly consider dedicated hosts so `kube-apiserver` and `kube-controller-manager` bursts cannot starve `etcd`.
- **Over 200:** plan a dedicated 3- or 5-node `etcd` cluster with dedicated local NVMe from day 1.
- **No LB:** the `etcd` Go client embedded in `kube-apiserver` knows cluster topology and Raft leadership. Give it all member URLs (`--etcd-servers=https://etcd1:2379,https://etcd2:2379,https://etcd3:2379`); it keeps health-checked gRPC streams to every member, routes writes to the leader and fails over at once. A TCP load balancer adds latency and a single point of failure.
</details>

<details>
<summary>2. What is the "Characteristic-Based" vs "Role-Based" node pool difference, and what are the CPU:Memory ratios of `C5`, `M5`, `R5`?</summary>

- **Characteristic-based:** nodes grouped by hardware profile so workloads with specific ratios or accelerators bin-pack without stranding resources: compute-optimized `C5` **1 vCPU : 2 GiB**, general-purpose `M5` **1 : 4 GiB**, memory-optimized `R5` **1 : 8 GiB**, GPU-accelerated (`P4d`/`P5`, `A3`, `HGX`) 8 GPUs plus high-bandwidth RDMA NICs.
- **Role-based:** a pool dedicated to one operational tier via taints and `nodeSelector`s, isolating blast radius and noisy neighbors: a `system` pool (CoreDNS, monitoring, operators), a dedicated `ingress`/`edge` pool.
</details>

<details>
<summary>3. Compare "One Large Shared Cluster" vs "Cluster-per-Workload-Class" for a 1,000-GPU AI platform.</summary>

- **One shared cluster:** maximizes GPU pooling and borrowing (inference bursts into training GPUs by day, batch training uses them overnight via Kueue cohorts) and has one control plane to upgrade; but a bad CRD, webhook or control-plane upgrade hits training and live inference together.
- **Per-workload-class** (production inference cluster plus a large shared training cluster): inference gets its own SLOs, security boundaries and `KubeletConfiguration` (`single-numa-node`, strict `PDB`s) while training uses `best-effort` and gang scheduling, so a 2,000-pod training burst never hurts inference tail latency.
</details>

<details>
<summary>4. Why must a new or repaired GPU node join with a `validating` taint, and what five checks must pass before it is removed?</summary>

An untainted node lets `kube-scheduler` place production training Pods on it within milliseconds of `Ready=True`, possibly before the GPU device plugin initializes or with a degraded PCIe link, bad IB cable or missing NVMe mount; jobs crash immediately (a "blackhole node"). A validation Job tolerating `validating=true` runs five gates, and a controller removes the taint only when all pass:
1. GPU presence and driver/Fabric Manager health (`nvidia-smi` plus `dcgmi diag -r 2/3`).
2. Intra-node NVLink bandwidth (`nccl-tests` `all_reduce_perf` across all 8 GPUs).
3. Inter-node RDMA/IB link speed (`ib_write_bw` or `all_reduce_perf` against a reference peer).
4. End-to-end jumbo MTU (`ping -M do -s 8868`).
5. Shared storage mount and local NVMe `fio` IOPS and throughput.
</details>

<details>
<summary>5. What is the difference between `kubectl cordon` and `kubectl drain`, and which flags are typical?</summary>

- **`cordon`:** sets `node.spec.unschedulable = true` (taint `node.kubernetes.io/unschedulable:NoSchedule`); existing Pods keep running, only new Pods are kept off.
- **`drain`:** cordons first, then calls the Eviction API (`POST /api/v1/namespaces/.../pods/<name>/eviction`) on every Pod, respecting `PodDisruptionBudget`s and `terminationGracePeriodSeconds`.
- **Typical:** `kubectl drain <node> --ignore-daemonsets --delete-emptydir-data --grace-period=600 --timeout=30m`. `--ignore-daemonsets` skips node agents (CNI, CSI, device plugins) that would be rescheduled straight back; `--delete-emptydir-data` confirms scratch data is lost.
</details>

<details>
<summary>6. What four conditions make `kubectl drain` fail or hang, and how do you handle each?</summary>

1. **PDB with `disruptionsAllowed == 0`** (`minAvailable` equals current Ready replicas, or replacements stuck `Pending` for lack of capacity): add capacity or fix the strict PDB.
2. **DaemonSet or `emptyDir` Pods** when `--ignore-daemonsets` / `--delete-emptydir-data` were omitted.
3. **Bare Pods with no controller:** `drain` refuses (nothing recreates them); add `--force` or put them under a controller.
4. **Pods stuck `Terminating`** from hung NFS/Lustre I/O (`D` state) or unfulfilled finalizers.
</details>

<details>
<summary>7. How should a platform drain a GPU node running a multi-day distributed training job?</summary>

1. **Cordon immediately** so no new jobs land.
2. **Trigger an on-demand checkpoint:** send the framework's checkpoint signal (e.g. `SIGUSR1`) or `SIGTERM` with `terminationGracePeriodSeconds: 600`, or a Kueue/JobSet drain annotation, so every rank writes a consistent checkpoint to shared storage.
3. **Evict and drain after the checkpoint completes;** Kueue, `JobSet` or `PyTorchJob` reschedules onto a healthy spare from the latest checkpoint.
</details>

<details>
<summary>8. What is the difference between "GPU Allocation Efficiency" and "GPU Utilization Efficiency", and what does a large gap mean?</summary>

- **Allocation:** `sum(Pod GPU Requests) / sum(Node Allocatable GPUs)`: GPUs reserved by scheduled Pods.
- **Utilization:** `Active GPU Compute Duty Cycle (DCGM_FI_DEV_GPU_UTIL / SM_ACTIVE) / sum(Node Allocatable GPUs)`: GPUs actually executing CUDA kernels.
- **Gap** (e.g. 95% allocated vs 18% utilized): GPUs held by idle Jupyter notebooks, `sleep infinity` debug pods, CPU-bottlenecked data loaders or hung NCCL jobs. Fix with idle-notebook culling, TTLs and per-team utilization showback.
</details>

<details>
<summary>9. Why prefer "Immutable Node Replacement" over in-place `apt-get upgrade`/SSH patching on a 500-node GPU cluster?</summary>

In-place upgrades across 500 nodes drift: DKMS builds fail on 3 nodes, `nvidia-fabricmanager` versions mismatch, configs are left behind, restarts only partly finish, leaving "snowflake" nodes where training fails mysteriously whenever a job lands on node #147.

Build a versioned, tested **golden OS image** with Packer and Ansible (4.17) containing the matched kernel, NVIDIA driver, OFED, `containerd` and `kubelet`, roll it out through CAPI `MachineDeployment` or PXE re-imaging, and pass each node through the `Validating` taint gate, so every node in a pool is byte-for-byte identical.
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

They depend on each other: a kernel upgrade untested against the NVIDIA driver and MOFED DKMS matrix can break `nvidia-peermem.ko` (GPUDirect RDMA); Kubernetes beyond what your CNI or GPU Operator supports can break CRD API versions.
</details>

<details>
<summary>11. What is `Cluster API` (`CAPI`), and what are its core Custom Resources?</summary>

A Kubernetes subproject that uses declarative CRDs and operators in a **management cluster** to provision, upgrade, scale and heal **workload clusters** across cloud and bare-metal providers.
- **`Cluster`:** top-level definition (network CIDRs, control-plane endpoint, infrastructure reference).
- **`KubeadmControlPlane` (`KCP`):** lifecycle, certificates and rolling upgrades of control-plane nodes.
- **`MachineDeployment` to `MachineSet` to `Machine`:** like `Deployment` to `ReplicaSet` to `Pod` but for nodes; updating the OS image or Kubernetes version triggers rolling replacement governed by `maxSurge`/`maxUnavailable`.
- **`Metal3MachineTemplate`/`AWSMachineTemplate`/`GCPMachineTemplate`:** provider-specific spec; Metal3 uses **Ironic** over IPMI/Redfish to PXE-boot and image bare-metal GPU servers.
</details>

<details>
<summary>12. How does a Cluster API `MachineHealthCheck` automate dead-node replacement?</summary>

It watches `Node` conditions (`Ready: Unknown`/`False`, or Node Problem Detector conditions like `GPUXidFatal: True`). If a node stays unhealthy past `timeout` (e.g. `5m`), the check marks the CAPI `Machine` for remediation: the node is drained, the infrastructure provider (cloud API, or Metal3 via Ironic BMC) terminates or re-images it, and a replacement is provisioned. Always set **`maxUnhealthy`** (e.g. `"10%"` or `2`); without it a network partition or power blip could trigger mass deletion of the cluster.
</details>

<details>
<summary>13. What is the "Self-Contained (Pivoted) Cluster API" pattern (`clusterctl move`), and why does it help with `Cluster Autoscaler`?</summary>

If a workload cluster's `Cluster` and `MachineDeployment` objects live only on an external management cluster, any outage there breaks autoscaling on every workload cluster and requires cross-cluster admin credentials. `clusterctl move` **pivots** the workload cluster's own CAPI controllers and CRs into itself after bootstrap, making each cluster self-contained and autonomous for autoscaling and node healing.
</details>

<details>
<summary>14. What are `Sonobuoy` and `kube-bench`, and when do you run them?</summary>

- **`Sonobuoy`:** a CNCF conformance runner that runs the Kubernetes e2e conformance tests in your cluster to verify it (including CNI, CSI, DNS) behaves like upstream. Run after the initial build and after every minor Kubernetes or CNI upgrade in staging.
- **`kube-bench`:** automated **CIS Kubernetes Benchmark** checks: `/etc/kubernetes/manifests`, `/var/lib/kubelet/config.yaml`, permissions on `/etc/kubernetes/pki`, TLS flags on control-plane and worker nodes.
</details>

<details>
<summary>15. What are the five most actionable user-facing SLOs for an internal GPU Kubernetes platform?</summary>

1. **Control-plane API availability and latency:** e.g. 99.95% of non-watch calls succeed, p99 under 1 s.
2. **GPU fleet availability ("goodput readiness"):** share of contracted GPUs `Ready`, validated and un-quarantined (97% or more).
3. **Admitted job startup latency:** p95 from Kueue `Admitted=True` to `ContainersReady=True`, excluding user-code bugs, under 90 s with cached images.
4. **Inference gateway availability and TTFT/ITL latency:** 99.9% non-5xx and p95 time to first token within target.
5. **Checkpoint storage write availability and bandwidth:** 99.99% of commits succeed at the target GB/s.
</details>

<details>
<summary>16. Why page on "Symptom / SLO Burn-Rate" alerts rather than raw single-node hardware alerts?</summary>

In a 2,000-GPU cluster, GPUs, transceivers and NVMe drives fail several times a week. Paging at 3 a.m. for each XID error, even after automation cordoned the node, drained the job to a spare and opened a hardware ticket, causes alert fatigue and missed real outages.
- **Ticket:** single-node GPU fault while the spare pool has headroom.
- **Page:** high SLO burn: API server down, degraded `etcd` quorum, more than 5% of a GPU pool `NotReady`, spare pool exhausted (0 spares), inference gateway 5xx spike.
</details>

<details>
<summary>17. Walk through the Day-2 runbook for `Xid 79` (GPU fell off the bus) or `Xid 48/74` (DBE ECC / NVLink error).</summary>

1. **Detect and tag:** `node-problem-detector` or `dcgm-exporter` spots the fatal XID in `dmesg`/NVML and sets Node condition `GPUHealth=False` or taint `nvidia.com/gpu-fault=Xid79:NoSchedule`.
2. **Cordon** within the concurrency budget so no new jobs land.
3. **Collect forensics before reboot:** `nvidia-bug-report.sh`, `dmesg -T`, `lspci -vvv`, DCGM telemetry to object storage.
4. **Checkpoint and drain:** signal Pods to checkpoint, then `kubectl drain --ignore-daemonsets --delete-emptydir-data`; Kueue/JobSet reschedules onto a spare.
5. **Remediate and re-validate:** apply the `validating` taint, cold power-cycle via BMC/Redfish (`ipmitool chassis power cycle`; a warm reboot often cannot recover `Xid 79`), then run `dcgmi diag -r 3` and NCCL validation.
6. **Uncordon or quarantine:** if validation passes, remove the taint and uncordon; if it fails again, set `Quarantined` and file an automated RMA ticket with serial number and asset tag.
</details>

<details>
<summary>18. How do you prevent "Snowflake Add-On Sprawl" across 10 clusters in a multi-cluster AI fleet?</summary>

1. Manage every add-on (`cilium`, `coredns`, `cert-manager`, `gpu-operator`, `network-operator`, `kueue`, `kube-prometheus-stack`, `kyverno`) from **one GitOps repo** with Argo CD `ApplicationSet`s or Flux overlays in **rings** (`lab`, `staging`, `prod-canary`, `prod-fleet`).
2. Encode the **compatibility matrix** in CI so a `gpu-operator` or `cilium` bump is tested in `lab` and `staging` before `prod`.
3. Enable drift detection (`selfHeal: true` or drift alerts) so manual `helm upgrade` or `kubectl edit` changes are rejected or reverted.
</details>

<details>
<summary>19. How do you size N+k "Spare Node Headroom" for a 128-node (1,024-GPU) training cluster?</summary>

Track node **`MTBF`** and hardware **`MTTR`**/RMA (on-prem RMA often 3–7 days). With about 1.5 node failures per week and a 1-week RMA turnaround, keep **4 to 8 pre-validated spares** (3–6% headroom, or one per rack or rail domain) so jobs reschedule and resume from checkpoints within 2 minutes instead of waiting days for a hardware swap.
</details>

<details>
<summary>20. How do `OpenCost`/`Kubecost` and DCGM metrics work together for GPU chargeback and showback?</summary>

- **`OpenCost`/`Kubecost`** track Pod requests (`requests.nvidia.com/gpu`, CPU, RAM, PVC storage) and duration, grouped by namespace and labels (`team`, `project`, `cost-center`), multiplied by amortized cost per GPU-hour to give **Allocated Cost**.
- Combined with **`DCGM_FI_DEV_GPU_UTIL`/`DCGM_FI_PROF_GR_ENGINE_ACTIVE`** this yields a per-team efficiency and idle-waste report, e.g. *"billed 10,000 H100 GPU-hours this month, 3,200 (32%) at 0% compute in idle notebooks."*
</details>

## 5.20 Upgrades, etcd backup and restore, and disaster recovery

### 1. Versioning and skew

![Kubernetes version skew and kubeadm upgrade](/img/linux-prelims/k8s-upgrades.jpg)

*Figure: Version skew limits, upgrade planning and the kubeadm upgrade order.*

A cluster whose components drift out of step fails quietly (a controller calls an API field the server doesn't know; a kubelet reports state the new API server reads differently). Know each part's version and which versions it may mix with.

Versions are `v1.<minor>.<patch>`: a minor roughly every 4 months, a patch roughly monthly. The project supports the three most recent minors (about 14 months of patches).

The skew policy (verify the current doc):

- HA `kube-apiserver` instances may differ by one minor during a rolling upgrade (newest `n`, oldest `n-1`).
- `kube-controller-manager`, `kube-scheduler` and `cloud-controller-manager` must not be newer than the API server and may be up to one minor older.
- `kubelet` may be up to three minors older than the API server (two before 1.28), never newer; `kube-proxy` follows the kubelet rule.
- `kubectl` may be one minor away from the API server in either direction.

Every component may lag the API server a little but none may run ahead of it: the API server understands the newest objects, so it moves first, and a kubelet ahead of it may send fields the server has never heard of.

So: upgrade the control plane first, then nodes, one minor at a time (no skipping minors on the control plane), then clients and operators. Upgrading workers first because drains feel safer breaks the rule that nodes never run ahead.

Feature stages: alpha off by default; beta on by default for many APIs, though beta APIs have been off by default since 1.24; GA carries the strongest promise. Deprecated APIs are removed after at least 9 months or 3 releases; GA APIs are not removed within v1. Removed APIs break manifests, Helm charts and operators still using them, e.g. `policy/v1beta1` PodSecurityPolicy and `batch/v1beta1` CronJob (both removed in 1.25), and `flowcontrol.apiserver.k8s.io/v1beta2`. Always read the changelog's "Urgent upgrade notes" and "Deprecation" sections.

Check components beyond Kubernetes: container runtime (containerd per Kubernetes version), CNI (Calico/Cilium matrix), CSI drivers and sidecars, ingress controllers, cert-manager, Prometheus operator, GPU Operator/driver/toolkit/device plugin/DCGM, Kueue, training operators, service meshes, Argo CD or Flux, and the CoreDNS and etcd versions kubeadm ships. Build a compatibility matrix per target version (5.19).

#### Platform versioning

Record the version of every piece: OS, packages (including the container runtime), Kubernetes and every add-on. Some teams use the Kubernetes version as the platform version, but then a container-runtime security fix bumped as `v1.18.5` to `1.18.6` looks like a Kubernetes patch change and wrongly implies the API did not move. Consider independent platform version numbers; whatever you choose, document it and follow it.

### 2. Upgrade planning

Pre-flight checklist:

1. **Objective and window.** Target version (usually latest patch of the next minor), who is affected, freeze periods protecting training runs, and rollback criteria written down before starting.
2. **Release notes.** Urgent notes, deprecations, changed defaults, kubelet/containerd/CNI/CSI notes, and KEPs affecting your features (DRA, sidecars, cgroup v1 deprecation).
3. **Deprecated and removed APIs.** Detect with `kubectl get --raw /metrics | grep apiserver_requested_deprecated_apis`, audit logs, `pluto detect-helm`/`detect-files`, `kubent`, `kubectl-convert`, `helm template | kubeconform -kubernetes-version 1.xx`. Upgrade charts, operators and CRDs to versions supporting both old and new Kubernetes *before* the cluster upgrade.
4. **Compatibility matrix** of add-ons and GPU stack against the target; stage add-ons supporting both versions first.
5. **Backups.** etcd snapshot copied off the node, PV snapshots or Velero backups of critical namespaces, exported cluster-scoped config (CRDs, RBAC, webhooks); GitOps is the source for the rest. Verify a restore at least before the first production upgrade.
6. **Health baseline.** All nodes Ready, no crashlooping system pods, normal API and etcd metrics, `kubectl get pdb -A` audited for 0 allowed disruptions, capacity headroom for rolling drains.
7. **Staging rehearsal** on a representative cluster with the same CNI, CSI and GPU stack (ideally a few GPU nodes), with conformance and workload smoke tests (5.25).
8. **Communication and runbook:** schedule, escalation path, abort and rollback steps, success checks.

| Strategy | How | Pros | Cons |
|---|---|---|---|
| **In-place rolling** | Upgrade control-plane nodes sequentially, then drain/upgrade workers pool by pool | No extra capacity (beyond headroom); standard | Partial-failure risk; rollback means restoring backup or downgrading components (not supported for etcd/API) |
| **Surge node pools** (managed) | Add new nodes on the new version, drain old | Continuous capacity | Needs spare GPU quota (rare); use `maxUnavailable` instead |
| **Blue/green cluster** | Build new cluster, shift workloads gradually (GitOps, MultiKueue, DNS) | Easy rollback; full testing before cutover; clean state | Double capacity (hard for GPUs), data migration, duplicated identity/networking |
| **Cluster API rolling** | Declarative upgrade of `KubeadmControlPlane` and `MachineDeployment` | Automates replace-not-patch | Needs CAPI maturity |

Pick the strategy whose failure you can recover from fastest. For GPU clusters, in-place rolling with canary pools and strict drain choreography is typical; blue/green suits major shifts (CNI or GPU stack change) if you can borrow capacity. Each step of the rollout waits for the previous one to pass its check, and you don't roll the whole GPU fleet until one canary pool has run the new version under a real job.

**Quorum trap on dedicated `etcd` upgrades** (*Production Kubernetes* ch. 2):

- **Subtractive `3 -> 2 -> 3` replacement is dangerous.** Removing a member first (`etcdctl member remove`, terminating its host) leaves 2 voting members with quorum 2; for the 10–15 minutes the replacement takes to boot and sync there is zero fault tolerance, and one disk stall or network blip on either remaining node loses quorum and the whole control plane. Quorum is the number of members that must agree before etcd accepts a write.
- **Safer:** in-place binary upgrades one node at a time (fast, data dir warm), or additive learner replacement (`3 -> 4 learner -> promote -> remove old -> 3`), keeping 3 healthy voters throughout; a learner receives data but doesn't vote until caught up (modelled in `evaluate_etcd_upgrade_quorum_safety()` in `code/part05/k8s_upgrade_dr_planner.py`).
- **Air-gapped clusters** (`bcm11-containerization` Appendix C): pre-stage every target image in the local Harbor or mirror (`kubeadm config images list --kubernetes-version v1.31.x`) and pre-populate the OS `apt`/`yum` mirror before `kubeadm upgrade apply` or the `cm-kubernetes-setup` workflow.

### 3. kubeadm upgrade procedure

A single minor upgrade, 1.30 to 1.31; verify every command and flag against the docs for your versions. The first control-plane node gets `kubeadm upgrade apply`, every other node `kubeadm upgrade node`. Finish and check each stage before the next.

```bash
# 0. Pre-flight (on a control-plane node)
kubeadm version; kubectl version; kubectl get nodes -o wide
sudo kubeadm upgrade plan                         # shows available versions, component versions, needed manual actions
sudo ETCDCTL_API=3 etcdctl snapshot save /backup/pre-upgrade-$(date +%F-%H%M).db \
  --endpoints=https://127.0.0.1:2379 --cacert=/etc/kubernetes/pki/etcd/ca.crt --cert=/etc/kubernetes/pki/etcd/server.crt --key=/etc/kubernetes/pki/etcd/server.key

# 1. First control-plane node
sudo apt-mark unhold kubeadm && sudo apt-get update && sudo apt-get install -y kubeadm=1.31.x-* && sudo apt-mark hold kubeadm
sudo kubeadm upgrade plan
sudo kubeadm upgrade apply v1.31.x                # upgrades static pod manifests (apiserver, controller-manager, scheduler, etcd), certs renewed, kube-proxy/CoreDNS addons, then waits for health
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

Notes:

- Pre-flight is the stage people skip; the snapshot is your way back if the first control-plane node goes wrong.
- `kubeadm upgrade` upgrades etcd to the version bundled for the target (may change minors). Stacked etcd members upgrade with their control-plane node: one at a time, confirming `etcdctl endpoint health --cluster` between nodes.
- Certificates are renewed during `kubeadm upgrade` unless `--certificate-renewal=false` (a useful annual side effect, 5.21).
- Config lives in `kube-system/kubeadm-config` (`ClusterConfiguration`); to change flags, edit it and pass `kubeadm upgrade apply --config`. Hand edits under `/etc/kubernetes/manifests` are lost on upgrade unless expressed via `extraArgs`, `extraVolumes` or the `--patches` directory.
- The kubelet config (`/var/lib/kubelet/config.yaml`) is regenerated from the cluster-wide `kubelet-config` ConfigMap on `upgrade node`; per-node overrides need patches.
- `kubeadm upgrade` updates only CoreDNS and kube-proxy among add-ons; CNI, CSI, ingress, GPU Operator, monitoring and the rest are yours.
- With mixed control-plane versions, controllers use older API behaviour: keep the window short and don't create or update new fields until every node is upgraded. Each control-plane node takes about 5–10 minutes; on workers drains dominate, so plan the window around them.
- **No in-place control-plane downgrade** (etcd data and API storage versions may have advanced). Rollback means restoring the pre-upgrade etcd snapshot with old binaries and manifests on all control-plane nodes (disruptive), or falling back to a blue/green cluster, which is why rehearsal and canaries are critical. Workers can be rolled back individually (older kubelets within skew are fine): the control plane is a one-way door, workers are not.

Rehearse on staging, writing down the expected output of each check beforehand and noting any gap afterwards: a stage that took longer shows where production will be tight, an unexpected warning shows which release note you skimmed.

#### Managed services

On GKE, EKS and AKS you upgrade the control plane through API, console or Terraform (the provider handles the HA rollout), then node pools by surge or blue/green node-pool replacement. Use maintenance windows, exclusions and release channels (rapid, regular, stable). For GPU node pools set `maxUnavailable` and surge according to spare capacity, disable auto-upgrade for pools with reservations, and pin node image versions until the driver stack is validated. Test the GPU driver bundled with each node image (GKE per node image or version; EKS-optimised GPU AMIs bundle one); auto-upgrades can break custom stacks, so use maintenance exclusions during critical runs (4.24). You still own the GPU stack.

### 5. Backing up and restoring etcd

![Backing up and restoring etcd](/img/linux-prelims/k8s-etcd-backup.jpg)

*Figure: etcd snapshot backup, verification and full-cluster restore.*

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

Save, verify (`etcdutl snapshot status`), checksum, and copy off the node with encryption and object lock; a copy on the cluster's own disk is no backup. Also back up `/etc/kubernetes/pki` (CA keys), `/etc/kubernetes/*.conf`, manifests, the kubeadm config, and the encryption config with its KMS keys; certificates and config sit outside etcd.

Automate with a CronJob on a control-plane node (hostNetwork, hostPath mounts of PKI and backup dir) or a systemd timer every 15–60 minutes. Velero doesn't back up etcd directly; options include Gardener's `etcd-backup-restore` and cloud disk snapshots (disk-level, may capture etcd mid-write, so use as a secondary copy only).

Snapshots contain every Secret; they are encrypted only if encryption at rest is enabled (and with KMS you need the KMS key too). Treat backups as top-secret, store the cluster CA private keys securely, and alert when a backup fails or is older than the RPO.

Hot backups are consistent point-in-time snapshots (MVCC: etcd keeps a revision history, so a snapshot reads one consistent moment), so one healthy member suffices. Size is roughly the database size, hundreds of MB to a few GB.

#### Restore scenarios

First ask whether quorum is intact: if a majority still answers, replace the broken member; if the majority is gone, restore from snapshot.

**A. One etcd member failed, quorum intact.** Replace, don't restore:

```bash
etcdctl $EP member list -w table
etcdctl $EP member remove <failed-member-id>          # remove the dead one FIRST
# rebuild the node; for kubeadm stacked etcd: on a new control-plane node run `kubeadm join --control-plane ...` (adds a learner, promotes)
etcdctl $EP member list -w table; etcdctl $EP endpoint health --cluster
```

Be sure you have the right member ID; removing a healthy member turns a repair into an outage.

**B. Quorum lost or data corrupted.** Restore from snapshot creates a **new cluster** with a new cluster ID; every member must restore from the same snapshot.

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

The order is deliberate: stop writers first so nothing changes the data, bring etcd back before the API server, and keep the old data dir under a backup name; each step is reversible until the API server writes again.

In a lab, restore one member with `--initial-cluster cp1=...` only (one-node cluster), then `member add` the others with empty data dirs. For total loss, rebuild nodes with the same hostnames, IPs and certs from backups, restore the snapshot, then rejoin.

Expect state to rewind to the snapshot time: objects created later are gone (their pods keep running until kubelets reconcile, then orphaned containers are removed), deleted objects return, and PV/PVC bindings may not match cloud disks created after the snapshot. Example: snapshot at noon; at 2 pm a team scales a Deployment from 2 to 8 replicas and creates a learning-rate ConfigMap; etcd corrupts and you restore noon: the ConfigMap is gone and the Deployment returns to 2 replicas (the 8 GPU pods linger briefly, then controllers remove extras). The team must recreate the ConfigMap from Git and rescale, so any change after the snapshot must be recorded elsewhere (Git) to be replayed.

Node leases and status refresh quickly; controllers reconcile to the restored desired state; Jobs may run again; operator status can be stale. Certificates and tokens issued after the snapshot are invalid, service account tokens may be bound to objects that no longer exist. Restart controllers and operators and reconcile external state (cloud resources, DNS, load balancers). Informers must relist when resource versions reset, causing a short load burst.

**C. Control plane lost but etcd data intact on disk.** Rebuild nodes and copy the etcd data dir and PKI, or restore the latest snapshot. Copying the data dir keeps the newest writes, so prefer it when you have the disk.

**D. Certificates expired** (a common outage after one year). `kubeadm certs check-expiration`, then `kubeadm certs renew all` on each control-plane node, restart static pods (move manifests out and back, or restart the kubelet). If rotation failed, renew kubelet client and serving certs too, then update `admin.conf` copies (5.21). Alert on expiry well ahead so it stays a planned renewal.

**E. Namespace or critical object deleted by accident.** Re-sync from GitOps or restore from Velero. Alternatively restore an etcd snapshot into a *scratch* cluster, extract the objects with `kubectl get -o yaml` and re-apply them to production: safer than rewinding production, which undoes every good change since the snapshot.

Match the scenario to your failure before touching any manifest. Example: API slow, one control-plane node unresponsive, and a certificate-expiry warning at once: a dead node with intact quorum is a member replacement, a slow API with healthy etcd points to clients and webhooks, the expiry warning is a renewal to do now. Sort the alerts first rather than restoring a snapshot for everything.

#### Test restores

A backup you never restored is a hope. Run quarterly restore drills into an isolated VM cluster, measure the RTO, and verify the cluster boots, objects exist and a sample workload runs. Disable external side effects: scale controllers down, block egress and remove cloud credentials, because a restored cluster thinks it owns your load balancers and disks and can delete live production resources. Before starting it, list what it could touch (mounted cloud credentials, load balancers it could reconcile, DNS zones, buckets) and change the drill cluster if any reach production.

### 8. Failure scenarios and responses

| Scenario | Impact | Response |
|---|---|---|
| One control-plane node dies | HA continues; etcd 2/3 | Replace member (remove then add), rejoin control plane |
| Two of three etcd members die | API read-only/unavailable; workloads keep running | Restore quorum: bring back a member or restore from snapshot; avoid adding members before removing dead ones |
| etcd DB full (NOSPACE) | Writes fail | Compact, defrag, disarm alarm; find churn source (5.5) |
| All control-plane nodes lost | No API; workloads run until nodes churn | Rebuild from snapshot + PKI backup, rejoin nodes |
| Certificates expired | API/kubelets reject TLS; nodes NotReady | Renew certs, restart components; expiry alerts and annual renewal/upgrade cadence |
| Failed minor upgrade (control plane) | Component crashloop, API errors | Check static pod logs; fix config; if irrecoverable restore pre-upgrade snapshot and old manifests |
| Bad CNI/CSI/operator upgrade | Network/storage broken for new pods | Roll back via GitOps; node-by-node revert; keep old DaemonSet versions available |
| Accidental `kubectl delete ns` | Namespace content destroyed (PVs may survive with `Retain`) | Re-sync from Git, Velero restore, PV `Retain` rebinding; RBAC to prevent |
| Corrupted/poisoned admission webhook blocks everything | Writes rejected | Delete/patch the webhook configuration (emergency), fix failurePolicy, scope exclusions |
| Region/zone outage | Cluster or capacity gone | Failover per DR tier: traffic shift, standby cluster, restore data in other region |
| Ransomware / credential compromise | Data and cluster at risk | Immutable backups, break-glass rebuild, rotate CA and secrets, forensic isolation (Part 18) |

Many responses depend on a snapshot, Velero backup or GitOps repo: confirm those before you need them.

### 10. Common mistakes

- Skipping minor versions, upgrading nodes before the control plane, ignoring the skew policy.
- No pre-upgrade etcd snapshot; backups never restored; backups on the same nodes or disks.
- Not scanning for deprecated APIs; upgrading operators after the cluster when incompatible.
- Losing hand-edited static pod manifests in an upgrade; not tracking the kubeadm config.
- Draining GPU nodes without checkpoint coordination; PDBs that deadlock drains.
- Upgrading kernel, driver and Kubernetes at once, so you can't bisect failures.
- Adding an etcd member before removing the dead one; running two-member etcd clusters.
- Forgetting the CA private key and encryption/KMS keys in DR plans; Secrets in unencrypted snapshots.
- Restoring a cluster that then competes with the live one for cloud resources.
- Treating snapshots as backups; ignoring object-storage versioning and immutability.
- DR plans assuming GPUs will be available in the standby region.
- No game days; untested runbooks.

### 11. Interview angles

- "Walk through upgrading a production Kubernetes cluster. What order? What do you check first? How do you roll back?"
- "What is the version skew policy?"
- "How do you find deprecated API usage before an upgrade?"
- "How do you back up and restore etcd? What happens to the cluster when you restore?"
- "A control-plane node died permanently. How do you replace its etcd member?"
- "How would you design DR for a GPU training platform? What are RPO and RTO for training vs inference?"
- "How do you upgrade GPU drivers across hundreds of nodes without killing training jobs?"
- "What's in a complete Kubernetes backup strategy?"

### Checkpoint questions (20)

<details>
<summary>1. What is the Kubernetes Version Skew Policy across `kube-apiserver`, `kube-controller-manager`, `kube-scheduler`, `kubelet`, `kube-proxy` and `kubectl`, and why does it dictate the upgrade order?</summary>

- **HA `kube-apiserver` instances:** at most **1 minor** apart (`1.30` and `1.31` during a rolling upgrade).
- **`kube-controller-manager`, `kube-scheduler`, `cloud-controller-manager`:** never newer than the `kube-apiserver`; up to **1 minor older**.
- **`kubelet` and `kube-proxy`:** never newer; up to **3 minors older** (`n-3` from 1.28, `n-2` before).
- **`kubectl`:** **1 minor newer or older** (`n+1` to `n-1`).

No component except `kubectl` may be newer than `kube-apiserver`, so upgrade the control plane first, then worker `kubelet`s one minor at a time.
</details>

<details>
<summary>2. How do you detect whether any workload, Helm chart or Operator still calls a deprecated Kubernetes API that the next minor removes?</summary>

1. **Live metric:** `kubectl get --raw /metrics | grep apiserver_requested_deprecated_apis` shows every deprecated `(group, version, resource, removed_release)` actually requested.
2. **Audit logs:** filter for annotation **`k8s.io/deprecated: "true"`** with `k8s.io/removed-release: "1.xx"` to find the exact `user.username` or ServiceAccount.
3. **Scanners:** `kubent` against the live cluster (scans `helm.sh/release.v1` Secrets and `last-applied-configuration` annotations); `pluto detect-files` in GitOps CI.
</details>

<details>
<summary>3. In a 3-node HA `kubeadm` control-plane upgrade, what is the difference between `kubeadm upgrade apply` and `kubeadm upgrade node`?</summary>

- **`kubeadm upgrade apply v1.31.x`:** only on the first control-plane node (`cp1`). Runs cluster-wide preflight checks, updates the `kubeadm-config` and `kubelet-config` ConfigMaps in `kube-system`, renews PKI certs on `cp1`, rewrites its static pod manifests to `v1.31.x`, and upgrades the cluster-wide `coredns` Deployment and `kube-proxy` DaemonSet.
- **`kubeadm upgrade node`:** on `cp2`, `cp3` and every worker. Downloads the updated `ClusterConfiguration` and `KubeletConfiguration`, renews local certs, rewrites local static pod manifests on `cp2`/`cp3`, and updates `/var/lib/kubelet/config.yaml`.
</details>

<details>
<summary>4. Why are manual edits to `/etc/kubernetes/manifests/kube-apiserver.yaml` wiped during `kubeadm upgrade`, and how should custom flags or mounts be configured instead?</summary>

`kubeadm` regenerates `/etc/kubernetes/manifests/{kube-apiserver,kube-controller-manager,kube-scheduler,etcd}.yaml` from the `ClusterConfiguration` in `kube-system/kubeadm-config` during both `upgrade apply` and `upgrade node`, so hand edits are lost. Declare custom flags (`--audit-policy-file`, `--encryption-provider-config`) and mounts in `ClusterConfiguration` via `apiServer.extraArgs`, `apiServer.extraVolumes` or `--patches`, and pass `kubeadm upgrade apply --config kubeadm-config.yaml`.
</details>

<details>
<summary>5. Can you downgrade a control plane (`1.31 -> 1.30`) in place with the older `kubeadm`, and how do you roll back a failed control-plane upgrade?</summary>

No: the newer `kube-apiserver` and `etcd` may have written newer storage schemas or WAL formats the `1.30` binary cannot parse. The supported rollback is restoring the pre-upgrade `etcd` snapshot with `etcdutl snapshot restore` plus the backed-up `1.30` manifests and binaries on all control-plane nodes, hence the mandatory verified snapshot before `kubeadm upgrade apply`. A worker `kubelet` can be rolled back by re-imaging to `1.30`, which is within skew of a `1.31` API server.
</details>

<details>
<summary>6. Why is a subtractive `3 -> 2 -> 3` replacement dangerous on a 3-node dedicated `etcd` cluster, and what are the two safe patterns? (*Production Kubernetes* ch. 2)</summary>

Removing one node first leaves 2 voters; quorum for 2 is floor(2/2) + 1 = 2, so fault tolerance is 0 while the replacement boots and syncs; a brief disk or network hiccup on either remaining node loses quorum.

Safe patterns:
1. **Additive learner replacement** (`3 -> 4 (learner) -> promote -> remove old -> 3`): add the new node as a non-voting `--learner`, let it catch up, promote (4 members, quorum 3, 1 tolerated), then remove the old node.
2. **In-place rolling upgrade** one member at a time (restarts in about 5 s) while the other 2 stay online.
</details>

<details>
<summary>7. How does the GPU Operator's `ClusterPolicy.spec.driver.upgradePolicy` automate rolling GPU driver upgrades?</summary>

With `driver.upgradePolicy.autoUpgrade: true` the upgrade controller runs a state machine, upgrading at most `maxParallelUpgrades` nodes (1 or 2) at a time:
1. `UpgradeRequired`: cordon the node.
2. `WaitingForJobsCompletion` / `PodDeletion`: wait for GPU Jobs to finish or drain GPU pods per `drain.enable` and `timeoutSeconds`.
3. Stop the device plugin and DCGM pods so nothing holds `/dev/nvidia*`, unload the old module, start the new driver container, verify `nvidia-smi` in `Validation`.
4. Uncordon (`UpgradeDone`) and continue; on validation failure the node stays cordoned in `UpgradeFailed`.
</details>

<details>
<summary>8. What files and keys MUST be backed up alongside an `etcd` snapshot to restore onto fresh VMs?</summary>

1. **`/etc/kubernetes/pki/`**, especially `ca.crt`, `ca.key`, `sa.key`, `sa.pub`, `front-proxy-ca.{crt,key}`, `etcd/ca.{crt,key}`. Without `ca.key` restored control-plane nodes can't issue certs workers trust; without `sa.key`/`sa.pub` every ServiceAccount token is invalid.
2. **The `EncryptionConfiguration` file (`/etc/kubernetes/enc/enc.yaml`) and external KMS key** (`aws:kms`, Vault transit); without it `kube-apiserver` can't decrypt restored Secrets.
3. **`/etc/kubernetes/manifests/` and `kubeadm-config.yaml`.**
</details>

<details>
<summary>9. When 1 of 3 control-plane nodes (`cp2`) in a stacked-etcd cluster permanently fails, should you run `etcdutl snapshot restore`?</summary>

No. `cp1` and `cp3` keep quorum (2/3) and no data is lost; a restore would take down the cluster and rewind state. Replace online:
1. `etcdctl member remove <cp2-member-id>`, then `kubectl delete node cp2`.
2. Provision a new host and `kubeadm join ... --control-plane --certificate-key <key>`; it joins the live etcd cluster and copies current state.
</details>

<details>
<summary>10. Walk through restoring a 3-node stacked-etcd cluster when ALL 3 members are lost or corrupted.</summary>

1. Stop `kube-apiserver` and `etcd` on all three nodes: move `/etc/kubernetes/manifests/{kube-apiserver,etcd}.yaml` to `/root/` and `/var/lib/etcd` to `/var/lib/etcd.bak`.
2. Copy the same `.db` snapshot to all three nodes.
3. Run `etcdutl snapshot restore` on each with its own `--name` (`cp1`/`cp2`/`cp3`) and `--initial-advertise-peer-urls=https://<node-ip>:2380`, and identical `--initial-cluster="cp1=https://10.0.0.11:2380,cp2=https://10.0.0.12:2380,cp3=https://10.0.0.13:2380"` and `--initial-cluster-token=etcd-cluster-restored-1`.
4. Move `/var/lib/etcd-restored` to `/var/lib/etcd`, `chown -R root:root /var/lib/etcd`.
5. Move the manifests back, verify `etcdctl endpoint health --cluster`, then restart `kube-controller-manager`, `kube-scheduler`, CNI and operator pods to clear stale informer caches.
</details>

<details>
<summary>11. Why did `etcd` split `etcdctl` and `etcdutl` in 3.5+, and which runs `snapshot save` vs `snapshot restore`?</summary>

- **`etcdctl`:** network client CLI over gRPC (`:2379`) to a live server: `snapshot save`, `endpoint health`, `member list/remove`, `compact`, `defrag`.
- **`etcdutl`:** offline utility on local `.db` files with no running server: `snapshot status` and `snapshot restore`.
</details>

<details>
<summary>12. What happens if all 1-year leaf certificates on a `kubeadm` cluster expire together (cluster not upgraded for 13 months), and how do you recover?</summary>

When `/etc/kubernetes/pki/{apiserver,apiserver-kubelet-client,front-proxy-client,etcd/server,etcd/peer}.crt` expire, `kubectl` fails with `x509: certificate has expired or is not yet valid` and `kubelet` and `kube-apiserver` can't authenticate to each other; running containers keep running. On each control-plane node:
1. `sudo kubeadm certs check-expiration`.
2. `sudo kubeadm certs renew all` (using the 10-year local CA `ca.key`).
3. Restart static pods: `crictl stopp $(crictl pods --name 'kube-apiserver|kube-controller-manager|kube-scheduler|etcd' -q)`.
4. Copy the renewed `/etc/kubernetes/admin.conf` to `$HOME/.kube/config`; if worker `kubelet.conf` certs also expired, regenerate with `kubeadm kubeconfig user --org system:nodes --client-name system:node:<node>` and restart `kubelet`.
</details>

<details>
<summary>13. What does `Velero` back up that an `etcd` snapshot does NOT, and what are its two volume backup modes?</summary>

An `etcd` snapshot is all-or-nothing: you can't pull one deleted namespace (`team-a`) out of it without rewinding everything, and it doesn't contain `PersistentVolume` file data. **Velero** exports structured YAML per namespace or label to S3/GCS and backs up PVC data via:
1. **Native CSI `VolumeSnapshot`s** (fast array or cloud block snapshots via the CSI snapshotter API).
2. **File-system backup with `Kopia`/`Restic`:** a node daemon reads the mounted filesystem and uploads deduplicated, encrypted chunks; works with any storage (NFS, `emptyDir`, on-prem without CSI snapshots) and enables cross-provider restores.
</details>

<details>
<summary>14. Why do database or checkpoint PVCs backed up during active writes need Velero `pre` and `post` hooks?</summary>

A snapshot while PostgreSQL, MySQL, Qdrant or a metadata DB is flushing dirty buffers is only crash-consistent (possibly corrupt), not application-consistent. The `pre` hook (`pre.hooks.backup.velero.io/command`, e.g. `CHECKPOINT`, `pg_backup_start` or `fsfreeze --freeze /data`) flushes and freezes writes for the 1–2 seconds the snapshot takes; the `post` hook (`post.hooks.backup.velero.io/command`, `fsfreeze --unfreeze /data`) resumes writes at once.
</details>

<details>
<summary>15. What dangerous side effect can happen when you restore a production Velero backup (or `etcd` snapshot) into a DR test cluster with network/cloud access to production?</summary>

If the restored cluster runs `external-dns`, `cloud-controller-manager`, `aws-load-balancer-controller`, or CronJobs/operators with production cloud credentials:
- `external-dns` can overwrite production Route53/Cloud DNS records to point at the test cluster.
- `cloud-controller-manager` can modify or delete production LoadBalancers or detach RWO disks.
- Restored CronJobs or webhooks can send duplicate billing emails or mutate production databases.

Run DR tests in an isolated VPC or account, strip `LoadBalancer` IPs and `external-dns` annotations with Velero restore modifiers, or restore with `restoreStatus: false` and paused controllers.
</details>

<details>
<summary>16. Define `RPO` and `RTO`, and explain why targets and mechanisms differ for (a) LLM inference, (b) 1,000-GPU training, (c) platform metadata DBs.</summary>

- **`RPO`:** maximum acceptable age of lost data, measured back from the outage (`RPO = 30 min` loses at most 30 minutes of writes or progress).
- **`RTO`:** maximum acceptable downtime, measured forward from the disaster until service is restored (`RTO = 15 min`).

1. **Stateless inference (`RPO = 0, RTO = 1–5 min`):** no mutable state; active-active or warm standby across 2 zones or clusters with weights pre-replicated in object storage or NVMe; shift traffic via DNS or Gateway API.
2. **1,000-GPU training (`RPO` = one checkpoint interval, about 15–30 min; `RTO` = hours):** 1,000 idle standby GPUs would cost $2M+/month; instead asynchronously replicate checkpoints to cross-region object storage and resume on surviving or reallocated capacity (`MultiKueue`).
3. **Platform metadata DBs** (`MLflow`, `Harbor`, `Keycloak`, `Airflow`; `RPO` 5 min or less, `RTO` 30 min or less): streaming WAL replication (`CloudNativePG` or `Patroni` to S3) plus cross-region object storage replication.
</details>

<details>
<summary>17. Why must `etcd` backups and `Velero` buckets use **Object Lock (`WORM`)** in a ransomware/compromise DR plan?</summary>

An attacker with `cluster-admin` credentials or a CI runner with bucket write access will first run `aws s3 rm --recursive s3://dr-bucket/`. S3 Object Lock in Compliance or Governance mode with 14–30 days of WORM retention, in a separate account or IAM boundary, means even root credentials in the production cluster cannot delete or overwrite historical backups.
</details>

<details>
<summary>18. What is the emergency procedure if a broken `MutatingAdmissionWebhook` or `ValidatingAdmissionWebhook` (`failurePolicy: Fail`) blocks all Pod creation, including the fix?</summary>

`DELETE`/`PATCH` on the webhook configuration objects themselves are not intercepted by pod webhooks, so use the admin kubeconfig:

```bash
kubectl get validatingwebhookconfigurations,mutatingwebhookconfigurations
# Either patch failurePolicy to Ignore:
kubectl patch validatingwebhookconfiguration <broken-webhook> --type='json' \
  -p='[{"op": "replace", "path": "/webhooks/0/failurePolicy", "value": "Ignore"}]'
# Or delete the webhook configuration in an emergency:
kubectl delete validatingwebhookconfiguration <broken-webhook>
```

After the webhook pod is repaired, re-apply the configuration, excluding `kube-system` and the webhook's own namespace with a `namespaceSelector`.
</details>

<details>
<summary>19. On an air-gapped bare-metal GPU cluster (NVIDIA Base Command Manager), what extra preparation does a Kubernetes minor upgrade need?</summary>

Nodes can't reach `registry.k8s.io`, `nvcr.io` or public package mirrors, so:
1. `kubeadm config images list --kubernetes-version v1.31.x` for the exact image tags (`kube-apiserver`, `kube-controller-manager`, `kube-scheduler`, `kube-proxy`, `etcd`, `coredns`, `pause`).
2. Pull, verify signatures and push them (plus target CNI and GPU Operator images) to the local registry (Harbor or BCM), then set `imageRepository` in `ClusterConfiguration` or `containerd` `hosts.toml` mirrors.
3. Stage the target `kubeadm`, `kubelet`, `kubectl` `.deb`/`.rpm` in the local OS repository mirror on the head node before `cm-kubernetes-setup` or `kubeadm upgrade`.
</details>

<details>
<summary>20. What should a quarterly DR Game Day test on an AI Kubernetes platform, and which metrics prove success?</summary>

Run the written runbooks hands-on, led by an on-call engineer who did *not* write them:
1. **Control-plane and namespace restore:** restore the latest `etcd` snapshot and `Velero` backup into an isolated sandbox; verify API health, Secret decryption and database checksums.
2. **Inference failover:** simulate a zone or cluster outage, shift synthetic traffic to the secondary; measure achieved `RTO` (target under 5 min) and dropped requests.
3. **Training checkpoint resume:** kill a multi-node job and restore its latest cross-region checkpoint on a second cluster or pool; training must resume from the expected global step, achieved `RPO` within one checkpoint interval, and the loss curve must match.
</details>

## 5.21 Certificates, identity, admission control and policy

### 1. The Kubernetes PKI

![The Kubernetes PKI](/img/linux-prelims/k8s-pki.jpg)

*Figure: Cluster CAs, component certificates, kubeadm renewal and expiry troubleshooting.*

A kubeadm cluster keeps a small public key infrastructure (PKI) in `/etc/kubernetes/pki`: certificates, keys and the certificate authorities (CAs) that sign them. The diagram below shows who signs whom; read each arrow as "signed by".

There are three root CAs, each a separate trust domain: the **cluster CA**, the **etcd CA** and the **front-proxy CA**. A certificate signed by one CA is not accepted by a component that trusts another. The CA private keys live on control-plane nodes; back them up offline (5.20). Leaf certificates last **1 year** by default, the CAs 10 years.

The service-account key pair (`sa.key`, `sa.pub`) is a key pair, not a certificate. It signs service-account tokens (JWTs), and the public key verifies them. If you rotate it, existing tokens stop working unless the cluster accepts more than one key at once.

Each kubelet carries two certificates: a **client** certificate that proves to the API server which node is calling (renewed automatically when `rotateCertificates` is set), and a **serving** certificate for the kubelet API on port 10250. The serving certificate is self-signed by default unless `serverTLSBootstrap` is set and the CSR is approved.

Aggregated API servers and webhooks trust their callers through CA bundles, stored in `APIService.spec.caBundle` and in each webhook configuration's `caBundle`; cert-manager's CA injector keeps them current. Managed services hide the control-plane PKI, but you still own workload, webhook and ingress certificates, service mTLS and OIDC.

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

Renewing a leaf does not change the CA, so nothing downstream needs new trust. The restart is the step people forget: a renewed file does nothing until the process reads it again. For a static pod, moving the manifest out makes the kubelet stop the pod, and moving it back starts it. Copy `admin.conf` too, or your old `~/.kube/config` keeps presenting the expired certificate.

`kubeadm upgrade` renews certificates automatically, one more reason to upgrade at least yearly. An expired certificate shows up as `x509: certificate has expired or is not yet valid` in kubectl, kubelet and API server logs; control-plane components crash-loop and nodes go NotReady.

Alert on expiry long before it bites: `apiserver_client_certificate_expiration_seconds_bucket`, `kubelet_certificate_manager_client_ttl_seconds`, cert-manager's `certmanager_certificate_expiration_timestamp_seconds`, `x509-certificate-exporter`, and blackbox probes of the API endpoint certificate.

### 3. Admission control

Admission runs after authentication and authorization and before the object is persisted (5.5). Authentication asks who you are, authorization asks whether you may do this kind of thing, and admission inspects the specific object. It can change the object (mutating) or reject it (validating).

| Phase | Mechanism | Examples |
|---|---|---|
| **Built-in mutating** | Compiled into the API server (`--enable-admission-plugins`) | `NamespaceLifecycle`, `LimitRanger`, `ServiceAccount`, `DefaultStorageClass`, `DefaultTolerationSeconds`, `Priority`, `RuntimeClass`, `TaintNodesByCondition` |
| **Mutating webhooks** | External HTTPS service called with `AdmissionReview`; returns JSON patches | Istio sidecar injector, Kyverno mutate, custom GPU defaults |
| **Built-in validating** | Compiled in | `ResourceQuota`, `PodSecurity`, `NodeRestriction`, `ValidatingAdmissionPolicy` |
| **Validating webhooks** | External service returns allow/deny with a message | OPA Gatekeeper, Kyverno validate, image policy webhooks |
| **ValidatingAdmissionPolicy (VAP)** | In-process, declarative **CEL** expressions: a `ValidatingAdmissionPolicy` plus a `ValidatingAdmissionPolicyBinding` | No webhook latency or availability risk |

Built-in checks are compiled into the API server; webhook checks are separate services it calls; VAP runs inside the API server but the rule is a short CEL (Common Expression Language) expression in YAML.

A webhook registration (`MutatingWebhookConfiguration` or `ValidatingWebhookConfiguration`) sets `rules` (operations, apiGroups, versions, resources), `clientConfig` (service or URL plus `caBundle`), `failurePolicy` (`Fail` or `Ignore`), `timeoutSeconds` (10 or less ideally), and narrowing fields: `namespaceSelector`, `objectSelector`, `matchConditions`. It also sets `sideEffects` (`None` or `NoneOnDryRun`) and `admissionReviewVersions`.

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

The `gpus` variable sums each container's GPU limit (0 if none) into a Pod total. The first rule caps it at 8; the second requires a `priorityClassName` on any GPU Pod so the scheduler can rank it against other work. The binding applies the policy to namespaces labelled `env: prod`. `Deny` rejects, `Audit` writes to the audit log, `Warn` shows a warning without blocking.

Webhooks are production-critical (5.5), so:

- Run 2–3 replicas with a PodDisruptionBudget and anti-affinity.
- Keep each webhook fast (typically under 100 ms) and idempotent, with no external dependencies in the request path.
- Use `failurePolicy: Ignore` for non-security-critical mutations; reserve `Fail` for cases where a bypass is worse than an outage.
- Exclude `kube-system` and the webhook's own namespace, so it cannot block its own pods.
- Scope with selectors, renew its certificate automatically, and watch `apiserver_admission_webhook_admission_duration_seconds` and rejection counters.
- Test with `kubectl --dry-run=server`, and keep a written break-glass procedure that deletes the webhook configuration.

Custom webhooks are usually built in Go with controller-runtime and Kubebuilder (*Production Kubernetes*, ch. 8). A handler decodes `req.Object.Raw` into a typed struct, mutates it, and returns `admission.PatchResponseFromRaw(req.Object.Raw, marshaled)`, which computes the RFC 6902 JSON patch for you. A `// +kubebuilder:webhook:...` marker comment generates the registration YAML.

#### How a request moves through admission

Every request follows the same path: authenticate, authorize (RBAC), then admission, then storage.

1. **Mutating controllers run first**, so later steps see the finished object. The built-in `ServiceAccount` controller sets `serviceAccount` to the namespace's `default` when a Pod omits it, and adds `ImagePullSecrets` and the token volume.
2. **Schema validation** checks the mutated object against the schema, so mutation can fill fields the schema would otherwise reject as missing.
3. **Validating controllers run last**. They cannot change the object, only admit or reject it, using operational logic such as "is this namespace still accepting objects?".

`NamespaceLifecycle` is the classic case: on a `CREATE` in a namespace whose phase is `Terminating`, it returns a Forbidden error ("unable to create new content in namespace ... because it is being terminated"). A request must pass every validating controller; one rejection denies it. This is why deleting a namespace takes a while: the door stays closed to new objects until the last existing one is gone.

### 4. Pod Security Standards and Admission

![Admission control and Pod Security Standards](/img/linux-prelims/k8s-admission-psa.jpg)

*Figure: Admission flow, webhook types, Pod Security Standards levels and PSA namespace labels.*

The Pod Security Standards define three cumulative profiles; each level includes the rules of the one before.

| Profile | Meaning | Blocks (selection) |
|---|---|---|
| **Privileged** | Unrestricted | Nothing |
| **Baseline** | Prevents known privilege escalations | hostNetwork/hostPID/hostIPC, privileged containers, hostPath volumes, host ports, most added capabilities, unsafe sysctls |
| **Restricted** | Hardened best practice | Baseline plus: non-root, `allowPrivilegeEscalation: false`, drop `ALL` capabilities (add only `NET_BIND_SERVICE`), `seccompProfile: RuntimeDefault/Localhost`, restricted volume types |

A Pod that passes restricted passes baseline too. Pod Security Admission is built in and replaced PodSecurityPolicy (removed in 1.25). Configure it per namespace with labels:

```bash
kubectl label ns team-a pod-security.kubernetes.io/enforce=baseline pod-security.kubernetes.io/enforce-version=latest \
  pod-security.kubernetes.io/warn=restricted pod-security.kubernetes.io/audit=restricted
```

`enforce` rejects a violating Pod, `audit` records it in the audit log, `warn` shows a warning to the client. Cluster-wide defaults and exemptions (usernames, runtime classes, namespaces) live in the `AdmissionConfiguration`. Roll out safely: start with `warn` and `audit` at `restricted`, fix the workloads that appear, and only then `enforce`.

*Kubernetes: Up and Running*, ch. 19, shows four practical hardening tools:

1. **amicontained** (`r.j3ss.co/amicontained`) run inside a Pod prints the runtime, namespaces, AppArmor profile, bounding capabilities, seccomp status and blocked syscall count.
2. **Server-side dry-run preview**: `kubectl label --dry-run=server --overwrite ns --all pod-security.kubernetes.io/enforce=baseline` reports every existing Pod that would violate the standard, without changing anything.
3. **RuntimeClass** (`gvisor`, `kata`, `firecracker`) via `spec.runtimeClassName` puts a sandboxed or VM-isolated runtime between the app and the shared kernel, instead of plain `runc`.
4. **kube-bench**, run as a Job, checks the cluster against the **CIS Kubernetes Benchmark** (for example `--anonymous-auth=false`, `--read-only-port=0`, `RotateKubeletServerCertificate`). Each check prints `[PASS]`, `[WARN]` or `[FAIL]` with remediation steps.

GPU clusters need exceptions. The GPU Operator, device plugin, DCGM exporter, driver containers, Network Operator, CNI agents, CSI node plugins and node-problem-detector need privileged, hostPath or hostNetwork access, so they live in dedicated system namespaces labelled `privileged`. Tenant training Pods usually meet `baseline` (GPUs come through the device plugin) and often `restricted` if the image runs as non-root. RDMA workloads need `IPC_LOCK`, which `baseline` does not allow, so they need a documented per-namespace exception rather than a weakened cluster default.

### 7. Troubleshooting

Start from the symptom, not from the component you suspect.

| Symptom | Likely cause | Fix |
|---|---|---|
| `x509: certificate has expired` (kubectl/kubelet/API) | Leaf cert expiry | `kubeadm certs renew`, restart components; add expiry alerts |
| Nodes NotReady after a year; kubelet TLS errors | Kubelet client cert rotation failed or CA mismatch | Re-bootstrap kubelet, check CSR approvals, `rotateCertificates` |
| `kubectl logs` fails: unknown authority / no SAN | Kubelet serving cert self-signed or CSR unapproved | Enable `serverTLSBootstrap`, approve CSRs, install an approver |
| Webhook `failed calling webhook ... x509` / `context deadline exceeded` | Expired or mismatched `caBundle`; webhook down or slow | Fix cert/CA injection, scale the webhook, adjust timeout/failurePolicy |
| All pod creations rejected | Broken validating webhook with `Fail` | Delete or patch the webhook configuration, restore the service, add exclusions |
| Pod rejected by PSA | Profile violation | Read the message; fix securityContext or label the namespace appropriately |
| Policy not applied | Wrong match, audit mode only, engine pods down, namespace excluded | Check policy reports, engine logs, policy status |
| Kyverno/Gatekeeper slows the API | Heavy policies, external lookups | Optimise rules, scope with selectors, scale replicas |
| OIDC login fails | Clock skew, wrong issuer/audience, CA trust, missing groups claim | API server logs, token claims, `kubectl auth whoami` |
| Impersonation denied | Missing `impersonate` permission | RBAC for impersonate verbs |
| CSR stuck Pending | No approver | Approve manually or deploy an approver |
| ServiceAccount tokens invalid after maintenance | `sa.key` rotated without keeping the old public key | Keep the old key in the `--service-account-key-file` list during rotation |

### 9. Common mistakes

- **Certificates:** ignoring expiry until the cluster dies, not monitoring it, not renewing kubelet serving certificates, leaving CA keys unprotected, treating client certificates as revocable, issuing long-lived admin certificates to humans.
- **Webhooks:** `Fail` with no exclusions, a single replica, slow external calls, expired certificates.
- **Policies:** cluster-wide rollout with no audit phase, blocking system namespaces, undocumented or overly broad exceptions (privileged everywhere because GPU pods need something). Prefer a namespace-scoped exception with an expiry date.
- **Tooling and identity:** using Kyverno or Gatekeeper to compensate for missing RBAC (or the reverse), policies that depend on mutable tags, admission latency hurting API performance, hand-edited or untested policies, IdP users colliding with system identity prefixes.
- **Rotation:** rotating `sa.key` without keeping the old public key breaks existing tokens.

### 10. Interview angles

- "What certificates exist in a kubeadm cluster? What expires and when? How do you renew?"
- "How do kubelets get certificates? What is TLS bootstrapping and why aren't serving CSRs auto-approved?"
- "Why can't Kubernetes revoke client certificates? What do you do after a leak?"
- "Explain admission control: mutating vs validating, webhooks vs ValidatingAdmissionPolicy. What can go wrong with webhooks?"
- "What are the Pod Security Standards? How do you roll them out in a cluster with GPU operators?"
- "Kyverno vs OPA Gatekeeper vs VAP: how do you choose?"
- "How would you enforce that only signed images from your registry run in training namespaces?"
- "Describe a guardrail set for a multi-tenant GPU cluster."

### Checkpoint questions (20)

<details>
<summary>1. What are the three root CAs and the non-CA keypair created by kubeadm in `/etc/kubernetes/pki`, and why are they separate trust domains?</summary>

1. **Cluster CA (`ca.crt`/`ca.key`, 10 years):** signs the `kube-apiserver` serving cert, `apiserver-kubelet-client`, kubelet client and serving certs, controller-manager and scheduler client certs, and `admin.conf`.
2. **etcd CA (`etcd/ca.*`):** used only for mutual TLS between etcd peers, the etcd server and the API server's etcd client. A valid Kubernetes user or kubelet certificate signed by the cluster CA therefore cannot connect to `etcd:2379`.
3. **Front-proxy CA (`front-proxy-ca.*`):** covers mutual TLS between the API server and aggregated API servers (`metrics-server`, custom `APIService`s), so ordinary client certificates cannot spoof `X-Remote-User` headers.
4. **ServiceAccount keypair (`sa.key`/`sa.pub`):** a plain key pair, not an X.509 CA; signs and verifies ServiceAccount JWTs.
</details>

<details>
<summary>2. How do you rotate the ServiceAccount signing key without invalidating running Pods' tokens?</summary>

`kube-apiserver` accepts `--service-account-key-file` more than once (verification); a single private key (`--service-account-signing-key-file`, and the controller-manager's `--service-account-private-key-file`) signs new tokens.
1. Generate `sa-new.key` and `sa-new.pub`.
2. Add `--service-account-key-file=/etc/kubernetes/pki/sa-new.pub` next to `sa.pub` on all API servers and restart them, so both signatures are trusted.
3. Switch the signing key to `sa-new.key`.
4. After all bound tokens signed by the old key have rotated (for example 24 hours or more), delete legacy token Secrets and remove the old `sa.pub`.
</details>

<details>
<summary>3. Why does `kube-controller-manager` auto-approve kubelet client CSRs (`kube-apiserver-client-kubelet`) but not kubelet serving CSRs (`kubelet-serving`)?</summary>

- **Client CSR:** lets the node authenticate only as `system:node:<name>`, further restricted by the `Node` authorizer and `NodeRestriction` admission.
- **Serving CSR** (with `serverTLSBootstrap: true`): carries IP and DNS SANs that the API server trusts when it calls `:10250` for `exec` and `logs`. Auto-approving without checking the node owns those names would let a compromised worker obtain a certificate for another node's name and mount a man-in-the-middle attack. Use **kubelet-csr-approver** to validate IP and hostname ownership first.
</details>

<details>
<summary>4. How are the Kubernetes username and groups encoded in an X.509 client certificate issued through the `CertificateSigningRequest` API?</summary>

The Subject Common Name (`CN`) is the username (`/CN=jane` gives `jane`); each Organization (`O`) is a group (`/CN=jane/O=team-a-researchers/O=ml-platform`). Never put `O=system:masters` on a user certificate: it bypasses RBAC completely.
</details>

<details>
<summary>5. Why configure `--oidc-username-prefix=oidc:` and `--oidc-groups-prefix=oidc:`?</summary>

Without prefixes, an IdP could issue a claim named `system:admin`, `system:masters` or `system:node:w1`, or one that collides with a certificate identity, and so impersonate a privileged system identity. Prefixing (`oidc:jane@example.com`, `oidc:team-a`) keeps external claims separate from internal `system:*` identities.
</details>

<details>
<summary>6. What are the weaknesses of kube2iam and kiam, and how does IRSA fix them?</summary>

- **kube2iam:** runs on every node and needs the node's instance profile to assume every role any Pod uses, so one container breakout exposes all of them.
- **kiam:** centralises role assumption on server nodes, but a Pod with `spec.nodeName` set to a server node skips the scheduler, and racing the agent's IP-to-Pod cache at startup has a similar effect; either way the Pod can reach `169.254.169.254` and assume unauthorised roles.
- **IRSA:** no metadata proxying. A mutating webhook injects a short-lived, audience-bound projected ServiceAccount token (`audience: sts.amazonaws.com`) plus `AWS_ROLE_ARN` and `AWS_WEB_IDENTITY_TOKEN_FILE`. The SDK calls `sts:AssumeRoleWithWebIdentity`, and IAM verifies the JWT against the cluster's OIDC discovery document and JWKS keys.
</details>

<details>
<summary>7. How does SPIFFE/SPIRE solve "secure introduction" without storing initial secrets in containers?</summary>

1. **Node attestation** (`spire-agent` to `spire-server`): the agent proves its identity with verifiable platform evidence (a Kubernetes projected token via `k8s_psat`, AWS/GCP instance identity documents, or TPM quotes).
2. **Workload attestation** over a local Unix socket (`/run/spire/sockets/agent.sock`): no pre-shared secret. The agent reads the caller's PID (`SO_PEERCRED`), asks kubelet and containerd to confirm selectors (`k8s:ns`, `k8s:sa`, `k8s:pod-label`, image), matches them to registration entries, and returns a short-lived **X.509-SVID** or **JWT-SVID** such as `spiffe://production-trust-domain/service-a`.
</details>

<details>
<summary>8. What does the built-in `NamespaceLifecycle` admission controller do?</summary>

1. Rejects any `CREATE` in a `Terminating` namespace, so nothing new appears while the namespace is being emptied.
2. Rejects requests that target a namespace that does not exist.
3. Prevents deletion of `default`, `kube-system` and `kube-public`, and ensures they exist.
</details>

<details>
<summary>9. How does controller-runtime's `admission.PatchResponseFromRaw(req.Object.Raw, marshaledObj)` simplify a Go mutating webhook?</summary>

A raw webhook must hand-build RFC 6902 JSON patch operations and base64-encode them, which is brittle with nested structs or nil slices. With controller-runtime, `Handle` unmarshals `req.Object.Raw` into a typed struct, you mutate fields normally, marshal it back, and `PatchResponseFromRaw` diffs the two JSON blobs and builds the exact patch response.
</details>

<details>
<summary>10. What are the advantages of `ValidatingAdmissionPolicy` (CEL) over external admission webhooks?</summary>

1. **No network hop:** CEL is compiled and evaluated inside `kube-apiserver`, with no HTTPS call and no external Pod.
2. **No availability or bootstrap-deadlock risk:** a node drain, CNI blip or expired webhook certificate cannot block API writes.
3. **Parameterised reuse:** one policy binds to different namespaces through different bindings, parameters and `validationActions` (`Warn`, `Audit`, `Deny`).
</details>

<details>
<summary>11. What is `reinvocationPolicy: IfNeeded` on a mutating webhook, and why is it needed?</summary>

Mutating plugins run in sequence. If Mutator A applies security defaults to every container and runs before Mutator B, which injects a new sidecar, the sidecar misses A's defaults. `reinvocationPolicy: IfNeeded` makes the API server call a webhook again when a later mutator changed the object. This is why every mutating webhook must be idempotent.
</details>

<details>
<summary>12. Compare the three Pod Security Standards profiles and explain how PSA is configured on a namespace.</summary>

- **`privileged`:** unrestricted, for trusted system DaemonSets (`gpu-operator`, `cilium`, CSI).
- **`baseline`:** blocks known host escapes (`hostNetwork`/`hostPID`/`hostIPC`, `privileged: true`, `hostPath`, unsafe sysctls, arbitrary `capabilities.add`) with minimal impact on normal images.
- **`restricted`:** baseline plus `runAsNonRoot: true`, `allowPrivilegeEscalation: false`, `capabilities.drop: ["ALL"]` (only `NET_BIND_SERVICE` may be added), `seccompProfile: RuntimeDefault` or `Localhost`, and restricted volume types.

Configure per namespace with labels, in three modes (`enforce`, `audit`, `warn`):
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
The PSA plugin checks every existing Pod in every namespace and prints a `Warning:` per violation with Pod names and reasons (host namespaces, hostPath volumes), changing nothing in etcd.
</details>

<details>
<summary>14. Why do GPU RDMA training Pods (NCCL over InfiniBand/RoCEv2) conflict with `restricted` and strict `baseline`, and what is the clean fix?</summary>

GPUDirect RDMA needs `capabilities.add: ["IPC_LOCK"]` to pin memory. `restricted` forbids any added capability but `NET_BIND_SERVICE`, and `baseline` allows only the default capability list, which lacks `IPC_LOCK`. Making the whole tenant namespace `privileged` would also allow `hostPath: /` and `privileged: true`. Instead keep `hostNetwork: false` and `privileged: false`, forbid `hostPath` with Kyverno, Gatekeeper or a `ValidatingAdmissionPolicy`, and permit only `IPC_LOCK` through a custom policy.
</details>

<details>
<summary>15. Compare Kyverno and OPA Gatekeeper.</summary>

| Dimension | Kyverno | OPA Gatekeeper |
|---|---|---|
| **Policy language** | Kubernetes YAML patterns, JMESPath, CEL | **Rego** in `ConstraintTemplate` plus `Constraint` CRDs |
| **Validation and audit** | `Enforce`/`Audit` plus `PolicyReport` CRs | `deny`/`dryrun`/`warn`, violations in `Constraint.status` |
| **Mutation** | Strategic-merge and JSONPatch | `Assign`/`AssignMetadata` CRDs |
| **Generation** | **`generate`**: creates default `NetworkPolicy`, `ResourceQuota`, `LimitRange`, `RoleBinding` for new namespaces | None native |
| **Image verification** | **Built-in `verifyImages`** (Cosign, SLSA attestations, digest mutation) | Needs an external provider (`Ratify`, `Connaisseur`) |
</details>

<details>
<summary>16. Why does OPA Gatekeeper need a `Config` resource for policies like `K8sUniqueIngressHost`?</summary>

By default OPA only sees `input.review.object`, the single object being admitted, not other objects in the cluster. The `Config` resource with `spec.sync.syncOnly` (Namespace, Pod, Ingress) copies those objects into OPA's `data.inventory` cache, so Rego can check whether another Ingress already uses a hostname or read an annotation from a Namespace.
</details>

<details>
<summary>17. How do you safely roll out a new Gatekeeper `Constraint` (`K8sAllowedRepos`) on a live cluster?</summary>

1. Apply the `ConstraintTemplate` and the `Constraint` with **`spec.enforcementAction: dryrun`** (or `warn`).
2. Wait for `gatekeeper-audit` to scan existing resources; it fills `status.totalViolations` and `status.violations` and exports the `gatekeeper_violations` metric.
3. Work with teams to fix every listed violation until `totalViolations: 0`.
4. Switch `enforcementAction` to **`deny`**.
</details>

<details>
<summary>18. How does Kyverno's `verifyImages` with `mutateDigest: true` prevent the mutable-tag time-of-check/time-of-use attack?</summary>

If admission verifies the signature of `trainer:v1` but the Pod keeps the tag, an attacker who later overwrites `:v1` gets an unsigned image pulled on the next reschedule. `mutateDigest: true` rewrites `spec.containers[].image` to the verified immutable digest (`trainer:v1@sha256:4a8c...`), so kubelet pulls only the exact signed bytes.
</details>

<details>
<summary>19. How does cert-manager's `cainjector` prevent `x509: certificate signed by unknown authority` on webhooks and `APIService`s?</summary>

Each webhook configuration and `APIService` has `clientConfig.caBundle`, the CA the API server uses to verify the webhook's TLS certificate. Annotate it with **`cert-manager.io/inject-ca-from: <namespace>/<certificate-name>`**; `cainjector` watches the generated Secret and patches `caBundle` whenever the CA or certificate rotates.
</details>

<details>
<summary>20. Why must a multi-tenant GPU cluster deny `spec.nodeName` on tenant-submitted Pods?</summary>

A Pod created with `spec.nodeName` set skips `kube-scheduler` and binds straight to that node, bypassing taints and tolerations (so it can land on system nodes or other teams' reserved nodes), node affinity and `nodeSelector`, and Kueue or Volcano admission and `NodeResourcesFit` checks. Always deny user-set `spec.nodeName` with a `ValidatingAdmissionPolicy`, Kyverno or Gatekeeper rule.
</details>

## 5.25 Troubleshooting Kubernetes from the node: crictl, nsenter, tcpdump and ip

### 1. Method

![Node-level Kubernetes troubleshooting](/img/linux-prelims/k8s-node-troubleshooting.jpg)

*Figure: Symptom to layer method with kubectl, crictl, nsenter, tcpdump and ip toolkits.*

A failing workload rarely tells you where the fault is, so first measure how wide the failure is: one pod, one node, one namespace, or the whole cluster. The diagram below turns that scope into a choice of layer, and each layer has its own first checks.

Scope comes first because it cuts the list fastest. If only one pod fails, suspect that pod, its app or its node. If every pod on one node fails, suspect the node. If failures began right after a deploy, suspect the deploy. Then pick the layer the symptom points to, form a hypothesis, and run the cheapest test that separates it from the alternatives, often a single command.

Principles to keep at every step:

1. **Scope first.** One pod, a replica set, all pods on one node, all pods in one zone, or everything after a change? Differences between failing and healthy instances are the most informative clue.
2. **Observe before you change anything.** Capture `describe`, logs, events, metrics, `crictl` and `dmesg` before restarting; a restart destroys previous logs, process state and stuck I/O.
3. **Bisect the path.** Test each hop alone: pod IP vs Service IP vs DNS name, same node vs cross-node, pod namespace vs host namespace, inside vs outside the cluster.
4. **Change one thing at a time**, keep each change reversible, and note timestamps.
5. **Prefer reproducible minimal tests** (a netshoot pod, `curl`, `nc`, `dig`, `iperf3`, `fio`, `nccl-tests`) over theory.
6. **Keep symptom and cause apart.** `CrashLoopBackOff` is a symptom; the cause is in the logs or exit code. `OOMKilled` may be a leak, a limit that is too small, or `/dev/shm` pressure.
7. **Know the baseline.** What does healthy look like for latency, throughput and utilisation? Dashboards and a known-good benchmark (iperf, fio, NCCL) shorten diagnosis.
8. **Time-box and escalate with evidence.** Open-ended debugging drifts, and drift is expensive when GPUs sit idle.

### 2. kubectl toolkit

kubectl shows what the API server believes is true, which can lag behind reality. The commands move from a cluster overview to a single pod, then debugging, then API-level checks.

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

Reading `describe` comes down to events, state and exit code. Events run oldest to newest; a normal start reads Scheduled, Pulling, Pulled, Created, Started. Warnings such as FailedScheduling, FailedMount, Unhealthy, BackOff, Evicted and Killing show where it went wrong. If events end with FailedMount, the pod was scheduled and the image pulled, so the problem is the volume.

The State and Last State fields hold the exit code and reason:

- **137:** SIGKILL, which covers OOM kills.
- **143:** SIGTERM, a polite stop request.
- **1, 2:** application error.
- **126, 127:** command not executable or not found.

The Conditions list shows PodScheduled, Initialized, ContainersReady and Ready.

Pick a team-approved toolbox image (`netshoot`, `busybox`, or your own with `curl`, `dig`, `nc`, `tcpdump`, `iperf3`, `strace`, `perf`, `nvidia-smi`, `ibstat`) before the incident. Ephemeral containers need RBAC for `pods/ephemeralcontainers` and cannot be removed once added. `kubectl debug node/...` runs a privileged pod with host namespaces, so restrict it with RBAC and policy (5.16, 5.21) and clean it up afterwards.

### 3. Node-level toolkit

kubectl talks to the API server, which stores what should exist. The node is where things actually run, so packets, namespaces and runtime state need node-level tools.

#### 3.1 Container runtime state (crictl / ctr)

```bash
crictl pods; crictl ps -a; crictl images
crictl inspectp <pod-id> | jq '.status.network, .info.runtimeSpec.linux.namespaces, .info.cgroupPath'
crictl inspect <ctr-id> | jq '.info.pid, .status.state, .status.exitCode, .status.reason, .info.runtimeSpec.mounts, .info.runtimeSpec.linux.resources'
crictl logs --tail 100 <ctr-id>; crictl stats; crictl exec -it <ctr-id> sh
crictl pull <image>; crictl rmi <id>; crictl imagefsinfo; crictl info | jq '.config.containerd'
journalctl -u kubelet -u containerd --since "-30 min" | grep -E "error|fail|timeout|oom" -i | tail -50
ctr -n k8s.io tasks ls; ctr -n k8s.io containers info <id>
```

Kubernetes names things by pod and container; the node knows them by directory and ID. For pod `trainer-0` in namespace `training`, logs live in `/var/log/pods/<ns>_<name>_<uid>/`, the runtime has its own container ID (`kubectl get pod -o jsonpath='{.status.containerStatuses[0].containerID}'` returns `containerd://<id>`), and the process table has a host PID for the container's main process. Use `--name` and `--namespace` filters on `crictl pods` to narrow the list.

#### 3.2 Namespaces: nsenter, lsns, unshare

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

`nsenter -n` runs host tools inside the pod's network namespace, so the image does not need `tcpdump`, `ip`, `ss` or `curl`, and the host binaries stay under your control. `nsenter -m` shows the container filesystem as the container sees it, the right view when a file looks missing in the pod but present on the node. `-a` enters every namespace and changes the root filesystem too, so only the host's trusted tools should run in that context.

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
ibstat; ibv_devinfo; rdma link; ibdev2netdev; perfquery; ib_write_bw -d mlx5_0 <peer>   # RDMA (Part 12)
```

To test pod connectivity, work from the client pod in a fixed order: DNS first, then the ClusterIP, then a specific backend pod IP (which bypasses kube-proxy). Then repeat from the node in the host namespace and from inside the pod namespace. Capture packets on the client veth, the node uplink and the server veth to see where they disappear. Then check policy counters (`iptables -L -nv`, `cilium monitor --type drop`, `hubble observe --verdict DROPPED`), conntrack (`conntrack -E`), MTU, and ARP/neighbour state.

Example: if a lookup by name fails but the ClusterIP answers, the fault is DNS. If the ClusterIP fails but a backend pod IP works, suspect kube-proxy or the Service rules. The last test that fails points at the broken layer.

#### 3.4 Storage and filesystem

Start with the mount, then the filesystem, then I/O latency. A missing, read-only or hung mount blocks the app before it reads a byte.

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

`findmnt` shows whether the volume is mounted where the pod expects. `df` and `df -i` show whether the filesystem is full by bytes or inodes. `dmesg` shows kernel I/O errors; `iostat` and `fio` measure latency. The `D` state in `ps` means a process is waiting on I/O and cannot be interrupted even by a kill: the classic sign of a hung network mount.

#### 3.5 Processes and performance

Sample CPU, memory and I/O first, then stacks, then cgroup limits: broad to narrow.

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

`top -H` and `pidstat` show which threads are busy; `perf` shows which code burns time; `strace` shows the system calls (and slows the process, so use it with care); `py-spy` and `gdb` show where the code sits (`py-spy` reads from outside, so it is safe for Python); cgroup files show whether the kernel is throttling the process; the kernel log shows whether it killed anything.

### 4. Failure playbooks

![Kubernetes failure playbooks](/img/linux-prelims/k8s-failure-playbooks.jpg)

*Figure: Symptom, check and fix for common Kubernetes failures.*

In each case an event or log names the layer, and that layer's checks confirm it.

#### 4.1 Pod Pending

Pending means the scheduler has not placed the pod, so the problem is before the node.

1. Read the `FailedScheduling` message in `kubectl describe pod`; it counts the nodes by rejection reason.
2. **Resource:** for `Insufficient nvidia.com/gpu`, check `kubectl describe nodes | grep -A8 Allocated`, fragmentation (free GPUs spread across nodes in pieces too small for the pod), taints, device plugin health and pending Kueue admission (`kubectl get workload`).
3. **Placement:** relax affinity, selectors, taints or topology spread, or fix labels. A label typo looks exactly like a capacity problem.
4. **Volume:** unbound PVC, zone conflict or attach limits (5.17).
5. **Quota:** `exceeded quota` at creation rejects the pod rather than leaving it Pending. A Kueue job that is not admitted leaves no pods at all.
6. **Scheduler:** check its logs, the leader lease and API latency.

#### 4.2 `ContainerCreating` for a long time

The container is waiting for something, and the event names it.

- `FailedMount`: CSI or the volume. Check `kubectl get volumeattachment`, driver logs and `findmnt`.
- `FailedCreatePodSandBox`: CNI. Check `/etc/cni/net.d`, IPAM, MTU and runtime logs.
- `Pulling`: a large image is still downloading. Check registry bandwidth, `crictl images` and the mirror.
- `FailedAttachVolume`, device plugin allocation errors and `ErrImagePull` each point to their own layer.

#### 4.3 `CrashLoopBackOff`

Start with `kubectl logs --previous`, then let the exit code guide you:

- **137:** OOM kill or SIGKILL. Check `OOMKilled`, node pressure, and the memory limit against `/dev/shm` and page cache.
- **139:** segfault; image or driver mismatch, or a bad CUDA library.
- **126, 127:** entrypoint missing or not executable.
- **1, 2:** application error: config, missing secret or env var, a dependency that is down, a model path.
- **143:** SIGTERM, perhaps from a probe kill or eviction.

To reproduce, run `kubectl debug --copy-to` and override the command to `sleep infinity`. The copy keeps volumes, environment and labels but does not exit, so you can check mounts, env, DNS, `nvidia-smi` and permissions. Most mysterious crashes are a missing file or wrong path.

#### 4.4 Network and Service failures

Traffic passes through DNS, endpoints, rules and the datapath. Use the 5.10 flow (DNS, endpoints, rules, datapath, backend) with these extra checks:

- Pod egress to the Internet may depend on SNAT or a NAT gateway.
- Cross-node failures point to CNI, the underlay or MTU.
- Policy drops show up in Hubble or Calico.
- Conntrack exhaustion and `nf_conntrack` insert failures, kube-proxy not running on a node, stale IPVS entries, NodePort source IP and traffic policy.
- Ingress or gateway 502/504 (5.12); DNS 5 s delays (5.11).

Asymmetric routing with multiple NICs ties to reverse path filtering (`sysctl net.ipv4.conf.all.rp_filter`). Work from the first hop outward.

#### 4.5 Node `NotReady`

The control plane has stopped hearing the node's heartbeat. Run `kubectl describe node` for the reason, then on the node check:

- `systemctl status kubelet containerd`, `journalctl -u kubelet -n 200`
- disk under `/var/lib/kubelet` and `/var/lib/containerd`, `free -h`, `dmesg -T | tail`
- the kubelet client cert: `openssl x509 -in /var/lib/kubelet/pki/kubelet-client-current.pem -noout -dates`
- clock sync: `chronyc tracking`; API reachability: `curl -k https://<api>:6443/healthz`
- CNI readiness, PLEG (the kubelet's Pod Lifecycle Event Generator) and how quickly `crictl ps` answers

Usual causes: kubelet certificate expiry, a runtime hang, a full disk, OOM of system daemons, a NIC down, time skew, a firewall change. Confirm on the node before restarting, or the cause returns at the next busy hour.

#### 4.6 OOM and eviction

Separate the container's cgroup limit from the node's memory use. A container can be killed while the node has free memory (it hit its own ceiling), and a node can run short while every container stays under its limit.

For a pod, check `memory.events oom_kill`, the working set against the limit, and `df -h /dev/shm`. Page cache is counted but reclaimable, GPU pinned memory counts, and dataloader workers multiply per-process memory. Find leaks with `tracemalloc` or `memray`. For a node-level kill, `dmesg | grep -i 'out of memory'` names the victim and the constraint (`CONSTRAINT_MEMCG` or `CONSTRAINT_NONE`). Eviction shows as `Evicted`; reservations are in 5.9. Fix limits and requests, reserve system memory, reduce workers, and enforce Guaranteed QoS.

#### 4.7 Terminating pods that never finish

On the API side, check `deletionTimestamp` and `finalizers` in `kubectl get pod -o yaml`. A finalizer whose controller is dead holds the pod forever.

On the node, check whether the container still runs (`crictl ps`), look for a D-state process via `/proc/PID/stack` and `wchan` (NFS and Lustre hangs), stuck unmounts (`lsof +D`, `fuser -vm`), an unresponsive kubelet, a hung runtime shim, or failing CNI DEL. Fix the underlying I/O, then restart kubelet or the runtime. If the node is gone, `kubectl delete node`. Use `--force --grace-period=0` only as a last resort and only after confirming nothing can still write to RWO storage, or data can be corrupted.

#### 4.8 DNS issues

Test from inside the pod: `/etc/resolv.conf`, `dig @kube-dns`, and the search path (a long list slows every lookup). Then check CoreDNS pods, endpoints, logs and metrics, NodeLocal cache, upstream resolvers, conntrack races, a NetworkPolicy blocking UDP or TCP 53, and headless readiness (5.11).

#### 4.9 Storage problems

Use the 5.17 playbook for PVC Pending, Multi-Attach and FailedMount. For a full or read-only filesystem, check `dmesg` for remount-ro, then inodes and quotas. For slow I/O, use iostat, fio and backend metrics and look for D-state processes. Also consider a crashed CSI node plugin or a broken FUSE mount. Decide whether the volume is full, slow or unmounted before touching the workload.

#### 4.11 Control-plane slowness

Check API latency by verb and resource with `apiserver_request_duration_seconds`, then APF rejections, etcd fsync and database size, controller queue depth, webhook latency, noisy clients in audit logs, and node count and watch load (5.5). Fixes: throttle clients, repair webhooks, defragment etcd, or add resources.

#### 4.12 Cluster-wide incidents after change

When many things break at once, look for the change that landed just before: GitOps commits, Helm upgrades, node pool updates, certificate renewals, webhook or policy changes, CRD upgrades. Roll back the most recent risky change and compare working and failing zones or pools. Check shared dependencies too: DNS, registry, identity provider, storage backend, time source, license servers.

### 6. Evidence, communication and learning

Keep an incident log: a UTC timeline, observations, commands run, changes made, who did what, and the exact error strings.

Collect artifacts as you go: `kubectl get ... -o yaml` snapshots, `describe` output, pod logs (including `--previous`), node journals, `dmesg`, pcaps, metric links with time ranges, `nvidia-bug-report`, Hubble flows and audit log excerpts. For support cases add `kubectl cluster-info dump`, `sosreport` and vendor bundles.

Send status updates at fixed intervals, state the impact clearly, and give an ETA only when you have a basis for it.

The post-incident review is blameless: timeline, contributing factors (not one "root cause"), detection gaps, how well mitigation worked, and action items with owners for automation, alerts, guardrails, docs and tests. Turn recurring manual diagnosis into automated checks (preflight checks, node problem detector rules, health probes).

### 8. Common mistakes

- Restarting before diagnosing, or deleting a crashing pod instead of reading `--previous` logs; trusting `Running` and ignoring readiness and events.
- Debugging the application when the node, network or storage is at fault (or the reverse); testing only through Service names, which adds DNS, NAT and policy to the test.
- Running `tcpdump` only on the node's primary interface, which misses the veth and bridge hops.
- Changing several things at once, or leaving fixes undocumented.
- `kubectl delete pod --force` on stateful workloads, and removing finalizers without understanding the cleanup they do.
- Ignoring kernel logs (Xid, OOM, I/O errors).
- Leaving privileged debug pods and ephemeral containers running.
- Alerts without links to the playbook, dashboard and confirming command.

### 9. Interview angles

Answer out loud, in the order you would act, rather than listing every tool you know.

- "A pod is stuck in ContainerCreating. Walk me through diagnosing it."
- "A service is intermittently failing. How do you localise whether it's DNS, kube-proxy, CNI or the app?"
- "How do you capture traffic from inside a pod without tools in the image?" (`nsenter -n` from the node, ephemeral containers.)
- "A training job hangs after hours. What do you check?" (ranks, NCCL, Xid, `py-spy`, network counters, stragglers.)
- "A node goes NotReady intermittently. What are the likely causes and how do you confirm?"
- "What do exit codes 137, 139, 143 mean?"
- "How do you debug a distroless container?"
- "How do you run effective incident response and post-incident reviews?"

### Checkpoint questions (20)

<details>
<summary>1. Why is "restart the Pod / reboot the node first" an anti-pattern on a production GPU cluster, and what should you capture first?</summary>

A restart destroys the evidence: the Python and CUDA stacks of a deadlocked collective (`py-spy dump`, `gdb`), `/proc/$PID/stack`, and `conntrack` state vanish, and a repeat crash overwrites `kubectl logs --previous`. Capture first: `kubectl describe pod`, `kubectl logs --previous`, `py-spy dump` or `gdb` stacks if hung, `dmesg -T`, `journalctl -u kubelet -u containerd`, and `nvidia-bug-report.sh`, then drain or reboot.
</details>

<details>
<summary>2. Decode container exit codes 1, 126, 127, 137, 139 and 143, and explain the `128 + N` rule.</summary>

A process killed by signal N reports exit status `128 + N`.
- **1, 2:** application error; read `kubectl logs --previous`.
- **126:** command cannot execute (entrypoint lacks `chmod +x`, or wrong architecture such as `arm64` on `amd64`).
- **127:** command not found (bad entrypoint path or `$PATH`).
- **137** (`128+9`, SIGKILL): OOM killer (`OOMKilled`), a `livenessProbe` kill, or exceeding `terminationGracePeriodSeconds`.
- **139** (`128+11`, SIGSEGV): invalid memory access in a C/C++/CUDA library, corrupt shared memory, or CUDA driver/runtime ABI mismatch.
- **143** (`128+15`, SIGTERM): graceful shutdown signal from `kubelet`.
</details>

<details>
<summary>3. Compare the three modes of `kubectl debug`: ephemeral container, Pod copy and node debug.</summary>

- **Ephemeral container** (`kubectl debug -it <pod> --image=nicolaka/netshoot --target=<ctr>`): injected into the running Pod; shares its network and IPC namespaces and the target's PID namespace. Best for distroless or shell-less containers that are still running or hung.
- **Pod copy** (`--copy-to=<pod>-debug --container=<ctr> -- bash`): a clone with the same volumes, env and labels but an overridden command or image (`bash`, `sleep infinity`). Best for `CrashLoopBackOff` Pods that exit before you can `exec`.
- **Node debug** (`kubectl debug node/<node> -it --image=ubuntu`): a privileged Pod in the host network, PID and IPC namespaces with the node's root at `/host` (`chroot /host`). Best when SSH to the node is unavailable.
</details>

<details>
<summary>4. How do you run the host's `tcpdump`, `ss` or `ip` inside a Pod's network namespace without installing anything in the image?</summary>

On the Pod's node, get the host PID (`PID=$(sudo crictl inspect <container-id> | jq -r '.info.pid')`) and enter only the network namespace with `nsenter -t $PID -n`. You stay in the host's mount namespace, so host binaries run against the Pod's `eth0` and sockets:

```bash
sudo nsenter -t $PID -n ss -tnap
sudo nsenter -t $PID -n tcpdump -ni eth0 -nn port 8000
```
</details>

<details>
<summary>5. Why shouldn't you run `sudo nsenter -t $PID -a` on an untrusted tenant container?</summary>

`-a` includes `-m`, which switches the root filesystem to the container's. Commands like `bash` or `ls` then execute the tenant's binaries with your host root privileges, so a trojaned `/bin/bash` or `libc.so` gives the tenant root on the node. Use `-n` for the network namespace, or inspect `/proc/$PID/root/...` with trusted host binaries.
</details>

<details>
<summary>6. Walk through the four-hop bisection when Pod A cannot reach `http://vllm.serving.svc.cluster.local:80/health`.</summary>

From Pod A (or `nsenter -n` on its node), test in order:
1. **Same-node backend Pod IP** (`curl http://<pod-ip>:8000/health`). Fails: backend app, `ss -ltnp`, `targetPort`, local CNI or NetworkPolicy.
2. **Cross-node backend Pod IP.** Hop 1 works but this fails: cross-node CNI routing, overlay firewall (UDP 4789/6081, BGP 179), MTU.
3. **Service ClusterIP.** Pod IPs work but the ClusterIP fails: EndpointSlices (zero Ready, wrong selector or `targetPort`), kube-proxy or Cilium Socket-LB rules, conntrack exhaustion.
4. **Service DNS name.** ClusterIP works but the name fails: CoreDNS, `/etc/resolv.conf`, or an egress NetworkPolicy blocking port 53.
</details>

<details>
<summary>7. After an OOM kill, what is the difference between `CONSTRAINT_MEMCG` and `CONSTRAINT_NONE` in `dmesg`?</summary>

- **`CONSTRAINT_MEMCG`** (with `oom_memcg=/kubepods.slice/...`): the container hit its own cgroup limit (`resources.limits.memory`, `memory.max`) even though the node may have free RAM. Raise `limits.memory` (remember `/dev/shm` counts toward `memory.current`) or fix the leak.
- **`CONSTRAINT_NONE`:** the whole host ran out of RAM. Set `kubeReserved`, `systemReserved` and `evictionHard` (`memory.available`) in the `KubeletConfiguration` so kubelet evicts Pods before the kernel kills system daemons.
</details>

<details>
<summary>8. How do you inspect a hung PyTorch process and its C++/CUDA/NCCL threads without restarting the Pod?</summary>

Get the host PID with `crictl inspect`, then:
1. `sudo py-spy dump --pid $PID` reads the interpreter from outside and shows the exact `.py` line (a stop in `dist.all_reduce()`, `DataLoader.__next__()`, an S3 download).
2. For native threads: `sudo cat /proc/$PID/task/*/stack` and `wchan` give the kernel sleep stack, and `sudo gdb -p $PID -batch -ex 'thread apply all bt'` shows whether threads sit in `ncclKernel_AllReduce`, `ibv_poll_cq`, `epoll_wait` or `pthread_mutex_lock`.
</details>

<details>
<summary>9. A Pod has been `Terminating` for 30 minutes. How do you find out why, from the API server and from the node?</summary>

API side: `kubectl get pod <p> -o yaml`. Is there a `metadata.finalizers` entry waiting on a dead controller? Is the node NotReady so `kubelet` cannot confirm the container died?

Node side: `crictl ps -a | grep <pod>` shows whether the container still runs. Look for D-state processes with `ps -eo pid,stat,wchan:30,cmd | awk '$2 ~ /D/'` and `sudo cat /proc/$PID/stack`. A process stuck in `nfs_wait_on_request` or `ll_file_io_generic` (Lustre) cannot be SIGKILLed until the storage recovers or the mount is lazily unmounted (`umount -l`) or the node rebooted. Check `journalctl -u kubelet` for `UnmountVolume ... device or resource busy` and find open files with `sudo lsof +D /var/lib/kubelet/pods/<uid>`.
</details>

<details>
<summary>10. What does `ss -tin dst <peer-pod-ip>` show when debugging slow pod-to-pod TCP throughput?</summary>

The kernel's live TCP state per socket: `rtt:<ms>/<var>`, `cwnd` and `ssthresh` (congestion window and slow-start threshold), `retrans:<current>/<total>`, `send`, `pacing_rate`, `delivery_rate`, and the active algorithm (`bbr` or `cubic`). Rising `retrans` with a collapsing `cwnd` proves packet loss or MTU blackholing on the path.
</details>

<details>
<summary>11. How do you check for packet drops from `conntrack` exhaustion or socket listen-queue overflow?</summary>

On the node, run `conntrack -S` and `dmesg | grep conntrack`; check `insert_failed` and `drop`, and compare `/proc/sys/net/netfilter/nf_conntrack_count` with `nf_conntrack_max`. Then `nstat -az | grep -E 'ListenOverflows|ListenDrops|TcpExtTCPSynRetrans'`. If `TcpExtListenOverflows` or `ListenDrops` keeps climbing inside the Pod's namespace (`nsenter -t $PID -n nstat -az`), the application's `listen()` backlog (capped by `somaxconn`) is overflowing because the server accepts too slowly or is CPU-throttled.
</details>

<details>
<summary>12. Why does a multi-NIC GPU Pod (CNI `eth0` plus Multus `net1..net8`) silently drop incoming packets on `net1`, and which sysctl fixes it?</summary>

Reverse path filtering. With `net.ipv4.conf.all.rp_filter=1` (strict), a packet arriving on `net1` from `192.168.50.20` is dropped if the Pod's routing table would send the reply out `eth0` (the default route), because the kernel treats it as spoofed. The `IPReversePathFilter` counter in `nstat -az` records it. Set `rp_filter` to `2` (loose) or `0` on multi-homed interfaces, or add explicit subnet or policy routes per secondary interface.
</details>

<details>
<summary>13. A GPU Pod is `Running` and `nvidia-smi` works on the host, but in the Pod it returns `command not found` or `Failed to initialize NVML: Driver/library version mismatch`. Diagnose both.</summary>

**Case 1 (missing or `No devices were found`):** check the Pod requests `resources.limits["nvidia.com/gpu"]`; without it kubelet never calls the device plugin and the runtime injects no `/dev/nvidia*` or `nvidia-smi`. Check the RuntimeClass (`nvidia`) or default containerd runtime uses the `nvidia-container-runtime` hook or CDI, and inspect devices with `crictl inspect <ctr-id> | jq '.info.runtimeSpec.linux.devices'`.

**Case 2 (version mismatch):** either the host kernel module `nvidia.ko` was upgraded (for example by an unattended `apt-get upgrade`) without reloading the module and restarting Pods (`cat /proc/driver/nvidia/version` shows the loaded version), or the image bind-mounted a mismatched `libnvidia-ml.so` or `libcuda.so` via `LD_LIBRARY_PATH`, shadowing the host library.
</details>

<details>
<summary>14. Why does a multi-node PyTorch job hang in `dist.init_process_group("nccl")` right after `NCCL INFO Bootstrap : Using eth0:10.244.1.15`, and how do you debug it?</summary>

NCCL builds a TCP bootstrap ring over `NCCL_SOCKET_IFNAME`, then exchanges RDMA queue-pair and GID information to connect the data plane, using dynamic ephemeral ports. The hang is in the step after bootstrap. Re-run with `NCCL_DEBUG=INFO` and `NCCL_DEBUG_SUBSYS=INIT,NET,ENV` to see where initialisation stops. Common causes:
- A NetworkPolicy or host firewall allows `MASTER_PORT` (29500) but blocks the ephemeral TCP ports NCCL opens between rank pairs.
- NCCL picks a non-routable interface (`docker0`, `lo`, an unconfigured `net1`) because of a wrong `NCCL_SOCKET_IFNAME` or `NCCL_IB_HCA`.
- On RoCEv2, a wrong `NCCL_IB_GID_INDEX` (usually `3` for IPv4 RoCEv2) points at a RoCEv1 GID and queue pairs time out across L3 switches.
- A too-small `/dev/shm` (64 MiB default) or a missing `IPC_LOCK` capability (`ulimit memlock`).
</details>

<details>
<summary>15. How do you check whether a GPU's PCIe link has downtrained (for example Gen5 x16 to Gen3 x4)?</summary>

```bash
nvidia-smi --query-gpu=index,gpu_bus_id,pcie.link.gen.max,pcie.link.gen.current,pcie.link.width.max,pcie.link.width.current --format=csv
sudo lspci -vv -s <bus_id> | grep -E 'LnkCap:|LnkSta:|AER'
```

`LnkCap` is the maximum the link can reach, `LnkSta` what it negotiated. If `LnkCap` says `32GT/s, x16` but `LnkSta` says `8GT/s (downgraded), x4 (downgraded)`, the riser or slot has a signal-integrity problem: cordon the node for hardware repair.
</details>

<details>
<summary>16. What is the PyTorch/NCCL Flight Recorder, and how does it diagnose hangs on 1,000-GPU jobs?</summary>

When one rank hangs, the other 999 wait and time out (`Watchdog caught collective operation timeout`), and the log does not show who caused it. With `TORCH_NCCL_TRACE_BUFFER_SIZE=2000` and `TORCH_NCCL_DUMP_ON_TIMEOUT=1`, each rank keeps a ring buffer of recent collectives (sequence number, type, tensor size, start and end times) and dumps it on timeout. The culprits are the ranks that never entered the stalled sequence (stuck earlier in a data loader, checkpoint write or custom kernel); the victims entered it and waited.
</details>

<details>
<summary>17. How do you tell whether kubelet's PLEG or `containerd` flipped a node to `NotReady`?</summary>

Look in `kubectl describe node` or `journalctl -u kubelet` for `PLEG is not healthy: pleg was last seen active 3m12s ago; threshold is 3m0s`. Then time CRI calls: `time sudo crictl ps` and `time sudo crictl pods`. If they hang or take over 10 s, containerd is overloaded or hung, often blocked on slow disk I/O in `/var/lib/containerd` during image unpacking, or on a `runc` shim in D state. Check `journalctl -u containerd`, `iostat -xz 1` and `/proc/pressure/io`.
</details>

<details>
<summary>18. How do `kubectl attach`, `cp` and `port-forward` help debug a container with no shell and ephemeral containers disabled?</summary>

`kubectl attach -it <pod> -c <ctr>` connects your terminal to PID 1's stdin, stdout and stderr with no shell needed. `kubectl port-forward pod/<pod> 8080:8080` tunnels a local port through the API server to the Pod's port, reaching debug endpoints a Service does not expose (`/debug/pprof/`, `/metrics`, `/healthz`). `kubectl cp` copies files in or out.
</details>

<details>
<summary>19. What generates an official NVIDIA diagnostic bundle on a GPU node, and what does `kubectl cluster-info dump` collect?</summary>

`sudo nvidia-bug-report.sh` writes `nvidia-bug-report.log.gz` (`nvidia-smi -q`, kernel Xid logs, `lspci -vvv` topology, NVLink status, Fabric Manager logs, driver parameters); NVIDIA support and RMA tickets require it. `kubectl cluster-info dump --namespaces kube-system,gpu-operator,training --output-directory=./incident-bundle` exports nodes, events, Pod descriptions and container logs for the named namespaces.
</details>

<details>
<summary>20. What are the core elements of a blameless post-incident review after a major GPU cluster outage, and how should action items be structured?</summary>

1. **Impact summary:** outage duration, GPU-hours lost, teams and SLOs affected, achieved RTO and RPO.
2. **UTC timeline:** trigger, first alert, on-call acknowledgment (time to detect), the layer isolated, mitigation (time to restore) and full recovery.
3. **Contributing factors** via Five Whys across systems, not blame: why the bug happened, why validation missed it, why detection and mitigation took as long as they did.
4. **Action items** grouped as Prevent, Detect and Mitigate. Turn each recurring manual diagnostic command into an automated preflight gate, a node-problem-detector rule, an admission policy, or a runbook link in the alert annotation.
</details>
