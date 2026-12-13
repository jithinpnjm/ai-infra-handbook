---
id: "tr-gpu-07"
title: "GPU end to end: from hardware to a running pod"
sidebar_label: "7. GPU end to end and triage"
sidebar_position: 7
description: "The full chain from a physical GPU to a running CUDA pod, with decision trees for a missing GPU, a pod with no GPU, and a slow job, a 10-minute read-only triage script, a cheat sheet, the Slurm version of the chain, and how to talk through triage in an interview."
---

# GPU end to end: from hardware to a running pod

In a live round, you will get a short problem such as "a GPU node is missing GPUs" or "a pod is not getting a GPU." The problem sounds like one thing. In fact, it can start at any layer in a long chain. The card, the driver, the device plugin, the scheduler and the container each own one link.

This chapter puts the whole chain in one place. It lists each layer in order. For each layer, it gives the one command that proves the layer is healthy and the usual way that layer breaks. Then it gives three decision trees, a short triage script, a cheat sheet, and the Slurm version of the same chain. The chapter ends with the things to say out loud and the things to hand over to a vendor.

The facts here come from the other GPU chapters and the Kubernetes chapters of this book. Where a command was not run on a real GPU host, the text says so.

## 6.22 GPU end to end: from hardware to a running pod

### Basics before you start

In simple words, a GPU job needs a long chain of parts to work. Each part depends on the part below it. If one link breaks, the symptom often shows up higher in the chain, far from the real cause. That is why you start at the bottom and move up.

Some terms come up often in this part.

- PCIe. The bus that connects the GPU card to the server's main board. The card shows up on PCIe as a device.
- NVLink. A fast link between GPUs in the same server. It is faster than PCIe for GPU to GPU traffic.
- NVSwitch. A switch chip that links many GPUs with NVLink. Large GPU servers need a Fabric Manager to set it up.
- Kernel module. A piece of driver code loaded into the Linux kernel. The NVIDIA modules are named `nvidia`, `nvidia_uvm`, `nvidia_modeset` and `nvidia_peermem`.
- Device file. A file under `/dev` that a program uses to talk to a device. GPU device files look like `/dev/nvidia0`, `/dev/nvidiactl` and `/dev/nvidia-uvm`.
- Device plugin. A small program on each Kubernetes node. It finds the GPUs and tells the kubelet how many are healthy.
- Kubelet. The agent on each Kubernetes node that starts pods and talks to the device plugin.
- Allocatable. The number of a resource, such as `nvidia.com/gpu`, that the scheduler can hand out on one node.
- Scheduler. The part of Kubernetes that picks a node for each new pod.
- Container runtime. The software that starts containers, such as containerd.
- CDI (Container Device Interface). A file that lists the GPU devices a container may use. The NVIDIA tools write it to `/var/run/cdi/nvidia.yaml`.
- Xid. An error code that the NVIDIA kernel driver writes to the kernel log. The code number matters most.
- CUDA. The NVIDIA programming platform. PyTorch uses it to run work on a GPU.
- NCCL. The library that GPUs use to talk to each other in multi-GPU and multi-node jobs.

A small example helps. A pod asks for one GPU. The scheduler places it on node A. Node A still has to give it one card, and the container still has to see that card's device file. If the device file is missing, the pod starts, but PyTorch then reports that no CUDA device exists.

The rule for this whole chapter is simple. Prove each layer is healthy, from the bottom up, before you touch anything higher. Do not restart the top layer first, because a restart can erase the logs that show the real cause.

### 1. The full chain, layer by layer

In simple words, this section lists the layers from the card up to the application. Read it as a stack. Each layer has one job, one proof command, one usual failure, and one way that failure looks from above.

Here is the order, from the hardware to the application.

1. Physical GPU, PCIe and NVLink.
2. Firmware and BIOS settings.
3. Kernel and driver.
4. Fabric Manager (NVSwitch systems only).
5. nvidia-persistenced.
6. CUDA user-space libraries.
7. Container runtime, NVIDIA container toolkit and CDI.
8. Kubernetes device plugin.
9. GPU Feature Discovery labels.
10. Node allocatable.
11. Scheduler.
12. Kubelet device allocation.
13. The container sees `/dev/nvidia*` and `NVIDIA_VISIBLE_DEVICES`.
14. Application, CUDA and NCCL.

#### Layer 1: physical GPU, PCIe and NVLink

What it does. The GPU card sits in a PCIe slot. Within a multi-GPU server, GPUs may also link to each other with NVLink. The kernel and the driver both depend on this layer.

The proof command. `lspci -Dnn | grep -i nvidia` lists the NVIDIA cards that the kernel sees. The vendor ID for NVIDIA is `10de`. For the link speed, use `lspci -vv` and compare `LnkSta` (negotiated) with `LnkCap` (capability).

The typical failure. The card drops off the bus, which the driver reports as Xid 79. A link can also train down to a lower speed or width. The card then still works, but copies to and from the host are slow.

What it looks like above. Fewer GPUs in `nvidia-smi`, or host-to-GPU copies that are slow with no error.

#### Layer 2: firmware and BIOS settings

What it does. The server firmware (BIOS) decides how the card's memory window is set up. Three settings matter most in this chapter.

- IOMMU. A unit that maps device memory addresses. It is on or off in the BIOS and in the kernel boot options. Many systems use the pass-through mode (`iommu=pt`) for GPU work.
- ACS (access control services). A PCIe feature that can block direct device to device traffic. For GPUDirect RDMA, ACS is turned off for the path between the GPU and the network card.
- MMIO (memory-mapped I/O). The part of the address space where a device's registers and memory windows appear to the CPU. For GPUs, the large window is called BAR1 (base address register). The BIOS setting for large windows is named Above 4G Decoding.

The proof. The kernel and driver show the result. The card appears in `lspci`, and GPUDirect RDMA works in a benchmark. This chapter does not give one BIOS command. Check these settings in the vendor BIOS menu.

The typical failure. A BIOS setting is off, or ACS is on in the wrong path. The GPU still works for normal CUDA jobs. Multi-node traffic then falls back to a host copy.

What it looks like above. NCCL logs show the network path as `NET/IB` without GPUDirect RDMA. In the source material, that path ran at about 50 Gbps on a 400G InfiniBand link, while a raw `ib_write_bw` test reached about 390 Gbps.

#### Layer 3: kernel and driver

What it does. The kernel modules `nvidia`, `nvidia_uvm`, `nvidia_modeset` and `nvidia_peermem` run the GPU at the kernel level. They create the device files and manage memory. `nvidia_uvm` handles unified memory, `nvidia_modeset` handles display modes, and `nvidia_peermem` supports GPUDirect RDMA.

The proof command. `lsmod | grep -E '^nvidia'` lists the loaded modules. Then `nvidia-smi -L` lists the GPUs that the driver sees. Then `journalctl -k | grep -iE 'nvrm|nvidia|xid' | tail -n 50` shows the driver's own messages.

The typical failure. An old kernel module stays loaded after a newer user-space driver is installed. The log then shows `NVRM: API mismatch`. Another failure is a hardware start failure, which the log shows as `RmInitAdapter failed`.

What it looks like above. The device plugin logs `Driver Not Loaded` or `could not load NVML library`. The node shows zero allocatable GPUs. Or the node shows capacity 8 with no allocatable line.

#### Layer 4: Fabric Manager (NVSwitch systems only)

What it does. On a server with NVSwitch, such as an 8-GPU HGX system, the Fabric Manager sets up the NVLink switch fabric. Until it runs, the GPUs cannot use NVLink between each other. The service is called `nvidia-fabricmanager`.

The proof command. `systemctl status nvidia-fabricmanager.service`. The service should be active. Its version must match the driver branch, which you can check with `dpkg -l | grep -E 'nvidia-driver|nvidia-fabricmanager'`.

The typical failure. The service is stopped, its version does not match the driver, or it lost a race at boot. The source material shows that `kubelet` can start before the Fabric Manager is ready. A drop-in file can make `containerd` and `kubelet` wait for it.

What it looks like above. `nvidia-smi topo -m` shows `SYS` or `PIX` where it should show `NV18`. A multi-GPU job fails at start with a peer-to-peer error. The kernel log may show Xid 74.

#### Layer 5: nvidia-persistenced

What it does. The persistence daemon, `nvidia-persistenced`, keeps the GPU initialized when no program is using it. Without it, the driver tears the GPU state down when idle. The next program then waits for the setup again.

The proof command. `nvidia-smi --query-gpu=index,name,persistence_mode --format=csv`. Each line should read `Enabled`. `systemctl is-active nvidia-persistenced` should print `active`.

The typical failure. The daemon is not enabled on the node image, or it was never started after a reboot. The legacy setting `nvidia-smi -pm 1` is a fallback. It must be set again at every boot.

What it looks like above. Each container start pauses for seconds. Health probes time out now and then. The first CUDA call after an idle period is slow.

#### Layer 6: CUDA user-space libraries

What it does. The user-space driver library, `libcuda.so.1`, comes from the host driver. The CUDA runtime library, `libcudart.so`, can come from the container image. The runtime must match the driver in a compatible way.

The proof command. Inside the container, `nvidia-smi -L` should list the GPU. A check of the dynamic linker, such as `ldconfig -p | grep -E 'libcuda|libcudart'`, shows which libraries the program loads. That linker command was not run on a GPU host for this chapter, so check the output format on your system.

The typical failure. The CUDA runtime in the image is newer than the host driver can support. The error text says that the CUDA driver version is insufficient. Another failure is a stale library after a base-image update.

What it looks like above. `torch.cuda.is_available()` returns `False`, or PyTorch raises a CUDA initialization error at start.

#### Layer 7: container runtime, NVIDIA container toolkit and CDI

What it does. The container runtime starts the container. The NVIDIA container toolkit adds the GPU device files and driver libraries to the container when it starts. The CDI file is a list of those devices. It is written at `/var/run/cdi/nvidia.yaml`. Each device has a name such as `nvidia.com/gpu=0`, and `nvidia.com/gpu=all` means every GPU on the node.

The proof commands. `nvidia-ctk cdi list` should list the device names. `ls -l /var/run/cdi/nvidia.yaml` should show the file. On the node, `sudo crictl inspect` on the container shows a `devices` list in its output.

The typical failure. The CDI file is stale, because the GPUs or the driver changed after it was written. Or the toolkit wrote its settings to the wrong containerd config path. Either way, the devices list in `crictl inspect` is empty.

What it looks like above. The pod is Running, but PyTorch fails with `CUDA_ERROR_NO_DEVICE`. `nvidia-smi` is not found inside the container. A container start event may show a hook error such as `no such device`.

#### Layer 8: Kubernetes device plugin

What it does. The NVIDIA device plugin finds the healthy GPUs with NVML, the NVIDIA management library. It registers with the kubelet over a gRPC socket. Then it advertises the GPUs as the extended resource `nvidia.com/gpu`. When a pod is started, the kubelet calls the plugin's Allocate step to pick the device for that pod.

The proof command. Check the plugin pod's logs, which run as part of the device plugin DaemonSet in the GPU Operator namespace. Use `kubectl logs <nvidia-device-plugin-daemonset pod>`, and add `--previous` after a crash. Then check the node with `kubectl describe node <node>`.

The typical failure. The plugin crashes in a back-off loop. Or the plugin cannot reach the kubelet socket because of a wrong path or a security label. A plugin started without fail-on-init-error can also advertise zero GPUs with no error at all.

What it looks like above. Capacity still shows 8, but allocatable is missing or zero. The scheduler then reports `Insufficient nvidia.com/gpu`.

#### Layer 9: GPU Feature Discovery labels

What it does. GPU Feature Discovery (GFD) adds labels to each node. Examples are `nvidia.com/gpu.count`, `nvidia.com/gpu.product` and `nvidia.com/gpu.memory`. The labels tell the scheduler what kind of GPU a node has. They are used by `nodeSelector` and by node affinity rules in pods.

The proof command. `kubectl describe node <node>` lists the labels. Use the `nvidia.com/gpu` label names to find the GFD entries.

The typical failure. Labels are missing or do not match the model the pod asks for. This happens after a node joins the cluster before GFD has run, or after a manual label edit.

What it looks like above. A pod stays Pending with the clause `didn't match Pod's node affinity/selector`. The GPUs may be there and idle. The pod just cannot match the node labels.

#### Layer 10: node allocatable

What it does. Kubernetes keeps three numbers for `nvidia.com/gpu` on each node. Capacity is the number the plugin registered. Allocatable is the number that is healthy and free to hand out. The "allocated resources" section shows the sum that running pods have requested.

The proof command. `kubectl describe node <node>`, then read the three sections together. For a node with 8 GPUs and 6 used by pods, the result reads capacity 8, allocatable 8, and allocated 6.

The typical failure. Capacity is 8 with no allocatable line. This means the plugin registered earlier and then lost its registration. Allocatable 5 with capacity 8 means three GPUs are marked unhealthy.

What it looks like above. The scheduler reports `Insufficient nvidia.com/gpu` on this node, even though the physical card count is higher.

#### Layer 11: scheduler

What it does. The scheduler picks a node for each pending pod. For a GPU request, it counts the requested `nvidia.com/gpu` units against allocatable minus what other pods have requested. It does not look at GPU utilization. It also checks taints, node labels, affinity and resource fit.

The proof command. `kubectl describe pod <pod>`. Read the FailedScheduling event. It shows a count for each reason, such as `Insufficient nvidia.com/gpu`, `untolerated taint` and `didn't match Pod's node affinity/selector`. The counts add up to the number of nodes.

The typical failure. The pool really is full. Or nodes carry a taint the pod does not tolerate. Or the pod asks for labels that no node has.

What it looks like above. The pod is Pending. Nothing runs. The pod has no node name in its status.

#### Layer 12: kubelet device allocation

What it does. The kubelet is the agent that runs on each node. When the scheduler binds a GPU pod to the node, the kubelet asks the device plugin for the device to use. The plugin then returns the device details that the container runtime needs.

The proof command. Check the kubelet logs on the node for device allocation and registration messages. On a systemd host this is usually `journalctl -u kubelet` (not verified on a GPU host for this chapter). Then check the pod with `kubectl describe pod <pod>` for a sandbox or hook error.

The typical failure. The kubelet cannot reach the plugin's socket. The request times out with `context deadline exceeded`. The pod then stays in an error or start state.

What it looks like above. The pod starts with an event that names the device plugin or a failed hook. The pod does not run its entrypoint.

#### Layer 13: the container sees `/dev/nvidia*` and `NVIDIA_VISIBLE_DEVICES`

What it does. Inside the running container, the device files and the environment variable must be in place. `/dev/nvidia0` and the control files must exist. The environment variable `NVIDIA_VISIBLE_DEVICES` tells the toolkit which GPUs to expose. A value of `none` hides every GPU.

The proof commands. Run these inside the pod:

```bash
kubectl exec <pod> -- ls -l /dev/nvidia*
kubectl exec <pod> -- nvidia-smi -L
kubectl exec <pod> -- env | grep NVIDIA_VISIBLE_DEVICES
```

The typical failure. The device files are missing, the variable is unset, or the variable is `none`. The CDI or runtime settings from layer 7 are the usual cause.

What it looks like above. PyTorch cannot find a CUDA device, or `nvidia-smi` is not found in the container.

#### Layer 14: application, CUDA and NCCL

What it does. The application calls CUDA to run work on the GPU. In a multi-GPU job, NCCL moves data between GPUs over NVLink, PCIe or the network.

The proof commands. Inside the application, `torch.cuda.is_available()` should return `True`, and `torch.cuda.device_count()` should show the expected count. For a multi-GPU job, the NCCL debug log shows which transport each GPU uses.

The typical failure. A slow path is used, such as `SYS` or `PIX` between GPUs. Or a process hangs in a collective call because one rank stopped. Or the data loader is too slow.

What it looks like above. The job is slow, or it hangs with the step counter stuck. GPU utilization may still look high, which is misleading.

### 2. Decision tree A: a GPU node is missing GPUs

In simple words, this tree is for the case where a node shows fewer GPUs than it should. Work from the hardware up. Count the cards first. Then count what the driver sees. Then count what Kubernetes sees.

```mermaid
flowchart TD
    A["Node shows fewer GPUs"] --> B{"lspci count = expected?"}
    B -->|"No"| C["Hardware or PCIe: check Xid 79, BMC log, card seating"]
    B -->|"Yes"| D{"nvidia-smi -L count = expected?"}
    D -->|"No"| E["Driver: lsmod, NVRM and Xid lines, Fabric Manager"]
    D -->|"Yes"| F{"Kubernetes allocatable = expected?"}
    F -->|"No"| G["Plugin or health: describe node, plugin logs"]
    F -->|"Yes"| H["Count is fine: the fault is in the pod or the schedule"]
    C --> I["Cordon, drain, collect evidence, escalate"]
    E --> I
    G --> I
```

Step 1. Count the cards on the PCIe bus.

```bash
lspci -Dnn | grep -i nvidia
```

What the output tells you. If you expect 8 cards and see 8 lines, the hardware layer is present. If you see fewer lines, the card is gone from the bus. Check the kernel log for Xid 79 and for `RmInitAdapter failed`. Check the BMC event log with `ipmitool sel list` for power or PCIe events. A card that is gone from PCIe is a hardware problem, so drain the node and escalate.

Step 2. Count what the driver sees.

```bash
nvidia-smi -L
lsmod | grep -E '^nvidia'
journalctl -k | grep -iE 'nvrm|nvidia|xid' | tail -n 50
```

What the output tells you. If `lspci` shows 8 cards and `nvidia-smi -L` shows 7, the driver failed to start one device. Look for `RmInitAdapter failed` or an Xid line that names the bus address. If `nvidia-smi` itself fails, check that the modules are loaded. `NVRM: API mismatch` means an old module is still loaded after an upgrade. That needs a drain and a reboot, not a plugin restart.

Step 3. Read the Xid lines and classify them.

Use the three-tier rule from the GPU health work. Tier 1 codes are early warnings, such as 63, 92 and 45. Tier 2 codes usually point at the program, such as 13, 31, 32, 43 and 94. Tier 3 codes mean the card needs service, such as 48, 61, 62, 64, 79 and 95. Xid 74 is an NVLink error and needs a look at both ends of the link.

What the output tells you. A tier 3 code means the node comes out of service now. Do not wait for more data before you drain it.

Step 4. For a multi-GPU server with NVSwitch, check Fabric Manager.

```bash
systemctl status nvidia-fabricmanager.service
```

What the output tells you. If the service is not active, GPUs can be present but unable to use NVLink. The fix is to start the service after checking that its version matches the driver. Then check `nvidia-smi topo -m` again.

Step 5. Compare with what Kubernetes sees.

```bash
kubectl describe node <node>
```

Read the three sections for `nvidia.com/gpu`: Capacity, Allocatable and Allocated resources.

What the output tells you.

- Capacity 8 and Allocatable 5. Three GPUs are unhealthy. Check the plugin logs for health events.
- Capacity 8 and no Allocatable line. The plugin lost its registration. Check whether the plugin pod is crashing.
- No `nvidia.com/gpu` line at all. The plugin never finished registration on this node. Check `lspci` first, because a CPU-only node is also possible.

Step 6. Check the device plugin logs.

```bash
kubectl logs <nvidia-device-plugin-daemonset pod>
kubectl logs <nvidia-device-plugin-daemonset pod> --previous
```

What the output tells you. `Driver Not Loaded` or `could not load NVML library` points back to the driver layer. A socket error points at the kubelet layer. A plugin that runs but advertises zero GPUs points to a missing fail-on-init-error setting.

Step 7. Act in the right order.

1. Cordon the node so no new pods land on it. Use `kubectl cordon <node>`.
2. Drain the node so running pods move off it. Use `kubectl drain <node>` with the flags your cluster needs.
3. Save the evidence before any restart. Keep the `lspci`, `nvidia-smi`, kernel log and `kubectl describe node` output.
4. Run the approved host fix. For a stale module, that is a reboot. For a card that fell off the bus, that is a PCIe remove and rescan, then `dcgmi diag -r 3`.
5. Escalate to the hardware vendor if the card does not come back or if a tier 3 code repeats.
6. Do not uncordon the node until the count is right at every layer and the diagnostic passes.

The commands in step 4 for a PCIe remove and rescan are not given in the source chapters for this tree. Check the exact sysfs steps for your platform before you run them (unverified here).

### 3. Decision tree B: a pod is not getting a GPU

In simple words, this tree is for a pod that asks for a GPU and does not get one. There are two main cases. The pod is Pending and never starts, or the pod is Running and sees no GPU.

```mermaid
flowchart TD
    A["Pod asks for a GPU and does not get one"] --> B{"Pod state?"}
    B -->|"Pending"| C["describe pod: read FailedScheduling counts"]
    C --> D{"Which clause?"}
    D -->|"Insufficient nvidia.com/gpu"| E["Check allocatable vs requested across nodes"]
    D -->|"Untolerated taint"| F["Check taints and tolerations"]
    D -->|"Affinity or selector"| G["Check node labels from GFD"]
    B -->|"Running, no GPU"| H["exec: ls /dev/nvidia*, nvidia-smi -L, env"]
    H --> I{"Device files present?"}
    I -->|"No"| J["Check runtimeClass, CDI file, toolkit config, crictl devices"]
    I -->|"Yes"| K["Check library and application layer"]
```

Branch 1. The pod is Pending.

Read the scheduler event first.

```bash
kubectl describe pod <pod>
```

Look at the Events section. A message such as the following is typical.

```text
Warning  FailedScheduling  0/12 nodes are available:
  4 Insufficient nvidia.com/gpu, 6 node(s) had untolerated taint {pool: inference-only},
  2 node(s) didn't match Pod's node affinity/selector.
```

Read each clause as a count. The fixes differ, so the message also tells you which team to talk to.

- `Insufficient nvidia.com/gpu`. The GPU pool is full from the scheduler's point of view. Check the allocated count on each GPU node with `kubectl describe node`. Also check the pod's requests and limits. A pod with a request of 1 holds a whole GPU, even when that pod's process is idle.
- `untolerated taint`. The nodes are reserved for another workload, or they have a GPU taint. Check the pod's tolerations against the node taints.
- `didn't match Pod's node affinity/selector`. The pod asks for a label that the nodes do not carry. Check the GFD labels on the GPU nodes.

Also check the pod's resource section. The extended resource must appear in `limits` as a whole number. A pod with requests and no limits, or with mismatched numbers, is rejected before scheduling.

```bash
kubectl get pod <pod> -o yaml | grep -A4 resources
```

Branch 2. The pod is Running, but it has no GPU.

Check the inside of the container first.

```bash
kubectl exec <pod> -- ls -l /dev/nvidia*
kubectl exec <pod> -- nvidia-smi -L
kubectl exec <pod> -- env | grep NVIDIA_VISIBLE_DEVICES
```

What the output tells you.

- No `/dev/nvidia*` files. The runtime did not attach the devices. Go to the node side next.
- Device files exist, but `nvidia-smi` is not found. The driver tools are not mounted, so the container toolkit did not run for this pod.
- `NVIDIA_VISIBLE_DEVICES` is missing or `none`. The toolkit did not expose the GPUs.

On the node side, check the runtime. The pod's RuntimeClass names a handler, and that handler must exist in the containerd config.

```bash
kubectl get pod <pod> -o jsonpath='{.spec.runtimeClassName}{"\n"}'
sudo crictl inspect $(sudo crictl ps -q --name <container-name>) | grep -A4 '"devices"'
ls -l /var/run/cdi/nvidia.yaml
```

What the output tells you. An empty devices list means injection did not run. A RuntimeClass that names a handler the node does not have gives a sandbox error at start. A stale CDI file is fixed by regenerating it with `sudo nvidia-ctk cdi generate --output=/var/run/cdi/nvidia.yaml`, then restarting containerd. Test with a new pod, because a running pod keeps the devices it started with.

Branch 3. MIG.

A node with MIG (multi-instance GPU) turned on may advertise MIG resource names, such as `nvidia.com/mig-1g.5gb`, in place of plain `nvidia.com/gpu`. A pod that asks for the plain name may then never match the node. Check the node's allocatable for the MIG names with `kubectl describe node <node>`. Make the pod's request match the resource the node really advertises. If the MIG profile was never applied to the GPU, the node shows no MIG resource at all. Check that the profile is applied before you change the pod.

Branch 4. Topology rejection.

When the kubelet topology manager is set to a strict policy, it can reject a pod with `TopologyAffinityError`. The pod then fails even though GPUs are free. Check the topology policy in the kubelet config, and check which NUMA node the free GPUs sit on.

### 4. Decision tree C: a GPU job is slow or hangs

In simple words, this tree is for a job that runs but is too slow, or stops making progress. The main trap is that high GPU utilization can look healthy when the job is stuck. Look at several signals together.

```mermaid
flowchart TD
    A["Job slow or hung"] --> B{"Step counter moving?"}
    B -->|"No, util high"| C["Hang: find the rank that stopped, use Flight Recorder"]
    B -->|"Yes, but slow"| D{"Throttle reason active?"}
    D -->|"Yes"| E["Thermal, power cap, power brake or clock lock"]
    D -->|"No"| F{"Tensor activity?"}
    F -->|"High"| G["GPU is busy: check network and NCCL transport"]
    F -->|"Low"| H["Software or data path: data loader, copies, batch size"]
    F -->|"Middle"| I["Profile with a timeline profiler"]
```

Step 1. Is the GPU busy, or only reported busy?

```bash
nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits
```

Utilization only says that a kernel was running. It does not say how much of the GPU was used. For that, check the tensor activity metric from DCGM (the GPU health tool). A high number means the tensor cores worked. A very low number means the GPU did small work and spent time on overhead.

Step 2. Check throttle reasons.

```bash
nvidia-smi -q -d PERFORMANCE
```

Read the throttle reasons. A thermal reason points to cooling. A software power cap means someone set a lower power limit. A hardware power brake points to the power supply or the facility, so check the BMC with `ipmitool sel list` and `ipmitool sensor list`. A clock lock means someone set a clock on purpose and left it on. Clear it with `nvidia-smi -rgc`.

Step 3. Is it a hang or only slow?

A hang shows high utilization on every rank, while the step counter does not move. A stuck collective keeps the GPUs spinning. Find the rank that never entered the collective. The PyTorch Flight Recorder log of recent collective calls helps with this. A deadlocked kernel needs a deeper tool such as Nsight Systems or `cuda-gdb`.

Step 4. Check the network path used by NCCL.

Run the job with NCCL debug output on. The log shows which transport each connection uses. A line that says `NET/IB` with GPUDirect RDMA is the fast path. A line that says `NET/IB` without GDR means a host bounce, which is much slower. Also check that the GPU pairs inside the node use NVLink. `nvidia-smi topo -m` shows `NV18` for NVLink pairs. `PIX`, `PHB` or `SYS` mean the path goes through PCIe or the CPU, which is slower.

Step 5. Check the data loader and CPU placement.

A data loader that is too slow leaves the GPU waiting. Check the CPU and NUMA layout with `nvidia-smi topo -m`, which shows the CPU affinity and NUMA node of each GPU. A data loader on the wrong NUMA node can slow every batch. Bind the loader to the right NUMA node with `numactl`.

Step 6. Job slow only on one node.

Compare the slow node with a healthy peer. Run the same throttle, topology and persistence checks on both nodes. Check that both show the same `nvidia-smi topo -m` pattern. A PHB path between two GPUs on the slow node, while the peer shows NVLink, is a placement problem, not a code problem. Drain the slow node or move the job, and check the placement before you change the training script.

### Checkpoint questions (part 6.22, chain and decision trees)

<details>
<summary>**1. A node shows 8 cards in `lspci` but only 7 GPUs in `nvidia-smi -L`. Which layer do you suspect first?**</summary>

The driver layer. The card is on the PCIe bus, so the hardware is present. The driver failed to start one device. Check the kernel log for `RmInitAdapter failed` and for Xid lines that name that bus address.
</details>

<details>
<summary>**2. What is the first command to count the hardware, and what does a mismatch with `nvidia-smi -L` mean?**</summary>

The first command is `lspci -Dnn | grep -i nvidia`. A mismatch with `nvidia-smi -L` means the count is right at the PCIe layer but wrong at the driver layer. The problem is in the kernel module or in the driver start.
</details>

<details>
<summary>**3. What does the Capacity value of `nvidia.com/gpu` prove, and what does it not prove?**</summary>

Capacity is the number of devices the plugin registered. It does not prove that the plugin is still running, that every card is healthy, or that any GPU is free.
</details>

<details>
<summary>**4. Why does a multi-GPU NVSwitch server need the Fabric Manager?**</summary>

NVSwitch is the switch chip that links the GPUs with NVLink. The Fabric Manager programs that switch fabric. Without it, the GPUs cannot use NVLink between each other, and multi-GPU jobs fall back to slower paths or fail at start.
</details>

<details>
<summary>**5. What does `nvidia-persistenced` prevent, and what symptom does its absence cause?**</summary>

It keeps the GPU initialized when no program is using it. Without it, the first CUDA call after an idle period waits for the GPU setup again. Each container start can pause for seconds, and health probes can time out.
</details>

<details>
<summary>**6. Why does a stale `nvidia` kernel module after a driver upgrade cause a node to show zero allocatable GPUs?**</summary>

The newer user-space driver does not match the old kernel module. The log shows `NVRM: API mismatch`. The driver then cannot start, so the device plugin reports `Driver Not Loaded` and advertises no GPUs. The fix is a drain and a reboot, not a plugin restart.
</details>

<details>
<summary>**7. What is the CDI file, where is it written, and what does an empty devices list in `crictl inspect` mean?**</summary>

The CDI file lists the GPU devices a container may use. The NVIDIA tools write it to `/var/run/cdi/nvidia.yaml`. An empty devices list means the runtime did not attach any device to the container, so the CDI or toolkit settings are wrong.
</details>

<details>
<summary>**8. What does the device plugin do when the kubelet asks it to allocate a GPU for a pod?**</summary>

The kubelet calls the plugin over its gRPC socket. The plugin picks the device for that pod and returns the device details the container runtime needs. The pod then gets the right device files.
</details>

<details>
<summary>**9. What is GPU Feature Discovery, and why can a missing label leave a pod Pending even though the GPUs are present?**</summary>

GFD adds labels such as `nvidia.com/gpu.product` to each node. A pod with a node selector or affinity for that label cannot match a node that lacks it. The scheduler then reports `didn't match Pod's node affinity/selector`, even though the GPUs exist.
</details>

<details>
<summary>**10. Why must the `nvidia.com/gpu` request also appear in the pod's limits?**</summary>

Extended resources such as GPUs must have a whole-number limit. The scheduler counts the limit. A pod with requests but no limits is rejected by the API server before scheduling.
</details>

<details>
<summary>**11. Does the scheduler place a GPU pod based on GPU utilization?**</summary>

No. The scheduler counts requested `nvidia.com/gpu` units against allocatable. An idle GPU that a running pod has requested still counts as used. So a pod can be Pending with `Insufficient nvidia.com/gpu` while the cards look idle.
</details>

<details>
<summary>**12. A pod is Pending with 4 `Insufficient nvidia.com/gpu` and 6 `untolerated taint` clauses on a 12-node cluster. What do you do first?**</summary>

Read the clauses as counts. The 4 nodes are full, and the 6 nodes are reserved by a taint. Check the allocated GPUs on the four nodes, and check the taint on the six. Do not scale the GPU pool before you know which clause blocks the pod.
</details>

<details>
<summary>**13. A pod is Running, and `nvidia-smi` is not found inside it. What is your first check?**</summary>

Check `/dev/nvidia*` and `NVIDIA_VISIBLE_DEVICES` inside the container with `kubectl exec`. If the device files are missing, the toolkit did not inject the GPU into the container. Then check the node's runtime and CDI settings.
</details>

<details>
<summary>**14. The same manifest works on one node pool and fails on another. What is the likely cause?**</summary>

Version drift. The two pools may run different toolkit versions or different containerd handler settings. Compare `nvidia-ctk --version` and the runtime config on both pools. Use one node image and one GPU Operator policy for all pools.
</details>

<details>
<summary>**15. The first CUDA call after an idle period takes several seconds on every node. Which layer do you check?**</summary>

The persistence layer. Check `nvidia-smi --query-gpu=index,name,persistence_mode --format=csv` and confirm that `nvidia-persistenced` is active. A disabled daemon makes the driver tear down GPU state when idle.
</details>

<details>
<summary>**16. Eight GPUs on one board drop clocks together, and the throttle reason reads a power brake. What does that point to?**</summary>

A shared cause on the board, such as the power supply or the facility power. A single hot card points to cooling. Check the BMC system event log with `ipmitool sel list` and the sensors with `ipmitool sensor list`.
</details>

<details>
<summary>**17. High `GPU-Util` and a step counter that does not move point to what?**</summary>

A hang. The GPUs are spinning in a collective call while one rank never reaches it. Find the rank that stopped entering the collective, for example with the PyTorch Flight Recorder.
</details>

<details>
<summary>**18. `nvidia-smi topo -m` shows `PHB` between two GPUs that a pod uses. What does that tell you?**</summary>

The two GPUs talk through a PCIe host bridge, not NVLink. Their traffic is slower than an NVLink pair. Check the placement and the NUMA layout before you change the training code.
</details>

<details>
<summary>**19. In a missing-GPU incident, why should you not restart the device plugin first?**</summary>

A restart erases the logs and the pod state that show which layer broke. The fault may be in the kernel log or the hardware. Save the evidence from the bottom up first, then decide on the fix.
</details>

<details>
<summary>**20. Why is Xid 45 never the root cause in a log?**</summary>

Xid 45 is a cleanup message. The driver writes it after an earlier fault. Find the Xid line that came just before 45 in the kernel log, because that earlier line is the cause.
</details>

### 5. Ten-minute triage script and cheat sheet

In simple words, this section gives you a checklist you can run in about ten minutes. The script only reads state. It does not restart anything, change settings or cancel jobs. Run it on the node first, and run the kubectl part from a machine that has cluster access.

```bash
#!/usr/bin/env bash
# Read-only GPU node triage. It changes nothing.
# Usage: bash gpu_triage.sh <kubernetes-node-name>
NODE="${1:-$(hostname -s)}"

section() { printf '\n==== %s ====\n' "$1"; }

section "1. PCIe view: NVIDIA cards the kernel sees"
lspci -Dnn | grep -i nvidia || echo "no NVIDIA devices on PCIe"

section "2. Driver view: GPUs nvidia-smi sees"
timeout 20 nvidia-smi -L || echo "nvidia-smi failed: driver not usable"

section "3. Kernel modules loaded"
lsmod | grep -E '^nvidia' || echo "no nvidia modules loaded"

section "4. Recent Xid and NVRM lines"
journalctl -k | grep -iE 'nvrm|nvidia|xid' | tail -n 30

section "5. Persistence mode"
timeout 20 nvidia-smi --query-gpu=index,name,persistence_mode --format=csv

section "6. Services"
systemctl is-active nvidia-persistenced nvidia-fabricmanager containerd kubelet

section "7. Device files"
ls -l /dev/nvidia* 2>/dev/null || echo "no /dev/nvidia* files"

section "8. GPU topology"
timeout 20 nvidia-smi topo -m

section "9. CDI file"
ls -l /var/run/cdi/nvidia.yaml 2>/dev/null || echo "no CDI file at /var/run/cdi/nvidia.yaml"

section "10. Kubernetes view of the node"
if command -v kubectl >/dev/null 2>&1; then
  kubectl describe node "$NODE" | grep -A8 -E '^(Capacity|Allocatable|Allocated resources):'
else
  echo "kubectl not found on this machine"
fi
```

Read the output in the same order as the script. Layers 1 to 3 tell you about the hardware and the driver. Layer 4 and 5 tell you about the fabric and persistence. Layers 6 to 10 tell you about the services, the device files, the topology, the CDI file and what Kubernetes sees. Stop at the first layer that disagrees with the expected state, and work on that layer.

Some commands need root. Run the script with `sudo` when `journalctl -k` or `ls` on device files is blocked. The script was checked for syntax only (`bash -n`). It was not run on a GPU host for this chapter.

The cheat sheet below maps a symptom to the first command and the likely cause.

| Symptom | First command | Likely cause |
|---|---|---|
| Node shows fewer GPUs than expected | `lspci -Dnn \| grep -i nvidia` | Card fell off the bus or failed at start |
| `nvidia-smi` fails on the node | `lsmod \| grep -E '^nvidia'` | Module not loaded or API mismatch after upgrade |
| Xid lines in the kernel log | `journalctl -k \| grep -i xid` | Tier 3 code needs a drain and service |
| Multi-GPU job fails at start with peer-to-peer error | `systemctl status nvidia-fabricmanager.service` | Fabric Manager stopped or boot race |
| Each container start pauses for seconds | `nvidia-smi --query-gpu=index,persistence_mode --format=csv` | Persistence daemon not running |
| Capacity 8, no allocatable | `kubectl describe node <node>` | Plugin lost registration |
| Capacity 8, allocatable 5 | `kubectl logs <device plugin pod>` | Unhealthy GPUs reported by the plugin |
| Pod Pending, `Insufficient nvidia.com/gpu` | `kubectl describe pod <pod>` | Pool full by requests, not by use |
| Pod Pending, untolerated taint | `kubectl describe node <node>` (taints) | Node reserved for another workload |
| Pod Pending, affinity or selector | `kubectl describe node <node>` (labels) | GFD labels missing or wrong |
| Pod Running, no `/dev/nvidia*` | `kubectl exec <pod> -- ls -l /dev/nvidia*` | Toolkit or CDI injection failed |
| Pod Running, `nvidia-smi` not found | `sudo crictl inspect <container>` | Empty devices list, runtime settings wrong |
| `CUDA_ERROR_NO_DEVICE` at start | `kubectl exec <pod> -- nvidia-smi -L` | No device attached to the container |
| CUDA driver version insufficient | `nvidia-smi` on the host | Image CUDA newer than host driver |
| Job slow, util high | `nvidia-smi -q -d PERFORMANCE` | Throttle or clock lock |
| Job slow on one node only | `nvidia-smi topo -m` on both nodes | PHB or SYS path, placement problem |
| Job hung, step counter flat | PyTorch Flight Recorder log | One rank stopped in a collective |

### 6. The same chain on Slurm

In simple words, Slurm is the job scheduler used on many HPC and GPU clusters. It does not use Kubernetes. The same hardware, driver and CUDA layers sit under it. Only the scheduler and the device-control layers differ.

The Slurm version of the chain looks like this.

1. Hardware, PCIe, NVLink, driver and Fabric Manager. These are the same as in Kubernetes. Check them with the same commands.
2. GRES (generic resources). Slurm counts GPUs as a GRES. You declare them in two files. `slurm.conf` names the type and count on each node, for example `Gres=gpu:8`. `gres.conf` maps each GPU to its device file, such as `/dev/nvidia0`.
3. Node registration. The `slurmd` daemon on each node reports its hardware to the controller `slurmctld`. A wrong `RealMemory` or `CoresPerSocket` makes the node drain with a reason such as `Low RealMemory`.
4. Device constraints. `cgroup.conf` with `ConstrainDevices=yes` hides the unallocated `/dev/nvidia*` devices from a job. A job that asks for 2 GPUs on an 8-GPU node can only open its 2 devices.
5. Prolog and epilog. The prolog runs before a job and the epilog runs after it. A GPU reset or health check often lives here.
6. Container launch. Pyxis with `srun --container-image` runs a job inside a container. If the container shows `no devices found`, the NVIDIA hook is missing, and `NVIDIA_VISIBLE_DEVICES` is unset inside the container.

The Slurm commands for triage are these.

```bash
scontrol show node gpu01              # per-node state, Gres, CPU layout, and Reason if drained
sinfo -R                              # drain reasons for all nodes
sinfo -N -l                           # per-node state, one line each
scontrol show job 12345               # what the job asked for and where it runs
scontrol update nodename=gpu01 state=resume   # only after the node passes checks
```

Read the `Reason` field first when a node is drained. A reason that says a GPU is unhealthy means the same tree as Kubernetes tree A applies. A reason that says invalid configuration means the `slurm.conf` values do not match the hardware.

A job killed by a cgroup memory limit gives a memory-limit message in the step log. That is not a GPU fault. It is a request that was too small for the job.

Slurm and Kubernetes differ in one important way. Slurm uses the GRES count and the cgroup device rule to decide what a job can see. Kubernetes uses the extended resource count and the device plugin to decide what a pod can see. In both cases, the physical card must work first.

### 7. Communication: what to say and what to hand over

In simple words, a round is also a test of how you talk. The interviewer wants to hear your order of checks, your reasons, and your next step. Speak as you work. Say what you see, what it rules out, and what you do next.

#### What to say out loud while you triage

Use a short pattern for each step. Name the layer, say what the output shows, and say what you will do next. For example:

- "I see 7 GPUs in the driver but 8 cards on PCIe. So the fault is at the driver layer, not the hardware."
- "The pod is Pending with two clauses. Four nodes are full and six have a taint. I will look at the taint first, because it blocks more nodes."
- "Util is high but the step counter is flat. This looks like a hang, not a slow job. I want the rank that stopped."
- "Xid 79 is tier 3. I will cordon and drain before I collect more data, so the fault does not reach more jobs."

Say the impact early. Tell the panel how many nodes, GPUs or jobs are affected. Then say whether the pool still has room. A missing GPU on one node is a different problem from a full pool.

Say what you will not do yet. For example, say that you will not restart the device plugin before you read the kernel log. This shows that you know the order of the chain.

If you do not know a command or a flag, say so. Name the command you would use and what you expect it to show. Then say how you would check the flag against the driver version. That is a better answer than a guess.

Close each step with the result. Say whether the layer is healthy, and what you ruled out.

#### What to hand over when you escalate to the hardware vendor

A vendor support engineer needs facts, not a story. Send a short handover with these parts.

- Node name, rack or chassis position, and the server serial number.
- GPU index, PCI bus ID and UUID for each affected card.
- The exact Xid lines with timestamps, from `journalctl -k` or `dmesg`.
- The output of `lspci -Dnn | grep -i nvidia` and `nvidia-smi -L`, taken before any restart.
- The `dcgmi diag -r 3` result, or the reason it could not run.
- The BMC system event log from `ipmitool sel list`, for power or PCIe events in the same window.
- Driver and Fabric Manager versions, and the OS and kernel version.
- The support bundle your team collects, such as an NVDebug collection for the host and the BMC (the source chapters use this name; check its exact command on your system).
- What you already tried, in order, with the time of each step.
- The jobs that ran on the card in the window, and whether their output may be corrupted.

Also say what you did to protect the cluster. For example, say the node is cordoned and drained, and the other pods moved. That tells the vendor the risk is contained.

### How it fails

In simple words, these are the failures that cause the most trouble in the end-to-end chain. Many look like application errors at first. The cause usually sits one or two layers lower.

| # | Failure | Symptom | Root cause | Fix |
|---|---|---|---|---|
| 1 | Card gone from PCIe | `lspci` lists fewer NVIDIA cards. Xid 79 in the kernel log. | Hardware fell off the bus | Drain, save evidence, PCIe remove and rescan, `dcgmi diag -r 3`, RMA if it does not return |
| 2 | Stale kernel module after upgrade | Zero allocatable GPUs. `NVRM: API mismatch` in the log. | Old module loaded with a new user-space driver | Drain and reboot. Do not only restart the plugin. |
| 3 | Fabric Manager not running | Multi-GPU job fails at start. `topo -m` shows SYS or PIX. | Service stopped, version mismatch or boot race | Match the version, start the service, order it before kubelet |
| 4 | Persistence daemon off | Slow first CUDA call after idle. Probes time out. | Daemon not enabled in the node image | Enable `nvidia-persistenced` at boot |
| 5 | Stale CDI file | Pod Running, empty devices list in `crictl inspect`. | GPUs or driver changed after the file was written | Regenerate the CDI file, restart containerd, test with a new pod |
| 6 | Plugin hides a failure | Capacity present, allocatable zero, no error logged. | Plugin started without fail-on-init-error | Turn on fail-on-init-error so the crash shows up |
| 7 | Labels missing | Pod Pending with affinity or selector clause. | GFD did not run on the node, or the label was edited | Check the GFD labels and rerun GFD |
| 8 | Hang in a collective | Util high on every rank, step counter flat. | One rank stopped entering the collective | Find the missing rank with the Flight Recorder log |

#### Common mistakes

- Restarting the device plugin first, when the fault is in the kernel log.
- Scaling the GPU pool when the scheduler says the nodes are tainted or the labels do not match.
- Trusting utilization alone to show that a job is working.
- Returning a node to service before the count is right at every layer.

#### Interview angles

- "A node reports 7 of 8 GPUs. Where do you start?" Start at the PCIe layer with `lspci`, then the driver layer with `nvidia-smi -L`. Compare the counts before you touch Kubernetes.
- "A pod is Running but PyTorch says there is no CUDA device. What do you check?" Check `/dev/nvidia*` and `NVIDIA_VISIBLE_DEVICES` inside the container. Then check the CDI and the runtime on the node.
- "Why does a Pending pod with idle GPUs happen?" The scheduler counts requests, not utilization. A requested but idle GPU still counts as used.

### Checkpoint questions (part 6.22, triage, Slurm and communication)

<details>
<summary>**1. Why is Xid 79 a tier 3 code, and what is the first action?**</summary>

Xid 79 means the GPU fell off the PCIe bus. The card cannot be trusted while it is missing, and jobs on it fail. The first action is to cordon and drain the node, then try a PCIe remove and rescan. Run `dcgmi diag -r 3` before the node returns to service.
</details>

<details>
<summary>**2. Xid 92 appeared once in the log. Should you page someone at night?**</summary>

No. Xid 92 is a tier 1 early warning for a high rate of correctable memory errors. One event is not a reason to page. Track the weekly trend, and plan maintenance if the rate grows fast.
</details>

<details>
<summary>**3. What is the first action for Xid 48, and why should you flag the job output?**</summary>

Xid 48 is a double-bit uncorrectable memory error. Cordon and drain the node right away, and do not restart the job on that GPU. Flag the output of jobs that ran on the GPU during the window, because the data may be corrupted.
</details>

<details>
<summary>**4. When a GPU detaches at runtime, why can the monitoring look quiet?**</summary>

The health tool removes a detached GPU from its active watches, so it stops reporting for that card. The silence looks like a healthy node. Pair the health alerts with a GPU count check, and list all GPUs with `dcgmi discovery --list --all` to see the inactive ones.
</details>

<details>
<summary>**5. Why is a plugin that crashes safer than one that runs and advertises zero GPUs?**</summary>

A crash shows up in logs, restarts and alerts. A silent zero hides the fault. The scheduler then just reports zero capacity with no clear cause. Turn on fail-on-init-error so the failure is visible.
</details>

<details>
<summary>**6. In Slurm, where do you declare the GPU inventory, and which two files are involved?**</summary>

The node line in `slurm.conf` declares the count, for example `Gres=gpu:8`, with `GresTypes=gpu`. The `gres.conf` file maps each GPU to its device file, such as `/dev/nvidia0`. Both files are needed for Slurm to know where each GPU lives.
</details>

<details>
<summary>**7. What does `ConstrainDevices=yes` do in `cgroup.conf`?**</summary>

It hides the GPU device files that a job did not get. A job that asks for 2 GPUs on an 8-GPU node can open only its 2 devices. This stops one job from using another job's GPUs.
</details>

<details>
<summary>**8. What does `sinfo -R` show, and where do you look next?**</summary>

It lists drain reasons for nodes. Take the reason text and match it to the right tree. A GPU health reason points to the hardware and driver checks. A configuration reason points to the `slurm.conf` values.
</details>

<details>
<summary>**9. A Slurm node is drained with `Low RealMemory`. Is this a GPU fault?**</summary>

No. The `RealMemory` value in `slurm.conf` is higher than the memory the node reports. It is a configuration mismatch. Correct the value to match the node, then resume the node.
</details>

<details>
<summary>**10. An `srun --container-image` job reports `no devices found`, but the host shows GPUs. What do you check?**</summary>

Check whether `NVIDIA_VISIBLE_DEVICES` is set inside the container. If it is unset, the NVIDIA hook was not installed in the container runtime on that node. Check the hook directory, then fix the image or node setup.
</details>

<details>
<summary>**11. A job asks for 2 GPUs on an 8-GPU node. Which GPUs can the job open?**</summary>

Only the 2 GPUs assigned to it. Slurm's device constraint hides the rest. If the job can see all 8, check `ConstrainDevices` in `cgroup.conf`.
</details>

<details>
<summary>**12. What should you say first when a round asks you to triage a GPU node?**</summary>

Name the layer you think is broken, and say how wide the impact is. For example, say that one node loses one GPU and the rest of the pool is fine. Then say the first command you will run, and why it is the lowest layer.
</details>

<details>
<summary>**13. Why cordon the node before you debug a missing GPU?**</summary>

A cordon stops new pods from landing on the node. It keeps the fault from spreading to more jobs while you work. A cordon does not touch running pods, so pair it with a drain when the fault is serious.
</details>

<details>
<summary>**14. Why should the node stay cordoned until the diagnostic passes?**</summary>

A node that returns to service with a bad GPU can fail new jobs. The count can look right while a card is still unhealthy. The diagnostic result is the proof that the card works.
</details>

<details>
<summary>**15. What does `nvidia-smi nvlink --errorcounters` help you find?**</summary>

It shows error counters for each NVLink on each GPU. Rising CRC or replay errors on a link point to that link or its path. Compare both ends of the link before you act.
</details>

<details>
<summary>**16. Why do you check both ends of an NVLink fault?**</summary>

An NVLink connects two GPUs. If errors show on both ends, the link or its path is the likely cause. If errors show on one end only, the GPU on that side is the likely cause.
</details>

<details>
<summary>**17. What does the NCCL log line `NET/IB` without GDR tell you?**</summary>

The network path works, but the data takes a slow host copy instead of GPUDirect RDMA. The likely causes are a missing `nvidia-peermem` module, a BIOS setting, or ACS being on in the path.
</details>

<details>
<summary>**18. Why check the BMC system event log in a power problem?**</summary>

The driver can show that a GPU slowed down, but not why. The BMC event log records power supply and facility events on the board. It is the place where a shared power fault shows up.
</details>

<details>
<summary>**19. Which command shows the throttle reasons for a GPU?**</summary>

`nvidia-smi -q -d PERFORMANCE`. It lists the active throttle reasons, such as thermal, software power cap, hardware power brake and clock lock.
</details>

<details>
<summary>**20. What belongs in the handover to a hardware vendor?**</summary>

Give the node name, the GPU index, the PCI bus ID and UUID, the Xid lines with timestamps, the `nvidia-smi` and `dcgmi diag` output, and the BMC event log. Add a support bundle such as an NVDebug collection if your team has one. The vendor should not have to ask for the basics.
</details>

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means, and a fix. Work from the bottom of the chain up. Save the evidence before you change anything.

#### Case 1: node reports 7 of 8 GPUs

Situation: a GPU node in a Kubernetes pool shows 7 allocatable GPUs. The node should have 8. Running pods on that node are fine, but the pool has one less GPU than planned.

What you check first:

1. `lspci -Dnn | grep -i nvidia` to count the cards on PCIe.
2. `nvidia-smi -L` to count the GPUs the driver sees.
3. `journalctl -k | grep -iE 'nvrm|xid' | tail -n 50` for the lines that name the missing card.
4. `kubectl describe node <node>` to read capacity, allocatable and allocated.

What the output tells you: if `lspci` shows 8 and `nvidia-smi -L` shows 7, the driver failed to start one device. Look for `RmInitAdapter failed` or an Xid line that names its bus address. If `lspci` shows 7, the card is gone from PCIe, and the cause is the hardware. If Kubernetes shows 7 allocatable but `nvidia-smi` shows 8, the plugin marked one GPU unhealthy.

The fix: cordon and drain the node for any missing card with a tier 3 code. For a driver start failure, collect the evidence, run the approved host fix, and recheck the count. If the card does not return, escalate to the hardware vendor with the list in section 7. Do not return the node to the pool until the count is 8 at every layer.

#### Case 2: new node joined but allocatable has no GPUs

Situation: a new GPU node joined the cluster. Its labels look normal. Pods that need a GPU stay Pending, and the scheduler does not place them on this node. `kubectl describe node` shows no `nvidia.com/gpu` line in Allocatable.

What you check first:

1. `kubectl describe node <node>` to see whether any `nvidia.com/gpu` line exists in Capacity or Allocatable.
2. `kubectl get pods -n gpu-operator -o wide | grep <node>` to see whether the device plugin pod is running on the node.
3. `kubectl logs <nvidia-device-plugin-daemonset pod>` to read the plugin's first messages.
4. `lspci -Dnn | grep -i nvidia` and `nvidia-smi -L` on the node to confirm the cards and the driver are there.
5. `systemctl is-active nvidia-persistenced nvidia-fabricmanager containerd kubelet` on the node.

What the output tells you: no plugin pod on the node usually means the GPU Operator has not finished deploying there. A plugin pod that loops on `Unable to load NVML` or `Driver Not Loaded` means the driver is not ready on the new node. A plugin that runs with no logged error and still shows zero allocatable points to a missing fail-on-init-error setting. If `nvidia-smi -L` fails, the driver is the problem, not Kubernetes.

The fix: finish the driver install on the node, enable `nvidia-persistenced`, and make sure Fabric Manager starts before kubelet on NVSwitch systems. Let the GPU Operator deploy the plugin. Check that capacity and allocatable show `nvidia.com/gpu` with the expected count. Then remove the cordon, if one was placed, and test with a small GPU pod.

#### Case 3: pod Pending with insufficient nvidia.com/gpu while GPUs look idle

Situation: a training pod asks for 2 GPUs and stays Pending. The event says `Insufficient nvidia.com/gpu`. Someone on the team says the GPU nodes look idle in the monitoring dashboard.

What you check first:

1. `kubectl describe pod <pod>` to read the FailedScheduling counts.
2. `kubectl describe node <node>` on each GPU node, and read the Allocated resources section.
3. `kubectl get pods -A -o wide | grep <node>` to see which pods hold the GPUs on each node.
4. `nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits` on a node, to compare utilization with the requests.

What the output tells you: the scheduler counts requests, not utilization. If the Allocated resources show the GPUs requested by pods that are now idle, those GPUs count as used. The dashboard shows them as idle, but the scheduler does not. If a pod requests 1 GPU and holds it for a long job, the GPU is blocked for the scheduler even when the pod does no work.

The fix: first confirm which pods hold the GPUs and whether they should still run. Ask the owner of an idle pod to finish or release it. If a job is holding GPUs without use, stop it through the owner, not through a bulk delete. Then check the pod's requests. A pod asking for more GPUs than it uses wastes capacity for everyone. Consider the sharing options from the scheduling chapter, such as time-slicing, only after the team agrees.

#### Case 4: pod Running but torch.cuda.is_available() is False

Situation: a pod started with one GPU requested. It shows Running. Inside the pod, `torch.cuda.is_available()` returns `False`, and the job exits. Other pods on the same node run fine.

What you check first:

1. `kubectl exec <pod> -- ls -l /dev/nvidia*` to see the device files inside the container.
2. `kubectl exec <pod> -- nvidia-smi -L` to see whether the driver tools run and list a GPU.
3. `kubectl exec <pod> -- env | grep NVIDIA_VISIBLE_DEVICES` to read the variable.
4. `kubectl get pod <pod> -o jsonpath='{.spec.runtimeClassName}{"\n"}'` to see which runtime handler the pod uses.
5. On the node, `sudo crictl inspect $(sudo crictl ps -q --name <container-name>) | grep -A4 '"devices"'` and `ls -l /var/run/cdi/nvidia.yaml`.

What the output tells you: if the device files are missing and the devices list in `crictl inspect` is empty, the runtime did not attach the GPU. If the device files exist and `nvidia-smi -L` lists a GPU, the problem is inside the application, such as a CUDA library mismatch between the image and the host driver. Check the error text for `CUDA driver version is insufficient`. If `NVIDIA_VISIBLE_DEVICES` is `none`, the pod did not get a GPU device at all.

The fix: if injection failed, regenerate the CDI file with `sudo nvidia-ctk cdi generate --output=/var/run/cdi/nvidia.yaml` and restart containerd. Then start a new pod, because a running pod keeps its original devices. If the CUDA version does not match the host driver, use an image that the host driver supports. Do not rebuild the application for a device injection fault.

#### Case 5: XID 79 on a node running jobs

Situation: the kernel log on a GPU node shows `NVRM: Xid` with code 79 for one card. Jobs on that card fail. The GPU is gone from `nvidia-smi`.

What you check first:

1. `journalctl -k | grep -i xid` to confirm the code and the bus address on the line.
2. `lspci -Dnn | grep -i nvidia` to see whether the card still shows on PCIe.
3. `ipmitool sel list` on the BMC to look for power or PCIe events at the same time.
4. `kubectl describe node <node>` to see the allocatable count drop.

What the output tells you: Xid 79 is a tier 3 code. The card fell off the bus. If `lspci` no longer lists the card, the hardware path is the problem. If `lspci` still lists it, the driver lost it, and a PCIe remove and rescan may bring it back. Either way, the card is not safe to schedule.

The fix: cordon and drain the node now, so the other jobs on the node move away. Save the kernel log and the BMC event log. Try a PCIe remove and rescan only if your team has the approved steps for it. Run `dcgmi diag -r 3`. If the card does not return, or the diagnostic fails, escalate to the hardware vendor. Do not return the node to service until the diagnostic passes and the count is right.

#### Case 6: job slow only on one node

Situation: the same training job runs on four identical nodes. On one node, each step takes three to four times longer. `nvidia-smi` on that node shows high utilization. No error is logged.

What you check first:

1. `nvidia-smi -q -d PERFORMANCE` on the slow node and on a healthy peer, to compare throttle reasons.
2. `nvidia-smi topo -m` on both nodes, inside the pod if the job runs in a container, to compare the GPU paths.
3. `nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits` on both nodes, to compare utilization with memory.
4. The NCCL debug log from one run on each node, to see which transport each connection uses.

What the output tells you: a throttle reason on the slow node only points to that node's cooling, power or clock setting. If the throttle is clear, look at the topology. A `PHB` or `SYS` path between two GPUs on the slow node, while the peer shows `NV18`, points to placement or a Fabric Manager problem. An NCCL log that shows `NET/IB` without GDR on the slow node only points to the network path or a BIOS or module setting there.

The fix: if a throttle reason is set, fix the cause on that node, such as cooling, a leftover clock lock, or a power cap. If the topology is wrong, check the Fabric Manager and the placement, then move the job off the node until it is fixed. If the network path is slow, check `nvidia-peermem`, ACS and the BIOS settings on that node. Do not change the training script first, because the same script runs well on the peers.

## Sources

The facts in this chapter come from the GPU chapters 01 to 05 of this book, and from the Kubernetes scheduling and operations chapters. Commands marked as not verified on a GPU host came from the source chapters, and those chapters marked them the same way. Check the exact flags against your driver and Kubernetes versions before you use them.
