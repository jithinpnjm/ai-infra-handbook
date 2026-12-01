---
id: "ph-k8s-01"
title: "Architecture, API server, etcd and controllers"
sidebar_label: "1. Architecture and control plane"
sidebar_position: 1
description: "Control-plane and node components, how a request becomes cluster state, etcd basics, controllers and the reconcile loop."
---
# Architecture, API server, etcd and controllers

> **Purpose:** Build an end-to-end mental model of Kubernetes: API and desired state, scheduling, node execution, networking, storage, security and operations. This is the interview-level overview; use the full chapters for implementation detail.

## Interview quick pass

**Interview quick pass.** Kubernetes is a declarative control system. `kubectl` sends desired objects to the API server, which authenticates, authorizes, admits and persists them in etcd. Controllers reconcile desired and observed state; the scheduler binds unscheduled Pods to nodes; the kubelet asks the container runtime to create and maintain containers. The API server is the control-plane front door, and etcd is the source of truth. If something stalls, identify which hand-off stopped: API, controller, scheduler, kubelet or runtime.

## 5.3 Kubernetes architecture overview: components and what talks to what

### 1. The big picture

![Kubernetes architecture and control plane components](/img/linux-prelims/70a-k8s-architecture-control-plane.jpg)
*Figure: The big picture and the control plane components.*
Suppose a colleague says, "kubectl is timing out, so the cluster is down." That sentence hides several possible failures. The API server might be overloaded, etcd might be slow, or the network path might be broken. Only a map of the whole cluster lets you split that sentence into separate questions. Start with the diagram below. It shows every major part of a cluster and every link between them. Use it as your map while you read the rest of this chapter.

### 2. Control plane components

The control plane holds the cluster's state and makes its decisions. Each part has a narrow job, and this section covers them one at a time. Suppose `kubectl apply` hangs. Read this section as a list of suspects, and ask which one would make the hang look exactly like that.
#### kube-apiserver

### 3. Node components

![Kubernetes node components, ports and trust](/img/linux-prelims/70b-k8s-node-ports.jpg)
*Figure: kubelet, kube-proxy, the container runtime, and ports and trust between components.*
Suppose a node flips to `NotReady` in the middle of the night. The node is the place where pods actually run, so the components on it are the first suspects. Every worker node runs a small set of components next to the containers. Each one has a clear job, and together they keep the node working as part of the cluster.
```
$ kubectl describe nodes kube1
```

### 5. The declarative object model

![Declarative model, kubectl apply flow, HA and add-ons](/img/linux-prelims/70c-k8s-declarative-apply-ha.jpg)
*Figure: The declarative object model, from kubectl apply to a running container, HA and add-ons.*
Every API object follows the same outline. It carries `apiVersion` and `kind`, plus `metadata` with a name, namespace, uid, labels, annotations, ownerReferences, finalizers, resourceVersion and generation. The `spec` holds the desired state, which users and controllers write. The `status` holds the observed state, which controllers and the kubelet write. Several properties make this model work.

### 7. High availability and failure behaviour

Suppose the on-call phone rings at night and says that one API server is down. Is that an outage? The answer depends on the layout and on which part failed. This section covers the layouts first, then what happens when each part fails.
#### Topologies

## 5.5 The API server and etcd: how a request becomes cluster state

### 1. The API surface

![API server surface and request pipeline](/img/linux-prelims/70d-k8s-apiserver-pipeline.jpg)
*Figure: API groups and versions, and the request pipeline from authentication to etcd.*
Before you can follow a request, you need a map of where requests can go. Every object in the cluster has an address in the API, and the address follows a pattern. Once you can read the pattern, a URL in a log stops being noise and becomes a sentence you can translate.

### 2. The request pipeline

A request can be rejected at several points on its way in. Think of the API server as a building with a series of security desks. You show your badge at the front door, then the guard checks what you are allowed to do, then a clerk may stamp or change your form, and only then does the record go into the filing room. Knowing the order of those desks tells you where to look when a call fails. The diagram shows the path.
Stage 1 is authentication, which decides who is making the request. It produces a user, groups and extra fields. Clients can present a client certificate, which the kubeadm admin, the kubelet and the controller-manager all use. ServiceAccount tokens are projected, audience-bound JWTs with a short life, and the API server verifies them with its ServiceAccount signing key. A JWT is a signed token that carries its own claims, so the server can check it without asking anyone. OIDC id tokens from an identity provider work too, as do webhook token review and authenticating proxy headers. An anonymous request becomes `system:anonymous`, unless you turn anonymous access off.

### 3. resourceVersion, generation and concurrency

![resourceVersion, writes, etcd internals and control-plane saturation](/img/linux-prelims/70e-k8s-resourceversion-etcd.jpg)
*Figure: Optimistic concurrency, create/update/patch/apply, etcd internals and diagnosing saturation.*
Two clients can read the same object, change it, and write it back. Without a check, the second write can silently erase the first. Picture two engineers editing one shared document. The second one saves last, and the first engineer's edits vanish with no warning. The `resourceVersion` field is the check that prevents this, and it works like a version stamp on that document.

### 7. etcd internals

#### Data model and Raft
etcd is a replicated, linearizable key-value store. Its members use Raft, a consensus algorithm. The idea is simple. One member is the leader, and it accepts every write. Before the leader confirms a write, a majority of members must have saved it. Here is the sequence. One leader accepts writes and appends them to its log, the WAL, which is the write-ahead log. A write-ahead log records each change on disk before the change takes effect, so a crash can be replayed. The leader replicates the entries to followers. Once a majority has persisted an entry, with an `fsync` per commit, the leader commits it. An fsync is the call that forces data out of memory onto the physical disk. It then applies the entry to the state machine, which is a bbolt B+tree. bbolt is the embedded storage engine that holds etcd's data on disk.

### 9. Diagnosing control-plane saturation

When the platform slows down, match the symptom to a cause in the table below. Each row names the metric or log to check and the fix that usually follows. Start from what users see, because that is the symptom you can confirm first. Then work toward the metric that explains it.
Start with the metric named in the matching row. If the metric points at a client, the audit log shows which one is sending the traffic. Many saturation problems have one root cause that shows up in several rows. A slow disk, for example, can look like slow `kubectl`, leader flapping and webhook timeouts all at once. Fix the disk first, then recheck the other rows.

## 5.6 Controllers and the reconcile loop: how Kubernetes thinks

### 1. The controller pattern

![Controller pattern, informers, work queues and built-in controllers](/img/linux-prelims/70f-k8s-controllers-reconcile.jpg)
*Figure: The reconcile loop, informers and work queues, and a tour of built-in controllers.*
You delete a pod that belongs to a Deployment, and a replacement appears within moments. Nobody typed a command to create it. That behavior comes from the controller pattern, and it is the idea behind everything else in this chapter. Once you see it, a lot of surprising cluster behavior stops being surprising.

### 2. The machinery: informers and work queues

Hundreds of controllers in a large cluster all need to know about the same objects. If each one asked the API server for a full list on every decision, the API server would carry an enormous load. The machinery below exists to prevent that. It turns many small questions into one long conversation, and it keeps a local copy of the answers so that every decision is a fast lookup.
Controllers use `client-go`, and `controller-runtime` builds on top of it (see 5.31). The reflector performs a LIST of a resource, then a WATCH that starts from the returned resourceVersion. It handles reconnects, and it relists when it receives `410 Gone` (covered in 5.5). Its changes flow into a DeltaFIFO. A DeltaFIFO is a queue of changes, where each item says what happened, such as added, updated or deleted, and what the object looked like.

### 3. Built-in controllers (a tour)

Every cluster ships with a set of controllers that already run your workloads. You do not install them. They are part of kube-controller-manager and the cloud controller manager. Knowing what each one owns tells you where to look when an object changes without your input. The tour below goes through the ones you will meet most often.
#### Deployment → ReplicaSet → Pod
```bash
kubectl create deployment web --image=nginx:1.27 --replicas=3
kubectl get deploy,rs,pods -l app=web -o wide
kubectl get rs -l app=web -o jsonpath='{range .items[*]}{.metadata.name}{" owner="}{.metadata.ownerReferences[0].name}{"\n"}{end}'
kubectl set image deploy/web nginx=nginx:1.27.1      # new ReplicaSet, rolling shift
kubectl rollout status deploy/web; kubectl rollout history deploy/web; kubectl rollout undo deploy/web
kubectl delete pod -l app=web --wait=false           # ReplicaSet recreates them
```

### 4. Owners, selectors, finalizers, conditions

![Owners, selectors, finalizers and conditions](/img/linux-prelims/70g-k8s-controllers-owners-finalizers.jpg)
*Figure: How controllers use owner references, finalizers and conditions, and how they fail.*
#### Reconciliation loops and the loose link to Pods

### 6. Failure modes and diagnostics

A controller problem usually shows up as a symptom on an object: a rollout that stalls, a pod that keeps coming back, or a namespace that never finishes deleting. The symptom is what you see first, and the cause hides behind it. The table below maps each symptom to its likely cause and to the check that confirms it. Start with the symptom you see, and work through the checks in order.
You can use the table as a starting point, because some symptoms have more than one possible cause. Start with the row that matches your symptom. If several rows seem to fit, check the cheapest one first, usually the controller logs or the lease holder, because those take seconds to read. If the controller uses controller-runtime, it exposes metrics you can chart. These include `controller_runtime_reconcile_total{result}`, `controller_runtime_reconcile_time_seconds`, `controller_runtime_active_workers`, `workqueue_*` and `rest_client_requests_total`, along with the leader election gauges.

## What to be able to explain
- Trace a workload from `kubectl apply` through API validation, persistence, scheduling and kubelet/runtime execution.
- Explain how Pods, Deployments, Services, DNS, Ingress and CNI fit together.
- Diagnose Pending, CrashLoopBackOff, ImagePullBackOff, NotReady and unreachable Service symptoms methodically.
- Explain resource requests/limits, probes, storage claims and RBAC at a practical level.
