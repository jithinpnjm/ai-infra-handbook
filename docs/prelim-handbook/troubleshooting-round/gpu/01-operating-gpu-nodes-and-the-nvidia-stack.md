---
id: "tr-gpu-01"
title: "6.1 Operating GPU nodes and the NVIDIA software stack"
sidebar_label: "6.1 GPU nodes and NVIDIA stack"
sidebar_position: 1
description: "Reading nvidia-smi, topology, clocks and throttling on a GPU node, then the NVIDIA driver, CUDA toolkit, container toolkit and version compatibility rules, with console troubleshooting cases."
---

# 6.1 Operating GPU nodes and the NVIDIA software stack

A GPU node is a server with one or more graphics processors that run AI work. This chapter has two parts. Part 6.1 shows how to read the health of a GPU node, with the tool `nvidia-smi` and its clock, power and temperature signals. Part 6.2 shows how the NVIDIA software layers fit together, from the driver in the kernel up to the CUDA library that a Python program calls. Both parts end with the same kind of practice. You read the output, decide what it means and choose the next command.

The chapter covers what an SRE needs in a console troubleshooting round for a GPU cloud. Each topic is covered in full, so you do not need another book to follow it.

## 6.1 Operating GPU nodes: nvidia-smi, topology, clocks and throttling

### Basics before you start

In simple words, a GPU is a chip that does many small math jobs at the same time. AI training and inference run most of their math on GPUs. A GPU node is a server that holds several of these chips.

The tool `nvidia-smi` is the command-line view of the GPU. It ships with the NVIDIA driver. The driver is the software that lets the operating system talk to the GPU. `nvidia-smi` reads the driver and prints one line per GPU.

DCGM is the NVIDIA Data Center GPU Manager. It is a service that collects the same signals as `nvidia-smi`, and it sends them to a monitoring system such as Prometheus.

A few more terms come up in this part.

- PCIe. The Peripheral Component Interconnect Express bus. It is the wire-like path that connects the GPU to the server board.
- SM. Streaming multiprocessor. A block inside the GPU that runs many threads. An H100 has 132 SMs.
- Kernel. A function that runs on the GPU across many threads at once. The word also means the core of the operating system, so read the context.
- Utilization. The percentage that `nvidia-smi` reports as `GPU-Util`. It only says that a kernel was running during the sample window.
- Tensor Core. A special unit inside the GPU that does matrix math very fast.
- Clock. The speed of the GPU's internal timing. A lower clock means slower work.
- Throttling. When the GPU lowers its own clocks to protect itself from heat or power limits.
- Throttle bitmask. A single number where each bit is a yes or no flag for one throttle reason.
- ECC. Error-correcting code memory. It fixes small memory errors. Errors that cannot be fixed are called uncorrected.
- Xid. An error code that the NVIDIA driver writes to the kernel log.
- Persistence mode. A setting that keeps the GPU set up even when no program is using it.
- NUMA. Non-uniform memory access. A multi-socket server has several memory regions, and each one sits closer to some CPUs and some GPUs.
- Topology. How the GPUs, CPUs and links are wired to each other.

A tiny example makes this concrete. A training job shows 100 percent `GPU-Util` but runs slowly. `nvidia-smi` shows the clock at 1200 MHz instead of 1410 MHz. The clock is the clue. The GPU is busy, but it is busy at a lower speed, so you read the throttle reason next.

### 2. The three misleading metrics

An on-call engineer who reads GPU percentages the way they read CPU percentages will get every diagnosis wrong. A deadlocked job can show 100 percent utilization. A healthy job can show 95 percent memory from the first batch. A throttled card can look fully busy while it runs slowly. The three sections below take the three numbers one at a time. Each one starts with the trap it sets.

```mermaid
flowchart TD
    subgraph Lie1["The Utilization Lie: GPU-Util = 85%"]
        direction TB
        CaseA["Case A: 85% SM + 82% Mem BW<br/>2,048 samples/s: Memory-Bound"]
        CaseB["Case B: 85% SM + 15% Mem BW<br/>2,000 samples/s: Compute-Bound"]
        CaseC["Case C: 85% SM + 2% Mem BW<br/>0 samples/s: Spinning / Deadlocked"]
    end

    subgraph Lie2["The Memory Lie: 30.2 GB / 40.0 GB Used"]
        direction TB
        Alloc["Allocated: 28.4 GB Active Tensors"]
        Res["Reserved: 30.2 GB PyTorch Cache"]
        FreeDrv["Driver Free: 9.8 GB Untouched"]
        Reusable["Reusable Cache: 1.8 GB Empty"]
        TrueFree["True Headroom: 11.6 GB Available"]
    end
```

The two subgraphs show the same headline number hiding different realities. In the utilization case, three jobs share one percentage and have three different outcomes. In the memory case, one total splits into a working set, a cache and free space. Both patterns appear in the sections that follow.

#### 2.1 The utilization lie

In `nvidia-smi`, the `GPU-Util` column and the metric `DCGM_FI_DEV_GPU_UTIL` have a narrow definition. They report the share of the sample window in which at least one kernel was executing on the GPU. The number answers "was anything running", and it does not answer "how much of the chip was working".

That definition ignores how many SMs the kernel used and what its warps were doing. Picture an H100 SXM5 with 132 SMs. A kernel launched as one block occupies one SM and spins in a `while (flag == 0)` loop, waiting for a signal that never comes. The other 131 SMs are idle, and `nvidia-smi` still reports 100 percent, because a kernel is running. A memory-bound kernel whose math units wait on HBM reads also reports high utilization, for the same reason. Both cases look identical in the headline number, so the headline number cannot tell them apart.

dcgm-exporter 4.9.0 version note. dcgm-exporter 4.9.0 (2026-11-06) renamed many default metrics and changed some units. For example `DCGM_FI_DEV_GPU_UTIL` (percent) became `DCGM_FI_DEV_GPU_UTIL_RATIO` (0 to 1), and `DCGM_FI_DEV_FB_USED` (MiB) became `DCGM_FI_DEV_FB_USED_BYTES`. The metric names in this part are the 4.8.x names. On a 4.9.0 exporter, use the full rename list in the dcgm-exporter release notes, and change thresholds together with the unit.

The note above matters because a threshold written for the old unit silently means something else after an upgrade. A rule that fires at 80 on a percent metric will never fire on a ratio metric whose values stay between 0 and 1. When you change an exporter version, change the rule and the unit in the same commit.

The table shows two A100-PCIE-40GB nodes with the same 85 percent utilization and very different outcomes. Rows one and two are the same node type running different work. Rows three and four are a two-GPU job where one card is healthy and the other is stuck. The function `evaluate_utilization_regime()` in `code/part10/gpu_node_ops.py` encodes the rule that separates these cases.

| Scenario | SM utilization | Memory used, temperature | Memory bandwidth activity | Throughput | Diagnosis |
|---|---|---|---|---|---|
| Compute-bound run | 85% | 32 GB of 40 GB, 65°C | Low to moderate | 2,000 samples/s | Healthy compute-bound execution. |
| Memory-starved run | 85% | 32 GB of 40 GB, 65°C | Starved | 150 samples/s | More than 13 times slower at identical `GPU-Util`. |
| GPU 0 in a two-GPU job | 85% | 32 GB of 40 GB, 65°C | 82% | 2,048 samples/s | Healthy memory-bound training. |
| GPU 1 in the same job | 85% | 32 GB of 40 GB, 65°C | 12% | 180 samples/s | Stuck in a synchronization wait loop. |

The key is the memory bandwidth column. It is the only column that differs between the two rows that look the same on utilization. When the numbers come back this way, do not ask whether the GPU is busy. Ask what it is busy doing, and the bandwidth column is where that answer lives.

#### 2.3 The memory lie

When `nvidia-smi` shows 30.2 GB used on a 40 GB GPU, the natural reaction is to fear an out-of-memory crash. Usually that number includes memory the framework is holding for reuse. Think of it as a warehouse that keeps empty pallets stacked by the door. The pallets count as used floor space, even though they are empty and can be reused immediately.

Calling `cudaMalloc` is slow because it updates page tables and can synchronize the device. PyTorch avoids paying that cost every step with a caching allocator. An allocator is the code that hands out memory blocks. This one requests memory from the driver on demand, in blocks. When a tensor is freed, it keeps the block in its own pool for the next batch instead of handing it back. A tensor is a multi-dimensional array of numbers, the basic data type in PyTorch. The pool therefore grows to match the job's peak needs and stays there.

Do not confuse this with a fixed upfront grab. PyTorch does not claim a large share of the card when it starts. JAX does. Its default preallocates 75 percent of GPU memory at startup. vLLM also preallocates, by design, up to the fraction set by `gpu_memory_utilization`. vLLM is an inference server for large language models, and the setting controls how much GPU memory it reserves.

```text
Example on a 40.0 GB GPU:
  Total GPU memory:                                 40.0 GB
  Allocated (torch.cuda.memory_allocated):          28.4 GB   live tensors
  Reserved  (torch.cuda.memory_reserved):           30.2 GB   shown by nvidia-smi, 75.5% of 40.0 GB
  Active share of the pool (28.4 / 30.2):           94.0%
  Free at driver level (40.0 - 30.2):                9.8 GB
  Reusable inside the PyTorch pool (30.2 - 28.4):    1.8 GB
  Headroom for a new tensor (9.8 + 1.8):            11.6 GB
```

Read the block from top to bottom. The first two lines are the truth about tensors. The reserved line is what `nvidia-smi` shows, so it is the number that scares people. The last three lines turn the reserved figure into the memory that can actually be used. Free driver memory is the space nobody has touched. Reusable pool memory is the space PyTorch has already claimed and can give to a new tensor without asking the driver. Together they make the headroom.

The headroom figure is an upper bound. The 1.8 GB inside the pool can be split into pieces too small for one large tensor. That is the fragmentation case. The function `analyze_pytorch_memory_state()` in `code/part10/gpu_node_ops.py` computes these numbers.

Alerting when `nvidia-smi` memory crosses 80 percent produces constant false alarms, because a healthy job often sits there. Alert on true headroom, or on a falling trend in free driver memory across a deployment. When you suspect fragmentation, use `torch.cuda.memory_summary()`. It shows the gap between reserved and allocated memory, broken down by pool.

### 3. Clocks, power caps and throttle reasons

![Reading nvidia-smi](/img/tr/gpu-01/02-reading-nvidia-smi.jpg)

*Figure 6.1.1. How to read nvidia-smi: header, utilization, memory, temperature, power, throttle reasons and ECC.*

When a GPU slows down, guessing between a hot room, a power cap and an idle workload wastes recovery time. A hot room needs facilities work. A power cap needs someone to find the setting. An idle workload needs a change in the code. Each fix is different, so the diagnosis has to come first. The GPU records the cause of every clock reduction in a bitmask register that you can read. That register is the fastest way to skip the guesswork.

#### 3.1 Decoding the throttle bitmask

A bitmask is a number where each bit is a yes or no flag. Read the mask with `nvidia-smi --query-gpu=clocks_throttle_reasons.active --format=csv`. See the decoded text with `nvidia-smi -q -d PERFORMANCE`. When several reasons apply, NVML ORs the flags together. NVML is the NVIDIA Management Library that both tools use. OR means the bits add up in the number. For example, `0x0000000000000024` is `SW_POWER_CAP` (`0x04`) plus `SW_THERMAL_SLOWDOWN` (`0x20`). Reading a mask is then a matter of splitting it back into its bits. The bit values below follow the NVML header `nvml.h`.

| Bitmask | Reason | Meaning | Severity and action |
|---|---|---|---|
| `0x0000000000000000` | `NOT_THROTTLED` | Running at the designed frequency. | Healthy. |
| `0x0000000000000001` | `GPU_IDLE` | No kernels are running, so clocks are lowered. | Normal between batches or during data stalls. |
| `0x0000000000000002` | `APPLICATIONS_CLOCKS_SETTING` | Clocks are held by the applications clocks setting, which `nvidia-smi -ac` configures. | Expected during an intentional benchmark setting. |
| `0x0000000000000004` | `SW_POWER_CAP` | Power draw reached the configured limit. | Expected under dense matrix load. Check who set the limit. |
| `0x0000000000000008` | `HW_SLOWDOWN` | The hardware slowed itself from a thermal or power signal. | Severe. Check cooling and power supplies. |
| `0x0000000000000010` | `SYNC_BOOST` | Clocks were matched across a group of GPUs. | Normal in multi-GPU setups. |
| `0x0000000000000020` | `SW_THERMAL_SLOWDOWN` | The driver lowered clocks because the GPU reached its slowdown temperature. | Severe. Clean filters, check fans and the cold aisle. |
| `0x0000000000000040` | `HW_THERMAL_SLOWDOWN` | Hardware protection cut clocks after a sensor crossed its limit. | Severe. Inspect fans, airflow and heatsinks. |
| `0x0000000000000080` | `HW_POWER_BRAKE_SLOWDOWN` | An external power brake signal is active. | Critical. Check the BMC power shelf and PSU logs. |
| `0x0000000000000100` | `DISPLAY_CLOCK_SETTING` | Clocks adjusted for display output. | Rare on headless data center nodes. |

A BMC is the baseboard management controller. It is a small computer on the server board that watches sensors and power. A PSU is a power supply unit.

To decode a mask by hand, start from the largest flag and subtract. A value of `0x0000000000000024` contains `0x20`, which is the thermal flag. What remains is `0x04`, the power cap flag. That is why the thermal reason is the one to act on first. The severity column tells you how urgent each flag is, and the action column tells you the first thing to check. Treat `GPU_IDLE` and `SYNC_BOOST` as normal. Treat the thermal, power brake and hardware flags as incidents.

Newer drivers spell the query fields `clocks_event_reasons.*` and keep the older `clocks_throttle_reasons.*` spelling for compatibility. Run `nvidia-smi --help-query-gpu | grep -i reasons` on your driver to see which names it accepts. A clock lock left by `nvidia-smi -lgc` is easiest to catch by noticing clocks that stay low on a cool, lightly loaded GPU. You do not need to wait for a specific bit. No throttle bit will be set in that case, because the clocks are held by a setting rather than by a limit.

#### 3.2 Temperature headroom

Data center GPUs are built to run hot under load, and the limits differ by model. Ask your own device. `nvidia-smi -q -d TEMPERATURE` prints the slowdown and shutdown temperatures. Those two numbers are the edges of the safe zone. Slowdown is where the card begins to cut clocks, and shutdown is where it gives up entirely. The function `classify_temperature_headroom()` in `code/part10/gpu_node_ops.py` uses these illustrative bands.

```mermaid
flowchart LR
    B1["Under 60°C<br/>HEALTHY<br/>25°C+ headroom"] --> B2["60°C to 75°C<br/>NORMAL<br/>Sustained load"]
    B2 --> B3["75°C to 82°C<br/>CAUTION<br/>3 to 10°C headroom"]
    B3 --> B4["83°C to 85°C<br/>THROTTLE THRESHOLD<br/>At hardware limit"]
    B4 --> B5["Over 85°C<br/>CRITICAL<br/>Throttling active"]
```

The bands turn a temperature into an action. Healthy and normal readings need no action. Caution means the margin to slowdown is shrinking, so it is time to look at airflow. Throttle threshold and critical mean the card is already slowing itself down. The throttle bitmask should show a thermal flag at that point.

Why does one GPU in a rack run hotter than its neighbor? Think of the die as a heater inside a duct. The die temperature is roughly the temperature of the air or coolant reaching it, plus the power it draws multiplied by the thermal resistance between die and coolant. Thermal resistance is measured in degrees Celsius per watt. It grows when airflow is blocked or a heatsink is poorly seated. A heatsink is the metal fin block that pulls heat away from the chip. The same 700 W of draw therefore gives a few degrees more on a GPU behind a clogged filter than on its neighbor, even though both have identical workloads.

This model gives two practical rules. First, compare a hot GPU with its neighbors at the same power. A single outlier points to that GPU's airflow or seating. Second, if every GPU in the rack runs warm together, look at inlet temperature and facility cooling instead. The inlet is where cool air enters the chassis. For alerting, set a temperature alert a few degrees under the slowdown temperature your device reports. Keep it active for a couple of minutes, so it fires before throttling starts.

### 4. Commands and configuration that matter

When a node boots with no baseline tuning, or an operator scrapes the `nvidia-smi` table with a regular expression, automation breaks in production. A table layout can change between driver releases. A regex written against it will quietly return nothing. The workflows below set persistence mode, query structured fields, stream device counters at 1 Hz and verify PCIe negotiation. Each one replaces a fragile habit with a command whose output format is stable.

#### 4.1 Persistence mode

Why does the first CUDA call on an idle node sometimes take seconds? When no process holds a GPU open and persistence is off, the driver deinitializes the GPU's state. The kernel modules stay loaded. The next process to open the device pays for GPU initialization again, and on an eight-GPU node that delay adds up. Container device plugins and health probes that touch the GPU can time out during it. A probe that times out can make Kubernetes restart a pod that was actually fine.

Persistence mode keeps the GPU initialized even when no client is attached. The cost is a few extra watts of idle power, which is a small price for a node that starts jobs without delay. NVIDIA recommends the `nvidia-persistenced` daemon over the legacy `nvidia-smi -pm 1` setting. The legacy setting is not preserved across reboots and is being phased out, so a node that depends on it can lose the setting on its next restart.

```bash
# Check the current state on all GPUs
nvidia-smi --query-gpu=index,name,persistence_mode --format=csv

# Run the persistence daemon now and at every boot
sudo systemctl enable --now nvidia-persistenced

# Legacy per-boot switch, if you cannot run the daemon
sudo nvidia-smi -pm 1
```

The first command prints one line per GPU. Each line should read Enabled in the persistence column. The second command starts the daemon now and sets it to start at every boot, so it is the one to put in your node image. The third is the fallback when a daemon is not an option. You must run it again after each reboot.

### 5. Field triage: Xid errors and slowdown causes

When a node logs kernel errors in the middle of the night, or a job slows without crashing, you must separate harmless warnings from real hardware faults. Guessing wrong either pages the team for nothing or leaves a bad GPU in the cluster. The full Xid reference is long. This section gives the triage rule an on-call engineer needs at the moment of the page.

#### 5.1 Xid errors: three tiers

An Xid is an error code that the NVIDIA kernel driver prints to `dmesg`. The `dmesg` command prints the kernel log. The format is `NVRM: Xid (PCI:<bus>): <code>, <message>`, where the bus is the PCI address of the card and the code is the number that matters. Triage by the number, because the message text can change between driver releases while the number stays put. The function `classify_xid()` in `code/part10/gpu_node_ops.py` encodes this table.

| Xid | Meaning | Tier | Action |
|---|---|---|---|
| 45 | Preemptive cleanup after earlier errors | 1 | A symptom, not a cause. Read the earlier Xid. |
| 63 | ECC page retirement or row remapping recorded | 1 | The GPU repaired itself and keeps running. Track the rate. |
| 92 | High single-bit ECC error rate | 1 | Early warning. Schedule maintenance if it climbs. |
| 13 | Graphics engine exception | 2 | Usually an application bug. Restart the process. |
| 31 | GPU memory page fault | 2 | Usually an illegal memory access in application code. |
| 32 | Invalid or corrupted push buffer stream | 2 | Escalate if paired with PCIe bus errors. |
| 43 | GPU stopped processing | 2 | Often follows an earlier Xid. Check preceding lines. |
| 94 | Contained ECC error | 2 | Restart the affected job. Other work on the GPU is unharmed. |
| 48 | Double-bit uncorrectable ECC error | 3 | Drain the GPU. Do not restart the job on it. |
| 61, 62 | Internal microcontroller breakpoint or halt | 3 | Treat as a hardware fault and escalate. |
| 64 | Row remapping or page retirement failed | 3 | Self-repair is exhausted. Drain and escalate. |
| 79 | GPU fell off the bus | 3 | Drain. Try a PCIe remove and rescan, then run `dcgmi diag -r 3`. |
| 95 | Uncontained ECC error | 3 | Drain. Treat the output of the running job as corrupted. |
| 74 | NVLink error | None | Depends on the link fault. Follow the NVLink diagnostic path. |

The tiers describe how much you trust the card after you see the code. Tier 1 codes are the card reporting its own repairs or early warnings, so they are trend material. Tier 2 codes usually point at the program that was running. Tier 3 codes mean the hardware or the data may be damaged, so the card comes out of service. The Xid 74 row has no tier. An NVLink error depends on which link failed, and the right response depends on that.

Three rules govern the tiers. For tier 1, do not page anyone for a single event. Trend it weekly. For tier 2, suspect hardware only if the same GPU repeats the same code across unrelated applications. Then treat it as tier 3. For tier 3, stop scheduling on the GPU immediately, because a bad card in service costs more than a drained node. The rules are short, so you can apply them in the middle of the night without reading the whole catalog.

```text
Illustrative dmesg progression, oldest first:
  1. Xid 92 (high single-bit ECC rate)
  2. 6 seconds later: Xid 45 (preemptive cleanup)
  3. 5 seconds after that: Xid 79 (GPU fell off the PCIe bus)
  Correctable ECC count per 2-hour window: 12, 31, 58, 94 with zero double-bit errors.
  A weekly trend of 94 Xid 92 events against 12 the week before would have shown the fault early.
```

Read the sequence as a story with a beginning. The first line is the earliest and the most useful clue. The ECC count rising across windows is the trend that would have warned someone before the card fell off the bus. The last line is the lesson. A weekly comparison catches the drift while there is still time to plan a repair. Here, the earliest code is the one to chase, and the later codes are its consequences.

#### 5.2 Which kind of slowdown is it?

When a job is slow and `nvidia-smi` reports high utilization, follow this ordered checklist. The order matters. The cheap checks come first, and they rule out the common causes before you open a profiler. The functions `triage_slowdown()` and `diagnose_busy_but_slow()` in `code/part10/gpu_node_ops.py` implement it.

```mermaid
flowchart TD
    Start["Job slow, GPU-Util high"] --> Reasons{"nvidia-smi -q -d PERFORMANCE<br/>Which throttle reason is active?"}
    Reasons -->|"Thermal slowdown"| Thermal["Thermal: check temp, fans, airflow,<br/>one GPU or whole rack?"]
    Reasons -->|"SW Power Cap"| Cap["Power cap: power.limit vs default,<br/>who set it?"]
    Reasons -->|"HW Power Brake"| Brake["Power brake: PSU or facility signal,<br/>check BMC sensors and SEL"]
    Reasons -->|"Applications clocks"| Lock["Operator clock lock left on:<br/>nvidia-smi -rgc"]
    Reasons -->|"None"| Tensor{"DCGM TENSOR_ACTIVE"}
    Tensor -->|"above 50%"| Healthy["GPU healthy: check network<br/>and data loader"]
    Tensor -->|"below 10%"| Soft["Software: GPU busy on overhead,<br/>fix batch size, precision, copies"]
    Tensor -->|"10% to 50%"| Unknown["Inconclusive: profile with Nsight Systems"]
```

SEL is the system event log kept by the BMC. Nsight Systems is NVIDIA's timeline profiler.

The diagram reads from the top. First, check the throttle reason, since a hardware or power reason explains the slowdown directly. Only when no reason is active does the tensor activity decide the next step. High tensor activity points to the network or the data loader. Low tensor activity points to software overhead. The middle band calls for a profiler.

| Cause | How to recognise it | First fix |
|---|---|---|
| Thermal throttling | A thermal reason is active and temperature is near the slowdown limit. Fans at 100 percent at that temperature mean cooling is saturated. A slowdown at the same time every afternoon points to facility cooling. | One hot GPU: inspect its airflow. Whole rack or a daily pattern: escalate to facilities. |
| Software power cap | Power draw sits at the power limit, and the limit is below the default limit. | Compare `power.limit` with `power.default_limit`. Search `/etc/` for scripts that call `nvidia-smi -pl`. Check BMC capping. |
| Power brake or PSU sag | Several GPUs drop clocks together and the BMC logs PSU events. DCGM does not track voltage sag, so read `ipmitool sensor list` and `ipmitool sel list`. | Lower peak draw with a temporary cap, drain jobs and replace the failing supply. |
| Leftover clock lock | Clocks stay low while the GPU is cool and lightly loaded because someone left `-lgc` active. | Clear it with `nvidia-smi -rgc`, and reset memory clocks with `-rmc`. |
| Bursty workload | No throttle reason, a cool GPU, and clocks that swing between high and low across short batch gaps. Sampling every 0.5 seconds for five minutes and counting distinct values is a quick test. One value, or two or three within about 50 MHz, is stable. More than five is oscillating. | Remove idle input gaps found with Nsight Systems, or lock clocks. |

The table lists the five causes that show up most often. Each one has a sign you can see and a first fix. The thermal row asks whether one card or a whole rack is hot, because that answer decides who you call. The power rows separate a setting from a supply problem. The clock lock row is easy to miss, since no throttle bit is set when someone holds a clock on purpose. The bursty row is the hardest to see. The sampling test is a cheap way to confirm it before you spend an hour in a profiler.


### 6. How it fails: ten production failure modes

The function `audit_gpu_node_operational_health()` in `code/part10/gpu_node_ops.py` combines these checks into one gate. It is built from the checks above, rather than from a vendor tool. The table lists ten failures the gate is designed to catch. Each row gives the symptom an operator sees first, the evidence that confirms it, and the fix.

| # | Failure | Symptom | Evidence | Fix |
|---|---|---|---|---|
| 1 | Persistence mode off across the fleet | Each container or training launch pauses at start. Probes time out intermittently. | `nvidia-smi -q` shows Persistence Mode Disabled, and the first CUDA call is slow after idle. | Run `nvidia-persistenced` on every node. |
| 2 | Silent thermal throttling | Step time rises while `GPU-Util` reads 100 percent. No error appears. | The throttle mask reads `0x20`, and SM clocks fall, for example from 1410 to 1200 MHz. | Check chassis fans through the BMC, cold-aisle supply, filters and baffles. A baffle is a panel that directs airflow. |
| 3 | Power brake engaged | All eight GPUs on a baseboard drop clocks together, and jobs crawl. | The mask reads `0x80`, `HW_POWER_BRAKE_SLOWDOWN`. | Read the BMC system event log with `ipmitool sel list`, and check the rack power shelves. |
| 4 | Spinning kernel or NCCL hang | One or every rank shows 85 to 100 percent `GPU-Util` while the job makes no progress. | With a stuck peer, NCCL kernels spin on every rank. The whole job reads high while memory bandwidth activity and Tensor activity sit near zero. | Use the PyTorch Flight Recorder, a log of recent collective calls, to find the rank that never entered the collective. Use Nsight Systems or `cuda-gdb` for a deadlocked kernel. |
| 5 | Fragmentation out-of-memory | The job crashes with CUDA out of memory, although free memory showed before the crash. | The reserved pool is split into pieces smaller than the requested tensor. | Export `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`. |
| 6 | Uncorrected ECC errors | Training aborts, or loss turns to NaN. `dmesg` shows Xid 48, 94 or 95. NaN means not a number, the value a broken calculation produces. | `ecc.errors.uncorrected.volatile.total` is above zero. | Cordon the node with `kubectl cordon`, drain workloads, and run hardware diagnostics for an RMA. |
| 7 | GPU fell off the bus | The GPU vanishes from `nvidia-smi`. Jobs on that card fail, and the kernel log shows Xid 79. | `lspci` may still list the card. `journalctl -k` shows Xid 79. | Drain the node. Try a PCIe remove and rescan, then run `dcgmi diag -r 3`. Escalate if the card does not return. |
| 8 | Link trained down | Host-to-GPU copies are slow, with no error and no throttle bit. | `LnkSta` reads a lower speed or width than `LnkCap` in the `lspci -vv` output. | Reseat the card and check the riser. Compare with a healthy neighbor before replacing anything. |
| 9 | Clock lock left on | A cool, idle-looking GPU runs slow. No throttle bit is set. | Clocks stay low, and the applications clocks reason or a `-lgc` setting is active. | Run `nvidia-smi -rgc`, and reset memory clocks with `-rmc`. Record the change in the runbook. |
| 10 | Exporter unit change after an upgrade | Alerts that used to fire stop firing, or fire on every scrape. | The metric name or unit changed in the new exporter version. Compare the metric names with the rename list in the exporter release notes. | Change the rule and the unit in the same commit, and check the dashboard after the upgrade. |

Row 4 is the case people meet most often. A stuck collective does not look idle, so a dashboard filtered for low utilization never catches it. The job looks busy, the card looks busy, and nothing moves forward. Pair utilization with job progress, such as steps per second, to catch it. A flat step counter next to a high utilization number is the signature of a hang.

### Checkpoint questions for 6.1 (20)

<details>
<summary>3. What does `GPU-Util` in `nvidia-smi` actually measure?</summary>

It measures the share of the sample window in which at least one kernel was executing on the GPU. It says nothing about how many SMs were busy or whether the kernel did useful work.
</details>

<details>
<summary>5. Two GPUs both read 85 percent utilization, but one trains 13 times slower. What explains it?</summary>

The healthy GPU had 82 percent memory bandwidth activity and was doing real memory-bound work. The slow GPU had 12 percent and was stuck in a synchronization wait loop.
</details>

<details>
<summary>6. What is the difference between `torch.cuda.memory_allocated()` and `torch.cuda.memory_reserved()`?</summary>

`memory_allocated()` counts bytes held by live tensors. `memory_reserved()` counts the memory the caching allocator has taken from the driver, including freed blocks it keeps for reuse. The reserved figure is what `nvidia-smi` shows.
</details>

<details>
<summary>9. What happens when persistence mode is off on an NVIDIA GPU node?</summary>

The kernel modules stay loaded, but the driver deinitializes the GPU when no client holds it open. The next process pays for GPU initialization again, so the first CUDA call is slow and probes that touch the GPU can time out. Running `nvidia-persistenced` keeps the GPU initialized.
</details>

<details>
<summary>10. What are the three Xid tiers and the action for each?</summary>

Tier 1 (45, 63, 92) is informational or self-healing, so log and trend it. Tier 2 (13, 31, 32, 43, 94) is usually an application problem, so restart the process and suspect hardware only on repeats across unrelated jobs. Tier 3 (48, 61, 62, 64, 79, 95) means stop scheduling on the GPU and drain it.
</details>

<details>
<summary>11. What does mask `0x0000000000000020` mean and how severe is it?</summary>

It is `SW_THERMAL_SLOWDOWN`. The driver lowered SM clocks because the GPU reached its slowdown temperature. It is severe and points to cooling.
</details>

<details>
<summary>17. What must you do when the uncorrected volatile ECC count is above zero?</summary>

It means multi-bit memory corruption occurred in HBM. Cordon the node, drain the jobs and run hardware diagnostics for an RMA.
</details>

<details>
<summary>19. A job is slow and shows 100 percent utilization. In what order do you check the cause?</summary>

Read the throttle reasons first. If none is active, check Tensor activity. Above 50 percent points to network or dataloader stalls, and below 10 percent points to software overhead.
</details>

## 6.2 The NVIDIA software stack: driver, CUDA toolkit, container toolkit, compatibility

### Basics before you start

In simple words, the NVIDIA software stack is a set of layers. Each layer has one job, and each layer hands its work to the next one. A program at the top asks for a math operation. The request passes down through the libraries, then the driver, and at last reaches the GPU hardware.

The driver is the software that talks to the GPU. It has two halves. The kernel-mode driver is a kernel module, a piece of code that the Linux kernel loads. Its file is usually named `nvidia.ko`. The user-mode driver is a shared library that programs load. Its file is `libcuda.so.1`. Both halves must come from the same version.

The CUDA Toolkit is the set of tools and libraries that programs use to run on the GPU. It includes the compiler `nvcc`, the runtime library `libcudart.so`, and math libraries such as cuBLAS. CUDA stands for Compute Unified Device Architecture, the name of NVIDIA's GPU programming platform.

A container is an isolated process that carries its own files. It shares the host kernel. The NVIDIA Container Toolkit, and the newer CDI standard, add the GPU device files and driver libraries to a container when it starts. CDI stands for Container Device Interface, an open standard for describing devices to a container runtime. A container runtime is the program that starts containers, such as `containerd` or `CRI-O`.

A few more terms come up in this part.

- Device node. A file under `/dev` that stands for a device. For example, `/dev/nvidia0` is the first GPU.
- Compute capability. The version number of a GPU's instruction set, such as 8.0 for A100 or 9.0 for H100. It is written as `sm_80` or `sm_90` in build commands.
- SASS. The native machine code of one GPU generation. It is stored in a file called a CUBIN.
- PTX. A virtual assembly language. It is not tied to one chip, and the driver can compile it for a newer GPU.
- Fatbinary. One binary file that holds SASS for several GPUs, and sometimes PTX too.
- JIT. Just-in-time compilation. The driver compiles PTX into SASS while the program runs.
- Lazy initialization. The CUDA runtime waits to set up the GPU until the first real GPU call.

A tiny example makes the layers clear. `import torch` and `torch.cuda.is_available()` both print success on a broken container. The first tensor allocation then crashes. The import only checks that the device is listed. The crash shows that the GPU could not run the code. The fault sits in the layer that was not tested yet.

### 1. The seven-layer NVIDIA software stack: from Python to `nvidia.ko`

![The NVIDIA stack on a node](/img/tr/gpu-01/01-nvidia-stack.jpg)

*Figure 6.2.1. The NVIDIA software stack from GPU silicon to the container, with version-mismatch symptoms.*

When a researcher runs a single line of PyTorch code on a GPU, that call crosses seven distinct software and hardware layers. Each layer does one job and hands the work to the next. When any one of those layers is missing or mismatched, the job fails with an opaque runtime error. Knowing which boundary sits inside the container image and which sits on the host is the foundation of GPU troubleshooting. It tells you which team and which image to look at first.

```mermaid
flowchart TB
  L1["1. AI frameworks<br/>PyTorch, JAX, TensorFlow"]
  L2["2. CUDA libraries<br/>cuBLAS, cuDNN, NCCL, Triton"]
  L3["3. CUDA Runtime API<br/>libcudart.so"]
  L4["4. CUDA Driver API (user-mode driver)<br/>libcuda.so.1, from the host"]
  L5["5. Device nodes<br/>/dev/nvidia*"]
  L6["6. Kernel-mode driver<br/>nvidia.ko and friends"]
  L7["7. GPU silicon<br/>SMs, Tensor Cores, HBM"]
  L1 --> L2 --> L3
  L3 -->|"calls down"| L4
  L4 -->|"ioctl()"| L5
  L5 -->|"kernel dispatch"| L6
  L6 -->|"PCIe / NVLink-C2C"| L7
  classDef user fill:#e8f1ff,stroke:#2a7de1,color:#111
  classDef host fill:#fff3e6,stroke:#cc6600,color:#111
  class L1,L2,L3 user
  class L4,L5,L6,L7 host
```

Follow one call down the diagram. A framework asks for a matrix multiply. The framework hands the work to a math library, which hands it to the Runtime API. The Runtime calls into the Driver API, which opens the device node and issues a system call. The kernel module takes it from there. The request finally reaches the silicon over PCIe or NVLink-C2C. Each arrow is a boundary where a version or a path can go wrong.

Layers 1 through 3 normally live inside the container image. Layers 4 through 7 come from the host operating system and hardware. The NVIDIA Container Toolkit or CDI injects layers 4 and 5 into the container at startup. Injection means the runtime adds host files and device nodes to the container's private view of the filesystem before the process starts. That private view is called the mount namespace.

| Layer | What lives there | Where it comes from |
|---|---|---|
| 3. CUDA Runtime API | `libcudart.so` (`cudaGetDeviceCount`, `cudaMalloc`, `cudaMemcpy`, `kernel<<<grid,block>>>`, streams), under `/usr/local/cuda-X.Y/lib64/`. The context is created lazily on the first device operation. | Container image |
| 4. CUDA Driver API | `libcuda.so.1` (`cuInit`, `cuCtxCreate`, `cuModuleLoadData`, `cuLaunchKernel`). Host path `/usr/lib/x86_64-linux-gnu/libcuda.so.1`, bind-mounted into the container, or `/usr/local/cuda/compat`. | Host driver |
| 5. Device nodes | `/dev/nvidia0` to `/dev/nvidiaN` (major 195, minor 0 to N), `/dev/nvidiactl` (195, 255), `/dev/nvidia-modeset` (195, 254), and `/dev/nvidia-uvm` and `/dev/nvidia-uvm-tools` (major 234 or 238, minor 0 and 1). | Host kernel |
| 6. Kernel-mode driver | `nvidia.ko` (core: PCIe, MMU, interrupts, Xid), `nvidia-uvm.ko` (unified memory paging), `nvidia-modeset.ko` and `nvidia_drm.ko` (display), `nvidia-peermem.ko` (GPUDirect RDMA). | Host kernel |

The "Where it comes from" column is the most useful one in an incident. If the failing layer comes from the container image, you rebuild or repull the image. If it comes from the host, you fix the node. Most confusion in GPU troubleshooting comes from fixing the wrong side of that line.

#### 1.2 Layer 3 vs layer 4: CUDA Runtime API (`libcudart.so`) vs CUDA Driver API (`libcuda.so`)

When a container fails with a missing library or version error, the fastest way to isolate the fault is to check whether the CUDA Runtime library or the CUDA Driver library failed to load. Confusing these two shared libraries leads teams to rebuild container images when host driver injection is broken. Teams sometimes reinstall host drivers when a container image is simply missing its own toolkit path. Each mistake costs an hour or more, and both come from mixing up two names that sound alike.

The CUDA Runtime API (`libcudart.so`) is a high-level wrapper. It ships inside the container's CUDA Toolkit directory. It initializes the driver for you, manages the primary context on the first device operation, and calls down into the lower-level CUDA Driver API (`libcuda.so.1`). A context is the bookkeeping state that a process keeps for one GPU. The Driver API is the user-mode half of the host NVIDIA driver. The host bind-mounts it into the container at runtime, so it can speak directly to the host kernel module through `ioctl()` system calls. An `ioctl()` is the standard Linux call for sending a control request to a device driver.

A simple way to keep the two apart is to ask where each file was installed. The Runtime comes from the image, because the image carries its own toolkit. The Driver comes from the host, because only the host kernel module can talk to the hardware. The table below sets the two side by side.

| Attribute | CUDA Runtime API (`libcudart.so`) | CUDA Driver API (`libcuda.so.1`) |
|---|---|---|
| Header and function prefix | `cuda_runtime.h`. Functions start with `cuda`, such as `cudaGetDeviceCount`, `cudaMalloc`, `cudaMemcpy` and `cudaLaunchKernel`. | `cuda.h`. Functions start with `cu`, such as `cuInit`, `cuCtxCreate`, `cuModuleLoadData` and `cuLaunchKernel`. |
| Abstraction level | Higher-level convenience API. It creates and binds the primary context on first device use, and it loads modules automatically. | Lower-level explicit API. It gives raw control over contexts, compiled PTX or CUBIN modules, and virtual memory. |
| Where it lives on disk | `/usr/local/cuda-12.4/lib64/libcudart.so.12`, installed by the CUDA Toolkit inside the container image or on the host under `/usr/local/cuda`. | `/usr/lib/x86_64-linux-gnu/libcuda.so.1`, installed by the host NVIDIA driver package and bind-mounted into containers at runtime. |
| Operational consequence | Lazy initialization means importing `libcudart.so` or running `import torch` does not touch the GPU until the first device operation. | Strict kernel coupling means `libcuda.so.1` talks to `nvidia.ko` through `ioctl()`. It must match the exact version unless `/usr/local/cuda/compat` is used. |

The header row shows that the two APIs use different prefixes, `cuda` for the Runtime and `cu` for the Driver. That naming is a quick clue when you read a stack trace. The location row tells you which team owns the file. The consequence row tells you why the lazy setup hides failures until late. Keep the table open the next time a library fails to load.

### 2. Compilation, fatbinaries (PTX vs SASS and CUBIN), and version compatibility

Compilation decides which binary a GPU actually runs. A container image built for one GPU generation can crash immediately, or stall for 15 minutes, when it is scheduled onto a newer GPU generation. That happens because native GPU machine instructions are not compatible across hardware generations the way x86_64 CPU instructions are. An Intel or AMD server runs the same instructions across a decade of CPUs. A GPU's native instruction set changes from one generation to the next, so the binary has to name the generations it was built for.

#### 2.3 The three driver and CUDA compatibility rules

Engineers often wonder why `nvidia-smi` prints a CUDA version in its header, even on a bare-metal host where the CUDA Toolkit is not installed. That banner reports the highest CUDA Driver API capability that the installed host driver supports. It does not say which CUDA Runtime library lives inside a container. The two numbers answer different questions, and mixing them up is the most common source of confusion about compatibility.

Three strict version rules govern whether a container's CUDA Runtime can run against a host's NVIDIA driver. First, the host user-mode driver and kernel-mode driver must match to the exact version string. Otherwise every NVML and CUDA call fails immediately. Second, driver backward compatibility and minor version compatibility allow a newer host driver to run older CUDA toolkits. That covers any minor release in the same major family. Third, when an enterprise host is locked to an older kernel driver branch, CUDA Forward Compatibility packages in `/usr/local/cuda/compat` supply a newer user-mode driver on the library search path. The first rule is strict. The second is generous. The third is a patch for when the second cannot help.

The table below turns the three rules into four cases you can check against a real deployment. Each row gives a version relationship, the example from the source notes, and the outcome that follows.

| Compatibility rule | Version relationship and example | Runtime outcome and mechanism |
|---|---|---|
| 1. Host user-mode driver (`libcuda.so`) equals kernel-mode driver (`nvidia.ko`) exactly | Client `libcuda.so` `535.104.05` against loaded kernel module `nvidia.ko` `525.105.17`. | Fails immediately. `dmesg` logs `NVRM: API mismatch: the client has the version 535.104.05, but this kernel module has the version 525.105.17`. |
| 2. Driver backward and minor version compatibility | Host driver `535.154.05` or `550.90.07` running legacy CUDA `11.4` (driver 450 or newer), or CUDA `12.0` to `12.6` (driver 525 or newer). CUDA 13.x needs driver 580 or newer. | Succeeds natively. The newer host `libcuda.so.1` supports older `libcudart.so` major versions, and minor versions inside the same major family. |
| 3. Missing forward compatibility on an old host driver | Container with CUDA `12.2` (`libcudart.so.12`) on legacy host driver `450` (older than 525), without `/usr/local/cuda/compat`. | Fails with `CUDA driver version is insufficient for CUDA runtime version` (`HOST_DRIVER_TOO_OLD`). |
| 4. CUDA Forward Compatibility through `/usr/local/cuda/compat` | Container with CUDA `12.2` or `12.4` on an older enterprise host driver. The compat directory, with `libcuda.so.535.104.05`, is prepended to `LD_LIBRARY_PATH`. | Succeeds across supported branches. The dynamic linker loads the newer compat `libcuda.so.535.104.05` before the host-mounted `libcuda.so.1`. |

Rule 1 is the one that breaks after a partial package upgrade. The two halves of the driver are a pair, and they have to agree exactly. Rule 2 is why most upgrades do not require rebuilding old containers. A newer host driver keeps supporting the older runtimes that existing images carry. Rule 3 is the failure that appears when an image is newer than an old host driver. Rule 4 shows the escape route. Ship a newer user-mode driver inside the image, and put it first on the search path. Read the rows in order, because rule 1 is a hard stop, and the others describe what is allowed.

When the kernel module and user-mode driver fall out of sync after a partial package upgrade, the kernel log prints the exact version mismatch string. The kernel log is kept in memory, and `dmesg` reads it. The line below is what that log looks like.

```text
NVRM: API mismatch: the client has the version 535.104.05, but this kernel module has the version 525.105.17
```

Read the two version numbers in the message. The client number belongs to the user-mode library that a program loaded. The module number belongs to the kernel module that is running. They differ, so the two halves came from different package versions. The fix is not inside any container. It is on the node, where the two halves have to be brought back into agreement.

Official NGC containers ship forward-compatibility libraries inside `/usr/local/cuda/compat/`. NGC is NVIDIA's catalog of container images. A newer CUDA toolkit can bridge across supported older host kernel drivers this way. The directory holds a newer user-mode driver and its helper libraries, as shown below.

```text
/usr/local/cuda/compat/
├── libcuda.so.1
├── libcuda.so.535.104.05
├── libnvidia-nvvm.so.1
└── libnvidia-ptxjitcompiler.so.1
```

The listing shows the four files that make up the compatibility set. The main driver library, the NVVM compiler library and the PTX JIT compiler all come with the newer driver version. They stay consistent with each other. A mixed set would bring back the mismatch problem inside the container.

Prepending `/usr/local/cuda/compat` to `LD_LIBRARY_PATH` inside the container entrypoint tells the dynamic linker to resolve the newer user-mode driver first. The dynamic linker is the program that finds shared libraries when a process starts. `LD_LIBRARY_PATH` is the search list it reads, and the first match wins. Putting the compat directory at the front makes the newer driver win over the one mounted from the host.

```bash
export LD_LIBRARY_PATH=/usr/local/cuda/compat:$LD_LIBRARY_PATH
```

The line goes into the entrypoint script, so it runs before the application starts. Check it by printing the variable inside the running container. A missing or misplaced entry shows up as the rule 3 error, even though the image contains the right files.

### 3. Containerizing the GPU: NVIDIA Container Toolkit, CDI, and namespace traps

Containerizing a GPU workload means giving the container the device nodes and driver libraries that a plain container does not have. A runtime component does that job, and the way the component works has changed several times. This section follows the change from the early wrapper tools to the declarative CDI standard. Then it looks at two traps that surprise people in production.

#### 3.2 Why nvidia-smi inside a container shows an empty process list (the PID namespace trap)

A frequent surprise in Kubernetes GPU clusters happens when an engineer opens a shell inside a busy training pod and runs `nvidia-smi`. Even when the pod is actively using 40 GB of GPU memory, the process table at the bottom of `nvidia-smi` prints `No running processes found`. The engineer concludes that nothing is running. Then they start looking for a driver bug that does not exist.

This happens because the host kernel driver records GPU context ownership using host PID namespace identifiers. A PID namespace gives each container its own numbering of processes. The same process can have one number on the host and a different number inside the container. Inside the container's PID namespace, the Python process has a small container-local PID. The host PID directory does not exist inside the container's `/proc` mount. When `nvidia-smi` inside the container tries to resolve the host PID, the lookup fails and the row is omitted. The memory is still in use, and the table is only unable to name the owner. Operators should run `nvidia-smi` on the host, or rely on the per-pod metrics that dcgm-exporter collects. Do not enable host PID sharing on untrusted pods. Host PID sharing lets a container see every process on the node. That is a security trade that should be made on purpose.

The table below shows the same card from two viewpoints. The memory figure is identical in both rows. Only the process column changes, and that difference is the whole trap.

| Execution context | VRAM usage reported by `nvidia-smi` | Process table entry | Why this happens |
|---|---|---|---|
| Bare-metal host OS | `40000MiB` of `40960 MiB` on GPU 0 | Lists `PID 2051234` (`python3`). | `/proc/2051234` exists in the host root PID namespace. |
| Inside a container (`kubectl exec` or `crictl exec`) | `40000MiB` of `40960 MiB` on GPU 0 | Prints `No running processes found`, or PIDs that cannot be resolved. | The process is PID 1, or PID 42, inside the container namespace. `/proc/2051234` does not exist inside the container. |

When you see an empty process table inside a pod, check the memory line first. If the memory is in use, the process is running. The missing name is only a visibility gap. Move your process-level checks to the host, or to the per-pod metrics that the exporter collects.

### 4. Commands and configurations that matter

The commands in this section follow the seven-layer validation chain and the compilation rules above. Run them on a real GPU node, in the order the chain lists them, so each step confirms the one before it. Host shell commands run on the node. Container commands run inside a pod or container that has the GPU injected.

#### 4.1 Walk the seven-step host driver, device-node and library verification chain

When a node reports missing GPUs, walk the stack from the bottom up instead of guessing at container flags. The bottom of the stack is the hardware. The next step is the kernel module, then the device nodes, then the dynamic linker. Checking PCI enumeration, `nvidia-smi`, loaded kernel modules, character device nodes and dynamic linker paths isolates whether the break is in hardware, kernel space or user space. Each command answers one question. A failure at one step tells you which layer to fix before you move on.

```bash
# Step 1: Confirm PCIe hardware enumeration (10de = NVIDIA vendor ID; 0302 = 3D controller)
lspci -Dnn | grep -i nvidia
# Illustrative output:
# 0000:07:00.0 3D controller [0302]: NVIDIA Corporation GA100 [A100 SXM4 40GB] [10de:20b0] (rev a1)

# Step 2: Cross-check nvidia-smi Bus-Id, UUID, driver_version, and compute_cap
nvidia-smi --query-gpu=index,name,uuid,pci.bus_id,driver_version,compute_cap,memory.total --format=csv
# Illustrative output:
# index, name, uuid, pci.bus_id, driver_version, compute_cap, memory.total [MiB]
# 0, NVIDIA A100-SXM4-40GB, GPU-3f9a1c7e-88b2-4a5d-9e11-6c4f2a0d9b31, 00000000:07:00.0, 550.90.07, 8.0, 40960 MiB

# Step 3: Confirm KMD kernel modules (nvidia, nvidia_uvm, nvidia_modeset, nvidia_peermem) and NVRM logs
lsmod | grep -E '^nvidia'
journalctl -k | grep -iE 'nvrm|nvidia|xid' | tail -n 50

# Step 4: Verify /dev/nvidia* character device nodes and major/minor numbers
ls -l /dev/nvidia* 2>/dev/null || true
# Illustrative output:
# crw-rw-rw- 1 root root 195,   0 Mar  3 09:12 /dev/nvidia0
# crw-rw-rw- 1 root root 195, 255 Mar  3 09:12 /dev/nvidiactl
# crw-rw-rw- 1 root root 195, 254 Mar  3 09:12 /dev/nvidia-modeset
# crw-rw-rw- 1 root root 234,   0 Mar  3 09:12 /dev/nvidia-uvm
# crw-rw-rw- 1 root root 234,   1 Mar  3 09:12 /dev/nvidia-uvm-tools

# Step 5: Check CUDA compiler (nvcc) and dynamic linker resolution for libcuda.so vs libcudart.so
nvcc --version 2>/dev/null || true
ldconfig -p | grep -E 'libcuda\.so|libcudart\.so' || true
# Illustrative output showing the two distinct install roots:
#   libcudart.so.12 (libc6,x86-64) => /usr/local/cuda-12.4/lib64/libcudart.so.12
#   libcuda.so.1 (libc6,x86-64) => /usr/lib/x86_64-linux-gnu/libcuda.so.1
```

Read the steps as a ladder. Step 1 asks whether the card is on the bus at all. Step 2 asks whether the driver sees the same card. Step 3 asks whether the kernel modules are loaded and whether the kernel has logged errors. Step 4 asks whether the device nodes exist with the right numbers. Step 5 asks whether the user-space libraries can be found. The `2>/dev/null || true` parts keep a missing tool from stopping the walk, so you always reach the next step. If step 1 fails, nothing above it can succeed. Stop there and check the hardware.

### How it fails: ten production software stack failure modes

When a GPU workload fails in production, matching the symptom to the exact layer boundary avoids blind node reboots. A reboot can clear a transient fault, but it also hides the evidence. The same fault can return later. The fault-isolation engine in `code/part10/nvidia_software_stack.py` combines these boundary checks into an automated auditor. It is built from the classic failures in the notes this part draws on. The table lists each failure with its symptom, its root cause and evidence, and the fix that targets that cause.

| # | Failure mode | Production symptom | Root cause and diagnostic evidence | Fix |
|---|---|---|---|---|
| 1 | Host kernel-mode driver (`nvidia.ko`) and user-mode driver (`libcuda.so`) disagree, with `NVRM: API mismatch` | `nvidia-smi` fails, or the Kubernetes device plugin reports 0 allocatable GPUs (`Failed to list devices`), after a driver package update. | `dmesg \| grep NVRM` prints `NVRM: API mismatch: the client has the version 535.104.05, but this kernel module has the version 525.105.17`. An older `nvidia.ko` stayed loaded in kernel memory during the upgrade. | Run `lsof /dev/nvidia*` to find processes holding device descriptors. Unload `nvidia_uvm`, `nvidia_modeset` and `nvidia` with `rmmod`, or drain and reboot the node. |
| 2 | `CUDA error: no kernel image is available for execution on the device` | `nvidia-smi`, `import torch` and `torch.cuda.is_available()` succeed. The first tensor operation crashes on a newer GPU (H100, `sm_90`). | `cuobjdump --list-elf` shows only older native SASS (`sm_80`, `sm_86`). `cuobjdump --list-ptx` returns empty. Lazy initialization delays the failure until the first kernel load. | Rebuild with `-gencode arch=compute_90,code=sm_90` and `-gencode arch=compute_90,code=compute_90`, or add `9.0+PTX` to `TORCH_CUDA_ARCH_LIST`. |
| 3 | Multi-pod PTX JIT compilation storm, with 15-minute startup and 50 GB of host RAM | After nodes are upgraded from T4 (`sm_75`) to L40S (`sm_89`), pods take 15 minutes to start. Scaling 10 pods exhausts the host CPU RAM (50 GB). | The binary contains `sm_75` SASS and `compute_75` PTX, but no `sm_89` SASS. All 10 pods invoke the PTX JIT library at once, at 5 GB RAM each. Or `~/.nv/ComputeCache` is ephemeral. | Compile native `sm_89` SASS into the image with `TORCH_CUDA_ARCH_LIST="8.9"`. Mount a persistent writable volume for `~/.nv/ComputeCache`, and make sure `CUDA_CACHE_DISABLE` is not set to 1. |
| 4 | Works on the host, fails in the container (`CUDA_ERROR_NO_DEVICE`) | `nvidia-smi` works on the host. Inside the container, `cudaGetDeviceCount()` returns 0, or `libcuda.so.1: cannot open shared object file` appears. | Either `env \| grep VISIBLE_DEVICES` shows `NVIDIA_VISIBLE_DEVICES=none` or `CUDA_VISIBLE_DEVICES=""`. Or the device nodes and `libcuda.so.1` were not injected by containerd or CDI. | Remove `NVIDIA_VISIBLE_DEVICES=none`. Regenerate `/var/run/cdi/nvidia.yaml` with `sudo nvidia-ctk cdi generate`. Verify `enable_cdi = true` and the `nvidia` runtime in `config.toml`. |
| 5 | Missing `/dev/nvidia-uvm`, because `nvidia-uvm.ko` is not loaded or not injected | Basic `cudaMalloc` validation passes. PyTorch, Triton, or Unified Memory (`cudaMallocManaged`) applications fail during initialization. | `ls -l /dev/nvidia*` shows `/dev/nvidia0` and `/dev/nvidiactl`, but `/dev/nvidia-uvm` is absent. | Run `sudo modprobe nvidia-uvm` (and `sudo nvidia-modprobe -u -c=0`) on the host. Make sure `/dev/nvidia-uvm` is included in the CDI spec. |
| 6 | Driver container in `Init:CrashLoopBackOff`, after a kernel header mismatch | On clusters that run the driver in a container, the driver DaemonSet fails after an OS kernel security patch, such as `apt upgrade linux-image`. | `kubectl logs` shows `kernel headers not found` or `gcc not found` for the new kernel, as reported by `uname -r`. | Install matching `linux-headers-$(uname -r)` on the node image. Or enable `driver.usePrecompiled: true`, so the operator pulls precompiled kernel modules instead of compiling on boot across 500 nodes. |
| 7 | Work on a GPU slows or fails after a stale CDI file | After a driver upgrade or a GPU swap, some pods see the wrong set of devices, or none. | `nvidia-ctk cdi list` shows names that no longer match the GPUs in `nvidia-smi -L`. The file was written before the change. | Regenerate the CDI file with `nvidia-ctk cdi generate`, then restart the pods that need the new list. |
| 8 | Container cannot load `libcudart.so` or `libcuda.so.1` | A pod starts, but the first CUDA call fails with a missing shared library error. | `ldconfig -p` on the host lists `libcuda.so.1`, but the container does not. The CUDA Toolkit path is missing from the image. | Check whether the failing library is the Runtime (from the image) or the Driver (from the host). Rebuild the image for a missing Runtime. Fix the injection on the node for a missing Driver. |
| 9 | Pod on a new node pool gets slow startup with no error | Startup and first-request times are much higher on the new GPU model, and the logs show nothing unusual. | The binary has PTX, but it lacks native SASS for the new architecture. The first run pays for JIT compilation. | Add the new architecture to the build list, and rebuild the image. Keep the compute cache on persistent storage. |
| 10 | `nvidia-smi` in a pod shows no processes, although memory is in use | An engineer believes the GPU is idle, but memory and utilization say otherwise. | The process table cannot map host PIDs inside the container PID namespace. The memory line is still correct. | Read the process table on the host, or use the per-pod metrics that the exporter collects. Do not enable host PID sharing on untrusted pods. |

When a symptom matches more than one row, walk the ladder from the bottom and take the first layer that fails. The triage habit is the same for each row. Read the symptom, find the evidence in the middle column, and apply the fix that targets that layer. Do not reboot the node first. A reboot clears the state, so the evidence is gone, and you can no longer tell which layer broke.

### Checkpoint questions for 6.2 (20)

<details>
<summary>1. Name the seven layers of the NVIDIA GPU software stack from a high-level Python application down to the physical GPU hardware.</summary>

1. AI frameworks and compilers such as PyTorch, TorchDynamo, TorchInductor, JAX, and TensorFlow.
2. Domain and Python CUDA libraries such as cuBLAS, cuDNN, NCCL, CUTLASS, Triton, Warp, cuTile, and cuPyNumeric.
3. The CUDA Runtime API library `libcudart.so` in user space, shipped inside the CUDA Toolkit.
4. The CUDA Driver API and user-mode driver `libcuda.so.1` in user space. It ships with the host driver and is mounted into containers.
5. Linux character device nodes under `/dev/nvidia*`.
6. The NVIDIA kernel-mode driver modules in the host Linux kernel.
7. Physical GPU silicon with PCI vendor ID `10de`.
</details>

<details>
<summary>3. Why does `import torch` (and even `torch.cuda.is_available() == True`) not prove that a container can execute code on a GPU?</summary>

CUDA Runtime initialization is lazy. Importing PyTorch does not touch the GPU, and checking availability only verifies device enumeration through `cudaGetDeviceCount()`. Context creation, memory allocation, and loading native SASS or JIT-compiling PTX wait until the first operation that runs on the device. Examples include allocating a tensor on CUDA or running `cuda-validate`.
</details>

<details>
<summary>5. Which `/dev/nvidia*` character devices must exist for a standard CUDA and Unified Memory workload to run, and what are their major and minor device numbers?</summary>

- `/dev/nvidia0` has major 195 and minor 0 for GPU 0. Later GPUs increment the minor number.
- `/dev/nvidiactl` has major 195 and minor 255. It is the master control device that every CUDA process opens.
- `/dev/nvidia-modeset` has major 195 and minor 254. It is the mode-setting device node.
- `/dev/nvidia-uvm` and `/dev/nvidia-uvm-tools` use a dynamic major number, such as 234 or 238. They are required for Unified Memory.
</details>

<details>
<summary>11. If a host node's driver is upgraded to 535.154.05, do data scientists need to rebuild legacy Docker containers that contain CUDA Toolkit 11.4? Why or why not?</summary>

No. Driver backward compatibility means a newer host driver natively supports API calls from older CUDA Toolkit runtimes inside the container. A conflict only occurs when a container carries a newer CUDA Toolkit than the host driver supports.
</details>

<details>
<summary>13. What causes `NVRM: API mismatch: the client has the version 535.104.05, but this kernel module has the version 525.105.17`, and how do you fix it?</summary>

User-space tools were upgraded to the newer version, but the older kernel module is still loaded in kernel memory. A running process held `/dev/nvidia*` open during the upgrade. Fix it by killing the processes that `lsof /dev/nvidia*` finds, then unloading and reloading the kernel modules. Or drain and reboot the node.
</details>

<details>
<summary>16. Why does `nvidia-smi` run inside a container often show an empty Processes list, even when a Python training script inside that container is actively using 40 GB of VRAM?</summary>

The host kernel driver tracks GPU allocations by host PID. The container runs in an isolated PID namespace, where that process is PID 1. The host PID directory does not exist inside the container's `/proc` filesystem. So `nvidia-smi` inside the container cannot resolve the process entry.
</details>

<details>
<summary>17. What happens if a base image or CI template accidentally leaves `NVIDIA_VISIBLE_DEVICES=none` or `CUDA_VISIBLE_DEVICES=""` in the container environment?</summary>

- `NVIDIA_VISIBLE_DEVICES=none` tells the NVIDIA Container Toolkit not to inject any GPUs into the container.
- `CUDA_VISIBLE_DEVICES=""` hides all GPUs from the CUDA Runtime. Device enumeration then returns zero devices, even if the `/dev/nvidia*` nodes are present.
- Both settings produce zero visible GPUs with no hardware error log. Operators should inspect environment variables first.
</details>

<details>
<summary>20. Contrast the three GPU sharing strategies, Time-Slicing, MPS (Multi-Process Service) and MIG (Multi-Instance GPU), in terms of compute concurrency, memory isolation and fault isolation.</summary>

- Time-Slicing switches contexts over time across pods. It works on all GPUs, but it gives no memory isolation and no fault isolation.
- MPS funnels multiple processes into a shared GPU context, for spatial SM concurrency. It gives no hardware fault isolation if one client triggers a fatal GPU fault.
- MIG on A100, A30, H100, H200 and B200 partitions the hardware into up to 7 instances. Each instance gets dedicated SMs, memory controllers and L2 cache slices. That gives strict hardware memory, bandwidth and fault isolation.
</details>

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means and a fix. Work through the checks before you change anything. Start with the symptom. Look at the wide picture first, then gather evidence. Fix the smallest thing you can. Finally, check that the symptom is gone.

These six cases use the commands and ideas from this chapter. Read each output, and decide what the next command should be. Each case uses the console output that an SRE would see on a GPU node or in a GPU pod.

#### Case 1: nvidia-smi says it failed to communicate with the NVIDIA driver

Situation: an alert fires for a GPU node in the training pool. Running `nvidia-smi` on the node prints `NVIDIA-SMI has failed because it couldn't communicate with the NVIDIA driver`. Scheduled jobs on the node are failing with device errors. The team upgraded the driver packages last night.

What you check first:

1. `cat /proc/driver/nvidia/version` to read the version of the kernel module that is running.
2. `nvidia-smi --version` to read the version of the user-space tools.
3. `lsmod | grep nvidia` to see which kernel modules are loaded.
4. `dmesg | grep NVRM | tail -n 20` to read the kernel's driver messages.
5. `ls -l /dev/nvidia*` to confirm the device nodes still exist.

What the output tells you: if the kernel line and the tools line show different versions, the upgrade left a mixed set. The `dmesg` line `NVRM: API mismatch` names both versions. If `lsmod` shows no nvidia modules at all, the module did not load, and `dmesg` usually names the reason. If the device nodes are missing, the kernel module is not running. A message with the same version on both sides, and no NVRM errors, points to a different fault, such as a dead GPU. Check the next case.

The fix: drain the node first with `kubectl cordon` and `kubectl drain`, so no new work lands on it. Check `lsof /dev/nvidia*` for processes that still hold the old module open. Stop them, unload the modules in dependency order, and load the matching version. If the unload fails, drain and reboot the node. Do not reboot first, because the reboot erases the evidence of the mismatch. Confirm the fix with `nvidia-smi` and the cuda-validate program from section 4.4.

#### Case 2: A GPU is missing from nvidia-smi

Situation: the node reports 7 GPUs, but the server has 8. The job scheduler shows one less GPU allocatable than expected. `kubectl describe node gpu-node-3` shows `nvidia.com/gpu` at 7.

What you check first:

1. `nvidia-smi -L` to list the GPUs the driver can see.
2. `lspci -Dnn | grep -i nvidia` to see which GPUs the PCIe bus can see.
3. `journalctl -k | grep -i xid` and `dmesg | grep -i xid` to read the Xid codes from the kernel log.
4. `kubectl describe node gpu-node-3 | grep -i nvidia.com/gpu` to compare the scheduler's count with the driver's count.

What the output tells you: if `lspci` lists the card but `nvidia-smi` does not, the driver lost the device. Look for Xid 79, which means the GPU fell off the bus. If `lspci` does not list the card, the hardware or the slot is the problem, and the card is not reachable from the server. Xid 92 or 45 in the log before the drop shows an early warning. Use the tier rules from section 5.1. Tier 3 means stop scheduling on the card.

The fix: cordon and drain the node. Try a PCIe remove and rescan, then run `dcgmi diag -r 3`, as section 5.1 describes. If the card does not return, or if `lspci` cannot see it, reseat the card or open an RMA with the vendor. Keep the logs with the ticket. Do not replace the card before you capture the Xid lines.

#### Case 3: GPU clocks are throttled, and step time is slow

Situation: a fine-tuning job on an H100 node runs at 100 percent `GPU-Util`, but its step time has grown by about 25 percent since yesterday. Nothing in the job code changed.

What you check first:

1. `nvidia-smi -q -d PERFORMANCE` to read the active throttle reasons.
2. `nvidia-smi --query-gpu=temperature.gpu,power.draw,power.limit,clocks.current.sm,clocks.max.sm --format=csv` to compare the live clock with the maximum.
3. `nvidia-smi -q -d TEMPERATURE` to read the slowdown and shutdown temperatures for this model.
4. `nvidia-smi -q -d CLOCK` to read the current and maximum clock values.
5. `ipmitool sdr type Fan` to check the chassis fans through the BMC.

What the output tells you: the clock reads 1200 MHz while the maximum is 1980 MHz, and the reasons show `SW Thermal Slowdown` active. The mask is `0x0000000000000020`. The temperature is near the slowdown value. That means heat is the cause. If one card is hot and its neighbors are not, check that card's airflow. If every card in the rack is hot, check the inlet temperature and the facility cooling. If the mask shows `SW Power Cap`, compare `power.limit` with `power.default_limit`. A lower limit that nobody meant to set is the cause. If no reason is active and the clock is still low on a cool card, look for a leftover clock lock.

The fix: for heat, clean filters, check fans through the BMC and escalate to facilities if the whole rack is affected. For a power cap that nobody meant, restore the default limit with `nvidia-smi -pl` at the default value, and record the change. For a leftover clock lock, run `nvidia-smi -rgc`. Confirm the fix by watching `nvidia-smi dmon` for a few minutes, and check that the clock returns to the expected value.

#### Case 4: CUDA driver version is insufficient for CUDA runtime version

Situation: a new container image based on CUDA 12.2 fails on a node in the older pool. The job prints `CUDA driver version is insufficient for CUDA runtime version`. The same image runs on the newer pool without changes.

What you check first:

1. `nvidia-smi` on the node, and read the CUDA version in the banner. That is the highest CUDA Driver API the host driver supports.
2. `cat /proc/driver/nvidia/version` to read the exact kernel driver version.
3. Inside the container, `ldconfig -p | grep libcudart` to see which Runtime library the image carries.
4. Inside the container, `ls /usr/local/cuda/compat` to see whether forward-compatibility files are present.
5. Inside the container, `echo $LD_LIBRARY_PATH` to see whether the compat directory is first in the search path.

What the output tells you: a banner that shows a CUDA version lower than the image's runtime, and no compat directory, is the failure in rule 3 of section 2.3. The host driver is too old for the runtime, and the image has no bridge. If the compat directory exists but is not first in `LD_LIBRARY_PATH`, the bridge is present but not used. If the host driver is in the supported branch, the compat files will make the image run.

The fix: the clean fix is to upgrade the host driver on the older pool to a version that supports the image's runtime. As a short-term fix, put `/usr/local/cuda/compat` first in `LD_LIBRARY_PATH` in the entrypoint, and confirm that the compat files match a supported branch. Or pin the image to an older CUDA tag that the old pool supports. Do not mix the compat libraries with host libraries from a different version. Confirm the fix by running cuda-validate on the old pool and reading the exit status.

#### Case 5: The container cannot see the GPU

Situation: a pod on a GPU node starts, but PyTorch prints `RuntimeError: No CUDA GPUs are available`. Another pod on the same node runs fine. The host `nvidia-smi` shows all GPUs healthy.

What you check first:

1. `kubectl exec -n team-a trainer-0 -- env | grep -E 'NVIDIA_VISIBLE|CUDA_VISIBLE'` to see the visibility variables inside the pod.
2. `kubectl exec -n team-a trainer-0 -- ls -l /dev/nvidia*` to see whether the device nodes were injected.
3. `kubectl exec -n team-a trainer-0 -- ldconfig -p | grep libcuda` to see whether the user-mode driver is visible.
4. On the node, `nvidia-ctk cdi list` to see the device names that the CDI file offers.
5. On the node, `grep -E 'enable_cdi|nvidia' /etc/containerd/config.toml` to check the runtime configuration.

What the output tells you: `NVIDIA_VISIBLE_DEVICES=none` or `CUDA_VISIBLE_DEVICES=""` in the environment is the cause, and the device nodes will be missing. Remove the variable from the pod spec or the image. If the variables are fine but `/dev/nvidia*` is missing, the injection failed. An empty `nvidia-ctk cdi list` means the CDI generation found no GPUs. A list that is correct, with no `enable_cdi` line in the containerd configuration, means the runtime never read the file. If `libcuda.so.1` is missing inside the container, the injection did not mount it.

The fix: remove the empty visibility variable from the pod or the image. Regenerate the CDI file with `sudo nvidia-ctk cdi generate --output=/var/run/cdi/nvidia.yaml`. Set `enable_cdi = true` in containerd, and restart containerd on the node. Restart the failing pod, and confirm with cuda-validate that the device count is correct. Do not restart the host driver to fix a container-only fault.

#### Case 6: Persistence mode and MIG state surprise a job

Situation: two surprises hit the same GPU pool in one week. The first is that every job on an idle node waits about 20 seconds before the first CUDA call returns. The second is that a job asking for one full GPU sees only a small slice of memory, and `nvidia-smi -L` lists several devices where the team expects one.

What you check first:

1. `nvidia-smi --query-gpu=index,name,persistence_mode --format=csv` to read the persistence state of every GPU.
2. `systemctl status nvidia-persistenced` to see whether the daemon runs.
3. `nvidia-smi -L` to list the GPUs and any MIG instances, with their UUIDs.
4. `nvidia-smi --help-query-gpu | grep -i mig` to find the exact MIG field names on this driver, because the names can change between releases.
5. Query the MIG mode field that step 4 reports, for each GPU, to read whether MIG is on.

What the output tells you: `Disabled` in the persistence column, with no daemon running, is the cause of the slow first call. The driver deinitializes the GPU when no client holds it, so the next job pays the start-up cost again, as section 4.1 explains. If MIG mode reads enabled, the GPU is split into instances. `nvidia-smi -L` then lists MIG devices, not one whole GPU. A job that expects a whole GPU sees one slice. Both surprises can come from a node image that changed, so check the image history before you blame the job.

The fix: run `nvidia-persistenced` on every node, through `systemctl enable --now nvidia-persistenced` in the node image. For MIG, disable MIG mode only with the node drained and no jobs running, because the mode change needs a GPU reset. Then update the job's resource request so it matches the MIG device names, or keep MIG on and tell the team the new device list. Confirm the fix by timing the first CUDA call on an idle node, and by checking the `nvidia-smi -L` output against the expected count.

