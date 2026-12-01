---
id: "ph-k8s-02"
title: "Pods, workloads, pod lifecycle and the kubelet"
sidebar_label: "2. Pods, workloads, kubelet"
sidebar_position: 2
description: "Pod spec, resources and QoS, Deployments, StatefulSets, DaemonSets, Jobs, the life of a pod, probes and eviction."
---

# Pods, workloads, pod lifecycle and the kubelet

## 5.7 Pods and workloads: Deployments, StatefulSets, DaemonSets and Jobs

### 1. The pod

![Pod anatomy: shared namespaces and pod spec](/img/linux-prelims/71a-k8s-pod-anatomy.jpg)

*Figure: What a pod is and how a pod spec is built.*

Imagine you are on call and a node disappears at two in the morning. The pods that ran on it disappear with it. Nothing carries them to a healthy machine on their own. A controller can create replacements, but the original pod does not come back. Keep that picture in mind as you read this section, because almost every decision about pods is really a decision about what happens after something like this.

A pod is the smallest unit that Kubernetes schedules. It holds one or more containers that share a network namespace, so they get one IP address and one set of ports. Pods can optionally share IPC and PID namespaces as well. They also hold a set of volumes and a cgroup parent. The containers in a pod are scheduled together onto one node, and they talk to each other over `localhost` and through shared volumes.

A useful way to picture a pod is a small team that shares one desk, one phone number and one filing cabinet. Each member does a different job, and they can hand work to each other quickly because they are in the same place. A team member who works across the building is not part of the same pod. That is the core idea: put together the things that must live and die on the same machine, and separate the things that can live anywhere.

Pods are ephemeral. If a node fails, the pods on it are not rescheduled to another node, and their IPs change. That is why the usual advice is to treat pods as cattle, not pets. A pet gets a name and nursing when it is sick. Cattle are counted, and a sick one is replaced. Your workloads should be built so that losing any single pod is a routine event.

Here is what that means for a training run. Suppose a worker pod is lost in the middle of a long job. A well-built job notices the missing worker, restarts from its last checkpoint and carries on. A fragile job treats the loss as the failure of the whole run. The difference does not come from the cluster. It comes from whether the job was written to expect that a pod can disappear at any moment.

The stable part of this picture is the Service. Clients should call the Service name, not a pod IP. The Service keeps track of the pods that are ready and sends traffic to them. When a pod is replaced, the replacement joins that list and the old address drops out. That is why the changing IPs described above do not break the callers, as long as they go through the Service and not straight to a pod.

*Kubernetes: Up and Running* asks a design question in its chapter on pods: "What should I put in a Pod?" The test it gives is a single question you can ask yourself: "Will these containers work correctly if they land on different machines?" If the answer is no, group the containers in one pod. A web or inference server paired with a local Git or model-weight synchronizer shares an `emptyDir` volume, so those two belong together. If the answer is yes, put the containers in separate pods and connect them with a Kubernetes `Service`. A WordPress frontend and a MySQL database are an example of the second case. The same chapter also warns about a common typo in resource units. A lowercase `m` means milli, so `400m` is `0.4` CPU cores. An uppercase `Mi` is a memory unit, so `400Mi` is `400` mebibytes of RAM.

Read the diagram from the top. A pod starts with a sandbox that holds the shared network and volumes. Init containers run first and one after another. Native sidecars start next and keep running alongside the app. The app containers then run side by side, and the termination sequence runs when the pod is deleted.

The next manifest shows what a full pod spec looks like. It is a training pod with an init container, several volumes and a `preStop` hook. Read it from the top, one section at a time, and ask what each section is for before you look at the values.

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

Walk through the manifest in the order the kubelet will meet it. The `restartPolicy` and the grace period tell the node what to do when the pod ends. The `serviceAccountName` and `automountServiceAccountToken` lines decide what identity the pod carries. The `nodeSelector` and `tolerations` decide where the pod may run. The pod-level `securityContext` applies to every container. Then come the init container, which fetches a config file before the trainer starts, and the trainer container itself. The trainer's `resources` block is where the GPU count and memory are declared. Its `volumeMounts` attach the shared memory, the datasets and the checkpoint store. Last, the `preStop` hook asks the trainer to checkpoint before the pod goes away. Each part answers one question about how the pod should behave.

A manifest like this is easy to misread as a wish list. It is not. Each field is a rule that the cluster will try to enforce. If a field asks for eight GPUs and the node has only four free, the pod waits in `Pending` until the GPUs are available. If the security context forbids running as root and the image expects root, the container will not start the way its author intended. Read each line as a promise the cluster is going to check, because that habit catches most mistakes before you apply the file.

#### Labels and annotations: syntax rules and selector queries

Once a cluster runs more than a handful of pods, you need a reliable way to find the ones you care about. Labels and annotations solve that problem, but they do it in different ways. Labels are identifying key/value pairs. ReplicaSets, Services, NetworkPolicies and node selectors use them to group objects and run selector queries. Annotations are non-identifying key/value metadata. Tools and controllers read them, for example `deployment.kubernetes.io/revision`, `kubernetes.io/change-cause` or `kubectl.kubernetes.io/last-applied-configuration`.

*Kubernetes: Up and Running* explains that Kubernetes enforces strict syntax rules on label keys and values. A label key has two parts, separated by a slash, `/`. The prefix is optional. When you use one, it must be a valid DNS subdomain of up to `253` characters, such as `acme.com/app-version` or `kubernetes.io/cluster-service`. The key name is required. It can be up to `63` characters long and may contain alphanumeric characters (`[a-zA-Z0-9]`), dashes (`-`), underscores (`_`) and dots (`.`). It must start and end with an alphanumeric character.

A label value follows the same character rules as a key name. It also has a limit of `63` characters.

Querying and displaying labels with `kubectl` works through a few flags. Use `--show-labels` to print every label on each object. Use `-L` with a label key to show that label's value as its own table column. Use `-l` or `--selector` to filter with equality operators (`=`, `!=`) or set-based operators (`in`, `notin`, `key`, `!key`).

```bash
kubectl get pods --show-labels
kubectl get deployments -L canary
kubectl get pods -l 'ver=2,!canary'
kubectl get pods -l 'ver in (1, 2)'
kubectl label deployments alpaca-test "canary=true"    # add or update (--overwrite) a label
kubectl label deployments alpaca-test "canary-"        # remove the 'canary' label with a trailing dash
```

Notice that the commands read like questions. `kubectl get pods --show-labels` asks "what labels does each pod have?" The filter `-l 'ver=2,!canary'` asks "which pods are version 2 and not marked as canary?" Once you read the flags that way, the syntax stops looking arbitrary.

The table below gives some valid label keys and values that follow these rules.

| Key | Value |
|---|---|
| `acme.com/app-version` | `1.0.0` |
| `appVersion` | `1.0.0` |
| `app.version` | `1.0.0` |
| `kubernetes.io/cluster-service` | `true` |

When a domain name appears in a label or annotation key, it should match the entity it names. A project might define one set of labels for deployment stages, such as staging, canary and production. A cloud provider might define annotations that switch on features for its own service. The domain part keeps those names from colliding with the labels that other people chose.

In API objects such as `Deployment` and `Job`, you write a selector such as `app=alpaca,ver in (1, 2)` with `matchLabels` and `matchExpressions`. The two fields combine with a logical AND, so an object must match both.

```yaml
selector:
  matchLabels:
    app: alpaca
  matchExpressions:
    - { key: ver, operator: In, values: [1, 2] }
```

#### Why containers share a Pod

Picture a web server that serves a folder of files, and a second process that keeps that folder in step with a Git repository. You could pack both programs into one container. The two have different needs, though. The web server answers user requests, so it must stay fast and available. The Git synchronizer works in the background and can wait.

Now suppose the synchronizer has a memory leak. Without isolation, it could take memory the web server needs, which slows the server or crashes it. Two containers, each with its own limits, keep the web server safe. The two still belong together, since a web server on one machine and its Git sync on another would make no sense. Kubernetes therefore groups them into one atomic unit called a Pod. The name fits the whale theme of Docker, since a pod is a group of whales.

Grouping several containers into one Pod looked odd when Kubernetes first added it. Other tools now use the pattern too. Several service mesh implementations, for example, add a second sidecar container to a Pod to inject network management into the application.

A Pod is a collection of application containers and volumes that run in the same execution environment. Pods, not single containers, are the smallest deployable unit in a cluster. All containers in one Pod always land on the same machine. Each container runs in its own cgroup, but they share several Linux namespaces. That is why they share one IP address and port space, and one hostname.

#### Thinking with Pods

A common question when teams adopt Kubernetes is "What should I put in a Pod?" It is tempting to put a WordPress container and a MySQL container in one Pod, since together they make a WordPress site. That is an anti-pattern. The two do not have to share a machine, because they talk over a network connection. They also scale differently. WordPress is mostly stateless, so you add WordPress Pods when frontend load grows. A MySQL database is much harder to scale out, so you give one MySQL Pod more resources instead. Putting both in one Pod forces one scaling plan onto both.

The test to use is a single question: "Will these containers work correctly if they land on different machines?" If the answer is no, group them in one Pod. If the answer is yes, use separate Pods. The Git example works only because its two containers share a local filesystem, so they could not run on different machines.

### 2. Pod spec anatomy

#### Containers and init containers

A pod can fail at startup while its events point to an init container that never finished. To read those events, you need to know what each container type does. Every entry in `containers[]` has an image, `command` and `args`, a `workingDir`, environment settings, ports, resources, volume mounts, probes, a lifecycle, a security context and an image pull policy. Pin the image by digest in production. Use exec-form lists for `command` and `args`, because they override the image's ENTRYPOINT and CMD. The `imagePullPolicy` defaults to `IfNotPresent` for tagged images and to `Always` for `:latest`. The `terminationMessagePath/Policy` fields control the failure message, and `stdin/tty` controls interactive input.

Init containers, listed under `initContainers`, run one after another, and each must finish before the app containers start. Use them to wait for dependencies, fetch config or model files, fix permissions and run schema migrations. They share volumes with the pod. For scheduling, their resource requests count as max(init max, sum(app)). A failing init container restarts according to `restartPolicy`. Until it succeeds, it blocks the pod in `Init:Error` or `Init:CrashLoopBackOff`. A useful way to picture this is a row of checkpoints at a border. Every traveler must clear each checkpoint in order before the group is allowed into the main hall.

Here is how that plays out for a training pod. Suppose the trainer needs a configuration file that a separate tool generates from a shared bucket. The init container runs that tool and writes the file into a shared `emptyDir`. Only when the init container exits successfully does the trainer start, so the trainer never reads a missing or half-written config. If the download fails, the init container retries under its restart policy, and the pod shows an init status instead of a trainer that crashes on startup. The trainer's logs stay clean, and the events point at the step that actually failed.

Native sidecars are init containers with `restartPolicy: Always`, which are stable in recent releases. They start before the app containers and stay running for as long as those containers run. Their probes are honored, and they terminate after the main containers exit. They suit log shippers, proxies, credential refreshers and metrics exporters. They also avoid an old problem, where a sidecar kept Jobs from completing.

A helpful picture is a stagehand. The sidecar is set up before the show, stays backstage while the performers work, and leaves only after the last performer exits. Before native sidecars, nobody could promise that order. The helper was just another container in the same list, and it could keep running long after the real work was done. Native sidecars give the helper a defined place in the sequence, which is why they matter for Jobs.

Ephemeral containers are added to a running pod with `kubectl debug`. They help you debug, for example by giving you a shell in a distroless image. They share namespaces with the pod. You cannot remove them, and they cannot have resources.

When you write a new pod spec, decide which of these container types it needs before you fill in the resources.

#### Resources and QoS

When a node runs short of memory, Kubernetes has to decide which pod to evict. The resource fields you set decide that order. `requests` drive scheduling, and they set the minimum guaranteed share. `limits` are enforced at run time by cgroups. A CPU limit throttles the container through the CFS quota, `cpu.max`. A memory limit is a hard cap. If the container exceeds it, the container suffers an OOM kill. Requests map to `cpu.weight`, which is the shares value. Memory requests inform eviction and, with MemoryQoS, `memory.min/high`.

Extended resources such as `nvidia.com/gpu`, `rdma/hca_shared_devices_a`, `hugepages-2Mi` and `ephemeral-storage` are integers. For devices, requests must equal limits, so there is no overcommit. GPUs are not shared or fractional unless you use MIG, time-slicing or MPS through the device plugin or operator configuration. Part 11 covers that configuration.

QoS classes are derived, not set. **Guaranteed** means every container has CPU and memory requests equal to its limits. **Burstable** means some requests or limits are set, but the pod does not meet the Guaranteed rules. **BestEffort** means no requests or limits are set at all. QoS decides the cgroup placement under `kubepods.slice/guaranteed`, `burstable` or `besteffort`. It also sets the `oom_score_adj` value, which is -997 for Guaranteed and 1000 for BestEffort, and scaled for Burstable. Finally, QoS sets the eviction order under node pressure, which 5.9 covers. Training and inference pods that must not be evicted should be Guaranteed. Guaranteed is also required for the CPU Manager static policy, which gives exclusive cores for integer CPU requests. It is needed for Topology Manager alignment too, covered in 5.18.

Think of the three classes as three seating tiers at a sold-out event. Guaranteed seats are reserved and paid for in full. Burstable seats are reserved in part, and you may sit in a spare seat when one is free. BestEffort guests take whatever is left, and they are the first asked to leave when the room gets crowded. The comparison is loose, but it holds the main idea: the more you reserve up front, the more the kernel and the kubelet leave you alone under pressure.

CFS throttling hurts latency-sensitive servers and data loaders that burst. Many teams therefore set CPU requests but no CPU limits on GPU pods. They rely on node dedication to avoid noisy neighbors. Others use the static CPU manager to get exclusive cores. Memory limits equal to requests are recommended, which avoids a surprising node-level OOM.

The trade-off is easy to state and hard to live with. A CPU limit protects other tenants from a noisy pod, but it also slows the pod itself during bursts. A memory limit protects the node from a runaway process, but a limit set too low kills a healthy job at its busiest moment. When you set a limit, ask which of those two harms you are guarding against, and accept the other one on purpose rather than by accident.

The container limit covers more than the process. It includes the page cache attributable to the cgroup, pinned memory and shared memory at `/dev/shm`. Shared memory counts because tmpfs pages are charged to the cgroup. A large DataLoader, NCCL buffers and `/dev/shm` together can trigger OOM kills, even when the process itself seems small. Size `emptyDir.medium: Memory` volumes, and include them in the limits.

Ephemeral storage requests and limits cover the container's writable layers, its logs and disk-backed `emptyDir` volumes. Exceeding the limit evicts the pod. A LimitRange sets per-namespace defaults, minimums and maximums. A ResourceQuota caps totals per namespace, including `requests.nvidia.com/gpu`, which 5.22 covers. Pod overhead through RuntimeClass and in-place pod resize are additional features. In-place resize is stable in recent releases for CPU and memory without a restart. Check your version before you rely on either one.

#### Volumes

You will meet several volume types. `emptyDir` is per-pod scratch space. Set `medium: Memory` for tmpfs, and set `sizeLimit` to cap it. `configMap`, `secret`, `downwardAPI` and `projected` inject config and identity. Projected ServiceAccount tokens carry an audience and an expiry. `persistentVolumeClaim` gives durable storage, which 5.17 covers. `hostPath` mounts a node path. Avoid it except for system agents, because it carries a large security risk. The list also includes `nfs`, CSI ephemeral volumes, and `image` volumes, which mount OCI artifacts such as model weights in newer releases. The `ephemeral` type creates a generic ephemeral PVC for each pod.

Several mount options matter. `readOnly` makes the mount read-only, and `subPath` mounts one path inside the volume. A `subPath` mount does not receive ConfigMap updates. Other options are `mountPropagation` and `subPathExpr`. `fsGroup` in the security context changes the ownership of volumes. That can be slow on huge volumes, so use `fsGroupChangePolicy: OnRootMismatch` there.

A simple way to hold the mount options in your head is to think of a mount as a window into a room. `readOnly` makes the window one-way glass, so you can look but not change anything. `subPath` puts the window on one drawer in a cabinet instead of on the whole cabinet. The drawer does not change when the cabinet is reorganized, which is why a `subPath` mount does not see later ConfigMap updates.

#### Environment and configuration

Use `env` for literal values. Use `valueFrom` for field references such as `status.podIP` and `spec.nodeName`, for resource field references, and for ConfigMap or Secret keys. Use `envFrom` to load a whole ConfigMap or Secret. Environment variables are fixed when the container starts. Volume-mounted ConfigMaps and Secrets update eventually, after the kubelet sync of about 1 minute, unless you mount them with `subPath`. Prefer mounted files for secrets. Environment variables leak into `ps`, crash dumps and child processes. Service discovery variables such as `MYSVC_SERVICE_HOST` are legacy. Use DNS instead, which 5.11 covers. In namespaces with many Services, set `enableServiceLinks: false`.

A simple rule keeps this manageable. Literal settings that never change can go in `env`. Anything that a tool or a person might rotate, such as a token, belongs in a mounted file. The file can be replaced without rebuilding the image, and it is less likely to be printed by accident.

#### Security context

The `securityContext` sets rules at the container and pod level. Common fields are `runAsUser/Group` and `runAsNonRoot`, along with `readOnlyRootFilesystem` and `allowPrivilegeEscalation: false`. Drop capabilities with `capabilities.drop: [ALL]`, and add back only what you need. For example, RDMA pinned memory needs `IPC_LOCK`, and a service on a privileged port may need `NET_BIND_SERVICE`. Set `seccompProfile: RuntimeDefault`. Other fields include `seLinuxOptions`, `appArmorProfile`, `procMount`, `supplementalGroups`, `sysctls`, and `hostUsers: false` for user namespaces. Avoid `privileged`. Safe sysctls work by default. Unsafe sysctls require the kubelet flag `--allowed-unsafe-sysctls`.

Enforce these rules with Pod Security Admission, covered in 5.21. It offers the `baseline` and `restricted` profiles. GPU and RDMA workloads often need a few exceptions. Grant those exceptions per namespace, not cluster-wide. Host namespaces, `hostNetwork`, `hostPID` and `hostIPC`, are for system DaemonSets. Some HPC jobs use `hostIPC` or `hostNetwork` for performance, but that weakens isolation.

#### Lifecycle, termination and restart policy

Pod termination runs as a sequence. The API sets `deletionTimestamp`. The endpoints controller removes the pod from Service endpoints, in parallel with the next step. The kubelet runs `preStop` hooks, sends `SIGTERM` to PID 1 of each container, and waits up to `terminationGracePeriodSeconds`. After that it sends `SIGKILL`.

Endpoint removal and `SIGTERM` race each other. So a server should keep serving for a few seconds while it drains. A `preStop` hook with `sleep 5-10` gives that time. After the drain, the server shuts down gracefully. For training, the process should handle `SIGTERM` by writing a checkpoint and flushing logs. It should then exit with 0 or a distinctive code. Set the grace period to cover the checkpoint time. Pods preempted by higher-priority workloads, or evicted, get the same treatment.

Think of it the way a shop closes at the end of the day. First the sign comes off the door, so new customers stop arriving. Then the people already inside finish their purchases. Only after that does anyone turn off the lights. A `preStop` sleep is the pause between the sign coming down and the lights going out, and it gives the rest of the cluster time to notice the change.

Consider what a checkpoint costs. Suppose writing the model state takes several minutes, and the grace period is shorter than that. The kubelet sends `SIGKILL` in the middle of the write, and the checkpoint on disk is corrupt. The next run then starts from scratch, or worse, from a broken file that looks valid. The grace period is therefore a promise about how long the trainer needs to finish its last save. It is not a generic timeout to set and forget.

The `restartPolicy` sets restart behavior. Use `Always` for Deployments and similar workloads. Use `OnFailure` or `Never` for Jobs. Container restarts use exponential backoff, from 10 s up to 5 min, and the pod shows `CrashLoopBackOff` while it waits. A container can leave a short failure reason through `terminationMessagePath`, which defaults to `/dev/termination-log`. That reason then appears in `kubectl describe`.

**Probes** are covered in detail in 5.9. The `startupProbe` protects slow starts, such as multi-GB model loads. The `readinessProbe` gates traffic. The `livenessProbe` restarts a container on a deadlock, so use it sparingly and never tie it to dependencies. Each probe can use an `exec`, `httpGet`, `tcpSocket` or `grpc` handler.

#### Scheduling-related fields

Several fields control where a pod lands. `nodeName` bypasses the scheduler, so avoid it. `nodeSelector` picks nodes by label. `affinity` covers node, pod and anti-affinity, each either required or preferred, along with topology keys. `tolerations` let a pod run on tainted nodes. `topologySpreadConstraints` spread pods across the topology. `priorityClassName` and `preemptionPolicy` set priority. `schedulerName` selects a scheduler, and `runtimeClassName` selects a runtime. `resourceClaims` covers Dynamic Resource Allocation (DRA). See 5.18 for the details.

A useful rule is to begin with the simplest tool that works. A `nodeSelector` covers most GPU placement. Reach for `affinity` or `topologySpreadConstraints` when you need a rule that depends on other pods or on zones, and keep `nodeName` out of your manifests entirely. Each step up in complexity makes the scheduling decision harder to predict, so the simplest rule that does the job is usually the one to keep.

### 3. Workload controllers: choosing

![Choosing a workload controller](/img/linux-prelims/71b-k8s-workload-controllers.jpg)

*Figure: Deployment, StatefulSet, DaemonSet, Job and CronJob compared.*

#### Why a bare Pod is not enough

A Pod that is scheduled to a node stays on that node. If the node fails, nothing reschedules the Pod. To run several copies, you would have to create and name each one by hand. Controllers automate that work. *Kubernetes: Up and Running* introduces ReplicaSets in its chapter on replicated pods, which create multiple identical Pods and re-create them after a node failure. The table below compares the controllers this chapter covers.

| Controller | Identity | Storage | Typical use | Notes |
|---|---|---|---|---|
| **Deployment** | Interchangeable replicas | Shared or none | Stateless services, inference servers, gateways, dashboards | Rolling updates, rollbacks, HPA targets |
| **StatefulSet** | Stable names `x-0..n`, stable DNS, ordered | Per-pod PVC via templates | Databases, queues, vector DBs, etcd, some parameter servers, coordination for distributed jobs needing stable hostnames | Careful with update/scale semantics; headless Service |
| **DaemonSet** | One per node | Host paths/CSI | Node agents: device plugin, DCGM, CNI, log shipper, node problem detector, GPU driver containers | Tolerations to reach tainted GPU nodes |
| **Job** | Run to completion, optional indexing | Any | Data prep, evaluations, single-node training, batch inference, benchmarks | `backoffLimit`, `podFailurePolicy`, TTL, `suspend` |
| **CronJob** | Scheduled Jobs | Any | Periodic retraining, backups, report generation, cleanup | `concurrencyPolicy: Forbid` for jobs that must not overlap |
| **JobSet / MPIJob / PyTorchJob / RayJob** (operators) | Gang of heterogeneous pods with startup ordering and failure policies | Any | Multi-node training/inference | Prefer these (plus Kueue) over hand-rolled Jobs for distributed workloads (Part 14) |
| **Bare Pod** | None | | Debugging only | Not rescheduled if the node dies |

Match each workload to the controller whose identity and storage rules fit it, as the table shows. Read the Identity column first, because it decides almost everything else. Replicas that are interchangeable can be replaced freely. Replicas that need a stable name and their own disk cannot be treated that way.

Work through three questions for any workload. Does the program care which replica it is? Does it need its own disk that follows its name? Should it run once to completion, or keep running? The answers point toward Deployment, StatefulSet or Job. The DaemonSet question is different. It asks whether exactly one copy should live on every node, and that is a question about the machine rather than the service.

#### ReplicaSets: one object for a group of identical Pods

Suppose you need three copies of the same web server. You could manually write several Pod manifests that are largely similar, then create each one by hand. That works once, but it is tedious and error-prone. Logically, you want to manage a replicated set of Pods as a single entity. A ReplicaSet does exactly that. It acts as a cluster-wide Pod manager, and its job is to keep the correct kinds and counts of Pods alive at every moment.

Use a ReplicaSet when you want a group of replicas rather than one Pod. Its pods are interchangeable, so you can treat the group as a single service. The rest of this chapter builds on that idea.

It is worth pausing on why a group matters at all. One pod is one bet on one machine. If that machine has a bad disk, a noisy neighbor or a kernel problem, the service is down until someone notices. A group of identical pods spreads the same bet across several machines. The group also gives the controller a count to maintain. When a pod disappears, the count is wrong, and the controller starts a replacement without waiting for a human to act.

#### Controlling Deployment rollouts: `change-cause`, `pause`, `resume`, `history`, and `undo --to-revision`

During a `Deployment` rollout, the Deployment controller scales up the new `ReplicaSet` (`NewReplicaSet`) and scales down the old `ReplicaSet`s (`OldReplicaSets`). It keeps up to `spec.revisionHistoryLimit` old ReplicaSets, which default to `10`, scaled to `0` so you can roll back. *Kubernetes: Up and Running* shows how to record the reason for an update. Set the `kubernetes.io/change-cause` annotation inside `spec.template.metadata.annotations`. Put it on the Pod template, not on the top-level Deployment metadata. Add it only when you change the template, because any change to `spec.template` triggers a new rollout.

Here is the rollout in plain steps. The controller creates or scales the new ReplicaSet a little. It waits for the new pods to report ready. Then it scales the old ReplicaSet down by the same amount. It repeats this until the new ReplicaSet holds every replica. If something goes wrong in the middle, the old ReplicaSet still exists at a nonzero count or at zero with its template saved, so you can go back. Each revision is a snapshot of the pod template, and the history is simply the list of those snapshots.

```yaml
spec:
  template:
    metadata:
      annotations:
        kubernetes.io/change-cause: "Update to green kuard"
```

You can then inspect, pause, resume or roll back the rollout with `kubectl rollout`. These commands use the `kuard` example.

```bash
kubectl rollout status deployments kuard
kubectl rollout pause deployments kuard                    # halt a rollout mid-flight to investigate anomalies
kubectl rollout resume deployments kuard                   # continue a paused rollout
kubectl rollout history deployment kuard                   # list REVISION and CHANGE-CAUSE columns
kubectl rollout history deployment kuard --revision=2      # inspect the Pod template of revision 2
kubectl rollout undo deployments kuard                     # roll back to the previous revision (same as --to-revision=0)
kubectl rollout undo deployments kuard --to-revision=3     # roll back to a specific revision (renumbered as the newest revision)
```

Remember that `kubectl rollout undo` changes cluster state directly. In a GitOps workflow, revert the manifest in Git and apply it instead, so version control matches what runs in the cluster.

An undo leaves a visible trail in the ReplicaSets. The Deployment does not copy files back. It only changes the desired replica counts of the ReplicaSets it manages. You can see that with `kubectl get replicasets -o wide`:

```bash
$ kubectl get replicasets -o wide
NAME DESIRED CURRENT READY ... IMAGE(S) ...
kuard-1128242161 0 0 0 ... gcr.io/kuar-demo/ ...
kuard-1570155864 0 0 0 ... gcr.io/kuar-demo/ ...
kuard-2738859366 3 3 3 ... gcr.io/kuar-demo/ ...
```

Be careful with undo in a declarative setup. When you manage production from files, the manifests in source control should match what runs in the cluster. A `kubectl rollout undo` changes production in a way your source control does not show. An alternative, and perhaps the better choice, is to revert your YAML file and run `kubectl apply` on the previous version. In this way, your "change tracked configuration" more closely tracks what is really running in your cluster. Let's look at the Deployment history again after you do this, so you can check the result.

A short story shows why this matters. On a Friday evening, someone runs `kubectl rollout undo` to stop an error rate from climbing. The cluster is healthy again within minutes. On Monday, a teammate applies the manifests from source control, which still describe the broken version, and the error comes back. Nobody made a mistake on purpose. The fix lived only in the cluster, and the files never caught up. Reverting the file first avoids that surprise, because the file and the cluster stay the same thing.

#### Rolling updates and version compatibility

A rolling update means two versions of your service answer requests at the same time. Imagine a frontend rollout that is halfway done. Half your servers run version 1 and half run version 2. A user's first request reaches a version 1 server and downloads the version 1 client library. That library then calls your API, and the call may reach a version 2 server.

If the two versions do not agree on the API, the application breaks. At first, this might seem like an extra burden. In truth, you always had this problem; you may just not have noticed. A user can make a request at time `t`, just before you start an update. That request is serviced by a version 1 server. At `t_1`, you update the service to version 2. At `t_2`, the version 1 client code in the browser hits an endpoint on a version 2 server. No matter how you update software, you need backward and forward compatibility for reliable updates. `RollingUpdate` only makes that need obvious.

The same rule applies to client libraries compiled into other services. Updating your service does not update their copies. Backward compatibility keeps your service decoupled from the systems that call it. If you do not formalize your APIs, you must coordinate every rollout with every caller, which slows you down. A decoupled design puts an API contract and a load balancer between the frontend and the backend. A coupled design uses a thick client, compiled into the frontend, that talks straight to the backends.

Before you roll out a version, ask whether it can talk to the version before it and the version after it.

#### DaemonSets: one Pod on every node

Sometimes you want exactly one Pod on every node in the cluster. Most Deployments and ReplicaSets exist for the opposite reason. They run several replicas so that one failure does not take the service down. Replication has another use, though. That one-Pod-per-node case is the usual one when you need to place an agent or daemon on each machine. The Kubernetes object built for this job is the DaemonSet.

A useful test is to ask what would go wrong if you ran two copies on one machine. For a web server, two copies on one machine is fine and often wasteful in the good way, since they share the load. For a log shipper, two copies on one machine would read the same files twice and send duplicate lines. The DaemonSet exists for the second kind of workload, where the right number of copies per machine is exactly one.

A `DaemonSet` makes sure a copy of a Pod runs across a set of nodes. Teams use DaemonSets to deploy system daemons such as log collectors and monitoring agents. These daemons typically have to run on every node. DaemonSets and ReplicaSets share a lot of behavior. Both create Pods that are expected to run for a long time, and both keep the desired state and the observed state in agreement.

Choosing between the two takes some care, because they look alike. A ReplicaSet fits an application that is fully decoupled from its node. You can run many copies on one node without special handling. A DaemonSet fits when a single copy of the application must run on all nodes, or on a subset of them.

Avoid the habit of using scheduling rules to keep Pods apart. If you find yourself wanting one Pod per node, a DaemonSet is the correct resource. If you find yourself building a uniform service to serve user traffic, a ReplicaSet is probably the right resource.

DaemonSets also help when you install software on nodes in a cloud cluster. Cloud services can delete and re-create virtual machines during an upgrade or a scaling event. That approach can cause trouble when central IT requires specific software on every machine. A `DaemonSet` keeps that software in place through upgrades and scale events. It can even mount the host filesystem and run scripts that install RPM or DEB packages on the host operating system. That lets a cloud native cluster still meet the requirements of an enterprise IT department.

#### Job patterns for batch and distributed work

A Job is batch work. It runs to completion, and then it stops. The manifest below defines an indexed Job with 16 completions, a Kueue queue label and a pod failure policy. Read the comments on the `podFailurePolicy` rules first. They explain which failures count against retries and which do not.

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

For tightly coupled multi-node training, use JobSet, MPIJob or PyTorchJob with gang admission from Kueue or Volcano. A plain Job with `parallelism: N` can start some pods while others wait. That wastes GPUs and can deadlock collective initialisation. Part 14 covers these tools. Choose between a plain Job and gang-scheduled tools before you launch distributed training, because the wrong choice wastes GPUs.

A simple picture helps here. A plain Job is like a group of runners who each start the moment they reach the track. A gang-scheduled job is like a relay team that starts only when every runner is on the track. Distributed training is a relay, because no one can take the first step until everyone is present. Starting part of the team early leaves the early runners standing still and still paying for their place.

#### Job patterns: completions and parallelism

Some work should run once and then stop. Other work comes as many small items that you want processed side by side. A Job covers both cases with two settings. `completions` is how many successful finishes the Job needs. `parallelism` is how many Pods may run at the same time. A Job with neither setting changed runs a single Pod once until it succeeds.

The table below shows how the two settings combine into three common patterns.

| Pattern | Use case | `completions` | `parallelism` |
|---|---|---|---|
| One shot | Database migrations | `1` | `1` |
| Parallel fixed completions | A set of work items processed side by side | `1` or more | `1` or more |
| Work queue: parallel jobs | Workers pulling items from one shared queue | `1` | `2` or more |

#### CronJobs: run a Job on a schedule

Some work has to repeat on a timer, such as a periodic batch task. A CronJob handles that. It creates a new Job object at each interval you set. The next manifest runs a batch image every fifth hour.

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

The `spec.schedule` field holds the interval in standard `cron` format. Save the file as `job-cronjob.yaml`, then create the CronJob with `kubectl create -f job-cronjob.yaml`. To see its current state, run `kubectl describe` on the CronJob.

#### Pre-stop hooks and graceful shutdown

Kubernetes can stop a container at any time. A node drain, an upgrade or a reschedule all end with a stop. A web server that cuts off active requests in the middle creates errors for users. Two features help: the pre-stop hook and graceful shutdown.

A pre-stop hook runs before Kubernetes sends the stop signal. It comes in two forms. The `exec` hook runs a command inside the container. The `HTTP` hook sends an HTTP request to an endpoint, usually on the container itself. The Contour Ingress controller uses a pre-stop hook to avoid dropping in-flight client requests. Its Deployment tells Kubernetes to run `/bin/contour envoy shutdown` before the container stops:

```yaml
lifecycle:
  preStop:
    exec:
      command:
      - /bin/contour
      - envoy
      - shutdown
```

Two limits matter here. Pre-stop hooks run only for planned lifecycle and rescheduling events. They do not run when a node fails. Also, the hook's work counts against the Pod's graceful shutdown period, so it must finish inside that window.

Graceful shutdown is the second part. Kubernetes sends `SIGTERM` to the container first. The default termination period is 30 seconds. You can change it with `terminationGracePeriodSeconds` in the Pod spec. During that time the application can persist data, close connections and flush files. It should then exit with a success code. If the process is still running when the period ends, the kubelet sends `SIGKILL`, and nothing else runs.

Your application has to handle `SIGTERM` itself. Each language has its own way to register a signal handler. The following Go code stops the HTTP server when the signal arrives:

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

Handle `SIGTERM` even if your app has nothing to clean up. The handler makes the process stop sooner, and that frees the node's resources for other workloads.

Walk through one request to see why the order matters. A client sends a request just as the pod starts shutting down. If the server closes its door at once, that request gets a connection error. If the server keeps the door open for a few seconds while the load balancers learn that the pod is leaving, the request is served normally. The `preStop` hook buys that time for the rest of the cluster to catch up, and the signal handler makes sure the server finishes what it already accepted.

### 4. Operating pods

A pod is in a state you do not understand, and a job is waiting on it. You need to find out why. When a pod misbehaves, the commands below show its state, its events and its logs. Work through them in order, because each one narrows the question for the next.

Think of this section as a set of questions to ask a pod in order. What state is it in? What did the cluster do to it, and when? What did the application say before it stopped? Each command below answers one of those questions, and the early commands are the cheapest, so they come first.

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

Read the events and the last container state first, because they usually name the failure.

Here is a typical order for a pod that will not start. First, run `kubectl get pod` and read the status column, which tells you roughly which phase the pod is stuck in. Next, run `kubectl describe pod` and read the events from the bottom up, because the newest event is usually the most useful. Last, if a container did start and then failed, read its previous logs. Each step narrows the question, and you rarely need the next step once the events have named the problem.

#### Logs, exec and copying files

Sometimes `describe` is not enough, and you need to see what the application is doing. `kubectl logs kuard` downloads the current logs. Add `-f` to stream them. Add `--previous` to read logs from the previous instance of the container. That helps when a container keeps restarting because of a problem at startup.

Logs are fine for occasional debugging. For production, a log aggregation service is the better choice. Fluentd with Elasticsearch is one open source option, and many cloud logging providers offer the same. These services keep logs longer and let you search and filter them. Many can also combine logs from many Pods into one view.

When logs are not enough, run a command inside the container with `kubectl exec kuard -- date`. Add `-it` for an interactive shell, as in `kubectl exec -it kuard -- ash`. Copying files into a container is an anti-pattern, because you should treat a container's contents as immutable. Still, a copy can stop an outage faster than a new image build and rollout. If you do copy a file, build and roll out the image right away. Otherwise the local change is lost at the next scheduled rollout.

#### Phases and states

A pod's `phase` is one of Pending, Running, Succeeded, Failed or Unknown. Pending means the Pod has been accepted, but not all of its containers are running yet. It may still be scheduling, pulling images or running init containers. Each container is in a Waiting, Running or Terminated state. A waiting container gives a reason such as `ContainerCreating`, `ImagePullBackOff`, `CrashLoopBackOff` or `CreateContainerConfigError`. A terminated container gives a reason such as `Completed`, `Error` or `OOMKilled`, along with an exit code. Conditions include `PodScheduled`, `Initialized`, `ContainersReady`, `Ready` and `DisruptionTarget`.

Phases are a coarse summary. They describe the broad state of the pod, but the reason and the exit code tell you why. Two pods can both show `Pending` for completely different reasons, one waiting for a GPU and one waiting for an image to download. That is why the reasons matter more than the phase name when you are debugging.

Use the table below to match a symptom to its likely cause and fix.

| Symptom | Likely cause | Fix |
|---|---|---|
| Pending, `0/10 nodes are available: Insufficient nvidia.com/gpu` | No free GPUs / taints / quota | `describe` shows predicate counts; add capacity, tolerations, queue |
| Pending, `node(s) had untolerated taint` | Missing toleration | Add toleration |
| `ImagePullBackOff` | Wrong name/tag, auth, rate limit, registry down | Events, `crictl pull` on node, imagePullSecrets (5.1) |
| `CreateContainerConfigError` | Missing ConfigMap/Secret key | `describe` |
| `CrashLoopBackOff` | App crash, bad args, missing dependency | `logs --previous`, exit code |
| `OOMKilled` (exit 137) | Memory limit hit | Increase memory limit, reduce dataloader workers/shm, find leaks |
| Evicted | Node pressure (memory/disk) or ephemeral storage limit | `describe`, node conditions, QoS |
| Stuck `Terminating` | Finalizers, unresponsive kubelet, process ignoring SIGTERM, volume detach | `describe`, kubelet logs |
| Running but not Ready | Readiness failing | Probe config, app logs |
| `ContainerCannotRun` / `exec format error` | Wrong arch/entrypoint | Image platform (5.1) |

For most of these symptoms, start with `describe`, because its events usually point at the cause.

### 7. Common mistakes

Some of the most expensive mistakes take only one line to make. The first group is about resources. Important pods with no resource requests end up as BestEffort, which is the first class the node sacrifices under pressure. Memory limits set far above requests invite trouble, because the scheduler packs the node by requests and then the limits come due all at once. Teams also forget `/dev/shm` when they size memory.

The second group is about probes and images. A liveness probe on a slow-starting model server, with no startup probe, creates a restart loop. Using `latest` tags, `hostPath` for convenience, or `privileged` to "make GPUs work" are all common shortcuts. Each one hides a problem that shows up later, usually at the worst possible time.

The third group is about shutdown and workload choice. A shell-form entrypoint can make the container ignore SIGTERM. A grace period that is too short cuts off a checkpoint. Teams also use Deployments for training jobs that should be Jobs or JobSet, and plain Jobs for gang workloads.

Maintenance causes its own trouble. A StatefulSet with a PDB or update strategy can block maintenance, and PVCs get deleted by accident. A PDB that forbids all disruption blocks drains. DaemonSets without tolerations for tainted GPU nodes leave agents missing exactly where they are needed.

The common thread is that each shortcut moves a cost from today to a later day. A `latest` tag saves a version decision now and costs a surprise change later. A `privileged` container saves an hour now and costs the isolation you depend on later. When you feel tempted by a shortcut, write down the day when it will cost you, and decide whether you are willing to pay then.

Last, watch for secrets and tokens. Secrets in env vars can end up printed in logs. Service account tokens get auto-mounted into pods that do not need them. And assuming CPU limits are harmless is a mistake for latency-sensitive services.

### 8. Interview angles

Interviewers often start with pods, because the answers reveal how much you understand about the runtime. Expect questions like these. Try answering each one out loud in two or three sentences before you read on. If you cannot, the matching section above is the place to go back to.

- "What is a pod and why not just containers? What do containers in a pod share?"
- "Explain QoS classes and how they affect eviction and OOM."
- "When do you use a StatefulSet vs Deployment vs Job vs DaemonSet?"
- "What happens when you delete a pod? Walk through termination and the endpoint race."
- "Why does my GPU pod stay Pending? How do you debug?"
- "How do init containers and native sidecars differ? What problems do sidecars cause for Jobs?"
- "How would you configure an inference deployment that loads a 140 GB model?" (startup probe, PVC/image volume, rolling update strategy, PDB, topology spread.)
- "What's special about `/dev/shm` in ML containers on Kubernetes?"

### Checkpoint questions (20)

<details>
<summary>1. In *Kubernetes: Up and Running* Chapter 5, what question decides whether two containers belong in the same Pod or in separate Pods, and what do containers inside a Pod share?</summary>

- **The design question:** Ask whether the containers will work correctly if they land on different machines. If they must share local files or fate on the same host, such as an inference server and a local weight-cache warmer or telemetry sidecar sharing an `emptyDir`, put them in the **same Pod**. If they scale independently or have distinct lifecycles, such as a web frontend and a database, put them in **separate Pods**.
- **What containers in a Pod share:** They share the Pod sandbox's network namespace, which gives them one IP address, one port space and `localhost`. They also share the IPC namespace (`/dev/shm`), the UTS namespace (hostname), the declared volumes and a parent Pod cgroup slice. The PID namespace is shared too, if `shareProcessNamespace: true` is set.
</details>

<details>
<summary>2. In Kubernetes: Up and Running Chapter 5, what is the difference between `400m` and `400Mi` (or `400M`) in a Pod's `resources` block?</summary>

Case matters in Kubernetes resource quantities. A lowercase `m` means milli-units, so `400m` is 0.4. On `cpu: 400m`, that means 0.4 CPU cores. If you write `memory: 400m` by accident, it means 0.4 bytes of RAM. An uppercase `Mi` means mebibytes, so `400Mi` is 400 × 2^20 bytes. An uppercase `M` means megabytes, so `400M` is 400 × 10^6 bytes. Use `m` for fractional CPUs, such as `500m`, and use `Mi` or `Gi` for memory, such as `64Gi` or `800Gi`.
</details>

<details>
<summary>3. In Kubernetes: Up and Running Chapter 6, what are the exact character-length and syntax rules for Kubernetes label keys and values?</summary>

A label key has the form `[prefix/]name`. The optional prefix is a valid DNS subdomain of up to **`253` characters**, using `[a-z0-9-.]`, followed by `/`. The required name is **`1` to `63` characters**. It starts and ends with an alphanumeric character (`[a-zA-Z0-9]`), and dashes, underscores, dots and alphanumerics are allowed in between. A label value is up to **`63` characters**. It is either empty or follows the same character rules as the name.
</details>

<details>
<summary>4. How does `kube-scheduler` calculate a Pod's effective resource request when the Pod has both `initContainers` and regular `containers`?</summary>

Init containers run one at a time, before the regular containers start, unless they are native sidecars. So `kube-scheduler` takes the highest request among all the init containers for each resource type, such as `cpu`, `memory` or `nvidia.com/gpu`. It compares that with the sum of the requests across all regular containers, plus any active native sidecars. The larger of the two is the effective request:
`EffectivePodRequest(R) = max(max_{i in init} req_i(R), sum_{c in app} req_c(R))`
</details>

<details>
<summary>5. What is a Native Sidecar Container (`initContainers` with `restartPolicy: Always`), and what classic `Job` bug does it fix?</summary>

Before native sidecars, a helper container such as an Istio or Envoy proxy, a Cloud SQL proxy or a log shipper ran inside `spec.containers` next to a batch worker. When the worker finished and exited with `0`, the sidecar kept running. The Pod stayed in `Running` with `1/2 Ready`, so the Job never completed. Defining the sidecar inside `initContainers` with `restartPolicy: Always` makes it a native sidecar. The kubelet starts it in order during Pod init, and it waits for the sidecar's `startupProbe` or `readinessProbe` before it starts the next init or app containers. It keeps the sidecar alive for the Pod's run. Once all the regular `spec.containers` in the Job Pod have exited, it terminates the native sidecar automatically.
</details>

<details>
<summary>6. How are the three Pod QoS Classes (`Guaranteed`, `Burstable`, `BestEffort`) derived, and how do they set `/proc/<pid>/oom_score_adj`?</summary>

The kube-apiserver computes the QoS class automatically from each container's `resources`. You never set it with a field.

1. **`Guaranteed` (`oom_score_adj: -997`):** Every container in the Pod sets both CPU and memory requests and limits. The request equals the limit for each. The Pod is protected from eviction, unless system daemons exceed their reserved memory. Guaranteed is also required for exclusive core pinning by the static CPU Manager.
2. **`Burstable` (`oom_score_adj: 2..999`, scaled by the percentage of node RAM requested):** At least one container sets a CPU or memory request or limit, but the Pod does not meet the Guaranteed criteria.
3. **`BestEffort` (`oom_score_adj: 1000`):** No container in the Pod sets any CPU or memory request or limit. These Pods are the first to be killed by the kernel OOM killer or by kubelet eviction under memory pressure.
</details>

<details>
<summary>7. Why does mounting `/dev/shm` via `emptyDir: { medium: Memory, sizeLimit: 64Gi }` affect container `OOMKilled` behavior?</summary>

Files written to a `tmpfs` volume, which is what `emptyDir` with `medium: Memory` creates, live in host RAM. Every page of that `tmpfs` is charged against the writing container's memory cgroup, `memory.current`. Suppose the container has `limits.memory: 80Gi`. The Python training process uses 50 GiB of heap and pinned RAM. PyTorch DataLoader workers and NCCL buffers write 35 GiB into `/dev/shm`. The cgroup total then reaches 85 GiB, which is above the 80 GiB limit, and the kernel issues an immediate `OOMKilled` with exit code 137. So set `limits.memory` to cover the process RSS, pinned host memory, the `/dev/shm` `sizeLimit` and the page cache together.
</details>

<details>
<summary>8. What are the rules for requesting Extended Resources like `nvidia.com/gpu` or `rdma/hca_shared_devices_a` in a Pod spec?</summary>

Extended resource quantities must be whole integers. You cannot request `nvidia.com/gpu: 0.5`. For sub-GPU sharing, use MIG resource names such as `nvidia.com/mig-1g.10gb`, or time-slicing replicas. Extended resources also cannot be overcommitted, so `requests` and `limits` must be equal. If you set `limits: { nvidia.com/gpu: 4 }` and leave out `requests`, Kubernetes defaults `requests` to `4` automatically.
</details>

<details>
<summary>9. Walk through the exact sequence of events when a Pod is deleted (`kubectl delete pod`), and explain why `preStop: { exec: { command: ["sleep", "10"] } }` prevents dropped HTTP/gRPC requests (*Production Kubernetes* Chapter 14).</summary>

When a delete request arrives for a Pod, two paths run at the same time. The first path runs from the control plane to the nodes. The kube-apiserver sets `metadata.deletionTimestamp`, which shows the Pod as `Terminating`. The EndpointSlice controller notices and removes the Pod's IP from the EndpointSlices. kube-proxy and the Ingress or Envoy proxies watch the EndpointSlices and update their local iptables, IPVS or upstream tables. Across a large cluster, that propagation takes 1 to 5 seconds.

The second path runs on the target node. The kubelet sees the `deletionTimestamp` and runs any `lifecycle.preStop` hook right away. When the hook finishes, it sends `SIGTERM` to PID 1 in each container, and it waits up to `terminationGracePeriodSeconds` before sending `SIGKILL`.

If a container has no `preStop` delay and closes its listening socket the moment `SIGTERM` arrives, the second path can finish before the first path has updated kube-proxy or the Ingress. New requests then keep arriving at a closed socket, which produces a `502 Bad Gateway` or a connection reset. A `preStop` `sleep 10` keeps the server accepting connections during those 10 seconds, while the EndpointSlice removal spreads across the cluster. After that, `SIGTERM` triggers a clean drain of the requests already in flight.
</details>

<details>
<summary>10. How do `startupProbe`, `readinessProbe`, and `livenessProbe` work together for an LLM inference server (`vllm-llama`) that takes 15 minutes to load 140 GB of weights?</summary>

1. **`startupProbe` (`periodSeconds: 10, failureThreshold: 180`, which is up to 30 minutes):** It runs first, and it disables both the liveness and readiness probes until it succeeds once. That gives `vllm` up to 30 minutes to download or memory-map the weights and capture CUDA graphs. The liveness probe cannot kill and restart the container in the middle of loading.
2. **`readinessProbe` (`periodSeconds: 5`):** It runs continuously once the startup probe succeeds. If it fails, for example during temporary overload, the Pod's IP leaves the Service EndpointSlices without restarting the container.
3. **`livenessProbe` (`periodSeconds: 20, failureThreshold: 6`):** It restarts the container only if the server process is truly deadlocked or unresponsive for 2 full minutes after startup.
</details>

<details>
<summary>11. Why does a GPU `Deployment` with `rollingUpdate: { maxSurge: 1, maxUnavailable: 0 }` hang indefinitely when all GPUs in the node pool are already in use?</summary>

`maxUnavailable: 0` forbids terminating any existing Pod until a replacement Pod is Ready. `maxSurge: 1` tells the controller to schedule one extra Pod first. Suppose the node pool has 12 GPUs, and 3 replicas at 4 GPUs each already use all 12. The surge Pod needs 4 more GPUs, so it stays `Pending` with `0/N nodes are available: Insufficient nvidia.com/gpu`. On a fixed-capacity GPU pool with no spare GPUs for surge, set `maxSurge: 0, maxUnavailable: 1`. One old replica then terminates first, which frees 4 GPUs for the new replica.
</details>

<details>
<summary>12. In Kubernetes: Up and Running Chapter 10, where must the `kubernetes.io/change-cause` annotation be placed, and what `kubectl rollout` commands inspect, pause, resume or undo a Deployment?</summary>

Record `kubernetes.io/change-cause` in `metadata.annotations`, or in `spec.template.metadata.annotations` when you update the template. Then manage the rollout with these commands.

- `kubectl rollout status deployments kuard` watches the rollout until it completes.
- `kubectl rollout pause deployments kuard` and `kubectl rollout resume deployments kuard` freeze a rollout mid-flight, for example for a canary inspection, and then resume it.
- `kubectl rollout history deployment kuard` and `kubectl rollout history deployment kuard --revision=2` list the revisions and show the Pod template of a specific revision.
- `kubectl rollout undo deployments kuard` and `kubectl rollout undo deployments kuard --to-revision=3` roll back to the previous revision, or to revision 3.
</details>

<details>
<summary>13. How does a `PodDisruptionBudget` (`PDB`) work, and why does setting `minAvailable: 3` on a 3-replica Deployment break cluster maintenance?</summary>

A `PodDisruptionBudget` governs voluntary disruptions that go through the Kubernetes Eviction API. Examples are `kubectl drain`, the cluster autoscaler scaling down, and node upgrades. It does not prevent hardware crashes or OOM kills. If a Deployment has `replicas: 3` and its PDB sets `minAvailable: 3`, or `maxUnavailable: 0`, the disruption budget is `0`, shown as `DisruptionsAllowed: 0`. A `kubectl drain` on any node that hosts one of those Pods is then blocked, with the message `Cannot evict pod as it would violate the pod's disruption budget`. Keep `minAvailable` below `replicas`, or keep `maxUnavailable` at 1 or more.
</details>

<details>
<summary>14. Why does mounting a `ConfigMap` or `Secret` using `subPath` prevent automatic live updates when the `ConfigMap` changes?</summary>

When a ConfigMap or Secret volume is mounted as a directory, such as `mountPath: /etc/config`, the kubelet updates the files inside the container within about 60 seconds of a ConfigMap change. It does this with an atomic symlink swap on `..data`. When you mount a single file with `subPath: config.yaml`, the Linux kernel bind-mounts that file's inode directly. When the kubelet later swaps the symlink on the directory, the bind-mounted inode still points to the old file. It never updates until the Pod restarts.
</details>

<details>
<summary>15. Why does `fsGroup: 10001` in `securityContext` sometimes cause a Pod mounting a 10 TB dataset volume with 5 million files to hang for 20 minutes in `ContainerCreating`, and what fixes it?</summary>

By default, `fsGroupChangePolicy: Always` applies. Before the container starts, the kubelet walks every file and directory in the mounted volume, and it chowns and chmods them so the group ownership matches `fsGroup: 10001`. On a volume with millions of training images or checkpoints, that recursive chown can take 10 to 30 minutes. Setting `fsGroupChangePolicy: OnRootMismatch` in `spec.securityContext` tells the kubelet to check only the volume's top-level root directory. If the root already has the right group ownership, the recursive walk is skipped.
</details>

<details>
<summary>16. Why do RDMA / InfiniBand GPU training Pods often require `capabilities: { add: ["IPC_LOCK"] }` and `ulimit memlock: unlimited`?</summary>

GPUDirect RDMA, through `nvidia-peermem`, and InfiniBand verbs, through `libibverbs` and `mlx5`, register and pin memory pages with `mlock`. The NIC's DMA engine can then read and write GPU and host buffers directly, without the OS paging them out. Without the `IPC_LOCK` Linux capability, and without a sufficient `RLIMIT_MEMLOCK` ulimit set on the container runtime, an unprivileged container is capped at a small default `memlock` limit, such as 64 KiB. NCCL RDMA initialization then fails with `ibv_reg_mr failed: Cannot allocate memory`.
</details>

<details>
<summary>17. Why shouldn't you use a plain `Job` with `parallelism: 16` (without `Kueue` or `JobSet`/`PyTorchJob` gang scheduling) for a 16-node synchronous PyTorch `torchrun` training job?</summary>

In synchronous distributed training, through `torchrun` or MPI, all 16 ranks must start and join the `c10d` or NCCL rendezvous barrier before step 1 can begin. Suppose the cluster has only 12 free GPU nodes. A plain Job with `parallelism: 16` makes the scheduler start 12 Pods right away. Those Pods sit idle at the barrier, burning 96 H100 GPUs, while the other 4 Pods stay `Pending`. If a second 16-node job then claims the remaining 4 nodes, both jobs deadlock forever. Kueue, Volcano or coscheduling, together with JobSet or PyTorchJob, enforces all-or-nothing gang admission. Pods are scheduled only when all 16 nodes are available.
</details>

<details>
<summary>18. How do you debug a running `distroless` or minimal container that does not contain `/bin/sh`, `bash`, `ps`, or `ss`, and how do you debug a node when SSH is disabled?</summary>

To debug a distroless Pod, inject an ephemeral container with `kubectl debug -it trainer-0 --image=nicolaka/netshoot --target=trainer`. The ephemeral container is added to `spec.ephemeralContainers`. It shares the `trainer` container's network, IPC and process (PID) namespaces. So `ps aux`, `ss -tulpn` and `/proc/1/root/...` inside `netshoot` inspect the live `trainer` process.

To debug a node without SSH, run `kubectl debug node/gpu-node-01 -it --image=ubuntu`. This starts a privileged debug Pod on `gpu-node-01`, with the host's root filesystem mounted at `/host`. Then run `chroot /host`.
</details>

<details>
<summary>19. In *Production Kubernetes* Chapter 14, how does a container discover its own cgroup memory limit or Pod IP via the Downward API?</summary>

The Downward API exposes Pod metadata through `fieldRef`. That covers `metadata.name`, `metadata.namespace`, `metadata.labels`, `metadata.annotations`, `status.podIP`, `spec.nodeName` and `spec.serviceAccountName`. It exposes container resource values through `resourceFieldRef`. That covers `requests.cpu`, `limits.cpu`, `requests.memory` and `limits.memory`. You can deliver these values either as environment variables or as files in a `downwardAPI` volume. The environment-variable form looks like this:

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
<summary>20. In Kubernetes: Up and Running Chapter 22, what are the three core rules for organizing and rolling out Kubernetes applications in production?</summary>

1. Treat the filesystem in Git as the single source of truth. Never treat `etcd` state changed by manual `kubectl` commands as the truth. Organize manifests cleanly by service and by lifecycle stage or region.
2. Enforce code review on all manifest and parameter changes before they reach any cluster.
3. Follow a strict progression across lifecycle and regional stages, without skipping any: `Development -> Staging -> Canary -> Low-Traffic Production Region -> High-Traffic Production Region`. Decouple code deployment from feature activation with feature flags. Parameterize environment differences with Helm or Kustomize templates.
</details>

## 5.8 The life of a pod end to end, including what the kernel does

### 1. Timeline overview

![Pod creation timeline end to end](/img/linux-prelims/72a-k8s-pod-creation-timeline.jpg)

*Figure: From kubectl apply to a running container.*

When a pod stalls, the first question is which hand-off failed. The diagram below shows each hand-off in order, from the moment the Pod is created to the moment it is removed.

Read the arrows from top to bottom. Each arrow is one hand-off, so a stalled pod is stuck at one of them.

The arrows also show who is waiting on whom. A solid arrow from one component to another means a request is being made, and the sender waits for an answer in many cases. The dashed lines in the diagram mark the notifications and watches that flow back the other way. When you debug, look for the component that is waiting on something it does not control, such as a registry or a storage backend. That is usually where the time goes.

Timing differs a lot between a warm node and a cold one. On a warm node with a cached image, API and scheduling take tens of milliseconds, the sandbox and CNI step takes 100 to 500 ms, and a container starts in under 1 s. On a cold node with a 20 GB image, the pull and unpack take minutes. A PVC attach from the cloud takes 5 to 60 s, and loading the model into GPU memory takes minutes.

The gap between warm and cold is the reason this chapter exists. A warm node already has the image on disk and the CNI state in place, so most of the start is cheap bookkeeping. A cold node has to fetch the image over the network before it can do anything useful. A training job that starts on fifty cold nodes at once asks the registry for fifty large downloads at the same time, and the whole job waits for the slowest one. The first run of a new image is therefore often slow, and the second run, on the same nodes, is much faster.

Find the step where your pod's time goes before you tune anything.

A worked way to do this is to write the timeline on paper before you touch any setting. Put the creation time at the top and the ready time at the bottom. Then fill in each interval from the table in the measurement section. The longest bar on your paper is the phase to attack. Many teams skip this step and tune the image pull, only to find that the scheduler waited for a quota check for most of the delay. The paper timeline keeps the effort where the time really goes.

### 2. Admission and scheduling (control plane)

A pod that stays `Pending` with no node has not reached a kubelet yet. If you see that, start with the control plane.

Think of the API server as the front desk of a building. Everything that wants to enter has to pass the desk. The desk checks identity, applies a few standard additions to each request and writes the request into the record book, which is etcd. Nothing happens to the pod on a node until that record exists, and nothing reaches a node that the desk has not recorded. So when a pod is missing from a node, check the record first, then the front desk, and only then look at the node.

1. You run `kubectl apply`, or a controller sends the Pod to the API server. The API server authenticates and authorises the request, then runs mutating admission. That step injects the ServiceAccount token volume, adds the default tolerations set by `DefaultTolerationSeconds`, applies `LimitRange` defaults, and adds sidecars. Next it validates the Pod, runs `ResourceQuota` and `PodSecurity` checks, and persists the Pod to etcd, as covered in 5.5. The Pod now has `status.phase: Pending` and an empty `spec.nodeName`.

2. The **scheduler** takes the pod from its queue. The scheduler runs filters first. These check resource fit, including `nvidia.com/gpu`, node selectors and affinity, taints and tolerations, volume topology and zones, ports, and pod topology spread. Passing nodes are scored on spreading, image locality, resource balance and affinity weights. The scheduler then reserves one node, may run Permit, where gang plugins wait, and binds the pod by posting a `Binding`.

When binding works, you see the event `Scheduled: Successfully assigned ns/pod to node`. If no node fits, `PodScheduled=False` appears with `Unschedulable`, and an event lists the reasons, such as "0/50 nodes available: 20 Insufficient nvidia.com/gpu, 30 node(s) had untolerated taint ...". The details are in 5.18.

To watch this stage, run `kubectl get pod -o jsonpath='{.status.conditions}'` and check the `PodScheduled` timestamp. Scheduler logs at `-v=4` and `scheduler_scheduling_attempt_duration_seconds` show how long each attempt takes.

When your pod stays `Pending`, read the reasons in its event before you change anything, because they say which nodes did not fit.

Reading the scheduler's message is a skill worth practicing. The message usually counts the nodes that failed each check. A line that says the GPU request was insufficient on most nodes and the taint check failed on the rest tells you two things at once. You need more GPU capacity, and the nodes you think are free may be tainted for a reason you have not checked. Read the counts first, then decide whether the fix is capacity, a toleration or a different node pool.

### 3. The kubelet takes over

#### The sync loop

Once the scheduler binds a pod, the kubelet on that node takes over. The kubelet reacts to events and also runs on a timer. Its config sources, which are the API server watch filtered by `spec.nodeName`, static pod files and optionally HTTP, feed the **pod manager**. Each pod gets a **pod worker** goroutine that runs `syncPod` whenever the pod changes. It also runs on a periodic resync of about one minute, and whenever the **PLEG** (Pod Lifecycle Event Generator) notices a container state change.

A simple picture of the kubelet is a shift supervisor on a factory floor. Work orders arrive from head office, and the supervisor also walks the floor on a schedule to check that each machine is doing what it should. The pod manager collects the orders, the pod workers do the actual tasks, and the periodic resync catches anything that slipped through. Nothing on the floor happens without the supervisor, which is why a stuck kubelet freezes the work on its node even when everything else looks fine.

PLEG relists the containers from the runtime every second. If you see "PLEG is not healthy", the relist took too long. That usually points to overload in the runtime or on the node.

PLEG is the kubelet's way of noticing change without being told. It asks the runtime for the list of containers on a regular schedule, compares the new list with the old one, and turns any difference into an event for the pod worker. If the relist takes too long, the kubelet is working from stale information, and its decisions lag behind reality. That is why an unhealthy PLEG shows up as a node that seems slow to react to everything at once.

For a new pod, `syncPod` roughly does the following.

1. **Admission on the node.** The kubelet checks again that the pod fits. It looks at allocatable resources, node selectors, host ports, tolerations, pod security sysctls, topology manager alignment and device availability. If the check fails, the pod is set to `Failed` with reasons such as `OutOfcpu`, `OutOfnvidia.com/gpu`, `NodeAffinity` or `TopologyAffinityError`. The last one is a classic cause of GPU pods that fail after scheduling, when the Topology Manager `restricted/single-numa-node` policy cannot align the devices.
2. **Cgroup hierarchy.** The kubelet computes the QoS class and creates the pod-level cgroup under the QoS parent, at `kubepods.slice/kubepods-<qos>.slice/kubepods-<qos>-pod<uid>.slice`. It sets pod-level limits when that is enabled.
3. **Pod directories.** The kubelet creates the pod's data directories under `/var/lib/kubelet/pods/<uid>/`, including `volumes/`, `plugins/`, `etc-hosts` and the container directories.
4. **Volumes.** The volume manager waits until every volume in the spec is mounted. An `emptyDir` becomes a directory or a tmpfs mount. A `configMap`, `secret`, `projected` or `downwardAPI` volume is a tmpfs filled with data from the API. A PVC takes three steps. The cloud attach/detach controller attaches the block device to the node. The kubelet then calls the CSI `NodeStageVolume` to format and mount the device at a global staging path. Finally it calls `NodePublishVolume` to bind-mount that path into the pod directory. A `hostPath` volume only has its path checked. Until every mount succeeds, you see the pod stay in `ContainerCreating`, with events such as `FailedMount` or `FailedAttachVolume`. Details are in 5.17.
5. **Pull secrets.** The kubelet resolves `imagePullSecrets`, the ServiceAccount's secrets and kubelet credential providers.
6. **Device plugin allocation.** For extended resource requests, the kubelet's device manager calls the plugin's `Allocate` RPC over its gRPC socket in `/var/lib/kubelet/device-plugins/`. The response lists environment variables such as `NVIDIA_VISIBLE_DEVICES=GPU-uuid...`, device nodes, mounts, annotations and CDI device names. Those values are merged into the CRI container config. The CPU manager's static policy assigns exclusive CPUs, and the memory and topology managers choose NUMA nodes.
7. **Sandbox and containers.** Last, the kubelet calls `RunPodSandbox` over CRI, then creates the containers.

If your GPU pod fails right after it was scheduled, look at the node admission step first.

The difference between scheduling and admission is easy to miss. The scheduler works from the totals it knows about, such as the number of free GPUs on a node. The kubelet works from the actual state of that node at the moment the pod arrives, including which NUMA node each device sits on and which CPUs are already pinned. A pod can pass the first check and fail the second, because the totals looked fine while the layout did not. That gap is the reason admission failures feel surprising, and the reason to read the kubelet side of the story when the scheduler looked satisfied.

### 4. Sandbox creation and networking

![Pod sandbox creation and networking](/img/linux-prelims/72b-k8s-sandbox-networking.jpg)

*Figure: Sandbox, CNI and IP assignment during pod start.*

The sandbox gives the pod its network, so `RunPodSandbox` builds it before any app container starts. The containerd CRI plugin does this in three steps.

Think of the sandbox as the front door and the hallway of an apartment. Before anyone moves furniture into the rooms, the building needs a door with an address and a path to the street. The pause container holds that space open. The app containers are the rooms, and they join the hallway that already exists. That is why a container can restart without losing its IP address, a point the checkpoint questions return to.

1. The plugin pulls the **pause** image if it is missing, and creates the sandbox metadata. It creates the network namespace at `/var/run/netns/cni-<uuid>` and the pod cgroup scope. Then it starts the pause container with new network, IPC and UTS namespaces. A PID namespace is optional.
2. The plugin calls CNI `ADD` with the sandbox's netns path and pod metadata such as `K8S_POD_NAME`. A typical bridge or veth CNI creates a veth pair and moves one end into the pod netns as `eth0`. It attaches the other end to a host bridge, or leaves it routed. IPAM allocates an IP from host-local ranges, Calico block affinity or Cilium CRDs. The CNI then adds routes and neighbour entries, and programs iptables or eBPF for policy. Overlay CNIs set up VXLAN, Geneve or IP-in-IP tunnels per node. Routed CNIs, such as Calico BGP or Cilium native routing, advertise pod CIDRs instead. Details are in 5.13 and 5.14.
3. The CNI returns the IPs, and the sandbox is ready. You then see `podIP` in status, which the kubelet reports, and the kubelet creates `/etc/hosts` and `/etc/resolv.conf` for the pod. The nameserver is the cluster DNS IP. The search domains are `ns.svc.cluster.local svc.cluster.local cluster.local`, and `ndots:5` is set.

When CNI fails, the events show `FailedCreatePodSandBox ... failed to set up sandbox container network`. The common causes are a missing CNI binary or config, an exhausted IP pool, corrupted IPAM state, MTU or route conflicts, and a CNI agent that has not started yet. Nodes stay `NotReady` until that agent runs.

A practical way to debug this is to work outward from the node. Check that the CNI configuration file exists in its directory, then check that the plugin binary is present and executable. Next check the IP pool for exhaustion, and last check the agent that programs the routes. Each of those checks rules out one cause, and they are quick to run on a single node.

### 5. Images and containers

Each container starts in a fixed order. Init containers run one after another, and then the app containers start together.

1. **Pull.** The kubelet decides based on `imagePullPolicy` (`IfNotPresent`, `Always` or `Never`). It calls `PullImage` with credentials, and reports `Pulling` and `Pulled` events. `Pulled` includes the duration. containerd turns the tag into a manifest or index, then a config, then layers. It downloads layers in parallel, resumes them when needed, verifies digests, and unpacks the layers into the snapshotter, which uses overlayfs. Large images dominate start time. By default, `serializeImagePulls` is `true`, so the kubelet pulls one image at a time on each node. When you set it to `false`, `maxParallelImagePulls` controls how many pulls run at once. The kubelet also enforces `registryPullQPS/Burst`. A cold start of 100 GPU nodes pulling 20 GB each is a registry and bandwidth problem (5.1).
2. **Create.** The CRI plugin builds the OCI runtime spec, `config.json`. It sets the process args, env, cwd and user. It defines the mounts: the rootfs overlay, `/proc`, `/sys`, `/dev`, `/dev/shm`, volume bind mounts from `/var/lib/kubelet/pods/...`, `/etc/hosts`, `/etc/resolv.conf` and the termination log. The container joins the sandbox's network, IPC and UTS namespaces, and gets its own mount and PID namespaces unless they are shared. Its cgroup path sits under the pod's cgroup, and resource limits become cgroup v2 files. The spec also covers capabilities, seccomp, AppArmor and SELinux, devices (`linux.devices` and the cgroup device allow rules), annotations, and CDI or NVIDIA edits.
3. **Start.** containerd launches the shim, which calls `runc create`. That sets up namespaces, mounts the rootfs with `pivot_root`, applies cgroups, drops capabilities and installs seccomp. Then `runc start` execs the entrypoint. The process runs as a child of the shim, inside the container's PID namespace, as PID 1.
4. **Probes.** If a post-start hook is defined, it runs. Startup, readiness and liveness probes begin as configured. The kubelet runs exec probes through CRI `ExecSync`, inside the container. It starts HTTP, TCP and gRPC probes from the node network to the pod IP. A readiness change updates the `Ready` condition. The EndpointSlice controller then adds or removes the pod IP in Service endpoints (5.10).

Each of these steps leaves artefacts you can inspect on the node. Run the block below against a running container. It reads the namespaces, cgroup files, capabilities, mounts and devices.

These artefacts make the abstract stages concrete. The namespace links show what the container shares with the pause container. The cgroup files show what the kernel is enforcing right now. The mount list shows which volumes are really visible inside the container. If Kubernetes reports one thing and the kernel shows another, trust the kernel, because it is the component that actually enforces the rules.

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

Compare the inode numbers with those of the pause container. The `net`, `ipc` and `uts` namespaces should match, while `pid` and `mnt` should differ.

### 6. Running state

Once a pod runs, the node keeps reporting on it, and the kernel keeps enforcing its limits. Several background loops handle this work.

Two different systems share this work. The kubelet reports and decides, and the kernel enforces. When a container uses too much memory, the kernel acts at once, with no help from Kubernetes. When the node runs short of memory overall, the kubelet acts through eviction, using the signals it can see. Knowing which system did what tells you where to look next, which is why the memory section splits the two cases.

The node Lease is renewed every 10 s. Node status is posted every 5 minutes, or sooner when it changes. Pod status is updated when something changes, in batches.

cAdvisor, which runs inside the kubelet, scrapes cgroup stats for `kubectl top` and metrics-server. The same numbers are served by the summary API at `/stats/summary`.

The runtime pipes container stdout and stderr into files under `/var/log/pods/...`, which you can find as `/var/log/pods/<ns>_<name>_<uid>/<container>/<restart>.log`, in the CRI format `timestamp stream tag message`. The kubelet rotates those files using `containerLogMaxSize` and `containerLogMaxFiles`. When you run `kubectl logs`, the request goes from the API server to the kubelet, which uses `serverTLSBootstrap`, and then reads the file.

Memory limits are the first kernel rule to check. When a container breaks its memory cgroup limit, the kernel OOM killer kills processes in that cgroup. With `memory.oom.group`, it can kill the whole group. The kubelet then sees the container exit with `OOMKilled`. Node-wide memory pressure works differently. It triggers kubelet eviction when a threshold is crossed, such as `memory.available<100Mi` for the hard threshold, and soft thresholds have a grace period. The kubelet ranks pods by QoS class and by usage over requests. Kernel OOM score adjustments make BestEffort processes, and Burstable processes over their requests, the preferred victims.

Several other kernel effects matter here. CPU throttling shows up in `cpu.stat` as `nr_throttled`. The memory cgroup charges page cache and tmpfs too. `pids.max` limits fork bombs, and the kubelet sets it through `podPidsLimit`. Node-level `fs.inotify` and file descriptor limits matter, along with the `conntrack` table size for Services, NUMA locality, hugepages, and IRQ and CPU isolation for latency-critical pods.

When a container exits and `restartPolicy` allows a restart, the kubelet restarts it in the same sandbox, with the same network namespace and IP, using backoff. If the sandbox itself dies, for example because the pause container was killed or the runtime restarted, the kubelet recreates the sandbox and the containers. The pod may then get a new IP.

Before you tune a node for latency, check which of these kernel effects your pods actually hit.

### 7. Termination

Termination starts with a deletion request, and several things happen at once. Knowing the order helps you see where a pod is waiting.

A useful way to remember termination is to think of a dinner party that is ending. Guests first stop receiving new invitations, so the door stays shut to newcomers. Then the host asks everyone to finish their last course, and the grace period is the time the host allows for that. Only when the time is up do the staff clear the tables, and the house is then reset for the next event. Each stage in the list has a similar job, and a stall at any stage holds up everything after it.

1. The deletion request sets `metadata.deletionTimestamp` and `deletionGracePeriodSeconds`, which defaults to 30 s, or to `terminationGracePeriodSeconds` if that is set. The pod moves to `Terminating`. That shows up as status, not as a phase.
2. Two things happen in parallel. The EndpointSlice controller removes the pod from Service endpoints. kube-proxy or the CNI on every node drops the rules eventually. This is the race: connections can still arrive for a few seconds. Meanwhile, the kubelet starts killing containers.
3. The kubelet runs `preStop` hooks, which count against the grace period. Then it sends `SIGTERM` to each container's PID 1, waits, and sends `SIGKILL` after the grace period. Init processes in PID namespaces ignore signals that have no handler. So an app that does not handle SIGTERM waits for SIGKILL. That is the "pod takes 30 s to die" symptom.
4. The runtime stops the containers and tears down the sandbox. CNI DEL releases the IP, deletes the veth and routes, and removes policy. The kubelet unmounts volumes with CSI `NodeUnpublishVolume`. It runs `NodeUnstage` and detach once the volume is unused. It deletes the pod cgroup and the pod directories, and releases device-plugin allocations and CPU-manager reservations.
5. Last, the kubelet reports the final status and sends a DELETE with grace period 0. That removes the Pod object from etcd. Owners and controllers see the removal, and they create replacements if needed.

A pod can stay in `Terminating` for several reasons. The kubelet may be unresponsive or partitioned, so the pod stays until the node returns or is deleted. A finalizer on the pod, which is rare, can also hold it. Processes in `D` state on a hung NFS or CSI mount cannot be killed. A volume can fail to unmount with `Device or resource busy` while files are still open. A runtime shim can hang, CNI DEL can fail, or a `preStop` hook can run past the grace period. Do not use `--force --grace-period=0` on StatefulSet pods or on pods with RWO volumes unless you are certain the node cannot still be running them. Otherwise you risk split brain and data corruption.

Think of a stuck termination as a line of dominoes. The pod cannot finish until each step finishes, and any step that hangs holds back all the steps after it. A process that cannot respond to a signal stops the container from exiting. A container that does not exit stops the sandbox from being torn down. A sandbox that stays up holds the volume open, and an open volume stops the cleanup. Find the first domino that is still standing, and the cause usually sits right there.

Eviction, preemption and deletion differ in who starts them. API-initiated eviction goes through the Eviction subresource and respects PodDisruptionBudgets. Drain and the autoscaler use it. Node-pressure eviction is started by the kubelet and ignores PodDisruptionBudgets. Both end in graceful termination. Preemption is when the scheduler deletes lower-priority pods to place a higher-priority one, and it also terminates gracefully. Training jobs should treat SIGTERM as "checkpoint now".

A simple way to keep these apart is to ask who pulled the trigger. A person or a tool asked for the removal, as with a drain or a delete. The node pulled the trigger because it was short on memory or disk. The scheduler pulled the trigger because a more important pod needed a place. The three paths look similar from the pod's side, which is why the reason recorded on the pod matters so much when you investigate.

Give training jobs a grace period long enough to write a checkpoint, and treat SIGTERM as the signal to start one.

This is the same lesson as the previous chapter, seen from the node. A training process that treats SIGTERM as a request to save its state turns a forced stop into a planned pause. The grace period must be long enough for that save to finish, or the save is cut off partway. Set the period from a real measurement of how long a checkpoint takes, plus a margin, rather than from a guess.

### 9. Debugging by lifecycle stage

When you see a symptom, use this table to match it to the stage that produces it. Then run the first commands in that row.

The table is easiest to use as a question. Ask which stage the symptom belongs to, then run the first commands in that row. A symptom that appears after the container has started points to the run stage or readiness, and one that appears before a node was chosen points to admission or scheduling. Placing the symptom correctly saves you from reading logs in the wrong component.

| Stage | Symptom | First commands |
|---|---|---|
| Admission | `forbidden`, `exceeded quota`, webhook denied | API error text, `kubectl describe resourcequota`, webhook logs |
| Scheduling | Pending, no node | `kubectl describe pod` events, `kubectl get nodes -o wide`, taints, quota/queue (Kueue Workload) |
| Kubelet admit | `OutOf*`, `NodeAffinity`, `TopologyAffinityError`, `UnexpectedAdmissionError` | `describe pod`, kubelet logs; device plugin health |
| Volumes | `ContainerCreating`, `FailedMount`, `FailedAttachVolume`, `Multi-Attach error` | events, `kubectl get volumeattachment`, CSI logs, cloud console (5.17) |
| Sandbox/CNI | `FailedCreatePodSandBox` | CNI logs, `/etc/cni/net.d`, IPAM exhaustion, `crictl pods` |
| Image | `ErrImagePull`, `ImagePullBackOff` | events, `crictl pull`, credentials, rate limits, DNS |
| Create/start | `CreateContainerError`, `RunContainerError`, `StartError`, OCI runtime errors | `describe`, `journalctl -u containerd`, runc error text (bad mounts, cgroups, seccomp) |
| Run | `CrashLoopBackOff`, `OOMKilled`, `Error` | `logs --previous`, exit codes, node `dmesg` |
| Readiness | Running but `0/1` | probe events, app logs, port/path |
| Termination | `Terminating` forever | kubelet logs, `lsof`/`fuser` on mounts, process state, `crictl ps -a`, node health |

When your container never started, go to the stage named in its events before you read application logs.

### 11. Common mistakes

Watch for these mistakes. Each one maps to a stage covered earlier in the chapter.

A mistake is easier to remember when you can place it on the trace. Force-deleting a pod with an attached volume skips the termination steps that protect the data. Ignoring a readiness probe in favor of a liveness probe leads to restarts where the pod only needed time. Each of these errors skips one hand-off in the chain, and the chapter's stages show which hand-off that was.

Do not assume `Pending` always means scheduling. It also covers image pulls, volume mounts and init containers. When the container never started, check the events and the kubelet and runtime logs, not only `kubectl logs`.

Confusing readiness with liveness leads you to kill slow-starting pods. The endpoint-removal race on termination is easy to forget. Ignoring SIGTERM, or setting grace periods too short for checkpoints, causes the same kind of trouble.

Force-deleting pods with attached RWO volumes, or pods in StatefulSets, is risky. Remember tmpfs, `/dev/shm` and page cache when you set memory limits. Overlooking CNI IPAM exhaustion and conntrack limits shows up at scale.

Treating GPU allocation as "magic" leaves you stuck when a container cannot see its GPU. Check the device plugin health, the runtime configuration and the cgroup device filters. Finally, running image pulls and CSI attaches serially at scale, without pre-staging, is a mistake to avoid.

Before you scale a rollout, confirm that image pulls and volume attaches are pre-staged.

A rollout multiplies every delay. If one pod waits a few minutes for an image, a hundred pods waiting at once can saturate the registry and the storage backend, and the rollout slows for everyone. Pre-staging spreads the cost out before the rollout starts, so the rollout itself is mostly bookkeeping. Treat pre-staging as part of the rollout plan, not as an optional extra.

### 12. Interview angles

Each question below maps to a stage in this chapter.

Answer each question by naming the stage first and then the component that owns it. That habit gives a clear answer even when you do not remember every detail. An interviewer will usually follow up on the stage you name, so know the stage well.

- "Describe everything that happens from `kubectl apply -f pod.yaml` until the process runs."
- "What does the kubelet do in its sync loop? What is PLEG?"
- "How is the pod network namespace created and wired? When is CNI called?"
- "How does the NVIDIA device plugin give a pod a GPU? What stops another pod from using it?"
- "How is a memory limit enforced? What happens at OOM? What is evicted vs OOM-killed?"
- "Walk through pod termination. Why do pods drop traffic during rolling updates, and how do you fix it?"
- "A pod is stuck in ContainerCreating. How do you find out why?"
- "How do you measure and reduce pod startup time for large images?"

### Checkpoint questions (20)

<details>
<summary>1. Why can a Pod stay in `status.phase: Pending` even after `kube-scheduler` has already bound it to a node (`PodScheduled=True`)?</summary>

If you look at a Pod, you see that it stays in `phase: Pending` until every init container has finished and every regular application container has been created, with at least one of them running. So a Pod that is already scheduled still shows `phase: Pending` while it waits for CSI volume attachment or mounts, CNI sandbox creation, a 25 GB image pull (`Pulling`), or a long-running `initContainers` step. In those cases the container state reads `Waiting: ContainerCreating` or `Init:0/1`.
</details>

<details>
<summary>2. What causes a Pod that already passed `kube-scheduler` to fail immediately on the node with `TopologyAffinityError`?</summary>

`kube-scheduler` checks node-level sums: allocatable CPUs, memory, and the total `nvidia.com/gpu` count. It does not know the exact allocation state of each NUMA node inside the node. If the kubelet runs the Topology Manager with the `restricted` or `single-numa-node` policy, the kubelet checks at node admission whether the requested GPUs, RDMA NICs and exclusive CPUs can all come from the same NUMA node. If fragmentation from existing pods makes that impossible, the kubelet rejects the Pod with `TopologyAffinityError`.
</details>

<details>
<summary>3. If you run `ls -l /proc/$PID/ns` on the `pause` container and on your `trainer` container in the same Pod, which namespace inode numbers are identical and which are different?</summary>

In the `net` namespace you see one shared network stack, so both containers have the same IP, ports and routing table. The `ipc` namespace (System V IPC and POSIX message queues) and the `uts` namespace (hostname) are shared too. So is `cgroup`, or the user namespace if one is enabled. The `mnt` namespace differs, because each container has its own overlayfs root and volume bind mounts. The `pid` namespace also differs by default. It is shared only when `shareProcessNamespace: true` is set on the Pod spec, and then it is shared with `pause` as well.
</details>

<details>
<summary>4. Walk through the exact two-step CSI volume mount sequence (`NodeStageVolume` -> `NodePublishVolume`) inside `/var/lib/kubelet/pods/<uid>/`.</summary>

After the control-plane `attachdetach` controller attaches the cloud disk or block device to the node, through a `VolumeAttachment`, two steps mount it. First, `NodeStageVolume` runs once per volume per node. The CSI node plugin formats the device if this is its first use, and mounts it at a node-global staging directory, `/var/lib/kubelet/plugins/kubernetes.io/csi/.../globalmount`. That lets you run several pods on the same node against one device mount. Second, `NodePublishVolume` runs once per pod that mounts the volume. The plugin bind-mounts from the global staging path into the pod's directory, `/var/lib/kubelet/pods/<pod-uid>/volumes/kubernetes.io~csi/<pvc-name>/mount`. `runc` then bind-mounts that path into the container's mount namespace.
</details>

<details>
<summary>5. In *Networking and Kubernetes* Chapters 3 and 4, what environment variables and stdin data does `containerd` pass to the CNI plugin binary during `RunPodSandbox`, and what does the CNI return?</summary>

During `RunPodSandbox`, `containerd` runs the CNI binary at `/opt/cni/bin/<plugin>`. It passes the JSON network configuration from `/etc/cni/net.d/` on stdin, such as `05-cilium.conf` or `10-calico.conflist`. It also sets `CNI_COMMAND=ADD`, or `DEL` on teardown, `CNI_CONTAINERID=<sandbox-id>`, `CNI_NETNS=/var/run/netns/cni-<uuid>`, `CNI_IFNAME=eth0`, `CNI_PATH=/opt/cni/bin`, and `CNI_ARGS="K8S_POD_NAMESPACE=...;K8S_POD_NAME=...;K8S_POD_INFRA_CONTAINER_ID=..."`. The CNI wires the veth pair or eBPF programs, and calls its IPAM plugin. It then prints a JSON result to stdout. That result holds `cniVersion`, `interfaces`, `ips` (the Pod IPv4 or IPv6 CIDR and gateway), `routes` and `dns`.
</details>

<details>
<summary>6. Why does `kubelet` generate `/etc/hosts` and `/etc/resolv.conf` at the Pod level, and what does `ndots:5` in `/etc/resolv.conf` mean?</summary>

All containers in a Pod share one network namespace and one hostname. So `kubelet` writes `/var/lib/kubelet/pods/<uid>/etc-hosts` and a shared `resolv.conf`, which is bind-mounted into every container:
```text
nameserver 10.96.0.10
search team-a.svc.cluster.local svc.cluster.local cluster.local
options ndots:5
```
`options ndots:5` tells the C library resolver that any hostname with fewer than 5 dots, such as `redis` or `qdrant.data`, must be tried against the `search` domains first. Those are `qdrant.data.team-a.svc.cluster.local` and `qdrant.data.svc.cluster.local`. Only after that does the resolver query the name as an absolute external FQDN.
</details>

<details>
<summary>7. How does `kubelet` allocate specific GPUs to a Pod, and what two kernel mechanisms stop a container allocated 2 GPUs from accessing the other 6 GPUs on an 8-GPU node?</summary>

1. During `syncPod`, the kubelet's Device Manager calls the `Allocate` gRPC method on the NVIDIA device plugin's Unix socket, `/var/lib/kubelet/device-plugins/nvidia-gpu.sock`. The call returns the UUIDs or CDI IDs of 2 free GPUs, such as `GPU-0` and `GPU-1`.
2. When `containerd` and the NVIDIA Container Runtime or CDI create the container, two kernel mechanisms enforce isolation. The first is the mount namespace (`mnt`). Only `/dev/nvidia0` and `/dev/nvidia1`, plus `/dev/nvidiactl` and `/dev/nvidia-uvm`, are created or bind-mounted under `/proc/$PID/root/dev/`. So `/dev/nvidia2..7` do not exist in the container's `/dev`. The second is the cgroup v2 eBPF device controller (`DEVCG_ACC_MKNOD`/`OPEN`). An eBPF program attached to the container's cgroup rejects `open()` on the device numbers for GPUs `2..7`, even if a process calls `mknod` on them.
</details>

<details>
<summary>8. What is the Kubelet `PodResourcesLister` gRPC socket (`/var/lib/kubelet/pod-resources/kubelet.sock`), and why does `dcgm-exporter` need it?</summary>

The socket at `/var/lib/kubelet/pod-resources/kubelet.sock` is the kubelet's local, read-only gRPC interface, the PodResourcesLister. Hardware metrics on the host, such as `DCGM_FI_DEV_GPU_UTIL`, temperature, XID errors and NVLink bandwidth, are indexed by physical GPU UUID or minor number, such as `gpu=0..7`. The NVIDIA driver knows nothing about Kubernetes Pod names or namespaces. So `dcgm-exporter` calls the `List` RPC on that socket. It learns which `(namespace, pod_name, container_name)` owns each GPU device ID. It then adds `pod="..."`, `namespace="..."` and `container="..."` labels to every Prometheus metric series.
</details>

> **dcgm-exporter 4.9.0 version note.** dcgm-exporter 4.9.0 (2026-11-06) renamed many default metrics and changed some units. For example `DCGM_FI_DEV_GPU_UTIL` (percent) became `DCGM_FI_DEV_GPU_UTIL_RATIO` (0 to 1), and `DCGM_FI_DEV_FB_USED` (MiB) became `DCGM_FI_DEV_FB_USED_BYTES`. The metric names in this chapter are the 4.8.x names. On a 4.9.0 exporter use the full mapping in 17.4, and change thresholds together with the unit.

<details>
<summary>9. By default in `kubelet`, why does pulling one 25 GB training image block all other image pulls on the same node, and what setting controls this?</summary>

By default, `KubeletConfiguration.serializeImagePulls` is `true`. So the kubelet sends only one `PullImage` CRI call at a time on the node. While one pod pulls and unpacks a 25 GB PyTorch image over 3 minutes, even a tiny 5 MB `busybox` or monitoring pod scheduled to that node waits in `Waiting: PodInitializing` or `ContainerCreating` for the pull lock. On nodes with fast NVMe disks and high-bandwidth networks, you can set `serializeImagePulls: false` and `maxParallelImagePulls: 4`, or a value of 3 to 5 concurrent pulls. That way one large pull cannot block the whole node.
</details>

<details>
<summary>10. How does `kubelet` execute `exec` probes versus `httpGet`/`tcpSocket`/`grpc` probes, and what CNI firewall rule does this require (*Networking and Kubernetes*, Chapter 4)?</summary>

- **`exec` probe:** The kubelet calls CRI `ExecSync` through `containerd`. The shim and `runc` then run the probe command inside the container's own namespaces and cgroups. Frequent, heavy `exec` probes use the container's CPU, memory and PIDs.
- **`httpGet`, `tcpSocket`, and `grpc` probes:** The kubelet runs in the host network namespace. It opens a connection from the node's local IP to `<podIP>:<port>`. As *Networking and Kubernetes* Chapter 4 warns, every CNI plugin and `NetworkPolicy` implementation must allow traffic from the local host node into all Pods on that node. Otherwise a `default-deny-ingress` `NetworkPolicy` blocks the kubelet's own health probes, and healthy Pods fail their liveness and readiness checks.
</details>

<details>
<summary>11. On a Linux node with `cgroupDriver: systemd` and cgroup v2, what is the exact `/sys/fs/cgroup` path for a `Burstable` container, and which files record CPU throttling and OOM kills?</summary>

The path is `/sys/fs/cgroup/kubepods.slice/kubepods-burstable.slice/kubepods-burstable-pod<pod_uid_with_underscores>.slice/cri-containerd-<container_id>.scope/`. Inside it, you find `cpu.max`, which holds the CFS quota and period, for example `400000 100000` for 4 CPUs. `cpu.weight` holds the shares. CPU throttling shows in `cpu.stat`, so check `nr_periods`, `nr_throttled` and `throttled_usec`. `memory.max` is the hard RAM limit, and `memory.current` covers RAM, tmpfs and page cache. OOM kills show in `memory.events`, in the `oom` and `oom_kill` counters.
</details>

<details>
<summary>12. What is the difference between a Kernel Cgroup OOM Kill (`OOMKilled`, exit code 137) and a Kubelet Node-Pressure Eviction (`Phase: Failed, Reason: Evicted`)?</summary>

- **Kernel cgroup OOM kill:** This happens synchronously in the Linux kernel (`mm/oom_kill.c`). It fires when a container's memory usage (`memory.current`) reaches its own cgroup limit (`memory.max`, which is set from `resources.limits.memory`). It also fires when the host kernel runs completely out of physical memory. The kernel sends `SIGKILL` (137) to the process. The kubelet sees the container exit, and restarts it in place if `restartPolicy` allows.
- **Kubelet node-pressure eviction:** The kubelet's eviction manager starts this in user space, when node-wide available memory or disk drops below `evictionHard`, for example `memory.available < 100Mi` or `nodefs.available < 10%`. The kubelet ranks pods in the order `BestEffort`, then `Burstable` pods that exceed their requests, then `Guaranteed`. It fails the whole Pod with `Phase: Failed, Reason: Evicted`. The owning controller then reschedules a replacement on a healthier node.
</details>

<details>
<summary>13. What is the difference between `kubelet_pod_start_duration_seconds` and `kubelet_pod_start_sli_duration_seconds`?</summary>

- **`kubelet_pod_start_duration_seconds`:** This is the total wall-clock time on the node. It runs from when the kubelet first sees the Pod bound to the node, until all its regular containers are running. It includes image pull time.
- **`kubelet_pod_start_sli_duration_seconds`:** This is the Kubernetes SIG-Scalability Pod Startup SLI. It subtracts image pull time and init container runtime. So platform teams can measure pure kubelet, CRI, CNI and volume mount overhead, whether the image is 20 MB or 25 GB.
</details>

<details>
<summary>14. When a container inside a Pod crashes and is restarted by `kubelet`, does the Pod get a new IP address?</summary>

**No.** The Pod's network namespace, its `eth0` interface and its IP address belong to the `pause` sandbox container. When an application container restarts, you see its RESTARTS count go from `0` to `1`. The kubelet calls `CreateContainer` and `StartContainer` inside the existing `pause` sandbox, so the Pod IP and mounted volumes stay the same. A Pod gets a new IP on the same node only if the `pause` sandbox container itself is killed or recreated.
</details>

<details>
<summary>15. Why does a container whose entrypoint is a shell script (`#!/bin/sh`) or a bare C/Python process that doesn't register a `SIGTERM` handler always take exactly 30 seconds to terminate?</summary>

In Linux, PID 1 inside a PID namespace has special signal behavior. The kernel ignores any signal sent to PID 1, such as `SIGTERM` or `SIGINT`, unless PID 1 has registered a handler for it. If PID 1 is `/bin/sh`, or a process with no `SIGTERM` handler, the kubelet sends `SIGTERM`, and the kernel drops it. You see nothing happen for the whole `terminationGracePeriodSeconds`, which defaults to 30s. At `T+30s` the kubelet sends `SIGKILL`, which the kernel never ignores.
</details>

<details>
<summary>16. Why can a Pod stay stuck in `Terminating` even AFTER `kubelet` has sent `SIGKILL` (`kill -9`) to its container processes?</summary>

A process in uninterruptible kernel I/O sleep (`TASK_UNINTERRUPTIBLE`, which `ps aux` shows as `D` state) cannot handle any signal, including `SIGKILL`. This usually happens with a hung NFS, Lustre or Ceph mount whose storage server has become unreachable. The process cannot exit until the kernel I/O call returns or times out. Because of that, `runc` cannot destroy the container cgroup. CSI cannot unmount the busy volume, which returns `EBUSY`. So you see the Pod stay in `Terminating` until the storage mount recovers or the node is rebooted.
</details>

<details>
<summary>17. Compare API-Initiated Eviction (`kubectl drain`), Kubelet Node-Pressure Eviction, and Scheduler Preemption: which ones respect `PodDisruptionBudget` (`PDB`)?</summary>

- **API-initiated eviction** (`POST /api/v1/namespaces/.../pods/<name>/eviction`, used by `kubectl drain`, Cluster Autoscaler and Karpenter) strictly enforces PodDisruptionBudgets. If your eviction would break `minAvailable` or `maxUnavailable`, `kube-apiserver` rejects it with `429 Too Many Requests`.
- **Kubelet node-pressure eviction**, triggered by `memory.available < 100Mi` or `nodefs.available < 10%`, does not respect PodDisruptionBudgets. The node is in immediate danger of kernel OOM or disk exhaustion, so it must shed load at once.
- **Scheduler preemption**, which evicts lower-priority Pods to make room for a high-priority Pod, tries to respect PodDisruptionBudgets on a best-effort basis. It prefers victims that do not break a budget. It will still preempt a protected Pod if no other feasible node exists.
</details>

<details>
<summary>18. What is `spec.readinessGates` on a Pod (*Networking and Kubernetes*, Chapter 4), and when is it used?</summary>

Even after every container passes its `readinessProbe` (`ContainersReady=True`), an external load balancer may still need 10 to 20 seconds to register the new Pod IP and pass its health checks. An example is an AWS ALB or GCP NEG controller, which configures cloud target groups directly to Pod IPs. If you add an entry to `spec.readinessGates`, such as `conditionType: target-health.alb.ingress.k8s.aws/...`, keeps `Ready` from becoming `True`. That also stops a rolling update from terminating old Pods. `Ready` stays false until the external controller patches that custom condition to `True` in `pod.status.conditions`.
</details>

<details>
<summary>19. How do you find the host-side `veth` interface corresponding to a specific Pod's `eth0` interface?</summary>

1. Find the container's PID, which gives you the Pod's network namespace: `PID=$(crictl inspect $CTR | jq -r '.info.pid')`.
2. Inside that network namespace, check the peer interface index (`@if<N>`) of `eth0`: `nsenter -t $PID -n ip link show eth0`. The output looks like `2: eth0@if47: <BROADCAST,MULTICAST,UP,LOWER_UP> ...`.
3. On the **host** network namespace, look up interface index `47`: `ip link | grep '^47:'`. The result looks like `47: cali8a9b1c2d@if2`, or a `veth...` or `lxc...` name. You can then run `tcpdump -i cali8a9b1c2d -nn` on the host to capture only that Pod's traffic.
</details>

<details>
<summary>20. Summarize the six highest-impact optimizations to reduce 64-node GPU Pod startup time from 12 minutes to under 90 seconds.</summary>

1. **Eliminate cold registry pull storms.** Use a local pull-through cache with P2P distribution (`Spegel` or `Dragonfly`), or a lazy-pulling snapshotter (`SOCI` or `eStargz`), and pre-pull base images with a DaemonSet.
2. **Enable parallel image pulls on NVMe nodes.** Set `serializeImagePulls: false` and `maxParallelImagePulls: 4` in `KubeletConfiguration`, and keep `/var/lib/containerd` on dedicated PCIe Gen4/Gen5 NVMe.
3. **Avoid slow cloud block-volume attaches (`FailedAttachVolume`) for scratch and weights.** Read model weights from a pre-mounted shared parallel filesystem, such as Lustre, WEKA or VAST, or from a local NVMe cache using `emptyDir`. Do not attach 64 cloud EBS or PD volumes at job start.
4. **Set `fsGroupChangePolicy: OnRootMismatch`,** so the kubelet does not run `chown -R` over millions of dataset files before the container starts.
5. **Keep `initContainers` lightweight.** Never download 100 GB datasets inside an `initContainer` on every Pod boot.
6. **Tune `startupProbe` `periodSeconds`,** for example `2`–`5s`, so readiness changes as soon as the server initializes.
</details>

## 5.9 The kubelet and the node: CRI, cgroups, QoS classes, probes and eviction

### 1. What the kubelet does

![What the kubelet does](/img/linux-prelims/72c-k8s-kubelet-sync-loop.jpg)

*Figure: Kubelet sync loop, CRI and status reporting.*

The diagram shows the kubelet as a hub. Pods reach the node from three sources, shown at the top. Most come from the API server, which the kubelet watches for pods whose `spec.nodeName` is this node. The pod manager merges the sources and hands each pod to a worker. That worker drives everything else on the node: volumes, resource managers, the container runtime through CRI, and probes.

A useful way to hold the diagram in mind is a hotel front desk. Guests arrive from several entrances, which are the three pod sources. The desk checks each arrival, assigns a room and passes the job to a housekeeper for that room. Each housekeeper then calls on the laundry, the maintenance team and the phone system as needed. Every box in the diagram is a specialist that the pod workers call on. Nothing on the node reaches a pod except through this hub, which is why the kubelet is the first place to look when a pod on the node behaves strangely.

The kubelet has a long list of jobs. It registers the Node with its labels, capacity, allocatable, conditions, addresses and daemon endpoints. It runs the pods assigned to it through CRI, and it manages their cgroups and QoS. It mounts volumes, runs probes and reports status. It garbage-collects containers, images and logs, and it enforces eviction under pressure. It also exposes metrics and APIs, handles graceful node shutdown, and rotates its client and serving certificates.

Think of the kubelet as the building superintendent for one floor of a large office block. The superintendent does not own the tenants, and the head office sets the rules. The superintendent makes sure each tenant has power, water and a working lock, reports problems upward, and clears out old boxes from the hallways when space runs low. The job description is long because a node has many small duties that all have to be done on time.

Set the kubelet's behaviour in a `KubeletConfiguration` file rather than in flags. The kubelet reads that file through `--config`, and kubeadm typically writes it to `/var/lib/kubelet/config.yaml`. kubeadm also keeps a cluster-wide copy in the ConfigMap `kube-system/kubelet-config`. Per-node overrides arrive through `--config` or the drop-ins in `/etc/kubernetes/kubelet.conf.d/*.conf` in newer releases, and through `KUBELET_EXTRA_ARGS`. Dynamic kubelet config was removed, so you roll changes out with restarts. Inspect the live config with `kubectl get --raw "/api/v1/nodes/<node>/proxy/configz" | jq .kubeletconfig`.

A file is easier to review than a list of flags. You can read it in a pull request, compare two nodes with a diff, and keep it in version control next to the rest of the cluster's settings. Flags tend to scatter across unit files and scripts, and a setting that lives in three places is a setting that drifts. Using one file gives each node a single answer to the question of how it is configured.

For any change that disrupts running pods, drain the node before you restart the kubelet.

Draining first is the same courtesy you would extend to a colleague before you switch off the power in their office. The pods are moved to other nodes in an orderly way, and the restart then affects nothing that is still running. Skipping the drain turns a routine configuration change into an unplanned interruption for the workloads that happen to be on the node.

### 3. cgroups, QoS and node allocatable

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

Every pod on the node sits somewhere in this tree. The kubelet builds the `kubepods` cgroup and the QoS sub-slices when `cgroupsPerQOS` is on. It gives each pod a CPU weight in proportion to its requests (`cpu.weight`). It also enforces the **node allocatable** limit on the `kubepods` cgroup. Non-Guaranteed pods get pod-level cgroup limits, which are the sum of their container limits. With cgroup v2 and the MemoryQoS feature, `memory.min/memory.high` give soft protection and throttling before a pod reaches its hard limits. Check your release's status for that feature.

Read the tree as the floor plan of a building. The top level holds the rooms for the operating system and for all the pods. Under the pod room are separate wings for each quality class, and each pod gets its own small room inside its wing. The kubelet decides which wing a pod goes in, based on its QoS class, and the kernel then applies the limits for that room. That layout is why the tree matters when you debug: the path to a pod's cgroup tells you its class immediately.

#### Node capacity and allocatable

The scheduler places pods against allocatable, not raw capacity. The kubelet gets allocatable by subtracting the reservations and the hard eviction threshold from capacity.

Think of capacity as the total size of a fridge and allocatable as the space left after you reserve shelves for the milk, the eggs and the cleaning supplies that must always be there. The scheduler only fills the space that is left. If the reservations are too big, the node looks full while it is actually half empty for pods. If they are too small, the node accepts more pods than the system daemons can tolerate, and the daemons are the first things to suffer.

```text
Capacity (reported by kubelet: cpu, memory, ephemeral-storage, pods, hugepages-*, extended resources)
  − kube-reserved (kubelet, container runtime, node problem detector)
  − system-reserved (sshd, udev, systemd, other OS daemons)
  − eviction-threshold (hard)
  = Allocatable   ← what the scheduler uses for pod requests
```

`kubectl describe node` shows Capacity, Allocatable and Allocated resources, where Allocated is the sum of requests and limits. Reserve generously on GPU nodes. DCGM, the device plugin, CNI agents, log shippers, storage clients and the GPU driver stack all need CPU and memory. An unreserved node can die in surprising ways. The kernel OOM killer may take out kubelet or containerd, or SSH stops responding.

`enforceNodeAllocatable: ["pods"]` is the default, and it enforces only the pods limit. Enforcing `system-reserved` or `kube-reserved` requires dedicated cgroups and carefully sized values. Misconfigured enforcement kills system daemons.

The distinction matters because enforcement is a hard wall. Reserved memory is normally a promise the scheduler keeps, not a limit the kernel enforces on the system services. Turning on enforcement for the system services turns that promise into a wall around them. A wall set too low will kill a daemon that needed more room, so enforce only after you have measured what the daemons really use.

#### QoS recap (details in 5.7)

Guaranteed, Burstable and BestEffort decide three things: cgroup placement, OOM score and eviction order. The kernel OOM killer picks its victims by `oom_score`, which includes `oom_score_adj`. The kubelet sets -997 for Guaranteed pods and 1000 for BestEffort pods. Burstable pods land between those two values, in proportion to request and capacity. Critical kubelet and runtime processes have -999. System daemons without protection can still be killed if the node runs out of memory outside the pods cgroup.

A helpful picture is a set of lifeboats on a ship. The Guaranteed pods have the best seats and are the last to be asked to leave. Burstable pods have seats with conditions, and they leave before the Guaranteed ones when the boats are full. BestEffort pods have no reserved seat at all, so they are first in line when space is needed. The three classes are the same idea repeated across cgroups, OOM scores and eviction, which is why they are worth learning as one concept.

Size your reservations before you turn on enforcement, because a bad value kills system daemons.

A practical way to size reservations is to measure before you enforce. Run the node with enforcement off for a while, watch what the system daemons actually use under load, and set the reservation a comfortable margin above that peak. Only then turn enforcement on, and watch the daemons again. Measuring first turns a guess into a number you can defend in a review.

#### CPU limits and throttling in multithreaded code

CPU limits can behave in ways that surprise you. Take a container with a limit of 1 CPU. It gets 100 ms of CPU time in every 100 ms period, no matter how many threads it runs. A program with 5 busy threads can spend that whole 100 ms budget in its first 20 ms. The container is then throttled for the remaining 80 ms, even though the node may have idle CPU.

The way to picture a CPU limit is as a budget that refreshes every period. Each period the container gets a fixed amount of CPU time, and when the budget runs out, the container waits until the next period starts. With one thread, the budget lasts a long time. With several busy threads, the budget can run out early in the period, and every thread then waits in silence. The average looks fine, but the tail of the latency distribution grows, and those tail requests are often what users notice.

The effect shows up as latency that comes and goes. The application looks fine on average, but requests that arrive late in a period wait longer. Keep this in mind when you set a low CPU limit on a multithreaded service, and test its latency under load before you ship it.

### 4. Resource managers: CPU, memory, topology, devices

![Kubelet resource managers, probes and eviction](/img/linux-prelims/72d-k8s-resource-managers.jpg)

*Figure: CPU, memory, topology and device managers, plus probes and eviction.*

#### CPU Manager

The CPU Manager has two policies that matter for AI nodes. With `none`, the default, pods share all CPUs through CFS, and limits cause throttling.

The difference between the two policies is the difference between a shared kitchen and a private one. With the shared policy, every pod cooks in the same kitchen and waits its turn for the stove. With the static policy, a Guaranteed pod that asks for whole cores gets its own stove that nobody else uses. For a latency-sensitive inference server, the private stove removes most of the waiting. For a batch job that does not mind waiting, the shared kitchen is usually fine.

With `static`, a Guaranteed pod that requests integer CPUs gets exclusive cores. The kubelet removes those cores from the shared pool and pins the pod to them with `cpuset`. For AI work that means no CFS throttling, no cache or scheduler noise for data-loading threads, NUMA-local placement and deterministic latency for inference. The static policy needs Guaranteed QoS, integer CPU requests and reserved CPUs, set through `reservedSystemCPUs` or the CPU in `kubeReserved/systemReserved`. Its policy options include `full-pcpus-only`, which avoids sharing hyperthread siblings, plus `distribute-cpus-across-numa` and `align-by-socket`. Changing the policy means draining the node and deleting `/var/lib/kubelet/cpu_manager_state`.

Containers in Burstable or BestEffort pods, and containers with non-integer requests, use the shared pool. Use `static` on nodes where the workloads are Guaranteed pods with whole-core requests.

### 5. Probes

Picture a container that is up but still loading its model. Until it finishes, a check against its port tells you nothing useful. The kubelet runs three kinds of probe for each container, on a timer. Each one asks a different question, and each failure leads to a different action. The table shows what each probe asks and what happens when it fails.

Think of the three probes as three different questions a receptionist might ask a visitor. The startup probe asks whether the visitor has finished arriving, and nobody else is asked anything until the answer is yes. The readiness probe asks whether the visitor is ready to take a call right now, and a no means the call is sent elsewhere for the moment. The liveness probe asks whether the visitor has fainted, and a no means someone must help them up. Each question has a different consequence, so each probe needs its own design.

| Probe | Question | On failure |
|---|---|---|
| **startupProbe** | Has the app finished starting? (disables the others until it succeeds) | Container killed and restarted per restartPolicy after `failureThreshold` |
| **readinessProbe** | Can it serve traffic now? | Pod marked NotReady; removed from Service endpoints; not restarted |
| **livenessProbe** | Is it stuck? | Container killed and restarted |

The handlers are the checks themselves. `exec` runs a command inside the container, and exit code 0 counts as success. `httpGet` succeeds on 2xx or 3xx responses. `tcpSocket` checks the connection, and `grpc` uses the gRPC health protocol. Timing comes from a few parameters. `initialDelaySeconds` sets the wait before the first run. The defaults are 10 for `periodSeconds`, 1 for `timeoutSeconds` and 3 for `failureThreshold`. You also set `successThreshold`. `terminationGracePeriodSeconds` sets a probe-level override for liveness kills.

HTTP, TCP and gRPC probes come from the kubelet on the node, and they reach the pod IP. That means NetworkPolicy and host firewalls must allow node-to-pod traffic. An `exec` probe runs through CRI inside the container. Each one forks a process, which is expensive at high frequency and in minimal images, so avoid shell-heavy probes.

A startup probe handles slow starts, such as LLM weights loading, CUDA graph capture or large dataset indexing. The allowed startup time is `failureThreshold × periodSeconds`. With the default `failureThreshold` of 3 and a `periodSeconds` of 10, the container gets 30 seconds to come up. A startup probe with a longer window keeps a slow start from turning into a liveness kill loop.

Liveness probes must be local and cheap. Check that the process is not deadlocked, and do not check external dependencies. A database outage must not restart every app pod. For stateful or long-running training workers, consider omitting the liveness probe, because a restart is destructive for them.

A liveness probe that checks a database is like a receptionist who calls the bank whenever a visitor asks a question. If the bank is slow, every visitor gets flagged as broken at once, and they are all sent home together. The safer design checks only what the process itself controls, so a failure means the process really is stuck and a restart will help.

Readiness probes should pass only when the model is loaded and a tiny inference works. Flip the probe to not-ready during graceful shutdown or drain, and keep the endpoint cheap. Timeouts deserve attention too. The default 1 s is often too short on busy nodes. CFS throttling can fail the probes of otherwise healthy pods that have CPU limits, so set a realistic `timeoutSeconds`.

A readiness probe that passes too early sends traffic to a server that cannot answer. A readiness probe that fails too often takes a working server out of rotation for no good reason. The balance is to make the probe reflect the work the server must do, and to keep it cheap enough to run often without adding load.

Probe results appear in events, such as `Unhealthy: Readiness probe failed: ...`, and in the `prober_probe_total` metric. **Readiness gates** (`readinessGates`) let external controllers add conditions that must be true, such as load balancer registration for cloud LBs.

### 6. Node-pressure eviction

Picture a node whose memory use creeps upward. Nothing has crashed yet, but the eviction manager is already watching. It reads node signals from cAdvisor and cgroup stats on the kubelet's housekeeping cycle, about every 10 seconds, and compares them with thresholds. The setting `evictionPressureTransitionPeriod`, 5 minutes by default, does not control sampling. It is how long the node waits after a signal recovers before it clears the pressure condition. The table lists those signals and what each one measures.

The creeping case is the most dangerous because nothing looks wrong until it is too late. A node that jumps from calm to full in one step gives the kubelet no time to act. A node that climbs slowly gives the eviction manager many samples to notice the trend, and soft thresholds let it act before the situation becomes urgent. That is why the soft and hard thresholds exist as two separate lines.

| Signal | Meaning |
|---|---|
| `memory.available` | `capacity − working set` on the node (excluding reclaimable page cache accounted into inactive file) |
| `nodefs.available`, `nodefs.inodesFree` | Root filesystem (kubelet dir, logs, emptyDir) free space/inodes |
| `imagefs.available`, `imagefs.inodesFree` | Container image/writable layer filesystem (if separate) |
| `containerfs.*` | Newer split for container writable layers |
| `pid.available` | PIDs left |

Hard thresholds evict immediately, with grace 0 and a `SIGKILL`-like short grace. Soft thresholds are more patient. The condition must persist for `evictionSoftGracePeriod`, and the pod uses its grace period, up to `evictionMaxPodGracePeriod`. The kubelet tries to reclaim resources first. When disk is low, it garbage-collects dead containers and unused images. It also sets the node conditions `MemoryPressure`, `DiskPressure` and `PIDPressure`. Taints such as `node.kubernetes.io/memory-pressure:NoSchedule` keep new pods from scheduling onto the node.

When memory runs short, the kubelet picks victims in a fixed order. It starts with pods whose usage exceeds their requests, and BestEffort counts as request 0. Among those, lower priority goes first, then the pods furthest over their requests. For disk pressure, the order uses ephemeral storage usage over request, and then priority. Guaranteed pods are evicted last, and only if system daemons are the problem and nothing else is left. Evicted pods end `Failed` with the reason `Evicted`, and controllers recreate them elsewhere. Critical pods, meaning pods with priority `system-node-critical`/`system-cluster-critical` and static pods, are protected.

The order makes sense once you see the goal. The kubelet wants to free memory with the least harm to the work that matters most. Pods that are already over their request have, in a sense, borrowed memory they never reserved, so they are the first to return it. Within that group, lower priority goes first. Pods within their requests and Guaranteed pods are protected because the node promised them that memory.

Keep three kill mechanisms apart. The first is the **kernel OOM killer**, which acts inside a cgroup. It fires when a container exceeds its memory limit, or when the node runs out of memory faster than the kubelet can react. The process is killed, the container restarts according to policy, and the reason shows as `OOMKilled`. The second is *kubelet eviction*. It is graceful, works at pod level under node pressure, and ignores PDBs. The third is *API-initiated eviction/preemption/drain*, which respects PDBs and priority.

For AI nodes, set `evictionHard memory.available` large enough, several GiB, so the kubelet acts before the kernel OOM killer picks processes at random. Workloads with huge page cache and pinned memory can consume memory faster than the kubelet's housekeeping sample, which runs every 10 s. Prefer Guaranteed pods for important jobs. Keep `ephemeral-storage` requests on pods that write scratch data, so disk pressure does not arrive as a surprise.

Pick the `evictionHard` memory value before a training job fills the node, not after the first OOM.

The reason to choose the value early is that the first OOM is the most expensive teacher. By then the job has lost its progress and the node has already made a choice on your behalf. Picking the threshold while the node is calm lets you reason about it with a clear head, and it gives the kubelet room to act while there is still time for an orderly eviction.

#### Reading an OOMKilled container

Memory cannot be throttled the way CPU can. When a container uses more memory than its limit, the kernel has to stop the process. The container then restarts under its restart policy, and the pod records why. You can see that record with `kubectl describe pod`, in the `Last State` section.

The contrast with CPU is the key idea. A process that runs out of CPU time simply waits, and it can wait for a while without harm. A process that runs out of memory has no such option, because the memory it asked for is already in use. The kernel must therefore stop something, and the container restart is the quickest way to recover the memory. Setting the limit well above the real peak is the only way to avoid that stop.

The output below comes from a container with a memory limit of 100Mi. Look at `Reason: OOMKilled` and the exit code. The kernel kills the process with SIGKILL, so containers killed this way normally report exit code 137, which is 128 plus signal 9. The `Restart Count` shows how many times the container has restarted.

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

When you see this reason, compare the memory limit with what the workload really uses at its peak. Change the limit, or the workload, before you assume the node is at fault.

### 8. Node status, leases and failure behaviour

![Node status, leases and failure behaviour](/img/linux-prelims/72e-k8s-node-status-leases.jpg)

*Figure: Heartbeats, NotReady, taints and eviction timing.*

Picture a node that stops answering. The control plane has to decide whether the node is gone, and how long to wait before it moves the node's pods. Leases and status updates answer that question.

A useful analogy is a receptionist who stops calling in. The office keeps running for a while, because the staff know their jobs. But the manager eventually notices the silence and reassigns the visitors. The grace periods in this section are the time the manager waits before reassigning, and choosing them is a trade between patience and speed of recovery.

The kubelet renews a Lease named `kube-node-lease/<node>` every `nodeLeaseDurationSeconds/4`, which is 10 s. That is cheap. The kubelet also updates `Node.status` when something changes, or every `nodeStatusReportFrequency`, which is 5 min. The node controller waits for `--node-monitor-grace-period` after the last lease or status update, and then marks the node `Ready=Unknown`. That grace period was 40 s in older releases, and recent kube-controller-manager references list 50 s, so check the default for your Kubernetes version.

Nodes report the conditions `Ready`, `MemoryPressure`, `DiskPressure`, `PIDPressure` and `NetworkUnavailable`. Node-problem-detector adds extra conditions, such as `KernelDeadlock` or `GPUXidError`. Remediation controllers act on those extra conditions, as 5.32 and Part 17 cover.

The node lifecycle controller adds taints on its own. These include `node.kubernetes.io/not-ready` and `unreachable`, which use NoExecute with a default 300 s toleration. It also adds `memory-pressure`, `disk-pressure`, `pid-pressure`, `network-unavailable` and `unschedulable`, which is the taint a cordon applies. For GPU jobs that need fast recovery, shorten `tolerationSeconds` for those taints in the pod specs. For stateful workloads, consider longer values or manual fencing.

On systemd hosts, the kubelet takes a shutdown inhibitor lock, and `shutdownGracePeriod` controls how long that takes. When the node shuts down, the kubelet terminates pods in priority order, with regular pods first and critical pods last, within that budget. It then updates node status and lets the poweroff proceed. Combined with draining before maintenance (5.19), this prevents abrupt SIGKILLs of training pods during reboots. For a non-graceful node shutdown, apply the `node.kubernetes.io/out-of-service` taint after you confirm the node is down. StatefulSet pods and their volumes can then move.

A kubelet restart does not restart containers. The kubelet reconciles from the runtime state, and its checkpointed manager states persist. Those include `cpu_manager_state`, the device checkpoint and the memory manager state. A kubelet being down does not mean its pods are down. A NotReady node does trigger evictions, but only after the toleration period. While the kubelet is down, no probes, log rotation or volume operations happen.

Decide how long each workload should tolerate a NotReady node before its pods move.

### 11. Troubleshooting guide

Read the table from left to right. The first column is the symptom you see. The second is the most likely cause, and the third is the command or log that confirms it.

The table works best as a conversation. Start with the symptom you see on the node, find the cause in the middle column that fits it, and then run the check on the right to confirm. Several rows share a root cause, such as the probes row and the throttling row, so once you have confirmed one, the others are often explained too.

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
| Probes failing intermittently | CPU throttling, short timeouts, NetworkPolicy blocking node→pod | `cpu.stat`, probe events, policy |
| `kubectl logs/exec` fails TLS | Serving CSR unapproved | `kubectl get csr`, approve |
| Pods Pending on node with free GPUs | Device plugin not registered/unhealthy, allocatable 0 | `kubectl describe node`, plugin logs, kubelet device-plugin dir |
| Containers can't see GPUs after kubelet/plugin restart | Plugin restart without kubelet resync; runtime hook mis-config | restart order, `ListAndWatch` logs, checkpoint file |
| Time to start high | Serial image pulls, slow CSI, CNI | see 5.8 |

When a node turns NotReady, start with the kubelet journal. The probe and eviction rows follow the same pattern: check the cause in the middle column, then confirm it with the command on the right.

### 14. Common mistakes

The first mistake is running GPU nodes with no reserved resources and tiny eviction thresholds. The result is a surprise kernel OOM on the node. Enabling the `static` CPU manager without Guaranteed integer-CPU pods has no effect at all. Switching policies without draining the node and removing the state file causes trouble too.

Using `single-numa-node` for pods that need all 8 GPUs leads to guaranteed admission failures. Liveness probes that call external dependencies are another trap. So are a missing startup probe for slow model loads, and 1 s timeouts on throttled pods.

Assuming evictions respect PDBs is a mistake. Node-pressure eviction is not an API eviction, and it ignores PDBs. Letting image GC delete large ML images repeatedly is a mistake as well, and so is running tiny image disks. Chatty training logs can fill disks, which is why log rotation needs tuning.

Granting `nodes/proxy` RBAC broadly, and leaving anonymous or read-only kubelet ports on, are security mistakes. Forgetting to approve kubelet serving CSRs lets kubelet certificates expire. Changing the kubelet config on all nodes at once, without canaries, is the last mistake on this list.

Each of these is cheaper to catch on one canary node than across a full GPU pool.

### 15. Interview angles

These are the questions an interviewer tends to ask about the kubelet. Be ready to answer each one in your own words.

- "What does the kubelet do? Walk through its main loops and managers."
- "How is node allocatable computed? Why reserve resources?"
- "Explain QoS classes, OOM scores and eviction."
- "What is the difference between kernel OOM kill, node-pressure eviction and API eviction?"
- "What do the CPU, Memory and Topology Managers do? When would you use `static` and `single-numa-node` for AI?"
- "How do probes work and what are common mistakes?"
- "What happens when a node loses network connectivity to the control plane?"
- "How would you tune kubelet for an 8-GPU training node versus a 1-GPU inference node?"

### Checkpoint questions (20)

<details>
<summary>1. How do you inspect the live `KubeletConfiguration` running on a specific worker node from `kubectl`?</summary>

Ask the node's `/configz` endpoint through the API server proxy:
```bash
kubectl get --raw "/api/v1/nodes/<node-name>/proxy/configz" | jq .kubeletconfig
```
The output is the merged `KubeletConfiguration` that is active in memory on that kubelet right now.
</details>

<details>
<summary>2. What does `protectKernelDefaults: true` in `KubeletConfiguration` do?</summary>

With `protectKernelDefaults: true`, the kubelet refuses to start if any kernel sysctl differs from the values it expects. The checked parameters are `vm.overcommit_memory = 1`, `vm.panic_on_oom = 0`, `kernel.panic = 10`, `kernel.panic_on_oops = 1`, `kernel.keys.root_maxkeys = 1000000` and `kernel.keys.root_maxbytes = 25000000`. The kubelet does not change those host kernel tunables at runtime. You manage them declaratively during node bootstrap, with Ansible or Packer. This is how the setting supports CIS Kubernetes Benchmark compliance.
</details>

<details>
<summary>3. Where are `Guaranteed`, `Burstable`, and `BestEffort` Pods placed inside `/sys/fs/cgroup/kubepods.slice` when `cgroupsPerQOS: true` and `cgroupDriver: systemd` are used?</summary>

- **`Guaranteed` Pods:** They sit directly under `kubepods.slice/`, as `/sys/fs/cgroup/kubepods.slice/kubepods-pod<uid>.slice/cri-containerd-<id>.scope`.
- **`Burstable` Pods:** They sit under `kubepods.slice/kubepods-burstable.slice/kubepods-burstable-pod<uid>.slice/...`.
- **`BestEffort` Pods:** They sit under `kubepods.slice/kubepods-besteffort.slice/kubepods-besteffort-pod<uid>.slice/...`.

The `kubepods.slice` cgroup has its `memory.max` set to the node's **Allocatable** memory. With `enforceNodeAllocatable: ["pods"]`, user Pods combined can never encroach on `kubeReserved`, `systemReserved` and `evictionHard`.
</details>

<details>
<summary>4. Why is `reservedSystemCPUs: "0-3"` preferred over `kubeReserved.cpu` + `systemReserved.cpu` when using `cpuManagerPolicy: static` on a GPU node?</summary>

With `cpuManagerPolicy: static`, the kubelet has to know which physical CPU cores to keep in the shared pool. That keeps a user `Guaranteed` Pod off the cores that run the kubelet, containerd, sshd, kernel softirqs, and NVMe or NIC interrupts. `reservedSystemCPUs: "0-3"` names those cores explicitly. It reserves hardware threads `0..3`, which sit on NUMA node 0, for the OS and Kubernetes daemons. Every remaining core stays free for exclusive `cpuset` assignment.
</details>

<details>
<summary>5. What three requirements must a Pod meet to receive exclusive pinned CPU cores from `cpuManagerPolicy: static`, and what does `full-pcpus-only: "true"` add?</summary>

1. The Pod's QoS class must be **`Guaranteed`**, which means every container sets CPU and memory `requests == limits`.
2. The container must request a **whole integer number of CPUs**, such as `cpu: "8"` or `cpu: "16"`, not `cpu: "7500m"`.
3. With `cpuManagerPolicyOptions: { full-pcpus-only: "true" }` on an SMT (Hyper-Threading) server with 2 threads per physical core, the request must be a multiple of 2 vCPUs, such as 2, 4, 8 or 16. The kubelet then allocates complete physical cores, with both hyperthread siblings. Two different containers cannot share the L1 and L2 cache and execution units of one physical core. An odd request, such as `3`, is rejected at node admission with `SMTAlignmentError`.
</details>

<details>
<summary>6. Why does `kubelet` fail to start with `policy ... is not allowed to be changed` after you edit `cpuManagerPolicy` or `reservedSystemCPUs` in `/var/lib/kubelet/config.yaml`, and how do you fix it?</summary>

The kubelet saves its current CPU assignments and policy name in `/var/lib/kubelet/cpu_manager_state`. The memory manager keeps `/var/lib/kubelet/memory_manager_state`. If you change `cpuManagerPolicy`, from `none` to `static` for example, or change `reservedSystemCPUs`, without clearing that checkpoint file, the kubelet refuses to start. That protects live container `cpuset`s from corruption. Drain the node first, stop the kubelet, run `sudo rm -f /var/lib/kubelet/cpu_manager_state`, and then start the kubelet again.
</details>

<details>
<summary>7. Compare the four `topologyManagerPolicy` modes (`none`, `best-effort`, `restricted`, `single-numa-node`) and explain which to use for 1–4 GPU inference nodes vs. 8-GPU HGX training nodes.</summary>

- **`none`** is the default. It does no NUMA alignment between CPUs, memory, GPUs and NICs.
- **`best-effort`** stores the preferred NUMA affinity hint and tries to align resources on the fewest NUMA nodes. It still admits the Pod if alignment is impossible.
- **`restricted`** admits the Pod only if every requested resource fits on the minimum theoretical number of NUMA nodes for that request size. A 2-GPU pod needs 1 NUMA node, and an 8-GPU pod on a dual-socket server needs 2. Otherwise it rejects the Pod with `TopologyAffinityError`.
- **`single-numa-node`** admits the Pod only if all requested CPUs, memory, GPUs and NICs fit on one NUMA node. That covers 1 to 4 GPUs on one socket.

**Rule of thumb:** use `single-numa-node`, with `topologyManagerScope: pod`, on 1 to 4 GPU inference pools. That keeps CPUs, RAM, the GPU and the NIC from crossing the inter-socket UPI or Infinity Fabric link. Use `restricted` or `best-effort` on 8-GPU training pools, where one Pod intentionally spans both CPU sockets with all 8 GPUs.
</details>

<details>
<summary>8. What are the three gRPC methods of the Kubernetes Device Plugin API, and what does `GetPreferredAllocation` do on an 8-GPU NVLink/PCIe node?</summary>

Every device plugin, such as nvidia-device-plugin or an SR-IOV/RDMA plugin, registers with `/var/lib/kubelet/device-plugins/kubelet.sock`. It implements three methods.

1. **`ListAndWatch`** streams the device IDs, such as `GPU-uuid-0..7`, their health status (`Healthy` or `Unhealthy` on XID faults) and their NUMA topology hints to the kubelet.
2. **`GetPreferredAllocation`** runs when a Pod requests a subset of GPUs, such as 2 or 4 out of 8. The kubelet calls `GetPreferredAllocation(available_gpus, required_count)`, so the NVIDIA plugin can pick a topologically good subset. For example, it can pick 2 GPUs on the same NVLink bridge or PCIe switch, not 2 GPUs on opposite sockets.
3. **`Allocate`** runs during `syncPod`. It returns the exact `NVIDIA_VISIBLE_DEVICES` environment variables, the `/dev/nvidia*` device paths and the CDI annotations for the chosen GPUs.
</details>

<details>
<summary>9. How does `kubelet` compute `memory.available` for Node-Pressure Eviction, and why is it different from `free` in `/proc/meminfo`?</summary>

Linux uses free RAM for filesystem page cache, which appears as `Buffers` and `Cached` in `/proc/meminfo`. So raw `MemFree` is almost always near zero on a busy node, even when plenty of memory can be reclaimed. The kubelet reads cgroup memory stats from `memory.stat` instead, and it computes this value:

`memory.available = NodeCapacity - working_set`

Here `working_set` equals `total_usage - total_inactive_file`. In other words, it counts anonymous and heap memory, pinned memory, `/dev/shm` tmpfs and active file cache. It leaves out the easily reclaimable `inactive_file` page cache.
</details>

<details>
<summary>10. What is the difference between `evictionHard`, `evictionSoft`, and `evictionMinimumReclaim` in `KubeletConfiguration`?</summary>

- **`evictionHard`**, for example `memory.available: "2Gi"` or `nodefs.available: "10%"`: as soon as the signal drops below the hard threshold, the kubelet evicts Pods immediately, with a grace period of 0 seconds (`SIGKILL`).
- **`evictionSoft`** with **`evictionSoftGracePeriod`**, for example `memory.available: "4Gi"` with `"2m"`: if `memory.available` stays below 4Gi continuously for 2 minutes, the kubelet starts a graceful eviction. It honors the Pod's `terminationGracePeriodSeconds`, up to `evictionMaxPodGracePeriod`. That gives training jobs time to write an emergency checkpoint before they hit `evictionHard`.
- **`evictionMinimumReclaim`**, for example `memory.available: "1Gi"` and `imagefs.available: "5Gi"`: once an eviction is triggered, the kubelet keeps evicting and reclaiming until at least the threshold plus the minimum reclaim is free. For memory, that is `2Gi + 1Gi = 3Gi`. This stops the node from oscillating right at the threshold boundary.
</details>

<details>
<summary>11. In what exact order does `kubelet` choose which Pod to evict first during `MemoryPressure`?</summary>

The kubelet ranks all active Pods on the node into two tiers, and it evicts from the top of the list.

1. **Tier 1** holds Pods whose memory usage (`working_set`) exceeds their memory request. A BestEffort Pod has a request of 0, so any BestEffort Pod using more than 0 bytes lands in Tier 1, alongside Burstable Pods that exceed their request. Within the tier, the lowest `PriorityClass` goes first, and then the largest `(usage - request)` excess in bytes.
2. **Tier 2** holds Pods whose usage is at or below their memory request. That means Burstable Pods within their request, and Guaranteed Pods. The lowest `PriorityClass` goes first, and then the lowest usage. Guaranteed Pods and `system-node-critical` Pods are never evicted, unless system daemons themselves exceed reserved memory.
</details>

<details>
<summary>12. What is the difference between `nodefs` and `imagefs` in `kubelet` disk-pressure eviction?</summary>

- **`nodefs`** is the node's root filesystem, where `/var/lib/kubelet` lives. It holds Pod `emptyDir` volumes, which are backed by disk, the container logs in `/var/log/pods`, and kubelet state. When `nodefs.available` drops below 10%, the kubelet deletes dead Pods and containers. It then evicts the Pods that use the most ephemeral storage, meaning logs plus `emptyDir`.
- **`imagefs`** is the filesystem where `/var/lib/containerd` keeps pulled image layers and container writable layers. A dedicated NVMe partition for `/var/lib/containerd` separates `imagefs` from `nodefs`. Then pulling 30 GB of container images never fills the OS root disk, which is `nodefs`.
</details>

<details>
<summary>13. Why can a CPU-limited container (`limits.cpu: "2"`) fail its `httpGet` or `exec` `livenessProbe` even when the application has zero bugs, and how do you fix it?</summary>

A container with a strict CFS CPU quota, set by `limits.cpu`, can be throttled during a burst of request or garbage-collection activity. The Linux kernel then throttles every thread in the container for the rest of the 100ms CFS period. The count shows up as `nr_throttled` in `cpu.stat`. If you leave `livenessProbe.timeoutSeconds` at its default of `1` second, a few consecutive throttled periods can delay the HTTP `/healthz` handler past 1,000 ms. The kubelet then kills and restarts a healthy container. To fix it, raise `timeoutSeconds` on the probes to `5` to `10` seconds. You can also remove `limits.cpu` and keep `requests.cpu`, or use `cpuManagerPolicy: static`, so latency-sensitive servers are never CFS-throttled.
</details>

<details>
<summary>14. How do `nodeStatusUpdateFrequency` (`10s`) and `nodeStatusReportFrequency` (`5m`) work together with `kube-node-lease` to reduce API server load on a 5,000-node cluster?</summary>

In early Kubernetes, every kubelet PATCHed its entire heavy `Node.status` object every 10 seconds. That object held dozens of conditions, addresses, capacity and a list of the 50 largest container images on the node. At 5,000 nodes, that overwhelmed etcd.

Today the pattern is different.

- Every `10s`, which is `nodeStatusUpdateFrequency` or `nodeLeaseDurationSeconds/4`, the kubelet updates only its tiny Lease object in `kube-node-lease`. That object is about 200 bytes.
- The kubelet sends a full `Node.status` update only when a condition or capacity actually changes, or once every `5 minutes` (`nodeStatusReportFrequency`). That cuts etcd heartbeat write load by more than 95%.
</details>

<details>
<summary>15. How does Graceful Node Shutdown (`shutdownGracePeriod: 120s`, `shutdownGracePeriodCriticalPods: 30s`) work on a `systemd` Linux host?</summary>

When `shutdownGracePeriod` is configured, the kubelet takes a systemd delay inhibitor lock over D-Bus. You can list it with `systemd-inhibit --list`. When an operator or a cloud autoscaler starts an OS shutdown, through `systemctl reboot`, `poweroff`, or a spot termination ACPI signal, systemd delays the shutdown for up to `120s`. It also notifies the kubelet. The work then happens in two stages.

1. In the first `90s`, which is `120s` minus `30s`, the kubelet marks the node not-ready with a `Shutdown` condition. It terminates all regular user Pods, running their `preStop` hooks and sending `SIGTERM`, so training jobs can flush a final checkpoint.
2. In the final `30s`, set by `shutdownGracePeriodCriticalPods`, the kubelet terminates `system-node-critical` and `system-cluster-critical` Pods, such as the CNI, CSI and storage flushers. It then releases the systemd inhibitor lock, so the kernel powers off cleanly.
</details>

<details>
<summary>16. What are the differences between a Static Pod (`/etc/kubernetes/manifests`) and a `DaemonSet` Pod?</summary>

- **Static Pod:** The local kubelet manages it by reading a file on disk, `/etc/kubernetes/manifests/*.yaml`, with no dependency on kube-apiserver or kube-scheduler. It cannot reference `ConfigMap`s or `Secret`s. You cannot delete it with `kubectl delete pod`, because deleting the mirror Pod in kube-apiserver makes the kubelet recreate it immediately. Static Pods bootstrap etcd, kube-apiserver, kube-controller-manager, kube-scheduler and kube-vip.
- **`DaemonSet` Pod:** The `DaemonSet` controller in kube-controller-manager manages it, and kube-scheduler places it through kube-apiserver. It can mount `ConfigMap`s, `Secret`s and PVCs. It supports rolling updates across the fleet, and it runs node agents such as nvidia-device-plugin, dcgm-exporter, calico-node, cilium and fluent-bit.
</details>

<details>
<summary>17. Why is granting RBAC permission on `nodes/proxy` (`verbs: ["*"]` or `["get", "create"]`) equivalent to granting root/exec access to every Pod on every node?</summary>

The `nodes/proxy` subresource authorizes direct proxying to the Kubelet HTTPS API on port `:10250`. That API includes the `/exec`, `/run`, `/attach` and `/portForward` endpoints for every container on the node. An attacker, or a compromised monitoring ServiceAccount with `nodes/proxy` `create` or `get` permission, can run arbitrary commands inside any `kube-system` or tenant Pod on any node. That bypasses namespace-level `pods/exec` RBAC rules completely. Monitoring scrapers such as Prometheus should get only `nodes/metrics` and `nodes/stats` with `get`, and never `nodes/proxy`.
</details>

<details>
<summary>18. What do the `Node` Authorizer and `NodeRestriction` Admission Plugin prevent a compromised worker node's `kubelet` from doing?</summary>

Every kubelet authenticates to kube-apiserver as `system:node:<nodename>`, in the group `system:nodes`. If one worker node is compromised, two controls limit the damage. The Node Authorizer restricts `system:node:<nodename>` so it can read only the Secrets, ConfigMaps and PVs mounted by Pods scheduled onto that node. It cannot read Secrets belonging to Pods on other nodes. The NodeRestriction Admission Plugin limits the node to modifying its own Node object and the status of its bound Pods. It also forbids the kubelet from adding or modifying `node-role.kubernetes.io/*` or `node-restriction.kubernetes.io/*` labels on itself. A compromised worker therefore cannot relabel itself as a control-plane or trusted security node.
</details>

<details>
<summary>19. Why should `podPidsLimit` (and `evictionHard["pid.available"]`) be configured explicitly on multi-GPU training nodes?</summary>

A single 8-GPU PyTorch `torchrun` job starts 8 rank processes. Each of those starts 8 to 16 `DataLoader` worker processes, plus OpenMP or MKL thread pools and NCCL proxy threads. That easily creates 500 to 2,000 Linux tasks, or PIDs, per Pod. In Linux, every thread is a task that consumes a PID from `/proc/sys/kernel/pid_max`. Setting `podPidsLimit: 8192` (or `16384`) in `KubeletConfiguration` writes `pids.max` into each Pod's cgroup. That gives legitimate multi-GPU training jobs enough headroom. It also stops a runaway fork bomb in one container from exhausting the host's global `kernel.pid_max` and crashing sshd or the kubelet.
</details>

<details>
<summary>20. Contrast the `KubeletConfiguration` tuning for an 8-GPU HGX Training Node vs. a 1-GPU / MIG Multi-Tenant Inference Node.</summary>

The table sets the two node types side by side.

| Setting | 8-GPU HGX Training Node (1 Pod = Whole Node) | 1-GPU / MIG Multi-Tenant Inference Node (Many Pods) |
|---|---|---|
| `maxPods` | Low (`30`–`40`: system daemons + 1 training pod) | Standard (`60`–`110`) |
| `topologyManagerPolicy` | `restricted` or `best-effort` (pod spans 2 sockets) | `single-numa-node` (`scope: pod`) for strict PCIe/NUMA locality |
| `cpuManagerPolicy` | `static` (`full-pcpus-only: "true"`) | `static` (`full-pcpus-only: "true"`) |
| `podPidsLimit` | High (`8192`–`32768`) for multi-process DataLoaders | Moderate (`2048`–`4096`) |
| `shutdownGracePeriod` | Long (`120s`–`300s`) to allow emergency checkpointing | Moderate (`60s`–`120s`) for connection draining |

Both node types use `static` with `full-pcpus-only`. The settings that differ most are the topology policy, the PID limit and the shutdown grace period.
</details>
