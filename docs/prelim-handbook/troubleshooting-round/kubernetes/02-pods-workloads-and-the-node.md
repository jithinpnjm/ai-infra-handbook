---
id: "tr-k8s-02"
title: "Pods, workloads, pod lifecycle and the kubelet"
sidebar_label: "2. Pods, workloads, kubelet"
sidebar_position: 2
description: "Pod spec, resources and QoS, Deployments, StatefulSets, DaemonSets, Jobs, the life of a pod, probes, eviction, the node runtime, image pull errors and GPU pods."
---

# Pods, workloads, pod lifecycle and the kubelet

A pod is the unit that Kubernetes runs, and most production trouble ends up as a pod that will not start, will not stay up, or will not receive traffic. This chapter covers the pod spec, the controllers that keep pods running, what the kubelet and the container runtime do on each node, and how to read the state of a pod when something breaks. Each part starts with plain definitions, then the theory, then the depth that an interview round asks for.

## 5.7 Pods and workloads: Deployments, StatefulSets, DaemonSets and Jobs

### Basics before you start

In simple words, a pod is the smallest group of containers that Kubernetes runs together. A container is a packaged program with its files, usually started from an image. An image is the saved package that a container starts from. A pod spec is the YAML text that describes a pod: its image, its command, how much CPU and memory it may use, and what should happen when it stops.

Controllers are the objects that keep pods running for you. A Deployment keeps a set of identical pods alive and handles updates. A ReplicaSet is the object a Deployment uses to count its pods. A StatefulSet gives each pod a stable name and its own disk. A DaemonSet puts one pod on every node. A Job runs pods until a task finishes, and a CronJob starts a Job on a schedule.

A few more terms come up in this part.

- **Phase.** The coarse state of a whole pod: Pending, Running, Succeeded, Failed or Unknown.
- **Container state.** The state of one container: Waiting (not started yet, with a reason), Running, or Terminated (stopped, with an exit code).
- **Restart policy.** What the kubelet does when a container exits: `Always`, `OnFailure` or `Never`.
- **Probe.** A check that the kubelet runs against a container. Startup, readiness and liveness probes each ask a different question.
- **Request and limit.** A request is the amount the scheduler reserves for a container. A limit is the most the container may use.
- **QoS class.** Kubernetes labels each pod Guaranteed, Burstable or BestEffort, based on its requests and limits. The label affects eviction.
- **OOMKilled.** The Linux kernel stopped a container because it used more memory than its limit. The exit code is 137.
- **CPU throttling.** A container that uses up its CPU quota waits until the next period starts.
- **Init container.** A container that runs to completion before the main containers start. A native sidecar is a helper container that starts first and keeps running alongside the main containers.
- **Rollout and rollback.** A rollout replaces old pods with new ones. A rollback returns the Deployment to an earlier version of the pod template.
- **Device plugin and runtime class.** The device plugin tells the kubelet that a node has GPUs. A runtime class picks the container runtime setup for a pod, such as the NVIDIA runtime.

A tiny example makes this concrete. A Deployment asks for three copies of a web server. If one node dies, the Deployment sees only two copies running and creates a third on a healthy node. The dead pod is not restored. A new pod takes its place.

### 1. The pod

![Anatomy of a Pod](/img/tr/k8s-02/01-pod-anatomy.jpg)

*Figure 5.7.1. Pod anatomy: init containers, sidecars, app containers, shared network and volumes.*

When a node disappears at 2 a.m., its pods disappear with it. Nothing carries them to a healthy machine. A controller can create replacements, but the original does not come back. Almost every decision about pods is a decision about what happens after that.

A pod is the smallest unit Kubernetes schedules. It holds one or more containers that share a network namespace (one IP, one port space), optionally IPC and PID namespaces, plus volumes and a cgroup parent. Its containers are scheduled together onto one node and talk over `localhost` and shared volumes. Put together what must live and die on the same machine; separate what can live anywhere.

Pods are ephemeral: if a node fails its pods are not rescheduled, and IPs change. Treat pods as cattle, not pets. A well-built training job notices a missing worker and restarts from its last checkpoint. A fragile one treats the loss as failure of the whole run. The difference is whether the job expects a pod to vanish at any moment.

The stable part is the Service. Clients call the Service name, not a pod IP. The Service tracks ready pods, so replacements join and old addresses drop out.

*Kubernetes: Up and Running* gives a test for what goes in a pod: "Will these containers work correctly if they land on different machines?" If not, group them (a web or inference server plus a local Git or model-weight synchronizer sharing an `emptyDir`). If yes, use separate pods connected by a `Service` (WordPress frontend and MySQL). It also warns about units: lowercase `m` is milli (`400m` = 0.4 CPU cores); `Mi` is mebibytes (`400Mi` = 400 mebibytes of RAM).

When a pod starts, the kubelet follows a fixed order. First it creates the **sandbox**, the shared network and volume space that every container in the pod uses. Then the **init containers** run one after another, and each must finish successfully before the next begins. Native sidecars start next and keep running alongside the app. Finally the **app containers** start side by side. When the pod is deleted, a separate termination sequence runs; it is covered later in this chapter.

```yaml
apiVersion: v1
kind: Pod
metadata:
  name: trainer-0
  namespace: team-a
  labels: { app: llm-train, job: run-142 }
  annotations: { example.com/run-id: "142" }
spec:
  restartPolicy: Never                      # Always | OnFailure | Never
  terminationGracePeriodSeconds: 600        # time for SIGTERM handling (checkpoint) before SIGKILL
  serviceAccountName: trainer
  automountServiceAccountToken: false
  priorityClassName: training-normal
  nodeSelector: { nvidia.com/gpu.product: NVIDIA-H100-80GB-HBM3 }
  tolerations:
    - { key: nvidia.com/gpu, operator: Exists, effect: NoSchedule }
  securityContext:                            # pod-level
    runAsNonRoot: true
    runAsUser: 10001
    runAsGroup: 10001
    fsGroup: 10001
    seccompProfile: { type: RuntimeDefault }
  initContainers:
    - name: fetch-config
      image: registry.example.com/tools/fetch:1.2
      args: ["--out", "/work/config.yaml"]
      volumeMounts: [ { name: work, mountPath: /work } ]
  containers:
    - name: trainer
      image: registry.example.com/ml/trainer@sha256:abc123...
      command: ["torchrun"]
      args: ["--nproc_per_node=8", "train.py", "--config", "/work/config.yaml"]
      env:
        - { name: NCCL_DEBUG, value: WARN }
        - name: RANK_NODE
          valueFrom: { fieldRef: { fieldPath: "metadata.annotations['example.com/node-rank']" } }
        - name: HF_TOKEN
          valueFrom: { secretKeyRef: { name: hf, key: token } }
      envFrom:
        - configMapRef: { name: train-env }
      resources:
        requests: { cpu: "64", memory: 800Gi, nvidia.com/gpu: 8, ephemeral-storage: 50Gi }
        limits:   { memory: 800Gi, nvidia.com/gpu: 8, ephemeral-storage: 100Gi }
      securityContext:
        allowPrivilegeEscalation: false
        capabilities: { drop: [ALL] }
        readOnlyRootFilesystem: true
      volumeMounts:
        - { name: work,    mountPath: /work }
        - { name: shm,     mountPath: /dev/shm }
        - { name: data,    mountPath: /data, readOnly: true }
        - { name: ckpt,    mountPath: /ckpt }
        - { name: tmp,     mountPath: /tmp }
      startupProbe:   { exec: { command: ["sh","-c","test -f /tmp/ready"] }, failureThreshold: 120, periodSeconds: 5 }
      lifecycle:
        preStop: { exec: { command: ["sh","-c","kill -USR1 1; sleep 20"] } }    # ask the trainer to checkpoint
  volumes:
    - { name: work, emptyDir: {} }
    - { name: shm,  emptyDir: { medium: Memory, sizeLimit: 64Gi } }
    - { name: tmp,  emptyDir: {} }
    - { name: data, persistentVolumeClaim: { claimName: datasets, readOnly: true } }
    - { name: ckpt, persistentVolumeClaim: { claimName: checkpoints-team-a } }
```

Read the manifest above in groups. Each field is a rule the cluster will enforce, not a wish.

- **When the pod ends:** `restartPolicy` says whether finished containers restart, and `terminationGracePeriodSeconds` gives the app time to handle `SIGTERM` (here, to write a checkpoint) before `SIGKILL`.
- **Identity:** `serviceAccountName` and `automountServiceAccountToken` decide who the pod is to the API, and whether a token is mounted at all.
- **Where it may run:** `nodeSelector` and `tolerations` decide the nodes. Eight GPUs requested on a node with four free leaves the pod `Pending`.
- **Security:** the pod-level `securityContext` applies to every container. `runAsNonRoot` with an image that expects root will not start as intended.
- **Before the main container:** the init container fetches the config the trainer needs.
- **What it needs:** `resources` declares CPU, memory and GPUs, and `volumeMounts` attach shared memory, datasets and checkpoints.
- **Startup and shutdown behaviour:** the `startupProbe` gives the trainer time to become ready, and `preStop` asks it to checkpoint before it is stopped.

### 2. Pod spec anatomy

#### Resources and QoS

Requests and limits do different jobs.

- **`requests`** drive scheduling and set the guaranteed minimum. They map to `cpu.weight` in the cgroup. Memory requests inform eviction and, with MemoryQoS, `memory.min` and `memory.high`.
- **`limits`** are enforced by the kernel through cgroups. A **CPU limit throttles** the container through the CFS quota (`cpu.max`): it waits, but it keeps running. A **memory limit is a hard cap**: going over it means an OOM kill.

Extended resources (`nvidia.com/gpu`, `rdma/hca_shared_devices_a`, `hugepages-2Mi`, `ephemeral-storage`) are counted in whole numbers. For devices, requests must equal limits, so there is no overcommit. GPUs are not shared or fractional unless you use MIG, time-slicing or MPS through the device plugin or the GPU operator.

QoS classes are derived, not set:
- **Guaranteed:** every container has CPU and memory requests equal to limits.
- **Burstable:** some requests or limits set but not Guaranteed.
- **BestEffort:** none set.

QoS decides three things: the cgroup the pod lives in (`kubepods.slice/guaranteed`, `burstable` or `besteffort`), its `oom_score_adj` (-997 for Guaranteed, 1000 for BestEffort, scaled for Burstable), and its eviction order under node pressure. Pods that must not be evicted should be Guaranteed. Guaranteed is also required for the CPU Manager static policy (exclusive cores for integer CPU requests) and for Topology Manager alignment, which gives NUMA-aware GPU placement.

CFS throttling hurts latency-sensitive servers and bursty data loaders. So many teams set CPU requests but no CPU limits on GPU pods (relying on the node being dedicated), or use the static CPU manager. Setting memory limits equal to requests is recommended, to avoid a surprise node-level OOM. Decide which harm you accept: a CPU limit protects other tenants but slows your pod in bursts, and a memory limit protects the node but a limit set too low kills a healthy job at its busiest.

The memory limit covers more than the process itself. It also counts page cache charged to the cgroup, pinned memory, and shared memory at `/dev/shm` (tmpfs pages are charged too). A large DataLoader, NCCL buffers and `/dev/shm` together can trigger OOM kills even when the process looks small. Size `emptyDir.medium: Memory` volumes deliberately, and include them in the limit.

Ephemeral storage requests and limits cover writable layers, logs and disk-backed `emptyDir`; exceeding the limit evicts the pod. A LimitRange sets per-namespace defaults, minimums and maximums. A ResourceQuota caps totals per namespace including `requests.nvidia.com/gpu`. Pod overhead via RuntimeClass and in-place pod resize (stable in recent releases for CPU and memory without restart) exist; check your version.

To see CPU throttling in practice, read `cpu.stat` in the container's cgroup. It has `nr_throttled` and `throttled_usec`, and a counter that climbs during a latency spike is the proof. Requests tell the scheduler what to reserve. Limits tell the kernel when to pause the container. A container can be throttled even on a node with idle CPUs, because the limit is a quota per period, not a share of whatever is free.

#### GPU pods: device requests, device plugin and runtime class

A GPU is not a normal resource. The NVIDIA device plugin runs as a DaemonSet on each GPU node. It registers the `nvidia.com/gpu` extended resource with the kubelet, reports which GPUs are healthy, and hands the chosen GPUs to a container when the kubelet asks. The scheduler then counts GPUs the same way it counts memory, but only whole numbers.

A GPU pod usually needs three things: a GPU request, a way to reach the NVIDIA container runtime, and a toleration if the GPU nodes are tainted.

```yaml
spec:
  runtimeClassName: nvidia                    # RuntimeClass that maps to the NVIDIA runtime handler
  nodeSelector:
    nvidia.com/gpu.product: NVIDIA-H100-80GB-HBM3
  tolerations:
    - { key: nvidia.com/gpu, operator: Exists, effect: NoSchedule }
  containers:
    - name: infer
      image: registry.example.com/ml/infer:2.3
      resources:
        limits:
          nvidia.com/gpu: 1                   # whole GPUs only; requests default to limits
```

`runtimeClassName` names a RuntimeClass object. That object points to a runtime handler that the container runtime knows, such as `nvidia`, which injects the GPU device files and driver libraries into the container. The GPU operator usually creates the RuntimeClass for you. A pod that asks for a missing RuntimeClass stays Pending with an event that names it.

Checks on a GPU node: `kubectl describe node <node>` shows `nvidia.com/gpu` under Capacity and Allocatable. If Allocatable is 0, the device plugin is not registered or the GPUs are unhealthy. Inside the container, `nvidia-smi` should list only the GPUs that were allocated. If the container sees no GPU, check the device plugin logs and the runtime class before you blame the image.

### 3. Workload controllers: choosing

![Deployment rolling update](/img/tr/k8s-02/04-rolling-update.jpg)

*Figure 5.7.2. Deployment rolling update: old and new ReplicaSets, maxSurge, maxUnavailable, readiness gating and rollback.*

![Workload controllers](/img/tr/k8s-02/03-controllers.jpg)

*Figure 5.7.3. Which workload controller to choose.*

#### Deployments: the usual choice for stateless services

A Deployment manages one ReplicaSet per pod-template revision. It keeps `spec.replicas` pods available, replaces them on failure, and runs the rollout strategy when the template changes. The two strategy settings are `maxSurge` (how many extra pods may exist during an update) and `maxUnavailable` (how many may be missing). Setting both to 0 blocks any rollout, and setting `maxUnavailable: 0` with no spare capacity can leave a rollout waiting forever.

#### Controlling Deployment rollouts: `change-cause`, `pause`, `resume`, `history`, `undo --to-revision`

During a rollout the Deployment controller scales up the new ReplicaSet and scales down old ones, keeping up to `spec.revisionHistoryLimit` (default `10`) old ReplicaSets at `0` so you can roll back. Record the reason with the `kubernetes.io/change-cause` annotation inside `spec.template.metadata.annotations` (on the Pod template, not the top-level Deployment metadata; any `spec.template` change triggers a new rollout).

A rollout works in small steps: scale the new ReplicaSet up a little, wait until its pods are ready, scale the old one down by the same amount, and repeat. Each revision is a snapshot of the pod template, so the rollout history is simply the list of those snapshots.

```yaml
spec:
  template:
    metadata:
      annotations:
        kubernetes.io/change-cause: "Update to green kuard"
```

```bash
kubectl rollout status deployments kuard
kubectl rollout pause deployments kuard                    # halt a rollout mid-flight to investigate anomalies
kubectl rollout resume deployments kuard                   # continue a paused rollout
kubectl rollout history deployment kuard                   # list REVISION and CHANGE-CAUSE columns
kubectl rollout history deployment kuard --revision=2      # inspect the Pod template of revision 2
kubectl rollout undo deployments kuard                     # roll back to the previous revision (same as --to-revision=0)
kubectl rollout undo deployments kuard --to-revision=3     # roll back to a specific revision (renumbered as the newest revision)
```

An undo only changes the desired replica counts of the ReplicaSets:

```bash
$ kubectl get replicasets -o wide
NAME DESIRED CURRENT READY ... IMAGE(S) ...
kuard-1128242161 0 0 0 ... gcr.io/kuar-demo/ ...
kuard-1570155864 0 0 0 ... gcr.io/kuar-demo/ ...
kuard-2738859366 3 3 3 ... gcr.io/kuar-demo/ ...
```

`kubectl rollout undo` changes cluster state directly, so source control no longer matches what runs. In GitOps, revert the manifest in Git and apply it. Otherwise a Friday undo that stops an error spike is undone on Monday when a teammate applies the manifests, which still describe the broken version.

A rollout that will not finish is usually one of three things: the new pods cannot be scheduled (`kubectl describe` shows `Insufficient` events), the new pods fail their readiness probe, or the new pods crash. `kubectl rollout status` waits and then reports the timeout. Check the new ReplicaSet first, because the old pods are still serving.

### 4. Operating pods

![Pod failure states](/img/tr/k8s-02/02-failure-states.jpg)

*Figure 5.7.4. Common pod failure states and the first check for each.*

Ask the pod in order: what state is it in, what did the cluster do to it and when, what did the app say before it stopped? The early commands are cheapest.

#### Reading state

```bash
kubectl get pod trainer-0 -o wide
kubectl describe pod trainer-0                    # events: Scheduled, Pulling, Created, Started, FailedScheduling, Unhealthy, OOMKilled
kubectl get pod trainer-0 -o jsonpath='{.status.containerStatuses[0].lastState}' | jq
kubectl get pod trainer-0 -o jsonpath='{.status.qosClass}{"\n"}'
kubectl logs trainer-0 -c trainer --previous --timestamps --tail=200
kubectl logs -f job/embed-corpus-142 --all-containers --max-log-requests=20
kubectl exec -it trainer-0 -c trainer -- bash
kubectl attach -it trainer-0 -c trainer                                       # attach to PID 1 stdin/stdout when no shell exists in the container
kubectl apply view-last-applied -f pod.yaml                                   # inspect (or edit-/set-last-applied) the last-applied-configuration annotation
kubectl config set-context my-context --namespace=team-a && kubectl config use-context my-context
source <(kubectl completion bash)                                             # enable bash tab completion for kubectl
kubectl debug -it trainer-0 --image=nicolaka/netshoot --target=trainer      # ephemeral container sharing the process namespace
kubectl debug node/gpu-node-1 -it --image=ubuntu                              # privileged node debug pod (chroot /host)
kubectl top pod trainer-0 --containers
kubectl get events --field-selector involvedObject.name=trainer-0 --sort-by=.lastTimestamp
```

For a pod that will not start: `kubectl get pod` status column, then `kubectl describe pod` events read from the bottom up (newest first), then previous logs if a container started and failed. Events usually name the problem.

#### Logs, exec and copying files

`kubectl logs kuard` downloads current logs; `-f` streams; `--previous` reads the prior container instance (useful for startup crash loops). For production use log aggregation (Fluentd with Elasticsearch, or a cloud logging service) for retention, search and cross-Pod views.

`kubectl exec kuard -- date` runs a command in the container; `-it` gives a shell (`kubectl exec -it kuard -- ash`). Copying files in is an anti-pattern (containers should be immutable), but it can stop an outage faster than an image build; if you do, build and roll out the image right away or the change is lost at the next rollout.

#### Probes at a glance

![Liveness, readiness and startup probes](/img/tr/k8s-02/07-probes.jpg)

*Figure 5.7.5. What each probe does, probe types, timing fields and the two classic failure patterns.*

| Probe | Question it answers | What a failure does |
|---|---|---|
| `startupProbe` | Has the app finished starting? | Until it passes, the other probes are off. If it keeps failing past `failureThreshold`, the container is killed and restarted |
| `readinessProbe` | Can the app serve traffic now? | Pod is marked not Ready and leaves Service endpoints. The container is not restarted |
| `livenessProbe` | Is the app stuck? | Container is killed and restarted under the restart policy |

A probe can be `exec`, `httpGet`, `tcpSocket` or `grpc`. The fields that matter are `initialDelaySeconds`, `periodSeconds`, `timeoutSeconds`, `failureThreshold` and `successThreshold`. Timing settings, and the CPU throttling trap that makes many probes fail for healthy pods, are explained with the node internals.

| Symptom | Likely cause | Fix |
|---|---|---|
| Pending, `0/10 nodes are available: Insufficient nvidia.com/gpu` | No free GPUs / taints / quota | `describe` shows predicate counts; add capacity, tolerations, queue |
| Pending, `node(s) had untolerated taint` | Missing toleration | Add toleration |
| `ImagePullBackOff` | Wrong name/tag, auth, rate limit, registry down | Events, `crictl pull` on node, imagePullSecrets |
| `CreateContainerConfigError` | Missing ConfigMap/Secret key | `describe` |
| `CrashLoopBackOff` | App crash, bad args, missing dependency | `logs --previous`, exit code |
| `OOMKilled` (exit 137) | Memory limit hit | Increase memory limit, reduce dataloader workers/shm, find leaks |
| Evicted | Node pressure (memory/disk) or ephemeral storage limit | `describe`, node conditions, QoS |
| Stuck `Terminating` | Finalizers, unresponsive kubelet, process ignoring SIGTERM, volume detach | `describe`, kubelet logs |
| Running but not Ready | Readiness failing | Probe config, app logs |
| `ContainerCannotRun` / `exec format error` | Wrong arch/entrypoint | Image platform (architecture mismatch) |

### 5. Common mistakes

Each shortcut moves a cost from today to a later day.

- **Resources:** important pods with no requests become BestEffort (first sacrificed under pressure); memory limits far above requests (the scheduler packs by requests, then limits come due at once); forgetting `/dev/shm` in memory sizing; assuming CPU limits are harmless for latency-sensitive services.
- **Probes and images:** a liveness probe on a slow model server with no startup probe (restart loop); `latest` tags, `hostPath` for convenience, `privileged` to "make GPUs work".
- **Shutdown and workload choice:** shell-form entrypoints that ignore SIGTERM. A grace period too short for a checkpoint; Deployments for training that should be Jobs or JobSet; plain Jobs for gang workloads.
- **Maintenance:** a StatefulSet PDB or update strategy blocking maintenance; accidentally deleted PVCs. A PDB forbidding all disruption blocking drains; DaemonSets without tolerations for tainted GPU nodes.
- **Secrets:** secrets in env vars printed in logs; service account tokens auto-mounted into pods that do not need them. A pull secret created in the wrong namespace.

### How it fails

In simple words, these are the pod and workload failures seen most often. Each item gives the symptom, the cause and the first thing to check.

1. **A pod stays Pending with no node.** The scheduler cannot place it: not enough free GPUs or memory, a taint without a toleration, or a quota. Read the `FailedScheduling` event, which counts the nodes that failed each check. Then decide whether to add capacity, add a toleration or pick another pool.
2. **A pod is Pending after a node is chosen, in `ContainerCreating`.** The node was chosen, but an image pull, a volume mount or the network setup has not finished. Read the events for `Pulling`, `FailedMount` or `FailedCreatePodSandBox`.
3. **`ErrImagePull` or `ImagePullBackOff`.** The name or tag is wrong, the registry needs credentials that are missing or in the wrong namespace, or the node cannot reach the registry. Read the error text in the events and test with `crictl pull` on the node.
4. **`CrashLoopBackOff` with a clean start.** The app starts, exits, and the kubelet waits longer each time. Read `logs --previous` and the exit code. Exit 1 usually means an app error or a missing setting; exit 137 means the kernel killed it.
5. **`OOMKilled` with a limit that looks fine.** The container's real peak, including `/dev/shm`, page cache and pinned memory, is above the limit. Compare `describe` with `kubectl top pod --containers` and the memory events on the node.
6. **A slow model server restarts in a loop.** The liveness probe fires before the model loads. Add a startup probe with enough time (`failureThreshold` times `periodSeconds`) and keep liveness cheap.
7. **A pod is Running but 0/1 Ready, and gets no traffic.** The readiness probe fails. Check the probe path, port and response code. The container is not restarted, so the logs show the real state.
8. **A rollout hangs with old and new pods both running.** The new pods cannot be scheduled, because `maxSurge` needs room that the pool does not have. Check the new ReplicaSet's events. Use `maxSurge: 0` with `maxUnavailable: 1` when the pool has no spare capacity.
9. **A rollback comes back after a teammate applies the manifests.** `kubectl rollout undo` changed the cluster, not the Git repository. Revert the manifest in Git and apply it.
10. **A pod takes exactly 30 seconds to stop.** PID 1 is a shell or a process with no SIGTERM handler, so the signal is ignored until the kubelet sends SIGKILL. Use exec form for the entrypoint and handle SIGTERM in the app.
11. **A Job never reaches Complete.** A sidecar container is still running. Use a native sidecar (an init container with `restartPolicy: Always`), or make the sidecar exit when the main work ends.
12. **A distributed training Job idles with some pods Pending.** A plain Job started the pods that fit, and they wait at the rendezvous barrier. Use gang admission (JobSet, PyTorchJob with Kueue or Volcano).

### Checkpoint questions (8)

<details>
<summary>1. What is the difference between `400m` and `400Mi` (or `400M`) in a Pod's `resources` block?</summary>

Case matters. Lowercase `m` is milli-units: `cpu: 400m` is 0.4 cores (and `memory: 400m` by accident is 0.4 bytes). `Mi` is mebibytes (400 × 2^20 bytes); `M` is megabytes (400 × 10^6). Use `m` for fractional CPUs (`500m`) and `Mi`/`Gi` for memory (`64Gi`).
</details>

<details>
<summary>2. How are the three QoS classes derived, and how do they set `oom_score_adj`?</summary>

The API server computes the class from container `resources`; you never set it.

1. **`Guaranteed` (`-997`):** every container sets CPU and memory requests and limits, equal. Protected from eviction unless system daemons exceed their reservation; required for exclusive cores with the static CPU Manager.
2. **`Burstable` (`2..999`, scaled by the percentage of node RAM requested):** at least one request or limit set, but not Guaranteed.
3. **`BestEffort` (`1000`):** nothing set. First to be killed by the OOM killer or kubelet eviction.
</details>

<details>
<summary>3. Walk through what happens on `kubectl delete pod`, and why `preStop: sleep 10` prevents dropped HTTP/gRPC requests.</summary>

Two paths run at once.

1. **Control plane to nodes:** the API server sets `deletionTimestamp` (`Terminating`). The EndpointSlice controller removes the Pod IP; kube-proxy and Ingress/Envoy proxies update their iptables, IPVS or upstream tables. In a large cluster this takes 1-5 s.
2. **On the node:** the kubelet runs `lifecycle.preStop` at once, then sends `SIGTERM` to PID 1 of each container and waits up to `terminationGracePeriodSeconds` before `SIGKILL`.

With no `preStop` delay and a server that closes its socket on `SIGTERM`, path 2 can finish before path 1 updates the proxies, so new requests hit a closed socket (`502` or connection reset). `sleep 10` keeps the server accepting while removal spreads; then `SIGTERM` drains in-flight requests cleanly.
</details>

<details>
<summary>4. How do `startupProbe`, `readinessProbe` and `livenessProbe` work together for an LLM server that takes 15 minutes to load 140 GB of weights?</summary>

1. **`startupProbe` (`periodSeconds: 10, failureThreshold: 180`, up to 30 minutes):** runs first and disables liveness and readiness until it succeeds once, so the server can load weights and capture CUDA graphs without being killed mid-load.
2. **`readinessProbe` (`periodSeconds: 5`):** runs continuously afterward; on failure (temporary overload) the Pod IP leaves the EndpointSlices without a restart.
3. **`livenessProbe` (`periodSeconds: 20, failureThreshold: 6`):** restarts the container only if the process is truly deadlocked for 2 full minutes after startup.
</details>

<details>
<summary>5. Why does a GPU Deployment with `rollingUpdate: { maxSurge: 1, maxUnavailable: 0 }` hang when all GPUs in the pool are in use?</summary>

`maxUnavailable: 0` forbids terminating any Pod until a replacement is Ready, and `maxSurge: 1` schedules one extra Pod first. With 12 GPUs used by 3 replicas at 4 GPUs each, the surge Pod needs 4 more and stays `Pending` (`Insufficient nvidia.com/gpu`). On a fixed-capacity pool with no spare GPUs, use `maxSurge: 0, maxUnavailable: 1` so one old replica terminates first and frees 4 GPUs.
</details>

<details>
<summary>6. Where does the `kubernetes.io/change-cause` annotation go, and what `kubectl rollout` commands inspect, pause, resume or undo?</summary>

In `metadata.annotations`, or `spec.template.metadata.annotations` when updating the template.

- `kubectl rollout status deployments kuard`: watch until complete.
- `kubectl rollout pause|resume deployments kuard`: freeze mid-flight (for example a canary inspection) and continue.
- `kubectl rollout history deployment kuard [--revision=2]`: list revisions or show a revision's Pod template.
- `kubectl rollout undo deployments kuard [--to-revision=3]`: roll back to the previous or a specific revision.
</details>

<details>
<summary>7. How does a `PodDisruptionBudget` work, and why does `minAvailable: 3` on a 3-replica Deployment break maintenance?</summary>

A PDB governs voluntary disruptions through the Eviction API (`kubectl drain`, cluster autoscaler scale-down, node upgrades), not hardware crashes or OOM kills. With `replicas: 3` and `minAvailable: 3` (or `maxUnavailable: 0`), `DisruptionsAllowed` is `0`, so draining any node hosting one of those Pods is blocked (`Cannot evict pod as it would violate the pod's disruption budget`). Keep `minAvailable` below `replicas`, or `maxUnavailable` at 1 or more.
</details>

<details>
<summary>8. How do you debug a distroless container with no shell, and a node when SSH is disabled?</summary>

- **Distroless Pod:** `kubectl debug -it trainer-0 --image=nicolaka/netshoot --target=trainer` adds an ephemeral container (in `spec.ephemeralContainers`) sharing the `trainer` container's network, IPC and PID namespaces, so `ps aux`, `ss -tulpn` and `/proc/1/root/...` inspect the live process.
- **Node:** `kubectl debug node/gpu-node-01 -it --image=ubuntu` starts a privileged debug Pod with the host root at `/host`; then `chroot /host`.
</details>

## 5.8 The life of a pod end to end, including what the kernel does

### Basics before you start

In simple words, this part follows one pod from the moment you apply it to the moment its process runs. Several components pass the pod to each other, and each one can be the place where it gets stuck.

- **API server.** The front door of the cluster. Every change goes through it, and the result is saved in etcd, the cluster's database.
- **Scheduler.** Picks a node for each pod that has no node yet.
- **Kubelet.** The agent on each node. It starts, watches and stops the pods assigned to its node.
- **Container runtime.** The software that runs containers on the node. containerd is the common one. CRI (the Container Runtime Interface) is the standard that lets the kubelet talk to it.
- **crictl.** A command-line tool that talks to the runtime directly. You use it on a node when the API view is not enough.
- **Sandbox and pause container.** The sandbox is the network and IPC space that a pod's containers share. The pause container exists only to hold that space open.
- **CNI (Container Network Interface).** The plugin system that gives a pod its network interface and IP address.
- **Volume and PVC.** A volume is a storage area mounted into a pod. A PVC (PersistentVolumeClaim) asks for durable storage that outlives the pod.
- **cgroup and namespace.** Linux features. A cgroup limits how much CPU, memory and how many processes a group may use. A namespace gives processes their own view of network, mounts or process IDs.
- **Eviction.** The kubelet stopping pods on a node under pressure, such as low memory or disk.

A tiny example: you run `kubectl apply -f pod.yaml`. The API server saves the pod as Pending with no node. The scheduler writes a node name into it. The kubelet on that node creates the sandbox, pulls the image and starts the container. Each step can fail, and each failure leaves a trace in the pod events.

### 1. Timeline overview

![Life of a pod](/img/tr/k8s-02/05-pod-life.jpg)

*Figure 5.8.1. The life of a pod, with failure and debug command per stage.*

When a pod stalls, the first question is which hand-off failed. Each arrow in the diagram is one hand-off, so a stalled pod is stuck at exactly one of them. Solid arrows are requests, where the sender often waits for an answer. Dashed lines are notifications and watches flowing back. When you debug, look for the component that is waiting on something it does not control, such as a registry or a storage backend. That is usually where the time goes.

Warm node with a cached image: API and scheduling take tens of milliseconds, sandbox and CNI 100-500 ms, container start under 1 s. Cold node with a 20 GB image: pull and unpack take minutes. A cloud PVC attach takes 5-60 s; loading the model into GPU memory takes minutes. A job starting on fifty cold nodes asks the registry for fifty large downloads at once and waits for the slowest, so a new image's first run is slow and the second is much faster.

Before tuning, write the timeline: creation time at the top, ready time at the bottom, fill each interval. The longest bar is the phase to attack. Many teams tune the image pull when the scheduler actually waited on a quota check.

### 2. Running state

The kubelet reports and decides. The kernel enforces. A container over its memory limit is handled by the kernel at once; node-wide memory shortage is handled by kubelet eviction.

- The node Lease is renewed every 10 s; node status is posted every 5 minutes or sooner on change; pod status is updated on change, in batches.
- cAdvisor (inside the kubelet) scrapes cgroup stats for `kubectl top` and metrics-server. The same numbers are served at `/stats/summary`.
- The runtime writes container stdout/stderr to `/var/log/pods/<ns>_<name>_<uid>/<container>/<restart>.log` in CRI format (`timestamp stream tag message`). The kubelet rotates with `containerLogMaxSize` and `containerLogMaxFiles`. `kubectl logs` goes API server to kubelet, which reads the file.
- **Memory:** a container breaking its memory cgroup limit gets processes killed by the kernel OOM killer (with `memory.oom.group`, the whole group). The kubelet sees `OOMKilled`. Node-wide pressure triggers kubelet eviction when a threshold is crossed (`memory.available<100Mi` hard; soft thresholds have a grace period); pods are ranked by QoS and usage over requests, and OOM score adjustments make BestEffort and over-request Burstable processes the preferred victims.
- Other kernel effects: CPU throttling in `cpu.stat` (`nr_throttled`). The memory cgroup charges page cache and tmpfs; `pids.max` limits fork bombs (set via `podPidsLimit`); node `fs.inotify` and fd limits; `conntrack` table size; NUMA locality; hugepages; IRQ and CPU isolation for latency-critical pods.

When a container exits and `restartPolicy` allows, the kubelet restarts it in the same sandbox (same network namespace and IP) with backoff. If the sandbox itself dies (pause killed, runtime restart) the kubelet recreates sandbox and containers, and the pod may get a new IP.

### 3. Termination

Think of a dinner party ending: new invitations stop, guests finish the last course (the grace period), then staff clear up. A stall at any stage holds up everything after it.

1. The deletion request sets `deletionTimestamp` and `deletionGracePeriodSeconds` (default 30 s, or `terminationGracePeriodSeconds`). The pod becomes `Terminating` (a status, not a phase).
2. In parallel, the EndpointSlice controller removes the pod from Service endpoints and kube-proxy or the CNI on every node eventually drops the rules. This is the race: connections can still arrive for a few seconds. Meanwhile the kubelet starts killing containers.
3. The kubelet runs `preStop` hooks (counted against the grace period), sends `SIGTERM` to each container's PID 1, waits, then `SIGKILL`. PID 1 in a PID namespace ignores signals with no handler, so an app that does not handle SIGTERM waits for SIGKILL: the "pod takes 30 s to die" symptom.
4. The runtime stops containers and tears down the sandbox. CNI DEL releases the IP, deletes the veth and routes and removes policy. The kubelet unmounts volumes with CSI `NodeUnpublishVolume`, then `NodeUnstage` and detach once unused, deletes the pod cgroup and directories, releases device-plugin allocations and CPU-manager reservations.
5. The kubelet reports final status and sends DELETE with grace 0, removing the Pod from etcd. Owners see it and create replacements.

Reasons a pod sticks in `Terminating`: unresponsive or partitioned kubelet (stays until the node returns or is deleted). A finalizer (rare); processes in `D` state on a hung NFS or CSI mount. A volume failing to unmount (`Device or resource busy`). A hung runtime shim; failed CNI DEL. A `preStop` hook running past the grace period. It is a line of dominoes: find the first one still standing. Do not use `--force --grace-period=0` on StatefulSet pods or RWO-volume pods unless certain the node cannot still run them (split brain, data corruption).

Who pulled the trigger: API-initiated eviction (Eviction subresource, respects PodDisruptionBudgets; drain and the autoscaler use it); node-pressure eviction (kubelet-initiated, ignores PDBs); preemption (scheduler deletes lower-priority pods for a higher-priority one); plain deletion. All end in graceful termination, so the recorded reason matters when investigating. Training jobs should treat SIGTERM as "checkpoint now", with a grace period set from a measured checkpoint time plus margin, not a guess.

### 4. Debugging by lifecycle stage

Place the symptom on a stage, then run the first commands in that row.

| Stage | Symptom | First commands |
|---|---|---|
| Admission | `forbidden`, `exceeded quota`, webhook denied | API error text, `kubectl describe resourcequota`, webhook logs |
| Scheduling | Pending, no node | `kubectl describe pod` events, `kubectl get nodes -o wide`, taints, quota/queue (Kueue Workload) |
| Kubelet admit | `OutOf*`, `NodeAffinity`, `TopologyAffinityError`, `UnexpectedAdmissionError` | `describe pod`, kubelet logs; device plugin health |
| Volumes | `ContainerCreating`, `FailedMount`, `FailedAttachVolume`, `Multi-Attach error` | events, `kubectl get volumeattachment`, CSI logs, cloud console |
| Sandbox/CNI | `FailedCreatePodSandBox` | CNI logs, `/etc/cni/net.d`, IPAM exhaustion, `crictl pods` |
| Image | `ErrImagePull`, `ImagePullBackOff` | events, `crictl pull`, credentials, rate limits, DNS |
| Create/start | `CreateContainerError`, `RunContainerError`, `StartError`, OCI runtime errors | `describe`, `journalctl -u containerd`, runc error text (bad mounts, cgroups, seccomp) |
| Run | `CrashLoopBackOff`, `OOMKilled`, `Error` | `logs --previous`, exit codes, node `dmesg` |
| Readiness | Running but `0/1` | probe events, app logs, port/path |
| Termination | `Terminating` forever | kubelet logs, `lsof`/`fuser` on mounts, process state, `crictl ps -a`, node health |

If the container never started, go to the stage named in its events before reading application logs.

### 5. Common mistakes

Each maps to a stage above.

- Assuming `Pending` always means scheduling (it also covers image pulls, volume mounts, init containers); checking only `kubectl logs` when the container never started instead of events and kubelet/runtime logs.
- Confusing readiness with liveness (killing slow-starting pods); forgetting the endpoint-removal race; ignoring SIGTERM or grace periods too short for checkpoints.
- Force-deleting pods with attached RWO volumes or StatefulSet pods.
- Forgetting tmpfs, `/dev/shm` and page cache in memory limits.
- Overlooking CNI IPAM exhaustion and conntrack limits at scale.
- Treating GPU allocation as magic: when a container cannot see its GPU, check device plugin health, runtime configuration and cgroup device filters.
- Serial image pulls and CSI attaches at scale without pre-staging. A rollout multiplies every delay: a hundred pods waiting at once can saturate the registry and storage, so pre-staging belongs in the rollout plan.

### How it fails

In simple words, these are the pod start-up and shutdown failures seen most often. Each item names the stage, the symptom and the first check.

1. **The API rejects the pod at apply time.** Admission stopped it: a quota, a PodSecurity rule or a webhook. Read the error text from `kubectl apply`, then `describe resourcequota` or the webhook logs.
2. **The pod is Pending with `0/N nodes are available`.** The scheduler counted the reasons per node. Read the counts. Most often it is GPUs, a taint, or a queue.
3. **The pod is scheduled, then fails at once with `OutOfnvidia.com/gpu` or `TopologyAffinityError`.** The kubelet rejected it at node admission, because the node's actual device layout did not fit. Check the device plugin health and the Topology Manager policy on that node.
4. **The pod stays `ContainerCreating` with `FailedMount` or `FailedAttachVolume`.** The volume is not attached or mounted yet. Check the VolumeAttachment, the CSI node logs and the cloud disk state.
5. **The pod has `FailedCreatePodSandBox`.** The CNI plugin failed. Check the CNI config directory, the plugin binary, the IP pool and the CNI agent on that node.
6. **A small pod waits for many minutes on a node.** A large image is being pulled first, and `serializeImagePulls` is on. Check the image pull events and the pull duration.
7. **The pod stays Terminating for many minutes.** A hung mount, a `D`-state process or an unreachable kubelet is holding it. Check the kubelet logs and the process state on the node before any force delete.
8. **Requests fail with 502 or resets during a rolling update.** The pod stopped accepting before the endpoint removal reached the proxies. Add a short `preStop` sleep and handle SIGTERM by draining.
9. **A StatefulSet pod is force-deleted and two copies appear.** The old pod's node was still running it. Confirm the node is down before any force delete, or the data can be corrupted.
10. **A pod gets a new IP after a crash.** The sandbox was killed or recreated, so the network namespace changed. A container restart alone keeps the IP. Check whether the pause container died.

### Checkpoint questions (8)

<details>
<summary>1. Why can a Pod stay in `Pending` even after `kube-scheduler` has bound it (`PodScheduled=True`)?</summary>

`phase: Pending` lasts until every init container has finished and every app container has been created with at least one running. A scheduled Pod can still be waiting for CSI attachment or mounts, CNI sandbox creation, a 25 GB image pull (`Pulling`) or a long `initContainers` step. The container state reads `Waiting: ContainerCreating` or `Init:0/1`.
</details>

<details>
<summary>2. What causes a Pod that passed `kube-scheduler` to fail immediately on the node with `TopologyAffinityError`?</summary>

The scheduler checks node-level sums (allocatable CPUs, memory, total `nvidia.com/gpu`) but not per-NUMA allocation state. With the Topology Manager on `restricted` or `single-numa-node`, the kubelet checks at node admission that the requested GPUs, RDMA NICs and exclusive CPUs can come from one NUMA node. If fragmentation from existing pods makes that impossible, it rejects the Pod with `TopologyAffinityError`.
</details>

<details>
<summary>3. How does the kubelet allocate specific GPUs to a Pod, and what two kernel mechanisms stop a container with 2 GPUs from accessing the other 6?</summary>

1. During `syncPod` the Device Manager calls `Allocate` on the NVIDIA device plugin's socket (`/var/lib/kubelet/device-plugins/nvidia-gpu.sock`), which returns the UUIDs or CDI IDs of 2 free GPUs.
2. When containerd and the NVIDIA runtime or CDI create the container:
   - **Mount namespace:** only `/dev/nvidia0`, `/dev/nvidia1`, `/dev/nvidiactl` and `/dev/nvidia-uvm` exist under `/proc/$PID/root/dev/`; `/dev/nvidia2..7` do not.
   - **cgroup v2 eBPF device controller:** a program on the container's cgroup rejects `open()` on the device numbers for GPUs `2..7`, even if a process calls `mknod`.
</details>

> **dcgm-exporter 4.9.0 version note.** dcgm-exporter 4.9.0 (2026-11-06) renamed many default metrics and changed some units. For example `DCGM_FI_DEV_GPU_UTIL` (percent) became `DCGM_FI_DEV_GPU_UTIL_RATIO` (0 to 1), and `DCGM_FI_DEV_FB_USED` (MiB) became `DCGM_FI_DEV_FB_USED_BYTES`. The metric names in this chapter are the 4.8.x names. On a 4.9.0 exporter, use that release's full metric mapping, and change thresholds together with the unit.

<details>
<summary>4. Why does pulling one 25 GB image block all other image pulls on the same node, and what setting controls it?</summary>

`KubeletConfiguration.serializeImagePulls` defaults to `true`, so only one `PullImage` call runs at a time per node. While a 25 GB PyTorch image pulls for 3 minutes, even a tiny `busybox` or monitoring pod waits in `PodInitializing` or `ContainerCreating`. On fast NVMe nodes set `serializeImagePulls: false` and `maxParallelImagePulls: 4` (3-5 concurrent pulls).
</details>

<details>
<summary>5. What is the difference between a kernel cgroup OOM kill (`OOMKilled`, 137) and a kubelet node-pressure eviction (`Evicted`)?</summary>

- **Kernel OOM kill:** synchronous in the kernel when `memory.current` reaches the container's `memory.max` (from `limits.memory`), or when the host runs out of physical memory. `SIGKILL` (137). The kubelet restarts the container in place if `restartPolicy` allows.
- **Node-pressure eviction:** started in user space by the kubelet's eviction manager when node-wide memory or disk drops below `evictionHard` (`memory.available < 100Mi`, `nodefs.available < 10%`). Order: `BestEffort`, then `Burstable` over requests, then `Guaranteed`. The whole Pod fails with `Reason: Evicted` and the owning controller reschedules it on a healthier node.
</details>

<details>
<summary>6. Why does a container with a shell-script entrypoint or a bare process with no `SIGTERM` handler always take exactly 30 seconds to terminate?</summary>

PID 1 in a PID namespace gets special treatment: the kernel ignores signals such as `SIGTERM` or `SIGINT` sent to it unless it registered a handler. With `/bin/sh` or a handler-less process as PID 1, nothing happens for the whole `terminationGracePeriodSeconds` (default 30 s); at T+30 s the kubelet sends `SIGKILL`, which is never ignored.
</details>

<details>
<summary>7. Why can a Pod stay `Terminating` even AFTER the kubelet has sent `SIGKILL`?</summary>

A process in uninterruptible I/O sleep (`TASK_UNINTERRUPTIBLE`, `D` state in `ps`) cannot handle any signal including `SIGKILL`. Typical cause: a hung NFS, Lustre or Ceph mount whose server is unreachable. The process cannot exit until the I/O call returns or times out, so `runc` cannot destroy the cgroup and CSI cannot unmount the busy volume (`EBUSY`). The Pod stays `Terminating` until the storage recovers or the node is rebooted.
</details>

<details>
<summary>8. How do you find the host-side `veth` for a Pod's `eth0`?</summary>

1. Get the container PID: `PID=$(crictl inspect $CTR | jq -r '.info.pid')`.
2. In its network namespace read the peer index: `nsenter -t $PID -n ip link show eth0` gives `2: eth0@if47: <BROADCAST,MULTICAST,UP,LOWER_UP> ...`.
3. On the host: `ip link | grep '^47:'` gives `47: cali8a9b1c2d@if2` (or a `veth...`/`lxc...` name). Then `tcpdump -i cali8a9b1c2d -nn` captures only that Pod's traffic.
</details>

## 5.9 The kubelet and the node: CRI, cgroups, QoS classes, probes and eviction

### Basics before you start

In simple words, the kubelet is the agent on each worker node. It runs the pods assigned to its node, reports the node's health to the control plane, and enforces limits on the node. The Linux features it uses are the same ones you saw in the previous part.

- **Capacity and allocatable.** Capacity is what the node has. Allocatable is what is left for pods after the node reserves some for itself. The scheduler places pods using allocatable.
- **Reserved resources.** CPU and memory set aside for the kubelet, the container runtime and the operating system, so pods cannot starve them.
- **Node conditions.** Flags on a node's status, such as `Ready`, `MemoryPressure`, `DiskPressure`, `PIDPressure` and `NetworkUnavailable`. A node that is not Ready stops receiving new pods.
- **cgroup v2.** The Linux control-group tree. Each pod and container gets a folder with files such as `memory.max` and `cpu.max`.
- **OOM score.** A number the kernel uses to choose which process to kill first when memory runs out. The QoS class sets the starting value.
- **Probe handlers.** `exec` runs a command in the container. `httpGet` asks a URL for a 2xx or 3xx answer. `tcpSocket` checks that a port accepts a connection. `grpc` calls the gRPC health check.
- **Eviction threshold.** A line such as 100 MiB of free memory. Below it, the kubelet starts stopping pods on the node.
- **Lease.** A small heartbeat object that the kubelet updates every few seconds. The control plane uses it to know that a node is alive.
- **crictl and journal logs.** `crictl` lists containers on the node through the runtime. `journalctl -u kubelet` reads the kubelet's system log.

A tiny example: a node has 64 GiB of RAM, and the reservations leave 56 GiB allocatable for pods. A new pod that asks for 60 GiB stays Pending, even though the machine has free memory, because the scheduler works from allocatable.

### 1. Node-pressure eviction

![Requests, limits, QoS and eviction](/img/tr/k8s-02/06-requests-qos-eviction.jpg)

*Figure 5.9.1. Requests versus limits, the three QoS classes, CPU throttling versus OOM kill, and eviction order.*

The eviction manager reads node signals from cAdvisor and the cgroup stats on the housekeeping cycle (about every 10 s) and compares them with thresholds. Be careful with `evictionPressureTransitionPeriod` (5 min by default). It is not a sampling interval. It is how long the node waits after a signal recovers before it clears the pressure condition, so the node does not flap in and out of pressure. A slow climb in memory gives the manager many samples to see the trend, and soft thresholds let it act before the situation is urgent. That is why there are two lines, soft and hard.

| Signal | Meaning |
|---|---|
| `memory.available` | `capacity − working set` on the node (excluding reclaimable page cache accounted into inactive file) |
| `nodefs.available`, `nodefs.inodesFree` | Root filesystem (kubelet dir, logs, emptyDir) free space/inodes |
| `imagefs.available`, `imagefs.inodesFree` | Container image/writable layer filesystem (if separate) |
| `containerfs.*` | Newer split for container writable layers |
| `pid.available` | PIDs left |

**Hard thresholds** evict immediately, with no grace period. **Soft thresholds** need the condition to persist for `evictionSoftGracePeriod`, and the pod then uses its own grace period, capped by `evictionMaxPodGracePeriod`. Before evicting, the kubelet tries to reclaim space (on low disk it garbage-collects dead containers and unused images). It sets the `MemoryPressure`, `DiskPressure` and `PIDPressure` conditions, and taints such as `node.kubernetes.io/memory-pressure:NoSchedule` keep new pods off the node.

The order of victims depends on the signal. For **memory**, pods whose usage exceeds their requests go first (BestEffort counts as a request of 0), then lower priority, then the pod furthest over its request. For **disk pressure**, ephemeral storage usage over request goes first, then priority. Guaranteed pods go last, and only if system daemons are the problem. Evicted pods end `Failed` with reason `Evicted`, and their controllers recreate them elsewhere. Pods with `system-node-critical` or `system-cluster-critical` priority, and static pods, are protected. The logic is simple: a pod over its request is using memory it never reserved, so it gives it back first.

Three kill mechanisms:
1. **Kernel OOM killer:** acts inside a cgroup when a container exceeds its limit, or when the node runs out faster than the kubelet reacts. The container restarts per policy; reason `OOMKilled`.
2. **Kubelet eviction:** graceful, pod-level, under node pressure; ignores PDBs.
3. **API-initiated eviction/preemption/drain:** respects PDBs and priority.

For AI nodes set `evictionHard memory.available` to several GiB so the kubelet acts before the kernel OOM killer picks randomly (huge page cache and pinned memory can fill memory faster than the 10 s housekeeping). Prefer Guaranteed pods for important jobs and set `ephemeral-storage` requests on pods that write scratch data. Pick the threshold before a training job fills the node, not after the first OOM.

#### Reading an OOMKilled container

Memory cannot be throttled like CPU: a process out of CPU waits, but one out of memory has already used what it asked for, so the kernel must stop it. `kubectl describe pod`, `Last State`, shows the record. For a container with a 100Mi limit, SIGKILL gives exit code 137 (128 + signal 9):

```
$ kubectl describe pod memory
Name:         memory
Namespace:    default
Priority:     0
... <snip> ...
Containers:
  stress:
... <snip> ...
    Last State:     Terminated
      Reason:       OOMKilled
      Exit Code:    137
      Started:      Fri, 23 Oct 2020 10:11:51 -0400
      Finished:     Fri, 23 Oct 2020 10:11:56 -0400
    Ready:          True
    Restart Count:  1
    Limits:
      memory:     100Mi
    Requests:
      memory:     100Mi
```

Compare the limit with real peak usage and change the limit or the workload before blaming the node.

### 2. Working on the node with crictl and the logs

When the API view is not enough, go to the node. Use the runtime's own tool and the system journal. `crictl` talks to containerd through the CRI socket, so it shows what the kubelet sees, even when the API is slow.

```bash
sudo crictl info                                  # runtime status and config; shows if the runtime itself is unhealthy
sudo crictl pods                                  # pod sandboxes on this node, with state and IP
sudo crictl ps -a                                 # all containers, including exited ones
sudo crictl logs <container-id>                   # container output straight from the runtime
sudo crictl inspect <container-id> | jq '.status.reason, .status.exitCode'
sudo crictl images                                # images on this node, with size and tags
sudo crictl pull registry.example.com/team-a/api:1.4.2   # test a pull from this node
sudo crictl imagefsinfo                           # space used by the image filesystem
sudo crictl stats                                 # live CPU and memory per container
sudo systemctl status kubelet containerd          # are the two agents running at all
sudo journalctl -u kubelet --since "30 min ago" --no-pager | tail -100
sudo journalctl -u containerd --since "30 min ago" --no-pager | tail -100
```

Read the output in order: runtime health (`crictl info`), then the sandbox (`crictl pods`), then the containers (`crictl ps -a`, `crictl logs`), then the kubelet and runtime journals. If `crictl` itself fails, the runtime socket is the first problem. Keep the kubelet and containerd logs with the incident notes, because a restart clears the live state but not the journal.

### 3. Common mistakes

- GPU nodes with no reserved resources and tiny eviction thresholds (surprise kernel OOM).
- `static` CPU manager without Guaranteed integer-CPU pods (no effect); switching policies without draining and removing the state file.
- `single-numa-node` for pods needing all 8 GPUs (guaranteed admission failures).
- Liveness probes calling external dependencies; no startup probe for slow model loads; 1 s timeouts on throttled pods.
- Assuming evictions respect PDBs (node-pressure eviction is not API eviction).
- Image GC repeatedly deleting large ML images; tiny image disks; chatty training logs filling disks without tuned rotation.
- Broad `nodes/proxy` RBAC; anonymous or read-only kubelet ports left on; unapproved kubelet serving CSRs letting certificates expire.
- Changing kubelet config on all nodes at once without canaries; catch mistakes on one canary node, not the whole GPU pool.

### How it fails

In simple words, these are the node-level failures seen most often. Each item gives the symptom, the cause and the first check.

1. **A node shows NotReady, and its pods are moved after a delay.** The kubelet stopped reporting, or the runtime or the network is down. Check `systemctl status kubelet`, the kubelet journal, and `crictl info`. Pods move only after the toleration period.
2. **The kubelet logs `PLEG is not healthy`.** Container listing takes too long, often because the runtime is overloaded or the disk is slow. Check containerd CPU and disk IO, and the number of containers on the node.
3. **The kubelet will not start after a config change.** A saved CPU or memory manager state no longer matches the policy. Drain the node, remove the state file, and start the kubelet again.
4. **Pods are evicted with `The node was low on resource: memory`.** The node crossed an eviction threshold, usually because pods use more than they requested. Check `kubectl describe node` conditions and the pods that exceeded their requests.
5. **Healthy pods fail liveness or readiness at random.** CFS throttling delays the probe response past its timeout, or a NetworkPolicy blocks the node's probe traffic. Check `cpu.stat` for `nr_throttled`, the probe events and the policies.
6. **A GPU pod is Pending while the node has GPUs.** The device plugin is not registered or has marked the GPUs unhealthy, so allocatable `nvidia.com/gpu` is 0. Check the plugin pod on that node and the node's allocatable line.
7. **The node becomes unresponsive under load.** No resources were reserved for the OS and the kubelet, so the kernel OOM killer or CPU starvation takes out system daemons. Check `dmesg` for OOM kills and set `kube-reserved` and `system-reserved` from measured peaks.
8. **Disk pressure, with images being deleted again and again.** The image disk is too small for the image set, or logs are not rotated. Check `df -h`, `crictl imagefsinfo` and the log sizes.
9. **`kubectl logs` or `kubectl exec` fails with a TLS error.** The kubelet serving certificate request was never approved. Check `kubectl get csr` and approve the valid request.
10. **Containers cannot see their GPUs after a plugin restart.** The plugin restarted without the kubelet resyncing its device state, or the runtime hook is misconfigured. Check the restart order and the plugin's `ListAndWatch` logs, then restart the affected pods.

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means, and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, then get evidence, then fix the smallest thing you can, and finally check that the symptom is gone.

These six cases use the commands and ideas from this chapter. Read each output, and decide what the next command should be.

#### Case 1: CrashLoopBackOff after a config change

Situation: a Deployment rolled out a new version an hour ago. The new pods show `CrashLoopBackOff`, and RESTARTS climbs by one every few minutes. The old ReplicaSet still serves traffic.

What you check first:

1. `kubectl get pods -n team-a -l app=api -o wide` to see which pods are restarting, and on which nodes.
2. `kubectl describe pod <pod> -n team-a` and read the `Last State` block and the events from the bottom up.
3. `kubectl logs <pod> -n team-a --previous --tail=100` to read the output of the last failed run.
4. `kubectl get pod <pod> -n team-a -o jsonpath='{.spec.containers[0].envFrom}{"\n"}{.spec.containers[0].env}{"\n"}'` to see which config the new version reads.

What the output tells you: `Last State: Terminated, Reason: Error, Exit Code: 1` with a log line such as "missing DATABASE_URL" means the app exits on purpose because a setting is absent. A `CreateContainerConfigError` event instead means a ConfigMap or Secret key is missing before the app ever runs. Exit code 137 with `OOMKilled` points to memory, not config. The old ReplicaSet still running is a good sign: the rollout is paused by the restarts, not by the traffic.

The fix: add the missing key to the ConfigMap or Secret that the new template names, or correct the name in the template. Commit the change in Git and apply it, rather than editing the live object. Then run `kubectl rollout status deployment/api -n team-a` to confirm the new pods become Ready. If the new version cannot be fixed quickly, `kubectl rollout undo` brings back the old version while you fix the manifest.

#### Case 2: ImagePullBackOff on a new image tag

Situation: a release went out with a new tag. Pods show `ImagePullBackOff`, and the old pods are still running. Nothing else on the node is wrong.

What you check first:

1. `kubectl describe pod <pod> -n team-a` and read the events for `Failed to pull image` and the text after it.
2. `kubectl get pod <pod> -n team-a -o jsonpath='{.spec.containers[0].image}{"\n"}{.spec.imagePullSecrets}{"\n"}'` to see the exact image and whether the pod asks for credentials.
3. `kubectl get secret regcred -n team-a -o name` to confirm the pull secret exists in the same namespace.
4. On the node, `sudo crictl pull registry.example.com/team-a/api:1.4.3` to test the pull without Kubernetes in the way.

What the output tells you: `manifest unknown` means the tag does not exist, so the build or the push failed. `unauthorized` or `pull access denied` means the credentials are missing or wrong, or the secret is in another namespace. `i/o timeout` or `no such host` means the node cannot reach the registry, which is a network or DNS problem rather than an image problem. `toomanyrequests` means a rate limit.

The fix: for a wrong tag, push the image and wait, or roll back to the last good tag. For missing credentials, create the `docker-registry` secret in the pod's namespace and reference it from the pod or its ServiceAccount. For a network problem, fix the route or DNS from the node, then delete the stuck pods so they try again. Confirm with `kubectl get pods -n team-a -l app=api` that the new pods reach Running.

#### Case 3: OOMKilled on a training or inference container

Situation: a worker restarts about every twenty minutes. Its logs stop without an error. The node has plenty of free memory.

What you check first:

1. `kubectl describe pod <pod> -n team-a` and read `Last State: Terminated, Reason: OOMKilled, Exit Code: 137`, and the `Limits` block.
2. `kubectl top pod <pod> -n team-a --containers` to compare current memory use with the limit.
3. `kubectl get pod <pod> -n team-a -o jsonpath='{.spec.volumes}{"\n"}'` to check for an `emptyDir` with `medium: Memory`, which counts toward the limit.
4. On the node, `sudo crictl ps --name worker -q | head -1`, then read `memory.events` in that container's cgroup folder. A rising `oom_kill` count confirms the cgroup killed it.

What the output tells you: a container at 90 percent or more of its limit just before the restart shows that the limit is too low for its real peak. A large `/dev/shm` tmpfs or a big DataLoader adds memory that a process-only look misses. A steady climb in memory across the whole run, with no drop, points to a leak instead.

The fix: raise `limits.memory` above the measured peak, including the `/dev/shm` size, page cache and pinned memory. Keep the requests equal to the limit if the pod must be Guaranteed. If the peak is an unreasonable size, reduce the DataLoader worker count or the batch size first. For a leak, find the growing allocation, because a bigger limit only delays the next kill. Watch the next run with `kubectl top` for the same period.

#### Case 4: Pending because of insufficient resources

Situation: a GPU job has been Pending for twenty minutes. Its events show nothing new. Another team's jobs run without trouble.

What you check first:

1. `kubectl describe pod <pod> -n team-a` and read the `FailedScheduling` event. Its message counts the nodes that failed each check.
2. `kubectl describe node <gpu-node>` for a few GPU nodes, and compare the `Allocatable` and `Allocated resources` lines for `nvidia.com/gpu`.
3. `kubectl describe resourcequota -n team-a` to see whether the namespace quota is used up.
4. `kubectl get pod <pod> -n team-a -o jsonpath='{.spec.tolerations}{"\n"}{.spec.nodeSelector}{"\n"}'` to confirm that the pod's selectors match the pool.

What the output tells you: `0/12 nodes are available: 4 Insufficient nvidia.com/gpu, 8 node(s) had untolerated taint` means the GPUs on the matching nodes are all in use, and the other nodes are tainted for a reason. If the quota line shows `requests.nvidia.com/gpu` at its hard limit, the namespace is the limit, not the nodes. An `Allocatable` of 0 on a GPU node means the device plugin is not reporting it.

The fix: wait for a job to finish, free GPUs by scaling down an idle workload, or ask the owner of the quota for more. Fix a wrong selector or a missing toleration if the pod does not match the pool it should use. Do not drop the GPU request to 0.5 to fit, because extended resources must be whole numbers. Confirm the job moves from Pending to ContainerCreating once a node has room.

#### Case 5: Readiness probe failing, so the Service has no endpoints

Situation: clients get connection errors on a Service. The pods show `Running`, but `READY` is `0/1`. Nothing has restarted.

What you check first:

1. `kubectl get pods -n team-a -l app=api` to confirm the READY column is `0/1`.
2. `kubectl get endpoints api -n team-a` (or `kubectl get endpointslices -n team-a -l kubernetes.io/service-name=api`) to see that no pod address is listed.
3. `kubectl describe pod <pod> -n team-a` and read the events for `Readiness probe failed`, which show the HTTP code or the timeout.
4. `kubectl exec <pod> -n team-a -- curl -s -o /dev/null -w '%{http_code}\n' localhost:8080/ready` to test the probe path from inside the container.

What the output tells you: `Readiness probe failed: HTTP probe failed with statuscode: 503` means the app is up but not ready, often because a model or a cache has not loaded yet. `connection refused` means the probe port is not the port the app listens on. A timeout that appears only under load points to CPU throttling or a short `timeoutSeconds`. The container is not restarted, which is correct for readiness, so the logs show the real cause.

The fix: correct the probe path or port to match the app. If the app needs time to load, add a `startupProbe` with a long enough window, so readiness is not checked too early. Raise `timeoutSeconds` for a busy app. Do not make the readiness probe check an external database that can be down for everyone at once, because one outage would then remove every endpoint. After the fix, check that the endpoint list shows the pod addresses again.

#### Case 6: Node NotReady because the kubelet stopped

Situation: one worker node shows `NotReady`. Its pods are still listed but do not respond. After about five minutes, the pods are marked for eviction and move to other nodes.

What you check first:

1. `kubectl describe node <node>` and read the `Conditions` block. A `Ready` condition with `Unknown` and the message `Kubelet stopped posting node status` means the control plane has not heard from it.
2. From a shell on the node, `sudo systemctl status kubelet containerd`, to see whether the two agents are running.
3. `sudo journalctl -u kubelet --since "30 min ago" --no-pager | tail -100` and read the last errors before the silence.
4. `sudo crictl info` to see whether the runtime answers, and `sudo openssl x509 -in /var/lib/kubelet/pki/kubelet-client-current.pem -noout -enddate` to check that the client certificate has not expired.

What the output tells you: kubelet `inactive (dead)` with a clean stop means someone stopped it. `x509: certificate has expired` in the journal means the certificate is the cause. `container runtime is down` or a `crictl` error means containerd is the cause. `PLEG is not healthy` before the silence means the runtime was too slow to answer, usually because of disk IO or too many containers. A full root disk shows up as `DiskPressure` on the node, and the kubelet can fail to write its state.

The fix: fix the cause first, then restart the service that failed. Restart containerd before the kubelet if the runtime is the cause. Renew the certificate or fix the clock if it has expired. Free disk space if it is full. If the node cannot be fixed quickly, cordon and drain it so the workloads move on purpose, and check the node after the restart with `kubectl get nodes` until it reads Ready. Do not force-delete pods on a node you cannot reach, because the node may still be running them.

### Checkpoint questions (8)

<details>
<summary>1. How do you inspect the live `KubeletConfiguration` on a worker node from `kubectl`?</summary>

Through the node's `/configz` endpoint via the API server proxy:

```bash
kubectl get --raw "/api/v1/nodes/<node-name>/proxy/configz" | jq .kubeletconfig
```

The output is the merged configuration active in that kubelet's memory now.
</details>

<details>
<summary>2. Where are `Guaranteed`, `Burstable` and `BestEffort` Pods placed under `/sys/fs/cgroup/kubepods.slice` with `cgroupsPerQOS: true` and `cgroupDriver: systemd`?</summary>

- **Guaranteed:** directly under `kubepods.slice/kubepods-pod<uid>.slice/cri-containerd-<id>.scope`.
- **Burstable:** `kubepods.slice/kubepods-burstable.slice/kubepods-burstable-pod<uid>.slice/...`.
- **BestEffort:** `kubepods.slice/kubepods-besteffort.slice/kubepods-besteffort-pod<uid>.slice/...`.

`kubepods.slice` has `memory.max` set to node **Allocatable** memory, so with `enforceNodeAllocatable: ["pods"]` user Pods combined cannot encroach on `kubeReserved`, `systemReserved` and `evictionHard`.
</details>

<details>
<summary>3. How does the kubelet compute `memory.available`, and why does it differ from `free` in `/proc/meminfo`?</summary>

Linux uses free RAM for page cache (`Buffers`, `Cached`), so `MemFree` is near zero on a busy node even when much is reclaimable. The kubelet reads cgroup `memory.stat` and computes `memory.available = NodeCapacity - working_set`, where `working_set = total_usage - total_inactive_file`: anonymous and heap memory, pinned memory, `/dev/shm` tmpfs and active file cache, excluding easily reclaimable `inactive_file`.
</details>

<details>
<summary>4. In what exact order does the kubelet choose which Pod to evict during `MemoryPressure`?</summary>

Two tiers, evicting from the top:
1. **Tier 1:** Pods whose `working_set` exceeds their memory request (BestEffort has request 0, so any using memory is here, alongside over-request Burstable). Lowest `PriorityClass` first, then largest `(usage - request)`.
2. **Tier 2:** Pods at or below their request (Burstable within request, Guaranteed). Lowest `PriorityClass` first, then lowest usage. Guaranteed and `system-node-critical` Pods are not evicted unless system daemons exceed reserved memory.
</details>

<details>
<summary>5. What is the difference between `nodefs` and `imagefs` in disk-pressure eviction?</summary>

- **`nodefs`:** the root filesystem (`/var/lib/kubelet`): disk-backed `emptyDir` volumes, container logs in `/var/log/pods`, kubelet state. Below 10% available, the kubelet deletes dead Pods and containers, then evicts Pods using the most ephemeral storage (logs plus `emptyDir`).
- **`imagefs`:** where `/var/lib/containerd` keeps image layers and container writable layers. A dedicated NVMe partition for it separates `imagefs` from `nodefs`, so pulling 30 GB of images never fills the OS root disk.
</details>

<details>
<summary>6. Why can a CPU-limited container (`limits.cpu: "2"`) fail its `httpGet` or `exec` `livenessProbe` with zero application bugs, and how do you fix it?</summary>

During a burst of requests or GC, the CFS quota throttles every thread for the rest of the 100 ms period (`nr_throttled` in `cpu.stat`). With the default `timeoutSeconds: 1`, a few throttled periods can delay `/healthz` past 1,000 ms and the kubelet kills a healthy container. Fix: raise probe `timeoutSeconds` to 5-10, or drop `limits.cpu` and keep `requests.cpu`, or use `cpuManagerPolicy: static` so latency-sensitive servers are never throttled.
</details>

<details>
<summary>7. How do `nodeStatusUpdateFrequency` (10s), `nodeStatusReportFrequency` (5m) and `kube-node-lease` reduce API server load on a 5,000-node cluster?</summary>

Early on, every kubelet PATCHed its whole heavy `Node.status` (dozens of conditions, addresses, capacity, the 50 largest images) every 10 s, which overwhelmed etcd at 5,000 nodes. Now:
- Every `10s` (`nodeStatusUpdateFrequency`, or `nodeLeaseDurationSeconds/4`) the kubelet updates only its tiny (about 200 bytes) Lease in `kube-node-lease`.
- A full `Node.status` update is sent only when a condition or capacity changes, or every 5 minutes (`nodeStatusReportFrequency`). Heartbeat write load drops by over 95%.
</details>

<details>
<summary>8. What are the differences between a Static Pod and a DaemonSet Pod?</summary>

- **Static Pod:** managed by the local kubelet from `/etc/kubernetes/manifests/*.yaml` with no dependency on the API server or scheduler. It cannot reference `ConfigMap`s or `Secret`s, and `kubectl delete pod` only deletes the mirror Pod, which the kubelet recreates at once. Used to bootstrap etcd, kube-apiserver, kube-controller-manager, kube-scheduler, kube-vip.
- **DaemonSet Pod:** managed by the DaemonSet controller and placed by the scheduler via the API server. It can mount ConfigMaps, Secrets and PVCs, supports fleet-wide rolling updates, and runs node agents (nvidia-device-plugin, dcgm-exporter, calico-node, cilium, fluent-bit).
</details>
