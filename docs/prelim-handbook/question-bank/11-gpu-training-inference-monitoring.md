---
id: "qb-11"
title: "GPU workloads: training, inference, GPU management and monitoring"
sidebar_label: "10. GPU: training, inference, monitoring"
sidebar_position: 10
description: "Short questions and answers on distributed training, inference serving, GPU node management, DCGM monitoring and Xid triage, matched to the main handbook."
---

# GPU workloads: training, inference, GPU management and monitoring

This extends [GPU, GPU networking and Slurm](./09-gpu-k8s-slurm-questions.md). Read that first. Each section ends with where the long version lives in the main handbook.

## A. Training

![Training on many GPUs](./img/qb-gpu-training.svg)

*Figure T1: one training step, three ways to split the job, and what an SRE watches.*

### 1. What is training, in one minute?
A model starts with random weights. Each **step** reads a batch of data, computes a prediction and a loss (forward), computes how to change the weights (backward), shares those changes between GPUs (all-reduce), and updates the weights (optimizer). It repeats this millions of times. Training is a long, expensive batch job that wants every GPU alive and the network fast.

### 2. DDP, FSDP and model parallelism: when is each used?
**DDP**: every GPU holds a full copy of the model and trains on different data; use it when the model fits in one GPU. **FSDP / ZeRO**: weights, gradients and optimizer state are split across GPUs; use it when the model is too big for one GPU. **Tensor and pipeline parallelism**: the model itself is split across GPUs; used for the largest models and normally kept inside a node on NVLink. Big runs combine them.

### 3. Why does the network matter so much?
Every step ends with an all-reduce over NCCL. One slow link, one bad NIC or one straggler node makes every GPU wait. Symptom: GPU utilisation drops and step time grows. Check: `nccl-tests`, `ibstat`, `NCCL_DEBUG=INFO`, switch and NIC error counters.

### 4. A multi-node job hangs. What do you check?
1. Is every rank alive? A dead process hangs the others (look for Xid errors, OOM kills, node loss). 2. NCCL logs for a timeout or a transport fallback. 3. Network: link flaps, congestion, wrong MTU. 4. Then restart the whole job from the last checkpoint. Partial restarts usually do not work.

### 5. What is a checkpoint and how often do you save?
A checkpoint stores the model and optimizer state so a failed run restarts from there. Save often enough that a node failure costs minutes of work, not hours, but not so often that saving slows the run. Save to fast shared storage; each rank writes its own shard. After a restart, confirm the loss continues smoothly.

### 6. Training GPUs are only 50 percent busy. Why?
Usually they are waiting: slow data loading or CPU preprocessing, storage reads, small batches, or all-reduce waiting on the network. Look at CPU use, I/O wait, `nvidia-smi dmon`, and NCCL time in the profiler. More GPUs do not fix a data or network bottleneck.

### 7. How is fine-tuning different from training from scratch?
Fine-tuning starts from an existing model and trains on a smaller dataset. LoRA and QLoRA train a small set of extra weights, so they need far less GPU memory and time. The infrastructure questions are the same: GPUs, data, checkpoints, cost.

Long version: main handbook part 14 (data parallelism, FSDP, DeepSpeed, multi-node training, checkpointing and fault tolerance, training troubleshooting).

## B. Inference

![Inference serving](./img/qb-gpu-inference.svg)

*Figure I1: the path of one request and the numbers to measure.*

### 8. How does an LLM request work?
The server queues the request and batches it with others. **Prefill** reads the whole prompt at once (compute-bound). **Decode** then produces one token at a time (memory-bound), reusing the **KV cache**, which holds the attention data of all earlier tokens in GPU memory. Tokens are streamed back as they are produced.

### 9. What is the KV cache and why does it matter?
It is per-request scratch memory on the GPU that grows with prompt length and with the number of concurrent users. It decides how many requests a GPU can serve at once. When it fills, the server queues or rejects requests. Tools like vLLM manage it in pages (PagedAttention) to waste less memory.

### 10. What is batching?
Handling several requests in one GPU pass. **Continuous batching** adds and removes requests every step, so the GPU stays busy. A bigger batch gives more tokens per second but a higher delay for each user, so you tune it against your latency target.

### 11. Which metrics do you track?
**TTFT** (time to first token: queue plus prefill), **inter-token latency** (decode speed), **tokens per second**, **queue depth**, **KV cache usage**, error rate, and GPU health. Use p95 and p99, not averages. These feed your SLOs.

### 12. What are vLLM, Triton, TensorRT-LLM and NIM, in one line each?
**vLLM**: popular open-source LLM server with continuous batching and PagedAttention. **TensorRT-LLM**: NVIDIA engine that compiles models for speed. **Triton Inference Server**: a general serving server for many model types. **NIM**: NVIDIA's packaged, ready-to-run inference containers. **Dynamo and llm-d**: split prefill and decode across GPUs and route requests.

### 13. How do you autoscale inference?
Scale replicas on **queue depth or concurrent requests**, not on CPU and not on GPU utilisation alone. Pods are slow to start because model weights are large, so keep a warm minimum, pre-pull images and weights, and watch cost. Scale to zero only when a slow first request is acceptable.

### 14. Inference is slow or failing. How do you triage?
Slow first token: long queue or large prompts; add replicas. Slow tokens: batch too large or GPU throttled; check clocks and thermals. Out-of-memory: KV cache or model too large; reduce context or concurrency, or quantise. Errors only under load: no autoscaling, a bad replica or a full queue. Roll back a bad model or config with a canary first.

### 15. What is quantisation?
Storing weights (and sometimes the KV cache) with fewer bits (for example FP8 or INT4) so the model uses less memory and runs faster, at a small quality cost. It lets a model fit on fewer GPUs.

Long version: main handbook part 15 (anatomy of a request, batching and KV cache, vLLM, benchmarking with percentiles and goodput, autoscaling, production reliability, cost per token).

## C. GPU management and monitoring

![GPU monitoring](./img/qb-gpu-monitor.svg)

*Figure M1: the monitoring pipeline, three misleading numbers, and Xid triage.*

### 16. What do you run on a GPU node to check health?
`nvidia-smi` (state, memory, temperature, power, processes), `nvidia-smi topo -m` (links between GPUs and NICs), `nvidia-smi -q -d PERFORMANCE` (throttle reasons), `dmesg -T | grep -i xid`, and `dcgmi diag -r 2` for a health test. On a cluster, the DCGM exporter does the continuous version.

### 17. How is GPU monitoring built?
GPU and driver (NVML) feed **DCGM**; **dcgm-exporter** publishes the metrics; **Prometheus** scrapes and evaluates alert rules; **Grafana** shows dashboards and **Alertmanager** pages. In Kubernetes the GPU Operator installs the exporter and adds pod and namespace labels.

### 18. Why can GPU utilisation mislead you?
It only says a kernel was running. A job stuck waiting in NCCL, or one block spinning in a loop, can show 100 percent while no work is done. Read it together with memory bandwidth, power, and the job's own progress (samples or tokens per second). High memory use is also normal for servers like vLLM that reserve memory at start, and idle GPUs lower their clocks on purpose.

### 19. What is an Xid error and how do you triage it?
An Xid is an error code the NVIDIA driver prints to `dmesg`. Triage by number: **tier 1** (63, 92, and 45 as a symptom) is self-repair or early ECC warnings, so track the rate; **tier 2** (13, 31, 43, 94) is usually an application or one-off fault, so restart the job and escalate if it repeats; **tier 3** (48 uncorrectable ECC, 64, 79 GPU fell off the bus) means drain the node, run `dcgmi diag -r 3`, and replace the GPU.

### 20. What should you alert on?
ECC and Xid errors, temperature and throttling, a GPU that disappears from the node, idle-but-allocated GPUs (waste), exporter or scrape failures, and for services the SLO signals (latency percentiles, error rate, queue depth). Do not page on utilisation alone or on high memory use.

### 21. How do you safely take a bad GPU node out of service?
Cordon the node so nothing new lands there, drain it so pods move (`kubectl cordon`, `kubectl drain --ignore-daemonsets`), or in Slurm set it to `drain` with a reason (`scontrol update nodename=NAME state=drain reason="gpu xid 79"`). Diagnose, repair or replace, then return it to service (`uncordon` or `state=resume`). Make sure running training jobs have recent checkpoints first.

### 22. How do you handle GPU sharing and quotas on a shared cluster?
Use namespaces with resource quotas (or Slurm accounts and QOS) so teams cannot take every GPU. Use MIG for small isolated slices, time-slicing for light jobs, and queues with gang scheduling (Kueue, Volcano, KAI) so a multi-node job starts only when all of its GPUs are free.

Long version: main handbook parts 10 (operating GPU nodes, GPU health and Xid), 11 (GPU Operator, scheduling, sharing, multi-tenancy) and 17 (DCGM exporter, alerting, failure modes, on-call runbooks).

## D. Slurm in two minutes

This repeats the essentials from [chapter 9](./09-gpu-k8s-slurm-questions.md) so you can revise on one page.

- Submit: `sbatch job.sh`; interactive: `srun --gres=gpu:1 --pty bash`; cancel: `scancel ID`.
- See: `squeue -u me`, `sinfo -N -l`, `scontrol show job ID`, `scontrol show node NAME`, `sacct -j ID`.
- A job pending with **Resources** waits for free nodes or GPUs; **Priority** means others are ahead; **ReqNodeNotAvail** means a requested node is drained or down.
- Fix a drained node: read the reason, repair, then `scontrol update nodename=NAME state=resume`.

Long version: main handbook part 6 (Slurm architecture, GPU scheduling with GRES, submitting and launching jobs, multi-node training, operations and drain reason codes).

## E. Five answers to say aloud

1. **Training vs inference:** training is a long batch job that wants all GPUs and a fast network; inference is a latency-sensitive service that wants autoscaling and low tail latency.
2. **What breaks training:** one dead rank, a slow link, a straggler node, storage, or a missing checkpoint.
3. **What breaks inference:** KV cache full, queue growth, a throttled GPU, a bad rollout.
4. **How you know a GPU is bad:** Xid 48 or 79, rising ECC counts, throttling, or it vanishes from `nvidia-smi`.
5. **How you observe it:** DCGM exporter, Prometheus, Grafana, alerts on errors and SLOs, not on utilisation alone.
