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

A node that will not join the cluster, or one that a GPU fault has just taken offline, is where the lifecycle matters most. The diagram below shows every state a node moves through, from creation to decommissioning. Notice that a failed validation sends the node to repair instead of into service.

Read the diagram as a path with a side exit. A node moves forward from a bare machine to a Ready node that takes work. It can leave the path for maintenance or repair, but it must come back through validation before it takes work again. The side exit to quarantine is the one that protects your jobs. A node that fails its checks never reaches the state where a job can land on it.

#### Joining nodes safely

Joining a node is a short routine you should follow every time. The steps below keep a half-configured node away from your workloads.

1. Build the node from a **golden image** or a configuration-managed baseline (4.17). The baseline covers the kernel, NVIDIA driver, container toolkit, OFED, sysctls, kubelet config and node-level agents. A golden image is a known-good disk image that every node starts from, so that no two nodes drift apart from the first boot.
2. Join the node with a **bootstrap taint**, such as `node.example.com/validating=true:NoSchedule`, so nothing lands on it yet. Then add labels for the pool, rack, NVLink domain, GPU model, firmware versions and owner. The labels let you find the node later, when something goes wrong in the middle of the night
3. Run the **health gates** with a Job, a DaemonSet or external tooling. The gates include `dcgmi diag`, an NCCL all-reduce on the node and across its rack, `ib_write_bw` between peers, and disk and network checks (4.17, Part 17). Remove the taint only when every gate passes. An operator or controller can do this automatically (5.32).
4. Record the asset tag, serial number and BMC address in labels, annotations or an inventory such as NetBox. Then an operator can trace a node back to its hardware (Part 7).
5. Prefer **immutable nodes**. Replace a node rather than patching it in place, by re-imaging through BMC or PXE or by recreating the VM. In-place changes drift over time, and a drifted node is hard to trust.

#### Draining and maintenance

Taking a node out of service follows a fixed order. Cordon the node so no new pods arrive. Drain it to evict the pods already there. Check what remains, do the work, and then uncordon the node once validation passes. The order matters. If you skip the cordon, the scheduler can place a new pod on the node while you are draining it.

```bash
kubectl cordon gpu-node-17                          # stop new pods
kubectl drain gpu-node-17 --ignore-daemonsets --delete-emptydir-data --grace-period=600 --timeout=30m --pod-selector='!batch-critical'   # evict respecting PDBs
kubectl get pods -A -o wide --field-selector spec.nodeName=gpu-node-17      # what's left
# ... maintenance (OS update, driver update, hardware swap) ...
kubectl uncordon gpu-node-17                        # after validation
```

The drain is careful by design. It uses the Eviction API, so it respects PDBs and blocks when a budget does not allow the eviction. A PDB, or PodDisruptionBudget, is a rule that says how many replicas of an app may be down at the same time. The drain also honours `terminationGracePeriodSeconds`, which is how long a pod gets to shut down cleanly. It skips DaemonSet pods when you pass the flag. It refuses unmanaged pods, which have no controller, unless you add `--force`. It also refuses pods that use local storage, unless you add `--delete-emptydir-data`. Each refusal protects you from a surprise. The drain stops and tells you why, instead of quietly deleting data or a workload nobody will restart.

Training jobs need more care than web workloads. A web pod can be killed and a new one started a second later, but a training job may have run for days. The platform should first ask the job to checkpoint, using a signal or an annotation. A checkpoint is a saved copy of the model and its training state, so the job can restart from that point. Only after the checkpoint completes should it drain the node, and then the operator restarts the job elsewhere. Sequence the drains by rack or failure domain, and keep capacity headroom. Never drain more than N% of a pool at once. Node maintenance operators, cluster-autoscaler hooks or CAPI rolling updates can automate this. If you want evictions to follow toleration seconds, use `NoExecute` taint-based maintenance (`node.example.com/maintenance:NoExecute`).

You can picture the difference with two kinds of work. A web server is like a cashier in a shop. If the cashier leaves, the next cashier takes over the till, and customers barely notice. A training job is more like a long chemistry experiment. If someone stops it halfway through, the result is lost unless the experiment has been recorded at each step. Draining the node is the same act in both cases, but the cost of the interruption is very different.

Here is the sequence in plain steps, for a training job on a node that must go down for a driver update. First, the platform marks the job as needing a checkpoint. Second, the job writes its state to shared storage and says it is done. Third, the platform drains the node, so the job's pods stop and release the hardware. Fourth, the job scheduler starts the job again on a healthy node, and the job loads the checkpoint it just wrote. The job loses only the work done since its last checkpoint, which is why checkpoint frequency is a business decision as well as a technical one.

Drains fail in predictable ways. A PDB can block the drain, so adjust the budget or scale up first. Pods with finalizers can hold the process up. `Terminating` pods can get stuck on an unmount (5.8). StatefulSet pods may need their volumes detached (5.17). Long checkpoints can run past their timeouts, and nodes that run only DaemonSet pods still need attention. When a drain hangs, look at the blocker first. Then decide whether to fix it or to wait.

Work through a stuck drain the same way each time. Read the output of the drain command, which names the pod or budget that is blocking it. Check whether the blocker is a PDB, a finalizer, a stuck volume or a bare pod. Fix the cause, and then run the drain again. Resist the urge to add `--force` or to delete the pod by hand before you know why it is stuck, because the pod may be holding a lock or a checkpoint that you need.

#### Replacing and decommissioning

Some faults mean the node is finished. A GPU that falls off the bus, Xid 79, ECC errors, NVLink down, an IB link flap, or an SSD failure all fall into this group. Such a node should be **automatically cordoned and drained**, labelled with the fault, and routed to repair (5.32, Part 17). Automation matters here because a person may be asleep when the fault appears.

To decommission a node, drain it first. After power-off, or after removal from the cloud, delete the Node object with `kubectl delete node`. Then clean up the PV attachments and remove the node from monitoring, inventory and DNS. If BCM or Slurm shares the node, update them too. Re-provision from images rather than reusing disks that still hold old kubelet state. Old state can make a reused disk look healthy while it still carries the wrong configuration.

### 6. Observability, SLOs and on-call

Your on-call engineer gets paged at night because training jobs have stopped starting. Good observability tells them, in minutes, whether the fault is in the control plane, a node, the GPUs or the network. The table below lists the minimum signals to watch at each layer. Scan it by layer, and check that each layer has at least one signal you can alert on.

#### What to monitor (minimum viable)

| Layer | Signals |
|---|---|
| Control plane | API availability/latency/error rate, etcd health (fsync, DB size, leader changes), scheduler pending pods and latency, controller queue depth, admission webhook latency |
| Nodes | Ready status, pressure conditions, kubelet/containerd health, PLEG, disk/inode/PID usage, CPU/memory, network errors, kernel logs (Xid, ECC, OOM), time sync |
| GPUs | DCGM metrics (utilisation, memory, power, temperature, clocks, throttle reasons, ECC, XID, NVLink errors, PCIe replay), health checks results, per-pod attribution |
| Network | CNI health, DNS latency/errors, conntrack, IB/RoCE link state, congestion (PFC/ECN) counters (Part 12) |
| Storage | PVC usage, CSI errors, attach/mount latency, filesystem throughput/latency (Part 13) |
| Workloads | Job success/failure/restart rates, time in queue, startup latency, checkpoint age, training throughput (tokens/s), inference latency/error/SLO burn |
| Platform | Pending reasons, quota usage, GitOps sync status, certificate expiry, backup success, upgrade progress |

Read the table from the bottom up when you are debugging. Platform signals tell you whether a change went wrong. Workload signals tell you what users feel. The lower layers, such as nodes, GPUs and network, tell you where the fault sits.

Here is a worked walkthrough of a night page. The alert says that training jobs are not starting. First, check the platform row, to see whether a change went out in the last hour. Next, check the workload row, to see whether the queue is stalled or the jobs start and then fail. Then check the GPU and node rows, to see whether the pods have anywhere to run. Last, check the control plane row, because a slow API server can stop everything before any pod is created. Working in that order keeps you from chasing a GPU problem when the real fault is a bad rollout.

The usual stack is Prometheus (kube-prometheus-stack) with Alertmanager and Grafana. Loki or Elastic handles logs, and OpenTelemetry handles traces. The DCGM exporter, node problem detector, kube-state-metrics and blackbox probes feed the stack. For long-term storage, choose Thanos, Mimir or VictoriaMetrics. Details are in 5.24 and Part 17.

#### SLOs

An SLO, or service level objective, is a target for something a user actually feels. Define them as user-facing objectives: *job start latency* (p95 time from admission to running), *inference availability and latency*, *platform API availability*, *node repair time*, *checkpoint success*, and *GPU health fraction*. Set an error budget for each. The error budget is the amount of failure the target still allows, so a team knows how much risk it can take this month.

A simple way to choose an SLO is to ask what a user would notice. A data scientist does not care whether one GPU is hot. They do care that their job sat in the queue for an hour. Build your SLOs from the second kind of question, and let the node and GPU signals serve as the evidence when an SLO is at risk.

Page someone only for symptoms that threaten an SLO, such as the API being down, many nodes NotReady, a stalled queue, or inference SLO burn. Send everything else to a ticket. A single failed fan on one node is a ticket. A stalled queue for every team is a page.

#### Runbooks (examples to write and test)

Write a runbook for each failure you expect, and test it before you need it. A runbook is a step-by-step page that tells the on-call engineer what to check first, what to change and when to call for help. These eight are the starting set.

A good runbook reads like a checklist written for someone who is tired and under pressure. Each step should name one command or one check. Each step should say what a good result looks like and what to do if the result is bad. A runbook that depends on the author being present is not finished.

1. For a node that is NotReady or a GPU that fell off the bus, cordon the node, collect `nvidia-bug-report`, `dmesg` and a DCGM diag, drain it, reboot or reset it, and escalate to hardware if the fault stays.
2. For high API server latency, check APF, etcd fsync, noisy clients and webhooks (5.5).
3. For etcd quorum loss or a restore, follow 5.20.
4. For pending GPU pods, work through the pending-reason decision tree (5.18).
5. For a training job that is stuck or hung, look at collective timeouts, NCCL debug output, node health, and rank isolation (Part 14).
6. For a DNS failure, CNI IPAM exhaustion, certificate expiry or an image registry outage, use 5.11, 5.13, 5.21 and 5.1.
7. For a failed rolling upgrade, roll back as described in 5.20.
8. For a security incident, follow the isolation procedures for a compromised pod or credential (Part 18).

#### Change management

Sort every change into one of three classes: standard (pre-approved), normal, or emergency. A standard change is one you have done many times and that carries little risk. A normal change needs a review before it happens. An emergency change skips the wait, but it still gets written up afterwards. Use progressive delivery for cluster changes, starting with canary clusters or pools. Freeze changes around key training runs, and keep a change calendar that users can see. Announce node drains in advance. Feed each post-incident review back into automation and alert tuning, so the same outage does not come back in a new form.

### 10. Common mistakes

Watch for these as you plan, because most of them show up later as outages.

- Choosing self-managed Kubernetes without staff for upgrades, etcd, certificates and security patching. The opposite mistake is choosing a managed service when you need features the provider does not expose.
- Running one giant cluster with no isolation, or dozens of tiny clusters with no fleet management.
- Patching nodes in place and letting them drift, or sending workloads to nodes that have not passed a validation gate.
- Draining everything at once, with no PDBs or no checkpoint coordination.
- Treating add-on versions casually, and upgrading Kubernetes without checking driver, CNI and operator compatibility.
- Running without a capacity model. Teams then learn about shortages from user complaints, and idle GPUs go unmeasured.
- Suffering alert fatigue from paging on node-level noise, while missing alerts on the user-facing SLOs.
- Having no tested runbooks and relying on tribal knowledge.
- Treating the management cluster casually, with no backups of its GitOps or CAPI state.
- Ignoring hardware reality. Spare nodes are missing, and repair workflows are not automated.

### 11. Interview angles

Expect questions like these in a design interview. Each one can be answered with the material above. Practise saying the answer out loud, because the interviewer wants to hear your reasoning as much as the result.

A strong answer in an interview names the trade-off first, then gives your reasoning, and then says what you would measure to check the decision later. Interviewers rarely expect one perfect answer. They want to see that you can weigh the options with care.

- Managed or self-managed Kubernetes for a GPU training platform: how do you decide?
- One cluster or many? How do you decide where the cluster boundaries go?
- Walk me through safely maintaining 500 GPU nodes, covering patching, drains and validation.
- How do you manage capacity and prevent idle GPU waste?
- How do you keep add-ons and the GPU stack consistent across clusters?
- What do you monitor in a GPU Kubernetes platform, and what do you page on?
- What is Cluster API, and when is it useful?
- How do you handle a node with a failing GPU automatically?

### Summary

Start by looking at the managed services and existing installers you could use, whether free or licensed, before you build anything. Keep automation as the guiding principle for every system you build. Work through the architecture and topology questions, especially the uncommon requirements. Map the infrastructure dependencies and fold them into your deployment process. Decide how you will manage the machines that make up your clusters, and understand the containerized components that form the control plane. Build consistent patterns for installing add-ons. Version your platform, and set up day-2 management and upgrade paths before production workloads arrive.

### Checkpoint questions (20)

<details>
<summary>1. In *Production Kubernetes* Chapter 2, at what worker-node counts should you move from colocated (stacked) `etcd` to dedicated `etcd` machines, and why shouldn't you put a load balancer between `kube-apiserver` and `etcd`?</summary>

- **Worker-node thresholds (*Production Kubernetes* Chapter 2):**
  - **$\le 50$ worker nodes:** Colocated (stacked) `etcd` on the control-plane nodes is generally enough.
  - **$> 50$ worker nodes:** Strongly consider moving `etcd` onto dedicated hosts. That way, CPU and memory bursts from `kube-apiserver` and `kube-controller-manager` cannot starve `etcd`.
  - **$> 200$ worker nodes:** Plan for a **dedicated 3- or 5-node `etcd` cluster**, with dedicated local NVMe storage from Day 1.
- **Why no load balancer between `kube-apiserver` and `etcd`:** The `etcd` Go client library is embedded inside `kube-apiserver`, and it knows the cluster's topology and Raft leadership. You give it the full list of member URLs (`--etcd-servers=https://etcd1:2379,https://etcd2:2379,https://etcd3:2379`). It then keeps health-checked gRPC streams open to every member and routes writes to the leader. If the leader fails, it fails over at once. An intermediate TCP load balancer would add latency and a single point of failure.
</details>

<details>
<summary>2. In *Production Kubernetes* Chapter 2, what is the \"Characteristic-Based\" node pool vs. \"Role-Based\" node pool difference, and what are the CPU:Memory ratios of `C5`, `M5`, and `R5` shapes?</summary>

- **Characteristic-based node pool:** Nodes are grouped by hardware profile. Workloads with specific resource ratios or accelerators then bin-pack cleanly, without stranding resources.
  - **Compute-optimized (`C5`):** **`1 vCPU : 2 GiB RAM`**
  - **General-purpose (`M5`):** **`1 vCPU : 4 GiB RAM`**
  - **Memory-optimized (`R5`):** **`1 vCPU : 8 GiB RAM`**
  - **GPU-accelerated (`P4d`/`P5`, `A3`, `HGX`):** 8 GPUs plus high-bandwidth RDMA NICs.
- **Role-based node pool:** The pool is dedicated to one operational tier, marked with taints and `nodeSelector`s. This isolates the blast radius and keeps noisy neighbors apart. Examples are a `system` pool for CoreDNS, monitoring and operators, and a dedicated `ingress` or `edge` pool.
</details>

<details>
<summary>3. Compare \"One Large Shared Cluster\" vs. \"Cluster-per-Workload-Class (Training vs. Inference)\" for a 1,000-GPU AI platform.</summary>

- **One Large Shared Cluster:** This maximizes GPU pooling and borrowing. Inference can burst into training GPUs during peak daytime traffic, and batch training can use those GPUs overnight through Kueue cohorts. You also have only one control plane to upgrade. The drawback is that a bad CRD or webhook, or a control-plane upgrade, hits training and live production inference at the same time.
- **Cluster-per-Workload-Class (a dedicated production inference cluster plus a large shared training cluster):** Inference gets its own SLOs, security boundaries and `KubeletConfiguration`. Inference runs with `single-numa-node` and strict `PDB`s, while training runs with `best-effort` and gang scheduling. A 2,000-pod training burst therefore never affects production inference tail latency.
</details>

<details>
<summary>4. Why must a newly provisioned or repaired GPU node join the cluster with a `validating` taint (`node.example.com/validating=true:NoSchedule`), and what five checks must pass before the taint is removed?</summary>

A new or repaired GPU node that joins untainted is a problem. `kube-scheduler` can place production training Pods on it **within milliseconds of `Ready=True`**. That can happen before the GPU device plugin has finished initializing, or while the node has a degraded PCIe link, a bad InfiniBand cable, or a missing NVMe mount. The job then crashes straight away, which is why such a node is called a "blackhole node."

The bootstrap `validating` taint keeps workloads away until the node is proven. An automated validation Job, which tolerates `validating=true`, runs five gates. A controller removes the taint only after all five pass.

1. **GPU presence and driver or Fabric Manager health (`nvidia-smi` plus `dcgmi diag -r 2/3`).**
2. **Intra-node NVLink bandwidth (`nccl-tests` `all_reduce_perf` across all 8 GPUs).**
3. **Inter-node RDMA or InfiniBand link speed, using `ib_write_bw` or `all_reduce_perf` against a reference peer.**
4. **End-to-end jumbo MTU (`ping -M do -s 8868`).**
5. **Shared storage mount and local NVMe `fio` IOPS and throughput.**
</details>

<details>
<summary>5. What is the exact difference between `kubectl cordon <node>` and `kubectl drain <node>`, and what flags are typically required when draining a worker node?</summary>

- **`kubectl cordon <node>`:** This sets `node.spec.unschedulable = true`, which adds the taint `node.kubernetes.io/unschedulable:NoSchedule`. Existing Pods on the node **keep running undisturbed**. Only new Pods are kept off the node.
- **`kubectl drain <node>`:** This cordons the node first. Then it calls the **Kubernetes Eviction API** (`POST /api/v1/namespaces/.../pods/<name>/eviction`) on every Pod on the node. It respects `PodDisruptionBudget`s and `terminationGracePeriodSeconds`.
- **Standard drain flags:**
  `kubectl drain <node> --ignore-daemonsets --delete-emptydir-data --grace-period=600 --timeout=30m`
  `--ignore-daemonsets` skips node agents such as CNI, CSI and device plugins. Without it, those agents would be rescheduled straight back onto the same node. `--delete-emptydir-data` confirms that scratch `emptyDir` data on the node will be lost.
</details>

<details>
<summary>6. What four conditions will cause `kubectl drain` to fail or hang, and how do you handle each?</summary>

1. **A `PodDisruptionBudget` (`PDB`) has `disruptionsAllowed == 0`.** This happens when `minAvailable` equals the current `Ready` replicas, or when replacement Pods are stuck `Pending` for lack of spare capacity. Scale up the capacity, or fix the overly strict PDB.
2. **DaemonSet Pods or `emptyDir` Pods** block the drain when `--ignore-daemonsets` or `--delete-emptydir-data` was left out.
3. **Standalone ("bare") Pods with no controller** (no `ReplicaSet`, `StatefulSet`, `Job` or `DaemonSet`). `drain` refuses to delete them, because nothing will recreate them. Either add `--force` or move them under a controller.
4. **Pods stuck in `Terminating`**, caused by hung NFS or Lustre I/O (`D` state) or unfulfilled finalizers.
</details>

<details>
<summary>7. How should a platform drain a GPU node that is currently running a multi-day distributed training job?</summary>

1. **Cordon the node immediately** with `kubectl cordon <node>`, so no new jobs land on it.
2. **Trigger an on-demand checkpoint.** Send the training framework's checkpoint signal, such as `SIGUSR1`, or send `SIGTERM` with `terminationGracePeriodSeconds: 600` set in the Pod spec. You can also set a Kueue or JobSet drain annotation. Every rank then writes a consistent checkpoint to shared storage before it exits.
3. **Evict and drain once the checkpoint completes.** Kueue, `JobSet` or `PyTorchJob` then reschedules the replacement Pod onto a healthy spare node, starting from the latest checkpoint.
</details>

<details>
<summary>8. What is the difference between \"GPU Allocation Efficiency\" and \"GPU Utilization Efficiency\", and what does a large gap between them mean?</summary>

- **GPU Allocation Efficiency:**
  `sum(Pod GPU Requests) / sum(Node Allocatable GPUs)`
  This measures the fraction of the cluster's GPUs that scheduled Pods have *reserved*.
- **GPU Utilization Efficiency:**
  `Active GPU Compute Duty Cycle (DCGM_FI_DEV_GPU_UTIL / SM_ACTIVE) / sum(Node Allocatable GPUs)`
  This measures the fraction of the cluster's GPUs that are actually *executing CUDA kernels*.
- **What a large gap means:** Take 95% allocated against 18% utilized. Developers are holding GPUs in idle interactive Jupyter notebooks, in `sleep infinity` debug pods, in CPU-bottlenecked data loaders, or in hung NCCL jobs. Fix it with automated idle-notebook culling, TTLs, and per-team utilization showback dashboards.
</details>

<details>
<summary>9. Why should you prefer \"Immutable Node Replacement\" (re-imaging or recreating nodes) over in-place `apt-get upgrade` / manual SSH patching on a 500-node GPU cluster?</summary>

In-place package upgrades across 500 nodes inevitably drift. DKMS builds fail on 3 nodes, `nvidia-fabricmanager` versions no longer match, config files are left behind, and restarts only partly finish. The result is "snowflake" nodes, where distributed training fails mysteriously whenever a job lands on node #147.

Build a versioned, tested **golden OS image** with Packer and Ansible (Chapter 4.17). It should contain the exact matched Linux kernel, NVIDIA driver, OFED, `containerd`, and `kubelet` binaries. Then roll the nodes out through CAPI `MachineDeployment`, or re-image them over PXE, and pass each one through the `Validating` taint gate. Every node in a pool is then byte-for-byte identical.
</details>

<details>
<summary>10. What components belong in a GPU Kubernetes Platform \"Compatibility Matrix\", and why can't you upgrade them independently at random?</summary>

Every production release of your platform must lock and test a matrix of **8 coupled versions**:
1. **Host Linux kernel version** (`uname -r`)
2. **NVIDIA GPU driver and Fabric Manager version** (`550.x` / `560.x`)
3. **Mellanox OFED or DOCA-Host RDMA driver version**, plus **NIC and switch firmware**
4. **`containerd`, `runc` and NVIDIA Container Toolkit version**
5. **Kubernetes (`kube-apiserver` and `kubelet`) minor version** (`1.30` / `1.31`)
6. **CNI (`Cilium` / `Calico`) and CSI driver versions**
7. **NVIDIA GPU Operator and Network Operator chart versions**
8. **The CUDA runtime in your users' base containers** (`nvcr.io/nvidia/pytorch:24.xx`)

The pieces depend on one another, so you cannot change them at random. Upgrading the host kernel without testing it against the NVIDIA driver and the MOFED DKMS matrix can break `nvidia-peermem.ko`, which GPUDirect RDMA uses. Upgrading Kubernetes past what your CNI or GPU Operator supports can break CRD API versions.
</details>

<details>
<summary>11. What is `Cluster API` (`CAPI`), and what are its core Custom Resources?</summary>

**Cluster API (`CAPI`)** is a Kubernetes subproject. It uses declarative CRDs and operators, running in a **management cluster**, to provision, upgrade, scale and heal **workload clusters** across cloud and bare-metal infrastructure providers.
- **`Cluster`:** The top-level cluster definition, covering network CIDRs, the control-plane endpoint and the infrastructure reference.
- **`KubeadmControlPlane` (`KCP`):** Manages the lifecycle, certificates and rolling upgrades of the control-plane nodes.
- **`MachineDeployment` -> `MachineSet` -> `Machine`:** This works just like `Deployment` -> `ReplicaSet` -> `Pod`, but for **physical or virtual worker nodes**. Updating the OS image or Kubernetes version on a `MachineDeployment` triggers a rolling node replacement, governed by `maxSurge` and `maxUnavailable`.
- **`Metal3MachineTemplate` / `AWSMachineTemplate` / `GCPMachineTemplate`:** These hold the provider-specific hardware or VM spec. Metal3 uses **Ironic** over IPMI or Redfish to PXE-boot and image bare-metal GPU servers.
</details>

<details>
<summary>12. How does a Cluster API `MachineHealthCheck` (`MHC`) automate dead-node replacement?</summary>

A `MachineHealthCheck` watches the `Node` status conditions. These include `Ready: Unknown` or `Ready: False`, and custom Node Problem Detector conditions such as `GPUXidFatal: True`. If a node stays in that state past a configured `timeout`, such as `5m`, the check goes past the unhealthy threshold. It then marks the matching CAPI **`Machine`** for remediation. The node is drained, the infrastructure provider (a cloud API, or Metal3 through the Ironic BMC) terminates or re-images the machine, and a fresh replacement node is provisioned.

Always set **`maxUnhealthy` (for example `"10%"` or `2`)** on `MachineHealthCheck`. Without it, a network partition or a power blip could trigger a mass deletion of the whole cluster.
</details>

<details>
<summary>13. In *Production Kubernetes* Chapter 2, what is the \"Self-Contained (Pivoted) Cluster API\" pattern (`clusterctl move`), and why does it help when running `Cluster Autoscaler`?</summary>

Suppose a workload cluster runs `Cluster Autoscaler`, which scales `MachineDeployment` replicas when Pods are `Pending`. If the `Cluster` and `MachineDeployment` objects live **only on an external central management cluster**, then any outage or network maintenance on that management cluster breaks autoscaling on every workload cluster. It also requires cross-cluster admin credentials.

Run **`clusterctl move`** to **pivot** the workload cluster's own CAPI controllers and its `Cluster` and `MachineDeployment` CRs into the workload cluster itself, after bootstrap. Each cluster then becomes **self-contained and autonomous**, handling day-to-day autoscaling and node healing on its own.
</details>

<details>
<summary>14. What are `Sonobuoy` and `kube-bench`, and when do you run them in Day-2 operations?</summary>

- **`Sonobuoy`:** A CNCF conformance and diagnostic test runner. It launches the official Kubernetes end-to-end (`e2e`) conformance tests inside your cluster, to check that the cluster, including its CNI, CSI and DNS, behaves like upstream Kubernetes. Run it after the initial build, and again after every minor Kubernetes or CNI upgrade in staging.
- **`kube-bench`:** This runs automated **CIS (Center for Internet Security) Kubernetes Benchmark** checks. It inspects `/etc/kubernetes/manifests`, `/var/lib/kubelet/config.yaml`, file permissions on `/etc/kubernetes/pki`, and the TLS flags on control-plane and worker nodes.
</details>

<details>
<summary>15. What are the five most actionable user-facing SLOs (`Service Level Objectives`) for an internal GPU Kubernetes Platform?</summary>

1. **Control-plane API availability and latency:** For example, `99.95%` of non-watch API calls succeed, with p99 latency `< 1s`.
2. **Good GPU fleet availability ("goodput readiness"):** The percentage of contracted GPUs that are in a `Ready`, validated and un-quarantined state (`>= 97%`).
3. **Admitted job startup latency (SLI):** The p95 time from Kueue `Admitted=True` to `ContainersReady=True`, excluding bugs in user code, is `< 90s` with cached images.
4. **Inference gateway availability and TTFT/ITL latency:** `99.9%` of responses are non-5xx, and the p95 time to first token stays within target.
5. **Checkpoint storage write availability and bandwidth:** `99.99%` of checkpoint commits succeed, at the target GB/s.
</details>

<details>
<summary>16. Why should on-call engineers be paged on \"Symptom / SLO Burn-Rate Alerts\" rather than raw single-node hardware alerts?</summary>

In a 2,000-GPU cluster, individual GPUs, optical transceivers and NVMe drives fail several times a week. Imagine PagerDuty waking an on-call engineer at 3 a.m. every time one node throws an XID error. Even when automated remediation has already cordoned the node, drained its job to a spare node, and opened a hardware ticket, the team still suffers **alert fatigue** and misses the real outages.

- **Ticket (automated remediation and a daytime hardware queue):** Use this for a single-node GPU fault while the spare pool still has headroom.
- **Page immediately:** Use this for a high SLO error-budget burn rate. Examples are an API server that is down, a degraded `etcd` quorum, more than 5% of a GPU pool `NotReady`, a spare pool that has run out (`0` spare nodes left), or a spike in inference gateway 5xx errors.
</details>

<details>
<summary>17. Walk through the Day-2 Runbook when a GPU node triggers `Xid 79 (GPU has fallen off the bus)` or `Xid 48/74 (DBE ECC / NVLink Error)`.</summary>

1. **Detect and tag.** `node-problem-detector` or `dcgm-exporter` spots the fatal XID in `dmesg` or NVML. It then sets the Node condition `GPUHealth=False`, or applies the taint `nvidia.com/gpu-fault=Xid79:NoSchedule`.
2. **Cordon, within the concurrency budget.** The node health controller runs `kubectl cordon`, so no new jobs land on the node.
3. **Collect forensics.** Before you reboot, capture `nvidia-bug-report.sh`, `dmesg -T`, `lspci -vvv`, and DCGM telemetry to object storage.
4. **Checkpoint and drain.** Signal the running training Pods to checkpoint, then drain the node with `kubectl drain --ignore-daemonsets --delete-emptydir-data`. Kueue or JobSet reschedules the job onto a spare node.
5. **Remediate and re-validate.** Apply the `validating` taint, then perform a cold power cycle through BMC or Redfish (`ipmitool chassis power cycle`). A warm `reboot` often cannot recover a GPU that fell off the PCIe bus in `Xid 79`. Then run the full `dcgmi diag -r 3` and NCCL validation suite.
6. **Uncordon or quarantine for RMA.** If validation passes, remove the `validating` taint and uncordon the node. If it fails again, move the node to `Quarantined` and file an automated hardware RMA ticket with the node's serial number and asset tag.
</details>

<details>
<summary>18. How do you prevent \"Snowflake Add-On Sprawl\" across 10 Kubernetes clusters in a multi-cluster AI fleet?</summary>

1. Manage every cluster add-on (`cilium`, `coredns`, `cert-manager`, `gpu-operator`, `network-operator`, `kueue`, `kube-prometheus-stack`, `kyverno`) from **one GitOps repository**. Use Argo CD `ApplicationSet`s, or Flux Kustomize overlays, organized into **deployment rings (`lab -> staging -> prod-canary -> prod-fleet`)**.
2. Encode the **compatibility matrix** in CI. A pull request that bumps `gpu-operator` or `cilium` is then tested in `lab` and `staging` automatically, before it touches `prod`.
3. Turn on automated drift detection, with `selfHeal: true` or drift alerts. Manual `helm upgrade` or `kubectl edit` changes are then rejected or reverted.
</details>

<details>
<summary>19. How do you size N+k \"Spare Node Headroom\" for a 128-node (1,024-GPU) training cluster?</summary>

Track two numbers: your node Mean Time Between Failures (**`MTBF`**), and your hardware Mean Time To Repair or RMA (**`MTTR`**). On-prem RMA replacements often take 3 to 7 days. Suppose a 128-node cluster averages 1.5 node hardware failures per week, and RMA turnaround is 1 week. Keeping **4 to 8 pre-validated spare nodes** gives you 3% to 6% headroom, or one spare node per rack or rail domain. With that spare pool, jobs reschedule and resume from checkpoints within 2 minutes of a node failure. Without it, you would wait days for a technician to swap the hardware.
</details>

<details>
<summary>20. How do `OpenCost` / `Kubecost` and DCGM metrics work together for GPU Chargeback and Showback?</summary>

- **`OpenCost` / `Kubecost`:** These track Pod resource requests (`requests.nvidia.com/gpu`, CPU, RAM and PVC storage) and runtime duration. They group the results by namespace and labels such as `team`, `project` and `cost-center`. Each total is multiplied by your amortized hardware or cloud SKU cost per GPU-hour, which gives the **Allocated Cost**.
- Combining `OpenCost` with **`DCGM_FI_DEV_GPU_UTIL` / `DCGM_FI_PROF_GR_ENGINE_ACTIVE`** produces an **efficiency and idle-waste report for each team**. It shows each team lead a line like this: *"Your team was billed for 10,000 H100 GPU-hours this month, of which 3,200 GPU-hours (32%) sat at 0% compute utilization in idle notebooks."*
</details>

## 5.20 Upgrades, etcd backup and restore, and disaster recovery

### 1. Versioning and skew

A cluster whose components have drifted out of step fails in quiet ways. A controller may call an API field that the server does not know yet. A kubelet may report a state that the new API server reads differently. Before you upgrade anything, know which version each part runs and which versions it is allowed to mix. That knowledge is the difference between a routine upgrade and a surprise.

Versions follow the form `v1.<minor>.<patch>`. A new minor release arrives roughly every 4 months, and a patch release roughly every month. The project supports the three most recent minor releases, which gives you about 14 months of patches. Think of the minor number as the big version, which can change behaviour, and the patch number as the small fix that should not.

Skew is the version gap between components that talk to each other, and the skew policy sets the limits (verify the current doc). HA `kube-apiserver` instances may differ by one minor during a rolling upgrade, with the newest at `n` and the oldest at `n-1`. The `kube-controller-manager`, `kube-scheduler` and `cloud-controller-manager` must not be newer than the API server, and they may be up to one minor older. The `kubelet` may be up to three minors older than the API server, but never newer, in recent releases (two before 1.28). `kube-proxy` follows the same rule as the `kubelet`. `kubectl` may sit one minor version away from the API server in either direction.

Here is a way to read those rules. Every component may lag the API server a little, but none of them may run ahead of it. The API server is the one that understands the newest objects, so it must move first. A kubelet that lags behind is safe, because the API server still speaks its language for the fields it knows. A kubelet that gets ahead of the API server may send fields the server has never heard of.

These limits set the order of work. Upgrade the control plane first, then the nodes, one minor at a time. You cannot skip minors for the control plane. Upgrade clients and operators last, or in step with the cluster. A common mistake is to upgrade the workers first because the drains feel safer. That breaks the rule that nodes never run ahead of the control plane.

Features move through three stages. Alpha features are off by default. Beta features are on by default for many APIs, but beta APIs have been off by default since 1.24. GA means generally available, which is the stage that carries the strongest promise. Deprecated APIs are removed after at least 9 months or 3 releases, while GA APIs are not removed within v1. Removed APIs break the manifests, Helm charts and operators that still use them. Two examples are `policy/v1beta1` PodSecurityPolicy and `batch/v1beta1` CronJob, both removed in 1.25. Also watch `flowcontrol.apiserver.k8s.io/v1beta2` and others. Always read the changelog's "Urgent upgrade notes" and "Deprecation" sections.

Components beyond Kubernetes itself need checking too. That list includes the container runtime (containerd versions per Kubernetes), CNI (the Calico or Cilium support matrix), CSI drivers and sidecars, ingress controllers, cert-manager, the Prometheus operator, and the GPU Operator, driver, toolkit, device plugin and DCGM. It also covers Kueue, the training operators, service meshes, Argo CD or Flux, and the CoreDNS and etcd versions that kubeadm ships. Build a compatibility matrix for each target version (5.19).

#### Platform versioning

Write down the version of every piece of software in your platform. That covers the operating system on the machines, every installed package (the container runtime included), the Kubernetes version, and the version of each add-on that makes up your application platform. Some teams adopt the Kubernetes version as the platform version. Under that scheme, platform 1.18 runs Kubernetes 1.18, and nobody needs a lookup. That convenience matters less than the habit itself. Use whatever system your team prefers, document it, and follow it every time.

Tying the platform version to one component can cause confusion, though. Suppose a security vulnerability forces an update to your container runtime. The platform version should reflect that change, probably as a bugfix bump under semantic versioning. Someone might read that bump as a Kubernetes patch change, such as `v1.18.5` to `1.18.6`. That reader would then assume the Kubernetes API did not move, which is not true. Consider giving the platform its own independent version numbers. Most software already has its own version, with dependencies on other software and their versions, so engineers will recognize the convention right away.

### 2. Upgrade planning

Before you touch anything, you need a clear picture of what the upgrade must achieve and what could break. Think of it as the pre-flight check for an aircraft. The pilot does not skip the checklist because the weather looks fine. Work through this checklist first.

1. **Objective and window.** Name the target version, which is usually the latest patch of the next minor. Say who is affected, which freeze period protects critical training runs, and what rollback criteria would stop the work. Writing the stop criteria down before the work starts keeps the decision calm later.
2. **Release notes.** Read the urgent notes, deprecations, changed defaults, and the kubelet, containerd, CNI and CSI notes. Review the KEPs that affect your features, such as DRA, sidecars, and the cgroup v1 deprecation. A KEP, or Kubernetes Enhancement Proposal, is the design document behind a feature, and it often explains why a default changed.
3. **Deprecated and removed APIs.** Detect any use of them with `kubectl get --raw /metrics | grep apiserver_requested_deprecated_apis`, the audit logs, and tools such as `pluto detect-helm`/`detect-files`, `kubent`, `kubectl-convert`, and `helm template | kubeconform -kubernetes-version 1.xx`. Upgrade charts, operators and CRDs to versions that support both the old and the new Kubernetes where possible, *before* the cluster upgrade. The point is to remove old API calls while the old cluster can still answer them.
4. **Compatibility matrix.** Check the add-ons and the GPU stack against the target version. Stage the upgrades of add-ons that support both versions first.
5. **Backups.** Take an etcd snapshot and keep a copy off the node. Export PV snapshots or Velero backups of critical namespaces, and export the cluster-scoped configuration, such as CRDs, RBAC and webhooks. The GitOps repo is the source for the rest. Verify that the backup can be restored, and run a restore drill at least before the first production upgrade. A backup that has never been restored is still a guess.
6. **Health baseline.** All nodes should be Ready, no system pods should be crashlooping, and the API and etcd metrics should look normal. Audit the PDBs with `kubectl get pdb -A`, and look for any with 0 allowed disruptions. Confirm there is enough capacity headroom for rolling node drains. A baseline is a snapshot of healthy, so that you can tell later whether the upgrade made things worse.
7. **Staging rehearsal.** Upgrade a representative non-production cluster that has the same CNI, CSI and GPU stack, ideally with a few GPU nodes. Then run conformance and workload smoke tests (5.25). A rehearsal finds the surprises while they are cheap.
8. **Communication and runbook.** Publish the schedule, name the escalation path, and write down the abort and rollback steps and the success checks. When the upgrade is underway, nobody should have to invent these in the moment.

Four strategies cover most platform upgrades, and each one trades cost against risk differently. The table compares them.

| Strategy | How | Pros | Cons |
|---|---|---|---|
| **In-place rolling** | Upgrade control plane nodes sequentially, then drain/upgrade workers pool by pool | No extra capacity (beyond headroom); standard | Risk of partial failure; rollback means restoring from backup or downgrading components (not supported for etcd/API) |
| **Surge node pools** (managed) | Add new nodes on the new version, drain old | Continuous capacity | Needs spare GPU quota/capacity (rare for GPUs); use `maxUnavailable` instead |
| **Blue/green cluster** | Build new cluster on new version, shift workloads gradually (GitOps, MultiKueue, DNS) | Easy rollback; test fully before cutover; clean state | Double capacity (hard for GPUs), data migration, identity/networking duplication |
| **Cluster API rolling** | Declarative upgrade of `KubeadmControlPlane` and `MachineDeployment` | Automates replace-not-patch | Needs CAPI maturity |

Read the table as a set of bets. In-place rolling costs the least, but a failure in the middle leaves you with a half-upgraded fleet. Blue/green costs the most, because you pay for two clusters while you move, but it gives you the cleanest way back. Surge pools and Cluster API sit in between. Pick the one whose failure you can recover from fastest, given the team you have.

For GPU clusters, in-place rolling with canary pools and strict drain choreography is typical. Blue/green is attractive for major platform shifts, such as a CNI change or a major GPU stack change, if you can borrow capacity.

Read the diagram from top to bottom. Each box waits for the one above it to finish and to pass its check. The arrow from the canary to the fleet is the important one. You do not roll the whole GPU fleet until one pool has already run the new version under a real job.

In *Production Kubernetes*, Chapter 2 (*Deployment Models*), the authors describe a subtle quorum trap. It appears when you upgrade **dedicated `etcd` nodes** through immutable node replacement.

- **Why subtractive `3 -> 2 -> 3` replacement is dangerous on dedicated `etcd`** (*Production Kubernetes*, Chapter 2). Suppose you upgrade a 3-node dedicated `etcd` cluster by removing one member first with `etcdctl member remove` and terminating its host. The cluster's voting size drops to `2`, with a required quorum of `2`. During the 10–15 minutes it takes the replacement machine to boot and sync, the cluster has zero fault tolerance. If either of the 2 remaining `etcd` nodes hits a disk stall or a network blip, the whole Kubernetes control plane loses quorum at once. Quorum is the number of members that must agree before etcd accepts a write, so losing it stops every write to the cluster.
- **Safer alternatives.** You can perform in-place binary upgrades of `etcd` one node at a time. That is fast, because the data directory is already warm. Or you can use additive learner replacement (`3 -> 4 learner -> promote -> remove old -> 3`), which keeps 3 healthy voting members active throughout the replacement. A learner is a new member that receives data but does not vote until it has caught up. That behaviour is modeled in `evaluate_etcd_upgrade_quorum_safety()` in `code/part05/k8s_upgrade_dr_planner.py`.
- **Air-gapped cluster upgrades (`bcm11-containerization` Appendix C).** On air-gapped DGX/HGX SuperPOD clusters, such as NVIDIA Base Command Manager, pre-stage every target container image into the local Harbor or mirror registry. List the images with `kubeadm config images list --kubernetes-version v1.31.x`. Also pre-populate the local OS `apt`/`yum` repository mirror, before you start `kubeadm upgrade apply` or the `cm-kubernetes-setup` upgrade workflow. An air-gapped cluster cannot fetch anything on the day of the upgrade, so everything must be waiting locally.

### 3. kubeadm upgrade procedure

The block below walks through a single minor-version upgrade, from 1.30 → 1.31. Treat it as a template, and verify every command and flag against the docs for your versions. The first control-plane node gets `kubeadm upgrade apply`, and every other node gets `kubeadm upgrade node`. Read the block in order. Each numbered comment is a stage, and you should finish one stage and check it before you start the next.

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

Several notes apply as you run this block. The pre-flight stage is the one people skip, and it is the one that saves you. The snapshot is your way back if the first control-plane node goes wrong. etcd is upgraded by `kubeadm upgrade` to the version bundled for the target, which may change minor versions. Stacked etcd members upgrade as their control-plane node does, so do one node at a time, and confirm `etcdctl endpoint health --cluster` between nodes. Do not move on to the next node while the health check is still failing.

Certificates are renewed during `kubeadm upgrade`, unless you pass `--certificate-renewal=false`. That is a useful annual side effect (5.21). Config is stored in `kube-system/kubeadm-config`, where kubeadm keeps `ClusterConfiguration`. If you change flags, edit it and pass `kubeadm upgrade apply --config`. Hand edits made under `/etc/kubernetes/manifests` are lost on upgrade, unless you express them in the kubeadm config through `extraArgs`, `extraVolumes`, or the patches directory `--patches`. Keeping the config as the single source of truth means the upgrade cannot quietly erase your changes.

The kubelet config (`/var/lib/kubelet/config.yaml`) is regenerated from the cluster-wide `kubelet-config` ConfigMap on `upgrade node`. Per-node overrides need patches. Addons follow a narrower rule. `kubeadm upgrade` updates CoreDNS and kube-proxy only. CNI, CSI, ingress, the GPU Operator, monitoring and everything else are your responsibility.

While control plane nodes run mixed versions, controllers use the older API behaviours. Keep that window short, and do not create or update new fields until every node is upgraded. Timing is predictable: each control-plane node takes about 5 to 10 minutes, while on workers the drains dominate. Plan your window around the drains, because they are the part that depends on how much work is running.

Kubernetes does not support downgrading the control plane in place, because etcd data and API storage versions may have advanced. Rollback therefore means restoring the pre-upgrade etcd snapshot, along with the old binaries and manifests, on all control-plane nodes. That is a disruptive procedure. The other option is to fall back to a blue/green cluster, which is why rehearsal and canaries are critical. Workers can be rolled back individually, by re-imaging or reinstalling the previous kubelet, because older kubelets within skew are fine. Think of the control plane as a one-way door and the workers as doors you can close again.

Rehearse this block on a staging cluster before you run it on production control-plane nodes.

A rehearsal is most useful when you write down what you expected at each stage, and then compare it with what you saw. Before you start, write the expected output of each check. Then, after each stage, note any gap between the expectation and the result. The gaps are the lessons. A stage that took much longer than expected tells you where your production window will be tight. A warning you did not expect tells you which release note you skimmed too fast.

#### Managed services

On GKE, EKS and AKS, you upgrade the control plane through the API, the console or Terraform, and the provider handles the HA rollout. Then you upgrade node pools by surge or by blue/green node-pool replacement. Use maintenance windows, exclusions and release channels (rapid, regular or stable) to control the timing. For GPU node pools, set `maxUnavailable` and surge according to spare capacity. Disable auto-upgrade for pools with reservations, and pin node image versions until the driver stack is validated.

Test the GPU driver version that is bundled with each node image. GKE installs drivers per node image or version, and EKS-optimised GPU AMIs bundle a driver version. Provider auto-upgrades can break custom stacks, so use maintenance exclusions during critical runs (4.24). A managed service takes away the control plane work, but it does not take away the driver question. You still own the GPU stack.

### 5. Backing up and restoring etcd

Suppose the data behind your control plane is gone. Every object the cluster knows about lives in etcd, so the snapshot you saved earlier decides how fast you can recover. A snapshot is a single file that captures the whole database at one moment. It is the closest thing you have to a save button for the cluster.

#### Backup

Start with a snapshot. Save it, check it, copy it off the node, and protect it. The block below shows each step.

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

Each line in that block does one job. The first saves the file. The second reads the file back and proves it is a valid snapshot. The third writes a checksum, so you can later prove that the copy has not changed. The fourth copies the file off the node, with encryption and object lock. A copy that sits on the same disk as the cluster is no backup when that disk fails.

The `etcdutl snapshot status` line checks the integrity of the file. Its table shows the hash, revision, total keys and size. Also back up `/etc/kubernetes/pki` (the CA keys), `/etc/kubernetes/*.conf`, `/etc/kubernetes/manifests`, the kubeadm config, and the encryption config with its KMS keys. The snapshot alone does not hold everything a rebuild needs. The certificates and the config files sit outside etcd.

Automate the snapshot with a CronJob on a control-plane node (hostNetwork, hostPath mounts of PKI and backup dir), or with a systemd timer that runs every 15 to 60 minutes. Several tools can help. Velero doesn't back up etcd directly. Other options include etcd-operator-style backup through `etcd-backup-restore` from Gardener, Kubernetes-native CronJobs, and cloud snapshots of etcd volumes, which carry consistency caveats. A cloud disk snapshot is taken at the disk level, not at the database level, so it may capture etcd in the middle of a write. Use it as a secondary copy, not the only one.

Snapshots contain every Secret. They are encrypted only if encryption at rest was enabled, and with KMS you also need the KMS key. Treat backups as top-secret. Store the cluster CA private keys securely, because without them, restoring or rebuilding the PKI is far harder. Monitor backup age and size, and alert when a backup fails or is older than the RPO. An alert on a stale backup is the cheapest insurance you will buy.

Hot backups are consistent point-in-time snapshots (MVCC), so taking one from a single healthy member is sufficient. MVCC, or multi-version concurrency control, means etcd keeps a history of revisions, so a snapshot reads one consistent moment from that history. A snapshot is roughly the size of the database, which runs from hundreds of MB to a few GB.

#### Restore scenarios

Restoring from a snapshot is the last resort. Start by asking whether quorum is intact, because that answer decides between replacing a member and restoring from a snapshot. If the majority of members still answers, the data is safe and you replace the broken member. If the majority is gone, the only way back is the snapshot.

**A. One etcd member failed, and quorum is intact.** Replace the member instead of restoring. The commands below remove the dead member first.

```bash
etcdctl $EP member list -w table
etcdctl $EP member remove <failed-member-id>          # remove the dead one FIRST
# rebuild the node; for kubeadm stacked etcd: on a new control-plane node run `kubeadm join --control-plane ...` (adds a learner, promotes)
etcdctl $EP member list -w table; etcdctl $EP endpoint health --cluster
```

Read the first command's output before you run the second. You are looking for the ID of the dead member, and you must be sure you have the right one. Removing a healthy member by mistake is the kind of error that turns a repair into an outage.

**B. Quorum lost or data corrupted.** A majority of members is gone, or the data is damaged, so you restore from a snapshot. The restore creates a **new cluster** from the snapshot, with a new cluster ID. Every member must be restored from the same snapshot. Think of it as starting a second copy of the cluster from one photograph. Every member has to start from the same photograph, or the copies will disagree.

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

The order in that block is deliberate. You stop the things that write to etcd first, so nothing changes the data while you are replacing it. You bring etcd back before the API server, because the API server needs etcd to answer. You keep the old data directory under a backup name, so you can return to it if the restore is wrong. Each step is reversible until the API server starts writing again.

A lab can use a single-member shortcut. Restore one member with `--initial-cluster cp1=...` only, which gives you a one-node cluster. Then `member add` the others, which must have empty data dirs. For disaster scenarios with total loss, rebuild the nodes with the same hostnames, IPs and certs from backups, restore the snapshot, and then rejoin the nodes.

Expect the cluster state to rewind to the snapshot time. Objects created after the snapshot are gone. Their pods keep running on the nodes until the kubelets reconcile, and then orphaned containers are removed or restarted. Objects deleted after the snapshot come back. PV and PVC bindings may point at volumes that no longer match, because cloud disks created after the snapshot still exist, but the cluster no longer knows about them. Your restore therefore gives you a past version of the cluster, and you must reconcile the gap between that past and the present.

Here is a small story to make the rewind concrete. Suppose a snapshot is taken at noon. At two in the afternoon, a team scales its training Deployment from two replicas to eight, and it creates a new ConfigMap for a learning-rate schedule. Then a bad change corrupts etcd, and you restore the noon snapshot. After the restore, the ConfigMap is gone, and the Deployment is back at its noon replica count. The eight GPU pods that were running may keep running for a while, because the kubelets do not stop them at once. The controllers then reconcile the cluster toward the noon picture, and the extra pods are removed. The team must recreate the ConfigMap from Git and scale the Deployment again, by hand or through the pipeline. The restore did its job. It also showed that any change made after the snapshot must be recorded somewhere else, such as Git, so that it can be replayed.

Node leases and status refresh quickly. Controllers reconcile everything back to the restored desired state, including scaling replicas back. For example, a Deployment that was scaled up after the snapshot returns to the older replica count. Jobs may run again, and operator status can be stale.

Certificates and tokens issued after the snapshot are invalid, and service account tokens are bound to objects that may no longer exist. Plan to restart controllers and operators, and reconcile external state such as cloud resources, DNS and load balancers. Resource versions reset relative to clients, so informers relist. An informer is the client-side cache that watches the API server. When its version numbers reset, it must download the full list again, which causes a short burst of load.

**C. The control plane is lost, but the etcd data is intact on disk.** Rebuild the nodes and copy the etcd data directory and PKI, or restore from the latest snapshot. Copying the data directory keeps the exact state, including the newest writes, so it is the better choice when you have the disk.

**D. Certificates have expired.** This is a common outage after one year. Run `kubeadm certs check-expiration` to see what has expired. Then run `kubeadm certs renew all` on each control-plane node, and restart the static pods by moving the manifests out and back, or by restarting the kubelet. If rotation failed, renew the kubelet client and serving certificates as well. Finally, update the `admin.conf` copies (5.21). Set expiry alerts well before the date, so that this scenario stays a planned renewal and never becomes an outage.

**E. A namespace or critical object was deleted by accident.** Restore it from GitOps by re-syncing, or from a Velero backup. You can also restore an etcd snapshot into a *scratch* cluster, extract the objects with `kubectl get -o yaml`, and re-apply them into production. That is safer than rewinding production. Rewinding production undoes every good change made since the snapshot, while the scratch cluster lets you copy out only the one object you need.

Match the scenario to your failure before you touch any manifest. The wrong runbook applied to the right symptom can make the outage longer.

Consider a night when three alerts arrive together. The API is slow, one control-plane node has stopped answering, and a certificate expiry warning has fired for an hour. A tired engineer might start restoring a snapshot, because the word restore sounds like the cure for everything. The better order is to read the three alerts against the table in Section 8. A dead control-plane node with quorum intact is a member replacement. A slow API with healthy etcd points to clients and webhooks, which is a different runbook. The expiry warning is a planned renewal that should happen now, before the certificates lapse. Sorting the alerts first keeps you from solving the wrong problem fast.

#### Test restores

A backup you never restored is a hope. Schedule quarterly restore drills into an isolated VM cluster, and measure the RTO. Verify that the restored cluster boots, that the objects exist, and that a sample workload runs. Disable external side effects while you test. Scale the controllers down, block egress, and remove cloud credentials, so the restored cluster does not act on real resources. A restored cluster thinks it owns your load balancers and disks. Without those guards, a drill can delete live resources that belong to production.

Remove cloud credentials from every restore drill cluster before you start it.

A useful check is to list what the restored cluster could touch before you start it. Look at the cloud credentials mounted into its pods, the load balancers it could reconcile, the DNS zones it could edit and the buckets it could write to. If any of those reach production, change the drill cluster before you power it on. Writing that list down takes a few minutes, and it prevents the kind of drill that becomes a second incident.

### 8. Failure scenarios and responses

When something breaks, start with the impact and the first response. The table pairs each scenario with both, so you can find the row that matches your symptom before you change anything. Read the impact column first. It tells you whether users are already affected, which decides how fast you need to move.

| Scenario | Impact | Response |
|---|---|---|
| One control-plane node dies | HA continues; etcd 2/3 | Replace member (remove then add), rejoin control plane |
| Two of three etcd members die | API read-only/unavailable; workloads keep running | Restore quorum: bring back a member or restore from snapshot; avoid adding members before removing dead ones |
| etcd DB full (NOSPACE) | Writes fail | Compact, defrag, disarm alarm; find churn source (5.5) |
| All control-plane nodes lost | No API; workloads run until nodes churn | Rebuild from snapshot + PKI backup, rejoin nodes |
| Certificates expired | API/kubelets reject TLS; nodes NotReady | Renew certs, restart components; set up expiry alerts and annual renewal/upgrade cadence |
| Failed minor upgrade (control plane) | Component crashloop, API errors | Check static pod logs; fix config; if irrecoverable restore pre-upgrade snapshot and old manifests |
| Bad CNI/CSI/operator upgrade | Network/storage broken for new pods | Roll back via GitOps; node-by-node revert; keep old DaemonSet versions available |
| Accidental `kubectl delete ns` | Namespace content destroyed (PVs may survive with `Retain`) | Re-sync from Git, Velero restore, PV `Retain` rebinding; RBAC to prevent |
| Corrupted/poisoned admission webhook blocks everything | Writes rejected | Delete/patch the webhook configuration (emergency), fix failurePolicy, scope exclusions |
| Region/zone outage | Cluster or capacity gone | Failover per DR tier: traffic shift, standby cluster, restore data in other region |
| Ransomware / credential compromise | Data and cluster at risk | Immutable backups, break-glass rebuild, rotate CA and secrets, forensic isolation (Part 18) |

Notice how many of these responses depend on a snapshot, a Velero backup or a GitOps repo. Those are the assets to confirm before you need them. The row about a failed etcd member is a good example. The fix is quick only when the quorum is still intact and a recent snapshot exists. Without the snapshot, a bad afternoon becomes a bad week.

### 10. Common mistakes

These mistakes turn a routine upgrade or restore into an outage. Check your plan against each one.

- Skipping minor versions, or upgrading nodes before the control plane, and ignoring the skew policy.
- Running an upgrade with no pre-upgrade etcd snapshot, or relying on backups that were never restored, or keeping backups on the same nodes or disks.
- Not scanning for deprecated APIs, or upgrading operators after the cluster when they are incompatible.
- Losing hand-edited static pod manifests during an upgrade, or not tracking the kubeadm config.
- Draining GPU nodes without checkpoint coordination, or using PDBs that deadlock drains.
- Upgrading the kernel, driver and Kubernetes at the same time, with no way to bisect failures. When everything changes at once, you cannot tell which change broke the cluster.
- Adding an etcd member before removing the dead one, or running two-member etcd clusters.
- Forgetting the CA private key and the encryption or KMS keys in DR plans, or leaving Secrets in unencrypted snapshots.
- Restoring a cluster that then competes with the live one for cloud resources.
- Treating snapshots as backups, and ignoring object storage versioning and immutability.
- Writing DR plans that assume GPUs will be available in the standby region.
- Running no game days, and leaving runbooks untested.

Review this list before you start each upgrade and each DR drill.

### 11. Interview angles

- "Walk through upgrading a production Kubernetes cluster. What order? What do you check first? How do you roll back?"
- "What is the version skew policy?"
- "How do you find deprecated API usage before an upgrade?"
- "How do you back up and restore etcd? What happens to the cluster when you restore?"
- "A control-plane node died permanently. How do you replace its etcd member?"
- "How would you design DR for a GPU training platform? What are RPO and RTO for training vs inference?"
- "How do you upgrade GPU drivers across hundreds of nodes without killing training jobs?"
- "What's in a complete Kubernetes backup strategy?"

Each question maps to a section above, so use the section to check your answer. Answer out loud first, and then check the section. You will remember more of the reasoning that way.

### Checkpoint questions (20)

<details>
<summary>1. What is the Kubernetes Version Skew Policy across `kube-apiserver`, `kube-controller-manager`, `kube-scheduler`, `kubelet`, `kube-proxy`, and `kubectl`, and why does it dictate the upgrade order?</summary>

- **HA `kube-apiserver` instances:** May skew by at most **1 minor version** (`1.30` and `1.31` during a rolling control-plane upgrade).
- **`kube-controller-manager`, `kube-scheduler`, and `cloud-controller-manager`:** Must **never be newer** than the `kube-apiserver` instances they talk to. They may be up to **1 minor version older**.
- **`kubelet` and `kube-proxy`:** Must **never be newer** than `kube-apiserver`. They may be up to **3 minor versions older** (`n-3` in Kubernetes 1.28 and later, `n-2` before that).
- **`kubectl`:** May be **1 minor version newer or older** (`n+1` to `n-1`) than `kube-apiserver`.

No component except `kubectl` may be newer than `kube-apiserver`. That is why you upgrade `kube-apiserver` (the control plane) first, and then the worker node `kubelet`s, one minor version at a time.
</details>

<details>
<summary>2. How do you detect whether any workload, Helm chart, or Operator in your cluster is still calling a deprecated Kubernetes API that will be removed in the next minor version?</summary>

Run three checks before you upgrade.

1. **Live API server Prometheus metric:** Run `kubectl get --raw /metrics | grep apiserver_requested_deprecated_apis`. It shows every deprecated `(group, version, resource, removed_release)` that has actually been requested against the live API server.
2. **Audit log query:** Filter the `kube-apiserver` audit logs for the annotation **`k8s.io/deprecated: "true"`**, along with `k8s.io/removed-release: "1.xx"`. That shows the exact `user.username` or ServiceAccount making the deprecated call.
3. **Static and Helm release scanners:** Run `kubent` (Kube No Trouble) against the live cluster. It scans `helm.sh/release.v1` Secrets and `kubectl.kubernetes.io/last-applied-configuration` annotations. Run `pluto detect-files` in your GitOps CI.
</details>

<details>
<summary>3. During a 3-node HA `kubeadm` control-plane upgrade (`cp1`, `cp2`, `cp3`), what is the difference between `kubeadm upgrade apply` and `kubeadm upgrade node`?</summary>

- **`sudo kubeadm upgrade apply v1.31.x`** runs only on the first control-plane node, `cp1`. It runs cluster-wide preflight checks and updates the cluster-wide `kubeadm-config` and `kubelet-config` ConfigMaps in `kube-system`. It renews the PKI certificates on `cp1` and rewrites the static pod manifests (`/etc/kubernetes/manifests/*.yaml`) on `cp1` to `v1.31.x`. It also upgrades the cluster-wide **`coredns`** Deployment and the **`kube-proxy`** DaemonSet.
- **`sudo kubeadm upgrade node`** runs on `cp2`, `cp3`, and every worker node `w1..wN`. It downloads the updated `ClusterConfiguration` and `KubeletConfiguration` from `kube-system`. It renews the local certificates, rewrites the local static pod manifests on `cp2` and `cp3`, and updates `/var/lib/kubelet/config.yaml` on that node.
</details>

<details>
<summary>4. Why are manual edits made directly to `/etc/kubernetes/manifests/kube-apiserver.yaml` wiped out during `kubeadm upgrade`, and how should custom flags or mounts be configured instead?</summary>

Edits made by hand are overwritten because `kubeadm` regenerates `/etc/kubernetes/manifests/{kube-apiserver,kube-controller-manager,kube-scheduler,etcd}.yaml` from scratch. It does this during both `kubeadm upgrade apply` and `kubeadm upgrade node`. It builds the files from the `ClusterConfiguration` stored in the `kube-system/kubeadm-config` ConfigMap, so any flag or volume you edited by hand in `/etc/kubernetes/manifests/*.yaml` is lost.

To keep custom flags (`--audit-policy-file`, `--encryption-provider-config`) or volume mounts across upgrades, declare them in **`ClusterConfiguration`**. Use `apiServer.extraArgs`, `apiServer.extraVolumes`, or Kustomize `--patches`, and pass `kubeadm upgrade apply --config kubeadm-config.yaml`.
</details>

<details>
<summary>5. Can you downgrade a Kubernetes control plane (`1.31 -> 1.30`) in place by installing the older `kubeadm` binary, and how do you actually roll back a failed control-plane upgrade?</summary>

No. In-place control-plane downgrades are unsupported and unsafe. The newer `kube-apiserver` and `etcd` may already have written objects in newer internal storage schemas or WAL formats, and the older `1.30` binary cannot parse them.

The only supported way to roll back a failed in-place control-plane upgrade is to restore the pre-upgrade `etcd` snapshot with `etcdutl snapshot restore`. You also restore the backed-up `1.30` `/etc/kubernetes/manifests/` and binaries on all control-plane nodes. That is why a verified `etcd` snapshot taken right before `kubeadm upgrade apply` is mandatory. A worker node's `kubelet` is different. You can roll it back by re-imaging the node to `1.30`, because a `1.30` `kubelet` is within the supported skew of a `1.31` `kube-apiserver`.
</details>

<details>
<summary>6. In *Production Kubernetes* Chapter 2, why is a subtractive `3 -> 2 -> 3` node replacement dangerous when upgrading a 3-node dedicated `etcd` cluster, and what are the two safe patterns?</summary>

The danger is quorum. If you remove and terminate one node first, you drop to 2 voting members. The required quorum for a 2-node cluster is still $\lfloor 2/2 \rfloor + 1 = 2$. That leaves fault tolerance at zero, `2 - 2 = 0`, for as long as the replacement node takes to boot and sync. If either of the 2 remaining nodes has a brief disk or network hiccup in that window, the cluster loses quorum completely.

**Two safe patterns (Production Kubernetes, chapter 2):**

1. **Additive learner replacement (`3 -> 4 (learner) -> promote -> remove old -> 3`):** Add the new upgraded node as a non-voting `--learner` first, and let it catch up. Then promote it. That gives you `4` members, with `3` needed for quorum and `1` fault tolerated. Immediately remove the old node.
2. **In-place rolling upgrade (one member at a time):** Upgrade the `etcd` binary or static pod in place, which restarts in about 5 seconds, while the other 2 members stay online.
</details>

<details>
<summary>7. How does the NVIDIA GPU Operator's `ClusterPolicy.spec.driver.upgradePolicy` automate rolling GPU driver upgrades across worker nodes?</summary>

When you change the NVIDIA driver version in `ClusterPolicy` with `driver.upgradePolicy.autoUpgrade: true`, the GPU Operator's upgrade controller works through a safe state machine. It upgrades at most `maxParallelUpgrades` nodes at a time, such as 1 or 2 nodes.

1. `UpgradeRequired`: The controller cordons the node with `kubectl cordon`.
2. `WaitingForJobsCompletion` or `PodDeletion`: The controller waits for running GPU Jobs to finish. Or it drains the GPU pods, according to `drain.enable: true` and `timeoutSeconds`.
3. The controller stops the device plugin and DCGM pods, so no process holds `/dev/nvidia*` open. It unloads the old kernel module, starts the new driver container, and verifies `nvidia-smi` in the `Validation` step.
4. The controller uncordons the node (`UpgradeDone`) and moves on to the next batch. If validation fails, the node stays cordoned in `UpgradeFailed`.
</details>

<details>
<summary>8. What files and keys MUST be backed up alongside an `etcd` snapshot (`etcdctl snapshot save`) to guarantee you can actually restore the cluster onto fresh VMs?</summary>

An `etcd` `.db` snapshot is not enough on fresh machines if you lose the cryptographic keys that `kube-apiserver`, the `kubelet`s and `etcd` rely on. Back up these items as well.

1. **`/etc/kubernetes/pki/`**, especially `ca.crt`, `ca.key`, `sa.key`, `sa.pub`, `front-proxy-ca.crt`, `front-proxy-ca.key`, `etcd/ca.crt` and `etcd/ca.key`. Without `ca.key`, restored control-plane nodes cannot issue certificates that existing worker `kubelet`s trust. Without `sa.key` and `sa.pub`, every existing ServiceAccount token in the cluster becomes invalid.
2. **The `EncryptionConfiguration` file (`/etc/kubernetes/enc/enc.yaml`) and the external KMS key** (`aws:kms` or the Vault transit key). Without the encryption key, `kube-apiserver` cannot decrypt any `Secret` stored in the restored `etcd` snapshot.
3. **`/etc/kubernetes/manifests/` and `kubeadm-config.yaml`.**
</details>

<details>
<summary>9. When 1 of 3 control-plane nodes (`cp2`) in a stacked-etcd cluster suffers a permanent hardware failure (while `cp1` and `cp3` are still healthy), should you run `etcdutl snapshot restore`?</summary>

No. Two of the three `etcd` members, `cp1` and `cp3`, are still alive, so quorum (`2/3`) is intact and the cluster has lost no data. A snapshot restore would take down the whole cluster for no reason, and it would rewind the state to an older backup. Replace the member online instead.

1. Remove the dead member from the live Raft cluster with `etcdctl member remove <cp2-member-id>`, then run `kubectl delete node cp2`.
2. Provision a replacement `cp2` host and run `kubeadm join ... --control-plane --certificate-key <key>`. This joins the live `etcd` cluster and copies the current state from `cp1` and `cp3` automatically.
</details>

<details>
<summary>10. Walk through the exact steps to restore a 3-node stacked-etcd cluster when ALL 3 `etcd` members are lost or corrupted (Quorum Lost).</summary>

1. Stop `kube-apiserver` and `etcd` on all three control-plane nodes (`cp1`, `cp2`, `cp3`). Move `/etc/kubernetes/manifests/{kube-apiserver,etcd}.yaml` to `/root/`, and move `/var/lib/etcd` to `/var/lib/etcd.bak` on all three nodes.
2. Copy the same `.db` snapshot file to all three control-plane nodes.
3. Run `etcdutl snapshot restore` on each node. Each node needs its own `--name` (`cp1`, `cp2` or `cp3`) and its own `--initial-advertise-peer-urls=https://<that-node-ip>:2380`. All three nodes need the exact same `--initial-cluster="cp1=https://10.0.0.11:2380,cp2=https://10.0.0.12:2380,cp3=https://10.0.0.13:2380"` and the same `--initial-cluster-token=etcd-cluster-restored-1`.
4. Move `/var/lib/etcd-restored` to `/var/lib/etcd`, then run `chown -R root:root /var/lib/etcd`.
5. Move `etcd.yaml` and `kube-apiserver.yaml` back into `/etc/kubernetes/manifests/`. Verify the cluster with `etcdctl endpoint health --cluster`. Then restart the `kube-controller-manager`, `kube-scheduler`, CNI and operator pods to clear their stale informer caches.
</details>

<details>
<summary>11. Why did `etcd` split `etcdctl` and `etcdutl` in `etcd` 3.5+, and which tool runs `snapshot save` vs. `snapshot restore`?</summary>

- **`etcdctl`** is the network client CLI. It connects over gRPC (`:2379`) to a live, running `etcd` server. You use it for `etcdctl snapshot save`, `etcdctl endpoint health`, `etcdctl member list/remove`, `etcdctl compact` and `etcdctl defrag`.
- **`etcdutl`** is the offline database administration utility. It works directly on local `.db` files on disk, without connecting to a running `etcd` server. You use it for `etcdutl snapshot status` and `etcdutl snapshot restore`.
</details>

<details>
<summary>12. What happens if all 1-year leaf certificates on a `kubeadm` cluster expire simultaneously because the cluster was not upgraded for 13 months, and how do you recover?</summary>

When `/etc/kubernetes/pki/{apiserver,apiserver-kubelet-client,front-proxy-client,etcd/server,etcd/peer}.crt` expire, `kubectl` commands fail with `x509: certificate has expired or is not yet valid`. The `kubelet` and `kube-apiserver` can no longer authenticate to each other. Running containers keep running, though.

Recover on each control-plane node.

1. Check the expiration with `sudo kubeadm certs check-expiration`.
2. Renew all leaf certificates using the 10-year local CA (`ca.key`), with `sudo kubeadm certs renew all`.
3. Restart the control-plane static pods with `crictl stopp $(crictl pods --name 'kube-apiserver|kube-controller-manager|kube-scheduler|etcd' -q)`.
4. Copy the renewed `/etc/kubernetes/admin.conf` to `$HOME/.kube/config`. If the worker node `/etc/kubernetes/kubelet.conf` certificates also expired without rotation, regenerate them with `kubeadm kubeconfig user --org system:nodes --client-name system:node:<node>`, and restart `kubelet`.
</details>

<details>
<summary>13. What does `Velero` back up that an `etcd` snapshot does NOT, and what are its two volume backup modes?</summary>

An `etcd` snapshot is an all-or-nothing image of the cluster's whole `etcd` store. You cannot easily pull one accidentally deleted namespace, such as `team-a`, out of an `etcd` `.db` file and restore it into a live cluster without rewinding every other namespace. Also, `etcd` does not contain the actual file data inside `PersistentVolume`s.

**Velero** queries the Kubernetes API and exports structured JSON or YAML per namespace or label into S3 or GCS object storage. It also backs up PVC data in two modes.

1. **Native CSI `VolumeSnapshot`s**, which are fast array or cloud block snapshots coordinated through the CSI snapshotter API.
2. **File-system backup with `Kopia` or `Restic`.** A node daemon reads the mounted file system and uploads deduplicated, encrypted chunks straight to S3 or GCS. This works with **any** storage type, including NFS, `emptyDir` or on-prem volumes without CSI snapshot support, and it enables cross-provider restores.
</details>

<details>
<summary>14. Why do database or checkpoint PVCs backed up while the application is actively writing need Velero `pre` and `post` Backup Hooks?</summary>

A block or file-system snapshot taken while PostgreSQL, MySQL, Qdrant or a metadata database is still flushing dirty memory buffers gives you a crash-consistent backup, or even a corrupted one. It does not give you an application-consistent backup.

Configure the `pre` hook (`pre.hooks.backup.velero.io/command`, for example running `CHECKPOINT` or `pg_backup_start`, or `fsfreeze --freeze /data`). It flushes and freezes writes for the 1–2 seconds the snapshot takes. Then configure the `post` hook (`post.hooks.backup.velero.io/command`, running `fsfreeze --unfreeze /data`), which resumes writes straight away.
</details>

<details>
<summary>15. What dangerous side effect can happen if you restore a production Velero backup (or `etcd` snapshot) into a DR test cluster that has network/cloud access to production?</summary>

If the restored DR test cluster runs **`external-dns`**, **`cloud-controller-manager`**, **`aws-load-balancer-controller`**, or CronJobs and operators with production cloud credentials, several things can go wrong.

- `external-dns` in the test cluster can overwrite production Route53 or Cloud DNS records so that they point at the test cluster.
- `cloud-controller-manager` in the test cluster can modify or delete production cloud LoadBalancers, or detach RWO disks.
- Restored CronJobs or webhooks can send duplicate billing emails, or mutate external production databases.

Always run DR test restores in an isolated VPC or account. Strip the `LoadBalancer` IPs and `external-dns` annotations with Velero restore modifiers, or restore with `restoreStatus: false` and paused controllers.
</details>

<details>
<summary>16. Define `RPO` (Recovery Point Objective) and `RTO` (Recovery Time Objective), and explain why their targets and mechanisms differ between (a) LLM Inference, (b) 1,000-GPU Training, and (c) Platform Metadata DBs.</summary>

- **`RPO` (Recovery Point Objective)** is the maximum acceptable age of the data you lose, measured backward from the outage. For example, `RPO = 30 min` means at most 30 minutes of writes or progress are lost.
- **`RTO` (Recovery Time Objective)** is the maximum acceptable downtime, measured forward from the start of the disaster until the service is restored and serving. For example, `RTO = 15 min`.

The targets and mechanisms differ by workload.

1. **Stateless LLM Inference (`RPO = 0, RTO = 1–5 min`)** has no mutable runtime state. Run it active-active, or as a warm standby across 2 zones or clusters, with model weights pre-replicated in object storage or NVMe. Shift traffic with DNS or the Gateway API.
2. **1,000-GPU Distributed Training (`RPO = 1 checkpoint interval (~15–30 min), RTO = hours`)** cannot afford 1,000 idle standby GPUs in a second region, which would cost $2M+/month. Instead, asynchronously replicate checkpoints (`RPO <= 30 min`) to cross-region object storage. On regional loss, resume training from the latest replicated checkpoint on surviving or reallocated GPU capacity (`MultiKueue`).
3. **Platform Metadata DBs (`MLflow`, `Harbor`, `Keycloak`, `Airflow`: `RPO <= 5 min, RTO <= 30 min`)** use streaming WAL replication (`CloudNativePG` or `Patroni` to S3), together with cross-region object storage replication.
</details>

<details>
<summary>17. Why must `etcd` backups and `Velero` object-store buckets be configured with **Object Lock (`WORM` Immutability)** in your ransomware / compromise DR plan?</summary>

If an attacker compromises `cluster-admin` credentials, or a CI/CD runner with write access to the backup S3 or MinIO bucket, the attacker's first move before encrypting or wiping the cluster is `aws s3 rm --recursive s3://dr-bucket/`. Configure S3 Object Lock in Compliance or Governance mode, with WORM retention of 14–30 days, in a separate cloud account or IAM boundary. Then even root or admin credentials in the production cluster cannot delete or overwrite the historical `etcd` and Velero backups.
</details>

<details>
<summary>18. What is the emergency recovery procedure if a broken `MutatingAdmissionWebhook` or `ValidatingAdmissionWebhook` (`failurePolicy: Fail`) locks up the cluster so NO Pods (including the webhook's own fix) can be created?</summary>

`DELETE` and `PATCH` on the `ValidatingWebhookConfiguration` or `MutatingWebhookConfiguration` objects themselves are not intercepted by pod webhooks. So use your admin kubeconfig to bypass or remove the broken webhook right away.

```bash
kubectl get validatingwebhookconfigurations,mutatingwebhookconfigurations
# Either patch failurePolicy to Ignore:
kubectl patch validatingwebhookconfiguration <broken-webhook> --type='json' \
  -p='[{"op": "replace", "path": "/webhooks/0/failurePolicy", "value": "Ignore"}]'
# Or delete the webhook configuration in an emergency:
kubectl delete validatingwebhookconfiguration <broken-webhook>
```

Once the webhook pod is repaired and running, re-apply the webhook configuration. Exclude `kube-system` and the webhook's own namespace with a `namespaceSelector`.
</details>

<details>
<summary>19. On an air-gapped bare-metal GPU cluster (such as NVIDIA Base Command Manager, `bcm11-containerization` Appendix C), what extra preparation is required before running a Kubernetes minor upgrade?</summary>

The nodes on an air-gapped cluster cannot reach `registry.k8s.io`, `nvcr.io`, or the public Ubuntu or RHEL package mirrors, so the preparation has to happen first.

1. Run `kubeadm config images list --kubernetes-version v1.31.x` to get the exact list of image tags you need. The list covers `kube-apiserver`, `kube-controller-manager`, `kube-scheduler`, `kube-proxy`, `etcd`, `coredns` and `pause`.
2. Pull the images, verify their signatures, and push them into the cluster's local air-gapped registry, along with the target CNI and GPU Operator images. That registry is Harbor or the local BCM registry. Then configure `imageRepository` in `ClusterConfiguration`, or set up `containerd` `hosts.toml` mirrors.
3. Stage the target `kubeadm`, `kubelet` and `kubectl` `.deb` or `.rpm` packages in the local OS repository mirror on the head node. Do this before you start `cm-kubernetes-setup` or `kubeadm upgrade`.
</details>

<details>
<summary>20. What should a quarterly "Disaster Recovery Game Day" test on an AI Kubernetes platform, and what metrics prove it succeeded?</summary>

Your quarterly DR Game Day must run the written runbooks hands-on. An on-call engineer who did *not* write the runbook should lead it. It covers three drills.

1. **Control-plane and namespace restore drill:** Restore the latest automated `etcd` snapshot and `Velero` backup into an isolated sandbox cluster. Then verify API health, Secret decryption and database checksums.
2. **Inference failover drill:** Simulate a zone or cluster outage, and shift live synthetic traffic to the secondary cluster or zone. Measure the achieved `RTO` (target $< 5$ min) and the number of dropped requests.
3. **Training checkpoint resume drill:** Kill a multi-node training job, and restore its latest cross-region or object-store checkpoint on a second cluster or pool. Verify that training resumes cleanly from the expected global step. The achieved `RPO` must be $\le$ 1 checkpoint interval, and the loss curve must match.
</details>

## 5.21 Certificates, identity, admission control and policy

### 1. The Kubernetes PKI

Suppose an API call fails with a certificate error, and you need to know which certificate caused it. That question is much easier to answer once you know how the cluster's certificates fit together. A kubeadm cluster keeps a small public key infrastructure, or PKI, in `/etc/kubernetes/pki`. PKI is the whole system of certificates, keys and the authorities that vouch for them. Every certificate in it is issued by a self-managed CA, and the diagram below shows who signs whom.

Think of the PKI as a passport office. A certificate authority, or CA, is the office that stamps passports with its seal. Anyone who trusts that seal can accept a passport without checking the holder in person. A leaf certificate is an end-user passport. It proves an identity, but it cannot stamp anything for anyone else. The arrows in the diagram are the stamps. Each arrow means "signed by," so you read the diagram from the top down.

The cluster CA sits at the top of most of this tree. There are three root CAs in total: the cluster CA, the etcd CA and the front-proxy CA. Each one is a separate trust domain, which means a set of certificates that all accept the same CA. A certificate signed by one CA is not accepted by a component that trusts a different one. The CA private keys live on control-plane nodes, and you should back them up offline, as chapter 5.20 explains. Leaf certificates are valid for **1 year** by default. The CAs themselves last 10 years.

The service account signing key pair (`sa.key` and `sa.pub`) is different. It is a key pair, not a certificate, and it signs service account tokens. Those tokens are JWTs (JSON Web Tokens), which are signed strings that carry claims such as "this token belongs to this service account." The public key verifies the signature. If you rotate that key, existing tokens stop working unless the cluster accepts more than one key at the same time.

Each kubelet carries two certificates, and it helps to know why. The client certificate proves who is calling the API server, so the API server knows which node is talking to it. The serving certificate proves who is answering on the kubelet API, which runs on port 10250, so a caller can check it reached the right node. The client certificate renews itself when `rotateCertificates` is set. By default the serving certificate is self-signed, unless `serverTLSBootstrap` is set and the request gets approved.

Aggregated API servers and webhooks also depend on certificates. They trust their callers through CA bundles, which are lists of CA certificates that a caller accepts. The bundles are stored in `APIService.spec.caBundle` and in the `caBundle` field of each webhook configuration. cert-manager's CA injector keeps those bundles current. Managed services hide the control-plane PKI from you, but you still manage workload certificates, webhook certificates, ingress certificates, mTLS between services, and OIDC.

#### Inspecting and renewing

Renewal is a job you will do sooner or later, and it is far easier to do calmly on a quiet afternoon than in the middle of an outage. Run these commands when you need to check expiry or renew a certificate. The renewal steps run on every control-plane node.

```bash
sudo kubeadm certs check-expiration                       # lists leaf certs, expiry, residual time, CA
sudo openssl x509 -in /etc/kubernetes/pki/apiserver.crt -noout -subject -issuer -dates -ext subjectAltName
sudo kubeadm certs renew all                              # renews kubeadm-managed leafs (not CAs); on each control-plane node
# restart the static pods to load new certs:
sudo mv /etc/kubernetes/manifests/kube-apiserver.yaml /tmp/ && sleep 20 && sudo mv /tmp/kube-apiserver.yaml /etc/kubernetes/manifests/
# (or restart kubelet; same for controller-manager, scheduler, etcd)
sudo cp /etc/kubernetes/admin.conf ~/.kube/config         # admin.conf embeds a client cert that was renewed
kubectl get csr                                           # kubelet serving CSRs pending approval?
```

Read the commands in order, because each one answers a question that the next one depends on. The first command lists each leaf certificate with its expiry date and the CA that signed it. The `openssl` line opens one certificate and prints who issued it, which names it covers and when it starts and ends, so you can confirm the file on disk matches what you expect. The renewal command covers leaf certificates only, not CAs. Renewing a leaf does not change the CA, so nothing downstream needs new trust.

The restart step is the part people forget. A renewed file on disk does nothing until the process that reads it starts again. For a static pod, the kubelet runs the pod from a manifest file in `/etc/kubernetes/manifests`. Moving the manifest out makes the kubelet stop the pod, and moving it back makes the kubelet start it again. The `sleep` gives the kubelet time to notice the file has gone before the file returns. You can also restart the kubelet itself, which has the same effect on the controller-manager, the scheduler and etcd. Finally, copy `admin.conf` into your kubeconfig, because `admin.conf` embeds a client certificate that was renewed, and an old copy in `~/.kube/config` will keep presenting the expired one.

`kubeadm upgrade` renews certificates automatically, which is one more reason to upgrade at least yearly. If renewal fails, the message `x509: certificate has expired or is not yet valid` shows up in kubectl, kubelet and API server logs. Control-plane components then crash-loop, and nodes go NotReady. Think of this message as a passport that has expired at the border. Nothing inside the country changed, but nobody on the far side will accept the document.

Set up alerts so you learn about expiry before it breaks anything. A warning alert gives you days or weeks to act, and an outage gives you minutes. Useful signals include Prometheus `apiserver_client_certificate_expiration_seconds_bucket`, `kubelet_certificate_manager_client_ttl_seconds`, cert-manager's `certmanager_certificate_expiration_timestamp_seconds`, the `x509-certificate-exporter`, and blackbox probes of the API endpoint's certificate.

### 3. Admission control

Suppose a developer applies a Pod that requests more GPUs than the policy allows. Something has to stop that request before it reaches etcd. Admission runs after authentication and authorization, and before the object is persisted (5.5). Think of the API server as a building with a security desk. Authentication asks who you are, authorization asks whether you may do this kind of thing, and admission looks at the specific object you are trying to bring in. Admission can change the object, or it can turn the object away. There are several kinds of admission, and the table below lists them by phase:

| Phase | Mechanism | Examples |
|---|---|---|
| **Built-in mutating** | Compiled into the API server (enable/disable via `--enable-admission-plugins`) | `NamespaceLifecycle`, `LimitRanger`, `ServiceAccount`, `DefaultStorageClass`, `DefaultTolerationSeconds`, `MutatingAdmissionWebhook`, `Priority`, `RuntimeClass`, `StorageObjectInUseProtection`, `TaintNodesByCondition`, `ExtendedResourceToleration` (opt-in) |
| **Mutating webhooks** | External HTTPS service called with `AdmissionReview`; returns JSON patches | Istio sidecar injector, Kyverno mutate, cert-manager CA injector, custom GPU defaults |
| **Validating built-in** | | `ResourceQuota`, `PodSecurity`, `NodeRestriction`, `Priority`, `ValidatingAdmissionPolicy`, `ValidatingAdmissionWebhook`, `CertificateApproval/Signing/SubjectRestriction` |
| **Validating webhooks** | External services return allow/deny with message | OPA Gatekeeper, Kyverno validate, image policy webhooks, custom checks |
| **ValidatingAdmissionPolicy (VAP)** | In-process, declarative **CEL** expressions; `ValidatingAdmissionPolicy` + `ValidatingAdmissionPolicyBinding` (with params) | Cheap, no webhook latency/availability risk; GA in recent releases; `MutatingAdmissionPolicy` (CEL mutations) arriving |

The table is a lookup, so read it by column. The first two rows tell you where a check lives. Built-in checks are compiled into the API server, and webhook checks are separate services that the API server calls. The last row is the newest option. It runs inside the API server, like the built-in checks, but the rule itself is a short CEL expression that you write in YAML. CEL (Common Expression Language) is a small expression language, the same kind of logic you would write in a filter. You will see CEL again in the VAP example below.

Every registration object is either a `MutatingWebhookConfiguration` or a `ValidatingWebhookConfiguration`. Its `rules` set the operations and the apiGroups, versions and resources it matches. Its `clientConfig` names a service or a URL, together with a `caBundle`. The `failurePolicy` is `Fail` or `Ignore`, and `timeoutSeconds` should stay at 30 or below, ideally 10 or less. Other fields narrow the scope further: `matchPolicy`, `namespaceSelector`, `objectSelector`, and `matchConditions`, which are CEL pre-filters. `sideEffects` takes `None` or `NoneOnDryRun`. `admissionReviewVersions` lists the supported versions, and a mutating webhook also sets `reinvocationPolicy`. The registration object is the phone book entry. It says which calls to send to the webhook, where to send them and how to trust the answer.

The VAP example below shows how a declarative policy works without any webhook server. There is no HTTPS endpoint to run and no certificate to renew, because the rule lives inside the API server.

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

Walk through the expression in the `gpus` variable from the inside out. For each container, the expression checks whether the container sets a GPU limit. If it does, the expression reads that number. If it does not, the expression counts zero. Then `.sum()` adds the per-container numbers into one total for the whole Pod. The two `validations` lines then check that total. The policy counts the GPUs requested by each Pod. Its first rule caps the total at 8, and its second rule requires a `priorityClassName` on any Pod that asks for GPUs. A priority class tells the scheduler how important the Pod is when the cluster runs short of room, so a GPU job is less likely to be pushed aside by lower-value work. The binding applies the policy to namespaces labelled `env: prod`, and it takes the actions `Deny` and `Audit`. `Deny` rejects the request, and `Audit` writes a record of the decision to the audit log. The comment on the `validationActions` line lists the other option, `Warn`, which shows a warning to the user without blocking.

Webhooks are production-critical, so design them with care (5.5). Run at least 2-3 replicas, behind a PodDisruptionBudget and anti-affinity, for high availability. A PodDisruptionBudget limits how many replicas a drain can take down at once, and anti-affinity spreads the replicas across nodes so one node failure does not remove them all. Keep each webhook fast, typically under 100 ms. Make it idempotent, which means that running it twice on the same request gives the same result as running it once. Keep external dependencies out of the request path. Use `failurePolicy: Ignore` for non-security-critical mutations, and reserve `Fail` for cases where a bypass is worse than an outage. Exclude `kube-system` and the webhook's own namespace, so a webhook cannot block the creation of its own pods. Scope it with selectors, renew its certificate automatically, and expose metrics such as `apiserver_admission_webhook_admission_duration_seconds` and the rejection counters. Mark it dry-run safe with `sideEffects: None`, test it with `kubectl --dry-run=server`, and document a break-glass procedure that deletes the webhook configuration. A break-glass procedure is the written emergency path for when a webhook blocks everything, and the person on call should be able to follow it at night without guessing.

In *Production Kubernetes*, Chapter 8 (*Admission Control*), the authors contrast built-in, or in-tree, controllers with custom Go webhooks. The built-in `NamespaceLifecycle` controller rejects any `CREATE` request inside a Namespace whose `status.phase == Terminating`. It also creates the `default`, `kube-system` and `kube-public` namespaces automatically. Custom webhooks are usually built with controller-runtime and Kubebuilder instead:

- **controller-runtime `Handle` and `PatchResponseFromRaw`:** Writing RFC 6902 `JSONPatch` arrays by hand is tedious. RFC 6902 is the standard format for describing a list of edits to a JSON document. With controller-runtime, you implement `func (w *Webhook) Handle(ctx context.Context, req admission.Request) admission.Response`. The handler decodes `req.Object.Raw` into a typed Go struct, such as a Cluster API `VSphereMachine` that checks `vm.Annotations["infoblox"]`. It then mutates the struct fields, for example by allocating an IP from Infoblox. Next, it marshals the modified struct to `marshaledVM` and returns **`admission.PatchResponseFromRaw(req.Object.Raw, marshaledVM)`**. That call computes the JSONPatch diff between the original raw request and the mutated struct for you. You write normal Go code, and the library works out the list of edits.
- **Kubebuilder webhook code-generation markers:** A single comment marker above the Go handler generates the `MutatingWebhookConfiguration` YAML for you: `// +kubebuilder:webhook:path=/infoblox-ipam,mutating=true,failurePolicy=fail,groups="infrastructure.cluster.x-k8s.io",resources=vspheremachines,verbs=create;update,versions=v1alpha3,name=infoblox.mutations.io`

#### How a request moves through admission

Consider a request to create a Pod. Admission control sits between authorization and storage, and every request follows the same path. First the server authenticates the client and checks RBAC, to confirm the caller may perform the action, such as creating a Pod in one Namespace. Only then does admission begin. Think of it as a row of checkpoints. Each checkpoint can adjust the request or turn it away, and the order never changes.

Mutating controllers run first, so they can change the resource before later steps see it. The built-in Service Account controller is a good example, and it is on by default. When a Pod arrives without a `serviceAccount` field, the controller sets it to the `default` ServiceAccount for the Namespace. It also adds `ImagePullSecrets` and a volume, so the Pod can reach its ServiceAccount token. An image pull secret is the credential the kubelet uses to download a private image, and the token volume is the file the app reads to call the API.

Next comes schema validation. It checks that the object matches the defined schema, including required fields. Because mutation runs first, validation sees the finished object. That ordering lets mutating controllers fill in fields that the schema would otherwise reject as missing.

The last stop before etcd is the set of validating controllers. They cannot change the object. They can only admit or reject it. Their job is operational logic, such as "is this Namespace still accepting new objects?", not checking the shape of the data. The `NamespaceLifecycle` controller is a clear case. For a `CREATE` request, it checks the Namespace phase:

```go
// ensure that we're not trying to create objects in terminating Namespaces
if a.GetOperation() == admission.Create {
	if namespace.Status.Phase != v1.NamespaceTerminating {
		return nil
	}
	err := admission.NewForbidden(a, fmt.Errorf("unable to create new content in namespace %s because it is being terminated", a.GetNamespace()))
	if apierr, ok := err.(*errors.StatusError); ok {
		apierr.ErrStatus.Details.Causes = append(apierr.ErrStatus.Details.Causes,
			metav1.StatusCause{
				Type:    v1.NamespaceTerminatingCause,
				Message: fmt.Sprintf("namespace %s is being terminated", a.GetNamespace()),
				Field:   "metadata.namespace",
			})
	}
	return err
}
```

If the Namespace is not terminating, the controller returns nothing, and the request passes. If it is terminating, the controller returns an API error saying the Namespace is being terminated, and the request is denied. Put simply, a Namespace that is shutting down stops accepting new objects. This is why deleting a Namespace takes a while. Its existing objects are removed, and the door stays closed to anything new until the last one is gone.

> **Note:** A request must pass every validating admission controller before it is stored. One rejection is enough to deny it.

### 4. Pod Security Standards and Admission

Suppose a training Pod runs in a namespace with no security settings at all. What can that Pod do to the node it lands on? The Pod Security Standards answer that question with three profiles. Each profile is cumulative, so every level includes the rules of the one before it.

| Profile | Meaning | Blocks (selection) |
|---|---|---|
| **Privileged** | Unrestricted | Nothing |
| **Baseline** | Prevents known privilege escalations; minimal friction | hostNetwork/hostPID/hostIPC, privileged containers, hostPath volumes, host ports, most added capabilities (allows default set), unsafe sysctls, `procMount` unmasked, AppArmor/SELinux overrides, windows HostProcess |
| **Restricted** | Hardened best practice | Baseline + must run as non-root, `allowPrivilegeEscalation: false`, drop `ALL` capabilities (add only `NET_BIND_SERVICE`), `seccompProfile: RuntimeDefault/Localhost`, restricted volume types (configMap, csi, downwardAPI, emptyDir, ephemeral, persistentVolumeClaim, projected, secret) |

The table is the reference you come back to when a Pod is rejected and you need the exact rule. Read the rows as steps on a ladder. Privileged is the top floor with no walls, baseline puts the most dangerous doors behind locks, and restricted adds the habits that good workloads follow anyway, such as running as a non-root user. A Pod that passes restricted passes baseline too, because each level keeps every rule from the level below.

Pod Security Admission is built in, and it replaces the PodSecurityPolicy that was removed in 1.25. You configure it per namespace with labels, as shown below. A label is a key and value you attach to an object, and the API server reads these particular labels as instructions for the namespace.

```bash
kubectl label ns team-a pod-security.kubernetes.io/enforce=baseline pod-security.kubernetes.io/enforce-version=latest \
  pod-security.kubernetes.io/warn=restricted pod-security.kubernetes.io/audit=restricted
```

Each mode does something different. `enforce` rejects a violating Pod, `audit` records the violation in the audit log, and `warn` shows a warning to the client. Think of the three modes as three levels of firmness. Enforce is the locked door, audit is the camera that records who walked past, and warn is the sign that tells people the rule is coming. Cluster-wide defaults and exemptions, such as usernames, runtime classes and namespaces, live in the `AdmissionConfiguration`. A safe rollout starts with `warn` and `audit` at `restricted`. You fix the workloads that appear in those warnings, and only then switch to `enforce`. Following that order means no team is surprised by a Pod that suddenly will not start.

*Kubernetes: Up and Running*, Chapter 19 (*Securing Applications in Kubernetes*), shows four practical tools for auditing and hardening Pod security. Each tool answers a different question, so it helps to match the tool to the question before you run it.

1. **Inspecting inside-container security posture with amicontained (`r.j3ss.co/amicontained:v0.4.9`):** Running amicontained inside a Pod prints the active container runtime, the enabled namespaces (`pid: true, user: false`), the AppArmor profile (`docker-default (enforce)` or `unconfined`), the bounding Linux capabilities (`chown`, `dac_override`, `net_raw`, `setuid`, and so on), the seccomp status (`disabled` vs `filtering`), and the exact count of blocked syscalls. A syscall is a request a program makes to the kernel, such as opening a file, and a blocked one is refused before the kernel acts on it.
2. **Cluster-wide Pod Security dry-run preview (`--dry-run=server`):** Before you enforce `baseline` or `restricted` on existing namespaces, run a server-side dry-run label across all namespaces. It reports every existing Pod that would violate the standard, and it changes no namespace: `kubectl label --dry-run=server --overwrite ns --all pod-security.kubernetes.io/enforce=baseline`
3. **Stronger workload isolation with RuntimeClass (`gvisor`, `firecracker` / `kata`):** Setting `spec.runtimeClassName: firecracker` (or `gvisor` / `kata`) routes the Pod through a sandboxed or VM-isolated CRI runtime handler, instead of the standard shared-kernel `runc`. A sandboxed runtime puts a second layer between the app and the real kernel, which makes a kernel bug harder to reach.
4. **Benchmarking node and control-plane configurations with kube-bench:** Running kube-bench as a Job checks the live cluster against the **CIS Kubernetes Benchmark**. Checks include `4.2.1 Ensure that the --anonymous-auth argument is set to false`, `4.2.4 Ensure that the --read-only-port argument is set to 0`, `4.2.6 Ensure that the --protect-kernel-defaults argument is set to true`, and `4.2.12 Verify that the RotateKubeletServerCertificate argument is set to true`. Each check prints `[PASS]`, `[WARN]` or `[FAIL]`, together with exact remediation steps. The CIS Benchmark is a published checklist of secure settings, and each check number points to one line of it.

GPU clusters need some exceptions. The GPU Operator, device plugin, DCGM exporter, NVIDIA driver containers, Network Operator, CNI agents, CSI node plugins and node-problem-detector all need privileged, hostPath or hostNetwork access. They usually live in dedicated system namespaces labelled `privileged`. Those agents touch the hardware and the node itself, so they cannot run as ordinary tenant Pods. Tenant training Pods can usually meet `baseline`, since they need no hostPath or privileged access and get their GPUs through the device plugin. Many can also meet `restricted`, if their images run as non-root. RDMA workloads are harder. They need `IPC_LOCK`, which `baseline` does not allow, because `IPC_LOCK` is not in its default capability set. That calls for a policy exception, or a profile-level allowance through a policy engine or a namespace label. Document each exception per namespace, rather than weakening the cluster default. A written exception is easy to review later, and a weakened default quietly affects every team.

### 7. Troubleshooting

When you see certificate or admission failures, they often look like general cluster trouble. A broken control plane, a failing kubectl call and a stuck node can all look alike at first. The symptom in the first column usually points to a specific cause, and the table below pairs each symptom with its likely cause and fix. Start from the symptom you see, not from the component you suspect.

| Symptom | Likely cause | Fix |
|---|---|---|
| `x509: certificate has expired` (kubectl/kubelet/API) | Leaf cert expiry | `kubeadm certs renew`, restart components; add expiry alerts |
| Nodes NotReady after year; kubelet logs TLS errors | Kubelet client cert rotation failed or CA mismatch | Re-bootstrap kubelet, check CSR approvals, `rotateCertificates` |
| `kubectl logs` fails: certificate signed by unknown authority / no SAN | Kubelet serving cert self-signed or CSR unapproved | Enable `serverTLSBootstrap`, approve CSRs, install approver |
| Webhook `failed calling webhook ... x509` / `context deadline exceeded` | Expired/mismatched `caBundle`, webhook down/slow | Fix cert/CA injection, scale webhook, adjust timeout/failurePolicy |
| All pod creations rejected | Broken validating webhook with `Fail` | Delete/patch the webhook configuration, restore service, add exclusions |
| Pod rejected by PSA | Profile violation | Read message; fix securityContext or label namespace appropriately |
| Policy not applied | Wrong match, `background`/audit mode only, engine pods down, namespace excluded | Check policy reports, engine logs, `kubectl get cpol -o yaml` status |
| Kyverno/Gatekeeper slow API | Heavy policies, many resources, external lookups | Optimise rules, scope with selectors, scale replicas |
| OIDC login fails | Clock skew, wrong issuer/audience, CA trust, groups claim missing | API server logs, token claims (`jwt.io`/`jq`), `kubectl auth whoami` |
| Impersonation denied | Missing `impersonate` permission | RBAC for impersonate verbs on users/groups/serviceaccounts |
| CSR stuck Pending | No approver | Approve manually or deploy approver |
| ServiceAccount tokens invalid after maintenance | `sa.key` rotated without keeping old public key | Keep old key in `--service-account-key-file` list during rotation |

When you hit a failure, read the symptom first and work through its row. Then check the fix against the section that explains it, so you know why the fix works and not only that it does. The lab exercises return to three of these failures, so you can practise them: an expired webhook caBundle, kubectl logs failing after serverTLSBootstrap is enabled, and invalid ServiceAccount tokens after sa.key is rotated.

### 9. Common mistakes

Most of the failures in this chapter come from a small set of habits, and they fall into three groups. The first group is about certificates. Watch for teams that ignore certificate expiry until the cluster dies, or that do not monitor it, renew kubelet serving certificates, or protect their CA keys. Others treat client certificates as revocable, or they issue long-lived admin certificates to humans. Each of these mistakes works fine for months, which is why it survives until the day it breaks.

The second group is about admission. Webhooks run with `Fail` and no exclusions, run as a single replica, make slow external calls, or let their certificates expire. Policies roll out cluster-wide without an audit phase, block the system namespaces, or leave exceptions undocumented. Overly permissive exceptions are another trap, such as privileged access everywhere because GPU pods need something. The fix is almost always narrower: a namespace-scoped exception with an expiry date, written down where the team can see it.

The third group is about tooling and identity. Teams use Kyverno or Gatekeeper to compensate for missing RBAC, or the reverse. They write policies that depend on mutable tags or unverifiable data, and they let admission latency affect API performance. Policies you edit by hand in the cluster, or write without tests, are hard to trust. Mixing identity prefixes lets IdP users collide with system identities.

Finally, remember that rotation has side effects. If you rotate `sa.key` without keeping the old public key, existing tokens break.

### 10. Interview angles

These are the interview questions this chapter prepares you for. Each one draws on the sections above.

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
<summary>1. What are the three Root Certificate Authorities (CAs) and the non-CA keypair created by kubeadm in `/etc/kubernetes/pki`, and why are they separated into three trust domains?</summary>

1. **Cluster CA (`ca.crt` / `ca.key`, 10-year validity):** It signs the `kube-apiserver` serving certificates, `apiserver-kubelet-client`, the kubelet client and serving certificates, the `controller-manager` and `scheduler` client certificates, and `admin.conf`.
2. **etcd CA (`etcd/ca.crt` / `etcd/ca.key`, 10-year validity):** It is used strictly for mutual TLS between etcd peers (`etcd/peer.crt`), the etcd server (`etcd/server.crt`), and the `kube-apiserver` etcd client (`apiserver-etcd-client.crt`). Keeping etcd in its own CA means a valid Kubernetes user or kubelet client certificate, signed by the cluster CA, cannot connect directly to `etcd:2379`.
3. **Front-proxy CA (`front-proxy-ca.crt` / `front-proxy-ca.key`, 10-year validity):** It covers mutual TLS between `kube-apiserver` (`front-proxy-client.crt`) and aggregated API servers, such as `metrics-server` and custom `APIService`s. That stops normal user client certificates from spoofing `X-Remote-User` identity headers to aggregated APIs.
4. **ServiceAccount signing keypair (`sa.key` / `sa.pub`):** This is an RSA or ECDSA keypair, not an X.509 CA. `kube-controller-manager` and `kube-apiserver` use it to sign and verify ServiceAccount JWT tokens.
</details>

<details>
<summary>2. How do you rotate the ServiceAccount signing key (`sa.key` / `sa.pub`) without invalidating all currently running Pods' tokens?</summary>

`kube-apiserver` accepts `--service-account-key-file` more than once, for public-key verification. The `--service-account-signing-key-file` flag, along with `kube-controller-manager`'s `--service-account-private-key-file`, names the single private key that signs new tokens. Rotate the key in four steps:
1. Generate `sa-new.key` and `sa-new.pub`.
2. Add `--service-account-key-file=/etc/kubernetes/pki/sa-new.pub` alongside the existing `sa.pub` on all `kube-apiserver` instances, and restart them. Then every API server trusts both the old and the new signatures.
3. Switch `--service-account-signing-key-file` to `sa-new.key`, with `sa-new.pub` as the first verifier.
4. Wait until all bound tokens signed by the old key have rotated, for example more than 24 hours. Delete any legacy token Secrets if present, and then remove the old `sa.pub`.
</details>

<details>
<summary>3. Why does `kube-controller-manager` automatically approve kubelet CLIENT certificate CSRs (`kubernetes.io/kube-apiserver-client-kubelet`), but does NOT auto-approve kubelet SERVING certificate CSRs (`kubernetes.io/kubelet-serving`)?</summary>

- **Client CSR (`kube-apiserver-client-kubelet`):** It lets the node authenticate only as a client (`system:node:<name>`). The `Node` authorizer and the `NodeRestriction` admission plugin restrict it further.
- **Serving CSR (`kubelet-serving`, requested when `serverTLSBootstrap: true` is set):** It carries IP addresses and DNS Subject Alternative Names (SANs) that `kube-apiserver` trusts when it connects to `:10250/exec` and `/logs`. If `kube-controller-manager` auto-approved every serving CSR without checking that the requesting node owns those IPs and DNS names, a compromised worker could request a serving certificate with another node's or an internal service's name. It could then carry out a man-in-the-middle attack. Use **kubelet-csr-approver** to validate node IP and hostname ownership before approving serving CSRs.
</details>

<details>
<summary>4. When issuing a user X.509 client certificate via the `certificates.k8s.io/v1` `CertificateSigningRequest` API (*Production Kubernetes*, Chapter 10), how are the Kubernetes `Username` and `Groups` encoded in the certificate?</summary>

In Kubernetes X.509 client certificate authentication, the certificate Subject's Common Name (`CN`) becomes the Kubernetes username. For example, `/CN=jane` gives the user `jane`. Each Organization (`O`) field becomes a group. For example, `/CN=jane/O=team-a-researchers/O=ml-platform` gives the groups `team-a-researchers` and `ml-platform`. Never set `O=system:masters` on a user certificate, because `system:masters` bypasses RBAC completely.
</details>

<details>
<summary>5. Why should you configure `--oidc-username-prefix=oidc:` and `--oidc-groups-prefix=oidc:` on `kube-apiserver` (or in `AuthenticationConfiguration`)?</summary>

Without a prefix, an OIDC identity provider could issue a user or group claim named `system:admin`, `system:node:w1` or `system:masters`, or one that collides with a local certificate identity. The OIDC user could then impersonate a privileged Kubernetes system identity or group. Prefixing every OIDC username and group with **`oidc:`** (for example `oidc:jane@example.com` or `oidc:team-a`) keeps external IdP claims completely separate from internal `system:*` identities.
</details>

<details>
<summary>6. In *Production Kubernetes* Chapter 10, what are the security vulnerabilities of kube2iam and kiam, and how does IRSA (`IAM Roles for Service Accounts`) fix them?</summary>

- **kube2iam flaw:** It runs on every worker node and needs the worker's EC2 instance profile to assume every IAM role that any Pod on the cluster uses. A container breakout or proxy bypass on one node therefore compromises all of those roles.
- **kiam flaw:** It concentrates role assumption on dedicated `kiam-server` nodes. But if a user submits a Pod with `spec.nodeName` set to a server node, the Pod bypasses `kube-scheduler`. Racing the agent's IP-to-Pod cache at container startup has a similar effect. Either way, the Pod can reach `169.254.169.254` and assume unauthorized roles.
- **IRSA fix:** It removes metadata proxying entirely. A mutating webhook injects a short-lived, audience-bound Projected ServiceAccount Token (`PSAT`, with `audience: sts.amazonaws.com`) and sets `AWS_ROLE_ARN` and `AWS_WEB_IDENTITY_TOKEN_FILE`. The AWS SDK calls `sts:AssumeRoleWithWebIdentity` directly, and AWS IAM verifies the JWT signature against the cluster's OIDC `.well-known/openid-configuration` and `JWKS` keys.
</details>

<details>
<summary>7. In *Production Kubernetes* Chapter 10, how does `SPIFFE`/`SPIRE` solve the "Secure Introduction" problem across bare-metal, VM, and Kubernetes clusters without storing initial secrets in containers?</summary>

1. **Node attestation (`spire-agent` -> `spire-server`):** Each node's `spire-agent` proves its identity to `spire-server` with platform evidence that can be verified. Examples include a Kubernetes Projected ServiceAccount Token through `k8s_psat`, AWS or GCP instance identity documents, or TPM hardware quotes.
2. **Workload attestation (over `unix:///run/spire/sockets/agent.sock`):** A container connects to the local Unix socket without any pre-shared secret. `spire-agent` checks the caller's kernel PID (`SO_PEERCRED`). It then asks kubelet and `containerd` to verify `k8s:ns`, `k8s:sa`, `k8s:pod-label` and `k8s:container-image` (or the binary's SHA-256 hash). It matches these against `spire-server` registration entries, and it returns a short-lived **X.509-SVID** or **JWT-SVID**, such as `spiffe://production-trust-domain/service-a`.
</details>

<details>
<summary>8. In *Production Kubernetes*, Chapter 8, what does the built-in `NamespaceLifecycle` admission controller do?</summary>

`NamespaceLifecycle` is a built-in ("in-tree") admission controller with three main jobs:
1. It rejects any `CREATE` request in a Namespace that is `Terminating`. This stops new objects from appearing while kube-controller-manager is emptying and deleting the Namespace.
2. It rejects any request that targets a Namespace that does not exist.
3. It prevents deletion of the three system namespaces (`default`, `kube-system`, `kube-public`), and it makes sure they exist.
</details>

<details>
<summary>9. In *Production Kubernetes*, Chapter 8, how does controller-runtime's `admission.PatchResponseFromRaw(req.Object.Raw, marshaledObj)` simplify writing a Mutating Admission Webhook in Go?</summary>

When you write a raw HTTP mutating webhook, you must build an array of RFC 6902 `JSONPatch` operations by hand and base64-encode it. That is brittle, especially with nested structs or nil slices. With controller-runtime, your `Handle(ctx, req)` method unmarshals `req.Object.Raw` into an ordinary Go struct (`vm := &VSphereMachine{}`). You change the struct fields as usual (`vm.Spec.IPAddr = ip`), marshal `vm` back to JSON as `marshaledVM`, and call **`admission.PatchResponseFromRaw(req.Object.Raw, marshaledVM)`**. That call diffs the two JSON byte slices and builds the exact `JSONPatch` `AdmissionResponse` for you.
</details>

<details>
<summary>10. What are the advantages of `ValidatingAdmissionPolicy` (and `MutatingAdmissionPolicy`) using `CEL` over external Admission Webhooks?</summary>

1. **Zero network hops and sub-millisecond latency:** CEL expressions are compiled and evaluated in-process inside `kube-apiserver`. Nothing is serialized over HTTPS or sent to an external Pod.
2. **No webhook availability or bootstrap deadlock risk:** Without an external webhook Deployment, a node drain, a CNI blip or an expired webhook TLS certificate cannot stop cluster API writes.
3. **Parameterized reuse:** One `ValidatingAdmissionPolicy` can bind to different namespaces, with different `ValidatingAdmissionPolicyBinding` parameter CRs and `validationActions` (`Warn`, `Audit`, `Deny`).
</details>

<details>
<summary>11. What is `reinvocationPolicy: IfNeeded` on a `MutatingWebhookConfiguration`, and why is it needed?</summary>

During the mutating admission phase, several mutating plugins or webhooks run in sequence. Suppose Mutator A adds a default `securityContext` or a sidecar proxy to every container, and it runs before Mutator B. Mutator B then injects a new monitoring sidecar into `spec.containers`. Unless Mutator A runs again, the injected container misses Mutator A's security defaults. Setting **`reinvocationPolicy: IfNeeded`** tells `kube-apiserver` to call the mutating webhook one more time if a later mutating plugin changed the object. That is why every mutating webhook must be strictly idempotent.
</details>

<details>
<summary>12. Compare the three Pod Security Standards profiles (`privileged`, `baseline`, `restricted`), and explain how `Pod Security Admission` (`PSA`) is configured on a Namespace (*Kubernetes: Up and Running*, Chapter 19).</summary>

- **Three cumulative profiles:**
  1. **`privileged`:** Unrestricted, for trusted system DaemonSets such as `gpu-operator`, `cilium` and `csi`.
  2. **`baseline`:** Blocks known host escapes (`hostNetwork`, `hostPID`, `hostIPC`, `privileged: true`, `hostPath` volumes, unsafe `sysctls`, arbitrary `capabilities.add`), with minimal changes to standard app images.
  3. **`restricted`:** Everything in `baseline`, plus mandatory `runAsNonRoot: true`, `allowPrivilegeEscalation: false`, `capabilities.drop: ["ALL"]` (allowing only `NET_BIND_SERVICE`), `seccompProfile: RuntimeDefault` or `Localhost`, and restricted volume types.
- **Namespace configuration via labels across 3 modes (`enforce`, `audit`, `warn`):**
  ```yaml
  pod-security.kubernetes.io/enforce: baseline
  pod-security.kubernetes.io/enforce-version: latest
  pod-security.kubernetes.io/audit: restricted
  pod-security.kubernetes.io/warn: restricted
  ```
</details>

<details>
<summary>13. In *Kubernetes: Up and Running* Chapter 19, what single `kubectl` command previews which existing Pods across all namespaces would fail the `baseline` Pod Security Standard without actually enforcing it?</summary>

Run a server-side dry-run label command across all namespaces:
```bash
kubectl label --dry-run=server --overwrite ns --all \
  pod-security.kubernetes.io/enforce=baseline
```
The `kube-apiserver` Pod Security Admission plugin checks every existing Pod in every namespace against `baseline`. It prints a `Warning:` line for each violation, with the exact Pod names and reasons (`host namespaces, hostPath volumes`), and it makes no changes to `etcd`.
</details>

<details>
<summary>14. Why do GPU RDMA training Pods (`NCCL` over InfiniBand / RoCEv2) conflict with the `restricted` (and strict `baseline`) Pod Security Standard, and what is the clean way to handle it?</summary>

GPUDirect RDMA needs `capabilities.add: ["IPC_LOCK"]` to pin memory pages. However:
- `restricted` forbids adding any capability other than `NET_BIND_SERVICE`.
- `baseline` allows only the standard OCI default capability list, which does not include `IPC_LOCK`.

If you set the whole tenant training namespace to `privileged`, you dangerously allow `hostPath: /` and `privileged: true`. Instead, keep `hostNetwork: false`, `privileged: false`, and forbid `hostPath` with Kyverno, Gatekeeper or `ValidatingAdmissionPolicy`. Alternatively, write a custom policy profile that permits `IPC_LOCK` while keeping all the other `baseline` and `restricted` controls.
</details>

<details>
<summary>15. Compare `Kyverno` and `OPA Gatekeeper` across policy language, capabilities (`validate`, `mutate`, `generate`, `verifyImages`), and operational fit.</summary>

The table compares the two engines on each dimension.

| Dimension | Kyverno | OPA Gatekeeper |
|---|---|---|
| **Policy Language** | Native Kubernetes YAML patterns, JMESPath, and CEL (`ClusterPolicy` / `Policy`) | **Rego** inside `ConstraintTemplate` CRDs + parameterized `Constraint` CRDs |
| **Validation & Audit** | Yes (`Enforce` / `Audit` + standard `PolicyReport` CRs) | Yes (`deny` / `dryrun` / `warn` + violations in `Constraint.status`) |
| **Mutation** | Rich strategic-merge and JSONPatch (`mutate`) | Dedicated `Assign` / `AssignMetadata` CRDs (`mutations.gatekeeper.sh`) |
| **Resource Generation** | **Yes (`generate`):** automatically creates default `NetworkPolicy`, `ResourceQuota`, `LimitRange`, or `RoleBinding` when a new Namespace is created | No native resource generator |
| **Supply-Chain Image Verification** | **Built-in `verifyImages`** (Cosign keyless/keyed signatures, SLSA attestations, digest mutation) | Requires external data provider (`Ratify` / `Connaisseur`) |
</details>

<details>
<summary>16. In *Production Kubernetes* Chapter 8 and *Kubernetes: Up and Running* Chapter 20, why does OPA Gatekeeper need a `Config` resource (`config.gatekeeper.sh/v1alpha1`) for policies like `K8sUniqueIngressHost` or `LimitNamespaceIngress`?</summary>

By default, when `kube-apiserver` sends an `AdmissionReview` request to Gatekeeper, OPA receives only **`input.review.object`**, the single object being created or updated. It cannot see other objects already in the cluster. The `gatekeeper-system/config` `Config` resource, with `spec.sync.syncOnly` listing Namespace, Pod and Ingress, copies those objects into OPA's in-memory **`data.inventory`** cache. You can then write a Rego policy that checks whether another Ingress in `data.inventory.namespace` already uses the same hostname, or read an `allowed-ingress-pattern` annotation from `data.inventory.cluster.v1.Namespace`.
</details>

<details>
<summary>17. In *Kubernetes: Up and Running*, Chapter 20, how do you safely roll out a new OPA Gatekeeper `Constraint` (`K8sAllowedRepos`) on a live production cluster without breaking existing deployments?</summary>

1. Create the `ConstraintTemplate` (`k8sallowedrepos`), and apply the `Constraint` (`repo-is-kuar-demo`) with **`spec.enforcementAction: dryrun`** (or `warn`).
2. Wait for the `gatekeeper-audit` controller to scan all existing resources. It fills in **`status.totalViolations`** and **`status.violations`** on the `Constraint`, and it exports the `gatekeeper_violations` Prometheus metric.
3. You work with application teams to fix every violation listed in `status.violations`, until `totalViolations: 0`.
4. Change `spec.enforcementAction` to **`deny`**.
</details>

<details>
<summary>18. How does Kyverno's `verifyImages` rule with `mutateDigest: true` prevent the "Mutable Tag Time-of-Check to Time-of-Use (`TOCTOU`)" attack?</summary>

If an admission controller verifies that `registry.example.com/ml/trainer:v1` has a valid Cosign signature, but the Pod spec keeps the tag, an attacker can overwrite `:v1` later. That can happen 10 seconds later, or when the Pod reschedules onto another node tomorrow, after the attacker compromises the registry. kubelet would then pull an unsigned malicious image. When you set **`mutateDigest: true`** in Kyverno's `verifyImages` rule, it rewrites `spec.containers[].image` during admission. It pins the exact verified, immutable SHA-256 digest (`registry.example.com/ml/trainer:v1@sha256:4a8c...`), so kubelet can pull only the exact signed bytes.
</details>

<details>
<summary>19. How does `cert-manager`'s `cainjector` prevent `x509: certificate signed by unknown authority` errors on Admission Webhooks and `APIService`s?</summary>

Every `ValidatingWebhookConfiguration`, `MutatingWebhookConfiguration` and `APIService` has a `clientConfig.caBundle` field. It holds the base64-encoded CA certificate that `kube-apiserver` uses to verify the webhook server's TLS certificate. Annotate the configuration with **`cert-manager.io/inject-ca-from: <namespace>/<certificate-name>`**. The `cainjector` controller then watches the generated TLS Secret and patches `caBundle` whenever the CA or self-signed certificate rotates.
</details>

<details>
<summary>20. Why must every multi-tenant GPU cluster enforce an admission rule denying `spec.nodeName` on tenant-submitted Pods (*Production Kubernetes*, Chapter 10)?</summary>

When a Pod is created with **`spec.nodeName` already set**, `kube-apiserver` skips `kube-scheduler` entirely and binds the Pod directly to that node. A tenant who sets `spec.nodeName: gpu-node-01` bypasses:
- Taints and tolerations, so the Pod can land on dedicated control-plane or system nodes, on other teams' reserved nodes, or on kiam server nodes, as *Production Kubernetes*, Chapter 10 shows.
- Node affinity and nodeSelector rules.
- Kueue or Volcano queue admission and `NodeResourcesFit` checks.

Make sure you always deny user-specified `spec.nodeName` with a `ValidatingAdmissionPolicy`, Kyverno or Gatekeeper rule.
</details>

## 5.25 Troubleshooting Kubernetes from the node: crictl, nsenter, tcpdump and ip

### 1. Method

A doctor facing a patient with chest pain does not start with surgery. The doctor asks where the pain is, how long it has lasted and who else feels it, and each answer removes some causes from the list. Debugging a cluster works the same way. A failing workload rarely tells you where the fault is, so the first job is to measure how wide the failure is. Before you touch anything, define how wide the failure is: one pod, one node, one namespace, or the whole cluster. The diagram below turns that scope into a choice of layer, and each layer has its own first checks.

Read the diagram from the top. Scope comes first because it cuts the list fastest. If only one pod fails, the cause is probably in that pod, its app or its node. If every pod on one node fails, the node is the suspect. If the failures began right after a deploy, the deploy is the suspect. Recent changes come next, because most incidents follow a change. Then you pick the layer the symptom points to, form a hypothesis, and run the cheapest test that can tell it apart from the alternatives. That test is often one command, not a long investigation.

Keep these principles in mind at every step.

1. Scope first. Is this one pod, a replica set, all pods on one node, all pods in one zone, or everything that broke after a change? The differences between failing and healthy instances are the most informative clue. Think of a power cut: if one apartment is dark, you check its fuse box, but if the whole street is dark, you check the substation. If only one node is failing, you are probably looking at a node problem.
2. Observe before you change anything. Capture state with `describe`, logs, events, metrics, `crictl` and `dmesg` before you restart anything. A restart destroys evidence such as previous logs, process state and stuck I/O. Restarting a pod is a bit like rebooting a car that is making a strange noise. The noise may stop, and so does the clue.
3. Bisect the path. Test each hop on its own: a pod IP against a Service IP against a DNS name, same node against cross-node, pod namespace against host namespace, and inside the cluster against outside it. Bisect means cut in half. If a letter never arrives, you check the mailbox, then the post office, then the sorting centre, instead of asking everyone at once.
4. Change one thing at a time, keep each change reversible, and note the timestamp of every change. If you change three settings and the problem goes away, you do not know which one fixed it. The next incident then starts from zero.
5. Prefer reproducible minimal tests, such as a netshoot pod, `curl`, `nc`, `dig`, `iperf3`, `fio` or `nccl-tests`, over reasoning from theory alone. A small test you can run again is worth more than a long argument about what should happen.
6. Keep the symptom separate from the cause. `CrashLoopBackOff` is a symptom, and the cause is in the logs or the exit code. `OOMKilled` might be a leak, a limit that is too small, or `/dev/shm` pressure. A fever tells a doctor that something is wrong, but it does not name the infection.
7. Know the baseline. What does healthy look like for latency, throughput and utilisation? A GPU at a given level of use means nothing until you know what this job normally shows. Dashboards and a documented known-good benchmark, such as iperf, fio or NCCL, make diagnosis much shorter.
8. Time-box your work and escalate with evidence. Keep the status communicated as you go, so the people waiting on the fix know where things stand. A debugging session with no time limit tends to drift, and drift is expensive when GPUs are idle. Pick the layer, test the cheapest hypothesis first, and change one thing at a time.

### 2. kubectl toolkit

When a pod misbehaves, kubectl is usually the first tool you reach for. Think of it as the front desk of the cluster. It tells you what the API server believes is true, which is useful, but the answer can lag behind reality. The commands below move from a cluster-wide overview to a single pod, then to debugging, and finally to API-level checks.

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
kubectl config set-context my-context --namespace=mystuff && kubectl config use-context my-context
kubectl apply -f myobj.yaml view-last-applied                                             # or edit-last-applied / set-last-applied
source <(kubectl completion bash)                                                         # enable bash tab completion for kubectl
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

Reading `describe` comes down to three things: the events, the state and the exit code. Events run in time order, so the newest one sits at the bottom. A normal start reads Scheduled, then Pulling, Pulled, Created and Started. Warnings such as FailedScheduling, FailedMount, Unhealthy, BackOff, Evicted and Killing show where things went wrong. Here is a short example. Suppose the events end with a FailedMount warning. You now know the pod was scheduled and the image was pulled, so the problem lies in the volume, not in the image or the scheduler.

The State and Last State fields hold the exit code and the reason. Exit code 137 means SIGKILL, which covers OOM kills. A signal is a short message the kernel sends to a process, and SIGKILL is the one a process cannot catch or ignore. Exit code 143 means SIGTERM, a polite request to stop. Exit codes 1 and 2 point to an application error, and exit codes 126 and 127 mean the command could not be executed or was not found. The Conditions list shows PodScheduled, Initialized, ContainersReady and Ready. The QoS, Node, IPs, Volumes and Tolerations fields complete the picture.

Plan your debug image before you need it. Keep a team-approved toolbox image, such as `netshoot`, `busybox`, or your own image with `curl`, `dig`, `nc`, `tcpdump`, `iperf3`, `strace`, `perf`, `nvidia-smi` and `ibstat`. Ephemeral containers need the EphemeralContainers feature, which is GA, plus RBAC for `pods/ephemeralcontainers`. Once added, they cannot be removed. A `kubectl debug node/...` session runs a privileged pod with host namespaces, so restrict it with RBAC and policy, as covered in 5.16 and 5.21, and clean it up when you finish. Decide on the toolbox image before the next incident, not during it. Teams that wait until an outage to pick a toolbox end up debating image names while the GPUs sit idle.

### 3. Node-level toolkit

Some problems only show up on the worker node. Picture a pod that reports `Running` while its traffic never arrives. kubectl talks to the API server, which stores what should exist. The node is where things actually run, so kubectl cannot show you the packets, the namespaces or the runtime state. You need to look at the node itself. The tools below cover those layers one at a time.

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

Kubernetes names things by pod and container, but the node knows them by directory and ID. Walk the chain once, and it becomes easy to repeat. Say you have a pod called `trainer-0` in the `training` namespace. kubectl gives you that name. The node stores its logs in a directory built from the namespace, the name and the pod UID, so a pod's UID maps to `/var/log/pods/<ns>_<name>_<uid>/`. The runtime keeps a separate container ID, and the process table has a host process ID for the container's main process. To find the container ID, run `kubectl get pod -o jsonpath='{.status.containerStatuses[0].containerID}'`, which returns a value like `containerd://<id>`. Use the `--name` and `--namespace` filters on `crictl pods` to narrow the list when several pods share a name.

#### 3.2 Namespaces: nsenter, lsns, unshare

```bash
PID=$(crictl inspect --output go-template --template '{{.info.pid}}' <ctr-id>)
sudo nsenter -t $PID -n ip addr; sudo nsenter -t $PID -n ip route; sudo nsenter -t $PID -n ss -tnap
sudo nsenter -t $PID -n -- tcpdump -ni eth0 -c 50 port 8000
sudo nsenter -t $PID -m ls /; sudo nsenter -t $PID -m cat /proc/mounts; sudo nsenter -t $PID -m df -h
sudo nsenter -t $PID -p -r ps aux            # PID namespace + its root
sudo nsenter -t $PID -a bash                   # enter all namespaces (needs a shell in the image’s rootfs: use -a with host binaries via -n/-m selectively)
sudo lsns -p $PID                              # which namespaces this process belongs to
ls -l /proc/$PID/ns; cat /proc/$PID/cgroup; cat /proc/$PID/status | grep -E 'Cap|Seccomp|NoNewPrivs'
sudo ls -l /proc/$PID/fd | head; sudo cat /proc/$PID/limits; sudo cat /proc/$PID/stack  # kernel stack (D-state)
```

The `nsenter -n` command runs host tools inside the pod's network namespace. Think of it as opening the door of a room and standing inside with your own tools. The room is the pod's network, and your tools are the host's copies of `tcpdump`, `ip`, `ss` and `curl`. Those binaries work this way, so the image does not need them. The pod never has to carry a debugging kit of its own, and the host binaries stay under your control, not the app team's. Use `nsenter -m` with `-r`, or with chroot-style paths, to see the container filesystem the way the container sees it. The mount namespace is where the container's files live, so this is the view to use when a file looks missing from inside the pod but present on the node.

The `-a` flag enters every namespace at once, and it changes the root filesystem too. Read the warning in the code comment before you use it. Only the host's trusted tools should run in that context, a point the checkpoint answers below return to.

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

To test pod connectivity, work from the client pod in a fixed order. Think of it as walking a pipe from the tap toward the main. You check the first junction before you open the valve in the middle. Check DNS first, then the ClusterIP, then a specific backend pod IP, which bypasses kube-proxy. Finally, run the same test from the node in the host namespace and from inside the pod namespace. Capture packets on the client veth, the node uplink and the server veth to see where they disappear. Then check policy counters (`iptables -L -nv`, `cilium monitor --type drop`, `hubble observe --verdict DROPPED`), conntrack (`conntrack -E` for live events), MTU, and ARP and neighbour state.

Here is how that order plays out. Suppose a client pod cannot reach a Service by name. A DNS lookup by name fails, but the same Service answers when you use its ClusterIP. The fault must sit in DNS, not in the Service itself. Now suppose the ClusterIP fails too, while a direct backend pod IP works. Then kube-proxy or the rules that route Service traffic are the suspects. Each test removes one layer, so the last test that fails points at the layer that broke.

#### 3.4 Storage and filesystem

Storage faults often look like a stuck pod. Start with the mount, then the filesystem, then the I/O latency. A mount that is missing, read-only or hung blocks the app before it reads a single byte, and the app then looks broken from the outside.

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

Work through these in order. `findmnt` tells you whether the volume is mounted where the pod expects it. `df` and `df -i` show whether the filesystem is full, either by bytes or by inodes, which are the records that name each file. `dmesg` shows whether the kernel has logged I/O errors. `iostat` and `fio` then measure how long each read and write takes. The `D` state in the `ps` output means a process is waiting on I/O and cannot be interrupted, even by a kill. That state is the classic sign of a hung network mount.

#### 3.5 Processes and performance

When the process itself is the problem, you need to see what it is doing. The commands below sample CPU, memory and I/O first, then stacks, then the cgroup limits. Start broad and get narrower. A stack shows where a thread stopped, and a cgroup file shows whether the kernel was holding the process back.

```bash
top -H; htop; pidstat -u -r -w 1; mpstat -P ALL 1; vmstat 1; sar -n DEV 1
perf top -p $PID; perf record -F 99 -g -p $PID -- sleep 30; perf report
strace -f -tt -T -p $PID -e trace=network,file -s 256 -o /tmp/strace.out       # syscalls (careful with overhead)
bpftrace -e 'tracepoint:syscalls:sys_enter_openat /pid==PID/ { printf("%s\n", str(args->filename)); }'
py-spy dump --pid $PID; py-spy top --pid $PID                                    # Python stacks without attaching a debugger
gdb -p $PID -batch -ex 'thread apply all bt' | head -80                         # native stacks (hung C/C++/CUDA processes)
cat /proc/$PID/stack; cat /proc/$PID/wchan; cat /proc/$PID/sched | head          # why is it sleeping?
cat /sys/fs/cgroup$(cut -d: -f3 /proc/$PID/cgroup)/{memory.events,cpu.stat,memory.max,memory.current,pids.current}
dmesg -T | tail -100; journalctl -k --since "-1h" | grep -iE 'oom|xid|nvrm|mlx|error|fail'
```

Each tool answers a different question. `top -H` and `pidstat` ask which threads are busy. `perf` and `bpftrace` ask which kernel and user code is burning time. `strace` asks which system calls the process makes, and it slows the process down, so use it with care. `py-spy` and `gdb` ask where the code currently sits, and `py-spy` is safe for Python because it reads the process from outside. The `cgroup` files ask whether the kernel has been throttling or limiting the process, and the kernel log asks whether it has killed anything.

### 4. Failure playbooks

Most failures in this section follow one pattern. An event or a log names the layer, and the checks for that layer confirm it. Read each playbook as a short story. It starts with what you see, then names the layer, then lists the checks in the order that narrows the list fastest.

#### 4.1 Pod Pending

Suppose your pod has been Pending for a while and nothing is running yet. Pending means the scheduler has not placed the pod on a node yet, so the problem is before the node, not on it.

1. Start with `kubectl describe pod` and read the `FailedScheduling` message, which counts the nodes by reason. Each count tells you how many nodes rejected the pod for one cause.
2. Resource: if it says `Insufficient nvidia.com/gpu`, check `kubectl describe nodes | grep -A8 Allocated`, fragmentation, taints, device plugin health (`kubectl get nodes -o json | jq ... allocatable`) and pending Kueue admission (`kubectl get workload`). Fragmentation means the free GPUs exist, but they are spread across nodes in pieces too small for this pod.
3. Placement: relax affinity, selectors, taints or topology spread, or fix the labels. A label typo is a common cause, and it looks exactly like a capacity problem.
4. Volume: an unbound PVC, a zone conflict or attach limits (5.17). A volume in one zone cannot follow a pod into another zone.
5. Quota: `exceeded quota` at creation means the pod is rejected, not Pending. A Kueue job that is not admitted leaves the pod Pending with no pods to show for it.
6. Scheduler: check its logs with `kubectl logs`, the leader lease and API latency.

Find the layer that holds the pod before you change any labels or limits. Changing a label to fix a quota problem only moves the queue somewhere else.

#### 4.2 `ContainerCreating` for a long time

A pod that stays in `ContainerCreating` is waiting for something before its container can start, and the event usually names what it is waiting for. Picture a restaurant where the kitchen is ready, but the table is not set. The meal cannot start until the table is ready, and the event is the waiter who tells you which part is missing.

`FailedMount` points to CSI or the volume. Check `kubectl get volumeattachment`, the driver logs and `findmnt`. `FailedCreatePodSandBox` points to CNI, the plugin that wires the pod into the network. There you look at `/etc/cni/net.d`, IPAM, MTU and the runtime logs. `Pulling` means a large image is still downloading, so check registry bandwidth, `crictl images` and the mirror. `FailedAttachVolume`, device plugin allocation errors and `ErrImagePull` each have their own layer, and each one sends you to a different place.

#### 4.3 `CrashLoopBackOff`

Start with `kubectl logs --previous`, then let the exit code guide you. An exit code is a clue about who ended the process. Code 137 means something forced it to stop, most often the memory limit or a kill from the runtime. Code 143 means something asked it to stop politely, most often the kubelet during shutdown or a probe failure. Codes 1 and 2 mean the app stopped itself because of an error it chose to report.

Exit code 137 is an OOM kill or SIGKILL, so check `OOMKilled`, node pressure, and the memory limit against `/dev/shm` and page cache. Exit code 139 is a segfault, which points to an image or driver mismatch or a bad CUDA library. Exit codes 126 and 127 mean the entrypoint is missing or not executable. Exit codes 1 and 2 are application errors, often caused by config, a missing secret or env var, a dependency that is down, or a model path. Exit code 143 is SIGTERM, which may come from a probe kill or an eviction.

To reproduce the crash, run `kubectl debug --copy-to` and override the command to `sleep infinity`. The copy keeps the volumes, environment and labels, but it does not exit, so you can look around. Then check mounts, env, DNS, GPU visibility with `nvidia-smi`, and permissions. Most crashes that look mysterious are a missing file or a wrong path, and the sleeping copy shows you that in seconds.

#### 4.4 Network and Service failures

When a Service fails, traffic passes through DNS, endpoints, rules and the datapath. The datapath is the path the packets physically take through the kernel. Use the 5.10 flow (DNS → endpoints → rules → datapath → backend) with these checks. Look at pod egress to the Internet, which may depend on SNAT or a NAT gateway. Cross-node pods point to CNI, the underlay or MTU. Policy drops show up in Hubble or Calico. Check conntrack exhaustion, `nf_conntrack` insert failures, a kube-proxy that is not running on a node, stale IPVS entries, NodePort source IP and traffic policy, and ingress or gateway 502 and 504 errors (5.12). DNS 5 s delays are covered in 5.11.

Asymmetric routing with multiple NICs ties to reverse path filtering, which checks that a reply could leave by the same interface the request arrived on. Check it with `sysctl net.ipv4.conf.all.rp_filter`. Work from the first hop outward, because a fault near the pod can hide the faults further away.

#### 4.5 Node `NotReady`

When a node is `NotReady`, the control plane has stopped hearing a heartbeat from it. Run `kubectl describe node` for the reason and message. On the node, check `systemctl status kubelet containerd`, `journalctl -u kubelet -n 200`, disk use under `/var/lib/kubelet` and `/var/lib/containerd`, `free -h`, and `dmesg -T | tail`. Then check the kubelet client certificate with `openssl x509 -in /var/lib/kubelet/pki/kubelet-client-current.pem -noout -dates`, clock sync with `chronyc tracking`, and API reachability with `curl -k https://<api>:6443/healthz`. Check CNI readiness, PLEG (the Pod Lifecycle Event Generator, the part of the kubelet that notices when containers change state), and how quickly `crictl ps` answers.

The usual causes are kubelet certificate expiry, a runtime hang, a full disk, OOM of system daemons, a NIC that is down, time skew, or a firewall change. Confirm each suspect on the node before you restart anything. A restart can make the node look healthy for a while, and the cause will come back on the next busy hour.

#### 4.6 OOM and eviction

Suppose a pod is `OOMKilled`, or the node is evicting pods. Separate the container's cgroup limit from the node's memory use before you change anything. A container can be killed while the node still has plenty of free memory, because the container hit its own ceiling. A node can also run short while every container stays under its limit.

For a pod, check `memory.events oom_kill`, the working set against the limit, and `df -h /dev/shm`. Page cache is counted but reclaimable, GPU pinned memory counts too, and dataloader workers multiply the memory each one uses. Memory leaks show up with `tracemalloc` or `memray`. For a node-level kill, `dmesg | grep -i 'out of memory'` names the victim and the constraint, which is `CONSTRAINT_MEMCG` or `CONSTRAINT_NONE`. Kubelet eviction shows as `Evicted`, and reservations are covered in 5.9. Fix the limits and requests, reserve system memory, reduce workers, and enforce Guaranteed QoS.

#### 4.7 Terminating pods that never finish

A pod in Terminating has been asked to stop, but something is still holding it. On the API side, check `deletionTimestamp` and `finalizers` in `kubectl get pod -o yaml`. A finalizer is a marker that tells the API server to wait until some controller finishes its cleanup. A finalizer whose controller is dead will hold the pod forever.

On the node, check whether the container still runs with `crictl ps`, and look for a D-state process through `/proc/PID/stack` and `wchan`, where NFS and Lustre hangs usually appear. Check stuck unmounts with `lsof +D` and `fuser -vm`. Also look for an unresponsive kubelet (NotReady), a hung runtime shim, or failing CNI DEL. To mitigate, fix the underlying I/O, then restart kubelet or the runtime. If the node is gone, delete the node object with `kubectl delete node`. Use `--force --grace-period=0` only as a last resort, and only after you confirm that no process can still write to RWO storage. RWO means a volume that one node can write at a time, and a forced delete while a process still writes to it can corrupt data.

#### 4.8 DNS issues

When a name does not resolve, test from inside the pod first. Check `/etc/resolv.conf`, `dig @kube-dns`, and the search path. The search path is the list of suffixes the resolver tries, and a long list can make every lookup slow. Then check the CoreDNS pods, endpoints, logs and metrics, NodeLocal cache, upstream resolvers, conntrack races, a NetworkPolicy that blocks UDP or TCP 53, and headless readiness (5.11).

#### 4.9 Storage problems

A storage fault often looks like a slow job or a pod that never starts. Use the 5.17 playbook for PVC Pending, Multi-Attach and FailedMount. For a full or read-only filesystem, check `dmesg` for remount-ro, then inodes and quotas. A filesystem can turn read-only after the kernel detects errors, and the app then reports odd write failures. For slow I/O, use iostat, fio and backend metrics, and look for D-state processes. A crashed CSI node plugin or a broken FUSE mount belongs on the list too. Check whether the volume is full, slow or unmounted before you touch the workload.

#### 4.11 Control-plane slowness

When every kubectl command feels slow, the control plane may be the problem. The API server is the front door for every component, so when it is slow, everything else looks slow too. Check API latency by verb and resource with `apiserver_request_duration_seconds`. A verb is the kind of request, such as a list or a watch. Then look at APF rejections, etcd fsync and database size, controller queue depth, webhook latency, noisy clients in audit logs, and node count and watch load (5.5). APF is the priority and fairness system that queues or rejects requests when the server is busy. The fixes are to throttle clients, repair webhooks, defragment etcd, or add resources.

#### 4.12 Cluster-wide incidents after change

When many things break at once, look for a change that landed just before the failures began. Most large incidents have a change behind them, and the timing of the first failure is the strongest clue. Review GitOps commits, Helm upgrades, node pool updates, certificate renewals, webhook or policy changes and CRD upgrades. Roll back the most recent risky change, and compare working and failing zones or pools. Check shared dependencies too: DNS, the registry, the identity provider, the storage backend, the time source and license servers. A single shared dependency can break many unrelated services at once.

### 6. Evidence, communication and learning

Incidents leave evidence behind, but only if someone collects it and writes down what happened in time order. Keep an incident log. It holds a timeline in UTC, the observations, the commands you ran, the changes you made, and who did what. Record the exact error strings, because a search for an exact message later can find the same fault in another incident.

Collect the artifacts as you go: `kubectl get ... -o yaml` snapshots, `kubectl describe` output, pod logs (including `--previous`), node journals, `dmesg`, pcaps, and metric screenshots or links with their time ranges. Also keep `nvidia-bug-report`, Hubble flows and audit log excerpts. For support cases, add `kubectl cluster-info dump`, `sosreport` and vendor bundles. Snapshots taken during the incident are worth far more than a memory of it written down a week later.

Send status updates at fixed intervals, state the impact clearly, and give an ETA only when you have a basis for it. A steady stream of short, honest updates calms people who are waiting, and a guessed ETA that slips breaks their trust.

The post-incident review is blameless. It covers the timeline, the contributing factors (not one single "root cause"), detection gaps, how well the mitigation worked, and action items with owners for automation, alerts, guardrails, docs and tests. Blameless means the review asks why the system allowed the mistake, not who made it. Turn recurring manual diagnosis into automated checks, such as preflight checks, node problem detector rules and health probes. Every command you typed by hand during the incident is a candidate for a check that runs on its own next time.

### 8. Common mistakes

Troubleshooting goes wrong in predictable ways, and many of the mistakes come from habits that feel reasonable at 3 a.m. Restarting before you diagnose loses the evidence, and so does deleting a crashing pod instead of reading its `--previous` logs. Trusting `Running` status, and ignoring readiness and events, leads to the same trap. A pod can be Running, Ready in name, and still broken, because the process is alive but serving nothing.

Scope mistakes are common too. You can debug the application when the node, network or storage is at fault, or the other way round, if you never narrow the scope. Testing only through Service names adds DNS, NAT and policy to the test, when a direct pod IP test would localise the fault faster. Each extra layer in a test is another place the test can fail for an unrelated reason.

Packet capture has its own traps. Running `tcpdump` only on the node's primary interface misses the veth and bridge hops, because tools in the host namespace see different interfaces than the pod does. A capture at the wrong point looks like a clean network, and that false comfort wastes hours.

Changing several things at once, or leaving fixes undocumented, makes it impossible to tell which change helped. Two other habits cause trouble: `kubectl delete pod --force` on stateful workloads, and removing finalizers without understanding the cleanup they do. A finalizer that is removed too early can skip a cleanup step that the storage or the network still needs. Ignoring kernel logs such as Xid, OOM and I/O errors hides the hardware and memory evidence. Leaving privileged debug pods and ephemeral containers running means the cleanup never happens, and a forgotten privileged pod is a security hole that stays open.

Alerts that repeat a manual check but come without the context links make the engineer do the same work anyway. A good alert links to the playbook, the dashboard and the command that confirms the cause. Write down what you know before you change anything, even if the note is only a few lines in the incident log.

### 9. Interview angles

These questions test the method in this chapter. Each one can be answered with the playbooks and tools above. Try to answer out loud, in the order you would act, rather than listing every tool you know.

- "A pod is stuck in ContainerCreating. Walk me through diagnosing it."
- "A service is intermittently failing. How do you localise whether it's DNS, kube-proxy, CNI or the app?"
- "How do you capture traffic from inside a pod without tools in the image?" (`nsenter -n` from the node, ephemeral containers.)
- "A training job hangs after hours. What do you check?" (ranks, NCCL, Xid, `py-spy`, network counters, stragglers.)
- "A node goes NotReady intermittently. What are the likely causes and how do you confirm?"
- "What do exit codes 137, 139, 143 mean?"
- "How do you debug a distroless container?"
- "How do you run effective incident response and post-incident reviews?"

Practise the first question out loud, using the layered method from the start of this chapter.

### Checkpoint questions (20)

Each question below checks one idea from this chapter. The answers give the reasoning and the commands.

<details>
<summary>1. Why is "Restart the Pod / Reboot the Node First" an anti-pattern on a production GPU cluster, and what should you capture before restarting?</summary>

Restarting a Pod or rebooting a node destroys the evidence you need to find the cause. The in-memory Python and CUDA call stacks of a deadlocked collective disappear, which `py-spy dump` and `gdb` backtraces would have shown. Kernel `/proc/$PID/stack` data and `conntrack` state are wiped too. If the container crashes again after a restart, the original crash logs in `kubectl logs --previous` are overwritten. Capture first: run `kubectl describe pod`, `kubectl logs --previous`, `py-spy dump` or `gdb` thread stacks if the process is hung, `dmesg -T`, `journalctl -u kubelet -u containerd`, and `nvidia-bug-report.sh` before you drain or reboot.
</details>

<details>
<summary>2. Decode container exit codes `1`, `126`, `127`, `137`, `139`, and `143` (and explain the `128 + N` Linux signal rule).</summary>

When a process ends because of signal N, Linux reports its exit status as `128 + N`. Exit codes `1` and `2` mean the application exited with an error status, so check `kubectl logs --previous`. Exit code `126` means the command cannot execute, for example because the entrypoint script lacks `chmod +x` or the binary architecture is `arm64` instead of `amd64`. Exit code `127` means the command was not found, so the entrypoint path does not exist in the image or on `$PATH`. Exit code `137` is `128 + 9`, which is SIGKILL. It comes from the cgroup or host OOM killer (`OOMKilled`), from a failed `livenessProbe` after its grace period, or from exceeding `terminationGracePeriodSeconds` during Pod deletion or eviction. Exit code `139` is `128 + 11`, which is SIGSEGV, a segmentation fault from invalid memory access in a C, C++ or CUDA library, corrupt shared memory, or a CUDA driver or runtime ABI mismatch. Exit code `143` is `128 + 15`, which is SIGTERM. It means the process received the graceful shutdown signal from `kubelet` and exited with that status.
</details>

<details>
<summary>3. Compare the three modes of `kubectl debug`: (a) Ephemeral Container on a live Pod, (b) Pod Copy (`--copy-to`), and (c) Node Debug (`node/<name>`).</summary>

Each mode suits a different situation. An ephemeral container, started with `kubectl debug -it <pod> --image=nicolaka/netshoot --target=<ctr>`, is injected into the running Pod's `spec.ephemeralContainers`. It shares the Pod's network and IPC namespaces, and the target PID namespace. It fits best when the container is distroless or minimal, still running or hung, and has no shell, `tcpdump` or `strace`. A Pod copy, made with `kubectl debug <pod> -it --copy-to=<pod>-debug --container=<ctr> -- bash`, is a clone with the same volumes, env vars and labels, but its command or image is overridden, for example with `bash` or `sleep infinity`. It fits when the original Pod is in `CrashLoopBackOff` and exits in 100ms, before you can `exec` into it. Node debug, started with `kubectl debug node/<node-name> -it --image=ubuntu`, creates a privileged Pod in the host network, PID and IPC namespaces, with the node's root filesystem mounted at `/host`, so you can run `chroot /host`. It fits when SSH to the worker node is disabled or broken.
</details>

<details>
<summary>4. How do you run the host's `tcpdump`, `ss`, or `ip` binary inside a running Pod's network namespace without installing any tools inside the container image?</summary>

On the worker node that hosts the Pod, start by finding the container's host PID with `crictl`: `PID=$(sudo crictl inspect <container-id> | jq -r '.info.pid')`. Then use `nsenter -t $PID -n` to enter only the container's network namespace. You stay in the host's mount namespace, so you run the host's `/usr/sbin/tcpdump`, `/usr/sbin/ss` and `/usr/sbin/ip` binaries directly against the Pod's `eth0` and sockets. The commands look like this:

```bash
sudo nsenter -t $PID -n ss -tnap
sudo nsenter -t $PID -n tcpdump -ni eth0 -nn port 8000
```
</details>

<details>
<summary>5. Why shouldn't you run `sudo nsenter -t $PID -a` (enter ALL namespaces, including the container's mount namespace `-m`) on an untrusted tenant container?</summary>

Passing `-m` switches the root filesystem to the container's filesystem, and `-a` includes `-m`. Every command you run after that, such as `bash`, `ps` or `ls`, executes the binary inside the tenant's container image, and it runs with your host root privileges. If a malicious tenant replaced `/bin/bash` or `libc.so` inside their container with a trojan binary, then `nsenter -t $PID -a bash` would give the tenant instant root code execution on the host node. Enter with `-n` for the network namespace instead, or inspect `/proc/$PID/root/...` using trusted host binaries, and avoid chrooting into untrusted mounts.
</details>

<details>
<summary>6. Walk through the 4-Hop Bisection Method when Pod A cannot reach Service B (`http://vllm.serving.svc.cluster.local:80/health`).</summary>

From Pod A, or with `nsenter -t $PID_A -n` on Pod A's node, test the four hops in order. Hop 1 is a same-node backend Pod IP, tested with `curl http://<pod-b1-same-node-ip>:8000/health`. If it fails, the problem is in the backend application, so check `ss -ltnp`, the `targetPort`, or the local CNI and NetworkPolicy. Hop 2 is a cross-node backend Pod IP, tested with `curl http://<pod-b2-other-node-ip>:8000/health`. If Hop 1 works but Hop 2 fails, look at cross-node CNI routing, overlay firewall rules for UDP 4789 or 6081 and BGP 179, or the MTU. Hop 3 is the Service ClusterIP, tested with `curl http://10.96.45.12:80/health`. If the Pod IPs work but the ClusterIP fails, check the EndpointSlices (zero Ready endpoints, a wrong selector, or a wrong `targetPort`), the kube-proxy or Cilium Socket-LB rules, or conntrack exhaustion. Hop 4 is the Service DNS name, tested with `curl http://vllm.serving.svc.cluster.local:80/health`. If the ClusterIP works but the hostname fails, look at CoreDNS, `/etc/resolv.conf`, or an egress NetworkPolicy that blocks port 53.
</details>

<details>
<summary>7. In Linux `dmesg` output after an OOM kill, what is the difference between `CONSTRAINT_MEMCG` and `CONSTRAINT_NONE`?</summary>

When the Linux kernel OOM killer logs a kill with `oom-kill:constraint=...` in `dmesg -T`, the constraint tells you where the memory ran out. `CONSTRAINT_MEMCG`, shown with `oom_memcg=/kubepods.slice/...`, means the container's own cgroup memory limit (`resources.limits.memory`, which maps to `memory.max`) was reached, even though the host node may have plenty of free RAM. Fix it by raising the Pod's `limits.memory`, remembering that `/dev/shm` tmpfs counts toward `memory.current`, or by fixing the application or dataloader memory leak. `CONSTRAINT_NONE` means the whole physical host ran out of RAM. Fix it by setting `kubeReserved`, `systemReserved` and `evictionHard` (`memory.available`) in `KubeletConfiguration`, so kubelet evicts Pods gracefully before the host kernel panics or kills system daemons.
</details>

<details>
<summary>8. How do you inspect what a hung Python/PyTorch training process AND its underlying C++/CUDA/NCCL threads are doing on a node without restarting the Pod?</summary>

Find the container's host PID with `crictl inspect`, then run two non-destructive stack samplers on the node. First, `sudo py-spy dump --pid $PID` reads the Python interpreter's memory from outside the process, without a ptrace pause. It shows the exact `.py` file and line, such as a stop in `dist.all_reduce()`, `DataLoader.__next__()`, or a boto3 S3 download. Second, check the native threads. `sudo cat /proc/$PID/task/*/stack` and `wchan` show the kernel sleep stack. `sudo gdb -p $PID -batch -ex 'thread apply all bt'` gives the native user-space stacks, which show whether threads are inside `ncclKernel_AllReduce`, `ibv_poll_cq`, `epoll_wait`, or `pthread_mutex_lock`.
</details>

<details>
<summary>9. A Pod is stuck in `Terminating` for 30 minutes. How do you determine why from the API server and from the worker node?</summary>

Start with the Pod YAML in the API server, using `kubectl get pod <p> -o yaml`. Does `metadata.finalizers` contain a custom finalizer that waits on a dead controller? Is the Pod's node NotReady or unreachable, so that `kubelet` cannot confirm the container died? If the node is reachable, run `crictl ps -a | grep <pod>` to see whether the container is still running. Then look for uninterruptible kernel I/O sleep, which is the D state, with `ps -eo pid,stat,wchan:30,cmd | awk '$2 ~ /D/'` and `sudo cat /proc/$PID/stack`. If the process is stuck in `nfs_wait_on_request` or `ll_file_io_generic` (Lustre), `SIGKILL` cannot take effect until the storage server recovers or the mount is force-unmounted with `umount -l` or a node reboot. Last, check `journalctl -u kubelet` for `UnmountVolume` with `device or resource busy`, and find the open file descriptors with `sudo lsof +D /var/lib/kubelet/pods/<uid>`.
</details>

<details>
<summary>10. What does `ss -tin dst <peer-pod-ip>` show on a Linux node when debugging slow pod-to-pod TCP throughput?</summary>

`ss -tin` prints the Linux kernel's live internal TCP control block state for every active socket to that destination. `rtt:<ms>/<var>` gives the smoothed round-trip time and its variance. `cwnd:<segments>` and `ssthresh` give the current TCP congestion window and the slow-start threshold. `retrans:<current>/<total>` counts TCP retransmissions. A climbing `retrans` count together with a collapsing `cwnd` immediately proves packet loss or MTU blackholing on the network path. The output also shows `send <bps>`, `pacing_rate` and `delivery_rate`, and whether `bbr` or `cubic` is active.
</details>

<details>
<summary>11. How do you check whether the Linux kernel is dropping packets due to `conntrack` table exhaustion or socket listen-queue overflows (`nstat` / `conntrack -S`)?</summary>

On the worker or gateway node, start with `conntrack -S` and `dmesg | grep conntrack`. Check the `insert_failed` and `drop` counters in `conntrack -S`, then compare `cat /proc/sys/net/netfilter/nf_conntrack_count` with `nf_conntrack_max`. Next, run `nstat -az | grep -E 'ListenOverflows|ListenDrops|TcpExtTCPSynRetrans'`. If `TcpExtListenOverflows` or `TcpExtListenDrops` keeps climbing inside the Pod's network namespace, as seen with `nsenter -t $PID -n nstat -az`, the application's `listen(fd, backlog)` queue is overflowing. That happens because the server accepts connections too slowly, or because it is CPU-throttled. The queue limit is set by `somaxconn`.
</details>

<details>
<summary>12. What causes a multi-NIC GPU Pod (using primary CNI `eth0` + secondary Multus `net1..net8`) to silently drop incoming packets on `net1`, and which sysctl fixes it?</summary>

The cause is Linux reverse path filtering, which drops asymmetric traffic. On many Linux distributions, `net.ipv4.conf.all.rp_filter` defaults to `1`, which is strict mode. Suppose a packet arrives on `net1` from source IP `192.168.50.20`. The kernel checks whether the Pod's routing table would send a reply to `192.168.50.20` out `net1`. If that address matches the Pod's default route, which points out `eth0`, strict mode, set by `rp_filter=1`, treats the packet as spoofed and drops it silently in the kernel. The `IPReversePathFilter` counter in `nstat -az` records these drops. The fix is to set `rp_filter` to `2` (loose mode) or `0` on multi-homed interfaces, or to configure explicit subnet or policy routes for each secondary interface.
</details>

<details>
<summary>13. A GPU Pod is `Running`, `nvidia-smi` works on the host node, but inside the Pod `nvidia-smi` returns `command not found` or `Failed to initialize NVML: Driver/library version mismatch`. Diagnose both cases.</summary>

Decide which case you have first, because each has a different cause. In case 1, `nvidia-smi` is missing, or it reports `No devices were found` inside the Pod. Check whether the Pod spec includes `resources.limits["nvidia.com/gpu"]: 1`. If it is omitted, kubelet never calls the device plugin, and the runtime does not inject `/dev/nvidia*` or `nvidia-smi`. The exception is an unguarded runtime that was given `NVIDIA_VISIBLE_DEVICES=all`. Next, check whether the RuntimeClass (`runtimeClassName: nvidia`), or the default containerd runtime, is configured with the `nvidia-container-runtime` hook or CDI. You can inspect the devices with `crictl inspect <ctr-id> | jq '.info.runtimeSpec.linux.devices'`.

In case 2, the error is `Failed to initialize NVML: Driver/library version mismatch`. One cause is that the host kernel module, `nvidia.ko`, was upgraded, for example by an unattended `apt-get upgrade`, without unloading the old module or restarting the driver and Pods. You can see the loaded version in `cat /proc/driver/nvidia/version`. The other cause is that the container image bind-mounted a mismatched `libnvidia-ml.so` or `libcuda.so` into `LD_LIBRARY_PATH`, which shadows the host driver library.
</details>

<details>
<summary>14. Why does a multi-node `PyTorch` job hang during `dist.init_process_group("nccl")` right after printing `NCCL INFO Bootstrap : Using eth0:10.244.1.15`, and how do you debug it?</summary>

`init_process_group` first builds a TCP bootstrap ring over the socket interface, which here is `eth0`, as set by `NCCL_SOCKET_IFNAME`. After that, it exchanges RDMA queue-pair (`QP`) and GID information. That connects the high-speed data plane, on `mlx5_0..7` or over TCP sockets, using dynamic ephemeral ports. The hang appears right after the bootstrap message, so the step that follows it is where to look. Start by re-running with `NCCL_DEBUG=INFO` and `NCCL_DEBUG_SUBSYS=INIT,NET,ENV`, which shows the exact step where initialization stops.

Several causes produce this pattern. A NetworkPolicy or host firewall may allow `MASTER_PORT` (`29500`), yet block the dynamic ephemeral TCP ports that NCCL opens between every rank pair during bootstrap ring formation. NCCL may also pick a non-routable interface, such as `docker0`, `lo` or an unconfigured `net1`, because of a wrong `NCCL_SOCKET_IFNAME` or `NCCL_IB_HCA`. On RoCEv2 Ethernet fabrics, a wrong `NCCL_IB_GID_INDEX` (usually `3` for RoCEv2 IPv4) can point to a RoCEv1 GID, and then queue-pair connections time out across L3 switches. Finally, a missing `/dev/shm` (`64 MiB` by default) or a missing `IPC_LOCK` capability (`ulimit memlock`) can cause the hang.
</details>

<details>
<summary>15. How do you check whether a GPU's PCIe link has downtrained (e.g., from PCIe Gen5 `x16` to Gen3 `x4`), causing a mysterious 4x slowdown on one node?</summary>

On the worker node, first ask `nvidia-smi` for the maximum and current PCIe generation and width:

```bash
nvidia-smi --query-gpu=index,gpu_bus_id,pcie.link.gen.max,pcie.link.gen.current,pcie.link.width.max,pcie.link.width.current --format=csv
```

Then compare the Linux PCIe capabilities with the negotiated link status, and check the PCIe Advanced Error Reporting (AER) counters. `LnkCap` shows the maximum speed and width the link can reach, and `LnkSta` shows what it actually negotiated:

```bash
sudo lspci -vv -s <bus_id> | grep -E 'LnkCap:|LnkSta:|AER'
```

If `LnkCap` says `Speed 32GT/s, Width x16`, but `LnkSta` says `Speed 8GT/s (downgraded), Width x4 (downgraded)`, the riser card or PCIe slot has signal integrity issues. Cordon the node for hardware repair.
</details>

<details>
<summary>16. What is the PyTorch / NCCL "Flight Recorder" (`TORCH_NCCL_TRACE_BUFFER_SIZE`), and how does it help diagnose mid-training hangs on 1,000-GPU jobs?</summary>

If 1 rank hangs or crashes on a 1,000-GPU job, the other 999 ranks wait, and they time out after 10 minutes with `Watchdog caught collective operation timeout`. The log alone does not show which rank caused the stall. The PyTorch NCCL Flight Recorder solves this. Enable it with `TORCH_NCCL_TRACE_BUFFER_SIZE=2000` and `TORCH_NCCL_DUMP_ON_TIMEOUT=1`. Each rank then keeps a ring buffer in its memory, which records the sequence number, collective type (`AllReduce`, `AllGather`), tensor size, and start and end timestamps of recent collectives. The buffer is dumped on timeout. The culprit ranks are the ones that never entered collective sequence `#48291`, which means they were stuck earlier, in a data loader, a checkpoint write or a custom CUDA kernel. The victim ranks are the 999 that entered `#48291` and timed out waiting for the culprit.
</details>

<details>
<summary>17. How do you check on a worker node whether `kubelet`'s PLEG (Pod Lifecycle Event Generator) or `containerd` is the reason a node flipped to `NotReady`?</summary>

Start with `kubectl describe node <node>` or `journalctl -u kubelet`. Look for a line such as `PLEG is not healthy: pleg was last seen active 3m12s ago; threshold is 3m0s`. Then time a direct CRI call on the node with `time sudo crictl ps` and `time sudo crictl pods`. If `crictl ps` hangs or takes more than 10 seconds, containerd is overloaded or hung. This often happens when it is blocked on slow disk I/O in `/var/lib/containerd` during image unpacking, or when a hung `runc` shim is stuck in kernel D state. Then inspect `journalctl -u containerd`, and check disk I/O latency with `iostat -xz 1` and `/proc/pressure/io` (PSI).
</details>

<details>
<summary>18. In *Kubernetes: Up and Running* Chapter 4, when debugging a container that has NO `/bin/sh` or `/bin/bash` (and where ephemeral containers are disabled), how can `kubectl attach` and `kubectl cp` / `port-forward` help?</summary>

Use `kubectl attach -it <pod> -c <ctr>` to connect your terminal to the stdin, stdout and stderr streams of the process that is already running as PID 1. This works without starting a shell inside the container. Use `kubectl port-forward pod/<pod> 8080:8080` to tunnel a local port, through the API server, to the Pod's localhost port. That lets you reach internal debug or profiler endpoints, such as `/debug/pprof/`, `/metrics` and `/healthz`, which a Service does not expose.
</details>

<details>
<summary>19. What is the single command to generate an official NVIDIA hardware/driver diagnostic bundle on a GPU node, and what does `kubectl cluster-info dump` collect?</summary>

On the GPU worker node, run `sudo nvidia-bug-report.sh`. It generates `nvidia-bug-report.log.gz`, which holds `nvidia-smi -q`, the kernel `dmesg` XID logs, the PCIe `lspci -vvv` topology, the NVLink status, the Fabric Manager logs and the driver module parameters. Any NVIDIA Enterprise Support or RMA ticket requires this file. From `kubectl`, run `kubectl cluster-info dump --namespaces kube-system,gpu-operator,training --output-directory=./incident-bundle`. It exports the nodes, events, Pod descriptions and container logs for the namespaces you name into a structured directory.
</details>

<details>
<summary>20. What are the core elements of a Blameless Post-Incident Review (Post-Mortem) after a major GPU cluster outage, and how should action items be structured?</summary>

A good post-incident review covers four things. First is the impact summary: how long the outage lasted, how many GPU-hours were lost, which teams and SLOs were affected, and the RTO and RPO you achieved. Second is a UTC timeline with exact timestamps for the trigger event, the first alert, the on-call acknowledgment (TTD), the layer you isolated, the mitigation (TTR) and full recovery. Third are the contributing factors, found with Five Whys across systems rather than by blaming people. Ask why the bug happened, why staging or validation did not catch it, and why detection and mitigation took as long as they did. Fourth are the action items, grouped as Prevent, Detect and Mitigate. Turn every recurring manual diagnostic command from the incident into an automated preflight gate, a node-problem-detector rule, an admission policy, or a runbook link in the alert annotation.
</details>
