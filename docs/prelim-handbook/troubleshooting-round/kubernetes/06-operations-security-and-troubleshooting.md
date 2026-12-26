---
id: "tr-k8s-06"
title: "Cluster operations, security, upgrades and troubleshooting"
sidebar_label: "6. Operations and troubleshooting"
sidebar_position: 6
description: "Node lifecycle and draining, upgrades and etcd backup, certificate expiry, GPU node operations, and troubleshooting Kubernetes from the node, with console cases."
---

# Cluster operations, security, upgrades and troubleshooting

A Kubernetes platform does not end when the first workload runs. Someone has to drain nodes for patching, upgrade the control plane, renew certificates, back up the cluster database, lock down access and find the cause when a GPU job stalls at three in the morning. This chapter covers that day-two work first. Then it covers the commands you use to find a fault, from the API server down to the node. Each part starts with plain definitions, then the theory.

## 5.19 Cluster deployment models and day-2 operations

### 1. Node lifecycle

![Node lifecycle: cordon, drain, replace](/img/tr/k8s-06/06-node-lifecycle.jpg)

*Figure 5.19.1. Node lifecycle from provision to uncordon or replace, how drain works and what blocks it.*

#### Basics before you start

In simple words, a node is one machine in the cluster. It can be a virtual machine or a bare-metal server. The kubelet is the agent on each node. It starts containers and reports back to the control plane. Node lifecycle is the path a node follows, from a bare machine to a machine that takes work, and then to repair or removal.

- **Node.** A machine that runs pods. A GPU node has one or more GPUs attached.
- **Cordon.** A mark that tells the scheduler to place no new pods on a node. Pods already on the node keep running.
- **Drain.** Cordons the node, then asks each pod to leave through the eviction API.
- **Uncordon.** Removes the cordon so the node takes new pods again.
- **Taint.** A mark on a node that keeps pods away unless they tolerate it.
- PodDisruptionBudget (PDB). A rule that sets how many replicas of an app may be down at once.
- **Golden image.** A tested machine image that every node in a pool starts from.

A tiny example: before you reboot `gpu-node-17`, you cordon it so no new job lands there. Then you drain it so the running pods move elsewhere. After the reboot and the checks, you uncordon it.

The lifecycle has a clear path. A node moves forward from a bare machine to a Ready node that takes work. It can leave that path for maintenance or repair, but it must pass validation before it takes work again. A node that fails its checks goes to repair or quarantine, and no job lands on it while it waits.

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

Training jobs need more care than web workloads. A web pod is replaced in a second, but a training job may have run for days. The safe sequence is:

1. Ask the job to checkpoint (write its progress to storage) through a signal or an annotation.
2. Drain only after the checkpoint completes.
3. Let the operator restart the job elsewhere from that checkpoint.

The job loses only the work since its last checkpoint, so checkpoint frequency is a business decision as well as a technical one. Sequence drains by rack or failure domain, keep capacity headroom, and never drain more than a set percentage of a pool at once. Node maintenance operators, cluster-autoscaler hooks or Cluster API rolling updates can automate this. For evictions that follow toleration seconds, use `NoExecute` taint-based maintenance, for example `node.example.com/maintenance:NoExecute`.

Drains fail in predictable ways:

- **A PDB blocks the eviction.** Adjust the budget, or scale up first.
- **Pods with finalizers hang.** A finalizer is a hold-back marker that a controller must clear.
- **`Terminating` pods stick** when a volume will not unmount. The node troubleshooting part of this chapter covers this.
- **StatefulSet pods** need their volumes detached first.
- **Long checkpoints** exceed the timeout.
- **DaemonSet-only nodes** still need attention.

For a stuck drain, read the output, because it names the blocker. Classify it as a PDB, a finalizer, a stuck volume or a bare pod. Fix the cause and run the drain again. Do not add `--force` or delete the pod by hand before you know why it is stuck. It may hold a lock or a checkpoint that you need.

### 2. Common mistakes

#### Basics before you start

In simple words, these are the habits that cause most problems in this area. Each one looks harmless on day one, and each one costs time later. Use the list as a checklist when you review a change.

A tiny example: a team drains six GPU nodes at once during patching. The PDBs allow it, but there is no spare capacity, so the evicted jobs sit Pending until the nodes come back.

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

### How it fails

In simple words, these are the failures seen most often in this section. Each item gives the symptom, the cause and the first check.

1. **A node joins and jobs crash on it right away.** The node took work before its drivers, fabric or storage were ready, which is a blackhole node. Check that the validating taint is still on, and run the health gates before you remove it.
2. **A drain hangs with a PDB message.** A budget allows no more evictions. Read the message, scale the app up or adjust the budget, and then run the drain again.
3. **A drain is refused for DaemonSet pods.** The command was missing `--ignore-daemonsets`. Add the flag, because node agents will restart on the node anyway.
4. **A drain is refused for pods with local storage.** The command was missing `--delete-emptydir-data`. Confirm the scratch data can be lost, or checkpoint first.
5. **A node keeps different software from its neighbours.** It was patched in place and drifted. Replace it from the golden image rather than fixing it by hand.
6. **A decommissioned node still shows in lists.** The Node object was never deleted, or its PV attachments remain. Run `kubectl delete node` and check the VolumeAttachments.
7. **Engineers are paged all night for one bad fan, but nobody is paged for a stalled queue.** The alert rules watch hardware, not the SLO. Move the page to the SLO symptom and make the hardware alert a ticket.

### Checkpoint questions

<details>
<summary>1. What is the difference between `kubectl cordon` and `kubectl drain`, and which flags are typical?</summary>

- **`cordon`:** sets `node.spec.unschedulable = true` (taint `node.kubernetes.io/unschedulable:NoSchedule`). Existing Pods keep running, and only new Pods are kept off.
- **`drain`:** cordons first, then calls the Eviction API (`POST /api/v1/namespaces/.../pods/<name>/eviction`) on every Pod. It respects `PodDisruptionBudget`s and `terminationGracePeriodSeconds`.
- **Typical:** `kubectl drain <node> --ignore-daemonsets --delete-emptydir-data --grace-period=600 --timeout=30m`. `--ignore-daemonsets` skips node agents (CNI, CSI, device plugins) that would be rescheduled straight back. `--delete-emptydir-data` confirms that scratch data is lost.
</details>

<details>
<summary>2. What four conditions make `kubectl drain` fail or hang, and how do you handle each?</summary>

1. **PDB with `disruptionsAllowed == 0`** (`minAvailable` equals the current Ready replicas, or replacements are stuck `Pending` for lack of capacity). Add capacity or fix the strict PDB.
2. **DaemonSet or `emptyDir` Pods** when `--ignore-daemonsets` or `--delete-emptydir-data` were omitted.
3. **Bare Pods with no controller.** `drain` refuses them, because nothing recreates them. Add `--force` or put them under a controller.
4. **Pods stuck `Terminating`** from hung NFS or Lustre I/O (`D` state) or from unfulfilled finalizers.
</details>

## 5.20 Upgrades, etcd backup and restore, and disaster recovery

### 1. Versioning and skew

#### Basics before you start

In simple words, version skew means the parts of a cluster run different versions. Some skew is allowed, and Kubernetes publishes exactly how much. A control plane is the set of components that run the cluster's brain: the API server, the scheduler, the controller manager and etcd. A minor version is the middle number in `v1.31.4`. The patch version is the last number.

- **Control plane.** The API server, scheduler, controller manager and etcd.
- **Kubelet.** The agent on each worker node.
- **Skew policy.** The published rule for which versions may run side by side.
- **Deprecated API.** An API version that still works but is scheduled for removal.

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

Feature stages matter too:

- **Alpha** features are off by default.
- **Beta** features are on by default for many APIs, although beta APIs have been off by default since 1.24.
- **GA** (generally available) features carry the strongest promise.

Deprecated APIs are removed after at least 9 months or 3 releases, and GA APIs are not removed within v1. Removed APIs break manifests, Helm charts and operators that still use them. Two examples are `policy/v1beta1` PodSecurityPolicy and `batch/v1beta1` CronJob, which were both removed in 1.25. Another is `flowcontrol.apiserver.k8s.io/v1beta2`. Always read the changelog's "Urgent upgrade notes" and "Deprecation" sections.

Check components beyond Kubernetes too. Build a compatibility matrix for each target version, as described in the day-two section. It should cover:

- the container runtime (containerd, matched to the Kubernetes version)
- the CNI (the Calico or Cilium matrix)
- CSI drivers and sidecars
- ingress controllers, cert-manager and the Prometheus operator
- the GPU Operator with its driver, toolkit, device plugin and DCGM
- Kueue and training operators
- service meshes, Argo CD or Flux
- the CoreDNS and etcd versions that kubeadm ships

### 2. kubeadm upgrade procedure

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

### 3. Backing up and restoring etcd

![etcd backup, restore and safe upgrades](/img/tr/k8s-06/02-etcd-upgrades.jpg)

*Figure 5.20.1. etcd snapshot and restore, and the safe upgrade order for control plane and workers.*

#### Basics before you start

In simple words, etcd is the database that holds every object in the cluster, such as pods, Secrets and deployments. A snapshot is a copy of that database at one moment. A restore builds a new etcd data directory from a snapshot. A cluster's recovery speed depends on how good your last snapshot is.

- etcd member. One etcd server in the cluster.
- **Snapshot.** A single-file copy of the etcd database.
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

Expect the state to rewind to the snapshot time:

- Objects created later are gone. Their pods keep running until the kubelets reconcile, and then the orphaned containers are removed.
- Deleted objects come back.
- PV and PVC bindings may not match cloud disks created after the snapshot.

Here is an example. A snapshot is taken at noon. At 2 p.m., a team scales a Deployment from 2 to 8 replicas and creates a learning-rate ConfigMap. etcd then corrupts, and you restore the noon snapshot. The ConfigMap is gone, and the Deployment returns to 2 replicas. The 8 GPU pods linger briefly, and then the controllers remove the extras. The team must recreate the ConfigMap from Git and scale again. So any change made after the snapshot must be recorded somewhere else, such as Git, so it can be replayed.

After the restore, clean up the side effects:

- Node leases and status refresh quickly, and controllers reconcile to the restored desired state.
- Jobs may run again, and operator status can be stale.
- Certificates and tokens issued after the snapshot are invalid. Service account tokens may be bound to objects that no longer exist.
- Restart the controllers and operators, and reconcile the external state, including cloud resources, DNS and load balancers.
- Informers must relist when resource versions reset, which causes a short burst of load.

#### C. Certificates expired

This is a common outage after one year. Run `kubeadm certs check-expiration`, then `kubeadm certs renew all` on each control-plane node. Restart the static pods by moving the manifests out and back, or by restarting the kubelet. If rotation failed, renew the kubelet client and serving certificates too, then update the `admin.conf` copies. The certificate section covers the details. Alert on expiry well ahead of time, so renewal stays a planned task.

#### D. Namespace or critical object deleted by accident

Re-sync from GitOps, or restore from Velero. You can also restore an etcd snapshot into a scratch cluster, extract the objects with `kubectl get -o yaml`, and re-apply them to production. This is safer than rewinding production, which undoes every good change made since the snapshot.

Match the scenario to your failure before you touch any manifest. Here is an example. The API is slow, one control-plane node is unresponsive, and a certificate-expiry warning has appeared at the same time. A dead node with intact quorum is a member replacement. A slow API with healthy etcd points to clients and webhooks. The expiry warning is a renewal to do now. Sort the alerts first, rather than restoring a snapshot for everything.

### 4. Common mistakes

#### Basics before you start

In simple words, these are the habits that cause most problems in this area. Each one looks harmless on day one, and each one costs time later. Use the list as a checklist when you review a change.

A tiny example: a team jumps two minor versions in one night and has no etcd snapshot. A removed API breaks an operator, and there is no way back.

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

### Checkpoint questions

<details>
<summary>1. In a 3-node HA `kubeadm` control-plane upgrade, what is the difference between `kubeadm upgrade apply` and `kubeadm upgrade node`?</summary>

- **`kubeadm upgrade apply v1.31.x`:** runs only on the first control-plane node (`cp1`). It runs cluster-wide preflight checks, updates the `kubeadm-config` and `kubelet-config` ConfigMaps in `kube-system`, renews the PKI certificates on `cp1`, rewrites its static pod manifests to `v1.31.x`, and upgrades the cluster-wide `coredns` Deployment and `kube-proxy` DaemonSet.
- **`kubeadm upgrade node`:** runs on `cp2`, `cp3` and every worker. It downloads the updated `ClusterConfiguration` and `KubeletConfiguration`, renews local certificates, rewrites the local static pod manifests on `cp2` and `cp3`, and updates `/var/lib/kubelet/config.yaml`.
</details>

<details>
<summary>2. When 1 of 3 control-plane nodes (`cp2`) in a stacked-etcd cluster permanently fails, should you run `etcdutl snapshot restore`?</summary>

No. `cp1` and `cp3` keep quorum (2 of 3), and no data is lost. A restore would take down the cluster and rewind the state. Replace the member online:
1. `etcdctl member remove <cp2-member-id>`, then `kubectl delete node cp2`.
2. Provision a new host and run `kubeadm join ... --control-plane --certificate-key <key>`. It joins the live etcd cluster and copies the current state.
</details>

<details>
<summary>3. Walk through restoring a 3-node stacked-etcd cluster when ALL 3 members are lost or corrupted.</summary>

1. Stop `kube-apiserver` and `etcd` on all three nodes. Move `/etc/kubernetes/manifests/{kube-apiserver,etcd}.yaml` to `/root/`, and move `/var/lib/etcd` to `/var/lib/etcd.bak`.
2. Copy the same `.db` snapshot to all three nodes.
3. Run `etcdutl snapshot restore` on each node with its own `--name` (`cp1`, `cp2` or `cp3`) and `--initial-advertise-peer-urls=https://<node-ip>:2380`. Use an identical `--initial-cluster="cp1=https://10.0.0.11:2380,cp2=https://10.0.0.12:2380,cp3=https://10.0.0.13:2380"` and `--initial-cluster-token=etcd-cluster-restored-1` on every node.
4. Move `/var/lib/etcd-restored` to `/var/lib/etcd`, then run `chown -R root:root /var/lib/etcd`.
5. Move the manifests back, verify `etcdctl endpoint health --cluster`, then restart `kube-controller-manager`, `kube-scheduler`, the CNI and operator pods to clear stale informer caches.
</details>

<details>
<summary>4. What happens if all 1-year leaf certificates on a `kubeadm` cluster expire together (cluster not upgraded for 13 months), and how do you recover?</summary>

When `/etc/kubernetes/pki/{apiserver,apiserver-kubelet-client,front-proxy-client,etcd/server,etcd/peer}.crt` expire, `kubectl` fails with `x509: certificate has expired or is not yet valid`. The `kubelet` and `kube-apiserver` can no longer authenticate to each other. Running containers keep running. On each control-plane node:
1. `sudo kubeadm certs check-expiration`.
2. `sudo kubeadm certs renew all` (using the 10-year local CA `ca.key`).
3. Restart the static pods: `crictl stopp $(crictl pods --name 'kube-apiserver|kube-controller-manager|kube-scheduler|etcd' -q)`.
4. Copy the renewed `/etc/kubernetes/admin.conf` to `$HOME/.kube/config`. If the worker `kubelet.conf` certificates also expired, regenerate them with `kubeadm kubeconfig user --org system:nodes --client-name system:node:<node>`, and restart `kubelet`.
</details>

## 5.21 Certificates and identity

### 1. The Kubernetes PKI

![Kubernetes certificates and expiry](/img/tr/k8s-06/03-certificates.jpg)

*Figure 5.21.1. Cluster, etcd and front-proxy CAs, leaf certificates, renewal flow and what expiry looks like.*

#### Basics before you start

In simple words, a certificate is a signed file that proves who a server or a client is. A certificate authority (CA) is the trusted signer that creates those files. A private key is the secret half of the pair, and it must never leave the machine that owns it. PKI (public key infrastructure) is the whole set of CAs, certificates and keys. A kubeadm cluster keeps its PKI in `/etc/kubernetes/pki`.

- **Leaf certificate.** A certificate that signs no other certificate. It is used by one server or client.
- **TLS.** The encrypted connection that uses certificates to prove identity.
- **Expiry.** The date after which a certificate is refused. An expired certificate breaks the connection, even when everything else is healthy.

A tiny example: `kubectl` shows `x509: certificate has expired`. The cluster is not hacked. The API server's leaf certificate passed its end date, and the fix is a renewal.

A kubeadm cluster keeps a small PKI in `/etc/kubernetes/pki`. It holds certificates, keys and the certificate authorities that sign them. The list below shows who signs whom. Read each relationship as "signed by".

There are three root CAs, and each one is a separate trust domain:

- the **cluster CA**
- the **etcd CA**
- the **front-proxy CA**

A certificate signed by one CA is not accepted by a component that trusts another. The CA private keys live on the control-plane nodes, so back them up offline (see the etcd backup section). Leaf certificates last **1 year** by default, and the CAs last 10 years.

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

### 2. Troubleshooting

#### Basics before you start

In simple words, this table lists the symptoms you see most often for certificates and identity. Each row names a likely cause and the first fix to try. Read the error text first, because it usually names the broken layer.

A tiny example: `kubectl` prints `x509: certificate has expired`. The row tells you the cause is a leaf certificate, so you renew it.

Start from the symptom, not from the component you suspect.

| Symptom | Likely cause | Fix |
|---|---|---|
| `x509: certificate has expired` (kubectl, kubelet or API) | Leaf certificate expiry | `kubeadm certs renew`, restart components; add expiry alerts |
| Nodes NotReady after a year; kubelet TLS errors | Kubelet client certificate rotation failed, or CA mismatch | Re-bootstrap kubelet, check CSR approvals, `rotateCertificates` |
| `kubectl logs` fails: unknown authority or no SAN | Kubelet serving certificate self-signed, or CSR not approved | Enable `serverTLSBootstrap`, approve CSRs, install an approver |
| Webhook `failed calling webhook ... x509` or `context deadline exceeded` | Expired or mismatched `caBundle`; webhook down or slow | Fix certificate or CA injection, scale the webhook, adjust timeout or failurePolicy |
| All pod creations rejected | Broken validating webhook with `Fail` | Delete or patch the webhook configuration, restore the service, add exclusions |
| OIDC login fails | Clock skew, wrong issuer or audience, CA trust, missing groups claim | API server logs, token claims, `kubectl auth whoami` |
| Impersonation denied | Missing `impersonate` permission | RBAC for impersonate verbs |
| CSR stuck Pending | No approver | Approve manually or deploy an approver |
| ServiceAccount tokens invalid after maintenance | `sa.key` rotated without keeping the old public key | Keep the old key in the `--service-account-key-file` list during rotation |

### 3. Common mistakes

#### Basics before you start

In simple words, these are the habits that cause most problems in this area. Each one looks harmless on day one, and each one costs time later. Use the list as a checklist when you review a change.

A tiny example: nobody watches certificate expiry. One year after the build, the leaf certificates expire together, and `kubectl`, the kubelets and the API server stop trusting each other.

- **Certificates:** ignoring expiry until the cluster dies, not monitoring it, not renewing kubelet serving certificates, leaving CA keys unprotected, treating client certificates as revocable, and issuing long-lived admin certificates to humans.
- **Webhooks:** `Fail` with no exclusions, a single replica, slow external calls, and expired certificates.
- **Rotation:** rotating `sa.key` without keeping the old public key, which breaks existing tokens.

### How it fails

In simple words, these are the failures seen most often in this section. Each item gives the symptom, the cause and the first check.

1. **kubectl says the certificate has expired.** The leaf certificate passed its end date. Run `kubeadm certs check-expiration`, renew, restart the static pods, and copy `admin.conf` again.
2. **Nodes go NotReady a year after the build, with kubelet TLS errors.** Kubelet client rotation failed, or the CA does not match. Re-bootstrap the kubelet, check the CSR approvals, and confirm `rotateCertificates` is set.
3. **`kubectl logs` fails with unknown authority or a missing SAN.** The kubelet serving certificate is self-signed, or its CSR was never approved. Enable `serverTLSBootstrap`, approve the CSRs, and install an approver.
4. **A webhook call fails with `x509` or a deadline error.** The `caBundle` is expired or does not match, or the webhook is down. Fix the certificate injection, scale the webhook, and review the timeout and failure policy.
5. **Every pod create is rejected with a webhook timeout.** A validating webhook with `failurePolicy: Fail` is down. Check its endpoints, then delete or patch the configuration to restore service, and add exclusions.
6. **A namespace will not accept new objects.** It is stuck in `Terminating`. Read the namespace conditions and the finalizers on the remaining objects.

### Checkpoint questions

<details>
<summary>1. What are the three root CAs and the non-CA keypair created by kubeadm in `/etc/kubernetes/pki`, and why are they separate trust domains?</summary>

1. **Cluster CA (`ca.crt`/`ca.key`, 10 years):** signs the `kube-apiserver` serving certificate, `apiserver-kubelet-client`, the kubelet client and serving certificates, the controller-manager and scheduler client certificates, and `admin.conf`.
2. **etcd CA (`etcd/ca.*`):** used only for mutual TLS between etcd peers, the etcd server, and the API server's etcd client. A valid Kubernetes user or kubelet certificate signed by the cluster CA therefore cannot connect to `etcd:2379`.
3. **Front-proxy CA (`front-proxy-ca.*`):** covers mutual TLS between the API server and aggregated API servers (`metrics-server`, custom `APIService`s), so ordinary client certificates cannot spoof `X-Remote-User` headers.
4. **ServiceAccount keypair (`sa.key`/`sa.pub`):** a plain key pair, not an X.509 CA. It signs and verifies ServiceAccount JWTs.
</details>

## 5.22 Troubleshooting Kubernetes from the node: crictl, nsenter, tcpdump and ip

### 1. Method

![Node NotReady: what to check](/img/tr/k8s-06/01-node-notready.jpg)

*Figure 5.22.1. Node NotReady checklist: conditions, kubelet, runtime, CNI, pressure, certificates, clock and API path.*

#### Basics before you start

In simple words, troubleshooting is a search. You start with a broad question, such as "is it one pod or the whole cluster?", and you make each step narrower. A layer is one part of the stack, such as the application, the pod network, DNS, storage, the node or the control plane. Scope means how wide the failure is.

A tiny example: only one pod in a deployment fails. That points at the pod, its app or its node. If every pod on one node fails, the node is the suspect. If the failures began right after a deploy, the deploy is the suspect.

A failing workload rarely tells you where the fault is. First measure how wide the failure is: one pod, one node, one namespace, one zone, or the whole cluster. The list below turns that scope into a choice of layer, and each layer has its own first checks.

Scope comes first because it cuts the list fastest, as the example above shows. Then pick the layer the symptom points to, form a hypothesis, and run the cheapest test that separates it from the alternatives. That test is often a single command.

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

![Troubleshooting toolkit: kubectl to the node](/img/tr/k8s-06/05-toolkit.jpg)

*Figure 5.22.2. When to stay in kubectl and when to drop to crictl, nsenter, tcpdump and journalctl on the node.*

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

### 5. Common mistakes

#### Basics before you start

In simple words, these are the habits that cause most problems in this area. Each one looks harmless on day one, and each one costs time later. Use the list as a checklist when you review a change.

A tiny example: an engineer deletes a crash-looping pod to fix it. The new pod starts clean, the `--previous` logs that held the cause are gone, and the same crash returns an hour later.

- Restarting before diagnosing, or deleting a crashing pod instead of reading `--previous` logs. Trusting `Running` and ignoring readiness and events.
- Debugging the application when the node, network or storage is at fault (or the reverse). Testing only through Service names, which adds DNS, NAT and policy to the test.
- Running `tcpdump` only on the node's primary interface, which misses the veth and bridge hops.
- Changing several things at once, or leaving fixes undocumented.
- Using `kubectl delete pod --force` on stateful workloads, and removing finalizers without understanding the cleanup they do.
- Ignoring kernel logs (Xid, OOM, I/O errors).
- Leaving privileged debug pods and ephemeral containers running.
- Alerts without links to the playbook, the dashboard and the confirming command.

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

### Checkpoint questions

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
<summary>3. Walk through the four-hop bisection when Pod A cannot reach `http://vllm.serving.svc.cluster.local:80/health`.</summary>

From Pod A (or `nsenter -n` on its node), test in this order:
1. **Same-node backend pod IP** (`curl http://<pod-ip>:8000/health`). If this fails, check the backend app, `ss -ltnp`, `targetPort`, the local CNI or a NetworkPolicy.
2. **Cross-node backend pod IP.** If hop 1 works but this fails, check the cross-node CNI routing, the overlay firewall (UDP 4789 or 6081, BGP 179), and the MTU.
3. **Service ClusterIP.** If the pod IPs work but the ClusterIP fails, check the EndpointSlices (zero Ready, wrong selector or `targetPort`), the kube-proxy or Cilium socket-LB rules, and conntrack exhaustion.
4. **Service DNS name.** If the ClusterIP works but the name fails, check CoreDNS, `/etc/resolv.conf`, or an egress NetworkPolicy that blocks port 53.
</details>

<details>
<summary>4. A Pod has been `Terminating` for 30 minutes. How do you find out why, from the API server and from the node?</summary>

API side: run `kubectl get pod <p> -o yaml`. Is there a `metadata.finalizers` entry that waits on a dead controller? Is the node NotReady, so the kubelet cannot confirm that the container died?

Node side: `crictl ps -a | grep <pod>` shows whether the container still runs. Look for D-state processes with `ps -eo pid,stat,wchan:30,cmd | awk '$2 ~ /D/'`, and `sudo cat /proc/$PID/stack`. A process stuck in `nfs_wait_on_request` or `ll_file_io_generic` (Lustre) cannot be killed until the storage recovers, until the mount is lazily unmounted (`umount -l`), or until the node reboots. Check `journalctl -u kubelet` for `UnmountVolume ... device or resource busy`, and find the open files with `sudo lsof +D /var/lib/kubelet/pods/<uid>`.
</details>

<details>
<summary>5. How do you tell whether kubelet's PLEG or `containerd` flipped a node to `NotReady`?</summary>

Look in `kubectl describe node` or `journalctl -u kubelet` for `PLEG is not healthy: pleg was last seen active 3m12s ago; threshold is 3m0s`. Then time the CRI calls with `time sudo crictl ps` and `time sudo crictl pods`. If they hang or take more than 10 seconds, containerd is overloaded or hung. The cause is often slow disk I/O under `/var/lib/containerd` during image unpacking, or a `runc` shim stuck in D state. Check `journalctl -u containerd`, `iostat -xz 1` and `/proc/pressure/io`.
</details>

## 5.25 GPU node operations in Kubernetes

### 1. Driver and toolkit failures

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

### 2. Draining a GPU node and GPU pool taints

![Draining a GPU node safely](/img/tr/k8s-06/04-drain-gpu-node.jpg)

*Figure 5.25.1. Six steps to take a GPU node out of service and back, with driver failure signals.*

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

### Checkpoint questions

<details>
<summary>1. What does the device plugin do, and why does a pod with no GPU limit see no GPU?</summary>

The device plugin advertises `nvidia.com/gpu` to the kubelet, so the scheduler knows how many GPUs a node has. It also hands the device files to the container that the scheduler placed. A pod with no GPU limit is never given the device by the kubelet, so the runtime injects no `/dev/nvidia*` files and no `nvidia-smi`.
</details>

<details>
<summary>2. Which Xid codes point to hardware, and what do you do when one appears?</summary>

Xid 79 (fell off the bus), 48 (double-bit ECC), 74 (NVLink) and repeated 63 or 64 (row remapping) usually point to hardware or the cable. Drain the node, collect the forensics with `nvidia-bug-report`, do a cold power cycle, validate the GPU, and open an RMA if the fault returns. Xid 13 and 31 often come from the application, so re-run the job on another node before you blame the hardware.
</details>

<details>
<summary>3. Walk through draining and returning a GPU node that has a repeated Xid 79.</summary>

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
