---
id: ph-03-kubernetes
title: "3. Kubernetes from first principles to troubleshooting"
sidebar_label: "3. Kubernetes"
sidebar_position: 3
description: "Kubernetes basics to advanced in one flow: architecture, workloads, networking, storage, scheduling, security, operations and troubleshooting."
---

# 3. Kubernetes from first principles to troubleshooting

## 3.1 What Kubernetes does

Kubernetes runs containers across many machines and keeps them in the state you declared. You write **desired state** ("run 3 copies of this app"). Kubernetes continuously compares it with **actual state** and acts to close the gap. This loop is called **reconciliation**, and every controller works this way.

## 3.2 The architecture

**Control plane** (the brain):

- **kube-apiserver**: the only front door. Every component and every `kubectl` command talks to it.
- **etcd**: the database that stores all cluster state. Only the API server talks to it. Back it up.
- **kube-scheduler**: picks a node for each new Pod.
- **controller manager**: runs the controllers (Deployment, ReplicaSet, Node, and others).

**Each node** (the workers):

- **kubelet**: the agent that makes the Pods assigned to its node actually run, and reports their status.
- **Container runtime** (containerd): runs the containers, through the CRI interface.
- **kube-proxy**: programs rules so Service addresses reach Pods.
- **CNI plugin**: gives Pods their network.

What happens on `kubectl apply -f deploy.yaml`: kubectl sends it to the API server, which authenticates, authorises, validates and stores it in etcd. The Deployment controller creates a ReplicaSet, which creates Pods. The scheduler assigns each Pod a node. The kubelet on that node pulls the image and starts the containers through the runtime, and the CNI plugin gives the Pod an IP.

## 3.3 Core objects

| Object | Purpose |
|---|---|
| **Pod** | One or more containers sharing a network namespace and volumes. The smallest unit. |
| **ReplicaSet** | Keeps N identical Pods running. |
| **Deployment** | Manages ReplicaSets to give rolling updates and rollback. For stateless apps. |
| **StatefulSet** | Pods with stable names and storage, started in order. For databases. |
| **DaemonSet** | One Pod on every (or selected) node. For agents and drivers. |
| **Job / CronJob** | Run to completion, once or on a schedule. |
| **Service** | A stable address and name in front of changing Pods. |
| **ConfigMap / Secret** | Configuration and sensitive data injected into Pods. |
| **Namespace** | A scope for names, quotas and access. |

Pods are disposable. Their IPs change when they are replaced, so you never connect to a Pod IP directly. You use a Service.

A minimal Deployment:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: web
spec:
  replicas: 3
  selector:
    matchLabels:
      app: web
  template:
    metadata:
      labels:
        app: web
    spec:
      containers:
        - name: web
          image: nginx:1.27
          ports:
            - containerPort: 80
          resources:
            requests:
              cpu: 100m
              memory: 128Mi
            limits:
              memory: 256Mi
          readinessProbe:
            httpGet:
              path: /
              port: 80
```

The **selector** links the Deployment to its Pods by **labels**. Labels are the glue of Kubernetes: Services, Deployments and policies all find Pods by label.

## 3.4 The Pod lifecycle and probes

A Pod moves through **Pending** (accepted, not yet running), **Running**, then **Succeeded** or **Failed**. Containers have states Waiting, Running and Terminated.

Common waiting reasons: `ContainerCreating` (pulling image or setting up), `ImagePullBackOff` (cannot pull), `CrashLoopBackOff` (starts, crashes, restarts with growing delay).

**Probes** are health checks run by the kubelet:

- **Readiness**: is it ready for traffic? If it fails, the Pod is removed from the Service but not restarted.
- **Liveness**: is it stuck? If it fails, the container is restarted.
- **Startup**: gives slow apps time before the other probes begin.

Do not make a liveness probe depend on a downstream service. That turns one outage into a restart storm.

## 3.5 Requests, limits and QoS

- **Requests** are what the scheduler reserves for the Pod. A Pod fits on a node only if requests fit.
- **Limits** are the maximum. Exceeding a CPU limit **throttles** the container. Exceeding a memory limit gets it **OOM-killed** (exit 137).
- QoS classes follow from these: **Guaranteed** (requests equal limits), **Burstable**, **BestEffort** (none). Under node pressure the kubelet evicts BestEffort first.

## 3.6 Scheduling

The scheduler first **filters** nodes that cannot run the Pod, then **scores** the rest. You influence it with:

- **nodeSelector** and **node affinity**: run on nodes with certain labels.
- **Taints and tolerations**: a taint repels Pods from a node unless they tolerate it. GPU nodes are often tainted so only GPU workloads land there.
- **Pod affinity and anti-affinity**: keep Pods together or spread them apart.
- **Topology spread constraints**: spread across zones or nodes.
- **Priority and preemption**: important Pods can evict less important ones.

A Pod stuck in **Pending** is almost always a scheduling problem. `kubectl describe pod` shows the reason in Events: insufficient CPU, memory or GPU, an untolerated taint, or an unbound volume.

## 3.7 Services and networking

Kubernetes networking rules: every Pod gets its own IP, and every Pod can reach every other Pod without NAT. A **CNI plugin** (Calico, Cilium, Flannel and others) implements this.

**Service types:**

| Type | What it gives |
|---|---|
| ClusterIP | A virtual IP reachable only inside the cluster (default) |
| NodePort | Also opens a port on every node |
| LoadBalancer | Also asks the cloud for an external load balancer |
| Headless (clusterIP None) | No virtual IP; DNS returns the Pod IPs |

A Service selects Pods by label. The matching Pod IPs are kept in **EndpointSlices**, and only **ready** Pods are included. **kube-proxy** turns the Service IP into one of those Pod IPs using iptables or IPVS rules.

**DNS** is provided by CoreDNS. A Service is reachable at `service.namespace.svc.cluster.local`, and short names work inside the same namespace.

**Ingress** (or the newer Gateway API) routes external HTTP traffic to Services by host and path, through an ingress controller.

**NetworkPolicy** restricts which Pods may talk to which. By default everything is allowed. Once a policy selects a Pod, only what is explicitly allowed gets through. Policies need a CNI that enforces them.

## 3.8 Storage

Containers lose their filesystem when they restart. For data that must survive:

- **Volume**: storage mounted into a Pod. `emptyDir` lives as long as the Pod.
- **PersistentVolume (PV)**: a piece of storage in the cluster.
- **PersistentVolumeClaim (PVC)**: a Pod's request for storage.
- **StorageClass**: how to create storage on demand. The **CSI driver** talks to the storage system and creates the volume dynamically.

Flow: a Pod references a PVC, the StorageClass provisions a PV, the PVC binds to it, the kubelet mounts it. A Pod stuck in Pending with "unbound PVC" means no matching storage could be provisioned.

## 3.9 Configuration and security

- **ConfigMaps** hold settings. **Secrets** hold sensitive values. Both can be env variables or mounted files. Secrets are only base64-encoded by default, so enable encryption at rest and limit who can read them.
- **RBAC** controls who may do what. A **Role** lists allowed verbs on resources in a namespace. A **RoleBinding** gives it to a user, group or **ServiceAccount**. `ClusterRole` and `ClusterRoleBinding` work cluster-wide. Check with `kubectl auth can-i`.
- **Pod security**: run as non-root, drop capabilities, use a read-only root filesystem, and apply the Pod Security Standards.
- Every request to the API server passes authentication, then authorisation, then admission control, in that order.

## 3.10 Operations

- **Rolling update**: a Deployment replaces Pods gradually, keeping the service up. `maxSurge` and `maxUnavailable` control the pace. `kubectl rollout status`, `kubectl rollout undo` roll forward and back.
- **Autoscaling**: the **Horizontal Pod Autoscaler** changes replica count by a metric such as CPU. The **Cluster Autoscaler** adds nodes when Pods cannot be scheduled.
- **Node maintenance**: `kubectl cordon` stops new Pods landing, `kubectl drain` evicts the existing ones safely, respecting **PodDisruptionBudgets**.
- **Upgrades**: control plane first, then nodes, one minor version at a time.
- **etcd backup**: take regular snapshots. Losing etcd without a backup loses the cluster's state.
- **GPUs**: a device plugin advertises `nvidia.com/gpu` to the scheduler, and a Pod asks for it in its limits. The container toolkit makes the driver available inside the container.

## 3.11 Troubleshooting method

Start from the object and go inward.

```bash
kubectl get pods -o wide                 # status, node, IP
kubectl describe pod NAME                # Events: the reason is usually here
kubectl logs NAME [-c container] [--previous]
kubectl get events --sort-by=.lastTimestamp
kubectl exec -it NAME -- sh
kubectl get svc,endpointslices
kubectl top pods ; kubectl top nodes
kubectl get nodes ; kubectl describe node NAME
```

| Symptom | First thing to check |
|---|---|
| Pending | `describe pod` Events: resources, taints, PVC |
| ImagePullBackOff | Image name, tag, registry credentials |
| CrashLoopBackOff | `logs --previous`, exit code, probes, config |
| OOMKilled / exit 137 | Memory limit too low, or a leak |
| Running but not Ready | Readiness probe failing |
| Service has no endpoints | Selector labels do not match, or Pods not ready |
| Cannot reach Service | DNS, endpoints, NetworkPolicy, kube-proxy |
| Node NotReady | kubelet, runtime, disk or memory pressure, network |

If `kubectl` itself fails, suspect the API server, certificates or your kubeconfig. If nodes are NotReady, SSH to the node and check `systemctl status kubelet`, `journalctl -u kubelet`, and `crictl ps`.

## 3.12 Closing questions: answer aloud

1. Walk through everything that happens after `kubectl apply` of a Deployment.
2. What does each control-plane component do, and which one talks to etcd?
3. Deployment, StatefulSet, DaemonSet: when do you use each?
4. Readiness versus liveness: what happens when each fails?
5. Requests versus limits: what happens on exceeding each?
6. A Pod is Pending. List the causes and how you tell them apart.
7. A Service returns nothing. How do you debug it?
8. How does a Pod reach a Service, and what do EndpointSlices and kube-proxy do?
9. How do you drain a node safely?
10. How do you schedule a Pod onto a GPU node and keep other Pods off it?
