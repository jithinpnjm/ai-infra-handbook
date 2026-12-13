---
id: "tr-gpu-09"
title: "NCCL, GPUDirect and pod networking"
sidebar_label: "9. NCCL, GPUDirect and pod networking"
sidebar_position: 9
description: "A study chapter on how GPUs talk to each other across nodes: NCCL topology and transports, nccl-tests, NCCL debugging, GPUDirect RDMA and Storage, an AI networking troubleshooting playbook, secondary pod networks with Multus and SR-IOV, and the NVIDIA Network Operator."
---

# NCCL, GPUDirect and pod networking

Picture a training job that uses 16 GPUs across two servers. The GPUs do the math well, but every step waits for the network. The job is slow, and nothing in the logs says why. This chapter teaches you how to find out why.

Multi-GPU training depends on a few layers working together. NCCL (NVIDIA Collective Communications Library) moves data between GPUs in collective steps, such as AllReduce, where every GPU must take part before any GPU can continue. GPUDirect lets the network card and the storage drive reach GPU memory without a copy through host RAM. Kubernetes then has to give each Pod a second network interface, and the GPU operator stack has to install the right drivers on every node.

The chapter follows that path from the bottom up. It starts with how NCCL sees the hardware and chooses a transport. It then shows how to measure the result with nccl-tests, and how to debug a hang or a timeout. Next come GPUDirect RDMA and GPUDirect Storage, followed by a playbook for working through a network incident one layer at a time. The last two parts cover how Kubernetes attaches secondary networks to a Pod, and how the NVIDIA Network Operator installs the driver stack that makes it work.

The chapter is long, and you do not need to read it in one sitting. Each part stands on its own, and each part ends with checkpoint questions so you can test yourself. The console practice section at the end gives six short incident cases.

Each part begins with a short section called Basics before you start. Read it first if a term feels new. Every term is defined the first time it appears.

## Chapter map

- Part 6.28 covers NCCL topology, channels, transports and environment variables.
- Part 6.29 covers nccl-tests and fabric benchmarking.
- Part 6.30 covers NCCL debugging: hangs, timeouts and errors.
- Part 6.31 covers GPUDirect RDMA and GPUDirect Storage.
- Part 6.32 covers the AI networking troubleshooting playbook.
- Part 6.33 covers secondary networks: Multus, the SR-IOV device plugin and the RDMA device plugin.
- Part 6.34 covers the NVIDIA Network Operator.
- The console troubleshooting practice section gives six incident cases.

## 6.28 NCCL topology, channels, transports and environment variables

### Basics before you start

In simple words, NCCL is the library that GPUs use to talk to each other. Training jobs use it to share gradients, the numbers that tell each GPU how to update the model. Such a shared step is called a collective. The most common one is AllReduce, where every GPU ends up with the sum of what all the GPUs held.

Before NCCL can move data, it has to learn the shape of the machine. A server has GPUs, network cards (NICs), switches and CPU sockets. Some of these parts sit close together. Others sit far apart. NCCL builds a map of these parts once, when the job starts. Then it picks a route for every transfer.

A few terms come up again and again in this part.

- Socket. One CPU chip on the server board. A dual-socket server has two CPU chips.
- NUMA node. The memory and CPU cores that sit close to one socket. Each socket usually has its own NUMA node number.
- PCIe. The bus that connects GPUs and NICs to the CPU. Devices on the same PCIe switch can talk to each other without going through the CPU.
- NVLink. A fast link between GPUs. It is much faster than PCIe.
- NVSwitch. A switch chip that links many GPUs with NVLink in one server.
- NIC or HCA. A network card. HCA is the name used for InfiniBand cards. The card is often called a rail when each GPU has its own card.
- RDMA. Remote direct memory access. A NIC moves data into or out of another machine's memory without the CPU copying each byte.
- Topology. The shape of the links. It says which device is near which device.
- Channel. One parallel lane that NCCL uses to split a collective. Each channel uses one thread block on a GPU.
- SM (Streaming Multiprocessor). A compute unit inside a GPU. Channels take SMs away from model math.
- Transport. The method NCCL uses to move bytes on one link, such as NVLink, shared memory or the network.
- Environment variable. A setting that you put in the shell or in a job manifest. NCCL reads it when the job starts.

A small example shows why this matters. Two GPUs share an NVLink bridge. A third GPU sits on the other CPU socket. If a job pairs the first GPU with the third, every transfer crosses the slow link between the sockets. The code is the same. Only the placement changed, and the job runs much slower.

### 1. NCCL topology discovery, path cost scoring and XML graph overrides

This section covers how NCCL builds its map. It also covers how you read the map, and how you correct it when a virtual machine or an OEM server shows the wrong picture.

#### 1.1 Logical GPU indices versus physical locality

Picture a launch script that pairs adjacent device indices in round-robin order. On paper the pairing looks tidy. GPU runtimes number accelerators from zero, but that number says nothing about how close two accelerators sit. Enumeration order can shift after a BIOS update, a PCIe bus scan, or a motherboard replacement. When that happens, the script can map high-volume collective rings across a slow inter-socket CPU link.

A launch script like that is easy to write and hard to debug, because nothing in it looks wrong. The bug lives in the assumption that numbers and distances match. Once you understand that the numbering is only a label, you can stop trusting it and start measuring instead.

NCCL does not trust the numbering. To make routing decisions that do not depend on luck, it inspects seven hardware attributes during `ncclCommInitRank`. PyTorch calls that function once, inside `torch.distributed.init_process_group`. NCCL starts by asking NVML (the NVIDIA management library) for each GPU's UUID and compute capability. Next it walks sysfs, the Linux view of devices, to map the PCIe bridge tree and to check whether PCIe Access Control Services (ACS) is enabled. It then asks NVML about direct NVLink, NVSwitch, and NVLink-C2C connections. The fourth check reads sysfs for network adapter locality and link rates, and the fifth reads the CPU socket and NUMA node core bitmasks. Sixth, NCCL checks whether peer-to-peer BAR1 and GPUDirect RDMA transfers are supported. BAR1 is the GPU memory window that other devices can reach. Last, it exchanges fabric reachability across ranks over the bootstrap TCP store, and uses that to build rail-aligned rings and trees. A rank is one process that owns one GPU. A bootstrap store is the small TCP service the ranks use to find each other at start-up.

Think of NCCL as a new driver arriving in a strange city. It does not rely on a street sign that might be out of date. It checks the map, the traffic lights and the road surface itself. Each of the seven checks answers one question about a piece of the machine, and together they answer the question that matters for routing: which GPUs can reach each other cheaply, and through which card.

The checks also explain why a topology can look wrong only on some servers. A check that reads sysfs depends on what the kernel exposes. A check that asks NVML depends on the driver. When a virtual machine hides part of the PCIe tree, the first check still succeeds but returns a flattened answer, and NCCL then reasons from that answer.

| Hardware attribute inspected | Discovery interface | Key hardware values and capabilities recorded |
|---|---|---|
| 1. GPU UUID and compute capability | NVML | `sm="80"` for A100, `sm="90"` for H100/H200, `sm="100"` for Blackwell B200/GB200 |
| 2. PCIe BDF address and bridge tree | `/sys/class/pci_bus/`, `/sys/devices/pci*` | PCIe Gen4 `31.5 GB/s` vs Gen5 `64 GB/s` per x16 direction, switch `class="0x060400"`, PCIe ACS state |
| 3. Direct GPU interconnects | NVML (`nvidia-smi nvlink -s`) | Point-to-point bridges (`NV4`), 8-GPU HGX/DGX NVSwitch (`NV12` on A100 `600 GB/s`, `NV18` on H100 `900 GB/s` with `3.6 TB/s` bisection, `NV18` on B200 `1.8 TB/s`), `900 GB/s` NVLink-C2C (`GH200` `608 GB`, `GB200`), 72-GPU NVL72 (`~130 TB/s`) |
| 4. NIC / HCA locality and link rate | `/sys/class/infiniband/`, `/sys/class/net/` | Maps `mlx5_0..mlx5_7` `400 Gb/s` NDR or `800 Gb/s` XDR ports to their nearest PCIe switch |
| 5. CPU socket and NUMA affinity | sysfs NUMA topology | `numaid="0"`, `numaid="1"`, and local CPU core bitmasks (`0-31` or `0-63`) |
| 6. P2P and GPUDirect RDMA viability | NVIDIA driver plus `nvidia-peermem` or DMA-BUF | Sets `gdr="1"` when GPU BAR1 physical pages can map directly to `mlx5_core` |
| 7. Inter-node fabric reachability | Bootstrap TCP store | Connects rail-aligned rings and trees across multi-node servers |

Each row in the table is one of the seven checks. The last column lists what NCCL records from that check. It is the first place to look when a topology looks wrong.

Read the table as a checklist of questions. The first column names the attribute, the second names the interface that answers, and the third lists what NCCL writes down. When a job looks slow, compare the third column with what your own node reports. A mismatch in any row is a clue, and it is cheaper to find than a guessed tuning change.

#### 1.2 The seven NCCL topology path levels (LOC through SYS)

Picture a two-GPU job that runs fine on one machine and then slows down after a reboot. The slowdown is not in the code. The scheduler simply placed the two GPUs on different CPU sockets. To explain that difference to a planner, NCCL needs a way to say how far apart two devices are.

A collective planner needs a way to measure distance. Without one, it cannot tell whether two devices share a dedicated PCIe switch or sit on opposite CPU sockets. Both `nvidia-smi topo -m` and the internal NCCL graph solver (`ncclTopoGetSystem` and `ncclTopoComputePaths`) solve this problem. They sort every GPU-to-GPU and GPU-to-NIC path into seven ordered distance tiers. Each hop gets a bandwidth-weighted cost, so the graph search always prefers edges that are cheap and fast. Read the cost chain from left to right, where each tier costs more than the one before it:

```text
Cost(LOC) < Cost(NVL) < Cost(C2C) < Cost(PIX) < Cost(PXB) < Cost(PHB) < Cost(SYS)
```

Think of the tiers as distances on a map. Same-device loopback is the shortest trip. A direct NVLink bridge is a short walk across the street. A PCIe switch is a trip through one building, and a host bridge is a trip out of the building to the lobby. A socket crossing is the long drive between two cities. The cost numbers only encode that ordering, so a planner always prefers the short trip when two options exist.

The diagram below shows a two-socket server, with its GPUs, NICs, and the links between them.

```mermaid
flowchart TB
    subgraph S0["CPU Socket 0 (NUMA 0, Cores 0-63)"]
        direction TB
        RC0["PCIe Root Complex 0 (PHB)<br/>Host Bridge on Socket 0"]
        SW0["PCIe Switch 0 (PIX)<br/>busid 0000:01:00.0"]
        SW1["PCIe Switch 1 (PXB across SW0-SW1)<br/>busid 0000:02:00.0"]
        G0["GPU 0 (Rank 0)<br/>NV4 peer to GPU 1"]
        G1["GPU 1 (Rank 1)<br/>NV4 peer to GPU 0"]
        N0["NIC 0 (mlx5_0, 400G)<br/>PIX to GPU 0/1"]
        RC0 --> SW0 & SW1
        SW0 --> G0 & G1 & N0
        G0 <-->|"NVL (NV4/NV18: 900-1800 GB/s)"| G1
    end
    subgraph S1["CPU Socket 1 (NUMA 1, Cores 64-127)"]
        direction TB
        RC1["PCIe Root Complex 1 (PHB)<br/>Host Bridge on Socket 1"]
        SW2["PCIe Switch 2 (PIX)<br/>busid 0000:81:00.0"]
        G2["GPU 2 (Rank 2)<br/>NV4 peer to GPU 3"]
        G3["GPU 3 (Rank 3)<br/>NV4 peer to GPU 2"]
        N1["NIC 1 (mlx5_1, 400G)<br/>PIX to GPU 2/3"]
        RC1 --> SW2
        SW2 --> G2 & G3 & N1
        G2 <-->|"NVL (NV4/NV18: 900-1800 GB/s)"| G3
    end
    RC0 <-->|"SYS: UPI / Infinity Fabric (~28 GB/s, 17.86 ms / 500 MB)"| RC1
```

The table below lists the tokens you will see for each tier, with typical bandwidth, latency, and whether GPUDirect can be used on that path.

| Path token (`nvidia-smi` / NCCL) | Rank / model cost | Typical unidirectional BW | Typical hop latency | Physical path traversal | GPUDirect P2P / RDMA (`GDR`) viability |
|---|---|---|---|---|---|
| `X` / `LOC` | Rank `0` (cost `0`) | `~3,000 GB/s` (HBM3) | `~0.1 µs` | Self (loopback on the same GPU device) | Native on-device memory |
| `NV#` (`NV4`, `NV12`, `NV18`) / `NVL` | Rank `1` (cost `10`) | `600–1,800 GB/s` (bidir) | `~0.5 µs` (`under 1 µs` on NVL72) | Direct NVLink bridges or NVSwitch fabric (`A100` `600 GB/s`, `H100` `900 GB/s`, `B200` `1,800 GB/s`) | Ideal direct GPU P2P (`CUDA IPC` / `cuMem` / `NVLS`) |
| `C2C` | Rank `2` (cost `15`) | `900 GB/s` (bidir) | `~0.6 µs` | Coherent NVLink-C2C chip-to-chip link (`Grace Hopper GH200` / `Grace Blackwell GB200`) | Coherent CPU-GPU memory extension and P2P |
| `PIX` | Rank `3` (cost `30`) | `~31.5–64 GB/s` (Gen4/5 x16) | `~1.2 µs` | Traverses at most **one** PCIe switch or bridge (`class="0x060400"`, ACS disabled) | **Gold standard** for `GPU <-> NIC` GPUDirect RDMA (`Rail 1..8`) |
| `PXB` | Rank `4` (cost `50`) | `~28–48 GB/s` | `~1.8 µs` | Traverses **multiple** cascaded PCIe switches without crossing the CPU host bridge | Viable for P2P and GPUDirect RDMA (`NCCL_NET_GDR_LEVEL=PXB`) |
| `PHB` | Rank `5` (cost `80`) | `~16–32 GB/s` | `~3.0 µs` | Traverses the CPU PCIe host bridge or root complex within a single NUMA socket | Hairpins through the CPU root complex; GDR disabled by default |
| `SYS` | Rank `6` (cost `200`) | `~12–28 GB/s` | `~8.0+ µs` | Crosses both PCIe and the inter-socket NUMA link (`Intel UPI` / `AMD Infinity Fabric`) | **Severe bottleneck** (`32.14x` slower than `NVL`); P2P and GDR disabled by default |

The most useful row to know is `PIX`, the gold standard for a GPU and NIC that share one switch. `SYS` is the row to avoid, since it crosses the inter-socket link on every hop.

Start with the `PIX` row when you read a matrix for the first time. Its meaning is simple: the GPU and the NIC share one switch, and no CPU is in the path. That shared switch is the reason GPUDirect RDMA works well on this link. When you see `PIX` between a GPU and the NIC that carries its rail, you can stop worrying about that pair.

A real matrix makes the tiers easier to picture. The output below comes from a dual-socket server with four GPUs. It has two NV4 pairs and one high-speed NIC attached to Socket 0.

```text
$ nvidia-smi topo -m
        GPU0    GPU1    GPU2    GPU3    NIC0    CPU Affinity    NUMA Affinity
GPU0     X      NV4     SYS     SYS     PIX     0-31            0
GPU1    NV4      X      SYS     SYS     SYS     0-31            0
GPU2    SYS     SYS      X      NV4     SYS     32-63           1
GPU3    SYS     SYS     NV4      X      SYS     32-63           1
NIC0    PIX     SYS     SYS     SYS      X

Key timing and utilization takeaways from this 4-GPU matrix:
1. GPU0 <-> GPU1 and GPU2 <-> GPU3 are NV4 (NVL at 900 GB/s):
   500 MB (0.5 GB) transfer = 0.5 GB / 900 GB/s = 0.000556 s = 0.56 ms
2. GPU0 <-> GPU2 and GPU1 <-> GPU3 are SYS (PCIe + UPI at ~28 GB/s):
   500 MB (0.5 GB) transfer = 0.5 GB / 28 GB/s = 0.017857 s = 17.86 ms (~18 ms, 32.14x slower)
3. Hierarchical topology-aware routing + overlap in Nsight Systems (ASP Table 4-2):
   Reduces within {GPU0, GPU1} and {GPU2, GPU3} over NVLink, exchanges one shard across SYS,
   and broadcasts back over NVLink. Raises SM busy from 60% to 90% and cuts step time from 100.0 ms to 70.0 ms (30.0% faster).
```

Read the matrix as a map of distances. GPU 0 and GPU 1 share an NV4 link. A 500 MB transfer between them takes 0.56 ms. GPU 0 and GPU 2 sit on opposite sockets and cross SYS. The same 500 MB then takes about 18 ms, which is 32.14 times slower.

Reading the matrix works the same way as reading a bus map. Find the row for the device you care about, then follow the column to the other device. The label tells you how many boundaries lie between them. Once you learn the common labels, a long matrix becomes a quick scan rather than a puzzle.

That gap changes how a job should be placed. If a two-GPU job lands on GPU 1 and GPU 2, or a four-GPU job forms a flat ring across the sockets, every step waits on the slow SYS link. NCCL responds differently when it detects two fast NVLink islands joined by a slow SYS bridge. Its hierarchical algorithm reduces inside each local pair first. Only one leader per pair then sends a reduced shard across the slower inter-group link, and that leader broadcasts the result back over NVLink. In Nsight Systems, you see this as separate intra-group and inter-group CUDA kernels that keep the compute units busy. Nsight Systems is the NVIDIA profiler that draws a timeline of GPU work.

That gap is also why placement matters as much as the code. The scheduler is the first place to look when a job lands on the wrong pair. A small change to the GPU list in the launch command can move a slow pair onto a fast one, and the training code does not need to change at all.

A simple habit helps here. Before you touch any tuning knob, search the matrix for `SYS` entries. If you find them, decide whether the job really needs those GPUs together. Only after that question has an answer should you change channel counts or buffer sizes.

#### 1.3 Inspecting and overriding topologies with `NCCL_TOPO_DUMP_FILE` and `NCCL_TOPO_FILE`

Virtual machines and complex servers are where this breaks most often. In virtualized clouds, SR-IOV guests, or multi-root OEM HGX servers, the hypervisor or broken ACPI tables can expose a flattened or scrambled PCIe tree. A hypervisor is the software that runs virtual machines. ACPI is the firmware table that describes the hardware to the operating system. NCCL then misreads which NIC shares a PCIe switch with a given GPU. It may pair GPU 0 with a remote NIC across the inter-socket UPI link. Or it may build rings that hairpin out to a spine switch. That misrouting saturates a bottleneck link, and the saturation triggers `ProcessGroupNCCL` watchdog timeouts on multi-node InfiniBand runs. The watchdog is the PyTorch timer that stops a collective that has not finished in time.

A virtual machine is a good example of why this matters. The hypervisor presents a simplified version of the PCIe tree, and the guest operating system trusts what it sees. If the simplified tree puts a remote card under the wrong bridge, NCCL inherits that mistake. The fix is not inside NCCL. It is in the description NCCL reads, which is why the override variables exist.

NCCL gives you two XML topology variables to diagnose and fix a broken hardware tree. XML is a text format that uses tags to describe nested parts. `NCCL_TOPO_DUMP_FILE` tells NCCL to write out the exact XML graph it built at the end of topology discovery. Dump a working node's XML first instead of writing one from scratch, because the parser expects specific CPU, PCIe, GPU, and NIC attributes.

A quick way to remember the pair is to think of a photocopier and a corrected master. The dump variable makes a copy of what NCCL currently believes. You then edit that copy so it matches the real wiring, and the file variable tells NCCL to use your corrected master instead of its own guess. The first step is always the copy, because the parser is strict about the attributes it expects.

`NCCL_TOPO_FILE` works in the other direction. It forces NCCL to load your corrected XML graph before it computes any paths. That override anchors each GPU and its local rail NIC under the same PCIe switch, so they score as `PIX`.

Once the corrected file is in place, check the result with the same matrix you used before. The GPU and its local rail NIC should now show `PIX`. If they still show `SYS`, the file did not anchor them under the same switch, and the next step is to read the XML again rather than to guess at more settings.

The block below lists both variables and the attributes the parser expects.

```text
NCCL XML topology environment variables and required schema attributes:
- NCCL_TOPO_DUMP_FILE=/tmp/nccl_topo_detected.xml
  Dumps the auto-discovered XML graph after topology discovery.
- NCCL_TOPO_FILE=/etc/nccl/topology.xml
  Overrides broken sysfs or VM bridge hierarchies on 32-node 400G IB runs.
- Required XML schema attributes:
  <system version="1">
  <cpu numaid="0" arch="x86_64" vendor="GenuineIntel" familyid="6" modelid="143">
  <pci busid="0000:01:00.0" class="0x060400" link_speed="32.0 GT/s PCIe" link_width="16">
  <gpu dev="0" sm="90" rank="0" gdr="1"/>
  <net name="mlx5_0" dev="0" speed="400000" (400G) or "800000" (800G) port="1" gdr="1"/>
```

Compare each attribute with what your own node reports before you rely on an override file.

Treat the schema block as a list of questions for your own node. Does the CPU record name the right NUMA node? Does each PCIe bridge carry a class and a link width that match the hardware? Does each network entry carry the speed of the port it describes? An answer of no to any of these is a reason to fix the file before the job starts.

### 2. NCCL channels, subrings, SM thread blocks and `NCCL_BUFFSIZE`

This section covers how NCCL splits one collective into parallel pieces. It also covers how much GPU compute and GPU memory those pieces cost.

#### 2.1 How channels map to subrings and GPU Streaming Multiprocessors (SMs)

A single CUDA thread block cannot saturate hundreds of gigabytes per second of NVLink bandwidth. A CUDA thread block is a small group of GPU threads that runs one piece of a kernel. It cannot drive eight parallel InfiniBand rails at line rate either. If NCCL used only one thread block, most physical links would sit idle while your step times dragged on. So NCCL splits each collective tensor across several independent execution pipelines, called **channels**, so that every link has work to do.

Think of a collective as a delivery job. One courier can carry only so much per trip, so a large order gets split among several couriers who leave at the same time. The channels are those couriers. More of them can move more data, but each one occupies a worker who would otherwise be busy with the model's own math.

Each active channel maps to one parallel subring or subtree. A subring is one of the rings that the collective builds across the GPUs. A subtree is one branch of a tree-shaped collective. Each channel launches one CUDA thread block per GPU inside `ncclDevKernel`. That block occupies one Streaming Multiprocessor while the collective kernel runs. Overlapping communication with the backward pass therefore trades compute SMs for communication SMs. The backward pass is the step where the model computes gradients.

Here is the trade-off in a concrete setting. Suppose you run PyTorch DDP (DistributedDataParallel, the standard data-parallel wrapper). An AllReduce runs on a background CUDA stream while `cuBLAS` matrix multiplications run on the default compute stream. A CUDA stream is a queue of GPU work. Each extra NCCL channel takes an SM away from the matrix math. Allocate too many channels and the step slows down.

The reverse is also possible. Registering user buffers persistently on NVSwitch fabrics lets the switch and copy engines move data straight from the user tensor, without SM-driven staging copies. Call `ncclCommRegister` on memory allocated with `ncclMemAlloc`, and you enable zero-copy NVLS transfers. NVLS is NVLink SHARP, the in-switch reduction feature. That optimization cuts the required channel count by three-quarters. The SM thread blocks it frees go back to model computation.

The block below works the arithmetic for an H100, which has 132 SMs.

```text
Channel-to-SM occupancy breakdown on an NVIDIA H100 (132 total SMs):
- 16 active channels (Channel 0..15):
  Launches 16 CUDA thread blocks = 12.12% of 132 SMs, leaving 116 SMs (87.88%) for compute.
- 32 active channels (aggressive NCCL_MAX_NCHANNELS=32):
  Launches 32 CUDA thread blocks = 24.24% of 132 SMs (32 / 132), starving overlapped GEMMs.
- Zero-copy user buffer registration (ncclCommRegister + ncclMemAlloc on NVLS):
  Drops required channels from 16 down to 4 channels (3.03% of 132 SMs), freeing 12 SM blocks.
```

The 32-channel line shows the cost. The collective takes twice as many SMs as the 16-channel setup, and the overlapped GEMMs (general matrix multiplications) lose compute. The zero-copy line shows the saving. It drops the count to 4 channels and frees 12 SM blocks.

Treat the channel count as an SM budget you spend carefully. Change it only when a profile shows that your links are underused.

A practical way to use this budget is to start from the default and change one knob at a time. Watch the step time and the SM occupancy after each change. If the links are not saturated and the compute kernels are waiting, the channel count is probably too high. If the links are idle during the collective, a higher count may help. The profile tells you which situation you are in.

#### 2.2 Controlling channel count and channel buffer memory (`NCCL_BUFFSIZE`)

When engineers raise channel counts or buffer sizes blindly across several process groups, jobs often crash with out-of-memory errors. A process group is a set of GPUs that work together on one kind of parallelism, such as data, tensor or pipeline parallel. Three environment variables control channel parallelism and per-channel staging memory. The variables `NCCL_MIN_NCHANNELS` and `NCCL_MAX_NCHANNELS` clamp how many channels NCCL allocates per communicator. A communicator is NCCL's object for one group of GPUs.

The out-of-memory failure is harder to spot than the slow step, because it appears at a different time. The channel buffers are allocated when the communicator is created, so the crash can come during startup or on the first large collective. The memory looks fine in a short test and then fails in the real run with more process groups alive.

The active channel count follows this rule. The automatic count is first capped at the maximum. If the result falls below the minimum, it is raised to the minimum.

```text
C_active = max(NCCL_MIN_NCHANNELS, min(NCCL_MAX_NCHANNELS, C_auto))
```

On NVSwitch systems, NCCL tunes C_auto on its own, based on topology and message size. A message size is the number of bytes in one collective call. Leave the bounds at their defaults unless a profile shows either under-used links or compute SMs starving during overlapped execution.

The formula is easier to trust once you see it on a page. The auto count is the number NCCL would pick by itself. The cap keeps it from growing past the maximum you set, and the floor keeps it from dropping below the minimum you need. Changing one bound changes only one side of the arithmetic, so you can predict the effect before you run the job.

The variable `NCCL_BUFFSIZE` sets the size in bytes of the internal FIFO communication buffer. A FIFO is a first-in, first-out queue. NCCL allocates that buffer in GPU HBM (high bandwidth memory, the GPU's main memory), once for each peer slot in each channel. A ring communicator gives every channel two peer buffer slots. Those two slots are the send neighbor and the receive neighbor on the ring. The total channel buffer HBM per communicator is therefore:

```text
Memory_channels = C_active x P_peers x NCCL_BUFFSIZE
  where P_peers = 2 for a ring communicator
```

The table works this formula for four configurations on an H100. Read across a row: the channel count, times 2 peer slots, times the buffer size gives the HBM each communicator reserves.

Notice how quickly the buffer column grows. Doubling the buffer size doubles the memory for the same channel count, and doubling the channels does the same. Only the zero-copy row breaks that pattern, because it lowers the channel count rather than raising it. This is the reason zero-copy registration is worth testing before you raise any buffer settings.

| Configuration scenario | Active channels (`C_active`) | `NCCL_BUFFSIZE` (bytes / MiB) | Peer slots (`P_peers`) | Total channel HBM per communicator | H100 (`132` SMs) SM blocks used (`%`) |
|---|---|---|---|---|---|
| Default 16-channel ring (`4 MiB` start) | `16` | `4,194,304 B` (`4.0 MiB`) | `2` | `134,217,728 B` (**`128.0 MiB`**) | `16` SMs (**`12.12%`**) |
| Clamped 8-channel ring (`8 MiB` tuned) | `8` (`MIN=4, MAX=8`) | `8,388,608 B` (`8.0 MiB`) | `2` | `134,217,728 B` (**`128.0 MiB`**) | `8` SMs (**`6.06%`**) |
| High-channel 32-channel ring (`16 MiB` aggressive) | `32` | `16,777,216 B` (`16.0 MiB`) | `2` | `1,073,741,824 B` (**`1,024.0 MiB` / `1.0 GiB`**) | `32` SMs (**`24.24%`**) |
| Zero-copy `ncclCommRegister` + `NVLS` | `4` (`16 -> 4` saved) | `4,194,304 B` (`4.0 MiB`) | `2` | `33,554,432 B` (**`32.0 MiB`**) | `4` SMs (**`3.03%`**, saves `12` SMs) |

The 8-channel row reserves the same 128.0 MiB as the default row, because the doubled buffer offsets the halved channel count. The 32-channel row reserves 1.0 GiB, which is eight times the default. The zero-copy row is the cheapest of the four, at 32.0 MiB and only 4 SMs.

For large, bandwidth-bound AllReduce operations, start at the recommended baseline. Double the buffer one step at a time, and watch `torch.cuda.memory_reserved()` after each step. That PyTorch call reports how much GPU memory the caching allocator holds. Channel buffers belong to each communicator. Tensor, pipeline, data, and expert parallel groups each carry their own, so the HBM cost multiplies across every group. Expert parallel groups serve mixture-of-experts models, where each group holds a set of expert layers.

A practical habit is to write down the memory for each process group before you start. Tensor, pipeline, data and expert groups often run side by side, and each one owns its own channel buffers. The total is the number that matters for the out-of-memory risk, not the figure for any single group.

The block below states the tuning rule in short form.

```text
NCCL_BUFFSIZE tuning rule:
- Recommended starting point: 4 MB / 4 MiB (4,194,304 bytes)
- Stepwise progression: 4 MiB -> 8 MiB (8,388,608 B) -> 16 MiB (16,777,216 B)
- Multiply total channel HBM across all active communicators (TP, PP, DP, EP) to avoid OOM evictions.
```

Add up the channel HBM across all active communicators before you pick a buffer size. That sum is what can exhaust GPU memory.

Adding these numbers up before the run is cheap. It takes a few minutes with a calculator and a list of your process groups. Doing it afterward means a restart, a lost checkpoint interval and a support ticket.

### 3. NCCL transports: P2P, SHM, NET (IB, RoCE, IBGDA, Socket), NVLS and CollNet

Once NCCL has its topology graph and channel rings, it has to pick a transport for every link between two ranks. A transport is the mechanism that moves the bytes. Suppose a fast transport is blocked by a missing kernel module, a BIOS setting, or an environment flag. NCCL does not stop the job. It silently drops down the fallback ladder to a slower transport. The NCCL source has one folder per transport, under `src/transport/`.

Think of transport selection as a sequence of doors. NCCL tries the fastest door first. If that door is locked, it tries the next one, and so on until it finds an open door or runs out of options. The job keeps running through every door, which is why a fallback is easy to miss. Nothing is reported as an error. The log line for the chosen door is the only evidence.

The flowchart below follows that choice for one pair of ranks, from the first question to the last fallback.

```mermaid
flowchart LR
    Start["NCCL Link Setup<br/>(Rank i <-> Rank j)"] --> Scope{"Same Node or<br/>MNNVL NVL72 Domain?"}
    Scope -->|"Yes: Intra-node / MNNVL"| SwCheck{"NVSwitch + NVLS<br/>(NCCL_NVLS_ENABLE=1)?"}
    SwCheck -->|"Yes"| T_NVLS["NVLS Transport<br/>In-switch reduction & multicast"]
    SwCheck -->|"No"| P2PCheck{"Path <= NCCL_P2P_LEVEL<br/>& NCCL_P2P_DISABLE=0?"}
    P2PCheck -->|"Yes (NVL/C2C/PIX/PXB)"| T_P2P["P2P Transport (IPC/cuMem)<br/>Direct GPU BAR1 / NVLink DMA"]
    P2PCheck -->|"No (PHB/SYS or disabled)"| SHMCheck{"NCCL_SHM_DISABLE=0?"}
    SHMCheck -->|"Yes"| T_SHM["SHM Transport<br/>Host /dev/shm pinned staging"]
    SHMCheck -->|"No"| NetPath["Fall through to NET"]
    Scope -->|"No: Inter-node"| NetPath
    NetPath --> IBCheck{"RDMA NIC present &<br/>NCCL_IB_DISABLE=0?"}
    IBCheck -->|"No"| T_SOCK["NET/Socket Transport<br/>CPU proxy TCP over eth0/ib0"]
    IBCheck -->|"Yes"| GDRCheck{"nvidia_peermem loaded &<br/>Path <= NCCL_NET_GDR_LEVEL?"}
    GDRCheck -->|"Yes (PIX/PXB)"| T_GDR["NET/IB + GPUDirect RDMA<br/>or CollNet/SHARP / IBGDA"]
    GDRCheck -->|"No (PHB/SYS or no peermem)"| T_IB_HOST["NET/IB Host-Staged<br/>GPU->Host RAM->NIC RDMA"]
```

Read the flowchart as a series of questions, and follow the path your own link takes. Each check either keeps the link on a fast transport or sends it one step down. The table below gives the details for each engine.

Follow the chart from the top. The first question is whether the two ranks share a node or a rack-scale NVLink domain. The answer decides whether the rest of the chart is about NVLink-era transports or about the network. Each later question is a check on one piece of the machine, such as the switch, the environment flag or the kernel module. If every check passes, the link stays on the fastest door available.

The table lists each engine, the signature it prints with `NCCL_DEBUG=INFO`, and the fallback it uses when it is disabled or blocked. The signature column is the one to scan in a log. It shows which engine NCCL actually picked.

Use the signature column as the answer key when you read a log. The log names the transport, and the table tells you what that name means. If you expected `NET/IB` with GPUDirect RDMA and the log shows a plain host-staged path, the fallback column tells you the next door NCCL used and why.

| Transport engine | `NCCL_DEBUG=INFO` signature | Primary scope | Data path and memory registration mechanism | Key controlling environment variables | Fallback path when disabled or blocked |
|---|---|---|---|---|---|
| **`P2P`** (peer-to-peer) | `P2P/IPC` or `P2P/CUMEM` | Intra-node (and intra-rack MNNVL on `NVL72`) | Direct GPU-to-GPU loads and stores, or copy engine DMA over NVLink/NVSwitch or PCIe BAR1 (`CUDA IPC` handles or `cuMem` fabric handles) | `NCCL_P2P_DISABLE`, `NCCL_P2P_LEVEL`, `NCCL_MNNVL_ENABLE` | `SHM/direct` (host `/dev/shm` staging) |
| **`SHM`** (shared memory) | `SHM/direct` | Intra-node | GPU A DMAs over PCIe into pinned host shared memory (`/dev/shm`); GPU B DMAs from `/dev/shm` over PCIe | `NCCL_SHM_DISABLE` | `NET/IB` loopback or `NET/Socket` TCP |
| **`NET/IB`** (GPUDirect RDMA / IBGDA) | `NET/IB : ... [GDRDMA]` | Inter-node (and intra-node PXN) | `mlx5_core` NIC DMAs directly to and from GPU BAR1 pages pinned via `nvidia-peermem` or DMA-BUF (or GPU SMs post work requests directly via IBGDA) | `NCCL_IB_DISABLE`, `NCCL_IB_HCA`, `NCCL_NET_GDR_LEVEL`, `NCCL_IB_GID_INDEX`, `NCCL_IB_TC`, `NCCL_CROSS_NIC` | `NET/IB` host-staged (if GDR fails) or `NET/Socket` (if IB fails) |
| **`NET/Socket`** (POSIX TCP) | `NET/Socket : Using [0]eth0...` | Bootstrap handshake and inter-node fallback | GPU copies to host RAM; CPU proxy threads send and receive over kernel TCP/IP sockets (`eth0` or `ib0`) | `NCCL_SOCKET_IFNAME`, `NCCL_SOCKET_NTHREADS`, `NCCL_NSOCKS_PERTHREAD` | Communicator init aborts if no reachable interface |
| **`NVLS`** (NVLink SHARP) | `NVLS` / `NVLSTree` | Intra-node HGX or DGX, and the 72-GPU `NVL72` rack | Switch-resident ALUs on `NVSwitch 3.0/4.0` perform reductions and hardware multicast (`1/(N-1)` endpoint volume) | `NCCL_NVLS_ENABLE`, `NCCL_MNNVL_ENABLE` | `P2P` ring or tree over NVLink |
| **`CollNet`** (InfiniBand SHARP) | `CollNet/SHARP` | Multi-node Quantum InfiniBand (`32+` nodes) | Quantum IB switch ASICs aggregate reductions via the SHARP Aggregation Manager and the NCCL RDMA SHARP plugin (`2x–5x` speedup) | `NCCL_COLLNET_ENABLE`, `NCCL_SHARP_DISABLE` | `NET/IB` hierarchical tree or ring |

#### 3.1 Deep dive into the five critical transport mechanisms

Knowing how each transport moves bytes tells you why one wrong setting can slow a job badly. Start with intra-node peer-to-peer (P2P). By default, NCCL uses direct P2P across NVL, C2C, PIX, and PXB links. It avoids direct P2P across PHB or SYS, because CPU root complexes and inter-socket links often stall on peer BAR1 reads and writes. You can move that cutoff with `NCCL_P2P_LEVEL`.

Think of each transport as a different kind of delivery. P2P is a direct hand-off between two people in the same room. SHM is a drop box in a shared hallway: the sender leaves the parcel and the receiver picks it up. NET/IB is a courier who moves a parcel from one building to another without stopping at the front desk. Each one is fast when the road is clear and slow when it is not.

Setting `NCCL_P2P_DISABLE=1` turns off every direct GPU peer copy, so intra-node traffic goes through host memory. On multi-node Grace Blackwell racks, `NCCL_MNNVL_ENABLE=1` turns on Multi-Node NVLink. With it, P2P and NVLS can span all GPUs across the NVLink Switch backplane, without touching network adapters.

When two GPUs on the same host sit on different sockets, or PCIe ACS is enabled in the BIOS, they cannot establish direct P2P. NCCL then uses the shared memory transport and stages buffers through `/dev/shm`. In Docker and Kubernetes containers, the default `/dev/shm` mount is tiny, and that is what triggers `NCCL WARN Call to posix_fallocate failed : No space left on device`. Mount a multi-gigabyte in-memory volume at `/dev/shm`, and never leave `NCCL_SHM_DISABLE=1` set in production.

Inter-node traffic has its own trap. In the traditional path without GPUDirect RDMA, data takes five separate copy steps through host RAM, on both the sender and the receiver. GPUDirect RDMA removes that staging. The NVIDIA driver pins GPU BAR1 physical pages and passes them through `nvidia-peermem` or DMA-BUF to `mlx5_core`. The NIC then DMAs straight from the sender's GPU HBM, over the local PCIe switch, into the receiver's GPU HBM.

The extra copies are the reason GPUDirect RDMA matters so much for large tensors. Each copy takes time on the memory bus, and each one competes with the training job for the same host resources. Removing copies does not change the math of the collective. It changes how many times the same bytes have to travel.

Whether GPUDirect RDMA is allowed depends on distance. `NCCL_NET_GDR_LEVEL` sets the maximum topological distance between a GPU and a NIC at which NCCL still allows it. If a GPU and NIC are separated by PHB or SYS, NCCL disables GPUDirect RDMA on that link and uses host-staged bounce buffers instead.

Think of the cutoff as a rule about how far a parcel can travel from the desk to the loading dock. If the GPU and the NIC are close, the parcel can go straight from one to the other. If they are far apart, the parcel has to stop in host memory first. The variable sets how far is too far, and a fallback on a far pair is the rule working as designed.

Rail-optimized NVSwitch servers add one more route. There, `NCCL_CROSS_NIC` enables PXN, which stands for PCIe across NVLink. Suppose a rank on Node A must send to a NIC that is not aligned with its rail on Node B. PXN sends the packet over fast intra-node NVLink to a proxy GPU on the same node. That proxy GPU is PIX-local to the target NIC's rail, so this avoids cross-socket GPU-to-NIC traffic completely.

A helpful picture is a relay with a teammate. If your GPU is not on the same switch as the target NIC, you hand the packet to a teammate who is. The teammate sends it across the fast NVLink fabric inside the node, and the teammate's own NIC carries it out. The route is longer on paper but avoids the slow crossing.

The last step is the CPU. With GPUDirect RDMA the data skips host RAM, but a CPU proxy thread traditionally still rings the NIC doorbell and polls completion queues. A doorbell is a memory write that tells the NIC there is new work. A completion queue is where the NIC reports finished work. InfiniBand GPUDirect Async (IBGDA) removes that middleman. The GPU Streaming Multiprocessors build the RDMA work requests themselves and ring the ConnectX NIC doorbell directly over PCIe. ConnectX is the NVIDIA family of network cards.

A simple way to picture this change is to imagine a sender who must ring a doorbell before every parcel. In the traditional path the CPU rings the bell. With IBGDA the GPU rings it itself. The parcel is the same, but one busy messenger is no longer on the route. This matters most when the job sends many small messages, because the bell is rung once for each one.

The block below collects the thresholds and sizes from this section.

```text
Transport operational specifications and thresholds:
- P2P disable penalty (NCCL_P2P_DISABLE=1, equivalent to NCCL_P2P_LEVEL=LOC):
  Increases intra-node latency from a few us to tens of us; drops bandwidth from 900-1,800 GB/s to tens of GB/s.
- Multi-Node NVLink (NCCL_MNNVL_ENABLE=1 on GB200 / GB300 NVL72):
  Spans 72 GPUs (36 Grace-Blackwell compute trays) via P2P/CUMEM and NVLS at ~130 TB/s aggregate bandwidth and under 1 us latency.
- Container /dev/shm sizing for SHM transport:
  Default Docker/K8s tmpfs is 64 MiB (causes posix_fallocate failure); mount 16-64 GiB or more (--shm-size=16g).
- Traditional 5-step non-GDR path vs GPUDirect RDMA:
  (1) GPU A -> Host RAM A, (2) Host RAM A -> NIC A, (3) NIC A -> NIC B wire, (4) NIC B -> Host RAM B, (5) Host RAM B -> GPU B.
  GPUDirect RDMA eliminates steps 1, 2, 4, and 5 via BAR1 + nvidia-peermem / DMA-BUF over PIX.
- PXN (NCCL_CROSS_NIC=0, 1, or 2; default 2 on NVSwitch):
  Routes GPU i -> proxy GPU j over 900 GB/s NVLink -> PIX-attached NIC j (Rail j).
```

The 5-step line shows how many copies the traditional path makes. GPUDirect RDMA removes four of those five steps for inter-node traffic. If the log shows a fallback where you expected GPUDirect RDMA, start by checking the distance between that GPU and its NIC.

Walking through the five steps in order makes the saving concrete. Each step is a copy or a hop, and GPUDirect RDMA cuts the copies in host memory from the path. The remaining hops are the ones that cross the wire. When you explain the difference to a teammate, count the copies first, then the wire hop.

### 4. Production NCCL environment variables reference and filter grammar

#### 4.1 Complete categorized environment variable matrix

Relying on undocumented defaults is risky in production, because internal heuristics can shift across minor NCCL releases. Suppose you leave a setting unpinned. It can change your collective algorithm, select a management network interface, or hang indefinitely when a remote rank crashes. Set the performance-critical and resiliency-critical variables explicitly in your job launch manifests. A launch manifest is the file that tells the cluster how to start your job.

Think of a launch manifest as a contract with the runtime. The contract is only as good as the terms you write down. A setting you leave out is a term you have agreed to without reading, and the runtime may change that term in a later release. Writing the important values down is cheap insurance.

Picture this table as your checklist before a launch. It lists the variables that matter most. For each one it gives the valid values, the recommended production value, and what the setting does.

Read the table one row at a time, and ask whether your launch script sets that variable. If it does not, decide whether the default is right for your fabric. The third column tells you what a production value looks like, and the fourth column tells you what the setting changes when it is wrong.

| Environment variable | Valid values / syntax | Default / recommended production value | Subsystem and operational impact |
|---|---|---|---|
| `NCCL_DEBUG` | `VERSION`, `WARN`, `INFO`, `TRACE` | `WARN` in steady-state prod; `INFO` during validation and triage | Controls log verbosity (`TRACE` adds latency overhead; never run `TRACE` in prod) |
| `NCCL_DEBUG_SUBSYS` | `INIT`, `COLL`, `P2P`, `SHM`, `NET`, `GRAPH`, `TUNING`, `ENV`, `ALLOC`, `ALL` | `INIT,ENV,GRAPH` (when `NCCL_DEBUG=INFO`) | Filters `NCCL_DEBUG` output to specific subsystems (`INIT,GRAPH,ENV` shows transport and ring setup) |
| `NCCL_TOPO_DUMP_FILE` | File path (for example `/tmp/topo.xml`) | Unset (set on 1 node to capture baseline XML) | Dumps the NCCL auto-discovered hardware topology graph to an XML file |
| `NCCL_TOPO_FILE` | File path (for example `/etc/nccl/topo.xml`) | Unset (set in VMs or complex OEM HGX servers) | Overrides auto-detection with an explicit XML hardware topology graph |
| `NCCL_ALGO` | `Ring`, `Tree`, `CollNetDirect`, `CollNetChain`, `NVLS`, `NVLSTree`, `PAT` | Auto-selected by message size and topology | Forces specific collective algorithms (set before `ncclCommInitRank`) |
| `NCCL_PROTO` | `LL`, `LL128`, `Simple` | Auto-selected (`LL` under `64KB`, `LL128` mid-size, `Simple` large) | Forces the wire framing protocol (`50%`, `93.75%`, or `100%` payload efficiency) |
| `NCCL_MIN_NCHANNELS` / `NCCL_MAX_NCHANNELS` | Integer `1..64` | Auto-tuned by topology (`16–32` on NVSwitch) | Clamps the subring channel count (and the SM thread blocks used per collective) |
| `NCCL_BUFFSIZE` | Bytes (power of 2) | **`4194304` (`4 MiB`)** starting point | Per-channel peer FIFO buffer size in GPU HBM (`C * P * NCCL_BUFFSIZE`) |
| `NCCL_P2P_DISABLE` | `0` or `1` | **`0`** (never leave `1` in production) | Disables intra-node GPU-to-GPU direct P2P, forcing slow `/dev/shm` host staging |
| `NCCL_P2P_LEVEL` | `LOC`, `NVL`, `PIX`, `PXB`, `PHB`, `SYS` | Auto (`PXB` typical cutoff) | Maximum topological distance allowed for direct GPU P2P transfers |
| `NCCL_SHM_DISABLE` | `0` or `1` | **`0`** (never leave `1` in production) | Disables the `/dev/shm` shared-memory transport, forcing a network loopback fallback |
| `NCCL_MNNVL_ENABLE` | `0` or `1` | **`1` on GB200/GB300 NVL72** (`0` otherwise) | Enables Multi-Node NVLink (MNNVL) across NVLink Switch rack domains |
| `NCCL_IB_DISABLE` | `0` or `1` | **`0`** (never leave `1` on IB or RoCE fabrics) | Disables `NET/IB` RDMA verbs, forcing fallback to `NET/Socket` TCP |
| `NCCL_IB_HCA` | `[=\|^\|^=]mlx5_0[:1],...` | `mlx5` or an explicit rail list (`=mlx5_0:1,mlx5_1:1`) | Selects or excludes InfiniBand / RoCEv2 RDMA host channel adapters and ports |
| `NCCL_NET_GDR_LEVEL` | `LOC`, `PIX`, `PXB`, `PHB`, `SYS` | **`PIX`** (or `PXB` on cascaded switches) | Max GPU-to-NIC topological distance allowed for GPUDirect RDMA (`GDRDMA`) |
| `NCCL_CROSS_NIC` | `0` (off), `1` (ring/tree), `2` (PXN auto) | **`2`** on NVSwitch rail-optimized clusters | Controls cross-NIC traffic and PXN (NVLink-assisted NIC rail alignment) |
| `NCCL_IB_GID_INDEX` | Integer (`0..N`) | **`3`** for RoCEv2 IPv4 (verify with `show_gids`) | Selects the InfiniBand or RoCE Global Identifier (GID) table index |
| `NCCL_IB_TC` | Integer (`0..255`, DSCP x 4) | **`106`** (DSCP `26` AF31, or `184` for DSCP `46`) | Sets the IP / RoCEv2 traffic class (TOS / DSCP) to match lossless switch PFC and ECN queues |
| `NCCL_IB_QPS_PER_CONNECTION` | Integer (`1..16`) | **`4`** (or `2–8` on multi-plane or ECMP fabrics) | Stripes each channel connection across multiple queue pairs (QPs) for ECMP and throughput |
| `NCCL_COLLNET_ENABLE` / `NCCL_NVLS_ENABLE` | `0` or `1` | `1` when Quantum SHARP or NVSwitch NVLS is active | Enables in-network switch reduction (CollNet) and NVSwitch NVLink SHARP (NVLS) |
| `NCCL_SHARP_DISABLE` | `0` or `1` | `0` (set `1` for A/B testing or switch buffer triage) | Explicitly disables InfiniBand SHARP offload even when CollNet is present |
| `NCCL_SOCKET_IFNAME` | `[=\|^\|^=]ib0,eth0,...` | **`ib0`** (or a high-speed bond, for example `^docker,lo`) | Selects the OS network interface for NCCL bootstrap TCP handshakes and `NET/Socket` |
| `NCCL_SOCKET_NTHREADS` and `NCCL_NSOCKS_PERTHREAD` | Integers with product **at most `64`** | Product **at most `64`** (for example `2` threads x `2` sockets = `4`) | Tunes CPU proxy threads and TCP sockets per thread when `NET/Socket` is active |
| `NCCL_IGNORE_CPU_AFFINITY` | `0` or `1` | **`1`** (paired with NUMA-level `numactl`) | Ignores inherited narrow CPU core affinity masks so NCCL spreads threads across the local NUMA node |
| `TORCH_NCCL_ASYNC_ERROR_HANDLING` / `NCCL_ASYNC_ERROR_HANDLING` | `0` none, `1` abort and tear down, `2` abort only, `3` tear down only | **`3`** in PyTorch 2.15 | Controls the asynchronous watchdog action on rank crash or collective stall; the default already avoids an infinite hang |
| `NCCL_PROFILER_PLUGIN` | Shared library name or path | Unset (or a Kineto or custom profiler `.so`) | Loads the 5-callback profiler plugin (`init`, `startEvent`, `stopEvent`, `recordEventState`, `finalize`) |

Two settings deserve the most attention. Keep `NCCL_P2P_DISABLE`, `NCCL_SHM_DISABLE`, and `NCCL_IB_DISABLE` at `0` in production, because each one switches off a fast path. Keep `NCCL_DEBUG` at `WARN` for steady-state runs, and reserve `INFO` for validation and triage.

A good rule of thumb is to treat the three disable flags as emergency switches. They exist to help a person isolate a fault for a short time. Leaving one of them on in production is like leaving a fire door propped open. Nothing looks wrong until you need the door to close.

#### 4.2 Prefix and exact filter operators for `NCCL_SOCKET_IFNAME` and `NCCL_IB_HCA`

A multi-homed GPU server has many interfaces: loopback, container bridges, management bonds, storage VLANs, and eight or more RDMA rails. A VLAN is a virtual network segment on one physical link, and its sub-interface has a name such as `eth0.100`. A bond is several network links joined into one. A naive filter string can bind bootstrap traffic to a dead VLAN sub-interface, or pull a slow management bond into the collective rings. Both `NCCL_SOCKET_IFNAME` and `NCCL_IB_HCA` use the same four-mode prefix and exact filter grammar.

A simple analogy helps. Think of a mailing list that matches every name starting with the same letters. Sending to a list called Smith also reaches Smithson, Smithers and anyone else whose name begins that way. NCCL's default filter behaves the same way, so a short token can reach far more interfaces than you intended.

Start with the default, prefix-include mode, since that is the one you will meet first. Any interface or HCA whose name starts with a listed token is selected. So a plain `eth0` token also selects the VLAN sub-interface `eth0.100`, and that is the prefix trap. Prepending `=` switches to exact-include mode, which matches only the full name. Prepending `^` switches to prefix-exclude mode, which drops any device that starts with a listed token and keeps the rest. Prepending `^=` gives exact-exclude mode, which drops only exact matches and keeps sub-interfaces and numbered variants.

Read the four modes as four ways to write the same mailing list. Prefix include is the broad list, exact include is the named list, prefix exclude is the do-not-send list by initial letters, and exact exclude is the do-not-send list by full name. Pick the one that says exactly who should receive the traffic, and then check the result against your own interface list.

The block below runs each mode against the same set of interfaces and HCAs, so you can compare the results directly.

```text
Filter operator grammar evaluated against host interfaces and RDMA HCAs:
Host IP interfaces: ["lo", "docker0", "eth0", "eth0.100", "eth1", "ib0", "ib1"]
Host RDMA HCAs:     ["mlx5_0:1", "mlx5_1:1", "mlx5_2:1", "mlx5_3:1", "mlx5_bond_0:1"]

1. Default prefix include (token1,token2):
   - NCCL_SOCKET_IFNAME=ib   -> selects ["ib0", "ib1"]
   - NCCL_SOCKET_IFNAME=eth0 -> selects BOTH ["eth0", "eth0.100"] (prefix match trap)
2. Exact include (=token1,token2):
   - NCCL_SOCKET_IFNAME==eth0            -> selects ["eth0"] (excludes "eth0.100" and "eth1")
   - NCCL_IB_HCA==mlx5_0:1,mlx5_1:1      -> binds strictly to port 1 of mlx5_0 and mlx5_1
3. Prefix exclude (^token1,token2):
   - NCCL_SOCKET_IFNAME=^docker,lo,eth   -> excludes lo, docker0, eth*, leaving ["ib0", "ib1"]
   - NCCL_IB_HCA=^mlx5_bond              -> excludes bond, keeps ["mlx5_0:1", "mlx5_1:1", "mlx5_2:1", "mlx5_3:1"]
4. Exact exclude (^=token1,token2):
   - NCCL_SOCKET_IFNAME=^=lo,docker0,eth0 -> excludes exact lo, docker0, eth0; keeps ["eth0.100", "eth1", "ib0", "ib1"]
```

Consider the `eth0` line in mode 1, which is the one to watch. A short filter looks harmless, yet it quietly widens the match. Test each filter against your own interface list before it goes into a manifest.

The `eth0` example is the one that catches people most often. A VLAN sub-interface looks like a separate network to the operating system, but its name still starts with the base name. A bootstrap connection that lands on that sub-interface can fail, and the error message rarely names the filter as the cause. Test the filter against the interface list before you put it in a manifest.

#### 4.3 Multi-NIC socket tuning and the 64-socket limit

On InfiniBand or RoCEv2 with NET/IB, `NCCL_IB_HCA` and `NCCL_IB_QPS_PER_CONNECTION` control how traffic is striped across multiple high-speed NICs. Cloud instances without RDMA fall back to the NET/Socket TCP transport instead. A single kernel TCP stream cannot saturate a high-speed Ethernet link, and it cannot stripe across several NICs. Engineers who leave the socket settings at their defaults see severe bandwidth under-utilization. Engineers who push them too high hit the hard socket ceiling instead.

Think of a single kernel TCP stream as one lane of a highway with a speed limit. Adding more lanes raises the total flow, but only if the lanes are open to traffic at the same time. Striping across several NICs and several sockets is how NCCL opens more lanes. The settings in this section decide how many lanes exist, and how many the job actually uses.

For NET/Socket, NCCL starts `NCCL_SOCKET_NTHREADS` CPU proxy threads per interface. Each thread opens `NCCL_NSOCKS_PERTHREAD` parallel TCP sockets. NCCL enforces a built-in maximum of **64 total TCP sockets per communicator**, and the product of the two settings must stay within it:

```text
NCCL_SOCKET_NTHREADS x NCCL_NSOCKS_PERTHREAD is at most 64
```

That product is the total socket count per communicator. Going above the ceiling wastes CPU cycles on lock contention and uses up OS file descriptors. It does not open any extra collective streams. Raise these values one step at a time, and only when NET/Socket is carrying collective payloads.

A useful picture is a team of workers, each with a number of hoses. The threads are the workers and the sockets per thread are the hoses each worker holds. Adding workers without hoses, or hoses without workers, wastes effort. The ceiling is the number of hoses the building can connect to the water main, so the product has to stay under it.

The block below does the multi-NIC arithmetic and checks each socket product against the 64 limit.

```text
Multi-NIC bandwidth aggregation and NET/Socket connection limits:
- Multi-rail 800 Gbps NIC aggregation (NET/IB or multi-NIC striping):
  2 x 800 Gbps NICs = 1.6 Tbps (1,600 Gbps) aggregate
  4 x 800 Gbps NICs = 3.2 Tbps (3,200 Gbps) aggregate
- NET/Socket thread and socket combinations (product at most 64 ceiling):
  NCCL_NSOCKS_PERTHREAD=2 * NCCL_SOCKET_NTHREADS=2  = 4 sockets   (VALID, at most 64, dual-NIC baseline)
  NCCL_NSOCKS_PERTHREAD=8 * NCCL_SOCKET_NTHREADS=8  = 64 sockets  (VALID, exact architectural ceiling)
  NCCL_NSOCKS_PERTHREAD=16 * NCCL_SOCKET_NTHREADS=8 = 128 sockets (INVALID, above 64, violates NCCL 64-socket limit)
  Stepwise tuning progression for NET/Socket: 2 -> 4 -> 8
```

The two 800 Gbps NICs add up to 1.6 Tbps, and four of them add up to 3.2 Tbps. A socket product of 8 by 8 lands exactly on the 64 ceiling. A product of 16 by 8 reaches 128 sockets and breaks the limit. Keep the product at or below 64, and raise it only after you see real collective traffic on NET/Socket.

The arithmetic is a sanity check. When someone proposes a larger socket setting, multiply it out and compare it with the ceiling. If the answer is above the limit, the change will not help, and the extra connections will only compete for the same CPU time. Keep the change small and measure each step.

### 5. CPU and GPU NUMA affinity, Kubernetes Topology Manager and rail-aligned multi-tenancy

GPUDirect RDMA moves tensor payloads straight between GPU HBM and ConnectX NICs, without touching host RAM. The CPU still matters, though. NCCL runs background CPU proxy threads. They handle bootstrap handshakes, ring RDMA doorbells when IBGDA is not active, polling of completion queues, and enqueuing CUDA kernels. Misplacing those threads across CPU sockets, or pinning them to a single core, degrades collective latency.

Picture the CPU as the stage manager of a theater. The actors, which are the GPU tensors, go straight onto the stage without passing through the lobby. The stage manager still calls the cues, opens the doors and keeps the schedule. If the stage manager is standing in the wrong spot, or is told to do every cue alone, the show slows down even though the actors are fine.

Picture a dual-socket, eight-GPU server. The first four GPUs and the first four NICs attach to CPU Socket 0. GPUs 4 through 7 and NICs 4 through 7 attach to Socket 1. Two affinity failures show up in production. In the first, Rank 0 on NUMA 0 runs its CPU proxy thread or NIC interrupt handler on NUMA 1. Every doorbell and completion event then crosses the inter-socket UPI link. In the second, a job launcher such as `mpirun`, `srun`, or `taskset` pins a rank process to one CPU core. Every background proxy thread inherits that narrow mask and fights for the same core.

This picture also explains why the mistake is hard to see. The GPUs are fine, the network card is fine and the job runs. The only symptom is a slightly slower collective, which looks like noise on a busy cluster. Checking the affinity of the proxy threads is a quick test that often explains the gap.

The production fix combines NUMA-level binding with `NCCL_IGNORE_CPU_AFFINITY=1`. Bind each rank process to the full CPU core set of its local NUMA domain with `numactl`. Then export `NCCL_IGNORE_CPU_AFFINITY=1`, so NCCL ignores any narrow inherited mask and spreads its worker threads across the cores of the local NUMA node.

The fix works because each rank now has a home. Its GPU, its NICs and its proxy threads all live on one socket. The narrow mask that a launcher would otherwise impose is replaced by the full core set of that socket, so the threads have room to run. The environment variable tells NCCL to stop obeying the narrow mask that the launcher set.

The block below shows the launch binding for each socket.

```text
Dual-socket 8-GPU NUMA layout and binding commands:
- Socket 0 (NUMA 0, CPU cores 0-63):  GPUs 0-3 (Ranks 0-3) and NICs 0-3 (Rails 1-4)
  Launch binding: numactl --cpunodebind=0 --membind=0
- Socket 1 (NUMA 1, CPU cores 64-127): GPUs 4-7 (Ranks 4-7) and NICs 4-7 (Rails 5-8)
  Launch binding: numactl --cpunodebind=1 --membind=1
- Export NCCL_IGNORE_CPU_AFFINITY=1 so NCCL worker threads spread across local NUMA cores.
```

Each socket gets its own binding, so each rank's threads stay on the socket that owns its GPU and NICs.

The commands look repetitive, and that is intentional. Each socket receives the same pattern with a different node number. When you adapt this to your own server, copy the pattern and change only the node numbers and the GPU ranks that belong to each one.

#### 5.2 Kubernetes Topology Manager and the `TopologyAffinityError` trap

By default, Kubernetes treats a dual-socket server as a flat pool of resources under `--topology-manager-policy=none`. Suppose a pod requests CPU cores, a GPU, and an SR-IOV NIC. The kubelet can then take the CPU cores from NUMA 0, the GPU from NUMA 1, and the NIC from NUMA 0. That split placement forces every host-to-device and GPU-to-NIC transfer across the slow inter-socket UPI link. The kubelet is the node agent that starts pods. SR-IOV is a way to split one physical NIC into several virtual functions (VFs).

It helps to picture a kitchen with two stoves. If the cook grabs a pan from one side and the burner from the other, every dish takes extra steps. The Topology Manager is the rule that keeps each dish's pan and burner on the same side. Without that rule, the default scheduler is happy to place the parts wherever they fit.

To prevent cross-NUMA placement, the kubelet Topology Manager collects NUMA hints from the CPU Manager, Memory Manager, and Device Manager. It works alongside the NVIDIA GPU Operator and SR-IOV Network Device Plugin, on Guaranteed QoS pods with integer CPU requests. A Guaranteed pod is one whose CPU and memory requests equal its limits. Together they enforce one of four policies:

| Kubelet Topology Manager policy | Admission behavior | Production suitability for AI training and inference |
|---|---|---|
| `none` (default) | No NUMA alignment; allocates CPUs, GPUs, and NICs across sockets arbitrarily | Unacceptable for multi-GPU or RDMA workloads (`SYS` bottlenecks) |
| `best-effort` | Attempts NUMA alignment, but admits split-NUMA pods if single-NUMA capacity is full | Non-deterministic performance; hides sizing bugs until throughput drops |
| `restricted` | Rejects pods if allocated devices do not align to the minimum possible number of NUMA nodes | Useful for multi-socket pods, but less strict than single-socket isolation |
| `single-numa-node` (AI standard) | Strictly requires all requested CPUs, memory, GPUs, and SR-IOV VFs to reside on **one** NUMA node | **Production standard**; rejects misaligned pods with `TopologyAffinityError` |

The `single-numa-node` policy guarantees local PIX and NVL paths, but it sets a classic scheduling trap. Engineers often divide total CPU cores by total GPUs, and forget the cores that the OS and system daemons reserve. Suppose those daemons take just two CPU cores on one socket. The last pod, which requests a full one-eighth share of the server's CPUs, is then rejected with `TopologyAffinityError`. That leaves an expensive GPU idle.

Think of the policy as a seating rule for a dinner party. Everyone at the table must sit in the same room. If the room is full, the guest is turned away and sent to a different evening. The turned-away pod is an honest signal that the room is too small for that party, and the fix is to resize the party rather than to open the door to the next room.

The case study below works through the numbers on a 128-core, 8-GPU server, so you can see exactly where the eighth pod fails.

Read the case study with a pencil. Each line subtracts cores or GPUs from the pool for one NUMA node, and the final line is the request that does not fit. A worked example like this is the fastest way to see where a counting error hides.

```text
Production case study: why the 8th pod fails with TopologyAffinityError on a 128-core, 8-GPU server
Server hardware:
- 128 total CPU cores: 64 cores on NUMA 0 (cores 0-63), 64 cores on NUMA 1 (cores 64-127)
- 8 total GPUs:        4 GPUs on NUMA 0 (GPUs 0-3),     4 GPUs on NUMA 1 (GPUs 4-7)
- Kubelet policy:      --topology-manager-policy=single-numa-node

Broken deployment (8 pods requesting 16 CPU cores and 1 GPU each; 8 * 16 = 128 cores):
- NUMA 0: Pods 1-4 consume 4 * 16 = 64 cores (0 cores left) and GPUs 0-3 (0 GPUs left).
- NUMA 1: Linux kernel, kubelet, and monitoring DaemonSets consume 2 CPU cores,
          leaving 64 - 2 = 62 allocatable cores and 4 free GPUs (GPUs 4-7).
- Pods 5-7 take 3 * 16 = 48 cores on NUMA 1, leaving 62 - 48 = 14 free cores and 1 empty GPU.
  (Same result if systemReserved or kubeReserved carves 2 cores per NUMA node up front: 62 - 48 = 14 free cores.)
- Pod 8 requests 16 cores on NUMA 1, where only 14 free cores remain (fewer than 16) -> REJECTED with TopologyAffinityError.

The fix (do NOT weaken single-numa-node to best-effort):
- Maximum integer CPU request per pod: floor((64 - 2) / 4) = 15 cores/pod.
- Production right-sized request: 12 CPU cores per pod (4 * 12 = 48 at most 62 free cores per NUMA node).
- Result: All 8 pods admit cleanly with 100% PIX/NVL locality.
```

The fix leaves the policy alone. It right-sizes each request to 12 cores, and all eight pods then admit with 100% PIX/NVL locality. When you size CPU requests, count the cores left on each NUMA node, not the server total.

The lesson is about counting, not about policy. Before you set a CPU request for each pod, subtract the cores the operating system and the node daemons take from each NUMA node. Then divide the remaining cores by the number of pods that will land on that node. The result is the largest request that fits without a rejection.

### How it fails (6.28)

Picture an on-call page saying that a job got slower overnight. The clues sit in the initialization logs, in `dmesg`, or in Kubernetes pod events. The `dmesg` command prints the kernel message log. When a transport degrades or a topology check fails, each clue points toward a cause. The table below maps each symptom to its root cause and to a fix you can apply the same way every time.

Once you have the symptom, go to the log and the kernel message log in that order. The initialization logs tell you which transport NCCL chose. The kernel log tells you whether the hardware complained. The pod events tell you whether Kubernetes refused to place the pod. Each source answers a different part of the question, and the table below pairs each symptom with its likely cause.

| # | Failure mode | Observable symptom (`NCCL_DEBUG=INFO` / `dmesg` / profiler) | Root cause | Verification and remediation |
|---|---|---|---|---|
| 1 | **Silent fallback from `NET/IB` to `NET/Socket` (TCP)** | AllReduce throughput drops from `~100 GB/s` (`4.00 ms` on `400 MB`) to a few `Gb/s` (`~1–2 GB/s`), CPU utilization spikes to `100%`, and logs show `NCCL INFO NET/Socket : Using [0]eth0:10.0.0.5<0>` instead of `NET/IB`. | Container is missing `/dev/infiniband` (`rdma/rdma_shared_device_a` or `sriov` resource not requested), `NCCL_IB_DISABLE=1` was left set, or the RoCEv2 GID index (`NCCL_IB_GID_INDEX=3`) or traffic class (`NCCL_IB_TC=106`) does not match host `show_gids`. | Expose `/dev/infiniband` through the Network Operator device plugin, set `NCCL_IB_DISABLE=0`, match `NCCL_IB_GID_INDEX` to `show_gids`, and verify `NCCL INFO NET/IB` in the logs. |
| 2 | **Silent fallback from GPUDirect RDMA to host-staged `NET/IB`** | `NET/IB` is selected, but `[GDRDMA]` is absent from `NCCL INFO channel 00 : ... via NET/IB/...`, PCIe host memory bandwidth saturates, and inter-node `busbw` plateaus at `20–30%` of line rate. | `nvidia_peermem` kernel module is not loaded, PCIe ACS is enabled in BIOS (making `nvidia-smi topo -m` show `SYS` instead of `PIX`), or the container GID table is out of sync in `rdma-shared` mode. | Load `modprobe nvidia-peermem`, disable PCIe ACS in BIOS so GPU-NIC is `PIX`, ensure `NCCL_NET_GDR_LEVEL=PIX` (or `PXB`), and confirm `[GDRDMA]` in `NCCL_DEBUG=INFO`. |
| 3 | **Leftover `NCCL_P2P_DISABLE=1` or `NCCL_SHM_DISABLE=1` in production** | Intra-node NVLink (`900–1,800 GB/s`) is ignored; NCCL logs `SHM/direct` or `NET/Socket` for same-node ranks, raising latency from `under 2 µs` to `over 20 µs` and cutting bandwidth by `10x–30x` (or crashing with `No space left on device` in `/dev/shm`). | Engineer set `NCCL_P2P_DISABLE=1` or `NCCL_SHM_DISABLE=1` during troubleshooting and forgot to unset it, or the container `/dev/shm` is left at Docker's `64 MiB` default. | Explicitly set `NCCL_P2P_DISABLE=0` and `NCCL_SHM_DISABLE=0`, and mount a `16–64 GiB` or larger `emptyDir: {medium: Memory}` at `/dev/shm`. |
| 4 | **Post-reboot NVLink drop to PCIe (`800 GB/s -> 90 GB/s`)** | Job throughput drops from `950 tokens/sec` to `310 tokens/sec` after a node reboot, and `nccl-tests` `all_reduce_perf` drops from `~800 GB/s` to `~90 GB/s` with `NCCL INFO Using PCIe interface`. | `nvidia-fabricmanager` service failed to start after reboot, or an NVLink failed training, causing `nvidia-smi topo -m` to downgrade `NV18`/`NV4` pairs to `PIX`/`SYS`. | Run `nvidia-smi topo -m` and `systemctl status nvidia-fabricmanager`; restart `nvidia-fabricmanager` and inspect `dmesg` for NVLink training errors before scheduling jobs. |
| 5 | **`ProcessGroupNCCL` watchdog timeout on OEM HGX or VM topologies** | Multi-node job on `32` OEM HGX `400G` IB nodes halts mid-run with a `ProcessGroupNCCL` watchdog timeout or `NCCL WARN Watchdog caught network down!`. | Flattened ACPI or VM PCIe tree caused NCCL to route GPU traffic across UPI (`SYS`) or build rings across the spine switch, saturating a bottleneck link; or a remote rank died (OOM kill). | Check the **first rank to fail** and run `dmesg -T \| grep -i oom`; dump topology with `NCCL_TOPO_DUMP_FILE`, fix the `<pci>` switch grouping, and inject `NCCL_TOPO_FILE=/etc/nccl/topology.xml`. |
| 6 | **SR-IOV virtual functions (VFs) fail to create, or pods stick in `TopologyAffinityError`** | `SriovNetworkNodePolicy` creates `0` VFs in `ip link`, or pods 5–8 hang in `TopologyAffinityError` on a 128-core, 8-GPU node under `single-numa-node`. | For SR-IOV: IOMMU (`intel_iommu=on iommu=pt`) is disabled in GRUB or BIOS. For `TopologyAffinityError`: `16` cores per pod x `4` = `64` leaves no headroom for the `2` OS cores on `NUMA 1` (`14` free cores, fewer than `16`). | Enable `intel_iommu=on iommu=pt` in GRUB for SR-IOV; reduce the pod CPU request from `16` to `12` cores (`4 * 12 = 48` at most `62` free cores per NUMA node). |
| 7 | **NCCL ignores the intended NIC after a bad socket filter** | The bootstrap log names a sub-interface such as `eth0.100`, or the job hangs during communicator init with no GPU error. | `NCCL_SOCKET_IFNAME=eth0` used in prefix mode also matches `eth0.100`, or the filter names a dead VLAN link. | Use `=eth0` (exact include) or `^=` for exact exclusion, and test the filter against the interface list before the launch. |
| 8 | **Job slow after a debug setting stays on** | Step time is higher than the baseline on every run, the log is very large, and collective launches look serialized. | `NCCL_DEBUG=TRACE` left on, which adds heavy console I/O to each collective launch. | Set `NCCL_DEBUG=WARN` for steady state. Use `NCCL_DEBUG=INFO` with `NCCL_DEBUG_SUBSYS=INIT,GRAPH,ENV` only during validation or triage. |
| 9 | **Communicator setup costs most of each step** | Step time is dominated by setup. Startup takes minutes instead of seconds when many communicators are created. | `init_process_group` and `destroy_process_group` are called inside the training loop, or dozens of separate communicators are created on the same GPUs. | Create communicators once at start-up and reuse them. Limit the number of process groups to the ones the job needs. |
| 10 | **Topology file rejected, or a wrong topology is trusted** | NCCL refuses the XML file, or the matrix still shows `SYS` after an override. | A hand-written XML omits required CPU or PCIe attributes, or the GPU and NIC were not moved under the same switch. | Start from the file made by `NCCL_TOPO_DUMP_FILE`, keep the required attributes, and check the matrix again after the change. |

Find the row that matches your symptom first, then read its root-cause column before you change any setting. The remediation column is written so that you can apply the same fix in the same way every time. If two rows seem to fit, check the log line for the transport name, because that line usually separates them.

### Commands and configurations that matter (6.28)

Run this audit before you launch a distributed job. It checks the GPU-to-NIC topology matrix and confirms that `nvidia-peermem` is loaded. It also checks that PCIe ACS is disabled on the switch ports, and it widens the kernel ephemeral port and socket buffer limits. An ephemeral port range is the set of local port numbers the system hands out to outgoing connections.

Read the audit as a set of questions that must all have yes answers. Is the GPU-to-NIC matrix what you expect? Is the peer memory module loaded? Are the switch ports free of ACS? Are the port ranges and buffers large enough for the bootstrap traffic? A no on any one line is worth fixing before the job starts.

```bash
# Inspect full GPU-to-GPU and GPU-to-NIC topology matrix and NVLink status (not tested on a live host in the source)
nvidia-smi topo -m
nvidia-smi nvlink -s

# Verify GPUDirect RDMA kernel module is loaded and check PCIe ACS status
lsmod | grep nvidia_peermem || sudo modprobe nvidia-peermem
sudo lspci -vvv | grep -E "ACSia|ACSCtl"

# Verify RoCEv2 GID table index (for example index 3 for RoCEv2 IPv4) and widen the TCP bootstrap port range
show_gids
sudo sysctl -w net.ipv4.ip_local_port_range="50000 51000"
sudo sysctl -w net.core.rmem_max=134217728 net.core.wmem_max=134217728
```

If you see that `nvidia_peermem` is missing, the `||` branch in the second command loads it with `modprobe`.

This small line is a good example of a safe fix. It loads the module only when it is missing, so running the audit twice does no harm. The check and the fix sit in one line, and the output tells you which path ran.

The launch script below is a complete profile for a four-node job with eight GPUs per node. It pins the initialization logging and the asynchronous error handling. It enables P2P, SHM, and InfiniBand explicitly, and it sets the GPUDirect RDMA distance cutoff. It also sets the interface and HCA filters, the channel buffer size, and the topology XML dump.

Treat the profile as a starting point, not a final answer. Each value was chosen for a particular cluster, and your fabric may need different names or indexes. Read each line, decide whether it matches your hardware, and change only what you can justify with your own topology dump.

```bash
# Production multi-node NCCL environment configuration (not tested on a live host in the source)
export NCCL_DEBUG=INFO
export NCCL_DEBUG_SUBSYS=INIT,GRAPH,ENV
export TORCH_NCCL_ASYNC_ERROR_HANDLING=1   # default is 3; 1 also aborts the communicator
export NCCL_ASYNC_ERROR_HANDLING=1

# Ensure P2P, SHM, and IB RDMA are explicitly enabled
export NCCL_P2P_DISABLE=0
export NCCL_SHM_DISABLE=0
export NCCL_IB_DISABLE=0
export NCCL_NET_GDR_LEVEL=PIX
export NCCL_CROSS_NIC=2

# Bind bootstrap to ib0 and select rail HCAs mlx5_0..mlx5_7 (excluding management bonds)
export NCCL_SOCKET_IFNAME==ib0
export NCCL_IB_HCA=^mlx5_bond
export NCCL_IB_GID_INDEX=3
export NCCL_IB_TC=106
export NCCL_IB_QPS_PER_CONNECTION=4

# Channel buffer starting point (4 MiB) and NUMA thread spreading
export NCCL_BUFFSIZE=4194304
export NCCL_IGNORE_CPU_AFFINITY=1
export NCCL_TOPO_DUMP_FILE=/tmp/nccl_topo_detected.xml
# When overriding broken VM or OEM PCIe trees:
# export NCCL_TOPO_FILE=/etc/nccl/topology.xml

# Launch with torchrun across 8 local GPUs
torchrun --nnodes=4 --nproc_per_node=8 --rdzv_backend=c10d --rdzv_endpoint=$MASTER_ADDR:29500 train.py
```

When you read the script, start from the top. The first block turns on diagnostics and error handling, and the second makes the transports explicit. Uncomment the `NCCL_TOPO_FILE` line only on a VM or OEM server with a broken PCIe tree.

The order of the script matters. Diagnostics come first, so that every later line is logged. Transport switches come next, so the choices are explicit. The interface and HCA filters follow, then the buffer size and the thread placement. The dump line sits last because it captures the result of everything above it.

The schematic below shows how to fix a broken PCIe tree in a dumped XML file. When a virtual machine or OEM server misreports PCIe bridges, edit the dumped XML. Move each GPU and its local rail NIC under the same PCIe switch node.

Editing the dumped XML is slower than setting a variable, but it is more precise. The file lets you say exactly which card lives under which switch, instead of hoping the parser guesses right. Keep the edited file under version control so the next person can see what was changed and why.

```xml
<system version="1">
  <cpu numaid="0" affinity="00000000,00000000,ffffffff,ffffffff" arch="x86_64" vendor="GenuineIntel" familyid="6" modelid="143">
    <pci busid="0000:00:00.0" class="0x060400" link_speed="32.0 GT/s PCIe" link_width="16">
      <pci busid="0000:01:00.0" class="0x060400" link_speed="32.0 GT/s PCIe" link_width="16">
        <gpu dev="0" sm="90" rank="0" gdr="1"/>
        <nic>
          <net name="mlx5_0" dev="0" speed="400000" port="1" guid="0x08c0eb0300a1b2c0" maxconn="131072" gdr="1"/>
        </nic>
      </pci>
    </pci>
  </cpu>
</system>
```

The schematic shows the key line. GPU 0 and `mlx5_0` sit under switch 0000:01:00.0, which scores as `PIX`. The indentation shows the tree. The CPU contains a PCIe root, the root contains a switch, and the switch contains both the GPU and the card. When you move a device in the file, move it along with its whole branch, so the tree stays a valid picture of the hardware.

The manifests below ask the SR-IOV Network Operator for eight RDMA-capable virtual functions per physical NIC port. They also set jumbo frames and hardware VLAN isolation. Jumbo frames are Ethernet frames larger than the usual 1500 bytes, here set to MTU 9000.

Picture a shared apartment building. Each tenant gets a set of doors, and the building manager decides which doors belong to which tenant. The manifests do the same with virtual functions. One physical card is split into several virtual ones, and each tenant sees only the virtual cards assigned to them, on their own VLAN.

```yaml
# sriov-policy-and-network.yaml: 8 VFs on enp1s0f0 with MTU 9000 and VLAN 100 (not tested on a live host in the source)
apiVersion: sriovnetwork.openshift.io/v1
kind: SriovNetworkNodePolicy
metadata:
  name: mlx5-rdma-policy
  namespace: sriov-network-operator
spec:
  resourceName: rdma_vf
  nodeSelector:
    feature.node.kubernetes.io/network-sriov.capable: "true"
  priority: 99
  mtu: 9000
  numVfs: 8
  nicSelector:
    vendor: "15b3"
    pfNames: ["enp1s0f0"]
  deviceType: netdevice
  isRdma: true
---
apiVersion: sriovnetwork.openshift.io/v1
kind: SriovNetwork
metadata:
  name: sriov-rdma-vlan100
  namespace: sriov-network-operator
spec:
  resourceName: rdma_vf
  networkNamespace: tenant-a
  vlan: 100
  ipam: '{"type": "whereabouts", "range": "10.10.100.0/24"}'
```

The first manifest creates the virtual functions, and the second defines a network on VLAN 100 for `tenant-a`. The `resourceName` field ties the two together, so both must use the same value.

Read the two manifests as a pair. The first describes the hardware that should exist, and the second describes the network a pod can use. When a pod cannot see the RDMA device, check that the two resource names match exactly, because a small typo leaves the pod with no way to reach the card.

### Hands-on lab (6.28)

You can run this lab on a Nebius GPU machine or on any local Linux or macOS computer. It uses only the Python standard library, so you do not need to install anything. The lab is a set of self-checks in a Python script that lives in the handbook's code folder, not in this book. Reading the script first shows you what each check looks for. The checks cover topology path cost ordering, the NVLink versus SYS transfer math, and XML topology parsing. They also cover channel and buffer sizing, transport selection, the filter operator grammar, socket limits, and how a Kubernetes `TopologyAffinityError` gets resolved. The source notes that these steps were not run on a live cluster, so treat the output below as the reference run and compare your own output against it.

Run the lab with the one command below. It prints one line for each check, so you can see which part of the chapter each check covers. Then compare your output with the reference run that follows, line by line.

```bash
python3 -B code/part12/nccl_topology_channels_env_lab.py
```

```text
=== Chapter 12.16 Lab: NCCL Topology, Channels, Transports, and Environment Variables ===
  [PASS] All 7 NCCL topology path levels (LOC, NVL, C2C, PIX, PXB, PHB, SYS) are cataloged
  [PASS] Strict NCCL topology path cost ordering: NVL (10) < C2C (15) < PIX (30) < PXB (50) < PHB (80) < SYS (200)
  [PASS] normalize_topo_label maps NV4, NV12, NV18 to NVL and X to LOC
  [PASS] score_topology_path ranks NV4 (NVL, 900 GB/s) strictly faster than SYS (28 GB/s)
  [INFO] 500 MB transfer: NVLink (900 GB/s)=0.56 ms vs SYS (28 GB/s)=17.86 ms (32.14x slower); Table 4-2 SM busy: 60.0% -> 90.0%, iter time: 100.0 ms -> 70.0 ms
  [PASS] V2 Ch10: 500 MB (0.5 GB) transfer takes 0.56 ms on NVLink (900 GB/s) vs 17.86 ms (~18 ms, 32.14x slower) on SYS (28 GB/s)
  [PASS] ASP Ch4 Table 4-2: Topology-aware + overlapped NCCL raises SM busy from 60% to 90% and cuts iteration time from 100 ms to 70 ms (-30%)
  [INFO] Parsed topology.xml GPU-to-NIC paths: {(0, 'mlx5_0'): 'PIX', (0, 'mlx5_1'): 'SYS', (1, 'mlx5_0'): 'PXB', (1, 'mlx5_1'): 'SYS', (2, 'mlx5_0'): 'SYS', (2, 'mlx5_1'): 'PIX'}
  [PASS] V6 Ch2 & ASP Ch4: topology.xml parser identifies GPU0<->mlx5_0 as PIX (same switch 0000:01:00.0, 400000 Mbps / 800000 Mbps, gdr=1)
  [PASS] V6 Ch2 & ASP Ch4: topology.xml parser identifies GPU1<->mlx5_0 as PXB (same root 0000:00:00.0, different switch) and GPU0<->mlx5_1 as SYS (cross NUMA 0->1)
  [INFO] Channels & buffers: 16 ch @ 4 MiB = 128.0 MiB (16.0 SM blocks = 12.12% of 132 H100 SMs, leaving 116 SMs / 87.88%); 8 ch = 6.06%; 32 ch @ 16 MiB = 1024.0 MiB (24.24%); zero-copy registered = 4 ch (saved 12 SM blocks)
  [PASS] ASP Ch4: Default NCCL_BUFFSIZE=4,194,304 B (4 MiB) across 16 channels (2 peers/ch) uses 16 SM blocks (12.12% of 132 H100 SMs, leaving 87.88%) and 128 MiB buffer memory
  [PASS] ASP Ch4: NCCL_MIN_NCHANNELS=4 and NCCL_MAX_NCHANNELS=8 clamp 16 detected channels to 8 channels (6.06% of 132 SMs, 128 MiB at 8 MiB NCCL_BUFFSIZE); 32 channels @ 16 MiB uses 24.24% SMs and 1024.0 MiB
  [PASS] ASP Ch4: Persistent zero-copy buffer registration (ncclCommRegister) cuts NVLS channels from 16 to 4, saving 12 SM blocks (3.03% of 132 SMs)
  [PASS] All 6 NCCL transport classes (P2P, SHM, NET_IB, NET_SOCKET, NVLS, COLLNET) are cataloged
  [PASS] Intra-node NV18 selects P2P/IPC by default and NVLS when NVSwitch + NCCL_NVLS_ENABLE=1 are present
  [PASS] ASP Ch4: Multi-Node NVLink (NCCL_MNNVL_ENABLE=1) on GB200/GB300 NVL72 selects MNNVL NVLS/P2P across trays
  [PASS] ASP Ch4: Setting NCCL_P2P_DISABLE=1 (or crossing SYS without NCCL_P2P_LEVEL=SYS) forces fallback to SHM (/dev/shm host staging)
  [PASS] V6 Ch2 & ASP Ch4: Inter-node PIX GPU-NIC with nvidia_peermem loaded enables NET/IB/GDRDMA (GPUDirect RDMA)
  [PASS] V6 Ch2 & ASP Ch4: Missing nvidia_peermem or SYS GPU-NIC path disables GPUDirect RDMA and forces host-staged NET/IB
  [PASS] ASP Ch4: NCCL_COLLNET_ENABLE=1 enables CollNet/SHARP on Quantum IB switches, while NCCL_SHARP_DISABLE=1 forces fallback to NET/IB
  [PASS] V6 Ch2 & ASP Ch4: NCCL_IB_DISABLE=1 (or missing /dev/infiniband) falls back to NET/Socket (TCP)
  [PASS] NCCL_SOCKET_IFNAME prefix match: 'ib' selects ['ib0', 'ib1'] and 'eth0' selects ['eth0', 'eth0.100']
  [PASS] NCCL_SOCKET_IFNAME exact match ('='): '=eth0' selects only ['eth0'] and excludes 'eth0.100'
  [PASS] NCCL_SOCKET_IFNAME exclude prefix ('^'): '^docker,lo,eth' leaves only ['ib0', 'ib1']
  [PASS] NCCL_SOCKET_IFNAME exclude exact ('^='): '^=lo,docker0,eth0' excludes exact 'eth0' but keeps 'eth0.100' and 'eth1'
  [PASS] NCCL_IB_HCA filter: 'mlx5_0,mlx5_1' selects rails 0-1, '=mlx5_0:1' matches exact port, and '^mlx5_bond' excludes bond devices
  [INFO] Socket transport limits: 2x2=4 sockets (2x800G=1.6 Tbps); 8x8=64 sockets (4x800G=3.2 Tbps); 16x8=128 (within_64=False)
  [PASS] ASP Ch4 p.223 & p.299: 2 threads * 2 sockets = 4 connections; 2x 800 Gbps NICs yield 1.6 Tbps and 4x 800 Gbps NICs yield 3.2 Tbps
  [PASS] ASP Ch4 p.299 & p.617-618: NCCL_NSOCKS_PERTHREAD * NCCL_SOCKET_NTHREADS <= 64 passes for 8*8=64 and flags 16*8=128
  [INFO] K8s Topology Manager (single-numa-node, 128 cores, 8 GPUs): 16 cores/pod -> status=TopologyAffinityError, free_cores=[0, 14]; 12 cores/pod -> status=AllPodsRunning (8/8 pods admitted)
  [PASS] V7 Ch8: On a 128-core (2x64), 8-GPU (2x4) server with 2 OS cores used on NUMA 1, requesting 16 cores/pod triggers TopologyAffinityError when 14 cores remain
  [PASS] V7 Ch8 & ASP Ch4: Reducing request to 12 cores/pod schedules all 8 pods within strict single-numa-node bounds with NCCL_IGNORE_CPU_AFFINITY=1
  [PASS] Invalid topology path label raises NCCLTopologyEnvError

Summary: 29 passed, 0 failed
```

Each line should read PASS or INFO, and the summary should show 29 passed and 0 failed. If a line fails, go back to the section of this chapter that covers it.

If a check fails on your machine, do not change the lab first. Read the section that matches the failing line, confirm the value you have on screen, and only then decide whether the chapter or your environment is the source of the difference.

### Common first mistakes (6.28)

These are the five habits this chapter keeps coming back to. Each one is easy to fix once you can name it. Read the list once for the names, then read it again against the manifest you are about to launch.

1. Treating an unprefixed interface filter as an exact match. Without the leading `=`, NCCL reads `NCCL_SOCKET_IFNAME` tokens as prefixes, so the filter also catches the base interface's VLAN sub-interfaces. The result is a bootstrap connection on a network you did not intend. Use `=` for exact inclusion, `^` for prefix exclusion, and `^=` for exact exclusion.
2. Tuning socket thread variables to speed up InfiniBand RDMA. `NCCL_NSOCKS_PERTHREAD` and `NCCL_SOCKET_NTHREADS` affect only the NET/Socket TCP path. They have no effect when NCCL runs over NET/IB RDMA, so changing them will not help an RDMA job. Setting their product above 64 also breaks the hard per-communicator socket limit.
3. Leaving debug tracing or a peer-to-peer disable flag in a production manifest. `NCCL_P2P_DISABLE=1` forces all intra-node NVLink traffic through host shared memory. `NCCL_DEBUG=TRACE` serializes collective launches behind heavy console I/O. Use `NCCL_DEBUG=INFO` with `NCCL_DEBUG_SUBSYS=INIT,GRAPH,ENV` instead, so logging happens only once, during communicator initialization.
4. Writing topology XML by hand from scratch. Minimal snippets often omit the CPU architecture or PCIe link attributes that NCCL requires, and then NCCL rejects the file. Capture a real file first with `NCCL_TOPO_DUMP_FILE`, and edit the PCIe switch hierarchy from that baseline.
5. Re-creating NCCL communicators inside the training loop. Calling `init_process_group` and `destroy_process_group` on every step adds 48.0 ms of bootstrap overhead to a 0.5 ms collective. That mistake wastes 98.97% of step time. Creating 32 separate communicators on 32 GPUs can also stall startup for two to three minutes instead of two to three seconds.

Read these five against your own manifests, and remove any habit you find in them.

### Exercises (6.28)

The six exercises below share one set of parameters, which appears in the block at the end of this section. Each exercise names the lab function to call, so you can check your reasoning against the code.

Work through them in order if you are new to NCCL. Each one builds on the idea in the one before it, and each names the lab function you can call to check your answer.

1. How much does a slow path cost? Use the `nvidia-smi topo -m` matrix in section 1.2 and the parameters below. Rank the seven NCCL topology levels from lowest cost to highest. Compute the transfer time for a 500 MB tensor over NV4. Compute the same transfer over SYS. Find the slowdown between the two. Last, give the SM utilization and iteration time before and after a topology-aware overlapped schedule.
2. Which GPU and NIC pairs can use GPUDirect RDMA? Run `parse_nccl_topo_xml` on the dual-socket XML below. Find the NCCL path level for each of the four GPU-to-NIC pairs. Say which pairs qualify when `NCCL_NET_GDR_LEVEL` is PIX. Then say which pairs qualify when it is PXB.
3. What does a channel cost? Run `evaluate_channels_and_buffers` on the 132-SM H100 configurations below. For the default 16-channel ring, calculate the thread blocks used. Calculate the share of H100 SMs they occupy. Calculate the channel buffer memory in MiB. Repeat the calculation for the clamped 8-channel ring. Repeat it once more for the zero-copy registered NVLS configuration.
4. Which transport will NCCL pick? Run `select_nccl_transport` on each of the five scenarios below. For each one, give the selected transport. Give the log prefix. Say whether GPUDirect RDMA is on.
5. Which interfaces will a filter match? Run `evaluate_nccl_filter` on each filter expression below. List the interfaces and HCAs it matches. Run `evaluate_socket_transport_limits` on the three thread-and-socket pairs. Check each total against the 64-socket ceiling. Last, calculate the aggregate bandwidth in Tbps for two 800 Gbps NICs and for four.
6. Why are pods rejected on a 128-core server? Run `evaluate_k8s_numa_pod_scheduling` on the 8-GPU server below. Show why 8 pods requesting 16 CPU cores and 1 GPU each hit `TopologyAffinityError`. Give the free cores and free GPUs left on each NUMA node. Find the largest whole-number CPU request per pod that admits all 8 pods. Last, explain why `NCCL_IGNORE_CPU_AFFINITY=1` is needed.

```text
Exercise input parameters and reference specifications:
- Ex 1 (path and step math):   GPU0<->GPU1 and GPU2<->GPU3 = NV4 (900 GB/s); GPU0<->GPU2 = SYS (28 GB/s); payload = 500 MB (0.5 GB);
                               unoverlapped SYS schedule = 60% SM busy, 100.0 ms step vs overlapped hierarchical = 90% SM busy, 70.0 ms step.
- Ex 2 (XML topology graph):   numaid="0" root <pci busid="0000:00:00.0"> has <pci busid="0000:01:00.0"> (GPU 0, mlx5_0 @ 400000 Mbps, gdr="1")
                               and <pci busid="0000:02:00.0"> (GPU 1); numaid="1" has <pci busid="0000:81:00.0"> (GPU 2, mlx5_1).
                               Evaluate pairs: (GPU 0, mlx5_0), (GPU 1, mlx5_0), (GPU 0, mlx5_1), (GPU 2, mlx5_1) at PIX vs PXB.
- Ex 3 (channels and buffers): H100 (132 SMs), 2 peer slots per channel:
                               (a) 16 auto channels, NCCL_BUFFSIZE = 4,194,304 B (4 MiB)
                               (b) NCCL_MIN_NCHANNELS=4, NCCL_MAX_NCHANNELS=8, NCCL_BUFFSIZE = 8,388,608 B (8 MiB)
                               (c) Persistent zero-copy registration (ncclCommRegister) on the 16-channel 4 MiB baseline (16 -> 4 channels)
- Ex 4 (transport matrix):     (a) Intra-node NV18 with NCCL_P2P_DISABLE=0 vs NCCL_P2P_DISABLE=1
                               (b) Inter-tray GB200 NVL72 with NCCL_MNNVL_ENABLE=1 and NCCL_NVLS_ENABLE=1
                               (c) Inter-node PIX GPU-to-NIC with nvidia_peermem loaded vs unloaded
                               (d) Inter-node PIX on Quantum IB with NCCL_COLLNET_ENABLE=1 and NCCL_SHARP_DISABLE=0 vs 1
                               (e) Inter-node with NCCL_IB_DISABLE=1
- Ex 5 (filters and sockets):  Interfaces = ["lo", "docker0", "eth0", "eth0.100", "eth1", "ib0", "ib1"] with "eth0", "=eth0", "^docker,lo,eth", "^=lo,docker0,eth0"
                               HCAs = ["mlx5_0:1", "mlx5_1:1", "mlx5_2:1", "mlx5_3:1", "mlx5_bond_0:1"] with "^mlx5_bond" and "=mlx5_0:1"
                               Socket pairs (nsocks_perthread, socket_nthreads) = (2, 2), (8, 8), (16, 8); NICs = 2x 800 Gbps and 4x 800 Gbps.
- Ex 6 (K8s NUMA affinity):    128 CPU cores (64 on NUMA 0, 64 on NUMA 1), 8 GPUs (4 per NUMA), single-numa-node policy,
                               2 OS/DaemonSet cores on NUMA 1; compare 8 pods at 16 cores/pod vs 12 cores/pod (max 15 cores/pod).
```

### Interview angles (6.28)

These three questions come up when an interviewer wants to know whether you can read NCCL's behaviour in a live job, not just recite its settings. Each answer below starts with the mechanism, then gives the check you would run, so you can explain both in the same breath.

1. "How does NCCL decide between P2P, SHM, NET/IB, and NET/Socket, and how do you prove in 60 seconds which one your job is actually using?"
   Start from the graph NCCL builds out of the sysfs PCIe tree, the NVML NVLink status, and the RDMA device list. Intra-node ranks use NVLS when NVSwitch and `NCCL_NVLS_ENABLE=1` are present. They use P2P when the path cost is at or below `NCCL_P2P_LEVEL` and `NCCL_P2P_DISABLE=0`. Otherwise they fall back to SHM in `/dev/shm`. Inter-node ranks use CollNet/SHARP on Quantum IB, or NET/IB with GPUDirect RDMA when `nvidia_peermem` is loaded and the GPU-to-NIC distance is within `NCCL_NET_GDR_LEVEL`. If GDR fails, they use host-staged NET/IB, and if RDMA verbs fail, they fall back to NET/Socket TCP. To prove it in 60 seconds, export `NCCL_DEBUG=INFO` and `NCCL_DEBUG_SUBSYS=INIT,GRAPH,ENV`, then read the Channel 00 log lines. The strong answer is the log check itself, because it shows you looked at the running job instead of guessing from the settings.
2. "Why does increasing `NCCL_MAX_NCHANNELS` or `NCCL_BUFFSIZE` sometimes make a distributed training step slower or crash with OOM?"
   This question tests whether you see that channels cost more than bandwidth. Every channel is backed by one CUDA thread block, which occupies one SM while the collective runs. It also holds peer FIFO buffers in GPU HBM. On a 132-SM H100, moving from 16 channels to 32 raises SM occupancy from 12.12% to 24.24%, and it takes SMs away from overlapped backward-pass GEMM kernels. Raising `NCCL_BUFFSIZE` to 16 MiB at 32 channels also uses 1,024 MiB of HBM per communicator, across every active process group. Zero-copy registration works the other way. Calling `ncclCommRegister` with NVLS cuts channels from 16 to 4, leaves 3.03% SM occupancy, and frees 12 SM blocks for compute. So you tune channels against two budgets at once, the SMs and the HBM.
3. "After enabling `--topology-manager-policy=single-numa-node` on 128-core, 8-GPU servers, pods 5–8 fail with `TopologyAffinityError` even though 4 GPUs are idle. Why, and how do you fix it?"
   Think of this question as a placement problem with a counting trap at the end. The `single-numa-node` policy needs a pod's CPU cores, GPU, and SR-IOV NIC VF to come from the same physical NUMA node. Each socket has 64 cores and 4 GPUs. At 16 cores per pod, four pods use up all 64 cores on NUMA 0. On NUMA 1, OS and kubelet daemons use 2 cores, which leaves 62 free. Three pods take 48 of those, so 14 cores remain, two short of the 16 the eighth pod needs. Do not downgrade to `best-effort`, which permits 32.14x slower SYS crossings. Instead, reduce the pod CPU request to 12 cores and set `NCCL_IGNORE_CPU_AFFINITY=1`. A strong answer names the policy, shows the arithmetic, and gives the fix in that order.

### Checkpoint questions (6.28)

<details>
<summary>**1. In what exact order does NCCL rank hardware interconnect path costs from fastest to slowest?**</summary>

Think of NCCL's seven levels as a ladder, from the cheapest hop to the most expensive one:

```text
LOC (X, self, cost 0) < NVL (NV4/NV12/NV18 NVLink/NVSwitch, cost 10) < C2C (NVLink-C2C, cost 15) < PIX (single PCIe switch, cost 30) < PXB (multiple PCIe switches, cost 50) < PHB (PCIe host bridge on same NUMA node, cost 80) < SYS (cross-socket UPI / Infinity Fabric, cost 200)
```
</details>

<details>
<summary>**2. How long does a 500 MB (0.5 GB) GPU-to-GPU transfer take over a 900 GB/s NVLink path versus a 28 GB/s SYS path, and what is the slowdown factor?**</summary>

Over NVLink at 900 GB/s, a 0.5 GB transfer takes 0.56 ms. Over the cross-socket SYS path at 28 GB/s, the same transfer takes 17.86 ms, roughly 18 ms. That makes SYS **32.14x slower** (more than 30x).
</details>

<details>
<summary>**3. What is the difference between PIX, PXB, and PHB in nvidia-smi topo -m and NCCL path scoring?**</summary>

When you see PIX in the matrix, the path stays within a single PCIe switch (`class="0x060400"`). PXB crosses several cascaded PCIe switches, but it never reaches the CPU host bridge. PHB goes through the CPU PCIe host bridge or root complex inside one NUMA socket.
</details>

<details>
<summary>**4. How does PCIe Access Control Services (ACS) break GPUDirect P2P and GPUDirect RDMA, and how does it appear in nvidia-smi topo -m?**</summary>

When PCIe ACS is enabled in the BIOS, switches cannot route peer-to-peer traffic directly between downstream ports. Every packet has to climb to the CPU root complex and IOMMU instead. In `nvidia-smi topo -m`, that shows up as SYS or PHB where you expect PIX. GPUDirect RDMA is disabled, and throughput collapses.
</details>

<details>
<summary>**5. How do you capture NCCL's auto-detected hardware graph and inject a corrected topology in a virtualized or OEM HGX environment?**</summary>

On a working run, you set `NCCL_TOPO_DUMP_FILE=/tmp/topo.xml` to dump the XML that NCCL discovered. Then edit the PCIe switch hierarchy so each GPU and its local rail NIC sit under the same switch and score as PIX. Finally, load the corrected file at runtime with `NCCL_TOPO_FILE=/etc/nccl/topology.xml`.
</details>

<details>
<summary>**6. What is an NCCL channel, and how does the number of active channels affect GPU Streaming Multiprocessor (SM) compute resources?**</summary>

An NCCL channel is an independent parallel subring or subtree pipeline that runs a collective across the hardware links. Each active channel launches **1 CUDA thread block** on one GPU SM. On a 132-SM H100, 16 channels take 16 SMs, or 12.12% of the GPU. So channels trade compute SMs for communication bandwidth during overlapped execution.
</details>

<details>
<summary>**7. How does persistent zero-copy user buffer registration (ncclCommRegister with ncclMemAlloc) change channel and SM usage on NVSwitch systems?**</summary>

Zero-copy registration lets NVLS and NCCL work directly on the registered user tensor, so no SM-staged copies are needed. That cuts the channel count from **16 channels down to 4 channels**, which is 3.03% of 132 H100 SMs. It also frees **12 SM thread blocks** per GPU for model computation.
</details>

<details>
<summary>**8. What is the recommended starting value for NCCL_BUFFSIZE, and how do you calculate the per-communicator GPU HBM footprint of channel buffers?**</summary>

The default and recommended starting value is **4 MB** (`4 MiB` = `4,194,304` bytes). To get the per-communicator footprint, multiply the active channels, the peer slots, and the buffer size: C_active x P_peers x NCCL_BUFFSIZE. For 16 channels with 2 peers each at 4 MiB, that comes to 128.0 MiB.
</details>

<details>
<summary>**9. What happens to intra-node collective performance if NCCL_P2P_DISABLE=1 is left enabled in production?**</summary>

Setting `NCCL_P2P_DISABLE=1` turns off direct GPU-to-GPU peer transfers over NVLink and PCIe BAR1. If you leave it on, every intra-node transfer falls back to SHM in `/dev/shm`. Latency rises from a few microseconds to tens of microseconds, and bandwidth drops from hundreds of GB/s to tens of GB/s.
</details>

<details>
<summary>**10. Why do multi-GPU containers in Docker or Kubernetes sometimes fail with "Call to posix_fallocate failed : No space left on device" during NCCL initialization?**</summary>

When NCCL uses the SHM transport, it stages its buffers inside `/dev/shm`. Docker and Kubernetes default that mount to 64 MiB, and it runs out quickly. Pass `--shm-size=16g` to Docker, or mount a 16 to 64 GiB in-memory `emptyDir` at `/dev/shm` in Kubernetes.
</details>

<details>
<summary>**11. What does NCCL_NET_GDR_LEVEL control, and what happens when the GPU-to-NIC path exceeds that level?**</summary>

`NCCL_NET_GDR_LEVEL` sets the furthest topological distance between a GPU and an RDMA NIC at which NCCL still permits GPUDirect RDMA. The default is PIX or PXB. Past that level, a PHB or SYS path disables GPUDirect RDMA on that link, and RDMA buffers are staged through host CPU RAM.
</details>

<details>
<summary>**12. How does PXN (controlled by NCCL_CROSS_NIC=2) avoid cross-socket SYS traffic on multi-rail NVSwitch servers?**</summary>

Suppose a GPU on NUMA 0 must send through a NIC rail attached to NUMA 1. PXN first moves the payload over NVLink or NVSwitch, at 900 to 1,800 GB/s, to a proxy GPU on NUMA 1 that sits PIX-local to the target NIC. That proxy then does GPUDirect RDMA through its local PCIe switch, so the traffic never crosses the CPU UPI link.
</details>

<details>
<summary>**13. What is the difference between standard GPUDirect RDMA and InfiniBand GPUDirect Async (IBGDA)?**</summary>

Standard GPUDirect RDMA skips host RAM on the data path between the NIC and GPU BAR1. Its control path still depends on a CPU proxy thread, which posts RDMA work requests and polls completion queues. With IBGDA, the control path moves to the GPU too. GPU SMs post the work descriptors and ring the NIC doorbell themselves.
</details>

<details>
<summary>**14. Which environment variables control Multi-Node NVLink (MNNVL), NVSwitch SHARP (NVLS), and InfiniBand SHARP (CollNet)?**</summary>

`NCCL_MNNVL_ENABLE=1` turns on Multi-Node NVLink across GB200 and GB300 NVL72 rack domains. `NCCL_NVLS_ENABLE=1` controls NVLink SHARP, which does in-switch reduction and multicast on NVSwitch. `NCCL_COLLNET_ENABLE=1` enables InfiniBand CollNet and SHARP switch reduction. `NCCL_SHARP_DISABLE=1` turns SHARP off, which is useful for A/B testing or troubleshooting.
</details>

<details>
<summary>**15. Given interfaces ["lo", "docker0", "eth0", "eth0.100", "eth1", "ib0"], what is the difference between NCCL_SOCKET_IFNAME=eth0, =eth0, ^docker,lo,eth, and ^=lo,docker0,eth0?**</summary>

Each line shows what one filter matches against that interface list.

```text
- eth0 (prefix include):          matches ["eth0", "eth0.100"]
- =eth0 (exact include):          matches ["eth0"] only
- ^docker,lo,eth (prefix exclude): excludes lo, docker0, and all eth*, leaving ["ib0"]
- ^=lo,docker0,eth0 (exact exclude): excludes exact lo, docker0, and eth0, keeping ["eth0.100", "eth1", "ib0"]
```
</details>

<details>
<summary>**16. What is the hard upper limit on NCCL_NSOCKS_PERTHREAD x NCCL_SOCKET_NTHREADS, and which transport do those variables affect?**</summary>

The product must stay at or below **64**: NCCL_SOCKET_NTHREADS x NCCL_NSOCKS_PERTHREAD is at most 64. That is NCCL's built-in per-communicator TCP socket limit. These two variables tune **only** the NET/Socket TCP transport. They do not touch NET/IB RDMA data paths.
</details>

<details>
<summary>**17. Why should you set NCCL_IGNORE_CPU_AFFINITY=1 when launching multi-GPU jobs with taskset, Slurm, or MPI?**</summary>

If a process inherits a narrow mask, such as a single core, NCCL's background proxy threads are forced onto that one core and compete with each other. Bind the process to its NUMA domain and set `NCCL_IGNORE_CPU_AFFINITY=1`. NCCL can then spread its worker threads across all the cores of the local NUMA node.
</details>

<details>
<summary>**18. Why does a routine node reboot sometimes drop 8-GPU AllReduce busbw from ~800 GB/s to ~90 GB/s without crashing the training job?**</summary>

If `nvidia-fabricmanager` fails to start after a reboot, or an NVLink fails to initialize, NCCL falls back quietly. NVLink at 800 to 900 GB/s gives way to PCIe at roughly 90 GB/s across the pairs. The log shows `NCCL INFO Using PCIe interface`, and the job keeps running rather than crashing.
</details>

<details>
<summary>**19. Compare the four Kubernetes kubelet Topology Manager policies: none, best-effort, restricted, and single-numa-node.**</summary>

`none` ignores NUMA locality altogether. `best-effort` tries for NUMA alignment, but it admits split pods when local capacity runs out. `restricted` rejects pods that cannot line up with the minimum theoretical number of NUMA nodes. `single-numa-node` demands that CPUs, memory, GPUs, and SR-IOV NICs all sit on one NUMA node, and the kubelet rejects the pod with `TopologyAffinityError` if they do not.
</details>

<details>
<summary>**20. How does the NVIDIA Network Operator provide hardware-isolated GPUDirect RDMA in a multi-tenant Kubernetes cluster?**</summary>

The NVIDIA Network Operator deploys the MOFED or DOCA driver, `nvidia-peermem`, Multus CNI, and the SR-IOV Network Operator. Through `SriovNetworkNodePolicy` and `SriovNetwork`, it hands dedicated PCIe virtual functions, with hardware VLAN tags and NUMA topology hints, to tenant pods.
</details>

## 6.29 nccl-tests and fabric benchmarking

### Basics before you start

In simple words, a fabric is the network that joins the GPU servers. On an AI cluster the fabric is high-speed InfiniBand or RoCE (RDMA over Converged Ethernet). Its links are rated in gigabits per second (Gbps) or gigabytes per second (GB/s). One byte is eight bits, so 400 Gbps is about 50 GB/s.

A benchmark is a test that measures how fast something can go. A good benchmark runs one layer at a time. That way, a slow number points to one layer and not to the whole stack.

Some terms come up in this part.

- Tier. One level of the test ladder. Each tier adds one more layer on top of the one below.
- RDMA. Remote direct memory access. A network card moves data straight into another machine's memory, and the CPU does not copy each byte.
- perftest. A set of small tools, such as `ib_write_bw`, that test the raw RDMA wire between two cards.
- nvbandwidth. A tool that measures copy speed inside one server, between the GPU and host memory and between GPUs.
- nccl-tests. A set of programs that run NCCL collectives, such as AllReduce, with no training code around them.
- Collective. A step where many GPUs share data at once. AllReduce, AllGather and ReduceScatter are common examples.
- algbw. Algorithmic bandwidth. It is the tensor size divided by the time taken. It counts the logical data only.
- busbw. Bus bandwidth. It is algbw multiplied by a factor that counts the real hops. It can be compared with the link speed on the spec sheet.
- Rank. One process that owns one GPU, or one slot in a collective.
- `#wrong`. A column in nccl-tests output that counts values that came out wrong. It must stay at zero.
- Straggler. One slow rank that makes every other rank wait.
- Warmup. Untimed runs at the start of a benchmark. They let caches, compilers and buffers settle before the clock starts.
- MFU (Model FLOPs Utilization). The share of the hardware's peak math speed that the training job really uses for useful work.

A small example helps. A cluster reports a slow training job. The team runs `iperf3` and sees 100 Gbps, so they assume the network is fine. But `iperf3` uses the normal TCP path, which training does not use. The right first test is an RDMA test on the wire, followed by an NCCL test on the collectives.

### 1. The three-tier fabric validation hierarchy (`nvbandwidth`, `perftest`, `nccl-tests`)

Suppose a multi-node job runs 40% to 60% slower than expected. Your first instinct may be to open the training script, but that skips fault isolation. One symptom, such as slow AllReduce completion, can come from many places. A motherboard PCIe lane may have failed, an MPO fiber connector may be dirty, or a peer-memory module may be missing. A stopped `nvidia-fabricmanager` daemon, or fragmented gradient buckets in the framework, can cause it too. To prove which layer is responsible, benchmark the stack in four sequential tiers, from the physical silicon up to the framework.

Picture the on-call engineer who gets the page. The job is slower than the plan, and the training code looks fine. The first temptation is to tune the framework, but that step skips the question that matters, which is where the time goes. Each tier below answers a narrower question than the one before it, so you can rule out whole layers quickly.

```mermaid
flowchart TD
    T1["Tier 1: Intra-Node Bus<br/>nvbandwidth & topo -m"] --> T2A["Tier 2a: Host RDMA Wire<br/>ib_write_bw & ib_write_lat"]
    T2A --> T2B["Tier 2b: GPUDirect RDMA<br/>ib_write_bw --use_cuda"]
    T2B --> T3A["Tier 3a: Single-Node NCCL<br/>all_reduce_perf -g 8"]
    T3A --> T3B["Tier 3b: Multi-Node NCCL<br/>mpirun / srun nccl-tests"]
    T3B --> T4["Tier 4: Application Profile<br/>PyTorch Profiler & nsys"]
```

Each row of the table below is one tier. It gives the tool to run, the healthy baseline, and the failure signature to look for. Read the failure signature column when a number falls short of its baseline.

| Validation tier | Primary binary / tool | Target subsystem | Healthy reference baseline | Diagnostic failure signature |
|---|---|---|---|---|
| **Tier 1: Intra-node motherboard and NVLink** | `nvbandwidth -t device_to_host_memcpy_ce`, `nvidia-smi topo -m`, `nvidia-smi nvlink --status` | PCIe Gen5 x16 root complex and switches, and intra-node NVLink / NVSwitch fabric | `50–60 GB/s` D2H/H2D on PCIe Gen5 x16 (`64 GB/s` raw); `~25 GB/s` per A100 NVLink3 (`~600 GB/s` total); `900 GB/s` H100 NVLink4; `1.8 TB/s` (`18 x 100 GB/s`) B200 NVLink5 | `25–30 GB/s` D2H indicates PCIe downtrained from `x16` to `x8` (`lspci -vv` `LnkSta`); `PIX` missing, or NVLink below `20 GB/s`, or `inactive` |
| **Tier 2a: Physical RDMA wire (host RAM)** | `ib_write_bw --report_gbits --duration 30`, `ib_write_lat`, `ib_send_lat`, `ibstat`, `mlxlink` | HCA (`mlx5_0..mlx5_7`), optical transceivers, cables, and switch ASICs | `~390 Gbps` (`48.75 GB/s`, `97.5%` of `400G NDR` `50 GB/s` line rate); stable few-microsecond latency (`1–5 µs`) and zero counter deltas | `~195 Gbps` (about `200 Gbps`) indicates link width downtrained (`4x` to `2x`) or a rate downshift; rising `symbol_error` or `PortXmitWait` |
| **Tier 2b: GPUDirect RDMA wire (GPU HBM)** | `ib_write_bw -d mlx5_0 --use_cuda=0`, `lsmod \| grep nvidia_peermem` | GPU BAR1 to NIC DMA across a shared PCIe switch (`PIX`) | Matches Tier 2a (`~385–390 Gbps` on `400G NDR`) when the GPU and NIC share a local PCIe switch (`PIX`, same NUMA node) | Host RDMA is `390 Gbps` but `--use_cuda` drops to `80–120 Gbps`: `nvidia_peermem` unloaded, PCIe ACS enabled, or `SYS` cross-socket pairing |
| **Tier 3a: Single-node collectives** | `./build/all_reduce_perf -b 8M -e 8G -f 2 -g 8` | Intra-node NCCL P2P, SHM and NVLS channels, and NVSwitch routing | `busbw` approaches the NVLink rating at `32 MiB to 512 MiB` and above (for example `95.18 GB/s` on a PCIe or hybrid baseline; `750–800+ GB/s` on 8x H100 NVSwitch) | `busbw` stuck at `20–90 GB/s` on an NVSwitch node: `nvidia-fabricmanager` down, ACS enabled, or `NCCL_P2P_DISABLE=1` or `NCCL_SHM_DISABLE=1` left set |
| **Tier 3b: Multi-node collectives** | `mpirun` or `srun` with `all_reduce_perf`, `all_gather_perf`, `reduce_scatter_perf`, `alltoall_perf` | Multi-rail NCCL rings and trees, SHARP / CollNet, RoCEv2 GID, PFC and ECN | Multi-node `busbw` at or near your own saved baseline. The `80%` figure is a tunable policy, not a vendor number (illustrative worked example only: `~361.36 GB/s` across `8 x 400G` NDR rails) | Multi-node `busbw` drops to `58.2 GB/s` (`61.15%` of `95.18 GB/s`, failing the `80%` gate) or `2.0 GB/s` (`NET/Socket` TCP fallback instead of `NET/IB`) |
| **Tier 4: Framework and application loop** | `torch.profiler`, `nsys profile --trace=cuda,nvtx,osrt`, `ncu`, `TrainingBenchmark` | DDP `bucket_cap_mb` (`25 MB` default), stream overlap, dataloader `num_workers` | `> 80%` GPU utilization, `40%–60%` MFU (`43.48%` or `48%`), `70%–90%+` scaling efficiency, `under 10%` dataloader time | Tiers 1–3 pass at `1 GiB`, but training is `40%` slow: the model issues thousands of `256 KB` AllReduce calls (fix `bucket_cap_mb` from `25 MB` to `50 MB`) |

The table shows the order of the work. Each tier adds one more layer on top of the one below it, so the first failing row names the layer to fix.

Think of the table as a ladder you climb from the floor. The bottom rung is the silicon and the top rung is your application. You do not climb to the next rung until the current one passes. If a rung fails, the problem is on that rung or one below it, so you never need to look above it until the failure is fixed.

#### Why `iperf3` cannot validate an AI fabric

Engineers used to standard web infrastructure often reach for `iperf3`, `iftop` or `nload` when a cluster feels slow. Then they are surprised when those tools miss the problem. Those utilities are useful only for initial management-network reachability or coarse Ethernet sanity checks.

Many engineers come from web operations, where a network test with a generic tool tells them most of what they need. The habit is reasonable there. On an AI cluster it is misleading, because the traffic patterns, the hardware path and the software stack are all different from a web service. The same tool can report a healthy link while the training job crawls.

The `iperf3` binary sends its packets through the Linux kernel TCP/IP socket stack. That stack brings context switches, socket buffer copies and software interrupts. These bottleneck the host CPU cores long before a high-speed AI link is saturated. Say `iperf3` reports 100 Gbps between two nodes while distributed training achieves only 20 Gbps. The tool still cannot tell you whether the loss comes from host-staged GPU copies, NUMA misalignment or small-message launch overhead.

It helps to picture the path a packet takes. A training job moves tensors from GPU memory to the network card and out to the wire. A TCP test moves bytes through the operating system, which copies them into socket buffers and hands them to the kernel. The two paths share little beyond the wire itself, so a good result on one says little about the other.

For InfiniBand and RoCEv2 fabrics, Tier 2 validation always uses the OpenFabrics `perftest` suite. These binaries post Verbs work queue elements directly to the host channel adapter hardware queues, bypassing the operating system kernel entirely. A verbs work queue element is one request that the RDMA hardware carries out. The numbers below show the ceiling you hit with each tool.

Think of `perftest` as a tool that talks to the card the way a driver talks to a loading dock. It queues the work directly on the card and skips the front office of the kernel. That is the same route an AI job takes, so its numbers answer the question you actually have.

```text
Why iperf3 fails on AI fabrics vs RDMA perftest:
- Coarse Ethernet / TCP ceiling: ~100 Gbps (~12.5 GB/s), bottlenecks host CPU cores well below
  200 Gbps (~200 GB/s aggregate multi-rail) or 400 Gbps (50 GB/s per port) RDMA links.
- Ambiguity gap: If iperf3 reports 100 Gbps while training gets 20 Gbps, iperf3 never tests
  RDMA Verbs (WQEs) or GPU BAR1 peer memory.
```

If your first tool is `iperf3`, you are testing a path the training job never uses. Start with `perftest` for the wire and `nccl-tests` for the collectives.

In practice this means a short checklist for a new cluster. Check the management network with the simple tool if you like, then move to `perftest` for the wire and to `nccl-tests` for the collectives. Keep the simple tool for reachability questions only.

#### Reading `nvidia-smi topo -m` and InfiniBand port counters before benchmarking

Launching `ib_write_bw` or `nccl-tests` before you check GPU-to-NIC locality can ruin the benchmark before a single packet leaves the node. Suppose you pair a GPU on Socket 0 with an RDMA adapter on Socket 1. Every payload then crosses the CPU inter-socket link before it reaches the wire. Capture the hardware topology and a counter baseline on every participating node before you start load tests.

Picture a delivery van loaded at the wrong dock. Every parcel must cross the building to reach the road, and the cross-building walk slows everything down. A benchmark on a mismatched pair gives the same kind of slow result, and it looks like a fabric problem even though the fabric is fine. Checking the placement first costs little and removes that confusion.

```text
Reference 8-GPU dual-socket H100 SXM node (node-a, node-b) pre-benchmark audit:
- Hardware: 8x H100 80 GB SXM GPUs (NV18: 18 bonded Gen4 NVLinks via NVSwitch)
- NICs:     8x ConnectX-7 (MT4129, firmware 28.39.2048) NDR400 (400 Gb/s = 50 GB/s line rate, mlx5_0..mlx5_7)
- Topology pairings (nvidia-smi topo -m):
  * GPU0 <-> mlx5_0: PIX (single PCIe bridge on NUMA node 0, CPU cores 0-63, 128-191)
  * GPU7 <-> mlx5_7: PIX (single PCIe bridge on NUMA node 1, CPU cores 64-127, 192-255)
  * GPU0 <-> mlx5_7: SYS (crosses PCIe + inter-socket UPI/QPI between NUMA nodes 0 and 1)
- Port state verification (ibstat mlx5_0):
  * Physical state: LinkUp (optical transceiver and cable lock)
  * State: Active (OpenSM assigned Base lid: 7, SM lid: 1, Rate: 400)
  * Failure modes: LinkUp + Initializing = Subnet Manager (sminfo) or P_Key issue;
    Rate: 200 or Rate: 100 on NDR400 = physical lane or speed downshift.
- Counter snapshot (/sys/class/infiniband/mlx5_*/ports/1/counters/*):
  * Data counters climb by billions of 32-bit words: port_rcv_data = 8,823,914,021; port_xmit_data = 8,801,220,117
  * Error counters MUST remain flat (0 delta): symbol_error, link_error_recovery, link_downed,
    port_rcv_errors, local_link_integrity_errors, excessive_buffer_overrun_errors, VL15_dropped.
```

Compare each node's output with this reference before you trust its numbers. Do not run load tests on a node until its topology and counters match the baseline.

When you compare a node with the reference, look at the three parts in order. Check the topology pairings first, because they explain most of the placement problems. Check the port state next, and check the error counters last. An error counter that moves during an idle period is a warning that a cable or optic needs attention.

### 2. nccl-tests architecture, CLI flags, and exact `algbw` versus `busbw` math

When you need to measure collective throughput without Python, autograd or storage getting in the way, run `nccl-tests` (the public repository is `https://github.com/NVIDIA/nccl-tests`). The suite compiles standalone C++ and CUDA binaries for each collective operation. That includes `sendrecv_perf`, `gather_perf`, `scatter_perf` and `hypercube_perf`. Each binary allocates device buffers, sets up the NCCL communicators and times the collective kernels in a tight loop.

Think of `nccl-tests` as a bench press for the collectives. The weight is the message size, the reps are the iterations and the rest between sets is the warmup. Nothing else is in the room, so when the bar moves slowly, you know the problem is in the collective and not in the training script.

#### Core `nccl-tests` CLI flags

The table lists the flags you will use most. Each one changes what the run measures, so read its sizing guidance before you copy a command.

Most of the flags are simple switches, but a few set the shape of the test. The size flags decide the range of messages, the step factor decides the spacing, and the iteration flags decide how many samples each row averages. Read the sizing column before you copy a command from another cluster, because a good value on one fabric can be too short or too long on another.

| Flag | Parameter name | Default | Operational meaning and sizing guidance |
|---|---|---|---|
| `-b <bytes>` | `--minbytes` | `32M` | Starting tensor size in bytes (supports suffixes `K`, `M`, `G`, for example `-b 8` or `-b 8M`). Sweep from `4 KiB–64 KiB` to expose latency and `128 MiB–8 GiB` to saturate bandwidth. |
| `-e <bytes>` | `--maxbytes` | `32M` | Ending tensor size in bytes (for example `-e 128M`, `-e 1G`, `-e 8G`, `-e 10G`). Must be large enough to amortize startup latency (`256 MiB–1 GiB` or more on NVLink4/5 and multi-rail NDR/XDR). |
| `-f <int>` | `--stepfactor` | `1` (disabled) | Multiplicative step factor between message sizes (typically `-f 2` to double size each row: `8M`, `16M`, `32M`, and so on up to `1G`). |
| `-g <int>` | `--ngpus` | `1` | Number of GPUs managed **per process or thread**. Use `-g 8` for a single-process 8-GPU local run, or `-g 1` when launching one MPI or Slurm process per GPU (`--ntasks-per-node=8`). |
| `-t <int>` | `--nthreads` | `1` | Number of CPU threads per process. Total collective ranks n = processes x threads x g. |
| `-w <int>` | `--warmup_iters` | `5` | Untimed warmup iterations executed at each message size before the CUDA event timer starts. Increase to `10–20` on large multi-rack fabrics. |
| `-n <int>` | `--iters` | `20` | Timed measurement iterations averaged per row (use `-n 100` for production burn-in and jitter detection). |
| `-c <0, 1, N>` | `--check` | `1` | Data-integrity verification iteration count (`0` disables checking for fast sweeps; `1` compares collective output against expected math and populates the `#wrong` column). |
| `-d <type>` | `--datatype` | `float` | Element datatype (`int8`, `uint8`, `int32`, `int64`, `half`, `float`, `double`, `bfloat16`, `fp8_e4m3`, `fp8_e5m2`). |
| `-o <op>` | `--op` | `sum` | Reduction operator (`sum`, `prod`, `min`, `max`, `avg`, `all`). |
| `-R <0, 1, 2>` | `--local_register` | `0` | Enables persistent user-buffer registration (`1` = local `ncclCommRegister`, `2` = symmetric `ncclMemAlloc`) to test zero-copy NVLS and SHARP paths. |

The sizes you pick decide what you measure. A sweep that starts small shows latency, and one that reaches the large sizes shows the bandwidth ceiling. Keep both ends in mind when you set `-b` and `-e`.

Think of the sweep as a ruler laid along a road. Short messages show how long a single trip takes, and large messages show how much the road can carry at once. A sweep that only covers one end tells you one half of the story, which is why the default sweep runs from small to large.

#### Deriving `algbw` and `busbw` from first principles

Engineers who read nccl-tests output for the first time often compare the algorithmic bandwidth column directly with the NIC or NVLink spec sheet. They then falsely conclude that their network runs at half speed. For a collective that works on a buffer of S bytes and finishes in t seconds across n ranks, nccl-tests reports two bandwidth metrics. Both columns are in decimal gigabytes per second.

A simple way to avoid this trap is to write down the formula before you read the table. The algorithmic column divides bytes by time. The bus column multiplies that by a factor that depends on the collective and on the number of ranks. Once the formula is on the page, the two columns stop looking like rival numbers.

The first metric is algorithmic bandwidth, written `algbw`. It shows the apparent rate at which the logical collective tensor is processed:

```text
algbw = S / t
```

Think of `algbw` as the speed of a delivery truck measured by the load it carries, not by the number of roads it uses. The bus metric counts the roads. A ring collective uses several roads for each load, so the bus figure is the one that can be compared with the rated speed of a single link.

That ratio divides logical bytes by elapsed seconds. The second metric is bus bandwidth, `busbw`. It accounts for the several physical hops a collective needs across n ranks. It normalizes `algbw` by the minimum per-rank data volume an optimal ring topology must move. That normalization makes `busbw` directly comparable with the hardware's rated link speed, however many GPUs take part.

The division is simple, but the meaning takes a moment to settle. Logical bytes are the size of the tensor the application asked for, not the number of bytes that crossed a wire. The elapsed time is the time the whole collective took on the clock. So the algorithmic figure describes the application's view of the job, and the bus figure describes the hardware's view.

The conversion depends on the collective. Find your collective's row, then multiply `algbw` by its factor to get `busbw`.

The table is easiest to use as a lookup. Start from the binary you ran, find its row, and multiply the algorithmic figure by the factor for your rank count. If your rank count is not in the table, the formula in the third column gives the same answer, so you can compute the factor directly.

| nccl-tests binary | Collective operation | Logical input to output | Per-rank bytes transferred | Exact `busbw` conversion formula | Factor at n=2 | Factor at n=4 | Factor at n=8 | Factor at n=64 | Factor at n=72 |
|---|---|---|---|---|---|---|---|---|---|
| `all_reduce_perf` | AllReduce | S on each rank to reduced S on every rank | 2(n - 1)/n x S | busbw = algbw x 2(n - 1)/n | `1.0000` | `1.5000` | `1.7500` | `1.96875` | `1.972222` (`142/72`) |
| `reduce_scatter_perf` | ReduceScatter | S on each rank to reduced S/n shard per rank | (n - 1)/n x S | busbw = algbw x (n - 1)/n | `0.5000` | `0.7500` | `0.8750` | `0.984375` | `0.986111` (`71/72`) |
| `all_gather_perf` | AllGather | S/n shard per rank to gathered S on every rank | (n - 1)/n x S | busbw = algbw x (n - 1)/n | `0.5000` | `0.7500` | `0.8750` | `0.984375` | `0.986111` (`71/72`) |
| `alltoall_perf` | AllToAll | n distinct S/n chunks exchanged with n peers | (n - 1)/n x S | busbw = algbw x (n - 1)/n | `0.5000` | `0.7500` | `0.8750` | `0.984375` | `0.986111` (`71/72`) |
| `broadcast_perf` | Broadcast | S on root rank to S replicated to n-1 ranks | 1.0 x S | busbw = algbw x 1 | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` |
| `reduce_perf` | Reduce | S on each rank to reduced S on root rank | 1.0 x S | busbw = algbw x 1 | `1.0000` | `1.0000` | `1.0000` | `1.0000` | `1.0000` |

AllReduce carries the largest factor of the rows that depend on n. Broadcast and Reduce stay at 1.0 whatever n is.

The pattern across the rows follows the way data moves. AllReduce sends each piece out and back, so it moves the most bytes. ReduceScatter, AllGather and AllToAll each make one pass, so they carry a smaller factor. Broadcast and Reduce send the full buffer once along the path, so their factor stays at one.

Why does AllReduce multiply by 2(n - 1)/n? A ring AllReduce runs an (n - 1)-step ReduceScatter pass, then an (n - 1)-step AllGather pass. Each pass moves n - 1 chunks of size S/n per GPU. Together the two passes take 2(n - 1) steps and move 2(n - 1)/n x S bytes per GPU. As n grows large, the multiplier approaches 2.0. That means algorithmic bandwidth can never exceed half of the physical bottleneck link bandwidth for a ring AllReduce at scale.

A short picture helps here. Imagine passing a set of bricks around a circle of workers. In the first lap, each worker collects and combines pieces. In the second lap, each worker shares the finished pieces. Two laps means twice the traffic per worker, minus one lap's worth of savings at each step. That is the origin of the shape of the factor.

Consider a 400 MB buffer. The block below works out its `algbw` first, then shows the factor at three cluster sizes.

Walk through the buffer step by step, because the same idea applies to any size you test. Start with the bytes, divide by the time to get the algorithmic figure, and then apply the factor for the rank count. The block below does exactly that, so you can check each line against the one above it.

```text
Worked algbw and busbw examples (1 GB/s = 10^9 B/s):
- 400 MB (4e8 B) AllReduce in t = 4.00 ms (0.004 s):
  algbw = 400 MB / 0.004 s = 100.0 GB/s
- Ring AllReduce factor 2(n-1)/n across cluster sizes:
  * n = 2 GPUs:  2(2-1)/2 = 1.0     -> busbw = 1.0 * algbw
  * n = 8 GPUs:  2(8-1)/8 = 14/8 = 1.75 -> every GPU sends and receives 1.75 * S bytes
  * n -> inf:    2(n-1)/n -> 2.0    -> algbw is at most 50% of physical link bandwidth (50 GB/s per 400G NDR NIC or 900 GB/s on H100 NVLink4)
```

For example, the same `algbw` gives a different `busbw` at each size of n, because the factor changes. Keep that in mind when you compare runs taken on different node counts.

This is why a single number from one cluster cannot be compared with a number from another without the rank count. Two runs with the same algorithmic figure can show different bus figures, and the bus figure is the one tied to the hardware. Always record the number of ranks next to every result you save.

#### Annotating an `all_reduce_perf` output table

When a benchmark finishes, check three things. First, the arithmetic between elapsed time, `algbw` and `busbw` must hold. Second, the `#wrong` column must stay at zero. Third, multi-node bus bandwidth should stay close to your own saved baseline. This chapter uses 80 percent of that baseline as a starting policy. No NVIDIA document sets that number, so calibrate it on your own healthy run. The output below is an illustrative worked example, not a measurement. It follows an eight-GPU sweep from 8 MiB to 512 MiB, then single-node and multi-node 1 GiB checks, so you can practise the arithmetic.

Think of these three checks as a receipt. The arithmetic checks that the bookkeeping adds up. The integrity column checks that the goods arrived undamaged. The baseline check compares the total with the last known good order. A result that fails any of the three should not go into a report, even when the headline number looks impressive.

```text
#                                                              out-of-place                       in-place
#       size         count      type   redop    root     time   algbw   busbw #wrong     time   algbw   busbw #wrong
#        (B)    (elements)                               (us)  (GB/s)  (GB/s)            (us)  (GB/s)  (GB/s)
     8388608       2097152     float     sum      -1    412.3   20.35   35.61      0    410.0   20.46   35.81      0
    67108864      16777216     float     sum      -1   1653.1   40.60   71.05      0   1645.0   40.80   71.40      0
   536870912     134217728     float     sum      -1   9871.4   54.39   95.18      0   9820.0   54.67   95.67      0

Row-by-row math verification (float = 4 bytes/element, n = 8 GPUs -> factor = 1.75):
- 8 MiB (8,388,608 B = 4 * 2,097,152 elements) in 412.3 us:
  algbw = 8,388,608 / (412.3 * 1e3) = 20.35 GB/s; busbw = 20.35 * 1.75 = 35.61 GB/s
- 64 MiB (67,108,864 B = 4 * 16,777,216 elements) in 1653.1 us:
  algbw = 67,108,864 / (1653.1 * 1e3) = 40.60 GB/s; busbw = 40.60 * 1.75 = 71.05 GB/s
- 512 MiB (536,870,912 B = 4 * 134,217,728 elements) in 9871.4 us:
  algbw = 536,870,912 / (9871.4 * 1e3) = 54.39 GB/s; busbw = 54.39 * 1.75 = 95.18 GB/s

Single-node and multi-node acceptance gates:
- V5 Lab 02 512 MiB baseline: local single-node = 95.18 GB/s (passes the 90 GB/s gate).
  80% multi-node gate = 0.80 * 95.18 = 76.14 GB/s. Observed multi-node = 58.2 GB/s (61.15% of local), which is a FAIL.
- 1 GiB (1,073,741,824 B) on 8-GPU H100 SXM NVSwitch node (900 GB/s bidir NVLink4) in 2,480.0 us (factor = 1.75):
  algbw = 432.96 GB/s; busbw = 757.68 GB/s
- 1 GiB (1,073,741,824 B) on 8-node (64-GPU) 8x400G NDR IB cluster in 5,850.0 us (factor = 1.96875):
  algbw = 183.55 GB/s; busbw = 361.36 GB/s (about 45.17 GB/s per 50 GB/s rail, or 90.34% of line rate)
```

Every figure in this block, including the 58.2 GB/s multi-node row and the 361.36 GB/s row with its 90 percent per-rail share, comes from worked arithmetic and not from a run on real hardware. Treat the 80 percent gate as unsourced policy. The sourced run is the capstone lab named in the Sources section at the end of this chapter.

Read this paragraph as a warning label on the example. The numbers are worked out from the formulas so you can practise the arithmetic. They are not a record of a measurement, and they should not be quoted as a fleet result. For a sourced run, follow the capstone lab that the first section names.

In out-of-place mode, the send and receive buffers are separate GPU allocations. In in-place mode, the reduced output overwrites the input buffer, which matches PyTorch DDP gradient buckets. The `#wrong` column must be zero on every row. A non-zero count means the collective finished but corrupted floating-point values in transit. The cause may be faulty HBM, bad SRAM or broken buffer registration. Either way, that corruption makes the throughput figure worthless.

A simple way to remember the two modes is to think about a photocopy. Out-of-place is a copy onto a new sheet, so the original is kept. In-place is writing over the original page. DDP gradient buckets work the second way, which is why in-place mode is the one that matches them. The integrity column is the check that the page was not smudged along the way.

Do not report a bandwidth number from any run whose `#wrong` column is not zero.

A bandwidth number with errors is like a speed reading from a broken speedometer. It may look fast, but the instrument is lying. Discard the run, find the cause of the errors, and measure again before anyone uses the figure in a decision.

### 3. Benchmarking methodology, training scaling efficiency, and Amdahl's Law

Moving from one-off microbenchmarks to distributed training benchmarks takes real discipline. Without proper warmup, synchronization barriers and enough samples, lazy kernel compilation or asynchronous CUDA queuing can produce completely fabricated throughput numbers.

A microbenchmark is a short test with one operation in a loop. It is useful, but it can fool you in two ways. The first call pays one-time costs, and the device runs ahead of the host, so the timer may stop before the work is done. A distributed benchmark adds more ways for the timer to lie, so the rules below are the minimum discipline.

#### Three rules of reproducible GPU benchmarking

Three rules keep your numbers honest. First, always run untimed warmup iterations before you start the clock. The first execution of a CUDA operation triggers lazy JIT kernel compilation, cuBLAS and NCCL handle initialization, caching-allocator block reservation and instruction cache population. JIT means just-in-time compilation, where code is compiled the first time it runs. Second, call `torch.cuda.synchronize()` right before you record the start timestamp, and again right before the end timestamp. Kernel launches and collective calls are asynchronous on the host CPU. Without synchronization you measure Python dispatch latency rather than GPU execution time. Third, run at least one hundred timed iterations and report latency percentiles. That captures thermal drift, background daemon jitter and fabric congestion.

Think of the three rules as a checklist before every timed run. Warm the code up, line the clocks up with the device, and collect enough samples to see the spread. Skipping any one of them tends to produce a result that looks clean and means very little.

The block below gives the starting values for each rule.

```text
Reproducible GPU benchmark parameters:
- Warmup iterations:
  * Standard eager PyTorch: 5-10 warmup steps
  * torch.compile or CUDA Graphs: 20-50 warmup steps (covers graph capture and compilation)
- Synchronization:
  * Explicit torch.cuda.synchronize() before start_time and before end_time
- Timed sample size and metrics:
  * 100 or more timed iterations; report mean, standard deviation, median (P50), P95, and P99
```

Compiled code needs a longer warmup than eager code, because the compiler and CUDA Graph capture run before the steady state begins.

The reason is that a compiler does its work the first time it sees a shape, and CUDA Graph capture records the steps once. Both costs disappear after the first few rounds, so the timed rows should begin after that point. If you see one slow row at the start of a sweep, the warmup was probably too short.

#### Key distributed training metrics and phase decomposition

A slow training run can hide its cause if you measure only total step time. Storage, forward and backward math, and collective communication all look the same from the outside. A complete `TrainingBenchmark` harness therefore instruments four phases per step: data loading, forward, backward and optimizer. It pairs those phase timers with three fleet-level efficiency metrics.

Think of a training step as a shift at a busy kitchen. Some cooks prepare ingredients, some cook and some plate. If you only time the whole shift, you cannot tell whether the dishes were late because of the prep table, the stove or the plating line. Splitting the step into phases gives you the answer.

The first metric is aggregate throughput, in samples per second or tokens per second across all GPUs. The second is GPU utilization, and you should not read it on its own. The `nvidia-smi` utility reports only the fraction of time at least one kernel is active on the device. A GPU that spin-waits inside `ncclKernel_AllReduce`, or runs tiny unfused kernels, still displays 98% to 100% utilization. Model FLOPs Utilization, or MFU, answers the harder question. It compares useful floating-point operations with the hardware's theoretical peak:

```text
MFU = (6 x N_params x tokens/sec) / Peak theoretical FLOPs/sec
```

Throughput is the most direct measure of progress. It counts how many samples or tokens the whole cluster processes in a given time. The other two metrics explain why the throughput is what it is. Utilization and MFU tell you how busy the silicon is, and the communication share tells you how much of the step is spent waiting for other GPUs.

The equation divides your throughput by the silicon's peak rating, so it shows real efficiency rather than activity. The third metric is communication overhead as you scale across nodes. On a single GPU, communication overhead is zero. At 16 GPUs, it can easily consume more than half of each iteration. That explains why doubling the GPU count often fails to halve step time.

A simple picture helps. Peak FLOPs is the speed limit printed on the road sign. MFU is the speed your car actually averages on the trip. Two cars can both show a full gas gauge while one drives twice as far. Utilization only tells you the gauge is not empty, whereas MFU tells you the distance covered.

The block below turns these metrics into numbers you can check.

```text
Training phase rules and MFU / communication benchmarks:
- Throughput to epoch time:
  1,000 samples/sec on a 1,000,000-sample dataset = 1,000 seconds (about 16.67 minutes) per epoch.
- 70B-parameter model on 8x H100 SXM GPUs (8 * 989 TFLOPS = 7,912 TFLOPS peak BF16):
  * Dataloader-starved (3,200 tokens/sec): 6 * 70e9 * 3,200 = 1,344 TFLOPS -> 16.99% (about 17%) MFU
  * Tuned DataLoader + GPU augmentations (9,000 tokens/sec): 3,780 TFLOPS -> 47.78% (about 48%) MFU
    (hits the 40%-50% / 40%-60% production target range).
- Phase-level diagnostic thresholds:
  * If data_loading is over 10% of step time (and GPU util is under 80%, for example 30%): increase DataLoader num_workers
    to 2-4x CPU cores per GPU (on a 112-core 2x56 DGX H100 with 14 cores/GPU, set --cpus-per-task=12 or 14)
    and enable pin_memory=True.
  * If backward is more than 2x to 3x forward: inspect gradient sync stalls, activation recomputation, or fragmentation.
- Communication overhead growth (Distributed AI Systems, figure 10.1):
  * 1 GPU:  155 ms iteration time (0% communication overhead)
  * 16 GPUs: 33 ms iteration time (4.70x speedup, 29.36% efficiency), where communication overhead is 55%
    of the step (18.15 ms communication vs 14.85 ms compute).
```

Read the 70B example as a before-and-after story. The same model and hardware reach 17% MFU with a starved dataloader, and 48% MFU once the loader is tuned. The GPUs did not change. The data pipeline did.

The lesson in this example is that a fix in the data pipeline can be worth more than a new GPU. An engineer who looks only at the accelerators would never find the gain. The steps to find it are the phase timers and the throughput check, which is why both appear in the benchmark harness.

#### Scaling efficiency and Amdahl's Law

Before you add nodes to a training job, measure **scaling efficiency**, written eta_N. It tells you what fraction of ideal linear speedup you keep on N GPUs:

```text
eta_N = Throughput_N / (N x Throughput_1) = Speedup_N / N
```

Think of scaling efficiency as the share of a new team member's time that turns into finished work. A new person always costs some time for meetings and handoffs. The efficiency number tells you how big that cost is, so you can decide whether the next hire is worth it.

That ratio shows how much of your multi-node investment turns into useful throughput. The table turns the ratio into a rating, and each rating points to a next step.

The ratio is simple to compute, which makes it easy to watch on every run. Record it for each node count in one table. A curve that flattens early is the signal to stop and find the cause before you pay for the next block of nodes.

| Scaling efficiency band | Operational rating | Root-cause interpretation and action |
|---|---|---|
| `> 90%` | **Excellent** | Compute dominates; DDP or FSDP communication is almost completely hidden under backward compute (wait-free backpropagation). |
| `70%–90%` | **Good** | Typical for well-tuned multi-node distributed training; monitor `bucket_cap_mb` and rail balance. |
| `50%–70%` | **Moderate** | Significant communication overhead (`30%–50%` of the step); check network topology, SHARP / NVLS, gradient accumulation, or FP8 or gradient compression. |
| `under 50%` | **Poor** | Severe bottleneck (`55%+` communication overhead, TCP fallback, straggler rank, or dataloader starvation); halt expansion and run the 3-tier diagnostic ladder. |

A rating below 50% means you should stop expanding the job and run the 3-tier diagnostic ladder. Between 50% and 70%, the work is to find where communication overhead comes from.

The rating table is a set of traffic lights. Green means the job can grow. Amber means check the network before you add more. Red means stop and find the bottleneck. Treat the thresholds as operating rules for your team rather than as laws, and adjust them only with your own healthy baseline.

Even with infinite network bandwidth, **Amdahl's Law** sets a hard upper bound on speedup. Let s be the fraction of each iteration that is strictly serial, and let p = 1 - s be the part that can run in parallel:

Amdahl's Law is a limit on what any amount of hardware can do. The serial part of the step is the work that cannot be split, such as a single barrier or a single log write. Once that part is fixed, adding more parallel hardware only shrinks the parallel part, and the total time stops falling. The formula shows exactly where that wall sits.

```text
Speedup(N) = 1 / (s + (1 - s) / N)     and as N goes to infinity, Speedup goes to 1 / s
```

Even a small serial fraction caps the speedup of a whole cluster. Unoverlapped collective barriers, CPU synchronization points and non-parallelized preprocessing all add to the serial fraction s.

Think of a relay race where one runner must always wait at a fixed point. The other runners can be as fast as you like, but the whole team can only finish as fast as the waiting runner allows. In a cluster, the waiting runner is a barrier or a synchronization point that every GPU must reach.

Two examples show the arithmetic, one for scaling efficiency and one for the serial limit.

Work through each example with the formula beside it. The first shows what efficiency means for a single node count. The second shows what the serial limit means for a whole cluster. Together they show why a healthy efficiency number at small scale does not guarantee the same at large scale.

```text
Scaling efficiency and Amdahl's Law calculations:
- Scaling efficiency example:
  8 GPUs delivering 6.5x single-GPU throughput -> eta_8 = 6.5 / 8 = 81.25% (about 81%),
  meaning 18.75% (about 20%) is lost to coordination overhead.
  Predicted 16-GPU speedup at 81.25% efficiency = 16 * 0.8125 = 13.0x (about 13x instead of 16x).
- Amdahl's Law with a 10% serial fraction (s = 0.10, p = 0.90):
  * Max speedup at infinite GPUs (N -> inf): 1 / 0.10 = 10.0x
  * Max speedup at N = 64 GPUs: 1 / (0.10 + 0.90 / 64) = 8.77x (13.70% scaling efficiency)
```

Notice that the 10% serial case stops at 10.0x, even with unlimited GPUs. Measure your scaling efficiency at every node count before you buy the next block of nodes.

The result is a warning about planning. A job that looks fine at eight GPUs can hit a wall long before the cluster is large. Use the serial fraction you measured on a small run to predict the ceiling, and plan the next expansion around that ceiling rather than around the hope of linear growth.

### 4. Isolating stragglers, silent fallbacks, and hung collectives at scale

In synchronous data-parallel training (DDP, FSDP, ZeRO) and in tensor or expert-parallel training, every collective is a global barrier. A barrier is a point where every rank must stop and wait for the others. A thousand-GPU cluster runs at the exact speed of its slowest rank. When one GPU throttles thermally, starves on a CPU dataloader thread or sits on a degraded network rail, the other 999 GPUs spin inside `ncclKernel_AllReduce`. They wait for that one rank to arrive. DDP is PyTorch's DistributedDataParallel. FSDP is Fully Sharded Data Parallel. ZeRO is the sharding method from DeepSpeed.

Picture a relay where every runner must hand off to the next before any of them can move on. The slowest runner sets the pace for the whole team. In training, the handoff is a collective, and the runner is a GPU. That is why one slow GPU can slow a cluster of hundreds.

The flowchart below turns that symptom into a decision. Start at the symptom and follow the evidence until one branch fits.

```mermaid
flowchart TD
    S["Symptom: Step time doubles or hangs<br/>nsys shows long NCCL Wait"] --> Q1{"Run ncclras (port 28028)<br/>or per-rank pre-collective timer"}
    Q1 -->|"One rank arrives late<br/>(GPU util 5%, CPU 100%)"| C1["Software / Dataloader Straggler<br/>Fix DistributedSampler & workers"]
    Q1 -->|"One rank arrives late<br/>(GPU util 100%, clock/power low)"| C2["GPU Silicon / Thermal Straggler<br/>Check dmesg Xid, ECC, temp"]
    Q1 -->|"All ranks enter collective on time<br/>but AllReduce is 5-50x slow"| Q2{"Run O(log2 N) node bisection<br/>with nccl-tests + NCCL_IB_HCA"}
    Q2 -->|"Slowness follows one node/rail"| C3["Fabric / Rail / Cable Straggler<br/>Check ibstat, mlxlink, peermem"]
    Q2 -->|"nccl-tests fast at 1G<br/>but PyTorch DDP slow"| C4["Microscopic Message Payloads<br/>Raise DDP bucket_cap_mb 25->50MB"]
```

Each row of the table is one branch. It gives the evidence you should see, the root cause behind it and the fix.

| Isolation branch | Primary diagnostic evidence | Root cause | Remediation |
|---|---|---|---|
| **Software / dataloader straggler** | Pre-collective timer shows GPU `2` takes `1,250.5 ms` vs `124.8–126.1 ms` on GPUs `0, 1, 3` (`10.02x` ratio); `nvidia-smi dmon` shows GPU `2` at `5%` SM util and `40 W` while peers are at `96%–98%` and `315–320 W` | Unequal batch distribution, missing `DistributedSampler`, or single-threaded CPU audio or image decompression pinning one host core at `100%` | Enforce equal per-rank batch sizes with `DistributedSampler`, increase `num_workers`, and bind NUMA cores cleanly |
| **GPU silicon / thermal straggler** | `DCGM_FI_PROF_PIPE_TENSOR_ACTIVE` on one GPU is `more than 0.15` (`15` percentage points) below the node average while `DCGM_FI_DEV_GPU_UTIL` is above `80%`; `clocks_event_reasons.hw_slowdown` is `Active` | Thermal throttling (cooling loop degradation dropping MFU from `45%` to `28%` over hours), row-remap or ECC faults, or `Xid 48`, `74` or `79` | Drain the node through the Slurm epilog or node health check, inspect `dmesg` and `nvidia-smi -q -d TEMPERATURE,CLOCK`, and RMA or reseat the hardware |
| **Fabric / rail / NVLink straggler** | `all_reduce_perf` drops from `800 GB/s` to `90 GB/s` after reboot (`nvidia-fabricmanager` inactive), or `nvidia-smi nvlink --status` shows Link `3` `DEGRADED (5 GB/s)` or `FAILED (0 Mbps)` vs `25 GB/sec`, or one HCA rail has high `PortXmitWait` | Degraded optical transceiver, loose NVLink or MPO cable, stopped `nvidia-fabricmanager`, or `NET/Socket` fallback (`2.0 GB/s` vs `100.0 GB/s`) | Restart `nvidia-fabricmanager`, isolate the rail with `NCCL_IB_HCA=mlx5_x:1`, run O(log2 N) node bisection, and cordon the faulty node |
| **Microscopic message payloads** | `ib_write_bw` hits `400 Gbps` (about `390 Gbps`) and `all_reduce_perf` hits the expected `busbw` at `1 GiB`, but 8-node PyTorch training is `40%` slower than calculated | The model has thousands of tiny layers issuing `256 KB` AllReduce calls, where per-message handshake latency dominates wire bandwidth | Increase PyTorch DDP `bucket_cap_mb` from the `25 MB` (`25 MiB`) default to `50 MB`, and verify kernel coalescing in Nsight Systems (`nsys`) |

Note on the metric names. Newer dcgm-exporter releases (4.9.0) renamed some default metrics and changed some units. For example, `DCGM_FI_DEV_GPU_UTIL` (percent) became `DCGM_FI_DEV_GPU_UTIL_RATIO` (0 to 1), and `DCGM_FI_DEV_FB_USED` (MiB) became `DCGM_FI_DEV_FB_USED_BYTES`. The metric names in this chapter are the 4.8.x names. On a 4.9.0 exporter, check the full rename mapping in the GPU operations material, and change thresholds together with the unit.

Notice that the first two branches are about one rank that arrives late, while the last two are about the fabric or the message size. The evidence column decides which branch you are in.

This split matters for the first step of the investigation. A late rank points you toward a single machine, so you check that machine's data path and temperature. A fabric or message-size problem points you toward the network, so you check the rails and the bucket size. The evidence column is the router that sends you to the right place.

#### Why post-collective timers lie, and how to instrument pre-collective arrival

A classic beginner mistake when you hunt stragglers is to record `iter_end = time.time()` *after* `dist.all_reduce(loss)`. The `all_reduce` is a barrier, so fast ranks block inside the collective until the straggler arrives. Every rank then reports the same total step time, and the straggler disappears from the data. To expose a compute or dataloader straggler, call `torch.cuda.synchronize()` and record each rank's timestamp immediately before it enters the collective. You can also inspect `torch.distributed.monitored_barrier` and `ncclras`.

The reason the mistake is so common is that the post-collective timer looks natural. It measures the step from start to finish, which seems like the most complete number. The problem is that the collective hides the difference between ranks, so the most complete number is the least informative one for this question.

The four-GPU example below shows the difference between the two timers.

```text
Pre-collective vs post-collective timing on a 4-GPU node:
- Post-collective timestamp (after dist.all_reduce):
  All 4 ranks report ~1,250.5 ms (hides the straggler completely).
- Pre-collective timestamp (after torch.cuda.synchronize(), before dist.all_reduce):
  * Rank 0: 125.3 ms (96-98% SM util, 315-320 W)
  * Rank 1: 126.1 ms (96-98% SM util, 315-320 W)
  * Rank 2: 1,250.5 ms (5% SM util, 40 W -> 10.02x slower than Rank 3's 124.8 ms)
  * Rank 3: 124.8 ms (96-98% SM util, 315-320 W)
  Ranks 0, 1, and 3 simply spent ~1,125 ms waiting inside AllReduce for Rank 2.
```

The post-collective view shows the same time on every rank, so it cannot point to the culprit. The pre-collective view points straight at Rank 2.

#### Active NCCL diagnostics and the `ncclras` daemon

When a large job hangs, or starts with a broken NVLink pair, digging through thousands of log files across hundreds of nodes can waste hours. Modern NCCL releases include two built-in diagnostics that name faulty hardware and lagging ranks directly.

Think of these two diagnostics as a smoke detector and a security camera. The init-time check runs before the job starts and warns you about broken links. The daemon watches a running job and shows you which rank has stopped keeping up. Together they cover the start and the middle of a run, and the watchdog logs cover the moment the job gives up.

The first is `NCCL_RUN_DIAGNOSTICS=1`. In NCCL 2.31 and later, it runs active hardware and topology checks during `ncclCommInitRank`, before any user workload starts. Rank 0 prints a line for each check. A passing check logs `[OK]`, and an anomaly logs `[INFO]`. The check catches broken GPU peer-to-peer links right at startup.

The second is the `ncclras` daemon. NCCL 2.24 and later run a background Reliability, Availability, and Serviceability thread inside each process. Those threads form a peer keep-alive mesh that listens on a local TCP port. When a job hangs, you connect to the daemon from any node in the job. It returns a live table for each communicator, showing which ranks have lagging collective sequence numbers or dead processes.

The specifications below list what each diagnostic reports.

```text
Active NCCL diagnostics and ncclras specifications:
- Init-time active diagnostics (NCCL_RUN_DIAGNOSTICS=1, introduced in NCCL 2.31+):
  Prints NCCL DIAG [OK] / [INFO] from rank 0 during ncclCommInitRank.
  Example anomaly on an 8-GPU node (8 * 7 = 56 directed P2P pairs):
  "p2p: only 52/56 GPU-to-GPU peer accesses passed verification"
- Live RAS daemon (ncclras, introduced in NCCL 2.24+):
  Listens on localhost:28028 by default (configurable via NCCL_RAS_ADDR).
  * Status = MISMATCH ("Communicator ranks have different collective operation counts"):
    Lists operation sequence numbers and names the exact lagging ranks (GPU index, PID, hostname).
    Query twice a few seconds apart to confirm operation counts are static rather than in flight.
  * Status = INCOMPLETE:
    Identifies a dead or unresponsive rank (process crash or NVRM: Xid 79 GPU fallen off bus)
    while routing around the dead peer to return the summary.
- Watchdog distinction:
  "Watchdog caught collective operation timeout" / "watchdog thread terminated" is raised by PyTorch's
  ProcessGroupNCCL wrapper (TORCH_NCCL_* and TORCH_FR_BUFFER_SIZE / TORCH_NCCL_TRACE_BUFFER_SIZE flight recorder),
  NOT by NCCL itself (NCCL_WATCHDOG_DUMP does not exist in NCCL).
```

Read the status field first, because it tells you which kind of failure you have. MISMATCH points to a lagging rank, and INCOMPLETE points to a dead or unresponsive one. The watchdog messages come from PyTorch, not from NCCL, so they do not replace the NCCL diagnostics.

A simple way to remember the statuses is to ask what each one says about the rank. MISMATCH says the rank is alive but behind. INCOMPLETE says the rank is missing. The watchdog message says the framework gave up, and the root cause may be upstream. Start with the status, then decide which log to open next.

Run these commands from a node that can reach the job, and treat the output as the first snapshot of a hung run. Take a second snapshot a few seconds later, so you can see which counts have stopped moving. The commands are part of the cluster runbook and have not been run on a live cluster in this chapter.

```bash
# (not tested on a live cluster in the source) Query the live NCCL RAS subsystem on port 28028 during a hung job
ncclras -v
echo verbose status | nc localhost 28028
```

#### Binary-search node bisection and per-rail isolation

Suppose `all_reduce_perf` across N nodes is slow, yet every rank enters the collective on time. One node probably has a degraded NIC, cable or PCIe switch. Testing all N nodes one at a time takes far too long, and running every pair of nodes, which is N choose 2 tests, is even worse. Use **binary-search bisection** instead. It isolates the bad node in logarithmic time.

Picture a row of houses where one has a leaking pipe, and the water bill for the street is high. You cannot inspect every house each morning, so you split the street in half, check the bill for each half, and keep the half with the high bill. Bisection works the same way. Each split throws away half the suspects, so the search stays short even on a large cluster.

Split the N nodes into two halves of N/2 nodes each, and run `all_reduce_perf` on each half. The half with the degraded `busbw` holds the straggler. The other half is proven healthy, so it becomes a known-good partner once the suspect group shrinks to a single node. Keep halving the suspect group until one node is left. That takes ceil(log2 N) split steps. Then test each InfiniBand rail on that node separately, by restricting `NCCL_IB_HCA` or by running `ib_write_bw` per rail alongside `ibdiagnet` and `perfquery`.

Work the search by hand once before you trust a script. Write down the list of nodes, cut it in half, and mark the half with the slow result. Repeat until one node is left. Then test that node's rails one at a time. The manual pass makes it obvious why the number of steps grows so slowly with cluster size.

The step counts below show why this beats testing node by node.

```text
Binary-search node bisection step counts (ceil(log2 N) split steps, ceil(log2 N) + 1 total runs):
- N = 8 nodes:   ceil(log2 8)   = 3 split steps (4 total runs)
- N = 64 nodes:  ceil(log2 64)  = 6 split steps (7 total runs vs 64 linear runs, saving 58 runs)
- N = 128 nodes: ceil(log2 128) = 7 split steps (8 total runs vs 128 linear runs, saving 121 runs)
- Per-rail isolation on suspect node:
  Test NCCL_IB_HCA==mlx5_0:1, then =mlx5_1:1, ..., =mlx5_7:1 (8 rails) or ib_write_bw -d mlx5_<k> alongside perfquery -x <lid>.
```

The savings grow quickly with cluster size. At 128 nodes, bisection needs 8 runs where a linear search needs 128. When the suspect node is found, cordon it and test its rails before it returns to service.

Bisection gives the biggest benefit on large clusters, where a linear search would take far too long. On a small cluster the saving is modest, so the method is most useful when a job spans many nodes and a fault could hide on any of them. The final rail test is quick and should always follow the node search.

### 5. Profiling tools (`torch.profiler`, `nsys`, `NCCL_PROFILER_PLUGIN`), inference benchmarking (`genai-bench`), and accuracy validation

Once the physical fabric and `nccl-tests` pass their acceptance gates, any remaining slowness lives inside the application runtime. At this level, compute kernels, communication streams, memory allocators and serving schedulers all interact directly.

Think of the earlier tiers as the foundation of a house. Once the foundation passes inspection, any cracks you see later are in the walls, the wiring or the furniture. The profiling tools in this section look inside the house, so you can tell which room is causing the trouble.

#### PyTorch Profiler, NVIDIA Nsight Systems, and the `NCCL_PROFILER_PLUGIN` API

Suppose training is slow even though the hardware checks out. Start with **PyTorch Profiler** (`torch.profiler`) for phase-level detail. Configure `record_function` labels, with CPU and CUDA activities, shape recording, memory profiling and call stacks turned on. For multi-iteration jobs, use `torch.profiler.schedule` with TensorBoard, or export `trace.json` for Chrome tracing. In the operator table sorted by total CUDA time, compute kernels appear as `aten::matmul` and `aten::linear`. Collective communication overhead appears as `nccl:all_reduce` and `nccl:all_gather`.

A helpful habit is to start with the coarsest tool and move inward only when the coarse tool points somewhere. The profiler shows which phase is slow. The system timeline shows how the streams overlap. The plugin interface shows what NCCL itself was doing. Each level is more detailed and more expensive to collect than the one before it.

When you need microsecond-accurate hardware timelines across multiple CUDA streams, host threads and NICs, move to **NVIDIA Nsight Systems**, which runs as `nsys`:

Think of the system timeline as the film of a game, while the phase summary is the final score. The score tells you who won, and the film shows when each play happened. For overlap problems you need the film, because the score cannot show whether two plays ran at the same time.

```bash
# (not tested on a live cluster in the source) Capture CUDA kernels, NVTX ranges, and OS runtime events
nsys profile --trace=cuda,nvtx,osrt --output=training_profile.nsys-rep python train.py
nsys stats --report gputrace training_profile.nsys-rep
```

The first command captures the run, and the second summarizes its GPU trace. The timeline itself tells you more than any single number.

Read the two commands as a pair. The first records the run to a file, and the second reads the file and prints the GPU trace summary. Keep the recording file with the job's logs, so you can reopen the timeline later without rerunning the job.

In an unoptimized synchronous loop, `nsys` shows a strict two-phase split. All backward compute kernels finish before `ncclDevKernel_AllReduce` launches, so the compute SMs sit idle during communication. With PyTorch DistributedDataParallel and wait-free backpropagation, the timeline becomes a sawtooth instead. The `ncclDevKernel_AllReduce` kernel runs on a background communication stream and overlaps with backward compute on the default stream. Two habits break that overlap. Avoid `nn.DataParallel`, because it suffers from Python GIL contention and gathers gradients on GPU 0. The GIL is Python's global lock, which lets only one thread run Python code at a time. Also remove accidental `torch.cuda.synchronize()`, `.item()` or `print()` calls from the step loop, since each one destroys stream overlap.

Picture two workers on one bench. In a serial loop, one worker waits while the other works, and nobody uses the bench at the same time. Overlap lets the two work together, so the bench stays busy. The timeline shows that difference clearly, which is why the profile is the right tool for diagnosing it.

The settings below come from the AI Systems Performance Engineering book, Chapter 4. They cover the profiler setup and the overlap benchmarks.

These settings are a starting point for a profiler run. They turn on the CPU and CUDA activity, the shape and memory records, and the call stacks. The schedule skips the first steps, warms up for two more, and then records four. Keep the schedule short, because a long recording is expensive to store and slow to open.

```text
PyTorch Profiler configuration and Nsight Systems overlap benchmarks (ASP Ch. 4):
- PyTorch Profiler settings:
  activities=[ProfilerActivity.CPU, ProfilerActivity.CUDA], record_shapes=True, profile_memory=True, with_stack=True
  torch.profiler.schedule(wait=2, warmup=2, active=4, repeat=1) with tensorboard_trace_handler or chrome://tracing
- Serial vs overlapped 3-layer step (train_no_overlap fc3/fc2/fc1 vs DDP WFBP with default 25 MB / 25 MiB buckets):
  * Serial:     10.0 ms backward compute + 12.0 ms AllReduce = 22.0 ms total step time
  * Overlapped: ~12.0 ms total step time (45.45% faster; compute hidden under communication)
- Standard multi-layer overlap benchmark (ASP Table 4-2):
  * Unoverlapped: 100.0 ms step time, 60% SM utilization, 0% overlap
  * Overlapped:   70.0 ms step time, 90% SM utilization (30.0% faster, ~50% communication covered by compute)
- Single-process nn.DataParallel (DP) vs multi-process DistributedDataParallel (DDP):
  * Batch [512, 1024] split into two [256, 1024] shards:
    DP = 45.00 ms/step vs DDP = 30.00 ms/step (33.33% faster with DDP)
```

The serial case is the one to fix. When communication sits idle and then compute sits idle, the step is simply the sum of both. Overlap lets one hide the other.

A simple way to check overlap is to look at the timeline for gaps. If the communication stream and the compute stream both have work in the same window, the overlap is working. If one stream sits idle while the other runs, the step is paying for both in turn.

Profilers such as PyTorch Kineto need visibility into NCCL's internal proxy and network events. Kineto is the tracing library inside PyTorch's profiler. They can get it without high CUPTI overhead through the **`NCCL_PROFILER_PLUGIN`** interface. CUPTI is NVIDIA's CUDA profiling interface. When you load a plugin with `NCCL_PROFILER_PLUGIN=<lib>`, it sets a 32-bit event activation mask. That mask covers group, collective, point-to-point and proxy operations. The plugin implements five C callbacks:

Think of the plugin as a window cut into the wall between NCCL and the profiler. Through the window the profiler can see when each collective starts, when it changes state and when it ends. The window costs less than a camera with heavy lighting, which is why it can run during real training.

| `NCCL_PROFILER_PLUGIN` callback | Lifecycle stage | Operational role |
|---|---|---|
| 1. `init` | Communicator startup | Initializes the profiler context and returns the active `32`-bit event mask |
| 2. `startEvent` | Collective or proxy start | Receives an event descriptor and allocates an opaque event handle |
| 3. `stopEvent` | Collective or proxy end | Marks event completion and recycles handle resources |
| 4. `recordEventState` | In-flight transitions | Tracks fine-grained state transitions across proxy queues and RDMA completions |
| 5. `finalize` | Communicator teardown | Releases profiler resources when the communicator is destroyed |

The first and last callbacks bracket the communicator's life. The middle three handle each event as it starts, changes state and ends.

The lifecycle is easy to remember if you follow one communicator from birth to end. It starts when the plugin is initialized, records each event as it runs, and is finalized when the communicator is destroyed. The middle three callbacks describe a single event from its first moment to its last.

#### Understanding percentile latencies and LLM inference metrics

Average latency hides SLA violations in production serving. An SLA is a service level agreement, the promised response time. Suppose 95% of requests finish quickly, while 5% hit long-context KV-cache stalls or garbage collection pauses. The KV cache is the memory where a model keeps the attention data of earlier tokens. The mean looks healthy, yet P99 tail latency breaks the SLA by a wide margin. Plot the cumulative distribution function. Report P50 for typical behavior, P95 for the standard SLA target, and P99 for the worst-case user experience. P50 means the median, P95 the 95th percentile and P99 the 99th percentile.

Think of a bus route that averages a short wait. Most riders are happy, but a few wait much longer, and those riders are the ones who complain. Averages hide them. Percentiles show them, which is why a serving team tracks the tail as well as the middle.

Autoregressive LLM inference has five metrics you need to know. Autoregressive means the model writes one token at a time, and each new token depends on the ones before it. **Time to first token**, or `TTFT`, measures the time from request arrival through tokenization, compute-bound prompt prefill, first token generation and detokenization. Tokenization turns text into the model's numbers, and detokenization turns them back into text. **Inter-token latency**, shortened to `ITL`, is also called **time per output token**, or `TPOT`. It measures the average time between consecutive generated tokens during the memory-bandwidth-bound decode phase. End-to-end request latency, `e2e_latency`, combines both phases across all generated tokens:

Picture a restaurant. The first metric is how long the guest waits before the first dish arrives. The second is how steadily the rest of the dishes come out. The end-to-end figure is the whole meal from order to bill. Each one matters to a different guest, so a serving team watches all of them.

```text
e2e_latency = TTFT + (output_tokens - 1) x ITL
```

That formula separates initial prefill responsiveness from streaming decode speed. This part keeps only the latency metrics, because they show why tail percentiles matter. Throughput metrics for serving engines, and the KV-cache transfer path, are covered in the separate serving material of the handbook.

The formula is a sum of two waits. The first wait is the time before the first token, and the second is the time for every token after it. Long answers spend most of their time in the second wait, while short answers spend more time in the first. Knowing which kind of request you serve tells you which wait to optimize.

The block below works through the P99 comparison and the latency arithmetic.

```text
Inference percentile SLA comparison and e2e_latency math:
- Average vs P99 SLA (200.0 ms P99 SLA target):
  * System A: 100.0 ms mean, uniform 90.0-110.0 ms range (P50 = 100.0 ms, P95 = 109.0 ms, P99 = 110.0 ms) -> PASSES 200 ms SLA
  * System B: 80.0 ms mean (95% at 57.89 ms, 5% at 500.0 ms -> P50 = 57.89 ms, P95 = 57.89 ms, P99 = 500.0 ms) -> FAILS 200 ms SLA by 2.5x.
  * A 10x P99/P50 ratio (for example P50 = 50 ms, P99 = 500 ms) signals queueing contention, fragmentation, or cold-cache spikes.
- e2e_latency breakdown with TTFT = 45.0 ms and ITL = 10.0 ms:
  * Short 16-token output (10-20 token regime): 45.0 + 15 * 10.0 = 195.0 ms (decode = 150.0 ms; TTFT is 23.08% of total time)
  * Long 201-token output: 45.0 + 200 * 10.0 = 2,045.0 ms (decode = 2,000.0 ms or 97.80% of total time; TTFT is 2.20%)
```

For the 16-token output, TTFT is 23.08% of the total, and decode makes up the rest. For the 201-token output, decode takes 97.80%, so the first token barely matters. Choose the metric that matches the request shape you serve.

The contrast between the two outputs is the main point. A short reply feels slow mostly because of the first wait, so faster prefill helps it most. A long reply feels slow mostly because of the steady decode pace, so faster decoding helps it most. Match the tuning to the request shape your users send.

#### Workload-realistic inference benchmarking (`genai-bench`), cold starts, and reasoning models

Benchmarking an inference server such as vLLM, SGLang, TensorRT-LLM or NVIDIA NIM by sending identical short prompts at constant concurrency misses three production behaviors. First, real traffic follows variable prompt and completion length distributions. Model that with `genai-bench` across a concurrency matrix. Second, the first request after a model load suffers a severe cold start. JIT kernel compilation, weight paging and KV cache allocation all add delay. Benchmark the cold and warm paths separately, so you know how many warm instances your autoscaler needs as a minimum. Third, chain-of-thought and multi-step agentic models interleave LLM calls with external tool, vector database and API calls. Those external requests often dominate total session time.

Think of a restaurant that tests its kitchen only on a quiet Tuesday with the same order repeated. The test shows the kitchen can cook, but it says little about a busy Friday night with mixed orders. Real traffic is messier, and the benchmark should be messy in the same way.

The parameters below set the traffic shapes and cold-start multipliers to test.

```text
Workload-realistic inference benchmarking parameters:
- genai-bench (pip install genai-bench) traffic distributions:
  * D(100,100): deterministic 100-input / 100-output tokens for controlled baseline comparisons
  * D(512,512) and variable distributions (10 to 10,000 tokens): expose non-linear KV-cache pressure and prefix caching
- Cold start vs warm decode slowdowns:
  * Small models (1-3B):  3-5x slower on cold start
  * Mid-size LLMs:        ~16x slower on cold start
  * Large 70B+ models:    50x+ slower on cold start (30 s cold start vs 100 ms warm request = 300x)
- Multi-step reasoning and agentic workflows:
  * 60% or more of total end-to-end session latency comes from external tool, API or database calls rather than GPU inference.
```

Cold starts get worse as models grow, so the largest models need the most warm capacity. For agentic workflows, measure the external calls as well, because they can take most of the session.

A cold start is like a car that has been parked all winter. The first drive is slow until the engine warms up and the fluids circulate. A large model has more engine to warm up, so its first request is slower. The practical result is that a serving team keeps a few warm instances running rather than scaling to zero.

#### Validating distributed training and inference accuracy

A performance optimization that silently corrupts model quality is a regression, not a speedup. In distributed training, a bug in gradient reduction scaling, such as omitting the division by `world_size`, leaves the training loss curve looking normal. Downstream test accuracy can still drop sharply. Altered effective batch sizes under gradient accumulation, or FP8 underflow, cause similar silent damage. FP8 is an 8-bit number format, and underflow means very small values round down to zero. In inference, aggressive INT8 or FP4 quantization can double token throughput while degrading math or coding accuracy. Quantization stores numbers in fewer bits to make the model faster. Two serving engines can also diverge because of sampling or kernel accumulation order.

Picture a bakery that makes bread faster by using less flour. The loaves look normal, the oven runs at full speed and the orders go out on time. Customers only notice later that the bread is dry. Benchmarks must check the bread as well as the speed.

Always compare distributed training and quantized inference against a trusted baseline on standardized evaluation suites. Then apply a statistical significance test. It tells you whether a difference is random seed noise or a real regression.

A significance test asks whether the change is bigger than the normal wobble you see between two identical runs. If it is not, the change is noise. If it is, the change is a real regression that needs fixing before the optimization ships.

The thresholds below show how to read a small accuracy change.

```text
Statistical accuracy validation thresholds and suites:
- Standardized evaluation suites:
  GLUE / SuperGLUE, MMLU, HumanEval (Pass@k), HELM, BLEU, ROUGE, BERTScore, F1, NVIDIA NeMo Evaluator
- Unchecked optimization failure modes:
  * Distributed training synchronization / batch-scaling bug: 8% downstream test accuracy drop despite normal loss curve
  * Aggressive INT8 / FP4 quantization: 2x TPS throughput gain, but 15% accuracy drop on math/code benchmarks
- Hypothesis testing (t-test / bootstrap on held-out evaluation set):
  * 0.5% accuracy delta with p = 0.3 (p > 0.05): random run-to-run noise (PASS accuracy parity)
  * 0.5% accuracy drop with p = 0.001 (p < 0.05): statistically significant numerical regression (FAIL CI/CD gate)
```

The same 0.5% change is noise at p = 0.3 and a regression at p = 0.001. Before you call a change a speedup, check it against a trusted baseline and a significance test.

The example shows why the p value matters as much as the size of the change. A small difference can be noise on one run and a real problem on another, depending on how much evidence you have. Report both numbers, and let the test decide whether the change counts.

### Commands and configurations that matter (6.29)

Run these commands to check the GPU-to-NIC PCIe topology, the PCIe Gen5 x16 copy bandwidth and the InfiniBand port states. Then measure host-memory RDMA wire speed and GPUDirect RDMA BAR1 bandwidth. Do all of this before you launch any collective test, so a bad link never gets blamed on NCCL.

Think of these commands as a pre-flight checklist. Each one confirms a single part of the path before the aircraft leaves the ground. If you skip the checklist and the flight is delayed, the cause is hard to find, because the whole system looks suspicious at once.

```bash
# (not tested on a live host in the source) Tier 1: Inspect GPU-NIC locality, NVLink status, and PCIe Gen5 x16 copy bandwidth
nvidia-smi topo -m
nvidia-smi nvlink --status
nvbandwidth -t device_to_host_memcpy_ce

# (not tested on a live host in the source) Snapshot InfiniBand port state and error counters before load
ibstat mlx5_0
rdma link show
for dev in /sys/class/infiniband/*/ports/*/counters; do
  echo "### $dev"
  grep -H . "$dev"/* 2>/dev/null
done > counters-before.txt

# (not tested on a live host in the source) Tier 2a: Host-memory RDMA latency and bandwidth pinned to local NUMA node 0
# On node-a (server):
numactl --cpunodebind=0 --membind=0 ib_write_lat -d mlx5_0 -i 1 -a
numactl --cpunodebind=0 --membind=0 ib_write_bw -d mlx5_0 -i 1 --report_gbits --duration 30
# On node-b (client):
numactl --cpunodebind=0 --membind=0 ib_write_lat -d mlx5_0 -i 1 -a <node-a-ip>
numactl --cpunodebind=0 --membind=0 ib_write_bw -d mlx5_0 -i 1 --report_gbits --duration 30 <node-a-ip>

# (not tested on a live host in the source) Tier 2b: GPUDirect RDMA bandwidth from GPU 0 BAR1 memory via nvidia_peermem
lsmod | grep -Ei 'nvidia_peermem|rdma'
# On node-a (server) and node-b (client):
ib_write_bw -d mlx5_0 --use_cuda=0 --report_gbits --duration 30 -a
ib_write_bw -d mlx5_0 --use_cuda=0 --report_gbits --duration 30 -a <node-a-ip>
```

Run the Tier 1 commands first. The `nvidia-smi topo -m` output shows whether a GPU and a NIC share a local PCIe path. The Tier 2 commands then benchmark the NIC from the NUMA node you pinned.

The order of the commands matters for the same reason as the order of the tiers. Hardware questions come first, because they explain the later numbers. Once the placement and the port states are clean, the wire tests tell you whether the link itself is fast.

### Commands for building and launching nccl-tests (6.29)

Compile `nccl-tests` with MPI support. That lets one sweep cover both single-node and multi-node communicators, with active init-time diagnostics switched on. MPI is the message-passing interface that launches processes across nodes.

Building with MPI lets one sweep reach across several nodes, instead of running separately on each machine. The build paths in the command depend on how your cluster lays out its software, so check them against your own module setup before you copy the lines.

```bash
# (not tested on a live host in the source) Build nccl-tests with MPI support for multi-node collective sweeps
git clone https://github.com/NVIDIA/nccl-tests.git
make -C nccl-tests MPI=1 MPI_HOME=/usr/mpi/gcc/openmpi-4.1.7a1 CUDA_HOME=/usr/local/cuda

# (not tested on a live host in the source) Tier 3a: Single-node 8-GPU AllReduce sweep from 8 B to 8 GiB
./nccl-tests/build/all_reduce_perf -b 8 -e 8G -f 2 -g 8 -w 5 -n 50 -c 1

# (not tested on a live host in the source) Tier 3b: Multi-node 2-node (16-GPU) mpirun launch with transport verification
export NCCL_DEBUG=INFO
export NCCL_DEBUG_SUBSYS=INIT,NET,GRAPH,TUNING
export NCCL_NET=IB
export NCCL_SOCKET_IFNAME=^docker,lo
export NCCL_RUN_DIAGNOSTICS=1

mpirun -np 16 -H node-a:8,node-b:8 \
  -x NCCL_DEBUG -x NCCL_DEBUG_SUBSYS -x NCCL_NET -x NCCL_SOCKET_IFNAME -x NCCL_RUN_DIAGNOSTICS \
  ./nccl-tests/build/all_reduce_perf -b 8M -e 1G -f 2 -g 1 -w 5 -n 100 -c 1
```

Start with the single-node sweep, then move to the two-node launch. A failure then shows up at the smallest scale first, where it is easiest to read.

A small first sweep is easier to read, and it isolates the problem to one machine. If the single-node sweep looks right and the two-node launch does not, the fault sits in the network path between the nodes rather than inside either node.

#### Production Slurm batch job for a 4-node (32-GPU) 8-rail NDR400 `all_reduce_perf`

In a Slurm cluster, this batch script binds one task per GPU, with 12 CPU cores per task. Slurm is the job scheduler used on many GPU clusters. The script pins all eight ConnectX-7 InfiniBand rails for a 1 GiB to 10 GiB burn-in sweep.

Read the batch script from the top. The header asks for the nodes, tasks, GPUs and CPUs. The exports choose the network and fallback settings. The last command starts the sweep across every task. Each line depends on the one before it, so a mistake in the header changes the whole run.

```bash
#!/bin/bash
# (not tested on a live host in the source) Slurm multi-node PMIx nccl-tests burn-in across 8 ConnectX-7 NDR400 rails
#SBATCH --job-name=nccl_ib_test
#SBATCH --nodes=4
#SBATCH --ntasks-per-node=8
#SBATCH --gpus-per-node=8
#SBATCH --cpus-per-task=12
#SBATCH --exclusive
#SBATCH --time=00:30:00

export NCCL_NET=IB
export NCCL_IB_HCA=mlx5_0:1,mlx5_1:1,mlx5_2:1,mlx5_3:1,mlx5_4:1,mlx5_5:1,mlx5_6:1,mlx5_7:1
export NCCL_SOCKET_IFNAME=^docker,lo
export NCCL_P2P_DISABLE=0
export NCCL_SHM_DISABLE=0
export NCCL_ASYNC_ERROR_HANDLING=1
export TORCH_NCCL_ASYNC_ERROR_HANDLING=1   # default is 3; 1 also aborts the communicator

srun --mpi=pmix /shared/nccl-tests/build/all_reduce_perf \
    -b 1G -e 10G -f 2 -g 1 -c 1 -w 10 -n 100
```

The script exports its rail and fallback settings before `srun`, so every task inherits the same environment. Check that the rails and transport variables match your fabric before you submit it.

Think of the exports as the rules of the house. Every task reads them when it starts, so the rules apply to all of them alike. A mismatch between the rules and the real fabric produces a run that looks normal but uses the wrong path.

### How it fails (6.29)

Use this fault matrix during cluster bring-up or incident response. It connects the symptoms you see in `nccl-tests`, `ib_write_bw` and PyTorch to the exact hardware or configuration fix.

A fault matrix is most useful during an incident, when the clock is running and the symptoms are scattered. Find the row that matches what you see, then follow its fix and its check. The matrix is a reference, so keep a copy next to the runbook.

| # | Failure mode | Observable symptom in logs or metrics | Root-cause mechanism | Deterministic fix and verification |
|---|---|---|---|---|
| 1 | **Silent fallback to Gloo or `NET/Socket` TCP** | `all_reduce_perf` or DDP training runs without crashing, but a `400 MB` AllReduce takes `200.00 ms` (`2.0 GB/s`) instead of `4.00 ms` (`100.0 GB/s`, a `50x` slowdown); CPU hits `100%` | Container lacks `/dev/infiniband` access, `NCCL_IB_DISABLE=1` was left set, or the process group was initialized with `backend="gloo"` instead of `backend="nccl"` | Pass `--device=/dev/infiniband`, set `NCCL_NET=IB` (so NCCL fails fast rather than falling back to sockets), set `backend="nccl"`, and verify `NCCL INFO Using network IB` |
| 2 | **GPUDirect RDMA host bounce-buffer fallback** | Host `ib_write_bw` reaches `~390 Gbps` on `400G NDR`, but `ib_write_bw --use_cuda=0` and multi-node `all_reduce_perf` drop to `58.2 GB/s` (`61.15%` of `95.18 GB/s`) or lower | `nvidia_peermem` module not loaded, PCIe ACS (`SrcValid+`, `ReqRedir+`) enabled on the PCIe switch, container GID mismatch, or rank bound to a `SYS` cross-socket NIC | Load `nvidia_peermem` (`modprobe nvidia_peermem`), disable PCIe ACS per platform guidance, let `NCCL_IB_GID_INDEX=AUTO` (NCCL 2.32u1 or later, not verified here), and bind `PIX` GPU-NIC pairs |
| 3 | **Leftover debug flags (`NCCL_P2P_DISABLE=1` / `NCCL_SHM_DISABLE=1`) or a dead `nvidia-fabricmanager`** | Single-node `all_reduce_perf -g 8` on an H100 NVSwitch node drops from `~800 GB/s` (`950` tokens/sec) to `90 GB/s` (`310` tokens/sec) after a node reboot or debugging session | `nvidia-fabricmanager` failed to start after reboot, or an engineer left `NCCL_P2P_DISABLE=1` or `NCCL_SHM_DISABLE=1` in the shell environment | Enable and restart `nvidia-fabricmanager` (`systemctl restart nvidia-fabricmanager`), run `unset NCCL_P2P_DISABLE NCCL_SHM_DISABLE`, and verify `NV18` in `nvidia-smi topo -m` |
| 4 | **Per-iteration communicator re-initialization** | A 1-element `dist.all_reduce` takes `48.5 ms` per step (`48.0 ms` init and destroy plus `0.5 ms` collective), or creating `32` communicators takes `2–3` minutes instead of `2–3` seconds | Calling `init_process_group`, `destroy_process_group` or `new_group()` inside the training loop triggers all-to-all TCP handshakes and buffer allocations every step | Initialize process groups and sub-communicators (`ncclGroupStart`, `ncclCommInitRank`, `ncclGroupEnd`) once before the loop, cutting step time by `98.97%` (`48.5 ms` to `0.5 ms`) |
| 5 | **Bootstrap interface hang, port exhaustion, or `memlock` QP failure** | Job hangs at `ncclCommInitRank` or prints `NCCL WARN Call to connect returned Connection timed out` or `Call to ibv_create_qp / ibv_reg_mr failed` | NCCL picked an unroutable bridge (`docker0`), ephemeral TCP ports were exhausted, or the Linux `memlock` limit blocked RDMA pinned-memory registration | Set `NCCL_SOCKET_IFNAME=^docker,lo` (or `=ib0`), widen `/proc/sys/net/ipv4/ip_local_port_range` (`50000 51000`), and set `memlock unlimited` in `/etc/security/limits.conf` (check with `ulimit -l`) |
| 6 | **Microscopic DDP buckets and allocator fragmentation** | `ib_write_bw` (`390 Gbps`) and `nccl-tests` (`1 GiB`) pass, but training is `40%` slow; or `torch.cuda.memory_reserved()` climbs `0.800 GB` to `1.040 GB` to `1.240 GB` while `memory_allocated()` stays at `0.000 GB` | The model issues thousands of `256 KB` AllReduce calls (latency-bound); or varying `40 MB` and `200 MB` tensors fragment PyTorch's caching allocator and exhaust UCX registration pools | Increase DDP `bucket_cap_mb` from `25 MB` to `50 MB`; pre-allocate static buffers, or register persistent user buffers with `ncclCommRegister` and `ncclMemAlloc` (`-R 1` or `-R 2`) |
| 7 | **Benchmark looks fine but the number is wrong** | `busbw` looks high, but the `#wrong` column is not zero | Corrupted values in transit, from faulty HBM, bad SRAM or broken buffer registration | Discard the run. Find the cause of the corruption, and measure again before the number goes into any report. |
| 8 | **Stragglers hidden by the timer** | Every rank reports the same step time, but the job is still slow | The timer was stopped after a collective, so the barrier hid the late rank | Record `torch.cuda.synchronize()` and the timestamp before the collective, then compare ranks. |
| 9 | **Fabric looks fine in the tests but DDP is slow** | `ib_write_bw` and a 1 GiB sweep are fast, but the training step is much slower | Small AllReduce calls, or an unset `NCCL_IB_GID_INDEX` mismatch on some nodes, hide behind large-message tests | Check the bucket size first, then confirm the GID table with `show_gids` on every node. |
| 10 | **Efficiency falls as nodes are added** | Scaling efficiency drops below 50% when nodes are added | Serial work, barriers, or communication overhead take a growing share of each step | Measure scaling efficiency at each node count, compare with the Amdahl estimate, and stop expanding until the cause is found. |

Start from the symptom column, then confirm the root cause before you change any setting. Row 1 is the one you should remember. The job runs without crashing, so only the timings give the fallback away. Pair every fix with its verification step, so you know the change worked.

Each symptom above has one main cause and one check that proves it. Do not change a setting until the check confirms the cause, because a change made on a guess can hide the real fault. The first row is the one to remember because its fallback is silent.

### Hands-on lab (6.29)

The companion lab uses two files, `code/part12/nccl_tests_benchmarking.py` and `code/part12/nccl_tests_benchmarking_lab.py`. Both live in the handbook's code folder, not in this book. The lab runs anywhere Python 3 is installed, because it uses only the standard library. You do not need a GPU or an InfiniBand adapter to run it. The lab checks the `algbw` and `busbw` math across all six collective families, parses an `all_reduce_perf` table and flags any `#wrong` integrity errors. It also exercises the three-tier bottleneck attribution engine and the straggler bisection. Last, it checks scaling efficiency and inference latency against the SLA.

The lab is a set of self-checks that run on a laptop, so you can practise the arithmetic before you touch a cluster. The cluster commands earlier in this chapter were not run on a live cluster, so the lab output is the reference for the math and nothing more.

Run it from the repository root:

```bash
python3 -B code/part12/nccl_tests_benchmarking_lab.py
```

The expected output below is the reference run recorded for this chapter. Compare each line with your own output, and treat any difference as a question to answer before you move on.

```text
=== Chapter 12.17 Lab: nccl-tests and Fabric Benchmarking ===
  [PASS] All 6 nccl-tests collective families (all_reduce, reduce_scatter, all_gather, alltoall, broadcast, reduce) are supported
  [PASS] AllReduce busbw factor 2*(n-1)/n equals 1.0 (n=2), 1.5 (n=4), 1.75 (n=8), 1.96875 (n=64), 142/72=1.972222 (n=72)
  [PASS] ReduceScatter, AllGather, and AllToAll busbw factor (n-1)/n equals 0.5 (n=2), 0.875 (n=8), 63/64=0.984375 (n=64)
  [PASS] Broadcast and Reduce busbw factor equals 1.0 for any n >= 2 (and 0.0 for n == 1)
  [INFO] V5 Lab 02 8-GPU all_reduce_perf rows: 8MiB -> algbw=20.35, busbw=35.61; 64MiB -> algbw=40.6, busbw=71.05; 512MiB -> algbw=54.39, busbw=95.18 GB/s
  [PASS] V5 Lab 02: 8 MiB (8,388,608 B) in 412.3 us on 8 GPUs -> algbw = 20.35 GB/s, busbw = 35.61 GB/s
  [PASS] V5 Lab 02: 64 MiB (67,108,864 B) in 1653.1 us on 8 GPUs -> algbw = 40.60 GB/s, busbw = 71.05 GB/s
  [PASS] V5 Lab 02: 512 MiB (536,870,912 B) in 9871.4 us on 8 GPUs -> algbw = 54.39 GB/s, busbw = 95.18 GB/s
  [PASS] Single-node 8x H100 SXM (NVLink 4, 900 GB/s): 1 GiB (1,073,741,824 B) in 2480.0 us -> algbw = 432.96 GB/s, busbw = 757.68 GB/s
  [PASS] Multi-node 64-GPU (8 nodes x 8x400G NDR IB): 1 GiB in 5850.0 us -> algbw = 183.55 GB/s, busbw = 361.36 GB/s
  [PASS] nccl-tests sweep (-b 8M -e 1G -f 2 -g 1 on 8 MPI ranks, -w 5 -n 20) steps through 8 sizes and 400 total collective launches
  [PASS] 13-column all_reduce_perf parser validates #wrong == 0, 0 formula mismatches, and peak busbw = 95.67 GB/s
  [PASS] Parser flags data-corruption failure when #wrong > 0
  [PASS] V7 Ch10 Tier 1: nvbandwidth = 28.0 GB/s (vs 50-60 GB/s PCIe Gen5 x16) isolates downtrained x8 PCIe link
  [PASS] V7 Ch10 Tier 2a: ib_write_bw = 195.0 Gbps (vs 390.0 Gbps on 400G NDR) isolates physical link/optics width degradation
  [PASS] V7 Lab 03 Tier 2b: host RDMA = 390.0 Gbps but --use_cuda = 110.0 Gbps isolates GPUDirect RDMA / peermem / SYS locality
  [PASS] V5 Lab 02 Tier 3b: multi-node 58.2 GB/s vs single-node 95.18 GB/s (61.15% < 80% gate) isolates multi-node NCCL path
  [PASS] V7 Ch10 Tier 4: hardware and nccl-tests pass (88.0 GB/s), but PyTorch DDP is at 32.0 GB/s due to 256 KB fragments (fix bucket_cap_mb 25->50 MB)
  [INFO] Binary-search straggler bisection: N=8 -> 3 splits (dgx-05); N=64 -> 6 splits (dgx-41, saves 58 runs); N=128 -> 7 splits (dgx-093, saves 121 runs)
  [PASS] Binary bisection on N=8 nodes isolates dgx-05 in exactly ceil(log2(8)) = 3 split steps (4 total runs)
  [PASS] Binary bisection on N=64 nodes isolates dgx-41 in ceil(log2(64)) = 6 split steps (7 total runs vs 64 linear runs, saving 58)
  [PASS] Binary bisection on N=128 nodes isolates dgx-093 in ceil(log2(128)) = 7 split steps (8 total runs vs 128 linear runs, saving 121)
  [INFO] DAI Ch10 scaling: 8-GPU eff=81.25%, 64-GPU effective=33.28 GPUs (wasted=30.72 GPUs, $46448.64), 16-GPU iter=33.0ms (18.15ms comm)
  [PASS] DAI Ch10: 6.5x speedup on 8 GPUs yields 81.25% scaling efficiency and predicts 13.0x speedup on 16 GPUs
  [PASS] DAI Ch10: 64 GPUs at 52% scaling efficiency yields 33.28 (~33) effective GPUs and 30.72 (~31) wasted GPUs ($46,448.64 / ~$50k over 336 h at $4.50/GPU-hr)
  [PASS] DAI Ch10 Fig 10.1: Iteration time drops 155 ms (1 GPU, 0% comm) -> 33 ms (16 GPUs, 55% comm = 18.15 ms comm + 14.85 ms compute, 4.70x speedup)
  [PASS] DAI Ch10 Amdahl's Law: 10% serial work bounds max speedup to 10.0x at infinite GPUs (8.77x at 64 GPUs)
  [PASS] DAI Ch10 e2e_latency = TTFT + (output_tokens - 1) * ITL: 16 tokens -> 45 + 15*10 = 195.0 ms; 201 tokens -> 45 + 200*10 = 2045.0 ms
  [PASS] DAI Ch10 System A (100 ms mean, P99 = 110 ms <= 200 ms SLA) passes SLA while System B (80 ms mean, 5% at 500 ms -> P99 = 500 ms = 2.5x SLA) fails
  [PASS] Invalid collective name raises FabricBenchmarkError

Summary: 27 passed, 0 failed
```

The last line should read `Summary: 27 passed, 0 failed`. If a line shows `[FAIL]` instead of `[PASS]`, start with that check, because each line names the calculation it covers.

### Common first mistakes (6.29)

Each of the six mistakes below produces a number that looks plausible, which is why it is easy to miss. Read each one as a warning sign you can check in your own results.

These six mistakes share one feature. Each one gives a result that looks reasonable at a glance, so it can pass a quick review. Reading the lines slowly, with the formula in mind, is the cheapest defense against all six.

1. Comparing algorithmic bandwidth with the hardware spec. At n = 64 GPUs, AllReduce `busbw` is 1.96875 x `algbw`. If you read an `algbw` of 183.55 GB/s and conclude that an 8x400G NDR node runs under 50% utilization, you have ignored the 2(n - 1)/n ring multiplier. The bus bandwidth in this illustrative example is 361.36 GB/s, which would be 90.34% of line rate. The ring multiplier is the step that turns one into the other, so never skip it.

The first mistake is easy to make because the spec sheet is the number everyone remembers. The algorithmic figure looks low next to it, but the two numbers measure different things. Convert with the factor before you judge the fabric.

2. Judging fabric health from small messages, or ignoring data-integrity errors. Small collectives from 8 B to 64 KiB are dominated by kernel launch and network hop latency, not by link bandwidth. The reverse trap is also real. A high bus bandwidth at 1 GiB with `#wrong` above zero means the fabric or GPU memory is corrupting tensors. A fast result with errors is a failed result, however good the bandwidth looks.

Small messages test the launch path, which is a different question from the wire speed. Large messages test the wire, but they can also hide corruption if no one checks the integrity column. Look at both ends of the sweep, and keep the integrity column in view at every size.

3. Timing asynchronous GPU work without synchronization or warmup. Starting or stopping a host timer without `torch.cuda.synchronize()` measures only Python kernel-launch overhead. Skipping the first 5 to 10 eager steps, or the first 20 to 50 `torch.compile` steps, contaminates the benchmark with JIT compilation. Warmup exists to absorb that one-time cost, so the timed rows should start only after it is gone.

Think of a stopwatch that starts when you put the kettle on rather than when the water boils. It records the wrong interval because the work finishes later on another part of the machine. The synchronize call makes the stopwatch wait for the water.

4. Measuring per-rank iteration time after the collective to hunt stragglers. A collective synchronizes all participants, so post-collective iteration times look identical on every rank. Measure the pre-collective compute and dataload arrival time instead, or query `ncclras` on port 28028, to find the rank that arrived late. The clock you start after the barrier measures the wait as well as the work, which is exactly what hides the straggler.

The trap is that a barrier makes every rank share the same finish time. The clock then records the slowest rank's arrival for everyone, and the one rank that caused the delay looks like all the others. Record the arrival time before the barrier to find the late rank.

5. Hard-coding a GID index or socket interface name across heterogeneous nodes. Modern NCCL selects the RoCE GID index dynamically, so hard-coding `NCCL_IB_GID_INDEX=3` can break nodes whose GID tables differ. Hard-coding `=eth0` fails too when interface names vary. Use prefix exclusion rules such as `^docker,lo` instead, and verify with `show_gids`.

A hard-coded value is like a house key cut for one lock. It works on the door it was cut for and fails on every other door in the building. Patterns and automatic selection are the master keys that fit more than one node.

6. Exceeding the 64-socket limit, or assuming socket variables tune InfiniBand RDMA. `NCCL_SOCKET_NTHREADS` and `NCCL_NSOCKS_PERTHREAD` tune only the NET/Socket TCP transport, and their product is capped at 64 connections per communicator. They have zero effect on InfiniBand or RoCEv2 NET/IB RDMA data paths. Because the names sound like RDMA settings, engineers often reach for them on a slow RDMA path, and that is the wrong knob.

The mix-up is natural, because the names of the socket variables sound like RDMA settings. Remember that they belong to the TCP path only. On an RDMA job they are the wrong knob, however much they sound like the right one.

Before you publish a benchmark number, check it against these six traps. Use the six traps as a final review step before any number leaves your desk. Each trap is quick to check, and each one can turn a good-looking result into a wrong decision.

### Exercises (6.29)

Work through these six exercises in order, using the inputs in the block after the list. Each one asks for a specific result, and the answers depend on the exact parameters, so do not round them early.

Work through the exercises in order, because later ones reuse the values you computed earlier. Keep your own scratch notes beside the lab so you can compare each answer with the code.

1. Start with the bandwidth math across collective families. Use `compute_collective_bandwidths` and the parameters below. Compute the algorithmic bandwidth in GB/s for each of the five collectives at n = 8 on the 512 MiB tensor. Compute the exact conversion factor for each collective. Compute the bus bandwidth in GB/s for each collective. Repeat the `all_reduce_perf` calculation for the 1 GiB tensor on 8 H100 GPUs over single-node NVSwitch. Then calculate the 1 GiB result across 64 GPUs on 8 nodes of 8x400G NDR InfiniBand.
2. Next, classify the failures. Use `diagnose_benchmark_tier` on the four commissioning cases below. Identify the exact failing tier for each case. Identify the root cause for each case.
3. Practice binary-search bisection. Use `bisect_straggler_node` on the 64-node cluster below, where one node has a degraded optical transceiver. List the exact node-range splits needed to isolate the faulty node. State the number of split runs. State the total runs, including the initial full-cluster run. State how many runs you save compared with 64 sequential single-node removals. Then write the HCA filter command that isolates the degraded rail. Write the `ib_write_bw` command that tests the same rail.
4. Work through scaling and waste. Use `evaluate_training_scaling_and_waste` and `compute_amdahl_speedup` on the parameters below. Compute the 8-GPU speedup, the scaling efficiency and the predicted 16-GPU speedup. Compute the effective GPU count for the 64-GPU run. Compute the wasted GPU count, the wasted GPU-hours and the wasted cloud cost in dollars. Then compute the 16-GPU speedup and scaling efficiency. Compute the communication and compute milliseconds per step. Last, compute the Amdahl's Law maximum speedup at 64 GPUs and at infinite GPUs.
5. Explain the straggler and MFU case. Using the parameters below, explain why post-collective timing fails to identify GPU 2. Compute the max-to-min imbalance ratio. Classify whether GPU 2 has a hardware fault or a software bottleneck. Compute the achieved TFLOPS and MFU percentage before dataloader tuning on the 70B BF16 model. Compute them again after tuning. Finally, calculate the percentage reduction in iteration time when the 48.0 ms communicator initialization moves outside the step loop.
6. Last, validate inference latency against the SLA. Use `evaluate_inference_latency_and_sla` on the serving parameters below. Compute the decode latency and the end-to-end latency for the short 16-token output. Compute the same two values for the long 201-token output. Compute the TTFT percentage share for both outputs. Evaluate System A against the 200.0 ms P99 SLA. Evaluate System B against the same SLA. Explain why System B fails the SLA by 2.5x despite a 20.0 ms lower average latency.

The block below holds every input you need, along with the captured evidence each exercise refers to.

```text
Exercise input parameters and captured evidence reference:
- Ex 1 (nccl-tests math):    (a) n = 8 GPUs, size = 536,870,912 B (512 MiB, 134,217,728 float32 elements), time = 9,871.4 us across
                                 all_reduce_perf, reduce_scatter_perf, all_gather_perf, alltoall_perf, and broadcast_perf.
                             (b) 1 GiB (1,073,741,824 B) all_reduce_perf: 8x H100 NVSwitch in 2,480.0 us vs 64-GPU (8 x 8x400G NDR) in 5,850.0 us.
- Ex 2 (3-tier attribution): Baselines: nvbandwidth PCIe Gen5 x16 = 50-60 GB/s; ib_write_bw 400G NDR = ~390 Gbps; single-node 512 MiB = 95.18 GB/s (80% gate = 76.14 GB/s).
                             Case A: nvbandwidth = 28.0 GB/s | Case B: nvbandwidth = 56.0 GB/s, host ib_write_bw = 195.0 Gbps
                             Case C: host ib_write_bw = 390.0 Gbps, --use_cuda=0 = 110.0 Gbps, multi-node all_reduce_perf = 24.0 GB/s
                             Case D: single-node = 95.18 GB/s, multi-node = 88.0 GB/s (92.46%), but 8-node PyTorch DDP is 40% slow (32.0 GB/s effective).
- Ex 3 (node bisection):     64-node (512-GPU) cluster, full-cluster busbw = 65.0 GB/s vs 360.0 GB/s healthy baseline; faulty node = dgx-41; rails = mlx5_0..mlx5_7.
- Ex 4 (scaling and waste):  (a) 1 GPU = 100 samples/sec, 8 GPUs = 650 samples/sec -> predict 16 GPUs.
                             (b) 64 GPUs, 2 weeks (336 hours) at $4.50/GPU-hr ($4-$5/GPU-hr), 52% scaling efficiency (45% GPU util).
                             (c) 1 GPU = 155 ms (0% comm) -> 16 GPUs = 33 ms (55% comm); Amdahl serial fraction s = 10% (0.10) at N = 64 and N -> inf.
- Ex 5 (straggler and MFU):  (a) 4-GPU pre-collective timings = [125.3, 126.1, 1250.5, 124.8] ms; GPU 2 at 5% SM util (40 W) vs GPUs 0, 1, 3 at 96-98% (315-320 W).
                             (b) 70B BF16 on 8x H100 SXM (8 * 989 = 7,912 TFLOPS peak): 3,200 tokens/sec before tuning vs 9,000 tokens/sec after tuning (6N FLOPs/token).
                             (c) Per-step init_process_group and destroy_process_group = 48.0 ms around a 0.5 ms all_reduce (48.5 ms total -> 0.5 ms).
- Ex 6 (inference and SLA):  (a) TTFT = 45.0 ms, ITL = 10.0 ms for 16 output tokens vs 201 output tokens.
                             (b) 200.0 ms P99 SLA: System A (100.0 ms mean, uniform 90-110 ms, P99 = 110.0 ms) vs System B (80.0 ms mean, 95% @ 57.89 ms, 5% @ 500.0 ms).
```

Use this block as your only source of inputs, so every answer traces back to a value you can check.

### Interview angles (6.29)

1. "Why is `iperf3` useless for validating a 400G InfiniBand or RoCEv2 AI cluster, and what exact sequence of tools do you run instead?"
   `iperf3` runs through the kernel TCP/IP socket stack, which bottlenecks on single-core CPU interrupt and copy overhead well below 400 Gbps. It never tests RDMA Verbs or GPU BAR1 peer memory. So validate in three hardware-isolated tiers before you touch PyTorch. Tier 1 uses `nvbandwidth` and `nvidia-smi topo -m` to prove the intra-node PCIe Gen5 x16 copy speed and the NVLink status. Tier 2 runs `ib_write_bw` and `ib_write_lat` with and without `--use_cuda`. That proves raw 400G NDR wire speed, and it proves GPUDirect RDMA through `nvidia_peermem` on PIX-paired GPU and NIC pairs. Tier 3 runs nccl-tests with `all_reduce_perf`, which proves single-node and multi-node collective bus bandwidth with zero `#wrong` errors. Each tier starts only after the one before it passes.
2. "In `nccl-tests`, what is the mathematical difference between `algbw` and `busbw`, and why does AllReduce multiply by `2(n-1)/n` while ReduceScatter, AllGather, and AllToAll multiply by `(n-1)/n`?"
   Algorithmic bandwidth divides the logical tensor size S by the elapsed time t. In a ring ReduceScatter, AllGather or AllToAll across n ranks, each rank sends and receives n - 1 shards of size S/n. That moves (n - 1)/n x S bytes over its physical links. A ring AllReduce runs a ReduceScatter followed by an AllGather, so each rank moves 2(n - 1)/n x S bytes. Multiplying `algbw` by that volume factor gives `busbw`, the link bandwidth each rank actually uses. You can then compare `busbw` directly with the 50 GB/s NIC or 900 GB/s NVLink spec sheet, whatever the cluster size. Keep the two factors straight, because mixing them up changes the answer by almost a factor of two.
3. "An 8-node training job is 40% slower than expected, yet `ib_write_bw` shows 400 Gbps and `all_reduce_perf -b 1G -e 1G` hits full bus bandwidth. How do you explain this to the ML team and fix it?"
   Both `ib_write_bw` and a 1 GiB `all_reduce_perf` test large, contiguous payloads that are limited by bandwidth. Profile the PyTorch job with Nsight Systems, though, and you may see thousands of tiny, fragmented AllReduce calls, such as 256 KB payloads. For small transfers, per-collective launch and network handshake latency dominate the time spent putting data on the wire. The network is healthy, but the framework feeds it small messages. Raising DDP `bucket_cap_mb` from the 25 MB default to 50 MB merges those micro-transfers into bandwidth-bound buckets.
4. "A 128-node job hangs or runs at 20% speed. How do you find the offending rank or node without running 128 individual tests?"
   If the job is hung on NCCL 2.24 or later, query the built-in RAS daemon with `ncclras -v` on port 28028. Look for `MISMATCH`, which points to ranks lagging on collective operation counts, and `INCOMPLETE`, which points to dead processes. Sweep the kernel logs for Xid errors as well. If all ranks enter collectives on time but `all_reduce_perf` is still slow across the 128 nodes, run binary-search bisection. Split the candidate list in half at each step. That isolates the bad node in ceil(log2 128) = 7 split tests, or 8 total runs. Then test its 8 NIC rails one at a time with `NCCL_IB_HCA`. Ask the questions in that order, from the cheapest check to the most expensive one.

### Checkpoint questions (6.29)

<details>
<summary>**1. Why must you run `nvbandwidth` and `ib_write_bw` before running `nccl-tests` when troubleshooting a slow cluster?**</summary>

The `nccl-tests` binaries exercise the whole stack at once. That includes GPU HBM, PCIe switches, peer memory, NICs, cables, switch ASICs and NCCL algorithms. For example, if `all_reduce_perf` is slow and you skipped Tiers 1 and 2, you cannot tell which layer failed. The cause could be a downtrained PCIe Gen5 x8 link, a dirty optical cable, a missing `nvidia_peermem` module, or a software TCP socket fallback.
</details>

<details>
<summary>**2. What bandwidth should `nvbandwidth -t device_to_host_memcpy_ce` report on a healthy PCIe Gen5 x16 server, and what does a reading of `25–30 GB/s` indicate?**</summary>

A healthy PCIe Gen5 x16 link has 64 GB/s of raw theoretical bandwidth. In `device_to_host_memcpy_ce`, it should deliver roughly 50 to 60 GB/s. A reading of 25 to 30 GB/s means the GPU or riser has downtrained the link, either from x16 to x8 or from Gen5 to Gen4. Check `LnkSta` in `lspci -vv` to confirm which one happened. Compare your reading with the healthy baseline before you decide anything.
</details>

<details>
<summary>**3. Why is `iperf3` unsuitable for benchmarking a 400G InfiniBand or RoCEv2 fabric?**</summary>

The `iperf3` tool sends its data through the Linux kernel TCP/IP stack. That path adds socket buffer copies, context switches and CPU interrupt overhead, so the host CPU becomes the bottleneck well below 400 Gbps. The `perftest` binaries post Verbs work requests straight to the HCA and skip the OS kernel. That is why perftest checks the wire, and nccl-tests checks the collectives.
</details>

<details>
<summary>**4. In `nvidia-smi topo -m` on an 8-GPU DGX H100 node, what is the difference between `PIX`, `SYS`, and `NV18`?**</summary>

PIX means the GPU and NIC are at most one PCIe bridge apart, on the same NUMA node. That local path is the pairing you need for full-speed GPUDirect RDMA. SYS means traffic between the GPU and NIC must cross the inter-socket CPU link between NUMA nodes 0 and 1. NV18 means two GPUs are linked by 18 bonded fourth-generation NVLinks through the intra-node NVSwitch fabric, at 900 GB/s bidirectional per GPU.
</details>

<details>
<summary>**5. In `ibstat`, what does it mean when a port shows `Physical state: LinkUp` but `State: Initializing`?**</summary>

A physical state of LinkUp means the optical transceiver, laser and cable have locked at layer 1 with the switch port. A logical state of Initializing, rather than Active, means the InfiniBand Subnet Manager has not yet assigned a LID or programmed the forwarding tables. A LID is the local address the subnet manager gives each port. Read both states together, because either one alone can mislead you.
</details>

<details>
<summary>**6. What is the exact formula for `algbw` and `busbw` in `nccl-tests` for AllReduce, ReduceScatter, AllGather, AllToAll, and Broadcast across n ranks?**</summary>

Use the formulas below. The first gives `algbw`, and the rest give `busbw` for each collective.

```text
nccl-tests algbw and busbw formulas across n ranks (tensor size S bytes, time t seconds):
- Algorithmic bandwidth:           algbw = S / t
- AllReduce:                       busbw = algbw * 2(n - 1) / n
- ReduceScatter, AllGather, AllToAll: busbw = algbw * (n - 1) / n
- Broadcast and Reduce:            busbw = algbw * 1
```
</details>

<details>
<summary>**7. On an 8-GPU `all_reduce_perf` run, a `67,108,864`-byte (`64 MiB`) collective completes in `1,653.1 µs`. What are `algbw` and `busbw`?**</summary>

Work it through in this order: first `algbw`, then the ring factor, then `busbw`.

```text
64 MiB (67,108,864 B) AllReduce on n = 8 GPUs in t = 1,653.1 us:
- algbw = 67,108,864 B / (1,653.1 * 10^-6 s) = 40.60 GB/s
- Ring factor at n = 8: 2(8 - 1) / 8 = 1.75
- busbw = 40.60 GB/s * 1.75 = 71.05 GB/s
```
</details>

<details>
<summary>**8. What do the `-b`, `-e`, `-f`, `-g`, `-w`, `-n`, and `-c` flags control in `all_reduce_perf`?**</summary>

`-b` sets the minimum starting message size in bytes, and `-e` sets the largest size. `-f` sets the step factor between sizes, and `-g` sets how many GPUs each process or thread manages. `-w` sets the untimed warmup iterations, `-n` sets the timed iterations, and `-c` turns on data-integrity checking in the `#wrong` column. Together, these flags set the shape and the rigor of each sweep.
</details>

<details>
<summary>**9. What does a non-zero value in the `#wrong` column of `nccl-tests` mean, and how should you respond?**</summary>

The `#wrong` column counts elements whose reduced output failed validation against the expected result, when checking is on. Any non-zero count means silent corruption. It can come from faulty GPU HBM or SRAM, bad PCIe or RDMA transfers, or broken buffer registration. Treat it as a critical correctness failure, and do not evaluate any bandwidth numbers until it is fixed.
</details>

<details>
<summary>**10. Host-memory `ib_write_bw` between two nodes measures `390 Gbps`, but `ib_write_bw --use_cuda=0` and multi-node `all_reduce_perf` are 4x slower. What is broken?**</summary>

Host-memory RDMA at 390 Gbps uses the same NIC, cable and switch ports as `--use_cuda=0`. So the fabric itself is healthy, and the fault sits in the local GPU-to-NIC GPUDirect path. Either `nvidia_peermem` is not loaded, or PCIe Access Control Services is enabled on the switch. Another possibility is that the test paired a GPU and NIC across sockets, as SYS rather than PIX. Ruling out the fabric first saves you from chasing a healthy cable.
</details>

<details>
<summary>**11. How many benchmark runs are required to isolate a single slow straggler node among `64` nodes using binary-search bisection versus linear testing?**</summary>

Bisection halves the suspect pool at each step. It needs ceil(log2 64) = 6 split steps, or 7 runs including the first 64-node test. Linear testing of 64 nodes takes 64 runs, so bisection saves 58 runs.
</details>

<details>
<summary>**12. What is the difference between `NCCL_RUN_DIAGNOSTICS=1` and `ncclras`, and which NCCL versions introduced them?**</summary>

`NCCL_RUN_DIAGNOSTICS=1` came in NCCL 2.31. It runs active hardware and P2P checks during communicator initialization, before the workload starts. `ncclras` came in NCCL 2.24 and listens on port 28028. You query it while a job runs or hangs. It reports `MISMATCH` for ranks with lagging collective counts, or `INCOMPLETE` for dead or unresponsive ranks. Use the first before a job runs, and the second when a job is already stuck.
</details>

<details>
<summary>**13. Why does measuring iteration time immediately after `dist.all_reduce` fail to identify a compute or dataloader straggler?**</summary>

`dist.all_reduce` is a synchronous collective barrier. Fast ranks that finish their forward and backward passes in 125 ms block inside the collective until the slow rank, which takes 1,250 ms, arrives. Every rank then reports about 1,250 ms, so the straggler is hidden. Call `torch.cuda.synchronize()` and record each timestamp *before* you enter the collective. A timer placed in the right spot shows the slow rank in its own numbers.
</details>

<details>
<summary>**14. A distributed training job on `64` GPUs has `52%` scaling efficiency over a 2-week (`336`-hour) run at `$4.50`/GPU-hour. How many GPUs and dollars are wasted?**</summary>

```text
64-GPU fleet waste calculation (52% scaling efficiency, 336 hours @ $4.50/GPU-hr):
- Effective GPUs:   64 * 0.52         = 33.28 (about 33) GPUs
- Wasted GPUs:      64 - 33.28        = 30.72 (about 31) idle GPUs
- Wasted GPU-hours: 30.72 * 336       = 10,321.92 GPU-hours
- Wasted cost:      10,321.92 * $4.50 = $46,448.64 (about $50,000)
```
</details>

<details>
<summary>**15. What is the formula for scaling efficiency, and what does an `81.25%` scaling efficiency at `8` GPUs mean?**</summary>

Scaling efficiency equals Throughput_N / (N x Throughput_1). At 81.25% efficiency on 8 GPUs, the job reaches 8 x 0.8125 = 6.5x single-GPU throughput instead of 8.0x. The remaining 18.75% of ideal linear throughput is lost to communication and synchronization overhead.
</details>

<details>
<summary>**16. According to Amdahl's Law, what is the maximum theoretical speedup on `64` GPUs and on infinite GPUs if `10%` of a training step is strictly serial?**</summary>

With a serial fraction s = 0.10, the maximum speedup on N = 64 GPUs is 1 / (0.10 + 0.90/64) = 8.77x. As N grows without limit, the speedup is bounded by 1 / 0.10 = 10.0x, no matter how many GPUs you add. Serial work is the part of each step that cannot run in parallel, so it sets the ceiling.
</details>

<details>
<summary>**17. Why can a GPU show `99%–100%` utilization in `nvidia-smi` while achieving only `17%–22%` Model FLOPs Utilization (`MFU`)?**</summary>

The `nvidia-smi` GPU utilization metric reports the share of sampling intervals in which at least one CUDA kernel was active. A GPU spinning inside an `ncclKernel_AllReduce` wait loop, or running thousands of small memory-bound kernels, still shows 100% utilization. Its Tensor Cores may sit mostly idle, though. Check real efficiency with MFU, and confirm it with Nsight Compute: `ncu --metrics sm__throughput.avg.pct_of_peak_sustained_elapsed`. Utilization tells you the GPU is busy, while MFU tells you the work is useful.
</details>

<details>
<summary>**18. How do `TTFT` and `ITL` (`TPOT`) combine to determine end-to-end LLM inference latency (`e2e_latency`), and which dominates for short versus long outputs?**</summary>

End-to-end latency equals TTFT + (output_tokens - 1) x ITL. For short outputs of 10 to 20 tokens, TTFT is a large share of the total. It covers prompt tokenization and compute-bound prefill. For outputs of 100 tokens or more, memory-bandwidth-bound decode takes 90% to 98% of total request latency.
</details>

<details>
<summary>**19. Why is reporting only average latency dangerous for inference SLAs, and what do `P50`, `P95`, and `P99` represent?**</summary>

Averages hide outliers. A system with an 80 ms average, where 5% of requests take 500 ms, has a P99 of 500 ms. That breaks a 200 ms P99 SLA by 2.5x. P50 is the median and represents typical requests. P95 is the usual operational SLA target. P99 is the worst-case tail, which 1% of requests experience. The average hides exactly the slow requests that users notice.
</details>

<details>
<summary>**20. When comparing model accuracy between a single-GPU baseline and a distributed training or quantized inference run, how do you distinguish random variance from a real regression?**</summary>

Evaluate both models on the same held-out benchmark, across several seeds or samples, and run a significance test. A 0.5% accuracy delta with p = 0.3 is consistent with random noise. The same 0.5% drop with p = 0.001 is a statistically significant numerical or synchronization regression. One run can mislead you, so compare several runs before you decide.
</details>

## 6.30 NCCL debugging: hangs, timeouts and errors

### Basics before you start

In simple words, a hang is a job that stops moving without crashing. A timeout is a timer that gives up and reports an error after a set wait. On a GPU cluster, a timeout is often the only message you get, and it is often misleading.

Most distributed training uses collectives. A collective is a step where every GPU must take part before any GPU can continue. The main ones are AllReduce, ReduceScatter, AllGather, Broadcast, Reduce and AllToAll. Because each one waits for everyone, one late GPU slows down all the others.

A rank is one process that owns one GPU. A process group is the set of ranks that take part in one kind of collective. NCCL is the library that runs the collective on the GPUs. PyTorch wraps NCCL in a layer called ProcessGroupNCCL. That wrapper owns the watchdog, which is the timer that reports timeouts.

A few more terms come up in this part.

- Xid. A numbered error that the NVIDIA kernel driver writes to the kernel log, for example `NVRM: Xid 79`. The number tells you the kind of fault.
- Sequence number (SeqNum or seq_id). The count of collectives a process group has run so far. Ranks should match on this number. A rank that is behind has a lower number.
- Bootstrap. The short TCP handshake at start-up, where ranks exchange addresses and a unique ID so they can find each other.
- Flight Recorder. A PyTorch feature that keeps a short history of recent collectives on each rank. It is a ring buffer, which means it overwrites the oldest entries first.
- RAS. Reliability, availability and serviceability. In NCCL, it is a small background service that lets you query a running job.
- Straggler. A rank that is slower than the others, so the rest wait for it.
- Silent fallback. NCCL uses a slower path without an error. The job runs, but slowly.
- MIG (Multi-Instance GPU). A feature that splits one GPU into isolated parts. Parts cannot share NVLink with each other.

A small example helps. A job of 1,024 GPUs stops at SeqNum 4821. The log prints a timeout on 1,023 ranks. Those ranks are healthy. They reached the collective and waited. The one rank that never reached it is the one to find.

### 1. The four-layer debugging ladder and the Llama 3 405B reliability baseline

When a distributed training job stalls, every GPU shows the same outward symptom. Utilization either drops to zero, or it stays pinned at full capacity inside a spin-wait kernel until a timeout kills the job. A spin-wait kernel is a GPU function that loops and checks a flag until the data arrives. It is tempting to blame the switches straight away, but if you do, you may spend hours on links that are healthy. Four different subsystems can produce this same cluster-wide stall.

Picture a training job that stops making progress at two in the morning. The dashboard shows every GPU busy or every GPU idle, depending on how the job is failing. Either way, the team wants a cause before the next shift. The four subsystems below are the places where a cluster-wide stall usually starts, and each one leaves different evidence behind.

1. **Slurm or Kubernetes launch and OS limits.** A rank may fail to start because of a cgroup process limit. It may be unable to pin RDMA memory under a restrictive memlock limit, or it may run out of POSIX shared memory. A cgroup is the Linux limit group that caps the resources a container can use.
2. **Process-management and TCP bootstrap rendezvous.** Ranks start on every node, but NCCL picks an unreachable local bridge interface. Or it runs out of ephemeral TCP ports during communicator initialization. An ephemeral port is a short-lived port number that the system picks for an outgoing connection.
3. **Application, framework or collective execution.** Ranks start cleanly, but one rank is starved upstream by a slow dataloader. It may take a divergent branch in Python, or leave a parameter unused in DistributedDataParallel.
4. **GPU silicon, NVLink or RDMA fabric hardware.** One rank hits an unrecoverable GPU Xid fault. An NVLink lane degrades and falls back to PCIe. Or an InfiniBand or RoCEv2 switch port starts dropping packets.

Each of these four starting points leaves a different trail in the logs. A launch limit usually shows up as a rank that never appears in the process list. A bootstrap problem shows up as a hang before the first collective. An application problem shows up as one rank that is behind on operation count. A hardware problem shows up in the kernel log as an Xid or a link error. Knowing which trail you are looking at saves time when you open the logs.

Meta's 54-day pretraining run of Llama 3 405B on 16,384 H100 GPUs shows why systematic triage is mandatory at scale. Over that whole run, the job had 419 unexpected interruptions. That works out to one interruption every 3.09 hours on average.

Read this paragraph as a reminder that the largest runs teach the most useful lessons. The failures in that run were not exotic. They were ordinary faults repeated across a very large fleet, and each one turned into a fleet-wide stall because collectives link every rank together. For your own cluster, the lesson is that a single small fault deserves a fast and systematic check, not a long guess.

| Component | Category | Interruption count | % of interruptions (`419` total) | Operational signature in NCCL and system logs |
|---|---|---|---|---|
| **Faulty GPU** | GPU | `148` | `35.3%` | `Xid 79` (fallen off bus), `Xid 61`/`62` (microcontroller halt), `ncclUnhandledCudaError=1` or peer `ncclRemoteError=6` |
| **GPU HBM3 memory** | GPU | `72` | `17.2%` | `Xid 48` (double-bit uncorrectable ECC), `Xid 94`/`95` (contained or uncontained ECC), `Xid 63`/`64` (row remap event or failure) |
| **Software bug** | Dependency | `54` | `12.9%` | Rank collective desync, OOM, or `ncclInvalidUsage=5` / `ncclInvalidArgument=4` |
| **Network switch or cable** | Network | `35` | `8.4%` | `SymbolErrorCounter` / `LinkDownedCounter` rising, `local_ack_timeout_err`, all ranks stuck on identical `SeqNum` |
| **Host maintenance** | Unplanned maintenance | `32` | `7.6%` | Node reboot or drain; `INCOMPLETE` row in `ncclras` and `ncclRemoteError=6` on surviving peers |
| **GPU SRAM memory** | GPU | `19` | `4.5%` | L1, L2 or register file uncorrectable parity or ECC fault (`nvidia-smi -q -d ECC`) |
| **GPU system processor** | GPU | `17` | `4.1%` | GSP firmware timeout (`Xid 119`/`120`); `nvidia-smi` hangs on affected host |
| **NIC** | Host | `7` | `1.7%` | ConnectX HCA PCIe or firmware fault (`mlx5_core` error in `dmesg`, `ibstat` `Down`) |
| **NCCL watchdog timeouts** | Unknown | `7` | `1.7%` | `ProcessGroupNCCL` watchdog fired (`WorkNCCL` timeout) without an obvious single hardware counter |
| **Silent data corruption** | GPU | `6` | `1.4%` | NaN or loss spike without Xid; caught by deterministic replay or per-GPU validation checks |
| **GPU thermal interface and sensor** | GPU | `6` | `1.4%` | `HW Thermal Slowdown` (`1,980 MHz` down to `1,833 MHz` or lower at `85 °C` or more), creating a `10x` straggler |
| **SSD** | Host | `3` | `0.7%` | Local NVMe read stall starving the dataloader on one rank (`SM util = 2%`, `opCount` lagging) |
| **Power supply** | Host | `3` | `0.7%` | PSU brownout or `HW Power Brake Slowdown` (`300 W` down to `200 W` cap) |
| **Server chassis** | Host | `2` | `0.5%` | Chassis fan or management fault (`ipmitool sdr type Fan`) |
| **IO expansion board** | Host | `2` | `0.5%` | PCIe switch (`PIX`/`PXB`) link width or speed downgrade (`Gen5 x16` to `Gen3 x8`) |
| **Dependency** | Dependency | `2` | `0.5%` | External service or storage mount hang |
| **CPU** | Host | `2` | `0.5%` | Host CPU machine check exception (MCE) or lockup |
| **System memory** | Host | `2` | `0.5%` | Host DDR5 EDAC error or kernel panic |

Read the category column first, then the signature column, which tells you which log line to search for. Two lessons stand out from these 419 interruptions. GPU silicon and memory faults caused 268 of them, which is 64.0% of the total. That outnumbers network switch, cable, and NIC failures by more than 6.3x. The second lesson comes from the barrier behaviour of collectives. One faulty GPU blocks the other 16,383 GPUs inside `ncclAllReduce` until the watchdog aborts the job.

The category column tells you where a fault lives, and the signature column tells you what to search for. A GPU fault points you toward the kernel log and the GPU health tools. A network fault points you toward the port counters. A host fault points you toward the node itself. Start with the category that matches your evidence, then move to the signature that matches your log.

Pace matters during an incident. A team that tries every row at once spends its first half hour reading logs and not deciding anything. A better rhythm is to write down the one question you are answering, run the single check that answers it, and only then open the next log. Each answer narrows the set of possible causes, and the notes you keep along the way become the timeline for the post-incident review.

```text
Fleet barrier amplification in Llama 3 405B:
- GPU silicon + memory faults: 148 + 72 + 19 + 17 + 6 + 6 = 268 interruptions (64.0%)
- Network switch/cable + NIC faults: 35 + 7 = 42 interruptions (10.0%), ratio = 6.38x (more than 6.3x)
- Single-GPU blast radius: 1 / 16,384 GPUs = 0.0061% of the fleet stalls the remaining 16,383 GPUs
```

#### 1.2 The four-layer joint debugging ladder

A bottom-up ladder keeps you from inspecting spine switches when the real culprit is a container bridge or a starved dataloader. A spine switch is a core switch in the fabric. Verify each layer in order. Move up only after you have confirmed that the current layer is clean.

Think of the ladder as a building inspection that starts in the basement. You check the foundation, then the structure, then the wiring, and only then the fixtures on the top floor. Inspecting the top floor first is tempting, because that is where the visible problem is, but a cracked foundation can cause a leak that appears upstairs. The order is the protection against chasing symptoms.

```mermaid
flowchart TD
    L1["Layer 1: Launch & OS/Container Limits<br/>All ranks alive? pids.max, ulimit -l memlock, /dev/shm >= 16 GiB?"] -->|"All processes & limits valid"| L2["Layer 2: Rendezvous & Bootstrap<br/>Slurm PMIx plugin matched? NCCL_SOCKET_IFNAME & ports 50000-51000 open?"]
    L2 -->|"TCP bootstrap & UniqueId exchanged"| L3["Layer 3: NCCL Init, Watchdog, Flight Recorder & RAS<br/>ncclras:28028, TORCH_FR_BUFFER_SIZE, NCCL_DEBUG=INFO opCount parity?"]
    L3 -->|"All ranks entered same SeqNum & OpType"| L4["Layer 4: Silicon (Xid/NVLink) & RDMA Fabric<br/>dmesg Xid 74/79/48, topo -m PIX fallback, ibstat, perfquery, RoCE PFC/DSCP?"]
    L3 -->|"1 rank missing or lagging opCount"| S1["Isolate Laggard Rank: Alive+Low SM% = Dataloader/CPU;<br/>Dead/Xid = GPU Hardware; Mismatched Op = Code Deadlock"]
```

Each layer has one question, one command to run and one signature to look for. The first column names the layer, the second states the question it answers, and the last column shows what a failure looks like on that layer. If a layer's question has a clear yes answer, move to the next layer. If the answer is no, stop there, because the layers above it cannot be trusted until this one is fixed. Treat the commands as untested until you run them on your own cluster, since the source did not run them on live hardware.

| Layer | Core diagnostic question | Fast verification command (not tested on live hardware) | Signature of failure at this layer |
|---|---|---|---|
| **Layer 1: Launch and limits** | Did every rank start with the required OS and container limits? | `srun --jobid=<id> --ntasks-per-node=1 bash -c 'echo "$(hostname): procs=$(pgrep -fc python3) memlock=$(ulimit -l) shm=$(df -h /dev/shm \| tail -1)"'` | Missing rank process (`pids.max`), `ibv_reg_mr` or `ibv_create_qp failed` (`memlock`), or `Error 28: No space left on device` on `/dev/shm/nccl-*` (`ncclSystemError=2`) |
| **Layer 2: Rendezvous** | Did all ranks exchange bootstrap addresses? | `srun --mpi=list`; check `NCCL_SOCKET_IFNAME=^docker,lo` and `/proc/sys/net/ipv4/ip_local_port_range` (`50000 51000`) | Hang inside `init_process_group` or `ncclCommInitRank` before any collective runs; `connect() timed out` on an unreachable `docker0` or `virbr0` subnet |
| **Layer 3: NCCL and framework** | Which transport was chosen, and which rank is behind on `opCount` or `seq_id`? | `ncclras -v` (`localhost:28028`), `TORCH_FR_BUFFER_SIZE=2000`, `NCCL_DEBUG=INFO NCCL_DEBUG_SUBSYS=INIT,COLL,GRAPH,ENV`, `NCCL_RUN_DIAGNOSTICS=1` | `MISMATCH` (`opCount 4820` vs `4821`) or `INCOMPLETE` in `ncclras`; Flight Recorder shows rank k never entered `seq_id`; fallback to `NET/Socket` or `Gloo` |
| **Layer 4: Silicon and fabric** | Did a GPU throw an `Xid`, drop an `NVLink`, or suffer RDMA packet loss or PFC pause? | `dmesg -T \| grep -i xid`; `nvidia-smi topo -m`; `dcgmi nvlink -e`; `ibstat`; `perfquery -x`; `rdma statistic`; `ethtool -S <nic>`; `nv show qos roce` | `Xid 79`, `48` or `95` in `dmesg`; `PIX` where `NV12` or `NV18` is expected (`Xid 74`); `SymbolErrorCounter`, `local_ack_timeout_err`, or `rnr_nak_retry_err` rising |

### 2. `ncclResult_t` error codes (0 to 6), `/dev/shm` exhaustion, and layer 1 and 2 bootstrap failures

When an unrecoverable fault hits, NCCL usually aborts with an explicit status code instead of hanging in silence. That code matters. Misread it, and you will send an application bug to the network team, or a hardware fault to the software developers.

Think of the return code as a short note left by the subsystem that failed. A good note tells you where to look, and a misread note sends the investigation to the wrong team. The table below turns each note into a starting point you can act on in the first minutes of an incident.

NCCL defines seven standard `ncclResult_t` codes, numbered 0 to 6. A non-blocking operation that is still running returns `ncclInProgress=7`. Each code maps to one C enum name, one human-readable string from `ncclGetErrorString()`, and one originating subsystem.

The seven codes form a simple scale. Zero means the operation worked. Codes one to six each name a different kind of failure, from an unhandled device error through a bad argument to a dead peer. The last value, seven, is not a failure at all. It means the call has been accepted and is still running, which matters when you read a log that appears to stop.

#### 2.1 Complete `ncclResult_t` error taxonomy (0 to 6)

| `ncclResult_t` code | Enum name | `ncclGetErrorString()` log string | Originating subsystem | Concrete root causes | Immediate triage action |
|---|---|---|---|---|---|
| **`0`** | `ncclSuccess` | `"no error"` | None | Operation succeeded | None |
| **`1`** | `ncclUnhandledCudaError` | `"unhandled cuda error"` | CUDA runtime and GPU driver | Asynchronous CUDA kernel fault on the same stream or device (`Xid 13` illegal instruction, `Xid 31` MMU page fault, `Xid 43` command processor hang, `Xid 48`, `94` or `95` uncorrectable ECC, `Xid 79` GPU fell off bus), or `CUDA_ERROR_OUT_OF_MEMORY` before the NCCL launch | Sweep `dmesg -T \| grep -i xid` on all nodes; rerun with `CUDA_LAUNCH_BLOCKING=1` to attribute the exact failing kernel before NCCL |
| **`2`** | `ncclSystemError` | `"unhandled system error"` | Linux OS, container, Verbs or NVML | `/dev/shm` exhaustion (`Error 28: No space left on device` when NCCL allocates `/dev/shm/nccl-*` under the Docker or Kubernetes `64 MiB` default), `ulimit -l` memlock ceiling (`Call to ibv_create_qp failed` or `ibv_reg_mr failed`), socket port exhaustion, or a fatal NVLink or PCIe link error | Check `df -h /dev/shm` (mount `16 GiB` or more), verify `ulimit -l` is `unlimited`, and inspect the `NCCL WARN` lines just above the abort |
| **`3`** | `ncclInternalError` | `"internal error"` | NCCL internal state, P2P or version mismatch | Running PyTorch's bundled NCCL against a mismatched system `libnccl.so`, corrupted internal proxy ring state, broken P2P BAR1 mapping, or passing an invalid algorithm token to `NCCL_ALGO` on NCCL 2.24 or later | Verify `torch.cuda.nccl.version()` matches `libnccl` on all nodes; check `nvidia-smi topo -m` and unset custom `NCCL_ALGO` overrides |
| **`4`** | `ncclInvalidArgument` | `"invalid argument"` | Application or framework API call | Passing a `NULL` `sendbuff` or `recvbuff` pointer, a negative element count, an out-of-range rank (below `0` or at or above `nranks`), or an unsupported `ncclDataType_t` or `ncclRedOp_t` | Enable `TORCH_DISTRIBUTED_DEBUG=DETAIL` and validate tensor device, dtype and pointer allocation before the collective |
| **`5`** | `ncclInvalidUsage` | `"invalid usage"` | Application collective ordering and registration | Two ranks on the same node assigned the same GPU device (`torch.cuda.set_device(local_rank)` omitted), asymmetric `ncclCommRegister()` buffer registration across ranks, or mismatched `ncclGroupStart()` and `ncclGroupEnd()` calls | Set `local_rank = int(os.environ["LOCAL_RANK"]); torch.cuda.set_device(local_rank)` before `init_process_group`; audit group and buffer registration symmetry |
| **`6`** | `ncclRemoteError` | `"remote process exited or there was a network error"` | Remote peer process and RDMA network | A remote rank died (OOM killer, `SIGSEGV`, `Xid 79` or `48`) and closed its socket or queue pair, or an InfiniBand or RoCEv2 queue pair exceeded its retry limit (`local_ack_timeout_err`, `rnr_nak_retry_err`) because of a downed link or a PFC storm | Do **not** debug the rank that printed `ncclRemoteError` first. Find the rank that exited earliest (or check `ncclras -v` and `rdma statistic`) |

Start with the originating subsystem column, because it tells you where you should look first. The immediate triage column then gives the first command to run for each code.

Read each row in two steps. First, look at the subsystem column to decide which team or layer owns the problem. Second, read the immediate triage column to see the first command that narrows it down. Doing these two steps in order keeps you from sending a driver fault to the application team, or an application bug to the hardware team.

#### 2.2 Container `/dev/shm` `64 MiB` exhaustion leads to `ncclSystemError` (code 2, errno 28)

A frequent layer 1 failure hits you when an 8-GPU training job starts inside a Docker container or a Kubernetes pod, then crashes during communicator setup. Docker and Kubernetes both mount `/dev/shm`, the POSIX shared-memory filesystem, at 64 MiB by default. NCCL allocates its intra-node shared-memory buffers and proxy control rings as soon as it starts. That small ceiling runs out almost immediately.

Picture a team that moves a working training script from a bare-metal server into a container. The script runs fine on the server, and the container starts without complaint. Then the first collective crashes. The cause is not the code or the GPUs. It is a small default in the container runtime that was never changed.

Each rank needs its channel buffers plus its control metadata. That sum is then multiplied across the local GPUs and the active communicators.

Think of shared memory as a shared parking lot. Each rank parks its buffers in the lot, and every communicator needs its own spaces too. A small lot works for a single car, but it fills up quickly when many cars arrive at once. The formula below adds up the cars, so you can see whether the lot is big enough before the first car arrives.

```text
SHM_req = M x R_local x (C x NCCL_BUFFSIZE + Control_rank)
```

| Parameter | Symbol | Example value | Notes |
|---|---|---|---|
| Default container `/dev/shm` ceiling | (none) | `64.0 MiB` (`67,108,864 B`) | Standard default in Docker and Kubernetes pod specs |
| Local GPUs per node | R_local | `8` | Standard 8-GPU training node |
| Active channels per rank | C | `16` | Typical channel count for intra-node transport |
| Buffer size per channel | NCCL_BUFFSIZE | `4 MiB` (`4,194,304 B`) | Default buffer size per channel |
| Per-rank control metadata | Control_rank | `2 MiB` | Proxy and ring control structures per rank |
| Active communicators | M | `2` | For example, 1 data-parallel and 1 tensor-parallel group |
| Total required `/dev/shm` | SHM_req | `1,056.0 MiB` (`1,024 MiB` + `32 MiB`) | Exceeds the `64.0 MiB` default by `16.5x`, raising `errno 28` (`ENOSPC`) |

You can work the example through in three steps. Each rank needs 16 channels at 4 MiB, which is 64 MiB, plus 2 MiB of control metadata. That makes 66 MiB per rank. Eight GPUs across two communicators multiply that 66 MiB by 16, which gives the 1,056.0 MiB in the table.

Walk through the three steps on paper before you touch the container. Each step is a multiplication or an addition, and the result is the same figure NCCL will ask the operating system for. If your own numbers give a much larger figure, check the channel count first, because it has the biggest effect on the total.

When NCCL asks for 1,056.0 MiB against a 64.0 MiB limit, `posix_fallocate` fails on `/dev/shm/nccl-*` with Linux errno 28. Errno 28 means there is no space left on the device. NCCL then aborts with `ncclSystemError`, which is return code 2.

The operating system does not warn about the shortfall until NCCL asks for the space. That is why the failure appears during startup rather than during the job itself. The fix is to size the mount before the job starts, so the request fits from the first call.

```text
NCCL WARN Error 28 : No space left on device
NCCL INFO include/shm.h:48 -> 2
NCCL INFO init.cc:904 -> 2
RuntimeError: NCCL error in: .../ProcessGroupNCCL.cpp, unhandled system error, NCCL version 2.21.5
ncclSystemError: System call (e.g. socket, malloc) or external library call failed or device error.
```

In production, pass `--shm-size=16g` or `--ipc=host` to `docker run`. In Kubernetes, mount an in-memory `emptyDir` volume with a 16Gi size limit at `/dev/shm`. Do not work around shared-memory exhaustion by setting `NCCL_SHM_DISABLE=1` in production. Disabling shared memory forces fallback copies, which add context switches and throttle intra-node bandwidth. Size the mount correctly and leave the setting alone.

Mounting a larger shared-memory area is a clean fix because it changes nothing about the algorithm. The job still uses the same channels, buffers and transports. It simply has room to create the buffers it asks for. A quick check with a disk usage command inside the container confirms the new size before you launch the job.

#### 2.3 `memlock` limits, Slurm PMIx, `NCCL_SOCKET_IFNAME` and ephemeral ports (`50000 51000`)

Even with a correctly sized `/dev/shm`, your job can fail at layer 1, or hang at layer 2, before a single collective kernel runs. Host memory-pinning ceilings block RDMA verb registration. Mismatched Slurm PMI plugins, unreachable container bridges, or narrow ephemeral port ranges stall the TCP bootstrap handshake. PMI and PMIx are the process-management interfaces that let Slurm start MPI ranks.

Layer one and layer two failures often look similar in a log, because both stop the job before the first collective. The difference is the message. A memory-pinning failure names a verbs call, while a bootstrap failure names a connect call or a timeout. Read the exact message first, then pick the section that matches it.

1. **Pinned memory limits for RDMA queue pairs and memory regions.** GPUDirect RDMA and libibverbs pin pages in physical memory. A queue pair is the RDMA send and receive channel. A memory region is a block of memory the NIC is allowed to reach. If cgroup or PAM limits leave `ulimit -l` at the Linux default of 64 KB, NCCL cannot create queue pairs or register memory regions. It then either aborts with `ncclSystemError=2` or falls back to TCP sockets. Set soft and hard memlock to unlimited in `/etc/security/limits.conf`, and set `LimitMEMLOCK=infinity` in `slurmd.service`. Confirm that `ulimit -l` prints unlimited inside a job step.
2. **Slurm PMI plugin alignment.** In Slurm clusters, `MpiDefault` in `slurm.conf` must match the MPI and PMIx library inside the container. The same goes for the `srun --mpi=<type>` flag or the `SLURM_MPI_TYPE` variable. Check the available plugins with `srun --mpi=list`, and invoke `srun --mpi=pmix` explicitly. On RPM-based hosts, confirm that `slurm-libpmi` and `pmix-libpmi` do not conflict after an OS upgrade.
3. **Bootstrap interface selection.** Before NVLink or GPUDirect RDMA can be used, ranks open out-of-band TCP sockets to exchange `ncclUniqueId` and ring metadata. An active local bridge such as `docker0`, `virbr0`, `cni0` or `lo` can catch NCCL's attention. If NCCL picks that unreachable subnet during `ncclCommInitRank`, the job hangs indefinitely. Use `NCCL_SOCKET_IFNAME` to restrict interface discovery.
4. **TCP ephemeral port exhaustion.** Large multi-node jobs open hundreds of out-of-band TCP bootstrap sockets at once. If `/proc/sys/net/ipv4/ip_local_port_range` is too narrow, or host firewall rules block it, handshakes stall during bootstrap. Configure a dedicated, firewall-permitted ephemeral range on every compute node.

Each of these four limits is set in a different place, so check all of them. The memory limit lives in the shell and the security configuration. The Slurm limit lives in the service file. The interface and the port range live in the environment and the kernel settings. A fix to one of them does nothing for the others, so verify each one inside a real job step.

```text
Layer 1 memlock warning signature:
NCCL WARN Call to ibv_create_qp failed
NCCL WARN Call to ibv_reg_mr failed

Layer 2 NCCL_SOCKET_IFNAME matching rules (avoiding docker0 172.17.0.1/16, virbr0, cni0, lo) and ephemeral port range:
- NCCL_SOCKET_IFNAME=eth             : Prefix match (eth0, eth1, ...)
- NCCL_SOCKET_IFNAME==eth0 or =ib0   : Exact match (only eth0 or ib0)
- NCCL_SOCKET_IFNAME==eth0,eth1      : Exact match list (only eth0 and eth1)
- NCCL_SOCKET_IFNAME=^docker,lo,virbr: Exclusion prefix (safe across eth0, ens3f0, bond0)
- echo 50000 51000 > /proc/sys/net/ipv4/ip_local_port_range
```

If you see the memlock lines, the cause is a host limit, so fix that first. The interface and port rules handle the bootstrap hang, which looks different in the logs. Fix the host limits before you blame the fabric, because a job with a bad `/dev/shm` never reaches the fabric it is meant to test.

Read the two groups of lines as two separate failures. The memlock lines point to a host limit, and the interface and port lines point to bootstrap. Fixing the wrong group wastes time, so the first question is always which message appears in your log.

### 3. Layer 3 triage: watchdog timeouts, PyTorch Flight Recorder, NCCL RAS (port 28028) and active diagnostics

#### 3.1 Understanding the ProcessGroupNCCL watchdog and heartbeat monitor

Engineers often search for an `NCCL_TIMEOUT` or `NCCL_WATCHDOG_DUMP` variable when a job hangs. Neither variable exists inside NCCL itself. Collective timeouts and watchdog threads belong to the calling framework, specifically `c10d::ProcessGroupNCCL` in PyTorch.

This mistake is easy to make because the name sounds right. Many engineers assume that a library-wide timeout exists, and they spend an afternoon looking for it. The timeout that matters is set in the framework when the process group is created, which is where the watchdog lives. Knowing where the setting lives saves that afternoon. It also helps to check the value the job actually received, not only the value in the launch file. A value set in one place can be overridden in another, and the framework's own log line is the only reliable record of what the watchdog used.

When `dist.init_process_group` sets up the NCCL backend, ProcessGroupNCCL records a CUDA event for every enqueued WorkNCCL collective. A background C++ watchdog thread polls those events continuously. If a collective's completion event does not fire within the configured timeout window, the watchdog raises an exception and aborts the communicator.

Think of the watchdog as a kitchen timer on every order. Each collective is an order sent to the kitchen, and the timer runs until the dish comes back. If a dish never returns, the timer rings and the framework raises an error. The timer does not know why the dish is late, which is why the next steps look at the evidence on each rank.

The settings below control how the watchdog behaves and how it reports a hang.

The table is easier to read if you think of each setting as a different alarm on the same panel. The timeout sets how long a collective may wait. The async handling decides what happens after the alarm rings. The monitoring thread is a backup alarm for the case where the first alarm cannot act. The heartbeat limit sets how long the backup waits before it forces the process to exit.

| Setting or variable | Default or recommended value | Mechanism and purpose |
|---|---|---|
| `timeout` in `dist.init_process_group` | `datetime.timedelta(seconds=600)` (`600,000 ms`, 10 minutes by default; the PyTorch 2.14+ signature shows `timeout=None`) | Maximum elapsed time for an enqueued `WorkNCCL` CUDA event before the watchdog fires |
| `TORCH_NCCL_ASYNC_ERROR_HANDLING` | `0` none, `1` abort the communicator and tear down, `2` abort only, `3` tear down only; default `3` in PyTorch 2.15 (verify for your version) | Controls what the watchdog does after a timeout or error. Set `1` only if you want the communicator aborted as well |
| `TORCH_NCCL_ENABLE_MONITORING=1` | `1` | Starts an independent monitoring thread that watches the watchdog heartbeat and ends the OS process cleanly if `ncclCommAbort` wedges inside the CUDA driver |
| `TORCH_NCCL_HEARTBEAT_TIMEOUT_SEC` | `180` or `300` seconds | Maximum seconds between heartbeats before the monitoring thread dumps traces and forces process exit |

Write both the preferred and the legacy async error variables into your runbooks, as the table recommends.

Writing down both names avoids a common confusion during an incident. An engineer who reads an old runbook may find the older name and set the wrong value. A short note next to each name says which version of the framework uses it, so the right setting is applied on the right cluster. A runbook that dates each change also tells the next reader when a value was last reviewed, which is the first question during an upgrade.

#### 3.2 PyTorch Flight Recorder (`TORCH_FR_BUFFER_SIZE`) ring buffer analysis

When a 1,024-GPU job times out on collective sequence 4821, reading 1,024 separate log files by hand is slow and error-prone. Without structured per-rank state, you cannot tell whether one rank never called the collective, or whether all 1,024 ranks stalled mid-transfer on the network.

Think of a large meeting where one person did not show up. Asking each attendee in turn takes forever, and each answer is a separate note to compare. A shared attendance sheet, filled in automatically, answers the question in seconds. The Flight Recorder is that sheet for collectives.

PyTorch addresses this with the Flight Recorder. It is an always-on, low-overhead, in-memory ring buffer inside ProcessGroupNCCL. It records each collective's lifecycle state, which is scheduled, started or completed. It also keeps the operation type, tensor sizes and timestamps for the last N collectives on every rank. When a timeout occurs, or an operator sends `SIGUSR1`, each rank dumps its ring buffer to disk, so you can compare the dumps across ranks. SIGUSR1 is a user signal that a process can be told to handle, here to dump its trace.

The recorder is cheap enough to leave on in a long run because it keeps only the last few entries in memory. The dump happens only when something goes wrong, so the normal run does not pay for it. The result is a set of files, one per rank, that you can line up side by side.

```bash
# Enable the Flight Recorder ring buffer and automatic dump on timeout (not tested on live hardware)
export TORCH_FR_BUFFER_SIZE=2000                  # Store last 2,000 collective entries per rank (modern name)
export TORCH_NCCL_TRACE_BUFFER_SIZE=2000           # Legacy alias supported across PyTorch 2.x releases
export TORCH_NCCL_DUMP_ON_TIMEOUT=1                # Dump ring buffer to disk when watchdog fires
export TORCH_NCCL_DEBUG_INFO_TEMP_FILE=/tmp/nccl_trace_rank_
```

Comparing the dumped entries across all W ranks gives one of three root-cause signatures. The flow below walks through how to tell them apart.

Work through the three patterns in order. First check whether every rank recorded the target sequence number. If one rank is missing, the problem is upstream of the collective. If every rank recorded it, check whether the operation type and size agree. If they agree, the fault is in the transfer itself, which points to the fabric or the kernel.

```mermaid
flowchart LR
    FR["Flight Recorder dump across W ranks<br/>(TORCH_FR_BUFFER_SIZE=2000)"] --> Q1{"Did all W ranks record<br/>target seq_id k?"}
    Q1 -->|"No: Ranks 0..4,6,7 at seq_id=101,<br/>Rank 5 last seen at seq_id=100"| M1["Missing Rank (Rank 5 Never Entered):<br/>Rank 5 is starved (dataloader/CPU),<br/>throttled, or dead (Xid) upstream"]
    Q1 -->|"Yes: All W ranks have seq_id k"| Q2{"Do op_type & tensor_bytes<br/>match across all W ranks?"}
    Q2 -->|"No: Rank 0=all_reduce,<br/>Rank 1=all_gather"| M2["Collective Desync Bug:<br/>Divergent if/else branch or<br/>shape mismatch in Python code"]
    Q2 -->|"Yes: All W ranks started<br/>same op_type & size"| M3["In-Flight Fabric or Kernel Stall:<br/>Check NVLink Xid 74, IB perfquery,<br/>or RoCE PFC/ACK timeouts"]
```

The table pairs each pattern with what the dump shows and the cause it points to. Patterns 1 and 3 differ only in whether every rank entered the collective, so check the missing-ranks column first.

Each pattern in the table matches a branch of the flowchart above it. Use the flowchart to think through the question, and use the table to fill in the exact values you see in your dump. The two sources together make the classification easy to defend in a review.

When you write the classification into an incident report, quote the exact row of the dump that supports it. A reviewer who can see the sequence identifier, the operation type and the missing rank can check the conclusion in a minute. A conclusion without that quote tends to get argued about for a week.

| Flight Recorder cross-rank pattern | `present_ranks` at target `seq_id` k | `missing_ranks` at target `seq_id` k | `op_type` / `tensor_bytes` parity | Exact root-cause classification |
|---|---|---|---|---|
| **Pattern 1: Missing rank never entered** | `W - 1` ranks (`[0, 1, 2, 3, 4, 6, 7]` in `started` state at `seq_id=101`) | **`[5]`** (last entry on rank `5` is `seq_id=100` `completed`) | Matching (`all_reduce`, `104,857,600 B`) | **Rank `5` never called the collective.** Investigate rank `5` for upstream CPU or dataloader starvation, GPU thermal throttle, or a process or Xid crash. |
| **Pattern 2: Collective desync mismatch** | All ranks (or a subset) at `seq_id=102` | `[]` | **Mismatched** (rank `0` has `all_reduce`, rank `1` has `all_gather` or a different byte count) | **Application code bug.** A divergent conditional (`if rank == 0:`) or a dynamic shape mismatch across ranks. |
| **Pattern 3: In-flight fabric or kernel hang** | All `W` ranks (`[0..W-1]` in `started` state at `seq_id=103`, `0` `completed`) | `[]` | Matching (`all_reduce`, `104,857,600 B`) | **True in-flight hang.** Every rank entered the collective; a link dropped mid-transfer (`Xid 74`, IB `SymbolErrorCounter`, or RoCE `local_ack_timeout_err` or PFC pause storm). |

#### 3.3 NCCL 2.24+ RAS (`ncclras` on port 28028), NCCL 2.31+ active diagnostics, and `NCCL_DEBUG`

If a job hangs in production, and neither `NCCL_DEBUG=INFO` nor the Flight Recorder was enabled before launch, killing the job destroys the live state. Modern NCCL offers built-in live inspection, startup self-tests, subsystem logging and a low-overhead profiler plugin interface. Together, they close that visibility gap.

The lesson is that visibility must be turned on before the failure. A job that starts with the right logging gives you the evidence in the first minute. A job that starts without it leaves you guessing, and the guess usually costs the state you needed. Set the diagnostics as part of the launch template, not as an afterthought.

1. **NCCL 2.24+ reliability, availability and serviceability (RAS) subsystem.** The RAS subsystem runs a background thread inside every NCCL process. That thread forms an out-of-band peer keep-alive mesh. It listens on port 28028 by default, and you can change that with `NCCL_RAS_ADDR`. While a job is hung, you can SSH to any node and run `ncclras -v`, or query port 28028 with netcat. A MISMATCH row reports that communicator ranks have different collective operation counts. It lists the lagging rank IDs, GPU indices, PIDs and hostnames. An INCOMPLETE row identifies dead or unresponsive processes, and it routes queries around them.
2. **NCCL 2.31+ built-in active diagnostics.** Setting `NCCL_RUN_DIAGNOSTICS=1` runs active hardware and fabric self-tests during communicator initialization. The tests run before your user code does. Rank 0 prints the results. OK means the check passed, and INFO flags partial degradation. Because the checks run before model code, any INFO warning points straight at hardware, drivers or system configuration.
3. **Targeted `NCCL_DEBUG` and `NCCL_DEBUG_SUBSYS` tracing.** Keep `NCCL_DEBUG=WARN` in normal production. Switch to `NCCL_DEBUG=INFO` when you are reproducing a hang. Use `NCCL_DEBUG_SUBSYS` tokens to filter the output, so that collective sequence numbers are easy to compare across ranks.
4. **The NCCL profiler plugin API.** Tools such as PyTorch Kineto load this C interface through `NCCL_PROFILER_PLUGIN`. It uses a 32-bit integer event activation mask. It traces group, collective, P2P, proxy and kernel-channel events through five callbacks.

Each of the four tools answers a different question. The RAS daemon tells you which rank is behind or missing. The active diagnostics tell you whether the hardware links passed their startup checks. The debug logs tell you what the library decided and when. The profiler plugin tells you what happened inside each event. Use the tool that matches the question you are asking. If you are unsure which question you have, start with the RAS daemon, because its answer narrows the search for every later tool. A job that hangs with one lagging rank does not need the port counters yet, and a job with every rank in step does not need the operation counts again.

Treat the commands below as a starting point for your own cluster. Each one queries a live part of the stack, so run them on a test job before you rely on them during an incident.

A practical habit is to save the output of each command to a file with the job name and the time in the file name. A later comparison between two snapshots is only possible if both files exist, and the file names keep the order straight during a long incident.

```text
Live RAS query commands on localhost:28028 (not tested on live hardware):
$ ncclras -v
$ echo "verbose status" | nc localhost 28028
- MISMATCH message: "Communicator ranks have different collective operation counts"
- INCOMPLETE message: unresponsive process / node down

NCCL 2.31+ active diagnostic example output (NCCL_RUN_DIAGNOSTICS=1):
NCCL DIAG [OK] ...
NCCL DIAG [INFO] p2p: only 52/56 GPU-to-GPU peer accesses passed verification

Flight Recorder entry schema and NCCL_DEBUG_SUBSYS valid tokens (default: INIT,BOOTSTRAP,ENV):
- Flight Recorder entry fields: {pg_name, seq_id, op_type, tensor_sizes, state, timestamp_scheduled, timestamp_started, duration_ms}
- NCCL_DEBUG_SUBSYS tokens: INIT, COLL, P2P, SHM, NET, GRAPH, TUNING, ENV, ALLOC, CALL, PROXY, NVLS, REG, PROFILE, RAS, ALL

NCCL_DEBUG=INFO collective opCount trace (268,435,456 elements = 1 GiB FP32 / 512 MiB BF16):
[rank0] NCCL INFO AllReduce: opCount 4821, sendbuff 0x7f1200000000, recvbuff 0x7f1200000000, count 268435456, datatype 7, op 0, root 0
[rank1] NCCL INFO AllReduce: opCount 4821, sendbuff 0x7f1200000000, recvbuff 0x7f1200000000, count 268435456, datatype 7, op 0, root 0
[rank2] NCCL INFO AllReduce: opCount 4821, sendbuff 0x7f1200000000, recvbuff 0x7f1200000000, count 268435456, datatype 7, op 0, root 0
[rank3] NCCL INFO AllReduce: opCount 4820, sendbuff 0x7f1200000000, recvbuff 0x7f1200000000, count 268435456, datatype 7, op 0, root 0

NCCL_PROFILER_PLUGIN 32-bit mask hierarchy and 5 callbacks:
- Hierarchy: Group -> Collective / P2P -> ProxyOp / ProxyStep / ProxyCtrl / KernelCh / NetPlugin
- Callbacks: 1. init, 2. startEvent, 3. stopEvent, 4. recordEventState, 5. finalize
```

When a hang is live, query RAS twice, a few seconds apart, and act only on frozen counts.

The two-snapshot habit prevents a common mistake. A count that is still moving is a rank that is slow but alive. A count that is frozen across two reads is a rank that has stopped. Acting on a single snapshot can send you to restart a rank that was about to finish.

### 4. The six multinode pitfalls and the six communicator lifecycle and environment gotchas

#### 4.1 The six multinode communication pitfalls

When you scale distributed training across nodes, six recurring infrastructure pitfalls appear. Each one either stalls the bootstrap handshake or quietly cuts cluster throughput by an order of magnitude while GPUs sit idle.

Picture a construction crew with a few different problems on the same job site. One crew is waiting for materials, another is stuck on a crane, and a third is working the wrong blueprint. Each problem looks different from the outside, and each one slows the whole project. The six pitfalls below are the common ones that appear when a training job grows from one node to many.

1. **Pitfall 1: using a CPU-bound Gloo backend instead of NCCL.** Gloo stages every collective through host DRAM and kernel TCP sockets. Always pass the NCCL backend to `dist.init_process_group`, and confirm it with `torch.distributed.get_backend()`. Set `NCCL_SOCKET_IFNAME=ib0`. In containers, confirm that `/dev/infiniband` is mounted, that `nvidia_peermem` is loaded, and that GID tables match the host.
2. **Pitfall 2: mismatched NCCL versions across PyTorch and system libraries.** Mixing library versions causes trouble. If PyTorch's bundled NCCL runs against a different system `libnccl.so`, you can get `ncclInternalError=3`, protocol fallbacks, or ring setup hangs. Check `torch.cuda.nccl.version()`, and pin identical NCCL and PyTorch versions on every node.
3. **Pitfall 3: TCP ephemeral port exhaustion during bootstrap.** A narrow `/proc/sys/net/ipv4/ip_local_port_range` stalls out-of-band TCP handshakes on large clusters. Pin a wide range that the firewall permits, such as 50000 to 51000.
4. **Pitfall 4: insufficient network bandwidth, misconfigured NICs and the 64-socket limit.** A single 400 Gb/s link saturates easily on Hopper and Blackwell nodes. Production clusters therefore pair several 800 Gb/s NICs in multirail topologies. On RDMA fabrics, tune `NCCL_IB_HCA`, `NCCL_IB_TC` and `NCCL_IB_QPS_PER_CONNECTION`, and leave `NCCL_IB_GID_INDEX` at AUTO. On socket or TCP transports, raise `NCCL_SOCKET_NTHREADS` and `NCCL_NSOCKS_PERTHREAD` gradually. Never exceed the 64-socket per-communicator ceiling.
5. **Pitfall 5: straggler nodes or processes.** Synchronous collectives move at the speed of the slowest rank. A flapping NIC, bad VM placement or thermal throttling therefore slows the entire cluster. Combine `torch.distributed.monitored_barrier`, `TORCH_NCCL_ASYNC_ERROR_HANDLING` (default 3), and pre-collective `torch.cuda.synchronize()` timing to isolate the slow rank.
6. **Pitfall 6: GPU memory fragmentation under UCX and RDMA.** PyTorch's caching allocator keeps freed GPU blocks across iterations. It does not return them to the OS or to the UCX and RDMA registration pool. UCX is an open communication framework that some MPI stacks use. If you allocate and free temporary tensors beside a registered buffer, reserved memory climbs. That growth can exhaust `ibv_reg_mr` pins or cause sudden latency cliffs. Pre-allocate persistent buffers, and avoid dynamic per-step tensor shapes.

Use the six pitfalls as a checklist for every new cluster. Each one has a clear symptom and a clear fix. Most of them appear only at scale, which is why a job that runs well on one node can stall when the team adds more nodes.

Each pitfall leaves a measurable signature. The block below gives the numbers to compare against your own runs.

A measurable signature turns a vague worry into a concrete check. If your throughput matches the slow figure in the block, you have a known pitfall rather than a mystery. If it does not match, the pitfall is probably not the cause, and you can move on to the next one.

```text
Quantitative signatures of the six multinode pitfalls:
- Pitfall 1 (400.0 MB / 100M floats AllReduce on 2-node 800 Gb/s = 100 GB/s IB; verify lsmod | grep nvidia_peermem):
  backend="gloo" : 200.00 ms ->   2.0 GB/s (~100% CPU util)
  backend="nccl" :   4.00 ms -> 100.0 GB/s (50x / 2 orders of magnitude speedup)
- Pitfall 4 (multirail bandwidth and TCP socket ceiling):
  2x 800 Gb/s NICs = 1.6 Tb/s; 4x 800 Gb/s links (2 dual-port NICs) = 3.2 Tb/s
  Socket transport (2 NICs): NCCL_SOCKET_NTHREADS=2 * NCCL_NSOCKS_PERTHREAD=2 = 4 sockets (step 2->4->8; enforce NCCL_SOCKET_NTHREADS * NCCL_NSOCKS_PERTHREAD is at most 64)
  NCCL_IB_GID_INDEX: leave at AUTO on NCCL 2.21+ / 2.32u1+
- Pitfall 6 (UCX / PyTorch caching allocator fragmentation with 0.800 GB = 2e8 floats buffer + ~40 MB = 1e7 floats and ~200 MB = 5e7 floats temporaries; torch.cuda.memory_reserved() vs torch.cuda.memory_allocated()):
  [Iter 00] Reserved: 0.800 GB, Allocated: 0.800 GB
  [Iter 01] Reserved: 1.040 GB, Allocated: 0.000 GB (+240 MB reserved after del small, medium)
  [Iter 02] Reserved: 1.240 GB, Allocated: 0.000 GB (+440 MB reserved)
  [Iter 10] Reserved: 1.240 GB, Allocated: 0.000 GB
```

The 50x gap between Gloo and NCCL in pitfall 1 is the first number to check when throughput looks wrong.

Think of a fast highway and a slow side road between the same two towns. Gloo routes every message through the side road, while NCCL uses the highway. A wrong backend choice is easy to make and hard to see, because the job still arrives, just much later. Checking the backend is one of the cheapest steps in this chapter.

#### 4.2 The six NCCL communicator lifecycle and environment gotchas

Even on a healthy RDMA fabric, the way your application code manages communicators and environment variables can cost you more than 98% of iteration time, or cut bandwidth sharply.

Think of a fast machine that is repeatedly stopped and restarted. Each restart is short, but the machine spends most of its time starting up rather than working. The lifecycle gotchas below describe the most common ways to create that pattern, along with the simple changes that stop it.

The table lists six gotchas, each with the bad configuration, its measured impact and the practice to use instead.

Read the table as a list of habits. Each row describes a habit that feels reasonable when you write it, and each row shows the cost it hides. The last column gives the habit to adopt instead, so you can use the table as a review checklist for any launch script.

| Lifecycle or environment gotcha | Bad configuration or anti-pattern | Measured impact | Production best practice |
|---|---|---|---|
| **Gotcha 1: creating NCCL communicators too often** | Calling `dist.init_process_group` and `dist.destroy_process_group` inside the training loop (`5` iterations on `2` GPUs, `1`-element `AllReduce`) | `init` and `destroy` cost **`48.0 ms`/iter** vs **`0.5 ms`** for the `AllReduce` (**`48.5 ms` total** vs **`0.5 ms`** when initialized once, a **`98.97%` reduction**; `32` communicators on `32` GPUs can take **`2–3 minutes`** vs `2–3 seconds`) | Initialize `init_process_group` **once** before the training loop, and destroy **once** at shutdown |
| **Gotcha 2: creating subgroup communicators per step** | Calling `dist.new_group()` or `ncclCommInitRank` dynamically inside `forward()` or `backward()` for TP or PP subgroups | Worse-than-linear all-to-all handshake overhead, and rank lockstep deadlocks if called conditionally | Create all TP, PP, EP and DP subgroups once at start-up via `dist.new_group()`; in C++, batch multi-communicator init inside `ncclGroupStart()` and `ncclGroupEnd()` |
| **Gotcha 3: leaving debugging overrides enabled in production** | Forgetting `NCCL_P2P_DISABLE=1`, `NCCL_SHM_DISABLE=1`, `NCCL_DEBUG=DEBUG`, or an oversized `NCCL_BUFFSIZE` in launch scripts | `NCCL_P2P_DISABLE=1` forces intra-node NVLink (`hundreds of GB/s`, `few µs`) onto CPU host bounce buffers (`tens of GB/s`, `tens of µs`); an oversized `NCCL_BUFFSIZE` evicts model working sets | Leave `NCCL_P2P_DISABLE=0` and `NCCL_SHM_DISABLE=0`; start `NCCL_BUFFSIZE` at **`4 MiB` (`4,194,304 B`)** and step up only while monitoring VRAM; use `NCCL_DEBUG=WARN` in production |
| **Gotcha 4: narrow CPU affinity mask collapsing NCCL threads** | Pinning a rank process with `taskset` to `1` core without letting NCCL spread its proxy and polling threads across the local NUMA node | All NCCL background proxy and network polling threads collapse onto a single core, starving kernel dispatch and RDMA polling | Bind ranks `0–3` to `NUMA 0` cores and ranks `4–7` to `NUMA 1` cores (`numactl` or `--cpu-bind`), then set **`NCCL_IGNORE_CPU_AFFINITY=1`** so NCCL spreads its threads freely within the local NUMA domain |
| **Gotcha 5: ignoring `NCCL WARN` and `INFO` fallback logs** | Ignoring `"unable to enable P2P, falling back to copy"` or `NCCL INFO NET/Socket: using Ethernet interface eth0` | Silent `10x–50x` throughput drop over cross-root-complex PCIe (`SYS`) or a `10 GbE` management NIC instead of `400G` or `800G` RDMA | Alert on any `falling back to copy` or `NET/Socket` log line; remap GPU pairs onto the same NUMA or NVSwitch domain and pin `NCCL_SOCKET_IFNAME=ib0` |
| **Gotcha 6: relying on implicit version-dependent defaults** | Leaving `TORCH_NCCL_ASYNC_ERROR_HANDLING` implicit, or hard-coding legacy `NCCL_ALGO=CollNet` or `NCCL_IB_GID_INDEX=3` across upgrades | From NCCL 2.14, CollNet algorithms are named `CollnetDirect` and `CollnetChain`; from NCCL 2.24, invalid `NCCL_ALGO` tokens warn and fail, with no implicit fallback to `ring` | Know that `TORCH_NCCL_ASYNC_ERROR_HANDLING` defaults to `3` in PyTorch 2.15 (verify for your version) and pin it only if you want another value; let `NCCL_IB_GID_INDEX` default to `AUTO` (NCCL 2.21 or later, and 2.32u1 or later); re-benchmark on every NCCL upgrade |

Gotcha 3 is easy to miss, because you may not think of debugging settings as harmful in a launch script. Check your scripts for them before every production run.

Debugging flags feel safe because they are only meant for a short time. The risk is that a flag set during one troubleshooting session stays in a shared launch script for months. A quick search of the launch scripts for these four names is a cheap way to find them before a production run.

Framework execution choices also decide how well NCCL communication overlaps with GPU compute. Calling `.item()`, `print(tensor)`, or a manual `torch.cuda.synchronize()` in the middle of a step flushes CUDA streams and destroys DistributedDataParallel overlap.

Think of the GPU and the network as two lanes of a road. A synchronization call in the middle of a step is like a traffic cone placed across both lanes. Traffic in both directions has to stop until the cone is removed, and the overlap that DDP depends on is lost.

The table compares three ways of scheduling the same work.

The three rows show the same idea from three angles. Overlap lets communication run while compute is still busy. The topology row shows the benefit of keeping traffic on fast links. The DDP row shows the benefit of running independent processes instead of one process that serializes the work.

| Optimization technique | Baseline behaviour | Optimized behaviour | Measured improvement |
|---|---|---|---|
| Background CUDA stream overlap vs serial `loss.backward()` plus `dist.all_reduce(p.grad)` | `10.0 ms` compute + `12.0 ms` AllReduce = `22.0 ms` serial | Overlapped on background stream: max(10.0, 12.0) = `12.0 ms` | `45.45%` step-time savings |
| Topology-aware NCCL plus compute-communication overlap | `100.0 ms` step time at `60%` SM busy utilization | `70.0 ms` step time at `90%` SM busy utilization | `30.0%` faster step (about `50%` of communication hidden) |
| Multi-process `DistributedDataParallel` (DDP, `25 MiB` `bucket_cap_mb`) vs single-process `nn.DataParallel` (DP) | `45.00 ms` on a `[512, 1024]` batch split into two `[256, 1024]` shards (Python GIL and GPU 0 bottleneck) | `30.00 ms` with wait-free backpropagation across independent processes | `33.33%` faster step time |

Each row removes a serial wait. Overlap hides communication behind compute. DDP, meanwhile, avoids the Python GIL and the single-GPU bottleneck that slow down `nn.DataParallel`.

A serial wait is any step that must finish before the next one can begin. Removing one serial wait does not make the hardware faster. It lets work that was waiting in line run at the same time as other work. That is why these improvements are often larger than the raw hardware gain would suggest.

When you present one of these changes to a team, show the before and after timelines side by side. A single bar chart hides the reason for the gain, but a timeline shows the idle gap that closed. Teams are much more willing to keep a change they can see working on the timeline.

### 5. Layer 4 cross-layer hardware, Xid, NVLink, straggler and fabric triage

#### 5.1 The three-tier Xid classification and precursor chains (`92` to `45` to `79`)

Suppose a rank stops progressing, or NCCL aborts with `ncclUnhandledCudaError=1` or `ncclRemoteError=6`, a GPU hardware or driver fault is the prime suspect. If you treat every kernel Xid log as a reason to replace hardware, you end up draining healthy nodes for nothing. Teams that ignore Xids entirely leave broken GPUs in the pool.

Picture a rack of servers where one machine suddenly goes quiet. The first question is whether the machine has crashed or has simply lost its link. Kernel log messages answer that question, and the Xid tiers below tell you how serious each message is.

Sweep the kernel logs on every node in the job with `dmesg -T` or `journalctl -k`. Triage each Xid by its numeric code, across three operational tiers. Xid 74 gets its own row, because it is a link-level fault.

Sweep every node in the job, not only the one that printed the error. A fault on a neighbour can cause the error to appear on a healthy node, so the sweep finds the real source. Keep the sweep output in the incident notes, because the timestamps help you line up events across nodes.

A common pattern is a chain of messages on different nodes that all trace back to one event. A switch port flaps, the nodes behind it log link messages a moment later, and the job then reports a timeout much later still. Lining up the clocks on each node makes that chain visible. If the clocks drift, sort the messages by the job's own log order instead, and treat the kernel timestamps as a hint rather than a proof.

```text
Kernel Xid log sweep commands and message format:
$ dmesg -T | grep -B5 -A5 "Xid"
$ journalctl -k --since "-6 hours" | grep "NVRM: Xid"
Format: NVRM: Xid (PCI:<bus>): <code>, pid=<pid>, name=<proc>, <message>
```

The table sorts Xid codes by how urgently they need action.

Think of the tiers as three alarm levels. Tier 1 is a notice to keep watching. Tier 2 is an error the affected program can recover from with a restart. Tier 3 is a fault that means the GPU needs to leave service. The link-level code sits on its own because it points at a cable or board path rather than the GPU itself.

| Xid tier | Xid codes | Driver meaning and subsystem | Operational action for distributed NCCL jobs |
|---|---|---|---|
| **Tier 1: informational and self-healing** | **`45`**, **`63`**, **`92`** | `45`: preemptive context cleanup after previous errors (always inspect the Xid immediately before `45`); `63`: ECC page retirement or row-remapping recording event; `92`: high single-bit (correctable) ECC error rate | GPU keeps running. Do not page at 3 AM for a single event, **but track the 7–30 day rate trend**: rising `Xid 92` or `63` counts are often early precursors to a fatal Tier 3 fault (`Xid 92` at `14:21:52`, then `Xid 45` at `14:21:58`, then `Xid 79` at `14:22:03`). |
| **Tier 2: process or application recoverable** | **`13`**, **`31`**, **`32`**, **`43`**, **`94`** | `13`: graphics or compute engine exception (illegal instruction or address); `31`: GPU MMU memory page fault (out-of-bounds access or DMA target fault); `32`: corrupted pushbuffer stream; `43`: GPU stopped processing; `94`: **contained** uncorrectable ECC error (isolated to one application; do **not** confuse it with a PCIe bus fall-off) | Restart the affected job or process (`Xid 94` requires restarting the affected application and resetting the GPU when convenient). Escalate to a Tier 3 hardware drain **only** if the same GPU repeats the same code across different, unrelated workloads. |
| **Tier 3: unrecoverable GPU-level failure** | **`48`**, **`61`**, **`62`**, **`64`**, **`79`**, **`95`** | `48`: double-bit uncorrectable ECC error (UEC); `61` and `62`: internal microcontroller breakpoint or halt; `64`: ECC page retirement or row-remapping failure (self-healing failed); `79`: **GPU has fallen off the PCIe bus** (`lspci` missing, `RmInitAdapter failed`); `95`: **uncontained** ECC error | **Cordon and drain the node immediately.** Flag any model checkpoints written during a `48` or `95` window as suspect, run `dcgmi diag -r 3`, and route the GPU to hardware RMA or field service. |
| **Link-level NVLink fault** | **`74`** | `74`: `NVLink: fatal error detected on link N` (`NVLink link N disabled due to error`) | Separate from the internal GPU tiers. Run `nvidia-smi topo -m` and `dcgmi nvlink -e -g <gpu>` on both ends of the shared link to isolate the faulty transceiver or baseboard trace. |

Tier 1 codes need trend tracking rather than a page. Tier 3 codes need the node drained right away.

A trend is more useful than a single event. One Tier 1 message is usually harmless, but a rising count over weeks may be the early warning that a GPU is wearing out. Record the counts per GPU, so a slow climb is visible on the dashboard before it becomes a Tier 3 fault.

Another common hardware false alarm appears when a GPU reports 0 MiB of total memory, while its peers on the same A100-SXM4-80GB node report 81,920 MiB. Before you suspect a broken HBM stack, inspect `nvidia-smi -i 0 -q` and `nvidia-smi mig -lgi`. When MIG mode is enabled but no GPU instances exist, CUDA applications see 0 MiB by design. Disable MIG with `sudo nvidia-smi -i 0 -mig 0`, or create the instances you need with `nvidia-smi mig -cgi`.

This false alarm is a good example of why you check the configuration before the hardware. A GPU that reports no memory may simply be in a mode that hides its memory from applications. Checking that mode first saves an unnecessary hardware ticket, and it keeps a healthy card in service.

#### 5.2 Silent NVLink degradation (`Xid 74`), asymmetric error isolation and `PIX` PCIe fallback

When an NVLink lane degrades, the training job often keeps running. The NVIDIA driver disables the failed link with Xid 74. It then quietly reroutes peer traffic over the PCIe switch, the host bridge or a cross-NUMA interconnect. That silent fallback can make AllReduce 2x to 10x slower.

Think of a highway lane closed for repairs. Traffic does not stop. It detours onto a slower road, and the trip takes longer without any warning sign for the driver. The NVLink fallback works the same way, which is why a job can slow down without ever failing.

1. **Step 1: compare actual and expected topology.** Run `nvidia-smi topo -m`. On an A100 baseboard with 12 NVLink3 links, or an H100 baseboard with 18 NVLink4 links, every intra-node GPU pair should show NV12 or NV18. If GPU 2 to GPU 3 shows PIX while all other pairs show NV12, that pair has fallen back to PCIe.
2. **Step 2: rule out MIG mode P2P isolation.** NVLink peer-to-peer access is disabled between separate MIG instances on purpose, as a hardware isolation boundary. Confirm that MIG mode is Disabled with `nvidia-smi -i 2 -q` before you open a hardware ticket.
3. **Step 3: asymmetric per-link error counter isolation.** Query both ends of the degraded link with `dcgmi nvlink -e -g 2` and `dcgmi nvlink -e -g 3`. The GPU that built up CRC, replay and recovery errors before the link went down holds the faulty transceiver. Its peer, with zero errors, is a passive victim. CRC means cyclic redundancy check, a checksum that catches corrupted data. Replay means the link resent a packet. If `sudo nvidia-smi -i 2 --gpu-reset` does not restore NV12, cordon and drain the node, then escalate with the asymmetric counter evidence.

Work through the three steps in order. The first step compares the topology with the expected pattern. The second rules out an intentional isolation setting. The third finds which end of the bad link carries the errors. Each step narrows the search, so the final repair decision rests on evidence rather than a hunch.

It also helps to record the exact port labels before you change anything. A replacement cable or transceiver is a costly part, and a note that says which port carried the errors keeps the repair ticket accurate. When the same pair of GPUs shows up again in a later incident, that note tells you whether the fault has returned in the same place.

The block below sets the expected topology beside the degraded one, along with the counter values from the case study.

```text
Expected intra-node NVLink topology vs degraded PIX fallback:
- A100 SXM4: NV12 (12 NVLink3 links at ~25 GB/s each = 600 GB/s bidirectional)
- H100 SXM5: NV18 (18 NVLink4 links = 900 GB/s bidirectional)
- Degraded pair (GPU 2 <-> GPU 3): PIX (PCIe switch fallback) with Xid 74 on PCI:0000:65:00 in dmesg

Asymmetric dcgmi nvlink -e isolation between GPU 2 and GPU 3 (Link 2):
- GPU 2 (dcgmi nvlink -e -g 2): Link 2 Status: Down | 184,213 CRC errors | 92,104 Replay errors | 12 Recovery errors (Links 0 and 1 = 0 errors) -> Faulty transceiver
- GPU 3 (dcgmi nvlink -e -g 3): Link 2 Status: Down |       0 CRC errors |      0 Replay errors |  0 Recovery errors                         -> Passive victim
```

The counters are the decisive evidence. GPU 2 shows the errors, and GPU 3 shows none, so the repair targets GPU 2's side of the link.

Think of the two GPUs as the two ends of a phone line with static. The end that hears the static is not always the end causing it. The error counters show which side is producing the noise, and that is the side to repair.

#### 5.3 Hunting stragglers (`10.02x` ratio): dataloaders, thermals, power caps, DVFS and when metrics lie

Suppose your collectives run 40% to 60% slower than baseline, or time out with no Xid or NVLink error at all. A single straggler rank is probably holding back the barrier. Because `dist.all_reduce()` synchronizes every rank, measuring total step time after the collective makes every GPU look equally slow. DVFS is dynamic voltage and frequency scaling, where the GPU changes its clock speed to save power or heat.

This situation is common when a job slows down without a clear error. The collectives still complete, but each one takes longer than expected. Because every rank waits for the slowest one, the cause is usually a single straggler rather than a general slowdown across the whole cluster.

1. **Measuring pre-collective arrival time.** Call `torch.cuda.synchronize()` just before the collective, so you measure each rank's true arrival time. In production, alert when the max-to-min arrival ratio stays above 1.2 for more than 5 minutes. Also alert when collective operation counts diverge by more than 2 for 3 minutes.
2. **Case A: starved upstream rank with low SM utilization.** A lagging rank can be alive, with zero Xids, and still run at 2% to 5% SM utilization. Its peers run at 96% to 98%. That pattern means the GPU is waiting on its CPU dataloader or storage volume. Fix the dataset sharding with `DistributedSampler`, and clean up full storage volumes, rather than tuning NCCL.
3. **Case B: thermal throttling, fan failure, power brake or DVFS oscillation.** When a GPU clock drops from 1,980 MHz to 1,833 MHz or 800 MHz, and power falls from 300 W to 250 W, the numbers can mislead you. Clock and power readings alone cannot separate thermal slowdown from power capping. Query the throttle-reason bitmask with `nvidia-smi -i <gpu> -q -d PERFORMANCE`. For thermal slowdowns, check airflow, liquid loops or BMC fan sensors with `ipmitool sdr type Fan`. For power caps, check the PSU and the scripts under `/etc/`. To stop DVFS oscillation, enable persistence mode with `nvidia-smi -pm 1`. Then lock the clocks with `sudo nvidia-smi -lgc 1980`.
4. **Cross-layer diagnosis when metrics lie and profiler Heisenbugs.** Single-layer metrics often mislead. High GPU utilization in `nvidia-smi` can come from spin-wait kernels or slow CPU kernel launches, not from real SM occupancy. CUDA Graphs can fix the launch side. High `nvidia-smi` memory usage often reflects blocks cached by PyTorch. Time each phase with lightweight `time.perf_counter()` calls first. Heavy profilers add 10% to 50% overhead, which can shift collective arrival times and hide or cause a Heisenbug. A Heisenbug is a bug that changes or disappears when you try to observe it.

Each of these habits makes the straggler visible. The pre-collective timer shows each rank's true arrival. The alert thresholds turn a slow drift into a page before the job stalls. The case branches then tell you what to check next, based on what the arrival data shows.

Divide the slowest arrival by the fastest to get the straggler ratio. The calculation below uses the arrival times from the table that follows.

The ratio turns a list of timings into one number that is easy to watch. A ratio near one means the ranks are balanced. A large ratio means one rank is holding the others back.

```text
Ratio = 1250.5 ms / 124.8 ms = 10.02x
```

The table pairs each diagnostic scenario with its telemetry and the action it calls for. Start with the arrival-timing row, because it tells you whether a straggler exists at all. The other rows explain why a straggler exists.

| Diagnostic scenario | Observed telemetry and numbers | Root cause and action |
|---|---|---|
| **Pre-collective arrival timing (GPUs 0 to 3)** | `[125.3, 126.1, 1250.5, 124.8] ms` (`min = 124.8 ms`, `max = 1,250.5 ms` on GPU 2) | `10.02x` straggler ratio (alert threshold above `1.2`, or `20%` imbalance, for `5 min`; `max(nccl_op_count) - min(nccl_op_count) > 2` for `3 min`) |
| **Case A: starved rank 3 (`opCount 4820` vs `4821`)** | `2%` SM util (`61 °C`, `78.3 W`; or `5%` SM and `40 W` vs `96%–98%` and `315–320 W` on peers); `next(iter(train_loader))` = `47.31 s`; `/data` (`storage-pv-3`) `96%` full (`480G / 500G`); `/data/shard-3` `187G` vs `/data/shard-0` `41G` (`4.56x` imbalance) | CPU dataloader stalled on a full storage volume, with uneven sharding (`DistributedSampler`) |
| **Case B: thermal, power or DVFS (`DCGM_FI_DEV_CLOCK_THROTTLE_REASONS`)** | H100 boost `1,980 MHz` down to `1,833 MHz` (`~7.4%` drop at `80 °C–85 °C`, `300 W` down to `245–250 W`); PCIe fan `0 RPM` or `0%` (or SXM `fan.speed = N/A`, Redfish `ThermalSubsystem`); PSU `Power Draw` `198 W` pinned at `Enforced Power Limit` `200 W` vs `Default Power Limit` `300 W`; DVFS `1,980` to `1,200` to `800 MHz` (`P0` to `P2` or `P8` across `5 ms` idle gaps) | Inspect `HW/SW Thermal Slowdown` vs `SW Power Cap` or `HW Power Brake Slowdown`; lock clocks with `nvidia-smi -lgc 1980` (reset with `-rgc`) |
| **The utilization and memory lies** | `100%` `utilization.gpu` with only `50` kernels/sec launched instead of `1,000+` kernels/sec; `nvidia-smi` shows `35 GB / 40 GB` or `80 GB` used while live tensors are `10 GB` | Use `SM_ACTIVE` (`DCGM_FI_PROF_SM_ACTIVE`), CUDA Graphs, and `memory_reserved()` vs `memory_allocated()` |
| **Layer-by-layer `750.00 ms` step breakdown** | `data_load_cpu`: `450.00 ms` (`60.0%`); `allreduce_network`: `150.00 ms` (`20.0%`); `backward_gpu`: `60.00 ms` (`8.0%`); `forward_gpu`: `30.00 ms` (`4.0%`); `data_transfer_pcie`: `10.00 ms` (`1.3%`); `optimizer_gpu`: `10.00 ms` (`1.3%`); `loss_gpu`: `8.00 ms` (`1.1%`) | Synchronize around each phase to expose the `60.0%` CPU data-loading bottleneck |
| **Profiler Heisenbugs (`10%` to `50%` overhead)** | Uninstrumented baseline: `500 samples/sec`; `nvidia-smi` polling loop: `450 samples/sec` (`10.0%` overhead); full `nsys` tracing: `250 samples/sec` (`50.0%` overhead) | Start with `time.perf_counter()` (under `1%` overhead) and verify fixes with profilers off |

Note on the metric names. Newer dcgm-exporter releases (4.9.0) renamed some default metrics and changed some units. For example, `DCGM_FI_DEV_GPU_UTIL` (percent) became `DCGM_FI_DEV_GPU_UTIL_RATIO` (0 to 1), and `DCGM_FI_DEV_FB_USED` (MiB) became `DCGM_FI_DEV_FB_USED_BYTES`. The thresholds in this chapter use the older names. On a 4.9.0 exporter, check the rename mapping in the GPU operations material, and change thresholds together with the unit.

#### 5.4 Layer 4 fabric verification: InfiniBand, RoCEv2 lossless QoS and SHARP

Suppose `ncclras`, the Flight Recorder and `dmesg` confirm that every rank entered the same collective on healthy GPUs, the stall lies inside the inter-node RDMA fabric. At that point, chasing NCCL algorithm knobs only hides the network drop. Check the physical link counters, the RoCEv2 lossless QoS mapping and the SHARP daemon status first.

Once the software and the storage checks are clean, the remaining suspects are the links between nodes. A link fault looks like a healthy set of ranks that all entered the same collective and still cannot finish it. The checks below move from the physical port up to the protocol settings, so you do not tune the algorithm to hide a dropped packet.

1. **InfiniBand fabric sequence.** Confirm port state Active, physical state LinkUp and full link rate with `ibstatus` and `ibstat`. Check subnet manager liveness with `sudo sminfo`. On secure-host MLNX_OFED fabrics, the SMP firewall blocks `sminfo` from compute nodes by design. Read the port counters twice, minutes apart, with `sudo perfquery -x <lid>`, before any reset. That way you catch rising symbol, recovery or link-downed counters. Compare host-memory `ib_write_bw` with GPU-memory `ib_write_bw --use_cuda=<gpu_id>`, and check `ib_write_lat`. The comparison isolates GPUDirect RDMA or PCIe ACS faults. Inspect `rdma statistic` for retry errors, and `mlxlink` for BER (bit error rate). If a job works on 2 nodes but hangs on 8, test individual rails with `NCCL_IB_HCA==mlx5_5:1`, and run `sudo ibdiagnet`.
2. **RoCEv2 lossless QoS verification.** Do not hard-code `NCCL_IB_GID_INDEX=3` on modern NCCL. Leave it at the AUTO default, so that nodes with different GID tables do not break. Check that the host NIC and switch QoS, read through `nv show qos roce` on Cumulus Linux 5.12, match the lossless RoCEv2 contract. Check `ethtool -S <nic>` for PFC pause storms or buffer drops, alongside `rdma statistic`. PFC is priority flow control, which pauses traffic on one priority class.
3. **Verifying SHARP and NVLink SHARP.** InfiniBand SHARP needs `NCCL_COLLNET_ENABLE=1` and a running SHARP Aggregation Manager. Under UFM Enterprise 6.19.1, manage SHARP with `/etc/init.d/ufmd sharp_stop` and `sharp_start`. Use valid algorithm names. Keep fabric SHARP separate from intra-node NVLink SHARP, which `NCCL_NVLS_ENABLE` controls.

Read the three items as a sequence. The first confirms that the physical port is up and running at full rate. The second checks the subnet manager and the counters over time. The third covers the lossless Ethernet settings and the SHARP service. Following the same order on every node makes the results comparable.

The reference block below collects the values and defaults you will compare against.

```text
Layer 4 InfiniBand, RoCEv2 and SHARP reference specifications:
- InfiniBand checks: Active, LinkUp, Rate (400G NDR / 800G XDR); perfquery -x counters SymbolErrorCounter, LinkErrorRecoveryCounter, LinkDownedCounter; ib_write_bw -d mlx5_0 <server> -a vs --use_cuda=<gpu_id>; mlxlink -d <mst_device>
- rdma statistic counters: rnr_nak_retry_err, packet_seq_err, implied_nak_seq_err, local_ack_timeout_err
- NCCL_IB_GID_INDEX: dynamic selection in NCCL 2.21+; defaults to AUTO in NCCL 2.32u1+ (verify via show_gids)
- Cumulus Linux 5.12 lossless RoCEv2 QoS defaults (nv show qos roce, UDP port 4791):
  * PFC: enabled on switch priority 3 (lossless mode)
  * RoCEv2 data traffic: DSCP 26 -> switch priority 3 -> traffic class 3 (ECN enabled on TC 0 and TC 3)
  * Congestion notification packets (CNP): DSCP 48 -> switch priority 6 -> traffic class 6 (strict priority)
- SHARP and CollNet and NVLS version rules:
  * InfiniBand SHARP: NCCL_COLLNET_ENABLE=1 (since NCCL 2.6); UFM 6.19.1 /etc/init.d/ufmd sharp_stop / sharp_start
  * NCCL_ALGO tokens: Collnet valid only in NCCL 2.5-2.13; CollnetDirect and CollnetChain in NCCL 2.14+; strict parser in NCCL 2.24+ rejects unknown tokens without ring fallback
  * NVLink SHARP (NVLS): NCCL_NVLS_ENABLE (since NCCL 2.17, default 2; algorithms NVLS and NVLSTree)
```

### Commands and configurations that matter (6.30)

The block below collects the launch environment and the checks in four groups. Each group matches one layer of the ladder in section 1.

```bash
# ==============================================================================
# 1. Production launch environment: explicit NCCL, watchdog and Flight Recorder
# (not tested on live hardware; run inside your multi-node Slurm or Kubernetes job template)
# ==============================================================================
export NCCL_DEBUG=WARN                                   # Use INFO only when diagnosing; WARN in prod
export NCCL_DEBUG_SUBSYS=INIT,GRAPH,ENV,COLL             # Subsystem filter when NCCL_DEBUG=INFO
export NCCL_SOCKET_IFNAME=^docker,lo,virbr               # Exclude unreachable local bridges
export TORCH_NCCL_ASYNC_ERROR_HANDLING=1                 # Default is 3 (tear down only); 1 also aborts the communicator
export TORCH_NCCL_ENABLE_MONITORING=1                    # Enable heartbeat monitor thread
export TORCH_NCCL_HEARTBEAT_TIMEOUT_SEC=180              # Kill wedged process after 180s heartbeat loss
export TORCH_FR_BUFFER_SIZE=2000                         # Keep 2,000 collectives in Flight Recorder
export TORCH_NCCL_TRACE_BUFFER_SIZE=2000                 # Compatible alias for Flight Recorder size
export TORCH_NCCL_DUMP_ON_TIMEOUT=1                      # Dump Flight Recorder JSON or pickle on timeout
export TORCH_NCCL_DEBUG_INFO_TEMP_FILE=/tmp/nccl_fr_     # Prefix for per-rank Flight Recorder dumps
export NCCL_IGNORE_CPU_AFFINITY=1                        # Spread NCCL proxy threads across local NUMA

# ==============================================================================
# 2. Layer 1 and layer 2 pre-flight verification across all allocated Slurm nodes
# (not tested on live hardware)
# ==============================================================================
srun --jobid=<jobid> --ntasks-per-node=1 bash -c '
  echo "=== $(hostname) ==="
  echo "procs=$(pgrep -fc python3) memlock=$(ulimit -l)"
  df -h /dev/shm | tail -1
  cat /proc/sys/net/ipv4/ip_local_port_range
  lsmod | grep nvidia_peermem || echo "WARN: nvidia_peermem not loaded"
'

# ==============================================================================
# 3. Layer 3 live hang triage: NCCL 2.24+ RAS and NCCL 2.31+ active diagnostics
# (not tested on live hardware)
# ==============================================================================
ncclras -v                                               # Query local RAS daemon on localhost:28028
echo "verbose status" | nc localhost 28028               # Netcat equivalent without the ncclras binary
NCCL_RUN_DIAGNOSTICS=1 /opt/nccl-tests/build/all_reduce_perf -b 8M -e 128M -f 2 -g 8

# ==============================================================================
# 4. Layer 4 silicon (Xid, NVLink, MIG, thermal, power) and fabric sweep
# (not tested on live hardware)
# ==============================================================================
dmesg -T | grep -B3 -A3 -i "xid\|nvlink\|pcie\|dmar" | tail -40
nvidia-smi topo -m
nvidia-smi -i 0 -q -d MIG,ECC,PAGE_RETIREMENT,ROW_REMAPPER,TEMPERATURE,POWER,PERFORMANCE
dcgmi nvlink -e -g 2
dcgmi nvlink -e -g 3
ibstat
sudo perfquery -x <lid>
rdma statistic
ethtool -S <roce_nic> | grep -iE "pfc|pause|drop|ecn|cnp"
```

### How it fails (6.30)

Most NCCL failures in production look like one of the patterns below. Each row pairs the outward symptom with the evidence that confirms it, the real cause and the fix. Match what you see on the job to a row before you change any setting.

Use the table as a lookup. Start with the outward symptom you can see from the job, then check the evidence column to confirm it. Only then read the root cause and the remediation. Changing a setting before you confirm the evidence is the most common way to make a second problem out of the first.

| # | Failure mode | Outward symptom | Diagnostic evidence | Root cause | Exact remediation |
|---|---|---|---|---|---|
| 1 | **Upstream dataloader or storage straggler that looks like an NCCL timeout** | Job crashes after `10 min` with `Watchdog caught collective operation timeout` on `SeqNum=4821` | `NCCL_DEBUG=INFO`, `ncclras` and Flight Recorder show ranks `0–2` at `opCount 4821` and rank `3` stuck at `opCount 4820`; rank `3` has `0` Xids, `2%` SM util (`61 °C`, `78.3 W`), a `47.31 s` batch fetch, `/data` `96%` full (`480G/500G`), and a `187G` vs `41G` shard size (`4.56x`) | Rank `3` never reached `ncclAllReduce` because its CPU dataloader stalled on a nearly full storage volume and uneven dataset sharding | Rebalance shards (`DistributedSampler`), clean `/data/tmp`, and alert when `max(op_count) - min(op_count) > 2` or shard size exceeds `2x` the median; do **not** disable the watchdog timeout |
| 2 | **Container `/dev/shm` `64 MiB` exhaustion (`ncclSystemError=2`)** | Multi-GPU container aborts during communicator init or collective start with `unhandled system error` (`ncclSystemError`, code `2`) | Log prints `NCCL WARN Error 28 : No space left on device` at `include/shm.h`; `df -h /dev/shm` inside the container shows `64M` (`100%` used, against `1,056.0 MiB` needed for `8` ranks x `16` channels x `4 MiB` x `2` communicators, plus control) | Docker and Kubernetes mount `/dev/shm` at `64 MiB` by default, starving NCCL intra-node shared-memory channel allocation | Mount `--shm-size=16g` in Docker, or an in-memory `emptyDir` (`medium: Memory`, `sizeLimit: 16Gi`) at `/dev/shm` in Kubernetes; never leave `NCCL_SHM_DISABLE=1` in production |
| 3 | **Silent NVLink link failure (`Xid 74`) and `PIX` PCIe fallback** | Training throughput drops `2x–10x` mid-run without crashing; AllReduce latency spikes on collectives involving `GPU 2` | `nvidia-smi topo -m` shows `PIX` between `GPU 2` and `GPU 3` where `NV12` was expected (MIG mode disabled); `dcgmi nvlink -e -g 2` shows `184,213` CRC, `92,104` replay and `12` recovery errors on Link `2` (`Down`), while `GPU 3` Link `2` shows `0` errors; `dmesg` logs `Xid 74` | Progressive physical transceiver or bridge degradation on `GPU 2` Link `2` made the driver disable the NVLink lane (`Xid 74`) and silently route `GPU 2` to `GPU 3` traffic over PCIe (`PIX`) | Attempt `sudo nvidia-smi -i 2 --gpu-reset` after draining; if `PIX` persists, cordon the node and escalate to hardware repair of `GPU 2`'s transceiver, using the asymmetric `dcgmi nvlink -e` counters |
| 4 | **GPU hardware fault (`Xid 79`, `48` or `95`) causing a cluster-wide hang** | A `16,384`-GPU or `64`-GPU job freezes; surviving ranks log `ncclRemoteError=6` or a watchdog timeout | `ncclras -v` reports `INCOMPLETE` on `node-042`; `dmesg -T` on `node-042` shows the precursor `Xid 92` (`14:21:52`), then `Xid 45` (`14:21:58`), then `Xid 79` (`14:22:03`, GPU has fallen off the bus); `lspci` omits GPU `0a:00.0` | Physical PCIe link drop (`Xid 79`), or an uncorrectable HBM3 ECC fault (`Xid 48` or `95`, which together account for `148 + 72 = 220` of the `419` interruptions in the Llama 3 405B run) killed one rank while its peers waited at the collective barrier | Enable `TORCH_NCCL_ASYNC_ERROR_HANDLING=1` and `TORCH_NCCL_ENABLE_MONITORING=1` for a fast abort; cordon and drain the Tier 3 Xid node at once, run `dcgmi diag -r 3`, and resume training from the last verified checkpoint |
| 5 | **Application rank desynchronization (divergent conditional collective)** | All ranks hang permanently at the same training step; raising `init_process_group(timeout=...)` to `1800s` only delays the crash | Flight Recorder (`TORCH_FR_BUFFER_SIZE=2000`) and `NCCL_DEBUG=INFO` show `rank 0` waiting inside a second `all_reduce(tensor_b)` (`opCount 4822`), while non-zero ranks moved on or called `broadcast` (`opCount 4821`, a static gap that never closes) | A Python conditional (`if rank == 0:`), or an unused model branch in DDP without `find_unused_parameters=True`, made ranks call different collective sequences | Remove rank-gated collectives so every rank runs the identical collective sequence unconditionally, or enable `find_unused_parameters=True` in DDP when branches are skipped dynamically |
| 6 | **Silent Gloo or `NET/Socket` fallback, and repeated `init_process_group`** | Multi-node training works without errors but reaches `2.0 GB/s` instead of `100.0 GB/s`, or spends `98.97%` of each step in initialization | A `400 MB` AllReduce on `800G` IB takes `200.00 ms` (`2.0 GB/s`, `100%` CPU) vs `4.00 ms` (`100.0 GB/s`); or per-iteration `init_process_group` plus `destroy_process_group` adds `48.0 ms` to a `0.5 ms` AllReduce (`48.5 ms` total) | The process group was initialized with `backend="gloo"` (or the container lacks `/dev/infiniband` or `nvidia_peermem`), or `init_process_group` sits inside the training loop | Enforce `backend="nccl"`, verify `Using network IB` in `NCCL_DEBUG=INFO` and `lsmod \| grep nvidia_peermem`, and call `init_process_group` **once** outside the iteration loop |
| 7 | **Bootstrap hang on an unreachable bridge** | Job hangs at `ncclCommInitRank` before any collective runs; logs show `connect() timed out` | Ranks pick `docker0`, `virbr0` or `cni0` as the bootstrap interface, or the ephemeral port range is too narrow | NCCL selected an unroutable subnet, or ports stalled in the handshake | Set `NCCL_SOCKET_IFNAME=^docker,lo,virbr` (or `=ib0`), widen `ip_local_port_range` to `50000 51000`, and confirm the bootstrap interface in `NCCL_DEBUG=INFO` output |
| 8 | **Wrong GPU per rank (`ncclInvalidUsage=5`)** | Two ranks on one node fail at start-up with `ncclInvalidUsage`, or two ranks train on the same GPU | `local_rank` is not used before the first CUDA call, or `torch.cuda.set_device` is missing | Two processes on the same node were assigned the same device | Set `torch.cuda.set_device(int(os.environ["LOCAL_RANK"]))` before `init_process_group`, and check the device index in each rank's first log line |
| 9 | **Mismatched NCCL libraries (`ncclInternalError=3`)** | Job fails at start-up on some nodes only, with `ncclInternalError` or protocol fallbacks | The bundled PyTorch NCCL and the system `libnccl.so` differ on some nodes | A version mismatch between the framework and the system library | Compare `torch.cuda.nccl.version()` across all nodes, pin the same NCCL and PyTorch versions everywhere, and remove stale system copies |
| 10 | **Hard-coded GID index or legacy algorithm name after an upgrade** | A job that worked before an upgrade now fails on some hosts, with an invalid algorithm or a GID mismatch | `NCCL_IB_GID_INDEX=3` or `NCCL_ALGO=CollNet` is still set in the launch script | The GID table differs across hosts, and NCCL 2.24 and later reject unknown algorithm tokens | Remove the hard-coded GID index so it defaults to AUTO, use `CollnetDirect` or `CollnetChain` for CollNet, and re-benchmark on the new version |

Row 5 looks like a timeout problem, but if you raise the timeout, you only delay the crash. Rows 1 through 4 all point to a rank or a link that you can name, so start with the evidence column before you touch the fix.

Row five is a good example of a symptom that points in the wrong direction. A timeout message looks like a slow network, but the real cause is a logic error in the program. Raising the limit only moves the failure later, so the fix belongs in the code.

### Hands-on lab (6.30)

The lab runs in two places. The deterministic 27-check simulator runs in a local Python 3 environment, so you can practise the reasoning without a cluster. Live verification runs on GPU nodes with 8x H100 or H200 GPUs. These steps were not run on a live cluster, so the output below is the reference for the local checks. The lab code lives in the handbook's code folder, in `code/part12/nccl_debugging_hangs.py` and `code/part12/nccl_debugging_hangs_lab.py`. You will check watchdog timeout parsing, Flight Recorder analysis, `/dev/shm` math, and communicator lifecycle overhead.

#### Step 1: run the self-checking diagnostic lab

Start with the local lab. It checks the logic of this chapter on your own machine, so you can confirm the reasoning before you touch a cluster.

Start with the local lab. Run it on your laptop or a build machine before you open a cluster. If a check fails, read the matching section of the chapter first, then decide whether the chapter or your setup is the source of the difference.

Keep a copy of the lab output from a known good run. When a later run differs, the saved copy tells you whether the change came from your code, your environment or the lab itself. Without that copy, every difference looks like a new bug.

```bash
python3 -B code/part12/nccl_debugging_hangs_lab.py
```

The output should look like this:

```text
=== Chapter 12.18 Lab: NCCL Debugging: Hangs, Timeouts and Errors ===
  [PASS] ncclResult_t error codes 0..6 (ncclSuccess..ncclRemoteError) are completely specified
  [PASS] ncclUnhandledCudaError=1 and ncclRemoteError=6 map to exact log strings
  [INFO] Watchdog straggler parse: seq=4821, op=ALLREDUCE, timeout=600000 ms, lagging=[3] -> upstream_straggler_starvation
  [PASS] Watchdog parser extracts Rank 0, SeqNum 4821, ALLREDUCE, 600000 ms (600.082 s)
  [PASS] Volume 20 Ch 3: Rank 3 at opCount 4820 (2% SM util) vs Ranks 0..2 at 4821 classifies as upstream_straggler_starvation
  [PASS] Dead rank or GPU Tier 3 Xid (e.g. Xid 79 on Rank 2) classifies as dead_rank_or_gpu_xid
  [PASS] Divergent conditional collective across ranks classifies as rank_desync_divergent_collective
  [PASS] All ranks at SeqNum 4821 with RDMA retries classifies as fabric_transport_drop
  [INFO] Flight Recorder analysis: target_seq_id=101, missing_ranks=[5], diagnosis=missing_rank_never_entered
  [PASS] Flight Recorder ring buffer pinpoints missing Rank 5 that never entered AllReduce seq_id 101
  [PASS] Flight Recorder detects op_type mismatch (all_reduce vs all_gather) as collective_desync_mismatch
  [PASS] Flight Recorder detects all ranks started seq_id 103 without completion as in_flight_fabric_or_kernel_stall
  [INFO] /dev/shm check: 8 GPUs x 16 channels x 4 MiB x 2 comms + control = 1056.0 MiB (64 MiB default -> ncclSystemError, errno 28)
  [PASS] Default 64 MiB container /dev/shm exhausts under 8 ranks (requires 1056.0 MiB) -> ncclSystemError (code 2, errno 28)
  [PASS] Mounting 16 GiB (16384 MiB) /dev/shm in Docker/K8s resolves ncclSystemError -> ncclSuccess (code 0)
  [PASS] ASP Ch 4 Table 4-3: moving 48.0 ms init_process_group out of 0.5 ms AllReduce loop cuts step time 48.5 -> 0.5 ms (98.97%)
  [PASS] ASP Ch 4 Multinode Pitfall #1: Gloo 400 MB AllReduce (200.0 ms, 2.0 GB/s) vs NCCL (4.0 ms, 100.0 GB/s) = 50x speedup
  [PASS] ASP Ch 4 Tables 4-1 & 4-2 & DDP: 22.0->12.0 ms (45.45%), 100.0->70.0 ms (30.0%, SM 60%->90%), DP 45.0->DDP 30.0 ms (33.33%, 25 MiB bucket)
  [PASS] ASP Ch 4 Multinode Pitfalls #3, #4, #6: ephemeral ports 50000..51000, 64 socket cap (2x2=4), UCX reserved 0.800->1.040->1.240 GB
  [PASS] ASP Ch 4 Table 4-4: Meta Llama 3 405B 54-day run on 16,384 H100s had 419 interruptions (MTBI = 3.09 h)
  [PASS] ASP Ch 4 Table 4-4 GPU breakdown: Faulty GPU 148 (35.3%), HBM3 72 (17.2%), SRAM 19 (4.5%), GSP 17 (4.1%), SDC 6 (1.4%), Thermal 6 (1.4%) = 268 (64.0%)
  [PASS] ASP Ch 4 Table 4-4 Network/Software/Watchdog breakdown: SW bug 54 (12.9%), Switch/cable 35 (8.4%), Host maint 32 (7.6%), NIC 7 (1.7%), NCCL watchdog 7 (1.7%)
  [PASS] ASP Ch 4 NCCL Profiler Plugin API defines 5 callbacks and 32-bit event activation mask
  [PASS] Volume 20 Ch 2, 4, 5, 7: Xid 3-tier classification (Tier 1: 45,63,92; Tier 2: 13,31,32,43,94; Tier 3: 48,61,62,64,79,95; NVLink: 74)
  [PASS] Volume 20 Ch 4: Asymmetric NVLink fault on GPU 2 Link 2 (184,213 CRC, 92,104 replay, 12 recovery errors -> Xid 74 and PIX fallback)
  [PASS] Volume 20 Ch 3: Starved Rank 3 (opCount 4820 vs 4821, 2% SM, 61C, 78.3W, 47.31s batch fetch, 96% disk, 187G/41G = 4.56x shard imbalance)
  [PASS] Volume 20 Ch 11: Straggler timing [125.3, 126.1, 1250.5, 124.8] ms yields min=124.8 ms, max=1250.5 ms, ratio=10.02x
  [PASS] Volume 20 Ch 12: Cross-layer 750 ms breakdown (data_load 60.0%, allreduce 20.0%, backward 8.0%) and Heisenbug overhead (10.0% smi, 50.0% nsys)
  [PASS] Volume 10 Ch 15: NCCL 2.24+ RAS port 28028 and Cumulus 5.12 RoCE defaults (PFC prio 3, DSCP 26->TC3, CNP DSCP 48->TC6, UDP 4791)
  [PASS] Invalid watchdog log line raises NCCLDebugModelError

Summary: 27 passed, 0 failed
```

#### Step 2: reproduce and triage a rank-starvation hang on a GPU node (not tested on live hardware)

On a multi-GPU node, you will run a synthetic straggler and Flight Recorder test. It uses a 10-second process-group timeout. Rank 1 sleeps before the second `all_reduce`, and you inspect `ncclras` while the job waits. Treat this step as a procedure to follow on live hardware, and watch for the two signatures described above. Rank 0 should show the timeout, and the RAS output should name rank 1 as the one that is behind.

```bash
# Terminal 1: launch a 2-GPU job where rank 1 delays 15 s before seq_id 2 (not tested on live hardware)
TORCH_FR_BUFFER_SIZE=2000 \
TORCH_NCCL_ASYNC_ERROR_HANDLING=1 \
TORCH_NCCL_ENABLE_MONITORING=1 \
NCCL_DEBUG=INFO NCCL_DEBUG_SUBSYS=COLL \
torchrun --standalone --nproc_per_node=2 -m python -c '
import datetime, os, time, torch, torch.distributed as dist
rank = int(os.environ["LOCAL_RANK"])
torch.cuda.set_device(rank)
dist.init_process_group("nccl", timeout=datetime.timedelta(seconds=10))
x = torch.ones(1024, device=rank)
dist.all_reduce(x)  # seq_id 1 succeeds on both ranks
if rank == 1:
    time.sleep(15)  # simulate upstream dataloader stall on rank 1
dist.all_reduce(x)  # rank 0 enters seq_id 2 and times out waiting for rank 1
'

# Terminal 2: while Terminal 1 is waiting inside the 10 s window, query RAS (not tested on live hardware)
ncclras -v
```

### Common first mistakes (6.30)

1. **Debugging the rank that printed the watchdog timeout or `ncclRemoteError`.** The first rank to time out is usually the fastest one, so you should not start there. It reached the barrier earliest, then waited the full timeout. Look at `ncclras -v`, the Flight Recorder ring buffer or the debug logs instead. Find the rank with the lowest collective operation count or the missing sequence ID.
2. **Setting a multi-hour timeout or inventing variables that do not exist.** NCCL has no timeout or watchdog dump variable, because timeouts belong to ProcessGroupNCCL. A 12-hour timeout never fixes a code deadlock or a dead GPU on Xid 79. If you set one, it only burns thousands of idle GPU-hours before the job aborts.
3. **Leaving `NCCL_P2P_DISABLE=1`, `NCCL_SHM_DISABLE=1` or `NCCL_DEBUG=DEBUG` in production scripts.** Disabling P2P or SHM during troubleshooting pushes intra-node NVLink traffic onto host CPU bounce buffers or kernel sockets. Bandwidth falls from hundreds of GB/s to tens of GB/s. Latency rises from a few microseconds to tens of microseconds.
4. **Hard-coding `NCCL_IB_GID_INDEX=3` or the legacy `NCCL_ALGO=CollNet`.** Modern NCCL defaults the RoCEv2 GID index to AUTO, and a hard-coded index 3 breaks nodes whose GID tables differ. CollNet algorithms are named `CollnetDirect` and `CollnetChain` from NCCL 2.14 onward. NCCL 2.24 and later fail when they receive an invalid algorithm token.
5. **Measuring per-GPU iteration time after `dist.all_reduce()`.** AllReduce is a barrier, so post-collective timestamps look nearly identical on every rank, and you learn little from them. Call `torch.cuda.synchronize()` before the collective to measure the real compute and data-loading arrival time.
6. **Confusing Xid 94 or Xid 63 with PCIe bus failures, or MIG mode with hardware defects.** Xid 79 means the GPU fell off the PCIe bus. Xid 31 is a GPU MMU or DMA page fault. Xid 94 and Xid 63 are memory ECC signals. A MIG-enabled GPU with zero instances shows 0 MiB of total memory, and PIX topology between MIG slices is expected. Both are hardware isolation, not a broken GPU.

Each of these six mistakes shows up in a real incident review. Check your own runbooks and launch scripts against the list before the next production run, and remove any habit you find.

Keep this list close when you review a new job template. Most of these mistakes survive because they look reasonable in isolation. A review that asks, for each line, what evidence would prove it wrong is the simplest way to catch them early.

### Exercises (6.30)

Work through these six exercises using the data in the block at the end. Each one uses numbers from this chapter, so you can check your answers against the text.

Work through the exercises in order, because the later ones reuse values from the earlier ones. Keep the input block open beside your answers so each number can be traced back to its source. Write each intermediate result on its own line, because a wrong answer is easier to find when the steps are visible. If your final number differs from the chapter, compare the intermediate lines first to see where the two paths split.

Treat the exercises as a rehearsal for a real incident. Each one asks you to move from raw evidence to a decision, which is the same path an on-call engineer takes at night. Writing the answer in your own words before you check the text is the best way to make the steps stick.

1. Watchdog log parsing and hang classification. Start with the watchdog log line in the input block. Find the reporting rank. Find the sequence number, the operation type and the timeout in milliseconds. Find the elapsed runtime in seconds. Then classify the root cause for each of the four scenarios. For Scenario 1, include the shard imbalance ratio in your answer.
2. Flight Recorder ring buffer audit. Use the 8-rank Flight Recorder dump in the input block. Identify the `present_ranks` at sequence ID 101. Identify the `missing_ranks` at sequence ID 101. State each rank's highest completed sequence ID. Explain why the waiting ranks timed out. Then work out how the diagnosis changes if rank 5 also recorded sequence ID 101 as started. Answer that question twice, first with AllGather and then with a 104,857,600 B AllReduce.
3. Container `/dev/shm` sizing and `ncclResult_t` mapping. Calculate the shared-memory requirement in MiB for the 8-GPU container configuration. Compare it with the 64.0 MiB default. State the resulting `ncclResult_t` integer code, the enum name and the Linux errno. Then map each of the seven `ncclResult_t` codes, from 0 to 6, to its C enum name, its error string and its primary diagnostic command.
4. Communicator lifecycle, Gloo vs NCCL, and UCX fragmentation. Using the timings in the input block, calculate the total iteration time before you move communicator initialization outside the loop. Calculate the total again after the move. Then calculate the percentage reduction. Calculate the achieved bandwidth and speedup factor for Gloo versus NCCL. Calculate the percentage step-time reduction for each of the three optimizations. Finally, explain why reserved memory grows while allocated memory returns to zero.
5. Llama 3 405B interruption breakdown and the profiler plugin API. From the 54-day Llama 3 405B dataset, compute the total interruptions across all 18 rows. Compute the MTBI in hours. Then compute the combined count and percentage of GPU-category interruptions. Compute the same for switch and cable, NIC and watchdog interruptions. Finally, list the five C callbacks and the activation-mask width of the profiler plugin API. Give the port and the query commands for `ncclras`.
6. Cross-layer hardware triage. Sort the 15 Xid codes in the input block into Tiers 1, 2, 3 and link-level faults. Then explain how the asymmetric NVLink counters between GPU 2 and GPU 3 show which transceiver is faulty. Calculate the straggler ratio from the measurements below. Calculate the seven layer time percentages. Last, calculate the two profiler overhead percentages.

```text
Exercise problem parameters and datasets:
- Exercise 1 watchdog log:
  [Rank 0] Watchdog caught collective operation timeout: WorkNCCL(SeqNum=4821, OpType=ALLREDUCE, NumelIn=268435456, NumelOut=268435456, Timeout(ms)=600000) ran for 600082.45 milliseconds
  * Scenario 1: Ranks 0, 1, 2 at opCount 4821 (SM util = 0%); Rank 3 at opCount 4820 (SM util = 2%, 61 °C, 78.3 W, 0 Xids, batch fetch 47.31 s, /data 480G/500G = 96%, /data/shard-3 = 187G vs /data/shard-0 = 41G)
  * Scenario 2: Rank 2 at opCount 4820; dmesg shows Xid 92 -> Xid 45 -> Xid 79
  * Scenario 3: Rank 0 at opCount 4822 (ALLREDUCE) while Ranks 1, 2, 3 at opCount 4821 (BROADCAST)
  * Scenario 4: All 4 ranks at opCount 4821 (ALLREDUCE), healthy GPUs, rdma statistic shows 14 new local_ack_timeout_err events
- Exercise 2 Flight Recorder dump (ranks 0..7, TORCH_FR_BUFFER_SIZE=2000):
  * All 8 ranks (0..7): seq_id=100 (all_reduce, 104,857,600 B) state=completed (4.1 ms)
  * Ranks 0, 1, 2, 3, 4, 6, 7: seq_id=101 (all_reduce, 104,857,600 B) state=started (600,000.0 ms)
  * Part (b) variants at target_seq_id=101: op_type="all_gather" vs op_type="all_reduce" (104,857,600 B)
- Exercise 3 /dev/shm parameters:
  * R_local = 8 GPUs, M = 2 communicators, C = 16 channels, NCCL_BUFFSIZE = 4 MiB (4,194,304 B), control overhead = 2.0 MiB/rank, default container /dev/shm = 64.0 MiB
- Exercise 4 lifecycle, backend, overlap and UCX parameters:
  * Lifecycle: init_process_group + destroy = 48.0 ms/iter, 1-element dist.all_reduce = 0.5 ms
  * Backends (400.0 MB AllReduce on 800 Gb/s IB): backend="gloo" = 200.00 ms vs backend="nccl" = 4.00 ms
  * Step reductions: 22.0 ms -> 12.0 ms (overlap), 100.0 ms -> 70.0 ms (topology + overlap, 60% -> 90% SM busy), 45.0 ms -> 30.0 ms (DP -> DDP)
  * UCX torch.cuda.memory_reserved(): 0.800 GB (Iter 00) -> 1.040 GB (Iter 01) -> 1.240 GB (Iter 02..10) vs memory_allocated() = 0.000 GB
- Exercise 5 Llama 3 405B 54-day (16,384 H100 GPUs) breakdown:
  * GPU category: Faulty GPU 148, HBM3 72, SRAM 19, GSP 17, SDC 6, Thermal 6
  * Network and watchdog subset: Network switch/cable 35, NIC 7, NCCL watchdog timeouts 7
- Exercise 6 hardware and timing parameters:
  * Xid codes: 13, 31, 32, 43, 45, 48, 61, 62, 63, 64, 74, 79, 92, 94, 95
  * NVLink counters (PIX on GPU 2 <-> GPU 3): GPU 2 Link 2 = 184,213 CRC / 92,104 replay / 12 recovery errors; GPU 3 Link 2 = 0 errors
  * Pre-collective arrival times: [125.3, 126.1, 1250.5, 124.8] ms
  * 750.00 ms step breakdown: data_load_cpu=450 ms, allreduce_network=150 ms, backward_gpu=60 ms, forward_gpu=30 ms, data_transfer_pcie=10 ms, optimizer_gpu=10 ms, loss_gpu=8 ms
  * Profiler throughput: 500 samples/sec (no profiler), 450 samples/sec (nvidia-smi loop), 250 samples/sec (nsys)
```

### Interview angles (6.30)

1. "A 1,024-GPU training job crashes every 8–12 hours with a PyTorch ProcessGroupNCCL watchdog timeout. The ML team blames the network. Walk through your exact first 10 minutes."
   Start by making clear that the watchdog belongs to PyTorch's ProcessGroupNCCL, not to NCCL itself. A timeout only means that at least one rank did not finish a synchronous collective in time. Next, read the Flight Recorder dump, or run `ncclras -v` on port 28028 while the job is live. Ask whether one rank lags on operation count or is dead, or whether all 1,024 ranks entered the same collective sequence. Then sweep every node for kernel Xid events, such as Xid 79, Xid 48, Xid 95, or Xid 74. GPU hardware caused 64.0% of interruptions in the Llama 3 405B run, against 8.4% for switches and cables. If the lagging rank is alive with zero Xids and 2% SM utilization, inspect its CPU dataloader and storage volume. Only when all 1,024 ranks entered the collective together should you blame the RDMA fabric, and then check `perfquery -x`, `rdma statistic`, and `ethtool -S`.

   A good answer also says what you would not do. You would not raise the timeout first, and you would not reboot the whole cluster before you know which rank failed. A candidate who names the evidence before the action sounds like someone who has been on call, and that is the impression the interviewer is looking for.
2. "Why is increasing the `init_process_group` timeout to several hours an operational anti-pattern?"
   The collective watchdog is a safety net. It is built to fail fast when a rank dies with Xid 79 or hits a code deadlock. A multi-hour timeout does not let NCCL heal a dead process or a divergent Python branch. It only turns a 10-minute detection delay into hours of silent GPU idling across the cluster. If you raise the timeout, do it only by a bounded, calculated amount, and only when a known topology has a legitimately large checkpoint or collective that exceeds the default window.
3. "How do you distinguish an NVLink hardware fault from MIG isolation or a CPU dataloader bottleneck when AllReduce looks slow?"
   Run `nvidia-smi topo -m` first. If every intra-node pair shows NV12 or NV18, and `dcgmi nvlink -e` reports zero CRC and replay errors, the NVLink hardware is healthy. The slowdown then lies upstream, in the dataloader or the CPU kernel launch path. If the topology matrix shows PIX where NV12 should be, check `nvidia-smi -i <gpu> -q` first, because MIG intentionally disables P2P NVLink between instances. If MIG is disabled, query `dcgmi nvlink -e` on both GPUs that share the link. The GPU with accumulated CRC and replay errors, plus Xid 74 in `dmesg`, holds the faulty transceiver. Its peer, with zero errors, is the passive victim.
4. "Explain why a job works on bare metal but crashes immediately with `ncclSystemError` inside a Kubernetes pod or Docker container."
   Docker and Kubernetes default `/dev/shm` to 64 MiB. On an 8-GPU node with 16 channels, a 4 MiB buffer size and 2 communicators, NCCL needs 1,056.0 MiB of `/dev/shm`. When `posix_fallocate` hits the 64 MiB ceiling, Linux returns ENOSPC, Error 28, and NCCL returns `ncclSystemError`, code 2. Fix it by mounting an in-memory `emptyDir` with a 16Gi limit at `/dev/shm`, or by passing `--shm-size=16g`. Never fix it by disabling shared memory in production.

### Checkpoint questions (6.30)

<details>
<summary>**1. Why does an NCCL collective timeout almost always get logged first by a healthy rank rather than the broken rank?**</summary>

Synchronous collectives such as AllReduce, ReduceScatter, AllGather, and Broadcast act as barriers. When you see that timeout in your logs, the rank that printed it is probably not the broken one. The healthy ranks finish their local work on time, enter the collective first, and start their watchdog timers first. The broken, starved, or dead rank lags behind or never shows up. So the healthy ranks' timers run out first, and they are the ones that raise the timeout exception.
</details>

<details>
<summary>**2. What are the four layers of the MPI, NCCL, and fabric joint debugging ladder, and why must you traverse them in order?**</summary>

1. **Layer 1, launch and OS or container limits:** Check that every rank process started under `pids.max`, that `ulimit -l` is unlimited, and that `/dev/shm` is at least 16 GiB.
2. **Layer 2, rendezvous and bootstrap:** Check Slurm's PMI plugin with `srun --mpi=pmix`, confirm `NCCL_SOCKET_IFNAME=^docker,lo`, and confirm that ephemeral ports 50000 to 51000 are in use.
3. **Layer 3, NCCL init, watchdog, Flight Recorder and RAS:** Confirm that NCCL selected InfiniBand rather than TCP sockets or Gloo. Then check collective sequence parity with `ncclras` and `TORCH_FR_BUFFER_SIZE`.
4. **Layer 4, silicon Xid and RDMA fabric:** Inspect `dmesg` for Xids, then run `nvidia-smi topo -m`, `dcgmi nvlink -e`, `ibstat`, `perfquery -x`, `rdma statistic`, and `nv show qos roce`.

Going in order keeps you from spending hours on switches when a missing process, container bridge, or starved dataloader at layers 1 through 3 is the real cause.
</details>

<details>
<summary>**3. List all seven `ncclResult_t` error codes from 0 to 6, their C enum names, and the exact subsystem each indicates.**</summary>

Here is each code, with its enum name, the string it logs, and the subsystem it points to.

```text
0: ncclSuccess            ("no error")                                         -> Operation succeeded
1: ncclUnhandledCudaError ("unhandled cuda error")                             -> CUDA runtime / GPU driver fault (Xid 13, 31, 43, 48, 79, 94, 95 or OOM)
2: ncclSystemError        ("unhandled system error")                           -> OS / container / Verbs / NVML (/dev/shm Error 28, memlock ibv_reg_mr or ibv_create_qp)
3: ncclInternalError      ("internal error")                                   -> Internal state, P2P mapping, bundled-vs-system libnccl mismatch, invalid NCCL_ALGO (2.24+)
4: ncclInvalidArgument    ("invalid argument")                                 -> Invalid API pointer (NULL), negative count, invalid rank, unsupported dtype or op
5: ncclInvalidUsage       ("invalid usage")                                    -> Duplicate GPU assignment, asymmetric ncclCommRegister, mismatched group calls
6: ncclRemoteError        ("remote process exited or there was a network error") -> Peer rank crashed (OOM, Xid 79 or 48) or RDMA retry or timeout (local_ack_timeout_err)
```
</details>

<details>
<summary>**4. Why does the Docker and Kubernetes default `/dev/shm` size of 64 MiB trigger `ncclSystemError` Error 28, and how much `/dev/shm` does an 8-GPU node require?**</summary>

The default is too small for this workload. An 8-GPU node with 16 channels, a 4 MiB buffer size, 2 MiB of control overhead per rank, and 2 communicators needs 1,056.0 MiB in `/dev/shm/nccl-*`. That is 16.5x the 64.0 MiB default. The result is ENOSPC Error 28 and `ncclSystemError` code 2. Mount `--shm-size=16g` in Docker, or an in-memory `emptyDir` with a 16Gi limit in Kubernetes.
</details>

<details>
<summary>**5. What log message appears when Linux `memlock` (`ulimit -l`) is too low on an InfiniBand or RoCEv2 node, and how do you fix it?**</summary>

NCCL logs `NCCL WARN Call to ibv_create_qp failed` or `Call to ibv_reg_mr failed`, because the RDMA driver cannot pin enough physical pages. Set soft and hard memlock to unlimited in `/etc/security/limits.conf`. Set `LimitMEMLOCK=infinity` in `slurmd.service` and in container specs. Then check `ulimit -l` inside a running job step to confirm the change took effect.
</details>

<details>
<summary>**6. Explain the prefix, exact-match, and exclusion syntax of `NCCL_SOCKET_IFNAME`.**</summary>

Each form selects interfaces in a different way.

```text
NCCL_SOCKET_IFNAME matching rules:
- eth       : Prefix match, selects any interface starting with eth (eth0, eth1)
- =eth0     : Exact match, selects only eth0 (or =eth0,eth1 for both)
- ^docker,lo: Exclusion prefix, ignores any interface starting with docker or lo
```
</details>

<details>
<summary>**7. Does NCCL have an `NCCL_TIMEOUT` or `NCCL_WATCHDOG_DUMP` variable? How do `TORCH_NCCL_ASYNC_ERROR_HANDLING`, `TORCH_NCCL_ENABLE_MONITORING=1`, and `TORCH_NCCL_HEARTBEAT_TIMEOUT_SEC` work?**</summary>

No, NCCL has neither variable. Collective timeouts belong to the framework, which sets them through `dist.init_process_group`. In PyTorch's ProcessGroupNCCL, `TORCH_NCCL_ASYNC_ERROR_HANDLING` decides what the watchdog does when an error occurs. The default `3` tears down the process without aborting the communicator, and `1` aborts the communicator and then tears down. `TORCH_NCCL_ENABLE_MONITORING=1` and `TORCH_NCCL_HEARTBEAT_TIMEOUT_SEC` start a separate heartbeat thread. That thread kills wedged processes if the CUDA driver hangs during an abort.
</details>

<details>
<summary>**8. How does PyTorch's Flight Recorder (`TORCH_FR_BUFFER_SIZE`) distinguish a missing or starved rank from a code-level collective desynchronization and a true fabric stall?**</summary>

Compare the same fields on every rank at the target sequence ID. The pattern then tells you which case you have.

```text
Comparing {seq_id, op_type, tensor_bytes, state} across all W ranks at target seq_id k:
- Missing rank (missing_rank_never_entered)        : W - 1 ranks show seq_id k as started; 1 rank last seen at seq_id k - 1 (completed)
- Code desync (collective_desync_mismatch)         : ranks entered seq_id k with different op_type (all_reduce vs all_gather) or tensor_bytes
- In-flight stall (in_flight_fabric_or_kernel_stall): all W ranks entered seq_id k with matching op_type and tensor_bytes (started), 0 completed
```
</details>

<details>
<summary>**9. How does NCCL 2.24+ RAS (`ncclras`) work on a live hung job, and why should you query port 28028 twice?**</summary>

NCCL 2.24+ runs an internal RAS keep-alive mesh on port 28028. You query it with `ncclras -v` or netcat. A MISMATCH row lists how many ranks have reached each operation count, and it names the lagging ranks. An INCOMPLETE row names dead or unresponsive ranks. Query twice, a few seconds apart. Fast collectives in a running job can briefly outpace a single snapshot, so frozen counts are what confirm a true hang.
</details>

<details>
<summary>**10. What does `NCCL_RUN_DIAGNOSTICS=1` in NCCL 2.31+ do, and what does `NCCL DIAG [INFO] p2p: only 52/56 GPU-to-GPU peer accesses passed verification` tell you?**</summary>

`NCCL_RUN_DIAGNOSTICS=1` runs built-in hardware and P2P or fabric checks during communicator initialization, before any user workload runs. It prints OK or INFO lines from rank 0. The line `NCCL DIAG [INFO] p2p: only 52/56 GPU-to-GPU peer accesses passed verification` shows that 4 intra-node peer paths are degraded. The fault sits at the hardware, driver, or topology level, and you learn it before training begins.
</details>

<details>
<summary>**11. What are the five callbacks and the activation-mask structure of the `NCCL_PROFILER_PLUGIN` API?**</summary>

The plugin uses a 32-bit integer event activation mask. The mask covers Group, Collective, P2P, ProxyOp, ProxyStep, ProxyCtrl, KernelCh, and NetPlugin events. It exposes five callbacks: init, startEvent, stopEvent, recordEventState, and finalize.

```text
NCCL_PROFILER_PLUGIN C interface:
- Activation mask: 32-bit integer event activation mask (Group, Collective, P2P, ProxyOp, ProxyStep, ProxyCtrl, KernelCh, NetPlugin)
- 5 callbacks    : 1. init, 2. startEvent, 3. stopEvent, 4. recordEventState, 5. finalize
```
</details>

<details>
<summary>**12. How many unexpected interruptions occurred during the 54-day Llama 3 405B run on 16,384 H100 GPUs, and what were the top five root-cause categories?**</summary>

The run had 419 unexpected interruptions over 1,296 hours, which gives an MTBI of 3.09 hours. The top five categories were:

```text
Total interruptions over 54 days (1,296 hours): 419 (MTBI = 3.09 hours)
Top 5 categories:
1. Faulty GPU                : 148 (35.3%)
2. GPU HBM3 memory           :  72 (17.2%)
3. Software bug              :  54 (12.9%)
4. Network switch/cable      :  35 ( 8.4%)
5. Unplanned host maintenance:  32 ( 7.6%)
Combined GPU-category faults (148+72+19+17+6+6): 268 (64.0%)
Combined switch/cable (35) + NIC (7) + NCCL watchdog (7): 49 (11.7%)
```
</details>

<details>
<summary>**13. Quantify the cost of calling `init_process_group` and `destroy_process_group` on every training iteration.**</summary>

Calling `init_process_group` and `destroy_process_group` inside the loop costs 48.0 ms per iteration. A 1-element AllReduce costs 0.5 ms, so each step totals 48.5 ms. Initializing the communicator once, outside the loop, removes the 48.0 ms penalty. Iteration time drops from 48.5 ms to 0.5 ms, a 98.97% reduction.
</details>

<details>
<summary>**14. Summarize the six multinode communication pitfalls and their quantitative signatures.**</summary>

There are six pitfalls, and each one leaves a measurable signature.

```text
1. CPU-bound Gloo vs NCCL (400.0 MB AllReduce on 800G IB): Gloo = 200.00 ms (2.0 GB/s) vs NCCL = 4.00 ms (100.0 GB/s), 50x slower.
2. Mismatched NCCL versions: bundled PyTorch NCCL vs system libnccl causes hangs or ncclInternalError=3.
3. TCP ephemeral port exhaustion: narrow ip_local_port_range stalls bootstrap; widen to 50000 51000.
4. Insufficient bandwidth or NIC misconfiguration: enforce NCCL_SOCKET_NTHREADS * NCCL_NSOCKS_PERTHREAD is at most 64 (2 * 2 = 4 for 2 NICs); multirail 2x 800G = 1.6 Tbps, 4x 800G = 3.2 Tbps.
5. Straggler nodes or processes: slowest rank dictates collective pace; detect with monitored_barrier and pre-collective sync timing.
6. UCX/RDMA GPU memory fragmentation: caching allocator keeps freed blocks (0.800 GB -> 1.040 GB -> 1.240 GB reserved vs 0.000 GB allocated).
```
</details>

<details>
<summary>**15. How does the three-tier Xid classification group GPU error codes, and why must Tier 1 codes still be tracked over time?**</summary>

The three tiers group GPU codes like this:

```text
- Tier 1 (informational and self-healing): 45, 63, 92 -> job continues; monitor 7-30 day rate trend.
- Tier 2 (process or application recoverable): 13, 31, 32, 43, 94 -> restart process or job; escalate only if repeating across unrelated apps.
- Tier 3 (unrecoverable GPU failure): 48, 61, 62, 64, 79, 95 -> cordon and drain the GPU immediately.
```

Tier 1 codes still need tracking. A rising single-bit ECC rate on Xid 92, followed by context cleanup on Xid 45, often comes before a catastrophic PCIe bus drop on Xid 79, by seconds or hours.
</details>

<details>
<summary>**16. On a node where `nvidia-smi topo -m` shows `PIX` between GPU 2 and GPU 3 instead of `NV12`, how do you prove whether MIG or hardware is the cause, and which GPU is physically broken?**</summary>

Check `nvidia-smi -i 2 -q` first, because MIG disables P2P NVLink by design. If MIG is disabled, run `dcgmi nvlink -e` on GPU 2 and GPU 3, and check `dmesg` for Xid 74. GPU 2 Link 2 shows 184,213 CRC errors, 92,104 replay errors, and 12 recovery errors. GPU 3 Link 2 shows 0 errors. So GPU 2's transceiver is the physical fault, and GPU 3 is healthy.
</details>

<details>
<summary>**17. Why can `nvidia-smi` clock and power readings not distinguish thermal throttling from power capping by themselves, and what command decides it?**</summary>

A clock drop from 1,980 MHz to 1,833 MHz lowers dynamic power draw, which follows this relation:

```text
P is proportional to C x V^2 x f
```

So falling wattage from 300 W to 250 W shows up with both thermal throttling and power capping. The deciding evidence is the clock throttle-reason bitmask. Read it with `nvidia-smi -i 0 -q -d PERFORMANCE`, and pair it with `nvidia-smi -i 0 --query-gpu=power.limit,power.default_limit --format=csv,noheader`.
</details>

<details>
<summary>**18. When rank 3 lags at `opCount 4820` while ranks 0 through 2 wait at `opCount 4821`, what four checks prove that uneven data sharding, not NCCL, caused the timeout?**</summary>

Four checks separate uneven sharding from an NCCL problem.

```text
1. Host process and kernel check: ps aux | grep python and dmesg | grep -i xid (alive, 0 Xids)
2. GPU telemetry check        : nvidia-smi -i 0 --query-gpu=utilization.gpu,temperature.gpu,power.draw (2% SM util, 61 C, 78.3 W)
3. Dataloader timing check    : next(iter(train_loader)) = 47.31 s on rank 3 vs sub-second on peers
4. Storage and shard check    : df -h /data (480G / 500G = 96% used) and du -sh /data/shard-3 /data/shard-0 (187G vs 41G = 4.56x imbalance)
```
</details>

<details>
<summary>**19. What are the documented Cumulus Linux 5.12 lossless RoCEv2 QoS defaults, and why should you leave `NCCL_IB_GID_INDEX` unset (`AUTO`) on modern NCCL?**</summary>

The Cumulus Linux 5.12 lossless RoCEv2 defaults are listed below.

```text
Cumulus Linux 5.12 lossless RoCEv2 defaults (nv show qos roce, UDP port 4791):
- PFC        : enabled on switch priority 3 (lossless mode)
- RoCEv2 data: DSCP 26 -> switch priority 3 -> traffic class 3 (ECN enabled on TC 0 and 3)
- CNP        : DSCP 48 -> switch priority 6 -> traffic class 6 (strict priority)
```

NCCL 2.21 and later select the RoCEv2 GID dynamically, and 2.32u1 and later default to AUTO. Hard-coding `NCCL_IB_GID_INDEX=3` breaks multi-node jobs whenever GID numbering differs across hosts or containers.
</details>

<details>
<summary>**20. How can `nvidia-smi` report 100% GPU utilization while true throughput is only 20% of baseline, and how do you avoid a profiler Heisenbug when diagnosing it?**</summary>

The GPU utilization metric in `nvidia-smi` only measures the share of time that at least one kernel was resident on the GPU. So it can read 100% during spin-wait kernels, or when the CPU launches tiny kernels slowly, at 50 kernels/sec instead of 1,000+. Start with layer-by-layer timing that is synchronized with `time.perf_counter()`, or with DCGM `SM_ACTIVE` counters. Full `nsys profile` tracing adds 50% overhead, and an `nvidia-smi` polling loop adds 10%. Either one can mask a Heisenbug or create one.
</details>

## 6.31 GPUDirect RDMA and GPUDirect Storage

### Basics before you start

In simple words, GPUDirect is a set of NVIDIA features that let other devices talk to GPU memory without a detour through the CPU's memory. Normally a network card or a disk hands its data to host RAM first, and the GPU copies it again from there. A copy through host RAM costs time and memory bandwidth. GPUDirect removes that copy.

Some terms come up in this part.

- HBM (High Bandwidth Memory). The fast memory on the GPU board. Model weights and gradients live here.
- Host DRAM. The system memory of the server, attached to the CPU. It is the normal RAM.
- Bounce buffer. A temporary copy area in host RAM. Data is copied into it on the way from one device to another.
- PCIe (Peripheral Component Interconnect Express). The bus that links GPUs, NICs and NVMe drives to the CPU.
- PCIe switch. A small chip on the board that links several PCIe devices. Two devices under the same switch can talk without going up to the CPU.
- Root complex. The hub inside the CPU that starts the PCIe tree. Traffic that climbs to it is slower.
- BAR1 (Base Address Register 1). A window that exposes GPU memory on the PCIe bus, so another device can reach it.
- NIC (network interface card). The card that sends and receives network traffic. A ConnectX-7 is an NVIDIA InfiniBand or Ethernet NIC.
- RDMA (remote direct memory access). A way for a NIC to read or write memory on another machine with little CPU work.
- Memory region (MR). A block of memory registered with the NIC so the NIC is allowed to reach it. The registration gives the NIC keys (lkey and rkey) for that block.
- ACS (access control services). A PCIe feature that can block direct device-to-device traffic under a switch. It is useful for virtual machines and harmful for GPU P2P.
- IOMMU (input-output memory management unit). The CPU feature that maps device addresses to memory and can check device access.
- NVMe. A fast storage protocol for solid-state drives. NVMe over Fabrics (NVMe-oF) runs the same protocol across a network.
- cuFile. The CUDA library that lets an application read files straight into GPU memory.

A small example helps. A GPU needs a block of data from a neighbour node. Without GPUDirect, the data goes network card to host RAM, then host RAM to GPU. With GPUDirect RDMA, the network card writes straight into the GPU window. The data crosses fewer stops, and the CPU memory is not touched.

### 1. The host bounce-buffer bottleneck versus GPUDirect zero-copy

Consider a training run on two nodes that runs slower than the spreadsheet predicted. The GPUs look busy on the dashboard, yet each step takes longer than it should. The first question to ask is where the bytes actually travel.

Picture a traditional CPU-centric server. The host operating system treats the GPU and the network or storage controller as separate PCIe endpoints, and they cannot exchange data directly. Every transfer between them has to go through system DRAM. On a multi-rail AI node, that memory becomes a severe bottleneck.

#### 1.1 The five-step traditional network bounce-buffer path

Follow one tensor on its trip, because a single trip shows every stop the bytes make. You do not need a special tool for this. You need a clear picture of where each copy of the data lives at each moment, and the steps below give you exactly that picture.

Consider what happens when GPU A on Node A sends a tensor to GPU B on Node B using standard RDMA, with no GPUDirect RDMA. The payload crosses five stages between the two hosts.

1. The CUDA runtime copies the tensor from GPU A HBM across the PCIe bus. It passes through the CPU root complex and lands in a pinned staging buffer in host RAM A. Pinned memory is memory that the operating system is not allowed to move.
2. The CPU tells NIC A to read that pinned host buffer. NIC A then issues a PCIe DMA read through the CPU root complex. DMA (direct memory access) lets a device move data without the CPU copying each byte.
3. NIC A wraps the payload in InfiniBand or RoCEv2 packets and sends them across the leaf-spine fabric to NIC B.
4. NIC B receives the packets and DMAs the payload across the PCIe bus into a pinned bounce buffer in host RAM B.
5. The CUDA driver on Node B starts a `cudaMemcpyAsync` DMA that moves the data across PCIe from host RAM B into GPU B HBM.

A tensor is just a block of numbers, such as the gradients for one layer, and it can be large. Each of the five stages above has its own queue and its own wait, so the tensor stops at every stage rather than moving in one smooth motion. Notice that the data lands in host memory on each side before it moves on. That detour is exactly what GPUDirect removes.

#### 1.2 The three-step GPUDirect RDMA zero-copy path

Now picture the same tensor on a node where GPUDirect RDMA is switched on. The network card reaches into the GPU's memory window directly, so the trip looks like a short cut across the yard. With GPUDirect RDMA active, the path gets much shorter. Host RAM and the CPU memory controllers drop out of the data path entirely.

1. NIC A issues a PCIe peer-to-peer DMA read straight against GPU A's exposed BAR1 address space, across the local PCIe switch.
2. NIC A sends the RDMA frames at line rate across the fabric to NIC B.
3. NIC B issues a PCIe P2P DMA write straight across Node B's PCIe switch into GPU B's exposed BAR1 aperture.

```mermaid
flowchart LR
    subgraph Staged["Standard RDMA: 5-step host bounce buffer (2 PCIe hops + 2 DRAM ops per node)"]
        direction LR
        GA1["GPU A HBM"] -->|"1. PCIe Copy 1"| RAMA["Host RAM A<br/>(Bounce Buffer)"]
        RAMA -->|"2. PCIe DMA"| NICA1["NIC A"]
        NICA1 -->|"3. IB / RoCEv2"| NICB1["NIC B"]
        NICB1 -->|"4. PCIe DMA"| RAMB["Host RAM B<br/>(Bounce Buffer)"]
        RAMB -->|"5. PCIe Copy 2"| GB1["GPU B HBM"]
    end

    subgraph GDR["GPUDirect RDMA: 3-step zero-copy P2P (1 PCIe switch hop, 0 DRAM ops per node)"]
        direction LR
        GA2["GPU A HBM<br/>(BAR1 Aperture)"] -->|"1. PCIe Switch P2P"| NICA2["NIC A"]
        NICA2 -->|"2. IB / RoCEv2"| NICB2["NIC B"]
        NICB2 -->|"3. PCIe Switch P2P"| GB2["GPU B HBM<br/>(BAR1 Aperture)"]
    end
```

The table sets the two paths side by side, so you can see what each step costs you. Read each row as a question. How many stops does the data make, and how many of those stops are copies through DRAM? As you read it, start with the PCIe traversals and DRAM operations, since they explain the throughput and latency rows below them.

Use this table when a colleague asks what GPUDirect actually changes. It answers in counts of stops and bytes rather than in general claims. Each row is a number you can check on your own node with the tools in the commands section, which makes the table a useful checklist before a design review.

| Path characteristic | Standard RDMA (host bounce buffer) | GPUDirect RDMA (`GDR` zero-copy) |
|---|---|---|
| End-to-end data transfer steps | `5` steps (`GPU A -> RAM A -> NIC A -> NIC B -> RAM B -> GPU B`) | `3` steps (`GPU A -> NIC A -> NIC B -> GPU B`) |
| `PCIe` bus traversals per node | `2` (`20.0 GB` of `PCIe` traffic per `10.0 GB` payload) | `1` (`10.0 GB` of `PCIe` switch traffic per `10.0 GB` payload) |
| Host `DRAM` operations per node | `2` (`1` write and `1` read = `20.0 GB` of `DRAM` traffic per `10.0 GB`) | `0` (`0.0 GB` of host `DRAM` traffic; the CPU is control-plane only) |
| `PCIe` path traversed | Up to the CPU root complex (`PHB`) and the `DRAM` controller | Direct port-to-port inside a shared `PCIe` switch (`PIX` or `PXB`) |
| Typical throughput on a `400 Gbps` (`50.0 GB/s`) link | `~6.25 GB/s` (`~50 Gbps`, root-complex and `DRAM` bottlenecked) | `50.0 GB/s` (`400 Gbps` line rate, `8.0x` speedup over staged) |
| Small-message latency | `~10–18 us` (double `PCIe` plus `DRAM` staging overhead) | `~1.5–2.0 us` (direct `P2P` `BAR1` DMA) |

#### 1.3 Quantitative bandwidth and PCIe generation math

A NIC rated at 400 Gbps can still underperform, and a slot that is too slow is one common reason. Before you trust a network number, check the PCIe slot the NIC sits in. A slot that is too slow caps the NIC, however fast the network is, much like a wide highway that narrows to one lane at a bridge. Here is the arithmetic. A single ConnectX-7 400 Gbps NIC delivers 50.0 GB/s, and it fits inside one PCIe Gen5 x16 slot rated at 63.02 GB/s.

| PCIe generation or node configuration | Per-lane rate and encoding | Unidirectional or aggregate bandwidth | Operational consequence |
|---|---|---|---|
| **PCIe Gen3 x16** | `8.0 GT/s` (`128b/130b`) | `15.75 GB/s` per `x16` slot | Insufficient for 200G or 400G NICs |
| **PCIe Gen4 x16** | `16.0 GT/s` (`128b/130b`) | `31.51 GB/s` (about `31.5 GB/s` one way, `63.0 GB/s` both ways) | Fits a 200 Gbps (`25.0 GB/s`) NIC per `x16` slot |
| **PCIe Gen5 x16** | `32.0 GT/s` (`128b/130b`) | `63.02 GB/s` (about `63 Gbps` per lane raw, or about `64 GB/s` nominal) | Fits a single ConnectX-7 `400 Gbps` (`50.0 GB/s`) NIC per `x16` slot |
| **PCIe Gen6 x16** | `64.0 GT/s` (`PAM4` `242B/256B` FLIT) | `121.0 GB/s` per `x16` slot | Fits an `800 Gbps` (`100.0 GB/s`) ConnectX-8 NIC per `x16` slot |
| **8-GPU DGX or HGX H100 with GPUDirect RDMA** | 8 dedicated ConnectX-7 `400 Gbps` NICs (`Rail 1..8`) on local PCIe switches (`PIX`) | `8 x 50.0 GB/s = 400.0 GB/s` (`3.2 Tbps`) network bandwidth | `0.0 GB/s` of host DRAM traffic |
| **8-GPU DGX or HGX H100 host-staged fallback** | `400.0 GB/s` NIC-to-DRAM writes plus `400.0 GB/s` DRAM-to-GPU reads | Demands `800.0 GB/s` of host DRAM traffic plus `800.0 GB/s` of CPU root-complex PCIe traffic | Saturates the dual-socket CPU memory controllers and throttles each `400 Gbps` rail to about `50 Gbps` (`6.25 GB/s`) |

A worked example makes the table real. Suppose you are sizing one node for a training team, and the question is how much network the GPUs really get. Take the 8-GPU DGX or HGX H100 node as a worked example.

With GPUDirect RDMA, eight ConnectX-7 NICs each deliver 50.0 GB/s. Together that is 400.0 GB/s of network bandwidth, and the host DRAM sees none of it. Without GPUDirect, the same 400.0 GB/s has to be written into DRAM and then read back out. That adds up to 800.0 GB/s of host DRAM traffic, which is why the rails slow down to about 50 Gbps each.

Walk through the arithmetic once more, since it explains the slow rails. The eight NICs can carry 400.0 GB/s together. A host-staged design writes that traffic into DRAM and reads it back out, so the memory system must handle 800.0 GB/s. That load saturates the CPU memory controllers, as the table above showed, which is why each rail falls to about 50 Gbps. For a node like this, confirm that each NIC sits behind the same PCIe switch as its GPU before you count on the full rate.

### 2. GPUDirect RDMA under the hood: BAR1, `nvidia-peermem` and `dma-buf`

Suppose an NCCL job fails with an `ibv_reg_mr` error, or NCCL quietly stops using GPUDirect RDMA. The fault usually sits in one of three layers. For an RDMA NIC to run a one-sided RDMA WRITE or RDMA READ straight against GPU HBM, three hardware and kernel mechanisms have to cooperate. If any one of them is missing or disabled in BIOS, `ibv_reg_mr` fails on device pointers, or NCCL silently turns GPUDirect RDMA off. A one-sided operation is one where only one side runs code, and the other side's CPU does not take part.

Think of the three steps as a relay race. The first runner hands the GPU's memory to the PCIe bus, the second runner pins that memory so it cannot move, and the third runner hands an address list to the RDMA stack. If the first runner drops the baton, the later steps have nothing to work with. Each step is short on its own, but the chain only works when all three are present.

1. The GPU must expose its HBM physical pages in the system's 64-bit PCIe memory-mapped I/O address space, through Base Address Register 1 (BAR1).
2. The GPU driver must pin the virtual CUDA allocation from `cudaMalloc` or `cuMemCreate`. Pinning keeps the physical HBM pages from being migrated or evicted while the RDMA memory region is active.
3. A kernel bridge must translate the GPU virtual address range into PCIe BAR1 physical bus addresses. It then hands that scatter-gather table to the RDMA `ib_core` subsystem. A scatter-gather table is a list of memory pieces that together make up one buffer.

#### 2.1 PCIe BAR1 aperture and Above 4G decoding

A PCIe endpoint is any device that plugs into the bus, such as a GPU, a NIC or an NVMe drive. Each endpoint describes the memory windows it offers in a small configuration header, and the Base Address Registers (BARs) are the entries in that header that point to those windows. When you read a BAR size, you are reading how big a window the device has opened on the bus.

Every PCIe endpoint advertises up to six Base Address Registers in its configuration header. On NVIDIA data center GPUs, BAR0 maps the control registers, and BAR1 maps an aperture of GPU HBM onto the PCIe bus. That aperture is what lets external PCIe masters read and write HBM through memory-mapped I/O transactions.

Suppose a colleague says the GPUs are ready for GPUDirect RDMA because the BIOS screen looks fine. The first thing to check is how much of the GPU memory the PCIe bus can actually see. The BAR1 total answers that in one short block of output.

The size of that aperture depends on the BIOS. In legacy 32-bit BIOS mode, BAR1 is limited to 256 MiB. That window is far too small for multi-gigabyte NCCL communication buffers or GPUDirect Storage tensor shards. Modern data center GPUs use Large BAR1, which you enable with Above 4G Decoding and Resizable BAR in the server BIOS. The setting exposes the entire HBM capacity in the 64-bit PCIe address space. You can inspect the total and used BAR1 memory with `nvidia-smi -q -d MEMORY`:

```text
PCIe BAR register layout and nvidia-smi -q -d MEMORY output:
- BAR0: ~16-32 MiB (GPU control registers)
- BAR1: 256 MiB in legacy 32-bit BIOS mode vs 64 GiB, 128 GiB, or 256 GiB on A100 80 GB, H100 80 GB, H200 141 GB, B200 192 GB (requires Above 4G Decoding / Resizable BAR / Large BAR)
- If BAR1 Total reports 256 MiB, GPUDirect RDMA registrations above about 200 MiB fail with ibv_reg_mr errors or fall back to host bounce buffers.

BAR1 Memory Usage
    Total                             : 131072 MiB
    Used                              : 2048 MiB
    Free                              : 129024 MiB
```

Think of BAR1 as a window in the wall of a warehouse. A small window lets a forklift reach only a few pallets, however many pallets are inside. A large window lets the network card reach the whole stock. The BIOS setting decides how big that window is, and no NCCL variable can enlarge it after the fact.

If the Total line reads 256 MiB, fix the BIOS before you touch any NCCL setting. Registrations above about 200 MiB will fail or fall back to host bounce buffers.

#### 2.2 The legacy OFED path: `nvidia-peermem.ko`

You will meet this path in older runbooks and in clusters built before the upstream option was available. Knowing both paths helps you read the logs of either kind of node, because the names of the modules and the log lines differ.

For a long time, Linux had no upstream subsystem that let a proprietary GPU driver share PCIe peer memory with an InfiniBand or RoCE driver. Mellanox and NVIDIA filled that gap with the Peer Memory Client API inside MLNX_OFED and DOCA-OFED. They shipped it as the `nvidia-peermem.ko` kernel module, which replaced the older standalone `nv_peer_mem` DKMS package. DKMS is a system that rebuilds out-of-tree kernel modules after a kernel upgrade. The module works in five steps.

1. Running `modprobe nvidia-peermem` registers a peer-memory client callback table with `ib_core`. It also hooks into `nvidia.ko` through `nvidia_p2p_get_pages()`.
2. When NCCL calls `ibv_reg_mr` on a CUDA device pointer, `ib_core` sees that the address is not standard host memory. It then invokes the `acquire()` callback.
3. The peer-memory module calls `nvidia_p2p_get_pages()`, which pins the HBM pages in BAR1 at 64 KiB granularity and returns the physical PCIe bus addresses.
4. The InfiniBand drivers program those BAR1 addresses into the NIC memory translation table. They return local and remote keys that address GPU HBM directly.
5. If the application calls `cudaFree` while the memory region is still registered, the GPU driver fires an invalidation callback. That callback tears down the NIC key before the BAR1 pages are recycled.

```text
nvidia-peermem.ko callback table and registration call:
- Callbacks: peer_memory_client (acquire, get_pages, dma_map, dma_unmap, put_pages, release, invalidate_callback)
- Registration call: ibv_reg_mr(pd, gpu_va, size, access_flags) -> 64 KiB BAR1 pages -> mlx5_ib NIC MTT / MKey (lkey, rkey)
```

Think of the invalidate callback as a rule that the GPU driver and the RDMA stack agreed on. If the owner of the memory tries to free it while a network card still holds a key to it, the driver first tells the network stack to drop that key. Without that rule, a card could keep writing into memory that the GPU has already given back.

Notice the callback in step 5. It is what stops the NIC from touching memory the GPU has already freed.

#### 2.3 The upstream kernel path: Linux `dma-buf` (`ibv_reg_dmabuf_mr`)

Now suppose you are building a fresh node image and want to avoid an out-of-tree module that must be rebuilt after every kernel upgrade. The upstream path is the one that fits that goal, provided the rest of the stack meets its requirements. A dma-buf is the Linux kernel's standard object for sharing a buffer between drivers.

Starting with Linux kernel 5.12, rdma-core v34 or later, CUDA 11.7 or later, and the NVIDIA open GPU kernel modules, GPUDirect RDMA has a fully upstream, vendor-neutral path through the Linux dma-buf subsystem. This path needs neither `nvidia-peermem.ko` nor the out-of-tree MLNX_OFED peer-memory hooks. It runs in four steps.

1. The application or NCCL allocates GPU memory with `cudaMalloc` or the CUDA Virtual Memory Management API, then queries `CU_DEVICE_ATTRIBUTE_DMA_BUF_SUPPORTED`.
2. NCCL exports the GPU buffer as a standard Linux file descriptor, using `cuMemGetHandleForAddressRange`.
3. NCCL passes that file descriptor straight to libibverbs through `ibv_reg_dmabuf_mr`.
4. Inside the kernel, `ib_core` attaches to the exported dma-buf object and calls `dma_buf_map_attachment()`, which gives it the PCIe BAR1 scatter-gather list.

```text
Upstream dma-buf API sequence (Linux >= 5.12, rdma-core >= 34, CUDA 11.7+, nvidia.ko -open):
1. cuMemCreate / cuMemAddressReserve / cuMemMap + cuDeviceGetAttribute(&supported, CU_DEVICE_ATTRIBUTE_DMA_BUF_SUPPORTED, dev)
2. cuMemGetHandleForAddressRange(&dmabuf_fd, gpu_va, size, CU_MEM_RANGE_HANDLE_TYPE_DMA_BUF_FD, 0)
3. ibv_reg_dmabuf_mr(pd, offset, length, iova, dmabuf_fd, access_flags) -> dma_buf_map_attachment() -> sg_table
```

Before you read the rows, ask what each path depends on. The rows about the kernel module and the driver answer that for the legacy path, while the rows about the kernel version and rdma-core answer it for the upstream path.

The table compares the two paths. The main difference is that the dma-buf path needs no out-of-tree module, but it works only with the open GPU kernel modules.

Use this comparison when you plan a node image. Each row is a requirement that either exists on your stack or does not, so you can answer the question for each node type without guessing. Read the NCCL log indicator row last, because it is the proof you will look for in the job output.

| Feature or requirement | `nvidia-peermem` (`peer_memory_client`) | Upstream Linux dma-buf (`ibv_reg_dmabuf_mr`) |
|---|---|---|
| Kernel module required | `nvidia-peermem.ko` (`lsmod \| grep nvidia_peermem`) | None beyond `nvidia.ko` (`-open`) and upstream `ib_uverbs` / `mlx5_ib` |
| GPU driver compatibility | Proprietary (`nvidia.ko`) **and** OpenRM (`-open`) | **NVIDIA open GPU kernel modules (`-open`) only** |
| RDMA stack requirement | `MLNX_OFED` or `DOCA-OFED` (`ib_core` with `peer_memory_client`) | Upstream Linux kernel `>= 5.12` plus `rdma-core >= 34` (or `DOCA-OFED`) |
| `libibverbs` registration call | `ibv_reg_mr(pd, gpu_va, size, access)` | `cuMemGetHandleForAddressRange()` plus `ibv_reg_dmabuf_mr(...)` |
| BIOS hardware requirement | `Above 4G Decoding` plus `Large BAR1` | `Above 4G Decoding` plus `Large BAR1` |
| NCCL log indicator (`NCCL_DEBUG=INFO`) | `NET/IB : GPU Direct RDMA Enabled for GPU ...` | `NET/IB : DMA-BUF support enabled` |

Read the table as a checklist for a new image. Each row names something that must be present or absent. The last row is the one you will see in your job logs, so note its exact text now.

If your stack meets the dma-buf requirements, the table shows you can drop the out-of-tree module.

#### 2.4 Why the NCCL log line matters

The log line is your proof. A job can run for hours with GPUDirect RDMA off and show no error. Read the NCCL startup lines with `NCCL_DEBUG=INFO` before you trust any throughput number. The line `NET/IB : GPU Direct RDMA Enabled for GPU` means the fast path is on. The line `GPU Direct RDMA Disabled` means NCCL is staging through host memory, even if the NIC link itself is healthy.

### 3. PCIe topology, rail alignment and `NCCL_NET_GDR_LEVEL`

Picture a node that passes every module check and still runs slowly. The software is usually fine by then, and the cause is more often the wiring than the drivers.

Loading `nvidia-peermem` or dma-buf makes GPUDirect RDMA possible. It does not guarantee that NCCL uses it. The physical layout of the motherboard decides that for each GPU and NIC pair. If a GPU and a NIC sit on opposite sides of a CPU root complex or an inter-socket link, peer-to-peer DMA can stall or deadlock. So NCCL turns GPUDirect RDMA off on that path.

#### 3.1 `nvidia-smi topo -m` distance codes and `NCCL_NET_GDR_LEVEL`

Suppose you are about to launch a job and want to know which GPU and NIC pairs get the fast path. NCCL answers that question on its own when the communicator starts, and you can read the same answer before the job runs.

When `ncclCommInitRank` starts, NCCL reads `/sys/class/pci_bus/`, `/sys/class/infiniband/` and NVML to build an internal topology graph. It then assigns a distance code between every GPU and every RDMA NIC. The table lists those codes, what each one means physically, and what NCCL does with GPUDirect RDMA writes and reads on each path. When you run `nvidia-smi topo -m` on your own node, find the code for each GPU and NIC pair and look it up here.

| NCCL or `nvidia-smi topo -m` code | Numerical distance | Physical path between GPU and NIC | Default GDR write behaviour | Default GDR read behaviour (`NCCL_NET_GDR_READ`) |
|---|---|---|---|---|
| **`LOC`** | `0` | Same physical device (self baseline) | Not applicable | Not applicable |
| **`PIX`** | `1` | Traverses **at most a single PCIe switch** | **Enabled** (optimal zero-copy path) | **Enabled** (direct P2P read over the PCIe switch) |
| **`PXB`** | `2` | Traverses **multiple cascaded PCIe switches** without crossing the CPU host bridge | **Enabled** (default `NCCL_NET_GDR_LEVEL` cutoff is `PXB` / `2` or `PHB` / `3` by platform) | **Enabled** |
| **`PHB`** | `3` | Traverses the **PCIe host bridge (CPU root complex)** within the same NUMA socket | Platform-dependent (disabled when the cutoff is `PXB`; enabled if `NCCL_NET_GDR_LEVEL=PHB` or `3`) | **Disabled by default** (P2P reads across the CPU root complex stall; requires `NCCL_NET_GDR_READ=1`) |
| **`NODE`** | `4` | Traverses the interconnect between multiple PCIe host bridges inside a single NUMA node | **Disabled** unless `NCCL_NET_GDR_LEVEL=NODE` (`4`) | **Disabled** |
| **`SYS`** | `5` | Crosses the **inter-socket NUMA link (Intel UPI or AMD Infinity Fabric xGMI)** | **Disabled** (P2P over UPI or xGMI deadlocks or severely degrades bandwidth; NCCL forces a host bounce buffer) | **Disabled** |

Read the table from the top. The closer a NIC sits to its GPU, the more likely NCCL keeps the zero-copy path. Think of the distance code as a count of how many doors the data must pass through. Each door adds delay, and the far doors also add risk. The rows from PIX to SYS follow that order.

The write and read rules look like fine print, but they decide whether a slow link is slow for a reason you can fix.

NCCL treats GPUDirect RDMA writes and reads differently. A write happens when the NIC pushes incoming network data into GPU BAR1. A read happens when the NIC pulls outgoing data out of GPU BAR1.

The two also differ at the PCIe level. A PCIe posted write is a one-way memory write packet that needs no completion. A PCIe non-posted read is a split round trip. The NIC sends a memory read request, and it must hold completion buffers while it waits for completion packets with data to return.

That difference decides which paths allow reads, and the reason is about waiting. A write can leave and forget about it, while a read has to wait for the reply to come back. Inside a dedicated PCIe switch on a PIX or PXB path, P2P reads run at full 400 Gbps speed. Across a CPU root complex on a PHB path, P2P reads suffer severe credit starvation. So NCCL leaves GDR reads disabled on PHB unless you force `NCCL_NET_GDR_READ=1`.

```text
PCIe transaction layer packet (TLP) behaviour for GPUDirect RDMA:
- GDR write (NIC to GPU BAR1): posted memory write TLP (MWr), one-way, no completion
- GDR read  (NIC from GPU BAR1): non-posted memory read request TLP (MRd) plus completion with data TLP (CplD) round trip
```

#### 3.2 The 8-NIC rail-optimized architecture (DGX and HGX)

Suppose you are racking a new eight-GPU server and need to decide which cable goes to which port. The rail layout answers that question before you touch a cable.

NVIDIA DGX and HGX servers are built so that every GPU has a distance-1 PIX path to its RDMA NIC. That path never crosses a CPU root complex or an inter-socket link. Each server pairs 8 GPUs with 8 dedicated NICs across 4 PCIe switches. Those 8 NICs connect to 8 independent leaf switch planes, designated Rail 1 through Rail 8.

Think of the rail design as a set of separate lanes on a highway. Each lane has its own car, its own on-ramp, and its own exit. Traffic in one lane never has to merge with another lane, which keeps every pair on the short route.

Read the diagram one NUMA socket at a time. Each GPU and its NIC share a PCIe switch, so every pair stays on the PIX path. The line between the two sockets marks the CPU's inter-socket link, which the pairs never cross.

```text
NUMA 0 (CPU socket 0):
  [ GPU 0 ] <--PIX--> [ PCIe switch 0 ] <--PIX--> [ mlx5_0 (NIC 0) ] ===> Leaf switch 0 (Rail 1)
  [ GPU 1 ] <--PIX--> [ PCIe switch 0 ] <--PIX--> [ mlx5_1 (NIC 1) ] ===> Leaf switch 1 (Rail 2)
  [ GPU 2 ] <--PIX--> [ PCIe switch 1 ] <--PIX--> [ mlx5_2 (NIC 2) ] ===> Leaf switch 2 (Rail 3)
  [ GPU 3 ] <--PIX--> [ PCIe switch 1 ] <--PIX--> [ mlx5_3 (NIC 3) ] ===> Leaf switch 3 (Rail 4)
--------------------------- NUMA boundary (CPU UPI / xGMI interconnect) ---------------------------
NUMA 1 (CPU socket 1):
  [ GPU 4 ] <--PIX--> [ PCIe switch 2 ] <--PIX--> [ mlx5_4 (NIC 4) ] ===> Leaf switch 4 (Rail 5)
  [ GPU 5 ] <--PIX--> [ PCIe switch 2 ] <--PIX--> [ mlx5_5 (NIC 5) ] ===> Leaf switch 5 (Rail 6)
  [ GPU 6 ] <--PIX--> [ PCIe switch 3 ] <--PIX--> [ mlx5_6 (NIC 6) ] ===> Leaf switch 6 (Rail 7)
  [ GPU 7 ] <--PIX--> [ PCIe switch 3 ] <--PIX--> [ mlx5_7 (NIC 7) ] ===> Leaf switch 7 (Rail 8)

Intra-node interconnect and InfiniBand GPUDirect Async (IBGDA) specs:
- Intra-node GPU-to-GPU: NVLink / NVSwitch at 900 GB/s per GPU on H100; 1.8 TB/s per GPU across 18 NVLink 5 links on B200 / GB200 NVL72 (130 TB/s rack); 900 GB/s NVLink-C2C between Grace CPU and Hopper or Blackwell GPU
- IBGDA (InfiniBand GPUDirect Async) in NCCL and NIXL: GPU SMs ring NIC doorbells directly over PCIe without waking a host CPU proxy thread
```

A rail is only as good as its weakest pairing. If a single GPU lands on the wrong switch, its traffic has to cross the CPU, and that one pair can slow a whole synchronized step, because every other GPU waits for it.

Keep each GPU on the same switch as its NIC when you cable or schedule a node. The rail design only works while every pair stays together.

### 4. The PCIe ACS trap and IOMMU passthrough

Imagine a GPU and a ConnectX-7 NIC plugged into slots behind the same PCIe switch. The hardware looks right, yet throughput is poor. One BIOS security feature can quietly send every P2P packet up to the CPU root complex, and that detour wrecks GPUDirect RDMA throughput. The culprit is PCIe Access Control Services (ACS).

#### 4.1 How PCIe ACS breaks peer-to-peer switching

Why would a security feature touch GPU traffic at all? The answer starts with virtual machines. A feature built to keep one tenant out of another tenant's memory can also get in the way of two devices that are meant to talk directly.

PCIe Access Control Services was designed for multi-tenant hypervisors. It stops a PCIe device inside one virtual machine from DMA-reading the BAR memory of a device in a sibling VM. The access is blocked unless the CPU's IOMMU, such as Intel VT-d or AMD-Vi, validates it first.

When ACS redirection or source validation bits are enabled on a PCIe switch downstream port, direct peer-to-peer switching breaks down in three steps. Picture a letter that should go straight from one desk to the desk next to it, while the rule says every letter must first go to the head office. The letter still arrives, only later and by a longer route.

1. NIC 0 issues a PCIe P2P DMA write that targets GPU 0's BAR1 address on the same PCIe switch.
2. Instead of switching the packet straight to the GPU port inside the switch chip, the switch intercepts the TLP. It forces the packet upstream, over the PCIe root port, to the CPU root complex and IOMMU.
3. The CPU root complex sends the translated packet back down through the same root port, into the PCIe switch, and finally to GPU 0.

A hairpin is a turn that sends you back the way you came. Here the packet goes up to the CPU and then comes back down to the same switch, which is why it crosses the same root port twice.

This hairpin sends 400 Gbps of traffic across the PCIe root port twice. That cuts effective P2P bandwidth by 50% to 80%. Worse, and this is the part that surprises most engineers, when NCCL inspects the PCIe bridge ACS bits during topology discovery, it downgrades the GPU-to-NIC path from PIX to PHB or SYS. That downgrade turns GPUDirect RDMA off completely and forces a fallback to host DRAM bounce buffers.

#### 4.2 Auditing and disabling ACS (`lspci -vvv` and `setpci`)

Suppose the topology output shows PHB where you expected PIX. Before you change anything, confirm the ACS bits on each bridge between the GPU and the NIC.

To check whether ACS blocks P2P on your PCIe switch ports, inspect `ACSCtl` in the output of `lspci -vvv`. The commands below are not tested on live hardware.

```bash
# Audit PCIe Access Control Services (ACS) control bits across all PCIe bridges (not tested on live hardware)
sudo lspci -vvv | grep -E "^[0-9a-f]{2}:|ACSCap|ACSCtl"
```

Read the flags as a set of warning lights on a dashboard. A plus sign means the feature is on, and a minus sign means it is off. The goal is to see only minus signs on the path between your GPU and your NIC, because any plus sign on that path can send the traffic back up to the CPU.

Look at the redirection and validation flags on every downstream port between your GPUs and your NICs or NVMe drives. If any of those ports reports a plus sign on a redirection or validation flag, ACS is actively redirecting P2P traffic upstream. The example below shows a bridge with those flags set.

```text
16:00.0 PCI bridge: Broadcom / LSI PEX890xx PCIe Gen5 Switch
    ACSCap: SrcValid+ TransBlk+ ReqRedir+ CmpltRedir+ UpstreamFwd+ EgressCtrl- DirectTrans-
    ACSCtl: SrcValid+ TransBlk- ReqRedir+ CmpltRedir+ UpstreamFwd+ EgressCtrl- DirectTrans-
    (Blocking flags: ReqRedir+, CmpltRedir+, SrcValid+, TransBlk+, UpFwd+ / UpstreamFwd+)
```

The fix you choose depends on how long the node will stay in service. A runtime change is useful for testing a theory, but it does not survive a reboot. A BIOS and GRUB change is the one you keep.

The permanent fix happens in two places. First, disable ACS in the server BIOS. Second, set `iommu=pt` through `intel_iommu=on iommu=pt` or `amd_iommu=on iommu=pt` in `/etc/default/grub`. Passthrough mode lets host bare-metal DMA skip dynamic IOMMU translation, and it still supports SR-IOV Virtual Functions. For an immediate fix that needs no reboot before NCCL starts, clear the 16-bit ACS control register at offset `+0x6` of `ECAP_ACS` on each PCIe bridge. This is also not tested on live hardware.

```bash
# Disable ACS P2P redirection at runtime on all PCIe bridge ports (class 0x060400) (not tested on live hardware)
for BDF in $(lspci -d "*:*:0604" | awk '{print $1}'); do
    sudo setpci -v -s "${BDF}" ECAP_ACS+0x6.w=0000 2>/dev/null || true
done
```

A short example helps here. Imagine a bridge that reports a plus sign on a redirect flag. Every packet that crosses it takes the long route up to the CPU and back, even though both devices sit on the same switch. The fix is to clear that bit, and the next topology run shows the path as PIX again.

After you clear `ECAP_ACS+0x6.w=0000`, `ACSCtl` shows minus signs across all redirection bits. The `nvidia-smi topo -m` output shows PIX across every rail again. The `setpci` change is a runtime fix, so for any node you plan to keep, make the BIOS change too.

### 5. GPUDirect Storage, NVMe-oF and the cuFile pipeline

Picture a dataloader where the GPUs spend most of each minute waiting for the next batch. The GPUs are not slow. The batch is still on its way through the host.

GPUDirect RDMA moves data between GPUs across the training fabric. An AI cluster also has to move data to and from storage. It ingests petabytes of training samples and writes multi-terabyte checkpoints. When those reads and writes go through the host CPU page cache, dataloader workers saturate the host cores while the GPUs sit idle, waiting for batches.

Think of the four tiers as a ladder, with the fastest and smallest storage at the top and the slowest and largest at the bottom. A job climbs down the ladder when the data it needs does not fit higher up.

The table lists the four tiers a training job can draw on, from GPU HBM down to the object store. Tier 2 is where the 200 GB/s arrays from the first section live, so keep it in mind as you read.

| Storage tier | Capacity and hardware profile | Bandwidth, latency and role |
|---|---|---|
| **Tier 0: GPU HBM** | `40 GB` or `80 GB` (A100), `80 GB` (H100), `141 GB` (H200), `192 GB` (B200) or `288 GB` (B300) | `1.5–8.0 TB/s`; active tensor working set |
| **Tier 1: Local host NVMe cache** | `8 x 3.84 TB` local PCIe Gen5 NVMe SSDs in RAID 0 inside a DGX H100 node | `~100 ns` local PCIe access latency; staging hot shards through `hostPath`, AIStore or Alluxio |
| **Tier 2: Parallel file system and NVMe-oF** | WEKA, Lustre (DDN EXAScaler or AWS FSx for Lustre), IBM Storage Scale (GPFS), VAST Data, BeeGFS, or DeepSeek Fire-Flyer File System (`3FS`) | `100 Gbps` to `400 Gbps` RoCEv2 or InfiniBand (`~300 ns` IB switch latency, `~700–900 ns` (about `800 ns`) Ethernet switch latency, often `1:3` leaf-to-spine oversubscribed or dual-fabric `Fab A` and `Fab B` redundant) |
| **Tier 3: Object store and data lake** | S3-compatible storage (AWS S3, MinIO, Ceph, FlashBlade) over HTTPS and TLS | Raw data lakes and long-term checkpoint archives |

#### 5.1 NVMe-oF state machines (NVMe/TCP and NVMe/RDMA)

Suppose the storage team says the array sits on the same network as your GPUs, and you need to know whether that link can drop packets. The transport you pick decides the answer.

When Tier 1 or Tier 2 storage sits across a fabric, NVMe over Fabrics wraps native 64-byte NVMe submission queue entries and 16-byte completion queue entries inside fabric capsules. A capsule is the envelope that carries one command across the network. If you do not understand how NVMe-oF maps memory descriptors and transport ports, you cannot tell a lossy TCP replication link from a lossless RoCEv2 storage fabric.

1. Every NVMe command specifies a logical volume namespace ID and buffer descriptors. Native PCIe NVMe often uses 64-bit physical region page pointers, whereas NVMe-oF uses scatter-gather lists to describe discontinuous initiator memory regions.
2. NVMe/TCP runs over standard lossy IP and Ethernet fabrics, using MTU 9000 jumbo frames, and it needs neither PFC nor DCQCN. That makes it a good fit for long-haul inter-site replication. Each NVMe submission and completion queue pair maps one-to-one onto a TCP connection, and a host CPU core handles that connection.
3. NVMe/RDMA runs over a lossless RoCEv2 or native InfiniBand fabric. Discovery happens over TCP port 8009. Queue pair negotiation uses RDMA CM over UDP port 4420, and capsule and target-initiated RDMA transfers use RoCEv2 UDP port 4791. This hardware-offloaded path achieves roughly 66% lower write latency than NVMe/TCP.

Put plainly, the TCP choice trades speed for simplicity, because it runs on ordinary Ethernet and needs no special switch settings. The RDMA choice trades simplicity for speed, because the fabric must be lossless and the card does more of the work. Neither choice is wrong. The question is which trade-off your storage network can support.

```text
NVMe-oF capsule, NVMe/TCP, and NVMe/RDMA protocol specifications:
- NVMe commands and capsules: 64-byte SQE (opcode 0x02 read, 0x01 write), 16-byte CQE; CapsuleCmd (0x01), CapsuleResp, H2CData (0x03), C2HData (0x04); NSID, PRP1 and PRP2 (64-bit pointers) versus SGL
- NVMe/TCP (MTU 9000, 40 km+ replication):
  * TCP 3-way handshake (SYN, SYN-ACK, ACK) on port 8009, then IC Req PDU and IC Resp PDU, then NVMe TCP Connect Request and Response, then CapsuleCmd, then C2HData PDU #1 to #4, then CapsuleResp (common header CH, PDU-specific header PSH, header digest HDGST, PAD, PDU data, data digest DDGST; terminated by H2CTermReq or C2HTermReq)
- NVMe/RDMA (over RoCEv2 or InfiniBand, about 66% lower write latency, 1:1 I/O SQ and CQ to RDMA QP):
  * InfiniBand framing: 16 virtual lanes (VLs), 64-byte CBFC credits in the link layer header (LLH), 16-bit LID (up to 48,000 nodes) in the local routing header (LRH), optional GRH, BTH, RETH, ICRC and VCRC
  * Discovery: Get Log Page over TCP port 8009 (RDMA_PRTYPE = 04 for RoCEv2, 02 for InfiniBand, 05 for iWARP)
  * Connection and data: RDMA CM request, reply and ready-to-use over UDP port 4420; target-initiated RDMA_READ and RDMA_WRITE over RoCEv2 UDP port 4791
```

You do not need to memorize every field in the block. Think of it as a reference card that the storage engineer keeps on the desk, and look up the ports when you need them. The port numbers and the 66% latency figure are the parts to keep.

#### 5.2 Why legacy POSIX I/O starves GPUs

A DataLoader is the part of a training script that hands batches to the GPU, and it runs on the host CPU. When it reads through the normal file path, every batch takes the long route described above, and the CPU does the copying work. That is why a loader problem often looks like a CPU problem at first.

Picture a Python DataLoader that calls `open()` and then `read()` or `pread()`. Linux sends each request through the virtual file system. Even when the storage behind it is a 200 GB/s WEKA or Lustre cluster, the POSIX path makes the storage NIC or NVMe drive DMA every block into the Linux page cache in host DRAM. The CPU then copies those bytes into a user-space buffer, pins it, and issues `cudaMemcpyAsync` across the PCIe bus into GPU HBM. GPUDirect Storage removes both the host page cache and the CPU bounce buffer.

```mermaid
flowchart LR
    subgraph POSIX["Legacy POSIX storage path (CPU page cache bounce buffer)"]
        direction LR
        NV1["NVMe / NVMe-oF<br/>storage target"] -->|"1. PCIe DMA"| PCACHE["Linux page cache<br/>(host system RAM)"]
        PCACHE -->|"2. CPU copy"| URAM["User-space buffer<br/>(host system RAM)"]
        URAM -->|"3. cudaMemcpy H2D"| GPU1["GPU HBM<br/>(VRAM)"]
    end

    subgraph GDS["GPUDirect Storage (GDS): cuFile + nvidia-fs direct P2P DMA"]
        direction LR
        NV2["NVMe / NVMe-oF<br/>storage target"] -->|"Direct PCIe P2P DMA<br/>(zero host copy)"| GPU2["GPU HBM<br/>(BAR1 registered)"]
        CPU2["Host CPU<br/>(cuFileRead control)"] -.->|"Setup only"| NV2
    end
```

Think of the page cache as a second warehouse that Linux keeps for files. It helps when the same file is read again, but a one-time streaming read pays for the warehouse without gaining anything.

The table compares the two paths attribute by attribute. The rows that matter most are the host DRAM copies and the measured throughput and latency.

Use the rows that count copies and throughput first. A storage path that makes two host copies per read will rarely match a benchmark on the vendor's slide, however well the array is tuned. The last row shows that the gain depends on the platform, so measure your own system before you promise a number.

| Storage data path attribute | Legacy POSIX (`open` and `read` plus `cudaMemcpy`) | GPUDirect Storage (`cuFile` plus `nvidia-fs.ko`) |
|---|---|---|
| Kernel and user-space libraries | Linux VFS, page cache and `libc` | `libcufile.so`, `libcufile_rdma.so` and `nvidia-fs.ko` |
| File descriptor flags | Default buffered (`O_RDONLY` or `O_RDWR`) | **`O_DIRECT` mandatory** for true zero-copy DMA bypass |
| Host DRAM copies per read or write | `2` (`Storage -> page cache -> user or pinned RAM -> GPU`) | `0` (`storage or NIC <-> GPU BAR1` directly across the PCIe switch) |
| Measured `gdsio` throughput (`4` workers, `1 MiB` I/O) | **`8.0 GB/s`** (`gdsio -x 2` CPU-mediated baseline) | **`9.6 GB/s`** (`gdsio -x 0` GDS path, **`+20.0%` throughput**) |
| Measured `gdsio` average I/O latency | **`1.25 ms`** (`gdsio -x 2`) | **`1.00 ms`** (`gdsio -x 0`, **`-20.0%` latency**) |
| Enterprise NAS and PFS measured gains (VAST and 3FS) | Baseline CPU-bound (Ceph about `1.1 TB/s` on `68` nodes) | `+20%` (A100), `+30%` or more (H100); DeepSeek 3FS `6.6 TB/s` (`+1.4 TB/s` background, up to `7.3 TB/s`) |

The gdsio tool is NVIDIA's benchmark for this path, so its numbers show what the hardware can do under a controlled read. Your own loader will differ, but the same comparison applies.

Take the gdsio rows as a worked example. The GDS path reaches 9.6 GB/s. The CPU-staged path reaches 8.0 GB/s. Measure the gap against the 8.0 GB/s baseline, and you get the 20 percent throughput gain in the table. Latency runs the other way: it falls from 1.25 ms to 1.00 ms, and that drop is the same 20 percent of the baseline. If your training jobs spend their time waiting in dataloader workers, check whether the storage path still goes through the page cache.

#### 5.3 The 10-stage cuFile API and `nvidia-fs.ko` lifecycle

Picture a training team that rewrites its loader to call cuFile. A few steps later, the job still shows the old throughput. That is the moment to walk through the lifecycle below and find the step that was skipped.

An application, or a framework plugin such as NVIDIA DALI, PyTorch 2.7.0 or later, kvikio, cuDF, or the NIXL GDS backend, runs the cuFile API sequence to use GPUDirect Storage. One limit matters before you start. If a filesystem is mounted through user-space FUSE rather than a kernel module with direct I/O support, `nvidia-fs.ko` cannot intercept the DMA mapping callbacks. True zero-copy GDS is therefore impossible on FUSE mounts.

1. Call `cuFileDriverOpen()` to initialize the user-space driver and open `/dev/nvidia-fs0`, which `nvidia-fs.ko` exports.
2. Open the target file with `O_DIRECT`, so the Linux kernel VFS does not allocate page-cache buffers.
3. Call `cuFileHandleRegister` to wrap the Linux file descriptor into a `CUfileHandle_t`, and to verify filesystem callback support.
4. Call `cudaMalloc` to allocate the destination buffer in GPU HBM.
5. Call `cuFileBufRegister` once to pin the GPU HBM pages in BAR1 and build the PCIe scatter-gather mapping.
6. Call `cuFileRead` or `cuFileWrite`, or their asynchronous stream variants. `nvidia-fs.ko` then substitutes the GPU BAR1 physical addresses, and it DMAs directly into HBM.
7. Deregister the buffer and the handle, close the file descriptor, and close the driver at shutdown. That releases the BAR1 pinning.

The sketch is short on purpose, so the order of the calls is easy to see. Read it from top to bottom, and notice that the close and release calls come after the read, in the reverse order of how the resources were opened.

The C sketch below runs that sequence for a single read. Notice that the buffer registration happens once, outside the read itself, so the pinned pages can be reused across I/Os. Treat it as illustrative and test it on your own stack first.

```c
// Illustrative C/CUDA GPUDirect Storage (cuFile) zero-copy read lifecycle (not tested on live hardware)
#include <fcntl.h>
#include <unistd.h>
#include <cuda_runtime.h>
#include <cufile.h>

int gds_read_chunk(const char *path, size_t bytes, off_t file_offset) {
    cuFileDriverOpen();
    int fd = open(path, O_RDONLY | O_DIRECT);

    CUfileDescr_t descr = {};
    descr.handle.fd = fd;
    descr.type = CU_FILE_HANDLE_TYPE_OPAQUE_FD;
    CUfileHandle_t cf_handle;
    cuFileHandleRegister(&cf_handle, &descr);

    void *d_buf = nullptr;
    cudaMalloc(&d_buf, bytes);
    cuFileBufRegister(d_buf, bytes, 0); // Pin BAR1 pages once and reuse across I/Os

    ssize_t ret = cuFileRead(cf_handle, d_buf, bytes, file_offset, 0);

    cuFileBufDeregister(d_buf);
    cuFileHandleDeregister(cf_handle);
    cudaFree(d_buf);
    close(fd);
    cuFileDriverClose();
    return (ret == (ssize_t)bytes) ? 0 : -1;
}
```

Two tools in this area have similar names and very different jobs. Mixing them up leads to wrong expectations about where the bytes go.

Do not confuse GPUDirect Storage with `cuda-checkpoint`, which is a different tool. NVIDIA's `cuda-checkpoint` utility pairs with CRIU (Checkpoint/Restore In Userspace) to snapshot a running CUDA process for fault tolerance. It drains GPU work and copies device memory to host memory first. Framework tensor checkpoints written through cuFile do go straight from GPU HBM to disk. `cuda-checkpoint` does not.

```text
Supported GDS filesystems and cuda-checkpoint API:
- Supported GDS filesystems: EXT4, XFS, WEKA, Lustre, VAST, BeeGFS, IBM Storage Scale (FUSE cannot use native GDS)
- cuda-checkpoint with CRIU, host-staged API: cuCheckpointProcessLock -> cuCheckpointProcessCheckpoint -> cuCheckpointProcessRestore -> cuCheckpointProcessUnlock
```

FUSE, short for Filesystem in Userspace, lets a program outside the kernel serve a file system. That flexibility is useful, but it means the data takes a detour through a user-space process, and GDS cannot run zero-copy on that detour.

If your filesystem is a FUSE mount, plan on the host-staged path, because GDS cannot run zero-copy there.

### Commands and configurations that matter

#### 1. Verifying and loading GPUDirect RDMA (`nvidia-peermem`, dma-buf, BAR1 and `ib_write_bw`)

A new node has just been imaged. Before any job goes near it, you want proof that the fast path is ready.

Run these checks in order on a new node. The first confirms the modules, the second confirms the BAR1 size, and the last two confirm the GPU-to-NIC layout and the RDMA bandwidth. The first two tell you whether the kernel side is ready, and the last two tell you whether the GPUs and NICs line up and perform. These commands are not tested on live hardware.

```bash
# 1. Check whether nvidia-peermem or OpenRM is loaded (not tested on live hardware)
lsmod | grep -E "nvidia_peermem|nvidia"
sudo modprobe nvidia-peermem

# 2. Verify Large BAR1 aperture is enabled on all GPUs (expect 65536-262144 MiB, NOT 256 MiB) (not tested on live hardware)
nvidia-smi -q -d MEMORY | grep -A 4 "BAR1 Memory Usage"

# 3. Inspect GPU-to-NIC PCIe switch affinity (expect PIX across matched GPU-NIC rails) (not tested on live hardware)
nvidia-smi topo -m

# 4. Run RDMA perftest GPU-to-GPU bandwidth test with CUDA memory (--use_cuda) or dma-buf (--use_cuda_dmabuf) (not tested on live hardware)
# On server (Node B, GPU 0, mlx5_0):
ib_write_bw -d mlx5_0 --use_cuda=0 --use_cuda_dmabuf -a -F --report_gbits
# On client (Node A, GPU 0, mlx5_0, pointing at Node B's IP):
ib_write_bw -d mlx5_0 --use_cuda=0 --use_cuda_dmabuf -a -F --report_gbits 10.10.100.2
```

#### 2. Essential NCCL GPUDirect RDMA environment variables

Suppose a job that ran at full speed last week now runs at half speed after a node reboot. The environment variables are a good first place to look, because the launcher may have dropped or changed them.

Export these variables in the environment that launches your job, and check each one against the comment beside it. Each variable has one job, and the comment beside it names that job. Change only the ones you understand, and keep a copy of the launcher file before you edit it. Most of these variables are safe defaults that you rarely need to change. The two that carry the most risk change which path NCCL is allowed to take.

```bash
# Verify GPUDirect RDMA activation and dump detected PCIe and NVLink topology XML (not tested on live hardware)
export NCCL_DEBUG=INFO
export NCCL_DEBUG_SUBSYS=INIT,GRAPH,ENV,NET
export NCCL_TOPO_DUMP_FILE=/tmp/nccl_topo_detected.xml

# Control GPUDirect RDMA PCIe distance cutoff: LOC(0), PIX(1), PXB(2), PHB(3), NODE(4), SYS(5) (not tested on live hardware)
export NCCL_NET_GDR_LEVEL=PXB       # Default: allow GDR on PIX/PXB; block across CPU root complex/UPI
export NCCL_NET_GDR_READ=1          # 1 = enable direct NIC DMA reads from GPU BAR1

# Bind InfiniBand/RoCEv2 HCAs, GID index, and QoS traffic class (not tested on live hardware)
export NCCL_IB_DISABLE=0
export NCCL_P2P_DISABLE=0           # Never leave set to 1 in production
export NCCL_IB_HCA=mlx5_0,mlx5_1,mlx5_2,mlx5_3,mlx5_4,mlx5_5,mlx5_6,mlx5_7
export NCCL_IB_GID_INDEX=3          # RoCEv2 IPv4 GID index (verify via show_gids)
export NCCL_IB_TC=106               # Lossless DSCP/PFC traffic class for RoCEv2
export NCCL_IB_QPS_PER_CONNECTION=4
export NCCL_IGNORE_CPU_AFFINITY=1   # Let NCCL spread proxy threads within the local NUMA domain
```

Leave `NCCL_P2P_DISABLE` at 0 in production, and set `NCCL_NET_GDR_LEVEL` to the widest distance you have verified on your own topology.

#### 3. Verifying and benchmarking GPUDirect Storage (`gdscheck`, `/etc/cufile.json`, `gdsio`, `nsys`)

Your storage team has just mounted a new parallel file system, and the first training job reads more slowly than the vendor promised. Start with the same ordered checks you used for RDMA.

Check GDS in the same order as RDMA. Confirm the kernel module, confirm the platform, then measure the throughput. The module check comes first, then the platform check, and the benchmark comes last, so a failure at the first step saves you from reading misleading numbers. These commands are not tested on live hardware.

```bash
# 1. Verify nvidia-fs.ko is loaded and inspect GDS platform compatibility (not tested on live hardware)
lsmod | grep nvidia_fs
/usr/local/cuda/gds/tools/gdscheck -p

# 2. Benchmark CPU-mediated read (-x 2) vs direct GPUDirect Storage read (-x 0) with gdsio (not tested on live hardware)
# Baseline (storage -> CPU pinned memory -> GPU, -x 2): about 8.0 GB/s, 1.25 ms average latency
/usr/local/cuda/gds/tools/gdsio \
    -f /mnt/data/large_file \
    -d 0 -w 4 -s 10G -i 1M -I 0 -x 2

# GPUDirect Storage (storage -> GPU HBM direct, -x 0): about 9.6 GB/s (+20%), 1.00 ms (-20%)
/usr/local/cuda/gds/tools/gdsio \
    -f /mnt/data/large_file \
    -d 0 -w 4 -s 10G -i 1M -I 0 -x 0

# 3. Profile cuFile and GDS timeline and overlap with GPU compute kernels in Nsight Systems (not tested on live hardware)
nsys profile --trace=cuda,nvtx,gds -o gds_timeline python3 train.py
```

#### Hardened `/etc/cufile.json` configuration

A cufile.json file copied from an old blog post can quietly change how the library behaves. Read the hardened version below as a set of reasons, not as a file to paste in unchanged.

The cufile.json file controls how libcufile behaves at run time. The hardened version below turns on logging and profiling, caps the pinned BAR1 memory, and refuses silent fallbacks to POSIX I/O.

```json
{
    "logging": {
        "dir": "/var/log/gds",
        "level": "ERROR"
    },
    "profile": {
        "nvtx": true,
        "cufile_stats": 3
    },
    "properties": {
        "max_device_pinned_mem_size_kb": 33554432,
        "use_poll_mode": false,
        "poll_mode_max_size_kb": 4,
        "allow_compat_mode": false,
        "rdma_dev_addr_list": ["10.20.1.10", "10.20.2.10"]
    },
    "fs": {
        "generic": {
            "posix_unaligned_kb": false
        },
        "lustre": {
            "rdma_dev_addr_list": []
        },
        "wekafs": {
            "rdma_write_support": true
        }
    }
}
```

The three keys below carry most of the risk, so the table explains what each one does.

| `/etc/cufile.json` key | Configured value | Operational behaviour |
|---|---|---|
| `max_device_pinned_mem_size_kb` | `33554432` (`33,554,432 KiB`, which is `32 GiB`) | Caps total GPU BAR1 memory pinned at one time by `cuFileBufRegister` |
| `use_poll_mode` and `poll_mode_max_size_kb` | `false` and `4` (`4 KiB`) | When `use_poll_mode` is `true`, only I/Os of `4 KiB` or less use CPU polling; `1 MiB` to `8 MiB` AI reads and writes still use interrupts |
| `allow_compat_mode` | `false` during validation | Forces `libcufile` to fail loudly if `nvidia-fs.ko` or the mount cannot run direct DMA, which prevents a silent fallback to POSIX host bounce buffers |

Keep `allow_compat_mode` at `false` while you validate a node. A broken setup then fails loudly instead of quietly slowing down. A loud failure is easy to find on day one, while a quiet slowdown can hide for weeks, and by then the training team has already planned around the slow numbers.

### How it fails

A GPUDirect problem is often silent, because the job keeps running and simply finishes later than it should. That is why the table below is worth bookmarking. It turns a vague complaint about slow training into a short list of checks you can run in order.

The table is a lookup for the moment when a job is slow and you need a starting point. Each row begins with the symptom people usually report first, then gives the check that confirms the cause, and then the fix. Rows 1 and 2 cover most of the GPUDirect RDMA cases, and rows 4 and 5 cover most of the storage cases.

| # | Failure mode | Observable symptom | Root-cause diagnosis | Remediation |
|---|---|---|---|---|
| **1** | **Silent GPUDirect RDMA fallback to host bounce buffers (`nvidia-peermem` or BAR1 missing)** | A `4`-node DGX or HGX `400 Gbps` InfiniBand job achieves only about `50 Gbps` (`6.25 GB/s`) per link; host CPU use and DRAM bandwidth spike while GPUs stall in `ncclKernel_AllReduce`. | `lsmod \| grep nvidia_peermem` is empty (and the dma-buf prerequisites are unmet), or `nvidia-smi -q -d MEMORY` shows `BAR1 Total: 256 MiB` (`Above 4G Decoding` disabled in BIOS). `NCCL_DEBUG=INFO` logs `GPU Direct RDMA Disabled`. | Enable `Above 4G Decoding` and Large BAR in BIOS, load `sudo modprobe nvidia-peermem` (or deploy NV Peer Memory or DOCA through the NVIDIA Network Operator), and verify `NET/IB : GPU Direct RDMA Enabled` in `NCCL_DEBUG=INFO`. |
| **2** | **PCIe ACS (Access Control Services) P2P redirection trap** | `nvidia-peermem` is loaded and the GPU and NIC share a physical PCIe switch, yet `nvidia-smi topo -m` shows `PHB` or `SYS`, or `ib_write_bw --use_cuda` drops `50%–80%` below line rate. | `sudo lspci -vvv \| grep ACSCtl` shows `SrcValid+ ReqRedir+ CmpltRedir+ UpstreamFwd+` on PCIe switch ports, which forces every P2P TLP upstream to the CPU root complex and IOMMU. | Disable ACS (P2P isolation) in BIOS, set `iommu=pt` (`intel_iommu=on iommu=pt`) in `/etc/default/grub`, and clear runtime bits with `sudo setpci -s <bdf> ECAP_ACS+0x6.w=0000`. |
| **3** | **Cross-socket NUMA (`SYS`) wiring violation on custom servers** | A custom AI server with NVMe drives or NICs wired to CPU 0 and GPUs wired to CPU 1 gets no speedup from GDR or GDS; UPI or xGMI links saturate at `100%`. | `nvidia-smi topo -m` reports `SYS` between the GPU and the NIC or NVMe drive. NCCL disables GDR (`SYS (5)` is past the `PXB (2)` cutoff), and GDS DMA crosses the inter-socket UPI link. | Recable or reslot NICs and NVMe drives onto the same PCIe switch (`PIX`) as their paired GPUs, bind ranks with `numactl`, and in virtualized or flattened VMs supply a verified topology file through `NCCL_TOPO_FILE`. |
| **4** | **POSIX VFS path, or `allow_compat_mode: true` silent GDS fallback** | A `200 GB/s` WEKA or Lustre array delivers only `10 GB/s` to PyTorch; GPUs sit at `15%` utilization while `8` host CPU cores run at `100%` in kernel `copy_user_generic_string`. | DataLoader workers use standard Python `open()` and `read()`, or cuFile is opened without `O_DIRECT` while `allow_compat_mode: true` silently falls back to POSIX page-cache copies. | Refactor the input pipeline to use NVIDIA DALI or `cuFileRead` with `O_DIRECT`, set `"allow_compat_mode": false` in `/etc/cufile.json` during testing, and confirm non-zero operations in `gds_stats` or `nsys profile --trace=gds`. |
| **5** | **Metadata server (MDS) saturation (the small file problem)** | GPU SM activity drops from `95%` to `30%`; storage throughput is only `5 GB/s` on a `400 GB/s` array while the MDS CPU hits `100%`. | `strace -c -p <worker_pid>` shows `85.12%` of syscall time in `stat()` (`452 us/call`), `10.05%` in `openat()`, `4.02%` in `close()`, and only `0.81%` in `read()`, across `14 million` `20 KB` `.png` files. | Pack small files into contiguous `1 GB` WebDataset `.tar` shards (`50,000` images per shard cuts `stat()` calls by **`50,000x`**), or use TFRecord, Parquet or Megatron `.bin` and `.idx` files, or stage the data on Tier 1 local NVMe (`hostPath`). |
| **6** | **Cascading D-state (uninterruptible sleep) storage hang** | `4` nodes in a `64`-node DDP run stop responding; `top` shows a load average of `500+` with `0%` CPU; hundreds of `python3` processes sit in state `D` and ignore `kill -9`. | `dmesg -T` shows `INFO: task python3:12345 blocked for more than 120 seconds` in `rpc_wait_bit_killable [sunrpc]`; `ibstat` or `ibv_devinfo -d mlx5_0` shows the link `DOWN` or `symbol_error_counter > 1000` on a storage AOC cable. | Replace the faulty optical cable, hard-reset locked nodes with `ipmitool chassis power reset`, and mount read-only dataset shares with bounded or soft timeouts (`rsize=1048576,wsize=1048576,noatime,actimeo=60,lookupcache=pos`) while reserving hard mounts for checkpoints. |
| **7** | **GDS validation fails after a kernel upgrade (`nvidia_fs` missing)** | `lsmod \| grep nvidia_fs` prints nothing after the node reboots onto the new kernel, and `gdscheck -p` reports that the platform check failed. | The `nvidia-fs.ko` module was built for the old kernel and was not rebuilt for the new one. | Rebuild and load the module for the running kernel (for example through DKMS), then rerun `gdscheck -p` and confirm that `nvidia_fs` is listed. |
| **8** | **GPUDirect RDMA is disabled after a reboot, but it worked before** | `nvidia-peermem` does not load, or NCCL logs `GPU Direct RDMA Disabled` after the reboot. | Module load order: the GPU driver and peer-memory module were loaded before the OpenFabrics stack provided `ib_core`. | Load the OpenFabrics stack first, then `nvidia-peermem`, and confirm with `lsmod` that `ib_core` appears before `nvidia_peermem`. |

The table is long, so use it as a lookup rather than a story to read in order. Find the symptom that matches what your dashboard shows, and then follow that row's diagnosis column.

When a multi-node job runs far below line rate, start with row 1. It checks the BAR1 size and the `nvidia-peermem` path that the earlier sections covered, so confirm them before you look anywhere else.

### Hands-on lab

#### Venue and scope

Suppose you want to check the arithmetic in this chapter before you touch a GPU node. The local lab gives you that chance on a laptop. The cluster commands in this lab were not run on a live cluster, so treat them as a guide until you run them on your own hardware.

You can run the local lab on any machine with Python 3, because it uses only the standard library. The lab runs 28 automated self-checks that cover the arithmetic and decision logic from this chapter. The lab script is not part of this book, so the output below is a reference list of the claims it checks. The cluster commands in the configuration section need live GPU and RDMA hardware, so each one carries a not-tested note.

#### Run the verification lab

You have just read the bounce-buffer and BAR1 sections, and this run checks the arithmetic behind them. Nothing in the run touches a GPU, so it is safe to repeat as often as you like.

```bash
python3 -B code/part12/gpudirect_rdma_storage_lab.py
```

The output below is what you should see if every check agrees with the chapter. A surprise in one line is more useful than a long pass, because it points to the exact claim that does not hold on your machine.

```text
=== Chapter 12.19 Lab: GPUDirect RDMA and GPUDirect Storage ===
  [PASS] 1. Staged path traverses 2 PCIe hops and 2 DRAM ops per node
  [PASS] 2. GPUDirect RDMA traverses 1 PCIe switch hop and 0 DRAM ops per node
  [PASS] 3. 400G NIC achieves 50.0 GB/s with GDR vs 6.25 GB/s (50 Gbps) host-staged (8.0x speedup)
  [PASS] 4. 10 GB payload generates 20.0 GB PCIe + 20.0 GB DRAM traffic per node when staged vs 10.0 GB PCIe + 0.0 GB DRAM with GDR
  [PASS] 5. PCIe Gen4 x16 = 16 GT/s (31.51 GB/s) and PCIe Gen5 x16 = 32 GT/s (63.02 GB/s)
  [PASS] 6. Linux kernel 5.15 (>= 5.12) + OpenRM + rdma-core 44 (>= 34) selects dma-buf without nvidia-peermem
  [PASS] 7. Proprietary driver on kernel 5.4 with nvidia-peermem loaded selects nvidia-peermem
  [PASS] 8. Disabled Large BAR1 / Above 4G Decoding forces host-staging-fallback even when drivers are loaded
  [PASS] 9. Proprietary GPU driver without nvidia-peermem cannot use dma-buf and falls back to host staging
  [PASS] 10. NCCL path hierarchy orders LOC(0) < PIX(1) < PXB(2) < PHB(3) < NODE(4) < SYS(5)
  [PASS] 11. PIX path with default PXB cutoff and ACS off enables both GDR Write and GDR Read
  [PASS] 12. PXB path with PXB cutoff enables both GDR Write and GDR Read
  [PASS] 13. PHB path exceeds PXB cutoff and disables GDR by default
  [PASS] 14. Raising NCCL_NET_GDR_LEVEL=PHB enables GDR Write on PHB but keeps GDR Read off by default
  [PASS] 15. Setting NCCL_NET_GDR_READ=1 explicitly forces GDR Read on PHB
  [PASS] 16. Cross-socket SYS path (UPI/QPI) disables GDR under PHB cutoff
  [PASS] 17. PCIe ACS enabled on a PIX switch redirects traffic to PHB and disables GDR under PXB cutoff
  [PASS] 18. ACS parser flags SrcValid+/ReqRedir+/CmpltRedir+ on 0000:16:00.0 and emits setpci ECAP_ACS+0x6.w=0000
  [PASS] 19. ACS parser marks 0000:64:00.0 clean when all ACSCtl bits are '-' (disabled)
  [PASS] 20. cuFile API lifecycle contains all 10 ordered stages from cuFileDriverOpen to cuFileDriverClose
  [PASS] 21. gdsio Table 5-1 baseline (-x 2, Storage->CPU) achieves 8.0 GB/s at 1.25 ms latency (1.25 s for 10 GB)
  [PASS] 22. gdsio Table 5-1 GDS path (-x 0, Storage->GPU) achieves 9.6 GB/s (+20.0%) at 1.00 ms (-20.0%)
  [PASS] 23. /etc/cufile.json audit converts 33,554,432 KB to 32.0 GiB and flags allow_compat_mode=true + 4 KB poll cap on 1 MB I/O
  [PASS] 24. /etc/cufile.json strict validation mode (allow_compat_mode=false, use_poll_mode=false) emits 0 warnings
  [PASS] 25. 2 TB checkpoint in 60 s requires 33.33 GB/s sustained write bandwidth (fits on >= 1x 400G link = 50 GB/s)
  [PASS] 26. Packing 50,000 tiny 20 KB files into a single 1 GB WebDataset tar cuts metadata stat() syscalls by 50,000x
  [PASS] 27. 8-GPU rail-optimized HGX node with 8x 400G NICs delivers 400.0 GB/s (3.2 Tbps) aggregate RDMA bandwidth
  [PASS] 28. 72-GPU NVL72 rack at 200 MB/s per GPU requires 14.4 GB/s (14-20 GB/s range) sustained storage ingestion

Summary: 28 passed, 0 failed
```

Read the output line by line, as you would read a checklist. Each line is one claim from this chapter, so a FAIL points you straight to the part of the chapter that needs review. The summary line says how many checks passed, but it does not tell you why any check failed. For that reason, read the individual lines first and the summary last. A clean run ends with the summary reading 0 failed.

### Common first mistakes

Picture your first week with a GPU node. Each mistake below is easy to make on a first run, and each one looks fine until a benchmark or a training log shows the cost. Each entry names the mistake, why it hurts and what to change.

1. Plain RDMA without `--use_cuda` only shows that the NIC can reach host RAM without an extra copy. If `nvidia-peermem` or dma-buf is missing, or ACS is enabled, NCCL still runs over InfiniBand. It then stages every GPU tensor through a host DRAM bounce buffer. Check for the `GPU Direct RDMA Enabled` line in your debug logs, and run `ib_write_bw --use_cuda=0` to confirm the path.
2. Forcing P2P DMA across an inter-socket link, such as Intel UPI or AMD Infinity Fabric, causes severe credit stalls, high tail latency or PCIe completion timeouts. When you see a `SYS` path, fix the physical slot assignment or the NUMA rank binding instead of raising `NCCL_NET_GDR_LEVEL=SYS`.
3. When `"allow_compat_mode": true` is active, `cuFileRead()` succeeds even if `nvidia-fs.ko` fails to load or the filesystem mount lacks direct DMA support. That silent fallback hides the fact that all I/O is bouncing through host DRAM. Set it to `false` in `/etc/cufile.json` during GDS bring-up.
4. Calling `cuFileBufRegister()` and `cuFileBufDeregister()` on every step pins BAR1 pages and rebuilds the PCIe scatter-gather mappings again and again. Register reusable GPU staging buffers once at startup, and pass device offset slices to `cuFileRead` and `cuFileWrite`.
5. Default 4 KiB buffered `fio` tests measure the Linux DRAM page cache and OLTP IOPS, not the streaming throughput of a parallel file system. Benchmark dataset reads and checkpoint bursts with multi-megabyte block sizes and `direct=1` instead.

The two profiles below differ in what they try to stress. The first reads large blocks in parallel, which matches how a training job streams a dataset. The second writes large blocks in bursts, which matches how a checkpoint is written. Run each one against the storage path your job actually uses. These are not tested on live hardware.

```text
Production fio benchmark profiles for AI storage (not tested on live hardware):
- Streaming dataset read: fio --rw=read --bs=2M --size=500G --numjobs=32 --iodepth=128 --direct=1
- Checkpoint write burst: fio --rw=write --bs=8M --size=100G --numjobs=8 --iodepth=64 --direct=1 --fsync=1000
```

A fio run is a synthetic test, so it shows what the storage can do under the pattern you chose. Pick the pattern that matches your job, not the default one that fio uses when you leave out the options.

### Exercises

Imagine your manager asks you to validate a new GPU rack before the training team arrives on Monday. The six exercises below follow that same path, from node wiring to the storage budget. Work through them in order. The parameters you need for each one are in the block at the end of this section.

1. Bounce-buffer versus GPUDirect RDMA traffic amplification. Start with the 8-GPU node parameters in the block below. Work out the per-GPU and whole-node PCIe and host DRAM traffic under bounce-buffer staging. Work out the same traffic under GPUDirect RDMA. Work out how long it takes to move 10.0 GB per rail when host staging throttles each rail to 6.25 GB/s. Compare that time with the time at 50.0 GB/s under GPUDirect RDMA.
2. Kernel backend eligibility. Find the selected backend for each of the four node configurations in the parameter block, using the decision rules in section 2.
3. The `NCCL_NET_GDR_LEVEL` and `NCCL_NET_GDR_READ` matrix. For the PIX, PXB, PHB and SYS paths, work out whether GDR write and GDR read are enabled under each of the three environment configurations.
4. PCIe ACS hairpin diagnosis and remediation. Picture a node whose PIX path has started to look like PHB. Read the `lspci -vvv` dump in the parameter block. Explain how bridge `0000:16:00.0` changes a physical PIX path under `NCCL_NET_GDR_LEVEL=PXB`. Write the `setpci` command that restores direct P2P switching. Name the GRUB kernel parameter that restores direct P2P switching.
5. gdsio performance and `/etc/cufile.json` audit. Your team wants proof that GDS helps before it changes the loader. From the gdsio results in the parameter block, compute the percentage throughput improvement. Compute the percentage latency reduction. Compute the time saved on a 10.0 GB read. Explain why polling mode with a 4 KiB cap has no effect on this 1 MiB workload.
6. Checkpoint burst and WebDataset metadata sizing. Work out the minimum aggregate write bandwidth, in GB/s, that finishes the 2.0 TB checkpoint in 60 s for the cluster described below. Work out the reduction factor in metadata `stat()` and `open()` syscalls when you pack 50,000 files into each 1.0 GB WebDataset `.tar` shard.

```text
Exercise problem parameters and datasets:
- Exercise 1 node and payload parameters:
  * 8-GPU node with 8 x 400 Gbps (50.0 GB/s each) ConnectX-7 NICs; 10.0 GB gradient shard per GPU (80.0 GB total across the node)
  * Staged path: 2 PCIe hops and 2 DRAM operations per node, throttled to 6.25 GB/s (50 Gbps) per rail
  * GPUDirect RDMA path: 1 PCIe switch hop and 0 DRAM operations, running at 50.0 GB/s (400 Gbps) per rail
- Exercise 2 backend configurations (evaluate_gdr_kernel_backend() in the source lab):
  * (a) Linux 5.15, NVIDIA OpenRM (-open), rdma-core 44, peermem_loaded=False, large_bar1=True
  * (b) Linux 5.4, proprietary nvidia.ko, rdma-core 32, peermem_loaded=True, large_bar1=True
  * (c) Linux 6.8, OpenRM, rdma-core 50, peermem_loaded=True, large_bar1=False
  * (d) Linux 5.15, proprietary nvidia.ko, rdma-core 44, peermem_loaded=False, large_bar1=True
- Exercise 3 GDR matrix paths and configurations:
  * Paths: PIX (1), PXB (2), PHB (3), SYS (5)
  * Configs: (a) default NCCL_NET_GDR_LEVEL=PXB; (b) NCCL_NET_GDR_LEVEL=PHB with default NCCL_NET_GDR_READ; (c) NCCL_NET_GDR_LEVEL=PHB with NCCL_NET_GDR_READ=1
- Exercise 4 lspci -vvv bridge dump:
  * Bridge 0000:16:00.0: ACSCtl: SrcValid+ TransBlk- ReqRedir+ CmpltRedir+ UpstreamFwd+
  * Bridge 0000:64:00.0: all '-'
- Exercise 5 gdsio benchmark:
  * Command: /usr/local/cuda/gds/tools/gdsio -f /mnt/data/large_file -d 0 -w 4 -s 10G -i 1M -I 0
  * -x 2 (storage to CPU): 8.0 GB/s, 1.25 ms latency; -x 0 (storage to GPU): 9.6 GB/s, 1.00 ms latency; 1 MiB = 1,024 KiB versus poll_mode_max_size_kb: 4
- Exercise 6 checkpoint and WebDataset sizing:
  * 256-node cluster training a 500B-parameter model writes a 2.0 TB (2,000 GB) checkpoint within 60 s
  * Vision dataset: 14 million raw 20 KB .png files packed at 50,000 files per 1.0 GB WebDataset .tar shard
```

Work on paper before you check with a calculator. The exercises are short, and the habit of writing each step down makes the answers easier to defend in a design review. Start with exercise 1, because its arithmetic reuses the staged and GPUDirect figures from the first section.

### Interview angles

These questions come up in design reviews and hiring loops. Practice saying each answer in your own words, and keep the numbers in your answer tied to the chapter.

1. "If standard RDMA already bypasses the Linux kernel TCP/IP stack, why do we still need GPUDirect RDMA?"
   - What they are testing: whether you can tell kernel-bypass networking between the NIC and host DRAM apart from host-memory-bypass PCIe peer-to-peer DMA.
   - Senior answer: standard RDMA bypasses the OS kernel so that it can write into host DRAM. GPU compute kernels run out of GPU HBM, so standard RDMA forces a host bounce buffer. Every byte crosses the PCIe bus twice per node and passes through the CPU memory controller twice. On an 8x 400 Gbps node, that demands 800.0 GB/s of host DRAM bandwidth, which squeezes 400 Gbps links down to roughly 50 Gbps. GPUDirect RDMA exposes GPU HBM through the PCIe BAR1 aperture and registers it through `nvidia-peermem` or dma-buf. The NIC can then DMA straight to and from GPU HBM across the local PCIe switch, with zero host DRAM traffic. A strong answer names the mechanism first and the kernel module second. The module is only the way the mechanism is delivered on one kind of stack.
2. "We upgraded our Ubuntu nodes to the NVIDIA open GPU kernel modules on kernel 6.8 and noticed `nvidia-peermem` is not loaded, yet GPUDirect RDMA works. How?"
   - What they are testing: modern Linux dma-buf versus legacy `nvidia-peermem`.
   - Senior answer: on Linux kernels 5.12 and newer, with rdma-core 34 or later and CUDA 11.7 or later, the NVIDIA open GPU kernel modules support the upstream Linux dma-buf framework. NCCL exports a file descriptor with `cuMemGetHandleForAddressRange` and passes it to `ibv_reg_dmabuf_mr()`. That call maps the BAR1 P2P pages natively, so the out-of-tree `nvidia-peermem.ko` module is not needed. The proprietary `nvidia.ko` driver does not export dma-buf to ib_core, so it still requires `nvidia-peermem.ko`. Strong answers follow the path an engineer would walk on a real node: check the software state first, then the hardware state, and then the trace of a single worker.
3. "A team rewrote their loader to use `cuFileRead` for GPUDirect Storage on a 200 GB/s WEKA array, but throughput is stuck at 10 GB/s and host DRAM traffic is still high. How do you prove whether GDS is actually active?"
   - What they are testing: practical debugging of silent GDS fallbacks and PCIe topology violations.
   - Senior answer: start with `/usr/local/cuda/gds/tools/gdscheck -p` and `lsmod`, which confirm `nvidia-fs.ko` and filesystem support. Next, set `"allow_compat_mode": false` in `/etc/cufile.json`, because compatibility mode silently falls back to POSIX host-DRAM copies when `O_DIRECT` or alignment is missing. Then trace the worker with `strace -c` or `nsys profile --trace=gds`, and read `/var/log/gds/cufile.log`. You want zero-copy operations, not VFS `read()` syscalls. Finally, check `nvidia-smi topo -m` and `lspci -vvv` to confirm that the storage NICs share a PCIe switch with the GPUs, rather than crossing UPI or ACS redirection.

### Checkpoint questions (part 6.31)

Try each question before you open its answer. The answers keep the chapter's numbers and commands, so you can check your recall against them.

<details>
<summary>**1. Trace the 5 data-movement steps when GPU A on Node A sends a tensor to GPU B on Node B using standard RDMA without GPUDirect RDMA.**</summary>

```text
1. GPU A HBM -> Host RAM A (PCIe copy 1 on Node A, DRAM write)
2. Host RAM A -> NIC A (PCIe DMA read 2 on Node A, DRAM read)
3. NIC A -> InfiniBand / RoCEv2 fabric -> NIC B (network transit)
4. NIC B -> Host RAM B (PCIe DMA write 1 on Node B, DRAM write)
5. Host RAM B -> GPU B HBM (PCIe copy 2 on Node B, DRAM read)
```
</details>

<details>
<summary>**2. How many PCIe bus traversals and host DRAM operations occur per node under GPUDirect RDMA compared to host bounce-buffer staging?**</summary>

Under GPUDirect RDMA, each node makes one PCIe switch traversal between GPU BAR1 and the NIC, and it performs zero host DRAM operations. Under bounce-buffer staging, each node makes two PCIe traversals and performs two host DRAM operations. For a 10.0 GB payload, staging produces 20.0 GB of PCIe traffic and 20.0 GB of host DRAM traffic.
</details>

<details>
<summary>**3. What is the role of PCIe BAR1 in GPUDirect RDMA and GPUDirect Storage, and which BIOS setting is required to expose full GPU HBM?**</summary>

BAR1 is the PCIe memory-mapped I/O window that lets external devices, such as RDMA NICs and NVMe drives, read and write GPU HBM. To expose the full HBM, enable Above 4G Decoding and Large BAR or Resizable BAR in the server BIOS. With those settings, BAR1 can map 64 to 256 GiB of 64-bit address space, instead of the legacy 256 MiB 32-bit limit.
</details>

<details>
<summary>**4. How does `nvidia-peermem.ko` enable GPUDirect RDMA, and what happens if `cudaFree()` is called on a registered GPU buffer?**</summary>

`nvidia-peermem.ko` registers a peer-memory client with `ib_core` in MLNX_OFED or DOCA-OFED. It calls `nvidia_p2p_get_pages()` to pin the BAR1 physical pages and to program the NIC's MKey. If `cudaFree()` runs while a memory region is still active, the GPU driver triggers an `invalidate_callback` into `nvidia-peermem`. That callback invalidates the NIC key before the BAR1 pages are unmapped.
</details>

<details>
<summary>**5. What are the three exact system requirements to use the upstream Linux dma-buf path for GPUDirect RDMA without `nvidia-peermem.ko`?**</summary>

```text
1. Linux kernel >= 5.12
2. NVIDIA open GPU kernel modules (nvidia.ko -open; the proprietary driver does not export dma-buf for RDMA)
3. rdma-core / libibverbs >= 34 (ibv_reg_dmabuf_mr() support with CU_MEM_RANGE_HANDLE_TYPE_DMA_BUF_FD)
```
</details>

<details>
<summary>**6. List the six NCCL and `nvidia-smi topo -m` path distance codes in order from closest to farthest.**</summary>

```text
0: LOC  - Same device
1: PIX  - Traverses at most a single PCIe switch
2: PXB  - Traverses multiple cascaded PCIe switches without reaching the CPU host bridge
3: PHB  - Traverses a PCIe host bridge (CPU root complex) within the same NUMA node
4: NODE - Traverses interconnect between multiple PCIe host bridges inside one NUMA node
5: SYS  - Traverses the inter-socket NUMA link (Intel UPI / AMD xGMI)
```
</details>

<details>
<summary>**7. Why does NCCL disable GPUDirect RDMA reads (`NCCL_NET_GDR_READ=0`) by default on PHB paths even when `NCCL_NET_GDR_LEVEL=PHB` enables GDR writes?**</summary>

The NIC's writes into GPU BAR1 are posted, one-way transactions. Reads from GPU BAR1 are non-posted, split transactions: a read request, followed by completion data. Across a CPU root complex on a PHB path, read completions suffer severe credit starvation and latency inside the CPU root ports. Writes still stream well on that path.
</details>

<details>
<summary>**8. What is PCIe Access Control Services, and how does it sabotage GPUDirect RDMA on a physical PIX topology?**</summary>

PCIe ACS is a virtualization security feature on PCIe switches. It forces peer-to-peer TLPs upstream to the CPU root complex and IOMMU for validation, instead of switching them directly between downstream ports. That hairpin runs the traffic across the root port, so NCCL classifies the path as PHB or SYS and turns GPUDirect RDMA off.
</details>

<details>
<summary>**9. Which `lspci` and `setpci` commands audit and disable PCIe ACS P2P redirection at runtime?**</summary>

```text
- Audit : sudo lspci -vvv | grep -E "^[0-9a-f]{2}:|ACSCap|ACSCtl" (check for SrcValid+, ReqRedir+, CmpltRedir+, UpFwd+)
- Clear : sudo setpci -v -s <bdf> ECAP_ACS+0x6.w=0000 (on each PCIe bridge of class 0x060400)
```
</details>

<details>
<summary>**10. Why do SR-IOV Virtual Functions require `intel_iommu=on iommu=pt` in GRUB on GPUDirect RDMA nodes?**</summary>

SR-IOV needs the IOMMU turned on through `intel_iommu=on`, so that Virtual Function device memory can be isolated and mapped into Pods or VMs. Setting `iommu=pt` puts the host IOMMU into passthrough mode. That mode skips dynamic DMA translation overhead and allows bare-metal PCIe P2P transfers between GPUs and NICs.
</details>

<details>
<summary>**11. How is an 8-GPU DGX H100 or HGX rail-optimized node wired across PCIe switches, NUMA nodes, and leaf switches?**</summary>

```text
- NUMA 0: GPU 0-1 + NIC 0-1 on PCIe switch 0; GPU 2-3 + NIC 2-3 on PCIe switch 1
- NUMA 1: GPU 4-5 + NIC 4-5 on PCIe switch 2; GPU 6-7 + NIC 6-7 on PCIe switch 3
- Rails : each NIC k (0..7) connects to leaf switch k (Rail 1..8), delivering 50.0 GB/s per rail (400.0 GB/s, 3.2 Tbps per node) over PIX paths with zero NUMA crossings
```
</details>

<details>
<summary>**12. Compare NVMe-o-TCP and NVMe-o-RDMA across transport ports, handshake state machines, and fabric losslessness requirements.**</summary>

```text
- NVMe-o-TCP : Lossy IP/Ethernet (MTU 9000), TCP port 8009 (SYN, SYN-ACK, ACK, then IC Req/Resp PDU, NVMe Connect, CapsuleCmd, C2HData, CapsuleResp).
- NVMe-o-RDMA: Lossless fabric (RoCEv2 with PFC, ECN and DCQCN, or InfiniBand with CBFC); discovery over TCP port 8009 (RDMA_PRTYPE = 04 RoCEv2, 02 IB); QP negotiation over UDP port 4420; target-initiated RDMA_READ and RDMA_WRITE data over UDP port 4791 (about 66% lower write latency).
```
</details>

<details>
<summary>**13. In NVMe and NVMe-oF command capsules, what is the difference between NSID, PRP1 and PRP2, and SGL?**</summary>

NSID is the namespace ID, which names the logical storage volume on the NVMe target controller. PRP1 and PRP2 are 64-bit physical region page pointers. SGL is a scatter-gather list descriptor. Both PRP and SGL describe the initiator memory buffer addresses that the DMA engine reads from or writes to.
</details>

<details>
<summary>**14. Walk through the ordered cuFile API calls required to perform a zero-copy GPUDirect Storage read into GPU HBM.**</summary>

```text
1. cuFileDriverOpen()
2. fd = open(path, O_RDONLY | O_DIRECT)
3. cuFileHandleRegister(&cf_handle, &descr)
4. cudaMalloc(&d_buf, bytes)
5. cuFileBufRegister(d_buf, bytes, 0)
6. cuFileRead(cf_handle, d_buf, bytes, file_offset, dev_offset) (or cuFileReadAsync on a cudaStream_t)
7. cuFileBufDeregister(d_buf) -> cuFileHandleDeregister(cf_handle) -> close(fd) -> cuFileDriverClose()
```
</details>

<details>
<summary>**15. Why cannot a user-space FUSE-mounted filesystem deliver a true GPUDirect Storage zero-copy data path?**</summary>

GPUDirect Storage needs kernel-level filesystem integration that honours `O_DIRECT` semantics. That integration lets `nvidia-fs.ko` intercept block or RDMA DMA mapping in the kernel and substitute GPU BAR1 physical pages. FUSE sends every I/O buffer through a user-space daemon in host DRAM, so it cannot deliver direct P2P DMA into GPU HBM.
</details>

<details>
<summary>**16. What are the exact gdsio flags and measured throughput and latency numbers comparing CPU-mediated storage reads against GPUDirect Storage reads?**</summary>

```text
Command: /usr/local/cuda/gds/tools/gdsio -f /mnt/data/large_file -d 0 -w 4 -s 10G -i 1M -I 0
- -x 2 (storage to CPU memory to GPU, without GDS): 8.0 GB/s throughput at 1.25 ms average latency
- -x 0 (storage to GPU memory with GDS)           : 9.6 GB/s throughput (+20.0%) at 1.00 ms average latency (-20.0%)
```
</details>

<details>
<summary>**17. What do `max_device_pinned_mem_size_kb`, `use_poll_mode`, `poll_mode_max_size_kb`, and `allow_compat_mode` control in `/etc/cufile.json`?**</summary>

```text
- max_device_pinned_mem_size_kb (33554432 = 32 GiB): maximum GPU BAR1 memory pinned across cuFileBufRegister calls
- use_poll_mode (false) and poll_mode_max_size_kb (4 KiB): polls for completion only on I/Os of 4 KiB or less; 1 to 8 MiB AI reads and writes use interrupts
- allow_compat_mode: when true, silently falls back to POSIX host-staged I/O if GDS is unsupported; set to false during verification
```
</details>

<details>
<summary>**18. How does `cuda-checkpoint` with CRIU differ architecturally from GPUDirect Storage checkpoint writes?**</summary>

`cuda-checkpoint` is a process-level fault-tolerance mechanism. It drains CUDA work and copies GPU device memory into host DRAM during suspend, so CRIU can snapshot the process. It does not DMA directly from GPU HBM to storage over GPUDirect Storage.
</details>

<details>
<summary>**19. How do you diagnose and fix the small file problem on a parallel file system when GPU utilization drops to 30% and storage bandwidth is only 5 GB/s?**</summary>

Run `strace -c -p <dataloader_pid>`. You will see roughly 85.12% of the syscall time go to `stat()` and under 1% go to `read()`, while the metadata server CPU sits at 100%. To fix it, pack the small 20 KB files into 1 GB WebDataset `.tar` shards of 50,000 files each. That packing reduces `stat()` calls by 50,000x. TFRecord, Parquet, or Megatron `.bin` and `.idx` formats provide similar consolidation.
</details>

<details>
<summary>**20. What causes cascading D-state uninterruptible sleep hangs across training nodes, and why does `kill -9` fail to terminate the stuck `python3` processes?**</summary>

Processes enter Linux state D when a kernel call, such as `rpc_wait_bit_killable`, blocks while it waits on unresponsive storage or network hardware. A common trigger is a failed InfiniBand optical cable with a symbol error counter above 1,000. The kernel holds in-flight I/O locks and does not act on signals until the hardware responds, so `SIGKILL` stays queued. The process remains stuck until the I/O completes or the node is hard-reset with `ipmitool chassis power reset`.
</details>

## 6.32 AI networking troubleshooting playbook

### Basics before you start

In simple words, this part is a step-by-step playbook for an outage on an AI network. An outage is a period when the training job is slow or stopped. A playbook is a fixed list of checks, run in the same order every time, so the team does not guess.

Some terms come up in this part.

- Subnet Manager (SM). The software that gives each InfiniBand port its address and routes. OpenSM and UFM are two common SMs.
- LID (Local Identifier). The address the SM gives a port. It can change after a fabric sweep, so it is a mutable address.
- GUID (Globally Unique Identifier). A fixed number burned into the hardware. It does not change, so it is the stable identity of a port.
- P_Key (Partition Key). A label that decides which ports may talk to each other.
- Virtual lane (VL). A separate lane inside one physical link, used to keep traffic classes apart.
- FEC (forward error correction). Extra bits that let the receiver repair small bit errors. Corrected blocks are normal. Uncorrected blocks are a problem.
- CRC (cyclic redundancy check). A checksum that catches corrupted frames.
- DSCP (differentiated services code point). A label in the IP header that marks a packet's priority.
- PFC (priority flow control). A pause signal that stops one priority class on a link when its queue is full.
- ECN (explicit congestion notification). A mark that a switch places on a packet when its queue grows. It tells the sender to slow down early.
- DCQCN (data center quantized congestion notification). The sender-side rule that slows traffic when it sees ECN marks, with CNP (congestion notification packet) carrying the signal back.
- Queue pair (QP). The RDMA connection object. Its states move from reset, to init, to RTR (ready to receive), to RTS (ready to send).
- GID (global identifier). The address of an RDMA port on RoCEv2 networks. GID index 3 is the RoCEv2 IPv4 entry on many systems.
- Xid. The numbered GPU error code that the NVIDIA driver writes to the kernel log.
- Straggler. A rank that runs slower than its peers and holds the others at the barrier.
- Heisenbug. A bug that changes or hides when you try to observe it.

The playbook has one rule above all others. Save the evidence before you change anything. A reset clears the counters that prove what went wrong.

### 1. The layered troubleshooting mindset and the first-10-minute protocol

A distributed training job fails with an error printed by PyTorch. It is tempting to start where the error was printed, but that habit can waste hours of cluster time. The error is the place where the failure became visible, not where it started. Troubleshooting an AI fabric goes faster when you follow the packet and DMA path from the lowest layer you have not yet proven, and then work upward.

#### 1.1 Core axioms of AI fabric incident response

Imagine an on-call engineer who is handed a fresh alert at two in the morning. Five ideas guide almost every production incident on a multi-rail GPU cluster. Keep them in mind before you touch anything.

1. Find the first broken layer, not the last layer that complained. An NCCL timeout is usually the final domino to fall after a lower-layer fault. If a cable is throwing CRC errors, raising the PyTorch process-group timeout only makes a thousand GPUs spend idle time.
2. A basic reachability check is not a performance or RDMA test. On InfiniBand, an active port state does not prove four-lane width, full signaling rate or clean symbol error counters. On RoCEv2 Ethernet, a standard `ping` never creates a queue pair, never registers memory and never tests jumbo frames.
3. Host-memory RDMA and GPU-memory RDMA test different hardware paths inside the server. A clean host-to-host `ib_write_bw` run proves that the NICs, cables and switches work. It says nothing about GPUDirect RDMA or PCIe locality. If host-memory RDMA fails, the fault lies below GPUDirect RDMA and NCCL.
4. A pairwise test checks a single path, but a collective loads the whole switching topology at once. Two nodes can pass pairwise GPU RDMA tests at line rate while a multi-node AllReduce degrades by half. Synchronized collective traffic exposes spine oversubscription, hash polarization, adaptive-routing misconfiguration and single-rank stragglers.
5. Save counter deltas before you reset any port, NIC or server. Clearing switch counters with `perfquery -R` or rebooting a node erases accumulated symbol errors, pause counts and kernel Xid precursor chains. Capture a baseline and a follow-up snapshot, so you can compute the exact change over a known time window.

Think of the counters as a diary kept by the hardware. Each entry is a running total, and the story lives in the difference between entries. A reset tears out every page at once, and the next reader sees only blank paper.

#### 1.2 The first-10-minute incident protocol and evidence bundle

In the first ten minutes of an outage, rushed engineers often destroy the evidence they need. Ad-hoc changes to congestion thresholds, or automated job-restart loops, overwrite logs and reset hardware counters before anyone reads them. Without a structured intake, teams trade vague complaints while the faulty cable or degraded GPU stays hidden.

A short, disciplined intake turns a chaotic outage into a deterministic investigation. Assign one person to keep notes, one to collect the evidence bundle, and one to talk to the job owner. Work through these four steps in order.

1. Freeze destructive retries. Pause automated job-resubmission loops, and forbid ad-hoc edits to PFC, ECN or NCCL timeout settings.
2. Define the symptom so precisely that someone could prove it wrong. Record the exact rail, rack scope, bandwidth drop percentage and maintenance timestamp.
3. Tie every counter observation to a stable hardware identity: the host name, NIC device, rail index, cable serial and job ranks. An InfiniBand GUID is a permanent hardware identity. A LID is a mutable address that the Subnet Manager reassigns.
4. Capture the read-only evidence bundle on both the affected path and an equivalent known-good peer path, so you can compare them side by side.

Anchor every observation to the identity that will not move. When a LID changes after a fabric sweep, a note that says port 12 had errors becomes wrong, while a note that says the port with this GUID had errors stays correct. The same rule applies on RoCEv2, where the host name, the NIC device name and the rail index together identify the path.

```text
Example incident scope and hardware identity anchor
-----------------------------------------------------------------------------------------------
Vague statement     "InfiniBand / RoCE is slow after maintenance."
Precise statement   "Cross-rack AllReduce busbw on rail 1 fell by 35% after switch maintenance
                     at 14:32:15 UTC, while same-rack traffic and rail 0 remain at baseline."
Hardware anchor     Peer: rack14-node07, NIC mlx5_1, rail 1, switch port swp17,
                    cable: DAC-2m, serial ABC123, job: training-run-4471, ranks 48-55
Identity rule       Port GUID (0x08c0eb0300f1a2c3) = stable hardware identity
                    Base LID (12) = mutable runtime forwarding address assigned by SM
-----------------------------------------------------------------------------------------------
```

The precise version also protects the team from arguing about what happened. When everyone can see the same rail, the same time window and the same drop, the conversation moves from opinions to checks. A timestamp in UTC is especially useful, because the switch logs, the host logs and the job logs can then be lined up without guesswork.

| Evidence layer | InfiniBand artifacts to preserve | RoCEv2 and AI Ethernet artifacts to preserve | Host, GPU and collective artifacts to preserve |
|---|---|---|---|
| **1. Physical and link** | `ibstat`, `iblinkinfo`, `perfquery` (`SymbolErrorCounter`, `LinkDownedCounter`, `PortRcvErrors`) | `ethtool <netdev>`, `ethtool -S` (`fec_corrected_blocks`, `fec_uncorrected_blocks`, `rx_crc_errors`), optic temperature and DOM | `lspci -vvv` (`LnkCap` vs `LnkSta` speed and width), `dcgmi dmon` (`PCIE_REPLAY_COUNTER`), `dcgmi nvlink -e` |
| **2. Control plane and L3** | `sminfo` (master SM LID, priority, `activity count`), OpenSM or UFM sweep logs | `ip -br link`, `ip -br addr`, `ip route get <peer-ip>`, end-to-end MTU (`9000`) | `dmesg -T` (Xid codes, DMAR or IOMMU faults, PCIe link down-training) |
| **3. Routing, QoS and isolation** | `ibroute` switch LFT tables, P_Key tables, SL-to-VL mapping, `PortXmitWait` deltas | `mlnx_qos`, DSCP trust (`26` or ToS `106` to priority `3`), `rx_ecn_marked_prio3`, `rx_pfc_prio3`, `tx_pfc_prio3` | `nvidia-smi topo -m` (`NV#`, `PIX`, `PXB`, `PHB`, `SYS`), MIG mode status, `setpci` ACS state |
| **4. Transport and endpoint** | `ibv_devices`, `ibv_devinfo -v` (`fw_ver`, `max_qp: 262144`, `max_qp_wr: 32768`), `ib_write_bw`, `ib_write_lat` | `rdma link show`, `show_gids` (GID index `3` for RoCEv2), `ib_write_bw -d mlx5_X` completion status (RTR and RTS) | `lsmod` (`nvidia_peermem` or dma-buf), `nvidia-smi -q` (BAR1 memory usage, clocks, power, throttle reasons) |
| **5. Collective and application** | `all_reduce_perf` per-rail and cross-rack scaling matrix | `all_reduce_perf` with `NCCL_IB_GID_INDEX` and `NCCL_IB_TC` | `NCCL_DEBUG=INFO` (`NCCL_DEBUG_SUBSYS=COLL,GRAPH`), `ncclras`, per-rank iteration and dataloader timings |

Use the table as a checklist. Each row is one layer, and each cell lists what to save before you change that layer. Collect the whole bundle first, and only then decide what to change.

### 2. InfiniBand production troubleshooting playbook (7-gate decision tree)

Suppose an InfiniBand training job hangs halfway through a collective, or one that starts slowly and never recovers. Guessing at software flags wastes hours in that moment. A better approach is a strict bottom-up sequence. Check the physical signal, the Subnet Manager, routing, host RDMA, GPUDirect RDMA, fabric congestion and rank health, in that order. Do not move to the next gate until the current one passes with concrete counter evidence. Each gate assumes the gates below it already passed.

```mermaid
flowchart TD
    S["Symptom: job hang / slow collective"] --> G1{"Gate 1: Physical<br/>ibstat LinkUp, 400G 4x,<br/>SymbolError delta = 0?"}
    G1 -->|"No"| F1["STOP: fix cable / optic / port<br/>do not tune NCCL or QoS"]
    G1 -->|"Yes"| G2{"Gate 2: Subnet Manager<br/>State Active, Base lid > 0,<br/>sminfo 1 master SM?"}
    G2 -->|"No"| F2["STOP: fix OpenSM / UFM<br/>check sweep and SM reachability"]
    G2 -->|"Yes"| G3{"Gate 3: Route and P_Key<br/>P_Key matches both ends,<br/>ibroute valid, no loop?"}
    G3 -->|"No"| F3["STOP: fix partition / LFT<br/>enforce loop-free routing"]
    G3 -->|"Yes"| G4{"Gate 4: Host RDMA<br/>ib_write_bw and ib_write_lat<br/>p99.9 match baseline?"}
    G4 -->|"No"| F4["STOP: fix RDMA transport<br/>check NUMA, QPs, PCIe"]
    G4 -->|"Yes"| G5{"Gate 5: GPUDirect RDMA<br/>ib_write_bw --use_cuda and<br/>topo PIX or PXB healthy?"}
    G5 -->|"No"| F5["STOP: fix GDR / locality<br/>check peermem, ACS, BAR1"]
    G5 -->|"Yes"| G6{"Gate 6: Collective and fabric<br/>all_reduce_perf scales,<br/>PortXmitWait normal?"}
    G6 -->|"No"| F6["STOP: fix fabric congestion<br/>rebalance routes or placement"]
    G6 -->|"Yes"| G7["Gate 7: Application and straggler<br/>check NCCL opCount, Xid,<br/>thermal, CPU dataloader"]
```

Read the flowchart from the top. Each diamond is a gate, and each stop box names the one thing to fix before you go on. The table below gives the same gates in more detail.

| Gate | Primary diagnostic tool | Pass condition (baseline) | Divergence signature | Immediate action |
|---|---|---|---|---|
| **Gate 1: Physical** | `ibstat`, `iblinkinfo`, `perfquery` | `Physical state: LinkUp`, `Rate: 400` (`4x`), `SymbolErrorCounter` and `LinkDownedCounter` delta `= 0` | `Polling` or `Disabled`, `Rate: 200` or `100` (`1x` or `2x`), or rising symbol or CRC errors | Replace or re-seat the damaged cable or transceiver; never mask it with higher timeouts |
| **Gate 2: Subnet Manager** | `ibstat`, `sminfo` | `State: Active`, `Base lid > 0` (`12`), `SM lid: 1`, one `SMINFO_MASTER` with a climbing `activity count` | `Physical state: LinkUp` with `State: Initializing` and `Base lid: 0`; `sminfo` timeout or two masters | Restore a single authoritative OpenSM or UFM master and verify sweep completion |
| **Gate 3: Route and P_Key** | `smpquery pkeys`, `ibroute`, `ibtracert` | Compatible P_Key (`0xffff`) on both ports, valid LFT egress port, acyclic credit graph | QP fails to transition or hangs; incompatible P_Key or cyclic credit loop | Align the P_Key partition policy and the switch routing engine (`updn`, `ftree`, `dfp`) |
| **Gate 4: Host RDMA** | `ib_write_bw`, `ib_write_lat` | Line-rate host bandwidth (about `392 Gbps` on `400G`), `2 B` `p99.9` latency about `1.98 us` | Low host bandwidth or a `p99.9` tail spike (`5.77 us`, about `3x` baseline) despite a normal `1.58 us` typical value | Fix `numactl` CPU and memory binding, check `max_qp` (`262144`), inspect switch hop waits |
| **Gate 5: GPUDirect** | `ib_write_bw --use_cuda`, `nvidia-smi topo -m` | GPU RDMA matches host RDMA (about `390+ Gbps`); GPU-NIC pair is `PIX` or `PXB` | Host RDMA at `392 Gbps` but GPU RDMA at about `50 Gbps` (`6.25 GB/s`); `SYS` or `PHB` path | Load `nvidia-peermem` or dma-buf, disable PCIe ACS (`ECAP_ACS+0x6.w=0000`), enable Large BAR1 |
| **Gate 6: Collective** | `all_reduce_perf`, `perfquery` | Multi-node `busbw` matches baseline across all rails; balanced spine utilization | Pairwise tests pass, but AllReduce drops `35%` or more; `PortXmitWait` high with `0` `SymbolErrorCounter` | Trace the `PortXmitWait` gradient toward the congested cut or receiver; enable adaptive routing or fix placement |
| **Gate 7: App and rank** | `NCCL_DEBUG=INFO`, `ncclras`, `dmesg`, `dcgmi` | All ranks advance `opCount` in step; SM utilization `>= 90%`; `0` Xid errors | Rank `3` stuck at `opCount 4820` while ranks `0–2` wait at `4821`; or divergent collective calls | Inspect the lagging rank for Xid, thermal slowdown or a slow CPU dataloader (`47.31 s` batch fetch) |

Use the table as a lookup during a live incident. The first column names the gate, and the last column gives the first action to take when that gate fails.

#### 2.1 Gate 1 versus Gate 2: port down, state initializing and reduced width

Engineers often waste time swapping clean fiber cables when an InfiniBand port is actually waiting on the Subnet Manager. The reverse mistake is just as common. Simple up-or-down monitoring stays green when a damaged optical lane forces a port to negotiate at half or quarter width. Separating physical negotiation from Subnet Manager admission prevents both mistakes. Physical negotiation is the link coming up at the electrical level. Subnet Manager admission is the fabric's own permission for the port to take part in traffic.

In `ibstat`, the physical port state and the logical port state report two separate checkpoints. On a healthy NDR port, `Physical state: LinkUp` and `State: Active` show up together, at full rate and four-lane width. NDR is the 400 Gb/s InfiniBand generation used in this chapter.

A Gate 1 width problem is easy to miss. A damaged lane forces the port to negotiate `State: Active` at `Rate: 200` or `Rate: 100`. If you watch only the state, the monitor stays green, while every collective on that rail runs throttled. Read the rate and width alongside the state, every time.

If you see a Gate 2 failure, `ibstat` shows `Physical state: LinkUp` next to `State: Initializing` and `Base lid: 0`. Layer 1 signaling has already succeeded, so touching cables or transceivers is wasted effort. Run `sminfo` to confirm that exactly one authoritative `SMINFO_MASTER` exists and that its `activity count` climbs on each sweep. Also verify that the partition policy allows the port.

```text
Reference InfiniBand HCA and port inventory (ConnectX-7 NDR 400G)
-----------------------------------------------------------------------------------------------
Tool / check           Verified baseline attributes
-----------------------------------------------------------------------------------------------
ibv_devinfo -v         hca_id: mlx5_0, board_id / CA type: MT4129 (ConnectX-7),
                       fw_ver: 28.39.2048, vendor_id: 0x02c9, node_guid: 08c0:eb03:00f1:a2c3,
                       max_qp: 262144, max_qp_wr: 32768, max_sge: 30
ibstat (healthy)       State: Active, Physical state: LinkUp, Rate: 400 (4x NDR),
                       Base lid: 12, LMC: 0, SM lid: 1, Capability mask: 0x2651e848,
                       Port GUID: 0x08c0eb0300f1a2c3
ibstat (Gate 1 fault)  Physical state: Polling / Disabled, OR State: Active with Rate: 200 / 100
                       (down-trained to 2x or 1x width because of a bad lane)
ibstat (Gate 2 fault)  Physical state: LinkUp, State: Initializing, Base lid: 0
                       (Layer 1 up, but OpenSM / UFM has not swept and admitted the port)
-----------------------------------------------------------------------------------------------
```

Compare the healthy row with the two fault rows. The physical and logical fields tell you which gate failed. Physical trouble shows up in the first field, and admission trouble shows up in the second, so the two rows point to two different fixes.

If you are new to InfiniBand, picture a port as a door with two locks. The physical lock is the cable and the optics. The logical lock is the fabric's permission to let traffic through. A port can have its physical lock open and still be waiting for the logical lock, and that is the situation the Gate 2 row describes.

#### 2.2 Gate 4: reading `ib_write_lat` tail percentiles instead of averages

A path can pass a bandwidth check and still stall a large training run. Averages are the trap here. Synchronous collectives across hundreds of GPUs run at the speed of the slowest completion, so tail latency sets the step time. If you look only at typical or average latency in `ib_write_lat`, you miss these intermittent micro-stalls. For example, the degraded path below reports a typical latency of 1.58 us, which looks healthy on its own.

Both runs send a two-byte RDMA write over one thousand iterations. An RDMA write is one machine writing directly into another machine's memory, with no receiver code running in the middle.

```text
# Baseline captured during qualification (2 bytes, 1000 iterations):
 #bytes #iterations    t_min[usec]    t_max[usec]  t_typical[usec]    t_avg[usec]    99% percentile[usec]   99.9% percentile[usec]
 2       1000           1.41           2.03         1.55              1.56            1.71                    1.98

# Degraded path during incident:
 2       1000           1.42           6.81         1.58              1.61            2.90                    5.77
```

The typical and average latency on the degraded path look almost the same as the baseline. This is why a single latency number can give a false sense of safety. Imagine a bus route where most buses arrive on time, but one in a hundred arrives twenty minutes late. The average wait looks fine, yet a commuter who needs to catch a connecting train has a bad morning. A collective behaves like that commuter. The 99th and 99.9th percentiles climb to nearly three times the baseline tail, which points to severe micro-stalls. When the tail spikes while the median stays flat, check NUMA CPU pinning, PCIe replay counters and switch hop wait counters.

#### 2.3 Gate 1 versus Gate 6: distinguishing a bad cable from fabric congestion

You will hear the same complaint whether the cable is marginal or the fabric is congested. Throughput drops under load. Replacing optics on a congested spine wastes hardware, and tuning routing tables on a dirty fiber never fixes bit errors. Comparing the physical error deltas with the wait-counter deltas in `perfquery` separates the two cases quickly. A delta is the change in a counter over a fixed window, so you compare two snapshots taken a known time apart.

| Counter family (`perfquery` delta) | Case A: physical link fault (Gate 1) | Case B: congestion without errors (Gate 6) | Case C: credit loop or deadlock (Gate 3 or 6) |
|---|---|---|---|
| `SymbolErrorCounter` or `PortRcvErrors` | **Rising (`> 0`)** | **Flat (`0`)** | **Flat (`0`)** |
| `LinkDownedCounter` or `LinkRecovers` | **Rising (`> 0`)** or intermittent | **Flat (`0`)** | **Flat (`0`)** |
| `PortXmitWait` | Low, or secondary to link recovery | **Elevated (`>> 0`)** along the path to the hot cut or receiver | **Pinned at maximum** in a closed cycle of switch hops |
| `PortXmitDiscards` | May rise during link-down events | `0` (unless the head-of-line timeout expires) | Rises when the switch stall timeout discards stuck packets |
| **Root cause and correct fix** | Defective optic, dirty fiber or loose DAC: **clean or replace the physical media** | Incast, route polarization or an oversubscribed cut: **rebalance routes, enable adaptive routing or adjust placement** | Cyclic buffer dependency across VL buffers: **switch to a loop-free routing engine (`updn`, `ftree` or `dfp`)** |

Take the two snapshots, subtract the earlier from the later, and write the change next to each counter. Then ask which family moved. If the error family moved, the cable or optic is the suspect, and the job should be drained from that link. If only the wait family moved, the traffic is crowding a path that is physically fine. Case C is the one that surprises people, because the wait counter keeps climbing even though the physical link is clean. That pattern means the fabric is holding traffic in a loop, and changing the optics would change nothing.

### 3. RoCEv2 and AI Ethernet production troubleshooting playbook (6-gate decision tree)

An AI Ethernet fabric runs RoCEv2 over UDP port 4791. The RDMA transport runs directly inside the ConnectX NIC hardware. Standard Linux tools such as `tcpdump`, `ping` and `traceroute` see only kernel control packets, so they miss the hardware queue pair completions. Operators therefore follow a six-gate decision tree, starting from the physical FEC blocks and ending at the collective ranks. The tree is built this way because a fault low in the stack, such as a bad cable, can look like a fault high in the stack, such as a slow job.

```mermaid
flowchart TD
    S["Symptom: RoCE slow / collective timeout"] --> E1{"Gate 1: Physical and FEC<br/>Link 400G full, fec_uncorrected = 0,<br/>rx_crc_errors delta = 0?"}
    E1 -->|"No"| R1["STOP: fix optic / DAC cable<br/>CRC drops cause RDMA retries<br/>that inflate ECN secondarily"]
    E1 -->|"Yes"| E2{"Gate 2: L3 IP and MTU<br/>ip route get uses right rail,<br/>MTU 9000 every hop?"}
    E2 -->|"No"| R2["STOP: fix route / MTU 9000<br/>64B ping passes on MTU 1500<br/>while 4KB RoCE frames drop"]
    E2 -->|"Yes"| E3{"Gate 3: RoCE GID and QP<br/>GID[3] RoCEv2 matches IP,<br/>QP modifies to RTR and RTS?"}
    E3 -->|"No"| R3["STOP: fix GID / NIC selection<br/>eliminate RETRY_EXC_ERR and<br/>RTR setup failures"]
    E3 -->|"Yes"| E4{"Gate 4: QoS and trust<br/>DSCP 26 (TC 106) lands in<br/>lossless priority 3 queue?"}
    E4 -->|"No"| R4["STOP: fix DSCP trust / QoS<br/>traffic is falling into<br/>lossy default queue 0"]
    E4 -->|"Yes"| E5{"Gate 5: ECN, DCQCN, PFC<br/>senders back off on ECN,<br/>no pinned PFC storm?"}
    E5 -->|"No"| R5["STOP: fix DCQCN or pause tree<br/>check CNP path and trace PFC<br/>to downstream bottleneck"]
    E5 -->|"Yes"| E6["Gate 6: Host, GPU and collective<br/>verify PIX locality, Xids,<br/>and per-rank opCounts"]
```

The flowchart runs the gates in order, and each stop box names the layer to fix first. The table gives the commands and the healthy evidence for every gate. Do not skip a gate because it looks clean at first glance.

| RoCEv2 gate | Key commands (read-only) | Healthy evidence | Failure signature |
|---|---|---|---|
| **Gate 1: Physical and FEC** | `ethtool ens1f0`, `ethtool -S ens1f0` | `Speed: 400000Mb/s`, `fec_uncorrected_blocks: 0`, `rx_crc_errors: 0` (`fec_corrected_blocks: 412` or `41200` is normal noise correction) | `fec_uncorrected_blocks: 3` that matches `rx_crc_errors: 3` exactly |
| **Gate 2: L3 IP and MTU** | `ip route get <peer>`, `ip link show`, `ping -M do -s 8972 <peer>` | Egress uses the intended rail (`ens1f0`), `mtu 9000` on both hosts and all switch ports | `ping -c 3` (64 B) passes with `0%` loss, but 9000 B jumbo frames silently drop at a `1500` MTU hop |
| **Gate 3: GID and QP state** | `rdma link show`, `show_gids`, `ibv_devinfo`, `ib_write_bw` | `state ACTIVE physical_state LINK_UP`, `GID[3]` (RoCEv2), `ib_write_bw` reaches `392 Gbps` in `2.1 s` with `0` retries | `Failed to modify QP to RTR`, or the wrong device (`mlx5_1` instead of `mlx5_0`) drops bandwidth from `392 Gbps` to `156 Gbps` with `24` `RETRY_EXC_ERR` completions (`8.2 s`) |
| **Gate 4: QoS and trust** | `mlnx_qos -i ens1f0`, `ethtool -S` (`rx_prio3_packets`, `tx_prio3_packets`) | `NCCL_IB_TC=106` (DSCP `26`) maps to lossless priority `3`; `rx_prio3_packets` and `tx_prio3_packets` climb with load | `prio3_packets` delta `= 0` under load; the switch ingress port rewrites DSCP to `0` (lossy queue `0`) |
| **Gate 5: ECN, DCQCN, PFC** | `ethtool -S` (`rx_ecn_marked_prio3`, `rx_pfc_prio3`, `tx_pfc_prio3`) | Bounded contention (two senders on `400G`): `rx_ecn_marked_prio3: 47829`, `rx_pfc_prio3: 412`, `tx_pfc_prio3: 14`, senders pace smoothly to `89.2 Gbps` and `87.1 Gbps` | ECN marks rise while senders stay at full rate (DCQCN or CNP broken), or PFC pause duration pins the queue at `100%` |
| **Gate 6: Host, GPU and app** | `nvidia-smi topo -m`, `ib_write_bw --use_cuda`, `all_reduce_perf` | `GPU0`-`NIC0` is `PIX`, `GPU1`-`NIC1` is `PIX`; per-rail AllReduce is balanced | `GPU0`-`NIC1` is `SYS` (a cross-NUMA hop), or a single straggler rank stalls the collective |

Keep the healthy-evidence column beside the live output. A gate passes only when the live counters match it. If a counter is missing from the output, treat that gate as not yet proven, not as passed.

#### 3.1 Gate 1 trap: how physical CRC errors look like an ECN congestion problem

If you jump straight to QoS counters when cross-rack RoCEv2 throughput fluctuates and you see rising ECN marks on a switch port, you may miss the real cause. Skip Gate 1 and tune ECN thresholds, and you can spend hours chasing a phantom congestion problem. Uncorrectable bit errors on a degraded cable often trigger those ECN marks indirectly, through RDMA transport retries. The ECN marks are real, but they are a symptom, and the cable is the cause.

Examine the counter snapshot from switch port `swp17`, connected to `rack14-node07` on rail 1:

```text
$ ethtool -S swp17 | egrep "fec_corrected|fec_uncorrected|rx_crc_errors"
     fec_corrected_blocks:    41200        <- normal at 400G; RS-FEC correcting routine signal noise
     fec_uncorrected_blocks:  3            <- nonzero: 3 codewords exceeded FEC correction capability
     rx_crc_errors:           3            <- matches fec_uncorrected_blocks (3 corrupted frames dropped)
```

The three uncorrectable blocks match the three CRC errors, so the cable is dropping frames. The 41200 corrected blocks are routine noise at 400G, and they are not the problem. When those three corrupted frames fail the receiver CRC check and get dropped, the ConnectX RDMA transport detects sequence gaps. The NIC then retransmits the affected RDMA bursts across the same link, which spikes the offered load on the switch queue. That burst pushes queue occupancy above the ECN marking threshold and raises `rx_ecn_marked_prio3`. Replacing the faulty two-meter DAC cable fixes both the CRC drops and the secondary ECN marks. A DAC is a direct-attach copper cable, a short fixed cable with the transceivers built in, so the whole cable is the part to replace.

#### 3.2 Gate 2 and Gate 3: why `ping` works while RoCEv2 fails (RTR and `RETRY_EXC_ERR`)

You may hit a common frustration during cluster bring-up. `ping` succeeds with zero packet loss, yet every RoCEv2 benchmark fails. Standard ICMP echo requests test only small kernel packets. They never exercise RDMA queue pair setup, GID tables or jumbo frames. A queue pair is the RDMA connection object, and RTR is the state it must reach before it can receive.

Two distinct failure signatures appear at Gates 2 and 3, even when Layer 1 and `ping` look clean. The first is loud. `ib_write_bw` fails at once with `Failed to modify QP to RTR`, or it hangs on the first burst. That happens when a routed hop still uses a 1500-byte MTU and drops 4096-byte RDMA frames, or when the GID index selection does not match. The second is quieter. Binding a process to the wrong NIC on a multi-rail host pushes traffic onto a misaligned subnet path. The test does not fail outright. Throughput collapses by more than half, while the NIC logs dozens of `RETRY_EXC_ERR` completions.

A simple way to spot the quiet pattern is to compare two runs that differ in one setting, the NIC they bind to. If the fast run and the slow run match on everything else, the binding is the difference, and the next step is to check which device each rank actually uses.

```text
Gate 2 and Gate 3 failure signatures (volume 09 labs 01-04)
-----------------------------------------------------------------------------------------------
Scenario 1: ping passes (0% loss), QP fails to reach RTR
  $ ping -c3 10.20.8.5 -> 3 packets transmitted, 3 received, 0% packet loss (64B ICMP)
  $ ib_write_bw -d mlx5_0 10.20.8.5
  Local address:  ... GID: 0000:0000:0000:0000:0000:ffff:0a14:040f (10.20.4.15)
  Remote address: ... GID: 0000:0000:0000:0000:0000:ffff:0a14:0805 (10.20.8.5)
  Failed to modify QP to RTR (caused by MTU 1500 hop vs MTU 9000, GID[0] vs GID[3], or UDP 4791 block)

Scenario 2: wrong rail or device selection on multi-rail host (lab 04)
  Healthy baseline (mlx5_0 on ens1f0, 10.20.4.15, GID[3] fe80::0c42:a1ff:fec8:d79b/64):
    392 Gbps in 2.1 s, 0 RETRY_EXC_ERR, rx_packets: 1024567, rx_bytes: 892481382400,
    tx_bytes: 481029120384, fec_corrected_blocks: 412, fec_uncorrected_blocks: 0
  Fault injected (mlx5_1 on ens1f1, 10.20.4.24, GID[3] fe80::0c42:a1ff:fec8:d79d/64):
    156 Gbps in 8.2 s, 24 RETRY_EXC_ERR completions, rx_ecn_marked_prio3 delta = +142
-----------------------------------------------------------------------------------------------
```

Scenario 1 teaches a habit. The ping was clean, and it still told you nothing about the transport. Name the test that matches the failure, not the test that happens to be easy to run. Scenario 2 compares the healthy device with the wrong one, and the bandwidth falls from 392 Gbps to 156 Gbps. The loud case tells you the transport never started, and the quiet case tells you the transport started on the wrong path.

#### 3.3 Gate 5: ECN and DCQCN feedback validation versus persistent PFC pause storms

When lossless RoCEv2 queues congest, you need to tell healthy DCQCN rate pacing apart from a broken feedback loop or a pause storm. Disabling PFC on a live switch during a pause storm is a serious mistake. It turns lossless pauses into massive packet drops. The pause is doing its job, and removing it removes the protection.

In a properly tuned lossless priority 3 queue, the ECN marking thresholds sit well below the PFC pause threshold. The ECN marks come first and gently slow the senders. The PFC pause comes later, as a last resort. If the order is reversed, the pauses do all the work and the senders never slow smoothly.

Under healthy, bounded contention, switches mark packets with ECN early. Receivers return CNP frames on priority 6, and senders cut their rate smoothly, with only brief transient PFC pauses and zero packet drops. If ECN marks climb quickly while senders stay pinned at full line rate, DCQCN is disabled on the NIC or the CNP packets are being dropped.

If a persistent PFC pause storm pins upstream ports at full pause duration, keep PFC enabled and trace the pause tree downstream. Follow the chain of paused ports in the direction of data flow until you reach the root congested egress port. That root port sends pauses upstream while receiving zero pauses from its downstream peer. Pauses only travel upstream, so the port that receives none is the one that started the chain.

```text
Gate 5 telemetry signatures: healthy DCQCN contention versus persistent PFC pause tree
-----------------------------------------------------------------------------------------------
1. Idle baseline vs 60-second bounded contention (2 x 400G senders to 1 receiver, lab 03)
   Idle baseline:   rx_prio3_packets: 102314,   tx_prio3_packets: 89621
   60 s load delta: rx_prio3_packets: 51234892, tx_prio3_packets: 48901234
                    rx_ecn_marked_prio3: 47829, rx_pfc_prio3: 412, tx_pfc_prio3: 14
   Paced rates:     Sender A = 89.2 Gbps, Sender B = 87.1 Gbps (about 176.3 Gbps combined, 0 drops)

2. Downstream PFC pause-tree backtrace (follow data flow to the root bottleneck port)
   Hop 1 (leafA-swp1, ingress from sender): queue occupancy 95%, tx_pfc: 9000, rx_pfc: 9200
   Hop 2 (spine1-swp8, fabric transit):     queue occupancy 96%, tx_pfc: 9200, rx_pfc: 9500
   Hop 3 (leafB-swp17, egress to receiver): queue occupancy 98% (or 99.0%), tx_pfc: 9500, rx_pfc: 0
   Root cause port: leafB-swp17 (sending 9500 pauses upstream while receiving 0 from its peer)
-----------------------------------------------------------------------------------------------
```

The idle baseline shows what normal looks like. The load delta shows whether the link stays calm under heavy traffic. The pause tree shows where the pressure starts. In the bounded contention run, the two paced senders add up to 176.3 Gbps with zero drops. In the pause tree, `leafB-swp17` is the root cause, because it sends pauses while receiving none from its peer.

When a pause storm appears, trace the chain to its root port before you change any setting. A root port can be a receiver that is too slow, a link that has lost a lane, or a sender that is pushing more than its share. Each cause has a different fix, and only the trace tells you which one applies.

### 4. Host, PCIe, DMA engine, NVLink and Xid hardware triage

After every network gate has passed, a training run can still crash or stall. The fault now most likely lives inside the server hardware. A GPU that falls off the PCIe bus, an NVLink lane that silently degrades to PCIe, or a down-trained PCIe slot will halt every rank in the collective. You need a fast hardware triage workflow. It has to separate recoverable application faults from hardware failures that call for an immediate node drain and an RMA. An RMA is a return merchandise authorization, the vendor process for replacing faulty hardware.

Hardware faults are harder to spot than network faults because the server keeps answering. The GPU still responds to a query, the process still holds its memory, and the logs fill with messages that look routine.

#### 4.1 The three-tier Xid triage matrix and precursor chains

When a GPU crashes, it often prints several Xid messages in the kernel log. An Xid is the numbered error code that the NVIDIA driver writes when the GPU reports a fault. Operators tend to react to the last line and miss the real cause. Free-text error strings also vary across driver releases, so triaging by text can lead to unnecessary RMAs or missed memory corruption. Classify each fault by its numeric Xid code instead. A number is the same on every driver release, which is why it is the safer thing to match.

| Xid code | Operational tier | Official meaning | Typical root cause | Immediate operator action |
|---|---|---|---|---|
| **`45`** | **Tier 1** (informational, self-healing) | Preemptive cleanup, due to previous errors | Driver cleaned up a context after an earlier fault; **never a root cause by itself** | Inspect `dmesg -T` for the Xid code that fired **immediately before Xid `45`** |
| **`63`** | **Tier 1** (informational, self-healing) | ECC page retirement or row remapping recording event | GPU recorded an HBM address for retirement or remap after a correctable ECC event | Keep running; log and track the trailing `7`-day frequency |
| **`92`** | **Tier 1** (precursor warning) | High single-bit ECC error rate | Elevated correctable (`SBE`) bit-flip rate in HBM, a precursor to an uncorrectable fault | Keep running for now; chart the `DCGM_FI_DEV_ECC_SBE_AGG_TOTAL` slope and schedule a preventive RMA if it accelerates |
| **`13`** | **Tier 2** (process or app recoverable) | Graphics engine exception | Illegal instruction or out-of-bounds address in a user CUDA kernel | Restart the job or process; escalate to hardware only if the **same GPU** repeats Xid `13` across **unrelated applications** |
| **`31`** | **Tier 2** (process or app recoverable) | GPU memory page fault | Invalid GPU virtual address access by the app, or a DMA engine or power glitch if paired with PCIe errors | Check the app code first; if it recurs alongside DCGM DMA or PCIe errors (`> 10/sec`), reset the GPU (`--gpu-reset`) and rescan PCIe |
| **`32`** | **Tier 2** (process or app recoverable) | Invalid or corrupted push buffer stream | Command stream corruption between host and GPU over PCIe | Restart the process; if paired with PCIe replay counter growth, audit the PCIe slot and link |
| **`43`** | **Tier 2** (process or app recoverable) | GPU stopped processing | GPU command processor hung, often downstream of a prior Xid | Reset the GPU and inspect `dmesg` for the preceding Xid |
| **`94`** | **Tier 2** (process or app recoverable) | Contained ECC error | Uncorrectable HBM ECC error **contained to a single process**; the GPU remains on the PCIe bus | Restart the affected application, reset the GPU at the next maintenance window, and monitor ECC and row-remap counters |
| **`48`** | **Tier 3** (unrecoverable GPU fault) | Double-bit ECC error (uncorrectable) | Uncorrectable double-bit HBM memory error | **Cordon and drain the node immediately**; flag job output from the window as suspect; retire or RMA the GPU |
| **`61`** | **Tier 3** (unrecoverable GPU fault) | Internal micro-controller breakpoint or warning | GPU Falcon or GSP firmware-level breakpoint fault | **Cordon and drain the node immediately**; escalate to hardware RMA |
| **`62`** | **Tier 3** (unrecoverable GPU fault) | Internal micro-controller halt | GPU embedded controller halted | **Cordon and drain the node immediately**; escalate to hardware RMA |
| **`64`** | **Tier 3** (unrecoverable GPU fault) | ECC page retirement or row remapping failure | Hardware row remapper exhausted or failed to commit a remap | **Cordon and drain the node immediately**; escalate to hardware RMA |
| **`79`** | **Tier 3** (unrecoverable bus fault) | GPU has fallen off the bus | Electrical PCIe link loss or power brownout; the GPU disappears from `lspci` | **Cordon and drain the node**; attempt a soft PCIe `remove` and `rescan` or a power-cable reseat; RMA if it persists |
| **`95`** | **Tier 3** (unrecoverable GPU fault) | Uncontained ECC error | Uncorrectable ECC error that the hardware could not contain; memory corruption risk | **Cordon and drain the node immediately**; invalidate training checkpoints written during the fault window |
| **`74`** | **Link triage (NVLink)** | NVLink error (`fatal error detected on link N`) | Physical NVLink transceiver, baseboard trace or NVSwitch lane failure | Run `nvidia-smi topo -m` and `dcgmi nvlink -e` on both peer GPUs; reset the GPU or RMA the faulty transceiver side |

Read the table by tier. Tier 1 codes are mostly informational, Tier 2 codes can usually be recovered by restarting the process, and Tier 3 codes call for draining the node. Keep the tier list visible on the team wiki or runbook page, so the on-call engineer does not have to recall it at night. A restart on a Tier 3 node can make the damage spread to the next job. The NVLink row is its own path, and it starts with a link check rather than a restart.

If you read only the final Xid line in `dmesg -T`, you miss the cause. The kernel logs the oldest events first, so the chronological sequence shows what set off the crash:

```text
[Tue Aug  4 14:21:52 2026] NVRM: Xid (PCI:0000:0a:00): 92, pid=48213, name=python, High single-bit ECC error rate
[Tue Aug  4 14:21:58 2026] NVRM: Xid (PCI:0000:0a:00): 45, pid=48213, name=python, Preemptive cleanup, due to previous errors
[Tue Aug  4 14:22:03 2026] NVRM: Xid (PCI:0000:0a:00): 79, pid=48213, name=python, GPU has fallen off the bus.

Historical DCGM_FI_DEV_ECC_SBE_AGG_TOTAL slope (2-hour windows over 6 hours before the crash):
  Window 1: 12 SBE -> Window 2: 31 SBE -> Window 3: 58 SBE -> Window 4: 94 SBE
  Operational threshold: more than 10 to 100 SBE errors per hour triggers a proactive node drain before Xid 79
```

Xid 92 fired first, as an early warning of accelerating single-bit HBM errors. Six seconds later, the driver logged Xid 45 while it cleaned up the broken context. Five seconds after that, the GPU fell off the bus with Xid 79. Alerting on the accelerating single-bit ECC slope gives you the chance to drain the node before the job crashes. The rate of growth matters more than the total, which is why the trend is the signal to watch.

#### 4.2 Silent NVLink degradation, MIG verification and asymmetric transceiver isolation

Suppose a multi-GPU training job runs two to ten times slower than it should, yet every GPU still shows as online. That is a silent NVLink fallback. When an NVLink lane between two GPUs fails, the NVIDIA driver can reroute peer-to-peer traffic over the PCIe bus. The job does not crash, so nothing alarms. The bigger risk comes when an operator opens a hardware RMA without checking both ends of the link, because technicians then often replace the healthy victim GPU.

Work through the three steps in order, because each one rules out a cause that would make the next step misleading.

1. Check `nvidia-smi topo -m` across all GPUs on the node. If one GPU pair reports `PIX` while every other pair reports `NV12` or `NV18`, that pair has fallen back to PCIe. Read the matrix as a grid, and look for the one pair that breaks the pattern.
2. Rule out Multi-Instance GPU (MIG) mode before you open a hardware ticket. MIG mode intentionally disables NVLink peer-to-peer transfers between instances for memory isolation, so check `MIG Mode` in `nvidia-smi -q` first. A setting that is on by design should never reach the RMA queue.
3. Query the per-link NVLink error counters on both peer GPUs with `dcgmi nvlink -e`. The GPU that shows massive CRC, replay and recovery errors owns the failed transceiver. The peer that shows zero errors is a healthy passive victim.

```text
Asymmetric NVLink transceiver isolation (4-GPU A100 node, GPU2 to GPU3 fallback to PIX)
-----------------------------------------------------------------------------------------------
Step 1: Topology check (nvidia-smi topo -m)
  All other pairs = NV12 (12 NVLink 3 links at about 25 GB/s per link, about 600 GB/s bidirectional;
  degraded link = 5 GB/s; failed link = 0 Mbps). GPU2 to GPU3 reports PIX (PCIe fallback).

Step 2: Configuration check (nvidia-smi -i 2 -q | grep -A3 "MIG Mode")
  Current: Disabled (confirms PIX is a genuine link failure, not intentional MIG isolation).

Step 3: Per-GPU NVLink counter comparison and kernel log (dcgmi nvlink -e, dmesg -T)
  dmesg -T: NVRM: Xid (PCI:0000:65:00): 74 ... NVLink: fatal error detected on link 2
  GPU 2 (dcgmi nvlink -e -g 2, Link 2 status: Down):
    184,213 CRC errors | 92,104 replay errors | 12 recovery errors -> FAULTY TRANSCEIVER (RMA GPU 2)
  GPU 3 (dcgmi nvlink -e -g 3, Link 2 status: Down):
    0 CRC errors       | 0 replay errors      | 0 recovery errors  -> HEALTHY PASSIVE VICTIM
-----------------------------------------------------------------------------------------------
```

Take both readings on the same link at the same moment, because the counters keep moving. Keep both readings in the same ticket, and note the time. Open the RMA for the GPU whose counters are bad, not for the one that only reports the fallback.

#### 4.3 PCIe link down-training, DMA page faults and non-disruptive bus rescan

A PCIe slot can lose signal quality from dust, thermal expansion, riser wear or auxiliary power ripple. The GPU rarely crashes at once. Instead, the PCIe link state machine down-trains to an older generation and a narrower lane width. The link state machine is the part of the PCIe hardware that negotiates speed and width at startup and can renegotiate later. Host-to-device loading and GPUDirect RDMA throughput can then collapse by up to ninety percent, and the GPU stays online the whole time.

To confirm a down-trained link, compare `LnkCap` with `LnkSta` in `lspci -vvv`. Then check the replay counters in DCGM and read `dmesg` for IOMMU faults. LnkCap is what the slot can do, and LnkSta is what it is doing now. An IOMMU is the hardware that maps device memory addresses, and its faults show up as DMAR messages in the log.

- When a slot rated for PCIe Gen4 x16 down-trains to Gen3 x8 alongside rising PCIe replay counts, measured CUDA `bandwidthTest` throughput collapses.
- If `dmesg` logs DMAR faults where the root entry present bit is clear, audit the kernel `iommu=pt` pass-through flags and the PCIe ACS settings.
- Before you reboot an eight-GPU server, drain the node and trigger a non-disruptive Linux sysfs PCIe device remove and bus rescan.

```text
PCIe down-training and DMA triage reference (slot 0000:08:00.0)
-----------------------------------------------------------------------------------------------
Metric / check            Healthy baseline versus down-trained incident signature
-----------------------------------------------------------------------------------------------
PCIe Gen4 x16 baseline    Speed 16GT/s, width x16 (31.5 GB/s / 31.51 GB/s raw one way);
                          CUDA bandwidthTest (33554432 bytes): 20-26 GB/s (22.0 GB/s reference,
                          80% alert threshold = 17.6 GB/s)
PCIe Gen3 x16 baseline    Speed 8GT/s, width x16; CUDA bandwidthTest about 10-12 GB/s (12.0 GB/s reference)
Down-trained incident     lspci -s 08:00.0 -vvv -> LnkCap: Speed 16GT/s, Width x16 versus
                          LnkSta: Speed 8GT/s (Gen3), Width x8 (down-trained)
Replay and bandwidth      DCGM_FI_DEV_PCIE_REPLAY_COUNTER = 127; bandwidthTest = 2.3 GB/s
collapse                  (about 90% drop versus 22.0 GB/s Gen4 x16; about 80% drop versus Gen3 x16)
DMAR / IOMMU fault log    DMAR: DRHD: processing fault logged [DMA Read] Request-ID [0000:08:00.0]
                          (PASID 0x0000) Address [0xdeadbeef]
                          (Fault reason: 02, present bit in root entry is clear)
-----------------------------------------------------------------------------------------------
```

> **Metric-name note.** Newer dcgm-exporter releases (4.9.0 and later) renamed some default metrics and changed some units. For example, `DCGM_FI_DEV_GPU_UTIL` (percent) became `DCGM_FI_DEV_GPU_UTIL_RATIO` (0 to 1), and `DCGM_FI_DEV_FB_USED` (MiB) became `DCGM_FI_DEV_FB_USED_BYTES`. The metric names in this part are the older names. On a newer exporter, check the rename mapping in the GPU operations material, and change thresholds together with the unit.

Compare the two numbers with a simple ratio. The measured 2.3 GB/s sits far below the 22.0 GB/s Gen4 reference, which tells you the slot is no longer doing what it was built to do. Rescan the device, then check whether the link returns to full speed and width. If it does not come back, the slot or the riser needs physical attention, and the node stays drained.

### 5. Collective timeouts, straggler bisection and cross-layer diagnosis

When every lower gate looks clean, or when a thousand-GPU job crashes with an NCCL timeout, you have to look above the switch ports. An NCCL timeout proves only one thing. At least one rank failed to finish a collective before the timer expired. Finding the true cause means checking per-rank operation counts, bisecting the cluster and seeing past metrics that mislead at a single layer. Think of a timeout as a smoke alarm. It tells you a fire exists somewhere in the building, but not which room.

```mermaid
flowchart TD
    T["Symptom: NCCL timeout or 50% slowdown"] --> C1["Capture NCCL_DEBUG=INFO / ncclras<br/>and per-rank pre-collective timing"]
    C1 --> Q1{"How do rank opCounts<br/>behave at the stall?"}
    Q1 -->|"All ranks stuck on<br/>SAME opCount"| Net["True fabric / network stall<br/>run IB 7-gate or RoCE 6-gate<br/>and O(log2 N) node bisection"]
    Q1 -->|"Ranks stuck on DIVERGENT<br/>non-converging opCounts"| Bug["Application code deadlock<br/>rank-conditional if/else branch<br/>calling mismatched collectives"]
    Q1 -->|"1 rank lags (4820 vs 4821)<br/>while others wait"| Lag{"Check lagging rank:<br/>alive? Xid? GPU SM util?"}
    Lag -->|"Dead or Tier 2/3 Xid"| XidFix["GPU / process crash<br/>drain if Tier 3 Xid (48, 79, 95),<br/>restart from checkpoint"]
    Lag -->|"Alive, 0 Xids, SM util 2%<br/>(78.3 W, 61 C)"| Starve["Upstream CPU / storage starvation<br/>47.31 s batch fetch from 96% full<br/>disk or 187G vs 41G shard skew"]
    Lag -->|"Alive, SM util 95%+,<br/>slow kernel execution"| Throttle["Hardware slowdown on rank<br/>check throttle bitmask (85 C thermal,<br/>PSU power brake, DVFS, NVLink PIX)"]
```

A helpful picture is a relay race. Every runner must hand the baton on before the next one can start. If every runner stopped at the same handoff, the track itself has a problem. If only one runner stopped, the trouble is in that runner's leg. The operation counts tell you which picture you are looking at.

| NCCL timeout or slowdown class | `NCCL_DEBUG=INFO` or `ncclras` signature | Lagging rank telemetry (`nvidia-smi` or `dmesg`) | True root cause | Correct remediation |
|---|---|---|---|---|
| **1. Upstream starved rank (straggler)** | Ranks `0–2` reach `opCount 4821` (`count 268435456`); `rank 3` stuck at `opCount 4820` | Process alive, `0` Xids, SM util `2%`, `61 °C`, `78.3 W`; batch fetch takes `47.31 s` | Storage volume `/data` at `96%` (`480G / 500G`) or uneven data sharding (`187G` on `shard-3` versus `41G` on `shard-0`, about `4.5x` skew) | Rebalance dataset shards (`DistributedSampler`), clean `/data/tmp`, add `DataLoader` prefetching |
| **2. Hardware-throttled straggler rank** | The lagging rank reaches collectives `5–10x` slower (`1250.5 ms` versus `125.3 ms`, a `10.02x` ratio) | SM util `95%+`, temperature `85 °C` (max `87 °C`), clock drops `1980 MHz -> 1200 MHz` (`HW Thermal Slowdown: Active`), or `HW Power Brake` | Seized fan (`0 RPM`), clogged liquid loop (`0.93 °C/s` temperature rise versus `0.05–0.10 °C/s` normal), or PSU brownout (`300 W -> 200 W`) | Drain the node and service cooling or PSU, or lock clocks (`nvidia-smi -lgc 1980`) if DVFS oscillation (`1980 -> 500 -> 1980 MHz`) is the cause |
| **3. Crashed rank or fatal Xid** | The lagging rank stops logging `opCount`; peers time out waiting | `dmesg` shows Xid `79` (fell off the bus), Xid `48` or `95` (uncorrectable ECC), or Xid `74` (NVLink) | Physical GPU, bus or memory fault killed or hung the rank process | Cordon and drain the faulty node, replace it with a healthy node, and resume from the last checkpoint |
| **4. Code-level collective deadlock** | Ranks freeze permanently at **different, non-converging `opCount`s**, or with mismatched collective types | Processes alive, GPUs idle while waiting in an NCCL kernel | Conditional Python bug (`if rank == 0:` calls `all_reduce` twice while other ranks call it once) | Fix the application code so every rank runs the identical collective sequence unconditionally |
| **5. True fabric or link stall** | All ranks reach the **exact same `opCount`** and hang inside the collective | GPUs healthy; `nccl-tests` shows low `busbw` on a specific node subset | Switch port down, PFC pause storm, credit loop or a degraded `400G` optic | Isolate the bad node or nodes with an `O(log2 N)` binary search, then run the 7-gate IB or 6-gate RoCE playbook |

Match the operation counts first, because the counts are the fastest way to rule out whole families of causes.

#### 5.1 Binary-search multi-node straggler isolation

When a multi-node training cluster suffers a sudden collective slowdown, testing every server one by one takes far too long. On a 64-node cluster, linear testing needs 64 separate benchmark runs while the rest of the cluster sits idle. A binary search isolates one degraded node or link in logarithmic time. Each test removes half of the remaining suspects, so the number of tests grows very slowly as the cluster grows.

Follow these four steps to isolate the faulty node and GPU quickly.

1. Split the active node list into two equal halves, and run `all_reduce_perf` on each half separately.
2. Compare the measured bus bandwidth of each half with the healthy cluster baseline. The half with the bandwidth drop contains the degraded server or switch link.
3. Split the failing half in two again, and repeat until a single node remains.
4. Inside the isolated node, time each rank before the `dist.all_reduce` barrier, after you call `torch.cuda.synchronize()`. If you measure after `dist.all_reduce`, the barrier wait is included, and every fast GPU looks as slow as the straggler.

```text
Binary-search bisection math and pre-collective timing proof
-----------------------------------------------------------------------------------------------
1. Multi-node bisection scaling (all_reduce_perf -b 1G -e 1G -f 2 -g 8; 180.0 GB/s baseline)
   16-node cluster (node-11 degraded to 45.0 GB/s): 16 -> 8 -> 4 -> 2 -> 1 = 4 tests (saves 12 tests)
   64-node cluster (node-47 degraded to 42.0 GB/s): 64 -> 32 -> 16 -> 8 -> 4 -> 2 -> 1 = 6 tests (saves 58 tests)

2. Intra-node straggler timing (call torch.cuda.synchronize() BEFORE dist.all_reduce)
   GPU 0 pre-barrier compute: 125.3 ms (320 W, 98% SM util)
   GPU 1 pre-barrier compute: 126.1 ms (320 W, 98% SM util)
   GPU 2 pre-barrier compute: 1250.5 ms (10.02x straggler; or 40 W, 5% SM util if starved)
   GPU 3 pre-barrier compute: 124.8 ms (320 W, 98% SM util)
   Lab incident comparison:   healthy AllReduce = 12 ms versus straggler AllReduce = 125 ms
   Postmortem timeline:       10:00 normal -> 10:05 (30 ms) -> 10:10 (100 ms) -> 10:15 (300 s timeout)
-----------------------------------------------------------------------------------------------
```

Read the GPU timings as a ratio. GPU 2 takes 1250.5 ms, about ten times the 125 ms that its peers need before the barrier. That gap is the straggler, and it is the reason to measure before the barrier, not after it. If the node looks healthy on every check in section 4, do not close the ticket yet. Compare the straggler's timings with the timings from the last good run, because a slow GPU can be a new fault or an old fault that a new workload finally exposed.

#### 5.2 Cross-layer diagnosis: when metrics lie and profiler Heisenbugs

Single-layer monitoring dashboards routinely deceive operators during complex distributed training incidents. A GPU can report one hundred percent utilization while sitting idle most of the time. It can also report full memory usage when most of the pool is empty cache. Even worse, a heavyweight profiler can change the exact timing you are trying to measure. Engineers call that a profiler Heisenbug.

Four classic traps show up again and again during incident triage.

- First, `nvidia-smi` GPU utilization reports only whether at least one kernel ran during a sampling window, not how many streaming multiprocessors were active. When a slow CPU launches tiny kernels infrequently, `nvidia-smi` reads near one hundred percent while throughput collapses. Use synchronized iteration timings and `DCGM_FI_PROF_SM_ACTIVE` to expose the CPU bottleneck.
- Second, `nvidia-smi` memory usage shows the PyTorch caching allocator pool rather than live tensors. Query `torch.cuda.memory_allocated()` for real tensor usage. If an A100 reports zero memory, check `nvidia-smi mig -lgi`, because MIG mode may be enabled without any instances.
- Third, lower clock speeds automatically reduce power draw, so clock and power numbers alone cannot separate thermal throttling from power capping. Always inspect the throttle reason bitmask in `nvidia-smi -q -d PERFORMANCE`. On passively cooled server GPUs, check the chassis fans with `ipmitool` or Redfish.
- Fourth, heavyweight profilers add substantial overhead that can mask or create timing bugs. Capture an uninstrumented throughput baseline first. Then use low-overhead Python timers or DCGM daemons before you run short `nsys` traces.

```text
Cross-layer metric lies, seven-layer breakdown, Heisenbug overhead and hardware stop thresholds
-----------------------------------------------------------------------------------------------
1. The utilization lie and seven-layer synchronized iteration breakdown
   Kernel launch rate:  50 kernels/sec (CPU-bound) versus 1,000+ kernels/sec expected
   Sample throughput:   200 samples/sec observed versus 1,000 samples/sec expected (80-90% idle in nsys)
   7-layer breakdown:   data_load_cpu = 450.00 ms (60.0% of 750.00 ms reported; 62.67% of 718.00 ms sum)
                        allreduce_network = 150.00 ms (20.0%), backward_gpu = 60.00 ms (8.0%),
                        forward_gpu = 30.00 ms (4.0%), data_transfer_pcie = 10.00 ms (1.3%),
                        optimizer_gpu = 10.00 ms (1.3%), loss_gpu = 8.00 ms (1.1%)
                        Total GPU compute = 30 + 60 + 8 + 10 = 108.00 ms (14.4% of 750 ms; 15.04% of 718 ms)

2. The memory lie and the 0 MiB MIG trap
   nvidia-smi reserved cache: 35 GB / 40 GB (or 80 GB on A100-SXM4-80GB)
   torch.cuda.memory_allocated(): 10 GB live tensors (25 GB is reusable cached pool)
   0 MiB total memory reported: MIG mode enabled with 0 MIG instances created (check nvidia-smi mig -lgi)

3. Thermal versus power versus DVFS throttle bitmask (nvidia-smi -i 0 -q -d PERFORMANCE)
   Ambiguous telemetry: clock drops 1980 MHz -> 1833 MHz (or 1200 MHz or 405 MHz), power 300 W -> 250 W at 80 C
   Cooling or thermal:  HW/SW Thermal Slowdown: Active (H100 700 W TDP; 85 C throttle gives a 15-30% slowdown;
                        87 C max; 95 C critical; SXM and PCIe passive parts report Fan Speed: N/A; check ipmitool)
   Software power cap:  SW Power Cap: Active with power.limit below power.default_limit (200 W versus 300 W)
   PSU brownout:        HW Power Brake Slowdown: Active (8 x 700 W GPUs above a 6,000 W rack or PSU surge limit)
   DVFS oscillation:    1980 MHz -> 500 MHz -> 1980 MHz (30-40% swing; fix with nvidia-smi -lgc 1980 and -rgc)

4. Profiler Heisenbug overhead and actionable hardware stop rules
   Unprofiled baseline: 500 samples/sec (time.perf_counter() adds under 1% overhead)
   nvidia-smi polling:  450 samples/sec (10.0% overhead)
   nsys full profile:   250 samples/sec (50.0% overhead; keep captures to 60 s or 100 iterations)
   Thermal rise rate:   (83 C - 55 C) / 30 s = 0.9333 C/s (above the 0.20 C/s fan-fault threshold;
                        normal rise is 0.05-0.10 C/s, or 2-3 C/min)
   ECC escalation rate: 1 error at 15:00 -> 50 at 15:30 (100.0/hr) or 50 in 10 min (300.0/hr) ->
                        500 at 16:00; more than 10 errors per hour requires an immediate job stop and drain
-----------------------------------------------------------------------------------------------
```

Each numbered part of the block matches one of the traps above, and the seven-layer breakdown shows where the time actually goes. If the fingerprints agree, you can trust the conclusion. If they disagree, measure again before you change anything. Consider the throttle bitmask and the synchronized timings together before you call a GPU slow.

### Commands and configurations that matter

Treat these commands as a menu for each gate, not as a script to run from top to bottom. Pick the group that matches the gate you are on, and read each block before you paste it. Check each device name against the host in front of you. The comments say which steps reset or change state.

#### 1. Non-destructive incident evidence bundle collector

Before you reset a switch port, clear a counter or kill a stalled training job, capture a timestamped, read-only baseline. Take it on the affected node and on a healthy reference node. These commands are not tested on live hardware.

```bash
# Run on affected and reference nodes BEFORE resetting ports, clearing counters, or killing ranks (not tested on live hardware)
INCIDENT_DIR="incident-$(date -u +%Y%m%dT%H%M%SZ)-$(hostname)"
mkdir -p "${INCIDENT_DIR}"/{host,ib,roce,gpu,logs}
date --iso-8601=seconds > "${INCIDENT_DIR}/timestamp_start.txt"

# 1. Host, PCIe, NUMA and kernel logs (not tested on live hardware)
uname -a > "${INCIDENT_DIR}/host/uname.txt"
numactl --hardware > "${INCIDENT_DIR}/host/numa.txt" 2>&1
lspci -vvv > "${INCIDENT_DIR}/host/lspci_vvv.txt" 2>&1
dmesg -T | tail -500 > "${INCIDENT_DIR}/logs/dmesg_tail.txt" 2>&1

# 2. InfiniBand inventory, SM state and counter baseline t0 (not tested on live hardware)
ibv_devices > "${INCIDENT_DIR}/ib/ibv_devices.txt" 2>&1
ibv_devinfo -v > "${INCIDENT_DIR}/ib/ibv_devinfo.txt" 2>&1
ibstat > "${INCIDENT_DIR}/ib/ibstat.txt" 2>&1
sminfo > "${INCIDENT_DIR}/ib/sminfo.txt" 2>&1
perfquery -x > "${INCIDENT_DIR}/ib/perfquery_t0.txt" 2>&1

# 3. RoCEv2 and Ethernet route, GID, QoS and counter baseline t0 (not tested on live hardware)
rdma link show > "${INCIDENT_DIR}/roce/rdma_link.txt" 2>&1
ip -br link show > "${INCIDENT_DIR}/roce/ip_link.txt" 2>&1
ip -br addr show > "${INCIDENT_DIR}/roce/ip_addr.txt" 2>&1
show_gids > "${INCIDENT_DIR}/roce/show_gids.txt" 2>&1
ethtool -S ens1f0 > "${INCIDENT_DIR}/roce/ethtool_ens1f0_t0.txt" 2>&1

# 4. GPU topology, NVLink errors, ECC and throttle bitmask (not tested on live hardware)
nvidia-smi topo -m > "${INCIDENT_DIR}/gpu/topo_m.txt" 2>&1
nvidia-smi -q > "${INCIDENT_DIR}/gpu/nvidia_smi_q.txt" 2>&1
dcgmi nvlink -e > "${INCIDENT_DIR}/gpu/dcgmi_nvlink_e.txt" 2>&1
```

Run the same script on both nodes, and keep the two folders side by side so you can compare them. A folder that stays intact after the incident is the record you will hand to the vendor or the team that reviews the outage.

#### 2. InfiniBand and RoCEv2 layer-by-layer verification commands

Work through these commands in gate order, one gate at a time, so you never skip ahead. Running them out of order can make a later gate look broken when an earlier one is the real fault.

```bash
# Gate 1 and 2 (IB): verify LinkUp, Active, rate 400, Base lid > 0, and a single master SM (not tested on live hardware)
ibstat
sminfo
ibqueryerrors

# Gates 1 to 5 (RoCEv2): verify FEC and CRC, MTU 9000, GID[3], and ECN or PFC deltas (not tested on live hardware)
ethtool -S ens1f0 | egrep "fec_corrected|fec_uncorrected|rx_crc_errors|ecn_marked|pfc_prio|prio3_packets"
ip route get 10.20.8.5
ping -M do -s 8972 -c 3 10.20.8.5

# Gate 4 (host RDMA): pin to local NUMA and measure latency percentiles and bandwidth (not tested on live hardware)
numactl --cpunodebind=0 --membind=0 ib_write_lat -d mlx5_0 -i 1 -F 10.20.8.5
numactl --cpunodebind=0 --membind=0 ib_write_bw -d mlx5_0 -i 1 --report_gbits 10.20.8.5

# Gate 5 (GPUDirect RDMA) and gate 6 (multi-GPU and multi-node collectives) (not tested on live hardware)
ib_write_bw -d mlx5_0 -i 1 --use_cuda=0 --report_gbits 10.20.8.5
/opt/nccl-tests/build/all_reduce_perf -b 128M -e 1G -f 2 -g 8
```

Compare the output of each command with the baseline values in the playbook tables, and move to the next gate only after the current one passes.

#### 3. Host PCIe rescan, NVLink isolation and NCCL stalled-rank triage

These host-level commands cover three jobs. They recover a down-trained PCIe link without a reboot, isolate an asymmetric NVLink transceiver failure, and show per-rank collective operation counts.

```bash
# Check PCIe LnkCap versus LnkSta and perform a non-disruptive PCIe remove and rescan on a down-trained slot (not tested on live hardware)
lspci -s 08:00.0 -vvv | grep -A 5 "LnkCap\|LnkSta"
echo 1 > /sys/bus/pci/devices/0000:08:00.0/remove
sleep 2
echo 1 > /sys/bus/pci/rescan
sleep 2
/usr/local/cuda/extras/demo_suite/bandwidthTest --device 0

# Isolate asymmetric NVLink transceiver errors between GPU 2 and GPU 3 (not tested on live hardware)
nvidia-smi -i 2 -q | grep -A3 "MIG Mode"
dcgmi nvlink -e -g 2
dcgmi nvlink -e -g 3
dmesg -T | grep -i "xid.*74\|nvlink"

# Capture NCCL per-rank opCount progression to find the stalled or deadlocked rank (not tested on live hardware)
NCCL_DEBUG=INFO NCCL_DEBUG_SUBSYS=COLL,GRAPH python3 train.py 2>&1 | tee nccl_trace.log
grep "AllReduce" nccl_trace.log | tail -40
```

The two `echo 1` lines remove the device and rescan the bus, so drain the node first. Removing a device with jobs still running on it can take the rest of the node down with it. Check that no training processes are still attached to the GPU before you run the remove, and watch the link state afterward to confirm the result.

### How it fails

Each row pairs a symptom you might see on a live cluster with its discriminating evidence and its fix. Use the table after you have a symptom in hand. If the evidence points to a different row, believe the evidence.

| Failure mode | Observed symptom | Discriminating evidence | Root cause | Remediation |
|---|---|---|---|---|
| **1. IB port `LinkUp` but `State: Initializing`** | A collective fails to initialize on one rail; the physical LEDs are green | `ibstat` shows `Physical state: LinkUp`, `State: Initializing`, `Base lid: 0`; `sminfo` times out or shows a stale `activity count` | The physical link trained, but OpenSM or UFM has not completed a sweep or admitted the port | Restore a single authoritative master SM, verify management reachability and the P_Key policy; do not replace cables |
| **2. RoCEv2 physical CRC loss that looks like ECN congestion** | Cross-rack throughput fluctuates; `rx_ecn_marked_prio3` rises on `swp17` | `ethtool -S swp17` shows `fec_uncorrected_blocks: 3` matching `rx_crc_errors: 3` (`DAC-2m`, serial `ABC123`) | Uncorrectable physical bit errors drop frames; RDMA burst retransmissions add load and trigger secondary ECN marks | Replace the degraded DAC cable or clean the optics first; re-baseline before touching ECN or PFC |
| **3. `ping` succeeds (`0%` loss) but `ib_write_bw` fails at QP RTR** | `ping -c 3 10.20.8.5` passes; RoCEv2 verbs fail with `Failed to modify QP to RTR` or `24` `RETRY_EXC_ERR` | A switch hop has MTU `1500` instead of `9000`, or the process selected the wrong NIC or GID (`mlx5_1` at `10.20.4.24` versus `mlx5_0` at `10.20.4.15`, dropping bandwidth from `392` to `156 Gbps`) | A 64 B ICMP packet bypasses queue pair setup, GID tables and 9000 B jumbo MTU validation | Enforce MTU `9000` end to end, and bind each rank to its rail-local `mlx5_X` device and RoCEv2 GID index (`3`) |
| **4. Silent NVLink fallback to PCIe (`NV12` to `PIX`, Xid `74`)** | A 4-GPU or 8-GPU training run is `2x–10x` slower without crashing | `nvidia-smi topo -m` shows `PIX` between `GPU2` and `GPU3` (MIG disabled); `dcgmi nvlink -e -g 2` shows `184,213` CRC and `92,104` replay errors (`GPU3` has `0`); `dmesg` logs Xid `74` | The `GPU2` NVLink transceiver failed, forcing a driver P2P fallback onto PCIe | Drain the node, attempt `nvidia-smi -i 2 --gpu-reset`, and RMA `GPU2` (not `GPU3`) if `PIX` persists |
| **5. PCIe link down-training (Gen4 x16 to Gen3 x8) or Xid `79` bus drop** | Host-to-device copy slows by `80%–90%` (`2.3 GB/s` versus `22.0 GB/s`), or the GPU vanishes from `nvidia-smi` | `lspci -vvv` shows `LnkSta: Speed 8GT/s (Gen3), Width x8 (down-trained)` with `127` PCIe replays; or `dmesg` logs Xid `79` (GPU has fallen off the bus) | Loose riser or slot seating, auxiliary power sag, or a degradation chain from Xid `92` to `45` to `79` | Cordon the node, run a soft PCIe `remove` and `rescan`, check power connectors, and RMA if the link does not hold Gen4 or Gen5 x16 |
| **6. NCCL timeout from an upstream starved rank (`opCount` lag)** | The job crashes with `NCCL operation timed out` after `10–30` minutes | `NCCL_DEBUG=INFO` shows ranks `0–2` at `opCount 4821` and `rank 3` at `opCount 4820`; `rank 3` has `0` Xids, `2%` SM utilization, and a `47.31 s` batch fetch (`187G` versus `41G` shard on a `96%`-full disk) | The synchronous collective waited for `rank 3`, which was blocked in the CPU and storage data pipeline before it called AllReduce | Fix uneven dataset sharding and storage contention on `rank 3`; never mask the problem by disabling the process-group timeout |
| **7. Wrong NIC or GID chosen on a multi-rail host** | Benchmark time stretches about fourfold; bandwidth falls by more than half | `ib_write_bw` on `mlx5_1` shows `24` `RETRY_EXC_ERR` completions and `rx_ecn_marked_prio3` rising, with the physical counters clean | The rank binds to a NIC whose subnet and GID path do not match the peer | Bind each rank to its rail-local device, check `show_gids`, and rerun Gate 3 |
| **8. Congestion without errors (`PortXmitWait` high, `SymbolErrorCounter` flat)** | AllReduce drops `35%` or more while pairwise tests pass | `perfquery` shows `PortXmitWait` climbing along one path and every error counter flat | Incast or route polarization on an oversubscribed cut | Rebalance routes, enable adaptive routing, or move ranks to change placement |
| **9. Pause storm with a persistent PFC tree** | Many ports show pauses at once; throughput stalls in bursts | Traced pause chain ends at `leafB-swp17`, which sends `9500` pauses and receives `0` from its peer | A slow egress receiver at the root of the chain | Fix the root port (receiver speed, lane count or load), not PFC; keep PFC enabled |
| **10. Metric lies: `100%` utilization with a CPU-bound loader** | GPUs show `100%` utilization, but the job runs at a fraction of expected throughput | `nvidia-smi` reads `100%` while the kernel rate is `50` per second instead of `1,000+`; the seven-layer breakdown puts `60%` of the step in `data_load_cpu` | Utilization counts kernel presence, not SM occupancy, so a slow CPU launch path looks busy | Use synchronized timings and `DCGM_FI_PROF_SM_ACTIVE`, then fix the data pipeline before touching NCCL |

Row 2 and section 3.1 show the same pattern. Both show a rising ECN count, but only the CRC counters separate a bad cable from real congestion. Confirm the discriminating evidence first. Holding still for a few minutes while you collect the right counter is almost always cheaper than undoing a wrong change.

### Hands-on lab

The verification script `code/part12/ai_networking_troubleshooting_lab.py` uses only the Python standard library. The lab checks the decision logic of the playbook. It does not run the hardware commands in earlier sections, which need live multi-node switch and GPU hardware. The lab covers four domains: InfiniBand seven-gate checks (port-down detection, reduced lane width, unprogrammed SM ports, credit loops, tail-latency spikes and GPUDirect fallbacks); RoCEv2 six-gate and pause-tree checks (FEC and CRC losses, ECN inflation, MTU drops, GID mismatches, DSCP trust, DCQCN pacing and PFC root-port isolation); host Xid, NVLink and PCIe checks (precursor chains, three-tier severity actions, asymmetric transceiver isolation and PCIe Gen3 x8 math); and NCCL timeout, bisection and cross-layer checks (starved ranks, deadlocks, bisection and seven-layer breakdowns, profiler overhead, thermal and ECC stop rules).

```bash
python3 -B code/part12/ai_networking_troubleshooting_lab.py
```

The output below is what the lab printed when it was verified in the source. A passing run ends with 28 passed and 0 failed.

```text
=== Chapter 12.24 Lab: AI Networking Troubleshooting Playbook ===
  [PASS] 1. IB Gate 1 stops immediately when Physical state != LinkUp
  [PASS] 2. IB Gate 1 catches down-trained 200 Gbps (2x) port on a 400 Gbps (4x) NDR link even when State is Active
  ...
  [PASS] 27. Thermal rise (83C - 55C)/30s = 0.9333 C/s (> 0.20 C/s) and ECC rate 50/30min = 100.0/hr (> 10/hr) trigger immediate job stop and GPU drain
  [PASS] 28. Throttle bitmask separates SW Power Cap (200W < 300W default) with 1.0 ECC/hr (warning/monitor) from thermal slowdown

Summary: 28 passed, 0 failed
```

### Common first mistakes

These five mistakes look reasonable under pressure, and each one costs real time. Each one comes from a sensible goal, such as clearing a noisy dashboard or ending a slow job. The fix is to put the evidence step ahead of the change.

1. Resetting switch ports, clearing counters or rebooting servers before you capture baseline and follow-up counter deltas erases the exact evidence you need for a hardware RMA.
2. Treating an active link state or a clean `ping` test as proof of RDMA health ignores down-trained lanes, tail latency, queue pair transitions, GID indices and jumbo frames.
3. Disabling PFC during a pause storm, or raising the collective timeout to thirty minutes, causes massive packet loss or leaves a thousand GPUs idle for hours.
4. Measuring per-rank iteration time after `dist.all_reduce` hides the straggler, because every fast GPU blocks in the barrier while it waits for the slowest rank.
5. Opening an NVLink hardware RMA when `nvidia-smi topo -m` shows `PIX`, without checking MIG mode or comparing both peers in `dcgmi nvlink -e`, risks replacing a healthy GPU.

If you remember only one rule from this chapter, make it the first one: save the evidence before you change anything. Every other step depends on it. A correct diagnosis needs before-and-after counters, and a vendor RMA needs the same. Writing the evidence down as you go also helps the person who takes over the incident at shift change.

### Exercises

Work these through on paper, using only the numbers in each block. Write the answer to each question as a short line, and keep the units with each number.

1. Start with the two-byte `ib_write_lat` capture and the `ibstat` state below. Find which gate failed, and what the tail latency tells you. Compute the ratio of observed to baseline latency for `t_typical`, `t_avg`, the 99th percentile and the 99.9th percentile. Explain why checking only averages misses the fault, and why the 99.9th percentile governs AllReduce step time. On a second node pair, `ibstat` reports the state shown below. Identify the gate that failed, and state your first diagnostic command.

   ```text
   Part (a) ib_write_lat (2 bytes, 1,000 iterations on 400G NDR):
     Baseline: t_min=1.41 us, t_max=2.03 us, t_typical=1.55 us, t_avg=1.56 us, 99%=1.71 us, 99.9%=1.98 us
     Observed: t_min=1.42 us, t_max=6.81 us, t_typical=1.58 us, t_avg=1.61 us, 99%=2.90 us, 99.9%=5.77 us
   Part (b) Second node pair ibstat:
     Physical state: LinkUp | State: Initializing | Base lid: 0
   ```

2. Next, look at the switch port counter deltas and the three-hop PFC pause tree below. Work out the mechanism first, and then find the root port. Explain how three physical `fec_uncorrected_blocks` cause `rx_ecn_marked_prio3` to rise. State the correct fix. Identify the root bottleneck port of the priority 3 pause tree, and explain why it is the root.

   ```text
   Part (a) Switch port swp17 (rack14-node07, mlx5_1, rail 1, DAC-2m serial ABC123):
     fec_corrected_blocks: 41200 | fec_uncorrected_blocks: 3 | rx_crc_errors: 3 | rx_ecn_marked_prio3: 1280
   Part (b) Priority 3 pause tree across 3 hops:
     Hop 1 (leafA-swp1, from sender):  occupancy 95%, tx_pfc: 9000, rx_pfc: 9200
     Hop 2 (spine1-swp8, transit):     occupancy 96%, tx_pfc: 9200, rx_pfc: 9500
     Hop 3 (leafB-swp17, to receiver): occupancy 98%, tx_pfc: 9500, rx_pfc: 0
   ```

3. Read the kernel Xid sequence and the NVLink counter capture below. Classify each of the three Xid codes into Tier 1, Tier 2 or Tier 3. Explain the role of Xid 45. State how the single-bit ECC trend gives you time to act. Determine which GPU should be RMA'd, and explain why the peer GPU is healthy.

   ```text
   Part (a) Kernel log and DCGM SBE history:
     14:21:52 -> Xid 92 | 14:21:58 -> Xid 45 | 14:22:03 -> Xid 79
     DCGM SBE per 2-hour window: 12 -> 31 -> 58 -> 94
   Part (b) 4-GPU A100 node (MIG Mode: Disabled, PIX between GPU2 and GPU3, NV12 elsewhere):
     dcgmi nvlink -e -g 2 (Link 2 Down): 184,213 CRC errors, 92,104 replay errors (Xid 74 in dmesg)
     dcgmi nvlink -e -g 3 (Link 2 Down): 0 CRC errors, 0 replay errors
   ```

4. Examine the PCIe link telemetry for slot `0000:08:00.0` below. Calculate the percentage bandwidth loss of the measured throughput relative to the Gen4 x16 baseline, and relative to the Gen3 x16 baseline. Write the non-disruptive Linux sysfs command sequence that retrains the link without a reboot. State the pass criteria.

   ```text
   Slot 0000:08:00.0 telemetry:
     Rated capability: PCIe Gen4 x16 (16 GT/s, 31.5 GB/s raw, 22.0 GB/s bandwidthTest baseline,
                       17.6 GB/s 80% alert threshold; Gen3 x16 baseline = 12.0 GB/s)
     Observed state:   LnkSta: Speed 8GT/s (Gen3), Width x8 (down-trained)
                       DCGM replays = 127 | measured bandwidthTest = 2.3 GB/s
   ```

5. Look at the four-rank timeout telemetry and the cluster bisection parameters below. Diagnose the root cause of the collective timeout. Compute the dataset shard imbalance ratio. Compute how many subset benchmark runs binary search needs on the 64-node cluster, compare that with linear scanning, and state how many runs you save.

   ```text
   Part (a) 4-rank job timeout telemetry:
     NCCL_DEBUG=INFO: ranks 0, 1, 2 at AllReduce opCount 4821; rank 3 stuck at opCount 4820
     rank 3 status:   train.py alive, 0 Xids, 2% SM util (61 C, 78.3 W), 47.31 s batch fetch
     Storage state:   /data at 96% (480G / 500G); /data/shard-3 = 187G vs /data/shard-0 = 41G
   Part (b) 64-node cluster bisection:
     1 degraded node (node-47) pulls all_reduce_perf busbw from 180.0 GB/s down to 42.0 GB/s
   ```

6. Study the seven-stage iteration profile and the hardware degradation logs below. Compute the sum of the seven stages. Compute the share of time spent in CPU data loading compared with total GPU compute. Compute the profiler overhead percentages for both tools. Compute the temperature rise rate in degrees Celsius per second. Compute the single-bit ECC error rate per hour at 15:30. Compare each against its operational threshold.

   ```text
   Part (a) Seven-stage synchronized iteration breakdown and profiler throughput:
     data_load_cpu=450.0 ms, allreduce_network=150.0 ms, backward_gpu=60.0 ms, forward_gpu=30.0 ms,
     data_transfer_pcie=10.0 ms, optimizer_gpu=10.0 ms, loss_gpu=8.0 ms
     Throughput: 500 samples/s (unprofiled) -> 450 samples/s (nvidia-smi loop) -> 250 samples/s (nsys)
   Part (b) Thermal and ECC escalation telemetry:
     GPU 2 gpu-burn (30 s): 55 C -> 83 C (HW Thermal Slowdown: Active; threshold = 0.20 C/s)
     ECC SBE accumulation:  1 at 15:00 -> 50 at 15:30 -> 500 at 16:00 (stop threshold = 10 errors/hour)
   ```

### Interview angles

1. "An InfiniBand port shows an active state, or an Ethernet port passes `ping` with zero loss, yet the training job fails with an RDMA error. Walk through how you isolate the fault."
   Start by saying that a healthy-looking link and a passing `ping` only prove basic negotiation and kernel-level reachability. Neither one exercises RDMA. On InfiniBand, read the width and rate in `ibstat` first, because a down-trained port can still say Active. Then compare `perfquery` deltas to separate symbol errors from transmit waits. Run NUMA-pinned `ib_write_lat` next, and look at the 99.9th percentile rather than the average. Finally, confirm GPUDirect RDMA with `ib_write_bw --use_cuda` and `nvidia-smi topo -m`. On RoCEv2, a 64-byte ICMP packet never tests queue pair RTR setup, the GID index, 9000-byte jumbo frames or the priority 3 lossless queue, so a clean ping is not evidence of a working RDMA path.
2. "How do you distinguish a bad cable or transceiver from fabric congestion on both InfiniBand and RoCEv2?"
   Compare physical error deltas with queue wait or mark deltas, all measured over the same fixed window. On InfiniBand, a rising `PortXmitWait` paired with a flat `SymbolErrorCounter` and a flat `LinkDownedCounter` points to clean-link congestion. Rising symbol errors point to bad physical media. On RoCEv2, `fec_uncorrected_blocks` that match `rx_crc_errors` point to a physical fault, even when `rx_ecn_marked_prio3` climbs as a side effect of the RDMA retries that follow.
3. "A thousand-GPU training job crashes with `NCCL operation timed out`. Why is blaming the network usually wrong, and how do you find the exact culprit?"
   A synchronous collective holds all 999 healthy ranks at the barrier when one straggler never arrives, so the timeout names the whole job rather than the rank that caused it. Start with `NCCL_DEBUG=INFO` or `ncclras` to read each rank's operation count. If every rank froze on the same opCount, the collective itself stalled, which points to the fabric. If the ranks froze on different opCount values, the code took different paths, which points to a conditional Python deadlock. In the case of one rank at opCount 4820 while its peers wait at 4821, check that rank for fatal Xid codes, throttle bitmasks and a slow CPU dataloader fetch.

### Checkpoint questions (part 6.32)

<details>
<summary>**1. Why should an engineer never clear switch or NIC counters (`perfquery -R`) or reboot a node as the first step during an AI fabric incident?**</summary>

Clearing counters or rebooting wipes out evidence you cannot get back. That includes `SymbolErrorCounter`, `PortXmitWait`, `fec_uncorrected_blocks`, `rx_pfc_prio3` and the kernel Xid precursor sequence. Capture timestamped baseline and follow-up snapshots, and compute the deltas before you change anything.
</details>

<details>
<summary>**2. What does `ibstat` showing `Physical state: LinkUp`, `State: Initializing` and `Base lid: 0` prove about the InfiniBand stack?**</summary>

`Physical state: LinkUp` tells you that the physical signaling and lane negotiation between the HCA and the switch port succeeded. `State: Initializing` with `Base lid: 0` tells you that the Subnet Manager has not yet swept the fabric, assigned a LID and moved the port to Active. That points to Gate 2.
</details>

<details>
<summary>**3. Why is `State: Active` in `ibstat` insufficient proof that an InfiniBand link is healthy?**</summary>

`State: Active` confirms only that link training and Subnet Manager admission finished. A port with a damaged lane can still show `State: Active` after it negotiates down to half or quarter width. Under load, that same port can also pile up symbol errors and transmit waits.
</details>

<details>
<summary>**4. In `ib_write_lat`, how can a path with normal average latency still cause severe collective slowdowns?**</summary>

Averages smooth over short micro-stalls. Suppose the 99.9th percentile jumps to nearly three times its baseline while typical latency stays flat. The synchronous collective then waits on that slowest tail completion, even though the average still looks fine.
</details>

<details>
<summary>**5. How do `perfquery` counter deltas distinguish an InfiniBand physical cable fault from fabric congestion?**</summary>

Look at the two groups of counters. If `PortXmitWait` rises sharply while `SymbolErrorCounter`, `LinkDownedCounter` and `PortRcvErrors` stay at zero, the link is clean and the problem is congestion at Gate 6. If `SymbolErrorCounter` or `LinkDownedCounter` goes up, the cable or transceiver at Gate 1 is defective, and you repair it first.
</details>

<details>
<summary>**6. On a RoCEv2 fabric, why can `fec_uncorrected_blocks` and `rx_crc_errors` cause `rx_ecn_marked_prio3` to rise on the same port?**</summary>

Once corrupted blocks exceed what FEC can correct, the affected frames fail the CRC check and get dropped. The ConnectX RDMA transport then retransmits the lost bursts. That extra traffic pushes switch queue occupancy above the ECN threshold, so the port starts marking packets.
</details>

<details>
<summary>**7. Why does `ping` succeed with zero packet loss while `ib_write_bw` fails with `Failed to modify QP to RTR`?**</summary>

`ping` sends small 64-byte ICMP packets through the Linux kernel stack. It never registers an RDMA memory region, never moves a queue pair to RTR, and never checks RoCEv2 GID index 3. It also never rides the lossless priority 3 queue, and it never tests 9000-byte jumbo frames across routed hops.
</details>

<details>
<summary>**8. What happens when a benchmark or training rank on a multi-rail RoCEv2 node selects the wrong NIC device for its target subnet?**</summary>

The physical link and the jumbo MTU stay clean, but Gate 3 fails. Traffic leaves on a misaligned GID and subnet path. ECN marks rise, and the NIC logs repeated `RETRY_EXC_ERR` completions. The test duration stretches fourfold, and bandwidth drops by more than half.
</details>

<details>
<summary>**9. Why must ECN marking thresholds sit below the PFC pause threshold, and what is the first action during a persistent PFC storm?**</summary>

ECN has to mark packets early. That lets receivers return CNP frames, so DCQCN can slow the senders before switch buffers reach the PFC threshold. During a persistent PFC storm, leave PFC on. Trace the paused priority downstream, along the data path, until you reach the root congested egress port.
</details>

<details>
<summary>**10. If host-memory `ib_write_bw` achieves line rate on a 400G link, but `ib_write_bw --use_cuda=0` drops to one-eighth of line rate, which layer is broken?**</summary>

Line-rate host RDMA shows that cables, optics, Subnet Manager routing, QoS and NIC transport at Gates 1 through 4 are healthy. That leaves Gate 5, GPUDirect RDMA and PCIe locality. Check `nvidia-peermem` or dma-buf, disable PCIe ACS with `setpci`, verify Large BAR1, and confirm `PIX` or `PXB` NUMA locality.
</details>

<details>
<summary>**11. How does the three-tier Xid classification separate Tier 1, Tier 2 and Tier 3 GPU faults?**</summary>

Tier 1 holds codes like 45, 63 and 92. They are informational or self-healing, so the job keeps running while you track the seven-day trend. Tier 2 holds codes like 13, 31, 32, 43 and 94. They are recoverable at the process level, so you restart the job and watch for repeats. Tier 3 holds codes like 48, 61, 62, 64, 79 and 95. They are unrecoverable GPU or bus failures, and they call for an immediate node drain and a hardware RMA.
</details>

<details>
<summary>**12. In `dmesg -T`, you see Xid 92 followed six seconds later by Xid 45 and five seconds later by Xid 79. How do you interpret this sequence?**</summary>

`dmesg` prints the oldest entries first, so read from the top. Xid 92 came first, as the early warning of accelerating single-bit ECC errors. Xid 45 followed, when the driver cleaned up the context. Xid 79 was the terminal Tier 3 failure, when the GPU fell off the PCIe bus.
</details>

<details>
<summary>**13. `nvidia-smi topo -m` shows `PIX` instead of `NV12` between two GPUs. What check must you run before suspecting broken hardware, and how do you isolate which GPU failed?**</summary>

Start by checking whether MIG mode is on, using `nvidia-smi -q`. MIG mode turns off NVLink peer-to-peer transfers between instances on purpose. Once you confirm MIG is off, run `dcgmi nvlink -e` on both GPUs. The GPU with massive CRC and replay errors, alongside Xid 74, owns the defective transceiver. The peer with zero errors is the healthy victim.
</details>

<details>
<summary>**14. What causes CUDA `bandwidthTest` throughput on a PCIe Gen4 x16 GPU to drop by ninety percent, and how do you recover it without a host reboot?**</summary>

Electrical errors and PCIe replays make the link state machine down-train from Gen4 x16 to Gen3 x8. You can see that in `lspci -vvv`. Drain the workloads from the GPU, then trigger a non-disruptive sysfs PCIe remove and bus rescan. Finally, check that `LnkSta` returns to full speed and width.
</details>

<details>
<summary>**15. How do you distinguish a starved straggler rank, a Python code deadlock, and a true fabric stall using `NCCL_DEBUG=INFO` or `ncclras`?**</summary>

Look at where each rank stops. In a starved or straggler failure, most ranks reach operation count `N` and wait, while one lagging rank sits at `N-1`. In a code-level deadlock, ranks freeze for good at different operation counts, because a conditional branch called mismatched collectives. In a true fabric stall, every rank reaches the same operation count and hangs together inside the network transfer.
</details>

<details>
<summary>**16. Why does measuring per-rank iteration time after `dist.all_reduce` fail to identify a straggler GPU, and how should you instrument the loop instead?**</summary>

`dist.all_reduce` is a synchronous barrier. Fast GPUs wait inside the call for the slowest one, so their step times after the barrier look identical. Call `torch.cuda.synchronize()` first, and record each rank's elapsed compute time before you enter `dist.all_reduce`.
</details>

<details>
<summary>**17. How many `nccl-tests` runs are needed to isolate one degraded node in a 64-node cluster using binary search versus linear scanning?**</summary>

Binary search cuts the candidate pool in half at each step. For a single degraded node in a 64-node cluster, that takes six benchmark runs instead of 64. The logarithmic workflow saves 58 multi-node benchmark runs during an outage.
</details>

<details>
<summary>**18. How can `nvidia-smi` report 100% GPU utilization and 80 GB memory used while the GPU is idle 90% of the time and only 10 GB of tensors exist?**</summary>

`nvidia-smi` utilization records only whether at least one kernel ran during a sampling interval. Slow CPU kernel launches can keep that number near 100% while the streaming multiprocessors sit mostly idle. Memory works the same way. `nvidia-smi` shows the reserved PyTorch caching allocator pool, while `torch.cuda.memory_allocated()` reports the tensors that are actually in use.
</details>

<details>
<summary>**19. A GPU's clock and power drop simultaneously at 80 degrees Celsius. Why can't those numbers alone separate thermal throttling from power capping, and what command decides it?**</summary>

A lower clock cuts power draw automatically, whatever caused the clock to drop. So the clock and power readings look the same in both cases. The throttle reason bitmask in `nvidia-smi -q -d PERFORMANCE` settles it. It flags a hardware or software thermal slowdown, a software power cap or a hardware power brake.
</details>

<details>
<summary>**20. What is a profiler Heisenbug, and what are the actionable operational thresholds for temperature rise rate and single-bit ECC escalation?**</summary>

A profiler Heisenbug appears when the tool's own overhead changes the timing you are measuring. Polling with `nvidia-smi` or tracing with `nsys` can cut throughput by ten to fifty percent. For hardware health, a temperature rise rate above 0.20 degrees Celsius per second during `gpu-burn` proves cooling degradation. A single-bit ECC rate above ten errors per hour means you stop the job and drain the node.
</details>

## 6.33 Secondary networks: Multus, SR-IOV device plugin and RDMA device plugin

### Basics before you start

In simple words, a secondary network is a second network interface that you attach to a container, next to its normal one. GPU training needs this because the normal cluster network is too slow and too shared for gradient traffic. A Pod is the smallest unit that Kubernetes runs, and it can hold one or more containers that share network settings.

Some terms come up in this part.

- CNI (Container Network Interface). The standard plugin interface that Kubernetes calls to wire a Pod into a network.
- IPAM (IP address management). The part of a CNI plugin that hands out addresses.
- Primary CNI. The plugin that creates the normal Pod interface, usually `eth0`. Examples are Calico and Cilium.
- Multus. A meta-plugin that lets a Pod have extra interfaces, such as `net1` and `net2`.
- NetworkAttachmentDefinition (NAD). A Kubernetes object that describes one secondary network, including its plugin type and IP range.
- Whereabouts. A cluster-wide IPAM plugin that stores address assignments in Kubernetes objects, so two nodes never hand out the same address.
- IPoIB (IP over InfiniBand). A way to run ordinary IP traffic over an InfiniBand port.
- Macvlan. A Linux feature that gives a Pod its own MAC address on a parent interface.
- SR-IOV (single root I/O virtualization). A PCIe feature that splits one physical NIC into several virtual functions (VFs), each with its own PCIe address.
- Physical function (PF). The full NIC as the host sees it. A VF is a slice of the PF.
- Device plugin. A Kubernetes component that advertises hardware, such as NICs or GPUs, to the kubelet as a countable resource.
- Extended resource. A countable resource name, such as `nvidia.com/hostdev: 2`, that a Pod asks for in its spec.
- Topology Manager. The kubelet component that tries to place a Pod's CPUs and devices on the same NUMA node.
- IPC_LOCK. A Linux capability that lets a process lock memory pages so they are never swapped out.
- VLAN (virtual LAN). A tag on Ethernet frames that keeps separate logical networks apart on the same wire.
- MTU (maximum transmission unit). The largest packet size on a link. 9000 is a jumbo frame.

Read this part with one question in mind. Which network should this Pod's gradient traffic use, and how does the Pod get a piece of that network without taking the whole NIC?

### 1. Basics: primary Pod networking and the GPUDirect RDMA data path

Picture a new GPU node joining the cluster on a Monday morning. Its status reads NotReady, and the CoreDNS Pod sits in Pending while the rest of the node looks normal. To understand why, you need to know how every Pod gets its first network connection. Every Pod must join the primary cluster network before anything else works. Kubelet health probes and DNS resolution depend on it, so the secondary fabric is added on top of this base. Kubernetes enforces an IP-per-Pod model. Each Pod gets its own IP address, and all containers inside that Pod share the local loopback interface, which is the software-only network a machine uses to talk to itself.

The address space comes first, since every Pod draws its IP from it. When an administrator runs `kubeadm init --pod-network-cidr 10.30.0.0/16`, the controller manager carves that cluster block into per-node slices with `--node-cidr-mask-size-ipv4=24`. A CIDR block is a range of addresses written with a slash and a prefix length. When a Pod starts, the kubelet reads the first configuration file in `/etc/cni/net.d/` in alphabetical order. The kubelet then invokes the matching binary in `/opt/cni/bin/`, which performs one of four CNI operations.

- The ADD operation creates the primary interface inside the container's network namespace. It also invokes the IPAM plugin and programs container routes. A network namespace is a private copy of the Linux network stack for one container.
- The DELETE operation removes the interface and releases the allocated IP address when the Pod terminates.
- The CHECK operation verifies that the container's network attachment remains healthy.
- The VERSION operation reports the CNI specification versions supported by the plugin binary.

A helpful way to hold this in mind is a hotel check-in. ADD is the moment the guest receives a room key, DELETE is checkout when the key comes back, and CHECK is the housekeeper's walk past the door to confirm the room is still in service. The IPAM plugin plays the role of the front desk. When a Pod disappears, nobody notices the released address unless the DELETE step runs, and that is how address pools slowly fill up with leaked entries.

The table lists the values this section works with. A node without CNI configuration stays NotReady, even though its `hostNetwork: true` Pods keep running. That is why the control plane can still come up on a bare node while DNS waits.

| Primary CNI parameter or condition | Configuration or log value | Usable IP count or cluster behaviour |
|---|---|---|
| Cluster Pod CIDR (`--pod-network-cidr`) | `10.30.0.0/16` (plus dual-stack IPv6 `2002:1:1::/96`) | `65,536` total addresses (`65,534` usable Pod IPs) |
| Node Pod CIDR (`--node-cidr-mask-size-ipv4=24`) | `/24` per node (`10.30.0.0 - 10.30.0.255` across `256` nodes) | `254` usable Pod IPs per node (comfortably above the default `110` max Pods per node) |
| CNI specification and paths | `cniVersion: "0.3.1"` or `"0.4.0"`, `/etc/cni/net.d/`, `/opt/cni/bin/` | Standard directories for CNI JSON configs (for example `05-cilium.conf`) and binaries (`loopback`, `cilium-cni`, `calico`) |
| Uninitialized CNI on node boot | `NetworkReady=false reason:NetworkPluginNotReady` (`cni config uninitialized`, `no networks found in /etc/cni/net.d`) | Node stays `NotReady` and `coredns` stays `0/1 Pending`, while `hostNetwork: true` Pods (`kube-apiserver`, `etcd`) run normally |

#### Primary CNI architectures: Calico, Cilium eBPF and AWS VPC CNI

A platform engineer has to choose the primary network plugin before anyone installs a GPU driver. That choice shapes how packets move between nodes and how Kubernetes Service virtual IPs get translated. A Service virtual IP is a stable address that Kubernetes hands out for a group of Pods, and the plugin decides how traffic to it gets sent to a real Pod.

| Primary CNI | IPAM and routing mechanism | Service and policy dataplane | Strengths and trade-offs for AI clusters |
|---|---|---|---|
| Calico (`calico-node`) | Uses `IPPool` CRDs (`cidr: 10.30.0.0/16`, `blockSize: 29` = `8` IPs per block). Runs BIRD for BGP route distribution (`BGPPeer` `peerIP: 192.23.11.100`, `asNumber: 64567`) and Felix for kernel routes. Supports native, IP-in-IP (`ipipMode: Always` or `CrossSubnet`), VXLAN and WireGuard | `iptables` or eBPF dataplane; supports `NetworkPolicy` and `GlobalNetworkPolicy` | `ipipMode: CrossSubnet` routes natively at L2 speed within a rack and encapsulates only across L3 subnet boundaries |
| Cilium (`cilium-agent`) | Allocates per-node CIDRs via `CiliumNode` (`cluster-pool-ipv4-mask-size: "24"`) or cloud ENIs; supports VXLAN, Geneve or native routing (`auto-direct-node-routes: true`) | eBPF programs at XDP and tc hooks with `KubeProxyReplacement: strict` and Hubble observability | Replaces the O(N) linear `iptables` chains of `kube-proxy` (`PREROUTING -> KUBE-SERVICES -> KUBE-SVC-XYZ -> KUBE-SEP-ABC`) with O(1) eBPF hash-table lookups (`cilium service list`), and enforces DNS and FQDN `CiliumNetworkPolicy` on ports `53` and `443` (`*.s3.amazonaws.com`, `nvcr.io`) |
| AWS VPC CNI | Attaches secondary Elastic Network Interfaces and VPC secondary private IPs directly to Pods | Native AWS VPC routing without overlay encapsulation | Zero overlay overhead, but consumes VPC subnet IPs quickly and caps the Pods per node by instance ENI limits |

AWS VPC CNI takes a different route. It hands each Pod an address from the cloud network itself, so there is no overlay tunnel to pay for. The trade-off is that the cloud subnet runs out of addresses faster, and the number of Pods a node can host is capped by how many network interfaces the instance type allows. Calico uses BGP to distribute routes. BGP, the Border Gateway Protocol, is the same protocol that large internet providers use to share routes between routers. Cilium replaces `kube-proxy` with eBPF lookups. eBPF is a way to run small verified programs inside the Linux kernel.

#### Why even the fastest primary CNI cannot replace GPUDirect RDMA

A team replaces kube-proxy with Cilium, Service lookups get faster, and the training job is still slow. The reason is that the fix worked on the wrong path. Replacing kube-proxy with Cilium eBPF removes the linear iptables latency from Service lookups on the primary interface. Standard TCP/IP sockets still send every tensor payload through the Linux kernel network stack and host CPU system memory, though. That copying is the cost that GPUDirect RDMA avoids.

Follow a tensor through the traditional path to see the copies.

1. The traditional five-hop non-RDMA transfer starts with the source GPU copying the tensor over PCIe into a pinned bounce buffer in host system RAM. The source CPU then instructs the local NIC to DMA that buffer from host RAM. The packet crosses the network switch fabric. The destination NIC DMAs the incoming packet into destination host RAM. Last, the destination CPU copies the buffer over PCIe from host RAM into destination GPU HBM. A bounce buffer is a staging area in host memory that both sides copy through. HBM is the high-bandwidth memory that sits on the GPU itself.
2. In a GPUDirect RDMA transfer, the NVIDIA GPU driver exposes a slice of GPU PCIe BAR1 memory and pins the GPU pages. BAR1 is the window through which the CPU and other devices can reach GPU memory over PCIe. Pinning means the kernel keeps those pages in place. The `nvidia-peermem` kernel module bridges the GPU driver and the Mellanox OFED stack by passing those physical BAR1 addresses directly to the ConnectX adapter. OFED is the OpenFabrics Enterprise Distribution, the RDMA driver stack that Mellanox ships. The source NIC performs a direct PCIe peer-to-peer DMA read from source GPU HBM across the local PCIe switch, then transmits RDMA frames over the fabric. The destination NIC writes directly into destination GPU HBM without touching either CPU or host RAM.

Two details decide whether the fast path actually works. First, the GPU memory has to be pinned, or the kernel might move it while the NIC is reading. Second, the NIC and the GPU have to be able to reach each other over PCIe without the traffic climbing to the CPU. The second requirement is the one the hardware trap later in this chapter is about.

### 2. Intermediate: Multus CNI, Whereabouts IPAM and the 8-NIC HGX rail architecture

#### How Multus CNI attaches multiple interfaces to a Pod

A training Pod needs its own high-speed interface, but Kubernetes normally lets only one CNI plugin set up a Pod's network. Without a workaround, the Pod would get either the cluster network or the fabric, never both. Multus CNI solves this by acting as a CNI meta-plugin between the kubelet and the underlying network drivers. A meta-plugin is a plugin that calls other plugins in turn.

```mermaid
flowchart TD
    Kubelet["Node kubelet (CreatePodSandbox)"] --> Multus["Multus CNI meta-plugin (/etc/cni/net.d/00-multus.conf)"]
    Multus -->|"1. Always invokes primary CNI"| Primary["Cilium / Calico CNI -> creates eth0 (10.30.0.28/24)"]
    Multus -->|"2. Reads Pod annotation k8s.v1.cni.cncf.io/networks"| NAD["NetworkAttachmentDefinition CRD (ib-network / roce-sriov-network)"]
    NAD -->|"3. Invokes secondary CNI + Whereabouts IPAM"| Sec["SR-IOV / IPoIB / Macvlan CNI -> creates net1, net2 (192.168.10.x/24)"]
    DP["RDMA / SR-IOV device plugin (kubelet Allocate)"] -->|"4. Mounts /dev/infiniband/ and VF PCIe devices"| Sandbox["Pod network and mount namespace (eth0 + net1..net8 + /dev/infiniband/uverbs*)"]
    Primary --> Sandbox
    Sec --> Sandbox
```

Multus works in three steps, and you can follow them in the diagram above.

1. Multus always invokes the cluster's default CNI plugin first to create `eth0`. All Kubernetes Service virtual IPs, CoreDNS lookups, and log or exec streams remain on that primary interface.
2. Next, Multus inspects the Pod's `k8s.v1.cni.cncf.io/networks` annotation. For each comma-separated NetworkAttachmentDefinition listed there, Multus calls the configured secondary CNI plugin, such as IPoIB, Macvlan or SR-IOV. That secondary call attaches `net1`, `net2` and any additional interfaces inside the Pod namespace.
3. Standard host-local IPAM tracks IP addresses on a single node only. That causes IP collisions across nodes on a shared L2 RDMA subnet. Two nodes can each hand out the same address on the same fabric, and the traffic then goes to the wrong machine. Whereabouts is a cluster-wide IPAM CNI plugin that stores IP allocations in Kubernetes custom resources. Every secondary interface across the cluster therefore receives a unique IP without an external DHCP server.

After the Pod starts, you can see the result from inside the container. The primary `eth0` is still there with the cluster address, and the secondary interfaces sit beside it. The Pod now has one foot on each network, and each foot uses its own route.

The table shows three secondary network examples. Each one pairs a CNI plugin with an IP range and its exclusions. An exclusion is an address inside the range that Whereabouts must never hand out, usually because a router or gateway already uses it.

| Secondary network example | CNI plugin and master or VLAN | Whereabouts IPAM range and exclusions | Usable secondary IPs |
|---|---|---|---|
| `ib-network` (*Generative AI on Kubernetes*, example 7-10) | `type: ipoib`, `master: ib0` (`MTU 4,096`) | `range: "10.0.0.0/24"`, `exclude: ["10.0.0.1/32"]` | `253` usable IPs |
| `roce-sriov-network` (volume 03, section 2.3) | `type: sriov`, `vlan: 100`, resource `nvidia.com/hostdev` | `range: "192.168.10.0/24"`, `exclude: ["192.168.10.1/32", "192.168.10.254/32"]` | `252` usable IPs |
| `macvlan` or `SriovNetwork` (volume 06, sections 5.3 and 6.2) | `macvlan` (`master: eth1`, `mode: bridge`) or `sriov` (`vlan: 100`) | `192.168.100.0/24` (Macvlan) or `10.10.100.0/24` (SR-IOV `tenant-a`) | Dedicated L2 RDMA subnet per fabric or tenant |

Check the table yourself. Start with the raw prefix, count the host addresses, and then subtract every address that the range excludes. The `roce-sriov-network` range is `192.168.10.0/24`, which holds 254 usable addresses. Excluding `192.168.10.1` and `192.168.10.254` removes two of them, leaving 254 - 2 = 252 usable secondary IPs. Each exclusion takes one address out of the pool, so a later exclusion drops the count again by one.

#### The 8-GPU, 8-NIC rail architecture

An engineer runs `nvidia-smi topo -m` on a new HGX node and sees that GPU 2 and NIC 2 sit behind the same switch. Before writing any Pod template, the engineer needs to know whether that pairing is a feature or an accident. Multi-GPU servers pair each GPU with its own dedicated network adapter. On an eight-GPU DGX or HGX node, eight ConnectX NICs spread across four PCIe switches and two CPU NUMA nodes.

| GPU index | Local PCIe switch | Paired ConnectX NIC | NUMA node | Fabric rail and leaf switch |
|---|---|---|---|---|
| `GPU 0` | `PCIe switch 0` (`PIX`) | `NIC 0` (`mlx5_0`) | `NUMA 0` | `Rail 1` to `Leaf switch 0` |
| `GPU 1` | `PCIe switch 0` (`PIX`) | `NIC 1` (`mlx5_1`) | `NUMA 0` | `Rail 2` to `Leaf switch 1` |
| `GPU 2` | `PCIe switch 1` (`PIX`) | `NIC 2` (`mlx5_2`) | `NUMA 0` | `Rail 3` to `Leaf switch 2` |
| `GPU 3` | `PCIe switch 1` (`PIX`) | `NIC 3` (`mlx5_3`) | `NUMA 0` | `Rail 4` to `Leaf switch 3` |
| `GPU 4` | `PCIe switch 2` (`PIX`) | `NIC 4` (`mlx5_4`) | `NUMA 1` | `Rail 5` to `Leaf switch 4` |
| `GPU 5` | `PCIe switch 2` (`PIX`) | `NIC 5` (`mlx5_5`) | `NUMA 1` | `Rail 6` to `Leaf switch 5` |
| `GPU 6` | `PCIe switch 3` (`PIX`) | `NIC 6` (`mlx5_6`) | `NUMA 1` | `Rail 7` to `Leaf switch 6` |
| `GPU 7` | `PCIe switch 3` (`PIX`) | `NIC 7` (`mlx5_7`) | `NUMA 1` | `Rail 8` to `Leaf switch 7` |

You can trace any row from left to right. GPU 2 and NIC 2, for example, share PCIe switch 1 on NUMA 0 and reach Rail 3 through Leaf switch 2. A leaf switch is the switch at the edge of the fabric that connects directly to the nodes.

The rail design keeps matching NICs on the same fabric. Every NIC with index K across all server nodes connects to the same leaf switch, on Rail K+1. Take GPU 0 on Node A exchanging gradients with GPU 0 on Node B. The transfer leaves GPU 0, passes through PCIe switch 0 and NIC 0, and enters Leaf switch 0. From that leaf switch, it flows into NIC 0 and GPU 0 on Node B. The packet never crosses a CPU root complex or an inter-socket NUMA link. A root complex is the point where PCIe begins, inside the CPU, and crossing it is slower than staying on one switch.

#### Ring versus double binary tree AllReduce across multi-rail secondary networks

A team sees its gradient sync slow down when it moves from a single node to a much larger cluster. The collective algorithm may be the reason, so the team needs to know how NCCL moves the data. After Multus and the device plugins expose the secondary interfaces and InfiniBand character devices inside the container, NCCL takes over. NCCL is NVIDIA's library for collective communication between GPUs. It inspects `/sys/class/pci_bus/`, NVLink links and InfiniBand sysfs paths. Then it builds communication graphs using two primary collective algorithms. An AllReduce is an operation in which every GPU ends up with the sum of everyone's gradients.

- Ring AllReduce arranges the participating GPUs into a directed logical ring. During the scatter-reduce phase, each GPU sends and reduces a data chunk with its immediate neighbour. During the AllGather phase, the finished chunks circulate around the ring. Ring AllReduce achieves peak bandwidth utilization for large gradient payloads.
- Tree AllReduce arranges GPUs into complementary double binary trees, so a node that acts as a leaf in the first tree acts as an internal node in the second. Partial sums flow upward from leaves to root during the reduce phase, and final sums broadcast downward from root to leaves. Tree depth grows logarithmically with node count, so Tree AllReduce outperforms Ring AllReduce for small messages or across very large clusters.

When you choose between the two, look first at message size and cluster scale. Ring suits large gradient payloads, while Tree suits small messages and very large clusters. You rarely set this by hand, but knowing the trade-off tells you why a slow run may point to the message size rather than the wiring.

On InfiniBand fabrics, administrators combine multi-rail pod placement with adaptive routing. They enable it with `--set_adaptive_routing` in the Subnet Manager. The Subnet Manager is the fabric component that assigns addresses and computes routes. They also keep storage traffic apart from synchronous NCCL traffic. Dedicated VLANs do that on RoCEv2, and Partition Keys do it on InfiniBand. A Partition Key is an InfiniBand tag that keeps groups of ports from talking to each other unless they share it.

### 3. Advanced: RDMA Shared Device Plugin versus SR-IOV Network Device Plugin, PCIe ACS and NCCL tuning

A cluster admin wants two teams to share the same ConnectX cards without seeing each other's traffic. Attaching a secondary network interface through Multus gives a Pod an IP address on the high-speed subnet. An interface alone does not mount kernel-bypass RDMA character devices such as `/dev/infiniband/uverbs0` and `/dev/infiniband/rdma_cm` into the container. Two Kubernetes device plugins handle that hardware allocation. You can deploy either one standalone, or let the NVIDIA Network Operator manage it.

#### 1. RDMA Shared Device Plugin with Macvlan or IPoIB

A team with one trusted group of users wants the simplest way to give Pods RDMA access. The RDMA Shared Device Plugin is that path. It discovers Mellanox and NVIDIA ConnectX adapters on the host by matching PCIe vendor ID `15b3`, not the NVIDIA GPU vendor ID `10de`. A vendor ID is the four-digit code that identifies who made a PCIe device. It advertises a shared extended resource to the kubelet, such as `rdma/hca` or `rdma/rdma_shared_device_a`.

- Pair this plugin with an IPoIB NetworkAttachmentDefinition on InfiniBand, or with a Macvlan NetworkAttachmentDefinition on RoCEv2. Multiple Pods on the same node can share the underlying physical function while each receives direct access to `/dev/infiniband/`.
- This shared approach is simple to deploy and suits single-tenant clusters or full-node jobs. Pods share the host's physical function, however, so Macvlan lacks hardware-enforced per-Pod bandwidth rate limiting, MAC-spoofing protection and hardware VLAN isolation. MAC spoofing is when one Pod pretends to be another by using its hardware address.

#### 2. SR-IOV Network Device Plugin with SR-IOV CNI

A multi-tenant cluster serving teams that do not trust each other needs stronger walls than software can build. Single Root I/O Virtualization (SR-IOV) is the PCIe feature that provides those walls, and this plugin is the Kubernetes side of it.

- SR-IOV partitions a single physical ConnectX NIC physical function, such as `enp1s0f0`, at the PCIe silicon level into multiple independent virtual functions. Each virtual function has its own PCIe bus, device and function address. The Linux kernel and the kubelet see it as a dedicated hardware NIC.
- Creating SR-IOV virtual functions requires enabling the CPU's input-output memory management unit (IOMMU) in BIOS and adding `intel_iommu=on iommu=pt` to `/etc/default/grub`. The IOMMU is the hardware that lets devices access memory safely, and passthrough mode lets devices skip translation for speed. Without IOMMU passthrough, the SR-IOV node policy fails to create virtual functions and logs errors in `dmesg -T | grep -i sriov`.
- Each Pod that requests an SR-IOV resource receives exclusive ownership of a hardware virtual function. It also gets hardware-enforced VLAN tagging and QoS. QoS is quality of service, the rules that decide which traffic gets bandwidth first. Per-VF NUMA node hints go directly to the kubelet Topology Manager, which uses them to keep the GPU and NIC on the same NUMA node.

| Feature | RDMA Shared Device Plugin with Macvlan or IPoIB | SR-IOV Network Device Plugin with SR-IOV CNI |
|---|---|---|
| Hardware isolation | Shared physical function across Pods (`vendor: "15b3"`) | Dedicated PCIe virtual function per Pod (`pfNames: ["enp1s0f0"]`, `numVfs: 8`) |
| Multi-tenant security and QoS | Software-level isolation only | Hardware-enforced in the ConnectX ASIC (`vlan: 100`, `mtu: 9000`, `priority: 99`, `isRdma: true`) |
| Kubernetes extended resource | `rdma/hca: 2` or `rdma/rdma_shared_device_a: 1` (out of `8` advertised) | `nvidia.com/hostdev: 2` or `sriovnetwork.openshift.io/rdma_vf: 1` |
| BIOS and kernel prerequisite | Standard OFED driver plus `nvidia-peermem` | IOMMU enabled (`intel_iommu=on iommu=pt`) and SR-IOV enabled in BIOS |
| Kubelet Topology Manager hints | Node or physical-function level | Exact per-VF PCIe and NUMA node hints for `single-numa-node` alignment |

The two columns answer different questions. The shared column asks how to give many Pods access to the same card cheaply. The SR-IOV column asks how to make sure one Pod cannot see or slow down another. Choose by asking who must be kept out of whose traffic. If the answer is nobody, the simpler option is enough. If you want to see the virtual functions on a host, `ip link` lists them under the physical NIC.

#### Crucial hardware trap: disabling PCIe Access Control Services

A new GPU node passes every software check, yet bandwidth stays far below the card's rating. The configuration looks correct, so the cause is easy to miss. You can configure everything correctly and still lose bandwidth. SR-IOV, Multus and the peermem module may all be set up properly, yet a BIOS security setting called PCIe Access Control Services (ACS) can cut GPUDirect RDMA bandwidth in half.

- When PCIe ACS is enabled on motherboard PCIe switches, the switch blocks direct peer-to-peer packets between a GPU and its paired NIC on the same switch. Every packet is forced up to the CPU root complex and IOMMU for translation. A fast local PIX path turns into a slow PHB or SYS path. PIX, PHB and SYS are the connection labels that `nvidia-smi topo -m` prints, from the fastest local path to the slowest path across the CPU.
- Always inspect `lspci -vvv | grep -i acs` and `nvidia-smi topo -m` when you qualify new GPU nodes, and disable PCIe ACS in the server BIOS. In virtualized environments, the hypervisor can flatten the synthetic PCIe tree. There, dump a baseline topology file with `NCCL_TOPO_DUMP_FILE=/tmp/topo.xml` and inject it with `NCCL_TOPO_FILE`. The topology file tells NCCL how the devices really connect when the virtual machine hides that picture.

If you see low bandwidth, check ACS on each new GPU node before you blame NCCL settings. Hardware checks take minutes, while tuning the wrong layer can take days. The trap is hard to see because it does not produce an error. Multus attaches the interface, the device plugin mounts the devices, and NCCL picks the RDMA transport, so every log looks healthy. Only the throughput number gives it away. That is why the chapter asks you to run a bandwidth test with `nccl-tests` and compare it with the expected line rate.

### Commands and configurations that matter

The commands in this section are the manifests and checks behind the rest of the chapter. A platform team writes these files when it turns the design into a running cluster. The fields in each one tie back to the concepts you just read. Custom resource API versions change between releases, so check them against the version you install.

#### 1. Defining NetworkAttachmentDefinitions for InfiniBand and RoCE SR-IOV

A team that wants jobs on the InfiniBand fabric needs a named network that Pods can ask for. The first manifest creates that name. It sets up an IP-over-InfiniBand secondary network on master interface `ib0`. It uses Whereabouts IPAM across `10.0.0.0/24`, so each Pod that attaches to this network draws its address from that range. These manifests are not tested on live hardware.

```yaml
# nad-ipoib-infiniband.yaml (GAK example 7-10, not tested on live hardware)
apiVersion: k8s.cni.cncf.io/v1
kind: NetworkAttachmentDefinition
metadata:
  name: ib-network
spec:
  config: '{
    "cniVersion": "0.3.1",
    "type": "ipoib",
    "master": "ib0",
    "ipam": {
      "type": "whereabouts",
      "range": "10.0.0.0/24",
      "exclude": [ "10.0.0.1/32" ]
    }
  }'
```

The second manifest is a pair of resources. The `SriovNetworkNodePolicy` carves eight RDMA-capable virtual functions with jumbo MTU 9000 from Mellanox interface `enp1s0f0`. The SR-IOV NetworkAttachmentDefinition that follows places those functions on VLAN 100. The first resource describes the hardware slices, and the second describes the network those slices join.

```yaml
# sriov-policy-and-nad.yaml (not tested on live hardware)
apiVersion: sriovnetwork.openshift.io/v1
kind: SriovNetworkNodePolicy
metadata:
  name: mlx5-rdma-policy
  namespace: sriov-network-operator
spec:
  resourceName: rdma_vf
  nodeSelector:
    feature.node.kubernetes.io/network-sriov.capable: "true"
  priority: 99
  mtu: 9000
  numVfs: 8
  nicSelector:
    vendor: "15b3"
    pfNames: ["enp1s0f0"]
  deviceType: netdevice
  isRdma: true
---
apiVersion: "k8s.cni.cncf.io/v1"
kind: NetworkAttachmentDefinition
metadata:
  name: roce-sriov-network
  namespace: default
  annotations:
    k8s.v1.cni.cncf.io/resourceName: nvidia.com/hostdev
spec:
  config: '{
    "cniVersion": "0.3.1",
    "type": "sriov",
    "vlan": 100,
    "ipam": {
      "type": "whereabouts",
      "range": "192.168.10.0/24",
      "exclude": [
        "192.168.10.1/32",
        "192.168.10.254/32"
      ]
    }
  }'
```

Decide which network each job should use before you write its Pod template, because the annotation in the next example depends on that choice.

#### 2. Configuring a PyTorchJob with Multus, RDMA HCAs, IPC_LOCK and NCCL variables

A training engineer submits a distributed PyTorchJob that must run over InfiniBand or RoCEv2. The job fails in quiet ways if any one of its pieces is missing. The Pod template brings four things together. These are the Multus network annotation, the RDMA device plugin request, the `IPC_LOCK` capability for pinning memory, and explicit NCCL environment variables. An HCA is the host channel adapter, the RDMA network card itself.

```yaml
# pytorchjob-multus-rdma.yaml (GAK example 7-11 and volume 06 section 2, not tested on live hardware)
apiVersion: kubeflow.org/v1
kind: PyTorchJob
metadata:
  name: llm-training-ib
spec:
  pytorchReplicaSpecs:
    Master:
      replicas: 1
      template:
        metadata:
          annotations:
            k8s.v1.cni.cncf.io/networks: ib-network
        spec:
          containers:
            - name: pytorch
              image: nvcr.io/nvidia/pytorch:24.08-py3
              env:
                - name: NCCL_DEBUG
                  value: "INFO"
                - name: NCCL_DEBUG_SUBSYS
                  value: "INIT,GRAPH,ENV"
                - name: NCCL_IB_HCA
                  value: "mlx5_0,mlx5_1"
                - name: NCCL_IB_GID_INDEX
                  value: "3"
                - name: NCCL_IB_TC
                  value: "106"
                - name: NCCL_IB_QPS_PER_CONNECTION
                  value: "4"
                - name: NCCL_NET_GDR_LEVEL
                  value: "5"
                - name: NCCL_SOCKET_IFNAME
                  value: "net1"
              resources:
                requests:
                  nvidia.com/gpu: 8
                  rdma/hca: 2
                limits:
                  nvidia.com/gpu: 8
                  rdma/hca: 2
              securityContext:
                capabilities:
                  add: ["IPC_LOCK"]
```

Change these NCCL variables only when your fabric differs from the values in this example. Copying them blindly to a fabric with different GID or traffic-class settings is a common cause of silent slow runs.

Read the Pod template from top to bottom, because each block depends on the one above it. The annotation chooses the secondary network. The resources block asks the device plugin for RDMA hardware, and the `securityContext` block lets the container lock memory for those devices. The environment variables then tell NCCL which of the new interfaces and adapters to use. If the annotation is wrong, the other settings have nothing to attach to, so start your checks there.

#### 3. Three-step verification of secondary RDMA interfaces inside a running Pod

An engineer sees a training Pod in the `Running` state and assumes the network works. A Running Pod only proves that the container started. It says nothing about the secondary fabric. Run these three verification commands inside the container to confirm the interface, the character devices and the active NCCL transport. These commands are not tested on live hardware.

```bash
# 1. Confirm Multus created the secondary interface (net1) with a Whereabouts IP (not tested on live hardware)
kubectl exec -n team-alpha llm-training-ib-master-0 -- ip addr show net1

# 2. Confirm the RDMA or SR-IOV device plugin mounted /dev/infiniband/ character devices (not tested on live hardware)
kubectl exec -n team-alpha llm-training-ib-master-0 -- ls /dev/infiniband/

# 3. Confirm NCCL selected InfiniBand or RoCE with GPUDirect RDMA ("Using network IB" and "NET/IB/GDRDMA") (not tested on live hardware)
kubectl logs -n team-alpha llm-training-ib-master-0 | grep "NCCL INFO"
```

A healthy run shows `net1` with an IP, the `/dev/infiniband/` devices, and NCCL logs that name `Using network IB` and `NET/IB/GDRDMA`. Each command answers one question. The first asks whether Multus attached the secondary interface. The second asks whether the device plugin put the RDMA device files into the container. The third asks whether NCCL chose the fast transport. A failure on the first command points at Multus or Whereabouts, a failure on the second points at the device plugin, and a failure on the third points at the NCCL settings or the host driver.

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

### Hands-on lab

#### Venue and scope

This lab needs only Python 3, because it uses the standard library. The two scripts are `code/part11/secondary_networks_multus_sriov_rdma.py` and `code/part11/secondary_networks_multus_sriov_rdma_lab.py`. Together they simulate Kubernetes Pod CIDR and Whereabouts IPAM capacity math, Multus primary and secondary interface resolution, the eight-GPU HGX rail topology mapper, and a seven-layer secondary RDMA diagnostic engine. The scripts are not part of this book, so the output below is the reference result recorded in the source repository. The cluster commands earlier in this chapter were not run on a live cluster.

#### Step 1: run the self-checking Multus, SR-IOV and RDMA device plugin lab

Run the lab script from the repository root. It runs 25 checks on networking and device plugin logic, and each check should print PASS. Because the script only computes results, it can run on a laptop with no GPU and no cluster.

```bash
python3 code/part11/secondary_networks_multus_sriov_rdma_lab.py
```

The output below is what a passing run prints. Each line names one check, and the summary line at the bottom gives the total. If a line says FAIL, the message after the name shows which function or value differed.

```text
=== Chapter 11.10 Lab: Secondary Networks, Multus, SR-IOV and RDMA Device Plugins ===
  [PASS] 10.30.0.0/16 cluster CIDR provides 65,536 total IPs and 65,534 usable Pod IPs
  [PASS] /24 node podCIDR (10.30.0.0 - 10.30.0.255) provides 254 usable Pod IPs (default maxPods=110)
  [PASS] /16 cluster CIDR splits into 256 /24 node CIDRs; Calico blockSize: 29 allocates 8-IP blocks
  [PASS] whereabouts 192.168.10.0/24 excluding .1/32 and .254/32 provides 252 usable secondary IPs
  [PASS] Single Multus NAD (ib-network) attaches net1 alongside primary eth0 (cilium)
  [PASS] Dual Multus annotation (roce-sriov-network, roce-sriov-network) creates eth0, net1, and net2
  [PASS] 8-GPU HGX rail architecture maps 8 dedicated NICs across 8 independent rails (Rail 1..8)
  [PASS] GPU 0 and NIC 0 share PCIe Switch 0 on NUMA 0 and connect to Rail 1 (Leaf Switch 0)
  [PASS] GPU 4 and NIC 4 share PCIe Switch 2 on NUMA 1 and connect to Rail 5 (Leaf Switch 4)
  [PASS] Diagnostic routes missing intel_iommu=on iommu=pt to sriov_iommu_bios_grub
  [PASS] Diagnostic routes missing net1 interface to multus_cni_attachment
  [PASS] Diagnostic routes missing /dev/infiniband/ inside pod to rdma_or_sriov_device_plugin
  [PASS] Diagnostic routes missing IPC_LOCK capability to container_security_context_ipc_lock
  [PASS] Diagnostic routes unloaded nvidia-peermem module to gpudirect_peermem_module
  [PASS] Diagnostic routes enabled PCIe ACS (SYS instead of PIX) to pcie_acs_p2p_isolation
  [PASS] Diagnostic routes 'NET/Socket : Using [0]eth0' fallback to nccl_interface_or_roce_qos_gid
  [PASS] Diagnostic confirms healthy_gpudirect_rdma when NET/IB and GDRDMA are active
  [PASS] PCIe vendor ID 15b3 identifies Mellanox/NVIDIA ConnectX NICs (vs 10de for NVIDIA GPUs)
  [PASS] RoCE SR-IOV SriovNetworkNodePolicy sets jumbo MTU 9000 (vs MTU 4096 typical for InfiniBand)
  [PASS] RoCEv2 NCCL tuning uses NCCL_IB_TC=106, NCCL_IB_GID_INDEX=3, NCCL_IB_QPS_PER_CONNECTION=4, NCCL_NET_GDR_LEVEL=5
  [PASS] SriovNetworkNodePolicy sets priority: 99, numVfs: 8, and SriovNetwork sets vlan: 100
  [PASS] Calico BGPPeer example uses AS number 64567 and peerIP 192.23.11.100
  [PASS] NCCL topology.xml speed='400000' corresponds to 400 Gbps (400,000 Mbps) ConnectX-7 link
  [PASS] Rails 1..4 (GPUs 0..3, NICs 0..3) map to NUMA 0 and Rails 5..8 (GPUs 4..7, NICs 4..7) map to NUMA 1
  [PASS] 8 GPU-NIC pairs are distributed across 4 PCIe switches (2 GPUs + 2 NICs per switch)

Summary: 25 passed, 0 failed out of 25 checks.
```

### Exercises

Work through the six exercises below. Each one calls a function from the lab modules. As you go, note the value each function returns before you move on to the next exercise.

1. Start with the address math. Call `compute_cidr_ipam_capacity` in `code/part11/secondary_networks_multus_sriov_rdma.py`. Use a `/16` cluster CIDR and a `/24` node mask. Set the Calico block size to 29. Pass two excluded addresses. Compute the usable Pod IPs in the cluster CIDR, the usable Pod IPs per node CIDR, the IPs per Calico block, and the usable secondary IPs in the secondary subnet.
2. Map the interfaces a multi-homed Pod gets. A multi-homed Pod has more than one network interface. Use `resolve_multus_interfaces` with primary CNI Cilium and the annotation `roce-sriov-network, roce-sriov-network`. List the ordered interface names inside the Pod. For each interface, give its network and its role. State how many `nvidia.com/hostdev` units the Pod must request.
3. Map the 8-GPU rail. Run `map_eight_gpu_rail_topology`. For GPU 2, state the PCIe switch, the paired NIC, the fabric rail, the leaf switch and the NUMA node. Repeat for GPU 6.
4. Diagnose the failure in two cases. Use `diagnose_secondary_rdma_network` with the secondary interface present but `/dev/infiniband/` missing. Record the failing layer and the remediation. Then run the same function when all hardware checks pass but NCCL logs `NET/Socket : Using [0]eth0:10.0.0.5<0>`. Compare the second result with the first.
5. Choose a device plugin for untrusted teams. Explain why a multi-tenant AI cluster serving untrusted teams should use `SriovNetworkNodePolicy` with virtual functions and hardware VLAN tagging. Compare that choice with Macvlan and the shared RDMA device plugin.
6. Verify GPUDirect RDMA from the logs. Write the first `kubectl` command that checks for `net1` on the Master Pod. Write the second command that checks for `/dev/infiniband/`. Write the third command that checks the NCCL log for active GPUDirect RDMA over InfiniBand.

Run the lab before you change a cluster, since it checks the same logic without touching any live hardware.

### Interview angles

1. "A training job runs at a fraction of the expected speed, and the Pod shows `Running`. Walk through how you find out which network the job actually used."
   Start by saying that `Running` proves only that the container started. Read the NCCL transport line first. A line that names `NET/Socket` on `eth0` means the job fell back to TCP. A line that names `Using network IB` and `NET/IB/GDRDMA` means the fast path is active. If the fast path is active but bandwidth is still low, check PCIe ACS with `lspci -vvv` and `nvidia-smi topo -m`, because ACS can push GPU-to-NIC traffic up to the CPU without any error.
2. "Why does a multi-tenant cluster use SR-IOV virtual functions rather than a shared RDMA device plugin?"
   A shared physical function lets several Pods reach the same card, but the isolation happens in software. SR-IOV gives each Pod its own virtual function, and the ConnectX hardware enforces VLAN tagging, MTU and QoS for that function. Teams that do not trust each other need that hardware boundary. Teams that trust each other can use the shared option, which is simpler to deploy.
3. "Why can `ping` succeed on a RoCE secondary network while the RDMA job still fails?"
   A ping uses small kernel packets. It does not create an RDMA queue pair, does not register memory, does not check the GID index or the lossless traffic class, and does not test jumbo frames across routed hops. A passing ping is a weak signal, so test the RDMA path with `ib_write_bw` and check the job's NCCL log.

### Checkpoint questions (part 6.33)

<details>
<summary>**1. How many usable IPs exist in the 10.30.0.0/16 cluster CIDR and in each node's /24 podCIDR, and what is the default kubelet maxPods limit per node?**</summary>

A `/16` cluster CIDR contains 65,536 total addresses and 65,534 usable Pod IPs, which split into 256 node subnets. Each `/24` node CIDR gives 254 usable Pod IPs, comfortably above the default kubelet limit of 110 Pods per node.
</details>

<details>
<summary>**2. What are the four standard operations defined by the CNCF Container Networking Interface specification?**</summary>

1. ADD attaches a network interface to a container's network namespace and assigns IP addresses and routes.
2. DELETE removes the container's network interface and releases IPAM resources on termination.
3. CHECK confirms that the container's networking is still healthy.
4. VERSION reports the CNI specification versions supported by the plugin binary.
</details>

<details>
<summary>**3. Why did kube-apiserver and etcd start normally on a freshly kubeadm-initialized node while coredns stayed 0/1 Pending with cni config uninitialized?**</summary>

Static control-plane Pods such as the API server and etcd set `hostNetwork: true`, so they share the node's root network namespace and do not invoke CNI. CoreDNS uses standard Pod networking, so it waits until a CNI plugin writes its configuration into `/etc/cni/net.d/` and its binaries into `/opt/cni/bin/`.
</details>

<details>
<summary>**4. How does Cilium with KubeProxyReplacement: strict improve Kubernetes Service routing compared to kube-proxy in iptables mode?**</summary>

In iptables mode, kube-proxy evaluates chains in sequence, in O(N) time, which slows as Service counts grow into the thousands. Cilium attaches eBPF programs at kernel XDP and tc hooks, and it translates Services with O(1) hash-table map lookups.
</details>

<details>
<summary>**5. What is Calico's ipipMode: CrossSubnet setting in an IPPool custom resource?**</summary>

Setting `ipipMode: CrossSubnet` tells Calico's BIRD and Felix daemons to route Pod packets natively, without encapsulation, when source and destination nodes share the same L2 subnet. Only when packets must cross an L3 subnet router boundary does Calico apply IP-in-IP encapsulation.
</details>

<details>
<summary>**6. Contrast North-South versus East-West network traffic in microservices versus distributed LLM training, and state the communication overhead threshold where standard Ethernet is no longer sufficient.**</summary>

Microservices mostly send North-South external client traffic, plus light East-West RPC calls. Distributed LLM training sends heavy synchronous East-West gradient and activation traffic between all nodes. Standard TCP/IP Ethernet is enough for two to eight data-parallel nodes while communication stays below fifteen percent of step time. Once communication reaches twenty to twenty-five percent of step time, you need RDMA over RoCEv2 or InfiniBand.
</details>

<details>
<summary>**7. Walk through the five data-movement hops of a traditional non-RDMA GPU-to-GPU network transfer versus GPUDirect RDMA.**</summary>

- On the traditional path, the source GPU copies data over PCIe into a host RAM bounce buffer, and the source CPU directs the local NIC to DMA from host RAM. After the network crossing, the destination NIC DMAs into destination host RAM, and the destination CPU copies the buffer over PCIe into destination GPU HBM.
- With GPUDirect RDMA, the GPU driver pins PCIe BAR1 memory, and `nvidia-peermem` passes those physical addresses to the Mellanox driver. The source NIC performs a direct PCIe peer-to-peer DMA read from source GPU HBM and transmits RDMA packets over the fabric. The destination NIC then writes directly into destination GPU HBM. The source reports that this cuts communication latency by forty to sixty percent.
</details>

<details>
<summary>**8. What is the role of the nvidia-peermem kernel module, and how do you check if it is loaded on a worker node?**</summary>

The `nvidia-peermem` module is the Linux kernel bridge that lets the Mellanox OFED RDMA subsystem register and DMA directly into pinned NVIDIA GPU BAR1 memory. To check that it is loaded, run `lsmod | grep nvidia_peermem` on the host.
</details>

<details>
<summary>**9. Explain the 8-GPU, 8-NIC rail architecture in an HGX server.**</summary>

Each of the eight GPUs pairs one-to-one with a dedicated ConnectX NIC behind four local PCIe switches, with four GPU-NIC pairs on each CPU NUMA node. Across the cluster, the NIC 0 ports from every node connect to Leaf switch 0 on Rail 1, the NIC 1 ports connect to Leaf switch 1 on Rail 2, and so on through Rail 8. Every GPU reaches its NIC over a local PIX path without crossing a NUMA boundary.
</details>

<details>
<summary>**10. Why do distributed training Pods use Multus CNI to attach net1 alongside eth0 rather than replacing eth0 entirely?**</summary>

The primary `eth0` interface stays on the default cluster CNI, where it handles Kubernetes API traffic, CoreDNS service discovery, Prometheus telemetry scraping and object-storage access. The secondary interfaces attach directly to the isolated high-speed InfiniBand or RoCEv2 fabric that carries NCCL collectives.
</details>

<details>
<summary>**11. What problem does the Whereabouts IPAM plugin solve in a Multus NetworkAttachmentDefinition?**</summary>

Standard host-local IPAM tracks IP addresses only on a single node, so it causes IP collisions across nodes on a shared L2 RDMA subnet. Running an external DHCP server on isolated RDMA VLANs adds operational fragility. Whereabouts coordinates cluster-wide IP allocation across all nodes by using Kubernetes custom resources.
</details>

<details>
<summary>**12. What is the difference between the RDMA Shared Device Plugin and the SR-IOV Network Device Plugin?**</summary>

- The RDMA Shared Device Plugin lets multiple Pods share one physical ConnectX adapter and mounts `/dev/infiniband/` into the container. It is typically paired with Macvlan or IPoIB.
- The SR-IOV Network Device Plugin partitions a physical NIC into hardware-isolated PCIe virtual functions. Each Pod gets exclusive ownership of a virtual function, hardware VLAN isolation, and per-VF NUMA hints for the kubelet Topology Manager.
</details>

<details>
<summary>**13. When a Pod has annotation k8s.v1.cni.cncf.io/networks: roce-sriov-network, roce-sriov-network and requests nvidia.com/hostdev: 2, what interfaces are created inside the Pod?**</summary>

Because the network name is listed twice in the comma-separated annotation and `nvidia.com/hostdev: 2` allocates two SR-IOV virtual functions, Multus creates three interfaces. The Pod gets `eth0` on the primary CNI, plus `net1` and `net2` as two separate SR-IOV RDMA interfaces.
</details>

<details>
<summary>**14. Why must containers performing RDMA add the IPC_LOCK capability in securityContext.capabilities.add?**</summary>

RDMA adapters must register pinned, page-locked memory buffers, so the kernel never swaps or moves those pages during direct DMA transfers. Adding `IPC_LOCK` lets the container process lock memory pages beyond the default unprivileged limits.
</details>

<details>
<summary>**15. What happens if SriovNetworkNodePolicy is applied on a host where intel_iommu=on iommu=pt is missing from GRUB or VT-d or AMD-Vi is disabled in BIOS?**</summary>

The Linux kernel refuses to create the SR-IOV virtual functions, so zero virtual functions appear in `ip link` and kernel logs report IOMMU errors. The SR-IOV device plugin then advertises zero allocatable virtual functions to the kubelet.
</details>

<details>
<summary>**16. How does PCIe Access Control Services degrade GPUDirect RDMA performance, and how do you detect and fix it?**</summary>

When PCIe ACS is enabled on PCIe switches, it blocks direct peer-to-peer switching between a GPU and NIC on the same switch, so every packet climbs to the CPU root complex. You detect it when `lspci -vvv | grep -i acs` shows `ACSCtl: SrcValid+` alongside low benchmark bandwidth, and you fix it by disabling ACS in the server BIOS.
</details>

<details>
<summary>**17. What do NCCL_IB_TC=106, NCCL_IB_GID_INDEX=3, and NCCL_IB_QPS_PER_CONNECTION=4 configure on a RoCEv2 network?**</summary>

- `NCCL_IB_TC=106` sets the IP DSCP or traffic class byte on RoCEv2 packets, so switches map RDMA traffic into the lossless priority flow control queue.
- `NCCL_IB_GID_INDEX=3` selects Global Identifier index 3 in `show_gids`, which is the RoCEv2 UDP over IPv4 GID table entry.
- `NCCL_IB_QPS_PER_CONNECTION=4` stripes each NCCL peer connection across four RDMA queue pairs, which improves ECMP hashing and multi-rail bandwidth utilization.
</details>

<details>
<summary>**18. When is NCCL_TOPO_FILE=/path/to/topology.xml needed, and how should you generate the starting XML file?**</summary>

In virtualized or SR-IOV VM environments, the hypervisor can present a flattened synthetic PCIe bus, so NCCL auto-discovery may miss that a virtual GPU and virtual NIC share a physical PCIe switch. You generate a baseline XML from a working node by running a job with `NCCL_TOPO_DUMP_FILE=/tmp/topo.xml`, then inject it into Pods through a ConfigMap using `NCCL_TOPO_FILE`.
</details>

<details>
<summary>**19. What are the three verification commands to prove a Pod's secondary RDMA network is working end to end?**</summary>

1. Run `kubectl exec -n <ns> <pod> -- ip addr show net1` to confirm Multus created the secondary interface and Whereabouts assigned it an IP.
2. Run `kubectl exec -n <ns> <pod> -- ls /dev/infiniband/` to confirm the device plugin mounted the InfiniBand or RoCE character devices.
3. Run `kubectl logs -n <ns> <pod> | grep "NCCL INFO"` to confirm NCCL logged `Using network IB` and `NET/IB/GDRDMA` rather than falling back to TCP sockets.
</details>

<details>
<summary>**20. Compare MTU settings across standard Ethernet, InfiniBand IPoIB, and RoCEv2 SR-IOV.**</summary>

Standard Ethernet defaults to MTU 1500, and overlay networks shrink that payload further. InfiniBand IPoIB typically uses MTU 4,096, while high-performance RoCEv2 SR-IOV policies use jumbo frames at MTU 9,000 to minimize packet header and interrupt overhead during large tensor transfers.
</details>

## 6.34 NVIDIA Network Operator

### Basics before you start

In simple words, the NVIDIA Network Operator is a Kubernetes add-on that installs and keeps running the network drivers and plugins that GPU nodes need for fast networking. It works like a supervisor. You describe the network setup you want in one object, and the operator makes each node match that description.

Some terms come up in this part.

- Operator. A Kubernetes controller that watches a custom object and works to make the cluster match it.
- Custom resource and CRD (custom resource definition). A custom resource is an object that a team defines for its own purposes. A CRD is the schema that teaches Kubernetes what that object looks like.
- NicClusterPolicy. The custom resource that the Network Operator reads. Its name must be `nic-cluster-policy` for the operator to act on it.
- DaemonSet. A Kubernetes object that runs one copy of a Pod on every node that matches it.
- Operand. One component that the operator deploys and keeps running. This chapter has five.
- MOFED and DOCA-OFED. The OpenFabrics driver stacks that NVIDIA and Mellanox ship for ConnectX NICs. OFED stands for OpenFabrics Enterprise Distribution.
- nvidia-peermem. The kernel module that lets the NIC reach GPU memory directly. It is the bridge behind GPUDirect RDMA.
- NFD (Node Feature Discovery). A component that reads each node's hardware and attaches labels, such as the PCI vendor ID for ConnectX cards.
- Helm. The package manager that installs applications from charts. A chart is a bundle of templates and default settings.
- PFC (priority flow control). An Ethernet feature that pauses one traffic class on a link when its queue is full.
- ECN (explicit congestion notification). A mark that a switch places on a packet when its queue starts to grow.
- CNP (congestion notification packet). A packet that a receiver sends back to a sender after it sees an ECN mark.
- DCQCN. The sender-side rule that slows traffic when CNPs arrive.
- Incast. Many senders aiming at one receiver at the same moment, which fills the receiver's switch port.
- Microburst. A short traffic spike that lasts microseconds and fills a switch buffer. A slow polling tool can miss it.
- Subnet Manager (SM). The InfiniBand component that assigns addresses and computes routes.
- D state. Linux process state for uninterruptible sleep. A process in this state cannot be stopped by a signal until its kernel call finishes.
- MDS (metadata server). The server in a parallel file system that answers file lookups.
- CSI (Container Storage Interface). The plugin standard that lets Kubernetes mount storage systems into Pods.

The main idea of this part is that the network has three separate fabrics on every GPU server, and the Network Operator sets up the first two. Keep them apart in your head before you read the rest.

### 1. The NVIDIA Network Operator architecture and its five operands

Suppose a kernel upgrade lands on a GPU node. Without automation, RDMA networking on that node breaks at once. The upgrade replaces the kernel, and the drivers that were built for the old kernel no longer load. The GPUs still work, but the fast network does not.

An administrator must recompile the OpenFabrics drivers, reload the peer-memory module in the right order, recreate the SR-IOV virtual functions, and restart the CNI plugins. If a step runs out of order, containers lose their InfiniBand device files or fall back to copying tensors through host RAM. The NVIDIA Network Operator takes over that work. It describes the wanted node state in Kubernetes custom resources and keeps the node matching it. Each time the kernel changes, the operator notices the mismatch and rebuilds the pieces on that node, in the order the hardware needs.

The GPU Operator watches Node Feature Discovery labels for NVIDIA GPUs. The Network Operator watches the same kind of labels for Mellanox and NVIDIA ConnectX adapters. When a node advertises PCI vendor ID `15b3` and SR-IOV capability, the controller reconciles the cluster-wide NicClusterPolicy into five coordinated node-level DaemonSets. The flow below traces that chain from the node label to the Pod.

```mermaid
flowchart TD
    NFD["NFD worker: detects PCI vendor 15b3 and network-sriov.capable=true"] --> NetOp["NVIDIA Network Operator controller: NicClusterPolicy"]
    NetOp -->|"1. Host RDMA driver"| OFED["MOFED / DOCA-OFED DaemonSet: mlx5_core, ib_core, ib_uverbs"]
    OFED -->|"2. GPU-NIC BAR1 bridge"| Peer["NV Peer Memory DaemonSet: nvidia-peermem"]
    OFED -->|"3a. Shared HCA mode"| RdmaDP["RDMA shared device plugin: rdma/rdma_shared_device_a"]
    OFED -->|"3b. Hardware VF mode"| SriovOp["SR-IOV Network Operator and device plugin: SriovNetworkNodePolicy"]
    NetOp -->|"4. Multi-homed Pod CNI"| SecNet["Secondary network stack: Multus CNI + CNI plugins + Whereabouts IPAM"]
    Peer --> Pod["Multi-node GPU Pod: GPUDirect RDMA and GPUDirect Storage ready"]
    RdmaDP --> Pod
    SriovOp --> Pod
    SecNet --> Pod
```

Picture the five operands as separate DaemonSets on each node. The table tells you which NicClusterPolicy stanza drives each operand, and what each one does on the worker node. A stanza is one named block inside the policy file, so each row points to the block you edit to change that operand.

| Network Operator operand | NicClusterPolicy stanza | Kernel modules or binaries | Operational role on the worker node |
|---|---|---|---|
| **1. MOFED / DOCA-OFED driver** | `ofedDriver` | `mlx5_core`, `mlx5_ib`, `ib_core`, `ib_uverbs`, `rdma_cm` | Compiles or loads precompiled OpenFabrics kernel drivers so the host OS drives ConnectX InfiniBand and RoCEv2 NICs at line rate |
| **2. NV Peer Memory driver** | `nvPeerDriver` | `nvidia-peermem` (or `DOCA-driver` with `driver.rdma.enabled: true`) | Registers NVIDIA GPU PCIe BAR1 memory pages with `ib_core` to enable zero-copy GPUDirect RDMA transfers |
| **3. RDMA shared device plugin** | `rdmaSharedDevicePlugin` | `rdma/rdma_shared_device_a`, `rdma/hca` (`vendors: ["15b3"]`) | Discovers ConnectX HCAs, advertises shared RDMA resources to the kubelet, and mounts `/dev/infiniband/` into containers |
| **4. SR-IOV Network Operator** | `sriovNetworkOperator` | `SriovNetworkNodePolicy`, `SriovNetwork` (`pfNames: ["enp1s0f0"]`, `numVfs: 8`, `mtu: 9000`, `vlan: 100`, `isRdma: true`) | Partitions physical ConnectX ports into hardware-isolated virtual functions and injects dedicated `rdma_vf` devices into Pods |
| **5. Secondary network stack** | `secondaryNetwork` | `multus`, `macvlan`, `ipoib`, `sriov`, `ib-sriov`, `whereabouts` | Deploys the Multus meta-CNI, the secondary rail CNI plugins, and the Whereabouts cluster-wide IPAM allocator |

It helps to read the five operands as a stack, with the driver at the bottom and the workload at the top. The OFED operand is the foundation, because it supplies the RDMA verbs that everything else uses. The peer-memory operand builds on it and adds the GPU side of the bridge. The two device plugins sit above those drivers and tell the kubelet what the node can hand out. The secondary network stack gives each Pod its second interface.

Module load order on the worker node is a strict hardware requirement. The Mellanox OFED driver stack must initialize in the kernel before the NVIDIA GPU driver and the peer-memory driver load. The peer-memory bridge links directly against kernel symbols exported by both `ib_core` and `nvidia.ko`, which it needs to register GPU BAR1 pages. If the GPU stack loads before `ib_core` is present, peer-memory registration fails and GPUDirect RDMA cannot activate. A kernel symbol is a function or variable that one kernel module publishes so that another module can call it.

### 2. InfiniBand versus Ethernet RoCEv2: packet framing, flow control and fabric validation

A team builds a fabric and watches its collective steps stall, even though every link shows up as healthy. The stall is not a broken cable. It is a dropped packet that the RDMA transport was never designed to recover from. To see why, compare RDMA with ordinary TCP/IP. Standard TCP/IP expects packet loss. It uses kernel sockets, sliding windows and software retransmissions to recover gently. RDMA takes a different route. It offloads the transport state machine onto the ConnectX NIC hardware, using queue pairs (send and receive queues), pinned memory regions, work requests and completion queues. A state machine here is the set of rules the NIC follows to track each connection, and offloading moves those rules from the kernel into the card.

That lightweight hardware transport assumes the network underneath loses no packets. If a switch buffer overflows and drops an RDMA packet, hardware sequence errors trigger expensive timeouts. Those timeouts stall every GPU in the collective. A switch buffer is the small memory a switch uses to hold packets while they wait for an outgoing link.

AI architects pick one of two physical fabrics to get lossless RDMA. Native InfiniBand prevents buffer overflow at the link layer with hardware credit-based flow control. A transmitter never sends data unless the receiver has advertised free buffer credits. Ethernet RoCEv2 takes another route. It wraps RDMA packets inside standard UDP datagrams on port 4791, and it relies on Priority Flow Control pause frames and Explicit Congestion Notification to prevent drops. A pause frame tells the neighbouring switch to stop sending on one priority for a moment. Modern Ethernet AI fabrics such as NVIDIA Spectrum-X add hardware-assisted adaptive routing and congestion control to RoCEv2, using Spectrum-4 switches paired with BlueField-3 SuperNICs.

| Architectural dimension | InfiniBand (`HDR` `200G` / `NDR` `400G` / `XDR` `800G`) | Ethernet RoCEv2 (`100G` / `400G` / Spectrum-X) |
|---|---|---|
| **Packet framing (outer to inner)** | `LRH` (`8` B), optional `GRH` (`40` B), `BTH` (`12` B), extension headers, payload, `ICRC` (`4` B), `VCRC` (`2` B): `26` B base, `66` B with `GRH` | Ethernet L2 (optional `vlan: 100`), IPv4 or IPv6, `UDP` (destination port `4791`), `BTH` (`12` B), extension headers, payload, `ICRC` (`4` B), Ethernet FCS |
| **Lossless flow control** | Credit-based at the link layer: a port never transmits a flit unless the downstream receiver buffer advertises credit | `PFC` (IEEE 802.1Qbb): reactive pause frames sent upstream on priority `3` (DSCP `24` or `26`); a `50 ms` PFC watchdog breaks circular deadlocks |
| **Congestion control** | Hardware-managed proactive telemetry and credit pacing across switches and HCAs | `ECN` (`minimum-absolute 150`, `maximum-absolute 1500` KB), `CNP` (`BTH` opcode `0x81`), and `DCQCN` rate throttling on the sender NIC |
| **Multi-path routing** | Adaptive routing (AR): dynamic per-packet load balancing across all available spine links | Standard `ECMP` 5-tuple hashing, which is prone to elephant-flow collisions unless Spectrum-X RoCE adaptive routing is used |
| **Control plane and addressing** | Centralized Subnet Manager (OpenSM or UFM) assigning a 16-bit `Base lid` (for example `32`) and `SM lid` (`1`) | Distributed IP routing (BGP, OSPF or EVPN); `ibstat` reports `Base lid: 0` and `SM lid: 0` |

The control sits in a different place in each fabric. InfiniBand relies on a centralized Subnet Manager, while RoCEv2 relies on distributed IP routing. The difference changes how you troubleshoot. On InfiniBand, a problem with the Subnet Manager can stop every port in the fabric from being routed, even when the cables are fine. On RoCEv2, the routing protocols run on each switch, so a problem usually appears as one path that stops carrying traffic rather than a whole fabric that stops.

Always verify the physical ports and measure raw RDMA wire speed on the host before you launch a multi-node training job in Kubernetes. If a benchmark is slow on two nodes, test each node alone and then each cable alone. Narrowing the problem to one port in a few minutes is far easier than finding it inside a job that runs for hours. Start with `ibstat`, which queries the local ConnectX HCA firmware and link state. Then run `ib_write_bw` from the perftest suite, which measures hardware RDMA write throughput between two nodes.

```text
Host RDMA link verification and line-rate benchmarks:
1. InfiniBand port (CA 'mlx5_0', CA type: MT4123, firmware version: 20.31.1014):
   - State: Active | Physical state: LinkUp | Rate: 200 (HDR) | Link layer: InfiniBand
   - Base lid: 32 (non-zero, assigned by OpenSM / UFM) | SM lid: 1
   - Fault signature: Physical state: LinkUp + State: Initializing (or Base lid: 0) -> Subnet Manager down or unreachable
2. RoCEv2 port (CA 'mlx5_1', Rate: 400, link layer: Ethernet):
   - State: Active | Physical state: LinkUp | Base lid: 0 | SM lid: 0 (normal for IP / UDP port 4791 routing)
3. Perftest RDMA write benchmark (ib_write_bw -d mlx5_0 -i 1):
   - Message size: 65536 bytes | iterations: 5000 | TX depth: 128 | MTU: 4096 B
   - Measured throughput: BW peak = 23500.2 MB/sec | BW average = 23450.5 MB/sec | MsgRate = 0.375208 Mpps
   - Theoretical raw line rate: 200 Gbps HDR = 25.0 GB/s (25,000 MB/s, about 94% efficiency); 400 Gbps NDR = 50.0 GB/s (50,000 MB/s)
```

When you read the sample, check the three lines in the same order every time. First confirm that the physical state is up, because that proves the cable and optics are working. Then check the logical state and the LID values, because those prove that the fabric manager has accepted the port. Last, compare the benchmark against the raw line rate. A gap of a few percent below the line rate is normal after headers are paid for. A large gap points back to the port, the fabric or the host configuration. The RoCEv2 port reports zero LIDs, which is normal for IP routing rather than a fault.

#### 2.1 Microbursts and telemetry

Traditional SNMP monitoring reads switch counters every ten to sixty seconds. SNMP, the Simple Network Management Protocol, is the older polling method that most network dashboards still use. A burst that lasts microseconds never shows up in a counter read that rarely. Synchronized AI traffic produces exactly such bursts, called incast microbursts, which fill switch buffers and trigger pause frames within a few microseconds. In NVIDIA Base Command Manager 11, administrators deploy the NVIDIA NetQ Operator to stream high-resolution fabric telemetry directly into Kubernetes. Telemetry here means the measurements a switch reports about its own queues and counters, sent to a collector as they change.

The NetQ sizing block below lists what that deployment needs in Base Command Manager 11. Read the software version first, then the mode you choose, and then the per-node minimums. The mode decides how many nodes you need, and the minimums apply to each of them.

```text
NVIDIA NetQ Operator deployment sizing (bcm11-containerization section 6.9):
- Software version: NetQ 4.15+ on Ubuntu 24.04 (packages 4.9.0: 35M / 32M / 13G) with Kyverno disabled
- Single-node mode: 1 compute node exposed via NodePort 80:30029/TCP (for example https://basecm11.openstacklocal:30029)
- Cluster mode: 3 compute nodes exposed via a LoadBalancer virtual IP (for example https://10.141.255.253)
- Per-node hardware minimum: at least 250 GiB free disk space and at least 64 GiB RAM
- Head-node port shift: move the BCM cmd port 8081 to 8083 (HTTP) and 8084 (HTTPS) before NetQ installation
```

If you plan a NetQ deployment, the per-node minimums apply to every node in the mode you choose. The head-node port shift has to happen before NetQ installation, so run the command below on the head nodes first. The head node is the management server that runs the cluster's control services, and moving its port frees the address NetQ needs. This command is not tested on live hardware.

```bash
# Shift BCM default ports from 8081 to 8083 and 8084 before installing the NetQ Operator (not tested on live hardware)
cm-cmd-ports --http 8083 --https 8084 && systemctl restart cmd
```

### 3. Storage fabric integration, GPUDirect Storage and CSI drivers

A data engineer watches the GPU utilization graph drop in a regular sawtooth. Each dip lines up with the moment the next batch of training data is read from disk. The network is fast, yet the accelerators still sit idle, so the bottleneck has moved to storage. Accelerators also stall during multi-terabyte checkpoint saves. A checkpoint save writes the model's current state to storage, so the training run can resume after a failure.

Standard POSIX storage I/O works in two copies. POSIX is the standard file interface that most programs use to read and write files. It copies files from an NVMe drive or storage network card into the Linux CPU page cache in system RAM. The page cache is the memory area where the kernel keeps recently used file data. The host CPU then copies those buffers a second time across the PCIe bus into GPU high-bandwidth memory. At multi-gigabyte-per-second streaming rates, that double bounce saturates host memory bandwidth and starves training workers.

The Network Operator powers the frontend RDMA storage fabric. That fabric feeds the four-tier AI factory storage hierarchy. Combining the Network Operator RDMA stack with GPUDirect Storage from NVIDIA Magnum IO removes that double bounce. Magnum IO is NVIDIA's family of libraries for moving data efficiently between storage, networks and GPUs. Storage controllers transfer data straight across the PCIe bus into GPU memory, without touching the CPU page cache.

The table lists the four tiers, from GPU memory down to object storage. Tier 0 is the fastest and smallest, and Tier 3 is the largest and slowest.

| Storage tier | Hardware location and capacity | Typical bandwidth | Role in the AI factory pipeline |
|---|---|---|---|
| **Tier 0: GPU HBM** | Co-packaged on the GPU die: `40/80 GB` (A100), `80 GB` (H100), `141 GB` (H200), `192 GB` (B200) | `1.5–2.0 TB/s` (A100), about `3.35 TB/s` (H100), about `4.8 TB/s` (H200), about `8 TB/s` (B200) | Active tensor compute memory; overflows cause immediate CUDA out-of-memory errors unless the model is sharded with FSDP or ZeRO |
| **Tier 1: host NVMe cache** | Local PCIe NVMe drives: `8 x 3.84 TB = 30.72 TB` RAID 0 on DGX H100 (`/mnt/nvme_raid_0`) | Tens of GB/s per node at PCIe Gen4 and Gen5 speeds | Node-local dataset caching (`hostPath`, AIStore, Alluxio, Fluid or JindoFS) to absorb small-file metadata and epoch re-reads |
| **Tier 2: parallel file system** | Dedicated RDMA fabric: WEKA, Lustre (DDN EXAScaler or FSx), IBM Storage Scale (GPFS), VAST Data | Hundreds of GB/s to multi-TB/s cluster-wide | High-speed `ReadWriteMany` (`RWX`) streaming and synchronous checkpoint bursts from `1,000+` GPUs across metadata (MDS) and object (OSS) servers |
| **Tier 3: object store** | On-premises (MinIO, Ceph RGW, FlashBlade, Scality) or cloud (S3, GCS) | Horizontally scaled for multi-petabyte capacity | Long-term raw data lake, cold checkpoint archive, and model registry backing store |

A practical question follows from the table. When a training job slows down, which tier is it waiting on? The answer decides where you look. A stall between Tier 1 and Tier 0 points at the cache or the PCIe path. A stall between Tier 2 and Tier 1 points at the parallel file system or its fabric. Only then should you look at the object store, which is usually the slowest tier and the least connected to the job's hot path.

GPUDirect Storage depends on two pieces. The first is the `nvidia-fs.ko` kernel module. The second is the user-space cuFile library, which is configured by `/etc/cufile.json`. A container mounts a parallel file system volume through a CSI driver such as `csi.weka.io`. The cuFile library then intercepts file reads and writes, and it registers GPU BAR1 memory directly with the storage NIC or local NVMe controller.

```text
GPUDirect Storage (GDS) and container volume configuration:
- Kernel modules verified in lsmod: nvidia_fs (217088 bytes) alongside nvidia (42188800 bytes)
- Host platform check utility: /usr/local/cuda/gds/tools/gdscheck -p
- User-space configuration: libcufile.so with CUFILE_ENV_PATH_JSON=/etc/cufile.json (mounted via ConfigMap)
- /etc/cufile.json parameters:
  * max_device_pinned_mem_size_kb: 33554432 (32 GiB of pinned GPU memory for DMA buffers)
  * use_poll_mode: false | poll_mode_max_size_kb: 4 (4 KB threshold when polling is enabled)
  * allow_compat_mode: false (disables silent fallback to the slow POSIX CPU page cache during validation)
- Kubernetes StorageClass and Pod mounts:
  * CSI provisioner: csi.weka.io with reclaimPolicy: Retain
  * Shared memory volume: /dev/shm backed by emptyDir (medium: Memory, sizeLimit: 400Gi, replacing the 64 MiB default)
  * Tier 1 scratch cache: /mnt/nvme_raid_0/ai_scratch or Fluid dataset caching for locality-aware scheduling
```

Run the platform check and confirm the module before you rely on these mounts. Before you blame the training code for slow batches, check whether the storage path is still copying data through the CPU. A slow batch can come from the code, the mount or the fabric, and the platform check tells you which one to suspect first.

### Commands and configurations that matter

#### 1. Deploying the NVIDIA Network Operator with Helm

Suppose you deploy the Network Operator onto a cluster that has no drivers installed yet. A single Helm values file enables the operands. It deploys the MOFED driver and loads the peer-memory module. It exposes Mellanox ConnectX adapters under `rdma/rdma_shared_device_a`. It also enables the SR-IOV Network Operator and installs Multus CNI. The values file is the list of switches and settings that the chart reads when it renders the Kubernetes objects.

Save the values below as `values-network-operator.yaml`. The install commands after it add the NVIDIA Helm repository and deploy the chart into the `nvidia-network-operator` namespace. A namespace is the Kubernetes boundary that groups related objects, so the operator's Pods stay separate from your workloads. These commands are not tested on live hardware.

```yaml
# values-network-operator.yaml (volume 06 section 5.2, not tested on live hardware)
nfd:
  enabled: true
sriovNetworkOperator:
  enabled: true
deployCR: true
ofedDriver:
  deploy: true
  version: "24.07-0.6.1.0-0"
nvPeerDriver:
  deploy: true
rdmaSharedDevicePlugin:
  deploy: true
  resources:
    - name: rdma_shared_device_a
      vendors: ["15b3"]
secondaryNetwork:
  deploy: true
  multus:
    deploy: true
```

```bash
# Install the NVIDIA Network Operator into the nvidia-network-operator namespace (not tested on live hardware)
helm repo add nvidia https://helm.ngc.nvidia.com/nvidia
helm install network-operator nvidia/network-operator \
  -n nvidia-network-operator --create-namespace \
  -f values-network-operator.yaml
```

After the install, check the operator's Pods and the NicClusterPolicy before you schedule any RDMA job. The values file says what you asked for, and the cluster status says what was actually built on each node.

#### 2. Configuring lossless RoCEv2 switch ports and capturing congestion packets

Picture an Ethernet switch that drops RoCEv2 packets under load. When that happens, distributed training throughput collapses. Network engineers set ECN marking thresholds well below the PFC pause threshold on traffic class 3. A traffic class is the label that decides which queue a packet joins inside the switch. Receiving NICs then send congestion notification packets back to the senders. DCQCN slows transmission smoothly, before ingress buffers fill completely.

The sample below is an illustrative Mellanox Onyx configuration for lossless RoCEv2 on priority 3. Onyx is the switch operating system that these commands belong to. Read the first line for the ECN thresholds, and then the lines that turn on the pause mechanism for the same priority.

```text
# Illustrative Mellanox Onyx switch configuration for lossless RoCEv2 on priority 3 (not tested on live hardware)
switch (config) # interface ethernet 1/1-1/32 traffic-class 3 congestion-control ecn minimum-absolute 150 maximum-absolute 1500
switch (config) # dcb priority-flow-control enable force
switch (config) # dcb priority-flow-control priority 3 enable
switch (config) # interface ethernet 1/1 dcb priority-flow-control mode on force
switch (config) # interface ethernet 1/1-1/32 traffic-class 3 bind strict-priority
```

The two ECN values control when senders begin to slow down. Think of the switch queue as having two marks on its wall. Below the lower mark, the queue is healthy and nothing happens. Between the two marks, the switch starts stamping packets so senders can ease off. Above the upper mark, the queue is nearly full and marking is certain. Pause frames are the emergency brake after that, and the goal of the settings is to pull the senders back before the brake is needed.

The commands below cover two jobs. One inspects RoCEv2 packets on UDP port 4791. The other checks the InfiniBand fabric for flapping ports and symbol errors. Because RDMA bypasses the host OS kernel, `tcpdump` misses hardware-offloaded frames. Use hardware packet capture with `ibdump`, or a switch mirror port, instead. A mirror port copies every packet from one switch port to a capture host, so the capture sees traffic that never reached the kernel. These commands are not tested on live hardware.

```bash
# 1. Capture RoCEv2 UDP port 4791 headers (use ibdump or switch SPAN for kernel-bypassed RDMA) (not tested on live hardware)
sudo tcpdump -i eth2 -nn -e -v udp port 4791

# 2. Query InfiniBand fabric symbol errors and flapping ports across 1000 packets (not tested on live hardware)
ibdiagnet -c 1000
```

#### 3. Upgrading the Network Operator and checking NicClusterPolicy

An upgrade of the Network Operator touches the network stack of every GPU node, so plan it like a driver change. The operator is installed with Helm, but Helm does not normally upgrade custom resource definitions. The chart therefore ships a hook that applies the new definitions before the upgrade, and the hook is on by default. If your team manages definitions through its own pipeline, set `upgradeCRDs: false` in the chart values and apply them yourself.

The commands below follow the chart's documented path. Pull the chart for the target version, apply the definitions, then run the upgrade with a values file you have reviewed. Replace the version placeholder with the release you chose, and keep the same placeholder in each command so the files match. These commands are not tested on live hardware.

```bash
helm pull nvidia/network-operator --version <VERSION> --untar --untardir network-operator-chart

kubectl apply -f network-operator-chart/network-operator/crds \
              -f network-operator-chart/network-operator/charts/sriov-network-operator/crds

helm show values nvidia/network-operator --version=<VERSION> > values-<VERSION>.yaml

helm upgrade -n network-operator network-operator nvidia/network-operator \
              --version=<VERSION> -f values-<VERSION>.yaml
```

The vendor chart documentation says that upgrade capabilities are limited and that a containerized OFED driver needs extra manual actions. It does not list them, so read the release notes for your target version before you touch a production pool. Upgrade one node pool first, and run `ib_write_bw` between two Pods before you continue. A node pool is a group of nodes with the same hardware, and testing one pool first keeps a bad upgrade contained.

After the upgrade, read the state of the policy object. The operator acts only on a NicClusterPolicy named `nic-cluster-policy`, and it ignores any other name. Its `status.appliedStates` field lists one entry per component, and the top-level `status.state` is ready only when every component is ready. A component that your policy does not define shows the state `ignore`, which is normal.

```bash
kubectl get nicclusterpolicy nic-cluster-policy -o jsonpath='{.status.state}{"\n"}'
kubectl get nicclusterpolicy nic-cluster-policy -o jsonpath='{range .status.appliedStates[*]}{.name}{" "}{.state}{"\n"}{end}'
```

Two failure cases are worth knowing. A policy with the wrong name never reconciles and shows no status, so check the name first. A policy stuck in a not-ready state points to one component in `appliedStates`, and the Pods of that component hold the reason in their events. Before you change a component, find the one that is not ready and read its Pod events. Changing several components at once makes it impossible to tell which change helped.

### How it fails

Picture a training run that hangs or slows down on the network or storage fabric. From the GPU side, the symptoms look identical. A GPU at low utilization could be waiting on any of the three fabrics, so the GPU dashboard alone cannot name the fault. Use switch pause counters, `ibstat` states, kernel stacks and system call profiles to isolate the exact fault boundary.

| Failure mode | Exact symptom and command evidence | Root cause boundary | Remediation |
|---|---|---|---|
| **1. RoCEv2 PFC circular buffer deadlock (`0%` GPU utilization, infinite hang)** | Distributed training freezes at `0%` GPU utilization; `ib_write_bw` hangs. Switch port counters show large `PFC Tx` and `Rx` pause counts with `0` data packets transmitted | Lossless Ethernet pause loop: switch A paused switch B, B paused C, C paused D, and D paused A, creating a cyclic buffer dependency | Enforce loop-free Clos topologies with no spine-to-spine cross-links, and enable the PFC watchdog (`50 ms` pause timeout) on switches and NICs so paused packets are dropped and the cycle breaks |
| **2. Erratic AllReduce step times (`10 ms` versus `500 ms`) at `20%–40%` average link utilization** | SNMP dashboards show `20%–40%` average link utilization, yet AllReduce step latency spikes from `10 ms` to `500 ms`. Switch counters show frequent PFC pauses but very few ECN marks and CNP (`0x81`) packets | Incast microbursts with the ECN threshold set too high: synchronized GPU bursts fill switch buffers in microseconds and trigger hard PFC pauses before reaching the ECN threshold | Stream microsecond buffer telemetry through NetQ or gNMI, and lower the switch `minimum-absolute` ECN marking threshold to `150` KB so CNPs throttle senders smoothly before PFC fires |
| **3. InfiniBand job startup takes minutes; `ibstat` stuck at `State: Initializing`** | `ibstat` on `mlx5_0` shows `Physical state: LinkUp` (`Rate: 200 (HDR)`), but `State: Initializing`; the UFM or OpenSM logs show continuous `Fabric Topology Changed` and heavy sweeps | Subnet Manager unreachable or a flapping cable: a degraded active optical cable or transceiver flaps up and down, forcing the Subnet Manager to recalculate routing tables continuously | Run `ibdiagnet -c 1000`, inspect `ibdiagnet2.pm` for `symbol_error_counter > 1000`, and administratively disable the flapping switch port until the cable or optic is replaced |
| **4. Cascading D-state node hang (load average `500+`, `0%` CPU, `kill -9` fails)** | `4` nodes in a `64`-node run drop off; SSH takes `30 s`; `top` shows a load average of `500+` with `0%` CPU; hundreds of `python3` processes sit in state `D`. `dmesg` logs `blocked for more than 120 seconds` in `rpc_wait_bit_killable` | Storage fabric link drop on a hard blocking mount: a degraded storage link (`symbol_error_counter > 1000`, or `DOWN` in `ibstat`) left the kernel filesystem client blocked in an uninterruptible lock, waiting for storage router acknowledgements | Hard-reboot wedged nodes through the BMC (`ipmitool chassis power reset`), replace the faulty storage fabric cable, and configure bounded timeouts on read-only dataset mounts so I/O errors fail cleanly |
| **5. Metadata server (MDS) CPU saturation at `5 GB/s` bandwidth (`85.12%` of time in `stat`)** | GPU SM activity drops from `95%` to `30%`; file system throughput is only `5 GB/s` on a `400 GB/s` array while the MDS CPU hits `100%`. `strace -c -p <PID>` shows `85.12%` of time in `stat` (`10,000` calls), `10.05%` in `openat`, `4.02%` in `close` and `0.81%` in `read` | The small file problem (`14` million `20 KB` `.png` files): every tiny image needs separate metadata calls (`stat`, `openat`, `close`) to the MDS before the `20 KB` read | Stop the job, stage small files on Tier 1 local NVMe (`/mnt/nvme_raid_0`), and repackage the dataset into contiguous WebDataset (`.tar`) or TFRecord shards (a `1 GB` shard of `50,000` images gives `280` tar files and cuts `stat` calls by `50,000x`) |
| **6. Operator ignores the policy (no status, no operands)** | `kubectl get nicclusterpolicy` shows a policy, but no `status` appears and no operand Pods start | The policy is not named `nic-cluster-policy`; the operator acts only on that exact name | Rename the object to `nic-cluster-policy`, reapply it, and confirm `status.state` changes |
| **7. Upgrade leaves the new CRD schema out of date** | After `helm upgrade`, applying a new NicClusterPolicy field fails validation, or the new operand version is missing | Helm does not normally upgrade CRDs, and the CRD hook was disabled (`upgradeCRDs: false`) without applying the new definitions | Apply the chart's CRD directories with `kubectl apply` before the upgrade, and keep the `upgradeCRDs` setting consistent with your pipeline |
| **8. Peer-memory module fails to register because the GPU stack loaded first** | GPUDirect RDMA does not activate; the NIC stays on host-staged transfers, and the peer-memory Pod logs a registration failure | Module load order: the NVIDIA GPU driver and peer-memory driver loaded before `ib_core` from the OFED stack, so the kernel symbols were not available | Let the operator load the OFED stack first, restart the node in the right order, and confirm with `lsmod` that `ib_core` is present before `nvidia-peermem` |
| **9. RoCEv2 ECN and CNP path does not slow senders** | ECN marks rise on the switch, but senders stay at full line rate and PFC pauses appear anyway | CNP packets are not reaching the sender, or DCQCN is disabled on the NIC, so the marks are sent but no one acts on them | Check the CNP path and DSCP mapping on both ends, and confirm DCQCN is enabled on the NIC; do not disable PFC to hide the symptom |
| **10. `tcpdump` shows no RoCEv2 packets while RDMA traffic flows** | `sudo tcpdump -i eth2 udp port 4791` prints nothing during a benchmark that is clearly running | RDMA traffic bypasses the host kernel, so the kernel capture point never sees it | Capture with `ibdump` on the HCA or with a switch mirror port instead |

Notice that each row starts from a symptom you can measure, then names the boundary where the fault sits. Begin with the cheapest evidence. Read the switch counters first, since they cost nothing to read. Next, read the `ibstat` state for the InfiniBand ports, and then the kernel log for the storage client. Only after those steps should you reboot a node or change a configuration. A reboot clears the evidence, so capture the counters and the kernel messages before you take that step.

### Common first mistakes

1. Treating the operator's `Running` Pods as proof that RDMA works. The Pods show that the components started. Only `ibstat`, `ib_write_bw` and the NCCL transport line prove that the fast path is in use.
2. Naming the policy anything other than `nic-cluster-policy`. The operator ignores it, and the cluster shows no status, which looks like a stalled install rather than a naming error.
3. Raising the ECN marking threshold to avoid marking. A higher threshold lets the queue reach the PFC pause point before any packet is marked, which turns smooth throttling into hard pauses.
4. Turning off PFC during a pause storm. PFC is the protection that stops drops. Disabling it turns a pause into packet loss, which RDMA recovers from only at a high cost.
5. Running `tcpdump` to debug RDMA. The kernel never sees most RDMA frames, so the capture is empty even when the link is busy.
6. Leaving the default `/dev/shm` at 64 MiB in a GPU Pod. Multi-process data loaders and NCCL shared-memory buffers need far more, so the job fails at start-up.
7. Setting `allow_compat_mode: true` during validation. The silent fallback hides a broken GDS path, so the storage stays slow and nobody sees why.

### Interview angles

1. "Why does one dropped RDMA packet stall thousands of GPUs, and what does the Network Operator change about that?"
   Start with the barrier. A synchronous collective makes every GPU wait for the last rank to finish its transfer. One loss triggers a hardware retransmission timeout on one path, and every other GPU waits at the barrier. The Network Operator does not remove that risk. It makes the driver, the peer-memory bridge and the device plugins consistent on every node, so the fabric runs the lossless configuration you designed. The lossless part still depends on PFC, ECN and DCQCN being set correctly on the switches.
2. "A team says RDMA is slow on a RoCEv2 cluster. Walk through how you prove which layer is at fault."
   Check the physical layer first with `ethtool -S` and the FEC counters. Then check whether the traffic class lands in the lossless priority, and whether ECN marks and CNPs appear. Look for pause storms and trace them to the root port. Last, confirm GPUDirect with a device-memory benchmark. Each step rules out a layer, so the team does not tune the wrong one.
3. "Why would you not put GPU training data on the parallel file system's metadata path by default?"
   Each small file costs separate metadata calls, and those calls can saturate the metadata server long before the data bandwidth limit is reached. Packing samples into large shards, such as WebDataset tar files, turns many small metadata calls into a few large sequential reads. Local NVMe caching then handles the repeated epoch reads.

### Checkpoint questions (part 6.34)

<details>
<summary>**1. What is straggler amplification in distributed AI training, and why does it make packet loss far more expensive than in web microservices?**</summary>

Consider a synchronous collective, such as AllReduce, AllGather and ReduceScatter. Every GPU waits at a barrier until the last rank finishes its transfer. So one dropped packet on one link can force one GPU into a retransmission timeout. The other GPUs in the collective then stall idle. That synchronization spreads a single link delay across the whole cluster, and Model FLOPs Utilization (MFU) drops sharply as a result.
</details>

<details>
<summary>**2. What are the four core RDMA queue and memory primitives used by ConnectX HCAs?**</summary>

1. **Queue pairs.** These are the communication endpoints, each made of a send queue and a receive queue.
2. **Work requests.** The application posts these hardware instructions to the send or receive queue, such as RDMA write or send.
3. **Memory regions.** These are pinned, non-pageable host or GPU BAR1 memory regions. The NIC registers them for direct DMA.
4. **Completion queues.** These are hardware queues where the HCA posts completion notifications once work requests finish.
</details>

<details>
<summary>**3. What are the five node-level components deployed and reconciled by the NVIDIA Network Operator?**</summary>

1. **MOFED or DOCA-OFED driver DaemonSet (`ofedDriver`).** Compiles or loads `mlx5_core`, `ib_core` and `ib_uverbs` into the host kernel.
2. **NV Peer Memory DaemonSet (`nvPeerDriver`).** Loads `nvidia-peermem`, which bridges `ib_core` and the NVIDIA GPU driver for GPUDirect RDMA.
3. **RDMA shared device plugin (`rdmaSharedDevicePlugin`).** Exposes shared RDMA HCA resources, such as `rdma/rdma_shared_device_a` for PCI vendor 15b3.
4. **SR-IOV Network Operator and device plugin (`sriovNetworkOperator`).** Manages `SriovNetworkNodePolicy` virtual function creation and device allocation.
5. **Secondary network stack (`secondaryNetwork`).** Deploys Multus CNI, secondary CNI plugins and Whereabouts IPAM.
</details>

<details>
<summary>**4. In what order must Mellanox OFED and the NVIDIA GPU driver with nvidia-peermem be initialized on a host, and why?**</summary>

Mellanox OFED loads first, then the NVIDIA GPU driver, and then `nvidia-peermem`. The reason is symbol linking. The peer-memory module uses kernel symbols exported by `ib_core` from MOFED and by `nvidia.ko`, and it needs both to register GPU BAR1 peer memory. If MOFED is not loaded first, that registration fails.
</details>

<details>
<summary>**5. Compare the packet framing headers of native InfiniBand versus RoCEv2 from outer header to inner checksum.**</summary>

- **InfiniBand.** Its outer header is a local routing header of 8 bytes. Across subnets, an optional global routing header of 40 bytes follows it. Then comes a base transport header of 12 bytes. After the payload, InfiniBand appends an invariant CRC of 4 bytes and a variant CRC of 2 bytes. The total framing is 26 bytes without the global routing header, or 66 bytes with it.
- **RoCEv2.** Its outer layer is an Ethernet L2 header, with an optional VLAN tag. Next come an IPv4 or IPv6 header and a UDP header with destination port 4791. Inside UDP, it carries a base transport header of 12 bytes, the payload, an invariant CRC of 4 bytes and an Ethernet FCS.
</details>

<details>
<summary>**6. What three Ethernet technologies are required to make RoCEv2 operate losslessly, and how do they interact?**</summary>

These three work together, and the order matters: marking and throttling come before pause frames.

1. **Priority flow control (IEEE 802.1Qbb).** It sends link-level pause frames upstream on a lossless priority class, such as priority 3, before a switch ingress buffer overflows.
2. **Explicit congestion notification.** The switch marks packets in the IP header when queue depth crosses a minimum threshold of 150 KB. That marking comes before the queue reaches the maximum threshold at 1500 KB.
3. **Data center quantized congestion notification.** When the receiving NIC sees an ECN-marked packet, it returns a congestion notification packet (`0x81`) to the sender NIC. The sender then throttles its transmission rate smoothly, before pause frames are needed.
</details>

<details>
<summary>**7. How does `ibstat` output differ between a healthy 200 Gbps InfiniBand HDR port and a healthy 400 Gbps RoCEv2 Ethernet port?**</summary>

Both ports must show an active logical state and a physical link-up state. The LID values are where you see the difference.

- **InfiniBand port.** It shows an InfiniBand link layer at 200 Gbps HDR, with a non-zero `Base lid: 32` and `SM lid: 1` that the centralized Subnet Manager assigns.
- **RoCEv2 port.** It shows an Ethernet link layer at 400 Gbps, with `Base lid: 0` and `SM lid: 0`. RoCEv2 uses distributed IP routing rather than an InfiniBand Subnet Manager.
</details>

<details>
<summary>**8. What does it mean if `ibstat` on an InfiniBand port shows `Physical state: LinkUp`, but `State: Initializing`?**</summary>

`Physical state: LinkUp` proves that the optical transceiver and fiber cable have light and layer-1 lock. `State: Initializing` means the InfiniBand Subnet Manager has not yet discovered the port or assigned it a local identifier. If you see that pattern, either the Subnet Manager daemon is down or fabric management traffic is blocked.
</details>

<details>
<summary>**9. When running `ib_write_bw -d mlx5_0 -i 1` across two nodes, what line-rate bandwidth should you expect on 200 Gbps HDR versus 400 Gbps NDR?**</summary>

Start from the raw line rate, which sets the ceiling you can expect. A 200 Gbps HDR link runs at 25 GB/s. After protocol headers, `ib_write_bw` reports about 23,500.2 MB/s peak and 23,450.5 MB/s average. A 400 Gbps NDR link runs at 50 GB/s. The source gives no measured NDR figure, so take the NDR number as a line-rate ceiling and measure your own link.
</details>

<details>
<summary>**10. What is a PFC deadlock in a RoCEv2 fabric, and what two mechanisms prevent or break it?**</summary>

A PFC deadlock forms when buffer dependencies loop back on themselves. Switch A pauses switch B, B pauses C, C pauses D, and D pauses A. Traffic then halts, with zero data packets transmitted while pause counters climb. Prevent it with a strictly loop-free Clos topology. Also enable the PFC watchdog on switches and NICs, so packets paused for longer than 50 ms are dropped and the cycle breaks.
</details>

<details>
<summary>**11. On an 8,000-GPU RoCEv2 cluster, NCCL AllReduce steps vary between 10 ms and 500 ms while average link utilization is only 20% to 40%. PFC pauses are high, but ECN marks are low. What is wrong and how do you fix it?**</summary>

Synchronized incast microbursts fill switch buffers within microseconds. The switch ECN marking threshold, set by `minimum-absolute`, is too high. Buffers reach the PFC threshold before ECN marks packets and triggers DCQCN rate reduction. Pause frames then halt traffic abruptly. The fix is to lower the switch minimum ECN threshold, so DCQCN throttling starts smoothly before PFC fires.
</details>

<details>
<summary>**12. Why can running `tcpdump -i eth2 udp port 4791` on a worker node miss RoCEv2 packets, and what should you use instead?**</summary>

RDMA on ConnectX NICs bypasses the kernel. RoCEv2 packets on UDP port 4791 move directly between the NIC and PCIe memory. They never reach the Linux kernel network tap where `tcpdump` listens. Instead, you can use the hardware sniffer tooling for the ConnectX HCA, such as `ibdump`, or use switch port mirroring.
</details>

<details>
<summary>**13. What causes an InfiniBand Subnet Manager (OpenSM or UFM) heavy sweep storm, and how do you isolate the faulty link?**</summary>

A heavy sweep storm starts with a degraded optical cable or transceiver. It flaps up and down, and the centralized Subnet Manager has to recompute the cluster routing tables again and again. To isolate it, run `ibdiagnet -c 1000`, then inspect `ibdiagnet2.pm` for the port with a high symbol error counter. Disable that port until the cable is replaced.
</details>

<details>
<summary>**14. What are the prerequisites and port-configuration steps for deploying the NVIDIA NetQ Operator in Base Command Manager 11?**</summary>

In Base Command Manager 11, NetQ 4.15 or later runs on either one compute node, exposed on NodePort 30029, or on three compute nodes, exposed through a virtual IP such as `10.141.255.253`. Each node needs at least 250 GiB of disk and 64 GiB of RAM, and Kyverno must be disabled. Before you run the setup wizard, shift the BCM port 8081 on the head nodes with `cm-cmd-ports --http 8083 --https 8084 && systemctl restart cmd`.
</details>

<details>
<summary>**15. What are the four storage tiers in an AI factory, and what is the HBM capacity and bandwidth progression from A100 to H100, H200 and B200?**</summary>

The four tiers are:

- **Tier 0 (GPU HBM).** It runs from 40 or 80 GB at 1.5 to 2.0 TB/s on A100, to 80 GB at about 3.35 TB/s on H100, to 141 GB at about 4.8 TB/s on H200, and to 192 GB at about 8 TB/s on B200.
- **Tier 1 (host NVMe cache).** Local PCIe NVMe drives provide it, such as 8 drives of 3.84 TB for 30.72 TB RAID 0 on DGX H100.
- **Tier 2 (parallel file system).** WEKA, Lustre, IBM Storage Scale or VAST Data supply it over RDMA, at hundreds of GB/s to multi-TB/s.
- **Tier 3 (object store).** S3, GCS, MinIO, Ceph RGW or FlashBlade provide petabyte-scale data lakes and cold archives.
</details>

<details>
<summary>**16. How does GPUDirect Storage improve dataset read and checkpoint write performance, and what kernel module and validation tool does it use?**</summary>

With standard POSIX I/O, data is copied from the NVMe drive or NIC into the CPU page cache in system RAM. Then it is copied a second time over PCIe into GPU HBM. GPUDirect Storage avoids that second copy. It uses the `nvidia-fs.ko` kernel module and `libcufile.so`, configured by `/etc/cufile.json`, to perform direct PCIe peer-to-peer DMA between storage targets and GPU memory. To validate it, run `lsmod | grep nvidia_fs` and `/usr/local/cuda/gds/tools/gdscheck -p`.
</details>

<details>
<summary>**17. In `/etc/cufile.json`, what do `max_device_pinned_mem_size_kb: 33554432`, `poll_mode_max_size_kb: 4` and `allow_compat_mode: false` control?**</summary>

- **`max_device_pinned_mem_size_kb: 33554432`.** Caps the total GPU memory pinned for GDS DMA buffers at 33,554,432 KB, which equals 32 GiB.
- **`poll_mode_max_size_kb: 4`.** Sets the largest I/O size, 4 KB, that uses CPU polling, and only when poll mode is on.
- **`allow_compat_mode: false`.** Disables silent fallback to the slow POSIX CPU page-cache path during validation, so broken GDS mounts fail immediately.
</details>

<details>
<summary>**18. Why must a Kubernetes Pod running 8 GPUs with WEKA CSI and GDS also mount an emptyDir with medium: Memory at /dev/shm (for example, sizeLimit: 400Gi)?**</summary>

By default, a Kubernetes container gets only a 64 MiB `/dev/shm` tmpfs mount. Multi-process PyTorch DataLoader workers and NCCL intra-node shared-memory buffers allocate large segments there. Without a large memory volume, the job can fail at start-up with a no-space error. A volume such as `sizeLimit: 400Gi`, backed by an emptyDir with medium: Memory, gives those allocations room.
</details>

<details>
<summary>**19. Why can `kill -9` not terminate Python training processes stuck in Linux state D (`rpc_wait_bit_killable` for more than 120 seconds, load average 500+, 0% CPU)?**</summary>

A process in Linux state D is in uninterruptible sleep. It sits inside a kernel system call, holding kernel locks, while it waits for hardware or network storage I/O. The kernel does not act on the signal until the I/O completes, times out, or the node is reset, because acting early could corrupt in-flight kernel state. So the process stays stuck until the I/O resolves, or the node is hard-reset with `ipmitool chassis power reset`.
</details>

<details>
<summary>**20. On a 400 GB/s parallel file system, a computer vision training job achieves only 5 GB/s while the metadata server hits 100% CPU and `strace -c` shows 85.12% of time in `stat()`. What is the root cause and architectural fix?**</summary>

The job reads 14 million individual 20 KB PNG files straight over the network. Most of its system call time goes to metadata. It spends 85.12% in `stat()`, 10.05% in `openat()` and 4.02% in `close()`. Only 0.81% goes to `read()`. The fix is to pack 50,000 images into each 1 GB WebDataset tar shard. That yields 280 tar files, cuts metadata server `stat()` calls by 50,000x, and restores streaming sequential reads.
</details>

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

## Sources

This chapter is built from seven source chapters of the handbook's AI networking and GPU Kubernetes material. Each part above names its own source in its Sources note. The source chapters are the NCCL topology chapter, the nccl-tests chapter, the NCCL debugging chapter, the GPUDirect RDMA and GPUDirect Storage chapter, the AI networking troubleshooting playbook, the secondary networks chapter, and the NVIDIA Network Operator chapter.

The numbers in the case studies, the benchmark tables and the incident timelines are worked-example values from those sources. They are not measurements from a live cluster in this book. The CLI commands and YAML manifests are marked as not tested on live hardware. The lab scripts named in the sources are not part of this book, so their outputs are reference lists.

### Uncertainties to verify before you rely on them

- The PyTorch default for `TORCH_NCCL_ASYNC_ERROR_HANDLING` (given as `3` in PyTorch 2.15) needs checking against your PyTorch release.
- The NCCL version numbers (2.21, 2.24, 2.31 and 2.32u1) and the NCCL 2.32u1 default of `NCCL_IB_GID_INDEX=AUTO` need checking against the NCCL release you run.
- The `NCCL_RAS_ADDR` variable, the `NCCL_RUN_DIAGNOSTICS` variable, the `TORCH_FR_BUFFER_SIZE` name and the RAS port 28028 need the same check.
- The `NCCL_TIMEOUT` and `NCCL_WATCHDOG_DUMP` names appear in older notes. This chapter says that NCCL has no such variables, and that the timeout belongs to the framework. Check that statement on your version.
- The 361.36 GB/s, 80% threshold in the nccl-tests material is a policy number, not a sourced measurement. Replace it with the figure from your own fabric.
- The dcgm-exporter 4.9.0 renaming of metrics (for example `DCGM_FI_DEV_GPU_UTIL` to `DCGM_FI_DEV_GPU_UTIL_RATIO`) needs checking against the exporter you run.
- The Llama 3 405B interruption breakdown has a percentage mismatch in one row of the source notes (30.1% and 35.3%). The table here uses the count-based percentages, which add up to the 64.0% GPU total.
- The fleet-scale and Llama-style incidents, the `1,000`-GPU timelines and the 4-node and 64-node storage cases are illustrative.
- The NDR `ib_write_bw` figure of about 47 to 48 GB/s in one checkpoint answer is a line-rate ceiling, not a measured result in the source.
- The thermal and ECC thresholds (0.20 degrees Celsius per second, and ten errors per hour) come from the source's operational rules and need review against your hardware policy.
- Some failure-mode rows in the playbook and the Network Operator chapter were added from the source's own rules during the rewrite. They are not separate incident records.
- Switch-side commands (Onyx, Cumulus and UFM syntax) are illustrative, and their exact syntax needs checking on the switch OS version you run.
- Custom resource API versions (for example the SR-IOV and NicClusterPolicy objects) and the Network Operator version string change between releases, so check them against the chart and CRDs you install.
- The `upgradeCRDs` default of the Network Operator chart and the `nic-cluster-policy` name rule come from the chart documentation, and they have not been checked on a live cluster.
