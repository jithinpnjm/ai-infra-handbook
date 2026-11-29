---
id: "c13-08"
title: "13.8 Capacity, performance and cost planning"
sidebar_label: "13.8 Capacity, performance and cost planning"
sidebar_position: 8
description: "Size AI storage across usable capacity, read and write bandwidth, metadata IOPS, burst headroom, SuperPOD Standard vs Enhanced tiers, erasure coding efficiency, and 3-year GPU-stall TCO economics."
status: "drafted"
tier: "2"
level: "A"
lab_venue: "GCP / GKE"
---

# 13.8 Capacity, performance and cost planning

| Field | Value |
|---|---|
| Level | Advanced |
| Priority tier | 2 |
| Lab venue | GCP / GKE + Local Python Verification Lab |
| Part | Part 13: AI storage |
| Coverage file | `planning/coverage/chapters/13-08.md` |
| Claim & number ledger | `planning/ledgers/13-08.md` |

## Why this matters for AI infrastructure

Suppose you are asked to approve the storage budget for a new GPU cluster. The habit most people reach for is to ask how many terabytes or petabytes the team needs, and then to buy as little as possible, because storage looks like a cost center. In an AI factory that habit points the wrong way. A GPU that sits idle while it waits for dataset reads, epoch-start metadata lookups or synchronous checkpoint writes costs the same electricity and lease money as a GPU running at full speed. The invoice never shows the idle time, so the waste hides in plain sight.

Consider a 128-GPU A100 training cluster. Between electricity and capital lease amortization, the cluster burns four hundred and thirty-five dollars every hour. Most of that is the lease, which you pay whether the GPUs are busy or not. Now suppose storage stalls leave those GPUs idle for just ten percent of the day. The cluster then wastes over a thousand dollars per day. Over a year, that adds up to roughly three hundred and eighty thousand dollars in lost compute.

Spending a hundred thousand dollars on parallel storage to remove that stall pays for itself in roughly ninety-six days. When you evaluate the same trade across concurrent GPU streams, the picture gets larger. Cutting storage stall time from five percent down to one percent, by pairing a one-petabyte Lustre tier with local NVMe caching, saves nearly nineteen million dollars per year.

Payback is the simplest way to compare a storage purchase with idle time. You divide the price of the upgrade by the money the cluster wastes each day, and the result is the number of days until the upgrade has paid for itself. The calculation does not need a storage vendor's opinion, only the burn rate and the stall fraction.

The stall fraction is the input that people guess at most often, and it is the one that matters most. A guess of ten percent and a guess of five percent produce very different budgets. The honest way to get the number is to measure it. Pull the GPU utilization for each job from your monitoring system, and then look for the stretches where utilization drops while the data loader is still busy. Those stretches are the stall. Add them up over a week and divide by the total time, and you have a number you can defend in a budget meeting.

```text
Idle-GPU Opportunity Cost vs Storage Investment (V15 Ch. 10):
  - 128-GPU A100 cluster burn rate:
      Power = 128 GPUs x 4 kW x $0.10/kWh = $51.20/hr (~$51/hr)
      Lease = 128 GPUs x $3.00/hr         = $384.00/hr
      Total = $435/hour combined cluster burn rate
  - Storage hardware reference costs:
      1 PB parallel filesystem = $50K-$100K one-time CapEx + $10K/yr maintenance
      1.28 PB distributed local NVMe (10 TB x 128 nodes) = $500K one-time CapEx
  - 10% data stall waste (2.4 hours/day idle):
      2.4 hr/day x $435/hr = $1,044/day = $381,060/year (~$380K/year)
      $100K storage upgrade payback = $100,000 / $1,044 = 95.79 days (95.8 days; 26.24% of 1-yr waste, 2.6% on 10x baseline)
  - Per-GPU-stream stall comparison across 128 GPUs ($435/hr value per stream):
      Option A (Minimal Storage, 5% stall): 128 x 5% x $435/hr = $2,784/hr waste = $24.4M/year (+ $5K/yr maint = $24.4M/yr)
      Option B (Balanced Storage, <1% stall): 128 x 1% x $435/hr = $556.80/hr (~$558/hr) = $4.9M/year
        + $80K Lustre (+$10K/yr) + $500K NVMe (+$5K/yr) = $595K Year-1 storage = $5.5M/year total -> saves $18.9M/year
```

Notice that the block calculates two different things. The first is the price of one day of stall. The second is the price of a storage upgrade, measured in days of stall. Putting them side by side lets you compare both on one scale, which is the comparison a finance team actually needs.

It helps to say the logic in plain words before you trust the arithmetic. The cluster earns its value when GPUs compute. Every hour a GPU spends waiting is an hour of paid capacity that produced nothing. A storage upgrade is worth buying when the value of the hours it gives back is larger than its price over the period you care about. The payback line is just that statement written as a division.

**Stage checkpoints to local NVMe first, publish them atomically, and prune on a schedule, so the filesystem sees steady background writes instead of eight-minute stalls.**

Storage sizing has to satisfy six linked dimensions at the same time. Each one can fail on its own, and a cluster that is fine on capacity can still starve its GPUs on bandwidth. The six dimensions are listed here, and the rest of the chapter works through each one.

- Usable and raw capacity: Size the pool for raw datasets, preprocessed shards, rolling and archive checkpoints, scratch space, and user home directories. Add thirty percent capacity headroom so you stay below the ninety percent fragmentation cliff. Then apply the usable-to-raw multiplier of replication or erasure coding.
- Sustained read bandwidth: Size it from two sources. The first is the continuous ingestion demand of each GPU. The second is the load budget for concurrent job startups.
- Checkpoint write bandwidth: Divide the checkpoint payload by your target time budget. Then separate synchronous network writes from asynchronous local NVMe staging.
- Metadata operations per second: Size for the peak epoch-start file-open storm, plus forty percent metadata headroom. Shard packaging can cut metadata operations by three orders of magnitude.
- Burst headroom and SuperPOD Scalable Unit tiers: Apply a fifty percent bandwidth headroom rule. Then match the NVIDIA DGX SuperPOD High-Performance Storage Standard and Enhanced tier specifications.
- Multi-tier FinOps and three-year TCO: Balance Hot NVMe, Warm parallel filesystems, Cold object storage, and Archive storage inside the overall three-year AI factory budget.

Before you approve a storage budget, work out what your GPUs cost while they wait for data. That number is usually larger than the price of the storage itself.

Do this before the purchase, not after the first slow month. Once the cluster is running, the stall is hidden inside job times, and nobody attributes it to storage. Writing the number down in advance is how you keep the decision honest.

## Prerequisites and outcomes

You should be comfortable with a few ideas from earlier in Part 13 before you start. Those are the seven-layer AI storage data path, local NVMe staging, and the parallel and object filesystems. You should also know how small files create metadata bottlenecks and why sharded distributed checkpointing helps. If any of those are fuzzy, the earlier chapters fill the gaps, and this chapter will read more easily afterward.

**Prerequisites:**
- Understanding of the seven-layer AI storage data path and local NVMe staging from earlier chapters in Part 13.
- Familiarity with Lustre, BeeGFS, WekaFS, VAST Data, and object storage manifests from Part 13.
- Working knowledge of small-file metadata bottlenecks and sharded distributed checkpointing from the preceding two chapters.

The chapter follows the order you would use on a real project. It starts with the six sizing dimensions and the capacity math, then moves to read, write, metadata and burst bandwidth. Next it covers the NVIDIA DGX SuperPOD tiers, the conversion from usable to raw flash, and the four-tier placement model. It finishes with the three-year cost model, a production checklist and a worked cluster sizing.

---

## 1. The Six-Dimension AI Storage Sizing Framework

Picture a storage plan built by adding up the terabytes in your dataset. It looks tidy on paper, and it is one of the most expensive mistakes in AI infrastructure engineering. A five-terabyte vision dataset easily fits on a single consumer hard drive. But 256 GPUs training across a hundred concurrent jobs on that dataset need gigabytes per second of sustained read and write bandwidth. They also generate tens of thousands of metadata operations per second at every epoch boundary. The disk is never the whole story.

![A central box for six sizing dimensions, with four outer boxes for capacity headroom, read bandwidth, metadata rate, and cost of GPU stall.](./img/g-466.jpg)
*Figure 13.8.V. Size storage on six dimensions, because capacity alone hides bandwidth, metadata, and cost limits.*


Capacity is only the first of six things you have to size. The diagram below shows how the six dimensions depend on one another. Capacity feeds the metadata rate, read and write traffic feed the burst rule, and metadata and burst together feed the cost. Read it as a chain of cause and effect, not as six separate checks.

A simple way to use the diagram is to start at the top box and follow each arrow in turn. Each box is a question you must answer before the next one makes sense. If you skip a box, the later numbers may look fine while resting on a wrong input.

```mermaid
flowchart TD
    In["Cluster & Workload Inputs<br/>GPUs, Model Params, Datasets, Jobs"]
    D1["1. Usable Capacity (+30% Headroom)<br/>Raw + Shards + K Roll + M Arch + Scratch"]
    D2["2. Read Bandwidth (200 MB/s/GPU)<br/>1.6 GB/s/8-GPU, 14.4 GB/s/NVL72, Job Load"]
    D3["3. Write Bandwidth (Ckpt / T_budget)<br/>70B AdamW = 980 GB; Async NVMe Stage"]
    D4["4. Metadata Rate (+40% Headroom)<br/>Opens/s at Epoch Start vs 1000x Shards"]
    D5["5. Burst & Rebuild (+50% BW / 2x)<br/>Sustained + Ckpt Peak; <=24h Rebuild SLA"]
    D6["6. Cost per Productive GPU-Hour<br/>3-Yr Storage TCO vs Idle-GPU Stall Waste"]

    In --> D1 & D2 & D3
    D1 --> D4
    D2 --> D5
    D3 --> D5
    D4 --> D6
    D5 --> D6
```

The table is the reference you will come back to. Each row gives one dimension, the equation behind it, the headroom rule, the symptom that tells you it is undersized, and the lever that fixes it. Keep it open while you work through the sections that follow, because every section below expands one row.

| Sizing Dimension | Governing Equation | Mandatory Headroom / Constraint | Typical Bottleneck Symptom | Primary Architectural Lever |
|---|---|---|---|---|
| **1. Usable Capacity** | `C_usable = (D_raw + D_shards + (K + M)* S_ckpt + S_scratch + S_home) * 1.30` | **+30% capacity headroom** (`1 / 1.30 = 76.9%` steady fill, well below **90%** cliff) | `ENOSPC` mid-checkpoint; severe fragmentation and write cliff above `85–90%` fill | Automated rolling-$K$ checkpoint pruning; S3 cold tiering; high-efficiency erasure coding |
| **2. Read Bandwidth** | `B_read = max(N_GPU * R_GPU, J_conc * S_load / T_load)` | **200 MB/s per GPU** (`1.6 GB/s` per `8`-GPU node; **14–20 GB/s** / `14.4 GB/s` per NVL72 rack) | GPU SM utilization oscillates (`100% -> 0%`) while DataLoader prefetch queues drain | Parallel OST striping (Lustre `24` OSTs = `19.2 GB/s`); local NVMe shard caching; GDS |
| **3. Write Bandwidth** | `B_write = J_conc * S_ckpt / T_ckpt_budget` | `70B` AdamW = **14 B/param** (`980 GB` / `~1 TB`) ckpt (`16 B/param` = `1,120 GB` / `1.12 TB` RAM); `< 60–300 s` budget | Multi-minute cluster-wide training freeze (`0%` GPU SM activity) on every checkpoint step | Sharded PyTorch DCP / ZeRO-3 (`15.3125 GB/GPU` / `15.31 GB`, `122.5 GB/node`) + async NVMe staging |
| **4. Metadata Rate** | `IOPS_meta = Batches/s * Files/batch * 1.40` | **+40% metadata headroom**; `< 50,000` ops/sec per Lustre or BeeGFS MDS (`< 5 ms` latency) | **47-minute** epoch-start stall; storage bandwidth near `0 MB/s` while MDS CPU is `100%` | Repackage small files into WebDataset or TFRecord `.tar` shards (**1,000x ops reduction**) |
| **5. Burst & Rebuild** | `B_peak = B_sustained_read + B_ckpt_burst <= B_fabric` | **+50% bandwidth headroom** (**2.0x sustained overbuild**); **24-hour** drive or node rebuild SLA | Training throughput drops `30–50%` whenever a neighboring job writes a checkpoint or rebuild runs | Overbuild fabric `2.0x` sustained (`3 GB/s -> 6 GB/s`, `10 GB/s -> 20 GB/s`); QoS throttling |
| **6. Cost per GPU-Hour** | `Total Annual Cost = Storage Amort + Storage OpEx + (N_GPU * f_stall * C_GPU-hr * 8760)` | Keep storage-induced GPU stall fraction `f_stall < 1%` | Saving `$80K` on storage causes `$18.9M/year` in idle GPU waste (`5%` vs `1%` stall on `128` GPUs) | Invest in parallel FS + local NVMe staging whenever payback period is `< 6–12` months |

Use the symptom column to find the row you need. Each symptom points you to one lever in the last column. Notice that the symptoms are the things a user sees, such as a GPU that drops to zero or a save that fails with a full-disk error. You will often find the problem by starting from the symptom and walking back to the dimension that caused it.

The order matters. A symptom is a clue, and a good engineer collects the evidence in the order listed before deciding what to change. That discipline is what separates a fix that holds from one that moves the problem somewhere else.

### 1.1 Dimension 1: Usable Capacity and the 30 Percent Headroom Rule

Start with what has to live on the pool. A production AI storage pool holds five distinct kinds of data, and it also needs a mandatory free-space buffer. The first kind is raw source datasets, such as JSONL text, Parquet tables, JPEGs, or video files. The second is preprocessed and tokenized shards, like WebDataset `.tar` archives or memory-mapped token arrays. These shards often double the dataset footprint during curation, because the raw files and the packed copies both have to exist for a while.

The third kind is rolling active checkpoints. They sit on fast warm or hot storage for immediate crash recovery. The fourth is archive milestone checkpoints, kept across epochs for evaluation and compliance. The fifth is scratch space. That covers exported inference weights, compilation caches, user home directories, and training logs. Each kind grows at its own rate, which is why a plan that counts only the dataset tends to run out of room.

A useful habit is to write down the growth rate for each kind next to its size. Raw datasets often grow in bursts when a new source arrives. Rolling checkpoints grow in a steady rhythm set by the save interval. Scratch space grows with the number of users, and it is the kind that teams forget to clean up. A plan that lists the kinds and their rates is much harder to surprise.

The sixth item is the thirty percent capacity headroom buffer. Parallel and local filesystems need contiguous free space to write in large striped blocks. As occupancy nears ninety percent, that free space breaks into small pieces, metadata lock contention rises, and write throughput falls off a cliff. So you always add thirty percent on top of the active usable subtotal, which keeps steady-state fill below seventy-seven percent. The buffer is not wasted space. It is what keeps the filesystem fast when it is busy.

Think of the thirty percent as a parking lot that is never full. A parking lot at ninety percent occupancy forces every car to circle and wait, while a lot with room to spare lets each car park and leave. The filesystem behaves the same way. Free space is what lets the allocator place each large write in one clean block, so the headroom is part of the performance, not a luxury you can drop.

The worked examples below show the arithmetic for two cluster sizes. Read them line by line, because each line feeds the next.

The first example is a small research model on eight nodes. The second is a shared cluster that serves many teams. Comparing the two shows how the same six-step method scales from a single project to a shared platform.

```text
Worked Usable Capacity Calculations (V15 Ch. 10):
  1. Worked Example A — 1.3B-Parameter Model (8 Nodes, 100 Epochs):
     - Training dataset (D_raw + D_shards):       500 GB
     - Checkpoint size per epoch (S_ckpt):        100 GB
     - Rolling checkpoints (K = 20):              20 x 100 GB = 2,000 GB
     - Archive checkpoints (M = 10):              10 x 100 GB = 1,000 GB
     - Model artifacts / scratch (S_scratch):     50 GB
     - Logs and metadata (S_home):                10 GB
     - Usable subtotal:                           500 + 2,000 + 1,000 + 50 + 10 = 3,560 GB
     - 30% capacity headroom:                     3,560 GB x 0.30 = 1,068 GB
     - Total required usable capacity:            3,560 + 1,068 = 4,628 GB (~4.63 TB ~= 5 TB minimum)
  2. Worked Example B — 256-GPU Cluster Multi-Job Sizing:
     - Shared training datasets:                  5 TB (5,000 GB)
     - Active checkpoint pool (2 x 500 GB):       1 TB (1,000 GB)
     - Subtotal before headroom:                  5 TB + 1 TB = 6.0 TB (6,000 GB)
     - 30% capacity headroom:                     6.0 TB x 0.30 = 1.8 TB (1,800 GB)
     - Minimum usable capacity baseline:          6.0 TB + 1.8 TB = 7.8 TB (7,800 GB)
     - Unpruned multi-job explosion warning:      100 jobs x 20 rolling x 0.5 TB = 1,000 TB unless tiered to S3
```

Example B shows why pruning matters. A hundred jobs that each keep twenty rolling checkpoints would need 1,000 TB, so the older copies have to move to S3 or be pruned. Before you sign off on a capacity number, add the thirty percent buffer and check the total against your usable subtotal. The two examples differ in scale, but they follow the same three steps. Add up the parts, add the buffer, and compare the result with what you can buy.

---

## 2. Read, Write, Metadata, and Burst Bandwidth Sizing

![Three stacked boxes listing bandwidth sizing rules: reads at 200 MB/s per GPU, writes as checkpoint size over the pause budget, and metadata opens with headroom.](./img/g-467.jpg)
*Figure 13.8.V. Size reads for the GPU rate, writes for the pause you can tolerate, and metadata for the file open rate.*


### 2.1 Dimension 2: Sustained Read Bandwidth

Picture a GPU utilization graph that looks like a saw blade. The GPUs run hard for a few seconds, then drop to nothing while the data loader catches up. That pattern usually means storage read bandwidth is too low for the job. Read bandwidth has to be sized against whichever of two regimes is more demanding. The first is continuous training sample ingestion. The second is burst model and dataset loading at job start.

For pre-tokenized text LLM pretraining, steady-state read bandwidth is tiny. A 70B Llama-3 model running at forty percent MFU, the share of peak math throughput the training actually uses, on sixty-four H100 GPUs processes roughly sixty thousand tokens per second across the entire cluster. That works out to under a quarter of a megabyte per second of token IDs. For text LLMs, checkpoint writes and startup weight loads dominate the storage design.

For vision, audio, video, and multimodal training, continuous ingestion dominates. A standard engineering baseline is two hundred megabytes per second per GPU. For an eight-GPU node, that comes to 1.6 GB/s. For a 72-GPU Grace Blackwell NVL72 rack, it comes to 14.4 GB/s. The reason the image and video cases look so different from text is simple. Each training sample is much larger, so the same number of samples per second moves far more bytes.

When you measure a real job, start with the data loader. Count the bytes it reads per second while the GPUs are busy, and compare that with the 200 MB/s per GPU baseline. If your measured rate is far above the baseline, the job is bandwidth-bound and the storage design needs to grow. If it is far below, the storage is probably not the limit, and the bottleneck is somewhere else in the pipeline.

Startup reads can be just as heavy when several jobs begin together. Take three jobs that each load a hundred-gigabyte model within thirty seconds. Each job needs about 3.33 GB/s, and the three together need 10.0 GB/s of aggregate read throughput. The arithmetic below checks three filesystems against that number.

```text
Sustained Read Bandwidth & Concurrent Startup Math (AISPE Ch. 5, V15 Ch. 10, V21 Ch. 04):
  - Text LLM ingestion (Llama-3-70B on 64 H100 GPUs at 40% MFU, 989 TFLOPS):
      Tokens/s/GPU ~= (0.40 x 989 x 10^12) / (6 x 70 x 10^9) ~= 940 tokens/s/GPU (~60,000 tokens/s on 64 GPUs)
      At 2-4 B/token = 120-240 KB/s cluster-wide (6 TB tokenized dataset at 1 GB/s takes 6,000 s ~= 1.7 hours)
  - Multimodal / Vision 200 MB/s per GPU rule:
      8-GPU server (DGX H100/B200) = 8 x 200 MB/s  = 1.6 GB/s
      64-GPU cluster (8 nodes)     = 64 x 200 MB/s = 12.8 GB/s
      72-GPU GB200/GB300 NVL72     = 72 x 200 MB/s = 14.4 GB/s (14-20 GB/s operational rack envelope)
  - Concurrent job startup load budget (3 jobs loading 100 GB in 30 s):
      Per-job read = 100 GB / 30 s = 3.3333 GB/s (~3.33 GB/s / 3.3 GB/s) -> 3 jobs = 10.0 GB/s (9.9 GB/s)
      Lustre 24 OSTs x 800 MB/s = 19.2 GB/s (PASSES with 92% headroom)
      BeeGFS 8 nodes x 1.5 GB/s = 12.0 GB/s (PASSES with 20% headroom)
      Single-server NFS         = 2.0 GB/s  (FAILS, 5.0x too slow -> 150-second load stall)
```

The Lustre and BeeGFS lines pass the 10.0 GB/s demand. A single NFS server fails it by a factor of five, which turns a load into a 150-second stall. Before you pick a filesystem, add up the startup load and not just the steady training read rate. A filesystem that looks fine during training can still make every job wait at the door when a new batch starts.

### 2.2 Dimension 3: Checkpoint Write Bandwidth and Two-Tier Async Staging

Every checkpoint is a pause for the whole cluster unless you plan for it. While the write runs, every GPU waits, so the write speed sets how long the pause lasts. During distributed training with mixed-precision AdamW, every parameter needs fourteen bytes of persistent checkpoint state. Active GPU training memory needs sixteen bytes per parameter. For a 70B model, each checkpoint writes 980 GB, or roughly one terabyte.

When the model is sharded with ZeRO-3 or PyTorch FSDP across sixty-four GPUs on eight nodes, each GPU writes a 15.3125 GB shard. Each node writes 122.5 GB. Now picture that write going over a slow network path. A five-hundred-gigabyte checkpoint takes five hundred seconds, and all GPUs stall for that whole time. The fix is not to write faster over the network. The fix is to take the GPUs out of the write path altogether.

The fix is two-tier staging. Each node first copies its shard to local NVMe at 20 GB/s. That drops the synchronous pause twentyfold, to twenty-five seconds for that dump. For a 122.5 GB node shard, the pause is only 6.125 seconds. Background threads then drain the staged files to the warm parallel filesystem and the cold S3 archive while training continues. The GPUs are back at work long before the slow copy finishes.

The two-tier design is easier to picture as a cashier with a fast till and a slow back office. The customer is served at the till and leaves quickly. The paperwork then moves to the back office, where it can take as long as it needs without holding up the line. The local NVMe is the till, and the shared filesystem is the back office. The GPUs only wait at the till.

```text
Checkpoint Write Bandwidth & Two-Tier Staging Math (V15 Ch. 10 & 12, V21 Ch. 04):
  - 70B mixed-precision AdamW state:
      2 B BF16 weights + 4 B FP32 master + 4 B Adam m + 4 B Adam v = 14 B/param x 70B = 980 GB (~1 TB)
      Active training memory (including 2 B BF16 gradients)        = 16 B/param x 70B = 1,120 GB (~1.1 TB)
      Sharded across 64 GPUs (8 nodes): 980 GB / 64 = 15.3125 GB/GPU (~15 GB); 15.3125 x 8 = 122.5 GB/node (~122 GB)
      Weekly volume: 980 GB at 10 GB/s = 98-100 s; every 8h (3/day x 7) = ~21 TB/week; every 24h = ~7 TB/week
  - Smaller 100 GB checkpoint in 300 s (5 min) budget:
      100,000 MB / 300 s = 333.33 MB/s (~333 MB/s) per stream; 8 streams = 2.6667 GB/s (~2.7 GB/s)
      Lustre 24 OSTs x 400 MB/s = 9.6 GB/s write and BeeGFS 8 x 1.5 GB/s = 12.0 GB/s absorb easily
  - Synchronous vs Async Local NVMe Staging (PCIe Gen5 x16 = 64 GB/s, local NVMe RAID = 10-20 GB/s):
      500 GB sync at 1 GB/s = 500 seconds (8.33 min) vs 20 GB/s local NVMe = 25 seconds (20.0x reduction, saves 475 seconds)
      122.5 GB node shard at 20 GB/s = 6.125 seconds (or 12.25 seconds at 10 GB/s, ~10 seconds)
```

The math shows that a 100 GB checkpoint with a 300-second budget is easy for either parallel filesystem. The staging math is what matters for the big checkpoints. Before you choose the checkpoint tier, divide the payload by your time budget and check whether local NVMe can absorb the burst. The weekly volume line in the block is a reminder that the save interval controls the total bytes as much as the size of each save.

### 2.3 Dimensions 4 and 5: Metadata Rate and Burst Overbuild

Think of the metadata server as a front desk. You can have a fast warehouse behind it, but if the desk is overloaded, nobody gets their files. High sequential bandwidth does not help when the Metadata Server is saturated. Every open, close and stat call has to pass through that desk first, even when the file itself is small.

Consider training on 1.2 million small images. Each epoch generates 4.8 million metadata operations, covering opens, closes, and stat calls. At 256 files per batch and 100 batches per second, the raw open rate is 25,600 opens per second. Add the forty percent metadata headroom, and you need 35,840 operations per second. The number of files is what drives the load, not the number of bytes, which is why a dataset of tiny files can crush a server that handles large files easily.

That rate crushes a single NFS server. It causes a forty-seven-minute stall at the start of every epoch. Repackaging is the fix. Pack a thousand small images into each sequential WebDataset `.tar` or TFRecord shard, and you cut metadata operations by three orders of magnitude. The open rate then drops to 25.6 opens per second. The GPUs read one large file in a sequence, and the metadata desk has almost nothing to do.

Checkpoint bursts overlap with ongoing dataset reads, so you cannot size for one in isolation. Apply the 2.0x burst overbuild rule, which adds fifty percent headroom on peak traffic. The arithmetic below shows the metadata and burst numbers side by side.

```text
Metadata IOPS & Burst Overbuild Math (V15 Ch. 10 & Ch. 12):
  - 1.2M small images (100 KB each) per-epoch volume:
      1.2M open() + 1.2M close() + 2.4M stat() = 4.8 million metadata ops/epoch
  - Real-time open rate (256 files/batch x 100 batches/sec):
      Raw rate = 25,600 opens/sec; with +40% metadata headroom = 25,600 x 1.40 = 35,840 ops/sec
      Single NFS (5,000 ops/s) FAILS (5.12x below raw demand; causes ~47-minute epoch-start stall)
      Lustre 1 MDS (50,000 ops/s), 2 MDTs (100,000 ops/s), DNE (500,000+ ops/s), BeeGFS (50,000-100,000 ops/s) PASS
  - WebDataset / TFRecord 1,000x sharding fix:
      25,600 / 1,000 = 25.6 opens/sec (5 TB in 1,000 shards x 100 jobs = 100,000 opens per entire epoch)
  - Burst handling & 2.0x overbuild rule (+50% bandwidth headroom):
      1 GB/s sustained read + 5 GB/s checkpoint burst = 6 GB/s peak
      3 GB/s sustained -> provision 6 GB/s; 10 GB/s sustained -> provision 20 GB/s
```

Before you approve a metadata design, count the files per batch and per epoch. Then decide whether the dataset should be repackaged into shards before you buy more metadata capacity.

A useful check is to compare the cost of the two fixes. Adding metadata servers costs hardware and time to set up. Repackaging costs one pass over the dataset and a small change to the data loader. The cheaper fix is often the one that changes the access pattern rather than the capacity. Repackaging is usually the cheaper fix, because it changes the access pattern rather than the hardware.

When you repackage, keep one rule in mind. Each shard should hold many samples in a fixed order, so the reader can stream through it. Random access into a pile of tiny files is what made the metadata desk overloaded in the first place. A sequential read of a large shard asks the desk for one open and then lets the data flow.

---

## 3. NVIDIA DGX SuperPOD High-Performance Storage Architecture

Suppose your AI factory grows from a few dozen GPUs to several thousand. At that size, you cannot design every rack by hand. The NVIDIA DGX SuperPOD Reference Architecture answers this with a repeatable building block. It standardizes compute, network fabrics, and High-Performance Storage into modular Scalable Units. A Scalable Unit, or SU, is the chunk you copy when the cluster grows.

The reason a reference architecture helps is that it turns a hard design question into a repeatable one. You do not have to invent the storage network each time you add capacity. You add another unit, check that its numbers match the table, and move on. The tables in this section are the numbers that unit is expected to deliver.

### 3.1 DGX GB300 NVL72 vs DGX B200 SuperPOD Scalable Units

The first table compares the two compute building blocks side by side, including the storage NIC and fabric that each one uses. Read the scale rows to see how many GPUs one Scalable Unit holds. A quick way to read the table is to find the row about the Scalable Unit size first, and then check the storage NIC row, because the storage design depends on it.

Think of the two columns as two different kinds of cluster. The GB300 column describes a rack-scale design where the compute and the storage network are built into the same units. The B200 column describes a server-scale design, where the storage fabric is a separate build. Knowing which kind you are buying tells you which row matters most for your storage plan.

| Architectural Attribute | DGX GB300 NVL72 SuperPOD (`superpod-gb300-ra`) | DGX B200 SuperPOD (`superpod-b200-dc`) |
|---|---|---|
| **Compute building block** | **DGX GB300 NVL72 rack:** `72` B300 GPUs + `36` Grace CPUs across `18` compute trays (`2` GB300 Superchips/tray, `900 GB/s` NVLink-C2C) + `9` NVLink switch trays (`18` switch chips, `1.8 TB/s`/GPU NVL5) | **DGX B200 system:** `8` Blackwell B200 GPUs per air-cooled server (`2` systems/rack standard, `4` systems/rack high-density in `48U`/`52U` racks) |
| **Size of 1 Scalable Unit (SU)** | **8 DGX GB300 racks** = **576 GPUs** (`144` compute trays) requiring **1.2 MW TDP** (`8` power shelves/rack x `6` x `5.5 kW` PSUs = `33 kW`/shelf) | Up to **32 DGX B200 systems** = **256 GPUs** requiring **458 kW per SU** (`127` DGX B200 systems = **1,016 GPUs** at `4` SUs, as `1` server is displaced by the UFM appliance) |
| **Maximum scale-out documented** | Up to **16 SUs** = **128 racks** = **9,216 GPUs** (`128` Q3400-RD `800G` IB leaves + `72` spines, `19.2 MW`) | Multi-SU interconnected via common InfiniBand spine and shared High-Performance Storage |
| **Local NVMe scratch per node/tray** | **4 x 3.84 TB (`15.36 TB`) E1.S NVMe in RAID 0** for local staging + **1 x 1.92 TB M.2 NVMe** for OS (`276.48 TB` RAID 0/rack; **2,211.84 TB RAID 0/SU**, `~2.21 PB`) | Local NVMe cache and scratch array per DGX B200 system for dataset caching and async checkpoint staging |
| **Storage NIC & fabric segmentation** | **1 x BlueField-3 (`BF3240`) dual-port `2x400G` DPU** per tray: `1 x 400 Gbps` dedicated to **RoCEv2 Storage Network** + `1 x 200+ Gbps` (`400G` port) to **In-Band Mgmt / NFS** (`1:3` compute leaf blocking: `24x400G` uplinks; `72x400G` non-blocking storage leaves on SN5600D) | Dedicated high-speed storage fabric (RoCEv2 or InfiniBand) separated from compute fabric and out-of-band management |

If you read one row closely, make it the storage NIC row. In the GB300 design, each BlueField-3 DPU gives one 400 Gbps RoCEv2 port to storage alone. That keeps bursty checkpoint writes and GPUDirect Storage DMA streams from competing with cluster control traffic. Kubernetes, Slurm, container image pulls, and NFS home-directory traffic stay on the In-Band management port. As the cluster grows from two Scalable Units to sixteen, the SN5600D Spectrum-4 Ethernet storage fabric scales its non-blocking 400GbE storage links linearly.

The second table shows how the fabric grows as you add Scalable Units. Each step adds Scalable Units, and the storage leaf count grows more slowly than the compute leaf count. That is the part of the design that keeps storage cost from growing as fast as the GPU count.

When you compare the rows, look at the ratio between the GPU count and the storage leaves. The ratio falls as the cluster grows, which is the sign of a design that scales without the storage budget scaling in step.

| SuperPOD Scale (`GB300`) | GPUs | SUs | Compute Leaf Switches (`SN5600D`) | Storage Leaf Switches (`SN5600D`) | Spine Switches (`SN5600D`) | Max Supported Storage Fabric Links |
|---|---|---|---|---|---|---|
| **2-SU Cluster** | 1,152 | 2 | 8 (`4` per SU) | 2 | 4 | **64 x 400GbE** (`25.6 Tbps` = `3.2 TB/s` raw line rate) |
| **4-SU Cluster** | 2,304 | 4 | 16 (`4` per SU, `32` racks, `576` trays, `4.8 MW`) | 2 | 8 | **128 x 400GbE** (`51.2 Tbps` = `6.4 TB/s` raw line rate) |
| **8-SU Cluster** | 4,608 | 8 | 32 (`4` per SU) | 4 | 12 | **256 x 400GbE** (`102.4 Tbps` = `12.8 TB/s` raw line rate) |
| **16-SU Cluster** | 9,216 | 16 | 64 (`4` per SU) | 8 | 24 | **1024 x 400GbE** (`409.6 Tbps` = `51.2 TB/s` raw line rate) |

### 3.2 SuperPOD Standard Tier vs Enhanced Tier

Not every team needs the same storage speed. NVIDIA certifies partner parallel filesystems, such as DDN EXAScaler, WEKA, VAST Data, IBM Storage Scale, NetApp, and Dell, against two High-Performance Storage tiers. Each tier is defined per Scalable Unit and matched to a type of workload. Think of the tiers as two sizes of the same engine, chosen by how hard your jobs pull on the storage.

Start with the question each tier answers. The Standard tier asks whether your compute is the limit and your storage is only a helper. The Enhanced tier asks whether your storage is the limit, because your jobs read and write so much that the helper has become the bottleneck. Answering that question honestly is what keeps the budget right.

| SuperPOD HPS Tier | Workload & Dataset Characterization | `1 SU` Read (`GB/s`) | `1 SU` Write (`GB/s`) | `4 SU` Read (`GB/s`) | `4 SU` Write (`GB/s`) | `16 SU` Read (`GB/s`) | `16 SU` Write (`GB/s`) |
|---|---|---|---|---|---|---|---|
| **Standard Tier** | Concurrent LLM pretraining, fine-tuning, periodic checkpoints, and inference where compute dominates I/O; single-modality datasets fit within local compute memory and NVMe cache | **90 GB/s** | **45 GB/s** | **360 GB/s** | **180 GB/s** | **1,440 GB/s** (`1.44 TB/s`) | **720 GB/s** |
| **Enhanced Tier** | Concurrent multimodal training, frequent large checkpoints, and inference where I/O bounds wall-clock timing; multi-modality datasets exceed local cache and models have billions or trillions of parameters (`3.1111x` / `3.11x` Standard) | **280 GB/s** | **140 GB/s** | **1,120 GB/s** (`1.12 TB/s`) | **560 GB/s** | **4,480 GB/s** (`4.48 TB/s`) | **2,240 GB/s** (`2.24 TB/s`) |

The two tiers serve different kinds of work. The Standard tier suits pretraining and inference where compute, not I/O, sets the pace, and the datasets fit in local memory and NVMe cache. The Enhanced tier suits multimodal training, where the datasets outgrow the cache and the checkpoints are large and frequent.

Three engineering ratios stand out in the SuperPOD storage specification:
- Two-to-one read-to-write asymmetry: Both tiers specify a 2.0x read-to-write bandwidth ratio. That matches the higher sequential read throughput of NVMe flash and erasure-coded filesystems.
- Enhanced-to-Standard step-up: Moving from the Standard tier to the Enhanced tier multiplies the required per-SU storage bandwidth by roughly 3.11x.
- Local NVMe staging buffer: Each DGX GB300 Scalable Unit carries 2,211.84 TB of aggregate local RAID 0 NVMe scratch across its compute trays. That local flash absorbs rank-local checkpoint shards at multi-terabyte-per-second PCIe speeds. The shared RoCEv2 parallel filesystem then drains them asynchronously.

When you pick a tier, start from the workload. If your datasets outgrow the local cache, size against the Enhanced tier. If they fit, the Standard tier is usually enough, and the difference in cost is real.

Teams often ask whether they can start on the Standard tier and move up later. That is possible, but the move is not free. Moving a live pool means re-sizing the fabric and migrating data, and the cluster may stall during the move. It is cheaper to decide early, using the cache-fit question, than to find out in the middle of a training campaign.

---

## 4. Usable-to-Raw Efficiency, Erasure Coding, and Multi-Tier FinOps

![Two side-by-side panels: 3x replication needs 3,000 TB of raw flash for 1 PB usable, while a 146 plus 4 wide stripe needs about 1,027 TB.](./img/g-468.jpg)
*Figure 13.8.V. Erasure coding cuts raw flash by about two-thirds, but each rebuild must still finish within 24 hours.*


### 4.1 Converting Usable TB to Raw Flash TB: Replication vs Erasure Coding

You have sized the usable capacity, including the thirty percent free-space headroom. But disks hold raw terabytes, not usable ones. The gap between the two depends on how the system protects your data. You also need to set aside enough background bandwidth to rebuild a failed drive or sled within twenty-four hours.

```text
Usable-to-Raw Efficiency & 24-Hour Rebuild SLA Math (V15 Ch. 10 & ADC Ch. 9):
  - Erasure coding efficiency:   eta_EC = N / (N + K)
  - Raw flash required:          C_raw  = C_usable / eta_EC = C_usable x (N + K) / N
  - 24-hour rebuild SLA formula: B_rebuild_24h = S_failed_unit / (24 x 3600 s) = S_failed_unit / 86,400 seconds
  - Failed 15.36 TB NVMe drive:  15.36 TB / 86,400 s = 177.78 MB/s minimum sustained rebuild rate
  - Failed 61.44 TB QLC sled:    61.44 TB / 86,400 s = 711.11 MB/s minimum sustained rebuild rate
```

Read the formulas as a pair. The first gives the efficiency of the scheme, and the second turns that efficiency into the raw flash you have to buy. The rebuild lines turn the 24-hour SLA into a minimum rate for each failed unit. The SLA is the service-level target, the time you promise to finish a rebuild.

Put simply, the rebuild rate is the speed that the storage cluster must sustain in the background while it also serves training traffic. If that speed is too low, the rebuild drags on, and the cluster stays exposed to a second failure for longer. The formula gives the least speed that still meets the promise.

The table applies those multipliers to 1,000 TB of usable capacity, so you can compare the schemes side by side.

| Protection Scheme | Example Storage Platform | Data ($N$) + Parity/Mirror ($K$) | Usable-to-Raw Efficiency | Raw Multiplier | Raw Flash Needed for `1,000 TB` (`1 PB`) Usable | Parity / Replica Overhead (`TB`) |
|---|---|---|---|---|---|---|
| **3x Replication** | Ceph Default / HDFS / Early 3FS Metadata | `1 + 2` | **33.33%** | `3.0000x` (`3.0x`) | **3,000.00 TB** (`3.00 PB`) | `2,000.00 TB` |
| **2x Replication** | Lustre / BeeGFS Mirrored Targets | `1 + 1` | **50.00%** (`50.0%`) | `2.0000x` (`2.0x`) | **2,000.00 TB** (`2.00 PB`) | `1,000.00 TB` |
| **6 + 2 Erasure Coding** | WekaFS (`8`-node small cluster) | `6 + 2` | **75.00%** (`75.0%`) | `1.3333x` | **1,333.33 TB** (`1.33 PB`) | `333.33 TB` |
| **8 + 2 Erasure Coding** | Lustre ZFS RAID-Z2 / IBM Storage Scale | `8 + 2` | **80.00%** (`80.0%`) | `1.2500x` | **1,250.00 TB** (`1.25 PB`) | `250.00 TB` |
| **16 + 2 Erasure Coding** | WekaFS (`18+`-node production cluster) | `16 + 2` | **88.89%** | `1.1250x` | **1,125.00 TB** (`1.125 PB`) | `125.00 TB` |
| **146 + 4 Wide Stripe** | VAST Data DASE (QLC + SCM buffer) | `146 + 4` | **97.33%** | `1.0274x` | **1,027.40 TB** (`1.027 PB`) | **27.40 TB** (`2.67%`) |

The spread is wide. For example, 1 PB of usable space on 3x replication needs 3,000 TB of raw flash. The 146 + 4 wide stripe needs only 1.0274x. The protection scheme is therefore a budget decision as well as a reliability one. A wider stripe is cheaper per usable byte, but it also spreads each file across more pieces, so the rebuild and the failure domain both change.

Think of the stripe width as how many pieces a file is cut into. More pieces mean less overhead, because each piece carries a smaller share of the parity, but they also mean more machines are involved in every read and every rebuild. The trade-off is simple to state and easy to underestimate.

Consider what happens when an NVMe drive fails in an erasure-coded pool. The storage cluster rebuilds the lost data strips from the surviving nodes. The rebuild has to finish before further failures exceed the parity count. Rebuilding a 15.36 TB drive within twenty-four hours requires 177.78 MB/s of background throughput. A 61.44 TB sled requires 711.11 MB/s.

Both rebuild streams must fit inside your fifty percent bandwidth headroom. That keeps active GPU training jobs from stalling during a drive replacement. Before you buy raw flash, multiply your usable target by the multiplier for your scheme, then check the rebuild rate against your headroom. If the rebuild rate does not fit, the scheme is too thin for the workload, even if the price looks right.

Keep the rebuild rate in mind as a separate check from the price. A scheme can look cheap on the raw-flash table and still fail the 24-hour target because the rebuild cannot keep up with the drive size. When that happens, the choice is either a wider reserve of spare capacity or a scheme with more parity. Both cost money, so the rebuild check belongs in the first sizing pass, not after the purchase.

### 4.2 Four-Tier Storage Architecture and 3-Year TCO Economics

Storage costs vary enormously by tier. Unit costs span five thousandfold, from local NVMe flash down to deep archive tape. Putting every dataset and historical checkpoint on one tier therefore wastes budget. Production AI factories map each stage of the data lifecycle to one of four tiers instead. A dataset that is read every hour belongs near the GPUs. A compliance copy that is read once a year belongs far away, where it is cheap to keep.

```mermaid
flowchart LR
    T4["Tier 4: Archive (Glacier/Tape)<br/>Hours latency | $0.001/GB-yr"]
    T3["Tier 3: Cold Object (S3/GCS)<br/>50-100ms, 0.1-1GB/s | $0.02/GB-yr"]
    T2["Tier 2: Warm Parallel FS<br/>1-5ms, 1-2GB/s/srv | $0.50/GB-yr"]
    T1["Tier 1: Hot Local NVMe<br/><1ms, 3-7GB/s/drive | $5.00/GB-yr"]
    GPU["GPU HBM Memory<br/>Active Training & Ckpt Gen"]

    T4 <-->|"Compliance retention"| T3
    T3 <-->|"Shard prefetch / Ckpt backup"| T2
    T2 <-->|"Epoch cache / Async ckpt drain"| T1
    T1 <==>|"GDS / PCIe Gen5 DMA"| GPU
```

The table gives each tier's latency, throughput, job role, and cost. It then works a 1.3B model through the tiers, so you can see what each allocation costs.

Each row of the table answers the same four questions. How fast does the tier answer? How much can it deliver? Which part of the workload does it serve? What does it cost per gigabyte per year? Reading across a row answers all four at once, and reading down a column compares the tiers on one property.

| Storage Tier | Media & Representative Systems | Access Latency | Typical Throughput | Primary AI Workload Role | Annual Unit Cost (`$/GB-year`) | Worked `1.3B` Model Allocation & Cost |
|---|---|---|---|---|---|---|
| **Tier 1: Hot** | Local PCIe Gen4/Gen5 NVMe (RAID 0 / Lustre LNet / Weka cache) | **< 1 ms** | **3–7 GB/s per drive** (`15–50+ GB/s`/node) | Current epoch working-set cache and synchronous or async local checkpoint staging | **$5.00 / GB-yr** | `100 GB x $5.00` = **$500 / yr** |
| **Tier 2: Warm** | Parallel Filesystem (Lustre, BeeGFS, WekaFS, VAST, GPFS) | **1–5 ms** | **1–2 GB/s per server** (`10–1,120+ GB/s` cluster) | Active shared training datasets, preprocessed shards, and rolling-$K$ checkpoints | **$0.50 / GB-yr** | `2.5 TB` (`2,500 GB`) `x $0.50` = **$1,250 / yr** |
| **Tier 3: Cold** | Object Storage (AWS S3, GCS, MinIO, Ceph RGW) | **50–100 ms** | **0.1–1 GB/s** per stream | Durable source-of-truth datasets, manifest versions, and periodic (`8h`/`24h`) checkpoint backups | **$0.02 / GB-yr** (S3 Standard `~$0.023/GB-mo` = **$2,300/mo per `100 TB`**) | `5.0 TB` (`5,000 GB`) `x $0.02` = **$100 / yr** |
| **Tier 4: Archive** | Deep Object Archive / Tape (S3 Glacier Deep Archive, LTO) | **Hours** | Batch restore only | Long-term regulatory audit trails and historical release checkpoints | **$0.001 / GB-yr** (`5,000x` cheaper than Hot NVMe) | `10.0 TB` (`10,000 GB`) `x $0.001` = **$10 / yr** |
| **Blended Total** | **4-Tier Lifecycle Pipeline** | **Sub-ms on hot path** | **Matches GPU ingest & ckpt burst** | **Full `17.6 TB` lifecycle footprint** | **$8.81 / TB-month blended** | **`17.6 TB` total = $1,860 / year** |

The cost column drops by a factor of 5,000 from the hot tier to the archive tier.

A helpful way to picture the ladder is a library. The reading room near the desk holds the books people use every day, and the storage room in the basement holds the books read once a year. You would never store the daily books in the basement, and you would never fill the reading room with archive boxes. The four tiers apply the same logic to bytes. Yet only the hot tier connects to the GPUs directly, as the diagram shows. That is why you keep the hot tier small and push cold data down the ladder. The worked allocation shows the effect. Most of the bytes sit on the cheap tiers, and the expensive tier holds only the small working set.

Storage looks small next to the whole factory. Take a 1,200-GPU H100 factory, with a three-year Total Cost of Ownership of 70.2 million dollars. The two million dollars spent on NVMe, NAS, and SAN storage hardware is less than five percent of hardware CapEx. It is under three percent of total TCO. That comparison is useful in a budget meeting, because it shows where storage sits in the whole picture.

The point is not that storage is unimportant. The point is that the scale of the hardware budget is set by GPUs, networks and power. Storage is a supporting part, and the right way to spend on it is to protect the GPU investment, not to shave the storage line on its own.

The same logic applies to cloud Spot instances. An 8xH100 Spot instance can save sixty-five percent compared with on-demand pricing. The catch is that the cloud provider gives only a two-minute warning before it preempts the instance. To keep that discount, your storage pipeline must flush an emergency checkpoint in under two minutes. A discount you cannot protect is not a discount at all.

Picture the spot instance as a seat on a bus that may leave early. The cheap fare is only worth it if you can get off with your bags in the two minutes the driver gives you. Your checkpoint pipeline is the bags. If the flush takes longer than the warning, the discount is paid back as lost compute, and the savings disappear.

The breakdown below shows where the TCO numbers come from. It has three parts: fleet refresh, the 1,200-GPU factory, and Spot resilience.

```text
3-Year AI Factory TCO, Fleet Refresh & Spot FinOps Breakdown (V21 Ch. 04, Ch. 11 & Ch. 12):
  1. 3-Year Fleet Refresh & Lead-Time Planning (464 -> 800 -> 900 GPUs):
     - Year 1: 464 H100 GPUs (400 inference + 64 training at $30K) = $13.9M CapEx
     - Year 2: +60 H200 GPUs at $40K = $2.4M CapEx (vs $1.8M for H100)
     - Year 3: +100 H200 GPUs at $35K = $3.5M CapEx (vs $2.5M for H100 at $25K)
     - Total 3-Yr TCO: $19.8M CapEx + $9.0M OpEx ($3.0M/yr power + staff) = $28.8M across (464x3 + 60x2 + 100x1) = 1,612 GPU-years
     - Amortized cost: $28.8M / 1,612 = $17,866 (~$17.9K / $17.87K) per GPU-year
     - Lead-time rule: 3-9 month supply-chain lead times -> target 70-85% steady utilization (80%+ SM util target)
  2. 1,200-GPU H100 AI Factory 3-Year TCO ($70.2M Total, 1,186.8 PFLOPS BF16 at 989 TFLOPS/GPU, ~9,100 QPS at 7.6 QPS/GPU):
     - 3-Yr CapEx ($44.0M): $36.0M GPUs + $1.5M IB/Ethernet + $2.0M NVMe/NAS/SAN storage + $1.5M power/cooling + $2.0M chassis + $1.0M labor
     - 3-Yr OpEx ($26.2M):  $2.15M electricity (680 kW avg, 1.35 PUE) + $13.5M staff (30 FTEs at $150K/yr) + $6.0M maint + $3.0M WAN + $1.5M software
     - Unit economics:      $70.2M / 3,600 GPU-yrs = $19.5K/GPU-yr ($10.0K GPU CapEx + $7.3K OpEx + $2.2K non-GPU HW); $19.7K/PFLOP-yr;
                            408 GPUs serving 2,000 QPS (25.9B tokens/day at $18.1K/day) = $0.70 / million tokens
     - Storage share:       $2.0M storage CapEx = 4.55% of $44.0M CapEx and 2.85% of $70.2M 3-year TCO
     - 1 PB (1,000 TB) storage 3-Yr TCO: $2.0M CapEx + 3 x $200K/yr maint + 3 x $56,764.80/yr power (40 kW, 1.35 PUE, $0.12/kWh)
                            = $2,770,294.40 total 3-year TCO = $76.95 / TB-month
  3. Cloud Spot Instance Resilience (p5.48xlarge 8xH100):
     - Spot = $21/hr ($2.63 / $2.625 per GPU-hr, $18.9K/GPU-yr over 300 days) vs On-Demand = $60/hr ($7.50/GPU-hr, $54K/GPU-yr)
     - Discount = 65.0% savings ($35.1K/GPU-yr), gated by 2-minute (120-second) spot eviction warning at
       http://169.254.169.254/latest/meta-data/spot/instance-action
```

The Spot line is the one to remember. The two-minute warning is the deadline for your checkpoint flush. Before you move a dataset down a tier, check how often your jobs read it and how fast they need it back.

For a spot-based training plan, the same check applies to the checkpoint tier. If the checkpoint must come back within a short window after an eviction, the tier that holds it must be fast enough to both accept the write and serve the restore. A dataset that is read every hour cannot sit on a tier that takes hours to restore.

When you move data down the tiers, write down the expected read frequency and the acceptable wait for each dataset. Hot data needs a tier that answers in milliseconds, while archive data can wait for a batch restore. Matching those two numbers is what keeps the cost low without slowing the people who need the data.

---

## 5. Production Readiness Checklist and End-to-End Cluster Sizing Walkthrough

Before you call an AI storage design ready for production, check two things. The first is the sizing worksheet, with its numbers. The second is an operational checklist that covers all seven layers of the data path. Platform teams need both before the first real job runs. A design can look right on paper and still fail on the first busy night, which is why the checklist exists.

The checklist is most useful when a team runs it together. The storage engineer owns the capacity and fabric gates, the platform engineer owns the striping and checkpoint gates, and the training team owns the telemetry gate. Walking through the six gates in one room catches the gaps that each group would miss on its own.

A short review meeting works well for this. Each owner reads the gates they are responsible for, shows the tool output, and names the number that gives them confidence. Gaps tend to appear in the handoff between owners, and a shared table makes those handoffs visible before the first job runs.

### 5.1 Worked Sizing Walkthrough: 256-GPU Distributed Training Cluster

Suppose you are asked to architect the storage layer for a 256-GPU distributed training cluster. The cluster has shared training datasets, model checkpoints, and up to a hundred concurrent training jobs planned across research teams. The walkthrough below works through it in three steps.

The first step is capacity. The active working set is five terabytes of datasets plus one terabyte of active checkpoint buffers. Adding thirty percent headroom gives a 7.8 TB minimum usable baseline. Enforce an automated lifecycle policy that keeps two rolling checkpoints per active job on warm flash, and tiers older checkpoints to cold S3 object storage. The policy is what stops the capacity number from growing with time.

For the hardware, provision a twelve-node Lustre cluster. It has eight OST storage nodes, two MDS metadata nodes, one backup MDS, and one MGS management node. Using twelve-terabyte enterprise NVMe SSDs per OST provides 96 TB raw and 80 TB usable capacity.

The second step is bandwidth. Loading the dataset across concurrent job shards within sixty seconds requires 8.3 GB/s of sustained read bandwidth. With fifty percent headroom, that becomes 10 to 15 GB/s. Absorbing 5 GB/s checkpoint bursts alongside ongoing reads requires 8 to 10 GB/s of sustained write bandwidth. A 24-OST Lustre layout that delivers 19.2 GB/s read and 9.6 GB/s write satisfies both targets comfortably.

The third step covers metadata and payback. Packaging the dataset into a thousand WebDataset `.tar` shards caps epoch-start file opens at a hundred thousand across all jobs. That stays well inside the ceiling of two Lustre MDTs. At roughly a hundred thousand dollars CapEx plus ten thousand dollars per year maintenance, the storage tier costs less than three percent of the annual compute wasted if an undersized NAS stalls the cluster.

Run the same three checks, capacity, bandwidth, and metadata, against your own cluster before you commit to a layout. The numbers in this walkthrough are a worked example, so swap in your own datasets, job counts and drive sizes before you trust them.

Read the walkthrough as a template. It shows the order of the arithmetic, from capacity to bandwidth to metadata, and each step feeds the next. When you change one input, such as the job count, trace the change through all three steps, because a larger job count can push the metadata and the bandwidth limits at the same time.

### 5.2 Production AI Storage Deployment Checklist

The checklist turns the sizing work into six gates. Each gate names the requirement and the tool that proves it. Read the table as a sign-off list, not as a reference you skim. A gate you cannot verify with the listed tool is not passed, even if the design looks correct.

Use the verification column as the definition of done. If the team cannot run the named tool on the production system, the gate is still open. That rule feels strict, but it stops a design from passing on the strength of a diagram alone.

| Verification Domain | Production Gate / Requirement | Verification Tool / Metric |
|---|---|---|
| **1. Seven-Layer Data Path & GDS** | Benchmark media, storage server, fabric, client FS, page cache, CPU RAM, PCIe, and GPU HBM independently; confirm `PHB` or better topology for GDS and verify zero CPU bounce copies | `nvidia-smi topo -m`, `perf record` (absence of `__memcpy_avx2`), `/proc/driver/nvidia-fs/stats`, `nvidia-smi dmon -s t` |
| **2. Capacity & Target Balance** | Reserve **30% capacity headroom** (alert at `75%`, hard gate before **90% fill**); keep all OST or `beegfs-storage` targets within **±5% fill** (`> 10%` spread triggers migration) | `lfs df -h`, `lfs df -i`, `beegfs-ctl --listtargets --nodetype=storage --spaceinfo` |
| **3. Metadata & Small-File Sharding** | Size MDS and MDT count against **peak epoch-start ops/sec + 40% headroom**; repackage datasets with `> 100K` small files into WebDataset or TFRecord shards (`1,000x` ops reduction) | `strace -c -e openat`, `beegfs-ctl --serverstats --nodetype=meta`, `lctl get_param mdt.*.md_stats` |
| **4. Directory Striping at Creation** | Configure wide stripe patterns (`lfs setstripe -c -1 -S 4M` or `beegfs-ctl --setpattern --chunksize=2M --numtargets=12`) on `/checkpoints` and `/datasets` **before** files are written | `lfs getstripe /lustre/checkpoints`, `beegfs-ctl --getentryinfo /beegfs/checkpoints` |
| **5. Async Two-Tier Checkpointing** | Stage sharded checkpoints (`14 B/param`) to **local NVMe** first (`6–25 s`), write to temp names plus atomic rename, verify SHA-256 manifest checksums, and test multi-node restore RTO | Local NVMe eviction daemon, `sha256sum -c manifest.sha256`, end-to-end restore drill on altered node count |
| **6. Correlated GPU + Storage Telemetry** | Join GPU SM utilization (`DCGM_FI_DEV_GPU_UTIL`), DataLoader queue depth, OST throughput, and MDS latency (`< 5 ms`) on a single dashboard to price idle-GPU-hours during the worst `60 s` of each epoch | Prometheus + Grafana (`dcgm-exporter` + `node_exporter` + Lustre/BeeGFS/WEKA exporters) |

> **dcgm-exporter 4.9.0 version note.** dcgm-exporter 4.9.0 (2026-11-06) renamed many default metrics and changed some units. For example `DCGM_FI_DEV_GPU_UTIL` (percent) became `DCGM_FI_DEV_GPU_UTIL_RATIO` (0 to 1), and `DCGM_FI_DEV_FB_USED` (MiB) became `DCGM_FI_DEV_FB_USED_BYTES`. The metric names in this chapter are the 4.8.x names. On a 4.9.0 exporter use the [full mapping in 17.4](../part-17-operations/04-dcgm-exporter-and-interpreting-gpu-metrics.md#14-what-dcgm-exporter-490-renamed), and change thresholds together with the unit.

Gate 6 is the one that ties everything together. It lets you put a price on idle GPU hours and trace them back to the storage numbers you sized. If the other five gates pass and gate 6 fails, the design is sound on paper but nobody can prove what the stall costs.

Gate 6 also gives you the feedback loop for the rest of the platform. Once the stall cost is measured, each later change to the storage design can be judged by the number it moves. Without that gate, every debate about storage ends in opinion.

---

## Commands and configurations that matter

The commands below were not run on live hardware. Check each one against your own cluster and storage layout before you rely on its output.

Run the commands in order from the top of each group. The first commands read state without changing it. The stripe command is the only one that changes a directory, and it affects only files written after it runs. Keep that difference in mind before you run anything on a shared path. The comments in each block mark the purpose of the command, so you can pick the one that matches the question in front of you.

Before you run any benchmark on a production pool, check with the owners of that pool. A large sequential read or a write burst can slow other users, and a checkpoint benchmark writes real bytes that someone must later clean up. Start on a scratch directory, and keep the test small until you know what it does to the system.

A small test also gives you a baseline. Once you know the number a quiet system produces, you can tell later whether a slowdown came from the pool or from a change you made.

### 1. Auditing Usable Capacity, Inode Headroom, and Target Skew

```bash
# (untested here) Verify Lustre OST and MDT capacity and inode fill (keep capacity < 85-90% and balanced within +/-5%)
lfs df -h /mnt/lustre
lfs df -i /mnt/lustre

# (untested here) Verify BeeGFS storage target fill balance and metadata server ops/sec + latency (< 5 ms)
beegfs-ctl --listtargets --nodetype=storage --spaceinfo
beegfs-ctl --serverstats --nodetype=meta --names

# (untested here) Pre-configure directory stripe patterns BEFORE writing checkpoints or dataset shards
lfs setstripe -S 4M -c 16 /mnt/lustre/checkpoints
beegfs-ctl --setpattern --chunksize=2M --numtargets=12 /mnt/beegfs/checkpoints
```

These checks answer one question each. The capacity command shows how full the pool is. The inode command shows whether you are running out of file slots, which can fail a save even when bytes remain. The target commands show whether one target is carrying more than its share. The stripe commands set the layout for the directories you are about to fill.

### 2. Measuring Sustained Read/Write Bandwidth and Metadata IOPS with `fio` and `gdsio`

The next group measures the numbers you sized earlier. Run the `fio` jobs to check read and write bandwidth, the `gdsio` pair to compare GPUDirect Storage with a CPU bounce buffer, and `strace` to count file opens. Compare the output with the figures you worked out in sections 1 and 2.

```bash
# (untested here) Benchmark multi-stream sequential read bandwidth (simulating 8 DataLoader workers reading 4 MiB chunks)
fio --name=seq_read_sizing \
    --directory=/mnt/lustre/benchmark \
    --rw=read --bs=4M --direct=1 --ioengine=libaio \
    --iodepth=16 --numjobs=8 --size=16G --group_reporting

# (untested here) Benchmark burst checkpoint write bandwidth (simulating 8 GPU ranks flushing 15.31 GB ZeRO-3 shards)
fio --name=ckpt_write_burst \
    --directory=/nvme/staging_cache \
    --rw=write --bs=4M --direct=1 --ioengine=libaio \
    --iodepth=8 --numjobs=8 --size=16G --end_fsync=1 --group_reporting

# (untested here) Compare GPUDirect Storage (-x 0, direct DMA) vs CPU bounce buffer (-x 2) read bandwidth
/usr/local/cuda/gds/tools/gdsio -f /mnt/vast/train/shard-000.bin -d 0 -w 4 -s 10G -i 1M -x 2 -I 0
/usr/local/cuda/gds/tools/gdsio -f /mnt/vast/train/shard-000.bin -d 0 -w 4 -s 10G -i 1M -x 0 -I 0

# (untested here) Profile file-open metadata rate of a live training process to catch unsharded small-file storms
strace -f -c -e trace=openat,stat,newfstatat -p $(pgrep -n -f train.py)
```

Run the benchmarks on a quiet system if you can. A busy filesystem gives you a number that reflects the neighbors, not the pool. The `gdsio` pair is the most revealing, because the only difference between the two lines is the path the data takes. If the CPU bounce path is close to the direct path, check whether GPUDirect Storage is really in use.

A common surprise is that the direct path and the bounce path look similar, and the reason is a configuration problem, not a hardware limit. The GPUDirect Storage driver may not be loaded, or the filesystem may not support the direct path. Confirm the setup first, and then trust the comparison.

### 3. Executing the Deterministic Capacity, SuperPOD, and TCO Calculator

The last command runs the chapter's pure-stdlib verification lab, which needs no packages beyond Python itself.

```bash
# Run the Chapter 13.8 pure-stdlib verification lab (26 self-checks)
python3 -B code/part13/storage_capacity_cost_planning_lab.py
```

---

## How it fails

A job slows down, and the dashboard shows nothing obvious. The table lists six failure modes that show up in AI storage. You can use it as a troubleshooting map when a job slows down. For each one it gives the symptom you see, the root cause, the command that confirms it, and the architectural fix.

| Failure Mode | Observable Symptom | Root Cause | Diagnosis Command | Architectural Fix |
|---|---|---|---|---|
| **1. The 90% Fill Fragmentation Cliff** | Checkpoint write time jumps `3x–5x` (`78 s -> 350 s`) or jobs crash with `ENOSPC` even though `df -h` shows `12%` free space on the cluster | Unbalanced OST or storage targets (one target hits `92–100%` while others sit at `65%`) or failure to reserve **30% capacity headroom** | `lfs df -h` or `beegfs-ctl --listtargets --spaceinfo` (check max spread `> 10%`) | Enforce `30%` free-space headroom (`< 75–80%` steady fill); automate rolling-$K$ checkpoint pruning; run `lfs_migrate` or `beegfs-ctl --migrate` on skewed targets |
| **2. Epoch-Start Metadata Storm (`47`-Minute Stall)** | GPU SM utilization drops to `0%` for `30–47 minutes` at the start of every epoch; storage network bandwidth is `< 100 MB/s` while MDS CPU is `100%` | Dataset stored as millions of raw `100 KB` JPEGs (`25,600–200,000+` opens/sec) exceeding the `50,000` ops/sec per-MDS ceiling | `strace -c -e openat -p <PID>` and `beegfs-ctl --serverstats --nodetype=meta` (latency `> 20 ms`) | Repackage small files into WebDataset `.tar` or TFRecord shards (`1,000x` metadata reduction to `25.6` ops/sec) and scale out MDS/MDT nodes with `+40%` headroom |
| **3. Concurrent Checkpoint + Read Collision** | Training step time doubles across all jobs whenever a large `70B` job saves its `980 GB` checkpoint | Storage bandwidth was sized for average read (`3 GB/s`) without the **2.0x burst overbuild (+50% headroom)** for `5 GB/s` checkpoint bursts | Correlate `DCGM_FI_DEV_GPU_UTIL` dips with storage fabric RoCEv2 or IB port saturation (`ethtool -S`, `perfquery`) | Stage checkpoints to local NVMe (`122.5 GB`/node in `6.1–12.2 s` at `10–20 GB/s`), drain asynchronously at throttled rate, and overbuild shared bandwidth `2.0x` |
| **4. Spot Instance Eviction Checkpoint Loss** | Preemptible or Spot training job (`8xH100` at `$21/hr`) loses `4–8 hours` of compute on eviction because its emergency checkpoint write times out | AWS or GCP spot termination gives only **120 seconds (2 minutes)** warning, but synchronous `980 GB` write at `2 GB/s` takes `490 seconds` | Inspect spot termination handler logs (`169.254.169.254/latest/meta-data/spot/instance-action`) and checkpoint write duration | Poll spot metadata every `5 s`; on eviction signal, flush sharded PyTorch DCP state to **local NVMe** or high-speed parallel tier sized for `< 30–60 s` completion |
| **5. Local NVMe Cache Eviction Thrashing** | Training runs fast in Epoch 2 (`2.1 min` wait, `98.2%` hit rate) but slows down in Epoch 3+ (`3.5+ min` wait) with heavy S3 or NAS re-downloads | Local NVMe cache occupancy crosses **85% fill** (`88%+`), causing LRU eviction of early-epoch shards before the next epoch reads them | Monitor local `/nvme/cache` capacity (`df -h /nvme`) and per-epoch cache hit counters | Partition dataset shards deterministically per rank (`my_files = all_files[rank::world_size]`) so each node's slice fits within `< 80%` of its local NVMe (`15.36 TB` on GB300) |
| **6. Degraded Erasure Rebuild Starving GPUs** | A single failed `15.36 TB` or `61.44 TB` NVMe drive causes a `25%` drop in training throughput for `24–48 hours` | Storage cluster prioritizes parity reconstruction (`177.78–711.11 MB/s` per failed unit) without reserved rebuild bandwidth headroom | Check storage array rebuild progress and client read latency (`gdsio` / `ioping`) during degraded mode | Reserve **50% bandwidth headroom** and spare capacity so `24`-hour rebuilds (`177.78 MB/s` per `15.36 TB`) run inside the headroom envelope without throttling GPU reads |

Notice how often the headroom rules appear in the fix column. Each one traces back to a dimension you sized earlier in this chapter.

That link is the main lesson of the table. A storage problem rarely appears as a storage graph. It appears as a GPU that waits, a job that runs late or a save that never finishes, and the headroom rule is the thing that tells you where to look first. Keep that link in mind when a dashboard looks calm but a job still runs slowly. That habit saves time on every incident. Start with the symptom you see, find the row, and work from its diagnosis command.

Many incidents have more than one cause. A save can be slow because of a nearly full target and also because a rank is a straggler. When two rows match, collect the evidence for both, fix the one with the larger effect first, and then check the other. A fix that is not tied to a sized dimension is usually a guess, and a guess can cost more than the problem.

When you read the table, ask two questions for each row. Does the symptom match what you see on the dashboard? Does the diagnosis command confirm the cause? Only when both answers are yes should you act on the fix in the last column. Acting on a fix before confirming the cause is how a storage incident becomes a longer incident.

---

## Hands-on lab

### Lab Venue and Objectives

You will run this lab in a local Python 3 environment. It uses no external packages, so any machine with Python 3 can run it. The lab runs `code/part13/storage_capacity_cost_planning.py` and `code/part13/storage_capacity_cost_planning_lab.py`.

The lab checks the quantitative models in this chapter. The checks cover six-dimension capacity, bandwidth, metadata, and burst sizing. They also cover NVIDIA DGX SuperPOD GB300 and B200 Standard versus Enhanced HPS sizing. The rest of the checks cover replication versus erasure coding raw flash and rebuild math, four-tier storage placement, and three-year TCO with idle-GPU stall ROI. Each check is a number you can recompute by hand, which is the point of the exercise.

If you can reproduce a check on paper, you understand the model behind it. If you cannot, the code is doing something you have not yet learned, and that gap is worth closing before you trust the lab for a purchase decision.

### Step 1: Run the Verification Lab

Run the lab with the command below. Its output tells you whether the chapter's numbers reproduce on your machine.

If the output matches the expected block, you have confirmed that the chapter's arithmetic is internally consistent. That does not prove the hardware will behave the same way, so treat the lab as a check on the math and the benchmarks as the check on the hardware.

```bash
python3 -B code/part13/storage_capacity_cost_planning_lab.py
```

### Expected Output

If the lab works, the output looks like the block below. You should see one PASS line per model and a final summary line.

```text
=== Chapter 13.8 Lab: Capacity, Performance and Cost Planning ===
  [PASS] 1. Headroom rules reserve 30% capacity (<90% fill), 50% bandwidth (2.0x burst overbuild), 40% metadata, and <=24h rebuild SLA
  [PASS] 2. V15 Ch. 10 1.3B-model usable capacity: 500 GB dataset + 2,000 GB rolling + 1,000 GB archive + 50 GB artifacts + 10 GB logs = 3,560 GB + 30% (1,068 GB) = 4,628 GB
  [PASS] 3. V15 Ch. 10 256-GPU cluster interview baseline: 5,000 GB dataset + 1,000 GB checkpoints + 30% headroom (1,800 GB) = 7,800 GB (7.8 TB)
  [PASS] 4. Per-GPU 200 MB/s ingestion requires 1.6 GB/s per 8-GPU node and 14.4 GB/s (14-20 GB/s envelope) per 72-GPU GB200/GB300 NVL72 rack (AISPE Ch. 5)
  [PASS] 5. V15 Ch. 10 read bandwidth: 3 concurrent jobs loading 100 GB in 30 s require 3.3333 GB/s/job = 10.0 GB/s (Lustre 24 OSTs = 19.2 GB/s and BeeGFS 8 nodes = 12.0 GB/s pass; NFS 2.0 GB/s fails)
  [PASS] 6. V15 Ch. 10 checkpoint write budget: 100 GB checkpoint in 300 s (5 min) requires 333.33 MB/s (2.6667 GB/s across 8 parallel streams vs 9.6 GB/s Lustre write capacity)
  [PASS] 7. V21 Ch. 04 70B Llama mixed-precision AdamW checkpoint is 14 B/param = 980 GB (16 B/param = 1,120 GB training memory), sharded across 64 GPUs = 15.3125 GB/GPU and 122.5 GB/node
  [PASS] 8. V15 Ch. 12 synchronous 500 GB checkpoint at 1 GB/s stalls training for 500 s vs 25 s when staged asynchronously to local NVMe at 20 GB/s (20.0x stall reduction)
  [PASS] 9. V15 Ch. 10 burst handling: 1 GB/s sustained read + 5 GB/s checkpoint burst = 6 GB/s peak; 2.0x overbuild rule sizes 3 GB/s -> 6 GB/s and 10 GB/s -> 20 GB/s
  [PASS] 10. V15 Ch. 10 metadata sizing: 1.2M small images generate 4.8M ops/epoch and 25,600 opens/sec (35,840 ops/sec with 40% headroom; Lustre/BeeGFS 50K pass, NFS 5K fails; WebDataset cuts ops 1,000x to 25.6/s)
  [PASS] 11. SuperPOD Standard Tier delivers 90 GB/s read and 45 GB/s write per SU (360 GB/s read and 180 GB/s write for 4 SUs)
  [PASS] 12. SuperPOD Enhanced Tier delivers 280 GB/s read and 140 GB/s write per SU (1,120 GB/s read and 560 GB/s write for 4 SUs; 3.1111x Standard Tier)
  [PASS] 13. DGX GB300 SuperPOD SU has 8 NVL72 racks (576 GPUs, 144 compute trays, 15.36 TB RAID0 NVMe/tray = 2,211.84 TB/SU, 1.2 MW TDP) and scales to 16 SUs (128 racks, 9,216 GPUs, 1024x400GbE)
  [PASS] 14. DGX B200 SuperPOD SU has up to 32 DGX B200 systems (256 GPUs, 458 kW/SU) and 127 systems (1,016 GPUs) at 4 SUs with 1 system displaced by UFM (`superpod-b200-dc`)
  [PASS] 15. 2x replication (1+1) has 50.0% efficiency (2.0x raw multiplier) and 3x replication (1+2) has 33.33% efficiency (3.0x raw multiplier)
  [PASS] 16. WekaFS 6+2 (75.0%), Lustre/ZFS 8+2 (80.0%), WekaFS 16+2 (88.89%), and VAST 146+4 (97.33%) cut raw flash required for 1,000 TB usable from 2,000-3,000 TB down to 1,333.33-1,027.40 TB
  [PASS] 17. Rebuilding a failed 15.36 TB NVMe drive within the 24-hour SLA requires at least 177.78 MB/s of sustained background rebuild bandwidth (711.11 MB/s for a 61.44 TB drive/node)
  [PASS] 18. Four-tier storage unit costs span 5,000x: Hot NVMe ($5/GB-yr), Warm Parallel FS ($0.50/GB-yr), Cold Object S3 ($0.02/GB-yr or $0.023/GB-mo = $2,300/mo per 100 TB), and Archive ($0.001/GB-yr)
  [PASS] 19. V15 Ch. 10 1.3B-model 4-tier storage budget: 100 GB Hot ($500) + 2.5 TB Warm ($1,250) + 5 TB Cold ($100) + 10 TB Archive ($10) = $1,860/year across 17.6 TB ($8.81/TB-month blended)
  [PASS] 20. V15 Ch. 10 128-GPU A100 cluster costs $435/hr ($51/hr power + $384/hr lease); a 10% data stall (2.4 hr/day) wastes $1,044/day ($381,060/yr, ~$380K/yr), paying back a $100K storage upgrade in 95.79 days
  [PASS] 21. V15 Ch. 10 cost-per-GPU-hour comparison: Option A (5% stall = $2,784/hr = $24.4M/yr) vs Option B (1% stall = $558/hr = $4.9M/yr + $0.6M storage = $5.5M/yr) saves $18.9M/year
  [PASS] 22. V21 Ch. 12 1,200-GPU AI Factory 3-year TCO is $70.2M ($44.0M CapEx + $26.2M OpEx = $19.5K/GPU-yr), where $2.0M storage CapEx is only 4.55% of CapEx and 2.85% of 3-year TCO
  [PASS] 23. 1 PB (1,000 TB) parallel storage with $2.0M CapEx, $200K/yr maintenance, and 40 kW power (1.35 PUE, $0.12/kWh = $56,764.80/yr) has a $2,770,294.40 3-year TCO ($76.95/TB-month)
  [PASS] 24. V21 Ch. 11 3-year hardware refresh (464 GPUs Yr1 + 60 GPUs Yr2 + 100 GPUs Yr3 = 1,612 GPU-years; $19.8M CapEx + $9.0M OpEx = $28.8M TCO) amortizes to $17.87K (~$17.9K) per GPU-year
  [PASS] 25. V21 Ch. 12 spot instance resilience: $21/hr spot vs $60/hr on-demand (8xH100 p5.48xlarge) saves 65.0% ($2.625 vs $7.50/GPU-hr), bounded by the checkpoint interval on 2-minute eviction warning
  [PASS] 26. Input validation rejects non-positive SuperPOD SU counts, unsupported tiers, and negative capacity inputs

Summary: 26 passed, 0 failed
```

A FAIL line means one of the chapter's models does not reproduce on your machine. Find that check and recheck its inputs before you move on to the exercises. Most failures come from a changed input or a units slip, not from the model itself.

Units are the most common trap. Megabytes and gigabytes, bits and bytes, per second and per hour all look similar on a page. When a check fails, write down the units of every input before you change anything else.

---

## Common first mistakes

1. Sizing storage for average bandwidth instead of the worst sixty seconds of every epoch: It is tempting to divide the dataset size by the epoch duration and buy a slow NAS. The trouble comes at epoch startup or during a synchronous checkpoint burst. At those moments the NAS saturates and leaves millions of dollars of GPUs sitting idle. Average numbers hide the peaks that actually stall the cluster.

This is the same lesson as the epoch-start storm. A chart of the average shows a calm storage system, while the stall happens in a short window that the average smooths away. Look at the worst minute, not the mean, when you test a design.
2. Confusing raw flash capacity with usable capacity under the ninety percent fill limit: Suppose you order one petabyte of raw flash under two-way replication. You get half a petabyte of formatted space. Subtract the mandatory thirty percent free-space headroom, which keeps fill away from the ninety percent limit, and the safe usable capacity is only about 385 TB.
3. Treating local NVMe RAID 0 scratch as durable storage: Think of local NVMe drives as ephemeral hot caches. They hold active epoch shards and asynchronous checkpoint staging. If a compute tray or power shelf fails before the background daemon flushes the checkpoint to shared storage, that unflushed state is lost. Always keep at least the last two verified checkpoints on durable shared storage before you delete local copies.
4. Confusing active training memory with persistent checkpoint size: The two numbers look alike, but they are not the same. Mixed-precision AdamW holds sixteen bytes per parameter in GPU HBM during backprop, because two-byte BF16 gradients are present. A checkpoint omits those gradients, so it stores fourteen bytes per parameter. Quoting the wrong one makes either the memory plan or the storage plan wrong.
5. Evaluating storage CapEx in isolation from idle-GPU opportunity cost: Rejecting an eighty to hundred thousand dollar parallel filesystem upgrade can look like saving money. But if you allow a five to ten percent data stall on a 128-GPU cluster, you waste hundreds of thousands to millions of dollars per year in idle GPU compute.

Before you approve a storage purchase, check the cost of idle GPUs next to the price of the hardware.

A short habit helps here. Before the purchase meeting, write the idle-GPU cost on the same slide as the hardware price. When both numbers sit side by side, the decision usually becomes clear within a few minutes, and the team stops arguing about the price of disks alone.

The same slide is useful after the purchase too. When the stall figure drops, the team can see the return on the money in the same units they used to justify it.

---

## Exercises

Work through these six exercises with the lab script open. Each one names a function or model that already exists in the chapter's code, so you can check your hand arithmetic against the lab output. Do the arithmetic on paper first, then compare.

Writing each step on paper also helps you notice when an input looks wrong, such as a capacity that is smaller than the dataset it has to hold.

1. Start with the 1.3B-parameter run. Call `calculate_usable_capacity_plan()` and note the subtotal. Next, note the thirty percent headroom. Then note the total usable capacity.
   Call `evaluate_four_tier_storage_budget()` next. What is the annual cost? What is the blended monthly rate across the four tiers? Finally, find the monthly cost of S3 Standard.
2. Your cluster has to read data fast enough to keep every GPU busy. Start with 200 MB/s per GPU. Work out the sustained read bandwidth for an eight-GPU node. Do the same for a 64-GPU cluster. Then do the same for a 72-GPU NVL72 rack.
   Next, test three concurrent jobs. Each job loads 100 GB in thirty seconds. Check whether Lustre, BeeGFS, and NFS can carry that load. Then calculate the per-epoch metadata operations. Find the peak opens per second. Calculate the MDS capacity you need with forty percent headroom. Finally, calculate the sharded rate after WebDataset packaging.
3. A 70B model trains across sixty-four GPUs on eight nodes. Calculate the total checkpoint size. Next, calculate the training memory. Then find the per-GPU shard. Find the per-node shard too.
   Now compare a synchronous network write with local NVMe staging. Work out the node staging time. Finally, apply the burst overbuild rule.
4. Call `size_superpod_storage_by_su()` for a DGX GB300 NVL72 build. Read off the racks and the GPUs. Then read off the compute trays. Next, find the local RAID 0 NVMe scratch, the TDP, and the storage fabric links. Last, compare the Standard and Enhanced bandwidth.
   Switch to DGX B200 next. Work out the systems, GPUs, and power for one Scalable Unit. Then do the same for four Scalable Units. Finally, account for the UFM appliance, which displaces one server.
5. Your team needs one petabyte of usable capacity. Call `calculate_raw_from_usable_capacity()` for that target. Read off the efficiency and the raw multiplier. Then read off the required raw flash and the parity or mirror overhead.
   Repeat this for each replication and erasure coding scheme in the table. A drive or sled has failed, and you must rebuild it within twenty-four hours. Calculate the minimum sustained rebuild bandwidth you need.
6. Your budget owner asks what a 128-GPU A100 cluster costs. Start with the hourly burn rate. Next, calculate the ten percent stall waste. Then work out the upgrade payback period.
   Compare Option A with Option B. Find the annual savings. Then compute the per-GPU-year cost. Next, find the storage share of CapEx and of TCO. Calculate the three-year TCO of parallel storage. Work out the fleet refresh amortization. Finally, find the Spot instance percentage savings.

```text
Exercise Input Parameters & Expected Verification Targets (code/part13/storage_capacity_cost_planning_lab.py):
  - Ex 1 (Capacity/Tiers): 1.3B model = 500 GB dataset + 2,000 GB rolling + 1,000 GB archive + 50 GB artifacts + 10 GB logs = 3,560.0 GB subtotal + 1,068.0 GB (30%) = 4,628.0 GB (4.628 TB ~= 5 TB).
                           4-tier budget: $500 (100 GB Hot) + $1,250 (2.5 TB Warm) + $100 (5 TB Cold) + $10 (10 TB Archive) = $1,860.00/yr across 17.6 TB ($8.81/TB-mo); 100 TB S3 at $0.023/GB-mo = $2,300.00/mo.
  - Ex 2 (Read/Metadata):  200 MB/s/GPU -> 1.6 GB/s (8 GPUs), 12.8 GB/s (64 GPUs), 14.4 GB/s (72-GPU NVL72). 3 jobs x 100 GB / 30 s = 10.0 GB/s (3.3333 GB/s/job): Lustre 19.2 GB/s & BeeGFS 12.0 GB/s pass, NFS 2.0 GB/s fails.
                           1.2M images = 4,800,000 ops/epoch, 25,600 opens/s, +40% headroom = 35,840.0 ops/s; 1,000x WebDataset sharding = 25.6 opens/s.
  - Ex 3 (Ckpt/Burst):     70B AdamW = 980.0 GB (14 B/p) vs 1,120.0 GB (16 B/p); across 64 GPUs = 15.3125 GB/GPU and 122.5 GB/node (6.125 s at 20 GB/s).
                           500 GB sync at 1 GB/s = 500.0 s vs 25.0 s at 20 GB/s (20.0x reduction, saves 475 s). 2.0x overbuild: 3 GB/s -> 6.0 GB/s, 10 GB/s -> 20.0 GB/s.
  - Ex 4 (SuperPOD HPS):   GB300 1 SU = 8 racks, 576 GPUs, 144 trays, 2,211.84 TB NVMe, 1.2 MW, Std 90/45 GB/s, Enh 280/140 GB/s; 4 SUs = 32 racks, 2,304 GPUs, 576 trays, 4.8 MW, Std 360/180 GB/s, Enh 1,120/560 GB/s;
                           16 SUs = 128 racks, 9,216 GPUs, 2,304 trays, 19.2 MW, Std 1,440/720 GB/s, Enh 4,480/2,240 GB/s; links = 64, 128, 256, 1,024 x 400GbE.
                           B200: 1 SU = 32 systems (256 GPUs, 458.0 kW); 4 SUs = 127 systems (1,016 GPUs, 1 displaced by UFM).
  - Ex 5 (EC & Rebuild):   For 1,000 TB usable: 3x rep = 33.33% (3,000.0 TB raw, 2,000.0 TB overhead), 2x rep = 50.0% (2,000.0 TB raw, 1,000.0 TB overhead), Weka 6+2 = 75.0% (1,333.33 TB raw, 333.33 TB overhead),
                           Lustre/ZFS 8+2 = 80.0% (1,250.0 TB raw, 250.0 TB overhead), Weka 16+2 = 88.89% (1,125.0 TB raw, 125.0 TB overhead), VAST 146+4 = 97.33% (1,027.40 TB raw, 27.40 TB overhead).
                           24h rebuild SLA: 15.36 TB drive = 177.78 MB/s; 61.44 TB sled = 711.11 MB/s.
  - Ex 6 (TCO & FinOps):   128 A100 burn = $435.00/hr ($51 power + $384 lease); 10% stall = $1,044.00/day ($381,060.00/yr), $100K payback = 95.79 days; Option B ($5.5M/yr) vs Option A ($24.4M/yr) saves $18.9M/year.
                           1,200-GPU factory ($70.2M TCO) = $19.5K/GPU-yr, $2.0M storage = 4.55% CapEx / 2.85% TCO; 1 PB 3-yr TCO = $2,770,294.40 ($76.95/TB-mo); 1,612 GPU-yr refresh ($28.8M) = $17,866.00/GPU-yr; Spot $21 vs $60 = 65.0% savings.
```

Compare each result with the matching line in the block. If a number differs, recheck your inputs before you trust the result. Start with the exercises that touch only one model, because they are the fastest way to check your units.

If an answer is off by a large factor, check the units before you check the logic. A result that is a thousand times too big or too small is almost always a conversion between megabytes and gigabytes or between seconds and hours.

---

## Interview angles

1. **"You need to outfit a 256-GPU cluster for distributed training with 5 TB datasets, 500 GB checkpoints, and 100 concurrent jobs planned. What storage do you buy, and why?"**
   Walk through all six dimensions with numbers. Start with capacity. Five terabytes of datasets plus one terabyte of active checkpoints, with thirty percent headroom, gives a 7.8 TB minimum usable baseline. Pair that with automated S3 tiering, so concurrent jobs do not leave unpruned checkpoints on flash. Next, loading shards within sixty seconds needs 8.3 GB/s of sustained read bandwidth, plus 5 GB/s checkpoint write bursts. With fifty percent headroom, you need 10 to 15 GB/s of read and 8 to 10 GB/s of write. Then repackage the dataset into WebDataset shards, so epoch-start file opens stay well inside two Lustre MDTs. Finally, deploy a twelve-node Lustre cluster that delivers 96 TB raw and 80 TB usable capacity.

2. **"How do you decide between NVIDIA DGX SuperPOD Standard Tier and Enhanced Tier storage?"**
   The answer depends on the modality, and on how well the working set fits in node memory and local NVMe cache. If the cluster mainly runs text LLM pretraining and fine-tuning, and the tokenized datasets fit inside compute tray memory and local NVMe scratch, the Standard Tier is enough. It provides 90 GB/s of read and 45 GB/s of write per Scalable Unit. If the cluster runs concurrent multimodal video, image, and audio training on billion or trillion-parameter models, and the datasets exceed the local cache, provision the Enhanced Tier. It delivers 280 GB/s of read and 140 GB/s of write per Scalable Unit.

3. **"Your CFO asks why you want $580K for a parallel filesystem and local NVMe cache when a minimal storage setup is already paid for. How do you make the business case?"**
   Price the idle GPU hours during the worst sixty seconds of each epoch and during each checkpoint. Take a 128-GPU cluster valued at $435/hour per GPU stream. A minimal storage setup that causes a five percent stall wastes $2,784/hour, or $24.4M/year. A parallel Lustre tier with local NVMe staging cuts the stall below one percent. That brings total annual cost to $5.5M/year and saves $18.9M/year. Even on a conservative, cluster-wide basis where all GPUs together burn $435/hour, a ten percent stall wastes $381K/year. It pays back a $100K storage upgrade in ninety-six days.

4. **"How does erasure coding change your raw flash purchase for a 1 PB usable AI cluster compared to replication, and what operational risk does it introduce?"**
   With three-way or two-way replication, one petabyte of usable capacity needs three petabytes or two petabytes of raw flash. Modern parallel filesystems use distributed erasure coding instead, such as WekaFS 6+2 or 16+2, Lustre ZFS 8+2, or VAST DASE 146+4. Those schemes bring the required raw flash down to between 1,333.33 TB and 1,027.40 TB. The operational trade-off is degraded-mode parity reconstruction. You must reserve spare capacity and fifty percent network bandwidth headroom, so drive rebuilds finish within twenty-four hours without starving active GPU training jobs.

## Checkpoint questions (20)

<details>
<summary>**1. On a 128-GPU A100 cluster drawing 4 kW/GPU at $0.10/kWh and leased at $3/GPU-hour, what is the hourly cluster burn rate, and how much money is wasted per day and per year if storage stalls GPUs 10% of the time?**</summary>

If you run the numbers, electricity costs roughly fifty-one dollars an hour, and GPU leases cost $384 an hour. Together that is $435 an hour. A ten percent storage stall leaves the cluster idle for 2.4 hours a day. That wastes $1,044 a day, or $381,060 a year. A hundred thousand dollar storage upgrade pays for itself in 95.79 days.
</details>

<details>
<summary>**2. What are the six dimensions of the AI storage capacity and performance planning framework?**</summary>

The first three are usable capacity, with thirty percent headroom, read bandwidth for continuous ingestion and startup loads, and write bandwidth for checkpoint bursts. The other three are metadata rate, with forty percent headroom, burst handling, with fifty percent bandwidth headroom and a twenty-four-hour rebuild reserve, and cost per productive GPU-hour.
</details>

<details>
<summary>**3. Why must you reserve 30% capacity headroom on parallel filesystems instead of filling them to 95–100%?**</summary>

Parallel filesystems such as Lustre, BeeGFS, and WekaFS run into trouble as they fill. Extents fragment, allocator locks contend, and targets skew as occupancy nears ninety percent. Keeping thirty percent headroom holds steady-state fill below seventy-seven percent. That prevents multi-minute checkpoint write cliffs and out-of-space crashes.
</details>

<details>
<summary>**4. In the worked 1.3B-parameter model example, what is the exact usable capacity required including 30% headroom?**</summary>

Add up the dataset, rolling checkpoints, archive checkpoints, model artifacts, and logs, and you get a 3,560 GB subtotal. Thirty percent headroom adds 1,068 GB, which brings the total to 4,628 GB. That is roughly five terabytes of usable capacity.
</details>

<details>
<summary>**5. How much sustained storage read bandwidth is needed at 200 MB/s per GPU for an 8-GPU server, a 64-GPU cluster, and a 72-GPU Grace Blackwell NVL72 rack?**</summary>

At two hundred megabytes per second per GPU, an eight-GPU server needs 1.6 GB/s. A 64-GPU cluster needs 12.8 GB/s. A 72-GPU Grace Blackwell GB200 or GB300 NVL72 rack needs 14.4 GB/s, which sits inside the operational rack envelope.
</details>

<details>
<summary>**6. Why does pre-tokenized text LLM pretraining require almost no steady-state read bandwidth compared to vision or multimodal training?**</summary>

For example, at forty percent MFU on H100 GPUs, a 70B Llama-3 model handles about 940 tokens per second per GPU. Across sixty-four GPUs, that is about sixty thousand tokens per second. At two to four bytes per token ID, the cluster reads less than a quarter of a megabyte per second. So for text LLMs, checkpoint write bursts matter more than continuous ingestion.
</details>

<details>
<summary>**7. Three concurrent training jobs each need to load a 100 GB model within a 30-second startup budget. Which storage systems pass: single-server NFS, 8-node BeeGFS, or 24-OST Lustre?**</summary>

Each job needs 3.33 GB/s, so three jobs need 10.0 GB/s in total. Single-server NFS delivers 2.0 GB/s, so it fails by fivefold. Eight-node BeeGFS, at 12.0 GB/s, and 24-OST Lustre, at 19.2 GB/s, both pass.
</details>

<details>
<summary>**8. For a 70B-parameter model trained with mixed-precision AdamW across 64 GPUs on 8 nodes, what is the exact checkpoint size, training memory state, per-GPU shard, and per-node shard?**</summary>

At fourteen bytes per parameter, the persistent checkpoint is 980 GB. Active training memory at sixteen bytes per parameter comes to 1,120 GB. Sharded across sixty-four GPUs with ZeRO-3 or FSDP, each GPU writes 15.3125 GB. Each eight-GPU node writes 122.5 GB.
</details>

<details>
<summary>**9. How much training stall time is saved on a 500 GB checkpoint by switching from a 1 GB/s synchronous network write to a 20 GB/s local NVMe async staging write?**</summary>

A synchronous write of a 500 GB checkpoint at 1 GB/s stalls all GPUs for 500 seconds. If you stage to local NVMe at 20 GB/s, the critical-path pause drops to 25 seconds. That is a twentyfold reduction, saving 475 seconds per checkpoint. Background threads then drain the file to shared storage.
</details>

<details>
<summary>**10. A dataset has 1.2 million small images and trains at 100 batches/sec with 256 images/batch. What are the per-epoch metadata ops, peak opens/sec, required MDS capacity with 40% headroom, and the effect of WebDataset sharding?**</summary>

Each epoch produces 4.8 million metadata operations, and the peak rate is 25,600 file opens per second. With forty percent headroom, the MDS needs capacity for 35,840 operations per second. Packing the images into thousand-image WebDataset shards cuts metadata operations by three orders of magnitude, down to 25.6 opens per second.
</details>

<details>
<summary>**11. What is the 2.0x burst overbuild rule in AI storage network design?**</summary>

Checkpoint write bursts overlap with ongoing training reads, so you should overbuild sustained storage bandwidth by two times. That equals fifty percent headroom on peak demand. A 3 GB/s sustained workload needs 6 GB/s of provisioned bandwidth, and a 10 GB/s sustained workload needs 20 GB/s.
</details>

<details>
<summary>**12. What are the per-SU and 4-SU read and write bandwidth specifications for NVIDIA DGX SuperPOD Standard Tier vs Enhanced Tier High-Performance Storage?**</summary>

The Standard Tier delivers 90 GB/s read and 45 GB/s write per Scalable Unit. Four Scalable Units scale that to 360 GB/s read and 180 GB/s write. The Enhanced Tier delivers 280 GB/s read and 140 GB/s write per Scalable Unit. Four Scalable Units give 1,120 GB/s read and 560 GB/s write.
</details>

<details>
<summary>**13. How many racks, GPUs, compute trays, and terabytes of local RAID 0 NVMe scratch are in one DGX GB300 NVL72 SuperPOD Scalable Unit, and what is its maximum documented scale?**</summary>

One DGX GB300 Scalable Unit has eight NVL72 racks. Those racks hold 576 B300 GPUs across 144 compute trays, at 1.2 MW TDP. Each tray has 15.36 TB of RAID 0 E1.S NVMe. That gives 276.48 TB per rack and 2,211.84 TB per Scalable Unit of local scratch. The architecture scales to sixteen Scalable Units, or 9,216 GPUs.
</details>

<details>
<summary>**14. How many DGX B200 systems and GPUs are in 1 SU and 4 SUs of a DGX B200 SuperPOD, and why does a 4-SU deployment have 127 systems instead of 128?**</summary>

One DGX B200 Scalable Unit holds up to thirty-two DGX B200 systems, which is 256 GPUs at 458 kW. In a four-SU deployment, the NVIDIA Unified Fabric Manager appliance displaces one server. That leaves 127 DGX B200 systems and 1,016 GPUs.
</details>

<details>
<summary>**15. How much raw flash capacity is required to deliver 1,000 TB of usable capacity under 3x replication, 2x replication, WekaFS 6+2, Lustre/ZFS 8+2, WekaFS 16+2, and VAST DASE 146+4?**</summary>

To deliver 1,000 TB usable, you need 3,000.00 TB raw under three-way replication and 2,000.00 TB under two-way. Erasure coding cuts that. It needs 1,333.33 TB for WekaFS 6+2, 1,250.00 TB for Lustre/ZFS 8+2, 1,125.00 TB for WekaFS 16+2, and 1,027.40 TB for VAST DASE 146+4.
</details>

<details>
<summary>**16. What minimum sustained background rebuild bandwidth is required to reconstruct a failed 15.36 TB NVMe drive or a 61.44 TB storage sled within the 24-hour rebuild SLA?**</summary>

Divide the drive capacity by 86,400 seconds, the length of 24 hours. A 15.36 TB NVMe drive needs 177.78 MB/s of background rebuild bandwidth. A 61.44 TB QLC drive or storage sled needs four times that rate, or 711.11 MB/s.
</details>

<details>
<summary>**17. What are the latency, throughput, and unit cost of the four AI storage tiers, and what is the annual cost of the 17.6 TB 1.3B-model tiering plan?**</summary>

Hot local NVMe has sub-millisecond latency and costs $5.00 per GB-year. Warm parallel filesystems take one to five milliseconds and cost $0.50 per GB-year. Cold object storage takes fifty to a hundred milliseconds at $0.02 per GB-year. Archive tape or Glacier takes hours and costs $0.001 per GB-year. The 1.3B-model footprint costs $1,860 a year across those four tiers for 17.6 TB, or $8.81 per TB-month blended.
</details>

<details>
<summary>**18. In the cost-per-GPU-hour comparison on 128 GPUs, how does investing in Balanced Storage save $18.9M/year compared to Minimal Storage?**</summary>

Minimal Storage causes a five percent data stall across 128 GPUs. At $435 per hour per stream, that wastes $2,784 an hour, or $24.4M a year. Balanced Storage pairs a Lustre tier with NVMe cache to cut the stall to one percent. That brings waste down to $4.9M a year. Including storage, the total is $5.5M a year, which gives a net saving of $18.9M a year.
</details>

<details>
<summary>**19. In a 1,200-GPU H100 AI Factory with a $70.2M 3-year TCO, what is the amortized cost per GPU-year, and what percentage of CapEx and 3-year TCO is the $2.0M storage hardware?**</summary>

Divide the $70.2M total by 3,600 GPU-years, and you get $19.5K per GPU-year. The $2.0M storage hardware is 4.55 percent of hardware CapEx and 2.85 percent of the three-year TCO. Adding maintenance and power, a one-petabyte tier has a three-year TCO of $2,770,294.40, or $76.95 per TB-month.
</details>

<details>
<summary>**20. Why does using cloud Spot GPU instances place a strict minimum bandwidth requirement on your checkpoint storage tier?**</summary>

An 8xH100 Spot instance costs $21 an hour, against $60 an hour on demand. That saves 65.0 percent. But the cloud provider gives only a two-minute preemption warning through instance metadata. Your checkpoint pipeline has to serialize and flush sharded state to local NVMe or fast parallel storage inside those two minutes. If it cannot, the lost compute erases the Spot discount.
</details>

---

## Sources and review notes

### Primary Sources (Read in Full and Migrated)

```text
Source Inventory & Migrated Facts Map:
  1. Migrated from nvidia-devops Volume 15 (AI Storage, Checkpointing, and Data Pipelines):
     - nvidia-zero-to-hero/volume-15/chapter-10-capacity-performance-and-cost-planning.md (128-GPU A100 idle-GPU vs storage cost model: 128 x 4 kW x $0.10/kWh = $51.20/hr ~$51/hr power + 128 x $3.00/hr = $384/hr lease = $435/hr; 1 PB parallel storage $50K-$100K + $10K/yr or 10 TB x 128 = 1.28 PB NVMe $500K; 10% idle = 2.4 hr/day = $1,044/day = $381,060/yr ~$380K/yr, $100K payback = 95.79 days = 26.24% of 1-yr waste or 2.6% on 10x baseline; Six-Dimension Framework: 1.3B usable capacity 500 + 2,000 + 1,000 + 50 + 10 = 3,560 GB + 30% headroom 1,068 GB = 4,628 GB ~5 TB; read bandwidth 100 GB / 30 s = 3.3333 GB/s x 3 jobs = 10.0 GB/s vs Lustre 24 x 800 MB/s = 19.2 GB/s, BeeGFS 8 x 1.5 GB/s = 12.0 GB/s, NFS 2.0 GB/s; write bandwidth 100 GB / 300 s = 333.33 MB/s, 8 ranks = 2.6667 GB/s vs Lustre 24 x 400 MB/s = 9.6 GB/s; metadata 1.2M 100 KB images = 4.8M ops/epoch, 256 x 100 = 25,600 opens/s + 40% headroom = 35,840 ops/s vs Lustre 50K/100K MDS, BeeGFS 50K, NFS 5K, and 1,000x WebDataset reduction to 25.6 opens/s; burst 1 + 5 = 6 GB/s peak, 2.0x overbuild 3 -> 6 GB/s and 10 -> 20 GB/s; Option A 5% stall = $2,784/hr = $24.4M/yr vs Option B 1% stall = $556.80/hr ~$558/hr = $4.9M/yr + $80K Lustre + $10K/yr + $500K NVMe + $5K/yr = $5.5M/yr saving $18.9M/yr; 4-tier table $5.00, $0.50, $0.02, $0.001/GB-yr = $500 + $1,250 + $100 + $10 = $1,860/yr across 17.6 TB = $8.81/TB-mo; headroom rules 30% capacity <90% fill, 50% bandwidth, 40% metadata, 24h rebuild; 256-GPU interview sizing 7.8 TB min usable, 8.3 GB/s read, 12-node Lustre 8 OST + 2 MDS + 1 backup + 1 MGS x 12 TB = 96 TB raw / 80 TB usable at $100K + $10K/yr).
     - nvidia-zero-to-hero/volume-15/chapter-12-volume-15-summary.md (Seven-layer data path; GDS verification via nvidia-smi topo -m PHB, perf record __memcpy_avx2 absence, /proc/driver/nvidia-fs/stats; Lustre DNE 500K+ ops/s vs BeeGFS 50-100K ops/s; sync 500 GB ckpt at 1 GB/s = 500 s vs async local NVMe at 20 GB/s = 25 s = 20.0x reduction; ~47-minute epoch-start metadata problem; Production Deployment Checklist).
     - nvidia-zero-to-hero/volume-15/index.md (Volume 15 AI Storage end-to-end pipeline overview).
  2. Cross-Referenced nvidia-devops Volume 21 (AI Factory Architecture, Capacity Planning & FinOps):
     - nvidia-zero-to-hero/volume-21/chapter-04-storage-infrastructure-for-ai-pipelines.md (Llama-3-70B 40% MFU on H100 989 TFLOPS = 940 tokens/s/GPU, 60,000 tokens/s on 64 GPUs = 120-240 KB/s text read vs 6 TB at 1 GB/s = 6,000 s; 64-GPU cluster with 8 x 7.68 TB = 61 TB NVMe/node, 500 TB 10 GB/s NAS, 100 TB S3 at $0.023/GB-mo = $2,300/mo; 70B AdamW ckpt = 14 B/p = 980 GB ~1 TB vs 16 B/p = 1,120 GB ~1.1 TB RAM, sharded across 64 GPUs = 15.3125 GB/GPU ~15 GB and 122.5 GB/node ~122 GB, 21 TB/wk at 8h vs 7 TB/wk at 24h, staged to local NVMe in 6.125-12.25 s ~10 s).
     - nvidia-zero-to-hero/volume-21/chapter-11-capacity-planning-and-forecasting.md (3-9 month procurement lead times, 70-85% utilization target, 3-year refresh: 464 H100s Yr1 $13.9M + 60 H200s Yr2 $2.4M + 100 H200s Yr3 $3.5M = $19.8M CapEx + $9.0M OpEx = $28.8M TCO across 1,612 GPU-years = $17,866 ~$17.9K/GPU-yr).
     - nvidia-zero-to-hero/volume-21/chapter-12-cost-optimization-and-resource-efficiency.md (80%+ SM util target; 408 GPUs serving 2,000 QPS / 25.9B tokens/day at $18.1K/day = $0.70/1M tokens; p5.48xlarge 8xH100 Spot $21/hr [$2.63/GPU-hr, $18.9K/GPU-yr] vs $60/hr on-demand [$7.50/GPU-hr, $54K/GPU-yr] saving 65.0% with 2-min 169.254.169.254 eviction warning; 1,200-GPU 3-yr TCO: $36M GPU + $1.5M network + $2.0M storage + $4.5M power/chassis/labor = $44.0M CapEx + $26.2M OpEx = $70.2M TCO = $19.5K/GPU-yr and $19.7K/PFLOP-yr).
  3. Book & Reference Architecture Corpus Sources:
     - NVIDIA DGX SuperPOD: Next Generation Scalable Infrastructure for AI Factories Reference Architecture Featuring NVIDIA DGX GB300 Systems (superpod-gb300-ra, Pages 1-25 & 26-36: DGX GB300 NVL72 rack with 72 B300 GPUs across 18 trays, 4 x 3.84 TB = 15.36 TB E1.S NVMe RAID 0 + 1 x 1.92 TB M.2 OS NVMe = 276.48 TB/rack and 2,211.84 TB/SU, BlueField-3 2x400G DPU; 8 racks = 576 GPUs and 1.2 MW/SU, up to 16 SUs = 128 racks = 9,216 GPUs; Table 4 SN5600D links 64, 128, 256, 1024 x 400GbE; Table 4 & 5 HPS Standard Tier 90/45 GB/s per SU [360/180 GB/s for 4 SUs] vs Enhanced Tier 280/140 GB/s per SU [1,120/560 GB/s for 4 SUs]).
     - NVIDIA DGX SuperPOD Data Center Design Featuring NVIDIA DGX B200 Systems (superpod-b200-dc: up to 32 DGX B200 systems = 256 GPUs at 458 kW/SU, 2 or 4 systems per 48U/52U rack, max 127 DGX B200 servers = 1,016 GPUs per 4-SU SuperPOD due to 1 server displaced by UFM appliance).
     - AI Systems Performance Engineering (ai-systems-performance-engineering, Ch. 5: GPU-Based Storage I/O Optimizations — 200 MB/s per GPU = 1.6 GB/s per 8-GPU node and 14-20 GB/s [14.4 GB/s] per 72-GPU GB200/GB300 NVL72 rack; local NVMe sharding 100 TB across 10 nodes = 10 TB/node; GDS uplift +20% on A100, +30%+ on H100).
```

### Inferences and Unverified Claims Note
- Cluster CLI commands (`lfs`, `beegfs-ctl` on `beegfs-meta` `stats/sec` and `closes/sec`, `XFS`, `fio`, `gdsio`, `strace`, `25.6K` ops/s, `1,200,000` `ResNet-50` `int32` images vs `Llama-70B` `.safetensors`, `.idx`, `torch.distributed.checkpoint`, `NGC` and `TensorRT-LLM` caches across `2x400GbE` and `64x400GbE` links, `4.0kW` / `44` / `66` / `77` / `15,360,000` / `61,440,000` metrics, from `chapter-10-capacity-performance-and-cost-planning.md`, `chapter-12-volume-15-summary.md`, `chapter-04-storage-infrastructure-for-ai-pipelines.md`, `chapter-11-capacity-planning-and-forecasting.md`, and `chapter-12-cost-optimization-and-resource-efficiency.md`, cross-referenced with Chapters `13.1`, `13.3`, `13.4`, `13.6`, and `13.7`) are operational diagnostic patterns from the cited sources. They are marked untested here because no multi-node Lustre, BeeGFS, or SuperPOD hardware is attached to this build container.
- All capacity, bandwidth, metadata, and SuperPOD SU calculations are deterministically verified locally. The erasure-coding, four-tier FinOps, and three-year TCO models in `code/part13/storage_capacity_cost_planning.py` and `code/part13/storage_capacity_cost_planning_lab.py` also pass all checks.
