---
id: "tr-k8s-11"
title: "Secondary networks: Multus, SR-IOV and the Network Operator"
sidebar_label: "11. Secondary networks, SR-IOV"
sidebar_position: 11
description: "Multus, the SR-IOV device plugin, the RDMA device plugin and the NVIDIA Network Operator for GPU pods."
---

# Secondary networks for GPU pods: Multus, SR-IOV and the Network Operator

This chapter covers the networking side of GPU training on Kubernetes. A pod normally gets one network interface, on the main cluster network. High-speed GPU training needs extra interfaces that carry RDMA traffic outside that network. The first part shows how a pod gets those interfaces (Multus, SR-IOV and the RDMA device plugin). The second part shows how the NVIDIA Network Operator installs and keeps the drivers and plugins behind them.

## 6.33 Secondary networks: Multus, SR-IOV device plugin and RDMA device plugin

![Secondary networks: Multus and SR-IOV](/img/tr/k8s-11/01-multus-sriov.jpg)

*Figure 6.33.1. Multus, NetworkAttachmentDefinition, SR-IOV and RDMA device plugins giving a pod a second interface.*

### Basics before you start

In simple words, a secondary network is a second network interface that you attach to a container, next to its normal one. GPU training needs this because the normal cluster network is too slow and too shared for gradient traffic. A Pod is the smallest unit that Kubernetes runs, and it can hold one or more containers that share network settings.

Some terms come up in this part.

- **CNI (Container Network Interface).** The standard plugin interface that Kubernetes calls to wire a Pod into a network.
- **IPAM (IP address management).** The part of a CNI plugin that hands out addresses.
- **Primary CNI.** The plugin that creates the normal Pod interface, usually `eth0`. Examples are Calico and Cilium.
- **Multus.** A meta-plugin that lets a Pod have extra interfaces, such as `net1` and `net2`.
- **NetworkAttachmentDefinition (NAD).** A Kubernetes object that describes one secondary network, including its plugin type and IP range.
- **Whereabouts.** A cluster-wide IPAM plugin that stores address assignments in Kubernetes objects, so two nodes never hand out the same address.
- **IPoIB (IP over InfiniBand).** A way to run ordinary IP traffic over an InfiniBand port.
- **Macvlan.** A Linux feature that gives a Pod its own MAC address on a parent interface.
- **SR-IOV (single root I/O virtualization).** A PCIe feature that splits one physical NIC into several virtual functions (VFs), each with its own PCIe address.
- **Physical function (PF).** The full NIC as the host sees it. A VF is a slice of the PF.
- **Device plugin.** A Kubernetes component that advertises hardware, such as NICs or GPUs, to the kubelet as a countable resource.
- **Extended resource.** A countable resource name, such as `nvidia.com/hostdev: 2`, that a Pod asks for in its spec.
- **Topology Manager.** The kubelet component that tries to place a Pod's CPUs and devices on the same NUMA node.
- **IPC_LOCK.** A Linux capability that lets a process lock memory pages so they are never swapped out.
- **VLAN (virtual LAN).** A tag on Ethernet frames that keeps separate logical networks apart on the same wire.
- **MTU (maximum transmission unit).** The largest packet size on a link. 9000 is a jumbo frame.

Read this part with one question in mind. Which network should this Pod's gradient traffic use, and how does the Pod get a piece of that network without taking the whole NIC?

### How it fails

A training job can run but finish far slower than the hardware allows. The cause can sit in a BIOS setting, a kernel module, a device plugin or an NCCL variable. Misconfigurations across those layers either block Pod creation or make NCCL fall back silently to slow TCP sockets on `eth0`. The job still completes, so nothing in the Kubernetes status looks wrong, and that silence is what makes these failures expensive.

| Failure mode | Exact symptom and command evidence | Root cause boundary | Remediation |
|---|---|---|---|
| 1. NCCL silently falls back to `eth0` TCP sockets (`NET/Socket : Using [0]eth0:10.0.0.5<0>`) | Multi-node training runs `3–5x` slower than baseline; `kubectl logs ... \| grep "NCCL INFO"` prints `NET/Socket : Using [0]eth0:10.0.0.5<0>` instead of `Using network IB` and `NET/IB/GDRDMA` | Missing `/dev/infiniband/`, unloaded `nvidia-peermem` (`lsmod \| grep nvidia_peermem`), or a RoCE GID or QoS mismatch (`NCCL_IB_GID_INDEX=3`, `NCCL_IB_TC=106`, `show_gids`) | Verify `ls /dev/infiniband/` inside the Pod, confirm `lsmod \| grep nvidia_peermem` on the host, and set `NCCL_SOCKET_IFNAME=net1`, `NCCL_IB_HCA=mlx5_0,mlx5_1`, `NCCL_IB_GID_INDEX=3`, and `NCCL_IB_TC=106` |
| 2. `SriovNetworkNodePolicy` applied, but `0` virtual functions appear in `ip link` | Pods requesting `nvidia.com/hostdev` or `rdma_vf` stay `Pending`; on the host, `ip link` shows no VFs under `enp1s0f0`, and `dmesg -T \| grep -i sriov` logs IOMMU errors | IOMMU disabled on the host: Intel VT-d or AMD-Vi passthrough is missing from BIOS or the kernel command line | Enable SR-IOV and IOMMU in BIOS, add `intel_iommu=on iommu=pt` to `/etc/default/grub`, update GRUB, and reboot the node |
| 3. RDMA memory registration fails inside the container (`ibv_reg_mr failed: Cannot allocate memory`) | `ip addr show net1` and `ls /dev/infiniband/` succeed, but `nccl-tests` or PyTorch crashes during RDMA queue-pair setup with `Cannot allocate memory` (`ENOMEM`) | Missing `IPC_LOCK` capability or a low `memlock` limit: RDMA requires pinning memory pages so the kernel cannot swap them during DMA transfers | Add `securityContext.capabilities.add: ["IPC_LOCK"]` to the container spec, and verify `ulimit -l` is `unlimited` |
| 4. GPUDirect RDMA bandwidth is half of baseline despite `NET/IB` being active | `nccl-tests` runs over `mlx5_0`, but bandwidth plateaus well below line rate; `lspci -vvv \| grep -i acs` shows `ACSCtl: SrcValid+` enabled on PCIe switch ports | PCIe ACS blocks peer-to-peer DMA: ACS forces GPU-to-NIC packets up to the CPU root complex (`SYS` or `PHB`) instead of switching across `PIX` | Disable PCIe ACS in the server BIOS, or inject a validated `NCCL_TOPO_FILE` when running inside virtualized topologies |
| 5. Newly bootstrapped node stays `NotReady` and `coredns` stays `0/1 Pending` | `kubectl get pods -n kube-system` shows `coredns` `0/1 Pending` while `kube-apiserver` and `etcd` are `1/1 Running`; `journalctl -u kubelet` logs `cni config uninitialized` and `no networks found in /etc/cni/net.d` | Primary CNI uninitialized: neither Cilium, Calico nor Multus has written its CNI configuration into `/etc/cni/net.d/` or its binaries into `/opt/cni/bin/` | Deploy or repair the primary CNI DaemonSet (`cilium` or `calico-node`), and verify that `/etc/cni/net.d/` and `/opt/cni/bin/` are populated |
| 6. Multus attaches no second interface (`net1` is missing) | The Pod is `Running`, but `kubectl describe pod` events name a missing NetworkAttachmentDefinition, and `ip addr` inside the container shows only `eth0` | The `k8s.v1.cni.cncf.io/networks` annotation names a NetworkAttachmentDefinition that does not exist in the Pod's namespace, or the name has a typo | Create the NetworkAttachmentDefinition in the same namespace as the Pod, correct the annotation, then delete and recreate the Pod |
| 7. Kubelet reports zero RDMA resources on a GPU node | `kubectl describe node <node> \| grep -A5 Allocatable` shows no `rdma/hca` entry, and Pods that request it stay `Pending` | The RDMA shared device plugin is not running on that node, or its configuration selects no devices with PCI vendor `15b3` | Check the device plugin Pod on that node with `kubectl -n <namespace> get pods -o wide`, correct the vendor list to `["15b3"]`, and restart the plugin Pod |
| 8. Secondary interface gets no IP address | `net1` exists, but it has no IPv4 address, and new Pods on that rail stay in a network setup error state | The Whereabouts IPAM range is too small for the number of Pods, or stale leases from deleted Pods still hold the addresses | Enlarge the range in the IPAM block of the NetworkAttachmentDefinition, then clear the stale leases and confirm that a new Pod receives an address |

Here is how a typical investigation runs. A training run finishes but takes far longer than the estimate. The engineer first checks the NCCL log for the transport line. If that line names `eth0`, the job fell back to TCP, and the search moves to the layer that blocks the fast path. If the line names `Using network IB` and `NET/IB/GDRDMA`, the transport is fine, and the next suspect is the bandwidth itself, which points toward PCIe ACS. Working in this order keeps the team from changing five settings at once and never learning which one mattered.

Failure mode 1 is the silent one, so check its log line before you assume the fabric is working. Start at the lowest layer that could be wrong, since a missing device file hides every problem above it.

### Checkpoint questions (part 6.33)

<details>
<summary>1. Why do distributed training Pods use Multus CNI to attach net1 alongside eth0 rather than replacing eth0 entirely?</summary>

The primary `eth0` interface stays on the default cluster CNI, where it handles Kubernetes API traffic, CoreDNS service discovery, Prometheus telemetry scraping and object-storage access. The secondary interfaces attach directly to the isolated high-speed InfiniBand or RoCEv2 fabric that carries NCCL collectives.
</details>

<details>
<summary>2. What are the three verification commands to prove a Pod's secondary RDMA network is working end to end?</summary>

1. Run `kubectl exec -n <ns> <pod> -- ip addr show net1` to confirm Multus created the secondary interface and Whereabouts assigned it an IP.
2. Run `kubectl exec -n <ns> <pod> -- ls /dev/infiniband/` to confirm the device plugin mounted the InfiniBand or RoCE character devices.
3. Run `kubectl logs -n <ns> <pod> | grep "NCCL INFO"` to confirm NCCL logged `Using network IB` and `NET/IB/GDRDMA` rather than falling back to TCP sockets.
</details>

## 6.34 NVIDIA Network Operator

### Basics before you start

In simple words, the NVIDIA Network Operator is a Kubernetes add-on that installs and keeps running the network drivers and plugins that GPU nodes need for fast networking. It works like a supervisor. You describe the network setup you want in one object, and the operator makes each node match that description.

Some terms come up in this part.

- **Operator.** A Kubernetes controller that watches a custom object and works to make the cluster match it.
- **Custom resource and CRD (custom resource definition).** A custom resource is an object that a team defines for its own purposes. A CRD is the schema that teaches Kubernetes what that object looks like.
- **NicClusterPolicy.** The custom resource that the Network Operator reads. Its name must be `nic-cluster-policy` for the operator to act on it.
- **DaemonSet.** A Kubernetes object that runs one copy of a Pod on every node that matches it.
- **Operand.** One component that the operator deploys and keeps running. This chapter has five.
- **MOFED and DOCA-OFED.** The OpenFabrics driver stacks that NVIDIA and Mellanox ship for ConnectX NICs. OFED stands for OpenFabrics Enterprise Distribution.
- nvidia-peermem. The kernel module that lets the NIC reach GPU memory directly. It is the bridge behind GPUDirect RDMA.
- **NFD (Node Feature Discovery).** A component that reads each node's hardware and attaches labels, such as the PCI vendor ID for ConnectX cards.
- **Helm.** The package manager that installs applications from charts. A chart is a bundle of templates and default settings.
- **PFC (priority flow control).** An Ethernet feature that pauses one traffic class on a link when its queue is full.
- **ECN (explicit congestion notification).** A mark that a switch places on a packet when its queue starts to grow.
- **CNP (congestion notification packet).** A packet that a receiver sends back to a sender after it sees an ECN mark.
- **DCQCN.** The sender-side rule that slows traffic when CNPs arrive.
- **Incast.** Many senders aiming at one receiver at the same moment, which fills the receiver's switch port.
- **Microburst.** A short traffic spike that lasts microseconds and fills a switch buffer. A slow polling tool can miss it.
- **Subnet Manager (SM).** The InfiniBand component that assigns addresses and computes routes.
- **D state.** Linux process state for uninterruptible sleep. A process in this state cannot be stopped by a signal until its kernel call finishes.
- **MDS (metadata server).** The server in a parallel file system that answers file lookups.
- **CSI (Container Storage Interface).** The plugin standard that lets Kubernetes mount storage systems into Pods.

The main idea of this part is that every GPU server connects to three separate fabrics, and the Network Operator sets up the high-speed RDMA side of them. Keep the three apart in your head before you read the rest:

- **Front-end fabric.** Carries inference clients and management traffic.
- **Storage fabric.** Carries dataset and checkpoint traffic.
- **Back-end (compute) fabric.** Carries the GPU-to-GPU collectives of training.

### How it fails

Picture a training run that hangs or slows down on the network or storage fabric. From the GPU side, the symptoms look identical. A GPU at low utilization could be waiting on any of the three fabrics, so the GPU dashboard alone cannot name the fault. Use switch pause counters, `ibstat` states, kernel stacks and system call profiles to isolate the exact fault boundary.

| Failure mode | Exact symptom and command evidence | Root cause boundary | Remediation |
|---|---|---|---|
| **1. RoCEv2 PFC circular buffer deadlock (`0%` GPU utilization, infinite hang)** | Distributed training freezes at `0%` GPU utilization; `ib_write_bw` hangs. Switch port counters show large `PFC Tx` and `Rx` pause counts with `0` data packets transmitted | Lossless Ethernet pause loop: switch A paused switch B, B paused C, C paused D, and D paused A, creating a cyclic buffer dependency | Enforce loop-free Clos topologies with no spine-to-spine cross-links, and enable the PFC watchdog (`50 ms` pause timeout) on switches and NICs so paused packets are dropped and the cycle breaks |
| **2. Erratic AllReduce step times (`10 ms` versus `500 ms`) at `20%–40%` average link utilization** | SNMP dashboards show `20%–40%` average link utilization, yet AllReduce step latency spikes from `10 ms` to `500 ms`. Switch counters show frequent PFC pauses but very few ECN marks and CNP (`0x81`) packets | Incast microbursts with the ECN threshold set too high: synchronized GPU bursts fill switch buffers in microseconds and trigger hard PFC pauses before reaching the ECN threshold | Stream microsecond buffer telemetry through NetQ or gNMI, and lower the switch `minimum-absolute` ECN marking threshold to `150` KB so CNPs throttle senders smoothly before PFC fires |
| **3. InfiniBand job startup takes minutes; `ibstat` stuck at `State: Initializing`** | `ibstat` on `mlx5_0` shows `Physical state: LinkUp` (`Rate: 200 (HDR)`), but `State: Initializing`; the UFM or OpenSM logs show continuous `Fabric Topology Changed` and heavy sweeps | Subnet Manager unreachable or a flapping cable: a degraded active optical cable or transceiver flaps up and down, forcing the Subnet Manager to recalculate routing tables continuously | Run `ibdiagnet -c 1000`, inspect `ibdiagnet2.pm` for `symbol_error_counter > 1000`, and administratively disable the flapping switch port until the cable or optic is replaced |
| **4. Operator ignores the policy (no status, no operands)** | `kubectl get nicclusterpolicy` shows a policy, but no `status` appears and no operand Pods start | The policy is not named `nic-cluster-policy`; the operator acts only on that exact name | Rename the object to `nic-cluster-policy`, reapply it, and confirm `status.state` changes |
| **5. Upgrade leaves the new CRD schema out of date** | After `helm upgrade`, applying a new NicClusterPolicy field fails validation, or the new operand version is missing | Helm does not normally upgrade CRDs, and the CRD hook was disabled (`upgradeCRDs: false`) without applying the new definitions | Apply the chart's CRD directories with `kubectl apply` before the upgrade, and keep the `upgradeCRDs` setting consistent with your pipeline |
| **6. Peer-memory module fails to register because the GPU stack loaded first** | GPUDirect RDMA does not activate; the NIC stays on host-staged transfers, and the peer-memory Pod logs a registration failure | Module load order: the NVIDIA GPU driver and peer-memory driver loaded before `ib_core` from the OFED stack, so the kernel symbols were not available | Let the operator load the OFED stack first, restart the node in the right order, and confirm with `lsmod` that `ib_core` is present before `nvidia-peermem` |
| **7. RoCEv2 ECN and CNP path does not slow senders** | ECN marks rise on the switch, but senders stay at full line rate and PFC pauses appear anyway | CNP packets are not reaching the sender, or DCQCN is disabled on the NIC, so the marks are sent but no one acts on them | Check the CNP path and DSCP mapping on both ends, and confirm DCQCN is enabled on the NIC; do not disable PFC to hide the symptom |
| **8. `tcpdump` shows no RoCEv2 packets while RDMA traffic flows** | `sudo tcpdump -i eth2 udp port 4791` prints nothing during a benchmark that is clearly running | RDMA traffic bypasses the host kernel, so the kernel capture point never sees it | Capture with `ibdump` on the HCA or with a switch mirror port instead |

Notice that each row starts from a symptom you can measure, then names the boundary where the fault sits. Begin with the cheapest evidence. Read the switch counters first, since they cost nothing to read. Next, read the `ibstat` state for the InfiniBand ports, and then the kernel log for the storage client. Only after those steps should you reboot a node or change a configuration. A reboot clears the evidence, so capture the counters and the kernel messages before you take that step.

### Common first mistakes

1. Treating the operator's `Running` Pods as proof that RDMA works. The Pods show that the components started. Only `ibstat`, `ib_write_bw` and the NCCL transport line prove that the fast path is in use.
2. Naming the policy anything other than `nic-cluster-policy`. The operator ignores it, and the cluster shows no status, which looks like a stalled install rather than a naming error.
3. Raising the ECN marking threshold to avoid marking. A higher threshold lets the queue reach the PFC pause point before any packet is marked, which turns smooth throttling into hard pauses.
4. Turning off PFC during a pause storm. PFC is the protection that stops drops. Disabling it turns a pause into packet loss, which RDMA recovers from only at a high cost.
5. Running `tcpdump` to debug RDMA. The kernel never sees most RDMA frames, so the capture is empty even when the link is busy.
6. Leaving the default `/dev/shm` at 64 MiB in a GPU Pod. Multi-process data loaders and NCCL shared-memory buffers need far more, so the job fails at start-up.

### Console troubleshooting practice

These six cases give you a chance to practise the chapter on a made-up incident. Each case gives the situation, the first checks to run, what the output means, and the fix. Work through each case before you read its answer, and say the decision out loud before you run the next command.

#### Case 1: NCCL job hangs at initialization

##### Situation

A 16-GPU job starts on two nodes. The launch log stops after the line that says the process group is being created. No training step runs, and no error appears. The job has been waiting for about ten minutes.

##### What you check first

1. Restart the job with `NCCL_DEBUG=INFO` and `NCCL_DEBUG_SUBSYS=INIT,BOOTSTRAP,NET` set, so the bootstrap lines print.
2. Read the last `NCCL INFO` line from each rank. Note which rank stops first and which line it stopped on.
3. Check which interface NCCL chose for bootstrap with `ip -br addr` on each node, and compare it with the value of `NCCL_SOCKET_IFNAME`.
4. On the node that hangs, check the ephemeral port range with `cat /proc/sys/net/ipv4/ip_local_port_range`.

##### What the output tells you

If the bootstrap lines show an address on `docker0`, `virbr0` or `cni0`, NCCL picked an unroutable bridge. The other node cannot reach that subnet, so the connect call waits forever. If the lines stop at the same step on every rank, the bootstrap handshake itself is stuck, and the port range or a firewall rule is the likely cause. If one rank never prints anything, that rank may not have started, so check its process list and its memlock limit.

##### The fix

Set `NCCL_SOCKET_IFNAME=^docker,lo,virbr` (or the exact fabric interface, such as `=ib0`) in the launch template. Widen the port range to `50000 51000` on every node, and confirm the change with the same log lines. Do not raise the timeout, because the job never reached a collective to time out.

#### Case 2: NCCL falls back to sockets instead of InfiniBand or RDMA

##### Situation

A job runs, but the throughput is about one tenth of the expected figure on a 400 Gb/s fabric. The job finishes without errors. The team suspects the network card.

##### What you check first

1. Search the job log for the transport line with `grep -E "NET/IB|NET/Socket|GDRDMA" nccl.log`.
2. Check the device list inside the container with `ls /dev/infiniband/`, and the secondary interface with `ip addr show net1`.
3. On the host, check that the peer-memory module is loaded with `lsmod | grep nvidia_peermem`.
4. Check the RoCE GID table with `show_gids` and compare it with `NCCL_IB_GID_INDEX`.

##### What the output tells you

A line that reads `NET/Socket : Using [0]eth0` means NCCL did not see an RDMA device, so it used TCP over the primary network. An empty `/dev/infiniband/` directory points to a device plugin that did not mount the devices. A line that reads `NET/IB` but no `GPU Direct RDMA Enabled` line means the RDMA transport is active, but the GPU path is off. In that case, check the peer-memory module and the PCIe topology with `nvidia-smi topo -m`.

##### The fix

For a socket fallback, fix the device mount first, then set `NCCL_IB_HCA` to the rail devices and `NCCL_SOCKET_IFNAME` to the secondary interface. For a GDR-off case, load `nvidia-peermem` on the host, check that BAR1 is large, and check for a `SYS` path between the GPU and the NIC. Rerun the job and confirm that the transport line now names `NET/IB` and GPU Direct RDMA.

#### Case 3: nccl-tests shows low bus bandwidth on one node pair

##### Situation

Eight nodes run `all_reduce_perf`. Seven pairs reach about 360 GB/s of bus bandwidth. One pair, nodes 3 and 4, reaches only about 150 GB/s. Both nodes have the same hardware and the same software image.

##### What you check first

1. Run `ibstat` on both nodes and compare the rate and width of every port.
2. Run `nvidia-smi topo -m` on both nodes and compare the GPU-to-NIC paths.
3. Run a host-memory `ib_write_bw` between the two nodes, then a GPU-memory run with `--use_cuda`.
4. Run `perfquery -x` on the switch ports that the two nodes use, and save the counters before you reset anything.

##### What the output tells you

If one node reports a rate of 200 instead of 400, a lane has failed on that port, and the rate is the first clue. If the host-memory run is at line rate but the GPU-memory run is much lower, the fault is in the GPU-to-NIC path, which points to ACS or a `SYS` path. If both runs are low, the fault is on the fabric path. A rising `PortXmitWait` with flat symbol errors points to congestion on that path, while rising symbol errors point to a bad cable.

##### The fix

For a lane failure, replace or re-seat the cable or transceiver on the affected port. For an ACS or topology problem, disable ACS in BIOS and rerun `nvidia-smi topo -m` to confirm `PIX`. For congestion, rebalance the route or the placement. Rerun `all_reduce_perf` on the pair and confirm that the bus bandwidth returns to the seven-pair level.

#### Case 4: NCCL timeout in the middle of training

##### Situation

A job trains normally for six hours. Then the watchdog reports a collective timeout on sequence 4821 after the default ten-minute window. The job exits. Restarting from the checkpoint works for a while, then the same failure returns.

##### What you check first

1. Read the watchdog message and note the rank that printed it, the sequence number and the operation type.
2. Run `ncclras -v` on a surviving node, twice, a few seconds apart, if the job is still alive. Otherwise read the Flight Recorder dump from the last run.
3. Compare the operation counts across ranks. Note which rank is behind.
4. On the lagging rank's node, run `dmesg -T | grep -i xid`, `nvidia-smi -q -d PERFORMANCE` and `nvidia-smi -q -d TEMPERATURE,POWER`.

##### What the output tells you

If all ranks show the same count and no rank is behind, the collective itself stalled, which points to the fabric. If the counts differ and one rank sits one step behind, check that rank. A Tier 3 Xid such as 48, 79 or 95 means a hardware fault, and the node must be drained. A slow dataloader shows up as a rank with low SM utilization, zero Xids and a long batch fetch. A throttle reason in the bitmask, such as a thermal or power slowdown, points to cooling or power. If the counts differ and never converge, the program took different branches, which is a code bug.

##### The fix

For a Tier 3 Xid, cordon and drain the node, run `dcgmi diag -r 3`, and resume from the last verified checkpoint on healthy nodes. For a starved rank, fix the data pipeline, rebalance the shards and add prefetching. For a throttle, fix cooling or power. For a code deadlock, remove the rank-conditional collective. Do not raise the timeout to hide any of these causes.

#### Case 5: Pod has no secondary RDMA interface

##### Situation

A new training Pod is in the `Running` state. The Pod spec includes the `k8s.v1.cni.cncf.io/networks` annotation and asks for `rdma/hca: 2`. Inside the container, only `eth0` appears, and the job falls back to TCP.

##### What you check first

1. Read the Pod's annotations and its events with `kubectl describe pod <pod>`. Look for a Multus or NetworkAttachmentDefinition error.
2. Run `kubectl get network-attachment-definitions -A` and confirm that the named network exists in the Pod's namespace.
3. Run `kubectl exec <pod> -- ip addr` and confirm whether `net1` is present.
4. On the node, check `ls /var/lib/kubelet/device-plugins/` and the allocatable resources with `kubectl describe node <node> | grep -A5 Allocatable`.
5. For an SR-IOV network, check the host with `ip link show enp1s0f0` for virtual functions, and `dmesg -T | grep -i sriov` for IOMMU errors.

##### What the output tells you

If the Pod events name a missing NetworkAttachmentDefinition, the annotation points to a network that does not exist in that namespace. If the definition exists, but `net1` is missing, Multus did not attach the interface, so check the Multus logs on that node. If the allocatable count of `rdma/hca` or `nvidia.com/hostdev` is zero, the device plugin is not advertising the devices. For an SR-IOV node with no virtual functions, the IOMMU is usually disabled.

##### The fix

Create or correct the NetworkAttachmentDefinition in the same namespace as the Pod. If the device plugin advertises no devices, repair the plugin DaemonSet on that node. If the host has no virtual functions, enable SR-IOV and IOMMU in BIOS, add `intel_iommu=on iommu=pt` to `/etc/default/grub`, update GRUB, and reboot the node in a drained state. Then delete and recreate the Pod, and confirm that `net1` and `/dev/infiniband/` appear.

#### Case 6: Network Operator pods are not ready

##### Situation

After a Helm install of the Network Operator, several operand Pods on the GPU nodes stay in `Init` or `CrashLoopBackOff`. The NicClusterPolicy exists, but its top-level state never reaches ready. The team wants the RDMA stack working on every node by the end of the day.

##### What you check first

1. Run `kubectl get nicclusterpolicy nic-cluster-policy -o jsonpath='{.status.state}{"\n"}'` and confirm the policy name is correct.
2. Run `kubectl get nicclusterpolicy nic-cluster-policy -o jsonpath='{range .status.appliedStates[*]}{.name}{" "}{.state}{"\n"}{end}'` to see which component is not ready.
3. Run `kubectl -n nvidia-network-operator get pods -o wide` and `kubectl -n nvidia-network-operator describe pod <pod>` for the failing component.
4. Run `kubectl -n nvidia-network-operator logs <pod> --previous` for the crashed container.
5. On the node, run `lsmod | grep -E "mlx5|ib_core|nvidia_peermem"` and `uname -r` to compare the kernel with the driver build.

##### What the output tells you

A policy with no status means the name is wrong, so the operator never acted. A component that reads `notReady` points to its Pods, and their events hold the reason. A driver Pod that fails to build usually shows a kernel-header mismatch, because the node kernel changed after the image was built. A peer-memory Pod that fails to start usually means the OFED stack is not loaded yet, which is a load-order problem. A component that reads `ignore` is one that the policy does not define, which is normal.

##### The fix

Rename the policy to `nic-cluster-policy` if it is wrong. For a kernel mismatch, use a driver image built for the node's kernel, or pin the kernel to the version that the driver supports. For a load-order problem, let the OFED component finish before the peer-memory component is retried, and confirm with `lsmod` that `ib_core` is present. Change one component at a time and reread `appliedStates` after each change, so you know which change helped.
