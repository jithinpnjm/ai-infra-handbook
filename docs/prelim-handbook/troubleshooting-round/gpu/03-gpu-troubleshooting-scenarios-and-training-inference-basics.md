---
id: "tr-gpu-03"
title: "6.5 GPU troubleshooting scenarios and 6.6 Training, inference and monitoring"
sidebar_label: "6.5 and 6.6 Scenarios and workloads"
sidebar_position: 3
description: "Symptom-based GPU troubleshooting scenarios (slow jobs, out of memory, hangs, missing GPUs, throttling, ECC and Xid errors, containers that cannot see a GPU), then training, inference, GPU metrics and alerts, with console troubleshooting cases."
---

# 6.5 GPU troubleshooting scenarios, training, inference and monitoring

This chapter has two parts. Part 6.5 walks through the GPU failures that come up most often. It groups them by the symptom a user or an alert reports. Each scenario follows the same four steps. You read the situation, you decide what to check first, you read what the output tells you, and then you choose the fix. Part 6.6 explains the workloads behind those failures. Those workloads are training and inference. It also explains the metrics, alerts and views that an SRE uses to watch them.

The chapter is written for the console troubleshooting round of an SRE interview. Each topic is covered in full, so you do not need another book to follow it.

The numbers in this chapter come from constructed incident examples. They teach the order of the checks. They were not measured on a live system. Use them as the shape of a problem, and compare every number with your own baseline before you act on it.

## 6.5 GPU troubleshooting scenarios

![GPU job slow, OOM or hung: triage](/img/tr/gpu-03/10-slow-oom-hang.jpg)

*Figure 6.5.1. Classify a slow, out-of-memory or hung GPU job and pick the evidence.*

### Basics before you start

In simple words, a troubleshooting scenario is one failure told as a story. It starts with what someone reports. It ends with a fix and a check that the problem is gone.

Most GPU complaints do not say "the GPU is broken." A user writes "my job is slow" or "CUDA out of memory" and attaches a stack trace. The message shows the place where the failure became visible. That place is often not where the failure started. Good triage collects evidence first, so you can separate the layers before you touch any hardware.

A few terms come up in this part.

- GPU node. A server that holds one or more GPUs.
- Driver. The software that lets Linux talk to the GPU. It has a kernel part and a user part.
- nvidia-smi. The command that prints the state of each GPU. It reads the driver.
- NVML. The NVIDIA Management Library. It is the interface that nvidia-smi and DCGM call.
- MIG. Multi-Instance GPU. A mode that splits one physical GPU into hardware slices.
- Rank. One process in a distributed training job. Usually each GPU runs one rank.
- Collective. A step where all ranks exchange data at the same time, such as an all-reduce.
- NCCL. The NVIDIA Collective Communications Library. It runs the collectives between GPUs.
- Straggler. A rank or GPU that is slower than the others. Everyone else waits for it.
- ECC. Error-correcting code memory. It fixes small memory errors on its own. A single-bit error (SBE) is fixed. A double-bit error (DBE) cannot be fixed.
- Xid. A numbered error code that the NVIDIA driver writes to the kernel log.
- DCGM. NVIDIA Data Center GPU Manager. It collects health data and profiling counters from the GPUs.
- BMC. Baseboard management controller. A small computer on the server board. It reads sensors, fans and power. You can reach it with ipmitool or Redfish.
- PSU. Power supply unit.
- PCIe. The bus that connects the GPU to the server board. Its speed depends on the generation (for example Gen4) and the lane count (x16 means 16 lanes).
- Throttling. When the GPU lowers its clock speed to protect itself, or because a limit was reached.

A tiny example makes the first habit clear. GPU 0 reports 0 MiB of total memory. GPU 1 in the same server reports 81,920 MiB. The problem sits on GPU 0, not on the whole server. Comparing a suspect GPU with a healthy neighbor is the fastest first step.

Two rules run through every scenario in this part. First, read the evidence before you reboot. A reboot can clear the fault, and it also erases the evidence you need to find the cause. Second, check the cheap software causes before you suspect dead hardware. Many scary symptoms come from a setting, a version mismatch or a stale process.

The scenarios are grouped by symptom: job slow, out of memory, hang, GPU missing, throttling, ECC and Xid errors, and a container that cannot see the GPU.

### 1. Job slow: which kind of slowdown is it?

#### Basics before you start

In simple words, a slow job is not always a broken GPU. The GPU can be busy and still slow. It can also sit idle while it waits for data. The first question is whether the GPU is doing useful math or waiting for something else.

Two words help here. Compute means the math units inside the GPU. Overhead means work that is not the math, such as copying data or launching small kernels. A kernel is a function that runs on the GPU across many threads at once. The word also means the core of the operating system, so read the context.

A tiny example: a job shows 100 percent GPU utilization. The tensor units are almost idle. The GPU is busy, but the busy time is spent on something other than matrix math.

#### Scenario 3: The step is slow, and every GPU metric looks healthy

##### Situation

End-to-end training is slow. GPU utilization, power and temperature all look normal. The aggregate dashboards cannot say which layer is stalling each step.

##### What you check first

Put `torch.cuda.synchronize()` barriers around the seven stages of one training iteration. Record the time of each stage. Keep the timers in the same order on every run, so the rows stay comparable from week to week.

##### What the output tells you

| Iteration stage | Hardware layer | Reported time (ms, illustrative) | Share of 750.00 ms step | Interpretation |
|---|---|---:|---:|---|
| 1. `data_load_cpu` | Host CPU and storage I/O | 450.00 ms | 60.0% | Main bottleneck. The CPU data pipeline takes 60 percent of the step. The monthly baseline target is under 30 percent. |
| 2. `allreduce_network` | NVLink and NIC fabric (NCCL) | 150.00 ms | 20.0% | Second bottleneck. Collective sync takes one fifth of the iteration. |
| 3. `backward_gpu` | GPU SMs and Tensor Cores | 60.00 ms | 8.0% | The backward pass math is fast. |
| 4. `forward_gpu` | GPU SMs and Tensor Cores | 30.00 ms | 4.0% | The forward pass math is fast. Forward, backward, optimizer and loss together make 108.00 ms, or 14.4 percent. |
| 5. `data_transfer_pcie` | PCIe DMA copy engine | 10.00 ms | 1.3% | The host-to-device copy is minor. |
| 6. `optimizer_gpu` | GPU SMs | 10.00 ms | 1.3% | The optimizer step is fast. |
| 7. `loss_gpu` | GPU SMs | 8.00 ms | 1.1% | The loss computation is small. The seven stages add to 718.00 ms of the 750.00 ms step. |

The four GPU compute stages add up to only 14.4 percent of the step. Rewriting CUDA kernels would save very little here. Most of the time sits in CPU data loading. A rule of thumb follows from this. Even a kernel that runs twice as fast would save less than 8 percent of the step.

The gap between the seven stage times and the reported step is also a clue. If the stages do not add up to the step, some work runs outside the instrumented blocks. Check the code around the stages.

##### The fix

Fix the largest slice first. Here that means the data pipeline. Only after that should you spend time on kernels. A breakdown is useful only when it repeats, so treat one run as a snapshot and compare several runs before you draw a trend.

#### Scenario 4: GPU-Util reads 100 percent, but throughput is low

##### Situation

The dashboard shows GPU utilization of 95 to 100 percent. The job runs at 200 samples per second. The expected rate is 1,000 samples per second. The power draw looks normal.

##### What you check first

Capture a timeline with Nsight Systems. Count the kernel launches per second on the CPU side. Compare the utilization number with the job's own progress, such as samples or steps per second.

##### What the output tells you

The timeline shows the GPU computing only about 10 percent of the time. The other 90 percent is idle time between launches. The CPU launches about 50 kernels per second, where about 1,000 or more are expected. NVML utilization counts whether any kernel ran during a sampling window. Tiny kernels separated by long CPU gaps still count as busy. So the number reads near 100 percent.

##### The fix

Remove the launch overhead. Two common tools do this. CUDA Graphs record a sequence of launches once and replay it. `torch.compile` fuses small operations into fewer, larger kernels. Measure the job again after the change, and check that the progress metric moved.

### 2. Out of memory

#### Basics before you start

In simple words, out-of-memory (OOM) means the program asked for more GPU memory than it could get. High "used" memory does not always mean a crash is near. The framework keeps memory it may reuse. That memory counts as used.

Two PyTorch words matter here. Allocated memory is memory that live tensors use right now. Reserved memory is what PyTorch has claimed from the driver, including the blocks it keeps for reuse. A tensor is a multi-dimensional array of numbers. Fragmentation means the free space exists, but it is split into pieces too small for one large request.

A tiny example: nvidia-smi shows 35 GB of a 40 GB card in use. PyTorch shows only 10 GB allocated by live tensors. The other 25 GB is reserved space that PyTorch can reuse without asking the driver.

#### Scenario 6: CUDA out of memory while nvidia-smi shows free memory

##### Situation

A job crashes with a CUDA out-of-memory error. Before the crash, nvidia-smi showed 35 GB used on a 40 GB card. An alert fired and someone called it a memory leak.

##### What you check first

Read the allocator numbers from inside the process. Use `torch.cuda.memory_stats()`, or compare `memory_allocated()` with `memory_reserved()`. Print `torch.cuda.memory_summary()` to see the gap by pool.

##### What the output tells you

The example shows 10 GB live and 25 GB reserved or cached by the caching allocator. PyTorch keeps freed blocks so it does not need to call `cudaMalloc` again. That call is slow, and it can synchronize the device. So the nvidia-smi number is not the same as the true need. If the crash happens while the summary shows a wide gap between reserved and allocated memory, the cause is fragmentation. The pool holds free space, but the free pieces are too small for the request.

##### The fix

Set `PYTORCH_CUDA_ALLOC_CONF=expandable_segments:True` to let the pool grow in a more flexible way. Reduce the variety of tensor shapes in the job. Use `torch.cuda.empty_cache()` sparingly, because it gives memory back and forces new allocations later. Do not alert on raw nvidia-smi memory crossing 80 percent. A healthy job can sit there for hours. Alert on true headroom, or on a falling trend of free driver memory across a deployment.

### 3. Hang

#### Basics before you start

In simple words, a hang is a job that stops making progress without crashing. Every rank is still alive, but the step counter does not move.

In a synchronous job, all ranks must reach the same collective before any of them can continue. If one rank never arrives, the others wait. While they wait, their GPUs can show high utilization, because the NCCL kernels spin in a loop. That is why a hang can look busy.

A tiny example: three ranks are at collective number 4821 and one rank is at 4820. The three are not broken. They are waiting for the fourth.

#### Scenario 8: The NCCL timeout points at one rank

##### Situation

A job across four GPUs fails with an `NCCL operation timed out` error. The first reaction is to blame the network switch, or to raise the timeout to hours.

##### What you check first

1. Turn on NCCL logging with `NCCL_DEBUG=INFO` and `NCCL_DEBUG_SUBSYS=COLL`. On NCCL 2.24 and newer, you can also query the RAS subsystem with `ncclras`.
2. Compare the operation count (opCount) on each rank.
3. Check the lagging rank's GPU state, including Xid errors, utilization and power.
4. Time the batch fetch on that rank, and check the disk that holds its data.

Note that NCCL has no `NCCL_TIMEOUT` environment variable. Collective timeouts are set in PyTorch with `dist.init_process_group`.

```mermaid
flowchart TB
    Timeout["NCCL operation timed out / training 40-60% slow"]
    Step1["1. Inspect NCCL_DEBUG=INFO (COLL) or ncclras (NCCL 2.24+)\nCompare per-rank opCount and pre-collective time"]
    Q1{"How do opCounts behave?"}
    Deadlock["Application bug: divergent Python if/else\nMake the collective sequence identical on all ranks"]
    Q2{"Check Rank 3 GPU state:\nXids, SM util %, power"}
    Starved["Upstream CPU or storage starvation\nbatch fetch = 47.31 s, shard-3 187 GB vs 41 GB"]
    HWOrLink["Hardware throttle or NVLink fallback\nCheck PERFORMANCE bitmask and nvlink --status"]
    Timeout --> Step1 --> Q1
    Q1 -->|"Different non-converging opCounts"| Deadlock
    Q1 -->|"Ranks 0..2 at 4821, Rank 3 at 4820"| Q2
    Q2 -->|"Util = 2%, Power = 78.3 W, 0 Xids"| Starved
    Q2 -->|"Util = 95-98% or 1,250.5 ms vs 125.3 ms"| HWOrLink
```

##### What the output tells you

If the ranks freeze at completely different, non-converging operation counts, the Python script has a branch that calls different collectives on different ranks. That is an application bug. If three ranks reach operation 4821 and Rank 3 lags at 4820, Rank 3 is the straggler. The example straggler shows 2 percent GPU utilization, 78.3 W of power and zero Xid errors. Its batch fetch takes 47.31 seconds, where it should take under one second. The local `/data` volume is 96 percent full, with 480 GB used out of 500 GB and 20 GB free. The shard on that rank is 187 GB. The shard on Rank 0 is 41 GB, so the imbalance is 4.56 times.

The example is a data problem, not a network problem. The network was waiting on Rank 3.

##### The fix

Rebalance the dataset shards so each rank gets a similar size. Free space on the full volume. Add an alert that fires when the spread between the highest and lowest opCount is above 2 for 3 minutes.

Put per-rank iteration timers after `torch.cuda.synchronize()` and before `dist.all_reduce`. A timer placed after the collective includes the time that fast ranks spent waiting for the slow one.

### 5. GPU missing

![GPU missing, throttled, errors, invisible in a container](/img/tr/gpu-03/11-missing-throttle-xid-container.jpg)

*Figure 6.5.2. Four common GPU problems: symptom, first checks and cause.*

#### Basics before you start

In simple words, a missing GPU means the software stack cannot see a card that should be there. The card can be missing from the driver, from the kernel, from the device list, or from the scheduler. Each place has its own check. The right check depends on the layer where the card disappears.

Two checks answer most cases. Ask the driver with nvidia-smi. Ask the bus with lspci. If the bus sees the card and the driver does not, the driver lost it.

A tiny example: nvidia-smi shows 0 MiB for one card, and lspci still lists it. The card exists on the bus. The software state is wrong.

#### Scenario 11: 0 MiB on one GPU, with an out-of-memory error

##### Situation

A training script dies on its first allocation with `CUDA_ERROR_OUT_OF_MEMORY` on an A100-SXM4-80GB. The script ran yesterday on the same node. nvidia-smi shows 0 MiB total for GPU 0. GPU 1 shows its full 81,920 MiB. Someone suspects dead HBM memory and opens an RMA ticket.

HBM is the high-bandwidth memory stacked next to the GPU die. A real HBM fault is rare. A software or configuration state is much more common, and each one is cheap to check. Comparing the failing GPU with a healthy peer on the same node is the fastest way to narrow the cause.

##### What you check first

1. Compare the failing GPU with its peer with `nvidia-smi --query-gpu=index,name,memory.total,memory.used,memory.free --format=csv`.
2. Check MIG mode with `nvidia-smi -i 0 -q | grep -A5 "MIG Mode"`, then list the instances with `nvidia-smi mig -lgi`.
3. Check the library and kernel versions with `cat /proc/driver/nvidia/version` and `ldconfig -p | grep libnvidia-ml`.
4. List the processes that hold GPU memory with `nvidia-smi --query-compute-apps=pid,used_memory --format=csv`.

```mermaid
flowchart TD
    Start["CUDA OOM or memory.total == 0 MiB\nCompare GPU 0 (0 MiB) vs GPU 1 (81,920 MiB)"] --> Q1{"Does nvidia-smi\ninitialize cleanly?"}
    Q1 -->|"No: driver or library\nversion mismatch"| FixDriver["Cause 2: NVML userspace vs kernel mismatch\nclient 545.23.08 vs kernel 550.90.07\nFix: ln -sf and ldconfig, or the container toolkit"]
    Q1 -->|"Yes: GPU visible"| Q2{"Is memory.total == 0 MiB\nor slightly reduced?"}
    Q2 -->|"memory.total == 0 MiB"| CheckMIG["Cause 1: MIG zero-instance trap\nMIG mode enabled with 0 GI instances\nFix: mig -cgi 9,9 -C, or -mig 0 and gpu-reset"]
    Q2 -->|"Slightly under 81,920 MiB"| CheckRetire["Cause 4: ECC page retirement\nnvidia-smi -i 0 -q -d PAGE_RETIREMENT\n12 SBE and 2 DBE retired pages"]
    Q2 -->|"81,920 MiB total, but\n71,234 MiB used while idle"| CheckZombie["Cause 3: zombie CUDA context\nPID 48213 holds 71,234 MiB (no OS process)\nFix: fuser -k or gpu-reset, after a drain"]
```

##### What the output tells you

Read the four causes in order. The first two are answered by one command each.

| Cause | Diagnostic command and exact evidence | Root cause mechanism | Remediation and prevention gate |
|---|---|---|---|
| Cause 1: MIG zero-instance trap | The memory query shows GPU 0 at `0 MiB, 0 MiB, 0 MiB` and GPU 1 at `81920 MiB, 2048 MiB, 79872 MiB`. `nvidia-smi -i 0 -q` shows `MIG Mode: Enabled`, and `nvidia-smi mig -lgi` returns nothing. | With MIG enabled and no GPU instances (GI) created, the parent device has zero memory to give. `CUDA_VISIBLE_DEVICES` must also use the full MIG UUID, such as `MIG-GPU-8f3a.../1/0`. | Create the instances you meant to create, with `sudo nvidia-smi mig -cgi 9,9 -C` for two 3g.40gb slices. Or turn MIG off with `sudo nvidia-smi -i 0 -mig 0 && sudo nvidia-smi -i 0 --gpu-reset`. |
| Cause 2: userspace and kernel driver mismatch | nvidia-smi prints `Failed to initialize NVML: Driver/library version mismatch`. `dmesg` logs `NVRM: API mismatch: the client has the version 545.23.08, but this kernel module has the version 550.90.07.` | A stale user-space library `libnvidia-ml.so.545.23.08` cannot talk to the kernel module `550.90.07`. | Point the library link at the matching version with `sudo ln -sf /usr/lib/x86_64-linux-gnu/libnvidia-ml.so.550.90.07 /usr/lib/x86_64-linux-gnu/libnvidia-ml.so.1 && sudo ldconfig`. Prefer the NVIDIA Container Toolkit, which injects matching host libraries. |
| Cause 3: orphaned zombie CUDA context | The compute-apps query lists PID `48213` with `71,234 MiB` used. `ps -p 48213` returns no OS process. | A crashed process left a CUDA context open in the kernel driver, so the memory stays allocated. | Reclaim the memory with `sudo fuser -k /dev/nvidia0` or `sudo nvidia-smi --gpu-reset -i 0`. Drain the node first. |
| Cause 4: ECC page retirement and capacity gate | `nvidia-smi -i 0 -q -d ECC` shows 142 aggregate SBE and 3 aggregate DBE. `PAGE_RETIREMENT` shows 12 SBE and 2 DBE retired pages (14 pages), and `Pending Page Blacklist: Yes`. | Retired pages shrink `memory.total` below the nameplate 81,920 MiB. | Reject any card below 81,820 MiB. See Scenario 7. |

Cause 3 needs care. The `fuser -k` command kills every process that holds the device open. On a shared node, that can stop other jobs. Drain the node before you run it.

##### The fix

Work through the causes in order, and fix the first one that matches the evidence. Do not reboot first. A reboot clears the state, and the evidence goes with it. After any fix, check that the total memory is back at the expected value on both cards. Automate the cheapest check, so the same incident does not come back on the next node.

### 6. Throttling

#### Basics before you start

In simple words, throttling means the GPU slows itself down. It lowers its clock to stay safe. The two common reasons are heat and power. A third reason is a limit that someone set on purpose.

The clock is the GPU's internal speed. A lower clock means fewer operations per second. A throttle bitmask is one number where each bit is a yes or no flag for one reason. Read the reasons before you read the power or the clock, because the reason tells you which fix to order.

A tiny example: power draw falls from 300 W to 250 W. That does not prove a power problem. A lower clock uses less power, so the power drop may be a result of the heat or the power limit, not the cause.

#### Scenario 14: Clocks fall, and power falls with them

##### Situation

An H100 SXM5 job runs at 80 to 85 degrees Celsius. The clock drops from 1,980 MHz to 1,833 MHz. Power falls from 300 W to about 245 to 250 W. Throughput falls from 2,000 samples per second to about 1,200 samples per second. Someone wants to buy a bigger power supply.

##### What you check first

1. Read the performance flags with `nvidia-smi -i 0 -q -d PERFORMANCE`.
2. Read the throttle bitmask through the DCGM field `DCGM_FI_DEV_CLOCK_THROTTLE_REASONS`.
3. Read the temperature and fan state.

##### What the output tells you

```text
Performance State (nvidia-smi -i 0 -q -d PERFORMANCE)
    HW Slowdown                       : Not Active
    HW Thermal Slowdown               : Active      <-- Proves thermal throttling
    SW Thermal Slowdown               : Not Active
    SW Power Cap                      : Not Active  <-- Rules out software power limit
    HW Power Brake Slowdown           : Not Active  <-- Rules out PSU brownout brake
```

The thermal flag is active. That proves heat caused the slowdown. The power drop is a side effect. The clock is 7.42 percent lower (1,980 to 1,833 MHz). That drop costs 15 to 30 percent of training throughput in a typical job, and the example lost 40 percent.

The three reasons point to three different fixes. A thermal reason needs airflow or a cooling repair. A software power cap needs a limit change. A hardware power brake points at the power supply. Each flag is read one by one.

The table below lists the three temperature and clock values that matter in this case.

| Thermal and clock metric | Observed value | Operational threshold and remediation rule |
|---|---|---|
| H100 SXM5 thermal clock drop | 1,980 MHz to 1,833 MHz (7.42 percent, about 7 percent). Memory clock 1,215 MHz, video clock 1,440 MHz. | Training throughput falls 15 to 30 percent, or 40 percent in the example (2,000 to 1,200 samples per second). Power drops from 300 W to 245 to 250 W at 80 to 85 degrees Celsius. |
| Emergency shutdown temperature | Above 87 degrees Celsius. The hardware shutdown limit is near 95 degrees. | Cordon, drain and power down the node at once if the GPU is above 87 degrees Celsius. |
| Temporary power cap or clock lock | `sudo nvidia-smi -pm 1 && sudo nvidia-smi -pl 200 -i 0`, or `sudo nvidia-smi -i 0 -lgc <clock_mhz>` | Trades about 15 to 20 percent of throughput to keep the temperature under 80 degrees and stop the oscillation between 75 and 87 degrees. Reset a clock lock with `-rgc`. |

##### The fix

Fix the heat first. Check fans, airflow and the cold aisle. Then remove the temporary limit, because it costs throughput. A temporary cap or lock buys time while the facility is repaired. It is not a fix. Write the mitigation in the ticket with the time it was applied, so the slower speed is not mistaken for a new regression later.

### 7. ECC and Xid errors

#### Basics before you start

In simple words, ECC is memory that corrects its own small errors. A single-bit error is fixed on the spot. A double-bit error cannot be fixed, so the data may already be wrong. An Xid is a numbered error code that the driver writes to the kernel log. You can read the log with `dmesg`.

Triage by the number, not by the message text. The message wording can change between driver releases. The number stays the same.

A tiny example: a log line that reads `NVRM: Xid (PCI:...): 48` is an uncorrectable memory error. Its number tells you the tier and the action.

#### Scenario 19: Several Xid codes appear in the kernel log

##### Situation

The kernel log shows three Xid codes in a short time. Someone asks which one to act on first.

Here is an example of the order, oldest first.

```text
Illustrative dmesg progression, oldest first:
  1. Xid 92 (high single-bit ECC rate)
  2. 6 seconds later: Xid 45 (preemptive cleanup)
  3. 5 seconds after that: Xid 79 (GPU fell off the PCIe bus)
  Correctable ECC count per 2-hour window: 12, 31, 58, 94 with zero double-bit errors.
  A weekly trend of 94 Xid 92 events against 12 the week before would have shown the fault early.
```

##### What you check first

1. Sort the codes by time, oldest first.
2. Look up each code in the tier table below.
3. Read the ECC count trend over several windows.

##### What the output tells you

The earliest code is the most useful clue. The later codes often follow from it. The ECC count rising across windows is the trend that would have warned someone before the card fell off the bus.

| Xid | Meaning | Tier | Action |
|---|---|---|---|
| 45 | Preemptive cleanup after earlier errors | 1 | A symptom, not a cause. Read the earlier Xid. |
| 63 | ECC page retirement or row remapping recorded | 1 | The GPU repaired itself and keeps running. Track the rate. |
| 92 | High single-bit ECC error rate | 1 | An early warning. Schedule maintenance if it climbs. |
| 13 | Graphics engine exception | 2 | Usually an application bug. Restart the process. |
| 31 | GPU memory page fault | 2 | Usually an illegal memory access in application code. |
| 32 | Invalid or corrupted push buffer stream | 2 | Escalate if it comes with PCIe bus errors. |
| 43 | GPU stopped processing | 2 | Often follows an earlier Xid. Check the lines before it. |
| 94 | Contained ECC error | 2 | Restart the affected job. Other work on the GPU is not harmed. |
| 48 | Double-bit uncorrectable ECC error | 3 | Drain the GPU. Do not restart the job on it. |
| 61, 62 | Internal microcontroller breakpoint or halt | 3 | Treat as a hardware fault and escalate. |
| 64 | Row remapping or page retirement failed | 3 | Self-repair is used up. Drain and escalate. |
| 79 | GPU fell off the bus | 3 | Drain. Try a PCIe remove and rescan, then run `dcgmi diag -r 3`. |
| 95 | Uncontained ECC error | 3 | Drain. Treat the output of the running job as corrupted. |
| 74 | NVLink error | None | Depends on which link failed. Follow the NVLink path. |

The tiers describe how much you trust the card after you see the code. Tier 1 codes are the card reporting its own repairs or early warnings. They are trend data. Tier 2 codes usually point at the program that was running. Tier 3 codes mean the hardware or the data may be damaged, so the card comes out of service. Xid 74 has no tier, because the right response depends on which link failed.

Three rules follow. For tier 1, do not page anyone for one event. Trend it each week. For tier 2, suspect hardware only if the same GPU repeats the same code across unrelated applications. Then treat it as tier 3. For tier 3, stop scheduling on the GPU at once. A bad card in service costs more than a drained node.

Use this order when several signals show up together. First, data integrity: uncorrectable ECC, Xid 48, 95 and 64, and ECC storm counters. Memory corruption spoils the model weights and the checkpoints, so the node must be drained no matter what else is true. Second, the hardware performance cause: the PERFORMANCE throttle flags (HW thermal slowdown and HW power brake) and the temperature. These slow one rank's execution, which causes the collective delay. Third, the downstream symptom: the NCCL timeout and the per-rank opCount lag. The hang is a consequence of the slow or dead rank found in the first two steps.

##### The fix

Follow the tier rule for the highest code. Drain and diagnose tier 3. Trend tier 1. For tier 2, restart the job and escalate if the same card repeats the code. Keep the logs with the ticket before you replace anything.

### 8. Container cannot see the GPU

#### Basics before you start

In simple words, a container is a process with its own view of the files and devices. A GPU device must be passed into that view. A Kubernetes pod gets its GPUs through the device plugin and the container toolkit. A Slurm job that uses Pyxis and Enroot gets them through a hook file that Enroot runs when it starts the container.

A hook is a small script that runs at a set point in a process's life. Here the hook maps the host driver and device files into the container.

A tiny example: the same node runs Kubernetes pods that see the GPUs and Slurm containers that do not. The host works in both cases. The difference is the path that passes the devices in.

#### Scenario 20: Slurm container job reports no devices found

##### Situation

A Slurm job runs `srun --container-image` and reports `no devices found`. The bare host runs `nvidia-smi -L` correctly. Kubernetes pods on the same node work fine. The problem started after a node image update.

##### What you check first

1. Check the hook directory with `ls -l /etc/enroot/hooks.d/*nvidia*`.
2. Check the variables inside the container. Look for `NVIDIA_VISIBLE_DEVICES`.
3. Run `nvidia-smi -L` on the bare host to confirm the GPUs are present.
4. Compare with a Kubernetes pod on the same node.

##### What the output tells you

The hook directory has no NVIDIA hook file. After the BCM image update, the NVIDIA hook was not installed. The variable `NVIDIA_VISIBLE_DEVICES` is unset inside the Enroot container. The bare host and the Kubernetes path both work, so the fault is in the Enroot path only.

##### The fix

Reinstall the Enroot NVIDIA hook package on the node. Add `/etc/enroot/hooks.d/*nvidia*` to the golden-image validation checklist, so the next image update checks it.

### Commands and configurations that matter

The commands below are a triage order for a live node. They need an attached NVIDIA GPU, and they are a reference to adapt, not a script to run unread. These commands were not run on live hardware for this chapter, so check each output against your own node.

When you triage a live node, run these four blocks in order. Each block answers one layer's question. Start with memory, because a missing-memory answer decides which later blocks are worth running.

```bash
# 1. Diagnose the 0 MiB memory trap (MIG instances), the NVML version mismatch, and zombie PIDs (untested here)
nvidia-smi --query-gpu=index,name,memory.total,memory.used,memory.free --format=csv
nvidia-smi -i 0 -q | grep -A5 "MIG Mode" && nvidia-smi mig -lgi
cat /proc/driver/nvidia/version && ldconfig -p | grep libnvidia-ml
nvidia-smi --query-compute-apps=pid,used_memory --format=csv

# 2. Tell thermal slowdown apart from a power cap or brownout brake, and check BMC fans and the 12V rail (untested here)
nvidia-smi -i 0 -q -d TEMPERATURE,POWER,CLOCK,PERFORMANCE
ipmitool sdr type Fan
ipmitool sensor list | grep -iE "volt|psu|gpu_aux"

# 3. Check PCIe link negotiation (Gen4 x16 vs Gen3 x8), the replay counter, and a soft bus rescan (untested here)
lspci -s 08:00.0 -vvv | grep -A5 -E "LnkCap|LnkSta"
echo 1 > /sys/bus/pci/devices/0000:08:00.0/remove && sleep 3 && echo 1 > /sys/bus/pci/rescan

# 4. Hunt the NCCL straggler opCount, check NVLink per-link status, and audit DKMS and SELinux (untested here)
NCCL_DEBUG=INFO NCCL_DEBUG_SUBSYS=COLL,INIT,NET python3 train.py 2>&1 | tee nccl_trace.log
nvidia-smi nvlink --status
dkms status && ausearch -m avc -ts recent
```

### How it fails: traps that cost the most time

Even experienced engineers fall into these traps. Each one looks like the sensible move when it is made. That is why the traps keep coming back. Read the middle column as what a tired engineer would do at night. Read the last column as the check that would have stopped them.

| # | Troubleshooting trap | What the operator mistakenly does | Actual root cause | Evidence-based fix |
|---|---|---|---|---|
| 1 | Blaming network switches, or raising the `init_process_group` timeout, on an NCCL hang | Sets the timeout to 6 hours, or replaces network cables when AllReduce times out. | Ranks 0 to 2 are at opCount 4821, waiting on Rank 3 at opCount 4820 (2 percent GPU utilization). Rank 3 is stalled on a 47.31-second batch read from a 96 percent full disk, with a 4.56 times uneven shard (187 GB against 41 GB). | Grep the per-rank opCount in `NCCL_DEBUG=INFO` or `ncclras`. Inspect the lagging rank's GPU utilization and data-fetch time. Rebalance the dataset shards. |
| 2 | Measuring per-rank iteration time after `dist.all_reduce` | Concludes that all 4 GPUs are equally slow (about 1,250 ms each), because the timer ran after `dist.all_reduce(loss)`. | Synchronous collectives make the fast ranks (125 ms) wait for the slow rank (1,250.5 ms). Every post-collective timestamp then looks the same. | Call `torch.cuda.synchronize()` and record the per-rank compute and data time before `dist.all_reduce`. This exposes the 10.02 times straggler ratio. |
| 3 | Guessing thermal or power throttling without reading the PERFORMANCE flags | Orders a larger PSU, because power fell from 300 W to 250 W when the clock fell from 1,980 to 1,833 MHz at 80 degrees. | A lower clock reduces power draw on its own, whatever triggered the drop. | Query `nvidia-smi -i 0 -q -d PERFORMANCE`, or the DCGM throttle field, to see whether HW Thermal Slowdown, SW Power Cap or HW Power Brake Slowdown is active. |
| 4 | Waiting for validation accuracy to drop (92 to 85 percent) during an ECC storm | Lets a job keep running at 50 errors in 30 minutes (100 per hour), because single-bit errors are corrected in hardware. | An SBE rate above 10 per hour (100 to 2,040 per hour) signals failing memory. It soon produces uncorrectable errors or wrong numbers. | Automate an ECC rate monitor. Stop the job and drain the GPU as soon as the rate passes the critical level. |
| 5 | Trusting a green fleet-average panel, or an exit-0 Slurm health wrapper | Assumes all nodes are healthy, because `avg(DCGM_FI_DEV_GPU_UTIL)` reads 85 percent and `sinfo` shows no drained nodes. | `avg()` hides dead targets where `up == 0`. A broken health check venv, caught by a try and except wrapper, exits 0. | Alert on `count(up{job="dcgm-exporter"} == 0) > 0` and on sample age. Test the health check script directly with `--verbose` and `pip check`. |
| 6 | Leaving a heavy profiler attached during a throughput baseline | Concludes that a code change failed, because throughput reads 250 samples per second under nsys (down 50 percent) or 450 under an nvidia-smi loop (down 10 percent), against a 500 baseline. | A process-spawning nvidia-smi loop, or full nsys tracing, changes scheduling and steals CPU time. | Measure steady-state throughput with zero-overhead timers. Quantify each tool's overhead, aiming under 10 percent. Limit nsys to 60 to 100 step captures. |

The six traps have one pattern. Each one trusts a number without a second source. The fix in each row is a cheap second source, checked before the expensive action.

Four more ways this part's failures show up in production are these.

1. A node is rebooted first, and the evidence of the mismatch is gone. Check the logs and the state before any reboot, and drain first.
2. A static 85 degree alert is the only thermal alert. The fan fails for hours before the alert fires. Add the rise-rate alert and the weekly burn test.
3. A `pip` or module update breaks the health check, and the wrapper hides it. Run the check directly, and make it fail closed.
4. A recovery command is run on a shared node without a drain. The `fuser -k` or gpu-reset command stops other people's work. Drain, then act.

### Common mistakes (part 6.5)

- Reading GPU utilization as proof of useful work. It only says a kernel ran.
- Rebooting before the evidence is saved.
- Reading the power draw alone, and buying a bigger power supply for a cooling problem.
- Timing a collective with a timer placed after the collective.
- Raising the collective timeout instead of finding the slow rank.
- Trusting an average that hides one dead node.
- Alerting on raw memory used, which fires on healthy jobs.
- Running a recovery command on a node that still has jobs on it.

### Checkpoint questions for 6.5

<details>
<summary>1. When nvidia-smi reports 0 MiB total memory on GPU 0 and 81,920 MiB on GPU 1 of the same node, what does the peer comparison immediately rule out, and what is the primary root cause?</summary>

Because GPU 1 on the same host reports its full 81,920 MiB capacity, a node-wide driver installation failure is ruled out right away. The primary root cause on GPU 0 is MIG mode enabled with zero GPU Instances created. When `nvidia-smi mig -lgi` returns nothing, no memory can be allocated on the parent device.
</details>

<details>
<summary>4. Why can Kubernetes GPU pods work normally on a node while Slurm container jobs report no devices found?</summary>

Kubernetes uses the NVIDIA Container Toolkit or the CDI path. Slurm with Pyxis and Enroot relies on `/etc/enroot/hooks.d/*nvidia*` to map the driver libraries and device nodes into the rootless container. If that hook file is missing after a node image update, the GPU variables are unset inside the Enroot containers.
</details>

<details>
<summary>11. How do you use NCCL debug logs or RAS in NCCL 2.24+ to distinguish a starved straggler rank from an application-level collective deadlock?</summary>

In a starved straggler case, most ranks converge on the latest operation count, such as 4821, while one rank lags at 4820. In an application deadlock caused by a divergent branch, the ranks freeze permanently at different, non-converging operation counts, because different ranks called different sequences of collectives.
</details>

<details>
<summary>15. When a GPU shows ECC or Xid errors, thermal throttling and NCCL hangs at the same time, in what priority order must you evaluate the evidence, and why?</summary>

First, evaluate data integrity, which covers uncorrectable ECC and the tier 3 Xid codes. Memory corruption spoils outputs, so it requires an immediate node drain whatever else is true. Second, evaluate the hardware performance cause, using the throttle flags and the temperature. They explain why one rank slowed down physically. Third, evaluate the downstream symptom, the NCCL operation lag. It is the result of the slow or dead rank.
</details>

<details>
<summary>17. How can nvidia-smi report 100 percent GPU utilization while the actual throughput is only 200 samples per second instead of 1,000?</summary>

Both nvidia-smi and the PyTorch utilization query report the share of sampling intervals in which any work was active on the GPU. That number stays near 100 percent, even when the GPU is idle 90 percent of the time. The CPU launches only 50 kernels per second, where 1,000 or more are needed, so the GPU waits between launches. CUDA Graphs remove the CPU launch gap.
</details>

## 6.6 Training, inference and monitoring for the console round

![GPU metrics and alerts](/img/tr/gpu-03/12-metrics-alerts.jpg)

*Figure 6.6.1. Training and inference on the GPU, key metrics, DCGM to Prometheus and alerts.*

This part explains the workloads that run on a GPU node, and the views that tell you whether they are healthy. The first sections cover training. The next sections cover inference, which is how a trained model answers users. The last sections cover metrics and alerts. Each topic is covered in full here, so you do not need another book.

### Basics before you start

In simple words, training teaches a model. Inference uses a trained model to answer a request. Training is a long batch job. Inference is a service that must answer fast.

A few terms come up in this part.

- Model. A set of numbers, called weights, that the GPU multiplies many times to make a prediction.
- Step. One pass of training. It reads a batch of data, makes a prediction, measures the error (the loss), works out how to change the weights, shares those changes, and updates the weights.
- Batch. A group of samples or requests that the GPU handles in one pass.
- Forward and backward pass. The forward pass makes the prediction. The backward pass works out the change for each weight.
- Optimizer. The step that applies the change to the weights.
- All-reduce. A collective where every GPU adds up its results and every GPU gets the total back. It is the main network step in training.
- Checkpoint. A saved copy of the model and the optimizer state, so a failed run can restart from it.
- Token. A small piece of text, such as a word or part of a word. An LLM reads and writes tokens.
- Latency. How long one request takes. Throughput. How much work the system finishes per second.
- Prometheus. A system that scrapes numbers from services and stores them over time. Alertmanager sends the alerts. Grafana draws the dashboards.
- DCGM exporter. A service that turns DCGM data into Prometheus metrics.
- SLO. Service level objective. A target such as "99 percent of requests answer within 2 seconds."

A tiny example: a training step takes 750 ms. Most of that time goes to loading data on the CPU. The GPU math is a small slice. Knowing where the time goes is the first step in any fix.

### 1. What training is, in one minute

A model starts with random weights. Each step reads a batch of data. It computes a prediction and a loss. That is the forward pass. It then computes how to change the weights. That is the backward pass. The GPUs share those changes with an all-reduce over NCCL. Last, the optimizer updates the weights. The step repeats millions of times.

Training is a long, expensive batch job. It wants every GPU to stay alive, and it wants the network to be fast. One dead process, one slow link, or one slow node slows the whole run.

Fine-tuning starts from an existing model and trains it on a smaller dataset. LoRA and QLoRA train a small set of extra weights, so they need much less GPU memory and time. The infrastructure questions stay the same. You still need GPUs, data, checkpoints and cost.

### 3. NCCL, and why one slow GPU slows everyone

NCCL moves data between GPUs. It uses NVLink inside a server, and InfiniBand or RoCE between servers. A collective such as all-reduce is a step where every rank waits for every other rank.

Every step ends with an all-reduce. One slow link, one bad NIC, or one straggler node makes every GPU wait. A NIC is the network card. The symptom is that GPU utilization drops and the step time grows.

A tiny example: 31 ranks finish their work in 125 ms. One rank takes 1,250 ms. The collective cannot finish until that rank arrives. So the step takes about 1,250 ms for all 32 ranks.

To check the network, use `nccl-tests`, `ibstat`, `NCCL_DEBUG=INFO`, and the switch and NIC error counters.

### 6. Training GPUs are only half busy

Usually the GPUs are waiting. The usual causes are slow data loading, CPU preprocessing, storage reads, small batches, or an all-reduce that waits on the network. Look at CPU use, I/O wait, `nvidia-smi dmon`, and the NCCL time in the profiler. More GPUs do not fix a data or network bottleneck. They can make it worse.

### 8. Inference: what one request does

The inference server queues each request and groups it with others. Prefill reads the whole prompt at once. It is compute-bound, which means the math units are the limit. Decode then produces one token at a time. It is memory-bound, which means the speed of reading memory is the limit. Decode reuses the KV cache. The KV cache holds the attention data of all earlier tokens in GPU memory. Tokens stream back to the user as they are made.

Attention is the part of the model that looks back at earlier tokens. The KV cache keeps those results, so the model does not recompute them for each new token.

### 14. Inference is slow or failing

Work through the symptom in order.

- Slow first token. The queue is long, or the prompts are large. Add replicas.
- Slow tokens. The batch is too large, or the GPU is throttled. Check the clocks and the temperature.
- Out of memory. The KV cache or the model is too large. Reduce the context length or the concurrency, or quantise the model.
- Errors only under load. There is no autoscaling, one replica is bad, or the queue is full.

Roll back a bad model or config with a canary first. A canary sends a small share of traffic to the new version, so a bad change harms few users. For a full rollback of a Kubernetes deployment, use `kubectl rollout undo deployment/<name>`.

### 15. GPU metrics that matter: utilization, SM activity and memory used

There are three numbers that people confuse.

GPU utilization, shown as `GPU-Util` by nvidia-smi and as `DCGM_FI_DEV_GPU_UTIL`, says only that a kernel was running during the sample window. It does not say how many SMs worked, or whether the work was useful. A job stuck waiting in NCCL, or one block spinning in a loop, can show 100 percent.

SM activity, shown as `DCGM_FI_PROF_SM_ACTIVE`, says how much of the time the SMs had work resident. An SM is a streaming multiprocessor, one of the blocks inside the GPU that runs threads. It is averaged over all SMs, so one busy SM out of 132 barely moves it.

Memory used, shown as `DCGM_FI_DEV_FB_USED` (in MiB), counts everything the framework has reserved. That includes the PyTorch caching pool. High reserved memory is normal. Compare allocated memory with reserved memory before you worry.

Read these numbers together with the job's own progress, such as samples or tokens per second. Idle GPUs lower their clocks on purpose. That is normal too.

### 16. DCGM exporter metrics

The GPU and driver feed NVML. NVML feeds DCGM. The dcgm-exporter publishes the DCGM values as Prometheus metrics. Prometheus scrapes them and evaluates the alert rules. Grafana shows the dashboards, and Alertmanager sends the pages. In Kubernetes, the GPU Operator installs the exporter and adds the pod and namespace labels.

The useful metrics are these. Temperature and clock throttle reasons tell you about heat and power. ECC and Xid counts tell you about memory and driver faults. Profiling counters such as `DCGM_FI_PROF_PIPE_TENSOR_ACTIVE` tell you about real math work. The profiling counters need the DCGM profiling module, and they add a small overhead.

The metric names change between exporter versions. Check the release notes of your version before you change a rule. The 4.9.0 release renamed several defaults and changed some units. A threshold written for the old unit silently means something else after the upgrade.

Run the local checks on a node with `nvidia-smi`, `nvidia-smi dmon` to stream values each second, `nvidia-smi topo -m` for the links between GPUs and NICs, `nvidia-smi -q -d PERFORMANCE` for the throttle reasons, `dmesg -T | grep -i xid` for Xid errors, and `dcgmi diag -r 2` for a health test.

### 17. Prometheus alerts for GPUs

Alert on the things that mean a GPU is failing or wasting money. Those are ECC and Xid errors, temperature and throttling, a GPU that disappears from the node, and idle GPUs that stay allocated. Alert also on exporter or scrape failures. For a service, alert on the SLO signals: latency percentiles, error rate and queue depth.

Do not page on utilization alone, or on high memory use alone. Both fire on healthy jobs. Alert on a fast temperature rise rate, and on missing metric targets.

### 21. Taking a bad GPU node out of service

Cordon the node, so nothing new lands there. Then drain it, so the pods move. In Kubernetes, use `kubectl cordon` and `kubectl drain --ignore-daemonsets`. In Slurm, set the node to drain with a reason. Diagnose the node, repair it or replace the part, and then return it to service with `uncordon` in Kubernetes or `state=resume` in Slurm. Before you drain a node that runs training, make sure each running job has a recent checkpoint.

### How it fails: production failure modes for 6.6

1. Training hangs with every rank at high utilization and no step progress. One rank died, or one never entered a collective. Pair utilization with the step counter. A flat step counter next to a high utilization number is the signature of a hang. Use the per-rank logs to find the rank that stopped.
2. Step time grows while utilization reads 100 percent. The cause is often clock throttling from heat or power, or a data pipeline that cannot keep up. Check the clocks and the throttle reasons, then check the data loader.
3. Inference first-token latency climbs after a rollout. The new version may use more memory, so the queue grows. Check the queue depth, the KV cache usage and the rollout version. Roll back with a canary first.
4. Autoscaling does not react during a traffic spike. The replicas were scaled on CPU or on GPU utilization, which did not rise. Scale on queue depth or on concurrent requests.
5. Dashboards show healthy GPUs, but one node is missing. The exporter on that node is down, and an average silently drops it. Alert on the count of down targets.
6. A Xid 79 appears, and the node stays in service. The GPU fell off the bus, and jobs on it fail. Tier 3 codes mean drain at once.
7. A training job resumes from a checkpoint that is days old. Checkpoints were saved too rarely, or the save failed without an alert. Save at a fixed interval, and confirm the save succeeded.
8. A node is cordoned, but its pods keep running. Cordon only stops new work. Drain is the step that moves the pods.
9. A Slurm node is drained with no reason. Nobody knows why it was taken out of service, and nobody knows when it is safe to return it. Always set a reason with the drain.

### Common mistakes (part 6.6)

- Scaling inference on GPU utilization or CPU use.
- Reading the average, and missing the p99 tail that users feel.
- Treating a training hang as a network problem before checking each rank.
- Restarting only the failed rank instead of the whole job.
- Saving checkpoints too rarely, or never testing that a restore works.
- Adding more GPUs to a job that is limited by data or network.
- Draining a node without a reason, or cordoning it without draining.

### Checkpoint questions for 6.6

<details>
<summary>Q5. A GPU pod is Pending. What do you do?</summary>

Run `kubectl describe pod`, and look for `FailedScheduling`. The cause is one of these: not enough free GPUs, a missing toleration, a node selector mismatch, or a node that shows 0 GPUs. Run `kubectl describe node` and check `nvidia.com/gpu` under Capacity and Allocatable.
</details>

<details>
<summary>Q6. The node shows 0 GPUs. Why?</summary>

The device plugin pod is down, or the driver is not loaded. Run `kubectl -n gpu-operator get pods`, then run `nvidia-smi` on the node. Run `dmesg | grep -i nvrm`. A driver or toolkit version mismatch after an upgrade is also a common cause.
</details>

<details>
<summary>Q9. The GPUs are allocated, but utilization is low. Why?</summary>

Usually the GPU is waiting. The data loading or CPU preprocessing may be slow. The batch may be small. Storage reads may be slow. Or the GPU may be waiting for other GPUs over the network through NCCL. Check `nvidia-smi dmon`, the CPU use, the I/O wait, and the NCCL logs. Allocated does not mean busy.
</details>

<details>
<summary>Q13. A multi-node training job is slow or hangs. What do you check?</summary>

Check these in order. First, are all ranks alive? One dead process hangs the others. Second, run `NCCL_DEBUG=INFO` to see which transport NCCL chose. It may have fallen back to slow TCP. Third, run `nccl-tests` (`all_reduce_perf`) and compare with the expected bandwidth. Fourth, check the link state and speed with `ibstat`, `ibv_devinfo`, `rdma link` and `ethtool`, and look for link flaps and error counters. Fifth, check the topology with `nvidia-smi topo -m`. Sixth, look for a single slow or bad node, and swap it out. Seventh, check the MTU and the PFC and ECN settings on RoCE.
</details>

<details>
<summary>Q36. Inference is slow or failing. How do you triage it?</summary>

A slow first token means a long queue or large prompts, so add replicas. Slow tokens mean the batch is too large or the GPU is throttled, so check the clocks and the temperature. Out of memory means the KV cache or the model is too large, so reduce the context or the concurrency, or quantise the model. Errors only under load mean no autoscaling, a bad replica, or a full queue. Roll back a bad model or config with a canary first.
</details>

<details>
<summary>Q41. What is an Xid error, and how do you triage it?</summary>

An Xid is an error code that the NVIDIA driver prints to `dmesg`. Triage it by number. Tier 1 codes (63, 92, and 45 as a symptom) are self-repair or early ECC warnings, so track the rate. Tier 2 codes (13, 31, 43 and 94) are usually an application or a one-off fault, so restart the job and escalate if it repeats. Tier 3 codes (48 for uncorrectable ECC, 64, and 79 for a GPU that fell off the bus) mean drain the node, run `dcgmi diag -r 3`, and replace the GPU.
</details>

### Console troubleshooting practice

In simple words, each case gives you a symptom, the checks in order, what the output means, and a fix. Work through the checks before you change anything. Look at the wide picture first, then gather evidence. Fix the smallest thing you can. Finally, check that the symptom is gone.

These four cases use the commands and ideas from this chapter. The outputs shown are illustrative. Use them to practice reading, not as a record of a real incident.

#### Case 1: The node reports 7 GPUs, but the server has 8

##### Situation

An alert fires for a training node. The node reports 7 GPUs, and the server has 8. The scheduler has one less GPU than expected. `kubectl describe node` shows `nvidia.com/gpu` at 7.

##### What you check first

1. Run `nvidia-smi -L` to list the GPUs that the driver can see.
2. Run `lspci -Dnn | grep -i nvidia` to list the GPUs that the PCIe bus can see.
3. Run `journalctl -k | grep -i xid` and `dmesg | grep -i xid` to read the Xid codes in the kernel log.
4. Run `kubectl describe node <node> | grep -i nvidia.com/gpu` to compare the scheduler count with the driver count.

##### What the output tells you

If `lspci` lists the card but `nvidia-smi` does not, the driver lost the device. Look for Xid 79, which means the GPU fell off the bus. If `lspci` does not list the card at all, the slot or the hardware is the problem. An Xid 92 or 45 in the log before the drop is an early warning. Use the tier rules from Scenario 19. Tier 3 means stop scheduling on the card.

##### The fix

Cordon and drain the node. Try a PCIe remove and rescan, then run `dcgmi diag -r 3`. If the card does not return, or `lspci` cannot see it, reseat the card or open a repair ticket with the vendor. Keep the logs with the ticket. Do not replace the card before you capture the Xid lines.

#### Case 2: A distributed job hangs with an NCCL timeout

##### Situation

A four-GPU training job aborts with `NCCL operation timed out`. Every rank prints the same timeout trace at the same moment. Someone wants to swap the network cables.

##### What you check first

1. Turn on `NCCL_DEBUG=INFO` with `NCCL_DEBUG_SUBSYS=COLL` for the next run, and collect the per-rank logs.
2. Compare the opCount on each rank.
3. Check the GPU utilization, power and Xid errors on the lagging rank.
4. Check the disk and the batch fetch time on that rank with `df -h /data`.

##### What the output tells you

Ranks 0 to 2 are at opCount 4821. Rank 3 is at opCount 4820, with 2 percent GPU utilization and 78.3 W of power. Its disk is 96 percent full. Its batch fetch takes 47 seconds. Its shard is four times larger than the others. The fast ranks report the timeout, because they waited for Rank 3. The network is not broken.

##### The fix

Free space on the full volume. Rebalance the shards so each rank gets a similar size. Add the opCount spread alert from Scenario 8. Do not raise the timeout to hours, because that only hides the slow rank.

#### Case 3: A fine-tuning job runs slower, with GPU-Util at 100 percent

##### Situation

A fine-tuning job on an H100 node shows 100 percent GPU utilization. Its step time has grown by about 25 percent since yesterday. The job code did not change.

##### What you check first

1. Read the throttle reasons with `nvidia-smi -i 0 -q -d PERFORMANCE`.
2. Read the temperature and the clocks with `nvidia-smi -i 0 -q -d TEMPERATURE,CLOCK`.
3. Check the tensor activity in DCGM, `DCGM_FI_PROF_PIPE_TENSOR_ACTIVE`, against the value from a good day.
4. Check the fan state through the BMC with `ipmitool sdr type Fan`.

##### What the output tells you

If HW Thermal Slowdown is active and the temperature is high, the cause is heat. Compare the fan speeds. A stuck fan at 0 RPM beside its neighbors points to a fan failure. If no throttle reason is active and the tensor activity is low, the cause is in the software. Check the data loader and the batch shape. The utilization number alone did not tell you which case it is.

##### The fix

For heat, check the airflow and the fan. Use a temporary power cap or a clock lock if the node must stay in service, and reset the lock with `sudo nvidia-smi -i 0 -rgc` after the repair. For software, fix the data path first, then the math.

#### Case 4: Inference latency rises after a rollout

##### Situation

An LLM inference service was healthy before a new model version went out. The 99th percentile time to first token has doubled. Some users see errors, and only at peak traffic.

##### What you check first

1. Compare the queue depth and the concurrent requests before and after the rollout.
2. Check the KV cache usage on each replica.
3. Read the GPU clocks and temperature on the replicas that serve the slow requests.
4. Check the version running on each replica, and compare it with the canary.

##### What the output tells you

If the queue grows and the KV cache is full, the new version uses more memory per request, or the batch is too large. If the clocks are low on a hot GPU, the slow tokens come from heat. If only the new version's replicas are slow, the rollout is the cause. Errors that appear only under load point to missing scaling, a bad replica, or a full queue.

##### The fix

Roll back the bad version with a canary first, using `kubectl rollout undo deployment/<name>`. Add replicas if the queue is the limit. Reduce the concurrency or the context length if the KV cache is full. Scale on queue depth, not on CPU or GPU utilization alone.
