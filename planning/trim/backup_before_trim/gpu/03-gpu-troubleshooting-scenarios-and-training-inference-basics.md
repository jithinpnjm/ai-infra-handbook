---
id: "tr-gpu-03"
title: "6.5 GPU troubleshooting scenarios and 6.6 Training, inference and monitoring"
sidebar_label: "6.5 and 6.6 Scenarios and workloads"
sidebar_position: 3
description: "Symptom-based GPU troubleshooting scenarios (slow jobs, out of memory, hangs, NCCL errors, missing GPUs, throttling, ECC and Xid errors, containers that cannot see a GPU), then training, inference, GPU metrics, alerts and the Slurm and Kubernetes views of a GPU job, with console troubleshooting cases."
---

# 6.5 GPU troubleshooting scenarios, training, inference and monitoring

This chapter has two parts. Part 6.5 walks through the GPU failures that come up most often. It groups them by the symptom a user or an alert reports. Each scenario follows the same four steps. You read the situation, you decide what to check first, you read what the output tells you, and then you choose the fix. Part 6.6 explains the workloads behind those failures. Those workloads are training and inference. It also explains the metrics, alerts and views that an SRE uses to watch them.

The chapter is written for the console troubleshooting round of an SRE interview. Each topic is covered in full, so you do not need another book to follow it.

The numbers in this chapter come from constructed incident examples. They teach the order of the checks. They were not measured on a live system. Use them as the shape of a problem, and compare every number with your own baseline before you act on it.

## 6.5 GPU troubleshooting scenarios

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

The scenarios are grouped by symptom. The groups are job slow, out of memory, hang, NCCL errors, GPU missing, throttling, ECC and Xid errors, container cannot see the GPU, and dashboards that look healthy.

### 1. Job slow: which kind of slowdown is it?

#### Basics before you start

In simple words, a slow job is not always a broken GPU. The GPU can be busy and still slow. It can also sit idle while it waits for data. The first question is whether the GPU is doing useful math or waiting for something else.

Two words help here. Compute means the math units inside the GPU. Overhead means work that is not the math, such as copying data or launching small kernels. A kernel is a function that runs on the GPU across many threads at once. The word also means the core of the operating system, so read the context.

A tiny example: a job shows 100 percent GPU utilization. The tensor units are almost idle. The GPU is busy, but the busy time is spent on something other than matrix math.

#### Scenario 1: The clock saw-tooths on a cool GPU

##### Situation

A training job is slow. On the dashboard, the GPU clock swings from 1,980 MHz to 1,200 MHz to 800 MHz and back up, every half second or two. The power swings with it, from about 310 W down to 150 W and back. The temperature is a steady, cool 65 degrees Celsius. Every hardware throttle flag reads inactive. Each rank's step time changes from one step to the next. Because every rank waits for the slowest step in a synchronous job, one jittery card slows the whole job.

Dynamic voltage and frequency scaling (DVFS) is the firmware feature that changes the clock and voltage to save power. A performance state (P-state) is one of the GPU's power levels. P0 is full speed. P2 and P3 are lower levels.

##### What you check first

1. Read the throttle reasons with `nvidia-smi -i 0 -q -d PERFORMANCE`. Confirm that none is active.
2. Sample the SM clock once every half second for about five minutes. Count the distinct values. A small script around nvidia-smi works, and so does `nvidia-smi dmon -s pucvmet -d 1` for a per-second view.
3. Check whether persistence mode is on. Check whether an old script left a clock lock behind.
4. Check the CPU frequency governor on the host.

##### What the output tells you

A clock that moves between P0 and P2 or P3, with no throttle reason active, on a cool GPU, is DVFS reacting to short idle gaps. The gaps come from bursty data loader batches. One value, or two or three values within about 50 MHz, is stable. More than five distinct values means the clock is oscillating. A clock that stays low under load, with no throttle reason, is a leftover clock lock. The same test can become an alert. Fire it when more than three to five unique clock frequencies appear in 30 seconds under a fixed load.

##### The fix

Enable persistence mode with `sudo nvidia-smi -pm 1`. Set the CPU frequency governor for core 0 to performance by writing `performance` to `/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor`. Clear any stale lock with `sudo nvidia-smi -rgc`. Lock the GPU graphics clock to a steady value with `sudo nvidia-smi -i 0 -lgc 1800`. Check the lock after you apply it, because a lock that did not apply looks exactly like no lock at all. If Nsight Systems shows idle input gaps, remove those gaps in the data pipeline as well.

There is no host BIOS switch that turns off GPU DVFS. The firmware manages it. The lock is the practical control.

#### Scenario 2: One GPU's transfers take twice as long

##### Situation

On one node, one GPU's data transfers take about twice as long as its neighbors. Batch copies from host to device stall. Checkpoint writes that go through that card are slow. Nothing in the logs says so loudly. The GPU works, and the job runs. The only symptom is a slow input path.

A riser is the small board that holds a card at a right angle. A retimer is a chip that cleans up the signal on a long link. A link can train down. Training a link means the two ends agree on a speed and a width at start-up. A link that falls back to a slower generation or a narrower width carries less data each second.

##### What you check first

1. Read the kernel log and the replay counter with `dmesg` and `dcgmi dmon -e <PCIE_REPLAY_COUNTER>`. A replay is a retransmission. A high count means the link is retrying packets.
2. Measure host-to-device bandwidth with `bandwidthTest --device 0`. This is a CUDA sample tool, and the test uses a 33,554,432-byte (32 MiB) copy.
3. Compare the negotiated link with its capability with `lspci -s 08:00.0 -vvv | grep -A5 "LnkCap\|LnkSta"`.

##### What the output tells you

| PCIe triage step | Command or check | Healthy baseline or degraded evidence | Remediation and weekly gate |
|---|---|---|---|
| Step 1: Kernel logs and PCIe replays | `dmesg` and `dcgmi dmon -e <PCIE_REPLAY_COUNTER>` | GPUs 1 to 3 show 0 replays. GPU 0 shows 127 replays, a DMAR fault line (`DMAR: DRHD: processing fault logged [DMA Read]`), and `pci_link_speed_mismatch: expected Gen4 x16, got Gen3 x8`. | A high replay count proves link-level retransmission on GPU 0. |
| Step 2: Host-to-device bandwidth | `bandwidthTest --device 0` (33,554,432 bytes = 32 MiB) | PCIe Gen4 x16 is rated at 16 GT/s per lane. Its raw rate is 31.5 GB/s one way and 64 GB/s both ways. A healthy card reaches 20 to 26 GB/s (22.0 GB/s nominal). Gen3 x16 reaches 10 to 12 GB/s. The degraded GPU 0 measures 2.3 GB/s, about 80 to 90 percent slower. | A weekly health gate requires at least 17.6 GB/s (0.80 times 22.0 GB/s). |
| Step 3: Negotiated width and speed | `lspci -s 08:00.0 -vvv \| grep -A5 "LnkCap\|LnkSta"` | `LnkCap` shows Speed 16GT/s (Gen4) and Width x16. `LnkSta` shows Speed 8GT/s (Gen3) and Width x8, which means down-trained. It can also show 5GT/s and Width x1. | Retrain the link with `echo 1 > /sys/bus/pci/devices/0000:08:00.0/remove && sleep 3 && echo 1 > /sys/bus/pci/rescan`. If retraining fails, reseat the riser. |

The replay counter says the signal is marginal. The bandwidth test turns that into a number you can compare with a healthy card. The `lspci` status shows what the link actually negotiated. A status lower than the capability is direct proof of down-training.

##### The fix

Drain the node first. After the drain, you can often recover full Gen4 x16 speed without a reboot. Remove the PCIe device node in sysfs and trigger a bus rescan, using the command in step 3. Then check the negotiated link state with `lspci -vvv` and the throughput with `bandwidthTest`. Return the node to scheduling only after both checks pass. If the link does not retrain, reseat the riser and run the same three checks again.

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

#### Scenario 5: Profiling makes the job look slower

##### Situation

A job runs at 500 samples per second with no profiler attached. It drops to 450 samples per second while someone polls nvidia-smi in a one-second loop. It drops to 250 samples per second under `nsys profile`. Someone concludes that a code change made the job slower.

##### What you check first

Measure the steady-state rate with the cheapest tool that answers the question. Time the steps with `time.perf_counter()` or `torch.cuda.Event`. Then measure each tool's overhead against the same baseline.

##### What the output tells you

Heavy tracing changes CPU and GPU scheduling, and it can hide the real bottleneck. This effect is called a profiler Heisenbug. A heisenbug is a problem that changes when you observe it. Polling nvidia-smi in a tight loop also costs CPU time and driver calls. In the example, the overhead ranges from 10 percent for a polling loop to 50 percent for a full trace.

Rank the tools by overhead, from lowest to highest. Start with `time.perf_counter()`, which costs under 1 percent. Then DCGM, then nvidia-smi polling, then Nsight Systems, then heavyweight CPU tools.

##### The fix

Measure throughput with zero-overhead timers. Quantify each tool's overhead, and keep it under about 10 percent. Limit Nsight Systems to short captures of 60 to 100 steps. Do not compare a profiled run with an unprofiled run as if they were the same test.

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

#### Scenario 7: Memory total is slightly below the nameplate

##### Situation

An A100-SXM4-80GB node is supposed to have 81,920 MiB per card. One card reports a little less. Jobs that need the full card either fail a pre-flight check or run out of memory early.

##### What you check first

1. Query the ECC state with `nvidia-smi -i 0 -q -d ECC`.
2. Query the page retirement state with `nvidia-smi -i 0 -q -d PAGE_RETIREMENT`.

##### What the output tells you

The example shows 142 aggregate single-bit errors and 3 aggregate double-bit errors. The page retirement section shows 12 single-bit retired pages and 2 double-bit retired pages, which is 14 pages in total. It also shows `Pending Page Blacklist: Yes`. Retired pages are memory pages that the driver removed from use. Each one lowers the total capacity that the card reports.

##### The fix

Reject any A100-SXM4-80GB where `memory.total` is below 81,820 MiB. That number is 81,920 minus 100. Add an alert that fires when memory total stays under 95 percent of the expected bytes for 10 minutes. If the retired pages keep growing, plan the card for replacement through the vendor process.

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

#### Scenario 9: A slow collective that times out after 16 minutes

##### Situation

The latency of one GPU's AllReduce climbs in steps for 15 minutes. Then the job hits the 300-second timeout. The team loses the full wait time before anyone acts.

##### What you check first

Plot AllReduce latency per GPU over time. Compare each GPU with the fleet baseline.

##### What the output tells you

The example latency goes from a 12 ms baseline at 10:00, to 30 ms at 10:05, to 100 ms at 10:10, to 125 ms at 10:15, and then the timeout. The climb starts long before the failure. That is the signal to act early.

##### The fix

Alert when the ratio of the highest latency to the lowest is above 2.5 for one minute. In the example, that alert fires at 10:06. A restart on the seven healthy GPUs can begin by 10:08. That saves about 8 minutes. The full timeout would have wasted 16 minutes.

### 4. NCCL errors

#### Basics before you start

In simple words, NCCL is the library that moves data between GPUs during training. It uses NVLink inside one server, and the network between servers. NVLink is a fast link between GPUs in the same server. NVSwitch is the chip that connects several NVLinks. A link can degrade, which means it runs slower than rated. A link can fail completely.

A tiny example: GPU 2 is ten times slower than the others before a collective even starts. That is a local problem on GPU 2. NCCL has to wait for it.

#### Scenario 10: One GPU is ten times slower before the collective

##### Situation

Each GPU times its own work right before an all-reduce. The four times are 125.3 ms, 126.1 ms, 1250.5 ms and 124.8 ms. The job is slow, and the NCCL logs show nothing clear.

##### What you check first

1. Time each GPU before the collective, after a synchronize call.
2. Run `all_reduce_perf` from nccl-tests on two-GPU subsets. Use `CUDA_VISIBLE_DEVICES=0,1`, then `0,2`, then `0,3`.
3. Check the NVLink state with `nvidia-smi nvlink --status`.

##### What the output tells you

GPU 2 takes 1,250.5 divided by 124.8, which is 10.02 times longer than the fastest GPU. The alert gate is a ratio above 1.2, so this is far past the gate. In the two-GPU runs, the pair that includes GPU 0 is slow. The status shows `GPU 0 Link 3: DEGRADED (5 GB/sec)` and `GPU 2 Link 0: FAILED (0 Mbps)`. On A100 the NVLink 3 rate is 25 GB/s per link, with 12 links, which gives about 600 GB/s in total. A link under 20 GB/s is a warning sign.

##### The fix

Isolate the bad pair with the two-GPU subset runs. Drain the node and open a hardware ticket for the link. Until the repair is done, the job runs at the speed of the slow path. Traffic that must cross a degraded link slows the whole collective.

### 5. GPU missing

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

#### Scenario 12: A kernel patch breaks nvidia-smi across a batch

##### Situation

After a routine kernel errata reboot, nvidia-smi fails with `Driver/library version mismatch` on every patched node. The batch looks like a fleet-wide hardware problem.

##### What you check first

1. Read the DKMS state with `dkms status`. DKMS rebuilds kernel modules for each kernel.
2. Read the patch pipeline log, and check the order of its steps.

##### What the output tells you

The `nvidia` module is registered only for the previous kernel. The patch pipeline rebooted the node before DKMS rebuilt the module. The new kernel boots with no driver for the GPU. This is a sequencing problem, not a hardware problem.

##### The fix

Hold the remaining patch waves. Run `dkms autoinstall` against the running kernel, so nvidia-smi recovers without another reboot. Then gate the kernel upgrade and the DKMS rebuild as one atomic step, so the reboot cannot happen before the rebuild finishes.

#### Scenario 13: A health agent fails permanently after a reboot

##### Situation

After a reboot, `gpu-health-agent.service` shows `Active: failed`, and its start limit is used up. A manual restart works.

##### What you check first

1. Read this boot's logs for the unit with `journalctl -u gpu-health-agent -b`.
2. Read the start order with `systemd-analyze critical-chain`.

##### What the output tells you

The log shows an NVML initialization failure before `nvidia-persistenced.service` started. The critical chain shows that the health agent unit has no `After=` line for the persistence service. The agent tried to talk to the driver before the persistence service had prepared it. It hit its restart limit and stayed failed.

##### The fix

Clear the failed state and restart the agent with `systemctl reset-failed && systemctl restart gpu-health-agent`. Then add `After=nvidia-persistenced.service` and `Requires=nvidia-persistenced.service` to the unit file. The order is then explicit, and the next reboot does not depend on luck.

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

#### Scenario 15: The GPU temperature climbs faster than normal

##### Situation

A training job started at 06:00 on a node with a failing fan bearing. The temperature drifted up, but no alert fired. The static 85 degrees Celsius alert fired at 08:15, when the card was already throttling. Swapping the fan module took 20 minutes.

A static threshold misses a slow fault. The early sign is the rate of change. The temperature rises faster than normal during the first 30 to 60 seconds of load. That rate is the derivative of the temperature over time.

##### What you check first

1. Read the chassis fan speeds through the BMC with `ipmitool sdr type Fan`. Data center GPUs such as the SXM modules and passively cooled PCIe cards have no GPU fan, so nvidia-smi reports N/A for fan speed. Their cooling comes from chassis fans.
2. Compare the temperature rise rate with the healthy baseline on the same kind of node.
3. Run a short synthetic burn test to measure the rise.

##### What the output tells you

| Cooling and fan scenario | Telemetry or BMC observation | Temperature rise rate (degrees per second) | Triage and prevention rule |
|---|---|---|---|
| Healthy cooling baseline | Fans at 70 to 90 percent (FAN2 at 8,400 RPM, FAN3 at 8,350 RPM). Temperature levels off under 80 degrees. | About 0.05 degrees per second (0.05 to 0.10). | Normal operation. |
| Stuck fan or degraded thermal interface | `ipmitool sdr type Fan` shows FAN1 at 0 RPM, or fan speed at 0 percent above 50 degrees. Temperature climbs from 55 to 70 degrees in 60 seconds. | About 0.25 degrees per second (0.20 to 0.30, continuous). | Diagnose `FAN_STUCK_AT_0_RPM` or a degraded thermal interface. Replace the hot-swap chassis fan or send the module for repair. |
| Severe cooling failure on a 30-second burn | Temperature climbs from 55 degrees (0 s) to 65 degrees (10 s), 75 degrees (20 s) and 83 degrees (30 s). | (83 minus 55) divided by 30, which is 0.93 degrees per second. | Stop the workload at once, before the card reaches 87 degrees. |
| Fan failure postmortem | The job starts at 06:00 with a drift of 0.05 degrees per minute. The static 85 degrees alert fires at 08:15, which is 135 minutes later (2 hours 15 minutes of detection delay). The fan swap takes 20 minutes, from 08:15 to 08:35. | 155 minutes, or 2 hours 35 minutes, of compute wasted. | Alert on `deriv(gpu_temp[1m]) > 0.15` for 10 minutes. Run a weekly 30-second synthetic burn check. |

Read the rows as a ladder of rates. The healthy row is the baseline. The stuck fan row is several times the baseline, and it keeps rising while the load stays on. The severe row is a reason to stop the workload. The postmortem row shows the cost of a static alert.

##### The fix

Replace the failed fan module, or send the card for repair through the vendor process. Add the derivative alert and the weekly burn test. Both are cheap compared with a day of lost cluster time.

#### Scenario 16: The node is cool, but it slows in short dips

##### Situation

A node runs cool. The fans are fine. Its GPUs slow down in short, sharp dips. The dips line up with the moments when all eight GPUs start heavy work at the same time.

##### What you check first

1. Read the power sensors and the event log through the BMC with `ipmitool sensor list` and `ipmitool sel list`.
2. Read the power limits with `nvidia-smi -q -d POWER,PERFORMANCE`. Compare each card's limit with the others.
3. Read the power supply rating with `dmidecode --type 39`.
4. Check that total PSU power has at least 30 percent headroom above peak GPU draw.

##### What the output tells you

When all eight GPUs move from an idle network barrier into heavy Tensor Core work, node power jumps by several kilowatts in milliseconds. A barrier is a point where every GPU waits for the others before the next phase. A Tensor Core is the unit that does matrix math fast. If the power supply is too small, or a 12-volt auxiliary rail sags under the spike, the GPU asserts a hardware power brake. It also drops its enforced power limit.

The example shows the limit drop from 300 W to 200 W, a draw of 198 W, and GPU 1 at 145 W (about 48 percent of 300 W) while GPUs 0, 2 and 3 draw 280 to 300 W. The sensors show `PSU1_INPUT_VOLT` at 209.0 V and `PSU2_INPUT_VOLT` at 211.0 V. The nominal 12-volt rail is 12.0 V plus or minus 0.5 V, so 11.5 to 12.5 V is the normal band. The example shows `GPU_AUX_12V` at 10.8 V, which is under the 11.4 V warning line. That reading proves a 12-volt sag under peak load.

The sizing rule is GPU count times watts per GPU times 1.3. For four 300 W A100 GPUs, that gives 1,200 W times 1.3, which is 1,560 W. A 1,500 W supply is too small.

| Power and PSU metric | Formula or sensor reading | Diagnostic numbers | Remediation and sizing rule |
|---|---|---|---|
| Enforced power limit and per-GPU drop | `nvidia-smi -q -d POWER,PERFORMANCE` | The limit drops from 300 W to 200 W. GPU 1 falls to 145 W while the others draw 280 to 300 W. | Check the brake and power-cap flags. Balance the power cables across the PSU rails. |
| BMC AC input and 12-volt auxiliary rail sag | `ipmitool sensor list` | Input voltages 209.0 V and 211.0 V. `GPU_AUX_12V` at 10.8 V, under the 11.4 V warning line. | A 10.8 V reading under 11.4 V proves a sag under peak load. |
| PSU capacity sizing with 30 percent headroom | `Min_PSU = N_gpus * TDP * 1.3` | Four 300 W GPUs need at least 1,560 W. A 1,500 W supply is undersized. | Keep node GPU power at or under 80 percent of the PSU rating. The example is 1,200 W, which means capping each GPU near 280 W with `nvidia-smi -pl 280`. Or install a 2,000 to 3,000 W supply. |

The three rows answer three questions in order. Is a GPU held back by a limit or a brake? Did the voltage at the board stay in its band? Was the node sized for its load at all? Keep the order, so you do not reach for a bigger supply when a cap would have solved the problem.

##### The fix

Balance the cables across the rails. Cap the GPUs to the power budget as a temporary step. Plan a higher-wattage supply if the sizing check fails.

#### Scenario 17: Clocks oscillate on a cool, idle-looking GPU

This case is the same clock pattern as Scenario 1. It is listed again here because the throttle view and the clock view meet in the same place. Use Scenario 1 for the checks and the fix.

### 7. ECC and Xid errors

#### Basics before you start

In simple words, ECC is memory that corrects its own small errors. A single-bit error is fixed on the spot. A double-bit error cannot be fixed, so the data may already be wrong. An Xid is a numbered error code that the driver writes to the kernel log. You can read the log with `dmesg`.

Triage by the number, not by the message text. The message wording can change between driver releases. The number stays the same.

A tiny example: a log line that reads `NVRM: Xid (PCI:...): 48` is an uncorrectable memory error. Its number tells you the tier and the action.

#### Scenario 18: An ECC storm

##### Situation

A training run on GPU 0 shows its single-bit error rate climb. At 15:00 the rate is 1 error per hour. By 15:30 it is 100 errors per hour. By 16:15 it is 400 errors per hour. Validation accuracy drops from 92 percent to 85 percent. A person stops the job at 16:20.

Single-bit errors are fixed in hardware, so the job still looks fine on the surface. The danger is the rate. Each step up makes the next uncorrectable error more likely.

##### What you check first

1. Read the ECC counters for the card, with the volatile and aggregate counts.
2. Compute the error rate per hour over a fixed window.
3. Check whether the row remapper has already absorbed the bad rows.

##### What the output tells you

| ECC storm timeline and policy tier | Observed error count and window | Computed hourly rate | Automated operational action |
|---|---|---|---|
| 15:00 baseline (safe, under 1 per hour) | 1 error in 1 hour, with 92 percent validation accuracy | 1 error per hour, a normal background rate | Log and monitor. Do not interrupt training. |
| Warning tier (1 to 10 per hour) | 1 to 10 errors in 1 hour | 1 to 10 errors per hour | Schedule preventive maintenance and start a 600-second (10 minute) escalation timer. |
| 15:30 escalation (critical) | 50 errors in 30 minutes. The same count is 50 errors in 10 minutes, or 5 per minute. A rise from 1 to 35 across four samples is 34 per minute. | 100 errors per hour. The 10-minute case is 300 per hour, and the 34-per-minute case is 2,040 per hour. The example bad address is `0x12345678`, found by `cuda_memtest`. | Stop the job automatically, checkpoint on the healthy ranks, and drain the GPU at once. This is 45 minutes before accuracy starts to fall. |
| 16:00 to 16:20 unmitigated | 500 errors at 16:00, which is 300 per hour. 600 or more at 16:15, which is 400 per hour. | Validation accuracy falls from 92 to 85 percent. A person stops the job at 16:20. | Shows why waiting for accuracy to fall wastes compute. |

The baseline row is normal background noise. The warning row calls for maintenance and a timer. The escalation row is where the rule should stop the job. The last row shows what happens without the rule.

The source gives two numbers for the stop point. The tier table uses more than 10 per hour. The timeline and the rule use 100 per hour. Pick one number for your runbook and write down why.

##### The fix

Stop the job automatically at the escalation tier. Checkpoint on the healthy ranks, and drain the GPU. User software cannot move work away from a bad physical memory address. If the row remapper does not absorb the errors, the card must go to repair. A person then reviews the decision about the GPU.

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

#### Scenario 21: The GPU exporter runs, but it shows no GPU metrics

##### Situation

After hardening the operating system, the DCGM exporter runs with no errors in its logs. Its metrics stay blank.

##### What you check first

1. Check the exporter's logs for read errors.
2. Read the audit log for denials with `ausearch -m avc -ts recent`.
3. Explain any denial with `audit2why`.

##### What the output tells you

The logs show no application error. The audit log shows SELinux access-vector denials on the GPU device nodes. SELinux is the Linux security layer that enforces labels on files and devices. The hardening baseline has no label that lets the exporter read those nodes. Enforcing mode denies the reads silently.

##### The fix

Install a supplemental SELinux policy module that allows the exporter to read the GPU device nodes. Do not turn enforcement off across the fleet. Verify that the metrics return and the audit log is quiet.

### 9. Dashboards that look healthy

#### Basics before you start

In simple words, a dashboard can be green and still wrong. A panel can show the last value it saw, long after the source died. An average can hide the one node that is missing. A check that exits with code 0 can hide a crash inside it. Code 0 means success to the scheduler.

A tiny example: the fleet average of GPU utilization looks normal. One node's exporter has been down for four hours. The average silently skipped that node.

#### Scenario 22: The stale green panel and the masked fleet average

##### Situation

Grafana GPU panels stay green for four to six hours. Or the fleet-wide average of GPU utilization looks normal, but one node has no data at all.

##### What you check first

Query the Prometheus targets API at `http://prometheus:9090/api/v1/targets`. Check each target's health and the time of its last scrape. Check the `up` metric for the exporter job.

##### What the output tells you

The target shows `health: "down"` with a last scrape four to six hours ago. The `up{job="dcgm-exporter"} == 0` check confirms it. The average function silently drops dead targets, so the average still looks clean.

##### The fix

Alert on `count(up{job="dcgm-exporter"} == 0) > 0`, on the sample age (`timestamp(up) - time()`), and on `absent_over_time()`. Never alert on fleet averages alone.

#### Scenario 23: The Slurm health check that always says healthy

##### Situation

Slurm marks every node as idle or allocated, with no reason, even though active Xid faults exist.

##### What you check first

1. Run the health check script directly with `--verbose`, outside the wrapper.
2. Check the virtual environment with `pip check`.

##### What the output tells you

Running the script directly shows a `ModuleNotFoundError`. A wrapper caught the error and exited with code 0. That code means success, so Slurm trusted the node. A package update broke an import in the check's virtual environment.

##### The fix

Pin the virtual environment and verify it with `pip check`. Make the script fail closed by exiting with code 1 on any unhandled exception. Test the check directly before you trust its exit code.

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

### Interview angles (part 6.5)

- "A user says the GPU is broken. What do you ask first?" Ask for the exact error, the node, the job and the time. Then compare the failing GPU with a healthy neighbor.
- "nvidia-smi shows 0 MiB on one GPU. Walk me through it." Check MIG mode and instances first, then the driver and library versions, then the process list.
- "How do you tell thermal throttling from a power cap?" Read the throttle flags. Do not infer the cause from the clock or power numbers.
- "An NCCL job times out. Is the network at fault?" Usually no. Find the rank whose opCount is behind, and check that rank's GPU and data path.
- "Why is GPU utilization a poor alert?" It counts whether any kernel ran, not how much work was done. Pair it with progress and with tensor activity.
- "What is an Xid, and what do you do with tier 3 codes?" An Xid is a driver error code. Tier 3 means drain the GPU and stop scheduling on it.

### Exercises for 6.5

1. Triage for zero GPU memory, zombie contexts, DKMS and Enroot. Why does GPU 0 report zero memory while GPU 1 reports full capacity on an A100 node in Scenario 11? Write the two commands that fix it. How do you clear the dead OS PID that holds memory in a zombie context? How do you fix the DKMS kernel-patch break and the missing Enroot hook from Scenarios 12 and 20?
2. Thermal throttling versus power limiting and fan rise-rate math. Using the H100 thermal slowdown numbers in Scenario 14, what is the percentage clock reduction? Why is `nvidia-smi -q -d PERFORMANCE` required to separate thermal from power limiting? Calculate the temperature rise rate in degrees per second for the 60-second and 30-second tests in Scenario 15, against the healthy baseline. State the detection delay, the repair time and the total wasted time from the fan postmortem. Which Prometheus derivative alert rule applies?
3. PSU sizing, 12-volt sag and DVFS clock locks. For the four-GPU A100 node in Scenario 16, what is the minimum PSU capacity at 30 percent headroom? What is the safe 80 percent node power budget for the existing PSU? Why does the 10.8 V reading on the 12-volt auxiliary rail trigger a brownout warning? How do you stabilize clocks when firmware DVFS oscillates at a flat 65 degrees, as in Scenario 1?
4. PCIe down-training and NCCL straggler hunt. Using the PCIe Gen4 x16 baseline in Scenario 2, what is the 80 percent weekly warning threshold? Write the sysfs PCIe retrain commands. How do the per-rank operation counts in Scenario 8 show that Rank 3 is starved for data? How do the GPU utilization, the batch fetch time and the shard sizes support that conclusion?
5. Pre-collective straggler timing, NVLink 3 bandwidth and ECC storm thresholds. Using the four pre-collective times in Scenario 10, what is the max-to-min straggler ratio? How does it compare with the alert threshold? What are the healthy and warning bandwidths per link on A100 NVLink 3? Finally, what are the hourly ECC rates for the three error windows in Scenario 18, measured against the automated stop thresholds?
6. Cross-layer diagnosis, profiler Heisenbugs and dashboards that lie. How do you rank simultaneous ECC or Xid, thermal throttle and NCCL hang signals by priority? What are the percentage shares of CPU data load, network all-reduce and combined GPU compute in the 750.00 ms step of Scenario 3? What is the percentage overhead of nvidia-smi polling and of nsys in Scenario 5?

### Hands-on lab for 6.5

This lab runs on any Linux machine or a GPU virtual machine with Python 3.10 or later. It uses only the Python standard library. No GPU is needed, because the lab checks the decision logic against fixed inputs. The hardware commands in the section above need a real GPU node, and this lab does not run them.

The lab feeds fixed bitmasks, memory figures, temperatures, ECC rates and Xid codes into the diagnostic logic. It then compares each answer with the expected one. Because the inputs are fixed, the output is the same on every machine. A failing line sends you back to the matching scenario.

```bash
python3 gpu_troubleshooting_scenarios_lab.py
```

The expected output for the full lab is shown below. The script file is kept with the older GPU code files, so copy it from there.

```text
=== GPU Troubleshooting Scenarios Lab ===
  [PASS] Missing GPU Memory: A100-SXM4-80GB nameplate == 81,920 MiB; pre-flight check rejects < 81,820 MiB (81,920 - 100 MiB); zombie PID 48213 holds 71,234 MiB
  [PASS] Driver/library mismatch: Userspace libnvidia-ml.so.545.23.08 vs kernel module 550.90.07 fails NVML init
  [PASS] Thermal Throttling & Rise Rate: 1,980 -> 1,833 MHz is a 7.42% (~7%) clock reduction; 55 -> 70C in 60s == 0.25 C/sec (vs 0.05 C/sec normal)
  [PASS] Fan Failure: Fan=0% at >50C diagnoses FAN_STUCK_AT_0_RPM; gpu-burn 55 -> 83C in 30s == 0.93 C/sec; >87C triggers immediate shutdown
  [PASS] Fan Postmortem: 06:00 start -> 08:15 alert (135 min = 2h 15m detection latency) + 20m replacement (08:15 -> 08:35) == 155 min (2h 35m) wasted; deriv(gpu_temp[1m]) > 0.15 C/s
  [PASS] PSU Capacity & Brownout: 4 x 300W A100 * 1.3 headroom == 1,560 W min PSU (1,500 W PSU is undersized; 0.8 * 1,500 == 1,200 W node cap)
  [PASS] 12V Rail Voltage Sag & GPU 1 Power Drop: GPU_AUX_12V = 10.8 V < 11.4 V threshold (nominal 12.0 V +- 0.5 V); GPU 1 at 145 W vs 300 W (48.3%)
  [PASS] DVFS Clock Oscillation: Clocks drop 1,980 -> 1,200 -> 800 MHz (310W -> 150W) at flat 65C (P0 -> P2/P3, 405 MHz mem); locked via nvidia-smi -lgc 1800
  [PASS] PCIe Down-Training: Gen4 x16 raw 31.5 GB/s (64 GB/s bidir) achieves 20-26 GB/s on 33,554,432 B (weekly gate >= 17.6 GB/s = 0.8 * 22.0); Gen3 x8 drops to 2.3 GB/s with 127 PCIe replays
  [PASS] NCCL Straggler Hunt: Ranks 0-2 at opCount 4821 (count 268,435,456) while Rank 3 lags at opCount 4820 (2% util, 78.3W, 47.31s fetch, 480G/500G = 96% full)
  [PASS] Uneven Data Sharding: shard-3 (187 GB) vs shard-0 (41 GB) == 4.56x (~4.5x) imbalance -> UPSTREAM_DATA_PIPELINE_STARVATION_UNEVEN_SHARD
  [PASS] Multi-GPU Straggler Timing & NVLink 3: [125.3, 126.1, 1250.5, 124.8] ms has max/min ratio == 10.02x (> 1.2x alert); A100 NVLink 3 == 25 GB/s per link (warn < 20 GB/s, degraded = 5 GB/s)
  [PASS] AllReduce Latency Escalation: 12 ms baseline -> 30 ms (2.5x alert threshold) -> 100 ms -> 125 ms (10.42x) -> 300s timeout (16 min wasted vs 8 min with preemption)
  [PASS] ECC Storm Math: 50 errors/10min == 300/hr (5/min); 34 errors/min (1->35) == 2,040/hr; 50 errors/30min == 100/hr (>10/hr stop threshold before 92%->85% accuracy drop)
  [PASS] 7-Stage Cross-Layer Timing Breakdown (750.00 ms, 718.00 ms sum, 108.00 ms GPU): data_load_cpu=450 ms (60.0%), allreduce=150 ms (20.0%), backward=60 ms (8.0%), forward=30 ms (4.0%), pcie=10 ms (1.3%), opt=10 ms (1.3%), loss=8 ms (1.1%)
  [PASS] Profiler Heisenbug Overhead: 500 samples/s (no profiler) -> 450 samples/s with nvidia-smi loop (-10.0%) -> 250 samples/s with nsys (-50.0%); 800 -> 400 samples/s (-50.0%)
  [PASS] Utilization Lie & Memory Lie: 100% nvidia-smi util at 50 kernels/sec (vs 1,000+ expected) yields 200 vs 1,000 samples/sec; 35 GB / 40 GB reserved vs 10 GB live allocated (25 GB cached)
  [PASS] Multi-Failure Evidence Priority: 1. Data Integrity (Xid 48/95/64 & ECC) > 2. Hardware Performance Cause (Throttle bitmask) > 3. Downstream Symptom (NCCL hang)
  [PASS] Rejects non-positive window_sec in thermal/fan analyzer
  [PASS] Rejects fan_speed_pct > 100 in thermal/fan analyzer
  [PASS] Rejects non-positive num_gpus in PSU calculator
  [PASS] Rejects empty rank_op_counts in NCCL straggler analyzer
  [PASS] Rejects non-positive reported_total_ms in cross-layer analyzer
  [PASS] BMC Chassis Fan RPM check: FAN1=0 RPM (stuck) vs FAN2=8,400 RPM and FAN3=8,350 RPM
  [PASS] PSU input voltage and power cap: PSU1_INPUT_VOLT=209.0V, PSU2_INPUT_VOLT=211.0V, power cap 300W -> 200W (198W draw) or 280W

Summary: 25 passed, 0 failed (total 25)
```

### Checkpoint questions for 6.5 (20)

<details>
<summary>1. When nvidia-smi reports 0 MiB total memory on GPU 0 and 81,920 MiB on GPU 1 of the same node, what does the peer comparison immediately rule out, and what is the primary root cause?</summary>

Because GPU 1 on the same host reports its full 81,920 MiB capacity, a node-wide driver installation failure is ruled out right away. The primary root cause on GPU 0 is MIG mode enabled with zero GPU Instances created. When `nvidia-smi mig -lgi` returns nothing, no memory can be allocated on the parent device.
</details>

<details>
<summary>2. How do you identify and clear a zombie CUDA context that holds 71,234 MiB of GPU memory with no visible OS process?</summary>

Query the compute applications with nvidia-smi to find the PID that holds 71,234 MiB. Check with `ps` that the OS process has exited without releasing its GPU context. Drain the node first. Then reclaim the memory with `sudo fuser -k /dev/nvidia0` or `sudo nvidia-smi --gpu-reset -i 0`.
</details>

<details>
<summary>3. Why does a routine kernel patch cause nvidia-smi to fail across an entire maintenance batch, and how do you fix it without another reboot?</summary>

The patching pipeline updated the Linux kernel and rebooted before DKMS rebuilt the `nvidia.ko` module for the new kernel headers. `dkms status` shows the module registered only for the previous kernel. Running `dkms autoinstall` builds and loads the module for the running kernel, so no second reboot is needed.
</details>

<details>
<summary>4. Why can Kubernetes GPU pods work normally on a node while Slurm container jobs report no devices found?</summary>

Kubernetes uses the NVIDIA Container Toolkit or the CDI path. Slurm with Pyxis and Enroot relies on `/etc/enroot/hooks.d/*nvidia*` to map the driver libraries and device nodes into the rootless container. If that hook file is missing after a node image update, the GPU variables are unset inside the Enroot containers.
</details>

<details>
<summary>5. Why can't temperature, clock and power readings distinguish thermal throttling from power limiting on their own?</summary>

Lowering the clock reduces dynamic power draw, whatever the reason for the drop. To prove whether heat or power triggered the reduction, read the throttle reason flags with `nvidia-smi -i 0 -q -d PERFORMANCE` and the DCGM field `DCGM_FI_DEV_CLOCK_THROTTLE_REASONS`.
</details>

<details>
<summary>6. Why does the fan speed query return N/A on H100 SXM5, H100 PCIe and L40S GPUs, and how do you inspect their cooling fans?</summary>

Data center HGX and DGX SXM modules and passively cooled server PCIe cards have no fan on the GPU. Their airflow comes from server chassis fans, which the BMC controls. Query the chassis fan speeds through IPMI or Redfish with `ipmitool sdr type Fan`, and look for a fan stuck at 0 RPM.
</details>

<details>
<summary>7. Contrast a healthy GPU temperature rise rate under load with a stuck-fan rise rate, and state the Prometheus alert rule from the fan postmortem.</summary>

A healthy GPU rises at about 0.05 degrees per second and levels off below 80 degrees. A GPU with a failed fan or a degraded thermal interface rises at 0.20 to 0.30 degrees per second over 60 seconds, or 0.93 degrees per second in a 30-second burn test. Alert early when `deriv(gpu_temp[1m]) > 0.15` holds for 10 minutes.
</details>

<details>
<summary>8. How do you size PSU capacity for four 300 W A100 GPUs, and what auxiliary voltage reading confirms a PSU brownout sag?</summary>

Include 30 percent PSU headroom. Four 300 W GPUs need at least 1,560 W of PSU capacity. Cap the total node GPU power at 80 percent of the PSU capacity. On the 12-volt auxiliary rail, a sensor reading under 11.4 V, such as 10.8 V, confirms a voltage sag under peak Tensor Core load.
</details>

<details>
<summary>9. When GPU clocks oscillate between 1,980 MHz and 800 MHz at a cool 65 degrees with zero active throttle reasons, what is happening and how do you fix it?</summary>

Short idle gaps between bursty data loader batches let firmware DVFS drop the GPU from state P0 into the lower power states P2 or P3. Enable persistence mode, set the host CPU governor to `performance`, and lock the graphics clock with `sudo nvidia-smi -i 0 -lgc 1800`.
</details>

<details>
<summary>10. What throughput and lspci fields indicate PCIe Gen4 x16 down-training, and how do you retrain the link without rebooting?</summary>

Healthy PCIe Gen4 x16 delivers 20 to 26 GB/s in `bandwidthTest`, with a weekly gate of 17.6 GB/s. Measuring 2.3 GB/s with 127 PCIe replays, while `lspci -vvv` shows Gen3 x8 in `LnkSta`, confirms the link is degraded. Drain the node, then remove the PCIe device node and trigger a sysfs bus rescan to retrain the link without a reboot.
</details>

<details>
<summary>11. How do you use NCCL debug logs or RAS in NCCL 2.24+ to distinguish a starved straggler rank from an application-level collective deadlock?</summary>

In a starved straggler case, most ranks converge on the latest operation count, such as 4821, while one rank lags at 4820. In an application deadlock caused by a divergent branch, the ranks freeze permanently at different, non-converging operation counts, because different ranks called different sequences of collectives.
</details>

<details>
<summary>12. In the NCCL timeout incident, why was Rank 3 stuck at operation 4820 with 2 percent GPU utilization, and what was the underlying storage cause?</summary>

Rank 3's GPU was healthy, with zero Xids and 78.3 W of power draw. It waited 47.31 seconds for the data loader. Its local `/data` volume was 96 percent full because the dataset was sharded unevenly. Rank 3's shard was 187 GB, against 41 GB on Rank 0, which is 4.56 times larger.
</details>

<details>
<summary>13. Why must per-rank iteration timers be placed before dist.all_reduce, and how do you localize a slow GPU using nccl-tests?</summary>

`dist.all_reduce` synchronizes all ranks. A timer placed after it includes the time the fast ranks spent waiting for the straggler, so every rank looks equally slow. Synchronizing and timing before the collective exposes the 10.02 times straggler ratio on GPU 2. Run `all_reduce_perf` on 2-GPU subsets, and check `nvidia-smi nvlink --status` to find a degraded or failed link.
</details>

<details>
<summary>14. In the ECC storm postmortem, at what timestamp and error rate should automated monitoring have stopped the job, before accuracy dropped from 92 percent to 85 percent?</summary>

Monitoring should have stopped the job at 15:30, when 50 errors had built up in 30 minutes. That is a rate of 100 errors per hour. The threshold fired 45 minutes before validation accuracy dropped from 92 to 85 percent at 16:15. The policy logs under 1 error per hour as normal, schedules maintenance at 1 to 10 per hour, and drains the GPU above the critical level.
</details>

<details>
<summary>15. When a GPU shows ECC or Xid errors, thermal throttling and NCCL hangs at the same time, in what priority order must you evaluate the evidence, and why?</summary>

First, evaluate data integrity, which covers uncorrectable ECC and the tier 3 Xid codes. Memory corruption spoils outputs, so it requires an immediate node drain whatever else is true. Second, evaluate the hardware performance cause, using the throttle flags and the temperature. They explain why one rank slowed down physically. Third, evaluate the downstream symptom, the NCCL operation lag. It is the result of the slow or dead rank.
</details>

<details>
<summary>16. Walk through the 7-stage synchronous iteration breakdown (750.00 ms total), and explain why optimizing GPU kernels would be wasted effort on that workload.</summary>

In the 750.00 ms iteration, CPU data loading takes 450.00 ms, or 60.0 percent. Network all-reduce takes 150.00 ms, or 20.0 percent. All four GPU compute stages together take 108.00 ms, or 14.4 percent. The PCIe copy takes another 10.00 ms. Even a kernel that runs twice as fast would save less than 8 percent of the step time, while 60 percent sits in CPU data loading.
</details>

<details>
<summary>17. How can nvidia-smi report 100 percent GPU utilization while the actual throughput is only 200 samples per second instead of 1,000?</summary>

Both nvidia-smi and the PyTorch utilization query report the share of sampling intervals in which any work was active on the GPU. That number stays near 100 percent, even when the GPU is idle 90 percent of the time. The CPU launches only 50 kernels per second, where 1,000 or more are needed, so the GPU waits between launches. CUDA Graphs remove the CPU launch gap.
</details>

<details>
<summary>18. What is a profiler Heisenbug, what overheads did nvidia-smi polling and nsys introduce in the benchmark, and how do you order tools by overhead?</summary>

A profiler Heisenbug occurs when measurement overhead changes the behavior of the application. Throughput dropped from 500 samples per second unprofiled to 450 (down 10 percent) with a one-second nvidia-smi loop, and to 250 (down 50 percent) under nsys. Order the tools from lowest to highest overhead: Python `time.perf_counter()`, DCGM, nvidia-smi polling, Nsight Systems, and heavyweight CPU instrumentation.
</details>

<details>
<summary>19. How do stale green Grafana dashboards and masked fleet averages make operators think a broken GPU fleet is healthy?</summary>

In a stale green panel, Prometheus stops scraping a dead target, and Grafana keeps drawing the last value it saw. That looks like a steady green line unless you alert on the sample age and the target's up status. In a masked fleet average, the panel's average silently drops any node whose exporter is down. Alert on the count of down targets, so dead nodes are not hidden.
</details>

<details>
<summary>20. How do a broken Slurm health check virtual environment and an SELinux device block silently disable GPU health monitoring?</summary>

In the false-green health check case, a package update breaks an import inside the check's virtual environment. A catch-all wrapper then exits 0 on the exception, and it marks nodes with active Xid faults as healthy. In the SELinux case, an OS hardening baseline has no label that lets the exporter read a GPU device node. Enforcing mode silently denies the reads without an application error. Use `ausearch -m avc -ts recent` and `audit2why` to find it.
</details>

### Sources for 6.5

This part is built from a set of GPU troubleshooting runbooks. Each runbook covers one failure family, with its evidence and its fix. The runbooks were checked against the arithmetic in this chapter. Their numbers are constructed incident values, and they were not reproduced on live hardware. The hardware CLI commands in the commands section are marked as untested for this chapter.

Three facts from the runbooks are worth keeping in mind. NCCL has no `NCCL_TIMEOUT` environment variable, so collective timeouts are set in `dist.init_process_group`. Data center SXM and passive PCIe GPUs report N/A for fan speed, because chassis fans cool them. GPU DVFS is managed in firmware, so no host BIOS setting turns it off.

## 6.6 Training, inference and monitoring for the console round

This part explains the workloads that run on a GPU node, and the views that tell you whether they are healthy. The first sections cover training. The next sections cover inference, which is how a trained model answers users. The last sections cover metrics, alerts, and the Slurm and Kubernetes views of a GPU job. Each topic is covered in full here, so you do not need another book.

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

### 2. Data parallel and model parallel in plain words

Data parallel means every GPU holds a full copy of the model. Each GPU trains on a different slice of the data. After each step, they share their changes. This is DDP (distributed data parallel). Use it when the model fits on one GPU.

Model parallel means the model itself is cut into pieces. Each GPU holds one piece. FSDP and ZeRO split the weights, the gradients and the optimizer state across GPUs. Use them when the model is too large for one GPU. Tensor and pipeline parallelism split the math or the layers across GPUs. These are used for the largest models, and they usually stay inside one server on NVLink. Big runs combine all of these.

A tiny example: a small model may fit in the memory of one GPU. A model with hundreds of billions of weights does not, and training needs extra memory for the optimizer on top of the weights. Such a model must be split across GPUs.

### 3. NCCL, and why one slow GPU slows everyone

NCCL moves data between GPUs. It uses NVLink inside a server, and InfiniBand or RoCE between servers. A collective such as all-reduce is a step where every rank waits for every other rank.

Every step ends with an all-reduce. One slow link, one bad NIC, or one straggler node makes every GPU wait. A NIC is the network card. The symptom is that GPU utilization drops and the step time grows.

A tiny example: 31 ranks finish their work in 125 ms. One rank takes 1,250 ms. The collective cannot finish until that rank arrives. So the step takes about 1,250 ms for all 32 ranks.

To check the network, use `nccl-tests`, `ibstat`, `NCCL_DEBUG=INFO`, and the switch and NIC error counters.

### 4. A multi-node training job hangs

Check these in order.

1. Is every rank alive? A dead process hangs the others. Look for Xid errors, out-of-memory kills, and node loss.
2. Read the NCCL logs for a timeout, or for a fallback to a slower transport. A transport is the path the data takes, such as NVLink, InfiniBand or TCP.
3. Check the network for link flaps, congestion, and a wrong MTU. MTU is the largest packet size the link accepts.
4. Restart the whole job from the last checkpoint. Partial restarts usually do not work, because every rank must rejoin the same step.

### 5. Checkpoints

A checkpoint stores the model and the optimizer state, so a failed run restarts from there. Save often enough that a node failure costs minutes of work, not hours. Do not save so often that saving slows the run. Save to fast shared storage, and let each rank write its own shard. After a restart, confirm that the loss continues smoothly from where it stopped.

### 6. Training GPUs are only half busy

Usually the GPUs are waiting. The usual causes are slow data loading, CPU preprocessing, storage reads, small batches, or an all-reduce that waits on the network. Look at CPU use, I/O wait, `nvidia-smi dmon`, and the NCCL time in the profiler. More GPUs do not fix a data or network bottleneck. They can make it worse.

### 7. Training in Slurm and in Kubernetes

Slurm is a batch scheduler for HPC and training clusters. You submit a job. It waits in a queue. It starts when the requested nodes and GPUs are free. It runs, then it ends. Kubernetes is built for long-running services and flexible workloads. Both use the same Linux underneath. Both use cgroups, the same GPU drivers, and the same InfiniBand network.

On a GPU node, a pod asks for GPUs with `resources.limits`. The device plugin tells the kubelet how many GPUs exist. The GPU Operator installs and manages the driver, the container toolkit, the device plugin, the DCGM exporter and the node labels.

```yaml
resources:
  limits:
    nvidia.com/gpu: 2
```

Share one GPU in one of three ways. A whole GPU is the default and the safest. MIG gives hardware slices of an A100 or H100, with isolated memory. Time-slicing lets pods take turns, with no memory isolation. Use MIG for many small inference pods.

Keep ordinary pods off GPU nodes with a taint, such as `nvidia.com/gpu=present:NoSchedule`. Add a matching toleration only to GPU pods. Use node labels from GPU feature discovery to pick the GPU type.

A GPU job in Slurm is a batch script. This example asks for two nodes, eight tasks per node and eight GPUs per node.

```bash
#!/bin/bash
#SBATCH --job-name=train
#SBATCH --partition=gpu
#SBATCH --nodes=2 --ntasks-per-node=8
#SBATCH --gres=gpu:8
#SBATCH --time=04:00:00
srun python train.py
```

Submit it with `sbatch job.sh`. GPUs are scheduled as GRES, which stands for generic resources. The line `--gres=gpu:8` asks for 8 GPUs per node. cgroups give the job only its own GPUs, CPUs and memory.

Slurm has these parts. `slurmctld` is the controller. It holds the queue and makes the scheduling decisions. `slurmd` runs on every compute node and starts the jobs. `slurmdbd` is the accounting database. The client commands are `sbatch`, `srun`, `squeue`, `sinfo`, `scancel`, `scontrol` and `sacct`.

Multi-node training in Slurm works like this. `srun` starts one process per GPU on every node. It sets rank variables such as `SLURM_PROCID` and `SLURM_LOCALID`. The processes find the first node's address through `MASTER_ADDR`. They start the framework, such as PyTorch distributed. Then NCCL connects the GPUs.

### 8. Inference: what one request does

The inference server queues each request and groups it with others. Prefill reads the whole prompt at once. It is compute-bound, which means the math units are the limit. Decode then produces one token at a time. It is memory-bound, which means the speed of reading memory is the limit. Decode reuses the KV cache. The KV cache holds the attention data of all earlier tokens in GPU memory. Tokens stream back to the user as they are made.

Attention is the part of the model that looks back at earlier tokens. The KV cache keeps those results, so the model does not recompute them for each new token.

### 9. The KV cache and why it matters

The KV cache is per-request scratch memory on the GPU. It grows with the prompt length and with the number of users at the same time. It decides how many requests one GPU can serve at once. When it fills, the server queues or rejects requests. Tools such as vLLM manage it in pages, which is called PagedAttention. Paging wastes less memory.

A tiny example: a long prompt from one user can fill the cache. The next users must wait, even though the GPU's math units are free.

### 10. Batching

Batching handles several requests in one GPU pass. Continuous batching adds and removes requests at every step, so the GPU stays busy. A bigger batch gives more tokens per second, but each user waits longer. Tune the batch size against your latency target.

### 11. Latency versus throughput

Latency is the time one user waits. Throughput is the total work done per second. For inference, the key latency numbers are these.

- TTFT, time to first token. It is the queue wait plus the prefill time. It is how long a user waits before the first word appears.
- Inter-token latency. It is the gap between words after the first one. It reflects decode speed.
- Tokens per second. It is the total throughput of the server.
- Queue depth. It is how many requests are waiting.
- KV cache usage. It shows how full the cache is.

Use p95 and p99 values, not averages. A p99 value is the time that 99 percent of requests beat. Averages hide the slow tail that users feel. These numbers feed your SLOs.

Quantisation stores the weights with fewer bits. FP8 and INT4 are examples. The model then uses less memory and runs faster, for a small quality cost. It lets a model fit on fewer GPUs.

### 12. Inference servers: vLLM, Triton, TGI, TensorRT-LLM and NIM

vLLM is a popular open-source LLM server. It uses continuous batching and PagedAttention. Triton Inference Server is a general serving server for many kinds of model. TGI, which stands for Text Generation Inference, is a Hugging Face server for LLMs. It also batches requests continuously. TensorRT-LLM is an NVIDIA engine that compiles models for speed. NIM is NVIDIA's packaged set of ready-to-run inference containers. Dynamo and llm-d split prefill and decode across GPUs, and they route requests between them.

vLLM also reserves GPU memory at start. It takes up to the fraction set by `gpu_memory_utilization`. High memory use is normal for a server like this.

### 13. Autoscaling inference

Scale the number of replicas on queue depth or on concurrent requests. Do not scale on CPU use, and do not scale on GPU utilization alone. Pods start slowly, because the model weights are large. Keep a warm minimum number of replicas. Pre-pull the images and the weights. Watch the cost. Scale to zero only when a slow first request is acceptable.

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

Do not page on utilization alone, or on high memory use alone. Both fire on healthy jobs. For the rules themselves, use Scenario 15 for a temperature rise rate, and Scenario 22 for missing targets.

### 18. The Slurm view of a GPU job

These are the commands an SRE uses most.

- Submit a batch job with `sbatch job.sh`. Start an interactive session with `srun --gres=gpu:1 --pty bash`. Cancel with `scancel ID`.
- See the queue with `squeue -u me`. The state R means running, and PD means pending.
- See the nodes with `sinfo -N -l`. The states are idle, mix, alloc, drain and down.
- See one job with `scontrol show job ID`, and one node with `scontrol show node NAME`.
- See the history and exit codes with `sacct -j ID`.

A pending job shows a reason. Resources means it waits for free nodes or GPUs. Priority means other jobs are ahead of it. ReqNodeNotAvail means a requested node is drained or down. A QOS or account limit also appears here. Check `sinfo` for free GPUs and the partition limits. To see the reason for a job, run `squeue -j ID -o "%R"`.

A node in drain state takes no new jobs, but the running ones finish. Run `scontrol show node NAME` to read the reason. It may say that a health check failed, a GPU is bad, an ECC error occurred, or the node is unresponsive. Fix the cause, then return the node with `scontrol update nodename=NAME state=resume`.

Put a reason on a drain when you set it. For example, `scontrol update nodename=NAME state=drain reason="gpu xid 79"`.

### 19. The Kubernetes view of a GPU job

The first checks are these.

- Pod Pending. Run `kubectl describe pod` and look for `FailedScheduling`. The cause is usually too few free GPUs, a missing toleration, or a node selector that does not match.
- Node shows 0 GPUs. The device plugin pod crashed, or the driver is not loaded. Run `kubectl -n gpu-operator get pods`, then `nvidia-smi` on the node, then `dmesg | grep -i nvrm`. A driver or toolkit version mismatch after an upgrade is a common cause.
- `nvidia-smi` fails inside the pod. Suspect a driver or toolkit version mismatch between the host and the container. Check the runtime class of the pod and the logs of the container toolkit.
- Check the count in `kubectl describe node` under Capacity and Allocatable for `nvidia.com/gpu`.
- The job hangs after some steps. One rank died, or a network path failed. Check the NCCL logs, and restart the whole job.

To check the network inside a pod, run `ip a`, `ibstat` and `nvidia-smi topo -m`. High-speed GPU traffic often uses extra interfaces. Multus adds a second network interface to the pod. SR-IOV and the RDMA device plugin give the pod direct access to the NICs. `hostNetwork` or host devices let NCCL use the InfiniBand or RoCE NICs directly.

### 20. Networks for GPUs: NVLink, InfiniBand, RoCE and GPUDirect RDMA

NVLink and NVSwitch are very fast links between GPUs inside one server. InfiniBand is a fast, low-latency, lossless network between servers. RoCE is the same RDMA idea over Ethernet. RDMA means one machine reads or writes another's memory without the CPU in the middle. RoCE needs a lossless Ethernet setup, with PFC, ECN and the right MTU. PFC is priority flow control, which pauses traffic instead of dropping it. ECN is explicit congestion notification, which marks packets when a link is busy. InfiniBand is lossless by design. A typical 8-GPU server has about one NIC per GPU, connected to leaf and spine switches. These paths are called rails.

GPUDirect RDMA lets the NIC read and write GPU memory directly. It skips the CPU and system memory, which saves latency and bandwidth.

Training spreads work over many GPUs, and they must exchange results all the time. Slow links make the GPUs wait. The slowest link or the slowest node, called a straggler, sets the speed of the whole job.

Check the network with `nvidia-smi topo -m` for the GPU and NIC layout, `nvidia-smi nvlink -s` for NVLink, `ibstat` or `ibv_devinfo` for port state and rate, `rdma link` for the RDMA devices, and `ethtool` for the Ethernet side. Test with `all_reduce_perf` from nccl-tests and compare the bandwidth with the expected value. Run `ib_write_bw` between two nodes. Set `NCCL_DEBUG=INFO` to see which path NCCL chose.

Symptoms of a network problem are low all-reduce bandwidth, one slow node, a job hang, and an NCCL timeout. Look for link flaps, error counters, a wrong MTU, and a NIC that runs at a lower speed.

For a multi-node job that is slow or hangs, check these things in order. Are all ranks alive? Did NCCL choose a slow transport, such as TCP? Does `all_reduce_perf` match the expected bandwidth? Are the links up and at full speed? What is the topology? Is one node slow? Are the MTU and the PFC and ECN settings right on RoCE?

### 21. Taking a bad GPU node out of service

Cordon the node, so nothing new lands there. Then drain it, so the pods move. In Kubernetes, use `kubectl cordon` and `kubectl drain --ignore-daemonsets`. In Slurm, set the node to drain with a reason. Diagnose the node, repair it or replace the part, and then return it to service with `uncordon` in Kubernetes or `state=resume` in Slurm. Before you drain a node that runs training, make sure each running job has a recent checkpoint.

### 22. Xid triage in one page

An Xid is an error code that the NVIDIA driver prints to `dmesg`. Triage by its number. Tier 1 codes are 63, 92, and 45 as a symptom. They mean self-repair or early ECC warnings, so track the rate. Tier 2 codes are 13, 31, 43 and 94. They are usually an application or a one-off fault. Restart the job, and escalate if the fault repeats. Tier 3 codes are 48 (uncorrectable ECC), 64 and 79 (the GPU fell off the bus). They mean drain the node, run `dcgmi diag -r 3`, and replace the GPU. Scenario 19 has the full table.

### 23. Sharing and quotas on a shared cluster

Use namespaces with resource quotas, or Slurm accounts and QOS, so one team cannot take every GPU. Use MIG for small isolated slices. Use time-slicing for light jobs. Use queues with gang scheduling, such as Kueue, Volcano or KAI. Gang scheduling starts a multi-node job only when all of its GPUs are free at once.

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

### Interview angles (part 6.6)

1. Training versus inference. Training is a long batch job that wants all the GPUs and a fast network. Inference is a latency-sensitive service that wants autoscaling and a low tail latency.
2. What breaks training. One dead rank, a slow link, a straggler node, storage, or a missing checkpoint.
3. What breaks inference. A full KV cache, a growing queue, a throttled GPU, or a bad rollout.
4. How you know a GPU is bad. Xid 48 or 79, rising ECC counts, throttling, or the GPU vanishing from nvidia-smi.
5. How you observe it. The DCGM exporter, Prometheus, Grafana, and alerts on errors and SLOs. Not on utilization alone.

### Checkpoint questions for 6.6 (44)

<details>
<summary>Q1. How does a pod get a GPU?</summary>

The node has the NVIDIA driver and the container toolkit. A device plugin tells the kubelet how many GPUs exist, for example `nvidia.com/gpu: 8`. A pod asks for them under `resources.limits`, for example `nvidia.com/gpu: 2`. The scheduler places the pod on a node with that many free GPUs. The kubelet and the runtime then mount `/dev/nvidia*` and the driver libraries into the container. The GPU Operator installs and manages all of this, which covers the driver, the toolkit, the device plugin, the DCGM exporter and the node labels.

```yaml
resources:
  limits:
    nvidia.com/gpu: 2
```
</details>

<details>
<summary>Q2. Why do GPU requests go in `limits`?</summary>

GPUs are an extended resource, and they come in whole units. A limit alone is used as the request. A request alone is not allowed. If both are given, they must be equal. You cannot ask for half a GPU this way.
</details>

<details>
<summary>Q3. How do you share one GPU?</summary>

Use a whole GPU, which is the default and the safest. Or use MIG, which makes hardware slices of an A100 or H100 with isolated memory. Or use time-slicing, where pods take turns and there is no memory isolation. Use MIG for many small inference pods.
</details>

<details>
<summary>Q4. How do you keep normal pods off GPU nodes?</summary>

Taint the GPU nodes with `nvidia.com/gpu=present:NoSchedule`. Add a matching toleration only to the GPU pods. Use the node labels from GPU feature discovery to pick the GPU type.
</details>

<details>
<summary>Q5. A GPU pod is Pending. What do you do?</summary>

Run `kubectl describe pod`, and look for `FailedScheduling`. The cause is one of these: not enough free GPUs, a missing toleration, a node selector mismatch, or a node that shows 0 GPUs. Run `kubectl describe node` and check `nvidia.com/gpu` under Capacity and Allocatable.
</details>

<details>
<summary>Q6. The node shows 0 GPUs. Why?</summary>

The device plugin pod is down, or the driver is not loaded. Run `kubectl -n gpu-operator get pods`, then run `nvidia-smi` on the node. Run `dmesg | grep -i nvrm`. A driver or toolkit version mismatch after an upgrade is also a common cause.
</details>

<details>
<summary>Q7. How do you monitor GPUs?</summary>

The DCGM exporter exposes GPU metrics to Prometheus. These include utilization, memory used, temperature, power, and ECC and Xid errors. On a node, use `nvidia-smi`, `nvidia-smi dmon`, and `dcgmi diag -r 2` for a health test. Alert on temperature, ECC errors, Xid errors, and idle GPUs that stay allocated.
</details>

<details>
<summary>Q8. What is an Xid error?</summary>

An Xid is a GPU error code that the driver logs to `dmesg`. Examples are a GPU that fell off the bus, a memory (ECC) error, or a hung kernel. If you see one Xid once, investigate it. If it repeats, drain the node with `kubectl cordon` and `kubectl drain`, run diagnostics, and replace the GPU or send it for repair.
</details>

<details>
<summary>Q9. The GPUs are allocated, but utilization is low. Why?</summary>

Usually the GPU is waiting. The data loading or CPU preprocessing may be slow. The batch may be small. Storage reads may be slow. Or the GPU may be waiting for other GPUs over the network through NCCL. Check `nvidia-smi dmon`, the CPU use, the I/O wait, and the NCCL logs. Allocated does not mean busy.
</details>

<details>
<summary>Q10. Why does the network matter so much for training?</summary>

Training spreads work over many GPUs, and they must exchange results all the time, in an all-reduce. If the links are slow, the GPUs wait. The slowest link, or the slowest node (a straggler), sets the speed of the whole job.
</details>

<details>
<summary>Q11. What are NVLink, NVSwitch, InfiniBand and RoCE?</summary>

NVLink and NVSwitch are very fast links between the GPUs inside one server. InfiniBand is a very fast, low-latency, lossless network between servers. RoCE is the same RDMA idea over Ethernet. RoCE needs a lossless Ethernet setup, with PFC, ECN and the right MTU. A typical 8-GPU server has about one NIC per GPU, connected to leaf and spine switches, which are called rails.
</details>

<details>
<summary>Q12. What are NCCL and GPUDirect RDMA?</summary>

NCCL is the library that runs GPU collective operations, such as all-reduce and all-gather. It uses NVLink inside a node, and InfiniBand or RoCE between nodes. GPUDirect RDMA lets the NIC read and write GPU memory directly, without passing through the CPU and system memory. That saves latency and bandwidth.
</details>

<details>
<summary>Q13. A multi-node training job is slow or hangs. What do you check?</summary>

Check these in order. First, are all ranks alive? One dead process hangs the others. Second, run `NCCL_DEBUG=INFO` to see which transport NCCL chose. It may have fallen back to slow TCP. Third, run `nccl-tests` (`all_reduce_perf`) and compare with the expected bandwidth. Fourth, check the link state and speed with `ibstat`, `ibv_devinfo`, `rdma link` and `ethtool`, and look for link flaps and error counters. Fifth, check the topology with `nvidia-smi topo -m`. Sixth, look for a single slow or bad node, and swap it out. Seventh, check the MTU and the PFC and ECN settings on RoCE.
</details>

<details>
<summary>Q14. How do GPU networks connect to Kubernetes?</summary>

Normal pod traffic uses the CNI over Ethernet. High-speed GPU traffic often uses extra interfaces. Multus adds a second NIC to the pod. SR-IOV or the RDMA device plugin provides the device. `hostNetwork` or host devices let NCCL use the InfiniBand or RoCE NICs directly. Check inside the pod with `ip a`, `ibstat` and `nvidia-smi topo -m`.
</details>

<details>
<summary>Q15. What is Slurm, and how does it differ from Kubernetes?</summary>

Slurm is a batch scheduler for HPC and training clusters. You submit a job. It waits in a queue, starts when the requested nodes and GPUs are free, runs, and ends. Kubernetes is built for long-running services and flexible workloads. Both use the same Linux underneath, which means cgroups, the GPU drivers and InfiniBand.
</details>

<details>
<summary>Q16. What are the Slurm components?</summary>

`slurmctld` is the controller. It holds the queue, the scheduling and the state. `slurmd` is the daemon on every compute node, and it starts the jobs. `slurmdbd` is the accounting database. The client commands are `sbatch`, `srun`, `squeue`, `sinfo`, `scancel`, `scontrol` and `sacct`.
</details>

<details>
<summary>Q17. How do you run a GPU job?</summary>

Write a batch script with the SBATCH lines, then submit it with `sbatch job.sh`. The script in this answer asks for 2 nodes, 8 tasks per node, and the `gpu` partition with 8 GPUs per node, for up to 4 hours. It starts the training with `srun python train.py`.

```bash
#!/bin/bash
#SBATCH --job-name=train
#SBATCH --partition=gpu
#SBATCH --nodes=2 --ntasks-per-node=8
#SBATCH --gres=gpu:8
#SBATCH --time=04:00:00
srun python train.py
```

GPUs are scheduled as GRES, with the line `--gres=gpu:8`. cgroups give the job only its GPUs, CPUs and memory.
</details>

<details>
<summary>Q18. How do you see the state of the cluster and the jobs?</summary>

Use `squeue -u me` to see your jobs. R means running, and PD means pending. Use `sinfo -N -l` to see the node states: idle, mix, alloc, drain and down. Use `scontrol show job ID` for one job, `scontrol show node NAME` for one node, `sacct -j ID` for the history and exit codes, and `scancel ID` to cancel a job.
</details>

<details>
<summary>Q19. A job is pending. Why?</summary>

Run `squeue -j ID -o "%R"` to see the reason. Resources means the job waits for free nodes or GPUs. Priority means other jobs are ahead of it. ReqNodeNotAvail means a requested node is drained or down. A QOS or account limit can also apply. Look at `sinfo` for free GPUs and at the partition limits.
</details>

<details>
<summary>Q20. A node is in drain or down. What now?</summary>

Run `scontrol show node NAME` to see the reason. It may be a failed health check, a bad GPU, an ECC error, or an unresponsive node. Drain means no new jobs start, but the running ones finish. Fix the cause using `nvidia-smi`, `dmesg`, `dcgmi diag` or a network check. Then run `scontrol update nodename=NAME state=resume`.
</details>

<details>
<summary>Q21. How does multi-node training start in Slurm?</summary>

`srun` launches one process per GPU on every node, and it sets the rank variables `SLURM_PROCID` and `SLURM_LOCALID`. The processes find the first node's address through `MASTER_ADDR`. They initialise the framework, such as PyTorch distributed. Then NCCL connects the GPUs.
</details>

<details>
<summary>Q22. Connect it all in one sentence.</summary>

A GPU job is a Linux process with cgroup limits and device access, running on a node with a driver. Kubernetes or Slurm decides where it runs. NVLink and InfiniBand or RoCE decide how fast many GPUs work together. DCGM and the logs tell you when something is wrong.
</details>

<details>
<summary>Q23. What is training, in one minute?</summary>

A model starts with random weights. Each step reads a batch of data, computes a prediction and a loss (the forward pass), computes how to change the weights (the backward pass), shares those changes between GPUs (the all-reduce), and updates the weights (the optimizer). It repeats this millions of times. Training is a long, expensive batch job that wants every GPU alive and the network fast.
</details>

<details>
<summary>Q24. DDP, FSDP and model parallelism: when is each used?</summary>

DDP means every GPU holds a full copy of the model and trains on different data. Use it when the model fits on one GPU. FSDP and ZeRO split the weights, the gradients and the optimizer state across the GPUs. Use them when the model is too large for one GPU. Tensor and pipeline parallelism split the model itself across GPUs. They are used for the largest models, and they usually stay inside one node on NVLink. Big runs combine them.
</details>

<details>
<summary>Q25. Why does the network matter so much?</summary>

Every step ends with an all-reduce over NCCL. One slow link, one bad NIC, or one straggler node makes every GPU wait. The symptom is that GPU utilization drops and the step time grows. Check with `nccl-tests`, `ibstat`, `NCCL_DEBUG=INFO`, and the switch and NIC error counters.
</details>

<details>
<summary>Q26. A multi-node job hangs. What do you check?</summary>

First, check that every rank is alive. A dead process hangs the others. Look for Xid errors, OOM kills and node loss. Second, read the NCCL logs for a timeout or a transport fallback. Third, check the network for link flaps, congestion and a wrong MTU. Fourth, restart the whole job from the last checkpoint. Partial restarts usually do not work.
</details>

<details>
<summary>Q27. What is a checkpoint, and how often do you save?</summary>

A checkpoint stores the model and the optimizer state, so a failed run can restart from there. Save often enough that a node failure costs minutes of work, not hours. Do not save so often that saving slows the run. Save to fast shared storage, and let each rank write its own shard. After a restart, confirm that the loss continues smoothly.
</details>

<details>
<summary>Q28. Training GPUs are only 50 percent busy. Why?</summary>

Usually they are waiting. The causes are slow data loading or CPU preprocessing, storage reads, small batches, or an all-reduce that waits on the network. Look at the CPU use, the I/O wait, `nvidia-smi dmon`, and the NCCL time in the profiler. More GPUs do not fix a data or network bottleneck.
</details>

<details>
<summary>Q29. How is fine-tuning different from training from scratch?</summary>

Fine-tuning starts from an existing model and trains it on a smaller dataset. LoRA and QLoRA train a small set of extra weights, so they need far less GPU memory and time. The infrastructure questions are the same: GPUs, data, checkpoints and cost.
</details>

<details>
<summary>Q30. How does an LLM request work?</summary>

The server queues the request and batches it with others. Prefill reads the whole prompt at once, and it is compute-bound. Decode then produces one token at a time, and it is memory-bound. Decode reuses the KV cache, which holds the attention data of all earlier tokens in GPU memory. Tokens stream back to the user as they are produced.
</details>

<details>
<summary>Q31. What is the KV cache, and why does it matter?</summary>

The KV cache is per-request scratch memory on the GPU. It grows with the prompt length and with the number of concurrent users. It decides how many requests a GPU can serve at once. When it fills, the server queues or rejects requests. Tools such as vLLM manage it in pages, called PagedAttention, to waste less memory.
</details>

<details>
<summary>Q32. What is batching?</summary>

Batching handles several requests in one GPU pass. Continuous batching adds and removes requests at every step, so the GPU stays busy. A bigger batch gives more tokens per second, but a higher delay for each user. Tune it against your latency target.
</details>

<details>
<summary>Q33. Which inference metrics do you track?</summary>

Track TTFT, which is the time to first token, made of the queue wait plus the prefill. Track the inter-token latency, which is the decode speed. Track tokens per second, the queue depth, the KV cache usage, the error rate, and GPU health. Use p95 and p99 values, not averages. These feed your SLOs.
</details>

<details>
<summary>Q34. What are vLLM, Triton, TensorRT-LLM and NIM, in one line each?</summary>

vLLM is a popular open-source LLM server with continuous batching and PagedAttention. TensorRT-LLM is an NVIDIA engine that compiles models for speed. Triton Inference Server is a general serving server for many model types. NIM is NVIDIA's packaged, ready-to-run inference containers. Dynamo and llm-d split prefill and decode across GPUs, and route the requests. TGI, the Text Generation Inference server from Hugging Face, is another LLM server with continuous batching.
</details>

<details>
<summary>Q35. How do you autoscale inference?</summary>

Scale the replicas on queue depth or on concurrent requests. Do not scale on CPU use, and do not scale on GPU utilization alone. Pods start slowly, because the weights are large. Keep a warm minimum, pre-pull the images and weights, and watch the cost. Scale to zero only when a slow first request is acceptable.
</details>

<details>
<summary>Q36. Inference is slow or failing. How do you triage it?</summary>

A slow first token means a long queue or large prompts, so add replicas. Slow tokens mean the batch is too large or the GPU is throttled, so check the clocks and the temperature. Out of memory means the KV cache or the model is too large, so reduce the context or the concurrency, or quantise the model. Errors only under load mean no autoscaling, a bad replica, or a full queue. Roll back a bad model or config with a canary first.
</details>

<details>
<summary>Q37. What is quantisation?</summary>

Quantisation stores the weights, and sometimes the KV cache, with fewer bits. FP8 and INT4 are examples. The model then uses less memory and runs faster, for a small quality cost. It lets a model fit on fewer GPUs.
</details>

<details>
<summary>Q38. What do you run on a GPU node to check its health?</summary>

Run `nvidia-smi` for the state, memory, temperature, power and processes. Run `nvidia-smi topo -m` for the links between GPUs and NICs. Run `nvidia-smi -q -d PERFORMANCE` for the throttle reasons. Run `dmesg -T | grep -i xid` for Xid errors. Run `dcgmi diag -r 2` for a health test. On a cluster, the DCGM exporter does the continuous version.
</details>

<details>
<summary>Q39. How is GPU monitoring built?</summary>

The GPU and the driver (NVML) feed DCGM. The dcgm-exporter publishes the metrics. Prometheus scrapes them and evaluates the alert rules. Grafana shows the dashboards, and Alertmanager pages people. In Kubernetes, the GPU Operator installs the exporter and adds the pod and namespace labels.
</details>

<details>
<summary>Q40. Why can GPU utilization mislead you?</summary>

It only says a kernel was running. A job stuck waiting in NCCL, or one block spinning in a loop, can show 100 percent while no work is done. Read it together with the memory bandwidth, the power, and the job's own progress, such as samples or tokens per second. High memory use is normal for servers like vLLM, which reserve memory at start. Idle GPUs also lower their clocks on purpose.
</details>

<details>
<summary>Q41. What is an Xid error, and how do you triage it?</summary>

An Xid is an error code that the NVIDIA driver prints to `dmesg`. Triage it by number. Tier 1 codes (63, 92, and 45 as a symptom) are self-repair or early ECC warnings, so track the rate. Tier 2 codes (13, 31, 43 and 94) are usually an application or a one-off fault, so restart the job and escalate if it repeats. Tier 3 codes (48 for uncorrectable ECC, 64, and 79 for a GPU that fell off the bus) mean drain the node, run `dcgmi diag -r 3`, and replace the GPU.
</details>

<details>
<summary>Q42. What should you alert on?</summary>

Alert on ECC and Xid errors, temperature and throttling, a GPU that disappears from the node, and idle GPUs that stay allocated, which waste money. Alert on exporter or scrape failures. For services, alert on the SLO signals: latency percentiles, error rate and queue depth. Do not page on utilization alone, or on high memory use alone.
</details>

<details>
<summary>Q43. How do you safely take a bad GPU node out of service?</summary>

Cordon the node, so nothing new lands there. Drain it, so the pods move. In Kubernetes, use `kubectl cordon` and `kubectl drain --ignore-daemonsets`. In Slurm, set the node to drain with a reason, for example `scontrol update nodename=NAME state=drain reason="gpu xid 79"`. Diagnose it, repair or replace it, and return it to service with `uncordon` or `state=resume`. Make sure the running training jobs have recent checkpoints first.
</details>

<details>
<summary>Q44. How do you handle GPU sharing and quotas on a shared cluster?</summary>

Use namespaces with resource quotas, or Slurm accounts and QOS, so teams cannot take every GPU. Use MIG for small isolated slices, and time-slicing for light jobs. Use queues with gang scheduling, such as Kueue, Volcano or KAI, so a multi-node job starts only when all of its GPUs are free.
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

## Sources and review notes for 6.6

The workload material in this part comes from the question bank for GPU workloads, GPU networking and Slurm, and from the question bank for training, inference and monitoring. The Slurm and Kubernetes checks match the commands in those question banks. The inference server list also names TGI, which the question bank did not include. TGI is described here from general knowledge, so check its current release notes before you rely on its details.
