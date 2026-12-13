---
id: "tr-gpu-02"
title: "NVLink, Fabric Manager and GPU health"
sidebar_label: "2. NVLink, Fabric Manager, GPU health"
sidebar_position: 2
description: "NVLink domains, NVIDIA Fabric Manager, NVSM and NVDebug health bundles, the GPU data path to the network, DCGM health checks, ECC memory errors, row remapping, Xid codes and node draining, with console troubleshooting cases."
---

# NVLink, Fabric Manager and GPU health

A GPU node can pass every basic check and still run slowly, or fail a large job. This chapter covers two sides of that problem. The first side is the fabric that links GPUs inside one server or rack. That fabric uses NVLink and NVSwitch, and a service called Fabric Manager wires it up. The second side is GPU health. Health means the sensors, memory checks and error codes that tell you whether a card can keep working. Each part starts with plain definitions, then the theory, then the depth that an interview round asks for.

## 6.3 Fabric Manager, NVSM and NVLink domains

### Basics before you start

In simple words, a GPU server holds several GPUs that must talk to each other fast. NVLink is NVIDIA's fast link between GPUs. An NVSwitch is a chip that connects many NVLink ports, so any GPU can reach any other GPU through it. Fabric Manager is the background program that sets up those switches before any work can use them.

Some terms come up again and again in this part.

- Peer-to-peer (P2P). One GPU reads or writes another GPU's memory directly, without a copy through the CPU.
- NVLink domain. The set of GPUs that can reach each other's memory over NVLink.
- Daemon. A program that runs in the background and does a job without a user at the keyboard.
- systemd. The service manager that starts Linux services at boot. A service is a daemon that systemd keeps running.
- Unit file and drop-in. A unit file describes one service. A drop-in is a small extra file that changes a service without editing the original.
- kubelet. The agent on each Kubernetes node that starts and watches the pods on that node.
- containerd. The container runtime that actually starts containers for the kubelet.
- NCCL. The NVIDIA Collective Communications Library. It moves data between GPUs during training.
- NIC. Network interface card, the card that puts bytes on the network.
- RDMA. Remote direct memory access. One machine writes into another machine's memory while the CPUs stay out of the copy.
- NUMA. Non-uniform memory access. A server with two CPU sockets has two memory areas, and each socket reaches its own memory faster than the other socket's memory.

A tiny example makes the main risk clear. A server reboots. The kubelet starts first and accepts a GPU pod. Fabric Manager is still wiring the switches. The pod starts, NCCL finds a slower route, and the job runs at a fraction of its normal speed. No error is logged. The only sign is a slow job.

### 1. NVLink domains and the NVIDIA Fabric Manager (`nvidia-fabricmanager`)

A capacity planner compares two quotes. One server has a pair of GPUs joined by a bridge, and the other has eight GPUs on a shared board. Both advertise NVLink. Before signing, the planner needs to know which design depends on a host daemon to deliver its bandwidth, because that daemon becomes one more service to keep alive.

#### 1.1 What is an NVLink domain, and why does NVSwitch require a Fabric Manager?

An NVLink domain is the set of GPUs that can address one another's High-Bandwidth Memory directly over NVLink using peer-to-peer memory semantics. High-Bandwidth Memory (HBM) is the fast memory that sits on the GPU. Peer-to-peer means one GPU reads or writes another GPU's memory directly, without a copy that passes through the CPU. If the fabric control plane for that domain is not running, GPUs inside the same server or rack cannot open peer-to-peer NVLink handles. A handle is the object a program uses to hold an open connection. Workloads then either fail initialization or silently fall back to host PCIe transfers. PCIe is the standard bus that connects cards to the CPU.

The auditor script for this part models three NVIDIA platform layouts. It helps to picture each one as a different street layout. A two-GPU PCIe bridge is a private driveway between two houses. The two GPUs are wired straight to each other with no intermediate switch chip, so the kernel driver trains those links directly. A kernel driver is the software that runs inside the Linux kernel and talks to the hardware. On an eight-GPU HGX baseboard or a seventy-two-GPU NVL72 rack, the layout changes. All 18 NVLink lanes from each GPU terminate on NVSwitch crossbar ASICs. A crossbar is a grid that connects any input to any output. An ASIC is a chip built for one job. These switch ASICs power on with empty forwarding tables. A table with no entries tells the switch nothing, so no traffic can be routed until Fabric Manager (or NVOS and NMX-M on NVL72) programs the unicast and NVLink SHARP multicast routes. Unicast means one sender to one receiver. Multicast means one send that reaches several receivers.

| NVLink domain type | Max GPUs in domain | NVSwitch ASICs | Per-GPU bidirectional NVLink BW | Aggregate domain BW | Control plane that programs the fabric | Supports NVLink SHARP (`NVLS`)? |
|---|---:|---:|---:|---:|---|---|
| 1. PCIe 2-Way Bridge Pair (e.g., H100 NVL) | `2` | `0` | `600 GB/s` | `1.2 TB/s` | Direct P2P link training in `nvidia.ko` GPU driver; no Fabric Manager needed. | No |
| 2. 8-GPU HGX / DGX Baseboard (H100/H200 or B200) | `8` | `4` (soldered on HGX PCB) | `900 GB/s` (H100) / `1,800 GB/s` (B200) | `7.2 TB/s` (H100) / `14.4 TB/s` (B200) | Host daemon `nvidia-fabricmanager.service` (`/usr/bin/nv-fabricmanager -c /usr/share/nvidia/nvswitch/fabricmanager.cfg`). | Yes (3rd/4th-gen NVSwitch) |
| 3. 72-GPU GB200 / GB300 NVL72 Rack (`18` compute trays) | `72` | `18` (`9` switch trays x `2` ASICs) | `1,800 GB/s` (`1.8 TB/s`) | `129.6 TB/s` (`~130 TB/s`) | NVOS on switch trays + NMX-M (Network Manager eXperience) & cluster Fabric Manager (`superpod-gb300-ra`). | Yes (NVLS in-switch reduction engines) |

Two words come up again and again in this part. Scale-up means adding GPUs inside one server or rack that share a fast fabric. Scale-out means connecting many servers over a network. Latency is how long one small message takes to arrive. Bandwidth is how much data moves per second. A fabric can have excellent bandwidth and still feel slow for small messages. Collective operations send many small steps, so both numbers matter.

Switched scale-up fabrics reach sub-microsecond GPU-to-GPU latency. A microsecond is one millionth of a second. That gap is the reason open scale-up standards such as UALink and SUE-T exist.

| Scale-up interconnect or standard (*AI Data Center Network Design and Technologies*, scale-up systems) | Latency & link architecture | Key protocol & framing parameters |
|---|---|---|
| NVLink / NVSwitch scale-up fabric | `100–300 ns` GPU-to-GPU latency (`~200 ns` at the switch device level) vs `500 ns–1 μs` on PCIe Gen5. | Host `/dev/nvidia-nvswitch*` devices programmed by `nv-fabricmanager` (`18` links per GPU) or NVOS/NMX-M across `18` NVSwitch ASICs in NVL72. |
| UALink (Ultra Accelerator Link) | Open scale-up specification for xPU fabrics. | `8` stations x `4` lanes of `200 Gbps` = `32` lanes / `6.4 Tbps` per xPU with `640-byte` DL flits. |
| SUE-T (Scale-Up Ethernet Transport) | Ethernet-based scale-up transport specification. | Uses AFH (AI Fabric Header) with LLR (Link Layer Retry) and CBFC (Credit-Based Flow Control). |

The boot sequence is easier to see as a picture than as a list.

```mermaid
flowchart TB
  KMD["1. Kernel modules load / nvidia.ko, nvidia-nvswitch.ko"] --> FM["2. Fabric Manager starts / nvidia-fabricmanager.service"]
  FM --> SwProg["3. NVSwitch crossbar programmed / state In Progress to Completed"]
  SwProg --> Runtime["4. containerd, then kubelet / ordered after Fabric Manager"]
  SwProg --> Check{"Did Fabric Manager finish / before the workload started?"}
  Check -->|"yes"| Fast["Healthy: NV18 all-to-all, / NCCL uses NVLink and NVLS"]
  Check -->|"no"| Slow["Silent PCIe fallback / or peer mapping failure"]
```

Read the diagram from the top. The kernel modules load first, because Fabric Manager needs them before it can see any switch. Fabric Manager then does the slow work of programming the crossbar. Only after that should `containerd` and `kubelet` start pods. The decision at the bottom is the question to ask after every reboot. Did Fabric Manager finish before the first workload started? If yes, the node runs at NVLink speed. If no, the node falls back to a slower path, and the failure is silent.

The table below turns the same four steps into something you can check on a real node. Each row names the step, what it does, and the detail to look for.

| Step | What happens | Detail |
|---|---|---|
| 1. Kernel modules | `nvidia.ko` and `nvidia-nvswitch.ko` load | Exposes `/dev/nvidia0..7` and `/dev/nvidia-nvswitch0..3`. |
| 2. Fabric Manager | `nvidia-fabricmanager.service` (`15.234s` boot init in the example) | `ExecStart=/usr/bin/nv-fabricmanager -c /usr/share/nvidia/nvswitch/fabricmanager.cfg`, locked to the exact driver version (`570.59` equals `570.59-1`). |
| 3. Crossbar programming | `4` NVSwitch ASICs on an 8-GPU HGX node | Trains `8` GPUs x `18` links (`144` sub-links), programs unicast and NVLS SHARP routing tables, moves Fabric State from `In Progress` to `Completed`. |
| 4. Runtime ordering | `containerd.service` then `kubelet.service` | Systemd drop-in: `After=nvidia-fabricmanager.service` and `Wants=nvidia-fabricmanager.service`. |
| Healthy outcome | Fabric Manager completed first | `nvidia-smi topo -m` shows `NV18` all-to-all; NCCL uses NVLink and NVLS (`~800 GB/s` bus bandwidth on H100). |
| Failed outcome | Fabric Manager stopped, mismatched, or lost a boot race | `topo -m` or NCCL drops to `SYS` or `PIX` (`~800 GB/s` down to `~90 GB/s`) or logs Xid `74`. |

#### 1.2 `nvidia-fabricmanager.service` lifecycle, version locking, and the `kubelet` boot race

Picture the Monday after a maintenance window. The team patched the driver on a set of GPU servers, rebooted them, and the dashboards turned green. Two days later, one node runs a training job at a fraction of its earlier speed. Nobody touched the code. The cause is usually one of three mistakes, and the three rules below are written to catch each one.

On an eight-GPU HGX server, three operational mistakes routinely break the NVLink mesh after maintenance windows. They are version drift between the driver and Fabric Manager, systemd boot races against `kubelet`, and misdiagnosing a soldered NVSwitch failure as a GPU failure. The auditor script checks all three rules.

The first rule is about versions. Think of the driver and Fabric Manager as two halves of a plug and socket. If the pin layout changes on one half, the other half no longer fits. Fabric Manager talks to the kernel NVSwitch driver through a private interface between compiled programs, called an application binary interface, or ABI. The two must therefore come from the same release, so the Fabric Manager package version must equal the driver version. A mismatch rarely announces itself at login. It shows up as Fabric Manager exiting at startup, which leaves the switches uninitialized and the node quietly slow.

Boot order is the rule people skip most often. In systemd, a unit can say that it wants another unit, and it can separately say that it must start after that unit. Those are two different statements. Wanting a service does not put the order right, because only the After= line controls the order.

The second rule is about order. In the `systemd-analyze blame` example below, Fabric Manager needs 15.234 seconds to start, while `containerd` needs 10.123 and `kubelet` 5.234. The source example attributes that time to training 144 NVLink sub-links and programming four NVSwitch ASICs. Treat 15 seconds as an illustrative figure from that example, not an NVIDIA specification. The real time varies with the system and driver version. In systemd, `Wants=` or `Requires=` declares a dependency but does not set startup order. Pair `Wants=` with `After=nvidia-fabricmanager.service` on both `containerd` and `kubelet`.

The third rule is about what to replace. When `dmesg` logs Xid 74 for an NVLink error, recall that each SXM GPU is a bolted Field-Replaceable Unit, or FRU. An FRU is a part a technician swaps as one piece. SXM is the socket style of a GPU board. The four NVSwitch ASICs are soldered onto the HGX baseboard, so a failed switch ASIC means returning the whole baseboard to the vendor under a return merchandise authorization, or RMA. An RMA is the paperwork that starts a hardware return. Replacing the wrong part wastes a visit and leaves the fault in place, which is why the health tools in the next section matter. They show which box failed before you order anything.

| Operational rule | Exact versions, timings, or error codes | Consequence of violation & remediation |
|---|---|---|
| 1. Strict driver version lock | `nvidia-driver` `570.59` must match `datacenter-gpu-manager-fabricmanager` `570.59-1` (`nvsm versions` in the BCM manual; mismatch example `570.59` vs `550.90.07-1`). | Fabric Manager exits on startup, leaving NVSwitch uninitialized; lock both packages in apt/yum or BCM software image. |
| 2. Systemd boot ordering (`After=` + `Wants=`) | `systemd-analyze blame`: `nvidia-fabricmanager.service` takes `15.234s` (`144` sub-links across `4` switches), `containerd.service` takes `10.123s`, and `kubelet.service` takes `5.234s`. | Kubelet admits GPU pods before NVSwitch programming finishes, dropping NCCL from `~800 GB/s` to `~90 GB/s`; add `After=` and `Wants=` drop-ins. |
| 3. Xid `74` NVLink Error & FRU boundary | Kernel logs `Xid 74` (`NVLink Error`); `nvidia-smi nvlink --errorcounters` and `dcgmi diag -r 2` isolate port vs switch ASIC faults (`312 GB/s` degraded pair). | SXM GPU is a bolted FRU, whereas the `4` NVSwitch ASICs are soldered to the HGX PCB; a dead NVSwitch ASIC requires an OEM HGX baseboard RMA. |

### 2. NVSM and NVDebug: in-band health data and support bundles

A node shows a missing PCIe device in the morning report. Before anyone opens a ticket with the vendor, the on-call engineer needs three answers. Which part is unhealthy? What do the logs say? Can the evidence be bundled for NVIDIA Enterprise Support in one step?

#### 2.1 NVIDIA System Management (`NVSM`): Host CLI vs BCM `cmsh` wrapper

When an HGX or DGX node reports a degraded NVLink fabric or missing PCIe device, engineers need a single in-band tool to check component health and collect a support archive for NVIDIA Enterprise Support. In-band means the tool runs inside the operating system and reads the hardware through the Linux kernel. The other path is out-of-band. It goes through the BMC (baseboard management controller), a small computer on the server board that keeps working when Linux is down. Redfish, a standard web interface that most BMCs expose, is the usual way to query it. Out-of-band access travels over a dedicated management network. NVIDIA System Management, called NVSM here, runs inside Linux. It monitors GPUs, NVSwitches, NVLink-C2C, DIMMs, NVMe drives, fans, and power supplies.

Base Command Manager (BCM) is the cluster management software that runs on the head node, the machine that looks after the other nodes. Its `cmsh` shell is the command line for that software.

In the BCM 11 Administrator Manual, Section 10.13, Base Command Manager provides a cluster-wide `nvsm` wrapper inside `cmsh` device mode. It sits alongside an automated `NVSMHealthDump` monitoring action on the active head node. When extracted, an `nvsm health` archive exposes a structured two-level directory tree (`boot/`, `etc/`, `nvsmhealth_commands/`, `proc/`, `usr/`, `var/`, plus JSON health files). That archive captures hundreds of system command outputs and `/proc` states for offline root-cause analysis. The `/proc` folder is a view of kernel and process state. Think of the archive as a snapshot folder. Support staff can unpack it on any machine and read the health files offline, which helps when the broken node will not answer a login.

| `cmsh` `device -> nvsm` subcommand | Options | Operational purpose & output |
|---|---|---|
| `nvsm alerts` | `--start <idx>`, `--limit <N>`, `-n <nodes>` | Lists active hardware and fabric alerts across nodes, such as `NVLink-C2C is reporting... System entered degraded... Unexpected Link Count`, `GPU0 is reporting NVLink link 0...`, or `PCI sub-system... Device is missing`. |
| `nvsm health` | `--quick`, `--tags <tags>`, `-n <nodes>` | Executes a full health dump on target nodes and writes `/cm/shared/nvsm/<node>_YYYY-MM-DD-HH-MM-SS.tar.xz` (`417MiB` in the manual's example, `node001_2025-01-24-04-51-31.tar.xz`). A full dump takes about `15 minutes`; `--quick` finishes faster (`5.9MiB`) using more transient CPU and RAM. |
| `nvsm info` | `--history` | Displays the filename and size of the most recent health dump, or all historical dumps with `--history`, under `/cm/shared/nvsm/`. |
| `nvsm status` | `-n <nodes>` | Shows whether a health dump is currently running (`duration`, `log`, `status: active`, `success: yes`, `Result: good`). |
| `nvsm stop` | `-n <nodes>` | Aborts an in-progress health dump; partial data collected so far is left as an uncompressed directory rather than a `.tar.xz` archive. |
| `nvsm versions` | `--details`, `-c <category>` | Queries component software and firmware versions across nodes (`cuda-driver 12.8`, `datacenter-gpu-manager 1:4.0.0~10338`, `datacenter-gpu-manager-fabricmanager 570.59-1`, `dgx-release 7.0.0`, `kernel 6.8.0-31-generic-64k`, `nvidia-driver 570.59`, `nvsm 24.09.05`, `platform PG548`, `sbios 02.03.13`, `vBIOS 0..3 97.00.6c.00.03`). |

#### 2.2 `NVDebug` (`nvdebug`): Multi-platform host, BMC, Redfish, and NVSwitch log collection

Picture an outage where the host Linux shows the GPUs as present, yet the switch management controller reports errors and the BMC keeps a log of its own. Pulling each source by hand means one SSH session per host and one Redfish query per controller. The minutes add up, and each manual step is a chance to copy the wrong file. While `nvsm` targets in-band DGX health, complex fabric failures often require pulling logs at the same time from the host OS, IPMI, Redfish, and NVSwitch management controllers across x86 and Arm platforms. IPMI (Intelligent Platform Management Interface) is an older standard for many of the same BMC functions. Running manual SSH and Redfish loops by hand during an outage is slow and error-prone.

To automate multi-plane log collection, the BCM 11 Administrator Manual, Section 10.14, provides the `nvdebug` tool inside `cmsh` device mode. Starting a collection on a target node launches a transient systemd service and writes compressed log bundles to the shared cluster filesystem. A transient service exists only for the length of one job. It starts, collects its logs, writes the bundle, and goes away. The shared cluster filesystem is a directory that every node can see, so the bundle lands in one place rather than on the node that broke.

| `nvdebug` parameter or command | Supported values & flags | Operational behavior & telemetry |
|---|---|---|
| Platform types (`-t, --platform`) | `5` platform types: `DGX`, `arm64`, `x86_64`, `NVSwitch`, and `HGX-HMC`. | Selects platform-specific hardware registers and firmware log collectors. |
| Log collector groups (`-g, --loggroup`) | `5` log groups: `HealthCheck`, `Host`, `IPMI`, `Redfish`, and `SSH`. | Filters which management planes are queried during bundle generation. |
| `nvdebug start` / `stop` / `history -v` | `-n <nodes>`, `-t <platform>`, `-g <loggroup>` | Starts or stops `cm-nvdebug@<node>.service` and lists archived bundles under `/cm/shared/nvdebug/<hostname>`. |
| `nvdebug status -n node001 --json` | `--json` | Reports live collection resource usage: `cpu: 0.076`, `duration: 16`, `memory: 8261632`, `pid: 205704`, `status: "active"`. |

### 3. From the NVLink domain to the scale-out fabric: GPUDirect RDMA, GDS, ConnectX, and NCCL

Picture a training job that spans a whole row of servers. The GPUs inside each box look perfect in `nvidia-smi`, yet the job slows every time a gradient has to leave the box. The problem sits somewhere on the way out of the server, and this section follows that path one stop at a time.

Once intra-node NVLink and Fabric Manager are healthy, tensors must leave the NVLink domain over PCIe and network adapters to synchronize gradients or read training data across the cluster. A gradient is the list of numbers that tells the model how to change. Synchronizing gradients means every GPU shares its numbers with the others. A network adapter, called a NIC (network interface card), is the card that puts those bytes on the wire. RDMA (Remote Direct Memory Access) lets one machine write into another machine's memory while the CPUs stay out of the copy path. If any link in that GPU-to-PCIe-to-NIC-to-switch chain falls back to host CPU staging, multi-node throughput collapses even when every GPU and NVSwitch inside the server is healthy.

```mermaid
flowchart LR
  subgraph NodeA["GPU Server A (NUMA-Aligned PCIe Switch Complex)"]
    direction TB
    GA["GPU 0 HBM (80 GB / 180 GB) / Exposes BAR1 (Large BAR / Above 4G Decoding)"]
    SwA["Dedicated PCIe Gen5/Gen6 Switch / (topo -m: GPU0 <-> mlx5_0 = PIX)"]
    NICA["ConnectX-7 (400G NDR, 50 GB/s) / or ConnectX-8 (800G XDR, 100 GB/s)"]
    NVMeA["Local NVMe SSD / (PIX to GPU 0)"]
    RAMA["Host CPU & System RAM / (Bypassed in Data Path)"]
    GA <==>|"PCIe Gen5 x16 (64 GB/s)"| SwA
    SwA <==>|"GPUDirect RDMA (nvidia-peermem)"| NICA
    SwA <==>|"GPUDirect Storage (libcufile / cuFileRead)"| NVMeA
    RAMA -.->|"Slow Host Bounce Buffer Fallback / (~50 Gbps RDMA or ~10 GB/s POSIX Page Cache)"| SwA
  end

  subgraph Fabric["Lossless Scale-Out AI Fabric (1:1 Non-Blocking Fat-Tree)"]
    direction TB
    Leaf["Rail-Optimized Leaf Switches / (64-port Quantum-2 400G NDR: 32 down / 32 up)"]
    Spine["Spine Switches (1:1 Non-Blocking) / In-Network SHARP (CollNet) Reductions"]
    PFS["Parallel File System (WEKA / Lustre) / 200 GB/s over NVMe-oF RDMA"]
    Leaf <==>|"1:1 Uplinks"| Spine
    PFS <==>|"Dedicated Storage Fabric"| Leaf
  end

  NICA <==>|"Zero-Copy RDMA Wire (~390 Gbps / port)"| Leaf
```

#### 3.1 Why GPU networking exists: 3D Parallelism, TCP/IP overhead, and switch-buffer jitter

Data parallelism gives every GPU a full copy of the model and a different slice of the batch. A batch is the group of training examples used in one step. Pipeline parallelism splits the model into stages that sit on different GPUs. Tensor parallelism splits one layer across several GPUs. Training that combines these styles is often called 3D parallelism. In synchronous distributed training across Data, Pipeline, and Tensor Parallelism, every GPU must exchange gradients or activations at the end of every micro-step. An activation is the output of one layer that the next layer needs. A collective is one of these group exchanges, and a micro-step is one small slice of a training step. Each exchange works as a lockstep. When the network introduces high latency, CPU copy overhead, or microburst queueing jitter, the entire GPU fleet sits idle waiting for the slowest rank to finish its collective. A rank is one process in the job, usually one GPU. Jitter means small, random changes in delay. A microburst is a short spike of traffic that fills a queue for a moment.

Think of a socket call as asking the kernel, the core of the operating system, to carry a letter for you. A socket is the software endpoint for network traffic. The program hands the letter over, the kernel copies it into its own buffers, and the kernel splits it into frames that fit the network's MTU (maximum transmission unit, the largest frame the link carries). Every one of those steps costs CPU time. TCP/IP is the standard network protocol stack that most software uses by default. Standard Linux TCP/IP socket calls force a seven-step kernel penalty. The steps are user-to-kernel context switches, socket buffer copies, software TCP checksums, MTU segmentation, and millions of CPU interrupts per second. Similarly, routing AI training traffic through shared deep-buffer enterprise Ethernet switches introduces microburst queueing delays and packet drops unless lossless RDMA flow control is engineered end-to-end. A deep-buffer switch holds many packets in memory before it drops any. That sounds safe, but a burst from many GPUs at once fills the queue, and the packets then wait in line.

| Production scenario | Network bottleneck mechanism | Quantified impact & architectural fix |
|---|---|---|
| 1. Synchronous 3D Parallelism collective wait | `10,000` GPUs finish forward/backward compute in `2 ms`, then wait `50 ms` for network `AllReduce` / `AllGather`. | Cluster runs at `2 / 52 ≈ 4%` compute efficiency (`9,999` GPUs stall if GPU `10,000` is delayed by `10 ms`). |
| 2. 7-step TCP/IP kernel socket penalty | `100`-node Ray reinforcement-learning cluster with `100GbE` ConnectX-5 NICs uses standard Linux TCP sockets (`send()`) instead of RDMA. | `node_cpu_seconds_total` (`system` kernel threads) pins at `100%` CPU utilization and network throughput caps at `30 Gbps`; fixed by switching to kernel-bypass RDMA (`RoCEv2` / Verbs). |
| 3. Enterprise Ethernet VLAN & deep-buffer switch proposal | Proposal to save `$2 Million` on a `500`-server H100 cluster by sharing enterprise core switches via VLANs and QoS. | Fails under synchronous `AllReduce` microbursts (`10 ms` deep-buffer queuing stalls all ranks); requires dedicated non-blocking InfiniBand or lossless RoCEv2 (`PFC`/`ECN`). |

#### 3.2 `GPUDirect RDMA` (`BAR1` + `nvidia-peermem`) vs `GPUDirect Storage` (`GDS`, `libcufile`, `DALI`)

Picture a parcel that arrives at a warehouse before it reaches the right house. It arrives, but it took an extra trip, and someone has to carry it again. A bounce buffer works the same way. An RDMA adapter that writes into host memory does not put the data where the GPU needs it, so the GPU has to read a second copy across PCIe. The same extra trip shows up in storage, where standard Python file reads pass training data through the Linux kernel Page Cache, a region of RAM that holds recently read files.

Enabling RDMA on the network adapter is only half the battle. Standard RDMA moves packets from the wire into host CPU DDR5 system memory. That forces the GPU to perform a second PCIe copy from system RAM into GPU HBM, known as the Host Bounce Buffer. The same bottleneck hits storage pipelines when standard Python file reads stage training data through the Linux kernel Page Cache.

NVIDIA solves both host-memory bottlenecks by exposing GPU HBM directly onto the PCIe bus via BAR1. A BAR (base address register) is a window that a PCI device uses to show its memory to the rest of the system. With this window, network adapters and NVMe controllers can DMA straight into GPU memory without touching the host CPU. DMA (direct memory access) means a device moves data into memory without the CPU copying each byte. BAR1 is the window through which other devices on the bus reach GPU memory. The BIOS settings in the table below control whether that window is large enough. GPUDirect RDMA uses the `nvidia-peermem.ko` kernel module to register GPU HBM pages with the InfiniBand or RoCE subsystem. InfiniBand and RoCE are two high-speed network types used for AI clusters. Similarly, GPUDirect Storage uses `libcufile` and `nvidia-fs.ko` to move data directly between local NVMe or remote NVMe-oF storage arrays and GPU HBM. NVMe-oF means NVMe storage reached over the network.

| Zero-copy technology | Required host hardware, BIOS, & kernel components | Production symptom when broken (`Customer Scenarios`) | Validated engineering fix |
|---|---|---|---|
| GPUDirect RDMA (GPU `←>` NIC `←>` Network `←>` NIC `←>` GPU) | BIOS Above 4G Decoding / Large BAR (`BAR1`), PCIe ACS disabled, `nvidia-peermem.ko` loaded, and GPU + NIC sharing a local PCIe Switch (`PIX`). | `4` DGX H100 servers on a `400G` InfiniBand switch achieve only `~50 Gbps` (`6.25 GB/s`) in PyTorch/NCCL due to Host Bounce Buffer staging. | Load `nvidia-peermem`, disable PCIe ACS, enable BIOS Large BAR, and confirm `GPU Direct RDMA` on `NET/IB` in `NCCL_DEBUG=INFO`. |
| GPUDirect Storage (GDS: NVMe / NVMe-oF `←>` NIC/PCIe `←>` GPU) | Local NVMe or remote NVMe-oF parallel file system (`WEKA`, `Lustre`, `IBM Storage Scale`), `nvidia-fs.ko`, and `libcufile` (`cuFileRead` / `cuFileWrite`). | `200 GB/s` WEKA array feeding `10 million` dashcam videos over `400G` IB caps at `10 GB/s` and `15%` GPU utilization via POSIX `open()`/`read()` Page Cache. | Refactor data loader to NVIDIA DALI with GDS (`cuFile`) and verify with `gdscheck -p` and `gds_stats`. |

#### 3.3 `ConnectX-6`, `ConnectX-7`, and `ConnectX-8` PCIe physics & the dual-200G OEM trap

A buyer asks for the fastest network card for the newest GPUs. The quote arrives with a card that sounds right, and the real question is whether the server's slot can carry that speed. PCIe, the Peripheral Component Interconnect Express bus, is the highway between the GPU, the network card, and the CPU. Its speed depends on the generation and on the lane count of the slot, which is the x16 part of each name. A lane is one pair of wires that carries data in each direction.

A GPU cannot push data onto the network faster than its local PCIe slot and network adapter can carry it. If a server pairs a Hopper or Blackwell GPU with an older PCIe generation or splits bandwidth across mismatched network cards, the PCIe bus becomes the bottleneck before packets ever reach the switch. Hopper and Blackwell are NVIDIA GPU generations.

A SmartNIC is a network card with its own processing. OEM stands for original equipment manufacturer, the company that assembles the complete server. Matching the SmartNIC generation to the GPU generation is governed by PCIe x16 slot bandwidth. In one customer scenario, a discount OEM advertised 400 Gbps per H100 GPU by pairing two 200 Gbps ConnectX-6 PCIe Gen4 cards per GPU. Because each ConnectX-6 is capped at 200 Gbps and the GPU often lacks a direct local PCIe switch path to the second card, multi-rail NCCL routing degrades. Multi-rail means traffic is spread across several network ports. Production H100 and B200 servers require a 1:1 generationally matched 400G ConnectX-7 or 800G ConnectX-8 pairing. Think of the dual-card layout as two narrow pipes feeding one faucet. On paper the total looks right. In practice each card has its own path to the GPU, and multi-rail traffic is only as fast as the weakest path. NCCL has to choose which port each GPU uses, and a poor choice slows the whole collective.

| SmartNIC generation | Line rate per port | Line rate in Bytes/sec | Host PCIe bus interface | Unidirectional PCIe x16 ceiling | Optical transceiver form factor | Matched GPU generation |
|---|---:|---:|---|---:|---|---|
| ConnectX-6 | `200 Gbps` (`HDR` / `200GbE`) | `25 GB/s` (`50.0 GB/s` across dual `200 + 200 = 400` trap) | `PCIe Gen4 x16` | `32 GB/s` | `QSFP56` | Ampere A100 |
| ConnectX-7 | `400 Gbps` (`NDR` / `400GbE`) | `50 GB/s` (`50.0 GB/s <= 64.0 GB/s`) | `PCIe Gen5 x16` | `64 GB/s` | `OSFP` (larger heatsink for 400G lasers) | Hopper H100 / H200 |
| ConnectX-8 | `800 Gbps` (`XDR` / `800GbE`) | `100 GB/s` | `PCIe Gen6 x16` | `128 GB/s` | `OSFP` / Co-Packaged Optics (`CPO`) | Blackwell B200 / GB300 |

#### 3.4 Scale-out fat-tree sizing (`1,024 GPUs`), `1:1` non-blocking vs `2:1` oversubscription, and storage plane isolation

Imagine a full row of servers, each one sending at full speed in the same instant, because every rank is waiting on the same collective. The network team needs to know whether the leaf and spine switches can absorb that burst without queueing. Leaf switches connect the servers. Spine switches connect the leaf switches. Oversubscription means the downlinks offer more traffic than the uplinks can carry. It is harmless for ordinary web traffic that comes and goes, and it is harmful here.

Even when every server has healthy NVSwitches, GPUDirect RDMA, and matched ConnectX-7 adapters, the cluster will stall if the top-of-rack and spine switches are oversubscribed or shared with bulk storage traffic. Top-of-rack means the switch that sits at the top of one server rack. Because all ranks in a synchronous training collective transmit at line rate at the exact same microsecond, traditional data-center oversubscription ratios immediately cause congestion.

Non-blocking means every downlink has a matching uplink path, so a packet never waits for a shared link to free up. A fat-tree is a layered topology in which the bandwidth is spread across more links toward the top. Rail-optimized means each GPU rail, or network port, is wired to its own leaf switch.

Production AI fabrics follow three rules. They use 1:1 non-blocking rail-optimized fat-trees, enforce zero spine oversubscription on compute fabrics, and keep the compute fabric physically separate from the storage fabric.

| Cluster fabric design scenario | Port & switch geometry | Operational behavior & why it matters |
|---|---|---|
| 1. Sizing a `128`-node (`1,024`-GPU) DGX H100 fat-tree (`Scenario 1`) | `64`-port Quantum-2 `400G` NDR switches (`32` ports down / `32` ports up = `1:1`). `1` Leaf Group of `8` rail-optimized Leaf switches serves `32` DGX nodes (`256` GPUs). | `128` servers (`1,024` GPUs / `1,024` NICs) require `4` Leaf Groups (`32` Leaf switches, `1,024` uplinks) connected to `16` Spine switches. |
| 2. Why `2:1` spine oversubscription fails (`Scenario 2`) | Leaf switch connects `32` server ports down (`32 x 400G`) with only `16` uplinks to the Spine (`2:1` oversubscription). | A `512`-GPU training job running synchronous `AllReduce` drives `400 Gbps` on all `32` downlinks simultaneously, saturating the `16` uplinks and triggering IB credit backpressure. Credit backpressure means the sender must wait for the receiver to free buffer space. |
| 3. Why storage (`100 GB` checkpoints) must be isolated (`Scenario 3`) | Bursting a `100 GB` checkpoint write over the shared compute InfiniBand switches. | Bulk storage frames fill switch buffers and cause head-of-line queueing jitter for latency-sensitive `AllReduce` packets; isolate storage onto a separate fabric via BlueField-3 DPUs. A DPU (data processing unit) is a smart network card that can run the storage traffic on its own path. |

Each row in the table above answers one design question. Which fabric shape does the cluster need? How many leaf and spine switches does it take? Where does the storage traffic go? The numbers in the scenarios are worked examples, and the same arithmetic applies when you change the switch size or the server count.

### 4. Topology-aware placement and the 3-step benchmark hierarchy (`nvbandwidth` → `ib_write_bw` → `nccl-tests`)

A GPU server has two CPU sockets, and each socket owns part of the cores, memory, and GPUs. A scheduler that ignores that layout can hand one pod a GPU on one socket and its CPU cores on the other. The pod starts, but every transfer then crosses the link between the sockets. NUMA (non-uniform memory access) is the name for this layout, where each socket has local memory and reaching the other socket costs extra time. Keeping a pod on one socket is the job of the Topology Manager, and the next subsections explain how it decides.

#### 4.1 Kubernetes Topology Manager (`single-numa-node`) and the `16-Core → 12-Core` fix

A ticket reports eight GPUs sitting idle while pods stay pending with a TopologyAffinityError. The GPU list looks free, and the admission error does not name the missing cores. Admission means the kubelet's check that a pod fits on the node before it starts. Working out which resource ran out takes some arithmetic, and the table below does that arithmetic for you.

On a dual-socket GPU server, if Kubernetes assigns a pod a GPU on NUMA node 0 but allocates CPU cores or an SR-IOV NIC on NUMA node 1, every host-to-device transfer and network call must cross the inter-socket UPI or Infinity Fabric link. SR-IOV is a way to share one network card among several virtual functions. UPI and Infinity Fabric are the links between CPU sockets. Conversely, enabling strict single-NUMA enforcement without accounting for OS and DaemonSet CPU overhead causes pods to fail admission with a topology affinity error while GPUs sit idle. A DaemonSet is a Kubernetes object that runs one copy of a pod on every node, often for logging or monitoring.

The kubelet Topology Manager coordinates CPU, memory, GPU, and NIC alignment for pods in the Guaranteed QoS class that request integer CPU cores. QoS stands for quality of service, the label Kubernetes uses to rank pods. A pod gets the Guaranteed class when its requests match its limits, and that class is the one that receives exclusive CPU cores. An integer request asks for whole cores, such as 16. A fractional request does not qualify. The simulator in the chapter's lab models all four policies and reproduces a real customer incident. When OS threads reserve 2 CPU cores on NUMA 1, the eighth pod is blocked until the per-pod CPU request is right-sized from 16 cores down to 12 cores.

| Policy or scenario | Kubelet admission rule & NUMA math | Result on a `128`-core (`64`/NUMA), `8`-GPU (`4`/NUMA) server |
|---|---|---|
| `none` (default) / `best-effort` | `none` ignores NUMA locality; `best-effort` prefers aligned placement but admits split-NUMA pods if needed. | Admits pods across split sockets, causing non-deterministic cross-socket latency. |
| `restricted` / `single-numa-node` | Rejects pod with `TopologyAffinityError` unless devices fit within the minimum NUMA nodes (`restricted`) or `1` single NUMA node (`single-numa-node`). | Enforces local PCIe/NUMA locality for `Guaranteed` QoS pods with integer CPU requests. |
| Broken: `16` CPUs + `1` GPU per pod (`2` OS cores on NUMA 1) | NUMA 0 (`64` free cores) admits Pods 1–4 (`4 x 16 = 64` cores, `4` GPUs). NUMA 1 (`64 - 2 = 62` free cores) admits Pods 5–7 (`3 x 16 = 48` cores, `3` GPUs). | Strands `62 - 48 = 14` free CPU cores and `1` unused GPU on NUMA 1; Pod 8 (`5th` pod in note narrative) fails with `TopologyAffinityError` (`14 < 16`). |
| Fixed: `12` CPUs + `1` GPU per pod (`2` OS cores on NUMA 1) | Right-size pod request to `12` integer CPU cores after profiling actual CPU utilization. | NUMA 0 uses `4 x 12 = 48 <= 64` cores and NUMA 1 uses `4 x 12 = 48 <= 62` cores; all `8` pods schedule cleanly under `single-numa-node`. |

#### 4.2 The 3-step hardware-to-application benchmark hierarchy (`diagnose_three_step_data_path_benchmarks`)

A training job that used to finish overnight now runs into the next afternoon. The team has already changed a few NCCL environment variables, and nothing moved. This is the point where guessing stops working and the layers need to be checked in order.

When a distributed training job runs slowly or stalls, debugging inside Python or tweaking NCCL environment variables at random wastes hours. A slow job can be caused by a dead InfiniBand Subnet Manager, a dirty optical transceiver, a downtrained PCIe riser, a missing peer-memory kernel module, or tiny PyTorch gradient buckets. The Subnet Manager is the software that assigns addresses and routes on an InfiniBand fabric. A riser is a small board that holds a card at a right angle. Downtrained means the link runs at fewer lanes or a lower speed than it should.

Follow a sequential benchmark ladder. Check port state first, intra-node `nvbandwidth` second, raw wire `ib_write_bw` third, and `nccl-tests` fourth. Each step proves one physical layer before you inspect application code.

Think of the ladder as a set of gates. Each gate proves one layer is healthy, and the next gate only means something after the previous one opens. The port state comes first, because a dead link makes every later test meaningless. The intra-node test comes next and checks the PCIe path inside the box. The raw wire test checks the cable and the switch. The NCCL test comes last because it exercises the full stack, and a failure there is hard to read unless the earlier gates passed. Application profiling belongs after all of them, since a slow model cannot be blamed on the network until the network is proven.

```mermaid
flowchart TB
  Start["Ticket: distributed training / is slow or stalling"] --> S0{"Step 0 / InfiniBand port state / and counters"}
  S0 -->|"Initializing"| F0A["Subnet manager / not running"]
  S0 -->|"error counters above 0"| F0B["Dirty optics / or damaged fiber"]
  S0 -->|"Active, no errors"| S1{"Step 1 / intra-node bandwidth"}
  S1 -->|"25 to 30 GB/s"| F1["PCIe link down-trained"]
  S1 -->|"50 to 60 GB/s"| S2{"Step 2 / raw RDMA bandwidth"}
  S2 -->|"about half of line rate"| F2["Degraded lane or / RoCE PFC / ECN loss"]
  S2 -->|"about line rate"| S3{"Step 3 / NCCL transport"}
  S3 -->|"NET/Socket"| F3A["TCP socket fallback"]
  S3 -->|"NET/IB without GDR"| F3B["Host bounce buffer"]
  S3 -->|"NVLink + GPUDirect RDMA"| S4{"Step 4 / application profile"}
  S4 -->|"many tiny AllReduces"| F4["Small-message latency"]
```

| Step | Check | Finding | Cause and fix |
|---|---|---|---|
| 0 | `ibstat mlx5_0`, `rdma link show`, `/sys/class/infiniband/*/counters` | `Physical state: LinkUp` but `State: Initializing` (`CA type: MT4129`, FW `28.39.2048`) | Subnet Manager (`OpenSM` / `UFM`) not running or unreachable; start SM and verify `State: Active` and `SM lid`. |
| 0 | Same (`/sys/class/infiniband/mlx5_0/ports/1/counters/*`) | `symbol_error`, `port_rcv_errors`, `link_error_recovery`, or `VL15_dropped` above `0` | Dirty optical transceiver or damaged fiber: clean or replace optics and verify with `mlxlink`. |
| 1 | `nvbandwidth -t device_to_host_memcpy_ce` | `25–30 GB/s` (`28 GB/s`) instead of `50–60 GB/s` (`56 GB/s`) on PCIe Gen5 x16 | PCIe link downtrained (`x16` to `x8`): inspect `lspci -vv` `LnkSta`, reseat the riser or GPU. |
| 2 | `ib_write_bw --report_gbits --duration 30` | `~195 Gbps`, half of `~390 Gbps` (`392 Gbps`) on `400G` NDR | Degraded optical lane or RoCE PFC/ECN loss: inspect `ibstat` and `mlxlink` width and speed. |
| 3 | `nccl-tests` (`all_reduce_perf`) with `NCCL_DEBUG=INFO` | Log shows `NET/Socket` | TCP/IP socket fallback: expose `/dev/infiniband` in the container and set `NCCL_IB_HCA`. |
| 3 | Same (`all_reduce_perf` with `NCCL_DEBUG=INFO`) | `NET/IB` without GDR (`~50 Gbps`, `6.25 GB/s`) | Host CPU bounce buffer: load `nvidia-peermem`, disable PCIe ACS, enable BIOS Large BAR. |
| 4 | Nsight Systems, PyTorch DDP `AllReduce` message sizes | Thousands of tiny `256 KB` `AllReduce` calls (job `40%` slow) | Latency-dominated small messages: raise DDP `bucket_cap_mb` from default `25 MB` to `50 MB`. |

### 5. Commands and configurations that matter

A new node arrives in a rack with a handover note that says its fabric is healthy. Before the team trusts the note, someone types a short list of commands and compares the output with the numbers in this chapter. The commands below are that list.

The commands below follow the BCM 11 Administrator Manual, Sections 10.13 and 10.14. No multi-node HGX or InfiniBand hardware was available when this material was prepared, so the commands below were not run on live hardware. Each command is marked `(untested here)` in its comment.

#### 5.1 Verify `nvidia-fabricmanager.service` and enforce systemd ordering before `containerd`/`kubelet`

When an eight-GPU HGX server boots or updates its driver packages, verify that Fabric Manager matches the exact driver version. Then inspect systemd boot timings so `kubelet` cannot race ahead of NVSwitch initialization. The first command lists installed packages, so you can compare the driver and Fabric Manager versions side by side. The second command checks whether the service is running. The `systemd-analyze` commands report how long each unit took to start, and that report is where the boot race shows up.

```bash
# 1. Verify that nvidia-fabricmanager package matches the installed driver branch (untested here)
dpkg -l | grep -E 'nvidia-driver|nvidia-fabricmanager|datacenter-gpu-manager'
systemctl status nvidia-fabricmanager.service

# 2. Inspect Fabric Manager startup duration in the boot chain (~15.234s on 8-GPU HGX) (untested here)
systemd-analyze
systemd-analyze blame | head -n 10
systemd-analyze critical-chain kubelet.service
```

A drop-in is a small override file. It adds lines to a service without editing the vendor's original unit file, which keeps the change in one place. Create `/etc/systemd/system/containerd.service.d/wait-for-fabricmanager.conf` and the identical drop-in for `kubelet.service`. Both files hold the same two lines, because both services must wait for the same Fabric Manager.

```ini
[Unit]
After=nvidia-fabricmanager.service
Wants=nvidia-fabricmanager.service
```

#### 5.2 Run `nvsm` and `nvdebug` on a DGX host and inside BCM `cmsh`

A DGX node shows a fabric alarm late on a Friday. You want the health state from the node itself, and you also want the cluster head node to gather a support archive without logging in to each box. The two paths below cover both cases.

To inspect in-band health on a single DGX node or collect cluster-wide support archives from the Base Command Manager head node, use `nvsm` and `nvdebug`.

The first block runs on the node itself through the Linux command line. The second block asks the BMC for thermal readings over HTTPS. In that command, the user option supplies a username and password, and the insecure option tells curl to skip certificate checking. That is common on a BMC with a self-signed certificate, but it is a risk on an untrusted network.

```bash
# 1. Directly on a DGX host (in-band Linux CLI) (untested here)
sudo nvsm show health
sudo nvsm dump health

# 2. Out-of-Band Redfish thermal check against the BMC (untested here)
curl -u admin:password -k https://<BMC_IP>/redfish/v1/Chassis/1/Thermal
```

Inside Base Command Manager `cmsh`, the prompt shows which mode you are in. The line `device` moves you into device mode, and the `nvsm` and `nvdebug` lines after it act on the node names you pass with `-n`. A bracketed range of node names, as the block below shows, covers several DGX systems in one line.

```text
[basecm11]% device
[basecm11->device]% nvsm versions -n node001
[basecm11->device]% nvsm alerts -n node001
[basecm11->device]% nvsm health -n dgx-[001-002]
[basecm11->device]% nvsm status -n dgx-[001-002]
[basecm11->device]% nvsm info --history
[basecm11->device]% nvdebug start -n node001 -t DGX -g HealthCheck
[basecm11->device]% nvdebug status -n node001 --json
[basecm11->device]% nvdebug history -v
```

#### 5.3 Execute the 3-step data-path benchmark sequence (`nvbandwidth` → `ib_write_bw` → `nccl-tests`)

You suspect a slow link between two nodes and need to know which layer to blame. Run the checks in order and stop at the first failure. A later test cannot rescue an earlier broken layer, so running them out of order wastes time.

Run the verification steps in strict order to isolate InfiniBand link state, intra-node PCIe bandwidth, raw RDMA wire speed, and multi-node GPUDirect RDMA collectives. Each step answers one question, and each answer decides whether the next step is worth running.

```bash
# Step 0 (untested here): Verify InfiniBand port state (Active + LinkUp, Rate: 400) and zero error counters
ibstat mlx5_0
ibv_devices
rdma link show
grep -H . /sys/class/infiniband/mlx5_0/ports/1/counters/*

# Step 1 (untested here): Validate intra-node PCIe Gen5 x16 (~50-60 GB/s) and NVLink mesh
nvbandwidth -l
nvbandwidth -t device_to_host_memcpy_ce

# Step 2 (untested here): Validate raw node-to-node RDMA wire speed (~390 Gbps on 400G NDR)
# On node-a (server):
ib_write_bw --report_gbits --duration 30
# On node-b (client):
ib_write_bw <node-a-rdma-ip> --report_gbits --duration 30

# Step 3 (untested here): Validate multi-node GPUDirect RDMA & NVLink collectives with NCCL debug logging
export NCCL_DEBUG=INFO
export NCCL_DEBUG_SUBSYS=INIT,NET,GRAPH
mpirun -np 2 -H node-a:1,node-b:1 \
  -x NCCL_DEBUG -x NCCL_DEBUG_SUBSYS \
  ./build/all_reduce_perf -b 8M -e 1G -f 2 -g 1

# Step 4 (untested here): Verify GPUDirect Storage (GDS) readiness
gdscheck -p
```

### How it fails

In simple words, these are the fabric failures seen most often. Each row gives the symptom a user sees, the evidence that proves the cause, and the fix.

When an intra-node NVLink mesh or scale-out RDMA fabric degrades, use the symptom and diagnostic evidence in the table below to isolate the root cause before replacing hardware. Read each row from left to right. The symptom is what a user sees, the root cause and evidence is what the logs and counters show, and the fix is the action that restores the fabric.

| # | Failure mode | Production symptom | Root cause & diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | `nvidia-fabricmanager` stopped, mismatched, or started after `kubelet` | After a node reboot or driver update, `nvidia-smi` shows 8 healthy GPUs, but `nccl-tests` bus bandwidth drops from `~800 GB/s` to `~90 GB/s` (or jobs fail P2P init). | `systemctl status nvidia-fabricmanager` is inactive/failed, or `nvidia-smi topo -m` shows `SYS`/`NODE` instead of `NV18`. On boot races, `kubelet` (`5.234s`) started before `nvidia-fabricmanager` (`15.234s`). | Lock `nvidia-fabricmanager-<branch>` to the exact driver version (`570.59 == 570.59-1`), enable `nvidia-fabricmanager.service`, and add `After=` + `Wants=nvidia-fabricmanager.service` drop-ins to `containerd` and `kubelet`. |
| 2 | `Xid 74` (NVLink Error) or failed NVSwitch ASIC on HGX baseboard | Multi-GPU training hangs at collective barriers or drops to `312 GB/s` on one pair; `dmesg` logs `NVRM: Xid ...: 74`. | `nvidia-smi nvlink --errorcounters`, `cmsh` `nvsm alerts`, and `dcgmi diag -r 2` show CRC/replay errors or dead NVSwitch ports. | Cordon the node and collect `/cm/shared/nvsm/<node>_*.tar.xz` (`nvsm health`). If a single SXM GPU failed, RMA the SXM FRU; if an on-board NVSwitch ASIC failed, RMA the full HGX baseboard via the OEM. |
| 3 | InfiniBand port stuck at `Physical state: LinkUp` + `State: Initializing` | `rdma link show` and `nccl-tests` fail across the cluster even though optical transceivers show green link LEDs. | `ibstat mlx5_0` shows `Physical state: LinkUp` (fiber and optics are good) but logical `State: Initializing`. The InfiniBand Subnet Manager (`OpenSM` / `UFM`) is down or unreachable. | Start or fail over the InfiniBand Subnet Manager (`UFM` appliance / `opensm`) and verify `State: Active` and `SM lid` in `ibstat`. |
| 4 | GPUDirect RDMA disabled (`~50 Gbps` Host Bounce Buffer on `400G` IB) | `ib_write_bw` hits `~390 Gbps`, yet multi-node `nccl-tests` / PyTorch crawls at `~50 Gbps` (`6.25 GB/s`) with high host CPU memory bus traffic. | `lsmod \| grep nvidia_peermem` is empty, PCIe ACS is enabled (`SrcValid+`), GPU and NIC sit across `SYS` NUMA sockets, or BIOS lacks Above 4G Decoding / Large BAR. | Load and persist `nvidia-peermem`, disable PCIe ACS, enable Above 4G Decoding / Large BAR in BIOS, and verify `GPU Direct RDMA` enabled on `NET/IB` lines in `NCCL_DEBUG=INFO`. |
| 5 | Kubelet `TopologyAffinityError` stranding GPUs under `single-numa-node` | On a `128`-core, `8`-GPU dual-socket node (`64` cores + `4` GPUs per NUMA socket), 4 pods requesting `16` CPUs + `1` GPU start, but the 5th/8th pod hangs in `TopologyAffinityError`. | System/DaemonSet processes consume `2` CPU cores on NUMA 1, leaving `62` free cores. After 3 pods take `48` cores on NUMA 1, only `14` cores remain (`< 16` requested), so `single-numa-node` rejects admission. | Right-size the pod integer CPU request from `16` cores to `12` cores (`4 x 12 = 48 <= 62`) so all `8` pods fit within their local NUMA socket. |
| 6 | Healthy `nvbandwidth`, `ib_write_bw`, and `nccl-tests`, but PyTorch DDP is `40%` slow | All three C++ hardware benchmarks pass at line rate (`56 GB/s` PCIe, `392 Gbps` IB, full `nccl-tests` bus BW), yet distributed PyTorch training runs `40%` below expectation. | Nsight Systems profiling shows the model issuing thousands of tiny `256 KB` `AllReduce` calls dominated by per-message handshake latency rather than bandwidth. | Increase PyTorch `DistributedDataParallel` `bucket_cap_mb` from the `25 MB` default to `50 MB` (or higher, measured with Nsight Systems) to coalesce gradients into bandwidth-efficient transfers. |

The numbered list below covers more failures that show up in this part. Each one is a short symptom, cause and first check.

1. **Nodes look healthy after a reboot, but jobs are slow.** Fabric Manager did not finish before `kubelet` started pods. Check `systemd-analyze critical-chain kubelet.service`, then add the `After=` and `Wants=` drop-ins.
2. **`nvidia-fabricmanager` fails at start.** The Fabric Manager package and the driver are on different versions. Compare the two with `dpkg -l`, then install matching versions and lock them.
3. **`nvidia-smi topo -m` shows `SYS` where you expect `NV18`.** Traffic between two GPUs now crosses the CPU. Check whether Fabric Manager is active. If it is active, check for Xid 74 in the kernel log.
4. **A job hangs at a collective, and one NVLink pair reports errors.** A link or a switch port is failing. Compare the error counters on both ends of the link before you pick a part to replace.
5. **A GPU works alone but a multi-GPU job fails with a peer mapping error.** Fabric Manager is not running, or the NVSwitch state is not `Completed`. Restart Fabric Manager after the version check, then rerun the job.
6. **The InfiniBand link is up, but no traffic moves.** The Subnet Manager is not running. Check that `State` is `Active` in `ibstat`, not `Initializing`.
7. **A pod that asks for a GPU is stuck with `TopologyAffinityError`.** The OS or DaemonSet threads on one NUMA node took cores that the pod needed. Look at the free cores per NUMA node, then right-size the CPU request.
8. **Bandwidth is about half of line rate on a single InfiniBand port.** A lane is degraded, or RoCE lossless settings (PFC and ECN) are not right. Check `mlxlink` and the error counters.
9. **A slow PyTorch job runs at normal network speed in the benchmarks.** The messages are small, and the job pays latency on each one. Check the DDP bucket size before you touch the network.

#### Common mistakes (part 6.3)

- Checking only `nvidia-smi` output. It lists GPUs even when the NVLink fabric is down.
- Setting `Wants=` without `After=` in the systemd drop-in. The order stays wrong.
- Upgrading the driver package and leaving Fabric Manager on the old version, or the reverse.
- Replacing an SXM GPU when the real fault is a failed NVSwitch ASIC on the baseboard.
- Starting a slow multi-node job debug with Python code. Check the hardware layers first.
- Running a full `nvsm` dump on a node in production during peak load without a plan. A full dump takes about 15 minutes.

#### Interview angles (part 6.3)

- "An 8-GPU server looks healthy but NCCL runs at 90 GB/s. What do you check first?" Check that Fabric Manager is active and matches the driver version, then check `nvidia-smi topo -m` for `NV18`.
- "Why can't `Wants=` alone order `kubelet` after Fabric Manager?" `Wants=` declares a dependency. Only `After=` sets the order.
- "What is the difference between an NVLink domain on a PCIe bridge pair and on an HGX board?" The bridge pair needs no Fabric Manager. The HGX board needs a host daemon to program its NVSwitch chips.
- "How do you decide between an SXM GPU RMA and a baseboard RMA?" Use the health tools to find which part failed. An NVSwitch ASIC failure points to the baseboard.

### Hands-on lab

A new engineer on the platform team wants to practice this reasoning before touching a production node. The lab below lets you do that on any Linux machine. It checks the rules from this part one case at a time, so you can see each rule fire before you rely on it in a real incident.

Venue: any Linux machine or Nebius GPU VM with Python 3.10+. This lab runs deterministically using the Python standard library. All live `systemctl`, `nvsm`, `nvdebug`, `nvbandwidth`, `ib_write_bw`, and `all_reduce_perf` commands are in section 5.

Run the lab script `fabric_manager_nvlink_lab.py` from the chapter's code folder to execute all 25 verification checks.

```bash
python3 code/part10/fabric_manager_nvlink_lab.py
```

If the lab prints `25 passed, 0 failed`, every rule in this part held for the cases the lab tests. If a line reads FAIL, read the check name first, because each name points to the rule it tests and the section that explains it.

Expected output (`25 passed, 0 failed`).

```text
=== Chapter 10.10 Lab: Fabric Manager, NVSM, NVLink Domains & Data-Path Triage ===
  [PASS] V4 Ch4 & V7 Ch3: 2-way PCIe NVLink bridge domain has 0 NVSwitches, 600 GB/s per GPU, and does not use Fabric Manager
  [PASS] V7 Ch3 & V1 Ch4: 8-GPU HGX H100 (4 NVSwitches, 7.2 TB/s) and B200 (14.4 TB/s) require host nvidia-fabricmanager
  [PASS] ASP Ch2 & SuperPOD GB300 RA: 72-GPU NVL72 domain uses 18 NVSwitches across 9 switch trays (129.6 TB/s) managed by NVOS + NMX-M
  [PASS] V7 Ch7: ConnectX-6 (200G HDR = 25 GB/s on PCIe Gen4 QSFP56), ConnectX-7 (400G NDR = 50 GB/s on PCIe Gen5 64 GB/s OSFP), ConnectX-8 (800G XDR = 100 GB/s on PCIe Gen6)
  [PASS] BCM 11 p.670 & V1 Ch4: Matching driver 570.59 + fabricmanager 570.59-1 + active service + systemd ordering passes
  [PASS] V10 Ch4 & V16 Ch4: Flags driver (570.59) vs nvidia-fabricmanager (550.90.07-1) version mismatch
  [PASS] V4 Ch1 §5.3 & V13 Ch8: Stopped nvidia-fabricmanager with SYS fallback (~800 GB/s -> ~90 GB/s) is flagged
  [PASS] V1 Ch4 §2.2: Flags missing After=nvidia-fabricmanager.service / Wants= drop-in on containerd/kubelet
  [PASS] VL4 Ch3 §220 & V10 Ch9: Flags Xid 74 (NVLink Error) and recommends nvlink --errorcounters, nvsm alerts, and dcgmi diag -r 2
  [PASS] V7 Ch8 Customer Scenario: Requesting 16 CPUs + 1 GPU on 128-core (64/NUMA) node with 2 OS cores on NUMA 1 leaves 14 free cores and fails with TopologyAffinityError
  [PASS] V7 Ch8 Customer Scenario: Reducing pod CPU request from 16 to 12 cores admits all 8 pods cleanly under single-numa-node
  [PASS] V7 Ch10: Healthy nvbandwidth (56 GB/s), ib_write_bw (392 Gbps), and nccl-tests (NET/IB + GDR) passes
  [PASS] V7 Lab 03 Step 1: Physical state LinkUp + State Initializing isolates to InfiniBand Subnet Manager (OpenSM/UFM)
  [PASS] V7 Lab 03 Step 2: Rising symbol_error / port_rcv_errors isolates to dirty fiber optic connector or cable
  [PASS] V7 Ch10 §1: nvbandwidth dropping from 50-60 GB/s to 28 GB/s isolates to PCIe lane downtraining (x16 -> x8)
  [PASS] V7 Ch10 §2: Healthy nvbandwidth + half-rate ib_write_bw (195 Gbps vs 390 Gbps) isolates to physical RDMA link
  [PASS] V7 Ch10 §3: Healthy ib_write_bw + NCCL_DEBUG=INFO 'NET/Socket' isolates to TCP socket fallback
  [PASS] V7 Ch5 Customer Scenario: Healthy ib_write_bw + disabled GPUDirect RDMA (~50 Gbps / 6.25 GB/s) isolates to Host Bounce Buffer (nvidia-peermem / ACS / Large BAR)
  [PASS] V7 Ch10 Customer Scenario: Healthy nccl-tests + slow PyTorch job with 256 KB messages isolates to DDP bucket_cap_mb (25 MB -> 50 MB)
  [PASS] Rejects empty driver_version in Fabric Manager auditor
  [PASS] Rejects non-positive numa_nodes in Topology Manager simulator
  [PASS] Rejects total_cpus/total_gpus not divisible by numa_nodes
  [PASS] Rejects non-positive nvbandwidth_d2h_gbps
  [PASS] Rejects negative app_allreduce_msg_kb
  [PASS] ConnectX-7 400 Gbps line rate (50.0 GB/s) is <= PCIe Gen5 x16 unidirectional payload (64.0 GB/s)

Summary: 25 passed, 0 failed (total 25)
```

### Exercises

1. An eight-GPU HGX H100 server reboots. In the boot timings in section 1.2, Fabric Manager finishes after `kubelet`. What happens to the first training pod? Write the systemd drop-in that stops this for `containerd.service`. Write the same drop-in for `kubelet.service`.
2. A DGX node logs an NVLink error. Write the `cmsh` device-mode command that lists the active NVSM alerts. Write the device-mode command that shows the driver and Fabric Manager versions.
3. For the same node, write the command that starts a full health dump. Write the `nvdebug` command that collects a bundle for the health-check log group.
4. A dual-socket HGX server has 128 CPU cores and 8 GPUs, split evenly across two NUMA nodes. System daemons reserve 2 cores on NUMA 1. Each pod asks for 16 CPUs and 1 GPU. Using the policy table in section 4.1, how many of these pods does the single-NUMA policy admit?
5. In that same server, how many CPU cores stay stranded on NUMA 1? How many GPUs stay unused there? Why does a request of 12 CPUs per pod admit all 8 pods?
6. Use the step table in section 4.2 for these tickets. In the first ticket, `nvbandwidth` reports half the normal PCIe Gen5 bandwidth. What is its root cause? What is its fix? In the second ticket, `ibstat` shows the physical link up but the logical state as initializing. What is its root cause? What is its fix?
7. In the third ticket, `ib_write_bw` runs at full line rate. However, `nccl-tests` shows InfiniBand transport without GPUDirect RDMA at 50 Gbps. What is the root cause for this ticket? What is the fix? In the fourth ticket, all three benchmarks pass. A PyTorch DistributedDataParallel (DDP) model with tiny layers still runs 40% slow. What is the root cause there? What is the fix?
8. Use the SmartNIC table in section 3.3 to convert a 400 Gbps ConnectX-7 port into gigabytes per second. Convert the 800 Gbps ConnectX-8 port the same way. Compare each result with the one-way bandwidth of its matching PCIe x16 slot.
9. Why does pairing each H100 with two 200 Gbps ConnectX-6 cards fail to match one ConnectX-7 card? Think about the path from the GPU to each card.
10. Use the scale-out sizing table in section 3.4 for this case. The cluster has 128 DGX H100 servers and uses 64-port Quantum-2 NDR switches. How many servers fit in one rail-optimized Leaf Group?
11. For the same cluster, how many Leaf Groups does a 1:1 non-blocking fabric need? How many Leaf switches does it need? How many Spine switches does it need?

### Checkpoint questions (20)

<details>
<summary>**1. Why does an 8-GPU HGX baseboard require `nvidia-fabricmanager.service` to use NVLink, whereas a 2-GPU PCIe NVLink bridge pair does not?**</summary>

A two-GPU PCIe bridge wires two GPUs directly together point-to-point and is initialized by the GPU kernel driver. An eight-GPU HGX baseboard routes all 18 NVLink lanes from each GPU into four on-board NVSwitch crossbar ASICs. Those switch ASICs require Fabric Manager to discover switches, train ports, and program unicast and NVLS SHARP routing tables before any GPU-to-GPU transfer can cross the switch fabric.
</details>

<details>
<summary>**2. Contrast the NVLink domain size, NVSwitch ASIC count, aggregate bandwidth, and fabric control plane across an 8-GPU `HGX H100`, an 8-GPU `HGX B200`, and a 72-GPU `GB200`/`GB300 NVL72` rack.**</summary>

| Platform | GPUs & NVSwitches | Per-GPU & aggregate BW | Control plane |
|---|---|---|---|
| 8-GPU HGX H100 / H200 | `8` GPUs, `4` on-board NVSwitches | `900 GB/s` per GPU, `7.2 TB/s` aggregate | Host `nvidia-fabricmanager.service`. |
| 8-GPU HGX B200 | `8` GPUs, `4` on-board NVSwitches | `1,800 GB/s` per GPU, `14.4 TB/s` aggregate | Host `nvidia-fabricmanager.service`. |
| 72-GPU GB200 / GB300 NVL72 rack | `72` GPUs (`18` trays), `18` NVSwitches (`9` switch trays) | `1,800 GB/s` per GPU, `129.6 TB/s` (`~130 TB/s`) aggregate | NVOS on switch trays and NMX-M. |
</details>

<details>
<summary>**3. What happens to `nvidia-smi topo -m` and `nccl-tests` on an 8-GPU HGX node if `nvidia-fabricmanager.service` fails to start after a reboot?**</summary>

`nvidia-smi` still shows all eight GPUs healthy, but the NVSwitch fabric remains uninitialized. The topology matrix reports host PCIe or NUMA paths instead of NVLink 18, and NCCL silently falls back to PCIe, dropping collective bus bandwidth from roughly 800 GB/s down to 90 GB/s.
</details>

<details>
<summary>**4. Why must `systemctl edit containerd.service` and `kubelet.service` include both `After=nvidia-fabricmanager.service` and `Wants=nvidia-fabricmanager.service`?**</summary>

In systemd, `Wants=` or `Requires=` declares a dependency but does not enforce startup ordering. Because Fabric Manager can take many seconds to initialize NVSwitches (15 seconds in the reference example) while `containerd` and `kubelet` start faster, omitting `After=nvidia-fabricmanager.service` allows `kubelet` to schedule GPU pods before the NVLink mesh is ready.
</details>

<details>
<summary>**5. What does `Xid 74` mean in `dmesg`, and why does distinguishing a GPU fault from an NVSwitch fault change the RMA procedure on an HGX server?**</summary>

Xid 74 is an NVLink error on the high-speed fabric. On an HGX baseboard, each SXM GPU is an individually bolted Field-Replaceable Unit, whereas the four NVSwitch ASICs are soldered directly onto the HGX PCB. If NVLink error counters, NVSM alerts, and DCGM diagnostics show a failed NVSwitch ASIC, replacing the SXM GPU will not fix the node. The entire HGX baseboard must be replaced via the OEM.
</details>

<details>
<summary>**6. Contrast Out-of-Band (`BMC` / `Redfish`) management against In-Band (`NVSM`, `nvsm`) management on a DGX system, and explain why you should never flash VBIOS across 100 nodes over an in-band SSH loop.**</summary>

- In-band management runs inside the host Linux OS over standard network interfaces. If the kernel panics or the network blips during an SSH firmware flash, the session severs mid-write and can brick the hardware.
- Out-of-band management runs on an independent, always-on ASPEED microcontroller wired to an isolated 1 GbE OOB management network. It completes firmware flashes and power resets safely even if the host OS crashes.
</details>

<details>
<summary>**7. Name the six subcommands of the `nvsm` wrapper in BCM `cmsh` (`device` mode), state where `nvsm health` stores its archive, and state how long a standard dump takes.**</summary>

The six subcommands are `alerts`, `health`, `info`, `status`, `stop`, and `versions`. By default, `nvsm health` writes a compressed archive under `/cm/shared/nvsm/` and takes about 15 minutes, whereas the quick flag finishes faster using more CPU and RAM.
</details>

<details>
<summary>**8. What five platform types (`-t`) and five log collector groups (`-g`) does the BCM `nvdebug` tool support, and where does it store collected archives?**</summary>

- The five platform types are `DGX`, `arm64`, `x86_64`, `NVSwitch`, and `HGX-HMC`.
- The five log collector groups are `HealthCheck`, `Host`, `IPMI`, `Redfish`, and `SSH`.
- It runs via a transient systemd service and stores archives under `/cm/shared/nvdebug/`.
</details>

<details>
<summary>**9. Why is `iperf3` useless for validating a 400G InfiniBand or RoCEv2 AI network, and what tool should you run instead?**</summary>

`iperf3` sends traffic through the Linux kernel TCP/IP stack, which saturates host CPU cores with context switches, buffer copies, and software interrupts well below 400 Gbps. Always use RDMA-native `perftest` (`ib_write_bw` and `ib_write_lat`), which bypasses the kernel and tests raw RDMA Verbs at roughly 390 Gbps on 400G NDR.
</details>

<details>
<summary>**10. In `ibstat mlx5_0`, what does it mean when `Physical state: LinkUp` is paired with `State: Initializing` instead of `State: Active`?**</summary>

`Physical state: LinkUp` proves the fiber optic cable and transceivers have electrical and optical link lock. `State: Initializing` means the InfiniBand Subnet Manager has not yet assigned an LID and activated the logical port, pointing to a Subnet Manager outage rather than a bad cable.
</details>

<details>
<summary>**11. What is the "Host Bounce Buffer," and what four platform conditions are required for `GPUDirect RDMA` to eliminate it?**</summary>

Without GPUDirect RDMA, incoming RDMA packets land in host CPU system RAM and must be copied a second time over PCIe into GPU HBM. Eliminating the Host Bounce Buffer requires four conditions:
1. `nvidia-peermem.ko` loaded in the host kernel.
2. Above 4G Decoding and Large BAR enabled in the server BIOS so the GPU exposes HBM via BAR1.
3. PCIe Access Control Services disabled on the PCIe switches.
4. The GPU and RDMA NIC connected to the same local PCIe Switch rather than across split NUMA sockets.
</details>

<details>
<summary>**12. How does `GPUDirect Storage` (`GDS`) differ from `GPUDirect RDMA`, and why did a customer see only `10 GB/s` from a `200 GB/s` WEKA array?**</summary>

GPUDirect RDMA moves data directly between local GPU HBM and remote GPU HBM over the network. GPUDirect Storage uses `libcufile` and `nvidia-fs.ko` to DMA data directly between local NVMe or remote NVMe-oF storage and GPU HBM. The customer saw only 10 GB/s because standard Python file reads invoke the Linux POSIX VFS and stage frames through the host CPU Page Cache. Switching to NVIDIA DALI with GDS unlocks the direct DMA path.
</details>

<details>
<summary>**13. Compare `ConnectX-6`, `ConnectX-7`, and `ConnectX-8` in terms of port speed, byte throughput, PCIe generation, and optical transceiver form factor.**</summary>

| Adapter | Port speed & byte rate | PCIe interface & ceiling | Optics & GPU era |
|---|---|---|---|
| ConnectX-6 | `200 Gbps` (`25 GB/s`) | `PCIe Gen4 x16` (`32 GB/s`) | `QSFP56` (Ampere A100). |
| ConnectX-7 | `400 Gbps` (`50 GB/s`) | `PCIe Gen5 x16` (`64 GB/s`) | `OSFP` with heatsink (Hopper H100/H200). |
| ConnectX-8 | `800 Gbps` (`100 GB/s`) | `PCIe Gen6 x16` (`128 GB/s`) | `OSFP` / `CPO` (Blackwell B200/GB300). |
</details>

<details>
<summary>**14. Compare the four Kubernetes Topology Manager policies (`none`, `best-effort`, `restricted`, `single-numa-node`) and state the pod QoS prerequisites for Topology Manager to act.**</summary>

Topology Manager requires pods in the Guaranteed QoS class with integer CPU requests.
- `none` is the default and ignores NUMA locality.
- `best-effort` tries to align resources, but admits split-NUMA pods if alignment fails.
- `restricted` rejects pods if resources cannot fit in the minimum theoretical number of NUMA nodes.
- `single-numa-node` admits the pod only if all requested CPUs, memory, GPUs, and topology-aware NICs reside on a single NUMA node.
</details>

<details>
<summary>**15. Why did the 5th/8th Triton pod requesting `16` CPUs and `1` GPU fail with `TopologyAffinityError` on a 128-core, 8-GPU dual-socket server, and how did reducing the request to `12` CPUs fix it?**</summary>

Each NUMA node has 64 CPU cores and 4 GPUs, and four pods filled NUMA 0. On NUMA 1, OS and DaemonSet processes used 2 cores, leaving 62 free cores. After three pods took 48 cores on NUMA 1, only 14 free cores remained for the last GPU, triggering a topology affinity error. Lowering the pod request to 12 cores allowed all eight pods to schedule within single-NUMA boundaries.
</details>

<details>
<summary>**16. Contrast `AllReduce` vs `AllGather` and `Ring` vs `Tree` topologies in `NCCL`.**</summary>

- AllGather gathers shards from all ranks so every GPU receives a copy of the concatenated tensor, whereas AllReduce mathematically reduces the tensors and distributes the final result to every GPU.
- Ring passes chunks around a single logical loop with linear hop count, whereas Tree aggregates hierarchically with logarithmic hop depth for large clusters.
</details>

<details>
<summary>**17. What does `NCCL_DEBUG=INFO` print when `NCCL` successfully uses InfiniBand RDMA versus when it falls back to host TCP sockets, and what does `NCCL_TOPO_FILE` do?**</summary>

- `NET/IB` with GPUDirect RDMA enabled confirms NCCL is using InfiniBand or RoCE RDMA directly to GPU HBM.
- `NET/Socket` indicates NCCL failed to initialize RDMA and fell back to Linux kernel TCP/IP sockets.
- `NCCL_TOPO_FILE` supplies an explicit XML hardware topology description so NCCL constructs optimal rings and trees on complex multi-rail OEM servers.
</details>

<details>
<summary>**18. Walk through the 3-step benchmark hierarchy (`nvbandwidth` → `ib_write_bw` → `nccl-tests`) and state what each step proves.**</summary>

1. `nvbandwidth` proves intra-node PCIe Gen5 x16 and NVLink health inside a single server.
2. `ib_write_bw` proves physical cables, optical transceivers, and switch ports deliver line-rate host RDMA with zero rising error counters.
3. `nccl-tests` proves GPUDirect RDMA, NUMA GPU-to-NIC affinity, and NCCL ring and tree construction work end-to-end across GPU HBM buffers.
</details>

<details>
<summary>**19. If `nvbandwidth`, `ib_write_bw`, and `nccl-tests` all pass at full line rate, why can a distributed PyTorch training job still run 40% slower than expected on the network, and what parameter fixes it?**</summary>

`nccl-tests` benchmarks large multi-megabyte or gigabyte buffers, whereas a neural network with many small layers can trigger thousands of tiny 256 KB latency-bound AllReduce calls during backpropagation. Increasing PyTorch DistributedDataParallel `bucket_cap_mb` from the 25 MB default to 50 MB coalesces small gradients into large, bandwidth-efficient buckets before calling NCCL.
</details>

<details>
<summary>**20. Why must a dedicated AI training cluster reject both `2:1` spine oversubscription and sharing compute InfiniBand switches with parallel file system storage traffic?**</summary>

- Unlike random web traffic, all GPUs in a synchronous training job hit AllReduce at the exact same microsecond at 400 Gbps per port, immediately saturating a 2:1 oversubscribed leaf-to-spine uplink.
- Bulk storage bursts such as 100 GB checkpoint writes fill switch buffers and introduce head-of-line queueing jitter to small AllReduce packets. Because collectives are synchronous, jitter on a single GPU stalls the entire cluster.
</details>

## 6.4 GPU health: DCGM, ECC, row remapping and Xid

### Basics before you start

In simple words, GPU health means knowing whether a card is fine, getting worse, or already broken. A card can look fine in a dashboard and still be failing. This part shows how to read the signals that tell the difference.

A GPU writes its own error reports into the Linux kernel log. The kernel log is a running record of what the operating system and drivers report. The main tools for reading it are `dmesg` and `journalctl -k`.

Some terms come up often in this part.

- Xid. NVIDIA's name for a numbered error report that the driver writes to the kernel log. An Xid line looks like `NVRM: Xid (PCI:...): 79, ...`.
- ECC (error-correcting code). Extra check bits stored with each memory word. ECC can spot a changed bit and often fix it.
- SBE (single-bit error). One flipped bit. ECC corrects it, so the job keeps running.
- DBE (double-bit error). Two flipped bits in one word. ECC can detect this but cannot fix it, so the data is not trusted.
- Row remapping. The GPU swaps a bad memory row for a spare row inside the same memory bank.
- Page retirement. The older method that removes a bad memory page from the pool the driver hands out.
- DCGM (NVIDIA Data Center GPU Manager). A daemon and set of tools that read GPU health and run diagnostics.
- dcgmi. The command-line tool that talks to DCGM.
- dcgm-exporter. A process that turns DCGM readings into metrics for Prometheus. Prometheus is the database that stores metric history.
- MIG (Multi-Instance GPU). A mode that splits one GPU into several isolated parts.
- MPS (Multi-Process Service). A mode that lets several processes share one GPU context.
- Cordon and drain. In Kubernetes, cordon blocks new pods from landing on a node. Drain moves the running pods off it.
- SLI and SLO. A service level indicator is a measurement that users feel. A service level objective is the target for that measurement.
- Error budget. The downtime an SLO allows in a month. Teams spend it as incidents happen.

A tiny example: a GPU logs one SBE per week. That is normal. Its weekly count jumps from 3 to 8 over a month, and the card runs hot. The trend and the temperature tell you more than the single count does.

### 1. NVIDIA Data Center GPU Manager (DCGM 4): architecture, watches, fields, and diagnostics

#### 1.1 Standalone vs. embedded architecture and shared watches

Picture a platform engineer who wrote a shell loop around `nvidia-smi` to watch for faults. It works on one box. Across a fleet, the loop starts a new process for every GPU on every tick, the CPU cost adds up, and a fault that lasts a fraction of a second slips between two polls. Polling `nvidia-smi` in a shell loop spawns new processes every second, burns CPU cycles and misses sub-second hardware faults. Cluster operators need a low-overhead daemon that streams telemetry from GPUs, MIG slices, NVSwitches, NVLinks, Grace CPUs and ConnectX NICs into Prometheus and Kubernetes health controllers. Grace is NVIDIA's CPU line. A health controller is the component that acts on what it reads. NVIDIA Data Center GPU Manager, called DCGM here, provides this sensor and health layer directly on top of the NVML kernel interface. NVML is the management library that talks to the driver.

```mermaid
flowchart LR
    subgraph HW["Hardware & Kernel Driver"]
      G1["Physical GPUs, MIG Slices,\nNVSwitches, Grace CPUs, ConnectX"]
      NV["NVIDIA Kernel Driver & NVML"]
      G1 --> NV
    end
    subgraph DCGM["DCGM Host Engine (Pick Standalone OR Embedded)"]
      HE["nv-hostengine (Standalone :5555)\nOR libdcgm (Embedded in Exporter)\nShared Watch Stream Multiplexer"]
    end
    subgraph Clients["Observability & Health Clients"]
      CLI["dcgmi CLI\n(discovery, dmon, diag -r 1..4, nvlink)"]
      EXP["dcgm-exporter (:9400/metrics)\nDefault interval: 30,000 ms (30 s)\nXid window: 300,000 ms (5 min)"]
      PROM["Prometheus & Alertmanager"]
      EXP --> PROM
    end
    NV --> HE
    HE --> CLI
    HE --> EXP
```

Before deploying DCGM across a fleet, engineers must account for three architectural rules so they do not duplicate driver polling or miss detached GPUs. A host engine is the DCGM process that does the actual polling, and it is the one thing you should not run twice on the same GPUs. Duplicate engines both hit the driver, and each one adds its own load to the node.

First, choose between embedded and standalone host engine modes carefully. By default, `dcgm-exporter` runs an embedded `libdcgm` host engine inside its own process and serves metrics on port 9400 without needing a separate daemon. In contrast, the standalone `nvidia-dcgm.service` runs `/usr/bin/nv-hostengine` on TCP port 5555 to serve `dcgmi` CLI commands. If both services run on the same node, point the exporter at `localhost:5555` with `--remote-hostengine-info`. That flag lets them share one collection stream instead of polling the driver twice.

Second, understand how fields and watches multiplex across clients. Picture two dashboards that both want GPU power, one refreshing every second and one every five. They do not need two readings from the driver. A field is a typed numeric identifier, and a watch tells the host engine how often to sample that field. The host engine maintains exactly one collection stream per GPU-field pair and samples at the fastest cadence requested by any subscribed client. Every metric sample carries the timestamp of when DCGM read the driver rather than when Prometheus scraped `/metrics`. In addition, Xid counts are aggregated over a rolling 5-minute window so brief spikes between scrapes are never lost.

Third, guard against the silent blind spot when a GPU detaches at runtime. Silence looks like health, and that is the danger. A card that has fallen off the bus sends no alerts, so a dashboard with no red on it can hide a missing GPU. The source reports that starting in DCGM 4.5 with driver 590, the daemon starts even if no GPU is present and handles runtime GPU binding and unbinding. When a GPU falls off the bus, DCGM removes it from active groups and stops reporting health incidents for that device. You must pair DCGM health alerts with a total GPU count check, or inspect `dcgmi discovery --list --all`, so a vanished GPU does not look healthy by staying quiet.

| DCGM Architectural Component / Setting | Default Value / Port | Operational Purpose and Configuration Rule |
|---|---|---|
| Standalone Host Engine (`nvidia-dcgm.service`) | TCP port `5555` | Runs `/usr/bin/nv-hostengine -n --service-account nvidia-dcgm` for `dcgmi` and remote clients; requires `>= 16 GB` host RAM. |
| Prometheus Exporter (`dcgm-exporter`) | HTTP port `9400` (`/metrics`) | Links `libdcgm` in embedded mode by default; pass `--remote-hostengine-info localhost:5555` to share a standalone daemon. |
| Watch Multiplexing Rule | Fastest requested cadence (`1 s` wins over `5 s`) | If Client A watches GPU 0 power at `5 s` and Client B watches at `1 s`, DCGM polls at `1 s` and serves both from one ring buffer. A ring buffer is a fixed-size store that overwrites the oldest entries first. |
| Exporter Collection Interval (`-c` / `--collect-interval`) | `30,000 ms` (`30 s`), often tuned to `10,000 ms` (`10 s`) | Sets how frequently `dcgm-exporter` reads cached watch values via `DCGM_EXPORTER_INTERVAL`. |
| Xid Aggregation Window (`--xid-count-window-size`) | `300,000 ms` (`5 min`) | Aggregates Xid and clock-throttle events over a 5-minute rolling window so 30-second scrapes never miss transient faults. |
| Runtime GPU Detach Behavior (DCGM `4.5+`, driver `590+`) | Marks detached GPU with `Status: <state>` and `(last known)` | Detached GPUs stop emitting health incidents; alert on `count(DCGM_FI_DEV_GPU_UTIL) < expected_gpus` and check `dcgmi discovery --list --all`. |

> Note: dcgm-exporter 4.9.0 renamed many default metrics and changed some units. For example `DCGM_FI_DEV_GPU_UTIL` (percent) became `DCGM_FI_DEV_GPU_UTIL_RATIO` (0 to 1), and `DCGM_FI_DEV_FB_USED` (MiB) became `DCGM_FI_DEV_FB_USED_BYTES`. The metric names in this part are the 4.8.x names. On a 4.9.0 exporter, use the full rename table from the metrics operations topic, and change thresholds together with the unit.

#### 1.2 Core DCGM fields, canonical field renames, and production alert thresholds

Raw GPU metrics are easy to misread if operators do not know which fields require special container capabilities or which names changed in DCGM 4. Think of a field as a labelled number the daemon can read. Some fields need more permission than others. Profiling counters such as Tensor Core activity require elevated permissions, while several legacy metric names have been renamed to include explicit physical units. A unit in the name saves a lot of confusion. A value that was a percentage in one release and a fraction in the next can silently break an alert that was written against the old meaning. Meanwhile, `dcgm-exporter` continues to map legacy Prometheus metric names in `/etc/dcgm-exporter/default-counters.csv` to the canonical DCGM 4 fields behind the scenes. That mapping file is the first place to look when a metric name on your dashboard does not match the field you expected.

The table below lists the core execution, clock, power, memory, reliability and interconnect fields alongside their canonical DCGM 4 names and production alert thresholds. A threshold is a starting point for your own alert rules, not a universal limit, so tune it against a week of your own telemetry.

| Category | Legacy / Exporter Field Name (ID) | Canonical DCGM 4 Field Name | Typical Range | Production Alert Threshold |
|---|---|---|---|---|
| Execution | `DCGM_FI_DEV_GPU_UTIL` (`203`) | `DCGM_FI_DEV_GPU_UTIL_RATIO` | `0–100%` (or `0.0–1.0`) | `< 10%` for `10+ min` when jobs are scheduled; straggler alert if `max(util) - min(util) > 30%` on a node (e.g., `85%` at `1,410 MHz` vs `48%` at `900 MHz` = `37%` gap). |
| Execution | `DCGM_FI_PROF_SM_OCCUPANCY` | `DCGM_FI_PROF_SM_OCCUPANCY` | `0–100%` | `< 20%` indicates SMs are under-populated; requires `--cap-add SYS_ADMIN` in container. |
| Execution | `DCGM_FI_PROF_PIPE_TENSOR_ACTIVE` | `DCGM_FI_PROF_PIPE_TENSOR_ACTIVE` | `0.0–1.0` ratio | Ratio of cycles Tensor Cores are active; `0` indicates fallback to scalar FP32. |
| Clocks / Power | `DCGM_FI_DEV_SM_CLOCK` (`100`) / `MEM_CLOCK` (`101`) | `DCGM_FI_DEV_SM_CLOCK_HERTZ` / `MEM_CLOCK_HERTZ` | MHz / Hz | Drop below nominal boost, such as `1,980 -> 1,833 MHz` on H100 or `1,410 -> 1,200 MHz` (`70%` throughput) on A100. |
| Clocks / Power | `DCGM_FI_DEV_CLOCK_THROTTLE_REASONS` | `DCGM_FI_DEV_CLOCK_THROTTLE_REASONS` | Bitmask (`0` = None) | Any non-zero thermal (`HW Thermal Slowdown`) or power (`HW Power Brake`) bit under load. |
| Clocks / Power | `DCGM_FI_DEV_POWER_USAGE` | `DCGM_FI_DEV_POWER_USAGE` | `0–TDP` Watts (`700W` H100, `300W` A100 PCIe) | `> 90%` of enforced power limit, or `< 50W` under load during readiness checks. |
| Clocks / Power | `DCGM_FI_DEV_THERMAL_VIOLATION` / `POWER_VIOLATION` | `DCGM_FI_DEV_GPU_THERMAL_THROTTLE_SECONDS_TOTAL` / `..._POWER_THROTTLE_SECONDS_TOTAL` | Cumulative seconds | `increase(...[1h]) > 0` proves the GPU lost performance to thermal or power throttling. |
| Memory | `DCGM_FI_DEV_FB_FREE` / `FB_USED` / `FB_TOTAL` | `DCGM_FI_DEV_FB_FREE_BYTES` / `FB_USED_BYTES` / `FB_TOTAL_BYTES` | MiB / Bytes (`81,920 MiB` A100-80GB) | `FB_FREE < 2 GB` or `FB_USED > 95%` sustained (e.g., `28.4 GB` allocated vs `39.8 GB` reserved = `11.4 GB` fragmentation). FB means frame buffer, the GPU's memory. |
| Memory | `DCGM_FI_PROF_DRAM_ACTIVE` | `DCGM_FI_PROF_DRAM_ACTIVE` | `0–100%` | `> 95%` means HBM bandwidth is saturated; `< 20%` during memory-heavy stages indicates starvation. |
| Reliability | `DCGM_FI_DEV_GPU_TEMP` | `DCGM_FI_DEV_GPU_TEMP` | `30–90°C` | `> 80–82°C` for `5 min`, approaching the `~85°C` slowdown threshold and `87–95°C` shutdown limit. |
| Reliability | `DCGM_FI_DEV_ECC_SBE_VOL_TOTAL` / `AGG_TOTAL` | `DCGM_FI_DEV_ECC_SBE_VOL_TOTAL` / `AGG_TOTAL` | `0–infinity` count | `increase(...[1h]) > 100` (`245/hr` example) or `> 2x` week-over-week growth. |
| Reliability | `DCGM_FI_DEV_ECC_DBE_VOL_TOTAL` / `AGG_TOTAL` | `DCGM_FI_DEV_ECC_DBE_VOL_TOTAL` / `AGG_TOTAL` | `0` | `> 0` (`for: 0m` immediate page and drain due to uncorrectable data corruption risk). |
| Reliability | `DCGM_FI_DEV_ROW_REMAP_FAILURE` | `DCGM_FI_DEV_ROW_REMAP_FAILURE` | `0` or `1` | `== 1` (`for: 0m` immediate page and drain because the Xid 64 self-healing row remapper failed). |
| Reliability | `DCGM_FI_DEV_XID_ERRORS` | `DCGM_FI_DEV_XID_ERRORS` | Last Xid code (`0` = none) | Immediate page and drain on Tier 3 (`48, 61, 62, 64, 79, 95`); rate-track Tier 1 (`45, 63, 92`). |
| Interconnect | `DCGM_FI_PROF_NVLINK_TX_BYTES` / `RX_BYTES` & `..._CRC_FLIT_ERROR_COUNT_TOTAL` | Same | Bytes / Error count | `increase(DCGM_FI_DEV_NVLINK_CRC_FLIT_ERROR_COUNT_TOTAL[6h]) > 1000` (`for: 30m`). |

How do you use a table like this in practice? Start with the reliability rows, because they decide whether a node stays in service. A double-bit count above zero is an immediate page, while a temperature that sits above the warning band for a short time is a ticket for the next working day. The `for:` clause in a rule says how long the condition must hold before the alert fires. It filters out the brief spikes that would otherwise wake someone up for nothing. Clock and power rows are best read together. A clock that drops while the throttle bitmask shows a thermal or power bit set tells one coherent story, and a clock drop with no throttle reason points somewhere else. The interconnect row is the easiest to overlook, yet a rising CRC error count on one link is often the first sign of a cable or transceiver going bad before any job fails. CRC (cyclic redundancy check) errors mean received data did not match its checksum.

#### 1.3 Active hardware validation: `dcgmi diag` levels 1 through 4

Imagine a node comes back from a repair and looks perfect in the dashboard. Every GPU reports a normal temperature and no errors. Then the next multi-node job lands on it and fails within minutes. Passive telemetry only observes the memory cells and execution units that a running workload happens to touch. If a repaired node returns to the cluster without active stress testing, a latent HBM or PCIe defect will crash the next multi-node training job scheduled onto it. Latent means the defect is there but has not yet shown up, because no load has reached the bad cells. Platform teams prevent this by gating node admission behind Known-Good Validation using `dcgmi diag --run <level>`. Known-Good Validation means a node must pass a named test before it is allowed to take real work.

DCGM provides four diagnostic run levels tailored to different points in the node lifecycle. Pick the level by asking how much time you can spare and how much stress you need. Level 1 runs in a few seconds and checks basic driver and NVML readiness without disturbing workloads. Level 3 runs for roughly 15 minutes and stresses HBM memory, Tensor Cores, PCIe bandwidth, power delivery and cooling. It serves as the mandatory gate after any driver upgrade, hardware RMA or Tier 3 Xid recovery. Level 4 is the long burn-in for brand-new hardware, and Level 2 sits between the quick check and the full stress run.

| Diagnostic Level | CLI Command | Typical Duration | Validation Scope and Operational Gate |
|---|---|---|---|
| Level 1 (`short` / `quick`) | `dcgmi diag -r 1` | Seconds | Non-invasive software and deployment check verifying driver load, NVML reachability, and device nodes; safe for daily readiness probes. |
| Level 2 (`medium`) | `dcgmi diag -r 2` | `~2 minutes` | Deployment checks plus basic hardware and memory integration validation. |
| Level 3 (`long`) | `dcgmi diag -r 3` | `~15 minutes` | Full invasive hardware and stress test across HBM, Tensor Cores, PCIe, power, and thermals, paired with `/opt/nccl-tests/build/all_reduce_perf -b 1G -e 8G -f 2 -g 1`. If `Hardware (Memory)` reports `Fail` (`Stress: Skipped`), RMA the GPU immediately. |
| Level 4 (`xlong`) | `dcgmi diag -r 4` | Extended burn-in | Extended thermal and silicon stress burn-in for commissioning brand-new clusters. |

Choose the level by the moment you are in. After a routine reboot, the level 1 check is enough to confirm the driver and devices came back. After a driver upgrade or a hardware swap, the level 3 run is the one that matters, because it pushes the memory and the power path hard enough to expose a weak part. The level 3 run also needs the node to be empty, so schedule it inside a maintenance window and drain the node first. Level 4 is for the first time a cluster is built, when you want to find bad silicon before any customer workload lands on it. Keep the results of every run. A passing record from the day a node was accepted is what lets you explain a failure months later.

### 2. ECC memory, thermal correlation, page retirement, and hardware row remapping

#### 2.1 Single-bit vs. double-bit ECC counters across volatile and aggregate scopes

Picture a loss curve that drifts for a few days, with no crash and no error in the job log. Nothing in the code changed. One weight somewhere took a bit flip in memory and the job carried the wrong value forward. High-bandwidth memory operates at extreme densities where cosmic rays, thermal noise or aging silicon capacitors can flip stored bits. Without hardware protection, a single flipped bit in model weights or optimizer state silently corrupts a training run for days. Enterprise NVIDIA GPUs protect HBM device memory, register files and L1 and L2 caches with Error-Correcting Code checksums that detect and classify every bit flip. A register file is the small, fast storage inside each processor core. ECC stores a few extra check bits next to each word of data, so the hardware can tell whether a word has changed.

Hardware divides memory errors into two severities and tracks them across two time horizons. The two severities are the single-bit and double-bit cases. The two horizons are the current session and the GPU's whole life. A Single-Bit Error occurs when one bit flips in an ECC word. The memory controller reconstructs the original bit on the fly with zero data loss and zero interruption to running CUDA kernels. CUDA is NVIDIA's programming platform, and a kernel is a function that runs on the GPU. A Double-Bit Error occurs when two bits flip in the same word. The checksum detects the corruption but cannot reconstruct the original value, raising Xid 48, Xid 94, or Xid 95 and halting the affected context. The job now has a word it cannot trust, so the GPU stops the work that touched it.

When you inspect counters with `nvidia-smi -i 0 -q -d ECC`, you see both Volatile and Aggregate totals. Volatile counters record errors since the last GPU reset or node reboot, so they start from zero after each reset. Aggregate counters persist across reboots inside the GPU's non-volatile infoROM, which is a small memory on the board that keeps its contents without power. Read Volatile for what happened in this session and Aggregate for what has happened to this die over its life.

| ECC Counter Scope & Type | Meaning | Diagnostic Example | Operational Interpretation |
|---|---|---|---|
| Volatile Single-Bit Error (SBE) | Correctable 1-bit flips since last GPU reset or reboot | `Device Memory: 42` + `Register File: 0` + `L1 Cache: 0` + `L2 Cache: 3` = `45` Volatile SBE | Safe on its own; reset to zero by `--gpu-reset` or reboot. |
| Volatile Double-Bit Error (DBE) | Uncorrectable 2-bit flips since last reset or reboot | `0` Volatile DBE | Any value `> 0` triggers an immediate Tier 3 page and node drain. |
| Aggregate Single-Bit Error (SBE) | Lifetime persistent 1-bit flips stored in non-volatile infoROM | `891` Aggregate SBE (climbing `612 -> 658 -> 719 -> 891` over 4 weeks) | Non-zero lifetime count is normal physics; track weekly rate delta rather than raw total. |
| Aggregate Double-Bit Error (DBE) | Lifetime persistent 2-bit flips stored in non-volatile infoROM | `0` Aggregate DBE (`3` Aggregate DBE retirement case) | Persistent history of uncorrectable faults on this physical die. |

Reading the table as a set of questions helps. For each counter, ask whether the number is a total since the reset, a total for the card's life, or a rate. Volatile counters answer the first question, and they are the ones to watch during a live incident. Aggregate counters answer the second, and they decide whether a card has a history that justifies moving it out of a high-value pool. The rate question is answered by the difference between two readings taken a week apart, which is why the weekly delta gets so much attention in the next section. A single reading of an Aggregate count tells you very little on its own.

#### 2.2 Distinguishing thermally driven SBE spikes from progressive silicon degradation

Imagine a ticket on your queue that says a GPU's error counter went up again. The reflex is to order a replacement. Replacing an expensive HBM GPU every time its Single-Bit Error counter ticks upward wastes hardware budgets and engineering time. Before you spend that money, ask what else changed in the same weeks. High operating temperatures physically increase DRAM capacitor charge leakage, causing healthy silicon to flip bits faster when a fan or heatsink degrades. Leakage here means charge slowly escaping from a memory cell, so a cell that was fine at a lower temperature starts to fail. Before ordering an RMA for a rising SBE rate, operators must correlate the error velocity against GPU temperature over a 30-day window. Velocity here means the rate of change, not the total.

First, compute the weekly SBE delta from `DCGM_FI_DEV_ECC_SBE_AGG_TOTAL` rather than looking at the lifetime total. A lifetime total only grows, so it cannot tell you whether the problem is getting worse this week. Second, compute the Pearson correlation coefficient between GPU temperature and aggregate SBE count over the past 30 days. Pearson correlation is a number between minus one and one that says how closely two series move together. If the correlation is 0.7 or higher, heat is driving the bit flips, and fixing the cooling path resolves the errors without replacing the GPU. If the SBE rate accelerates while temperatures and voltages remain flat, the HBM silicon itself is degrading and requires a preventive RMA before it escalates into a fatal Double-Bit Error. The decision is the correlation, read alongside the temperature trace.

| Diagnostic Scenario | SBE Rate Trajectory | 30-Day Thermal Telemetry & Correlation (`r`) | Root Cause Diagnosis | Mandatory Remediation Path |
|---|---|---|---|---|
| Remediation Path B: Thermally Driven SBE Climb | Weekly SBE delta rises `3 -> 4 -> 5 -> 8` SBEs/week (`+167%` / `~2.7x` over 4 weeks; cumulative `612 -> 658 -> 719 -> 891`). | `avg_over_time` = `71.2°C`, `max_over_time` = `84.6°C` (near `85°C` slowdown limit), Pearson `r = 0.81` (`>= 0.7` threshold). | High thermal energy is increasing HBM charge leakage on healthy silicon. | Do not RMA; fix airflow or cap power (`nvidia-smi -pl 250 -i 0`), which drops `SBE_delta` back to `1–2` per day. |
| Remediation Path C: Progressive Silicon Degradation | SBE rate accelerates (`+170%/month`, `50` errors in `10 min` = `300/hr` in Lab 03, or `50` in `30 min` = `100/hr` in Lab 04). | Temperatures and voltages are normal and flat; Pearson `r = 0.09` or `0.12` (`< 0.7` threshold). | Progressive physical degradation of HBM memory cells. | Schedule a preventive RMA during a maintenance window before a Tier 3 DBE crash occurs. |

#### 2.3 Legacy page retirement vs. hardware row remapping across 640 banks

Picture a GPU that logs the same correctable error on the same cell again and again. Each correction works, but the cell keeps failing, and the next flip could land in the same word as the first one. When a specific HBM cell develops a permanent physical defect, correcting the same bit flip over and over wastes memory bandwidth and risks a second bit flip in the same word. The GPU needs a permanent mechanism to retire the damaged memory location so future allocations never touch it. Retiring here means taking the location out of service for good. Pre-Ampere GPUs used software-visible Page Retirement, whereas Ampere, Hopper, and Blackwell GPUs use a dedicated Hardware Row Remapper. Ampere, Hopper and Blackwell are NVIDIA GPU generations.

Legacy Page Retirement blacklists whole memory pages in driver software, which slightly shrinks the total usable memory reported by the driver. In contrast, the Hardware Row Remapper redirects accesses from a damaged physical row to a built-in spare row inside the same HBM bank in hardware. It logs Xid 63 as a routine self-healing event while keeping usable memory capacity unchanged at the full 81,920 MiB nameplate on an A100-SXM4-80GB.

```text
nvidia-smi -i 0 -q -d ROW_REMAPPER
    Correctable Error                    : 12
    Uncorrectable Error                  : 0
    Pending                              : No
    Remapping Failure Occurred           : No
    Bank Remap Availability History
        Max                              : 630
        High                             : 8
        Partial                          : 2
        Low                              : 0
        None                             : 0
```

Read the block above from the top. The first two lines count correctable and uncorrectable row errors. `Pending` tells you whether a remap is waiting to happen, and `Remapping Failure Occurred` tells you whether one already failed. The histogram then shows how many of the 640 banks still have spare rows. A bank in the Max bucket has used little of its spare capacity, and a bank in the None bucket has used all of it. Those buckets are the picture of how much self-healing room is left. You evaluate remaining self-healing capacity by reading the 640-bank availability histogram in `nvidia-smi -i 0 -q -d ROW_REMAPPER`. If any bank exhausts all of its spare rows or if the hardware remap operation fails, the failure flag flips to yes and `DCGM_FI_DEV_ROW_REMAP_FAILURE` becomes 1. The driver then logs Xid 64. Treat Xid 64 as an immediate Tier 3 hardware failure and RMA the GPU. A Tier 1 remap with no failure is a warning to watch, while a failure flag is a card to remove.

| Memory Self-Healing Mechanism | Query Command | Diagnostic Metrics | Impact on Usable Capacity & Triage Rule |
|---|---|---|---|
| Legacy Page Retirement (`PAGE_RETIREMENT`) | `nvidia-smi -i 0 -q -d PAGE_RETIREMENT` | `Single Bit ECC: 12`, `Double Bit ECC: 2` (`14` pages total from `142` SBE / `3` DBE), `Pending Page Blacklist: Yes` | Reduces `memory.total` slightly below the `81,920 MiB` nameplate (`2,048 MiB` used + `79,872 MiB` free on healthy peer). |
| Hardware Row Remapper (`ROW_REMAPPER`, healthy) | `nvidia-smi -i 0 -q -d ROW_REMAPPER` | `630 Max` (`98.4%`) + `8 High` + `2 Partial` + `0 Low` + `0 None` = `640` HBM banks; `12` correctable rows remapped, `Remapping Failure Occurred: No` | Logs Tier 1 Xid 63; zero capacity loss. Track 7-day remap frequency. |
| Row Remapper Exhaustion (`ROW_REMAPPER`, failed) | `nvidia-smi -i 0 -q -d ROW_REMAPPER` | `Remapping Failure Occurred: Yes`, `DCGM_FI_DEV_ROW_REMAP_FAILURE == 1`, `None > 0` | Logs Tier 3 Xid 64; cordon, drain immediately, and RMA the GPU. |

The three rows show a progression, not three unrelated states. A healthy remapper with a few remapped rows is the GPU doing its job, and the right response is to watch the frequency. A remapper that has started to pile up partial and low buckets is using up its spare capacity, and the right response is to plan a replacement during the next maintenance window. A remapper that has failed is out of spare capacity for that bank, and the right response is to drain now. The same counter moves through all three states, so a trend line on the remap count is more useful than any single reading. Keep the histogram in your dashboards, because it tells you how much margin is left before the failure row becomes the one that takes a job down.

Page retirement deserves a note of its own, because it looks similar from the outside. Both mechanisms stop a bad cell from being used, but page retirement removes whole pages from the pool that the driver hands out, while the row remapper swaps the bad row for a spare inside the bank. That difference is why page retirement shows up as a slightly smaller memory total, and why the row remapper does not. When you see a smaller total on an older GPU, check whether it is page retirement before you assume something else has gone wrong.

### 3. The 15-code Xid reference and the 3-tier triage framework

#### 3.1 The 15-code Xid reference table

A job dies at 3 AM, and the only clue is one line in the kernel log. The line says `NVRM: Xid` followed by a number. When a GPU encounters a hardware or driver exception, the kernel module writes an `NVRM: Xid` line to `dmesg` and `journalctl -k`. Xid is NVIDIA's name for these error reports, and each one carries a numeric code. NVRM is the name of the NVIDIA kernel module. Treating every Xid as a fatal hardware crash drains healthy nodes for user pointer bugs, while ignoring Xids allows corrupted HBM to poison model checkpoints. The skill is to read the code, look up its tier, and then decide whether to restart a pod or take a node out of service. Every on-call engineer and automated node-problem-detector rule should classify Xids using the 15-code, 3-tier framework below. A node-problem-detector is a Kubernetes add-on that reads node logs and reports problems back to the cluster.

The three tiers are an operating policy that a team builds on top of NVIDIA's Xid catalog. They are not an official NVIDIA classification. Check the meanings against the Xid catalog for your driver version before you use them in alert rules.

| Xid Code | Official Meaning | Tier Classification | Recoverable? | Mandatory SRE / Operational Action |
|---:|---|---|---|---|
| 13 | Graphics Engine Exception | Tier 2 (App-Recoverable) | Usually yes (process-level) | Illegal instruction or out-of-bounds kernel address; user debugs with `compute-sanitizer`. Escalate to Tier 3 if the same GPU repeats Xid 13 across unrelated apps. |
| 31 | GPU Memory Page Fault | Tier 2 (App-Recoverable) | Usually yes (process-level) | Out-of-bounds pointer or unallocated virtual address; map `dmesg` PID to pod, terminate pod, and debug with `compute-sanitizer`. Escalate to Tier 3 if recurring across unrelated apps. |
| 32 | Invalid or Corrupted Push Buffer Stream | Tier 2 (App-Recoverable) | Usually yes | Command stream corruption between driver and GPU; restart process, but escalate if paired with PCIe AER errors. AER (Advanced Error Reporting) is the PCIe error log. |
| 43 | GPU Stopped Processing | Tier 2 (App-Recoverable) | Depends on root cause | Command processor hung, distinct from Xid 79. Catalog immediate action is `IGNORE`, investigatory is `CONTACT_SUPPORT`; reset GPU and inspect preceding Xids. |
| 45 | Preemptive Cleanup Due to Previous Errors | Tier 1 (Informational) | Yes (symptom only) | Driver cleaned up a context after an earlier fault. Never treat Xid 45 as the root cause; pull a wider `journalctl -k` window to find the Xid that fired right before 45. |
| 48 | Double-Bit ECC Error (DBE, Uncorrectable) | Tier 3 (Hardware Failure) | No | Cordon and drain node immediately. Flag all checkpoints and outputs from jobs on that GPU during the window as potentially corrupted; run `dcgmi diag -r 3` and RMA. |
| 61 | Internal Micro-Controller Breakpoint / Warning | Tier 3 (Hardware Failure) | No | GPU firmware-level fault; cordon, drain immediately, and escalate to hardware support. |
| 62 | Internal Micro-Controller Halt (PMU Halt) | Tier 3 (Hardware Failure) | No | Embedded PMU controller halted (`RESET_GPU` immediate, `CONTACT_SUPPORT` investigatory; note GSP processor errors are Xid 119 and 120). Drain and RMA if it recurs. GSP is the GPU's own firmware processor. |
| 63 | ECC Page Retirement / Row Remapping Recording Event | Tier 1 (Self-Healing) | Yes (GPU keeps running) | Hardware recorded a row remap or page retirement after a correctable ECC event (`IGNORE`). Log and track 7-day frequency. |
| 64 | ECC Page Retirement / Row Remapping Failure | Tier 3 (Hardware Failure) | No | Hardware self-healing row remapper failed (`Remapping Failure Occurred: Yes`). Cordon, drain immediately, and RMA. |
| 74 | NVLink Error | Fabric / Link | Depends on link state | Fatal NVLink error on link `N`. Check `nvidia-smi topo -m` for `NV12 -> PIX` fallback, compare `dcgmi nvlink -e` on both ends, reset GPU, and RMA the side with high CRC counts. |
| 79 | GPU Has Fallen Off the Bus | Tier 3 (Hardware Failure) | No (without intervention) | GPU vanished from PCIe (`lspci` misses device; `RmInitAdapter failed`). Cordon and drain, attempt sysfs PCIe remove and rescan, and require `dcgmi diag -r 3` PASS or RMA. |
| 92 | High Single-Bit ECC Error Rate | Tier 1 (Precursor Warning) | Yes for now | Elevated correctable SBE rate. Do not page at 3 AM for 1 event, but track 7-day trend; `> 3x` week-over-week growth triggers preventive maintenance before Xid 79 or 48. |
| 94 | Contained ECC Error | Tier 2 (App-Contained) | Partly (restart affected app) | Uncorrectable ECC error contained by hardware to 1 application; restart only the affected application while other processes continue, and reset GPU when convenient. |
| 95 | Uncontained ECC Error | Tier 3 (Hardware Failure) | No | Uncorrectable ECC error that hardware could not contain, compromising GPU-wide data integrity. Same severity as Xid 48: cordon and drain immediately and flag job outputs. |

```mermaid
flowchart TB
    Start["NVRM: Xid (PCI:bus): code in dmesg / journalctl -k"] --> Tier{"Classify Xid Code"}
    Tier -->|"Tier 1: 45, 63, 92"| T1["Log & Track 7-Day Rate Trend (No 3 AM Page)\nInspect preceding Xid for 45; preventive RMA if >3x WoW"]
    Tier -->|"Tier 2: 13, 31, 32, 43, 94"| T2{"Same GPU + Same Code\nacross unrelated apps?"}
    T2 -->|"No (app-specific)"| T2A["Restart affected Pod / App\nRun compute-sanitizer for Xid 13/31\nReset GPU when convenient for Xid 94"]
    T2 -->|"Yes (recurring hardware pattern)"| T3
    Tier -->|"Tier 3: 48, 61, 62, 64, 79, 95"| T3["IMMEDIATE DRAIN & PAGE ON-CALL\n1. Cordon/drain node & flag active job outputs\n2. PCIe rescan (79) + dcgmi diag -r 3 or RMA"]
    Tier -->|"Fabric: Xid 74"| TF["NVLink triage\n1. Check nvidia-smi topo -m (PIX fallback)\n2. Compare dcgmi nvlink -e on both peer GPUs"]
```

The diagram gives the same classification as the table, but it adds the action path. Start at the top and read the tier of the code you saw in the log. Tier 1 codes lead to logging and trend tracking, with no page. Tier 2 codes lead to a question about recurrence, because the same code on the same GPU across unrelated apps changes the answer. Tier 3 codes lead straight to a drain and a page. The fabric branch is separate, since an NVLink error is about the link between two GPUs, and the right first step is to compare both ends of that link rather than to act on either GPU alone.

#### 3.2 Reading multi-Xid cascades and asymmetric Xid 74 NVLink counters

Reading only the final line of `dmesg` often misleads operators into treating a cleanup event or a bus disconnect as an unannounced lightning strike. The last line of a crash is usually the loudest, not the first. Hardware failures almost always emit precursor warnings seconds or hours before the final crash. A precursor is an earlier, milder code that shows the card was already in trouble. In addition, fabric link errors affect two peer GPUs even when only one transceiver is physically broken. A transceiver is the small physical part at each end of a link. Examining the surrounding kernel log window and comparing per-link error counters on both ends of a degraded NVLink reveals the exact failing component.

Look at the 11-second cascade captured using `dmesg -T | grep -B5 -A5 "Xid"`. Read it top to bottom. The first line is a Tier 1 warning about the single-bit error rate. The second line is a Tier 1 cleanup event that only reports an earlier fault. The third line is the Tier 3 bus disconnect, and the fourth line confirms the adapter failed to start again. Each line is a step in one story, not four separate problems.

```text
[Tue Aug  4 14:21:52 2026] NVRM: Xid (PCI:0000:0a:00): 92, pid=48213, name=python, High single-bit ECC error rate
[Tue Aug  4 14:21:58 2026] NVRM: Xid (PCI:0000:0a:00): 45, pid=48213, name=python, Preemptive cleanup, due to previous errors
[Tue Aug  4 14:22:03 2026] NVRM: Xid (PCI:0000:0a:00): 79, pid=48213, name=python, GPU has fallen off the bus.
[Tue Aug  4 14:22:03 2026] NVRM: GPU 0000:0a:00.0: RmInitAdapter failed
```

Querying Prometheus historical `DCGM_FI_DEV_ECC_SBE_AGG_TOTAL` for `gpu-014` over the 6 hours before the crash shows SBE counts accelerating rapidly. The point of the query is the shape of the curve. A flat line with a single bump is noise, while a curve that bends upward on every sample is a card that is getting worse. A weekly trend alert that flags greater than 3x week-over-week growth on Tier 1 Xid 92 catches the failing GPU two days before the unrecoverable Xid 79 bus disconnect. That early warning is the whole reason Tier 1 is worth watching, even though no single Tier 1 event would justify a page.

Similarly, when Xid 74 fires on an NVLink connection and `nvidia-smi topo -m` shows the path between GPU 2 and GPU 3 degraded from NV12 to PIX PCIe fallback, first verify that MIG mode is disabled. NVLink peer-to-peer is intentionally disabled across MIG instances by design. Next, compare `dcgmi nvlink -e` across both peer GPUs. Because GPU 3 recorded zero errors before the link went down, GPU 3 is a passive victim, and the physical fault is isolated to the NVLink transceiver on GPU 2 or the baseboard trace.

| Multi-Event Triage Case | Telemetry / Log Window | Observed Counter Progression | Root Cause & Preventive Action |
|---|---|---|---|
| `gpu-014` Pre-Crash Cascade | `08:00` to `14:00` (`6` hours prior to `14:22:03` crash on `0000:0a:00.0`, `pid=48213`) | `SBE_Count` climbs `12 -> 31 -> 58 -> 94` (`+683%` week-over-week: `94` vs `12` in prior week), ending in `Xid 92 -> Xid 45 -> Xid 79`. | Tracking 7-day Tier 1 Xid 92 rate (`> 3x` week-over-week growth) triggers preventive drain 2 days before the Xid 79 crash. |
| Asymmetric Xid 74 NVLink Fault | `dcgmi nvlink -e` on `GPU 2` (`-g 2`) vs `GPU 3` (`-g 3`) Link 2 after `NV12 -> PIX` (`10x` slower) fallback | `GPU 2` Link 2: `184,213` CRC Errors, `92,104` Replay Errors, `12` Recovery Errors, `Status: Down`. `GPU 3` Link 2: `0` CRC, `0` Replay, `0` Recovery, `Status: Down`. | Confirm `MIG Mode: Disabled` first; asymmetric errors prove `GPU 3` is healthy and isolate the fault to `GPU 2` Link 2 transceiver. |

Notice what the two rows teach together. The first is a cascade on one GPU, and it is solved by watching the trend and reading the log in order. The second is a fault on a link, and it is solved by comparing both ends. A single-GPU view can make the healthy peer look guilty, because the peer is the one that reports the timeout. Reading both sides of the link first saves the team from draining a good card. Before you act on either GPU, write down which side shows the errors and which side is only reporting them. That one note changes which part you order.

### 4. GPU sharing fault isolation, safe node draining, and cluster health SLOs

#### 4.1 Comparing memory and fault isolation across GPU sharing modes

A team puts several notebooks on one GPU to save money. Later one notebook loads a large model, the others all crash with out-of-memory errors, and nobody can say why the sharing setup was ever safe. Sharing a physical GPU across multiple inference pods or notebooks raises utilization, but it also introduces noisy-neighbor crashes if the wrong sharing mode is chosen. A noisy neighbor is a tenant whose work hurts everyone else on the same hardware. Under software-only sharing, one container can allocate all device memory or trigger an uncontained Xid fault that kills every co-located tenant on the GPU. Architects must choose between Time-Slicing, Multi-Process Service, Multi-Instance GPU and Virtual GPU based on whether the workload requires hardware memory and fault isolation. Ask that question first, because the answer decides the mode.

The table below contrasts compute partitioning, memory isolation, fault blast radius, and classic operational traps across all four GPU sharing mechanisms.

| Sharing Mechanism | Compute Partitioning | Memory Capacity Isolation | Hardware Fault (Xid) Isolation | Operational Traps & Diagnostic Signatures |
|---|---|---|---|---|
| 1. Time-Slicing (`replicas: 4`) | OS and driver time-sliced context switching across the whole GPU | None; shared HBM because Linux cgroups do not govern GPU VRAM | None; any fault impacts all replicas | High context-switch jitter; one pod can allocate `100%` of HBM and OOM all 3 sibling pods. |
| 2. Multi-Process Service (MPS) | Concurrent kernel execution on shared SMs via `nvidia-cuda-mps-server` (`EXCLUSIVE_PROCESS`, `set_default_active_thread_percentage 20`) | Software limit only (`CUDA_MPS_PINNED_DEVICE_MEM_LIMIT`) | None; shared single GPU context so a fatal fault crashes all MPS clients | The Ghost OOM on MPS: Container A crashes with `CUDA out of memory` while `nvidia-smi` shows only `10 GB` of `40 GB` used because `CUDA_MPS_PINNED_DEVICE_MEM_LIMIT` capped Container A. |
| 3. Multi-Instance GPU (MIG, up to `7` instances) | Dedicated physical SMs, L2 cache slices, and copy engines (`3g.40gb`, `2g.20gb`, `1g.10gb` = `6/7` SMs, `70 GB` on `80 GB` GPU) | Strict hardware isolation with dedicated HBM memory controllers per GI | Hardware fault isolation via crossbar and memory isolation per MIG slice | The `0 MiB` Total Memory Trap: If `MIG Mode: Enabled` (`nvidia-smi -i 0 -mig 1`) has zero GPU Instances created (`nvidia-smi mig -lgi` empty), `nvidia-smi` reports `0 MiB` total memory instead of `81,920 MiB` and apps fail with OOM. NVLink P2P is also disabled under MIG by design. |
| 4. Virtual GPU (vGPU) | Hypervisor-mediated VF scheduling (`SR-IOV` + `VFIO`) | Strict per-VM framebuffer split | VM-level isolation requiring NVIDIA DLS or CLS license server | Host BIOS must enable `SR-IOV` and `VT-d` / `IOMMU`, and host kernel cmdline must set `intel_iommu=on` or `amd_iommu=on`. |

Sharing modes are easy to compare by their upside and hard to compare by their failure. Time-slicing looks cheapest, because every pod sees the whole GPU in turn. Its weak point is that the memory is shared with no limit, so one tenant can take it all. MPS, the Multi-Process Service, runs clients side by side on the same SMs, which helps throughput, but a single fatal fault still reaches every client, since they share one GPU context. MIG splits the card into hardware partitions with their own memory, so a crash inside one partition stays inside it. vGPU gives each virtual machine its own framebuffer slice, and it brings a licensing and host setup that is more work up front. Pick the mode by asking what a crash in one tenant should be allowed to touch. If the answer is nothing, time-slicing and MPS are the wrong tools.

#### 4.2 Safe GPU node draining and cluster health SLIs, SLOs, and error budgets

Trying to unload `nvidia.ko` for a live driver upgrade while the exporter or a zombie CUDA process still holds `/dev/nvidia0` open fails with a module-in-use error and leaves the node half-configured. A zombie process here is a process that has exited or is stuck but still holds the device open. A file descriptor is the handle a process uses to keep a file or device open, and the kernel refuses to unload a driver while any handle is still open. Platform engineers avoid unnecessary reboots by following a strict four-step node draining sequence before touching kernel modules. Each step removes one reason the unload could fail, so the order matters.

First, cordon the node in Kubernetes so no new pods arrive. Second, poll DCGM field 203 across all GPUs until utilization reaches zero percent. Field 203 is GPU utilization, so this step waits for the work to finish. Third, stop the DCGM exporter and standalone host engine services so they close their device file descriptors. Fourth, unload the NVIDIA kernel modules in reverse dependency order, clearing any zombie PID that still holds device memory. Reverse dependency order means the modules that depend on others are removed first, so no module is left pointing at one that is already gone.

| Safe Node Draining Step | Command / Check | Operational Purpose |
|---|---|---|
| Step 1: Cordon Node | `kubectl cordon $NODE` | Prevents the scheduler from placing new GPU pods on the node during maintenance. |
| Step 2: Verify Zero GPU Activity | `dcgmi dmon -e 203 -c 1` | Polls field `203` (`DCGM_FI_DEV_GPU_UTIL`) until aggregate utilization across all GPUs equals `0%`. |
| Step 3: Stop Telemetry Daemons | `systemctl stop nvidia-dcgm-exporter nvidia-dcgm` | Releases open `/dev/nvidia*` file descriptors held by `libdcgm` and `nv-hostengine`. |
| Step 4: Unload Kernel Modules | `rmmod nvidia_uvm nvidia_drm nvidia_modeset nvidia` | Unloads drivers cleanly; if dead OS PID `48213` still holds `71,234 MiB`, clear it first with `fuser -k /dev/nvidia0` or `nvidia-smi --gpu-reset -i 0`. |

Step 4 is where most drains go wrong, so read it slowly. The unload fails for one reason only: something still holds the device. Before you run the remove command, list the holders, and only then decide whether a process should be stopped or whether the process is already a zombie. Killing a process that is doing real work is the same kind of mistake as draining a healthy node, and it throws away the work it was doing. If a reset is needed, run it only after the holders are gone, because a reset while a process is still active can leave the next job with a half-cleared device. A clean drain is slow on purpose, and the time it takes is cheaper than a node that will not come back.

At the cluster level, tracking raw GPU utilization as a reliability metric misleads leadership, because a GPU stuck in a memory-stall loop reports 100% utilization while completing zero training steps. The number looks healthy and the work is not moving. Instead, measure cluster health using user-visible service level indicators (SLIs), service level objectives (SLOs), and a monthly error budget over a 730-hour month. An SLI is a measurement of something a user feels, such as finished steps. An SLO is the target for that measurement. The error budget is the amount of downtime the target allows, and the team spends it as incidents happen.

```text
Error Budget = (1 - SLO) * 730 hours = (1 - 0.99) * 730 = 7.3 hours/month
Used Budget  = 1.5 h (firmware upgrade) + 2.0 h (unplanned GPU failure) + 2.0 h (network maintenance) + 0.5 h (thermal incident) = 6.0 hours
Remaining    = 7.3 hours - 6.0 hours = 1.3 hours -> Trigger deployment and change freeze
```

Read the block above as a ledger. The first line is the allowance, the second line is what has already been spent in the month, and the third line is what is left. Each line is a calculation you can repeat with your own incident log. When cumulative monthly downtime consumes nearly the entire 7.3-hour error budget, leadership automatically freezes non-emergency driver and firmware rollouts until the budget resets next month. The freeze is a rule agreed in advance, so nobody has to argue about it during an incident.

| Cluster Health SLI / Alert Level | Target SLO / Threshold | Verification Method & Mandatory Action |
|---|---|---|
| GPU Availability SLO | `99.0%` (`7.3 hours/month` budget over `730 hours`) | `count(DCGM_FI_DEV_GPU_UTIL >= 0) / total_gpus`; `6.0 hours` used leaves `1.3 hours` and triggers a deployment freeze. |
| All GPUs Healthy SLO | `98.0%` (up to `2%` of GPUs offline or degraded) | Daily readiness probe checks `nvidia-smi -q` response, `temp <= 82°C`, `power > 50 W` under load, `uncorrected ECC == 0`, and `dcgmi diag -r 1` `PASS`. |
| Job Completion Rate SLO | `99.5%` | At most `1` in `200` training jobs may fail due to underlying hardware faults. |
| Sustained Training Throughput SLO | `p50 >= 2,000 samples/sec`, `p99 >= 1,900 samples/sec` | Tracks end-to-end application step time rather than raw NVML utilization. |
| Level 1 Alert (`Advisory`) | GPU temp trending toward `80°C` | Log and monitor; do not page on-call. |
| Level 2 Alert (`Warning`) | `1` GPU offline `> 1 hour` | Open ticket for investigation and replacement during business hours. |
| Level 3 Alert (`Critical — SLO at risk`) | `> 5` GPUs offline or cluster availability `< 98%` | Page on-call engineer immediately and execute hardware drain runbook. |
| Level 4 Alert (`Catastrophic — SLO violated`) | Cluster availability `< 95%` | Escalate to Incident Commander and halt non-critical workloads. |

The four levels are an escalation ladder, and each rung changes who acts and how fast. Level 1 is for information. Someone should notice the temperature trend, but nobody has to stop what they are doing. Level 2 is a single offline GPU, which is a ticket and not a page, because the cluster still has room. Level 3 is the point where the budget is at risk, so the on-call engineer is paged and the drain runbook starts. Level 4 means the cluster has already missed its target, so the incident needs a commander and a decision about which work to stop. Pick the level from the number in the table, not from how alarming the incident feels. Agreeing on that rule in advance keeps a bad night from becoming a debate.

### 5. Commands and configurations that matter

The commands below are a reference for a node you control. They need an attached NVIDIA GPU, and they are meant to be read as a sequence: install, watch, diagnose, then inspect the memory counters and the logs. The commands are marked `(untested here)` because the source material was not run on a GPU host.

#### 5.1 Install and verify DCGM 4, run `dcgmi diag`, inspect ECC and row remapper, and triage Xids

Before running diagnostics or scraping metrics on a new GPU node, verify that the installed DCGM 4 package matches the CUDA major version reported by the driver. A mismatch is a common reason the daemon starts and then reports nothing useful. Once the daemon and exporter are running, use `dcgmi` and `nvidia-smi` to inspect live field streams, run active health checks, and audit ECC and row remapper state. The first command group checks the install. The second samples live values and runs the short and long diagnostics. The third reads the memory and link counters that the earlier sections explained.

```bash
# 1. Install DCGM 4 matching the driver's CUDA major version and start services (untested here)
nvidia-smi -q | grep -E 'Driver Version|CUDA Version'
CUDA_VERSION=12
sudo apt-get update && sudo apt-get install --yes --install-recommends \
     datacenter-gpu-manager-4-cuda${CUDA_VERSION} datacenter-gpu-manager-exporter
sudo systemctl enable --now nvidia-dcgm nvidia-dcgm-exporter
dcgmi discovery --list --all
curl -s http://localhost:9400/metrics | head -n 40

# 2. Sample live fields (100=SM clock, 101=Mem clock, 203=GPU util) and run Level 1 / Level 3 diagnostics (untested here)
dcgmi dmon --field-id 100,101,203 --count 10
dcgmi diag --run 1
dcgmi diag --run 3 -i 0

# 3. Inspect Volatile/Aggregate ECC counters, Page Retirement, Row Remapper (640 banks), and NVLink errors (untested here)
nvidia-smi -i 0 -q -d ECC,PAGE_RETIREMENT,ROW_REMAPPER
dcgmi nvlink -e -g 0
dmesg -T | grep -B5 -A5 "Xid" | tail -n 60
```

### Hands-on lab

Run the lab script `gpu_health_dcgm_xid_lab.py` from the chapter's code folder. It checks the DCGM parameters, the 15-code Xid classification logic, the ECC thermal correlation model, the 640-bank row remapper evaluator, and the cluster SLO error budget calculator. Each group of checks maps to one section of this part, so a failing line tells you where to reread.

Venue: any Linux machine or Nebius GPU VM with Python 3.10+. The verification script uses only the Python standard library, so the same result comes out on a laptop and on a GPU VM. The hardware CLI commands in section 5 are for a GPU node later.

```bash
python3 code/part10/gpu_health_dcgm_xid_lab.py
```

Expected output (`25 passed, 0 failed`).

```text
=== Chapter 10.21 Lab: GPU Health — DCGM, ECC, Row Remapping & Xid (V16 + V20 + VL4 Ch3) ===
  [PASS] V16 Ch4 DCGM ports & intervals: Exporter default port == 9400, standalone hostengine port == 5555, collect interval == 30,000 ms (30 s), Xid window == 300,000 ms (5 min)
  [PASS] V16 Ch4 DCGM 4 host requirements & field 203: Requires >= 16 GB host RAM; field 203 is DCGM_FI_DEV_GPU_UTIL; dcgmi diag levels 1..4 (Level 2 ~2 min, Level 3 ~15 min)
  [PASS] V20 Ch2 Authoritative 15-code Xid Table: Tier 1 == {45, 63, 92}, Tier 2 == {13, 31, 32, 43, 94}, Tier 3 == {48, 61, 62, 64, 79, 95}, Fabric == {74}
  [PASS] V20 Ch2 Xid 92 weekly trend (gpu-014: 12 -> 94): +683.3% (~+683%, >3x week-over-week) triggers preventive maintenance escalation without 3 AM paging
  [PASS] V20 Ch2 Tier 2 recurrence override: Xid 13 or 31 is Tier 2 on a single app, but escalates to Tier 3 (immediate drain) when recurring on the same GPU across unrelated apps
  [PASS] V20 Ch2 Xid 94 (Contained ECC, Tier 2) vs Xid 48/95/79 (Tier 3): Xid 94 restarts only the affected app; Xid 48 and 79 page & drain immediately
  [PASS] V20 Ch2 Pre-failure Xid 92 -> 45 -> 79 timeline: SBE count accelerates 12 -> 31 -> 58 -> 94 over 6 hours before Xid 79 bus disconnect
  [PASS] V20 Ch5 ECC counter breakdown: 42 Device Memory SBE + 3 L2 Cache SBE == 45 Volatile SBE; 891 Aggregate SBE (612 -> 658 -> 719 -> 891); 0 DBE
  [PASS] V20 Ch5 ECC thermal correlation (r=0.81 >= 0.7 at 71.2C avg / 84.6C max): Weekly SBE delta 3 -> 8 (+167% / 2.7x) diagnoses THERMAL_DRIVEN_SBE_FIX_COOLING_FIRST
  [PASS] V20 Ch5 ECC uncorrelated climb (r=0.09 < 0.7) vs DBE > 0: Uncorrelated climb -> PROGRESSIVE_SILICON_DEGRADATION_PREVENTIVE_RMA; DBE > 0 -> UNCORRECTABLE_DBE_TIER3_DRAIN
  [PASS] V20 Ch5 Row Remapper histogram: 630 Max (98.4%) + 8 High + 2 Partial + 0 Low + 0 None == 640 total HBM banks; 12 correctable rows remapped, Remapping Failure Occurred == No (Tier 1)
  [PASS] V20 Ch5 Row Remapper exhaustion (Xid 64, row_remap_failure == 1): Remapping Failure Occurred == Yes escalates to Tier 3 Drain & RMA
  [PASS] V20 Ch1 A100-SXM4-80GB memory diagnostics: Nameplate == 81,920 MiB (2,048 MiB used + 79,872 MiB free); MIG with 0 instances reports 0 MiB; max MIG instances == 7
  [PASS] V20 Ch1 Page Retirement & Zombie PID: 142 aggregate SBE / 3 DBE retires 12 SBE + 2 DBE pages (14 pages); zombie PID 48213 holds 71,234 MiB
  [PASS] V20 Ch4 NVLink Xid 74 asymmetric isolation: GPU 2 Link 2 has 184,213 CRC + 92,104 Replay + 12 Recovery errors while GPU 3 has 0 errors (isolates fault to GPU 2 transceiver)
  [PASS] V16 Ch9 Cluster SLO Error Budget: 99.0% availability over 730 hours == 7.3 hours/month budget; 1.5 + 2.0 + 2.0 + 0.5 == 6.0 hours used, 1.3 hours remaining -> freeze deployments
  [PASS] VL4 Ch3 GPU Sharing & MPS Ghost OOM: Time-slicing replicas=4, MPS thread limit=20%, MPS Ghost OOM at 10 GB / 40 GB, MIG profiles 3g.40gb + 2g.20gb + 1g.10gb (6/7 SMs, 70 GB)
  [PASS] Rejects unknown Xid code in triage helper
  [PASS] Rejects negative prior_week_count in Xid triage helper
  [PASS] Rejects negative bank bucket count in row remapper evaluator
  [PASS] Rejects non-positive week1_sbe_delta in ECC trend analyzer
  [PASS] Rejects invalid availability_slo_pct >= 100 in SLO budget calculator
  [PASS] V16 Ch8 Leading-indicator alert thresholds: Temp > 82C for 5 min (85C limit, 1410 -> 1200 MHz clock drop to 70% throughput), SBE > 100/hr (245/hr example), FB_USED > 95% (28.4 GB alloc / 39.8 GB res = 11.4 GB frag)
  [PASS] V16 Ch8 Straggler GPU threshold: max(util) - min(util) > 30% (e.g. 85% at 1410 MHz vs 48% at 900 MHz = 37% gap)
  [PASS] VL4 Ch3 GSP Xid codes & DCGM 4.5 driver: GSP errors are Xid 119 and 120; DCGM 4.5 + driver 590 supports runtime GPU bind/unbind

Summary: 25 passed, 0 failed (total 25)
```

### Exercises

1. **DCGM 4 architecture, watch multiplexing, and diagnostic levels.** State the difference between embedded `libdcgm` inside the exporter and standalone `nv-hostengine`. Which default TCP port does each one use? Which sampling rate does DCGM pick when two clients watch the same field at 5-second and 1-second intervals? What are the default exporter collection interval and Xid window, in milliseconds? Finally, what are the duration and purpose of `dcgmi diag` levels 1, 2, 3 and 4?
2. **Classifying all 15 Xid codes across Tiers 1, 2, 3, and Fabric.** Partition the 15 core Xid codes from section 3.1 into Tier 1, Tier 2, Tier 3 and Fabric. What is the operational difference between Xid 79 and Xid 94? What is the difference between Xid 48 and Xid 95? When must a Tier 2 code such as Xid 13 or 31 be escalated to Tier 3?
3. **ECC SBE rate trends and thermal correlation.** Using the counters in section 2.1, calculate the total Volatile SBE count. Then calculate the percentage increase across the four weekly SBE deltas. How does your remediation differ when the 30-day correlation with GPU temperature is 0.81 versus 0.09?
4. **Auditing the 640-bank Hardware Row Remapper vs. Page Retirement.** Using the `Bank Remap Availability History` buckets in section 2.3, calculate the total number of HBM banks. How does Xid 63 differ from Xid 64? Why does enabling MIG mode with zero instances make `nvidia-smi` report zero memory on an A100?
5. **Isolating an Xid 74 NVLink failure across peer GPUs.** Suppose topology output shows GPU 2 to GPU 3 degraded from NV12 to PIX, and kernel logs show Xid 74 on link 2. Using the asymmetric CRC and replay counts in section 3.2, how do you rule out MIG first? Which physical component must be serviced?
6. **Cluster health SLOs, monthly error budgets, and safe node draining.** Using the 99.0% availability SLO over a 730-hour month and the downtime events in section 4.2, calculate the total monthly error budget. Then calculate the used budget and the remaining budget in hours. List the five checks in the daily per-GPU readiness script. Name the four steps to safely drain a GPU node and unload kernel modules without rebooting.

### How it fails

In simple words, these are the GPU health and sharing failures seen most often. Many of them look like application bugs at first. The cause sits one layer below, in the driver, the sharing setup or the hardware.

In production clusters, observability blind spots and misconfigured sharing modes often masquerade as mysterious application crashes. The application looks like the culprit, because its logs show the failure. The real cause sits one layer below, in the driver, the sharing setup or the hardware. The table below summarizes the six most common operational failure modes across DCGM, MIG, ECC thermal correlation and Xid triage, along with their root causes and fixes. Use the symptom column first, because it is the thing you see before you know the cause.

| # | Failure Mode | Production / Telemetry Symptom | Root Cause | Fix |
|---|---|---|---|---|
| 1 | Silent DCGM blind spot when a GPU detaches (Xid 79) or `nvidia-dcgm` stops | Prometheus shows zero active health alerts on `gpu-node-14`, yet jobs fail with `No devices were found` or only `3` of `4` GPUs appear in dashboards. | When a GPU detaches in DCGM 4.5+ or `dcgm-exporter` dies, DCGM drops watches on the detached GPU and reports no health incidents for it. | Alert on `up{job="dcgm"} == 0` and `count(DCGM_FI_DEV_GPU_UTIL) < expected_gpu_count`, and run `dcgmi discovery --list --all` plus `journalctl -k` for `NVRM: Xid`. |
| 2 | `nvidia-smi` reports `0 MiB` total memory on a healthy `81,920 MiB` A100 | Pods crash immediately with `CUDA_ERROR_OUT_OF_MEMORY`; `nvidia-smi` shows `memory.total = 0 MiB` on `GPU 0` while `GPU 1` shows `81920 MiB`. | `MIG Mode` is `Enabled` on `GPU 0` (`nvidia-smi -i 0 -q`), but zero GPU Instances have been created (`nvidia-smi mig -lgi` is empty). | Either create the intended MIG instances (`sudo nvidia-smi mig -cgi 9,9 -C` for two `3g.40gb` slices) or disable MIG (`sudo nvidia-smi -i 0 -mig 0 && sudo nvidia-smi -i 0 --gpu-reset`). |
| 3 | RMA'ing a GPU for thermally induced SBE bit flips (`r = 0.81`) | Weekly `DCGM_FI_DEV_ECC_SBE_AGG_TOTAL` delta climbs `3 -> 4 -> 5 -> 8` (`+167%`), triggering a hardware replacement ticket despite `Remapping Failure Occurred: No` and `630/640` banks at `Max`. | High operating temperature (`84.6°C` peak, `0.81` correlation with SBE rate) physically increases DRAM bit-flip rates on an otherwise healthy HBM die. | Correlate `DCGM_FI_DEV_GPU_TEMP` with SBE rate first; if `r >= 0.7`, fix airflow or cap power (`nvidia-smi -pl`) and verify SBE delta returns to `1–2/day`. |
| 4 | Ignoring Tier 1 Xid 92 / Xid 45 precursors before an Xid 79 crash | Node suddenly crashes mid-training with Xid 79 (`GPU has fallen off the bus`) and `RmInitAdapter failed`. | Operators filtered out Tier 1 Xid 92 (`High single-bit ECC rate`) and Xid 45 (`Preemptive cleanup`), missing a `+683%` weekly surge (`12 -> 94` SBEs) over the preceding 6 hours. | Track 7-day per-GPU counts of Tier 1 Xids (`45, 63, 92`) from kernel logs and schedule preventive maintenance whenever week-over-week rate grows `> 3x`. |
| 5 | Returning a Tier 3 (Xid 48 / 95 / 64) GPU to service after a simple `--gpu-reset` | Training job silently produces NaN weights or corrupted checkpoints after an on-call engineer runs `nvidia-smi --gpu-reset` following Xid 48 or Xid 64. | Xid 48 and 95 indicate uncorrectable memory corruption, and Xid 64 indicates the hardware row remapper failed (`Remapping Failure Occurred: Yes`); `--gpu-reset` only clears volatile state so diagnostics can run. | Immediately cordon and drain on any Tier 3 Xid (`48, 61, 62, 64, 79, 95`), flag checkpoints written during the fault window as untrusted, and require `dcgmi diag -r 3` `PASS` before uncordoning. |
| 6 | Treating a recurring Tier 2 (Xid 13 / 31) on one GPU across different apps as a user bug | Three different teams' jobs fail with Xid 31 or Xid 13 whenever scheduled onto `GPU 2` of `node-07`, while running cleanly on all other nodes. | A damaged SM execution unit, MMU, or DMA engine on `GPU 2` is manifesting as process-level exceptions. | Override Tier 2 classification to Tier 3 whenever the same GPU emits the same Tier 2 Xid across unrelated applications; drain the node and run `dcgmi diag -r 3`. |

Each row in this table is a story that started with a symptom a user could see, and the lesson is almost always the same. The engineer looked at the layer closest to the symptom, which was the application or the scheduler, and missed a signal one layer below. The fix is a habit more than a command. When an application crash repeats across teams, ask which GPU it ran on. When a monitoring panel is quiet, ask whether the monitored thing is still there. When a memory setting looks wrong, check the sharing mode before you change the allocator. A checklist built from these three questions catches most of the cases above before anyone has to reboot a node.

The numbered list below adds more failures from this part. The first column of the next table maps the common Xid numbers to a meaning and a first action. It uses only the actions given in the Xid reference above.

| Xid | Meaning (from the reference table) | Tier | First action |
|---:|---|---|---|
| 13 | Graphics Engine Exception | Tier 2 | Find the illegal instruction or out-of-bounds address with `compute-sanitizer`. Escalate to Tier 3 if the same GPU repeats it across unrelated apps. |
| 31 | GPU Memory Page Fault | Tier 2 | Map the `dmesg` PID to its pod, terminate the pod, and debug with `compute-sanitizer`. |
| 43 | GPU Stopped Processing | Tier 2 | Reset the GPU, then read the Xids logged just before it. |
| 45 | Preemptive Cleanup Due to Previous Errors | Tier 1 | Never treat it as the root cause. Read a wider `journalctl -k` window to find the Xid logged just before it. |
| 48 | Double-Bit ECC Error (uncorrectable) | Tier 3 | Cordon and drain now, flag the checkpoints written in that window, run `dcgmi diag -r 3`, and RMA. |
| 63 | ECC Page Retirement / Row Remapping Recording Event | Tier 1 | Log it and track the 7-day frequency. The GPU keeps running. |
| 64 | ECC Page Retirement / Row Remapping Failure | Tier 3 | Cordon, drain immediately, and RMA. |
| 74 | NVLink Error | Fabric / link | Check `nvidia-smi topo -m` for the PIX fallback, compare `dcgmi nvlink -e` on both ends, reset the GPU, and RMA the side with high CRC counts. |
| 79 | GPU Has Fallen Off the Bus | Tier 3 | Cordon and drain, attempt the sysfs PCIe remove and rescan, and require `dcgmi diag -r 3` PASS or an RMA. |
| 94 | Contained ECC Error | Tier 2 | Restart only the affected application. Reset the GPU when convenient. |
| 95 | Uncontained ECC Error | Tier 3 | Cordon and drain immediately, and flag the job outputs. |

The numbered list below adds more failures that show up in this part. Each one is a short symptom, cause and first check.

1. **Telemetry shows green, but a GPU is missing.** A GPU detached and DCGM stopped reporting it. Run `dcgmi discovery --list --all` and compare the GPU count with the expected number.
2. **Xid 92 climbs for a week, then Xid 79 appears.** The card was warning for days. Track the weekly count of Tier 1 codes, and drain the node when the rate grows more than three times week over week.
3. **A DBE appears after a GPU reset.** The reset cleared the volatile state, but the uncorrectable fault is still on the die. Drain the node and run `dcgmi diag -r 3` before any job returns.
4. **`ROW_REMAPPER` shows `Pending: Yes`.** A remap is waiting to happen. Plan a GPU reset on an idle node, then check that the pending flag clears.
5. **`ROW_REMAPPER` shows `Remapping Failure Occurred: Yes`.** The spare rows ran out in one bank. This is an RMA case, not a reset case.
6. **Memory reads 0 MiB on an A100 after a MIG change.** MIG mode is on with no instances. Create the intended instances or turn MIG off.
7. **An NVLink pair shows CRC errors on one end only.** Compare both ends with `dcgmi nvlink -e`. The end with the errors holds the failing part.
8. **Two users see the same crash on the same GPU index.** The bad card is the cause, not the code. Move the workload to another GPU and run `dcgmi diag -r 3` on the suspect one.
9. **After a driver upgrade, a node fails to unload the driver.** A process or exporter still holds `/dev/nvidia*`. Stop the holders in the drain order, then unload.

#### Common mistakes (part 6.4)

- Reading the average GPU utilization as health. A stalled GPU can show full utilization.
- Alerting on the lifetime SBE total. Use the weekly delta instead.
- Running `--gpu-reset` on a Tier 3 GPU and putting it back to work.
- Setting `failurePolicy` or alert rules from a copied threshold without checking your own telemetry for a week.
- Killing a process that is doing real work to free a device, instead of finding out why it holds the device.
- Forgetting that a healthy-looking GPU that has fallen off the bus sends no alert. Count GPUs as well as reading health.

#### Interview angles (part 6.4)

- "A job fails with Xid 79 at 03:00. What do you do in the first five minutes?" Cordon and drain the node, flag the checkpoints from that window, and check `dmesg` for the Tier 1 precursors before the crash.
- "Why does a DBE mean drain, while an SBE does not?" An SBE is corrected by ECC. A DBE is not correctable, so the data cannot be trusted.
- "How would you tell heat from dying memory when SBEs rise?" Correlate the weekly SBE delta with GPU temperature over 30 days. A high correlation points to cooling. A flat temperature with a rising SBE rate points to the silicon.
- "Why not use GPU utilization as an SLO?" It is a hardware counter, not a user outcome. Use finished training steps and job completion rate instead.

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means and a fix. Work through the checks before you change anything. Start with the symptom, look at the wide picture first, get evidence, then fix the smallest thing you can, and finally check that the symptom is gone.

Each case below uses the commands from this chapter. Commands that the source material did not run on a GPU host are marked `(not verified here)` in the text. Check their flags against your driver version before you run them.

#### Case 1: `nvidia-smi nvlink` shows inactive links

Situation: an 8-GPU HGX node came back from maintenance. A training job runs at about one-eighth of its normal speed. `nvidia-smi` lists all eight GPUs as healthy. The `nvidia-smi nvlink` view shows some links as inactive.

What you check first:

1. `nvidia-smi topo -m` to see whether every GPU pair reports `NV18` or a slower path such as `SYS` or `PIX`.
2. `nvidia-smi nvlink --status` (not verified here) to list which links are up or down on each GPU.
3. `nvidia-smi nvlink --errorcounters` to see CRC and replay errors on the links that are down or flapping.
4. `systemctl status nvidia-fabricmanager` to check that the daemon is running.
5. `dmesg -T | grep Xid` to look for Xid 74 lines that name a link.

What the output tells you: if Fabric Manager is inactive, the switch fabric is not programmed, and every link is down for peer-to-peer use. Start over at the Fabric Manager check in part 6.3. If Fabric Manager is active and the topology shows `NV18` for most pairs, the missing links are isolated. Check whether both ends of a missing link show errors. Errors on both ends of one link point to the link or its cable path. Errors on one side only point to the GPU on that side. If the logs show Xid 74 for one link, the rule from section 3.2 applies: compare both peer GPUs before you act.

The fix: if Fabric Manager is down, check the version match, start the service, and recheck `nvidia-smi topo -m`. If the fault is on one link, cordon the node, collect the evidence with `nvsm health` from the BCM head node, and send the baseboard or GPU to the vendor for an RMA. Do not return the node to service until the topology shows `NV18` for every pair and `dcgmi diag -r 2` passes.

#### Case 2: Fabric Manager not running, and a multi-GPU job fails to initialize

Situation: a PyTorch job across all eight GPUs fails in its first seconds with a peer-to-peer initialization error. Single-GPU jobs on the same node work. The node rebooted an hour ago.

What you check first:

1. `systemctl status nvidia-fabricmanager` to see whether the service is active, failed or inactive.
2. `dpkg -l | grep -E 'nvidia-driver|nvidia-fabricmanager'` to compare the driver and Fabric Manager versions.
3. `journalctl -u nvidia-fabricmanager -b` (not verified here) to read the startup messages from this boot.
4. `systemd-analyze critical-chain kubelet.service` to see whether `kubelet` started before Fabric Manager finished.
5. `nvidia-smi topo -m` to confirm the topology after the service is up.

What the output tells you: a service that is `failed` right after boot usually means a version mismatch. Fabric Manager exits at startup when its version differs from the driver. A service that is `active` but started after `kubelet` in the critical chain means the boot race from section 1.2 happened. The job then started on a fabric that was still being wired. A job that fails while the service is active points to something else, such as a stale NCCL environment or a broken device node.

The fix: install a Fabric Manager package that matches the driver exactly, lock both packages, and run `systemctl enable --now nvidia-fabricmanager`. Add the `After=` and `Wants=` drop-ins to `containerd` and `kubelet`, then reboot once to confirm the order. Run the benchmark ladder from section 4.2 before the node takes work again.

#### Case 3: `dcgmi diag` fails

Situation: after a driver upgrade, `dcgmi diag -r 3` fails on `gpu-node-09` in the maintenance window. The output shows a failure on the memory test and the stress test is skipped.

What you check first:

1. `dcgmi diag -r 1` to confirm the driver, NVML and device nodes are healthy. Level 1 is the quick check.
2. `dcgmi discovery --list --all` to confirm that DCGM sees every GPU, and to spot one marked with a last known state.
3. `nvidia-smi -i 0 -q -d ECC,ROW_REMAPPER` to read the counters for the GPU that failed the memory test.
4. `dmesg -T | grep Xid` to look for Xid 48, 63 or 64 in the window of the test run.

What the output tells you: if level 1 fails, the problem is in the software layer. Check the driver version and the device nodes before you blame the hardware. If level 1 passes and level 3 fails on memory with the stress test skipped, the memory of that GPU failed under load. Section 3.1 says to RMA the GPU right away. If the ECC counters show a DBE, or the log shows Xid 48 or 64, treat the card as Tier 3. A DBE above zero is a drain and RMA case regardless of the test history.

The fix: keep the node cordoned. Do not return it to service after a level 3 memory failure. Record the run output, collect the evidence, and send the GPU for an RMA. After a fix, run `dcgmi diag -r 3` again and wait for a PASS before you uncordon the node.

#### Case 4: ECC errors and a row remap that is pending

Situation: a weekly alert says the single-bit error count on GPU 0 rose from 4 to 9. `nvidia-smi` shows `Pending: Yes` under the row remapper, and the job on that GPU has not failed yet.

What you check first:

1. `nvidia-smi -i 0 -q -d ECC,PAGE_RETIREMENT,ROW_REMAPPER` to read the volatile and aggregate counters, the page retirement state and the row remapper state together.
2. `nvidia-smi -i 0 -q -d ROW_REMAPPER` alone, to read the bank histogram and check `Remapping Failure Occurred`.
3. `nvidia-smi -i 0 -q -d ECC` for the double-bit counters.
4. `dcgmi diag -r 1` to confirm that the GPU is still healthy at the software level.
5. Check the job list on the node to confirm the GPU is idle before any reset.

What the output tells you: `Pending: Yes` means a row remap is waiting to take effect. The source describes it as a remap that is waiting to happen. A reset on an idle GPU is the usual way to apply it, and this step is not verified on this book's hardware. A DBE above zero is the Tier 3 case, and the node drains right away. `Remapping Failure Occurred: Yes` means the spare rows ran out, which is Xid 64 and an RMA case. A rising SBE count with the histogram still mostly in the Max bucket is a watch-and-track case, and you check the temperature trend next.

The fix: if the card shows a DBE or a failed remap, cordon and drain, flag the checkpoints from that window, and RMA. If the card shows only SBEs and a pending remap, cordon and drain the node, confirm no process holds the device, and run `nvidia-smi --gpu-reset -i 0` on the idle GPU. Then check that `Pending` is `No`, run `dcgmi diag -r 3`, and return the node. Correlate the SBE delta with temperature over 30 days before you order any part.

#### Case 5: XID 79, GPU fell off the bus

Situation: a 4-GPU training job died at 14:22. `nvidia-smi` hangs for a few seconds, then lists three GPUs instead of four. The kernel log shows Xid 79.

What you check first:

1. `dmesg -T | grep Xid` to read the sequence of Xid lines in the minutes before the crash, not only the last one.
2. `lspci | grep -i nvidia` (not verified here) to see whether the PCIe device for the missing GPU still appears on the bus.
3. `dcgmi discovery --list --all` to confirm which GPU DCGM marks as missing.
4. `journalctl -k | grep -i RmInitAdapter` (not verified here) to see whether the driver tried and failed to start the adapter again.

What the output tells you: a Tier 1 Xid 92 or 45 just before the Xid 79 suggests a precursor. The GPU was failing for some time before the bus dropped. If `lspci` no longer lists the device, the card has dropped off the PCIe bus, and a software reset will not bring it back. If `lspci` still lists the device but the driver does not use it, the problem may be a driver state issue, and a rescan may help. Either way, the node is a Tier 3 node until a diagnostic passes.

The fix: cordon the node and drain it so the other jobs move away. Flag the checkpoints written in the fault window as untrusted. The source describes a PCIe remove and rescan through sysfs as a recovery step. The commands are `echo 1 > /sys/bus/pci/devices/<address>/remove` and `echo 1 > /sys/bus/pci/rescan` (not verified here). Run them only with the vendor or the team runbook, and only on an idle node. If the GPU comes back, run `dcgmi diag -r 3` and wait for PASS before you uncordon the node. If the GPU does not come back, send it for an RMA.

#### Case 6: Drain a GPU node from Slurm or Kubernetes and return it to the vendor

Situation: `gpu-node-14` logged Xid 48 during training. The on-call engineer has decided to take the node out of service and send the failed GPU or baseboard back to the vendor.

What you check first:

1. `kubectl get node gpu-node-14` and `kubectl get pods -A -o wide --field-selector spec.nodeName=gpu-node-14` to see which pods still run on the node (Kubernetes).
2. `sinfo -R` and `scontrol show node gpu-node-14` (not verified here) to see the Slurm state and any reason text (Slurm).
3. `nvsm health -n gpu-node-14` from the BCM head node, or `sudo nvsm dump health` on the host, to collect the health archive for the vendor (source: BCM 11 manual).
4. `dcgmi diag -r 1` on the node to record the state before the drain.

What the output tells you: the pod list shows which workloads must move. The Slurm reason text is what the other engineers read, so it must name the fault. The health archive is the evidence the vendor needs to choose between an SXM GPU RMA and a full baseboard RMA, as section 1.2 explains. Check the checkpoint list for the jobs that ran on this node in the fault window.

The fix: in Kubernetes, run `kubectl cordon gpu-node-14`, then `kubectl drain gpu-node-14 --ignore-daemonsets --delete-emptydir-data` (not verified here). In Slurm, drain the node with a reason, for example `scontrol update NodeName=gpu-node-14 State=DRAIN Reason="Xid 48 - RMA"` (not verified here). Flag the checkpoints from the fault window. Open the RMA with the vendor using the health archive. When the part comes back, run `dcgmi diag -r 3`, wait for PASS, and then uncordon or resume the node. Record the diagnostic output with the ticket, so the next failure has a baseline.

### Checkpoint questions (20)

<details>
<summary>**1. How does DCGM's embedded host engine differ from the standalone nv-hostengine, and why shouldn't you run two independent host engines polling the same GPUs?**</summary>

In embedded mode, which is the default for the exporter on port 9400, `libdcgm` runs inside the exporter process. In standalone mode, `nvidia-dcgm.service` runs `/usr/bin/nv-hostengine` on default remote port 5555 to serve CLI and remote clients. Running both independently without `--remote-hostengine-info` duplicates driver polling for the same fields.
</details>

<details>
<summary>**2. How does DCGM multiplex field watches across multiple clients, and what are the exporter's default collection interval and Xid window size?**</summary>

DCGM collects one shared stream per entity-field pair at the shortest requested interval. When two clients ask for GPU 0 power at 5-second and 1-second intervals, DCGM collects at 1 second and serves both from the shared cache. By default, the exporter uses a 30,000 ms collection interval and a 300,000 ms `--xid-count-window-size` so short Xid or throttle events between scrapes are not missed.
</details>

<details>
<summary>**3. What happens in DCGM 4.5+ with driver 590+ when a GPU detaches at runtime, and how do you prevent a missing GPU from going unnoticed?**</summary>

When a GPU detaches, DCGM removes it from active groups, drops its watches, and stops reporting health incidents for that GPU. That behavior makes a detached GPU look quiet. Pair DCGM alerts with a GPU count check on `DCGM_FI_DEV_GPU_UTIL` and run `dcgmi discovery --list --all` to spot inactive GPUs marked with last-known status.
</details>

<details>
<summary>**4. Summarize the four diagnostic levels of dcgmi diag and state when each is used.**</summary>

Level 1 runs in seconds as a non-invasive software and deployment check for daily readiness probes. Level 2 runs in roughly 2 minutes for deployment plus basic hardware and memory integration checks. Level 3 runs in roughly 15 minutes as an invasive hardware and stress suite covering memory, PCIe, power, and thermals. Level 3 is the mandatory Known-Good Validation gate before returning a repaired or Tier 3 Xid GPU to production, while Level 4 is an extended burn-in test for new cluster acceptance.
</details>

<details>
<summary>**5. Contrast Single-Bit (SBE) and Double-Bit (DBE) ECC memory errors, and explain the difference between Volatile and Aggregate ECC counters.**</summary>

An SBE is a correctable 1-bit flip that hardware detects and fixes on the fly without crashing the job. A DBE is an uncorrectable 2-bit flip that cannot be reconstructed by ECC math, raising Tier 3 Xid 48 and halting execution. Volatile counters reset on GPU reset or reboot, whereas Aggregate counters persist across reboots in the GPU's non-volatile infoROM.
</details>

<details>
<summary>**6. If a GPU's weekly SBE delta climbs from 3 to 8 (+167%), why must you correlate aggregate SBEs with GPU temperature before ordering an RMA?**</summary>

Elevated temperature physically increases DRAM and HBM capacitor bit-flip rates. A strong positive correlation of 0.81 proves the rising SBE rate is environmentally driven by heat. Fixing cooling or lowering power via `nvidia-smi -pl` restores the SBE delta to 1 or 2 per day without replacing hardware, whereas an uncorrelated climb at 0.09 indicates progressive silicon degradation requiring a preventive RMA.
</details>

<details>
<summary>**7. How does the Ampere, Hopper, and Blackwell Hardware Row Remapper differ from legacy Page Retirement, and how do you read its 640-bank histogram?**</summary>

Legacy Page Retirement blacklists memory pages in software, slightly shrinking usable memory capacity. The Hardware Row Remapper remaps a degraded HBM row to a spare row inside the same HBM bank in hardware via Xid 63 without reducing usable capacity. Summing the five availability buckets gives 640 total banks, where 630 banks in the Max bucket still have full spare capacity and no remapping failure has occurred.
</details>

<details>
<summary>**8. What is the operational difference between Xid 63 and Xid 64?**</summary>

Xid 63 is a Tier 1 informational event logged when the GPU records a routine page retirement or row remap after a correctable ECC event. Xid 64 is a Tier 3 fatal hardware failure logged when the row remapper or page retirement mechanism fails or exhausts spare rows. When Xid 64 fires and `DCGM_FI_DEV_ROW_REMAP_FAILURE` equals 1, drain the node immediately and RMA the GPU.
</details>

<details>
<summary>**9. List the Xid codes in Tier 1, Tier 2, and Tier 3 of the triage framework, and state the response rule for each tier.**</summary>

Tier 1 covers informational and self-healing events where the GPU keeps running; log and track weekly rate trends and schedule preventive maintenance if the rate triples week-over-week. Tier 2 covers process-recoverable faults; restart the affected pod, and escalate to the highest tier if the same GPU repeats the same code across unrelated applications. Tier 3 covers unrecoverable GPU hardware failures; page on-call, cordon and drain the node immediately, flag running job outputs, and run diagnostics or RMA.
</details>

<details>
<summary>**10. Why does Xid 45 appear in dmesg, and how did the Xid 92 to 45 to 79 cascade unfold?**</summary>

Xid 45 is logged when the driver tears down a context after an earlier fault, so it is always a downstream symptom and never the root cause. In the incident, Xid 92 fired first after six hours of accelerating SBEs. Six seconds later Xid 45 logged the preemptive context cleanup, and five seconds after that Xid 79 reported that the GPU had fallen off the bus.
</details>

<details>
<summary>**11. Contrast Xid 79, Xid 94, and Xid 95.**</summary>

Xid 79 is a Tier 3 fault where the GPU fell off the PCIe bus and no longer appears in `lspci`. Xid 94 is a Tier 2 contained uncorrectable ECC error where hardware isolated the fault to a single application, so only that application must be restarted while the GPU stays on the bus. Xid 95 is a Tier 3 uncontained ECC error where hardware could not isolate the blast radius, requiring immediate node drain and output invalidation just like Xid 48.
</details>

<details>
<summary>**12. What is the difference between Xid 62 and Xid 119 or 120?**</summary>

Xid 62 is an internal PMU microcontroller halt that requires a GPU reset and support escalation. In contrast, GPU System Processor firmware errors are reported as Xid 119 and Xid 120.
</details>

<details>
<summary>**13. How do you triage an Xid 31 storm on a production node?**</summary>

First, check if the node is part of a multi-node MPI or NCCL job that is now stalled. Second, recognize Xid 31 as a GPU memory page fault caused by an application out-of-bounds pointer bug. Third, extract the offending host PID from `dmesg` and map it to the Kubernetes pod or Slurm job. Fourth, terminate the offending pod and have the developer run `compute-sanitizer --tool=memcheck` to locate the faulting source line.
</details>

<details>
<summary>**14. When nvidia-smi reports 0 MiB total memory on an 81,920 MiB A100, what are the top two configuration root causes before suspecting hardware?**</summary>

The most common cause is the MIG zero-instance trap, where MIG mode is enabled on the GPU but zero GPU Instances have been created, leaving zero allocatable memory on the parent device. The second cause is a driver and library mismatch where user-space `libnvidia-ml.so` does not match the host kernel module `nvidia.ko`.
</details>

<details>
<summary>**15. What causes the "Ghost OOM on MPS" where Container A crashes with CUDA out of memory while nvidia-smi shows only 10 GB of 40 GB used?**</summary>

Under MPS, all clients share a single GPU context. A per-client memory cap set via `CUDA_MPS_PINNED_DEVICE_MEM_LIMIT` can reject Container A's allocation at 10 GB even when 30 GB of physical HBM is free. Migrating to MIG provides hardware-enforced memory controller partitioning.
</details>

<details>
<summary>**16. How do you recover a GPU after Xid 79 without rebooting the host, and what gate must pass before uncordoning?**</summary>

After cordoning and draining the node, remove the PCIe device node and trigger a bus rescan via sysfs. Verify the GPU re-enumerates in `lspci -vvv` at full Gen4 or Gen5 x16 link speed and width rather than down-training. Finally, reload the driver if needed and require `dcgmi diag -r 3` to pass all stages before uncordoning.
</details>

<details>
<summary>**17. How do asymmetric NVLink error counters isolate which of two GPUs caused an Xid 74 link-down?**</summary>

Inspecting `dcgmi nvlink -e` on both ends of the failed link between GPU 2 and GPU 3 showed 184,213 CRC errors and 92,104 replay errors on GPU 2 versus 0 errors on GPU 3. Because GPU 3 accumulated zero errors before going down, GPU 3 is healthy and the physical fault is isolated to GPU 2's NVLink transceiver or baseboard trace.
</details>

<details>
<summary>**18. What is the exact 4-step command sequence to safely drain a GPU node and unload NVIDIA kernel modules for a live driver upgrade?**</summary>

First, cordon the node with `kubectl cordon`. Second, poll `dcgmi dmon -e 203 -c 1` until aggregate GPU utilization across all GPUs on the node equals 0%. Third, stop `nvidia-dcgm-exporter` and `nvidia-dcgm` to release open device descriptors. Fourth, run `rmmod nvidia_uvm nvidia_drm nvidia_modeset nvidia`.
</details>

<details>
<summary>**19. Why is GPU Utilization > 80% a bad cluster SLI, and what five SLIs and SLOs should replace it?**</summary>

Utilization is a hardware counter rather than a business outcome; a GPU stuck in a spin-loop or heavy memory stall reports 80% to 100% utilization while completing zero work. A better set is five SLIs: GPU Availability at 99.0%, All GPUs Healthy at 98.0%, Job Completion Rate at 99.5%, sustained Training Throughput at p50 of 2,000 samples/sec and p99 of 1,900 samples/sec, and bounded All-Reduce collective latency.
</details>

<details>
<summary>**20. Walk through the monthly error-budget calculation for a 99.0% GPU availability SLO, and state what happens when downtime reaches 6.0 hours.**</summary>

Over a 730-hour month, a 99.0% availability SLO provides 7.3 hours per month of error budget. After 1.5 hours for a firmware upgrade, 2.0 hours for a GPU failure, 2.0 hours for network maintenance, and 0.5 hours for a thermal incident, 6.0 hours are used. Only 1.3 hours remain, which triggers an immediate freeze on non-emergency deployments and upgrades until the next month.
</details>
