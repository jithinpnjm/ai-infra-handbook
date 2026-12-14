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

### 1. NCCL transports: P2P, SHM, NET (IB, RoCE, IBGDA, Socket), NVLS and CollNet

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

### 2. Production NCCL environment variables reference and filter grammar

#### Prefix and exact filter operators for `NCCL_SOCKET_IFNAME` and `NCCL_IB_HCA`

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

### Common first mistakes (6.28)

These are the five habits this chapter keeps coming back to. Each one is easy to fix once you can name it. Read the list once for the names, then read it again against the manifest you are about to launch.

1. Treating an unprefixed interface filter as an exact match. Without the leading `=`, NCCL reads `NCCL_SOCKET_IFNAME` tokens as prefixes, so the filter also catches the base interface's VLAN sub-interfaces. The result is a bootstrap connection on a network you did not intend. Use `=` for exact inclusion, `^` for prefix exclusion, and `^=` for exact exclusion.
2. Tuning socket thread variables to speed up InfiniBand RDMA. `NCCL_NSOCKS_PERTHREAD` and `NCCL_SOCKET_NTHREADS` affect only the NET/Socket TCP path. They have no effect when NCCL runs over NET/IB RDMA, so changing them will not help an RDMA job. Setting their product above 64 also breaks the hard per-communicator socket limit.
3. Leaving debug tracing or a peer-to-peer disable flag in a production manifest. `NCCL_P2P_DISABLE=1` forces all intra-node NVLink traffic through host shared memory. `NCCL_DEBUG=TRACE` serializes collective launches behind heavy console I/O. Use `NCCL_DEBUG=INFO` with `NCCL_DEBUG_SUBSYS=INIT,GRAPH,ENV` instead, so logging happens only once, during communicator initialization.
4. Writing topology XML by hand from scratch. Minimal snippets often omit the CPU architecture or PCIe link attributes that NCCL requires, and then NCCL rejects the file. Capture a real file first with `NCCL_TOPO_DUMP_FILE`, and edit the PCIe switch hierarchy from that baseline.
5. Re-creating NCCL communicators inside the training loop. Calling `init_process_group` and `destroy_process_group` on every step adds 48.0 ms of bootstrap overhead to a 0.5 ms collective. That mistake wastes 98.97% of step time. Creating 32 separate communicators on 32 GPUs can also stall startup for two to three minutes instead of two to three seconds.

Read these five against your own manifests, and remove any habit you find in them.

### Checkpoint questions (6.28)

<details>
<summary>**3. What is the difference between PIX, PXB, and PHB in nvidia-smi topo -m and NCCL path scoring?**</summary>

When you see PIX in the matrix, the path stays within a single PCIe switch (`class="0x060400"`). PXB crosses several cascaded PCIe switches, but it never reaches the CPU host bridge. PHB goes through the CPU PCIe host bridge or root complex inside one NUMA socket.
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
<summary>**17. Why should you set NCCL_IGNORE_CPU_AFFINITY=1 when launching multi-GPU jobs with taskset, Slurm, or MPI?**</summary>

If a process inherits a narrow mask, such as a single core, NCCL's background proxy threads are forced onto that one core and compete with each other. Bind the process to its NUMA domain and set `NCCL_IGNORE_CPU_AFFINITY=1`. NCCL can then spread its worker threads across all the cores of the local NUMA node.
</details>

<details>
<summary>**18. Why does a routine node reboot sometimes drop 8-GPU AllReduce busbw from ~800 GB/s to ~90 GB/s without crashing the training job?**</summary>

If `nvidia-fabricmanager` fails to start after a reboot, or an NVLink fails to initialize, NCCL falls back quietly. NVLink at 800 to 900 GB/s gives way to PCIe at roughly 90 GB/s across the pairs. The log shows `NCCL INFO Using PCIe interface`, and the job keeps running rather than crashing.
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

### 2. nccl-tests architecture, CLI flags, and exact `algbw` versus `busbw` math

When you need to measure collective throughput without Python, autograd or storage getting in the way, run `nccl-tests` (the public repository is `https://github.com/NVIDIA/nccl-tests`). The suite compiles standalone C++ and CUDA binaries for each collective operation. That includes `sendrecv_perf`, `gather_perf`, `scatter_perf` and `hypercube_perf`. Each binary allocates device buffers, sets up the NCCL communicators and times the collective kernels in a tight loop.

Think of `nccl-tests` as a bench press for the collectives. The weight is the message size, the reps are the iterations and the rest between sets is the warmup. Nothing else is in the room, so when the bar moves slowly, you know the problem is in the collective and not in the training script.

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

Every figure in this block, including the 58.2 GB/s multi-node row and the 361.36 GB/s row with its 90 percent per-rail share, comes from worked arithmetic and not from a run on real hardware. Treat the 80 percent gate as unsourced policy.

Read this paragraph as a warning label on the example. The numbers are worked out from the formulas so you can practise the arithmetic. They are not a record of a measurement, and they should not be quoted as a fleet result.

In out-of-place mode, the send and receive buffers are separate GPU allocations. In in-place mode, the reduced output overwrites the input buffer, which matches PyTorch DDP gradient buckets. The `#wrong` column must be zero on every row. A non-zero count means the collective finished but corrupted floating-point values in transit. The cause may be faulty HBM, bad SRAM or broken buffer registration. Either way, that corruption makes the throughput figure worthless.

A simple way to remember the two modes is to think about a photocopy. Out-of-place is a copy onto a new sheet, so the original is kept. In-place is writing over the original page. DDP gradient buckets work the second way, which is why in-place mode is the one that matches them. The integrity column is the check that the page was not smudged along the way.

Do not report a bandwidth number from any run whose `#wrong` column is not zero.

A bandwidth number with errors is like a speed reading from a broken speedometer. It may look fast, but the instrument is lying. Discard the run, find the cause of the errors, and measure again before anyone uses the figure in a decision.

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

### Checkpoint questions (6.29)

<details>
<summary>**1. Why must you run `nvbandwidth` and `ib_write_bw` before running `nccl-tests` when troubleshooting a slow cluster?**</summary>

The `nccl-tests` binaries exercise the whole stack at once. That includes GPU HBM, PCIe switches, peer memory, NICs, cables, switch ASICs and NCCL algorithms. For example, if `all_reduce_perf` is slow and you skipped Tiers 1 and 2, you cannot tell which layer failed. The cause could be a downtrained PCIe Gen5 x8 link, a dirty optical cable, a missing `nvidia_peermem` module, or a software TCP socket fallback.
</details>

<details>
<summary>**3. Why is `iperf3` unsuitable for benchmarking a 400G InfiniBand or RoCEv2 fabric?**</summary>

The `iperf3` tool sends its data through the Linux kernel TCP/IP stack. That path adds socket buffer copies, context switches and CPU interrupt overhead, so the host CPU becomes the bottleneck well below 400 Gbps. The `perftest` binaries post Verbs work requests straight to the HCA and skip the OS kernel. That is why perftest checks the wire, and nccl-tests checks the collectives.
</details>

<details>
<summary>**5. In `ibstat`, what does it mean when a port shows `Physical state: LinkUp` but `State: Initializing`?**</summary>

A physical state of LinkUp means the optical transceiver, laser and cable have locked at layer 1 with the switch port. A logical state of Initializing, rather than Active, means the InfiniBand Subnet Manager has not yet assigned a LID or programmed the forwarding tables. A LID is the local address the subnet manager gives each port. Read both states together, because either one alone can mislead you.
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
<summary>**12. What is the difference between `NCCL_RUN_DIAGNOSTICS=1` and `ncclras`, and which NCCL versions introduced them?**</summary>

`NCCL_RUN_DIAGNOSTICS=1` came in NCCL 2.31. It runs active hardware and P2P checks during communicator initialization, before the workload starts. `ncclras` came in NCCL 2.24 and listens on port 28028. You query it while a job runs or hangs. It reports `MISMATCH` for ranks with lagging collective counts, or `INCOMPLETE` for dead or unresponsive ranks. Use the first before a job runs, and the second when a job is already stuck.
</details>

<details>
<summary>**13. Why does measuring iteration time immediately after `dist.all_reduce` fail to identify a compute or dataloader straggler?**</summary>

`dist.all_reduce` is a synchronous collective barrier. Fast ranks that finish their forward and backward passes in 125 ms block inside the collective until the slow rank, which takes 1,250 ms, arrives. Every rank then reports about 1,250 ms, so the straggler is hidden. Call `torch.cuda.synchronize()` and record each timestamp *before* you enter the collective. A timer placed in the right spot shows the slow rank in its own numbers.
</details>

<details>
<summary>**17. Why can a GPU show `99%–100%` utilization in `nvidia-smi` while achieving only `17%–22%` Model FLOPs Utilization (`MFU`)?**</summary>

The `nvidia-smi` GPU utilization metric reports the share of sampling intervals in which at least one CUDA kernel was active. A GPU spinning inside an `ncclKernel_AllReduce` wait loop, or running thousands of small memory-bound kernels, still shows 100% utilization. Its Tensor Cores may sit mostly idle, though. Check real efficiency with MFU, and confirm it with Nsight Compute: `ncu --metrics sm__throughput.avg.pct_of_peak_sustained_elapsed`. Utilization tells you the GPU is busy, while MFU tells you the work is useful.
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

### 2. `ncclResult_t` error codes (0 to 6), `/dev/shm` exhaustion, and layer 1 and 2 bootstrap failures

When an unrecoverable fault hits, NCCL usually aborts with an explicit status code instead of hanging in silence. That code matters. Misread it, and you will send an application bug to the network team, or a hardware fault to the software developers.

Think of the return code as a short note left by the subsystem that failed. A good note tells you where to look, and a misread note sends the investigation to the wrong team. The table below turns each note into a starting point you can act on in the first minutes of an incident.

NCCL defines seven standard `ncclResult_t` codes, numbered 0 to 6. A non-blocking operation that is still running returns `ncclInProgress=7`. Each code maps to one C enum name, one human-readable string from `ncclGetErrorString()`, and one originating subsystem.

The seven codes form a simple scale. Zero means the operation worked. Codes one to six each name a different kind of failure, from an unhandled device error through a bad argument to a dead peer. The last value, seven, is not a failure at all. It means the call has been accepted and is still running, which matters when you read a log that appears to stop.

#### Container `/dev/shm` `64 MiB` exhaustion leads to `ncclSystemError` (code 2, errno 28)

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

### 3. Layer 3 triage: watchdog timeouts, PyTorch Flight Recorder, NCCL RAS (port 28028) and active diagnostics

#### Understanding the ProcessGroupNCCL watchdog and heartbeat monitor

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

#### NCCL 2.24+ RAS (`ncclras` on port 28028), NCCL 2.31+ active diagnostics, and `NCCL_DEBUG`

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

### Commands and configurations that matter (6.30)

The block below collects the launch environment and the checks in four groups. Each group matches one layer of the debugging ladder in the Basics section.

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

### Common first mistakes (6.30)

1. **Debugging the rank that printed the watchdog timeout or `ncclRemoteError`.** The first rank to time out is usually the fastest one, so you should not start there. It reached the barrier earliest, then waited the full timeout. Look at `ncclras -v`, the Flight Recorder ring buffer or the debug logs instead. Find the rank with the lowest collective operation count or the missing sequence ID.
2. **Setting a multi-hour timeout or inventing variables that do not exist.** NCCL has no timeout or watchdog dump variable, because timeouts belong to ProcessGroupNCCL. A 12-hour timeout never fixes a code deadlock or a dead GPU on Xid 79. If you set one, it only burns thousands of idle GPU-hours before the job aborts.
3. **Leaving `NCCL_P2P_DISABLE=1`, `NCCL_SHM_DISABLE=1` or `NCCL_DEBUG=DEBUG` in production scripts.** Disabling P2P or SHM during troubleshooting pushes intra-node NVLink traffic onto host CPU bounce buffers or kernel sockets. Bandwidth falls from hundreds of GB/s to tens of GB/s. Latency rises from a few microseconds to tens of microseconds.
4. **Hard-coding `NCCL_IB_GID_INDEX=3` or the legacy `NCCL_ALGO=CollNet`.** Modern NCCL defaults the RoCEv2 GID index to AUTO, and a hard-coded index 3 breaks nodes whose GID tables differ. CollNet algorithms are named `CollnetDirect` and `CollnetChain` from NCCL 2.14 onward. NCCL 2.24 and later fail when they receive an invalid algorithm token.
5. **Measuring per-GPU iteration time after `dist.all_reduce()`.** AllReduce is a barrier, so post-collective timestamps look nearly identical on every rank, and you learn little from them. Call `torch.cuda.synchronize()` before the collective to measure the real compute and data-loading arrival time.
6. **Confusing Xid 94 or Xid 63 with PCIe bus failures, or MIG mode with hardware defects.** Xid 79 means the GPU fell off the PCIe bus. Xid 31 is a GPU MMU or DMA page fault. Xid 94 and Xid 63 are memory ECC signals. A MIG-enabled GPU with zero instances shows 0 MiB of total memory, and PIX topology between MIG slices is expected. Both are hardware isolation, not a broken GPU.

Each of these six mistakes shows up in a real incident review. Check your own runbooks and launch scripts against the list before the next production run, and remove any habit you find.

Keep this list close when you review a new job template. Most of these mistakes survive because they look reasonable in isolation. A review that asks, for each line, what evidence would prove it wrong is the simplest way to catch them early.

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
<summary>**4. Why does the Docker and Kubernetes default `/dev/shm` size of 64 MiB trigger `ncclSystemError` Error 28, and how much `/dev/shm` does an 8-GPU node require?**</summary>

The default is too small for this workload. An 8-GPU node with 16 channels, a 4 MiB buffer size, 2 MiB of control overhead per rank, and 2 communicators needs 1,056.0 MiB in `/dev/shm/nccl-*`. That is 16.5x the 64.0 MiB default. The result is ENOSPC Error 28 and `ncclSystemError` code 2. Mount `--shm-size=16g` in Docker, or an in-memory `emptyDir` with a 16Gi limit in Kubernetes.
</details>

<details>
<summary>**5. What log message appears when Linux `memlock` (`ulimit -l`) is too low on an InfiniBand or RoCEv2 node, and how do you fix it?**</summary>

NCCL logs `NCCL WARN Call to ibv_create_qp failed` or `Call to ibv_reg_mr failed`, because the RDMA driver cannot pin enough physical pages. Set soft and hard memlock to unlimited in `/etc/security/limits.conf`. Set `LimitMEMLOCK=infinity` in `slurmd.service` and in container specs. Then check `ulimit -l` inside a running job step to confirm the change took effect.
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
<summary>**18. When rank 3 lags at `opCount 4820` while ranks 0 through 2 wait at `opCount 4821`, what four checks prove that uneven data sharding, not NCCL, caused the timeout?**</summary>

Four checks separate uneven sharding from an NCCL problem.

```text
1. Host process and kernel check: ps aux | grep python and dmesg | grep -i xid (alive, 0 Xids)
2. GPU telemetry check        : nvidia-smi -i 0 --query-gpu=utilization.gpu,temperature.gpu,power.draw (2% SM util, 61 C, 78.3 W)
3. Dataloader timing check    : next(iter(train_loader)) = 47.31 s on rank 3 vs sub-second on peers
4. Storage and shard check    : df -h /data (480G / 500G = 96% used) and du -sh /data/shard-3 /data/shard-0 (187G vs 41G = 4.56x imbalance)
```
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

### 3. PCIe topology, rail alignment and `NCCL_NET_GDR_LEVEL`

Picture a node that passes every module check and still runs slowly. The software is usually fine by then, and the cause is more often the wiring than the drivers.

Loading `nvidia-peermem` or dma-buf makes GPUDirect RDMA possible. It does not guarantee that NCCL uses it. The physical layout of the motherboard decides that for each GPU and NIC pair. If a GPU and a NIC sit on opposite sides of a CPU root complex or an inter-socket link, peer-to-peer DMA can stall or deadlock. So NCCL turns GPUDirect RDMA off on that path.

#### `nvidia-smi topo -m` distance codes and `NCCL_NET_GDR_LEVEL`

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
<summary>**4. How does `nvidia-peermem.ko` enable GPUDirect RDMA, and what happens if `cudaFree()` is called on a registered GPU buffer?**</summary>

`nvidia-peermem.ko` registers a peer-memory client with `ib_core` in MLNX_OFED or DOCA-OFED. It calls `nvidia_p2p_get_pages()` to pin the BAR1 physical pages and to program the NIC's MKey. If `cudaFree()` runs while a memory region is still active, the GPU driver triggers an `invalidate_callback` into `nvidia-peermem`. That callback invalidates the NIC key before the BAR1 pages are unmapped.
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
<summary>**10. Why do SR-IOV Virtual Functions require `intel_iommu=on iommu=pt` in GRUB on GPUDirect RDMA nodes?**</summary>

SR-IOV needs the IOMMU turned on through `intel_iommu=on`, so that Virtual Function device memory can be isolated and mapped into Pods or VMs. Setting `iommu=pt` puts the host IOMMU into passthrough mode. That mode skips dynamic DMA translation overhead and allows bare-metal PCIe P2P transfers between GPUs and NICs.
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

#### The first-10-minute incident protocol and evidence bundle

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

Row 2 shows the same pattern. It shows a rising ECN count, but only the CRC counters separate a bad cable from real congestion. Confirm the discriminating evidence first. Holding still for a few minutes while you collect the right counter is almost always cheaper than undoing a wrong change.

### Common first mistakes

These five mistakes look reasonable under pressure, and each one costs real time. Each one comes from a sensible goal, such as clearing a noisy dashboard or ending a slow job. The fix is to put the evidence step ahead of the change.

1. Resetting switch ports, clearing counters or rebooting servers before you capture baseline and follow-up counter deltas erases the exact evidence you need for a hardware RMA.
2. Treating an active link state or a clean `ping` test as proof of RDMA health ignores down-trained lanes, tail latency, queue pair transitions, GID indices and jumbo frames.
3. Disabling PFC during a pause storm, or raising the collective timeout to thirty minutes, causes massive packet loss or leaves a thousand GPUs idle for hours.
4. Measuring per-rank iteration time after `dist.all_reduce` hides the straggler, because every fast GPU blocks in the barrier while it waits for the slowest rank.
5. Opening an NVLink hardware RMA when `nvidia-smi topo -m` shows `PIX`, without checking MIG mode or comparing both peers in `dcgmi nvlink -e`, risks replacing a healthy GPU.

If you remember only one rule from this chapter, make it the first one: save the evidence before you change anything. Every other step depends on it. A correct diagnosis needs before-and-after counters, and a vendor RMA needs the same. Writing the evidence down as you go also helps the person who takes over the incident at shift change.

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
<summary>**4. In `ib_write_lat`, how can a path with normal average latency still cause severe collective slowdowns?**</summary>

Averages smooth over short micro-stalls. Suppose the 99.9th percentile jumps to nearly three times its baseline while typical latency stays flat. The synchronous collective then waits on that slowest tail completion, even though the average still looks fine.
</details>

<details>
<summary>**7. Why does `ping` succeed with zero packet loss while `ib_write_bw` fails with `Failed to modify QP to RTR`?**</summary>

`ping` sends small 64-byte ICMP packets through the Linux kernel stack. It never registers an RDMA memory region, never moves a queue pair to RTR, and never checks RoCEv2 GID index 3. It also never rides the lossless priority 3 queue, and it never tests 9000-byte jumbo frames across routed hops.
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
<summary>**12. In `dmesg -T`, you see Xid 92 followed six seconds later by Xid 45 and five seconds later by Xid 79. How do you interpret this sequence?**</summary>

`dmesg` prints the oldest entries first, so read from the top. Xid 92 came first, as the early warning of accelerating single-bit ECC errors. Xid 45 followed, when the driver cleaned up the context. Xid 79 was the terminal Tier 3 failure, when the GPU fell off the PCIe bus.
</details>

<details>
<summary>**15. How do you distinguish a starved straggler rank, a Python code deadlock, and a true fabric stall using `NCCL_DEBUG=INFO` or `ncclras`?**</summary>

Look at where each rank stops. In a starved or straggler failure, most ranks reach operation count `N` and wait, while one lagging rank sits at `N-1`. In a code-level deadlock, ranks freeze for good at different operation counts, because a conditional branch called mismatched collectives. In a true fabric stall, every rank reaches the same operation count and hangs together inside the network transfer.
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

### Commands and configurations that matter

The commands in this section are the manifests and checks behind the rest of the chapter. A platform team writes these files when it turns the design into a running cluster. The fields in each one tie back to the concepts you just read. Custom resource API versions change between releases, so check them against the version you install.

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

### Checkpoint questions (part 6.33)

<details>
<summary>**8. What is the role of the nvidia-peermem kernel module, and how do you check if it is loaded on a worker node?**</summary>

The `nvidia-peermem` module is the Linux kernel bridge that lets the Mellanox OFED RDMA subsystem register and DMA directly into pinned NVIDIA GPU BAR1 memory. To check that it is loaded, run `lsmod | grep nvidia_peermem` on the host.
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
<summary>**19. What are the three verification commands to prove a Pod's secondary RDMA network is working end to end?**</summary>

1. Run `kubectl exec -n <ns> <pod> -- ip addr show net1` to confirm Multus created the secondary interface and Whereabouts assigned it an IP.
2. Run `kubectl exec -n <ns> <pod> -- ls /dev/infiniband/` to confirm the device plugin mounted the InfiniBand or RoCE character devices.
3. Run `kubectl logs -n <ns> <pod> | grep "NCCL INFO"` to confirm NCCL logged `Using network IB` and `NET/IB/GDRDMA` rather than falling back to TCP sockets.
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

### Checkpoint questions (part 6.34)

<details>
<summary>**1. What is straggler amplification in distributed AI training, and why does it make packet loss far more expensive than in web microservices?**</summary>

Consider a synchronous collective, such as AllReduce, AllGather and ReduceScatter. Every GPU waits at a barrier until the last rank finishes its transfer. So one dropped packet on one link can force one GPU into a retransmission timeout. The other GPUs in the collective then stall idle. That synchronization spreads a single link delay across the whole cluster, and Model FLOPs Utilization (MFU) drops sharply as a result.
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
<summary>**8. What does it mean if `ibstat` on an InfiniBand port shows `Physical state: LinkUp`, but `State: Initializing`?**</summary>

`Physical state: LinkUp` proves that the optical transceiver and fiber cable have light and layer-1 lock. `State: Initializing` means the InfiniBand Subnet Manager has not yet discovered the port or assigned it a local identifier. If you see that pattern, either the Subnet Manager daemon is down or fabric management traffic is blocked.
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
