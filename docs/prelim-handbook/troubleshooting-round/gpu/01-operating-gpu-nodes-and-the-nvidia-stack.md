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

### Why this matters for AI infrastructure

A training engineer writes to the on-call channel. The job has been running at 100 percent GPU utilization for six hours, and the loss has not moved. On the host, `top` shows a calm CPU, the disks are quiet and the network links are idle. Every Linux metric says the server is healthy. The GPUs say something else, and you only hear it if you know where to listen.

The reason is that to the host kernel, an NVIDIA GPU is just a device on the PCIe bus. Linux does not schedule its warps, track its memory or read its die temperature. A warp is a group of threads that the GPU runs together. The die is the small piece of silicon inside the chip. Those facts live inside the GPU and its driver. You reach them through `nvidia-smi` and DCGM.

Three dashboard numbers mislead people more than any others. The utilization percentage can read 100 while no useful math happens. The memory figure can read 95 percent on a healthy job. The clock speed can fall by a fifth while utilization stays the same. Each of these is accurate about one narrow thing, and none of them tells you the whole story. This part explains each of the three. It then shows how to read the throttle reasons, the topology and the Xid error codes. Together they tell you what the hardware is really doing.

:::tip In one minute
- Does GPU utilization show how busy the chip is? Not really. It means a kernel was running during the sample window. It does not say how many SMs were busy or whether they did useful work. For an honest figure, use `DCGM_FI_PROF_SM_ACTIVE` and `DCGM_FI_PROF_PIPE_TENSOR_ACTIVE`.
- Why does memory used look so high? `nvidia-smi` memory used includes everything the framework has reserved, such as the PyTorch caching pool. High reserved memory is normal. Compare allocated with reserved before you worry.
- Where do you look when a job is slow? Start with the throttle bitmask in `clocks_throttle_reasons.active`, which records why clocks dropped. Read it first when a job is slow and the GPU looks busy.
- Why keep the driver initialized? Enable persistence mode with `nvidia-persistenced`, so the driver keeps the GPU initialized between jobs and the first CUDA call is not slow.
- What does a hang look like? An NCCL hang often shows every rank near 100 percent utilization, because the NCCL kernels spin while they wait for a peer that never arrives. NCCL is the NVIDIA collective communication library that GPUs use to talk to each other.
:::

### Prerequisites and outcomes

Before this part, you should know the basic ideas of GPU architecture. Those are the SM, the warp and the kernel. You should also know the GPU memory layers, the PCIe and NVLink links between GPUs, and the main GPU product lines. NVLink is a fast link between GPUs inside one server.

This part walks through how to sort GPU telemetry into metrics, logs and traces. It then sorts the signals into execution, memory, and thermal or power signals. It explains why utilization, memory used and clock speed each mislead, and which counters do not. Next it compares PyTorch allocated memory, reserved memory and free driver memory. It decodes the throttle bitmask into thermal, power and hardware causes. It finishes with a node baseline (persistence mode, power limit, clock lock and `dmon` streaming) and an ordered checklist for a slow GPU job. The checklist includes sorting Xid codes into three tiers.

### 1. The GPU observability architecture

Picture a dashboard that plots only one-minute averages. A half-second thermal spike disappears into the average, and nobody can say why latency jumped during that minute. Observability means collecting the specific signals that let you tell one failure from another. Observability is the practice of collecting evidence about a running system, so you can explain what it is doing.

The standard split is three kinds of evidence. Metrics are numbers over time. Logs are discrete events. Traces record timing and causality. For a GPU, each kind of evidence can cover three kinds of hardware signal. These signals are execution, memory, and thermal and power.

```mermaid
flowchart TD
  P1["1. Metrics<br/>numbers over time"] --> S["Three signal categories"]
  P2["2. Logs<br/>discrete events"] --> S
  P3["3. Traces<br/>timing and causality"] --> S
  S --> S1["Execution"]
  S --> S2["Memory"]
  S --> S3["Thermal and power"]
```

The diagram shows the two axes together. The three pillars are the kinds of evidence, and the three signal categories are the kinds of hardware behavior. A useful incident note names one of each. For example, a metric shows thermal power falling, a log shows a fault on the same GPU, and a trace shows which kernel was waiting when the slowdown began.

| Pillar | Sampling cadence | Primary tools | Question answered and limitation |
|---|---|---|---|
| Metrics | 1 to 10 Hz up to 15 to 30 s intervals | `nvidia-smi`, DCGM, Prometheus, Grafana | What is happening on average? A 60-second average can read a healthy 72°C while the die spiked to 85°C for 500 ms and throttled. |
| Logs | Event-driven on state changes | `dmesg`, `journalctl`, Xid events | What broke and why? Silent while filters clog or memory bandwidth saturates, until a hard fault fires. |
| Traces | Per kernel launch and memory copy | Nsight Systems, Nsight Compute, PyTorch Profiler | Where did the time go? Produces gigabytes per second per GPU, so it cannot run cluster-wide all the time. |

Hz means cycles per second. A rate of 10 Hz is ten samples each second. The cadence column explains the cost of each pillar. Metrics are cheap enough to run all the time, but they average away short events. Logs are almost free, because they are written only when something changes, but they stay quiet about slow drift. Traces show the most detail, and the amount of data they produce is why you turn them on for a short window rather than leaving them running. Most real diagnoses start with metrics, move to logs to find the event, and finish with a trace from the window that matters.

| Signal category | Examples |
|---|---|
| Execution | SM activity, active warps, Tensor Core pipeline activity, instruction issue rate, SM clock |
| Memory | Allocated tensor memory, the framework cache, HBM bandwidth activity, L2 hit rate, PCIe and NVLink throughput |
| Thermal and power | Die temperature, power draw against the limit, throttle reason bitmask |

HBM is the high-bandwidth memory on the GPU board. L2 is a cache shared by the SMs. The examples table is a checklist of names to look for when you build a dashboard. Execution signals tell you whether the compute units are doing work. Memory signals tell you whether the data is arriving fast enough. Thermal and power signals tell you whether the hardware is holding back on purpose. A slowdown usually shows up in one of these three, and the name of the category tells you where to look next.

#### 1.1 Why host queue models fail on a GPU

Imagine an operator who has spent years reading CPU dashboards. A busy CPU shows a long run queue, and a long run queue tells the operator where the work is piling up. A run queue is the line of tasks waiting for a CPU. Brendan Gregg's USE method gives the same habit a name. USE stands for utilization, saturation and errors. It checks those three things for every resource. On a CPU, saturation is easy to see because `/proc/loadavg` and `vmstat` show the run queue directly.

A GPU hides its queues from the host. Thousands of threads are scheduled inside each SM by hardware warp schedulers. CUDA streams feed hardware rings that the GPU firmware manages. A CUDA stream is an ordered list of GPU work. A ring is a fixed-size queue in memory. These rings are not visible to the host operating system. If the host submits work faster than the GPU finishes it, the host thread blocks inside a call such as `cudaStreamSynchronize()`. That call waits until the GPU finishes its queued work, and the thread shows up as sleeping. If the host submits tiny kernels one at a time, the GPU drains its ring between launches and drops its clocks. Neither state appears in the host run queue. You have to read counters from the GPU itself to see either one.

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

#### 2.2 Utilization you can trust

If the headline number lies, which signal should you alert on? DCGM exposes profiling counters that measure what the hardware actually did. They need the profiling module of DCGM and cost a small amount of overhead, which is why they are not the default. Turn them on for the nodes that matter, and use the defaults everywhere else.

| Metric | What it measures | How to read it |
|---|---|---|
| `DCGM_FI_PROF_SM_ACTIVE` | Fraction of time an SM has at least one warp resident, averaged over all SMs | Near 1.0 on a busy job. A single spinning block gives about 1 in 132. |
| `DCGM_FI_PROF_SM_OCCUPANCY` | Resident warps as a fraction of the maximum an SM can hold | Low values with high SM activity point to a launch or kernel shape problem. |
| `DCGM_FI_PROF_PIPE_TENSOR_ACTIVE` | Fraction of cycles the Tensor Core pipe is active | The best single indicator that matrix math is happening. |
| `DCGM_FI_PROF_DRAM_ACTIVE` | Fraction of cycles the HBM interface is transferring data | High value with low Tensor activity means memory-bound. |

The single spinning block in the first row is the same case as the utilization lie. Averaged over all SMs, one busy SM out of 132 barely moves the number. That is why the profiling counter tells you the truth where the headline does not. The Tensor Core row is the one to watch on training nodes. A healthy dense training step on a large model shows high Tensor activity. A dataloader stall shows low SM activity and low Tensor activity together. A dataloader is the code that reads and prepares the training data. In that case `GPU-Util` can still look reasonable, because short kernels keep arriving, even though the chip spends most of its time waiting for data.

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

The headroom figure is an upper bound. The 1.8 GB inside the pool can be split into pieces too small for one large tensor. That is the fragmentation case in section 5.4. The function `analyze_pytorch_memory_state()` in `code/part10/gpu_node_ops.py` computes these numbers.

Alerting when `nvidia-smi` memory crosses 80 percent produces constant false alarms, because a healthy job often sits there. Alert on true headroom, or on a falling trend in free driver memory across a deployment. When you suspect fragmentation, use `torch.cuda.memory_summary()`. It shows the gap between reserved and allocated memory, broken down by pool.

#### 2.4 The clock speed lie

A third trap appears when utilization reads 100 percent and step times grow. A step is one pass of training over one batch of data. Picture a rack where a fan has failed. The cards next to it warm up, and the GPUs lower their clocks to protect themselves. Each instruction now takes longer, and the GPU is still busy, so the utilization number does not move. The cause is often a fan that failed, a filter that clogged or a cold aisle that warmed up. A cold aisle is the cool air path that feeds the server fronts. Always plot `clocks.current.sm` beside utilization, so a drop in clocks shows up next to the number it is hiding.

The table gives A100 examples. Your own device reports its limits through `nvidia-smi -q -d CLOCK`.

| Clock regime | Example on A100 | Meaning |
|---|---|---|
| Peak SM clock | 1410 MHz | Full speed. Compare with `clocks.max.sm` on your device. |
| Idle clock | About 300 MHz at low power | Normal clock gating when no kernels run. A clock alert must not fire on idle nodes. |
| Throttled clock | 1200 MHz at 85°C, about 15 percent lower | A thermal or power limit is active. Read the throttle reason next. |

The three rows form a simple ladder. The peak row is what the card can do when nothing holds it back. The idle row is normal, and an alert that fires on it will page someone for no reason. The throttled row is the one that needs a reason, and the throttle bitmask in the next section is where that reason is recorded.

### 3. Clocks, power caps and throttle reasons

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

#### 3.3 Power capping and clock locking

When a rack runs close to its breaker limit, or an engineer needs jitter-free latency numbers, automatic settings cause trouble. Power spikes during dense matrix bursts can trip breakers. A breaker is the electrical switch that cuts power when the load is too high. Automatic frequency scaling adds noise to P99 inference benchmarks. P99 means the latency that all but the slowest one percent of requests beat. A single slow clock change can move that number a lot.

Two `nvidia-smi` controls help. A power cap with `-pl` sets a ceiling below the factory default, within the range the device allows. When draw nears the cap, the GPU lowers SM clocks to stay under it. A clock lock with `-lgc` pins the SM frequency range to remove frequency scaling jitter. The reset command `-rgc` restores automatic scaling.

```bash
# Cap GPU 0 at 500 W
sudo nvidia-smi -i 0 -pl 500

# Lock GPU 0 SM clock at 1410 MHz for reproducible benchmarks
sudo nvidia-smi -i 0 -lgc 1410,1410

# Return GPU 0 to automatic clock scaling
sudo nvidia-smi -i 0 -rgc
```

Each command has one job. The first changes the power ceiling. The second fixes the clock to one value. The third hands control back to the driver. These commands change the hardware behavior for everyone who uses the GPU. Run them on a node that is out of production for the test, and put the reset in the same runbook as the change. A runbook is the written step list for a change or a recovery.

A power cap that someone set for a benchmark and forgot is a classic slow-node cause. Compare `power.limit` with `power.default_limit` across the fleet. Any card where the first is lower than the second is capped, on purpose or by mistake. The difference is worth explaining in the runbook.

#### 3.4 NVML under nvidia-smi and DCGM

A monitoring script that runs `nvidia-smi` in a tight loop wastes CPU and churns driver handles. Both `nvidia-smi` and DCGM sit on the NVIDIA Management Library, NVML, in `libnvidia-ml.so`. NVML is the C library that exposes the driver's device state. Custom agents should call NVML directly. They should initialize it once at startup, and bind devices by UUID, because logical indices can shift across reboots. A UUID is a unique text ID for one device.

| NVML function | Returns | Note |
|---|---|---|
| `nvmlInit_v2()` and `nvmlShutdown()` | Library setup and teardown | Once per daemon, not per poll. |
| `nvmlDeviceGetHandleByUUID()` | Device handle | Prefer UUID over index. |
| `nvmlDeviceGetUtilizationRates()` | GPU and memory percentages | Same coarse definition as section 2.1. |
| `nvmlDeviceGetMemoryInfo()` | Total, free and used bytes | Driver-level, so it includes framework caches. |
| `nvmlDeviceGetTemperature()` | Core temperature in Celsius | Compare with the slowdown temperature. |
| `nvmlDeviceGetPowerUsage()` | Power in milliwatts | Divide by 1,000 for watts. |
| `nvmlDeviceGetCurrentClocksThrottleReasons()` | 64-bit bitmask | AND it with the reason flags. |
| `nvmlDeviceSetGpuLockedClocks()` and `nvmlDeviceResetGpuLockedClocks()` | Lock or reset SM clocks | Same effect as `-lgc` and `-rgc`. |

The table is a reference for writing an agent. Two rows deserve a second look. The power function reports milliwatts, so a dashboard that expects watts must divide. The throttle function returns the whole bitmask. You must AND it with each flag before you decide anything. AND is a bitwise operation that keeps only the bits both numbers share. A reading of the raw number alone is not a diagnosis.

#### 3.5 Prefill and decode on an inference node

On an LLM server such as vLLM or TensorRT-LLM, clocks and power show the two phases of a request. TensorRT-LLM is NVIDIA's inference library for large language models. Prefill processes all the prompt tokens at once, and it is compute-bound. Power rises toward the limit and clocks boost. Decode produces one token at a time. It reads the model weights for each token, and it is memory-bandwidth bound, so power falls and clocks can drift down. A token is a small piece of text, such as a word or part of a word. Seeing the two phases in the telemetry lets you match a power curve to what the server is doing.

| Phase | Bottleneck | Power on H100 SXM | SM clock behaviour |
|---|---|---|---|
| Prefill | Compute-bound matrix math across the prompt | Near the 700 W ceiling | Boosts toward 1800 to 1980 MHz |
| Decode | HBM bandwidth, a few operations per byte | Roughly 350 to 450 W | Frequency scaling lowers clocks during stalls, then boosts again on prefill |

Without a clock lock, this swing adds jitter to time to first token and inter-token latency. Time to first token is how long a user waits before the first word appears. Inter-token latency is the gap between words after that. Lock clocks for benchmarks, so the numbers are repeatable. In production, decide deliberately, because a lock also gives up boost headroom during prefill bursts.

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

#### 4.2 Scripted inventory

Query structured CSV fields rather than scraping the default table. The query below asks for one line per GPU, with every field named. The output keeps its column order, so a script can read it by column name.

```bash
nvidia-smi --query-gpu=index,uuid,pci.bus_id,driver_version,memory.total,memory.used,memory.free,temperature.gpu,power.draw,power.limit,clocks.current.sm,clocks.max.sm,clocks_throttle_reasons.active \
  --format=csv
```

The fields cover the four things an inventory needs. The identity fields are index, UUID and PCI bus address. The software field is the driver version. The memory fields show total, used and free. The thermal, power and clock fields show the live state, and the throttle field shows why clocks are held. Store the UUID, not the index, as the key in your inventory. Indices can change after a reboot.

#### 4.3 High-frequency streaming with dmon and pmon

Prometheus usually polls every 15 to 30 seconds. That averages away short bursts of throttling, and a short burst can vanish entirely between two polls. `nvidia-smi dmon` and `nvidia-smi pmon` stream at 1 to 10 Hz. That is fast enough to catch those bursts while you watch a node. Think of `dmon` as a whole-GPU view and `pmon` as a per-process view.

```bash
# Device metrics each second: power, SM util, clocks, video, memory util, ECC, temperature
nvidia-smi dmon -s pucvmet -d 1

# Per-process SM and memory utilization each second
nvidia-smi pmon -s um -d 1
```

The first command prints a row per GPU each second. The selector letters choose the columns. The second prints a row per process that is using the GPU. That helps when two containers share one card. Run them during an incident, and stop them once you have what you need. Streaming every second produces more output than a dashboard needs.

A healthy dual-GPU training run looks like this.

```text
# gpu   pwr  gpu  mem   enc   dec  mclk  pclk    fb  bar1 sbecc dbecc temp
# Idx     W    %    %     %     %   MHz   MHz    MB    MB  errs  errs    C
    0  185   85   82     0     0  1410  1410 28400     0     0     0   68
    1  195   84   81     0     0  1410  1410 28400     0     0     0   72
```

Read one row at a time. The gpu and mem columns are the two utilization numbers that matter most. Power draw is nearly the same on both cards, and it stays steady. Clocks hold at 1410 MHz, which means the card is not throttling. The two ECC error columns read zero, and the temperature is in the high 60s to low 70s, which is normal for sustained load. Each of those is a thing you check before you suspect the job.

SM utilization is 85 and 84 percent. Memory activity is 82 and 81 percent. Processor clocks hold at 1410 MHz, and the double-bit ECC counters read zero. Double-bit ECC counts errors that the hardware could not correct, so zero there is the most important reading in the row.

#### 4.4 Topology and PCIe link negotiation

Topology describes how the GPUs and CPUs are wired to each other. Two GPUs under the same PCIe switch can exchange data directly. Two GPUs on different CPU sockets may have to cross a slower link. The commands below show that wiring and check the PCIe link speed of each card. A socket is the physical slot on the board that holds one CPU chip.

```bash
# Topology matrix and peer-to-peer read and write capability
nvidia-smi topo -m
nvidia-smi topo -p2p r
nvidia-smi topo -p2p w

# PCIe capability (LnkCap, for example 32GT/s Gen5) against the negotiated state (LnkSta)
for bdf in $(lspci -D | grep -Ei 'NVIDIA' | awk '{print $1}'); do
  echo "=== GPU $bdf ==="
  sudo lspci -s "$bdf" -vv | grep -E 'LnkCap:|LnkSta:'
done

# NUMA node of each GPU; -1 means unknown
for bdf in $(lspci -D | grep -Ei 'NVIDIA' | awk '{print $1}'); do
  printf "%-14s NUMA=%s\n" "$bdf" "$(cat /sys/bus/pci/devices/$bdf/numa_node 2>/dev/null || echo unknown)"
done
```

The first group prints a matrix. Each cell describes the link between two GPUs, or between a GPU and a CPU. The peer-to-peer commands report whether each pair can read and write the other's memory directly. The second group compares what each card can do (LnkCap) with what it negotiated (LnkSta). The third group prints the NUMA node of each GPU. A NUMA node is one memory-and-CPU region on a multi-socket machine. The NUMA node closest to a GPU is the one to use for its data loader. Pin data loaders to the matching NUMA node, so CPU work and GPU work sit on the same side of the machine.

If `LnkSta` shows a lower speed or width than `LnkCap`, the link has trained down. Training a link means the two ends agree on a speed during startup. A trained-down link is usually a seating, riser or cable fault. It halves host-to-GPU bandwidth without any error message. The job still runs, and it simply runs slower. Reseat the card, check the riser, and compare the link with a healthy neighbor before you replace anything. A riser is the small board that holds a card at a right angle.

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

The PSU sizing rule of thumb is GPU count times watts per GPU times 1.3 for headroom. The 1.3 factor leaves room for spikes above the average draw. Four 300 W GPUs need at least 1,560 W.

#### 5.3 Fans: many data center GPUs have none

`nvidia-smi --query-gpu=fan.speed` returns a value only on cards with an on-board fan. Passively cooled cards such as the H100 PCIe and the L40S report N/A. SXM modules on HGX baseboards report N/A too. An HGX baseboard is the board that holds several SXM GPU modules. These cards get their cooling from chassis fans instead. The BMC controls the chassis fans. You can reach the BMC over the network. Query it with `ipmitool sdr type Fan`, or with Redfish, which is the standard web interface to the same data. One fan at 0 RPM beside neighbors turning at 8,400 RPM is a failed fan. RPM means revolutions per minute.

Do not open a data center GPU to replace thermal paste yourself. Cordon the node, capture logs and open a vendor RMA. Cordon means marking the node so no new work lands on it. RMA means return merchandise authorization, the vendor process for a warranty replacement.

#### 5.4 When throttle reasons are clear and utilization still misleads

If no throttle bit is active and Tensor activity is low, the GPU spends its time on overhead instead of matrix math. The table below lists four common overhead causes. Each one has a counter that shows it and a remedy that targets it. Use the counter first, so you fix the cause you have measured rather than the one you suspect.

| Bottleneck | Signal | Remedy |
|---|---|---|
| PCIe copy stall | `DCGM_FI_PROF_PCIE_RX_BYTES` is saturated while compute waits on host transfers. | Use `pin_memory=True` in DataLoaders and overlap asynchronous copies. |
| Precision stall | High FP32 activity while `DCGM_FI_PROF_PIPE_FP16_ACTIVE` reads zero. | Enable automatic mixed precision so math runs on Tensor Cores. |
| Fragmentation | CUDA out-of-memory error while `nvidia-smi` shows free memory. `torch.cuda.memory_summary()` shows a wide gap between reserved and allocated. | Set `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True`, reduce shape variety, and use `torch.cuda.empty_cache()` sparingly. |
| Missed spikes | Point-in-time `nvidia-smi` looks normal during sporadic slowdowns. | Stream `DCGM_FI_DEV_CLOCK_THROTTLE_REASONS` and `DCGM_FI_DEV_GPU_TEMP` through dcgm-exporter. |

The first two rows are about the work the GPU is asked to do. A copy stall means the data is not arriving. A precision stall means the math is not using the fast units. The fragmentation row is about memory layout. Here the free space exists, but it is split into pieces too small for the request. The missed spikes row is about measurement. The sampling interval is too coarse to catch a short event. Each row names a different kind of problem, so the counter in the middle column is the thing to check first.

How large is the clock drop to expect? Examples range from about 7 percent (1980 to 1833 MHz) to 15 percent (1410 to 1200 MHz) to a severe 1500 to 500 MHz. No single number is a law of the hardware. Measure your own baseline with `nvidia-smi dmon` before an incident, so you know what normal looks like on your nodes. A drop of 7 percent may be ordinary on one fleet and alarming on another. Only your own baseline can tell you which.

#### 5.5 Persistence mode, MIG and other node settings that surprise people

Some node settings change behavior without any error. Persistence mode, covered in section 4.1, changes the first-call delay. MIG, which stands for Multi-Instance GPU, is a mode where one physical GPU is split into several smaller GPU instances. Each instance gets its own slice of SMs and memory. MIG mode is switched on per GPU, and changing it usually needs a GPU reset with no jobs running. Once MIG is on, a job that expects a whole GPU sees only a slice. The listing from `nvidia-smi -L` also changes, because it names the MIG instances. Check these settings before you blame the job. Use `nvidia-smi --help-query-gpu | grep -i mig` to find the exact query field names on your driver, because those names can change between releases.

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

### Hands-on lab: verify throttle bitmasks, memory regimes and Xid triage

This lab runs on any Linux machine or a GPU virtual machine with Python 3.10 or later. No GPU is needed, because the lab runs the diagnostic model in `code/part10/gpu_node_ops_lab.py` against fixed inputs. The commands in section 4 need a real GPU node, and this lab does not run them.

The lab checks the decision logic. It feeds fixed bitmasks, memory figures, temperatures and Xid codes into the diagnostic model. Then it compares each answer with the expected one. Because the inputs are fixed, the output is the same on every machine.

```bash
python3 code/part10/gpu_node_ops_lab.py
```

The expected output ends with 41 passed.

```text
=== Lab 6.1: Operating GPU Nodes (nvidia-smi, Clocks & Throttling) ===
  [PASS] Bitmask 0x0 decodes to ['NOT_THROTTLED']
  [PASS] Bitmask 0x1 decodes to ['GPU_IDLE']
  [PASS] Bitmask 0x20 decodes to ['SW_THERMAL_SLOWDOWN']
  [PASS] Bitmask 0x8 decodes to ['HW_SLOWDOWN']
  [PASS] Bitmask 0x24 decodes to combined SW_POWER_CAP and SW_THERMAL_SLOWDOWN
  [PASS] 85% SM util + 82% mem BW util identifies healthy MEMORY_BOUND execution
  [PASS] 85% SM util + 15% mem BW util with 2000 samples/sec identifies COMPUTE_BOUND execution
  [PASS] 85% SM util + 2% mem BW util with 0 samples/sec detects SPINNING_OR_STALLED kernel bug
  [PASS] Low SM util (<10%) evaluates to IDLE
  [PASS] 28.4 GB allocated of 30.2 GB reserved yields 1.8 GB reusable cache and 9.8 GB free from driver
  [PASS] Reserved fraction is 75.5% and active usage ratio is 94.0%
  [PASS] Flags is_oom_imminent when total free headroom is less than 1.0 GB
  [PASS] 55C is HEALTHY (30C headroom) and 70C is NORMAL (15C headroom)
  [PASS] 80C is CAUTION (5C headroom), 84C is THROTTLE_THRESHOLD, and 89C is CRITICAL_THROTTLING
  [PASS] Healthy node with persistence mode enabled, 68C temp, and 1800 MHz clocks passes audit
  [PASS] Flags disabled Persistence Mode (start-up delay per job launch)
  [PASS] Detects 87C temperature and SW_THERMAL_SLOWDOWN bitmask with reduced clocks
  [PASS] Detects external HW_POWER_BRAKE_SLOWDOWN (e.g. facility power brake or PSU failure)
  [PASS] Detects active SW_POWER_CAP when drawing 698W at 700W ceiling
  [PASS] Detects uncorrected volatile ECC memory errors and recommends node cordoning
  [PASS] Flags clock frequency deviating from configured locked range [1500, 1500] MHz
  [PASS] Rejects negative throttle bitmask
  [PASS] Rejects sm_util_pct > 100
  [PASS] Rejects allocated_gb > reserved_gb
  [PASS] Rejects negative temperature
  [PASS] Xid 79 (fell off the bus) is Tier 3 and says stop scheduling
  [PASS] Xid 92 and 45 are Tier 1 (informational / self-healing)
  [PASS] Xid 13 is Tier 2 but becomes Tier 3 when it recurs on one GPU across unrelated apps
  [PASS] Xid 94 (contained ECC) is Tier 2 and Xid 95 (uncontained ECC) is Tier 3
  [PASS] Xid 74 (NVLink) has no fixed tier and an unknown code is not guessed
  [PASS] SW thermal slowdown reason at 85C triages as thermal
  [PASS] bare HW_SLOWDOWN (0x08) is reported as thermal-or-power, not guessed as one of them
  [PASS] SW power cap with limit 200W below default 300W triages as power_cap and notes who set the limit
  [PASS] HW power brake reason triages as power_brake
  [PASS] applications-clocks setting with a cool GPU triages as a leftover operator clock lock
  [PASS] no throttle reason, 65C and clocks below max triages as workload_or_dvfs
  [PASS] unique-clock test: 1 and 3 values are stable, 4 is borderline, 6 is oscillating
  [PASS] PSU planning rule 4 x 300W x 1.3 == 1,560W
  [PASS] 100% util with TENSOR_ACTIVE 5% and no throttle is a software issue; 60% means check network/dataloader
  [PASS] hardware slowdown reason wins over Tensor activity
  [PASS] Rejects non-positive gpu_count in PSU rule

Summary: 41 passed, 0 failed (total 41)
```

Each line in the output names one rule and says whether the model followed it. The lines with "Rejects" check the input guards, which matter as much as the answers. A monitoring tool that accepts a negative temperature is hiding a bug. If a line fails, read its label first. The label names the rule, and you can find that rule in the sections above to see what changed.

### Exercises

Each exercise uses the numbers in the block after the list. Write a short answer for each one, and show the arithmetic where it is asked for.

1. Decode a throttle mask. A monitoring alert reads `clocks_throttle_reasons.active` as `0x0000000000000028`. Use the table in section 3.1 to decode it into its flags. Say what is physically happening on the GPU.
2. Same utilization, different outcome. Both GPUs in a two-GPU server report 85 percent SM utilization. GPU 0 trains at 2,048 samples per second. GPU 1 trains at 180. Write the command that shows memory bandwidth activity. Explain why GPU 1 is stalling.
3. PyTorch memory headroom. A 40.0 GB A100 has 28.4 GB allocated by PyTorch. It also reserves 30.2 GB. Calculate the reserved fraction. Calculate the best-case headroom for new tensors. Decide whether an 8.0 GB allocation can succeed. Then say what could still make it fail.
4. Read a combined throttle mask. The mask reads `0x0000000000000044`. Name the two reasons. Say which one you would investigate first. Name one command that confirms it. Name one BMC check that confirms it.
5. Persistence mode. Explain what the driver does when persistence mode is off and no job is running. State why the next job starts slowly. Name the daemon that fixes it across reboots.
6. Clock locking for inference jitter. A latency benchmark on an A100 swings between 45 ms and 70 ms at P99. Write the command that locks SM clocks at the 1410 MHz rated maximum. Write the command that restores automatic scaling.
7. Triage a dmesg sequence. The log shows Xid 92 first. Xid 45 follows six seconds later. Xid 79 follows five seconds after that. Classify each code by tier. Name the cause and the symptoms. State your first two actions on the node.

```text
Exercise 3: 40.0 GB GPU, 28.4 GB allocated, 30.2 GB reserved, new batch needs 8.0 GB.
Exercise 6: A100 with 1410 MHz rated maximum SM clock.
Exercise 7: dmesg, oldest first: Xid 92, Xid 45 six seconds later, Xid 79 five seconds after that.
```

### Checkpoint questions for 6.1 (20)

<details>
<summary>1. Why is checking `top` or `htop` insufficient for diagnosing performance on an AI server?</summary>

To the host kernel, a GPU is an opaque PCIe device. Linux does not schedule GPU warps, track HBM allocations or read die temperatures. A host with the CPU at 5 percent can have GPUs that are throttling, hitting ECC faults or spinning at a barrier.
</details>

<details>
<summary>2. Define the three pillars of GPU observability and name a tool for each.</summary>

Metrics are numbers over time, such as utilization, clocks and power in DCGM and Prometheus. Logs are discrete events, such as ECC faults and Xid codes in `dmesg`. Traces are fine-grained timelines of kernels and copies in Nsight Systems and PyTorch Profiler.
</details>

<details>
<summary>3. What does `GPU-Util` in `nvidia-smi` actually measure?</summary>

It measures the share of the sample window in which at least one kernel was executing on the GPU. It says nothing about how many SMs were busy or whether the kernel did useful work.
</details>

<details>
<summary>4. Why can a GPU at 100 percent utilization do no useful math?</summary>

A single-block kernel spinning in a wait loop on one SM counts as a running kernel, so the GPU reports 100 percent while the other SMs and the Tensor Cores sit idle.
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
<summary>7. Does the PyTorch caching allocator reserve most of the GPU at startup? Why is an alert on `memory.used` above 85 percent a poor practice?</summary>

No. PyTorch grows its pool on demand, and the pool stays at the job's peak because freed blocks are kept. The 75 percent upfront preallocation is the JAX default. A high reserved figure is normal for a healthy long-running job, so alerting on it produces false alarms. Alert on real headroom or on out-of-memory events.
</details>

<details>
<summary>8. What is the clock speed lie, and how do you detect it?</summary>

Utilization stays at 100 percent while step times rise because thermal or power limits lowered SM clocks. Plot `clocks.current.sm` beside utilization, and read the throttle reason mask.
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
<summary>12. What does mask `0x0000000000000080` mean?</summary>

It is `HW_POWER_BRAKE_SLOWDOWN`. An external power brake signal from a PSU fault or a facility signal is active, and clocks are forced down.
</details>

<details>
<summary>13. What temperature range is normal under sustained load, and where does slowdown begin?</summary>

Roughly 60 to 75°C is normal under sustained load. The slowdown temperature differs by model, so read it from `nvidia-smi -q -d TEMPERATURE` on your device.
</details>

<details>
<summary>14. Why does one GPU run hotter than its neighbour at the same power draw?</summary>

Die temperature is about the coolant temperature plus power times thermal resistance. Blocked airflow or a poorly seated heatsink raises the resistance in degrees Celsius per watt, so the same power gives a higher temperature. If the whole rack runs warm, the inlet temperature is the suspect instead.
</details>

<details>
<summary>15. Why lock clocks with `nvidia-smi -lgc` during inference benchmarking?</summary>

Frequency scaling moves clocks between compute-bound prefill and memory-bound decode, which adds jitter to P99 latency. A locked clock makes results reproducible.
</details>

<details>
<summary>16. What is the difference between `nvidia-smi dmon` and `nvidia-smi pmon`?</summary>

`dmon` streams device-wide counters such as power, utilization, clocks and temperature. `pmon` streams per-process counters by PID.
</details>

<details>
<summary>17. What must you do when the uncorrected volatile ECC count is above zero?</summary>

It means multi-bit memory corruption occurred in HBM. Cordon the node, drain the jobs and run hardware diagnostics for an RMA.
</details>

<details>
<summary>18. How does `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` reduce out-of-memory errors?</summary>

It lets the allocator grow segments by mapping more virtual memory into them, so a request does not fail just because free physical memory is split into scattered pieces.
</details>

<details>
<summary>19. A job is slow and shows 100 percent utilization. In what order do you check the cause?</summary>

Read the throttle reasons first. If none is active, check Tensor activity. Above 50 percent points to network or dataloader stalls, and below 10 percent points to software overhead.
</details>

<details>
<summary>20. Every rank of a hung training job reads near 100 percent utilization. Why, and what do you do?</summary>

The NCCL kernels are resident and spin while they wait for a peer that never arrived, so utilization stays high with no progress. Check job progress and Tensor activity, then use the Flight Recorder dumps to find the rank that never entered the collective.
</details>

### Sources for 6.1

| Source | Used for |
|---|---|
| NVIDIA NVML API reference and `nvml.h` | Throttle reason bit values, and the definition of utilization as the share of time a kernel was executing |
| NVIDIA driver documentation on persistence mode and `nvidia-persistenced` | Persistence behaviour. The driver deinitializes the GPU when no client holds it, and the daemon is preferred over legacy `-pm` |
| NVIDIA DCGM documentation, profiling fields | `SM_ACTIVE`, `SM_OCCUPANCY`, `PIPE_TENSOR_ACTIVE`, `DRAM_ACTIVE` |
| PyTorch documentation, CUDA semantics and memory management | The caching allocator grows on demand and keeps freed blocks, and `expandable_segments` |
| JAX documentation, GPU memory allocation | The 75 percent default preallocation |
| NVIDIA Xid catalog | Xid meanings for the table in section 5.1 |
| AI Systems Performance Engineering, chapter 3 | Clock locking and persistence mode in GPU node tuning |
| Systems Performance, second edition, chapters 2 and 4 | The USE method, and the split into metrics, logs and traces |
| Field notes in the nvidia-devops material | The example numbers in sections 2, 3 and 5. Their terminal outputs are illustrative, not live captures. |

The commands in section 4 were not run on a GPU node for this chapter. The throttle bit values follow `nvml.h`. The exact H100 base clock and per-model slowdown temperatures are not stated here, because they vary by model. Read them from your own device.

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

### Why this matters for AI infrastructure

When a containerized AI job fails to start, the Python error message rarely names the layer that is actually broken. A developer might see a missing-device error inside a pod, on a node where the host `nvidia-smi` reports eight healthy GPUs. Another pod may import PyTorch cleanly and report that CUDA is available. Then it crashes on its very first tensor allocation, because no kernel image matches the GPU architecture. A kernel image is the compiled code for one kernel. A third team upgrades its cluster from T4 GPUs to L40S GPUs. Every pod stalls at startup while the host runs out of CPU memory.

These failures happen because a GPU container is not a virtual machine with its own operating system kernel. A virtual machine carries its own kernel, so its GPU stack is complete inside the guest. A container shares the host kernel and borrows the host driver. Saying that a container includes CUDA describes only the user-space half of the setup. The full path is a seven-layer contract. It starts in Python frameworks and domain libraries, passes through the CUDA Runtime API, and crosses the CDI boundary into the host user-mode driver. From there it reaches the Linux character device nodes and the kernel modules. Ring 0 is the most privileged level of the processor, where the kernel runs.

| Production symptom | Underlying software stack failure | Quantified operational impact |
|---|---|---|
| `RuntimeError: No CUDA GPUs are available` or `CUDA_ERROR_NO_DEVICE` | Container lacks `/dev/nvidia*` character nodes, lacks `libcuda.so.1`, or has `NVIDIA_VISIBLE_DEVICES=none` or `CUDA_VISIBLE_DEVICES=""`. | 8 healthy host GPUs appear as 0 devices inside the pod. |
| `RuntimeError: CUDA error: no kernel image is available for execution on the device` | The binary has native SASS for older GPUs (`sm_80`, `sm_86`) and no PTX fallback, so it fails on Hopper H100 (`sm_90`). | The pod passes `import torch` and `torch.cuda.is_available()`, then crashes on the first kernel launch. |
| Multi-pod startup hang and host OOM after upgrading T4 (`sm_75`) to L40S (`sm_89`) | The driver rejects `sm_75` SASS and compiles embedded `compute_75` PTX through JIT across 10 concurrent pods. | 15 minutes of startup stall per pod, and 5 GB host RAM per pod. Across 10 pods that exhausts 50 GB. |
| First inference request spikes after every pod restart | A PTX-only build triggers JIT compilation on request 1, because `~/.nv/ComputeCache` is ephemeral or `CUDA_CACHE_DISABLE=1` is set. | Request 1 takes 2,340.6 ms vs 12.8 ms steady state, about 190 times slower. |

Read the table as a map from a symptom back to a layer. The left column is what the engineer sees. The middle column is the layer that actually broke. The right column is the cost of leaving it broken. The first two rows fail loudly. The last two fail slowly, or only on the first request. Those quieter failures waste the most time, because nothing looks obviously wrong.

This part maps every layer of the NVIDIA software stack from Python down to the Linux kernel modules. It traces how `nvcc` compiles device code into virtual PTX and native SASS fatbinaries. It explains the rules of driver backward compatibility, minor version compatibility, and forward compatibility. It shows how the NVIDIA Container Toolkit and CDI inject host GPUs into containers. It ends with a validation ladder of seven steps that isolates a stack failure in minutes.

:::tip In one minute
- Where does each piece live? Seven layers sit between Python and the GPU silicon. The container image supplies frameworks, CUDA libraries, and the Runtime API `libcudart.so`. The host supplies the user-mode driver `libcuda.so.1`, `/dev/nvidia*` device nodes, and kernel modules.
- Why does `import torch` succeed on a broken GPU? CUDA initialization is lazy. Importing PyTorch or checking the device count does not create a GPU context or verify kernel binaries. Those checks wait until the first tensor allocation or kernel launch.
- Why does a binary sometimes run slowly on a new GPU? Fatbinaries combine architecture-specific SASS machine code with virtual PTX assembly. Native SASS loads immediately without compilation overhead. Virtual PTX provides forward compatibility through driver JIT compilation, at the cost of cold-start latency and host RAM.
- Which versions have to match? Three version rules govern the boundary. The host user-mode driver and kernel-mode driver must match to the exact version string. Newer host drivers run older CUDA runtimes through backward compatibility. The `/usr/local/cuda/compat` directory lets newer CUDA toolkits run on older enterprise host drivers.
:::

### Prerequisites and outcomes

Before this part, you should know the GPU architecture topics from Part 6.1. You should also know how a container gets its own view of files and processes. That view is set by namespaces and cgroups. A namespace gives a process its own view of a system resource. A cgroup limits how much of a resource a group of processes can use. The container runtime sets both. Because of that view, the rest of this part has to deal with device injection.

This part follows the stack from Python to the kernel. It starts with the Runtime API and the Driver API, and shows how each one reaches the hardware. It explains how the CUDA compiler splits host and device code, how native SASS and virtual PTX differ, and how to choose a fatbinary build for a mixed GPU fleet. It covers the rules that decide whether a container and a host driver can work together. Finally, it shows how the NVIDIA Container Toolkit and CDI with `containerd` hand the GPU to a container. It ends with a validation program that tests the whole chain.

### 1. The seven-layer NVIDIA software stack: from Python to `nvidia.ko`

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
| 1. AI frameworks | PyTorch (TorchDynamo, AOT Autograd, TorchInductor), JAX, TensorFlow. Source: AI Systems Performance Engineering, chapter 3. | Container image |
| 2. CUDA libraries | C++: cuBLAS, cuDNN, NCCL, CUTLASS, cuFFT, cuSPARSE, cuRAND. Python: OpenAI Triton, NVIDIA Warp, CUDA Python, CuTe DSL, cuTile, cuPyNumeric, CuPy. | Container image |
| 3. CUDA Runtime API | `libcudart.so` (`cudaGetDeviceCount`, `cudaMalloc`, `cudaMemcpy`, `kernel<<<grid,block>>>`, streams), under `/usr/local/cuda-X.Y/lib64/`. The context is created lazily on the first device operation. | Container image |
| 4. CUDA Driver API | `libcuda.so.1` (`cuInit`, `cuCtxCreate`, `cuModuleLoadData`, `cuLaunchKernel`). Host path `/usr/lib/x86_64-linux-gnu/libcuda.so.1`, bind-mounted into the container, or `/usr/local/cuda/compat`. | Host driver |
| 5. Device nodes | `/dev/nvidia0` to `/dev/nvidiaN` (major 195, minor 0 to N), `/dev/nvidiactl` (195, 255), `/dev/nvidia-modeset` (195, 254), and `/dev/nvidia-uvm` and `/dev/nvidia-uvm-tools` (major 234 or 238, minor 0 and 1). | Host kernel |
| 6. Kernel-mode driver | `nvidia.ko` (core: PCIe, MMU, interrupts, Xid), `nvidia-uvm.ko` (unified memory paging), `nvidia-modeset.ko` and `nvidia_drm.ko` (display), `nvidia-peermem.ko` (GPUDirect RDMA). | Host kernel |
| 7. GPU silicon | PCI vendor ID `10de` (such as `10de:20b0`, class `0302` on A100). Command processor, copy engines, SMs, Tensor Cores, HBM. | Hardware |

The "Where it comes from" column is the most useful one in an incident. If the failing layer comes from the container image, you rebuild or repull the image. If it comes from the host, you fix the node. Most confusion in GPU troubleshooting comes from fixing the wrong side of that line.

#### 1.1 Layers 1 and 2: PyTorch, `torch.compile`, C++ domain libraries, and Python CUDA DSLs

Engineers rarely write raw CUDA C++ for standard neural network layers. Most of the time the code is Python, and the GPU work happens in libraries underneath it. When an operator upgrades a container base image, library changes in layers 1 and 2 can alter kernel selection and memory behavior. A new image can run the same Python script with different kernels and different memory use. Knowing how Python calls map to compiled libraries lets you tell a framework bug apart from a driver failure.

In eager mode, PyTorch runs each operation as the Python line reaches it. It dispatches matrix multiplications to cuBLAS, convolutions and attention primitives to cuDNN, and multi-GPU collectives to NCCL. When a model is wrapped in `torch.compile`, TorchDynamo captures the compute graph from the Python code. AOT Autograd traces the forward and backward passes ahead of time. TorchInductor then fuses elementwise operations. Fusing means merging several small operations into one kernel, so the data moves through memory fewer times. TorchInductor generates optimized OpenAI Triton kernels for the fused work. Beneath cuBLAS and custom C++ extensions sits CUTLASS. CUTLASS provides C++ templates for matrix multiplication and FlashAttention micro-tiling, alongside cuFFT, cuSPARSE, and cuRAND.

Writing custom GPU kernels once required C++ and `nvcc`. Modern CUDA stacks include Python domain-specific languages, which are small languages built for one kind of work. Launched in early 2025, cuTile provides a tile-based Python abstraction. It decomposes matrices into cache-friendly tiles without manual thread indexing. Its companion library cuPyNumeric acts as a distributed GPU drop-in replacement for NumPy arrays. Developers can also call Runtime and Driver APIs directly through CUDA Python and CuTe DSL. They can compile Python functions into GPU machine code using NVIDIA Warp and OpenAI Triton.

PyTorch hides most of the CUDA programming work. You write intuitive Python, and it calls highly optimized CUDA routines underneath. That combination gives you ease of development and high performance together. The lower layers still matter when something breaks, so know where they live.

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

#### 1.3 Layers 5 and 6: Linux character devices (`/dev/nvidia*`) and the four kernel modules

User-space processes cannot touch PCIe Base Address Registers, GPU page tables, or hardware interrupts directly. A base address register is a PCI register that points to a device's memory area. Those are hardware resources, and the kernel guards them. If the host kernel modules are not loaded, user-space libraries have no path to the hardware. The same failure happens if the character device nodes under `/dev/` are not mounted into the container. A character device is a file in `/dev` that stands for a stream of control requests to a driver. The device node is the file that user programs open.

To cross from user space into kernel space, the user-mode driver opens those device files and issues `ioctl()` calls to the kernel-mode driver. The core kernel module `nvidia.ko` handles device initialization, memory allocation, and command submission. Three companion kernel modules provide Unified Virtual Memory paging, display mode-setting, and zero-copy GPUDirect RDMA peer memory registration. Zero-copy means the network card and the GPU exchange data without the CPU copying it into a staging buffer first. RDMA is remote direct memory access, a way for one machine to read another machine's memory across the network.

Think of the four modules as four departments that share one building. The core department does almost everything, and the other three handle specialized jobs. A failure in one department does not always stop the others. That is why the table lists the exact symptom of each missing part.

| Kernel module (`.ko`) | Matching `/dev/` character devices (major, minor) | Core responsibility in an AI factory | Exact symptom when missing or broken |
|---|---|---|---|
| `nvidia.ko` | `/dev/nvidia0`, `/dev/nvidia1`, and so on (`195, 0` to `N`), and `/dev/nvidiactl` (`195, 255`) | Core driver. Handles PCIe initialization, GPU context state, VRAM allocation, command-ring submission, interrupt handling, and Xid error logging. | `nvidia-smi` fails immediately. `cudaGetDeviceCount()` returns an error if `/dev/nvidiactl` or `/dev/nvidia0` is missing or lacks read and write permission. |
| `nvidia-uvm.ko` (`nvidia_uvm`) | `/dev/nvidia-uvm` (`234, 0` or `238, 0`, dynamic major) and `/dev/nvidia-uvm-tools` (`234, 1`) | Unified Virtual Memory. Handles GPU page faults and moves pages on demand between CPU RAM and GPU HBM across one shared virtual address space. | Basic `cudaMalloc` programs may still run. `cudaMallocManaged` and modern deep learning frameworks fail during initialization. |
| `nvidia-modeset.ko` (`nvidia_modeset`) | `/dev/nvidia-modeset` (`195, 254`) | Display mode-setting engine, often loaded alongside `nvidia_drm.ko`. | Irrelevant for headless compute math. It holds a reference on `nvidia.ko` that blocks `rmmod nvidia` until `nvidia_modeset` is unloaded first. |
| `nvidia-peermem.ko` (`nvidia_peermem`) | Kernel peer-memory client. No separate `/dev` node. | Registers GPU HBM pages with the InfiniBand or RoCE RDMA subsystem, so NICs can move data directly to and from GPU memory. | NVLink inside one node still works. Multi-node training over InfiniBand or RoCE silently falls back to staging packets through host CPU RAM. |

The most important row is the first one. If `nvidia.ko` or its device nodes are missing, nothing else works, and `nvidia-smi` fails right away. The UVM row is the one that surprises people. A simple test program can pass while a deep learning framework fails, because the framework uses unified memory and the simple test does not. The peermem row is the quietest failure of the four. Training still works, but it slows down, and no error message says why. Each row describes a different kind of failure, so match the symptom to the row before you touch the node.

#### 1.4 Python-facing CUDA libraries: cuTile and cuPyNumeric

Most CUDA toolkit libraries are C++. A newer group of NVIDIA libraries offers Python entry points. Their names start with "Cu," and they are built on the C++ toolkit underneath. cuTile and cuPyNumeric both launched in early 2025. They aim at Python developers who want to program NVIDIA GPUs without writing C++ by hand.

cuTile breaks a large matrix into smaller submatrices called tiles. Its tile-based abstraction makes block-wise computation easier to write. You describe the work one tile at a time, and the library handles much of the scheduling. It also helps you manage memory access patterns. Working in tiles can improve cache use, and you do not have to manage the low-level details by hand.

cuPyNumeric is a drop-in replacement for the NumPy library, so you can switch with `import cupynumeric as np`. It offers nearly the same functions, methods and behaviors. Under the hood, it runs the work in parallel on the GPU, and it can spread that work across several GPUs. That can bring large speedups for big numerical jobs, while your code stays familiar.

#### 1.5 Why every layer matters for GPU time

Each layer in this stack is a place where time can leak away. Good tuning keeps the GPU doing useful training or inference work. The GPU should not sit idle while it waits on the CPU, on memory or disk I/O, or on other GPUs to synchronize. Every layer that stalls the GPU shows up as lower utilization and slower steps, even though the GPU itself is healthy.

System-level tuning is often overlooked in favor of model changes. Yet it can yield large gains, sometimes double-digit percentages from small OS-level tweaks. At the scale of a big AI project, that can save a lot of compute money. Check each layer before you assume the model is the problem.

### 2. Compilation, fatbinaries (PTX vs SASS and CUBIN), and version compatibility

Compilation decides which binary a GPU actually runs. A container image built for one GPU generation can crash immediately, or stall for 15 minutes, when it is scheduled onto a newer GPU generation. That happens because native GPU machine instructions are not compatible across hardware generations the way x86_64 CPU instructions are. An Intel or AMD server runs the same instructions across a decade of CPUs. A GPU's native instruction set changes from one generation to the next, so the binary has to name the generations it was built for.

#### 2.1 How `nvcc` compiles CUDA code: host code, PTX (`compute_XX`), and SASS and CUBIN (`sm_XX`)

A CUDA source file mixes CPU functions and GPU kernels. The `nvcc` compiler driver splits the file into two compilation paths. Host C++ code goes to the host compiler, which produces ordinary CPU code. Device code is compiled first into virtual PTX assembly. PTX stands for Parallel Thread Execution. It is a stable intermediate language that is not tied to one chip. Next, the `ptxas` assembler compiles that PTX into architecture-specific native SASS machine code, packaged inside a CUBIN. SASS is the chip's real instruction set, and a CUBIN is a container file that holds it. Both the native CUBINs and optional virtual PTX are embedded inside the executable or shared library as a fatbinary.

```mermaid
flowchart TB
  Src["kernel.cu<br/>nvcc -gencode ..."] --> Split{"nvcc splits the code"}
  Split -->|"host C++"| HostCC["Host compiler<br/>CPU object code"]
  Split -->|"device code"| PTXGen["NVVM / PTX compiler<br/>makes virtual PTX"]
  PTXGen -->|"keep PTX<br/>code=compute_90"| Fatbin["Fatbinary inside the<br/>executable or .so"]
  PTXGen -->|"ptxas<br/>code=sm_80, sm_89, sm_90"| CUBIN["CUBIN: native SASS"]
  CUBIN --> Fatbin
  HostCC --> Fatbin
  Fatbin --> Load{"Module load on the<br/>target GPU"}
  Load -->|"1. exact SASS found"| Fast["Fast path<br/>no JIT delay"]
  Load -->|"2. no SASS, compatible PTX"| JIT["PTX JIT fallback<br/>compile on first load,<br/>cache in ~/.nv/ComputeCache"]
  Load -->|"3. no SASS, no compatible PTX"| Crash["cudaErrorNoKernelImageForDevice"]
```

Read the diagram as a path with three exits when the binary is loaded. The fast path uses the native SASS and runs at once. The second path compiles the PTX on the spot, which is the slow path. The third path has neither kind of code, and the load fails with an error. Every incident in section 2.2 is one of these three exits.

When the driver loads a fatbinary on a target GPU, it checks for an exact native SASS match first. If no matching SASS is present, it falls back to JIT-compiling embedded PTX. JIT means just-in-time, so the compilation happens while the program runs, on the machine that has the GPU. If neither compatible SASS nor compatible PTX is present, module loading fails with `cudaErrorNoKernelImageForDevice`.

The table below lists the architectures a mixed fleet is likely to contain. The first column gives the GPU. The second gives its compute capability target. Compute capability is the version number of the GPU's instruction set, written as `sm_` for native code and `compute_` for virtual code. The third column tells you what the driver does with a binary built for that target.

| GPU architecture and model | Compute capability target (`sm_XX` and `compute_XX`) | Fatbinary execution behavior |
|---|---|---|
| Volta V100 | `sm_70` and `compute_70` | Native SASS runs only on `sm_70`. PTX `compute_70` can be JIT-compiled onto newer GPUs. |
| Turing T4 | `sm_75` and `compute_75` | Native SASS runs on T4. Upgrading nodes to L40S without `sm_89` SASS triggers PTX JIT from `compute_75`. |
| Ampere A100 | `sm_80` and `compute_80` | Native SASS for data-center Ampere. Cannot run natively on `sm_86`, `sm_89` or `sm_90` without PTX or matching SASS. |
| Ampere A10 and A40 | `sm_86` and `compute_86` | Native SASS for GA102 Ampere GPUs. |
| Ada Lovelace L4 and L40S | `sm_89` and `compute_89` | Native SASS for Ada inference GPUs. |
| Hopper H100 and H200 | `sm_90` and `compute_90` | Native SASS for Hopper. The fast path takes 12.8 ms on request 1. JIT-compiling PTX takes 2,340.6 ms. |
| Blackwell B200 | `sm_100` and `compute_100` | Native SASS for Blackwell data-center GPUs. |

The most important rule in the table is that a card runs native SASS only for its own target. An A100 binary has `sm_80` code, and it cannot run that code on an H100 at all. The PTX column is the escape hatch. If a binary carries PTX, the driver can compile it for the new card. The first launch then pays for that compilation. The rows with no PTX mention are the ones that fail outright when the target is missing.

To get instant startup across every GPU family in your fleet, plus forward compatibility for future hardware, compile production binaries with explicit `-gencode` flags. A `-gencode` flag names one target and one kind of code. Include native SASS targets for each active GPU architecture in your cluster. Add a PTX fallback for the highest target. The highest target is the newest card you expect to run on. The PTX there lets the driver adapt the binary to any later card.

```bash
# Build native SASS for A100 (sm_80), L4/L40S (sm_89), and H100/H200 (sm_90), plus PTX (compute_90) for future GPUs
nvcc -O3 \
     -gencode arch=compute_80,code=sm_80 \
     -gencode arch=compute_89,code=sm_89 \
     -gencode arch=compute_90,code=sm_90 \
     -gencode arch=compute_90,code=compute_90 \
     -o inference_engine inference_engine.cu
```

Each `-gencode` line adds one entry to the fatbinary. The first three lines add native code for three generations. The last line adds the PTX that can be compiled for later hardware. The `-O3` flag asks the compiler for its highest optimization level. Running the command once produces one executable that works on all three generations at full speed.

When you build PyTorch C++ or CUDA extensions inside a Dockerfile, set `TORCH_CUDA_ARCH_LIST`. This variable tells the build which targets to include, so every target and a PTX fallback go into the wheel. A wheel is the packaged form of a Python library.

```bash
export TORCH_CUDA_ARCH_LIST="8.0;8.9;9.0+PTX"
```

The variable uses the short form of each target, which drops the `sm_` prefix. The entry with the plus sign and PTX adds the fallback code to the wheel. Set it in the Dockerfile, not in your shell, so that every image built from it carries the same targets.

#### 2.2 Two real-world PTX and SASS production incidents

Missing native SASS in a container image causes two distinct production failure patterns. Which one you get depends on whether PTX was included. Without PTX, the pod crashes on its first GPU operation. With PTX, the driver JIT compiler compiles every kernel at runtime. It caches the output in `~/.nv/ComputeCache`, unless caching is disabled. The cache is what makes the second run fast, and it is also what the first run pays for.

The chapter model in `code/part10/nvidia_software_stack.py` reproduces both incidents from the nvidia-devops notes on compilation. In the first incident, an H100 inference pod running a PTX-only build suffers a cold-start spike on its first live request. It also loses its compute cache on every restart if the container root filesystem is ephemeral. An ephemeral filesystem is wiped whenever the pod is replaced. In the second incident, scaling ten pods on an L40S node with an older T4 image triggers ten concurrent PTX JIT compiler processes. Those processes exhaust host CPU RAM and crash the node.

The table below gives each incident a row, with the binary contents, the measured numbers and the fix that removes the problem for good. The numbers are copied from the source material. They are not a live capture.

| Incident scenario | Fatbinary contents vs target GPU | Measured latency and memory metrics | Permanent engineering fix |
|---|---|---|---|
| 1. Single-request cold-start spike on H100 | PTX-only build (`compute_90`, no `sm_90` SASS) on H100 (`sm_90`). | Request 1 takes 2,340.6 ms. Requests 2 to 5 take 12.8 ms, 11.4 ms, 11.9 ms and 12.1 ms. 2,340.6 divided by 12.8 is about 182.86, so request 1 is roughly 190 times slower. | Compile native `sm_90` SASS. Mount a persistent volume for `~/.nv/ComputeCache`, with `CUDA_CACHE_DISABLE` unset. Run a warmup probe. |
| 2. T4 to L40S 10-pod JIT host-RAM OOM storm | Native SASS for T4 (`sm_75`) plus `compute_75` PTX, deployed on L40S (`sm_89`). | Each pod invokes `libnvidia-ptxjitcompiler.so.1` for 15 minutes and uses 5 GB of host CPU RAM. Ten pods use 10 times 5 GB, which is 50 GB of host RAM, and they OOM-crash the node. | Add `8.9` (`sm_89`) to `TORCH_CUDA_ARCH_LIST`, so the image ships native Ada SASS. |
| 3. Missing kernel image crash on H100 | Native SASS for `sm_80` and `sm_86` only, with no PTX fallback, deployed on H100 (`sm_90`). | `import torch` and `torch.cuda.is_available()` pass. The first kernel then fails with `CUDA error: no kernel image is available for execution on the device`. | Rebuild with `-gencode arch=compute_90,code=sm_90` and `-gencode arch=compute_90,code=compute_90`. |

Incident 1 teaches the cost of the cache. The first request is many times slower than the ones after it, and the only difference is that the compilation has not happened yet. The fix has two halves. Ship the native code, and keep the cache on storage that survives a restart. Incident 2 teaches the cost of a missing target. Ten pods each doing the same compilation at once is a memory problem, not only a time problem. Incident 3 is the simplest failure, because the binary has no way to run on the new card at all.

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

#### 3.1 Four generations of container GPU injection: from nvidia-docker to CDI

Standard Linux containers use cgroups and namespaces to isolate CPU, memory, mount tables, and process IDs. A default container has no `/dev/nvidia*` character devices and no host user-mode driver. As a result, every GPU program inside an unconfigured container fails with a missing-device error. The failure lasts until a runtime hook or a CDI specification injects the host driver files.

NVIDIA's container plumbing evolved across four generations. It moved from a brittle Docker CLI wrapper into the declarative Container Device Interface standard. Modern container runtimes support that standard natively. Instead of relying on custom runtime wrappers, `nvidia-ctk` scans the host GPUs. It writes a declarative YAML specification to `/var/run/cdi/nvidia.yaml`. Declarative means the file describes the end state: which devices and mounts should exist. The runtime makes that state true. The specification tells `containerd` or `CRI-O` which character devices and read-only host libraries to bind-mount into the container. `containerd` and `CRI-O` are the two container runtimes that Kubernetes commonly uses.

The table below traces the four generations. Read it as a history that still matters. Older clusters often run the middle generations, and newer clusters run the last one.

| Generation | Component and mechanism | Operational status |
|---|---|---|
| 1. `nvidia-docker` v1 | Standalone CLI wrapper around Docker. It manually discovered and passed `--device` and `--volume` flags. | Legacy. Obsolete, and incompatible with the Kubernetes container runtime interface. |
| 2. `nvidia-docker2` | Custom `nvidia-container-runtime` wrapper around `runc`. | Legacy transitional runtime wrapper. |
| 3. `nvidia-container-toolkit` OCI pre-start hook | Registers an OCI pre-start hook. The hook calls `libnvidia-container` (`nvidia-container-cli`) to read `NVIDIA_VISIBLE_DEVICES` and bind-mount `/dev/nvidia*`, `nvidia-smi` and `libcuda.so.1`. OCI is the Open Container Initiative standard. | Widely deployed through the `nvidia-container-runtime` handler in `/etc/containerd/config.toml`. |
| 4. CDI (version 0.5.0 and later, `/var/run/cdi/nvidia.yaml`) | `nvidia-ctk cdi generate` writes declarative specs, such as `nvidia.com/gpu=0` and `nvidia.com/gpu=all`. They include device majors (195, and 234 or 238) and read-only library mounts. | Modern CNCF standard. CNCF is the Cloud Native Computing Foundation. Supported natively by `containerd` 1.7 and later with `enable_cdi = true`, and by `CRI-O`. |

The first generation was a command-line wrapper. The later ones moved the work into the runtime. The CDI file is the easiest to audit, because you can read it before any container starts. That is why regenerating the CDI file is the first thing to try when containers cannot see a GPU that the host can see.

#### 3.2 Why nvidia-smi inside a container shows an empty process list (the PID namespace trap)

A frequent surprise in Kubernetes GPU clusters happens when an engineer opens a shell inside a busy training pod and runs `nvidia-smi`. Even when the pod is actively using 40 GB of GPU memory, the process table at the bottom of `nvidia-smi` prints `No running processes found`. The engineer concludes that nothing is running. Then they start looking for a driver bug that does not exist.

This happens because the host kernel driver records GPU context ownership using host PID namespace identifiers. A PID namespace gives each container its own numbering of processes. The same process can have one number on the host and a different number inside the container. Inside the container's PID namespace, the Python process has a small container-local PID. The host PID directory does not exist inside the container's `/proc` mount. When `nvidia-smi` inside the container tries to resolve the host PID, the lookup fails and the row is omitted. The memory is still in use, and the table is only unable to name the owner. Operators should run `nvidia-smi` on the host, or rely on the per-pod metrics that dcgm-exporter collects. Do not enable host PID sharing on untrusted pods. Host PID sharing lets a container see every process on the node. That is a security trade that should be made on purpose.

The table below shows the same card from two viewpoints. The memory figure is identical in both rows. Only the process column changes, and that difference is the whole trap.

| Execution context | VRAM usage reported by `nvidia-smi` | Process table entry | Why this happens |
|---|---|---|---|
| Bare-metal host OS | `40000MiB` of `40960 MiB` on GPU 0 | Lists `PID 2051234` (`python3`). | `/proc/2051234` exists in the host root PID namespace. |
| Inside a container (`kubectl exec` or `crictl exec`) | `40000MiB` of `40960 MiB` on GPU 0 | Prints `No running processes found`, or PIDs that cannot be resolved. | The process is PID 1, or PID 42, inside the container namespace. `/proc/2051234` does not exist inside the container. |

When you see an empty process table inside a pod, check the memory line first. If the memory is in use, the process is running. The missing name is only a visibility gap. Move your process-level checks to the host, or to the per-pod metrics that the exporter collects.

#### 3.3 How BCM installs and owns the container stack

Base Command Manager, or BCM, is the cluster manager that NVIDIA documents in its BCM 11 manuals. On a BCM cluster, operators who install container toolkit packages by hand on a compute node often find their fixes wiped out. The fix disappears on the next reboot or the next operator reconciliation. Reconciliation is the periodic process in which the cluster manager or an operator pushes its intended state back onto each node. The BCM containerization manual defines whether the BCM node image or the NVIDIA GPU Operator owns each component. The GPU Operator is NVIDIA's Kubernetes controller that installs and manages the GPU software stack.

For Docker clusters, BCM provides its own container toolkit package. The package is installed into the compute node software image, and it is activated by rebooting the nodes. For Kubernetes clusters, the setup wizard decides whether the BCM package or the GPU Operator manages the container toolkit and driver. The wizard is the guided setup that asks which components to install. Before you edit a node by hand, identify which owner controls the stack. Otherwise your change is overwritten at the next image update or operator reconcile. A change made in the wrong place does not fail loudly. It simply disappears, and the GPUs go back to the state they were in before your fix.

The table below sets out each wizard choice and the owner it produces. Find the choice your cluster was built with, then read across to see who owns the toolkit and the driver.

| Wizard choice or component | Who provides the container toolkit | Who provides the driver, and how configuration is wired |
|---|---|---|
| Docker setup | BCM package `cm-nvidia-container-toolkit`, installed into the node image with the package manager's install-root option, followed by a node reboot. | Host driver. Validated with `module load docker` and a `docker run --runtime=nvidia` test that runs `nvidia-smi`. |
| Kubernetes without GPU Operator | BCM package `cm-nvidia-container-toolkit`, if enabled on the NVIDIA Container Toolkit wizard screen. The default is not installed. | Host driver, provisioned by the administrator or the BCM image. |
| Kubernetes with GPU Operator selected | GPU Operator, with `toolkit.enabled` on by default, through CDI. The wizard skips the two NVIDIA package screens unless an advanced flag is passed. It installs `cuda-dcgm`. | Host driver by default. `driver.enabled` is off by default, and `nfd.enabled` is on by default. NFD is Node Feature Discovery, which labels nodes with their hardware. On DGX OS images, the driver is always host-provisioned. |
| GPU Operator with `toolkit.enabled` off, or CDI disabled, or an older operator | BCM system package `cm-nvidia-container-toolkit`. | Uses `containerd` runtime-class drop-ins. These are small files in `/cm/local/apps/containerd/var/etc/conf.d/`, which extend the main containerd configuration. |
| Custom Helm values, a live cluster, or an air-gapped install | The operator manages the toolkit, device plugin, NFD, GFD, DCGM exporter and validator daemonsets. GFD is GPU Feature Discovery. Time-slicing or MIG strategy can be passed through custom Helm values, which skips the wizard checklist. | Helm install on a running cluster avoids wizard image updates and reboots on a 500-node fleet. Air-gapped installs stage images and charts in the local registry. |

The rows show a pattern. When the GPU Operator owns the toolkit, the BCM package is skipped. A manual install on the node then competes with the operator. When the operator's toolkit is switched off, the BCM package takes over. The runtime uses drop-in files to add the NVIDIA runtime. A drop-in is a small configuration file that extends a main file without editing it. The Helm row covers a cluster that is already running. Changes there go through the operator, not through the node image.

#### 3.4 BCM packages for the driver and CUDA toolkit

When a bare-metal or Slurm job fails on a BCM cluster, the administrator must know where the driver and CUDA toolkit live. They can live in the node's local software image, or on the head node's shared filesystem. Slurm is the batch scheduler that many HPC clusters use to queue jobs. HPC means high-performance computing. Installing or updating a driver package directly on a live compute node, without updating its software image, leaves the node out of sync after its next reboot. The node then comes back with the old driver, and a job that worked yesterday fails today.

As documented in chapter 9 of the BCM 11 installation manual, BCM splits GPU software into local node-image packages and shared head-node packages. The newer open-source driver packages replace the older `cuda-driver` packages. They compile the kernel module during package installation rather than at boot. The module is then ready before the node starts serving jobs. Because the kernel module is compiled when the image is updated, the rule that the kernel module and user-mode driver must match (section 2.3) applies to the whole software image at once. Changes to the software image are pushed to running nodes with `imageupdate` in `cmsh`. The `cmsh` tool is the BCM command-line shell.

The table below groups the packages by where they live. A node-image package is copied into every compute node. A shared package lives on the head node and is reached over the network, so users can switch versions without reinstalling anything.

| BCM package category | Package names and versions | Install location and operational rules |
|---|---|---|
| Local node-image packages, on compute nodes with GPUs | `nvidia-driver` (a metapackage with a version tag such as `-590`), `cuda-dcgm` (includes `dcgmi`), `cuda-dcgm-nvvs`, `nvidia-fabricmanager`, and `nvidia-fabricmanager-dev` (for NVSwitch hardware such as DGX). | Installed by default in BCM software images. Push image changes to running nodes in `cmsh` with `imageupdate`. |
| Shared toolkit packages, on the head node shared filesystem | `cuda12.6-toolkit`, `cuda13.0-toolkit` and similar. Ubuntu 24.04 lists CUDA 12.5, 12.6, 12.8, 12.9, 13.0 and 13.1. Rocky Linux 9.6 lists CUDA 11.7 to 13.1. | Users switch versions with environment modules, such as `module add shared cuda13.0`. |
| CPU-only login node cross-compilation | `nvidia-driver` installed on the CPU-only login node, if jobs cannot compile on GPU nodes through the workload manager. | Disable `nvidia-persistenced.service`, `nvidia-fabricmanager.service` and `nvidia-dcgm.service` on the CPU-only node. |

The middle row is what lets users choose a CUDA version without touching the node. The last row is a useful exception. A login node has no GPU, so it must not start the services that expect one. Otherwise those services fail at every boot. Keep this rule in mind when you add a login node to a GPU cluster. Fabric Manager, the NVIDIA service that sets up NVSwitch links between GPUs on some multi-GPU boards, is a topic of its own and is not covered in depth here.

#### 3.5 No hypervisor in the path: why containers keep GPU speed

People often assume a container adds a layer of virtualization, because it looks like a small machine. It does not. A container shares the host kernel and the host driver directly. Its processes are ordinary host processes with a separate view of the system. When a kernel launches on the GPU, it behaves as if it were launched from the host. No hypervisor sits between the program and the device. The driver has no idea that a container is involved. A hypervisor is the software that runs virtual machines.

With Docker and the NVIDIA Container Toolkit, the result is close to bare-metal performance. The exceptions are setups that add a virtualization layer, such as VMware, or virtual GPUs built on SR-IOV. SR-IOV is a PCIe feature that lets one card present several virtual functions to virtual machines. Those cases need their own tuning, because the hypervisor sits in the path. The toolkit also works with containerd and Podman, not only Docker. That matters because many Kubernetes clusters use containerd.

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

#### 4.2 Generate a CDI specification (nvidia-ctk) and configure containerd

When host `nvidia-smi` works but containers cannot see GPU device nodes or the host user-mode driver, regenerate the CDI specification. The specification is a snapshot of the host at the moment it was written. If a driver upgrade or a device change happened after that, the file is stale, and containers read the stale list. Regenerating the file updates the snapshot. Then verify that `containerd` has CDI and the NVIDIA runtime handler enabled in its configuration file.

```bash
# Generate the Container Device Interface (CDI) spec for all host GPUs
sudo nvidia-ctk cdi generate --output=/var/run/cdi/nvidia.yaml

# Inspect the generated CDI device names (e.g., nvidia.com/gpu=0, nvidia.com/gpu=all)
nvidia-ctk cdi list
```

The generate command writes the file. The list command prints the device names that a pod can ask for. A name like `nvidia.com/gpu=0` requests one GPU, and `nvidia.com/gpu=all` requests every GPU on the node. If the list is empty, the generation found no GPUs, so the problem is on the host rather than in the pod. If the list shows the right names, the next question is whether the runtime reads the file. The configuration below controls that.

The containerd configuration for CDI and the NVIDIA runtime handler looks like this.

```toml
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
          runtime_type = "io.containerd.runc.v2"
          [plugins."io.containerd.grpc.v1.cri".containerd.runtimes.nvidia.options]
            BinaryName = "/usr/bin/nvidia-container-runtime"
```

Two settings matter most. The `enable_cdi = true` line tells containerd to read the CDI files. The `nvidia` runtime block defines the handler that a pod can name when it wants GPU access. The default runtime stays `runc`, so ordinary pods that do not ask for a GPU start normally. After you edit the file, restart containerd. Then start a test pod and check that the device names appear inside it.

#### 4.3 Inspect compiled binaries for embedded SASS (`sm_XX`) and PTX with cuobjdump

When a binary fails with a missing kernel image error on a new GPU, inspect its fatbinary payload with `cuobjdump` before you touch the cluster. The tool reads the binary and lists the code it contains. You can then see the answer to the question in section 2.1. Is there native code for this GPU, and is there PTX that could be compiled for it?

```bash
# 1. List embedded native SASS (CUBIN) ELF targets inside an executable or .so library
cuobjdump --list-elf ./inference_engine | grep -i sm_

# 2. List embedded virtual PTX targets (empty output means NO PTX fallback is present)
cuobjdump --list-ptx ./inference_engine

# 3. Diff dynamic library resolution across a container base-image update (12.4 -> 12.6)
ldd ./inference_engine | sort
```

The first command prints the native targets, one per line, such as `sm_80` or `sm_89`. If the GPU you run on is not in that list, and the PTX check comes back empty, you have found the gap. The second command prints the PTX targets. An empty result means the binary has no fallback. The third command lists which shared libraries the binary loads. Run it before and after a base-image update, and compare the two lists. A library that moved between versions is the usual reason a working binary stops working. The `sort` keeps the two outputs in the same order, so a plain diff shows the change.

#### 4.4 Compile and run the minimal end-to-end validation program

Because `import torch` is lazy, and `nvidia-smi` does not test the CUDA Runtime API, the nvidia-devops lab uses a minimal C++ validation binary. It forces device discovery, context creation, device memory allocation, kernel launch, synchronization, and a copy back to the host. It then checks the sentinel result `42`. A sentinel is a value you choose in advance, so any other result is a sign that something in the chain went wrong. This program is the cheapest end-to-end test of the whole chain. It is why the validation ladder ends with it.

```cpp
// cuda-validate.cu (from the nvidia-devops Volume 3 lab 1, step 8)
#include <cuda_runtime.h>
#include <iostream>

__global__ void write_value(int* output) {
    if (threadIdx.x == 0 && blockIdx.x == 0) {
        *output = 42;
    }
}

int main() {
    int device_count = 0;
    cudaError_t status = cudaGetDeviceCount(&device_count);
    if (status != cudaSuccess || device_count < 1) {
        std::cerr << "cudaGetDeviceCount failed or 0 devices: "
                  << cudaGetErrorString(status) << "\n";
        return 1;
    }
    int* device_value = nullptr;
    cudaMalloc(&device_value, sizeof(int));
    write_value<<<1, 1>>>(device_value);
    status = cudaDeviceSynchronize();
    if (status != cudaSuccess) {
        std::cerr << "Kernel execution failed: " << cudaGetErrorString(status) << "\n";
        cudaFree(device_value);
        return 2;
    }
    int host_value = 0;
    cudaMemcpy(&host_value, device_value, sizeof(int), cudaMemcpyDeviceToHost);
    cudaFree(device_value);
    std::cout << "CUDA devices: " << device_count << "\nKernel result: " << host_value << "\n";
    return host_value == 42 ? 0 : 3;
}
```

The program is short, and each step maps to one layer. The device count call tests layer 3 and the driver below it. The allocation and launch test layers 4 through 7 together. The copy back to the host closes the loop. The return codes tell you which step failed. Return code 1 means discovery failed. Return code 2 means the kernel failed. Return code 3 means the kernel ran but produced the wrong value. A wrong value is the most serious result, because it means the GPU answered, but the answer was not right.

Compile the validation binary for multiple architectures, and run it on the target node or container. The same flags as section 2.1 build one binary for every target you care about. The test then runs the same binary that production would use.

```bash
nvcc -O2 -gencode arch=compute_80,code=sm_80 \
         -gencode arch=compute_89,code=sm_89 \
         -gencode arch=compute_90,code=sm_90 \
         -gencode arch=compute_90,code=compute_90 \
         -o cuda-validate cuda-validate.cu
./cuda-validate
```

Run the program on each node type you operate. A pass on one node type says nothing about another, because the binary's native code and the GPU's architecture have to match. A successful run prints the device count and `Kernel result: 42`, and it exits with status 0. Check the exit status with `echo $?` if you run the program from a script.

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

### Hands-on lab: validate the seven-layer software stack, driver compatibility and fatbinary resolution

This lab runs on any Linux machine or a GPU virtual machine with Python 3.10 or later. It uses the Python standard library, so no GPU or extra package is needed. The live Linux and CUDA shell commands are in section 4, and this lab does not run them.

These steps were not run on a live cluster. The lab checks the stack logic itself, using fixed inputs for kernel modules, device majors, driver versions, fatbinary contents and BCM ownership rules. A failure in the lab means the logic changed. A failure on a real node means the stack changed. Keep the two apart when you read a result.

Run `code/part10/nvidia_software_stack_lab.py` to verify all 30 checks across kernel modules, device majors, driver compatibility, fatbinary resolution, and BCM ownership rules.

```bash
python3 code/part10/nvidia_software_stack_lab.py
```

The expected output ends with `30 passed, 0 failed`.

```text
=== Lab 6.2: The NVIDIA Software Stack (Driver, CUDA, Container Toolkit & Compatibility) ===
  [PASS] Kernel-Mode Driver defines nvidia.ko, nvidia-uvm.ko, nvidia-modeset.ko, and nvidia-peermem.ko
  [PASS] nvidia.ko exposes /dev/nvidia0 and /dev/nvidiactl (major 195), and nvidia-uvm.ko exposes /dev/nvidia-uvm
  [PASS] Compute capabilities map T4=sm_75, A100=sm_80, A10=sm_86, L4/L40S=sm_89, H100/H200=sm_90
  [PASS] Host driver 535.154.05 natively runs legacy CUDA 11.4 container via driver backward compatibility
  [PASS] Host driver 550.90.07 (>= 525) natively supports CUDA 12.4 container
  [PASS] Detects NVRM API mismatch (client 535.104.05 vs kernel module 525.105.17)
  [PASS] CUDA 12.2 container on legacy 450 host driver without forward-compat fails
  [PASS] /usr/local/cuda/compat (libcuda.so.535.104.05 on LD_LIBRARY_PATH) enables CUDA Forward Compatibility
  [PASS] Exact sm_90 SASS match loads on H100 via NATIVE_SASS_FAST_PATH with 0 JIT overhead (12.8 ms)
  [PASS] PTX-only load takes 2,340.6 ms on request 1 vs 12.8 ms steady state (182.86x ~ 190x slower)
  [PASS] 10 pods on L40S (sm_89) with only T4 SASS (sm_75) + PTX consume 10 * 5 GB == 50.0 GB host RAM in JIT storm
  [PASS] Binary with only sm_80/sm_86 SASS and no PTX fails on H100 (sm_90) with cudaErrorNoKernelImageForDevice
  [PASS] Complete 7-layer CUDA validation chain (kernel result == 42) passes
  [PASS] Missing PCI vendor 10de isolates fault to 1_PCI_ENUMERATION below the driver
  [PASS] Failed nvidia-smi with PCI present isolates fault to 2_KERNEL_DRIVER_KMD
  [PASS] Missing /dev/nvidia* in container with working host nvidia-smi isolates to 3_DEVICE_NODES_CDI
  [PASS] Missing /dev/nvidia-uvm isolates fault to 3B_UVM_DEVICE_NODE
  [PASS] NVIDIA_VISIBLE_DEVICES=none silently disables container GPU injection (4_ENV_VISIBILITY_FILTER)
  [PASS] CUDA_VISIBLE_DEVICES='' forces cudaGetDeviceCount() == 0 (4_ENV_VISIBILITY_FILTER)
  [PASS] Missing libcuda.so.1 in ldconfig -p isolates fault to 5_USER_MODE_DRIVER_LIBCUDA
  [PASS] Missing libcudart.so isolates fault to 6_CUDA_RUNTIME_LIBCUDART
  [PASS] Lazy init where import succeeds but first kernel fails isolates to 7_DEVICE_CODE_EXECUTION
  [PASS] Rejects unsupported CUDA major version
  [PASS] Rejects malformed host driver version string
  [PASS] Rejects invalid target_gpu_sm format
  [PASS] BCM 11 containerization 4.2: with the GPU Operator selected, the wizard skips both NVIDIA package screens and the operator owns the toolkit via CDI
  [PASS] BCM 11 containerization 4.2: --adv-configuration-bcm-nvidia-packages shows the screens even with the operator
  [PASS] BCM 11 containerization 6.7.1: toolkit.enabled off means the BCM package owns the toolkit and containerd runtime-class drop-ins are used
  [PASS] BCM 11 containerization 6.7.1: older operator or CDI disabled falls back to runtime-class drop-ins
  [PASS] BCM 11 containerization 6.7: driver.enabled gives an operator driver container, but on DGX OS the driver is always host-provisioned

Summary: 30 passed, 0 failed (total 30)
```

Each check in the output names a source note, the rule it tests, and the layer it isolates. The lines that say "isolates fault to" are the ones to read most closely. They show the same ladder you walk on a real node, with the layer name at the end. The "Rejects" lines confirm that the checker refuses malformed input. That matters, because a bad driver string should stop the audit, not pass it.

### Exercises for 6.2

Use the numbers given in each question. Write a short answer for each one, and show your work where a calculation is asked for.

1. Isolating the Driver API library from the Runtime API library. Inside a container on a host with driver 550.90.07, running `ldconfig -p` shows the CUDA Runtime library under `/usr/local/cuda-12.4/lib64/`. It returns no lines for `libcuda.so`. State which component owns the user-mode driver library. State which component owns the Runtime library. Name the layer of the stack that failed to inject the missing library.
2. Diagnosing a missing kernel image error. A container image built for A100 and A10 is deployed to an H100 node. Both `nvidia-smi` and the PyTorch availability check succeed. The first tensor allocation crashes because no kernel image is available for execution on the device. Write the two `cuobjdump` commands that prove why the binary failed. Write the exact `-gencode` flags that fix it.
3. Calculating the PTX JIT cold-start slowdown and host RAM exhaustion. Using the numbers in the incident table in section 2.2, calculate the exact first-request slowdown ratio. The ratio compares a PTX-only build's request 1 with its request 2. Calculate the total host CPU RAM consumed when ten pods built with T4 SASS and PTX land simultaneously on an L40S node.
4. Driver backward and forward compatibility matrix. Evaluate the three deployments listed in the compatibility table in section 2.3. They cover a legacy CUDA 11.4 container on a newer host driver, a CUDA 12.2 container on a legacy host driver without forward-compatibility packages, and a CUDA 12.2 container using `/usr/local/cuda/compat`. State which deployments succeed, and explain why.
5. Resolving an API mismatch and a stuck kernel module unload. During a driver upgrade, `nvidia-smi` stops working. The kernel log prints an NVRM API mismatch. When you attempt to unload the kernel module, Linux reports that the module is in use. Write the commands to identify the blocking processes. Write the commands to identify the dependent kernel modules. Write the commands that clear the mismatch.
6. Character device audit. A node exposes the primary GPU device node and the master control device node. The validation binary passes basic memory allocation. However, a workload using Unified Virtual Memory fails immediately. State which character device and kernel module are missing. Explain what happens to multi-node InfiniBand training if the peer-memory kernel module is also absent.
7. Who owns the toolkit in BCM. A BCM cluster was set up with the GPU Operator selected and the default checklist. A teammate installs the BCM container toolkit package into the node image and reboots the nodes to fix GPU access. Using the wizard table in section 3.3, state who already provides the toolkit. State how devices are injected. State who provides the driver. Explain why the teammate's change conflicts. Explain what changes if the operator's toolkit setting is disabled.

```text
Exercise 3: 40.0 GB GPU, 28.4 GB allocated, 30.2 GB reserved, new batch needs 8.0 GB.
Exercise 6: A100 with 1410 MHz rated maximum SM clock.
Exercise 7: dmesg, oldest first: Xid 92, Xid 45 six seconds later, Xid 79 five seconds after that.
```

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
<summary>2. What is the difference between `libcudart.so` (CUDA Runtime API) and `libcuda.so.1` (CUDA Driver API and user-mode driver), and where does each reside in a containerized setup?</summary>

- `libcudart.so` is the high-level CUDA Runtime library. It manages contexts implicitly, and it lives inside the container image under `/usr/local/cuda-X.Y/lib64/`.
- `libcuda.so.1` is the low-level CUDA Driver API and user-mode driver. It talks directly to the kernel driver. It lives on the host at `/usr/lib/x86_64-linux-gnu/libcuda.so.1`. The NVIDIA Container Toolkit or CDI bind-mounts it into the container, unless `/usr/local/cuda/compat` overrides it.
</details>

<details>
<summary>3. Why does `import torch` (and even `torch.cuda.is_available() == True`) not prove that a container can execute code on a GPU?</summary>

CUDA Runtime initialization is lazy. Importing PyTorch does not touch the GPU, and checking availability only verifies device enumeration through `cudaGetDeviceCount()`. Context creation, memory allocation, and loading native SASS or JIT-compiling PTX wait until the first operation that runs on the device. Examples include allocating a tensor on CUDA or running `cuda-validate`.
</details>

<details>
<summary>4. Name the four NVIDIA Linux kernel modules covered in this part and state the exact role of each.</summary>

1. `nvidia.ko` is the core kernel driver. It manages PCIe initialization, GPU contexts, VRAM allocation, command submission, interrupts, and Xid logging.
2. `nvidia-uvm.ko` manages Unified Virtual Memory. It handles GPU page faults and moves memory pages between CPU and GPU.
3. `nvidia-modeset.ko` is the display mode-setting module. It is often loaded as a dependency of the DRM module.
4. `nvidia-peermem.ko` exposes GPU HBM pages to InfiniBand and RoCE network adapters, to enable zero-copy GPUDirect RDMA across nodes.
</details>

<details>
<summary>5. Which `/dev/nvidia*` character devices must exist for a standard CUDA and Unified Memory workload to run, and what are their major and minor device numbers?</summary>

- `/dev/nvidia0` has major 195 and minor 0 for GPU 0. Later GPUs increment the minor number.
- `/dev/nvidiactl` has major 195 and minor 255. It is the master control device that every CUDA process opens.
- `/dev/nvidia-modeset` has major 195 and minor 254. It is the mode-setting device node.
- `/dev/nvidia-uvm` and `/dev/nvidia-uvm-tools` use a dynamic major number, such as 234 or 238. They are required for Unified Memory.
</details>

<details>
<summary>6. Contrast PTX (`compute_XX`) and SASS or CUBIN (`sm_XX`) inside a CUDA fatbinary.</summary>

- SASS (`code=sm_XX`) is architecture-specific native GPU machine code packaged in a CUBIN by `ptxas`. It runs immediately with no compilation delay, but it is not forward-compatible with newer GPU generations.
- PTX (`code=compute_XX`) is a virtual intermediate assembly language. It is forward-compatible, because the installed driver can JIT-compile PTX into native SASS for newer GPUs at load time. The cost is first-load compilation latency and host CPU RAM.
</details>

<details>
<summary>7. State the compute capability targets (`sm_XX`) for V100, T4, A100, A10 and A40, L4 and L40S, H100 and H200, and B200.</summary>

| GPU model | Compute capability target |
|---|---|
| Volta V100 | `sm_70` |
| Turing T4 | `sm_75` |
| Ampere A100 | `sm_80` |
| Ampere A10 and A40 | `sm_86` |
| Ada Lovelace L4 and L40S | `sm_89` |
| Hopper H100 and H200 | `sm_90` |
| Blackwell B200 | `sm_100` |
</details>

<details>
<summary>8. How do you prove with `cuobjdump` that a binary crashed with `cudaErrorNoKernelImageForDevice` on an H100 (`sm_90`) because of a build-matrix gap, rather than a driver bug?</summary>

1. Query `nvidia-smi` for the GPU name and compute capability, to confirm the H100 reports compute capability 9.0.
2. Run `cuobjdump --list-elf` on the binary. It shows only older targets, such as `sm_80` and `sm_86`, and no `sm_90`.
3. Run `cuobjdump --list-ptx` on the binary. It returns empty output, which proves that no PTX fallback was embedded.
</details>

<details>
<summary>9. Why did scaling 10 inference pods on a node upgraded from T4 (`sm_75`) to L40S (`sm_89`) cause a 15-minute startup stall and a 50 GB host CPU RAM crash?</summary>

The container binaries contained native SASS only for Turing, plus a PTX fallback. On the Ada Lovelace L40S, the driver rejected the Turing SASS. It launched ten concurrent PTX JIT compilations. Each one took 15 minutes and used 5 GB of host RAM, which is 50 GB in total. Adding Ada target `8.9` to `TORCH_CUDA_ARCH_LIST` removes the runtime JIT compilation.
</details>

<details>
<summary>10. Where does the NVIDIA driver cache JIT-compiled PTX binaries, and why can Kubernetes pods suffer the 2,340.6 ms cold-start penalty on every pod restart?</summary>

The driver caches JIT-compiled code in `~/.nv/ComputeCache`, unless caching is disabled with `CUDA_CACHE_DISABLE=1`. If a Kubernetes pod uses an ephemeral container root filesystem or a read-only home directory, the cache is lost on every pod restart. Every new replica must then run PTX JIT compilation again on its first live request.
</details>

<details>
<summary>11. If a host node's driver is upgraded to 535.154.05, do data scientists need to rebuild legacy Docker containers that contain CUDA Toolkit 11.4? Why or why not?</summary>

No. Driver backward compatibility means a newer host driver natively supports API calls from older CUDA Toolkit runtimes inside the container. A conflict only occurs when a container carries a newer CUDA Toolkit than the host driver supports.
</details>

<details>
<summary>12. How does CUDA Forward Compatibility (`/usr/local/cuda/compat`) allow a newer CUDA Toolkit container to run on an older enterprise host kernel driver?</summary>

The container packages a newer user-mode driver and JIT compiler inside `/usr/local/cuda/compat/`, and it prepends that directory to `LD_LIBRARY_PATH`. The dynamic linker loads the compatibility `libcuda.so` before the older host-mounted driver library. That compatibility library bridges the newer CUDA Runtime to the older host kernel module across supported driver branches.
</details>

<details>
<summary>13. What causes `NVRM: API mismatch: the client has the version 535.104.05, but this kernel module has the version 525.105.17`, and how do you fix it?</summary>

User-space tools were upgraded to the newer version, but the older kernel module is still loaded in kernel memory. A running process held `/dev/nvidia*` open during the upgrade. Fix it by killing the processes that `lsof /dev/nvidia*` finds, then unloading and reloading the kernel modules. Or drain and reboot the node.
</details>

<details>
<summary>14. Trace the four generations of NVIDIA container GPU injection from nvidia-docker v1 to CDI.</summary>

1. Generation 1 (`nvidia-docker`) was a wrapper CLI around Docker.
2. Generation 2 (`nvidia-docker2`) introduced a custom container runtime wrapper around `runc`.
3. Generation 3 (the `nvidia-container-toolkit` OCI pre-start hook) uses `libnvidia-container` to inject device nodes and host driver libraries before the container starts.
4. Generation 4 (CDI) uses a declarative specification at `/var/run/cdi/nvidia.yaml`. The `nvidia-ctk` tool generates it, and `containerd` and `CRI-O` parse it natively.
</details>

<details>
<summary>15. On a BCM 11 Kubernetes cluster that was set up with the GPU Operator selected, who installs the container toolkit, and who installs the driver?</summary>

By default the GPU Operator manages the toolkit and hooks it in through CDI plugins. The setup wizard skips installing the BCM container toolkit package. The driver comes from the host, unless the operator driver container option is enabled. On DGX OS images the driver is always host-provisioned. If the operator is older or CDI is disabled, `containerd` runtime-class drop-ins are used for device injection.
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
<summary>18. Why should large Kubernetes clusters set `driver.usePrecompiled: true` when deploying containerized NVIDIA drivers through the GPU Operator?</summary>

Without precompiled drivers, every node's driver pod must match the running kernel headers and compile the kernel module from source with `gcc`. It does that on every boot and after every kernel patch. The compile fails with `Init:CrashLoopBackOff` whenever the kernel headers do not match. It also makes hundreds of nodes compete for CPU and network at the same time, while they compile drivers together.
</details>

<details>
<summary>19. During an automated driver upgrade, why does `rmmod nvidia` fail with `Error: Module nvidia is in use`, and what command reveals the culprit?</summary>

Either dependent kernel modules (`nvidia_uvm`, `nvidia_drm`, `nvidia_modeset`, `nvidia_peermem`) are still loaded, or a user-space process still holds an open file descriptor to `/dev/nvidia*`. Run `lsof /dev/nvidia*` to find the process and stop it. Then unload the dependent modules before you unload `nvidia`.
</details>

<details>
<summary>20. Contrast the three GPU sharing strategies, Time-Slicing, MPS (Multi-Process Service) and MIG (Multi-Instance GPU), in terms of compute concurrency, memory isolation and fault isolation.</summary>

- Time-Slicing switches contexts over time across pods. It works on all GPUs, but it gives no memory isolation and no fault isolation.
- MPS funnels multiple processes into a shared GPU context, for spatial SM concurrency. It gives no hardware fault isolation if one client triggers a fatal GPU fault.
- MIG on A100, A30, H100, H200 and B200 partitions the hardware into up to 7 instances. Each instance gets dedicated SMs, memory controllers and L2 cache slices. That gives strict hardware memory, bandwidth and fault isolation.
</details>

### Sources for 6.2

| Source | Coverage and key topics |
|---|---|
| AI Systems Performance Engineering, chapter 3 (OS, Docker and Kubernetes tuning for GPU environments) | The end-to-end software stack, the GPU driver and persistence mode, the CUDA Toolkit and Runtime, forward and backward compatibility, virtual PTX versus SASS inside a fatbinary, the C++ and Python CUDA libraries, and the PyTorch compiler stack |
| nvidia-devops Volume 3, the CUDA software stack and compilation chapters, and lab 1 | The fault-isolation ladder, Runtime API versus Driver API file locations, lazy context initialization, the `NVIDIA_VISIBLE_DEVICES=none` and `CUDA_VISIBLE_DEVICES=""` traps, driver backward compatibility, `nvcc -gencode`, `cuobjdump`, `cudaErrorNoKernelImageForDevice`, PTX JIT timing, the compute cache, the T4 to L40S incident and the `cuda-validate.cu` program |
| nvidia-devops Legacy Volume 4, chapter 2 | The kernel-mode driver modules, the `/dev/nvidia*` character devices, the four generations of container toolkit, the `/etc/containerd/config.toml` settings, CUDA forward compatibility, the `NVRM: API mismatch` message, `lsof` during `rmmod`, `driver.usePrecompiled`, the PID namespace trap and the sharing strategies |
| BCM 11 containerization and installation manuals | The wizard choices, the containerd drop-ins, the package categories, and the rule that node image changes are pushed with `imageupdate` |

The commands in section 4 were not run on a GPU node for this part. The commands in the source notes are marked as not verified on live hardware. The MIG and persistence checks in section 5.5 and in case 6 use `--help-query-gpu` to find field names, so you can confirm them on your own driver.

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

