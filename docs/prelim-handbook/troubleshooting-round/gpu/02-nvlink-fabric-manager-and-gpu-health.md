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

![NVLink, NVSwitch and Fabric Manager](/img/tr/gpu-02/10-fabric-manager.jpg)

*Figure 6.3.1. NVSwitch fabric, what Fabric Manager does and how a stopped service shows up.*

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


Two words come up again and again in this part. Scale-up means adding GPUs inside one server or rack that share a fast fabric. Scale-out means connecting many servers over a network. Latency is how long one small message takes to arrive. Bandwidth is how much data moves per second. A fabric can have excellent bandwidth and still feel slow for small messages. Collective operations send many small steps, so both numbers matter.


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

### How it fails

In simple words, these are the fabric failures seen most often. Each row gives the symptom a user sees, the evidence that proves the cause, and the fix.

When an intra-node NVLink mesh or scale-out RDMA fabric degrades, use the symptom and diagnostic evidence in the table below to isolate the root cause before replacing hardware. Read each row from left to right. The symptom is what a user sees, the root cause and evidence is what the logs and counters show, and the fix is the action that restores the fabric.

| # | Failure mode | Production symptom | Root cause & diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | `nvidia-fabricmanager` stopped, mismatched, or started after `kubelet` | After a node reboot or driver update, `nvidia-smi` shows 8 healthy GPUs, but `nccl-tests` bus bandwidth drops from `~800 GB/s` to `~90 GB/s` (or jobs fail P2P init). | `systemctl status nvidia-fabricmanager` is inactive/failed, or `nvidia-smi topo -m` shows `SYS`/`NODE` instead of `NV18`. On boot races, `kubelet` (`5.234s`) started before `nvidia-fabricmanager` (`15.234s`). | Lock `nvidia-fabricmanager-<branch>` to the exact driver version (`570.59 == 570.59-1`), enable `nvidia-fabricmanager.service`, and add `After=` + `Wants=nvidia-fabricmanager.service` drop-ins to `containerd` and `kubelet`. |
| 2 | `Xid 74` (NVLink Error) or failed NVSwitch ASIC on HGX baseboard | Multi-GPU training hangs at collective barriers or drops to `312 GB/s` on one pair; `dmesg` logs `NVRM: Xid ...: 74`. | `nvidia-smi nvlink --errorcounters`, `cmsh` `nvsm alerts`, and `dcgmi diag -r 2` show CRC/replay errors or dead NVSwitch ports. | Cordon the node and collect `/cm/shared/nvsm/<node>_*.tar.xz` (`nvsm health`). If a single SXM GPU failed, RMA the SXM FRU; if an on-board NVSwitch ASIC failed, RMA the full HGX baseboard via the OEM. |

The numbered list below covers more failures that show up in this part. Each one is a short symptom, cause and first check.

1. **Nodes look healthy after a reboot, but jobs are slow.** Fabric Manager did not finish before `kubelet` started pods. Check `systemd-analyze critical-chain kubelet.service`, then add the `After=` and `Wants=` drop-ins.
2. **`nvidia-fabricmanager` fails at start.** The Fabric Manager package and the driver are on different versions. Compare the two with `dpkg -l`, then install matching versions and lock them.
3. **`nvidia-smi topo -m` shows `SYS` where you expect `NV18`.** Traffic between two GPUs now crosses the CPU. Check whether Fabric Manager is active. If it is active, check for Xid 74 in the kernel log.
4. **A job hangs at a collective, and one NVLink pair reports errors.** A link or a switch port is failing. Compare the error counters on both ends of the link before you pick a part to replace.
5. **A GPU works alone but a multi-GPU job fails with a peer mapping error.** Fabric Manager is not running, or the NVSwitch state is not `Completed`. Restart Fabric Manager after the version check, then rerun the job.

#### Common mistakes (part 6.3)

- Checking only `nvidia-smi` output. It lists GPUs even when the NVLink fabric is down.
- Setting `Wants=` without `After=` in the systemd drop-in. The order stays wrong.
- Upgrading the driver package and leaving Fabric Manager on the old version, or the reverse.
- Replacing an SXM GPU when the real fault is a failed NVSwitch ASIC on the baseboard.
- Starting a slow multi-node job debug with Python code. Check the hardware layers first.
- Running a full `nvsm` dump on a node in production during peak load without a plan. A full dump takes about 15 minutes.

### Checkpoint questions (20)

<details>
<summary>**1. Why does an 8-GPU HGX baseboard require `nvidia-fabricmanager.service` to use NVLink, whereas a 2-GPU PCIe NVLink bridge pair does not?**</summary>

A two-GPU PCIe bridge wires two GPUs directly together point-to-point and is initialized by the GPU kernel driver. An eight-GPU HGX baseboard routes all 18 NVLink lanes from each GPU into four on-board NVSwitch crossbar ASICs. Those switch ASICs require Fabric Manager to discover switches, train ports, and program unicast and NVLS SHARP routing tables before any GPU-to-GPU transfer can cross the switch fabric.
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

![GPU health: Xid, ECC and what to do](/img/tr/gpu-02/01-gpu-health-xid-ecc.jpg)

*Figure 6.4.1. Xid codes, ECC and row remapping, the dcgmi diag ladder, and the watch, drain or RMA decision.*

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

#### Common mistakes (part 6.4)

- Reading the average GPU utilization as health. A stalled GPU can show full utilization.
- Alerting on the lifetime SBE total. Use the weekly delta instead.
- Running `--gpu-reset` on a Tier 3 GPU and putting it back to work.
- Setting `failurePolicy` or alert rules from a copied threshold without checking your own telemetry for a week.
- Killing a process that is doing real work to free a device, instead of finding out why it holds the device.
- Forgetting that a healthy-looking GPU that has fallen off the bus sends no alert. Count GPUs as well as reading health.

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
<summary>**4. Summarize the four diagnostic levels of dcgmi diag and state when each is used.**</summary>

Level 1 runs in seconds as a non-invasive software and deployment check for daily readiness probes. Level 2 runs in roughly 2 minutes for deployment plus basic hardware and memory integration checks. Level 3 runs in roughly 15 minutes as an invasive hardware and stress suite covering memory, PCIe, power, and thermals. Level 3 is the mandatory Known-Good Validation gate before returning a repaired or Tier 3 Xid GPU to production, while Level 4 is an extended burn-in test for new cluster acceptance.
</details>

<details>
<summary>**5. Contrast Single-Bit (SBE) and Double-Bit (DBE) ECC memory errors, and explain the difference between Volatile and Aggregate ECC counters.**</summary>

An SBE is a correctable 1-bit flip that hardware detects and fixes on the fly without crashing the job. A DBE is an uncorrectable 2-bit flip that cannot be reconstructed by ECC math, raising Tier 3 Xid 48 and halting execution. Volatile counters reset on GPU reset or reboot, whereas Aggregate counters persist across reboots in the GPU's non-volatile infoROM.
</details>

<details>
<summary>**7. How does the Ampere, Hopper, and Blackwell Hardware Row Remapper differ from legacy Page Retirement, and how do you read its 640-bank histogram?**</summary>

Legacy Page Retirement blacklists memory pages in software, slightly shrinking usable memory capacity. The Hardware Row Remapper remaps a degraded HBM row to a spare row inside the same HBM bank in hardware via Xid 63 without reducing usable capacity. Summing the five availability buckets gives 640 total banks, where 630 banks in the Max bucket still have full spare capacity and no remapping failure has occurred.
</details>

<details>
<summary>**9. List the Xid codes in Tier 1, Tier 2, and Tier 3 of the triage framework, and state the response rule for each tier.**</summary>

Tier 1 covers informational and self-healing events where the GPU keeps running; log and track weekly rate trends and schedule preventive maintenance if the rate triples week-over-week. Tier 2 covers process-recoverable faults; restart the affected pod, and escalate to the highest tier if the same GPU repeats the same code across unrelated applications. Tier 3 covers unrecoverable GPU hardware failures; page on-call, cordon and drain the node immediately, flag running job outputs, and run diagnostics or RMA.
</details>

<details>
<summary>**11. Contrast Xid 79, Xid 94, and Xid 95.**</summary>

Xid 79 is a Tier 3 fault where the GPU fell off the PCIe bus and no longer appears in `lspci`. Xid 94 is a Tier 2 contained uncorrectable ECC error where hardware isolated the fault to a single application, so only that application must be restarted while the GPU stays on the bus. Xid 95 is a Tier 3 uncontained ECC error where hardware could not isolate the blast radius, requiring immediate node drain and output invalidation just like Xid 48.
</details>

<details>
<summary>**13. How do you triage an Xid 31 storm on a production node?**</summary>

First, check if the node is part of a multi-node MPI or NCCL job that is now stalled. Second, recognize Xid 31 as a GPU memory page fault caused by an application out-of-bounds pointer bug. Third, extract the offending host PID from `dmesg` and map it to the Kubernetes pod or Slurm job. Fourth, terminate the offending pod and have the developer run `compute-sanitizer --tool=memcheck` to locate the faulting source line.
</details>

<details>
<summary>**16. How do you recover a GPU after Xid 79 without rebooting the host, and what gate must pass before uncordoning?**</summary>

After cordoning and draining the node, remove the PCIe device node and trigger a bus rescan via sysfs. Verify the GPU re-enumerates in `lspci -vvv` at full Gen4 or Gen5 x16 link speed and width rather than down-training. Finally, reload the driver if needed and require `dcgmi diag -r 3` to pass all stages before uncordoning.
</details>

<details>
<summary>**17. How do asymmetric NVLink error counters isolate which of two GPUs caused an Xid 74 link-down?**</summary>

Inspecting `dcgmi nvlink -e` on both ends of the failed link between GPU 2 and GPU 3 showed 184,213 CRC errors and 92,104 replay errors on GPU 2 versus 0 errors on GPU 3. Because GPU 3 accumulated zero errors before going down, GPU 3 is healthy and the physical fault is isolated to GPU 2's NVLink transceiver or baseboard trace.
</details>
