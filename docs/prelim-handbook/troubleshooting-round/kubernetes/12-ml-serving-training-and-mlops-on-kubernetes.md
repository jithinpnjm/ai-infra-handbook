---
id: "tr-k8s-12"
title: "ML Serving, Training and MLOps on Kubernetes"
sidebar_label: "12. ML serving, training and MLOps"
sidebar_position: 12
description: "Running LLM inference with vLLM, KServe, Kubeflow, MLflow, Run:ai style GPU sharing and ML storage on Kubernetes, with failure tables, a triage tree and console cases."
---

# ML Serving, Training and MLOps on Kubernetes

A user messages the on-call channel: the chat endpoint is slow, then it returns errors, then it is fine again. You open the cluster and find a pod that has restarted six times. Its GPU is full, its logs mention a cache, and its readiness check keeps failing for the first ten minutes after every restart. None of this is a Kubernetes bug. It is how a large language model behaves when you run it as a normal Kubernetes workload.

This chapter covers the software people deploy on GPUs: vLLM, KServe, Kubeflow, MLflow, Run:ai style GPU sharing, and the storage under them. Each part gives the idea, the commands, and how it fails, then four console cases.

A word on honesty. These projects change quickly. Flag names, metric names and field names move between versions. Where this chapter is not sure, it says what to verify on your own cluster, usually with a `--help` call or `kubectl explain`. In an interview, saying "I would check the flag in this version" is a strong answer. Inventing a flag is a weak one.

## 5.28 LLM inference on Kubernetes with vLLM

![A vLLM pod on Kubernetes](/img/tr/k8s-12/01-vllm-pod.jpg)

*Figure 5.28.1. GPU request, shared memory, model cache, key flags, probes, metrics and the common failures of a vLLM pod.*

### Basics before you start

In simple words, a vLLM pod is a web server that holds a very large model in GPU memory and answers text requests. It looks like an ordinary Deployment. It behaves very differently from a normal web service, because it starts slowly, uses almost all of its GPU memory on purpose, and needs a few special settings that a normal container never needs.

Some terms come up often.

- **LLM.** A large language model. It is a file, or a set of files, of learned numbers called weights.
- **Inference.** Using a trained model to answer a request. This is different from training, which changes the weights.
- vLLM. An open-source inference server for LLMs. It exposes an HTTP API that follows the OpenAI style, so clients can talk to it with common libraries.
- **Tensor parallelism.** Splitting each layer of one model across several GPUs, so a model too big for one card can still run. All the GPUs work on every request together.
- **KV cache.** Short for key-value cache. While a model writes an answer, it keeps notes about every earlier token, so it does not recompute them. These notes live in GPU memory and grow with the length of each conversation and the number of conversations at once.
- **Token.** A small piece of text, often a word or part of a word. Models read and write tokens.
- **Context length.** The most tokens, input plus output, that one request may use.
- **Shared memory.** A RAM-backed area at `/dev/shm` that processes inside a container use to pass data to each other quickly.
- **Hugging Face.** A public site that hosts model files. Many models are downloaded from there by name.

A tiny example makes the memory story clear. Say one GPU has 80 GB. The model weights take 16 GB. vLLM is told it may use 90 percent of the card, which is 72 GB. After loading the weights and leaving room for temporary work, most of the remaining space becomes KV cache. That cache decides how many conversations the pod can serve at once. When it is full, new requests wait in a queue. So a vLLM GPU that shows 90 percent memory used is healthy. It is a sign the cache is allocated, not a leak.

In this part you learn the shape of the Deployment, the settings that matter, how probes must be tuned for slow startup, which errors you will see, how to scale, and which metrics to watch.

### 1. The Deployment shape

A minimal vLLM Deployment is a single container that runs the server, asks for GPUs, mounts a volume for the model files, and mounts extra shared memory. The example below is a sketch to show the pieces. The image name and the model name are placeholders. Check the image tags and the flags against the vLLM version you actually run.

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: llm-chat
spec:
  replicas: 1
  strategy:
    type: Recreate
  selector:
    matchLabels:
      app: llm-chat
  template:
    metadata:
      labels:
        app: llm-chat
    spec:
      containers:
      - name: vllm
        image: vllm/vllm-openai:TAG
        args:
        - --model
        - ORG/MODEL-NAME
        - --tensor-parallel-size
        - "2"
        - --gpu-memory-utilization
        - "0.90"
        - --max-model-len
        - "8192"
        ports:
        - containerPort: 8000
        env:
        - name: HF_HOME
          value: /models/hf
        - name: HF_TOKEN
          valueFrom:
            secretKeyRef:
              name: hf-token
              key: token
        resources:
          limits:
            nvidia.com/gpu: 2
        volumeMounts:
        - name: model-cache
          mountPath: /models
        - name: dshm
          mountPath: /dev/shm
      volumes:
      - name: model-cache
        persistentVolumeClaim:
          claimName: model-cache
      - name: dshm
        emptyDir:
          medium: Memory
          sizeLimit: 16Gi
```

Walk through the pieces of the manifest:

- The GPU request is under `limits` as `nvidia.com/gpu`. For extended resources like this, the request must equal the limit, so setting only the limit is enough. The number must match the tensor parallel size, or the server will start with the wrong picture of the hardware.
- The `Recreate` strategy is a deliberate choice for a single replica on a small GPU pool. A rolling update would start the new pod before the old one stops, and the new pod would sit Pending because the GPUs are still taken. Many teams use `maxSurge: 0` with `maxUnavailable: 1` for the same reason. If you have spare GPUs, a normal rolling update is fine.
- The `emptyDir` with `medium: Memory` is the shared memory fix. The next section explains why.
- The model cache volume keeps downloaded weights across restarts. Without it, every restart downloads the whole model again.
- `HF_HOME` points the Hugging Face library at that volume. `HF_TOKEN` carries the access token for gated models. Verify the variable names against the current Hugging Face and vLLM documentation, because they have changed in the past.

Useful first commands on a new vLLM deployment:

```bash
kubectl get pods -l app=llm-chat -o wide
kubectl describe pod llm-chat-xxxxx
kubectl logs llm-chat-xxxxx --tail=100
kubectl exec -it llm-chat-xxxxx -- nvidia-smi
kubectl exec -it llm-chat-xxxxx -- df -h /dev/shm /models
```

`describe` shows the events: scheduling, image pull, probe failures and kills. The logs show the load steps. `nvidia-smi` inside the pod confirms the GPUs are visible and shows memory use. `df -h` shows the size of the shared memory mount and of the model cache. If `/dev/shm` shows 64 MB, you forgot the memory-backed volume.

### 2. Shared memory, the classic silent failure

Docker and containerd give every container a tiny `/dev/shm`, usually 64 MB. Multi-GPU model servers and PyTorch data loaders use shared memory to move tensors between worker processes. With 64 MB, they crash with messages that mention a bus error, a shared memory error, or "unable to allocate shared memory". The pod may even start and run for a while, then die when the first big request arrives.

The fix is the one in the YAML above: an `emptyDir` volume with `medium: Memory`, mounted at `/dev/shm`. Memory-backed volumes count against the container memory limit. So if you set a `sizeLimit` of 16 Gi, make sure the container memory limit has room for it plus the process itself. Otherwise the kernel out-of-memory killer ends the container, and you see exit code 137.

Some teams run vLLM with `hostIPC: true` or `--ipc=host` style settings instead. That widens the pod's access to the node. Prefer the `emptyDir` approach, and ask why if you see the other one.

### 3. Model download and cache volume

A model is many gigabytes. A 70 billion parameter model in 16-bit form is about 140 GB. Where those files come from decides your startup time and your failure modes. There are three common patterns.

- Download at startup. The server pulls from Hugging Face on first run into the cache path. It is simple. Startup becomes as slow as the network, and a Hugging Face outage or an expired token blocks your recovery.
- Pre-populated volume. A Job or an init container downloads the model once to a PersistentVolumeClaim. Pods mount it read-only. Startup is as slow as reading the disk, and nothing external is needed at restart.
- Model in the image. Fast to schedule once the image is on the node, but images become huge and slow to pull. The storage part later in this chapter covers that problem.

For a Senior SRE answer, the pre-populated volume is the usual choice for production, because it removes an external dependency from the restart path. The failure to watch for is several replicas writing the same cache directory at the same moment. Use a read-only mount for serving replicas, and one separate download job to fill it.

If the cache directory grows, a download is in progress. A 401 or 403 in the logs means a missing token or a gated model. `No space left on device` means the volume is too small.

### 4. The key flags

You only need to know a few flags well. They are the ones that explain most capacity and startup problems. Confirm the exact spelling for your version with `vllm serve --help`.

- `--tensor-parallel-size`. How many GPUs one model replica spans. It should divide the model's attention heads evenly, which is why 1, 2, 4 and 8 are common. Setting it to 4 requires 4 GPUs in the same pod. Those GPUs should be well connected, ideally with NVLink on one node, because every layer exchanges data between them. A pod whose GPUs sit across a slow link will start but run slowly. The earlier GPU chapters cover NVLink and topology.
- `--gpu-memory-utilization`. The fraction of each GPU's memory that vLLM may claim, between 0 and 1. The default is about 0.9. Raise it for a bigger cache. Lower it if other processes share the GPU, or if you see out-of-memory errors at startup.
- `--max-model-len`. The longest request, in tokens, that the server will accept. A bigger value needs a bigger KV cache for even one request. If the model's native length is very long, and you leave this unset, the server may refuse to start because it cannot fit even one full-length request in the cache. Setting a smaller, realistic value is often the fix.
- `--max-num-seqs`. How many requests the server batches at once. Verify the default for your version.
- `--dtype`, and quantization options. Lower precision shrinks the weights and frees cache space. Verify support for your model and GPU.

Notice that the flags interact. The weights take a fixed share of memory. The utilization flag sets the total. What is left is the cache. The context length decides how much cache a single request needs. A change to any one flag moves the others.

### 5. Probes for slow model load

A normal web app is ready in seconds. A vLLM pod can take several minutes to load, longer for big models or a cold disk. If you use a default readiness probe with a short failure threshold, Kubernetes may think the pod is dead and restart it before it ever finishes loading. Then it loads again, gets killed again, and loops forever. This is the number one beginner trap with LLM serving.

The correct tool is the startup probe. While a startup probe is running, Kubernetes holds off the liveness and readiness probes. Give the startup probe a very long total budget, then keep liveness and readiness probes tight afterwards.

```yaml
startupProbe:
  httpGet:
    path: /health
    port: 8000
  periodSeconds: 10
  failureThreshold: 90
readinessProbe:
  httpGet:
    path: /health
    port: 8000
  periodSeconds: 5
  failureThreshold: 3
livenessProbe:
  httpGet:
    path: /health
    port: 8000
  periodSeconds: 15
  failureThreshold: 4
```

Here the startup probe allows 10 seconds times 90, which is 15 minutes, to come up. Size this number from what you actually measured on a cold start, with headroom. The vLLM server exposes a `/health` endpoint, and a `/v1/models` endpoint that lists the loaded model. Verify both on your version. A subtle point: `/health` can return success while the server is overloaded, because it only says the process is alive. For a stricter readiness check, some teams use a small script that sends a one-token request. That is a design choice and has a cost, because the probe itself uses GPU time.

Also set `terminationGracePeriodSeconds` long enough for in-flight generations to finish during a rollout.

### 6. OOM and KV-cache errors

"Out of memory" means four different things here, and you must tell them apart.

- Container OOM kill. The pod's last state shows `OOMKilled` and exit code 137. This is host RAM, not GPU memory. Common causes are a memory-backed `/dev/shm` bigger than the limit leaves room for, loading weights through host RAM on a small memory limit, or too many worker processes.
- CUDA out of memory at startup. The log says `CUDA out of memory` while loading or while profiling. The GPU is too small for the weights plus the utilization fraction, or another process already holds GPU memory. Lower the utilization, use a smaller or quantized model, raise the tensor parallel size, or check for a leftover process with `nvidia-smi`.
- No room for the KV cache. The log says something like "no available memory for the cache blocks", or that the maximum model length is larger than what the cache can hold. The weights fit, but too little is left over. Lower `--max-model-len`, raise `--gpu-memory-utilization` a little, or add GPUs.
- Cache full at runtime. The server is healthy, but requests queue and latency climbs. vLLM may also preempt some running requests to free cache. The metrics show a high cache usage and a growing waiting queue. This is a capacity problem, not a crash.

Check which one you have in this order: `kubectl describe pod` for `OOMKilled`, then `kubectl logs --previous` for the CUDA message, then metrics for runtime pressure.

```bash
kubectl get pod llm-chat-xxxxx -o jsonpath='{.status.containerStatuses[0].lastState}'
kubectl logs llm-chat-xxxxx --previous | grep -i -E 'out of memory|cache|error' | tail -20
```

### 7. Autoscaling on queue and latency

CPU use is a poor signal for an LLM server. The CPU can be nearly idle while the GPU is saturated. Scale on signals that reflect load on the model: how many requests are waiting, how full the cache is, or how long the first token takes.

The usual stack is Prometheus scraping the pod's `/metrics` endpoint, an adapter or KEDA exposing a chosen metric to Kubernetes, and a HorizontalPodAutoscaler or a KEDA ScaledObject acting on it. Pick one signal that rises before users feel pain. The waiting-request count is a common first choice. Queue-based scaling reacts when work piles up. Latency-based scaling reacts when the user experience degrades, but it can be noisy.

Two cautions apply. A new replica takes minutes to load, so keep a replica floor and scale up early. And the autoscaler can ask for more pods than there are free GPUs, so the extra pods sit Pending until a node arrives.

### 8. Prometheus metrics to watch

vLLM exposes Prometheus metrics at `/metrics` on its serving port. Names have changed across versions, so list what your build exposes before you build dashboards:

```bash
kubectl port-forward pod/llm-chat-xxxxx 8000:8000
curl -s localhost:8000/metrics | grep '^vllm' | cut -d'{' -f1 | sort -u
```

The families to look for are the following. Treat the exact names as things to verify.

- Running requests and waiting requests. How many are being decoded now, and how many are queued. A rising waiting count with a flat running count means the server is at capacity.
- KV cache usage. A fraction between 0 and 1. Near 1 for long periods means cache pressure and likely preemption.
- Time to first token. How long the user waits before the first word appears. This is dominated by queueing and by processing the prompt.
- Time per output token, or inter-token latency. How fast the answer streams after it starts. This is dominated by batch size and GPU speed.
- End-to-end request latency, and token throughput counters for prompt and generated tokens.
- Preemption counts and failed request counters, if your version exposes them.

Pair these with the GPU side from the DCGM exporter: GPU utilization, memory used, and Xid errors. A model server slow while DCGM shows healthy GPUs points to queueing or cache. A slow server with throttling or Xid errors points to hardware.

### How it fails

| Symptom | Likely cause | First check |
|---|---|---|
| Pod restarts every few minutes, never Ready | Probe budget shorter than load time | `describe pod` events for liveness or startup failure, compare with log timing |
| Crash with bus error or shared memory message | `/dev/shm` is 64 MB | `kubectl exec -- df -h /dev/shm` |
| `OOMKilled`, exit code 137 | Host RAM limit too low, or memory volume too big | `lastState` of the container, memory limit versus `sizeLimit` |
| `CUDA out of memory` at start | Weights plus utilization fraction exceed the card, or a stale process | `nvidia-smi` in the pod, lower utilization |
| Refuses to start, cache or max length message | `--max-model-len` too large for the cache | Lower the length, check free memory in the log |
| 401 or 403 during download | Missing or wrong token, gated model | Secret exists, token has access, env var name |
| Ready but slow, waiting count rising | Cache or batch capacity reached | Metrics for waiting requests and cache usage |
| New pod Pending during rollout | Old pod still holds the GPUs | Strategy, free GPU count |
| Slow with four GPUs, fast with two | Poor GPU interconnect for tensor parallelism | `nvidia-smi topo -m` on the node |

### Checkpoint questions (part 5.28)

<details>
<summary>1. A vLLM pod restarts every four minutes and never becomes Ready. The log shows weights still loading when it is killed. What do you change?</summary>

Add a startup probe with a long total budget, sized from a measured cold start, so liveness and readiness probes stay off until loading ends. The pod is being killed by its own health checks, not by the model. Also consider a cache volume so later restarts load faster.
</details>

<details>
<summary>2. Why does a multi-GPU vLLM pod crash with a shared memory error even though the node has plenty of RAM?</summary>

The container gets a small default `/dev/shm`, often 64 MB, no matter how much RAM the node has. Mount an `emptyDir` with `medium: Memory` at `/dev/shm` and make sure the container memory limit has room for it.
</details>

<details>
<summary>3. Name two different things that "out of memory" can mean for this pod and how you tell them apart.</summary>

A container OOM kill is host RAM and shows `OOMKilled` with exit code 137 in the container state. A CUDA out of memory is GPU memory and shows in the application log at load or profile time. The first is fixed with memory limits or volume size, the second with model size, utilization or GPU count.
</details>

<details>
<summary>4. The server refuses to start and complains about the maximum model length and the cache. What is the usual fix?</summary>

Set a smaller `--max-model-len` that matches your real traffic, or give the cache more room with a higher memory utilization or more GPUs. One full-length request must fit in the cache for the server to start.
</details>

## 5.29 KServe and model-serving platforms

![KServe: from InferenceService to pods](/img/tr/k8s-12/02-kserve.jpg)

*Figure 5.29.1. InferenceService to predictor pods, the two deployment modes, canary split and key failures.*

### Basics before you start

In simple words, KServe lets you declare "serve this model" as one Kubernetes object, and it builds the Deployment, Service, autoscaling and traffic routing for you. Think of vLLM as the engine and KServe as the car around it.

- **InferenceService.** The KServe custom resource. You name a model format, a storage location and resources.
- **Knative.** A layer that can scale a service down to zero pods when idle and up when requests arrive. KServe can use it, which is often called serverless mode.
- **Raw deployment mode.** KServe creates plain Deployments and Services and uses the normal HorizontalPodAutoscaler, with no Knative. The exact mode names differ by version, so verify with the KServe docs.
- **Triton.** NVIDIA's general model server. NIM is NVIDIA's packaged inference container for specific models. Both are just containers you run, alone or behind KServe.

### Key facts and commands

An InferenceService points at a model with a `storageUri` and a model format. A canary is done with a traffic percentage on the predictor, so a new revision gets a small share first. Verify field names with `kubectl explain inferenceservice.spec.predictor`.

```bash
kubectl get inferenceservice -n models
kubectl describe inferenceservice chat -n models
kubectl get pods -n models
kubectl logs chat-predictor-xxxxx -c storage-initializer
```

`READY` false on the InferenceService, with a reason in `describe`, is your first clue. The `storage-initializer` init container downloads the model, so its logs show bucket permission and path errors.

Scale-to-zero saves GPUs but means a cold start of minutes for an LLM. For large models most teams keep at least one replica, or use raw mode.

### How it fails

| Symptom | Likely cause | First check |
|---|---|---|
| InferenceService never Ready | Model download failed or Knative not healthy | `storage-initializer` logs, Knative service status |
| First request after idle times out | Scale-to-zero cold start longer than the request timeout | Min replicas, timeout settings |
| 503 from the gateway | No ready pod, or the activator is waiting | Pod readiness, probe timing |
| Canary gets no traffic | Traffic percentage or revision not ready | `describe` the InferenceService |

### Checkpoint questions (part 5.29)

<details>
<summary>1. Why is scale-to-zero risky for a large LLM?</summary>

A cold start loads gigabytes of weights, which can take minutes. Requests during that time time out. Keep a minimum of one replica, or use raw deployment mode.
</details>

<details>
<summary>2. An InferenceService is not Ready. Where do you look first?</summary>

`kubectl describe inferenceservice` for the reason, then the `storage-initializer` logs for download or permission errors, then the predictor pod events.
</details>

## 5.30 Kubeflow: notebooks, pipelines, training and Katib

![Kubeflow: components on Kubernetes](/img/tr/k8s-12/03-kubeflow.jpg)

*Figure 5.30.1. Kubeflow components mapped to Kubernetes objects and where each fails.*

### Basics before you start

Kubeflow is a set of separate tools on Kubernetes for the machine learning workflow. You will rarely meet all of it. Know what each piece is and where it breaks.

- **Notebooks.** Per-user Jupyter servers, each a pod, often with a GPU and a PVC for the home directory.
- **Pipelines.** Multi-step workflows. Each step runs as its own pod, and a metadata store and an artifact store track runs.
- **Training Operator.** Custom resources such as `PyTorchJob`, which create the worker pods of a distributed training run and set up the environment for them. Newer Kubeflow releases introduce a successor called Trainer. Verify which one your cluster runs.
- **Katib.** Hyperparameter tuning. An Experiment launches many trial jobs with different settings.

### Key commands

```bash
kubectl get pytorchjob -n team-a
kubectl describe pytorchjob resnet -n team-a
kubectl get pods -n team-a -l training.kubeflow.org/job-name=resnet
kubectl logs resnet-worker-0 -n team-a
```

A PyTorchJob has replica specs for a master and workers. All pods must start for the job to make progress, so one Pending pod stalls the rest. The label name above is the common one, but verify it with `kubectl get pod --show-labels`. The multi-node chapter covers gang scheduling, which solves the "half the pods started" problem.

### How it fails

| Symptom | Likely cause | First check |
|---|---|---|
| Notebook stuck Pending | No GPU or PVC cannot bind | `describe pod`, quota, StorageClass |
| PyTorchJob Created but pods Pending | Not enough GPUs for all replicas | Events, queue or gang scheduler |
| Workers run, training hangs | One worker missing or network or NCCL problem | All pods Running, worker logs |
| Pipeline step fails with permission error | Artifact store credentials or service account | Step pod logs, secret |
| Katib trials all fail | Trial template error, same for every trial | One trial pod log |

### Checkpoint questions (part 5.30)

<details>
<summary>1. Three of four PyTorchJob workers run and one is Pending. Training makes no progress. Why?</summary>

Distributed training waits for every worker. The Pending pod needs a GPU or other resource that is missing. Fix capacity, or use gang scheduling so no pod starts until all can.
</details>

## 5.31 MLflow on Kubernetes

![MLflow: tracking, artifacts and registry](/img/tr/k8s-12/04-mlflow.jpg)

*Figure 5.31.1. MLflow tracking server, backend store, artifact store, registry and common failures.*

### Basics before you start

MLflow records experiments and stores models. It has three parts, and each is a place to fail.

- **Tracking server.** A web service that receives runs, parameters and metrics. It is a normal Deployment and Service.
- **Backend store.** A database, usually PostgreSQL, holding run and registry metadata.
- **Artifact store.** Object storage such as S3 or a bucket, holding model files and plots.
- **Model registry.** Named, versioned models with stages or aliases, kept in the backend database.

The server is started with `mlflow server`, a backend store URI and an artifact root. Verify the exact flags with `mlflow server --help`.

Clients can either write artifacts straight to the bucket, which needs credentials on every client, or send them through the server, using the artifact proxy option. Many "artifact upload failed" tickets come from clients that have no bucket credentials.

### How it fails

| Symptom | Likely cause | First check |
|---|---|---|
| Server CrashLoopBackOff at start | Cannot reach or migrate the database | Logs, database Service, secret |
| Runs log, artifacts fail | Client lacks bucket access, or wrong artifact root | Client environment, artifact root setting |
| UI slow or timing out | Large metadata tables, tiny pod or database | Database load, pod limits |
| Registered model loads fail in serving | Serving pod cannot read the artifact path | Pod credentials, URI |

### Checkpoint questions (part 5.31)

<details>
<summary>1. Metrics appear in MLflow but model files are missing. What do you check?</summary>

The artifact store path. The metadata goes to the database through the server, but files go to the bucket. Check the client's bucket credentials or use the server's artifact proxy mode.
</details>

## 5.32 Run:ai, GPU sharing and queueing

![Sharing GPUs and queueing jobs](/img/tr/k8s-12/05-gpu-sharing-queueing.jpg)

*Figure 5.32.1. GPU sharing modes, Run:ai quotas and fairness, Kueue and Volcano, and a queued-job checklist.*

### Basics before you start

Whole GPUs are often wasted. A notebook may use 5 percent of a card. Sharing and scheduling products fix this. Know the four sharing methods.

- **MIG.** Hardware slices on supported cards, with real memory and fault isolation. Slices are fixed sizes.
- **Time-slicing.** The device plugin advertises one GPU as several. Pods take turns. No memory isolation, so one pod can starve the rest.
- **MPS.** NVIDIA Multi-Process Service lets processes share a GPU at the same time, with optional limits.
- **Fractional GPUs.** Run:ai offers a share of one GPU for a workload. Verify how your version enforces the memory share.

Run:ai adds projects with guaranteed quotas, borrowing of idle GPUs by other projects, and reclaiming when the owner returns. Its scheduler is NVIDIA's open-source KAI scheduler, as far as this chapter knows, so verify. Kueue and Volcano solve a similar queueing problem as open-source tools: Kueue admits whole jobs against quotas, Volcano gang-schedules groups of pods. Learn the idea once, quota plus queue plus fairness, and you can read any of them.

### What to check when a job is queued

```bash
kubectl describe pod job-xxxxx
kubectl get workloads -n team-a
kubectl get clusterqueue
kubectl describe localqueue team-a-queue -n team-a
```

Read the Pending reason. If the pod has no scheduling events at all, an admission layer is holding it, so check the queue object and its message. Then check the project quota, whether others borrowed your share and are being reclaimed, and the priority. Run:ai has its own UI and commands for this, so verify them in your version.

### How it fails

| Symptom | Likely cause | First check |
|---|---|---|
| Job queued, GPUs look free | Project over quota, or fraction or MIG size mismatch | Queue status, quota |
| Time-sliced pods slow and uneven | No isolation, too many replicas | Replica count in plugin config |
| Pod asks for a MIG slice, Pending | MIG layout not applied | The earlier GPU chapter case on MIG |
| Training preempted | Borrowed GPUs reclaimed | Scheduler events, priority |

### Checkpoint questions (part 5.32)

<details>
<summary>1. Why would a job wait while nodes show free GPUs?</summary>

An admission or quota layer may hold it. The project may be over its quota, or the free GPUs may be the wrong shape, such as a different MIG profile. Read the queue object message before adding nodes.
</details>

## 5.33 Storage and data for ML on Kubernetes

### Basics before you start

ML is mostly large files: models, datasets and checkpoints. Storage problems show as slow starts and strange stalls, rarely as clear errors.

- **PVC for models.** Use ReadWriteMany or ReadOnlyMany so many serving pods share one copy, if your storage class supports it. Verify the access modes of your class.
- **Datasets.** Training reads many files. A shared or parallel filesystem handles that, while object storage needs a cache or a local copy.
- **Local cache.** Fast node disks, kept as a cache, avoid repeated downloads.
- **Huge images.** Images with CUDA and frameworks reach many gigabytes. The first pull on a node takes minutes and counts against the startup budget.

```bash
kubectl get pvc -A
kubectl describe pvc model-cache
kubectl get events --sort-by=.lastTimestamp | grep -i -E 'pull|mount|volume'
kubectl exec llm-chat-xxxxx -- df -h /models
```

### How it fails

| Symptom | Likely cause | First check |
|---|---|---|
| Pod ContainerCreating for minutes | Image pull of a huge image, or volume attach | Events: Pulling, FailedMount |
| PVC Pending | No StorageClass or no capacity | `describe pvc` |
| Second pod cannot mount | Volume is ReadWriteOnce on another node | Access mode |
| Training stalls on data | Slow shared filesystem or many small files | I/O wait, filesystem metrics |
| Checkpoint write fails | Volume full | `df -h` |

Reduce pull time by pre-pulling images to GPU nodes, using one shared base image, and keeping model weights out of the image.

### Checkpoint questions (part 5.33)

<details>
<summary>1. A new GPU node joins and the first inference pod takes eight minutes to start. Why?</summary>

The node has no copy of the large image and possibly an empty model cache. Pre-pull the image, and keep the model on a shared volume.
</details>

## 5.34 Triage tree: inference pod is slow or unhealthy

![Inference pod slow or unhealthy: triage tree](/img/tr/k8s-12/06-inference-triage.jpg)

*Figure 5.34.1. Outside-in triage tree for a slow or unhealthy inference pod.*

Work from the outside in and stop at the first layer that is wrong.

1. Is the pod Ready? If not, read `describe pod` events. Pending means scheduling or quota, ContainerCreating means image or volume, CrashLoopBackOff means read `logs --previous`.
2. Is it restarting? `OOMKilled` points to host memory or `/dev/shm`. A probe kill during load points to the startup probe budget.
3. Is the GPU visible and healthy? `nvidia-smi` in the pod, then Xid errors on the node. See the GPU chapters.
4. Is it ready but slow? Check waiting requests, cache usage and time to first token. High waiting means capacity.
5. Is it slow only for some requests? Check context length and token counts.
6. Is it slow with several GPUs? Check topology and interconnect.
7. Did something change? A new image, flag, model, node or quota.

Fix the smallest cause, then check the same metric again.

## Console troubleshooting practice

In simple words, each case gives a symptom, the checks in order, what the output means and a fix.

#### Case 1: vLLM pod in a restart loop after every deploy

Situation: a 70B model pod reaches `Running`, then restarts after about three minutes, forever.

What you check first:

1. `kubectl describe pod llm-chat-xxxxx` for probe failure events and the restart count.
2. `kubectl logs llm-chat-xxxxx --previous | tail -30` to see how far loading got.
3. `kubectl get pod llm-chat-xxxxx -o yaml | grep -A8 Probe` to read the probe settings.

What the output tells you: events saying `Liveness probe failed` or `Startup probe failed` while the log is still loading weights mean the probes kill a healthy loader.

The fix: add or lengthen the startup probe to cover a measured cold start, and keep liveness tight after that. Do not just raise replicas.

#### Case 2: crash on the first large request

Situation: the pod serves short prompts, then dies on the first big request with a shared memory error.

What you check first:

1. `kubectl logs llm-chat-xxxxx --previous | grep -i -E 'shm|shared|bus'`.
2. `kubectl exec llm-chat-xxxxx -- df -h /dev/shm` before the crash, or inspect the manifest for the volume.

What the output tells you: a 64 MB `/dev/shm` explains it.

The fix: mount an `emptyDir` with `medium: Memory` at `/dev/shm`, and check the container memory limit has room for it.

#### Case 3: pod refuses to start with a cache or max length message

Situation: a new model version fails at startup with a message that the cache cannot hold the maximum model length.

What you check first:

1. `kubectl logs llm-chat-xxxxx | tail -40` for the free memory and the length numbers.
2. The args: `--max-model-len`, `--gpu-memory-utilization`, `--tensor-parallel-size`.
3. `kubectl exec llm-chat-xxxxx -- nvidia-smi` to see whether another process holds GPU memory.

What the output tells you: weights fit, but not enough memory is left for one full-length request.

The fix: set a realistic `--max-model-len`, raise utilization slightly, or use more GPUs. Roll the change out to one replica first.

#### Case 4: job queued while the GPUs look free

Situation: a training job has been waiting an hour. `kubectl get nodes` shows free GPUs.

What you check first:

1. `kubectl describe pod` for scheduling events. If there are none, the pod is held before the scheduler.
2. `kubectl get workloads -n team-a` and `kubectl describe` the workload for the queue message.
3. The queue or project quota and who is borrowing.

What the output tells you: the message names the cause, such as over quota, no matching flavor, or waiting for the gang.

The fix: reduce the request, wait for reclaim, or change the quota through the owning team. Do not delete the queue objects.
