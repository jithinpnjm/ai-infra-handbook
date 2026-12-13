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

- Phase. The coarse state of a whole pod: Pending, Running, Succeeded, Failed or Unknown.
- Container state. The state of one container: Waiting (not started yet, with a reason), Running, or Terminated (stopped, with an exit code).
- Restart policy. What the kubelet does when a container exits: `Always`, `OnFailure` or `Never`.
- Probe. A check that the kubelet runs against a container. Startup, readiness and liveness probes each ask a different question.
- Request and limit. A request is the amount the scheduler reserves for a container. A limit is the most the container may use.
- QoS class. Kubernetes labels each pod Guaranteed, Burstable or BestEffort, based on its requests and limits. The label affects eviction.
- OOMKilled. The Linux kernel stopped a container because it used more memory than its limit. The exit code is 137.
- CPU throttling. A container that uses up its CPU quota waits until the next period starts.
- Init container. A container that runs to completion before the main containers start. A native sidecar is a helper container that starts first and keeps running alongside the main containers.
- Rollout and rollback. A rollout replaces old pods with new ones. A rollback returns the Deployment to an earlier version of the pod template.
- Device plugin and runtime class. The device plugin tells the kubelet that a node has GPUs. A runtime class picks the container runtime setup for a pod, such as the NVIDIA runtime.

A tiny example makes this concrete. A Deployment asks for three copies of a web server. If one node dies, the Deployment sees only two copies running and creates a third on a healthy node. The dead pod is not restored. A new pod takes its place.

### 1. The pod

![Anatomy of a Pod](/img/tr/k8s-02/01-pod-anatomy.jpg)

*Figure 5.7.1. Pod anatomy: init containers, sidecars, app containers, shared network and volumes.*

When a node disappears at 2 a.m., its pods disappear with it. Nothing carries them to a healthy machine. A controller can create replacements, but the original does not come back. Almost every decision about pods is a decision about what happens after that.

A pod is the smallest unit Kubernetes schedules. It holds one or more containers that share a network namespace (one IP, one port space), optionally IPC and PID namespaces, plus volumes and a cgroup parent. Its containers are scheduled together onto one node and talk over `localhost` and shared volumes. Put together what must live and die on the same machine; separate what can live anywhere.

Pods are ephemeral: if a node fails its pods are not rescheduled, and IPs change. Treat pods as cattle, not pets. A well-built training job notices a missing worker and restarts from its last checkpoint. A fragile one treats the loss as failure of the whole run. The difference is whether the job expects a pod to vanish at any moment.

The stable part is the Service. Clients call the Service name, not a pod IP. The Service tracks ready pods, so replacements join and old addresses drop out.

*Kubernetes: Up and Running* gives a test for what goes in a pod: "Will these containers work correctly if they land on different machines?" If not, group them (a web or inference server plus a local Git or model-weight synchronizer sharing an `emptyDir`). If yes, use separate pods connected by a `Service` (WordPress frontend and MySQL). It also warns about units: lowercase `m` is milli (`400m` = 0.4 CPU cores); `Mi` is mebibytes (`400Mi` = 400 mebibytes of RAM).

In the order the kubelet meets things, a pod starts with a sandbox holding shared network and volumes; init containers run first, one after another; native sidecars start next and keep running; app containers run side by side. The termination sequence runs on delete.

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

In the order the kubelet meets it: `restartPolicy` and grace period say what to do when the pod ends; `serviceAccountName` and `automountServiceAccountToken` decide identity; `nodeSelector` and `tolerations` decide where it may run. The pod-level `securityContext` applies to every container. The init container fetches config before the trainer; `resources` declares GPUs and memory; `volumeMounts` attach shared memory, datasets and checkpoints; `preStop` asks the trainer to checkpoint. Each field is a rule the cluster will enforce, not a wish: eight GPUs requested on a node with four free leaves the pod `Pending`; `runAsNonRoot` with a root-expecting image will not start as intended.

#### Labels and annotations: syntax rules and selector queries

Labels are identifying key/value pairs used by ReplicaSets, Services, NetworkPolicies and node selectors to group objects. Annotations are non-identifying metadata read by tools and controllers (`deployment.kubernetes.io/revision`, `kubernetes.io/change-cause`, `kubectl.kubernetes.io/last-applied-configuration`).

A label key has an optional prefix (a valid DNS subdomain up to `253` characters, such as `acme.com/app-version`) and a required name (up to `63` characters; alphanumerics, `-`, `_`, `.`; must start and end alphanumeric). Values follow the name rules and the `63` limit.

```bash
kubectl get pods --show-labels
kubectl get deployments -L canary
kubectl get pods -l 'ver=2,!canary'
kubectl get pods -l 'ver in (1, 2)'
kubectl label deployments alpaca-test "canary=true"    # add or update (--overwrite) a label
kubectl label deployments alpaca-test "canary-"        # remove the 'canary' label with a trailing dash
```

`--show-labels` prints every label, `-L key` shows a label as a column, `-l`/`--selector` filters with equality (`=`, `!=`) or set-based operators (`in`, `notin`, `key`, `!key`). Valid examples: `acme.com/app-version=1.0.0`, `appVersion=1.0.0`, `app.version=1.0.0`, `kubernetes.io/cluster-service=true`. A domain in a key should match the entity it names, so names do not collide with others' labels.

In API objects, `matchLabels` and `matchExpressions` combine with logical AND:

```yaml
selector:
  matchLabels:
    app: alpaca
  matchExpressions:
    - { key: ver, operator: In, values: [1, 2] }
```

A selector that matches nothing is a common silent failure. A Deployment whose selector does not match its pod template labels is rejected, and a Service whose selector matches no pods has no endpoints, even though every pod looks healthy. When a Service has no endpoints, compare its selector with `kubectl get pods --show-labels` first.

#### Why containers share a Pod and what to put in one

A web server and a Git synchronizer have different needs: the server must stay fast and available. The synchronizer can wait. If the synchronizer leaks memory in the same container it can starve the server, so use two containers with separate limits, yet keep them together because they share a local filesystem and cannot sensibly run on different machines. Service meshes use the same pattern, injecting a sidecar for network management.

A Pod is a set of application containers and volumes in one execution environment, and the smallest deployable unit. All its containers land on one machine. Each has its own cgroup but they share Linux namespaces, hence one IP, port space and hostname.

Do not put WordPress and MySQL in one Pod: they talk over a network and scale differently (WordPress is mostly stateless; MySQL scales up by giving one Pod more resources). One Pod would force one scaling plan on both.

### 2. Pod spec anatomy

#### Containers and init containers

Each `containers[]` entry has an image, `command`/`args`, `workingDir`, environment, ports, resources, volume mounts, probes, lifecycle, security context and image pull policy. Pin images by digest in production. Use exec-form lists for `command`/`args` (they override ENTRYPOINT and CMD). `imagePullPolicy` defaults to `IfNotPresent` for tagged images and `Always` for `:latest`. `terminationMessagePath/Policy` controls the failure message; `stdin/tty` interactive input.

Init containers (`initContainers`) run one after another and each must finish before app containers start. Use them to wait for dependencies, fetch config or model files, fix permissions and run schema migrations. They share volumes with the pod. For scheduling, their requests count as max(init max, sum(app)). A failing init container restarts per `restartPolicy` and blocks the pod in `Init:Error` or `Init:CrashLoopBackOff`. Example: the init container runs a tool that writes config into a shared `emptyDir`. The trainer never sees a missing or half-written file, and if the download fails the pod shows an init status while the trainer's logs stay clean.

Native sidecars are init containers with `restartPolicy: Always` (stable in recent releases). They start before app containers, run as long as they do, have honored probes and terminate after the main containers exit. They suit log shippers, proxies, credential refreshers and metrics exporters, and fix the old problem of a sidecar keeping Jobs from completing.

Ephemeral containers are added to a running pod with `kubectl debug` (a shell in a distroless image). They share pod namespaces; they cannot be removed or have resources.

#### Images and pull errors

An image is referenced by repository, tag or digest, for example `registry.example.com/team-a/api:1.4.2`. The kubelet asks the container runtime to pull the image before it can create the container. A pull that fails puts the container in a Waiting state with a reason:

- `ErrImagePull`: the first failed pull attempt. The reason text says why (for example `pull access denied`, `manifest unknown` or `i/o timeout`).
- `ImagePullBackOff`: the kubelet has failed repeatedly and now waits longer between tries (exponential backoff, up to about 5 minutes). The pod is not broken forever. The next try can succeed once the cause is fixed.

Common causes, and what the error text usually says:

| Error text (in `describe` events) | Likely cause | Fix |
|---|---|---|
| `manifest unknown`, `not found` | Wrong image name or tag | Correct the tag; pin a digest that exists |
| `unauthorized`, `pull access denied`, `denied` | No credentials, or wrong ones, for a private registry | Add `imagePullSecrets` in the right namespace |
| `toomanyrequests` | Public registry rate limit | Use a mirror or pull-through cache, and add credentials |
| `i/o timeout`, `no such host` | Network, DNS or proxy problem from the node | Test on the node with `crictl pull` |
| `exec format error` (after pull) | Wrong CPU architecture in the image | Build or select an image for the node's architecture |

`imagePullSecrets` names Secrets of type `kubernetes.io/dockerconfigjson` that hold registry credentials. The Secret must be in the same namespace as the pod.

```yaml
spec:
  imagePullSecrets:
    - name: regcred
  containers:
    - name: api
      image: registry.example.com/team-a/api:1.4.2
      imagePullPolicy: IfNotPresent
```

```bash
kubectl create secret docker-registry regcred -n team-a \
  --docker-server=registry.example.com --docker-username=svc-pull --docker-password="$TOKEN"
kubectl get pod api-7d9f -n team-a -o jsonpath='{.spec.imagePullSecrets}{"\n"}'
kubectl describe pod api-7d9f -n team-a | grep -A3 -i 'failed to pull'
```

A ServiceAccount can also carry `imagePullSecrets`, so every pod that uses that account gets the credentials without a line in each pod spec.

#### Resources and QoS

`requests` drive scheduling and set the guaranteed minimum; `limits` are enforced by cgroups. A CPU limit throttles via the CFS quota (`cpu.max`). A memory limit is a hard cap (exceeding it is an OOM kill). Requests map to `cpu.weight`; memory requests inform eviction and, with MemoryQoS, `memory.min/high`.

Extended resources (`nvidia.com/gpu`, `rdma/hca_shared_devices_a`, `hugepages-2Mi`, `ephemeral-storage`) are integers; for devices requests must equal limits (no overcommit). GPUs are not shared or fractional unless you use MIG, time-slicing or MPS through the device plugin or the GPU operator.

QoS classes are derived, not set:
- **Guaranteed:** every container has CPU and memory requests equal to limits.
- **Burstable:** some requests or limits set but not Guaranteed.
- **BestEffort:** none set.

QoS sets cgroup placement (`kubepods.slice/guaranteed`, `burstable`, `besteffort`), `oom_score_adj` (-997 Guaranteed, 1000 BestEffort, scaled for Burstable) and eviction order under node pressure. Pods that must not be evicted should be Guaranteed. Guaranteed is also required for the CPU Manager static policy (exclusive cores for integer CPU requests) and Topology Manager alignment for NUMA-aware GPU placement.

CFS throttling hurts latency-sensitive servers and bursty data loaders, so many teams set CPU requests but no CPU limits on GPU pods (relying on node dedication), or use the static CPU manager. Memory limits equal to requests are recommended to avoid a surprising node-level OOM. Decide which harm you accept: a CPU limit protects tenants but slows the pod in bursts. A memory limit protects the node but a too-low one kills a healthy job at its busiest.

The memory limit covers more than the process: page cache charged to the cgroup, pinned memory and shared memory at `/dev/shm` (tmpfs pages are charged). A large DataLoader, NCCL buffers and `/dev/shm` together can trigger OOM kills even when the process looks small. Size `emptyDir.medium: Memory` volumes and include them in limits.

Ephemeral storage requests and limits cover writable layers, logs and disk-backed `emptyDir`; exceeding the limit evicts the pod. A LimitRange sets per-namespace defaults, minimums and maximums. A ResourceQuota caps totals per namespace including `requests.nvidia.com/gpu`. Pod overhead via RuntimeClass and in-place pod resize (stable in recent releases for CPU and memory without restart) exist; check your version.

Reading CPU throttling in practice: `cpu.stat` in the container's cgroup has `nr_throttled` and `throttled_usec`. A counter that climbs during a latency spike is the proof. Requests tell the scheduler what to reserve; limits tell the kernel when to pause the container. A container can be throttled on a node with idle CPUs, because the limit is a quota per period, not a share of what is free.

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

![Workload controllers](/img/tr/k8s-02/03-controllers.jpg)

*Figure 5.7.3. Which workload controller to choose.*

#### Why a bare Pod is not enough

A Pod scheduled to a node stays there; if the node fails nothing reschedules it, and running several copies means creating each by hand. Controllers automate this (*Kubernetes: Up and Running* introduces ReplicaSets, which create multiple identical Pods and re-create them after a node failure).

| Controller | Identity | Storage | Typical use | Notes |
|---|---|---|---|---|
| **Deployment** | Interchangeable replicas | Shared or none | Stateless services, inference servers, gateways, dashboards | Rolling updates, rollbacks, HPA targets |
| **StatefulSet** | Stable names `x-0..n`, stable DNS, ordered | Per-pod PVC via templates | Databases, queues, vector DBs, etcd, some parameter servers, coordination for distributed jobs needing stable hostnames | Careful with update/scale semantics; headless Service |
| **DaemonSet** | One per node | Host paths/CSI | Node agents: device plugin, DCGM, CNI, log shipper, node problem detector, GPU driver containers | Tolerations to reach tainted GPU nodes |
| **Job** | Run to completion, optional indexing | Any | Data prep, evaluations, single-node training, batch inference, benchmarks | `backoffLimit`, `podFailurePolicy`, TTL, `suspend` |
| **CronJob** | Scheduled Jobs | Any | Periodic retraining, backups, reports, cleanup | `concurrencyPolicy: Forbid` for jobs that must not overlap |
| **JobSet / MPIJob / PyTorchJob / RayJob** (operators) | Gang of heterogeneous pods with startup ordering and failure policies | Any | Multi-node training/inference | Prefer these (plus Kueue) over hand-rolled Jobs for distributed workloads |
| **Bare Pod** | None | | Debugging only | Not rescheduled if the node dies |

Read the Identity column first. Three questions: does the program care which replica it is? Does it need its own disk that follows its name? Should it run to completion or keep running? These point to Deployment, StatefulSet or Job. DaemonSet asks a question about the machine: should exactly one copy live on every node?

#### ReplicaSets: one object for a group of identical Pods

Writing several near-identical Pod manifests by hand is tedious and error-prone. A ReplicaSet is a cluster-wide Pod manager that keeps the correct kinds and counts of Pods alive. One pod is one bet on one machine. A group spreads the bet and gives the controller a count to maintain, so when a pod disappears it starts a replacement without waiting for a human.

A ReplicaSet has three parts: a replica count, a selector that says which pods it owns, and a pod template used to create new ones. A Deployment owns ReplicaSets. Each change to the pod template makes the Deployment create a new ReplicaSet, and the old one is scaled down. You rarely edit a ReplicaSet directly. If you see two ReplicaSets with pods running at once during a rollout, that is the normal overlap, not a bug.

#### Deployments: the usual choice for stateless services

A Deployment manages one ReplicaSet per pod-template revision. It keeps `spec.replicas` pods available, replaces them on failure, and runs the rollout strategy when the template changes. The two strategy settings are `maxSurge` (how many extra pods may exist during an update) and `maxUnavailable` (how many may be missing). Setting both to 0 blocks any rollout, and setting `maxUnavailable: 0` with no spare capacity can leave a rollout waiting forever.

#### Controlling Deployment rollouts: `change-cause`, `pause`, `resume`, `history`, `undo --to-revision`

During a rollout the Deployment controller scales up the new ReplicaSet and scales down old ones, keeping up to `spec.revisionHistoryLimit` (default `10`) old ReplicaSets at `0` so you can roll back. Record the reason with the `kubernetes.io/change-cause` annotation inside `spec.template.metadata.annotations` (on the Pod template, not the top-level Deployment metadata; any `spec.template` change triggers a new rollout).

Steps: scale the new ReplicaSet up a little, wait for ready, scale the old down by the same amount, repeat. Each revision is a snapshot of the pod template, so history is the list of snapshots.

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

#### Rolling updates and version compatibility

During a rolling update two versions answer requests at once. A user may load the version 1 client library from a v1 server and then call an API that reaches a v2 server. You always had this problem (a request can straddle any update); `RollingUpdate` just makes it obvious. You need backward and forward compatibility for reliable updates, including for client libraries compiled into other services. A decoupled design puts an API contract and a load balancer between frontend and backend. A coupled design uses a thick client talking straight to backends. Before rolling out, ask whether the version can talk to the one before and the one after.

#### StatefulSets in more detail

A StatefulSet is for pods that need an identity. Its pods are named `name-0`, `name-1` and so on, and each keeps its name when it is recreated. A headless Service gives each pod a stable DNS name such as `db-0.db.team-a.svc.cluster.local`, so peers can find a specific member. Each pod can get its own PersistentVolumeClaim from `volumeClaimTemplates`, and that claim stays with the pod name when the pod moves to another node.

By default, pods start in order (0, then 1, then 2) and stop in reverse order. A StatefulSet also updates its pods one at a time, from the highest ordinal down. This is slower, and a pod that never becomes Ready blocks everything after it. That is the point: a database member should not be replaced while its peers are unhealthy. Deleting a StatefulSet pod does not delete its PVC. Scaling down does not delete PVCs either, so storage cost and old data remain until you remove the claims yourself.

#### DaemonSets: one Pod on every node

Most Deployments and ReplicaSets run several replicas so one failure does not take the service down. The one-Pod-per-node case, an agent or daemon on each machine, is the DaemonSet's job. Ask what breaks with two copies on one machine: for a web server nothing; for a log shipper, duplicate lines. DaemonSets suit system daemons such as log collectors and monitoring agents. A ReplicaSet fits an application fully decoupled from its node. A DaemonSet fits one copy on all nodes or a subset. Do not use scheduling rules to keep Pods apart; if you want one per node, use a DaemonSet.

DaemonSets also keep required software in place through cloud upgrades and scale events (VMs deleted and re-created), and can even mount the host filesystem and run scripts that install RPM or DEB packages on the host OS, so a cloud native cluster can meet an enterprise IT department's requirements.

A DaemonSet pod that does not appear on a tainted node usually lacks a toleration. The GPU device plugin and DCGM exporter need the GPU toleration in the same way as the training pods.

#### Job patterns for batch and distributed work

A Job runs to completion and stops. This indexed Job has 16 completions, a Kueue queue label and a pod failure policy; read the `podFailurePolicy` comments first.

```yaml
apiVersion: batch/v1
kind: Job
metadata: { name: embed-corpus-142, namespace: team-a, labels: { kueue.x-k8s.io/queue-name: team-a-gpu } }
spec:
  suspend: true                          # Kueue (or you) unsuspends when quota is available
  completionMode: Indexed
  completions: 16
  parallelism: 16
  backoffLimitPerIndex: 2
  maxFailedIndexes: 1
  ttlSecondsAfterFinished: 86400
  podFailurePolicy:
    rules:
      - action: Ignore
        onPodConditions: [ { type: DisruptionTarget } ]       # node drain/preemption does not consume retries
      - action: FailJob
        onExitCodes: { containerName: worker, operator: In, values: [42] }   # config error: do not retry
  template:
    spec:
      restartPolicy: Never
      containers:
        - name: worker
          image: registry.example.com/ml/embed:1.7
          env: [ { name: SHARD, valueFrom: { fieldRef: { fieldPath: "metadata.annotations['batch.kubernetes.io/job-completion-index']" } } } ]
          resources: { requests: { cpu: "8", memory: 64Gi, nvidia.com/gpu: 1 }, limits: { memory: 64Gi, nvidia.com/gpu: 1 } }
```

For tightly coupled multi-node training use JobSet, MPIJob or PyTorchJob with gang admission from Kueue or Volcano. A plain Job with `parallelism: N` can start some pods while others wait, wasting GPUs and deadlocking collective initialisation. A plain Job is runners who start as they reach the track; distributed training is a relay that starts only when everyone is present.

#### Job patterns: completions and parallelism

`completions` is how many successful finishes the Job needs; `parallelism` is how many Pods run at once. A Job with neither changed runs one Pod until it succeeds.

| Pattern | Use case | `completions` | `parallelism` |
|---|---|---|---|
| One shot | Database migrations | `1` | `1` |
| Parallel fixed completions | A set of work items processed side by side | `1` or more | `1` or more |
| Work queue: parallel jobs | Workers pulling items from one shared queue | `1` | `2` or more |

A Job's pods that fail count against `backoffLimit`. After that many failures the Job is marked Failed, and its pods stay around for their logs until the Job is deleted or its TTL expires. A Job pod stuck in `Running` with a sidecar still alive never reaches Complete, which is the classic reason for the native sidecar feature.

#### CronJobs: run a Job on a schedule

A CronJob creates a Job at each interval. This one runs every fifth hour:

```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: example-cron
spec:
  # Run every fifth hour
  schedule: "0 */5 * * *"
  jobTemplate:
    spec:
      template:
        spec:
          containers:
          - name: batch-job
            image: my-batch-image
          restartPolicy: OnFailure
```

`spec.schedule` uses standard `cron` format. Create with `kubectl create -f job-cronjob.yaml` and inspect with `kubectl describe` on the CronJob. Set `concurrencyPolicy: Forbid` when two runs must never overlap, and `startingDeadlineSeconds` so a missed run does not fire late in a burst. A CronJob that stops creating Jobs after many missed schedules is often a clock or a `startingDeadlineSeconds` problem, not a Job problem.

#### Pre-stop hooks and graceful shutdown

Kubernetes can stop a container at any time (drain, upgrade, reschedule). A pre-stop hook runs before the stop signal, as an `exec` command inside the container or an `HTTP` request to an endpoint. Contour uses one to avoid dropping in-flight requests:

```yaml
lifecycle:
  preStop:
    exec:
      command:
      - /bin/contour
      - envoy
      - shutdown
```

Limits: pre-stop hooks run only for planned lifecycle and rescheduling events, not node failure, and the hook's time counts against the graceful shutdown period.

Graceful shutdown: `SIGTERM` first. The default termination period is 30 s, settable with `terminationGracePeriodSeconds`. The app should persist data, close connections, flush files and exit with a success code; if still running at the end the kubelet sends `SIGKILL`.

Your application must handle `SIGTERM` itself. In Go:

```go
func main() {
    // App initialization code here...
    httpServer := app.NewHTTPServer()

    // Make a channel to listen for an interrupt or terminate signal
    // from the OS.
    // Use a buffered channel because the signal package requires it.
    shutdown := make(chan os.Signal, 1)
    signal.Notify(shutdown, os.Interrupt, syscall.SIGTERM)

    // Start the application and listen for errors
    errors := make(chan error, 1)
    go httpServer.ListenAndServe(errors)

    // Block main and waiting for shutdown.
    select {
    case err := <-errors:
        log.Fatalf("http server error: %v", err)
    case <-shutdown:
        log.Printf("shutting down http server")
        httpServer.Shutdown()
    }
}
```

Handle `SIGTERM` even with nothing to clean up: the process stops sooner and frees node resources. The `preStop` hook buys time for load balancers to learn the pod is leaving, and the signal handler makes sure the server finishes what it already accepted.

### 4. Operating pods

![Pod failure states](/img/tr/k8s-02/02-failure-states.jpg)

*Figure 5.7.2. Common pod failure states and the first check for each.*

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
kubectl apply -f pod.yaml view-last-applied                                   # inspect (or edit-/set-last-applied) the last-applied-configuration annotation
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

#### Phases and states

Phase: Pending, Running, Succeeded, Failed or Unknown. Pending means accepted but not all containers running (scheduling, pulling images, init containers). Each container is Waiting (reason `ContainerCreating`, `ImagePullBackOff`, `CrashLoopBackOff`, `CreateContainerConfigError`), Running or Terminated (reason `Completed`, `Error`, `OOMKilled`, plus an exit code). Conditions: `PodScheduled`, `Initialized`, `ContainersReady`, `Ready`, `DisruptionTarget`. Phases are coarse: two `Pending` pods may wait for a GPU and an image download respectively, so reasons matter more.

Restart policy and backoff work together. `Always` restarts a container whatever its exit code, `OnFailure` restarts only on a non-zero exit, and `Never` leaves it stopped. Between restarts the kubelet waits 10 s, then 20 s, and so on, up to 5 minutes, and the pod shows `CrashLoopBackOff` during the wait. A container that runs for 10 minutes without failing resets that wait. Exit code 0 under `Always` still restarts the container, which surprises people who expect a Job-style finish.

#### Probes at a glance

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
| `ImagePullBackOff` | Wrong name/tag, auth, rate limit, registry down | Events, `crictl pull` on node, imagePullSecrets (see Images and pull errors) |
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

### 6. Interview angles

Answer each out loud in two or three sentences.

- "What is a pod and why not just containers? What do containers in a pod share?"
- "Explain QoS classes and how they affect eviction and OOM."
- "When do you use a StatefulSet vs Deployment vs Job vs DaemonSet?"
- "What happens when you delete a pod? Walk through termination and the endpoint race."
- "Why does my GPU pod stay Pending? How do you debug?"
- "How do init containers and native sidecars differ? What problems do sidecars cause for Jobs?"
- "How would you configure an inference deployment that loads a 140 GB model?" (startup probe, PVC/image volume, rolling update strategy, PDB, topology spread)
- "What's special about `/dev/shm` in ML containers on Kubernetes?"
- "A pod shows ImagePullBackOff. What do you check, in what order?" (Event text, the tag, the registry secret in the same namespace, a pull from the node.)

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

### Checkpoint questions (20)

<details>
<summary>1. What question decides whether two containers belong in the same Pod, and what do containers in a Pod share?</summary>

- **Design question:** will the containers work correctly if they land on different machines? If they must share local files or fate on the same host (an inference server and a weight-cache warmer or telemetry sidecar sharing an `emptyDir`), use the **same Pod**. If they scale independently or have distinct lifecycles (web frontend and database), use **separate Pods**.
- **Shared:** the network namespace (one IP, one port space, `localhost`), the IPC namespace (`/dev/shm`), the UTS namespace (hostname), declared volumes and a parent Pod cgroup slice. The PID namespace too, if `shareProcessNamespace: true`.
</details>

<details>
<summary>2. What is the difference between `400m` and `400Mi` (or `400M`) in a Pod's `resources` block?</summary>

Case matters. Lowercase `m` is milli-units: `cpu: 400m` is 0.4 cores (and `memory: 400m` by accident is 0.4 bytes). `Mi` is mebibytes (400 × 2^20 bytes); `M` is megabytes (400 × 10^6). Use `m` for fractional CPUs (`500m`) and `Mi`/`Gi` for memory (`64Gi`).
</details>

<details>
<summary>3. What are the character-length and syntax rules for label keys and values?</summary>

A key is `[prefix/]name`. The optional prefix is a DNS subdomain of up to **`253` characters** (`[a-z0-9-.]`) followed by `/`. The required name is **`1` to `63` characters**, starting and ending alphanumeric, with dashes, underscores, dots and alphanumerics between. A value is up to **`63` characters**, empty or following the name rules.
</details>

<details>
<summary>4. How does `kube-scheduler` calculate a Pod's effective resource request with both `initContainers` and regular `containers`?</summary>

Init containers run one at a time before regular containers (unless native sidecars), so the scheduler takes the highest init request per resource (`cpu`, `memory`, `nvidia.com/gpu`) and compares it with the sum of regular container requests plus active native sidecars. The larger is the effective request:
`EffectivePodRequest(R) = max(max_{i in init} req_i(R), sum_{c in app} req_c(R))`
</details>

<details>
<summary>5. What is a native sidecar container, and what classic `Job` bug does it fix?</summary>

Before native sidecars, a helper (Istio/Envoy proxy, Cloud SQL proxy, log shipper) in `spec.containers` kept running after the batch worker exited `0`. The Pod stayed `Running` at `1/2 Ready` and the Job never completed. Defining the sidecar in `initContainers` with `restartPolicy: Always` makes it native: the kubelet starts it in order, waits for its `startupProbe`/`readinessProbe` before starting the next containers, keeps it alive for the Pod's run, and terminates it automatically once all regular containers have exited.
</details>

<details>
<summary>6. How are the three QoS classes derived, and how do they set `oom_score_adj`?</summary>

The API server computes the class from container `resources`; you never set it.

1. **`Guaranteed` (`-997`):** every container sets CPU and memory requests and limits, equal. Protected from eviction unless system daemons exceed their reservation; required for exclusive cores with the static CPU Manager.
2. **`Burstable` (`2..999`, scaled by the percentage of node RAM requested):** at least one request or limit set, but not Guaranteed.
3. **`BestEffort` (`1000`):** nothing set. First to be killed by the OOM killer or kubelet eviction.
</details>

<details>
<summary>7. Why does mounting `/dev/shm` via `emptyDir: { medium: Memory, sizeLimit: 64Gi }` affect `OOMKilled` behavior?</summary>

`tmpfs` pages live in host RAM and are charged to the writing container's memory cgroup (`memory.current`). With `limits.memory: 80Gi`, a training process using 50 GiB of heap and pinned RAM plus 35 GiB written by DataLoader workers and NCCL to `/dev/shm` reaches 85 GiB, above the limit, and the kernel issues `OOMKilled` (exit 137). Set `limits.memory` to cover RSS, pinned host memory, the `/dev/shm` `sizeLimit` and page cache together.
</details>

<details>
<summary>8. What are the rules for requesting Extended Resources like `nvidia.com/gpu` or `rdma/hca_shared_devices_a`?</summary>

Quantities must be whole integers (no `nvidia.com/gpu: 0.5`); for sub-GPU sharing use MIG resource names (`nvidia.com/mig-1g.10gb`) or time-slicing replicas. They cannot be overcommitted, so `requests` must equal `limits`; with `limits: { nvidia.com/gpu: 4 }` and no `requests`, Kubernetes defaults `requests` to `4`.
</details>

<details>
<summary>9. Walk through what happens on `kubectl delete pod`, and why `preStop: sleep 10` prevents dropped HTTP/gRPC requests.</summary>

Two paths run at once.

1. **Control plane to nodes:** the API server sets `deletionTimestamp` (`Terminating`). The EndpointSlice controller removes the Pod IP; kube-proxy and Ingress/Envoy proxies update their iptables, IPVS or upstream tables. In a large cluster this takes 1-5 s.
2. **On the node:** the kubelet runs `lifecycle.preStop` at once, then sends `SIGTERM` to PID 1 of each container and waits up to `terminationGracePeriodSeconds` before `SIGKILL`.

With no `preStop` delay and a server that closes its socket on `SIGTERM`, path 2 can finish before path 1 updates the proxies, so new requests hit a closed socket (`502` or connection reset). `sleep 10` keeps the server accepting while removal spreads; then `SIGTERM` drains in-flight requests cleanly.
</details>

<details>
<summary>10. How do `startupProbe`, `readinessProbe` and `livenessProbe` work together for an LLM server that takes 15 minutes to load 140 GB of weights?</summary>

1. **`startupProbe` (`periodSeconds: 10, failureThreshold: 180`, up to 30 minutes):** runs first and disables liveness and readiness until it succeeds once, so the server can load weights and capture CUDA graphs without being killed mid-load.
2. **`readinessProbe` (`periodSeconds: 5`):** runs continuously afterward; on failure (temporary overload) the Pod IP leaves the EndpointSlices without a restart.
3. **`livenessProbe` (`periodSeconds: 20, failureThreshold: 6`):** restarts the container only if the process is truly deadlocked for 2 full minutes after startup.
</details>

<details>
<summary>11. Why does a GPU Deployment with `rollingUpdate: { maxSurge: 1, maxUnavailable: 0 }` hang when all GPUs in the pool are in use?</summary>

`maxUnavailable: 0` forbids terminating any Pod until a replacement is Ready, and `maxSurge: 1` schedules one extra Pod first. With 12 GPUs used by 3 replicas at 4 GPUs each, the surge Pod needs 4 more and stays `Pending` (`Insufficient nvidia.com/gpu`). On a fixed-capacity pool with no spare GPUs, use `maxSurge: 0, maxUnavailable: 1` so one old replica terminates first and frees 4 GPUs.
</details>

<details>
<summary>12. Where does the `kubernetes.io/change-cause` annotation go, and what `kubectl rollout` commands inspect, pause, resume or undo?</summary>

In `metadata.annotations`, or `spec.template.metadata.annotations` when updating the template.

- `kubectl rollout status deployments kuard`: watch until complete.
- `kubectl rollout pause|resume deployments kuard`: freeze mid-flight (for example a canary inspection) and continue.
- `kubectl rollout history deployment kuard [--revision=2]`: list revisions or show a revision's Pod template.
- `kubectl rollout undo deployments kuard [--to-revision=3]`: roll back to the previous or a specific revision.
</details>

<details>
<summary>13. How does a `PodDisruptionBudget` work, and why does `minAvailable: 3` on a 3-replica Deployment break maintenance?</summary>

A PDB governs voluntary disruptions through the Eviction API (`kubectl drain`, cluster autoscaler scale-down, node upgrades), not hardware crashes or OOM kills. With `replicas: 3` and `minAvailable: 3` (or `maxUnavailable: 0`), `DisruptionsAllowed` is `0`, so draining any node hosting one of those Pods is blocked (`Cannot evict pod as it would violate the pod's disruption budget`). Keep `minAvailable` below `replicas`, or `maxUnavailable` at 1 or more.
</details>

<details>
<summary>14. Why does mounting a ConfigMap or Secret with `subPath` prevent live updates?</summary>

A directory mount (`mountPath: /etc/config`) is updated by the kubelet within about 60 s through an atomic symlink swap on `..data`. A `subPath: config.yaml` mount bind-mounts that file's inode directly. The later symlink swap leaves the bind-mounted inode pointing at the old file until the Pod restarts.
</details>

<details>
<summary>15. Why does `fsGroup: 10001` sometimes hang a Pod with a 10 TB, 5-million-file volume in `ContainerCreating` for 20 minutes, and what fixes it?</summary>

The default `fsGroupChangePolicy: Always` makes the kubelet walk every file and directory and chown/chmod to match the group, which takes 10-30 minutes on millions of files. `fsGroupChangePolicy: OnRootMismatch` checks only the volume's root directory and skips the recursive walk if ownership is already right.
</details>

<details>
<summary>16. Why do RDMA / InfiniBand GPU training Pods often need `capabilities: { add: ["IPC_LOCK"] }` and `ulimit memlock: unlimited`?</summary>

GPUDirect RDMA (`nvidia-peermem`) and InfiniBand verbs (`libibverbs`, `mlx5`) register and pin pages with `mlock` so the NIC's DMA engine can access GPU and host buffers without paging. Without `IPC_LOCK` and a sufficient `RLIMIT_MEMLOCK`, an unprivileged container is capped at a tiny default (such as 64 KiB) and NCCL RDMA initialisation fails with `ibv_reg_mr failed: Cannot allocate memory`.
</details>

<details>
<summary>17. Why not use a plain `Job` with `parallelism: 16` for a 16-node synchronous `torchrun` job?</summary>

All 16 ranks must join the `c10d`/NCCL rendezvous barrier before step 1. With only 12 free GPU nodes, a plain Job starts 12 Pods that idle at the barrier burning 96 H100s while 4 stay `Pending`. A second 16-node job claiming the remaining 4 deadlocks both. Kueue, Volcano or coscheduling with JobSet or PyTorchJob enforce all-or-nothing gang admission.
</details>

<details>
<summary>18. How do you debug a distroless container with no shell, and a node when SSH is disabled?</summary>

- **Distroless Pod:** `kubectl debug -it trainer-0 --image=nicolaka/netshoot --target=trainer` adds an ephemeral container (in `spec.ephemeralContainers`) sharing the `trainer` container's network, IPC and PID namespaces, so `ps aux`, `ss -tulpn` and `/proc/1/root/...` inspect the live process.
- **Node:** `kubectl debug node/gpu-node-01 -it --image=ubuntu` starts a privileged debug Pod with the host root at `/host`; then `chroot /host`.
</details>

<details>
<summary>19. How does a container discover its own memory limit or Pod IP via the Downward API?</summary>

`fieldRef` exposes Pod metadata (`metadata.name`, `namespace`, `labels`, `annotations`, `status.podIP`, `spec.nodeName`, `spec.serviceAccountName`); `resourceFieldRef` exposes container values (`requests.cpu`, `limits.cpu`, `requests.memory`, `limits.memory`). Deliver them as env vars or files in a `downwardAPI` volume:

```yaml
env:
  - name: MEM_LIMIT
    valueFrom:
      resourceFieldRef:
        containerName: my-app
        resource: limits.memory
```
</details>

<details>
<summary>20. What are the three core rules for organizing and rolling out Kubernetes applications in production?</summary>

1. Git is the single source of truth, never `etcd` state changed by manual `kubectl`. Organize manifests by service and by lifecycle stage or region.
2. Require code review on all manifest and parameter changes before they reach a cluster.
3. Follow a strict progression without skipping: Development, Staging, Canary, Low-Traffic Production Region, High-Traffic Production Region. Decouple deployment from feature activation with feature flags, and parameterize environment differences with Helm or Kustomize.
</details>

## 5.8 The life of a pod end to end, including what the kernel does

### Basics before you start

In simple words, this part follows one pod from the moment you apply it to the moment its process runs. Several components pass the pod to each other, and each one can be the place where it gets stuck.

- API server. The front door of the cluster. Every change goes through it, and the result is saved in etcd, the cluster's database.
- Scheduler. Picks a node for each pod that has no node yet.
- Kubelet. The agent on each node. It starts, watches and stops the pods assigned to its node.
- Container runtime. The software that runs containers on the node. containerd is the common one. CRI (the Container Runtime Interface) is the standard that lets the kubelet talk to it.
- crictl. A command-line tool that talks to the runtime directly. You use it on a node when the API view is not enough.
- Sandbox and pause container. The sandbox is the network and IPC space that a pod's containers share. The pause container exists only to hold that space open.
- CNI (Container Network Interface). The plugin system that gives a pod its network interface and IP address.
- Volume and PVC. A volume is a storage area mounted into a pod. A PVC (PersistentVolumeClaim) asks for durable storage that outlives the pod.
- cgroup and namespace. Linux features. A cgroup limits how much CPU, memory and how many processes a group may use. A namespace gives processes their own view of network, mounts or process IDs.
- Eviction. The kubelet stopping pods on a node under pressure, such as low memory or disk.

A tiny example: you run `kubectl apply -f pod.yaml`. The API server saves the pod as Pending with no node. The scheduler writes a node name into it. The kubelet on that node creates the sandbox, pulls the image and starts the container. Each step can fail, and each failure leaves a trace in the pod events.

### 1. Timeline overview

![Life of a pod](/img/tr/k8s-02/05-pod-life.jpg)

*Figure 5.8.1. The life of a pod, with failure and debug command per stage.*

When a pod stalls, the first question is which hand-off failed. Each arrow in the diagram is one hand-off, so a stalled pod is stuck at one of them. Solid arrows are requests (the sender often waits for an answer); dashed lines are notifications and watches flowing back. When debugging, look for the component waiting on something it does not control, such as a registry or storage backend; that is usually where the time goes.

Warm node with a cached image: API and scheduling take tens of milliseconds, sandbox and CNI 100-500 ms, container start under 1 s. Cold node with a 20 GB image: pull and unpack take minutes. A cloud PVC attach takes 5-60 s; loading the model into GPU memory takes minutes. A job starting on fifty cold nodes asks the registry for fifty large downloads at once and waits for the slowest, so a new image's first run is slow and the second is much faster.

Before tuning, write the timeline: creation time at the top, ready time at the bottom, fill each interval. The longest bar is the phase to attack. Many teams tune the image pull when the scheduler actually waited on a quota check.

### 2. Admission and scheduling (control plane)

A pod `Pending` with no node has not reached a kubelet. The API server is the front desk: it checks identity, applies standard additions and writes the record (etcd). Nothing happens on a node until that record exists. So check the record, then the front desk, then the node.

1. `kubectl apply` (or a controller) sends the Pod. The API server authenticates and authorises, then runs mutating admission: injects the ServiceAccount token volume, adds default tolerations (`DefaultTolerationSeconds`), applies `LimitRange` defaults, adds sidecars. Then it validates, runs `ResourceQuota` and `PodSecurity` checks and persists to etcd. The Pod is `status.phase: Pending` with empty `spec.nodeName`.
2. The **scheduler** takes the pod from its queue. Filters check resource fit (including `nvidia.com/gpu`), node selectors and affinity, taints and tolerations, volume topology and zones, ports and topology spread. Passing nodes are scored on spreading, image locality, resource balance and affinity weights. It reserves a node, may run Permit (gang plugins wait) and binds by posting a `Binding`.

Success shows `Scheduled: Successfully assigned ns/pod to node`. Failure shows `PodScheduled=False` with `Unschedulable` and an event such as "0/50 nodes available: 20 Insufficient nvidia.com/gpu, 30 node(s) had untolerated taint ...". The message counts nodes failing each check: mostly insufficient GPUs plus a taint failure means you need capacity and the "free" nodes may be tainted for a reason. Read the counts first, then decide capacity, toleration or a different node pool.

Watch this stage with `kubectl get pod -o jsonpath='{.status.conditions}'` (the `PodScheduled` timestamp), scheduler logs at `-v=4` and `scheduler_scheduling_attempt_duration_seconds`.

### 3. The kubelet takes over

#### The sync loop

After binding, the kubelet on that node takes over. Config sources (API server watch filtered by `spec.nodeName`, static pod files, optionally HTTP) feed the **pod manager**. Each pod gets a **pod worker** goroutine running `syncPod` whenever the pod changes, on a periodic resync of about one minute, and whenever the **PLEG** (Pod Lifecycle Event Generator) notices a container state change. A stuck kubelet freezes the work on its node even if everything else looks fine.

PLEG relists containers from the runtime every second, compares with the previous list and turns differences into pod-worker events. "PLEG is not healthy" means the relist took too long (runtime or node overload). The kubelet is then working from stale information, so the node seems slow to react to everything.

For a new pod, `syncPod` roughly does:

1. **Admission on the node.** Re-checks that the pod fits: allocatable resources, node selectors, host ports, tolerations, pod security sysctls, topology manager alignment, device availability. Failure sets the pod `Failed` with reasons such as `OutOfcpu`, `OutOfnvidia.com/gpu`, `NodeAffinity` or `TopologyAffinityError` (a classic cause of GPU pods failing after scheduling, when the Topology Manager `restricted/single-numa-node` policy cannot align devices).
2. **Cgroup hierarchy.** Computes the QoS class and creates the pod cgroup at `kubepods.slice/kubepods-<qos>.slice/kubepods-<qos>-pod<uid>.slice`, with pod-level limits if enabled.
3. **Pod directories** under `/var/lib/kubelet/pods/<uid>/`: `volumes/`, `plugins/`, `etc-hosts`, container directories.
4. **Volumes.** The volume manager waits until every volume is mounted. `emptyDir` becomes a directory or tmpfs; `configMap`, `secret`, `projected`, `downwardAPI` are tmpfs filled from the API. A PVC takes three steps: the attach/detach controller attaches the block device to the node. The kubelet calls CSI `NodeStageVolume` (format and mount at a global staging path); then `NodePublishVolume` bind-mounts it into the pod directory. `hostPath` only has its path checked. Until all succeed the pod stays `ContainerCreating` with `FailedMount` or `FailedAttachVolume` events.
5. **Pull secrets.** Resolves `imagePullSecrets`, ServiceAccount secrets and kubelet credential providers.
6. **Device plugin allocation.** For extended resources the device manager calls the plugin's `Allocate` RPC over its gRPC socket in `/var/lib/kubelet/device-plugins/`. The response lists env vars (`NVIDIA_VISIBLE_DEVICES=GPU-uuid...`), device nodes, mounts, annotations and CDI device names, merged into the CRI container config. The CPU manager's static policy assigns exclusive CPUs. The memory and topology managers choose NUMA nodes.
7. **Sandbox and containers.** Calls `RunPodSandbox` over CRI, then creates the containers.

A GPU pod that fails right after scheduling: check node admission first. The scheduler works from totals (free GPUs on a node). The kubelet works from the node's actual state when the pod arrives (which NUMA node each device is on, which CPUs are pinned). A pod can pass the first and fail the second.

### 4. Sandbox creation and networking

The sandbox is the front door and hallway: it gives the pod its network before any app container starts. The pause container holds that space open and app containers join it, so a container can restart without losing its IP. The containerd CRI plugin builds it in three steps:

1. Pulls the **pause** image if missing, creates sandbox metadata, the network namespace at `/var/run/netns/cni-<uuid>` and the pod cgroup scope, then starts the pause container with new network, IPC and UTS namespaces (PID optional).
2. Calls CNI `ADD` with the netns path and pod metadata (`K8S_POD_NAME`). A typical bridge/veth CNI creates a veth pair, moves one end into the pod netns as `eth0` and attaches the other to a host bridge (or leaves it routed). IPAM allocates the IP (host-local ranges, Calico block affinity, Cilium CRDs). The CNI adds routes and neighbour entries and programs iptables or eBPF for policy. Overlay CNIs set up VXLAN, Geneve or IP-in-IP tunnels per node; routed CNIs (Calico BGP, Cilium native routing) advertise pod CIDRs.
3. CNI returns the IPs. The sandbox is ready. `podIP` appears in status, and the kubelet creates `/etc/hosts` and `/etc/resolv.conf` (nameserver is the cluster DNS IP; search domains `ns.svc.cluster.local svc.cluster.local cluster.local`; `ndots:5`).

CNI failure shows `FailedCreatePodSandBox ... failed to set up sandbox container network`. Causes: missing CNI binary or config, exhausted IP pool, corrupted IPAM state, MTU or route conflicts, a CNI agent not yet started (nodes stay `NotReady` until it runs). Work outward from the node: config file in its directory, plugin binary present and executable, IP pool exhaustion, the agent that programs routes.

#### Creating the containers, and the pause sandbox in practice

Init containers run one after another, then app containers start together.

1. **Pull.** Per `imagePullPolicy` (`IfNotPresent`, `Always`, `Never`) the kubelet calls `PullImage` with credentials and reports `Pulling`/`Pulled` (with duration). containerd resolves tag to manifest or index to config to layers, downloads layers in parallel, resumes, verifies digests and unpacks into the overlayfs snapshotter. Large images dominate start time. `serializeImagePulls` defaults to `true` (one pull at a time per node); with `false`, `maxParallelImagePulls` controls concurrency. The kubelet also enforces `registryPullQPS/Burst`. 100 GPU nodes pulling 20 GB each is a registry and bandwidth problem.
2. **Create.** The CRI plugin builds the OCI runtime spec (`config.json`): process args, env, cwd, user, mounts (rootfs overlay, `/proc`, `/sys`, `/dev`, `/dev/shm`, volume bind mounts from `/var/lib/kubelet/pods/...`, `/etc/hosts`, `/etc/resolv.conf`, termination log). The container joins the sandbox's network, IPC and UTS namespaces and gets its own mount and PID namespaces unless shared. Its cgroup sits under the pod's, and limits become cgroup v2 files. The spec also covers capabilities, seccomp, AppArmor, SELinux, devices (`linux.devices` and cgroup device allow rules), annotations, CDI or NVIDIA edits.
3. **Start.** containerd launches the shim, which calls `runc create` (namespaces, `pivot_root` rootfs, cgroups, drop capabilities, seccomp), then `runc start` execs the entrypoint as PID 1 in the container's PID namespace, a child of the shim.
4. **Probes.** A post-start hook runs if defined; startup, readiness and liveness probes begin. Exec probes run through CRI `ExecSync` inside the container; HTTP, TCP and gRPC probes run from the node network to the pod IP. A readiness change updates `Ready`, and the EndpointSlice controller adds or removes the pod IP.

Inspect the artefacts on the node. If Kubernetes reports one thing and the kernel shows another, trust the kernel, which enforces the rules.

```bash
CTR=$(crictl ps --name trainer -q | head -1)
PID=$(crictl inspect $CTR | jq -r '.info.pid')
ls -l /proc/$PID/ns                                 # compare inode numbers with the pause container's PID: net/ipc/uts shared, pid/mnt separate
cat /proc/$PID/cgroup                               # 0::/kubepods.slice/kubepods-burstable.slice/kubepods-burstable-pod<uid>.slice/cri-containerd-<id>.scope
CG=/sys/fs/cgroup$(cut -d: -f3 /proc/$PID/cgroup)
cat $CG/memory.max $CG/cpu.max $CG/cpu.weight $CG/pids.max $CG/memory.current
cat $CG/cgroup.controllers; cat $CG/io.max 2>/dev/null
grep -E 'Cap(Inh|Prm|Eff|Bnd)|NoNewPrivs|Seccomp' /proc/$PID/status
cat /proc/$PID/mountinfo | head -30                 # overlay root, volume bind mounts, /dev/shm tmpfs
crictl inspect $CTR | jq '.info.runtimeSpec.linux.devices, .info.runtimeSpec.linux.resources.devices'
ls -l /proc/$PID/root/dev/nvidia*                   # GPU device nodes injected
```

The `net`, `ipc` and `uts` namespace inodes should match the pause container's; `pid` and `mnt` should differ.

### 5. Images and containers

Two checks matter during an incident. First, the pull result: a `Pulled` event with a long duration means a slow pull, not a broken one. Second, the image identity: the event names the image the node actually ran, so compare it with the tag you deployed. A digest mismatch means someone pushed over a tag.

### 6. Running state

The kubelet reports and decides. The kernel enforces. A container over its memory limit is handled by the kernel at once; node-wide memory shortage is handled by kubelet eviction.

- The node Lease is renewed every 10 s; node status is posted every 5 minutes or sooner on change; pod status is updated on change, in batches.
- cAdvisor (inside the kubelet) scrapes cgroup stats for `kubectl top` and metrics-server. The same numbers are served at `/stats/summary`.
- The runtime writes container stdout/stderr to `/var/log/pods/<ns>_<name>_<uid>/<container>/<restart>.log` in CRI format (`timestamp stream tag message`). The kubelet rotates with `containerLogMaxSize` and `containerLogMaxFiles`. `kubectl logs` goes API server to kubelet, which reads the file.
- **Memory:** a container breaking its memory cgroup limit gets processes killed by the kernel OOM killer (with `memory.oom.group`, the whole group). The kubelet sees `OOMKilled`. Node-wide pressure triggers kubelet eviction when a threshold is crossed (`memory.available<100Mi` hard; soft thresholds have a grace period); pods are ranked by QoS and usage over requests, and OOM score adjustments make BestEffort and over-request Burstable processes the preferred victims.
- Other kernel effects: CPU throttling in `cpu.stat` (`nr_throttled`). The memory cgroup charges page cache and tmpfs; `pids.max` limits fork bombs (set via `podPidsLimit`); node `fs.inotify` and fd limits; `conntrack` table size; NUMA locality; hugepages; IRQ and CPU isolation for latency-critical pods.

When a container exits and `restartPolicy` allows, the kubelet restarts it in the same sandbox (same network namespace and IP) with backoff. If the sandbox itself dies (pause killed, runtime restart) the kubelet recreates sandbox and containers, and the pod may get a new IP.

### 7. Termination

Think of a dinner party ending: new invitations stop, guests finish the last course (the grace period), then staff clear up. A stall at any stage holds up everything after it.

1. The deletion request sets `deletionTimestamp` and `deletionGracePeriodSeconds` (default 30 s, or `terminationGracePeriodSeconds`). The pod becomes `Terminating` (a status, not a phase).
2. In parallel, the EndpointSlice controller removes the pod from Service endpoints and kube-proxy or the CNI on every node eventually drops the rules. This is the race: connections can still arrive for a few seconds. Meanwhile the kubelet starts killing containers.
3. The kubelet runs `preStop` hooks (counted against the grace period), sends `SIGTERM` to each container's PID 1, waits, then `SIGKILL`. PID 1 in a PID namespace ignores signals with no handler, so an app that does not handle SIGTERM waits for SIGKILL: the "pod takes 30 s to die" symptom.
4. The runtime stops containers and tears down the sandbox. CNI DEL releases the IP, deletes the veth and routes and removes policy. The kubelet unmounts volumes with CSI `NodeUnpublishVolume`, then `NodeUnstage` and detach once unused, deletes the pod cgroup and directories, releases device-plugin allocations and CPU-manager reservations.
5. The kubelet reports final status and sends DELETE with grace 0, removing the Pod from etcd. Owners see it and create replacements.

Reasons a pod sticks in `Terminating`: unresponsive or partitioned kubelet (stays until the node returns or is deleted). A finalizer (rare); processes in `D` state on a hung NFS or CSI mount. A volume failing to unmount (`Device or resource busy`). A hung runtime shim; failed CNI DEL. A `preStop` hook running past the grace period. It is a line of dominoes: find the first one still standing. Do not use `--force --grace-period=0` on StatefulSet pods or RWO-volume pods unless certain the node cannot still run them (split brain, data corruption).

Who pulled the trigger: API-initiated eviction (Eviction subresource, respects PodDisruptionBudgets; drain and the autoscaler use it); node-pressure eviction (kubelet-initiated, ignores PDBs); preemption (scheduler deletes lower-priority pods for a higher-priority one); plain deletion. All end in graceful termination, so the recorded reason matters when investigating. Training jobs should treat SIGTERM as "checkpoint now", with a grace period set from a measured checkpoint time plus margin, not a guess.

### 8. Debugging by lifecycle stage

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

### 9. Common mistakes

Each maps to a stage above.

- Assuming `Pending` always means scheduling (it also covers image pulls, volume mounts, init containers); checking only `kubectl logs` when the container never started instead of events and kubelet/runtime logs.
- Confusing readiness with liveness (killing slow-starting pods); forgetting the endpoint-removal race; ignoring SIGTERM or grace periods too short for checkpoints.
- Force-deleting pods with attached RWO volumes or StatefulSet pods.
- Forgetting tmpfs, `/dev/shm` and page cache in memory limits.
- Overlooking CNI IPAM exhaustion and conntrack limits at scale.
- Treating GPU allocation as magic: when a container cannot see its GPU, check device plugin health, runtime configuration and cgroup device filters.
- Serial image pulls and CSI attaches at scale without pre-staging. A rollout multiplies every delay: a hundred pods waiting at once can saturate the registry and storage, so pre-staging belongs in the rollout plan.

### 10. Interview angles

Name the stage first, then the component that owns it.

- "Describe everything that happens from `kubectl apply -f pod.yaml` until the process runs."
- "What does the kubelet do in its sync loop? What is PLEG?"
- "How is the pod network namespace created and wired? When is CNI called?"
- "How does the NVIDIA device plugin give a pod a GPU? What stops another pod from using it?"
- "How is a memory limit enforced? What happens at OOM? What is evicted vs OOM-killed?"
- "Walk through pod termination. Why do pods drop traffic during rolling updates, and how do you fix it?"
- "A pod is stuck in ContainerCreating. How do you find out why?"
- "How do you measure and reduce pod startup time for large images?"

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

### Checkpoint questions (20)

<details>
<summary>1. Why can a Pod stay in `Pending` even after `kube-scheduler` has bound it (`PodScheduled=True`)?</summary>

`phase: Pending` lasts until every init container has finished and every app container has been created with at least one running. A scheduled Pod can still be waiting for CSI attachment or mounts, CNI sandbox creation, a 25 GB image pull (`Pulling`) or a long `initContainers` step. The container state reads `Waiting: ContainerCreating` or `Init:0/1`.
</details>

<details>
<summary>2. What causes a Pod that passed `kube-scheduler` to fail immediately on the node with `TopologyAffinityError`?</summary>

The scheduler checks node-level sums (allocatable CPUs, memory, total `nvidia.com/gpu`) but not per-NUMA allocation state. With the Topology Manager on `restricted` or `single-numa-node`, the kubelet checks at node admission that the requested GPUs, RDMA NICs and exclusive CPUs can come from one NUMA node. If fragmentation from existing pods makes that impossible, it rejects the Pod with `TopologyAffinityError`.
</details>

<details>
<summary>3. With `ls -l /proc/$PID/ns` on the `pause` and `trainer` containers of one Pod, which namespace inodes match and which differ?</summary>

Identical: `net` (same IP, ports, routing table), `ipc`, `uts` (hostname), `cgroup`, and the user namespace if enabled. Different: `mnt` (each container has its own overlayfs root and bind mounts) and `pid` by default; `pid` is shared (including with `pause`) only with `shareProcessNamespace: true`.
</details>

<details>
<summary>4. Walk through the two-step CSI volume mount (`NodeStageVolume` then `NodePublishVolume`).</summary>

After the `attachdetach` controller attaches the disk through a `VolumeAttachment`:
1. **`NodeStageVolume`** runs once per volume per node. The CSI node plugin formats the device on first use and mounts it at a node-global staging dir (`/var/lib/kubelet/plugins/kubernetes.io/csi/.../globalmount`), so several pods on the node can use one device mount.
2. **`NodePublishVolume`** runs once per pod. It bind-mounts from the staging path into `/var/lib/kubelet/pods/<pod-uid>/volumes/kubernetes.io~csi/<pvc-name>/mount`, and `runc` bind-mounts that into the container's mount namespace.
</details>

<details>
<summary>5. What environment variables and stdin does `containerd` pass to the CNI plugin during `RunPodSandbox`, and what does CNI return?</summary>

It runs `/opt/cni/bin/<plugin>` with the JSON network config from `/etc/cni/net.d/` (`05-cilium.conf`, `10-calico.conflist`) on stdin and sets `CNI_COMMAND=ADD` (or `DEL`), `CNI_CONTAINERID=<sandbox-id>`, `CNI_NETNS=/var/run/netns/cni-<uuid>`, `CNI_IFNAME=eth0`, `CNI_PATH=/opt/cni/bin`, `CNI_ARGS="K8S_POD_NAMESPACE=...;K8S_POD_NAME=...;K8S_POD_INFRA_CONTAINER_ID=..."`. The CNI wires the veth pair or eBPF programs, calls IPAM, and prints a JSON result to stdout: `cniVersion`, `interfaces`, `ips` (Pod CIDR and gateway), `routes`, `dns`.
</details>

<details>
<summary>6. Why does the kubelet generate `/etc/hosts` and `/etc/resolv.conf` per Pod, and what does `ndots:5` mean?</summary>

All containers share one network namespace and hostname, so the kubelet writes `/var/lib/kubelet/pods/<uid>/etc-hosts` and a shared `resolv.conf` bind-mounted into each container:

```text
nameserver 10.96.0.10
search team-a.svc.cluster.local svc.cluster.local cluster.local
options ndots:5
```

`ndots:5` means any name with fewer than 5 dots (`redis`, `qdrant.data`) is tried against the `search` domains first (`qdrant.data.team-a.svc.cluster.local`, `qdrant.data.svc.cluster.local`) before being queried as an absolute external FQDN.
</details>

<details>
<summary>7. How does the kubelet allocate specific GPUs to a Pod, and what two kernel mechanisms stop a container with 2 GPUs from accessing the other 6?</summary>

1. During `syncPod` the Device Manager calls `Allocate` on the NVIDIA device plugin's socket (`/var/lib/kubelet/device-plugins/nvidia-gpu.sock`), which returns the UUIDs or CDI IDs of 2 free GPUs.
2. When containerd and the NVIDIA runtime or CDI create the container:
   - **Mount namespace:** only `/dev/nvidia0`, `/dev/nvidia1`, `/dev/nvidiactl` and `/dev/nvidia-uvm` exist under `/proc/$PID/root/dev/`; `/dev/nvidia2..7` do not.
   - **cgroup v2 eBPF device controller:** a program on the container's cgroup rejects `open()` on the device numbers for GPUs `2..7`, even if a process calls `mknod`.
</details>

<details>
<summary>8. What is the kubelet `PodResourcesLister` socket, and why does `dcgm-exporter` need it?</summary>

`/var/lib/kubelet/pod-resources/kubelet.sock` is the kubelet's local, read-only gRPC interface. GPU metrics (`DCGM_FI_DEV_GPU_UTIL`, temperature, XID errors, NVLink bandwidth) are indexed by GPU UUID or minor number, and the driver knows nothing about Pods. `dcgm-exporter` calls `List` to learn which `(namespace, pod_name, container_name)` owns each GPU and adds `pod`, `namespace` and `container` labels to every metric series.
</details>

> **dcgm-exporter 4.9.0 version note.** dcgm-exporter 4.9.0 (2026-11-06) renamed many default metrics and changed some units. For example `DCGM_FI_DEV_GPU_UTIL` (percent) became `DCGM_FI_DEV_GPU_UTIL_RATIO` (0 to 1), and `DCGM_FI_DEV_FB_USED` (MiB) became `DCGM_FI_DEV_FB_USED_BYTES`. The metric names in this chapter are the 4.8.x names. On a 4.9.0 exporter, use that release's full metric mapping, and change thresholds together with the unit.

<details>
<summary>9. Why does pulling one 25 GB image block all other image pulls on the same node, and what setting controls it?</summary>

`KubeletConfiguration.serializeImagePulls` defaults to `true`, so only one `PullImage` call runs at a time per node. While a 25 GB PyTorch image pulls for 3 minutes, even a tiny `busybox` or monitoring pod waits in `PodInitializing` or `ContainerCreating`. On fast NVMe nodes set `serializeImagePulls: false` and `maxParallelImagePulls: 4` (3-5 concurrent pulls).
</details>

<details>
<summary>10. How does the kubelet run `exec` probes vs `httpGet`/`tcpSocket`/`grpc` probes, and what CNI firewall rule does this require?</summary>

- **`exec`:** CRI `ExecSync` through containerd. The shim and `runc` run the command inside the container's namespaces and cgroups. Frequent heavy exec probes consume the container's CPU, memory and PIDs.
- **`httpGet`/`tcpSocket`/`grpc`:** the kubelet, in the host network namespace, connects from the node IP to `<podIP>:<port>`. Every CNI and `NetworkPolicy` implementation must allow traffic from the local node into all Pods on it; otherwise a `default-deny-ingress` policy blocks the kubelet's probes and healthy Pods fail liveness and readiness.
</details>

<details>
<summary>11. With `cgroupDriver: systemd` and cgroup v2, what is the path for a `Burstable` container, and which files record CPU throttling and OOM kills?</summary>

`/sys/fs/cgroup/kubepods.slice/kubepods-burstable.slice/kubepods-burstable-pod<pod_uid_with_underscores>.slice/cri-containerd-<container_id>.scope/`. Inside: `cpu.max` (CFS quota and period, `400000 100000` = 4 CPUs), `cpu.weight` (shares), `cpu.stat` (`nr_periods`, `nr_throttled`, `throttled_usec`), `memory.max` (hard RAM limit), `memory.current` (RAM, tmpfs, page cache) and `memory.events` (`oom`, `oom_kill` counters).
</details>

<details>
<summary>12. What is the difference between a kernel cgroup OOM kill (`OOMKilled`, 137) and a kubelet node-pressure eviction (`Evicted`)?</summary>

- **Kernel OOM kill:** synchronous in the kernel when `memory.current` reaches the container's `memory.max` (from `limits.memory`), or when the host runs out of physical memory. `SIGKILL` (137). The kubelet restarts the container in place if `restartPolicy` allows.
- **Node-pressure eviction:** started in user space by the kubelet's eviction manager when node-wide memory or disk drops below `evictionHard` (`memory.available < 100Mi`, `nodefs.available < 10%`). Order: `BestEffort`, then `Burstable` over requests, then `Guaranteed`. The whole Pod fails with `Reason: Evicted` and the owning controller reschedules it on a healthier node.
</details>

<details>
<summary>13. What is the difference between `kubelet_pod_start_duration_seconds` and `kubelet_pod_start_sli_duration_seconds`?</summary>

- **`kubelet_pod_start_duration_seconds`:** total node wall-clock time from the kubelet first seeing the bound Pod until all regular containers run, including image pull.
- **`kubelet_pod_start_sli_duration_seconds`:** the SIG-Scalability Pod Startup SLI, which excludes image pull and init container runtime, so teams can measure pure kubelet, CRI, CNI and volume mount overhead whether the image is 20 MB or 25 GB.
</details>

<details>
<summary>14. When a container crashes and the kubelet restarts it, does the Pod get a new IP?</summary>

No. The network namespace, `eth0` and IP belong to the `pause` sandbox. The kubelet runs `CreateContainer` and `StartContainer` inside the existing sandbox (RESTARTS goes `0` to `1`), so IP and volumes stay. A new IP appears only if the `pause` sandbox itself is killed or recreated.
</details>

<details>
<summary>15. Why does a container with a shell-script entrypoint or a bare process with no `SIGTERM` handler always take exactly 30 seconds to terminate?</summary>

PID 1 in a PID namespace gets special treatment: the kernel ignores signals such as `SIGTERM` or `SIGINT` sent to it unless it registered a handler. With `/bin/sh` or a handler-less process as PID 1, nothing happens for the whole `terminationGracePeriodSeconds` (default 30 s); at T+30 s the kubelet sends `SIGKILL`, which is never ignored.
</details>

<details>
<summary>16. Why can a Pod stay `Terminating` even AFTER the kubelet has sent `SIGKILL`?</summary>

A process in uninterruptible I/O sleep (`TASK_UNINTERRUPTIBLE`, `D` state in `ps`) cannot handle any signal including `SIGKILL`. Typical cause: a hung NFS, Lustre or Ceph mount whose server is unreachable. The process cannot exit until the I/O call returns or times out, so `runc` cannot destroy the cgroup and CSI cannot unmount the busy volume (`EBUSY`). The Pod stays `Terminating` until the storage recovers or the node is rebooted.
</details>

<details>
<summary>17. Compare API-initiated eviction, kubelet node-pressure eviction and scheduler preemption: which respect `PodDisruptionBudget`?</summary>

- **API-initiated eviction** (`POST .../pods/<name>/eviction`; `kubectl drain`, Cluster Autoscaler, Karpenter) strictly enforces PDBs; one that would break `minAvailable`/`maxUnavailable` is rejected with `429 Too Many Requests`.
- **Kubelet node-pressure eviction** (`memory.available < 100Mi`, `nodefs.available < 10%`) does not respect PDBs. The node must shed load at once.
- **Scheduler preemption** respects PDBs best-effort: it prefers victims that do not break a budget but will still preempt a protected Pod if no other feasible node exists.
</details>

<details>
<summary>18. What is `spec.readinessGates` on a Pod, and when is it used?</summary>

Even when all containers pass readiness (`ContainersReady=True`), an external load balancer (AWS ALB, GCP NEG controllers register Pod IPs directly in cloud target groups) may need 10-20 s to register the IP and pass health checks. A `readinessGates` entry such as `conditionType: target-health.alb.ingress.k8s.aws/...` keeps `Ready` false, and so stops a rolling update from terminating old Pods, until the external controller patches that custom condition to `True` in `pod.status.conditions`.
</details>

<details>
<summary>19. How do you find the host-side `veth` for a Pod's `eth0`?</summary>

1. Get the container PID: `PID=$(crictl inspect $CTR | jq -r '.info.pid')`.
2. In its network namespace read the peer index: `nsenter -t $PID -n ip link show eth0` gives `2: eth0@if47: <BROADCAST,MULTICAST,UP,LOWER_UP> ...`.
3. On the host: `ip link | grep '^47:'` gives `47: cali8a9b1c2d@if2` (or a `veth...`/`lxc...` name). Then `tcpdump -i cali8a9b1c2d -nn` captures only that Pod's traffic.
</details>

<details>
<summary>20. Summarize the six highest-impact optimizations to cut 64-node GPU Pod startup from 12 minutes to under 90 seconds.</summary>

1. **Eliminate cold registry pull storms:** local pull-through cache with P2P distribution (`Spegel`, `Dragonfly`) or a lazy-pulling snapshotter (`SOCI`, `eStargz`); pre-pull base images with a DaemonSet.
2. **Parallel image pulls on NVMe nodes:** `serializeImagePulls: false`, `maxParallelImagePulls: 4`, `/var/lib/containerd` on dedicated PCIe Gen4/Gen5 NVMe.
3. **Avoid slow cloud block-volume attaches (`FailedAttachVolume`)** for scratch and weights: read weights from a pre-mounted parallel filesystem (Lustre, WEKA, VAST) or a local NVMe `emptyDir` cache, not 64 EBS/PD volumes at job start.
4. **`fsGroupChangePolicy: OnRootMismatch`** to skip `chown -R` over millions of dataset files.
5. **Lightweight `initContainers`:** never download 100 GB datasets in one on every boot.
6. **Tune `startupProbe` `periodSeconds`** (`2`-`5s`) so readiness flips as soon as the server initializes.
</details>

## 5.9 The kubelet and the node: CRI, cgroups, QoS classes, probes and eviction

### Basics before you start

In simple words, the kubelet is the agent on each worker node. It runs the pods assigned to its node, reports the node's health to the control plane, and enforces limits on the node. The Linux features it uses are the same ones you saw in the previous part.

- Capacity and allocatable. Capacity is what the node has. Allocatable is what is left for pods after the node reserves some for itself. The scheduler places pods using allocatable.
- Reserved resources. CPU and memory set aside for the kubelet, the container runtime and the operating system, so pods cannot starve them.
- Node conditions. Flags on a node's status, such as `Ready`, `MemoryPressure`, `DiskPressure`, `PIDPressure` and `NetworkUnavailable`. A node that is not Ready stops receiving new pods.
- cgroup v2. The Linux control-group tree. Each pod and container gets a folder with files such as `memory.max` and `cpu.max`.
- OOM score. A number the kernel uses to choose which process to kill first when memory runs out. The QoS class sets the starting value.
- Probe handlers. `exec` runs a command in the container. `httpGet` asks a URL for a 2xx or 3xx answer. `tcpSocket` checks that a port accepts a connection. `grpc` calls the gRPC health check.
- Eviction threshold. A line such as 100 MiB of free memory. Below it, the kubelet starts stopping pods on the node.
- Lease. A small heartbeat object that the kubelet updates every few seconds. The control plane uses it to know that a node is alive.
- crictl and journal logs. `crictl` lists containers on the node through the runtime. `journalctl -u kubelet` reads the kubelet's system log.

A tiny example: a node has 64 GiB of RAM, and the reservations leave 56 GiB allocatable for pods. A new pod that asks for 60 GiB stays Pending, even though the machine has free memory, because the scheduler works from allocatable.

### 1. What the kubelet does

The kubelet is a hub. Pods reach the node from three sources (mostly the API server, watched for pods whose `spec.nodeName` is this node). The pod manager merges the sources and hands each pod to a worker that drives volumes, resource managers, the container runtime through CRI, and probes. Nothing on the node reaches a pod except through this hub, so the kubelet is the first place to look when a pod behaves strangely.

Its jobs: register the Node (labels, capacity, allocatable, conditions, addresses, daemon endpoints); run assigned pods through CRI and manage their cgroups and QoS; mount volumes, run probes, report status; garbage-collect containers, images and logs; enforce eviction under pressure; expose metrics and APIs; handle graceful node shutdown; rotate its client and serving certificates.

Set behaviour in a `KubeletConfiguration` file (`--config`; kubeadm writes `/var/lib/kubelet/config.yaml` and keeps a cluster copy in ConfigMap `kube-system/kubelet-config`). Per-node overrides come via `--config`, drop-ins in `/etc/kubernetes/kubelet.conf.d/*.conf` (newer releases) and `KUBELET_EXTRA_ARGS`. Dynamic kubelet config was removed, so roll changes out with restarts. Inspect the live config: `kubectl get --raw "/api/v1/nodes/<node>/proxy/configz" | jq .kubeletconfig`. A file can be reviewed in a pull request, diffed between nodes and versioned; flags scatter across unit files and drift.

Drain the node before restarting the kubelet for any change that disrupts running pods.

### 2. cgroups, QoS and node allocatable

#### The hierarchy (cgroup v2, systemd driver)

```text
/sys/fs/cgroup/
├── system.slice/                        # OS services incl. kubelet.service, containerd.service
├── kubepods.slice/                      # all pods; memory.max = node allocatable for pods
│   ├── kubepods-pod<uid>.slice/         # Guaranteed pods (directly under kubepods)
│   │   └── cri-containerd-<id>.scope    # container
│   ├── kubepods-burstable.slice/
│   │   └── kubepods-burstable-pod<uid>.slice/...
│   └── kubepods-besteffort.slice/
│       └── kubepods-besteffort-pod<uid>.slice/...
└── user.slice/
```

With `cgroupsPerQOS` on, the kubelet builds `kubepods` and the QoS sub-slices, gives each pod a CPU weight proportional to requests (`cpu.weight`) and enforces the **node allocatable** limit on `kubepods`. Non-Guaranteed pods get pod-level limits equal to the sum of container limits. With cgroup v2 and MemoryQoS, `memory.min/memory.high` give soft protection and throttling before hard limits (check your release). The path to a pod's cgroup tells you its class immediately.

#### Node capacity and allocatable

The scheduler places pods against allocatable, not capacity. Reservations too big make the node look full while half empty for pods; too small and the node accepts more than system daemons tolerate, and the daemons suffer first.

```text
Capacity (reported by kubelet: cpu, memory, ephemeral-storage, pods, hugepages-*, extended resources)
  − kube-reserved (kubelet, container runtime, node problem detector)
  − system-reserved (sshd, udev, systemd, other OS daemons)
  − eviction-threshold (hard)
  = Allocatable   ← what the scheduler uses for pod requests
```

`kubectl describe node` shows Capacity, Allocatable and Allocated resources (sum of requests and limits). Reserve generously on GPU nodes: DCGM, the device plugin, CNI agents, log shippers, storage clients and the GPU driver stack all need CPU and memory. An unreserved node can die oddly: the kernel OOM killer may take out kubelet or containerd, or SSH stops responding.

`enforceNodeAllocatable: ["pods"]` is the default and enforces only the pods limit. Enforcing `system-reserved` or `kube-reserved` needs dedicated cgroups and carefully sized values. A wall set too low kills the daemons. Measure first: run with enforcement off, watch what daemons use under load, set the reservation a margin above peak, then enforce and watch again.

#### QoS recap

QoS decides cgroup placement, OOM score and eviction order. The kernel OOM killer picks by `oom_score`, which includes `oom_score_adj`: -997 for Guaranteed, 1000 for BestEffort, Burstable between (proportional to request and capacity); critical kubelet and runtime processes have -999. Unprotected system daemons can still be killed if memory runs out outside the pods cgroup.

#### CPU limits and throttling in multithreaded code

A CPU limit is a budget that refreshes every period. A 1-CPU limit gives 100 ms of CPU time per 100 ms period regardless of thread count; 5 busy threads can spend it in 20 ms and the container is throttled for the remaining 80 ms even if the node has idle CPU. The average looks fine but tail latency grows. Test latency under load before shipping a low CPU limit on a multithreaded service.

### 3. Resource managers: CPU, memory, topology, devices

#### CPU Manager

Two policies matter for AI nodes. `none` (default): pods share all CPUs through CFS and limits cause throttling (a shared kitchen). `static`: a Guaranteed pod requesting integer CPUs gets exclusive cores (a private stove): the kubelet removes those cores from the shared pool and pins the pod with `cpuset`. For AI that means no CFS throttling, no cache or scheduler noise for data-loading threads, NUMA-local placement and deterministic inference latency.

`static` needs Guaranteed QoS, integer CPU requests and reserved CPUs (`reservedSystemCPUs`, or CPU in `kubeReserved/systemReserved`). Policy options: `full-pcpus-only` (avoids sharing hyperthread siblings), `distribute-cpus-across-numa`, `align-by-socket`. Changing the policy means draining the node and deleting `/var/lib/kubelet/cpu_manager_state`. Burstable and BestEffort containers and non-integer requests use the shared pool. Use `static` where workloads are Guaranteed pods with whole-core requests.

#### GPU device plugin on the node

The device plugin is the bridge between a GPU and the kubelet. It starts as a DaemonSet, registers with the kubelet over a Unix socket, and streams the list of GPUs with their health. When a pod needs a GPU, the kubelet calls `Allocate`, and the plugin returns the environment variables, device paths or CDI names that let the container see exactly those GPUs. The scheduler works from the counts the plugin reports, so a GPU that the plugin marks Unhealthy disappears from allocatable.

A node with GPUs but zero allocatable `nvidia.com/gpu` almost always means the plugin is not running, cannot reach the kubelet socket, or has marked every GPU unhealthy. Check the plugin pod on that node first, then the kubelet device-plugin directory, then the GPU health events.

### 4. Probes

A container can be up but still loading its model, so a check on its port means nothing yet. Three probes, each a different question with a different consequence:

| Probe | Question | On failure |
|---|---|---|
| **startupProbe** | Has the app finished starting? (disables the others until it succeeds) | Container killed and restarted per restartPolicy after `failureThreshold` |
| **readinessProbe** | Can it serve traffic now? | Pod marked NotReady; removed from Service endpoints; not restarted |
| **livenessProbe** | Is it stuck? | Container killed and restarted |

Handlers: `exec` (exit 0 = success), `httpGet` (2xx/3xx), `tcpSocket`, `grpc` (gRPC health protocol). Timing: `initialDelaySeconds`; defaults `periodSeconds` 10, `timeoutSeconds` 1, `failureThreshold` 3; also `successThreshold`; `terminationGracePeriodSeconds` as a probe-level override for liveness kills.

HTTP, TCP and gRPC probes come from the kubelet on the node to the pod IP, so NetworkPolicy and host firewalls must allow node-to-pod traffic. `exec` probes run through CRI and fork a process each time, which is expensive at high frequency and in minimal images; avoid shell-heavy probes.

- **Startup:** allowed time is `failureThreshold × periodSeconds` (defaults give 30 s). Use a longer window for LLM weight loading, CUDA graph capture or big indexing, so a slow start is not a liveness kill loop.
- **Liveness:** local and cheap; check the process is not deadlocked, never external dependencies (a database outage must not restart every app pod). For stateful or long-running training workers consider omitting liveness, since restarts are destructive.
- **Readiness:** pass only when the model is loaded and a tiny inference works; flip to not-ready during graceful shutdown or drain; keep it cheap. The default 1 s timeout is often too short on busy nodes, and CFS throttling can fail the probes of healthy CPU-limited pods, so set a realistic `timeoutSeconds`. Too early sends traffic to a server that cannot answer; too strict takes a working server out of rotation.

Probe results appear in events (`Unhealthy: Readiness probe failed: ...`) and the `prober_probe_total` metric. **Readiness gates** (`readinessGates`) let external controllers add conditions that must be true, such as cloud LB registration.

A readiness failure is the one most likely to look like "the service is down" while the pod is Running. The events say `Readiness probe failed` with the HTTP code or the timeout, and the Service endpoints list no address for that pod.

### 5. Node-pressure eviction

The eviction manager reads node signals from cAdvisor and cgroup stats on the housekeeping cycle (about every 10 s) and compares them with thresholds. `evictionPressureTransitionPeriod` (5 min default) is not sampling; it is how long the node waits after a signal recovers before clearing the pressure condition. A slow climb gives many samples to notice the trend, and soft thresholds let it act before urgency; hence soft and hard lines.

| Signal | Meaning |
|---|---|
| `memory.available` | `capacity − working set` on the node (excluding reclaimable page cache accounted into inactive file) |
| `nodefs.available`, `nodefs.inodesFree` | Root filesystem (kubelet dir, logs, emptyDir) free space/inodes |
| `imagefs.available`, `imagefs.inodesFree` | Container image/writable layer filesystem (if separate) |
| `containerfs.*` | Newer split for container writable layers |
| `pid.available` | PIDs left |

Hard thresholds evict immediately (grace 0, a `SIGKILL`-like short grace). Soft thresholds need the condition to persist for `evictionSoftGracePeriod` and the pod uses its grace period, up to `evictionMaxPodGracePeriod`. The kubelet tries to reclaim first (on low disk it garbage-collects dead containers and unused images) and sets `MemoryPressure`, `DiskPressure`, `PIDPressure`; taints such as `node.kubernetes.io/memory-pressure:NoSchedule` keep new pods off.

For memory, victims are ordered: pods whose usage exceeds requests first (BestEffort counts as request 0), then lower priority, then furthest over request. For disk pressure: ephemeral storage usage over request, then priority. Guaranteed pods go last, only if system daemons are the problem. Evicted pods end `Failed` with reason `Evicted` and controllers recreate them elsewhere. Pods with `system-node-critical`/`system-cluster-critical` priority and static pods are protected. Pods over their request have borrowed memory they never reserved, so they return it first.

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

### 6. Node status, leases and failure behaviour

When a node stops answering, the control plane decides whether it is gone and how long to wait before moving its pods. The grace periods trade patience against recovery speed.

The kubelet renews Lease `kube-node-lease/<node>` every `nodeLeaseDurationSeconds/4` (10 s, cheap) and updates `Node.status` on change or every `nodeStatusReportFrequency` (5 min). The node controller waits `--node-monitor-grace-period` after the last lease or status update, then marks the node `Ready=Unknown` (40 s in older releases, 50 s in recent kube-controller-manager references; check your version).

Node conditions: `Ready`, `MemoryPressure`, `DiskPressure`, `PIDPressure`, `NetworkUnavailable`; node-problem-detector adds `KernelDeadlock`, `GPUXidError` and similar, which remediation controllers act on.

| Condition | True means | First check |
|---|---|---|
| `Ready` | Kubelet is reporting and the runtime and network are healthy | `systemctl status kubelet`, `crictl info` |
| `MemoryPressure` | Node memory is below the eviction threshold | Pod memory usage vs requests, `memory.available` |
| `DiskPressure` | Root or image filesystem is below its threshold | `df -h`, `df -i`, large logs and images |
| `PIDPressure` | Too few PIDs left on the node | Processes per pod, `pids.max`, fork loops |
| `NetworkUnavailable` | The CNI has not set up the node network | CNI agent pod on that node, CNI config directory |

The node lifecycle controller adds taints itself: `node.kubernetes.io/not-ready` and `unreachable` (NoExecute, default 300 s toleration), `memory-pressure`, `disk-pressure`, `pid-pressure`, `network-unavailable`, `unschedulable` (applied by a cordon). For GPU jobs needing fast recovery shorten `tolerationSeconds`; for stateful workloads consider longer values or manual fencing.

On systemd hosts the kubelet takes a shutdown inhibitor lock (`shutdownGracePeriod`). On shutdown it terminates pods in priority order (regular first, critical last) within that budget, then updates node status. With draining before maintenance this avoids abrupt SIGKILLs of training pods during reboots. For a non-graceful shutdown apply `node.kubernetes.io/out-of-service` after confirming the node is down so StatefulSet pods and volumes can move.

A kubelet restart does not restart containers: it reconciles from runtime state and checkpointed manager states persist (`cpu_manager_state`, the device checkpoint, the memory manager state). A down kubelet does not mean down pods. A NotReady node triggers evictions only after the toleration period; while the kubelet is down there are no probes, log rotation or volume operations. Decide how long each workload should tolerate NotReady before its pods move.

### 7. Working on the node with crictl and the logs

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

### 8. Troubleshooting guide

Symptom, likely cause, where to confirm. Several rows share a root cause (probes and throttling), so confirming one often explains others.

| Symptom | Likely cause | Where to look |
|---|---|---|
| Node `NotReady` | Kubelet down/cert expired/runtime down/network | `systemctl status kubelet`, `journalctl -u kubelet`, `kubectl describe node` conditions, `crictl info` |
| `PLEG is not healthy` | Runtime slow/overloaded (many containers, disk IO) or kernel issue | PLEG metrics, containerd CPU/IO, `crictl ps` latency |
| Kubelet crash loop on start | Swap on, cgroup driver mismatch, invalid config, `protectKernelDefaults` sysctl mismatch, cpu manager state mismatch | kubelet journal first lines |
| `TopologyAffinityError` | Topology manager policy cannot align | pod events, policy and device NUMA info, `numactl -H`, `nvidia-smi topo -m` |
| CPU manager state error after changing policy | Stale state file | drain node, remove `cpu_manager_state`, restart |
| Pods evicted with `The node was low on resource: memory` | Memory pressure beyond thresholds, over-request pods | `kubectl describe pod`, node events, kubelet eviction logs, node `memory.available` |
| Pods OOMKilled while node has free memory | Container limit reached (cgroup) | `kubectl describe`, `memory.events`, shm/page cache |
| Node unresponsive/SSH hangs under load | No system reserved, kernel OOM, CPU starvation | reservations, `dmesg`, `systemd-cgtop` |
| Disk pressure, image GC thrash | Small image disk, large images, logs | `df -h`, `crictl imagefsinfo`, log sizes, thresholds |
| Probes failing intermittently | CPU throttling, short timeouts, NetworkPolicy blocking node to pod | `cpu.stat`, probe events, policy |
| `kubectl logs/exec` fails TLS | Serving CSR unapproved | `kubectl get csr`, approve |
| Pods Pending on node with free GPUs | Device plugin not registered/unhealthy, allocatable 0 | `kubectl describe node`, plugin logs, kubelet device-plugin dir |
| Containers can't see GPUs after kubelet/plugin restart | Plugin restart without kubelet resync; runtime hook mis-config | restart order, `ListAndWatch` logs, checkpoint file |
| Time to start high | Serial image pulls, slow CSI, CNI | see the pod startup timeline in the life-of-a-pod part |

When a node turns NotReady, start with the kubelet journal.

### 9. Common mistakes

- GPU nodes with no reserved resources and tiny eviction thresholds (surprise kernel OOM).
- `static` CPU manager without Guaranteed integer-CPU pods (no effect); switching policies without draining and removing the state file.
- `single-numa-node` for pods needing all 8 GPUs (guaranteed admission failures).
- Liveness probes calling external dependencies; no startup probe for slow model loads; 1 s timeouts on throttled pods.
- Assuming evictions respect PDBs (node-pressure eviction is not API eviction).
- Image GC repeatedly deleting large ML images; tiny image disks; chatty training logs filling disks without tuned rotation.
- Broad `nodes/proxy` RBAC; anonymous or read-only kubelet ports left on; unapproved kubelet serving CSRs letting certificates expire.
- Changing kubelet config on all nodes at once without canaries; catch mistakes on one canary node, not the whole GPU pool.

### 10. Interview angles

- "What does the kubelet do? Walk through its main loops and managers."
- "How is node allocatable computed? Why reserve resources?"
- "Explain QoS classes, OOM scores and eviction."
- "What is the difference between kernel OOM kill, node-pressure eviction and API eviction?"
- "What do the CPU, Memory and Topology Managers do? When would you use `static` and `single-numa-node` for AI?"
- "How do probes work and what are common mistakes?"
- "What happens when a node loses network connectivity to the control plane?"
- "How would you tune kubelet for an 8-GPU training node versus a 1-GPU inference node?"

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

Situation: a GPU job has been Pending for twenty minutes. Its events show nothing new. Other team's jobs run without trouble.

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

### Checkpoint questions (20)

<details>
<summary>1. How do you inspect the live `KubeletConfiguration` on a worker node from `kubectl`?</summary>

Through the node's `/configz` endpoint via the API server proxy:

```bash
kubectl get --raw "/api/v1/nodes/<node-name>/proxy/configz" | jq .kubeletconfig
```

The output is the merged configuration active in that kubelet's memory now.
</details>

<details>
<summary>2. What does `protectKernelDefaults: true` do?</summary>

The kubelet refuses to start if a kernel sysctl differs from its expected values: `vm.overcommit_memory = 1`, `vm.panic_on_oom = 0`, `kernel.panic = 10`, `kernel.panic_on_oops = 1`, `kernel.keys.root_maxkeys = 1000000`, `kernel.keys.root_maxbytes = 25000000`. It does not change them at runtime; manage them at node bootstrap (Ansible, Packer). It supports CIS Kubernetes Benchmark compliance.
</details>

<details>
<summary>3. Where are `Guaranteed`, `Burstable` and `BestEffort` Pods placed under `/sys/fs/cgroup/kubepods.slice` with `cgroupsPerQOS: true` and `cgroupDriver: systemd`?</summary>

- **Guaranteed:** directly under `kubepods.slice/kubepods-pod<uid>.slice/cri-containerd-<id>.scope`.
- **Burstable:** `kubepods.slice/kubepods-burstable.slice/kubepods-burstable-pod<uid>.slice/...`.
- **BestEffort:** `kubepods.slice/kubepods-besteffort.slice/kubepods-besteffort-pod<uid>.slice/...`.

`kubepods.slice` has `memory.max` set to node **Allocatable** memory, so with `enforceNodeAllocatable: ["pods"]` user Pods combined cannot encroach on `kubeReserved`, `systemReserved` and `evictionHard`.
</details>

<details>
<summary>4. Why prefer `reservedSystemCPUs: "0-3"` over `kubeReserved.cpu` + `systemReserved.cpu` with `cpuManagerPolicy: static` on a GPU node?</summary>

With `static`, the kubelet must know which physical cores stay in the shared pool, keeping `Guaranteed` Pods off the cores that run the kubelet, containerd, sshd, kernel softirqs and NVMe/NIC interrupts. `reservedSystemCPUs: "0-3"` names them explicitly (hardware threads `0..3` on NUMA node 0), leaving every other core free for exclusive `cpuset` assignment.
</details>

<details>
<summary>5. What three requirements must a Pod meet to get exclusive CPU cores from `static`, and what does `full-pcpus-only: "true"` add?</summary>

1. QoS **`Guaranteed`** (`requests == limits` for CPU and memory in every container).
2. A **whole integer** CPU request (`cpu: "8"`, not `"7500m"`).
3. With `full-pcpus-only: "true"` on an SMT server (2 threads per core), the request must be a multiple of 2 vCPUs, so the kubelet allocates complete physical cores with both hyperthread siblings and two containers never share one core's L1/L2 cache and execution units. An odd request such as `3` is rejected at node admission with `SMTAlignmentError`.
</details>

<details>
<summary>6. Why does the kubelet fail with `policy ... is not allowed to be changed` after editing `cpuManagerPolicy` or `reservedSystemCPUs`, and how do you fix it?</summary>

It saves CPU assignments and the policy name in `/var/lib/kubelet/cpu_manager_state` (the memory manager uses `/var/lib/kubelet/memory_manager_state`). Changing the policy (`none` to `static`) or `reservedSystemCPUs` without clearing it makes the kubelet refuse to start, protecting live `cpuset`s. Drain the node, stop the kubelet, `sudo rm -f /var/lib/kubelet/cpu_manager_state`, start the kubelet.
</details>

<details>
<summary>7. Compare the four `topologyManagerPolicy` modes and say which to use for 1-4 GPU inference nodes vs 8-GPU HGX training nodes.</summary>

- **`none`** (default): no NUMA alignment.
- **`best-effort`:** stores the preferred NUMA affinity, tries to align on the fewest NUMA nodes, admits the Pod anyway.
- **`restricted`:** admits only if every resource fits on the minimum theoretical number of NUMA nodes for that request (2 GPUs need 1; 8 GPUs on a dual-socket server need 2); otherwise `TopologyAffinityError`.
- **`single-numa-node`:** admits only if all CPUs, memory, GPUs and NICs fit on one NUMA node (1-4 GPUs on one socket).

Rule of thumb: `single-numa-node` with `topologyManagerScope: pod` on 1-4 GPU inference pools (no crossing UPI or Infinity Fabric); `restricted` or `best-effort` on 8-GPU training pools where one Pod spans both sockets.
</details>

<details>
<summary>8. What are the three gRPC methods of the Device Plugin API, and what does `GetPreferredAllocation` do on an 8-GPU node?</summary>

Plugins register with `/var/lib/kubelet/device-plugins/kubelet.sock` and implement:
1. **`ListAndWatch`:** streams device IDs (`GPU-uuid-0..7`), health (`Healthy`/`Unhealthy` on XID faults) and NUMA hints.
2. **`GetPreferredAllocation`:** when a Pod requests a subset (2 or 4 of 8), the kubelet calls it with `(available_gpus, required_count)` so the plugin picks a topologically good subset, such as 2 GPUs on the same NVLink bridge or PCIe switch rather than opposite sockets.
3. **`Allocate`:** during `syncPod`, returns `NVIDIA_VISIBLE_DEVICES`, `/dev/nvidia*` paths and CDI annotations.
</details>

<details>
<summary>9. How does the kubelet compute `memory.available`, and why does it differ from `free` in `/proc/meminfo`?</summary>

Linux uses free RAM for page cache (`Buffers`, `Cached`), so `MemFree` is near zero on a busy node even when much is reclaimable. The kubelet reads cgroup `memory.stat` and computes `memory.available = NodeCapacity - working_set`, where `working_set = total_usage - total_inactive_file`: anonymous and heap memory, pinned memory, `/dev/shm` tmpfs and active file cache, excluding easily reclaimable `inactive_file`.
</details>

<details>
<summary>10. What is the difference between `evictionHard`, `evictionSoft` and `evictionMinimumReclaim`?</summary>

- **`evictionHard`** (`memory.available: "2Gi"`, `nodefs.available: "10%"`): below the threshold, Pods are evicted immediately with grace 0 (`SIGKILL`).
- **`evictionSoft`** with **`evictionSoftGracePeriod`** (`memory.available: "4Gi"` for `"2m"`): if the signal stays below the threshold for the whole period, graceful eviction starts, honoring `terminationGracePeriodSeconds` up to `evictionMaxPodGracePeriod`, giving training jobs time for an emergency checkpoint before `evictionHard`.
- **`evictionMinimumReclaim`** (`memory.available: "1Gi"`, `imagefs.available: "5Gi"`): once eviction triggers, the kubelet keeps going until threshold plus minimum reclaim is free (`2Gi + 1Gi = 3Gi`), stopping oscillation at the boundary.
</details>

<details>
<summary>11. In what exact order does the kubelet choose which Pod to evict during `MemoryPressure`?</summary>

Two tiers, evicting from the top:
1. **Tier 1:** Pods whose `working_set` exceeds their memory request (BestEffort has request 0, so any using memory is here, alongside over-request Burstable). Lowest `PriorityClass` first, then largest `(usage - request)`.
2. **Tier 2:** Pods at or below their request (Burstable within request, Guaranteed). Lowest `PriorityClass` first, then lowest usage. Guaranteed and `system-node-critical` Pods are not evicted unless system daemons exceed reserved memory.
</details>

<details>
<summary>12. What is the difference between `nodefs` and `imagefs` in disk-pressure eviction?</summary>

- **`nodefs`:** the root filesystem (`/var/lib/kubelet`): disk-backed `emptyDir` volumes, container logs in `/var/log/pods`, kubelet state. Below 10% available, the kubelet deletes dead Pods and containers, then evicts Pods using the most ephemeral storage (logs plus `emptyDir`).
- **`imagefs`:** where `/var/lib/containerd` keeps image layers and container writable layers. A dedicated NVMe partition for it separates `imagefs` from `nodefs`, so pulling 30 GB of images never fills the OS root disk.
</details>

<details>
<summary>13. Why can a CPU-limited container (`limits.cpu: "2"`) fail its `httpGet` or `exec` `livenessProbe` with zero application bugs, and how do you fix it?</summary>

During a burst of requests or GC, the CFS quota throttles every thread for the rest of the 100 ms period (`nr_throttled` in `cpu.stat`). With the default `timeoutSeconds: 1`, a few throttled periods can delay `/healthz` past 1,000 ms and the kubelet kills a healthy container. Fix: raise probe `timeoutSeconds` to 5-10, or drop `limits.cpu` and keep `requests.cpu`, or use `cpuManagerPolicy: static` so latency-sensitive servers are never throttled.
</details>

<details>
<summary>14. How do `nodeStatusUpdateFrequency` (10s), `nodeStatusReportFrequency` (5m) and `kube-node-lease` reduce API server load on a 5,000-node cluster?</summary>

Early on, every kubelet PATCHed its whole heavy `Node.status` (dozens of conditions, addresses, capacity, the 50 largest images) every 10 s, which overwhelmed etcd at 5,000 nodes. Now:
- Every `10s` (`nodeStatusUpdateFrequency`, or `nodeLeaseDurationSeconds/4`) the kubelet updates only its tiny (about 200 bytes) Lease in `kube-node-lease`.
- A full `Node.status` update is sent only when a condition or capacity changes, or every 5 minutes (`nodeStatusReportFrequency`). Heartbeat write load drops by over 95%.
</details>

<details>
<summary>15. How does Graceful Node Shutdown (`shutdownGracePeriod: 120s`, `shutdownGracePeriodCriticalPods: 30s`) work on a systemd host?</summary>

The kubelet takes a systemd delay inhibitor lock over D-Bus (`systemd-inhibit --list`). When a shutdown starts (`systemctl reboot`, `poweroff`, a spot termination signal), systemd delays it up to `120s` and notifies the kubelet:
1. **First `90s` (120 minus 30):** the node is marked not-ready with a `Shutdown` condition and regular Pods are terminated (`preStop` hooks, `SIGTERM`), so training jobs can flush a final checkpoint.
2. **Final `30s`:** `system-node-critical` and `system-cluster-critical` Pods (CNI, CSI, storage flushers) are terminated, then the lock is released and the kernel powers off cleanly.
</details>

<details>
<summary>16. What are the differences between a Static Pod and a DaemonSet Pod?</summary>

- **Static Pod:** managed by the local kubelet from `/etc/kubernetes/manifests/*.yaml` with no dependency on the API server or scheduler. It cannot reference `ConfigMap`s or `Secret`s, and `kubectl delete pod` only deletes the mirror Pod, which the kubelet recreates at once. Used to bootstrap etcd, kube-apiserver, kube-controller-manager, kube-scheduler, kube-vip.
- **DaemonSet Pod:** managed by the DaemonSet controller and placed by the scheduler via the API server. It can mount ConfigMaps, Secrets and PVCs, supports fleet-wide rolling updates, and runs node agents (nvidia-device-plugin, dcgm-exporter, calico-node, cilium, fluent-bit).
</details>

<details>
<summary>17. Why is RBAC on `nodes/proxy` (`["*"]` or `["get", "create"]`) equivalent to root/exec on every Pod on every node?</summary>

`nodes/proxy` authorizes direct proxying to the kubelet HTTPS API on `:10250`, which includes `/exec`, `/run`, `/attach` and `/portForward` for every container on the node. An attacker or compromised monitoring ServiceAccount with it can run arbitrary commands in any `kube-system` or tenant Pod, bypassing namespace-level `pods/exec` RBAC. Prometheus scrapers should get only `nodes/metrics` and `nodes/stats` with `get`.
</details>

<details>
<summary>18. What do the Node Authorizer and `NodeRestriction` admission plugin prevent a compromised worker's kubelet from doing?</summary>

Each kubelet authenticates as `system:node:<nodename>` in group `system:nodes`. The **Node Authorizer** lets it read only the Secrets, ConfigMaps and PVs used by Pods scheduled on that node, not Secrets of Pods on other nodes. **NodeRestriction** limits it to modifying its own Node object and the status of its bound Pods, and forbids adding or modifying `node-role.kubernetes.io/*` or `node-restriction.kubernetes.io/*` labels on itself, so a compromised worker cannot relabel itself as a control-plane or trusted security node.
</details>

<details>
<summary>19. Why configure `podPidsLimit` (and `evictionHard["pid.available"]`) explicitly on multi-GPU training nodes?</summary>

One 8-GPU `torchrun` job starts 8 ranks, each with 8-16 `DataLoader` workers plus OpenMP/MKL thread pools and NCCL proxy threads: 500-2,000 tasks (PIDs) per Pod, since every thread consumes a PID from `/proc/sys/kernel/pid_max`. `podPidsLimit: 8192` (or `16384`) writes `pids.max` into each Pod's cgroup, giving legitimate jobs headroom while stopping a fork bomb in one container from exhausting the host's `kernel.pid_max` and crashing sshd or the kubelet.
</details>

<details>
<summary>20. Contrast `KubeletConfiguration` tuning for an 8-GPU HGX training node vs a 1-GPU / MIG multi-tenant inference node.</summary>

| Setting | 8-GPU HGX Training Node (1 Pod = Whole Node) | 1-GPU / MIG Multi-Tenant Inference Node (Many Pods) |
|---|---|---|
| `maxPods` | Low (`30`-`40`: system daemons + 1 training pod) | Standard (`60`-`110`) |
| `topologyManagerPolicy` | `restricted` or `best-effort` (pod spans 2 sockets) | `single-numa-node` (`scope: pod`) for strict PCIe/NUMA locality |
| `cpuManagerPolicy` | `static` (`full-pcpus-only: "true"`) | `static` (`full-pcpus-only: "true"`) |
| `podPidsLimit` | High (`8192`-`32768`) for multi-process DataLoaders | Moderate (`2048`-`4096`) |
| `shutdownGracePeriod` | Long (`120s`-`300s`) for emergency checkpointing | Moderate (`60s`-`120s`) for connection draining |

Both use `static` with `full-pcpus-only`; topology policy, PID limit and shutdown grace period differ most.
</details>
