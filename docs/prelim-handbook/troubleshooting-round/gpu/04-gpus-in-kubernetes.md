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

#### The kernel-mode driver and character devices

The kernel-mode driver is a set of loadable kernel modules. The modules are built for the exact kernel that is running on the host. They talk to the GPU directly over the PCIe bus. PCIe is the internal bus that connects the GPU card to the motherboard. The modules manage startup, memory tables, interrupts and DMA mappings. DMA, or direct memory access, lets the card move data to and from memory without the CPU copying each byte.

If any required kernel module or device node is missing, calls to `cuInit(0)` or `cudaMalloc()` fail at once. Those two calls are the first things CUDA does, so a missing module blocks the whole program before any real work starts.

The table below lists the modules and what each one does. `nvidia.ko` is the core module. It carries the hardware startup and power work. The other modules add memory sharing, display support and direct network transfers on top of that core.

| Kernel module (lsmod name) | Typical lsmod size (bytes) | Operational responsibility |
|---|---|---|
| `nvidia.ko` (nvidia) | 56897536 (56655872 in one lab) | Core kernel driver for hardware startup, GPU context state, power management, interrupt handling, and memory allocation. |
| `nvidia-uvm.ko` (nvidia_uvm) | 1441792 to 1622016 | Unified Virtual Memory module. It manages shared CPU and GPU virtual address spaces, GPU page faults, and page moves on demand through `/dev/nvidia-uvm`. |
| `nvidia-modeset.ko` (nvidia_modeset) and nvidia_drm | 1249280 to 1314816 (69632 for nvidia_drm) | Display mode-setting and Direct Rendering Manager modules. They load with the core module even on headless servers. |
| `nvidia-peermem.ko` | Varies by kernel | Enables GPUDirect RDMA. It lets InfiniBand or RoCE network cards write straight into GPU memory over PCIe, without a copy in host RAM. |

When these modules start on the host, they create device files under `/dev`. User programs open those files and send device-specific commands with `ioctl()`. An `ioctl()` call is the standard Linux way for a program to send a special command to a driver. Each device file has a major number and a minor number. The major number tells the kernel which driver owns the device. The minor number tells that driver which device is meant.

| Device file | Device type | Major number | Minor number | What it is for |
|---|---|---|---|---|
| `/dev/nvidia0` to `/dev/nvidia7` | Character (c) | 195 | 0 to 7 | One device file per physical GPU, with index 0 to 7. |
| `/dev/nvidiactl` | Character (c) | 195 | 255 | Global control device. Programs use it to list GPUs and manage driver-wide state. |
| `/dev/nvidia-uvm` | Character (c) | 238 (dynamic) | 0 | Unified Virtual Memory device. CUDA needs it for every context. |
| `/dev/nvidia-uvm-tools` | Character (c) | 238 (dynamic) | 1 | Profiling and diagnostic companion for Unified Virtual Memory. |
| `/dev/nvidia-caps/*` | Character (c) | Dynamic | Dynamic | Capability device files that enforce access to MIG partitions. |

Read the table as a map from names to jobs. `/dev/nvidia0` is the handle for one GPU. `/dev/nvidiactl` is the control handle that a library uses to ask about the whole driver. `/dev/nvidia-uvm` is the memory handle that CUDA needs. If a container has the first two but not the third, CUDA fails at startup, even though the GPU is visible.

#### The user-mode driver and the CUDA runtime

Two separate sets of shared libraries sit above the device-file boundary. Mixing them up leads to version mismatch errors. Those errors can break container startup across a whole fleet. The mix-up is easy, because both are called "CUDA" in everyday talk, and both show up in the same error messages.

The user-mode driver includes `libcuda.so.1` and `libnvidia-ml.so.1`. Both ship with the host NVIDIA driver package. The library implements the low-level CUDA driver API. It talks to the kernel module through a private interface that must match the exact kernel module version. That interface is called an ABI, or application binary interface. It is the low-level contract that two pieces of compiled code agree on. Because the ABI must match the kernel module, the host owns this library. The host mounts it into each container at start. The container does not carry its own copy.

The CUDA runtime and toolkit libraries, such as `libcudart.so`, `libcublas.so` and `libnccl.so`, ship inside the application image. PyTorch links against the CUDA runtime. The runtime turns high-level calls into driver API calls, and the host-mounted user-mode driver handles those calls.

Keeping the kernel module and the user-mode driver on the host has a benefit. You can patch a driver defect across a 500-node fleet once, without rebuilding hundreds of tenant images. Teams can update the host driver on its own schedule, and the application images stay the same.

The example below shows what a version mismatch looks like.

```text
Version-locked kernel vs user-mode ABI mismatch example:
- Host kernel module (nvidia.ko) version: 525.105.17 (or 535.154.05 on an upgraded fleet)
- Mismatched user-mode client (libcuda.so.1) version: 535.104.05
- Exact kernel log error:
  NVRM: API mismatch: the client has the version 535.104.05, but this kernel module has the version 525.105.17
```

The last line is the message to look for. It names both versions, so the gap is visible at a glance. When you see this line in `dmesg`, the fix is on the host. The container image does not need a rebuild.

#### CUDA forward compatibility

Here is a common bottleneck. A research team wants a container built on a newer CUDA toolkit, such as CUDA 12.2. The production fleet kernel driver is pinned to an older branch, such as driver 525.105.17 from CUDA 12.0. Unloading the kernel module on 500 production nodes would mean draining every GPU pod or rebooting the hosts. Neither choice is cheap, so the team needs another way for the new image to run on the old driver.

NVIDIA solves this across supported version boundaries with CUDA forward compatibility. A forward-compatible image packages a newer user-mode driver bundle in `/usr/local/cuda/compat/`. That bundle includes a newer `libcuda.so` library, the NVVM compiler library, and the PTX JIT compiler library. PTX is NVIDIA's portable intermediate code. A JIT, or just-in-time, compiler turns it into machine code for the GPU when the program runs.

The trick works through the dynamic linker. The dynamic linker is the part of Linux that loads shared libraries when a program starts. When the container entrypoint puts `/usr/local/cuda/compat` at the front of `LD_LIBRARY_PATH`, the linker finds the newer compat library before the older host-mounted one. `LD_LIBRARY_PATH` is the environment variable that lists folders the linker searches first. The newer library translates CUDA 12.2 runtime calls into the older 525 kernel driver interface. If the version gap is too wide for the supported matrix, the user-mode driver returns an initialization error, and the workload exits. A clean exit is better than a silent wrong answer, because it tells you the gap is too wide.

```bash
# Inside container entrypoint to activate CUDA forward compatibility (untested here)
export LD_LIBRARY_PATH=/usr/local/cuda/compat:$LD_LIBRARY_PATH
```

Before you blame the application image, check the host kernel driver, the device files, and the driver versions. Forward compatibility is a bridge across a version gap. It is not a repair for a missing kernel module. A container that uses the compat path on a host with no loaded driver still fails.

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

#### The four generations of NVIDIA container integration

The mechanism that places GPU device files and host driver libraries inside a container went through four generations. Old settings often stay in a cluster long after the tool that needed them is gone. When you read a node, you may see parts of more than one generation.

1. Generation 1, `nvidia-docker`, was a standalone command-line wrapper around the Docker daemon. It read the host driver and passed `--device=/dev/nvidia0` and volume-mount flags on the command line. Every run needed the right flags. It also did not work with Kubernetes runtimes. The Container Runtime Interface, or CRI, is the API that kubelet uses to talk to containerd or CRI-O.
2. Generation 2, `nvidia-docker2`, replaced the Docker runtime with a custom one. It removed the need for wrapper flags. It still depended on Docker, which Kubernetes stopped using as its runtime.
3. Generation 3, the NVIDIA Container Toolkit with OCI pre-start hooks, arrived when Kubernetes moved to containerd and CRI-O and removed dockershim. The NVIDIA runtime became a thin wrapper around runc. An OCI hook is a program that the runtime runs at a fixed point in the container start. When a container starts with `NVIDIA_VISIBLE_DEVICES` set, a pre-start hook calls `nvidia-container-cli`. That hook bind-mounts the device files and host driver libraries into the container. A bind mount makes a host file or folder appear at a path inside the container, without copying it.
4. Generation 4, CDI (the Container Device Interface), is the modern standard from the Cloud Native Computing Foundation (CNCF), which hosts Kubernetes. It replaces custom hook wrappers with a declarative file at `/var/run/cdi/nvidia.yaml` or `/etc/cdi/nvidia.yaml`. When containerd has `enable_cdi = true` and receives a request for a qualified device name such as `nvidia.com/gpu=0`, it reads the CDI file directly. It then attaches the device nodes and read-only library mounts. A declarative file is easier to review than a hook, because you can read exactly what will be mounted before any container starts.

The sequence diagram below traces one GPU pod from scheduling to a running process. Each numbered arrow is one handoff between components. The last step proves that the path worked.

```mermaid
sequenceDiagram
    participant S as Kube-Scheduler
    participant K as Node Kubelet
    participant DP as NVIDIA Device Plugin
    participant CRI as CRI Runtime (containerd)
    participant NCT as NVIDIA Container Toolkit / CDI
    participant C as Container Process

    S->>K: 1. Bind Pod to node (Pod.spec.nodeName set)
    K->>DP: 2. gRPC Allocate(deviceIDs: ["GPU-3a1e9f2b-..."])
    DP-->>K: 3. AllocateResponse (CDI device nvidia.com/gpu=0 or NVIDIA_VISIBLE_DEVICES)
    K->>CRI: 4. CreateContainer (RuntimeClass: nvidia, CDI annotations)
    CRI->>NCT: 5. Resolve CDI spec (/var/run/cdi/nvidia.yaml) or OCI pre-start hook
    NCT-->>CRI: 6. Apply containerEdits (/dev/nvidia0, /dev/nvidiactl, /dev/nvidia-uvm, libcuda.so.1)
    CRI->>C: 7. Start container process inside isolated PID & mount namespaces
    Note over C: Proof requires running nvidia-smi inside the container
    C-->>CRI: 8. kubectl exec nvidia-smi -L succeeds (UUID matches step 2)
```

The last step is the proof. `kubectl exec` must print the same UUID that the device plugin handed out in step 2. If the UUIDs differ, the container is looking at a different card than the one the scheduler reserved. That is a serious fault, and a simple "it runs" check would miss it.

#### Inside a generated CDI specification

On a GPU worker node, `nvidia-ctk` inspects the loaded driver and the hardware. It then writes the CDI specification. The command below writes the file. It needs root, because the file goes into a system folder.

```bash
# Generate CDI specification on a GPU worker node (untested here)
sudo nvidia-ctk cdi generate --output=/var/run/cdi/nvidia.yaml
```

When you open `/var/run/cdi/nvidia.yaml`, you see the exact container edits for a request such as `nvidia.com/gpu=0`. Each host binary and shared library is bind-mounted with the options `[ro, nosuid, nodev, bind]`. Those options mean read-only, no setuid programs, no device files, and a plain bind. A compromised container process cannot overwrite `/usr/bin/nvidia-smi` or the user-mode driver on the host, and that is the point of those options.

```yaml
# /var/run/cdi/nvidia.yaml (illustrative, abbreviated)
cdiVersion: 0.5.0
kind: nvidia.com/gpu
devices:
  - name: "0"
    containerEdits:
      deviceNodes:
        - path: /dev/nvidia0
          type: c
          major: 195
          minor: 0
        - path: /dev/nvidiactl
          type: c
          major: 195
          minor: 255
        - path: /dev/nvidia-uvm
          type: c
          major: 238
          minor: 0
      mounts:
        - hostPath: /usr/lib/x86_64-linux-gnu/libcuda.so.1
          containerPath: /usr/lib/x86_64-linux-gnu/libcuda.so.1
          options: [ro, nosuid, nodev, bind]
        - hostPath: /usr/bin/nvidia-smi
          containerPath: /usr/bin/nvidia-smi
          options: [ro, nosuid, nodev, bind]
  - name: "all"
    # Aggregates all discovered GPU indices and common driver mounts
```

Read the file from top to bottom. The `deviceNodes` block says which device files to create inside the container. The `mounts` block says which host files to bind in. The file is a plan, and the runtime carries it out when a container asks for that device.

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

#### Extended resource rules in pod manifests

`nvidia.com/gpu` is an extended resource. The Kubernetes API server applies three strict rules to every pod manifest. Admission is the step where the API server checks a new object before it is stored. A pod that breaks one of these rules is rejected before the scheduler sees it.

1. Quantities must be whole numbers. You cannot ask for 0.5 GPUs. Sharing a GPU between pods is a plugin setting. You configure the plugin to advertise MIG resources, such as `nvidia.com/mig-1g.5gb: 1`, or time-sliced replicas. For example, `replicas: 10` on an 8-GPU node advertises 80 virtual units to kubelet. Take one 24 GB NVIDIA L4 GPU on a `g6.2xlarge` instance. One 1.8 GB Llama-3.2-1B replica, with no sharing, leaves 92 percent of the VRAM unused. Video RAM, or VRAM, is the memory on the card. With time-slicing and 10 replicas, several pods can share the card. Sharing is therefore a plugin setting. A pod cannot ask for a fraction on its own.
2. The request must appear in limits. A pod may set `resources.limits["nvidia.com/gpu"]: 1` alone. It may also set requests and limits with the same whole number. Requests without limits, or mismatched numbers such as 1 and 2, get the pod rejected by the API server. The limit is the number the scheduler counts. It must be present, and it must be the same on both sides.
3. There is no implicit overcommit. Without time-slicing or Multi-Process Service (MPS) configuration, each unit of `nvidia.com/gpu` maps to one exclusive device. MPS is NVIDIA's mechanism that lets several processes share a GPU at the same time. Overcommit would mean handing out more units than the hardware has. The default setting never does that.

If you want more than one pod on a card, configure time-slicing or MPS explicitly before you schedule them. A pod that asks for a shared card without the plugin setting will wait, or it will get an exclusive card, depending on the request.

#### Why a bare GPU request is a count, not a hardware choice

The scheduler treats `nvidia.com/gpu` as a plain integer counter. A bare resource request states a need for capacity. It does not state a need for particular hardware. Put a latency-sensitive workload with no node affinity on a mixed cluster, and it guarantees some service-level misses. A service-level miss is a missed target, such as a response time above the agreed limit. The scheduler is not making a mistake. It is counting, and it does not know which GPUs are the fast ones.

Consider a fleet of 40 GPU worker nodes, each advertising eight allocatable GPUs. Of those, 25 newer nodes have NVLink-connected GPUs. NVLink is NVIDIA's direct link between GPUs. The links run at NV12, which is 600 GB/s on A100 or 900 GB/s on H100. The same nodes also show NIC-local PCIe switch placement, labelled PIX. The other 15 older nodes have PCIe-only GPUs that cross the link between the two CPU sockets, labelled SYS. Cross-socket traffic is slower than a path that stays local.

Suppose a developer deploys the latency-sensitive service with only a single-GPU limit, and no nodeSelector or nodeAffinity. A nodeSelector is an exact label match. A nodeAffinity rule is a richer label rule. All 40 nodes then pass the scheduler's filter. A filter is a test that decides whether a node is a candidate. Under uniform availability, the scheduler has a 15 divided by 40, or 37.5 percent, chance of placing the pod on one of the 15 unqualified PCIe nodes. If the 25 qualified nodes carry a label such as `gpu.platform.example/class=latency-optimized`, and the pod uses required node affinity, the wrong-pool risk falls to 0.0 percent. The label names the pool, and the required affinity makes the scheduler respect that name every time.

Before you deploy, decide which node pool the service needs, and enforce that choice with node affinity. A label does nothing until a pod asks for it.

#### PID namespaces, and why nvidia-smi inside a container hides host PIDs

You run `nvidia-smi` inside a busy GPU container. It shows 98 percent GPU utilization and 40000 MiB of framebuffer memory in use. Yet the process table is empty. That looks like a broken driver, but it is expected. A PID is a process ID. A PID namespace gives a container its own set of process IDs. The framebuffer is the memory on the card that holds the data and the model weights. The number proves the GPU is busy. The empty table is about which process IDs the container can see.

On the worker node host, `nvidia-smi` queries NVML in the root PID namespace. NVML is the NVIDIA Management Library that the tools use. The root namespace sees every process on the machine. The host lists each GPU process with its host PID, such as 2051234. It also shows the physical device UUID, such as `GPU-e461a384-5f4c-7c08-0131-0dfbc6c483b2`. That is why the host can name the owner of each GPU job.

Inside the container, the workload runs in its own PID namespace, where the Python entrypoint is PID 1. When `nvidia-smi` inside the container queries the driver through `/dev/nvidia0`, the driver returns host PID 2051234. That PID does not exist in the container's process tree, so the tool leaves it out. The GPU is shared, but the process names are hidden. That hiding is the point of the isolation.

Never set `hostPID: true` on tenant workloads just to see process IDs. That setting breaks container process isolation. Attribute GPU processes to pods on the worker host instead, or scrape the DCGM exporter on port 9400. DCGM is NVIDIA's Data Center GPU Manager, and the exporter turns its readings into Prometheus metrics. The useful metrics are `DCGM_FI_DEV_GPU_UTIL`, `DCGM_FI_DEV_FB_USED` and `DCGM_FI_DEV_MEM_COPY_UTIL`. These metrics are per GPU, so they tell you which card is busy. A join with the pod labels tells you which pod owns that card.

> **DCGM exporter 4.9.0 version note.** Version 4.9.0 of the exporter, released 2026-11-06, renamed many default metrics and changed some units. For example, `DCGM_FI_DEV_GPU_UTIL` (percent) became `DCGM_FI_DEV_GPU_UTIL_RATIO` (0 to 1), and `DCGM_FI_DEV_FB_USED` (MiB) became `DCGM_FI_DEV_FB_USED_BYTES`. The metric names in this chapter are the 4.8.x names. On a 4.9.0 exporter, use the rename table in the operations part of the handbook, and change thresholds together with the unit.

Use host-side attribution or DCGM metrics to find which pod uses the GPU. The process list inside the container is never the right place to look.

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

### Hands-on lab

#### Venue and scope

You run this lab locally, with the Python 3 standard library. The simulation walks through the kubelet device-plugin state machine. A state machine is a set of states, such as registered or streaming, with fixed rules for moving between them. It covers registration, device streaming and allocation. It also builds a CDI 0.5.0 specification, a placement-risk calculator for mixed fleets, and a triage engine with six boundaries. The cluster commands need a live GKE or Kubernetes GPU cluster, so verify them on your target node pool before you rely on them.

#### Step 1: Run the self-checking simulation

Run the lab script from the handbook repository root. It runs 26 checks. Each check prints PASS or FAIL, and a summary counts them.

```bash
python3 code/part11/device_plugin_toolkit_cdi_lab.py
```

The output below shows what a passing run prints.

```text
=== Lab: Device Plugin, Container Toolkit, CDI & RuntimeClass ===
  [PASS] CDI version is 0.5.0
  [PASS] CDI kind is nvidia.com/gpu
  [PASS] CDI spec contains 8 GPU device entries
  [PASS] First CDI device entry is named '0'
  [PASS] GPU 0 node is /dev/nvidia0 (char 195:0)
  [PASS] Control node is /dev/nvidiactl (char 195:255)
  [PASS] UVM node is /dev/nvidia-uvm (char 238:0)
  [PASS] CDI mounts include host libcuda.so.1 and nvidia-smi with ro bind options
  [PASS] Before first registration, Capacity and Allocatable are both absent (None)
  [PASS] After Register() + ListAndWatch(), Capacity=8 and Allocatable=8
  [PASS] After allocating 6 GPUs, Allocated=6 and free schedulable=2 while Allocatable=8
  [PASS] CDI Allocate() response returns fully qualified nvidia.com/gpu=0..5 names
  [PASS] When 3 of 8 GPUs turn Unhealthy, Capacity stays 8 while Allocatable drops to 5
  [PASS] When plugin crashes after registration, historical Capacity=8 survives while Allocatable is absent
  [PASS] Envvar Allocate() response sets NVIDIA_VISIBLE_DEVICES to allocated UUID
  [PASS] Extended resource spec accepts limits-only (1) and matching requests/limits (4)
  [PASS] Extended resource spec rejects requests-without-limits and mismatched requests/limits
  [PASS] Bare nvidia.com/gpu request on 40-node mixed fleet has 37.5% (15/40) wrong-pool risk
  [PASS] Required nodeAffinity restricts scheduling to the 25 qualified NVLink nodes (0.0% wrong-pool risk)
  [PASS] Triage routes missing lspci device to hardware_pci_passthrough
  [PASS] Triage routes RmInitAdapter / failed host nvidia-smi to driver_kernel_boundary before touching plugin
  [PASS] Triage routes healthy host driver + failing plugin Pod to device_plugin_boundary
  [PASS] Triage routes healthy plugin + kubelet socket dial timeout to kubelet_registration_boundary
  [PASS] Triage routes empty crictl inspect devices[] array to runtime_injection_boundary
  [PASS] Triage routes populated devices[] + failed container nvidia-smi to driver_to_image_compatibility
  [PASS] Triage routes all-green node and container checks to healthy_or_scheduling_policy

Summary: 26 passed, 0 failed out of 26 checks.
```

A passing run prints a header line, one PASS line per check, and a final summary of `26 passed, 0 failed out of 26 checks`. The checks cover the CDI file contents, the capacity and allocatable counts after registration, the 3-of-8 unhealthy case, the plugin crash case, the limits rule, the 37.5 percent placement risk, and six triage routes. If one line shows FAIL, find its topic in the sections above. Each check is named after the behavior it protects.

#### Step 2: Live node evidence collection (untested here)

When a GPU node looks wrong, compare it with a known good peer. Save the before-state evidence first. Every later command can change the node, so the first copy of the state is the only clean one. Then compare capacity and allocatable on both nodes.

```bash
# Preserve initial node and event evidence before touching any component (untested here)
export GPU_NODE='gpu-node-11'
export HEALTHY_GPU_NODE='gpu-node-07'
mkdir -p missing-gpu-evidence
kubectl get node "$GPU_NODE" -o yaml > missing-gpu-evidence/node.yaml
kubectl describe node "$GPU_NODE" > missing-gpu-evidence/node-describe.txt
kubectl get events -A --sort-by=.lastTimestamp > missing-gpu-evidence/events.txt

# Compare capacity vs allocatable between suspect and healthy peer (untested here)
kubectl get node "$GPU_NODE" -o jsonpath='{.status.capacity.nvidia\.com/gpu}{" capacity\n"}{.status.allocatable.nvidia\.com/gpu}{" allocatable\n"}'
kubectl get node "$HEALTHY_GPU_NODE" -o jsonpath='{.status.capacity.nvidia\.com/gpu}{" capacity\n"}{.status.allocatable.nvidia\.com/gpu}{" allocatable\n"}'
```

If both nodes show the same numbers, the cause is probably in the pool configuration. If only the suspect node is short, start at the lowest failing layer on that node.

### Exercises

Work through these six exercises with the lab module open. Each has one main question. The lab functions give you the numbers to check your answers.

1. Use `generate_cdi_spec()` in the lab module to build a CDI 0.5.0 specification for a 4-GPU node, with GPUs 0 to 3. The UVM device uses dynamic major number 238. Which major and minor number pairs do `/dev/nvidia3`, `/dev/nvidiactl` and `/dev/nvidia-uvm` get? Check each pair against the device table in section 1.
2. A node has 8 GPUs. Two are allocated to running pods. Three unallocated GPUs hit double-bit ECC errors with Xid 48, and they report Unhealthy on the device stream. Which capacity, allocatable, allocated and free-schedulable counts does the state helper compute?
3. Why does a request of 2 GPUs with a limit of 4 GPUs make the extended-resource check return false? Name the two valid ways to request 4 GPUs in a pod manifest.
4. The cluster has 40 GPU nodes. That is 25 NVLink nodes and 15 older PCIe nodes. Ten of the 25 NVLink nodes are full, with no free GPUs. What is the chance that a bare eight-GPU pod lands on the older PCIe pool? Work across the 30 nodes that still have room, and compute the answer.
5. On an 8-GPU node, PCIe discovery, host driver checks, plugin enumeration, kubelet registration and container device mounts all pass. `nvidia-smi` inside the container still fails. Which boundary does the triage function report as failing? What is the next action?
6. An 8-GPU node and a 1-GPU `g6.2xlarge` node with an L4 card (24 GB VRAM) are both set to 10 time-slicing replicas. How many allocatable GPUs does the 8-GPU node advertise? If the L4 node runs one 1.8 GB Llama-3.2-1B replica with no sharing, what percentage of its 24 GB stays unused?

### Checkpoint questions (part 6.7)

<details>
<summary>**1. Why does adding a Kubernetes RuntimeClass not make a GPU workload schedulable by itself?**</summary>

RuntimeClass only tells kubelet and the CRI runtime which configured handler to use when building the container sandbox. It can also set a scheduling nodeSelector, tolerations, and pod overhead. It knows nothing about physical GPU inventory. A GPU becomes schedulable only after the NVIDIA device plugin finds healthy devices through NVML, registers with kubelet, and publishes a non-zero allocatable GPU count to the API server.
</details>

<details>
<summary>**2. What are the four kernel modules in the NVIDIA kernel-mode driver stack, and what does each do?**</summary>

The core module, `nvidia.ko`, handles hardware initialization, context state, interrupts, and power. The `nvidia-uvm.ko` module handles Unified Virtual Memory, which covers shared CPU and GPU virtual address spaces and page-fault migration through `/dev/nvidia-uvm`. The `nvidia-modeset.ko` module handles display mode-setting. The `nvidia-peermem.ko` module enables GPUDirect RDMA, so InfiniBand or RoCE NICs can DMA directly into GPU memory over PCIe.
</details>

<details>
<summary>**3. What character device files must exist inside a container for a single-GPU CUDA workload on GPU 0 to start?**</summary>

At minimum, the container needs `/dev/nvidia0` with major 195 and minor 0, `/dev/nvidiactl` with major 195 and minor 255, and `/dev/nvidia-uvm` with dynamic major 238 and minor 0. If MIG partitioning is enabled, it also needs the `/dev/nvidia-caps/*` capability files.
</details>

<details>
<summary>**4. Why is the user-mode driver kept on the host and mounted into containers, rather than baked into every application image?**</summary>

The user-mode driver talks to the kernel-mode driver through a version-locked interface. All containers on a node share the running host kernel and its loaded kernel module. If you baked a fixed user-mode driver into every application image, any change to the host driver would cause API mismatch errors. Mounting `libcuda.so.1` from the host at startup keeps user space and kernel space in step. Container images can still carry portable CUDA runtime libraries.
</details>

<details>
<summary>**5. How does CUDA forward compatibility let a newer CUDA 12.2 container run on an older host driver from the 525 series?**</summary>

A forward-compatible image packages a newer user-mode driver bundle inside `/usr/local/cuda/compat/`. The entrypoint puts that path at the front of `LD_LIBRARY_PATH`. The dynamic linker then loads the newer compat library ahead of the host-mounted one. That compat library translates newer CUDA runtime calls to the older kernel driver interface, within the supported compatibility range.
</details>

<details>
<summary>**6. How did GPU container injection change across the four generations, from legacy Docker wrappers to CDI?**</summary>

Generation 1 (nvidia-docker) was a standalone wrapper around the Docker command line. Generation 2 (nvidia-docker2) was a custom Docker daemon runtime. Generation 3 added an OCI pre-start hook around runc, which calls `nvidia-container-cli` to read `NVIDIA_VISIBLE_DEVICES` and mount the device files and host libraries. Generation 4, the Container Device Interface 0.5.0, uses a vendor-neutral declarative file at `/var/run/cdi/nvidia.yaml`. You generate that file with `nvidia-ctk cdi generate`. containerd and CRI-O read it directly, without custom OCI hooks.
</details>

<details>
<summary>**7. Why are host files such as the user-mode driver and `nvidia-smi` mounted with read-only, nosuid, and nodev options in a CDI specification?**</summary>

Those files live on the host filesystem, and every GPU container on the worker node shares them. Read-only mounts stop a container from changing the host driver binaries. The nosuid option ignores set-user-ID bits. The nodev option blocks device files inside the mount. Together they stop a process inside a container from gaining privileges on the node.
</details>

<details>
<summary>**8. What is the difference between proving runtime injection with `crictl inspect` on the node, and proving execution with `nvidia-smi -L` inside the container?**</summary>

When you see `/dev/nvidia0` in the devices list from `crictl inspect`, the CRI runtime and the NVIDIA Container Toolkit or CDI edited the container spec and attached the device file. That does not prove that the container's dynamic linker, user-mode driver library, and CUDA runtime are compatible with the host driver. Only `nvidia-smi -L` succeeding inside the container proves the workload can run end to end.
</details>

<details>
<summary>**9. What are the three gRPC steps in the kubelet device-plugin contract, and when does each one happen?**</summary>

First, when the plugin starts, it calls `Register()` on `/var/lib/kubelet/device-plugins/kubelet.sock`. The call registers the resource name `nvidia.com/gpu` and the plugin's socket. Second, kubelet opens a long-lived `ListAndWatch()` stream. That stream delivers discovered device UUIDs and continuous health updates. Third, after the scheduler binds a GPU pod to the node, kubelet calls `Allocate()` with the chosen UUIDs. The reply gives the runtime the device paths, mounts, environment variables, or CDI annotations it needs.
</details>

<details>
<summary>**10. How does the NVIDIA device plugin recover automatically if the kubelet service restarts?**</summary>

When the plugin starts, it launches a filesystem watcher on `/var/lib/kubelet/device-plugins/`. When kubelet restarts, it clears and recreates that folder and `kubelet.sock`. The watcher sees that the plugin's socket was removed, recreates the plugin socket, and calls `Register()` again.
</details>

<details>
<summary>**11. On `gpu-node-07`, capacity is 8, allocatable is 8, and allocated resources is 6. How many GPUs can the scheduler still assign on `gpu-node-07`?**</summary>

The scheduler can assign 2 more GPUs, because 8 minus 6 leaves 2. Allocatable shows total healthy inventory on that node, not the unallocated remainder. The scheduler subtracts the requests of pods already bound to the node from allocatable to get the free count.
</details>

<details>
<summary>**12. What does it mean when a node shows capacity 8 but allocatable 5?**</summary>

All 8 physical GPUs were discovered when the plugin registered, so capacity is 8. Afterward, 3 of those 8 GPUs failed health checks, with faults such as an uncorrectable ECC error (Xid 48) or a bus error (Xid 79). The plugin reported them as Unhealthy on the device stream.
</details>

<details>
<summary>**13. What is the difference between a node with capacity 8 and no allocatable line, and a node with no `nvidia.com/gpu` line in capacity or allocatable at all?**</summary>

A node with capacity 8 and no allocatable line means the plugin registered 8 GPUs at some point. Since then, the plugin container crashed or lost its registration with kubelet. A node with no `nvidia.com/gpu` line in either field has never finished registration since its Node object was created.
</details>

<details>
<summary>**14. Why does Kubernetes reject a pod manifest that sets a GPU request but no GPU limit?**</summary>

Kubernetes extended resources cannot be overcommitted. So Kubernetes requires them in `resources.limits` as a positive whole number. If you also set `resources.requests`, the two values must match.
</details>

<details>
<summary>**15. In a 40-node cluster with 25 NVLink GPU nodes and 15 older PCIe-only GPU nodes, why does a bare single-GPU request have a 37.5 percent chance of landing on the wrong hardware tier?**</summary>

`nvidia.com/gpu` is an opaque integer count, so the scheduler sees all 40 nodes as the same. Without a nodeSelector or a required nodeAffinity rule that targets a hardware-class label, nothing separates the pools. So 15 of the 40 eligible nodes belong to the older PCIe pool. That is 15 out of 40, or 37.5 percent.
</details>

<details>
<summary>**16. How do you tell a capacity shortage from a label or affinity mismatch when a GPU pod is stuck in Pending?**</summary>

Check the `FailedScheduling` event in `kubectl describe pod`, because it names the clause that blocked the pod. In the message `0/40 nodes are available: 15 Insufficient nvidia.com/gpu, 25 node(s) didn't match Pod's node affinity/selector`, the first clause says 15 nodes had no free GPUs. The second clause says 25 nodes were filtered out by placement rules before GPU capacity was checked.
</details>

<details>
<summary>**17. On an affected node, `lspci` shows the A100 card and `lsmod` shows the driver loaded. Host `nvidia-smi` fails, and the kernel log shows `RmInitAdapter failed`. The device plugin is in CrashLoopBackOff, logging that NVML could not load. Which component is the root cause?**</summary>

The root cause is the host driver and hardware initialization layer. It shows up as `RmInitAdapter failed` in `journalctl -k`. The plugin's CrashLoopBackOff is only a symptom, because NVML cannot start when the host driver fails to initialize the GPU adapter. Fix the host driver or the hardware. Do not redeploy the device plugin.
</details>

<details>
<summary>**18. Why should `--fail-on-init-error=true` be turned on for the NVIDIA device plugin in production?**</summary>

With that flag, the plugin exits and enters CrashLoopBackOff when NVML fails to start. That triggers restart alerts right away. Without it, the container stays Running and silently reports 0 GPUs. That hides the node failure from normal DaemonSet health checks.
</details>

<details>
<summary>**19. Why does `nvidia-smi` on the worker host show PID 2051234 (python3, 40000 MiB), while `nvidia-smi` inside the container lists no processes?**</summary>

The container runs in its own PID namespace, where its Python process is PID 1. That process maps to PID 2051234 in the host's root PID namespace. When `nvidia-smi` inside the container queries the driver through `/dev/nvidia0`, the driver returns host PID 2051234. The container's process view cannot resolve that PID, so it is left out of the list.
</details>

<details>
<summary>**20. When a pod fails with `nvidia-container-cli: mount error: file creation failed: .../nvidia0: no such device`, did the failure happen during scheduling, allocation, or runtime sandbox creation?**</summary>

The failure happened at runtime sandbox creation, before the container entrypoint ran. Scheduling and kubelet device allocation had already succeeded. When containerd called the NVIDIA Container Toolkit hook, the runtime could not find or mount `/dev/nvidia0` on the host.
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

#### Stage 1: Node Feature Discovery (NFD), OS, CPU and PCIe discovery

NFD runs a lightweight worker agent as a DaemonSet on every CPU and GPU node. A master controller works next to it. The worker reads `/sys` and `/proc`, the CPU instruction flags, the kernel configuration, and the PCIe configuration space. `/sys` and `/proc` are virtual folders where Linux shows hardware and process facts. The worker then sends its labels to the master controller. The master patches the Node object in the Kubernetes API. The worker does the reading on the node, and the master does the writing to the cluster. Only one component holds the permission to change Node objects.

Every NFD label starts with the prefix `feature.node.kubernetes.io/`. For PCIe devices, NFD publishes presence flags keyed by device class and vendor code. A presence flag is a simple true or missing answer. The GPU Operator reads these flags to decide where to run driver containers. The flag tells the operator that a card exists. It does not tell the operator the card's model or memory.

| PCIe class or vendor code | Meaning | Example NFD label | Why it matters |
|---|---|---|---|
| **Class `0302`** | PCI 3D controller. Headless data-center GPUs, such as A100 and H100, use this class. | `feature.node.kubernetes.io/pci-0302_10de.present: "true"` | Proves a physical NVIDIA 3D controller is on the PCIe bus. |
| **Class `0300`** | PCI VGA-compatible controller. Display-capable GPUs and some cloud virtual VGA devices use this class. | `feature.node.kubernetes.io/pci-0300_1d0f.present: "true"` | Common on AWS EC2 instances, where vendor `1d0f` (AWS) shows a virtual VGA controller. |
| **Vendor `10de`** | NVIDIA Corporation | `feature.node.kubernetes.io/pci-10de.present: "true"` | The main trigger label. The NVIDIA GPU Operator watches it to deploy the driver, toolkit and GFD DaemonSets. |
| **Vendor `1002`** | Advanced Micro Devices (AMD) | `feature.node.kubernetes.io/pci-0302_1002.present: "true"` | Identifies AMD Instinct and ROCm GPU nodes. |
| **Vendor `8086`** | Intel Corporation | `feature.node.kubernetes.io/pci-0302_8086.present: "true"` | Identifies Intel discrete or integrated GPU devices. |
| **Vendor `1d0f`** | Amazon Web Services (AWS) | `feature.node.kubernetes.io/pci-0300_1d0f.present: "true"` | Identifies AWS EC2 virtual display hardware. |

Two of these codes matter most for GPU nodes. Vendor `10de` is NVIDIA, and the GPU Operator watches that label to know when to deploy its parts. Class `0302` says the device is a headless 3D controller. A node with `10de` and `0302` is almost certainly a data-center NVIDIA GPU.

NFD also publishes CPU instruction flags, processor model numbers, SELinux status, and the exact kernel version string. SELinux is the Linux security policy that can limit what containers touch. The GPU Operator reads the kernel version label to choose or build the matching host driver container. That matters, because a driver built for one kernel will not load on another. The snippet below shows CPU and kernel labels on one node.

```text
Representative NFD CPU and kernel labels:
  feature.node.kubernetes.io/cpu-cpuid.AVX512F: "true"
  feature.node.kubernetes.io/cpu-hardware_multithreading: "true"
  feature.node.kubernetes.io/cpu-model.family: "6"
  feature.node.kubernetes.io/cpu-model.id: "85"
  feature.node.kubernetes.io/cpu-model.vendor_id: "Intel"
  feature.node.kubernetes.io/kernel-selinux.enabled: "true"
  feature.node.kubernetes.io/kernel-version.full: "5.14.0-427.62.1.el9_4.x86_64"
```

Here is how the pieces fit on a node that has just booted. NFD sees the PCIe device first, because the kernel lists it at boot even without a driver. The `pci-10de` flag tells the GPU Operator that an NVIDIA card is present. The operator can then start its driver container for the matching kernel version. Only after the driver loads does GFD add the `nvidia.com/*` labels. Each step depends on the one before it. A missing NFD flag blocks everything after it.

These labels let the scheduler and the GPU Operator match on CPU features and kernel version, not only on GPUs. A workload that needs a wide vector instruction, such as AVX512F, can be pinned to nodes that report that flag.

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

#### How GFD labels change under time-slicing and MIG

When sub-GPU sharing is on, the scheduler needs to know what a GPU resource really is. It might be a full card, a time-sliced replica, or a hardware MIG slice. Without label updates, a latency-sensitive training job could land on an oversubscribed time-sliced GPU by accident. GFD prevents this by changing the product and count labels whenever time-slicing or MIG is on. Each mode changes the labels in its own way.

- With time-slicing, GFD multiplies the advertised GPU count by the replica factor, sets the replica label, and appends `-SHARED` to the product name. The suffix warns anyone who reads the label that the card is shared.
- With the single MIG strategy, every GPU on the node has the same partitions, advertised under the standard GPU resource name. GFD appends the MIG profile suffix to the product label.
- With the mixed MIG strategy, slices are advertised under profile-specific resource names. GFD publishes a separate count label for each active profile. One node can hold a 1g slice and a 3g slice at the same time, and each is counted separately.
- When MIG slices are also time-sliced, GFD appends both the MIG profile name and the `-SHARED` suffix to the product label.

Take a concrete case. A node has 10 physical A100 GPUs, and the time-slicing config sets `replicas: 8`. The plugin multiplies 10 by 8 and advertises 80 units. The count label reads 80. The product label gains `-SHARED`, so anyone who reads it knows the cards are shared. If the same node were switched to single MIG with seven slices per card, the count would follow the MIG slice total, and the product label would carry the MIG profile suffix. Every change of sharing mode changes the numbers the scheduler sees. That is why GFD must rewrite the labels each time.

The table below works through the sharing modes with concrete counts. Time-slicing multiplies the physical count by the replica factor. Single MIG multiplies it by the number of slices per GPU. Read the input column first, then the output column, and check the multiplication yourself.

| Sharing mode | Physical hardware input | Resulting GFD labels and extended resources |
|---|---|---|
| Time-slicing (`replicas: 8`) | 10 physical GPUs. One GPU gives 8 virtual replicas, and 10 GPUs give 80. | Sets `nvidia.com/gpu.count: "80"`, `nvidia.com/gpu.replicas: "8"`, and `nvidia.com/gpu.product: A100-SXM4-40GB-SHARED`. With `renameByDefault: true`, it advertises `nvidia.com/gpu.shared` instead. |
| Single MIG (`mig.strategy: single`) | 2 physical A100-40GB GPUs, each split into seven `1g.5gb` slices | Advertises `nvidia.com/gpu: 14`. Sets `nvidia.com/gpu.count: "14"` and `nvidia.com/gpu.product: A100-SXM4-40GB-MIG-1g.5gb`. |
| Mixed MIG (`mig.strategy: mixed`) | Different MIG slice shapes on the same GPU or node | Advertises `nvidia.com/mig-1g.5gb`, `nvidia.com/mig-2g.10gb`, `nvidia.com/mig-3g.20gb`, `nvidia.com/mig-4g.20gb`. Sets a count label per profile, such as `nvidia.com/mig-1g.5gb.count: "2"`. |
| Combined MIG and time-slicing | 1 GPU split into 2 MIG instances, each shared 2 times (4 units total) | Sets `nvidia.com/gpu.count: "4"` and `nvidia.com/gpu.replicas: "2"`. Appends `-MIG-1g.5gb-SHARED` (or `-MIG-3g.20gb-SHARED`) to `nvidia.com/gpu.product`. |

#### Common mistakes (part 6.8, basics)

- Reading a single label as proof that the node is ready for work.
- Editing a discovery label by hand. The next discovery run overwrites it.
- Forgetting that `-SHARED` in the product name means the card is shared.

#### Interview angles (part 6.8, basics)

- "Why do you need both NFD and GFD?" NFD shows the card is present before the driver loads. GFD shows what the card is after the driver loads.
- "What does `nvidia.com/mig.capable=true` prove?" Only that the silicon supports MIG. It does not prove MIG mode is on or that any MIG slice exists.

### 2. Intermediate: label-based scheduling patterns (nodeSelector, nodeAffinity and taints)

Once NFD and GFD fill in the labels, engineers need a reliable way to steer pods to matching hardware. Pick the wrong primitive, and workloads get locked to one hardware model. Or expensive GPU nodes stay open to ordinary CPU services. Kubernetes gives three complementary mechanisms to filter, score and protect GPU node pools. Filtering removes nodes that cannot run the pod. Scoring ranks the nodes that remain. Protecting keeps unwanted pods away from a pool.

| Mechanism | Direction of control | Expressiveness | Best production use |
|---|---|---|---|
| **nodeSelector** | **Pod selects node.** A hard exact key and value match. | Exact string equality only (`key: value`). It cannot express `Gt`, `In`, or fallback preferences. | Small, uniform fleets, or hard capability gates such as `nvidia.com/gpu.compute.major: "8"`. |
| **nodeAffinity** | **Pod selects node.** A `required` hard filter plus `preferred` weighted scoring. | Operators such as `In`, `NotIn`, `Exists`, `DoesNotExist`, `Gt` and `Lt`, plus weights from 1 to 100. | Mixed multi-generation clusters. For example, require memory above 40000 MiB, and prefer the `hopper` family. |
| **Taints and tolerations** | **Node repels pod** unless the pod carries a matching toleration. | `NoSchedule`, `PreferNoSchedule` and `NoExecute`, with `Equal` or `Exists` operators. | Keeping CPU-only pods off expensive GPU pools. A toleration grants eligibility. It does NOT select the GPU node. |

The first two mechanisms let a pod choose its node. Taints work the other way. They let a node turn pods away. Read the direction column first. It is the quickest way to remember which side holds the decision.

#### Pattern 1: exact matching with nodeSelector

The simplest way to target a GPU model is a `nodeSelector` field in the pod spec. One key and value line pins a server to nodes with one product or compute capability. It is the right tool when the fleet is small and the rule is a plain match. The example pins one inference server to T4 nodes.

```yaml
# Example: direct selection with nodeSelector (untested here)
apiVersion: v1
kind: Pod
metadata:
  name: t4-inference
spec:
  containers:
    - name: server
      image: myrepo/llm-server:latest
      resources:
        limits:
          nvidia.com/gpu: 1
  nodeSelector:
    nvidia.com/gpu.product: Tesla-T4
```

A nodeSelector is an exact match on a string. The scheduler compares characters, not numbers. So `"40960"` and `"40537"` are two different values, even though a person reads them as nearly the same size. Exact string matching has a sharp edge on numeric labels such as GPU memory. A vLLM deployment that selects an exact string for forty gigabytes of memory fails to schedule on eighty-gigabyte nodes. Worse, it stays Pending on forty-gigabyte A100 nodes too, if GFD reports usable framebuffer memory as `40537` MiB instead of `40960` MiB. The framebuffer is the memory the driver reports as usable. In these examples it sits a little below the marketing number.

| Workload and node scenario | Label selector or reported value | Scheduling outcome |
|---|---|---|
| `vllm/vllm-openai:latest` (4 GPUs) | `nvidia.com/gpu.compute.major: "8"` and `nvidia.com/gpu.memory: "40960"` | Rejects older Volta V100 nodes (`compute.major: "7"`), which lack hardware BF16. Also rejects `"81920"` MiB H100 nodes and `"40537"` MiB A100-40GB nodes. |

Each rejection in that row has the same cause. The selector asks for one exact string, and the node reports a slightly different value. The fix is not to change the hardware. The fix is to stop asking for an exact string when the rule is really a threshold.

#### Pattern 2: numeric bounds and soft preferences with nodeAffinity

Suppose your workload needs at least forty gigabytes of VRAM, and it prefers Hopper over Ampere when it can. Exact string matching cannot express that rule. nodeAffinity combines a hard numeric threshold with a weighted soft preference. A hard rule must hold, or the pod does not land on the node. A soft rule only adds points, so it nudges the choice without blocking anything.

```yaml
# Example: node affinity with Gt memory threshold and Hopper preference (untested here)
apiVersion: v1
kind: Pod
metadata:
  name: a100-preferred
spec:
  containers:
    - name: llm
      image: myrepo/mt-server:latest
      resources:
        limits:
          nvidia.com/gpu: 4
  affinity:
    nodeAffinity:
      requiredDuringSchedulingIgnoredDuringExecution:
        nodeSelectorTerms:
          - matchExpressions:
              - key: nvidia.com/gpu.memory
                operator: Gt
                values: ["40000"]
      preferredDuringSchedulingIgnoredDuringExecution:
        - weight: 1
          preference:
            matchExpressions:
              - key: nvidia.com/gpu.family
                operator: In
                values: ["hopper"]
```

The scheduler checks this rule in two phases. In the Filter phase, it removes any node whose GPU memory label is 40000 MiB or less. In the Score phase, it adds the preferred weight to surviving nodes in the Hopper family. The workload can then fall back to Ampere when the Hopper nodes are full. The fallback is the point of the soft rule. It keeps the pod schedulable when the preferred hardware is busy, and the memory floor still holds.

The table below follows three candidate nodes through both phases.

| Candidate node pool | GFD labels on node | Filter and score result |
|---|---|---|
| Tesla T4 node | `nvidia.com/gpu.memory: "16384"`, `family: "turing"` | Removed in the Filter phase, because 16384 is not greater than 40000. |
| A100-SXM4-40GB node | `nvidia.com/gpu.memory: "40537"`, `family: "ampere"` | Passes the required filter (40537 is greater than 40000). Preferred score contribution is 0. |
| NVIDIA-H100-80GB-HBM3 node | `nvidia.com/gpu.memory: "81920"`, `family: "hopper"` | Passes the required filter (81920 is greater than 40000) and gains +1 (weight 1) in the Score phase. |

The T4 never reaches scoring, because the first phase removes it. The H100 ranks above the A100, because it is the only candidate that gets the preferred weight. The A100 still passes the hard floor, so it stays eligible as a fallback. The gap between 40537 MiB and 40000 MiB is small. It is enough to pass the filter, and that is why the threshold is written as a bound, not as an exact value.

#### Pattern 3: pool protection with taints and tolerations

Think of the two directions as a guest list and a door. A nodeSelector or affinity rule is the guest list, because it names the pods that should come in. A taint is the door policy. It turns away anyone who is not on the list. You usually need both. A list without a door lets strangers in. A door without a list keeps out the people you wanted.

Selectors and affinity rules attract GPU pods to GPU nodes. They do nothing to keep other pods away. Without pool protection, ordinary CPU services can land on a GPU worker node. They then use its host CPU cores and system RAM. Later, GPU workloads can become unschedulable there, because host CPU or memory is used up. A GPU node is an expensive machine, and its GPUs are only part of its value. A web service on it can starve the training job that needs the CPU to feed the cards.

```text
Host resource starvation example and taint conventions:
  GPU node host capacity: 64 CPU cores and 520192000Ki of host RAM
  GPU Operator taint convention: nvidia.com/gpu=present:NoSchedule
  EKS managed node group (eks-gpu-mng on g6.2xlarge): key = "nvidia.com/gpu", value = "true", effect = "NO_SCHEDULE" with label hardware-type=gpu
```

To fence off GPU pools, administrators taint every GPU node with a `NoSchedule` effect. A taint is a rule on the node. `NoSchedule` means the scheduler will not place a pod there unless the pod has a matching toleration. The command below taints every node that carries the GFD `nvidia.com/gpu.count` label.

```bash
# Taint all nodes that carry the GFD nvidia.com/gpu.count label (untested here)
kubectl taint nodes -l nvidia.com/gpu.count nvidia.com/gpu=true:NoSchedule
```

Once the taint is in place, a GPU pod needs more than a toleration to land on a GPU node. A GPU serving Deployment must pair three elements in its pod template. It needs a toleration to pass the taint, a nodeSelector or affinity rule to pick the right GPU class, and an extended-resource limit to claim the hardware. Each element answers a different question. The toleration asks whether the pod may enter the pool. The selector asks which pool it should prefer. The limit asks for the GPU itself.

```yaml
# Pairing toleration, selector and extended-resource limit (untested here)
apiVersion: apps/v1
kind: Deployment
metadata:
  name: gpu-serving
spec:
  replicas: 2
  template:
    spec:
      tolerations:
        - key: "nvidia.com/gpu"
          operator: "Exists"
          effect: "NoSchedule"
      nodeSelector:
        gpu.platform.example/class: inference-general
      containers:
        - name: tgi
          image: ghcr.io/huggingface/tgi:latest
          resources:
            limits:
              nvidia.com/gpu: 1
```

Remember the basic distinction between taints and selectors when you review manifests. A toleration only allows a pod to be considered on a tainted node. It does not attract the pod there. A pod with a GPU toleration, but no GPU request and no node selector, can still schedule onto a CPU-only node. That mistake is easy to miss in review, because the toleration looks like it targets the GPU pool.

#### Common mistakes (part 6.8, intermediate)

- Using exact string matches on memory or other numbers.
- Adding a toleration and assuming it steers the pod to GPUs.
- Tainting a pool but forgetting that CPU services can still ask for CPU on it.

#### Interview angles (part 6.8, intermediate)

- "When do you use nodeSelector, and when do you use nodeAffinity?" nodeSelector is an exact match for a small rule. nodeAffinity handles thresholds, sets, and soft preferences.
- "Why does a GPU pod with a toleration land on a CPU node?" Because a toleration only removes a repel. It does not add an attraction. Add a selector or a GPU request.

### 3. Advanced: facts, assertions, service classes and discovery drift

A label that was correct last month can be wrong today, and the scheduler cannot tell. The scheduler reads whatever is on the Node object and trusts it. It does not know that a card was reconfigured an hour ago, and it does not check the hardware. That trust is what makes a stale label dangerous. Picture a node that went through a MIG change during a maintenance window. The labels still describe the old layout until discovery runs again.

```mermaid
flowchart LR
    Host["Host Hardware & NVML (/sys, PCI IDs, nvidia-smi)"] --> NFD["NFD Worker (feature.node.kubernetes.io/*)"]
    Host --> GFD["GFD DaemonSet (nvidia.com/gpu.*)"]
    NFD --> API["Node Labels in Kubernetes API"]
    GFD --> API
    API --> Fresh{"Do labels match current node state?"}
    Fresh -->|"Yes: probe postdates last change & Gate passed"| ClassCtrl["Platform Controller (gpu-validation=passed & Service Class)"]
    Fresh -->|"No: driver/MIG changed after last probe"| Stale["Stale Metadata: Silent misplacement by Scheduler"]
    ClassCtrl --> Sched["Kube-Scheduler"]
    Stale --> Sched
```

Read the diagram from left to right. The host hardware and driver are the source of truth. The two discovery workers read that truth and write labels to the API. The decision point asks whether the labels still match the node. When they do, the platform controller can admit the node into a service class. When they do not, the scheduler keeps making decisions from old facts.

#### The three-tier label model: discovered facts, lifecycle assertions and service classes

Treating every node label as the same kind of scheduling target causes outages during maintenance and hardware refreshes. A raw GFD label proves only that a GPU model was seen when the probe last ran. It does not prove that the host driver is healthy now. It does not prove that the InfiniBand fabric passed validation. InfiniBand is the high-speed network that links GPU nodes in a training cluster. It also does not mean tenant manifests should depend on that hardware model.

Platform teams avoid this failure by splitting node metadata into three ownership tiers. Each tier has one authoritative writer and one consumer. The writer is the only component allowed to set those labels. The consumer reads them to make a decision. Separate writers stop one component from quietly overwriting another tier's facts.

| Label tier | Example label and value | Authoritative writer | Intended consumer | Why the boundary matters |
|---|---|---|---|---|
| **1. Discovered fact** | `feature.node.kubernetes.io/pci-10de.present=true`, `nvidia.com/gpu.product=NVIDIA-H100-80GB-HBM3`, `nvidia.com/gpu.memory=81920`, `nvidia.com/mig.capable=true` | Discovery daemons (`nfd-worker`, `gpu-feature-discovery`) | Platform controllers, the GPU Operator state machine, inventory audits, diagnostics | Describes raw hardware seen at one point in time. **It does NOT prove the driver is healthy now, or that the node passed validation.** |
| **2. Lifecycle assertion** | `gpu-validation=passed`, `platform.example/network-validated=true`, `platform.example/maintenance=pending` | Controlled platform validation or lifecycle controller | Admission webhooks, node-readiness gates, SRE automation | Proves that the driver, container toolkit, device plugin, and a real CUDA validation workload (`GPU_NODE_VALIDATED`) succeeded after the last change. |
| **3. Service class** | `gpu.platform.example/class=training-topology`, `gpu.platform.example/class=inference-general`, `gpu.platform.example/class=mig-serving` | Platform engineering (a governed controller or node-pool config) | Application workload manifests (nodeSelector or nodeAffinity) | Decouples tenant manifests from specific hardware models, so the platform can refresh hardware under a stable service level. |

When you see a tier 1 label, you know what was observed. Tier 2 records what was verified after the last change. Tier 3 records what the platform promises. Keep each tier in its own lane. Never use a tier 1 label as proof of readiness. Never expose a hardware name to a tenant through a tier 3 label.

Consider why `nvidia.com/gpu.product=NVIDIA-H100-80GB-HBM3` is not enough evidence that a node is ready for production traffic. That label is written when the GFD probe runs. It stays on the Node object even if the driver crashes minutes later. Similarly, `nvidia.com/mig.capable=true` only says the silicon supports partitioning. It does not say MIG mode is enabled, or that `nvidia.com/mig-1g.10gb` slices exist. A capable card and an active MIG layout are two different facts. Only the second one changes what the scheduler can place.

#### Quantifying SKU-coupling blast radius across an 80-node fleet

When application teams hard-code raw GPU product names in their manifests, every hardware change becomes a cross-team migration. Retiring an older node pool breaks every Deployment that pinned that exact SKU. That happens even when newer compatible GPUs have free capacity in the same cluster. A governed service-class label decouples tenant YAML from SKU changes. The tenant keeps asking for the same class, and the platform decides which hardware sits behind it.

The example fleet has 30 A100-80GB nodes, 30 H100 nodes, and 20 older A100-40GB nodes. That is 80 nodes in total. If you retire the 20 oldest nodes, 60 nodes remain. The table compares two designs on the same 45 manifests. Work through the arithmetic yourself. The difference between the two columns is the whole argument for service classes.

| Fleet metric or scenario | Direct SKU coupling (`nvidia.com/gpu.product`) | Governed service class (`gpu.platform.example/class=inference-general`) |
|---|---|---|
| Fleet size and history | 80 GPU worker nodes, acquired across 3 hardware refreshes over 18 months | The same 80 nodes, grouped into stable platform service classes |
| Node pool makeup | 30 `NVIDIA-A100-80GB` nodes, 30 `NVIDIA-H100-80GB-HBM3` nodes, and 20 older `NVIDIA-A100-40GB` nodes | The same 30, 30 and 20 nodes, qualified under platform controller rules |
| Retiring the 20 oldest `NVIDIA-A100-40GB` nodes (with 45 manifests) | All 45 application manifests break at once (0 matching nodes), and cannot move onto the other 60 nodes | 0 application manifests change. The platform team updates 1 platform controller rule. |

In the direct-SKU column, all 45 manifests break at once. In the service-class column, one controller rule changes, and no manifests do. The service class costs one extra mapping layer. Someone must decide which physical nodes belong to which class, and that decision needs an owner and a review step. The effort is worth it. The mapping lives in one place, while the manifests that depend on it live in many places.

#### Security and RBAC integrity of node labels

Node labels control workload placement, multi-tenant isolation, hardware licensing, and compliance zones. RBAC, or role-based access control, decides which accounts may change which objects in Kubernetes. A tenant service account, or a compromised container that can patch Node objects, can forge service-class labels. The attack is quiet. The scheduler accepts the forged label and places the tenant's pods on hardware they were never meant to use. A forged label can also remove a maintenance marker. Platform teams therefore use three controls to protect label integrity.

- Limit Node label write permission to the `NodeRestriction` admission plugin, `nfd-master`, `gpu-feature-discovery`, and the platform validation controller, and to nothing else.
- Put manual operator override labels under a separate prefix, with an automatic expiry audit. A manual override helps during an incident. It should expire on its own, so it does not outlive the reason for it.
- Gate production scheduling on `gpu-validation=passed`. Remove that label automatically before any driver upgrade, MIG change, or node drain begins. Removing it first means the node leaves the production pool before the risky change starts.

Put these three controls in place before you open a GPU pool to tenants. A label that anyone can write is a label you cannot trust.

### Commands and configurations that matter

#### 1. Deploying NFD, and inspecting NFD and GFD labels on a GPU node

Picture a cluster you have just built, or one you inherited. Before you trust its scheduling, confirm that the NFD and GFD DaemonSets run and publish labels. You can deploy NFD directly with Kustomize, which is the built-in tool that applies a folder of manifests. Or you can let the NVIDIA GPU Operator Helm chart enable it. Helm is the package manager that installs charts.

```bash
# Deploy Node Feature Discovery via Kustomize (untested here)
NFD_REPO=https://github.com/kubernetes-sigs/node-feature-discovery
kubectl apply -k "$NFD_REPO/deployment/overlays/default"
```

On managed clusters that use the `aws-ia/eks-data-addons/aws` Terraform module with `enable_nvidia_device_plugin = true`, the device plugin chart deploys three DaemonSets side by side. Terraform is the tool that builds infrastructure from configuration files. The command below confirms that the device plugin, GFD, and NFD worker pods are present.

```bash
# Verify device plugin, GFD, and NFD worker DaemonSets (untested here)
kubectl get ds -n nvidia-device-plugin --no-headers
```

The output should list three DaemonSets.

```text
nvidia-device-plugin
nvidia-device-plugin-gpu-feature-discovery
nvidia-device-plugin-node-feature-discovery-worker
```

Once the DaemonSets run, check the Node object. Both `feature.node.kubernetes.io/*` and `nvidia.com/*` labels should be present. The command below filters the labels on an H100 worker node. The `tr` step turns the comma-separated list into one label per line, so `grep` can match each key.

```bash
# Inspect NFD and GFD labels on gpu-node-03 (untested here)
kubectl get node gpu-node-03 --show-labels | tr ',' '\n' | grep -E 'nvidia.com|feature.node'
```

The filtered labels should look like this.

```text
feature.node.kubernetes.io/cpu-cpuid.AVX512F=true
feature.node.kubernetes.io/pci-10de.present=true
nvidia.com/cuda.driver-version.full=550.90.07
nvidia.com/gpu.compute.major=9
nvidia.com/gpu.count=8
nvidia.com/gpu.memory=81920
nvidia.com/gpu.product=NVIDIA-H100-80GB-HBM3
nvidia.com/mig.capable=true
nvidia.com/mig.strategy=single
```

Read the list from top to bottom. If a line is missing, do not edit the label by hand. The next discovery run would overwrite your edit anyway. Find out which discovery worker should have written the line, and check its logs. The PCI line proves the card is attached. The driver line proves the host driver is loaded. The count and memory lines describe the card the scheduler will see. If any line is missing, the matching discovery worker has not finished its job.

#### 2. Checking NFD worker probe freshness in logs

A label on a Node object does not show when it was last refreshed. After host maintenance or a kernel change, read the `nfd-worker` pod logs. They show the time of the last probe and how many labels changed. That time is the evidence you need to decide whether the labels describe the node as it is today.

```bash
# Check NFD worker probe timestamp and change count (untested here)
kubectl logs -n node-feature-discovery nfd-worker-gpu-node-03-x7q2n --tail=5
```

The output should look similar to this.

```text
I0812 11:00:02.771001       1 nfd-worker.go:451] labeling node "gpu-node-03" with feature labels
I0812 11:00:02.771312       1 nfd-worker.go:452] 42 label(s), 3 changed since last run
I0812 11:00:02.803009       1 nfd-worker.go:470] sending labeling request to nfd-master
```

A timestamp alone can mislead you. A recent probe that ran before a change still describes the old state. Compare the probe time with the time of the last maintenance event. Read the change count as well as the time. A probe that ran recently and changed nothing is fine after a routine restart. A probe that ran before the last maintenance window is the warning sign, because the labels predate the change.

#### 3. Auditing label consistency across a uniform node pool

In a uniform node pool, every worker should carry the same capability and MIG strategy labels. If one node drops a label after a partial reconfiguration, workloads quietly avoid that host, or fail on it. Loop across the peer nodes and look for missing MIG labels. The check is cheap, and it catches drift that no single-node check would show.

```bash
# Compare MIG discovery labels across peer nodes in the same pool (untested here)
for n in gpu-node-19 gpu-node-13; do
  echo "== $n =="
  kubectl get node "$n" --show-labels | tr ',' '\n' | grep 'nvidia.com/mig'
done
```

The output below shows drift, where `gpu-node-13` has lost its strategy label.

```text
== gpu-node-19 ==
nvidia.com/mig.capable=true
nvidia.com/mig.strategy=single
== gpu-node-13 ==
nvidia.com/mig.capable=true
```

Run this peer comparison whenever a node pool changes. Fix any node that differs from its peers before you return it to service.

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
| 7 | Forged service-class label | Tenant pods run on a pool they were not approved for. The Node shows a service-class label that no controller wrote. | **Label write-permission boundary.** Some account or container can patch Node objects. | Limit Node label writes to the named components. Audit who patched the label, and remove the forged value. |
| 8 | Hand-edited discovery label is overwritten | An operator sets a label by hand to fix a scheduling problem. The next discovery run removes it, and the pod is Pending again. | **Discovery ownership boundary.** Discovery workers own tier 1 labels. | Fix the cause in the hardware or the driver. Put any manual override in the separate override prefix, with an expiry. |
| 9 | Time-sliced node picked for latency-sensitive work | A latency-sensitive job shares a card with another job, and its response times vary. The product label shows the `-SHARED` suffix. | **Sharing-mode visibility boundary.** The suffix is the only sign of sharing, and the manifest did not check it. | Select on a product value or service class without `-SHARED`, or use a dedicated exclusive pool. |
| 10 | SKU-coupled manifests break when a pool retires | After a hardware retirement, 45 Deployments go Pending at once, even though 60 nodes remain. | **SKU coupling boundary.** Manifests name a physical model, so the scheduler has no match. | Move manifests to a service class. Change one controller mapping, not 45 manifests. |

Row 2 is a timeline problem. The probe ran at 08:40:11, the MIG change happened at 09:15, and no probe ran in between. The Node object kept describing the old layout. Row 3 is a consistency problem, where two peers in one pool disagree. Rows 2 and 3 are the first things to check after maintenance, because both point to labels that no longer match the node. When a GPU pod is Pending, check whether any node carries the required label before you change the workload. A label missing from every node is a discovery or publishing problem. A label present on some nodes and absent on others is a pool asymmetry problem, and it needs a different fix.

#### Common mistakes (part 6.8, failure table)

- Changing the workload selector before checking whether any node carries the label.
- Trusting a Running discovery pod without checking its last probe time.
- Using `mig.capable` as if it meant MIG slices exist.

#### Interview angles (part 6.8, failure table)

- "A GPU pod is Pending with 0/40 nodes available. What do you do?" Read the FailedScheduling event. Check whether any node carries the label. If none do, look at discovery and the service-class controller. Do not change the pod first.
- "How would you catch a silent misplacement?" Compare the discovery probe time with the last maintenance event. A probe that predates the change means the labels are stale.

### Hands-on lab

#### Venue and scope

You run this lab locally, with the Python standard library, using the simulation scripts in the handbook repository. The lab simulates NFD label generation for PCIe, CPU and kernel facts. It also simulates GFD label generation in exclusive, time-sliced and MIG modes. It tests the three-tier label model, the fleet refresh blast-radius calculator, node affinity scoring, and post-maintenance drift detection. The lab needs no GPU and no cluster. A passing run shows that the label rules behave as this part describes. It does not prove that your cluster publishes the same labels, so the live commands still matter.

#### Step 1: Run the self-checking NFD and GFD simulation

Run the lab from the handbook repository root. Its output shows whether each check passed.

```bash
python3 code/part11/nfd_and_gfd_lab.py
```

The output below shows what a passing run prints.

```text
=== Lab: Node Feature Discovery (NFD) and GPU Feature Discovery (GFD) ===
  [PASS] PCI vendor table maps 10de->NVIDIA, 1002->AMD, 8086->Intel, 1d0f->AWS
  [PASS] PCI class table maps 0302->3D controller (GPU) and 0300->VGA controller
  [PASS] NFD sets pci-0302_10de.present=true and pci-0300_1d0f.present=true
  [PASS] NFD sets pci-10de.present=true trigger label for GPU Operator
  [PASS] NFD sets CPU AVX512F, family 6, model id 85, and vendor Intel
  [PASS] NFD sets kernel-selinux.enabled=true and kernel-version.full=5.14.0-427.62.1.el9_4.x86_64
  [PASS] GFD Table 3-1 baseline sets count=4, product=A100-SXM4-40GB, memory=40537
  [PASS] GFD sets family=ampere, driver=525.105.17, cuda.runtime=12.2
  [PASS] GFD sets compute.major=8, compute.minor=0, machine=dgx-a100
  [PASS] GFD on gpu-node-03 sets NVIDIA-H100-80GB-HBM3, memory=81920, compute.major=9, driver=550.90.07
  [PASS] Time-slicing (replicas=8 on 10 GPUs) appends -SHARED and sets gpu.count=80
  [PASS] Single MIG strategy on 2 A100s (7x 1g.5gb) sets product=...-MIG-1g.5gb and gpu.count=14
  [PASS] Mixed MIG strategy publishes per-profile counts (mig-1g.5gb.count=2, mig-3g.20gb.count=1)
  [PASS] Combined MIG (2 slices) + Time-Slicing (2 replicas) appends -SHARED and exposes 4 units
  [PASS] nvidia.com/gpu.product is classified as discovered_fact for platform automation
  [PASS] gpu-validation is classified as lifecycle_assertion for admission and operations
  [PASS] gpu.platform.example/class is classified as service_class for workload manifests
  [PASS] Fleet refresh models 80 GPU nodes across 3 generations retiring 20 oldest nodes
  [PASS] Service-class abstraction reduces broken workload manifests from 45 to 0 (1 controller update)
  [PASS] 16 GB T4 node is rejected by required Gt 40000 MiB memory matchExpression
  [PASS] 40537 MiB Ampere A100 passes Gt 40000 MiB required term with preferred score 0
  [PASS] 81920 MiB Hopper H100 passes Gt 40000 MiB required term and gains preferred score +1
  [PASS] Pod missing nvidia.com/gpu Exists toleration is repelled by NoSchedule taint
  [PASS] Detects stale NFD/GFD probe when worker timestamp (08:40:11) precedes maintenance (09:15:00)
  [PASS] Detects pool asymmetry on gpu-node-13 (missing nvidia.com/mig.strategy) and blocks admission
  [PASS] Approves pool admission once post-maintenance probe (09:20:00) reconciles uniform labels

Summary: 26 passed, 0 failed out of 26 checks.
```

A passing run prints a PASS line for each check, then `Summary: 26 passed, 0 failed out of 26 checks`. The checks cover the vendor and class tables, the NFD trigger label, the GFD baseline for an A100 (count 4, product A100-SXM4-40GB, memory 40537), the H100 labels on gpu-node-03, the time-slicing and MIG counts, the three-tier classification, the 80-node fleet calculation, the affinity filter and score, the toleration check, and the drift detection for the 08:40:11 and 09:15 case.

### Exercises

The six exercises below reuse the lab functions with new inputs. Each asks you to compute or explain one thing. Use the input table as the source of truth, and check each answer against the lab output. If your answer and the lab output differ, the difference is usually in one input value.

1. Exercise 1 starts with an AWS EC2 GPU node that shows two PCIe display and accelerator devices in NFD. Use the lab's vendor and class tables to identify the class and vendor behind both labels in the table below. Then state which label an AMD Instinct GPU node publishes.
2. Exercise 2 tests GFD labels under single MIG. Generate the labels for the two-GPU A100 node in the input table. Compute the exact `nvidia.com/gpu.count`, `nvidia.com/gpu.product` and `nvidia.com/mig.strategy` labels.
3. Exercise 3 combines MIG with time-slicing. A single physical A100 GPU is split into two MIG instances, and each instance has two time-slicing replicas. Compute the resulting `nvidia.com/gpu.count`, `nvidia.com/gpu.replicas` and `nvidia.com/gpu.product` labels.
4. Exercise 4 covers nodeAffinity filtering and scoring. Use the affinity evaluation function with the memory threshold and Hopper preference in the input table. Determine the eligibility flag and score for the T4, A100 and H100 candidates.
5. Exercise 5 measures fleet refresh blast radius. How many application manifests break, and how many controller updates are needed, when the oldest A100-40GB pool is retired under direct SKU affinity? Run the same comparison under a governed service class.
6. Exercise 6 audits drift after maintenance. Use the drift detection function to explain why the node pool in the input table returns `safe_for_admission=False`. Then state which two conditions must change before admission can succeed.

| Exercise | Input parameters and code symbols |
|---|---|
| Exercise 1 | `feature.node.kubernetes.io/pci-0300_1d0f.present: "true"`, `feature.node.kubernetes.io/pci-0302_10de.present: "true"`, the PCI class and vendor name tables |
| Exercise 2 | 2 physical `A100-SXM4-40GB` GPUs, `mig_strategy="single"`, `single_mig_profile="1g.5gb"`, `single_mig_slices_per_gpu=7` |
| Exercise 3 | `physical_gpu_count=1`, `A100-SXM4-40GB`, `single_mig_slices_per_gpu=2`, `single_mig_profile="3g.20gb"`, `time_slicing_replicas=2` |
| Exercise 4 | `required_min_memory_mib=40000`, `preferred_families=("hopper",)`, `preferred_weight=1`, across a 16384 MiB Turing T4, a 40537 MiB Ampere A100 and an 81920 MiB Hopper H100 |
| Exercise 5 | An 80-node fleet (30 `NVIDIA-A100-80GB`, 30 `NVIDIA-H100-80GB-HBM3`, 20 `NVIDIA-A100-40GB`), 45 workload manifests, retiring the 20 `NVIDIA-A100-40GB` nodes |
| Exercise 6 | `last_probe_hhmmss="08:40:11"`, `last_maintenance_hhmmss="09:15:00"`, `gpu-node-13` missing `nvidia.com/mig.strategy` |

Use these inputs exactly as listed, so each exercise starts from the same values.

### Checkpoint questions (part 6.8)

<details>
<summary>**1. Why does a Kubernetes GPU platform need both Node Feature Discovery (NFD) and GPU Feature Discovery (GFD), in addition to the NVIDIA device plugin?**</summary>

Without NFD and GFD, you see only an integer count of healthy resources, such as `nvidia.com/gpu: 8`. The device plugin does not expose hardware attributes to the scheduler. NFD runs on every node and detects OS, CPU and raw PCIe facts, such as `feature.node.kubernetes.io/pci-0302_10de.present=true` and `pci-10de.present=true`, before a GPU driver is installed. Once the GPU Operator loads the driver, GFD queries NVML and publishes GPU-specific labels. Those include `nvidia.com/gpu.product`, `gpu.memory`, `gpu.compute.major`, `mig.strategy`, and `gpu.replicas`.
</details>

<details>
<summary>**2. In the NFD label `feature.node.kubernetes.io/pci-0302_10de.present: "true"`, what do 0302 and 10de mean, and how do they differ from `pci-0300_1d0f.present: "true"`?**</summary>

In the NFD naming convention, each code points to a PCIe device category or a hardware manufacturer. The code `0302` is the PCI device class for a 3D controller, and `10de` is the vendor ID for NVIDIA. By comparison, `1002` identifies AMD and `8086` identifies Intel. The code `0300` is the class for a VGA-compatible display controller, and `1d0f` is the vendor ID for Amazon Web Services on EC2 instances.
</details>

<details>
<summary>**3. What are the three tiers of node labels, and who is the authoritative writer and consumer of each tier?**</summary>

1. A discovered fact is a label such as `nvidia.com/gpu.product` or `feature.node.kubernetes.io/pci-10de.present`. NFD and GFD write it, and platform automation and diagnostics read it.
2. A lifecycle assertion is a label such as `gpu-validation=passed`. A platform validation controller writes it after the driver, runtime, plugin and workload checks succeed. Admission control reads it.
3. A service class is a label such as `gpu.platform.example/class=training-topology` or `inference-general`. Platform engineering writes it, and tenant workload manifests read it.
</details>

<details>
<summary>**4. Why is the GFD label `nvidia.com/gpu.product=NVIDIA-H100-80GB-HBM3` not enough proof that a node is ready to run production GPU workloads?**</summary>

That label is a point-in-time inventory observation. GFD wrote it when its last discovery probe ran. It does not prove that the host kernel driver is healthy now, or that the container runtime can inject `/dev/nvidia*` devices. It also does not show that the device plugin is registered, or that the validation workload (`GPU_NODE_VALIDATED`) succeeded after the latest maintenance event.
</details>

<details>
<summary>**5. How does GFD change `nvidia.com/gpu.product`, `nvidia.com/gpu.count`, and `nvidia.com/gpu.replicas` when time-slicing is on with `replicas: 8` on a node with 10 physical A100-SXM4-40GB GPUs?**</summary>

GFD appends the `-SHARED` suffix to the product label, so it reads `nvidia.com/gpu.product: A100-SXM4-40GB-SHARED`. It sets `nvidia.com/gpu.replicas: "8"`. It also multiplies `nvidia.com/gpu.count` to `"80"` across the ten physical GPUs, because eight replicas on each of ten GPUs gives 80.
</details>

<details>
<summary>**6. How can a workload make sure it gets an exclusive physical GPU and avoids a time-sliced node?**</summary>

The workload can select a `nvidia.com/gpu.product` value, or a platform service class, that does not carry the `-SHARED` suffix. The platform team can also set `renameByDefault: true` in the device plugin. Time-sliced GPUs are then advertised as `nvidia.com/gpu.shared`, and exclusive GPUs stay as `nvidia.com/gpu`.
</details>

<details>
<summary>**7. How do GFD labels differ between the single MIG strategy and the mixed MIG strategy on an A100 node?**</summary>

- Under the single MIG strategy (`nvidia.com/mig.strategy: single`), every GPU on the node is split the same way. Two A100s split into fourteen `1g.5gb` slices is one example. All slices are advertised as `nvidia.com/gpu`. `nvidia.com/gpu.count` reports `"14"`, and `nvidia.com/gpu.product` becomes `A100-SXM4-40GB-MIG-1g.5gb`.
- Under the mixed MIG strategy (`nvidia.com/mig.strategy: mixed`), slices are advertised under profile-specific resource names, such as `nvidia.com/mig-1g.5gb` and `nvidia.com/mig-4g.20gb`. GFD publishes a per-profile count label for each one, such as `nvidia.com/mig-1g.5gb.count: "2"`.
</details>

<details>
<summary>**8. What does `nvidia.com/mig.capable=true` on gpu-node-03 prove, and what does it NOT prove?**</summary>

The label proves only that the GPU architecture, such as Ampere A100 or Hopper H100, supports MIG partitioning. It does not prove that MIG mode is enabled on the node right now. It does not prove that a partition resource such as `nvidia.com/mig-1g.10gb` is allocatable.
</details>

<details>
<summary>**9. Why can a nodeSelector on `nvidia.com/gpu.memory: "40960"` cause unexpected Pending pods, even when 40 GB A100 or 80 GB H100 nodes are idle?**</summary>

Kubernetes nodeSelector matches label values as exact strings. On a 40 GB A100, GFD often reports usable framebuffer memory as `"40537"` MiB, not `"40960"` MiB. An 80 GB node reports `"81920"` MiB. An exact match on `"40960"` rejects both nodes. A nodeAffinity rule with `operator: Gt` and `values: ["40000"]` accepts both.
</details>

<details>
<summary>**10. In the nodeAffinity example, how does the scheduler combine the required rule (memory Gt 40000) with the preferred rule (family In hopper, weight 1)?**</summary>

In the Filter phase, the scheduler removes any node whose `nvidia.com/gpu.memory` label is 40000 MiB or less. That removes the 16 GB T4 nodes and keeps the 40537 MiB A100 and 81920 MiB H100 nodes. In the Score phase, it adds `weight: 1` to surviving nodes whose `nvidia.com/gpu.family` is `"hopper"`. The pod lands on an H100 if one is free. If every H100 is busy, it falls back to an A100.
</details>

<details>
<summary>**11. Why do taints and tolerations alone not steer a GPU pod onto a GPU node?**</summary>

A taint such as `nvidia.com/gpu=true:NoSchedule` repels pods that lack a matching toleration. A toleration removes that repulsion, so the pod may be considered on the tainted node. If you add only a toleration, the pod can still land on an untainted CPU node. To guarantee placement on a GPU node, the pod must also request `nvidia.com/gpu`, or set a node selector or affinity rule.
</details>

<details>
<summary>**12. In an 80-node fleet (30 A100-80GB, 30 H100, 20 A100-40GB) acquired over 18 months, what happens when the 20 oldest nodes are retired if workloads use a SKU-level nodeSelector, compared with a platform service class?**</summary>

If workloads hard-select `nvidia.com/gpu.product=NVIDIA-A100-40GB`, retiring those 20 nodes breaks every manifest that targets that SKU. Application teams must then edit and redeploy their YAML. If workloads target `gpu.platform.example/class=inference-general`, the change is one platform controller mapping. Retiring the 20 nodes and adding replacement hardware then needs zero application manifest changes.
</details>

<details>
<summary>**13. How do you prove from nfd-worker logs whether labels on gpu-node-19 are fresh or stale after a 09:15 MIG maintenance window?**</summary>

Read the probe timestamp in the `nfd-worker` pod logs. In the incident, the log showed `labeling node "gpu-node-19"` at 08:40:11, with `0 label(s) changed since last run`. That probe ran before the 09:15 maintenance change, so the labels in the Kubernetes API are stale.
</details>

<details>
<summary>**14. Why is stale discovery metadata dangerous, even when every discovery daemon on the node shows Running?**</summary>

Discovery daemons can show Running while they have not run again since a driver, GPU, or MIG change. The API server still holds labels that look valid but describe the earlier state. The scheduler trusts those labels and places pods on nodes whose hardware no longer matches the workload. That produces a silent misplacement.
</details>

<details>
<summary>**15. When `kubectl describe pod training-job-0` shows `0/40 nodes are available: 40 node(s) didn't match Pod's node affinity/selector`, is the cluster out of GPUs?**</summary>

No. When all 40 nodes fail the affinity or selector check, the scheduler rejects every node during label filtering. It never reaches the GPU capacity check. Either the `training-topology` service class was never applied to the 25 qualified nodes, or discovery validation removed the label.
</details>

<details>
<summary>**16. Why is per-node label asymmetry, such as gpu-node-19 having `nvidia.com/mig.strategy=single` while gpu-node-13 has only `nvidia.com/mig.capable=true`, often hidden until a rescheduling event?**</summary>

While gpu-node-19 has free capacity, pods that require `nvidia.com/mig.strategy=single` schedule onto it and succeed. The missing label on gpu-node-13 stays hidden. It appears only when gpu-node-19 fills up or drains, or when a pod that omits the strategy selector lands on gpu-node-13 and meets an unexpected partition state.
</details>

<details>
<summary>**17. Why must RBAC and admission control treat node capability labels as privileged security boundaries?**</summary>

Node labels control workload placement, tenant isolation, hardware licensing, and compliance pools. If a tenant or a compromised workload can change Node labels, it can steer unauthorized pods onto dedicated GPU pools. It can also fake `gpu-validation=passed`.
</details>

<details>
<summary>**18. What is the difference between `nvidia.com/cuda.driver-version.full` and `nvidia.com/cuda.runtime.version.full` in GFD labels?**</summary>

- `nvidia.com/cuda.driver-version.full` reports the exact version of the NVIDIA kernel driver on the worker node, such as `525.105.17` or `550.90.07`.
- `nvidia.com/cuda.runtime.version.full` reports the highest CUDA runtime version that the host driver supports natively, such as `12.2` or `12.4`. The host driver supports it without needing the `/usr/local/cuda/compat` forward-compatibility path.
</details>

<details>
<summary>**19. What do `nvidia.com/gpu.compute.major` and `nvidia.com/gpu.compute.minor` represent, and why would a vLLM deployment select on `compute.major: "8"` or higher?**</summary>

They represent the CUDA compute capability of the GPU architecture. Selecting a major version of 8 or higher means that workloads using Ampere or Hopper instructions, such as hardware BF16 tensor cores or FlashAttention-2 kernels, never land on older Volta or Turing GPUs. The table below lists the capability for each architecture.

| Architecture | Compute capability (major.minor) |
|---|---|
| Volta V100 | `7.0` |
| Turing T4 | `7.5` |
| Ampere A100 | `8.0` |
| Hopper H100 | `9.0` |
</details>

<details>
<summary>**20. What five operational practices prevent discovery drift from turning into a production outage?**</summary>

1. Alert whenever an NFD or GFD worker is absent, restarting in CrashLoopBackOff, or failing to update its Node object.
2. Continuously audit and diff the expected node-pool membership against the actual node labels, using `--show-labels`.
3. Re-run discovery and reconciliation explicitly after every maintenance operation that changes state, such as a driver upgrade, MIG change, or GPU replacement.
4. Gate production admission on a separate lifecycle assertion label, `gpu-validation=passed`. Never gate it on NodeReady or on raw product labels alone.
5. Record the observed labels and validation output next to the maintenance ticket, before the node returns to service.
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

#### Why ClusterPolicy status ready does not prove every node is healthy

Platform engineers often check the ClusterPolicy status after a rollout. Imagine the rollout finished on a Friday afternoon, and the status reads ready. It is tempting to assume the whole fleet is healthy. The top-level status only shows that the controller created its child DaemonSets and that reconciliation converged. It does not guarantee that every GPU worker in a 25-node pool has a working device plugin right now. The status is a summary, and it can be true while one node is in trouble.

```yaml
# kubectl get clusterpolicy cluster-policy -o yaml
apiVersion: nvidia.com/v1
kind: ClusterPolicy
metadata:
  name: cluster-policy
spec:
  driver: {enabled: true, version: "550.90.07"}
  toolkit: {enabled: true}
  operator: {defaultRuntime: containerd}
  daemonsets: {}
  dcgm: {}
  dcgmExporter: {}
  devicePlugin: {}
  gfd: {}
  nodeStatusExporter: {}
status:
  namespace: gpu-operator
  state: ready
  conditions:
  - type: Ready
    status: "True"
    reason: OperandsReady
    message: ""
    lastTransitionTime: "2026-11-11T09:00:00Z"
```

Compare that status with the live DaemonSet and pod output below. The driver and container toolkit DaemonSets show all 25 nodes ready. The device plugin DaemonSet is one node short, because one pod is stuck in a crash loop. A crash loop means the container starts, fails, and restarts again and again, with Kubernetes waiting a little longer between each try.

```text
$ kubectl get pods,daemonsets -n gpu-operator -o wide | grep -E 'driver|toolkit|device-plugin'
daemonset.apps/nvidia-driver-daemonset            25   25   25   25   25
daemonset.apps/nvidia-container-toolkit-daemonset 25   25   25   25   25
daemonset.apps/nvidia-device-plugin-daemonset      25   24   24   25   24
pod/nvidia-device-plugin-daemonset-h9x2q            0/1  CrashLoopBackOff  6   14m
```

Check that the desired, ready and available counts match for every DaemonSet. Compare them with the per-node allocatable GPU counts too. The DaemonSet columns describe the pods. The allocatable count shows what the scheduler can really use. You need both views to trust a node.

### 2. Intermediate: operand dependency ordering, init containers and the operator validator

Consider what happens when a new GPU node joins the cluster. Its deployment labels appear, and the node starts to receive DaemonSet pods. The operator does not run its steps one after another like a shell script. Kubernetes schedules every matching DaemonSet pod onto the node at about the same time. Without local ordering, the container toolkit pod could patch containerd before the kernel driver finished loading. The device plugin could then advertise GPUs before the runtime could inject them.

The operator enforces order on each node in two ways. It places gating init containers inside each DaemonSet pod. It also runs a dedicated validator pod with four stages. Think of the init containers as a lock on each door. The validator is the final inspection before the building opens to tenants.

#### 1. Container toolkit pod (driver-validation init container)

When the container toolkit DaemonSet lands on a GPU node, Kubernetes runs its `driver-validation` init container first. Until the NVIDIA kernel driver loads and responds on that host, the init container stays in `Init:0/1`. That blocks the main toolkit container. The `Init:0/1` status means zero of the one init containers have finished. After the driver check passes, the main container installs the toolkit binaries into `/usr/local/nvidia/toolkit`. It then writes a runtime drop-in configuration and signals containerd to reload. A drop-in is a small extra file that containerd reads on top of its main configuration, so the operator does not rewrite the whole file.

```text
$ kubectl logs -f -n gpu-operator nvidia-container-toolkit-daemonset-ffbk7
Defaulted container "nvidia-container-toolkit-ctr" out of: nvidia-container-toolkit-ctr, driver-validation (init)
...
time="2022-12-06T14:31:36Z" level=info msg="Installing NVIDIA container toolkit to '/usr/local/nvidia/toolkit'"
time="2022-12-06T14:31:36Z" level=info msg="Installing NVIDIA container toolkit config '/usr/local/nvidia/toolkit/.config/nvidia-container-runtime/config.toml'"
time="2022-12-06T14:31:36Z" level=info msg="Starting 'setup' for containerd"
time="2022-12-06T14:31:36Z" level=info msg="Loading config: /runtime/config-dir/nvidia-cri.toml"
```

The log shows two halves of the job. First the binaries land on the host. Then the runtime configuration is written and loaded. If you see the first line but never the last, the toolkit is stuck between the two steps, and the device plugin keeps waiting for it.

#### 2. Device plugin pod (toolkit-validation init container)

The device plugin pod follows the same pattern one layer up. Its init container, `toolkit-validation`, runs before `nvidia-device-plugin-ctr` starts. If the container toolkit has not finished configuring containerd, the plugin stays in `Init:0/1`. That keeps it from registering GPUs on a half-configured runtime. A plugin that registered too early would tell the scheduler that GPUs are free. The first pod to use one would then fail at container start.

Once `toolkit-validation` exits with zero, the plugin opens NVML and binds its socket under `/var/lib/kubelet/device-plugins/`. NVML, the NVIDIA Management Library, is the interface the plugin uses to ask the driver which GPUs exist and whether they are healthy. The socket is the local channel that kubelet uses to talk to the plugin. The plugin then logs `Registered device plugin for 'nvidia.com/gpu' with Kubelet`. That is the moment the node starts to advertise GPUs.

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

### 3. Advanced: driver containers, ownership models, rollout blast radius and the Network Operator handoff

The advanced layer starts with the part that surprises most people. Picture a Kubernetes engineer who has only used containers as isolated sandboxes. Someone tells them that a container on a GPU node loads a kernel module into the host kernel. The question is natural. How can a container install a Linux kernel module, when all containers on a node share the host kernel? The answer is that the driver DaemonSet pod is not an isolated application container. It is a privileged container that works on the host operating system. It mounts host kernel folders and loads kernel modules straight into the host.

#### How a driver container works on the host OS

The pod runs with `privileged: true`. It bind-mounts `/usr/src`, `/lib/modules`, `/run/nvidia` and `/dev` from the worker node. A bind mount makes a host folder appear at the same path inside the container. The container can then read the host's kernel headers and write the driver state where the rest of the stack expects it. Kernel headers are the definitions a module must match before it can build against one kernel.

There are two ways to get the driver in. In source-build mode, the container reads `uname -r` and finds `linux-headers-$(uname -r)`. It then compiles `nvidia.ko`, `nvidia-uvm.ko`, `nvidia-modeset.ko` and `nvidia-peermem.ko` with `gcc` and `make`. It loads them with `insmod` or `modprobe`. Now picture that work on a 500-node cluster. If every node compiles from source on every boot, all 500 download headers and run `gcc` at once. That is why production clusters set `driver.usePrecompiled: true`, to pull prebuilt, signed modules instead. A precompiled module is built ahead of time for a known kernel, so the node only has to load it.

Once the module loads and `/run/nvidia/driver` is filled, the container sleeps. The sleep keeps the pod alive. It also keeps the host modules owned by a running container that Kubernetes can see. During an upgrade, the pod terminates. Its shutdown trap runs `rmmod` to unload the modules from the host. A trap is a shell hook that runs when the process receives a stop signal. The trap runs these two commands, in this order.

```bash
# Executed inside the driver container during termination (untested here)
rmmod nvidia_uvm
rmmod nvidia
```

The order matters. The UVM module, which handles unified memory between CPU and GPU, depends on the core `nvidia` module, so it must go first.

An open handle blocks that unload. If a container that was not evicted, or a host monitoring daemon, still holds an open file descriptor to `/dev/nvidia*`, the kernel refuses `rmmod`. A file descriptor is the handle a process keeps on an open file. The error reads `Error: Module nvidia is in use`. The node then stays cordoned and stuck in its upgrade. An operator has to find the process with `lsof /dev/nvidia*` and stop it.

#### Choosing one ownership model per layer

Trouble starts when two owners touch the same driver. Suppose the base OS image pipeline and the GPU Operator both try to install or patch the NVIDIA driver on one host. Package upgrades and container restarts then overwrite each other. That can cause `Driver/library version mismatch` outages across nodes. Platform engineering must name one owner for the driver layer and one owner for the runtime layer. The owner is the single system allowed to change that layer. Everything else reads from it.

The table compares the three ownership models.

| Ownership model | Configuration (ClusterPolicy or Helm) | Best production fit | Main operational duty |
|---|---|---|---|
| **1. Operator-managed driver and runtime** | `driver.enabled: true`, `toolkit.enabled: true`, `nfd.enabled: true` | Cloud or bare-metal fleets where OS images do not include NVIDIA drivers. | Coordinate operator `driver.version` upgrades with kernel upgrades (`uname -r`) and Secure Boot MOK signing keys. |
| **2. Host-managed driver, operator-managed runtime (BCM 11 and DGX default)** | `driver.enabled: false`, `toolkit.enabled: true`, `nfd.enabled: true`. This is the default in BCM 11 `cm-kubernetes-setup` and is required on DGX OS images. | BCM 11, DGX OS, or AWS EKS and GKE accelerated images, where the golden OS image owns the driver. | The OS image pipeline owns driver patching and reboots. The GPU Operator reconciles the toolkit (through CDI or `/cm/local/apps/containerd/var/etc/conf.d/nvidia-cri.toml`), the device plugin, GFD and DCGM. |
| **3. Host-managed driver and runtime** | `driver.enabled: false`, `toolkit.enabled: false` | Strictly immutable OS appliances, where both the driver packages and the containerd drop-ins are in the host image. | Report host driver and runtime versions as node labels, so drift can be audited. |

Only the first model puts the driver under the operator. The second model is the default on BCM 11 and DGX OS, so there the OS image pipeline owns driver patching. The third model removes the operator from both layers. That suits an appliance that never changes its image in the field. Pick one model per cluster and write it down, because the upgrade runbook depends on knowing who touches the driver next.

#### Five readiness gates and the DriverOK fork

A node that reports NodeReady is not automatically ready for GPU work. Neither is a driver DaemonSet that shows Running. A driver container can sit in Running while it keeps retrying a failed `modprobe` in the background. Production platforms therefore enforce five readiness gates in order. A readiness gate is a check that must pass before the next layer is trusted. Only after the gates pass does the platform apply `gpu-validation=passed`, which admits tenant workloads.

| Readiness gate | What it verifies | Command and healthy evidence |
|---|---|---|
| **1. Infrastructure gate** | OS image, kernel (`uname -r`), Secure Boot MOK keys, registry mirror, and node-pool taints | The node boots into the expected kernel and carries the pool taint before workloads arrive. |
| **2. Driver gate (`DriverOK`)** | The `nvidia.ko` module is loaded, and NVML responds inside the driver container or on the host. | `kubectl exec -n gpu-operator nvidia-driver-daemonset-4k7pl -- nvidia-smi` exits with `0` and shows `Driver Version: 550.90.07`, `CUDA Version: 12.4`, `NVIDIA H100 80GB HBM3` on `00000000:65:00.0`, `34C`, `P0`, `118W / 700W`, and `0MiB / 81559MiB`. |
| **3. Runtime gate** | The container toolkit or CDI injects `/dev/nvidia0` and `libcuda.so.1` into containers. | A test container starts NVML without an `Unknown Error`. |
| **4. Kubernetes gate** | NFD and GFD labels (`nvidia.com/gpu.product`, `gpu.memory`), and `Allocatable: nvidia.com/gpu`. | The node advertises the expected GPU count and capability labels in the Kubernetes API. |
| **5. Acceptance gate** | End-to-end CUDA execution and telemetry checks. | `nvidia-operator-validator` logs `all validations are successful` (`GPU_OPERATOR_VALIDATED`), and DCGM passes. Only then is `gpu-validation=passed` applied. |

A failure at gate 2 blocks every gate after it, so start the investigation with the driver. A runtime gate cannot inject a device that the driver never loaded. A Kubernetes gate cannot advertise a GPU that NVML cannot see. When you triage a node, work down the table one row at a time, and stop at the first row that fails.

#### Blast radius (58 percent versus 5 percent) and rolling maintenance concurrency (32 versus 16 GPUs)

Two capacity models shape how you build GPU node pools and tune DaemonSet rolling upgrades. First, a driver update tested in a small canary pool bounds the blast radius of a bad kernel match. Blast radius is the share of capacity that one bad change can take offline. Second, sizing `maxUnavailable` on the driver DaemonSet keeps concurrent drains inside your spare inference headroom.

The table puts real fleet numbers on both models. The first row asks what a bad kernel does to the fleet. The second row asks how fast a rolling upgrade can go without eating into headroom.

| Rollout and capacity model | Input fleet parameters | Unsafe rollout outcome | Bounded safe rollout outcome |
|---|---|---|---|
| **1. Canary pool compared with an unpooled ClusterPolicy** | 60 GPU nodes in total. 35 nodes run the newer kernel `6.5.0-1015-aws`, which is not compatible with `nvcr.io/nvidia/driver:550.90.07-ubuntu22.04`. | Updating one global ClusterPolicy degrades 35 of 60 nodes, or 58.33 percent (about 58 percent), of cluster GPU capacity within minutes. | A 3-node canary pool caps the worst-case loss at 3 of 60, or 5.0 percent, and leaves 57 production nodes untouched. |
| **2. Driver DaemonSet `maxUnavailable` sizing** | 40 nodes with 8 GPUs each, so 320 GPUs in total. 6 minutes per node to drain, reload and validate. 292 GPUs must stay online, which leaves 28 GPUs of spare headroom. | `maxUnavailable: 4` runs 40 divided by 4, or 10 batches, at 6 minutes each. That is 60 minutes. It takes 4 times 8, or 32 GPUs, offline at once, which breaches the 28-GPU budget by 4 GPUs. | `maxUnavailable: 2` runs 40 divided by 2, or 20 batches, at 6 minutes each. That is 120 minutes. It takes 2 times 8, or 16 GPUs, offline at once, and leaves 12 GPUs of margin. |

Work through the second model step by step, and check each figure yourself. The fleet has 40 nodes with 8 GPUs each. That is 320 GPUs in total, and 292 must stay online, so the spare headroom is 28 GPUs. With `maxUnavailable: 4`, 4 times 8 is 32 GPUs offline at once. That breaches the budget by 4. With `maxUnavailable: 2`, 2 times 8 is 16 GPUs offline at once, which leaves 12 GPUs of margin.

The trade-off is time. A smaller number of nodes per batch is safer, but the rollout takes longer, because the batches run one after another. Operators often accept the longer window. A slow upgrade is an annoyance. A breached inference budget is an outage.

#### Handoff boundary: GPU Operator compared with the NVIDIA Network Operator (NicClusterPolicy)

The NVIDIA GPU Operator owns only the GPU compute stack on the worker node. When multi-node training or disaggregated inference needs InfiniBand, RoCE or GPUDirect RDMA over ConnectX adapters, a separate operator takes over the network fabric. InfiniBand and RoCE (RDMA over Converged Ethernet) are two high-speed network types between GPU nodes. ConnectX is the family of network adapters that carry them. GPUDirect RDMA lets the network card move data straight to GPU memory.

The BCM 11 manual pairs GPU Operator v26.3.3 with Network Operator 26.1.1. In that setup, the Network Operator reconciles a `NicClusterPolicy` custom resource. It manages MOFED drivers, SR-IOV virtual functions, Multus secondary network attachments, and RDMA device plugins. MOFED is the Mellanox OpenFabrics driver stack for these adapters. SR-IOV (single root I/O virtualization) splits one physical network card into several virtual functions that pods can use. Multus is a CNI plugin that attaches an extra network interface to a pod, beside its main one.

The table sets the two operators side by side.

| Architectural concern | NVIDIA GPU Operator (ClusterPolicy) | NVIDIA Network Operator (NicClusterPolicy) |
|---|---|---|
| **Host kernel driver managed** | NVIDIA GPU driver (`nvidia.ko`, `nvidia-uvm.ko`) | Mellanox OFED (MOFED) RDMA NIC driver (`mlx5_core`, `ib_uverbs`) and the peer-memory modules |
| **Kubernetes extended resource** | `nvidia.com/gpu` (or `nvidia.com/mig-*`) from the NVIDIA device plugin | RDMA device resources, such as `rdma/rdma_shared_device_a: 8`, or SR-IOV VF resources, from the RDMA or SR-IOV device plugin |
| **Container network and device wiring** | NVIDIA Container Toolkit or CDI (`/dev/nvidia*`, `libcuda.so.1`) | SR-IOV virtual function provisioning, plus a Multus CNI secondary interface that attaches an RDMA VF beside the normal `eth0` |
| **Primary failure symptom** | `Allocatable: nvidia.com/gpu` is 0 or absent, or `nvidia-smi` or `cuInit` fails | The pod gets its GPU (`nvidia-smi` passes), but `ibv_devinfo` shows no HCA or `PORT_DOWN`. NCCL then hangs or falls back to slow TCP sockets. |

Decide early which operator owns a failure, because you fix it in a different custom resource depending on the answer. A GPU missing from Allocatable is a GPU Operator problem. An allocated GPU with a dead RDMA port is a Network Operator problem. NCCL, the NVIDIA Collective Communications Library, moves data between GPUs during distributed training. It is the part that hangs or slows down when the network layer is broken.

### Commands and configurations that matter

#### 1. Installing a pinned GPU Operator release with Helm

Before you install or upgrade the GPU Operator in production, record the current state. Picture a change window on a Saturday night. Something goes wrong in the middle of the night, and the only way to answer "what changed" is to compare against a snapshot taken before the work began. That baseline lets you compare node labels, Helm releases and pod health after reconciliation. Then add the NVIDIA NGC Helm repository, and install one explicit, pinned chart version. Use a values file kept under version control. Pinning means you name the exact version, so a later install cannot pick up a newer chart by accident.

```bash
# 1. Capture pre-change cluster baseline (untested here)
mkdir -p gpu-operator-evidence
kubectl get nodes -o wide > gpu-operator-evidence/nodes-before.txt
helm list -A > gpu-operator-evidence/helm-before.txt
kubectl get pods -A -o wide > gpu-operator-evidence/pods-before.txt

# 2. Add NVIDIA Helm repo and list versions (untested here)
helm repo add nvidia https://helm.ngc.nvidia.com/nvidia
helm repo update
helm search repo nvidia/gpu-operator --versions | head -n 20

# 3. Install pinned GPU Operator release (untested here)
export GPU_OPERATOR_VERSION='v26.3.0'
helm upgrade --install gpu-operator nvidia/gpu-operator \
  --namespace gpu-operator --create-namespace \
  --version "$GPU_OPERATOR_VERSION" -f target-values.yaml \
  --wait --timeout 15m
```

The first step saves three files you can compare later. The second step asks Helm which versions exist, so you can choose one on purpose. The third step is the install. The `--wait` flag holds the command until the release reports its resources as ready. `--timeout 15m` sets how long it waits before giving up.

On a Base Command Manager cluster, the golden host image already provides the NVIDIA driver, and containerd lives under `/cm/local/apps/containerd/`. So you turn off the operator's driver container, and pass the custom runtime paths through Helm flags. Without those flags, the toolkit looks for containerd in its default location, finds nothing, and does not configure the right file.

```bash
# BCM 11 host-driver Helm installation with custom containerd paths (untested here)
helm install --wait -n gpu-operator --create-namespace \
  --version v26.3.0 \
  --set driver.enabled=false \
  --set toolkit.enabled=true \
  --set toolkit.env[0].name=CONTAINERD_CONFIG \
  --set toolkit.env[0].value=/cm/local/apps/containerd/var/etc/conf.d/nvidia-cri.toml \
  --set toolkit.env[1].name=RUNTIME_EXECUTABLE_PATH \
  --set toolkit.env[1].value=/cm/local/apps/containerd/current/bin/containerd \
  gpu-operator nvidia/gpu-operator
```

The two `toolkit.env` pairs point the toolkit at the containerd config file and the containerd binary. Read them as a map from the operator's expected paths to the paths on this cluster. If the map is wrong, the toolkit runs without errors and still configures the wrong file. That is one reason the validation steps later in this part matter.

#### 2. Configuring ClusterPolicy for sharing, MIG and driver upgrade policy

Instead of scattering settings across node scripts, you can declare precompiled drivers, GPUDirect RDMA peer memory, and automatic rolling driver drains in one manifest. Peer memory is memory that the network card can reach directly. The drain setting tells the operator how to empty a node before its driver changes. The same manifest also controls the device-plugin sharing ConfigMap. A ConfigMap is a Kubernetes object that holds configuration data. Here it holds named sharing profiles. The default profile is `sharing` in `gpu-sharing-config`. A single node can pick another profile with the label `nvidia.com/device-plugin.config=<key>`. The manifest also sets the cluster MIG strategy. MIG (Multi-Instance GPU) splits one supported GPU into isolated slices. The strategy decides how those slices are advertised to Kubernetes.

```yaml
# clusterpolicy-production-example.yaml (untested here)
apiVersion: nvidia.com/v1
kind: ClusterPolicy
metadata:
  name: gpu-cluster-policy
spec:
  driver:
    enabled: true
    version: "535.154.05"
    usePrecompiled: true
    rdma:
      enabled: true
      useHostMofed: false
    upgradePolicy:
      autoUpgrade: true
      maxParallelUpgrades: 5
      drain:
        enable: true
        force: true
        timeoutSeconds: 300
        deleteEmptyDir: true
  toolkit:
    enabled: true
  gfd:
    enabled: true
  devicePlugin:
    config:
      name: gpu-sharing-config
      default: sharing
  mig:
    strategy: mixed
  operator: {defaultRuntime: containerd}
  daemonsets: {}
  dcgm: {}
  dcgmExporter: {}
  nodeStatusExporter: {}
```

The `upgradePolicy` block controls how driver upgrades roll out across nodes. It decides how many nodes upgrade at the same time, and how each node is emptied first. Read it together with the `maxUnavailable` sizing from earlier, because both settings answer the same question from two directions. The `force` and `deleteEmptyDir` settings deserve a careful read. They let the drain remove pods that a cautious operator would rather handle by hand. Set them only after you know what will be removed.

#### 3. Validating operands, the operator validator init containers and Network Operator RDMA

Once Helm reports the release as deployed, walk the dependency chain from the bottom up. Check that DaemonSet replicas converge. Run `nvidia-smi` inside the driver container. Inspect all four init containers of the operator validator pod. Verify the RDMA port state if the Network Operator is active. An HCA (host channel adapter) is the InfiniBand network card in the host. Working from the bottom up matches the dependency order, so the first failing step tells you which layer to fix.

```bash
# 1. Check Helm status, ClusterPolicy, and DaemonSet READY == DESIRED (untested here)
helm status gpu-operator -n gpu-operator
kubectl get clusterpolicy
kubectl get pods,daemonsets -n gpu-operator -o wide

# 2. Verify the Driver Gate directly inside the driver container (untested here)
kubectl exec -n gpu-operator nvidia-driver-daemonset-4k7pl -- nvidia-smi

# 3. Inspect all 4 init containers and main container of nvidia-operator-validator (untested here)
kubectl logs -n gpu-operator -l app=nvidia-operator-validator -c driver-validation
kubectl logs -n gpu-operator -l app=nvidia-operator-validator -c toolkit-validation
kubectl logs -n gpu-operator -l app=nvidia-operator-validator -c cuda-validation
kubectl logs -n gpu-operator -l app=nvidia-operator-validator -c plugin-validation
kubectl logs -n gpu-operator -l app=nvidia-operator-validator -c nvidia-operator-validator

# 4. If using NVIDIA Network Operator for RDMA, verify allocatable RDMA and IB port state (untested here)
kubectl describe node gpu-node-04 | grep -A2 Allocatable | grep -i rdma
kubectl describe pod nccl-worker-2 | grep -i rdma
kubectl exec -it nccl-worker-2 -- ibv_devinfo
```

The first group checks the release and the objects. The second checks the driver gate directly. The third reads the logs of all five validator containers, which is the complete chain. The fourth step is needed only when RDMA is part of the design. Each line answers one question, so a failing line tells you which layer to look at next.

When the Network Operator has provisioned shared RDMA devices and the InfiniBand links are active, step 4 looks like this.

```text
  rdma/rdma_shared_device_a:  8
  rdma/rdma_shared_device_a:  1
hca_id: mlx5_0
    transport:          InfiniBand (0)
    fw_ver:              20.36.1010
    state:               PORT_ACTIVE (4)
```

The allocatable line says the node offers the device. The pod line says this pod received one. The `PORT_ACTIVE` state says the link is up and ready to carry traffic.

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
| 9 | Rollout takes a large share of headroom | A driver update with `maxUnavailable: 4` on 40 nodes takes 32 GPUs offline at once, which breaches a 28-GPU headroom budget. | **Rollout concurrency boundary.** The batch size is larger than the spare capacity allows. | Lower `maxUnavailable` to 2, which takes 16 GPUs offline at once. Accept the longer window, and check the headroom budget before each rollout. |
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

### Hands-on lab

#### Venue and scope

This lab runs locally with the Python standard library, so you need no GPU and no cluster. The simulation scripts are in the handbook repository. They simulate node deployment label reconciliation and the four-stage validator init-container state machine. They also compare ClusterPolicy readiness with DaemonSet readiness checks. Each simulation takes the same kind of inputs a real cluster shows, so the logic carries over to a live node. The lab also compares unpooled and canary blast radius, rolling driver upgrade concurrency against a headroom budget, and GPU Operator against Network Operator fault routing. The cluster Helm and kubectl commands in this part were not run on a live cluster. They are marked `(untested here)`.

#### Step 1: Run the self-checking GPU Operator lab

Run the lab from the handbook repository root. It checks its own results. The summary tells you whether everything passed.

```bash
python3 code/part11/gpu_operator_and_operands_lab.py
```

The output below shows what a passing run prints.

```text
=== Lab: GPU Operator Architecture and Node Operands ===
  [PASS] GPU Operator tracks 8 nvidia.com/gpu.deploy.* operand targeting labels
  [PASS] Nodes without pci-10de.present receive no nvidia.com/gpu.deploy.* labels
  [PASS] Operator-managed policy sets deploy.driver=true, deploy.container-toolkit=true, deploy.operator-validator=true
  [PASS] Host-managed driver policy (BCM/DGX default) sets deploy.driver=false and deploy.container-toolkit=true
  [PASS] All 4 validator init containers pass on node001 and log 'all validations are successful'
  [PASS] When driver gate fails, toolkit and device-plugin stay in Init:0/1 and validator stays in Init:0/4
  [PASS] When toolkit gate fails after driver succeeds, validator halts at Init:1/4 (toolkit-validation)
  [PASS] When CUDA sample fails (compute capability mismatch), validator halts at Init:2/4 (cuda-validation)
  [PASS] When device plugin fails registration, validator halts at Init:3/4 (plugin-validation)
  [PASS] ClusterPolicy.status.state can report 'ready' while 1 of 25 device-plugin pods is in CrashLoopBackOff (24/25)
  [PASS] 3-node canary pool with 3/3 driver, toolkit, and plugin DaemonSets is fully healthy
  [PASS] Unpooled ClusterPolicy update across 60 nodes with 35 on kernel 6.5.0-1015-aws degrades 58.33% (~58%) of fleet
  [PASS] 3-node canary pool caps blast radius at 5.0% (3/60) and leaves 57 production nodes untouched
  [PASS] maxUnavailable: 4 across 40 nodes runs 10 batches x 6 min = 60 minutes total
  [PASS] maxUnavailable: 4 takes 32 GPUs offline concurrently, exceeding the 28-GPU headroom budget by 4 GPUs
  [PASS] maxUnavailable: 2 across 40 nodes runs 20 batches x 6 min = 120 minutes total
  [PASS] maxUnavailable: 2 takes 16 GPUs offline concurrently, staying within the 28-GPU headroom budget (+12 margin)
  [PASS] Missing allocatable GPU or failed CUDA init routes to GPU Operator domain
  [PASS] Healthy GPU + missing rdma/rdma_shared_device_a routes to NVIDIA Network Operator (MOFED/RDMA plugin)
  [PASS] Allocated RDMA resource + ibv_devinfo PORT_DOWN routes to Network Operator SR-IOV/Multus/fabric layer
  [PASS] Allocatable GPU=8, CUDA init OK, rdma_shared_device_a=8, and PORT_ACTIVE (4) verifies both operators
  [PASS] Default ClusterPolicyConfig pins reviewed driver version 550.90.07
  [PASS] Default ClusterPolicyConfig enables usePrecompiled=True to avoid 500-node GCC compilation storms
  [PASS] All 8 operand deployment labels evaluate to 'true' when all operands are enabled
  [PASS] Exactly 7 operand deployment labels evaluate to 'true' when driver.enabled=false

Summary: 25 passed, 0 failed out of 25 checks.
```

A passing run prints PASS lines for its checks, and ends with `Summary: 25 passed, 0 failed out of 25 checks`. The checks cover the eight deployment labels, the driver-gate failure path (toolkit and plugin stay in `Init:0/1`, and the validator stays in `Init:0/4`), the validator halting at `Init:1/4`, `Init:2/4` and `Init:3/4`, the 24 of 25 ClusterPolicy case, the 3-node canary, the 58.33 percent and 5.0 percent blast radius, the `maxUnavailable` 4 and 2 timings, and the fault routing between the two operators. If one check fails, re-read the section that covers it. Do not trust the helper outputs until Step 1 passes.

### Exercises

1. Exercise 1 compares the deployment labels in two cases. Set `pci_10de_present` to `True`. Run the label helper once with `driver_enabled=True`, which is the operator-managed case. Run it again with `driver_enabled=False`, which is the case on a DGX or BCM 11 node. Which single label value changes between the two runs?
2. Exercise 2 finds the validator state when the CUDA sample fails. Use the validator helper with the inputs in the table below. Which `Init:X/4` state does it return, and which init container is the failing one?
3. Exercise 3 uses the blast radius calculator on the 60-node fleet in the table below. Work out the percentage of degraded capacity for an unpooled rollout. Then work out the same figure for a 3-node canary rollout. How many production nodes stay untouched?
4. Exercise 4 uses the upgrade window planner for the 40-node cluster in the table below. Run it with `maxUnavailable=4`, then `maxUnavailable=3`, then `maxUnavailable=2`. What are the batches and the wall-clock time for each setting? Which settings keep the rollout inside the headroom budget? Which is the largest integer that stays safe?
5. Exercise 5 explains why an alert on ClusterPolicy ready status alone misses the crash-looping device plugin pod. Use the policy comparison helper with the inputs below. Then write the DaemonSet metric condition that catches it.
6. Exercise 6 triages the multi-node PyTorch training pod in the table below. Use the fault classifier. Which owner operator does it name? When `ibv_devinfo` reports port down, which failing layer does it name?

| Exercise | Input parameters and code symbols |
|---|---|
| Exercise 1 | The deployment label helper, with `pci_10de_present=True`, and `driver_enabled=True` compared with `driver_enabled=False` |
| Exercise 2 | The validator helper, with `driver_module_loaded=True`, `nvml_healthy=True`, `toolkit_configured=True`, `cuda_sample_passed=False`, and `plugin_registered_and_allocatable=True` |
| Exercise 3 | The canary blast radius helper, with a 60-node fleet, 35 nodes on kernel `6.5.0-1015-aws`, and a 3-node canary pool |
| Exercise 4 | The upgrade window planner, with a 40-node cluster of 8 GPUs per node, 28 GPUs of spare headroom, 6 minutes per batch, and `maxUnavailable` set to 4, 3 and 2 |
| Exercise 5 | The policy comparison helper with 25, 25, 25 and 24 as the desired, ready, available and ready counts, for `pod/nvidia-device-plugin-daemonset-h9x2q` (6 restarts over 14 minutes) |
| Exercise 6 | The fault classifier, with pod `nccl-worker-2` on `gpu-node-04`, `Allocatable: nvidia.com/gpu: 8`, `rdma/rdma_shared_device_a: 8`, and `ibv_devinfo` showing `PORT_DOWN` |

### Checkpoint questions (part 6.9)

<details>
<summary>**1. Why is a Kubernetes operator controller better than a one-time host configuration script for managing GPU worker nodes?**</summary>

A one-time script makes one change at one point in time, and then it has no ongoing relationship with the node. If a GPU is replaced, the kernel is patched, or an autoscaler recreates the node, the script's changes drift without anyone noticing. The GPU Operator keeps watching the ClusterPolicy and the Node objects. It reconciles the driver, toolkit, device plugin, GFD, DCGM and validator operands whenever nodes join, reboot or recover.
</details>

<details>
<summary>**2. Why can ClusterPolicy status report ready while a GPU node cannot schedule GPU pods?**</summary>

The `ClusterPolicy` status `ready` reflects the controller's reconciliation of the desired Kubernetes objects. If you read only that field, you do not see live health on each worker. In the 25-node example, the device plugin DaemonSet shows 25 desired and 24 ready. The ClusterPolicy still reads ready, while `nvidia-device-plugin-daemonset-h9x2q` is stuck in a crash loop with six restarts over fourteen minutes.
</details>

<details>
<summary>**3. Which eight `nvidia.com/gpu.deploy.*` labels does the GPU Operator apply to nodes where NFD detects PCI vendor 10de?**</summary>

The controller writes eight node selector labels in the `nvidia.com/gpu.deploy.*` namespace.
- `nvidia.com/gpu.deploy.driver` and `nvidia.com/gpu.deploy.container-toolkit`.
- `nvidia.com/gpu.deploy.device-plugin` and `nvidia.com/gpu.deploy.gpu-feature-discovery`.
- `nvidia.com/gpu.deploy.dcgm` and `nvidia.com/gpu.deploy.dcgm-exporter`.
- `nvidia.com/gpu.deploy.node-status-exporter` and `nvidia.com/gpu.deploy.operator-validator`.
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
<summary>**6. Why do pod/nvidia-cuda-validator-9x2kq and pod/nvidia-device-plugin-validator-5crlc show READY 0/1 and STATUS Completed in a healthy gpu-operator namespace?**</summary>

They are one-shot validation pods. The third and fourth init containers of `nvidia-operator-validator` create them, and each one exits after its check. A validator pod that stays at `0/1 Running` or `Pending` for several minutes points to a hung or blocked validation step.
</details>

<details>
<summary>**7. How does a privileged driver container load an NVIDIA kernel module into the host OS, without SSH access?**</summary>

The driver DaemonSet pod runs with privileged permissions. It mounts the host's `/usr/src`, `/lib/modules`, `/run/nvidia` and `/dev` folders. It reads the host kernel version with `uname -r`, and then either compiles `nvidia.ko` with `gcc` or uses a precompiled module. Finally, it inserts the module into the host kernel with `insmod` or `modprobe`, and then enters a sleep loop to stay alive.
</details>

<details>
<summary>**8. Why should `driver.usePrecompiled: true` be enabled for a large cluster, such as one with 500 nodes?**</summary>

Without `usePrecompiled: true`, every node that boots or upgrades its driver container downloads kernel headers and compiles the module from source with `gcc`. If all the nodes do this at once, the network and CPU load becomes a storm, and boot times grow. Precompiled driver containers ship prebuilt kernel modules that match the OS and kernel release.
</details>

<details>
<summary>**9. What happens when a driver container terminates during an upgrade, and why does `rmmod nvidia` sometimes fail?**</summary>

During termination, the driver container runs `rmmod nvidia_uvm` and `rmmod nvidia` to unload the old kernel module from the host kernel. If a container that was not evicted, or a host monitoring daemon, still holds an open handle to `/dev/nvidia*`, the kernel refuses to unload the module with `Error: Module nvidia is in use`. The upgrade stalls on that node until you find the process with `lsof /dev/nvidia*` and stop it.
</details>

<details>
<summary>**10. What are the three ownership models for the GPU driver and container runtime, and why must you never allow two owners for one layer?**</summary>

1. **Operator-managed driver and runtime:** `driver.enabled: true` and `toolkit.enabled: true`. The GPU Operator manages both layers.
2. **Host-managed driver, operator-managed runtime:** `driver.enabled: false` and `toolkit.enabled: true`. This is the default on NVIDIA BCM 11 and on DGX OS images.
3. **Host-managed driver and runtime:** both settings are off in the operator, because the driver and runtime are baked into an immutable OS appliance.

Never allow two owners for one layer. When OS packages and operator containers both own a layer, they overwrite each other, and nobody can tell which one is in charge.
</details>

<details>
<summary>**11. What are the five sequential GPU node readiness gates?**</summary>

1. **Infrastructure gate:** the correct OS image, kernel policy, network, registry access and node-pool controls are in place.
2. **Driver gate:** the GPU is visible on PCIe, and `nvidia-smi` exits with zero against the driver interface.
3. **Runtime gate:** a test container receives `/dev/nvidia*` and driver libraries through the toolkit or CDI path.
4. **Kubernetes gate:** the discovery labels from NFD and GFD, and the device plugin's allocatable resources, match the intended service class.
5. **Acceptance gate:** scoped CUDA validation workloads and DCGM telemetry checks pass.
</details>

<details>
<summary>**12. How do you tell a driver gate failure from a runtime gate failure, using `nvidia-smi` error messages?**</summary>

- A driver or library version mismatch, or a module insertion error, returned by `kubectl exec -n gpu-operator nvidia-driver-daemonset-9xq2z -- nvidia-smi`, proves a driver gate failure on the host.
- If `nvidia-smi` succeeds inside the driver container on an H100 node, but `kubectl exec -it cuda-validation-pod -- nvidia-smi` returns `Failed to initialize NVML: Unknown Error` from a workload pod, that proves a runtime gate injection failure.
</details>

<details>
<summary>**13. In a 60-node GPU cluster where 35 nodes run a newer kernel (6.5.0-1015-aws), what is the blast radius of an incompatible driver update with one global ClusterPolicy, compared with a 3-node canary pool?**</summary>

With a single unpooled ClusterPolicy, the DaemonSet controller updates all matching nodes. That degrades 35 of 60 nodes, or 58.33 percent, of GPU capacity. With a 3-node canary pool, the failure stays within 3 of 60, or 5.0 percent, of capacity. Fifty-seven production nodes stay untouched.
</details>

<details>
<summary>**14. A 40-node cluster with 8 GPUs per node needs a driver DaemonSet upgrade, at 6 minutes per batch, while keeping 28 GPUs of inference headroom. Why is `maxUnavailable: 4` unsafe, and what happens with `maxUnavailable: 2`?**</summary>

- With `maxUnavailable: 4`, four nodes go offline at once. That removes 32 GPUs, across ten batches and 60 minutes. That is four GPUs over the 28-GPU headroom budget.
- With `maxUnavailable: 2`, two nodes go offline at once. That removes 16 GPUs, across twenty batches and 120 minutes. It leaves 12 GPUs inside the 28-GPU headroom budget.
</details>

<details>
<summary>**15. Why can every GPU operator pod on gpu-node-22 show 1/1 Running while the node still advertises zero allocatable GPUs?**</summary>

A Running status only shows that the container process is alive, so relying on it alone hides the failure. On gpu-node-22, the driver pod stayed Running after a failed kernel module load. The device plugin pod then logged `Unable to load NVML: could not communicate with driver`, and it never registered GPUs with kubelet. The gpu-node-014 case had the same effect, where capacity of 8 dropped to 0 allocatable GPUs.
</details>

<details>
<summary>**16. What does the validator error `CUDA error: no kernel image is available for execution on the device` in nvidia-cuda-validator-9x2kq mean?**</summary>

It means a compute-capability or binary compatibility mismatch. The CUDA sample or workload binary was built for a GPU architecture that does not match the GPU hardware or driver on the node.
</details>

<details>
<summary>**17. Why is the NVIDIA Network Operator a separate operator (NicClusterPolicy), rather than part of the GPU Operator?**</summary>

RDMA-capable NICs, such as ConnectX InfiniBand and RoCE adapters, need their own host driver stack, their own Kubernetes device plugins, and secondary network attachments through Multus CNI. The GPU Operator manages GPU drivers and GPU extended resources. The Network Operator manages MOFED, SR-IOV virtual functions, secondary networks, and RDMA resource advertisement.
</details>

<details>
<summary>**18. What is the three-step command sequence that verifies the Network Operator has exposed a working RDMA device to a pod (nccl-worker-2 on gpu-node-04)?**</summary>

1. Run `kubectl describe node gpu-node-04 | grep -A2 Allocatable | grep -i rdma` to verify that eight shared RDMA devices are allocatable on the node.
2. Run `kubectl describe pod nccl-worker-2 | grep -i rdma` to verify that one shared RDMA device was allocated to the pod.
3. Run `kubectl exec -it nccl-worker-2 -- ibv_devinfo` to verify `hca_id: mlx5_0`, the InfiniBand transport, the firmware version, and the `PORT_ACTIVE` state inside the container.
</details>

<details>
<summary>**19. On a BCM 11 cluster, where does containerd keep its NVIDIA CRI drop-in config and binary, and how is the path passed to the GPU Operator Helm chart?**</summary>

On BCM 11, containerd keeps its drop-in config at `/cm/local/apps/containerd/var/etc/conf.d/nvidia-cri.toml`, and its binary at `/cm/local/apps/containerd/current/bin/containerd`. You pass these paths to Helm with `toolkit.env` overrides for `CONTAINERD_CONFIG` and `RUNTIME_EXECUTABLE_PATH`.
</details>

<details>
<summary>**20. Why should you never delete all GPU operator operand pods at once when you troubleshoot a node failure?**</summary>

Deleting all operands at once erases the logs and the init-container ordering evidence. You need that evidence to see which boundary failed first across the driver, toolkit and plugin validation. Deleting driver pods on healthy nodes also triggers disruptive kernel module unloads on active workloads.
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

### 1. Basics: defining the platform boundary and treating Helm values as a governed interface

Picture an engineer who tests the GPU Operator in a lab. They run a one-line install with default settings, and on one disposable node everything seems to work. Move the same command to a production fleet, and the defaults can cause real outages. The operator may overwrite host runtime settings. It may try to compile kernel drivers on a hardened OS image that has no compiler. During a cluster recovery, it may pull images from public registries through a throttled NAT gateway. A NAT gateway is the network device that lets private machines reach the internet. A throttled one slows every pull down.

Think of the values file as a contract between your team and the operator. Each line says what the operator may do on your hardware. For example, it may load a driver, change containerd, or set a sharing mode. A default is just a line you did not write yet. When a default is wrong for your fleet, the cost shows up later, on the node that happened to be installed last.

Keep the Helm values file in Git and review every change to it. Git keeps the version history, so every value traces back to a person and a reason. Before anyone writes the file, the infrastructure, security and operations teams settle six ownership questions. Then every change flows through an eight-stage install and verification pipeline. The flowchart shows that pipeline, from qualification to admission into production.

```mermaid
flowchart TD
    Qualify["1. Qualify Nodes & Compatibility Set"] -->|"Kernel/OS/Runtime matrix verified"| Ownership["2. Settle 6 Ownership Decisions"]
    Ownership -->|"Driver & runtime owners documented"| Policy["3. Review Security, Registry & Node Scope"]
    Policy -->|"RBAC, air-gap mirror, taints approved"| Render["4. Render & Diff Pinned Configuration (helm template)"]
    Render -->|"Reviewed in Git (ArgoCD / Flux)"| Reconcile["5. Install & Reconcile on Canary Pool"]
    Reconcile --> Ready{"6. All Operands Ready? (ClusterPolicy & DaemonSets)"}
    Ready -->|"No (e.g. gpu-node-04 CrashLoopBackOff)"| Diagnose["Diagnose First Failed Operand (preserve evidence)"]
    Diagnose --> Reconcile
    Ready -->|"Yes (desired == ready on all canary nodes)"| Accept["7. Execute 7-Criterion Acceptance Suite"]
    Accept -->|"UUID-matched workload + DCGM + reboot test pass"| Operate["8. Admit Node Pool into Production Service"]
```

Read the flowchart as a set of gates. Each box must finish before the arrow leads on. The one loop sends you back to diagnose, not forward. A failed readiness check sends you back to find the first failed operand, with the evidence kept. Keeping the evidence means you do not delete the pod or the release. The logs that explain the failure live in them.

#### Six ownership decisions that shape the architecture

Before you write a values file, platform engineering, OS engineering and security teams should answer six boundary questions in writing. If a domain stays ambiguous, an ownership clash is likely during node boot or chart upgrades. An ownership clash means two systems both think they control one layer, and each changes it in a different direction.

| Ownership domain | Questions to settle before deployment | Failure if left ambiguous |
|---|---|---|
| **1. Driver ownership** | Is `nvidia.ko` built into a golden OS image (`driver.enabled: false`), installed by host automation, or managed by the GPU Operator (`driver.enabled: true`, `usePrecompiled: true`)? Who signs the modules for UEFI Secure Boot? | Two owners. The operator driver container overwrites host-installed modules or clashes with them (`Driver/library version mismatch`). |
| **2. Runtime ownership** | Does the base OS image set up containerd or CRI-O? Or does the operator toolkit DaemonSet (`toolkit.enabled: true`) patch `CONTAINERD_CONFIG` and enable CDI? Which RuntimeClass handler names are published? | The toolkit patches `/etc/containerd/config.toml`, while the distribution's containerd reads `/cm/local/apps/containerd/var/etc/conf.d/nvidia-cri.toml` or a cloud-specific path. |
| **3. Node scope** | Which dedicated GPU pools are eligible? How do NFD and GFD labels, node selectors, taints (`nvidia.com/gpu=present:NoSchedule`) and admission webhooks keep operands off CPU-only pools? | A global ClusterPolicy change pushes an incompatible driver to every pool at once. |
| **4. Image supply chain** | Which internal registry mirror is authoritative? Are all operator and operand images (`driver`, `container-toolkit`, `k8s-device-plugin`, `dcgm-exporter`, `k8s-mig-manager`) mirrored, scanned and signed? | Node recovery stalls in ImagePullBackOff during an external registry outage or a firewall change. |
| **5. Sharing policy** | Which pools run full exclusive GPUs, which run MIG (`single` or `mixed`), and which allow time-slicing (`replicas: 8` or `10`)? | Latency-sensitive inference lands on a time-sliced pool with no memory isolation, and suffers out-of-memory errors or jitter. |
| **6. Operations and escalation** | Which team owns the Git-controlled values file, the compatibility matrix, alert triage, drain windows, and vendor support escalation (NVIDIA AI Enterprise, `NVAIE`)? | Responders delete DaemonSets or run `helm rollback` without checking the host kernel state. |

The first two rows cover the two layers the operator can touch on a host. Most painful incidents in this area start with one team that assumed the other team owned one of those layers. A practical way to run the review is to read each question aloud with the people who will be paged. If the platform team says the operator owns the driver, but the OS team says the golden image already has it, you have found the clash before any node was touched. Write the answer in the same Git repository as the values file. A decision that lives only in a meeting note is forgotten at the next upgrade.

#### Why Helm reporting deployed is not the acceptance gate

A common mistake is to open a node pool to user traffic as soon as the Helm command exits with zero. Suppose you run a pinned Helm install on a 6-node canary pool. Helm waits only on the top-level objects. It checks the operator controller Deployment, not the child DaemonSets that run on each worker. The controller is up, so Helm is satisfied. The work on each GPU node has not been checked yet.

```text
$ helm install gpu-operator nvidia/gpu-operator \
    --namespace gpu-operator --create-namespace \
    --version 24.9.1 -f canary-values.yaml --wait --timeout 15m
NAME: gpu-operator
LAST DEPLOYED: Tue Aug  4 09:12:03 2026
NAMESPACE: gpu-operator
STATUS: deployed
REVISION: 1
```

Helm reports deployed for revision 1. A team that stops here and opens the pool walks into an outage. The ClusterPolicy and the operand pods show the real state, so read those next.

```text
$ kubectl get clusterpolicy cluster-policy -o jsonpath='{.status.state}{"\n"}'
notReady

$ kubectl get pods -n gpu-operator -o wide | grep -v Running
NAME                                          READY   STATUS             RESTARTS   NODE
nvidia-driver-daemonset-7q2kd                 0/1     CrashLoopBackOff   5          gpu-node-04
```

Five of the 6 canary nodes succeeded. `gpu-node-04` is stuck in CrashLoopBackOff with 5 restarts. The logs from the previous container run on that node show the host difference. The `--previous` flag asks for the logs of the last run before the current restart. That is where the failure reason lives.

```text
$ kubectl logs -n gpu-operator nvidia-driver-daemonset-7q2kd --previous | tail -5
Stopping NVIDIA persistence daemon...
Unloading NVIDIA driver kernel modules...
modprobe: ERROR: could not insert 'nvidia': Key was rejected by service
mount: /run/nvidia/driver/usr/src/nvidia-535.129.03: No such file or directory
Failed to install the kernel module through DKMS
```

The logs point at Secure Boot. Node `gpu-node-04` had UEFI Secure Boot enabled, and the Machine Owner Key (MOK) was not enrolled for the driver module. The other 5 canary nodes had matching keys in their firmware. Because the team inspected the first failed operand instead of deleting the Helm release, they found the per-node drift at once. Deleting the release would have erased this evidence and made the search much longer.

Secure Boot is a firmware feature. It refuses to load kernel code unless the code carries a valid signature. The driver module is built for one kernel and then signed. The signing key must be enrolled in the firmware database that the node trusts. MOK is the list that lets an administrator add their own key next to the vendor keys. When one node has a different MOK list from its peers, the same driver image loads on five nodes and fails on the sixth. The fix is a key enrollment on that one node, followed by a reconcile. It is not a change to the chart.

#### Common mistakes (part 6.10, basics)

- Treating Helm deployed as proof that the pool works.
- Deleting the failing release or pod before collecting its logs.
- Letting teams assume that another team owns the driver or the runtime.

#### Interview angles (part 6.10, basics)

- "Helm says deployed. Can you open the pool?" No. Check the ClusterPolicy state, the operand pods, and allocatable GPUs on every node in the pool first.
- "Why does one node fail when the same image works on five others?" Compare the host state of that node with its peers. Secure Boot and MOK drift is a common cause.

### 2. Intermediate: the seven-criterion production acceptance contract

If you trust pod readiness probes alone, you will miss real failures in the GPU stack. A readiness probe asks whether a container answers its own health check. That says little about the GPU. A device plugin container can be Running while kubelet shows zero allocatable GPUs. A telemetry exporter can stay Running after a driver restart, and still return zero metric series to Prometheus. Prometheus is the metrics database that scrapes and stores those numbers. Admit a pool without end-to-end checks, and workloads either fail at runtime or run with no metrics at all. End to end means the check runs a real GPU workload from start to finish, the way a tenant's job would.

Before a new or upgraded GPU pool is marked eligible for production, it must pass all seven acceptance criteria. Automation should apply the validation label and uncordon the nodes only after every check passes.

| Acceptance criterion | Verification command | Required passing evidence | What a failure isolates |
|---|---|---|---|
| **1. Host GPU detection and driver health** | `kubectl get clusterpolicy`, and `nvidia-smi` inside the driver container or on the host | `status.state: ready`, and `nvidia-smi` exits with `0` on every node in the pool | PCIe hardware, the kernel interface, or Secure Boot signing (`Key was rejected by service`) |
| **2. Runtime sandbox creation and CUDA init** | `kubectl apply -f gpu-validate.yaml` | The container moves from Pending to ContainerCreating to Running to Succeeded, with no OCI hook errors | containerd `config.toml`, the RuntimeClass, or the CDI file `/var/run/cdi/nvidia.yaml` (`/run/nvidia/driver/dev/nvidia0: no such file`) |
| **3. Device plugin and kubelet allocatable count** | `kubectl get node gpu-node-04 -o jsonpath='{.status.capacity.nvidia\.com/gpu}{" capacity / "}{.status.allocatable.nvidia\.com/gpu}{" allocatable\n"}'` | `8 capacity / 8 allocatable`, matching the physical or MIG layout on every node | The device plugin's NVML start-up, or its kubelet gRPC registration |
| **4. Capability labels and taint enforcement** | `kubectl get node gpu-node-04 --show-labels`, and `kubectl describe node` | The expected NFD and GFD labels, the service class, and the `nvidia.com/gpu=present:NoSchedule` taint are present | An NFD or GFD worker failure, or a missing pool taint |
| **5. Scheduled workload functional test** | `kubectl logs gpu-validate-node04` | Prints `GPU 0: NVIDIA H100 80GB HBM3 (UUID: GPU-3a91...)` and `CUDA_VALIDATED` | Driver-to-container library compatibility, or a compute capability mismatch |
| **6. DCGM telemetry and UUID identity match** | `curl -s http://dcgm-exporter.gpu-operator:9400/metrics \| grep 'DCGM_FI_DEV_GPU_UTIL{.*gpu_node04'` | `DCGM_FI_DEV_GPU_UTIL{gpu="0",UUID="GPU-3a91...",node="gpu-node-04"} 97`, with the same UUID as the workload | `dcgm-exporter` lost its host NVML socket (0 series returned, even with `1/1 Running`), or a MIG UUID is attributed to the wrong device |
| **7. Drain, reboot and return-to-service resilience** | `kubectl drain`, a host reboot, then wait for reconciliation | The node reboots, reloads the driver, toolkit and plugin on its own, and passes criteria 1 to 6 again without SSH repair | A driver that does not persist across reboots, a missing precompiled image in the mirror, or a boot race condition |

The table is the contract. Each row is one check, one command that runs it, one piece of evidence that proves it passed, and one boundary that a failure points to. The last column matters most during an incident. If criterion 3 fails, the question is about the device plugin and kubelet. You do not need to re-check the hardware first.

> **DCGM exporter 4.9.0 version note.** Version 4.9.0 of the exporter, released 2026-11-06, renamed many default metrics and changed some units. For example, `DCGM_FI_DEV_GPU_UTIL` (percent) became `DCGM_FI_DEV_GPU_UTIL_RATIO` (0 to 1), and `DCGM_FI_DEV_FB_USED` (MiB) became `DCGM_FI_DEV_FB_USED_BYTES`. The metric names in this part are the 4.8.x names. On a 4.9.0 exporter, use the rename table in the operations part of the handbook, and change thresholds together with the unit.

Criteria 5 and 6 work as a pair. The workload log names the GPU and its UUID. The metric on port 9400 must carry the same UUID. The UUID is the unique hardware identifier of one GPU. It is the only reliable way to match a workload to its telemetry when several GPUs sit on one host.

```text
$ kubectl logs gpu-validate-node04
GPU 0: NVIDIA H100 80GB HBM3 (UUID: GPU-3a91...)
CUDA_VALIDATED

$ curl -s http://dcgm-exporter.gpu-operator:9400/metrics | grep 'DCGM_FI_DEV_GPU_UTIL{.*gpu_node04'
DCGM_FI_DEV_GPU_UTIL{gpu="0",UUID="GPU-3a91...",node="gpu-node-04"} 97
```

A running exporter pod proves very little. When the driver container restarts on a node, the exporter pod can keep running while it returns zero utilization series. Its connection to NVML dropped. On multi-GPU or MIG hosts, matching the exact UUID proves the monitoring pipeline credits utilization to the right device. MIG splits one card into smaller slices, and each slice has its own identity. So the UUID check must name the slice, not just the card. Treat the UUID match as the proof, not the pod status.

When you run this check by hand, read the two outputs side by side. First, confirm that the validation log names a GPU and prints `CUDA_VALIDATED`. Then confirm that the metric line carries the same UUID with a value above zero. A utilization of zero on a validation job that just ran is also suspicious, because the job was busy for at least a short time. If either output is missing, do not accept the pool. Do not assume the dashboard will fill in later.

#### Common mistakes (part 6.10, acceptance)

- Accepting a pool because its pods are Running.
- Matching metric series by node name only, not by UUID.
- Checking the exporter once, then assuming it stays healthy after a driver restart.

#### Interview angles (part 6.10, acceptance)

- "What is the difference between a Running exporter and a working exporter?" A working exporter returns non-zero series for the right UUID. A Running exporter can return nothing.
- "Which criterion catches a node that has the GPUs but advertises none?" Criterion 3, the allocatable count, which comes from the device plugin registering with kubelet.

### 3. Advanced: staged canary upgrades, progressive batch sizing and why Helm rollback is not enough

Upgrading a live GPU fleet changes the kernel module, the runtime hooks, the device plugin and the firmware interfaces in one step. If you push that to every node at once, one hardware quirk can take down the whole cluster. When an upgrade fails, a Helm rollback can also leave worker nodes with zero allocatable GPUs. Think of the upgrade as a stack of layers that must move together. A rollback moves only the top layer back. The layers underneath stay in their new state.

Treat every upgrade as a change to six surfaces at once. Each surface has its own failure boundary and its own recovery step. Read the rows from top to bottom, because the lower layers depend on the upper ones being in a known state.

| Change surface | Main failure boundary to validate | Recovery mechanism |
|---|---|---|
| **1. Kernel or OS node image** | Driver module build or load (the `uname -r` interface), and Secure Boot | Boot back into the archived known-good node image |
| **2. NVIDIA driver** | Device startup (`RmInitAdapter`), CUDA compatibility, GPU reset | Restore the matching kernel and driver image. `helm rollback` does not unload a kernel module. |
| **3. Container runtime and toolkit** | CDI `/var/run/cdi/nvidia.yaml`, or the containerd runtime handler during sandbox creation | Test with a freshly created GPU pod, because running pods skip sandbox creation. |
| **4. GPU Operator chart and ClusterPolicy** | CRD schema, operand DaemonSet selectors, and init-container order | `helm rollback` to the pinned revision, but only when the host driver and kernel state still match. |
| **5. Kubernetes and kubelet** | Device plugin socket registration (`/var/lib/kubelet/device-plugins/`) and allocatable patching | Compare kubelet logs and node status with an untouched peer pool. |
| **6. GPU and switch firmware, and BIOS** | PCIe enumeration, NVLink and NVSwitch training, thermal and power caps | The hardware maintenance runbook, which often needs a full power cycle. |

The recovery column differs from row to row. For the driver, a Helm rollback is not enough, because it does not unload a kernel module. The fix is a host-level recovery, which is a different kind of action from a chart change. The sixth row needs a person with a runbook, and sometimes a physical power cycle. No Helm command can replace that. The flowchart shows the canary sequence, from archiving the baseline to the rollback path.

```mermaid
flowchart LR
    Base["1. Archive Baseline (helm-history-before, values-before, canary-before)"] --> Drain["2. Cordon & Drain Canary (--ignore-daemonsets --grace-period=120)"]
    Drain --> Upg["3. Version-Pinned Upgrade (24.6.0 rev 1 -> 24.9.1 rev 2)"]
    Upg --> Val["4. Validate Operands, Allocatable == 8, GPU_UPGRADE_VALIDATED, DCGM, 0 Xids"]
    Val --> Gate{"5. Every Gate Passed?"}
    Gate -->|"Yes"| Wave["6. Progressive Rollout Waves (8 -> 12 -> 24 -> 76 nodes) with Per-Batch Gate"]
    Gate -->|"No"| RB["7. Execute helm rollback gpu-operator 1"]
    RB --> Recheck{"8. Recheck Gate: Did Allocatable == 8 & Workload Recover?"}
    Recheck -->|"Yes"| Clean["Restore & Review"]
    Recheck -->|"No (Allocatable == 0: Host State Diverged)"| Esc["Keep Node Cordoned: Revert Host Driver/Image & Escalate"]
```

Pay closest attention to the Recheck branch. A rollback is not finished until the node passes it. The rollback box alone looks like a happy ending. The diagram keeps going, because the node is not safe until the allocatable count and a fresh workload agree.

#### Sizing the canary and progressive rollout batches

Picking one arbitrary canary node misses hardware differences across a large fleet. Clusters are rarely built from one manufacturing lot. Different procurement batches can carry slightly different BIOS settings or GPU VBIOS revisions. Suppose your canary covers only one batch. A firmware problem in another batch then escapes into the main rollout.

To bound the blast radius while testing every hardware generation, pick at least two canary nodes from every procurement batch. Two nodes per batch let operators tell an isolated hardware fault on one server from a systematic driver regression. An isolated fault appears on one machine only. A regression appears on every node that runs the new driver. After the canary passes its observation window, expand in progressive waves. Each wave has its own gate.

Work the numbers for the 120-node fleet yourself. At 8 GPUs per node, the fleet holds 960 GPUs. Wave 2 covers 24 nodes and 192 GPUs. If a batch-specific BIOS bug stops the rollout there, the blast radius is 192 of 960 GPUs, or 20 percent. That is the largest share of capacity that one bad batch can take offline before the gate stops the rollout.

The reasoning works the other way too. A bug that affects only one batch might never appear in the canary, because the canary nodes come from other batches. The first wave that reaches the bad batch exposes it. That is why the waves double instead of jumping to the whole fleet. Each doubling keeps the cost of a surprise bounded. Each gate asks whether the nodes in the new wave behaved like the nodes before them.

| Rollout stage | Node count | GPU count (8 GPUs per node) | Share of the 120-node (960-GPU) fleet | Purpose and blast radius bound |
|---|---|---|---|---|
| **Fleet baseline** | 120 nodes (4 batches of 30) | 960 GPUs | 120 of 120 nodes | The full cluster, across 4 procurement batches. |
| **Step 1: representative canary** | 8 nodes (2 per batch across 4 batches) | 64 GPUs | About 7 percent | Tests every BIOS and VBIOS batch with 2 nodes each, so one server defect is not confused with a software bug. |
| **Step 2: Wave 1 (after the canary)** | 12 nodes | 96 GPUs | 10 percent | Shows scheduler or registry contention, and keeps 90 percent of fleet capacity untouched. |
| **Step 3: Wave 2 (doubled)** | 24 nodes | 192 GPUs (24 times 8) | 20 percent | If a batch-specific BIOS bug stops the rollout here, the maximum blast radius is 192 of 960 GPUs (20 percent). |
| **Step 4: Wave 3 (remaining)** | 76 nodes (8 + 12 + 24 + 76 = 120) | 608 GPUs (64 + 96 + 192 + 608 = 960) | The remaining 76 nodes | Completes the upgrade after three clean observation windows. |

Use this table as the plan. Each wave must clear its gate before the next one starts. Read the share column as a budget. Each wave spends a bigger slice of the fleet, and each gate decides whether the next slice may be spent.

#### Why Helm rollback can succeed while the node stays broken

A dangerous failure happens when a canary upgrade fails its gate, and the operator runs a Helm rollback. Helm prints success, so the operator or the pipeline may think the cluster is healthy again. If the pipeline then uncordons the canary node, every new pod on that node fails. The success message is true for what Helm touched. It says nothing about the kernel module that the newer chart left on the host.

```text
$ helm history gpu-operator -n gpu-operator
REVISION  UPDATED                   STATUS      CHART               DESCRIPTION
1         Mon Jul 21 10:02:11 2026  superseded  gpu-operator-24.6.0 Install complete
2         Tue Aug 12 09:14:44 2026  deployed    gpu-operator-24.9.1 Upgrade complete

$ helm rollback gpu-operator 1 --namespace gpu-operator --wait --timeout 20m
Rollback was a success! Happy Helming!

$ kubectl get node "$CANARY_NODE" -o jsonpath='{.status.allocatable.nvidia\.com/gpu}{"\n"}'
0
```

The allocatable GPU count still reads zero, even though Helm said the rollback worked. A Helm rollback reverts only Kubernetes API objects, such as the ClusterPolicy, the DaemonSet templates and ConfigMaps. When the newer operator chart ran on the canary node, it loaded a newer kernel module or changed host runtime state. The older user-space device plugin cannot talk to that newer kernel module, or a stuck module stayed in memory. User space is the layer where the device plugin and your applications run. A version mismatch between it and the kernel module breaks the link between them.

So every rollback needs a Recheck gate before the node returns to service. First, check that the allocatable GPU count is back at the archived baseline of 8. Then run the validation pod again, and confirm that it prints the validation marker. If allocatable GPUs still read zero, keep the canary node cordoned. Restore the host state with a reboot or an image rollback. The Recheck gate is a short checklist. Its job is to stop the pipeline from trusting the Helm message alone.

Picture an automated job that runs `helm rollback` and then uncordons the node in the same script. Without the Recheck, the script reports success, and the scheduler places tenant pods on a node that cannot give them a GPU. With the Recheck in place, the script stops at the allocatable count. The node stays cordoned until a person decides what to do.

Keep the Recheck short and specific. It needs one number, the allocatable count, and one workload result, the validation marker. If the allocatable count is right but the workload still fails, the problem is probably in the runtime path, not the host state. Go back to the runtime boundary in the failure table. The gate does not replace diagnosis. It only decides whether the node may rejoin the pool while you diagnose.

### Commands and configurations that matter

#### 1. Archiving the pre-upgrade baseline and rollback artifacts

Consider an upgrade that corrupts a node label halfway through a rollout. Without a saved copy of the old state, you have nothing to restore from during the incident. Archive the Helm revision history, the effective values, the rendered manifest, and the canary node specification before you touch the cluster. The effective values are the full settings the release actually uses, including the defaults that the chart filled in.

```bash
# Archive recoverable baseline state before touching the cluster (untested here)
export TARGET_VERSION='24.9.1'
export CANARY_NODE='gpu-node-07'
export CUDA_VALIDATION_IMAGE='nvcr.io/nvidia/cuda:12.4.1-base-ubuntu22.04'

mkdir -p gpu-upgrade-evidence
helm history gpu-operator -n gpu-operator > gpu-upgrade-evidence/helm-history-before.txt
helm get values gpu-operator -n gpu-operator -a > gpu-upgrade-evidence/values-before.yaml
helm get manifest gpu-operator -n gpu-operator > gpu-upgrade-evidence/manifest-before.yaml
kubectl get node "$CANARY_NODE" -o yaml > gpu-upgrade-evidence/canary-before.yaml
```

These four files are the baseline that every rollback decision compares against. Store them in version control, or in a bucket with the same retention as your change records. If the baseline lives only on the laptop that ran the upgrade, it will not be there when the on-call engineer needs it.

#### 2. Quarantining and draining the canary node safely

Suppose tenant workloads still run on the canary node when the upgrade starts. Changing drivers or runtime hooks at that moment crashes those jobs. Kernel modules cannot unload cleanly while user containers hold open handles to device files. So cordon the canary node, confirm that training owners have checkpointed their jobs, and drain the tenant pods. Leave the DaemonSets in place. A checkpoint is a saved copy of training progress, so a job can resume after eviction, instead of starting over.

```bash
# Cordon, list workloads, and drain the canary node (untested here)
kubectl cordon "$CANARY_NODE"
kubectl get pods -A -o wide --field-selector spec.nodeName="$CANARY_NODE"
kubectl drain "$CANARY_NODE" --ignore-daemonsets --delete-emptydir-data --grace-period=120 --timeout=20m
```

Expected output:

```text
node/gpu-node-07 already cordoned
evicting pod ml-training/resnet-worker-3
pod/resnet-worker-3 evicted
node/gpu-node-07 drained
```

The first command closes the node to new pods. The second lists what is still running there, so you know who will be affected before anything is evicted. The third moves the tenant pods off the node. The driver DaemonSet pod stays. The `--ignore-daemonsets` flag keeps node-level agents running while it evicts tenant workloads. Those agents are the operator's own pieces, and the upgrade needs them in place.

Before you run the drain, read the workload list that the second command prints. Ask each owner whether the pod can be evicted now, and whether it checkpoints. If a long training job has no recent checkpoint, wait or move the job. Do not force the drain through.

#### 3. Running the version-pinned canary upgrade and post-upgrade validation

Once the canary node is drained, apply the pinned upgrade. Then verify both control-plane readiness and host health. Checking only that pods restarted is not enough. Verify the allocatable GPU count, run a fresh validation workload, and read the kubelet and kernel logs for Xid errors. An Xid is the numbered error that the NVIDIA driver writes to the kernel log when a GPU hits a fault. A new one after an upgrade is a warning sign.

```bash
# 1. Upgrade to the pinned target version scoped to the canary values (untested here)
helm upgrade gpu-operator nvidia/gpu-operator \
  --namespace gpu-operator --version "$TARGET_VERSION" \
  -f target-values.yaml --wait --timeout 20m

# 2. Verify operand restarts and Allocatable == 8 on the canary node (untested here)
kubectl get pods -n gpu-operator -o wide | grep "$CANARY_NODE"
kubectl get node "$CANARY_NODE" -o jsonpath='{.status.capacity.nvidia\.com/gpu}{" capacity\n"}{.status.allocatable.nvidia\.com/gpu}{" allocatable\n"}'

# 3. Run the pinned canary validation pod and check host kubelet and Xid logs (untested here)
kubectl apply -f gpu-upgrade-validation.yaml
kubectl wait --for=jsonpath='{.status.phase}'=Succeeded pod/gpu-upgrade-validation --timeout=5m
kubectl logs gpu-upgrade-validation
journalctl -u kubelet --since '30 minutes ago'
nvidia-smi -q
```

Each command checks a different layer. The first confirms that the operand pods restarted. The second checks the allocatable count. The third runs a fresh workload and reads the host logs.

The order matters. A restarted pod is a weak signal, because a pod can restart and still fail. The allocatable count is stronger, because it comes from the device plugin registering with kubelet. The fresh workload is the strongest signal, because it proves that a real container can get the GPU and run CUDA. Read the three results from weakest to strongest. Do not stop at the first green one. The validation pod must be created fresh. A pod that was already running before the upgrade skips the new sandbox creation path, so it tells you nothing about the new install.

#### 4. GitOps rendering and pre-apply manifest diffing

Applying unreviewed Helm values directly to a cluster can break node selectors, image mirrors or security contexts across every pool. Treat the values file as a version-controlled interface, synced through a GitOps tool such as ArgoCD or Flux. Always render the full chart locally, and diff it against the archived manifest before you drain a single node. Rendering turns the chart and values into the plain YAML that the API server would receive. You can then read exactly what will change.

```bash
# Render and diff the candidate GPU Operator manifests before applying (untested here)
helm template gpu-operator nvidia/gpu-operator \
  --namespace gpu-operator \
  --version "$TARGET_VERSION" \
  -f target-values.yaml > gpu-upgrade-evidence/manifest-target.yaml

diff -u gpu-upgrade-evidence/manifest-before.yaml gpu-upgrade-evidence/manifest-target.yaml || true
```

Reviewing the rendered diff catches three common mistakes before any node is touched.
- A typo in a node selector key or toleration stops the driver or device plugin DaemonSet from landing on the canary pool. A toleration is the matching allowance that lets a pod run on a tainted node.
- An unmirrored upstream image repository fails with ImagePullBackOff in an air-gapped or firewall-restricted cluster.
- Enabling an operand by accident, such as `driver.enabled: true`, on a pool whose OS image already manages the kernel driver.

When you read the diff, focus on the parts that change scheduling and the host. Skip the parts that change only labels or annotations. A change to a node selector, a toleration, an image path or a security context deserves a second reviewer. A change to a comment does not.

The `|| true` at the end of the diff line is deliberate. The diff exits with a non-zero status when it finds differences, and that is expected here. So the command must not stop the script. Read the output yourself. A clean exit does not mean the change is safe.

Only after every gate passes should you clean up the validation pod and uncordon the canary node.

```bash
# Clean up validation pod and uncordon only after decision record approval (untested here)
kubectl delete pod gpu-upgrade-validation --ignore-not-found
kubectl uncordon "$CANARY_NODE"
```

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
| 8 | Drain blocked by a training pod that has no recent checkpoint | `kubectl drain` waits, or fails, on a pod in `ml-training`. | **Workload ownership boundary.** The pod's owner has not agreed to eviction, or a PodDisruptionBudget forbids it. | Contact the owner. Wait for a checkpoint, or move the job. Do not add `--force` to get past the block. |
| 9 | Rendered diff shows an image that the cluster cannot pull | After a pinned install, pods show ImagePullBackOff on an air-gapped pool. | **Image supply chain boundary.** The chart points at an upstream repository that is not mirrored. | Point the values at the internal mirror, and confirm each operand image is mirrored and signed before the rollout. |
| 10 | Driver operand enabled on a pool whose OS image already owns the driver | Host modules conflict with the operator's driver pod after a change to the values file. The driver or library versions do not match. | **Driver ownership boundary.** Two owners now manage the same layer. | Set `driver.enabled: false` for that pool, as the ownership table requires, and review the rendered diff before every values change. |

Each row names one boundary. When you see a symptom, match it to its layer before you change anything. Notice that the same kind of symptom can come from different boundaries. Rows 2, 5 and 6 all involve the allocatable GPU count. Each points to a different boundary and a different fix. Match the boundary first, then choose the remediation.

A simple habit helps. Before you run any fix, write down the one line of evidence that made you pick the boundary. If you cannot name that line, you have not found the boundary yet. The next command will probably be a guess. In an incident, that written line becomes part of the escalation package. The allocatable count is a result, and the boundary is the cause. Fixing the result without finding the cause only hides the problem until the next upgrade.

#### Common mistakes (part 6.10, failure table)

- Choosing the more serious-looking red signal, instead of matching evidence to a boundary.
- Running `helm rollback` and uncordoning the node without a Recheck.
- Forcing a drain past a PodDisruptionBudget or an un-checkpointed job.

#### Interview angles (part 6.10, failure table)

- "Helm rolled back, but the node still has zero GPUs. What now?" Keep the node cordoned. Helm reverted only the Kubernetes objects. Recover the host state with a reboot or an image rollback, and then run the Recheck.
- "How do you know a canary is safe to widen?" Every canary node passes all seven criteria, no new Xid errors appear in the window, and the observation window has closed.

### Hands-on lab

#### Venue and scope

You can run this lab on your own machine with Python 3 and its standard library. The simulation covers four things. It covers the seven-criterion acceptance gate, the progressive canary wave planner, the upgrade and Recheck rollback state machine, and the failure classifier. The classifier takes the symptoms from the table above and returns the boundary behind each one. Running the simulator first shows you the rules before you apply them to a real cluster. The simulator does not talk to a cluster. It takes plain inputs, such as a node count, an allocatable count and a metric series count, and applies the same gates. Change one input, predict the result, then run the script to see if you were right. The cluster commands in this part were not run on a live cluster, so treat them as a plan to check against your own environment.

#### Step 1: Run the self-checking installation and upgrade lab

From the repository root, run the lab script. It checks 25 acceptance, wave-sizing, rollback and diagnostic rules.

```bash
python3 code/part11/gpu_operator_upgrades_lab.py
```

The output below shows what a passing run prints.

```text
=== Lab: GPU Operator Installation, Configuration & Upgrades ===
  [PASS] Helm status='deployed' with clusterpolicy='notReady' (5/6 nodes ready) is rejected by acceptance gate
  [PASS] Acceptance gate flags 1_driver_and_operands_ready and 3_allocatable_matches_capacity on gpu-node-04
  [PASS] All 7 acceptance criteria pass when 6/6 nodes, 8/8 allocatable, CUDA_VALIDATED, and UUID GPU-3a91 match
  [PASS] Acceptance gate rejects pool when DCGM metric UUID does not match validation Pod UUID
  [PASS] Acceptance gate rejects pool when dcgm-exporter returns 0 DCGM_FI_DEV_GPU_UTIL series
  [PASS] 120-node fleet across 4 hardware procurement batches has 30 nodes per batch
  [PASS] 2 canary nodes per hardware batch = 8 canary nodes (~7% of 120-node fleet)
  [PASS] Progressive rollout waves are 8 (canary) -> 12 (10%) -> 24 (doubled) -> 76 (remaining) = 120 nodes
  [PASS] First post-canary batch of 12 nodes leaves 90.0% of fleet capacity serving traffic
  [PASS] Fault caught at the 24-node batch affects 24 x 8 = 192 GPUs out of 960 total GPUs (20.0% blast radius)
  [PASS] Upgrade from 24.6.0 (rev 1) to 24.9.1 (rev 2) passes gate when allocatable=8, workload OK, DCGM OK, 0 Xids
  [PASS] New Xid or kernel errors trigger upgrade_gate='fail' even when validation Pod succeeded
  [PASS] When helm rollback 1 succeeds but allocatable stays 0, Recheck catches host-state divergence and keeps node cordoned
  [PASS] When rollback restores allocatable=8 and validation workload passes, Recheck gate passes
  [PASS] Classifier routes 'Key was rejected by service' on gpu-node-04 to secure_boot_mok_signing
  [PASS] Classifier routes missing /run/nvidia/driver/dev/nvidia0 OCI error on gpu-node-07 to pod_start_runtime_injection
  [PASS] Classifier routes allocatable=0 (gpu-node-11 vs gpu-node-12=8) to device_plugin_or_kubelet_registration
  [PASS] Classifier routes 0 DCGM_FI_DEV_GPU_UTIL series on port 9400 to observability_dcgm_scrape_path
  [PASS] Classifier reports healthy when driver, runtime, allocatable=8, and DCGM series>0 all pass
  [PASS] Lab 04 revision history tracks gpu-operator-24.6.0 (rev 1) -> gpu-operator-24.9.1 (rev 2)
  [PASS] Pool acceptance contract evaluates all 7 criteria independently
  [PASS] 8-node canary pool across 4 hardware batches tests 64 GPUs before Batch 1
  [PASS] 12-node Batch 1 (10% of 120-node fleet) tests 96 GPUs
  [PASS] Final 76-node wave covers the remaining 608 GPUs after 3 clean observation windows
  [PASS] Sum of GPUs across waves (64 + 96 + 192 + 608) equals total fleet capacity of 960 GPUs

Summary: 25 passed, 0 failed out of 25 checks.
```

A passing run prints a PASS line for each rule. It covers the `deployed` but `notReady` case, the Secure Boot classification, the 120-node wave plan (8, 12, 24, 76), the 192-of-960 GPU blast radius, the upgrade gate that fails on any new Xid, the Recheck that keeps a node cordoned when allocatable stays 0, and the classifier routes for each failure. The run ends with `Summary: 25 passed, 0 failed out of 25 checks`. If one line flips to FAIL, the rule behind it has changed. Re-read the matching section.

### Exercises

1. Exercise 1 starts from a pool that passes the first six acceptance criteria. The node does not come back after a reboot. Call `evaluate_pool_acceptance()` in the upgrade module, with `drain_reboot_return_passed=False` as the last input. Which criterion fails? Is the pool accepted?
2. Exercise 2 plans a 120-node fleet in waves. Run `plan_canary_and_progressive_batches(120, 4, 2, 10.0, 8)`. Read the node count and GPU count for each wave. If a hardware bug stops the rollout at Wave 2, what percentage of the fleet's GPUs is affected?
3. Exercise 3 covers a Helm rollback that reports success. Call `evaluate_upgrade_or_rollback_gate()` twice, with `helm_rollback_succeeded=True`. Use zero allocatable GPUs for the first call, and eight for the second. How do the Recheck gate status and the required operator action differ?
4. Exercise 4 looks at two failed pods. The first never starts, because `/run/nvidia/driver/dev/nvidia0` is missing. The second runs, but logs a CUDA initialization error. Run `diagnose_installation_or_upgrade_symptom()` on both. How do the two diagnoses differ?
5. Exercise 5 looks at the exporter on `gpu-node-07`. The exporter pod is `1/1 Running`, yet no GPU series appear in Grafana. Why does a running pod not satisfy criterion 6? Name the two checks you make on port 9400.
6. Exercise 6 handles a drain that a training worker pod blocks. Why must the drain keep `--ignore-daemonsets`? Why should you not add `--force` just to get past the block?

### Checkpoint questions (part 6.10)

Picture an engineer on call, with a GPU node that will not join the pool. Try each question yourself before you open it, then check your reasoning against the short answer.

<details>
<summary>**1. Why does `helm install` reporting STATUS: deployed not prove that the GPU Operator installation succeeded?**</summary>

A deployed status only means the API server accepted the release manifests, and the top-level Deployment objects became ready. It says nothing about whether the child DaemonSets reconciled across all worker nodes. In the 6-node canary install, Helm reported deployed while the ClusterPolicy was notReady, because the driver DaemonSet was in CrashLoopBackOff on `gpu-node-04`.
</details>

<details>
<summary>**2. What are the six ownership decisions that must be settled before you deploy the GPU Operator in production?**</summary>

- **Driver ownership:** Choose between a curated OS image, host automation, or the operator-managed driver container.
- **Runtime ownership:** Choose between base image configuration and the operator toolkit DaemonSet that patches containerd, CRI-O and CDI.
- **Node scope:** Define the eligible node pools, labels, taints and admission policies.
- **Image supply chain:** Set up an authoritative internal registry mirror, vulnerability scanning, image signing, and air-gapped reachability.
- **Sharing policy:** Choose full-GPU, MIG or time-slicing for each node pool.
- **Operations:** Assign owners for the Git values, compatibility review, maintenance windows, and vendor escalation.
</details>

<details>
<summary>**3. On `gpu-node-04`, `nvidia-driver-daemonset-7q2kd` logs `modprobe: ERROR: could not insert 'nvidia': Key was rejected by service` and `mount: /run/nvidia/driver/usr/src/nvidia-535.129.03: No such file or directory`. What is the root cause?**</summary>

Node `gpu-node-04` has UEFI Secure Boot enabled. The key used to sign the `nvidia-535.129.03` kernel module is not enrolled in its Machine Owner Key database. The other 5 canary nodes succeeded, because their Secure Boot and MOK databases matched the driver image.
</details>

<details>
<summary>**4. What are the seven criteria of the production acceptance contract for a GPU node pool?**</summary>

- The expected GPUs are detected on the host, and the driver is healthy.
- The configured container runtime path creates a GPU container, and CUDA initializes.
- The device plugin advertises 8 capacity and 8 allocatable GPUs after kubelet registration.
- Hardware and policy labels and taints match the intended pool design.
- A scheduled validation workload gets the expected GPU, and passes a functional test that prints `CUDA_VALIDATED`.
- DCGM telemetry is scraped with a matching device UUID, and reaches the dashboards.
- A controlled drain, reboot, and return-to-service cycle restores the node automatically, without manual repair.
</details>

<details>
<summary>**5. Why does criterion 6 require the GPU UUID (GPU-3a91...) in the validation pod log to match the `DCGM_FI_DEV_GPU_UTIL` metric series on port 9400?**</summary>

If you check only that the exporter pod is running, you can miss two serious failures. First, the exporter can return zero metric series after it loses its driver socket connection. Second, on multi-GPU or MIG-partitioned nodes, the UUID match proves that the scraped metric belongs to the exact device the validation pod used.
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
<summary>**8. Why can `curl -s gpu-node-07:9400/metrics | grep -c DCGM_FI_DEV_GPU_UTIL` return 0, even when `nvidia-dcgm-exporter-9fvqk` is 1/1 Running and CUDA workloads succeed?**</summary>

The telemetry exporter runs as an independent path. If the driver container restarted or recreated its host socket, the exporter container can lose its connection to NVML and DCGM, while its own process keeps running.
</details>

<details>
<summary>**9. What six surfaces make up the compatibility set during a GPU platform upgrade?**</summary>

- The kernel or node OS image.
- The NVIDIA driver, including `nvidia.ko` and `libcuda.so.1`.
- The container runtime and the NVIDIA Container Toolkit or CDI.
- The GPU Operator chart and operand images.
- The Kubernetes control plane and kubelet.
- The hardware firmware and motherboard BIOS.
</details>

<details>
<summary>**10. For a 120-node fleet (8 GPUs per node, 960 GPUs) acquired across 4 hardware batches of 30 nodes each, how do you size the canary and the rollout waves?**</summary>

- **Canary:** Select 2 nodes per hardware batch, for 8 nodes and 64 GPUs in total. That is roughly 7 percent of the fleet, and every batch has at least 2 nodes.
- **Wave 1:** Roll out to 10 percent of the fleet, which is 12 nodes and 96 GPUs. That leaves 90 percent of capacity untouched.
- **Later waves:** Double to 24 nodes and 192 GPUs in Wave 2, then the remaining 76 nodes and 608 GPUs in Wave 3.
</details>

<details>
<summary>**11. In that 120-node (960-GPU) fleet, why would a driver upgrade pass the 8-node canary and the 12-node Wave 1, then fail on the 24-node Wave 2? What is the blast radius in GPUs?**</summary>

Passing the canary and Wave 1 shows the driver is not broken everywhere. Failing at Wave 2 points to a difference in the node population, such as a BIOS setting or a hardware revision that is concentrated in those nodes. Halting at Wave 2 limits the blast radius to 192 GPUs out of 960, which is 20.0 percent of fleet capacity.
</details>

<details>
<summary>**12. After an upgrade of an 8-node batch, the device plugin DaemonSet reports 8/8 READY, and `gpu-node-12` shows allocatable 8, but `gpu-node-11` shows allocatable 0. Why did the DaemonSet status not catch this?**</summary>

DaemonSet readiness tells you that the device plugin container is running and passing its basic probe. That check does not confirm that kubelet accepted the gRPC registration, or that each host reports non-zero allocatable GPUs.
</details>

<details>
<summary>**13. Which four baseline files must be saved into the evidence folder before you run `helm upgrade`?**</summary>

- `helm-history-before.txt`, from `helm history gpu-operator -n gpu-operator`.
- `values-before.yaml`, from `helm get values gpu-operator -n gpu-operator -a`.
- `manifest-before.yaml`, from `helm get manifest gpu-operator -n gpu-operator`.
- `canary-before.yaml`, from `kubectl get node "$CANARY_NODE" -o yaml`.
</details>

<details>
<summary>**14. Why does the canary drain use `--ignore-daemonsets --delete-emptydir-data --grace-period=120 --timeout=20m`? What happens if a PodDisruptionBudget blocks the drain?**</summary>

The `--ignore-daemonsets` flag lets Kubernetes evict tenant workloads, such as `ml-training/resnet-worker-3`, while node-level DaemonSets stay in place, so the upgrade can proceed. If a PodDisruptionBudget or an un-checkpointed training job blocks the drain, stop and coordinate with the workload owner. Do not pass `--force` casually.
</details>

<details>
<summary>**15. Why can `helm rollback gpu-operator 1` print "Rollback was a success" while `kubectl get node "$CANARY_NODE"` still reports allocatable 0?**</summary>

`helm rollback` reverts only the Kubernetes control-plane resources back to revision 1. It does not unload a kernel module that revision 2 loaded, and it does not revert a host OS image change. Host state and control-plane state can therefore stay out of sync.
</details>

<details>
<summary>**16. What is the Recheck gate after `helm rollback`, and what must you do if it fails?**</summary>

The Recheck gate requires you to verify that allocatable GPUs returned to the baseline of 8, and that the validation pod passes after the rollback completes. If the Recheck fails with zero allocatable GPUs, keep the canary node cordoned, run the host-level driver or node-image recovery runbook, and escalate as an incident.
</details>

<details>
<summary>**17. Why is a new Xid error in `journalctl` or `dmesg` during a canary test a mandatory rollback gate, even when the validation pod exits Succeeded?**</summary>

A short smoke test can exit with zero before an intermittent driver or firmware fault shows up under sustained load. Any new Xid or kernel NVRM error during the canary window means the new compatibility set brought hardware or driver instability.
</details>

<details>
<summary>**18. What is the dependency order for troubleshooting any post-upgrade GPU failure?**</summary>

- Hardware inventory, node boot state, kernel version, and host driver health, checked with `nvidia-smi` and `dmesg`.
- The container runtime device-injection path, checked with `crictl inspect`, the CDI folder `/var/run/cdi`, and fresh pod sandbox creation.
- Device plugin registration, kubelet state, and the capacity and allocatable GPU counts.
- Node labels, taints, quotas, affinity, priority, and scheduler events.
- The pod's security context, the mounted `/dev/nvidia*` devices, CUDA initialization, and the application image libraries.
- Time-correlated DCGM metrics, driver logs, and Kubernetes events.
</details>

<details>
<summary>**19. On a BCM 11 cluster, how must the GPU Operator be removed, whether it was installed with the `cm-kubernetes-setup` wizard or with Helm?**</summary>

Whether you installed the GPU Operator with the `cm-kubernetes-setup` wizard or directly with Helm, remove it with `helm uninstall -n gpu-operator gpu-operator`. Removal is complete only when `kubectl get pods -n gpu-operator` returns `No resources found in gpu-operator namespace`.
</details>

<details>
<summary>**20. What belongs in an escalation evidence package for NVIDIA or platform support?**</summary>

- The scope, business impact, and a timestamped change timeline.
- The Kubernetes and GPU Operator versions from `helm history`, plus the pinned release values (`values-before.yaml` and `target-values.yaml`).
- The node OS image, the kernel version from `uname -r`, the container runtime details, and the GPU firmware inventory from `nvidia-smi -q`.
- The operand pod statuses, the DaemonSet statuses, the `journalctl -u kubelet` logs, and the node capacity and allocatable counts.
- The output from an approved minimal reproducer pod, time-correlated DCGM metrics, the kernel `dmesg` and Xid logs, and secret redaction that keeps the timestamps.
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

### 1. Basics: the four placement questions and the physical motherboard data path

Think about a pod that is stuck in Pending on a Monday morning. Someone asks whether the cluster is out of GPUs. The honest answer depends on which step failed. A GPU pod can fail in two places. It can stay Pending, because no node qualifies. Or the scheduler can place it on a node where the kubelet later refuses it. Those are two separate failures with two separate fixes. Mixing them up is the most common way to lose a morning.

Kubernetes schedules and admits GPU pods in two stages, and each stage runs in a different component. The central scheduler filters and scores candidate nodes, using cluster-wide counters, labels and taints. A taint is a mark on a node that repels pods, unless they tolerate it. Once the pod is bound to a node, the local kubelet checks the CPU Manager, the Topology Manager and the device plugin. The scheduler works from a cluster-wide view. The kubelet works from the view of one machine.

If the scheduler finds no matching node, the pod stays Pending, with a scheduling failure event. If the scheduler binds the pod to a node where the CPU, GPU and NIC cannot line up on one socket, the kubelet rejects the pod.

```mermaid
flowchart LR
    Pod["Pod Spec (limits.nvidia.com/gpu, CPU/Mem, Affinity)"] --> Filter["1. Scheduler Filter (Capacity, Taints, Affinity)"]
    Filter --> FilterOK{"FilterOK: Any node eligible?"}
    FilterOK -->|"No (0/12 nodes)"| Pending["Pod Pending (FailedScheduling lists predicate per node)"]
    FilterOK -->|"Yes"| Score["2. Scheduler Score & Bind (Pod.spec.nodeName set)"]
    Score --> Kubelet["3. Kubelet Admission (Topology Manager + CPU Manager + Device Plugin)"]
    Kubelet --> AllocOK{"AllocOK: Aligned NUMA & Healthy GPU?"}
    AllocOK -->|"No (e.g. only 14 cores on NUMA 1)"| TopoErr["TopologyAffinityError or ContainerCreating stall"]
    AllocOK -->|"Yes"| Run["4. Container Starts with Aligned CPUs, GPUs & NICs"]
```

Read the diagram as a two-door check. The left door is the scheduler. A pod that fails there stays Pending. The right door is the kubelet on the chosen node. A pod that fails there gets a `TopologyAffinityError`, or it sits in ContainerCreating. The two doors need different evidence, so the first question is which door the pod stopped at.

To avoid over-constraining the cluster, or under-specifying a critical job, platform teams answer four placement questions in order. Each answer narrows the set of nodes that the next question must consider.

- Capacity asks how many GPU units each pod needs, and under which extended resource name, such as `nvidia.com/gpu` or `nvidia.com/mig-2g.45gb`.
- Eligibility asks which validated node pool or service class label, such as `gpu.platform.example/class`, qualifies the workload to run.
- Locality asks whether the workload is sensitive to CPU-to-GPU NUMA placement, GPU-to-NIC PCIe proximity, or GPU-to-GPU NVLink links.
- Coordination asks whether the job is made of several coupled worker pods that must start together, through gang scheduling or queue admission.

Write the four answers down. When a pod is stuck, check each answer in turn, and see which one has no good answer yet. Most stuck pods have a missing answer in the second or third question.

#### Physical motherboard hierarchy: PCIe, NVLink, NVSwitch and NUMA

Why does hardware locality matter so much for distributed training and high-throughput inference? Before a tensor can reach an external 400G InfiniBand or RoCE cable, it must cross the internal wiring of the server. A tensor is the multi-dimensional array of numbers that a model works on. Moving data across an internal PCIe host bridge, or across the link between CPU sockets, is far slower than moving it across NVLink or local GPU memory. The reason is distance and sharing. Each extra hop passes through more chips, and those chips are shared with other traffic.

The table compares each layer by bandwidth or latency, and by how it behaves as a bottleneck. Read it from the fastest path at the top to the slowest at the bottom.

| Interconnect or memory layer | Typical bandwidth or latency | Role and bottleneck behavior |
|---|---|---|
| **H100 HBM3 internal memory** | 3,350 GB/s | On-package GPU memory bandwidth. Feeding this through a 64 GB/s PCIe Gen5 slot throttles transfers by more than 52 times. |
| **NVLink 5.0 (Blackwell B200 and GB200)** | 1.8 TB/s (1,800 GB/s) bidirectional per GPU (18 links at 100 GB/s) | Twice NVLink 4.0, and more than 14 times PCIe Gen5. NVSwitch 4.0 provides 72 NVLink 5.0 ports per chip (144 ports, or 14.4 TB/s, per dual-chip switch tray). GB200 NVL72 links 72 GPUs at 130 TB/s total (72 times 1.8 TB/s). |
| **NVLink 4.0 (Hopper H100 and H200)** | 900 GB/s bidirectional per GPU (12 to 18 links) | HGX H100 and H200 use 4 NVSwitch 3.0 chips to form an all-to-all, non-blocking mesh across 8 GPUs. Ampere A100 NVLink 3.0 is 600 GB/s with 12 links (NV12). |
| **NVLink-C2C (Grace Hopper GH200 and Grace Blackwell GB200)** | About 900 GB/s coherent CPU-to-GPU link | Gives a hardware-coherent shared address space between the Grace CPU and its GPU. Linux still treats CPU DRAM and GPU HBM as separate NUMA pools. |
| **PCIe Gen5 x16 (Hopper and Blackwell host bus)** | 64 GB/s per direction (16 lanes) | Twice PCIe Gen4 x16 (32 GB/s per direction), which A100 servers used. Connects GPUs, ConnectX NICs and NVMe drives to PCIe switches or CPU root complexes. |
| **Local NUMA DRAM versus cross-socket UPI or xGMI** | About 80 ns local, about 139 ns remote (about 75 percent or 73.75 percent penalty) | Dual-socket servers split CPUs, RAM and PCIe lanes into NUMA nodes 0 and 1. Crossing the Intel UPI or AMD xGMI link adds 59 ns per memory access, and it saturates under DMA load. |

Notice the first row. Feeding H100 HBM3 memory through a PCIe Gen5 slot throttles transfers by more than 52 times. That is why the GPU wants its data already in its own memory before a step starts, and why the loader threads matter so much. NVLink and NVSwitch are the fast lanes that let GPUs trade data without going through the CPU. The NUMA row is the one to watch for slow CPU-side behavior. It is where a thread on one socket reaches for memory on the other.

#### Reading `nvidia-smi topo -m` like a senior engineer

Run `nvidia-smi topo -m` when you need to know how a server is wired. Picture a new server that arrives on a Tuesday, with one afternoon to check its layout before it joins the pool. The matrix shows how GPUs, network cards, CPU cores and NUMA nodes connect. It gives the hardware path between every pair of devices. Read it once per server model, write down the result, and use it to set the placement rules for that model.

```text
# Illustrative output for an 8-GPU HGX system (untested here)
        GPU0    GPU1    GPU2    GPU3    GPU4    GPU5    GPU6    GPU7    NIC0    NIC1    CPU Affinity    NUMA Affinity
GPU0     X      NV12    NV12    NV12    NV12    NV12    NV12    NV12    PIX     SYS     0-15            0
GPU1    NV12     X      NV12    NV12    NV12    NV12    NV12    NV12    SYS     PIX     0-15            0
GPU2    NV12    NV12     X      NV12    NV12    NV12    NV12    NV12    SYS     SYS     16-31           1
GPU3    NV12    NV12    NV12     X      NV12    NV12    NV12    NV12    SYS     SYS     16-31           1
```

Read the matrix one cell at a time. Pick a row, such as GPU0, and walk across it. Each code has a precise meaning, and that meaning sets the speed of peer-to-peer DMA. Peer-to-peer DMA moves data straight between two devices, without copying it through host memory. `X` marks the same physical device. `NV4`, `NV12` and `NV18` connect directly over bonded NVLink lanes or an NVSwitch fabric, which skips the PCIe bus. `PIX` means the path crosses at most one PCIe switch chip. That path allows direct peer-to-peer DMA and GPUDirect RDMA without touching the CPU.

`PXB` crosses several cascaded PCIe switches, without crossing a CPU PCIe host bridge. `PHB` shares the same PCIe host bridge inside one CPU socket, so traffic climbs to the CPU root complex and back down. The root complex is the part of the CPU that owns the PCIe lanes. `NODE` crosses several PCIe host bridges inside the same NUMA node. `SYS` is the slowest path on a host. It crosses the link between NUMA nodes, and it can cut throughput by half. If a job needs two GPUs that show `SYS` between them, do not place that job on those two GPUs.

The last two columns, CPU affinity and NUMA affinity, show which cores belong to each GPU. They connect this matrix to the kubelet settings later in this part. A GPU whose affinity says NUMA 0 wants CPU cores from NUMA 0. A pod that mixes NUMA 0 GPUs with NUMA 1 cores pays the cross-socket cost on every step.

#### Why the default scheduler is blind to GPU links

Take an 8-GPU server with two groups of four GPUs. Each group is linked by NVLink. Your job asks for four GPUs. The ideal is four GPUs on one NVLink fabric and one NUMA node. The job's GPUs must pass gradients to each other every step. Gradients are the numbers that say how each model weight should change. They are exchanged after every batch, and their path decides how long each step takes.

The default scheduler does not see that layout. By default, Kubernetes counts each GPU as an identical resource. It does not know whether GPU 0 and GPU 1 share a NUMA node or an NVLink connection. That gap matters. The scheduler is correct from its own point of view, because a GPU is a GPU to the counter. The missing piece is the topology, and the topology lives on the node, not in the counter.

A blind scheduler can hand you two GPUs from one group and two from the other. The traffic between them then crosses the slower path, through the network fabric, and inter-GPU bandwidth can drop by half. The NVL72 rack shows what is at stake. It links 72 GPUs in one NVLink domain, with about 130 TB/s of combined throughput. A placement that ignores topology can throw that advantage away. It does not look like an error. The job runs, and the logs are clean. It just runs slower than the hardware allows, and nobody sees the cause until someone reads the matrix.

Treat topology as a scheduling input, not an afterthought, when you request GPUs. Write the locality answer into the pod spec, through a node label, a service class, or a topology-aware admission policy. Do not hope the default placement is good.

#### Common mistakes (part 6.11, basics)

- Treating a count of free GPUs as proof that a pod can run well.
- Reading a Pending pod as a shortage of GPUs, when the event may name a taint or a label.
- Ignoring the topology matrix when two GPUs in one job show `SYS` or `PHB` between them.

#### Interview angles (part 6.11, basics)

- "A pod is Pending. Is the cluster out of GPUs?" Read the FailedScheduling event first. It breaks the failure into capacity, taint and selector clauses.
- "Why are two pods with the same request slow in different ways?" Their GPUs and CPU cores may sit on different sockets. Check `nvidia-smi topo -m` inside each pod.

### 2. Intermediate: Kubernetes QoS classes, the static CPU Manager and the Topology Manager

Picture a pod that asks for 16 CPU cores, one GPU, and one RDMA network card. By default, Kubernetes is unaware of NUMA boundaries on a worker node. The default kubelet policies allocate those three resources independently. The pod can get CPU cores on socket 0, a GPU on socket 1, and a network interface on socket 0. That unaligned placement forces every batch transfer and every packet across the link between sockets. Each allocation was correct on its own. The combination is the problem.

To enforce hardware locality on a worker node, three kubelet mechanisms must work together. You configure the pod's Quality of Service class, enable the static CPU Manager policy, and choose a Topology Manager policy. Each answers a different question. QoS decides whether the pod can get exclusive CPUs at all. The CPU Manager decides which cores it gets. The Topology Manager decides whether the cores, the GPU and the NIC can sit on the same socket.

#### 1. Pod Quality of Service and integer CPU requests

Kubernetes puts every pod into one of three Quality of Service (QoS) classes. The class depends on the pod's CPU and memory requests and limits.

- A BestEffort pod sets no CPU or memory requests or limits. It is the first candidate for eviction, and it cannot get pinned CPUs.
- A Burstable pod has at least one container with a request or limit. Its requests do not equal its limits, so its threads float across shared CPU cores.
- A Guaranteed pod gives every container explicit requests and limits for both CPU and memory, and the requests equal the limits.

Exclusive CPU pinning and Topology Manager alignment apply only to Guaranteed pods whose CPU request and limit are whole positive integers. A request of `cpu: "16"` qualifies for exclusive pinning under `cpuManagerPolicy: static`. A fractional request such as `cpu: "15.5"` goes into the shared pool instead. The request format decides whether the pod gets dedicated cores. It is easy to write `15.5` by accident when you tune a pod down, and then the pod quietly loses the pinning it needed.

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

#### Deep dive: the `TopologyAffinityError` on the fifth pod, on a 128-core, 8-GPU server

Turning on `single-numa-node` changes the capacity math on a node. Many teams learn this only when a pod is rejected. Suppose an infrastructure team sets `--topology-manager-policy=single-numa-node` and `--cpu-manager-policy=static` on a fleet of dual-socket servers. Each server has 128 CPU cores and 8 GPUs, split evenly across two sockets. The team deploys 8 Triton Inference Server pods. Each one requests 1 GPU and 16 CPU cores. The first several pods start cleanly. The next one fails at once with `TopologyAffinityError`, while GPUs sit idle.

Why did kubelet reject a pod when the server still had idle GPUs and free cores? The first four pods used all 64 CPU cores and all 4 GPUs on the first socket. On the second socket, all 4 GPUs were free. But the Linux OS daemons, kubelet and monitoring agents used 2 cores. That left only 14 free cores when the next 16-core pod arrived. The Topology Manager will not split a 16-core request across sockets, or pair socket-0 CPUs with a socket-1 GPU, so it rejected the pod.

The arithmetic is the whole story. Sixteen cores per pod times four pods is 64 cores, which is exactly what socket 0 has. Socket 1 also has 64 cores, but two of them belong to the operating system. So the fifth pod sees 14 usable cores, and 14 is less than 16. The GPUs on socket 1 are not the bottleneck. The CPU count is.

The table compares two ways to pack the same 8 pods. Read the last column to see which packing admits all of them.

| Packing configuration (128 cores, 8 GPUs across 2 NUMA nodes) | Per-socket capacity (64 cores, 4 GPUs per NUMA node) | Pod CPU and GPU request | Per-socket usage (4 pods) | Cores left on the socket (62 usable after 2 OS cores) | Admission outcome under `single-numa-node` |
|---|---|---|---|---|---|
| **Naive full-core division** | 64 cores and 4 GPUs (GPUs 0 to 3 on NUMA 0, GPUs 4 to 7 on NUMA 1) | 1 GPU and 16 CPU cores (8 times 16 = 128 cores) | 4 times 16 = 64 cores on NUMA 0, leaving 0 free | Only 14 free cores left on NUMA 1 (14 is less than 16) | Rejects the pod with `TopologyAffinityError`, and strands idle GPUs |
| **Right-sized with OS headroom** | 64 cores and 4 GPUs (2 cores per socket kept for OS and kubelet) | 1 GPU and 12 CPU cores (8 times 12 = 96 cores) | 4 times 12 = 48 cores per NUMA node | 64 minus 48 = 16 cores (14 free after 2 OS cores) | Admits all 8 pods, with 100 percent `single-numa-node` locality |

The lesson is simple. Never divide total host cores by total GPUs before you subtract the OS and DaemonSet reservations set in `systemReserved` and `kubeReserved`. Cutting each Triton pod from 16 cores to 12 uses 48 cores per socket. That leaves room for host daemons, so all 8 pods schedule. The GPU count did not change. Only the CPU request changed, and that one change turned a rejected pod into eight running ones.

#### Common mistakes (part 6.11, intermediate)

- Dividing total cores by total GPUs and forgetting the reservations.
- Choosing `best-effort` for a strict-latency workload, because it sounds like alignment.
- Writing `15.5` CPUs in a pod that needed pinned cores.

#### Interview angles (part 6.11, intermediate)

- "Why does a pod get `TopologyAffinityError` when the node has idle GPUs?" The CPU cores on one socket ran out, and the policy will not split a pod across sockets. Check per-socket cores, not the total.
- "What is the difference between `restricted` and `single-numa-node`?" `restricted` allows a multi-NUMA spread when the minimum needs it. `single-numa-node` never allows a spread.

### 3. Advanced: OS tuning, PyTorch DataLoader NUMA binding, MIG limits and service classes

Say the scheduler gives your pod aligned GPUs and cores, but the GPU still waits between batches. Picture the GPU utilization graph, with a sawtooth that drops near zero between steps. The placement looks right, so the next suspects are the operating system and the framework. OS and framework defaults can starve the GPU with data-loading stalls. Ordinary pageable host memory forces the CUDA driver to copy each batch through an internal staging buffer first. Pageable memory is memory the kernel may move or swap out. Default page sizes can cause many TLB misses on large datasets. The TLB is a small cache that maps virtual addresses to physical memory, and a miss means a slower lookup. CPU power-saving states add microsecond wake-up delays between kernel launches.

To keep the GPU busy, platform engineers pair topology alignment with seven host and container tuning controls. Each row names one area, the setting, and its effect. Treat the table as a menu, not a checklist. Some settings help training and hurt inference, as you will see after the table.

| Tuning area | Setting or command | Measured impact and mechanism |
|---|---|---|
| **1. Pinned (page-locked) host memory** | `pin_memory=True` with `non_blocking=True` on `.to("cuda")`, and `ulimit -l unlimited` (memlock) | Allows direct GPU DMA without staging buffers. Host-to-device copies become about 2 to 3 times faster (`bandwidthTest --memory=pinned` against pageable). |
| **2. Swap off** | `vm.swappiness=0` and `sudo swapoff -a`, with cgroup v2 memory isolation | Stops the kernel from paging host data caches to disk. Paging would otherwise stall GPU batch fetching by orders of magnitude. |
| **3. Transparent Hugepages (THP)** | 2 MB or 1 GB pages, instead of 4 KB pages, for training. `transparent_hugepage=never` or `madvise`, with explicit `hugetlbfs` (`vm.nr_hugepages`), for inference | Fewer TLB misses on large datasets, for about a 3 to 5 percent training gain. Turning THP off avoids background compaction pauses in online LLM inference. |
| **4. CPU frequency governor and C-states** | `cpupower frequency-set -g performance`, and disable deep sleep states (C6) in BIOS, so cores stay in C0 | Prevents microsecond wake-up delays between batches, which add up to GPU idle gaps. |
| **5. Multi-threaded memory allocators** | `jemalloc` (`export MALLOC_CONF="narenas:8,dirty_decay_ms:10000,muzzy_decay_ms:10000,background_thread:true"`), or `tcmalloc` (`export TCMALLOC_MAX_TOTAL_THREAD_CACHE_BYTES=$((512*1024*1024))`, which is 536,870,912 bytes or 512 MiB, and `export TCMALLOC_RELEASE_RATE=16`) | Removes `glibc` malloc lock contention between concurrent Python and C++ data-loading threads. Also set `CUDA_MPS_ACTIVE_THREAD_PERCENTAGE=50` when you share a GPU through MPS. |
| **6. OverlayFS bypass and direct I/O** | Bind-mount NVMe or parallel storage (`-v /data/dataset:/mnt/dataset:ro`), use `O_DIRECT` or `io_uring`, and call `posix_fadvise(fd, 0, 0, POSIX_FADV_DONTNEED)` | Skips the copy-on-write overhead of the container's union filesystem. Stops checkpoint bursts from evicting active dataset pages from the OS page cache. |
| **7. GPU persistence daemon** | `systemctl enable nvidia-persistenced` | Keeps the driver state loaded when no process has `/dev/nvidia*` open. Removes the 1 to 2 second cold start, and keeps dynamic MIG settings. |

Some rows differ between training and inference. The THP row is the clearest case. Training gains from large pages, while latency-sensitive inference is better with THP off. Large pages cut the TLB misses that slow big sequential scans. But the background work that builds large pages can pause a request for a few milliseconds at a bad moment. A training job absorbs that pause, and an inference request does not. Pick the setting per workload class, not per cluster.

The pinned-memory row is the one most teams should apply first. Pinned memory is locked in RAM, so the GPU can read it directly. When you set `pin_memory=True` in the PyTorch DataLoader and move tensors with `non_blocking=True`, the copy can overlap with compute. The `ulimit -l unlimited` setting is needed because Linux limits how much memory a process may lock. A container with the default limit quietly falls back to pageable copies.

#### Explicit NUMA binding in bash and in PyTorch DataLoader workers

Picture a multi-GPU job on a node where kubelet did not isolate one NUMA node per process. Each worker then needs an explicit bind to its local NUMA node. A short startup loop can do that. It asks `nvidia-smi topo -m` for each GPU index, and it starts the training script under `numactl`. The `numactl` tool sets which CPUs and which memory bank a process may use, so the process stays on its local socket.

```bash
# Dynamically query each GPU's NUMA node via nvidia-smi topo -m and bind with numactl (untested here)
#!/bin/bash
for GPU in 0 1 2 3; do
  NODE=$(nvidia-smi topo -m -i "$GPU" | awk '/NUMA Affinity/ {print $NF}')
  numactl --cpunodebind="$NODE" --membind="$NODE" \
    bash -c "CUDA_VISIBLE_DEVICES=$GPU python train.py --gpu $GPU" &
done
wait
```

Read the loop as a small recipe. It asks the hardware for each GPU's NUMA node, and it starts one training process per GPU, pinned to that node for CPU and memory. The `&` at the end of each launch runs the process in the background. `wait` keeps the script alive until all of them finish. The loop depends on the topology output being present on the node. If the script behaves oddly, check that output first.

DataLoader workers are a separate case. Worker subprocesses do not reliably keep `numactl` CPU and memory settings across `exec` boundaries in PyTorch. So you must apply the binding again inside each worker. To keep data-loading threads on the local socket, pass a `worker_init_fn` built with `functools.partial`. The `functools.partial` helper fixes some arguments of a function ahead of time, which makes a small function that remembers its settings. In the parent process, read the NUMA node and CPU list from NVML or sysfs. Each worker then sets its CPU affinity with `psutil`, and its memory policy with `libnuma`. The sysfs path is the Linux virtual filesystem that shows hardware layout. `libnuma` is the C library that sets memory policy.

Watch out for one trap. Never call `torch.cuda` functions inside `worker_init_fn`. That creates duplicate CUDA contexts inside CPU worker processes. A CUDA context is the per-process state that the driver builds before any GPU work can run, and each one uses GPU memory. The worker needs only the CPU binding. Keep the GPU calls in the parent process.

```text
PyTorch NUMA-aware DataLoader reference parameters (AI Systems Performance Engineering, chapter 3):
- Topology discovery: NVML (nvmlDeviceGetNUMANodeId / nvmlDeviceGetCpuAffinity) or /sys/bus/pci/devices/<PCI_ID>/numa_node + /sys/devices/system/node/node<N>/cpulist
- Worker binding APIs: psutil.Process(os.getpid()).cpu_affinity(cpus) + libnuma (numa_run_on_node(node), numa_set_preferred(node))
- DataLoader settings: batch_size=32, num_workers=4, pin_memory=True, persistent_workers=True, prefetch_factor=2
```

The reference block lists the discovery paths and the settings together, so you can check a script against them. `persistent_workers` keeps the worker processes alive between epochs. The binding work then happens once, not on every pass.

#### The single-node MIG scheduling constraint

Multi-Instance GPU (MIG) splits one large GPU into smaller slices. Each slice gets its own share of compute units, memory and copy engines. The slices are isolated from each other in hardware. When you partition GPUs this way, remember one limit. A Kubernetes pod cannot span multiple nodes. If a pod asks for two MIG slices in one container, the scheduler must find both slices free on the same machine. Free slices spread across several machines do not count, however many there are in total.

```yaml
resources:
  limits:
    nvidia.com/mig-2g.45gb: "2"
```

```text
Blackwell B200 MIG profile reference (132 SMs total, 1/7 = about 19 SMs per slice, table 3-1):
- Profiles available: 1g.23gb, 1g.45gb, 2g.45gb (about 38 SMs, 45 GB HBM, 3 copy engines, max 3 per GPU), 3g.90gb (about 57 SMs, 90 GB HBM, 6 copy engines, max 2 per GPU), 4g.90gb, 7g.180gb
- Requesting nvidia.com/mig-2g.45gb: "2" allocates 2 * about 38 = about 76 SMs and 2 * 45 GB = 90 GB total HBM
- Single-node pod rule: If node 1 has 1 free 2g.45gb slice and node 2 has 1 free 2g.45gb slice, a pod requesting "2" stays Pending
- Driver R570 MIG constraint: cross-GPU MIG peer-to-peer (P2P), cross-instance CUDA IPC, and NCCL collectives across MIG instances are unsupported
```

The limits block asks for two slices in one container. The profile reference shows what those slices mean in SMs and memory. An SM (streaming multiprocessor) is the GPU's basic compute unit, so the count tells you how much of the chip a slice gets. The reference also shows why two slices on different machines are no help. The scheduler needs both on one node. The NCCL line says the two slices cannot talk to each other across instances anyway.

NCCL, the library that runs collective operations across GPUs, cannot use MIG slices across instances. Peer-to-peer transfers are also unsupported across MIG slices. For that reason, distributed multi-GPU training and expert-parallel inference should request full GPUs. Expert-parallel inference splits a mixture-of-experts model across GPUs, so tokens must travel between GPUs at every layer. MIG suits many small, independent jobs. It is a poor fit for a job whose GPUs must exchange data all the time.

#### Designing the service-class catalog to control fragmentation

Every hard locality rule you add shrinks the set of nodes and sockets a pod can use. The smaller that set, the more likely GPUs are stranded and left idle. Fragmentation is the name for this effect. Free capacity exists, but it is split into pieces too small for the next pod. Platform teams balance performance against utilization by publishing a four-tier service-class catalog. Each team picks from the menu, so the strictest rules apply only where they pay for themselves.

| Service class | Primary objective | Scheduling and locality posture |
|---|---|---|
| **1. Interactive development** | Fast admission, low cost | A flexible shared pool, with time-slicing or small MIG slices (`1g.5gb` or `1g.23gb`), and strict namespace quotas. |
| **2. Online inference** | Low tail latency, high availability | A protected pool (taint and nodeAffinity), pod anti-affinity across nodes and zones to spread replicas, `single-numa-node` where PCIe or CPU bound, and `transparent_hugepage=never`. |
| **3. Batch inference** | High throughput per dollar | Flexible placement across hardware generations (`preferredDuringScheduling`), with queue-aware admission. |
| **4. Distributed training** | Predictable collective step time (AllReduce) | A topology-validated pool (`NV12` or `NV18`, with `PIX` RDMA NICs), `single-numa-node` or `restricted`, gang-scheduled admission, and checkpoint-aware preemption. |

Strict topology rules appear in the online inference and distributed training rows. The other two rows keep placement flexible. The split is deliberate. Interactive users and batch jobs can tolerate a wait, so they should not pay the cost of strict locality. Online inference and distributed training cannot tolerate a slow path or a long wait. They get the strict rules, and the protected capacity that comes with them.

#### Reducing orchestration jitter, and requesting the whole node

Kubernetes keeps background work running on every node. The kubelet, the container runtime and monitoring agents all use some CPU and memory. Usually that is only a few percent of one core, so a training job barely notices. Consider what happens when a busy inference workload shares the machine. If another container suddenly uses heavy CPU or I/O, your job feels it. Jitter is the small, unpredictable variation in step time. It hurts most in jobs that wait on every step.

Clusters that run only training, or only inference, are easier to tune than a mix. Pods on the same node can still interrupt your job, though, when they share the network or the disks. Requests and limits help, and so does cgroup control of CPU and I/O. Kubernetes supports CPU isolation, which gives a pod the dedicated cores it requests. I/O is different. Kubernetes does not enforce I/O limits the same way, so I/O isolation may need manual node-level tuning.

For performance-sensitive jobs, the cleanest setup requests all the CPUs and GPUs on the node, so nothing else competes for them. That is hard to arrange in a shared cluster, but it is the ideal for steady performance. Decide early whether your job can have a node to itself. If it can, the placement problem gets much simpler, and most rules in this part stop mattering for that node.

### Commands and configurations that matter

#### 1. Configuring kubelet for the static CPU Manager and the single-numa-node Topology Manager

Start with kubelet, because you configure it first. Without explicit kubelet configuration, every pod gets shared CPU cores and unaligned devices, whatever its manifest says. Picture a platform engineer who writes good pod manifests and still sees misaligned placement, because the node was never set to honor them. To enable strict NUMA alignment on a GPU worker, set `/var/lib/kubelet/config.yaml`. Make sure the NVIDIA device plugin runs with `--pass-device-specs=true`. Also reserve CPU and memory for host daemons. Otherwise user pods can starve kubelet or use up a socket's cores.

```yaml
# /var/lib/kubelet/config.yaml (untested here)
apiVersion: kubelet.config.k8s.io/v1beta1
kind: KubeletConfiguration
cpuManagerPolicy: static
cpuManagerReconcilePeriod: 5s
topologyManagerPolicy: single-numa-node
topologyManagerScope: pod
systemReserved:
  cpu: "2"
  memory: "4Gi"
kubeReserved:
  cpu: "2"
  memory: "4Gi"
```

The pair to notice is `cpuManagerPolicy: static` with `topologyManagerPolicy: single-numa-node`. The first decides how cores are handed out. The second decides whether the cores, GPU and NIC must share a socket. The `systemReserved` block holds back cores for operating system daemons. The `kubeReserved` block holds back cores for kubelet and the container runtime. Those reservations are the cores the Triton example was missing.

Apply the change on one node first. Restart kubelet there, and read that node's allocatable CPU before you touch the rest of the pool. If allocatable is lower than the physical core count by the amount you reserved, the change took effect. If the number has not moved, kubelet did not pick up the file.

#### 2. Deploying a Guaranteed QoS pod that triggers static CPU pinning and single-numa-node

A kubelet set to static CPU management is not enough by itself. The pod must also meet the Guaranteed QoS rule. Every container needs identical requests and limits for CPU and memory, with whole-number CPU counts. This example asks for 12 CPU cores, not 16. Four pods at 12 cores use 48 of the 64 cores on a socket, and that leaves room for the OS reservations. The number looks odd, because it is sized to the socket, not to the tenant's wish list.

```yaml
# triton-numa-aligned-pod.yaml (untested here)
apiVersion: v1
kind: Pod
metadata:
  name: triton-inference-0
spec:
  tolerations:
    - key: "nvidia.com/gpu"
      operator: "Exists"
      effect: "NoSchedule"
  nodeSelector:
    gpu.platform.example/class: online-inference
  containers:
    - name: triton
      image: nvcr.io/nvidia/tritonserver:24.08-py3
      resources:
        requests:
          cpu: "12"
          memory: "64Gi"
          nvidia.com/gpu: "1"
        limits:
          cpu: "12"
          memory: "64Gi"
          nvidia.com/gpu: "1"
```

Check the `requests` and `limits` blocks first, since you control both. A mismatch between them keeps the pod out of Guaranteed QoS. The toleration lets the pod land on the GPU taint. The node selector keeps it in the online inference pool. Those two lines answer the eligibility question from the four placement questions, and the resource block answers the capacity question. Read the manifest against those questions, and the numbers will make sense.

#### 3. Diagnosing Pending pods and slow running pods

A Pending GPU pod tempts engineers to assume the cluster is out of GPUs, and to scale up a node pool for no reason. Often the cluster has GPUs to spare. The scheduler can reject nodes for several independent reasons, including capacity, taints and label selectors. Read the full FailedScheduling event first. It gives the exact per-node breakdown, and the counts add up to the total number of nodes.

```bash
# 1. Inspect predicate breakdown for a Pending GPU pod (untested here)
kubectl describe pod train-worker-2 | tail -8
```

Expected output:

```text
Events:
  Type     Reason            Age   From               Message
  ----     ------            ----  ----               -------
  Warning  FailedScheduling  40s   default-scheduler  0/12 nodes are available:
    4 Insufficient nvidia.com/gpu, 6 node(s) had untolerated taint
    {pool: inference-only}, 2 node(s didn't match Pod's node affinity/selector.
```

Read the message as a small table. Each clause names one reason and the number of nodes that failed for it. A GPU clause means the pool is full. A taint clause means those nodes are protected for another workload. An affinity or selector clause means the pod asked for labels that some nodes do not carry. The fix differs for each, so the message also tells you which team to talk to.

A different symptom shows up in running workers. If a training worker's step times are three or four times slower than identical pods on other nodes, check the GPU peer topology inside the container. The pod is Running, so the scheduler is not the problem. The question is what the two GPUs can reach each other through.

```bash
# 2. Compare peer GPU interconnect inside the slow worker container (untested here)
kubectl exec train-worker-2 -- nvidia-smi topo -m | head -4
```

Expected output on a degraded placement:

```text
        GPU0  GPU1  CPU Affinity  NUMA Affinity
GPU0     X    PHB   0-31          0
GPU1    PHB    X    32-63         1
```

Here GPU0 and GPU1 talk across a PCIe host bridge, and they sit on different NUMA nodes. That explains the severe collective slowdown, compared with an NVLink peer pair. A healthy placement for the same two GPUs shows NV12 or NV18 in the cell between them. If the cell shows PHB, the fix is in the placement, not the code. Do not start with the training script.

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
| 7 | Training step time is spiky, with GPU utilization dropping between batches | The GPU utilization graph shows a sawtooth that drops close to zero between steps. The placement is aligned. | **Host data path boundary.** The DataLoader uses pageable memory, so the driver copies each batch through a staging buffer, or the memlock limit is too low to pin memory. | Set `pin_memory=True` with `non_blocking=True`, and raise `ulimit -l` to unlimited in the container. Recheck host-to-device bandwidth. |
| 8 | Each new job takes 1 to 2 seconds longer to start, and MIG settings disappear between jobs | Cold starts are slow, and MIG layouts reset when no process holds `/dev/nvidia*` open. | **Persistence boundary.** The driver state is released when the last process closes the device. | Enable `nvidia-persistenced` on the node (`systemctl enable nvidia-persistenced`). |
| 9 | DataLoader workers hold extra GPU memory, and each worker uses its own CUDA context | Memory use is higher than the model needs, and each DataLoader worker shows a CUDA context. | **Worker initialization boundary.** Code in `worker_init_fn` called a `torch.cuda` function, which created a context inside each CPU worker. | Keep GPU calls in the parent process. In the worker, set only the CPU binding. |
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

### Hands-on lab

#### Venue and scope

This lab runs locally, so you need no cluster. Two Python 3 standard-library scripts do the work, in the handbook repository. Together they simulate six things: cross-NUMA memory latency, topology matrix link ranking, Guaranteed QoS and static CPU Manager eligibility, Topology Manager admission policies, dual-socket Triton pod packing, and scheduler predicate breakdown. Each simulation is a small model of one rule in this part. Change an input, and see the rule respond. The commands that target a real cluster were not run on one. Check them on your own hardware before you rely on them.

#### Step 1: Run the self-checking GPU scheduling and topology lab

Run the lab from the repository root. It runs 25 checks and prints PASS or FAIL for each one. The checks cover the arithmetic in this part, so a passing run means the simulator agrees with the numbers above.

```bash
python3 code/part11/gpu_scheduling_and_topology_lab.py
```

The output below shows what a passing run prints.

```text
=== Lab: GPU Scheduling, Topology Manager, CPU & NUMA Alignment ===
  [PASS] Cross-NUMA memory latency rises from ~80 ns to ~139 ns (~75% increase, 73.75% exact)
  [PASS] nvidia-smi topo -m ranks X (self) faster than NV12 (NVLink), which is faster than PIX (same PCIe switch)
  [PASS] PCIe topology hierarchy orders PIX < PXB < PHB < NODE < SYS (cross-socket UPI/xGMI slowest)
  [PASS] Pod with integer CPU (16==16) and matching memory (65536==65536 MiB) gets Guaranteed QoS and static CPU pinning
  [PASS] Guaranteed Pod with fractional CPU (15.5) does NOT receive exclusive static CPU pinning
  [PASS] Pod with CPU request (8) != limit (16) is Burstable and excluded from static CPU pinning
  [PASS] Pod with no CPU/memory requests or limits is BestEffort (highest eviction risk)
  [PASS] single-numa-node rejects Pod on Node A (GPU on NUMA 0, NIC on NUMA 1) with TopologyAffinityError
  [PASS] restricted policy also rejects unaligned Pod on Node A with TopologyAffinityError
  [PASS] best-effort admits Pod on Node A despite cross-NUMA split between GPU 0 and NIC 1
  [PASS] none policy admits Pod on Node A without NUMA alignment
  [PASS] single-numa-node admits Pod on Node B where NUMA 0 has 8 CPUs, 1 GPU, and 1 NIC aligned
  [PASS] When NUMA 0 uses 4x16=64 cores and NUMA 1 has only 14 free cores, Pod 5 fails with TopologyAffinityError leaving 4 GPUs idle
  [PASS] When 2 cores on NUMA 1 are used by OS daemons (62 free), 3 Pods take 48 cores leaving 14 cores (< 16) and blocking the last Pod
  [PASS] Right-sizing Triton Pods from 16 cores to 12 cores (4x12=48 cores/socket) admits all 8 Pods under single-numa-node
  [PASS] FailedScheduling event on train-worker-2 decomposes 12 nodes into 4 insufficient GPU, 6 untolerated taint, and 2 affinity mismatch
  [PASS] PCIe Gen5 x16 (64 GB/s per direction) doubles PCIe Gen4 x16 (32 GB/s per direction)
  [PASS] H100 HBM3 bandwidth (3350 GB/s) is >52x higher than a single PCIe Gen5 x16 link (64 GB/s)
  [PASS] NVLink 5.0 delivers 18 x 100 GB/s = 1.8 TB/s per GPU (~130 TB/s across 72 GPUs in GB200 NVL72)
  [PASS] Dual-chip NVSwitch 4.0 tray provides 144 NVLink 5.0 ports and 14.4 TB/s switching capacity
  [PASS] Two nvidia.com/mig-2g.45gb slices on a 132-SM GPU allocate 2 x ~38 SMs = ~76 SMs and must co-reside on 1 node
  [PASS] tcmalloc TCMALLOC_MAX_TOTAL_THREAD_CACHE_BYTES=((512*1024*1024)) equals 536,870,912 bytes (512 MiB)
  [PASS] Topology link classifier covers all 9 nvidia-smi topo -m states (X, NV18, NV12, NV4, PIX, PXB, PHB, NODE, SYS)
  [PASS] With 12 cores/Pod (48 cores used per 62-core available socket), 14 cores remain free per NUMA node for OS/system daemons
  [PASS] Cross-NUMA memory access adds 59.0 ns per access (139 ns - 80 ns)

Summary: 25 passed, 0 failed out of 25 checks.
```

A passing run prints one PASS line per check. The checks cover the latency increase (80 to 139 ns, or 73.75 percent), the link order (X, then NV12, then PIX), the PCIe hierarchy (PIX, PXB, PHB, NODE, SYS), the QoS classes (integer 16 with matching memory gets Guaranteed; 15.5 does not get pinning; 8 against 16 is Burstable; no requests is BestEffort), the four Topology Manager policies on Node A and Node B, the 4-by-16 packing failure, the 12-core fix, the FailedScheduling breakdown (4, 6 and 2), the bandwidth ratios, the MIG slice math, and the 512 MiB tcmalloc value. The summary reads `Summary: 25 passed, 0 failed out of 25 checks`. If a line reads FAIL, that rule is the first place to look, before you trust any other answer from the simulator.

### Exercises

1. Start with the cross-NUMA latency calculation. Call `compute_numa_latency_penalty(80.0, 139.0)` in the scheduling module. Compute the exact nanosecond penalty, then the exact percentage increase. Compare the result with the rounded benchmark figure.
2. Check QoS and CPU pinning eligibility. Use `classify_pod_qos_and_cpu_pinning()` on three pods. Test integer CPU 16 and 16, with matching memory of 65536 and 65536 MiB. Test fractional CPU 15.5 and 15.5. Test unequal CPU 8 and 16. Which pod gets exclusive static CPU pinning?
3. Compare two admission policies on Node A. Socket 0 has 8 free CPUs and 1 free GPU. Socket 1 has 1 free NIC. Use `evaluate_topology_manager_admission()` under `single-numa-node`, then under `best-effort`. Which policy rejects the pod?
4. Test the Triton packing problem. Call `simulate_dual_socket_hgx_pod_packing()` for 8 pods on a dual-socket server with 62 usable cores and 4 GPUs per socket. Start with 16 cores per pod. How many pods are admitted, and how many GPUs stay idle? Run it again with 12 cores per pod. What changes?
5. Run `parse_failed_scheduling_event()` on the 12-node failure message for `train-worker-2`. Which node count shows a capacity shortage? Which shows pool isolation? Which shows a selector mismatch?
6. Finish with the MIG slice math, using the 132-SM Blackwell B200 profile table. Calculate the SM count for `2g.45gb`, its HBM memory, its copy engines, and the maximum instances per GPU. Repeat the steps for `3g.90gb`.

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
<summary>**3. How much latency does crossing a NUMA boundary add to host memory access in the benchmark cited in this part, and how much training throughput can CPU and NUMA pinning recover?**</summary>

In that benchmark, local NUMA memory access takes about 80 ns. Remote cross-socket access takes about 139 ns. That is an increase of 59 ns, or about 75 percent. The exact figure is 73.75 percent. Removing cross-NUMA traffic and OS core migrations through CPU and NUMA pinning yields 5 to 10 percent training throughput gains.
</details>

<details>
<summary>**4. Compare the bandwidth of H100 HBM3, Blackwell NVLink 5.0 (and GB200 NVL72), Hopper NVLink 4.0, PCIe Gen5 x16, and PCIe Gen4 x16.**</summary>

- H100 HBM3 delivers 3,350 GB/s of internal memory bandwidth.
- NVLink 5.0 on Blackwell delivers 1.8 TB/s, or 1,800 GB/s, bidirectional per GPU, across 18 links at 100 GB/s each. A dual-chip NVSwitch 4.0 tray provides 144 ports and 14.4 TB/s. GB200 NVL72 connects 72 GPUs at 130 TB/s total.
- NVLink 4.0 on Hopper H100 delivers 900 GB/s bidirectional per GPU, compared with 600 GB/s on A100 NVLink 3.0.
- PCIe Gen5 x16 provides 64 GB/s per direction, double the 32 GB/s per direction of PCIe Gen4 x16.
</details>

<details>
<summary>**5. What do the codes X, NV12, PIX, PXB, PHB, NODE, and SYS mean in `nvidia-smi topo -m` output?**</summary>

- `X` means the same physical GPU.
- `NV12`, `NV4`, and `NV18` mean the devices are connected through 12, 4, or 18 bonded NVLink links.
- `PIX` means the devices are connected through at most one PCIe switch. That enables direct peer-to-peer DMA, bypassing the CPU root complex.
- `PXB` means the devices are connected through several cascaded PCIe switches, without crossing a PCIe host bridge.
- `PHB` means the devices are connected through the same PCIe host bridge inside one CPU root complex.
- `NODE` means the devices are connected across PCIe host bridges within a single NUMA node.
- `SYS` means the devices are connected across the link between NUMA nodes (UPI, QPI or xGMI). It is the slowest host path.
</details>

<details>
<summary>**6. Why is a PIX path between GPU 0 and NIC 0 much better than a NODE or SYS path for multi-node training?**</summary>

A PIX path puts GPU 0 and NIC 0 behind one shared PCIe switch chip. GPUDirect RDMA traffic can then flow directly between GPU memory and the network card, without touching the CPU root complex. On a NODE or SYS path, every byte crosses the CPU root complex, and possibly the link between sockets. That can cut network throughput by up to 50 percent.
</details>

<details>
<summary>**7. What three conditions must all be true for a Kubernetes pod to receive exclusive pinned CPU cores from the kubelet CPU Manager?**</summary>

The kubelet must use `cpuManagerPolicy: static`. The pod must be Guaranteed QoS, which means every container sets `resources.requests` equal to `resources.limits` for both CPU and memory. The requested CPU must be a whole positive integer, such as 12 or 16. For example, `cpu: "16"` qualifies, while 15.5 does not.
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
<summary>**10. Why does `pin_memory=True` in the PyTorch DataLoader speed up host-to-device transfers by 2 to 3 times, and which Linux limit must be raised in containers to support it?**</summary>

Setting `pin_memory=True` allocates page-locked host RAM. The GPU's DMA engine can then copy batches directly over PCIe with `non_blocking=True`. That avoids staging data through pageable buffers, and it reaches 2 to 3 times the host-to-device bandwidth. Linux limits how much memory a process can lock, through `ulimit -l`. So you must set memlock to `unlimited` in containers.
</details>

<details>
<summary>**11. Why does the benchmark in this part recommend 2 MB transparent hugepages (THP) for GPU training, but recommend turning THP off (`transparent_hugepage=never` or `madvise`) for latency-sensitive LLM inference?**</summary>

For training, backing large memory allocations with 2 MB or 1 GB pages, instead of 4 KB pages, reduces TLB misses and page-fault overhead. That gives roughly a 3 to 5 percent training throughput gain. For latency-sensitive inference, the kernel's background THP compaction and defragmentation can add unpredictable pauses. Those pauses hurt tail latency in online LLM inference.
</details>

<details>
<summary>**12. Why must PyTorch DataLoader workers set their own CPU and NUMA affinity inside `worker_init_fn`, rather than inherit it from the parent? Which API must never be called inside `worker_init_fn`?**</summary>

Across Python spawn and exec boundaries, the parent's `numactl` CPU and memory settings are not reliably inherited by child DataLoader processes. So `worker_init_fn` must set the binding itself, using `psutil.Process(os.getpid()).cpu_affinity(cpus)` and `libnuma`. Never call `torch.cuda` functions inside `worker_init_fn`, because that creates duplicate CUDA contexts inside CPU data-loader workers.
</details>

<details>
<summary>**13. How do CPU C-states (such as C6) and the Linux CPU frequency governor cause GPU idle gaps, and how do you prevent them?**</summary>

When a CPU core is idle while the GPU computes a batch, power-saving governors can slow the core down, or put it in a deep sleep state such as C6. Waking the core back to the active state C0 to dispatch the next CUDA kernel adds microsecond delays. Those delays show up as idle gaps between GPU kernels. Setting `cpupower frequency-set -g performance`, and disabling deep C-states in BIOS, keeps cores awake at full frequency.
</details>

<details>
<summary>**14. How do the jemalloc and tcmalloc settings reduce CPU data-preparation jitter on GPU servers?**</summary>

- jemalloc: `MALLOC_CONF="narenas:8,dirty_decay_ms:10000,muzzy_decay_ms:10000,background_thread:true"` spreads allocations across several arenas, and delays giving freed pages back to the OS.
- tcmalloc: `TCMALLOC_MAX_TOTAL_THREAD_CACHE_BYTES` set to 512 MiB and `TCMALLOC_RELEASE_RATE=16` enlarge the per-thread caches. Data-loader threads then avoid global locks and kernel calls.
</details>

<details>
<summary>**15. Why should datasets and checkpoint folders be bind-mounted into GPU containers, instead of read and written inside the container's root filesystem?**</summary>

Container root filesystems use union overlay filesystems with copy-on-write behavior. They add lookup and copy overhead on reads and writes. A bind mount of host NVMe or network storage skips OverlayFS completely. Using `O_DIRECT` or `io_uring` for checkpoints, and calling `posix_fadvise` with `POSIX_FADV_DONTNEED`, also prevents page-cache stalls.
</details>

<details>
<summary>**16. What does `nvidia-persistenced` do, and how much cold-start delay does it remove when a GPU job starts?**</summary>

The `nvidia-persistenced` daemon keeps the NVIDIA driver state and hardware context loaded, even when no process has `/dev/nvidia*` open. That removes the 1 to 2 second driver re-initialization delay at job start. It also keeps active MIG slice settings between jobs.
</details>

<details>
<summary>**17. On a Blackwell B200 GPU (132 SMs), why does a pod asking for `nvidia.com/mig-2g.45gb: "2"` (about 76 SMs) stay Pending when two different nodes each have one free 2g.45gb slice?**</summary>

A Kubernetes pod cannot span worker nodes. The cluster has 2 free `2g.45gb` slices in total, but the scheduler can place the pod only on a single node that has at least 2 free `nvidia.com/mig-2g.45gb` slices locally.
</details>

<details>
<summary>**18. Why does the benchmark in this part warn against MIG for multi-GPU distributed training, or for MoE expert-parallel inference?**</summary>

Under the current MIG driver architecture, including the R570-era guidance, cross-GPU MIG peer-to-peer transfers, cross-instance CUDA IPC, and NCCL collectives across MIG instances are unsupported. That forces inter-instance traffic onto slower host and network paths.
</details>

<details>
<summary>**19. In `kubectl describe pod train-worker-2`, the event says `0/12 nodes are available: 4 Insufficient nvidia.com/gpu, 6 node(s) had untolerated taint pool=inference-only, 2 node(s didn't match Pod's node affinity/selector`. How do you read those three numbers?**</summary>

- `4 Insufficient nvidia.com/gpu` means four nodes in the training pool are full, because of a capacity shortage.
- `6 untolerated taint` means six nodes belong to the protected online-inference pool. They correctly repelled this training pod, as designed.
- `2 node affinity mismatch` means two nodes failed the pod's label selector. The cause is either a missing label on those nodes, or a selector on the pod that is too narrow.
</details>

<details>
<summary>**20. Why can adding strict topology-aware constraints lower total cluster GPU utilization, and how does a service-class catalog manage that trade-off?**</summary>

Every hard placement constraint, such as a taint, a required node affinity, `single-numa-node`, or gang admission, shrinks the set of eligible sockets and nodes. That can leave healthy GPUs stranded when workloads do not divide evenly across socket boundaries. A service-class catalog keeps the strict topology rules for distributed training and online inference. It routes interactive development and batch inference to flexible pools.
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
