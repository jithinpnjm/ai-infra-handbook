---
id: "tr-gpu-04"
title: "GPUs in Kubernetes"
sidebar_label: "4. GPUs in Kubernetes"
sidebar_position: 4
description: "How a GPU becomes usable inside a Kubernetes pod: the device plugin, the container toolkit and CDI, runtime classes, node feature discovery, the GPU Operator, scheduling with topology alignment, and console troubleshooting cases."
---

# GPUs in Kubernetes

A pod that asks for a GPU goes through several steps before CUDA code can run on the card. The scheduler must find a node with a free GPU. The node must expose the device to the container. The container runtime must attach the right device files and driver libraries. The GPU Operator must keep all of those pieces installed and in step with each other. Any one of these steps can fail on its own.

This chapter follows that path from the bottom up. It starts with the device plugin and the container toolkit on one node. It then covers how the cluster learns about each node's hardware, how the GPU Operator installs the software stack, and how the scheduler places GPU pods with topology in mind. The chapter ends with six console cases in the style of a live troubleshooting round.

Scheduling basics and day-to-day GPU node operations are covered in the Kubernetes part of this book. This chapter goes deeper into the plugin contract, the device files, the operator, and the alignment rules.

## 6.7 Device plugin, container toolkit, CDI and runtime classes

### Basics before you start

In simple words, this part explains how a GPU goes from a card in a server to a device that a container can use. Three software contracts sit between a pod manifest and a working CUDA program.

Some terms come up often in this part.

- Kubernetes pod. The smallest unit that Kubernetes runs. A pod holds one or more containers.
- Node. A worker machine in the cluster. Each node has a kubelet, which is the agent that runs pods on that machine.
- Scheduler. The part of Kubernetes that picks a node for each new pod.
- Device plugin. A small program on each node. It tells kubelet which GPUs exist and hands out the right GPU to each pod.
- Extended resource. A countable resource that Kubernetes does not know by default. The GPU name `nvidia.com/gpu` is an extended resource.
- Container runtime. The software that starts a container, such as containerd or CRI-O.
- Kernel module. A piece of driver code that the Linux kernel loads. The NVIDIA kernel module talks to the GPU hardware.
- Device file. A file under `/dev` that a program uses to talk to a device. The GPU device files are named `/dev/nvidia0`, `/dev/nvidiactl` and `/dev/nvidia-uvm`.
- CUDA. NVIDIA's programming platform. PyTorch and other tools use it to run work on a GPU.
- CUDA context. The state that CUDA creates before it can run work on a GPU.

A tiny example: a pod asks for one GPU, and the scheduler puts it on node A. Node A still has to hand over a specific card, and the container still has to see that card's device file. If the device file is missing, the pod starts, but PyTorch fails with a "no device" error.

In this part you learn the three layers that must all work. Each layer can fail alone. The table of failure modes at the end of the part shows how to tell them apart.

### 1. Basics: the host kernel and user-space split, and Linux container isolation

When a GPU container fails to start CUDA, engineers often rebuild the application image. It feels like the natural move, because the error appears inside the container. In many cases, though, the real fault sits in the host kernel driver or in the device files. A new image will fail the same way.

Before any container runtime or device plugin can expose a GPU, the Linux host must drive the hardware. The NVIDIA driver stack has two parts. The kernel-mode driver runs inside the kernel with full hardware access. The user-mode driver runs as a normal library in user space, where ordinary programs live.

The split matters because each side fails in its own way. A kernel problem stops every program on the host from using the GPU. It usually shows up as a missing module or a message in the kernel log. A user-space problem affects only the programs that load a particular library. It usually shows up as a version error when CUDA starts. Learning to tell the two apart is the first step in any GPU incident.

#### Common mistakes (part 6.7)

- Rebuilding the application image when the host driver is the real problem.
- Restarting the device plugin before reading `lspci`, `lsmod` and host `nvidia-smi`.
- Using forward compatibility to fix a host that has no loaded kernel module.
- Reading a RuntimeClass or a CDI file as proof that a GPU is free to use.

#### Interview angles (part 6.7)

- "What is the difference between the kernel-mode driver and the user-mode driver, and why does the host own the user-mode library?" The kernel module and the user-mode library must match exactly. Keeping the library on the host lets one driver update cover every container.
- "A container says `API mismatch`. Where do you fix it?" On the host. The message names two versions. Align the kernel module with the user-mode library on the node, and leave the image alone.
- "What does CUDA forward compatibility buy you, and what does it not fix?" It lets a newer CUDA image run on an older host driver within a supported range. It does not replace a missing or broken kernel module.

### 2. Intermediate: how GPU container integration evolved (toolkit, RuntimeClass and CDI)

Standard Linux containers use kernel namespaces to separate filesystem mounts, process trees and network stacks. A namespace gives each container its own view of one part of the system. They use control groups, or cgroups, to limit CPU and RAM use. A cgroup is a kernel feature that groups processes and sets limits on them.

When containerd starts a standard container through runc, the container gets a private device filesystem. Runc is the low-level tool that creates a container from its specification. That private filesystem holds only safe pseudo-devices, such as `/dev/null` and `/dev/zero`. Without special injection, the container has neither `/dev/nvidia0` nor the host user-mode driver library. The isolation works as designed, and the GPU stack has to make a controlled hole through it.

The intermediate question is how that hole is made. The answer has changed several times. The history explains why a cluster can hold several overlapping settings at once.

#### Three mechanisms, three different questions

People often mix up the NVIDIA Container Toolkit, the Kubernetes RuntimeClass and CDI. Each one works at a different scope and answers a different question. They appear in the same setup guide, and they all seem to "turn on the GPU". The table sets them side by side.

| Mechanism | Question it answers | Scope | What it does NOT do |
|---|---|---|---|
| **NVIDIA Container Toolkit (`nvidia-ctk`, `/etc/containerd/config.toml`)** | How does this node's container runtime know how to set up NVIDIA devices and handlers? | Node-local runtime configuration. | It is not an application library. It does not tell Kubernetes how many GPUs exist. |
| **RuntimeClass (`node.k8s.io/v1`)** | Which configured runtime handler (runc or nvidia) should kubelet ask containerd to use for this pod? | Cluster-wide Kubernetes object, named by `Pod.spec.runtimeClassName`. | It knows nothing about GPU inventory. It never allocates a GPU or makes one schedulable by itself. |
| **Container Device Interface (`/var/run/cdi/nvidia.yaml`)** | Which exact device files, bind mounts, environment variables and hooks make up the device `nvidia.com/gpu=0`? | Node-local declarative device file, read by containerd or CRI-O. | It does not report capacity to the scheduler. It does not replace the device plugin. |

A RuntimeClass object is only a pointer. It names a handler, such as `handler: nvidia`. That handler must already exist in the `/etc/containerd/config.toml` file on each eligible node. Suppose a pod sets `runtimeClassName: nvidia` and lands on a node where no one wrote the nvidia handler. The pod fails at sandbox creation. The sandbox is the isolated environment that holds the container. This failure happens before the image's entrypoint runs. The entrypoint is the first command the image runs, so a failure before it means the image never got a chance to act.

The snippet below shows a containerd configuration with an nvidia handler. The runc handler is the default. The nvidia handler points to the NVIDIA runtime binary.

```toml
# /etc/containerd/config.toml (untested here)
version = 2
[plugins]
  [plugins."io.containerd.grpc.v1.cri"]
    enable_cdi = true
    [plugins."io.containerd.grpc.v1.cri".containerd]
      default_runtime_name = "runc"
      [plugins."io.containerd.grpc.v1.cri".containerd.runtimes]
        [plugins."io.containerd.grpc.v1.cri".containerd.runtimes.runc]
          runtime_type = "io.containerd.runc.v2"
        [plugins."io.containerd.grpc.v1.cri".containerd.runtimes.nvidia]
          privileged_without_host_devices = false
          runtime_engine = ""
          runtime_root = ""
          runtime_type = "io.containerd.runc.v2"
          [plugins."io.containerd.grpc.v1.cri".containerd.runtimes.nvidia.options]
            BinaryName = "/usr/bin/nvidia-container-runtime"
```

When a pod fails at sandbox creation, check the handler stanza in the containerd file before you look at the image. A missing or misspelled handler name is a common cause of this failure.

#### Common mistakes (part 6.7, intermediate)

- Treating a RuntimeClass as proof that the GPU exists.
- Editing `config.toml` on one node and forgetting the other node pools.
- Assuming CDI replaces the device plugin. It does not. The plugin still reports the GPUs to kubelet.

#### Interview angles (part 6.7, intermediate)

- "Why did the industry move from a Docker wrapper to CDI?" Wrappers needed flags and hooks that were hard to review. A CDI file is declarative, vendor-neutral, and readable before a container starts.
- "What proves a GPU went into the container?" Two checks. `crictl inspect` on the node shows the device in the container spec. `nvidia-smi -L` inside the container prints the same UUID that the plugin handed out.

### 3. Advanced: the Kubernetes device plugin contract and the resource model

Once the host driver and the container runtime are set up on a worker node, the control plane still does not know that the machine owns eight healthy GPUs. Until a device plugin reports those devices to kubelet, the scheduler leaves every GPU pod in Pending. Pending means the pod is waiting and has not started.

Kubernetes closes this gap through the device plugin framework. Every major accelerator vendor implements the same four-function gRPC contract. gRPC is a remote-call framework that uses protocol buffers. The contract covers device discovery, resource allocation, health monitoring, and scheduler integration. Because every vendor uses the same contract, kubelet does not need special code for NVIDIA, AMD or Google hardware. It only needs the plugin to speak the contract.


The table below pairs each vendor plugin with the extended resource name that pods request. The name goes in `resources.limits`, and the scheduler uses it to match a pod to a node.

| Accelerator vendor plugin | Extended resource name | Notes |
|---|---|---|
| `nvidia-device-plugin` | `nvidia.com/gpu`, or MIG names such as `nvidia.com/mig-1g.5gb`, `nvidia.com/mig-3g.20gb`, `nvidia.com/mig-1g.18gb` | Works with NVML, the NVIDIA Container Toolkit, CDI, and the GPU Operator. |
| `amd-device-plugin` | `amd.com/gpu` | Exposes AMD Instinct GPUs that run the ROCm stack. |
| `intel-gpu-plugin` | Intel discrete or integrated GPU resources | Exposes Intel data-center and discrete accelerators. |
| `google-cloud-tpu-device-plugin` | `google.com/tpu` | Exposes Google Cloud TPUs on Google Kubernetes Engine. |
| AWS Neuron device plugin | `aws.amazon.com/neuroncore` | Works with the AWS Neuron SDK. The source gives vendor claims for Trn1 and Trn2 cost and performance. Those claims were not checked in this chapter. |

#### The kubelet gRPC handshake: Register, ListAndWatch and Allocate

On an NVIDIA GPU node, the `nvidia-device-plugin` DaemonSet talks to the local kubelet over UNIX domain sockets. A DaemonSet runs one copy of a pod on every matching node. A UNIX domain socket is a file-based channel between two programs on the same machine. It never leaves the node. The sequence diagram below shows the full path, from registration through allocation.

```mermaid
sequenceDiagram
    participant NVML as Host NVML / Driver
    participant DP as NVIDIA Device Plugin
    participant K as Node Kubelet
    participant API as Kube-APIServer
    participant S as Kube-Scheduler

    DP->>NVML: 1. Query GPU count, UUIDs, health, NUMA topology
    NVML-->>DP: 8 GPUs (GPU-3a1e9f2b-0000 .. 0007, all Healthy)
    DP->>K: 2. gRPC Register(nvidia-gpu.sock, "nvidia.com/gpu")
    Note over DP,K: Log: Registered device plugin for 'nvidia.com/gpu' with Kubelet
    K->>DP: 3. Open gRPC ListAndWatch() stream
    alt All 8 devices Healthy
        DP-->>K: 8 devices (Health: "Healthy")
        K->>API: Patch Node.status: capacity=8, allocatable=8
    else 3 devices fail health check (Xid / ECC)
        DP-->>K: 5 Healthy, 3 Unhealthy
        K->>API: Patch Node.status: capacity=8, allocatable=5
    else Plugin crashes or NVML stream drops
        DP-->>K: gRPC stream closed
        K->>API: Node retains historical capacity=8 and allocatable drops to 0
    end
    S->>API: 4. Bind Pod requesting limits.nvidia.com/gpu: 1
    K->>DP: 5. gRPC Allocate(deviceIDs: ["GPU-3a1e9f2b-0000"])
    DP-->>K: 6. AllocateResponse (device_specs, mounts, env / CDI annotations)
```

The diagram has three branches in the middle, and they matter in production. A healthy node advertises all eight devices. A node with three failing devices advertises five. A plugin that crashes leaves the node with its old capacity and no allocatable GPUs. That is why a crashed plugin looks different from a sick GPU in `kubectl`.

The startup log of a healthy device-plugin pod shows three steps, in order. First, the plugin starts a filesystem watcher on `/var/lib/kubelet/device-plugins/`. That lets it notice when the socket is removed, so it can register again after a kubelet restart. Second, the plugin starts its gRPC server on a socket in that folder, such as `nvidia-gpu.sock`. Third, the plugin calls `Register()` on `kubelet.sock`. That call prompts kubelet to open the long-lived `ListAndWatch()` stream. The stream stays open for the life of the plugin, so kubelet hears about health changes as they happen.

```text
$ kubectl logs -n gpu-operator nvidia-device-plugin-daemonset-4kxqz
I0812 09:14:02.881112       1 main.go:279] Starting FS watcher.
I0812 09:14:02.881390       1 main.go:287] Starting OS watcher.
I0812 09:14:02.912004       1 main.go:337] Retrieving plugins.
I0812 09:14:03.004215       1 server.go:216] Starting GRPC server for 'nvidia.com/gpu'
I0812 09:14:03.006771       1 server.go:139] Starting to serve 'nvidia.com/gpu' on /var/lib/kubelet/device-plugins/nvidia-gpu.sock
I0812 09:14:03.011552       1 server.go:146] Registered device plugin for 'nvidia.com/gpu' with Kubelet
```

Each log line matches one of those steps. The line that reads `Registered device plugin for 'nvidia.com/gpu' with Kubelet` means registration worked. If that line is missing, the plugin has not reached kubelet, and nothing later on the node fixes that.

#### Reading capacity, allocatable and allocated resources

Running `kubectl describe node gpu-node-07` shows three separate numbers for `nvidia.com/gpu`. Read them as three layers of state. If you mix them up, you may blame the scheduler for a problem that is really a failed health check, or a GPU that a running pod already uses. Imagine a node with capacity 8 and allocatable 8, and 6 GPUs allocated. The plugin sees all eight cards. Six are in use, so only two are free for the next pod.

```text
$ kubectl describe node gpu-node-07
...
Capacity:
  cpu:                64
  memory:             527923648Ki
  nvidia.com/gpu:     8
Allocatable:
  cpu:                63500m
  memory:             520192000Ki
  nvidia.com/gpu:     8
...
Allocated resources:
  Resource           Requests    Limits
  --------           --------    ------
  nvidia.com/gpu     6           6
```

Each field is one layer between hardware discovery and pod binding. The table shows what each state means, and what it does not prove. A field with a number does not prove that the number is still true today.

| Node or pod state | Exact meaning | What it does NOT prove |
|---|---|---|
| **Capacity: nvidia.com/gpu: 8** (128 CPU and 1056588288Ki memory on larger hosts) | Total device count the device plugin reported when it registered with kubelet. | That the plugin is still running, that all 8 GPUs are healthy, or that any GPU is free. |
| **Allocatable: nvidia.com/gpu: 8** | Number of healthy GPUs available to Kubernetes scheduling, before subtracting running pods. | That any GPU is unallocated, that containerd can inject `/dev/nvidia*`, or that CUDA will start. |
| **Allocated resources: 6** | Sum of GPUs reserved by pods already bound to `gpu-node-07`. That leaves 8 minus 6, which is 2 free units. | That the 6 bound pods started CUDA or are running kernels. |
| **Capacity 8 and Allocatable 5** | 3 of the 8 physical GPUs reported Unhealthy over the device stream after boot. | That the GPUs were removed from the PCIe bus. |
| **Capacity 8 and no Allocatable line** | The plugin registered 8 GPUs earlier, but the plugin container then crashed or lost its registration. | That the node never had GPUs. |
| **No `nvidia.com/gpu` line in Capacity or Allocatable** | The device plugin has never finished registration on this node since the Node object was created. The plugin may be failing with `Unable to load NVML: library not found`. | That the node is CPU-only. Always check `lspci` first. |

#### Common mistakes (part 6.7, advanced)

- Reading a Running device plugin as proof that GPUs are advertised. Check Allocatable.
- Writing a limit but no request, or mismatched values, and wondering why the API rejects the pod.
- Setting `hostPID: true` to see GPU processes.
- Forgetting that time-slicing is a plugin setting, not a pod setting.

#### Interview angles (part 6.7, advanced)

- "Walk me through the three contracts from a pod manifest to a working CUDA context." The plugin and kubelet advertise and allocate devices. The runtime and CDI attach them. CUDA in the image uses the mounted libraries.
- "A node shows Capacity 8, Allocatable 5. What happened?" Three GPUs failed health checks and were marked Unhealthy. Look at kernel logs for Xid errors before you touch the plugin.
- "Why can't a pod request 0.5 GPUs?" Extended resources are whole numbers. Sharing is a plugin setting, such as MIG or time-slicing.

### How it fails

In simple words, these are the failures in the device plugin and container chain that you will meet most often. Many look like application bugs at first. The cause usually sits one layer lower, in the host driver, the device files, or the runtime config.

When a node drops its allocatable GPUs, or containers fail at startup, resist the urge to restart things. A restart erases the logs and pod state that show which boundary broke. Work from the bottom up instead. Check the hardware, the host driver, the plugin, the kubelet, and then the runtime.

| # | Failure | Symptom | Root cause | Fix |
|---|---|---|---|---|
| 1 | Hardware initialization failure (`RmInitAdapter failed`) with capacity 8 and no allocatable | `kubectl get node` shows capacity 8 and no allocatable line. `lspci` shows the A100 card and `lsmod` shows the nvidia modules loaded. `nvidia-smi` fails, and `journalctl -k` prints `RmInitAdapter failed`. The plugin logs `could not load NVML library` and restarts in a back-off loop. | The host driver could not start the GPU adapter. The plugin crash is only a symptom. | Cordon the node and save the evidence. Run the approved host fix, such as a GPU reset or a cold reboot, or send the card to hardware repair. Do not start with a plugin redeploy. |
| 2 | Stale kernel module and user-mode driver mismatch | Node shows 0 allocatable GPUs. The plugin logs `Driver Not Loaded`. Host `dmesg` shows `NVRM: API mismatch`. | An old kernel module stayed loaded after a newer user-mode driver was installed. | Drain and reboot the node. If you must avoid a reboot, stop every process that holds `/dev/nvidia*` (check with `lsof`), then unload and reload the modules. |
| 3 | Kubelet cannot reach the plugin socket | The host `nvidia-smi` works and the plugin pod is Running, but allocatable is missing. Kubelet logs show a registration request and then `context deadline exceeded` on the plugin socket. | Wrong socket path, a wrong SELinux or AppArmor label, or a stuck gRPC listener. | Check the `device-plugins` host mount and the security label on the plugin DaemonSet. Restart the plugin pod, then confirm registration in the logs. |
| 4 | Runtime hook cannot create the device file | The pod binds to a node, then fails at container creation. The event says the hook failed with `no such device`. | The plugin picked a GPU whose `/dev/nvidia*` file or CDI entry is missing on the host, or the hook cannot reach `/dev`. | Cordon the node. Check the device files and `/var/run/cdi/nvidia.yaml`. Regenerate the CDI file with `nvidia-ctk cdi generate`, then test with a small pod before you uncordon the node. |
| 5 | Empty device list in the container spec | The pod is Running with one GPU allocated, but PyTorch fails with `CUDA_ERROR_NO_DEVICE`. `crictl inspect` shows an empty devices list, and `nvidia-smi` is not found in the container. | The toolkit wrote its settings to the wrong `config.toml` path, or the runtime was not restarted. | Point `CONTAINERD_CONFIG` and `CONTAINERD_SOCKET` at the active paths. Let the toolkit reconcile and restart containerd. Confirm `/dev/nvidia0` appears in `crictl inspect`. |
| 6 | Version drift across node pools | The same pod manifest works on one pool and fails on another. `nvidia-ctk --version` differs between the pools. | An image refresh or a manual edit left two pools on different toolkit versions and handler settings. | Use one version-controlled node image and one GPU Operator policy for all pools. Gate each pool rollout on an automated validation job. |
| 7 | Pod sent to a missing runtime handler | The pod fails at sandbox creation, before its entrypoint runs. | The pod names `runtimeClassName: nvidia`, but no node has an nvidia handler in its containerd config. | Add the handler stanza on every eligible node, or move the pod to nodes that have it. Check the handler name for spelling. |
| 8 | Plugin runs but advertises zero GPUs | The plugin pod stays Running. Allocatable is 0, and nothing is logged as an error. | The plugin was started without fail-on-init-error, so it hides NVML startup failures. | Turn on `--fail-on-init-error=true` (or the matching environment setting). A crash is easier to see and alert on than a silent zero. |
| 9 | Pod stays in a container that cannot see host PIDs | Operators set `hostPID: true` to see which process holds the GPU. | Host PIDs are hidden inside a PID namespace by design. | Use node-side attribution or DCGM metrics. Do not weaken isolation for tenants. |
| 10 | Pod requests without limits | The API rejects the manifest, or the pod never schedules. | Extended resources must appear in limits as whole numbers. | Put `nvidia.com/gpu` in `resources.limits`. If you also set requests, make the numbers match. |

#### Common mistakes (part 6.7, failure table)

- Starting with the plugin when the fault is in the kernel log.
- Assuming forward compatibility can repair a host with no loaded driver.
- Leaving old containerd settings in place after a toolkit change.

#### Interview angles (part 6.7, failure table)

- "A pod is Running but PyTorch says no device. What do you check first?" Look at the device list in `crictl inspect`, then check `nvidia-smi -L` inside the container.
- "Why is a crashed plugin different from a sick GPU?" A crashed plugin keeps old capacity and drops allocatable. A sick GPU shows as Unhealthy, so allocatable drops by a smaller count.

### Checkpoint questions (part 6.7)

<details>
<summary>**3. What character device files must exist inside a container for a single-GPU CUDA workload on GPU 0 to start?**</summary>

At minimum, the container needs `/dev/nvidia0` with major 195 and minor 0, `/dev/nvidiactl` with major 195 and minor 255, and `/dev/nvidia-uvm` with dynamic major 238 and minor 0. If MIG partitioning is enabled, it also needs the `/dev/nvidia-caps/*` capability files.
</details>

<details>
<summary>**9. What are the three gRPC steps in the kubelet device-plugin contract, and when does each one happen?**</summary>

First, when the plugin starts, it calls `Register()` on `/var/lib/kubelet/device-plugins/kubelet.sock`. The call registers the resource name `nvidia.com/gpu` and the plugin's socket. Second, kubelet opens a long-lived `ListAndWatch()` stream. That stream delivers discovered device UUIDs and continuous health updates. Third, after the scheduler binds a GPU pod to the node, kubelet calls `Allocate()` with the chosen UUIDs. The reply gives the runtime the device paths, mounts, environment variables, or CDI annotations it needs.
</details>

<details>
<summary>**12. What does it mean when a node shows capacity 8 but allocatable 5?**</summary>

All 8 physical GPUs were discovered when the plugin registered, so capacity is 8. Afterward, 3 of those 8 GPUs failed health checks, with faults such as an uncorrectable ECC error (Xid 48) or a bus error (Xid 79). The plugin reported them as Unhealthy on the device stream.
</details>

<details>
<summary>**16. How do you tell a capacity shortage from a label or affinity mismatch when a GPU pod is stuck in Pending?**</summary>

Check the `FailedScheduling` event in `kubectl describe pod`, because it names the clause that blocked the pod. In the message `0/40 nodes are available: 15 Insufficient nvidia.com/gpu, 25 node(s) didn't match Pod's node affinity/selector`, the first clause says 15 nodes had no free GPUs. The second clause says 25 nodes were filtered out by placement rules before GPU capacity was checked.
</details>

<details>
<summary>**17. On an affected node, `lspci` shows the A100 card and `lsmod` shows the driver loaded. Host `nvidia-smi` fails, and the kernel log shows `RmInitAdapter failed`. The device plugin is in CrashLoopBackOff, logging that NVML could not load. Which component is the root cause?**</summary>

The root cause is the host driver and hardware initialization layer. It shows up as `RmInitAdapter failed` in `journalctl -k`. The plugin's CrashLoopBackOff is only a symptom, because NVML cannot start when the host driver fails to initialize the GPU adapter. Fix the host driver or the hardware. Do not redeploy the device plugin.
</details>

## 6.8 Node feature discovery and GPU feature discovery

If you are on call, an alert usually starts with one of two symptoms. A GPU pod sits in Pending, or it runs on hardware that no longer matches what the workload expects. Both symptoms come from node labels. Labels are key and value tags on a Node object. The scheduler reads them to decide where a pod can go. This part explains where those labels come from and why they can go wrong.

Mixed pools are where discovery labels matter most. The table shows three pool types where a placement can look valid to the scheduler and still be wrong for the hardware. Each row is a placement the scheduler accepts without complaint.

| Cluster scenario | Hardware pool details | Operational impact without discovery metadata |
|---|---|---|
| Heterogeneous inference pool | 10 older NVIDIA T4 GPU nodes (16 GB VRAM each, Turing architecture) | A 70B-parameter LLM or an Ampere or Hopper BF16 workload (compute major 8 or higher) lands on a 16 GB T4 or Volta V100 node and crashes at once. |
| Heterogeneous training pool | 10 NVIDIA H100 GPU nodes (80 GB HBM3 each, Hopper architecture), within 20 GPU nodes in total | A small 7B-parameter quantized model that needs 8 GB of VRAM lands on an 80 GB H100 node under a bare `limits.nvidia.com/gpu: 1` request. |
| Manual labeling at scale | 1,000 GPU worker nodes across kernel upgrades, MIG changes and RMA replacements | Manual labels drift after maintenance windows (a 09:15 MIG reconfiguration after an 08:40:11 probe), and cause silent scheduler misplacements. |

### Basics before you start

In simple words, a label is a short tag on a node, such as `nvidia.com/gpu.product=NVIDIA-H100-80GB-HBM3`. The scheduler reads labels when it places a pod. A label is only as good as the process that wrote it.

Some terms come up often in this part.

- Label. A key and value pair on a Kubernetes object. Example: `nvidia.com/mig.capable=true`.
- Node Feature Discovery (NFD). A Kubernetes project that runs on every node. It reads hardware and operating system facts and writes them as labels. Its labels start with `feature.node.kubernetes.io/`.
- GPU Feature Discovery (GFD). An NVIDIA DaemonSet that runs on GPU nodes after the driver loads. It reads GPU details through NVML and writes labels that start with `nvidia.com/`.
- DaemonSet. A workload that runs one pod on every matching node.
- PCIe. The internal bus that connects the GPU card to the motherboard. The kernel lists PCIe devices at boot, even before a driver loads.
- PCI class and vendor ID. Numbers that say what kind of PCI device a card is and which company made it. `10de` is NVIDIA. `0302` is a 3D controller, which is how data-center GPUs identify themselves.
- Multi-Instance GPU (MIG). A mode that splits one GPU into several isolated partitions, called slices or instances.
- Time-slicing. A plugin setting that lets several pods share one GPU by taking turns.
- nodeSelector. A pod setting that places the pod only on nodes with an exact label value.
- nodeAffinity. A richer pod rule. It can use operators such as `Gt` (greater than) and can express a soft preference.
- Taint and toleration. A node taint repels pods. A pod toleration lets a pod be considered on a tainted node. A toleration does not attract a pod to that node.
- Service class. A label that a platform team sets to name a pool of hardware, so application teams do not name a specific GPU model.

A tiny example: a GPU node reboots after a driver update. Its label `nvidia.com/cuda.driver-version.full` still shows the old version, because discovery has not run since the update. The scheduler trusts that old label until discovery runs again.

### 1. Basics: Node Feature Discovery (NFD) and GPU Feature Discovery (GFD)

Picture a freshly booted GPU worker node. It may not have the NVIDIA driver or `nvidia-smi` installed yet. Any tool that reads the GPU through NVML fails on a host with no driver. The cluster stays blind to the hardware. This is a chicken-and-egg problem. The tool that reads the GPU needs the driver, and the driver is what the cluster is trying to confirm.

The Linux kernel lists PCIe devices at boot, whether or not a vendor driver is loaded. Kubernetes therefore splits hardware discovery into two stages. The first stage detects raw PCIe hardware. It does not need a driver. The second stage queries NVML for card details. It needs the driver.

#### Stage 2: GPU Feature Discovery (GFD), NVML hardware and sharing introspection

Once the NVIDIA kernel driver is loaded, GFD starts as a DaemonSet on GPU nodes. It queries NVML and `nvidia-smi` to read the card and driver state. It then publishes `nvidia.com/*` labels that describe the exact GPU. Because GFD runs after the driver, its labels say more about the card than NFD's presence flags. The table below lists the GFD labels you will meet most often, with example values from two nodes.

| GFD node label key | What it describes | Example value (A100 40GB) | Example value (H100 80GB, gpu-node-03) |
|---|---|---|---|
| `nvidia.com/gpu.present` | Confirms NVIDIA GPU discovery succeeded | `"true"` | `"true"` |
| `nvidia.com/gpu.count` | Number of schedulable GPUs, MIG instances, or time-sliced virtual GPUs on the node | `"4"` (or `"14"` for two A100s in seven 1g.5gb MIG slices each; `"80"` for 10 GPUs with `replicas: 8`) | `"8"` |
| `nvidia.com/gpu.product` | GPU model name. Adds `-MIG-<profile>` in single MIG mode and `-SHARED` in time-slicing mode. | `"A100-SXM4-40GB"` (or `"NVIDIA-A100-SXM4-40GB"`) | `"NVIDIA-H100-80GB-HBM3"` |
| `nvidia.com/gpu.memory` | Framebuffer memory per GPU, or per single-MIG slice, in MiB | `"40537"` (or `"40960"`) | `"81920"` |
| `nvidia.com/gpu.family` | GPU microarchitecture family | `"ampere"` | `"hopper"` (a T4 shows `"turing"`) |
| `nvidia.com/cuda.driver-version.full` | Full installed NVIDIA host driver version | `"525.105.17"` | `"550.90.07"` |
| `nvidia.com/cuda.runtime.version.full` | Full CUDA runtime version that the driver supports | `"12.2"` | `"12.4"` |
| `nvidia.com/gpu.compute.major` | Major CUDA compute capability | `"8"` | `"9"` |
| `nvidia.com/gpu.compute.minor` | Minor CUDA compute capability | `"0"` | `"0"` |
| `nvidia.com/gpu.machine` | Host chassis or cloud instance family | `"dgx-a100"` | Cloud or chassis string |
| `nvidia.com/mig.capable` | Whether the physical GPU supports MIG partitioning | `"true"` | `"true"` |
| `nvidia.com/mig.strategy` | Active MIG strategy (`"single"`, `"mixed"`, or unset or `"none"` when MIG is off) | `"single"` or `"mixed"` | `"single"` |
| `nvidia.com/mig-<profile>.count` | Count of one MIG profile when `mig.strategy=mixed` | `"2"` (for `nvidia.com/mig-1g.5gb.count`) | Per-profile count in mixed mode |
| `nvidia.com/gpu.replicas` | Virtual GPU multiplier per physical GPU, or per MIG slice, under time-slicing | `"8"` (when `replicas: 8` is set) | `"1"` (when exclusive) |

Each row describes one property of the card. A node needs several labels to be described fully. Read the family and compute capability labels together when you choose a workload. The family tells you the generation. The compute capability tells you which instructions the card can run.

#### Common mistakes (part 6.8, basics)

- Reading a single label as proof that the node is ready for work.
- Editing a discovery label by hand. The next discovery run overwrites it.
- Forgetting that `-SHARED` in the product name means the card is shared.

#### Interview angles (part 6.8, basics)

- "Why do you need both NFD and GFD?" NFD shows the card is present before the driver loads. GFD shows what the card is after the driver loads.
- "What does `nvidia.com/mig.capable=true` prove?" Only that the silicon supports MIG. It does not prove MIG mode is on or that any MIG slice exists.

### How it fails

If you are on call, an alert usually starts with one of two symptoms. A GPU pod sits in Pending. Or it runs on hardware that no longer matches what the workload expects. Discovery failures fall into two groups. Loud scheduling blocks leave pods Pending, because a required label is missing or misspelled. Silent misplacements are more dangerous. Stale labels send the scheduler to a wrong hardware state, and no error is logged. The diagram below shows how to tell them apart. Start with the event message, because it names the label the scheduler could not match. Silent misplacements need a different first step. Compare timestamps before you look at any pod.

```mermaid
flowchart TD
    A["Symptom: GPU Pod Pending or placed on wrong node state"] --> B{"Check FailedScheduling event in kubectl describe pod"}
    B -->|"didn't match Pod's node affinity/selector"| C{"Does any node carry the required label key/value?"}
    C -->|"No (0/40 nodes matched)"| D["Missing Service Class or Failed Discovery DaemonSet: Check NFD/GFD Pods and platform class controller"]
    C -->|"Some nodes match, others in same pool do not"| E["Per-Node Pool Asymmetry (e.g. gpu-node-13 missing mig.strategy): Compare --show-labels across pool"]
    B -->|"Pod scheduled, but fails or runs on wrong MIG/driver state"| F{"Compare nfd-worker / GFD log timestamp vs last maintenance time"}
    F -->|"Probe timestamp (08:40:11) < Maintenance (09:15)"| G["Stale Discovery Drift: Re-run discovery & gate on gpu-validation=passed"]
    F -->|"Timestamps current"| H["Check SKU-coupling / nodeSelector exact-match trap (e.g. 40960 vs 40537 MiB)"]
```

The table below lists the failures, the symptom you will see, the boundary where the cause sits, and the fix. Read the symptom column first. It contains the exact text you will find in `kubectl describe`, `kubectl logs` and the node labels.

| # | Failure | Exact symptom and command evidence | Root cause boundary | Remediation |
|---|---|---|---|---|
| 1 | Missing service-class label blocks all 40 nodes (`0/40 nodes are available`) | Pod `training-job-0` stays Pending. `kubectl describe pod training-job-0` prints `Warning FailedScheduling ... 0/40 nodes are available: 40 node(s) didn't match Pod's node affinity/selector: key "gpu.platform.example/class" value "training-topology" not found.` Yet 25 of the 40 nodes have healthy GPUs. | **Platform service class or discovery publishing boundary.** Every node failed the label check before GPU capacity was checked. | Do not weaken the workload's selector first. Find out why the platform controller or discovery pipeline did not publish `gpu.platform.example/class=training-topology` on the 25 qualified nodes after validation. |
| 2 | Stale label after maintenance (probe at 08:40:11, MIG change at 09:15) | A node's MIG layout changes during maintenance at 09:15, but workloads that target the old layout still land on `gpu-node-19` and fail. `kubectl logs -n node-feature-discovery nfd-worker-gpu-node-19-p8k1 --tail=3` shows `labeling node "gpu-node-19"` at 08:40:11, and `0 label(s) changed since last run`. | **Discovery freshness boundary.** No probe has run since 08:40:11. The API still shows old MIG and driver labels after the 09:15 change. | Remove `gpu-validation=passed` before maintenance starts. Trigger an explicit GFD and NFD re-probe after the 09:15 change. Admit the node again only after the labels are newer than 09:15 and validation passes. |
| 3 | Label asymmetry inside one pool (`gpu-node-19` and `gpu-node-13`) | Workloads fail now and then, or eligible capacity drops, in a pool that should be uniform. `--show-labels` shows `gpu-node-19` with `nvidia.com/mig.capable=true` and `nvidia.com/mig.strategy=single`. `gpu-node-13` has only `nvidia.com/mig.capable=true`, and `mig.strategy` is absent. | **Per-node GFD or MIG manager drift boundary.** The GFD pod on `gpu-node-13` could not query NVML, or MIG Manager did not finish applying the single strategy. | Check the `gpu-feature-discovery` and `mig-manager` pod logs on `gpu-node-13`. Bring its MIG state in line with `gpu-node-19`. Alert on label differences between nodes in the same pool. |
| 4 | nodeSelector exact-string trap on memory or SKU (`40960` against `40537` MiB) | A Deployment with `nodeSelector: {nvidia.com/gpu.memory: "40960"}` stays Pending on an A100-40GB cluster. GFD reports `nvidia.com/gpu.memory: "40537"`. The same happens on an H100 cluster that reports `"81920"`. | **Manifest over-specification boundary.** nodeSelector uses exact string equality, so `"40960"` does not match `"40537"` or `"81920"`. | Replace the exact memory check with nodeAffinity using `operator: Gt` and `values: ["40000"]`. Or select on a governed platform service class. |
| 5 | `nvidia.com/mig.capable=true` mistaken for active MIG resources | A pod requests `nvidia.com/mig-1g.10gb: 1` and selects `nvidia.com/mig.capable: "true"`. It binds or stays Pending with `Insufficient nvidia.com/mig-1g.10gb`. | **Inventory versus configuration boundary.** `mig.capable=true` only says the hardware supports MIG. It does not say MIG mode is on, or that 1g.10gb slices exist. | Match the selector to the resources the device plugin actually advertises, such as `nvidia.com/mig.strategy` and `nvidia.com/mig-1g.10gb.count`. |
| 6 | Toleration added but no GPU request or selector | A GPU-tolerant pod lands on a CPU-only node and never gets a GPU. | **Toleration semantics boundary.** A toleration only removes a repel. It does not attract the pod. | Add a GPU limit and a nodeSelector or affinity rule to the pod template. |
| 9 | Time-sliced node picked for latency-sensitive work | A latency-sensitive job shares a card with another job, and its response times vary. The product label shows the `-SHARED` suffix. | **Sharing-mode visibility boundary.** The suffix is the only sign of sharing, and the manifest did not check it. | Select on a product value or service class without `-SHARED`, or use a dedicated exclusive pool. |

Row 2 is a timeline problem. The probe ran at 08:40:11, the MIG change happened at 09:15, and no probe ran in between. The Node object kept describing the old layout. Row 3 is a consistency problem, where two peers in one pool disagree. Rows 2 and 3 are the first things to check after maintenance, because both point to labels that no longer match the node. When a GPU pod is Pending, check whether any node carries the required label before you change the workload. A label missing from every node is a discovery or publishing problem. A label present on some nodes and absent on others is a pool asymmetry problem, and it needs a different fix.

#### Common mistakes (part 6.8, failure table)

- Changing the workload selector before checking whether any node carries the label.
- Trusting a Running discovery pod without checking its last probe time.
- Using `mig.capable` as if it meant MIG slices exist.

#### Interview angles (part 6.8, failure table)

- "A GPU pod is Pending with 0/40 nodes available. What do you do?" Read the FailedScheduling event. Check whether any node carries the label. If none do, look at discovery and the service-class controller. Do not change the pod first.
- "How would you catch a silent misplacement?" Compare the discovery probe time with the last maintenance event. A probe that predates the change means the labels are stale.

### Checkpoint questions (part 6.8)

<details>
<summary>**1. Why does a Kubernetes GPU platform need both Node Feature Discovery (NFD) and GPU Feature Discovery (GFD), in addition to the NVIDIA device plugin?**</summary>

Without NFD and GFD, you see only an integer count of healthy resources, such as `nvidia.com/gpu: 8`. The device plugin does not expose hardware attributes to the scheduler. NFD runs on every node and detects OS, CPU and raw PCIe facts, such as `feature.node.kubernetes.io/pci-0302_10de.present=true` and `pci-10de.present=true`, before a GPU driver is installed. Once the GPU Operator loads the driver, GFD queries NVML and publishes GPU-specific labels. Those include `nvidia.com/gpu.product`, `gpu.memory`, `gpu.compute.major`, `mig.strategy`, and `gpu.replicas`.
</details>

<details>
<summary>**4. Why is the GFD label `nvidia.com/gpu.product=NVIDIA-H100-80GB-HBM3` not enough proof that a node is ready to run production GPU workloads?**</summary>

That label is a point-in-time inventory observation. GFD wrote it when its last discovery probe ran. It does not prove that the host kernel driver is healthy now, or that the container runtime can inject `/dev/nvidia*` devices. It also does not show that the device plugin is registered, or that the validation workload (`GPU_NODE_VALIDATED`) succeeded after the latest maintenance event.
</details>

<details>
<summary>**6. How can a workload make sure it gets an exclusive physical GPU and avoids a time-sliced node?**</summary>

The workload can select a `nvidia.com/gpu.product` value, or a platform service class, that does not carry the `-SHARED` suffix. The platform team can also set `renameByDefault: true` in the device plugin. Time-sliced GPUs are then advertised as `nvidia.com/gpu.shared`, and exclusive GPUs stay as `nvidia.com/gpu`.
</details>

<details>
<summary>**9. Why can a nodeSelector on `nvidia.com/gpu.memory: "40960"` cause unexpected Pending pods, even when 40 GB A100 or 80 GB H100 nodes are idle?**</summary>

Kubernetes nodeSelector matches label values as exact strings. On a 40 GB A100, GFD often reports usable framebuffer memory as `"40537"` MiB, not `"40960"` MiB. An 80 GB node reports `"81920"` MiB. An exact match on `"40960"` rejects both nodes. A nodeAffinity rule with `operator: Gt` and `values: ["40000"]` accepts both.
</details>

<details>
<summary>**15. When `kubectl describe pod training-job-0` shows `0/40 nodes are available: 40 node(s) didn't match Pod's node affinity/selector`, is the cluster out of GPUs?**</summary>

No. When all 40 nodes fail the affinity or selector check, the scheduler rejects every node during label filtering. It never reaches the GPU capacity check. Either the `training-topology` service class was never applied to the 25 qualified nodes, or discovery validation removed the label.
</details>

## 6.9 The GPU Operator: architecture and operands

A GPU node that passed its installation script last week can misbehave today. The script ran once, printed a success message, and exited. Since then, the node has kept changing. Autoscalers add machines, administrators drain hosts for kernel patches, and technicians swap failed GPUs. A script that finished on Monday says little about the node on Thursday.

This part explains the NVIDIA GPU Operator. The operator keeps the node-level GPU software stack in the state you asked for. It also explains why a healthy-looking status can hide a sick node, and how to check each layer in order.

The table puts numbers on three traps, so you can see how far one bad change reaches with and without a canary pool. A canary pool is a small group of nodes that receives a change first, so a failure stays small.

| Production trap | Cluster scenario and numbers | Operational consequence |
|---|---|---|
| Unpooled ClusterPolicy driver update | 60 GPU nodes. 35 nodes run kernel `6.5.0-1015-aws` and receive `nvcr.io/nvidia/driver:550.90.07-ubuntu22.04`. | Degrades 35 of 60 nodes (58.33 percent) of cluster GPU capacity. A 3-node canary pool caps the blast radius at 3 of 60 (5.0 percent), and leaves 57 nodes untouched. |
| Trusting ClusterPolicy `status.state: ready` (reason `OperandsReady`) | A 25-node pool where the driver and toolkit DaemonSets are 25 of 25 ready. | The device plugin DaemonSet is 24 of 25 ready, because `pod/nvidia-device-plugin-daemonset-h9x2q` is in CrashLoopBackOff (6 restarts over 14 minutes). |
| Oversized driver DaemonSet `maxUnavailable` | A 40-node cluster with 8 GPUs per node (320 GPUs), 6 minutes per batch, and a 28-GPU inference headroom budget. | `maxUnavailable: 4` takes 4 times 8 = 32 GPUs offline across 10 batches (60 minutes), which breaches the budget. Reducing it to `maxUnavailable: 2` takes 16 GPUs offline. |

### Basics before you start

In simple words, the GPU Operator is a controller. A controller is a program that watches objects in Kubernetes and keeps the cluster matching what those objects say. The GPU Operator watches one big object that describes the whole GPU software stack.

Some terms come up often in this part.

- Operator. A controller that manages one application using its own custom object. The GPU Operator is one.
- Custom resource and CRD. A custom resource is an object of a type that you add to Kubernetes. A Custom Resource Definition, or CRD, is the schema that teaches the API server about that type.
- ClusterPolicy. The custom resource that describes the GPU stack for the whole cluster. You write it once, and the operator applies it to every matching node.
- Reconcile. The controller compares what you asked for with what exists. It then makes small changes until the two match.
- DaemonSet. A workload that runs one pod on every matching node.
- Operand. One of the parts the operator installs. Examples are the driver, the container toolkit, the device plugin, feature discovery, DCGM and the validator.
- Init container. A container that runs to completion before the main container in the same pod starts. It works as a gate.
- Privileged container. A container with nearly all the host's kernel rights. Driver containers need this, because they load kernel modules.
- Kernel module. Driver code that the Linux kernel loads, such as `nvidia.ko`.
- Secure Boot and MOK. Secure Boot only loads kernel code that a trusted key signed. The Machine Owner Key (MOK) database is where a host keeps extra keys that it trusts.
- Canary pool. A small group of nodes that receives a change first, so that a failure stays small.
- maxUnavailable. The number of pods a DaemonSet rolling update may take down at the same time.
- Headroom. Spare capacity kept free, so a service still meets its target during maintenance.

A tiny example: a web Deployment can restart any replica at any time, because no replica depends on another. A GPU node is different. The driver must load before the toolkit can configure the runtime, and the runtime must be ready before the device plugin can advertise a GPU. The order matters.

### 1. Basics: the Kubernetes operator pattern, ClusterPolicy and node operand targeting

Think about how you run a stateless web service. You write a Deployment. Kubernetes starts a few replicas, and any replica can die and restart without anyone noticing. The start order does not matter, because no replica depends on another.

The GPU software stack on a worker node is different. Its components must start in a strict order, from the hardware up to user space. User space is the layer where applications and libraries run, above the kernel. The stack must inspect the host kernel, change the container runtime configuration on the host, and check that CUDA starts before it admits tenant pods. A tenant pod is a workload that belongs to one of your users or teams. If any step runs out of order, the node can accept work it cannot run.

The NVIDIA GPU Operator manages this with two control-plane ideas. The first is one desired-state object. Instead of separate Helm charts or Ansible playbooks for every daemon, the platform team defines one cluster-wide ClusterPolicy in the API group `nvidia.com/v1`. The second is a reconcile loop. The `gpu-operator` controller watches the ClusterPolicy and the Node objects. It reconciles the child DaemonSets when NFD labels a node with `feature.node.kubernetes.io/pci-10de.present=true`. NFD is Node Feature Discovery, the service that labels nodes with hardware facts.

#### How the operator targets GPU nodes (nvidia.com/gpu.deploy.* labels)

How does the GPU Operator make sure GPU DaemonSets land on GPU worker nodes, and stay off CPU-only control-plane and management hosts? Picture a control-plane node that also runs a monitoring agent. You would not want a driver container loading kernel modules on that machine. When the operator controller sees the NFD NVIDIA PCIe label, it combines that fact with the ClusterPolicy. It then writes eight explicit operand labels onto the Node object. Each label is a switch that says whether one operand may run on that node.

```text
GPU Operator operand targeting labels (kubectl describe node node001 | grep nvidia):
  nvidia.com/gpu.deploy.driver=true             (or false when driver.enabled: false)
  nvidia.com/gpu.deploy.container-toolkit=true
  nvidia.com/gpu.deploy.device-plugin=true
  nvidia.com/gpu.deploy.gpu-feature-discovery=true
  nvidia.com/gpu.deploy.dcgm=true
  nvidia.com/gpu.deploy.dcgm-exporter=true
  nvidia.com/gpu.deploy.node-status-exporter=true
  nvidia.com/gpu.deploy.operator-validator=true
```

Each managed DaemonSet uses its matching label as a node selector. A node selector is a rule that lets a pod land only on nodes that carry a given label. That is why CPU-only management nodes never receive driver, toolkit, device-plugin or validator pods. If you list the labels on a GPU worker node, you can predict which operands will land there. The node picks up the full stack automatically. You do not name each operand in a per-node script.

The table shows which components land on which kind of host in a Base Command Manager (BCM) 11 cluster. BCM 11 is NVIDIA's cluster manager for these systems.

| Node role in a BCM 11 cluster | Example hostname and Kubernetes version | Scheduled GPU Operator components |
|---|---|---|
| CPU control-plane or management node | `basecm11` (`v1.34.7`) | Runs the `gpu-operator` controller Deployment, `gpu-operator-node-feature-discovery-master`, and `nfd-worker`. |
| GPU worker nodes | `node001`, `node002` (`v1.34.7`) | Receive `nvidia.com/gpu.deploy.*=true` labels and run the full node operand DaemonSet stack. |

The control-plane node runs only the controller and feature discovery components. The GPU worker nodes run the full stack. The labels follow the hardware, not the machine's name. A new GPU node that carries the PCI label gets the full stack without anyone editing a list. The diagram below shows how the pieces depend on each other.

```mermaid
flowchart TD
    Policy["ClusterPolicy CR (nvidia.com/v1)"] --> Controller["GPU Operator Controller"]
    NFD["NFD Worker (pci-10de.present=true)"] --> Controller
    Controller -->|"Applies nvidia.com/gpu.deploy.* labels"| Driver["Driver DaemonSet (or Host Driver)"]
    Driver --> DriverOK{"DriverOK: nvidia.ko loaded & nvidia-smi exits 0?"}
    DriverOK -->|"No (kernel/signing mismatch)"| Blocked["Downstream Pods stay in Init:0/1 or Init:0/4"]
    DriverOK -->|"Yes"| Toolkit["Container Toolkit DaemonSet (init: driver-validation)"]
    DriverOK -->|"Yes"| GFD["GPU Feature Discovery (GFD)"]
    DriverOK -->|"Yes"| DCGM["DCGM / DCGM Exporter"]
    Toolkit -->|"Runtime configured"| Plugin["Device Plugin DaemonSet (init: toolkit-validation)"]
    Plugin -->|"Allocatable > 0"| Validator["Operator Validator Pod (4 init containers)"]
```

Read the diagram from the top. Nothing downstream of the driver check starts until that check passes. The driver check is the single gate that most other gates depend on. It is the first place to look when a node stays quiet.

### 2. Intermediate: operand dependency ordering, init containers and the operator validator

Consider what happens when a new GPU node joins the cluster. Its deployment labels appear, and the node starts to receive DaemonSet pods. The operator does not run its steps one after another like a shell script. Kubernetes schedules every matching DaemonSet pod onto the node at about the same time. Without local ordering, the container toolkit pod could patch containerd before the kernel driver finished loading. The device plugin could then advertise GPUs before the runtime could inject them.

The operator enforces order on each node in two ways. It places gating init containers inside each DaemonSet pod. It also runs a dedicated validator pod with four stages. Think of the init containers as a lock on each door. The validator is the final inspection before the building opens to tenants.

#### 3. Operator validator pod (nvidia-operator-validator and its 4 init containers)

Even when the driver, toolkit and device plugin report Running, you need proof that a real container can allocate a GPU and run a CUDA kernel. A CUDA kernel is a small function that runs in parallel on the GPU. Running one is the cheapest honest test that the whole chain works. The `nvidia-operator-validator` DaemonSet gives that proof. On every GPU node it runs four init containers in sequence. Only after all four exit with zero does its main container log `all validations are successful`.

```text
$ kubectl logs -f -n gpu-operator nvidia-operator-validator-2qvz6
Defaulted container "nvidia-operator-validator" out of: nvidia-operator-validator, driver-validation (init), toolkit-validation (init), cuda-validation (init), plugin-validation (init)
all validations are successful
```

Each row below is one step, in the order the steps run. Each later row relies on the earlier rows having passed.

| Validator container (in execution order) | What it runs | Healthy log evidence | Companion pod created |
|---|---|---|---|
| **1. `driver-validation (init)`** | Runs `chroot /run/nvidia/driver nvidia-smi` (or queries the host driver mount) to check that the kernel module and NVML respond. | Prints the full `NVIDIA-SMI` table. For example, `520.61.05` with `CUDA 11.8` on `Tesla V100-SXM3-32GB` with `2MiB / 32768MiB`, or `550.90.07` with `CUDA 12.4`. | None. It runs directly inside the init container. |
| **2. `toolkit-validation (init)`** | Runs `nvidia-smi` through the configured container runtime path, to prove that runtime library and device injection works. | Prints the `NVIDIA-SMI` banner from inside a toolkit-configured container. | None |
| **3. `cuda-validation (init)`** | Starts a short-lived workload pod (`nvidia-cuda-validator-<hash>`) that runs a real CUDA vector or matrix sample. | Logs `pod nvidia-cuda-validator-pxs9b have run successfully`. The check polls every 5 seconds, from Pending to Succeeded. | `pod/nvidia-cuda-validator-pxs9b`, which stays visible in `0/1 Completed` state. |
| **4. `plugin-validation (init)`** | Starts a short-lived workload pod (`nvidia-device-plugin-validator-<hash>`) that requests `nvidia.com/gpu: 1`, to check kubelet `Allocate()` end to end. | Logs `pod nvidia-device-plugin-validator-5crlc have run successfully`. | `pod/nvidia-device-plugin-validator-5crlc`, which stays visible in `0/1 Completed` state. |
| **5. `nvidia-operator-validator` (main)** | Starts only after all four init containers exit with `0`. | `all validations are successful` | Keeps the validator DaemonSet pod at `1/1 Running`. |

The first two rows check the host and the runtime without starting any new workload. The third and fourth rows do real work. They start a short-lived pod, ask it to use the GPU, and check that the pod finished. The `Allocate()` call in the fourth row is where kubelet asks the device plugin to hand over a specific GPU. A pass there means the scheduler's view and the node's view agree.

When you see companion pods in this namespace, you may wonder whether they are broken. Pods such as `pod/nvidia-cuda-validator-9x2kq`, `pod/nvidia-cuda-validator-pxs9b` and `pod/nvidia-device-plugin-validator-5crlc` show zero of one ready, with status Completed. They are one-shot jobs created by the third and fourth init containers. `0/1 Completed` is their healthy end state. A Completed pod has finished its work and will not run again. The `nvidia-operator-validator` pod stays running, because its main container keeps the validator state visible to the rest of the cluster.

#### Common mistakes (part 6.9, intermediate)

- Reading `ClusterPolicy` ready as proof that every node is healthy.
- Treating `0/1 Completed` validator pods as broken.
- Deleting operand pods to "reset" a node. That erases the ordering evidence.

#### Interview angles (part 6.9, intermediate)

- "Why do the operand pods start together, and how does the stack still stay in order?" Each pod has an init container that blocks until the layer below it is ready.
- "Which pod proves that a GPU can be allocated and used end to end?" The operator validator. Its plugin-validation step requests one GPU, and its cuda-validation step runs a real CUDA sample.

### How it fails

When a GPU node fails to schedule or run workloads, your first reflex might be to delete every pod in the GPU Operator namespace. It is an easy reflex in the middle of the night, when a node is down and the team wants it back. Do not do that. Deleting operands erases the init-container ordering evidence you need. It can also trigger disruptive module unloads on healthy nodes. Inspect the pod status and logs instead, so you can find the earliest broken gate in the chain.

The table lists the failures. Each one looks different on the surface, and each comes from a different boundary underneath. The rows give the symptom, the boundary that caused it, and the first remedy to try.

| # | Failure mode | Exact symptom and command evidence | Root cause boundary | Remediation |
|---|---|---|---|---|
| 1 | Unsupported host kernel version in the driver container (`6.5.0-1015-aws`) | `kubectl logs -n gpu-operator nvidia-driver-daemonset-7z4kd` prints `Detected Kernel version 6.5.0-1015-aws is not supported.` The toolkit and plugin pods stay in `Init:0/1`. | **Kernel-to-driver compatibility boundary.** The node kernel was upgraded ahead of the precompiled driver image matrix. | Pin the node pool's kernel version, or update `driver.version` in a 3-node canary pool to a driver branch qualified for that kernel. Promote cluster-wide only after that. |
| 2 | Secure Boot module signing rejection (`Key was rejected by service`) | The driver pod restarts again and again. `kubectl logs -n gpu-operator nvidia-driver-daemonset-4k7pl --previous` prints `modprobe: ERROR: could not insert 'nvidia': Key was rejected by service`. Host `journalctl -k` logs `module verification failed`. | **Secure Boot and MOK signing boundary.** Secure Boot is on, and the module is not signed by a key enrolled in the host's MOK database. | Enroll the driver signing public key in the host MOK database, or use the distribution's signed precompiled driver stream. Then restart the driver operand. |
| 3 | Driver pod Running, with a kernel and library mismatch (`Driver/library version mismatch`) | `nvidia-driver-daemonset-9mvxq` shows `1/1 Running` on `gpu-node-22`, but Allocatable has no `nvidia.com/gpu`. The plugin logs `Unable to load NVML: could not communicate with driver`. `kubectl exec ... -- nvidia-smi` prints `Failed to initialize NVML: Driver/library version mismatch`. | **Driver gate (DriverOK) boundary.** An old `nvidia.ko` stayed loaded in kernel memory. The unload was blocked by an open `/dev/nvidia*` handle. | Drain the node. Check `lsof /dev/nvidia*` on the host. Unload the stale modules, or reboot the node. Confirm that `kubectl exec ... -- nvidia-smi` exits with `0`. |
| 4 | Driver gate passes, but container `nvidia-smi` fails with `Unknown Error` | `nvidia-smi` works on the host and inside the driver pod. The pod gets an allocated GPU, but `kubectl exec -it cuda-validation-pod -- nvidia-smi` prints `Failed to initialize NVML: Unknown Error`. | **Runtime, toolkit and CDI boundary.** containerd did not bind-mount `/dev/nvidiactl` or the host driver libraries into the container. | Check the container toolkit daemonset logs, the containerd config (or `/cm/local/apps/containerd/var/etc/conf.d/nvidia-cri.toml`), and `/var/run/cdi/nvidia.yaml`. |
| 5 | Validator `cuda-validation` fails with `no kernel image is available for execution on the device` | `kubectl logs -n gpu-operator nvidia-cuda-validator-9x2kq` prints `CUDA error: no kernel image is available for execution on the device`. | **Compute capability and image architecture boundary.** The CUDA binary was built without code for the GPU architecture on the node. | Match the validator or workload image tag to the GPU's compute capability and driver version, using the release compatibility matrix. |
| 6 | Helm install times out, because the driver DaemonSet lacks a toleration for the GPU node taint | `helm upgrade --install ... --wait --timeout 15m` times out. `kubectl get events -n gpu-operator` shows `FailedScheduling ... 0/3 nodes are available: 3 node(s) had taint {nvidia.com/gpu: NoSchedule}, that the pod didn't tolerate.` | **Values and taint alignment boundary.** Custom taints were put on the GPU pool, but the operator Helm values have no matching toleration. | Add the matching `tolerations` stanza to `target-values.yaml`, then run `helm upgrade --install` again. Fix the values file first. Do not re-run blindly. |
| 7 | Node shows `1/1 Running` operand pods, but zero allocatable GPUs | Every operator pod in the namespace is Running. The node still advertises `Capacity: 8` and `Allocatable: 0`. | **Liveness is not readiness.** A running status only shows the container process is alive. It does not show that NVML works or that GPUs were registered. | Check the device plugin logs and the driver gate, not only pod status. Use the allocatable count as the final test. |
| 8 | ClusterPolicy reads `ready` while one device-plugin pod crash-loops | The top-level status is `ready`. The device plugin DaemonSet shows 25 desired and 24 ready, with one pod in CrashLoopBackOff. | **Summary status boundary.** The ClusterPolicy status summarizes reconciliation. It does not track each node's live health. | Alert on the per-DaemonSet ready counts, and on pods in CrashLoopBackOff, not only on the ClusterPolicy status. |
| 10 | Operator reconciles a driver that another owner also manages | After an OS patch, the driver version on a node differs from the one the operator reports. Some nodes mismatch after reboot. | **Ownership boundary.** The OS image pipeline and the operator both change the driver layer. | Pick one owner per layer, as the ownership table describes. Write the choice in the upgrade runbook. |

Each row names one boundary. When you see a symptom, match it to its layer before you change anything. Each remedy fits only its own layer, so a fix that works in one row can fail in another. Row 3 is a good example. Restarting the driver pod on that node looks like the obvious fix, but it does nothing while the stale module still holds the device open. The fix is to drain the node first, then clear the module. That is why the remedy column lists the steps in that order.

#### Common mistakes (part 6.9, failure table)

- Deleting operand pods during an incident.
- Reading a Running pod as proof of a working GPU.
- Setting `maxUnavailable` from habit, rather than from the headroom budget.
- Letting two teams own the same driver layer.

#### Interview angles (part 6.9, failure table)

- "The ClusterPolicy says ready, but a node has no GPUs. What do you check?" Look at the per-DaemonSet ready counts. Then check the device plugin logs, and the driver gate on that node.
- "How do you roll a driver change safely?" Canary first. Set `maxUnavailable` from the headroom budget. Pin the kernel and the driver branch together.

### Checkpoint questions (part 6.9)

<details>
<summary>**2. Why can ClusterPolicy status report ready while a GPU node cannot schedule GPU pods?**</summary>

The `ClusterPolicy` status `ready` reflects the controller's reconciliation of the desired Kubernetes objects. If you read only that field, you do not see live health on each worker. In the 25-node example, the device plugin DaemonSet shows 25 desired and 24 ready. The ClusterPolicy still reads ready, while `nvidia-device-plugin-daemonset-h9x2q` is stuck in a crash loop with six restarts over fourteen minutes.
</details>

<details>
<summary>**4. How do the container toolkit and device plugin DaemonSets enforce startup ordering on a node, if Kubernetes schedules all DaemonSet pods at about the same time?**</summary>

Each DaemonSet puts its main container behind a per-pod init container.
- The container toolkit pod runs `driver-validation` as an init container before it starts the toolkit container. That init container blocks until the host driver is loaded and healthy.
- The device plugin pod runs `toolkit-validation` as an init container before it starts the plugin container. That init container blocks until the container toolkit has configured the container runtime.
</details>

<details>
<summary>**5. What are the four init containers inside an nvidia-operator-validator pod, and what does each one check?**</summary>

1. **Driver validation:** `driver-validation` runs `chroot /run/nvidia/driver nvidia-smi` to check that the host kernel driver and NVML respond.
2. **Toolkit validation:** `toolkit-validation` runs `nvidia-smi` through the container toolkit path to check that runtime device and library injection works.
3. **CUDA validation:** `cuda-validation` starts the one-shot CUDA validator pod, which runs a real CUDA sample kernel.
4. **Plugin validation:** `plugin-validation` starts the one-shot device plugin validator pod, which requests one GPU to check kubelet device allocation. Only then does the main container log `all validations are successful`.
</details>

<details>
<summary>**15. Why can every GPU operator pod on gpu-node-22 show 1/1 Running while the node still advertises zero allocatable GPUs?**</summary>

A Running status only shows that the container process is alive, so relying on it alone hides the failure. On gpu-node-22, the driver pod stayed Running after a failed kernel module load. The device plugin pod then logged `Unable to load NVML: could not communicate with driver`, and it never registered GPUs with kubelet. The gpu-node-014 case had the same effect, where capacity of 8 dropped to 0 allocatable GPUs.
</details>

<details>
<summary>**16. What does the validator error `CUDA error: no kernel image is available for execution on the device` in nvidia-cuda-validator-9x2kq mean?**</summary>

It means a compute-capability or binary compatibility mismatch. The CUDA sample or workload binary was built for a GPU architecture that does not match the GPU hardware or driver on the node.
</details>

## 6.10 GPU Operator installation, configuration and upgrades

Picture a team that has just installed a GPU pool. Helm reports the release as deployed, so the team opens the pool to users, and the change ticket gets closed. That status means less than it sounds. It means the Kubernetes API accepted the rendered manifests, and the top-level Deployment objects reported ready within the timeout. It does not prove that the kernel module loaded on every worker. It does not show that the container runtime can inject device files into a fresh sandbox. A sandbox is the isolated environment that the runtime builds for each new container. It also does not show that kubelet registered the GPUs, or that the telemetry exporter sees the right devices.

Upgrades fail more quietly. Suppose a team bumps the chart version on a Friday, and one node comes back with Secure Boot enabled. The new driver cannot load there. A chart rollback does not unload the stuck kernel module. The node stays broken, while the release history says everything is fine. An upgrade changes the host kernel, the driver, the container runtime and the firmware together. It needs a canary node and a gate, not a version bump across the whole cluster. A canary is a small group of nodes that takes a change first, so a bad result stays small.

```text
Production upgrade and acceptance risk summary:
- Helm install wait scope: --timeout 15m (checks controller Deployment, not child DaemonSets)
- Coupled driver versions across upgrades: 535.129.03, 535.154.05, 550.90.07
- Coupled operator chart transitions: 24.6.0 -> 24.9.1 and v25.10.1 -> v26.3.0
- Fleet sizing model: 120 nodes * 8 GPUs/node = 960 GPUs across 4 hardware batches (30 nodes/batch)
- Canary and progressive wave schedule: 8 canary nodes (2/batch, ~7%) -> 12 nodes (10%) -> 24 nodes -> 76 nodes
- Maximum blast radius at Wave 2: 24 nodes * 8 GPUs = 192 GPUs out of 960 (20% of fleet capacity)
- Untouched serving capacity during Wave 1 and Wave 2: 90% to 80% of fleet
- Rollback trap: helm rollback gpu-operator 1 --namespace gpu-operator --wait --timeout 20m prints success while Allocatable stays 0
```

The summary previews the numbers and commands in the rest of this part. Read it as a list of traps. Each line names one way an upgrade can look finished while the GPUs are still unusable. This part is the playbook for qualifying, installing, accepting, upgrading and rolling back the GPU Operator across a multi-pool cluster. A multi-pool cluster has several groups of GPU nodes, often bought at different times, and each group may need its own settings. Decide before you install which team owns each part of the stack. The rest of the part depends on that answer.

### Basics before you start

In simple words, this part is about turning an operator install into a pool that you trust. A GPU pool is trusted only after it passes checks on real nodes.

Some terms come up often in this part.

- Helm. The package manager for Kubernetes. A chart is a package. A release is one installed copy of a chart. A revision is one version of that release.
- Helm values. The settings that you pass to a chart. A values file keeps those settings in one place.
- Helm rollback. A command that moves a release back to an earlier revision. It changes Kubernetes objects. It does not change the host.
- Pinned version. A chart or driver version that you name exactly, so an install never picks up a newer one by accident.
- GitOps. A way of running a cluster where a Git repository holds the desired state, and a tool such as ArgoCD or Flux keeps the cluster matching it.
- Drain. A command that moves pods off a node before maintenance. Cordon closes a node to new pods. Uncordon opens it again.
- PodDisruptionBudget. A rule that limits how many pods of one workload can be taken down at the same time during a voluntary action, such as a drain.
- Procurement batch. A group of servers bought together. They often share parts and firmware.
- BIOS and VBIOS. BIOS is the firmware of the server board. VBIOS is the firmware of the GPU card.
- Observation window. A period when the team watches logs and metrics before it decides that a change is safe.
- Xid. A numbered error that the NVIDIA driver writes to the kernel log when a GPU hits a fault.
- DCGM exporter. A service that serves GPU metrics on port 9400, for Prometheus to scrape.

A tiny example: a Helm release says deployed, and three of your four nodes show allocatable GPUs. The fourth node has zero. Helm was right about the release. It said nothing about the fourth node.

### How it fails

A failed install or upgrade often shows its symptom far from the real cause. You may see a Helm status, a pod error, or a missing allocatable count. None of them names the broken layer. The table maps each piece of command evidence to its failure boundary and its fix. Use it as a lookup. Check the evidence before you act. Each row starts with the exact output you should see.

Picture the on-call engineer who sees a green Helm status and a red pod at the same time. The temptation is to act on whichever looks more serious. The table asks you to do something different. Match the evidence to a boundary first, and only then decide what to change.

| # | Failure mode | Exact symptom and command evidence | Root cause boundary | Remediation |
|---|---|---|---|---|
| 1 | `helm install` reports `STATUS: deployed`, but the ClusterPolicy is `notReady` (Secure Boot on `gpu-node-04`) | `helm install ... --version 24.9.1` succeeds (`REVISION: 1`), but `kubectl get clusterpolicy` prints `notReady`. On `gpu-node-04`, `nvidia-driver-daemonset-7q2kd` is in CrashLoopBackOff (5 restarts). Its logs show `Key was rejected by service` and a missing `/run/nvidia/driver/usr/src/nvidia-535.129.03`. | **Per-node Secure Boot and MOK enrollment drift.** `gpu-node-04` lacks the MOK key needed to load `nvidia-535.129.03` under Secure Boot. The other 5 canary nodes have it. | Do not delete the Helm release. Cordon `gpu-node-04`, enroll the signing key in MOK, and let the driver DaemonSet reconcile. |
| 2 | Node has `nvidia.com/gpu.count=8` and `deploy.device-plugin=true`, but allocatable is empty | On `gpu-node-07`, the labels show `nvidia.com/gpu.present=true`, `nvidia.com/gpu.count=8` and `nvidia.com/gpu.deploy.device-plugin=true`. The jsonpath for allocatable returns nothing. | **Downstream device plugin and kubelet registration boundary.** Node selection and hardware discovery worked, so the fault is inside the device plugin or its kubelet gRPC registration. | Read the `nvidia-device-plugin` logs and `journalctl -u kubelet` on `gpu-node-07`. Do not edit node selectors. |
| 3 | Pod fails at container creation (`open /run/nvidia/driver/dev/nvidia0: no such file or directory`) | `kubectl describe pod gpu-validate-node07` prints `Failed to create containerd task ... OCI runtime create failed ... open /run/nvidia/driver/dev/nvidia0: no such file or directory`. | **Pod start and toolkit injection boundary.** The container never reached its entrypoint. The toolkit or CDI mount path expected the driver root at `/run/nvidia/driver`, but the driver is provisioned somewhere else. | Align `driver.enabled` and the toolkit driver-root settings with how the driver is really provisioned on `gpu-node-07`. |
| 4 | DCGM exporter is `1/1 Running`, but returns 0 GPU utilization series | The validation workload passes (`CUDA_VALIDATED`), and the exporter pod is `1/1 Running` on `gpu-node-07`. But `curl -s gpu-node-07:9400/metrics \| grep -c DCGM_FI_DEV_GPU_UTIL` prints `0`. | **Observability and DCGM socket boundary.** The exporter lost access to the driver or NVML socket after the driver container restarted. | Restart the exporter pod on `gpu-node-07`. Confirm non-zero `DCGM_FI_DEV_GPU_UTIL` series with the matching UUID before you accept the pool. |
| 5 | After an upgrade, the DaemonSet shows `8/8 Ready`, but one node reports `allocatable: 0` | After a driver bump on an 8-node batch, `kubectl get ds -n gpu-operator nvidia-device-plugin-daemonset` shows 8 of 8 ready. `gpu-node-12` reports allocatable 8, but `gpu-node-11` reports 0. | **Per-node registration difference after upgrade.** The aggregate DaemonSet readiness hid a stale socket or a failed driver reload on `gpu-node-11`. | Check allocatable on every node in the batch, cordon `gpu-node-11`, and read its driver and kubelet registration logs. |
| 6 | `helm rollback` succeeds (revision 1), but the canary node still shows allocatable 0 | After a failed upgrade from `24.6.0` to `24.9.1`, `helm rollback gpu-operator 1` prints `Rollback was a success`. Yet the allocatable jsonpath for `$CANARY_NODE` still prints `0`. | **Chart-versus-host rollback divergence (Recheck gate failure).** Helm moved the control-plane YAML back to `24.6.0`. The `24.9.1` kernel module, or the host runtime change, stayed active on `$CANARY_NODE`. | Keep `$CANARY_NODE` cordoned. Reboot it, or restore the archived host image. Uncordon only after allocatable is 8 and `GPU_UPGRADE_VALIDATED` passes. |
| 7 | Upgrade sends a whole pool to a new driver at once | Many nodes lose their allocatable GPUs at the same time after one ClusterPolicy change. | **Node scope and rollout boundary.** One global policy reached every pool, with no canary and no batch gate. | Split the policy by pool, start with a canary, and gate each wave. Check the blast radius before each step. |

Each row names one boundary. When you see a symptom, match it to its layer before you change anything. Notice that the same kind of symptom can come from different boundaries. Rows 2, 5 and 6 all involve the allocatable GPU count. Each points to a different boundary and a different fix. Match the boundary first, then choose the remediation.

A simple habit helps. Before you run any fix, write down the one line of evidence that made you pick the boundary. If you cannot name that line, you have not found the boundary yet. The next command will probably be a guess. In an incident, that written line becomes part of the escalation package. The allocatable count is a result, and the boundary is the cause. Fixing the result without finding the cause only hides the problem until the next upgrade.

#### Common mistakes (part 6.10, failure table)

- Choosing the more serious-looking red signal, instead of matching evidence to a boundary.
- Running `helm rollback` and uncordoning the node without a Recheck.
- Forcing a drain past a PodDisruptionBudget or an un-checkpointed job.

#### Interview angles (part 6.10, failure table)

- "Helm rolled back, but the node still has zero GPUs. What now?" Keep the node cordoned. Helm reverted only the Kubernetes objects. Recover the host state with a reboot or an image rollback, and then run the Recheck.
- "How do you know a canary is safe to widen?" Every canary node passes all seven criteria, no new Xid errors appear in the window, and the observation window has closed.

### Checkpoint questions (part 6.10)

Picture an engineer on call, with a GPU node that will not join the pool. Try each question yourself before you open it, then check your reasoning against the short answer.

<details>
<summary>**1. Why does `helm install` reporting STATUS: deployed not prove that the GPU Operator installation succeeded?**</summary>

A deployed status only means the API server accepted the release manifests, and the top-level Deployment objects became ready. It says nothing about whether the child DaemonSets reconciled across all worker nodes. In the 6-node canary install, Helm reported deployed while the ClusterPolicy was notReady, because the driver DaemonSet was in CrashLoopBackOff on `gpu-node-04`.
</details>

<details>
<summary>**3. On `gpu-node-04`, `nvidia-driver-daemonset-7q2kd` logs `modprobe: ERROR: could not insert 'nvidia': Key was rejected by service` and `mount: /run/nvidia/driver/usr/src/nvidia-535.129.03: No such file or directory`. What is the root cause?**</summary>

Node `gpu-node-04` has UEFI Secure Boot enabled. The key used to sign the `nvidia-535.129.03` kernel module is not enrolled in its Machine Owner Key database. The other 5 canary nodes succeeded, because their Secure Boot and MOK databases matched the driver image.
</details>

<details>
<summary>**6. On `gpu-node-07`, the labels show `nvidia.com/gpu.present=true`, `nvidia.com/gpu.count=8`, and `nvidia.com/gpu.deploy.device-plugin=true`, but `status.allocatable["nvidia.com/gpu"]` is empty. What have you ruled out, and where is the fault?**</summary>

You have ruled out NFD and GFD hardware detection, and the GPU Operator's node-selector targeting. Both agree that `gpu-node-07` has 8 GPUs and should run the device plugin. The fault is downstream, inside the device plugin's NVML start-up or its gRPC registration with kubelet.
</details>

<details>
<summary>**7. How do you tell a pod start failure from a CUDA initialization failure when a validation pod fails on `gpu-node-07`?**</summary>

- **Pod start failure:** Describing the pod shows an OCI runtime create failure, where `/run/nvidia/driver/dev/nvidia0` is missing. The container never reached its entrypoint. That points to a runtime or toolkit mount mismatch.
- **CUDA initialization failure:** The container starts and reaches Running, or it exits, and its application logs print a CUDA error from user space.
</details>

<details>
<summary>**15. Why can `helm rollback gpu-operator 1` print "Rollback was a success" while `kubectl get node "$CANARY_NODE"` still reports allocatable 0?**</summary>

`helm rollback` reverts only the Kubernetes control-plane resources back to revision 1. It does not unload a kernel module that revision 2 loaded, and it does not revert a host OS image change. Host state and control-plane state can therefore stay out of sync.
</details>

## 6.11 Scheduling GPUs: requests, Topology Manager, CPU and NUMA alignment

Picture two training pods on the same cluster that request the same number of GPUs. Both show Running, both report the same requests, and the dashboard looks the same for each. Then the training steps on one pod take almost three times as long as the steps on the other. Nothing in the manifests explains the gap. The default scheduler treats each GPU request as a simple integer subtraction from a node counter. That count is necessary, but for high-performance AI work it is rarely enough. The counter knows how many GPUs are free. It does not know which CPU socket or which network card sits closest to them.

On a multi-socket GPU server, CPU cores, host memory, PCIe switches, network cards and GPUs sit in separate hardware areas. A socket is one physical CPU package, with its own cores and memory channels. A PCIe switch is a small chip that fans out PCIe lanes to several devices. When the scheduler or kubelet ignores that internal wiring, two pods with identical requests can run at very different speeds.

Data-loading threads on one CPU socket can be forced to fetch training batches across the link to the other socket, so they can feed a GPU on that socket. The problem can be worse inside one worker pod. Two GPUs assigned to the pod might talk across a slow host PCIe bridge, instead of a fast NVLink fabric. Each hop adds delay, and a training step waits for the slowest hop it must make.

Strict single-socket enforcement brings a different risk. If you turn it on without adjusting pod CPU requests, kubelet can reject pods while healthy GPUs sit idle. Platform engineers and machine learning teams feel these mismatches as unpredictable step times, weak network throughput, and admission failures that make no sense. The admission failure is the hardest to explain, because the node looks free on the dashboard and still refuses the pod.

The summary below collects the hardware numbers behind these symptoms.

```text
Hardware locality and scheduling impact summary:
- Dual-socket 8-GPU server split (128 CPU cores):
  - NUMA node 0 (CPU 0, cores 0..63): GPUs 0..3 and NIC 0
  - NUMA node 1 (CPU 1, cores 64..127): GPUs 4..7 and NIC 1
- Host NUMA DRAM access latency (one benchmark in AI Systems Performance Engineering, chapter 3):
  - Local NUMA access: about 80 ns
  - Remote cross-socket UPI or xGMI access: about 139 ns (+59 ns, about 75 percent, or 73.75 percent exact)
  - Training throughput gain from removing cross-NUMA traffic and core migrations: 5 to 10 percent
- Memory and interconnect bandwidth cliff:
  - H100 HBM3 internal memory: 3,350 GB/s (more than 52 times faster than PCIe Gen5 x16)
  - Blackwell NVLink 5.0 (B200 and GB200): 1.8 TB/s (1,800 GB/s) per GPU across 18 links at 100 GB/s; GB200 NVL72 connects 72 GPUs at 130 TB/s
  - Hopper NVLink 4.0 (H100 and H200): 900 GB/s per GPU (NV12 or NV18 through NVSwitch 3.0); A100 NVLink 3.0 is 600 GB/s
  - PCIe Gen5 x16: 64 GB/s per direction; PCIe Gen4 x16: 32 GB/s per direction
  - Misaligned PHB peer link (CPU affinity 0-31 on NUMA 0 versus 32-63 on NUMA 1) against NV4 or NV12: 3 to 4 times slower collective step time
- Strict single-numa-node admission math (128 cores, 8 GPUs):
  - 8 Triton pods * 16 cores = 64 cores on NUMA 0 (pods 1 to 4), leaving 14 free cores on NUMA 1 after 2 OS daemon cores, so the next pod gets TopologyAffinityError
  - Right-sized to 12 cores per pod: 4 * 12 = 48 cores per socket (96 in total), which leaves 16 cores per socket (14 after OS daemons), so all 8 pods schedule
```

Two figures repeat through this part. One is the latency gap between local and remote NUMA memory. The other is the 14 free cores that block the last pod in the admission math. You will see both again in the Triton example.

This part covers four topics in order. It starts with the placement framework and the internal motherboard data paths that topology tools reveal. Next come the Kubernetes QoS classes, the kubelet CPU and topology policies, and the admission rules. Then come host and PyTorch tuning, the MIG limits, and the service-class catalog. A service-class catalog is the short list of workload tiers a platform team publishes, each with its own placement rules. Decide early whether you are looking at a scheduler problem or a node-local problem. The answer tells you which logs to read first.

### Basics before you start

In simple words, this part is about where a GPU pod runs inside a node, not only which node it runs on. A NUMA node is one area of CPU cores and memory that sits close together. A GPU attached to that area is fast to reach. The same GPU is slow to reach from the other area.

Some terms come up often in this part.

- NUMA (non-uniform memory access). A design where each CPU socket has its own memory. Reaching local memory is fast. Reaching memory on another socket is slower.
- NUMA node. One of those areas. A dual-socket server usually has two NUMA nodes.
- Socket. One physical CPU chip on the motherboard.
- PCIe lane and PCIe switch. PCIe lanes are the wires that carry data to a device. A switch fans those lanes out to several devices.
- NVLink and NVSwitch. NVIDIA's direct links between GPUs, and the switch chip that connects many GPUs with NVLink.
- QoS class. Kubernetes puts each pod into one of three classes, Guaranteed, Burstable or BestEffort. The class depends on the CPU and memory requests and limits.
- Request and limit. A request is what the scheduler reserves for a container. A limit is the most the container may use.
- kubelet CPU Manager. The part of kubelet that hands out CPU cores. The static policy gives some pods exclusive cores.
- Topology Manager. The part of kubelet that checks where CPUs, GPUs and NICs sit, and admits or rejects the pod.
- TopologyAffinityError. The admission error that kubelet returns when a pod cannot be aligned.
- MIG profile. A named slice size of a MIG GPU, such as `2g.45gb`. It sets how many SMs and how much memory the slice gets.
- SM (streaming multiprocessor). The main compute unit inside a GPU. Counting SMs tells you how much of a chip a slice gets.
- Gang scheduling. Starting all the pods of one job together, or none of them.
- Pinned (page-locked) memory. Host memory that the kernel does not move, so the GPU can copy from it directly.

A tiny example: a pod asks for 16 CPU cores and one GPU. If the 16 cores are on socket 0 and the GPU is on socket 1, every batch crosses the link between the sockets. The pod runs, and it runs slowly.

### 2. Intermediate: Kubernetes QoS classes, the static CPU Manager and the Topology Manager

Picture a pod that asks for 16 CPU cores, one GPU, and one RDMA network card. By default, Kubernetes is unaware of NUMA boundaries on a worker node. The default kubelet policies allocate those three resources independently. The pod can get CPU cores on socket 0, a GPU on socket 1, and a network interface on socket 0. That unaligned placement forces every batch transfer and every packet across the link between sockets. Each allocation was correct on its own. The combination is the problem.

To enforce hardware locality on a worker node, three kubelet mechanisms must work together. You configure the pod's Quality of Service class, enable the static CPU Manager policy, and choose a Topology Manager policy. Each answers a different question. QoS decides whether the pod can get exclusive CPUs at all. The CPU Manager decides which cores it gets. The Topology Manager decides whether the cores, the GPU and the NIC can sit on the same socket.

#### 2. The four kubelet Topology Manager policies

Before it admits a pod, kubelet relies on the Topology Manager. The Topology Manager is a kubelet part that asks hint providers where their resources sit. A hint provider is a kubelet component that reports NUMA placement for its resources. The CPU Manager, the Memory Manager and the Device Manager are hint providers. The Device Manager covers GPUs and SR-IOV network interfaces. The Topology Manager then applies one of four policies to decide whether to admit or reject the pod.

| `topologyManagerPolicy` | Kubelet admission behavior | Trade-off for AI infrastructure |
|---|---|---|
| **`none` (default)** | Allocates CPUs, memory, GPUs and NICs independently, with no NUMA coordination. | Most flexible packing. But it causes random cross-socket UPI and xGMI traffic (`SYS` paths) on multi-socket servers. |
| **`best-effort`** | Computes the preferred NUMA placement across all hint providers and tries to align them. It admits the pod anyway if alignment is impossible. | Risky for strict service-level targets. A pod can run at full speed on Monday, and 50 percent slower on Tuesday after a reschedule. |
| **`restricted`** | Computes the smallest number of NUMA nodes the hint providers need. It rejects the pod with `TopologyAffinityError` if the resources cannot fit that minimum. | Allows a spread across NUMA nodes when a pod truly needs more GPUs or CPUs than one socket has. It rejects poor splits. |
| **`single-numa-node`** | Requires every exclusive CPU, memory block, GPU and NIC to sit on one NUMA node. Otherwise it rejects the pod with `TopologyAffinityError`. | No cross-socket traffic for any admitted pod. The cost is strict per-socket capacity accounting. |

The four policies form a range. `none` packs resources most freely, but it ignores locality. `single-numa-node` gives the strictest locality and the strictest capacity accounting. The two in the middle sit between them. `best-effort` surprises teams, because it looks like an alignment policy and still admits misaligned pods. The diagram shows the same pod checked on two nodes under `single-numa-node`.

```mermaid
flowchart TD
    Pod["Incoming Guaranteed Pod (8 CPUs, 1 GPU, 1 NIC)"] --> EvalA["Node A: NUMA 0 has 8 CPUs, 1 GPU, 0 NICs; NUMA 1 has 0 CPUs, 0 GPUs, 1 NIC"]
    Pod --> EvalB["Node B: NUMA 0 has 8 CPUs, 1 GPU, 1 NIC Free"]
    EvalA -->|"single-numa-node"| Reject["Rejected: TopologyAffinityError (cannot align on 1 NUMA node)"]
    EvalB -->|"single-numa-node"| Admit["Admitted: Pod Running with 100% NUMA-0 Locality"]
```

On Node A, the GPU and the NIC sit on different NUMA nodes, so the pod is rejected. Node B has all three resources on NUMA 0, so the pod is admitted. The two nodes have the same total resources. The only difference is where those resources sit. Locality is a property of placement. The same hardware can admit or reject the same pod, depending on how its parts line up.

#### Common mistakes (part 6.11, intermediate)

- Dividing total cores by total GPUs and forgetting the reservations.
- Choosing `best-effort` for a strict-latency workload, because it sounds like alignment.
- Writing `15.5` CPUs in a pod that needed pinned cores.

#### Interview angles (part 6.11, intermediate)

- "Why does a pod get `TopologyAffinityError` when the node has idle GPUs?" The CPU cores on one socket ran out, and the policy will not split a pod across sockets. Check per-socket cores, not the total.
- "What is the difference between `restricted` and `single-numa-node`?" `restricted` allows a multi-NUMA spread when the minimum needs it. `single-numa-node` never allows a spread.

### How it fails

Scheduling blocks, admission rejections and silent locality losses look different on the surface. Match the symptom to its cause before you change anything. The table does that for the failures you meet on multi-socket GPU servers. Each row keeps the evidence and the boundary together, so you can see why the fix belongs to that boundary and not to another.

| # | Failure mode | Exact symptom and command evidence | Root cause boundary | Remediation |
|---|---|---|---|---|
| 1 | `TopologyAffinityError` on the 5th or 8th pod, with idle GPUs on the node | On a 128-core, 8-GPU dual-socket server (64 cores and 4 GPUs per NUMA node), with `topologyManagerPolicy: single-numa-node`, pods that request 1 GPU and 16 CPUs start 4 or 7 replicas. The next pod fails with `Status: TopologyAffinityError`, while GPUs sit idle. | **Per-socket CPU exhaustion under `single-numa-node`.** Pods 1 to 4 used all 64 cores on NUMA 0. OS daemons used 2 cores on NUMA 1, leaving 14 free cores (less than 16). | Set `systemReserved` and `kubeReserved` explicitly. Cut the pod CPU request and limit from 16 to 12 cores (4 times 12 = 48 cores per socket). That leaves 16 cores per socket, or 14 after OS daemons, so all 8 pods admit cleanly. |
| 2 | A pod runs 3 to 4 times slower on one node than on another, with the same GPU count | All pods are Running, but step time or NCCL bandwidth drops by 50 to 75 percent. `kubectl exec train-worker-2 -- nvidia-smi topo -m` shows `PHB` or `SYS` between GPU0 and GPU1, across cores 0-31 on NUMA 0 and cores 32-63 on NUMA 1, instead of `NV4` or `NV12`. | **Unaligned data path inside the node (`SYS` or `PHB`).** The default `topologyManagerPolicy: none` put GPUs on different sockets, or behind a different CPU root complex from the active 400G NIC. | Set `topologyManagerPolicy: single-numa-node` or `restricted`. Enable the SR-IOV RDMA device plugin, so NIC NUMA hints take part in admission. Place distributed training in a topology-validated service class. |
| 3 | Exclusive CPU pinning is ignored, even with `cpuManagerPolicy: static` | The pod sets `resources.limits.cpu: "16"`, but `cat /sys/fs/cgroup/cpuset.cpus` inside the container still lists all 0-127 host cores. Data-loader threads move across NUMA nodes. | **QoS and integer CPU rule violation.** Either the CPU request did not equal the limit, the memory request and limit differ, or a fractional value such as `15.5` was used. | Set requests equal to limits, for both CPU and memory, on every container. Use whole CPU values such as `cpu: "16"`, so the pod gets Guaranteed QoS. |
| 4 | A multi-slice MIG pod (`nvidia.com/mig-2g.45gb: "2"`) stays Pending, while the cluster has 2 or more free slices | The cluster has 4 free `nvidia.com/mig-2g.45gb` slices, one on each of 4 nodes. A pod that requests `"2"` (about 76 SMs) stays Pending with `Insufficient nvidia.com/mig-2g.45gb`. | **Single-node pod boundary.** A pod cannot span nodes, so both requested slices must be free on the same node. | Partition the MIG nodes so that several `2g.45gb` instances (3 per B200 GPU) sit on the same node. Or request one larger slice, such as `4g.90gb`. |
| 5 | Partial-start deadlock in a multi-pod distributed training job | A 4-worker PyTorch job has 3 pods holding 24 GPUs. The 4th pod stays Pending: `0/12 nodes are available: 4 Insufficient nvidia.com/gpu, 6 untolerated taint, 2 affinity mismatch`. The 24 allocated GPUs sit at 0 percent compute, waiting for rank 3 to join `dist.init_process_group`. | **Missing gang or coordinated admission.** The default scheduler binds pods one at a time. It does not check that the whole worker group fits at once. | Admit multi-pod training jobs through a gang-aware queue or scheduler, such as KAI Scheduler, Kueue or Volcano. Then no GPUs are reserved until all 4 workers can start together. |
| 6 | Pod is Burstable, so it is excluded from pinning | The lab shows a pod with a CPU request of 8 and a limit of 16 as Burstable. Its threads float, and it never receives exclusive cores. | **QoS class boundary.** Requests and limits differ, so the pod is not Guaranteed. | Make the CPU request equal the limit, and do the same for memory. |
| 10 | Strict topology rules are applied to every pool, and GPUs stay idle | Several interactive pods wait, while free GPUs sit on nodes that the strict rules exclude. | **Fragmentation boundary.** Every hard locality rule shrinks the set of usable sockets. Free GPUs split into pieces too small for the next pod. | Limit strict rules to online inference and distributed training. Move interactive and batch work to flexible pools, as the service-class catalog describes. |

Each row starts from a symptom you can see, then names the cause and the fix. If you see `TopologyAffinityError` while GPUs sit idle, start with row 1. If a training job is slow while its pods look healthy, start with row 2. Rows 3, 4 and 6 are about the exact form of a request, so they are easy to miss in review. Row 5 wastes the most GPU time, because the allocated GPUs are paid for and doing nothing.

Notice a pattern across the rows. Each failure looks like a scheduling problem in the first minute. Most of them turn out to be node-local problems or request-format problems. That is why the first question in this part, which door the pod stopped at, is the question to ask again here.

#### Common mistakes (part 6.11, failure table)

- Changing the workload before reading which door the pod stopped at.
- Accepting a slow training job without reading the peer topology inside the container.
- Asking for a 2-slice MIG pod when the free slices are on different nodes.

#### Interview angles (part 6.11, failure table)

- "Your 5th GPU pod fails with TopologyAffinityError, and GPUs are idle. What do you check?" Per-socket CPU free counts, the kubelet reservations, and the pod's CPU request. Fix the request before you add hardware.
- "A training job is 3 times slower on one node. What is your first command?" `nvidia-smi topo -m` inside the slow pod, to check whether the two GPUs connect through `PHB` or `SYS`.

### Checkpoint questions (part 6.11)

<details>
<summary>**1. What are the four ordered placement questions that the scheduling chapter defines for every GPU workload class?**</summary>

- Capacity asks how many GPU units each pod needs, and which extended resource name it uses.
- Eligibility asks which validated node pool or service class may run the workload.
- Locality asks whether the workload is sensitive to CPU, NUMA, NIC, storage, or GPU-peer topology.
- Coordination asks whether multiple pods must start at the same time, through gang admission or a queue.
</details>

<details>
<summary>**2. In the two-door model, what is the operational difference between a failure at FilterOK=No and a failure at AllocOK=No?**</summary>

A FilterOK=No failure happens inside the central scheduler, before the pod is bound to any node. The pod stays Pending, and a FailedScheduling event lists the rule that rejected each node. An AllocOK=No failure happens later, on the worker node, inside kubelet. The scheduler has already bound the pod by then. It shows up as `TopologyAffinityError` or a container creation error, when Topology Manager admission or device plugin allocation fails.
</details>

<details>
<summary>**6. Why is a PIX path between GPU 0 and NIC 0 much better than a NODE or SYS path for multi-node training?**</summary>

A PIX path puts GPU 0 and NIC 0 behind one shared PCIe switch chip. GPUDirect RDMA traffic can then flow directly between GPU memory and the network card, without touching the CPU root complex. On a NODE or SYS path, every byte crosses the CPU root complex, and possibly the link between sockets. That can cut network throughput by up to 50 percent.
</details>

<details>
<summary>**8. What is the difference between the four kubelet Topology Manager policies: none, best-effort, restricted, and single-numa-node?**</summary>

- `none` does no NUMA alignment across resources.
- `best-effort` tries NUMA alignment using the hints from the hint providers, but still admits the pod if alignment fails. That leads to unpredictable cross-NUMA slowdowns.
- `restricted` rejects the pod with `TopologyAffinityError` when available resources cannot match the smallest number of NUMA nodes the request needs.
- `single-numa-node` requires all requested CPUs, memory, GPUs and NICs to come from one NUMA node. Otherwise it rejects the pod with `TopologyAffinityError`.
</details>

<details>
<summary>**9. On a 128-core, 8-GPU dual-socket server (64 cores and 4 GPUs per NUMA node) running single-numa-node, why do 16-core, 1-GPU Triton pods fail with TopologyAffinityError before all 8 GPUs are used, and how do you fix it?**</summary>

The first four pods consume all 64 cores and 4 GPUs on socket 0, leaving zero cores there. On socket 1, OS and system daemons take a couple of CPU cores. That leaves only 14 free cores when the last 16-core pod is checked. Because 14 is less than 16, `single-numa-node` will not pull cores across sockets, so it rejects the pod with `TopologyAffinityError`. If you cut each pod to 12 CPU cores, it uses 48 cores per socket. That leaves 16 cores per socket for the OS, and all 8 pods can run.
</details>

<details>
<summary>**19. In `kubectl describe pod train-worker-2`, the event says `0/12 nodes are available: 4 Insufficient nvidia.com/gpu, 6 node(s) had untolerated taint pool=inference-only, 2 node(s didn't match Pod's node affinity/selector`. How do you read those three numbers?**</summary>

- `4 Insufficient nvidia.com/gpu` means four nodes in the training pool are full, because of a capacity shortage.
- `6 untolerated taint` means six nodes belong to the protected online-inference pool. They correctly repelled this training pod, as designed.
- `2 node affinity mismatch` means two nodes failed the pod's label selector. The cause is either a missing label on those nodes, or a selector on the pod that is too narrow.
</details>

## Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means, and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, collect evidence, fix the smallest thing you can, and then check that the symptom is gone.

Commands marked `(not verified here)` are standard command-line tools or flags that the source material did not run on a GPU host. Check their flags against your version before you run them.

#### Case 1: GPU pod Pending with `0/N nodes are available`

Situation: a training pod requesting one `nvidia.com/gpu` has been Pending for 20 minutes. The team asks you to add nodes to the pool. The event says `0/12 nodes are available`, and it lists several reasons.

What you check first:

1. `kubectl describe pod train-worker-2` and read the FailedScheduling event, clause by clause.
2. `kubectl describe node gpu-node-07` (not verified here) and read the Allocated resources table, to see how many `nvidia.com/gpu` units are already requested.
3. `kubectl describe node gpu-node-07 | grep -i taint` (not verified here) to list the taints on a node in the pool.
4. `kubectl get nodes --show-labels | grep gpu.platform.example` (not verified here) to see which nodes carry the service-class label that the pod asks for.
5. The pod's `tolerations`, `nodeSelector` and `resources.limits` in `kubectl get pod train-worker-2 -o yaml` (not verified here).

What the output tells you: a clause such as `4 Insufficient nvidia.com/gpu` means those nodes are full. A clause such as `6 node(s) had untolerated taint` means those nodes belong to a protected pool, and they repelled this pod as designed. A clause such as `2 node(s didn't match Pod's node affinity/selector` means the labels or selector do not match. If the clauses add up to the node count, you have the full picture. If the GPU clause is the only one and the free count is zero, the pool is simply full.

The fix: for a capacity clause, wait for capacity, lower the request, or move the job to a pool with room, instead of adding nodes first. For a taint clause, either the pod belongs in that pool and needs its toleration, or it belongs elsewhere. Do not add a toleration just to get past the taint, because a toleration does not attract the pod to a GPU node. For a selector clause, fix the label on the nodes through the platform controller, or fix the selector in the pod. Do not hand-edit a discovery label. Re-check the event after the change.

#### Case 2: device plugin pod is in CrashLoopBackOff

Situation: the `nvidia-device-plugin-daemonset` pod on `gpu-node-11` restarts again and again. The node shows capacity 8, but no allocatable line. A colleague wants to delete the plugin pod, so that it starts again.

What you check first:

1. `kubectl get pods -n gpu-operator -o wide | grep device-plugin` to find the pod on that node, and check its restart count.
2. `kubectl logs -n gpu-operator <device-plugin-pod> --previous` to read the reason for the last crash.
3. On the node, `lspci | grep -i nvidia` to confirm the card is on the PCIe bus.
4. On the node, `lsmod | grep '^nvidia'` and `ls -l /dev/nvidia*` to confirm the kernel modules and device files.
5. On the node, `nvidia-smi -L` to confirm that the host driver lists every GPU.
6. On the node, `journalctl -k | grep -i -E 'RmInitAdapter|NVRM|Xid'` (not verified here) to read the kernel log.

What the output tells you: if `lspci` shows the card but `nvidia-smi` fails, and the kernel log shows `RmInitAdapter failed`, the fault is in the host driver and hardware. The plugin is reporting a symptom. If the log says `could not load NVML library` or `Driver Not Loaded`, the host driver is not running. If host `nvidia-smi` works and the plugin still crashes, read the plugin's own logs and check its DaemonSet settings. Only then look at kubelet registration.

The fix: for a host-driver fault, cordon `gpu-node-11`, save the node and event evidence first, and then run the approved host recovery, such as a GPU reset, a reboot, or a hardware repair request. Do not delete the plugin pod first, because it only restarts into the same host fault. After the host is clean, confirm `nvidia-smi -L` on the host, and confirm that allocatable shows 8. Then uncordon the node.

#### Case 3: GPU operator validator stuck, because the driver container fails

Situation: a new GPU pool was added. The `nvidia-operator-validator` pod on one node shows `Init:0/4` for 30 minutes. The Helm release says deployed.

What you check first:

1. `kubectl get clusterpolicy cluster-policy -o jsonpath='{.status.state}{"\n"}'` to read the top-level state.
2. `kubectl get pods -n gpu-operator -o wide | grep <node>` to see every operator pod on that node, and their restart counts.
3. `kubectl logs -n gpu-operator <driver-daemonset-pod> --previous` to read why the last driver run ended.
4. `kubectl logs -n gpu-operator <validator-pod> -c driver-validation` to see whether the first init container reports the driver as healthy.
5. On the node, `journalctl -k | grep -i -E 'module|Key'` (not verified here) to read module signing messages.
6. In the host firmware settings, confirm whether UEFI Secure Boot is on (the exact steps depend on the vendor, so check the hardware manual).

What the output tells you: `Init:0/4` means no init container has finished. The validator is waiting on the driver gate, so the driver is the first thing to look at. A message such as `Key was rejected by service` means Secure Boot is on, and the signing key is not enrolled. A message such as `Detected Kernel version ... is not supported` means the node kernel is outside the driver's supported list. If the validator moves to `Init:1/4`, the driver gate has passed, and the problem has moved to the toolkit.

The fix: for Secure Boot, enroll the driver signing key on that node, or use a signed driver stream, and then let the driver DaemonSet reconcile. For an unsupported kernel, pin the node pool's kernel, or move the pool to a driver branch that supports it. Test on a canary first. Do not delete the operator pods, and do not uninstall the release, because that erases the evidence the next person needs.

#### Case 4: the pod gets no `/dev/nvidia*` device files

Situation: a pod shows Running with one GPU allocated. PyTorch fails at start with `CUDA_ERROR_NO_DEVICE`. Inside the container, `nvidia-smi` is not found, and `/dev/nvidia*` is missing.

What you check first:

1. `kubectl exec <pod> -- ls -l /dev/nvidia*` to check the device files the container can see.
2. `kubectl exec <pod> -- nvidia-smi -L` to check whether the user-space tool runs and lists the GPU UUID.
3. On the node, `sudo crictl inspect $(sudo crictl ps -q --name <container-name>) | grep -A4 '"devices"'` to read what the runtime was told to attach.
4. `kubectl get pod <pod> -o jsonpath='{.spec.runtimeClassName}{"\n"}'` (not verified here) to check whether the pod names a RuntimeClass, and which handler that uses.
5. On the node, `ls -l /var/run/cdi/nvidia.yaml` and the containerd config file, to confirm that the CDI file and the nvidia handler exist.
6. `kubectl describe pod <pod>` and read the Events section for OCI hook or sandbox errors.

What the output tells you: an empty devices list in `crictl inspect` means injection did not run. The toolkit or CDI configuration is wrong. An event with `no such device` for `nvidia0` means the plugin gave out a device file that is missing on the host. A `Failed to initialize NVML: Unknown Error` inside the container, with the devices present, points to the library bind mounts. A sandbox error that names a handler points to a missing nvidia handler in the containerd config.

The fix: point the toolkit at the active containerd config and socket paths, and let the operator reconcile. Regenerate the CDI file with `sudo nvidia-ctk cdi generate --output=/var/run/cdi/nvidia.yaml` on the node, and restart containerd. Then test with a fresh pod, because a running pod keeps the devices it started with. Do not rebuild the application image for this symptom.

#### Case 5: a MIG profile is not applied

Situation: a pod that requests `nvidia.com/mig-1g.5gb: 1` stays Pending on a pool that was reconfigured for MIG last night. The node label `nvidia.com/mig.capable=true` looks right. A neighbor node with the same hardware runs the same pods without trouble.

What you check first:

1. `kubectl describe pod <pod>` and read the FailedScheduling event, for `Insufficient nvidia.com/mig-1g.5gb`.
2. `kubectl get node <node> --show-labels | tr ',' '\n' | grep 'nvidia.com/mig'` and do the same on the neighbor node, to compare the labels.
3. `kubectl describe node <node> | grep -A8 Allocatable` (not verified here) to see which extended resources the node actually advertises.
4. On the node, `nvidia-smi -i 0 -q | grep -A3 'MIG Mode'` (not verified here) to read whether MIG mode is on.
5. On the node, `nvidia-smi mig -lgi` (not verified here) to list the GPU instances that exist.
6. `kubectl logs -n gpu-operator <mig-manager-pod> -c <mig-manager-container>` (not verified here) on that node, to see whether the MIG manager finished applying the layout.

What the output tells you: `mig.capable=true` only means the silicon supports MIG. It does not mean slices exist. If MIG mode shows enabled, but `nvidia-smi mig -lgi` lists no instances, the layout was never created. If the node advertises `nvidia.com/mig.strategy=single`, but the pod asks for a mixed profile name, the selector and the strategy do not match. If the neighbor's labels include a strategy that this node lacks, the MIG manager did not finish on this node.

The fix: re-run the MIG layout for the node, using the platform's MIG manager process, not a hand edit. Then wait for GFD and the device plugin to publish the new labels and resources. Check that `nvidia.com/mig-1g.5gb.count` and the allocatable line match the peer node. Align the pod request with the strategy that the node advertises. Do not edit `nvidia.com/mig.strategy` by hand, because the next discovery run overwrites it.

#### Case 6: the topology manager rejects a pod with `TopologyAffinityError`

Situation: a Guaranteed pod that requests 16 CPU cores and 1 GPU shows `Status: TopologyAffinityError`. It is the fifth pod on a dual-socket server that has 8 GPUs. Four GPUs on the server are free, but the pod does not start.

What you check first:

1. `kubectl describe pod <pod>` and read the Status and the Events.
2. `kubectl get pod <pod> -o jsonpath='{.status.qosClass}{"\n"}'` (not verified here) to confirm the QoS class. A Burstable pod is not pinned at all.
3. `kubectl describe node <node>` and read the Allocated resources table, for CPU and for `nvidia.com/gpu`.
4. On the node, `cat /var/lib/kubelet/config.yaml` (not verified here) to read the CPU manager and topology manager policies, and the reserved CPU values.
5. On the node, `nvidia-smi topo -m` to see which NUMA node each GPU and NIC sits on.
6. Count the free cores on each socket. Work out whether the free cores on the socket with a free GPU are fewer than the pod's request.

What the output tells you: if the free cores on the GPU's socket are fewer than 16, the pod cannot fit on one socket. The GPUs are not the limit. If the QoS class is Burstable, the pod is not eligible for pinning, so the policy has nothing to align. If the GPU and the NIC sit on different NUMA nodes under `single-numa-node`, the pod is rejected for that reason, even with cores free.

The fix: write the CPU request and limit as the same whole number, and reserve OS cores in `systemReserved` and `kubeReserved`. Right-size the pod to fit the socket. In the example, 12 cores per pod lets all 8 pods run. Do not change the policy to `best-effort` to make the error go away for a strict workload, because that admits misaligned pods silently. Re-check the pod's status and the node's allocated resources after the change.
