---
id: "ph-k8s-04"
title: "ConfigMaps, Secrets, RBAC and storage"
sidebar_label: "4. Config, RBAC, storage"
sidebar_position: 4
description: "ConfigMaps and Secrets, ServiceAccounts, authentication and RBAC, PersistentVolumes, StorageClasses and CSI."
---
# ConfigMaps, Secrets, RBAC and storage

> **Purpose:** Build an end-to-end mental model of Kubernetes: API and desired state, scheduling, node execution, networking, storage, security and operations. This is the interview-level overview; use the full chapters for implementation detail.

## Interview quick pass

**Interview quick pass.** ConfigMaps provide non-sensitive configuration; Secrets hold sensitive values but still require encryption at rest, restricted RBAC and careful delivery. ServiceAccounts provide workload identity; RBAC grants verbs on resources within a scope. Storage flows from PVC to StorageClass/PV and CSI provisioning, attach and mount. Diagnose access with `kubectl auth can-i`, inspect the Pod's ServiceAccount and events, and follow PVC/PV/CSI events when mounts or provisioning fail.

## 5.16 Configuration, secrets and RBAC

### 1. ConfigMaps

Suppose a training job needs a log level and a hyperparameter file. Those settings are not confidential, so they belong in a ConfigMap rather than a Secret. A ConfigMap holds non-confidential configuration as key-value pairs. Use `data` for UTF-8 text and `binaryData` for bytes. The total size is up to ~1 MiB, which is the etcd and object limit. Think of a ConfigMap as a sticky note on the fridge. Anyone in the house can read it, and nobody expects it to hold a password. You can create one from literals, files or directories:
```bash
kubectl create configmap trainer-config --from-literal=LOG_LEVEL=info --from-file=hparams.yaml
kubectl create configmap nccl-env --from-env-file=nccl.env
```
The pod spec below shows three ways to consume a ConfigMap. `envFrom` loads every key as an environment variable, `env` picks out a single key, and `volumeMounts` places the files into the container.

### 2. Secrets

A data scientist pastes a Hugging Face token into a ConfigMap to get a job running, and the job works. Weeks later, a colleague with read access to the namespace runs `kubectl get configmap -o yaml` and copies the token into a chat message. Nothing was hacked. The token was simply stored in the wrong kind of object. That is the situation a Secret exists to prevent.
A Secret looks much like a ConfigMap. Its `data` field holds base64-encoded values, and `stringData` accepts write-only plain text. Kubernetes treats it differently, though. When a Secret is mounted, it sits in tmpfs on the node, and the kubelet does not write it to disk. RBAC restricts it through its own `secrets` resource, and it is eligible for encryption at rest. The types are `Opaque`, `kubernetes.io/tls` (which uses `tls.crt` and `tls.key`), `kubernetes.io/dockerconfigjson` for image pulls, `kubernetes.io/basic-auth`, `kubernetes.io/ssh-auth`, `kubernetes.io/service-account-token` (the legacy type) and `bootstrap.kubernetes.io/token`.

### 3. Projected volumes and ServiceAccount tokens

A pod often needs a token, a CA bundle and its own labels at the same time. A projected volume gathers those in one directory. A projected volume combines several sources in one directory. The sources are `secret`, `configMap`, `downwardAPI`, `serviceAccountToken`, and `clusterTrustBundle`, which holds CA bundles. The example below combines three of them.
Notice the `serviceAccountToken` source. Its token is valid only for the `vault` audience. `expirationSeconds: 3600` means the kubelet refreshes the token before it expires.

### 5. RBAC

A new engineer joins team A and needs to read training logs, but must not be able to delete another team's jobs. Writing that rule is what RBAC is for. Each rule answers one question: who can do which verb to which resource, and where. RBAC decides whether a request proceeds. It authorises requests by verbs on resources within namespaces. Four API objects do the work, and the table compares them.
A binding's subjects can be a `User`, a `Group` or a `ServiceAccount`. Each rule names `apiGroups`, `resources`, and `verbs`. It can add `resourceNames` to restrict it to specific objects, or `nonResourceURLs`. Resources can include subresources such as `pods/exec`, `pods/log`, `pods/eviction`, `nodes/proxy` and `deployments/scale`. The verbs are `get`, `list`, `watch`, `create`, `update`, `patch`, `delete` and `deletecollection`. The special verbs are `impersonate`, `bind`, `escalate`, `approve`, `sign` and `use`.

### 7. Failure modes and troubleshooting

Your first sign of trouble is usually a symptom, not a cause. The table maps common symptoms to their likely causes and fixes. Check the symptom column first, because it tells you which command to run next. Read each row as a short diagnosis: the symptom you see, the cause that usually produces it, and the first fix to try. If the cause is not obvious, go back to the symptom and inspect the object it names with `describe` or `auth can-i`.

## 5.17 Storage internals: volumes, PV and PVC, CSI and mounts

### 1. Volume types at a glance

Every pod needs a place to put its files, and the volume type decides how long that place lasts. If you are choosing a type for a new workload, decide first how long your data must live. Pick the wrong type and your data disappears when the pod moves. Think of the volume types as different kinds of storage. One is a shelf in the room, which gets cleared when the room is cleared. Another is a locker rented in your name, which stays rented after you leave the building. The table below compares the main types by lifetime and typical use.
Lifetime works like nested boxes. A container sits inside a pod, and a pod sits on a node. A volume tied to the pod disappears with the pod, and a volume tied to the node disappears with the node. A claim sits outside both boxes, which is why it can survive both. The lifetime column is the one to check first. A volume that lives as long as the pod survives a container restart, but not a pod deletion. A volume that lives as long as the node disappears with the node. Only a persistentVolumeClaim is independent of the pod, which is why durable data belongs there. The table gives the comparison; the rest of this chapter explains how the durable options work.

### 2. PersistentVolumes, Claims and StorageClasses

A training engineer asks for "2 TB for checkpoints" and expects it to appear on the right machine. Three objects make that happen. The claim states the need, the PersistentVolume is the storage that satisfies it, and the StorageClass describes how new storage should be created. Think of the claim as a purchase order, the PV as the item that arrives, and the StorageClass as the catalog that says how each item is made. The diagram shows how they connect.
A PersistentVolume is a cluster-scoped record of a piece of storage. It holds the capacity, access modes, reclaim policy, mount options, node affinity, and a source that names the CSI driver, a `volumeHandle` and its attributes. An administrator can create one by hand, which is called static provisioning. A provisioner can also create one on demand, which is called dynamic provisioning. A PersistentVolumeClaim is the namespaced request. It names a size, access modes, a volume mode, a StorageClass and optionally a selector or a `volumeName`. The PV controller then binds the claim to a suitable volume. It prefers the smallest volume that meets the capacity, class, modes, selector and node affinity. The binding is exclusive and one to one.

### 3. The CSI architecture

The Container Storage Interface, or CSI, is a gRPC specification between an orchestrator and a storage driver. Kubernetes uses sidecar containers around the driver. This means a driver author implements only the CSI services and leaves the Kubernetes wiring to the sidecars. Think of CSI as a standard power socket. Each storage vendor builds its own device, and the cluster offers one standard socket. The sidecars are the adapters that connect that socket to Kubernetes objects.
The controller runs as a Deployment on any node. The node service runs as a DaemonSet on every node. The diagram shows which sidecar watches which object and calls which driver function. Read the controller side first, then the node side. If you are tracing a failed volume, follow the steps in order until you find where it stops. Think of the sidecars as office staff on the Kubernetes side. They take requests from the API objects and pass them along. The driver is the crew on the storage side, and it does not need to understand Kubernetes objects at all.

### 4. Mount mechanics (what the kernel does)

Suppose a pod starts, reports that its data folder is missing, and nobody can say what happened in between. The kernel did a series of quiet steps before your program ran at all. When a pod starts, the kernel does a lot of quiet work before your program runs. Knowing these steps helps you find a failed mount on the node.
- The kubelet creates directories under `/var/lib/kubelet/pods/<pod-uid>/volumes/<plugin>/<volume>/`. Bind mounts expose them in the container's mount namespace. Mount propagation, which can be `None` (the default), `HostToContainer` or `Bidirectional`, controls whether a mount made inside or outside a namespace is visible on the other side. CSI node plugins and some agents need this. Think of mount propagation as a window between two rooms. With `None`, the window is painted shut, so a mount made in one room stays in that room. `Bidirectional` opens the window in both directions.

### 6. Operations and failure modes

#### Capacity and monitoring
A volume that looked fine on Monday is full by Friday, and the job that writes to it fails in the middle of the night. Watch the storage metrics, so that you hear about a filling volume long before the job does. `kubelet_volume_stats_used_bytes` and `kubelet_volume_stats_capacity_bytes` show space. `kubelet_volume_stats_inodes_used/_inodes` shows inodes. Alert at 80% for both bytes and inodes, so you hear about a filling volume early. The CSI sidecars export `csi_sidecar_operations_seconds`, and the kubelet exports `storage_operation_duration_seconds` and `volume_manager_total_volumes`. PV phases such as Pending, Bound, Released and Failed are visible through `kube_persistentvolumeclaim_status_phase` and `kube_persistentvolume_status_phase`. Backend metrics come from Ceph and the file server.

## What to be able to explain
- Trace a workload from `kubectl apply` through API validation, persistence, scheduling and kubelet/runtime execution.
- Explain how Pods, Deployments, Services, DNS, Ingress and CNI fit together.
- Diagnose Pending, CrashLoopBackOff, ImagePullBackOff, NotReady and unreachable Service symptoms methodically.
- Explain resource requests/limits, probes, storage claims and RBAC at a practical level.
